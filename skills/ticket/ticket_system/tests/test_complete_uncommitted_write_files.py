"""complete／batch-complete 結案時列出仍有未提交修改的寫入宣告檔（只警告、不阻擋）。

以子行程執行原始碼版 CLI，在 tmp_path 的 git repo 內操作；失敗與逾時以 PATH 上的
git 替身造成。
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from ticket_system.tests.test_complete_blockers import (  # noqa: F401 — repo 為 fixture
    AS_SELF,
    CLI,
    TID,
    TID2,
    _cli,
    _env,
    _git,
    _status,
    _ticket,
    repo,
)

DIRTY_HEADER = "[警告] 寫入宣告檔仍有未提交的修改，結案後不會自動提交："
CHECK_FAILED = "[警告] 無法檢查宣告檔的提交狀態："
WRITE = "src/written.py"
READ = "src/read.py"
OUTSIDE = "src/outside.py"


def _commit_sources(root: Path) -> None:
    for name in (WRITE, READ, OUTSIDE):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("v1\n", encoding="utf-8")
    _git(root, "add", "src")
    _git(root, "commit", "-m", "sources")


def _declared(root: Path, ticket_id: str = TID, files=(WRITE, f"{READ}::read")) -> Path:
    return _ticket(root, ticket_id, where={"files": list(files)})


def _modify(root: Path, name: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("v2\n", encoding="utf-8")


def _log_lines(root: Path) -> list:
    logs = (root / ".claude/hook-logs/ticket-complete-gate").glob("*.log")
    return [
        line
        for log in sorted(logs)
        for line in log.read_text(encoding="utf-8").splitlines()
        if "uncommitted_write_files=" in line
    ]


def test_modified_write_file_is_listed_and_ticket_completes(repo):
    _commit_sources(repo)
    path = _declared(repo)
    _modify(repo, WRITE)

    result = _cli(repo, "complete", TID)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"
    assert DIRTY_HEADER in result.stderr
    assert f"  {WRITE}\n" in result.stderr
    assert f"ticket track commit {TID}" in result.stderr
    (line,) = _log_lines(repo)
    assert line.endswith(f"ticket={TID} uncommitted_write_files=1"), line
    assert " command=" not in line


@pytest.mark.parametrize("name", ["new/deep/file.py", "src/中文 檔.py"])
def test_untracked_write_file_is_listed_by_file_name(repo, name):
    path = _declared(repo, files=[name])
    _modify(repo, name)
    _git(repo, "config", "status.showUntrackedFiles", "no")

    result = _cli(repo, "complete", TID)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"
    assert name in result.stderr


@pytest.mark.parametrize("modified", [None, READ, OUTSIDE], ids=["clean", "read", "outside"])
def test_no_warning_when_write_files_are_committed(repo, modified):
    _commit_sources(repo)
    path = _declared(repo)
    if modified:
        _modify(repo, modified)

    result = _cli(repo, "complete", TID)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"
    assert DIRTY_HEADER not in result.stderr
    assert CHECK_FAILED not in result.stderr
    (line,) = _log_lines(repo)
    assert line.endswith("uncommitted_write_files=0"), line


def test_ticket_without_write_files_is_not_checked(repo):
    _commit_sources(repo)
    path = _declared(repo, files=[f"{READ}::read"])
    _modify(repo, READ)

    result = _cli(repo, "complete", TID)

    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"
    assert DIRTY_HEADER not in result.stderr
    assert _log_lines(repo) == []


def test_blocked_complete_does_not_warn(repo):
    _commit_sources(repo)
    path = _ticket(repo, acceptance=["[ ] a"], where={"files": [WRITE]})
    _modify(repo, WRITE)

    result = _cli(repo, "complete", TID)

    assert result.returncode == 1
    assert _status(path) == "in_progress"
    assert DIRTY_HEADER not in result.stderr


@pytest.mark.parametrize(
    "shim_action, reason",
    [("echo boom >&2; exit 128", "boom"), ("exec sleep 30", "逾時")],
    ids=["failure", "timeout"],
)
def test_git_status_failure_warns_and_completes(repo, tmp_path, shim_action, reason):
    _commit_sources(repo)
    path = _declared(repo)
    _modify(repo, WRITE)
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(
        "#!/bin/sh\n"
        'case "$*" in *"core.quotepath=false status --porcelain"*) '
        f"{shim_action} ;; esac\n"
        f'exec {shutil.which("git")} "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    env = _env(repo)
    env["PATH"] = f"{shim.parent}{os.pathsep}{env['PATH']}"

    result = subprocess.run(
        [*CLI, "complete", TID, *AS_SELF],
        cwd=repo, env=env, capture_output=True, text=True, timeout=60,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"
    assert CHECK_FAILED in result.stderr
    assert reason in result.stderr
    assert DIRTY_HEADER not in result.stderr
    (line,) = _log_lines(repo)
    assert line.endswith("uncommitted_write_files=unknown"), line


def test_batch_complete_warns_only_for_dirty_ticket(repo):
    _commit_sources(repo)
    dirty = _declared(repo)
    clean = _declared(repo, TID2, files=[OUTSIDE])
    _modify(repo, WRITE)

    result = _cli(repo, "batch-complete", f"{TID},{TID2}")

    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(dirty) == "completed" and _status(clean) == "completed"
    assert result.stderr.count(DIRTY_HEADER) == 1
    assert f"  {WRITE}\n" in result.stderr
    assert f"ticket track commit {TID}" in result.stderr
    assert [line.split("ticket=")[1] for line in _log_lines(repo)] == [
        f"{TID} uncommitted_write_files=1",
        f"{TID2} uncommitted_write_files=0",
    ]
