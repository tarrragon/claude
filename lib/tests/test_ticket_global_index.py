"""ticket ID 全域索引與單一版本取值（3.9.0-W1-001.1.1）。"""
import sys
from pathlib import Path

from lib import hook_ticket
from lib.hook_ticket import (
    extract_version_from_ticket_id,
    find_ticket_file,
    find_ticket_path_in_index,
)

_TICKET_SKILL_DIR = Path(__file__).resolve().parents[2] / "skills" / "ticket"


def _write_ticket(root: Path, rel_dir: str, ticket_id: str, version: str) -> Path:
    d = root / "docs" / "work-logs" / rel_dir / "tickets"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{ticket_id}.md"
    p.write_text(f"---\nid: {ticket_id}\nversion: {version}\n---\n\nbody\n", encoding="utf-8")
    return p


def test_index_finds_ticket_moved_out_of_birth_version_dir(tmp_path):
    moved = _write_ticket(tmp_path, "v3/v3.10/v3.10.0", "3.9.0-W1-900", "3.10.0")
    assert find_ticket_path_in_index("3.9.0-W1-900", tmp_path) == moved
    assert find_ticket_file("3.9.0-W1-900", tmp_path) == moved


def test_extract_version_reads_version_field_not_id_prefix(tmp_path, monkeypatch):
    _write_ticket(tmp_path, "v3/v3.10/v3.10.0", "3.9.0-W1-901", "3.10.0")
    monkeypatch.setattr(hook_ticket, "get_shared_state_root", lambda: tmp_path)
    assert extract_version_from_ticket_id("3.9.0-W1-901") == "3.10.0"


def test_extract_version_falls_back_to_id_prefix_when_no_ticket(tmp_path, monkeypatch):
    monkeypatch.setattr(hook_ticket, "get_shared_state_root", lambda: tmp_path)
    assert extract_version_from_ticket_id("3.9.0-W1-999") == "3.9.0"
    assert extract_version_from_ticket_id("invalid") is None


def test_index_rebuilds_after_ticket_added(tmp_path):
    assert find_ticket_path_in_index("3.9.0-W1-902", tmp_path) is None
    p = _write_ticket(tmp_path, "v3/v3.10/v3.10.0", "3.9.0-W1-902", "3.10.0")
    assert find_ticket_path_in_index("3.9.0-W1-902", tmp_path) == p


def test_validator_reexports_single_definition():
    if str(_TICKET_SKILL_DIR) not in sys.path:
        sys.path.insert(0, str(_TICKET_SKILL_DIR))
    from ticket_system.lib import ticket_validator

    assert ticket_validator.extract_version_from_ticket_id is extract_version_from_ticket_id
