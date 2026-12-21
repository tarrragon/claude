"""output-style-plugin-override-hook 測試（3.9.2-W1-515）。

以子行程執行 hook，HOME 與 CLAUDE_PROJECT_DIR 指向 fixture。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "output-style-plugin-override-hook.py"
EXPL = "explanatory-output-style@claude-plugins-official"
LEARN = "learning-output-style@claude-plugins-official"


def _write(path: Path, plugins):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabledPlugins": plugins}), encoding="utf-8")


def _run(tmp_path: Path, user=None, proj=None, local=None, raw_user=None):
    home = tmp_path / "home"
    root = tmp_path / "proj"
    (root / ".claude").mkdir(parents=True, exist_ok=True)
    (root / "CLAUDE.md").write_text("# x\n", encoding="utf-8")
    home.mkdir(parents=True, exist_ok=True)
    if raw_user is not None:
        (home / ".claude").mkdir(parents=True, exist_ok=True)
        (home / ".claude" / "settings.json").write_text(raw_user, encoding="utf-8")
    elif user is not None:
        _write(home / ".claude" / "settings.json", user)
    if proj is not None:
        _write(root / ".claude" / "settings.json", proj)
    if local is not None:
        _write(root / ".claude" / "settings.local.json", local)
    env = dict(os.environ, HOME=str(home), CLAUDE_PROJECT_DIR=str(root),
               HOOK_TEST_ISOLATION="1")
    return subprocess.run(
        [sys.executable, str(HOOK)], input='{"hook_event_name":"SessionStart"}',
        capture_output=True, text=True, env=env, timeout=60,
    )


def _context(proc):
    return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]


def test_enabled_injects_and_disabled_silent(tmp_path):
    on = _run(tmp_path / "a", user={EXPL: True})
    off = _run(tmp_path / "b", user={})
    assert on.returncode == 0 and off.returncode == 0
    assert off.stdout.strip() == ""
    assert on.stdout.strip() != off.stdout.strip()
    ctx = _context(on)
    assert "Insight" in ctx and "U+2605" in ctx
    assert json.loads(on.stdout)["hookSpecificOutput"]["hookEventName"] == "SessionStart"


def test_learning_plugin_also_injects(tmp_path):
    assert "Insight" in _context(_run(tmp_path, user={LEARN: True}))


def test_project_layer_enables(tmp_path):
    assert _run(tmp_path, user={}, proj={EXPL: True}).stdout.strip() != ""


def test_local_false_overrides_user_true(tmp_path):
    p = _run(tmp_path, user={EXPL: True}, local={EXPL: False})
    assert p.stdout.strip() == ""


def test_other_plugin_not_matched(tmp_path):
    assert _run(tmp_path, user={"foo-output-style@x": True}).stdout.strip() == ""


def test_injected_text_has_no_forbidden_chars(tmp_path):
    ctx = _context(_run(tmp_path, user={EXPL: True}))
    bad = [c for c in ctx if 0x2600 <= ord(c) <= 0x27BF or ord(c) >= 0x1F300]
    assert bad == []


def test_bad_json_fails_open(tmp_path):
    p = _run(tmp_path, raw_user="{not json")
    assert p.returncode == 0
    assert p.stdout.strip() == ""
    assert "output-style-plugin-override" in p.stderr
