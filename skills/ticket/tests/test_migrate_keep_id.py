"""
migrate 不發新 ID：只改 version 欄位並搬檔（3.9.0-W1-001.3）

對照 migrate 前後的票 ID、version、檔案位置、previous_ids、parent/children，含子樹；
傳入完整票號作為目標時報錯（舊介面不猜測意圖）。
"""

from pathlib import Path

import pytest
import yaml

from ticket_system.commands.migrate import _batch_migrate, _migrate_single_ticket
from ticket_system.lib.parser import parse_frontmatter

SRC = "0.20.0-W3-001"
CHILD = "0.20.0-W3-001.1"
GRANDCHILD = "0.20.0-W3-001.1.1"
DONE_CHILD = "0.20.0-W3-001.2"
OTHER = "0.20.0-W3-009"
TARGET = "0.21.0"


def _dir(root: Path, version: str) -> Path:
    major, minor, _ = version.split(".")
    return root / "docs" / "work-logs" / f"v{major}" / f"v{major}.{minor}" / f"v{version}" / "tickets"


def _write(root: Path, ticket_id: str, **fields) -> Path:
    version = fields.pop("version", "0.20.0")
    tickets_dir = _dir(root, version)
    tickets_dir.mkdir(parents=True, exist_ok=True)
    data = {"id": ticket_id, "title": "T", "type": "IMP", "status": "pending",
            "version": version}
    data.update(fields)
    path = tickets_dir / f"{ticket_id}.md"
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


def test_single_keeps_id_and_changes_only_version_and_location(root):
    src = _write(root, SRC, previous_ids=["0.19.0-W1-001"], parent_id="0.20.0-W3-000",
                 children=[], wave=3)
    before = _read(src)
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False)
    assert rc == 0
    moved = _dir(root, TARGET) / f"{SRC}.md"
    assert moved.exists() and not src.exists()
    after = _read(moved)
    assert after["id"] == SRC
    assert after["version"] == TARGET and before["version"] == "0.20.0"
    assert after["previous_ids"] == ["0.19.0-W1-001"]
    assert after["parent_id"] == before["parent_id"]
    assert after["children"] == before["children"]
    assert after["wave"] == before["wave"]


def test_previous_ids_not_created_when_absent(root):
    _write(root, SRC)
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    assert "previous_ids" not in _read(_dir(root, TARGET) / f"{SRC}.md")


def test_referrers_not_rewritten(root):
    _write(root, SRC)
    other = _write(root, OTHER, relatedTo=[SRC], blockedBy=[SRC])
    before = other.read_text(encoding="utf-8")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    assert other.read_text(encoding="utf-8") == before


def test_subtree_moves_with_ids_and_links_unchanged(root):
    _write(root, SRC, children=[CHILD, DONE_CHILD])
    _write(root, CHILD, parent_id=SRC, children=[GRANDCHILD])
    _write(root, GRANDCHILD, parent_id=CHILD)
    done = _write(root, DONE_CHILD, parent_id=SRC, status="completed")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    dest = _dir(root, TARGET)
    for tid, parent in ((SRC, None), (CHILD, SRC), (GRANDCHILD, CHILD)):
        data = _read(dest / f"{tid}.md")
        assert data["id"] == tid and data["version"] == TARGET
        assert data.get("parent_id") == parent
    assert _read(dest / f"{SRC}.md")["children"] == [CHILD, DONE_CHILD]
    assert _read(dest / f"{CHILD}.md")["children"] == [GRANDCHILD]
    # 終態子孫維持原版本與位置（既有語意）
    assert done.exists() and _read(done)["version"] == "0.20.0"


def test_pending_under_completed_child_stays_with_its_parent(root):
    _write(root, SRC)
    kept = _write(root, CHILD, parent_id=SRC, status="completed")
    grand = _write(root, GRANDCHILD, parent_id=CHILD)
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    assert kept.exists() and grand.exists()
    assert _read(grand)["version"] == "0.20.0"
    assert (_dir(root, TARGET) / f"{SRC}.md").exists()


def test_existing_destination_file_rejects_whole_subtree_without_writes(root, capsys):
    src = _write(root, SRC)
    child = _write(root, CHILD, parent_id=SRC)
    squatter = _write(root, SRC, version=TARGET, title="squatter")  # 目標目錄已有同 ID 檔
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False)
    assert rc != 0
    assert src.exists() and child.exists()
    assert _read(squatter)["title"] == "squatter"
    assert not (_dir(root, TARGET) / f"{CHILD}.md").exists()
    assert str(squatter) in capsys.readouterr().out


def test_dry_run_changes_nothing(root, capsys):
    src = _write(root, SRC)
    before = src.read_text(encoding="utf-8")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, dry_run=True, backup=False) == 0
    assert src.read_text(encoding="utf-8") == before
    assert not (_dir(root, TARGET) / f"{SRC}.md").exists()
    assert TARGET in capsys.readouterr().out


def test_full_ticket_id_as_target_errors_and_touches_nothing(root, capsys):
    src = _write(root, SRC)
    before = src.read_text(encoding="utf-8")
    rc = _migrate_single_ticket("0.20.0", SRC, "0.21.0-W1-001", backup=False)
    out = capsys.readouterr().out
    assert rc != 0
    assert "target_version" in out
    assert src.read_text(encoding="utf-8") == before
    assert not (_dir(root, TARGET) / "0.21.0-W1-001.md").exists()


def test_unregistered_target_version_refused(root):
    src = _write(root, SRC)
    assert _migrate_single_ticket("0.20.0", SRC, "9.9.9", backup=False) != 0
    assert src.exists()


def test_batch_new_format_moves_and_legacy_format_errors(root, tmp_path, capsys):
    a = _write(root, SRC)
    b = _write(root, OTHER)
    config = tmp_path / "m.yaml"
    config.write_text(yaml.dump({"migrations": [
        {"source": SRC, "target_version": TARGET},
        {"from": OTHER, "to": "0.21.0-W9-009"},
    ]}), encoding="utf-8")
    rc = _batch_migrate("0.20.0", str(config), backup=False)
    out = capsys.readouterr().out
    assert rc != 0
    assert (_dir(root, TARGET) / f"{SRC}.md").exists() and not a.exists()
    assert b.exists() and "target_version" in out
    assert not (_dir(root, TARGET) / "0.21.0-W9-009.md").exists()


def test_concurrent_update_between_load_and_write_is_kept(root, monkeypatch):
    """migrate 載入後、寫入前，他方更新來源票 children；更新須在搬移後仍在。"""
    import ticket_system.commands.migrate as migrate_mod

    src = _write(root, SRC, children=[])
    real_preflight = migrate_mod._preflight

    def preflight_then_concurrent_write(members, target_version):
        failures = real_preflight(members, target_version)
        data = _read(src)
        data["children"] = [CHILD]
        body = src.read_text(encoding="utf-8").split("---\n", 2)[2]
        src.write_text("---\n" + yaml.dump(data, allow_unicode=True) + "---\n" + body,
                       encoding="utf-8")
        return failures

    monkeypatch.setattr(migrate_mod, "_preflight", preflight_then_concurrent_write)
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    assert _read(_dir(root, TARGET) / f"{SRC}.md")["children"] == [CHILD]


def test_source_vanished_inside_lock_aborts_without_stale_copy(root, monkeypatch, capsys):
    """另一個 migrate 先搬走來源：鎖內讀不到來源時中止，不得以舊快照在目標寫出新檔。"""
    import contextlib

    import ticket_system.commands.migrate as migrate_mod

    src = _write(root, SRC)

    @contextlib.contextmanager
    def lock_after_rival_moved_it(path):
        path.unlink()
        yield

    monkeypatch.setattr(migrate_mod, "file_lock", lock_after_rival_moved_it)
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False)
    assert rc == 1
    assert not src.exists()
    assert not (_dir(root, TARGET) / f"{SRC}.md").exists()
    assert SRC in capsys.readouterr().out


def test_destination_appearing_inside_lock_aborts(root, monkeypatch):
    import contextlib

    import ticket_system.commands.migrate as migrate_mod

    src = _write(root, SRC)
    dest_dir = _dir(root, TARGET)

    @contextlib.contextmanager
    def lock_after_rival_wrote_dest(path):
        _write(root, SRC, version=TARGET, title="rival")
        yield

    monkeypatch.setattr(migrate_mod, "file_lock", lock_after_rival_wrote_dest)
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 1
    assert src.exists()
    assert _read(dest_dir / f"{SRC}.md")["title"] == "rival"


def test_noop_flags_warn_only_when_passed_and_result_identical(root, capsys):
    import argparse

    import ticket_system.commands.migrate as migrate_mod

    def run(ticket_id: str, flags: dict):
        _write(root, ticket_id, title="same")
        args = argparse.Namespace(version="0.20.0", config=None, source_id=ticket_id,
                                  target_version=TARGET, dry_run=False, no_backup=True,
                                  allow_scope_blocker=False, reserve_id=None,
                                  force_overwrite=False)
        for key, value in flags.items():
            setattr(args, key, value)
        rc = migrate_mod.execute(args)
        data = _read(_dir(root, TARGET) / f"{ticket_id}.md")
        return rc, capsys.readouterr().err, data

    rc_a, err_a, data_a = run(SRC, {})
    rc_b, err_b, data_b = run(OTHER, {"reserve_id": ["0.21.0-W1-001"],
                                      "force_overwrite": True})
    assert rc_a == rc_b == 0
    assert "已無作用" not in err_a
    assert "--reserve-id 已無作用" in err_b and "--force-overwrite 已無作用" in err_b
    assert {**data_a, "id": None} == {**data_b, "id": None}


def test_midway_write_failure_lists_written_files(root, monkeypatch, capsys):
    import ticket_system.commands.migrate as migrate_mod

    _write(root, SRC)
    _write(root, CHILD, parent_id=SRC)
    real_save = migrate_mod.save_ticket
    calls = []

    def flaky_save(ticket, path):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("disk full")
        return real_save(ticket, path)

    monkeypatch.setattr(migrate_mod, "save_ticket", flaky_save)
    rc = _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False)
    out = capsys.readouterr().out
    assert rc == 1
    assert "disk full" in out
    assert str(_dir(root, TARGET) / f"{SRC}.md") in out
    assert str(_dir(root, TARGET) / f"{CHILD}.md") not in out


def test_parent_moves_alone_when_all_descendants_terminal(root):
    _write(root, SRC)
    kept1 = _write(root, CHILD, parent_id=SRC, status="completed")
    kept2 = _write(root, DONE_CHILD, parent_id=SRC, status="closed")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    assert (_dir(root, TARGET) / f"{SRC}.md").exists()
    assert kept1.exists() and kept2.exists()
    assert _read(kept1)["version"] == _read(kept2)["version"] == "0.20.0"
    assert not (_dir(root, TARGET) / f"{CHILD}.md").exists()


# ---- 搬移 blocked 票時重算解鎖 ----

BLOCKER = "0.20.0-W3-007"
BLOCKER_2 = "0.20.0-W3-008"


def _migrated_status(root) -> str:
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    return _read(_dir(root, TARGET) / f"{SRC}.md")["status"]


@pytest.mark.parametrize("blocker_status", ["completed", "closed"])
def test_blocked_with_terminal_blocker_becomes_pending(root, capsys, blocker_status):
    _write(root, SRC, status="blocked", blockedBy=[BLOCKER])
    _write(root, BLOCKER, status=blocker_status)
    assert _migrated_status(root) == "pending"
    assert f"[解鎖] {SRC}：前驅皆已結案，blocked → pending" in capsys.readouterr().out


def test_blocker_native_to_other_version_becomes_pending(root):
    other = "0.22.0-W1-001"
    _write(root, SRC, status="blocked", blockedBy=[other])
    _write(root, other, status="completed", version="0.22.0")
    assert _migrated_status(root) == "pending"


def test_blocker_moved_to_other_version_becomes_pending(root):
    """前驅票號前綴是 0.20.0，票檔已搬到 0.22.0 目錄。"""
    _write(root, SRC, status="blocked", blockedBy=[BLOCKER])
    _write(root, BLOCKER, status="completed", version="0.22.0")
    assert _migrated_status(root) == "pending"


@pytest.mark.parametrize("blocker_status", ["pending", "in_progress", "blocked"])
def test_blocked_with_unfinished_blocker_stays_blocked(root, blocker_status):
    _write(root, SRC, status="blocked", blockedBy=[BLOCKER, BLOCKER_2])
    _write(root, BLOCKER, status="completed")
    _write(root, BLOCKER_2, status=blocker_status)
    assert _migrated_status(root) == "blocked"


@pytest.mark.parametrize("blocked_by", [[BLOCKER], ["abc"], BLOCKER_2])
def test_blocked_with_unfound_blocker_stays_blocked_and_reports(root, capsys, blocked_by):
    """查不到、格式錯誤、非清單字串三種皆保守維持 blocked。"""
    _write(root, SRC, status="blocked", blockedBy=blocked_by)
    assert _migrated_status(root) == "blocked"
    name = blocked_by if isinstance(blocked_by, str) else blocked_by[0]
    assert f"查不到前驅票 {name}，維持 blocked" in capsys.readouterr().out


def test_blocker_file_without_frontmatter_stays_blocked(root, capsys):
    _write(root, SRC, status="blocked", blockedBy=[BLOCKER])
    _write(root, BLOCKER).write_text("garbage\n", encoding="utf-8")
    assert _migrated_status(root) == "blocked"
    assert f"查不到前驅票 {BLOCKER}" in capsys.readouterr().out


@pytest.mark.parametrize("status,fields", [
    ("blocked", {"blockedBy": []}),
    ("blocked", {}),
    ("in_progress", {"blockedBy": [BLOCKER]}),
])
def test_other_tickets_keep_status(root, status, fields):
    _write(root, SRC, status=status, **fields)
    _write(root, BLOCKER, status="completed")
    assert _migrated_status(root) == status


def test_subtree_member_is_unblocked(root):
    _write(root, SRC)
    _write(root, CHILD, parent_id=SRC, status="blocked", blockedBy=[BLOCKER])
    _write(root, BLOCKER, status="completed")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, backup=False) == 0
    assert _read(_dir(root, TARGET) / f"{CHILD}.md")["status"] == "pending"


def test_dry_run_lists_unblock_without_writing(root, capsys):
    src = _write(root, SRC, status="blocked", blockedBy=[BLOCKER])
    _write(root, CHILD, parent_id=SRC, status="blocked", blockedBy=[BLOCKER_2])
    _write(root, BLOCKER, status="completed")
    before = src.read_text(encoding="utf-8")
    assert _migrate_single_ticket("0.20.0", SRC, TARGET, dry_run=True, backup=False) == 0
    out = capsys.readouterr().out
    assert f"{SRC}: blocked → pending" in out
    assert f"{CHILD}: blocked → pending" not in out
    assert src.read_text(encoding="utf-8") == before
