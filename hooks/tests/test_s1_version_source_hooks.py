"""S1 呼叫端（hooks）版本取值測試：票搬出出生版本目錄後，取 version 欄位而非 ID 前綴。

fixture：ID 前綴 3.9.0，票檔實際位於 v3.9.1 目錄且 version 欄位為 3.9.1。
E1：修改前以前綴／版本推導的平面路徑不存在，結果為空；修改後經 version 欄位／全域索引取得。
"""

import importlib.util
import logging
import sys
from pathlib import Path

import pytest

_HOOKS_DIR = Path(__file__).parent.parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

from acceptance_checkers.sibling_checker import find_pending_sibling_tickets  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "parallel_claim_audit_hook_s1", _HOOKS_DIR / "parallel-claim-audit-hook.py"
)
_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hook)

_LOGGER = logging.getLogger("test_s1_version_source")
MOVED_VERSION = "3.9.1"
BORN_VERSION = "3.9.0"


def _write_ticket(tickets_dir: Path, ticket_id: str, status: str, version: str) -> None:
    (tickets_dir / f"{ticket_id}.md").write_text(
        f"---\nid: {ticket_id}\nstatus: {status}\nversion: {version}\n"
        f"who:\n  current: someone\nstarted_at: '2026-12-09T10:00:00'\n---\n\n# body\n",
        encoding="utf-8",
    )


@pytest.fixture
def moved_project(tmp_path, monkeypatch):
    """票已搬到 v3.9.1 目錄；v3.9.0 目錄不存在。"""
    monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    tickets_dir = tmp_path / "docs" / "work-logs" / "v3" / "v3.9" / "v3.9.1" / "tickets"
    tickets_dir.mkdir(parents=True)
    _write_ticket(tickets_dir, f"{BORN_VERSION}-W1-001", "in_progress", MOVED_VERSION)
    _write_ticket(tickets_dir, f"{BORN_VERSION}-W1-002", "pending", MOVED_VERSION)
    _write_ticket(tickets_dir, f"{BORN_VERSION}-W2-003", "pending", MOVED_VERSION)
    return tmp_path


def test_sibling_checker_finds_siblings_in_moved_version_dir(moved_project):
    result = find_pending_sibling_tickets(f"{BORN_VERSION}-W1-001", moved_project, _LOGGER)
    assert result == [f"{BORN_VERSION}-W1-002"]


def test_parallel_claim_snapshot_uses_version_field(moved_project):
    wave, snapshot = _hook.build_same_wave_snapshot(
        f"{BORN_VERSION}-W1-001", moved_project, _LOGGER
    )
    assert wave == 1
    assert [s["id"] for s in snapshot] == [f"{BORN_VERSION}-W1-001"]
