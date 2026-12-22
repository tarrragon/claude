"""sync-pull 結束摘要列出待回報 error-pattern（3.6.0-W1-352.2）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_upstream_status", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_upstream_status"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

_REAL_LIB = (
    Path(__file__).resolve().parent.parent.parent
    / "skills" / "error-pattern" / "lib" / "upstream_status.py"
)


def _project(tmp_path):
    root = tmp_path / "proj"
    lib = root / ".claude" / "skills" / "error-pattern" / "lib"
    lib.mkdir(parents=True)
    (lib / "upstream_status.py").write_text(_REAL_LIB.read_text(encoding="utf-8"), encoding="utf-8")
    pat = root / ".claude" / "error-patterns" / "implementation"
    pat.mkdir(parents=True)
    (pat / "IMP-ZZZ-009-a.md").write_text("---\nid: x\n---\n本地獨有\n", encoding="utf-8")
    # 上游 clone 根即 .claude 內容根，error-patterns/ 直接位於其下
    (tmp_path / "upstream" / "error-patterns").mkdir(parents=True)
    return root, tmp_path / "upstream"


def test_summary_collected_then_printed(tmp_path, capsys):
    root, upstream = _project(tmp_path)
    pull.collect_upstream_status_summary(upstream, root)
    pull.report_upstream_status_summary()
    err = capsys.readouterr().err
    assert "IMP-ZZZ-009" in err
    assert "intake_draft.py" in err


def test_no_output_when_nothing_pending(tmp_path, capsys):
    root, upstream = _project(tmp_path)
    for f in (root / ".claude" / "error-patterns").rglob("IMP-*.md"):
        f.unlink()
    pull.collect_upstream_status_summary(upstream, root)
    pull.report_upstream_status_summary()
    assert capsys.readouterr().err == ""


def test_collected_pattern_not_listed_local_only_listed(tmp_path, capsys):
    root, upstream = _project(tmp_path)
    content = "---\nid: x\n---\n已收錄\n"
    for base in (root / ".claude" / "error-patterns", upstream / "error-patterns"):
        target = base / "implementation"
        target.mkdir(parents=True, exist_ok=True)
        (target / "IMP-ZZZ-010-b.md").write_text(content, encoding="utf-8")
    pull.collect_upstream_status_summary(upstream, root)
    pull.report_upstream_status_summary()
    err = capsys.readouterr().err
    assert "IMP-ZZZ-010" not in err
    assert "IMP-ZZZ-009" in err


def test_missing_upstream_tree_warns_without_pending(tmp_path, capsys):
    """E2 正向對照：上游樹不存在時必須警告，不得把本地 pattern 列為待回報。"""
    root, upstream = _project(tmp_path)
    (upstream / "error-patterns").rmdir()
    pull.collect_upstream_status_summary(upstream, root)
    pull.report_upstream_status_summary()
    err = capsys.readouterr().err
    assert "比對略過" in err
    assert str(upstream / "error-patterns") in err
    assert "IMP-ZZZ-009" not in err
    assert "待回報" not in err


def test_empty_upstream_tree_lists_pending_without_warning(tmp_path, capsys):
    root, upstream = _project(tmp_path)
    pull.collect_upstream_status_summary(upstream, root)
    pull.report_upstream_status_summary()
    err = capsys.readouterr().err
    assert "IMP-ZZZ-009" in err
    assert "比對略過" not in err


def test_classify_missing_upstream_root_raises(tmp_path):
    """E2 正向對照：上游樹不存在不得與「上游沒有任何 pattern」同形。"""
    spec = importlib.util.spec_from_file_location("upstream_status_under_test", _REAL_LIB)
    lib = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lib)
    root, _ = _project(tmp_path)
    missing = tmp_path / "no-such-upstream"
    with pytest.raises(FileNotFoundError, match="no-such-upstream"):
        lib.classify(root / ".claude" / "error-patterns", missing)
