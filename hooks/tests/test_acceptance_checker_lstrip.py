"""3.7.0-W1-201：路徑正規化只去字面 ./ 前綴，不可剝掉 .claude/ 開頭的點。"""

import sys
from pathlib import Path

import pytest

_hooks_dir = Path(__file__).resolve().parent.parent
if str(_hooks_dir) not in sys.path:
    sys.path.insert(0, str(_hooks_dir))

from acceptance_checkers.acceptance_checker import _is_doc_path
from acceptance_checkers.experiment_artifact_checker import _normalize_path


@pytest.mark.parametrize(
    "raw,expected",
    [
        (".claude/hooks/x.py", ".claude/hooks/x.py"),
        ("  .claude/rules/a.md ", ".claude/rules/a.md"),
        ("./x", "x"),
        ("././x", "x"),
        ("x/y", "x/y"),
    ],
)
def test_normalize_path_strips_only_literal_prefix(raw, expected):
    assert _normalize_path(raw) == expected


def test_is_doc_path_claude_prefix_matches():
    # 改前：lstrip 剝成 claude/rules/x.txt，前綴比對不命中
    assert _is_doc_path(".claude/rules/x.txt") is True


def test_is_doc_path_dot_slash_prefix_matches():
    assert _is_doc_path("./docs/x.txt") is True


def test_is_doc_path_non_doc_not_matched():
    assert _is_doc_path("./src/x.py") is False
