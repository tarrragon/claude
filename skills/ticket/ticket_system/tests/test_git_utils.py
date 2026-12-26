"""format_write_command_commit_failure 依失敗分支的補救文案（0.5.0-W1-075.2，E2 逐分支）。"""
import subprocess

import pytest

from ticket_system.lib.git_utils import (
    classify_commit_failure,
    format_write_command_commit_failure,
)

_TID = "0.0.0-W0-001"
_CAS = "fatal: update_ref failed for ref 'HEAD': cannot lock ref 'HEAD': is at A but expected B"
_LOCK = (
    "fatal: update_ref failed for ref 'HEAD': cannot lock ref 'HEAD': Unable to "
    "create '/r/.git/refs/heads/main.lock': File exists."
)
_HOOK = "[git-ref-transaction-content-guard] DENY: x\nfatal: ref updates aborted by hook"
_HOMOGLYPH = f"{_HOOK}\n[homoglyph-guard] 命中"
_PLAIN_HOOK = "[x-guard] DENY: x\nfatal: ref updates aborted by hook"
_OTHER = "git rev-parse 逾時"


def test_remedy_lists_only_paths_in_worktree_or_head(tmp_path):
    """已刪除但在 HEAD 的路徑保留；兩者皆無的路徑去掉。"""
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    tracked, present, ghost = (tmp_path / n for n in ("gone.md", "t.md", "ghost.md"))
    tracked.write_text("x")
    git("add", "gone.md")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i")
    tracked.unlink()
    present.write_text("y")
    out = format_write_command_commit_failure(
        "migrate", str(present), _TID, "version", "migrate", _OTHER, 1,
        [str(tracked), str(ghost)],
    )
    assert str(tracked) in out and str(present) in out
    assert str(ghost) not in out


def _fmt(error, attempts=1, extra=()):
    return format_write_command_commit_failure(
        "complete", "/r/t.md", _TID, "post-completion", "metadata sync",
        error, attempts, extra,
    )


@pytest.mark.parametrize(
    "error,expected",
    [(_CAS, "cas"), (_LOCK, "lock"), (_HOOK, "content_guard"), (_PLAIN_HOOK, "hook"),
     (_OTHER, "other"), ("", "other")],
)
def test_classify(error, expected):
    assert classify_commit_failure(error) == expected


def test_homoglyph_remedy_adds_skip_marker_only_for_homoglyph():
    assert "[skip homoglyph]\" -- /r/t.md" in _fmt(_HOMOGLYPH)
    other = _fmt(_HOOK)
    assert "[skip homoglyph]" not in other
    assert "修正內容後" in other


@pytest.mark.parametrize("error", [_CAS, _HOOK])
def test_multi_ticket_remedy_is_one_command_per_ticket(error):
    out = _fmt(error, extra=["/r/0.0.0-W0-002.md", "/r/w.md"])
    assert f"ticket track commit {_TID} " in out
    assert "-- /r/t.md /r/w.md（" in out
    assert "ticket track commit 0.0.0-W0-002 " in out
    assert "-- /r/0.0.0-W0-002.md（" in out


@pytest.mark.parametrize("error", [_CAS, _HOOK, _PLAIN_HOOK])
def test_cas_and_hook_recommend_track_commit_not_bare_commit(error):
    out = _fmt(error, extra=["/r/w.md"])
    assert "補救指令：ticket track commit" in out
    assert "/r/t.md /r/w.md" in out
    assert "git add" not in out
    assert "git commit -m" not in out
    assert "鎖排除後" not in out


@pytest.mark.parametrize("error", [_LOCK, _OTHER])
def test_lock_and_other_keep_git_add_remedy(error):
    out = _fmt(error)
    assert "補救指令（鎖排除後）：git add /r/t.md" in out
    assert "ticket track commit" in out


def test_lock_branch_lists_lock_path():
    assert "鎖檔路徑：/r/.git/refs/heads/main.lock" in _fmt(_LOCK)


@pytest.mark.parametrize("attempts", [1, 2, 4])
def test_attempts_is_actual_value(attempts):
    assert f"嘗試 {attempts} 次" in _fmt(_CAS, attempts)
