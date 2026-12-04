#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""reference-stability-rule8-guard — PreToolUse Hook

偵測 `.claude/` 框架檔案寫入內容中新增的專案層級識別符（ticket ID），
落實 reference-stability 規則 8（框架文件禁止引用專案層級識別符）
「引用性質判準：全禁原則與五類分類」的 hook 強制層。

偵測策略（全禁 + 逐檔淨增量比對）：
  ticket ID 在框架文件的任何出現，除落入第 4 類（被說明對象型，白名單
  路徑）或第 5 類（測試資料型，測試路徑）豁免，一律視為候選違規——
  不再依「跳轉引導詞」句型判斷依賴型 vs 歷史錨點型（該判準已被
  reference-stability-rules.md 規則 8 汰換，見同檔「與舊兩類判準的對應」）。

專案檔案路徑偵測（WARNING-only 新增層）：
  規則 8 條文以「等」開放列舉專案層級識別符，不限 ticket ID——worklog
  路徑、docs/spec 路徑等專案目錄開頭的路徑同樣落入條文範圍（曾有實證：
  框架方法論多處寫入具體 docs/spec/ 路徑，全數通過本守衛的舊版偵測，
  因舊版只認 ticket ID 兩個樣式，未涵蓋路徑類識別符）。判準不是列舉
  「所有可能的專案目錄」，而是「該路徑在其他 consumer 專案是否保證
  存在」：`.claude/` 開頭的路徑跨專案恆存在（框架內部結構，規則 8 明文
  允許），PROJECT_PATH_PREFIXES 所列的專案頂層目錄開頭路徑則不保證
  存在（其他 consumer 專案可能是不同語言、不同目錄結構，甚至無此目錄）。
  對 .claude/ 全量掃描（量測時點：本層級實作當下，逐字元路徑 token 比對，
  已排除 .claude/ 開頭與 code fence）命中 1990 個相異路徑值、分布於 394
  個檔案——規模遠大於可承受的一次性阻擋量（ARCH-016 失效模式：一次把
  大量既有違規轉為阻擋會逼出整批豁免標記，等於廢掉規則），故本層級僅
  WARNING 提示（exit 0，不阻擋）。決策：本層級維持提示、不升級為阻擋——
  升級前須先排除框架既定路徑（FRAMEWORK_MANDATED_PROJECT_*）以外的誤報來源，
  並以新增命中的誤報比例為判準另行評估；提示經 additionalContext 送達模型
  （exit 0 加 stderr 對模型不可見）。

存量凍結機制（避免對既有大量存量違規產生噪音壓力，ARCH-016 失效模式）：
  本 hook 於 PreToolUse（編輯套用前）讀取目標檔案「編輯前」的磁碟內容作為
  該檔的即時基準（不需另存快照檔），套用本次 Edit/Write/MultiEdit 重建
  「編輯後」內容，比較兩者的 ticket ID 命中集合。只有編輯後集合中「編輯前
  不存在」的新增 ID 才觸發阻擋；既有於檔案內的舊 ID（存量）永久視為
  已凍結，不因後續無關編輯而重複觸發。此設計以逐檔即時差異取代靜態
  allowlist 快照，避免「整檔白名單」讓該檔案後續新增違規也被放行的漏洞
  （同一檔案的存量與新增用內容比對區分，而非用路徑層級的全有全無豁免）。

阻擋機制（觀察期誤報率 0/10 後升級為 exit 2）：
  淨增量新增命中且非豁免路徑 → exit 2 阻擋（stdout 於 exit 2 時被
  runtime 丟棄，訊息一律寫 stderr，見 IMP-BAL-001）。行內 marker 逃生閥
  （見下）可豁免個別行的命中，供 self-test 測資與規則正文示範等合法
  場景繞過阻擋，不需整檔或整路徑豁免。

行內 marker 逃生閥：
  語法：`rule8-exempt: <category>:<reason>`（跨檔案類型通用語法，不綁
  HTML comment 或 Python 註解符號）。以命中行為基準：marker 放在命中行
  本身，或命中行的上一行（逐行生效，非整檔放行）。合法 category 共三類：
    - testdata     — 守衛或工具自身 self-test 測資需真實 ID 形態
    - illustration — 規則/方法論正文示範 ID 形態，且不便置於 code fence
    - relocation   — 既有內容的逐字位置搬移，reason 須含來源檔路徑
      （形如「自 <來源檔路徑> 逐字搬移」）。僅限逐字位置搬移，內容有
      任何編修即不適用——本類別的可驗證性正來自「搬移後內容與來源
      段落逐字一致、可 diff 比對」，編修後即失去此基準
  category 不在清單內、reason 為空，或 relocation 類別的 reason 缺來源檔
  路徑，視為格式錯誤，仍阻擋（exit 2）並在 stderr 分別指出錯誤項目，
  不與一般命中共用同一段訊息。

觸發時機: PreToolUse Edit / Write / MultiEdit
掃描範圍: 目標檔案路徑位於 `.claude/` 下，且不在 `.claude/handoff/archive/`
          （該目錄為歷史紀錄，規則 8 明文豁免）；gitignore 命中且未受版控的
          本機檔（如 settings.local.json）不掃描——sync-push 只取 tracked 樹，
          這類檔案不會到達其他 consumer。gitignore 判斷失敗時照常掃描
          （見 is_gitignored_local_file）；路徑任一區段屬 sync 排除契約
          PER_PROJECT_PATTERNS 者同理不掃描，manifest 載入失敗時照常掃描
          （見 is_per_project_path）
偵測樣式（ticket ID 軌，exit 2 可阻擋）:
  - 版本化 ticket ID：`\\d+\\.\\d+\\.\\d+-W\\d+-\\d+`（如 9.9.9-W9-999） rule8-exempt: testdata:格式範例需真實 ID 形態
  - 裸格式 ticket ID：`W\\d+-\\d+`（如 W9-999） rule8-exempt: testdata:格式範例需真實 ID 形態
偵測樣式（專案路徑軌，WARNING-only，exit 0 不阻擋）:
  - 完整路徑 token 以 PROJECT_PATH_PREFIXES（docs/、lib/、test/、
    integration_test/）任一前綴開頭，且以常見框架檔案副檔名
    （md/py/dart/yaml/yml/json/txt/svg）結尾
  - 完整 token 以 `.claude/` 開頭者排除（框架內部結構，規則 8 允許）
放行例外（不視為 ticket ID 候選）:
  - 框架 error-pattern ID（PC-xxx / IMP-xxx / ARCH-xxx）與其檔名
  - 日期字串（YYYY-MM-DD）
  - Claude Code 版本號（CC 開頭 + 版本數字）
  - code fence（```...```）內的內容（格式示範，非實際引用）
機械可判定豁免（reference-stability-rules.md 規則 8 §引用性質判準）:
  - 第 4 類（被說明對象型）：路徑落在 WHITELIST_PATHS（成員上限 3，
    目前僅 .claude/references/ticket-id-conventions.md）
  - 第 5 類（測試資料型）：路徑含 /tests/ 目錄區段，或檔名符合
    test_*.py / *_test.py
行為: 命中新增 ticket ID 且非豁免路徑、且未被有效 marker 涵蓋
      → exit 2 阻擋（stderr 含命中清單、規則出處、marker 語法範例）
      marker 存在但格式錯誤（未知 category / 理由為空）
      → exit 2 阻擋（stderr 另段說明格式錯誤，不與一般命中訊息合併）
      無新增命中 / 全屬既有存量 / 非掃描範圍 / 豁免路徑 / 輸入異常 /
      新增命中全數被有效 marker 涵蓋
      → 靜默放行（既有存量命中額外寫入 debug 日誌供觀察）
      命中新增專案路徑且未被有效 marker 涵蓋（含 marker 格式錯誤）
      → exit 0 放行 + stderr 寫入 WARNING（不影響 exit code，與 ticket ID
      軌並列獨立判斷；兩軌同時命中時 stderr 依序含兩段訊息，exit code
      仍完全由 ticket ID 軌決定）

對應規則：.claude/references/reference-stability-rules.md 規則 8
及其「引用性質判準：全禁原則與五類分類」章節
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

# import 期失敗不攔截：例外照常拋出，直譯器以 exit 1 結束（非 exit 2，仍放行），
# runtime 記為 non-blocking error、relay 轉告模型（hook-system-operations〈輸出規範〉）
from lib import setup_hook_logging, run_hook_safely, read_json_from_stdin
from lib.hook_io import emit_hook_output
from lib.ticket_id_pattern import (
    SEARCH_BOUNDED_RE as VERSIONED_TICKET_PATTERN,
    BARE_BOTH_BOUNDED_RE as BARE_TICKET_PATTERN,
)


EXIT_ALLOW = 0
EXIT_BLOCK = 2

# 掃描範圍：位於 .claude/ 下，排除 handoff/archive（歷史紀錄豁免）
SCAN_PREFIX = ".claude/"
EXEMPT_DIR_PREFIX = ".claude/handoff/archive/"

# 第 4 類白名單（被說明對象型）。成員上限 3（reference-stability-rules.md
# §第 4 類白名單明文規定）；超過 3 個須改用可陳述的通用條件取代逐檔列舉。
WHITELIST_PATHS = frozenset(
    {
        ".claude/references/ticket-id-conventions.md",
    }
)

# 第 5 類豁免（測試資料型）路徑樣式
TEST_DIR_SEGMENT = "/tests/"
TEST_FILENAME_PATTERN = re.compile(r"^(test_.+\.py|.+_test\.py)$")

# 專案 ticket ID 樣式（SSOT：lib.ticket_id_pattern，import 時已別名為本名稱）

# 放行例外樣式（框架內部識別符 / 外部平台版本 / 日期，規則 8 明文允許）
FRAMEWORK_ERROR_PATTERN_ID = re.compile(r"\b(?:PC|IMP|ARCH)-\d+\b")
DATE_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
CC_VERSION_PATTERN = re.compile(r"\bCC\s+\d+\.\d+(?:\.\d+)?\b")

# Code fence（```...```，含語言標記行）：格式示範內容不視為實際引用
# 開閉皆須位於行首（允許前導空白），行內三反引號字面（shell 指令示範等，
# CommonMark 定義為 code span 而非 fence）不再構成邊界（IMP-BAL-020）。
CODE_FENCE_PATTERN = re.compile(
    r"^[ \t]*```.*?^[ \t]*```[ \t]*$", re.DOTALL | re.MULTILINE
)

# 行內 marker 逃生閥：`rule8-exempt: <category>:<reason>`
MARKER_PATTERN = re.compile(r"rule8-exempt:\s*([A-Za-z_]+):(.*)")
VALID_MARKER_CATEGORIES = frozenset({"testdata", "illustration", "relocation"})

# relocation 類別專屬：reason 須含來源檔路徑（帶副檔名的路徑片段，如
# ".claude/pm-rules/parallel-dispatch.md"），供判斷「是否確實指出搬移來源」
RELOCATION_SOURCE_PATH_PATTERN = re.compile(
    r"\S+\.(?:md|py|dart|ya?ml|json|txt|svg)\b"
)

# 專案層級檔案路徑偵測（規則 8「等」開放列舉的路徑類識別符，非僅 ticket
# ID）。判準是「該路徑在其他 consumer 專案是否保證存在」，不是列舉所有
# 可能的專案目錄：`.claude/` 開頭的路徑跨專案恆存在（框架內部結構），
# 下列前綴則是常見專案頂層目錄、在其他 consumer 專案不保證存在（可能是
# 不同語言、不同目錄結構，甚至無此目錄）。新增專案類型的頂層目錄可直接
# 擴充此 tuple，不影響判準本身；此清單非豁免類白名單（無成員上限規定）。
PROJECT_PATH_PREFIXES = ("docs/", "lib/", "test/", "integration_test/")

# 框架既定的專案路徑：框架本身要求每個 consumer 都有（doc-flow 的版本索引與
# 工作日誌目錄），在其他 consumer 保證存在，不屬規則 8 的專案層級識別符。
# 精確檔名比對 FRAMEWORK_MANDATED_PROJECT_FILES；目錄比對前綴。
FRAMEWORK_MANDATED_PROJECT_FILES = frozenset({"docs/todolist.yaml"})
FRAMEWORK_MANDATED_PROJECT_DIRS = ("docs/work-logs/",)


def is_framework_mandated_project_path(token: str) -> bool:
    """路徑 token 是否為框架既定、每個 consumer 都存在的專案路徑。"""
    return (
        token in FRAMEWORK_MANDATED_PROJECT_FILES
        or token.startswith(FRAMEWORK_MANDATED_PROJECT_DIRS)
    )


# doc／doc-flow skill 以固定檔名管理的 consumer 文件（file_locator、batch_init、
# test_map、validate 寫死的檔名）。與 FRAMEWORK_MANDATED 分開：未採用 doc 系統的
# consumer 沒有這些檔，不符合「每個 consumer 保證存在」；但檔名由框架定義、各
# consumer 相同，引用它描述的是框架 schema，不是某個專案的識別符，規則 8 防的
# 跨專案死連結（指向只有單一專案才有的內容）不成立。只收精確檔名：docs/spec/、
# docs/usecases/ 等目錄底下的檔是專案內容（如某份規格），仍屬專案路徑。
FRAMEWORK_DEFINED_DOC_FILES = frozenset({
    "docs/proposals-tracking.yaml",
    "docs/traceability.yaml",
    "docs/domain-map.md",
    "docs/non-domain-paths.yaml",
    "docs/app-use-cases.md",
})

# 框架目錄本身（本 hook 位於 <framework>/hooks/）。用於判定相對路徑 token 是否
# 指向框架內既有檔（如 skill 內 lib/messages.py）——那是框架內部結構的相對寫法，
# 不是 consumer 的 lib/。
_FRAMEWORK_DIR = Path(__file__).resolve().parent.parent
# 走訪框架目錄時略過的子目錄：執行期產物與巢狀 worktree 快照，不屬框架檔
_FRAMEWORK_WALK_SKIP_DIRS = frozenset({
    "worktrees", "hook-logs", "logs", ".venv", "__pycache__", "node_modules",
})
_framework_rel_paths: Optional[frozenset] = None


def _framework_relative_paths() -> frozenset:
    """框架目錄下所有檔案的相對路徑（posix），首次呼叫時走訪並快取。

    只在出現路徑候選時才走訪，未命中的編輯不付此成本。走訪失敗回傳空集合
    （此時不排除任何候選，誤差方向為多提示，不會漏報）。
    """
    global _framework_rel_paths
    if _framework_rel_paths is not None:
        return _framework_rel_paths
    collected = set()
    try:
        for dirpath, dirnames, filenames in os.walk(_FRAMEWORK_DIR):
            dirnames[:] = [d for d in dirnames if d not in _FRAMEWORK_WALK_SKIP_DIRS]
            rel_dir = Path(dirpath).relative_to(_FRAMEWORK_DIR).as_posix()
            for name in filenames:
                collected.add(name if rel_dir == "." else f"{rel_dir}/{name}")
    except OSError as exc:
        # 走訪失敗不中斷守衛：回傳空集合，等同不排除（多提示而非漏報）
        sys.stderr.write(f"[rule8 守衛] 走訪框架目錄失敗，路徑軌不排除框架內相對路徑：{exc}\n")
        collected = set()
    _framework_rel_paths = frozenset(collected)
    return _framework_rel_paths


def resolves_inside_framework(token: str) -> bool:
    """路徑 token 是否為框架內既有檔的相對路徑（任一層目錄下有同一相對路徑）。"""
    suffix = "/" + token
    return any(
        rel == token or rel.endswith(suffix) for rel in _framework_relative_paths()
    )

# 路徑類命中的完整 token 樣式：從最外層邊界（行首 / 空白 / 反引號 / 引號 /
# 括號）開始比對到副檔名結尾，取得的是完整路徑而非任意子字串——避免
# ".claude/skills/lib/foo.py" 這類巢狀路徑中的 "lib/foo.py" 子字串被誤判
# 為專案路徑（完整路徑其實以 .claude/ 開頭，屬框架內部結構，規則 8 允許）。
# 副檔名沿用 RELOCATION_SOURCE_PATH_PATTERN 同一組常見框架檔案類型。
PROJECT_PATH_TOKEN_PATTERN = re.compile(
    r"(?:(?<=[\s`'\"(\[])|^)((?:\.?[\w.\-]+/)+[\w.\-]+\.(?:md|py|dart|ya?ml|json|txt|svg))\b"
)


def _nearest_existing_ancestor(path: Path) -> Optional[Path]:
    """由 path 向上尋找第一個實際存在的祖先目錄（含 path 自身）。

    Write 建立的新檔可能位於尚不存在的巢狀目錄下（例如
    .claude/references/new-dir/foo.md，new-dir 尚未建立），此時單取
    parent 仍可能不存在，git -C 對不存在目錄會直接執行失敗。逐層上溯
    找到第一個存在的目錄，才能保證 git -C 有效執行。

    走到檔案系統根目錄仍不存在（理論上不會發生，Path("/") 恆存在）時
    回傳 None，交由呼叫端 fail-open。
    """
    current = path
    while not current.exists():
        parent = current.parent
        if parent == current:
            return None
        current = parent
    return current


def _get_repo_root(start_path: str) -> Optional[str]:
    """以 git rev-parse --show-toplevel 取得 start_path 所在的 repo/worktree 根目錄。

    worktree 內執行時本指令回傳該 worktree 自身的根目錄（例如
    <repo>/.claude/worktrees/agent-<id>/），非主倉庫根目錄——這正是本函式
    據以剝除 worktree 前綴、還原專案內真實相對路徑的關鍵行為。

    start_path 本身或其上層目錄可能尚不存在（Write 在尚未建立的巢狀
    目錄下新建檔案），故先以 _nearest_existing_ancestor 向上尋找第一個
    實際存在的祖先目錄，再以該目錄作為 git -C 的起點——不存在的目錄
    對 git -C 一律執行失敗，直接以檔案自身路徑呼叫會誤判為「無法判定」
    而漏掃（新建巢狀目錄下的框架檔案這條產生路徑）。

    fail-open：git 不可用、非 git 目錄、或任何執行異常一律回傳 None，
    交由呼叫端視為「無法判定」（見 normalize_relpath 的保守放行邏輯，
    對應既有語意不變要求）。
    """
    try:
        start_dir = Path(start_path)
        if not start_dir.is_dir():
            start_dir = start_dir.parent
        existing_dir = _nearest_existing_ancestor(start_dir)
        if existing_dir is None:
            return None
        result = subprocess.run(
            ["git", "-C", str(existing_dir), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return None
        root = result.stdout.strip()
        return root or None
    except (OSError, subprocess.SubprocessError) as e:
        logging.getLogger("reference-stability-rule8-guard").warning(
            "git rev-parse --show-toplevel 失敗（fail-open 回傳 None）: cwd=%s, %s: %s",
            start_path, type(e).__name__, e,
        )
        return None


def normalize_relpath(file_path: str) -> Optional[str]:
    """取出檔案路徑相對於 repo/worktree 根目錄、且以 .claude/ 開頭的相對片段。

    錨定於路徑開頭判斷（而非子字串搜尋），避免 worktree 絕對路徑
    （<repo>/.claude/worktrees/agent-<id>/docs/...）中路徑本身含有的
    .claude/ 片段，被誤判為該檔案落在 .claude/ 掃描範圍內。

    相對路徑輸入（無法用 Path.is_absolute() 判定為絕對路徑者，即既有
    測試與 --self-test 沿用的裸相對路徑形態）視為已相對於 repo root，
    不另外呼叫 git 取根目錄。

    絕對路徑輸入：以 git rev-parse --show-toplevel 求出所在 repo/worktree
    的根目錄，再取相對路徑。取不到根目錄（非 git 目錄、git 不可用）或
    檔案不在該根目錄之下，回傳 None（is_scanned_path 因此判為不在掃描
    範圍，即 fail-open——寧可漏掃亦不誤擋，對應 acceptance 7）。
    """
    if not file_path:
        return None
    normalized = file_path.replace("\\", "/")

    if not Path(normalized).is_absolute():
        return normalized if normalized.startswith(SCAN_PREFIX) else None

    repo_root = _get_repo_root(normalized)
    if repo_root is None:
        return None

    try:
        rel = Path(normalized).resolve().relative_to(Path(repo_root).resolve())
    except ValueError:
        return None

    rel_str = str(rel).replace("\\", "/")
    return rel_str if rel_str.startswith(SCAN_PREFIX) else None


def is_scanned_path(file_path: str) -> bool:
    """判斷檔案路徑是否落在規則 8 掃描範圍（.claude/ 下，排除 handoff/archive）。"""
    rel = normalize_relpath(file_path)
    if rel is None:
        return False
    if rel.startswith(EXEMPT_DIR_PREFIX):
        return False
    return True


def is_gitignored_local_file(file_path: str) -> bool:
    """判斷檔案是否為 gitignore 命中且未受版控的本機檔（不隨 sync 擴散）。

    規則 8 的前提是框架檔會經 sync-push 擴散到其他 consumer；sync-push 以
    git archive 只取 tracked 樹，untracked 且 gitignore 命中的檔案（如
    settings.local.json）不會離開本專案，前提不成立。`git check-ignore`
    預設對 tracked 檔一律回報「未忽略」，與 sync 的取檔範圍一致：被強制
    加入版控的 gitignore 命中檔仍照常掃描。

    只有 git 明確回報「忽略」（returncode 0）才回傳 True。判斷本身失敗
    （git 不可用、逾時、例外、returncode 128）一律回傳 False，照常掃描：
    本判斷是放寬，失效方向是放行，判斷失敗不得落在放行側。相對路徑輸入
    沒有可靠的 repo 起點，同樣回傳 False。
    """
    if not file_path:
        return False
    path = Path(file_path.replace("\\", "/"))
    if not path.is_absolute():
        return False

    log = logging.getLogger("reference-stability-rule8-guard")
    try:
        resolved = path.resolve()
        existing_dir = _nearest_existing_ancestor(resolved.parent)
        if existing_dir is None:
            return False
        result = subprocess.run(
            ["git", "-C", str(existing_dir), "check-ignore", "-q", str(resolved)],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.warning(
            "git check-ignore 失敗（照常掃描）: path=%s, %s: %s",
            file_path, type(e).__name__, e,
        )
        return False

    if result.returncode not in (0, 1):
        log.warning(
            "git check-ignore 非預期結束碼（照常掃描）: path=%s, rc=%s, stderr=%s",
            file_path, result.returncode, result.stderr.strip(),
        )
    return result.returncode == 0


def _load_per_project_patterns() -> Optional[frozenset]:
    """取 sync 排除契約的 PER_PROJECT_PATTERNS（SSOT：lib.sync_exclude_manifest）。

    import 失敗回傳 None，呼叫端落在保守側（不豁免、照常掃描）；失敗寫 stderr
    與日誌（規則 4：失敗必須可見）。
    """
    try:
        from lib.sync_exclude_manifest import PER_PROJECT_PATTERNS
        return frozenset(PER_PROJECT_PATTERNS)
    except Exception as e:  # 任何載入失敗都須落在不豁免側，且已寫 stderr 與日誌
        msg = f"sync_exclude_manifest 載入失敗（不豁免，照常掃描）: {type(e).__name__}: {e}"
        logging.getLogger("reference-stability-rule8-guard").warning(msg)
        print(f"[reference-stability-rule8-guard] {msg}", file=sys.stderr)
        return None


def is_per_project_path(file_path: str) -> bool:
    """路徑任一區段（整段相等）屬 PER_PROJECT_PATTERNS 時回傳 True。

    這類目錄被 sync 雙向排除，不會到達其他 consumer，規則 8 的失效軸
    （跨專案 sync）不成立。區段須整段相等，部分包含不算。
    """
    rel = normalize_relpath(file_path)
    if rel is None:
        return False
    patterns = _load_per_project_patterns()
    if not patterns:
        return False
    return any(part in patterns for part in rel.split("/"))


def is_class4_whitelisted(file_path: str) -> bool:
    """第 4 類（被說明對象型）豁免：路徑落在 WHITELIST_PATHS。"""
    rel = normalize_relpath(file_path)
    return rel in WHITELIST_PATHS if rel is not None else False


def is_class5_test_path(file_path: str) -> bool:
    """第 5 類（測試資料型）豁免：路徑含 /tests/ 或檔名符合 test_*.py / *_test.py。"""
    rel = normalize_relpath(file_path)
    if rel is None:
        return False
    if TEST_DIR_SEGMENT in rel:
        return True
    return bool(TEST_FILENAME_PATTERN.match(Path(rel).name))


def is_exempt_path(file_path: str) -> bool:
    """第 4 / 5 類機械可判定豁免的合併判斷。"""
    return is_class4_whitelisted(file_path) or is_class5_test_path(file_path)


def _strip_exempt_spans(text: str) -> str:
    """將放行例外樣式（框架 ID / 日期 / CC 版本）從文字中挖除，避免誤判為專案 ticket ID。

    挖除而非僅檢查是否存在，可避免例外樣式與 ticket 樣式在同一段落中
    因位置相鄰而互相干擾判定。
    """
    text = FRAMEWORK_ERROR_PATTERN_ID.sub(" ", text)
    text = DATE_PATTERN.sub(" ", text)
    text = CC_VERSION_PATTERN.sub(" ", text)
    return text


def _blank_match_preserving_newlines(match: "re.Match[str]") -> str:
    """把命中片段的非換行字元換成空白、換行字元原樣保留（子函式供 re.sub 呼叫）。"""
    return "".join("\n" if ch == "\n" else " " for ch in match.group(0))


def _strip_code_fences_preserve_lines(text: str) -> str:
    """挖除 code fence（```...```）內容，但保留原始換行位置與行號對應。

    與逐字元替換為單一空白（會使多行 fence 併為一行、行號位移）不同，
    本函式僅將 fence 命中片段內的非換行字元換成空白，換行字元原樣保留。
    效果：fence 起訖標記所在行的行號不變，且 fence 結束標記 ``` 之後
    「同一行殘留的文字」不在命中片段內，不受影響——這是 fence 標記與
    內容同行時的唯一判定依據（曾因整段挖除與逐行行區間排除各自實作而
    邊界不一致，導致命中在其中一份實作被排除、另一份未排除而漏擋）。
    """
    return CODE_FENCE_PATTERN.sub(_blank_match_preserving_newlines, text)


def find_ticket_id_hits_with_lines(text: str) -> List[Tuple[str, int]]:
    """逐行找出專案 ticket ID 候選，回傳 (ticket_id, line_index) list（0-based，不去重）。

    單一事實來源：pattern 掃描與 code fence 排除的唯一實作，
    find_ticket_id_hits 為其去重保序投影。

    marker 逃生閥判定需要逐行結果（生效範圍以行為單位，需知道每筆命中
    落在哪一行才能判斷該行或上一行是否有有效 marker）；fence 排除改用
    _strip_code_fences_preserve_lines 的逐字元挖除（保留行號對應），
    不再有第二套獨立的行區間排除邏輯與其分歧。
    """
    if not text:
        return []
    cleaned = _strip_code_fences_preserve_lines(text)
    hits: List[Tuple[str, int]] = []
    for idx, line in enumerate(cleaned.split("\n")):
        cleaned_line = _strip_exempt_spans(line)
        for pattern in (VERSIONED_TICKET_PATTERN, BARE_TICKET_PATTERN):
            for match in pattern.finditer(cleaned_line):
                hits.append((match.group(0), idx))
    return hits


def find_ticket_id_hits(text: str) -> List[str]:
    """在文字中找出專案 ticket ID 候選（已排除放行例外與 code fence），去重保序。

    改為 find_ticket_id_hits_with_lines 的去重保序投影，不再自行做整段
    pattern 掃描與 fence 挖除。兩函式對 fence 邊界的判定因此共用同一份
    實作，結構上不可能再漂移（先前發現的「fence 結束標記與內容同行」
    漏擋即源自兩份獨立實作邊界不一致）。

    全禁原則下本函式即為完整偵測器，不再區分依賴型 / 歷史錨點型——
    是否觸發阻擋改由呼叫端以「編輯前後淨增量」與「行內 marker」判斷
    （見 main / filter_marker_exempt）。
    """
    if not text:
        return []
    hits: List[str] = []
    seen = set()
    for value, _line_idx in find_ticket_id_hits_with_lines(text):
        if value not in seen:
            seen.add(value)
            hits.append(value)
    return hits


def find_project_path_hits_with_lines(text: str) -> List[Tuple[str, int]]:
    """逐行找出專案層級檔案路徑候選，回傳 (path, line_index) list（0-based，不去重）。

    與 find_ticket_id_hits_with_lines 為並列的獨立偵測軸（同一份規則 8，
    不同識別符類型），共用同一套 code fence 排除實作
    （_strip_code_fences_preserve_lines）與逐行 marker 生效範圍設計，
    使 filter_marker_exempt 可原樣套用於兩種命中類型。

    豁免判斷：完整路徑 token 以 `.claude/`（SCAN_PREFIX）開頭者一律排除
    （框架內部結構，規則 8 明文允許）；其餘 token 只有以
    PROJECT_PATH_PREFIXES 任一前綴開頭才視為候選。
    """
    if not text:
        return []
    cleaned = _strip_code_fences_preserve_lines(text)
    hits: List[Tuple[str, int]] = []
    for idx, line in enumerate(cleaned.split("\n")):
        for match in PROJECT_PATH_TOKEN_PATTERN.finditer(line):
            token = match.group(1)
            if token.startswith(SCAN_PREFIX):
                continue
            if is_framework_mandated_project_path(token):
                continue
            if token in FRAMEWORK_DEFINED_DOC_FILES:
                continue
            if token.startswith(PROJECT_PATH_PREFIXES) and not resolves_inside_framework(token):
                hits.append((token, idx))
    return hits


def find_project_path_hits(text: str) -> List[str]:
    """在文字中找出專案層級檔案路徑候選（已排除 .claude/ 開頭與 code fence），去重保序。

    為 find_project_path_hits_with_lines 的去重保序投影，結構對稱
    find_ticket_id_hits 之於 find_ticket_id_hits_with_lines 的關係。
    """
    if not text:
        return []
    hits: List[str] = []
    seen = set()
    for value, _line_idx in find_project_path_hits_with_lines(text):
        if value not in seen:
            seen.add(value)
            hits.append(value)
    return hits


def _read_existing_file(file_path: str) -> str:
    """讀取檔案編輯前的磁碟內容；不存在或無法解碼時回傳空字串（視為新檔）。"""
    try:
        return Path(file_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def reconstruct_pre_post_text(
    tool_name: str, tool_input: dict, file_path: str
) -> Tuple[str, str]:
    """讀取編輯前檔案內容並套用本次工具呼叫，回傳 (pre_text, post_text)。

    設計目的：以「編輯前磁碟內容」作為該檔存量的即時基準，取代另存快照檔——
    檔案既有的 ticket ID 天然落在 pre_text 中而被視為存量凍結，僅 post_text
    相對 pre_text 新增的命中才是本次操作引入的違規。

    重建失敗時的保守退化：old_string 在 pre_text 中找不到（例如 pre_text
    讀取失敗，或呼叫端傳入的片段與磁碟內容不一致）時，退化為
    pre_text=""、post_text=新增片段本身，確保寧可多掃也不漏掃。
    """
    pre_text = _read_existing_file(file_path)

    if tool_name == "Write":
        content = tool_input.get("content")
        post_text = content if isinstance(content, str) else ""
        return pre_text, post_text

    if tool_name == "Edit":
        old_string = tool_input.get("old_string")
        new_string = tool_input.get("new_string")
        if not isinstance(old_string, str) or not isinstance(new_string, str):
            return pre_text, pre_text
        if old_string and old_string in pre_text:
            if tool_input.get("replace_all"):
                post_text = pre_text.replace(old_string, new_string)
            else:
                post_text = pre_text.replace(old_string, new_string, 1)
            return pre_text, post_text
        # old_string 不在 pre_text 中（罕見）：退化為保守模式
        return "", new_string

    if tool_name == "MultiEdit":
        edits = tool_input.get("edits")
        if not isinstance(edits, list):
            return pre_text, pre_text
        post_text = pre_text
        fallback_new_parts: List[str] = []
        reconstruction_failed = False
        for edit in edits:
            if not isinstance(edit, dict):
                continue
            old_string = edit.get("old_string")
            new_string = edit.get("new_string")
            if not isinstance(old_string, str) or not isinstance(new_string, str):
                continue
            fallback_new_parts.append(new_string)
            if old_string and old_string in post_text:
                if edit.get("replace_all"):
                    post_text = post_text.replace(old_string, new_string)
                else:
                    post_text = post_text.replace(old_string, new_string, 1)
            else:
                reconstruction_failed = True
        if reconstruction_failed:
            # 任一 edit 重建失敗：整體退化為保守模式，僅掃描新增片段集合
            return "", "\n".join(fallback_new_parts)
        return pre_text, post_text

    return pre_text, pre_text


def diff_new_hits(
    pre_text: str,
    post_text: str,
    finder=find_ticket_id_hits,
) -> List[str]:
    """回傳 post_text 相對 pre_text 淨增量的命中（去重保序）。

    finder 預設為 find_ticket_id_hits（既有呼叫端行為不變）；傳入
    find_project_path_hits 可複用同一套淨增量比對邏輯處理路徑類命中，
    避免另寫一份幾乎相同的比對函式（DRY）。
    """
    pre_hits = set(finder(pre_text))
    post_hits = finder(post_text)

    new_hits: List[str] = []
    seen = set()
    for hit in post_hits:
        if hit in pre_hits or hit in seen:
            continue
        seen.add(hit)
        new_hits.append(hit)
    return new_hits


def build_marker_syntax_hint() -> str:
    """組合 marker 逃生閥語法說明與三個 category 的具體範例（訊息共用片段）。"""
    return (
        "逃生閥語法（放在命中行本身，或命中行的上一行）：`rule8-exempt: <category>:<reason>`\n"
        "合法 category：\n"
        "  testdata    — 守衛或工具自身 self-test 測資需真實 ID 形態，例：\n"
        "                rule8-exempt: testdata:self-test 存量凍結案例需真實 ID 形態\n"
        "  illustration — 規則/方法論正文示範 ID 形態，且不便置於 code fence，例：\n"
        "                rule8-exempt: illustration:規則 8 主表展示裸格式與版本化格式差異\n"
        "  relocation  — 既有內容的逐字位置搬移，reason 須含來源檔路徑，例：\n"
        "                rule8-exempt: relocation:自 .claude/pm-rules/parallel-dispatch.md 逐字搬移\n"
    )


def build_block_message(file_path: str, blocked_hits: List[str]) -> str:
    """組合一般命中阻擋訊息：命中清單 + 規則出處 + 處置建議 + marker 語法。"""
    hits_display = "、".join(blocked_hits)
    return (
        f"[BLOCKED][reference-stability-rule8] 本次操作已被阻擋（exit 2）："
        f".claude/ 框架檔案新增內容含專案層級 ticket ID 引用：{file_path}\n"
        f"新增命中：{hits_display}\n"
        f"依據：.claude/references/reference-stability-rules.md 規則 8"
        f"「引用性質判準：全禁原則與五類分類」（框架文件禁止引用專案層級識別符，"
        f"跨專案 sync 後會變成死連結；既有於檔案內的存量引用不重複觸發本阻擋）。\n"
        f"處置：依五類分類移除該 ticket ID——論證依據型改自足 WHY 或先寫方法論"
        f"再引用；時點標注型改標日期；案例敘事主詞型改描述性標籤。若此路徑本應屬"
        f"第 4 類（被說明對象型）或第 5 類（測試資料型），請確認路徑落在白名單"
        f"（.claude/references/ticket-id-conventions.md）或測試路徑（/tests/、"
        f"test_*.py、*_test.py）。\n"
        f"{build_marker_syntax_hint()}"
        f"這是阻擋（exit 2），非提示——若確認此 ID 屬合法情境（測資 / 示範），"
        f"請在命中行本身或命中行的上一行加上逃生閥 marker 後重試。"
    )


def build_path_warning_message(file_path: str, new_paths: List[str]) -> str:
    """組合專案路徑類新增命中的 WARNING 訊息（非阻擋，exit 0）。

    與 build_block_message（ticket ID，exit 2）並列但語氣與行為不同：
    路徑類命中規模過大（全量掃描 .claude/ 命中 1990 個相異路徑值、
    分布 394 個檔案，見模組 docstring），一次轉為阻擋會逼出整批豁免
    標記而廢掉規則，故本層級僅提示不阻擋（升級條件見模組 docstring）。
    """
    paths_display = "、".join(new_paths)
    return (
        f"[WARNING][reference-stability-rule8] .claude/ 框架檔案新增內容含"
        f"專案層級檔案路徑引用：{file_path}\n"
        f"新增命中：{paths_display}\n"
        f"依據：.claude/references/reference-stability-rules.md 規則 8"
        f"（框架文件禁止引用專案層級識別符，worklog 路徑等專案目錄開頭的"
        f"路徑在其他 consumer 專案 sync 後會變成死連結；既有於檔案內的"
        f"存量引用不重複觸發本提示）。\n"
        f"處置：改引用 `.claude/` 框架檔案路徑，或抽象化為不依賴具體專案"
        f"路徑的描述；若屬合法情境（如 error-pattern 記載歷史事實），"
        f"可用行內 marker 豁免。\n"
        f"{build_marker_syntax_hint()}"
        f"這是 WARNING（exit 0），不阻擋本次操作；此層級維持僅提示。"
    )


def build_marker_format_error_message(
    file_path: str, line_idx: int, category: str, reason: str
) -> str:
    """組合 marker 格式錯誤訊息（獨立段落，不與一般命中訊息合併）。"""
    line_no = line_idx + 1
    problems = []
    if category not in VALID_MARKER_CATEGORIES:
        problems.append(
            f"category「{category}」不在合法清單（testdata / illustration / relocation）"
        )
    if not reason:
        problems.append("reason 為空（僅寫 category 視為無條件旁路，禁止）")
    if (
        category == "relocation"
        and reason
        and not RELOCATION_SOURCE_PATH_PATTERN.search(reason)
    ):
        problems.append(
            "relocation 類別缺來源檔路徑（reason 須含帶副檔名的檔案路徑片段，"
            "形如「自 <來源檔路徑> 逐字搬移」）"
        )
    problem_text = "；".join(problems) if problems else "格式不符"
    return (
        f"[BLOCKED][reference-stability-rule8] marker 格式錯誤，仍阻擋（exit 2）："
        f"{file_path} 第 {line_no} 行\n"
        f"問題：{problem_text}\n"
        f"{build_marker_syntax_hint()}"
    )


def _find_marker_lines(post_text: str) -> Dict[int, Tuple[bool, str, str]]:
    """逐行掃描 marker 語法，回傳 {行索引: (是否有效, category, reason)}。

    relocation 類別額外要求 reason 含來源檔路徑（RELOCATION_SOURCE_PATH_PATTERN）；
    缺路徑時即使 category / reason 本身合法，仍判定整體無效（is_valid=False），
    交由 build_marker_format_error_message 產生獨立的格式錯誤說明。
    """
    marker_info: Dict[int, Tuple[bool, str, str]] = {}
    for idx, line in enumerate(post_text.split("\n")):
        match = MARKER_PATTERN.search(line)
        if not match:
            continue
        category = match.group(1)
        reason = match.group(2).strip()
        is_valid = category in VALID_MARKER_CATEGORIES and bool(reason)
        if is_valid and category == "relocation":
            is_valid = bool(RELOCATION_SOURCE_PATH_PATTERN.search(reason))
        marker_info[idx] = (is_valid, category, reason)
    return marker_info


def filter_marker_exempt(
    file_path: str,
    post_text: str,
    new_hits: List[str],
    hits_with_lines_finder=find_ticket_id_hits_with_lines,
) -> Tuple[List[str], List[str]]:
    """依行內 marker 逃生閥篩選新增命中，回傳 (blocked_hits, format_error_messages)。

    以命中行為基準判定（逐行生效，非整檔放行）：同一筆命中若命中行本身
    或命中行的上一行有有效 marker → 豁免；若有 marker 但格式錯誤（未知
    category 或理由為空）→ 該命中仍阻擋，且產生獨立的格式錯誤訊息。

    `hits_with_lines_finder` 預設為 find_ticket_id_hits_with_lines（既有
    呼叫端行為不變）；傳入 find_project_path_hits_with_lines 可讓路徑類
    命中沿用同一套 marker 逃生閥機制（同一組 rule8-exempt category），
    不需為路徑類另寫一份豁免判斷邏輯。

    前提（呼叫端契約）：`new_hits` 必須是針對同一份 `post_text` 呼叫
    `hits_with_lines_finder` 對應的去重投影函式（find_ticket_id_hits /
    find_project_path_hits）得到結果的子集。此契約由單一事實來源保證
    成立——兩組 finder 皆為對應 with_lines 版本的去重投影（見各自函式），
    故 `new_hits` 中的每個值必然能在 `hits_with_lines_finder(post_text)`
    找到至少一筆對應的 (value, line_idx)。曾經需要的「找不到對應行時
    fail-closed 阻擋」保底分支（因兩函式各自獨立實作 fence 排除、邊界
    可能不一致）已隨重構結構性消除，不再需要，故移除。若未來任一呼叫端
    違反此契約（傳入非源自對應 finder(post_text) 的 new_hits），本函式會
    靜默忽略該值——這是既有風險面，留意 main() 為唯一生產路徑且已符合
    契約。
    """
    marker_info = _find_marker_lines(post_text)
    new_hits_set = set(new_hits)
    hits_with_lines = hits_with_lines_finder(post_text)

    blocked: List[str] = []
    seen_blocked = set()
    format_error_messages: List[str] = []
    seen_error_lines: Set[int] = set()

    for value, line_idx in hits_with_lines:
        if value not in new_hits_set:
            continue

        exempted = False
        invalid_marker_line: Optional[int] = None
        for marker_line in (line_idx, line_idx - 1):
            if marker_line in marker_info:
                is_valid, _category, _reason = marker_info[marker_line]
                if is_valid:
                    exempted = True
                    break
                if invalid_marker_line is None:
                    invalid_marker_line = marker_line

        if exempted:
            continue

        if invalid_marker_line is not None:
            if invalid_marker_line not in seen_error_lines:
                seen_error_lines.add(invalid_marker_line)
                _is_valid, category, reason = marker_info[invalid_marker_line]
                format_error_messages.append(
                    build_marker_format_error_message(
                        file_path, invalid_marker_line, category, reason
                    )
                )
            continue

        if value not in seen_blocked:
            seen_blocked.add(value)
            blocked.append(value)

    return blocked, format_error_messages


def build_path_warning_output(file_path: str, pre_text: str, post_text: str) -> Optional[str]:
    """計算路徑類新增命中並組合 WARNING 訊息；無新增命中或全數豁免時回傳 None。"""
    return compute_path_warning(file_path, pre_text, post_text)[0]


def compute_path_warning(
    file_path: str, pre_text: str, post_text: str
) -> Tuple[Optional[str], List[str]]:
    """回傳（WARNING 訊息或 None, 未被 marker 豁免的新增路徑命中）。

    本函式輸出恆為 WARNING（不影響 main() 的阻擋判斷，exit code 全由
    ticket ID 命中軌決定）——即使 marker 格式錯誤，路徑類命中規模過大
    （見模組 docstring「專案檔案路徑偵測」段），此層級整體維持僅提示、
    不阻擋，格式錯誤同樣併入提示訊息而非升級為阻擋。命中清單供 main()
    寫入日誌：路徑軌升級判準以新增命中的誤報比例計算，日誌須含命中值。
    """
    new_paths = diff_new_hits(pre_text, post_text, finder=find_project_path_hits)
    if not new_paths:
        return None, []

    blocked_paths, format_error_messages = filter_marker_exempt(
        file_path,
        post_text,
        new_paths,
        hits_with_lines_finder=find_project_path_hits_with_lines,
    )
    if not blocked_paths and not format_error_messages:
        return None, []

    messages = []
    if blocked_paths:
        messages.append(build_path_warning_message(file_path, blocked_paths))
    messages.extend(format_error_messages)
    return "\n\n".join(messages), list(blocked_paths)


def main() -> int:
    """主入口：讀取 stdin → 篩選掃描範圍與豁免 → 重建編輯前後內容 → 淨增量比對 → marker 篩選 → 阻擋。

    路徑類命中（build_path_warning_output）與 ticket ID 命中為並列的兩條
    獨立軌，前者無論後者是否阻擋皆會計算並輸出 WARNING（exit code 不受
    影響，全由 ticket ID 軌決定）——見模組 docstring「專案檔案路徑偵測」段。
    """
    logger = setup_hook_logging("reference-stability-rule8-guard")

    input_data = read_json_from_stdin(logger)
    if not input_data:
        logger.debug("輸入為空或解析失敗，預設允許")
        return EXIT_ALLOW

    tool_name = input_data.get("tool_name", "")
    if tool_name not in ("Edit", "Write", "MultiEdit"):
        logger.debug(f"工具 {tool_name} 不在本 hook 檢查範圍，跳過")
        return EXIT_ALLOW

    tool_input = input_data.get("tool_input") or {}
    file_path = tool_input.get("file_path", "")

    if not is_scanned_path(file_path):
        logger.debug(f"路徑 {file_path} 不在規則 8 掃描範圍，跳過")
        return EXIT_ALLOW

    if is_gitignored_local_file(file_path):
        logger.info(f"路徑 {file_path} 為 gitignore 命中且未受版控的本機檔，不隨 sync 擴散，跳過")
        return EXIT_ALLOW

    if is_per_project_path(file_path):
        logger.info(f"路徑 {file_path} 屬 sync 排除的 per-project 區段，不隨 sync 擴散，跳過")
        return EXIT_ALLOW

    if is_class4_whitelisted(file_path):
        logger.debug(f"路徑 {file_path} 屬第 4 類白名單（被說明對象型），豁免")
        return EXIT_ALLOW

    if is_class5_test_path(file_path):
        logger.debug(f"路徑 {file_path} 屬第 5 類測試路徑（測試資料型），豁免")
        return EXIT_ALLOW

    pre_text, post_text = reconstruct_pre_post_text(tool_name, tool_input, file_path)

    path_warning, path_hits = compute_path_warning(file_path, pre_text, post_text)
    if path_warning:
        sys.stderr.write(path_warning + "\n")
        logger.info(
            f"專案路徑類新增命中（WARNING，不阻擋）：file={file_path} tool={tool_name} "
            f"hits={sorted(set(path_hits))}"
        )

    result = _ticket_id_track(file_path, tool_name, pre_text, post_text, logger)
    if path_warning and result == EXIT_ALLOW:
        # 受眾含模型：exit 0 加 stderr 對模型不可見，改經 additionalContext 送達
        # （quality-baseline 規則 4）。阻擋時 stdout 會被 runtime 丟棄，不輸出。
        emit_hook_output("PreToolUse", additional_context=path_warning)
    return result


def _ticket_id_track(
    file_path: str, tool_name: str, pre_text: str, post_text: str, logger
) -> int:
    """ticket ID 命中軌：淨增量比對 → marker 篩選 → 阻擋（exit 2）或放行。"""
    new_hits = diff_new_hits(pre_text, post_text)

    if not new_hits:
        existing_hits = find_ticket_id_hits(post_text)
        if existing_hits:
            logger.debug(
                f"僅命中既有（凍結）ticket ID，不觸發阻擋："
                f"file={file_path} tool={tool_name} hits={sorted(set(existing_hits))}"
            )
        else:
            logger.debug(f"未偵測到 ticket ID 命中：{file_path}")
        return EXIT_ALLOW

    blocked_hits, format_error_messages = filter_marker_exempt(
        file_path, post_text, new_hits
    )

    if not blocked_hits and not format_error_messages:
        logger.debug(
            f"新增命中全數被有效 marker 豁免：file={file_path} hits={new_hits}"
        )
        return EXIT_ALLOW

    messages = []
    if blocked_hits:
        messages.append(build_block_message(file_path, blocked_hits))
    messages.extend(format_error_messages)
    sys.stderr.write("\n\n".join(messages) + "\n")
    logger.warning(
        f"阻擋新增專案 ticket ID 引用：file={file_path} tool={tool_name} "
        f"blocked={blocked_hits} format_error_lines={len(format_error_messages)}"
    )
    return EXIT_BLOCK


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-test":
        import tempfile

        failures: List[str] = []

        # 正例：應偵測到 ticket ID 候選（find_ticket_id_hits 為全量偵測，
        # 不再區分依賴型 / 歷史錨點型）
        positive_cases = [
            "版本化格式：本 hook 修復 9.9.9-W9-999 遺漏的問題。",  # rule8-exempt: testdata:self-test 正例測資
            "裸格式：詳見 W9-999 的分析結論。",  # rule8-exempt: testdata:self-test 正例測資
            # rule8-exempt: testdata:self-test 正例測資需真實 ID 形態
            "無跳轉詞裸引用（0.2.1-W3-308 形態）：  # from 0.2.1-W3-308",
        ]
        negative_cases = [
            "已知案例：PC-050、IMP-003、ARCH-002。",
            "此變更於 2026-07-08 完成。",
            "CC 2.1.97 新增 /agents 分頁能力。",
        ]

        for case in positive_cases:
            hits = find_ticket_id_hits(case)
            if not hits:
                failures.append(f"[FAIL] 正例未偵測到命中: {case!r}")
            else:
                print(f"[PASS] 正例偵測到 {hits}: {case!r}")

        for case in negative_cases:
            hits = find_ticket_id_hits(case)
            if hits:
                failures.append(f"[FAIL] 反例誤判命中 {hits}: {case!r}")
            else:
                print(f"[PASS] 反例未誤判: {case!r}")

        # 路徑範圍測試
        if not is_scanned_path(".claude/rules/core/quality-baseline.md"):
            failures.append("[FAIL] .claude/rules/ 應在掃描範圍")
        else:
            print("[PASS] .claude/rules/ 在掃描範圍")

        if is_scanned_path(".claude/handoff/archive/2026-01-01.md"):
            failures.append("[FAIL] .claude/handoff/archive/ 應豁免")
        else:
            print("[PASS] .claude/handoff/archive/ 已豁免")

        if is_scanned_path("docs/work-logs/v0.38/foo.md"):
            failures.append("[FAIL] docs/ 不應在掃描範圍")
        else:
            print("[PASS] docs/ 不在掃描範圍")

        # 第 4 / 5 類機械可判定豁免測試
        if not is_class4_whitelisted(".claude/references/ticket-id-conventions.md"):
            failures.append("[FAIL] ticket-id-conventions.md 應屬第 4 類白名單")
        else:
            print("[PASS] 第 4 類白名單判定正確")

        if not is_class5_test_path(".claude/hooks/tests/test_foo_hook.py"):
            failures.append("[FAIL] .claude/hooks/tests/ 應屬第 5 類測試路徑")
        else:
            print("[PASS] 第 5 類測試路徑判定正確（/tests/ 目錄）")

        if not is_class5_test_path(".claude/scripts/foo_test.py"):
            failures.append("[FAIL] *_test.py 檔名應屬第 5 類測試路徑")
        else:
            print("[PASS] 第 5 類測試路徑判定正確（*_test.py 檔名）")

        if is_exempt_path(".claude/rules/core/quality-baseline.md"):
            failures.append("[FAIL] 一般規則檔不應被誤判為豁免")
        else:
            print("[PASS] 一般規則檔未被誤判為豁免")

        # code fence 內容不應被視為實際引用
        fence_case = "說明如下：\n```\n詳見 W9-999 的分析結論\n```\n本行本身無引用。"  # rule8-exempt: testdata:self-test fence 案例
        fence_hits = find_ticket_id_hits(fence_case)
        if fence_hits:
            failures.append(f"[FAIL] code fence 內容誤判為引用 {fence_hits}: {fence_case!r}")
        else:
            print("[PASS] code fence 內容已正確排除")

        # 存量凍結機制：編輯前後淨增量比對
        with tempfile.TemporaryDirectory() as tmpdir:
            existing_file = Path(tmpdir) / "existing.md"
            existing_file.write_text(
                # rule8-exempt: testdata:self-test 存量凍結案例需真實 ID 形態
                "既有內容第一行\n舊引用（0.2.1-W3-100 教訓）\n既有內容第三行\n",
                encoding="utf-8",
            )

            # 案例 A：Edit 僅重排既有內容，未新增任何 ticket ID → 不應告警
            pre_a, post_a = reconstruct_pre_post_text(
                "Edit",
                {
                    "file_path": str(existing_file),
                    "old_string": "既有內容第三行",
                    # rule8-exempt: testdata:self-test 存量凍結案例需真實 ID 形態
                    "new_string": "既有內容第三行（微調文字，仍含 0.2.1-W3-100）",
                },
                str(existing_file),
            )
            new_hits_a = diff_new_hits(pre_a, post_a)
            if new_hits_a:
                failures.append(f"[FAIL] 純重排既有 ticket ID 不應觸發新增命中: {new_hits_a}")
            else:
                print("[PASS] 存量凍結：重排既有 ticket ID 不觸發新增命中")

            # 案例 B：Edit 在已有存量違規的檔案中新增一個「不同」的 ticket ID
            # → 凍結範圍內新增命中仍應告警（acceptance 3 的關鍵情境）
            pre_b, post_b = reconstruct_pre_post_text(
                "Edit",
                {
                    "file_path": str(existing_file),
                    "old_string": "既有內容第一行",
                    "new_string": "既有內容第一行\n新增引用（0.2.1-W3-999 教訓）",  # rule8-exempt: testdata:self-test 存量凍結案例
                },
                str(existing_file),
            )
            new_hits_b = diff_new_hits(pre_b, post_b)
            # 版本化與裸格式樣式各自獨立匹配（沿用既有 find_ticket_id_hits 行為，
            # 同一 ticket ID 會同時產生版本化與裸格式兩筆命中），故預期兩筆。
            # rule8-exempt: testdata:self-test 存量凍結案例需真實 ID 形態
            if set(new_hits_b) != {"0.2.1-W3-999", "W3-999"} or "0.2.1-W3-100" in new_hits_b:
                failures.append(
                    "[FAIL] 凍結範圍內新增命中應被偵測且不含既有 0.2.1-W3-100，"  # rule8-exempt: testdata:self-test 訊息文字
                    f"預期 {{'0.2.1-W3-999', 'W3-999'}}，實際 {new_hits_b}"  # rule8-exempt: testdata:self-test 訊息文字
                )
            else:
                print("[PASS] 凍結範圍內新增命中仍正確告警（不含既有 0.2.1-W3-100）")  # rule8-exempt: testdata:self-test 訊息文字

            # 案例 C：Write 建立全新檔案含 ticket ID（無存量基準，pre_text 為空）
            new_file = Path(tmpdir) / "brand_new.md"
            pre_c, post_c = reconstruct_pre_post_text(
                "Write",
                {
                    "file_path": str(new_file),
                    # rule8-exempt: testdata:self-test 新檔案案例需真實 ID 形態
                    "content": "全新檔案，直接 # from 0.2.1-W3-308 無跳轉詞",
                },
                str(new_file),
            )
            new_hits_c = diff_new_hits(pre_c, post_c)
            # rule8-exempt: testdata:self-test 新檔案案例需真實 ID 形態
            if "0.2.1-W3-308" not in new_hits_c:
                failures.append(f"[FAIL] 新檔案含 ticket ID 應被偵測，實際 {new_hits_c}")
            else:
                print("[PASS] 新檔案（無存量基準）正確偵測新增 ticket ID")

        # marker 逃生閥：同行生效
        marker_same_line_text = (
            "既有內容\n"
            "新增引用 0.2.1-W3-777 rule8-exempt: testdata:self-test 同行案例\n"
        )
        blocked_same, errors_same = filter_marker_exempt(
            "dummy.md", marker_same_line_text, ["0.2.1-W3-777", "W3-777"]  # rule8-exempt: testdata:self-test 引數列表
        )
        if blocked_same or errors_same:
            failures.append(
                f"[FAIL] marker 同行應豁免，實際 blocked={blocked_same} "
                f"errors={len(errors_same)}"
            )
        else:
            print("[PASS] marker 逃生閥同行生效")

        # marker 逃生閥：marker 在命中行的上一行生效
        marker_next_line_text = (
            "rule8-exempt: illustration:self-test 下一行案例\n"
            "新增引用 0.2.1-W3-778\n"
        )
        blocked_next, errors_next = filter_marker_exempt(
            "dummy.md", marker_next_line_text, ["0.2.1-W3-778", "W3-778"]  # rule8-exempt: testdata:self-test 引數列表
        )
        if blocked_next or errors_next:
            failures.append(
                f"[FAIL] marker 在命中行上一行應豁免，實際 blocked={blocked_next} "
                f"errors={len(errors_next)}"
            )
        else:
            print("[PASS] marker 逃生閥在命中行上一行生效")

        # marker 格式錯誤：未知 category 仍阻擋
        # rule8-exempt: testdata:self-test 未知 category 案例需真實 ID 形態
        marker_bad_category_text = "新增引用 0.2.1-W3-779 rule8-exempt: unknown:理由存在\n"
        blocked_bad_cat, errors_bad_cat = filter_marker_exempt(
            "dummy.md", marker_bad_category_text, ["0.2.1-W3-779", "W3-779"]  # rule8-exempt: testdata:self-test 引數列表
        )
        if not errors_bad_cat:
            failures.append("[FAIL] 未知 category 應產生格式錯誤並阻擋")
        else:
            print("[PASS] marker 未知 category 格式錯誤仍阻擋")

        # marker 格式錯誤：理由為空仍阻擋
        # rule8-exempt: testdata:self-test 空理由案例需真實 ID 形態
        marker_empty_reason_text = "新增引用 0.2.1-W3-780 rule8-exempt: testdata:\n"
        blocked_empty, errors_empty = filter_marker_exempt(
            "dummy.md", marker_empty_reason_text, ["0.2.1-W3-780", "W3-780"]  # rule8-exempt: testdata:self-test 引數列表
        )
        if not errors_empty:
            failures.append("[FAIL] 空理由應產生格式錯誤並阻擋")
        else:
            print("[PASS] marker 空理由格式錯誤仍阻擋")

        # marker 逃生閥：relocation 類別含來源檔路徑生效（同行 ID + marker）
        marker_relocation_ok_text = (
            "搬移段落引用（0.2.1-W3-781） rule8-exempt: relocation:自 .claude/pm-rules/parallel-dispatch.md 逐字搬移\n"
        )
        blocked_reloc_ok, errors_reloc_ok = filter_marker_exempt(
            # rule8-exempt: testdata:self-test relocation 案例引數列表重複出現需真實 ID 形態
            "dummy.md", marker_relocation_ok_text, ["0.2.1-W3-781", "W3-781"]
        )
        if blocked_reloc_ok or errors_reloc_ok:
            failures.append(
                f"[FAIL] relocation marker 含來源檔路徑應豁免，實際 "
                f"blocked={blocked_reloc_ok} errors={len(errors_reloc_ok)}"
            )
        else:
            print("[PASS] marker 逃生閥 relocation 類別含來源檔路徑生效")

        # marker 格式錯誤：relocation 類別缺來源檔路徑仍阻擋
        marker_relocation_missing_path_text = (
            # rule8-exempt: testdata:self-test relocation 缺路徑案例需真實 ID 形態
            "新增引用 0.2.1-W3-782 rule8-exempt: relocation:逐字搬移過來的\n"
        )
        blocked_reloc_missing, errors_reloc_missing = filter_marker_exempt(
            # rule8-exempt: testdata:self-test relocation 缺路徑案例引數列表重複出現需真實 ID 形態
            "dummy.md", marker_relocation_missing_path_text, ["0.2.1-W3-782", "W3-782"]
        )
        if not errors_reloc_missing:
            failures.append("[FAIL] relocation 缺來源檔路徑應產生格式錯誤並阻擋")
        else:
            print("[PASS] marker relocation 缺來源檔路徑格式錯誤仍阻擋")

        if failures:
            print("\n".join(failures))
            sys.exit(1)
        print("[self-test] 全部通過")
        sys.exit(0)

    sys.exit(run_hook_safely(main, "reference-stability-rule8-guard"))
