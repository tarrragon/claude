"""
ticket create --version backlog（3.9.0-W1-001.4 B7）

用戶決定：票號前綴取目前 active 版本，frontmatter version 寫 backlog，檔案放 backlog 目錄；
取號沿用全域前綴掃描防重號。真實檔案系統 fixture（tmp git repo + todolist），不 mock 取號。
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import pytest
import yaml

from ticket_system.commands.create import execute
from ticket_system.lib.parser import parse_frontmatter

ACTIVE = "3.9.0"
FROZEN = "3.8.0"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


def _args(**overrides) -> argparse.Namespace:
    defaults = {
        "version": None, "wave": 1, "seq": None, "type": "IMP", "priority": "P2",
        "action": "測試", "target": "backlog create", "title": "backlog 建票測試",
        "who": "thyme-python-developer", "what": "驗證 backlog 建票", "when": "待排入版本",
        "where_layer": "Infrastructure", "where_files": "src/test.py", "why": "B7 測試",
        "how_type": None, "how_strategy": "測試策略", "parent": None, "source_ticket": None,
        "blocked_by": None, "related_to": None, "acceptance": ["驗收條件 A"],
        "decision_tree_entry": "第五層:TDD", "decision_tree_decision": "建立測試票",
        "decision_tree_rationale": "B7 測試", "force": False, "quiet": False,
        "verbose": False, "json_output": False,
        "allow_duplicate": True,  # 同標題連建多張，略過重複票防護
    }
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def _version_dir(root: Path, version: str) -> Path:
    major, minor, _ = version.split(".")
    return root / "docs" / "work-logs" / f"v{major}" / f"v{major}.{minor}" / f"v{version}" / "tickets"


def _backlog_dir(root: Path) -> Path:
    return root / "docs" / "work-logs" / "backlog" / "tickets"


def _read(path: Path) -> dict:
    return parse_frontmatter(path.read_text(encoding="utf-8"))[0]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("TICKET_SYSTEM_TEST_ISOLATION", "1")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "todolist.yaml").write_text(yaml.dump({"versions": [
        {"version": FROZEN, "status": "completed", "scope": "frozen"},
        {"version": ACTIVE, "status": "active"},
    ]}), encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".claude/hook-logs/\n", encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "seed")
    return tmp_path


def _create(**overrides) -> int:
    return execute(_args(**overrides))


def test_root_ticket_uses_active_prefix_backlog_version_and_dir(repo, capsys):
    assert _create(version="backlog") == 0, capsys.readouterr()
    path = _backlog_dir(repo) / f"{ACTIVE}-W1-001.md"
    assert path.exists()
    data = _read(path)
    assert data["id"] == f"{ACTIVE}-W1-001"
    assert data["version"] == "backlog"
    assert not (repo / "docs" / "work-logs" / "vbacklog").exists()
    assert not _version_dir(repo, ACTIVE).exists() or not list(_version_dir(repo, ACTIVE).glob("*.md"))


def test_does_not_reuse_numbers_of_existing_active_version_tickets(repo, capsys):
    assert _create(version=ACTIVE) == 0, capsys.readouterr()
    assert _create(version=ACTIVE) == 0, capsys.readouterr()
    assert _create(version="backlog") == 0, capsys.readouterr()
    assert (_backlog_dir(repo) / f"{ACTIVE}-W1-003.md").exists()
    assert not (_backlog_dir(repo) / f"{ACTIVE}-W1-001.md").exists()


def test_active_version_create_skips_numbers_used_in_backlog(repo, capsys):
    assert _create(version="backlog") == 0, capsys.readouterr()
    assert _create(version=ACTIVE) == 0, capsys.readouterr()
    assert (_version_dir(repo, ACTIVE) / f"{ACTIVE}-W1-002.md").exists()


def test_child_of_backlog_ticket_lands_in_backlog(repo, capsys):
    assert _create(version="backlog") == 0, capsys.readouterr()
    parent = f"{ACTIVE}-W1-001"
    assert _create(parent=parent, wave=None) == 0, capsys.readouterr()
    assert _create(parent=parent, wave=None) == 0, capsys.readouterr()
    for suffix in ("1", "2"):
        child = _backlog_dir(repo) / f"{parent}.{suffix}.md"
        assert child.exists()
        assert _read(child)["version"] == "backlog"
    assert _read(_backlog_dir(repo) / f"{parent}.md")["children"] == [f"{parent}.1", f"{parent}.2"]


def test_scope_gate_does_not_block_backlog_even_if_active_prefix_frozen(repo, capsys):
    (repo / "docs" / "todolist.yaml").write_text(yaml.dump({"versions": [
        {"version": ACTIVE, "status": "active", "scope": "frozen"},
    ]}), encoding="utf-8")
    assert _create(version="backlog") == 0, capsys.readouterr()
    assert (_backlog_dir(repo) / f"{ACTIVE}-W1-001.md").exists()


def test_regular_version_unaffected(repo, capsys):
    assert _create(version=ACTIVE) == 0, capsys.readouterr()
    path = _version_dir(repo, ACTIVE) / f"{ACTIVE}-W1-001.md"
    assert path.exists()
    assert _read(path)["version"] == ACTIVE
    assert not _backlog_dir(repo).exists()


def test_explicit_seq_collision_checked_across_backlog(repo, capsys):
    assert _create(version="backlog") == 0, capsys.readouterr()
    assert _create(version="backlog", seq=1) != 0
    assert len(list(_backlog_dir(repo).glob("*.md"))) == 1


def test_no_active_version_reports_error(repo, capsys):
    (repo / "docs" / "todolist.yaml").write_text(yaml.dump({"versions": [
        {"version": FROZEN, "status": "completed"}]}), encoding="utf-8")
    assert _create(version="backlog") != 0
    assert not _backlog_dir(repo).exists() or not list(_backlog_dir(repo).glob("*.md"))
