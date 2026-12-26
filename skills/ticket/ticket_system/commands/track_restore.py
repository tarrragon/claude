"""
ticket track restore 子命令

提供兩條還原路徑：closed -> pending、completed -> in_progress。

背景：closed 為 STATUS_TRANSITIONS 定義的終態，release 與 claim 皆被
enum-gate 擋下（closed 合法出邊：無），ticket md 另有 read guard 使 PM
無法直接編輯——三條既有路徑同時封死。一個不可逆的操作配上會誤判的
判準，等於把判準的誤差率直接轉成永久損失。本命令補上這條缺口路徑，
且刻意設計為唯一可觸發 closed -> pending 的入口（`STATUS_TRANSITIONS`
只開放這一個出邊，不開放 in_progress/blocked，release/claim 因此仍被擋）。

completed -> in_progress 用於 complete 之後合併失敗或誤結案；claim 與
release 仍拒絕 completed 票，本命令是唯一入口。

設計要點：
- 必填 --reason，禁止靜默改狀態
- closed 票落地清除 close_reason / close_reason_note / closed_by /
  closed_at / completed_at 五個 close 相關欄位（completed_at 通常已是
  null，一併清除以防 close 前為 completed 轉 closed 的情境殘留舊值）
- completed 票只清除 completed_at，body 的 Completion Time 與 Review
  Status 改回待填值；工作日誌追加還原行，與票檔同一個提交；列出
  blockedBy 含本票的 pending／in_progress 票（只提示，不改狀態）
- 票面留下還原記錄：restored_at / restored_by / restore_reason 三個欄位

格式：
  ticket track restore <id> --reason <text> [--as <agent>] [--version <v>]
"""

if __name__ == "__main__":
    import sys
    print("[ERROR] 此檔案不支援直接執行，請使用 ticket track restore")
    sys.exit(1)


import argparse
import re
import sys as _sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from ticket_system.commands.lifecycle import _reverse_unblock_candidates
from ticket_system.constants import (
    STATUS_CLOSED,
    STATUS_COMPLETED,
    STATUS_IN_PROGRESS,
    STATUS_PENDING,
)
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.ticket_loader import (
    get_ticket_path,
    list_tickets,
    save_ticket,
)
from ticket_system.lib.ticket_ops import (
    load_and_validate_ticket,
    resolve_ticket_path,
)
from ticket_system.lib.worklog_appender import (
    _build_worklog_path,
    append_worklog_restore,
    worklog_append_spec,
)

_CLOSE_FIELDS_TO_CLEAR = (
    "close_reason",
    "close_reason_note",
    "closed_by",
    "closed_at",
    "completed_at",
)

# 原狀態 -> (還原後狀態, 要清除的 frontmatter 欄位)
_RESTORE_RULES = {
    STATUS_CLOSED: (STATUS_PENDING, _CLOSE_FIELDS_TO_CLEAR),
    STATUS_COMPLETED: (STATUS_IN_PROGRESS, ("completed_at",)),
}

# Completion Info 行首欄位 -> 還原後的待填值
_COMPLETION_BODY_RESETS = (
    ("Completion Time", "(pending)"),
    ("Review Status", "pending"),
)


def execute_restore(args: argparse.Namespace, version: str) -> int:
    """
    還原 closed 票為 pending，或 completed 票為 in_progress。

    其他狀態拒絕。--reason 必填，落地時清除結案欄位並在票面寫入還原記錄
    （何時、誰、為何），走 auto-commit 使 git log 可追溯（與 set-closed-by
    同保護等級）。
    """
    ticket_id = args.ticket_id
    reason = getattr(args, "reason", "") or ""
    as_agent = getattr(args, "as_agent", "") or ""

    if not reason.strip():
        print("[Error] --reason 必填，禁止靜默還原")
        return 1

    lock_target = Path(get_ticket_path(version, ticket_id))
    with file_lock(lock_target):
        ticket, load_error = load_and_validate_ticket(version, ticket_id)
        if load_error:
            return 1

        status = ticket.get("status", "")
        if status not in _RESTORE_RULES:
            print(
                f"[Error] restore 僅適用 status=closed 或 completed 的票，"
                f"{ticket_id} 現況為 {status!r}"
            )
            return 1

        cleared = _apply_restore(ticket, reason, as_agent)
        ticket_path = resolve_ticket_path(ticket, version, ticket_id)
        save_ticket(ticket, ticket_path)

        worklog_append = None
        if status == STATUS_COMPLETED:
            worklog_append = _append_restore_line(version, ticket_id, reason)

        from ticket_system.lib import git_utils
        commit_failed = git_utils.commit_ticket_md_reporting(
            "restore", str(ticket_path), ticket_id, "status", operation="restore",
            append_lines=worklog_append,
        )

    print(f"[OK] {ticket_id} 已從 {status} 還原為 {ticket['status']}")
    print(f"   還原時間: {ticket['restored_at']}")
    print(f"   還原者: {ticket['restored_by']}")
    print(f"   還原理由: {reason}")
    print(f"   已清除欄位: {', '.join(cleared)}")
    if status == STATUS_COMPLETED:
        _print_unblocked_dependents(ticket_id, version)
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _apply_restore(ticket: dict, reason: str, as_agent: str) -> list[str]:
    """依 ``_RESTORE_RULES`` 原地改寫票面，回傳實際清除的欄位。"""
    status = ticket["status"]
    new_status, fields = _RESTORE_RULES[status]
    cleared = [field for field in fields if field in ticket]
    for field in cleared:
        ticket.pop(field)
    if status == STATUS_COMPLETED:
        ticket["_body"] = _reset_completion_body(ticket.get("_body", ""))
    ticket["status"] = new_status
    ticket["restored_at"] = datetime.now().isoformat(timespec="seconds")
    ticket["restored_by"] = as_agent or "PM"
    ticket["restore_reason"] = reason
    return cleared


def _append_restore_line(version: str, ticket_id: str, reason: str) -> Optional[dict]:
    """寫工作日誌還原行，回傳提交用的 ``append_lines``；未寫入回 None。"""
    line = append_worklog_restore(version, ticket_id, reason)
    if not line:
        return None
    return {str(_build_worklog_path(version)): worklog_append_spec(line)}


def _reset_completion_body(body: str) -> str:
    """把行首的 Completion Time／Review Status 改回待填值。"""
    for label, placeholder in _COMPLETION_BODY_RESETS:
        body = re.sub(
            rf"^(\*\*{label}\*\*:)[^\n]*$",
            lambda m: f"{m.group(1)} {placeholder}",
            body,
            flags=re.MULTILINE,
        )
    return body


def _print_unblocked_dependents(ticket_id: str, version: str) -> None:
    """列出 blockedBy 含本票且仍可執行的票；掃描範圍同 complete 的反向解鎖。

    只是提示：掃描失敗寫 stderr，不影響已落地的還原。
    """
    try:
        ticket_map = {t.get("id"): t for t in list_tickets(version)}
        dependents = [
            (tid, t)
            for _, tid, t in _reverse_unblock_candidates(version, ticket_map)
            if tid != ticket_id
            and t.get("status") in (STATUS_PENDING, STATUS_IN_PROGRESS)
            and ticket_id in (t.get("blockedBy") or [])
        ]
    except Exception as exc:  # noqa: BLE001 — 提示性掃描不阻擋還原
        _sys.stderr.write(
            f"[WARNING] 無法掃描 blockedBy 含 {ticket_id} 的票，請自行確認：{exc}\n"
        )
        return

    if not dependents:
        return
    print("[WARNING] 這些票因本票結案而解鎖，請確認是否繼續：")
    for tid, t in dependents:
        print(f"   - {tid}（{t.get('status')}）{t.get('title', '')}")
