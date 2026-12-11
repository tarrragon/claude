"""changelog-assemble.py 測試（3.9.0-W1-082.1）：片段合併、格式錯誤拒收、正向對照。"""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "changelog-assemble.py"
OLD_HEAD = "## [3.8.1] - 2026-12-09\n\n舊內容\n"


def _fragment(dirpath: Path, name: str, section: str, body: str) -> Path:
    path = dirpath / name
    path.write_text(f"區段: {section}\n\n{body}\n", encoding="utf-8")
    return path


def _run(tmp_path: Path, *extra: str):
    changelog = tmp_path / "CHANGELOG.md"
    if not changelog.exists():
        changelog.write_text(OLD_HEAD, encoding="utf-8")
    cmd = [
        sys.executable, str(SCRIPT),
        "--fragments-dir", str(tmp_path / "frags"),
        "--changelog", str(changelog),
        "--version", "3.9.0", "--date", "2026-12-20", *extra,
    ]
    return subprocess.run(cmd, capture_output=True, text=True), changelog


def _frags(tmp_path: Path) -> Path:
    d = tmp_path / "frags"
    d.mkdir()
    return d


def test_same_section_fragments_merge_into_one_block(tmp_path):
    d = _frags(tmp_path)
    _fragment(d, "3.9.0-W1-001.md", "修正", "- 甲條目")
    _fragment(d, "3.9.0-W1-002.md", "修正", "- 乙條目")
    _fragment(d, "3.9.0-W1-003.md", "新增", "- 丙條目")
    result, changelog = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    text = changelog.read_text(encoding="utf-8")
    assert text.count("#### 修正") == 1
    assert text.index("甲條目") < text.index("乙條目") < text.index("#### 新增")
    assert text.index("## [3.9.0] - 2026-12-20") < text.index("## [3.8.1]")
    assert "舊內容" in text


def test_assembled_fragments_are_deleted(tmp_path):
    d = _frags(tmp_path)
    frag = _fragment(d, "3.9.0-W1-001.md", "收緊", "- 條目")
    (d / "README.md").write_text("說明", encoding="utf-8")
    result, _ = _run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert not frag.exists()
    assert (d / "README.md").exists()


def test_malformed_fragment_rejected_and_named(tmp_path):
    d = _frags(tmp_path)
    _fragment(d, "3.9.0-W1-001.md", "修正", "- 好條目")
    bad = d / "3.9.0-W1-002.md"
    bad.write_text("沒有區段標頭的內容\n", encoding="utf-8")
    result, changelog = _run(tmp_path)
    assert result.returncode != 0
    assert "3.9.0-W1-002.md" in result.stderr
    assert changelog.read_text(encoding="utf-8") == OLD_HEAD
    assert bad.exists()


def test_unknown_section_rejected(tmp_path):
    d = _frags(tmp_path)
    _fragment(d, "3.9.0-W1-009.md", "雜項", "- 條目")
    result, _ = _run(tmp_path)
    assert result.returncode != 0
    assert "3.9.0-W1-009.md" in result.stderr


def test_empty_body_rejected(tmp_path):
    d = _frags(tmp_path)
    _fragment(d, "3.9.0-W1-010.md", "新增", "")
    result, _ = _run(tmp_path)
    assert result.returncode != 0
    assert "3.9.0-W1-010.md" in result.stderr


def test_no_fragments_exits_nonzero(tmp_path):
    _frags(tmp_path)
    result, _ = _run(tmp_path)
    assert result.returncode != 0


def test_dry_run_changes_nothing(tmp_path):
    d = _frags(tmp_path)
    frag = _fragment(d, "3.9.0-W1-001.md", "修正", "- 條目")
    result, changelog = _run(tmp_path, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "- 條目" in result.stdout
    assert frag.exists()
    assert changelog.read_text(encoding="utf-8") == OLD_HEAD
