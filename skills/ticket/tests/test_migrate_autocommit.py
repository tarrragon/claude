"""migrate 自動提交（0.4.1-W1-010.2；3.9.0-W1-001.3 改為不發新 ID 的新語意）。

E1 對照：同一 fixture（真實 git repo、真實票檔、真實 CLI 入口）下，
  - 無鎖：票（含子孫）搬到目標版本目錄，以「單一 commit」入庫（rc 0、工作區乾淨）
  - 殘留 ref 鎖：提交失敗，rc 75，stderr 的 [WARNING] 列出全部路徑，檔案仍在工作區
殘鎖是兩側唯一差異；只斷言失敗側時，提交退化為空操作仍會綠。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from ticket_system.lib import git_ops, git_utils
from ticket_system.lib.parser import parse_frontmatter
from ticket_system.lib.paths import get_ticket_path, get_tickets_dir
from ticket_system.lib.topic_assignments import list_assignments

_VER = "0.0.0"
_NEW_VER = "0.1.0"
_SRC = "0.0.0-W0-001"
_NEW = "0.0.0-W0-009"
_CHILD = "0.0.0-W0-001.1"
_NEW_CHILD = "0.0.0-W0-009.1"
_REF = "0.0.0-W0-002"
_OTHER = "0.0.0-W0-003"
_OTHER_NEW = "0.0.0-W0-010"
_TOPIC = "框架修復"
_ASSIGN = "docs/work-logs/topic-assignments.txt"

_FM = """---
id: {tid}
title: t
type: IMP
status: pending
version: 0.0.0
wave: 0
priority: P2
who:
  current: tester
  history: {{}}
what: w
when: n
where:
  layer: Infrastructure
  files: []
why: y
how:
  task_type: Implementation
  strategy: s
children: {children}
blockedBy: {blocked}
relatedTo: []
spawned_tickets: []
source_ticket: null
acceptance:
- '[ ] a1'
assigned: false
tdd_stage: []
{extra}---

# Execution Log

## Solution

{body}
"""


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True
    ).stdout


def _seed(tid: str, children: str = "[]", blocked: str = "[]", extra: str = "",
          body: str = "history") -> Path:
    path = get_ticket_path(_VER, tid)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        _FM.format(tid=tid, children=children, blocked=blocked, extra=extra, body=body),
        encoding="utf-8",
    )
    return path


def _fm(path: Path) -> dict:
    return parse_frontmatter(path.read_text(encoding="utf-8"))[0]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("TICKET_SYSTEM_TEST_ISOLATION", "1")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "todolist.yaml").write_text(
        yaml.dump({"versions": [{"version": _VER, "status": "active"},
                                {"version": _NEW_VER, "status": "planned"}]}),
        encoding="utf-8"
    )
    _seed(_SRC, children=f"[{_CHILD}]",
          body=f"Context Bundle 提到 {_SRC}，歷史事實")
    _seed(_CHILD, extra=(
        f"parent_id: {_SRC}\nchain:\n  root: {_SRC}\n  parent: {_SRC}\n"
        "  depth: 1\n  sequence: [1, 1]\n"))
    _seed(_REF, blocked=f"[{_SRC}]", extra=(
        f"discovered_during: {_SRC}\nclosed_by: {_SRC}\n"), body=f"Solution 寫過 {_SRC}")
    _seed(_OTHER)
    assign = tmp_path / _ASSIGN
    assign.parent.mkdir(parents=True, exist_ok=True)
    assign.write_text(f"{_SRC}\t{_TOPIC}\n{_OTHER}\t{_TOPIC}\n", encoding="utf-8")
    (tmp_path / "docs" / "work-logs" / "topics-registry.txt").write_text(
        f"{_TOPIC}\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".claude/hook-logs/\n.claude/migration-backups/\n",
                                         encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "seed")
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 0.0)
    # 重試迴圈的等待走 git_utils._sleep 接縫（git_ops.time.sleep 不涵蓋），須單獨替換
    monkeypatch.setattr(git_utils, "_sleep", lambda _s: None)
    monkeypatch.setattr(git_ops.time, "sleep", lambda _s: None)
    return tmp_path


def _run(monkeypatch, *argv: str) -> int:
    from ticket_system.scripts import ticket as cli

    monkeypatch.setattr(sys, "argv", ["ticket", "migrate", *argv, "--version", _VER,
                                      "--no-backup"])
    try:
        return cli.main() or 0
    except SystemExit as exc:
        return int(exc.code or 0)


def _dirty(repo: Path) -> str:
    return _git(repo, "status", "--porcelain")


def _commit_count(repo: Path) -> int:
    return int(_git(repo, "rev-list", "--count", "HEAD").strip())


def _plant_lock(repo: Path) -> Path:
    lock = repo / ".git" / "refs" / "heads" / "main.lock"
    lock.write_text("residue\n")
    return lock


def _head_name_status(repo: Path) -> dict:
    out = _git(repo, "diff-tree", "--no-renames", "--name-status", "-r", "--no-commit-id", "HEAD")
    pairs = (line.split("\t") for line in out.strip().splitlines())
    return {Path(path).name: code for code, path in pairs}


def _dest(tid: str) -> Path:
    return get_tickets_dir(_NEW_VER) / f"{tid}.md"


class TestSingleMigrateCommit:
    def test_one_commit_covers_move_of_root_and_child(self, repo, monkeypatch, capsys):
        before = _commit_count(repo)
        rc = _run(monkeypatch, _SRC, _NEW_VER)
        assert rc == 0, capsys.readouterr()
        assert _dirty(repo) == ""
        assert _commit_count(repo) == before + 1
        by_name = _head_name_status(repo)
        # 同檔名在舊目錄刪除、新目錄新增：dict 只留一筆，改以原始輸出核對兩側
        raw = _git(repo, "diff-tree", "--no-renames", "--name-status", "-r",
                   "--no-commit-id", "HEAD")
        for tid in (_SRC, _CHILD):
            assert any(l.startswith("D") and f"v0.0.0/tickets/{tid}.md" in l
                       for l in raw.splitlines())
            assert any(l.startswith("A") and f"v0.1.0/tickets/{tid}.md" in l
                       for l in raw.splitlines())
        assert _dest(_SRC).exists() and _dest(_CHILD).exists()
        # 引用者與 topic-assignments 不在提交內（不改寫引用、不追加行）
        assert f"{_REF}.md" not in by_name
        assert "topic-assignments.txt" not in by_name

    def test_untracked_source_commits_new_file(self, repo, monkeypatch, capsys):
        """來源票未入庫：舊路徑不交給 git，只提交新檔。"""
        _git(repo, "rm", "-q", "--cached", str(get_ticket_path(_VER, _OTHER)))
        _git(repo, "commit", "-q", "-m", "untrack")
        rc = _run(monkeypatch, _OTHER, _NEW_VER)
        assert rc == 0, capsys.readouterr()
        assert _head_name_status(repo) == {f"{_OTHER}.md": "A"}
        assert _dirty(repo) == ""

    def test_locked_ref_exits_75_with_all_paths(self, repo, monkeypatch, capsys):
        _plant_lock(repo)
        before = _commit_count(repo)
        rc = _run(monkeypatch, _SRC, _NEW_VER)
        err = capsys.readouterr().err
        assert rc == 75
        assert "[WARNING]" in err
        for tid in (_SRC, _CHILD):
            assert f"{tid}.md" in err
        assert _commit_count(repo) == before
        assert _dest(_SRC).exists()
        assert _dirty(repo) != ""


class TestFieldsAfterMove:
    def test_only_version_changes_and_body_kept(self, repo, monkeypatch):
        before_root = _fm(get_ticket_path(_VER, _SRC))
        before_child = _fm(get_ticket_path(_VER, _CHILD))
        assert _run(monkeypatch, _SRC, _NEW_VER) == 0
        root, child = _fm(_dest(_SRC)), _fm(_dest(_CHILD))
        assert root["version"] == child["version"] == _NEW_VER
        for before, after in ((before_root, root), (before_child, child)):
            assert {**before, "version": _NEW_VER} == after
        assert f"Context Bundle 提到 {_SRC}" in _dest(_SRC).read_text(encoding="utf-8")
        assert "previous_ids" not in root

    def test_referrer_and_topic_assignments_untouched(self, repo, monkeypatch):
        ref_before = get_ticket_path(_VER, _REF).read_text(encoding="utf-8")
        assign_before = (repo / _ASSIGN).read_text(encoding="utf-8")
        assert _run(monkeypatch, _SRC, _NEW_VER) == 0
        assert get_ticket_path(_VER, _REF).read_text(encoding="utf-8") == ref_before
        assert (repo / _ASSIGN).read_text(encoding="utf-8") == assign_before
        assert list_assignments()[_SRC] == _TOPIC


class TestBatchConfig:
    def test_only_successes_in_single_commit(self, repo, monkeypatch, capsys):
        cfg = repo / "cfg.yaml"
        cfg.write_text(yaml.dump({"migrations": [
            {"source": _SRC, "target_version": _NEW_VER},
            {"source": "0.0.0-W0-777", "target_version": _NEW_VER},
            {"source": _OTHER, "target_version": _NEW_VER},
        ]}), encoding="utf-8")
        _git(repo, "add", "cfg.yaml")
        _git(repo, "commit", "-q", "-m", "cfg")
        before = _commit_count(repo)
        rc = _run(monkeypatch, "--config", str(cfg))
        assert rc == 0, capsys.readouterr()
        assert _dirty(repo) == ""
        assert _commit_count(repo) == before + 1
        names = set(_head_name_status(repo))
        assert {f"{_SRC}.md", f"{_OTHER}.md"} <= names
        assert not any("777" in n for n in names)
        assert _dest(_OTHER).exists()
