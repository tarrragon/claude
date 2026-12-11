"""
migrate 對帶 scope_blocker 的票拒絕搬移（3.7.0-W1-029）

Why: scope_blocker 標記凍結範圍內的必要票；被搬出版本後發版檢查看不到缺口。
E2：含帶 scope_blocker 的正向對照票（應被擋）與無標記的對照票（應放行）。
"""

from pathlib import Path

import pytest
import yaml

from ticket_system.commands.migrate import _batch_migrate, _migrate_single_ticket

SRC = "0.20.0-W3-001"
FREE = "0.20.0-W3-002"
REASON = "凍結範圍必要票"
TARGET = "0.21.0"


def _target_dir(tickets_dir: Path) -> Path:
    return tickets_dir.parents[2] / "v0.21" / "v0.21.0" / "tickets"


def _write(tickets_dir: Path, ticket_id: str, blocker: str = "") -> Path:
    tickets_dir.mkdir(parents=True, exist_ok=True)
    path = tickets_dir / f"{ticket_id}.md"
    lines = ["---", f"id: {ticket_id}", "title: T", "type: IMP", "status: pending"]
    if blocker:
        lines.append(f"scope_blocker: {blocker}")
    lines += ["---", "", "# Body"]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path, monkeypatch):
    tickets_dir = tmp_path / "docs" / "work-logs" / "v0" / "v0.20" / "v0.20.0" / "tickets"
    tickets_dir.mkdir(parents=True)

    import ticket_system.commands.migrate as migrate_mod
    import ticket_system.lib.paths as paths_mod
    import ticket_system.lib.version as version_mod

    monkeypatch.setattr(migrate_mod, "get_ticket_state_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(version_mod, "get_ticket_state_root", lambda: tmp_path)
    (tmp_path / "docs" / "todolist.yaml").write_text(
        yaml.dump({"versions": [{"version": "0.20.0", "status": "active"},
                                {"version": TARGET, "status": "planned"}]}),
        encoding="utf-8")
    return tickets_dir


def test_single_blocked_ticket_refused(project, capsys):
    path = _write(project, SRC, REASON)
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False)
    out = capsys.readouterr().out
    assert rc != 0
    assert path.exists()
    assert SRC in out and REASON in out


def test_single_unblocked_control_moves(project):
    _write(project, FREE)
    rc = _migrate_single_ticket("0.20.0", FREE, TARGET, backup=False)
    assert rc == 0
    assert (_target_dir(project) / f"{FREE}.md").exists()


def test_dry_run_lists_blocked(project, capsys):
    _write(project, SRC, REASON)
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, dry_run=True, backup=False)
    out = capsys.readouterr().out
    assert rc != 0
    assert SRC in out and REASON in out


def test_flag_allows_move(project):
    _write(project, SRC, REASON)
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False,
                                allow_scope_blocker=True)
    assert rc == 0
    assert (_target_dir(project) / f"{SRC}.md").exists()


def test_batch_refuses_blocked_moves_others(project, tmp_path, capsys):
    blocked = _write(project, SRC, REASON)
    _write(project, FREE)
    config = tmp_path / "m.yaml"
    config.write_text(yaml.dump({"migrations": [
        {"source": SRC, "target_version": TARGET},
        {"source": FREE, "target_version": TARGET},
    ]}), encoding="utf-8")
    rc = _batch_migrate("0.20.0", str(config), backup=False)
    out = capsys.readouterr().out
    assert rc != 0
    assert blocked.exists()
    assert REASON in out
    assert (_target_dir(project) / f"{FREE}.md").exists()
