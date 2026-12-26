"""skill_version_bump.plan_bump 單元測試（3.11.0-W1-821）。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from lib.skill_version_bump import plan_bump
from lib.skill_version_diff import check_skill_versions


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _skill(tmp_path: Path, body: str = "# demo\n") -> Path:
    root = tmp_path / "demo"
    _write(root / "SKILL.md", f"---\nname: demo\nmetadata:\n  version: 1.2.3\n---\n{body}")
    _write(root / "CHANGELOG.md", "# demo\n\n**Version**: 1.2.3 — 舊\n")
    return root


@pytest.mark.parametrize(
    "level,expected", [("patch", "1.2.4"), ("minor", "1.3.0"), ("major", "2.0.0")]
)
def test_levels_and_result_is_consistent(tmp_path, level, expected):
    root = _skill(tmp_path)
    plan = plan_bump(root, level, "2026-12-20", ["- 條目"])
    assert "version: 1.2.3" in (root / "SKILL.md").read_text(encoding="utf-8"), "不得寫檔"
    for path, content in plan.items():
        path.write_text(content, encoding="utf-8")
    assert check_skill_versions(tmp_path).ok
    assert f"version: {expected}" in (root / "SKILL.md").read_text(encoding="utf-8")


def test_version_line_in_code_fence_is_kept(tmp_path):
    root = _skill(tmp_path, "```\n**Version**: 0.0.1\n```\n\n**Version**: 1.2.3\n")
    text = plan_bump(root, "patch", "2026-12-20", ["- x"])[root / "SKILL.md"]
    assert "**Version**: 0.0.1" in text
    assert "**Version**: 1.2.4" in text


@pytest.mark.parametrize(
    "frontmatter", ["version: 1.0.0", "name: none"], ids=["external", "no-authority"]
)
def test_unreadable_authority_raises(tmp_path, frontmatter):
    root = tmp_path / "ext"
    _write(root / "SKILL.md", f"---\n{frontmatter}\n---\n")
    with pytest.raises(ValueError):
        plan_bump(root, "patch", "2026-12-20", ["- x"])


@pytest.mark.parametrize("rel,content", [
    ("uv.lock", 'version = 1\n\n[[package]]\nname = "other"\nversion = "1.0.0"\n'),
    ("CHANGELOG.md", "# demo\n\n沒有條目\n"),
    (".claude-plugin/plugin.json", '{"version": "1.2.3", "x": {"version": "1.0.0"}}\n'),
])
def test_address_not_replaced_exactly_once_raises(tmp_path, rel, content):
    root = _skill(tmp_path)
    _write(root / "pyproject.toml", '[project]\nname = "demo"\nversion = "1.2.3"\n')
    _write(root / rel, content)
    with pytest.raises(ValueError):
        plan_bump(root, "patch", "2026-12-20", ["- x"])
