#!/usr/bin/env python3
"""守衛擋下操作時由共用輸出層附上同一則提醒。

子行程案例以暫存 git repo 執行真實守衛與分派器；預期文字寫死在本檔，
同時鎖定提醒內容。
"""

import ast
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_CLAUDE_DIR = Path(__file__).resolve().parents[2]
_HOOKS_DIR = _CLAUDE_DIR / "hooks"
for _p in (str(_CLAUDE_DIR), str(_HOOKS_DIR / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import blocking_hook_list as blocking  # noqa: E402
from lib import hook_io, hook_logging  # noqa: E402

HINT = (
    "這個操作被擋下。先讀訊息寫的依據與替代做法；不要換工具或換寫法完成同一件事。"
    "判斷是誤擋時，先重現，再以 /wrap-decision 比較修法。"
)

_PKILL = "global-pkill-guard-hook.py"
_EDIT = "bash-edit-guard-hook.py"
_BOUNDARY = "bash-write-boundary-guard-hook.py"


@pytest.fixture(autouse=True)
def reset_noted_event():
    """已記下的事件是模組層級狀態，不清除會漏到其他測試。"""
    def reset():
        module = sys.modules.get("lib.denial_hint")
        if module is not None:
            module.note_event({})

    reset()
    yield
    reset()


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "work", str(tmp_path)], check=True)
    (tmp_path / "CLAUDE.md").write_text("# tmp\n", encoding="utf-8")
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    return tmp_path


def _payload(repo, command, tool_use_id="toolu_1", event="PreToolUse",
             agent_id="agent-test"):
    """agent_id 為 None 時是主線程輸入。"""
    payload = {
        "session_id": "denial-hint-test",
        "cwd": str(repo),
        "hook_event_name": event,
        "tool_use_id": tool_use_id,
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }
    if agent_id is not None:
        payload["agent_id"] = agent_id
    return payload


def _run(script, repo, command, args=(), agent_id="agent-test"):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo))
    return subprocess.run(
        [sys.executable, str(_HOOKS_DIR / script), *args],
        input=json.dumps(_payload(repo, command, agent_id=agent_id)),
        capture_output=True, text=True, cwd=str(repo), env=env,
    )


def _dispatch(repo, command, agent_id="agent-test"):
    return _run("hook-dispatcher.py", repo, command, ("--group", "PreToolUse:Bash"),
                agent_id=agent_id)


def _decision(proc):
    return json.loads(proc.stdout)["hookSpecificOutput"]


# ---------- 單支守衛 ----------

def test_deny_guard_reason_has_hint_once(repo):
    proc = _run(_EDIT, repo, "cd /usr/lib")
    got = _decision(proc)
    assert got["permissionDecision"] == "deny"
    assert got["permissionDecisionReason"].count(HINT) == 1
    assert got["permissionDecisionReason"].endswith("\n\n" + HINT)
    assert proc.returncode == 0


def test_exit2_guard_stderr_has_hint_once(repo):
    proc = _run(_PKILL, repo, "pkill -f python")
    assert proc.returncode == 2
    assert proc.stderr.count(HINT) == 1


def test_guard_with_both_channels(repo):
    proc = _run(_BOUNDARY, repo, "echo x > .claude/hooks/a.py")
    assert proc.returncode == 2
    assert _decision(proc)["permissionDecisionReason"].count(HINT) == 1
    assert proc.stderr.count(HINT) == 1


@pytest.mark.parametrize("script,command", [
    (_PKILL, "ls"),
    (_EDIT, "ls"),
    (_EDIT, "sed -i s/a/b/ notes.txt"),
])
def test_allow_and_advisory_have_no_hint(repo, script, command):
    proc = _run(script, repo, command)
    assert proc.returncode == 0
    assert HINT not in proc.stdout + proc.stderr


# ---------- 分派器 ----------

def test_dispatcher_two_exit2_guards(repo):
    proc = _dispatch(repo, "git add -A && pkill -f python")
    assert proc.returncode == 2
    assert "[global-pkill-guard-hook]" in proc.stderr
    assert "[bash-git-add-broad-guard-hook]" in proc.stderr
    assert proc.stderr.count(HINT) == 1


def test_dispatcher_two_deny_guards(repo):
    proc = _dispatch(repo, "cd /usr/lib && pytest tests/", agent_id=None)
    reason = _decision(proc)["permissionDecisionReason"]
    assert "[bash-edit-guard-hook]" in reason and "[pre-test-hook]" in reason
    assert reason.count(HINT) == 1


def test_dispatcher_one_of_each(repo):
    proc = _dispatch(repo, "cd /usr/lib && pkill -f python", agent_id=None)
    assert proc.returncode == 2
    assert _decision(proc)["permissionDecisionReason"].count(HINT) == 1


# ---------- 共用輸出層 ----------

def _note(monkeypatch, payload, reader="read_json_from_stdin"):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    if reader == "read_hook_input":
        return hook_io.read_hook_input()
    return hook_io.read_json_from_stdin(hook_logging.setup_hook_logging("denial-hint-test"))


def _deny_reason(text="原理由"):
    out = hook_io.generate_hook_output(
        "PreToolUse", permission_decision="deny", permission_decision_reason=text)
    return out["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("reader", ["read_json_from_stdin", "read_hook_input"])
def test_both_readers_note_event(monkeypatch, repo, reader):
    _note(monkeypatch, _payload(repo, "x"), reader)
    assert _deny_reason() == "原理由\n\n" + HINT


def test_create_pretooluse_output_deny(monkeypatch, repo):
    _note(monkeypatch, _payload(repo, "x"))
    out = hook_io.create_pretooluse_output("deny", "原理由")
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == "原理由\n\n" + HINT


@pytest.mark.parametrize("decision", ["allow", "ask"])
def test_non_deny_unchanged(monkeypatch, repo, decision):
    _note(monkeypatch, _payload(repo, "x"))
    for out in (
        hook_io.create_pretooluse_output(decision, "原理由"),
        hook_io.generate_hook_output(
            "PreToolUse", permission_decision=decision, permission_decision_reason="原理由"),
    ):
        assert out["hookSpecificOutput"]["permissionDecisionReason"] == "原理由"


def _blocking_main(monkeypatch, payload, use_sys_exit):
    def main():
        _note(monkeypatch, payload)
        sys.stderr.write("理由\n")
        if use_sys_exit:
            sys.exit(2)
        return 2
    return main


def _run_safely_code(main, name="denial-hint-test", **kwargs):
    try:
        return hook_logging.run_hook_safely(main, name, **kwargs)
    except SystemExit as exc:
        return exc.code


@pytest.mark.parametrize("use_sys_exit", [False, True])
def test_run_hook_safely_exit2(monkeypatch, capsys, repo, use_sys_exit):
    main = _blocking_main(monkeypatch, _payload(repo, "x"), use_sys_exit)
    assert _run_safely_code(main) == 2
    assert capsys.readouterr().err == "理由\n" + HINT + "\n"


def test_stop_event_exit2_unchanged(monkeypatch, capsys, repo):
    main = _blocking_main(monkeypatch, _payload(repo, "x", event="Stop"), False)
    assert _run_safely_code(main) == 2
    assert capsys.readouterr().err == "理由\n"


def test_dispatcher_name_gets_no_hint(monkeypatch, capsys, repo):
    main = _blocking_main(monkeypatch, _payload(repo, "x"), False)
    assert _run_safely_code(main, "hook-dispatcher") == 2
    assert capsys.readouterr().err == "理由\n"


def test_two_tool_use_ids_each_get_hint(monkeypatch, capsys, repo):
    for tool_use_id in ("toolu_a", "toolu_b"):
        main = _blocking_main(monkeypatch, _payload(repo, "x", tool_use_id), False)
        assert _run_safely_code(main) == 2
        assert capsys.readouterr().err.count(HINT) == 1
        assert _deny_reason().count(HINT) == 1


def test_same_tool_use_id_hint_once_per_channel(monkeypatch, repo):
    _note(monkeypatch, _payload(repo, "x"))
    first = _deny_reason()
    _note(monkeypatch, _payload(repo, "x"))
    assert first.count(HINT) == 1
    assert _deny_reason() == "原理由"


def test_take_hint_raising_keeps_block(monkeypatch, capsys, repo):
    from lib import denial_hint

    def boom(_channel):
        raise RuntimeError("boom")

    monkeypatch.setattr(denial_hint, "take_hint", boom)
    main = _blocking_main(monkeypatch, _payload(repo, "x"), False)
    assert _run_safely_code(main) == 2
    assert "理由" in capsys.readouterr().err
    assert _deny_reason() == "原理由"
    out = hook_io.create_pretooluse_output("deny", "原理由")
    assert out["hookSpecificOutput"]["permissionDecisionReason"] == "原理由"


def test_take_hint_internal_failure_returns_empty(monkeypatch):
    from lib import denial_hint

    class Broken(set):
        def __contains__(self, _item):
            raise RuntimeError("boom")

    denial_hint.note_event({"hook_event_name": "PreToolUse", "tool_use_id": "t"})
    monkeypatch.setattr(denial_hint, "_sent_channels", Broken())
    assert denial_hint.take_hint("reason") == ""


def test_fail_closed_exception_through_dispatcher_has_no_hint(tmp_path):
    spec = importlib.util.spec_from_file_location("disp_hint", _HOOKS_DIR / "hook-dispatcher.py")
    disp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(disp)
    guard = tmp_path / "boom-guard.py"
    guard.write_text(
        "import logging, sys\n"
        "from lib.hook_io import read_json_from_stdin\n"
        "from lib.hook_logging import run_hook_safely\n"
        "def main():\n"
        "    read_json_from_stdin(logging.getLogger('boom'))\n"
        "    raise RuntimeError('boom')\n"
        "sys.exit(run_hook_safely(main, 'boom-guard', fail_closed=True))\n",
        encoding="utf-8",
    )
    result = disp.run_inprocess(guard, json.dumps(_payload(tmp_path, "x")), 30)
    assert result.code == 2
    assert HINT not in result.stderr + result.stdout


# ---------- 覆蓋清單 ----------

_UNCOVERED = {
    "acceptance-gate-hook.py",
    "skill-sync-push-residue-gate-hook.py",
    "agent-ticket-validation-hook.py",
}
_READERS = {"read_json_from_stdin", "read_hook_input"}
_SHARED_BUILDERS = {"generate_hook_output", "create_pretooluse_output", "emit_hook_output"}


def _uncovered_reasons(source):
    """靜態判定提醒到不了模型的原因；空清單代表覆蓋。"""
    nodes = list(ast.walk(ast.parse(source)))
    reasons = []
    if not any(blocking.calls_function(source, name) for name in _READERS):
        reasons.append("未用共用讀取")
    if not blocking.calls_function(source, "run_hook_safely"):
        reasons.append("未經 run_hook_safely")
    if any(isinstance(n, ast.FunctionDef) and n.name in _READERS | _SHARED_BUILDERS for n in nodes):
        reasons.append("本地同名函式")
    if any(
        (isinstance(n, ast.Constant) and n.value == "permissionDecision")
        or (isinstance(n, ast.keyword) and n.arg == "permissionDecision")
        for n in nodes
    ):
        reasons.append("自組 JSON")
    return reasons


def test_blocking_hooks_coverage_list():
    hooks = blocking.list_blocking_pretooluse_hooks(_CLAUDE_DIR.parent)
    status = {h.name: _uncovered_reasons(h.read_text(encoding="utf-8")) for h in hooks}
    for name, reasons in sorted(status.items()):
        print("{}: {}".format(name, "、".join(reasons) or "覆蓋"))
    assert {name for name, reasons in status.items() if reasons} == _UNCOVERED


@pytest.mark.parametrize("source", [
    "def main():\n    return 2\n",
    "read_json_from_stdin(x)\nrun_hook_safely(m, 'n')\nout = {'permissionDecision': 'deny'}\n",
])
def test_coverage_rule_flags_uncovered_source(source):
    assert _uncovered_reasons(source)
