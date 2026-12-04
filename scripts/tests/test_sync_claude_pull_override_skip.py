"""Tests: 框架通道略過帶 .skill-sync-override 的 skill（3.7.0-W1-112）。

full overlay（sync_directory / cleanup_stale_files / preview_overlay_changes）與
三方合併（apply_upstream_delta）四路徑共用 _is_overridden_skill 判準；
帶標記的 skill 整個略過，移除標記後恢復正常覆蓋（正向對照）。
全部以 tmp_path 假 repo 驗證，不碰真實 remote。
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_override_skip", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_override_skip"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

MARKER = ".skill-sync-override"
SKILL_FILE = "skills/foo/SKILL.md"


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(args: list[str], cwd: Path) -> str:
    out = subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True
    )
    return out.stdout.strip()


def _local_claude(tmp_path: Path, with_marker: bool) -> Path:
    claude = tmp_path / "proj" / ".claude"
    _write(claude, SKILL_FILE, "local\n")
    _write(claude, "skills/foo/local-only.md", "mine\n")
    _write(claude, "rules/keep.md", "x\n")
    if with_marker:
        _write(claude, f"skills/foo/{MARKER}", "")
    return claude


def _upstream_dir(tmp_path: Path) -> Path:
    up = tmp_path / "up"
    _write(up, SKILL_FILE, "upstream\n")
    _write(up, "rules/keep.md", "x\n")
    return up


def test_is_overridden_skill_detects_marker(tmp_path):
    claude = _local_claude(tmp_path, with_marker=True)
    assert pull._is_overridden_skill(claude, Path(SKILL_FILE))
    assert pull._is_overridden_skill(claude, Path("skills/foo"))
    assert not pull._is_overridden_skill(claude, Path("rules/keep.md"))
    assert not pull._is_overridden_skill(claude, Path("skills/bar/x.md"))


def test_full_overlay_skips_overridden_skill(tmp_path):
    claude = _local_claude(tmp_path, with_marker=True)
    up = _upstream_dir(tmp_path)
    pull.sync_directory(up, claude, set(), project_root=claude.parent)
    assert (claude / SKILL_FILE).read_text() == "local\n"


def test_full_overlay_overwrites_without_marker(tmp_path):
    """正向對照：移除標記後同一 fixture 被覆蓋。"""
    claude = _local_claude(tmp_path, with_marker=False)
    up = _upstream_dir(tmp_path)
    pull.sync_directory(up, claude, set(), project_root=claude.parent)
    assert (claude / SKILL_FILE).read_text() == "upstream\n"


def test_cleanup_keeps_overridden_skill_files(tmp_path):
    claude = _local_claude(tmp_path, with_marker=True)
    pull.cleanup_stale_files(claude, {Path("rules/keep.md")}, project_root=claude.parent)
    assert (claude / "skills/foo/local-only.md").exists()
    assert (claude / SKILL_FILE).exists()


def test_cleanup_removes_without_marker(tmp_path):
    """正向對照：無標記時本地獨有檔被清理（非 git 追蹤 → unlink）。"""
    claude = _local_claude(tmp_path, with_marker=False)
    pull.cleanup_stale_files(claude, {Path("rules/keep.md")}, project_root=claude.parent)
    assert not (claude / "skills/foo/local-only.md").exists()


def test_preview_excludes_overridden_skill(tmp_path):
    claude = _local_claude(tmp_path, with_marker=True)
    up = _upstream_dir(tmp_path)
    remote = {Path(SKILL_FILE), Path("rules/keep.md")}
    overwrite, delete, _skip = pull.preview_overlay_changes(
        up, claude, remote, project_root=claude.parent
    )
    assert SKILL_FILE not in overwrite
    assert all(not rel.startswith("skills/foo/") for rel, _ in delete)


def test_preview_lists_without_marker(tmp_path):
    claude = _local_claude(tmp_path, with_marker=False)
    up = _upstream_dir(tmp_path)
    remote = {Path(SKILL_FILE), Path("rules/keep.md")}
    overwrite, delete, _skip = pull.preview_overlay_changes(
        up, claude, remote, project_root=claude.parent
    )
    assert SKILL_FILE in overwrite
    assert "skills/foo/local-only.md" in [rel for rel, _ in delete]


def _delta_fixture(tmp_path: Path, with_marker: bool) -> tuple[Path, Path, str]:
    up = tmp_path / "upstream"
    up.mkdir()
    _git(["init", "-q"], up)
    _git(["config", "user.email", "t@t.t"], up)
    _git(["config", "user.name", "t"], up)
    _git(["config", "commit.gpgsign", "false"], up)
    _write(up, SKILL_FILE, "base\n")
    _write(up, "rules/keep.md", "x\n")
    _git(["add", "-A"], up)
    _git(["commit", "-q", "-m", "base"], up)
    base = _git(["rev-parse", "HEAD"], up)
    _write(up, SKILL_FILE, "upstream\n")
    _git(["add", "-A"], up)
    _git(["commit", "-q", "-m", "change"], up)
    project = tmp_path / "proj"
    _write(project / ".claude", SKILL_FILE, "base\n")
    _write(project / ".claude", "rules/keep.md", "x\n")
    if with_marker:
        _write(project / ".claude", f"skills/foo/{MARKER}", "")
    return project, up, base


def test_apply_delta_skips_overridden_skill(tmp_path):
    project, up, base = _delta_fixture(tmp_path, with_marker=True)
    pull.apply_upstream_delta(project, up, base)
    assert (project / ".claude" / SKILL_FILE).read_text() == "base\n"


def test_apply_delta_applies_without_marker(tmp_path):
    """正向對照：移除標記後 delta 套用。"""
    project, up, base = _delta_fixture(tmp_path, with_marker=False)
    pull.apply_upstream_delta(project, up, base)
    assert (project / ".claude" / SKILL_FILE).read_text() == "upstream\n"


def test_report_lists_override_skills_with_escape_command(tmp_path, capsys):
    claude = _local_claude(tmp_path, with_marker=True)
    up = _upstream_dir(tmp_path)
    pull._reset_override_skipped()
    pull.sync_directory(up, claude, set(), project_root=claude.parent)
    pull._report_override_skipped()
    out = capsys.readouterr().out
    assert "[OVERRIDE]" in out
    assert "foo" in out
    assert f"skills/foo/{MARKER}" in out
    assert "skill-sync pull foo --discard-local" in out
