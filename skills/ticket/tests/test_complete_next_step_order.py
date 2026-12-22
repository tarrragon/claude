"""complete 前後提示：依選票判準排序，hook 與 CLI 一致。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from ticket_system.commands import lifecycle

PM_RULE = ".claude/pm-rules/work-selection-priority.md"
DONE = "0.0.0-W1-001"


def _load_hook():
    path = Path(__file__).resolve().parents[1] / "hooks" / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_order", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ticket(seq, status="pending", priority="P2", scope=None, blocked=()):
    return {"id": f"0.0.0-W1-{seq:03d}", "title": f"t{seq}", "wave": 1,
            "version": "0.0.0", "status": status, "priority": priority,
            "scope_blocker": scope, "blockedBy": list(blocked)}


def _write(root: Path, tickets):
    directory = root / "docs" / "work-logs" / "v0" / "v0.0" / "v0.0.0" / "tickets"
    directory.mkdir(parents=True, exist_ok=True)
    for t in tickets:
        blocked = "[" + ", ".join(t["blockedBy"]) + "]"
        (directory / f"{t['id']}.md").write_text(
            f"---\nid: {t['id']}\nstatus: {t['status']}\nversion: 0.0.0\nwave: 1\n"
            f"priority: {t['priority']}\nscope_blocker: {t['scope_blocker'] or 'null'}\n"
            f"blockedBy: {blocked}\n---\n",
            encoding="utf-8",
        )


def _hook_context(root, tickets, monkeypatch):
    monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    _write(root, tickets)
    module = _load_hook()
    logger = module.setup_hook_logging("test")
    result = module.AcceptanceCheckResult(
        should_block=False, has_acceptance=True, message=None,
        has_new_error_patterns=False, new_error_pattern_files=[],
        pending_sibling_tickets=module.find_pending_sibling_tickets(DONE, root, logger),
        task_type="IMP", priority="P1",
    )
    output = module.generate_hook_output(DONE, result, root, logger)
    assert output["check_result"]["should_block"] is False
    return output["hookSpecificOutput"].get("additionalContext", "")


def _cli_output(tickets, capsys):
    all_tickets = [dict(t, status="completed") if t["id"] == DONE else t for t in tickets]
    lifecycle._print_next_steps(lifecycle._analyze_next_steps(all_tickets[0], all_tickets))
    return capsys.readouterr().out


def _scenario():
    """001 為本票；008 帶 scope_blocker 且只被本票擋；009 是被擋的 P0。"""
    return [
        _ticket(1, status="in_progress"),
        *[_ticket(seq) for seq in range(2, 8)],
        _ticket(8, scope="x", blocked=[DONE]),
        _ticket(9, priority="P0", scope="x", blocked=["0.0.0-W1-002"]),
    ]


def test_hook_recommends_first_ranked_and_lists_limited(tmp_path, monkeypatch):
    context = _hook_context(tmp_path, _scenario(), monkeypatch)
    assert "/ticket track claim 0.0.0-W1-008" in context
    assert "8 個 pending" in context
    assert "0.0.0-W1-007" not in context
    assert "0.0.0-W1-009" not in context
    assert PM_RULE in context
    assert "必須使用 AskUserQuestion" not in context


def test_cli_matches_hook(capsys):
    out = _cli_output(_scenario(), capsys)
    assert out.count(" 0.0.0-W1-008\n") == 1  # 與鏈關係建議重複時併為一項
    assert "同 Wave 還有 8 個待處理" in out
    assert "0.0.0-W1-009" not in out
    assert PM_RULE in out


def test_all_blocked_reports_total_without_recommendation(tmp_path, monkeypatch, capsys):
    tickets = [
        _ticket(1, status="in_progress"),
        _ticket(2, blocked=["0.0.0-W1-003"]),
        _ticket(3, blocked=["0.0.0-W1-002"]),
    ]
    context = _hook_context(tmp_path, tickets, monkeypatch)
    out = _cli_output(tickets, capsys)
    for text in (context, out):
        assert "2 個" in text and "未完成前置" in text
    assert "ticket track claim 0.0.0" not in context
    assert "建議下一步:" not in out


def test_ranking_failure_is_fail_open(tmp_path, monkeypatch, capsys):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    import lib.work_selection_order as order
    monkeypatch.setattr(order, "order_candidates", boom)
    context = _hook_context(tmp_path, _scenario(), monkeypatch)
    assert "Handoff 方向選擇" not in context
    assert "boom" in capsys.readouterr().err

    tickets = [dict(t, status="completed") if t["id"] == DONE else t for t in _scenario()]
    lifecycle._print_next_steps(lifecycle._analyze_next_steps(tickets[0], tickets))
    captured = capsys.readouterr()
    assert "同 Wave 還有" not in captured.out
    assert "boom" in captured.err


def test_log_write_failure_does_not_escape_analyze(monkeypatch, capsys):
    def broken_loader(*_args, **_kwargs):
        raise ImportError("no claude lib")

    monkeypatch.setattr(lifecycle, "load_claude_lib", broken_loader)
    tickets = [_ticket(1, status="completed"), _ticket(2)]

    analysis = lifecycle._analyze_next_steps(tickets[0], tickets)

    assert not [s for s in analysis["suggestions"] if s.get("same_wave")]
    assert "no claude lib" in capsys.readouterr().err


@pytest.mark.parametrize("drop_resolve", [False, True])
def test_cross_version_blocker_is_resolved_by_hook_and_cli(
    drop_resolve, tmp_path, monkeypatch, capsys
):
    """blocker 是另一版本的 completed 票；drop_resolve 為對照組（漏傳 resolve）。"""
    other = tmp_path / "docs" / "work-logs" / "v0" / "v0.0" / "v0.0.1" / "tickets"
    other.mkdir(parents=True)
    (other / "0.0.1-W1-001.md").write_text(
        "---\nid: 0.0.1-W1-001\nstatus: completed\nversion: 0.0.1\n---\n",
        encoding="utf-8",
    )
    if drop_resolve:
        import lib.work_selection_order as order
        real = order.order_candidates

        def without_resolve(candidates, tickets, resolve=None, treat_done=()):
            return real(candidates, tickets, treat_done=treat_done)

        monkeypatch.setattr(order, "order_candidates", without_resolve)
    tickets = [
        _ticket(1, status="in_progress"),
        _ticket(2, blocked=["0.0.1-W1-001"]),
        _ticket(3),
    ]
    expected = "0.0.0-W1-003" if drop_resolve else "0.0.0-W1-002"

    context = _hook_context(tmp_path, tickets, monkeypatch)
    out = _cli_output(tickets, capsys)

    assert f"/ticket track claim {expected}" in context
    assert f"1. {expected}\n" in out


def test_cli_prints_suggestions_when_chain_complete_and_keeps_same_wave(capsys):
    suggestions = [
        {"priority": p, "ticket_id": f"0.0.0-W1-{p:03d}0", "title": "",
         "reason": "r", "status_change": "pending"}
        for p in (1, 2, 3, 3)
    ]
    suggestions.append({
        "priority": 4, "ticket_id": "0.0.0-W1-099", "title": "",
        "reason": "r", "status_change": "pending", "same_wave": True,
    })
    lifecycle._print_next_steps({
        "completed_id": DONE, "completed_title": "", "chain_complete": True,
        "chain_progress": {"completed": 1, "total": 1, "root_id": DONE},
        "suggestions": suggestions,
    })
    assert "0.0.0-W1-099" in capsys.readouterr().out


@pytest.mark.parametrize("name", [
    "COMPLETE_REMINDER", "COMPLETE_NEXT_STEP_REMINDER", "HANDOFF_DIRECTION_REMINDER",
])
def test_reminders_do_not_ask_user_to_pick_ticket(name):
    module = _load_hook()
    text = getattr(module.AskUserQuestionMessages, name)
    assert PM_RULE in text
    for phrase in ("選擇下一步。", "選擇下一個 Ticket", "確認 Handoff 方向"):
        assert phrase not in text
