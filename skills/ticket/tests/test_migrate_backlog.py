"""
migrate 搬入、搬出 backlog（3.9.0-W1-001.4 B2）：票號不變，version 欄位在 backlog 與版本間切換。
"""

from pathlib import Path

import pytest
import yaml

from ticket_system.commands.migrate import _migrate_single_ticket
from ticket_system.lib.parser import parse_frontmatter

SRC = "0.20.0-W3-001"
CHILD = "0.20.0-W3-001.1"
DONE_CHILD = "0.20.0-W3-001.2"
TARGET = "0.21.0"


def _version_dir(root: Path, version: str) -> Path:
    if version == "backlog":
        return root / "docs" / "work-logs" / "backlog" / "tickets"
    major, minor, _ = version.split(".")
    return root / "docs" / "work-logs" / f"v{major}" / f"v{major}.{minor}" / f"v{version}" / "tickets"


def _write(root: Path, ticket_id: str, version: str = "0.20.0", **fields) -> Path:
    directory = _version_dir(root, version)
    directory.mkdir(parents=True, exist_ok=True)
    data = {"id": ticket_id, "title": "T", "type": "IMP", "status": "pending",
            "version": version, **fields}
    path = directory / f"{ticket_id}.md"
    path.write_text("---\n" + yaml.dump(data, allow_unicode=True) + "---\n\n# Body\n",
                    encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return parse_frontmatter(path.read_text(encoding="utf-8"))[0]


@pytest.fixture
def root(tmp_path, monkeypatch):
    import ticket_system.commands.migrate as migrate_mod
    import ticket_system.lib.paths as paths_mod
    import ticket_system.lib.version as version_mod

    monkeypatch.setattr(migrate_mod, "get_ticket_state_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(version_mod, "get_ticket_state_root", lambda: tmp_path)
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "todolist.yaml").write_text(
        yaml.dump({"versions": [{"version": "0.20.0", "status": "active"},
                                {"version": TARGET, "status": "planned"}]}),
        encoding="utf-8")
    return tmp_path


def test_move_into_backlog_keeps_id_and_sets_version(root):
    src = _write(root, SRC, parent_id="0.20.0-W3-000")
    assert _migrate_single_ticket("0.20.0", SRC, "backlog", backup=False) == 0
    moved = _version_dir(root, "backlog") / f"{SRC}.md"
    assert moved.exists() and not src.exists()
    data = _read(moved)
    assert data["id"] == SRC and data["version"] == "backlog"
    assert data["parent_id"] == "0.20.0-W3-000"
    assert not (root / "docs" / "work-logs" / "vbacklog").exists()


def test_move_out_of_backlog_to_version(root):
    backlog_file = _write(root, SRC, version="backlog")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    moved = _version_dir(root, TARGET) / f"{SRC}.md"
    assert moved.exists() and not backlog_file.exists()
    data = _read(moved)
    assert data["id"] == SRC and data["version"] == TARGET


def test_move_out_of_backlog_carries_subtree_and_keeps_terminal_child(root):
    _write(root, SRC, version="backlog", children=[CHILD, DONE_CHILD])
    _write(root, CHILD, version="backlog", parent_id=SRC)
    done = _write(root, DONE_CHILD, version="backlog", parent_id=SRC, status="completed")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    dest = _version_dir(root, TARGET)
    assert _read(dest / f"{SRC}.md")["version"] == TARGET
    assert _read(dest / f"{CHILD}.md")["version"] == TARGET
    assert done.exists() and _read(done)["version"] == "backlog"


def test_move_into_backlog_carries_subtree(root):
    _write(root, SRC)
    _write(root, CHILD, parent_id=SRC)
    assert _migrate_single_ticket("0.20.0", SRC, "backlog", backup=False) == 0
    backlog = _version_dir(root, "backlog")
    assert _read(backlog / f"{SRC}.md")["version"] == "backlog"
    assert _read(backlog / f"{CHILD}.md")["version"] == "backlog"


def test_already_in_backlog_is_noop(root, capsys):
    path = _write(root, SRC, version="backlog")
    assert _migrate_single_ticket("0.20.0", SRC, "backlog", backup=False) == 0
    assert path.exists()
    assert "無需搬移" in capsys.readouterr().out


def test_unregistered_version_still_rejected(root, capsys):
    src = _write(root, SRC)
    assert _migrate_single_ticket("0.20.0", SRC, "9.9.9", backup=False) != 0
    assert src.exists()


def test_malformed_target_still_rejected(root):
    src = _write(root, SRC)
    assert _migrate_single_ticket("0.20.0", SRC, "backlogs", backup=False) != 0
    assert _migrate_single_ticket("0.20.0", SRC, "Backlog", backup=False) != 0
    assert src.exists()


def test_destination_collision_in_backlog_rejected(root):
    src = _write(root, SRC)
    child = _write(root, CHILD, parent_id=SRC)
    squatter = _write(root, CHILD, version="backlog", title="squatter")
    assert _migrate_single_ticket("0.20.0", SRC, "backlog", backup=False) != 0
    assert src.exists() and child.exists() and _read(squatter)["title"] == "squatter"
    assert not (_version_dir(root, "backlog") / f"{SRC}.md").exists()
