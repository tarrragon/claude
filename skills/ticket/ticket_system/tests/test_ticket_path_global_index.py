"""load_ticket / get_ticket_path 直接路徑落空時改走全域索引（3.9.0-W1-001.1.7）。"""

from pathlib import Path

import pytest

from ticket_system.lib import parser, paths

TICKET_ID = "1.0.0-W1-001"
BIRTH_VERSION = "1.0.0"
HOME_VERSION = "2.0.0"


def _write_ticket(directory: Path, ticket_id: str, version: str = BIRTH_VERSION) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{ticket_id}.md"
    path.write_text(
        f"---\nid: {ticket_id}\ntitle: t\nstatus: pending\nversion: {version}\n---\n\n# body\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def state_root(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "get_ticket_state_root", lambda: tmp_path)
    parser._ticket_cache.clear()
    return tmp_path


def test_moved_ticket_found_by_get_ticket_path(state_root):
    moved = _write_ticket(paths.get_tickets_dir(HOME_VERSION), TICKET_ID)
    assert paths.get_ticket_path(BIRTH_VERSION, TICKET_ID) == moved


def test_moved_ticket_found_by_load_ticket(state_root):
    _write_ticket(paths.get_tickets_dir(HOME_VERSION), TICKET_ID)
    ticket = parser.load_ticket(BIRTH_VERSION, TICKET_ID)
    assert ticket is not None and ticket["id"] == TICKET_ID


def test_direct_path_unchanged_when_present(state_root):
    direct = _write_ticket(paths.get_tickets_dir(BIRTH_VERSION), TICKET_ID)
    _write_ticket(paths.get_tickets_dir(HOME_VERSION), TICKET_ID)
    assert paths.get_ticket_path(BIRTH_VERSION, TICKET_ID) == direct


def test_wrong_version_misses_index_and_returns_default_path(state_root):
    _write_ticket(paths.get_tickets_dir(HOME_VERSION), TICKET_ID)
    result = paths.get_ticket_path("3.0.0", TICKET_ID)
    assert result == paths.get_tickets_dir("3.0.0") / f"{TICKET_ID}.md"
    assert parser.load_ticket("3.0.0", TICKET_ID) is None


def test_missing_ticket_still_returns_default_md_path(state_root):
    result = paths.get_ticket_path(BIRTH_VERSION, "1.0.0-W9-999")
    assert result == paths.get_tickets_dir(BIRTH_VERSION) / "1.0.0-W9-999.md"
    assert parser.load_ticket(BIRTH_VERSION, "1.0.0-W9-999") is None
