"""共用 index 同步失敗時的待補標記與補同步（真實 git repo）。"""

import importlib.util
import logging
import shutil
import subprocess
from pathlib import Path

import pytest

from ticket_system.lib import git_ops, git_utils, pending_commit

_HOOK_FILE = (
    Path(__file__).resolve().parent.parent / "hooks" / "ticket-md-auto-commit-hook.py"
)
_spec = importlib.util.spec_from_file_location("tmac_index_sync", _HOOK_FILE)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def _git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    # 撞鎖重試的退避秒數與本檔判準無關
    monkeypatch.setattr(git_ops, "_RETRY_WAIT_SECONDS", 0)
    monkeypatch.setattr(git_utils.time, "sleep", lambda _s: None)
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    for name in ("a.md", "b.md"):
        (root / name).write_text("v1\n", encoding="utf-8")
    _git(root, "add", "a.md", "b.md")
    _git(root, "commit", "-qm", "init")
    monkeypatch.chdir(root)
    return root


def _commit(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8")
    result = git_ops.commit_files_isolated([str(repo / name)], f"update {name}", cwd=str(repo))
    assert result["status"] == "committed", result
    return result


def _commit_while_locked(repo, name, text):
    lock = repo / ".git" / "index.lock"
    lock.touch()
    try:
        return _commit(repo, name, text)
    finally:
        lock.unlink()


def _markers(repo):
    return [p.name for p, _ in pending_commit.list_markers(cwd=str(repo))]


def _staged(repo):
    return _git(repo, "diff", "--cached", "--name-only").split()


def _sync_marker(root):
    assert pending_commit.write(
        "a", [str(root / "a.md")], "m",
        kind=pending_commit.KIND_INDEX_SYNC, repo=str(root),
    )


class TestMarker:
    def test_failed_sync_leaves_marker(self, repo):
        result = _commit_while_locked(repo, "a.md", "v2\n")
        assert result["index_sync_failed"] == ["a.md"]
        assert _markers(repo) == ["a-index-sync.json"]
        assert _staged(repo) == ["a.md"]
        # 無 message：舊版讀取端拒收，不會拿它提交
        [(_, marker)] = pending_commit.list_markers(cwd=str(repo))
        assert "message" not in marker

    def test_next_commit_of_other_file_clears_residue(self, repo):
        _commit_while_locked(repo, "a.md", "v2\n")
        _commit(repo, "b.md", "v2\n")
        assert _staged(repo) == []
        assert _markers(repo) == []

    def test_successful_sync_leaves_no_marker(self, repo):
        _commit(repo, "a.md", "v2\n")
        assert _markers(repo) == []

    def test_same_stem_merges_paths(self, repo):
        _commit_while_locked(repo, "a.md", "v2\n")
        _commit_while_locked(repo, "a.md", "v3\n")
        assert _markers(repo) == ["a-index-sync.json"]
        git_ops.resync_pending_index(str(repo))
        assert _staged(repo) == []


class TestResync:
    def test_foreign_staged_content_is_kept(self, repo, capsys):
        _commit_while_locked(repo, "a.md", "v2\n")
        (repo / "a.md").write_text("foreign\n", encoding="utf-8")
        _git(repo, "add", "a.md")
        assert git_ops.resync_pending_index(str(repo)) == ["a-index-sync.json"]
        assert _git(repo, "show", ":a.md") == "foreign\n"
        assert "未覆寫" in capsys.readouterr().err

    def test_still_locked_keeps_marker(self, repo):
        _commit_while_locked(repo, "a.md", "v2\n")
        (repo / ".git" / "index.lock").touch()
        assert git_ops.resync_pending_index(str(repo)) == []
        assert _markers(repo) == ["a-index-sync.json"]

    def test_marker_of_removed_worktree_is_deleted(self, repo, tmp_path):
        wt = tmp_path.resolve() / "wt"
        _git(repo, "worktree", "add", "-q", str(wt))
        _sync_marker(wt)
        shutil.rmtree(wt)
        assert git_ops.resync_pending_index(str(repo)) == ["a-index-sync.json"]
        assert _markers(repo) == []

    def test_other_checkout_marker_is_not_merged_or_processed(self, repo, tmp_path):
        wt = tmp_path.resolve() / "wt"
        _git(repo, "worktree", "add", "-q", str(wt))
        _sync_marker(wt)
        _sync_marker(repo)
        assert len(_markers(repo)) == 2
        assert len(git_ops.resync_pending_index(str(repo))) == 1
        [(_, left)] = pending_commit.list_markers(cwd=str(repo))
        assert (left["repo"], left["paths"]) == (str(wt), [str(wt / "a.md")])


    def test_unprocessable_marker_is_kept_and_reported(self, repo, monkeypatch, capsys):
        _commit_while_locked(repo, "a.md", "v2\n")

        def boom(*_a, **_kw):
            raise RuntimeError("boom")

        monkeypatch.setattr(git_ops, "_sync_shared_index_after_commit", boom)
        assert git_ops.resync_pending_index(str(repo)) == []
        assert _markers(repo) == ["a-index-sync.json"]
        assert "待補標記處理失敗" in capsys.readouterr().err


class TestStopHook:
    def test_stop_clears_residue_without_committing(self, repo, monkeypatch, capsys):
        _commit_while_locked(repo, "a.md", "v2\n")
        head = _git(repo, "rev-parse", "HEAD")
        (repo / "a.md").write_text("in progress\n", encoding="utf-8")
        monkeypatch.setattr(hook, "has_active_background_agents", lambda *a: True)
        monkeypatch.setattr(hook, "setup_hook_logging", lambda _n: logging.getLogger("t"))
        assert hook.main() == 0
        assert _staged(repo) == []
        assert _markers(repo) == []
        assert _git(repo, "rev-parse", "HEAD") == head
        assert "待補標記已結清" in capsys.readouterr().err
