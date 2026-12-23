"""close 的 resolved_by 值域驗證測試（3.1.0-W1-057）。

close 改為呼叫與 set-closed-by、version-tracking-consistency-guard-hook 相同的
值域函式（.claude/lib/close_resolution.py）。本檔驗證 close 端：
- transferred_to_issue 為合法 reason，resolved_by 只收 issue 參照
- 其餘 reason 不再「不驗」：值域外的值被拒（正向對照，E2）
- Ticket ID 指向不存在的票被拒
- requirement_vanished／cancelled_by_user 的 reason_note 必填照舊
"""

from __future__ import annotations

import os

import pytest

from ticket_system.commands.lifecycle import TicketLifecycle
from ticket_system.constants import CLOSE_REASONS

EXISTING_ID = "0.0.0-W0-201"


@pytest.fixture
def lifecycle(monkeypatch) -> TicketLifecycle:
    from ticket_system.commands import lifecycle as lifecycle_mod

    def _fake_load_ticket(version: str, ticket_id: str):
        return {"id": ticket_id} if ticket_id == EXISTING_ID else None

    monkeypatch.setattr(lifecycle_mod, "load_ticket", _fake_load_ticket)
    return TicketLifecycle("0.0.0")


def _validate(lc: TicketLifecycle, reason: str, resolved_by: str, note: str = "說明"):
    return lc._validate_close_resolution(
        resolved_by=resolved_by, reason_code=reason, reason_note=note,
    )


def test_transferred_to_issue_is_close_reason():
    assert "transferred_to_issue" in CLOSE_REASONS


@pytest.mark.parametrize(
    "reason,value",
    [
        ("transferred_to_issue", "tarrragon/claude#60"),
        ("superseded_by", EXISTING_ID),
        ("duplicate", EXISTING_ID),
        ("goal_achieved", "none"),
        ("goal_achieved", EXISTING_ID),
        ("not_executable_knowledge_captured", "none"),
        ("requirement_vanished", "none"),
        ("cancelled_by_user", "none"),
    ],
)
def test_accepts_in_domain(lifecycle, reason, value):
    assert _validate(lifecycle, reason, value) is None


@pytest.mark.parametrize(
    "reason,value",
    [
        ("transferred_to_issue", "none"),
        ("transferred_to_issue", EXISTING_ID),
        ("superseded_by", "none"),
        ("duplicate", "tarrragon/claude#60"),
        ("goal_achieved", "tarrragon/claude#60"),
        ("goal_achieved", "thyme-python-developer"),
        ("not_executable_knowledge_captured", ""),
        ("not_executable_knowledge_captured", "tarrragon/claude#60"),
    ],
)
def test_rejects_out_of_domain(lifecycle, reason, value):
    error = _validate(lifecycle, reason, value)
    assert error is not None
    assert "closed_by 須為" in error


@pytest.mark.parametrize("reason", ["superseded_by", "goal_achieved"])
def test_rejects_nonexistent_ticket_id(lifecycle, reason):
    error = _validate(lifecycle, reason, "0.0.0-W0-999")
    assert error is not None
    assert "不存在" in error


# ---- 搬到其他版本目錄、保留原 ID 的票 ----

MOVED_ID = "1.0.0-W1-001"


@pytest.fixture
def moved_ticket(tmp_path, monkeypatch) -> TicketLifecycle:
    """真實檔案與真實 load_ticket：ID 前綴 1.0.0 的票，放在 2.0.0 的票目錄。"""
    from ticket_system.lib import parser, paths

    monkeypatch.setattr(paths, "get_ticket_state_root", lambda: tmp_path)
    parser._ticket_cache.clear()
    directory = paths.get_tickets_dir("2.0.0")
    directory.mkdir(parents=True)
    (directory / f"{MOVED_ID}.md").write_text(
        f"---\nid: {MOVED_ID}\ntitle: t\nstatus: pending\nversion: 2.0.0\n---\n\n# body\n",
        encoding="utf-8",
    )
    return TicketLifecycle("0.0.0")


@pytest.mark.parametrize("reason", ["duplicate", "superseded_by", "goal_achieved"])
def test_accepts_ticket_moved_to_other_version_dir(moved_ticket, reason):
    assert _validate(moved_ticket, reason, MOVED_ID) is None


@pytest.mark.parametrize("missing", ["1.0.0-W1-002", "1.0.0-W1-0011", "1.0.0-W1-001.1", "2.0.0-W1-001"])
def test_rejects_ids_near_moved_ticket(moved_ticket, missing):
    """對照：票庫裡有搬移過的票時，相近但不存在的 ID 仍拒絕。"""
    error = _validate(moved_ticket, "duplicate", missing)
    assert error is not None
    assert "不存在" in error


def _moved_text(ticket_id: str) -> str:
    return f"---\nid: {ticket_id}\ntitle: t\nstatus: pending\nversion: 2.0.0\n---\n\n# body\n"


@pytest.mark.parametrize("version", ["1.0.0", "2.0.0"], ids=["原目錄", "搬移"])
@pytest.mark.parametrize("kind", ["空檔", "無 frontmatter", "無權限", "目錄"])
def test_rejects_unreadable_ticket_file(moved_ticket, capsys, version, kind):
    """同名檔在、但讀不出票：拒絕並說明，不拋例外。"""
    from ticket_system.lib import paths

    ticket_id = "1.0.0-W1-005"
    path = paths.get_tickets_dir(version) / f"{ticket_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "目錄":
        path.mkdir()
    else:
        path.write_text({"空檔": "", "無 frontmatter": "garbage\n"}.get(kind, _moved_text(ticket_id)),
                        encoding="utf-8")
    if kind == "無權限":
        path.chmod(0)
        if os.access(path, os.R_OK):
            pytest.skip("以 root 執行時權限不生效")

    error = _validate(moved_ticket, "duplicate", ticket_id)
    assert error is not None
    assert "不存在" in error
    assert ticket_id in capsys.readouterr().err


@pytest.mark.parametrize(
    "content",
    [b"---\nid: \xff\xfe\n---\n", b"---\nid: [\n---\n", b"---\n- a\n- b\n---\n", b"---\nplain\n---\n"],
    ids=["非 UTF-8", "YAML 損壞", "清單", "純字串"],
)
def test_global_lookup_rejects_undecodable_file(moved_ticket, capsys, content):
    """第一段查無時，全域找到的檔無法解碼或解析：拒絕，不拋例外。"""
    from ticket_system.lib import close_resolution_check, paths

    ticket_id = "1.0.0-W1-007"
    (paths.get_tickets_dir("2.0.0") / f"{ticket_id}.md").write_bytes(content)
    assert close_resolution_check._ticket_exists(ticket_id, lambda _v, _t: None) is False
    assert ticket_id in capsys.readouterr().err


def test_accepts_broken_yaml_as_before(moved_ticket):
    """對照：YAML 損壞的票由第一段的 load_ticket 接受，維持原行為。"""
    from ticket_system.lib import paths

    ticket_id = "1.0.0-W1-008"
    path = paths.get_tickets_dir("1.0.0") / f"{ticket_id}.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nid: [\n---\n", encoding="utf-8")
    assert _validate(moved_ticket, "duplicate", ticket_id) is None


def test_rejects_moved_file_with_other_id(moved_ticket, capsys):
    """檔名對、檔內 id 是另一張票：拒絕並說明。"""
    from ticket_system.lib import paths

    ticket_id = "1.0.0-W1-006"
    path = paths.get_tickets_dir("2.0.0") / f"{ticket_id}.md"
    path.write_text(_moved_text("1.0.0-W1-999"), encoding="utf-8")
    error = _validate(moved_ticket, "duplicate", ticket_id)
    assert error is not None
    assert "不存在" in error
    assert "1.0.0-W1-999" in capsys.readouterr().err


def test_moved_ticket_rejected_when_index_module_missing(moved_ticket, monkeypatch):
    """全域查找無法執行時不放行。"""
    from ticket_system.lib import close_resolution_check

    real = close_resolution_check.load_claude_lib
    monkeypatch.setattr(close_resolution_check, "load_claude_lib",
                        lambda name: None if name == "hook_ticket" else real(name))
    error = _validate(moved_ticket, "duplicate", MOVED_ID)
    assert error is not None
    assert "不存在" in error


@pytest.mark.parametrize("reason", ["requirement_vanished", "cancelled_by_user"])
def test_note_still_required(lifecycle, reason):
    error = _validate(lifecycle, reason, "none", note="")
    assert error is not None
    assert "--reason-note 必填" in error


def test_defer_semantics_still_rejected(lifecycle):
    error = _validate(lifecycle, "transferred_to_issue", "tarrragon/claude#60", note="後續處理")
    assert error is not None
    assert "延後語意" in error


def test_fails_closed_when_shared_module_missing(lifecycle, monkeypatch):
    from ticket_system.lib import close_resolution_check

    monkeypatch.setattr(close_resolution_check, "load_claude_lib", lambda name: None)
    error = _validate(lifecycle, "goal_achieved", "none")
    assert error is not None
    assert "無法載入" in error
