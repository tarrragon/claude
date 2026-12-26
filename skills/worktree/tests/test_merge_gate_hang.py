"""
套件執行的靜默時間紀錄

真實 default_runner 執行小型子程序，量測「最長靜默」並維持原有的結束碼與輸出；
_run_suites 把每個實跑套件的靜默值寫進 worktree-merge.log。只記錄，不改變放行結果。

靜默值的斷言只比較兩組子程序或取下限（程序睡眠的秒數），不設絕對上限：負載高時靜默只會變長。
"""

import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import merge_gate as mg  # noqa: E402

SILENCE_LINE = re.compile(
    r"\[套件靜默\] 套件 (\S+)｜(全套件|子集)｜最長靜默 ([0-9.]+s|未量測)｜耗時 ([0-9.]+)s"
    r"｜負載 (\S+)/(\S+)｜(\S+)$")


def run_code(code, tmp_path):
    return mg.default_runner([sys.executable, "-u", "-c", code], str(tmp_path))


def silence_lines(root):
    log = Path(root) / ".claude/logs/worktree-merge.log"
    return [ln for ln in log.read_text(encoding="utf-8").splitlines() if "[套件靜默]" in ln]


def run_suite(tmp_path, runner, **kwargs):
    return mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), runner, str(tmp_path), **kwargs).reason


def _refused_outcome(output=""):
    """名額閘門放棄等待的執行結果。"""
    outcome = mg.SuiteOutcome(125, output, 2.5)
    outcome.slot_refused = True
    return outcome


class TestSilenceMeasurement:
    def test_pause_is_longer_than_steady_output(self, tmp_path):
        """同樣長度的兩個子程序：中途停頓者的最長靜默大於持續輸出者。"""
        paused = run_code("import time; print('a'); time.sleep(3); print('b')", tmp_path)
        steady = run_code("import time\nfor i in range(30):\n    print(i); time.sleep(0.1)", tmp_path)
        assert paused[0] == steady[0] == 0
        assert paused.max_silence >= 2.9
        assert steady.max_silence < paused.max_silence

    @pytest.mark.parametrize("code", [
        "import time; time.sleep(1); print('late')",  # 啟動到第一塊輸出
        "import time; print('early'); time.sleep(1)",  # 最後一塊到程序結束
        "import time; time.sleep(1)",  # 全程沒有輸出
    ])
    def test_silence_at_either_end_counts(self, tmp_path, code):
        assert run_code(code, tmp_path).max_silence >= 0.9

    def test_stderr_output_breaks_silence(self, tmp_path):
        """stdout 沒有輸出、stderr 持續輸出時不算靜默。"""
        steady = run_code("import sys, time\nfor i in range(30):\n    sys.stderr.write('x'); time.sleep(0.1)", tmp_path)
        silent = run_code("import time; time.sleep(3)", tmp_path)
        assert steady.max_silence < silent.max_silence


class TestRunnerContract:
    """回傳值與改用逐塊讀取之前相同。"""

    def test_result_unpacks_to_two_items(self, tmp_path):
        result = run_code("import sys; print('out'); sys.stderr.write('err\\n'); sys.exit(3)", tmp_path)
        rc, out = result
        assert (rc, out) == (3, "out\nerr\n") == result

    def test_stdout_precedes_stderr_regardless_of_time(self, tmp_path):
        _rc, out = run_code("import sys, time; sys.stderr.write('first'); time.sleep(0.2); print('second')", tmp_path)
        assert out == "second\nfirst"

    def test_decoding_matches_subprocess_run(self, tmp_path):
        """無效位元組、跨行換行與被切成兩次寫出的多位元組字元，結果與 subprocess.run 相同。"""
        code = ("import os, time; os.write(1, b'\\xe4\\xb8'); time.sleep(0.2); os.write(1, b'\\xad\\r\\nx\\ry\\n\\xff');"
                "os.write(2, b'\\xe6\\x96')")
        argv = [sys.executable, "-c", code]
        want = subprocess.run(argv, capture_output=True, text=True, errors="replace")
        assert mg.default_runner(argv, str(tmp_path)) == (0, want.stdout + want.stderr)

    def test_large_output_on_both_streams_does_not_block(self, tmp_path):
        code = ("import sys\nfor _ in range(200):\n"
                "    sys.stdout.write('o' * 10000); sys.stderr.write('e' * 10000)")
        rc, out = run_code(code, tmp_path)
        assert rc == 0 and out == "o" * 2_000_000 + "e" * 2_000_000


    def test_reader_failure_is_raised(self, tmp_path, monkeypatch):
        """讀取執行緒失敗時輸出不完整，不得照用結束碼回報綠燈。"""
        real_touch = mg._SilenceClock.touch

        def touch(clock):
            if threading.current_thread() is not threading.main_thread():
                raise MemoryError("reader")
            real_touch(clock)

        monkeypatch.setattr(mg._SilenceClock, "touch", touch)
        with pytest.raises(MemoryError):
            run_code("print('1 passed')", tmp_path)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_gone(pid, seconds=30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def _interrupt_when(path):
    """path 出現後對本行程送 SIGTERM，由閘門的 _sigterm_as_interrupt 轉成 KeyboardInterrupt。

    不用 SIGINT：以 shell 背景工作執行時該訊號會被繼承為忽略，不會拋例外。
    """
    def watch():
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not path.exists():
            time.sleep(0.05)
        os.kill(os.getpid(), signal.SIGTERM)

    thread = threading.Thread(target=watch)
    thread.start()
    return thread


@pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 訊號驗證")
class TestInterrupt:
    @pytest.fixture(autouse=True)
    def own_slot(self, tmp_path, monkeypatch):
        """名額與行程登記用測試自己的目錄：包裝程序不得排進真實的全機佇列。"""
        monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(tmp_path / "slots"))
        monkeypatch.setenv("CLAUDE_PROC_REGISTRY_DIR", str(tmp_path / "registry"))

    def _pids_after_interrupt(self, argv, pid_file, tmp_path):
        with mg._sigterm_as_interrupt():
            thread = _interrupt_when(pid_file)
            try:
                with pytest.raises(KeyboardInterrupt):
                    mg.default_runner(argv, str(tmp_path))
            finally:
                thread.join()  # 訊號送出前不得還原處理函式
        return int(pid_file.read_text())

    @staticmethod
    def _code(pid_file, prefix=""):
        tmp = f"{pid_file}.tmp"
        return (f"{prefix}import os, time; open({tmp!r}, 'w').write(str(os.getpid())); "
                f"os.rename({tmp!r}, {str(pid_file)!r}); time.sleep(120)")

    def test_direct_child_is_gone(self, tmp_path):
        pid_file = tmp_path / "pid"
        pid = self._pids_after_interrupt([sys.executable, "-c", self._code(pid_file)], pid_file, tmp_path)
        assert not _alive(pid)  # 已回收，不是稍後才結束

    def test_command_behind_wrapper_is_gone(self, tmp_path):
        """經 run-with-timeout 包裝時，另開行程群組的套件命令也要結束，不留孤兒。"""
        pid_file = tmp_path / "pid"
        argv = mg.wrapped_argv([sys.executable, "-c", self._code(pid_file)], 300)
        assert _wait_gone(self._pids_after_interrupt(argv, pid_file, tmp_path))

    def test_child_ignoring_sigterm_is_killed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(mg, "_STOP_GRACE_SECONDS", 0.5)
        pid_file = tmp_path / "pid"
        code = self._code(pid_file, "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); ")
        assert not _alive(self._pids_after_interrupt([sys.executable, "-c", code], pid_file, tmp_path))


class TestSilenceLog:
    @pytest.fixture(autouse=True)
    def plain_suite(self, monkeypatch):
        monkeypatch.setattr(mg, "suite_command", lambda *_a: [sys.executable, "-c", "print('1 passed')"])
        monkeypatch.setattr(mg, "subset_command", lambda *_a: [sys.executable, "-c", "print('1 passed')"])
        monkeypatch.setattr(mg, "wrapped_argv", lambda cmd, timeout=0: cmd)
        monkeypatch.setattr(mg, "_ensure_artifacts", lambda *_a: mg.GREEN)

    def test_real_runner_writes_one_line(self, tmp_path):
        assert run_suite(tmp_path, mg.default_runner) == ""
        (line,) = silence_lines(tmp_path)
        m = SILENCE_LINE.search(line)
        assert m, line
        assert m.group(1, 2, 7) == ("hooks", "全套件", "綠燈")
        assert m.group(3) != "未量測"

    def test_subset_is_labelled(self, tmp_path):
        run_suite(tmp_path, mg.default_runner, subsets={"hooks": ["tests/test_a.py"]})
        assert SILENCE_LINE.search(silence_lines(tmp_path)[0]).group(2) == "子集"

    def test_changed_files_run_is_not_full_suite(self, tmp_path, monkeypatch):
        """只檢查改動檔的套件不得混入全套件樣本。"""
        monkeypatch.setattr(mg, "existing_changed_files", lambda *_a: ["lib/a.py"])
        run_suite(tmp_path, mg.default_runner)
        assert SILENCE_LINE.search(silence_lines(tmp_path)[0]).group(2) == "子集"

    @pytest.mark.parametrize("rc,refused,status", [(1, False, "紅燈"), (124, False, "逾時"),
                                                   (125, True, "名額等待逾時"), (125, False, "紅燈")])
    def test_failed_suite_also_writes_line(self, tmp_path, rc, refused, status):
        outcome = _refused_outcome("1 failed") if refused else mg.SuiteOutcome(rc, "1 failed", 2.5)
        assert run_suite(tmp_path, lambda _a, _c: outcome)
        m = SILENCE_LINE.search(silence_lines(tmp_path)[0])
        assert m.group(3, 7) == ("2.5s", status)

    def test_plain_tuple_runner_is_recorded_as_unmeasured(self, tmp_path):
        assert run_suite(tmp_path, lambda _a, _c: (0, "1 passed")) == ""
        assert SILENCE_LINE.search(silence_lines(tmp_path)[0]).group(3) == "未量測"

    @pytest.mark.parametrize("error", [OSError("x"), AttributeError("getloadavg")])
    def test_load_unavailable(self, tmp_path, monkeypatch, error):
        def fail():
            raise error
        monkeypatch.setattr(mg.os, "getloadavg", fail, raising=False)
        assert run_suite(tmp_path, lambda _a, _c: (0, "1 passed")) == ""
        assert SILENCE_LINE.search(silence_lines(tmp_path)[0]).group(5, 6) == ("無", "無")

    def test_log_failure_keeps_result(self, tmp_path, capsys):
        (tmp_path / ".claude").write_text("不是目錄")
        assert run_suite(tmp_path, lambda _a, _c: (0, "1 passed")) == ""
        assert "日誌寫入失敗" in capsys.readouterr().err

    def test_estimate_ignores_silence_line(self, tmp_path):
        """名額預估只取結果行：耗時 7 秒的靜默行不得混入樣本。"""
        run_suite(tmp_path, lambda _a, _c: mg.SuiteOutcome(0, "1 passed", 1.0))
        before = mg._recent_green_seconds(str(tmp_path))
        assert len(before["hooks"]) == 1
        with open(tmp_path / ".claude/logs/worktree-merge.log", "a", encoding="utf-8") as fh:
            fh.write(mg._silence_line("hooks", True, 1.0, 7.0, "1.00", "1.00", "綠燈") + "\n")
        assert mg._recent_green_seconds(str(tmp_path)) == before


# ---------- 無輸出卡住判定（3.10.0-W1-586.2） ----------

class _ClockFromFirstOutput(mg._SilenceClock):
    """第一塊輸出之前不算靜默：子程序啟動速度隨負載改變，不得左右卡住判定的測試結果。"""

    def __init__(self):
        super().__init__()
        self._has_output = False

    def touch(self):
        super().touch()
        self._has_output = True

    def idle(self):
        return super().idle() if self._has_output else 0.0


@pytest.fixture
def silence_from_first_output(monkeypatch):
    monkeypatch.setattr(mg, "_SilenceClock", _ClockFromFirstOutput)


def _hang_code(pid_file, ignore_term=False):
    """先印一行與 pid，再靜默睡眠；pid 以改名原子寫入，供測試確認程序已結束。"""
    prefix = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); " if ignore_term else ""
    tmp = f"{pid_file}.tmp"
    return (f"{prefix}import os, time, sys; open({tmp!r}, 'w').write(str(os.getpid())); "
            f"os.rename({tmp!r}, {str(pid_file)!r}); print('started test_a', flush=True); time.sleep(20)")  # 20 秒上限：偵測失效時早點翻紅


class TestSilenceLimit:
    """門檻順序：環境變數 > 宣告 > 內建資料 > 不啟用；環境變數 0 停用。"""

    @pytest.fixture(autouse=True)
    def clean_env(self, monkeypatch):
        monkeypatch.delenv(mg.SILENCE_ENV, raising=False)

    def test_builtin_table_drives_limit_and_unlisted_suite_is_off(self):
        assert mg.silence_limit("hooks") == mg.SILENCE_THRESHOLDS["hooks"][2] == 300.0
        assert mg.silence_limit("flutter") is None
        assert mg.silence_limit("skill:ticket") is None

    def test_every_builtin_entry_has_at_least_five_samples(self):
        assert all(samples >= 5 for samples, _max, _limit in mg.SILENCE_THRESHOLDS.values())

    def test_env_zero_disables_even_builtin(self, monkeypatch):
        monkeypatch.setenv(mg.SILENCE_ENV, "0")
        assert mg.silence_limit("hooks") is None

    def test_env_positive_overrides_only_suites_that_have_a_limit(self, monkeypatch):
        monkeypatch.setenv(mg.SILENCE_ENV, "900")
        assert mg.silence_limit("hooks") == 900.0
        assert mg.silence_limit("flutter") is None  # 不替沒有門檻的套件啟用

    @pytest.mark.parametrize("raw", ["abc", "-5", "nan", "inf"])
    def test_invalid_env_warns_and_is_ignored(self, monkeypatch, capsys, raw):
        """不合法的值不可停用判定，也不可改變門檻。"""
        monkeypatch.setenv(mg.SILENCE_ENV, raw)
        assert mg.silence_limit("hooks") == 300.0
        assert mg.SILENCE_ENV in capsys.readouterr().err

    def test_declaration_enables_or_disables_per_suite(self):
        decl = {"flutter": {"silence_seconds": 120.0}, "other": {"silence_seconds": 0}, "plain": {}}
        assert mg.silence_limit("flutter", decl) == 120.0
        assert mg.silence_limit("other", decl) is None
        assert mg.silence_limit("plain", decl) is None

    def test_env_overrides_declared_value_but_cannot_enable_disabled_one(self, monkeypatch):
        decl = {"flutter": {"silence_seconds": 120.0}, "other": {"silence_seconds": 0}}
        monkeypatch.setenv(mg.SILENCE_ENV, "60")
        assert mg.silence_limit("flutter", decl) == 60.0
        assert mg.silence_limit("other", decl) is None

    def test_declaration_parses_silence_seconds(self):
        text = "suites:\n  s:\n    prefixes: [a/]\n    command: [x]\n    silence_seconds: 45\n"
        assert mg.parse_declaration(text)["s"]["silence_seconds"] == 45.0

    @pytest.mark.parametrize("value", ["'x'", "-1", "true"])
    def test_declaration_rejects_bad_silence_seconds(self, value):
        text = f"suites:\n  s:\n    prefixes: [a/]\n    command: [x]\n    silence_seconds: {value}\n"
        with pytest.raises(mg.DeclarationError, match="silence_seconds"):
            mg.parse_declaration(text)


@pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 訊號與 ps 驗證")
@pytest.mark.usefixtures("silence_from_first_output")
class TestHangKill:
    @pytest.fixture(autouse=True)
    def own_slot(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(tmp_path / "slots"))
        monkeypatch.setenv("CLAUDE_PROC_REGISTRY_DIR", str(tmp_path / "registry"))

    def test_silent_process_is_marked_hung_and_gone(self, tmp_path):
        pid_file = tmp_path / "pid"
        outcome = mg.default_runner([sys.executable, "-u", "-c", _hang_code(pid_file)], str(tmp_path),
                                    silence_limit=1.0)
        assert outcome[0] == mg.HANG_RC
        assert outcome.hung is True
        assert "started test_a" in outcome[1]
        assert _wait_gone(int(pid_file.read_text()))

    def test_child_ignoring_sigterm_behind_wrapper_is_killed(self, tmp_path):
        """忽略 SIGTERM 的套件命令經包裝程序的群組終止也要結束。"""
        pid_file = tmp_path / "pid"
        argv = mg.wrapped_argv([sys.executable, "-u", "-c", _hang_code(pid_file, ignore_term=True)], 300)
        outcome = mg.default_runner(argv, str(tmp_path), silence_limit=2.0)
        assert outcome.hung is True
        assert _wait_gone(int(pid_file.read_text()))

    def test_snapshot_lists_descendants_with_pid_and_group(self, tmp_path):
        pid_file = tmp_path / "pid"
        outcome = mg.default_runner([sys.executable, "-u", "-c", _hang_code(pid_file)], str(tmp_path),
                                    silence_limit=1.0)
        assert pid_file.read_text() in outcome.process_snapshot
        assert "pgid" in outcome.process_snapshot

    def test_ps_failure_is_written_and_process_still_terminated(self, tmp_path, monkeypatch):
        def no_ps():
            raise OSError("ps 缺席")
        monkeypatch.setattr(mg, "_ps_listing", no_ps)
        pid_file = tmp_path / "pid"
        outcome = mg.default_runner([sys.executable, "-u", "-c", _hang_code(pid_file)], str(tmp_path),
                                    silence_limit=1.0)
        assert "ps 缺席" in outcome.process_snapshot
        assert _wait_gone(int(pid_file.read_text()))

    def test_steady_output_of_same_length_is_not_hung(self, tmp_path):
        """對照：同樣跑超過門檻的時間，但持續有輸出者不被判卡住。"""
        code = "import time\nfor i in range(30):\n    print(i, flush=True); time.sleep(0.1)"
        outcome = mg.default_runner([sys.executable, "-u", "-c", code], str(tmp_path), silence_limit=1.0)
        assert outcome[0] == 0 and outcome.hung is False

    def test_no_limit_means_no_judgement(self, tmp_path):
        code = "import time; print('a', flush=True); time.sleep(1.5); print('b')"
        outcome = mg.default_runner([sys.executable, "-u", "-c", code], str(tmp_path), silence_limit=None)
        assert outcome[0] == 0 and outcome.hung is False


def _real_hang_runner(code, limit=1.0):
    """真實 default_runner 跑 code；卡住偵測失效時子程序 20 秒後自行結束，測試早點翻紅。"""
    @_watching
    def run(_argv, cwd, **kw):
        return mg.default_runner([sys.executable, "-u", "-c", code], cwd, **{**kw, "silence_limit": limit})
    return run


@pytest.mark.usefixtures("silence_from_first_output")
class TestStdoutPreferredForTail:
    """最後開始的測試與最後一行以 stdout 為先；合併輸出契約（stdout 接 stderr）不變，另以屬性攜帶。"""

    @pytest.fixture(autouse=True)
    def plain_suite(self, monkeypatch):
        monkeypatch.delenv(mg.SILENCE_ENV, raising=False)
        monkeypatch.setattr(mg, "wrapped_argv", lambda cmd, timeout=0: cmd)
        monkeypatch.setattr(mg, "_ensure_artifacts", lambda *_a: mg.GREEN)

    def reason(self, tmp_path, code):
        return mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), _real_hang_runner(code), str(tmp_path),
                              tag="s" * 40).reason

    def test_outcome_keeps_combined_contract_and_carries_streams(self, tmp_path):
        outcome = mg.default_runner([sys.executable, "-c", "import sys; print('o'); sys.stderr.write('e\\n')"],
                                    str(tmp_path))
        assert outcome[1] == "o\ne\n" and outcome.stdout == "o\n" and outcome.stderr == "e\n"

    def test_stderr_written_before_the_hang_does_not_hide_the_test(self, tmp_path):
        code = ("import sys, time; sys.stderr.write('early warning\\n'); sys.stderr.flush(); "
                "print('tests/a.py::test_stuck', flush=True); time.sleep(20)")
        reason = self.reason(tmp_path, code)
        assert "最後開始而未結束的測試：tests/a.py::test_stuck" in reason
        assert "最後一行輸出：tests/a.py::test_stuck" in reason

    def test_queue_notice_at_the_tail_of_stderr_does_not_hide_the_test(self, tmp_path):
        code = ("import sys, time; print('tests/a.py::test_stuck', flush=True); "
                "sys.stderr.write('run-with-timeout: 等待名額中\\n'); sys.stderr.flush(); time.sleep(20)")
        reason = self.reason(tmp_path, code)
        assert "最後開始而未結束的測試：tests/a.py::test_stuck" in reason
        assert "最後一行輸出：tests/a.py::test_stuck" in reason

    def test_stderr_only_output_gives_last_line_from_stderr_and_no_started_test(self, tmp_path):
        code = "import sys, time; sys.stderr.write('only stderr here\\n'); sys.stderr.flush(); time.sleep(20)"
        reason = self.reason(tmp_path, code)
        assert "最後一行輸出：only stderr here" in reason and "最後開始" not in reason


@pytest.mark.skipif(sys.platform == "win32", reason="以 POSIX 程序群組驗證")
@pytest.mark.usefixtures("silence_from_first_output")
class TestFinishedMainProcessIsNotHung:
    """主程序已結束、逃出程序群組的孫程序仍握著管線：以真實結束碼收尾，不蓋成卡住。"""

    @pytest.mark.parametrize("rc", [1, 0])
    def test_real_exit_code_is_kept(self, tmp_path, monkeypatch, rc):
        monkeypatch.setattr(mg, "_STOP_GRACE_SECONDS", 0.5)
        pid_file = tmp_path / "grandchild.pid"
        # 孫程序活得比門檻久：「主程序已結束」的判定失效時會等到門檻而判為卡住
        code = ("import subprocess, sys\n"
                "p = subprocess.Popen(['sleep', '120'], start_new_session=True)\n"
                f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
                f"print('main done', flush=True)\nsys.exit({rc})")
        try:
            outcome = mg.default_runner([sys.executable, "-u", "-c", code], str(tmp_path), silence_limit=10.0)
            assert outcome[0] == rc and outcome.hung is False
            assert "main done" in outcome[1]
        finally:  # 只清自己開的孫程序
            if pid_file.exists():
                try:
                    os.kill(int(pid_file.read_text()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass


class TestGateEnvNotPassedToTests:
    """閘門自己的設定變數不傳進測試子程序；只移除子程序的環境，閘門自己仍讀得到。"""

    SHOW = ("import os; print(os.environ.get('MERGE_GATE_BATCH_MAX', '-'), "
            "os.environ.get('MERGE_GATE_SILENCE_SECONDS', '-'))")

    @pytest.mark.parametrize("name", ["MERGE_GATE_BATCH_MAX", "MERGE_GATE_SILENCE_SECONDS"])
    def test_child_does_not_see_each_variable(self, tmp_path, monkeypatch, name):
        """各一組對照：只設其中一個變數時，子程序看不到它；另一個變數未設。"""
        monkeypatch.delenv("MERGE_GATE_BATCH_MAX", raising=False)
        monkeypatch.delenv("MERGE_GATE_SILENCE_SECONDS", raising=False)
        monkeypatch.setenv(name, "1")
        _rc, out = mg.default_runner([sys.executable, "-c", self.SHOW], str(tmp_path))
        assert out.strip() == "- -"

    def test_gate_itself_still_reads_batch_max_one(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MERGE_GATE_BATCH_MAX", "1")
        mg.default_runner([sys.executable, "-c", "pass"], str(tmp_path))
        assert mg.batch_max() == 1 and os.environ["MERGE_GATE_BATCH_MAX"] == "1"

    def test_periodic_run_drops_batch_max_but_keeps_silence_limit(self, tmp_path, monkeypatch):
        seen = {}

        class FakePopen:
            def __init__(self, argv, **kw):
                seen.update(kw["env"])
        monkeypatch.setenv("MERGE_GATE_BATCH_MAX", "1")
        monkeypatch.setenv("MERGE_GATE_SILENCE_SECONDS", "45")
        monkeypatch.setattr(mg.subprocess, "Popen", FakePopen)
        mg.launch_detached(str(tmp_path))
        assert "MERGE_GATE_BATCH_MAX" not in seen and seen["MERGE_GATE_SILENCE_SECONDS"] == "45"


class TestMarkerSpoofing:
    @pytest.fixture(autouse=True)
    def plain_suite(self, monkeypatch):
        monkeypatch.setattr(mg, "wrapped_argv", lambda cmd, timeout=0: cmd)
        monkeypatch.setattr(mg, "_ensure_artifacts", lambda *_a: mg.GREEN)

    def test_red_output_line_starting_with_marker_is_not_undetermined(self, tmp_path):
        out = f"{mg.UNDETERMINED_MARKER} fake line from a test\n1 failed"
        verdict = mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), lambda _a, _c: (1, out), str(tmp_path),
                                 tag="m" * 40)
        assert verdict.kind == mg.KIND_RED and mg.gate_result_label(verdict.kind) == mg.GATE_RED


class TestPartialFile:
    def test_output_is_written_while_running(self, tmp_path):
        """子程序還在跑時，旁置檔已有先前的輸出。"""
        path = tmp_path / "out.log"
        ready = tmp_path / "ready"
        code = (f"import time, os; print('first line', flush=True); "
                f"open({str(ready)!r}, 'w').write('x'); time.sleep(3); print('last')")
        seen = {}

        def peek():
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not ready.exists():
                time.sleep(0.02)
            time.sleep(0.3)
            partial = Path(str(path) + ".partial")
            seen["text"] = partial.read_text(encoding="utf-8") if partial.exists() else None

        thread = threading.Thread(target=peek)
        thread.start()
        mg.default_runner([sys.executable, "-u", "-c", code], str(tmp_path), output_path=str(path))
        thread.join()
        assert seen["text"] is not None and "first line" in seen["text"]

    def test_runner_leaves_partial_for_the_caller(self, tmp_path):
        path = tmp_path / "out.log"
        mg.default_runner([sys.executable, "-c", "print('done')"], str(tmp_path), output_path=str(path))
        assert Path(str(path) + ".partial").read_text(encoding="utf-8") == "done\n"

    def test_unwritable_partial_does_not_change_result(self, tmp_path, capsys):
        blocker = tmp_path / "blocker"
        blocker.write_text("檔案")
        rc, out = mg.default_runner([sys.executable, "-c", "print('ok')"], str(tmp_path),
                                    output_path=str(blocker / "sub" / "out.log"))
        assert (rc, out) == (0, "ok\n")
        assert "旁置檔" in capsys.readouterr().err


class TestLastStartedTest:
    @pytest.mark.parametrize("output,expected", [
        ("a/t.py::test_a PASSED [ 50%]\na/t.py::test_b ", "a/t.py::test_b"),
        ("a/t.py::test_a PASSED [100%]\n", None),
        ("a/t.py::test_a FAILED [ 10%]\na/t.py::TestX::test_c", "a/t.py::TestX::test_c"),
        ("", None),
        ("沒有任何測試名\n只有一般輸出", None),
    ])
    def test_last_unfinished_test_name(self, output, expected):
        assert mg.last_started_test(output) == expected


def _watching(fn):
    fn.watches_silence = True
    return fn


def _hung_outcome(output, snapshot="pid ppid pgid\n123 1 123"):
    outcome = mg.SuiteOutcome(mg.HANG_RC, output, 301.0)
    outcome.hung, outcome.process_snapshot = True, snapshot
    return outcome


class TestArtifactGeneratorTimeout:
    def test_generator_timeout_is_undetermined_other_failure_is_not(self, tmp_path):
        decl = tmp_path / mg.DECLARATION_PATH
        decl.parent.mkdir(parents=True)
        decl.write_text("suites:\n  other:\n    prefixes: [x/]\n    command: [echo, hi]\n"
                        "    artifacts:\n      - path: gen/out.txt\n        generate: [make, gen]\n", encoding="utf-8")
        timeout = mg._ensure_artifacts("other", str(tmp_path), str(tmp_path), lambda _a, _c: (124, ""))
        failed = mg._ensure_artifacts("other", str(tmp_path), str(tmp_path), lambda _a, _c: (2, "boom"))
        assert timeout.kind == mg.KIND_UNDETERMINED and "gen/out.txt" in timeout.reason
        assert "快照缺生成產物" in failed.reason and failed.kind == mg.KIND_ABORTED

    @pytest.mark.parametrize("refused,kind", [(True, "not_executed"), (False, "aborted")])
    def test_generator_125_is_not_executed_only_when_slot_refused(self, tmp_path, refused, kind):
        decl = tmp_path / mg.DECLARATION_PATH
        decl.parent.mkdir(parents=True)
        decl.write_text("suites:\n  other:\n    prefixes: [x/]\n    command: [echo, hi]\n"
                        "    artifacts:\n      - path: gen/out.txt\n        generate: [make, gen]\n", encoding="utf-8")
        outcome = _refused_outcome() if refused else (125, "docker: image not found")
        verdict = mg._ensure_artifacts("other", str(tmp_path), str(tmp_path), lambda _a, _c: outcome)
        assert verdict.kind == kind
        assert refused or "docker: image not found" in verdict.reason


class TestRunSuitesHang:
    @pytest.fixture(autouse=True)
    def plain_suite(self, monkeypatch):
        monkeypatch.delenv(mg.SILENCE_ENV, raising=False)
        monkeypatch.setattr(mg, "wrapped_argv", lambda cmd, timeout=0: cmd)
        monkeypatch.setattr(mg, "_ensure_artifacts", lambda *_a: mg.GREEN)

    @staticmethod
    def hung_runner(output="a/t.py::test_a PASSED\na/t.py::test_slow "):
        @_watching
        def run(_argv, _cwd, **kw):
            partial = Path(kw["output_path"] + ".partial")
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(output, encoding="utf-8")
            return _hung_outcome(output)
        return run

    def test_hang_reason_names_cause_last_line_and_last_started_test(self, tmp_path):
        reason = mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), self.hung_runner(), str(tmp_path),
                                tag="c" * 40).reason
        assert reason.startswith(mg.UNDETERMINED_MARKER)
        assert "無輸出卡住" in reason and "a/t.py::test_slow" in reason and "300" in reason

    def test_log_records_hang_and_timeout_separately_with_last_line(self, tmp_path):
        mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), self.hung_runner(), str(tmp_path), tag="c" * 40)
        mg._run_suites(["scripts"], str(tmp_path), str(tmp_path), lambda _a, _c: (124, "x\nlast words\n"),
                       str(tmp_path), tag="d" * 40)
        lines = (tmp_path / ".claude/logs/worktree-merge.log").read_text(encoding="utf-8").splitlines()
        hang = [ln for ln in lines if "套件 hooks：" in ln][0]
        timeout = [ln for ln in lines if "套件 scripts：" in ln][0]
        assert "無輸出卡住" in hang and "a/t.py::test_slow" in hang
        assert "逾時" in timeout and "無輸出卡住" not in timeout and "last words" in timeout
        assert "無輸出卡住" in [ln for ln in lines if "套件靜默" in ln and "hooks" in ln][0]

    def test_hang_keeps_side_file_with_snapshot_and_drops_partial(self, tmp_path):
        mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), self.hung_runner(), str(tmp_path), tag="c" * 40)
        folder = tmp_path / mg._FAILURE_DIR
        assert [p.name for p in folder.iterdir()] == ["cccccccccccc-hooks.log"]
        text = (folder / "cccccccccccc-hooks.log").read_text(encoding="utf-8")
        assert "test_slow" in text and "123 1 123" in text

    def test_total_timeout_and_slot_wait_and_red_are_classified_apart(self, tmp_path):
        """124 為未判定、名額閘門放棄等待為未執行，命令自己的 125 與 1 是紅燈。"""
        def run(outcome):
            return mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), lambda _a, _c: outcome,
                                  str(tmp_path), tag="e" * 40)
        timeout, slot = run((124, "last line\n")), run(_refused_outcome())
        assert timeout.kind == mg.KIND_UNDETERMINED and "last line" in timeout.reason
        assert slot.kind == mg.KIND_NOT_EXECUTED
        assert {run((1, "x")).kind, run((125, "x")).kind} == {mg.KIND_RED}

    def test_timeout_keeps_side_file_too(self, tmp_path):
        mg._run_suites(["scripts"], str(tmp_path), str(tmp_path), lambda _a, _c: (124, "partial output\n"),
                       str(tmp_path), tag="d" * 40)
        text = (tmp_path / mg._FAILURE_DIR / "dddddddddddd-scripts.log").read_text(encoding="utf-8")
        assert "partial output" in text

    def test_red_keeps_side_file_and_green_removes_it(self, tmp_path):
        def runner(rc, out):
            @_watching
            def run(_argv, _cwd, **kw):
                partial = Path(kw["output_path"] + ".partial")
                partial.parent.mkdir(parents=True, exist_ok=True)
                partial.write_text(out, encoding="utf-8")
                return mg.SuiteOutcome(rc, out, 0.1)
            return run
        mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), runner(1, "1 failed"), str(tmp_path), tag="r" * 40)
        mg._run_suites(["scripts"], str(tmp_path), str(tmp_path), runner(0, "1 passed"), str(tmp_path), tag="g" * 40)
        assert sorted(p.name for p in (tmp_path / mg._FAILURE_DIR).iterdir()) == ["rrrrrrrrrrrr-hooks.log"]

    def test_interrupt_keeps_partial(self, tmp_path):
        @_watching
        def run(_argv, _cwd, **kw):
            partial = Path(kw["output_path"] + ".partial")
            partial.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text("so far", encoding="utf-8")
            raise KeyboardInterrupt
        with pytest.raises(KeyboardInterrupt):
            mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), run, str(tmp_path), tag="i" * 40)
        assert [p.name for p in (tmp_path / mg._FAILURE_DIR).iterdir()] == ["iiiiiiiiiiii-hooks.log.partial"]

    def test_runner_receives_limit_only_when_it_watches(self, tmp_path):
        got = {}

        @_watching
        def run(_argv, _cwd, **kw):
            got.update(kw)
            return mg.SuiteOutcome(0, "1 passed", 0.1)
        mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), run, str(tmp_path), tag="a" * 40)
        assert got["silence_limit"] == 300.0
        plain_calls = []
        mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), lambda *a: plain_calls.append(a) or (0, "1 passed"),
                       str(tmp_path), tag="a" * 40)
        assert len(plain_calls) == 1 and len(plain_calls[0]) == 2

    def test_builtin_pytest_suite_gets_verbose_flag_declared_does_not(self, tmp_path):
        calls = []
        mg._run_suites(["hooks"], str(tmp_path), str(tmp_path), lambda a, _c: calls.append(a) or (0, "1 passed"),
                       str(tmp_path), tag="a" * 40)
        assert calls[0][calls[0].index("pytest") + 1] == "-v"  # 測試路徑仍在命令尾端
        decl = tmp_path / mg.DECLARATION_PATH
        decl.parent.mkdir(parents=True)
        decl.write_text("suites:\n  other:\n    prefixes: [x/]\n    command: [echo, hi]\n", encoding="utf-8")
        calls.clear()
        mg._run_suites(["other"], str(tmp_path), str(tmp_path), lambda a, _c: calls.append(a) or (0, "ok"),
                       str(tmp_path), tag="a" * 40)
        assert "-v" not in calls[0]

    def test_declared_suite_reports_only_last_line(self, tmp_path):
        decl = tmp_path / mg.DECLARATION_PATH
        decl.parent.mkdir(parents=True)
        decl.write_text("suites:\n  other:\n    prefixes: [x/]\n    command: [echo, hi]\n    silence_seconds: 5\n",
                        encoding="utf-8")
        run = _watching(lambda _argv, _cwd, **kw: _hung_outcome("step 1\nstep 2 stuck", ""))
        reason = mg._run_suites(["other"], str(tmp_path), str(tmp_path), run, str(tmp_path), tag="a" * 40).reason
        assert "step 2 stuck" in reason and "最後開始" not in reason

    def test_builtin_limits_far_exceed_slot_wait_prompt_interval(self):
        """名額等待提示每 30 秒一行會重置靜默計時；內建門檻遠大於該間隔，等待期間不會誤判。"""
        assert min(limit for *_x, limit in mg.SILENCE_THRESHOLDS.values()) >= 10 * 30
