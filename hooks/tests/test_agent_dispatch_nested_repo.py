"""派發目標在巢狀子 repo linked worktree 時，派發守衛與票號驗證 hook 的放行判定。

以真實 git repo 建根 repo、其下的子 repo 與各種 worktree，兩支 hook 都以子程序執行。
每列斷言（派發守衛結束碼, 票號驗證結束碼），2 為擋下。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_HOOKS_DIR = Path(__file__).resolve().parents[2] / "skills" / "ticket" / "hooks"
_DISPATCH = _HOOKS_DIR / "agent-dispatch-validation-hook.py"
_TICKET = _HOOKS_DIR / "agent-ticket-validation-hook.py"

SUB_ONLY = "9.9.0-W1-001"
ROOT_ONLY = "9.9.0-W1-002"
BOTH = "9.9.0-W1-003"
NEITHER = "9.9.0-W1-004"

_ISOLATION_HINT = "請改為不帶 isolation"


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=str(cwd), check=True, capture_output=True, text=True,
    )


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", "main")
    (path / "CLAUDE.md").write_text("# fixture\n", encoding="utf-8")
    (path / "src").mkdir()
    (path / "src" / "a.py").write_text("A = 1\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "init")
    return path


def _add_ticket(repo: Path, ticket_id: str) -> None:
    target = repo / "docs" / "work-logs" / "v9" / "v9.9" / "v9.9.0" / "tickets"
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{ticket_id}.md").write_text(
        f"---\nid: {ticket_id}\ntype: IMP\nstatus: in_progress\n"
        "decision_tree_path:\n  entry_point: x\n"
        "where:\n  files:\n  - src/a.py\n---\n\n# Execution Log\n",
        encoding="utf-8",
    )


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    base = Path(os.path.realpath(tmp_path_factory.mktemp("nested")))
    root = _init_repo(base / "root")
    sub = _init_repo(root / "sub")
    (root / ".gitignore").write_text("sub/\n", encoding="utf-8")
    external = _init_repo(base / "external")

    paths = {
        "root": root,
        "sub": sub,
        "wt": root / "wt-sub",
        "protected": root / "wt-release",
        "outside": base / "wt-outside",
        "sibling": base / "wt-sibling",
        "external": base / "wt-external",
    }
    _git(sub, "worktree", "add", "-q", "-b", "feat/x", str(paths["wt"]))
    _git(sub, "worktree", "add", "-q", "-b", "release/1", str(paths["protected"]))
    _git(sub, "worktree", "add", "-q", "-b", "feat/out", str(paths["outside"]))
    _git(root, "worktree", "add", "-q", "-b", "feat/sib", str(paths["sibling"]))
    _git(external, "worktree", "add", "-q", "-b", "feat/ext", str(paths["external"]))

    _add_ticket(sub, SUB_ONLY)
    _add_ticket(root, ROOT_ONLY)
    _add_ticket(sub, BOTH)
    _add_ticket(root, BOTH)
    return paths


def _run(hook: Path, repos, prompt: str, isolation=None, path_prefix=None):
    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(repos["root"])
    env["HOOK_TEST_ISOLATION"] = "1"
    if path_prefix:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
    tool_input = {
        "subagent_type": "thyme-python-developer",
        "description": "d",
        "prompt": prompt,
    }
    if isolation:
        tool_input["isolation"] = isolation
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": tool_input}
    return subprocess.run(
        [sys.executable, str(hook)], input=json.dumps(payload), env=env,
        cwd=str(repos["root"]), capture_output=True, text=True, timeout=60,
    )


def _prompt(ticket_id: str, body: str) -> str:
    return f"Ticket: {ticket_id}\n{body}"


_CASES = {
    "sub_worktree": (SUB_ONLY, "修改 {wt}/src/a.py", (0, 0)),
    "with_allowed_companions": (
        SUB_ONLY,
        "修改{wt}/src/a.py，用 /ticket 收尾：CLAUDE_PROJECT_DIR={sub} ticket track append-log，"
        "參考 https://example.com/a/b 與 {root}/.claude/rules/x.md、.claude/rules/x.md，"
        "票面 {sub}/docs/work-logs/v9/v9.9/v9.9.0/tickets/9.9.0-W1-001.md",
        (0, 0),
    ),
    # 合格目標之外另有認不出的路徑寫法：一律擋
    "extra_relative_in_worktree_wording": (SUB_ONLY, "修改 {wt}/src/a.py 與 tests/test_a.py", (2, 2)),
    "extra_relative_root_file": (SUB_ONLY, "修改 {wt}/src/a.py，並修改根 repo 的 lib/core.py", (2, 2)),
    "extra_relative_sub_main": (SUB_ONLY, "修改 {wt}/src/a.py 與 sub/src/a.py", (2, 2)),
    "extra_relative_ticket_in_both": (BOTH, "修改 {wt}/src/a.py 與 lib/core.py", (2, 0)),
    "extra_env_variable": (SUB_ONLY, "修改 {wt}/src/a.py 與 $CLAUDE_PROJECT_DIR/src/a.py", (2, 2)),
    "extra_home_shorthand": (SUB_ONLY, "修改 {wt}/src/a.py 與 ~/project/app/src/a.py", (2, 2)),
    "extra_file_url": (SUB_ONLY, "修改 {wt}/src/a.py 與 file://{root}/src/a.py", (2, 2)),
    "extra_colon_joined": (SUB_ONLY, "設 PYTHONPATH={wt}/src:{root}/src 後修改兩處", (2, 2)),
    "extra_missing_top_directory": (
        SUB_ONLY, "修改 {wt}/src/a.py 與 /nonexistent-top-839/src/a.py", (2, 2),
    ),
    "extra_env_root_not_sub_repo": (
        SUB_ONLY, "修改 {wt}/src/a.py，再執行 CLAUDE_PROJECT_DIR={root}/src/a.py", (2, 2),
    ),
    "extra_glued_after_ascii": (SUB_ONLY, "修改 {wt}/src/a.py 與 root{root}/src/a.py", (2, 2)),
    "extra_relative_glued_after_cjk": (SUB_ONLY, "修改 {wt}/src/a.py並同步修改lib/core.py", (2, 2)),
    "sub_main_checkout": (SUB_ONLY, "修改 {sub}/src/a.py", (2, 2)),
    "protected_branch_worktree": (SUB_ONLY, "修改 {protected}/src/a.py", (2, 2)),
    "mixed_with_root_product": (SUB_ONLY, "修改 {wt}/src/a.py 與 {root}/src/a.py", (2, 2)),
    "mixed_root_product_adjacent_to_cjk": (
        SUB_ONLY, "修改 {wt}/src/a.py 並同步修改{root}/src/a.py", (2, 2),
    ),
    "mixed_root_product_after_url": (
        SUB_ONLY, "修改 {wt}/src/a.py，參考 https://example.com/a，{root}/src/a.py 也改", (2, 2),
    ),
    "root_sibling_worktree": (SUB_ONLY, "修改 {sibling}/src/a.py", (2, 2)),
    "external_repo_worktree": (SUB_ONLY, "修改 {external}/src/a.py", (2, 2)),
    "sub_worktree_outside_root": (SUB_ONLY, "修改 {outside}/src/a.py", (2, 2)),
    "ticket_id_only": (SUB_ONLY, "依票面實作", (2, 2)),
    "ticket_only_in_root_with_product": (ROOT_ONLY, "修改 {wt}/src/a.py", (2, 0)),
    "ticket_in_both": (BOTH, "修改 {wt}/src/a.py", (0, 0)),
    "ticket_in_neither": (NEITHER, "修改 {wt}/src/a.py", (0, 2)),
}


@pytest.mark.parametrize("name", list(_CASES))
def test_exit_codes(repos, name):
    ticket_id, body, expected = _CASES[name]
    prompt = _prompt(ticket_id, body.format(**repos))

    actual = tuple(_run(hook, repos, prompt).returncode for hook in (_DISPATCH, _TICKET))

    assert actual == expected


def test_missing_ticket_message_lists_both_stores(repos):
    result = _run(_TICKET, repos, _prompt(NEITHER, f"修改 {repos['wt']}/src/a.py"))

    assert f"子 repo 票庫 {repos['sub']}" in result.stderr
    assert "根 repo 票庫" in result.stderr


def test_isolation_on_nested_target_allows_with_hint(repos):
    result = _run(
        _DISPATCH, repos, _prompt(SUB_ONLY, f"修改 {repos['wt']}/src/a.py"), isolation="worktree"
    )

    assert result.returncode == 0
    assert _ISOLATION_HINT in result.stdout
    json.loads(result.stdout)


def test_isolation_on_root_target_has_no_hint(repos):
    result = _run(
        _DISPATCH, repos, _prompt(ROOT_ONLY, f"修改 {repos['root']}/src/a.py"), isolation="worktree"
    )

    assert result.returncode == 0
    assert _ISOLATION_HINT not in result.stdout


def test_block_message_describes_nested_dispatch(repos):
    result = _run(_DISPATCH, repos, _prompt(SUB_ONLY, f"修改 {repos['sub']}/src/a.py"))

    assert "子 repo 派發的目標請全部寫成該 worktree 內的絕對路徑" in result.stderr


# 只讓帶 project_root 的呼叫（子 repo 票庫）拋例外，根 repo 查詢照常
_RAISING_SHIM = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location("ticket_hook", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
name = sys.argv[2]
original = getattr(module, name)

def raising(*args, **kwargs):
    if kwargs.get("project_root") is not None:
        raise OSError("injected")
    return original(*args, **kwargs)

setattr(module, name, raising)
sys.exit(module.main())
"""


@pytest.mark.parametrize("target", ["find_ticket_file", "validate_ticket_unified"])
@pytest.mark.parametrize("ticket_id, expected", [(BOTH, 0), (SUB_ONLY, 2)])
def test_nested_store_query_error_falls_back_to_root_store(repos, target, ticket_id, expected):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repos["root"]), HOOK_TEST_ISOLATION="1")
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": {
            "subagent_type": "thyme-python-developer",
            "description": "d",
            "prompt": _prompt(ticket_id, f"修改 {repos['wt']}/src/a.py"),
        },
    }

    result = subprocess.run(
        [sys.executable, "-c", _RAISING_SHIM, str(_TICKET), target], input=json.dumps(payload),
        env=env, cwd=str(repos["root"]), capture_output=True, text=True, timeout=60,
    )

    assert result.returncode == expected, result.stderr
    assert "只查根 repo 票庫" in result.stderr


def test_branch_query_failure_still_blocks(repos, tmp_path):
    fake = tmp_path / "git"
    fake.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)

    prompt = _prompt(SUB_ONLY, f"修改 {repos['wt']}/src/a.py")

    result = _run(_DISPATCH, repos, prompt, path_prefix=str(tmp_path))
    ticket_result = _run(_TICKET, repos, prompt, path_prefix=str(tmp_path))

    assert (result.returncode, ticket_result.returncode) == (2, 2)
    logs = repos["root"] / ".claude" / "hook-logs" / "agent-dispatch-validation"
    assert any("分支查詢失敗" in p.read_text(encoding="utf-8") for p in logs.glob("*.log"))
