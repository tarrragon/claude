"""ticket track dispatch 子命令測試。

驗收對應（0.2.1-W3-876.1）：
1. dispatch --note 可寫入派發日誌章節（帶時間戳，可重複追加）
2. --kind review 輸出審查骨架，不含認領/收尾
3. --kind normal 輸出含收尾協議
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from ticket_system.commands import track as track_mod
from ticket_system.commands import track_dispatch as td_mod
from ticket_system.commands import track_dispatch_readiness as tdr_mod
from ticket_system.commands import track_dispatch_validate as tdv_mod
from ticket_system.lib.dispatch_common import PrecheckItem
from ticket_system.lib.dispatch_skeleton import HOOK_TICKET_REMINDER
from ticket_system.lib.paths import reset_project_root_cache, reset_ticket_state_root_cache
from ticket_system.lib.prepared_record import CHECK_ITEM_IDS
from ticket_system.lib.prepared_state import OUTDATED_REASON_TEXT, PreparedState


def _write_ticket_md(path: Path, tid: str, where_files=None, ticket_type="IMP") -> None:
    where_yaml = ""
    if where_files:
        files_yaml = "\n".join(f"  - {f}" for f in where_files)
        where_yaml = f"where:\n  layer: Infrastructure\n  files:\n{files_yaml}\n"
    fm = (
        "---\n"
        f"id: {tid}\n"
        "title: test\n"
        f"type: {ticket_type}\n"
        "status: in_progress\n"
        "assigned: true\n"
        "children: []\n"
        "blockedBy: []\n"
        "acceptance: []\n"
        "spawned_tickets: []\n"
        f"{where_yaml}"
        "---\n\n"
    )
    body = (
        "# Execution Log\n\n"
        "## Task Summary\n\nTest task.\n\n"
        "---\n\n"
        "## Problem Analysis\n\n占位。\n\n"
        "---\n\n"
        "## Solution\n\n占位。\n\n"
        "---\n\n"
        "## Test Results\n\n占位。\n\n"
        "---\n\n"
        "## Completion Info\n\n占位。\n"
    )
    path.write_text(fm + body, encoding="utf-8")


def _make_dispatch_ticket(tmp_path: Path, monkeypatch, where_files=None, ticket_type="IMP") -> str:
    """建立可被 track_dispatch 讀寫的暫存 ticket，回傳 ticket_id。"""
    from ticket_system.lib.parser import parse_frontmatter, save_ticket as real_save

    tid = "0.0.0-W0-DISPATCH"
    md_path = tmp_path / f"{tid}.md"
    _write_ticket_md(md_path, tid, where_files=where_files, ticket_type=ticket_type)

    def _fake_get_ticket_path(version: str, ticket_id: str) -> Path:
        return md_path

    def _fake_load_ticket(version: str, ticket_id: str):
        fm, body = parse_frontmatter(md_path.read_text(encoding="utf-8"))
        if not fm:
            return None
        fm["_body"] = body
        fm["_path"] = str(md_path)
        return fm

    def _fake_save_ticket(ticket, ticket_path):
        real_save(ticket, Path(ticket_path))

    monkeypatch.setattr(td_mod, "get_ticket_path", _fake_get_ticket_path)
    monkeypatch.setattr(td_mod, "load_ticket", _fake_load_ticket)
    monkeypatch.setattr(td_mod, "save_ticket", _fake_save_ticket)
    monkeypatch.setattr(td_mod, "resolve_ticket_path", lambda ticket, version, tid: md_path)

    return tid


@pytest.fixture
def dispatch_ticket(tmp_path: Path, monkeypatch) -> str:
    return _make_dispatch_ticket(tmp_path, monkeypatch)


@pytest.fixture
def dispatch_ticket_hook_scope(tmp_path: Path, monkeypatch) -> str:
    """where.files 觸及 `.claude/hooks/` 的 ticket。"""
    return _make_dispatch_ticket(
        tmp_path, monkeypatch, where_files=[".claude/hooks/example-guard-hook.py"]
    )


@pytest.fixture
def dispatch_ana_hook_scope(tmp_path: Path, monkeypatch) -> str:
    """type=ANA 但 where.files 觸及 `.claude/hooks/` 的 ticket。"""
    return _make_dispatch_ticket(
        tmp_path, monkeypatch,
        where_files=[".claude/hooks/example-guard-hook.py"], ticket_type="ANA",
    )


def _item(status: str, label: str = "項目", message: str = "訊息", details=None) -> PrecheckItem:
    return PrecheckItem(
        id=f"t.{label}", status=status, label=label, message=message, details=details or []
    )


def _stub_commit_ok(monkeypatch) -> None:
    """派發日誌 auto-commit 以成功替身取代，避免非 git 環境的 stderr 訊息混入整行比對。"""
    monkeypatch.setattr(
        td_mod.git_utils, "commit_ticket_md_reporting", lambda *a, **k: False
    )


def _stub_collect(monkeypatch, readiness=(), validate=()) -> list:
    """以固定清單替換兩個 collect 函式；回傳呼叫記錄（依序 "readiness"/"validate"）。"""
    calls: list = []
    monkeypatch.setattr(
        td_mod, "collect_readiness_items",
        lambda *a, **k: calls.append("readiness") or list(readiness),
    )
    monkeypatch.setattr(
        td_mod, "collect_validate_items",
        lambda *a, **k: calls.append("validate") or list(validate),
    )
    return calls


def _base_args(**overrides) -> argparse.Namespace:
    defaults = dict(
        ticket_id="0.0.0-W0-DISPATCH",
        version="0.0.0",
        as_agent="thyme-python-developer",
        note=None,
        kind="normal",
        task_summary="測試任務",
        review_perspective=None,
        decision_question=None,
        commit_policy="agent",
        dry_run=False,
    )
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def test_dispatch_note_writes_to_dispatch_log_section(dispatch_ticket, tmp_path, capsys):
    args = _base_args(note="並行派發，commit policy = agent commit")
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 0

    md_path = tmp_path / f"{dispatch_ticket}.md"
    content = md_path.read_text(encoding="utf-8")
    assert f"### {td_mod.DISPATCH_LOG_SECTION}" in content
    assert f"## {td_mod.PARENT_SCHEMA_SECTION}" in content
    assert "並行派發，commit policy = agent commit" in content


def test_dispatch_note_appends_multiple_entries_with_timestamp(dispatch_ticket, tmp_path):
    args1 = _base_args(note="第一次備註")
    td_mod.execute_dispatch(args1, "0.0.0")
    args2 = _base_args(note="第二次備註")
    td_mod.execute_dispatch(args2, "0.0.0")

    md_path = tmp_path / f"{dispatch_ticket}.md"
    content = md_path.read_text(encoding="utf-8")
    assert "第一次備註" in content
    assert "第二次備註" in content
    # 帶時間戳格式 [YYYY-MM-DD HH:MM]
    import re
    assert re.search(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\]", content)


def test_dispatch_note_and_commit_section_coexist_as_h3_siblings(dispatch_ticket, tmp_path):
    """`### 派發日誌` 與 `### Commit 規範` 為同一 `## Problem Analysis` 下的
    H3 手足子節（骨架瘦身後新增後者）。多次 dispatch --note 交錯呼叫，
    兩節內容必須互不吞噬——回歸測試：`section_locator.find_section` 的
    levels=(3,) 只以下一個 H2 為界，若局部子節查詢誤沿用該語意，會讓查
    在前的子節把在後的手足子節內容一併吃入自己範圍，新增的 note entry
    因此附加在錯誤位置甚至被覆寫消失。
    """
    args1 = _base_args(note="第一則備註")
    td_mod.execute_dispatch(args1, "0.0.0")  # 預設 commit_policy=agent，一併寫入 Commit 規範

    md_path = tmp_path / f"{dispatch_ticket}.md"
    content_after_first = md_path.read_text(encoding="utf-8")
    assert f"### {td_mod.DISPATCH_LOG_SECTION}" in content_after_first
    assert f"### {td_mod.COMMIT_SECTION_HEADING}" in content_after_first
    assert "第一則備註" in content_after_first
    assert td_mod.STAGING_PHRASE_AGENT.splitlines()[0] in content_after_first

    args2 = _base_args(note="第二則備註")
    td_mod.execute_dispatch(args2, "0.0.0")

    content_after_second = md_path.read_text(encoding="utf-8")
    # 兩則 note entry 都必須存在（第一則不可被第二次呼叫覆寫或吞沒）。
    assert "第一則備註" in content_after_second
    assert "第二則備註" in content_after_second
    # Commit 規範全文須維持完整（不可因 note 附加操作而被截斷或搬移）。
    assert td_mod.STAGING_PHRASE_AGENT in content_after_second
    # 兩節仍各自成立、互不吞噬：派發日誌只含自己的 entry，不含 Commit 規範全文。
    dispatch_log_section = _find_h3_subsection_text(content_after_second, td_mod.DISPATCH_LOG_SECTION)
    assert "Recommended: commit via isolated index" not in dispatch_log_section


def _find_h3_subsection_text(content: str, heading: str) -> str:
    """測試輔助：擷取 markdown body 中 `### {heading}` 子節內容（至下一個
    `## `/`### ` 標題或檔案結尾），用於斷言子節互不吞噬。"""
    import re

    match = re.search(rf"^###\s+{re.escape(heading)}\s*$", content, re.MULTILINE)
    assert match, f"未找到子節 ### {heading}"
    start = match.end()
    boundary = re.search(r"\n#{2,3} ", content[start:])
    end = start + boundary.start() if boundary else len(content)
    return content[start:end]


def test_dispatch_note_creates_problem_analysis_when_missing(tmp_path, monkeypatch):
    """Problem Analysis 章節不存在時，dispatch --note 不可靜默丟 note，
    必須建立該 H2 並內含 ### 派發日誌 子節。"""
    from ticket_system.lib.parser import parse_frontmatter, save_ticket as real_save

    tid = "0.0.0-W0-NOPA"
    md_path = tmp_path / f"{tid}.md"
    fm = (
        "---\n"
        f"id: {tid}\n"
        "title: test\n"
        "type: IMP\n"
        "status: in_progress\n"
        "assigned: true\n"
        "children: []\n"
        "blockedBy: []\n"
        "acceptance: []\n"
        "spawned_tickets: []\n"
        "---\n\n"
    )
    body = "# Execution Log\n\n## Task Summary\n\nTest task.\n\n---\n\n## Solution\n\n占位。\n"
    md_path.write_text(fm + body, encoding="utf-8")

    def _fake_get_ticket_path(version: str, ticket_id: str) -> Path:
        return md_path

    def _fake_load_ticket(version: str, ticket_id: str):
        fm2, body2 = parse_frontmatter(md_path.read_text(encoding="utf-8"))
        if not fm2:
            return None
        fm2["_body"] = body2
        fm2["_path"] = str(md_path)
        return fm2

    def _fake_save_ticket(ticket, ticket_path):
        real_save(ticket, Path(ticket_path))

    monkeypatch.setattr(td_mod, "get_ticket_path", _fake_get_ticket_path)
    monkeypatch.setattr(td_mod, "load_ticket", _fake_load_ticket)
    monkeypatch.setattr(td_mod, "save_ticket", _fake_save_ticket)
    monkeypatch.setattr(td_mod, "resolve_ticket_path", lambda ticket, version, tid_: md_path)

    args = _base_args(ticket_id=tid, note="無 Problem Analysis 章節時的備註")
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 0
    content = md_path.read_text(encoding="utf-8")
    assert f"## {td_mod.PARENT_SCHEMA_SECTION}" in content
    assert f"### {td_mod.DISPATCH_LOG_SECTION}" in content
    assert "無 Problem Analysis 章節時的備註" in content


def test_dispatch_kind_review_excludes_claim_and_completion(dispatch_ticket, capsys):
    args = _base_args(
        kind="review",
        review_perspective="架構一致性",
        decision_question="是否符合單一權威決策？",
    )
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    assert "ticket track claim" not in out
    assert "ticket track complete" not in out
    assert "審查視角" in out or "架構一致性" in out
    assert "架構一致性" in out
    assert "是否符合單一權威決策？" in out


def test_dispatch_kind_normal_includes_completion_protocol(dispatch_ticket, capsys):
    args = _base_args(kind="normal")
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    assert "ticket track claim" in out
    assert "ticket track complete" in out
    assert "ticket track set-acceptance" in out


# --- --dry-run（0.2.1-W4-022） ------------------------------------------


def test_dispatch_dry_run_does_not_write_ticket_file(dispatch_ticket, tmp_path):
    """--dry-run 時即使帶 --note 且 commit_policy=agent（預設會觸發兩種
    寫入副作用），票面檔內容與 mtime 都必須維持不變（不落盤、不冪等寫入
    Commit 規範子節）。"""
    md_path = tmp_path / f"{dispatch_ticket}.md"
    content_before = md_path.read_text(encoding="utf-8")
    mtime_before = md_path.stat().st_mtime_ns

    args = _base_args(note="dry-run 不應落票", dry_run=True)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 0
    content_after = md_path.read_text(encoding="utf-8")
    mtime_after = md_path.stat().st_mtime_ns
    assert content_after == content_before
    assert mtime_after == mtime_before
    assert f"### {td_mod.DISPATCH_LOG_SECTION}" not in content_after
    assert f"### {td_mod.COMMIT_SECTION_HEADING}" not in content_after


def test_dispatch_dry_run_prepends_watermark_first_line(dispatch_ticket, monkeypatch, capsys):
    """--dry-run 輸出首行含浮水印（3-F M-7），其餘骨架文字與非 dry-run
    逐字相同（正式骨架不變，差異僅在首行前綴）。"""
    _stub_collect(monkeypatch)

    args_normal = _base_args(dry_run=False)
    rc_normal = td_mod.execute_dispatch(args_normal, "0.0.0")
    assert rc_normal == 0
    out_normal = capsys.readouterr().out

    args_dry_run = _base_args(dry_run=True)
    rc_dry_run = td_mod.execute_dispatch(args_dry_run, "0.0.0")
    assert rc_dry_run == 0
    out_dry_run = capsys.readouterr().out

    assert out_dry_run.startswith(f"{td_mod.DRY_RUN_WATERMARK}\n")
    assert out_dry_run[len(td_mod.DRY_RUN_WATERMARK) + 1:] == out_normal


def test_dispatch_dry_run_does_not_invoke_precheck(dispatch_ticket, monkeypatch):
    """--dry-run 不落盤，連帶不應呼叫派發前檢查（僅唯讀確認票存在）。"""
    calls = _stub_collect(monkeypatch)

    args = _base_args(dry_run=True)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 0
    assert calls == []


# --- 派發前檢查 exit code 落派發日誌（3-F M-5） -------------------------


def test_dispatch_records_readiness_and_validate_exit_codes(dispatch_ticket, tmp_path, monkeypatch):
    """非 dry-run 落票時，即使無 --note，派發日誌仍含 readiness／validate
    兩項 exit code（使〈派發前檢查順序〉留下痕跡，不需 PM 另跑）。"""
    _stub_collect(monkeypatch, validate=[_item("warn")])

    args = _base_args(note=None, commit_policy="none")
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    md_path = tmp_path / f"{dispatch_ticket}.md"
    content = md_path.read_text(encoding="utf-8")
    assert f"### {td_mod.DISPATCH_LOG_SECTION}" in content
    assert "readiness=0" in content
    assert "validate=1" in content


def test_dispatch_precheck_codes_coexist_with_note(dispatch_ticket, tmp_path, monkeypatch):
    """帶 --note 時，precheck exit code 附加於同一則派發日誌 entry，
    原 note 文字不被覆蓋或截斷。"""
    _stub_collect(monkeypatch, readiness=[_item("fail")])

    args = _base_args(note="自訂備註")
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    md_path = tmp_path / f"{dispatch_ticket}.md"
    content = md_path.read_text(encoding="utf-8")
    assert "自訂備註" in content
    assert "readiness=2" in content
    assert "validate=0" in content


def test_dispatch_precheck_diagnostic_output_muted(dispatch_ticket, capsys, monkeypatch):
    """有 fail 項時轉述只走 stderr，不污染骨架 stdout。"""
    _stub_collect(monkeypatch, readiness=[_item("fail", "R失敗")], validate=[_item("warn", "V警告")])

    args = _base_args()
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    captured = capsys.readouterr()
    assert "[派發前檢查]" not in captured.out
    assert "R失敗" not in captured.out
    assert "V警告" not in captured.out
    assert "[派發前檢查]" in captured.err
    assert "ticket track claim" in captured.out


def test_dispatch_dry_run_missing_ticket_returns_error(tmp_path, monkeypatch, capsys):
    """--dry-run 仍須確認票存在，不可對不存在的票輸出骨架。"""
    monkeypatch.setattr(td_mod, "get_ticket_path", lambda version, tid: tmp_path / f"{tid}.md")
    monkeypatch.setattr(td_mod, "load_ticket", lambda version, tid: None)

    args = _base_args(ticket_id="0.0.0-W0-NOPE", dry_run=True)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 1


def test_dispatch_missing_ticket_returns_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(td_mod, "get_ticket_path", lambda version, tid: tmp_path / f"{tid}.md")
    monkeypatch.setattr(td_mod, "load_ticket", lambda version, tid: None)

    args = _base_args(ticket_id="0.0.0-W0-NOPE", note=None)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 1


# --- 目錄級 where.files 宣告硬擋（0.2.1-W3-891 / PC-BAL-040） -----------


def test_dispatch_blocks_directory_declaration_without_read(tmp_path, monkeypatch, capsys):
    tid = _make_dispatch_ticket(tmp_path, monkeypatch, where_files=[".claude/hooks/"])
    monkeypatch.setattr("ticket_system.lib.ticket_loader.list_tickets", lambda version: [])

    args = _base_args(ticket_id=tid)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 1
    out = capsys.readouterr().out
    assert "[BLOCKED]" in out
    assert ".claude/hooks/" in out
    assert "ticket track claim" not in out  # 骨架未輸出


def test_dispatch_allows_directory_declaration_with_read_marker(tmp_path, monkeypatch, capsys):
    tid = _make_dispatch_ticket(tmp_path, monkeypatch, where_files=[".claude/hooks/::read"])
    monkeypatch.setattr("ticket_system.lib.ticket_loader.list_tickets", lambda version: [])

    args = _base_args(ticket_id=tid)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 0
    out = capsys.readouterr().out
    assert "[BLOCKED]" not in out
    assert "ticket track claim" in out


def test_dispatch_lists_affected_active_tickets_for_directory_declaration(tmp_path, monkeypatch, capsys):
    tid = _make_dispatch_ticket(tmp_path, monkeypatch, where_files=[".claude/hooks/"])
    other_ticket = {
        "id": "0.0.0-W0-OTHER",
        "status": "in_progress",
        "type": "IMP",
        "where": {"files": [".claude/hooks/example-guard-hook.py"]},
    }
    monkeypatch.setattr(
        "ticket_system.lib.ticket_loader.list_tickets", lambda version: [other_ticket]
    )

    args = _base_args(ticket_id=tid)
    rc = td_mod.execute_dispatch(args, "0.0.0")

    assert rc == 1
    out = capsys.readouterr().out
    assert "0.0.0-W0-OTHER" in out


# --- --commit-policy（0.2.1-W3-879） ------------------------------------

def _load_missing_categories():
    """Lazy import dispatch-staging-phrase-guard-hook._missing_categories
    （檔名含連字號不可 import，沿用 hooks/tests 既有慣例動態載入）。"""
    import importlib.util
    from pathlib import Path as _Path

    hooks_dir = _Path(__file__).resolve().parents[4] / "hooks"
    spec = importlib.util.spec_from_file_location(
        "dispatch_staging_phrase_guard_hook",
        hooks_dir / "dispatch-staging-phrase-guard-hook.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._missing_categories


def test_dispatch_commit_policy_agent_satisfies_all_staging_categories(dispatch_ticket, capsys):
    args = _base_args(commit_policy="agent")
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    missing_categories = _load_missing_categories()
    assert missing_categories(out.lower()) == []


def test_dispatch_commit_policy_pm_outputs_one_liner(dispatch_ticket, capsys):
    args = _base_args(commit_policy="pm")
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    assert td_mod.STAGING_PHRASE_PM in out
    assert "git add {exact files}" not in out


def test_dispatch_commit_policy_none_outputs_one_liner(dispatch_ticket, capsys):
    args = _base_args(commit_policy="none")
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    assert td_mod.STAGING_PHRASE_NONE in out
    assert "git add {exact files}" not in out


def test_dispatch_commit_policy_default_is_agent(dispatch_ticket, capsys):
    args = _base_args()
    del args.commit_policy  # 模擬未傳入 --commit-policy 時 argparse default 生效前的情境
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    missing_categories = _load_missing_categories()
    assert missing_categories(out.lower()) == []


# --- hook 票四項必含提醒（0.2.1-W3-879） --------------------------------

def test_dispatch_hook_ticket_appends_four_item_reminder(dispatch_ticket_hook_scope, capsys):
    args = _base_args(ticket_id=dispatch_ticket_hook_scope)
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    # 比對提醒常數的每個條目行，而非硬寫整段字面
    entries = [ln.strip() for ln in HOOK_TICKET_REMINDER.splitlines() if ln.strip()]
    assert len(entries) >= 2
    assert all(entry in out for entry in entries)


def test_dispatch_non_hook_ticket_omits_four_item_reminder(dispatch_ticket, capsys):
    args = _base_args(ticket_id=dispatch_ticket)
    rc = td_mod.execute_dispatch(args, "0.0.0")
    assert rc == 0

    out = capsys.readouterr().out
    assert HOOK_TICKET_REMINDER.splitlines()[0].strip() not in out


def test_dispatch_ana_hook_scope_omits_hook_reminder(dispatch_ana_hook_scope, capsys):
    """ANA 票即使觸及 hooks 目錄也不出現 hook 類 IMP 提醒；對照見上一個 IMP 測試。"""
    args = _base_args(ticket_id=dispatch_ana_hook_scope)
    assert td_mod.execute_dispatch(args, "0.0.0") == 0
    out = capsys.readouterr().out
    assert HOOK_TICKET_REMINDER.splitlines()[0].strip() not in out


# --- hook 類 IMP 票的〈結案前提〉子節 ------------------------------------

_PREREQ = "### 結案前提"


def _gate_checker():
    """結案閘門的 checker；_touches_hook_protection_scope 執行時已把 hooks 目錄加入 sys.path。"""
    td_mod._touches_hook_protection_scope({"where": {"files": []}})
    from acceptance_checkers import hook_protection_acceptance_checker as checker

    return checker


def _dispatch_and_read(tid: str, tmp_path: Path, **overrides) -> str:
    assert td_mod.execute_dispatch(_base_args(ticket_id=tid, **overrides), "0.0.0") == 0
    return (tmp_path / f"{tid}.md").read_text(encoding="utf-8")


def test_hook_imp_ticket_gets_closing_prereq_section(dispatch_ticket_hook_scope, tmp_path):
    content = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path)

    analysis = content.split("## Problem Analysis", 1)[1].split("\n## ", 1)[0]
    section = _find_h3_subsection_text(analysis, "結案前提")
    assert "| 產生路徑 | 是否覆蓋 | 未覆蓋原因 |" in section
    assert "hook-logs/ 日誌行引文" in section and "`ticket track hook-liveness` 的輸出" in section
    assert "pytest 輸出" in section and "不算" in section
    # 範例表就是閘門認得的格式，照抄即可通過解析
    result = _gate_checker().parse_path_inventory_table(section)
    assert (result.status, result.total) == ("ok", 1)


def test_closing_prereq_section_is_not_evidence(dispatch_ticket_hook_scope, tmp_path):
    """子節只說明要附什麼；閘門不得把它當成已附的證據或盤點表。"""
    checker = _gate_checker()
    path = tmp_path / f"{dispatch_ticket_hook_scope}.md"
    before = checker.missing_evidence_categories(path.read_text(encoding="utf-8"))

    content = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path)

    assert before and checker.missing_evidence_categories(content) == before
    solution = checker._extract_solution_section(content)
    assert checker.parse_path_inventory_table(solution).status == "absent"


@pytest.mark.parametrize("where_files,ticket_type", [
    (["src/a.py"], "IMP"),
    ([".claude/hooks/example-guard-hook.py"], "ANA"),
    ([".claude/hooks/example-guard-hook.py::read"], "IMP"),
], ids=["imp-non-hook", "ana-hook", "imp-hook-read-only"])
def test_closing_prereq_section_absent_for_other_tickets(
    tmp_path, monkeypatch, where_files, ticket_type
):
    tid = _make_dispatch_ticket(
        tmp_path, monkeypatch, where_files=where_files, ticket_type=ticket_type)
    assert _PREREQ not in _dispatch_and_read(tid, tmp_path)


def test_closing_prereq_section_written_once(dispatch_ticket_hook_scope, tmp_path):
    first = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path)
    second = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path, note="第二次")
    assert first.count(_PREREQ) == second.count(_PREREQ) == 1
    assert second.count("### Commit 規範") == 1


def test_closing_prereq_section_does_not_change_skeleton(
    dispatch_ticket_hook_scope, tmp_path, capsys, monkeypatch
):
    """stdout 骨架與不寫入子節的 dry-run 逐字相同；dry-run 不寫票面。"""
    _stub_commit_ok(monkeypatch)
    _stub_collect(monkeypatch)
    dry = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path, dry_run=True)
    dry_out = capsys.readouterr().out
    _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path)
    real_out = capsys.readouterr().out

    assert _PREREQ not in dry
    assert dry_out.split("\n", 1)[1] == real_out
    assert "結案前提」" not in real_out and _PREREQ not in real_out


def test_closing_prereq_commit_failure_keeps_skeleton(
    dispatch_ticket_hook_scope, capsys, monkeypatch
):
    monkeypatch.setattr(td_mod.git_utils, "commit_ticket_md_reporting", lambda *a, **k: True)
    rc = td_mod.execute_dispatch(_base_args(ticket_id=dispatch_ticket_hook_scope), "0.0.0")
    assert rc == td_mod.git_utils.EXIT_AUTO_COMMIT_FAILED
    assert HOOK_TICKET_REMINDER.splitlines()[0].strip() in capsys.readouterr().out


def test_append_log_after_dispatch_stays_outside_closing_prereq(
    dispatch_ticket_hook_scope, tmp_path
):
    from ticket_system.lib.managed_subsections import (
        CLI_MANAGED_H3_HEADINGS, insert_before_generated)

    content = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path)
    analysis = content.split("## Problem Analysis", 1)[1].split("\n## ", 1)[0]
    updated = insert_before_generated(analysis, "執行者補寫的分析\n")

    assert "結案前提" in CLI_MANAGED_H3_HEADINGS
    assert updated.index("執行者補寫的分析") < updated.index(_PREREQ)
    assert "執行者補寫的分析" not in _find_h3_subsection_text(updated, "結案前提")


def test_closing_prereq_section_is_not_counted_as_analysis(
    dispatch_ticket_hook_scope, tmp_path, monkeypatch
):
    """只有本子節而沒有人寫的分析時，分析先行檢查仍判為待補；寫了分析才通過。"""
    import logging

    from ticket_system.lib import analysis_section
    from ticket_system.lib.analysis_section import pending_section

    path = tmp_path / f"{dispatch_ticket_hook_scope}.md"
    heading = "## Problem Analysis\n\n"
    path.write_text(
        path.read_text(encoding="utf-8").replace(f"{heading}占位。", f"{heading}<!-- 選填 -->"),
        encoding="utf-8")
    content = _dispatch_and_read(dispatch_ticket_hook_scope, tmp_path)
    assert _PREREQ in content

    def _pending():
        return pending_section(path, {"type": "IMP"}, logging.getLogger(__name__))

    assert _pending() is not None
    with monkeypatch.context() as m:
        # 對照：沒有登記進管理清單時，範本文字會被當成人寫的分析
        m.setattr(analysis_section, "CLI_MANAGED_H3_HEADINGS", tuple(
            h for h in analysis_section.CLI_MANAGED_H3_HEADINGS if h != "結案前提"))
        assert _pending() is None
    path.write_text(content.replace("<!-- 選填 -->", "根因是參數順序錯誤。"), encoding="utf-8")
    assert _pending() is None


def test_dispatch_imp_skeleton_has_multi_view_evidence(dispatch_ticket, capsys):
    from ticket_system.lib.dispatch_skeleton import IMP_MULTI_VIEW_LINE
    assert td_mod.execute_dispatch(_base_args(ticket_id=dispatch_ticket), "0.0.0") == 0
    out = capsys.readouterr().out
    assert IMP_MULTI_VIEW_LINE in out
    assert "多視角審查" in IMP_MULTI_VIEW_LINE


def test_dispatch_ana_skeleton_has_closing_gate_and_no_imp_line(dispatch_ana_hook_scope, capsys):
    from ticket_system.lib.dispatch_skeleton import (
        ANA_CLOSING_GATE_LINE, IMP_MULTI_VIEW_LINE,
    )
    assert td_mod.execute_dispatch(_base_args(ticket_id=dispatch_ana_hook_scope), "0.0.0") == 0
    out = capsys.readouterr().out
    assert ANA_CLOSING_GATE_LINE in out
    assert "multi_view_status" in ANA_CLOSING_GATE_LINE
    assert IMP_MULTI_VIEW_LINE not in out


def test_hook_reminder_inventory_timing_matches_schema():
    """盤點表時點對齊 ticket-body-schema〈防護類 ticket〉Action（3.1.0-W1-036）：
    建票時列出、派發前確認存在；不再要求執行中才填寫。"""
    inventory_line = next(
        ln for ln in HOOK_TICKET_REMINDER.splitlines() if "產生路徑盤點表" in ln
    )
    assert "建票時" in inventory_line
    assert "派發前確認存在" in inventory_line
    assert "執行中填寫" not in inventory_line
    assert "勿留到 complete 前" not in inventory_line


# --- dispatch-validate 規則 4b 樣板偵測（0.1.0-W3-087） -----------------
#
# 規則 4 只數 acceptance 條數、不檢查內容是否為未填的建立端樣板，未給
# --acceptance（或以 --force 建立）產生的預設樣板恰好三條因此恆通過。


def test_check_acceptance_placeholder_blocks_unfilled_doc_template():
    """DOC 型未填樣板三條（其中僅第一條帶大括號）全部被判為未填，規則 4b FAIL。"""
    acceptance = [
        "[ ] 文件內容完整：包含標題、背景、正文、結論、附錄等 {N} 部分",
        "[ ] 格式符合規範：遵守 CLAUDE.md 的文件格式規則",
        "[ ] 內容無遺漏：所有預期的小節都已填寫（無 TODO 或空白區段）",
    ]

    ok, msg = tdv_mod.check_acceptance_placeholder(acceptance)

    assert ok is False
    assert "3 項未填樣板" in msg


def test_check_acceptance_placeholder_passes_filled_content():
    """已填的真實驗收條件（非建立端樣板、不含佔位符 token）通過規則 4b。"""
    acceptance = [
        "[ ] gap_report_screen 的空狀態改用共用 EmptyStateWidget",
        "[ ] flutter test 全數通過（含新增的空狀態 widget test）",
        "[ ] dart analyze 0 issues",
    ]

    ok, msg = tdv_mod.check_acceptance_placeholder(acceptance)

    assert ok is True


def test_check_acceptance_placeholder_does_not_block_normal_curly_content():
    """含大括號但非佔位符 token 樣式（如描述設定片段）的正常內容不誤擋。"""
    acceptance = [
        "[ ] 設定檔採用 {mode: production} 格式時仍可正確解析",
        "[ ] 相關測試 100% 通過（uv run pytest）",
        "[ ] ruff check 0 issues",
    ]

    ok, msg = tdv_mod.check_acceptance_placeholder(acceptance)

    assert ok is True


def test_check_acceptance_placeholder_detects_verbatim_template_without_braces():
    """DOC 型第 2、3 條樣板不含大括號，仍須靠逐字比對命中（單靠大括號偵測會漏判）。"""
    acceptance = [
        "[ ] 格式符合規範：遵守 CLAUDE.md 的文件格式規則",
    ]

    ok, msg = tdv_mod.check_acceptance_placeholder(acceptance)

    assert ok is False
    assert "1 項未填樣板" in msg


def _fake_ticket_for_validate(body: str, acceptance: list[str]) -> dict:
    return {
        "_body": body,
        "where": {"files": []},
        "acceptance": acceptance,
    }


def test_dispatch_validate_reports_both_hard_rules_when_simultaneously_violated(monkeypatch, capsys):
    """規則 1（缺 Context Bundle）與規則 4b（未填樣板）同時違反是主要路徑，
    不是邊角案例——規則 1 為資訊、規則 4b 為失敗，exit code 仍為 2，
    成因只剩規則 4b，總結行只列規則 4b。"""
    fake_ticket = _fake_ticket_for_validate(
        body="# Execution Log\n\n## Task Summary\n\n無 Context Bundle 章節\n",
        acceptance=[
            "[ ] 文件內容完整：包含標題、背景、正文、結論、附錄等 {N} 部分",
            "[ ] 格式符合規範：遵守 CLAUDE.md 的文件格式規則",
            "[ ] 內容無遺漏：所有預期的小節都已填寫（無 TODO 或空白區段）",
        ],
    )
    monkeypatch.setattr(
        "ticket_system.lib.dispatch_common.load_ticket",
        lambda version, tid: fake_ticket,
    )
    monkeypatch.setattr(
        tdv_mod, "check_acceptance_uc_alignment", lambda tid: (True, "skip")
    )

    args = argparse.Namespace(ticket_id="0.0.0-W0-BOTHHARD", version="0.0.0")
    rc = tdv_mod.execute_dispatch_validate(args, "0.0.0")
    lines = capsys.readouterr().out.splitlines()

    assert rc == 2
    assert sum(ln.startswith("  [INFO] 規則 1 ") for ln in lines) == 1
    assert sum(ln.startswith("  [FAIL] 規則 4b ") for ln in lines) == 1
    assert lines[-1] == "[FAIL] 規則 4b 違反，視為硬性失敗"


def test_dispatch_validate_passes_when_acceptance_is_filled(monkeypatch):
    """已填內容的 ticket（含 Context Bundle）通過規則 4b，不受新檢查誤擋。"""
    context_bundle_content = "需求摘要與實作細節" * 10  # >= 50 字元
    fake_ticket = _fake_ticket_for_validate(
        body=(
            "# Execution Log\n\n## Task Summary\n\n任務\n\n---\n\n"
            f"## Context Bundle\n\n{context_bundle_content}\n"
        ),
        acceptance=[
            "[ ] gap_report_screen 的空狀態改用共用 EmptyStateWidget",
            "[ ] flutter test 全數通過（含新增的空狀態 widget test）",
            "[ ] dart analyze 0 issues",
        ],
    )
    monkeypatch.setattr(
        "ticket_system.lib.dispatch_common.load_ticket",
        lambda version, tid: fake_ticket,
    )
    monkeypatch.setattr(
        tdv_mod, "check_acceptance_uc_alignment", lambda tid: (True, "skip")
    )

    args = argparse.Namespace(ticket_id="0.0.0-W0-FILLED", version="0.0.0")
    rc = tdv_mod.execute_dispatch_validate(args, "0.0.0")

    assert rc == 0


# --- --isolation 感知與 review 首行宣告（0.3.2-W1-013） -------------------------

_NON_EXEMPT_FILES = ["src/app/main.dart", ".claude/skills/ticket/SKILL.md"]
_EXEMPT_FILES = [".claude/hooks/x.py", "docs/a.md", "CHANGELOG.md", "scripts/experiments/e.py"]


def _dispatch_out(args, capsys):
    rc = td_mod.execute_dispatch(args, "0.0.0")
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def test_dispatch_isolation_worktree_vs_default_closing_differs(dispatch_ticket, capsys):
    """E1：同票帶 --isolation worktree 與不帶，收尾句不同。"""
    _, out_default, _ = _dispatch_out(_base_args(), capsys)
    _, out_wt, _ = _dispatch_out(_base_args(isolation="worktree"), capsys)

    assert out_default != out_wt
    assert "ticket track complete" in out_default
    assert "ticket track finish" not in out_default
    # 通用 Commit 段落兩側都提到 --worktree，故以收尾句專有的完整片段區分
    assert "--worktree <worktree 絕對路徑>" not in out_default
    assert "--worktree <worktree 絕對路徑>" in out_wt
    assert "ticket track finish" not in out_wt
    assert "ticket track complete" not in out_wt
    assert "回報 PM" in out_wt


def test_dispatch_isolation_none_keeps_complete_closing(dispatch_ticket, capsys):
    _, out_none, _ = _dispatch_out(_base_args(isolation="none"), capsys)
    _, out_default, _ = _dispatch_out(_base_args(), capsys)
    assert out_none == out_default


def test_dispatch_review_first_line_declares_readonly_normal_does_not(dispatch_ticket, capsys):
    """E1：review 首行 Dispatch-Mode: readonly，normal 首行不是。"""
    _, out_review, _ = _dispatch_out(
        _base_args(kind="review", review_perspective="p", decision_question="q"), capsys
    )
    _, out_normal, _ = _dispatch_out(_base_args(), capsys)

    assert out_review.splitlines()[0] == "Dispatch-Mode: readonly"
    assert out_review.splitlines()[1].startswith("Ticket:")
    assert out_normal.splitlines()[0] != "Dispatch-Mode: readonly"
    assert "Dispatch-Mode" not in out_normal


def test_dispatch_warns_when_non_exempt_files_and_no_isolation(tmp_path, monkeypatch, capsys):
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=_NON_EXEMPT_FILES)
    rc, out, err = _dispatch_out(_base_args(), capsys)
    assert rc == 0
    assert "WARNING" in err
    assert "parallel-dispatch.md" in err
    assert "ticket track claim" in out  # 骨架照常輸出


def test_dispatch_no_warning_when_all_files_exempt(tmp_path, monkeypatch, capsys):
    # 3.10.0-W1-592.2：寫入集含程式檔時檢查 4 要求測試路徑；補一個豁免目錄內的測試檔，
    # 使本測試仍只鎖定「全部豁免則無隔離 WARNING」
    _make_dispatch_ticket(
        tmp_path, monkeypatch, where_files=_EXEMPT_FILES + ["scripts/experiments/test_e.py"]
    )
    rc, _, err = _dispatch_out(_base_args(), capsys)
    assert rc == 0
    assert "WARNING" not in err


@pytest.mark.parametrize("isolation", ["none", "worktree"])
def test_dispatch_no_warning_when_isolation_explicit(tmp_path, monkeypatch, capsys, isolation):
    # 3.10.0-W1-592.2：補一個測試檔，避免檢查 4 的測試路徑 WARNING 混入（本測試只鎖隔離 WARNING）
    _make_dispatch_ticket(
        tmp_path, monkeypatch, where_files=_NON_EXEMPT_FILES + ["src/app/main_test.dart"]
    )
    rc, _, err = _dispatch_out(_base_args(isolation=isolation), capsys)
    assert rc == 0
    assert "WARNING" not in err


def test_dispatch_worktree_closing_excludes_ticket_md_from_commit(dispatch_ticket, capsys):
    """0.4.0-W1-053 E1：worktree 收尾句須說明只提交產品檔、票面由主 repo 處理；
    none 變體不帶此限制。斷言語意關鍵詞，不鎖整句。"""
    _, out_default, _ = _dispatch_out(_base_args(), capsys)
    _, out_wt, _ = _dispatch_out(_base_args(isolation="worktree"), capsys)

    closing = next(ln for ln in out_wt.splitlines() if ln.startswith("收尾"))
    default_closing = next(ln for ln in out_default.splitlines() if ln.startswith("收尾"))
    assert "票面" in closing
    assert "產品檔" in closing
    assert "主 repo" in closing
    assert "票面" not in default_closing


# --- 含測試 acceptance 的 IMP 骨架紅燈實跑要求（0.5.0-W1-388） -----------

from ticket_system.lib.dispatch_skeleton import (  # noqa: E402
    RED_RUN_LINE,
    build_skeleton,
    requires_red_run,
)


@pytest.mark.parametrize(
    "ticket_type, acceptance, expected",
    [
        ("IMP", ["[ ] 新增測試全綠"], True),
        ("IMP", ["[ ] 守衛含 E2 正向對照"], True),
        ("IMP", ["[ ] 旗標 E1 對照"], True),
        ("IMP", ["[ ] 文件更新完成"], False),
        ("DOC", ["[ ] 測試通過"], False),
        ("ANA", ["[ ] 測試通過"], False),
        ("IMP", [], False),
        ("IMP", None, False),
    ],
)
def test_requires_red_run_predicate(ticket_type, acceptance, expected):
    assert requires_red_run(ticket_type, acceptance) is expected


def _skeleton(**overrides) -> str:
    kwargs = dict(kind="normal", ticket_id="T-1", task_summary="x")
    kwargs.update(overrides)
    return build_skeleton(**kwargs)


def test_skeleton_includes_red_run_line_when_required():
    assert RED_RUN_LINE in _skeleton(require_red_run=True)


def test_skeleton_unchanged_when_red_run_not_required():
    assert RED_RUN_LINE not in _skeleton()
    assert _skeleton(require_red_run=True).replace(RED_RUN_LINE + "\n", "") == _skeleton()


def test_red_run_line_inference_exit_is_conditional():
    """推論出口須限於環境無法執行並要求寫明原因與命令；先實跑紅燈須寫成在修改產品碼之前的步驟。
    舊條文「未實跑者須標為推論」無條件，代理人可先改產品碼再把紅燈標為推論而不違規。"""
    assert "未實跑者須標為推論" not in RED_RUN_LINE
    assert "環境無法執行" in RED_RUN_LINE
    assert "原因" in RED_RUN_LINE and "命令" in RED_RUN_LINE
    assert RED_RUN_LINE.index("實跑") < RED_RUN_LINE.index("再修改產品碼")
    assert "\n" not in RED_RUN_LINE


def test_dispatch_cli_wires_red_run_line_for_test_acceptance_imp(dispatch_ticket, capsys, monkeypatch):
    monkeypatch.setattr(td_mod, "requires_red_run", lambda *_: True)
    rc = td_mod.execute_dispatch(_base_args(ticket_id=dispatch_ticket), "0.0.0")
    assert rc == 0
    assert RED_RUN_LINE in capsys.readouterr().out


# --- worktree 骨架：票面 CLI 被拒處置與 heredoc 傳入（0.5.0-W1-355.1） -----

from ticket_system.lib.dispatch_skeleton import (  # noqa: E402
    WORKTREE_CLI_REJECT_LINE,
    WORKTREE_MULTILINE_LINE,
)


def test_worktree_skeleton_includes_cli_reject_and_multiline_lines():
    out = _skeleton(isolation="worktree")
    assert WORKTREE_CLI_REJECT_LINE in out
    assert WORKTREE_MULTILINE_LINE in out
    assert "### 自檢結果" in WORKTREE_MULTILINE_LINE
    assert "--content-file" in WORKTREE_MULTILINE_LINE
    assert "票號" in WORKTREE_MULTILINE_LINE
    assert "以 heredoc 傳" not in WORKTREE_MULTILINE_LINE
    assert "\n" not in WORKTREE_MULTILINE_LINE


def test_none_and_review_skeletons_unchanged_by_worktree_lines():
    for out in (_skeleton(), _skeleton(kind="review")):
        assert WORKTREE_CLI_REJECT_LINE not in out
        assert WORKTREE_MULTILINE_LINE not in out
    assert _skeleton(isolation="none") == _skeleton()


# --- 骨架依 where.files 附測試入口命令（0.5.0-W1-397） ---------------------

from ticket_system.lib.dispatch_skeleton import entry_commands_for_files  # noqa: E402

_HOOKS_ENTRY = "uv --directory <checkout>/.claude/hooks run pytest"


_REAL_ROOT = Path(__file__).resolve().parents[5]


@pytest.fixture
def entry_root(tmp_path):
    skills = tmp_path / ".claude" / "skills"
    (skills / "ticket").mkdir(parents=True)
    (skills / "ticket" / "pyproject.toml").write_text("")
    (skills / "spec" / "tests").mkdir(parents=True)
    (skills / "bare").mkdir()
    return tmp_path


@pytest.mark.parametrize(
    "files, expected",
    [
        ([".claude/skills/bare/a.py"], []),
        ([".claude/hooks/x-hook.py"], [_HOOKS_ENTRY]),
        ([".claude/lib/y.py"], [_HOOKS_ENTRY]),
        (
            [".claude/skills/ticket/ticket_system/lib/a.py"],
            ["uv --directory <checkout>/.claude/skills/ticket run pytest"],
        ),
        (
            [".claude/skills/spec/scripts/a.py"],
            [_HOOKS_ENTRY + " <checkout>/.claude/skills/spec/tests"],
        ),
        ([".claude/hooks/a.py", ".claude/hooks/b.py"], [_HOOKS_ENTRY]),
        (["lib/main.dart", "docs/a.md", ".claude/rules/a.md"], []),
        ([], []),
    ],
)
def test_test_entry_commands_mapping(entry_root, files, expected):
    assert entry_commands_for_files(files, entry_root) == expected


def test_own_pyproject_skills_match_testing_md_table():
    """md 表落後檔案系統（漏列有 pyproject 的 skill）時翻紅。"""
    skills_dir = _REAL_ROOT / ".claude" / "skills"
    derived = {p.parent.name for p in skills_dir.glob("*/pyproject.toml")}
    md = (_REAL_ROOT / ".claude/references/agent-dispatch-testing.md").read_text()
    listed = {"ticket"}
    for line in md.splitlines():
        if line.startswith("| skills/doc"):
            names = line.split("|")[1].strip().removeprefix("skills/")
            listed |= {n.strip() for n in names.split("、")}
    assert derived == listed


def test_skeleton_includes_test_entry_only_when_mapped():
    entries = entry_commands_for_files([".claude/hooks/x.py"], _REAL_ROOT)
    with_entry = _skeleton(test_entries=entries)
    assert _HOOKS_ENTRY in with_entry
    assert _HOOKS_ENTRY not in _skeleton()
    assert _skeleton(test_entries=[]) == _skeleton()


# --- 閘門逐檔檢查套件併入收尾句（0.5.0-W1-563.1） ---------------------------
#
# merge-gate.yaml 帶 changed_files 的套件只對本次改動檔執行，結果由代理人自己的
# 改動決定；骨架依 where.files 推出命令併入收尾句，代理人提交前在本機先跑。

from ticket_system.lib.dispatch_skeleton import (  # noqa: E402
    GATE_DECLARATION_PATH,
    GateDeclarationError,
    gate_check_commands,
)

_GATE_YAML = """suites:
  dart-format:
    prefixes: [lib/, test/, integration_test/]
    command: [fvm, dart, format, --output=none, --set-exit-if-changed]
    changed_files: '\\.dart$'
  flutter:
    prefixes: [lib/, test/]
    files: [pubspec.yaml]
    command: [fvm, flutter, test]
  pinned:
    files: [tool/gen.dart]
    command: [dart, run, tool/check.dart]
    changed_files: 'gen'
"""

_FORMAT_CMD = "fvm dart format --output=none --set-exit-if-changed"


def test_gate_check_commands_only_changed_files_suites():
    files = ["lib/a.dart", "test/b_test.dart", "docs/x.md", "pubspec.yaml", "lib/c.json"]
    assert gate_check_commands(files, _GATE_YAML) == [
        f"{_FORMAT_CMD} lib/a.dart test/b_test.dart"
    ]


def test_gate_check_commands_matches_exact_files_entry():
    assert gate_check_commands(["tool/gen.dart"], _GATE_YAML) == [
        "dart run tool/check.dart tool/gen.dart"
    ]


@pytest.mark.parametrize("files", [[], ["docs/x.md"], ["pubspec.yaml"], ["lib/c.json"]])
def test_gate_check_commands_empty_when_no_file_matches(files):
    assert gate_check_commands(files, _GATE_YAML) == []


@pytest.mark.parametrize("text", [None, "", "suites: {}\n"])
def test_gate_check_commands_empty_without_declaration(text):
    assert gate_check_commands(["lib/a.dart"], text) == []


@pytest.mark.parametrize("text", ["suites: [1, 2\n", "suites: 3\n", "- a\n"])
def test_gate_check_commands_raises_on_malformed_declaration(text):
    with pytest.raises(GateDeclarationError):
        gate_check_commands(["lib/a.dart"], text)


def test_quotes_paths_with_spaces():
    cmds = gate_check_commands(["lib/a b.dart"], _GATE_YAML)
    assert cmds == [f"{_FORMAT_CMD} 'lib/a b.dart'"]


@pytest.mark.parametrize("isolation", ["none", "worktree"])
def test_skeleton_closing_contains_gate_check_before_commit(isolation):
    cmd = f"{_FORMAT_CMD} lib/a.dart"
    with_gate = _skeleton(isolation=isolation, gate_checks=[cmd])
    without = _skeleton(isolation=isolation)
    assert with_gate != without  # E1：傳與不傳產物不同
    assert cmd not in without
    closing = next(l for l in with_gate.splitlines() if l.startswith("收尾："))
    assert cmd in closing
    commit_word = "ticket track commit" if isolation == "worktree" else "→ commit →"
    assert closing.index(cmd) < closing.index(commit_word)
    assert len(with_gate.splitlines()) == len(without.splitlines())  # 不新增行


def test_skeleton_unchanged_when_gate_checks_empty():
    assert _skeleton(gate_checks=[]) == _skeleton()
    assert _skeleton(isolation="worktree", gate_checks=()) == _skeleton(isolation="worktree")


def _write_gate_declaration(root: Path, text: str) -> None:
    path = root / GATE_DECLARATION_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_dispatch_cli_wires_gate_check_from_declaration(tmp_path, monkeypatch, capsys):
    root = tmp_path / "checkout"
    _write_gate_declaration(root, _GATE_YAML)
    monkeypatch.setattr(td_mod, "_CHECKOUT_ROOT", root)
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["lib/a.dart", "docs/x.md"])
    rc, out, err = _dispatch_out(_base_args(isolation="worktree"), capsys)
    assert rc == 0
    assert f"{_FORMAT_CMD} lib/a.dart" in out
    assert "docs/x.md" not in out.split("收尾：", 1)[1].split("\n", 1)[0]


def test_dispatch_cli_no_gate_check_without_declaration(tmp_path, monkeypatch, capsys):
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.setattr(td_mod, "_CHECKOUT_ROOT", root)
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["lib/a.dart"])
    rc, out, err = _dispatch_out(_base_args(isolation="worktree"), capsys)
    assert rc == 0
    assert "閘門逐檔檢查" not in out


def test_dispatch_cli_warns_on_malformed_declaration(tmp_path, monkeypatch, capsys):
    root = tmp_path / "checkout"
    _write_gate_declaration(root, "suites: [1, 2\n")
    monkeypatch.setattr(td_mod, "_CHECKOUT_ROOT", root)
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["lib/a.dart"])
    rc, out, err = _dispatch_out(_base_args(isolation="worktree"), capsys)
    assert rc == 0
    assert "WARNING" in err and GATE_DECLARATION_PATH in err
    assert "ticket track claim" in out  # 骨架照常輸出
    assert "閘門逐檔檢查" not in out


def test_real_declaration_yields_dart_format_for_dart_files():
    """本 checkout 的宣告若含 changed_files 套件，對 .dart 檔應產出命令（宣告不存在則略過）。"""
    path = _REAL_ROOT / GATE_DECLARATION_PATH
    if not path.is_file():
        pytest.skip("本 checkout 無閘門宣告")
    cmds = gate_check_commands(["lib/x.dart"], path.read_text(encoding="utf-8"))
    assert all(c.endswith(" lib/x.dart") for c in cmds)


# ============================================================================
# 3.3.0-W1-216.1：寫入派發日誌 commit 且 worktree 派發時，stderr 提示先推送
# ============================================================================


def _stub_precheck_and_commit(monkeypatch, commit_failed: bool) -> None:
    _stub_collect(monkeypatch)
    monkeypatch.setattr(
        td_mod.git_utils, "commit_ticket_md_reporting", lambda *a, **k: commit_failed
    )


def test_dispatch_worktree_commit_emits_push_hint(dispatch_ticket, monkeypatch, capsys):
    _stub_precheck_and_commit(monkeypatch, commit_failed=False)
    td_mod.execute_dispatch(_base_args(isolation="worktree"), "0.0.0")
    captured = capsys.readouterr()
    assert td_mod.DISPATCH_PUSH_HINT in captured.err
    assert td_mod.DISPATCH_PUSH_HINT not in captured.out  # 骨架 stdout 不混入


@pytest.mark.parametrize("overrides, commit_failed", [
    ({"isolation": "none"}, False),                       # 非 worktree 派發
    ({"isolation": None}, False),                         # 未指定隔離
    ({"isolation": "worktree", "dry_run": True}, False),  # 未寫入 commit
    ({"isolation": "worktree"}, True),                    # 提交失敗
])
def test_dispatch_push_hint_absent_without_worktree_commit(
    dispatch_ticket, monkeypatch, capsys, overrides, commit_failed
):
    _stub_precheck_and_commit(monkeypatch, commit_failed=commit_failed)
    td_mod.execute_dispatch(_base_args(**overrides), "0.0.0")
    assert td_mod.DISPATCH_PUSH_HINT not in capsys.readouterr().err


# --- dispatch 測試路徑缺失警告（3.9.0-W1-258） ---------------------------


def _set_acceptance(tmp_path: Path, items) -> None:
    md = tmp_path / "0.0.0-W0-DISPATCH.md"
    text = md.read_text(encoding="utf-8")
    listing = "\n".join(f"- '{i}'" for i in items)
    md.write_text(text.replace("acceptance: []", f"acceptance:\n{listing}", 1), encoding="utf-8")


def test_dispatch_warns_when_acceptance_needs_test_but_no_test_path(tmp_path, monkeypatch, capsys):
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["docs/a.md"])
    _set_acceptance(tmp_path, ["[ ] 新增測試全綠"])
    rc, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert rc == 0
    assert "無測試路徑" in err


def test_dispatch_no_test_path_warning_when_where_files_has_test(tmp_path, monkeypatch, capsys):
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["docs/a.md", "tests/test_a.py"])
    _set_acceptance(tmp_path, ["[ ] 新增測試全綠"])
    rc, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert rc == 0
    assert "無測試路徑" not in err


# --- --closing 收尾模式旗標 ---------------------------------------------------

_CLOSING_PREFIX = (
    "收尾：`ticket track set-acceptance 0.0.0-W0-DISPATCH --check <編號>` → 填 Solution"
    "（含 ### 自檢結果與 Phase 4 評估）/ Test Results → "
)
# 改前基準：未帶 --closing 時兩種收尾行（none 與 worktree，逐字）
_BASELINE_CLOSING_NONE = (
    _CLOSING_PREFIX
    + "commit → `ticket track complete 0.0.0-W0-DISPATCH --as thyme-python-developer`。"
)
_BASELINE_CLOSING_WORKTREE = (
    _CLOSING_PREFIX
    + "`ticket track commit 0.0.0-W0-DISPATCH -m \"<描述>\" --worktree <worktree 絕對路徑> -- <檔案>`"
    "（只提交產品檔；票面由主 repo CLI 寫入並自動提交，禁止複製或提交票面副本）。"
    "收尾到 ticket track commit 為止，回報 PM。"
)
_EXPECTED_CLOSING_REPORT = (
    _CLOSING_PREFIX + "commit → 收尾到 commit 為止，回報 PM，不執行 complete。"
)


def _closing_line(out: str) -> str:
    lines = [ln for ln in out.splitlines() if ln.startswith("收尾：")]
    assert len(lines) == 1
    return lines[0]


def test_dispatch_closing_report_vs_default_differs(dispatch_ticket, capsys):
    """E1：同票帶 --closing report 與不帶，stdout 不同。"""
    _, out_default, _ = _dispatch_out(_base_args(), capsys)
    _, out_report, _ = _dispatch_out(_base_args(closing="report"), capsys)

    assert out_default != out_report
    assert "ticket track complete" not in out_report
    assert "收尾到 commit 為止，回報 PM，不執行 complete" in out_report
    assert "ticket track complete" in out_default


def test_dispatch_closing_report_line_matches_expected(dispatch_ticket, capsys):
    _, out_report, _ = _dispatch_out(_base_args(closing="report"), capsys)
    assert _closing_line(out_report) == _EXPECTED_CLOSING_REPORT


@pytest.mark.parametrize("isolation, expected", [
    (None, _BASELINE_CLOSING_NONE),
    ("none", _BASELINE_CLOSING_NONE),
    ("worktree", _BASELINE_CLOSING_WORKTREE),
])
def test_dispatch_without_closing_keeps_baseline_closing_line(
    dispatch_ticket, capsys, isolation, expected,
):
    _, out, _ = _dispatch_out(_base_args(isolation=isolation), capsys)
    assert _closing_line(out) == expected


def test_dispatch_closing_complete_equals_unspecified(dispatch_ticket, capsys):
    _, out_default, _ = _dispatch_out(_base_args(), capsys)
    _, out_complete, _ = _dispatch_out(_base_args(closing="complete"), capsys)
    assert out_complete == out_default
    assert _closing_line(out_complete) == _BASELINE_CLOSING_NONE


def test_dispatch_closing_report_with_isolation_none_uses_report_line(dispatch_ticket, capsys):
    _, out, _ = _dispatch_out(_base_args(closing="report", isolation="none"), capsys)
    assert _closing_line(out) == _EXPECTED_CLOSING_REPORT


def test_dispatch_closing_report_with_worktree_equals_worktree_only(dispatch_ticket, capsys):
    _, out_wt, _ = _dispatch_out(_base_args(isolation="worktree"), capsys)
    _, out_both, _ = _dispatch_out(_base_args(isolation="worktree", closing="report"), capsys)
    assert out_both == out_wt
    assert _closing_line(out_both) == _BASELINE_CLOSING_WORKTREE


def test_dispatch_closing_complete_with_worktree_rejected(dispatch_ticket, tmp_path, capsys):
    """E2：拒絕組合結束碼 1、stderr 說明、無骨架輸出、票檔位元組不變。"""
    md_path = tmp_path / f"{dispatch_ticket}.md"
    before = md_path.read_bytes()

    rc, out, err = _dispatch_out(_base_args(closing="complete", isolation="worktree"), capsys)

    assert rc == 1
    assert "不能併用" in err
    assert "ticket track claim" not in out
    assert md_path.read_bytes() == before


def test_dispatch_closing_complete_with_isolation_none_accepted(dispatch_ticket, capsys):
    rc, _, _ = _dispatch_out(_base_args(closing="complete", isolation="none"), capsys)
    assert rc == 0


def test_dispatch_closing_complete_worktree_rejected_in_dry_run(dispatch_ticket, capsys):
    rc, out, err = _dispatch_out(
        _base_args(closing="complete", isolation="worktree", dry_run=True), capsys,
    )
    assert rc == 1
    assert "不能併用" in err
    assert out == ""


def test_dispatch_review_ignores_closing_report(dispatch_ticket, capsys):
    _, out_plain, _ = _dispatch_out(_base_args(kind="review"), capsys)
    _, out_report, _ = _dispatch_out(_base_args(kind="review", closing="report"), capsys)
    assert out_report == out_plain


def test_dispatch_review_with_closing_complete_worktree_not_rejected(dispatch_ticket, capsys):
    rc, _, _ = _dispatch_out(
        _base_args(kind="review", closing="complete", isolation="worktree"), capsys,
    )
    assert rc == 0


def test_build_skeleton_closing_defaults_to_complete():
    from ticket_system.lib.dispatch_skeleton import build_skeleton

    out = build_skeleton(kind="normal", ticket_id="T-1", task_summary="x", agent_name="a")
    assert "ticket track complete T-1 --as a" in out


def test_dispatch_closing_flag_parses_with_default_none():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd")
    td_mod.register_dispatch_command(sub)
    base = ["dispatch", "T-1"]
    assert parser.parse_args(base).closing is None
    assert parser.parse_args(base + ["--closing", "report"]).closing == "report"
    with pytest.raises(SystemExit):
        parser.parse_args(base + ["--closing", "bogus"])


# --- 派發骨架指示句依票面有無 Context Bundle 改寫 ------------------------------

from ticket_system.lib.dispatch_skeleton import DRY_RUN_WATERMARK  # noqa: E402

_WITH_CB_LINE = "依 Context Bundle 執行流程。"
_WITHOUT_CB_LINE = (
    "依票面 what、how.strategy 與 acceptance 執行流程；"
    "認領後票面若出現 Context Bundle，作為補充資料閱讀。"
)


def _make_cb_ticket(tmp_path: Path, monkeypatch, cb_section):
    """以建票端函式 create_ticket_body 產生 body（IMP 模板本身無 Context Bundle）。

    cb_section：None 不加章節；字串則附加 `## Context Bundle` 章節與該內容。
    """
    from ticket_system.lib.ticket_builder import create_ticket_body

    tid = _make_dispatch_ticket(tmp_path, monkeypatch)
    md_path = tmp_path / f"{tid}.md"
    fm_text = md_path.read_text(encoding="utf-8").split("\n---\n", 1)[0] + "\n---\n\n"
    body = create_ticket_body("測試任務", "thyme-python-developer", "IMP")
    if cb_section is not None:
        body = f"{body}\n\n## Context Bundle\n\n{cb_section}\n"
    md_path.write_text(fm_text + body, encoding="utf-8")
    return tid


@pytest.fixture
def no_precheck(monkeypatch):
    _stub_collect(monkeypatch)


def test_dispatch_instruction_line_follows_context_bundle_presence(tmp_path, monkeypatch, capsys, no_precheck):
    """E1：缺章節 / 章節全空白 / 章節有內容三種真實票形態。"""
    _make_cb_ticket(tmp_path, monkeypatch, None)
    _, out_missing, _ = _dispatch_out(_base_args(), capsys)
    _make_cb_ticket(tmp_path, monkeypatch, "   \n\n")
    _, out_blank, _ = _dispatch_out(_base_args(), capsys)
    _make_cb_ticket(tmp_path, monkeypatch, "裁決：採方案 A。")
    _, out_present, _ = _dispatch_out(_base_args(), capsys)

    assert _WITH_CB_LINE in out_present.split("\n")
    assert _WITHOUT_CB_LINE not in out_present.split("\n")
    assert _WITHOUT_CB_LINE in out_missing.split("\n")
    assert _WITH_CB_LINE not in out_missing.split("\n")
    assert _WITHOUT_CB_LINE in out_blank.split("\n")
    assert _WITH_CB_LINE not in out_blank.split("\n")

    # 整份骨架只有指示句這一行不同（行數相同）
    for out_without in (out_missing, out_blank):
        a, b = out_present.split("\n"), out_without.split("\n")
        assert len(a) == len(b)
        diff = [(x, y) for x, y in zip(a, b) if x != y]
        assert diff == [(_WITH_CB_LINE, _WITHOUT_CB_LINE)]


def test_dispatch_dry_run_matches_real_dispatch_without_context_bundle(tmp_path, monkeypatch, capsys, no_precheck):
    _make_cb_ticket(tmp_path, monkeypatch, None)
    _, out_dry, _ = _dispatch_out(_base_args(dry_run=True), capsys)
    _, out_real, _ = _dispatch_out(_base_args(), capsys)

    assert out_dry.startswith(f"{DRY_RUN_WATERMARK}\n")
    assert out_dry[len(DRY_RUN_WATERMARK) + 1:] == out_real
    assert _WITHOUT_CB_LINE in out_dry.split("\n")


def test_dispatch_context_bundle_presence_does_not_change_stderr_or_exit_code(tmp_path, monkeypatch, capsys, no_precheck):
    _make_cb_ticket(tmp_path, monkeypatch, None)
    rc_without, _, err_without = _dispatch_out(_base_args(), capsys)
    _make_cb_ticket(tmp_path, monkeypatch, "裁決：採方案 A。")
    rc_with, _, err_with = _dispatch_out(_base_args(), capsys)

    assert rc_without == rc_with
    assert err_without == err_with


def test_dispatch_instruction_still_holds_after_claim_extracts_context_bundle(monkeypatch, capsys, no_precheck):
    """派發時沒有 Context Bundle、認領後由 source_ticket 自動抽取的票：指示句不得斷言沒有。

    票寫在隔離根目錄的正式路徑，dispatch 與 claim 都走真實讀寫，只替換 git 提交。
    """
    from ticket_system.commands import lifecycle as lifecycle_mod
    from ticket_system.lib.paths import get_ticket_path

    monkeypatch.setattr(
        lifecycle_mod, "_commit_lifecycle_write", lambda label, version, tid, rc: rc
    )
    source_id, target_id = "0.0.0-W0-001", "0.0.0-W0-002"
    source_path = get_ticket_path("0.0.0", source_id)
    target_path = get_ticket_path("0.0.0", target_id)
    source_path.parent.mkdir(parents=True, exist_ok=True)
    _write_ticket_md(source_path, source_id)
    source_path.write_text(
        source_path.read_text(encoding="utf-8").replace(
            "status: in_progress\n", "status: completed\nwhat: 來源票的 what\nwhy: 來源票的 why\n", 1
        ),
        encoding="utf-8",
    )
    _write_ticket_md(target_path, target_id)
    target_path.write_text(
        target_path.read_text(encoding="utf-8").replace(
            "status: in_progress\nassigned: true\n",
            f"status: pending\nassigned: false\nsource_ticket: {source_id}\n",
            1,
        ),
        encoding="utf-8",
    )

    rc, out, _ = _dispatch_out(_base_args(ticket_id=target_id), capsys)
    assert rc == 0
    assert "## Context Bundle" not in target_path.read_text(encoding="utf-8")

    claim_args = argparse.Namespace(ticket_id=target_id, as_agent="thyme-python-developer")
    assert lifecycle_mod.execute_claim(claim_args, "0.0.0") == 0
    claimed = target_path.read_text(encoding="utf-8")
    assert "## Context Bundle" in claimed
    assert "來源票的 what" in claimed

    assert _WITHOUT_CB_LINE in out.split("\n")
    assert "沒有 Context Bundle" not in out


def test_build_skeleton_default_keeps_context_bundle_instruction():
    from ticket_system.lib.dispatch_skeleton import build_skeleton

    default = build_skeleton(kind="normal", ticket_id="T-1", task_summary="x", agent_name="a")
    explicit = build_skeleton(
        kind="normal", ticket_id="T-1", task_summary="x", agent_name="a", has_context_bundle=True
    )
    assert default == explicit
    assert default.split("\n")[5] == _WITH_CB_LINE


def test_build_skeleton_review_ignores_has_context_bundle():
    from ticket_system.lib.dispatch_skeleton import build_skeleton

    base = dict(kind="review", ticket_id="T-1", task_summary="x")
    assert build_skeleton(**base) == build_skeleton(**base, has_context_bundle=False)


# --- dispatch 在 stderr 轉述前置檢查的 FAIL、WARN 項 ---------------------------

_TID = "0.0.0-W0-DISPATCH"


def test_dispatch_relays_fail_and_warn_items_to_stderr(dispatch_ticket, monkeypatch, capsys):
    """E2：readiness 的 fail、warn 各 1 項，stderr 整行逐字比對（含 details 前 3 項）。"""
    _stub_commit_ok(monkeypatch)
    _stub_collect(
        monkeypatch,
        readiness=[
            _item("warn", "W標籤", "W訊息", ["a", "b", "c", "d"]),
            _item("fail", "F標籤", "F訊息"),
        ],
    )
    rc, _, err = _dispatch_out(_base_args(isolation="none"), capsys)

    assert rc == 0
    assert err.split("\n") == [
        f"[派發前檢查] {_TID}：FAIL 1、WARN 1（完整輸出：ticket track dispatch-readiness {_TID}）",
        "  [FAIL] F標籤：F訊息",
        "  [WARN] W標籤：W訊息（a、b、c）",
        "",
    ]


def test_dispatch_relay_lists_validate_command_when_validate_has_items(dispatch_ticket, monkeypatch, capsys):
    _stub_commit_ok(monkeypatch)
    _stub_collect(monkeypatch, readiness=[_item("warn", "R", "r")], validate=[_item("fail", "V", "v")])
    _, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert err.split("\n") == [
        f"[派發前檢查] {_TID}：FAIL 1、WARN 1"
        f"（完整輸出：ticket track dispatch-readiness {_TID}、ticket track dispatch-validate {_TID}）",
        "  [FAIL] V：v",
        "  [WARN] R：r",
        "",
    ]


def test_dispatch_relay_lists_only_validate_command_when_only_validate_has_items(dispatch_ticket, monkeypatch, capsys):
    _stub_commit_ok(monkeypatch)
    _stub_collect(monkeypatch, validate=[_item("warn", "V", "v")])
    _, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert err.split("\n") == [
        f"[派發前檢查] {_TID}：FAIL 0、WARN 1（完整輸出：ticket track dispatch-validate {_TID}）",
        "  [WARN] V：v",
        "",
    ]


def test_dispatch_no_relay_when_no_fail_or_warn(dispatch_ticket, monkeypatch, capsys):
    """對照：只有 pass、info 項時 stderr 不含轉述。"""
    _stub_collect(monkeypatch, readiness=[_item("pass", "P標籤")], validate=[_item("info", "I標籤")])
    _, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert "[派發前檢查]" not in err


def test_dispatch_relay_omits_info_and_pass_labels(dispatch_ticket, monkeypatch, capsys):
    _stub_collect(
        monkeypatch,
        readiness=[_item("info", "資訊標籤"), _item("pass", "通過標籤"), _item("warn", "警告標籤")],
    )
    _, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert "警告標籤" in err
    assert "資訊標籤" not in err
    assert "通過標籤" not in err


def test_dispatch_no_test_path_text_appears_once_in_stderr(tmp_path, monkeypatch, capsys):
    """檢查 4 命中：真實 collect 結果轉述，「無測試路徑」只出現 1 次。"""
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["docs/a.md"])
    _set_acceptance(tmp_path, ["[ ] 新增測試全綠"])
    _, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    assert err.count("無測試路徑") == 1


def test_dispatch_stdout_and_exit_code_unchanged_by_relayed_items(dispatch_ticket, monkeypatch, capsys):
    _stub_collect(monkeypatch, readiness=[_item("fail", "F", "f")])
    rc_fail, out_fail, _ = _dispatch_out(_base_args(isolation="none"), capsys)
    _stub_collect(monkeypatch)
    rc_clean, out_clean, _ = _dispatch_out(_base_args(isolation="none"), capsys)

    assert out_fail == out_clean
    assert rc_fail == rc_clean


def test_dispatch_log_records_exit_codes_from_collected_items(dispatch_ticket, tmp_path, monkeypatch):
    _stub_collect(monkeypatch, readiness=[_item("fail")], validate=[_item("warn")])
    assert td_mod.execute_dispatch(_base_args(note=None, commit_policy="none"), "0.0.0") == 0
    content = (tmp_path / f"{dispatch_ticket}.md").read_text(encoding="utf-8")
    assert "readiness=2 validate=1" in content


def test_dispatch_dry_run_has_no_relay_and_skips_collect(dispatch_ticket, monkeypatch, capsys):
    calls = _stub_collect(monkeypatch, readiness=[_item("fail")])
    _, _, err = _dispatch_out(_base_args(isolation="none", dry_run=True), capsys)
    assert calls == []
    assert "[派發前檢查]" not in err


def _set_raw_acceptance_yaml(tmp_path: Path, yaml_lines: str) -> None:
    md = tmp_path / "0.0.0-W0-DISPATCH.md"
    text = md.read_text(encoding="utf-8")
    md.write_text(text.replace("acceptance: []", f"acceptance:\n{yaml_lines}", 1), encoding="utf-8")


def test_dispatch_relays_when_acceptance_item_is_dict(tmp_path, monkeypatch, capsys):
    """YAML 未加引號的 `- 測試: ...` 解析為 dict，命中檢查 4 後 details 含非字串元素，不得崩潰。"""
    _stub_commit_ok(monkeypatch)
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["docs/a.md"])
    _set_raw_acceptance_yaml(tmp_path, "- 測試: 新增案例並全綠")
    rc, out, err = _dispatch_out(_base_args(isolation="none"), capsys)

    assert rc == 0
    assert "ticket track claim" in out
    ticket = td_mod.load_ticket("0.0.0", _TID)
    status, _, message = tdr_mod.check_acceptance_writeset_consistency(
        ticket["acceptance"], ["docs/a.md"]
    )
    assert status == "warn"
    assert err.rstrip("\n").split("\n") == [
        f"[派發前檢查] {_TID}：FAIL 0、WARN 1（完整輸出：ticket track dispatch-readiness {_TID}）",
        f"  [WARN] 檢查 4 acceptance 與寫入集一致性（啟發式）：{message}（{{'測試': '新增案例並全綠'}}）",
    ]


def test_dispatch_relay_collapses_newlines_in_message_and_details(dispatch_ticket, monkeypatch, capsys):
    _stub_commit_ok(monkeypatch)
    _stub_collect(
        monkeypatch,
        readiness=[
            _item("fail", "F", "第一行\n  [FAIL] 假項目"),
            _item("warn", "W", "w", ["x\ny", "z"]),
        ],
    )
    _, _, err = _dispatch_out(_base_args(isolation="none"), capsys)
    lines = err.rstrip("\n").split("\n")
    assert len(lines) == 1 + 2
    assert lines[1] == "  [FAIL] F：第一行   [FAIL] 假項目"
    assert lines[2] == "  [WARN] W：w（x y、z）"


def test_dispatch_real_precheck_does_not_pollute_stdout(tmp_path, monkeypatch, capsys):
    """以真正的 collect 函式跑非 dry-run dispatch，stdout 與替身回傳空清單時逐字相同。"""
    _stub_commit_ok(monkeypatch)
    _make_dispatch_ticket(tmp_path, monkeypatch, where_files=["docs/a.md"])
    _set_acceptance(tmp_path, ["[ ] 新增測試全綠"])
    rc_real, out_real, err_real = _dispatch_out(_base_args(isolation="none"), capsys)
    assert "[派發前檢查]" in err_real  # fixture 命中 warn，轉述存在

    _stub_collect(monkeypatch)
    rc_stub, out_stub, _ = _dispatch_out(_base_args(isolation="none"), capsys)
    assert rc_real == rc_stub == 0
    assert out_real == out_stub


# ---------------------------------------------------------------------------
# 備妥狀態提示：真正的 git repo 與 CLI 進入點，標記以 mark-prepared 產生
# ---------------------------------------------------------------------------

PREPARED_ID = "9.9.9-W1-001"
DEPENDENCY_ID = "9.9.9-W1-002"
NONE_HINT = "[WARNING] 本票已選入但未標記備妥；核對後以 ticket track mark-prepared 標記。不阻擋派發"


class _PreparedRepo:
    """一張待派發的票與它所在的 repo。"""

    def __init__(self, root: Path, logs_dir: Path, capsys):
        self.root = root
        self.decision_log = logs_dir / "cli-prepared-decisions.jsonl"
        self._capsys = capsys

    def git(self, *args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def commit_file(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fixture")

    def ticket_file(self, ticket_id: str = PREPARED_ID) -> Path:
        return self.root / f"docs/work-logs/v9/v9.9/v9.9.9/tickets/{ticket_id}.md"

    def write_ticket(self, ticket_id: str = PREPARED_ID, files=("lib/a.py",), **overrides) -> None:
        frontmatter = {
            "id": ticket_id, "title": "T", "type": "IMP", "status": "pending",
            "version": "9.9.9", "wave": 1, "priority": "P2", "what": "新增 X",
            "where": {"layer": "x", "files": list(files)}, "how": {"strategy": "照做"},
            "acceptance": ["[ ] 條件一"], "blockedBy": [], "scope_blocker": "契約",
        }
        frontmatter.update(overrides)
        dumped = yaml.dump(frontmatter, allow_unicode=True, sort_keys=False)
        body = "# Execution Log\n\n## Problem Analysis\n\n### 問題根因\n\n---\n\n## Solution\n"
        relative = self.ticket_file(ticket_id).relative_to(self.root)
        self.commit_file(str(relative), f"---\n{dumped}---\n\n{body}")

    def replace_in_ticket(self, old: str, new: str) -> None:
        text = self.ticket_file().read_text(encoding="utf-8")
        assert text.count(old) == 1
        self.ticket_file().write_text(text.replace(old, new), encoding="utf-8")

    def mark(self, *extra_lines: str) -> str:
        """標記備妥，回傳基準 commit。"""
        base = self.git("rev-parse", "HEAD")
        record = [*(f"{item}｜通過｜讀碼" for item in CHECK_ITEM_IDS), "錨點｜lib/a.py｜def alpha", *extra_lines]
        rc, _, err = self.track(
            "mark-prepared", PREPARED_ID, "--as", "reviewer", "--at-commit", base, "--record", "\n".join(record)
        )
        assert rc == 0, err
        self.decision_log.unlink()
        return base

    def track(self, *args: str):
        parser = argparse.ArgumentParser()
        track_mod.register(parser.add_subparsers())
        self._capsys.readouterr()
        rc = track_mod.execute(parser.parse_args(["track", *args]))
        captured = self._capsys.readouterr()
        return rc, captured.out, captured.err

    def dispatch(self, *args: str):
        return self.track("dispatch", PREPARED_ID, "--as", "dev", "--isolation", "none", *args)

    def log_entries(self) -> list:
        """派發日誌各筆的前置檢查欄位（結束碼的值不在本組測試範圍，代換為 N）。"""
        text = self.ticket_file().read_text(encoding="utf-8")
        return [
            re.sub(r"=\d", "=N", entry)
            for entry in re.findall(r"^- \[[^\]]+\] (?:.*｜)?(readiness=.*)$", text, re.MULTILINE)
        ]

    def decisions(self) -> list:
        if not self.decision_log.exists():
            return []
        return [json.loads(line) for line in self.decision_log.read_text(encoding="utf-8").splitlines()]


def _prepared_lines(err: str) -> list:
    return [line for line in err.splitlines() if "備妥" in line]


@pytest.fixture
def prepared_repo(tmp_path, monkeypatch, capsys):
    root, logs_dir = tmp_path / "repo", tmp_path / "logs"
    root.mkdir()
    repo = _PreparedRepo(root, logs_dir, capsys)
    repo.git("init", "-q")
    repo.git("config", "user.name", "t")
    repo.git("config", "user.email", "t@example.com")
    (root / "CLAUDE.md").write_text("# x\n", encoding="utf-8")
    (root / ".gitignore").write_text("*.lock\n", encoding="utf-8")
    repo.commit_file("lib/a.py", "def alpha():\n    return 1\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setenv("HOOK_LOGS_DIR", str(logs_dir))
    monkeypatch.chdir(root)
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    yield repo
    reset_project_root_cache()
    reset_ticket_state_root_cache()


def _state_ok(repo):
    repo.write_ticket()
    repo.mark()


def _state_changed(repo):
    _state_ok(repo)
    repo.commit_file("lib/a.py", "def alpha():\n    return 2\n")


def _outdated_fingerprint(repo):
    repo.write_ticket()
    base = repo.mark()
    repo.replace_in_ticket("what: 新增 X", "what: 改過的目標")
    return base


def _outdated_anchor(repo):
    repo.write_ticket()
    base = repo.mark()
    repo.commit_file("lib/a.py", "def renamed():\n    return 1\n")
    return base


def _outdated_new_path(repo):
    repo.write_ticket(files=("lib/a.py", "lib/new.py"))
    base = repo.mark("新建｜lib/new.py")
    repo.commit_file("lib/new.py", "x = 1\n")
    return base


def _outdated_dependency(repo):
    repo.write_ticket(DEPENDENCY_ID, status="completed", completed_at="2099-01-01T00:00:00")
    repo.write_ticket(blockedBy=[DEPENDENCY_ID])
    return repo.mark()


def _state_invalid(repo):
    repo.write_ticket(prepared_commit="abc")


def _state_unknown(repo):
    repo.write_ticket()
    base = repo.mark()
    repo.replace_in_ticket(f"prepared_commit: {base}", f"prepared_commit: {'f' * 40}")


@pytest.mark.parametrize("arrange, reason", [
    (_outdated_fingerprint, "fingerprint"),
    (_outdated_anchor, "anchor"),
    (_outdated_new_path, "new_path_exists"),
    (_outdated_dependency, "dependency"),
])
def test_dispatch_hints_outdated_with_reason_and_base(prepared_repo, arrange, reason):
    base = arrange(prepared_repo)
    rc, _, err = prepared_repo.dispatch()
    assert rc == 0
    assert _prepared_lines(err) == [
        f"[WARNING] 備妥核對已過期（{OUTDATED_REASON_TEXT[reason]}；基準 {base[:7]}）；"
        "重新核對後以 ticket track mark-prepared 重標。不阻擋派發"
    ]
    assert prepared_repo.log_entries() == ["readiness=N validate=N prepared=outdated"]
    assert [(d["code"], d["reason"]) for d in prepared_repo.decisions()] == [("outdated", reason)]


@pytest.mark.parametrize("arrange, code, hints", [
    (_state_ok, "ok", []),
    (_state_changed, "changed", []),
    (_PreparedRepo.write_ticket, "none", [NONE_HINT]),
    (_state_invalid, "invalid", [
        "[WARNING] 備妥欄位格式錯誤（prepared_commit 不是 40 位十六進位）；"
        "請以 ticket track mark-prepared 重標。不阻擋派發"
    ]),
    (_state_unknown, "unknown", ["[WARNING] 備妥狀態無法判定（基準 commit 不存在）。不阻擋派發"]),
])
def test_dispatch_hint_and_log_entry_per_state(prepared_repo, arrange, code, hints):
    arrange(prepared_repo)
    rc, _, err = prepared_repo.dispatch()
    assert rc == 0
    assert _prepared_lines(err) == hints
    assert prepared_repo.log_entries() == [f"readiness=N validate=N prepared={code}"]


def _directory_declared(repo):
    repo.write_ticket(files=("lib/",))


@pytest.mark.parametrize("arrange, expected_rc", [
    (_state_ok, 0),
    (_state_changed, 0),
    (_outdated_fingerprint, 0),
    (_PreparedRepo.write_ticket, 0),
    (_state_invalid, 0),
    (_state_unknown, 0),
    (_directory_declared, 1),
])
def test_dispatch_prepared_check_adds_only_the_hint(prepared_repo, monkeypatch, arrange, expected_rc):
    """對照組不判定備妥；結束碼、stdout 與其餘 stderr 逐字相同。"""
    arrange(prepared_repo)
    with monkeypatch.context() as patch:
        patch.setattr(td_mod, "_evaluate_prepared", lambda ticket: None)
        rc_without, out_without, err_without = prepared_repo.dispatch()
    rc, out, err = prepared_repo.dispatch()
    assert rc == rc_without == expected_rc
    assert out == out_without
    assert [line for line in err.splitlines() if "備妥" not in line] == err_without.splitlines()
    if expected_rc:
        assert prepared_repo.log_entries() == []
        assert prepared_repo.decisions() == []
        return
    first, second = prepared_repo.log_entries()
    assert first == "readiness=N validate=N"
    assert second.startswith(first + " prepared=")


def test_dispatch_marking_changes_only_stderr(prepared_repo):
    """同一張已選入的票，標記前後各派發一次。"""
    prepared_repo.write_ticket()
    rc_before, out_before, err_before = prepared_repo.dispatch("--dry-run")
    prepared_repo.mark()
    rc_after, out_after, err_after = prepared_repo.dispatch("--dry-run")
    assert rc_before == rc_after == 0
    assert out_before == out_after
    assert (err_before, err_after) == (NONE_HINT + "\n", "")


@pytest.mark.parametrize("overrides", [
    {"scope_blocker": None},
    {"scope_blocker": ""},
    {"type": "ANA"},
    {"status": "in_progress"},
], ids=["unselected", "empty_blocker", "ana", "in_progress"])
def test_dispatch_out_of_scope_ticket_is_untouched(prepared_repo, overrides):
    prepared_repo.write_ticket(**overrides)
    rc, _, err = prepared_repo.dispatch()
    assert rc == 0
    assert "prepared" not in err and "備妥" not in err
    assert prepared_repo.log_entries() == ["readiness=N validate=N"]
    assert prepared_repo.decisions() == []


def test_dispatch_marked_ticket_without_scope_blocker_is_in_scope(prepared_repo):
    prepared_repo.write_ticket(scope_blocker=None)
    prepared_repo.mark()
    prepared_repo.replace_in_ticket("what: 新增 X", "what: 改過的目標")
    _, _, err = prepared_repo.dispatch()
    assert "已過期" in err
    assert prepared_repo.log_entries() == ["readiness=N validate=N prepared=outdated"]


def test_dispatch_null_prepared_commit_is_in_scope(prepared_repo):
    """鍵存在而值為空是寫壞的標記，不是沒標記過。"""
    prepared_repo.write_ticket(scope_blocker=None, prepared_commit=None)
    prepared_repo.dispatch()
    assert prepared_repo.log_entries() == ["readiness=N validate=N prepared=invalid"]


def test_dispatch_review_kind_also_hints(prepared_repo):
    prepared_repo.write_ticket()
    _, _, err = prepared_repo.dispatch("--kind", "review")
    assert _prepared_lines(err) == [NONE_HINT]


def test_dispatch_dry_run_hints_without_writing(prepared_repo):
    _outdated_fingerprint(prepared_repo)
    before = prepared_repo.ticket_file().read_bytes()
    rc, _, err = prepared_repo.dispatch("--dry-run")
    assert rc == 0
    assert "已過期" in err
    assert prepared_repo.ticket_file().read_bytes() == before
    assert prepared_repo.decisions() == []


def test_dispatch_does_not_outdate_its_own_ticket(prepared_repo):
    """派發日誌與固定子節寫進同一個章節，不得影響核對紀錄的指紋。"""
    _state_ok(prepared_repo)
    prepared_repo.dispatch("--note", "第一次")
    prepared_repo.dispatch("--note", "第二次")
    assert prepared_repo.log_entries() == ["readiness=N validate=N prepared=ok"] * 2


@pytest.mark.parametrize("error_type", [RuntimeError, TypeError])
def test_dispatch_survives_evaluation_error(prepared_repo, monkeypatch, error_type):
    prepared_repo.write_ticket()

    def _raise(*_args, **_kwargs):
        raise error_type("壞掉")

    monkeypatch.setattr(td_mod, "evaluate_prepared_state", _raise)
    rc, out, err = prepared_repo.dispatch()
    assert rc == 0
    assert PREPARED_ID in out
    assert _prepared_lines(err) == [f"[WARNING] 備妥狀態無法判定（{error_type.__name__}）。不阻擋派發"]
    assert prepared_repo.log_entries() == ["readiness=N validate=N prepared=unknown"]


def test_dispatch_evaluates_once_and_keeps_hint_on_one_line(prepared_repo, monkeypatch):
    prepared_repo.write_ticket()
    calls = []

    def _multiline(ticket, repo_root):
        calls.append((ticket["id"], repo_root))
        return PreparedState("unknown", "第一行\n第二行")

    monkeypatch.setattr(td_mod, "evaluate_prepared_state", _multiline)
    _, _, err = prepared_repo.dispatch()
    assert calls == [(PREPARED_ID, prepared_repo.root)]
    assert _prepared_lines(err) == ["[WARNING] 備妥狀態無法判定（第一行 第二行）。不阻擋派發"]


@pytest.mark.parametrize("extra, first_skeleton_line", [
    ([], "Ticket: "),
    (["--dry-run"], td_mod.DRY_RUN_WATERMARK),
])
def test_dispatch_prepared_hint_sits_between_warnings_and_skeleton(
    prepared_repo, monkeypatch, extra, first_skeleton_line
):
    """stderr 併入 stdout，才看得到兩者之間的先後。"""
    prepared_repo.write_ticket()
    monkeypatch.setattr(sys, "stderr", sys.stdout)
    _, out, _ = prepared_repo.track("dispatch", PREPARED_ID, "--as", "dev", *extra)
    lines = out.splitlines()
    hint = lines.index(NONE_HINT)
    assert any("未帶 --isolation" in line for line in lines[:hint])
    assert lines[hint + 1].startswith(first_skeleton_line)


def test_dispatch_records_one_decision(prepared_repo):
    prepared_repo.write_ticket()
    prepared_repo.dispatch()
    (decision,) = prepared_repo.decisions()
    assert datetime.fromisoformat(decision.pop("timestamp"))
    assert decision == {"ticket_id": PREPARED_ID, "command": "dispatch", "code": "none", "reason": ""}


def test_dispatch_decision_log_failure_only_warns(prepared_repo, monkeypatch, tmp_path):
    prepared_repo.write_ticket()
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("", encoding="utf-8")
    monkeypatch.setenv("HOOK_LOGS_DIR", str(blocker))
    rc, _, err = prepared_repo.dispatch()
    assert rc == 0
    assert "判定紀錄寫入失敗" in err
    assert NONE_HINT in err


def test_dispatch_blocked_ticket_writes_nothing_without_hint(prepared_repo):
    _directory_declared(prepared_repo)
    before = prepared_repo.ticket_file().read_bytes()
    rc, out, err = prepared_repo.dispatch()
    assert rc == 1
    assert "[BLOCKED]" in out
    assert _prepared_lines(err) == []
    assert prepared_repo.ticket_file().read_bytes() == before
    assert prepared_repo.decisions() == []
    assert _prepared_lines(prepared_repo.dispatch("--dry-run")[2]) == []


def test_dispatch_hints_from_linked_worktree(prepared_repo, tmp_path, monkeypatch):
    """linked worktree 停在標記當下；過期只存在於主 checkout 的 HEAD。"""
    prepared_repo.write_ticket()
    prepared_repo.mark()
    linked = tmp_path / "linked"
    prepared_repo.git("worktree", "add", "-q", "--detach", str(linked), "HEAD")
    prepared_repo.commit_file("lib/a.py", "def renamed():\n    return 1\n")
    monkeypatch.chdir(linked)
    # 隔離旗標會讓兩種根解析到同一處，測不到 linked worktree 的解析
    monkeypatch.delenv("TICKET_SYSTEM_TEST_ISOLATION")
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    rc, _, err = prepared_repo.dispatch()
    assert rc == 0
    assert "錨點消失" in err
    assert prepared_repo.log_entries() == ["readiness=N validate=N prepared=outdated"]


# ---------------------------------------------------------------------------
# 派發指名者接手進行中的票（claim --as）
# ---------------------------------------------------------------------------

DEFAULT_WHO = "basil-hook-architect"
NAMED = "thyme-python-developer"
OTHER = "parsley-flutter-developer"
TAKEOVER_HINT = "需由 PM 以 ticket track dispatch <id> --as <代理人> 指名，或執行 set-who"


def _write_claimed_ticket(repo, **overrides) -> None:
    fields = {"status": "in_progress", "who": {"current": DEFAULT_WHO, "history": {}}}
    fields.update(overrides)
    repo.write_ticket(**fields)
    repo.replace_in_ticket(
        "## Solution\n", "## Solution\n\n完成。\n\n### 自檢結果\n\n通過。\n\nPhase 4 審查豁免：單行修正且無邏輯分支：測試 fixture\n\n---\n\n## Test Results\n\npytest 1 passed\n"
    )


def _who(repo) -> dict:
    return yaml.safe_load(repo.ticket_file().read_text(encoding="utf-8").split("---\n")[1])["who"]


def _dispatch_to(repo, agent, *args: str) -> None:
    rc, _, err = repo.track("dispatch", PREPARED_ID, "--as", agent, "--isolation", "none", *args)
    assert rc == 0, err


def test_dispatch_log_records_target_before_readiness(prepared_repo):
    _write_claimed_ticket(prepared_repo)
    _dispatch_to(prepared_repo, NAMED, "--note", "說明")
    text = prepared_repo.ticket_file().read_text(encoding="utf-8")
    assert re.search(rf"^- \[[^\]]+\] 說明｜對象={NAMED}｜readiness=", text, re.MULTILINE)


def test_dispatch_log_without_as_has_no_target(prepared_repo):
    _write_claimed_ticket(prepared_repo)
    rc, _, err = prepared_repo.track("dispatch", PREPARED_ID, "--isolation", "none")
    assert rc == 0, err
    assert "對象=" not in prepared_repo.ticket_file().read_text(encoding="utf-8")
    assert prepared_repo.log_entries()


@pytest.mark.parametrize("original", [DEFAULT_WHO, "rosemary-project-manager"])
def test_named_agent_takes_over_then_passes_identity_guard(prepared_repo, original):
    _write_claimed_ticket(prepared_repo, who={"current": original, "history": {}})
    _dispatch_to(prepared_repo, NAMED)

    rc, out, err = prepared_repo.track("claim", PREPARED_ID, "--as", NAMED)

    assert rc == 0, out + err
    assert f"[OK] {PREPARED_ID} 已由 {NAMED} 接手（派發紀錄指名）" in out
    who = _who(prepared_repo)
    assert who["current"] == NAMED
    assert original in who["history"].values()

    rc, out, err = prepared_repo.track("check-acceptance", PREPARED_ID, "--all", "--as", NAMED)
    assert rc == 0, out + err
    rc, out, err = prepared_repo.track("complete", PREPARED_ID, "--as", NAMED)
    assert rc == 0, out + err


def test_takeover_keeps_status_and_started_at(prepared_repo):
    _write_claimed_ticket(prepared_repo, started_at="2026-01-01T00:00:00", tdd_phase="phase1")
    _dispatch_to(prepared_repo, NAMED)

    assert prepared_repo.track("claim", PREPARED_ID, "--as", NAMED)[0] == 0

    text = prepared_repo.ticket_file().read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(text.split("---\n")[1])
    assert frontmatter["status"] == "in_progress"
    assert str(frontmatter["started_at"]).startswith("2026-01-01")
    assert frontmatter["tdd_phase"] == "phase1"


@pytest.mark.parametrize(
    "dispatched, claimant",
    [
        ((NAMED,), OTHER),
        ((NAMED, OTHER), NAMED),
        ((), NAMED),
        ((NAMED,), None),
    ],
    ids=["unnamed", "renamed", "no-log", "bare-claim"],
)
def test_claim_in_progress_rejected_and_who_unchanged(prepared_repo, dispatched, claimant):
    _write_claimed_ticket(prepared_repo)
    for agent in dispatched:
        _dispatch_to(prepared_repo, agent)

    args = ["claim", PREPARED_ID, *(("--as", claimant) if claimant else ())]
    rc, out, _ = prepared_repo.track(*args)

    assert rc == 1
    assert TAKEOVER_HINT in out
    assert _who(prepared_repo)["current"] == DEFAULT_WHO


@pytest.mark.parametrize(
    "body_line",
    [
        "- [2026-01-01 00:00] readiness=0 validate=0",
        f"- [2026-01-01 00:00] 對象={NAMED} readiness=0",
        f"引述：- [2026-01-01 00:00] 對象={NAMED}｜readiness=0",
    ],
    ids=["no-target", "malformed", "quoted"],
)
def test_claim_ignores_lines_that_are_not_dispatch_targets(prepared_repo, body_line):
    _write_claimed_ticket(prepared_repo)
    prepared_repo.replace_in_ticket("### 問題根因\n", f"### 派發日誌\n\n{body_line}\n")

    assert prepared_repo.track("claim", PREPARED_ID, "--as", NAMED)[0] == 1
    assert _who(prepared_repo)["current"] == DEFAULT_WHO


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_multiline_note_keeps_target_on_one_log_line(prepared_repo, newline):
    _write_claimed_ticket(prepared_repo)
    _dispatch_to(prepared_repo, NAMED, "--note", f"甲{newline}乙")

    rc, out, err = prepared_repo.track("claim", PREPARED_ID, "--as", NAMED)

    assert rc == 0, out + err
    assert _who(prepared_repo)["current"] == NAMED
    text = prepared_repo.ticket_file().read_text(encoding="utf-8")
    assert re.search(rf"^- \[[^\]]+\] 甲 乙｜對象={NAMED}｜readiness=", text, re.MULTILINE)


def test_rename_with_multiline_note_revokes_earlier_target(prepared_repo):
    _write_claimed_ticket(prepared_repo)
    _dispatch_to(prepared_repo, NAMED)
    _dispatch_to(prepared_repo, OTHER, "--note", "甲\n乙")

    assert prepared_repo.track("claim", PREPARED_ID, "--as", NAMED)[0] == 1
    assert _who(prepared_repo)["current"] == DEFAULT_WHO


def test_claim_without_problem_analysis_is_rejected(prepared_repo):
    _write_claimed_ticket(prepared_repo)
    prepared_repo.replace_in_ticket("## Problem Analysis\n", "## Other\n")

    assert prepared_repo.track("claim", PREPARED_ID, "--as", NAMED)[0] == 1
    assert _who(prepared_repo)["current"] == DEFAULT_WHO
