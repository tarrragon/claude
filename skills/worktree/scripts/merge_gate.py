"""
合併前全套件閘門

掛在 merge_cas.merge_branch_cas 的 pre_merge_check 掛點：commit-tree 之後、
update-ref 之前，在「合併 commit 的 detached worktree 快照」內，經 run-with-timeout
（取得 heavy 名額）跑全套件；紅燈即回報不通過，ref 不變。

為何在快照內跑：共用 checkout 的工作區含其他 session 未提交的修改，測試會直接載入，
結果無法對應到單一 commit。測合併 commit 而非分支 HEAD：測到的即是將寫入 main 的樹。

CAS 重試：每次重試依新 HEAD 產生不同的合併 commit。上次驗過的 commit 與新 commit 的
差異依套件選擇規則判定：不觸及某套件範圍（豁免清單內的檔案本就不計）者沿用該套件的驗證結果，
只重跑受影響的套件；驗證狀態以套件為單位記錄（verified_suites），重跑或沿用後都可再被下一次重試沿用。

名額：合併序列（commit-tree、快照全套件、update-ref）整段持有 heavy 名額，由 MergeGate.hold 在
merge_branch_cas 產生合併 commit 之前取得、update-ref 完成或中止後釋放；窗口因此只剩實際測試時間，
不含排隊。持有期間以環境標記（slot_gate.export_hold）讓快照內經 run-with-timeout 的套件免重複取得。

測試子集：內建 pytest 套件（hooks／scripts／skill:<名稱>）只跑 select_test_files 選出的測試檔；
選擇失敗（例外、依賴缺席、逾時、回傳 None）、子集 0 檔、或該套件因 main 定期全套件暫停中（含暫停狀態讀不到）
時該套件退回全套件，見 plan_test_subsets。定期全套件停用（MERGE_GATE_PERIODIC=0 或 periodic=None）時
完全不跑子集：子集是以定期全套件為補償控制才成立的放寬，補償不在就沒有放寬。

套件執行器可注入（SuiteRunner），單元測試不真的跑 hooks 或 flutter 全套件。
"""

import hashlib
import io
import json
import math
import os
import posixpath
import re
import shutil
import statistics
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, NamedTuple, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # .claude/，供 import lib
from lib import slot_gate, state_write_ledger  # noqa: E402
from lib.flutter_launcher import launch_argv  # noqa: E402

try:
    from .merge_cas import (
        SLOT_WAIT_TIMEOUT_TEXT, UNDETERMINED_MARKER, BatchHooks, BatchItem, CheckResult, MergeOutcome,
        is_not_executed, is_undetermined,
    )
    from .line_join_scan import warn_on_range
    from .test_subset import (  # noqa: F401  重新匯出：既有呼叫與測試經 merge_gate 取用
        TEST_SUBSET_IMPORT_DEPTH, _SKIP_DIRS, _SOURCE_SCAN_ROOT, _import_closure, _is_test_file,
        _read_text, build_reverse_imports, select_test_files,
    )
    from .test_subset import scan_sources as _scan_sources
except ImportError:
    # Fallback when running with scripts/ on sys.path (test 與直接執行情境)
    from merge_cas import (
        SLOT_WAIT_TIMEOUT_TEXT, UNDETERMINED_MARKER, BatchHooks, BatchItem, CheckResult, MergeOutcome,
        is_not_executed, is_undetermined,
    )
    from line_join_scan import warn_on_range
    from test_subset import (  # noqa: F401  重新匯出：既有呼叫與測試經 merge_gate 取用
        TEST_SUBSET_IMPORT_DEPTH, _SKIP_DIRS, _SOURCE_SCAN_ROOT, _import_closure, _is_test_file,
        _read_text, build_reverse_imports, select_test_files,
    )
    from test_subset import scan_sources as _scan_sources

# 批次合併：一次候選含領導者最多這麼多張；環境變數 MERGE_GATE_BATCH_MAX 覆寫，設 1 即停用批次
BATCH_MAX_DEFAULT = 4
BATCH_MAX_ENV = "MERGE_GATE_BATCH_MAX"
COMMITTING_WAIT_SECONDS = 30.0  # 跟隨者等領導者寫完 ref 的上限（update-ref 為毫秒級，此值只擋領導者卡死）
COMMITTING_POLL_SECONDS = 0.02
# 名額等待期間查「本票是否已被他方寫入 target」的間隔（秒）；每次一個 git merge-base 子行程
LANDED_CHECK_SECONDS = 1.0
_QUEUE_FIELDS = ("repo", "branch", "branch_sha", "target", "message")


def batch_max() -> int:
    try:
        return max(int(os.environ[BATCH_MAX_ENV]), 1)
    except (KeyError, ValueError):
        return BATCH_MAX_DEFAULT

# 閘門允許的 CAS 重試次數（不含首次嘗試）；超過即中止並回報最後一次失敗原因
GATE_MAX_RETRIES = 3
# 單一套件的逾時秒數（不含排隊時間，排隊由 run-with-timeout 的名額閘門處理）
SUITE_TIMEOUT_SECONDS = 3600
# 快照目錄（位於 .claude/worktrees/，已被 gitignore）
SNAPSHOT_DIR = ".claude/worktrees"
SNAPSHOT_PREFIX = "merge-gate-"
_GIT_TIMEOUT_SECONDS = 120
_FAILED_ITEMS_MAX = 20
UNMAPPED_SHOW_MAX = 10
_OUTPUT_TAIL_LINES = 15

SUITE_FLUTTER = "flutter"
SUITE_HOOKS = "hooks"
SUITE_SCRIPTS = "scripts"
SUITE_SKILL_PREFIX = "skill:"

# 全套件命令（argv）；相對於快照根目錄執行。flutter／dart 開頭者執行前經 launch_argv
# 依快照是否使用 FVM 補 fvm 前綴（suite_command、declared_artifacts），此處不寫死
SUITE_COMMANDS = {
    SUITE_FLUTTER: ["flutter", "test"],
    SUITE_HOOKS: ["uv", "--directory", ".claude/hooks", "run", "pytest"],
    SUITE_SCRIPTS: ["uv", "--directory", ".claude/scripts", "run", "pytest"],
}

# 範圍判準：路徑前綴或精確檔名命中即需對應套件。見 SKILL.md〈合併前全套件〉
FLUTTER_SCOPE_PREFIXES = ("lib/", "test/", "integration_test/", "macos/", "docs/", "assets/")
FLUTTER_SCOPE_FILES = ("pubspec.yaml", "pubspec.lock", "l10n.yaml", "analysis_options.yaml")
# 內建 Flutter 對應只在合併快照根目錄有此檔時生效（非 Flutter 專案不被 docs/、lib/ 等慣例目錄誤選）
FLUTTER_MARKER_FILE = "pubspec.yaml"

# 快照內執行前必須就緒的 gitignored 生成產物：套件 -> ((產物路徑, 生成命令), ...)
REQUIRED_ARTIFACTS = {
    SUITE_FLUTTER: ((".dart_tool/package_config.json", ["flutter", "pub", "get"]),),
    SUITE_HOOKS: (),
    SUITE_SCRIPTS: (),
}

# 專案宣告：取代內建 Flutter 對應；位於根層 project-integration/，sync 雙向排除。見 SKILL.md〈合併前全套件〉
DECLARATION_PATH = ".claude/project-integration/merge-gate.yaml"
_RESERVED_SUITES = (SUITE_HOOKS, SUITE_SCRIPTS)


class DeclarationError(ValueError):
    """宣告檔格式錯誤；訊息指名檔案與欄位。閘門 fail-closed：不退回內建對應。"""


# 宣告：套件名 -> {"prefixes": tuple, "files": tuple, "command": list, "artifacts": tuple[(path, generate)]}
Declaration = Optional[dict]


def _bad(field: str, why: str) -> DeclarationError:
    return DeclarationError(f"{DECLARATION_PATH}: {field} {why}")


def _str_list(value, field: str, required: bool = False) -> list:
    if value is None:
        value = []
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise _bad(field, "必須是非空字串的清單")
    if required and not value:
        raise _bad(field, "不可為空")
    return value


def _parse_artifacts(raw, prefix: str) -> tuple:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise _bad(f"{prefix}.artifacts", "必須是清單")
    out = []
    for i, item in enumerate(raw):
        field = f"{prefix}.artifacts[{i}]"
        if not isinstance(item, dict):
            raise _bad(field, "必須是含 path 與 generate 的對應")
        path = item.get("path")
        if not isinstance(path, str) or not path:
            raise _bad(f"{field}.path", "必須是非空字串")
        out.append((path, _str_list(item.get("generate"), f"{field}.generate", required=True)))
    return tuple(out)


def _parse_pattern(raw, field: str) -> Optional["re.Pattern"]:
    """選填的行正規式；未填回 None，非字串或無法編譯拋 DeclarationError 指名欄位。"""
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw:
        raise _bad(field, "必須是非空字串（正規式）")
    try:
        return re.compile(raw)
    except re.error as exc:
        raise _bad(field, f"不是合法正規式：{exc}") from exc


def _parse_silence(raw, field: str) -> Optional[float]:
    """選填的無輸出卡住門檻（秒）；0 為停用，未填回 None（沿用內建資料）。"""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw < 0:
        raise _bad(field, "必須是 0 以上的數字（秒；0 為停用）")
    return float(raw)


def _parse_suite(name, raw) -> dict:
    prefix = f"suites.{name}"
    if not isinstance(name, str) or name in _RESERVED_SUITES or name.startswith(SUITE_SKILL_PREFIX):
        raise _bad(prefix, "套件名不可為框架保留名（hooks、scripts、skill:*）")
    if not isinstance(raw, dict):
        raise _bad(prefix, "必須是對應")
    prefixes = _str_list(raw.get("prefixes"), f"{prefix}.prefixes")
    files = _str_list(raw.get("files"), f"{prefix}.files")
    if not prefixes and not files:
        raise _bad(f"{prefix}.prefixes", "與 files 至少須有一項")
    return {"prefixes": tuple(prefixes), "files": tuple(files),
            "command": _str_list(raw.get("command"), f"{prefix}.command", required=True),
            "artifacts": _parse_artifacts(raw.get("artifacts"), prefix),
            "summary": _parse_pattern(raw.get("summary"), f"{prefix}.summary"),
            "failure": _parse_pattern(raw.get("failure"), f"{prefix}.failure"),
            "changed_files": _parse_pattern(raw.get("changed_files"), f"{prefix}.changed_files"),
            "silence_seconds": _parse_silence(raw.get("silence_seconds"), f"{prefix}.silence_seconds")}


def parse_declaration(text: str) -> dict:
    # 延遲匯入：hook 以無 pyyaml 的 python3 載入本模組，只有宣告存在時才需要 yaml
    try:
        import yaml
    except ImportError as exc:
        raise DeclarationError(f"{DECLARATION_PATH}: 無法匯入 pyyaml，宣告無法解析：{exc}") from exc
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise DeclarationError(f"{DECLARATION_PATH}: YAML 無法解析：{exc}") from exc
    suites = doc.get("suites") if isinstance(doc, dict) else None
    if not isinstance(suites, dict):
        raise _bad("suites", "必須是套件名對應")
    return {name: _parse_suite(name, raw) for name, raw in suites.items()}


def load_declaration(root: str) -> Declaration:
    """從目錄（合併快照）讀宣告；檔案不存在回 None（沿用內建），格式錯誤拋 DeclarationError。"""
    path = Path(root) / DECLARATION_PATH
    if not path.is_file():
        return None
    return parse_declaration(_read_text(path))


def load_declaration_at(repo: str, ref: str) -> Declaration:
    """從 git ref（commit／分支）讀宣告，不需快照；供建立快照前的範圍判定。"""
    if _git(["cat-file", "-e", f"{ref}:{DECLARATION_PATH}"], repo).returncode != 0:
        return None
    proc = _git(["show", f"{ref}:{DECLARATION_PATH}"], repo)
    if proc.returncode != 0:
        raise DeclarationError(
            f"{DECLARATION_PATH}: 無法自 {ref[:12]} 讀取：{proc.stderr.decode('utf-8', 'replace').strip()}")
    return parse_declaration(proc.stdout.decode("utf-8", "replace"))


def load_base_declaration(repo: str, ref: str):
    """合併基準的宣告，供宣告檔自身被改動時比對；無法讀取或解析時回傳該 DeclarationError。"""
    try:
        return load_declaration_at(repo, ref)
    except DeclarationError as exc:
        return exc


# select_suites 未取得合併基準宣告時的標記：宣告檔有改動即加選宣告內全部套件
BASE_UNKNOWN = object()
# 決定「跑什麼、何時跑」的欄位；summary／failure 只影響報告字面，改它們不加選
_EXECUTION_FIELDS = ("prefixes", "files", "command", "artifacts", "changed_files")


def _execution_view(suite_decl: dict) -> tuple:
    return tuple(getattr(v, "pattern", v) for v in (suite_decl[f] for f in _EXECUTION_FIELDS))


def declaration_changed_suites(decl: dict, base) -> tuple:
    """宣告檔被改動時須加選的宣告套件與無法比對的原因（可比對時原因為空字串）。

    base：合併基準的宣告（None 表示基準無宣告檔，全部視為新增）、DeclarationError（基準宣告壞掉）、
    或 BASE_UNKNOWN（呼叫端未提供）。後兩者無法比對，加選全部宣告套件。
    """
    if isinstance(base, DeclarationError):
        return set(decl), f"合併基準的宣告無法解析，加選宣告內全部套件：{base}"
    if base is BASE_UNKNOWN:
        return set(decl), "未取得合併基準的宣告，加選宣告內全部套件"
    base = base or {}
    return {n for n, s in decl.items()
            if n not in base or _execution_view(s) != _execution_view(base[n])}, ""


def _in_declared_scope(path: str, decl: dict) -> bool:
    return any(path.startswith(s["prefixes"]) or path in s["files"] for s in decl.values())


def declared_artifacts(suite: str, decl: Declaration, root: Optional[str] = None) -> tuple:
    """套件快照內須就緒的產物：宣告優先（argv 原樣），其餘沿用 REQUIRED_ARTIFACTS。

    給 root 時，內建生成命令依該目錄是否使用 FVM 補前綴；宣告的命令由專案自行寫定，不改。
    """
    if decl is not None and suite in decl:
        return decl[suite]["artifacts"]
    builtin = REQUIRED_ARTIFACTS.get(suite, ())
    if root is None:
        return builtin
    return tuple((path, launch_argv(generator, root)) for path, generator in builtin)


# CAS 重試沿用驗證結果的豁免清單：測試不讀取這些檔，只改它們不影響全套件結果。
# 安全性由 test_merge_gate 的守衛測試維持（掃描測試目錄，出現讀取清單內實際檔案即紅）。
RETRY_REUSE_EXEMPT_GLOBS = (
    "docs/work-logs/**/tickets/*.md",
    "docs/work-logs/**/v*-main.md",
    "docs/work-logs/topic-assignments.txt",  # 每次建票都追加，並行時幾乎每次重試都會變
)

# (完整 argv, 工作目錄) -> (結束碼, 合併輸出)
SuiteRunner = Callable[[list, str], tuple]


def _glob_to_regex(glob: str) -> "re.Pattern":
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.+/)?")
            i += 3
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


_EXEMPT_PATTERNS = tuple(_glob_to_regex(g) for g in RETRY_REUSE_EXEMPT_GLOBS)


def is_reuse_exempt(path: str) -> bool:
    return any(p.match(path) for p in _EXEMPT_PATTERNS)


def _skill_name(path: str) -> Optional[str]:
    parts = path.split("/")
    return parts[2] if len(parts) > 3 and parts[:2] == [".claude", "skills"] else None


def _skill_has_tests(root: str, name: str) -> bool:
    """tests 目錄內（遞迴）有 pytest 可收的 test_*.py／*_test.py 才算；僅有其他語言測試者不產生 skill 套件。"""
    tests = Path(root) / ".claude" / "skills" / name / "tests"
    return any(tests.rglob("test_*.py")) or any(tests.rglob("*_test.py"))


LIB_PREFIX = ".claude/lib/"
_LIB_IMPORT = re.compile(r"^\s*(?:from|import)\s+lib(?:\.|\s|$)", re.MULTILINE)


_scan_cache = threading.local()


@contextmanager
def source_scan_cache() -> Iterator[None]:
    """單次閘門的掃描快取範圍：範圍內同一快照路徑只呼叫一次 scan_sources。

    範圍外不快取——呼叫端（含測試）可能在兩次選擇之間改動目錄內容。巢狀進入沿用外層快取。
    """
    outer = getattr(_scan_cache, "store", None)
    _scan_cache.store = {} if outer is None else outer
    try:
        yield
    finally:
        _scan_cache.store = outer


def scan_sources(root: str) -> tuple:
    """test_subset.scan_sources 的閘門入口：讀檔走本模組的 _read_text（既有計數替換點不變）。"""
    return _scan_sources(root, read_text=_read_text)


def _sources(root: str) -> tuple:
    """匯入掃描共用的資料來源：scan_sources 的結果，在 source_scan_cache 範圍內以快照路徑為鍵快取。"""
    store = getattr(_scan_cache, "store", None)
    if store is None:
        return scan_sources(root)
    key = os.path.realpath(root)
    if key not in store:
        store[key] = scan_sources(root)
    return store[key]


def _py_texts_under(texts: dict, prefix: str) -> dict:
    """texts（scan_sources 的 .py 文字）中 prefix（repo 相對、以 / 結尾）之下者：{相對路徑: 文字}。"""
    return {p: t for p, t in texts.items() if p.startswith(prefix)}


def _skill_names(root: str) -> list:
    base = Path(root) / ".claude" / "skills"
    return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []


def _in_tests_dir(path: str) -> bool:
    """以目錄而非檔名辨識測試檔：lib 根目錄有 test_ 開頭的產品模組（如 test_command_parse.py）。"""
    return "tests" in path.split("/")[:-1]


def _lib_module_pattern(path: str, lib_texts: dict) -> Optional["re.Pattern"]:
    """`.claude/lib/<模組>.py` 的模組名比對式；影響範圍判斷不了時回 None（呼叫端全選）。

    判斷不了：子目錄內的檔、非 .py、`__init__`、快照內已不存在的檔（匯入者無從往上追），
    以及被其他 lib 檔提到的模組（受影響者可能只匯入中介模組）。以字面出現判定而不解析 import：
    skill 另有 `load_claude_lib("<模組>")` 的載入寫法。
    """
    stem = path[len(LIB_PREFIX):-len(".py")]
    if not path.endswith(".py") or "/" in stem or stem == "__init__" or path not in lib_texts:
        return None
    pattern = re.compile(rf"\b{re.escape(stem)}\b", re.ASCII)
    others = (t for p, t in lib_texts.items() if p != path and not _in_tests_dir(p))
    return None if any(pattern.search(t) for t in others) else pattern


def _lib_importers(path: str, texts: dict, rev: dict) -> set:
    """直接或遞移匯入 lib 模組 path 的檔，沿匯入邊往上追到不再增加為止。

    起點含以引號字串提到模組名者（`load_claude_lib("<模組>")`、`import_module("lib.<模組>")`
    不在匯入圖上）。tests 目錄內的檔收入但不再往上追：各套件的 conftest.py 同名，匯入圖會把它們互相連起來。
    """
    quoted = re.compile(rf"""["'](?:[\w.]*\.)?{re.escape(posixpath.basename(path)[:-3])}["']""")
    found = set(rev.get(path, ())) | {p for p, t in texts.items() if quoted.search(t)}
    frontier = [p for p in found if not _in_tests_dir(p)]
    while frontier:
        new = set(rev.get(frontier.pop(), ())) - found
        found |= new
        frontier.extend(p for p in new if not _in_tests_dir(p))
    return found


def _filename_tokens(paths: set) -> set:
    """非測試檔的檔名提及字串；連字號檔名（hook）去掉 .py，涵蓋只寫主檔名的載入寫法。"""
    names = {posixpath.basename(p) for p in paths if not _in_tests_dir(p)} - {"__init__.py"}
    return {n[:-3] if "-" in n else n for n in names}


def _unread_files(root: str, texts: dict) -> list:
    """掃描時讀不到的檔：文字為空而磁碟上不是空檔（_read_text 讀檔失敗回空字串）。"""
    def unread(path: str) -> bool:
        try:
            return os.path.getsize(os.path.join(root, path)) > 0
        except OSError:  # 連大小都取不到：同樣視為讀不到，由呼叫端警告並全選
            return True
    return [p for p, t in texts.items() if not t and unread(p)]


def _skills_importing_lib(root: str, lib_paths: Optional[list] = None) -> list:
    """掃描快照：帶 tests 目錄且有 .py 匯入 lib 的 skill 名稱（不寫死清單，新增 skill 不會漏）。

    lib_paths 為改動的 `.claude/lib/` 路徑：每個路徑都判斷得出模組時，只留符合下列任一項的 skill；
    未給、有任一路徑判斷不了、或掃描時有檔讀不到時全選。
    - 提到被改模組的名稱
    - 有檔案直接或遞移匯入被改模組（經他 skill 的模組）
    - 提到匯入者的檔名（測試以檔名載入 hook 或腳本，而該檔匯入被改模組）
    以動態組出的檔名載入、以 console script 執行他 skill 的 CLI、以 `-m <模組>` 執行腳本者判不到，
    由 main 定期全套件補償。
    """
    texts = _sources(root)[1]
    by_skill = {n: _py_texts_under(texts, f".claude/skills/{n}/")
                for n in _skill_names(root) if _skill_has_tests(root, n)}
    importers = [n for n, found in by_skill.items() if any(_LIB_IMPORT.search(t) for t in found.values())]
    lib_texts = _py_texts_under(texts, LIB_PREFIX)
    patterns = [_lib_module_pattern(p, lib_texts) for p in lib_paths or []]
    if not patterns or None in patterns:
        return importers
    unread = _unread_files(root, texts)
    if unread:  # 讀不到的檔可能正是中介，縮減會無聲漏選
        sys.stderr.write(f"[合併前測試] WARNING：{len(unread)} 個檔讀不到，匯入 lib 的 skill 全選："
                         f"{', '.join(unread[:UNMAPPED_SHOW_MAX])}\n")
        return importers
    rev = build_reverse_imports(texts)
    reached = set().union(*(_lib_importers(p, texts, rev) for p in lib_paths))
    tokens = _filename_tokens(reached)

    def affected(path: str, text: str) -> bool:
        return path in reached or any(p.search(text) for p in patterns) or any(t in text for t in tokens)

    return [n for n in importers if any(affected(p, t) for p, t in by_skill[n].items())]


def _skill_top_modules(root: str, name: str) -> set:
    """skill 提供的頂層模組名：skill 根與其 scripts/ 下的 .py 模組、帶 __init__.py 的套件。

    hook 常以 sys.path.insert 指向 skill 根或 scripts/ 後匯入，所以兩處都算。
    """
    mods = set()
    for sub in ("", "scripts"):
        base = Path(root) / ".claude" / "skills" / name / sub
        if not base.is_dir():
            continue
        for entry in base.iterdir():
            if entry.is_dir() and (entry / "__init__.py").is_file() and entry.name != "tests":
                mods.add(entry.name)
            elif entry.suffix == ".py" and entry.stem != "__init__" and not entry.stem.startswith("test_"):
                mods.add(entry.stem)
    return mods


def _consumer_suites(root: str, skills: set) -> set:
    """hooks／scripts 的 .py 若匯入這些 skill 的頂層模組，或引用 `skills/<名稱>/` 路徑，回傳對應套件。

    匯入以行首 `from X`／`import X` 辨識，故 sys.path.insert 之後的匯入同樣涵蓋；路徑引用
    只計非測試檔（測試檔提到路徑多為斷言字串）。通用模組名（如 constants）可能多報，只會多跑套件。
    """
    mods = {s: _skill_top_modules(root, s) for s in skills}
    texts = _sources(root)[1]
    suites = set()
    for suite, sub in ((SUITE_HOOKS, "hooks"), (SUITE_SCRIPTS, "scripts")):
        for path, text in _py_texts_under(texts, f".claude/{sub}/").items():
            is_test = "tests" in path.split("/")[:-1]
            if any(_imports_any(text, m) or (not is_test and f"skills/{s}/" in text) for s, m in mods.items()):
                suites.add(suite)
                break
    return suites


def _skill_top_parts(path: str) -> Optional[tuple]:
    """skill 內路徑去掉 `.claude/skills/<名稱>/` 與一層 `scripts/` 後的（skill 名稱, 剩餘片段）。"""
    skill = _skill_name(path)
    if not skill:
        return None
    rel = path.split("/")[3:]
    return skill, rel[1:] if rel and rel[0] == "scripts" else rel


def _single_module_stem(name: str) -> Optional[str]:
    """skill 頂層的單檔模組名；測試檔、__init__ 與非識別字檔名不算。"""
    stem = name[:-3] if name.endswith(".py") else ""
    if not stem.isidentifier() or stem == "__init__" or stem.startswith("test_") or stem.endswith("_test"):
        return None
    return stem


def _top_module_counts(paths: list) -> Counter:
    """快照內各 skill 頂層（skill 根與 scripts/）模組名的出現次數：單檔模組與帶 __init__.py 的套件都計。"""
    counts = Counter()
    for p in paths:
        parts = _skill_top_parts(p)
        if parts is None:
            continue
        rel = parts[1]
        if len(rel) == 1 and _single_module_stem(rel[0]):
            counts[_single_module_stem(rel[0])] += 1
        elif len(rel) == 2 and rel[1] == "__init__.py" and rel[0] != "tests":
            counts[rel[0]] += 1
    return counts


def _touched_packages(paths: list, counts: Optional[Counter] = None) -> dict:
    """改動落在的 skill 頂層模組（skill 根或 scripts/ 下）：{skill 名稱: {模組名}}。

    目錄依路徑形狀判定，不看快照是否仍有 __init__.py：套件被刪除或改名時快照裡已沒有它，
    而匯入它的 skill 正是最需要跑的。非套件目錄（references 等）只會比對不到匯入，不會誤選。
    單檔模組（他 skill 以 sys.path.insert 匯入者，如 merge_gate）只取名稱在快照各 skill 頂層
    唯一者（counts 為 _top_module_counts 的結果；未給時不取單檔）：各 skill 常有同名單檔
    （constants、cli），以重名模組名比對會讓無關 skill 互相加選。已刪除的單檔計數為 0，照樣取。
    """
    touched = {}
    for p in paths:
        parts = _skill_top_parts(p)
        if parts is None:
            continue
        skill, rel = parts
        if len(rel) > 1 and rel[0].isidentifier() and rel[0] != "tests":
            touched.setdefault(skill, set()).add(rel[0])
        elif len(rel) == 1 and counts is not None:
            stem = _single_module_stem(rel[0])
            if stem and counts[stem] <= 1:
                touched.setdefault(skill, set()).add(stem)
    return touched


def cross_skill_importers(changed_paths: list, root: str) -> dict:
    """改動落在某 skill 頂層模組時，快照內其他帶 tests 的 skill 若有 .py 匯入該模組，回傳 {套件識別: [模組名]}。

    匯入以行首（含縮排）`from X`／`import X` 辨識，與 hooks／scripts 的掃描同一判準。
    """
    paths = [p for p in changed_paths if not is_reuse_exempt(p)]
    if not any(_skill_name(p) for p in paths):
        return {}
    all_paths, all_texts = _sources(root)
    touched = _touched_packages(paths, _top_module_counts(all_paths))
    found = {}
    for skill in _skill_names(root) if touched else []:
        mods = set().union(*(m for s, m in touched.items() if s != skill))
        if not mods or not _skill_has_tests(root, skill):
            continue
        texts = _py_texts_under(all_texts, f".claude/skills/{skill}/").values()
        hits = {m for m in mods if any(_imports_any(t, {m}) for t in texts)}
        if hits:
            found[f"{SUITE_SKILL_PREFIX}{skill}"] = sorted(hits)
    return found


def _report_cross_skill(found: dict, todo: list) -> None:
    """列出因匯入改動套件而加選的 skill 套件與理由；沿用上次結果而未實跑者標明「沿用」。"""
    if found:
        reasons = "、".join(f"{s}（匯入 {', '.join(m)}{'' if s in todo else '，沿用'}）"
                           for s, m in sorted(found.items()))
        print(f"[合併前測試] 跨 skill 匯入加選套件：{reasons}")


def _imports_any(text: str, modules: set) -> bool:
    return bool(modules) and re.search(
        r"^\s*(?:from|import)\s+(?:%s)\b" % "|".join(re.escape(m) for m in sorted(modules)), text, re.MULTILINE
    ) is not None


def has_flutter_marker(repo: str, ref: str) -> bool:
    """ref 根目錄是否有 pubspec.yaml（建立快照前判定內建 Flutter 對應是否生效）；git 失敗時保守視為有。"""
    proc = _git(["ls-tree", "--name-only", ref, "--", FLUTTER_MARKER_FILE], repo)
    return proc.returncode != 0 or bool(proc.stdout.strip())


def needs_gate(changed_paths: list, decl: Declaration = None, flutter: bool = True) -> bool:
    """改動是否可能落在任何全套件範圍內（用於決定是否值得建立快照）。"""
    return any(_in_any_suite_scope(p, decl, flutter) for p in changed_paths if not is_reuse_exempt(p))


def _in_any_suite_scope(path: str, decl: Declaration = None, flutter: bool = True) -> bool:
    """範圍判準唯一處：警告與 needs_gate 共用，宣告前綴與內建 Flutter 範圍都經此判定。"""
    if path.startswith(".claude/"):
        return True
    if decl is not None:
        return _in_declared_scope(path, decl)
    return flutter and (path.startswith(FLUTTER_SCOPE_PREFIXES) or path in FLUTTER_SCOPE_FILES)


def unmapped_paths(changed_paths: list, decl: Declaration = None, flutter: bool = True) -> list:
    """既非豁免、也不屬任何套件範圍的路徑（如自帶測試的子專案）：閘門不會替它們跑任何測試。"""
    return [p for p in changed_paths if not is_reuse_exempt(p) and not _in_any_suite_scope(p, decl, flutter)]


def _warn_unmapped(paths: list, decl: Declaration = None, flutter: bool = True) -> None:
    unmapped = unmapped_paths(paths, decl, flutter)
    if not unmapped:
        return
    shown = unmapped[:UNMAPPED_SHOW_MAX]
    more = f"，其餘 {len(unmapped) - len(shown)} 個略" if len(unmapped) > len(shown) else ""
    print(f"[合併前測試] WARNING：{len(unmapped)} 個改動路徑不對應任何全套件，閘門不會測它們："
          f"{', '.join(shown)}{more}")


def _report_declaration_change(paths: list, decl: Declaration, base) -> None:
    """宣告檔被改動時印出加選了哪些套件；無法比對時寫明原因。"""
    if decl is None or DECLARATION_PATH not in paths:
        return
    added, reason = declaration_changed_suites(decl, base)
    if reason:
        print(f"[合併前測試] WARNING：{reason}：{', '.join(sorted(added))}")
    elif added:
        print(f"[合併前測試] 宣告檔改動了命令或範圍，加選套件：{', '.join(sorted(added))}")


def _suite_scope_files(suite_decl: dict, paths: list) -> list:
    """落在套件範圍內的改動路徑；套件宣告 changed_files 時另須符合該正規式。"""
    pattern = suite_decl.get("changed_files")
    return [p for p in paths
            if (p.startswith(suite_decl["prefixes"]) or p in suite_decl["files"])
            and (pattern is None or pattern.search(p))]


def select_suites(changed_paths: list, root: str, base_decl=BASE_UNKNOWN, narrow_lib: bool = False) -> list:
    """依改動路徑決定套件範圍（root 為合併 commit 的快照，供掃描 skill）。對應表見 SKILL.md。

    套件識別：flutter／hooks／scripts／skill:<名稱>。回傳順序固定，空清單表示免跑。
    base_decl：合併基準的宣告（見 load_base_declaration）；宣告檔被改動時據此加選執行面有變的套件。
    narrow_lib：lib 改動只加選看得出用到被改模組的 skill。會漏選看不出的間接使用，須有 main 定期
    全套件補償才可開啟；定期全套件自身的判定（二分、解除暫停）不得開啟。預設匯入 lib 者全選。
    """
    decl = load_declaration(root)
    paths = [p for p in changed_paths if not is_reuse_exempt(p)]
    want = set()
    touched_skills = {n for n in (_skill_name(p) for p in paths) if n}
    if decl is None:
        if os.path.isfile(os.path.join(root, FLUTTER_MARKER_FILE)) and any(
                p.startswith(FLUTTER_SCOPE_PREFIXES) or p in FLUTTER_SCOPE_FILES for p in paths):
            want.add(SUITE_FLUTTER)
    else:
        want.update(n for n, s in decl.items() if _suite_scope_files(s, paths))
        if DECLARATION_PATH in paths:  # 宣告改了命令或範圍：新命令須在閘門內實跑
            want.update(declaration_changed_suites(decl, base_decl)[0])
    for p in (p for p in paths if p.startswith(".claude/")):
        skill = _skill_name(p)
        if skill and _skill_has_tests(root, skill):
            want.add(f"{SUITE_SKILL_PREFIX}{skill}")
        elif p.startswith(".claude/scripts/"):
            want.add(SUITE_SCRIPTS)
        elif p.startswith(".claude/lib/"):
            want.update({SUITE_HOOKS, SUITE_SCRIPTS})  # 匯入 lib 的 skill 於下方共用掃描內加選
        else:  # hooks、rules、settings、無 tests 的 skill 等：hook 測試會讀這些檔
            want.add(SUITE_HOOKS)
    with source_scan_cache():  # lib 匯入者與下列兩處共用同一次掃描
        lib_paths = [p for p in paths if p.startswith(LIB_PREFIX)]
        if lib_paths:
            importers = _skills_importing_lib(root, lib_paths if narrow_lib else None)
            want.update(f"{SUITE_SKILL_PREFIX}{s}" for s in importers)
        if touched_skills:
            want |= _consumer_suites(root, touched_skills)  # hooks／scripts 匯入該 skill 時加跑
            want.update(cross_skill_importers(paths, root))  # 其他 skill 匯入改動的頂層模組時加跑
    declared = [n for n in (decl or {}) if n in want]  # 宣告順序在前，與內建 flutter 居首一致
    head = declared + [s for s in (SUITE_FLUTTER, SUITE_HOOKS, SUITE_SCRIPTS) if s in want and s not in declared]
    return head + sorted(s for s in want if s.startswith(SUITE_SKILL_PREFIX))


def existing_changed_files(suite: str, decl: Declaration, paths: list, root: str) -> Optional[list]:
    """宣告 changed_files 的套件：範圍內、符合正規式且仍存在於快照的改動檔；未宣告者回 None。"""
    if decl is None or suite not in decl or decl[suite].get("changed_files") is None:
        return None
    return [p for p in _suite_scope_files(decl[suite], paths) if os.path.isfile(os.path.join(root, p))]


def suite_command(suite: str, root: str, files: Optional[list] = None) -> list:
    """套件的執行命令；skill 有 pyproject 沿用 uv --directory，無則借 hooks 的環境跑其 tests 目錄。

    files 非 None（套件宣告 changed_files）時附加在宣告 argv 尾端。
    """
    decl = load_declaration(root)
    if decl is not None and suite in decl:
        return decl[suite]["command"] + (files or [])
    parts = _python_suite_parts(suite, root)
    if parts is None:
        return launch_argv(SUITE_COMMANDS[suite], root)
    argv, _directory, test_paths = parts
    return argv + test_paths


def _python_suite_parts(suite: str, root: str) -> Optional[tuple]:
    """內建 pytest 套件拆成（不含測試路徑的 argv, uv --directory 目錄, 命令列測試路徑）；其他套件回 None。"""
    if suite in (SUITE_HOOKS, SUITE_SCRIPTS):
        return launch_argv(SUITE_COMMANDS[suite], root), SUITE_COMMANDS[suite][2], []
    if not suite.startswith(SUITE_SKILL_PREFIX):
        return None
    name = suite[len(SUITE_SKILL_PREFIX):]
    directory = f".claude/skills/{name}"
    if os.path.isfile(os.path.join(root, directory, "pyproject.toml")):
        return ["uv", "--directory", directory, "run", "pytest"], directory, []
    hooks = ".claude/hooks"
    return ["uv", "--directory", hooks, "run", "pytest", "-p", "no:cacheprovider"], hooks, [f"../skills/{name}/tests"]


def _pytest_testpaths(directory: str) -> list:
    """directory 下 pyproject.toml 的 pytest testpaths；未宣告（含無 pyproject）時 pytest 從該目錄收集，回 ["."]。"""
    path = os.path.join(directory, "pyproject.toml")
    if not os.path.isfile(path):
        return ["."]
    import tomllib  # 只在子集分配時需要；缺席時由 plan_test_subsets 轉為該套件退回全套件

    with open(path, "rb") as fh:
        paths = tomllib.load(fh).get("tool", {}).get("pytest", {}).get("ini_options", {}).get("testpaths")
    if not paths:
        return ["."]
    return [paths] if isinstance(paths, str) else list(paths)


def suite_test_subset(suite: str, root: str, selected: list) -> list:
    """selected（repo 相對路徑）中落在該套件收集範圍內的測試檔。

    收集範圍：命令列測試路徑，未給時取 pyproject testpaths。範圍外的 test_*.py（如 skill 內的產品模組
    test_map.py、其他套件的測試）不分配給此套件，避免 argv 收集到全套件本來不跑的檔。
    """
    _argv, directory, test_paths = _python_suite_parts(suite, root)
    rel = test_paths or _pytest_testpaths(os.path.join(root, directory))
    roots = tuple(posixpath.normpath(posixpath.join(directory, t)) + "/" for t in rel)
    return sorted(p for p in selected if p.startswith(roots))


def subset_command(suite: str, root: str, tests: list) -> list:
    """內建 pytest 套件只跑 tests（repo 相對路徑）的命令；路徑改寫為相對 uv --directory 目錄。"""
    argv, directory, _test_paths = _python_suite_parts(suite, root)
    return argv + [posixpath.relpath(t, directory) for t in tests]


def _git(args: list, repo: str):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, env=env, timeout=_GIT_TIMEOUT_SECONDS)


def changed_paths_between(repo: str, old: str, new: str) -> Optional[list]:
    """兩個 commit 間改動的路徑；git 失敗回傳 None（呼叫端須視為需重跑）。"""
    proc = _git(["diff-tree", "-r", "-z", "--name-only", "--no-renames", old, new], repo)
    if proc.returncode != 0:
        return None
    return [p.decode("utf-8", "surrogateescape") for p in proc.stdout.split(b"\0") if p]


def _remove_snapshot(repo: str, path: str) -> None:
    """移除快照；git 移除失敗時退回直接刪目錄，最後 prune 清掉登記。

    本函式在 merge_snapshot 的 finally 內執行。git 逾時或無法啟動時只記錄、不往外拋：
    finally 內穿出的例外會取代閘門本身的結果（綠燈、紅燈或原例外），使回報的原因錯誤。
    """
    _snapshot_git(["worktree", "remove", "--force", path], repo, "改以直接刪除目錄收尾")
    if os.path.lexists(path):
        shutil.rmtree(path, ignore_errors=True)
    _snapshot_git(["worktree", "prune"], repo, "快照的 worktree 登記可能殘留，可手動執行 git worktree prune")
    if os.path.lexists(path):
        _snapshot_warning(repo, f"快照未移除：{path}（請手動刪除後執行 git worktree prune）")


def _snapshot_git(args: list, repo: str, fallback: str) -> None:
    """執行快照清理用的 git 命令；逾時或無法啟動時記錄後回傳，不影響閘門結果。"""
    try:
        _git(args, repo)
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"快照清理 git {' '.join(args[:2])} 失敗（{exc}）；{fallback}")


def _snapshot_warning(repo: str, message: str) -> None:
    """快照清理失敗寫 stderr 與 worktree-merge.log；日誌寫入失敗只再警告一次。"""
    line = f"[合併閘門] WARNING：{message}"
    sys.stderr.write(line + "\n")
    try:
        log = Path(repo) / _LOG_FILE
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] worktree-merge 日誌寫入失敗：{exc}\n")


def _pid_is_dead(pid: int) -> bool:
    """pid 確定不存在才回傳 True；存活、無權限或無法判定一律視為存活。"""
    return slot_gate._pid_gone(pid)


def _sweep_dead_snapshots(repo: str) -> None:
    """清掃 SIGKILL 等不可攔截結束留下的快照：SNAPSHOT_PREFIX 開頭且尾段 pid 已死者。"""
    try:
        proc = _git(["worktree", "list", "--porcelain"], repo)
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"快照殘留清掃略過：git worktree list 失敗（{exc}）")
        return
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if not line.startswith("worktree "):
            continue
        path = line[len("worktree "):]
        name = Path(path).name
        pid_text = name.rsplit("-", 1)[-1]
        if name.startswith(SNAPSHOT_PREFIX) and pid_text.isdigit() and _pid_is_dead(int(pid_text)):
            _snapshot_warning(repo, f"清掃已死行程（pid {pid_text}）殘留的快照：{name}")
            _remove_snapshot(repo, path)


@contextmanager
def merge_snapshot(repo: str, commit: str) -> Iterator[str]:
    """建立合併 commit 的 detached worktree 快照；離開（成功、例外、中斷）時一律移除。"""
    parent = Path(repo) / SNAPSHOT_DIR
    parent.mkdir(parents=True, exist_ok=True)
    _sweep_dead_snapshots(repo)
    path = str(parent / f"{SNAPSHOT_PREFIX}{commit[:12]}-{os.getpid()}")
    try:
        proc = _git(["worktree", "add", "--detach", path, commit], repo)
        if proc.returncode != 0:
            raise RuntimeError(f"建立快照失敗：{proc.stderr.decode('utf-8', 'replace').strip()}")
        yield path
    finally:
        _remove_snapshot(repo, path)


@contextmanager
def _sigterm_as_interrupt() -> Iterator[None]:
    """SIGTERM 轉為 KeyboardInterrupt，使 finally 有機會移除快照；非主執行緒不處理。"""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def _raise(signum, _frame):
        raise KeyboardInterrupt(f"收到 {signal.Signals(signum).name}")

    # Windows 沒有 SIGHUP
    signals = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    previous = {sig: signal.signal(sig, _raise) for sig in signals}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def wrapped_argv(command: list, timeout: int = SUITE_TIMEOUT_SECONDS) -> list:
    """全套件一律經 run-with-timeout（heavy 命令自動取得全機名額）。

    腳本取自本檔所在的樹而非主 checkout：持有者（本檔的 slot_gate）與子程序必須載入同一版
    slot_gate，否則子程序不認得持有標記，會等待持有者自己占用的名額。
    """
    script = str(Path(__file__).resolve().parents[3] / "scripts" / "run-with-timeout.py")
    return [sys.executable, script, str(timeout), "--", *command]


_READ_CHUNK_BYTES = 65536
# 中斷時等包裝程序自行收尾的秒數；須大於 run-with-timeout 終止行程群組的寬限（GRACE_SECONDS）
_STOP_GRACE_SECONDS = 10.0


class SuiteOutcome(tuple):
    """套件執行結果：內容仍是 (結束碼, 合併輸出) 兩個元素，另帶最長靜默秒數 max_silence。

    hung：因無輸出卡住被終止（結束碼為 HANG_RC）；process_snapshot：終止前的程序快照文字。
    """

    max_silence: float
    hung: bool
    process_snapshot: str
    stdout: Optional[str]  # 兩股輸出分開的文字；合併輸出契約不變。執行器沒有分開時為 None
    stderr: str

    def __new__(cls, rc: int, output: str, max_silence: float) -> "SuiteOutcome":
        outcome = super().__new__(cls, (rc, output))
        outcome.max_silence = max_silence
        outcome.hung, outcome.process_snapshot = False, ""
        outcome.stdout, outcome.stderr = None, ""
        return outcome


# ---------- 無輸出卡住判定 ----------
#
# 執行器邊讀邊記：超過門檻沒有任何新輸出（stdout 或 stderr）即判無輸出卡住，記錄程序快照後
# 終止包裝程序（它再終止套件的程序群組）。門檻只查資料表，判定邏輯不因套件而異。
# 結束碼 HANG_RC 是內部值：程序結束碼不會是負千，不與命令或 124～127 相撞。

HANG_RC = -1000
HANG_STATUS = "無輸出卡住"
SILENCE_ENV = "MERGE_GATE_SILENCE_SECONDS"  # 0 停用；正數只覆寫已有門檻的套件
# 套件 -> (全套件綠燈樣本數, 樣本最大靜默秒, 門檻秒)；門檻 = max(300, 3 x 最大靜默)。
# 樣本取自 worktree-merge.log 的 [套件靜默] 行；新增套件只加一列，不改判定邏輯。不在表內者不啟用
SILENCE_THRESHOLDS = {
    "skill:worktree": (15, 30.1, 300.0),
    "hooks": (6, 36.8, 300.0),
    "skill:5w1h-decision": (6, 37.2, 300.0),
    "skill:framework-update-adaptation": (6, 30.1, 300.0),
    "skill:multi-session-orchestration": (6, 30.1, 300.0),
    "skill:strategic-compact": (6, 30.1, 300.0),
    "scripts": (5, 30.1, 300.0),
    "skill:framework-issue": (5, 30.1, 300.0),
    "skill:wrap-decision": (5, 30.1, 300.0),
    "skill:version-bootstrap": (5, 30.1, 300.0),
}
GATE_ONLY_ENV = (BATCH_MAX_ENV, SILENCE_ENV)  # 只給閘門自己讀，不傳進測試子程序
_PARTIAL_SUFFIX = ".partial"
_WATCH_POLL_SECONDS = 0.5
_LAST_LINE_MAX_CHARS = 200


def _env_silence() -> Optional[float]:
    """環境變數的門檻值；未設或不合法回 None（不合法時印警告，不可因此停用判定）。"""
    raw = os.environ.get(SILENCE_ENV)
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
        if not math.isfinite(value) or value < 0:
            raise ValueError(raw)
    except ValueError:
        sys.stderr.write(f"[WARNING] {SILENCE_ENV}={raw!r} 不是 0 以上的有限數字，忽略並沿用既有門檻\n")
        return None
    return value


def silence_limit(suite: str, decl: Declaration = None) -> Optional[float]:
    """套件的無輸出卡住門檻（秒）；None 為不判定。

    順序：環境變數（0 停用；正數只覆寫已有門檻者）> 宣告的 silence_seconds（0 停用）> 內建資料 > 不啟用。
    """
    declared = ((decl or {}).get(suite) or {}).get("silence_seconds")
    if declared is not None:
        base = declared or None
    else:
        base = SILENCE_THRESHOLDS[suite][2] if suite in SILENCE_THRESHOLDS else None
    override = _env_silence()
    if override == 0 or base is None:
        return None
    return override if override is not None else base


_TEST_ID_LINE = re.compile(r"^\S+::\S+\s*$")


def last_started_test(output: str) -> Optional[str]:
    """pytest -v 輸出中最後開始而未結束的測試：測試名先印出，結果接在同一行，沒有結果的最後一行即是。"""
    lines = [ln for ln in output.splitlines() if ln.strip()]
    if lines and _TEST_ID_LINE.match(lines[-1]):
        return lines[-1].strip()
    return None


def last_output_line(output: str) -> str:
    """最後一個非空行；單行、不含全形「｜」（結果行以它分欄），過長截斷。"""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    if not lines:
        return ""
    return lines[-1].replace("｜", "|")[:_LAST_LINE_MAX_CHARS]


_PS_COLUMNS = "pid,ppid,pgid,stat,time,etime,command"


def _ps_listing() -> str:
    proc = subprocess.run(["ps", "-axo", _PS_COLUMNS], capture_output=True, text=True, errors="replace",
                          timeout=_MEMORY_PROBE_TIMEOUT_SECONDS)
    if proc.returncode != 0:
        raise OSError(proc.stderr.strip() or f"ps exit {proc.returncode}")
    return proc.stdout


def process_snapshot(root_pid: int) -> str:
    """root_pid 與其全部後代的 ps 列（pid、ppid、pgid、狀態、CPU 時間、已執行時間、命令）。

    ps 失敗時回傳說明原因的一行，不拋例外：呼叫端仍須終止程序。
    """
    try:
        listing = _ps_listing()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"ps 失敗，未取得程序快照：{exc}"
    rows = {}
    for line in listing.splitlines()[1:]:
        parts = line.split(None, 6)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            rows[int(parts[0])] = (int(parts[1]), line.strip())
    family, frontier = {root_pid}, [root_pid]
    while frontier:
        parent = frontier.pop()
        for pid, (ppid, _line) in rows.items():
            if ppid == parent and pid not in family:
                family.add(pid)
                frontier.append(pid)
    body = [rows[pid][1] for pid in sorted(family) if pid in rows]
    return "\n".join(["pid ppid pgid stat time etime command", *body]) if body else "ps 沒有列出該程序"


class _SilenceClock:
    """記錄相鄰兩次輸出的最長間隔；建立時起算，兩條讀取執行緒共用。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last = time.monotonic()
        self.longest = 0.0

    def touch(self) -> None:
        with self._lock:
            now = time.monotonic()
            self.longest = max(self.longest, now - self._last)
            self._last = now

    def idle(self) -> float:
        """距最近一次輸出（或建立）已過的秒數。"""
        with self._lock:
            return time.monotonic() - self._last


class _PartialSink:
    """輸出旁置檔（<路徑>.partial）：每塊輸出即時寫入並送出，逾時或中斷時也看得到停在哪裡。

    開檔或寫入失敗只警告並停用旁置檔，不影響套件結果。
    """

    def __init__(self, path: Optional[str]) -> None:
        self._lock = threading.Lock()
        self._fh = None
        if not path:
            return
        try:
            target = Path(path + _PARTIAL_SUFFIX)
            target.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(target, "wb")
        except OSError as exc:
            sys.stderr.write(f"[WARNING] merge-gate 輸出旁置檔開啟失敗，本次不留旁置檔：{exc}\n")

    def write(self, chunk: bytes) -> None:
        with self._lock:
            if self._fh is None:
                return
            try:
                self._fh.write(chunk)
                self._fh.flush()
            except OSError as exc:
                sys.stderr.write(f"[WARNING] merge-gate 輸出旁置檔寫入失敗，停止寫入：{exc}\n")
                self._fh.close()
                self._fh = None

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                self._fh.close()
                self._fh = None


def _drain(stream, chunks: list, clock: _SilenceClock, failures: list, sink: Optional[_PartialSink] = None) -> None:
    """逐塊讀到 EOF；有資料即讀出，不等填滿一塊。失敗放進 failures，由 default_runner 拋出。"""
    try:
        with stream:
            while True:
                chunk = os.read(stream.fileno(), _READ_CHUNK_BYTES)
                if not chunk:
                    return
                clock.touch()
                chunks.append(chunk)
                if sink is not None:
                    sink.write(chunk)
    except BaseException as exc:  # 執行緒內的例外不會自己傳回主執行緒
        failures.append(exc)


def _decode(chunks: list) -> str:
    """整段一次解碼（多位元組字元可能跨塊）；編碼與換行轉換同 subprocess 的 text=True。"""
    return io.TextIOWrapper(io.BytesIO(b"".join(chunks)), errors="replace").read()


def _stop_process(proc: subprocess.Popen) -> None:
    """先 SIGTERM，讓包裝程序終止它另開的行程群組；寬限後仍在才 SIGKILL。返回時已回收。"""
    try:
        proc.terminate()
        proc.wait(timeout=_STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        sys.stderr.write(f"[WARNING] 套件程序 {proc.pid} 收到 SIGTERM 後 {_STOP_GRACE_SECONDS:g} 秒未結束，"
                         "改以 SIGKILL 終止；它啟動的程序可能殘留\n")
    finally:  # 等待期間再次中斷也走這裡
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def _watch(readers: list, clock: _SilenceClock, proc: subprocess.Popen, limit: Optional[float]) -> tuple:
    """等讀取執行緒結束；靜默超過 limit 即記錄程序快照並終止。回 (是否卡住, 程序快照)。"""
    poll = _WATCH_POLL_SECONDS if limit is None else min(_WATCH_POLL_SECONDS, limit / 4)
    while True:
        for reader in readers:
            reader.join(timeout=poll)
        if not any(reader.is_alive() for reader in readers):
            return False, ""
        if proc.poll() is not None:
            # 主程序已結束：結束碼是真的。逃出程序群組的孫程序仍握著管線時，讀取只再等寬限時間，不判卡住
            for reader in readers:
                reader.join(timeout=_STOP_GRACE_SECONDS)
            return False, ""
        if limit is not None and clock.idle() > limit:
            snapshot = process_snapshot(proc.pid)  # 先取快照再終止：終止後後代已不在
            _stop_process(proc)
            for reader in readers:  # 終止後管線關閉；逃出群組的孫程序若仍持有管線，不無限等待
                reader.join(timeout=_STOP_GRACE_SECONDS)
            return True, snapshot


def default_runner(argv: list, cwd: str, silence_limit: Optional[float] = None,
                   output_path: Optional[str] = None) -> SuiteOutcome:
    """真實執行；回傳 (結束碼, stdout+stderr) 並附最長靜默。子行程帶閘門標記，供狀態檔寫入登記辨識來源。

    最長靜默含啟動到第一塊輸出、最後一塊輸出到程序結束。
    silence_limit：超過此秒數沒有新輸出即判無輸出卡住（結束碼 HANG_RC，hung 為 True），None 不判定。
    output_path：輸出邊跑邊寫入 <路徑>.partial；保留或移除由呼叫端依結果決定（中斷時保留）。
    """
    # 閘門自己的設定不傳進測試：測試內若再跑閘門（如批次測試），會被 BATCH_MAX=1 等值改變行為。只動子程序環境
    env = {**{k: v for k, v in os.environ.items() if k not in GATE_ONLY_ENV}, state_write_ledger.GATE_MARKER_ENV: "1"}
    out, err, failures = [], [], []
    clock = _SilenceClock()
    sink = _PartialSink(output_path)
    proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    try:
        readers = [threading.Thread(target=_drain, args=(stream, chunks, clock, failures, sink), daemon=True)
                   for stream, chunks in ((proc.stdout, out), (proc.stderr, err))]
        for reader in readers:
            reader.start()
        hung, snapshot = _watch(readers, clock, proc, silence_limit)
        if failures:  # 輸出不完整，不得照用結束碼
            raise failures[0]
        rc = HANG_RC if hung else proc.wait()
    except BaseException:  # 中斷或讀取失敗：不留下子程序，原樣再拋
        _stop_process(proc)
        raise
    finally:
        sink.close()
    clock.touch()
    outcome = SuiteOutcome(rc, _decode(out) + _decode(err), clock.longest)
    outcome.hung, outcome.process_snapshot = hung, snapshot
    outcome.stdout, outcome.stderr = _decode(out), _decode(err)
    return outcome


default_runner.watches_silence = True  # _run_suites 只對宣告此屬性的執行器傳 silence_limit 與 output_path


def declared_patterns(suite: str, decl: Declaration) -> tuple:
    """宣告套件的 (summary, failure) 正規式；未宣告或未填為 None。"""
    entry = (decl or {}).get(suite) or {}
    return entry.get("summary"), entry.get("failure")


def _failed_items(output: str, failure: Optional["re.Pattern"] = None) -> list:
    """從輸出摘出失敗項：宣告的 failure 正規式優先；否則 pytest／flutter 規則（含 E 行）；再退回輸出尾段。"""
    lines = output.splitlines()
    if failure is not None:
        declared = [ln.strip() for ln in lines if failure.search(ln)]
        if declared:
            return declared[:_FAILED_ITEMS_MAX]
    items = [ln.strip() for ln in lines if ln.startswith("FAILED ") or "[E]" in ln]
    items += [ln.rstrip() for ln in lines if ln.startswith("E  ")]
    if not items:
        # 排除 run-with-timeout 的名額等待訊息（接在測試輸出之後，會被誤當成失敗資訊）
        body = [ln for ln in lines if ln.strip() and not ln.startswith("run-with-timeout:")]
        if not body:
            return ["未能抽取失敗名稱：輸出為空"]
        items = ["未能抽取失敗名稱，以下為輸出尾段"] + body[-_OUTPUT_TAIL_LINES:]
    return items[:_FAILED_ITEMS_MAX]


_FAILURE_DIR = ".claude/logs/merge-gate-failures"
_MEMORY_PROBE_TIMEOUT_SECONDS = 10
_PAGEOUTS_LINE = re.compile(r"^Pageouts:\s*(\d+)", re.MULTILINE)
_MEMORY_FREE_LINE = re.compile(r"^System-wide memory free percentage:.*$", re.MULTILINE)


def _probe(argv: list) -> str:
    """執行唯讀記憶體探針；取不到（非 macOS、命令缺、逾時）回空字串並寫 stderr，不影響閘門判定。"""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                              timeout=_MEMORY_PROBE_TIMEOUT_SECONDS)
        return proc.stdout or ""
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"[WARNING] merge-gate 記憶體快照 {argv[0]} 取得失敗（fail-open）：{exc}\n")
        return ""


def memory_snapshot() -> str:
    """紅燈當下的 memory_pressure 摘要與 vm_stat pageouts 計數，供比對失敗時點是否落在換頁激增時段。"""
    pressure = _MEMORY_FREE_LINE.search(_probe(["memory_pressure"]))
    pageouts = _PAGEOUTS_LINE.search(_probe(["vm_stat"]))
    swap = _probe(["sysctl", "vm.swapusage"]).strip()
    return (f"memory_pressure: {pressure.group(0).strip() if pressure else '取不到'}\n"
            f"vm_stat pageouts: {pageouts.group(1) if pageouts else '取不到'}\n"
            f"swap: {swap or '取不到'}")


def failure_output_path(log_root: str, tag: str, suite: str) -> str:
    """失敗細節旁置檔的正式路徑；執行中的輸出寫在同名加 .partial 的檔。"""
    safe_suite = re.sub(r"[^A-Za-z0-9_.-]", "_", suite)
    return str(Path(log_root) / _FAILURE_DIR / f"{tag[:12]}-{safe_suite}.log")


def discard_partial(path: str) -> None:
    """移除 <路徑>.partial；不存在視為已清；移除失敗只警告。"""
    if not path:
        return
    try:
        Path(path + _PARTIAL_SUFFIX).unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(f"[WARNING] merge-gate 輸出旁置檔 {path}{_PARTIAL_SUFFIX} 移除失敗：{exc}\n")


def save_failure_output(log_root: str, tag: str, suite: str, rc: int, output: str, snapshot: str = "") -> str:
    """紅燈、卡住、逾時時把全輸出（附記憶體快照與程序快照）寫入旁置檔，回傳路徑；寫入失敗回空字串（只警告）。

    寫入成功即移除同名的 .partial；失敗時保留 .partial，輸出不致遺失。
    """
    if not log_root:
        sys.stderr.write("[WARNING] merge-gate 無 log_root，略過失敗細節旁置檔\n")
        return ""
    path = Path(failure_output_path(log_root, tag, suite))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        header = (f"# suite={suite} exit={rc} time={time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
                  f"{memory_snapshot()}\n")
        if snapshot:
            header += f"---- 程序快照（終止前） ----\n{snapshot}\n"
        path.write_text(header + "---- 全輸出 ----\n" + output, encoding="utf-8")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] merge-gate 失敗細節旁置檔寫入失敗：{exc}\n")
        return ""
    discard_partial(str(path))
    return str(path)


FAILURE_REF_NAMESPACE = "refs/merge-gate-failures"
FAILURE_REF_RETENTION_SECONDS = 30 * 24 * 3600
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


def _prune_failure_refs(repo: str, now: float) -> None:
    """刪除 committer date 超過保留期的 ref；失敗只警告。"""
    listing = _git(["for-each-ref", "--format=%(refname) %(committerdate:unix)", FAILURE_REF_NAMESPACE], repo)
    if listing.returncode != 0:
        raise OSError(listing.stderr.decode(errors="replace").strip() or "for-each-ref 失敗")
    for line in listing.stdout.decode().splitlines():
        name, _, stamp = line.partition(" ")
        if stamp.isdigit() and now - int(stamp) > FAILURE_REF_RETENTION_SECONDS:
            _git(["update-ref", "-d", name], repo)


def preserve_failure_commit(repo: str, commit: str, now: Optional[float] = None) -> str:
    """紅燈時建 refs/merge-gate-failures/<sha> 保住合併 commit（gc 後仍可回放），回傳 ref 名。

    建立失敗回空字串並寫 stderr 與 worktree-merge.log（fail-open，不改變閘門結果）；
    建立後順手清理超過 30 天的舊 ref，清理失敗只警告。
    """
    if not _FULL_SHA.fullmatch(commit or ""):
        return ""
    ref = f"{FAILURE_REF_NAMESPACE}/{commit}"
    try:
        proc = _git(["update-ref", ref, commit], repo)
        if proc.returncode != 0:
            raise OSError(proc.stderr.decode(errors="replace").strip() or f"exit {proc.returncode}")
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"紅燈合併 commit 保留 ref {ref} 建立失敗（{exc}）；gc 後該 commit 可能不可回放")
        return ""
    try:
        _prune_failure_refs(repo, time.time() if now is None else now)
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"過期 {FAILURE_REF_NAMESPACE} 清理失敗（{exc}）")
    return ref


def _rc_reason(suite: str, rc: int, output: str, detail_path: str = "",
               failure: Optional["re.Pattern"] = None, ref: str = "") -> str:
    if rc == 125:
        return f"[{suite}] {SLOT_WAIT_TIMEOUT_TEXT}，全套件未執行"
    reason = f"[{suite}] 全套件紅燈（exit {rc}），失敗項：\n  " + "\n  ".join(_failed_items(output, failure))
    if detail_path:
        reason += f"\n  全輸出與記憶體快照：{detail_path}"
    if ref:
        reason += f"\n  合併 commit 回放 ref：{ref}"
    return reason


def _hang_cause(limit: Optional[float]) -> str:
    shown = f"{limit:g} 秒" if limit is not None else "未知"
    return f"無輸出卡住（超過門檻 {shown}沒有新輸出，已記錄程序快照並終止程序群組）"


TIMEOUT_CAUSE = f"全套件逾時（{SUITE_TIMEOUT_SECONDS} 秒，總時長逾時）"


def tail_streams(outcome, output: str) -> tuple:
    """(判斷最後開始測試的文字, 取最後一行的文字)：以 stdout 為先（pytest -v 的測試名在 stdout，
    stderr 常有名額排隊提示）；最後一行在 stdout 無內容時才取 stderr。執行器沒有分開兩股輸出時用合併輸出。"""
    stdout = getattr(outcome, "stdout", None)
    if stdout is None:
        return output, output
    stderr = getattr(outcome, "stderr", "")
    return stdout, stdout if stdout.strip() else (stderr if stderr.strip() else output)


def _undetermined_reason(suite: str, streams: tuple, detail_path: str, cause: str, started_test: bool) -> str:
    """未判定的理由：標記起頭；寫明原因、最後開始而未結束的測試、最後一行與旁置檔。streams 見 tail_streams。"""
    lines = [f"{UNDETERMINED_MARKER} [{suite}] {cause}；測試沒有跑出結果，不是紅燈，不歸咎任何一張票"]
    started = last_started_test(streams[0]) if started_test else None
    if started:
        lines.append(f"  最後開始而未結束的測試：{started}")
    last = last_output_line(streams[1])
    if last:
        lines.append(f"  最後一行輸出：{last}")
    if detail_path:
        lines.append(f"  輸出旁置檔（含程序快照）：{detail_path}")
    return "\n".join(lines)


def _hang_summary(lead: str, streams: tuple, started_test: bool) -> str:
    """結果行的摘要欄：無輸出卡住與總時長逾時共用，lead 為原因；附最後開始的測試與最後一行；單行、不含「｜」。"""
    started = last_started_test(streams[0]) if started_test else None
    parts = [lead]
    if started:
        parts.append(f"最後開始的測試 {started}")
    parts.append(f"最後一行：{last_output_line(streams[1]) or '無輸出'}")
    return "；".join(parts)


def _with_verbose(command: list) -> list:
    """在 pytest 之後插入 -v（測試路徑仍在命令尾端）。"""
    if "pytest" not in command:
        return command + ["-v"]
    idx = command.index("pytest") + 1
    return command[:idx] + ["-v"] + command[idx:]


def _is_builtin_pytest(suite: str, snapshot: str, decl: Declaration) -> bool:
    """內建 pytest 套件（hooks／scripts／skill:<名稱>），且未被專案宣告取代。"""
    return not (decl is not None and suite in decl) and _python_suite_parts(suite, snapshot) is not None


def _ensure_artifacts(suite: str, snapshot: str, project_root: str, runner: SuiteRunner) -> str:
    """缺 gitignored 生成產物時先生成；生成失敗或仍缺則回傳指名缺漏的理由，否則空字串。"""
    for artifact, generator in declared_artifacts(suite, load_declaration(snapshot), snapshot):
        if os.path.exists(os.path.join(snapshot, artifact)):
            continue
        rc, out = runner(wrapped_argv(generator), snapshot)
        if rc == 124:  # 生成命令總時長逾時：沒有結果，與套件逾時同為未判定
            return _undetermined_reason(suite, (out, out), "", f"生成產物 {artifact} 的命令逾時（{SUITE_TIMEOUT_SECONDS} 秒）",
                                        False)
        if rc == 125:  # 生成命令等不到名額：同套件的名額等待逾時，不是缺產物的紅燈
            return _rc_reason(suite, rc, out)
        if rc != 0 or not os.path.exists(os.path.join(snapshot, artifact)):
            tail = out.strip().splitlines()[-3:]
            return (f"[{suite}] 快照缺生成產物 {artifact}，生成命令 {' '.join(generator)} 失敗"
                    f"（exit {rc}）：{' / '.join(tail)}")
    return ""


_SUMMARY_PATTERNS = (
    re.compile(r"\d+ (?:passed|failed|error)[^\n]*"),  # pytest 摘要行
    re.compile(r"[^\n]*All tests passed[^\n]*"),  # flutter 全綠
    re.compile(r"[^\n]*Some tests failed[^\n]*"),  # flutter 紅燈
)
_LOG_FILE = ".claude/logs/worktree-merge.log"


_FAIL_WORDS = re.compile(r"\b(?:failed|errors?)\b|Some tests failed", re.IGNORECASE)


def _summary_lines(lines: list, summary: Optional["re.Pattern"]) -> list:
    """依序收集全部摘要行；宣告的 summary 正規式有命中時只用它。"""
    groups = [[summary], list(_SUMMARY_PATTERNS)] if summary is not None else [list(_SUMMARY_PATTERNS)]
    for group in groups:
        found = [m.group(0).strip(" =") for ln in lines for p in group for m in [p.search(ln)] if m]
        if found:
            return found
    return []


def summarize_output(output: str, summary: Optional["re.Pattern"] = None, rc: Optional[int] = None) -> str:
    """彙總全部測試摘要行，任一檔失敗即以失敗為準（多檔輸出不取最後一個通過行）；取不到回傳「無摘要」。

    rc 非 0（且非逾時 124／名額逾時 125）而摘要只含通過行時附註結束碼。回傳維持單行、不含全形「｜」。
    """
    found = _summary_lines(output.strip().splitlines(), summary)
    if not found:
        return "無摘要"
    failed = [s for s in found if _FAIL_WORDS.search(s)]
    if failed:
        note = f"（共 {len(failed)} 個失敗摘要行）" if len(failed) > 1 else ""
        return failed[-1] + note
    if rc not in (None, 0, 124, 125):
        return f"{found[-1]}（結束碼 {rc}，摘要行未顯示失敗）"
    return found[-1]


# 名額預估：各套件取日誌中最近 N 筆綠燈耗時的中位數；無資料用預設值（依 2026-10-15 實測，保守取偏高）
ESTIMATE_SAMPLE_COUNT = 5
_LOG_TAIL_BYTES = 256 * 1024  # 只讀日誌尾段，避免日誌長大後每次合併都全檔解析
_DEFAULT_SUITE_SECONDS = {SUITE_FLUTTER: 600.0, SUITE_HOOKS: 230.0, SUITE_SCRIPTS: 60.0, "skill:ticket": 580.0}
_DEFAULT_SKILL_SECONDS = 120.0
_GREEN_LINE = re.compile(r"\[合併前測試\] 套件 (\S+)：綠燈｜.*｜耗時 ([0-9.]+)s")


def default_suite_seconds(suite: str) -> float:
    return _DEFAULT_SUITE_SECONDS.get(suite, _DEFAULT_SKILL_SECONDS)


def _recent_green_seconds(log_root: str) -> dict:
    """worktree-merge.log 尾段中各套件的綠燈耗時（時間序）；日誌不存在或不可讀回空 dict。"""
    log = Path(log_root) / _LOG_FILE
    try:
        with open(log, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(fh.tell() - _LOG_TAIL_BYTES, 0))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return {}  # 無日誌：全部用預設值
    out: dict = {}
    for m in _GREEN_LINE.finditer(text):
        out.setdefault(m.group(1), []).append(float(m.group(2)))
    return out


def suite_estimate_seconds(suites: list, log_root: str) -> float:
    """各套件近期綠燈耗時中位數加總；某套件無歷史則用其預設值。"""
    history = _recent_green_seconds(log_root)
    total = 0.0
    for suite in suites:
        samples = history.get(suite, [])[-ESTIMATE_SAMPLE_COUNT:]
        total += statistics.median(samples) if samples else default_suite_seconds(suite)
    return total


def _suite_result_line(suite: str, status: str, summary: str, seconds: float) -> str:
    return f"[合併前測試] 套件 {suite}：{status}｜{summary}｜耗時 {seconds:.1f}s"


def _load_now() -> str:
    """最近 1 分鐘的系統負載；平台不支援（Windows 沒有此函式）或取不到時回「無」。"""
    try:
        return f"{os.getloadavg()[0]:.2f}"
    except (AttributeError, OSError):  # 負載只供判讀靜默值，缺值以「無」寫進同一行日誌
        return "無"


def _silence_line(suite: str, full: bool, silence: Optional[float], seconds: float,
                  load_before: str, load_after: str, status: str) -> str:
    """靜默紀錄行；前綴與結果行不同，名額預估不會取到它。silence 為 None 表示執行器未量測。"""
    measured = "未量測" if silence is None else f"{silence:.1f}s"
    return (f"[套件靜默] 套件 {suite}｜{'全套件' if full else '子集'}｜最長靜默 {measured}"
            f"｜耗時 {seconds:.1f}s｜負載 {load_before}/{load_after}｜{status}")


def _emit_result(log_root: str, line: str) -> None:
    """結果行同時寫 stdout 與 worktree-merge.log；日誌寫入失敗只警告，不影響閘門判定。"""
    print(line)
    if not log_root:
        sys.stderr.write("[WARNING] worktree-merge 無 log_root，結果行未寫日誌\n")
        return
    _append_log(log_root, line)


def _append_log(log_root: str, line: str) -> None:
    """附時間寫入 worktree-merge.log；失敗只警告。"""
    try:
        log = Path(log_root) / _LOG_FILE
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] worktree-merge 日誌寫入失敗：{exc}\n")


_STATUS_BY_RC = {0: "綠燈", 124: "逾時", 125: "名額等待逾時", HANG_RC: HANG_STATUS}

# 閘門開始／結束行：前綴與套件結果行（[合併前測試]）刻意不同，名額預估只認後者
GATE_LINE_PREFIX = "[合併閘門]"
COMMIT_UNLOCATED = "未定位"  # 本票 merge commit 找不到時的回報值（不以 target tip 代替）
GATE_WRITTEN, GATE_REFUSED, GATE_RED, GATE_TIMEOUT, GATE_ABORTED = "寫入", "拒絕", "紅燈", "逾時", "中止"
GATE_UNDETERMINED = "未判定"  # 無輸出卡住或總時長逾時：測試沒有跑出結果，不是紅燈
GATE_PRECHECK_CONFLICT = "預檢衝突"
GATE_PRECHECK_CLEAR = "無衝突"
_TIMEOUT_MARKERS = ("全套件逾時", SLOT_WAIT_TIMEOUT_TEXT)
_RED_MARKER = "全套件紅燈"


class SlotWaitRefused(RuntimeError):
    """名額等待未取得（預估拒絕、等待逾時、收到訊號）：預期內結果，由呼叫端轉成結束碼，不是故障。"""

    def __init__(self, exit_code: int):
        super().__init__(f"等待本機名額失敗（exit {exit_code}）")
        self.exit_code = exit_code


def gate_result_label(error: str) -> str:
    """合併失敗理由 -> 結果類別（未判定／紅燈／逾時／中止）；理由文字由本模組 _rc_reason 與 _undetermined_reason 產生。

    逾時只剩名額等待逾時（125）：總時長逾時（124）與無輸出卡住一併為未判定。
    """
    if is_undetermined(error):
        return GATE_UNDETERMINED
    if any(marker in error for marker in _TIMEOUT_MARKERS):
        return GATE_TIMEOUT
    if _RED_MARKER in error:
        return GATE_RED
    return GATE_ABORTED


def gate_line(phase: str, target: str, branch: str, commit: str, result: Optional[str] = None,
              batch: str = "") -> str:
    """閘門開始／結束行。commit：開始行為 base HEAD，結束行寫入時為合併 commit、其餘仍為 base HEAD。

    batch 非空：本票屬該批次（領導者與跟隨者共用同一識別字串）。
    """
    tail = f"｜結果 {result}" if result else ""
    if batch:
        tail += f"｜批次 {batch}"
    return f"{GATE_LINE_PREFIX} {phase}｜target {target}｜分支 {branch}｜commit {commit[:12]}{tail}"


def emit_gate_line(log_root: str, line: str) -> None:
    _emit_result(log_root, line)


def _run_suites(suites: list, snapshot: str, project_root: str, runner: SuiteRunner,
                log_root: Optional[str] = None, on_green: Optional[Callable[[str], None]] = None,
                tag: str = "nocommit", paths: Optional[list] = None, subsets: Optional[dict] = None) -> str:
    """依序跑各套件；任一紅燈即停。每個套件結束輸出一行結果（含紅燈、逾時、中斷）。回傳空字串表示全綠。

    on_green：套件綠燈時立即回呼，後面套件紅燈時前面已綠者仍可記錄供重試沿用。
    subsets：plan_test_subsets 的結果 {套件: 測試檔}；列在其中的套件只跑這些檔，其餘跑全套件。
    """
    log_root = log_root or project_root
    for suite in suites:
        decl = load_declaration(snapshot)
        files = existing_changed_files(suite, decl, paths or [], snapshot)
        if files is not None and not files:
            _emit_result(log_root, _suite_result_line(
                suite, "免跑", "符合 changed_files 的改動檔皆已刪除，無檔可檢查", 0.0))
            if on_green:
                on_green(suite)
            continue
        missing = _ensure_artifacts(suite, snapshot, project_root, runner)
        if missing:
            return missing
        summary_pat, failure_pat = declared_patterns(suite, decl)
        load_before = _load_now()
        start = time.monotonic()
        try:
            subset = (subsets or {}).get(suite)
            if subset:
                command = subset_command(suite, snapshot, subset)
            else:
                command = suite_command(suite, snapshot) if files is None else suite_command(suite, snapshot, files)
            builtin = _is_builtin_pytest(suite, snapshot, decl)
            if builtin:  # -v：測試名在執行前先印出，卡住時沒有結果的最後一行即是最後開始的測試
                command = _with_verbose(command)
            limit = silence_limit(suite, decl)
            partial_path = failure_output_path(log_root, tag, suite) if log_root else ""
            options = ({"silence_limit": limit, "output_path": partial_path or None}
                       if getattr(runner, "watches_silence", False) else {})
            outcome = runner(wrapped_argv(command), snapshot, **options)
            rc, out = outcome
        except BaseException:  # 中斷也留一行紀錄後原樣再拋，讓上層清快照；.partial 保留供查看停在哪裡
            _emit_result(log_root, _suite_result_line(suite, "中斷", "無摘要", time.monotonic() - start))
            raise
        seconds, status = time.monotonic() - start, _STATUS_BY_RC.get(rc, "紅燈")
        if rc == HANG_RC:
            shown = f"{limit:g} 秒" if limit is not None else "未知"
            summary = _hang_summary(f"無輸出超過門檻 {shown}", tail_streams(outcome, out), builtin)
        elif rc == 124:
            summary = _hang_summary(f"總時長逾時 {SUITE_TIMEOUT_SECONDS} 秒", tail_streams(outcome, out), builtin)
        else:
            summary = summarize_output(out, summary_pat, rc)
        _emit_result(log_root, _suite_result_line(suite, status, summary, seconds))
        if log_root:
            # 只檢查改動檔（files）與子集同樣不是全套件，不得混入全套件樣本
            _append_log(log_root, _silence_line(suite, not subset and files is None,
                                                getattr(outcome, "max_silence", None), seconds,
                                                load_before, _load_now(), status))
        if rc == 0 or rc == 125:  # 綠燈與名額等待逾時沒有輸出可留
            discard_partial(partial_path)
        if rc != 0:
            red = rc not in (124, 125, HANG_RC)
            detail = save_failure_output(log_root, tag, suite, rc, out, getattr(outcome, "process_snapshot", "")) \
                if rc != 125 else ""
            if rc in (124, HANG_RC):
                cause = _hang_cause(limit) if rc == HANG_RC else TIMEOUT_CAUSE
                return _undetermined_reason(suite, tail_streams(outcome, out), detail, cause, builtin)
            ref = preserve_failure_commit(log_root, tag) if red else ""
            return _rc_reason(suite, rc, out, detail, failure_pat, ref)
        if on_green:
            on_green(suite)
    return ""


# ---------- 套件前後比對主 checkout 的 .claude/state ----------
#
# 快照 worktree 內跑的測試若經 get_shared_state_root 解析到主 checkout，會把假資料寫進真實狀態檔，
# 套件全綠時污染隨合併靜默留下。閘門於跑套件前後各取一次狀態目錄快照，有差異時依寫入登記
# （lib/state_write_ledger.py）判歸屬：能證明全由並行 session 寫入才放行，其餘判紅並列檔名。
STATE_DIR = ".claude/state"
# 他線 session 層 hook 隨時寫入、與本次套件無關的檔（來源：hook-health-monitor.py 於 SessionStart 寫入；
# 讀取端 lib/hook_health.py）。其餘狀態檔（如 framework-issue-*.json）由 CLI 寫入，靠登記判歸屬。
STATE_WRITER_EXCLUDES = frozenset({"last-session-start.marker"})
STATE_WRITE_MESSAGE = "[狀態污染] 測試寫入了主 checkout 的狀態檔（.claude/state）："
STATE_UNKNOWN_MESSAGE = ("[狀態變動] 來源未定：套件執行期間主 checkout 的狀態檔（.claude/state）有變動，"
                         "寫入登記無法證明是並行 session 所為：")
# 不可只叫人重跑：測試若只在檔案不存在時寫入，第一次的假資料會成為重跑的基準而過關
STATE_UNKNOWN_HINT = "先檢查所列檔案有沒有測試假資料，確認內容正確再重跑合併；重跑仍判紅時，檢查測試是否直接寫入該檔。\n"
STATE_EXTERNAL_MESSAGE = "[合併前測試] INFO：狀態檔由並行 session 寫入，不影響判定："
_STATE_TMP_SUFFIX = ".tmp"  # 登記檔模組先寫 <檔名>.tmp 再 os.replace，快照可能落在中間


def state_snapshot(repo: str) -> dict:
    """主 checkout 狀態目錄下各檔 {相對路徑: (大小, mtime_ns, sha256)}；排除清單內的檔不計；目錄不存在回空。"""
    root = Path(repo) / STATE_DIR
    snap = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if rel in STATE_WRITER_EXCLUDES:
            continue
        try:
            if not path.is_file():
                continue
            stat = path.stat()
            snap[rel] = (stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
        except OSError as exc:  # 讀不到的檔以不可比對標記保守計入，避免靜默漏判
            sys.stderr.write(f"merge-gate: 狀態檔快照讀取失敗 {rel}：{exc}\n")
            snap[rel] = ("unreadable", str(exc), "")
    return snap


def state_changes(before: dict, after: dict) -> list:
    """前後快照的新增、刪除、變動檔名（排序）。"""
    return sorted(rel for rel in before.keys() | after.keys() if before.get(rel) != after.get(rel))


class StateAttribution(NamedTuple):
    """變動檔依來源分組；tests 與 unknown 任一非空即判紅。note 為登記檔不可用的原因。"""

    tests: list
    unknown: list
    external: list
    note: str = ""


def ledger_offset(repo: str) -> Optional[int]:
    """套件開始前的登記檔大小；取不到回 None，之後有變動時一律判來源未定。"""
    try:
        return state_write_ledger.ledger_size(Path(repo))
    except OSError as exc:
        sys.stderr.write(f"merge-gate: 狀態檔寫入登記大小讀取失敗：{exc}\n")
        return None


def _chain_reaches(entries: list, start: Optional[str], end: Optional[str]) -> bool:
    """未標記登記能否由套件前雜湊逐筆接到套件後雜湊（至少一筆）。

    接不上的登記略過而不改變目前位置，所以直接寫入的內容不會因後續登記而被接受；
    到達 end 後即成立，容忍其後已登記、尚未落地的項目。
    """
    current = start
    for entry in entries:
        if entry["before"] != current:
            continue
        current = entry["after"]
        if current == end:
            return True
    return False


def _snapshot_hash(snap: dict, rel: str) -> Optional[str]:
    """快照中的雜湊；檔案不存在為 None，讀不到為空字串（不等於任何登記）。"""
    return snap[rel][2] if rel in snap else None


def _written_by_sessions(rel: str, entries: list, before: dict, after: dict) -> bool:
    start, end = _snapshot_hash(before, rel), _snapshot_hash(after, rel)
    if rel.endswith(_STATE_TMP_SUFFIX):  # 暫存檔沒有自己的登記：出現過的內容都須是某筆登記的寫入內容
        registered = {entry["after"] for entry in entries}
        return all(value in registered for value in (start, end) if value is not None)
    return end is not None and _chain_reaches(entries, start, end)


def classify_state_changes(repo: str, before: dict, after: dict, offset: Optional[int]) -> StateAttribution:
    """依寫入登記把套件期間的狀態檔變動分成測試、來源未定、並行 session 三組。"""
    changed = state_changes(before, after)
    if not changed:
        return StateAttribution([], [], [])
    if offset is None:
        return StateAttribution([], changed, [], "套件開始前讀不到登記檔")
    try:
        earlier, window = state_write_ledger.read_entries(Path(repo), offset)
    except state_write_ledger.LedgerError as exc:
        return StateAttribution([], changed, [], str(exc))
    result = StateAttribution([], [], [])
    for rel in changed:
        name = rel[:-len(_STATE_TMP_SUFFIX)] if rel.endswith(_STATE_TMP_SUFFIX) else rel
        mine = [entry for entry in window if entry["file"] == name]
        if any(entry["gate"] for entry in mine):  # 只看起點之後：歷史標記不影響本次
            result.tests.append(rel)
            continue
        # 起點前最後一筆可能已登記而在套件期間才落地
        last = [entry for entry in earlier if entry["file"] == name][-1:]
        usable = [entry for entry in last if not entry["gate"]] + mine
        (result.external if _written_by_sessions(rel, usable, before, after) else result.unknown).append(rel)
    return result


def _state_list(rels: list) -> str:
    return "".join(f"  - {STATE_DIR}/{rel}\n" for rel in rels)


def _state_violation(attribution: StateAttribution) -> str:
    """判紅理由；全部歸給並行 session 或沒有變動時為空字串。"""
    text = ""
    if attribution.tests:
        text += f"{STATE_WRITE_MESSAGE}\n{_state_list(attribution.tests)}"
    if attribution.unknown:
        note = f"（登記檔不可用：{attribution.note}）\n" if attribution.note else ""
        text += f"{STATE_UNKNOWN_MESSAGE}\n{_state_list(attribution.unknown)}{note}{STATE_UNKNOWN_HINT}"
    return text


_PERIODIC_DEFAULT = object()  # MergeGate 未指定 periodic 時：依 PERIODIC_ENV 決定是否啟用預設的定期全套件


# ---------- 未判定的後續：單獨重送指令與同一分支的連續次數 ----------
#
# 連續次數以分支名與分支 sha 記錄：分支有新提交即重新計算，得到紅或綠即清除。只提示不判定元凶。

UNDETERMINED_BRANCH_FILE = ".claude/logs/merge-gate-undetermined.json"
UNDETERMINED_NOTE_HEAD = "\n處置："  # 處置段的開頭；批次裁決改寫給跟隨者前，先剝除領導者自己的處置段
UNDETERMINED_SUGGEST_COUNT = 2  # 同一分支連續未判定達此次數時，建議查該分支


@contextmanager
def _state_lock(state_path: Path) -> Iterator[None]:
    lock = state_path.with_name(state_path.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        slot_gate.lock_blocking(fd)
        yield
    finally:
        slot_gate.close_locked(fd)


def _read_branch_counts(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:  # 讀不到就當沒有紀錄：只影響提示，不影響判定
        sys.stderr.write(f"[WARNING] {UNDETERMINED_BRANCH_FILE} 無法讀取，連續次數從 1 起算：{exc}\n")
        return {}
    return data if isinstance(data, dict) else {}


def _update_branch_counts(repo: str, branch: str, sha: Optional[str], undetermined: bool) -> int:
    """未判定：同分支同 sha 累加，否則重算為 1；紅綠（undetermined 為 False）：清除。回傳目前的連續次數。"""
    path = Path(repo) / UNDETERMINED_BRANCH_FILE
    try:
        with _state_lock(path):
            data = _read_branch_counts(path)
            prev = data.get(branch)
            if not undetermined:
                if data.pop(branch, None) is not None:
                    _write_json_atomically(path, data)
                return 0
            count = prev["count"] + 1 if isinstance(prev, dict) and prev.get("sha") == sha \
                and isinstance(prev.get("count"), int) else 1
            data[branch] = {"sha": sha, "count": count, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
            _write_json_atomically(path, data)
            return count
    except OSError as exc:
        sys.stderr.write(f"[WARNING] {UNDETERMINED_BRANCH_FILE} 寫入失敗，連續次數未記錄：{exc}\n")
        return 1 if undetermined else 0


def _write_json_atomically(path: Path, data: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def undetermined_note(branch: Optional[str], count: int) -> str:
    """未判定訊息的處置段：單獨重送的指令；同一分支連續達 UNDETERMINED_SUGGEST_COUNT 次時改為建議查該分支。"""
    # 不改寫成 --branch：它略過票狀態檢查，也會丟掉原本的 --pre-acceptance 與 --message
    resend = f"請以原參數重送：{BATCH_MAX_ENV}=1 worktree merge <原參數>（設 1 者不被別人的批次收入）"
    lines = [UNDETERMINED_NOTE_HEAD.strip("\n"), f"  {resend}"]
    if branch and count >= UNDETERMINED_SUGGEST_COUNT:
        lines.append(f"  分支 {branch} 已連續 {count} 次未判定（同一個分支 sha），建議查該分支的測試是否確定性卡住；"
                     "這只是提示，閘門不判定元凶")
    return "\n" + "\n".join(lines)


def _stuck_suites(periodic) -> dict:
    """定期全套件目前未判定的套件；只實作 blocked_suites 的替身（測試用）視為沒有。"""
    fetch = getattr(periodic, "undetermined_suites", None)
    return fetch() if fetch is not None else {}


def _skipped_suites(periodic) -> dict:
    """定期全套件最近一輪未執行（名額等待逾時）的套件；替身沒有此方法時視為沒有。"""
    fetch = getattr(periodic, "not_executed_suites", None)
    return fetch() if fetch is not None else {}


class MergeGate:
    """可掛到 merge_branch_cas(pre_merge_check=...) 的檢查物件；持有跨重試的驗證狀態。

    periodic：main 定期全套件（PeriodicSuite）。離開名額區段時評估觸發，檢查時對暫停中的套件
    強制實跑；None 停用。未指定時預設啟用，環境變數 PERIODIC_ENV=0 停用。
    """

    def __init__(self, repo: str, runner: Optional[SuiteRunner] = None, project_root: Optional[str] = None,
                 on_event: Optional[Callable[[str], None]] = None, periodic=_PERIODIC_DEFAULT,
                 test_selector: Optional[Callable[[list, str], Optional[list]]] = None):
        self.repo = repo
        if periodic is _PERIODIC_DEFAULT:
            periodic = PeriodicSuite(repo) if os.environ.get(PERIODIC_ENV, "1") != "0" else None
        self.periodic = periodic
        self.test_selector = test_selector  # None 用 select_test_files；測試注入失敗情境驗證退回全套件
        self.on_event = on_event or (lambda _name: None)  # slot_acquired／slot_released，測試斷言順序用
        self.runner = runner or default_runner
        self.project_root = project_root or repo
        self.verified_suites: dict = {}  # 套件 -> 該套件最近一次確認綠燈（含沿用）的合併 commit
        self.suite_runs = 0
        self._held = None  # 持有中的 SlotHold（未取得名額時為 None）
        self._own: Optional[tuple] = None  # (內容鍵, 本票分支 sha)：follower 讀認領與裁決用
        self._message: Optional[str] = None  # 本票合併訊息（batch_hooks 登記）
        self._branch: Optional[str] = None  # 本票分支名（queue_extra、batch_hooks 登記）：未判定訊息與連續次數用
        self.batch_id = ""  # 本票所屬批次（領導者組成批次或被認領時才有值）

    # ----- 批次合併：排隊欄位、候選組成、follower 端判定 -----

    @property
    def narrow_lib(self) -> bool:
        """是否收窄 lib 加選。收窄以定期全套件為補償，下列情況不收窄：

        定期全套件停用；有套件暫停中（未被選中的暫停套件不會強制實跑，合併會繞過暫停）；
        有套件未判定或未執行（它在定期全套件沒有結果，補償控制未生效）；暫停狀態讀不到。
        """
        if self.periodic is None:
            return False
        try:
            return not (self.periodic.blocked_suites() or _stuck_suites(self.periodic)
                        or _skipped_suites(self.periodic))
        except PeriodicStateError:  # _blocked_hits 讀同一份狀態時會印 WARNING，此處不重複
            return False

    def _resolve_sha(self, branch: str) -> Optional[str]:
        """以完整 refs/heads/<名> 逐筆查詢（不用 for-each-ref 的部分名稱 pattern：對不到會靜默回空集合）。"""
        proc = _git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}^{{commit}}"], self.repo)
        return proc.stdout.decode().strip() if proc.returncode == 0 else None

    def _content_key(self, branch: str, sha: str) -> str:
        raw = f"{os.path.realpath(self.repo)}\0{branch}\0{sha}"
        return hashlib.sha1(raw.encode("utf-8", "surrogateescape")).hexdigest()[:16]

    def _changed_files(self, branch: str, base: str) -> Optional[list]:
        """merge-base(base, branch)..branch 的改動檔（豁免清單檔不計）；git 失敗回 None。"""
        proc = _git(["merge-base", f"refs/heads/{base}", f"refs/heads/{branch}"], self.repo)
        if proc.returncode != 0:
            return None
        paths = changed_paths_between(self.repo, proc.stdout.decode().strip(), f"refs/heads/{branch}")
        return None if paths is None else [p for p in paths if not is_reuse_exempt(p)]

    def queue_extra(self, branch: str, base: str, message: Optional[str]) -> Optional[dict]:
        """排隊檔附加欄位，供領導者判斷可否併入；取不到分支 sha、或 MERGE_GATE_BATCH_MAX=1 時回 None（不可被併）。

        設 1 者是為單獨重送：不登錄批次欄位，_candidate 就不會選它；自己的 _own 仍要設定，已落地偵測照舊。
        """
        self._branch = branch
        sha = self._resolve_sha(branch)
        if sha is None:
            self._own = None
            return None
        self._own = (self._content_key(branch, sha), sha)
        if batch_max() <= 1:
            return None
        return {"repo": os.path.realpath(self.repo), "branch": branch, "branch_sha": sha, "target": base,
                "message": message or f"Merge branch '{branch}'"}

    def _candidate(self, waiter: dict, base: str, taken: set, directory: str) -> Optional[BatchItem]:
        """排隊者可否併入：欄位齊全、同 repo 同 target、分支 head 未變、未被認領、改動檔不重疊且不含宣告。"""
        if not all(isinstance(waiter.get(f), str) and waiter[f] for f in _QUEUE_FIELDS):
            return None  # 舊格式或欄位缺漏：不可併
        pid = waiter.get("pid")
        if not isinstance(pid, int) or pid == os.getpid():
            return None
        if os.path.realpath(waiter["repo"]) != os.path.realpath(self.repo) or waiter["target"] != base:
            return None
        sha = self._resolve_sha(waiter["branch"])
        if sha is None or sha != waiter["branch_sha"]:
            return None
        key = self._content_key(waiter["branch"], sha)
        if slot_gate.read_sidecar(directory, "claim", pid, key) is not None:
            return None
        files = self._changed_files(waiter["branch"], base)
        if not files or DECLARATION_PATH in files or taken.intersection(files):
            return None
        taken.update(files)
        return BatchItem(waiter["branch"], sha, waiter["message"],
                         {"pid": pid, "key": key, "name": waiter["name"], "files": files})

    def collect_batch(self, branch: str, base: str) -> list:
        """領導者取得名額後組候選（不含自己）；任何失敗回空清單，行為退回單票。"""
        limit = batch_max() - 1
        if limit <= 0 or self._held is None:
            return []
        try:
            return self._collect(branch, base, limit)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            sys.stderr.write(f"merge-gate: 批次組成失敗，改單票合併：{exc}\n")
            return []

    def _collect(self, branch: str, base: str, limit: int) -> list:
        leader_files = self._changed_files(branch, base)
        if not leader_files or DECLARATION_PATH in leader_files:
            return []
        directory = slot_gate.slot_dir()
        slot_gate.sweep_sidecars(directory)
        taken, items = set(leader_files), []
        for waiter in slot_gate.list_waiting(directory):
            if len(items) >= limit:
                break
            item = self._candidate(waiter, base, taken, directory)
            if item is not None:
                items.append(item)
        if not items:
            return []
        self.batch_id = f"b{os.getpid()}-{int(time.time())}"
        for item in items:
            slot_gate.write_sidecar(directory, "claim", item.ref["pid"], item.ref["key"],
                                    {"batch": self.batch_id, "leader_pid": os.getpid()})
        self._reestimate(set(leader_files).union(*(i.ref["files"] for i in items)))
        _emit_result(self.repo, f"{GATE_LINE_PREFIX} 批次｜batch {self.batch_id}｜領導 {branch}｜成員 "
                                f"{', '.join(i.branch for i in items)}")
        return items

    def _reestimate(self, paths: set) -> None:
        """整批只持一個名額：預估改為候選改動檔聯集的套件耗時加總。"""
        try:
            suites = select_suites(sorted(paths), self.repo, narrow_lib=self.narrow_lib)
            self._held.set_estimate(suite_estimate_seconds(suites, self.repo))
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            sys.stderr.write(f"merge-gate: 批次預估更新失敗，沿用原值：{exc}\n")

    def _merge_commit_of(self, sha: str, base: str) -> str:
        """sha 到 target tip 的 ancestry-path 上最早一筆 merge commit；找不到回 COMMIT_UNLOCATED。"""
        proc = _git(["rev-list", "--ancestry-path", "--merges", "--reverse", f"{sha}..refs/heads/{base}"],
                    self.repo)
        found = proc.stdout.decode().split()
        if proc.returncode != 0 or not found:
            return COMMIT_UNLOCATED
        return found[0]

    def landed_outcome(self, base: str, require_claim: bool) -> Optional[MergeOutcome]:
        """本票分支已是 target 祖先時的成功結果（世界平面事實）；來源標明批次或「未經本閘門」。

        require_claim：True 時必須持有領導者的認領檔（取得名額後路徑，無認領者維持既有的已包含錯誤）；
        False 用於逾時與取消路徑（認領檔有則標批次，無則標未經本閘門）。
        """
        if self._own is None:
            return None
        key, sha = self._own
        directory = slot_gate.slot_dir()
        claim = slot_gate.read_sidecar(directory, "claim", os.getpid(), key)
        if not require_claim:
            claim = self._withdraw_claim(directory, key, claim)
        if require_claim and claim is None:
            return None
        if _git(["merge-base", "--is-ancestor", sha, f"refs/heads/{base}"], self.repo).returncode != 0:
            return None
        slot_gate.remove_sidecar(directory, "claim", os.getpid(), key)
        if claim:
            self.batch_id = str(claim.get("batch", ""))
        via = f"批次 {self.batch_id}" if claim else "未經本閘門"
        return MergeOutcome(True, "", self._merge_commit_of(sha, base), via=via)

    def _withdraw_claim(self, directory: str, key: str, claim: Optional[dict]) -> Optional[dict]:
        """撤離前先撤回認領（claim -> withdrawn 原子 rename），再做祖先判定；回傳認領內容（來源標示用）。

        rename 成功：領導者之後搶不到本票，不會寫入。失敗：領導者已搶下（committing），
        等它寫完歸還認領後再判定，避免「已寫入卻回報失敗」。歸還不等於結束：領導者寫入失敗也會歸還並重搶，
        故讀不到 committing 時須確認 claim 也不在才算結束，claim 還在即回迴圈頂重試撤回。
        """
        pid = os.getpid()
        deadline = time.monotonic() + COMMITTING_WAIT_SECONDS  # 涵蓋整個迴圈
        seen = claim
        while True:
            if slot_gate.rename_sidecar(directory, pid, key, "claim", "withdrawn"):
                slot_gate.remove_sidecar(directory, "withdrawn", pid, key)
                return None
            committing = slot_gate.read_sidecar(directory, "committing", pid, key)
            if committing is None:
                if slot_gate.read_sidecar(directory, "claim", pid, key) is not None and time.monotonic() < deadline:
                    time.sleep(COMMITTING_POLL_SECONDS)  # 撤回改名持續失敗時避免空轉到 deadline
                    continue  # 領導者已歸還認領（可能寫入失敗將重搶）：重試撤回；逾時則以祖先判定為準
                return seen  # claim 與 committing 皆無：已寫入並歸還後移除，或從未被認領
            seen = committing
            if time.monotonic() >= deadline or slot_gate._pid_gone(int(committing.get("leader_pid", 0))):
                return seen  # 領導者卡死或已死：不再等，以世界平面（祖先判定）為準
            time.sleep(COMMITTING_POLL_SECONDS)  # 歸還後回迴圈頂重試撤回，領導者可能重搶

    def followed_outcome(self, branch: str, base: str) -> Optional[MergeOutcome]:
        """取得名額後先看領導者是否已處理本票：紅燈裁決、已寫入皆直接回報，否則 None（自己合併）。"""
        if self._held is None or self._own is None:
            return None
        key, _sha = self._own
        directory = slot_gate.slot_dir()
        verdict = slot_gate.read_sidecar(directory, "verdict", os.getpid(), key)
        if verdict is not None:
            self.batch_id = str(verdict.get("batch", ""))
            slot_gate.remove_sidecar(directory, "verdict", os.getpid(), key)
            slot_gate.remove_sidecar(directory, "claim", os.getpid(), key)
            return MergeOutcome(False, str(verdict.get("reason", "批次紅燈")), via=f"批次 {self.batch_id}")
        landed = self.landed_outcome(base, require_claim=True)
        if landed is not None:
            return landed
        slot_gate.remove_sidecar(directory, "claim", os.getpid(), key)  # 領導者未寫入本票：自己單跑
        return None

    def _refuse(self, item: BatchItem, reason: str) -> None:
        """寫跟隨者的裁決檔：紅燈為「拒絕」；名額等待逾時為「逾時」；未判定為「未判定」，理由改附該跟隨者自己的處置段。"""
        result = GATE_TIMEOUT if is_not_executed(reason) else GATE_REFUSED
        if is_undetermined(reason):
            result = GATE_UNDETERMINED
            count = _update_branch_counts(self.repo, item.branch, item.branch_sha, True)
            reason = reason.split(UNDETERMINED_NOTE_HEAD)[0] + undetermined_note(item.branch, count)
            self._log_undetermined_count(item.branch, count)
        else:
            _update_branch_counts(self.repo, item.branch, item.branch_sha, False)
        slot_gate.write_sidecar(slot_gate.slot_dir(), "verdict", item.ref["pid"], item.ref["key"],
                                {"batch": self.batch_id, "result": result, "reason": reason})

    def _log_undetermined_count(self, branch: str, count: int) -> None:
        _emit_result(self.repo, f"{GATE_LINE_PREFIX} {GATE_UNDETERMINED}｜分支 {branch}｜連續 {count} 次")

    def _drop(self, item: BatchItem) -> None:
        slot_gate.remove_sidecar(slot_gate.slot_dir(), "claim", item.ref["pid"], item.ref["key"])

    def _seize(self, item: BatchItem) -> bool:
        return slot_gate.rename_sidecar(slot_gate.slot_dir(), item.ref["pid"], item.ref["key"], "claim", "committing")

    def _restore(self, item: BatchItem) -> None:
        slot_gate.rename_sidecar(slot_gate.slot_dir(), item.ref["pid"], item.ref["key"], "committing", "claim")

    def _follower_alive(self, item: BatchItem) -> bool:
        return slot_gate.queue_entry_alive(slot_gate.slot_dir(), item.ref["name"])

    def batch_hooks(self, branch: str, base: str, message: Optional[str] = None) -> BatchHooks:
        self._message = message
        self._branch = branch
        return BatchHooks(
            followed=lambda: self.followed_outcome(branch, base),
            collect=lambda: self.collect_batch(branch, base),
            alive=self._follower_alive, seize=self._seize, restore=self._restore,
            on_refused=self._refuse, on_dropped=self._drop,
            batch_id=lambda: self.batch_id)

    def _needs_slot(self, branch: str, base: str) -> bool:
        """分支相對 base 的改動是否可能需跑全套件；git 失敗時保守視為需要。"""
        base_proc = _git(["merge-base", base, branch], self.repo)
        if base_proc.returncode != 0:
            return True
        paths = changed_paths_between(self.repo, base_proc.stdout.decode().strip(), branch)
        try:
            decl = load_declaration_at(self.repo, branch)
        except DeclarationError:
            return True  # 宣告壞掉：保守取名額，合併時的檢查會判紅
        return paths is None or needs_gate(paths, decl, has_flutter_marker(self.repo, branch))

    def _estimate_hold_seconds(self, branch: str, base: str) -> Optional[float]:
        """本次合併預計持有名額的秒數；套件範圍算不出來時回 None（交由 slot_gate 用命令預設值）。"""
        try:
            base_proc = _git(["merge-base", base, branch], self.repo)
            paths = changed_paths_between(self.repo, base_proc.stdout.decode().strip(), branch)
            if base_proc.returncode != 0 or paths is None:
                return None
            return suite_estimate_seconds(select_suites(paths, self.repo, narrow_lib=self.narrow_lib), self.repo)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            sys.stderr.write(f"merge-gate: 無法估算持有秒數，改用預設值：{exc}\n")
            return None

    @contextmanager
    def hold(self, branch: str, base: str) -> Iterator[None]:
        """持有 heavy 名額的區段：進入時排隊取得，離開（成功、中止、例外、中斷）一律釋放。

        改動不在任何全套件範圍內者不取得，免得文件合併排在他方全套件之後。
        本票合併訊息取自 batch_hooks 登記的 message，隨排隊檔公開供領導者組批時逐票使用。
        離開後（名額已釋放）評估 main 定期全套件是否觸發；不取得名額的合併同樣評估。
        """
        try:
            with self._hold_slot(branch, base):
                yield
        finally:
            self._evaluate_periodic()

    def _evaluate_periodic(self) -> None:
        """評估定期全套件觸發；任何失敗寫 stderr 與日誌，不改變合併結果（下一次合併會再評估）。"""
        if self.periodic is None:
            return
        try:
            self.periodic.maybe_trigger()
        except Exception as exc:  # 觸發評估不得改變已完成的合併結果；失敗須可見
            _snapshot_warning(self.repo, f"定期全套件觸發評估失敗（{exc}）；下一次合併離開閘門時再評估")

    def _blocked_hits(self, suites: list) -> tuple:
        """選中套件中暫停中者：回 (須強制實跑的套件集合, {套件: 暫停資訊})。

        讀不到暫停狀態時保守處理：選中的套件全部實跑（不沿用重試結果），並印 WARNING。
        """
        if self.periodic is None:
            return set(), {}
        try:
            blocked = self.periodic.blocked_suites()
        except PeriodicStateError as exc:
            print(f"[合併前測試] WARNING：讀不到定期全套件的暫停狀態（{exc}），選中套件全部實跑")
            return set(suites), {}
        hits = {s: blocked[s] for s in suites if s in blocked}
        for suite, info in sorted(hits.items()):
            print(f"[合併前測試] 套件 {suite} 因 main 定期全套件紅燈暫停中（定位 "
                  f"{_short(info.get('culprit'))}），本次一律實跑；綠燈才放行")
        return set(hits), hits

    def _undetermined_hits(self, suites: list) -> dict:
        """選中套件中定期全套件未判定者：回 {套件: 紀錄}，各印一行 WARNING 附連續次數。

        讀不到狀態不另印（_blocked_hits 讀同一份狀態時已印 WARNING）。
        """
        if self.periodic is None:
            return {}
        try:
            stuck = _stuck_suites(self.periodic)
        except PeriodicStateError:
            return {}
        hits = {s: stuck[s] for s in suites if s in stuck}
        for suite, info in sorted(hits.items()):
            print(f"[合併前測試] WARNING：套件 {suite} 在 main 定期全套件連續 {info.get('count', '?')} 次未判定"
                  f"（自 {info.get('since', '未知')}），沒有全套件結果可作補償；本次不跑子集、不沿用重試結果")
        return hits

    def _skipped_hits(self, suites: list) -> dict:
        """選中套件中定期全套件最近一輪未執行者：回 {套件: 紀錄}，各印一行 WARNING。讀不到狀態的處理同上。"""
        if self.periodic is None:
            return {}
        try:
            skipped = _skipped_suites(self.periodic)
        except PeriodicStateError:
            return {}
        hits = {s: skipped[s] for s in suites if s in skipped}
        for suite, info in sorted(hits.items()):
            print(f"[合併前測試] WARNING：套件 {suite} 在 main 定期全套件未執行（名額等待逾時，"
                  f"{info.get('at', '時間未知')}），沒有全套件結果可作補償；本次不跑子集、不沿用重試結果")
        return hits

    @contextmanager
    def _hold_slot(self, branch: str, base: str) -> Iterator[None]:
        if not self._needs_slot(branch, base):
            yield
            return
        with _sigterm_as_interrupt():
            extra = self.queue_extra(branch, base, self._message)  # 先記下本票 sha，偵測器據此判定起始狀態
            held, early = slot_gate.acquire_slot(
                ["merge-gate", branch], self._landed_watch(base), label="merge-gate",
                estimate_seconds=self._estimate_hold_seconds(branch, base),
                queue_extra=extra,
                holder_extra={"target": base, "branch": branch})
            if early is not None:
                raise SlotWaitRefused(early)
            if held is None:  # 名額閘門失效（目錄不可用）：與 run-with-timeout 一致，略過不擋
                yield
                return
            self._held = held
            self.on_event("slot_acquired")
            try:
                with slot_gate.export_hold(held):
                    yield
            finally:
                self._held = None
                held.release()
                self.on_event("slot_released")

    def _queued_branch_landed(self, base: str) -> Optional[str]:
        """排隊中的本票分支 head 已是 base 祖先（他方已寫入）時回傳該 sha；否則或取不到 sha 時回 None。"""
        if self._own is None:
            return None
        sha = self._own[1]
        if _git(["merge-base", "--is-ancestor", sha, f"refs/heads/{base}"], self.repo).returncode != 0:
            return None
        return sha

    def _landed_watch(self, base: str) -> Callable[[], Optional[int]]:
        """名額等待期間的輪詢回呼：每 LANDED_CHECK_SECONDS 查一次本票是否已被他方寫入 base。

        已寫入即印一行並拋 SlotWaitRefused 撤出佇列（佇列檔由 acquire_slot 清除）；
        呼叫端的撤離路徑以 landed_outcome 確認後回報成功，確認不到則以非 0 結束。
        進入排隊時分支 head 已是 base 祖先（沒有自有提交，ahead=0）者不啟用：那不是「被他方寫入」，
        撤出會讓送閘方誤以為已合入。
        """
        if self._queued_branch_landed(base) is not None:
            return lambda: None
        next_check = [0.0]

        def watch() -> Optional[int]:
            now = time.monotonic()
            if now < next_check[0]:
                return None
            next_check[0] = now + LANDED_CHECK_SECONDS
            sha = self._queued_branch_landed(base)
            if sha is None:
                return None
            print(f"[合併閘門] 排隊中偵測到分支已寫入 {base}（{_short(sha)} 已是 {base} 祖先），撤出佇列")
            raise SlotWaitRefused(1)

        return watch

    def _reusable(self, suite: str, commit: str, snap: str) -> Optional[str]:
        """該套件上次驗過的 commit 與新 commit 的差異若不觸及此套件，回傳該 commit；否則 None。

        「觸及」以既有套件選擇規則套在差異上判定；git 失敗保守視為觸及。
        """
        last = self.verified_suites.get(suite)
        if last is None:
            return None
        diff = changed_paths_between(self.repo, last, commit)
        if diff is None or suite in select_suites(diff, snap, load_base_declaration(self.repo, last), self.narrow_lib):
            return None
        return last

    def __call__(self, commit: str, ref: str, expected_old: str, attempt: int) -> CheckResult:
        try:
            decl = load_declaration_at(self.repo, commit)  # 先於範圍判定：格式錯誤 fail-closed，不得因免跑而放行
        except DeclarationError as exc:
            return CheckResult(False, f"[宣告] 套件宣告格式錯誤，閘門判紅：{exc}")
        if decl is None:
            print(f"[合併前測試] INFO：未找到專案宣告 {DECLARATION_PATH}，沿用內建 Flutter 對應")
        paths = changed_paths_between(self.repo, expected_old, commit)
        if paths is None:
            return CheckResult(False, "無法計算合併改動範圍")
        warn_on_range(self.repo, expected_old, commit)  # 接行偵測：預設只警告，不影響結果
        flutter = has_flutter_marker(self.repo, commit)
        _warn_unmapped(paths, decl, flutter)
        if not needs_gate(paths, decl, flutter):
            print("[合併前測試] 改動不在任何全套件範圍內，免跑")
            return CheckResult(True)
        base_decl = load_base_declaration(self.repo, expected_old)
        _report_declaration_change(paths, decl, base_decl)
        with _sigterm_as_interrupt(), merge_snapshot(self.repo, commit) as snap, source_scan_cache():
            suites = select_suites(paths, snap, base_decl, self.narrow_lib)
            forced, hits = self._blocked_hits(suites)
            stuck = self._undetermined_hits(suites)
            skipped = self._skipped_hits(suites)
            forced = forced | set(stuck) | set(skipped)
            todo = []
            for suite in suites:
                if suite in forced:  # 暫停中或暫停狀態不明：不沿用重試結果
                    todo.append(suite)
                    continue
                last = self._reusable(suite, commit, snap)
                if last is None:
                    todo.append(suite)
                    continue
                _emit_result(self.repo, _suite_result_line(suite, "沿用", f"沿用 {last[:12]} 的驗證結果", 0.0))
                self.verified_suites[suite] = commit  # 差異不觸及此套件，驗證結果視同延伸到新 commit
            _report_cross_skill(cross_skill_importers(paths, snap), todo)
            subsets = {}
            if todo:
                print(f"[合併前測試] 快照內跑套件：{', '.join(todo)}（合併 commit {commit[:12]}，嘗試 {attempt}）")
                self.suite_runs += 1
                if self.periodic is None:  # 補償控制缺席：子集漏抓沒有任何全套件會補上，一律跑全套件
                    full_only = {s: "定期全套件停用" for s in todo}
                else:
                    full_only = {s: "套件暫停中" if s in hits else "套件未判定中" if s in stuck
                                 else "套件未執行中" if s in skipped else "暫停狀態不明" for s in forced}
                subsets = plan_test_subsets(paths, snap, todo, self.repo, self.test_selector, full_only)
            offset = ledger_offset(self.repo)  # 須早於快照：之後的寫入才都落在起點之後
            state_before = state_snapshot(self.repo)
            greens: list = []  # 本輪綠燈的套件；狀態比對無違規後才記為已驗證
            reason = _run_suites(todo, snap, self.project_root, self.runner, self.repo,
                                 on_green=greens.append, tag=commit, paths=paths, subsets=subsets)
            attribution = classify_state_changes(self.repo, state_before, state_snapshot(self.repo), offset)
        if attribution.external:
            print(f"{STATE_EXTERNAL_MESSAGE}\n{_state_list(attribution.external)}", end="")
        violation = _state_violation(attribution)
        if violation:  # 污染判紅：同時卡住或等不到名額時以污染為準，改寫理由內的辨識字串，下游不誤認為沒有結果
            self._note_own_result(undetermined=False)
            rewritten = reason.replace(UNDETERMINED_MARKER, "[同時卡住]")
            return CheckResult(False, violation + rewritten.replace(SLOT_WAIT_TIMEOUT_TEXT, "[同時未取得名額]"))
        for suite in greens:  # 後面的套件紅燈時，前面已綠者仍記錄供重試沿用
            self.verified_suites[suite] = commit
        if not reason:
            self._note_own_result(undetermined=False)
            return CheckResult(True)
        text = _paused_prefix(reason, hits) + reason
        if is_undetermined(reason):
            return CheckResult(False, text + self._note_own_result(undetermined=True, ref=ref), undetermined=True)
        self._note_own_result(undetermined=False)
        return CheckResult(False, text)

    def _note_own_result(self, undetermined: bool, ref: str = "") -> str:
        """本票分支的連續未判定次數：未判定時累加並回傳處置段文字（含單獨重送指令），紅綠時清除。

        批次對半途中才未判定、本票已在綠燈前綴寫入（分支已是 ref 的祖先）時，不累加也不附處置段。
        """
        branch = self._branch
        sha = self._own[1] if self._own else (self._resolve_sha(branch) if branch else None)
        if not branch:
            return undetermined_note(None, 1) if undetermined else ""
        if undetermined and sha and ref and _git(["merge-base", "--is-ancestor", sha, ref], self.repo).returncode == 0:
            return ""
        count = _update_branch_counts(self.repo, branch, sha, undetermined)
        if not undetermined:
            return ""
        self._log_undetermined_count(branch, count)
        return undetermined_note(branch, count)


def _short(commit) -> str:
    return commit[:12] if isinstance(commit, str) and commit else "未定位"


def _paused_prefix(reason: str, hits: dict) -> str:
    """紅燈的套件正在暫停中時，理由前加暫停說明（定位、分支、解除條件）。"""
    lines = [f"[暫停] 套件 {s} 因 main 定期全套件紅燈暫停合併（定位 {_short(i.get('culprit'))}，"
             f"分支 {i.get('branch') or '不明'}）；修正或 revert 合入且定期全套件重跑綠燈後解除\n"
             for s, i in sorted(hits.items()) if f"[{s}]" in reason]
    return "".join(lines)


# ---------- main 定期全套件：觸發、二分定位、暫停受影響套件（2026-11-20） ----------
#
# 計數不存檔：自上次定期全套件完成的 head 起，main 的 first-parent commit 數（世界平面推得，
# 批次多筆與 --skip-gate 合併都計入）。狀態檔只存基準、各套件最近綠燈 head、暫停中套件與執行中標記。
# 讀不到狀態或基準時一律落在多跑、多擋的一側。觸發條件與紅燈處置為用戶裁定（2026-11-20）。

PERIODIC_STATE_FILE = ".claude/logs/merge-gate-periodic.json"
PERIODIC_OUT_FILE = ".claude/logs/merge-gate-periodic.out"  # 脫離 session 的 periodic-run 輸出
PERIODIC_ENV = "MERGE_GATE_PERIODIC"  # 設 0 停用 MergeGate 預設的定期全套件
PERIODIC_IDLE_COUNT = 4  # 累計到此數且名額空閒時執行
PERIODIC_FORCE_COUNT = 8  # 累計到此數不論空閒強制排入
PERIODIC_LINE_PREFIX = "[定期全套件]"
TRIGGER_IDLE, TRIGGER_FORCED = "空閒", "強制"
TRIGGER_UNKNOWN = "狀態不明"  # 狀態檔或基準讀不到：保守觸發
TRIGGER_BLOCKED = "暫停重跑"  # 暫停中套件在紅燈 head 之後有改動（修正或 revert）：重跑以判定解除
TRIGGER_STALE = "執行中殘留"  # 執行中標記的程序已消失、逾時或標記讀不懂：強制重跑
# 執行中標記的逾時：全套件一輪約 13 分，加上多個紅燈套件各自二分（每點一個套件）仍遠低於此值；
# 超過即視為程序已卡住、休眠喚醒後失去意義或 pid 被重用，不再等它
PERIODIC_RUNNING_TIMEOUT_SECONDS = 4 * 3600
RUNNING_NONE, RUNNING_LIVE, RUNNING_STALE = "none", "live", "stale"


def running_status(running, now: Optional[float] = None) -> str:
    """執行中標記的判定：無標記、執行中、殘留。pid 與開始時間任一讀不懂皆判殘留（保守：重跑）。"""
    if running is None:
        return RUNNING_NONE
    if not isinstance(running, dict):
        return RUNNING_STALE
    pid, started = running.get("pid"), running.get("started_epoch")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return RUNNING_STALE
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return RUNNING_STALE
    if not _pid_alive(pid):
        return RUNNING_STALE
    if (time.time() if now is None else now) - started > PERIODIC_RUNNING_TIMEOUT_SECONDS:
        return RUNNING_STALE
    return RUNNING_LIVE
_MERGE_SUBJECT = re.compile(r"Merge branch '([^']+)'(?:\s*\(([^)]+)\))?")


class PeriodicStateError(ValueError):
    """定期全套件狀態檔存在但無法解析；呼叫端須落在保守一側。"""


def all_suites(root: str) -> list:
    """快照內的全部套件：宣告套件或內建 flutter、hooks／scripts（目錄存在者）、帶 pytest 測試的 skill。"""
    decl = load_declaration(root)
    if decl is not None:
        suites = list(decl)
    else:
        suites = [SUITE_FLUTTER] if os.path.isfile(os.path.join(root, FLUTTER_MARKER_FILE)) else []
    suites += [s for s, sub in ((SUITE_HOOKS, "hooks"), (SUITE_SCRIPTS, "scripts"))
               if os.path.isdir(os.path.join(root, ".claude", sub))]
    return suites + [f"{SUITE_SKILL_PREFIX}{n}" for n in _skill_names(root) if _skill_has_tests(root, n)]


def slot_idle() -> bool:
    """全機名額無持有者且佇列無人；查不到（目錄不可用）時視為空閒（保守：多跑）。"""
    try:
        directory = slot_gate.slot_dir()
        return not slot_gate._all_slots_busy(directory) and not slot_gate.list_waiting(directory)
    except OSError as exc:
        sys.stderr.write(f"merge-gate: 名額空閒判定失敗，視為空閒：{exc}\n")
        return True


def launch_detached(repo: str) -> None:
    """以脫離 session 的子程序執行 periodic-run，合併不等全套件；輸出附加到 PERIODIC_OUT_FILE。"""
    out = Path(repo) / PERIODIC_OUT_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    # periodic-run 不組批，移除 BATCH_MAX；靜默門檻要讓它讀到，保留
    env = {k: v for k, v in os.environ.items() if k not in (slot_gate.HELD_ENV, BATCH_MAX_ENV)}
    # start_new_session 只在 POSIX 有效；Windows 以建立旗標讓子程序使用無視窗的主控台（旗標在 POSIX 不存在，取 0）。
    # 不併用 DETACHED_PROCESS：兩者併用時 CREATE_NO_WINDOW 會被忽略
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(out, "a", encoding="utf-8") as fh:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "periodic-run", "--repo", repo],
                         cwd=repo, stdin=subprocess.DEVNULL, stdout=fh, stderr=fh, env=env,
                         start_new_session=True, creationflags=flags)


def _pid_alive(pid) -> bool:
    return isinstance(pid, int) and pid > 0 and not slot_gate._pid_gone(pid)


class _BisectUndetermined(Exception):
    """二分途中某個點卡住或逾時：沒有結果，不指名任何提交。"""


_LAST_LINE_FIELD = re.compile(r"最後一行輸出：(.*)")


def _dict_field(state: dict, key: str) -> dict:
    """狀態欄位若是 dict 則複製一份；缺漏或型別不符視為空（只影響未判定的紀錄，不影響暫停判定）。"""
    value = state.get(key)
    return dict(value) if isinstance(value, dict) else {}


def _count_undetermined(prev, head: str, reason: str) -> dict:
    """連續未判定紀錄：沿用上一筆的起始時間並累加次數；上一筆不合格式則從 1 起算。"""
    valid = isinstance(prev, dict) and isinstance(prev.get("count"), int) and isinstance(prev.get("since"), str)
    found = _LAST_LINE_FIELD.search(reason)
    return {"count": prev["count"] + 1 if valid else 1,
            "since": prev["since"] if valid else time.strftime("%Y-%m-%dT%H:%M:%S"),
            "head": head, "last_line": found.group(1) if found else reason.splitlines()[0][:_LAST_LINE_MAX_CHARS]}


class PeriodicSuite:
    """main 定期全套件：評估觸發、在 main head 快照跑全部套件、紅燈二分定位並維護暫停中套件。"""

    def __init__(self, repo: str, runner: Optional[SuiteRunner] = None,
                 slot_idle: Optional[Callable[[], bool]] = None,
                 launcher: Optional[Callable[[str], None]] = None, base: str = "main"):
        self.repo = repo
        self.runner = runner or default_runner
        self.slot_idle = slot_idle or globals()["slot_idle"]
        self.launcher = launcher or launch_detached
        self.ref = f"refs/heads/{base}"
        self.state_path = Path(repo) / PERIODIC_STATE_FILE

    # ----- 狀態檔 -----

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with _state_lock(self.state_path):
            yield

    def _read(self) -> dict:
        if not self.state_path.exists():
            return {}
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PeriodicStateError(f"{PERIODIC_STATE_FILE} 無法讀取：{exc}") from exc
        if not isinstance(state, dict) or not isinstance(state.get("blocked", {}), dict):
            raise PeriodicStateError(f"{PERIODIC_STATE_FILE} 格式不符")
        return state

    def _write(self, state: dict) -> None:
        tmp = self.state_path.with_name(f".{self.state_path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def read_state(self) -> dict:
        with self._locked():
            return self._read()

    def blocked_suites(self) -> dict:
        """暫停中的套件 -> 暫停資訊；狀態檔不存在回空 dict，無法解析拋 PeriodicStateError。"""
        return dict(self.read_state().get("blocked") or {})

    # ----- 觸發 -----

    def _head(self) -> Optional[str]:
        proc = _git(["rev-parse", "--verify", "--quiet", self.ref], self.repo)
        return proc.stdout.decode().strip() if proc.returncode == 0 else None

    def _first_parent(self, old: str, new: str) -> Optional[list]:
        """old（不含）到 new 的 first-parent commit，時間序；old 不是 new 的祖先或 git 失敗回 None。"""
        if _git(["merge-base", "--is-ancestor", old, new], self.repo).returncode != 0:
            return None
        proc = _git(["rev-list", "--first-parent", "--reverse", f"{old}..{new}"], self.repo)
        return proc.stdout.decode().split() if proc.returncode == 0 else None

    def pending_count(self, state: Optional[dict] = None) -> Optional[int]:
        """上次定期全套件之後 main 的 first-parent commit 數；無基準或基準不在 main 上回 None。"""
        state = self.read_state() if state is None else state
        base = (state.get("last_run") or {}).get("head")
        head = self._head()
        if not isinstance(base, str) or not base or head is None:
            return None
        commits = self._first_parent(base, head)
        return None if commits is None else len(commits)

    def _touches_blocked(self, blocked: dict) -> bool:
        """暫停中套件在各自紅燈 head 之後是否有改動；算不出來時視為有（保守：重跑）。"""
        head = self._head()
        for suite, info in blocked.items():
            red_head = info.get("red_head") if isinstance(info, dict) else None
            if not red_head or head is None:
                return True
            if red_head == head:
                continue
            diff = changed_paths_between(self.repo, red_head, head)
            if diff is None or suite in select_suites(diff, self.repo, load_base_declaration(self.repo, red_head)):
                return True
        return False

    def decide(self) -> Optional[str]:
        """觸發類別或 None（不跑）。不啟動任何程序。"""
        try:
            state = self.read_state()
        except PeriodicStateError:
            return TRIGGER_UNKNOWN
        running = running_status(state.get("running"))
        if running == RUNNING_LIVE:
            return None  # 已有一輪在跑：它結束時會更新基準
        if running == RUNNING_STALE:  # 子程序中途消失或卡住：標記不會自己清掉，不重跑就永不再觸發
            _snapshot_warning(self.repo, f"定期全套件執行中標記已殘留（{state.get('running')!r}），重新觸發")
            return TRIGGER_STALE
        count = self.pending_count(state)
        if count is None:
            return TRIGGER_UNKNOWN
        blocked = state.get("blocked") or {}
        if blocked and self._touches_blocked(blocked):
            return TRIGGER_BLOCKED
        if count >= PERIODIC_FORCE_COUNT:
            return TRIGGER_FORCED
        if count >= PERIODIC_IDLE_COUNT and self.slot_idle():
            return TRIGGER_IDLE
        return None

    def maybe_trigger(self) -> Optional[str]:
        """成立時記一行並啟動 periodic-run；回傳觸發類別或 None。"""
        decision = self.decide()
        if decision is None:
            return None
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 觸發｜{decision}｜main {_short(self._head())}")
        self.launcher(self.repo)
        return decision

    # ----- 執行 -----

    def _claim(self) -> Optional[tuple]:
        """取得執行權：回 (head, 執行前狀態)；他方執行中回 None。狀態檔壞掉時以空狀態重建。"""
        with self._locked():
            try:
                state = self._read()
            except PeriodicStateError as exc:
                _snapshot_warning(self.repo, f"{exc}；定期全套件以空狀態重建（暫停紀錄遺失，本輪結果為準）")
                state = {}
            running = state.get("running")
            mine = isinstance(running, dict) and running.get("pid") == os.getpid()
            if not mine and running_status(running) == RUNNING_LIVE:
                return None
            if running is not None and not mine:
                _snapshot_warning(self.repo, f"接手殘留的定期全套件執行中標記（{running!r}）")
            head = self._head()
            if head is None:
                raise RuntimeError(f"無法解析 {self.ref}")
            state["running"] = {"pid": os.getpid(), "head": head, "started_epoch": time.time(),
                                "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
            self._write(state)
            return head, state

    def run(self) -> dict:
        """在 main head 快照跑全部套件；紅燈套件二分定位並暫停，綠燈套件解除暫停。"""
        claimed = self._claim()
        if claimed is None:
            return {"result": "skipped", "reason": "已有一輪定期全套件在執行"}
        head, state = claimed
        try:
            result = self._run_at(head, state)
        finally:
            with self._locked():
                state.pop("running", None)
                self._write(state)
        return result

    def _run_at(self, head: str, state: dict) -> dict:
        base = (state.get("last_run") or {}).get("head")
        paths = (changed_paths_between(self.repo, base, head) if base else None) or []
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 開始｜main {_short(head)}")
        with _sigterm_as_interrupt(), merge_snapshot(self.repo, head) as snap, source_scan_cache():
            suites = all_suites(snap)
            red, hung, not_run = [], {}, []
            for suite in suites:
                reason = _run_suites([suite], snap, self.repo, self.runner, self.repo, tag=head, paths=paths)
                if is_undetermined(reason):  # 卡住或總時長逾時：不是紅燈，不二分、不暫停
                    hung[suite] = reason
                elif is_not_executed(reason):  # 名額等待逾時：沒跑，結果不能歸給任何提交
                    not_run.append(suite)
                elif reason:
                    red.append(suite)
            self._update(state, head, suites, red, snap, hung, not_run)
        outcome = "red" if red else ("undetermined" if hung or not_run else "green")
        parts = ([f"紅燈 {', '.join(red)}"] if red else []) + ([f"未判定 {', '.join(hung)}"] if hung else [])
        parts += [f"未執行 {', '.join(not_run)}"] if not_run else []
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 結束｜main {_short(head)}｜結果 {'；'.join(parts) or '綠燈'}")
        return {"result": outcome, "head": head, "suites": suites, "red": red, "undetermined": list(hung)}

    def _update(self, state: dict, head: str, suites: list, red: list, snap: str,
                hung: Optional[dict] = None, not_run: Optional[list] = None) -> None:
        """hung：本輪卡住（或總時長逾時）的套件 -> 理由。它們不算綠燈（不推進 suite_green、不解除既有暫停），
        也不算紅燈（不二分、不新增暫停）；只累計連續次數。
        not_run：名額等待逾時而未執行的套件。同樣不算綠燈或紅燈，且不累計次數；記在 not_executed 欄位，
        每輪重寫（跑出紅、綠或未判定即不在內），閘門據此對它跑全套件。"""
        hung, not_run = hung or {}, not_run or []
        suite_green = dict(state.get("suite_green") or {})
        blocked = dict(state.get("blocked") or {})
        undetermined = _dict_field(state, "undetermined")
        for suite in (s for s in suites if s not in red and s not in hung and s not in not_run):
            suite_green[suite] = head
            undetermined.pop(suite, None)
            if blocked.pop(suite, None) is not None:
                _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 解除｜套件 {suite}｜main {_short(head)} 重跑綠燈")
        for suite, reason in hung.items():
            undetermined[suite] = _count_undetermined(undetermined.get(suite), head, reason)
            self._notify_undetermined(suite, undetermined[suite])
        for suite in red:
            undetermined.pop(suite, None)
            if suite in blocked:  # 已暫停且仍紅：沿用原定位，不重複二分
                blocked[suite] = {**blocked[suite], "red_head": head}
                self._notify(suite, blocked[suite], "維持暫停")
                continue
            blocked[suite] = self._locate(suite, suite_green.get(suite), head, snap)
            self._notify(suite, blocked[suite], "紅燈")
        undetermined = {s: v for s, v in undetermined.items() if s in suites}  # 已不存在的套件不留紀錄
        not_executed = {s: {"head": head, "at": time.strftime("%Y-%m-%dT%H:%M:%S")} for s in not_run}
        for suite, info in not_executed.items():
            self._notify_not_executed(suite, info)
        state.update(suite_green=suite_green, blocked=blocked, undetermined=undetermined, not_executed=not_executed,
                     last_run={"head": head, "result": "red" if red else ("undetermined" if hung or not_run else "green"),
                               "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        if not red and not hung and not not_run:  # 有套件沒有結果時整輪不算綠燈，last_green 不推進
            state["last_green"] = head

    def _notify_undetermined(self, suite: str, info: dict) -> None:
        """未判定通知：每次都寫 worktree-merge.log（同行 stdout）與 stderr，附連續次數與最後一行。"""
        line = (f"{PERIODIC_LINE_PREFIX} 未判定｜套件 {suite}｜連續 {info['count']} 次｜自 {info['since']}｜"
                f"main {_short(info['head'])}｜不二分、不暫停、不推進綠燈基準｜最後一行：{info['last_line'] or '無'}")
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def undetermined_suites(self) -> dict:
        """未判定中的套件 -> {count, since, head, last_line}；狀態檔不存在回空 dict，無法解析拋 PeriodicStateError。"""
        return _dict_field(self.read_state(), "undetermined")

    def _notify_not_executed(self, suite: str, info: dict) -> None:
        """未執行通知：寫 worktree-merge.log（同行 stdout）與 stderr。"""
        line = (f"{PERIODIC_LINE_PREFIX} 未執行｜套件 {suite}｜名額等待逾時｜main {_short(info['head'])}｜"
                f"不二分、不暫停、不推進綠燈基準；下一輪有結果前，觸及它的合併跑全套件")
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def not_executed_suites(self) -> dict:
        """最近一輪未執行的套件 -> {head, at}；欄位缺漏（舊狀態檔）回空 dict，無法解析拋 PeriodicStateError。"""
        return _dict_field(self.read_state(), "not_executed")

    def _notify(self, suite: str, info: dict, label: str) -> None:
        """通知必寫 worktree-merge.log（同行 stdout），並寫 stderr。"""
        line = (f"{PERIODIC_LINE_PREFIX} {label}｜套件 {suite}｜定位 {_short(info.get('culprit'))}｜"
                f"分支 {info.get('branch') or '不明'}｜票 {info.get('ticket') or '不明'}｜"
                f"暫停受影響套件的合併，修正或 revert 合入後重跑全綠才解除")
        if info.get("reason"):
            line += f"｜{info['reason']}"
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def _locate(self, suite: str, green: Optional[str], head: str, snap: str) -> dict:
        info = {"culprit": None, "branch": "", "ticket": "", "red_head": head,
                "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": ""}
        if not green:
            info["reason"] = "無該套件的綠燈基準，未二分"
            return info
        try:
            culprit = self._bisect(suite, green, head, snap)
        except _BisectUndetermined as exc:  # 停止二分；套件在 head 已實測紅燈，仍照紅燈暫停
            info["reason"] = f"二分途中未判定（{str(exc).splitlines()[0]}），未指名提交"
            return info
        except Exception as exc:  # 二分失敗仍須暫停（保守一側），原因寫進暫停資訊與日誌
            info["reason"] = f"二分失敗：{exc}"
            return info
        if culprit is None:
            info["reason"] = "綠燈基準不在 main 歷史上或其後無 commit，未二分"
            return info
        subject = _git(["log", "-1", "--format=%s", culprit], self.repo).stdout.decode().strip()
        m = _MERGE_SUBJECT.search(subject)
        info.update(culprit=culprit, branch=m.group(1) if m else "", ticket=(m.group(2) or "") if m else "")
        return info

    def _bisect(self, suite: str, green: str, head: str, snap: str) -> Optional[str]:
        """沿用 _BatchRun 的前綴對半：points[lo] 綠、points[hi] 紅，測 mid 收斂到 hi=lo+1，回 points[hi]。"""
        commits = self._first_parent(green, head)
        if not commits:
            return None
        points = [green] + commits
        lo, hi = 0, len(points) - 1
        while hi > lo + 1:
            mid = (lo + hi) // 2
            if self._red_at(suite, points[lo], points[mid], points[hi], snap):
                hi = mid
            else:
                lo = mid
        return points[hi]

    def _red_at(self, suite: str, green: str, cand: str, red: str, snap: str) -> bool:
        """沿用 MergeGate 的規則：與綠端差異不觸及該套件即綠、與紅端差異不觸及即紅，否則在 cand 快照實跑。"""
        for old, new, verdict in ((green, cand, False), (cand, red, True)):
            diff = changed_paths_between(self.repo, old, new)
            if diff is not None and suite not in select_suites(diff, snap, load_base_declaration(self.repo, old)):
                return verdict
        with merge_snapshot(self.repo, cand) as cand_snap:
            reason = _run_suites([suite], cand_snap, self.repo, self.runner, self.repo, tag=cand)
        if is_undetermined(reason) or is_not_executed(reason):
            raise _BisectUndetermined(reason)
        return bool(reason)


def main(argv: Optional[list] = None) -> int:
    """CLI：periodic-run（執行一輪定期全套件）、periodic-status（印狀態、計數與觸發判定，不執行）。"""
    import argparse

    parser = argparse.ArgumentParser(prog="merge_gate.py")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("periodic-run", "periodic-status"):
        sub.add_parser(name).add_argument("--repo", required=True, help="主 checkout 根目錄")
    args = parser.parse_args(argv)
    suite = PeriodicSuite(args.repo)
    if args.command == "periodic-run":
        result = suite.run()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["result"] in ("green", "skipped") else 1
    try:
        state = suite.read_state()
    except PeriodicStateError as exc:
        print(f"{PERIODIC_LINE_PREFIX} {exc}")
        return 1
    print(json.dumps({"state": state, "pending": suite.pending_count(state), "decision": suite.decide()},
                     ensure_ascii=False, indent=2))
    return 0


_PATH_TOKEN = re.compile(r"docs/work-logs/[^\s'\"`)\]}>,]+\.(?:md|txt)")
# 同一行出現這些讀取寫法才算「讀取實際檔案」；純路徑字串比對與 JSON 資料夾具不算
_READ_CALL = re.compile(r"File\(|readAs|open\(|Path\(|read_text|read_bytes|\bcat\b|\.read\(|load\(")
_CODE_SUFFIXES = (".py", ".sh", ".dart")
_TEST_SCAN_DIRS = ("test", "integration_test")


def _test_files(root: Path) -> list:
    files = []
    for d in _TEST_SCAN_DIRS:
        files += [p for p in (root / d).rglob("*") if p.is_file()]
    for dirpath, dirnames, filenames in os.walk(root / ".claude"):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        if "tests" not in Path(dirpath).relative_to(root).parts:
            continue
        files += [Path(dirpath) / n for n in filenames]
    return [f for f in files if f.suffix in _CODE_SUFFIXES]


def find_exempt_file_reads(root: Path) -> list:
    """守衛：回傳測試程式碼中「同一行以讀取寫法引用豁免清單內且實際存在之檔案」的 (測試檔, 路徑)。

    限制：只辨識路徑字串與讀取呼叫同行的寫法；經常數或變數間接讀取者不在偵測範圍，
    新增此類寫法時須人工確認不讀豁免清單內的實際檔案。
    """
    hits = []
    for f in _test_files(root):
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue  # 守衛掃描中途消失或不可讀的測試檔：無內容可判，略過不影響其他檔
        for line in lines:
            if not _READ_CALL.search(line):
                continue
            for token in _PATH_TOKEN.findall(line):
                if is_reuse_exempt(token) and (root / token).is_file():
                    hits.append((str(f.relative_to(root)), token))
    return sorted(set(hits))


# ---------- 閘門接線：子集計畫與保守落點 ----------
#
# 只有內建 pytest 套件（hooks／scripts／skill:<名稱>）改跑子集；flutter 與專案宣告套件照舊。
# 保守落點：選擇函式拋例外（含依賴缺席的 ImportError）、逾時、回傳 None，或該套件子集為 0 檔時，
# 該套件跑全套件。0 檔退回而非免跑：套件已因路徑規則選中（例如 rules、settings 改動選 hooks——
# hook 測試以 glob 或常數間接讀這些檔），選擇函式卻找不到參照，兩者不一致時以較寬者為準。

SUBSET_SELECT_TIMEOUT_SECONDS = 120.0
SUBSET_LINE_PREFIX = "[合併前測試] 測試子集："
SUBSET_FALLBACK = "退回全套件"


def _select_with_cache(changed: list, root: str) -> list:
    """預設選擇函式：沿用 source_scan_cache 內的掃描結果，不重掃快照。"""
    return select_test_files(changed, root, sources=_sources(root))


def _call_with_timeout(fn: Callable, args: tuple, timeout: float):
    """在 daemon 執行緒內呼叫 fn；逾時拋 TimeoutError（執行緒無法中止，留在背景直到自行結束）。

    執行緒沿用呼叫端的 source_scan_cache 範圍：快取以 threading.local 保存，須明確交給執行緒。
    """
    store, box = getattr(_scan_cache, "store", None), {}

    def work():
        _scan_cache.store = store
        try:
            box["value"] = fn(*args)
        except BaseException as exc:  # 交回呼叫端執行緒重拋，由 plan_test_subsets 記錄並退回全套件
            box["error"] = exc if isinstance(exc, Exception) else RuntimeError(f"選擇函式中止：{exc!r}")

    worker = threading.Thread(target=work, name="merge-gate-test-subset", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError(f"選擇函式逾時 {timeout:g}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _run_selector(selector: Callable, paths: list, snap: str) -> tuple:
    """執行選擇函式，回傳（選中檔清單, 失敗理由）；失敗理由非空時清單為 None。"""
    timeout = SUBSET_SELECT_TIMEOUT_SECONDS
    try:
        selected = _call_with_timeout(selector, (paths, snap), timeout)
    except TimeoutError:
        return None, f"選擇函式逾時 {timeout:g}s"
    except Exception as exc:  # 例外與依賴缺席（ImportError）一律退回全套件；理由寫進閘門日誌
        return None, f"選擇函式失敗：{type(exc).__name__}: {exc}"
    if selected is None:
        return None, "選擇函式回傳 None"
    return list(selected), ""


def plan_test_subsets(paths: list, snap: str, suites: list, log_root: str,
                      selector: Optional[Callable[[list, str], Optional[list]]] = None,
                      full_only: Optional[dict] = None) -> dict:
    """為可跑子集的套件決定測試檔；回傳 {套件: 測試檔（repo 相對）}，不在其中的套件跑全套件。

    full_only：{套件: 理由}，一律跑全套件者（main 定期全套件暫停中、或暫停狀態讀不到）；
    暫停的放行條件是全套件綠燈，子集綠燈不足以證明暫停原因已排除。
    每個可跑子集的套件在 stdout 與 worktree-merge.log 寫一行：選中檔數，或退回全套件與理由。
    """
    decl = load_declaration(snap)
    full_only = full_only or {}
    eligible = []
    for s in suites:
        if (decl is not None and s in decl) or _python_suite_parts(s, snap) is None:
            continue
        if s in full_only:
            _emit_result(log_root, f"{SUBSET_LINE_PREFIX}套件 {s} {SUBSET_FALLBACK}（{full_only[s]}）")
            continue
        eligible.append(s)
    if not eligible:
        return {}
    selected, failure = _run_selector(selector or _select_with_cache, paths, snap)
    plan = {}
    for suite in eligible:
        files, note = [], failure
        if not failure:
            try:
                files = suite_test_subset(suite, snap, selected)
                note = "" if files else "子集 0 檔"
            except Exception as exc:  # pyproject 讀取失敗等：只影響此套件，退回全套件並記錄
                note = f"套件收集範圍解析失敗：{type(exc).__name__}: {exc}"
        if note:
            _emit_result(log_root, f"{SUBSET_LINE_PREFIX}套件 {suite} {SUBSET_FALLBACK}（{note}）")
            continue
        plan[suite] = files
        _emit_result(log_root, f"{SUBSET_LINE_PREFIX}套件 {suite} 選中 {len(files)} 檔")
    return plan


if __name__ == "__main__":
    sys.exit(main())
