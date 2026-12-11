"""lib 批 A：已知票號取版本一律走 extract_version_from_ticket_id。

fixture 讓「票檔 version 欄位」與「呼叫端傳入 / 當前版本」不同：
以 patch 的 extract_version_from_ticket_id 模擬 version 欄位（ID 前綴為 3.9.0，
欄位為 3.10.0），load_ticket 記錄收到的版本。
"""

from unittest.mock import patch

from ticket_system.lib import acceptance_auditor as aa
from ticket_system.lib import chain_analyzer as ca
from ticket_system.lib import context_bundle_extractor as cbe

FIELD_VERSION = "3.10.0"
CALLER_VERSION = "9.9.9"
CHILD_ID = "3.9.0-W1-001.1"
PARENT_ID = "3.9.0-W1-001"


def _field_version(_ticket_id):
    return FIELD_VERSION


def _recorder(calls, status="completed"):
    def _load(version, ticket_id):
        calls.append((version, ticket_id))
        return {"id": ticket_id, "status": status, "children": [], "title": "t"}

    return _load


def test_auditor_children_loaded_with_own_id_version():
    calls = []
    with patch.object(aa, "extract_version_from_ticket_id", _field_version), patch.object(
        aa, "load_ticket", _recorder(calls)
    ):
        aa._check_children_recursive([CHILD_ID], CALLER_VERSION)
    assert calls == [(FIELD_VERSION, CHILD_ID)]


def test_auditor_run_audit_without_version_uses_ticket_own_version():
    calls = []
    with patch.object(aa, "extract_version_from_ticket_id", _field_version), patch.object(
        aa, "load_ticket", _recorder(calls)
    ), patch.object(aa, "resolve_version", return_value=CALLER_VERSION):
        try:
            aa.run_audit(CHILD_ID)
        except Exception:
            pass  # 只關心第一次 load 的版本
    assert calls and calls[0] == (FIELD_VERSION, CHILD_ID)


def test_chain_pending_children_loaded_with_own_id_version():
    calls = []
    with patch.object(ca, "extract_version_from_ticket_id", _field_version), patch.object(
        ca, "load_ticket", _recorder(calls)
    ):
        ca.ChainAnalyzer._has_pending_children([CHILD_ID], CALLER_VERSION)
    assert calls == [(FIELD_VERSION, CHILD_ID)]


def test_chain_sibling_status_loads_parent_and_siblings_with_own_version():
    calls = []

    def _load(version, ticket_id):
        calls.append((version, ticket_id))
        if ticket_id == PARENT_ID:
            return {"id": PARENT_ID, "children": ["3.9.0-W1-001.2"]}
        return {"id": ticket_id, "status": "completed"}

    ticket = {"id": CHILD_ID, "chain": {"parent": PARENT_ID}}
    with patch.object(ca, "extract_version_from_ticket_id", _field_version), patch.object(
        ca, "load_ticket", _load
    ):
        ca.ChainAnalyzer._get_sibling_status(ticket, CALLER_VERSION)
    assert calls == [(FIELD_VERSION, PARENT_ID), (FIELD_VERSION, "3.9.0-W1-001.2")]


def test_chain_recommendations_load_with_own_version():
    calls = []
    with patch.object(ca, "extract_version_from_ticket_id", _field_version), patch.object(
        ca, "load_ticket", _recorder(calls, status="pending")
    ):
        ca.ChainAnalyzer._get_to_child_recommendation(PARENT_ID, [CHILD_ID], CALLER_VERSION)
        ca.ChainAnalyzer._get_to_parent_recommendation(CHILD_ID, PARENT_ID, CALLER_VERSION)
    assert calls == [(FIELD_VERSION, CHILD_ID), (FIELD_VERSION, PARENT_ID)]


def test_context_bundle_target_loaded_with_own_id_version(tmp_path):
    calls = []

    def _load(version, ticket_id):
        calls.append(("load", version, ticket_id))
        return None

    def _path(version, ticket_id):
        calls.append(("path", version, ticket_id))
        return tmp_path / "t.md"

    with patch.object(cbe, "extract_version_from_ticket_id", _field_version), patch.object(
        cbe, "load_ticket", _load
    ), patch.object(cbe, "get_ticket_path", _path):
        cbe.extract_and_write_context_bundle(CALLER_VERSION, CHILD_ID)
    assert ("path", FIELD_VERSION, CHILD_ID) in calls
    assert ("load", FIELD_VERSION, CHILD_ID) in calls


def test_get_recommendation_to_child_unparsable_id_and_none_version_does_not_crash():
    """子票 ID 解析不出版本且呼叫端 version=None：不拋 AttributeError（001.1.8）。"""
    ticket = {"id": PARENT_ID, "children": ["W1-001"], "chain": {}}
    rec = ca.ChainAnalyzer.get_recommendation("to-child", ticket, None)
    assert rec.direction == "to-child"


def test_get_recommendation_to_child_parsable_id_still_loaded():
    """正向對照：版本可解析的子票照常載入。"""
    calls = []
    ticket = {"id": PARENT_ID, "children": [CHILD_ID], "chain": {}}
    with patch.object(ca, "load_ticket", _recorder(calls, status="pending")):
        ca.ChainAnalyzer.get_recommendation("to-child", ticket, None)
    assert calls == [("3.9.0", CHILD_ID)]
