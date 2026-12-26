"""settings.json 的 hook 命令不得以 python3／python 啟動（Windows 上是 Store 替身）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

SETTINGS_FILE = Path(__file__).parent.parent.parent / "settings.json"
# 比對命令開頭的直譯器：可帶目錄、版本號、.exe，或經由 env
_PYTHON_LAUNCH_RE = re.compile(
    r'^\s*"?(?:(?:\S*[/\\])?env\s+)?(?:\S*[/\\])?python(?:\d+(?:\.\d+)?)?(?:\.exe)?"?(?:\s|$)'
)


def _python_launched(commands):
    return [c for c in commands if _PYTHON_LAUNCH_RE.match(c)]


def _hook_commands(settings):
    return [
        hook["command"]
        for groups in settings["hooks"].values()
        for group in groups
        for hook in group["hooks"]
        if "command" in hook
    ]


def test_settings_hooks_are_not_launched_with_python():
    commands = _hook_commands(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))

    assert commands, "讀不到任何 hook 命令，檢查失去鑑別力"
    assert _python_launched(commands) == []


@pytest.mark.parametrize(
    "command",
    [
        "python3 $CLAUDE_PROJECT_DIR/.claude/hooks/a.py",
        "python $CLAUDE_PROJECT_DIR/.claude/hooks/a.py",
        "python3.12 a.py",
        "python.exe a.py",
        "/usr/bin/python3 a.py",
        "/usr/bin/env python3 a.py",
    ],
)
def test_detector_catches_python_launch(command):
    sample = {"hooks": {"SessionStart": [{"hooks": [{"command": command}]}]}}

    assert _python_launched(_hook_commands(sample)) == [command]


@pytest.mark.parametrize(
    "command",
    [
        "uv run --quiet $CLAUDE_PROJECT_DIR/.claude/hooks/a.py",
        "$CLAUDE_PROJECT_DIR/.claude/hooks/python-environment-guard-hook.py",
        "pythonic-tool a.py",
    ],
)
def test_detector_ignores_other_launchers(command):
    assert _python_launched([command]) == []
