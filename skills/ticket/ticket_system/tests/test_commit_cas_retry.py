"""單一路徑隔離提交的 CAS 重試與檔案日誌（0.4.1-W1-026）。

競爭構造：包裝 git_ops._prevalidate_guard_env（update-ref 前一刻呼叫），
在其中由另一個 commit 推進 HEAD，使 update-ref 的 old_head 過期。
E1 對照：同 fixture 無競爭時不重試、不寫日誌。
"""
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from ticket_system.lib import git_ops, git_utils

_TID = "0.0.0-W0-001"
_LOG_DIR = Path(".claude") / "hook-logs" / "ticket-commit-retry"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True
    ).stdout


def _read_log(repo: Path) -> str:
    d = repo / _LOG_DIR
    return "".join(p.read_text() for p in sorted(d.glob("*.log"))) if d.exists() else ""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    md = tmp_path / f"{_TID}.md"
    md.write_text("v1\n")
    _git(tmp_path, "add", md.name)
    _git(tmp_path, "commit", "-q", "-m", "init")
    md.write_text("v2\n")
    # conftest 預設把日誌導向 tmp；本檔要驗 repo 內的預設相對位置
    monkeypatch.setattr(git_utils, "_RETRY_LOG_DIR", str(_LOG_DIR))
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BACKOFF_SECONDS", (0.01,))
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 1.0)
    monkeypatch.setattr(git_utils, "_COMMIT_MIN_RETRIES", 1)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_WALL_CAP_SECONDS", 1.0)
    real_sleep = git_ops.time.sleep
    # 全域 time.sleep 僅縮短真實等待（不推進任何假時鐘），故不影響假時鐘測試；
    # 重試迴圈的等待走 git_utils._sleep 接縫，同樣縮短。
    monkeypatch.setattr(git_ops.time, "sleep", lambda s: real_sleep(min(s, 0.01)))
    monkeypatch.setattr(git_utils, "_sleep", lambda s: real_sleep(min(s, 0.01)))
    return tmp_path


def _advance_head_times(monkeypatch, repo: Path, times: int) -> None:
    """update-ref 前一刻由他方 commit 推進 HEAD，共 ``times`` 次。"""
    original = git_ops._prevalidate_guard_env
    state = {"n": 0}

    def racing(repo_root, commit_sha, old_head):
        if state["n"] < times:
            state["n"] += 1
            other = repo / f"other-{state['n']}.txt"
            other.write_text("x\n")
            _git(repo, "add", other.name)
            _git(repo, "commit", "-q", "-m", f"competing {state['n']}")
        return original(repo_root, commit_sha, old_head)

    monkeypatch.setattr(git_ops, "_prevalidate_guard_env", racing)


def _run(repo: Path):
    return git_utils.auto_commit_ticket_md_with_retry(
        str(repo / f"{_TID}.md"), _TID, "Solution"
    )


def test_control_no_race_no_retry_no_log(repo):
    result = _run(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 1
    assert _read_log(repo) == ""


def test_head_advanced_retries_and_commit_content_correct(repo, monkeypatch):
    _advance_head_times(monkeypatch, repo, 1)
    result = _run(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 2
    assert _git(repo, "show", f"HEAD:{_TID}.md") == "v2\n"
    # 他方提交仍在歷史中，重試提交疊在其上
    assert _git(repo, "log", "--format=%s", "-3").splitlines()[1] == "competing 1"
    assert _git(repo, "show", "--name-only", "--format=", "HEAD").split() == [f"{_TID}.md"]


def test_retry_event_logged_with_fields(repo, monkeypatch):
    _advance_head_times(monkeypatch, repo, 1)
    _run(repo)
    log = _read_log(repo)
    assert re.search(r"retry .*ticket=" + re.escape(_TID), log)
    assert "reason=cas_rejected" in log
    assert re.search(r"waited_s=\d+(\.\d+)?", log)
    assert re.search(r"attempt=1\b", log)


def test_cas_rejection_does_not_sleep_inside_single_git_call(repo, monkeypatch):
    """CAS 拒絕以同一 old_head 內層重試必敗，不應在內層睡眠。"""
    sleeps = []
    monkeypatch.setattr(git_ops.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(git_utils, "_sleep", lambda s: sleeps.append(s))
    _advance_head_times(monkeypatch, repo, 1)
    _run(repo)
    assert 1 not in sleeps  # _RETRY_WAIT_SECONDS 的內層等待


def test_residual_ref_lock_exhausts_logs_and_reports(repo, capsys):
    lock = repo / ".git" / "refs" / "heads" / "main.lock"
    lock.write_text("residue\n")
    failed = git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    assert failed is True
    log = _read_log(repo)
    assert "final_failure" in log
    assert "main.lock" in log
    assert re.search(r"attempt=\d+", log)
    assert re.search(r"waited_s=\d+(\.\d+)?", log)


def test_control_no_lock_writes_no_failure_record(repo):
    failed = git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    assert failed is False
    assert "final_failure" not in _read_log(repo)


def test_exhausted_stderr_lists_path_and_remedy(repo, monkeypatch, capsys):
    _advance_head_times(monkeypatch, repo, 10_000)
    failed = git_utils.commit_ticket_md_reporting(
        "append-log", str(repo / f"{_TID}.md"), _TID, "Solution"
    )
    err = capsys.readouterr().err
    assert failed is True
    assert str(repo / f"{_TID}.md") in err
    # W1-075.2：CAS 分支首選 ticket track commit（隔離索引），不再指示 git add
    assert f"ticket track commit {_TID}" in err
    assert f"-- {repo / (_TID + '.md')}" in err
    assert "不要用裸 git commit" in err
    assert "git add" not in err
    assert "final_failure" in _read_log(repo)


def test_log_write_failure_goes_to_stderr_and_keeps_commit_result(repo, monkeypatch, capsys):
    # 日誌目錄位置被檔案佔住 -> makedirs 失敗
    blocker = repo / ".claude"
    blocker.write_text("not a dir\n")
    _advance_head_times(monkeypatch, repo, 1)
    result = _run(repo)
    assert result["status"] == "committed"
    assert _git(repo, "show", f"HEAD:{_TID}.md") == "v2\n"
    assert "日誌寫入失敗" in capsys.readouterr().err


def test_e2_mock_path_does_not_write_into_process_cwd_repo(repo, monkeypatch, capsys):
    """E2：票檔不存在的 mock 路徑（"p"）不得退回 process cwd 所屬 repo 寫日誌。"""
    monkeypatch.chdir(repo)  # process cwd 是一個真 repo，正是污染主 repo 的條件

    def fake(*_a, result_out=None, **_k):
        result_out.update({"error": "fatal: Unable to create '/r/.git/refs/heads/main.lock': File exists."})
        return "git_failed"

    monkeypatch.setattr(git_utils, "_auto_commit_ticket_md", fake)
    out = git_utils.auto_commit_ticket_md_with_retry("p", "id", "s")
    assert out["status"] == "git_failed"
    assert _read_log(repo) == ""
    assert "未寫檔" in capsys.readouterr().err


_INDEX_LOCK = "fatal: Unable to create '/r/.git/index.lock': File exists."
_CAS = (
    "fatal: update_ref failed for ref 'HEAD': cannot lock ref 'HEAD': "
    "is at aaaa but expected bbbb"
)
_HOOK_REJECT = "fatal: ref updates aborted by hook"


def _always_fail_with(monkeypatch, error: str) -> None:
    """提交恆以 ``error`` 失敗；亂數固定 0.5，鎖退避係數恰為 1。"""

    def fake(*_a, result_out=None, **_k):
        result_out["error"] = error
        return "git_failed"

    monkeypatch.setattr(git_utils, "_auto_commit_ticket_md", fake)
    monkeypatch.setattr(git_utils, "_random", lambda: 0.5, raising=False)


class _FakeClock:
    """假時鐘：每次提交嘗試前進 ``per_attempt`` 秒，sleep 前進其等待秒數。"""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _install_fake_clock(monkeypatch, per_attempt: float) -> _FakeClock:
    """重試判定改用假時鐘，與機器負載及 git 子程序實際耗時隔離。"""
    clock = _FakeClock()
    original = git_utils._auto_commit_ticket_md

    def timed(*args, **kwargs):
        status = original(*args, **kwargs)
        clock.now += per_attempt
        return status

    monkeypatch.setattr(git_utils, "_clock", clock)
    monkeypatch.setattr(git_utils, "_auto_commit_ticket_md", timed)
    monkeypatch.setattr(git_utils, "_sleep", lambda s: setattr(clock, "now", clock.now + s))
    return clock


def test_slow_first_attempt_still_retries_once(repo, monkeypatch):
    """首次嘗試耗時遠超預算時，可重試失敗仍須重試（高負載下零重試的回歸）。"""
    _install_fake_clock(monkeypatch, per_attempt=10.0)
    _advance_head_times(monkeypatch, repo, 1)
    result = _run(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 2


def test_control_fast_attempt_retries_once(repo, monkeypatch):
    """正向對照：嘗試不耗時時同一競爭同樣重試一次（與慢嘗試路徑結果一致）。"""
    _install_fake_clock(monkeypatch, per_attempt=0.0)
    _advance_head_times(monkeypatch, repo, 1)
    result = _run(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 2


def test_min_retries_guaranteed_then_wall_cap_stops(repo, monkeypatch):
    """持續被拒且每次嘗試都超過牆鐘上限：恰好最少重試次數後停止（1 + MIN）。"""
    monkeypatch.setattr(git_utils, "_COMMIT_MIN_RETRIES", 3)
    _install_fake_clock(monkeypatch, per_attempt=30.0)
    _advance_head_times(monkeypatch, repo, 10_000)
    result = _run(repo)
    assert result["status"] == "git_failed"
    assert result["attempts"] == 4


def test_budget_counts_sleep_only_not_attempt_time(repo, monkeypatch):
    """等待預算只計 sleep：每次嘗試 1 秒、退避 1 秒、預算 2.5 秒 -> 兩次重試後停止。"""
    monkeypatch.setattr(git_utils, "_COMMIT_MIN_RETRIES", 0)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BACKOFF_SECONDS", (1.0,))
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 2.5)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_WALL_CAP_SECONDS", 1000.0)
    _always_fail_with(monkeypatch, _INDEX_LOCK)
    _install_fake_clock(monkeypatch, per_attempt=1.0)
    result = _run(repo)
    assert result["status"] == "git_failed"
    assert result["attempts"] == 3


def test_wall_cap_limits_retries_beyond_min(repo, monkeypatch):
    """最少重試之外的額外重試受牆鐘上限約束（對照：上限放寬則多重試）。"""
    monkeypatch.setattr(git_utils, "_COMMIT_MIN_RETRIES", 0)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BACKOFF_SECONDS", (1.0,))
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 1000.0)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_WALL_CAP_SECONDS", 5.5)
    _always_fail_with(monkeypatch, _INDEX_LOCK)
    clock = _install_fake_clock(monkeypatch, per_attempt=1.0)
    capped = _run(repo)["attempts"]
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_WALL_CAP_SECONDS", 9.5)
    clock.now = 0.0
    relaxed = _run(repo)["attempts"]
    assert capped < relaxed
    # 假時鐘決定性推算：牆鐘 5.5 -> 3 次、9.5 -> 5 次
    assert capped == 3
    assert relaxed == 5


def test_e2_global_sleep_patch_leaks_into_subprocess_polling_but_seam_does_not(monkeypatch):
    """E2 正向對照：改寫全域 time.sleep 會讓 subprocess 輪詢推進假時鐘（推進量取決於子程序
    實際耗時）；改用 git_utils._sleep 接縫後，同一子程序呼叫推進量固定為 0。"""
    cmd = ["sleep", "0.3"]
    leaked = _FakeClock()
    with monkeypatch.context() as m:
        m.setattr(git_ops.time, "sleep", lambda s: setattr(leaked, "now", leaked.now + s))
        subprocess.run(cmd, timeout=30, check=True)
    assert leaked.now > 0.0  # 正向對照：全域 patch 確實被輪詢污染

    seam = _install_fake_clock(monkeypatch, per_attempt=0.0)
    subprocess.run(cmd, timeout=30, check=True)
    assert seam.now == 0.0


def test_default_log_dir_is_isolated_by_conftest():
    """E2：未自行覆寫的測試，日誌根目錄由 conftest 導向 tmp 絕對路徑。"""
    import os

    assert os.path.isabs(git_utils._RETRY_LOG_DIR)


# ---------------------------------------------------------------------------
# CAS 拒絕與鎖競爭分開計次（3.10.0-W1-007）
# ---------------------------------------------------------------------------


def _production_budgets(monkeypatch) -> list:
    """還原正式常數（fixture 縮小過），回傳收集 _sleep 秒數的清單。"""
    monkeypatch.setattr(git_utils, "_COMMIT_MIN_RETRIES", 3)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BACKOFF_SECONDS", (0.5, 1.0, 2.0))
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 5.0)
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_WALL_CAP_SECONDS", 20.0)
    slept: list = []
    monkeypatch.setattr(git_utils, "_sleep", slept.append)
    return slept


def _scripted(monkeypatch, errors) -> list:
    """依序以 ``errors`` 失敗，用完後成功；回傳呼叫紀錄。"""
    remaining = list(errors)
    calls: list = []

    def fake(*_a, result_out=None, **_k):
        calls.append(1)
        if remaining:
            result_out["error"] = remaining.pop(0)
            return "git_failed"
        return "committed"

    monkeypatch.setattr(git_utils, "_auto_commit_ticket_md", fake)
    return calls


def test_six_cas_rejections_then_commits_with_short_waits(repo, monkeypatch):
    slept = _production_budgets(monkeypatch)
    _scripted(monkeypatch, [_CAS] * 6)
    result = _run(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 7
    assert sum(slept) < 1


@pytest.mark.parametrize("random_value,expected", [(0.0, 0.0), (1.0, 0.05)])
def test_cas_delay_is_random_times_max(repo, monkeypatch, random_value, expected):
    slept = _production_budgets(monkeypatch)
    monkeypatch.setattr(git_utils, "_random", lambda: random_value)
    _scripted(monkeypatch, [_CAS])
    _run(repo)
    assert slept == [pytest.approx(expected)]


@pytest.mark.parametrize("random_value,factor", [(0.0, 0.5), (0.5, 1.0), (1.0, 1.5)])
def test_lock_backoff_is_jittered(repo, monkeypatch, random_value, factor):
    slept = _production_budgets(monkeypatch)
    monkeypatch.setattr(git_utils, "_random", lambda: random_value)
    _scripted(monkeypatch, [_INDEX_LOCK] * 3)
    _run(repo)
    assert slept == [pytest.approx(d * factor) for d in (0.5, 1.0, 2.0)]


def test_cas_stops_at_max_retries(repo, monkeypatch):
    _production_budgets(monkeypatch)
    _scripted(monkeypatch, [_CAS] * 100)
    result = _run(repo)
    assert result["status"] == "git_failed"
    assert result["attempts"] == 21


def test_cas_extra_retries_stop_at_wall_cap(repo, monkeypatch):
    """每次嘗試 25 秒、上限 60 秒：前 3 次重試必做，第 4 次超過上限不做。"""
    _production_budgets(monkeypatch)
    _scripted(monkeypatch, [_CAS] * 100)
    _install_fake_clock(monkeypatch, per_attempt=25.0)
    assert _run(repo)["attempts"] == 4


def test_cas_and_lock_are_counted_separately(repo, monkeypatch):
    """CAS 次數不消耗鎖競爭的退避序號：首次鎖失敗仍退避 0.5 秒。"""
    slept = _production_budgets(monkeypatch)
    monkeypatch.setattr(git_utils, "_random", lambda: 0.5)
    _scripted(monkeypatch, [_CAS] * 5 + [_INDEX_LOCK])
    assert _run(repo)["status"] == "committed"
    assert slept[-1] == pytest.approx(0.5)


def _old_lock(repo: Path, name: str) -> Path:
    lock = repo / ".git" / "refs" / "heads" / name
    lock.write_text("residue\n")
    stamp = time.time() - 3600
    os.utime(lock, (stamp, stamp))
    return lock


def test_cas_with_unrelated_stale_lock_still_retries(repo, monkeypatch):
    _old_lock(repo, "unrelated.lock")
    _advance_head_times(monkeypatch, repo, 1)
    result = _run(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 2


def test_control_head_branch_stale_lock_tries_once(repo):
    _old_lock(repo, "main.lock")
    result = _run(repo)
    assert result["status"] == "git_failed"
    assert result["attempts"] == 1


def test_control_hook_rejection_tries_once(repo, monkeypatch):
    _scripted(monkeypatch, [_HOOK_REJECT] * 5)
    assert _run(repo)["attempts"] == 1


@pytest.mark.parametrize("error,label", [(_CAS, "cas"), (_INDEX_LOCK, "lock"), ("fatal: x", "other")])
def test_log_line_has_failure_class_before_reason(repo, monkeypatch, error, label):
    _scripted(monkeypatch, [error])
    _run(repo)
    assert re.search(r" class=" + label + r" reason=", _read_log(repo))


# ---------------------------------------------------------------------------
# 重試時沿用守衛預驗證結果
# ---------------------------------------------------------------------------

_REL = f"docs/work-logs/v0/tickets/{_TID}.md"


@pytest.fixture
def guarded(repo, monkeypatch):
    """repo 加上守衛檔（執行以替身取代）與 docs/work-logs 下的票檔。"""
    guard = repo / git_ops._GUARD_RELPATH
    guard.parent.mkdir(parents=True)
    guard.write_text("")
    md = repo / _REL
    md.parent.mkdir(parents=True)
    md.write_text("t1\n")
    _git(repo, "add", _REL)
    _git(repo, "commit", "-q", "-m", "ticket")
    md.write_text("t2\n")
    state = {"calls": 0, "result": (0, "PREVALIDATE_CLEAN\n", "")}

    def fake_guard(_root, _stdin):
        state["calls"] += 1
        return state["result"]

    monkeypatch.setattr(git_ops, "_run_guard_prevalidate", fake_guard)
    monkeypatch.setattr(git_ops, "_report_prevalidate_failure", lambda *_a: None)
    return state


def _commit_guarded(repo: Path, extra=()):
    return git_utils.auto_commit_ticket_md_with_retry(
        str(repo / _REL), _TID, "Solution", extra_paths=list(extra)
    )


def test_guard_runs_once_across_four_cas_rejections(repo, guarded, monkeypatch):
    _production_budgets(monkeypatch)
    _advance_head_times(monkeypatch, repo, 4)
    result = _commit_guarded(repo)
    assert result["status"] == "committed"
    assert result["attempts"] == 5
    assert guarded["calls"] == 1


def test_guard_reruns_when_paths_include_non_ticket_file(repo, guarded, monkeypatch):
    (repo / "src.py").write_text("x = 1\n")
    _production_budgets(monkeypatch)
    _advance_head_times(monkeypatch, repo, 2)
    assert _commit_guarded(repo, extra=[str(repo / "src.py")])["status"] == "committed"
    assert guarded["calls"] == 3


@pytest.mark.parametrize("guard_result", [
    (0, "", "提醒：WARN"),
    (git_ops._GUARD_BLOCK_EXIT_CODE, "", "deny"),
    (1, "", "uv 失敗"),
])
def test_guard_reruns_when_previous_result_not_clean(repo, guarded, monkeypatch, guard_result):
    guarded["result"] = guard_result
    _production_budgets(monkeypatch)
    _advance_head_times(monkeypatch, repo, 2)
    assert _commit_guarded(repo)["status"] == "committed"
    assert guarded["calls"] == 3


def test_guard_reruns_when_ticket_changes_in_head_between_retries(repo, guarded, monkeypatch):
    """他方提交改了同一票檔：舊 blob 不同，鍵不同。"""
    _production_budgets(monkeypatch)
    original = git_ops._prevalidate_guard_env
    state = {"n": 0}

    def racing(repo_root, commit_sha, old_head):
        env = original(repo_root, commit_sha, old_head)
        if state["n"] < 1:
            state["n"] += 1
            md = repo / _REL
            mine = md.read_text()
            md.write_text("theirs\n")
            _git(repo, "add", _REL)
            _git(repo, "commit", "-q", "-m", "theirs")
            md.write_text(mine)
        return env

    monkeypatch.setattr(git_ops, "_prevalidate_guard_env", racing)
    assert _commit_guarded(repo)["status"] == "committed"
    assert guarded["calls"] == 2


def test_reused_result_builds_token_from_new_commit(repo, guarded):
    """命中時 token 仍以本次的 commit 與 HEAD 組出；訊息不同則重跑。"""
    head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "add", _REL)
    tree = _git(repo, "write-tree").strip()
    first = _git(repo, "commit-tree", tree, "-p", head, "-m", "m").strip()
    moved = _git(repo, "commit-tree", f"{head}^{{tree}}", "-p", head, "-m", "moved").strip()
    second = _git(repo, "commit-tree", tree, "-p", moved, "-m", "m").strip()
    renamed = _git(repo, "commit-tree", tree, "-p", moved, "-m", "n").strip()
    root = str(repo)
    ref = "refs/heads/main"
    assert git_ops._prevalidate_guard_env(root, first, head) == f"{first}:{head}:{ref}"
    assert git_ops._prevalidate_guard_env(root, second, moved) == f"{second}:{moved}:{ref}"
    assert guarded["calls"] == 1
    git_ops._prevalidate_guard_env(root, renamed, moved)
    assert guarded["calls"] == 2
