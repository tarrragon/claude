"""
ticket track set-lineage 子命令

事後設定或清除 frontmatter 的 source_ticket、discovered_during、dispatch_reason。

背景：ticket-file-access-guard 依位置判定後，Edit 改不到 frontmatter；
這三欄沒有 CLI setter，填錯只能 close 重建。

驗證：source_ticket 與 discovered_during 的值須為指向存在票的 Ticket ID；
dispatch_reason 為非空自由文字。每欄的設定旗標與 --clear-* 互斥；
至少需給一個旗標。所有欄位驗證通過後才寫入。

格式：
  ticket track set-lineage <id> [--source-ticket <id>|--clear-source-ticket]
      [--discovered-during <id>|--clear-discovered-during]
      [--dispatch-reason <text>|--clear-dispatch-reason] [--version <v>]
"""

if __name__ == "__main__":
    import sys
    print("[ERROR] 此檔案不支援直接執行，請使用 ticket track set-lineage")
    sys.exit(1)


import argparse
from pathlib import Path
from typing import Dict, Optional, Tuple

from ticket_system.constants import TICKET_ID_RE
from ticket_system.lib import git_utils
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.ticket_loader import get_ticket_path, load_ticket, save_ticket
from ticket_system.lib.ticket_ops import (
    load_and_validate_ticket,
    resolve_ticket_path,
)

# (frontmatter 欄位, args 設定屬性, args 清除屬性, 清除後的值)
_LINEAGE_FIELDS = (
    ("source_ticket", "source_ticket", "clear_source_ticket", None),
    ("discovered_during", "discovered_during", "clear_discovered_during", None),
    ("dispatch_reason", "dispatch_reason", "clear_dispatch_reason", ""),
)
_TICKET_REF_FIELDS = ("source_ticket", "discovered_during")


def _check_ticket_ref(field: str, value: str) -> Optional[str]:
    """值須為 Ticket ID 且指向存在的票；不合法回傳錯誤訊息。"""
    match = TICKET_ID_RE.match(value)
    if not match or not load_ticket(match.group(1), value):
        return f"[Error] {field} 指向的 Ticket 不存在：{value}"
    return None


def _collect_changes(args: argparse.Namespace) -> Tuple[Dict[str, object], Optional[str]]:
    """彙整並驗證要寫入的欄位；回傳 (變更, 錯誤訊息)。"""
    changes: Dict[str, object] = {}
    for field, set_attr, clear_attr, cleared in _LINEAGE_FIELDS:
        value = getattr(args, set_attr, None)
        clear = bool(getattr(args, clear_attr, False))
        clear_flag = "--" + clear_attr.replace("_", "-")
        if clear and value is not None:
            return {}, f"[Error] {field}：設定旗標與 {clear_flag} 互斥"
        if clear:
            changes[field] = cleared
        elif value is not None:
            value = value.strip()
            if not value:
                return {}, f"[Error] {field} 不可為空字串（要清除請用 {clear_flag}）"
            if field in _TICKET_REF_FIELDS:
                error = _check_ticket_ref(field, value)
                if error:
                    return {}, error
            changes[field] = value
    if not changes:
        return {}, (
            "[Error] 至少需指定一個欄位旗標"
            "（--source-ticket／--discovered-during／--dispatch-reason 或其 --clear-*）"
        )
    return changes, None


def execute_set_lineage(args: argparse.Namespace, version: str) -> int:
    """設定或清除 source_ticket／discovered_during／dispatch_reason。"""
    ticket_id = args.ticket_id
    changes, error = _collect_changes(args)
    if error:
        print(error)
        return 1

    lock_target = Path(get_ticket_path(version, ticket_id))
    with file_lock(lock_target):
        ticket, load_error = load_and_validate_ticket(version, ticket_id)
        if load_error:
            return 1

        ticket.update(changes)
        ticket_path = resolve_ticket_path(ticket, version, ticket_id)
        save_ticket(ticket, ticket_path)

        commit_failed = git_utils.commit_ticket_md_reporting(
            "set-lineage", str(ticket_path), ticket_id, ",".join(changes),
            operation="set-lineage",
        )

    print(f"[OK] {ticket_id} 已更新：")
    for field, value in changes.items():
        print(f"   {field}: {value!r}")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0
