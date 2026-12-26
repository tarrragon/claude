"""claim／batch-claim 拒絕目錄級寫入宣告（PC-BAL-040），判定與 dispatch 共用。"""

import pytest
import yaml

from ticket_system.tests.test_track_dispatch import (  # noqa: F401 — prepared_repo 為 fixture
    PREPARED_ID,
    _PreparedRepo,
    prepared_repo,
)

OTHER_ID = "9.9.9-W1-002"


def _status(repo, ticket_id=PREPARED_ID) -> str:
    text = repo.ticket_file(ticket_id).read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---")[1])["status"]


@pytest.mark.parametrize("declared", ["lib", "lib/"], ids=["existing_dir", "trailing_slash"])
def test_claim_rejects_directory_write_declaration(prepared_repo, declared):
    prepared_repo.write_ticket(files=(declared,))
    before = prepared_repo.ticket_file().read_bytes()

    rc, out, _ = prepared_repo.track("claim", PREPARED_ID, "--as", "dev")

    assert rc == 1
    assert "[BLOCKED]" in out and "拒絕認領" in out
    assert f"  - {declared}" in out
    assert "dispatch 拒絕" not in out
    assert _status(prepared_repo) == "pending"
    assert prepared_repo.ticket_file().read_bytes() == before


@pytest.mark.parametrize("declared", ["lib::read", "lib/a.py"], ids=["read_only_dir", "file"])
def test_claim_allows_read_only_directory_and_files(prepared_repo, declared):
    prepared_repo.write_ticket(files=(declared,))

    rc, out, _ = prepared_repo.track("claim", PREPARED_ID, "--as", "dev")

    assert rc == 0
    assert "[BLOCKED]" not in out
    assert _status(prepared_repo) == "in_progress"


def test_batch_claim_fails_only_the_directory_declaration(prepared_repo):
    prepared_repo.write_ticket(files=("lib/",))
    prepared_repo.write_ticket(OTHER_ID, files=("lib/a.py",))
    before = prepared_repo.ticket_file().read_bytes()

    rc, out, _ = prepared_repo.track("batch-claim", f"{PREPARED_ID},{OTHER_ID}")

    assert rc == 0
    assert "拒絕認領" in out
    assert f"受影響（同目錄下已有其他活躍票宣告寫入）: {OTHER_ID}" in out
    assert prepared_repo.ticket_file().read_bytes() == before
    assert _status(prepared_repo, OTHER_ID) == "in_progress"


def test_dispatch_blocked_leaves_ticket_byte_identical(prepared_repo):
    prepared_repo.write_ticket(files=("lib/",))
    before = prepared_repo.ticket_file().read_bytes()

    rc, out, err = prepared_repo.dispatch("--note", "暫態約束")

    assert rc == 1
    assert "dispatch 拒絕輸出骨架" in out
    assert "[派發前檢查]" not in err
    assert prepared_repo.ticket_file().read_bytes() == before
    assert prepared_repo.decisions() == []
