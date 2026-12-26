"""
main 定期全套件：觸發條件、紅燈二分定位、暫停受影響套件的合併與解除（3.5.0-W1-051.2）

套件執行器一律注入假的：flutter 套件看快照內 lib/ 是否有 BROKEN 字樣，skill:foo 套件看
.claude/skills/foo/foo.py 是否有 BROKEN 字樣。名額空閒與啟動子程序以注入函式取代。
"""

import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / ".claude"))

import gate_periodic as gp  # noqa: E402
import merge_cas as mc  # noqa: E402
import merge_gate as mg  # noqa: E402
import worktree_manager as wm  # noqa: E402
from lib import slot_gate  # noqa: E402

FOO = ".claude/skills/foo/foo.py"


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def write(repo, name, text):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def merge_change(repo, idx, name, text):
    """在 main 上以 --no-ff 合入一個分支（訊息帶分支與票號），回傳合併 commit。"""
    branch = f"b{idx}"
    git(repo, "checkout", "-q", "-b", branch)
    write(repo, name, text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"change {idx}")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", f"Merge branch '{branch}' (9.9.9-W1-{idx:03d})", branch)
    return git(repo, "rev-parse", "main")


def make_branch(repo, branch, name, text):
    git(repo, "checkout", "-q", "-b", branch)
    write(repo, name, text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", f"{branch} edit")
    git(repo, "checkout", "-q", "main")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_sleep", lambda _s: None)
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    write(r, "pubspec.yaml", "name: app\n")
    write(r, "lib/a.txt", "a\n")
    write(r, FOO, "VALUE = 1\n")
    write(r, ".claude/skills/foo/tests/test_foo.py", "def test_foo():\n    pass\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    slots = tmp_path / "slots"
    slots.mkdir(mode=0o700)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(slots))
    monkeypatch.chdir(r)
    monkeypatch.setattr(wm, "get_project_root", lambda: str(r))
    monkeypatch.setattr(wm, "get_worktree_list", lambda: [])
    return r


def _suite_of(argv):
    joined = " ".join(argv)
    if "skills/foo" in joined:
        return "skill:foo"
    if "flutter" in joined:
        return "flutter"
    return "other"


class FakeRunner:
    """依快照內容決定紅綠；記錄每次實跑的（套件, 快照 HEAD）。"""

    def __init__(self):
        self.runs = []

    def __call__(self, argv, cwd):
        if "pub" in argv:
            art = Path(cwd) / ".dart_tool" / "package_config.json"
            art.parent.mkdir(exist_ok=True)
            art.write_text("{}")
            return 0, ""
        suite = _suite_of(argv)
        head = git(cwd, "rev-parse", "HEAD")
        self.runs.append((suite, head))
        if suite == "skill:foo":
            broken = "BROKEN" in (Path(cwd) / FOO).read_text()
        else:
            broken = any("BROKEN" in p.read_text() for p in (Path(cwd) / "lib").rglob("*.txt"))
        return (1, "FAILED tests/test_x.py::test_boom\n1 failed") if broken else (0, "1 passed")


def periodic(repo, runner=None, idle=True, launched=None):
    launches = launched if launched is not None else []
    return mg.PeriodicSuite(str(repo), runner=runner or FakeRunner(), slot_idle=lambda: idle,
                            launcher=lambda r: launches.append(r))


def baseline(repo, runner=None, full_next=True):
    """以全綠的定期全套件建立基準（last_run／last_green 指向目前 main）。

    full_next：移除輪次計數，使下一輪為強制全部實跑（不沿用）；沿用行為的測試傳 False。
    """
    ps = periodic(repo, runner)
    result = ps.run()
    assert result["result"] == "green", result
    if full_next:
        state = read_state(repo)
        state.pop("rounds_since_full", None)
        _write_state(repo, state)
    return git(repo, "rev-parse", "main")


def read_state(repo):
    return json.loads((repo / mg.PERIODIC_STATE_FILE).read_text())


def log_text(repo):
    path = repo / ".claude/logs/worktree-merge.log"
    return path.read_text() if path.exists() else ""


# ---------- 觸發條件（acceptance 1） ----------

class TestTrigger:
    def test_three_merges_idle_does_not_run(self, repo):
        baseline(repo)
        for i in range(3):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        launched = []
        assert periodic(repo, idle=True, launched=launched).maybe_trigger() is None
        assert launched == []

    def test_four_merges_idle_runs(self, repo):
        baseline(repo)
        for i in range(4):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        launched = []
        assert periodic(repo, idle=True, launched=launched).maybe_trigger() == mg.TRIGGER_IDLE
        assert launched == [str(repo)]

    def test_four_merges_busy_does_not_run(self, repo):
        baseline(repo)
        for i in range(4):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        launched = []
        assert periodic(repo, idle=False, launched=launched).maybe_trigger() is None
        assert launched == []

    def test_seven_merges_busy_does_not_run(self, repo):
        baseline(repo)
        for i in range(7):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        assert periodic(repo, idle=False).maybe_trigger() is None

    def test_eight_merges_busy_forced(self, repo):
        baseline(repo)
        for i in range(8):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        launched = []
        assert periodic(repo, idle=False, launched=launched).maybe_trigger() == mg.TRIGGER_FORCED
        assert launched == [str(repo)]

    def test_count_resets_after_run(self, repo):
        baseline(repo)
        for i in range(4):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        assert periodic(repo).run()["result"] == "green"
        assert periodic(repo, idle=True).maybe_trigger() is None
        assert periodic(repo).pending_count() == 0

    def test_missing_state_is_conservative(self, repo):
        launched = []
        assert periodic(repo, idle=False, launched=launched).maybe_trigger() == mg.TRIGGER_UNKNOWN
        assert launched == [str(repo)]

    def test_corrupt_state_is_conservative(self, repo):
        baseline(repo)
        (repo / mg.PERIODIC_STATE_FILE).write_text("{not json")
        assert periodic(repo, idle=False).maybe_trigger() == mg.TRIGGER_UNKNOWN

    def test_base_not_on_main_is_conservative(self, repo):
        baseline(repo)
        state = read_state(repo)
        state["last_run"]["head"] = "0" * 40
        (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))
        assert periodic(repo, idle=False).maybe_trigger() == mg.TRIGGER_UNKNOWN

    def test_running_alive_skips(self, repo):
        baseline(repo)
        for i in range(8):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        state = read_state(repo)
        state["running"] = {"pid": os.getpid(), "head": "x", "started_epoch": mg.time.time()}
        (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))
        launched = []
        assert periodic(repo, idle=False, launched=launched).maybe_trigger() is None
        assert launched == []

    def test_hold_exit_evaluates_trigger(self, repo):
        """合併閘門離開名額區段時評估觸發（改動不需名額的合併同樣評估）。"""
        calls = []

        class Spy:
            def maybe_trigger(self):
                calls.append("trigger")

            def blocked_suites(self):
                return {}

        make_branch(repo, "feat", "README.txt", "doc\n")
        gate = mg.MergeGate(str(repo), FakeRunner(), periodic=Spy())
        with gate.hold("feat", "main"):
            assert calls == []
        assert calls == ["trigger"]

    def test_env_disables_default(self, repo, monkeypatch):
        monkeypatch.setenv(mg.PERIODIC_ENV, "0")
        assert mg.MergeGate(str(repo)).periodic is None
        monkeypatch.setenv(mg.PERIODIC_ENV, "1")
        assert isinstance(mg.MergeGate(str(repo)).periodic, mg.PeriodicSuite)


# ---------- 執行中殘留（acceptance 4） ----------

def _dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _set_running(repo, running):
    state = read_state(repo)
    state["running"] = running
    (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))


class TestStaleRunning:
    """子程序中途消失時狀態停在執行中：下一次評估須偵測殘留並重新觸發。"""

    def test_dead_pid_retriggers(self, repo):
        baseline(repo)
        _set_running(repo, {"pid": _dead_pid(), "head": "x", "started_epoch": mg.time.time()})
        launched = []
        assert periodic(repo, idle=False, launched=launched).maybe_trigger() == mg.TRIGGER_STALE
        assert launched == [str(repo)]

    def test_alive_pid_within_timeout_does_not_retrigger(self, repo):
        baseline(repo)
        for i in range(8):
            merge_change(repo, i + 1, f"lib/n{i}.txt", "x\n")
        _set_running(repo, {"pid": os.getpid(), "head": "x", "started_epoch": mg.time.time()})
        launched = []
        assert periodic(repo, idle=True, launched=launched).maybe_trigger() is None
        assert launched == []

    def test_alive_pid_past_timeout_retriggers(self, repo):
        """休眠或卡住：pid 仍活著（或被重用）但已超過執行中逾時。"""
        baseline(repo)
        old = mg.time.time() - mg.PERIODIC_RUNNING_TIMEOUT_SECONDS - 60
        _set_running(repo, {"pid": os.getpid(), "head": "x", "started_epoch": old})
        launched = []
        assert periodic(repo, idle=False, launched=launched).maybe_trigger() == mg.TRIGGER_STALE
        assert launched == [str(repo)]

    @pytest.mark.parametrize("running", [
        {"pid": "abc", "head": "x", "started_epoch": 0},  # pid 讀不懂
        {"head": "x", "started_epoch": 0},  # 缺 pid
        {"pid": 0, "head": "x"},  # 缺開始時間
        "not-a-dict",
    ])
    def test_unreadable_running_is_conservative(self, repo, running):
        baseline(repo)
        if isinstance(running, dict) and running.get("pid") == 0:
            running["pid"] = os.getpid()  # pid 活著但缺開始時間：無法判定逾時
        _set_running(repo, running)
        assert periodic(repo, idle=False).maybe_trigger() == mg.TRIGGER_STALE

    def test_run_takes_over_stale_claim(self, repo):
        baseline(repo)
        old = mg.time.time() - mg.PERIODIC_RUNNING_TIMEOUT_SECONDS - 60
        _set_running(repo, {"pid": os.getpid() + 0, "head": "x", "started_epoch": old})
        # 以另一個活著的 pid 模擬他方殘留（本行程的父程序）
        state = read_state(repo)
        state["running"]["pid"] = os.getppid()
        (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))
        assert periodic(repo).run()["result"] == "green"
        assert "running" not in read_state(repo)

    def test_run_skips_live_fresh_claim(self, repo):
        baseline(repo)
        _set_running(repo, {"pid": os.getppid(), "head": "x", "started_epoch": mg.time.time()})
        assert periodic(repo).run()["result"] == "skipped"


# ---------- 紅燈二分定位與暫停（acceptance 2） ----------

def _red_history(repo):
    """基準全綠後四筆合併：1 改 lib、2 弄壞 foo、3 改 lib、4 改 foo 的另一檔（不修好）。"""
    base = baseline(repo)
    m1 = merge_change(repo, 1, "lib/n1.txt", "x\n")
    m2 = merge_change(repo, 2, FOO, "VALUE = 1  # BROKEN\n")
    m3 = merge_change(repo, 3, "lib/n3.txt", "x\n")
    m4 = merge_change(repo, 4, ".claude/skills/foo/extra.py", "X = 2\n")
    return base, [m1, m2, m3, m4]


class TestBisectAndBlock:
    def test_red_bisects_to_culprit_merge(self, repo):
        _base, merges = _red_history(repo)
        runner = FakeRunner()
        result = periodic(repo, runner).run()
        assert result["result"] == "red"
        assert result["red"] == ["skill:foo"]
        blocked = read_state(repo)["blocked"]
        assert set(blocked) == {"skill:foo"}
        info = blocked["skill:foo"]
        assert info["culprit"] == merges[1]
        assert info["branch"] == "b2"
        assert info["ticket"] == "9.9.9-W1-002"
        assert info["red_head"] == merges[3]
        log = log_text(repo)
        assert "[定期全套件] 紅燈｜套件 skill:foo｜定位 " + merges[1][:12] in log
        assert "分支 b2" in log

    def test_bisect_reuses_untouched_points(self, repo):
        """沿用規則：m1、m3 不觸及 skill:foo，不為它們實跑 foo；flutter 全綠不二分。"""
        _base, merges = _red_history(repo)
        runner = FakeRunner()
        periodic(repo, runner).run()
        foo_heads = [h for s, h in runner.runs if s == "skill:foo"]
        assert merges[0] not in foo_heads and merges[2] not in foo_heads
        assert len(foo_heads) <= 3  # head 一次 + 二分至多兩次

    def test_blocked_suite_merge_rejected(self, repo):
        _red_history(repo)
        runner = FakeRunner()
        ps = periodic(repo, runner)
        ps.run()
        make_branch(repo, "feat-foo", ".claude/skills/foo/more.py", "Y = 3\n")
        old = git(repo, "rev-parse", "main")
        out = wm.merge_branch_cas("feat-foo", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), runner, periodic=ps))
        assert not out.ok
        assert "暫停" in out.error and "skill:foo" in out.error
        assert git(repo, "rev-parse", "main") == old

    def test_unrelated_suite_merge_not_blocked(self, repo):
        _red_history(repo)
        runner = FakeRunner()
        ps = periodic(repo, runner)
        ps.run()
        make_branch(repo, "feat-lib", "lib/z.txt", "z\n")
        out = wm.merge_branch_cas("feat-lib", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), runner, periodic=ps))
        assert out.ok, out.error

    def test_blocked_suite_is_not_reused_on_retry(self, repo):
        """暫停中的套件不沿用重試結果：verified_suites 有紀錄仍實跑。"""
        _red_history(repo)
        runner = FakeRunner()
        ps = periodic(repo, runner)
        ps.run()
        make_branch(repo, "feat-foo", ".claude/skills/foo/more.py", "Y = 3\n")
        gate = mg.MergeGate(str(repo), runner, periodic=ps)
        head = git(repo, "rev-parse", "main")
        gate.verified_suites["skill:foo"] = head
        before = len(runner.runs)
        out = wm.merge_branch_cas("feat-foo", repo=str(repo), pre_merge_check=gate)
        assert not out.ok
        assert any(s == "skill:foo" for s, _ in runner.runs[before:])

    def test_bisect_failure_still_blocks(self, repo, monkeypatch):
        _red_history(repo)

        def boom(*_a, **_k):
            raise RuntimeError("bisect exploded")

        monkeypatch.setattr(mg.PeriodicSuite, "_bisect", boom)
        result = periodic(repo).run()
        assert result["result"] == "red"
        info = read_state(repo)["blocked"]["skill:foo"]
        assert info["culprit"] is None
        assert "bisect exploded" in info["reason"]

    def test_no_green_baseline_blocks_without_bisect(self, repo):
        write(repo, FOO, "VALUE = 1  # BROKEN\n")
        git(repo, "commit", "-q", "-am", "broken from start")
        result = periodic(repo).run()
        assert result["result"] == "red"
        info = read_state(repo)["blocked"]["skill:foo"]
        assert info["culprit"] is None
        assert "flutter" not in read_state(repo)["blocked"]

    def test_unreadable_block_state_runs_all_selected_suites(self, repo, capsys):
        baseline(repo)
        (repo / mg.PERIODIC_STATE_FILE).write_text("{broken")
        runner = FakeRunner()
        ps = periodic(repo, runner)
        make_branch(repo, "feat-foo", ".claude/skills/foo/more.py", "Y = 3\n")
        gate = mg.MergeGate(str(repo), runner, periodic=ps)
        gate.verified_suites["skill:foo"] = git(repo, "rev-parse", "main")
        before = len(runner.runs)
        out = wm.merge_branch_cas("feat-foo", repo=str(repo), pre_merge_check=gate)
        assert out.ok, out.error
        assert any(s == "skill:foo" for s, _ in runner.runs[before:])
        assert "WARNING" in capsys.readouterr().out


LIB_A = ".claude/lib/a.py"


class LibRunner(FakeRunner):
    """foo 經動態組出的檔名用到 lib/a.py：a 壞掉時 foo 套件紅燈。"""

    def __call__(self, argv, cwd):
        if _suite_of(argv) != "skill:foo":
            return super().__call__(argv, cwd)
        self.runs.append(("skill:foo", git(cwd, "rev-parse", "HEAD")))
        broken = "BROKEN" in (Path(cwd) / LIB_A).read_text()
        return (1, "FAILED tests/test_foo.py::test_foo\n1 failed") if broken else (0, "1 passed")


class TestCompensationIgnoresNarrowing:
    """定期全套件是 lib 加選收窄的補償，自身的「觸及」判定不得收窄，否則漏選沒有下一層能發現。"""

    @pytest.fixture
    def merges(self, repo):
        """foo 匯入 lib 但看不出用到 a（漏選的殘留類別）；四筆合併中第 2 筆弄壞 a。"""
        write(repo, LIB_A, "x = 1\n")
        write(repo, FOO, "from lib.z import w\nload(PREFIX + 'udit.py')\n")
        git(repo, "add", LIB_A, FOO)
        git(repo, "commit", "-q", "-m", "lib and foo")
        baseline(repo, LibRunner())
        return [merge_change(repo, 1, "lib/n1.txt", "x\n"),
                merge_change(repo, 2, LIB_A, "x = 1  # BROKEN\n"),
                merge_change(repo, 3, ".claude/skills/foo/extra.py", "X = 2\n"),
                merge_change(repo, 4, "lib/n4.txt", "x\n")]

    def test_bisect_locates_lib_merge(self, repo, merges):
        assert periodic(repo, LibRunner()).run()["result"] == "red"
        assert read_state(repo)["blocked"]["skill:foo"]["culprit"] == merges[1]

    def test_lib_fix_triggers_rerun_of_blocked_suite(self, repo, merges):
        ps = periodic(repo, LibRunner())
        ps.run()
        merge_change(repo, 5, "lib/n5.txt", "x\n")
        assert ps.decide() != mg.TRIGGER_BLOCKED  # 對照：無關改動不觸發
        merge_change(repo, 6, LIB_A, "x = 1\n")
        assert ps.decide() == mg.TRIGGER_BLOCKED
        assert ps.run()["result"] == "green"
        assert read_state(repo)["blocked"] == {}


# ---------- 解除條件（acceptance 3） ----------

class TestUnblock:
    def _blocked(self, repo):
        _base, merges = _red_history(repo)
        runner = FakeRunner()
        ps = periodic(repo, runner)
        ps.run()
        return runner, ps, merges

    def test_fix_merge_passes_but_block_stays_until_rerun(self, repo):
        runner, ps, _merges = self._blocked(repo)
        make_branch(repo, "fix-foo", FOO, "VALUE = 1\n")
        out = wm.merge_branch_cas("fix-foo", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), runner, periodic=ps))
        assert out.ok, out.error
        assert "skill:foo" in read_state(repo)["blocked"]
        assert ps.decide() == mg.TRIGGER_BLOCKED  # 修正觸及暫停中套件：強制重跑

    def test_rerun_green_after_fix_unblocks_and_merges_resume(self, repo):
        runner, ps, _merges = self._blocked(repo)
        make_branch(repo, "fix-foo", FOO, "VALUE = 1\n")
        assert wm.merge_branch_cas("fix-foo", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), runner, periodic=ps)).ok
        assert ps.run()["result"] == "green"
        assert read_state(repo)["blocked"] == {}
        assert "[定期全套件] 解除｜套件 skill:foo" in log_text(repo)
        make_branch(repo, "feat-foo", ".claude/skills/foo/more.py", "Y = 3\n")
        out = wm.merge_branch_cas("feat-foo", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), runner, periodic=ps))
        assert out.ok, out.error

    def test_revert_then_rerun_green_unblocks(self, repo):
        runner, ps, merges = self._blocked(repo)
        git(repo, "revert", "--no-edit", "-m", "1", merges[1])
        assert ps.decide() == mg.TRIGGER_BLOCKED
        assert ps.run()["result"] == "green"
        assert read_state(repo)["blocked"] == {}

    def test_rerun_still_red_keeps_block_and_culprit(self, repo):
        runner, ps, merges = self._blocked(repo)
        merge_change(repo, 9, ".claude/skills/foo/other.py", "Z = 1\n")
        before = len(runner.runs)
        assert ps.run()["result"] == "red"
        info = read_state(repo)["blocked"]["skill:foo"]
        assert info["culprit"] == merges[1]
        assert len([1 for s, _ in runner.runs[before:] if s == "skill:foo"]) == 1  # 不重複二分

    def test_unrelated_merges_do_not_force_rerun_while_blocked(self, repo):
        runner, ps, _merges = self._blocked(repo)
        merge_change(repo, 9, "lib/q.txt", "q\n")
        assert periodic(repo, idle=False).decide() is None


# ---------- 未判定：套件卡住或總時長逾時不是紅燈（3.10.0-W1-586.2） ----------

def hung_outcome(text="tests/test_x.py::test_slow "):
    outcome = mg.SuiteOutcome(mg.HANG_RC, text, 301.0)
    outcome.hung, outcome.process_snapshot = True, "pid ppid pgid"
    return outcome


def refused_outcome():
    """名額閘門放棄等待的執行結果。"""
    outcome = mg.SuiteOutcome(125, "", 0.0)
    outcome.slot_refused = True
    return outcome


class HangRunner(FakeRunner):
    """skill:foo 在 FOO 含 HANG 字樣、或快照 HEAD 在 hang_heads 內時卡住；其餘同 FakeRunner。"""

    def __init__(self, hang_heads=(), rc=None):
        super().__init__()
        self.hang_heads, self.rc = set(hang_heads), rc

    def __call__(self, argv, cwd):
        if "pub" not in argv and _suite_of(argv) == "skill:foo":
            head = git(cwd, "rev-parse", "HEAD")
            if "HANG" in (Path(cwd) / FOO).read_text() or head in self.hang_heads:
                self.runs.append(("skill:foo", head))
                if self.rc is None:
                    return hung_outcome()
                return refused_outcome() if self.rc == 125 else (self.rc, "step 3\n")
        return super().__call__(argv, cwd)


class TestUndeterminedPeriodic:
    def hung_setup(self, repo, rc=None):
        base = baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 1  # HANG\n")
        runner = HangRunner(rc=rc)
        return base, runner, periodic(repo, runner)

    def test_hang_is_not_bisected_not_blocked_and_baselines_do_not_advance(self, repo):
        base, runner, ps = self.hung_setup(repo)
        merge_change(repo, 2, "lib/n2.txt", "x\n")
        merge_change(repo, 3, "lib/n3.txt", "x\n")
        result = ps.run()
        state = read_state(repo)
        assert result["result"] == "undetermined"
        assert len([1 for s, _ in runner.runs if s == "skill:foo"]) == 1  # 沒有二分重跑
        assert state["blocked"] == {}
        assert "skill:foo" not in state["suite_green"] or state["suite_green"]["skill:foo"] == base
        assert state["last_green"] == base  # 綠燈基準不推進
        assert state["last_run"]["head"] == git(repo, "rev-parse", "main")  # last_run 照常更新
        assert state["last_run"]["result"] == "undetermined"

    def test_contrast_red_bisects_and_blocks(self, repo):
        baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 1  # BROKEN\n")
        merge_change(repo, 2, "lib/n2.txt", "x\n")
        runner = HangRunner()
        result = periodic(repo, runner).run()
        assert result["result"] == "red"
        assert "skill:foo" in read_state(repo)["blocked"]

    def test_total_timeout_124_is_undetermined_too(self, repo):
        _base, _runner, ps = self.hung_setup(repo, rc=124)
        assert ps.run()["result"] == "undetermined"
        assert read_state(repo)["blocked"] == {}

    def test_consecutive_count_is_recorded_in_state_log_and_stderr(self, repo, capsys):
        _base, runner, ps = self.hung_setup(repo)
        ps.run()
        merge_change(repo, 2, "lib/n2.txt", "x\n")
        capsys.readouterr()
        ps.run()
        info = read_state(repo)["undetermined"]["skill:foo"]
        assert info["count"] == 2 and info["head"] == git(repo, "rev-parse", "main") and info["since"]
        assert "連續 2 次" in log_text(repo)
        assert "連續 2 次" in capsys.readouterr().err

    def test_green_or_red_clears_the_count(self, repo):
        _base, runner, ps = self.hung_setup(repo)
        ps.run()
        assert "skill:foo" in read_state(repo)["undetermined"]
        merge_change(repo, 2, FOO, "VALUE = 1\n")
        assert ps.run()["result"] == "green"
        state = read_state(repo)
        assert "skill:foo" not in (state.get("undetermined") or {})
        assert state["suite_green"]["skill:foo"] == git(repo, "rev-parse", "main")
        assert state["last_green"] == git(repo, "rev-parse", "main")

    def test_existing_block_is_kept_not_released_when_the_suite_hangs(self, repo):
        _base, merges = _red_history(repo)
        ps = periodic(repo, HangRunner())
        ps.run()
        before = read_state(repo)["blocked"]["skill:foo"]
        merge_change(repo, 9, FOO, "VALUE = 1  # HANG\n")
        assert ps.run()["result"] == "undetermined"
        state = read_state(repo)
        assert state["blocked"]["skill:foo"]["culprit"] == before["culprit"]  # 暫停與定位原封不動
        assert state["suite_green"].get("skill:foo") != git(repo, "rev-parse", "main")
        assert "skill:foo" in state["undetermined"]

    def test_hang_during_bisect_stops_bisect_names_no_commit_and_still_blocks(self, repo):
        _base, merges = _red_history(repo)
        runner = HangRunner(hang_heads=[merges[1]])  # 二分中點 m2 卡住；head 實測為紅燈
        result = periodic(repo, runner).run()
        info = read_state(repo)["blocked"]["skill:foo"]
        assert result["result"] == "red"
        assert info["culprit"] is None and info["red_head"] == merges[3]
        assert "二分" in info["reason"] and "未判定" in info["reason"]

    def test_gate_does_not_narrow_lib_and_forces_full_suite_while_undetermined(self, repo, capsys):
        _base, runner, ps = self.hung_setup(repo)
        gate = mg.MergeGate(str(repo), FakeRunner(), periodic=ps)
        assert gate.narrow_lib is True  # 對照：沒有未判定時照常收窄
        ps.run()
        ps.run()
        assert gate.narrow_lib is False
        make_branch(repo, "feat-foo", ".claude/skills/foo/more.py", "Y = 3\n")
        capsys.readouterr()
        out = wm.merge_branch_cas("feat-foo", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), FakeRunner(), periodic=ps, test_selector=lambda *_a: [".claude/skills/foo/tests/test_foo.py"]))
        text = capsys.readouterr().out
        assert out.ok, out.error
        assert "WARNING" in text and "skill:foo" in text and "連續 2 次" in text
        assert "套件未判定中" in log_text(repo)  # 不跑子集

    def test_entries_for_suites_no_longer_present_are_dropped(self, repo):
        """已不存在的套件留在 undetermined 會讓 lib 收窄長期停用：每輪剔除不在本輪套件清單內者。"""
        _base, runner, ps = self.hung_setup(repo)
        ps.run()
        state = read_state(repo)
        state["undetermined"]["skill:gone"] = {"count": 3, "since": "2026-01-01T00:00:00", "head": "x",
                                              "last_line": ""}
        (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))
        ps.run()
        assert set(read_state(repo)["undetermined"]) == {"skill:foo"}

    def test_unrelated_suite_merge_is_unaffected_by_foo_undetermined(self, repo):
        _base, runner, ps = self.hung_setup(repo)
        ps.run()
        make_branch(repo, "feat-lib", "lib/z.txt", "z\n")
        out = wm.merge_branch_cas("feat-lib", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), FakeRunner(), periodic=ps))
        assert out.ok, out.error


# ---------- 名額等待逾時（125，測試未執行）不是紅燈（3.11.0-W1-495） ----------

class PubWaitRunner(FakeRunner):
    """生成產物的命令（flutter pub get）等不到名額。"""

    def __call__(self, argv, cwd):
        return refused_outcome() if "pub" in argv else super().__call__(argv, cwd)


class TestSlotWaitPeriodic:
    def test_slot_wait_is_not_bisected_not_blocked_and_baselines_do_not_advance(self, repo):
        base = baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 1  # HANG\n")
        merge_change(repo, 2, "lib/n2.txt", "x\n")
        runner = HangRunner(rc=125)
        result = periodic(repo, runner).run()
        state = read_state(repo)
        assert result["result"] == "undetermined" and result["red"] == []
        assert len([1 for s, _ in runner.runs if s == "skill:foo"]) == 1  # 沒有二分重跑
        assert state["blocked"] == {}
        assert state["suite_green"]["skill:foo"] == base
        assert state["last_green"] == base
        assert state["last_run"]["result"] == "undetermined"
        assert "skill:foo" not in (state.get("undetermined") or {})  # 不累計次數
        assert "結果 未執行 skill:foo" in log_text(repo)

    def test_existing_block_is_kept_and_undetermined_count_unchanged(self, repo):
        _red_history(repo)
        periodic(repo, HangRunner()).run()
        state = read_state(repo)
        state["undetermined"] = {"skill:foo": {"count": 1, "since": "2026-01-01T00:00:00",
                                               "head": "x", "last_line": ""}}
        (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))
        green_before = state["suite_green"].get("skill:foo")
        merge_change(repo, 9, FOO, "VALUE = 1  # HANG\n")
        assert periodic(repo, HangRunner(rc=125)).run()["result"] == "undetermined"
        after = read_state(repo)
        assert after["blocked"] == state["blocked"]
        assert after["suite_green"].get("skill:foo") == green_before
        assert after["undetermined"] == state["undetermined"]

    def test_slot_wait_during_bisect_stops_bisect_and_still_blocks(self, repo):
        _base, merges = _red_history(repo)
        result = periodic(repo, HangRunner(hang_heads=[merges[1]], rc=125)).run()
        info = read_state(repo)["blocked"]["skill:foo"]
        assert result["result"] == "red"
        assert info["culprit"] is None and info["red_head"] == merges[3]
        assert "二分" in info["reason"] and "名額" in info["reason"]

    def test_slot_wait_while_generating_artifacts_is_not_red(self, repo):
        baseline(repo)
        merge_change(repo, 1, "lib/n1.txt", "x\n")
        result = periodic(repo, PubWaitRunner()).run()
        assert result["result"] == "undetermined" and result["red"] == []
        assert read_state(repo)["blocked"] == {}


class TestSlotWaitCompensation:
    """定期全套件沒跑到的套件沒有全套件結果可作補償：閘門對它跑全套件、不收窄、印 WARNING。"""

    def skipped_setup(self, repo):
        baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 1  # HANG\n")
        ps = periodic(repo, HangRunner(rc=125))
        ps.run()
        return ps

    def merge_foo(self, repo, ps, branch):
        make_branch(repo, branch, f".claude/skills/foo/{branch}.py", "Y = 3\n")
        return wm.merge_branch_cas(branch, repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), FakeRunner(), periodic=ps, test_selector=lambda *_a: [".claude/skills/foo/tests/test_foo.py"]))

    def test_skipped_suite_is_notified_and_next_merge_runs_full_with_warning(self, repo, capsys):
        baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 1  # HANG\n")
        ps = periodic(repo, HangRunner(rc=125))
        gate = mg.MergeGate(str(repo), FakeRunner(), periodic=ps)
        assert gate.narrow_lib is True  # 對照
        capsys.readouterr()
        ps.run()
        assert "[定期全套件] 未執行｜套件 skill:foo" in capsys.readouterr().err
        assert "[定期全套件] 未執行｜套件 skill:foo" in log_text(repo)
        entry = read_state(repo)["not_executed"]["skill:foo"]
        assert entry["head"] == git(repo, "rev-parse", "main") and entry["at"]
        assert gate.narrow_lib is False
        out = self.merge_foo(repo, ps, "after-skip")
        text = capsys.readouterr().out
        assert out.ok, out.error
        assert "WARNING" in text and "skill:foo" in text and "未執行" in text
        assert "退回全套件（套件未執行中）" in log_text(repo)

    def test_green_run_clears_the_entry_and_restores_subset(self, repo, capsys):
        ps = self.skipped_setup(repo)
        merge_change(repo, 2, FOO, "VALUE = 1\n")
        assert periodic(repo).run()["result"] == "green"
        assert read_state(repo)["not_executed"] == {}
        capsys.readouterr()
        assert self.merge_foo(repo, ps, "after-green").ok
        assert "WARNING" not in capsys.readouterr().out
        assert "套件 skill:foo 選中 1 檔" in log_text(repo)

    @pytest.mark.parametrize("rc,value", [(124, "HANG"), (None, "BROKEN")])
    def test_hung_or_red_run_clears_the_entry(self, repo, rc, value):
        self.skipped_setup(repo)
        merge_change(repo, 2, FOO, f"VALUE = 2  # {value}\n")
        periodic(repo, HangRunner(rc=rc)).run()
        assert read_state(repo)["not_executed"] == {}

    def test_state_without_the_field_is_read_as_empty(self, repo, capsys):
        baseline(repo)
        state = read_state(repo)
        state.pop("not_executed", None)
        (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))
        ps = periodic(repo)
        assert mg.MergeGate(str(repo), FakeRunner(), periodic=ps).narrow_lib is True
        capsys.readouterr()
        assert self.merge_foo(repo, ps, "old-state").ok
        assert "WARNING" not in capsys.readouterr().out


# ---------- 執行權以程序身分判定、只寫回本輪結果、新紅燈重跑一次（3.11.0-W1-529） ----------

posix_only = pytest.mark.skipif(os.name == "nt", reason="ps 與 SIGTERM 處置僅限 POSIX")
_LSTART_FORMAT = "%a %b %d %H:%M:%S %Y"


def _lstart(pid):
    """測試自己的對照值：不經受測函式取得程序開始時刻。"""
    proc = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C", "TZ": "UTC0"})
    return proc.stdout.strip()


def _shifted(lstart, seconds):
    return (datetime.strptime(lstart, _LSTART_FORMAT) + timedelta(seconds=seconds)).strftime(_LSTART_FORMAT)


def _marker(pid, proc_started, age_seconds):
    return {"pid": pid, "head": "x", "started_epoch": mg.time.time() - age_seconds, "proc_started": proc_started}


@posix_only
class TestProcessIdentity:
    FIVE_HOURS = 5 * 3600

    def decide(self, repo, running):
        baseline(repo)
        _set_running(repo, running)
        return periodic(repo, idle=False).decide()

    def test_same_process_past_timeout_is_still_live(self, repo):
        assert self.decide(repo, _marker(os.getpid(), _lstart(os.getpid()), self.FIVE_HOURS)) is None

    @pytest.mark.parametrize("shift,stale", [(1, False), (-1, False), (10, True), (-3600, True)])
    def test_start_time_tolerance(self, repo, shift, stale):
        running = _marker(os.getpid(), _shifted(_lstart(os.getpid()), shift), self.FIVE_HOURS)
        assert self.decide(repo, running) == (mg.TRIGGER_STALE if stale else None)

    def test_reused_pid_is_stale_within_timeout(self, repo):
        running = _marker(os.getpid(), _shifted(_lstart(os.getpid()), -86400), 3600)
        assert self.decide(repo, running) == mg.TRIGGER_STALE

    def test_dead_pid_with_proc_started_is_stale(self, repo):
        assert self.decide(repo, _marker(_dead_pid(), _lstart(os.getpid()), 0)) == mg.TRIGGER_STALE

    def test_unparsable_marker_value_is_compared_as_text(self, repo):
        assert self.decide(repo, _marker(os.getpid(), "garbage", 0)) == mg.TRIGGER_STALE

    @pytest.mark.parametrize("age,stale", [(0, False), (5 * 3600, True)])
    def test_unavailable_current_value_falls_back_to_timeout(self, repo, monkeypatch, age, stale):
        running = _marker(os.getpid(), _lstart(os.getpid()), age)
        monkeypatch.setenv("PATH", "")  # 找不到 ps
        assert mg.running_status(running) == (mg.RUNNING_STALE if stale else mg.RUNNING_LIVE)

    def test_proc_started_ignores_locale_and_timezone(self, monkeypatch):
        default = mg.proc_started(os.getpid())
        assert default
        monkeypatch.setenv("LC_ALL", "zh_TW.UTF-8")
        monkeypatch.setenv("TZ", "UTC")
        assert mg.proc_started(os.getpid()) == default
        monkeypatch.setenv("TZ", "Asia/Taipei")
        assert mg.proc_started(os.getpid()) == default

    def test_proc_started_of_missing_process_is_none(self):
        assert mg.proc_started(_dead_pid()) is None

    def test_claim_records_proc_started(self, repo):
        baseline(repo)
        seen = []

        def peek():
            seen.append(read_state(repo)["running"])

        periodic(repo, InterleaveRunner(peek)).run()
        assert seen[0]["proc_started"] == _lstart(os.getpid())


class InterleaveRunner(FakeRunner):
    """第一次跑套件時執行一次 during()，模擬他輪在本輪執行期間寫入狀態檔。"""

    def __init__(self, during):
        super().__init__()
        self.during = during

    def __call__(self, argv, cwd):
        if self.during is not None and "pub" not in argv:
            during, self.during = self.during, None
            during()
        return super().__call__(argv, cwd)


def _newer_state(head):
    return {"suite_green": {"flutter": head}, "blocked": {"skill:foo": {"red_head": head, "culprit": None}},
            "undetermined": {}, "not_executed": {}, "unstable": {},
            "last_run": {"head": head, "result": "red", "at": "2026-01-02T00:00:00"}, "last_green": head,
            "running": {"pid": os.getppid(), "head": head, "started_epoch": 1.0}}


def _write_state(repo, state):
    (repo / mg.PERIODIC_STATE_FILE).write_text(json.dumps(state))


class TestWriteBack:
    def test_older_round_does_not_overwrite_newer_round(self, repo):
        baseline(repo)
        old_head = git(repo, "rev-parse", "main")
        written = {}

        def newer_round():
            head = merge_change(repo, 1, "lib/n1.txt", "x\n")
            written.update(_newer_state(head))
            _write_state(repo, written)

        periodic(repo, InterleaveRunner(newer_round)).run()
        assert read_state(repo) == written
        newer_head = written["last_run"]["head"]
        assert (f"[定期全套件] 結果不寫回｜main {old_head[:12]}｜已有較新的一輪 {newer_head[:12]}"
                in log_text(repo))

    def test_same_head_result_is_written_and_unknown_fields_kept(self, repo):
        baseline(repo)
        head = git(repo, "rev-parse", "main")

        def other_round():
            _write_state(repo, {**_newer_state(head), "extra": 1})

        assert periodic(repo, InterleaveRunner(other_round)).run()["result"] == "green"
        state = read_state(repo)
        assert state["blocked"] == {} and state["last_run"]["result"] == "green"
        assert state["extra"] == 1
        assert state["running"]["pid"] == os.getppid()  # 他人的標記不移除

    def test_marker_with_same_pid_but_other_process_is_kept(self, repo):
        baseline(repo)
        foreign = {"pid": os.getpid(), "head": "x", "started_epoch": 1.0, "proc_started": "other"}

        def replace_marker():
            _write_state(repo, {**read_state(repo), "running": foreign})

        periodic(repo, InterleaveRunner(replace_marker)).run()
        assert read_state(repo)["running"] == foreign

    def test_unreadable_state_at_the_end_is_rewritten(self, repo):
        baseline(repo)

        def corrupt():
            (repo / mg.PERIODIC_STATE_FILE).write_text("{broken")

        periodic(repo, InterleaveRunner(corrupt)).run()
        state = read_state(repo)
        assert state["last_run"]["result"] == "green" and "running" not in state

    @posix_only
    def test_sigterm_removes_only_own_marker(self, repo):
        baseline(repo)
        before = read_state(repo)
        ps = periodic(repo, InterleaveRunner(lambda: os.kill(os.getpid(), signal.SIGTERM)))
        with pytest.raises(KeyboardInterrupt):
            ps.run()
        assert read_state(repo) == before

    @posix_only
    def test_sigterm_keeps_foreign_marker_and_newer_results(self, repo):
        baseline(repo)
        written = _newer_state(git(repo, "rev-parse", "main"))

        def other_then_term():
            _write_state(repo, written)
            os.kill(os.getpid(), signal.SIGTERM)

        with pytest.raises(KeyboardInterrupt):
            periodic(repo, InterleaveRunner(other_then_term)).run()
        assert read_state(repo) == written


class FlakyRunner(FakeRunner):
    """skill:foo 依序回傳 codes（"hang" 為卡住），用完後依內容判定。"""

    def __init__(self, *codes):
        super().__init__()
        self.codes = list(codes)

    def __call__(self, argv, cwd):
        if "pub" not in argv and _suite_of(argv) == "skill:foo" and self.codes:
            self.runs.append(("skill:foo", git(cwd, "rev-parse", "HEAD")))
            code = self.codes.pop(0)
            if code == "hang":
                return hung_outcome()
            if code == 125:
                return refused_outcome()
            return code, "FAILED tests/test_x.py::test_flaky\n1 failed"
        return super().__call__(argv, cwd)


class TestRerunNewRed:
    def setup_change(self, repo):
        base = baseline(repo)
        head = merge_change(repo, 1, ".claude/skills/foo/extra.py", "X = 2\n")
        return base, head

    def test_red_then_green_is_unstable_not_blocked(self, repo):
        base, head = self.setup_change(repo)
        runner = FlakyRunner(1)
        result = periodic(repo, runner).run()
        state = read_state(repo)
        assert [h for s, h in runner.runs if s == "skill:foo"] == [head, head]  # 沒有二分
        assert result["result"] == "undetermined" and result["red"] == []
        assert state["blocked"] == {}
        assert state["suite_green"]["skill:foo"] == base
        assert state["unstable"]["skill:foo"]["head"] == head and state["unstable"]["skill:foo"]["at"]
        assert state["last_run"]["result"] == "undetermined" and state["last_green"] == base
        log = log_text(repo)
        assert f"[定期全套件] 不穩定｜套件 skill:foo｜main {head[:12]}｜同一提交重跑轉綠" in log
        assert f"結束｜main {head[:12]}｜結果 不穩定 skill:foo" in log

    def test_next_round_rewrites_unstable(self, repo):
        self.setup_change(repo)
        periodic(repo, FlakyRunner(1)).run()
        assert periodic(repo).run()["result"] == "green"
        assert read_state(repo)["unstable"] == {}

    def test_unstable_clears_undetermined_and_not_executed(self, repo):
        self.setup_change(repo)
        state = read_state(repo)
        state["undetermined"] = {"skill:foo": {"count": 1, "since": "s", "head": "x", "last_line": ""}}
        state["not_executed"] = {"skill:foo": {"head": "x", "at": "a"}}
        _write_state(repo, state)
        periodic(repo, FlakyRunner(1)).run()
        after = read_state(repo)
        assert after["undetermined"] == {} and after["not_executed"] == {}

    def test_red_twice_blocks_and_locates(self, repo):
        _base, head = self.setup_change(repo)
        runner = FlakyRunner(1, 1)
        assert periodic(repo, runner).run()["red"] == ["skill:foo"]
        assert read_state(repo)["blocked"]["skill:foo"]["culprit"] == head
        assert [h for s, h in runner.runs if s == "skill:foo"] == [head, head]

    @pytest.mark.parametrize("second,field", [("hang", "undetermined"), (125, "not_executed")])
    def test_rerun_without_result_follows_that_category(self, repo, second, field):
        self.setup_change(repo)
        result = periodic(repo, FlakyRunner(1, second)).run()
        state = read_state(repo)
        assert result["red"] == [] and state["blocked"] == {}
        assert "skill:foo" in state[field] and state["unstable"] == {}


class TestPeriodicLinePrefix:
    def test_periodic_run_and_bisect_log_no_merge_gate_suite_lines(self, repo):
        _red_history(repo)
        (repo / ".claude/logs/worktree-merge.log").write_text("")
        periodic(repo).run()
        log = log_text(repo)
        assert "[合併前測試] 套件" not in log
        assert "[定期全套件] 套件 skill:foo：紅燈" in log
        assert mg._recent_green_seconds(str(repo)) == {}

    def test_estimate_uses_only_merge_gate_lines(self, tmp_path):
        log = tmp_path / ".claude/logs/worktree-merge.log"
        log.parent.mkdir(parents=True)
        lines = [f"[合併前測試] 套件 flutter：綠燈｜1 passed｜耗時 {s}.0s" for s in (10, 11, 12, 13, 14)]
        lines += [f"[定期全套件] 套件 flutter：綠燈｜1 passed｜耗時 {s}.0s" for s in (1000, 1001, 1002, 1003, 1004)]
        log.write_text("\n".join(lines) + "\n")
        assert mg.suite_estimate_seconds(["flutter"], str(tmp_path)) == 12


# ---------- 定期全套件沿用未觸及套件的綠燈（3.12.0-W1-057） ----------

def _ran(runner):
    return [s for s, _ in runner.runs]


class TestPeriodicReuse:
    def test_untouched_suite_is_reused_and_logged(self, repo):
        base = baseline(repo, full_next=False)
        merge_change(repo, 1, "lib/n1.txt", "x\n")
        runner = FakeRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert _ran(runner) == ["flutter"]
        assert f"[定期全套件] 套件 skill:foo：沿用｜沿用 {base[:12]} 的驗證結果" in log_text(repo)
        assert read_state(repo)["suite_green"]["skill:foo"] == base  # 沿用不推進：下一輪仍對實跑過的 commit 比對

    def test_touched_suite_runs_and_planted_failure_is_red(self, repo):
        baseline(repo, full_next=False)
        merge_change(repo, 1, FOO, "VALUE = 1  # BROKEN\n")
        runner = FakeRunner()
        assert periodic(repo, runner).run()["red"] == ["skill:foo"]
        assert "flutter" not in _ran(runner)

    def test_lib_importer_runs_and_planted_failure_is_red(self, repo):
        write(repo, LIB_A, "x = 1\n")
        write(repo, FOO, "from lib.a import x\n")
        git(repo, "add", LIB_A, FOO)
        git(repo, "commit", "-q", "-m", "lib and foo")
        baseline(repo, LibRunner(), full_next=False)
        merge_change(repo, 1, LIB_A, "x = 1  # BROKEN\n")
        assert periodic(repo, LibRunner()).run()["red"] == ["skill:foo"]

    @pytest.mark.parametrize("field,entry", [
        ("blocked", {"red_head": "x", "culprit": None}),
        ("undetermined", {"count": 1, "since": "s", "head": "x", "last_line": ""}),
        ("not_executed", {"head": "x", "at": "a"}),
        ("unstable", {"head": "x", "at": "a"}),
    ])
    def test_suite_without_trustworthy_result_is_not_reused(self, repo, field, entry):
        baseline(repo, full_next=False)
        state = read_state(repo)
        state[field] = {"skill:foo": entry}
        _write_state(repo, state)
        runner = FakeRunner()
        periodic(repo, runner).run()
        assert _ran(runner) == ["skill:foo"]

    def test_unknown_recorded_commit_runs(self, repo):
        baseline(repo, full_next=False)
        state = read_state(repo)
        state["suite_green"]["skill:foo"] = "0" * 40
        _write_state(repo, state)
        runner = FakeRunner()
        periodic(repo, runner).run()
        assert _ran(runner) == ["skill:foo"]

    def test_every_nth_round_runs_everything_and_catches_what_selection_misses(self, repo):
        """改動不觸及任何套件但套件實際已壞（環境變動、間歇失敗）：只有強制全部實跑的輪次抓得到。"""

        class EnvBroken(FakeRunner):
            def __call__(self, argv, cwd):
                outcome = super().__call__(argv, cwd)
                return (1, "1 failed") if "pub" not in argv and _suite_of(argv) == "skill:foo" else outcome

        assert mg.PERIODIC_FULL_RUN_EVERY == 2  # 沿用一輪、下一輪強制
        baseline(repo, full_next=False)
        runner = EnvBroken()
        for i in range(mg.PERIODIC_FULL_RUN_EVERY - 1):
            merge_change(repo, i + 1, f"note{i}.txt", "x\n")  # 不在任何套件範圍
            assert periodic(repo, runner).run()["result"] == "green"
        assert runner.runs == []
        merge_change(repo, 20, "note-last.txt", "x\n")
        assert periodic(repo, runner).run()["red"] == ["skill:foo"]
        assert "flutter" in _ran(runner)
        assert read_state(repo)["rounds_since_full"] == 0
        assert "[定期全套件] 本輪強制全部實跑" in log_text(repo)

    @pytest.mark.parametrize("value", [None, "1", True, -1])
    def test_missing_or_bad_round_counter_forces_full_run(self, repo, value):
        baseline(repo, full_next=False)
        state = read_state(repo)
        state["rounds_since_full"] = value
        _write_state(repo, state)
        runner = FakeRunner()
        periodic(repo, runner).run()
        assert sorted(_ran(runner)) == ["flutter", "skill:foo"]


class TestMergeGreenRecord:
    """合併閘門跑過的全套件綠燈可供定期全套件沿用；子集綠燈不可。"""

    def merge(self, repo, selector=None):
        make_branch(repo, "feat-foo", ".claude/skills/foo/more.py", "Y = 3\n")
        gate = mg.MergeGate(str(repo), FakeRunner(), periodic=periodic(repo),
                            test_selector=selector or (lambda *_a: None))
        out = wm.merge_branch_cas("feat-foo", repo=str(repo), pre_merge_check=gate)
        assert out.ok, out.error
        return git(repo, "rev-parse", "main")

    def test_full_green_is_recorded_and_reused(self, repo):
        base = baseline(repo, full_next=False)
        merged = self.merge(repo)
        state = read_state(repo)
        assert state["merge_green"] == {"skill:foo": merged}
        assert state["suite_green"]["skill:foo"] == base  # 二分基準不受合併綠燈影響
        runner = FakeRunner()
        periodic(repo, runner).run()
        assert "skill:foo" not in _ran(runner)
        assert f"[定期全套件] 套件 skill:foo：沿用｜沿用 {merged[:12]}" in log_text(repo)

    def test_subset_green_is_not_recorded(self, repo):
        baseline(repo, full_next=False)
        self.merge(repo, selector=lambda *_a: [".claude/skills/foo/tests/test_foo.py"])
        assert "選中 1 檔" in log_text(repo)
        assert "merge_green" not in read_state(repo)
        runner = FakeRunner()
        periodic(repo, runner).run()
        assert "skill:foo" in _ran(runner)

    def test_changed_files_only_green_is_not_recorded(self, repo):
        """宣告 changed_files 的套件在閘門只檢查改動檔，不是全套件；對照同範圍、無此欄位的套件有記入。"""
        write(repo, mg.DECLARATION_PATH,
              "suites:\n"
              "  whole:\n    prefixes: [src/]\n    command: [run-whole]\n"
              "  lint:\n    prefixes: [src/]\n    command: [run-lint]\n    changed_files: '\\.txt$'\n")
        git(repo, "add", mg.DECLARATION_PATH)
        git(repo, "commit", "-q", "-m", "declare")
        baseline(repo, full_next=False)
        make_branch(repo, "feat-src", "src/a.txt", "a\n")
        out = wm.merge_branch_cas("feat-src", repo=str(repo), pre_merge_check=mg.MergeGate(
            str(repo), FakeRunner(), periodic=periodic(repo)))
        assert out.ok, out.error
        assert set(read_state(repo)["merge_green"]) == {"whole"}

    def test_record_written_during_a_round_survives_its_write_back(self, repo):
        baseline(repo)
        ps = periodic(repo, InterleaveRunner(lambda: periodic(repo).record_green(["skill:other"], "abc")))
        ps.run()
        assert read_state(repo)["merge_green"] == {"skill:other": "abc"}

    def test_red_round_drops_the_record(self, repo):
        baseline(repo, full_next=False)
        periodic(repo).record_green(["skill:foo"], git(repo, "rev-parse", "main"))
        merge_change(repo, 1, FOO, "VALUE = 1  # BROKEN\n")
        assert periodic(repo).run()["red"] == ["skill:foo"]
        assert "skill:foo" not in read_state(repo)["merge_green"]

    def test_unreadable_state_is_not_overwritten(self, repo):
        baseline(repo)
        (repo / mg.PERIODIC_STATE_FILE).write_text("{broken")
        periodic(repo).record_green(["skill:foo"], "abc")
        assert (repo / mg.PERIODIC_STATE_FILE).read_text() == "{broken"


# ---------- 分段取名額與讓位給排隊中的合併（3.12.0-W1-058） ----------

SEG_DIR = ".claude/skills/foo"
SEG_FILES = [f"{SEG_DIR}/tests/test_{n}.py" for n in ("a", "b", "c", "d", "e")] + [f"{SEG_DIR}/tests/sub/test_f.py"]


def _segment_fixture(repo, monkeypatch):
    """skill:foo 帶 pyproject 與多個測試檔，並指定分 3 段。"""
    write(repo, f"{SEG_DIR}/pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    (repo / f"{SEG_DIR}/tests/test_foo.py").unlink()
    for path in SEG_FILES:
        write(repo, path, f"def test_{Path(path).stem}():\n    pass\n")
    write(repo, f"{SEG_DIR}/tests/helper.py", "X = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "segment fixture")
    monkeypatch.setattr(gp, "PERIODIC_SEGMENT_COUNTS", {"skill:foo": 3})


class SegmentRunner:
    """依 argv 的測試檔（未指定即全部）找 BROKEN 字樣；記錄每次 skill:foo 的檔案清單與當下持有者。"""

    def __init__(self, interrupt_at=None, whole_green=False):
        self.calls, self.holders = [], []
        self.interrupt_at, self.whole_green = interrupt_at, whole_green

    def __call__(self, argv, cwd):
        if "pub" in argv or _suite_of(argv) != "skill:foo":
            return FakeRunner()(argv, cwd)
        files = [f"{SEG_DIR}/{a}" for a in argv if a.startswith("tests/") and a.endswith(".py")]
        self.calls.append(files)
        assert ("-c" in argv) == bool(files)  # 分段命令固定套件目錄的 pytest 設定
        self.holders.append([info["command"][0] for _p, info in slot_gate.read_holders(slot_gate.slot_dir())])
        if self.interrupt_at == len(self.calls):
            raise KeyboardInterrupt
        if not files and self.whole_green:
            return 0, "1 passed"
        root = Path(cwd)
        targets = files or [str(p.relative_to(root)) for p in (root / SEG_DIR / "tests").rglob("test_*.py")]
        broken = any("BROKEN" in (root / t).read_text() for t in targets)
        return (1, "FAILED tests/test_x.py::test_boom\n1 failed") if broken else (0, "1 passed")


class TestSegments:
    def test_union_of_segments_equals_pytest_collection(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        runner = SegmentRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert len(runner.calls) == 3
        ran = [f for call in runner.calls for f in call]
        collected = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                                   cwd=repo / SEG_DIR, capture_output=True, text=True, check=True).stdout
        expected = {f"{SEG_DIR}/{line.split('::')[0]}" for line in collected.splitlines() if "::" in line}
        assert sorted(ran) == sorted(expected) == sorted(SEG_FILES)

    def test_each_segment_takes_slot_once_and_releases(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        runner = SegmentRunner()
        periodic(repo, runner).run()
        assert runner.holders == [["periodic-segment"]] * 3
        assert slot_gate.read_holders(slot_gate.slot_dir()) == []
        assert log_text(repo).count("分段｜套件 skill:foo") == 3

    @pytest.mark.parametrize("victim", [SEG_FILES[0], SEG_FILES[2], SEG_FILES[-1]])
    def test_failure_in_any_segment_is_red_and_bisected(self, repo, monkeypatch, victim):
        _segment_fixture(repo, monkeypatch)
        baseline(repo, SegmentRunner())
        merge_change(repo, 1, "lib/n.txt", "x\n")
        culprit = merge_change(repo, 2, victim, "def test_x():\n    assert 0  # BROKEN\n")
        merge_change(repo, 3, "lib/m.txt", "x\n")
        result = periodic(repo, SegmentRunner()).run()
        assert result["red"] == ["skill:foo"]
        assert read_state(repo)["blocked"]["skill:foo"]["culprit"] == culprit

    def test_segment_red_but_whole_green_is_unstable(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        write(repo, SEG_FILES[0], "# BROKEN\n")
        git(repo, "commit", "-q", "-am", "plant")
        result = periodic(repo, SegmentRunner(whole_green=True)).run()
        assert result["red"] == []
        state = read_state(repo)
        assert "skill:foo" in state["unstable"] and "skill:foo" not in state["suite_green"]

    def test_blocked_suite_runs_whole(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        baseline(repo, SegmentRunner())
        merge_change(repo, 1, SEG_FILES[1], "# BROKEN\n")
        periodic(repo, SegmentRunner()).run()
        runner = SegmentRunner()
        periodic(repo, runner).run()
        assert runner.calls == [[]]

    def test_custom_collection_hook_disables_segmenting(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        write(repo, f"{SEG_DIR}/tests/conftest.py", 'collect_ignore = ["test_a.py"]\n')
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "conftest")
        runner = SegmentRunner()
        periodic(repo, runner).run()
        assert runner.calls == [[]]

    def test_slot_refused_is_not_executed(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        monkeypatch.setattr(slot_gate, "acquire_slot", lambda *a, **k: (None, slot_gate.SLOT_WAIT_EXIT_CODE))
        runner = SegmentRunner()
        result = periodic(repo, runner).run()
        assert runner.calls == [] and result["red"] == []
        assert "skill:foo" in read_state(repo)["not_executed"]

    def test_interrupt_mid_segment_releases_slot_without_result(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        with pytest.raises(KeyboardInterrupt):
            periodic(repo, SegmentRunner(interrupt_at=2)).run()
        assert slot_gate.read_holders(slot_gate.slot_dir()) == []
        state = read_state(repo)
        assert "running" not in state and "last_run" not in state


class TestYieldToMerges:
    @pytest.fixture(autouse=True)
    def fast(self, repo, monkeypatch):
        _segment_fixture(repo, monkeypatch)
        monkeypatch.setattr(gp, "PERIODIC_YIELD_POLL_SECONDS", 0.01)
        slot_gate._prepare_dir(slot_gate.slot_dir())

    def test_next_segment_waits_for_queued_merge(self, repo, monkeypatch):
        directory = slot_gate.slot_dir()
        name = slot_gate._enqueue(directory, ["merge-gate", "feat"], 1.0)
        runner, polls = SegmentRunner(), []

        def sleep(_seconds):
            polls.append(len(runner.calls))
            if len(polls) == 3:
                slot_gate._dequeue(directory, name)

        monkeypatch.setattr(gp, "_sleep", sleep)
        periodic(repo, runner).run()
        assert polls == [0, 0, 0]  # 合併離隊前沒有任何一段啟動
        assert len(runner.calls) == 3
        assert "讓位給合併" in log_text(repo)

    def test_advances_after_yield_limit(self, repo, monkeypatch):
        monkeypatch.setattr(gp, "PERIODIC_YIELD_LIMIT_SECONDS", 0.05)
        monkeypatch.setattr(slot_gate, "command_present", lambda *_a: True)  # 合併持續在場
        runner = SegmentRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert len(runner.calls) == 3
        assert log_text(repo).count("讓位達上限") == 3

    def test_detection_failure_does_not_yield(self, repo, monkeypatch, capsys):
        def boom(*_a):
            raise OSError("boom")

        monkeypatch.setattr(slot_gate, "command_present", boom)
        runner = SegmentRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert len(runner.calls) == 3
        assert "合併排隊判定失敗" in capsys.readouterr().err


class TestCommandPresent:
    def test_waiting_holder_dead_and_missing_dir(self, tmp_path):
        directory = str(tmp_path / "s")
        assert slot_gate.command_present(directory, "merge-gate") is False
        slot_gate._prepare_dir(directory)
        slot_gate._enqueue(directory, ["periodic-segment", "hooks"], 1.0)
        assert slot_gate.command_present(directory, "merge-gate") is False
        holder = tmp_path / "s" / "heavy-slot-0.holder.json"
        holder.write_text(json.dumps({"pid": _dead_pid(), "command": ["merge-gate", "x"]}))
        assert slot_gate.command_present(directory, "merge-gate") is False
        holder.write_text(json.dumps({"pid": os.getpid(), "command": ["merge-gate", "x"]}))
        assert slot_gate.command_present(directory, "merge-gate") is True
        holder.unlink()
        slot_gate._enqueue(directory, ["merge-gate", "x"], 1.0)
        assert slot_gate.command_present(directory, "merge-gate") is True


# ---------- changed_files 套件自自身綠燈基準算改動範圍（3.11.0-W1-550） ----------

LINT_DECL = "suites:\n  lint:\n    prefixes: [lib/]\n    command: [run-lint]\n    changed_files: '\\.txt$'\n"
BAD = "lib/bad.txt"


class LintRunner(FakeRunner):
    """lint 套件只看 argv 附加的改動檔：任一含 BROKEN 即紅。rc 非 None 時 lint 固定回該結束碼。"""

    def __init__(self, rc=None):
        super().__init__()
        self.rc = rc
        self.lint_files = []  # 每次啟動 lint 子程序時附加的檔案

    def __call__(self, argv, cwd):
        if "run-lint" not in argv:
            return super().__call__(argv, cwd)
        files = argv[argv.index("run-lint") + 1:]
        self.lint_files.append(files)
        if self.rc is not None:
            return refused_outcome() if self.rc == 125 else (self.rc, "no result")
        broken = any("BROKEN" in (Path(cwd) / f).read_text() for f in files)
        return (1, "1 failed") if broken else (0, "1 passed")


def _declare_lint(repo):
    write(repo, mg.DECLARATION_PATH, LINT_DECL)
    git(repo, "add", mg.DECLARATION_PATH)
    git(repo, "commit", "-q", "-m", "declare lint")


class TestChangedFilesRange:
    @pytest.mark.parametrize("full_next", [True, False], ids=["forced", "reuse"])
    def test_red_then_unrelated_commit_stays_blocked(self, repo, full_next):
        _declare_lint(repo)
        green = baseline(repo, LintRunner())
        merge_change(repo, 1, BAD, "BROKEN\n")
        assert periodic(repo, LintRunner()).run()["red"] == ["lint"]
        head = merge_change(repo, 2, "note.md", "x\n")
        if full_next:
            state = read_state(repo)
            state.pop("rounds_since_full", None)
            _write_state(repo, state)
        runner = LintRunner()
        assert periodic(repo, runner).run()["red"] == ["lint"]
        assert runner.lint_files == [[BAD]]
        state = read_state(repo)
        assert state["blocked"]["lint"]["red_head"] == head
        assert state["suite_green"]["lint"] == green

    @pytest.mark.parametrize("rc", [mg.HANG_RC, 125], ids=["undetermined", "not-executed"])
    def test_round_without_result_is_rechecked(self, repo, rc):
        _declare_lint(repo)
        green = baseline(repo, LintRunner())
        merge_change(repo, 1, BAD, "BROKEN\n")
        periodic(repo, LintRunner(rc=rc)).run()
        assert read_state(repo)["suite_green"]["lint"] == green
        merge_change(repo, 2, "note.md", "x\n")
        runner = LintRunner()
        assert periodic(repo, runner).run()["red"] == ["lint"]
        assert runner.lint_files[0] == [BAD]

    def test_fixed_file_runs_green_unblocks_and_advances(self, repo):
        _declare_lint(repo)
        baseline(repo, LintRunner())
        merge_change(repo, 1, BAD, "BROKEN\n")
        periodic(repo, LintRunner()).run()
        head = merge_change(repo, 2, BAD, "fixed\n")
        runner = LintRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert runner.lint_files == [[BAD]]
        state = read_state(repo)
        assert state["blocked"] == {}
        assert state["suite_green"]["lint"] == head

    def test_deleted_bad_file_unblocks_without_subprocess(self, repo):
        _declare_lint(repo)
        baseline(repo, LintRunner())
        merge_change(repo, 1, BAD, "BROKEN\n")
        periodic(repo, LintRunner()).run()
        git(repo, "rm", "-q", BAD)
        git(repo, "commit", "-q", "-m", "drop bad")
        runner = LintRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert runner.lint_files == []
        assert read_state(repo)["blocked"] == {}

    @pytest.mark.parametrize("full_next", [True, False], ids=["forced", "reuse"])
    def test_no_relevant_change_since_green_starts_no_subprocess(self, repo, full_next):
        _declare_lint(repo)
        green = baseline(repo, LintRunner(), full_next=full_next)
        head = merge_change(repo, 1, "note.md", "x\n")
        runner = LintRunner()
        assert periodic(repo, runner).run()["result"] == "green"
        assert runner.lint_files == []
        # 強制輪走免跑並推進基準；沿用輪不推進
        assert read_state(repo)["suite_green"]["lint"] == (head if full_next else green)

    @pytest.mark.parametrize("green", [None, "0" * 40], ids=["no-baseline", "unknown-commit"])
    def test_without_usable_baseline_checks_every_matching_file(self, repo, green):
        _declare_lint(repo)
        for idx, name in enumerate(("lib/sub/中文.txt", "lib/skip.md", "src/out.txt"), 1):
            merge_change(repo, idx, name, "x\n")
        if green:
            (repo / mg.PERIODIC_STATE_FILE).parent.mkdir(parents=True, exist_ok=True)
            _write_state(repo, {"suite_green": {"lint": green}, "last_run": {"head": git(repo, "rev-parse", "main")}})
        runner = LintRunner()
        periodic(repo, runner).run()
        assert runner.lint_files == [["lib/a.txt", "lib/sub/中文.txt"]]

    def test_file_listing_failure_leaves_no_result(self, repo, monkeypatch):
        _declare_lint(repo)
        real = gp._git

        def failing(args, cwd):
            return subprocess.CompletedProcess(args, 128, b"", b"boom") if args[0] == "ls-tree" else real(args, cwd)

        monkeypatch.setattr(gp, "_git", failing)
        runner = LintRunner()
        with pytest.raises(RuntimeError, match="ls-tree"):
            periodic(repo, runner).run()
        assert runner.lint_files == []
        assert "suite_green" not in read_state(repo) and "running" not in read_state(repo)


# ---------- 125 的來源：只有名額閘門放棄等待算未執行（3.11.0-W1-797） ----------

def _declare_web(repo, command):
    write(repo, mg.DECLARATION_PATH, f"suites:\n  web:\n    prefixes: [web/]\n    command: {json.dumps(command)}\n")
    write(repo, "web/a.txt", "a\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "declare web")
    make_branch(repo, "feat/web", "web/a.txt", "b\n")


def _side_files(repo):
    return list((repo / mg._FAILURE_DIR).glob("*-web.log"))


class TestExitCode125Source:
    """真實執行器：命令自己的 125 與 run-with-timeout 放棄等待分開判。"""

    def test_command_own_125_is_red_in_gate_and_periodic(self, repo):
        _declare_web(repo, ["sh", "-c", "echo 'docker: image not found'; exit 125"])
        out = wm.merge_branch_cas("feat/web", repo=str(repo),
                                  pre_merge_check=mg.MergeGate(str(repo), periodic=None))
        assert not out.ok and out.kind == mg.KIND_RED and "docker: image not found" in out.error
        assert len(_side_files(repo)) == 1
        _side_files(repo)[0].unlink()
        result = mg.PeriodicSuite(str(repo)).run()
        assert "web" in result["red"] and "web" in read_state(repo)["blocked"]
        assert len(_side_files(repo)) == 1

    @pytest.mark.parametrize("holder", [["holder"], ["holder", "line1\nline2"]], ids=["one-line", "multi-line"])
    def test_real_slot_refusal_is_not_executed(self, repo, tmp_path, holder):
        heavy = tmp_path / "bin" / "pytest"  # 檔名使 run-with-timeout 判為 heavy 而取名額
        heavy.parent.mkdir()
        heavy.write_text("#!/bin/sh\necho '1 passed'\n")
        heavy.chmod(0o755)
        _declare_web(repo, [str(heavy)])
        hold, _ = slot_gate.acquire_slot(holder, lambda: None, estimate_seconds=10)
        info = json.loads(Path(hold.holder_path).read_text())
        info["started_epoch"] -= 999999  # 持有時間遠超自身預估：放棄等待
        Path(hold.holder_path).write_text(json.dumps(info))
        try:
            result = mg.PeriodicSuite(str(repo)).run()
        finally:
            hold.release()
        state = read_state(repo)
        assert "web" in state["not_executed"] and state["blocked"] == {} and result["red"] == []


class TestSubsetReason:
    @pytest.mark.parametrize("subsets,head", [
        ({"hooks": [".claude/hooks/tests/test_a.py"]}, "測試子集紅燈（1 檔，exit 1）"),
        (None, "全套件紅燈（exit 1）"),
    ])
    def test_reason_states_actual_scope(self, repo, subsets, head):
        write(repo, ".claude/hooks/pyproject.toml", "[tool.pytest.ini_options]\ntestpaths = ['tests']\n")
        verdict = mg._run_suites(["hooks"], str(repo), str(repo), lambda a, c: (1, "FAILED t::x"), str(repo),
                                 subsets=subsets)
        assert head in verdict.reason and mg.gate_result_label(verdict.kind) == mg.GATE_RED


class TestNonDictStateRecords:
    @pytest.mark.parametrize("field", ["blocked", "undetermined", "not_executed"])
    def test_merge_proceeds_with_warning(self, repo, capsys, field):
        make_branch(repo, "feat/foo", ".claude/skills/foo/new.py", "Y = 1\n")
        state_path = repo / mg.PERIODIC_STATE_FILE
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps({field: {"skill:foo": "壞"}}))
        runner = FakeRunner()
        gate = mg.MergeGate(str(repo), runner, periodic=periodic(repo),
                            test_selector=lambda *_a: [".claude/skills/foo/tests/test_foo.py"])
        out = wm.merge_branch_cas("feat/foo", repo=str(repo), pre_merge_check=gate)
        text = capsys.readouterr().out
        assert out.ok, out.error
        assert [s for s, _ in runner.runs] == ["skill:foo"]
        assert f"{mg.PERIODIC_STATE_FILE} 的 {field}.skill:foo 不是物件" in text
        assert "暫停狀態不明" in text


# ---------- 環境錯誤：磁碟寫滿、記憶體不足不是紅燈 ----------

NO_SPACE = "OSError: [Errno 28] No space left on device"


class EnvRunner(FakeRunner):
    """skill:foo 回指定的 (結束碼, 輸出)，其他套件照 FakeRunner。"""

    def __init__(self, output, rc=1):
        super().__init__()
        self.output, self.rc = output, rc

    def __call__(self, argv, cwd):
        if "pub" not in argv and _suite_of(argv) == "skill:foo":
            self.runs.append(("skill:foo", git(cwd, "rev-parse", "HEAD")))
            return self.rc, self.output
        return super().__call__(argv, cwd)


def _low_disk(monkeypatch, free):
    monkeypatch.setattr(sys.modules[mg.memory_snapshot.__module__], "_free_disk_bytes", lambda _p: free)


class TestEnvErrorPeriodic:
    @pytest.mark.parametrize("output", [
        NO_SPACE, "write failed: No space left on device", "boom [Errno 28]",
        "fork: Cannot allocate memory", "OSError: [Errno 12]",
    ])
    def test_marker_without_summary_is_not_red(self, repo, output):
        base = baseline(repo)
        head = merge_change(repo, 1, FOO, "VALUE = 2\n")
        runner = EnvRunner(output)
        result = periodic(repo, runner).run()
        state = read_state(repo)
        assert result["result"] == "undetermined" and result["red"] == []
        assert state["blocked"] == {} and state["last_run"]["result"] == "undetermined"
        assert state["env_errors"]["skill:foo"]["head"] == head
        assert state["env_errors"]["skill:foo"]["at"] and state["env_errors"]["skill:foo"]["detail"]
        assert state["suite_green"]["skill:foo"] == base and state["last_green"] == base
        assert state["undetermined"] == {}  # 不累計連續未判定次數
        assert [s for s, _ in runner.runs].count("skill:foo") == 1  # 不重跑、不二分
        assert "套件 skill:foo：環境錯誤" in log_text(repo)
        assert "先處理環境再重送，不是程式問題" in log_text(repo)

    def test_summary_line_keeps_red_and_blocks(self, repo):
        baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 2\n")
        periodic(repo, EnvRunner(f"{NO_SPACE}\n1 failed in 0.10s")).run()
        state = read_state(repo)
        assert "skill:foo" in state["blocked"] and state["env_errors"] == {}

    @pytest.mark.parametrize("free,env", [(1024 ** 3 - 1, True), (1024 ** 3, False), (None, False)])
    def test_low_disk_without_summary(self, repo, monkeypatch, free, env):
        baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 2\n")
        _low_disk(monkeypatch, free)
        periodic(repo, EnvRunner("boom")).run()
        state = read_state(repo)
        assert ("skill:foo" in state["env_errors"]) is env
        assert ("skill:foo" in state["blocked"]) is (not env)

    def test_existing_pause_is_kept_then_record_cleared_on_green(self, repo):
        baseline(repo)
        merge_change(repo, 1, FOO, "VALUE = 1  # BROKEN\n")
        periodic(repo).run()
        paused = read_state(repo)["blocked"]["skill:foo"]
        periodic(repo, EnvRunner(NO_SPACE)).run()
        state = read_state(repo)
        assert state["blocked"]["skill:foo"] == paused and "skill:foo" in state["env_errors"]
        merge_change(repo, 2, FOO, "VALUE = 3\n")
        periodic(repo).run()
        state = read_state(repo)
        assert state["env_errors"] == {} and state["blocked"] == {}

    def test_env_error_during_bisect_names_no_commit(self, repo):
        baseline(repo)
        merge_change(repo, 1, "lib/n1.txt", "x\n")
        merge_change(repo, 2, FOO, "VALUE = 1  # BROKEN\n")
        merge_change(repo, 3, ".claude/skills/foo/extra.py", "X = 2\n")

        class BisectEnv(FakeRunner):
            def __call__(self, argv, cwd):
                foo_runs = [s for s, _ in self.runs].count("skill:foo")
                if "pub" not in argv and _suite_of(argv) == "skill:foo" and foo_runs >= 2:
                    self.runs.append(("skill:foo", ""))
                    return 1, NO_SPACE
                return super().__call__(argv, cwd)

        periodic(repo, BisectEnv()).run()
        info = read_state(repo)["blocked"]["skill:foo"]
        assert info["culprit"] is None and "二分途中未判定" in info["reason"]

    @pytest.mark.parametrize("record", [{"head": "x", "at": "t", "detail": "d"}, "壞"])
    def test_gate_runs_full_suite_while_env_error(self, repo, capsys, record):
        state_path = repo / mg.PERIODIC_STATE_FILE
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps({"env_errors": {"skill:foo": record}}))
        make_branch(repo, "feat/foo", ".claude/skills/foo/new.py", "Y = 1\n")
        runner = FakeRunner()
        gate = mg.MergeGate(str(repo), runner, periodic=periodic(repo),
                            test_selector=lambda *_a: [".claude/skills/foo/tests/test_foo.py"])
        out = wm.merge_branch_cas("feat/foo", repo=str(repo), pre_merge_check=gate)
        text = capsys.readouterr().out
        assert out.ok, out.error
        assert [s for s, _ in runner.runs] == ["skill:foo"]
        if isinstance(record, dict):
            assert "套件環境錯誤中" in text
            assert "WARNING：套件 skill:foo 在 main 定期全套件環境錯誤" in text
        else:  # 與其他狀態欄位一致：紀錄不是物件時仍強制全套件，理由為暫停狀態不明
            assert "暫停狀態不明" in text
            assert f"{mg.PERIODIC_STATE_FILE} 的 env_errors.skill:foo 不是物件" in text
