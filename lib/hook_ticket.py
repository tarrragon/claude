#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hook Ticket 操作模組

提供 Ticket 檔案掃描、解析和驗證等功能。

核心 API：
- parse_ticket_frontmatter(content_or_path, logger)
- parse_ticket_date(value, logger)
- check_error_patterns_changed(project_root, ticket_created, logger)
- get_current_version_from_todolist(project_root, logger)
- scan_ticket_files_by_version(project_root, version, logger)
- find_ticket_files(project_root, version, logger)
- find_ticket_file(ticket_id, project_root, logger)
- extract_version_from_ticket_id(ticket_id)
- extract_wave_from_ticket_id(ticket_id)
- validate_ticket_has_decision_tree(ticket_content, logger)
"""

import logging
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional, Tuple, Union

import yaml

from .hook_base import get_shared_state_root
from .ticket_id_pattern import VERSION_PREFIX_RE, WAVE_INFIX_RE

# ============================================================================
# 快取變數（模組級，用於效能改善）
# ============================================================================

_error_pattern_mtime_cache: dict[str, float] = {}
"""檔案 mtime 快取：check_error_patterns_changed() 的結果快取"""


def clear_error_pattern_mtime_cache() -> None:
    """清空 error-pattern mtime 快取（測試輔助函式）

    將 _error_pattern_mtime_cache 清空為空字典，
    供測試隔離或其他需要重新掃描的場景使用。

    生產環境不應呼叫此函式。
    """
    global _error_pattern_mtime_cache
    _error_pattern_mtime_cache = {}


# ============================================================================
# 常數定義
# ============================================================================

# Frontmatter 邊界標記：要求 --- 獨占一行（允許行尾空白），錨定於行首。
# 舊實作用 content.find("---", 3) 純文字子字串搜尋定位邊界，frontmatter
# 欄位值內任意位置出現連續三個減號（表格分隔列、diff hunk 標記、em-dash
# 序列）皆會被誤判為邊界。改用逐行錨定比對後，僅獨占一行的 --- 才視為
# 邊界，欄位值中間出現的 --- 子字串不受影響。與 ticket_system 的
# ticket_system/lib/parser.py parse_frontmatter 為同構修法（不同程式碼
# 路徑，個別修正）。
_FRONTMATTER_BOUNDARY_RE = re.compile(r"^---[ \t]*(?:\r\n|\n|\Z)", re.MULTILINE)


# 決策樹欄位識別標記（統一版本，合併 command-entrance-gate-hook 和 agent-ticket-validation-hook）
DECISION_TREE_MARKERS = [
    "decision_tree:",
    "decision_tree_path:",
    "## 決策樹路徑",
    "decision_nodes:",
    "## 決策樹",
    "## Decision Tree",
    "## 決策流程",
]


# ============================================================================
# Ticket 解析函式
# ============================================================================

def _read_content(content_or_path: "Union[str, Path]", logger: Optional[logging.Logger]) -> Optional[str]:
    """讀取檔案或字串內容

    Args:
        content_or_path: 檔案路徑（Path）或內容字串（str）
        logger: 可選 Logger 實例

    Returns:
        str: 讀取的內容，或 None 如果讀取失敗
    """
    if isinstance(content_or_path, Path):
        try:
            return content_or_path.read_text(encoding='utf-8')
        except Exception as e:
            if logger:
                logger.warning("讀取檔案失敗 ({}): {}".format(content_or_path.name, e))
            return None
    else:
        return str(content_or_path) if content_or_path else ""


def parse_ticket_frontmatter(
    content_or_path: "str | Path",
    logger: "logging.Logger | None" = None
) -> dict:
    """統一的 YAML frontmatter 解析（支援 str 和 Path 輸入）

    改用 `yaml.safe_load` 解析 frontmatter 本體，取代舊有手寫逐行 parser。
    舊 parser 對 pyyaml 折行輸出（`yaml.dump` 預設 width=80）與 flow-style
    空容器（`{}`/`[]`）等語法無法正確還原，公開契約與 fail-safe 語意詳見
    下方。

    Args:
        content_or_path: Ticket 檔案內容（字串）或檔案路徑（Path）
        logger: 可選 Logger 實例，用於記錄錯誤

    Returns:
        dict: 解析出的 frontmatter key-value（始終返回 dict，無 frontmatter 時返回空 dict、
              或解析失敗時也返回空 dict 並記錄警告，不拋例外中斷呼叫端）
    """
    # 步驟 1：取得文件內容
    content = _read_content(content_or_path, logger)
    if content is None:
        return {}

    # 步驟 2：驗證 frontmatter 標記和邊界（--- 須獨占一行，錨定比對，
    # 避免欄位值內任意位置出現的連續三個減號被誤判為邊界）
    start_match = _FRONTMATTER_BOUNDARY_RE.match(content)
    if start_match is None:
        return {}

    end_match = _FRONTMATTER_BOUNDARY_RE.search(content, start_match.end())
    if end_match is None:
        return {}

    frontmatter_text = content[start_match.end():end_match.start()].strip()
    if not frontmatter_text:
        return {}

    # 步驟 3：以 yaml.safe_load 解析。fail-safe 語意：解析失敗（語法錯誤）
    # 或頂層結果非 dict（如純量、list）皆視為解析失敗，回空 dict + warning，
    # 不拋例外中斷呼叫端（既有公開契約，供 hook 安全呼叫）。
    try:
        result = yaml.safe_load(frontmatter_text)
    except Exception as e:
        if logger:
            logger.warning("解析 frontmatter 失敗: {}".format(e))
        return {}

    if not isinstance(result, dict):
        if logger:
            logger.warning(
                "解析 frontmatter 失敗: 頂層結構非 dict（實際型別: {}）".format(
                    type(result).__name__
                )
            )
        return {}

    return result


def parse_ticket_date(value: "any", logger: "logging.Logger | None" = None) -> Optional[datetime]:
    """支援多格式的 Ticket 日期解析。

    格式優先級：
    1. datetime.date 物件（YAML 直接解析）
    2. ISO 8601 / RFC 3339 字串（fromisoformat）
    3. 簡單日期字串 YYYY-MM-DD

    Args:
        value: 日期值（可能是 datetime、date 或字串）
        logger: 日誌物件（可選）

    Returns:
        datetime 物件或 None（無法解析時）
    """
    # 已經是 datetime 物件
    if isinstance(value, datetime):
        return value

    # 是 date 物件，轉為 datetime
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())

    # 字串解析
    if not isinstance(value, str):
        if logger:
            logger.warning("無法解析日期類型: {}".format(type(value)))
        return None

    value = value.strip()
    if not value:
        return None

    # 優先級 1: ISO 8601 / RFC 3339（使用 fromisoformat）
    # Python 3.9 不支援 "Z" 後綴，替換為 "+00:00"（RFC 3339 相容格式）
    try:
        normalized_value = value.replace("Z", "+00:00") if value.endswith("Z") else value
        dt = datetime.fromisoformat(normalized_value)
        if logger:
            logger.debug("日期解析成功（ISO 8601）: {}".format(dt.isoformat()))
        return dt
    except ValueError:
        pass

    # 優先級 2: 簡單日期 YYYY-MM-DD（strptime）
    try:
        dt = datetime.strptime(value, "%Y-%m-%d")
        if logger:
            logger.debug("日期解析成功（YYYY-MM-DD）: {}".format(dt.isoformat()))
        return dt
    except ValueError:
        pass

    # 所有格式都失敗
    if logger:
        logger.warning("無法解析日期字串: {}".format(value))
    return None


def check_error_patterns_changed(
    project_root: Path,
    ticket_created: datetime,
    logger: "logging.Logger | None" = None
) -> "Tuple[bool, List[str]]":
    """掃描 .claude/error-patterns/ 目錄，找出所有 mtime > ticket_created 的 .md 檔案（mtime 快取版本）

    使用 mtime 快取機制：
    - 已快取檔案：直接使用快取 mtime，避免重複 stat() 呼叫
    - 未快取檔案：執行 stat() 並加入快取

    Args:
        project_root: 專案根目錄
        ticket_created: Ticket 建立時間
        logger: 日誌物件（可選）

    Returns:
        tuple - (has_changed, file_list)
            - has_changed: 是否有新增/修改的 error-pattern
            - file_list: 新增/修改的檔案相對路徑清單
    """
    global _error_pattern_mtime_cache

    # 前置檢查
    if ticket_created is None:
        if logger:
            logger.warning("ticket created time 為 None，跳過檢查")
        return False, []

    # 檢查目錄是否存在
    error_patterns_dir = project_root / ".claude" / "error-patterns"
    if not error_patterns_dir.exists():
        if logger:
            logger.info("error-patterns 目錄不存在，跳過檢查")
        return False, []

    changed_files = []
    ticket_created_timestamp = ticket_created.timestamp()

    try:
        # 遞迴掃描所有 .md 檔案
        for file_path in error_patterns_dir.rglob("*.md"):
            try:
                file_path_str = str(file_path)

                # 快取邏輯：路徑 A（快取命中）or 路徑 B（快取未命中）
                if file_path_str in _error_pattern_mtime_cache:
                    # 路徑 A：快取命中，使用快取 mtime
                    file_mtime = _error_pattern_mtime_cache[file_path_str]
                    if logger:
                        logger.debug("使用快取 mtime: {}".format(file_path))
                else:
                    # 路徑 B：快取未命中，執行 stat() 並快取
                    file_mtime = file_path.stat().st_mtime
                    _error_pattern_mtime_cache[file_path_str] = file_mtime
                    if logger:
                        logger.debug("新增快取 mtime: {}".format(file_path))

                # 比較時間戳
                if file_mtime > ticket_created_timestamp:
                    relative_path = file_path.relative_to(project_root)
                    changed_files.append(str(relative_path))
                    if logger:
                        logger.debug("找到新增檔案: {}".format(relative_path))

            except (OSError, PermissionError) as e:
                if logger:
                    logger.warning("無法讀取檔案 stat: {}: {}".format(file_path, e))
                continue

    except (OSError, PermissionError) as e:
        if logger:
            logger.warning("讀取 error-patterns 目錄失敗: {}".format(e))
        return False, []

    if logger:
        logger.info("掃描 error-patterns 目錄完成：發現 {} 個新增/修改檔案（快取命中率）".format(len(changed_files)))
    has_changed = len(changed_files) > 0
    return has_changed, changed_files


# ============================================================================
# Ticket 檔案掃描函式
# ============================================================================

def _find_active_version_in_versions_block(content: str) -> "Optional[str]":
    """在 todolist.yaml 的 versions 清單中尋找 status=active 項目的 version 值

    僅以正則逐項掃描（不引入 PyYAML），因為呼叫鏈上有以
    `uv run --script` 執行、`dependencies = []` 的獨立 hook（如
    error-pattern-flat-gate-hook.py），對 lib 套件的匯入不可帶入額外依賴。

    掃描範圍限定為頂層 `versions:` 鍵到下一個無縮排頂層內容（下一個鍵或註解）
    之間的區塊；區塊內以 `- version: ...` 切分項目，逐項在該項目文字範圍內找
    `status:` 欄位。

    Args:
        content: todolist.yaml 的完整文字內容

    Returns:
        第一個 status=active 項目的 version 值（去除引號），或 None
    """
    versions_key_match = re.search(r"^versions:\s*$", content, re.MULTILINE)
    if not versions_key_match:
        return None

    block_start = versions_key_match.end()
    next_top_level = re.search(r"\n(?=\S)", content[block_start:])
    block_end = block_start + next_top_level.start() if next_top_level else len(content)
    block = content[block_start:block_end]

    entries = list(re.finditer(r"^\s*-\s*version:\s*(.+)$", block, re.MULTILINE))
    for idx, entry_match in enumerate(entries):
        entry_end = entries[idx + 1].start() if idx + 1 < len(entries) else len(block)
        entry_text = block[entry_match.start():entry_end]

        status_match = re.search(r"^\s*status:\s*(\S+)", entry_text, re.MULTILINE)
        if not status_match or status_match.group(1).strip().strip("'\"") != "active":
            continue

        version_value = entry_match.group(1).strip().strip("'\"")
        if version_value:
            return version_value

    return None


def get_current_version_from_todolist(
    project_root: Path, logger: "Optional[logging.Logger]" = None
) -> "Optional[str]":
    """從 docs/todolist.yaml 讀取當前活躍版本號

    行為契約：
    - 主要格式：解析 `versions` 清單，尋找 `status` 為 `active` 的項目，回傳其
      `version` 欄位。此為 todolist.yaml 第 5 行註解宣告的行為，也是本 repo
      實際採用的格式（頂層已無 current_version 欄位）
    - 舊格式相容：若找不到 status=active 項目，回退以正則解析頂層
      `current_version:` 欄位（供仍使用舊格式的專案）
    - 兩者皆找不到或檔案不存在時回傳 None

    Args:
        project_root: 專案根目錄
        logger: 可選日誌物件

    Returns:
        版本號字串（如 "0.2.1"）或 None（若讀取失敗或找不到當前版本）
    """
    todolist_file = project_root / "docs" / "todolist.yaml"

    if not todolist_file.exists():
        if logger:
            logger.debug("todolist.yaml 不存在: {}".format(todolist_file))
        return None

    try:
        content = todolist_file.read_text(encoding="utf-8")

        active_version = _find_active_version_in_versions_block(content)
        if active_version:
            if logger:
                logger.info(  # i18n-exempt
                    "從 todolist.yaml versions[status=active] 讀取版本: {}".format(active_version)
                )
            return active_version

        # 舊格式相容：頂層 current_version: 欄位
        match = re.search(r"^current_version:\s*(\S+)", content, re.MULTILINE)
        if match:
            version = match.group(1).strip()
            if logger:
                logger.info(  # i18n-exempt
                    "從 todolist.yaml current_version 欄位讀取版本（舊格式相容）: {}".format(version)
                )
            return version

        if logger:
            logger.debug("todolist.yaml 中未找到 status=active 版本或 current_version 欄位")
        return None
    except Exception as e:
        if logger:
            logger.warning("讀取 todolist.yaml 失敗: {}".format(e))
        return None


def scan_ticket_files_by_version(
    project_root: Path, version: str, logger: "Optional[logging.Logger]" = None
) -> List[Path]:
    """掃描特定版本的 Ticket 檔案

    支援兩種目錄結構：
    - 舊結構：docs/work-logs/v{version}/tickets/
    - 新結構（三層階層）：docs/work-logs/v{major}/v{major}.{minor}/v{version}/tickets/

    Args:
        project_root: 專案根目錄
        version: 版本號（如 "0.31.1"）
        logger: 可選日誌物件

    Returns:
        Ticket 檔案路徑清單
    """
    # Strategy 1: 舊結構（直接路徑）
    flat_dir = project_root / "docs" / "work-logs" / "v{}".format(version) / "tickets"
    if flat_dir.exists():
        try:
            ticket_files = list(flat_dir.glob("*.md"))
            if ticket_files:
                if logger:
                    logger.debug("從版本 v{} 找到 {} 個 Ticket 檔案 (flat)".format(version, len(ticket_files)))
                return ticket_files
            if logger:
                logger.debug(  # i18n-exempt
                    "flat 目錄存在但為空，fallback 至 hierarchical 結構: v{}".format(version)
                )
        except (OSError, PermissionError) as e:
            if logger:
                logger.warning("掃描 Ticket 目錄失敗 (v{}): {}".format(version, e))
            return []

    # Strategy 2: 新三層結構（v{major}/v{major}.{minor}/v{version}/tickets/）
    parts = version.split(".")
    if len(parts) >= 3:
        major = parts[0]
        minor = "{}.{}".format(parts[0], parts[1])
        hierarchical_dir = (
            project_root / "docs" / "work-logs"
            / "v{}".format(major) / "v{}".format(minor) / "v{}".format(version) / "tickets"
        )
        if hierarchical_dir.exists():
            try:
                ticket_files = list(hierarchical_dir.glob("*.md"))
                if logger:
                    logger.debug("從版本 v{} 找到 {} 個 Ticket 檔案 (hierarchical)".format(version, len(ticket_files)))
                return ticket_files
            except (OSError, PermissionError) as e:
                if logger:
                    logger.warning("掃描 Ticket 目錄失敗 (v{}, hierarchical): {}".format(version, e))
                return []

    if logger:
        logger.debug("Ticket 目錄不存在: v{}".format(version))
    return []


def find_ticket_files(
    project_root: Path, version: "Optional[str]" = None, logger: "Optional[logging.Logger]" = None
) -> List[Path]:
    """尋找所有 Ticket 檔案（支援版本優先和後向相容）

    功能：
    - 如指定 version，只掃描該版本目錄
    - 如未指定 version，優先掃描當前活躍版本（從 todolist.yaml 讀取）
    - 若讀取失敗或目錄不存在，掃描所有版本目錄
    - 支援後向相容：檢查舊位置 .claude/tickets/

    Args:
        project_root: 專案根目錄
        version: 版本號（可選，如 "0.1.0"）；若不指定則自動讀取
        logger: 可選日誌物件

    Returns:
        Ticket 檔案路徑清單
    """
    all_tickets = []

    # 檢查舊位置 .claude/tickets/（後向相容）
    old_tickets_dir = project_root / ".claude" / "tickets"
    if old_tickets_dir.exists():
        try:
            old_tickets = list(old_tickets_dir.glob("*.md"))
            all_tickets.extend(old_tickets)
            if logger:
                logger.debug("從 .claude/tickets/ 找到 {} 個 Ticket 檔案".format(len(old_tickets)))
        except (OSError, PermissionError) as e:
            if logger:
                logger.warning("掃描舊 Ticket 位置失敗: {}".format(e))

    # 如指定 version，只掃描該版本
    if version:
        version_tickets = scan_ticket_files_by_version(project_root, version, logger)
        all_tickets.extend(version_tickets)
        return all_tickets

    # 未指定 version：優先掃描當前活躍版本
    current_version = get_current_version_from_todolist(project_root, logger)

    if current_version:
        # 優先掃描當前版本
        current_tickets = scan_ticket_files_by_version(project_root, current_version, logger)
        all_tickets.extend(current_tickets)

        # Fallback：掃描其他版本（非當前版本）
        work_logs_dir = project_root / "docs" / "work-logs"
        if work_logs_dir.exists():
            try:
                for version_dir in work_logs_dir.glob("v*"):
                    if version_dir.name != "v{}".format(current_version):
                        other_tickets = scan_ticket_files_by_version(
                            project_root, version_dir.name[1:], logger
                        )
                        all_tickets.extend(other_tickets)
            except (OSError, PermissionError) as e:
                if logger:
                    logger.warning("掃描其他版本目錄失敗: {}".format(e))
    else:
        # Fallback：讀取失敗時，遞迴搜尋所有 tickets 目錄
        if logger:
            logger.info("current_version 讀取失敗，fallback 到遞迴掃描所有 tickets 目錄")

        work_logs_dir = project_root / "docs" / "work-logs"
        if work_logs_dir.exists():
            try:
                for tickets_dir in work_logs_dir.rglob("tickets"):
                    if tickets_dir.is_dir():
                        all_tickets.extend(tickets_dir.glob("*.md"))
            except (OSError, PermissionError) as e:
                if logger:
                    logger.warning("掃描版本目錄失敗: {}".format(e))

    if logger:
        logger.debug("總計找到 {} 個 Ticket 檔案".format(len(all_tickets)))
    return all_tickets


# 全域索引：project_root -> {ticket_id: 票檔路徑}（process 內快取）
_TICKET_INDEX_CACHE: "dict[Path, dict[str, Path]]" = {}


def _build_ticket_index(project_root: Path) -> "dict[str, Path]":
    """掃描 docs/work-logs 下所有 tickets/ 目錄，建立 ID -> 票檔路徑對照。"""
    index: "dict[str, Path]" = {}
    work_logs_dir = project_root / "docs" / "work-logs"
    if not work_logs_dir.exists():
        return index
    try:
        for tickets_dir in work_logs_dir.rglob("tickets"):
            if not tickets_dir.is_dir():
                continue
            for ticket_file in tickets_dir.glob("*.md"):
                index.setdefault(ticket_file.stem, ticket_file)
    except (OSError, PermissionError) as e:
        # 掃描失敗降級為部分索引，呼叫端會再走全量掃描 fallback
        sys.stderr.write("[hook_ticket] ticket 索引掃描失敗: {}\n".format(e))
    return index


def find_ticket_path_in_index(ticket_id: str, project_root: Path) -> Optional[Path]:
    """以全域索引由 ID 找票檔，不依賴 ID 前綴推導的版本目錄。

    快取命中但檔案已不存在、或快取未命中時重建一次索引，確保新增／搬移後可見。
    """
    cached = _TICKET_INDEX_CACHE.get(project_root)
    if cached is not None:
        hit = cached.get(ticket_id)
        if hit is not None and hit.exists():
            return hit
    rebuilt = _build_ticket_index(project_root)
    _TICKET_INDEX_CACHE[project_root] = rebuilt
    return rebuilt.get(ticket_id)


def find_ticket_file(
    ticket_id: str,
    project_root: Optional[Path] = None,
    logger: Optional[logging.Logger] = None
) -> Optional[Path]:
    """尋找特定 ID 的 Ticket 檔案

    優化策略（O(1) early return）：
    1. 從 ticket_id 解析版本號（格式：{version}-W{wave}-{seq}）
    2. 直接構建路徑：docs/work-logs/v{version}/tickets/{ticket_id}.md
    3. 如果直接路徑存在 → 立即返回（early return）
    4. 檢查舊位置 .claude/tickets/{ticket_id}.md（向後相容）
    5. 如果上述路徑都不存在 → fallback 到 find_ticket_files() 全量掃描

    Args:
        ticket_id: Ticket ID（標準格式 {version}-W{wave}-{seq}，或非標準格式）
        project_root: 專案根目錄（可選，若為 None 則自動取得）
        logger: 日誌物件（可選）

    Returns:
        Path: Ticket 檔案路徑，或 None 如未找到
    """
    if project_root is None:
        # 票面屬共用狀態：linked worktree 內讀主倉庫
        project_root = get_shared_state_root()

    # 嘗試解析 ticket_id 中的版本號（格式：{version}-W{wave}-{seq}）
    # 取出其中 {version} 段（如 "0.1.0"）
    version = extract_version_from_ticket_id(ticket_id)

    # Strategy 1: 直接構建路徑（如果能解析出版本號）
    if version:
        # 1a: 舊結構（flat）
        direct_path = (
            project_root / "docs" / "work-logs" / f"v{version}" / "tickets" / f"{ticket_id}.md"
        )
        if direct_path.exists():
            if logger:
                logger.info("找到 Ticket: {} 於 {} (direct path)".format(ticket_id, direct_path))
            return direct_path

        # 1b: 新三層結構（hierarchical）
        parts = version.split(".")
        if len(parts) >= 3:
            major = parts[0]
            minor = "{}.{}".format(parts[0], parts[1])
            hierarchical_path = (
                project_root / "docs" / "work-logs"
                / f"v{major}" / f"v{minor}" / f"v{version}" / "tickets" / f"{ticket_id}.md"
            )
            if hierarchical_path.exists():
                if logger:
                    logger.info("找到 Ticket: {} 於 {} (hierarchical path)".format(ticket_id, hierarchical_path))
                return hierarchical_path

        if logger:
            logger.debug("直接路徑不存在，嘗試舊位置: {}".format(ticket_id))

    # Strategy 2: 檢查舊位置 .claude/tickets/{ticket_id}.md（向後相容）
    old_path = project_root / ".claude" / "tickets" / f"{ticket_id}.md"
    if old_path.exists():
        if logger:
            logger.info("找到 Ticket: {} 於 {} (old location)".format(ticket_id, old_path))
        return old_path

    # Strategy 2.5: 全域索引（票已搬出出生版本目錄時，ID 前綴路徑必然落空）
    indexed = find_ticket_path_in_index(ticket_id, project_root)
    if indexed is not None:
        if logger:
            logger.info("找到 Ticket: {} 於 {} (global index)".format(ticket_id, indexed))
        return indexed

    # Strategy 3: Fallback 到全量掃描（版本號解析失敗或直接路徑不存在）
    if logger:
        logger.debug("全部直接路徑未找到，執行全量掃描: {}".format(ticket_id))

    all_tickets = find_ticket_files(project_root, logger=logger)

    # 根據檔名篩選符合的 ticket_id
    expected_name = "{}.md".format(ticket_id)
    for ticket_file in all_tickets:
        if ticket_file.name == expected_name:
            if logger:
                logger.info("找到 Ticket: {} 於 {} (fallback scan)".format(ticket_id, ticket_file))
            return ticket_file

    if logger:
        logger.warning("未找到 Ticket 檔案: {}".format(ticket_id))
    return None


# where.files 佔位符值（經 ticket_parser 供 god_ticket_scale_checker /
# responsibility_scope_checker 共用）
_WHERE_FILES_PLACEHOLDERS = frozenset({"待定義", "TBD", "tbd"})

_TICKET_SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "ticket"


def _parse_file_intent(raw: str) -> Tuple[str, Optional[str]]:
    """剝除 ::read / ::write 後綴，回傳 (純路徑, 意圖)；實作在 ticket_system，
    此處延遲載入以免 lib 匯入期即依賴 skill 目錄。"""
    if str(_TICKET_SKILL_DIR) not in sys.path:
        sys.path.insert(0, str(_TICKET_SKILL_DIR))
    from ticket_system.lib.file_conflict import parse_file_intent

    return parse_file_intent(raw)


def _where_files_candidates(frontmatter: dict, strict: bool) -> List[str]:
    """取出 where.files 的原始候選字串。

    寬鬆（strict=False）：where 可為 dict 或換行字串，list 項目一律 str()。
    嚴格（strict=True）：where 必為 dict，list 項目只收 str。
    """
    where_value = frontmatter.get("where", None if strict else {})
    if isinstance(where_value, dict):
        files_raw = where_value.get("files", None if strict else [])
    elif strict:
        return []
    else:
        files_raw = where_value

    if isinstance(files_raw, list):
        if strict:
            return [f for f in files_raw if isinstance(f, str)]
        return [str(f) for f in files_raw if f]
    if isinstance(files_raw, str):
        return files_raw.split("\n") if files_raw else []
    return []


def extract_where_files_from_frontmatter(
    frontmatter: Optional[dict],
    logger: "Optional[logging.Logger]" = None,
    *,
    intent: Optional[str] = None,
    canonical: bool = False,
) -> List[str]:
    """從已解析的 frontmatter dict 提取 where.files 路徑清單（單一實作）。

    相容 YAML 解析結果：dict where:{files: [...]} / files 為換行字串 /
    （寬鬆模式）where 本身為換行字串；其他類型視為空。

    Args:
        frontmatter: 已解析的 ticket frontmatter dict，或 None
        logger: 可選 Logger（僅 canonical 模式記 debug）
        intent: 讀寫意圖後綴處理。None=原樣回傳不剝後綴；
            "all"=剝 ::read/::write 後綴、全數保留；
            "write"=剝後綴並排除 ::read 標記者（未標記視為寫入）
        canonical: True 時套用 ticket_parser 語意——嚴格型別、去重（剝後綴
            之後）、去佔位符（待定義/TBD）；intent 為 None 時視同 "all"

    Returns:
        List[str]: 路徑清單（已 strip；無 where.files 或解析失敗時回傳 []）
    """
    if not frontmatter:
        return []

    strip_intent = canonical or intent is not None
    seen = set()
    result: List[str] = []
    for raw in _where_files_candidates(frontmatter, strict=canonical):
        item = raw.strip()
        if not item or (canonical and item in _WHERE_FILES_PLACEHOLDERS):
            continue
        file_intent = None
        if strip_intent:
            item, file_intent = _parse_file_intent(item)
            item = item.strip()
            if not item or (canonical and item in _WHERE_FILES_PLACEHOLDERS):
                continue
        if intent == "write" and file_intent == "read":
            continue
        if canonical:
            if item in seen:
                continue
            seen.add(item)
        result.append(item)

    if canonical and result and logger:
        logger.debug("where.files 正規化後 {} 個有效路徑".format(len(result)))
    return result


def extract_where_files(
    ticket_id: str,
    project_root: Optional[Path] = None,
    logger: "Optional[logging.Logger]" = None,
    *,
    intent: Optional[str] = None,
    canonical: bool = False,
    raise_on_missing: bool = False,
) -> List[str]:
    """讀取 Ticket frontmatter 的 where.files 欄位（單一實作）。

    不做大小寫或路徑規範化；需要規範化的呼叫端自行套用 normalize_path。

    流程：
    1. 透過 find_ticket_file 定位 ticket md（支援 flat + hierarchical 結構）
    2. 透過 parse_ticket_frontmatter 解析 YAML frontmatter
    3. 透過 extract_where_files_from_frontmatter 提取清單

    Args:
        ticket_id: Ticket ID（標準格式 {version}-W{wave}-{seq}）
        project_root: 專案根目錄；None 時呼叫 get_shared_state_root()
        logger: 可選 Logger 實例
        intent / canonical: 見 extract_where_files_from_frontmatter
        raise_on_missing: True 時票檔找不到或 frontmatter 解析不出拋
            ValueError（呼叫端據此退回快照）；預設回傳 []。票檔可讀但
            where.files 為空時兩種模式皆回傳 []

    Returns:
        List[str]: 路徑字串清單（已 strip），ticket 不存在或無 where.files 時回傳 []
    """
    if project_root is None:
        try:
            project_root = get_shared_state_root()
        except Exception as e:
            if logger:
                logger.warning("無法取得 project_root: {}".format(e))
            return []

    ticket_file = find_ticket_file(ticket_id, project_root, logger)
    if not ticket_file or not ticket_file.exists():
        if raise_on_missing:
            raise ValueError("找不到票檔 {}".format(ticket_id))
        if logger:
            logger.debug("Ticket 檔案不存在: {}".format(ticket_id))
        return []

    frontmatter = parse_ticket_frontmatter(ticket_file, logger)
    if not frontmatter:
        if raise_on_missing:
            raise ValueError("票檔 {} frontmatter 解析失敗".format(ticket_id))
        if logger:
            logger.debug("無法解析 Ticket frontmatter: {}".format(ticket_id))
        return []

    return extract_where_files_from_frontmatter(
        frontmatter, logger, intent=intent, canonical=canonical
    )


def extract_version_from_ticket_id(ticket_id: str) -> Optional[str]:
    """取得 Ticket 的版本號（全專案唯一定義）

    取值來源優先序：
    1. 全域索引找到票檔 -> 票檔 frontmatter 的 `version` 欄位
    2. 找不到票檔或欄位缺失 -> ID 前綴（{version}-W{wave}-{seq} 的 {version} 段）

    ID 前綴只代表出生版本；票搬出出生版本目錄後以 version 欄位為準。

    Args:
        ticket_id: Ticket ID 字串

    Returns:
        版本號字串（如 "0.1.0"），或 None 如無法解析
    """
    if not ticket_id:
        return None

    prefix_match = VERSION_PREFIX_RE.match(ticket_id)
    if prefix_match is None:
        return None

    field_version = _read_version_field(ticket_id)
    return field_version or prefix_match.group(1)


def _read_version_field(ticket_id: str) -> Optional[str]:
    """經全域索引讀票檔 version 欄位；查無票檔或欄位缺失回傳 None。"""
    try:
        indexed = find_ticket_path_in_index(ticket_id, get_shared_state_root())
        if indexed is None:
            return None
        value = parse_ticket_frontmatter(indexed).get("version")
    except Exception as e:  # 取值為輔助路徑，失敗降級為 ID 前綴並留 stderr 痕跡
        sys.stderr.write("[hook_ticket] 讀取 version 欄位失敗 {}: {}\n".format(ticket_id, e))
        return None
    return str(value).lstrip("v") if value else None


def extract_wave_from_ticket_id(ticket_id: str) -> Optional[int]:
    """從 Ticket ID 中提取 Wave 號

    Ticket ID 標準格式：{version}-W{wave}-{seq}
    回傳 {wave} 段的整數（W 後的數字）

    Args:
        ticket_id: Ticket ID 字串

    Returns:
        Wave 號（整數），或 None 如無法解析
    """
    if not ticket_id:
        return None

    # 使用正則表達式提取 Wave 號
    wave_match = WAVE_INFIX_RE.search(ticket_id)
    if wave_match:
        return int(wave_match.group(1))

    return None


def _parse_version_from_ticket_id(ticket_id: str) -> Optional[str]:
    """[已棄用] 改用 extract_version_from_ticket_id

    此函式保留以維持後向相容。
    """
    return extract_version_from_ticket_id(ticket_id)


def validate_ticket_has_decision_tree(ticket_content: str, logger: "Optional[logging.Logger]" = None) -> bool:
    """驗證 Ticket 是否包含決策樹欄位

    檢查 Ticket 是否在 YAML frontmatter 或內容中包含決策樹相關欄位。
    支援多個決策樹標記變體（YAML 欄位、中文標題、英文標題）。

    Args:
        ticket_content: Ticket 檔案內容
        logger: Logger 物件（可選）

    Returns:
        bool: 是否包含決策樹欄位
    """
    if not ticket_content:
        if logger:
            logger.debug("Ticket 內容為空")
        return False

    # 檢查任何決策樹欄位（包含 YAML frontmatter 和標題區段）
    for marker in DECISION_TREE_MARKERS:
        if marker in ticket_content:
            if logger:
                logger.debug("在 Ticket 中找到決策樹標記: {}".format(marker))
            return True

    if logger:
        logger.debug("未在 Ticket 中找到決策樹欄位")
    return False


def validate_ticket_unified(
    ticket_id: str,
    project_root: Optional[Path] = None,
    logger: Optional[logging.Logger] = None
) -> Tuple[bool, Optional[str]]:
    """統一的 Ticket 完整性驗證

    整合 find_ticket_file + 讀取內容 + validate_ticket_has_decision_tree
    的完整驗證流程，供 agent-ticket-validation-hook 等 Hook 使用。

    Args:
        ticket_id: Ticket ID，標準格式 {version}-W{wave}-{seq}
        project_root: 專案根目錄；若為 None 則呼叫 get_shared_state_root()
        logger: 可選 Logger 實例

    Returns:
        Tuple[bool, Optional[str]]: (is_valid, error_message)
            - (True, None): Ticket 存在且包含決策樹欄位
            - (False, "錯誤訊息"): 驗證失敗及原因

    Examples:
        >>> is_valid, error_msg = validate_ticket_unified("<ticket-id>", logger=logger)
        >>> if not is_valid:
        ...     logger.error(error_msg)
        ...     return False, error_msg
    """
    # 取得 project_root
    if project_root is None:
        project_root = get_shared_state_root()

    # 步驟 1：尋找 Ticket 檔案
    ticket_path = find_ticket_file(ticket_id, project_root=project_root, logger=logger)
    if not ticket_path:
        msg = "找不到 Ticket: {}".format(ticket_id)
        if logger:
            logger.error(msg)
        return False, msg

    # 步驟 2：讀取 Ticket 內容
    try:
        content = ticket_path.read_text(encoding="utf-8")
        if not content:
            msg = "Ticket 檔案內容為空: {}".format(ticket_id)
            if logger:
                logger.error(msg)
            return False, msg
    except Exception as e:
        msg = "無法讀取 Ticket 檔案: {}".format(ticket_id)
        if logger:
            logger.error("{}: {}".format(msg, e))
        return False, msg

    # 步驟 3：驗證決策樹欄位
    if not validate_ticket_has_decision_tree(content, logger):
        msg = "Ticket {} 缺少決策樹欄位，為無效 Ticket".format(ticket_id)
        if logger:
            logger.error(msg)
        return False, msg

    if logger:
        logger.info("Ticket {} 驗證通過".format(ticket_id))
    return True, None


# ============================================================================
# Active In-Progress Ticket 共用入口
# ============================================================================

# Ticket md 掃描的排除路徑片段（archive / backup 目錄統一排除）
_EXCLUDED_PATH_SEGMENTS = ("archive", "archived", "backup", "backups")


def _is_excluded_ticket_path(path: Path) -> bool:
    """判斷 ticket md 路徑是否落在 archive/backup 目錄。

    比對採用 case-insensitive 完整路徑片段；只要任一 parent 目錄名
    匹配 _EXCLUDED_PATH_SEGMENTS 即視為排除。
    """
    for part in path.parts:
        if part.lower() in _EXCLUDED_PATH_SEGMENTS:
            return True
    return False


def find_active_in_progress_ticket(
    project_root: Optional[Path] = None,
    logger: Optional[logging.Logger] = None,
) -> Optional[dict]:
    """掃描 docs/work-logs/ 找出最新一筆 in_progress ticket 的 frontmatter dict。

    統一入口：
    - process-skip-guard / commit-handoff / file-ownership-guard 共用此函式
    - 使用 hook_utils.get_project_root（支援 worktree / CLAUDE_PROJECT_DIR）
    - glob pattern 限定 docs/work-logs/v*/**/tickets/*.md 並排除 archive/backup
    - 依 mtime 由新到舊排序，遇第一個 in_progress 立即返回（hot path 命中第一個 << 100ms）

    Args:
        project_root: 專案根目錄；None 時呼叫 get_shared_state_root()
        logger: 可選 Logger 實例

    Returns:
        frontmatter dict（含 status / type / current_phase / wave 等欄位）
        或 None（無 in_progress / 掃描失敗）
    """
    if project_root is None:
        try:
            project_root = get_shared_state_root()
        except Exception as e:
            if logger:
                logger.warning("無法取得 project_root: {}".format(e))
            return None

    work_logs_dir = project_root / "docs" / "work-logs"
    if not work_logs_dir.exists():
        if logger:
            logger.debug("work-logs 目錄不存在: {}".format(work_logs_dir))
        return None

    try:
        # glob 限定 docs/work-logs/v*/**/tickets/*.md（thyme 視角：排除非版本目錄），
        # 另納入 backlog/tickets（version: backlog 的票）。目錄規則（flat、三層、backlog）
        # 與 ticket skill 的 lib/paths.iter_ticket_dirs 相同；.claude/lib 不能 import
        # ticket skill，故在此複製規則，兩處待統一為單一實作（另案追蹤）。
        candidates = [
            p for p in (
                *work_logs_dir.glob("v*/**/tickets/*.md"),
                *work_logs_dir.glob("backlog/tickets/*.md"),
            )
            if not _is_excluded_ticket_path(p)
        ]
        # 依 mtime 由新到舊排序，命中第一個 in_progress 即返回
        paths = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError as e:
        if logger:
            logger.warning("掃描 ticket 目錄失敗: {}".format(e))
        return None

    for path in paths:
        fm = parse_ticket_frontmatter(path, logger)
        if fm and fm.get("status") == "in_progress":
            if logger:
                logger.debug("找到 in_progress ticket: {}".format(path.name))
            return fm

    if logger:
        logger.debug("未找到 in_progress ticket")
    return None
