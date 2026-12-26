"""建票前的相近既有票清單（rank_similar_tickets／print_similar_tickets）測試。

真實案例取自 fixtures/similar_tickets.json（票號已改寫為 9.9.9-W9-NNN）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from ticket_system.commands import create as create_module
from ticket_system.lib import duplicate_detector, where_overlap

FIXTURE = Path(__file__).parent / "fixtures" / "similar_tickets.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))
NEW_ID = "9.9.9-W9-900"
HEADER = "[相近既有票]"
CLOSE_HINT = "重複時關閉新票："
SHARED = ".claude/skills/worktree/scripts/merge_gate.py"


def _ticket(ticket_id, title="無關的內容", files=(), status="pending", what=""):
    return {"id": ticket_id, "title": title, "what": what, "status": status,
            "where": {"files": list(files)}}


def _use_store(monkeypatch, store):
    """store: 版本 -> 票清單；同時替換候選版本掃描。"""
    monkeypatch.setattr(duplicate_detector, "list_tickets", lambda v: store.get(v, []))
    monkeypatch.setattr(where_overlap, "_scan_versions", lambda: list(store))


def _use_case(monkeypatch, name):
    case = CASES[name]
    store = {v: [] for v in case["versions"]}
    for ticket in case["candidates"]:
        store[ticket["version"]].append(ticket)
    _use_store(monkeypatch, store)
    return case


def _rank(case):
    new = case["new"]
    return duplicate_detector.rank_similar_tickets(
        case["versions"], new["title"], new["what"], new["where"]["files"], {new["id"]}
    )


def _print(capsys, version, title, what, files, **kwargs):
    duplicate_detector.print_similar_tickets(version, title, what, files, NEW_ID, **kwargs)
    return capsys.readouterr()


def _print_case(capsys, case):
    new = case["new"]
    return _print(capsys, new["version"], new["title"], new["what"], new["where"]["files"]).out


def _rows(out):
    return [line for line in out.splitlines() if line.startswith("  - ")]


@pytest.mark.parametrize("name", ["159_vs_158", "160_vs_152"])
def test_title_only_similarity_ranks_existing_ticket_first(monkeypatch, name):
    case = _use_case(monkeypatch, name)

    assert _rank(case)[0]["id"] == case["existing_id"]


@pytest.mark.parametrize("name", ["159_vs_158", "160_vs_152"])
def test_combined_similarity_alone_stays_silent(monkeypatch, capsys, name):
    """對照：標題加 what 低於門檻，舊偵測函式對同一既有票不輸出。"""
    case = _use_case(monkeypatch, name)
    existing = next(t for t in case["candidates"] if t["id"] == case["existing_id"])
    monkeypatch.setattr(duplicate_detector, "list_tickets", lambda v: [existing])

    duplicate_detector.detect_duplicate_tickets(
        "9.9.2", case["new"]["title"], case["new"]["what"], case["new"]["id"]
    )

    assert capsys.readouterr().out == ""


def test_many_same_file_tickets_capped_at_five_with_total(monkeypatch, capsys):
    case = _use_case(monkeypatch, "798_vs_550")

    out = _print_case(capsys, case)

    assert "共 31 張，列前 5 張" in out.splitlines()[0]
    assert len(_rows(out)) == 5
    assert any(case["existing_id"] in row for row in _rows(out))


def test_existing_ticket_in_another_version_is_listed(monkeypatch, capsys):
    case = _use_case(monkeypatch, "394_vs_177")
    existing = next(t for t in case["candidates"] if t["id"] == case["existing_id"])
    assert existing["version"] != case["new"]["version"]

    assert any(case["existing_id"] in row for row in _rows(_print_case(capsys, case)))


@pytest.mark.parametrize("name", [
    "SKILL.md", "CHANGELOG.md", "pyproject.toml", "__init__.py", "uv.lock",
])
def test_aggregate_file_overlap_alone_is_not_listed(monkeypatch, capsys, name):
    path = f".claude/skills/x/{name}"
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=[path])]})

    assert _print(capsys, "9.9.1", "新票標題", "", [path]).out == ""


def test_same_pair_with_regular_file_overlap_is_listed(monkeypatch, capsys):
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=[SHARED])]})

    out = _print(capsys, "9.9.1", "新票標題", "", [SHARED]).out

    assert _rows(out) == [
        f"  - 9.9.9-W9-001 [pending] 相似度 0.00 無關的內容；重疊檔：{SHARED}"
    ]


def test_more_than_three_overlap_files_are_summarised(monkeypatch, capsys):
    files = ["a.py", "b.py", "c.py", "d.py"]
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=files)]})

    row = _rows(_print(capsys, "9.9.1", "新票標題", "", files).out)[0]

    assert row.endswith("；重疊檔：a.py、b.py、c.py 等 4 個")


def test_similar_title_without_overlap_has_no_file_segment(monkeypatch, capsys):
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", title="合併閘門殘留鎖檔")]})

    out = _print(capsys, "9.9.1", "合併閘門殘留鎖檔", "", []).out

    assert _rows(out) == ["  - 9.9.9-W9-001 [pending] 相似度 1.00 合併閘門殘留鎖檔"]


def test_order_is_score_then_file_count_then_ticket_number(monkeypatch):
    store = {"9.9.1": [
        _ticket("9.9.9-W9-010", files=["a.py"]),
        _ticket("9.9.9-W9-009", files=["a.py"]),
        _ticket("9.9.9-W9-011", files=["a.py", "b.py"]),
        _ticket("9.9.9-W9-012", title="合併閘門殘留鎖檔"),
    ]}
    _use_store(monkeypatch, store)

    ranked = duplicate_detector.rank_similar_tickets(
        ["9.9.1"], "合併閘門殘留鎖檔", "", ["a.py", "b.py"], set()
    )

    assert [r["id"][-3:] for r in ranked] == ["012", "011", "009", "010"]


def test_excluded_and_closed_tickets_are_not_candidates(monkeypatch):
    _use_store(monkeypatch, {"9.9.1": [
        _ticket("9.9.9-W9-001", files=["a.py"]),
        _ticket("9.9.9-W9-002", files=["a.py"], status="completed"),
        _ticket("9.9.9-W9-003", files=["a.py"], status="closed"),
        _ticket("9.9.9-W9-004", files=["a.py"], status="in_progress"),
    ]})

    ranked = duplicate_detector.rank_similar_tickets(
        ["9.9.1"], "t", "", ["a.py"], {"9.9.9-W9-001"}
    )

    assert [r["id"] for r in ranked] == ["9.9.9-W9-004"]


def test_related_ids_are_excluded_from_print(monkeypatch, capsys):
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=["a.py"])]})

    out = _print(capsys, "9.9.1", "t", "", ["a.py"],
                 related_ids=frozenset({"9.9.9-W9-001"})).out

    assert out == ""


def test_dry_run_and_real_create_differ_only_by_close_command(monkeypatch, capsys):
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=["a.py"])]})

    real = _print(capsys, "9.9.1", "t", "", ["a.py"]).out.splitlines()
    dry = _print(capsys, "9.9.1", "t", "", ["a.py"], dry_run=True).out.splitlines()

    assert real[:-1] == dry
    assert real[-1] == (
        f"  {CLOSE_HINT}ticket track close {NEW_ID} --resolved-by <既有票號> --reason duplicate"
    )


@pytest.mark.parametrize("dry_run", [True, False])
def test_no_similar_ticket_prints_nothing(monkeypatch, capsys, dry_run):
    _use_store(monkeypatch, {"9.9.1": []})

    assert _print(capsys, "9.9.1", "t", "", [], dry_run=dry_run).out == ""


def test_comparison_failure_warns_on_stderr_without_raising(monkeypatch, capsys):
    def boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(where_overlap, "_scan_versions", boom)

    captured = _print(capsys, "9.9.1", "t", "", ["a.py"])

    assert captured.out == ""
    assert "[相近既有票] WARNING: 比對失敗（RuntimeError: boom），略過" in captured.err


def _run_persist(monkeypatch, dry_run):
    """跑 _persist_and_report，以事件清單記錄清單輸出與寫檔的先後。"""
    events = []
    real_print = print

    def record_print(*args, **kwargs):
        text = " ".join(str(a) for a in args)
        if text.startswith(HEADER):
            events.append("list")
        real_print(*args, **kwargs)

    def build(version, ticket_id, config):
        events.append("write")
        return {"where": {"files": config["where_files"]}}

    monkeypatch.setattr("builtins.print", record_print)
    monkeypatch.setattr(create_module, "_validate_before_persist", lambda *a: True)
    monkeypatch.setattr(create_module, "_build_and_save_ticket", build)
    monkeypatch.setattr(create_module, "get_ticket_path", lambda *a: Path("x.md"))
    monkeypatch.setattr(create_module, "_update_parent_and_get_parent_info", lambda *a: None)
    monkeypatch.setattr(create_module, "_report_creation_success", lambda **kw: None)
    monkeypatch.setattr(create_module, "hint_blocked_by_ana", lambda *a: None)
    monkeypatch.setattr(create_module, "no_write_entry_hint", lambda t: None)
    monkeypatch.setattr(create_module, "_print_in_progress_group_hint", lambda *a: None)

    args = argparse.Namespace(dry_run=dry_run, source_ticket=None, parent=None)
    config = {"title": "t", "what": "", "where_files": ["a.py"],
              "ticket_type": "IMP", "acceptance": ["驗收"], "wave": 1}
    assert create_module._persist_and_report(args, config, "9.9.1", NEW_ID, None) == 0
    return events


def test_list_is_printed_before_write_and_not_repeated(monkeypatch, capsys):
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=["a.py"])]})

    assert _run_persist(monkeypatch, dry_run=False) == ["list", "write"]
    assert "where.files 與未完成票重疊" not in capsys.readouterr().out


def test_dry_run_prints_list_without_write(monkeypatch, capsys):
    _use_store(monkeypatch, {"9.9.1": [_ticket("9.9.9-W9-001", files=["a.py"])]})

    assert _run_persist(monkeypatch, dry_run=True) == ["list"]
    assert CLOSE_HINT not in capsys.readouterr().out
