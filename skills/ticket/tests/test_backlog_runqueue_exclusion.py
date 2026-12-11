"""
runqueue 與 backlog（3.9.0-W1-001.4）：版本 runqueue 依版本目錄取票，不列 backlog 票；
只有明示 backlog 為版本時才列出。這是既有行為的確認測試（修改前即為綠）。
"""

import argparse
from pathlib import Path

import pytest
import yaml

import ticket_system.lib.paths as paths_mod
from ticket_system.commands.track_runqueue import render_runqueue

VERSIONED = "3.9.0-W1-001"
BACKLOG = "3.9.0-W1-002"


def _write(directory: Path, ticket_id: str, version: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    data = {"id": ticket_id, "title": f"title-{ticket_id}", "type": "IMP", "status": "pending",
            "version": version, "priority": "P1", "wave": 1, "blockedBy": [], "children": []}
    (directory / f"{ticket_id}.md").write_text(
        "---\n" + yaml.dump(data, allow_unicode=True) + "---\n\n# Body\n", encoding="utf-8")


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_ticket_state_root", lambda: tmp_path)
    work_logs = tmp_path / "docs" / "work-logs"
    _write(work_logs / "v3" / "v3.9" / "v3.9.0" / "tickets", VERSIONED, "3.9.0")
    _write(work_logs / "backlog" / "tickets", BACKLOG, "backlog")
    return tmp_path


def _args() -> argparse.Namespace:
    return argparse.Namespace(format="list", top=None, context=None, wave=None, topic=None,
                              groups=False)


def test_version_runqueue_lists_versioned_ticket_but_not_backlog_ticket(root):
    out = render_runqueue(_args(), "3.9.0")
    assert VERSIONED in out
    assert BACKLOG not in out


@pytest.mark.parametrize("fmt", ["dag", "critical-path"])
def test_other_formats_also_exclude_backlog(root, fmt):
    args = _args()
    args.format = fmt
    assert BACKLOG not in render_runqueue(args, "3.9.0")


def test_explicit_backlog_version_lists_only_backlog_tickets(root):
    out = render_runqueue(_args(), "backlog")
    assert BACKLOG in out
    assert VERSIONED not in out
