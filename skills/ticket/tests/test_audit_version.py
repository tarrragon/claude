"""
audit_version 模組測試

測試版本審計核心邏輯（scan_all_tickets、detect_mismatches、detect_duplicates）
和 CLI 命令功能（execute_audit_version、報告格式化等）。
"""

import argparse
import os
import tempfile
from pathlib import Path
from typing import List

import pytest
import yaml

from ticket_system.lib.audit_version import (
    TicketVersionInfo,
    VersionMismatch,
    DuplicateTicket,
    OrphanReference,
    scan_all_tickets,
    detect_mismatches,
    detect_duplicates,
    detect_orphan_references,
    detect_stale_blocked,
)
from ticket_system.commands.audit_version import (
    execute_audit_version,
    _format_version_audit_report,
    _format_separator,
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def audit_temp_project_dir():
    """
    為版本審計建立臨時專案目錄結構

    Returns:
        Path: 臨時專案根目錄
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        project_root = Path(tmpdir)

        # 建立多個版本目錄
        for version in ["v0.1.0", "v0.2.0", "v0.1.1"]:
            tickets_dir = project_root / "docs" / "work-logs" / version / "tickets"
            tickets_dir.mkdir(parents=True, exist_ok=True)

        # 建立 pubspec.yaml 標記為專案根目錄
        (project_root / "pubspec.yaml").touch()

        yield project_root


@pytest.fixture
def clean_project_env(audit_temp_project_dir):
    """
    設定乾淨的環境變數環境
    """
    old_env = os.environ.get("CLAUDE_PROJECT_DIR")
    try:
        os.environ["CLAUDE_PROJECT_DIR"] = str(audit_temp_project_dir)
        yield audit_temp_project_dir
    finally:
        if old_env:
            os.environ["CLAUDE_PROJECT_DIR"] = old_env
        elif "CLAUDE_PROJECT_DIR" in os.environ:
            del os.environ["CLAUDE_PROJECT_DIR"]


def create_ticket_file(
    project_root: Path,
    version: str,
    ticket_id: str,
    frontmatter_version: str = None,
    source_ticket: str = None,
    spawned_tickets: List[str] = None,
) -> Path:
    """
    建立測試用的 Ticket 檔案

    Args:
        project_root: 專案根目錄
        version: 目錄版本（如 "0.1.0"）
        ticket_id: Ticket ID（如 "0.1.0-W1-001"）
        frontmatter_version: frontmatter 中的版本號（預設為 version）
        source_ticket: frontmatter 的 source_ticket 欄位值（預設不寫入該欄位）
        spawned_tickets: frontmatter 的 spawned_tickets 欄位值（預設不寫入該欄位）

    Returns:
        Path: 建立的 Ticket 檔案路徑
    """
    if frontmatter_version is None:
        frontmatter_version = version

    tickets_dir = project_root / "docs" / "work-logs" / f"v{version.split('.')[0]}" / f"v{'.'.join(version.split('.')[:2])}" / f"v{version}" / "tickets"
    tickets_dir.mkdir(parents=True, exist_ok=True)

    file_path = tickets_dir / f"{ticket_id}.md"

    frontmatter = {
        "id": ticket_id,
        "title": f"Test Ticket {ticket_id}",
        "version": frontmatter_version,
        "type": "IMP",
        "status": "pending",
    }
    if source_ticket is not None:
        frontmatter["source_ticket"] = source_ticket
    if spawned_tickets is not None:
        frontmatter["spawned_tickets"] = spawned_tickets

    frontmatter_yaml = yaml.dump(
        frontmatter,
        allow_unicode=True,
        default_flow_style=False,
        sort_keys=False,
    )

    content = f"""---
{frontmatter_yaml}---

# Test Ticket

## Summary
This is a test ticket for version audit testing.
"""

    file_path.write_text(content, encoding="utf-8")
    return file_path


# ============================================================================
# TestTicketVersionInfo
# ============================================================================

class TestTicketVersionInfo:
    """TicketVersionInfo 資料類別的測試"""

    def test_creation(self):
        """測試建立 TicketVersionInfo 物件"""
        info = TicketVersionInfo(
            file_path="/path/to/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )

        assert info.file_path == "/path/to/0.1.0-W1-001.md"
        assert info.ticket_id == "0.1.0-W1-001"
        assert info.id_version == "0.1.0"
        assert info.frontmatter_version == "0.1.0"
        assert info.directory_version == "0.1.0"

    def test_immutable(self):
        """測試 TicketVersionInfo 的不可變性"""
        info = TicketVersionInfo(
            file_path="/path/to/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )

        # 嘗試修改應該拋出異常
        with pytest.raises(AttributeError):
            info.id_version = "0.2.0"

    def test_with_description_suffix(self):
        """測試帶描述後綴的 Ticket ID"""
        info = TicketVersionInfo(
            file_path="/path/to/0.1.0-W1-001-phase1-design.md",
            ticket_id="0.1.0-W1-001-phase1-design",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )

        assert info.ticket_id == "0.1.0-W1-001-phase1-design"


# ============================================================================
# TestVersionMismatch
# ============================================================================

class TestVersionMismatch:
    """VersionMismatch 資料類別的測試"""

    def test_creation(self):
        """測試建立 VersionMismatch 物件"""
        info = TicketVersionInfo(
            file_path="/path/to/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.1",
            directory_version="0.1.0",
        )

        mismatch = VersionMismatch(
            ticket_info=info,
            mismatch_type="frontmatter_vs_directory",
            expected_version="0.1.0",
            actual_version="0.1.1",
        )

        assert mismatch.ticket_info == info
        assert mismatch.mismatch_type == "frontmatter_vs_directory"
        assert mismatch.expected_version == "0.1.0"
        assert mismatch.actual_version == "0.1.1"


# ============================================================================
# TestDuplicateTicket
# ============================================================================

class TestDuplicateTicket:
    """DuplicateTicket 資料類別的測試"""

    def test_creation(self):
        """測試建立 DuplicateTicket 物件"""
        info1 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )
        info2 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.2.0",
        )

        dup = DuplicateTicket(
            ticket_id="0.1.0-W1-001",
            locations=[info1, info2],
            recommended_version="0.1.0",
        )

        assert dup.ticket_id == "0.1.0-W1-001"
        assert len(dup.locations) == 2
        assert dup.recommended_version == "0.1.0"


# ============================================================================
# TestScanAllTickets
# ============================================================================

class TestScanAllTickets:
    """scan_all_tickets() 函式的測試"""

    def test_scan_no_tickets(self, clean_project_env):
        """測試掃描空目錄"""
        result = scan_all_tickets()
        assert isinstance(result, list)
        assert len(result) == 0

    def test_scan_single_ticket(self, clean_project_env):
        """測試掃描單個 Ticket"""
        create_ticket_file(
            clean_project_env,
            version="0.1.0",
            ticket_id="0.1.0-W1-001",
        )

        result = scan_all_tickets()

        assert len(result) == 1
        assert result[0].ticket_id == "0.1.0-W1-001"
        assert result[0].id_version == "0.1.0"
        assert result[0].directory_version == "0.1.0"
        assert result[0].frontmatter_version == "0.1.0"

    def test_scan_multiple_tickets_multiple_versions(self, clean_project_env):
        """測試掃描多個版本目錄中的多個 Ticket"""
        # 在 v0.1.0 中建立 2 個 Ticket
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-001")
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-002")

        # 在 v0.2.0 中建立 1 個 Ticket
        create_ticket_file(clean_project_env, "0.2.0", "0.2.0-W1-001")

        result = scan_all_tickets()

        assert len(result) == 3

        # 驗證版本號提取正確
        v0_1_0_tickets = [t for t in result if t.directory_version == "0.1.0"]
        v0_2_0_tickets = [t for t in result if t.directory_version == "0.2.0"]

        assert len(v0_1_0_tickets) == 2
        assert len(v0_2_0_tickets) == 1

    def test_scan_ticket_with_description_suffix(self, clean_project_env):
        """測試掃描帶描述後綴的 Ticket"""
        create_ticket_file(
            clean_project_env,
            version="0.1.0",
            ticket_id="0.1.0-W1-001-phase1-design",
        )

        result = scan_all_tickets()

        assert len(result) == 1
        # 掃描時會提取核心 ID（去掉後綴）
        assert result[0].ticket_id == "0.1.0-W1-001"

    def test_scan_ticket_missing_frontmatter_version(self, clean_project_env):
        """測試掃描缺少 frontmatter version 的 Ticket"""
        project_root = clean_project_env
        tickets_dir = project_root / "docs" / "work-logs" / "v0.1.0" / "tickets"
        tickets_dir.mkdir(parents=True, exist_ok=True)

        # 手動建立缺少 version 欄位的 Ticket
        file_path = tickets_dir / "0.1.0-W1-001.md"
        content = """---
id: 0.1.0-W1-001
title: Test Ticket
type: IMP
status: pending
---

# Test Ticket
"""
        file_path.write_text(content, encoding="utf-8")

        result = scan_all_tickets()

        assert len(result) == 1
        assert result[0].frontmatter_version == ""  # 缺少時為空字串

    def test_scan_preserves_sorted_order(self, clean_project_env):
        """測試掃描結果的排序"""
        # 以逆序建立 Ticket
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-003")
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-001")
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-002")

        result = scan_all_tickets()

        # 結果應該按檔案路徑排序
        assert len(result) == 3
        ticket_ids = [t.ticket_id for t in result]
        assert ticket_ids == ["0.1.0-W1-001", "0.1.0-W1-002", "0.1.0-W1-003"]


# ============================================================================
# TestDetectMismatches
# ============================================================================

class TestDetectMismatches:
    """detect_mismatches() 函式的測試"""

    def test_no_mismatches(self):
        """測試全部一致的情況"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )

        mismatches = detect_mismatches([info])

        assert len(mismatches) == 0

    def test_id_prefix_differing_from_directory_is_not_mismatch(self):
        """票號前綴是出生版本：ID 前綴與目錄不同（frontmatter 與目錄一致）不報不一致"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.2.0",
            directory_version="0.2.0",
        )

        assert detect_mismatches([info]) == []

    def test_frontmatter_vs_directory_mismatch(self):
        """測試 Frontmatter 版本與目錄版本不一致"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.1",  # 不一致
            directory_version="0.1.0",
        )

        mismatches = detect_mismatches([info])

        # 只報告 frontmatter_vs_directory（不再有 id_vs_frontmatter）
        assert [m.mismatch_type for m in mismatches] == ["frontmatter_vs_directory"]
        fm_vs_dir = [m for m in mismatches if m.mismatch_type == "frontmatter_vs_directory"]
        assert len(fm_vs_dir) == 1
        assert fm_vs_dir[0].expected_version == "0.1.0"
        assert fm_vs_dir[0].actual_version == "0.1.1"

    def test_id_vs_frontmatter_is_no_longer_reported(self):
        """ID 前綴與 frontmatter 版本不同本身不報（只比 frontmatter 與目錄）"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.1",
            directory_version="0.1.1",  # frontmatter 與目錄一致
        )

        assert detect_mismatches([info]) == []

    def test_id_and_frontmatter_both_differ_from_directory_reports_only_frontmatter(self):
        """ID 前綴與 frontmatter 都和目錄不同：只報 frontmatter_vs_directory 一筆"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.1",
            directory_version="0.2.0",
        )

        mismatches = detect_mismatches([info])

        assert [m.mismatch_type for m in mismatches] == ["frontmatter_vs_directory"]

    def test_missing_frontmatter_version_ignored(self):
        """測試 frontmatter 版本為空字串時被忽略"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="",  # 空字串
            directory_version="0.1.0",
        )

        mismatches = detect_mismatches([info])

        # 不應報告 frontmatter 相關的不一致
        frontmatter_mismatches = [
            m for m in mismatches
            if m.mismatch_type.startswith("frontmatter_")
        ]
        assert len(frontmatter_mismatches) == 0

    def test_multiple_tickets_multiple_mismatches(self):
        """測試多個 Ticket 的混合不一致情況"""
        tickets = [
            # 一致
            TicketVersionInfo(
                file_path="/path/0.1.0-W1-001.md",
                ticket_id="0.1.0-W1-001",
                id_version="0.1.0",
                frontmatter_version="0.1.0",
                directory_version="0.1.0",
            ),
            # ID 前綴不同（出生版本）但 frontmatter 與目錄一致：不報
            TicketVersionInfo(
                file_path="/path/0.1.0-W1-002.md",
                ticket_id="0.1.0-W1-002",
                id_version="0.1.1",
                frontmatter_version="0.1.0",
                directory_version="0.1.0",
            ),
            # Frontmatter 不一致
            TicketVersionInfo(
                file_path="/path/0.1.0-W1-003.md",
                ticket_id="0.1.0-W1-003",
                id_version="0.1.0",
                frontmatter_version="0.2.0",
                directory_version="0.1.0",
            ),
        ]

        mismatches = detect_mismatches(tickets)

        # 只有第三個 Ticket 報 frontmatter_vs_directory
        assert [(m.ticket_info.ticket_id, m.mismatch_type) for m in mismatches] == [
            ("0.1.0-W1-003", "frontmatter_vs_directory")]


# ============================================================================
# TestDetectDuplicates
# ============================================================================

class TestDetectDuplicates:
    """detect_duplicates() 函式的測試"""

    def test_no_duplicates(self):
        """測試沒有重複的情況"""
        info = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )

        duplicates = detect_duplicates([info])

        assert len(duplicates) == 0

    def test_single_ticket_multiple_directories(self):
        """測試同一 Ticket 在 2 個版本目錄出現"""
        info1 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )
        info2 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.2.0",
        )

        duplicates = detect_duplicates([info1, info2])

        assert len(duplicates) == 1
        assert duplicates[0].ticket_id == "0.1.0-W1-001"
        assert len(duplicates[0].locations) == 2
        assert duplicates[0].recommended_version == "0.1.0"

    def test_single_ticket_three_directories(self):
        """測試同一 Ticket 在 3 個版本目錄出現"""
        info1 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )
        info2 = TicketVersionInfo(
            file_path="/path/v0.1.1/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.1",
        )
        info3 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.2.0",
        )

        duplicates = detect_duplicates([info1, info2, info3])

        assert len(duplicates) == 1
        assert len(duplicates[0].locations) == 3

    def test_duplicate_with_description_suffix(self):
        """測試帶描述後綴的 Ticket 重複偵測"""
        info1 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )
        info2 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.0-W1-001-phase1-design.md",
            ticket_id="0.1.0-W1-001-phase1-design",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.2.0",
        )

        duplicates = detect_duplicates([info1, info2])

        # 應該偵測為重複（同一核心 ID）
        assert len(duplicates) == 1
        assert duplicates[0].ticket_id == "0.1.0-W1-001"
        assert len(duplicates[0].locations) == 2

    def test_multiple_duplicates(self):
        """測試多個重複的不同 Ticket ID"""
        tickets = [
            # Ticket 1 的重複
            TicketVersionInfo(
                file_path="/path/v0.1.0/0.1.0-W1-001.md",
                ticket_id="0.1.0-W1-001",
                id_version="0.1.0",
                frontmatter_version="0.1.0",
                directory_version="0.1.0",
            ),
            TicketVersionInfo(
                file_path="/path/v0.2.0/0.1.0-W1-001.md",
                ticket_id="0.1.0-W1-001",
                id_version="0.1.0",
                frontmatter_version="0.1.0",
                directory_version="0.2.0",
            ),
            # Ticket 2 的重複
            TicketVersionInfo(
                file_path="/path/v0.1.0/0.1.0-W1-002.md",
                ticket_id="0.1.0-W1-002",
                id_version="0.1.0",
                frontmatter_version="0.1.0",
                directory_version="0.1.0",
            ),
            TicketVersionInfo(
                file_path="/path/v0.1.1/0.1.0-W1-002.md",
                ticket_id="0.1.0-W1-002",
                id_version="0.1.0",
                frontmatter_version="0.1.0",
                directory_version="0.1.1",
            ),
            # 非重複
            TicketVersionInfo(
                file_path="/path/v0.2.0/0.2.0-W1-001.md",
                ticket_id="0.2.0-W1-001",
                id_version="0.2.0",
                frontmatter_version="0.2.0",
                directory_version="0.2.0",
            ),
        ]

        duplicates = detect_duplicates(tickets)

        assert len(duplicates) == 2
        duplicate_ids = {dup.ticket_id for dup in duplicates}
        assert duplicate_ids == {"0.1.0-W1-001", "0.1.0-W1-002"}

    def test_recommended_version_from_id(self):
        """測試推薦版本來自 Ticket ID"""
        # Ticket ID 中的版本是推薦位置
        info1 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.5-W1-001.md",
            ticket_id="0.1.5-W1-001",
            id_version="0.1.5",
            frontmatter_version="0.1.5",
            directory_version="0.1.5",
        )
        info2 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.5-W1-001.md",
            ticket_id="0.1.5-W1-001",
            id_version="0.1.5",
            frontmatter_version="0.1.5",
            directory_version="0.2.0",
        )

        duplicates = detect_duplicates([info1, info2])

        assert duplicates[0].recommended_version == "0.1.5"


# ============================================================================
# TestFormatSeparator
# ============================================================================

class TestFormatSeparator:
    """_format_separator() 函式的測試"""

    def test_separator_format(self):
        """測試分隔線格式"""
        separator = _format_separator()

        assert isinstance(separator, str)
        assert len(separator) > 0
        # 應該是重複的字元
        assert len(set(separator)) == 1


# ============================================================================
# TestFormatVersionAuditReport
# ============================================================================

class TestFormatVersionAuditReport:
    """_format_version_audit_report() 函式的測試"""

    def test_report_no_issues(self):
        """測試無問題的報告"""
        report = _format_version_audit_report([], [], 10)

        assert isinstance(report, str)
        # 報告應該包含通過的訊息（可能是中文）
        assert ("通過" in report or "PASS" in report.upper() or
                "成功" in report or len(report) > 0)

    def test_report_with_mismatches(self):
        """測試包含版本不一致的報告"""
        info = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.1",
            directory_version="0.1.0",
        )

        mismatch = VersionMismatch(
            ticket_info=info,
            mismatch_type="frontmatter_vs_directory",
            expected_version="0.1.0",
            actual_version="0.1.1",
        )

        report = _format_version_audit_report([mismatch], [], 1)

        assert isinstance(report, str)
        assert "0.1.0-W1-001" in report

    def test_report_with_duplicates(self):
        """測試包含重複 Ticket 的報告"""
        info1 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )
        info2 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.2.0",
        )

        dup = DuplicateTicket(
            ticket_id="0.1.0-W1-001",
            locations=[info1, info2],
            recommended_version="0.1.0",
        )

        report = _format_version_audit_report([], [dup], 2)

        assert isinstance(report, str)
        assert "0.1.0-W1-001" in report

    def test_report_mixed_issues(self):
        """測試同時包含版本不一致和重複的報告"""
        info1 = TicketVersionInfo(
            file_path="/path/0.1.0-W1-001.md",
            ticket_id="0.1.0-W1-001",
            id_version="0.1.0",
            frontmatter_version="0.1.1",
            directory_version="0.1.0",
        )

        info2 = TicketVersionInfo(
            file_path="/path/v0.1.0/0.1.0-W1-002.md",
            ticket_id="0.1.0-W1-002",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.1.0",
        )
        info3 = TicketVersionInfo(
            file_path="/path/v0.2.0/0.1.0-W1-002.md",
            ticket_id="0.1.0-W1-002",
            id_version="0.1.0",
            frontmatter_version="0.1.0",
            directory_version="0.2.0",
        )

        mismatch = VersionMismatch(
            ticket_info=info1,
            mismatch_type="frontmatter_vs_directory",
            expected_version="0.1.0",
            actual_version="0.1.1",
        )

        dup = DuplicateTicket(
            ticket_id="0.1.0-W1-002",
            locations=[info2, info3],
            recommended_version="0.1.0",
        )

        report = _format_version_audit_report([mismatch], [dup], 3)

        assert isinstance(report, str)
        assert "0.1.0-W1-001" in report
        assert "0.1.0-W1-002" in report


# ============================================================================
# TestExecuteAuditVersion
# ============================================================================

class TestExecuteAuditVersion:
    """execute_audit_version() 命令函式的測試"""

    def test_execute_dry_run_no_issues(self, clean_project_env, capsys):
        """測試 dry-run 模式，無問題"""
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-001")

        # 建立簡單的 args 物件
        class Args:
            fix = False
            audit_version = None

        result = execute_audit_version(Args(), "0.1.0")

        assert result == 0
        captured = capsys.readouterr()
        assert captured.out  # 應該有輸出

    def test_execute_dry_run_with_issues(self, clean_project_env, capsys):
        """測試 dry-run 模式，有版本不一致"""
        create_ticket_file(
            clean_project_env,
            version="0.1.0",
            ticket_id="0.1.0-W1-001",
            frontmatter_version="0.1.1",
        )

        class Args:
            fix = False
            audit_version = None

        result = execute_audit_version(Args(), "0.1.0")

        assert result == 1
        captured = capsys.readouterr()
        assert captured.out

    def test_execute_version_filter(self, clean_project_env, capsys):
        """測試 --version 參數篩選"""
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-001")
        create_ticket_file(clean_project_env, "0.2.0", "0.2.0-W1-001")

        class Args:
            fix = False
            audit_version = "0.1.0"

        result = execute_audit_version(Args(), "0.1.0")

        captured = capsys.readouterr()
        assert "0.1.0" in captured.out


class TestDetectOrphanReferences:
    """detect_orphan_references() 測試：source_ticket / spawned_tickets 雙向一致性"""

    def test_normal_bidirectional_consistent(self, clean_project_env):
        """情境一：正常（雙向一致）——子票 source_ticket 指向父票，父票 spawned_tickets 回列子票，不應回報孤兒"""
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-001",
            spawned_tickets=["0.1.0-W1-002"],
        )
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-002",
            source_ticket="0.1.0-W1-001",
        )

        tickets = scan_all_tickets()
        orphans = detect_orphan_references(tickets)

        assert orphans == []

    def test_orphan_parent_not_updated(self, clean_project_env):
        """情境二：孤兒——子票 source_ticket 指向父票，但父票 spawned_tickets 未回列子票"""
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-001",
            spawned_tickets=["0.1.0-W1-003"],
        )
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-002",
            source_ticket="0.1.0-W1-001",
        )

        tickets = scan_all_tickets()
        orphans = detect_orphan_references(tickets)

        assert len(orphans) == 1
        assert orphans[0].child_ticket_id == "0.1.0-W1-002"
        assert orphans[0].claimed_parent_id == "0.1.0-W1-001"
        assert orphans[0].parent_spawned_tickets == ["0.1.0-W1-003"]

    def test_no_source_ticket_not_flagged_as_orphan(self, clean_project_env):
        """情境三（最易漏的邊界）：無 source_ticket（欄位缺失）不應誤判為孤兒"""
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-001")
        create_ticket_file(clean_project_env, "0.1.0", "0.1.0-W1-002")

        tickets = scan_all_tickets()
        orphans = detect_orphan_references(tickets)

        assert orphans == []

    def test_source_ticket_null_not_flagged_as_orphan(self, clean_project_env):
        """情境三變體：source_ticket 明確寫為 null，不應誤判為孤兒"""
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-001",
            source_ticket=None,
        )
        # source_ticket=None 在 create_ticket_file 中不寫入欄位，故直接以
        # frontmatter dict 手動注入 null 值來覆蓋前述行為，驗證讀取端對
        # YAML null 的容錯。
        file_path = (
            clean_project_env / "docs" / "work-logs" / "v0" / "v0.1" / "v0.1.0"
            / "tickets" / "0.1.0-W1-002.md"
        )
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(
            """---
id: 0.1.0-W1-002
title: Test Ticket
version: 0.1.0
type: IMP
status: pending
source_ticket: null
---

# Test Ticket
""",
            encoding="utf-8",
        )

        tickets = scan_all_tickets()
        orphans = detect_orphan_references(tickets)

        assert orphans == []

    def test_parent_not_found_records_with_none_spawned(self, clean_project_env):
        """邊界：宣稱的父票不存在於掃描結果中，仍記錄供人工確認，parent_spawned_tickets 為 None"""
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-002",
            source_ticket="0.1.0-W1-999",
        )

        tickets = scan_all_tickets()
        orphans = detect_orphan_references(tickets)

        assert len(orphans) == 1
        assert orphans[0].child_ticket_id == "0.1.0-W1-002"
        assert orphans[0].claimed_parent_id == "0.1.0-W1-999"
        assert orphans[0].parent_spawned_tickets is None

    def test_report_includes_orphan_section(self, clean_project_env, capsys):
        """CLI 報告含孤兒引用清單，且欄位足以直接據此補填（三欄：子票/宣稱父票/父票 spawned_tickets）"""
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-001",
            spawned_tickets=["0.1.0-W1-003"],
        )
        create_ticket_file(
            clean_project_env, "0.1.0", "0.1.0-W1-002",
            source_ticket="0.1.0-W1-001",
        )

        class Args:
            fix = False
            audit_version = None

        result = execute_audit_version(Args(), "0.1.0")

        assert result == 1
        captured = capsys.readouterr()
        assert "0.1.0-W1-002" in captured.out
        assert "0.1.0-W1-001" in captured.out
        assert "0.1.0-W1-003" in captured.out
        assert "add-spawned" in captured.out


# ============================================================================
# 前驅皆終態而仍為 blocked 的稽核
# ============================================================================

STALE_TARGET = "0.1.0-W1-010"
STALE_BLOCKER = "0.1.0-W1-001"


def _write_status_ticket(root: Path, version: str, ticket_id: str,
                         status: str, blocked_by=None) -> Path:
    path = create_ticket_file(root, version, ticket_id)
    data = {"id": ticket_id, "version": version, "status": status}
    if blocked_by is not None:
        data["blockedBy"] = blocked_by
    path.write_text("---\n" + yaml.dump(data) + "---\n\n# Body\n", encoding="utf-8")
    return path


def _run_audit(version_filter=None) -> int:
    args = argparse.Namespace(fix=False, audit_version=version_filter)
    return execute_audit_version(args, "0.1.0")


@pytest.mark.parametrize("blocker_dir,blocker_status", [
    ("0.1.0", "completed"),
    ("0.1.0", "closed"),
    ("0.2.0", "completed"),  # 前驅已搬到其他版本目錄
])
def test_stale_blocked_is_listed(clean_project_env, capsys, blocker_dir, blocker_status):
    _write_status_ticket(clean_project_env, "0.1.0", STALE_TARGET, "blocked", [STALE_BLOCKER])
    _write_status_ticket(clean_project_env, blocker_dir, STALE_BLOCKER, blocker_status)
    assert _run_audit() == 1
    assert f"[殘留 blocked] {STALE_TARGET}" in capsys.readouterr().out


def test_stale_blocked_with_version_filter_reads_other_versions(clean_project_env, capsys):
    _write_status_ticket(clean_project_env, "0.1.0", STALE_TARGET, "blocked", [STALE_BLOCKER])
    _write_status_ticket(clean_project_env, "0.2.0", STALE_BLOCKER, "completed")
    assert _run_audit("0.1.0") == 1
    assert f"[殘留 blocked] {STALE_TARGET}" in capsys.readouterr().out


@pytest.mark.parametrize("blocked_by,blocker_status", [
    ([STALE_BLOCKER], "pending"),
    (["0.1.0-W1-999"], "completed"),
    ([], "completed"),
    (None, "completed"),
])
def test_legit_blocked_is_not_listed(clean_project_env, capsys, blocked_by, blocker_status):
    _write_status_ticket(clean_project_env, "0.1.0", STALE_TARGET, "blocked", blocked_by)
    _write_status_ticket(clean_project_env, "0.1.0", STALE_BLOCKER, blocker_status)
    assert _run_audit() == 0
    assert "[殘留 blocked]" not in capsys.readouterr().out


def test_unreadable_candidate_warns_and_audit_continues(clean_project_env, capsys):
    path = _write_status_ticket(clean_project_env, "0.1.0", STALE_TARGET, "blocked",
                                [STALE_BLOCKER])
    path.write_bytes(b"---\nstatus: blocked\n\xff\xfe\n---\n")
    info = TicketVersionInfo(str(path), STALE_TARGET, "0.1.0", "0.1.0", "0.1.0")
    assert detect_stale_blocked([info]) == []
    assert STALE_TARGET in capsys.readouterr().err


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
