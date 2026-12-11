"""
merge 寫入 main 後同步共用 index 遇 index.lock 的重試與失敗警告（3.9.0-W1-021）

以人為建立的 .git/index.lock 模擬：退避期間移除鎖 = 重試成功；鎖不移除 = 最終失敗，
須輸出「勿裸 commit」與復原步驟並寫入 worktree-merge.log。
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import merge_cas as mc  # noqa: E402


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def commit_file(repo, name, text, msg):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-m", msg)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "a\n", "base a")
    commit_file(r, "b.txt", "b\n", "base b")
    git(r, "checkout", "-b", "feat")
    commit_file(r, "b.txt", "b-feat\n", "feat b")
    git(r, "checkout", "main")
    return r


def test_lock_released_during_backoff_retry_succeeds(repo, monkeypatch):
    lock = repo / ".git" / "index.lock"
    lock.write_text("")
    sleeps = []

    def release(seconds):
        sleeps.append(seconds)
        lock.unlink(missing_ok=True)

    monkeypatch.setattr(mc, "_sleep", release)

    out = mc.merge_branch_cas("feat", repo=str(repo))

    assert out.ok and sleeps, "同步應至少退避一次"
    assert out.synced == ["b.txt"] and out.skipped == []
    assert git(repo, "status", "--porcelain") == ""


def test_persistent_lock_warns_no_bare_commit_and_logs(repo, monkeypatch, capsys):
    (repo / ".git" / "index.lock").write_text("")
    monkeypatch.setattr(mc, "_sleep", lambda _s: None)

    out = mc.merge_branch_cas("feat", repo=str(repo))

    assert out.ok and out.synced == [] and "b.txt" in out.skipped
    err = capsys.readouterr().err
    assert "勿裸 commit" in err and "git restore" in err
    log = (repo / ".claude" / "logs" / "worktree-merge.log").read_text()
    assert "勿裸 commit" in log
