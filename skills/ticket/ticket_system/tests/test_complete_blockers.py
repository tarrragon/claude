"""complete／batch-complete／close 在 CLI 內執行結案阻擋檢查，並一次列出全部未滿足項。

每個測試以子行程執行原始碼版 CLI（不經任何 hook），在 tmp_path 的 git repo 內操作。
E1／E2 對照：缺項 fixture 結束碼 1 且 status 不變；齊備 fixture 結束碼 0。
"""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SKILL_ROOT = Path(__file__).resolve().parents[2]
VERSION = "9.9.9"
TID = "9.9.9-W1-001"
TID2 = "9.9.9-W1-002"
EXEMPT = "Phase 4 審查豁免：單行修正且無邏輯分支：僅調整字串常數\n"
SELF_CHECK = "### 自檢結果\n\n- [x] 已檢視\n\n"
CLI = [sys.executable, "-m", "ticket_system.scripts.ticket", "track"]
STARTED_AT = "2026-01-01T00:00:00"
# 同一支 CLI，但讓收集器模組匯入失敗
CLI_WITHOUT_COLLECTOR = [
    sys.executable, "-c",
    "import runpy, sys;"
    "sys.modules['acceptance_checkers.completion_blockers'] = None;"
    "runpy.run_module('ticket_system.scripts.ticket', run_name='__main__')",
    "track",
]


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True,
    )


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / ".claude").mkdir(parents=True)
    _git(root, "init", "-b", "main")
    _git(root, "commit", "--allow-empty", "-m", "init")
    return root


def _env(root: Path) -> dict:
    env = dict(os.environ)
    env["CLAUDE_PROJECT_DIR"] = str(root)
    env["PYTHONPATH"] = str(SKILL_ROOT)
    env["HOOK_LOGS_DIR"] = str(root / "force-logs")
    return env


AS_SELF = ("--as", "thyme-python-developer")


def _cli(root: Path, *args: str) -> "subprocess.CompletedProcess[str]":
    if args[0] == "complete":
        args = (*args, *AS_SELF)
    return subprocess.run(
        [*CLI, *args], cwd=root, env=_env(root), capture_output=True, text=True
    )


def _body(solution: str = SELF_CHECK + EXEMPT) -> str:
    return (
        "# Execution Log\n\n## Problem Analysis\n\n根因已確認。\n\n"
        f"## Solution\n\n{solution}\n"
        "## Test Results\n\npytest：3 passed\n\n"
        "## Completion Info\n\n**Completion Time**: (pending)\n"
    )


def _ticket(root: Path, ticket_id: str = TID, body: str | None = None, **fields) -> Path:
    directory = root / "docs/work-logs/v9/v9.9/v9.9.9/tickets"
    directory.mkdir(parents=True, exist_ok=True)
    frontmatter = {
        "id": ticket_id, "title": "T", "type": "IMP", "status": "in_progress",
        "version": VERSION, "wave": 1, "priority": "P2", "what": "w",
        "who": {"current": "thyme-python-developer", "history": {}},
        "acceptance": ["[x] a"], "children": [], "spawned_tickets": [],
    }
    frontmatter.update(fields)
    path = directory / f"{ticket_id}.md"
    path.write_text(
        "---\n" + yaml.safe_dump(frontmatter, allow_unicode=True) + "---\n\n"
        + (_body() if body is None else body),
        encoding="utf-8",
    )
    return path


def _status(path: Path) -> str:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])["status"]


def _hook_protection(root):
    return _ticket(root, where={"files": [".claude/hooks/sample-guard-hook.py"]})


def _unpaired_user_todos(root):
    return _ticket(
        root, coordination="true",
        body=_body(SELF_CHECK + EXEMPT + "\n**用戶待辦**（k1）：請用戶確認\n"),
    )


def _ana_spawn(root):
    table = (
        "### Spawn 規劃\n\n| 類型 | 項目 |\n|------|------|\n| IMP | 修正甲 |\n\n"
    )
    return _ticket(root, type="ANA", body=_body(SELF_CHECK + table))


def _phase4_review(root):
    return _ticket(root, body=_body(SELF_CHECK + "只有實作摘要。\n"))


def _experiment_artifact(root):
    path = _ticket(root)
    (root / f"experiment-{TID}-sentinel.md").write_text("x\n", encoding="utf-8")
    return path


def _phase4_decision(root):
    return _ticket(root, body=_body(SELF_CHECK + EXEMPT + "\n技術債務=發現\n"))


SOURCES = {
    "hook_protection": _hook_protection,
    "unpaired_user_todos": _unpaired_user_todos,
    "ana_spawn": _ana_spawn,
    "phase4_review": _phase4_review,
    "experiment_artifact": _experiment_artifact,
    "phase4_decision": _phase4_decision,
}


@pytest.mark.parametrize("source", list(SOURCES))
def test_each_source_blocks_complete(repo, source):
    path = SOURCES[source](repo)
    result = _cli(repo, "complete", TID)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert _status(path) == "in_progress"
    assert f"[{source}]" in output


def test_lists_all_three_unmet_items_at_once(repo):
    _ticket(repo, acceptance=["[ ] a"], body=_body("只有實作摘要。\n"))
    result = _cli(repo, "complete", TID)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    for source in ("[acceptance]", "[body_sections]", "[phase4_review]"):
        assert source in output


def test_single_unmet_item_lists_only_that_item(repo):
    _ticket(repo, acceptance=["[ ] a"])
    result = _cli(repo, "complete", TID)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "[acceptance]" in output
    assert "[body_sections]" not in output
    assert "[phase4_review]" not in output


@pytest.mark.parametrize("ticket_type", ["IMP", "ANA", "DOC"])
def test_satisfied_ticket_completes(repo, ticket_type):
    path = _ticket(repo, type=ticket_type)
    result = _cli(repo, "complete", TID)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"


def test_deferral_phrase_does_not_block(repo):
    path = _ticket(repo, body=_body(SELF_CHECK + EXEMPT + "\n此項以後再處理。\n"))
    result = _cli(repo, "complete", TID)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "completed"


@pytest.mark.parametrize(
    "appended, expected_rc",
    [(EXEMPT, 0), ("只補摘要，沒有審查。\n", 1)],
    ids=["filled", "still-missing"],
)
def test_script_append_then_complete(repo, appended, expected_rc):
    """腳本依序執行寫入與 complete（不經 hook），判定依寫入後的票面。"""
    path = _ticket(repo, body=_body(SELF_CHECK + "待補。\n"))
    (repo / "add.md").write_text(appended, encoding="utf-8")
    cli = " ".join(shlex.quote(part) for part in CLI)
    script = (
        f"{cli} append-log {TID} --section Solution --content-file add.md && "
        f"{cli} complete {TID} {' '.join(AS_SELF)}"
    )
    result = subprocess.run(
        ["sh", "-c", script], cwd=repo, env=_env(repo), capture_output=True, text=True
    )
    assert result.returncode == expected_rc, result.stdout + result.stderr
    assert _status(path) == ("completed" if expected_rc == 0 else "in_progress")


def test_batch_complete_skips_unmet_ticket(repo):
    missing = _phase4_review(repo)
    ready = _ticket(repo, TID2)
    result = _cli(repo, "batch-complete", f"{TID},{TID2}")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(missing) == "in_progress"
    assert _status(ready) == "completed"
    assert "phase4_review" in result.stdout


def test_unmerged_branch_listed_with_acceptance(repo):
    _ticket(repo, acceptance=["[ ] a"])
    _git(repo, "switch", "-c", f"feat/{TID}")
    _git(repo, "commit", "--allow-empty", "-m", "work")
    _git(repo, "switch", "main")

    both = _cli(repo, "complete", TID)
    output = both.stdout + both.stderr
    assert both.returncode == 1, output
    assert "[unmerged_branch]" in output and "[acceptance]" in output

    bypass = _cli(repo, "complete", TID, "--unmerged-ok", "理由")
    output = bypass.stdout + bypass.stderr
    assert bypass.returncode == 1, output
    assert "[unmerged_branch]" not in output and "[acceptance]" in output

    batch = _cli(repo, "batch-complete", TID)
    assert batch.returncode == 2, batch.stdout + batch.stderr
    assert "unmerged_branch" in batch.stdout


@pytest.mark.parametrize(
    "reason, resolved_by, expected_rc",
    [("goal_achieved", "none", 1), ("superseded_by", TID2, 0)],
)
def test_close_imp_without_phase4_evidence(repo, reason, resolved_by, expected_rc):
    path = _ticket(
        repo, body=_body(SELF_CHECK + "只有實作摘要。\n"), started_at=STARTED_AT
    )
    _ticket(repo, TID2)
    result = _cli(repo, "close", TID, "--reason", reason, "--resolved-by", resolved_by)
    assert result.returncode == expected_rc, result.stdout + result.stderr
    assert _status(path) == ("closed" if expected_rc == 0 else "in_progress")


def test_close_goal_achieved_with_evidence(repo):
    path = _ticket(repo)
    result = _cli(repo, "close", TID, "--reason", "goal_achieved", "--resolved-by", "none")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "closed"


def test_verdict_log_records_ticket_result_and_sources(repo):
    _phase4_review(repo)
    _cli(repo, "complete", TID)
    logs = list((repo / ".claude/hook-logs/ticket-complete-gate").glob("*.log"))
    text = "".join(p.read_text(encoding="utf-8") for p in logs)
    assert f"ticket={TID}" in text
    assert "result=blocked" in text
    assert "sources=phase4_review" in text


def test_unimportable_checker_fails_open_with_stderr(monkeypatch, capsys, tmp_path):
    """單一 checker 無法匯入：略過該項並寫 stderr，其餘照跑。"""
    import logging

    hooks_dir = str(SKILL_ROOT.parents[1] / "hooks")
    monkeypatch.syspath_prepend(hooks_dir)
    from acceptance_checkers import completion_blockers

    monkeypatch.setitem(sys.modules, "acceptance_checkers.phase4_review_checker", None)
    content = "---\nid: T\ntype: IMP\n---\n\n## Solution\n\n技術債務=發現\n"
    found = completion_blockers.collect_completion_blockers(
        "T", content, {"id": "T", "type": "IMP"}, tmp_path, logging.getLogger("t")
    )
    assert [source for source, _ in found] == ["phase4_decision"]
    assert "phase4_review" in capsys.readouterr().err


@pytest.mark.parametrize(
    "fields", [{}, {"started_at": None}, {"started_at": ""}],
    ids=["no-field", "null", "empty"],
)
def test_close_unstarted_imp_goal_achieved_passes(repo, fields):
    """未開工的 IMP 沒有可審查的實作，goal_achieved 不查 Phase 4 證據。"""
    path = _ticket(repo, body=_body("只有實作摘要。\n"), status="pending", **fields)
    result = _cli(repo, "close", TID, "--reason", "goal_achieved", "--resolved-by", "none")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == "closed"


def _verdicts(root: Path) -> list:
    logs = sorted((root / ".claude/hook-logs/ticket-complete-gate").glob("*.log"))
    return [
        line
        for log in logs
        for line in log.read_text(encoding="utf-8").splitlines()
        if " command=" in line
    ]


@pytest.mark.parametrize(
    "flags, bypass",
    [
        ((), "none"),
        (("--unmerged-ok", "理由"), "unmerged-ok"),
        (("--force",), "force"),
        (("--skip-body-check",), "skip-body-check"),
        (
            ("--skip-body-check", "--force", "--unmerged-ok", "理由"),
            "unmerged-ok,force,skip-body-check",
        ),
    ],
    ids=["none", "unmerged-ok", "force", "skip-body-check", "all"],
)
@pytest.mark.parametrize(
    "acceptance, verdict", [("[ ] a", "blocked"), ("[x] a", "passed")]
)
def test_verdict_line_records_bypass_flags(repo, flags, bypass, acceptance, verdict):
    _ticket(repo, acceptance=[acceptance])
    _cli(repo, "complete", TID, *flags)
    (line,) = _verdicts(repo)
    assert f"result={verdict}" in line
    assert line.endswith(f" bypass={bypass}"), line
    assert "collector=" not in line


@pytest.mark.parametrize(
    "args",
    [
        ("batch-complete", TID),
        ("close", TID, "--reason", "goal_achieved", "--resolved-by", "none"),
    ],
    ids=["batch-complete", "close"],
)
def test_verdict_line_without_bypass_flags(repo, args):
    _ticket(repo, started_at=STARTED_AT)
    _cli(repo, *args)
    (line,) = _verdicts(repo)
    assert line.endswith(" bypass=none"), line


def _cli_without_collector(root: Path, *args: str):
    if args[0] == "complete":
        args = (*args, *AS_SELF)
    return subprocess.run(
        [*CLI_WITHOUT_COLLECTOR, *args],
        cwd=root, env=_env(root), capture_output=True, text=True,
    )


@pytest.mark.parametrize(
    "args, final_status",
    [
        (("complete", TID), "completed"),
        (("batch-complete", TID), "completed"),
        (("close", TID, "--reason", "goal_achieved", "--resolved-by", "none"), "closed"),
    ],
    ids=["complete", "batch-complete", "close"],
)
def test_verdict_line_marks_collector_not_run(repo, args, final_status):
    """收集器沒有執行時放行，但判定行不得與通過同形。"""
    path = _ticket(
        repo, body=_body(SELF_CHECK + "只有實作摘要。\n"), started_at=STARTED_AT
    )
    result = _cli_without_collector(repo, *args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert _status(path) == final_status
    assert "無法執行結案阻擋檢查" in result.stderr
    (line,) = _verdicts(repo)
    assert "result=not_run" in line
    assert line.endswith(" collector=not_run bypass=none"), line


@pytest.mark.parametrize("command", ["complete", "batch-complete"])
def test_collector_not_run_with_other_unmet_items_stays_blocked(repo, command):
    path = _ticket(repo, acceptance=["[ ] a"])
    _cli_without_collector(repo, command, TID)
    assert _status(path) == "in_progress"
    (line,) = _verdicts(repo)
    assert "result=blocked sources=acceptance collector=not_run" in line, line


def test_unreadable_ticket_file_reports_collector_not_run(tmp_path, monkeypatch, capsys):
    from ticket_system.commands.lifecycle import _collect_gate_blockers

    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    ticket = {"_path": str(tmp_path / "missing.md")}
    assert _collect_gate_blockers(ticket, "T-1", "0.1.0") is None
    assert "無法執行結案阻擋檢查" in capsys.readouterr().err
