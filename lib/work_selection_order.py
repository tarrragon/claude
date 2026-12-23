"""選票排序（acceptance-gate hook 與 ticket CLI 共用）。

判準正本：`.claude/pm-rules/work-selection-priority.md`〈選票〉。
只用標準函式庫、不做 I/O；票面資料由呼叫端提供。
"""

import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Set, Tuple

# 提示最多列出的票數
DISPLAY_LIMIT = 5

_DONE_STATUSES = ("completed", "closed")
_PRIORITY_RE = re.compile(r"^P([0-3])$")
_UNKNOWN_PRIORITY_RANK = 4

Ticket = Mapping[str, Any]


def order_candidates(
    candidates: Iterable[str],
    tickets: Mapping[str, Ticket],
    resolve: Optional[Callable[[str], Optional[Ticket]]] = None,
    treat_done: Iterable[str] = (),
) -> List[str]:
    """排除仍有未完成前置的候選票，其餘依 order_all 的排序鍵排序。

    Args:
        candidates: 候選票 ID
        tickets: 同版本的 ID -> 票面
        resolve: 查版本外的 blocker；查不到的 blocker 視為未完成
        treat_done: 視為已完成的票 ID（complete 前觸發的呼叫端傳入本票）
    """
    done_ids = set(treat_done)

    def is_done(ticket_id: str) -> bool:
        if ticket_id in done_ids:
            return True
        ticket = tickets.get(ticket_id)
        if ticket is None and resolve is not None:
            ticket = resolve(ticket_id)
        return bool(ticket) and ticket.get("status") in _DONE_STATUSES

    eligible = [
        cid for cid in candidates
        if all(is_done(b) for b in _blockers(tickets.get(cid) or {}))
    ]
    return order_all(eligible, tickets, treat_done=done_ids)


def order_all(
    candidates: Iterable[str],
    tickets: Mapping[str, Ticket],
    treat_done: Iterable[str] = (),
) -> List[str]:
    """依選票判準排序全部候選票，不排除仍有未完成前置的票。

    排序鍵依序為：priority 為 P0、scope_blocker 非空、priority、
    擋住的未完成票數（多者先）、票號。

    Args:
        candidates: 候選票 ID
        tickets: ID -> 票面；擋住的票數只計入這份資料內的票
        treat_done: 視為已完成的票 ID
    """
    dependents = _unfinished_dependents(tickets, set(treat_done))

    def sort_key(ticket_id: str) -> Tuple:
        ticket = tickets.get(ticket_id) or {}
        rank = _priority_rank(ticket.get("priority"))
        return (
            rank != 0,
            not _has_scope_blocker(ticket),
            rank,
            -_count_blocked(ticket_id, dependents),
            _natural_key(ticket_id),
        )

    return sorted(candidates, key=sort_key)


def _blockers(ticket: Ticket) -> List[str]:
    value = ticket.get("blockedBy") or []
    if isinstance(value, str):
        value = value.split(",")
    return [str(item).strip() for item in value if str(item).strip()]


def _has_scope_blocker(ticket: Ticket) -> bool:
    value = ticket.get("scope_blocker")
    return bool(value) and str(value).strip().lower() not in ("", "null")


def _priority_rank(priority: Any) -> int:
    match = _PRIORITY_RE.match(str(priority or "").strip().upper())
    return int(match.group(1)) if match else _UNKNOWN_PRIORITY_RANK


def _unfinished_dependents(
    tickets: Mapping[str, Ticket], done_ids: Set[str]
) -> Dict[str, List[str]]:
    """blocker ID -> 直接被它擋住的未完成票。"""
    dependents: Dict[str, List[str]] = {}
    for ticket_id, ticket in tickets.items():
        if ticket_id in done_ids or ticket.get("status") in _DONE_STATUSES:
            continue
        for blocker in _blockers(ticket):
            dependents.setdefault(blocker, []).append(ticket_id)
    return dependents


def _count_blocked(ticket_id: str, dependents: Mapping[str, List[str]]) -> int:
    """直接與間接被擋的票數；每張只算一次，成環時不重複走訪。"""
    seen: Set[str] = {ticket_id}
    stack = [ticket_id]
    while stack:
        for child in dependents.get(stack.pop(), []):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return len(seen) - 1


def _natural_key(ticket_id: str) -> List[Tuple[int, Any]]:
    """讓 003.2 排在 003.10 之前。"""
    return [
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"(\d+)", ticket_id)
        if part
    ]
