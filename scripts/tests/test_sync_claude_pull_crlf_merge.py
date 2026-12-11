"""sync-claude-pull three_way_merge_file 的 CRLF 工作區處理（tarrragon/claude#158）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_crlf", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_crlf"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

BASE = b"line1\nline2\nline3\n"
UP_MOD = b"line1\nline2 changed\nline3\n"


def _crlf(b: bytes) -> bytes:
    return b.replace(b"\n", b"\r\n")


def _merge(tmp_path, base, local, upstream):
    lp = up = None
    if local is not None:
        lp = tmp_path / "local.txt"
        lp.write_bytes(local)
    if upstream is not None:
        up = tmp_path / "up.txt"
        up.write_bytes(upstream)
    return pull.three_way_merge_file(base, lp, up)


def test_crlf_only_upstream_modified_takes_upstream(tmp_path):
    merged, conflict = _merge(tmp_path, BASE, _crlf(BASE), UP_MOD)
    assert not conflict
    assert merged == _crlf(UP_MOD)


def test_crlf_only_upstream_deleted_follows_delete(tmp_path):
    assert _merge(tmp_path, BASE, _crlf(BASE), None) == (None, False)


def test_lf_control_unchanged(tmp_path):
    assert _merge(tmp_path, BASE, BASE, UP_MOD) == (UP_MOD, False)
    assert _merge(tmp_path, BASE, BASE, None) == (None, False)


def test_crlf_with_real_local_edit_retained_on_delete(tmp_path):
    local = _crlf(b"line1\nmine\nline3\n")
    assert _merge(tmp_path, BASE, local, None) == (local, False)


def test_crlf_with_real_local_edit_merges_non_overlapping(tmp_path):
    base = b"a\nb\nc\nd\ne\n"
    local = _crlf(b"A\nb\nc\nd\ne\n")
    upstream = b"a\nb\nc\nd\nE\n"
    merged, conflict = _merge(tmp_path, base, local, upstream)
    assert not conflict
    assert merged == _crlf(b"A\nb\nc\nd\nE\n")


def test_crlf_real_conflict_still_conflicts(tmp_path):
    local = _crlf(b"line1\nmine\nline3\n")
    _, conflict = _merge(tmp_path, BASE, local, UP_MOD)
    assert conflict


def test_mixed_newlines_lone_lf_not_converted(tmp_path):
    base = b"a\nb\nc\nd\ne\n"
    local = b"A\r\nb\nc\nd\ne\n"
    upstream = b"a\nb\nc\nd\nE\n"
    merged, conflict = _merge(tmp_path, base, local, upstream)
    assert not conflict
    assert merged == b"A\r\nb\nc\nd\nE\n"


def test_mixed_vs_pure_crlf_positive_control(tmp_path):
    # 正向對照：純 CRLF 仍還原為 CRLF，混用檔不轉換
    base = b"a\nb\nc\nd\ne\n"
    upstream = b"a\nb\nc\nd\nE\n"
    pure, _ = _merge(tmp_path, base, _crlf(base), upstream)
    mixed, _ = _merge(tmp_path, base, b"a\r\nb\nc\nd\ne\n", upstream)
    assert pure == _crlf(upstream)
    assert mixed == b"a\r\nb\nc\nd\nE\n"


def test_binary_with_nul_not_treated_as_crlf_checkout(tmp_path):
    base = b"\x00a\nb\n"
    upstream = b"\x00a\nB\n"
    merged, _ = _merge(tmp_path, base, _crlf(base), upstream)
    assert merged != _crlf(upstream)
