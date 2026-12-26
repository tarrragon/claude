"""where.files 重疊判定（where_overlap）測試。

清單輸出與排序的測試見 test_similar_tickets_list.py。
"""
from __future__ import annotations

from ticket_system.lib import where_overlap

SHARED = ".claude/skills/worktree/scripts/merge_gate.py"
OTHER = "docs/unrelated.md"


def _shared_paths(own, other):
    return where_overlap.overlapping_paths(
        where_overlap.where_file_entries({"where": {"files": [own]}}),
        where_overlap.where_file_entries({"where": {"files": [other]}}),
    )


def test_suffix_and_plain_same_path_overlap_vs_different_path_not():
    """E1 對照：::read／::write 後綴與無後綴同路徑判重疊；不同路徑不重疊。"""
    other = SHARED + "::read"

    assert _shared_paths(SHARED, other) == [SHARED]
    assert _shared_paths(SHARED + "::write", other) == [SHARED]
    assert _shared_paths(OTHER, other) == []


def test_read_vs_read_not_overlap():
    assert _shared_paths("x.py::read", "x.py::read") == []


def test_read_vs_plain_overlap():
    assert _shared_paths("x.py::read", "x.py") == ["x.py"]


def test_read_vs_write_overlap():
    assert _shared_paths("x.py::read", "x.py::write") == ["x.py"]


def test_where_file_entries_or_semantics():
    ticket = {"where": {"files": ["a.py::read", "a.py", "b.py::read", "c.py::write"]}}
    assert where_overlap.where_file_entries(ticket) == {
        "a.py": True, "b.py": False, "c.py": True}


def test_normalized_where_files_strips_suffix():
    ticket = {"where": {"files": ["a.py::read", "b.py::write", "c.py"]}}
    assert where_overlap.normalized_where_files(ticket) == {"a.py", "b.py", "c.py"}


def test_scan_versions_filters_status_via_shared_reader(tmp_path, monkeypatch):
    from ticket_system.lib import blocker_resolution

    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "todolist.yaml").write_text(
        "versions:\n- {version: '1.0.0', status: completed}\n"
        "- {version: '1.1.0', status: active}\n- {version: '1.2.0', status: planned}\n"
        "- {version: '1.3.0', status: other}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(blocker_resolution, "get_ticket_state_root", lambda: tmp_path)
    assert where_overlap._scan_versions() == ["1.1.0", "1.2.0"]
