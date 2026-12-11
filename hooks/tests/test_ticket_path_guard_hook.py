"""ticket-path-guard-hook 的路徑正規化測試。

Edit／Write 工具傳入絕對路徑；守衛須先剝除專案根再比對 .claude/tickets/，
否則絕對路徑恆放行。commit 階段（commit_content_guards）傳相對路徑，行為不變。
"""

import importlib.util
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

_HOOKS_DIR = Path(__file__).resolve().parent.parent
_TICKET_HOOKS_DIR = _HOOKS_DIR.parent / "skills" / "ticket" / "hooks"
for _p in (str(_HOOKS_DIR.parent), str(_HOOKS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_LOGGER = logging.getLogger("test-ticket-path-guard")
_FAKE_ROOT = "/tmp/fake-project-root"


@pytest.fixture
def guard(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "ticket_path_guard_under_test", _TICKET_HOOKS_DIR / "ticket-path-guard-hook.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "get_target_root", lambda _fp: Path(_FAKE_ROOT))
    return module


@pytest.mark.parametrize(
    "file_path",
    [
        f"{_FAKE_ROOT}/.claude/tickets/x.md",
        ".claude/tickets/x.md",
        "./.claude/tickets/x.md",
    ],
)
def test_forbidden_path_detected_absolute_and_relative(guard, file_path):
    assert guard.is_forbidden_ticket_path(file_path, _LOGGER) is True


@pytest.mark.parametrize(
    "file_path",
    [
        f"{_FAKE_ROOT}/docs/work-logs/v0.1.0/tickets/x.md",
        f"{_FAKE_ROOT}-other/.claude/tickets/x.md",
        "/elsewhere/.claude/tickets/x.md",
    ],
)
def test_non_forbidden_paths_allowed(guard, file_path):
    assert guard.is_forbidden_ticket_path(file_path, _LOGGER) is False


def test_absolute_write_denied(guard):
    allowed, _ = guard.check_write_permission(f"{_FAKE_ROOT}/.claude/tickets/x.md", _LOGGER)
    assert allowed is False


def test_absolute_edit_denied(guard):
    allowed, _ = guard.check_edit_permission(f"{_FAKE_ROOT}/.claude/tickets/x.md", _LOGGER)
    assert allowed is False


def test_correct_ticket_path_absolute_allowed(guard):
    allowed, _ = guard.check_write_permission(
        f"{_FAKE_ROOT}/docs/work-logs/v0.1.0/tickets/x.md", _LOGGER
    )
    assert allowed is True


# ----------------------------------------------------------------------------
# 跨 checkout：session 在主 checkout（CLAUDE_PROJECT_DIR=MAIN，cwd=MAIN），
# file_path 在同 repo 的 linked worktree。以 subprocess 實跑 hook，不 mock
# get_target_root；每個測試自建 tmp repo，不碰真實主 repo。
# ----------------------------------------------------------------------------

_HOOK = _TICKET_HOOKS_DIR / "ticket-path-guard-hook.py"


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k != "HOOK_TEST_ISOLATION"}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.com",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.com")
    env.update(extra)
    return env


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True,
                   capture_output=True, text=True, env=_clean_env())


def _init_repo(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    (path / "README.md").write_text("x")
    _git(path, "add", "README.md")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def world(tmp_path):
    base = tmp_path.resolve()
    main = _init_repo(base / "main")
    wt = base / "wt"
    _git(main, "worktree", "add", "-q", "-b", "feat", str(wt))
    other = _init_repo(base / "other")
    return main, wt, other


def _run_hook(file_path: Path, session_root: Path, tool: str = "Write") -> int:
    payload = {"tool_name": tool, "tool_input": {"file_path": str(file_path), "content": "x"}}
    proc = subprocess.run(
        [sys.executable, str(_HOOK)], input=json.dumps(payload),
        capture_output=True, text=True, cwd=str(session_root),
        env=_clean_env(CLAUDE_PROJECT_DIR=str(session_root)),
    )
    return proc.returncode


@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_worktree_forbidden_path_blocked_from_main_session(world, tool):
    """正向對照：修改前 worktree 內 .claude/tickets/ 絕對路徑恆放行，修改後被擋。"""
    main, wt, _ = world
    assert _run_hook(wt / ".claude/tickets/x.md", main, tool) == 2


def test_main_checkout_forbidden_path_still_blocked(world):
    """反向對照：file_path 在主 checkout 時判定同修改前。"""
    main, _, _ = world
    assert _run_hook(main / ".claude/tickets/x.md", main) == 2


def test_worktree_correct_ticket_path_allowed(world):
    main, wt, _ = world
    assert _run_hook(wt / "docs/work-logs/v0.1.0/tickets/x.md", main) == 0


def test_other_repo_path_unchanged(world):
    """跨 repo：他 repo 回退 session 根，不剝前綴，放行同修改前。"""
    main, _, other = world
    assert _run_hook(other / ".claude/tickets/x.md", main) == 0
