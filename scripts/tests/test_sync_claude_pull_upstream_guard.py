"""上游 repo 執行 sync-pull 的兩項防護（3.7.0-W1-296）。

(1) .claude/.github 內 git 追蹤的檔是 canonical .github 的來源，不得被殘留清理刪除。
(2) git 追蹤為 100644 的 shebang 檔，權限還原不得改成 755（只產生權限 diff）。
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_upstream_guard", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_upstream_guard"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

REL = "ISSUE_TEMPLATE/framework-issue.yml"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)


def _init(root: Path) -> None:
    _git(root, "init")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "test")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_tracked_github_template_kept_in_upstream(tmp_path):
    """上游情境：.claude/.github 範本受追蹤且與 canonical 相同，不得刪。"""
    _init(tmp_path)
    claude, temp = tmp_path / ".claude", tmp_path / "clone"
    _write(temp / ".github" / REL, "canonical")
    _write(claude / ".github" / REL, "canonical")
    _git(tmp_path, "add", ".claude")
    _git(tmp_path, "commit", "-m", "x")
    pull.cleanup_legacy_github_dir(claude, temp)
    assert (claude / ".github" / REL).read_text() == "canonical"


def test_untracked_identical_github_still_removed(tmp_path):
    """正向對照：consumer（未追蹤）的相同殘留仍須清除，守衛未讓清理失效。"""
    _init(tmp_path)
    claude, temp = tmp_path / ".claude", tmp_path / "clone"
    _write(temp / ".github" / REL, "canonical")
    _write(claude / ".github" / REL, "canonical")
    pull.cleanup_legacy_github_dir(claude, temp)
    assert not (claude / ".github").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX exec-bit semantics required")
def test_exec_bits_skip_tracked_644_but_fix_untracked(tmp_path):
    _init(tmp_path)
    claude = tmp_path / ".claude"
    tracked = claude / "scripts" / "tracked.py"
    _write(tracked, "#!/usr/bin/env python3\n")
    tracked.chmod(0o644)
    _git(tmp_path, "add", ".claude")
    _git(tmp_path, "commit", "-m", "x")
    fresh = claude / "scripts" / "fresh.py"
    _write(fresh, "#!/usr/bin/env python3\n")
    fresh.chmod(0o644)

    changed = pull.restore_executable_bits(claude)

    assert tracked.stat().st_mode & 0o111 == 0, "git 追蹤為 644 者不得改權限"
    assert fresh.stat().st_mode & 0o111 == 0o111, "未追蹤的 shebang 檔仍須還原"
    assert changed == 1
