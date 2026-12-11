"""get_target_root：file_path 所屬 checkout 根解析（正向、反向對照、回退）。"""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from lib import hook_base  # noqa: E402


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, timeout=30)


def _init_repo(path):
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit",
         "--allow-empty", "-q", "-m", "init")
    return path.resolve()


@pytest.fixture
def repos(tmp_path, monkeypatch):
    main = _init_repo(tmp_path / "main")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", str(wt), "-b", "feat")
    other = _init_repo(tmp_path / "other")
    monkeypatch.setattr(hook_base, "get_project_root", lambda: main)
    return main, wt.resolve(), other


def test_same_repo_worktree_returns_worktree_root(repos):
    main, wt, _ = repos
    target = wt / ".claude" / "x.md"
    assert hook_base.get_target_root(str(target)) == wt


def test_file_in_main_checkout_returns_original_root(repos):
    main, _, _ = repos
    assert hook_base.get_target_root(str(main / "a" / "b.md")) == main


def test_other_repo_falls_back_and_logs(repos, caplog):
    main, _, other = repos
    with caplog.at_level(logging.INFO, logger="hook_base"):
        assert hook_base.get_target_root(str(other / "f.md")) == main
    assert "get_target_root" in caplog.text


def test_relative_path_falls_back_and_logs(repos, caplog):
    main, _, _ = repos
    with caplog.at_level(logging.INFO, logger="hook_base"):
        assert hook_base.get_target_root("rel/f.md") == main
    assert "非絕對路徑" in caplog.text


def test_non_repo_path_returns_root_without_stderr(repos, tmp_path, capsys):
    main, _, _ = repos
    plain = tmp_path / "plain"
    plain.mkdir()
    assert hook_base.get_target_root(str(plain / "f.md")) == main
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("exc", [OSError("boom"), ValueError("bad")])
def test_resolution_exception_falls_back_with_stderr(repos, monkeypatch, caplog, capsys, exc):
    main, wt, _ = repos

    def _boom(p):
        raise exc

    monkeypatch.setattr("lib.checkout_identity.owning_checkout_root", _boom)
    with caplog.at_level(logging.INFO, logger="hook_base"):
        assert hook_base.get_target_root(str(wt / "f.md")) == main
    assert "get_target_root" in capsys.readouterr().err
    assert "get_target_root" in caplog.text


def test_dotdot_path_is_normalized_first(repos):
    main, wt, _ = repos
    raw = str(main / "newdir" / ".." / ".." / "wt" / "f.md")
    assert hook_base.get_target_root(raw) == wt


def test_session_in_worktree_file_in_main_returns_main(repos, monkeypatch):
    main, wt, _ = repos
    monkeypatch.setattr(hook_base, "get_project_root", lambda: wt)
    assert hook_base.get_target_root(str(main / "a" / "b.md")) == main


def test_none_returns_project_root(repos):
    main, _, _ = repos
    assert hook_base.get_target_root(None) == main
