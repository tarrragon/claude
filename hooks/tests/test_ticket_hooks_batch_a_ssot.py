"""S2 B1（3.9.0-W1-001.2.2）：ticket skill hooks 批 A 收斂至 ticket_id_pattern SSOT。

兩類驗證：
- 靜態：5 支 hook 不再自帶 ticket ID regex 字面，且 import SSOT
- 等價：SSOT 常數與原 regex 字面在同一語料上的命中集合逐一相同
"""

import importlib.util
import re
import sys
from pathlib import Path

import pytest

_CLAUDE_DIR = Path(__file__).resolve().parents[2]
_HOOKS_DIR = _CLAUDE_DIR / "skills" / "ticket" / "hooks"
sys.path.insert(0, str(_CLAUDE_DIR))
sys.path.insert(0, str(_CLAUDE_DIR / "hooks"))

from lib.ticket_id_pattern import (  # noqa: E402
    FULL_ANCHORED_RE,
    SEARCH_LOOKAROUND_RE,
    SEARCH_WITH_SUFFIX_RE,
)

BATCH_A_FILES = [
    "acceptance-gate-hook.py",
    "agent-dispatch-validation-hook.py",
    "agent-ticket-validation-hook.py",
    "handoff-cleanup-hook.py",
    "ticket-id-validator-hook.py",
]

# 與驗收 G1 同形：ticket ID regex 的 wave 片段字面
_OWN_REGEX_RE = re.compile(r"-W\\d|W\\d|\\d\+\\\.\\d\+\\\.\\d\+")

CORPUS = [
    "3.9.0-W1-001",
    "3.9.0-W1-001.2.2",
    "x 3.9.0-W1-001.2.2 y",
    "a3.9.0-W1-001",
    "3.9.0-W1-001.",
    "3.9.0-W1-001.2.",
    "3.9.0-W1-001-slug",
    "W1-001",
    "3.9.0-W12-0034.5",
    "Ticket: 3.9.0-W1-001.2",
    "#Ticket-3.9.0-W1-001.2",
    "[Ticket 3.9.0-W1-001.2]",
    "ticket_id: \"3.9.0-W1-001.2\"",
    "id: '3.9.0-W1-001'",
    "# [3.9.0-W1-001.2]:",
    "# 3.9.0-W1-001",
    "(3.9.0-W1-001.2)",
    "/3.9.0-W1-001/",
    "-3.9.0-W1-001",
]


@pytest.mark.parametrize("name", BATCH_A_FILES)
def test_no_own_ticket_id_regex(name):
    src = (_HOOKS_DIR / name).read_text(encoding="utf-8")
    hits = [ln for ln in src.splitlines() if _OWN_REGEX_RE.search(ln)]
    assert hits == []


@pytest.mark.parametrize("name", BATCH_A_FILES)
def test_imports_ssot(name):
    src = (_HOOKS_DIR / name).read_text(encoding="utf-8")
    assert "lib.ticket_id_pattern" in src


def _hits(pattern, text):
    return [m.group(0) for m in re.finditer(pattern, text)]


@pytest.mark.parametrize("text", CORPUS)
def test_with_suffix_equivalent_to_legacy(text):
    legacy = r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*"
    assert _hits(SEARCH_WITH_SUFFIX_RE, text) == _hits(legacy, text)
    assert bool(re.fullmatch(SEARCH_WITH_SUFFIX_RE, text)) == bool(re.fullmatch(legacy, text))


@pytest.mark.parametrize("text", CORPUS)
def test_lookaround_equivalent_to_legacy(text):
    legacy = r"(?<![.\w])(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)(?![\w])"
    assert re.findall(SEARCH_LOOKAROUND_RE, text) == re.findall(legacy, text)


@pytest.mark.parametrize("text", CORPUS)
def test_anchored_equivalent_to_legacy(text):
    legacy = r"^(\d+\.\d+\.\d+)-W(\d+)-(\d+(?:\.\d+)*)(-[a-z0-9][a-z0-9-]{0,59})?$"
    old = re.match(legacy, text)
    new = re.match(FULL_ANCHORED_RE.pattern, text)
    assert (old.groups() if old else None) == (new.groups() if new else None)


def _load(name):
    spec = importlib.util.spec_from_file_location("b1_" + name.replace("-", "_"), _HOOKS_DIR / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("text", CORPUS)
def test_agent_ticket_validation_patterns_equivalent(text):
    mod = _load("agent-ticket-validation-hook.py")
    legacy = [
        r"Ticket:\s*(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)",
        r"#Ticket-(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)",
        r"\[Ticket\s+(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)\]",
    ]
    assert len(mod.TICKET_ID_PATTERNS) == len(legacy)
    for new_p, old_p in zip(mod.TICKET_ID_PATTERNS, legacy):
        assert re.findall(new_p, text) == re.findall(old_p, text)


@pytest.mark.parametrize("text", CORPUS)
def test_validator_markers_equivalent(text):
    mod = _load("ticket-id-validator-hook.py")
    legacy = [
        r"^ticket_id:\s*[\"']?(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)[\"']?",
        r"^id:\s*[\"']?(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)[\"']?",
        r"^# [\[\#]?(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)[\]\:]?",
    ]
    assert len(mod.TICKET_ID_MARKERS) == len(legacy)
    for new_p, old_p in zip(mod.TICKET_ID_MARKERS, legacy):
        assert re.findall(new_p, text) == re.findall(old_p, text)
    old = re.match(r"^(\d+\.\d+\.\d+)-W(\d+)-(\d+(?:\.\d+)*)(-[a-z0-9][a-z0-9-]{0,59})?$", text)
    new = re.match(mod.TICKET_ID_REGEX, text)
    assert (old.groups() if old else None) == (new.groups() if new else None)
