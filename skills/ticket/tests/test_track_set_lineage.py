"""ticket track set-lineage 測試（source_ticket／discovered_during／dispatch_reason）。

E1：同一票設定前後欄位不同、清除後回空值。
E2：指向不存在票的值被拒且不寫入（正向對照：同形輸入指向存在票則通過）。
"""

import argparse

import yaml

from ticket_system.commands.track_set_lineage import execute_set_lineage

VERSION = "9.9.9"


def _create_ticket(tmp_path, ticket_id, **extra):
    d = tmp_path / "docs/work-logs/v9/v9.9/v9.9.9/tickets"
    d.mkdir(parents=True, exist_ok=True)
    fm = {
        "id": ticket_id, "title": "T", "type": "IMP", "status": "pending",
        "version": VERSION, "wave": 1, "priority": "P2", "what": "w",
    }
    fm.update(extra)
    p = d / f"{ticket_id}.md"
    p.write_text(
        "---\n" + yaml.dump(fm, allow_unicode=True) + "---\n\n# Execution Log\n",
        encoding="utf-8",
    )
    return p


def _args(ticket_id, **kw):
    base = dict(
        ticket_id=ticket_id, version=VERSION,
        source_ticket=None, clear_source_ticket=False,
        discovered_during=None, clear_discovered_during=False,
        dispatch_reason=None, clear_dispatch_reason=False,
    )
    base.update(kw)
    return argparse.Namespace(**base)


def _fm(path):
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])


def _env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))


def test_set_all_three_fields(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    p = _create_ticket(tmp_path, "9.9.9-W1-001")
    _create_ticket(tmp_path, "9.9.9-W1-002")
    rc = execute_set_lineage(
        _args("9.9.9-W1-001", source_ticket="9.9.9-W1-002",
              discovered_during="9.9.9-W1-002", dispatch_reason="補派"),
        VERSION,
    )
    assert rc == 0
    fm = _fm(p)
    assert fm["source_ticket"] == "9.9.9-W1-002"
    assert fm["discovered_during"] == "9.9.9-W1-002"
    assert fm["dispatch_reason"] == "補派"


def test_clear_each_field(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    p = _create_ticket(
        tmp_path, "9.9.9-W1-001", source_ticket="9.9.9-W1-002",
        discovered_during="9.9.9-W1-002", dispatch_reason="x",
    )
    rc = execute_set_lineage(
        _args("9.9.9-W1-001", clear_source_ticket=True,
              clear_discovered_during=True, clear_dispatch_reason=True),
        VERSION,
    )
    assert rc == 0
    fm = _fm(p)
    assert fm["source_ticket"] is None
    assert fm["discovered_during"] is None
    assert fm["dispatch_reason"] == ""


def test_nonexistent_target_rejected_with_positive_control(tmp_path, monkeypatch):
    """E2：不存在的票被拒且不寫入；同形輸入指向存在票則通過。"""
    _env(tmp_path, monkeypatch)
    p = _create_ticket(tmp_path, "9.9.9-W1-001")
    _create_ticket(tmp_path, "9.9.9-W1-002")
    for flag in ("source_ticket", "discovered_during"):
        rc = execute_set_lineage(_args("9.9.9-W1-001", **{flag: "9.9.9-W1-999"}), VERSION)
        assert rc == 1
        assert _fm(p).get(flag) is None
        rc = execute_set_lineage(_args("9.9.9-W1-001", **{flag: "9.9.9-W1-002"}), VERSION)
        assert rc == 0
        assert _fm(p)[flag] == "9.9.9-W1-002"


def test_no_flag_and_conflicting_flags_rejected(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    p = _create_ticket(tmp_path, "9.9.9-W1-001")
    assert execute_set_lineage(_args("9.9.9-W1-001"), VERSION) == 1
    assert execute_set_lineage(
        _args("9.9.9-W1-001", dispatch_reason="a", clear_dispatch_reason=True), VERSION
    ) == 1
    assert execute_set_lineage(_args("9.9.9-W1-001", dispatch_reason="  "), VERSION) == 1
    assert _fm(p).get("dispatch_reason") in (None, "")
