"""
lib 批 B 版本取值測試（W1-001.1.6）

票檔 version 欄位與 ID 前綴不同時（以 patch extract_version_from_ticket_id 模擬），
depth / lease 載入票應使用該函式回傳的版本，而非呼叫端傳入的版本或別張票的版本。
"""

from contextlib import nullcontext
from unittest.mock import patch

from ticket_system.lib import depth, lease

VERSIONS = {"1.0.0-W1-001.1": "2.0.0", "1.0.0-W1-001": "1.0.0"}


def _extract(tid):
    return VERSIONS.get(tid)


class TestComputeDepthPerTicketVersion:
    def test_ancestor_loaded_with_own_version(self):
        """子票版本 2.0.0、父票版本 1.0.0：父票必須以 1.0.0 載入"""
        calls = []

        def fake_load(version, tid):
            calls.append((version, tid))
            return {"parent_id": "1.0.0-W1-001"} if tid == "1.0.0-W1-001.1" else {"parent_id": None}

        with patch.object(depth, "extract_version_from_ticket_id", _extract), \
                patch.object(depth, "load_ticket", fake_load):
            assert depth.compute_depth("1.0.0-W1-001.1") == 2
        assert calls == [("2.0.0", "1.0.0-W1-001.1"), ("1.0.0", "1.0.0-W1-001")]


class TestLeaseVersionFromTicketId:
    def test_claim_lease_loads_with_extracted_version(self):
        seen = []

        def fake_load(version, tid):
            seen.append(version)
            return None

        with patch.object(lease, "extract_version_from_ticket_id", _extract), \
                patch.object(lease, "load_ticket", fake_load):
            lease.claim_lease("9.9.9", "1.0.0-W1-001.1")
        assert seen == ["2.0.0"]

    def test_reclaim_ticket_loads_with_extracted_version(self):
        seen = []

        def fake_load(version, tid):
            seen.append(version)
            return None

        with patch.object(lease, "extract_version_from_ticket_id", _extract), \
                patch.object(lease, "load_ticket", fake_load):
            rc = lease.reclaim_ticket("9.9.9", "1.0.0-W1-001.1", confirm=False)
        assert rc == 1
        assert seen == ["2.0.0"]

    def test_apply_reclaim_uses_extracted_version(self):
        seen = []

        def fake_validate(version, tid):
            seen.append(("validate", version))
            return None, "stop"

        def fake_path(version, tid):
            seen.append(("path", version))
            return "/nonexistent/x.md"

        with patch.object(lease, "extract_version_from_ticket_id", _extract), \
                patch.object(lease, "get_ticket_path", fake_path), \
                patch.object(lease, "file_lock", lambda p: nullcontext()), \
                patch.object(lease, "load_and_validate_ticket", fake_validate):
            assert lease._apply_reclaim("9.9.9", "1.0.0-W1-001.1") == "stop"
        assert seen == [("path", "2.0.0"), ("validate", "2.0.0")]
