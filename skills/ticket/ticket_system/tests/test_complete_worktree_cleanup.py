"""結案成功後自動清理該票已交付的 worktree。

repo 與 worktree 以 tmp_path 建真實 git 物件；清理預設走真實的
`uv run worktree cleanup --if-removable`（需要 uv 與 worktree skill）。
只有 cleanup 失敗、逾時、找不到 uv 三種以替身取代 lifecycle 自己的 subprocess。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ticket_system.commands import lifecycle, track_batch

VERSION = "9.9.9"
T1 = "9.9.9-W1-001"
T2 = "9.9.9-W1-002"
SKILLS_ROOT = Path(__file__).resolve().parents[3]
FAILED_PREFIX = "[complete] worktree 清理失敗（不影響結案）："
LEFT_BEHIND = "未自動清理"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True,
    ).stdout


def _ticket_path(repo: Path, ticket_id: str) -> Path:
    return repo / "docs/work-logs/v9/v9.9/v9.9.9/tickets" / f"{ticket_id}.md"


def _write_ticket(repo: Path, ticket_id: str) -> None:
    path = _ticket_path(repo, ticket_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nid: {ticket_id}\ntitle: t\ntype: DOC\nstatus: in_progress\n"
        "assigned: true\nchildren: []\nblockedBy: []\nspawned_tickets: []\n"
        "acceptance:\n- '[x] done'\n---\n\n# Execution Log\n\n"
        "## Task Summary\n\nTask.\n\n## Problem Analysis\n\nAnalysis.\n\n"
        "## Solution\n\nSolution.\n\n## Test Results\n\nResults.\n\n"
        "## Completion Info\n\n**Review Status**: pending\n",
        encoding="utf-8",
    )


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude" / "skills").symlink_to(SKILLS_ROOT)
    (root / ".claude" / "lib").symlink_to(SKILLS_ROOT.parent / "lib")
    (root / "CLAUDE.md").write_text("x\n", encoding="utf-8")
    (root / ".gitignore").write_text(".claude/\n*.lock\n", encoding="utf-8")
    _write_ticket(root, T1)
    _write_ticket(root, T2)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "init")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.chdir(root)
    return root


def _add_worktree(repo: Path, ticket_id: str, merged: bool = True) -> Path:
    path = repo.parent / f"wt-{ticket_id}"
    _git(repo, "worktree", "add", "-b", f"feat/{ticket_id}", str(path))
    _git(path, "commit", "--allow-empty", "-m", "work")
    if merged:
        _git(repo, "merge", "--ff-only", f"feat/{ticket_id}")
    return path


def _branch_exists(repo: Path, ticket_id: str) -> bool:
    return bool(_git(repo, "branch", "--list", f"feat/{ticket_id}").strip())


def _status(repo: Path, ticket_id: str) -> str:
    text = _ticket_path(repo, ticket_id).read_text(encoding="utf-8")
    return next(line for line in text.splitlines() if line.startswith("status:")).split()[1]


def _record(repo: Path, ticket_id: str, **shape) -> None:
    lifecycle._load_dispatch_tracker().record_dispatch(
        repo, "agent", ticket_id=ticket_id, **shape
    )


def _dispatch_ids(repo: Path) -> list:
    state = lifecycle._load_dispatch_tracker().get_state_file_path(repo)
    if not state.exists():
        return []
    import json

    return [e.get("ticket_id") for e in json.loads(state.read_text())["dispatches"]]


def _complete(ticket_id: str = T1, **flags) -> int:
    args = argparse.Namespace(ticket_id=ticket_id, **flags)
    return lifecycle.execute_complete(args, VERSION)


def _batch(*ticket_ids: str) -> int:
    args = argparse.Namespace(
        ticket_ids=",".join(ticket_ids), wave=None, parent=None,
        status="in_progress", dry_run=False, version=VERSION,
    )
    return track_batch.execute_batch_complete(args, VERSION)


def _stub_uv(monkeypatch, behaviour) -> list:
    """只攔 uv 呼叫；其餘（git）交給真實 subprocess。回傳 uv 呼叫紀錄。"""
    calls: list = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[0] != "uv":
            return real_run(cmd, *args, **kwargs)
        calls.append((cmd, kwargs))
        return behaviour(cmd, kwargs)

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(
        run=run,
        TimeoutExpired=subprocess.TimeoutExpired,
        SubprocessError=subprocess.SubprocessError,
        CompletedProcess=subprocess.CompletedProcess,
    ))
    return calls


def _ok(cmd, kwargs):
    return subprocess.CompletedProcess(cmd, 0, "", "")


def test_merged_clean_worktree_and_branch_removed(repo):
    worktree = _add_worktree(repo, T1)
    assert _complete() == 0
    assert not worktree.exists()
    assert not _branch_exists(repo, T1)
    assert _status(repo, T1) == "completed"


@pytest.mark.parametrize("shape", ["work_checkout", "branch_name"])
def test_unfinished_turn_dispatch_keeps_worktree(repo, shape, capsys):
    worktree = _add_worktree(repo, T1)
    if shape == "work_checkout":
        _record(repo, T1, work_checkout=str(repo), branch_name="")
    else:
        _record(repo, T1, work_checkout="", branch_name="worktree")
    assert _complete() == 0
    assert worktree.exists()
    assert "略過：" in capsys.readouterr().out
    assert T1 not in _dispatch_ids(repo)


def test_unmerged_branch_keeps_worktree(repo, capsys):
    worktree = _add_worktree(repo, T1, merged=False)
    assert _complete(unmerged_ok="test") == 0
    assert worktree.exists()
    assert "略過：" in capsys.readouterr().out


def test_uncommitted_content_keeps_worktree(repo, capsys):
    worktree = _add_worktree(repo, T1)
    (worktree / "dirty.txt").write_text("x", encoding="utf-8")
    assert _complete() == 0
    assert worktree.exists()
    assert "略過：" in capsys.readouterr().out


def test_caller_inside_worktree_keeps_it(repo, monkeypatch, capsys):
    worktree = _add_worktree(repo, T1)
    monkeypatch.chdir(worktree)
    assert _complete() == 0
    assert worktree.exists()
    assert "略過：" in capsys.readouterr().out


def _raise(exc):
    def behaviour(cmd, kwargs):
        raise exc

    return behaviour


@pytest.mark.parametrize("behaviour", [
    lambda cmd, kwargs: subprocess.CompletedProcess(cmd, 1, "", "boom\n"),
    _raise(subprocess.TimeoutExpired("uv", 330)),
    _raise(FileNotFoundError("uv")),
], ids=["nonzero", "timeout", "uv_missing"])
def test_cleanup_failure_does_not_change_outcome(repo, monkeypatch, capsys, behaviour):
    _add_worktree(repo, T1)
    calls = _stub_uv(monkeypatch, behaviour)
    assert _complete() == 0
    assert _status(repo, T1) == "completed"
    assert len(calls) == 1
    reasons = [
        line for line in capsys.readouterr().err.splitlines()
        if line.startswith(FAILED_PREFIX)
    ]
    assert len(reasons) == 1


def test_uv_invocation_keeps_caller_cwd_and_bounds_time(repo, monkeypatch):
    _add_worktree(repo, T1)
    calls = _stub_uv(monkeypatch, _ok)
    _complete()
    cmd, kwargs = calls[0]
    assert cmd[-3:] == ["cleanup", T1, "--if-removable"]
    assert kwargs.get("cwd") is None
    assert kwargs["timeout"] == 330


def test_no_worktree_does_not_start_uv(repo, monkeypatch, capsys):
    calls = _stub_uv(monkeypatch, _ok)
    assert _complete() == 0
    assert calls == []
    captured = capsys.readouterr()
    for message in (LEFT_BEHIND, FAILED_PREFIX, "略過："):
        assert message not in captured.out + captured.err


def test_worktree_list_failure_prints_one_line(repo, monkeypatch, capsys):
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[:3] == ["git", "worktree", "list"]:
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: broken")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(
        run=run,
        TimeoutExpired=subprocess.TimeoutExpired,
        SubprocessError=subprocess.SubprocessError,
        CompletedProcess=subprocess.CompletedProcess,
    ))
    assert _complete() == 0
    err = capsys.readouterr().err
    assert FAILED_PREFIX + "fatal: broken" in err


def test_already_completed_rerun_does_not_clean(repo, monkeypatch):
    _complete()
    worktree = _add_worktree(repo, T1)
    calls = _stub_uv(monkeypatch, _ok)
    assert _complete() == 0
    assert calls == []
    assert worktree.exists()


@pytest.mark.parametrize("record", ["present", "absent", "clear_fails"])
def test_completed_rerun_clears_dispatch_only(repo, monkeypatch, capsys, record):
    assert _complete() == 0
    worktree = _add_worktree(repo, T1)
    if record != "absent":
        _record(repo, T1, work_checkout=str(repo))
    if record == "clear_fails":
        def boom(*args, **kwargs):
            raise OSError("locked")

        monkeypatch.setattr(lifecycle, "_load_dispatch_tracker", lambda: SimpleNamespace(
            clear_dispatch_by_ticket_id=boom,
        ))
    calls = _stub_uv(monkeypatch, _ok)
    capsys.readouterr()

    assert _complete() == 0

    captured = capsys.readouterr()
    assert calls == []
    assert worktree.exists()
    assert ("[dispatch-cleanup]" in captured.out) == (record == "present")
    assert ("dispatch-active 清除失敗" in captured.err) == (record == "clear_fails")
    if record == "present":
        assert T1 not in _dispatch_ids(repo)
    if record == "absent":
        assert captured.err == ""
        assert len(captured.out.strip().splitlines()) == 1


@pytest.mark.parametrize("failure", ["no_stage", "commit_failed"])
def test_uncommitted_ticket_keeps_worktree(repo, monkeypatch, capsys, failure):
    worktree = _add_worktree(repo, T1)
    _record(repo, T1, work_checkout=str(repo))
    flags = {}
    if failure == "no_stage":
        flags["no_stage"] = True
    else:
        monkeypatch.setattr(lifecycle, "_auto_commit_completion_files", lambda *a, **k: True)
    assert _complete(**flags) == (0 if failure == "no_stage" else 75)
    assert worktree.exists()
    out = capsys.readouterr().out
    assert f"此票仍有 worktree：{worktree.resolve()}，{LEFT_BEHIND}" in out
    assert T1 not in _dispatch_ids(repo)


def test_batch_complete_applies_to_each_ticket(repo, capsys):
    removable = _add_worktree(repo, T1)
    kept = _add_worktree(repo, T2)
    _record(repo, T2, work_checkout=str(repo))
    assert _batch(T1, T2) == 0
    assert not removable.exists()
    assert kept.exists()
    assert "略過：" in capsys.readouterr().out
    assert _dispatch_ids(repo) == []


def test_batch_commit_failure_keeps_worktrees(repo, monkeypatch, capsys):
    first = _add_worktree(repo, T1)
    second = _add_worktree(repo, T2)
    _record(repo, T1, work_checkout=str(repo))
    monkeypatch.setattr(
        track_batch.git_utils, "commit_ticket_mds_reporting", lambda *a, **k: True
    )
    assert _batch(T1, T2) == 75
    assert first.exists() and second.exists()
    assert capsys.readouterr().out.count(LEFT_BEHIND) == 2
    assert _dispatch_ids(repo) == []


def test_worktree_list_is_decoded_as_utf8(repo, monkeypatch):
    calls: list = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[:3] == ["git", "worktree", "list"]:
            calls.append(kwargs)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(lifecycle, "subprocess", SimpleNamespace(
        run=run,
        TimeoutExpired=subprocess.TimeoutExpired,
        SubprocessError=subprocess.SubprocessError,
        CompletedProcess=subprocess.CompletedProcess,
    ))
    lifecycle._find_ticket_worktree(T1)
    assert calls[0].get("encoding") == "utf-8"
    assert calls[0].get("errors") == "replace"


@pytest.mark.parametrize("dirname, printable", [("工作樹", True), ("工作樹堃", False)])
def test_close_under_big5_locale_with_chinese_worktree_path(repo, dirname, printable):
    available = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split()
    if "zh_TW.Big5" not in available:
        pytest.skip("系統沒有 zh_TW.Big5 locale，無法重現非 UTF-8 系統編碼")
    worktree = repo.parent / dirname
    _git(repo, "worktree", "add", "-b", f"feat/{T1}", str(worktree))
    env = dict(os.environ, LC_ALL="zh_TW.Big5", PYTHONUTF8="0",
               PYTHONPATH=str(SKILLS_ROOT / "ticket"))
    env.pop("PYTHONIOENCODING", None)
    env.pop("SKILL_CLI_CALLER_CWD", None)
    result = subprocess.run(
        [sys.executable, "-m", "ticket_system.scripts.ticket", "track", "close", T1,
         "--resolved-by", T2, "--reason", "requirement_vanished",
         "--reason-note", "x", "--version", VERSION],
        cwd=repo, env=env, capture_output=True, timeout=120,
    )
    out = result.stdout.decode("big5", errors="replace")
    err = result.stderr.decode("big5", errors="replace")
    assert result.returncode == 0, out + err
    relative = _ticket_path(repo, T1).relative_to(repo).as_posix()
    assert "status: closed" in _git(repo, "show", f"HEAD:{relative}")
    if printable:
        assert str(worktree.resolve()) in out
    else:
        # 系統編碼印不出該路徑：只印原因，不影響關閉與提交
        assert any(line.startswith(FAILED_PREFIX) for line in err.splitlines()), err


@pytest.mark.parametrize("mode", ["single", "batch"])
def test_unexpected_cleanup_error_still_clears_dispatch(repo, monkeypatch, capsys, mode):
    _add_worktree(repo, T1)
    _record(repo, T1, work_checkout=str(repo))

    def boom(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(lifecycle, "_cleanup_delivered_worktree", boom)
    assert (_complete() if mode == "single" else _batch(T1)) == 0
    assert _status(repo, T1) == "completed"
    assert T1 not in _dispatch_ids(repo)
    reasons = [
        line for line in capsys.readouterr().err.splitlines()
        if line.startswith(FAILED_PREFIX)
    ]
    assert reasons == [FAILED_PREFIX + "RuntimeError: unexpected"]


def test_close_only_lists_worktree(repo, capsys):
    worktree = _add_worktree(repo, T1)
    args = argparse.Namespace(
        ticket_id=T1, resolved_by=T2, reason="requirement_vanished",
        reason_note="x", retrospective=False,
    )
    assert lifecycle.execute_close(args, VERSION) == 0
    assert worktree.exists() and _branch_exists(repo, T1)
    assert f"此票仍有 worktree：{worktree.resolve()}，{LEFT_BEHIND}" in capsys.readouterr().out
