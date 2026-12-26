"""
路徑權限檢查模組

提供檔案路徑的允許/禁止模式比對和權限判斷。
從 main-thread-edit-restriction-hook.py 提取。
消除 EXCEPTION 層，改為 ALLOWED 優先檢查，每條路徑只匹配一層。

ALLOWED_PATTERNS 是 .claude/ 子目錄白名單的建立端（source of truth）。
拒絕訊息（hook_messages.GateMessages.EDIT_BLOCKED_CLAUDE_INVALID_PATH）過去硬編碼一份
獨立清單，兩者結構上可各自演進而漂移（tool-output-trust-rules 規則 6：驗證器/訊息清單
與建立端定義衝突時以建立端為準）。改為訊息清單由 get_allowed_claude_subdirectory_lines()
從 ALLOWED_PATTERNS 動態推導，兩者不可能再漂移。
"""

import logging
import os
import posixpath
import re
import tempfile
from collections import namedtuple
from pathlib import Path
from typing import List, Tuple

from lib.checkout_identity import strip_root_prefix
from lib.git_utils import find_target_repo
from lib.hook_messages import GateMessages


# ============================================================================
# 路徑模式定義
# ============================================================================

# _AllowedEntry.dir_label：非 None 時代表這條規則對應一個「.claude/ 子目錄」，
# 會被 get_allowed_claude_subdirectory_lines() 收錄進拒絕訊息的可寫清單；
# None 代表根目錄檔案模式或非 .claude/ 路徑，不屬於「子目錄」語意，訊息不列出。
_AllowedEntry = namedtuple("_AllowedEntry", ["pattern", "dir_label", "description"])

# .claude/ 子目錄的中文說明，僅供拒絕訊息排版用；新增子目錄時只需在下方
# ALLOWED_PATTERN_ENTRIES 補一行，清單與訊息會自動同步，無需手動維護第二份清單。
ALLOWED_PATTERN_ENTRIES: List[_AllowedEntry] = [
    _AllowedEntry(r"^\.claude/[^/]+\.(json|yaml)$", None, None),  # .claude/ 根目錄配置檔
    _AllowedEntry(r"^\.claude/[^/]+\.md$", None, None),  # .claude/ 根目錄 md 檔（README.md, CHANGELOG.md 等）
    _AllowedEntry(r"^\.claude/plans/.*", "plans", "計畫檔案"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/rules/.*", "rules", "規則"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/methodologies/.*", "methodologies", "方法論"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/hooks/.*", "hooks", "Hook 系統"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/skills/.*", "skills", "Skill 工具"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/agents/.*", "agents", "代理人定義"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/references/.*", "references", "參考檔案"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/pm-rules/.*", "pm-rules", "PM 流程規則"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/error-patterns/.*", "error-patterns", "錯誤模式"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/hook-specs/.*", "hook-specs", "Hook 規格"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/scripts/.*", "scripts", "腳本"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/handoff/.*", "handoff", "交接檔案"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/analyses/.*", "analyses", "歷史分析報告歸檔"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/templates/.*", "templates", "通用模板檔案"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/lib/.*", "lib", "Hook 與 Skill 共用模組"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/output-styles/.*", "output-styles", "output-style 設計檔案"),  # i18n-exempt
    # config 目錄含 presence_profiles.py，為 3 個 hook 的 import 目標；
    # 修改該檔後須跑 .claude/hooks/tests/test_presence_detection_hook.py
    _AllowedEntry(r"^\.claude/config/.*", "config", "框架設定資料"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/project-integration/.*", "project-integration", "專案整合紀錄（framework-update-adaptation Step 5）"),  # i18n-exempt
    _AllowedEntry(r"^\.claude/VERSION$", None, None),  # 框架版號檔：roadmap §5 第 3 步由主線程更新
    _AllowedEntry(r"^docs/.*", None, None),
    _AllowedEntry(r"^CLAUDE\.md$", None, None),
    _AllowedEntry(r"^CHANGELOG\.md$", None, None),
    _AllowedEntry(r"^package\.json$", None, None),  # 版本發布 bump
    _AllowedEntry(r"^manifest\.json$", None, None),  # Chrome Extension manifest 版本發布 bump
    _AllowedEntry(r"^\.gitignore$", None, None),  # repo 層級忽略清單
    _AllowedEntry(r"^\.gitattributes$", None, None),  # repo 層級檔案屬性
    _AllowedEntry(r"^\.claude/\.gitattributes$", None, None),  # 框架層級檔案屬性：隨 sync 傳播到其他專案
    _AllowedEntry(r"(^|.*/)README\.md$", None, None),  # 任意層級 README.md
]

ALLOWED_PATTERNS = [entry.pattern for entry in ALLOWED_PATTERN_ENTRIES]


def get_allowed_claude_subdirectory_lines() -> List[str]:
    """從 ALLOWED_PATTERN_ENTRIES 動態推導「.claude/ 允許子目錄」清單，供拒絕訊息使用。

    回傳格式化好的行清單（`  - .claude/xxx/  (說明)`），與 ALLOWED_PATTERNS
    結構上綁定，新增/移除子目錄規則時訊息自動同步，不需要手動維護第二份清單
    （tool-output-trust-rules 規則 6）。
    """
    lines = []
    for entry in ALLOWED_PATTERN_ENTRIES:
        if entry.dir_label is None:
            continue
        lines.append(f"  - .claude/{entry.dir_label}/  ({entry.description})")  # i18n-exempt
    return lines

# 禁止的檔案路徑模式（正則）
# 注意：.claude/hooks/、.claude/skills/、.claude/lib/ 的 .py 檔案由 ALLOWED_PATTERNS
# 覆蓋，不在此處列出（消除三層 pattern 互相覆蓋）
BLOCKED_PATTERNS = [
    r"^lib/.*",
    r"^test/.*",
    r".*\.dart$",
    r"^backend/.*",
    r".*\.go$",
    r"^go\.mod$",
    r"^go\.sum$",
]


# ============================================================================
# 路徑正規化
# ============================================================================

def normalize_path(file_path: str, root: "str | None" = None) -> str:
    """正規化檔案路徑為相對於作用根的路徑

    root 由呼叫端傳入（目標檔所屬 checkout 根）；未傳時沿用原行為
    （CLAUDE_PROJECT_DIR，缺則 cwd）。
    """
    normalized = file_path.replace("\\", "/")
    # 先收斂 . 與 .. 路徑段，再做根前綴剝除與白名單比對；否則白名單前綴
    # （.claude/hooks/ 等）後接 ../../ 可穿越到受限路徑
    if normalized:
        normalized = posixpath.normpath(normalized)

    project_dir = root or os.getenv("CLAUDE_PROJECT_DIR", str(Path.cwd()))
    # 根前綴剝除含磁碟機代號大小寫與目錄邊界（同字首兄弟目錄不剝除，維持絕對路徑）
    relative = strip_root_prefix(normalized, project_dir)
    if relative is not None:
        normalized = relative

    if normalized.startswith("./"):
        normalized = normalized[2:]

    return normalized


def escapes_root(normalized_path: str) -> bool:
    """收斂後的相對路徑是否跳出作用根（以 .. 開頭）"""
    return normalized_path == ".." or normalized_path.startswith("../")


# ============================================================================
# 模式比對函式
# ============================================================================

def _matches_any_pattern(file_path: str, patterns: list, logger, label: str) -> bool:
    """檢查路徑是否匹配任一模式"""
    for pattern in patterns:
        if re.match(pattern, file_path):
            logger.debug(f"檔案匹配{label}模式 {pattern}: {file_path}")
            return True
    return False


def is_allowed_path(file_path: str, logger) -> bool:
    """檢查檔案路徑是否在允許清單中"""
    # Claude Code 官方路徑（用戶 home 目錄下，不在專案內）
    normalized_abs = file_path.replace("\\", "/")
    if "/.claude/projects/" in normalized_abs and "/memory/" in normalized_abs:
        logger.debug(f"檔案匹配 Claude Code memory 系統路徑: {normalized_abs}")
        return True
    if "/.claude/plans/" in normalized_abs:
        logger.debug(f"檔案匹配 Claude Code plan 路徑: {normalized_abs}")
        return True

    normalized_path = normalize_path(file_path)
    if escapes_root(normalized_path):
        logger.warning(f"路徑跳出專案根，不屬允許清單: {normalized_path}")
        return False
    return _matches_any_pattern(normalized_path, ALLOWED_PATTERNS, logger, "允許")


def is_blocked_path(file_path: str, logger) -> bool:
    """檢查檔案路徑是否在禁止清單中"""
    normalized_path = normalize_path(file_path)
    return _matches_any_pattern(normalized_path, BLOCKED_PATTERNS, logger, "禁止")


# ============================================================================
# 主 checkout 保護：lib / hooks 的 .py
# ============================================================================

# lib 被所有 hook 匯入，主 checkout 上的半成品修改會即時使並行 session 的 hook
# import 失敗。本模式只描述「路徑形狀」；是否位於主 checkout 由呼叫端依目標檔
# 所屬 checkout 判定（worktree 內同路徑放行）。
CORE_PY_PATTERN = r"^\.claude/(lib|hooks|skills)/.*\.py$"

CORE_PY_MAIN_CHECKOUT_DENY_MESSAGE = """主 checkout 禁止直接編輯 .claude/lib、.claude/hooks、.claude/skills 的 .py 檔

檔案：{file_path}

原因：這些檔由 hook 與 CLI 直接載入，主 checkout 上的半成品修改會讓並行 session 的 hook 或命令失敗；直接提交也會略過合併閘門的測試。非票面修改須在 linked worktree 內做。

處理方式：
- PM：/worktree create <ticket-id>，在新 worktree 內編輯同一相對路徑
- 代理人：停手，於 ticket NeedsContext 記錄後交還 PM 以 isolation:worktree 重派
- 用戶確需在主 checkout 直接修改：以 ! 前綴自行執行命令（不經過本 hook）

放行範圍不變：.claude/rules 等其他路徑，以及 hooks/、skills/ 下非 .py 檔（如 SKILL.md）。
規範見 .claude/skills/multi-session-orchestration/references/shared-resources.md。"""


OUTSIDE_ANY_REPO_HINT = """

此路徑不屬任何 git repo（例如個人設定檔），建票或 worktree 皆不適用。
用戶確需修改：以 ! 前綴自行執行命令（不經過本 hook）。"""


def _default_deny_reason(file_path: str) -> str:
    """預設拒絕訊息；絕對路徑且不屬任何 git repo 時附 ! 前綴指引。"""
    reason = GateMessages.EDIT_BLOCKED_DEFAULT_DENY
    if os.path.isabs(file_path) and find_target_repo(file_path) is None:
        reason += OUTSIDE_ANY_REPO_HINT
    return reason


def is_core_py_path(file_path: str, root: "str | None" = None) -> bool:
    """路徑（收斂 .. 與根前綴後）是否為 .claude/lib、.claude/hooks 或 .claude/skills 下的 .py。"""
    normalized = normalize_path(file_path, root)
    if escapes_root(normalized):
        return False
    return re.match(CORE_PY_PATTERN, normalized) is not None


# ============================================================================
# 專案外的 session 暫存區
# ============================================================================

SCRATCH_DIR_NAME = "scratchpad"
SESSION_SCRATCH_REASON = "專案外的 session 暫存區"
# 加上 tempfile.gettempdir()；Windows 的暫存區位置未實測
_FIXED_TEMP_ROOTS = ("/tmp", "/private/tmp", "/var/folders")


def is_session_scratch_path(path: str, logger=None) -> bool:
    """路徑 realpath 後位於系統暫存根下、父目錄含 scratchpad 段且不屬任何 git repo。

    傳入原始路徑：symlink 與 .. 由 realpath 解析，指進專案的 symlink 不成立。
    解析失敗回 False（維持拒絕）並寫 warning。
    """
    try:
        if not os.path.isabs(path):
            return False
        resolved = Path(os.path.realpath(path))
        roots = (tempfile.gettempdir(),) + _FIXED_TEMP_ROOTS
        if not any(Path(os.path.realpath(root)) in resolved.parents for root in roots):
            return False
        if SCRATCH_DIR_NAME not in resolved.parent.parts:
            return False
        return find_target_repo(str(resolved)) is None
    except (OSError, ValueError) as e:
        (logger or logging.getLogger(__name__)).warning(
            f"session 暫存區判定失敗，視為非暫存區: {path!r}: {e}"
        )
        return False


# ============================================================================
# 權限判斷
# ============================================================================

def check_file_permission(file_path: str, logger, root: "str | None" = None) -> Tuple[bool, str]:
    """
    檢查檔案編輯權限（預設拒絕安全策略）

    檢查順序：session 暫存區 → 跳出根 → 允許清單 → 禁止清單 → .claude/ 攔截 → 預設拒絕
    改為 ALLOWED 優先，消除 EXCEPTION 層需求。

    Returns:
        tuple - (is_allowed, reason)
    """
    if not file_path:
        logger.warning("警告: 檔案路徑為空")
        return True, "檔案路徑為空，允許編輯"

    normalized_path = normalize_path(file_path, root)
    logger.debug(f"檢查檔案路徑: {normalized_path}")

    # 須先於下方各拒絕分支（.dart 會命中禁止清單）；用原始路徑供 realpath 解析
    if is_session_scratch_path(file_path, logger):
        logger.info(f"允許編輯{SESSION_SCRATCH_REASON}: {file_path}")
        return True, SESSION_SCRATCH_REASON

    # 收斂後跳出專案根（.. 穿越）一律拒絕，不進入白名單比對
    if escapes_root(normalized_path):
        logger.warning(f"拒絕編輯跳出專案根的路徑: {normalized_path}")
        return False, _default_deny_reason(file_path)

    # 先檢查允許清單（白名單優先，避免需要 EXCEPTION 層覆蓋 BLOCKED）
    if is_allowed_path(normalized_path, logger):
        logger.info(f"允許編輯檔案: {normalized_path}")
        return True, "檔案在允許清單中"

    # 檢查禁止清單
    if is_blocked_path(normalized_path, logger):
        reason = GateMessages.EDIT_BLOCKED_PROGRAM_FILES
        logger.warning(f"拒絕編輯禁止的檔案: {normalized_path}")
        return False, reason

    # .claude/ 非白名單路徑 → 拒絕
    if normalized_path.startswith(".claude/"):
        reason = GateMessages.build_edit_blocked_claude_invalid_path(
            get_allowed_claude_subdirectory_lines()
        )
        logger.warning(f"拒絕編輯非白名單 .claude/ 路徑: {normalized_path}")
        return False, reason

    # 預設拒絕
    reason = _default_deny_reason(file_path)
    logger.warning(f"拒絕編輯非白名單路徑（預設拒絕）: {normalized_path}")
    return False, reason
