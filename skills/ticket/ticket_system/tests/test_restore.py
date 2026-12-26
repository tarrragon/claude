"""restore 子命令測試（closed 票唯一合法出邊：closed -> pending 還原路徑）。

背景：closed 為 STATUS_TRANSITIONS 定義的終態，release 與 claim 皆被
enum-gate 擋下，ticket md 直接 Edit 被 hook 阻擋——誤關票原本無法還原。
本檔驗證新增的 restore 子命令補上此缺口，並驗證該轉移只能由 restore
觸發（release / claim 對 closed 票仍被擋，各一個該紅輸入）。

驗證範圍：
1. 合法還原路徑：closed 票 + --reason → 成功還原為 pending，四個
   close 相關欄位清除，票面寫入 restored_at/restored_by/restore_reason
2. 必填驗證：--reason 缺失或空字串 → 拒絕，不寫入
3. 前置條件：非 closed 狀態的票 → 拒絕
4. 該紅輸入：release 對 closed 票仍拒絕（enum-gate 之外的 app-level guard）
5. 該紅輸入：claim 對 closed 票仍被 enum-gate 擋下（deny 模式拋錯）
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import pytest

from ticket_system.lib.parser import (
    ENUM_SNAPSHOT_FIELD,
    _snapshot_enum_fields,
    parse_frontmatter,
)


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False,
    )


def _write_ticket_md(path: Path, tid: str, status: str = "closed") -> None:
    fm_lines = [
        "---",
        f"id: {tid}",
        "title: test",
        "type: IMP",
        f"status: {status}",
        "assigned: true",
        "children: []",
        "blockedBy: []",
        "spawned_tickets: []",
        "acceptance: []",
    ]
    if status == "closed":
        fm_lines += [
            "completed_at: null",
            "closed_at: '2026-01-01T00:00:00'",
            "closed_by: some-issue",
            "close_reason: not_executable_knowledge_captured",
            "close_reason_note: 'mistaken close'",
        ]
    fm_lines.append("---\n")
    fm = "\n".join(fm_lines)
    body = "# Execution Log\n\n## Solution\n\nplaceholder.\n"
    path.write_text(fm + "\n" + body, encoding="utf-8")


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _run_git(repo, "init")
    _run_git(repo, "config", "user.email", "test@test.com")
    _run_git(repo, "config", "user.name", "test")

    tickets_dir = repo / "tickets"
    tickets_dir.mkdir()

    closed_id = "0.0.0-W0-200"
    _write_ticket_md(tickets_dir / f"{closed_id}.md", closed_id, status="closed")

    open_id = "0.0.0-W0-201"
    _write_ticket_md(tickets_dir / f"{open_id}.md", open_id, status="in_progress")

    for fname in (f"{closed_id}.md", f"{open_id}.md"):
        _run_git(repo, "add", f"tickets/{fname}")
    _run_git(repo, "commit", "-m", "create tickets (placeholder)")
    return repo


def _patch_loaders(monkeypatch, tickets_dir: Path) -> None:
    def _fake_get_ticket_path(version: str, ticket_id: str) -> Path:
        return tickets_dir / f"{ticket_id}.md"

    def _fake_load_ticket(version: str, ticket_id: str):
        path = tickets_dir / f"{ticket_id}.md"
        if not path.exists():
            return None
        try:
            fm, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not fm:
            return None
        fm["_body"] = body
        fm["_path"] = str(path)
        fm[ENUM_SNAPSHOT_FIELD] = _snapshot_enum_fields(fm)
        return fm

    def _fake_load_and_validate_ticket(version: str, ticket_id: str):
        ticket = _fake_load_ticket(version, ticket_id)
        if ticket is None:
            return None, f"ticket not found: {ticket_id}"
        return ticket, None

    from ticket_system.commands import track_restore as restore_mod
    from ticket_system.commands import lifecycle as lifecycle_mod
    from ticket_system.lib import ticket_loader

    for mod in (restore_mod, lifecycle_mod, ticket_loader):
        monkeypatch.setattr(mod, "get_ticket_path", _fake_get_ticket_path, raising=False)
        monkeypatch.setattr(mod, "load_ticket", _fake_load_ticket, raising=False)
    monkeypatch.setattr(
        restore_mod, "load_and_validate_ticket", _fake_load_and_validate_ticket, raising=False
    )
    monkeypatch.setattr(
        lifecycle_mod, "load_and_validate_ticket", _fake_load_and_validate_ticket, raising=False
    )


@pytest.fixture
def patch_paths_to_repo(git_repo: Path, monkeypatch):
    _patch_loaders(monkeypatch, git_repo / "tickets")
    return git_repo


def _call_restore(ticket_id: str, reason: str, as_agent: str = "") -> int:
    from ticket_system.commands.track_restore import execute_restore

    ns = argparse.Namespace(ticket_id=ticket_id, reason=reason, as_agent=as_agent)
    return execute_restore(ns, "0.0.0")


def _read_ticket(repo: Path, ticket_id: str) -> dict:
    path = repo / "tickets" / f"{ticket_id}.md"
    fm, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
    return fm


def _commit_count(repo: Path) -> int:
    result = _run_git(repo, "rev-list", "--count", "HEAD")
    return int(result.stdout.strip())


class TestRestoreHappyPath:
    def test_restores_closed_to_pending_and_clears_fields(self, patch_paths_to_repo, capsys):
        repo = patch_paths_to_repo
        before = _commit_count(repo)

        rc = _call_restore("0.0.0-W0-200", "誤關票還原", as_agent="thyme-python-developer")

        assert rc == 0
        fm = _read_ticket(repo, "0.0.0-W0-200")
        assert fm["status"] == "pending"
        assert "close_reason" not in fm
        assert "close_reason_note" not in fm
        assert "closed_by" not in fm
        assert "closed_at" not in fm
        assert "completed_at" not in fm
        assert fm["restore_reason"] == "誤關票還原"
        assert fm["restored_by"] == "thyme-python-developer"
        assert "restored_at" in fm
        assert _commit_count(repo) == before + 1


class TestRestoreInvalidInput:
    def test_rejects_missing_reason(self, patch_paths_to_repo, capsys):
        rc = _call_restore("0.0.0-W0-200", "")

        assert rc == 1
        assert "--reason 必填" in capsys.readouterr().out
        fm = _read_ticket(patch_paths_to_repo, "0.0.0-W0-200")
        assert fm["status"] == "closed"

    def test_rejects_non_closed_ticket(self, patch_paths_to_repo, capsys):
        rc = _call_restore("0.0.0-W0-201", "reason")

        assert rc == 1
        assert "僅適用 status=closed" in capsys.readouterr().out


class TestClosedTerminalStillEnforced:
    """acceptance 第 2 項：closed -> pending 只能由 restore 觸發，
    release / claim 各給一個該紅輸入驗證。"""

    def test_release_rejects_closed_ticket(self, patch_paths_to_repo, capsys):
        from ticket_system.commands.lifecycle import TicketLifecycle

        lifecycle = TicketLifecycle("0.0.0")
        rc = lifecycle.release("0.0.0-W0-200")

        assert rc == 1
        assert "已關閉，無法釋放" in capsys.readouterr().out
        fm = _read_ticket(patch_paths_to_repo, "0.0.0-W0-200")
        assert fm["status"] == "closed"

    def test_claim_rejected_by_enum_gate(self, patch_paths_to_repo, capsys):
        from ticket_system.commands.lifecycle import TicketLifecycle
        from ticket_system.lib.parser import EnumGateViolation

        lifecycle = TicketLifecycle("0.0.0")
        with pytest.raises(EnumGateViolation):
            lifecycle.claim("0.0.0-W0-200")

        fm = _read_ticket(patch_paths_to_repo, "0.0.0-W0-200")
        assert fm["status"] == "closed"


# ---------------------------------------------------------------------------
# completed -> in_progress 還原（合併失敗或誤結案的回退路徑）
# 不替身化：在拋棄式 git repo 內以真實 loader／save／commit 執行。
# ---------------------------------------------------------------------------

_VER = "0.31.1"
_DONE = "0.31.1-W1-001"
_LOG_DIR = "docs/work-logs/v0/v0.31/v0.31.1"
_WORKLOG = f"{_LOG_DIR}/v{_VER}-main.md"
_OLD_TIME = "2026-01-02T03:04:05"
_BODY = """# Execution Log

## Solution

done.

## Test Results

passed.

## Completion Info

**Completion Time**: {time}
**Executing Agent**: thyme-python-developer
**Review Status**: reviewed
"""


def _write_real_ticket(repo: Path, tid: str, status: str, blocked_by: str = "[]") -> None:
    completed = f"completed_at: '{_OLD_TIME}'\n" if status == "completed" else ""
    closed = "close_reason: duplicate\nclosed_by: x\n" if status == "closed" else ""
    path = repo / _LOG_DIR / "tickets" / f"{tid}.md"
    path.write_text(
        f"---\nid: {tid}\ntitle: title of {tid}\ntype: DOC\nstatus: {status}\n"
        f"version: {_VER}\nwave: 1\nassigned: true\nchildren: []\n"
        f"blockedBy: {blocked_by}\nspawned_tickets: []\n"
        "who:\n  current: thyme-python-developer\n  history: {}\n"
        "started_at: '2026-01-01T00:00:00'\n"
        "acceptance:\n- '[x] item'\n"
        f"{completed}{closed}---\n\n" + _BODY.format(time=_OLD_TIME),
        encoding="utf-8",
    )


@pytest.fixture
def real_repo(tmp_path: Path, monkeypatch):
    from ticket_system.lib.paths import (
        reset_project_root_cache,
        reset_ticket_state_root_cache,
    )

    repo = tmp_path / "real"
    (repo / _LOG_DIR / "tickets").mkdir(parents=True)
    (repo / "CLAUDE.md").write_text("x\n", encoding="utf-8")
    (repo / "docs" / "todolist.yaml").write_text(
        f"versions:\n- version: {_VER}\n  status: active\n", encoding="utf-8"
    )
    (repo / _WORKLOG).write_text(
        f"# log\n\n### 2026-01-02\n\n- 2026-01-02: {_DONE} 完成 -- t\n\n---\n",
        encoding="utf-8",
    )
    _write_real_ticket(repo, _DONE, "completed")
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@test.com")
    _run_git(repo, "config", "user.name", "test")
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-m", "init")
    monkeypatch.delenv("TICKET_SYSTEM_TEST_ISOLATION", raising=False)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "hook-logs"))
    monkeypatch.chdir(repo)
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    yield repo
    reset_project_root_cache()
    reset_ticket_state_root_cache()


def _restore_real(tid: str, reason: str) -> int:
    from ticket_system.commands.track_restore import execute_restore

    ns = argparse.Namespace(ticket_id=tid, reason=reason, as_agent="")
    return execute_restore(ns, _VER)


def _real_ticket(repo: Path, tid: str = _DONE):
    text = (repo / _LOG_DIR / "tickets" / f"{tid}.md").read_text(encoding="utf-8")
    return parse_frontmatter(text)


def _head_files(repo: Path) -> set:
    out = _run_git(repo, "show", "--name-only", "--format=", "HEAD").stdout
    return set(out.split())


class TestRestoreCompleted:
    def test_returns_to_in_progress_and_resets_completion(self, real_repo, capsys):
        rc = _restore_real(_DONE, "合併失敗\n  需重做")

        assert rc == 0
        fm, body = _real_ticket(real_repo)
        assert fm["status"] == "in_progress"
        assert "completed_at" not in fm
        assert fm["restore_reason"] == "合併失敗\n  需重做"
        assert fm["restored_by"] == "PM"
        assert "restored_at" in fm
        assert str(fm["started_at"]).startswith("2026-01-01")
        assert fm["who"]["current"] == "thyme-python-developer"
        assert "[x] item" in fm["acceptance"][0]
        assert "**Completion Time**: (pending)" in body
        assert "**Review Status**: pending" in body
        assert "**Executing Agent**: thyme-python-developer" in body
        out = capsys.readouterr().out
        assert f"{_DONE} 已從 completed 還原為 in_progress" in out
        assert "已清除欄位: completed_at\n" in out

    def test_commit_has_ticket_and_single_restore_line(self, real_repo):
        _restore_real(_DONE, "合併失敗\n  需重做")

        assert _head_files(real_repo) == {
            f"{_LOG_DIR}/tickets/{_DONE}.md", _WORKLOG,
        }
        log = (real_repo / _WORKLOG).read_text(encoding="utf-8")
        assert f"{_DONE} 退回 in_progress -- 合併失敗 需重做\n" in log
        # 拋棄式 repo 無 .gitignore，lock 檔為未追蹤檔，只看已追蹤檔
        assert _run_git(real_repo, "status", "--porcelain", "-uno").stdout == ""

    def test_closed_restore_commit_has_only_ticket(self, real_repo):
        _write_real_ticket(real_repo, "0.31.1-W1-002", "closed")
        _run_git(real_repo, "add", "-A")
        _run_git(real_repo, "commit", "-m", "closed")
        before = (real_repo / _WORKLOG).read_text(encoding="utf-8")

        assert _restore_real("0.31.1-W1-002", "誤關") == 0

        assert _real_ticket(real_repo, "0.31.1-W1-002")[0]["status"] == "pending"
        assert _head_files(real_repo) == {f"{_LOG_DIR}/tickets/0.31.1-W1-002.md"}
        assert (real_repo / _WORKLOG).read_text(encoding="utf-8") == before

    def test_missing_worklog_still_restores(self, real_repo):
        (real_repo / _WORKLOG).unlink()

        assert _restore_real(_DONE, "r") == 0
        assert _real_ticket(real_repo)[0]["status"] == "in_progress"

    @pytest.mark.parametrize("status", ["pending", "in_progress"])
    def test_rejects_other_status(self, real_repo, capsys, status):
        _write_real_ticket(real_repo, "0.31.1-W1-003", status)

        assert _restore_real("0.31.1-W1-003", "r") == 1
        assert (
            "restore 僅適用 status=closed 或 completed 的票，"
            f"0.31.1-W1-003 現況為 '{status}'"
        ) in capsys.readouterr().out

    def test_blank_reason_leaves_ticket_untouched(self, real_repo):
        before = _real_ticket(real_repo)

        assert _restore_real(_DONE, "  \n ") == 1
        assert _real_ticket(real_repo) == before

    def test_claim_still_rejects_completed(self, real_repo):
        from ticket_system.commands.lifecycle import TicketLifecycle

        assert TicketLifecycle(_VER).claim(_DONE) == 1
        assert _real_ticket(real_repo)[0]["status"] == "completed"

    def test_complete_again_appends_new_completion(self, real_repo):
        from ticket_system.commands.lifecycle import TicketLifecycle

        _restore_real(_DONE, "合併失敗")
        assert TicketLifecycle(_VER).complete(_DONE) == 0

        fm, body = _real_ticket(real_repo)
        assert fm["status"] == "completed"
        assert str(fm["completed_at"]) != _OLD_TIME
        assert f"**Completion Time**: {fm['completed_at']}" in body
        events = [
            line.split(f"{_DONE} ", 1)[1].split(" -- ")[0]
            for line in (real_repo / _WORKLOG).read_text(encoding="utf-8").splitlines()
            if _DONE in line
        ]
        assert events == ["完成", "退回 in_progress", "完成"]


class TestRestoreUnblockedHint:
    HEADER = "[WARNING] 這些票因本票結案而解鎖，請確認是否繼續："

    def test_lists_pending_and_in_progress_dependents(self, real_repo, capsys):
        blocked_by = f"['{_DONE}']"
        _write_real_ticket(real_repo, "0.31.1-W1-010", "pending", blocked_by)
        _write_real_ticket(real_repo, "0.31.1-W1-011", "in_progress", blocked_by)
        _write_real_ticket(real_repo, "0.31.1-W1-012", "completed", blocked_by)

        assert _restore_real(_DONE, "r") == 0

        out = capsys.readouterr().out
        assert self.HEADER in out
        assert "   - 0.31.1-W1-010（pending）title of 0.31.1-W1-010" in out
        assert "   - 0.31.1-W1-011（in_progress）title of 0.31.1-W1-011" in out
        assert "0.31.1-W1-012" not in out
        assert _real_ticket(real_repo, "0.31.1-W1-010")[0]["status"] == "pending"

    def test_silent_without_dependents(self, real_repo, capsys):
        _write_real_ticket(real_repo, "0.31.1-W1-010", "pending")

        assert _restore_real(_DONE, "r") == 0
        assert self.HEADER not in capsys.readouterr().out

    def test_scan_failure_is_visible_and_restore_succeeds(
        self, real_repo, monkeypatch, capsys
    ):
        from ticket_system.commands import track_restore

        def boom(*_args):
            raise OSError("scan boom")

        monkeypatch.setattr(track_restore, "_reverse_unblock_candidates", boom)

        assert _restore_real(_DONE, "r") == 0
        assert "scan boom" in capsys.readouterr().err
        assert _WORKLOG in _head_files(real_repo)
