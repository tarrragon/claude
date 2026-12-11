"""worktree_manager 版本／路徑取值測試：票搬出出生版本目錄後仍能以全域索引找到票檔。

fixture：ID 前綴 3.9.0，票檔位於 v3.9.1 目錄（version 欄位 3.9.1）。
E1：修改前以前綴推導 v3.9.0/tickets 路徑，找不到而回 None。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import worktree_manager  # noqa: E402

TICKET_ID = "3.9.0-W1-001"


@pytest.fixture
def moved_ticket(tmp_path, monkeypatch):
    tickets_dir = tmp_path / "docs" / "work-logs" / "v3" / "v3.9" / "v3.9.1" / "tickets"
    tickets_dir.mkdir(parents=True)
    path = tickets_dir / f"{TICKET_ID}.md"
    path.write_text(
        f"---\nid: {TICKET_ID}\nversion: 3.9.1\nblockedBy:\n- 3.9.0-W1-000\n---\n\n# body\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(worktree_manager, "project_root", str(tmp_path))
    return path


def test_find_ticket_file_locates_moved_ticket(moved_ticket):
    assert worktree_manager._find_ticket_file(TICKET_ID) == str(moved_ticket)


def test_parse_blocked_by_reads_moved_ticket(moved_ticket):
    assert worktree_manager._parse_ticket_blocked_by(TICKET_ID) == ["3.9.0-W1-000"]


def test_private_prefix_version_helper_removed():
    assert not hasattr(worktree_manager, "_extract_version_from_ticket_id")
