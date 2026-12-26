"""complete 執行期的 Phase 4 證據（阻擋）與 ANA multi_view_status（只警告）。

E1 對照：同一 fixture「缺證據」被攔下或警告、「已補寫」不出現。
"""

import importlib.util
import logging
from pathlib import Path

import pytest

from ticket_system.commands import track_batch
from ticket_system.commands.lifecycle import (
    _collect_gate_blockers,
    _print_runtime_review_warnings,
)

IMP_NO_EVIDENCE = "## Solution\n\n只有實作摘要，沒有審查。\n"
IMP_WITH_EVIDENCE = (
    "## Solution\n\nPhase 4 審查豁免：單行修正且無邏輯分支：僅調整字串常數\n"
)
ANA_NO_MV = "## Solution\n\n結論：採方案 A。\n"
ANA_WITH_MV = (
    "## Solution\n\nmulti_view_status: skipped\n"
    "reason:單一視角即可判定，無需多視角\n"
)


def _run(capsys, ticket_type, body):
    _print_runtime_review_warnings({"id": "T-1", "type": ticket_type, "_body": body})
    return capsys.readouterr().out


def test_imp_without_phase4_evidence_warns(tmp_path, capsys):
    """缺 Phase 4 證據改由阻擋檢查攔下，執行期警告不再重複列出。"""
    path = tmp_path / "T-1.md"
    path.write_text(f"---\nid: T-1\ntype: IMP\n---\n\n{IMP_NO_EVIDENCE}", encoding="utf-8")
    blockers = _collect_gate_blockers({"_path": str(path)}, "T-1", "0.1.0")
    assert [source for source, _ in blockers] == ["phase4_review"]
    assert "complete 被阻擋" in blockers[0][1]
    assert "Phase 4" not in _run(capsys, "IMP", IMP_NO_EVIDENCE)


def test_imp_with_phase4_exemption_silent(capsys):
    assert "Phase 4" not in _run(capsys, "IMP", IMP_WITH_EVIDENCE)


def test_ana_without_multi_view_status_warns(capsys):
    assert "multi_view_status" in _run(capsys, "ANA", ANA_NO_MV)


def test_ana_with_multi_view_status_silent(capsys):
    assert "multi_view_status" not in _run(capsys, "ANA", ANA_WITH_MV)


def test_doc_type_silent(capsys):
    assert _run(capsys, "DOC", ANA_NO_MV) == ""


SELF_ONLY = "審查者只有執行者本人"
IMP_SELF_REVIEW = "## Solution\n\nPhase 4 評估完成\n審查者：thyme-python-developer（自審）\n"
IMP_PEER_REVIEW = "## Solution\n\nPhase 4 評估完成\n審查者：linux\n"
WHO = {"current": "thyme-python-developer", "history": {}}


def _imp(body, status="in_progress"):
    return {"id": "T-1", "type": "IMP", "status": status, "who": WHO, "_body": body}


@pytest.mark.parametrize(
    "body, expected",
    [(IMP_SELF_REVIEW, True), (IMP_PEER_REVIEW, False)],
)
def test_cli_reviewer_identity_warning(capsys, body, expected):
    _print_runtime_review_warnings(_imp(body))
    assert (SELF_ONLY in capsys.readouterr().out) is expected


@pytest.mark.parametrize(
    "body, expected",
    [(IMP_SELF_REVIEW, True), (IMP_PEER_REVIEW, False)],
)
def test_batch_complete_reviewer_identity_warning(monkeypatch, capsys, body, expected):
    monkeypatch.setattr(track_batch, "_collect_batch_unmet", lambda *a: ([], True))
    monkeypatch.setattr(track_batch, "_log_gate_verdict", lambda *a, **k: None)
    monkeypatch.setattr(track_batch, "_warn_uncommitted_write_files", lambda *a: None)

    ok, _ = track_batch._process_batch_complete(_imp(body), "T-1")

    assert ok
    assert (SELF_ONLY in capsys.readouterr().out) is expected


def test_batch_complete_blocked_ticket_has_no_reviewer_warning(monkeypatch, capsys):
    monkeypatch.setattr(
        track_batch, "_collect_batch_unmet", lambda *a: ([("acceptance", "x")], True)
    )
    monkeypatch.setattr(track_batch, "_log_gate_verdict", lambda *a, **k: None)

    ok, _ = track_batch._process_batch_complete(_imp(IMP_SELF_REVIEW), "T-1")

    assert not ok
    assert SELF_ONLY not in capsys.readouterr().out


def test_cli_reviewer_identity_exception_is_reported_and_skipped(monkeypatch, capsys):
    _print_runtime_review_warnings(_imp(IMP_PEER_REVIEW))  # 先讓判定器路徑與模組就緒
    capsys.readouterr()
    from acceptance_checkers import phase4_review_checker as p4

    def _boom(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(p4, "check_reviewer_identity", _boom)
    _print_runtime_review_warnings(_imp(IMP_SELF_REVIEW))
    assert "審查者身份重判失敗" in capsys.readouterr().err


GATE_TICKET = "0.0.0-W1-996"


def _gate_context(tmp_path: Path, body: str, patch=None):
    hook_path = Path(__file__).resolve().parents[1] / "hooks" / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_reviewer", hook_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if patch:
        patch(module)
    ticket_dir = tmp_path / "docs" / "work-logs" / "v0.0.0" / "tickets"
    ticket_dir.mkdir(parents=True)
    (ticket_dir / f"{GATE_TICKET}.md").write_text(
        f"---\nid: {GATE_TICKET}\ntype: IMP\nstatus: in_progress\nchildren: []\n"
        f"who:\n  current: thyme-python-developer\n  history: {{}}\n---\n\n{body}",
        encoding="utf-8",
    )
    logger = logging.getLogger("test_gate_reviewer")
    result = module.check_acceptance_status(
        GATE_TICKET, tmp_path, logger, command=f"ticket track complete {GATE_TICKET}"
    )
    output = module.generate_hook_output(GATE_TICKET, result, tmp_path, logger)
    return result, output["hookSpecificOutput"].get("additionalContext", "")


def _item9(context: str) -> str:
    return next(line for line in context.splitlines() if " 9. " in line)


def test_gate_item9_appends_reviewer_warning_without_blocking(tmp_path):
    result, context = _gate_context(tmp_path, IMP_SELF_REVIEW)
    assert not result.should_block
    assert _item9(context).startswith("[x] 9. Phase 4 審查證據已記錄")
    assert SELF_ONLY in _item9(context)


def test_gate_item9_silent_for_peer_review(tmp_path):
    _, context = _gate_context(tmp_path, IMP_PEER_REVIEW)
    assert _item9(context) == "[x] 9. Phase 4 審查證據已記錄"


def test_gate_item9_keeps_text_when_identity_check_raises(tmp_path, caplog):
    def _patch(module):
        def _boom(*args):
            raise RuntimeError("boom")

        module.check_reviewer_identity = _boom

    result, context = _gate_context(tmp_path, IMP_SELF_REVIEW, patch=_patch)
    assert not result.should_block
    assert _item9(context) == "[x] 9. Phase 4 審查證據已記錄"
    assert "審查者身份判定失敗" in caplog.text
