"""狀態檔寫入登記（state_write_ledger）：登記內容、失敗時不阻擋寫入、讀取端的嚴格判讀。"""

import hashlib
import json

import pytest

from lib import state_write_ledger as ledger

NAME = "framework-issue-owned.json"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture
def target(tmp_path, monkeypatch):
    # 本測試自己也可能在閘門套件內執行，先清掉標記，由各測試決定
    monkeypatch.delenv(ledger.GATE_MARKER_ENV, raising=False)
    path = tmp_path / ".claude" / "state" / NAME
    path.parent.mkdir(parents=True)
    return path


def lines(root):
    return [json.loads(ln) for ln in ledger.ledger_path(root).read_text(encoding="utf-8").splitlines()]


def test_records_hashes_before_and_after(tmp_path, target):
    ledger.record_state_write(target, "a")
    target.write_text("a", encoding="utf-8")
    ledger.record_state_write(target, "b")
    first, second = lines(tmp_path)
    assert (first["file"], first["before"], first["after"], first["gate"]) == (NAME, None, sha("a"), False)
    assert (second["before"], second["after"]) == (sha("a"), sha("b"))


def test_gate_marker_changes_recorded_flag(tmp_path, target, monkeypatch):
    """同一輸入：無標記記 False，有標記記 True。"""
    ledger.record_state_write(target, "a")
    monkeypatch.setenv(ledger.GATE_MARKER_ENV, "1")
    ledger.record_state_write(target, "a")
    assert [entry["gate"] for entry in lines(tmp_path)] == [False, True]


def test_ledger_is_outside_state_dir(tmp_path):
    assert ".claude/state" not in ledger.ledger_path(tmp_path).as_posix()


def test_record_failure_is_visible_and_does_not_raise(tmp_path, target, capsys):
    (tmp_path / ".claude" / "logs").write_text("不是目錄", encoding="utf-8")
    ledger.record_state_write(target, "a")
    assert "狀態檔寫入登記失敗" in capsys.readouterr().err


def test_read_splits_at_offset(tmp_path, target):
    ledger.record_state_write(target, "a")
    offset = ledger.ledger_size(tmp_path)
    ledger.record_state_write(target, "b")
    earlier, window = ledger.read_entries(tmp_path, offset)
    assert [e["after"] for e in earlier] == [sha("a")]
    assert [e["after"] for e in window] == [sha("b")]


def test_missing_or_empty_ledger_has_no_entries(tmp_path, target):
    assert ledger.ledger_size(tmp_path) == 0
    assert ledger.read_entries(tmp_path, 0) == ([], [])
    ledger.ledger_path(tmp_path).parent.mkdir(parents=True)
    ledger.ledger_path(tmp_path).write_text("", encoding="utf-8")
    assert ledger.read_entries(tmp_path, 0) == ([], [])


@pytest.mark.parametrize("content", ["not json\n", "[]\n", '{"file": "x"}\n', '{"file": "x"'])
def test_malformed_ledger_raises(tmp_path, target, content):
    ledger.record_state_write(target, "a")
    with ledger.ledger_path(tmp_path).open("a", encoding="utf-8") as fh:
        fh.write(content)
    with pytest.raises(ledger.LedgerError):
        ledger.read_entries(tmp_path, 0)


def test_shrunk_ledger_raises(tmp_path, target):
    ledger.record_state_write(target, "a")
    offset = ledger.ledger_size(tmp_path)
    ledger.ledger_path(tmp_path).write_text("", encoding="utf-8")
    with pytest.raises(ledger.LedgerError):
        ledger.read_entries(tmp_path, offset)


def test_unreadable_ledger_raises(tmp_path, target):
    ledger.ledger_path(tmp_path).mkdir(parents=True)
    with pytest.raises(ledger.LedgerError):
        ledger.read_entries(tmp_path, 0)
