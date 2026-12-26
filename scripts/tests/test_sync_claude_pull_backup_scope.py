"""備份的範圍、中止後的清理與備份失敗的處置（tarrragon/claude#225）。"""
from __future__ import annotations

import errno
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_sync_claude_pull_overlay_abort as base  # noqa: E402

pull = base.pull


@pytest.fixture
def temp_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "systmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def test_backup_excludes_only_root_worktrees(tmp_path) -> None:
    claude = tmp_path / ".claude"
    for rel in ("worktrees/w1/big", "skills/worktree/x.md", "skills/a/worktrees/keep.md"):
        (claude / rel).parent.mkdir(parents=True, exist_ok=True)
        (claude / rel).write_text("x", encoding="utf-8")
    dest = tmp_path / "bk"
    pull.backup_claude_dir(claude, dest)
    assert not (dest / "worktrees").exists()
    assert (dest / "skills/worktree/x.md").exists()
    assert (dest / "skills/a/worktrees/keep.md").exists()


def test_abort_keeps_only_list_file(tmp_path, temp_root, monkeypatch, capsys) -> None:
    project_root, _ = base._setup(tmp_path, monkeypatch)
    (project_root / "FLUTTER.md").write_text("f", encoding="utf-8")
    base._tty(monkeypatch, False)
    rc, out = base._run_main(capsys)
    assert rc == pull.EXIT_CONFIRM_REQUIRED
    (backup,) = temp_root.glob("claude-backup-*")
    assert [p.name for p in backup.iterdir()] == ["overlay-dry-run-list.txt"]
    assert "備份位置" not in out


def test_success_keeps_restorable_backup(tmp_path, temp_root, monkeypatch, capsys) -> None:
    project_root, _ = base._setup(tmp_path, monkeypatch)
    base._tty(monkeypatch, True)
    monkeypatch.setattr("builtins.input", lambda *_a: "y")
    rc, out = base._run_main(capsys)
    assert rc == 0
    (backup,) = temp_root.glob("claude-backup-*")
    assert (backup / ".claude/rules/keep.md").read_text("utf-8") == "old\n"
    assert "備份位置" in out


@pytest.mark.parametrize("error", [
    OSError(errno.ENOSPC, "No space left on device"),
    shutil.Error([("a", "b", "[Errno 28] No space left on device")]),
])
def test_backup_failure_removes_partial_and_explains(
    tmp_path, temp_root, monkeypatch, capsys, error
) -> None:
    project_root, _ = base._setup(tmp_path, monkeypatch)

    def _partial(_src, dest):
        dest.mkdir(parents=True)
        (dest / "half").write_text("x", encoding="utf-8")
        raise error

    monkeypatch.setattr(pull, "backup_claude_dir", _partial)
    rc, out = base._run_main(capsys)
    assert rc == 1
    assert not list(temp_root.glob("claude-backup-*"))
    assert "No space left on device" in out and ".claude/ 未改動" in out and "TMPDIR" in out
    assert (project_root / ".claude/rules/keep.md").read_text("utf-8") == "old\n"


def test_clone_removed_when_sync_aborts(tmp_path, temp_root, monkeypatch) -> None:
    monkeypatch.setattr(pull, "clone_repo", lambda d: (d / "f").write_text("x"))

    def _abort(*_a, **_k):
        raise pull.SyncAborted(tmp_path)

    monkeypatch.setattr(pull, "_sync_with_backup", _abort)
    with pytest.raises(pull.SyncAborted):
        pull._clone_and_backup(tmp_path)
    assert not list(temp_root.iterdir())
