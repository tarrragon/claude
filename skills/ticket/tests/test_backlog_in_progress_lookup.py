"""
找 in_progress 票的三處掃描納入 backlog 目錄（3.9.0-W1-001.4 B4）：
- .claude/lib/hook_ticket.find_active_in_progress_ticket
- .claude/hooks/analysis-before-edit-checkpoint-hook._in_progress_ticket_paths
- .claude/skills/ticket/hooks/acceptance-gate-hook.expand_parent_coordination_ids

每處都以「同內容票放在 backlog 目錄」找得到、「放在版本目錄」維持找得到（E1 對照）。
"""

import importlib.util
import logging
import sys
from pathlib import Path

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[3]
for extra in (CLAUDE_DIR / "hooks", CLAUDE_DIR):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from lib import hook_ticket  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analysis_hook = _load(
    "analysis_before_edit_checkpoint_hook_backlog",
    CLAUDE_DIR / "hooks" / "analysis-before-edit-checkpoint-hook.py")
acceptance_hook = _load(
    "acceptance_gate_hook_backlog",
    CLAUDE_DIR / "skills" / "ticket" / "hooks" / "acceptance-gate-hook.py")

TICKET_ID = "3.9.0-W1-005"
CHILD_ID = "3.9.0-W1-005.1"


def _ticket(ticket_id: str, **extra) -> str:
    fields = {"id": ticket_id, "title": "T", "type": "IMP", "status": "in_progress",
              "version": "backlog", **extra}
    return "---\n" + "\n".join(f"{k}: {v}" for k, v in fields.items()) + "\n---\n\n# Body\n"


def _put(root: Path, where: str, ticket_id: str, **extra) -> Path:
    directories = {
        "backlog": root / "docs" / "work-logs" / "backlog" / "tickets",
        "hierarchical": root / "docs" / "work-logs" / "v3" / "v3.9" / "v3.9.0" / "tickets",
    }
    directory = directories[where]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{ticket_id}.md"
    path.write_text(_ticket(ticket_id, **extra), encoding="utf-8")
    return path


class TestHookTicketFindActive:
    def test_backlog_in_progress_ticket_found(self, tmp_path):
        _put(tmp_path, "backlog", TICKET_ID)
        found = hook_ticket.find_active_in_progress_ticket(tmp_path, logging.getLogger("t"))
        assert found is not None and found["id"] == TICKET_ID

    def test_versioned_in_progress_ticket_still_found(self, tmp_path):
        _put(tmp_path, "hierarchical", TICKET_ID, version="3.9.0")
        found = hook_ticket.find_active_in_progress_ticket(tmp_path, logging.getLogger("t"))
        assert found is not None and found["id"] == TICKET_ID

    def test_pending_backlog_ticket_not_returned(self, tmp_path):
        _put(tmp_path, "backlog", TICKET_ID, status="pending")
        assert hook_ticket.find_active_in_progress_ticket(
            tmp_path, logging.getLogger("t")) is None


class TestAnalysisBeforeEditHook:
    def test_backlog_in_progress_path_found(self, tmp_path):
        path = _put(tmp_path, "backlog", TICKET_ID)
        assert analysis_hook._in_progress_ticket_paths(tmp_path) == [path]

    def test_versioned_path_still_found(self, tmp_path):
        path = _put(tmp_path, "hierarchical", TICKET_ID, version="3.9.0")
        assert analysis_hook._in_progress_ticket_paths(tmp_path) == [path]

    def test_pending_backlog_ticket_not_listed(self, tmp_path):
        _put(tmp_path, "backlog", TICKET_ID, status="pending")
        assert analysis_hook._in_progress_ticket_paths(tmp_path) == []


class TestAcceptanceGateCoordinationExpansion:
    def test_backlog_coordination_child_expanded(self, tmp_path):
        _put(tmp_path, "backlog", CHILD_ID, status="pending", parent_id=TICKET_ID,
             coordination="true")
        ids = acceptance_hook.expand_parent_coordination_ids(
            [TICKET_ID], tmp_path, logging.getLogger("t"))
        assert ids == [CHILD_ID]

    def test_non_coordination_backlog_child_not_expanded(self, tmp_path):
        _put(tmp_path, "backlog", CHILD_ID, status="pending", parent_id=TICKET_ID)
        assert acceptance_hook.expand_parent_coordination_ids(
            [TICKET_ID], tmp_path, logging.getLogger("t")) == []
