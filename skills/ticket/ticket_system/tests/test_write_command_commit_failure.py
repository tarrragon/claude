"""寫入命令 auto-commit 最終失敗的可見性與 exit code（0.4.0-W1-067）。

對照設計（測試規則 E1）：每個失敗情境都有同 fixture 的「無鎖成功」對照，
故殘鎖是唯一差異；只斷言失敗一側的測項在 reporting 退化為空操作時仍會綠。
"""
import re
import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from test_git_ops import guard_world  # noqa: F401  真實 reference-transaction 守衛

from ticket_system.commands.lifecycle import _auto_commit_completion_files
from ticket_system.commands.track_acceptance import execute_check_acceptance
from ticket_system.lib import git_ops, git_utils

_TID = "0.0.0-W0-001"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    md = tmp_path / f"{_TID}.md"
    md.write_text("v1\n")
    _git(tmp_path, "add", md.name)
    _git(tmp_path, "commit", "-q", "-m", "init")
    md.write_text("v2\n")  # working tree 有待提交變更
    # 不真的等待：重試預算歸零、sleep 不睡
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 0.0)
    # 重試迴圈的等待走 git_utils._sleep 接縫（git_ops.time.sleep 不涵蓋），須單獨替換
    monkeypatch.setattr(git_utils, "_sleep", lambda _s: None)
    monkeypatch.setattr(git_ops.time, "sleep", lambda _s: None)
    return tmp_path


def _plant_ref_lock(repo: Path) -> Path:
    lock = repo / ".git" / "refs" / "heads" / "main.lock"
    lock.write_text("residue\n")
    return lock


def test_reporting_control_success_without_lock(repo, capsys):
    failed = git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    assert failed is False
    assert "[WARNING]" not in capsys.readouterr().err


def test_reporting_final_failure_with_residual_lock(repo, capsys):
    lock = _plant_ref_lock(repo)
    failed = git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    err = capsys.readouterr().err
    assert failed is True
    assert "[WARNING] [append-log]" in err
    assert "exit code 75" in err
    assert str(lock) in err
    assert "補救指令" in err and "git add" in err


def test_complete_metadata_commit_control_success_without_lock(repo, capsys):
    assert _auto_commit_completion_files(_TID, [str(repo / f"{_TID}.md")]) is False
    assert "[WARNING]" not in capsys.readouterr().err


def test_complete_metadata_commit_fails_visibly_with_residual_lock(repo, capsys):
    md = repo / f"{_TID}.md"
    _plant_ref_lock(repo)
    assert _auto_commit_completion_files(_TID, [str(md)]) is True
    err = capsys.readouterr().err
    assert "[WARNING] [complete]" in err
    assert "exit code 75" in err
    assert f"git add {md}" in err


def _check_args():
    args = Mock()
    args.ticket_id = _TID
    args.version = "0.0.0"
    args.index = "1"
    args.uncheck = False
    args.all = False
    return args


@pytest.mark.parametrize(
    "commit_status, expected_rc",
    [("committed", 0), ("no_change", 0), ("not_git_repo", 0), ("git_failed", 75)],
)
def test_check_acceptance_exit_code_by_commit_status(commit_status, expected_rc, capsys, tmp_path):
    """check-acceptance：僅 git_failed 改 exit 75，其餘狀態維持 0（E1 對照）。"""
    ticket = {"id": _TID, "title": "t", "_path": str(tmp_path / "t.md"), "acceptance": ["[ ] a"]}
    with patch(
        "ticket_system.commands.track_acceptance.load_and_validate_ticket",
        return_value=(ticket, None),
    ), patch("ticket_system.commands.track_acceptance.save_ticket"), patch(
        "ticket_system.commands.track_acceptance.get_ticket_path",
        return_value=tmp_path / "t.md",
    ), patch(
        "ticket_system.lib.git_utils._auto_commit_ticket_md", return_value=commit_status
    ):
        rc = execute_check_acceptance(_check_args(), "0.0.0")
    assert rc == expected_rc
    warned = "[WARNING] [check-acceptance]" in capsys.readouterr().err
    assert warned is (commit_status == "git_failed")


def _markers(repo: Path):
    from ticket_system.lib import pending_commit

    return [data for _, data in pending_commit.list_markers(cwd=str(repo))]


def test_reporting_success_leaves_no_marker(repo):
    git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    assert _markers(repo) == []


def test_reporting_final_failure_leaves_marker(repo):
    _plant_ref_lock(repo)
    git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    [data] = _markers(repo)
    assert data["paths"] == [str(repo / f"{_TID}.md")]
    assert data["message"] == f"chore({_TID}): append-log Solution"


def test_reporting_exception_leaves_marker(repo):
    with patch.object(
        git_utils, "auto_commit_ticket_md_with_retry", side_effect=OSError("boom")
    ):
        assert git_utils.commit_ticket_md_reporting(
            "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
        ) is True
    assert len(_markers(repo)) == 1


def test_reporting_failure_marker_stores_append_spec_as_text(repo):
    """batch-complete 傳入的 append_lines 值是 AppendSpec，標記須存文字。"""
    log = repo / "log.md"
    log.write_text("- line\n")
    _plant_ref_lock(repo)
    git_utils.commit_ticket_md_reporting(
        "batch-complete", str(repo / f"{_TID}.md"), _TID, "status",
        append_lines={str(log): git_ops.AppendSpec("- line\n")},
    )
    [data] = _markers(repo)
    assert data["append_lines"] == {str(log): "- line\n"}


def test_complete_failure_marker_keeps_append_line_out_of_paths(repo):
    md = repo / f"{_TID}.md"
    log = repo / "log.md"
    log.write_text("- line\n")
    _plant_ref_lock(repo)
    written: list = []
    assert _auto_commit_completion_files(
        _TID, [str(md)],
        append_lines={str(log): git_ops.AppendSpec("- line\n")},
        marker_out=written,
    ) is True
    [data] = _markers(repo)
    assert data["paths"] == [str(md)]
    assert data["append_lines"] == {str(log): "- line\n"}
    assert written == [True]


# ---------------------------------------------------------------------------
# 內容守衛拒絕：照抄補救指令可完成提交（真實 reference-transaction 守衛）
# ---------------------------------------------------------------------------

_BOTH = "清除汙漬與汲取資料"  # 形似字夾具：同一行含兩種字
_SRC_ID = "0.0.0-W0-001"
_DST_ID = "0.0.0-W0-002"
_TICKET_DIR = "docs/work-logs/v0/v0.0/v0.0.0/tickets"

_TICKET = """---
id: {tid}
title: t
type: IMP
status: {status}
version: 0.0.0
wave: 0
priority: P2
who:
  current: tester
  history: {{}}
what: {what}
when: n
where:
  layer: Infrastructure
  files:
  - docs/x.md
why: y
how:
  task_type: Implementation
  strategy: s
children: []
blockedBy: {blocked}
relatedTo: []
spawned_tickets: []
source_ticket: null
acceptance:
- '[ ] {acceptance}'
creation_accepted: true
assigned: false
tdd_stage: []
---

# Execution Log

## Problem Analysis

p

## Solution

s
"""


@pytest.fixture
def guarded(guard_world, monkeypatch):
    repo = guard_world.make_repo(guard_world.tmp / "g")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setenv("TICKET_SYSTEM_TEST_ISOLATION", "1")
    monkeypatch.chdir(repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "todolist.yaml").write_text(
        "versions:\n- version: 0.0.0\n  status: active\n", encoding="utf-8")
    (repo / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    guard_world.install(repo)
    return repo


def _seed_ticket(repo: Path, tid: str, status="pending", what="w", blocked="[]",
                 acceptance="a1") -> Path:
    path = repo / _TICKET_DIR / f"{tid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_TICKET.format(tid=tid, status=status, what=what, blocked=blocked,
                                   acceptance=acceptance), encoding="utf-8")
    return path


def _commit_all(repo: Path) -> None:
    _git(repo, "add", "docs", ".gitignore")
    _git(repo, "commit", "-q", "-m", "seed [skip homoglyph]")


def _cli(monkeypatch, *argv: str) -> int:
    from ticket_system.scripts import ticket as cli

    monkeypatch.setattr(sys, "argv", ["ticket", *argv])
    try:
        return cli.main() or 0
    except SystemExit as exc:
        return int(exc.code or 0)


def _remedies(err: str) -> list:
    return re.findall(r"補救指令：(ticket track commit .*?)（隔離索引", err)


def _run_printed(monkeypatch, command: str) -> int:
    argv = shlex.split(command)
    assert argv[0] == "ticket"
    return _cli(monkeypatch, *argv[1:])


def _porcelain_docs(repo: Path) -> str:
    return subprocess.run(["git", "status", "--porcelain", "--", "docs"], cwd=str(repo),
                          capture_output=True, text=True, check=True).stdout


def _assert_homoglyph_remedy_works(repo, monkeypatch, capsys, rc: int) -> None:
    err = capsys.readouterr().err
    assert rc == 75, err
    assert "核對" in err
    [command] = _remedies(err)
    assert "[skip homoglyph]" in command
    assert _run_printed(monkeypatch, command) == 0, capsys.readouterr()
    assert _porcelain_docs(repo) == ""


def test_check_acceptance_homoglyph_remedy_is_copy_pasteable(guarded, monkeypatch, capsys):
    _seed_ticket(guarded, _SRC_ID, status="in_progress", acceptance=_BOTH)
    _commit_all(guarded)
    capsys.readouterr()
    rc = _cli(monkeypatch, "track", "check-acceptance", _SRC_ID, "1", "--version", "0.0.0")
    _assert_homoglyph_remedy_works(guarded, monkeypatch, capsys, rc)


def test_claim_homoglyph_remedy_is_copy_pasteable(guarded, monkeypatch, capsys):
    source = _seed_ticket(guarded, _SRC_ID, what=_BOTH)
    _seed_ticket(guarded, _DST_ID, blocked=f"[{_SRC_ID}]")
    _commit_all(guarded)
    claim = ("track", "claim", _DST_ID, "--as", "tester", "--version", "0.0.0")
    assert _cli(monkeypatch, *claim) == 0, capsys.readouterr()
    assert _cli(monkeypatch, "track", "release", _DST_ID, "--version", "0.0.0") == 0
    source.write_text(source.read_text(encoding="utf-8").replace(
        "status: pending", "status: completed"), encoding="utf-8")
    _commit_all(guarded)
    capsys.readouterr()
    rc = _cli(monkeypatch, *claim)
    _assert_homoglyph_remedy_works(guarded, monkeypatch, capsys, rc)


def test_multi_ticket_homoglyph_remedies_are_copy_pasteable(guarded, monkeypatch, capsys):
    paths = [_seed_ticket(guarded, tid, what=_BOTH) for tid in (_SRC_ID, _DST_ID)]
    log = guarded / _TICKET_DIR.rsplit("/", 1)[0] / "v0.0.0-main.md"  # 版本工作日誌
    log.write_text("log\n", encoding="utf-8")
    _commit_all(guarded)
    for path in paths:
        path.write_text(path.read_text(encoding="utf-8").replace(
            f"what: {_BOTH}", f"what: {_BOTH}。"), encoding="utf-8")
    log.write_text(f"log\n{_SRC_ID} done\n", encoding="utf-8")
    capsys.readouterr()
    assert git_utils.commit_ticket_mds_reporting(
        "multi", [str(p) for p in (*paths, log)], _SRC_ID, "status", operation="multi")
    commands = _remedies(capsys.readouterr().err)
    assert len(commands) == 2
    for command in commands:
        assert _run_printed(monkeypatch, command) == 0, capsys.readouterr()
    assert _porcelain_docs(guarded) == ""


def test_multi_ticket_cas_remedies_are_copy_pasteable(guarded, monkeypatch, capsys):
    paths = [_seed_ticket(guarded, tid) for tid in (_SRC_ID, _DST_ID)]
    _commit_all(guarded)
    for path in paths:
        path.write_text(path.read_text(encoding="utf-8").replace("when: n", "when: m"),
                        encoding="utf-8")
    real = git_ops._prevalidate_guard_env

    def move_head(*args):
        _git(guarded, "commit", "-q", "--allow-empty", "-m", "parallel")
        return real(*args)

    capsys.readouterr()
    with monkeypatch.context() as patched:
        patched.setattr(git_ops, "_prevalidate_guard_env", move_head)
        patched.setattr(git_utils, "_CAS_RETRY_MAX", 0)
        patched.setattr(git_utils, "_COMMIT_MIN_RETRIES", 0)
        assert git_utils.commit_ticket_mds_reporting(
            "multi", [str(p) for p in paths], _SRC_ID, "status", operation="multi")
    err = capsys.readouterr().err
    assert "手動完成" not in err
    commands = _remedies(err)
    assert len(commands) == 2
    for command in commands:
        assert _run_printed(monkeypatch, command) == 0, capsys.readouterr()
    assert _porcelain_docs(guarded) == ""
