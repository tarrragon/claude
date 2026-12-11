"""where.files 無寫入條目提示（E1 對照：同一 fixture 全 read 與含寫入各跑一次）。"""
from ticket_system.commands.fields import _print_no_write_entry_hint
from ticket_system.lib.file_conflict import (
    NO_WRITE_ENTRY_HINT,
    has_no_write_entry,
    no_write_entry_hint,
    write_files,
)

ALL_READ = ["a.py::read", "b.py::read"]
WITH_WRITE = ["a.py::read", "b.py::write"]


def _t(files, ttype="IMP"):
    return {"type": ttype, "where": {"files": files}}


def test_all_read_hints_and_with_write_does_not():
    assert no_write_entry_hint(_t(ALL_READ)) == NO_WRITE_ENTRY_HINT
    assert no_write_entry_hint(_t(WITH_WRITE)) == ""


def test_ana_unmarked_defaults_read_hints():
    assert has_no_write_entry(_t(["a.py"], "ANA"))
    assert not has_no_write_entry(_t(["a.py"], "IMP"))


def test_empty_files_no_hint():
    assert no_write_entry_hint(_t([])) == ""


def test_same_source_as_track_commit_condition():
    for files in (ALL_READ, WITH_WRITE, []):
        t = _t(files)
        assert has_no_write_entry(t) == (bool(files) and not write_files(t))


def test_set_where_path_prints_hint_only_when_no_write(capsys):
    _print_no_write_entry_hint("IMP", ALL_READ)
    assert NO_WRITE_ENTRY_HINT in capsys.readouterr().out
    _print_no_write_entry_hint("IMP", WITH_WRITE)
    assert capsys.readouterr().out == ""
