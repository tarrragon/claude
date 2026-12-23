"""
worktree merge 新入口測試（0.5.0-W1-266）：--branch、合併前驗收、落後 base 提示。

以 tmp repo 實跑 cmd_merge，不 mock merge_branch_cas。
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import worktree_manager as wm  # noqa: E402
import merge_cas as mc  # noqa: E402

AGENT_BRANCH = "worktree-agent-abc123"
A_LINES = [f"line{i}\n" for i in range(1, 11)]


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def commit_file(repo, name, text, msg):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-m", msg)


def line_edit(lineno, text):
    lines = list(A_LINES)
    lines[lineno - 1] = text + "\n"
    return "".join(lines)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_sleep", lambda _s: None)
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "".join(A_LINES), "base a")
    monkeypatch.chdir(r)
    monkeypatch.setattr(wm, "get_project_root", lambda: str(r))
    monkeypatch.setattr(wm, "get_worktree_list", lambda: [])
    return r


def make_branch(repo, name, text):
    git(repo, "checkout", "-b", name)
    commit_file(repo, "a.txt", text, "agent edit")
    git(repo, "checkout", "main")


class TestBranchEntry:
    def test_merge_agent_branch_by_name(self, repo):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        assert wm.cmd_merge(None, branch=AGENT_BRANCH) == 0
        assert (repo / "a.txt").read_text().splitlines()[8] == "agent9"

    def test_unknown_branch_blocked(self, repo):
        before = git(repo, "rev-parse", "HEAD")

        assert wm.cmd_merge(None, branch="worktree-agent-nope") == 1
        assert git(repo, "rev-parse", "HEAD") == before


class TestPreAcceptance:
    @pytest.fixture
    def ticket_wt(self, repo, monkeypatch):
        make_branch(repo, "feat/0.1.1-W9-002", line_edit(9, "t9"))
        monkeypatch.setattr(
            wm, "get_worktree_list",
            lambda: [{"path": str(repo), "branch": "feat/0.1.1-W9-002"}],
        )
        monkeypatch.setattr(wm, "_query_ticket_status", lambda _t: "in_progress")

    def test_incomplete_ticket_blocked_without_flag(self, repo, ticket_wt):
        before = git(repo, "rev-parse", "HEAD")

        assert wm.cmd_merge("0.1.1-W9-002") == 1
        assert git(repo, "rev-parse", "HEAD") == before

    def test_incomplete_ticket_merges_with_flag_and_logs(self, repo, ticket_wt):
        assert wm.cmd_merge("0.1.1-W9-002", pre_acceptance_reason="hook 須合併後驗收") == 0
        log = (repo / ".claude" / "logs" / "worktree-merge.log").read_text()
        assert "hook 須合併後驗收" in log and "0.1.1-W9-002" in log


class TestTicketStatusLine:
    """驗證結果區塊的票狀態訊息依實際處置：沒有查票時不得寫 checked。"""

    TICKET = "0.1.1-W9-002"
    BRANCH = "feat/0.1.1-W9-002"

    @pytest.fixture
    def status_line(self, repo, monkeypatch, capsys):
        """同一條分支以指定的入口合併一次，回傳票狀態那一行。"""
        make_branch(repo, self.BRANCH, line_edit(9, "t9"))
        base = git(repo, "rev-parse", "main")
        monkeypatch.setattr(
            wm, "get_worktree_list", lambda: [{"path": str(repo), "branch": self.BRANCH}])
        monkeypatch.setattr(wm, "_query_ticket_status", lambda _t: "completed")
        monkeypatch.setattr(wm, "_query_ticket_raw", lambda _t: "---\nid: x\n---\n")

        def run(*args, **kwargs):
            git(repo, "reset", "--hard", base)
            git(repo, "clean", "-fdq")  # 前一次合併寫的日誌會使 working tree 檢查不通過
            capsys.readouterr()
            assert wm.cmd_merge(*args, **kwargs) == 0
            lines = [ln for ln in capsys.readouterr().out.splitlines() if "Ticket 狀態：" in ln]
            assert len(lines) == 1
            return lines[0].strip()
        return run

    def test_ticket_id_with_status_query_prints_checked(self, status_line):
        assert status_line(self.TICKET) == "Ticket 狀態：checked"

    def test_pre_acceptance_prints_not_queried(self, status_line):
        assert status_line(self.TICKET, pre_acceptance_reason="r") == "Ticket 狀態：未查（--pre-acceptance）"

    def test_branch_prints_not_queried(self, status_line):
        assert status_line(None, branch=self.BRANCH) == "Ticket 狀態：未查（--branch 不查票狀態）"

    def test_branch_with_pre_acceptance_reports_branch(self, status_line):
        """兩旗標並用時，不查票的原因是 --branch：拿掉 --pre-acceptance 也不會查。"""
        assert status_line(None, branch=self.BRANCH, pre_acceptance_reason="r") == (
            "Ticket 狀態：未查（--branch 不查票狀態）")

    def test_three_entries_print_different_lines(self, status_line):
        lines = {
            status_line(self.TICKET),
            status_line(self.TICKET, pre_acceptance_reason="r"),
            status_line(None, branch=self.BRANCH),
        }
        assert len(lines) == 3


class TestBehindBase:
    def test_behind_without_conflict_merges(self, repo, capsys):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))
        commit_file(repo, "a.txt", line_edit(1, "main1"), "main moves on")

        assert wm.cmd_merge(None, branch=AGENT_BRANCH) == 0
        assert "落後" in capsys.readouterr().out
        merged = (repo / "a.txt").read_text().splitlines()
        assert merged[0] == "main1" and merged[8] == "agent9"

    def test_behind_with_conflict_aborts_ref_unchanged(self, repo):
        make_branch(repo, AGENT_BRANCH, line_edit(5, "agent5"))
        commit_file(repo, "a.txt", line_edit(5, "main5"), "main conflicting")
        before = git(repo, "rev-parse", "HEAD")

        assert wm.cmd_merge(None, branch=AGENT_BRANCH) == 1
        assert git(repo, "rev-parse", "HEAD") == before
        assert not (repo / ".git" / "MERGE_HEAD").exists()


class TestMergeMessage:
    """合併 commit 訊息可指定；指定與不指定的訊息必須不同（對照），多行與 trailer 完整保留。"""

    def _body(self, repo):
        return git(repo, "log", "-1", "--format=%B", "main")

    @pytest.fixture
    def no_ticket_cli(self, monkeypatch):
        """--branch 帶 --ticket 會比對 where.files：替換查票與改動檔，且不得啟動 ticket 子行程。"""
        monkeypatch.setattr(wm, "_query_ticket_raw", lambda _t: "---\nid: x\n---\n")
        monkeypatch.setattr(wm, "_branch_changed_files", lambda _b: [])
        started = []
        real_run = subprocess.run

        def spy(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and Path(str(cmd[0])).name == "ticket":
                started.append(cmd)
            return real_run(cmd, *args, **kwargs)
        monkeypatch.setattr(subprocess, "run", spy)
        yield
        assert started == []

    def test_default_message_unchanged(self, repo):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        assert wm.cmd_merge(None, branch=AGENT_BRANCH) == 0
        assert self._body(repo) == f"Merge branch '{AGENT_BRANCH}'"

    def test_message_overrides_default(self, repo):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        assert wm.cmd_merge(None, branch=AGENT_BRANCH, message="merge(0.1.1-W9-002): 補測試") == 0
        assert self._body(repo) == "merge(0.1.1-W9-002): 補測試"

    def test_ticket_composes_default_message_with_branch(self, repo, no_ticket_cli):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        assert wm.cmd_merge(None, branch=AGENT_BRANCH, ticket="0.1.1-W9-002") == 0
        assert self._body(repo) == f"Merge branch '{AGENT_BRANCH}' (0.1.1-W9-002)"

    def test_ticket_id_target_default_message_carries_id(self, repo, monkeypatch):
        make_branch(repo, "feat/0.1.1-W9-002", line_edit(9, "t9"))
        monkeypatch.setattr(
            wm, "get_worktree_list",
            lambda: [{"path": str(repo), "branch": "feat/0.1.1-W9-002"}],
        )
        monkeypatch.setattr(wm, "_query_ticket_status", lambda _t: "completed")

        assert wm.cmd_merge("0.1.1-W9-002") == 0
        assert self._body(repo) == "Merge branch 'feat/0.1.1-W9-002' (0.1.1-W9-002)"

    def test_message_wins_over_ticket(self, repo, no_ticket_cli):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        assert wm.cmd_merge(None, branch=AGENT_BRANCH, ticket="0.1.1-W9-002", message="custom") == 0
        assert self._body(repo) == "custom"

    def test_multiline_message_with_trailer_preserved(self, repo):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))
        msg = (
            "merge(0.1.1-W9-002): 標題\n\n第二段說明\n第三行\n\n"
            "Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>\n"
            "Claude-Session: https://claude.ai/code/session_x"
        )

        assert wm.cmd_merge(None, branch=AGENT_BRANCH, message=msg) == 0
        assert self._body(repo) == msg

    def test_cli_parses_message_and_ticket(self, repo, monkeypatch, no_ticket_cli):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))
        monkeypatch.setattr(
            sys, "argv",
            ["wm", "merge", "--branch", AGENT_BRANCH, "--ticket", "0.1.1-W9-002", "--message", "m1\n\nbody"],
        )

        assert wm.main() == 0
        assert self._body(repo) == "m1\n\nbody"


def _branch_in_main(repo):
    proc = subprocess.run(["git", "merge-base", "--is-ancestor", AGENT_BRANCH, "main"], cwd=repo)
    return proc.returncode == 0


class TestWriteAbortExitCode:
    """寫入 main 因 ref 競爭中止時 worktree merge 必須以非 0 結束（3.7.0-W1-316.8 實測回報 exit 0）。"""

    def _advance_main_each_attempt(self, repo):
        """合併前檢查掛點：每次 CAS 嘗試的 update-ref 前都把 main 推進一個 commit。"""
        def check(_commit, _ref, _old, attempt):
            # 空 commit 屬豁免推進（免計重試預算），須改動真實檔案才算一般競爭
            commit_file(repo, "racer.txt", f"racer {attempt}\n", f"racer {attempt}")
            return mc.CheckResult(passed=True)
        return check

    def test_exit_nonzero_when_main_advances_before_every_write(self, repo, capsys):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        code = wm.cmd_merge(None, branch=AGENT_BRANCH, pre_merge_check=self._advance_main_each_attempt(repo))

        assert code != 0
        assert "合併失敗" in capsys.readouterr().out
        assert not _branch_in_main(repo)

    def test_control_exit_zero_when_main_not_advanced(self, repo):
        make_branch(repo, AGENT_BRANCH, line_edit(9, "agent9"))

        code = wm.cmd_merge(None, branch=AGENT_BRANCH, pre_merge_check=lambda *_a: mc.CheckResult(passed=True))

        assert code == 0
        assert _branch_in_main(repo)


class TestGatePathExitCode:
    """MergeGate 路徑（3.7.0 事故走的路徑）：寫入中止仍須非 0 結束。"""

    @pytest.fixture(autouse=True)
    def isolate_gate_state(self, tmp_path, monkeypatch):
        slots = tmp_path / "slots"
        slots.mkdir(mode=0o700)
        monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(slots))
        monkeypatch.setenv("MERGE_GATE_PERIODIC", "0")
        monkeypatch.setattr(wm, "emit_gate_line", lambda *_a, **_k: None)

    def _runner(self, repo, advance):
        calls = {"n": 0}

        def runner(_argv, _cwd):
            calls["n"] += 1
            if advance:  # 閘門跑套件即在 update-ref 前：以真實檔案 commit 推進 main
                # 推進檔須落在 hooks 套件範圍，否則閘門沿用上次綠燈結果（設計行為），不構成競爭
                (repo / ".claude" / "hooks").mkdir(parents=True, exist_ok=True)
                commit_file(repo, f".claude/hooks/racer{calls['n']}.py", "y = 1\n", f"racer {calls['n']}")
            return 0, ""
        return runner

    def _hooks_branch(self, repo):
        """分支改 .claude/hooks 下的檔，使閘門判定須跑 hooks 套件（a.txt 不對應任何套件，runner 不會被呼叫）。"""
        git(repo, "checkout", "-b", AGENT_BRANCH)
        (repo / ".claude" / "hooks").mkdir(parents=True)
        commit_file(repo, ".claude/hooks/h.py", "x = 1\n", "agent edit")
        git(repo, "checkout", "main")

    def test_exit_nonzero_when_main_advances_before_every_write(self, repo, capsys):
        self._hooks_branch(repo)

        code = wm.cmd_merge(None, branch=AGENT_BRANCH, gate_runner=self._runner(repo, advance=True))

        assert code != 0
        assert "合併失敗" in capsys.readouterr().out
        assert not _branch_in_main(repo)

    def test_control_exit_zero_when_main_not_advanced(self, repo):
        self._hooks_branch(repo)

        code = wm.cmd_merge(None, branch=AGENT_BRANCH, gate_runner=self._runner(repo, advance=False))

        assert code == 0
        assert _branch_in_main(repo)
