"""git_ops.commit_files_isolated 測試套件。

驗證隔離提交完整性要件：GIT_INDEX_FILE 隔離、範圍自我驗證、空 tree 短路、
CAS update-ref 失敗不覆蓋、index.lock 重試。

TestRunGitTimeout：迴歸釘子搬遷。承接 1.0.0-W7-003 ANA 結論（TD-2 採納，
原測項位於 test_git_subprocess_timeout.py，對象為已移除的
git_utils._run_git）——git 命令原無 timeout 時，git hang（等認證 /
index.lock）會無限等待。git_utils._auto_commit_ticket_md 改委派
git_ops.commit_files_isolated 後，git 呼叫的 timeout 保證改由本模組的
_run_git 負責，原測項隨之搬遷至此，測試對象改為 git_ops._run_git。

TestAutoCommitCompletionFilesWorktreeCwd：0.2.1-W4-026 迴歸。lifecycle.
_auto_commit_completion_files 呼叫 commit_files_isolated 未傳 cwd 時，git
以呼叫端 process cwd（而非票面 md 實際所在的 repo）解析 --show-toplevel；
代理人在 linked worktree 內執行 `ticket track complete` 時，票面 md 已由
get_ticket_state_root() 統一落在主倉庫，git 卻以 worktree 為 repo，對主
倉庫路徑執行 `git add` 得到 `fatal: ... is outside repository`。本類別以
真實 tmp 主倉庫 + `git worktree add` 建立的 linked worktree 重現：process
cwd 切至 worktree 後呼叫 `_auto_commit_completion_files`（傳入路徑為主
倉庫內的票面 md），驗證修復後提交確實落在主倉庫 HEAD。
"""

import os
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ticket_system.lib import git_ops

_TARGET = "docs/work-logs/v1/tickets/a.md"
_REPO_ROOT = os.getcwd()


def _run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False,
    )


def _fake_run_factory(calls, extra_changed=None, same_tree=False, repo_root=None):
    """建立模擬 git plumbing 各步驟輸出的 fake subprocess.run。"""
    extra_changed = extra_changed or []
    repo_root = repo_root or _REPO_ROOT

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[:2] == ["git", "rev-parse"] and len(args) > 2 and args[2] == "--show-toplevel":
            return MagicMock(returncode=0, stdout=f"{repo_root}\n", stderr="")
        if args[:2] == ["git", "rev-parse"] and args[2] == "HEAD":
            return MagicMock(returncode=0, stdout="old_head_sha\n", stderr="")
        if args[:2] == ["git", "rev-parse"] and args[2].endswith("^{tree}"):
            tree = "tree_sha\n" if same_tree else "old_tree_sha\n"
            return MagicMock(returncode=0, stdout=tree, stderr="")
        if args[:2] == ["git", "read-tree"]:
            return MagicMock(returncode=0, stdout="", stderr="")
        if args[:2] == ["git", "add"]:
            return MagicMock(returncode=0, stdout="", stderr="")
        if args[:2] == ["git", "write-tree"]:
            return MagicMock(returncode=0, stdout="tree_sha\n", stderr="")
        if args[:2] == ["git", "commit-tree"]:
            return MagicMock(returncode=0, stdout="new_commit_sha\n", stderr="")
        if args[:2] == ["git", "diff"]:
            changed = [_TARGET] + extra_changed
            return MagicMock(returncode=0, stdout="".join(p + "\0" for p in changed), stderr="")
        if args[:2] == ["git", "update-ref"]:
            return MagicMock(returncode=0, stdout="", stderr="")
        if args[:2] == ["git", "ls-tree"]:
            idx = args.index("--")
            requested = args[idx + 1 :]
            lines = [f"100644 blob fakeblobsha\t{p}\0" for p in requested]
            return MagicMock(returncode=0, stdout="".join(lines), stderr="")
        if args[:2] == ["git", "ls-files"]:
            idx = args.index("--")
            lines = [f"100644 fakeblobsha 0\t{p}\0" for p in args[idx + 1 :]]
            return MagicMock(returncode=0, stdout="".join(lines), stderr="")
        if args[:2] == ["git", "update-index"]:
            return MagicMock(returncode=0, stdout="", stderr="")
        raise AssertionError(f"未預期的 git 呼叫: {args}")

    return fake_run


class TestCommitFilesIsolated:
    def test_empty_paths_short_circuits(self):
        result = git_ops.commit_files_isolated([], "msg")
        assert result == {"status": "empty", "commit_sha": None, "error": None}

    def test_committed_returns_sha(self):
        calls = []
        with patch.object(
            git_ops, "_run_with_graceful_timeout", side_effect=_fake_run_factory(calls)
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["status"] == "committed"
        assert result["commit_sha"] == "new_commit_sha"
        assert result["error"] is None

    def test_add_scope_limited_to_given_paths(self):
        """git add 呼叫的參數僅含指定路徑，無 -A。"""
        calls = []
        with patch.object(
            git_ops, "_run_with_graceful_timeout", side_effect=_fake_run_factory(calls)
        ):
            git_ops.commit_files_isolated([_TARGET], "msg")
        add_calls = [c for c in calls if c[:2] == ["git", "add"]]
        assert len(add_calls) == 1
        assert add_calls[0] == ["git", "add", "--", _TARGET]
        assert "-A" not in add_calls[0]

    def test_never_invokes_bare_commit(self):
        """提交路徑不經過 `git commit`（改用 plumbing）。"""
        calls = []
        with patch.object(
            git_ops, "_run_with_graceful_timeout", side_effect=_fake_run_factory(calls)
        ):
            git_ops.commit_files_isolated([_TARGET], "msg")
        assert all(c[:2] != ["git", "commit"] for c in calls)
        assert any(c[:2] == ["git", "commit-tree"] for c in calls)
        assert any(c[:2] == ["git", "update-ref"] for c in calls)

    def test_uses_isolated_index_env(self):
        """read-tree/add/write-tree 呼叫時 env 帶 GIT_INDEX_FILE，且與
        呼叫端行程環境不同（隔離臨時檔）。"""
        seen_envs = []

        def fake_run(args, **kwargs):
            if args[:2] in (["git", "read-tree"], ["git", "add"], ["git", "write-tree"]):
                seen_envs.append(kwargs.get("env"))
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            git_ops.commit_files_isolated([_TARGET], "msg")
        assert seen_envs, "isolated-index 步驟未被呼叫"
        assert all(env is not None and "GIT_INDEX_FILE" in env for env in seen_envs)

    def test_empty_tree_short_circuits_no_commit(self):
        """write-tree 產出的 tree 與 HEAD 現有 tree 相同時，短路不提交。"""
        calls = []
        with patch.object(
            git_ops,
            "_run_with_graceful_timeout",
            side_effect=_fake_run_factory(calls, same_tree=True),
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result == {"status": "empty", "commit_sha": None, "error": None}
        assert all(c[:2] != ["git", "commit-tree"] for c in calls)

    def test_scope_self_check_rejects_unexpected_extra_file(self):
        """提交後 diff 範圍含指定範圍以外的檔案時放棄，不 update-ref。"""
        calls = []
        with patch.object(
            git_ops,
            "_run_with_graceful_timeout",
            side_effect=_fake_run_factory(calls, extra_changed=["lib/main.dart"]),
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["status"] == "failed"
        assert "提交範圍自我驗證失敗" in result["error"]
        assert all(c[:2] != ["git", "update-ref"] for c in calls)

    def test_scope_failure_carries_structured_kind(self):
        """範圍自我驗證失敗帶 failure_kind=self_verification。"""
        with patch.object(
            git_ops,
            "_run_with_graceful_timeout",
            side_effect=_fake_run_factory([], extra_changed=["lib/main.dart"]),
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["failure_kind"] == git_ops.FAILURE_SELF_VERIFICATION

    def test_classification_independent_of_error_wording(self):
        """E2：錯誤訊息字面被改掉後，分類仍讀結構化欄位而判為判準性。"""
        from ticket_system.commands import track_commit as tc

        with patch.object(
            git_ops,
            "_run_with_graceful_timeout",
            side_effect=_fake_run_factory([], extra_changed=["lib/main.dart"]),
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        result["error"] = "wording changed entirely"
        assert tc.classify_failure(result.get("failure_kind")) == tc.FAILURE_CRITERIA

    def test_non_scope_failure_kind_is_git_step(self):
        """非範圍、非 CAS 的失敗（如目錄路徑）歸 git_step，分類為環境性。"""
        from ticket_system.commands import track_commit as tc

        result = git_ops.commit_files_isolated([str(Path(__file__).parent)], "msg")
        assert result["status"] == "failed"
        assert result["failure_kind"] == git_ops.FAILURE_GIT_STEP
        assert tc.classify_failure(result["failure_kind"]) == tc.FAILURE_ENVIRONMENT

    def test_update_ref_cas_failure_returns_failed(self):
        """update-ref 帶舊值失敗（HEAD 於期間被並行移動）時回傳 failed，不覆蓋。"""
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[:2] == ["git", "update-ref"]:
                return MagicMock(returncode=1, stdout="", stderr="fatal: HEAD 已改變")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["status"] == "failed"

    def test_add_failure_aborts(self):
        def fake_run(args, **kwargs):
            if args[:2] == ["git", "rev-parse"] and args[2] == "--show-toplevel":
                return MagicMock(returncode=0, stdout=f"{_REPO_ROOT}\n", stderr="")
            if args[:2] == ["git", "rev-parse"] and args[2] == "HEAD":
                return MagicMock(returncode=0, stdout="old_head_sha\n", stderr="")
            if args[:2] == ["git", "read-tree"]:
                return MagicMock(returncode=0, stdout="", stderr="")
            if args[:2] == ["git", "add"]:
                return MagicMock(returncode=1, stdout="", stderr="add failed")
            if args[:2] == ["git", "ls-files"]:  # 提交前快照（唯讀）
                return MagicMock(returncode=0, stdout="", stderr="")
            raise AssertionError(f"未預期的 git 呼叫: {args}")

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["status"] == "failed"
        assert result["error"] == "add failed"

    def test_index_lock_retries_once(self):
        """rev-parse HEAD 遇 index.lock 時重試一次後成功。"""
        attempts = {"rev_parse_head": 0}

        def fake_run(args, **kwargs):
            if args[:2] == ["git", "rev-parse"] and args[2] == "HEAD":
                attempts["rev_parse_head"] += 1
                if attempts["rev_parse_head"] == 1:
                    return MagicMock(returncode=1, stdout="", stderr="fatal: index.lock")
                return MagicMock(returncode=0, stdout="old_head_sha\n", stderr="")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run), patch.object(
            git_ops.time, "sleep", return_value=None
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["status"] == "committed"
        assert attempts["rev_parse_head"] == 2

    def test_dedupes_paths_preserving_order(self):
        calls = []
        with patch.object(
            git_ops, "_run_with_graceful_timeout", side_effect=_fake_run_factory(calls)
        ):
            git_ops.commit_files_isolated([_TARGET, _TARGET], "msg")
        add_calls = [c for c in calls if c[:2] == ["git", "add"]]
        assert add_calls[0] == ["git", "add", "--", _TARGET]

    def test_syncs_shared_index_after_successful_commit(self):
        """update-ref 成功後，以新 HEAD tree 同步共用 index（無 GIT_INDEX_FILE env）。"""
        calls = []
        envs = {}

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[:2] == ["git", "ls-tree"] or args[:2] == ["git", "update-index"]:
                envs[tuple(args)] = kwargs.get("env")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")

        assert result["status"] == "committed"
        ls_tree_calls = [c for c in calls if c[:2] == ["git", "ls-tree"]]
        # 內容取自當下 HEAD；本次 tree 與 parent 僅用於判定共用 index 是否含他方 stage
        assert ["git", "ls-tree", "-z", "HEAD", "--", _TARGET] in ls_tree_calls
        assert ["git", "ls-tree", "-z", "tree_sha", "--", _TARGET] in ls_tree_calls
        index_info_calls = [
            c for c in calls if c[:2] == ["git", "update-index"] and "--index-info" in c
        ]
        assert index_info_calls == [["git", "update-index", "-z", "--index-info"]]
        # 共用 index 同步呼叫不帶 GIT_INDEX_FILE（env=None，行程預設環境）
        assert all(env is None for env in envs.values())

    def test_sync_failure_does_not_change_commit_result(self):
        """共用 index 同步失敗只 WARNING，commit 結果仍回報 committed。"""
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[:2] == ["git", "ls-tree"]:
                return MagicMock(returncode=1, stdout="", stderr="ls-tree failed")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")

        assert result["status"] == "committed"
        assert result["commit_sha"] == "new_commit_sha"
        assert all(c[:2] != ["git", "update-index"] for c in calls)

    def test_error_branches_never_touch_shared_index(self):
        """例外分支（add 失敗）於同步呼叫之前即回傳，共用 index 完全不被觸碰。"""

        def fake_run(args, **kwargs):
            if args[:2] == ["git", "rev-parse"] and args[2] == "--show-toplevel":
                return MagicMock(returncode=0, stdout=f"{_REPO_ROOT}\n", stderr="")
            if args[:2] == ["git", "rev-parse"] and args[2] == "HEAD":
                return MagicMock(returncode=0, stdout="old_head_sha\n", stderr="")
            if args[:2] == ["git", "read-tree"]:
                return MagicMock(returncode=0, stdout="", stderr="")
            if args[:2] == ["git", "add"]:
                return MagicMock(returncode=1, stdout="", stderr="add failed")
            if args[:2] == ["git", "ls-files"]:  # 提交前快照：唯讀，不寫共用 index
                return MagicMock(returncode=0, stdout="", stderr="")
            raise AssertionError(f"未預期的 git 呼叫: {args}")

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        assert result["status"] == "failed"
        # fake_run 對 ls-tree/update-index 會 raise AssertionError，
        # 測試通過即代表這些呼叫從未發生（共用 index 未被寫入）。

    def test_sync_force_removes_paths_missing_from_new_tree(self):
        """新 HEAD tree 中不存在的 path（如已刪除）以 --force-remove 同步。"""
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            # 刪除情境：parent 版本仍有此檔（共用 index entry 等於它），HEAD 與本次 tree 已無
            if args[:2] == ["git", "ls-tree"] and args[3] != "old_head_sha":
                return MagicMock(returncode=0, stdout="", stderr="")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")

        assert result["status"] == "committed"
        force_remove_calls = [
            c for c in calls if c[:2] == ["git", "update-index"] and "--force-remove" in c
        ]
        assert force_remove_calls == [
            ["git", "update-index", "--force-remove", "--", _TARGET]
        ]

    def test_absolute_path_input_commits_successfully(self):
        """絕對路徑輸入須正規化為 repo-relative 後成功提交（0.2.1-W3-920 回歸）。

        修正前：呼叫端（lifecycle.complete()）傳入絕對路徑，但 git diff
        --name-only 回傳 repo-relative 路徑，範圍自我驗證恆判定不符，
        commit 恆為 failed。
        """
        abs_target = os.path.join(_REPO_ROOT, _TARGET)
        calls = []
        with patch.object(
            git_ops, "_run_with_graceful_timeout", side_effect=_fake_run_factory(calls)
        ):
            result = git_ops.commit_files_isolated([abs_target], "msg")
        assert result["status"] == "committed"
        assert result["error"] is None
        add_calls = [c for c in calls if c[:2] == ["git", "add"]]
        assert add_calls[0] == ["git", "add", "--", _TARGET]


class TestRunGitTimeout:
    """迴歸釘子：git 命令原無 timeout 時，git hang（等認證 / index.lock）
    會無限等待（見本檔頭 module docstring 搬遷說明）。"""

    def test_run_git_passes_default_timeout_to_subprocess(self):
        with patch.object(git_ops, "_run_with_graceful_timeout") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
            git_ops._run_git(["git", "rev-parse", "HEAD"])
        _, kwargs = mock_run.call_args
        assert kwargs["timeout"] == git_ops._GIT_TIMEOUT

    def test_run_git_accepts_custom_timeout(self):
        with patch.object(git_ops, "_run_with_graceful_timeout") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
            git_ops._run_git(["git", "commit-tree", "abc"], timeout=30)
        _, kwargs = mock_run.call_args
        assert kwargs["timeout"] == 30


_HOLD_LOCK_SCRIPT = """
import os, signal, sys, time
lock = sys.argv[1]
open(lock, "w").close()
if sys.argv[2] == "clean":
    def _h(*_):
        os.remove(lock)
        sys.exit(143)
    signal.signal(signal.SIGTERM, _h)
else:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
time.sleep(60)
"""


class TestGracefulTimeout:
    """逾時先 SIGTERM、寬限後才 SIGKILL。以持鎖子程序代替 git，只在 tmp_path 操作。"""

    def _argv(self, tmp_path, mode):
        return ["python3", "-c", _HOLD_LOCK_SCRIPT, str(tmp_path / "index.lock"), mode]

    def test_sigterm_path_lock_removed(self, tmp_path):
        with pytest.raises(subprocess.TimeoutExpired):
            git_ops._run_with_graceful_timeout(self._argv(tmp_path, "clean"), 1, text=True)
        assert not (tmp_path / "index.lock").exists()

    def test_sigterm_ignored_killed_after_grace(self, tmp_path):
        start = time.monotonic()
        with pytest.raises(subprocess.TimeoutExpired):
            git_ops._run_with_graceful_timeout(
                self._argv(tmp_path, "ignore"), 1, grace=1, text=True
            )
        assert time.monotonic() - start < 10
        # 寬限後 SIGKILL：鎖檔殘留，證明走的是 kill 路徑而非 terminate
        assert (tmp_path / "index.lock").exists()

    def test_no_timeout_behavior_unchanged(self):
        ok, out, err = git_ops._run_git(["git", "--version"])
        assert ok and out.startswith("git version") and err == ""

    def test_run_git_timeout_return_unchanged(self, tmp_path):
        ok, out, err = git_ops._run_git(self._argv(tmp_path, "clean"), timeout=1)
        assert (ok, out) == (False, "")
        assert err.endswith("逾時")

    def test_stdin_input_passed(self):
        ok, out, _ = git_ops._run_git(["cat"], input_text="hello")
        assert ok and out == "hello"


class TestAutoCommitCompletionFilesWorktreeCwd:
    """0.2.1-W4-026：linked worktree cwd 下 complete 自動提交的真實 git 整合測試
    （見本檔頭 module docstring）。"""

    @pytest.fixture
    def main_repo_with_worktree(self, tmp_path: Path):
        """建立主倉庫（含已 commit 的票面 md）+ linked worktree，回傳
        (main_repo, worktree_dir, md_path)。md_path 恆位於主倉庫內，模擬
        get_ticket_state_root() 統一落地行為。"""
        main_repo = tmp_path / "main"
        main_repo.mkdir()
        _run_git(main_repo, "init")
        _run_git(main_repo, "config", "user.email", "test@test.com")
        _run_git(main_repo, "config", "user.name", "test")

        tickets_dir = main_repo / "tickets"
        tickets_dir.mkdir()
        md_path = tickets_dir / "0.0.0-W0-WT026.md"
        md_path.write_text("placeholder\n", encoding="utf-8")
        _run_git(main_repo, "add", "tickets/0.0.0-W0-WT026.md")
        _run_git(main_repo, "commit", "-m", "create ticket (placeholder)")

        worktree_dir = tmp_path / "worktree"
        result = _run_git(
            main_repo, "worktree", "add", "-b", "feat/w4-026-test", str(worktree_dir)
        )
        assert result.returncode == 0, f"worktree add 失敗: {result.stderr}"

        return main_repo, worktree_dir, md_path

    def test_committed_in_worktree_cwd_lands_on_main_repo_head(
        self, main_repo_with_worktree, monkeypatch
    ):
        """process cwd 為 linked worktree、傳入路徑為主倉庫票面 md 時，
        commit 仍須成功並落在主倉庫 HEAD（修復前：outside repository 失敗）。"""
        main_repo, worktree_dir, md_path = main_repo_with_worktree
        md_path.write_text("updated body\n", encoding="utf-8")

        main_head_before = _run_git(main_repo, "rev-parse", "HEAD").stdout.strip()
        worktree_head_before = _run_git(worktree_dir, "rev-parse", "HEAD").stdout.strip()
        assert main_head_before == worktree_head_before  # 建立當下同一 commit

        from ticket_system.commands import lifecycle

        monkeypatch.chdir(worktree_dir)
        lifecycle._auto_commit_completion_files(
            "0.0.0-W0-WT026", [str(md_path)]
        )

        main_head_after = _run_git(main_repo, "rev-parse", "HEAD").stdout.strip()
        assert main_head_after != main_head_before, (
            "隔離提交應在主倉庫（票面 md 實際所在的 repo）產生新 commit；"
            "未傳 cwd 時 git 以 process cwd（worktree）解析 repo 導致提交失敗"
        )

        worktree_head_after = _run_git(worktree_dir, "rev-parse", "HEAD").stdout.strip()
        assert worktree_head_after == worktree_head_before, (
            "worktree 自身分支的 HEAD 不應被此次提交推進——提交對象是主倉庫"
        )

        msg = _run_git(main_repo, "log", "-1", "--pretty=%s").stdout.strip()
        assert "0.0.0-W0-WT026" in msg

    def test_main_repo_cwd_scenario_unchanged(
        self, main_repo_with_worktree, monkeypatch
    ):
        """主倉庫 cwd 場景行為不變：process cwd 即主倉庫時提交仍成功
        （AC2 迴歸釘子，防止本票修復破壞既有非 worktree 路徑）。"""
        main_repo, _worktree_dir, md_path = main_repo_with_worktree
        md_path.write_text("updated body from main repo cwd\n", encoding="utf-8")

        main_head_before = _run_git(main_repo, "rev-parse", "HEAD").stdout.strip()

        from ticket_system.commands import lifecycle

        monkeypatch.chdir(main_repo)
        lifecycle._auto_commit_completion_files(
            "0.0.0-W0-WT026", [str(md_path)]
        )

        main_head_after = _run_git(main_repo, "rev-parse", "HEAD").stdout.strip()
        assert main_head_after != main_head_before


class TestRefLockRetryAndStaleDiagnosis:
    """0.1.0-W3-271：ref 鎖重試條件與鎖齡判讀。

    原缺陷兩段：(1) ``_run_git_with_lock_retry`` 只比對 ``index.lock`` 子字串，
    對 update-ref 撞鎖的錯誤文字（``cannot lock ref 'HEAD'`` +
    ``refs/heads/main.lock`` / ``HEAD.lock``）恆為 False，撞鎖瞬間即失敗且
    commit-tree SHA 遺失；(2) 修好重試後工具仍無鎖齡判讀，會對不會自行消失的
    崩潰殘骸無限重試。殘骸與活鎖的錯誤輸出完全同形，唯一可程式化的區別是鎖齡，
    故本類別的關鍵測項以持久殘骸鎖為輸入（``test_persistent_stale_lock_*``）
    ——只斷言「正常情況重試會成功」的測項在鎖齡判讀完全失效時照樣全綠。
    """

    _MAIN_LOCK_ERR = (
        "error: cannot lock ref 'HEAD': Unable to create "
        "'/repo/.git/refs/heads/main.lock': File exists."
    )
    _HEAD_LOCK_ERR = "fatal: Unable to create '/repo/.git/HEAD.lock': File exists."

    @pytest.mark.parametrize(
        "lock_err",
        [_MAIN_LOCK_ERR, _HEAD_LOCK_ERR],
        ids=["refs-heads-lock", "head-lock"],
    )
    def test_ref_lock_error_triggers_retry(self, lock_err):
        """AC1：refs/heads/*.lock 與 HEAD.lock 兩種錯誤文字皆觸發重試。"""
        attempts = {"update_ref": 0}

        def fake_run(args, **kwargs):
            if args[:2] == ["git", "update-ref"]:
                attempts["update_ref"] += 1
                if attempts["update_ref"] == 1:
                    return MagicMock(returncode=1, stdout="", stderr=lock_err)
                return MagicMock(returncode=0, stdout="", stderr="")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run), patch.object(
            git_ops.time, "sleep", return_value=None
        ):
            result = git_ops.commit_files_isolated([_TARGET], "msg")

        assert attempts["update_ref"] == 2, "ref 鎖錯誤未觸發重試（重試條件恆為 False）"
        assert result["status"] == "committed"

    def test_update_ref_failure_error_contains_commit_sha_and_residue_verdict(self):
        """AC2 + AC5：update-ref 最終失敗時錯誤含 commit-tree SHA 與鎖殘骸歸屬。"""

        def fake_run(args, **kwargs):
            if args[:2] == ["git", "update-ref"]:
                return MagicMock(returncode=1, stdout="", stderr="fatal: HEAD 已改變")
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")

        assert result["status"] == "failed"
        assert "new_commit_sha" in result["error"], "錯誤未帶已建立的 commit-tree SHA"
        assert "鎖殘骸" in result["error"], "錯誤未指出本次是否留下鎖殘骸"

    def test_update_ref_reports_residue_lock_created_by_this_call(self, tmp_path):
        """AC5：呼叫前不存在、失敗後存在的鎖判為本次留下，責任歸屬本執行者。"""
        git_dir = tmp_path / ".git"
        (git_dir / "refs" / "heads").mkdir(parents=True)
        residue = git_dir / "refs" / "heads" / "main.lock"

        def fake_run(args, **kwargs):
            if args[:2] == ["git", "rev-parse"] and args[2] == "--show-toplevel":
                return MagicMock(returncode=0, stdout=f"{tmp_path}\n", stderr="")
            if args[:2] == ["git", "update-ref"]:
                residue.write_bytes(b"a" * 41)  # 模擬 CAS 中途崩潰留下的半成品
                return MagicMock(returncode=1, stdout="", stderr="fatal: 中斷")
            return _fake_run_factory([], repo_root=str(tmp_path))(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([str(tmp_path / _TARGET)], "msg")

        assert result["status"] == "failed"
        assert "留下鎖殘骸" in result["error"]
        assert str(residue) in result["error"]
        assert "41 bytes" in result["error"], "殘骸診斷未含大小，無從溯源"

    def test_persistent_stale_lock_stops_retrying_with_diagnosis(self, tmp_path):
        """AC4 + AC6（已知該紅的輸入）：以持久殘骸鎖為輸入，工具須在有限次重試後
        放棄並輸出殘骸診斷（mtime／大小／內容），而非持續重試。

        鎖檔 mtime 推回遠早於閾值且全程不移除，模擬不會自行消失的崩潰殘骸。
        鎖齡判讀失效時本測項紅在 update_ref 次數上（工具持續重試），診斷失效時
        紅在 mtime／大小／內容三項斷言上。
        """
        git_dir = tmp_path / ".git"
        (git_dir / "refs" / "heads").mkdir(parents=True)
        stale_lock = git_dir / "refs" / "heads" / "main.lock"
        stale_lock.write_text("ref: crashed-cas-payload\n", encoding="utf-8")
        stale_mtime = time.time() - 3600
        os.utime(stale_lock, (stale_mtime, stale_mtime))

        lock_err = (
            f"error: cannot lock ref 'HEAD': Unable to create '{stale_lock}': File exists."
        )
        attempts = {"update_ref": 0}

        def fake_run(args, **kwargs):
            if args[:2] == ["git", "rev-parse"] and args[2] == "--show-toplevel":
                return MagicMock(returncode=0, stdout=f"{tmp_path}\n", stderr="")
            if args[:2] == ["git", "update-ref"]:
                attempts["update_ref"] += 1
                return MagicMock(returncode=1, stdout="", stderr=lock_err)
            return _fake_run_factory([], repo_root=str(tmp_path))(args, **kwargs)

        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run), patch.object(
            git_ops.time, "sleep", return_value=None
        ):
            result = git_ops.commit_files_isolated([str(tmp_path / _TARGET)], "msg")

        assert attempts["update_ref"] == 1, (
            f"殘骸鎖不會自行消失，工具須立即放棄而非重試（實得 {attempts['update_ref']} 次）"
        )
        assert result["status"] == "failed"
        error = result["error"]
        assert "殘骸診斷" in error
        assert str(stale_lock) in error
        assert "mtime" in error and "bytes" in error
        assert "crashed-cas-payload" in error, "診斷未含鎖內容，無法溯源為哪次崩潰的產物"
        assert stale_lock.exists(), "工具不得移除任何鎖，只該停止重試並診斷"

    def test_live_ref_lock_released_by_background_thread_then_succeeds(self, tmp_path):
        """AC3：真實 repo + 背景執行緒持有 refs/heads/<branch>.lock，鎖釋放後
        提交成功（活鎖與殘骸處置相反，本測項釘住活鎖側）。"""
        repo = tmp_path / "repo"
        repo.mkdir()
        _run_git(repo, "init")
        _run_git(repo, "config", "user.email", "test@test.com")
        _run_git(repo, "config", "user.name", "test")
        target = repo / "a.txt"
        target.write_text("v1\n", encoding="utf-8")
        _run_git(repo, "add", "a.txt")
        _run_git(repo, "commit", "-m", "init")

        branch = _run_git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
        lock_path = repo / ".git" / "refs" / "heads" / f"{branch}.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path.write_text("held by background thread\n", encoding="utf-8")

        released = threading.Event()

        def release_lock():
            time.sleep(0.3)
            lock_path.unlink()
            released.set()

        holder = threading.Thread(target=release_lock)
        holder.start()
        try:
            target.write_text("v2\n", encoding="utf-8")
            result = git_ops.commit_files_isolated(["a.txt"], "msg", cwd=str(repo))
        finally:
            holder.join()

        assert released.is_set()
        assert result["status"] == "committed", f"活鎖釋放後應重試成功：{result['error']}"
        assert _run_git(repo, "log", "-1", "--pretty=%s").stdout.strip() == "msg"


class TestSharedIndexSyncAfterCommit:
    """0.4.0-W1-067：提交後共用 index 同步不得留下過期 entry。

    路徑 B（同步順序顛倒）：兩次 CAS 提交同一檔案，較早提交的同步最後才執行，
    舊實作把「較舊 tree 的 blob」寫回，共用 index entry 比 HEAD 舊。
    路徑 A（同步遇鎖用盡）：重試用盡時舊實作只印無路徑的 WARNING。
    E1 對照：每個測項都有「無故障時 entry == HEAD」的對照，故障才是差異。
    """

    _REL = "ticket.md"

    @pytest.fixture
    def repo(self, tmp_path):
        _run_git(tmp_path, "init", "-q", "-b", "main")
        _run_git(tmp_path, "config", "user.email", "t@example.com")
        _run_git(tmp_path, "config", "user.name", "t")
        (tmp_path / self._REL).write_text("v1\n")
        _run_git(tmp_path, "add", self._REL)
        _run_git(tmp_path, "commit", "-q", "-m", "init")
        return tmp_path

    def _index_blob(self, repo: Path) -> str:
        return _run_git(repo, "rev-parse", f":{self._REL}").stdout.strip()

    def _head_blob(self, repo: Path) -> str:
        return _run_git(repo, "rev-parse", f"HEAD:{self._REL}").stdout.strip()

    def _commit_deferring_sync(self, repo: Path, content: str) -> dict:
        """提交但攔截同步呼叫，回傳其參數，供測試決定同步時序。"""
        (repo / self._REL).write_text(content)
        captured: dict = {}

        def capture(paths, tree_sha, cwd, *args, **kwargs):
            captured.update(paths=paths, tree_sha=tree_sha, cwd=cwd, args=args, kwargs=kwargs)

        with patch.object(git_ops, "_sync_shared_index_after_commit", side_effect=capture):
            result = git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        assert result["status"] == "committed"
        return captured

    def _run_deferred_sync(self, captured: dict) -> None:
        git_ops._sync_shared_index_after_commit(
            captured["paths"], captured["tree_sha"], captured["cwd"],
            *captured["args"], **captured["kwargs"],
        )

    def test_in_order_sync_matches_head_control(self, repo):
        """對照：同步順序正常時 entry == HEAD。"""
        first = self._commit_deferring_sync(repo, "v2\n")
        self._run_deferred_sync(first)
        assert self._index_blob(repo) == self._head_blob(repo)

    def test_reversed_sync_order_leaves_entry_equal_to_head(self, repo):
        """路徑 B：較早提交的同步最後才執行，entry 仍須等於 HEAD。"""
        first = self._commit_deferring_sync(repo, "v2\n")
        second = self._commit_deferring_sync(repo, "v3\n")
        self._run_deferred_sync(second)
        self._run_deferred_sync(first)  # 晚到的舊同步
        assert self._index_blob(repo) == self._head_blob(repo)

    def test_foreign_staged_content_is_not_overwritten(self, repo, capsys):
        """他方另外 stage 的內容（既非 parent 版也非本次 tree 版）不被覆寫，並印 WARNING。"""
        first = self._commit_deferring_sync(repo, "v2\n")
        (repo / self._REL).write_text("foreign\n")
        _run_git(repo, "add", self._REL)
        foreign_blob = self._index_blob(repo)
        self._run_deferred_sync(first)
        assert self._index_blob(repo) == foreign_blob
        err = capsys.readouterr().err
        assert "[WARNING]" in err and self._REL in err

    def test_final_sync_failure_warning_lists_path_and_remedy(self, repo, capsys):
        """路徑 A：update-index 遇鎖重試用盡，WARNING 列出路徑與補救指令。"""
        first = self._commit_deferring_sync(repo, "v2\n")
        real = git_ops._run_git

        def lock_on_update_index(args, *a, **kw):
            if args[:2] == ["git", "update-index"]:
                return False, "", "fatal: Unable to create '/r/.git/index.lock': File exists."
            return real(args, *a, **kw)

        with patch.object(git_ops, "_run_git", side_effect=lock_on_update_index), patch.object(
            git_ops.time, "sleep", return_value=None
        ), patch("ticket_system.lib.git_utils._sleep", return_value=None):
            self._run_deferred_sync(first)
        err = capsys.readouterr().err
        assert "[WARNING]" in err
        assert f"git restore --staged -- {self._REL}" in err

    def _lock_update_index_n_times(self, n: int):
        """前 n 次 update-index 回報 index.lock 撞鎖，其後走真實 git。"""
        real = git_ops._run_git
        state = {"left": n}

        def fake(args, *a, **kw):
            if args[:2] == ["git", "update-index"] and state["left"] > 0:
                state["left"] -= 1
                return False, "", "fatal: Unable to create '/r/.git/index.lock': File exists."
            return real(args, *a, **kw)

        return fake

    def test_transient_lock_on_sync_self_heals(self, repo):
        """E1：同步撞暫時性 index.lock，退避重試後 entry == HEAD（修正前停在舊雜湊）。"""
        first = self._commit_deferring_sync(repo, "v2\n")
        fake = self._lock_update_index_n_times(2)
        with patch.object(git_ops, "_run_git", side_effect=fake), patch(
            "ticket_system.lib.git_utils._sleep", return_value=None
        ):
            failed = git_ops._sync_shared_index_after_commit(
                first["paths"], first["tree_sha"], first["cwd"], *first["args"]
            )
        assert failed == []
        assert self._index_blob(repo) == self._head_blob(repo)

    def test_sync_survives_crlf_translation_of_stdin(self, repo):
        """Windows 的 text 模式把 stdin 的換行寫成 CRLF；同步後 entry 仍須等於 HEAD。"""
        real = git_ops._run_with_graceful_timeout

        def windows_text_mode(args, **kwargs):
            if kwargs.get("input"):
                kwargs["input"] = kwargs["input"].replace("\n", "\r\n")
            return real(args, **kwargs)

        (repo / self._REL).write_text("v2\n")
        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=windows_text_mode):
            result = git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        assert result["status"] == "committed"
        assert self._index_blob(repo) == self._head_blob(repo)
        assert _run_git(repo, "status", "--porcelain").stdout == ""

    @pytest.mark.parametrize("path, expect_ok", [("ok.md", True), (".git/x", False)])
    def test_ignored_path_is_reported_as_failure(self, repo, path, expect_ok):
        """git 略過路徑時 rc 仍為 0，只在 stderr 說明；合法路徑為對照。"""
        ok, _, err = git_ops._run_git(
            ["git", "update-index", "-z", "--index-info"], cwd=str(repo),
            input_text=f"100644 {self._head_blob(repo)} 0\t{path}\0",
        )
        assert ok is expect_ok
        assert err == ("" if expect_ok else "Ignoring path .git/x")

    def test_ignored_path_on_sync_warns_with_remedy(self, repo, capsys):
        """同步被 git 略過時走既有的失敗通道：結果列出路徑，stderr 有警告與補救指令。"""
        real = git_ops._run_with_graceful_timeout

        def ignoring(args, **kwargs):
            if "--index-info" in args:
                kwargs["input"] = kwargs["input"].replace(self._REL, ".git/x")
            return real(args, **kwargs)

        (repo / self._REL).write_text("v2\n")
        with patch.object(git_ops, "_run_with_graceful_timeout", side_effect=ignoring):
            result = git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        assert result["status"] == "committed"
        assert result["index_sync_failed"] == [self._REL]
        err = capsys.readouterr().err
        assert "Ignoring path" in err and f"git restore --staged -- {self._REL}" in err

    def test_exhausted_sync_reports_failed_paths_in_commit_result(self, repo, capsys):
        """預算耗盡：結果欄位 index_sync_failed 列出路徑，WARNING 附補救指令，entry 仍舊。"""
        (repo / self._REL).write_text("v2\n")
        fake = self._lock_update_index_n_times(10_000)
        with patch.object(git_ops, "_run_git", side_effect=fake), patch.object(
            git_ops.time, "sleep", return_value=None
        ), patch("ticket_system.lib.git_utils._sleep", return_value=None):
            result = git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        assert result["status"] == "committed"
        assert result["index_sync_failed"] == [self._REL]
        assert f"git restore --staged -- {self._REL}" in capsys.readouterr().err
        assert self._index_blob(repo) != self._head_blob(repo)

    def test_exhausted_sync_writes_log_with_path_and_remedy(self, repo, tmp_path_factory):
        """重試用盡：日誌檔（雙通道之二）含路徑與還原命令。"""
        log_root = tmp_path_factory.mktemp("synclog")
        (repo / self._REL).write_text("v2\n")
        fake = self._lock_update_index_n_times(10_000)
        with patch.object(git_ops, "_run_git", side_effect=fake), patch.object(
            git_ops, "hook_log_dir", side_effect=lambda name: str(log_root / name)
        ), patch.object(git_ops.time, "sleep", return_value=None), patch(
            "ticket_system.lib.git_utils._sleep", return_value=None
        ):
            git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        text = "".join(
            f.read_text(encoding="utf-8") for f in log_root.rglob("*.log") if "index-sync" in str(f)
        )
        assert self._REL in text
        assert f"git restore --staged -- {self._REL}" in text

    def test_no_lock_commit_writes_no_sync_failure_log(self, repo, tmp_path_factory):
        """對照：無鎖時不寫同步失敗日誌。"""
        log_root = tmp_path_factory.mktemp("synclog")
        (repo / self._REL).write_text("v2\n")
        with patch.object(git_ops, "hook_log_dir", side_effect=lambda name: str(log_root / name)):
            git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        assert not [f for f in log_root.rglob("*.log") if "index-sync" in str(f)]

    def test_no_lock_commit_result_has_empty_sync_failed(self, repo):
        """對照：無鎖時 entry == HEAD 且 index_sync_failed 為空。"""
        (repo / self._REL).write_text("v2\n")
        result = git_ops.commit_files_isolated([str(repo / self._REL)], "m", cwd=str(repo))
        assert result["index_sync_failed"] == []
        assert self._index_blob(repo) == self._head_blob(repo)

    def _three_commits(self, repo: Path):
        return [self._commit_deferring_sync(repo, c) for c in ("v2\n", "v3\n", "v4\n")]

    def test_frozen_own_stale_entry_recovers_on_next_sync(self, repo):
        """缺陷 1：第一次同步失敗（未執行）後 entry 停在 v1，第二次同步須寫成 HEAD。"""
        _first, second, _third = self._three_commits(repo)
        assert self._index_blob(repo) != self._head_blob(repo)
        self._run_deferred_sync(second)
        assert self._index_blob(repo) == self._head_blob(repo)

    def test_never_committed_blob_still_treated_as_foreign(self, repo, capsys):
        """E2 對照：entry 是從未提交過的 blob 時，即使有歷史比對仍不覆寫。"""
        _first, second, _third = self._three_commits(repo)
        (repo / self._REL).write_text("foreign\n")
        _run_git(repo, "add", self._REL)
        foreign_blob = self._index_blob(repo)
        self._run_deferred_sync(second)
        assert self._index_blob(repo) == foreign_blob
        assert "[WARNING]" in capsys.readouterr().err

    def test_history_lookback_is_bounded(self, repo, monkeypatch):
        """歷史比對有上限：己方舊版本超出回溯範圍即視為他方（保守不覆寫）。

        不帶提交前快照：快照比對（0.5.0-W1-553）會把凍結 entry 認作被取代的
        提交前狀態而同步，此處只驗歷史回溯本身的上限。
        """
        monkeypatch.setattr(git_ops, "_OWN_HISTORY_LOOKBACK", 1, raising=False)
        _first, second, _third = self._three_commits(repo)
        frozen = self._index_blob(repo)
        git_ops._sync_shared_index_after_commit(
            second["paths"], second["tree_sha"], second["cwd"], second["args"][0]
        )
        assert self._index_blob(repo) == frozen

    def test_update_index_never_killed_by_timeout_leaves_no_lock(self, repo, monkeypatch):
        """缺陷 2：持 index.lock 的 update-index 若被 timeout 殺掉會殘留鎖。

        以 _run_with_graceful_timeout 包裝模擬「持鎖耗時超過 _GIT_TIMEOUT」：有 timeout 時，
        依真實行為在鎖仍在時拋 TimeoutExpired（殘留鎖）；無 timeout 才正常釋放。
        update-index 無 hook 可掛，故以此模擬持鎖耗時。
        """
        first = self._commit_deferring_sync(repo, "v2\n")
        lock = repo / ".git" / "index.lock"
        real_run = git_ops._run_with_graceful_timeout

        def slow_run(args, *a, **kw):
            if list(args[:2]) == ["git", "update-index"]:
                lock.write_text("")
                timeout = kw.get("timeout")
                if timeout is not None:  # 持鎖耗時視為超過任何有限 timeout
                    raise subprocess.TimeoutExpired(args, timeout)
                lock.unlink()
            return real_run(args, *a, **kw)

        monkeypatch.setattr(git_ops, "_run_with_graceful_timeout", slow_run)
        self._run_deferred_sync(first)
        assert not lock.exists()
        assert self._index_blob(repo) == self._head_blob(repo)


class TestPreCommitOwnStagedEntry:
    """0.5.0-W1-553（tarrragon/claude#55）：提交前己方暫存的中途版本須同步。

    先 ``git add``（或 ``git mv``）再改檔，再以隔離索引提交：共用 index 停在中途
    版本，該 blob 從未進過 commit，舊判準將其視為他方 stage 而不同步，留下 MM。
    E2 正向對照：該同步的路徑（中途版本）須同步；他方在途的 stage
    （提交期間才 stage、本次提交未改動的路徑、append-only 路徑）須保留並印 WARNING。
    """

    @pytest.fixture
    def repo(self, tmp_path):
        _run_git(tmp_path, "init", "-q", "-b", "main")
        _run_git(tmp_path, "config", "user.email", "t@example.com")
        _run_git(tmp_path, "config", "user.name", "t")
        for name in ("a.md", "b.md", "log.txt"):
            (tmp_path / name).write_text("v1\n")
        _run_git(tmp_path, "add", "-A")
        _run_git(tmp_path, "commit", "-q", "-m", "init")
        return tmp_path

    @staticmethod
    def _porcelain(repo: Path, rel: str) -> str:
        return _run_git(repo, "status", "--porcelain", "--", rel).stdout.strip()

    @staticmethod
    def _index_blob(repo: Path, rel: str) -> str:
        return _run_git(repo, "rev-parse", f":{rel}").stdout.strip()

    @staticmethod
    def _stage(repo: Path, rel: str, content: str) -> str:
        (repo / rel).write_text(content)
        _run_git(repo, "add", rel)
        return _run_git(repo, "rev-parse", f":{rel}").stdout.strip()

    def test_add_then_edit_leaves_no_stale_entry(self, repo):
        """正向：先 add 中途版本再改檔，提交後共用 index 無過期 entry。"""
        self._stage(repo, "a.md", "mid\n")
        (repo / "a.md").write_text("final\n")
        result = git_ops.commit_files_isolated([str(repo / "a.md")], "m", cwd=str(repo))
        assert result["status"] == "committed"
        assert self._porcelain(repo, "a.md") == ""

    def test_mv_then_edit_leaves_no_stale_entry(self, repo):
        """正向：git mv 後改新檔，提交後新舊路徑皆無殘留。"""
        _run_git(repo, "mv", "a.md", "c.md")
        (repo / "c.md").write_text("v2\n")
        result = git_ops.commit_files_isolated(
            [str(repo / "a.md"), str(repo / "c.md")], "rename", cwd=str(repo)
        )
        assert result["status"] == "committed"
        assert _run_git(repo, "status", "--porcelain").stdout.strip() == ""

    def test_stage_during_commit_is_kept(self, repo, capsys):
        """他方：提交之後才出現的 stage（快照後變動）不被覆寫。"""
        self._stage(repo, "a.md", "mid\n")
        (repo / "a.md").write_text("final\n")
        captured: dict = {}

        def capture(paths, tree_sha, cwd, *args, **kwargs):
            captured.update(paths=paths, tree_sha=tree_sha, cwd=cwd, args=args, kwargs=kwargs)

        with patch.object(git_ops, "_sync_shared_index_after_commit", side_effect=capture):
            result = git_ops.commit_files_isolated([str(repo / "a.md")], "m", cwd=str(repo))
        assert result["status"] == "committed"
        foreign = self._stage(repo, "a.md", "foreign\n")
        git_ops._sync_shared_index_after_commit(
            captured["paths"], captured["tree_sha"], captured["cwd"],
            *captured["args"], **captured["kwargs"],
        )
        assert self._index_blob(repo, "a.md") == foreign
        err = capsys.readouterr().err
        assert "[WARNING]" in err and "a.md" in err

    def test_preexisting_stage_on_unchanged_path_is_kept(self, repo, capsys):
        """他方：路徑列在本次提交但內容未改動，提交前的 stage 不被覆寫。"""
        foreign = self._stage(repo, "b.md", "foreign\n")
        (repo / "b.md").write_text("v1\n")  # 工作區回到 HEAD 版，本次提交不改動 b.md
        (repo / "a.md").write_text("v2\n")
        result = git_ops.commit_files_isolated(
            [str(repo / "a.md"), str(repo / "b.md")], "m", cwd=str(repo)
        )
        assert result["status"] == "committed"
        assert self._index_blob(repo, "b.md") == foreign
        assert self._porcelain(repo, "a.md") == ""
        err = capsys.readouterr().err
        assert "[WARNING]" in err and "b.md" in err

    def test_preexisting_stage_on_appended_path_is_kept(self, repo, capsys):
        """他方：append-only 路徑只提交 HEAD + 本次行，提交前他方 stage 的行不被覆寫。"""
        foreign = self._stage(repo, "log.txt", "v1\nforeign\n")
        (repo / "a.md").write_text("v2\n")
        result = git_ops.commit_files_isolated(
            [str(repo / "a.md")], "m", cwd=str(repo),
            append_lines={str(repo / "log.txt"): "mine\n"},
        )
        assert result["status"] == "committed"
        assert self._index_blob(repo, "log.txt") == foreign
        assert "[WARNING]" in capsys.readouterr().err


class TestStageAppendedBlobProjection:
    """append-only 檔依工作區順序投影：HEAD 各行 + 本次各行，multiset 配對。"""

    @pytest.fixture
    def repo(self, tmp_path):
        _run_git(tmp_path, "init", "-q")
        _run_git(tmp_path, "config", "user.email", "t@example.com")
        _run_git(tmp_path, "config", "user.name", "t")
        (tmp_path / "log.txt").write_text("base\n", encoding="utf-8")
        (tmp_path / "wa.md").write_text("0\n", encoding="utf-8")
        (tmp_path / "wb.md").write_text("0\n", encoding="utf-8")
        _run_git(tmp_path, "add", "-A")
        _run_git(tmp_path, "commit", "-q", "-m", "init")
        return tmp_path

    @staticmethod
    def _append(repo, line):
        with open(repo / "log.txt", "a", encoding="utf-8") as fh:
            fh.write(line)

    @staticmethod
    def _commit(repo, writer, line):
        ticket = repo / f"w{writer.lower()}.md"
        ticket.write_text(ticket.read_text(encoding="utf-8") + "x\n", encoding="utf-8")
        result = git_ops.commit_files_isolated(
            [str(ticket)], f"commit {writer}", cwd=str(repo),
            append_lines={str(repo / "log.txt"): line},
        )
        assert result["status"] == "committed", result

    @staticmethod
    def _head_text(repo):
        return _run_git(repo, "show", "HEAD:log.txt").stdout

    @pytest.mark.parametrize("order", [
        ("aA", "aB", "cA", "cB"),
        ("aA", "aB", "cB", "cA"),
        ("aA", "cA", "aB", "cB"),
        ("aB", "aA", "cA", "cB"),
        ("aB", "aA", "cB", "cA"),
        ("aB", "cB", "aA", "cA"),
    ])
    def test_two_writers_interleaving_clean(self, repo, order):
        lines = {"A": "lineA\n", "B": "lineB\n"}
        for step in order:
            if step[0] == "a":
                self._append(repo, lines[step[1]])
            else:
                self._commit(repo, step[1], lines[step[1]])
        status = _run_git(repo, "status", "--porcelain", "--", "log.txt").stdout
        assert status.strip() == ""

    def test_uncommitted_foreign_line_in_middle_not_absorbed(self, repo):
        self._append(repo, "lineA\n")
        self._append(repo, "foreign\n")
        self._append(repo, "lineB\n")
        self._commit(repo, "A", "lineA\n")
        assert self._head_text(repo) == "base\nlineA\n"
        self._commit(repo, "B", "lineB\n")
        assert self._head_text(repo) == "base\nlineA\nlineB\n"

    def test_duplicate_lines_multiset(self, repo):
        for _ in range(3):
            self._append(repo, "dup\n")
        self._commit(repo, "A", "dup\n")
        assert self._head_text(repo) == "base\ndup\n"
        self._commit(repo, "B", "dup\n")
        assert self._head_text(repo) == "base\ndup\ndup\n"

    def test_missing_workfile_falls_back(self, repo):
        (repo / "log.txt").unlink()
        self._commit(repo, "A", "lineA\n")
        assert self._head_text(repo) == "base\nlineA\n"

    def test_non_superset_falls_back(self, repo):
        (repo / "log.txt").write_text("other\n", encoding="utf-8")
        self._commit(repo, "A", "lineA\n")
        assert self._head_text(repo) == "base\nlineA\n"


class TestAppendReplayFallback:
    """非超集時，呼叫端提供的重放方式在 HEAD 版本上插入（E5-D）。"""

    @pytest.fixture
    def repo(self, tmp_path):
        _run_git(tmp_path, "init", "-q")
        _run_git(tmp_path, "config", "user.email", "t@example.com")
        _run_git(tmp_path, "config", "user.name", "t")
        (tmp_path / "log.txt").write_text("h1\nh2\nfooter\n", encoding="utf-8")
        (tmp_path / "t.md").write_text("0\n", encoding="utf-8")
        _run_git(tmp_path, "add", "-A")
        _run_git(tmp_path, "commit", "-q", "-m", "init")
        return tmp_path

    @staticmethod
    def _insert_before_footer(base, text):
        lines = base.splitlines(keepends=True)
        return "".join(lines[:-1]) + text + lines[-1]

    @staticmethod
    def _commit(repo, value):
        (repo / "t.md").write_text("1\n", encoding="utf-8")
        result = git_ops.commit_files_isolated(
            [str(repo / "t.md")], "c", cwd=str(repo),
            append_lines={str(repo / "log.txt"): value},
        )
        assert result["status"] == "committed", result

    @staticmethod
    def _head(repo):
        return _run_git(repo, "show", "HEAD:log.txt").stdout

    def test_non_superset_replays_on_head(self, repo):
        (repo / "log.txt").write_text("H1\nh2\nfooter\nnew\n", encoding="utf-8")
        self._commit(repo, git_ops.AppendSpec("new\n", self._insert_before_footer))
        assert self._head(repo) == "h1\nh2\nnew\nfooter\n"

    def test_non_superset_without_replay_keeps_tail_fallback(self, repo):
        (repo / "log.txt").write_text("H1\nh2\nfooter\nnew\n", encoding="utf-8")
        self._commit(repo, "new\n")
        assert self._head(repo) == "h1\nh2\nfooter\nnew\n"

    def test_superset_ignores_replay_and_drops_foreign(self, repo):
        (repo / "log.txt").write_text(
            "h1\nh2\nnew\nfooter\nforeign\n", encoding="utf-8")
        self._commit(repo, git_ops.AppendSpec("new\n", self._insert_before_footer))
        assert self._head(repo) == "h1\nh2\nnew\nfooter\n"

    def test_non_superset_foreign_edit_not_absorbed(self, repo):
        (repo / "log.txt").write_text("H1\nh2\nfooter\nforeign\n", encoding="utf-8")
        self._commit(repo, git_ops.AppendSpec("new\n", self._insert_before_footer))
        head = self._head(repo)
        assert "H1" not in head and "foreign" not in head


_BODY = "".join(f"line {i} of the shared body\n" for i in range(30))


class TestScopeCheckRenameAndDirectory:
    """範圍自檢不受 diff.renames 影響；目錄路徑明確拒絕。"""

    @pytest.fixture
    def repo(self, tmp_path):
        _run_git(tmp_path, "init", "-q")
        _run_git(tmp_path, "config", "user.email", "t@example.com")
        _run_git(tmp_path, "config", "user.name", "t")
        _run_git(tmp_path, "config", "diff.renames", "true")
        (tmp_path / "old.md").write_text(_BODY, encoding="utf-8")
        (tmp_path / "other.md").write_text("other\n", encoding="utf-8")
        (tmp_path / "d1").mkdir()
        (tmp_path / "d1" / "f.md").write_text(_BODY + "d1\n", encoding="utf-8")
        _run_git(tmp_path, "add", "-A")
        _run_git(tmp_path, "commit", "-q", "-m", "init")
        return tmp_path

    @staticmethod
    def _porcelain(repo):
        return _run_git(repo, "status", "--porcelain").stdout

    def test_delete_old_add_new(self, repo):
        (repo / "old.md").rename(repo / "new.md")
        r = git_ops.commit_files_isolated(["new.md", "old.md"], "mv", cwd=str(repo))
        assert r["status"] == "committed", r
        assert self._porcelain(repo) == ""

    def test_rename_with_edit_plus_other_file(self, repo):
        (repo / "old.md").rename(repo / "new.md")
        with open(repo / "new.md", "a", encoding="utf-8") as fh:
            fh.write("extra\n")
        (repo / "other.md").write_text("other2\n", encoding="utf-8")
        r = git_ops.commit_files_isolated(
            ["new.md", "old.md", "other.md"], "mv", cwd=str(repo))
        assert r["status"] == "committed", r
        assert self._porcelain(repo) == ""

    def test_cross_directory_per_file(self, repo):
        (repo / "d2").mkdir()
        (repo / "d1" / "f.md").rename(repo / "d2" / "f.md")
        r = git_ops.commit_files_isolated(
            ["d2/f.md", "d1/f.md"], "mv", cwd=str(repo))
        assert r["status"] == "committed", r
        assert self._porcelain(repo) == ""

    def test_out_of_scope_change_still_fails_without_update_ref(self, repo):
        head = _run_git(repo, "rev-parse", "HEAD").stdout
        (repo / "other.md").write_text("changed\n", encoding="utf-8")
        real_stage = git_ops._run_git_with_lock_retry

        def sneaky(args, **kw):
            if args[:2] == ["git", "write-tree"]:
                real_stage(["git", "add", "--", "other.md"], **kw)
            return real_stage(args, **kw)

        (repo / "old.md").write_text(_BODY + "x\n", encoding="utf-8")
        with patch.object(git_ops, "_run_git_with_lock_retry", sneaky):
            r = git_ops.commit_files_isolated(["old.md"], "x", cwd=str(repo))
        assert r["status"] == "failed", r
        assert _run_git(repo, "rev-parse", "HEAD").stdout == head

    def test_directory_path_rejected_with_reason(self, repo):
        (repo / "d1" / "f.md").write_text("changed\n", encoding="utf-8")
        head = _run_git(repo, "rev-parse", "HEAD").stdout
        r = git_ops.commit_files_isolated(["d1"], "dir", cwd=str(repo))
        assert r["status"] == "failed", r
        assert "目錄" in r["error"]
        assert _run_git(repo, "rev-parse", "HEAD").stdout == head


# ---------------------------------------------------------------------------
# reference-transaction 預驗證（GUARD_PREVALIDATED）
# ---------------------------------------------------------------------------

import importlib.util
import sys

_CLAUDE_DIR = Path(__file__).resolve().parents[4]
_NEW = "a" * 40
_OLD = "b" * 40
_BRANCH_REF = "refs/heads/feat/x"


@pytest.fixture(autouse=True)
def _no_prevalidate_in_mock_tests(request, monkeypatch):
    """既有的 mock/真實 git 測試不涉及預驗證；以 TestPrevalidate 為前綴的類別才啟用。"""
    cls = request.node.cls
    if cls is not None and cls.__name__.startswith("TestPrevalidate"):
        return
    monkeypatch.setattr(git_ops, "_prevalidate_guard_env", lambda *a, **k: None, raising=False)


class TestPrevalidateGuardEnv:
    """_prevalidate_guard_env 的每個命中條件，各有一個不符即回 None 的對照。"""

    @pytest.fixture()
    def stub(self, monkeypatch, tmp_path):
        root = tmp_path / "repo"
        guard = root / ".claude" / "hooks" / "git-ref-transaction-content-guard.py"
        guard.parent.mkdir(parents=True)
        guard.write_text("", encoding="utf-8")
        state = {"git": {}, "guard": (0, "PREVALIDATE_CLEAN\n", ""), "guard_calls": [], "git_calls": []}

        def fake_git(args, cwd=None, **kw):
            state["git_calls"].append((args, cwd))
            if args[:3] == ["git", "symbolic-ref", "-q"]:
                return state["git"].get("sym", (True, _BRANCH_REF + "\n", ""))
            if args[:2] == ["git", "rev-parse"] and "MERGE_HEAD" in args:
                return state["git"].get("merge", (False, "", ""))
            if args[:3] == ["git", "diff", "--raw"]:
                return state["git"].get("diff", (False, "", ""))
            if args[:3] == ["git", "log", "-1"]:
                return state["git"].get("log", (True, "msg\n", ""))
            raise AssertionError(f"未預期的 git 呼叫 {args}")

        def fake_guard(repo_root, stdin_text):
            state["guard_calls"].append((repo_root, stdin_text))
            result = state["guard"]
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(git_ops, "_run_git", fake_git)
        monkeypatch.setattr(git_ops, "_run_guard_prevalidate", fake_guard, raising=False)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/somewhere/else")
        state["root"] = str(root)
        return state

    def _call(self, stub):
        return git_ops._prevalidate_guard_env(stub["root"], _NEW, _OLD)

    def test_clean_returns_new_old_ref(self, stub):
        assert self._call(stub) == f"{_NEW}:{_OLD}:{_BRANCH_REF}"
        assert stub["guard_calls"] == [(stub["root"], f"{_OLD} {_NEW} {_BRANCH_REF}\n")]

    def test_branch_resolved_in_given_root_not_env_project_dir(self, stub):
        self._call(stub)
        assert all(cwd == stub["root"] for _args, cwd in stub["git_calls"])

    def test_guard_block_exit_code_returns_none_silently(self, stub, capsys):
        stub["guard"] = (87, "", "deny 訊息")
        assert self._call(stub) is None
        assert capsys.readouterr().err == ""

    def test_warn_without_clean_token_returns_none(self, stub):
        stub["guard"] = (0, "", "[git-ref-transaction-content-guard] 提醒：WARN")
        assert self._call(stub) is None

    def test_merge_head_returns_none_without_running_guard(self, stub):
        stub["git"]["merge"] = (True, "abc\n", "")
        assert self._call(stub) is None
        assert stub["guard_calls"] == []

    def test_detached_head_returns_none(self, stub):
        stub["git"]["sym"] = (False, "", "fatal: ref HEAD is not a symbolic ref")
        assert self._call(stub) is None
        assert stub["guard_calls"] == []

    def test_non_heads_symbolic_ref_returns_none(self, stub):
        stub["git"]["sym"] = (True, "refs/remotes/origin/x\n", "")
        assert self._call(stub) is None
        assert stub["guard_calls"] == []

    def test_missing_guard_script_returns_none(self, stub):
        Path(stub["root"], ".claude/hooks/git-ref-transaction-content-guard.py").unlink()
        assert self._call(stub) is None
        assert stub["guard_calls"] == []

    @pytest.mark.parametrize("bad", [(1, "", "uv 解析失敗"), (127, "", "not found"),
                                     (0, "", "[x] 內部錯誤（已放行，未阻擋本次 ref 寫入）：boom"),
                                     OSError("uv 不存在"), subprocess.TimeoutExpired("uv", 1)])
    def test_load_failure_is_visible_on_stderr_and_log_and_returns_none(self, stub, capsys, bad, monkeypatch):
        # 預驗證日誌經 hook_logging 取目錄（conftest 已設 HOOK_TEST_ISOLATION=1，採 CLAUDE_PROJECT_DIR）
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", stub["root"])
        stub["guard"] = bad
        assert self._call(stub) is None
        assert "[WARNING]" in capsys.readouterr().err
        logs = list(Path(stub["root"], ".claude", "hook-logs", "git-ops-prevalidate").glob("*.log"))
        assert logs and logs[0].read_text(encoding="utf-8").strip()


    _TICKET_DIFF = (
        ":100644 100644 " + "1" * 40 + " " + "2" * 40 + " M\0"
        "docs/work-logs/v0/tickets/票.md\0"
    )

    def _call_twice(self, stub):
        self._call(stub)
        self._call(stub)
        return len(stub["guard_calls"])

    def test_control_ticket_only_diff_reuses_clean_result(self, stub):
        stub["git"]["diff"] = (True, self._TICKET_DIFF, "")
        assert self._call_twice(stub) == 1

    @pytest.mark.parametrize("diff", [
        (True, "", ""),                     # 新舊 tree 相同
        (True, "garbage\0", ""),            # 解析不出路徑
        (False, "", "fatal: bad object"),   # 結束碼非 0
    ])
    def test_unusable_diff_produces_no_key(self, stub, diff):
        stub["git"]["diff"] = diff
        assert self._call_twice(stub) == 2

    def test_unreadable_message_produces_no_key(self, stub):
        stub["git"]["diff"] = (True, self._TICKET_DIFF, "")
        stub["git"]["log"] = (False, "", "fatal")
        assert self._call_twice(stub) == 2


class TestPrevalidateReusePaths:
    """沿用範圍須與合併閘門的放行路徑一致。"""

    @pytest.mark.parametrize("path", [
        "docs/work-logs/v3/v3.11/v3.11.0/tickets/a.md",
        "docs/work-logs/tickets/a.md",
        "docs/work-logs/v3/v3.11.0-main.md",
        "docs/work-logs/v1-main.md",
        "docs/work-logs/topic-assignments.txt",
        "docs/work-logs/v3/tickets/sub/a.md",
        "docs/work-logs/v3/tickets/a.txt",
        "docs/work-logs/v3/notes.md",
        "docs/work-logs/v3/topic-assignments.txt",
        "docs/changelog.d/a.md",
        "src/x.py",
        "x/docs/work-logs/tickets/a.md",
    ])
    def test_matches_merge_gate_exempt_paths(self, path, monkeypatch):
        scripts = _CLAUDE_DIR / "skills" / "worktree" / "scripts"
        monkeypatch.syspath_prepend(str(scripts))
        spec = importlib.util.spec_from_file_location("_merge_gate_w1007", scripts / "merge_gate.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
        assert bool(git_ops._PREVALIDATE_REUSE_RE.match(path)) == module.is_reuse_exempt(path)


class TestPrevalidateEnvPropagation:
    """env 只隨該次 update-ref 傳遞，不殘留於其他 git 呼叫與行程環境。"""

    def _run(self, prevalidated):
        envs = []

        def fake_run(args, **kwargs):
            envs.append((args[:2], kwargs.get("env")))
            return _fake_run_factory([])(args, **kwargs)

        with patch.object(git_ops, "_prevalidate_guard_env", return_value=prevalidated), \
                patch.object(git_ops, "_run_with_graceful_timeout", side_effect=fake_run):
            result = git_ops.commit_files_isolated([_TARGET], "msg")
        return result, envs

    def test_env_set_only_on_update_ref(self):
        result, envs = self._run(f"{_NEW}:{_OLD}:{_BRANCH_REF}")
        assert result["status"] == "committed"
        with_key = [a for a, e in envs if e and "GUARD_PREVALIDATED" in e]
        assert with_key == [["git", "update-ref"]]
        update_env = [e for a, e in envs if a == ["git", "update-ref"]][0]
        assert update_env["GUARD_PREVALIDATED"] == f"{_NEW}:{_OLD}:{_BRANCH_REF}"
        assert "GUARD_PREVALIDATED" not in os.environ

    def test_no_env_when_prevalidation_declines(self):
        result, envs = self._run(None)
        assert result["status"] == "committed"
        assert not [a for a, e in envs if e and "GUARD_PREVALIDATED" in e]


@pytest.fixture()
def guard_world(tmp_path, monkeypatch):
    """真實 git 倉庫 + 真實 shim + 真實 guard（假 uv 記錄每次呼叫後轉交 python 執行）。"""
    spec = importlib.util.spec_from_file_location(
        "installer", _CLAUDE_DIR / "hooks" / "git-ref-transaction-guard-install-hook.py")
    installer = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(_CLAUDE_DIR / "hooks"))
    sys.path.insert(0, str(_CLAUDE_DIR))
    spec.loader.exec_module(installer)

    log = tmp_path / "uv.log"
    fakebin = tmp_path / "bin"
    fakebin.mkdir()
    uv = fakebin / "uv"
    uv.write_text(
        f'#!/bin/sh\necho "pv=${{GIT_REF_GUARD_PREVALIDATE_ONLY:-0}}" >> {log}\n'
        f'shift 2\nexec {sys.executable} "$@"\n', encoding="utf-8")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fakebin}:{os.environ['PATH']}")
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(k, "t")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "t@t")

    def link_claude(path):
        """建立測試倉庫的 .claude：逐項連結真實資產，但不連結 hook-logs。

        整個目錄做 symlink 會使 guard 的日誌根解析穿過連結寫進真實 hook-logs。
        """
        claude = path / ".claude"
        claude.mkdir()
        for entry in _CLAUDE_DIR.iterdir():
            if entry.name != "hook-logs":
                (claude / entry.name).symlink_to(entry)

    def make_repo(path):
        path.mkdir()
        _run_git(path, "init", "-q", "-b", "main")
        (path / "README.md").write_text("base\n", encoding="utf-8")
        _run_git(path, "add", "README.md")
        _run_git(path, "commit", "-qm", "base")
        link_claude(path)
        return path

    class World:
        pass

    w = World()
    w.log, w.make_repo, w.installer = log, make_repo, installer
    w.link_claude = link_claude
    w.tmp = tmp_path

    def install(repo):
        hooks = repo / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        shim = hooks / "reference-transaction"
        shim.write_text(installer._shim_body(), encoding="utf-8")
        shim.chmod(0o755)

    w.install = install
    w.calls = lambda: log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return w


class TestPrevalidateEndToEnd:
    def test_clean_commit_runs_python_only_in_prevalidation_not_under_lock(self, guard_world):
        repo = guard_world.make_repo(guard_world.tmp / "r1")
        _run_git(repo, "checkout", "-q", "-b", "feat/x")
        guard_world.install(repo)
        (repo / "docs").mkdir()
        (repo / "docs" / "n.md").write_text("clean\n", encoding="utf-8")
        r = git_ops.commit_files_isolated(["docs/n.md"], "c", cwd=str(repo))
        assert r["status"] == "committed", r
        assert guard_world.calls() == ["pv=1"]

    def test_shim_hits_on_branch_plus_head_stdin_regardless_of_git_version(self, guard_world):
        """直接餵兩行 stdin（分支 + HEAD，git 2.39 形態）：命中不啟動 python；
        多一個非 HEAD ref 則不命中（對照）。"""
        repo = guard_world.make_repo(guard_world.tmp / "r0")
        guard_world.install(repo)
        shim = repo / ".git" / "hooks" / "reference-transaction"
        old = _run_git(repo, "rev-parse", "HEAD").stdout.strip()
        new = "b" * 40
        env = dict(os.environ, GUARD_PREVALIDATED=f"{new}:{old}:refs/heads/main")
        guard_world.log.write_text("", encoding="utf-8")
        two = f"{old} {new} refs/heads/main\n{old} {new} HEAD\n"
        r = subprocess.run([str(shim), "prepared"], cwd=str(repo), env=env,
                           input=two, capture_output=True, text=True)
        assert r.returncode == 0
        assert guard_world.calls() == []
        extra = two + f"{old} {new} refs/heads/other\n"
        subprocess.run([str(shim), "prepared"], cwd=str(repo), env=env,
                       input=extra, capture_output=True, text=True)
        assert guard_world.calls() == ["pv=0"]

    def test_violation_on_protected_branch_not_prevalidated_and_blocked_by_hook(self, guard_world):
        repo = guard_world.make_repo(guard_world.tmp / "r2")
        guard_world.install(repo)
        (repo / "src").mkdir()
        (repo / "src" / "v.txt").write_text("違規\n", encoding="utf-8")
        head = _run_git(repo, "rev-parse", "HEAD").stdout
        r = git_ops.commit_files_isolated(["src/v.txt"], "v", cwd=str(repo))
        assert r["status"] == "failed", r
        assert "branch-verify" in r["error"]
        assert r["failure_kind"] == git_ops.FAILURE_HOOK_REJECTED
        assert "手動完成 CAS" not in r["error"]
        assert guard_world.calls() == ["pv=1", "pv=0"]
        assert _run_git(repo, "rev-parse", "HEAD").stdout == head

    def test_worktree_protected_branch_violation_blocked_despite_env_project_dir(
            self, guard_world, monkeypatch):
        primary = guard_world.make_repo(guard_world.tmp / "r3")
        _run_git(primary, "checkout", "-q", "-b", "feat/y")
        guard_world.install(primary)
        wt = guard_world.tmp / "wt"
        _run_git(primary, "worktree", "add", "-q", str(wt), "main")
        guard_world.link_claude(wt)
        (wt / "src").mkdir()
        (wt / "src" / "v.txt").write_text("違規\n", encoding="utf-8")
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(primary))
        guard_world.log.write_text("", encoding="utf-8")  # 清掉 worktree add 的 hook 觸發
        head = _run_git(wt, "rev-parse", "HEAD").stdout
        r = git_ops.commit_files_isolated(["src/v.txt"], "v", cwd=str(wt))
        assert r["status"] == "failed", r
        assert "branch-verify" in r["error"]
        assert r["failure_kind"] == git_ops.FAILURE_HOOK_REJECTED
        assert "手動完成 CAS" not in r["error"]
        assert guard_world.calls() == ["pv=1", "pv=0"]
        assert _run_git(wt, "rev-parse", "HEAD").stdout == head

    def test_guard_logs_stay_inside_tmp_repo(self, guard_world, monkeypatch):
        """guard 被阻擋時的日誌必須落在測試倉庫內（正向斷言，只讀測試自己的 tmp 樹）。

        不讀真實 hook-logs：其他 session 的並行寫入會使整體快照翻轉。判定依據是
        本測試倉庫下的日誌「實體位置」在 tmp 內（resolve 後穿過連結即落在 tmp 外），
        且內容帶有本測試獨有的 tmp 路徑特徵。
        """
        primary = guard_world.make_repo(guard_world.tmp / "r4")
        _run_git(primary, "checkout", "-q", "-b", "feat/z")
        guard_world.install(primary)
        wt = guard_world.tmp / "wt4"
        _run_git(primary, "worktree", "add", "-q", str(wt), "main")
        guard_world.link_claude(wt)
        (wt / "src").mkdir()
        (wt / "src" / "v.txt").write_text("違規\n", encoding="utf-8")
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(primary))
        r = git_ops.commit_files_isolated(["src/v.txt"], "v", cwd=str(wt))
        assert r["status"] == "failed", r
        tmp_root = guard_world.tmp.resolve()
        guard_logs = list((primary / ".claude" / "hook-logs").rglob("*.log"))
        inside = [p for p in guard_logs if p.resolve().is_relative_to(tmp_root)]
        assert guard_logs and inside == guard_logs, \
            f"guard 日誌應全部實體落在測試倉庫內，實際位置：{[str(p.resolve()) for p in guard_logs]}"
        assert any("被阻擋" in p.read_text(encoding="utf-8") for p in inside), \
            "測試倉庫內應有本次阻擋的日誌紀錄，否則隔離對照無鑑別力"


class TestLibDelegation:
    """_run_with_graceful_timeout 委派 lib 單一實作；lib 不可得時降級備援並寫 stderr。"""

    def test_delegates_to_lib_when_available(self):
        lib = MagicMock()
        with patch("ticket_system.lib.claude_lib_loader.load_claude_lib", return_value=lib):
            git_ops._run_with_graceful_timeout(["git", "--version"], 5, text=True)
        lib.run_with_graceful_timeout.assert_called_once_with(["git", "--version"], 5, None, text=True)

    def test_falls_back_with_stderr_when_lib_missing(self, capsys):
        with patch("ticket_system.lib.claude_lib_loader.load_claude_lib", return_value=None):
            result = git_ops._run_with_graceful_timeout(["echo", "ok"], 5, text=True)
        assert result.stdout == "ok\n"
        assert "降級" in capsys.readouterr().err

    def test_falls_back_when_lib_load_raises(self, capsys):
        with patch("ticket_system.lib.claude_lib_loader.load_claude_lib", side_effect=ImportError("x")):
            result = git_ops._run_with_graceful_timeout(["echo", "ok"], 5, text=True)
        assert result.stdout == "ok\n"
        assert "降級" in capsys.readouterr().err

    def test_loader_module_unimportable_falls_back_with_single_stderr(self, capsys):
        with patch.dict(sys.modules, {"ticket_system.lib.claude_lib_loader": None}):
            result = git_ops._run_with_graceful_timeout(["echo", "ok"], 5, text=True)
        assert result.stdout == "ok\n"
        err = capsys.readouterr().err
        assert err.count("降級") == 1
