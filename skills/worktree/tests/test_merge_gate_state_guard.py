"""合併閘門跑套件前後比對主 checkout 的 .claude/state：依寫入登記判歸屬，不能歸給並行 session 的變動判紅。

正向對照：假套件在主 checkout 狀態目錄寫新檔、改既有檔、刪檔 -> 判紅並列檔名，ref 不推進。
反向對照：套件不碰狀態目錄 -> 判定不變（綠燈合併）。
歸屬：並行 session 經登記檔模組寫入 -> 放行；帶閘門標記的寫入、沒有登記或鏈接斷開的變動 -> 判紅。
排除清單：session 層 hook 隨時寫入的檔（STATE_WRITER_EXCLUDES）變動不判紅，清單外的檔照判。
套件執行器除標記傳遞測試外一律注入假的，fixture 為 tmp repo，不碰真實主 checkout。
"""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / ".claude"))

import merge_gate as mg  # noqa: E402
import worktree_manager as wm  # noqa: E402
import merge_cas as mc  # noqa: E402

sys.path.insert(0, str(ROOT / ".claude" / "skills" / "framework-issue" / "scripts"))
import owned_issues_registry as owned  # noqa: E402
import todo_pending_registry as todo  # noqa: E402
from lib import state_write_ledger as ledger  # noqa: E402

HOOK_TEST = ".claude/hooks/tests/test_h.py"
MARKER = ".claude/state/last-session-start.marker"
POLLUTED = ".claude/state/framework-issue-todo-pending.json"


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_sleep", lambda _s: None)
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    write(r, ".claude/hooks/pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    write(r, HOOK_TEST, "def test_h():\n    assert True\n")
    write(r, ".gitignore", ".claude/state/\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feat", "main")
    write(r, HOOK_TEST, "def test_h():\n    assert 1 == 1\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "feat change")
    git(r, "checkout", "-q", "main")
    slots = tmp_path / "slots"
    slots.mkdir(mode=0o700)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(slots))
    # 本檔經合併閘門執行時環境帶標記；預設清掉以模擬並行 session，由各測試自行設定
    monkeypatch.delenv(ledger.GATE_MARKER_ENV, raising=False)
    monkeypatch.chdir(r)
    monkeypatch.setattr(wm, "get_project_root", lambda: str(r))
    monkeypatch.setattr(wm, "get_worktree_list", lambda: [])
    return r


def merge(repo, runner):
    gate = mg.MergeGate(str(repo), runner, periodic=None)
    return wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=gate)


def writing_runner(repo, effects):
    """綠燈的假套件；跑的過程中對主 checkout 做 effects（相對路徑 -> 內容，None 表刪除）。"""
    def run(argv, cwd):
        for rel, text in effects.items():
            if text is None:
                (repo / rel).unlink()
            else:
                write(repo, rel, text)
        return 0, "1 passed in 0.1s"
    return run


class TestStateWriteIsRed:
    def test_new_state_file_is_red_and_named(self, repo):
        """正向對照：套件在主 checkout 新建狀態檔 -> 判紅、列檔名、ref 不推進。"""
        old = git(repo, "rev-parse", "main")
        out = merge(repo, writing_runner(repo, {POLLUTED: "[1,2,3,4]"}))
        assert not out.ok
        assert "來源未定" in out.error
        assert "測試寫入" not in out.error  # 沒有登記可證明來源，不得斷言是測試
        assert "framework-issue-todo-pending.json" in out.error
        assert git(repo, "rev-parse", "main") == old

    def test_modified_existing_state_file_is_red(self, repo):
        write(repo, POLLUTED, "[]")
        out = merge(repo, writing_runner(repo, {POLLUTED: "[1]"}))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error

    def test_deleted_state_file_is_red(self, repo):
        write(repo, POLLUTED, "[]")
        out = merge(repo, writing_runner(repo, {POLLUTED: None}))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error

    def test_nested_state_file_is_red(self, repo):
        out = merge(repo, writing_runner(repo, {".claude/state/sub/x.json": "{}"}))
        assert not out.ok
        assert "sub/x.json" in out.error


HOOKS_SUITE = "hooks"
FOO_SUITE = "skill:foo"
FOO_TEST = ".claude/skills/foo/tests/test_foo.py"
REUSED_LINE = "套件 hooks：沿用"


def commit_on_feat(repo, files):
    """在 feat 分支寫入 files 並提交，回傳 commit；工作區切回 main。"""
    git(repo, "checkout", "-q", "feat")
    for rel, text in files.items():
        write(repo, rel, text)
    git(repo, "add", *files)  # 不用 -A：閘門在 repo 留下的 .claude/logs 會讓差異觸及 hooks 套件
    git(repo, "commit", "-q", "-m", "feat more")
    git(repo, "checkout", "-q", "main")
    return git(repo, "rev-parse", "feat")


def suite_of(argv):
    return FOO_SUITE if any(".claude/skills/foo" in part for part in argv) else HOOKS_SUITE


def verify(gate, repo, commit):
    """以同一個 gate 驗 commit（不寫入 ref），等同批次前綴或 CAS 重試的一次檢查。"""
    return gate(commit, "refs/heads/main", git(repo, "rev-parse", "main"), 1)


class TestVerifiedAfterStateCheck:
    """套件綠燈要等狀態比對無違規，才成為可沿用的驗證結果。"""

    def test_state_violation_does_not_mark_suite_verified(self, repo, capsys):
        ran = []

        def run(argv, cwd):
            ran.append(suite_of(argv))
            if len(ran) == 1:
                write(repo, POLLUTED, "[1]")
            return 0, "1 passed in 0.1s"

        gate = mg.MergeGate(str(repo), run, periodic=None)
        first = verify(gate, repo, git(repo, "rev-parse", "feat"))
        assert not first.passed and "framework-issue-todo-pending.json" in first.reason
        capsys.readouterr()
        second = verify(gate, repo, commit_on_feat(repo, {"docs/note.md": "x\n"}))  # 差異不觸及 hooks 套件
        assert ran == [HOOKS_SUITE, HOOKS_SUITE]
        assert REUSED_LINE not in capsys.readouterr().out
        assert second.passed, second.reason

    def test_no_state_change_keeps_reuse(self, repo, capsys):
        """對照：同樣兩個 commit，沒有狀態變動時第二次沿用、不重跑。"""
        ran = []

        def run(argv, cwd):
            ran.append(suite_of(argv))
            return 0, "1 passed in 0.1s"

        gate = mg.MergeGate(str(repo), run, periodic=None)
        assert verify(gate, repo, git(repo, "rev-parse", "feat")).passed
        capsys.readouterr()
        assert verify(gate, repo, commit_on_feat(repo, {"docs/note.md": "x\n"})).passed
        assert ran == [HOOKS_SUITE]
        assert REUSED_LINE in capsys.readouterr().out

    def test_later_red_keeps_earlier_green_for_reuse(self, repo):
        """後面的套件紅燈而狀態無違規：前面已綠的套件下一次仍沿用。"""
        ran = []

        def run(argv, cwd):
            ran.append(suite_of(argv))
            if ran == [HOOKS_SUITE, FOO_SUITE]:
                return 1, "FAILED tests/test_foo.py::test_foo - assert False\n"
            return 0, "1 passed in 0.1s"

        gate = mg.MergeGate(str(repo), run, periodic=None)
        foo = {".claude/skills/foo/pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
               FOO_TEST: "def test_foo():\n    assert False\n"}
        assert not verify(gate, repo, commit_on_feat(repo, foo)).passed
        fixed = commit_on_feat(repo, {FOO_TEST: "def test_foo():\n    assert True\n"})
        assert verify(gate, repo, fixed).passed
        assert ran == [HOOKS_SUITE, FOO_SUITE, FOO_SUITE]


class TestStateUntouched:
    def test_untouched_state_keeps_verdict(self, repo):
        """反向對照：套件不碰狀態目錄，既有狀態檔原樣 -> 綠燈合併。"""
        write(repo, POLLUTED, "[]")
        out = merge(repo, writing_runner(repo, {}))
        assert out.ok, out.error

    def test_no_state_dir_keeps_verdict(self, repo):
        out = merge(repo, writing_runner(repo, {}))
        assert out.ok, out.error


def session_write(repo, number=1):
    """並行 session 或測試經正規寫入函式寫 owned 登記檔；身分由當下環境標記決定。"""
    owned.record_owned_issue(number, "owner", "t", project_root=repo)


def todo_write(repo):
    todo.sync_section_rows(1, "owner", [{"狀態": "待裁票", "來源票": "X"}], "t", project_root=repo)


def steps_runner(*steps):
    def run(argv, cwd):
        for step in steps:
            step()
        return 0, "1 passed in 0.1s"
    return run


class TestAttribution:
    OWNED = ".claude/state/framework-issue-owned.json"

    def as_test(self, monkeypatch, action):
        """以帶閘門標記的環境執行 action（等同套件子行程內的寫入）。"""
        def run():
            with monkeypatch.context() as m:
                m.setenv(ledger.GATE_MARKER_ENV, "1")
                action()
        return run

    def assert_red(self, repo, runner, expected, absent=None):
        old = git(repo, "rev-parse", "main")
        out = merge(repo, runner)
        assert not out.ok
        assert expected in out.error
        assert "framework-issue-owned.json" in out.error
        if absent:
            assert absent not in out.error
        assert git(repo, "rev-parse", "main") == old

    def test_concurrent_session_writes_pass_and_are_reported(self, repo, capsys):
        runner = steps_runner(lambda: session_write(repo), lambda: session_write(repo, 2), lambda: todo_write(repo))
        out = merge(repo, runner)
        assert out.ok, out.error
        printed = capsys.readouterr().out
        assert mg.STATE_EXTERNAL_MESSAGE in printed
        assert "framework-issue-owned.json" in printed
        assert "framework-issue-todo-pending.json" in printed

    def test_session_write_on_existing_file_passes(self, repo):
        session_write(repo)
        out = merge(repo, steps_runner(lambda: session_write(repo, 2)))
        assert out.ok, out.error

    def test_marked_write_is_red_as_test_write(self, repo, monkeypatch):
        """正向對照：與放行案例同一個寫入，只差標記。"""
        self.assert_red(repo, steps_runner(self.as_test(monkeypatch, lambda: session_write(repo))),
                        "測試寫入了主 checkout 的狀態檔", absent="來源未定")

    @pytest.mark.parametrize("test_first", [True, False])
    def test_interleaved_test_and_session_writes_are_red(self, repo, monkeypatch, test_first):
        steps = [self.as_test(monkeypatch, lambda: session_write(repo, 2)), lambda: session_write(repo)]
        self.assert_red(repo, steps_runner(*(steps if test_first else steps[::-1])), "測試寫入了主 checkout 的狀態檔")

    def test_direct_write_then_session_write_is_red(self, repo):
        """鏈接斷開：直接寫入的內容被並行 session 接手，最終內容雖有登記仍判紅。"""
        self.assert_red(repo, steps_runner(lambda: write(repo, self.OWNED, '{"schema_version": 1, "issues": []}'),
                                           lambda: session_write(repo)), "來源未定", absent="測試寫入")

    def test_direct_write_between_session_writes_is_red(self, repo):
        self.assert_red(repo, steps_runner(lambda: session_write(repo),
                                           lambda: write(repo, self.OWNED, '{"schema_version": 1, "issues": []}'),
                                           lambda: session_write(repo, 2)), "來源未定")

    def test_session_write_then_direct_overwrite_is_red(self, repo):
        self.assert_red(repo, steps_runner(lambda: session_write(repo), lambda: write(repo, self.OWNED, "x")),
                        "來源未定")

    def test_deletion_after_session_write_is_red(self, repo):
        session_write(repo)
        self.assert_red(repo, steps_runner(lambda: session_write(repo, 2), lambda: (repo / self.OWNED).unlink()),
                        "來源未定")

    def test_historic_marked_entry_does_not_poison_later_runs(self, repo, monkeypatch):
        self.as_test(monkeypatch, lambda: session_write(repo))()
        out = merge(repo, steps_runner(lambda: session_write(repo, 2)))
        assert out.ok, out.error

    @pytest.mark.parametrize("damage", ["missing", "empty", "malformed", "unreadable"])
    def test_unusable_ledger_is_red(self, repo, damage):
        path = ledger.ledger_path(repo)

        def spoil():
            path.unlink()
            if damage == "empty":
                path.write_text("", encoding="utf-8")
            elif damage == "malformed":
                path.write_text("not json\n", encoding="utf-8")
            elif damage == "unreadable":
                path.mkdir()
        self.assert_red(repo, steps_runner(lambda: session_write(repo), spoil), "來源未定", absent="測試寫入")

    def test_unusable_ledger_without_state_change_keeps_verdict(self, repo):
        write(repo, ".claude/logs/state-writes.jsonl", "not json\n")
        out = merge(repo, steps_runner())
        assert out.ok, out.error

    def test_unknown_offset_is_red(self, repo, monkeypatch):
        """套件開始前讀不到登記檔大小：同一個合法寫入也判紅。"""
        def fail(_root):
            raise PermissionError("模擬讀取失敗")
        monkeypatch.setattr(ledger, "ledger_size", fail)
        self.assert_red(repo, steps_runner(lambda: session_write(repo)), "來源未定", absent="測試寫入")

    def test_offset_is_taken_before_snapshot(self, repo, monkeypatch):
        """起點須早於快照：兩者之間落地的測試寫入，標記仍須算在本次。"""
        order = []
        real_offset, real_snapshot = mg.ledger_offset, mg.state_snapshot
        monkeypatch.setattr(mg, "ledger_offset", lambda r: order.append("offset") or real_offset(r))
        monkeypatch.setattr(mg, "state_snapshot", lambda r: order.append("snapshot") or real_snapshot(r))
        assert merge(repo, steps_runner()).ok
        assert order[:2] == ["offset", "snapshot"]

    def test_unknown_message_asks_to_inspect_before_rerun(self, repo):
        out = merge(repo, writing_runner(repo, {POLLUTED: "[1]"}))
        assert "先檢查所列檔案" in out.error

    def test_mixed_files_list_only_unattributed(self, repo):
        out = merge(repo, steps_runner(lambda: session_write(repo), lambda: write(repo, POLLUTED, "[1]")))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error
        assert "framework-issue-owned.json" not in out.error


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestInFlightWrite:
    """快照落在「已登記、尚未落地」或暫存檔階段。"""

    REL = "framework-issue-owned.json"

    def run_classify(self, repo, before, after, offset=0):
        snap = lambda state: {rel: (len(text), 1, digest(text)) for rel, text in state.items()}  # noqa: E731
        return mg.classify_state_changes(str(repo), snap(before), snap(after), offset)

    def record(self, repo, content):
        path = repo / ".claude/state" / self.REL
        path.parent.mkdir(parents=True, exist_ok=True)
        ledger.record_state_write(path, content)
        return path

    def test_temp_file_with_registered_content_passes(self, repo):
        self.record(repo, "a")
        assert self.run_classify(repo, {}, {self.REL + ".tmp": "a"}).external == [self.REL + ".tmp"]

    def test_temp_file_with_partial_content_is_unknown(self, repo):
        self.record(repo, "abc")
        assert self.run_classify(repo, {}, {self.REL + ".tmp": "ab"}).unknown == [self.REL + ".tmp"]

    def test_vanished_temp_file_with_unregistered_content_is_unknown(self, repo):
        self.record(repo, "a")
        assert self.run_classify(repo, {self.REL + ".tmp": "x"}, {}).unknown == [self.REL + ".tmp"]
        assert self.run_classify(repo, {self.REL + ".tmp": "a"}, {}).external == [self.REL + ".tmp"]

    def test_write_registered_before_offset_and_landed_after_passes(self, repo):
        self.record(repo, "a")
        offset = ledger.ledger_size(repo)
        assert self.run_classify(repo, {}, {self.REL: "a"}, offset).external == [self.REL]

    def test_marked_entry_before_offset_cannot_vouch(self, repo, monkeypatch):
        monkeypatch.setenv(ledger.GATE_MARKER_ENV, "1")
        self.record(repo, "a")
        offset = ledger.ledger_size(repo)
        assert self.run_classify(repo, {}, {self.REL: "a"}, offset).unknown == [self.REL]

    def test_trailing_registration_not_landed_passes(self, repo):
        self.record(repo, "a").write_text("a", encoding="utf-8")
        self.record(repo, "b")
        assert self.run_classify(repo, {}, {self.REL: "a"}).external == [self.REL]


class TestMarkerPropagation:
    """真實 default_runner：標記傳到套件行程及其再啟動的子行程。"""

    PROBE = ("import os, subprocess, sys; k = sys.argv[1]; print('self', os.environ.get(k)); sys.stdout.flush(); "
             "subprocess.run([sys.executable, '-c', 'import os, sys; print(\"child\", os.environ.get(sys.argv[1]))', k])")

    def test_default_runner_marks_children_but_not_itself(self, repo):
        rc, out = mg.default_runner([sys.executable, "-c", self.PROBE, ledger.GATE_MARKER_ENV], str(repo))
        assert rc == 0
        assert out.split() == ["self", "1", "child", "1"]
        assert ledger.GATE_MARKER_ENV not in os.environ


class TestConcurrentWriterExclusion:
    def test_excluded_marker_change_is_not_red(self, repo):
        """他線 SessionStart hook 隨時改寫的 marker 不讓閘門誤紅。"""
        write(repo, MARKER, "2026-01-01T00:00:00")
        out = merge(repo, writing_runner(repo, {MARKER: "2026-12-10T00:00:00"}))
        assert out.ok, out.error

    def test_excluded_marker_does_not_mask_other_file(self, repo):
        out = merge(repo, writing_runner(repo, {MARKER: "x", POLLUTED: "[1]"}))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error
        assert "last-session-start.marker" not in out.error

    def test_red_suite_still_reports_state_write(self, repo):
        def run(argv, cwd):
            write(repo, POLLUTED, "[1]")
            return 1, "FAILED tests/test_h.py::test_h - assert False\n"
        out = merge(repo, run)
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error
        assert "test_h.py" in out.error
