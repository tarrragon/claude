"""
merge-gate-paused-reminder-hook 測試

以子程序執行 hook，在暫存的真實 git repo 內放定期全套件狀態檔。
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

_HOOK_FILE = (
    Path(__file__).resolve().parent.parent
    / "hooks"
    / "merge-gate-paused-reminder-hook.py"
)
_STATE_FILE = Path(".claude") / "logs" / "merge-gate-periodic.json"


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root


def _write_state(root, content):
    path = root / _STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content)
    path.write_text(text, encoding="utf-8")


def _run(cwd):
    env = {k: v for k, v in os.environ.items() if k != "HOOK_TEST_ISOLATION"}
    env["CLAUDE_PROJECT_DIR"] = str(cwd)
    return subprocess.run(
        [sys.executable, str(_HOOK_FILE)],
        cwd=str(cwd),
        env=env,
        input=json.dumps({"hook_event_name": "SessionStart"}),
        capture_output=True,
        text=True,
        timeout=30,
    )


def _context(result):
    hso = json.loads(result.stdout)["hookSpecificOutput"]
    assert hso["hookEventName"] == "SessionStart"
    return hso["additionalContext"]


def test_blocked_suites_are_listed(repo):
    since = (datetime.now() - timedelta(days=3, hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    _write_state(repo, {"blocked": {
        "skill:ticket": {"since": since, "culprit": None, "ticket": "",
                         "reason": "無該套件的綠燈基準，未二分"},
        "hooks": {"since": since, "culprit": "0123456789abcdef0123", "ticket": "T-1",
                  "reason": ""},
    }})

    result = _run(repo)

    assert result.returncode == 0
    lines = _context(result).split("\n")
    assert lines[1] == f"- hooks｜已 3 天（自 {since}）｜定位 0123456789ab｜票 T-1"
    assert lines[2] == (
        f"- skill:ticket｜已 3 天（自 {since}）｜定位 未定位｜票 未建票｜無該套件的綠燈基準，未二分"
    )
    assert f"periodic-run --repo {repo}" in lines[-1]
    assert _context(result) in result.stderr


@pytest.mark.parametrize("state", [None, {"last_green": "abc"}, {"blocked": {}}])
def test_nothing_blocked_is_silent(repo, state):
    if state is not None:
        _write_state(repo, state)

    result = _run(repo)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("state", ["{broken", {"blocked": ["hooks"]}, ["hooks"]])
def test_unreadable_state_is_reported(repo, state):
    _write_state(repo, state)

    result = _run(repo)

    assert result.returncode == 0
    text = _context(result)
    assert text.startswith(f"[定期全套件] 讀不到定期全套件狀態檔 {repo / _STATE_FILE}：")
    assert "\n" not in text
    assert text in result.stderr


def test_malformed_entry_does_not_hide_others(repo):
    _write_state(repo, {"blocked": {"hooks": "red", "lib": {"since": "yesterday"}}})

    result = _run(repo)

    lines = _context(result).split("\n")
    assert lines[1] == "- hooks｜紀錄格式不符"
    assert lines[2] == "- lib｜天數不明｜定位 未定位｜票 未建票"


def test_linked_worktree_reads_main_checkout(repo, tmp_path):
    linked = tmp_path / "linked"
    _git(repo, "worktree", "add", "-q", str(linked))
    _write_state(repo, {"blocked": {"hooks": {}}})

    result = _run(linked)

    assert result.returncode == 0
    assert "- hooks｜" in _context(result)
