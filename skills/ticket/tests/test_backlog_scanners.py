"""
掃描器納入 backlog（3.9.0-W1-001.4 B3）：track_query、topic_backfill、audit_version
都看得到 docs/work-logs/backlog/tickets/ 的票；audit 對 backlog 票以「目錄 = backlog 且
version 欄位 = backlog」為一致，ID 前綴不同不算違規。
"""

from pathlib import Path

import pytest
import yaml

import ticket_system.commands.topic_backfill as topic_backfill_mod
import ticket_system.lib.audit_version as audit_mod
import ticket_system.lib.paths as paths_mod
from ticket_system.commands import track_query

BACKLOG_ID = "0.20.0-W3-005"
VERSIONED_ID = "0.20.0-W3-001"


def _write(root: Path, ticket_id: str, directory: Path, version: str, **fields) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    data = {"id": ticket_id, "title": "T", "type": "IMP", "status": "pending",
            "version": version, **fields}
    path = directory / f"{ticket_id}.md"
    path.write_text("---\n" + yaml.dump(data, allow_unicode=True) + "---\n\n# Body\n",
                    encoding="utf-8")
    return path


def _backlog_dir(root: Path) -> Path:
    return root / "docs" / "work-logs" / "backlog" / "tickets"


def _version_dir(root: Path) -> Path:
    return root / "docs" / "work-logs" / "v0" / "v0.20" / "v0.20.0" / "tickets"


@pytest.fixture
def root(tmp_path, monkeypatch):
    for module in (paths_mod, topic_backfill_mod, audit_mod):
        monkeypatch.setattr(module, "get_ticket_state_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_project_root", lambda: tmp_path)
    return tmp_path


class TestTrackQueryScan:
    def test_resolve_finds_backlog_ticket(self, root):
        _write(root, BACKLOG_ID, _backlog_dir(root), "backlog", previous_ids=["0.19.0-W1-009"])
        _write(root, VERSIONED_ID, _version_dir(root), "0.20.0")
        found = track_query.resolve_previous_id("0.19.0-W1-009")
        assert [m["id"] for m in found] == [BACKLOG_ID]
        assert "backlog" in found[0]["path"]

    def test_version_ticket_still_found(self, root):
        _write(root, VERSIONED_ID, _version_dir(root), "0.20.0")
        assert [m["id"] for m in track_query.resolve_previous_id(VERSIONED_ID)] == [VERSIONED_ID]


class TestTopicBackfillScan:
    def test_backlog_file_listed(self, root):
        backlog = _write(root, BACKLOG_ID, _backlog_dir(root), "backlog")
        versioned = _write(root, VERSIONED_ID, _version_dir(root), "0.20.0")
        files = topic_backfill_mod._iter_ticket_files()
        assert backlog in files and versioned in files

    def test_backlog_pending_id_listed(self, root):
        _write(root, BACKLOG_ID, _backlog_dir(root), "backlog")
        assert BACKLOG_ID in topic_backfill_mod.list_pending_ticket_ids()


class TestAuditVersion:
    def test_backlog_ticket_scanned_with_backlog_directory_version(self, root):
        _write(root, BACKLOG_ID, _backlog_dir(root), "backlog")
        scanned = {t.ticket_id: t for t in audit_mod.scan_all_tickets()}
        info = scanned[BACKLOG_ID]
        assert info.directory_version == "backlog"
        assert info.frontmatter_version == "backlog"
        assert info.id_version == "0.20.0"

    def test_consistent_backlog_ticket_has_no_mismatch(self, root):
        _write(root, BACKLOG_ID, _backlog_dir(root), "backlog")
        assert audit_mod.detect_mismatches(audit_mod.scan_all_tickets()) == []

    def test_backlog_directory_with_version_frontmatter_is_mismatch(self, root):
        """E2 正向對照：放在 backlog 目錄卻寫一般版本，仍須被抓出。"""
        _write(root, BACKLOG_ID, _backlog_dir(root), "0.20.0")
        mismatches = audit_mod.detect_mismatches(audit_mod.scan_all_tickets())
        assert [m.mismatch_type for m in mismatches] == ["frontmatter_vs_directory"]

    def test_version_directory_with_backlog_frontmatter_is_mismatch(self, root):
        _write(root, VERSIONED_ID, _version_dir(root), "backlog")
        types = {m.mismatch_type for m in audit_mod.detect_mismatches(audit_mod.scan_all_tickets())}
        assert "frontmatter_vs_directory" in types

    def test_migrated_ticket_with_birth_version_prefix_has_no_mismatch(self, root):
        """001.3 後票號前綴是出生版本：ID 3.9.0、目錄與 version 皆 3.10.0 不報任何 mismatch。"""
        directory = root / "docs" / "work-logs" / "v3" / "v3.10" / "v3.10.0" / "tickets"
        _write(root, "3.9.0-W1-001", directory, "3.10.0")
        scanned = audit_mod.scan_all_tickets()
        assert [(t.id_version, t.directory_version) for t in scanned] == [("3.9.0", "3.10.0")]
        assert audit_mod.detect_mismatches(scanned) == []

    def test_migrated_ticket_with_wrong_frontmatter_still_mismatch(self, root):
        """E2 正向對照：目錄 3.10.0 但 version 欄位 3.9.0，仍報 frontmatter_vs_directory。"""
        directory = root / "docs" / "work-logs" / "v3" / "v3.10" / "v3.10.0" / "tickets"
        _write(root, "3.9.0-W1-001", directory, "3.9.0")
        types = [m.mismatch_type for m in audit_mod.detect_mismatches(audit_mod.scan_all_tickets())]
        assert types == ["frontmatter_vs_directory"]

    def test_regular_version_ticket_unchanged(self, root):
        _write(root, VERSIONED_ID, _version_dir(root), "0.20.0")
        scanned = audit_mod.scan_all_tickets()
        assert [t.directory_version for t in scanned] == ["0.20.0"]
        assert audit_mod.detect_mismatches(scanned) == []
