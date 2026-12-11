"""
finish 前移清單與 backlog（3.9.0-W1-001.4）：前移清單只取被發版版本目錄的 pending 票，
backlog 目錄的 pending 票不在清單內，也不會被呼叫 migrate。這是既有行為的確認測試（修改前即為綠）。
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import version_release as vr  # noqa: E402

VERSION = "0.1.0"
NEXT_VERSION = "0.1.1"
VERSIONED = "0.1.0-W1-001"
BACKLOG = "0.1.0-W1-002"


def _write(directory: Path, ticket_id: str, version: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{ticket_id}.md").write_text(
        "\n".join(["---", f"id: {ticket_id}", "title: t", "type: IMP", "status: pending",
                   f"version: {version}", "---", "", "# Body"]), encoding="utf-8")


def _setup(root: Path) -> None:
    work_logs = root / "docs" / "work-logs"
    _write(work_logs / "v0" / "v0.1" / "v0.1.0" / "tickets", VERSIONED, VERSION)
    _write(work_logs / "backlog" / "tickets", BACKLOG, "backlog")
    (root / "docs" / "todolist.yaml").write_text(
        f"versions:\n  - version: {VERSION}\n  - version: {NEXT_VERSION}\n", encoding="utf-8")


def test_overflow_list_excludes_backlog_ticket(tmp_path):
    _setup(tmp_path)
    config = dict(vr.DEFAULT_VERSION_RELEASE_CONFIG)
    with patch.object(vr, "get_project_root", return_value=tmp_path), \
            patch.object(vr, "load_version_release_config", return_value=config):
        overflow = vr.collect_overflow_tickets(VERSION)
    assert [t["id"] for t in overflow] == [VERSIONED]


def test_finish_migrates_only_versioned_ticket(tmp_path):
    _setup(tmp_path)
    config = dict(vr.DEFAULT_VERSION_RELEASE_CONFIG)
    ok_result = MagicMock(returncode=0, stdout="", stderr="")
    with patch.object(vr, "get_project_root", return_value=tmp_path), \
            patch.object(vr, "load_version_release_config", return_value=config), \
            patch.object(vr, "_run_ticket_migrate", return_value=ok_result) as mock_migrate:
        assert vr.migrate_overflow_tickets(VERSION) is True
    assert [c.args[0] for c in mock_migrate.call_args_list] == [VERSIONED]
