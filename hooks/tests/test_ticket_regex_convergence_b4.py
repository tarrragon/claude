"""001.2.5 B4：5 個檔案改用 lib.ticket_id_pattern 常數的收斂測試。

兩類斷言：
1. 等價：原 regex 與新常數在同一語料上的 search/match 結果逐項相同（含反對照）
2. 收斂：本批檔案不再自帶 ticket ID regex 字面
"""
import re
import sys
from pathlib import Path

import pytest

_CLAUDE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CLAUDE_DIR))

from lib.ticket_id_pattern import (  # noqa: E402
    FILENAME_PREFIX_RE,
    SEARCH_WITH_SUFFIX_RE,
    WAVE_ONLY_BOUNDED_RE,
    WHEN_TICKET_REF_RE,
)

# 原 regex 字面（修改前各檔自帶）
OLD_CHECKER = r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*"
OLD_AUQ = r"W\d+-\d+"
OLD_PROMPT_VERSIONED = r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*"
OLD_WORKLOG = r"\d+\.\d+\.\d+-W\d+-.+\.md"
OLD_LAYER = r"\bW\d+\b"

SEARCH_CORPUS = [
    "3.9.0-W1-001.2.5",
    "see 3.9.0-W1-001 and more",
    "W1-001",
    "xW1-001",
    "W12-3.4.5 tail",
    "W1",
    "W1 wave",
    "aW1b",
    "W-1",
    "3.9-W1-001",
    "no ticket here",
    "",
]

MATCH_CORPUS = [
    "3.9.0-W1-001.md",
    "3.9.0-W1-.md",
    "3.9.0-W1-001.txt",
    "v3.9.0-W1-001.md",
    "W1-001.md",
    "",
]


def _search_span(pattern, text):
    m = pattern.search(text)
    return (m.start(), m.group(0)) if m else None


@pytest.mark.parametrize("text", SEARCH_CORPUS)
def test_checker_equivalent(text):
    old = re.compile(OLD_CHECKER)
    assert _search_span(old, text) == _search_span(SEARCH_WITH_SUFFIX_RE, text)


@pytest.mark.parametrize("text", SEARCH_CORPUS)
def test_auq_equivalent_as_bool(text):
    old = re.compile(OLD_AUQ)
    assert bool(old.search(text)) == bool(WHEN_TICKET_REF_RE.search(text))


@pytest.mark.parametrize("text", SEARCH_CORPUS)
def test_prompt_versioned_equivalent(text):
    old = re.compile(OLD_PROMPT_VERSIONED, re.IGNORECASE)
    new = re.compile(SEARCH_WITH_SUFFIX_RE.pattern, re.IGNORECASE)
    assert _search_span(old, text) == _search_span(new, text)


@pytest.mark.parametrize("text", MATCH_CORPUS)
def test_worklog_equivalent(text):
    old = re.compile(OLD_WORKLOG)
    assert bool(old.match(text)) == bool(FILENAME_PREFIX_RE.match(text))


@pytest.mark.parametrize("text", SEARCH_CORPUS)
def test_layer_wave_equivalent(text):
    old = re.compile(OLD_LAYER)
    assert _search_span(old, text) == _search_span(WAVE_ONLY_BOUNDED_RE, text)


@pytest.mark.parametrize("text", SEARCH_CORPUS)
def test_prompt_bare_equivalent(text):
    from lib.ticket_id_pattern import BARE_SUFFIX_RE

    old = re.compile(r"W\d+-\d+(?:\.\d+)*", re.IGNORECASE)
    new = re.compile(BARE_SUFFIX_RE.pattern, re.IGNORECASE)
    assert _search_span(old, text) == _search_span(new, text)


def test_prompt_submit_has_no_bare_literal():
    src = (Path(__file__).resolve().parents[1] / "prompt-submit-hook.py").read_text(encoding="utf-8")
    assert r"W\d+-\d+(?:\.\d+)*" not in src


def test_equivalence_positive_and_negative_controls():
    """E2：對照輸入確認等價測試本身有鑑別力。"""
    assert SEARCH_WITH_SUFFIX_RE.search("3.9.0-W1-001.2.5")
    assert not SEARCH_WITH_SUFFIX_RE.search("W1-001")
    assert WAVE_ONLY_BOUNDED_RE.search("W1 wave")
    assert not WAVE_ONLY_BOUNDED_RE.search("aW1b")


_HOOKS = _CLAUDE_DIR / "hooks"
_CONVERGED = [
    (_HOOKS / "acceptance_checkers" / "hook_protection_acceptance_checker.py", OLD_CHECKER),
    (_HOOKS / "auq-option-pattern-detector-hook.py", OLD_AUQ),
    (_HOOKS / "prompt-submit-hook.py", OLD_PROMPT_VERSIONED),
    (_HOOKS / "worklog-path-guard-hook.py", OLD_WORKLOG),
    (_CLAUDE_DIR / "skills" / "tdd" / "hooks" / "layer-boundary-validator-hook.py", OLD_LAYER),
]


@pytest.mark.parametrize("path,literal", _CONVERGED, ids=[p.name for p, _ in _CONVERGED])
def test_file_no_longer_owns_regex_literal(path, literal):
    assert literal not in path.read_text(encoding="utf-8")


def test_positive_control_literal_scan_detects_old_form():
    """E2：掃描函式對含舊字面的文字確實為紅。"""
    assert OLD_CHECKER in 'x = re.compile(r"' + OLD_CHECKER + '")'
