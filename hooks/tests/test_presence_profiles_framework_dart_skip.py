"""
Test: Dart profile 略過框架 skill 目錄（Ticket: 3.11.0-W1-874）

`.claude/skills/` 下的 .dart 是框架工具腳本，字串是開發者面，不是應用程式的
user-facing 文案。兩個掃描點（PreToolUse 的 presence 守衛行程、提交層
`_check_presence_detection`）讀同一份 profile，兩者各驗一次；其餘位置的
.dart 判定不變（正向對照）。
"""

import importlib.util
import json
import logging
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
CLAUDE_DIR = HOOKS_DIR.parent
sys.path.insert(0, str(CLAUDE_DIR))

from lib import commit_content_guards as guards

HOOK = HOOKS_DIR / "presence-detection-hook.py"
SOURCE = "final m = '請輸入帳號';\n"

SKIPPED_PATHS = [
    ".claude/skills/x/scripts/a.dart",
    "/repo/.claude/skills/x/scripts/a.dart",
]
CHECKED_PATHS = [
    "lib/a.dart",
    ".claude/hooks/a.dart",
    "lib/skills/a.dart",
]


def _run_hook(file_path: str, project_dir: Path) -> subprocess.CompletedProcess:
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": file_path, "content": SOURCE},
    }
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={"CLAUDE_PROJECT_DIR": str(project_dir), "PATH": "/usr/bin:/bin"},
        timeout=60,
    )


def _commit_findings(rel_path: str) -> list:
    staged = guards.StagedFile(rel_path, "", SOURCE, SOURCE)
    return guards._check_presence_detection(staged, logging.getLogger(__name__))


@pytest.mark.parametrize("file_path", SKIPPED_PATHS)
def test_pretooluse_skips_framework_skill_dart(file_path, tmp_path):
    result = _run_hook(file_path, tmp_path)
    assert result.returncode == 0, result.stderr
    assert "deny" not in result.stdout


@pytest.mark.parametrize("file_path", CHECKED_PATHS)
def test_pretooluse_still_denies_other_dart(file_path, tmp_path):
    result = _run_hook(file_path, tmp_path)
    assert result.returncode == 2, result.stderr
    assert "deny" in result.stdout


def test_commit_layer_skips_framework_skill_dart():
    assert _commit_findings(".claude/skills/x/scripts/a.dart") == []


@pytest.mark.parametrize("rel_path", CHECKED_PATHS)
def test_commit_layer_still_denies_other_dart(rel_path):
    findings = _commit_findings(rel_path)
    assert [f.severity for f in findings] == ["deny"]


def test_dart_and_python_profiles_share_skill_skip():
    spec = importlib.util.spec_from_file_location(
        "profiles_under_test", CLAUDE_DIR / "config" / "presence_profiles.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    for profile in (module._DART, module._PYTHON):
        assert r"/\.claude/skills/" in [p.pattern for p in profile.skip_patterns]
