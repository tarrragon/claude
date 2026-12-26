"""set-how 刪除進行中票的既有句子時須帶 --confirm-drop <理由>。"""

from __future__ import annotations

import argparse
import json

import pytest
import yaml

from ticket_system.commands.fields import execute_set_how
from ticket_system.lib.parser import parse_frontmatter

VERSION = "1.0.0"
TICKET_ID = "1.0.0-W1-001"
OLD = "1. 先寫紅燈測試。不得改動既有斷言。\n2. 再改產品碼。禁止新增依賴。"
DELETED = "1. 先寫紅燈測試。\n2. 再改產品碼。"
INSERTED = (
    "1. 先盤點使用端。\n2. 先寫紅燈測試。不得改動既有斷言。\n"
    "3. 再改產品碼。禁止新增依賴。"
)
FORMS = ["value", "strategy"]


@pytest.fixture
def make_ticket(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "logs"))

    def _make(status="in_progress", how=None):
        tickets = tmp_path / "docs/work-logs/v1/v1.0/v1.0.0/tickets"
        tickets.mkdir(parents=True, exist_ok=True)
        frontmatter = {
            "id": TICKET_ID, "title": "t", "type": "IMP", "status": status,
            "version": VERSION, "wave": 1, "priority": "P2",
            "how": how if how is not None else {
                "task_type": "Implementation", "strategy": OLD,
            },
        }
        path = tickets / f"{TICKET_ID}.md"
        path.write_text(
            "---\n" + yaml.dump(frontmatter, allow_unicode=True)
            + "---\n\n# Execution Log\n\n## Problem Analysis\n\n## Solution\n",
            encoding="utf-8",
        )
        return path

    return _make


def _set_how(form: str, new: str, confirm_drop=None) -> int:
    args = argparse.Namespace(
        ticket_id=TICKET_ID, version=VERSION, value=None, task_type=None,
        strategy=None, confirm_drop=confirm_drop,
    )
    setattr(args, form, new)
    return execute_set_how(args, VERSION)


def _strategy(path) -> str:
    frontmatter, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
    return frontmatter["how"]["strategy"]


@pytest.mark.parametrize("form", FORMS)
def test_refuses_dropped_sentences(make_ticket, capsys, form):
    path = make_ticket()
    before = path.read_bytes()

    assert _set_how(form, DELETED) == 1

    assert path.read_bytes() == before
    err = capsys.readouterr().err
    assert "set-how 會刪除" in err and "（2 項），未寫入" in err
    assert "  - 不得改動既有斷言" in err and "  - 禁止新增依賴" in err


@pytest.mark.parametrize("form", FORMS)
def test_confirm_drop_writes_and_records(make_ticket, tmp_path, form):
    path = make_ticket()

    assert _set_how(form, DELETED, "  ") == 1
    assert _set_how(form, DELETED, "限制已撤銷") == 0

    assert _strategy(path) == DELETED
    text = path.read_text(encoding="utf-8")
    record = text[text.index("### 契約變更紀錄"):text.index("## Solution")]
    assert "set-how；理由：限制已撤銷" in record
    assert "  - 移除：不得改動既有斷言" in record
    log = tmp_path / "logs/ticket-overwrite/ticket-overwrite.jsonl"
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [e["confirmed"] for e in entries] == [False, True]


@pytest.mark.parametrize("form", FORMS)
def test_insert_and_renumber_is_allowed(make_ticket, form):
    path = make_ticket()
    assert _set_how(form, INSERTED) == 0
    assert "契約變更紀錄" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("status", ["pending", "completed", "blocked"])
@pytest.mark.parametrize("form", FORMS)
def test_only_in_progress_is_checked(make_ticket, form, status):
    make_ticket(status=status)
    assert _set_how(form, DELETED) == 0


@pytest.mark.parametrize("old", ["", "待定義"])
def test_empty_old_strategy_is_allowed(make_ticket, old):
    make_ticket(how={"task_type": "Implementation", "strategy": old})
    assert _set_how("strategy", "新策略。") == 0


def test_flattened_how_string_is_checked(make_ticket):
    make_ticket(how=OLD)
    assert _set_how("value", DELETED) == 1


@pytest.mark.parametrize(
    "argv",
    [
        ["set-how", TICKET_ID, "x", "--confirm-drop", "r"],
        ["append-log", TICKET_ID, "--section", "Solution", "x", "--confirm-drop", "r"],
    ],
)
def test_parser_accepts_confirm_drop(argv):
    from ticket_system.commands import track

    root = argparse.ArgumentParser()
    track.register(root.add_subparsers(dest="command"))
    assert root.parse_args(["track", *argv]).confirm_drop == "r"


def test_task_type_only_is_not_checked(make_ticket):
    path = make_ticket()
    assert _set_how("task_type", "Analysis") == 0
    assert _strategy(path) == OLD
