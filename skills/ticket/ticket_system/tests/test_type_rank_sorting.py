"""Tests for track_runqueue.py 的 list 輸出：priority 優先於 type，並顯示 type 標籤。"""

from __future__ import annotations

from typing import Dict, Optional

from ticket_system.commands import track_runqueue


def _mk(tid: str, priority: str = "P2", ticket_type: Optional[str] = "IMP") -> Dict:
    return {
        "id": tid,
        "status": "pending",
        "blockedBy": [],
        "priority": priority,
        "type": ticket_type,
        "title": f"title-{tid}",
    }


def test_render_list_different_priority_priority_still_first():
    tickets = [
        _mk("imp-p0", priority="P0", ticket_type="IMP"),
        _mk("ana-p2", priority="P2", ticket_type="ANA"),
    ]
    out = track_runqueue._render_list(tickets, top=None, wave=None)
    assert out.index("imp-p0") < out.index("ana-p2")


def test_render_list_includes_type_tag():
    tickets = [_mk("ana-1", priority="P1", ticket_type="ANA")]
    out = track_runqueue._render_list(tickets, top=None, wave=None)
    assert "[P1|ANA]" in out
