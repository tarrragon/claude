"""
version: backlog 的路徑與版本層支援（3.9.0-W1-001.4 B1）

- get_tickets_dir("backlog") 指向 docs/work-logs/backlog/tickets，不是 vbacklog
- 註冊檢查對 backlog 放行（todolist 不登記 backlog）
- iter_ticket_dirs 列出全部票目錄，含 backlog；一般版本行為不變（E1 對照）
"""

import pytest
import yaml

from ticket_system.constants import BACKLOG_VERSION
from ticket_system.lib import paths as paths_mod
from ticket_system.lib import version as version_mod


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_ticket_state_root", lambda: tmp_path)
    monkeypatch.setattr(version_mod, "get_ticket_state_root", lambda: tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "todolist.yaml").write_text(
        yaml.dump({"versions": [{"version": "3.9.0", "status": "active"}]}), encoding="utf-8")
    return tmp_path


def test_constant_value():
    assert BACKLOG_VERSION == "backlog"


def test_backlog_tickets_dir_is_not_vbacklog(root):
    expected = root / "docs" / "work-logs" / "backlog" / "tickets"
    assert paths_mod.get_tickets_dir_under_root(root, "backlog") == expected
    assert paths_mod.get_tickets_dir("backlog") == expected
    assert "vbacklog" not in str(paths_mod.get_tickets_dir("backlog"))


def test_normal_version_dir_unchanged(root):
    assert paths_mod.get_tickets_dir("3.9.0") == (
        root / "docs" / "work-logs" / "v3" / "v3.9" / "v3.9.0" / "tickets")


def test_backlog_registered_even_when_absent_from_todolist(root):
    assert version_mod.is_version_registered("backlog") is True
    assert version_mod.validate_version_registered("backlog") == (True, "")


def test_unregistered_normal_version_still_rejected(root):
    assert version_mod.is_version_registered("9.9.9") is False
    ok, message = version_mod.validate_version_registered("9.9.9")
    assert ok is False and "9.9.9" in message


def test_iter_ticket_dirs_includes_backlog_and_versions(root):
    work_logs = root / "docs" / "work-logs"
    hierarchical = work_logs / "v3" / "v3.9" / "v3.9.0" / "tickets"
    flat = work_logs / "v0.1.0" / "tickets"
    backlog = work_logs / "backlog" / "tickets"
    for directory in (hierarchical, flat, backlog):
        directory.mkdir(parents=True)
    (work_logs / "backlog" / "notes").mkdir()  # 非 tickets 目錄不收

    assert paths_mod.iter_ticket_dirs(root) == sorted([hierarchical, flat, backlog])


def test_iter_ticket_dirs_without_backlog_dir(root):
    hierarchical = root / "docs" / "work-logs" / "v3" / "v3.9" / "v3.9.0" / "tickets"
    hierarchical.mkdir(parents=True)
    assert paths_mod.iter_ticket_dirs(root) == [hierarchical]


def test_iter_ticket_dirs_missing_work_logs(root):
    assert paths_mod.iter_ticket_dirs(root / "nowhere") == []
