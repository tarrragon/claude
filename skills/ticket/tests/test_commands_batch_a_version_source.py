"""3.9.0-W1-001.1.2 — commands 批 A：載入「另一張已知票號的票」時，版本取自單一取值函式。

fixture：被引用票的 version 欄位（HOME）與 ID 前綴（BIRTH）不同，
extract_version_from_ticket_id 回傳欄位值；舊行為（沿用當前票的 version）會載入錯版本。
"""

from __future__ import annotations

import pytest

from ticket_system.commands import create, handoff, lifecycle

BIRTH = "1.0.0"
HOME = "2.0.0"
CURRENT = "3.0.0"


def _recording_loader(calls):
    def _load(version, ticket_id):
        calls.append((version, ticket_id))
        return {"id": ticket_id, "status": "pending", "children": [], "type": "IMP"}

    return _load


def _field_version(ticket_id):
    """模擬單一取值函式：票檔 version 欄位優先於 ID 前綴。"""
    return HOME if ticket_id.startswith(BIRTH) else None


@pytest.fixture
def calls(monkeypatch):
    recorded = []
    for module in (handoff, lifecycle, create):
        monkeypatch.setattr(module, "load_ticket", _recording_loader(recorded))
        monkeypatch.setattr(module, "extract_version_from_ticket_id", _field_version)
    return recorded


def test_handoff_child_uses_field_version(calls):
    handoff._print_string_child(f"{BIRTH}-W1-002", CURRENT)
    assert calls == [(HOME, f"{BIRTH}-W1-002")]


def test_handoff_sibling_uses_field_version(calls):
    handoff._print_string_sibling(f"{CURRENT}-W1-001", f"{BIRTH}-W1-003", CURRENT)
    assert calls == [(HOME, f"{BIRTH}-W1-003")]


def test_handoff_parent_uses_field_version(calls):
    handoff._print_to_sibling_options(
        f"{CURRENT}-W1-001.1", {"parent": f"{BIRTH}-W1-001"}, CURRENT
    )
    assert calls[0] == (HOME, f"{BIRTH}-W1-001")


def test_lifecycle_source_ticket_uses_field_version(calls):
    ticket = {"type": "IMP", "source_ticket": f"{BIRTH}-W1-005"}
    lifecycle._print_source_ana_complete_hint(ticket, CURRENT)
    assert calls[0] == (HOME, f"{BIRTH}-W1-005")


def test_unprefixed_fallback_keeps_caller_version(calls):
    """對照組：取值函式查無時退回呼叫端版本（E1 的另一邊）。"""
    handoff._print_string_child(f"{CURRENT}-W1-002", CURRENT)
    assert calls == [(CURRENT, f"{CURRENT}-W1-002")]
