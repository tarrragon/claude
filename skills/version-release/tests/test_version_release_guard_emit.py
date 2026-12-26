"""
version-release-guard-hook 提醒輸出管道測試

警告走 PreToolUse additionalContext（模型可見），且只輸出單一 JSON；
stderr 不得有提醒。任何分支都不輸出決定；非觸發分支沒有任何輸出（E2 對照）。
"""

import contextlib
import importlib.util
import io
import json
from pathlib import Path

import pytest

_HOOK_FILE = (
    Path(__file__).resolve().parent.parent
    / "hooks"
    / "version-release-guard-hook.py"
)
_spec = importlib.util.spec_from_file_location(
    "version_release_guard_hook_emit", _HOOK_FILE
)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def _run(monkeypatch, command, version_check=(True, "1.0.0"), via_script=False):
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    monkeypatch.setattr(hook, "read_hook_input", lambda: payload)
    monkeypatch.setattr(hook, "check_pubspec_version", lambda logger, payload=None: version_check)
    monkeypatch.setattr(hook, "is_via_version_release_script", lambda logger: via_script)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = hook.main()
    stdout = out.getvalue()
    return code, json.loads(stdout) if stdout else {}, err.getvalue()


def test_release_commit_without_script_emits_additional_context(monkeypatch):
    code, out, err = _run(monkeypatch, 'git commit -m "feat(v1.2.3): x"')
    assert code == 0
    assert err == ""
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse"
    assert "Version Release Guard" in hso["additionalContext"]
    assert "v1.2.3" in hso["additionalContext"]
    assert "permissionDecision" not in hso
    assert "decision" not in out


def test_version_mismatch_is_appended_to_same_output(monkeypatch):
    code, out, err = _run(
        monkeypatch,
        'git commit -m "feat(v1.2.3): x"',
        version_check=(False, "版本不一致: a"),
    )
    assert code == 0
    assert err == ""
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "版本不一致" in ctx
    assert "建議使用正式版本發布流程" in ctx
    assert "permissionDecision" not in out["hookSpecificOutput"]


def test_version_mismatch_alone_emits_when_via_script(monkeypatch):
    code, out, err = _run(
        monkeypatch,
        'git commit -m "feat(v1.2.3): x"',
        version_check=(False, "版本不一致: a"),
        via_script=True,
    )
    assert code == 0 and err == ""
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "版本不一致" in ctx
    assert "建議使用正式版本發布流程" not in ctx
    assert "permissionDecision" not in out["hookSpecificOutput"]


def test_clean_release_commit_has_no_context(monkeypatch):
    code, out, err = _run(monkeypatch, 'git commit -m "feat(v1.2.3): x"', via_script=True)
    assert code == 0 and err == ""
    assert out == {}


def test_non_release_command_has_no_context(monkeypatch):
    code, out, err = _run(monkeypatch, "git status")
    assert code == 0 and err == ""
    assert out == {}


# 命令內文誤判與提交呼叫判定

_MSG = "feat(v1.2.3): x"


@pytest.mark.parametrize(
    "command",
    [
        f"python3 <<'PY'\nrun(\"git commit -m '{_MSG}'\")\nPY",
        'ticket track append-log T "git commit docs/work-logs/v3/v3.5/ version"',
        f"cat <<EOF > n\n{_MSG}\nEOF\ngit commit -m fix",
        f'echo "$(cat <<EOF\n{_MSG}\nEOF\n)" && git commit -m "$(cat <<EOF\nfix\nEOF\n)"',
        "echo release v1.2.3 && git commit -m fix",
        f"git commit -m '{_MSG}",  # 未閉合引號：解析回 None
        "git commit -F msg.txt",
        f'ticket track commit T -m "{_MSG}"',
    ],
)
def test_text_outside_commit_args_is_not_a_release_commit(monkeypatch, command):
    code, out, err = _run(monkeypatch, command)
    assert code == 0 and err == ""
    assert out == {}


@pytest.mark.parametrize(
    "command",
    [
        f"git commit -m '{_MSG}'",
        "git commit -m 'release v1.2.3'",
        f"git -C /p commit -m '{_MSG}'",
        f"(cd /p && sudo git commit -m '{_MSG}')",
        f"git commit -m \"$(cat <<'EOF'\n{_MSG}\nEOF\n)\"",
        f'git commit -m "$(cat <<EOF\n{_MSG}\nEOF\n)"',
        f'git commit -m "$(cat <<-EOF\n\t{_MSG}\n\tEOF\n)"',
        f'git commit -m title -m "$(cat <<EOF\n{_MSG}\nEOF\n)"',
    ],
)
def test_real_release_commit_is_detected(monkeypatch, command):
    code, out, err = _run(monkeypatch, command)
    assert code == 0 and err == ""
    assert "v1.2.3" in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize(
    "command",
    [
        f"git commit -F - <<'EOF'\n{_MSG}\nEOF",
        f"git commit -F - <<EOF\n{_MSG}\nEOF",
        f"git commit --file=- <<EOF\n{_MSG}\nEOF",
        f"git add a && git commit --file - <<-EOF\n\t{_MSG}\n\tEOF",
        f"git commit \\\n  -F - <<EOF\n{_MSG}\nEOF",
    ],
)
def test_stdin_message_heredoc_is_detected(monkeypatch, command):
    code, out, err = _run(monkeypatch, command)
    assert code == 0 and err == ""
    assert "v1.2.3" in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize(
    "command",
    [
        f"python3 <<'PY'\n{_MSG}\nPY",
        "git commit -F msg.txt",
        f"git commit -F msg.txt <<EOF\n{_MSG}\nEOF",
        f"cat <<EOF > n\n{_MSG}\nEOF\ngit commit -F - <<EOF\nfix\nEOF",
        f"git commit -F - <<EOF && cat <<EOF\nfix\nEOF\n{_MSG}\nEOF",
        f"git commit -m x && cat <<EOF\n{_MSG}\nEOF\ngit commit -F - <<EOF\nfix\nEOF",
    ],
)
def test_heredoc_not_feeding_commit_stdin_is_ignored(monkeypatch, command):
    code, out, err = _run(monkeypatch, command)
    assert code == 0 and err == ""
    assert out == {}


def _run_in_project(monkeypatch, project):
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": f"git commit -m '{_MSG}'"},
        "cwd": str(project),
    }
    monkeypatch.setattr(hook, "read_hook_input", lambda: payload)
    monkeypatch.setattr(hook, "get_action_root", lambda payload: str(project))
    monkeypatch.setattr(hook, "is_via_version_release_script", lambda logger: False)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert hook.main() == 0
    return json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]


def test_project_without_pubspec_gets_no_pubspec_warning(monkeypatch, tmp_path):
    ctx = _run_in_project(monkeypatch, tmp_path)
    assert "建議使用正式版本發布流程" in ctx
    assert "[Version Release Guard] 警告" not in ctx


def test_project_with_mismatched_pubspec_still_warns(monkeypatch, tmp_path):
    (tmp_path / "pubspec.yaml").write_text("version: 1.0.0\n")
    (tmp_path / "CHANGELOG.md").write_text("## [2.0.0]\n")
    assert "版本不一致" in _run_in_project(monkeypatch, tmp_path)
