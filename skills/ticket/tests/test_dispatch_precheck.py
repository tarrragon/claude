"""dispatch 前置檢查結構化清單測試（3.10.0-W1-592.1）。

鎖定 EXPECTED_IDS 的穩定 id（對外契約）、`exit_code_for` 語意、collect 函式不印出。
3.10.0-W1-592.4：validate 規則 1、2、4a 未過為 info，規則 3 已移除。
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from ticket_system.commands import track_dispatch_readiness as rd
from ticket_system.commands import track_dispatch_validate as vd
from ticket_system.commands.dispatch_precheck import collect_precheck_items
from ticket_system.commands.track_dispatch_readiness import collect_readiness_items
from ticket_system.commands.track_dispatch_validate import collect_validate_items
from ticket_system.lib.dispatch_common import PrecheckItem, exit_code_for

EXPECTED_IDS = [
    "readiness.acceptance-count",
    "readiness.file-count",
    "readiness.context-bundle-tokens",
    "readiness.test-path",
    "readiness.where-path-exists",
    "readiness.acceptance-path-coverage",
    "readiness.write-declaration",
    "readiness.directory-declaration",
    "validate.context-bundle-present",
    "validate.context-bundle-length",
    "validate.acceptance-min-count",
    "validate.acceptance-placeholder",
    "validate.uc-alignment",
]

# 混合 pass / warn / fail 的票：測試路徑 warn、路徑涵蓋 fail、樣板 fail、Context Bundle 缺
_TICKET = {
    "id": "0.1.0-W1-001",
    "type": "IMP",
    "where": {"files": ["a.py::write", "nope/missing.py::write"]},
    "acceptance": ["[ ] 補測試 zzz.md", "[ ] {feature_name}"],
    "_body": "# no bundle\n",
}


@pytest.fixture
def items(tmp_path):
    (tmp_path / "a.py").write_text("x")
    with patch.object(rd, "get_project_root", return_value=tmp_path), patch.object(
        vd, "get_project_root", return_value=tmp_path
    ), patch.object(vd.subprocess, "run", side_effect=OSError("no doc")):
        yield {i.id: i for i in collect_precheck_items(_TICKET, _TICKET["_body"], tmp_path)}


def _expected_status(item_id, tmp_path):
    acc = _TICKET["acceptance"]
    wf = ["a.py", "nope/missing.py"]
    body = _TICKET["_body"]
    soft = lambda ok: "pass" if ok else "warn"  # noqa: E731
    hard = lambda ok: "pass" if ok else "fail"  # noqa: E731
    info = lambda ok: "pass" if ok else "info"  # noqa: E731
    table = {
        "readiness.acceptance-count": lambda: rd.check_responsibility_count(acc)[0],
        "readiness.file-count": lambda: rd.check_file_count(wf)[0],
        "readiness.context-bundle-tokens": lambda: rd.check_context_bundle_tokens(body)[0],
        "readiness.test-path": lambda: rd.check_acceptance_writeset_consistency(acc, wf)[0],
        "readiness.where-path-exists": lambda: rd.check_where_paths_existence(wf, acc, tmp_path)[0],
        "readiness.acceptance-path-coverage": lambda: rd.check_acceptance_path_coverage(acc, wf)[0],
        "readiness.write-declaration": lambda: rd.check_where_write_declaration(_TICKET, "0.1.0-W1-001")[0],
        "readiness.directory-declaration": lambda: rd.check_directory_declaration(_TICKET, tmp_path)[0],
        "validate.context-bundle-present": lambda: info(vd.check_section_present(body)[0]),
        "validate.context-bundle-length": lambda: info(vd.check_content_length(body)[0]),
        "validate.acceptance-min-count": lambda: info(vd.check_acceptance_count(acc)[0]),
        "validate.acceptance-placeholder": lambda: hard(vd.check_acceptance_placeholder(acc)[0]),
        "validate.uc-alignment": lambda: soft(vd.check_acceptance_uc_alignment("0.1.0-W1-001")[0]),
    }
    return table[item_id]()


def test_collect_readiness_items_returns_8(tmp_path):
    with patch.object(rd, "get_project_root", return_value=tmp_path):
        assert len(collect_readiness_items(_TICKET, _TICKET["_body"], tmp_path)) == 8


def test_collect_validate_items_returns_5(tmp_path):
    with patch.object(vd.subprocess, "run", side_effect=OSError("no doc")):
        assert len(collect_validate_items(_TICKET, _TICKET["_body"], tmp_path)) == 5


def test_ids_literal_values_and_order(tmp_path):
    with patch.object(vd.subprocess, "run", side_effect=OSError("no doc")):
        got = [i.id for i in collect_precheck_items(_TICKET, _TICKET["_body"], tmp_path)]
    assert got == EXPECTED_IDS


@pytest.mark.parametrize("item_id", EXPECTED_IDS)
def test_item_status_matches_existing_check(item_id, items, tmp_path):
    assert items[item_id].status == _expected_status(item_id, tmp_path)


def test_collect_writes_nothing_to_stdout(tmp_path, capsys):
    with patch.object(vd.subprocess, "run", side_effect=OSError("no doc")):
        collect_precheck_items(_TICKET, _TICKET["_body"], tmp_path)
    assert capsys.readouterr().out == ""


def test_rules_1_2_4a_unmet_status_is_info_literal(tmp_path):
    """規則 1、2、4a 未過各取字面 info（不由檢查函式推算，避免與實作同步漂移）。"""
    ticket = {
        "id": "0.1.0-W1-001",
        "where": {"files": []},
        "acceptance": ["[ ] only one"],
        "_body": "## Context Bundle\n\n短\n\n## Next\n",
    }
    no_cb_body = "# no bundle\n"
    with patch.object(vd.subprocess, "run", side_effect=OSError("no doc")):
        short = {i.id: i.status for i in collect_validate_items(ticket, ticket["_body"], tmp_path)}
        absent = {i.id: i.status for i in collect_validate_items(ticket, no_cb_body, tmp_path)}
    assert short["validate.context-bundle-present"] == "pass"
    assert short["validate.context-bundle-length"] == "info"
    assert short["validate.acceptance-min-count"] == "info"
    assert absent["validate.context-bundle-present"] == "info"
    assert absent["validate.context-bundle-length"] == "pass"


def test_uc_alignment_unmet_status_is_warn(tmp_path):
    with patch.object(vd, "check_acceptance_uc_alignment", return_value=(False, "drift")):
        got = {i.id: i for i in collect_validate_items(_TICKET, _TICKET["_body"], tmp_path)}
    assert got["validate.uc-alignment"].status == "warn"


def test_ticket_id_defaults_to_ticket_id_key(tmp_path):
    calls = []
    with patch.object(vd, "check_acceptance_uc_alignment", side_effect=lambda t: calls.append(t) or (True, "ok")):
        collect_validate_items(_TICKET, _TICKET["_body"], tmp_path)
        collect_validate_items(_TICKET, _TICKET["_body"], tmp_path, ticket_id="X-1")
    assert calls == ["0.1.0-W1-001", "X-1"]


def _mk(status):
    return PrecheckItem(id="x", status=status, label="l", message="m", details=[])


def test_exit_code_for_fail_returns_2():
    assert exit_code_for([_mk("pass"), _mk("warn"), _mk("fail")]) == 2


def test_exit_code_for_warn_without_fail_returns_1():
    assert exit_code_for([_mk("pass"), _mk("info"), _mk("warn")]) == 1


def test_exit_code_for_pass_and_info_returns_0():
    assert exit_code_for([_mk("pass"), _mk("info")]) == 0
