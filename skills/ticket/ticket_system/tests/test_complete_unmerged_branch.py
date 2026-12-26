"""complete 的分支合入檢查：feat/<票號> 未合入 main 時阻擋，--unmerged-ok 旁路。

fixture 以 tmp_path 建真實 git repo；E1 對照：同一未合入 fixture 傳與不傳旗標產物不同。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

TICKET_ID = "0.18.0-W17-999"
BRANCH = f"feat/{TICKET_ID}"
MODULE = "ticket_system.commands.lifecycle"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True,
    )


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "commit", "--allow-empty", "-m", "init")
    monkeypatch.setattr(f"{MODULE}.get_project_root", lambda: root)
    return root


def _branch_ahead(repo: Path) -> None:
    _git(repo, "switch", "-c", BRANCH)
    _git(repo, "commit", "--allow-empty", "-m", "work")
    _git(repo, "switch", "main")


def _complete(**kwargs):
    """執行 complete，回傳 (結束碼, ticket)。"""
    from ticket_system.commands.lifecycle import TicketLifecycle

    ticket = {
        "id": TICKET_ID,
        "type": "IMP",
        "status": "in_progress",
        "title": "Test",
        "who": {"current": "thyme-python-developer", "history": {}},
        "acceptance": [{"text": "x", "completed": True}],
        "_body": "",
        "_path": "/tmp/fake.md",
    }
    with patch(f"{MODULE}.load_and_validate_ticket", return_value=(ticket, None)), \
         patch(f"{MODULE}.validate_completable_status", return_value=(True, "", False)), \
         patch(f"{MODULE}.validate_acceptance_criteria", return_value=(True, [])), \
         patch(f"{MODULE}.save_ticket"), \
         patch(f"{MODULE}.resolve_ticket_path", return_value="/tmp/fake.md"), \
         patch(f"{MODULE}.append_worklog_progress"), \
         patch(f"{MODULE}.list_tickets", return_value=[]), \
         patch(f"{MODULE}._analyze_next_steps", return_value={}), \
         patch(f"{MODULE}._print_next_steps"), \
         patch(f"{MODULE}._auto_handoff_if_needed"), \
         patch(f"{MODULE}._auto_commit_completion_files", return_value=False), \
         patch(f"{MODULE}._handle_ana_spawned_confirmation", return_value=None):
        code = TicketLifecycle("0.18.0").complete(TICKET_ID, **kwargs)
    return code, ticket


def _force_records(tmp_path, monkeypatch):
    logs = tmp_path / "force-logs"
    monkeypatch.setenv("HOOK_LOGS_DIR", str(logs))

    def read():
        path = logs / "cli-force-usage.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    return read


def test_unmerged_branch_blocks_complete(repo, capsys):
    _branch_ahead(repo)
    code, ticket = _complete()
    assert code == 1
    assert ticket["status"] == "in_progress"
    err = capsys.readouterr().err
    assert f"分支 {BRANCH} 尚未合入 main" in err
    assert "--unmerged-ok <理由>" in err


def test_unmerged_ok_allows_and_logs(repo, tmp_path, monkeypatch, capsys):
    records = _force_records(tmp_path, monkeypatch)
    _branch_ahead(repo)
    blocked_code, blocked = _complete()
    assert records() == []

    code, ticket = _complete(unmerged_ok="批次合併")
    assert (blocked_code, blocked["status"]) == (1, "in_progress")
    assert (code, ticket["status"]) == (0, "completed")
    assert [r["reason"] for r in records()] == ["unmerged-ok: 批次合併"]
    assert "[提示] 已以 --unmerged-ok 略過分支合入檢查：批次合併" in capsys.readouterr().out


def test_blank_unmerged_ok_reason_still_blocks(repo):
    _branch_ahead(repo)
    code, ticket = _complete(unmerged_ok="   ")
    assert (code, ticket["status"]) == (1, "in_progress")


def test_merged_branch_allows(repo, capsys):
    _branch_ahead(repo)
    _git(repo, "merge", "--ff-only", BRANCH)
    code, ticket = _complete()
    assert (code, ticket["status"]) == (0, "completed")
    assert BRANCH not in capsys.readouterr().err


def test_no_branch_allows(repo, capsys):
    code, ticket = _complete()
    assert (code, ticket["status"]) == (0, "completed")
    assert "無法確認" not in capsys.readouterr().err


def test_force_does_not_bypass(repo):
    _branch_ahead(repo)
    code, ticket = _complete(force=True)
    assert (code, ticket["status"]) == (1, "in_progress")


def test_git_failure_degrades_to_warning(tmp_path, monkeypatch, capsys):
    plain = tmp_path / "not-a-repo"
    plain.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setattr(f"{MODULE}.get_project_root", lambda: plain)
    code, ticket = _complete()
    assert (code, ticket["status"]) == (0, "completed")
    assert f"無法確認 {BRANCH} 是否已合入 main" in capsys.readouterr().err


def test_missing_main_degrades_to_warning(repo, capsys):
    _branch_ahead(repo)
    _git(repo, "branch", "-m", "main", "trunk")
    code, ticket = _complete()
    assert (code, ticket["status"]) == (0, "completed")
    assert "無法確認" in capsys.readouterr().err


def test_complete_parser_passes_unmerged_ok():
    import argparse

    from ticket_system.commands import track as track_mod
    from ticket_system.commands.lifecycle import TicketLifecycle, execute_complete

    top = argparse.ArgumentParser()
    track_mod.register(top.add_subparsers(dest="command"))
    args = top.parse_args(["track", "complete", TICKET_ID, "--unmerged-ok", "理由"])
    with patch.object(TicketLifecycle, "complete", return_value=0) as called:
        execute_complete(args, "0.18.0")
    assert called.call_args.kwargs["unmerged_ok"] == "理由"
