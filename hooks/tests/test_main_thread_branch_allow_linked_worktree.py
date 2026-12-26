"""
Test: main-thread-edit-restriction-hook 開發分支放行只在 linked worktree 內成立

驗證：
1. 主 checkout 切到 feat 分支，編輯 lib/ 仍被擋（正向對照：修前此輸入被放行）
2. linked worktree（feat 分支）內編輯 lib/ 照常放行；session 以該 worktree
   為專案根，排除跨專案放行遮蔽分支放行
3. 目標檔案上層目錄尚未建立（Write 新目錄）：worktree 內放行、主 checkout 仍擋
4. _linked_worktree_root：主 checkout、無 commondir 的 gitlink（submodule 形態）、
   相對路徑皆為 None

隔離：每個測試自建 tmp git repo；git 子行程明確傳入去除 GIT_* 的 env；
CLAUDE_PROJECT_DIR 以 monkeypatch 設定（function scope）。
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(HOOKS_DIR.parent))

from lib import path_permission  # noqa: E402


def _load_hook():
    spec = importlib.util.spec_from_file_location(
        "main_thread_edit_restriction_branch", HOOKS_DIR / "main-thread-edit-restriction-hook.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = _load_hook()


def _git_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
    )
    return env


def _git(cwd: Path, *args):
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True, capture_output=True, text=True, env=_git_env(),
    )


@pytest.fixture
def repo(tmp_path):
    """主 checkout 在 feat/x 分支，另有 linked worktree 在 feat/y 分支。"""
    main = (tmp_path / "main").resolve()
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    (main / "lib").mkdir()
    (main / "lib" / "a.dart").write_text("")
    _git(main, "add", "lib/a.dart")
    _git(main, "commit", "-q", "-m", "init")
    _git(main, "checkout", "-q", "-b", "feat/x")
    wt = (tmp_path / "wt").resolve()
    _git(main, "worktree", "add", "-q", "-b", "feat/y", str(wt))
    return main, wt


def _run(file_path: str, session_root: Path, monkeypatch) -> int:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(session_root))
    payload = {"tool_name": "Edit", "tool_input": {"file_path": file_path}}
    with patch("sys.stdin", io.StringIO(json.dumps(payload))), \
            patch.object(hook, "is_subagent_environment", return_value=False), \
            patch.object(hook, "get_project_root", return_value=str(session_root)), \
            patch.object(hook, "_check_dispatch_warning", return_value=""):
        return hook.main()


def test_main_checkout_feat_branch_lib_blocked(repo, monkeypatch):
    # E2 正向對照：主 checkout 開 feat 分支不再放行
    main, _ = repo
    assert _run(str(main / "lib" / "a.dart"), main, monkeypatch) == hook.EXIT_BLOCK


def test_linked_worktree_feat_branch_lib_allowed(repo, monkeypatch):
    _, wt = repo
    assert _run(str(wt / "lib" / "a.dart"), wt, monkeypatch) == hook.EXIT_ALLOW


def test_linked_worktree_new_dir_allowed(repo, monkeypatch):
    # Write 到 worktree 內尚未建立的目錄：分支須以 worktree 根查詢
    _, wt = repo
    assert _run(str(wt / "newdir" / "sub" / "b.dart"), wt, monkeypatch) == hook.EXIT_ALLOW


def test_main_checkout_new_dir_blocked(repo, monkeypatch):
    # E2 正向對照：主 checkout 尚未建立的目錄仍擋
    main, _ = repo
    assert _run(str(main / "newdir" / "b.dart"), main, monkeypatch) == hook.EXIT_BLOCK


def test_linked_worktree_detection(repo, tmp_path):
    main, wt = repo
    assert hook._linked_worktree_root(str(wt / "lib" / "a.dart")) == str(wt)
    assert hook._linked_worktree_root(str(wt / "no" / "such" / "a.dart")) == str(wt)
    assert hook._linked_worktree_root(str(main / "lib" / "a.dart")) is None
    assert hook._linked_worktree_root("lib/a.dart") is None
    assert hook._linked_worktree_root("") is None


def test_gitlink_without_commondir_is_not_linked_worktree(tmp_path):
    # submodule 形態：.git 為 gitlink 檔，指向的目錄沒有 commondir
    sub = (tmp_path / "sub").resolve()
    (sub / "lib").mkdir(parents=True)
    moddir = tmp_path / "modules" / "sub"
    moddir.mkdir(parents=True)
    (sub / ".git").write_text(f"gitdir: {moddir}\n")
    assert hook._linked_worktree_root(str(sub / "lib" / "a.dart")) is None


# ---------- 3.9.0-W1-006.1：主 checkout 對 .claude/lib、.claude/hooks 的 .py 一律 deny ----------

def _run_as(file_path: str, session_root: Path, monkeypatch, subagent: bool = False,
            tool: str = "Edit") -> int:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(session_root))
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    payload = {"tool_name": tool, "tool_input": {key: file_path}}
    with patch("sys.stdin", io.StringIO(json.dumps(payload))), \
            patch.object(hook, "is_subagent_environment", return_value=subagent), \
            patch.object(hook, "get_project_root", return_value=str(session_root)), \
            patch.object(hook, "_check_dispatch_warning", return_value=""):
        return hook.main()


CORE_PY = [".claude/lib/x.py", ".claude/hooks/x.py", ".claude/hooks/tests/t.py",
           ".claude/skills/x/y.py"]


@pytest.mark.parametrize("rel", CORE_PY)
@pytest.mark.parametrize("subagent", [False, True])
def test_main_checkout_core_py_denied(repo, monkeypatch, rel, subagent):
    main, _ = repo
    assert _run_as(str(main / rel), main, monkeypatch, subagent) == hook.EXIT_BLOCK


@pytest.mark.parametrize("rel", CORE_PY)
@pytest.mark.parametrize("subagent", [False, True])
def test_linked_worktree_core_py_allowed(repo, monkeypatch, rel, subagent):
    # E2 對照：同相對路徑於 linked worktree 放行
    _, wt = repo
    assert _run_as(str(wt / rel), wt, monkeypatch, subagent) == hook.EXIT_ALLOW


def test_main_checkout_core_py_denied_from_worktree_session(repo, monkeypatch):
    # session 在 worktree、目標卻是主 checkout 的 lib：仍 deny
    main, wt = repo
    assert _run_as(str(main / ".claude/lib/x.py"), wt, monkeypatch) == hook.EXIT_BLOCK


def test_main_checkout_notebook_edit_core_py_denied(repo, monkeypatch):
    main, _ = repo
    assert _run_as(str(main / ".claude/hooks/x.py"), main, monkeypatch, tool="NotebookEdit") == hook.EXIT_BLOCK


@pytest.mark.parametrize("rel", [".claude/rules/a.md", ".claude/skills/x/SKILL.md", ".claude/hooks/x.md",
                                 ".claude/pm-rules/p.md"])
def test_main_checkout_scope_not_overflowed(repo, monkeypatch, rel):
    # 範圍不外溢：非 lib/hooks 的 .py、hooks 下非 .py 維持放行
    main, _ = repo
    assert _run_as(str(main / rel), main, monkeypatch) == hook.EXIT_ALLOW


def test_scenario_c_same_repo_other_checkout_src_denied(repo, monkeypatch):
    # 同 repo 的另一個 checkout 不算跨專案：套用 path_permission（src/ 非白名單）。
    # session 根為 linked worktree，目標在主 checkout
    main, wt = repo
    (main / "src").mkdir(exist_ok=True)
    assert _run_as(str(main / "src" / "x.py"), wt, monkeypatch) == hook.EXIT_BLOCK


def test_other_repo_path_still_cross_project_allowed(repo, tmp_path, monkeypatch):
    main, wt = repo
    other = (tmp_path / "other").resolve()
    (other / "src").mkdir(parents=True)
    _git(other, "init", "-q", "-b", "main")
    assert _run_as(str(other / "src" / "y.py"), wt, monkeypatch) == hook.EXIT_ALLOW


def test_same_repo_unresolvable_keeps_cross_project_allow(repo, tmp_path, monkeypatch):
    main, wt = repo
    other = (tmp_path / "other2").resolve()
    (other / "src").mkdir(parents=True)
    _git(other, "init", "-q", "-b", "main")
    with patch.object(hook, "same_repo", return_value=False):
        assert _run_as(str(other / "src" / "y.py"), main, monkeypatch) == hook.EXIT_ALLOW


def test_deny_message_has_escape_and_worktree_guidance(repo, monkeypatch, capsys):
    main, _ = repo
    _run_as(str(main / ".claude/lib/x.py"), main, monkeypatch)
    out = capsys.readouterr().out
    assert "!" in out and "/worktree create" in out


# ---------- 3.9.0-W1-006.2：serena 寫入工具的覆蓋 ----------

def _run_serena(tool: str, path: str, session_root: Path, monkeypatch) -> int:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(session_root))
    spec = importlib.util.spec_from_file_location(
        "mcp_guard_for_core_py", HOOKS_DIR / "mcp-write-tool-on-text-file-guard-hook.py"
    )
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    payload = {"tool_name": tool, "tool_input": {"relative_path": path}}
    with patch("sys.stdin", io.StringIO(json.dumps(payload))):
        return guard.main()


SERENA_TOOLS = ["mcp__serena__replace_content", "mcp__serena__replace_symbol_body",
                "mcp__serena__insert_after_symbol", "mcp__serena__insert_before_symbol",
                "mcp__serena__safe_delete_symbol", "mcp__serena__create_text_file",
                "mcp__serena__rename_symbol",
                "mcp__plugin_serena_serena__replace_content",
                "mcp__plugin_serena_serena__create_text_file"]


@pytest.mark.parametrize("tool", SERENA_TOOLS)
@pytest.mark.parametrize("rel", [".claude/lib/x.py", ".claude/hooks/x.py"])
def test_main_checkout_serena_core_py_denied(repo, monkeypatch, tool, rel):
    main, _ = repo
    assert _run_serena(tool, rel, main, monkeypatch) == 2
    assert _run_serena(tool, str(main / rel), main, monkeypatch) == 2


@pytest.mark.parametrize("tool", SERENA_TOOLS)
def test_linked_worktree_serena_core_py_allowed(repo, monkeypatch, tool):
    # E2 對照：同 payload 於 linked worktree 放行
    _, wt = repo
    assert _run_serena(tool, ".claude/lib/x.py", wt, monkeypatch) == 0
    assert _run_serena(tool, str(wt / ".claude/lib/x.py"), wt, monkeypatch) == 0


def test_main_checkout_serena_other_py_allowed(repo, monkeypatch):
    main, _ = repo
    assert _run_serena("mcp__serena__replace_content", "src/x.py", main, monkeypatch) == 0


# ---------- 3.9.0-W1-006.4：repo 外路徑預設拒絕訊息附 ! 前綴指引 ----------

def test_outside_any_repo_denied_with_bang_hint(repo, tmp_path, monkeypatch, capsys):
    main, _ = repo
    outside = (tmp_path / "plain").resolve()
    outside.mkdir()
    assert _run_as(str(outside / ".zshrc"), main, monkeypatch) == hook.EXIT_BLOCK
    out = capsys.readouterr().out
    assert "不屬任何 git repo" in out and "! 前綴" in out


def test_in_repo_src_denied_message_unchanged(repo, monkeypatch, capsys):
    # E2 正向對照：repo 內 src 路徑同樣 rc=2，但訊息不含 repo 外指引
    main, _ = repo
    assert _run_as(str(main / "src" / "x.py"), main, monkeypatch) == hook.EXIT_BLOCK
    out = capsys.readouterr().out
    assert "預設拒絕" in out and "不屬任何 git repo" not in out and "! 前綴" not in out


# ---------- 3.11.0-W1-810：主線程可寫專案外的 session 暫存區 ----------

@pytest.fixture
def scratch(tmp_path):
    """系統暫存根下含 scratchpad 目錄段、且不屬任何 git repo 的目錄。"""
    path = (tmp_path / "session" / "scratchpad").resolve()
    path.mkdir(parents=True)
    return path


@pytest.mark.parametrize("name", ["a.md", "a.dart", "sub/dir/b.md"])
@pytest.mark.parametrize("tool", ["Write", "Edit", "NotebookEdit"])
def test_session_scratch_write_allowed(repo, scratch, monkeypatch, tool, name):
    main, _ = repo
    assert _run_as(str(scratch / name), main, monkeypatch, tool=tool) == hook.EXIT_ALLOW


@pytest.mark.parametrize("name", ["a.md", "a.dart"])
def test_temp_root_without_scratchpad_segment_denied(repo, tmp_path, monkeypatch, name):
    # E2 正向對照：暫存根下但沒有 scratchpad 目錄段（檔名叫 scratchpad 不算）
    main, _ = repo
    plain = (tmp_path / "plain").resolve()
    plain.mkdir()
    assert _run_as(str(plain / name), main, monkeypatch) == hook.EXIT_BLOCK
    assert _run_as(str(plain / "scratchpad"), main, monkeypatch) == hook.EXIT_BLOCK


@pytest.mark.parametrize("path", ["~/scratchpad/a.md", "~/scratchpad/a.dart",
                                  "/no-such-root-w1-810/scratchpad/a.md"])
def test_scratchpad_outside_temp_roots_denied(repo, monkeypatch, path):
    main, _ = repo
    assert _run_as(os.path.expanduser(path), main, monkeypatch) == hook.EXIT_BLOCK


@pytest.mark.parametrize("rel", ["lib/a.dart", "test/a.dart"])
def test_project_program_files_still_denied(repo, monkeypatch, rel):
    # 專案本身位於暫存根下，含 scratchpad 段也不放行（屬 git repo）
    main, _ = repo
    assert _run_as(str(main / rel), main, monkeypatch) == hook.EXIT_BLOCK
    assert _run_as(str(main / "scratchpad" / "a.dart"), main, monkeypatch) == hook.EXIT_BLOCK


def test_symlink_from_scratch_into_project_lib_denied(repo, scratch, monkeypatch):
    main, _ = repo
    (scratch / "link").symlink_to(main / "lib")
    assert _run_as(str(scratch / "link" / "a.dart"), main, monkeypatch) == hook.EXIT_BLOCK


def test_relative_and_dotdot_paths_are_not_scratch(repo, scratch):
    main, _ = repo
    assert path_permission.is_session_scratch_path("scratchpad/a.md") is False
    escaped = f"{scratch}/../../main/lib/a.dart"
    assert path_permission.is_session_scratch_path(escaped) is False


@pytest.mark.parametrize("name", ["a.md", "a.dart"])
def test_check_file_permission_allows_session_scratch(scratch, name):
    allowed, reason = path_permission.check_file_permission(str(scratch / name), MagicMock())
    assert allowed and "session 暫存區" in reason


@pytest.mark.parametrize("target,error", [
    ("lib.path_permission.find_target_repo", OSError("boom")),
    ("lib.path_permission.os.path.realpath", ValueError("boom")),
])
def test_session_scratch_resolution_error_returns_false_with_warning(scratch, monkeypatch, target, error):
    def _raise(*args, **kwargs):
        raise error

    monkeypatch.setattr(target, _raise)
    logger = MagicMock()
    assert path_permission.is_session_scratch_path(str(scratch / "a.md"), logger) is False
    assert "boom" in str(logger.warning.call_args)


@pytest.mark.parametrize("rel,expected", [("scratchpad/a.dart", 0), ("other/a.dart", 2)])
def test_bash_guard_process_scratch_dart(tmp_path, rel, expected):
    # 守衛進程實跑：session 在 main 分支（不走開發分支跳過）
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    _git(project, "init", "-q", "-b", "main")
    target = (tmp_path / "session").resolve() / rel
    target.parent.mkdir(parents=True)
    env = _git_env()
    env["CLAUDE_PROJECT_DIR"] = str(project)
    payload = {"tool_name": "Bash", "cwd": str(project),
               "tool_input": {"command": f"echo x > {target}"}}
    result = subprocess.run(
        [sys.executable, str(HOOKS_DIR / "bash-write-boundary-guard-hook.py")],
        input=json.dumps(payload), capture_output=True, text=True, env=env, cwd=str(project),
    )
    assert result.returncode == expected, result.stdout + result.stderr
