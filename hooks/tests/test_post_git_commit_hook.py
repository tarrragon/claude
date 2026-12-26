"""
test_post_git_commit_hook.py

驗證 post-git-commit-hook.py 的背景 fetch 逾時改走 lib 溫和終止函式
（先 SIGTERM、寬限後才 SIGKILL），而非 subprocess.run 逾時直接 SIGKILL。
"""

import importlib.util
import logging
import subprocess
import sys
from pathlib import Path

import pytest


HOOK_PATH = Path(__file__).resolve().parent.parent / "post-git-commit-hook.py"
COMMIT_STDOUT = "[main abc1234] feat: x\n 1 file changed"


def _load_hook_module():
    """以動態 import 載入 post-git-commit-hook.py（含 hyphen 無法直接 import）。"""
    spec = importlib.util.spec_from_file_location("post_git_commit_hook", HOOK_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["post_git_commit_hook"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def hook_module():
    return _load_hook_module()


@pytest.fixture
def logger():
    return logging.getLogger("test-post-git-commit-hook")


def _input_data():
    return {"tool_response": {"stdout": COMMIT_STDOUT}}


def test_fetch_uses_graceful_timeout(hook_module, logger, monkeypatch):
    calls = []

    def fake(args, timeout, **kwargs):
        calls.append((args, timeout))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(hook_module, "run_with_graceful_timeout", fake)
    hook_module.run_background_fetch(_input_data(), {}, logger)

    assert calls == [(["git", "fetch", "--quiet", "--all"], 4)]


def test_fetch_timeout_warns_and_does_not_raise(hook_module, logger, monkeypatch, capsys):
    def fake(args, timeout, **kwargs):
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(hook_module, "run_with_graceful_timeout", fake)
    hook_module.run_background_fetch(_input_data(), {}, logger)

    assert "git fetch timeout after 4s" in capsys.readouterr().err


def test_fetch_timeout_sends_sigterm_first(hook_module, logger, monkeypatch):
    """真實 lib 路徑：逾時時整個群組先收到 SIGTERM。"""
    sent = []
    import lib.git_utils as git_utils

    real = git_utils._signal_process_group

    def spy(proc, sig):
        sent.append(sig)
        real(proc, sig)

    monkeypatch.setattr(git_utils, "_signal_process_group", spy)
    monkeypatch.setattr(hook_module, "FETCH_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(hook_module, "FETCH_ARGS", ["sleep", "30"])
    hook_module.run_background_fetch(_input_data(), {}, logger)

    import signal

    assert sent and sent[0] == signal.SIGTERM
    assert signal.SIGKILL not in sent


def test_fetch_skipped_when_commit_failed(hook_module, logger, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("不應呼叫 fetch")

    monkeypatch.setattr(hook_module, "run_with_graceful_timeout", boom)
    hook_module.run_background_fetch({"tool_response": {"stdout": ""}}, {}, logger)


# ----------------------------------------------------------------------------
# CHANGELOG 檢查：合併 commit、根 commit、git 失敗（真實 git repo）
# ----------------------------------------------------------------------------

MERGE_FILES = {".claude/rules/a.md": "甲\n乙\n丙\n", "CHANGELOG.md": "log\n"}


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True,
    )


def _build_repo(repo, files, as_merge):
    """同一批變更以一般 commit 或合併 commit（merge --no-commit 加 commit）進入 HEAD。"""
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "seed.txt")
    _git(repo, "commit", "-q", "-m", "seed")
    if as_merge:
        _git(repo, "checkout", "-q", "-b", "wt")
    for rel, content in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        _git(repo, "add", "--", rel)
    _git(repo, "commit", "-q", "-m", "change")
    if as_merge:
        _git(repo, "checkout", "-q", "main")
        _git(repo, "merge", "-q", "--no-ff", "--no-commit", "wt")
        _git(repo, "commit", "-q", "-m", "merge wt")
    return repo


@pytest.mark.parametrize("as_merge", [False, True], ids=["ordinary", "merge"])
def test_changelog_detected_for_merge_and_ordinary(hook_module, logger, tmp_path, as_merge):
    repo = _build_repo(tmp_path / "r", MERGE_FILES, as_merge)
    assert hook_module._changelog_in_commit(repo, logger) is True


def test_changelog_detected_in_root_commit(hook_module, logger, tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "CHANGELOG.md").write_text("log\n", encoding="utf-8")
    _git(repo, "add", "CHANGELOG.md")
    _git(repo, "commit", "-q", "-m", "feat: first")
    assert hook_module._changelog_in_commit(repo, logger) is True


def test_git_failure_gives_no_changelog_reminder_but_warns(
        hook_module, logger, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(hook_module, "get_project_root", lambda: tmp_path)
    monkeypatch.delenv("VERSION_RELEASE_SCRIPT", raising=False)
    assert hook_module._changelog_in_commit(tmp_path, logger) is None
    caplog.clear()
    assert hook_module.check_changelog_update(
        _input_data(), {"command": 'git commit -m "feat: x"'}, logger) is None
    assert any(r.levelno == logging.WARNING for r in caplog.records)
