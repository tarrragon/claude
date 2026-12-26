"""3.11.0-W1-833：requires_hook_evidence 是建票端與結案 gate 共用的判定。"""

import logging
import sys
from pathlib import Path

import pytest

_hooks_dir = Path(__file__).parent.parent
if str(_hooks_dir) not in sys.path:
    sys.path.insert(0, str(_hooks_dir))

from acceptance_checkers import hook_protection_acceptance_checker as checker

LOGGER = logging.getLogger("test_requires_evidence")


def _fm(ticket_type, files):
    return {"id": "0.1.0-W1-001", "type": ticket_type, "where": {"files": files}}


@pytest.mark.parametrize(
    "ticket_type,files,expected",
    [
        ("IMP", [".claude/hooks/foo.py"], True),
        ("imp", [".claude/hooks/foo.py::write"], True),
        ("IMP", [".claude/hooks/hook-dispatch-registry.json"], True),
        ("IMP", [".claude/hooks/README.md", ".claude/hooks/foo.py"], True),
        ("IMP", [".claude/hooks/foo.py::read"], False),
        ("IMP", ["src/a.py"], False),
        ("IMP", [], False),
        ("ANA", [".claude/hooks/foo.py"], False),
        ("DOC", [".claude/hooks/README.md"], False),
        (None, [".claude/hooks/foo.py"], False),
    ],
)
def test_requires_hook_evidence(ticket_type, files, expected):
    assert checker.requires_hook_evidence(_fm(ticket_type, files), LOGGER) is expected


@pytest.mark.parametrize(
    "ticket_type,files",
    [("ANA", [".claude/hooks/foo.py"]), ("IMP", ["src/a.py"])],
)
def test_gate_skips_when_evidence_not_required(ticket_type, files):
    assert checker.check_hook_protection_acceptance(_fm(ticket_type, files), LOGGER) == (
        False,
        None,
    )


def test_gate_follows_shared_predicate(monkeypatch):
    """gate 經由共用函式判定：替換該函式即改變 gate 的結果。"""
    fm = _fm("IMP", [".claude/hooks/foo.py"])
    assert checker.check_hook_protection_acceptance(fm, LOGGER)[0] is True
    monkeypatch.setattr(checker, "requires_hook_evidence", lambda f, lg: False)
    assert checker.check_hook_protection_acceptance(fm, LOGGER) == (False, None)
