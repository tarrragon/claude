"""
worktree merge 隔離索引 CAS 合併的 tmp repo 測試（0.5.0-W1-238.1）

五種情境：HEAD 於合併中被推進、空合併、三方合併成功、文字衝突中止、工作區有他人修改；
另含合併前檢查掛點的失敗、例外、未註冊三個對照。
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import worktree_manager as wm  # noqa: E402
import merge_cas as mc  # noqa: E402

A_LINES = [f"line{i}\n" for i in range(1, 11)]


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def commit_file(repo, name, text, msg):
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-m", msg)


def replace_line(repo, name, lineno, text):
    lines = (repo / name).read_text().splitlines(keepends=True)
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
    commit_file(r, "b.txt", "b\n", "base b")
    return r


def make_branch(repo, edits):
    """在 feat 分支提交 edits（{檔名: 全文}），回到 main。"""
    git(repo, "checkout", "-b", "feat")
    for name, text in edits.items():
        commit_file(repo, name, text, f"feat {name}")
    git(repo, "checkout", "main")


def head(repo):
    return git(repo, "rev-parse", "HEAD")


def no_merge_state(repo):
    assert not (repo / ".git" / "MERGE_HEAD").exists()


class TestCasMergeScenarios:
    def test_head_advanced_during_merge_still_lands(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})
        calls = []

        def advance_once(commit, ref, expected_old, attempt):
            calls.append((commit, expected_old, attempt))
            if attempt == 1:
                commit_file(repo, "c.txt", "c\n", "concurrent")
            return wm.CheckResult(True)

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advance_once)

        assert out.ok and out.attempts == 2
        assert [c[2] for c in calls] == [1, 2]
        assert calls[0][0] != calls[1][0]  # 每次嘗試依新 HEAD 產生不同 commit
        no_merge_state(repo)
        assert head(repo) == out.commit_sha
        assert (repo / "c.txt").exists() and (repo / "b.txt").read_text() == "b-feat\n"
        assert git(repo, "status", "--porcelain") == ""

    def test_empty_merge_rejected(self, repo):
        make_branch(repo, {"b.txt": "same\n"})
        commit_file(repo, "b.txt", "same\n", "main makes the same change")
        before = head(repo)

        out = wm.merge_branch_cas("feat", repo=str(repo))

        assert not out.ok and "空合併" in out.error
        assert head(repo) == before
        no_merge_state(repo)

    def test_three_way_merge_success(self, repo):
        make_branch(repo, {"a.txt": replace_line_text(A_LINES, 9, "feat9")})
        commit_file(repo, "a.txt", replace_line_text(A_LINES, 1, "main1"), "main edit")
        main_before = head(repo)

        out = wm.merge_branch_cas("feat", repo=str(repo))

        assert out.ok
        merged = (repo / "a.txt").read_text().splitlines()
        assert merged[0] == "main1" and merged[8] == "feat9"
        assert git(repo, "rev-parse", "HEAD^1") == main_before
        assert git(repo, "rev-parse", "HEAD^2") == git(repo, "rev-parse", "feat")
        assert "a.txt" in out.synced and git(repo, "status", "--porcelain") == ""

    def test_text_conflict_aborts_without_moving_head(self, repo):
        make_branch(repo, {"a.txt": replace_line_text(A_LINES, 5, "feat5")})
        commit_file(repo, "a.txt", replace_line_text(A_LINES, 5, "main5"), "main edit")
        before = head(repo)

        out = wm.merge_branch_cas("feat", repo=str(repo))

        assert not out.ok and "衝突" in out.error
        assert head(repo) == before
        no_merge_state(repo)
        assert git(repo, "status", "--porcelain") == ""

    def test_dirty_shared_workspace_not_overwritten(self, repo):
        make_branch(repo, {"a.txt": replace_line_text(A_LINES, 9, "feat9"), "b.txt": "b-feat\n"})
        (repo / "a.txt").write_text("someone else's edit\n")

        out = wm.merge_branch_cas("feat", repo=str(repo))

        assert out.ok
        assert (repo / "a.txt").read_text() == "someone else's edit\n"
        assert "a.txt" in out.skipped and "a.txt" not in out.synced
        assert out.synced == ["b.txt"] and (repo / "b.txt").read_text() == "b-feat\n"


def replace_line_text(lines, lineno, text):
    copy = list(lines)
    copy[lineno - 1] = text + "\n"
    return "".join(copy)


class TestPreMergeCheckHook:
    def test_check_failure_leaves_ref_unchanged(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})
        before = head(repo)
        seen = {}

        def reject(commit, ref, expected_old, attempt):
            seen.update(commit=commit, ref=ref, old=expected_old)
            return wm.CheckResult(False, "suite red")

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=reject)

        assert not out.ok and out.error == "suite red"
        assert seen["ref"] == "refs/heads/main" and seen["old"] == before
        assert head(repo) == before
        no_merge_state(repo)
        assert git(repo, "status", "--porcelain") == ""

    def test_check_exception_leaves_ref_unchanged(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})
        before = head(repo)

        def boom(commit, ref, expected_old, attempt):
            raise RuntimeError("runner crashed")

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=boom)

        assert not out.ok and "runner crashed" in out.error
        assert head(repo) == before
        no_merge_state(repo)

    def test_no_check_registered_updates_ref(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})
        before = head(repo)

        out = wm.merge_branch_cas("feat", repo=str(repo))

        assert out.ok and head(repo) == out.commit_sha != before

    def test_check_receives_commit_reachable_for_detached_checkout(self, repo, tmp_path):
        make_branch(repo, {"b.txt": "b-feat\n"})
        probe = tmp_path / "probe"

        def verify(commit, ref, expected_old, attempt):
            git(repo, "worktree", "add", "--detach", str(probe), commit)
            content = (probe / "b.txt").read_text()
            git(repo, "worktree", "remove", "--force", str(probe))
            return wm.CheckResult(content == "b-feat\n", "content mismatch")

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=verify)

        assert out.ok


def is_ticket_path(path):
    """測試用豁免判定：tk- 開頭視為票面路徑。"""
    return path.startswith("tk-")


@pytest.fixture(autouse=True)
def restore_git_raw():
    real = mc._git_raw
    yield
    mc._git_raw = real


def advancer(repo, times, prefix):
    """前 times 次 update-ref 之前各推進 main 一個 commit（檔名以 prefix 開頭）；回傳恆綠燈的檢查，
    其 calls 記錄每次被呼叫的 attempt。推進掛在 update-ref 而非檢查內：檢查被沿用跳過時推進照常發生。"""
    real, state, calls = mc._git_raw, {"n": 0}, []

    def patched(args, repo_path, input_bytes=None):
        if args and args[0] == "update-ref" and state["n"] < times:
            state["n"] += 1
            commit_file(repo, f"{prefix}{state['n']}.txt", "x\n", f"concurrent {state['n']}")
        return real(args, repo_path, input_bytes)

    def check(commit, ref, expected_old, attempt):
        calls.append(attempt)
        return wm.CheckResult(True)

    mc._git_raw = patched
    check.calls = calls
    return check


class TestExemptAdvanceRetryBudget:
    """main 只被豁免路徑推進時不消耗重試預算（3.9.0-W1-063）。"""

    def test_exempt_advances_beyond_gate_limit_still_land(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 4, "tk-"),
                                  max_retries=3, exempt_paths=is_ticket_path)

        assert out.ok and out.attempts == 5
        assert head(repo) == out.commit_sha

    def test_exempt_advances_beyond_default_budget_still_land(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 4, "tk-"),
                                  exempt_paths=is_ticket_path)

        assert out.ok

    def test_without_exempt_predicate_same_fixture_aborts(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 4, "tk-"),
                                  max_retries=3)

        assert not out.ok

    def test_non_exempt_advances_still_abort_at_gate_limit(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 4, "src-"),
                                  max_retries=3, exempt_paths=is_ticket_path)

        assert not out.ok
        # update-ref 舊值不符的原始字串經 merge_cas 重試判斷後，預算耗盡才原樣回報
        assert "cannot lock ref" in out.error and "is at" in out.error and "but expected" in out.error

    def test_non_exempt_advances_still_abort_at_default_budget(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 4, "src-"),
                                  exempt_paths=is_ticket_path)

        assert not out.ok

    def test_exempt_retries_have_independent_cap(self, repo, monkeypatch):
        monkeypatch.setattr(mc, "_EXEMPT_RETRY_MAX", 2)
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 4, "tk-"),
                                  max_retries=3, exempt_paths=is_ticket_path)

        assert not out.ok


class TestExemptLongContention:
    """各線大量寫票：main 被豁免路徑連續推進超過舊上限 10 次仍須合入（3.9.0-W1-478）。"""

    def test_exempt_advances_beyond_old_cap_land(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 15, "tk-"),
                                  exempt_paths=is_ticket_path)

        assert out.ok and out.attempts == 16

    def test_non_exempt_advances_same_volume_still_abort(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 15, "src-"),
                                  exempt_paths=is_ticket_path)

        assert not out.ok

    def test_abort_message_reports_advance_count(self, repo, monkeypatch):
        monkeypatch.setattr(mc, "_EXEMPT_RETRY_MAX", 2)
        make_branch(repo, {"b.txt": "b-feat\n"})

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 5, "tk-"),
                                  exempt_paths=is_ticket_path)

        assert not out.ok and "推進 3 次" in out.error

    def test_each_exempt_retry_logs_attempt_duration(self, repo, capsys):
        make_branch(repo, {"b.txt": "b-feat\n"})

        wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 2, "tk-"),
                            exempt_paths=is_ticket_path)

        assert capsys.readouterr().err.count("[merge-cas] 豁免推進重試") == 2


class TestExemptRetryReusesCheck:
    """main 只被豁免路徑推進時，重試沿用前次檢查結果（3.9.0-W1-478.1）。"""

    def test_exempt_only_advances_run_check_once(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})
        check = advancer(repo, 4, "tk-")

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=check, exempt_paths=is_ticket_path)

        assert out.ok and out.attempts == 5
        assert check.calls == [1]
        assert head(repo) == out.commit_sha

    def test_non_exempt_advance_reruns_check(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})
        check = advancer(repo, 2, "src-")

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=check, exempt_paths=is_ticket_path)

        assert out.ok and check.calls == [1, 2, 3]

    def test_retry_attempts_do_not_pay_check_duration(self, repo, monkeypatch, capsys):
        now = {"t": 0.0}
        monkeypatch.setattr(mc, "_clock", lambda: now["t"])
        make_branch(repo, {"b.txt": "b-feat\n"})
        check = advancer(repo, 5, "tk-")

        def slow_check(commit, ref, expected_old, attempt):
            now["t"] += 12.0  # 注入時鐘：合併前檢查每次約 12 秒
            return check(commit, ref, expected_old, attempt)

        out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=slow_check, exempt_paths=is_ticket_path)

        assert out.ok
        durations = [float(m) for m in re.findall(r"耗時 ([0-9.]+) 秒", capsys.readouterr().err)]
        assert len(durations) == 5
        assert all(d < 1.0 for d in durations[1:])

    def test_merge_cas_lines_written_to_worktree_merge_log(self, repo):
        make_branch(repo, {"b.txt": "b-feat\n"})

        wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=advancer(repo, 2, "tk-"),
                            exempt_paths=is_ticket_path)

        log = (repo / ".claude" / "logs" / "worktree-merge.log").read_text()
        assert log.count("[merge-cas] 豁免推進重試") == 2


RELAY_HEADER = "[worktree merge] reference-transaction 輸出："
GUARD_WARNING = "[test-guard] 提醒：命中 1 項 WARN 級發現"


def install_ref_hook(repo, body):
    hook = repo / ".git" / "hooks" / "reference-transaction"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f'#!/bin/sh\n[ "$1" = prepared ] || exit 0\n{body}\n', encoding="utf-8")
    hook.chmod(0o755)


WARN_HOOK = f"echo '{GUARD_WARNING}' >&2\nexit 0"
SILENT_HOOK = "exit 0"


class TestGuardStderrRelay:
    """合併成功時印出 update-ref 期間 reference-transaction hook 的 stderr（真實 git hook）。"""

    @staticmethod
    def _branches(repo, names):
        for name in names:
            git(repo, "checkout", "-b", name, "main")
            commit_file(repo, f"{name}.txt", f"{name}\n", f"add {name}")
        git(repo, "checkout", "main")

    @staticmethod
    def _batch(repo, names):
        items = [mc.BatchItem(n, git(repo, "rev-parse", n), f"Merge {n}") for n in names]
        return mc.BatchHooks(collect=lambda: items)

    @staticmethod
    def _print(repo, monkeypatch, capsys, outcome):
        monkeypatch.setattr(wm, "_main_root", lambda: str(repo))
        capsys.readouterr()
        rc = wm._print_merge_outcome(outcome, "T")
        return rc, capsys.readouterr().out

    @pytest.mark.parametrize("followers", [[], ["t2"]], ids=["single", "batch"])
    @pytest.mark.parametrize("hook,relayed", [(WARN_HOOK, True), (SILENT_HOOK, False)],
                             ids=["warn", "silent"])
    def test_relay_follows_hook_output(self, repo, monkeypatch, capsys, followers, hook, relayed):
        self._branches(repo, ["t1", *followers])
        batch = self._batch(repo, followers) if followers else None
        install_ref_hook(repo, hook)

        out = wm.merge_branch_cas("t1", repo=str(repo), batch=batch)
        rc, text = self._print(repo, monkeypatch, capsys, out)

        assert out.ok and rc == 0
        for name in ["t1", *followers]:
            assert (repo / f"{name}.txt").exists()
        assert (f"{RELAY_HEADER}\n{GUARD_WARNING}\n" in text) is relayed
        assert (RELAY_HEADER in text) is relayed

    def test_batch_with_several_writes_relays_each_in_order(self, repo, monkeypatch, capsys):
        """紅燈分支把一批拆成兩次寫入：標頭一次，兩次寫入的輸出依序串接。"""
        self._branches(repo, ["t1", "bad", "t3"])
        batch = self._batch(repo, ["bad", "t3"])
        install_ref_hook(repo, "echo run >> .git/hook-runs\n"
                               "echo \"write $(wc -l < .git/hook-runs | tr -d ' ')\" >&2\nexit 0")

        def red_with_bad(commit, ref, old, attempt):
            tree = git(repo, "ls-tree", "--name-only", commit).splitlines()
            return mc.CheckResult("bad.txt" not in tree, "紅燈")

        out = wm.merge_branch_cas("t1", repo=str(repo), pre_merge_check=red_with_bad, batch=batch)
        rc, text = self._print(repo, monkeypatch, capsys, out)

        assert out.ok and rc == 0
        assert (repo / "t3.txt").exists() and not (repo / "bad.txt").exists()
        assert f"{RELAY_HEADER}\nwrite 1\nwrite 2\n" in text
        assert text.count(RELAY_HEADER) == 1

    def test_hook_rejection_output_unchanged(self, repo, monkeypatch, capsys):
        self._branches(repo, ["t1"])
        before = head(repo)
        install_ref_hook(repo, "echo '[test-guard] 阻擋' >&2\nexit 1")

        out = wm.merge_branch_cas("t1", repo=str(repo))
        rc, text = self._print(repo, monkeypatch, capsys, out)

        assert not out.ok and rc == 1
        assert head(repo) == before
        assert "[test-guard] 阻擋" in text
        assert RELAY_HEADER not in text

    def test_batch_follower_prints_no_relay(self, repo, monkeypatch, capsys):
        """跟隨者行程沒有執行 update-ref，輸出只出現在領導者行程。"""
        rc, text = self._print(repo, monkeypatch, capsys,
                               mc.MergeOutcome(True, commit_sha="abc123", via="批次 b9"))
        assert rc == 0 and RELAY_HEADER not in text


class TestExemptWallClockStartsAfterFirstExempt:
    """豁免牆鐘自第一次 retry_exempt 後起算，第一次嘗試（含合併前檢查）不計入（3.9.0-W1-479）。"""

    @staticmethod
    def _run(monkeypatch, durations, final="ok"):
        now = {"t": 0.0}
        monkeypatch.setattr(mc, "_clock", lambda: now["t"])
        steps = list(durations)

        def attempt():
            now["t"] += steps.pop(0)
            return ("retry_exempt", "moved") if steps else (final, "")

        return mc._run_with_retry(attempt)

    def test_slow_first_attempt_does_not_abort(self, monkeypatch):
        status, _, attempts = self._run(monkeypatch, [1470.0, 0.5, 0.5, 0.5])

        assert status == "ok" and attempts == 4

    def test_exempt_retries_over_wall_cap_still_abort(self, monkeypatch):
        status, error, _ = self._run(monkeypatch, [1470.0, 400.0, 400.0, 0.5])

        assert status == "abort" and "moved" in error

    def test_exempt_count_cap_still_aborts(self, monkeypatch):
        status, _, attempts = self._run(monkeypatch, [0.0] * (mc._EXEMPT_RETRY_MAX + 3))

        assert status == "abort" and attempts == mc._EXEMPT_RETRY_MAX + 1
