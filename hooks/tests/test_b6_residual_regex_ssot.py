"""3.9.0-W1-001.2.7 殘留 regex 改用 ticket_id_pattern 常數的結構守衛與等價斷言。"""

import sys
from pathlib import Path

_CLAUDE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_CLAUDE))

from lib import ticket_id_pattern as P  # noqa: E402

_FILES = {
    "signals": _CLAUDE / "skills/wrap-decision/hooks/tripwire/signals.py",
    "hook_ticket": _CLAUDE / "lib/hook_ticket.py",
    "validator": _CLAUDE / "skills/ticket/ticket_system/lib/ticket_validator.py",
}


def test_constant_patterns_equal_original_strings():
    assert P.FEAT_BRANCH_PREFIX_RE.pattern == r"feat/(?P<id>[0-9.]+-W\d+-\d+)"
    assert P.VERSION_PREFIX_RE.pattern == r"(\d+\.\d+\.\d+)-W"
    assert P.WAVE_INFIX_RE.pattern == r"-W(\d+)-"


_PHASE4_CHECKER = _CLAUDE / "hooks/acceptance_checkers/phase4_review_checker.py"
_PHASE4_OLD_LITERAL = r'r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*"'


def test_phase4_checker_source_has_no_old_literal():
    assert _PHASE4_OLD_LITERAL not in _PHASE4_CHECKER.read_text(encoding="utf-8")


def test_phase4_checker_regex_equivalent_to_ssot():
    import re

    old = re.compile(r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*")
    for text in ("審查已於 3.9.0-W1-001.2.3 完成", "無票號"):
        assert bool(old.search(text)) == bool(P.SEARCH_WITH_SUFFIX_RE.search(text))
    assert old.search("審查已於 3.9.0-W1-001.2.3 完成")


def test_no_inline_ticket_regex_left():
    for name, path in _FILES.items():
        src = path.read_text(encoding="utf-8")
        for frag in (r"-W(\d+)-'", r"\.\d+)-W'", r"feat/(?P<id>"):
            assert frag not in src, (name, frag)
