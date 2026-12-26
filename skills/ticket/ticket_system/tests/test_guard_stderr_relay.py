"""自動提交成功時轉印 reference-transaction 的 stderr（真實 git repo 與真實 git hook）。

track commit 另有自己的標頭，三條路徑（單票自動提交、complete 的重試提交、track commit）
各只轉印一次。
"""
import argparse
import subprocess

import pytest

from ticket_system.commands import track_commit as tc
from ticket_system.lib import git_utils
from ticket_system.lib.git_ops import commit_files_isolated

TID = "0.5.0-W1-901"
TARGET = "a.md"
AUTO_HEADER = "[ticket auto-commit] reference-transaction 輸出："
TRACK_HEADER = "[track commit] reference-transaction 輸出："
WARNING_TEXT = "[test-guard] 提醒第一行\n  提醒第二行（縮排保留）"


def _git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, check=True
    ).stdout.strip()


def _install_hook(repo, body):
    hook = repo / ".git" / "hooks" / "reference-transaction"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f'#!/bin/sh\n[ "$1" = prepared ] || exit 0\n{body}\nexit 0\n', encoding="utf-8")
    hook.chmod(0o755)


def _install_warning_hook(repo):
    (repo / ".git" / "hook-message").write_text(WARNING_TEXT + "\n", encoding="utf-8")
    _install_hook(repo, "cat .git/hook-message >&2")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "core.hooksPath", str(root / ".git" / "hooks"))
    (root / TARGET).write_text("1\n", encoding="utf-8")
    _git(root, "add", TARGET)
    _git(root, "commit", "-q", "-m", "init")
    (root / TARGET).write_text("2\n", encoding="utf-8")
    return root


def _auto_commit(repo):
    return git_utils.commit_ticket_md_reporting("append-log", str(repo / TARGET), TID, "Solution")


def _retry_commit(repo, **kwargs):
    return git_utils.commit_files_isolated_with_retry(
        commit_files_isolated, [TARGET], "m", TID, str(repo),
        log_path=str(repo / TARGET), **kwargs
    )


def test_single_ticket_auto_commit_relays_once(repo, capsys):
    _install_warning_hook(repo)
    assert _auto_commit(repo) is False
    err = capsys.readouterr().err
    assert err.count(WARNING_TEXT) == 1
    assert f"{AUTO_HEADER}\n{WARNING_TEXT}\n" in err


def test_retry_commit_relays_once_by_default(repo, capsys):
    """complete 走此函式且不傳 relay_header。"""
    _install_warning_hook(repo)
    assert _retry_commit(repo)["status"] == "committed"
    err = capsys.readouterr().err
    assert err.count(WARNING_TEXT) == 1
    assert f"{AUTO_HEADER}\n{WARNING_TEXT}\n" in err


def test_retry_commit_with_none_header_is_silent(repo, capsys):
    _install_warning_hook(repo)
    assert _retry_commit(repo, relay_header=None)["status"] == "committed"
    captured = capsys.readouterr()
    assert WARNING_TEXT not in captured.out + captured.err


@pytest.mark.parametrize("commit", [_auto_commit, _retry_commit])
def test_silent_git_hook_prints_no_header(repo, capsys, commit):
    _install_hook(repo, ":")
    head = _git(repo, "rev-parse", "HEAD")
    commit(repo)
    assert _git(repo, "rev-parse", "HEAD") != head
    captured = capsys.readouterr()
    assert AUTO_HEADER not in captured.out + captured.err


def test_track_commit_relays_only_its_own_header(repo, capsys, monkeypatch):
    _install_warning_hook(repo)
    monkeypatch.setattr(tc, "load_ticket", lambda v, t: {"id": t, "type": "IMP"})
    monkeypatch.setattr(tc, "write_files", lambda t: [TARGET])
    monkeypatch.setattr(tc, "_resolve_repo_root", lambda w: str(repo))
    monkeypatch.setattr(tc, "_cli_managed_paths", lambda *a: set())
    monkeypatch.setattr(tc, "_split_shared_append_files", lambda n, *a: (n, {}))
    monkeypatch.setattr(tc, "apply_attribution", lambda m, r: (m, None))
    args = argparse.Namespace(ticket_id=TID, message="m", files=[TARGET], worktree=None)
    assert tc.execute_commit(args, "0.5.0") == 0
    captured = capsys.readouterr()
    assert (captured.out + captured.err).count(WARNING_TEXT) == 1
    assert f"{TRACK_HEADER}\n{WARNING_TEXT}\n" in captured.err
    assert AUTO_HEADER not in captured.out + captured.err
