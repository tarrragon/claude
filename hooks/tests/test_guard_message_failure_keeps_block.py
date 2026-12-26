"""守衛判定為阻擋後，組訊息函式拋例外時仍須阻擋（IMP-LLM-008）。

每個案例以 run_hook_safely 走守衛原本的入口；「阻擋」= 結束碼 2，
或 stdout JSON 的 permissionDecision 為 deny。
"""

import importlib.util
import io
import json
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HOOKS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = HOOKS_DIR.parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(HOOKS_DIR.parent))

from blocking_hook_list import (  # noqa: E402
    calls_function,
    is_blocking_source,
    list_blocking_pretooluse_hooks,
)
from lib import run_hook_safely  # noqa: E402

GENERIC_FALLBACK = "此命令被擋下，理由產生失敗，見 hook 日誌。不要換寫法重試。"
TEST_FALLBACK = "偵測到會繞過本機名額閘門的測試或編譯命令。請以 run-with-timeout.py 包裝後執行。"
MERGE_FALLBACK = "偵測到以 run-with-timeout 包裝的 worktree merge。請去掉包裝直接執行。"
WRAPPED_MERGE = (
    "python3 .claude/scripts/run-with-timeout.py 600 -- "
    "worktree merge 1.0.0-W1-001"
)


def _load(file_name):
    name = "guard_msg_" + file_name.replace("-", "_").replace(".py", "")
    spec = importlib.util.spec_from_file_location(name, HOOKS_DIR / file_name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """含一個未提交檔案的暫存 git repo。"""
    path = tmp_path_factory.mktemp("guard_repo")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / "dirty.txt").write_text("x", encoding="utf-8")
    return path


def _run(module, payload, monkeypatch, capsys):
    """回傳 (是否阻擋, 理由文字, stderr)。"""
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    if hasattr(module, "check_flutter_sdk"):
        monkeypatch.setattr(module, "check_flutter_sdk", lambda: (True, "ok"))
    capsys.readouterr()
    code = run_hook_safely(module.main, "guard-message-failure-test")
    out, err = capsys.readouterr()
    specific = {}
    if out.strip():
        specific = json.loads(out).get("hookSpecificOutput", {})
    if specific.get("permissionDecision") == "deny":
        return True, specific.get("permissionDecisionReason", ""), err
    if code == 2:
        return True, err, err
    return False, "", err


def _bash(command, repo):
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo)}


def _boom(*args, **kwargs):
    raise RuntimeError("組訊息故障注入")


# (案例名, hook 檔, 失敗注入點, 命令或 payload, 預期固定文字)
_CASES = [
    ("pre-test-mcp", "pre-test-hook.py", "_flutter_test_rewrite", None, TEST_FALLBACK),
    ("pre-test-wrapped-form", "pre-test-hook.py", "_wrapped_form", "flutter test", TEST_FALLBACK),
    ("pre-test-shlex-join", "pre-test-hook.py", "shlex.join", WRAPPED_MERGE, MERGE_FALLBACK),
    ("edit-sed-warning", "bash-edit-guard-hook.py", "_print_warning_message",
     "cd /usr/lib && sed -i s/a/b/ f", "裸 cd"),
    ("edit-bare-cd-warning", "bash-edit-guard-hook.py", "_bare_cd_warning_message",
     "cd /usr/lib", "裸 cd"),
    ("edit-ticket-md", "bash-edit-guard-hook.py", "_ticket_md_deny_reason",
     "echo x > docs/work-logs/v1/v1.0/v1.0.0/tickets/a.md", GENERIC_FALLBACK),
    ("edit-bare-cd-reason", "bash-edit-guard-hook.py", "_bare_cd_deny_reason",
     "cd /usr/lib", GENERIC_FALLBACK),
    ("add-deny", "bash-git-add-broad-guard-hook.py", "_build_deny_message",
     "git add -A", GENERIC_FALLBACK),
    ("add-unknown-dir", "bash-git-add-broad-guard-hook.py", "_build_unknown_dir_message",
     'git -C "$X" add -A', GENERIC_FALLBACK),
    ("add-status-failure", "bash-git-add-broad-guard-hook.py", "_build_status_failure_message",
     "git -C /nonexistent add -A", GENERIC_FALLBACK),
    ("pkill", "global-pkill-guard-hook.py", "_message", "pkill -f python", GENERIC_FALLBACK),
]


def _payload(command, repo):
    if command is None:
        return {"tool_name": "mcp__dart__run_tests", "tool_input": {}, "cwd": str(repo)}
    return _bash(command, repo)


def _inject(module, target, monkeypatch):
    if target == "shlex.join":
        monkeypatch.setattr(module, "shlex", SimpleNamespace(join=_boom, quote=shlex.quote))
    else:
        monkeypatch.setattr(module, target, _boom)


@pytest.mark.parametrize(
    "file_name,target,command,expected",
    [case[1:] for case in _CASES], ids=[case[0] for case in _CASES],
)
def test_message_failure_keeps_block(
    file_name, target, command, expected, repo, monkeypatch, capsys
):
    module = _load(file_name)
    _inject(module, target, monkeypatch)
    blocked, reason, err = _run(module, _payload(command, repo), monkeypatch, capsys)
    assert blocked
    assert expected in reason
    assert "訊息組裝失敗" in err


@pytest.mark.parametrize(
    "file_name,command",
    [
        ("pre-test-hook.py", "pytest tests/test_x.py"),
        ("bash-edit-guard-hook.py", "ls -la"),
        ("bash-git-add-broad-guard-hook.py", "git add dirty.txt"),
        ("global-pkill-guard-hook.py", "grep pkill notes.txt"),
    ],
)
def test_allowed_input_stays_allowed(file_name, command, repo, monkeypatch, capsys):
    blocked, _, err = _run(_load(file_name), _bash(command, repo), monkeypatch, capsys)
    assert not blocked
    assert "訊息組裝失敗" not in err


def test_reminder_failure_on_warn_only_path_sends_no_empty_context(
    repo, monkeypatch, capsys
):
    """純提醒路徑的提醒組裝失敗：不阻擋，也不送空的 additionalContext。"""
    module = _load("bash-edit-guard-hook.py")
    monkeypatch.setattr(module, "_print_warning_message", _boom)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_bash("sed -i s/a/b/ f", repo))))
    capsys.readouterr()
    assert run_hook_safely(module.main, "guard-message-failure-test") == 0
    output = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert "permissionDecision" not in output
    assert "additionalContext" not in output


def test_bash_edit_outer_exception_reports_to_stderr(repo, monkeypatch, capsys):
    module = _load("bash-edit-guard-hook.py")
    monkeypatch.setattr(module, "_literal_offset_ranges", _boom)
    blocked, _, err = _run(module, _bash("ls", repo), monkeypatch, capsys)
    assert not blocked
    assert "bash-edit-guard" in err and "組訊息故障注入" in err


# 尚未套用 build_text_or_fallback 的阻擋型 hook。只能減少：套用後移除該項，
# 新增阻擋型 hook 必須直接套用，不得加進本清單。
_NOT_YET_APPLIED = frozenset("""
5w1h-compliance-check-hook.py
acceptance-gate-hook.py
agent-dispatch-validation-hook.py
agent-prompt-length-guard-hook.py
agent-ticket-validation-hook.py
analysis-before-edit-checkpoint-hook.py
askuserquestion-charset-guard-hook.py
bare-commit-guard-hook.py
bash-git-protected-branch-guard-hook.py
bash-write-boundary-guard-hook.py
branch-verify-hook.py
commit-stage-guard-gate-hook.py
domain-import-lint-hook.py
error-pattern-flat-gate-hook.py
framework-rule-edit-skill-trigger-hook.py
fvm-launcher-guard-hook.py
homoglyph-guard-hook.py
hooks-test-gate-hook.py
isolated-subagent-main-write-guard-hook.py
main-thread-edit-restriction-hook.py
mcp-write-tool-on-text-file-guard-hook.py
memory-write-guard-hook.py
merge-staged-index-guard-hook.py
phase4-decision-enforcement-hook.py
presence-detection-hook.py
proposal-evaluation-gate-hook.py
reference-stability-rule8-guard-hook.py
sibling-blockedby-validator-hook.py
skill-description-length-check-hook.py
skill-sync-push-residue-gate-hook.py
task-dispatch-readiness-check.py
ticket-file-access-guard-hook.py
ticket-path-guard-hook.py
tracking-schema-json-staleness-guard-hook.py
workspace-wipe-guard-hook.py
worktree-commit-before-dispatch-hook.py
worktree-pre-dispatch-branch-drift-hook.py
worktree-remove-deliverable-check-hook.py
""".split())


def _unapplied_hooks(root):
    return {
        path.name
        for path in list_blocking_pretooluse_hooks(root)
        if not calls_function(path.read_text(encoding="utf-8"), "build_text_or_fallback")
    }


def test_blocking_hooks_coverage_only_shrinks():
    unapplied = _unapplied_hooks(REPO_ROOT)
    assert unapplied - _NOT_YET_APPLIED == set(), "阻擋型 hook 未套用 build_text_or_fallback"
    assert _NOT_YET_APPLIED - unapplied == set(), "已套用或已移除，請自清單刪除"


def test_new_unapplied_blocking_hook_is_reported(tmp_path):
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "fake-guard-hook.py").write_text(
        "def main():\n    return 2\n", encoding="utf-8")
    command = "uv run --quiet $CLAUDE_PROJECT_DIR/.claude/hooks/fake-guard-hook.py"
    settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"command": command}]}]}}
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    assert _unapplied_hooks(tmp_path) - _NOT_YET_APPLIED == {"fake-guard-hook.py"}


@pytest.mark.parametrize(
    "source,expected",
    [
        ('x = "deny"', True),
        ("def f():\n    return 2", True),
        ("def f(a):\n    return EXIT_BLOCK if a else 0", True),
        ("sys.exit(EXIT_DENY)", True),
        ("def f():\n    return 0", False),
        ("x = 2", False),
    ],
)
def test_is_blocking_source(source, expected):
    assert is_blocking_source(source) is expected
