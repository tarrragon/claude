"""ticket track dispatch-readiness 命令。

派發前認知負擔閾值與綜合就緒度檢查。讀取 ticket frontmatter `where.files`
與 Context Bundle section 自動計算三項核心指標，輸出 pass/warn/fail 與
建議，取代 PM 手動對照 `.claude/rules/core/cognitive-load.md` 的閾值。

三項核心閾值（源自 `.claude/references/cognitive-load-execution-details.md`
「3b 派發前閾值」）：

1. 功能職責數 > 4 → 軟警告（CLI 無法精確自動推導，沿用 acceptance 條目
   數為近似訊號，最終由 PM 判定；不產生 fail）
2. 修改檔案數（寫入集，`::read` 不計）> 5 → 軟警告（不產生 fail）
3. Context Bundle tokens > 3000 或 > 5000 → 軟警告（以 wc -c 近似估算，
   4 chars ≈ 1 token；不產生 fail）

所有 acceptance 比對前先經 `_strip_placeholder` 去掉 `<待填` 之後的 hook
驗收模板佔位文字（模板內的參考文件路徑與 Test Results 字樣不是本票的
產出需求）。

第四項一致性檢查：acceptance 產出需求與寫入集矛盾偵測。輸入為寫入集
（`write_files`，`::read` 條目不計），涵蓋兩種訊號來源：

1. 寫入集結構：寫入集沒有任何測試型態路徑，且寫入集含程式檔（副檔名在
   `_CODE_EXTENSIONS` 內），或去佔位後的 acceptance 含測試類關鍵詞（測試/
   test/覆蓋/回歸/regression/涵蓋），即列出矛盾。動機：PM 撰寫並行寫入集
   時只考慮哪些檔案會被改動，未回頭核對 acceptance 要求的產出需要動哪些
   檔案，使執行者陷入「守寫入集則 acceptance 落空、滿足 acceptance 則違反
   約束」的兩難。
2. glob 形式路徑提及：acceptance 提及含萬用字元 `*` 的路徑樣式（如
   `app_localizations*.dart`），但 `where.files` 內無檔案可被該樣式
   fnmatch 涵蓋。動機同上，差別在產出以萬用字元描述一組檔案而非單一具名
   檔案，第六項檢查的字面路徑抽取無法涵蓋此形態（萬用字元不落在已知
   副檔名片段的字元類內）。

**與第六項檢查的分工（避免同一 acceptance 條目被兩項檢查以不同 severity
判定）**：字面（不含 `*`）路徑提及一律歸第六項檢查（warn，啟發式，僅比對
已知副檔名的字面路徑）；本檢查刻意只處理含 `*` 的 token，兩者依「是否含
萬用字元」互斥切分，不重疊。以文件 ID 指稱產物（如 SPEC-002 / PROP-003）
不在本檢查與第六項檢查的範圍內——整條驗收無任何路徑樣態，純文字抽取零
鑑別力，需要獨立的文件 ID 到路徑註冊表，屬不同性質的工程，另案評估。

**語意判定有邊界**：本檢查只輸出警告（`warn`），不產生 `fail`，不影響
exit code 語意（PM 保留覆核空間，未命中不代表無矛盾，關鍵詞比對亦可能
對非測試語境產生 false positive）。

第五項檢查（where.files 路徑存在性）：不存在的路徑依 `git log` 分級：
曾受版控而現已不在為 warn（可能路徑寫錯或被搬移），從未存在為 info
（視為新建，不影響結束碼）。

第六項檢查：acceptance 文字提及的檔名，若能解析到 `git ls-files` 內的
既有檔且該檔未列入 `where.files`，列為 warn（啟發式）。動機：acceptance
若明文點名某既有檔案（如「核對 SKILL.md 並直接修文件」）但 `where.files`
未列該檔案，代理人依 acceptance 動了該檔後，commit 時寫入集與宣告範圍
不一致會被 bare-commit-guard 攔下。解析不到既有檔的字樣不列，避免把
敘述性檔名誤報成宣告缺漏。

Exit code 語意（與 dispatch-check / dispatch-validate 不共享）：

- 0 = 全通過
- 1 = 軟性警告（任一項閾值超限，或檢查 4、5、6 命中；info 不影響）
- 2 = 確定性失敗，只在三種輸入出現：IMP 票沒有寫入宣告（檢查 7）、寫入集含
  目錄級宣告（檢查 8，dispatch 對同一輸入硬擋）、票不存在或無法解析

**Exit code 與 dispatch-check / dispatch-validate 語意不共享**：呼叫端
必須以命令名稱判別語意，禁止以 exit code 跨命令解讀。

邊界：本 CLI **不** 修改 ticket、**不** 取代 hook / scheduler；僅輸出
結構化診斷供 PM / agent 派發前自檢使用。
不觸碰既有 `dispatch-check`與 `dispatch-validate`。
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
from typing import Callable, List, Optional, Tuple

from ticket_system.lib.dispatch_common import PrecheckItem, exit_code_for, load_and_unpack
from ticket_system.lib.field_validators import missing_where_paths
from ticket_system.lib.file_conflict import (
    is_directory_declaration,
    where_files as _where_files,
    write_files,
)
from ticket_system.lib.paths import get_project_root
from ticket_system.lib.section_locator import find_section


_CONTEXT_BUNDLE_SECTION = "Context Bundle"

# 三項核心閾值（與 cognitive-load-execution-details.md 對齊）
# 原 _RESPONSIBILITY_SOFT_MAX 重命名為 _RESPONSIBILITY_PASS_MAX
# 「PASS」更貼合 > N 即離開 pass 區的閘門語意（rules/cognitive-load.md 3b 派發前閾值）
_RESPONSIBILITY_PASS_MAX = 4  # > 4 軟警告（不產生 fail）
_FILES_SOFT_MAX = 5  # > 5 軟警告（不產生 fail）
_CB_TOKENS_SOFT_MAX = 3000  # > 3000 軟警告
_CB_TOKENS_HARD_MAX = 5000  # > 5000 軟警告（訊息分級，不產生 fail）
_CHARS_PER_TOKEN = 4  # 粗估換算（OpenAI cl100k 平均）

# 第四項一致性檢查：acceptance 測試類關鍵詞 + 測試路徑判定
# 啟發式限制：關鍵詞比對無法涵蓋所有表述方式，未命中不代表無矛盾；「回歸」等
# 泛用詞亦可能在非測試語境誤判（如「回歸原設計」）——故本檢查上限為 warn。
_TEST_KEYWORDS = ("測試", "test", "覆蓋", "回歸", "regression", "涵蓋")
_TEST_PATH_PATTERN = re.compile(r"(^|[/\\])tests?([/\\]|_|$)|_test\.", re.IGNORECASE)

# 第四項檢查：寫入集中視為「程式檔」的副檔名（文件、設定檔不在內）。
_CODE_EXTENSIONS = (".py", ".dart", ".sh", ".js", ".ts", ".go")
_CODE_FILES_DETAIL_MAX = 3  # details 最多列出的程式檔數
_PLACEHOLDER_MARKER = "<待填"  # hook 驗收模板佔位起點

# 第六項檢查（acceptance 提及路徑須落在 where.files 內）：僅比對具備已知
# 副檔名的片段，避免「3a/3b」等 Phase 標號或版本號/ticket ID 誤判為路徑。
# lookbehind/lookahead 限定 ASCII 字元（非 Unicode \w），使中英夾雜文字中
# 緊貼中文字元（無空格分隔）的檔名仍可正確匹配邊界。
_MENTIONED_PATH_EXTENSIONS = (
    "py",
    "md",
    "yaml",
    "yml",
    "json",
    "dart",
    "txt",
    "sh",
    "toml",
)
_MENTIONED_PATH_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.])([A-Za-z0-9_\-./]+\.(?:"
    + "|".join(_MENTIONED_PATH_EXTENSIONS)
    + r"))(?![A-Za-z0-9_])"
)

# 第四項一致性檢查的 glob 子路徑：字元類額外納入 `*`，讓
# `app_localizations*.dart` 這類萬用字元寫法可被抽取（`_MENTIONED_PATH_PATTERN`
# 的字元類不含 `*`，遇萬用字元會斷開匹配，抽不出完整 token）。抽取後仍須
# 以 `"*" in token` 篩選，只保留真正含萬用字元的 token——不含 `*` 的字面
# token 一律歸第六項檢查，兩者依此互斥切分（見模組 docstring「與第六項
# 檢查的分工」）。
_GLOB_MENTIONED_PATH_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_.])([A-Za-z0-9_\-./*]+\.(?:"
    + "|".join(_MENTIONED_PATH_EXTENSIONS)
    + r"))(?![A-Za-z0-9_])"
)


# ---------------------------------------------------------------------------
# 純函式：閾值檢查（便於單元測試）
# ---------------------------------------------------------------------------


def check_responsibility_count(
    acceptance: List,
    *,
    soft_max: int = _RESPONSIBILITY_PASS_MAX,
) -> Tuple[str, int, str]:
    """閾值 1：功能職責數估算。

    CLI 無法精確推導職責數，沿用 acceptance 條目數作為近似訊號（每條
    acceptance 對應一個可驗證目標，間接反映職責複雜度）。

    Returns:
        (status, count, msg) — status ∈ {"pass", "warn"}
    """
    items = list(acceptance or [])
    n_excluded = _count_hook_template_items(items)
    n = len(items) - n_excluded
    note = f"（已排除 hook 證據模板 {n_excluded} 項）" if n_excluded else ""
    if n > soft_max:
        return "warn", n, f"acceptance 條目 {n} > {soft_max}（軟警告；建議拆分為多個 ticket）{note}"
    return "pass", n, f"acceptance 條目 {n} ≤ {soft_max}{note}"


def _load_hook_template_prefixes() -> Tuple[List[str], Callable[[str], str]]:
    """取 create 的 hook 驗收模板前綴（去框、<待填> 之前）與同一去框函式。

    模板與條目共用同一個 _strip_checkbox，去框語意不會分歧。
    """
    from ticket_system.commands.create import (
        _HOOK_ACCEPTANCE_TEMPLATES,
        _strip_checkbox,
    )

    prefixes = [
        _strip_checkbox(template.split("<待填")[0])
        for _label, template in _HOOK_ACCEPTANCE_TEMPLATES
    ]
    return prefixes, _strip_checkbox


def _count_hook_template_items(items: List) -> int:
    """計算 acceptance 中屬 hook 證據模板的條目數；載入失敗退回 0（全數計入）。"""
    try:
        raw_prefixes, strip = _load_hook_template_prefixes()
        prefixes = [p for p in raw_prefixes if p]
        return sum(
            1
            for item in items
            if any(strip(str(item)).startswith(p) for p in prefixes)
        )
    except Exception as exc:  # 保守一側：比對失敗時全數計入，不放寬閾值
        print(
            f"[WARNING] hook 模板清單載入或比對失敗，閾值 1 全數計入：{exc}",
            file=sys.stderr,
        )
        return 0


def check_file_count(
    where_files: List[str],
    *,
    soft_max: int = _FILES_SOFT_MAX,
) -> Tuple[str, int, str]:
    """閾值 2：修改檔案數（呼叫端傳寫入集）。

    Returns:
        (status, count, msg)
    """
    n = len([f for f in (where_files or []) if f])
    if n > soft_max:
        return "warn", n, f"寫入集 {n} > {soft_max}（軟警告；建議依 domain 邊界拆分）"
    return "pass", n, f"寫入集 {n} ≤ {soft_max}"


def check_context_bundle_tokens(
    body: str,
    *,
    soft_max: int = _CB_TOKENS_SOFT_MAX,
    hard_max: int = _CB_TOKENS_HARD_MAX,
    chars_per_token: int = _CHARS_PER_TOKEN,
) -> Tuple[str, int, str]:
    """閾值 3：Context Bundle token 數（以字元數 / 4 近似）。

    Returns:
        (status, est_tokens, msg)
    """
    match = find_section(body or "", _CONTEXT_BUNDLE_SECTION)
    if not match.found:
        return "pass", 0, "Context Bundle section 不存在（視為 0 tokens）"
    chars = len(match.content.strip())
    est_tokens = chars // chars_per_token
    if est_tokens > hard_max:
        return (
            "warn",
            est_tokens,
            f"Context Bundle ~{est_tokens} tokens > {hard_max}（建議拆分；限定 2-3 個 source ticket）",
        )
    if est_tokens > soft_max:
        return (
            "warn",
            est_tokens,
            f"Context Bundle ~{est_tokens} tokens > {soft_max}（軟上限；審視 PCB 是否含無關歷史段落）",
        )
    return "pass", est_tokens, f"Context Bundle ~{est_tokens} tokens ≤ {soft_max}"


def _strip_placeholder(item) -> str:
    """回傳條目中 `<待填` 之前的文字（hook 驗收模板的佔位內容不參與比對）。"""
    return str(item or "").split(_PLACEHOLDER_MARKER, 1)[0]


def _acceptance_mentions_test(item: str) -> bool:
    """判定單條 acceptance 文字（去佔位後）是否含測試類關鍵詞（大小寫不敏感）。"""
    lowered = _strip_placeholder(item).lower()
    return any(kw.lower() in lowered for kw in _TEST_KEYWORDS)


def _is_test_path(path: str) -> bool:
    """判定路徑是否為測試型態路徑（含 tests?/ 目錄段或 test_ / _test. 檔名慣例）。"""
    return bool(_TEST_PATH_PATTERN.search(path or ""))


def _is_code_file(path: str) -> bool:
    """判定路徑是否為程式檔（副檔名在 `_CODE_EXTENSIONS` 內且非測試型態路徑）。"""
    return path.endswith(_CODE_EXTENSIONS) and not _is_test_path(path)


def _extract_glob_mentions(item: str) -> List[str]:
    """從單條 acceptance 文字抽取含萬用字元 `*` 的路徑樣式 token。

    不含 `*` 的字面 token 一律過濾掉（歸第六項檢查專屬範圍），見模組
    `_GLOB_MENTIONED_PATH_PATTERN` 註解。
    """
    return [
        m.group(1)
        for m in _GLOB_MENTIONED_PATH_PATTERN.finditer(_strip_placeholder(item))
        if "*" in m.group(1)
    ]


def _glob_mention_covered(token: str, where_files: List[str]) -> bool:
    """判定含萬用字元的路徑 token 是否被 where.files 涵蓋（fnmatch）。

    比對兩種粒度：完整 token 對完整路徑（token 含目錄結構時），與
    basename 對 basename（token 或 where.files 任一側只寫裸檔名時）——
    兩側正規化至同一粒度才不會把「acceptance 寫裸檔名、where.files 寫
    完整路徑」誤判為未涵蓋。比對前剝除 `::read` / `::write` 逐檔意圖標記，
    與檢查 6 的 `_path_covered_by_where_files` 一致。
    """
    token_basename = token.rsplit("/", 1)[-1]
    for raw in where_files or []:
        path = str(raw or "").split("::", 1)[0]
        if not path:
            continue
        if fnmatch.fnmatch(path, token):
            return True
        if fnmatch.fnmatch(path.rsplit("/", 1)[-1], token_basename):
            return True
    return False


def check_acceptance_writeset_consistency(
    acceptance: List,
    where_files: List[str],
) -> Tuple[str, List[str], str]:
    """檢查 4：acceptance 產出需求與寫入集（where.files）矛盾偵測。

    涵蓋兩種訊號來源，見模組 docstring「第四項一致性檢查」：測試類關鍵詞
    （原始邏輯）與 glob 形式路徑提及（擴充邏輯，與第六項檢查依「是否含
    萬用字元」互斥切分）。不產生 fail——語意判定有邊界，PM 保留覆核空間
    （未命中不代表無矛盾，亦可能對非測試語境的關鍵詞產生 false positive；
    以文件 ID 指稱產物不在本檢查範圍）。

    Args:
        acceptance: ticket acceptance 條目
        where_files: 寫入集（呼叫端傳 `write_files(ticket)`，`::read` 條目不計）

    Returns:
        (status, details, msg) — status ∈ {"pass", "warn"}（不含 fail）；
        details 先列命中的程式檔（最多 3 個），再列命中的 acceptance 條目
    """
    paths = [f for f in (where_files or []) if f]
    has_test_path = any(_is_test_path(f) for f in paths)
    code_files = [f for f in paths if _is_code_file(f)]
    keyword_hits = [
        item for item in (acceptance or []) if _acceptance_mentions_test(item)
    ]
    no_test_path = not has_test_path and bool(code_files or keyword_hits)

    glob_matched = [
        item
        for item in (acceptance or [])
        if any(
            not _glob_mention_covered(token, paths)
            for token in _extract_glob_mentions(item)
        )
    ]

    details: List[str] = list(code_files[:_CODE_FILES_DETAIL_MAX]) if no_test_path else []
    for item in (keyword_hits if no_test_path else []) + glob_matched:
        if item not in details:
            details.append(item)

    if not no_test_path and not glob_matched:
        return "pass", [], "寫入集有測試路徑或無程式檔，acceptance 無未涵蓋的測試類關鍵詞或 glob 路徑提及"

    detail_parts = []
    if no_test_path:
        detail_parts.append(
            f"寫入集含 {len(code_files)} 個程式檔、{len(keyword_hits)} 項測試類關鍵詞"
            "但 where.files 無測試路徑"
        )
    if glob_matched:
        detail_parts.append(f"{len(glob_matched)} 項 glob 路徑提及未被 where.files 涵蓋")

    msg = (
        "acceptance 與寫入集不一致："
        + "、".join(detail_parts)
        + "，可能使執行者陷入寫入集與 acceptance 矛盾。修法：把本票要新增或修改的"
        "測試檔列入 where.files（啟發式限制：未命中不代表無矛盾，"
        "亦可能對非測試語境的關鍵詞產生 false positive；以文件 ID 指稱產物（如 SPEC-002 "
        "/ PROP-003）不在本檢查範圍，需 PM 覆核）"
    )
    return "warn", details, msg


def _run_git(project_root, *args: str) -> Optional[str]:
    """在 project_root 執行 git，成功回 stdout，失敗（含 git 不可用）回 None。"""
    try:
        proc = subprocess.run(
            ["git", "-C", str(project_root), *args],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        # git 不可用：回 None 由呼叫端降級，並在檢查訊息註明（非靜默）
        return None
    return proc.stdout if proc.returncode == 0 else None


def _last_change_hash(project_root, path: str) -> Optional[str]:
    """回傳路徑在版控歷史最後一次變更的短雜湊；從未存在回空字串；git 失敗回 None。"""
    out = _run_git(project_root, "log", "-1", "--format=%h", "--", path)
    return None if out is None else out.strip()


def check_where_paths_existence(
    where_files: List[str],
    acceptance: List,
    project_root,
) -> Tuple[str, List[str], str]:
    """檢查 5：where.files 路徑存在性，依版控歷史分級。

    不存在的路徑以 `git log -1 -- <路徑>` 判定：有紀錄（曾受版控而現已不在，
    可能路徑寫錯或被搬移）為 warn；無紀錄（從未存在）視為新建，為 info。
    兩類並存取 warn。git 執行失敗時全部當成從未存在並於訊息註明。
    `acceptance` 參數保留以維持呼叫簽章，不再參與判定。

    Returns:
        (status, details, msg) — status ∈ {"pass", "info", "warn"}
    """
    missing = missing_where_paths(project_root, where_files or [])
    if not missing:
        return "pass", [], "where.files 路徑全數存在"

    tracked: List[str] = []
    never: List[str] = []
    git_failed = False
    for token in missing:
        path = token.split("::", 1)[0]
        last = _last_change_hash(project_root, path)
        if last is None:
            git_failed = True
        if last:
            tracked.append(f"{path}（最後變更 {last}）")
        else:
            never.append(path)

    note = "（無法查版控歷史，全部視為從未存在）" if git_failed else ""
    if not tracked:
        return (
            "info",
            never,
            f"where.files 含 {len(never)} 項從未存在的路徑，視為新建{note}",
        )

    details = [f"曾受版控：{d}" for d in tracked] + [f"從未存在：{p}" for p in never]
    msg = (
        f"where.files 含 {len(tracked)} 項曾受版控而現已不在的路徑，"
        "可能路徑寫錯或被搬移，請 PM 覆核（啟發式限制：需對照 git 歷史判斷）"
    )
    if never:
        msg += f"；另有 {len(never)} 項從未存在，視為新建"
    return "warn", details, msg + note


def _extract_mentioned_paths(acceptance: List) -> List[str]:
    """從 acceptance 文字抽取路徑樣式 token（具備已知副檔名的片段）。

    保留出現順序、去重；純數字版本號或 ticket ID 因無已知副檔名不會命中，
    見模組層級 `_MENTIONED_PATH_PATTERN` 註解。
    """
    found: List[str] = []
    for item in acceptance or []:
        for match in _MENTIONED_PATH_PATTERN.finditer(_strip_placeholder(item)):
            token = match.group(1)
            if token not in found:
                found.append(token)
    return found


def _path_covered_by_where_files(token: str, where_files: List[str]) -> bool:
    """判定路徑樣式 token 是否被 where.files 涵蓋（前綴或檔名比對）。

    比對前剝除 `::read` / `::write` 逐檔意圖標記（與 `where.files` 其他
    消費端一致的 `::` 分隔慣例）。
    """
    basename = token.rsplit("/", 1)[-1]
    for raw in where_files or []:
        path = str(raw or "").split("::", 1)[0]
        if not path:
            continue
        if path == token or path.endswith("/" + token) or token.endswith("/" + path):
            return True
        if path.rsplit("/", 1)[-1] == basename:
            return True
    return False


def _resolve_with_dir(token: str, tracked: set) -> Optional[str]:
    """帶目錄的字樣：本身或加 `.claude/` 前綴為受版控檔即命中，否則取結尾相符且唯一者。"""
    for candidate in (token, ".claude/" + token):
        if candidate in tracked:
            return candidate
    suffix_hits = [p for p in tracked if p.endswith("/" + token)]
    return suffix_hits[0] if len(suffix_hits) == 1 else None


def _resolve_bare_name(token: str, where_files: List[str], tracked: set) -> Optional[str]:
    """不帶目錄的檔名：自 where.files 各項的上層目錄逐層往上找同名受版控檔（到 .claude 為止），
    找不到再取 `.claude/` 下同名且恰有一個者。"""
    for raw in where_files or []:
        parts = raw.split("::", 1)[0].split("/")[:-1]
        while True:
            candidate = "/".join(parts + [token])
            if candidate in tracked:
                return candidate
            if not parts or parts[-1] == ".claude":
                break
            parts = parts[:-1]
    claude_hits = [
        p for p in tracked if p.startswith(".claude/") and p.rsplit("/", 1)[-1] == token
    ]
    return claude_hits[0] if len(claude_hits) == 1 else None


def _resolve_mentioned_path(token: str, where_files: List[str], tracked: set) -> Optional[str]:
    """把 acceptance 提及的字樣解析成受版控的完整路徑；解析不到回 None。"""
    if "/" in token:
        return _resolve_with_dir(token, tracked)
    return _resolve_bare_name(token, where_files, tracked)


def check_acceptance_path_coverage(
    acceptance: List,
    where_files: List[str],
    project_root=None,
) -> Tuple[str, List[str], str]:
    """檢查 6：acceptance 提及、可解析為既有受版控檔、卻未列入 where.files 者（啟發式）。

    抽取字樣（去佔位）後，已被 where.files 涵蓋者略過；其餘須解析到
    `git ls-files` 內的既有檔才列出，解析不到的不列。解析到的完整路徑已被
    where.files 涵蓋者亦不列。只產生 warn，不產生 fail。

    Returns:
        (status, details, msg) — status ∈ {"pass", "warn"}；details 為
        `<字樣> -> <完整路徑>`
    """
    mentioned = _extract_mentioned_paths(acceptance)
    if not mentioned:
        return "pass", [], "acceptance 未偵測到路徑樣式 token"

    pending = [t for t in mentioned if not _path_covered_by_where_files(t, where_files)]
    listing = _run_git(project_root or get_project_root(), "ls-files", "-z") if pending else ""
    if listing is None:
        return "pass", [], "無法取得受版控檔清單，未檢查"
    tracked = {p for p in listing.split("\0") if p}
    declared = {str(raw or "").split("::", 1)[0] for raw in where_files or []}

    details: List[str] = []
    for token in pending:
        full = _resolve_mentioned_path(token, where_files, tracked)
        if full and full not in declared:
            details.append(f"{token} -> {full}")

    if not details:
        return (
            "pass",
            [],
            f"acceptance 提及 {len(mentioned)} 項路徑，無可解析且未列入 where.files 的既有檔",
        )

    msg = (
        f"acceptance 提及 {len(details)} 個既有檔未列入 where.files，"
        "請把該路徑加進 where.files 或改寫 acceptance（啟發式限制：字樣解析可能誤判，需 PM 覆核）"
    )
    return "warn", details, msg


_UNDEFINED_WHERE_VALUES = frozenset({"", "待定義"})


def check_where_write_declaration(ticket: dict, ticket_id: str) -> Tuple[str, str]:
    """檢查 7：where.files 寫入宣告須在派發前齊備（強制）。

    收尾的 `ticket track commit` 以 where.files 寫入集為範圍判準；宣告缺漏
    要到代理人做完工作才被拒絕。本檢查把同一判準前移到派發前：
      - ANA：type 預設唯讀，需至少一個 `::write` 標記的路徑
      - IMP：where.files 為空，或全為「待定義」
    其餘 type 不檢查。

    ANA 沒有 `::write` 只提示（info）：ANA 的產出多半只寫票面、不經
    `ticket track commit`，是否會被拒絕取決於是否要提交檔案。

    Returns:
        (status, msg) — status ∈ {"pass", "info", "fail"}
    """
    ticket_type = ticket.get("type")
    if ticket_type == "ANA":
        if write_files(ticket):
            return "pass", "ANA 票已有 ::write 宣告"
        return "info", (
            "ANA 票沒有 ::write 宣告（ANA 預設唯讀）；需要提交檔案時 "
            "ticket track commit 會拒絕（未宣告任何寫入路徑）。修法："
            f"ticket track set-where {ticket_id} --files \"<既有路徑>,<寫入路徑>::write\""
        )
    if ticket_type == "IMP":
        declared = [p for p in write_files(ticket) if p.strip() not in _UNDEFINED_WHERE_VALUES]
        if declared:
            return "pass", f"IMP 票已宣告 {len(declared)} 個寫入路徑"
        return "fail", (
            "IMP 票 where.files 為空或只有「待定義」，ticket track commit 會拒絕提交。"
            f"修法：ticket track set-where {ticket_id} --files \"<路徑1>,<路徑2>\""
        )
    return "pass", f"type {ticket_type or '未設定'} 不檢查寫入宣告"


def check_directory_declaration(ticket: dict, project_root) -> Tuple[str, List[str], str]:
    """檢查 8：寫入集含目錄級宣告（強制）。

    判準與 dispatch 的硬擋同源（`is_directory_declaration` 加 `write_files`；
    `::read` 條目不在寫入集內，自然豁免）。

    Returns:
        (status, details, msg) — status ∈ {"pass", "fail"}；details 為命中路徑
    """
    dir_paths = [
        p for p in write_files(ticket) if is_directory_declaration(p, project_root)
    ]
    if not dir_paths:
        return "pass", [], "寫入集無目錄級宣告"
    return "fail", dir_paths, (
        f"寫入集含 {len(dir_paths)} 個目錄級宣告（結尾 '/' 或既有目錄），"
        "dispatch 會拒絕輸出骨架。改列精確路徑，或加 ::read"
    )


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------


_STATUS_TAG = {"pass": "[PASS]", "info": "[INFO]", "warn": "[WARN]", "fail": "[FAIL]"}


def _format_result(label: str, status: str, msg: str) -> str:
    return f"  {_STATUS_TAG.get(status, '[?]')} {label}: {msg}"


def collect_readiness_items(
    ticket: dict, body: str, project_root, ticket_id: Optional[str] = None
) -> List[PrecheckItem]:
    """彙整 8 項就緒度檢查為結構化清單（純函式：不印出、不改票）。"""
    ticket = ticket or {}
    ticket_id = ticket_id or ticket.get("id")
    where_files = _where_files(ticket)
    acceptance = ticket.get("acceptance") or []

    r1_status, _, r1_msg = check_responsibility_count(acceptance)
    r2_status, _, r2_msg = check_file_count(write_files(ticket))
    r3_status, _, r3_msg = check_context_bundle_tokens(body)
    r4_status, r4_items, r4_msg = check_acceptance_writeset_consistency(
        acceptance, write_files(ticket)
    )
    r5_status, r5_items, r5_msg = check_where_paths_existence(
        where_files or [], acceptance, project_root
    )
    r6_status, r6_items, r6_msg = check_acceptance_path_coverage(
        acceptance, where_files or [], project_root
    )
    r7_status, r7_msg = check_where_write_declaration(ticket, ticket_id)
    r8_status, r8_items, r8_msg = check_directory_declaration(ticket, project_root)
    return [
        PrecheckItem("readiness.acceptance-count", r1_status, "閾值 1 功能職責數（acceptance 近似）", r1_msg, []),
        PrecheckItem("readiness.file-count", r2_status, "閾值 2 修改檔案數（寫入集）", r2_msg, []),
        PrecheckItem("readiness.context-bundle-tokens", r3_status, "閾值 3 Context Bundle tokens", r3_msg, []),
        PrecheckItem("readiness.test-path", r4_status, "檢查 4 acceptance 與寫入集一致性（啟發式）", r4_msg, list(r4_items)),
        PrecheckItem("readiness.where-path-exists", r5_status, "檢查 5 where.files 路徑存在性（啟發式）", r5_msg, list(r5_items)),
        PrecheckItem("readiness.acceptance-path-coverage", r6_status, "檢查 6 acceptance 提及路徑涵蓋性（啟發式）", r6_msg, list(r6_items)),
        PrecheckItem("readiness.write-declaration", r7_status, "檢查 7 where.files 寫入宣告（強制）", r7_msg, []),
        PrecheckItem("readiness.directory-declaration", r8_status, "檢查 8 目錄級寫入宣告（強制）", r8_msg, list(r8_items)),
    ]


def _summary_line(items: List[PrecheckItem]) -> str:
    """總結行由項目清單產生：fail 項優先，其次 warn 項，其餘全數通過。"""
    failed = [i.label for i in items if i.status == "fail"]
    if failed:
        return "[FAIL] 照票執行會被下游拒絕：" + "、".join(failed)
    warned = [i.label for i in items if i.status == "warn"]
    if warned:
        return "[WARN] 軟性警告：" + "、".join(warned)
    return "[PASS] 全數通過（沒有 FAIL 或 WARN 項目）"


def execute_dispatch_readiness(args: argparse.Namespace, version: str) -> int:
    """執行 dispatch-readiness 命令。

    Returns:
        0: 全通過；1: 軟性警告；2: 確定性失敗 / IO 錯誤。
    """
    loaded = load_and_unpack(args, version)
    if loaded.error_exit_code is not None:
        return loaded.error_exit_code
    ticket_id = args.ticket_id
    items = collect_readiness_items(
        loaded.ticket or {}, loaded.body, get_project_root(), ticket_id
    )

    print(f"dispatch-readiness {ticket_id}:")
    for item in items:
        print(_format_result(item.label, item.status, item.message))
        for detail in item.details:
            print(f"      - {detail}")

    print(_summary_line(items))
    return exit_code_for(items)


def register_dispatch_readiness(
    subparsers: argparse._SubParsersAction,
) -> argparse.ArgumentParser:
    """註冊 dispatch-readiness 子命令。"""
    p = subparsers.add_parser(
        "dispatch-readiness",
        help="派發前認知負擔閾值與綜合就緒度檢查（0=pass/1=warn/2=fail）",
    )
    p.add_argument("ticket_id", help="目標 ticket ID")
    p.add_argument("--version", help="版本（可選；預設由 ticket_id 推斷）")
    return p
