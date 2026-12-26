"""where.files 重疊判定與未完成版本掃描範圍。

使用端：建票前的相近既有票清單（duplicate_detector）與 complete 端的重疊檢查。
"""

from __future__ import annotations

from typing import Any, Dict, List, Set

from ticket_system.lib.blocker_resolution import read_todolist_versions
from ticket_system.lib.file_conflict import parse_file_intent

SCAN_VERSION_STATUSES = ("active", "planned")


def _scan_versions() -> List[str]:
    """todolist 中 active／planned 的版本（不含 v 前綴）。"""
    return read_todolist_versions(lambda status: status in SCAN_VERSION_STATUSES)


def normalized_where_files(ticket: Dict[str, Any]) -> Set[str]:
    """票的 where.files 剝除 ::read／::write 後綴後的路徑集合（建票端與 complete 端共用）。"""
    where = ticket.get("where")
    files = where.get("files") if isinstance(where, dict) else None
    return {parse_file_intent(str(f))[0] for f in (files or [])}


def where_file_entries(ticket: Dict[str, Any]) -> Dict[str, bool]:
    """剝後綴路徑 -> 是否寫入。僅明示 ::read 為唯讀；同路徑多筆取 OR（同 file-ownership-guard）。"""
    where = ticket.get("where")
    files = where.get("files") if isinstance(where, dict) else None
    entries: Dict[str, bool] = {}
    for raw in files or []:
        path, intent = parse_file_intent(str(raw))
        entries[path] = entries.get(path, False) or intent != "read"
    return entries


def overlapping_paths(
    own: Dict[str, bool], other: Dict[str, bool]
) -> List[str]:
    """路徑相同且至少一方寫入者（已排序）。雙方皆唯讀不算重疊。"""
    return sorted(p for p in own.keys() & other.keys() if own[p] or other[p])
