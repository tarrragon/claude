"""同鏈結案交給 CLI、單獨執行一次列出全部未滿足項。

兩支 hook 以真實子行程執行（餵 PreToolUse payload），其後以真實 CLI 執行
complete，在 tmp_path 的 git repo 內操作。repo 內的 completion_blockers.py 佔位檔
代表「CLI 所在 checkout 含該檢查」。
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys

import pytest

from ticket_system.tests.test_complete_blockers import (  # noqa: F401 — repo 是 fixture
    EXEMPT,
    SELF_CHECK,
    SKILL_ROOT,
    SOURCES,
    TID,
    _body,
    _cli,
    _env,
    _git,
    _status,
    _ticket,
    repo,
)

HOOKS_DIR = SKILL_ROOT.parents[1] / "hooks"
GATE = SKILL_ROOT / "hooks" / "acceptance-gate-hook.py"
PHASE4 = HOOKS_DIR / "phase4-decision-enforcement-hook.py"
MARKER = ".claude/hooks/acceptance_checkers/completion_blockers.py"
NOTE = "[INFO] 結案檢查由 CLI 於執行當下判定"
CHAIN = (
    f"ticket track set-how {TID} x && ticket track append-log {TID} x "
    f"--section Solution && ticket track complete {TID}"
)
# phase4_decision 由 phase4 hook 阻擋，其餘由 gate
HOOK_OF = {source: (PHASE4 if source == "phase4_decision" else GATE) for source in SOURCES}


def _mark(root):
    marker = root / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")


def _run_hook(hook, root, command, cwd=None):
    """回傳 (是否阻擋, additionalContext 加 stderr)。"""
    env = _env(root)
    env.pop("PYTHONPATH")
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(cwd or root),
    }
    result = subprocess.run(
        [sys.executable, str(hook)], input=json.dumps(payload), cwd=cwd or root,
        env=env, capture_output=True, text=True,
    )
    assert result.returncode in (0, 2), result.stderr
    output = json.loads(result.stdout) if result.stdout.strip() else {}
    specific = output.get("hookSpecificOutput", {})
    denied = result.returncode == 2 or specific.get("permissionDecision") == "deny"
    text = specific.get("additionalContext", "") + specific.get("permissionDecisionReason", "")
    return denied, text + result.stderr


@pytest.mark.parametrize("source", list(SOURCES))
def test_chain_with_collector_is_left_to_cli(repo, source):
    """寫入後仍缺項：hook 放行，CLI 結束碼 1 且 status 不變。"""
    _mark(repo)
    path = SOURCES[source](repo)

    denied, text = _run_hook(HOOK_OF[source], repo, CHAIN)
    result = _cli(repo, "complete", TID)

    assert not denied, text
    assert NOTE in text
    assert result.returncode == 1, result.stdout + result.stderr
    assert _status(path) == "in_progress"


@pytest.mark.parametrize("source", list(SOURCES))
def test_chain_completed_by_cli_once_fixed(repo, source):
    """寫入前缺項、寫入後齊備：hook 放行，CLI 結束碼 0。"""
    _mark(repo)
    SOURCES[source](repo)
    denied, text = _run_hook(HOOK_OF[source], repo, CHAIN)

    for artifact in repo.glob("experiment-*"):
        artifact.unlink()
    path = _ticket(repo)  # 代表同鏈寫入完成後的票面
    result = _cli(repo, "complete", TID)

    assert not denied, text
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"


def _no_marker(repo, tmp_path, chain):
    return chain


def _cd_to_unmarked(repo, tmp_path, chain):
    """同一 repo 的 linked worktree，沒有收集器（未併入甲張的 worktree）。"""
    other = tmp_path / "old-worktree"
    _git(repo, "worktree", "add", "--detach", str(other))
    _mark(repo)
    return f"cd {other} && {chain}"


def _cd_to_variable(repo, tmp_path, chain):
    _mark(repo)
    return f'cd "$WORKDIR" && {chain}'


def _cd_to_missing_dir(repo, tmp_path, chain):
    _mark(repo)
    return f"cd {repo}/no-such-dir; {chain}"


@pytest.mark.parametrize(
    "scenario", [_no_marker, _cd_to_unmarked, _cd_to_variable, _cd_to_missing_dir]
)
@pytest.mark.parametrize("source", list(SOURCES))
def test_chain_without_usable_collector_still_blocks(repo, tmp_path, source, scenario):
    SOURCES[source](repo)
    # append-log 同鏈時 gate 原本就略過 Phase 4 證據，該來源以 set-how 驗
    chain = (
        f"ticket track set-how {TID} x && ticket track complete {TID}"
        if source == "phase4_review" else CHAIN
    )
    command = scenario(repo, tmp_path, chain)
    if "$WORKDIR" in command and HOOK_OF[source] == GATE:
        expected_marker = "無法靜態解析"  # 目錄判不出來時 gate 在範圍判定即阻擋
    else:
        expected_marker = ""

    denied, text = _run_hook(HOOK_OF[source], repo, command)

    assert denied, text
    assert expected_marker in text
    assert NOTE not in text


def _two_sources(root):
    return _ticket(
        root, coordination="true", where={"files": [".claude/hooks/sample-guard-hook.py"]},
        body=_body(SELF_CHECK + EXEMPT + "\n**用戶待辦**（k1）：請用戶確認\n"),
    )


HOOK_EVIDENCE_HEADING = "防護類"
TODO_HEADING = "用戶待辦"


def test_standalone_lists_all_unmet_items(repo):
    _mark(repo)
    _two_sources(repo)

    denied, text = _run_hook(GATE, repo, f"ticket track complete {TID}")

    assert denied
    assert HOOK_EVIDENCE_HEADING in text and TODO_HEADING in text, text


def test_standalone_lists_only_the_unmet_item(repo):
    SOURCES["unpaired_user_todos"](repo)

    denied, text = _run_hook(GATE, repo, f"ticket track complete {TID}")

    assert denied
    assert TODO_HEADING in text and HOOK_EVIDENCE_HEADING not in text, text


def test_standalone_complete_ticket_passes(repo):
    _ticket(repo)

    for hook in (GATE, PHASE4):
        denied, text = _run_hook(hook, repo, f"ticket track complete {TID}")
        assert not denied, text


def test_chain_without_collector_omits_stale_phase4_from_listing(repo):
    """append-log 同鏈且 CLI 未接手：併列訊息不含 Phase 4（讀到的是寫入前內容）。"""
    _ticket(repo, where={"files": [".claude/hooks/sample-guard-hook.py"]},
            body=_body(SELF_CHECK + "只有實作摘要。\n"))

    _, standalone = _run_hook(GATE, repo, f"ticket track complete {TID}")
    _, chained = _run_hook(GATE, repo, CHAIN)

    assert "Phase 4 審查" in standalone.split("[Complete 清單]")[1].split("\n\n", 1)[1]
    assert "Phase 4 審查" not in chained.split("[Complete 清單]")[1].split("\n\n", 1)[1]


def test_handover_marks_phase4_as_left_to_cli(repo):
    """set-how 同鏈、缺 Phase 4 證據且交給 CLI：清單不得標為已記錄。"""
    _mark(repo)
    SOURCES["phase4_review"](repo)

    denied, text = _run_hook(
        GATE, repo, f"ticket track set-how {TID} x && ticket track complete {TID}"
    )

    assert not denied
    assert "9. Phase 4 審查證據（由 CLI 判定）" in text, text


def test_lineage_lookup_failure_warning_is_kept(repo, monkeypatch, capsys):
    import importlib.util

    for path in (HOOKS_DIR, HOOKS_DIR.parent):
        monkeypatch.syspath_prepend(str(path))
    from acceptance_checkers import ana_spawn_consistency_checker as checker

    def _boom(*_args):
        raise OSError("lookup down")

    monkeypatch.setattr(checker, "collect_reverse_lineage_ids", _boom)
    spec = importlib.util.spec_from_file_location("gate_lineage_probe", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    # 規劃兩項、落地一項：部分落地在查詢失敗時降為警告（零落地仍阻擋）
    table = (
        "### Spawn 規劃\n\n| 類型 | 項目 |\n|------|------|\n"
        "| IMP | 修正甲 |\n| IMP | 修正乙 |\n\n"
    )
    _ticket(repo, type="ANA", body=_body(SELF_CHECK + table),
            spawned_tickets=["9.9.9-W1-002"])

    result = gate.check_acceptance_status(
        TID, repo, logging.getLogger("gate-lineage"), f"ticket track complete {TID}"
    )

    assert not result.should_block
    assert result.message.count("反向血緣查詢失敗") == 1, result.message


@pytest.mark.parametrize("command, session, expected", [
    ("ticket track complete X", "marked", True),
    ("ticket track complete X", "marked/sub", True),
    ("cd {marked} && ticket track complete X", "plain", True),
    ("ticket track complete X", "plain", False),
    ("cd {plain} && ticket track complete X", "marked", False),
    ('cd "$D" && ticket track complete X', "marked", False),
    ("ticket track complete X && cd {plain} && ticket track complete Y", "marked", False),
    ("ticket track query X", "marked", False),
    ("ticket track complete 'X", "marked", False),
])
def test_cli_enforces_blockers(tmp_path, monkeypatch, command, session, expected):
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    from acceptance_checkers.completion_blockers import cli_enforces_blockers

    for name in ("marked", "plain"):
        (tmp_path / name / ".git").mkdir(parents=True)
    _mark(tmp_path / "marked")
    (tmp_path / "marked" / "sub").mkdir()
    command = command.format(marked=tmp_path / "marked", plain=tmp_path / "plain")

    assert cli_enforces_blockers(command, os.fspath(tmp_path / session)) is expected


@pytest.mark.parametrize("command", [f"ticket track complete {TID}", CHAIN])
def test_gate_exits_nonzero_when_collector_cannot_be_imported(repo, tmp_path, command):
    """匯入失敗屬進程級失敗：gate 非 0 結束，不吞成結束碼 0 的放行。"""
    claude = tmp_path / "broken" / ".claude"
    ignore = shutil.ignore_patterns("hook-logs", "__pycache__", "tests", ".venv")
    for name in ("hooks", "lib", "skills/ticket"):
        shutil.copytree(HOOKS_DIR.parent / name, claude / name, ignore=ignore)
    (claude / "hooks/acceptance_checkers/completion_blockers.py").write_text(
        "raise ImportError('probe: unimportable')\n", encoding="utf-8"
    )
    SOURCES["unpaired_user_todos"](repo)
    env = _env(repo)
    env.pop("PYTHONPATH")
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(repo),
    }

    result = subprocess.run(
        [sys.executable, str(claude / "skills/ticket/hooks/acceptance-gate-hook.py")],
        input=json.dumps(payload), cwd=repo, env=env, capture_output=True, text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "probe: unimportable" in result.stderr


def test_handover_of_ready_chain_keeps_reminders(repo, monkeypatch):
    """交接說明行走獨立欄位：齊備放行時 AskUserQuestion 提醒照舊附上。"""
    monkeypatch.syspath_prepend(str(HOOKS_DIR.parent))
    from lib.hook_messages import AskUserQuestionMessages

    reminder = AskUserQuestionMessages.COMPLETE_NEXT_STEP_REMINDER
    _mark(repo)
    _ticket(repo)

    _, standalone = _run_hook(GATE, repo, f"ticket track complete {TID}")
    denied, chained = _run_hook(
        GATE, repo, f"ticket track set-how {TID} x && ticket track complete {TID}"
    )

    assert not denied, chained
    assert reminder in standalone
    assert reminder in chained
    assert NOTE in chained


@pytest.mark.parametrize("command", [
    f"{form} track {verb} X"
    for form in (
        "uv run --project /elsewhere ticket",
        "uv run --project=/elsewhere ticket",
        "uv run --directory /elsewhere ticket",
        "uv --directory /elsewhere run ticket",
        "/elsewhere/bin/ticket",
        "./bin/ticket",
        '"/else where/ticket"',
    )
    for verb in ("complete", "finish", "batch-complete")
] + [
    "bash -c 'uv run --project /elsewhere ticket track complete X'",
    "bash -c '/elsewhere/bin/ticket track complete X'",
])
def test_cli_from_elsewhere_is_not_handed_over(tmp_path, monkeypatch, command):
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    from acceptance_checkers.completion_blockers import cli_enforces_blockers

    (tmp_path / ".git").mkdir()
    _mark(tmp_path)

    assert cli_enforces_blockers(command, os.fspath(tmp_path)) is False


@pytest.mark.parametrize("form", [
    "uv run --project /elsewhere ticket",
    "uv run --directory /elsewhere ticket",
    "/elsewhere/bin/ticket",
])
@pytest.mark.parametrize("source", ["unpaired_user_todos", "phase4_decision"])
def test_chain_with_cli_from_elsewhere_keeps_hook_verdict(repo, source, form):
    """不交接：hook 的判定與沒有收集器時相同。"""
    SOURCES[source](repo)
    command = CHAIN.replace(f"ticket track complete {TID}", f"{form} track complete {TID}")
    without_collector = _run_hook(HOOK_OF[source], repo, command)[0]
    _mark(repo)

    denied, text = _run_hook(HOOK_OF[source], repo, command)

    assert denied is without_collector, text
    assert NOTE not in text


@pytest.mark.parametrize("in_checkout", [True, False])
def test_cli_enforces_blockers_without_payload_cwd(tmp_path, monkeypatch, in_checkout):
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    from acceptance_checkers.completion_blockers import cli_enforces_blockers

    if in_checkout:
        (tmp_path / ".git").mkdir()
        _mark(tmp_path)
    monkeypatch.chdir(tmp_path)

    assert cli_enforces_blockers("ticket track complete X", None) is in_checkout


def test_cli_enforces_blockers_parser_import_failure(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(HOOKS_DIR))
    from acceptance_checkers.completion_blockers import cli_enforces_blockers

    (tmp_path / ".git").mkdir()
    _mark(tmp_path)
    monkeypatch.setitem(sys.modules, "lib.ticket_command_parse", None)

    assert cli_enforces_blockers("ticket track complete X", os.fspath(tmp_path)) is False
    assert "無法判定" in capsys.readouterr().err
