"""
測試 worktree cleanup 子命令

涵蓋 10 個場景，包括三層閘門、掃描模式、邊界條件。
"""

import json
import pytest
import sys
from pathlib import Path

# 加入模組路徑
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from cleanup_command import (
    cmd_cleanup,
    _cleanup_check_level1,
    _cleanup_check_level2,
    _cleanup_check_level3,
)
from messages import CleanupMessages


class TestCleanupSuccess:
    """cleanup 成功場景"""

    def test_cleanup_exact_success_all_gates_pass(self, monkeypatch, capsys):
        """場景 9: cleanup — 精確清理成功（正常流程）

        三層閘門全通過、git 命令成功，應輸出清理完成訊息，exit code 為 0。
        """
        def mock_get_uncommitted(path):
            return 0

        def mock_is_pushed(branch):
            return True

        def mock_is_merged(branch, base="main"):
            return True

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W9-001 (branch refs/heads/feat/0.1.1-W9-001)")
            elif "worktree" in args and "remove" in args:
                return (True, "")
            elif "branch" in args and "-d" in args:
                return (True, "")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W9-001", "branch": "feat/0.1.1-W9-001"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", mock_is_merged)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-001")

        assert exit_code == 0
        captured = capsys.readouterr()
        assert "清理完成" in captured.out


class TestCleanupLevel1:
    """cleanup Level 1 閘門測試"""

    def test_cleanup_level1_rejected_without_force(self, monkeypatch, capsys):
        """場景 10: cleanup — Level 1 拒絕（無 --force）

        有未 commit 變更時，應拒絕，exit code 為 1。
        """
        def mock_get_uncommitted(path):
            return 3

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W10-001.1 (branch refs/heads/feat/0.1.1-W10-001.1)")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W10-001.1", "branch": "feat/0.1.1-W10-001.1"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W10-001.1", force=False)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "拒絕" in captured.out
        assert "3" in captured.out

    def test_cleanup_level1_rejected_with_force(self, monkeypatch, capsys):
        """場景 10b: cleanup — Level 1 拒絕（加 --force 仍無效）

        即使加 --force，Level 1 永不可繞過，exit code 為 1。
        """
        def mock_get_uncommitted(path):
            return 3

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W10-001.1 (branch refs/heads/feat/0.1.1-W10-001.1)")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W10-001.1", "branch": "feat/0.1.1-W10-001.1"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W10-001.1", force=True)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "拒絕" in captured.out


class TestCleanupLevel2:
    """cleanup Level 2 閘門測試"""

    def test_cleanup_level2_warning_not_pushed_without_force(self, monkeypatch, capsys):
        """場景 11: cleanup — Level 2 警告，無 --force

        未 push 也未併入本機 base 時，應警告並拒絕，exit code 為 1。
        （3.1.0-W1-050 起已併入 base 視為已保存；本場景須明示未併入）
        """
        def mock_get_uncommitted(path):
            return 0

        def mock_is_pushed(branch):
            return False

        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", lambda b, base="main": False)

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W9-002 (branch refs/heads/feat/0.1.1-W9-002)")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W9-002", "branch": "feat/0.1.1-W9-002"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-002", force=False)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "警告" in captured.out

    def test_cleanup_level2_warning_with_force_proceed(self, monkeypatch, capsys):
        """場景 12: cleanup — Level 2 警告，加 --force

        加 --force 後應略過警告並執行清理，exit code 為 0。
        """
        def mock_get_uncommitted(path):
            return 0

        def mock_is_pushed(branch):
            return False

        def mock_is_merged(branch, base="main"):
            return True

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W9-002 (branch refs/heads/feat/0.1.1-W9-002)")
            elif "worktree" in args and "remove" in args:
                return (True, "")
            elif "branch" in args and "-d" in args:
                return (True, "")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W9-002", "branch": "feat/0.1.1-W9-002"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", mock_is_merged)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-002", force=True)

        assert exit_code == 0
        captured = capsys.readouterr()
        assert "清理完成" in captured.out


class TestCleanupLevel3:
    """cleanup Level 3 閘門測試"""

    def test_cleanup_level3_warning_not_merged_without_force(self, monkeypatch, capsys):
        """場景 13: cleanup — Level 3 警告，無 --force

        未合併時，應警告並拒絕，exit code 為 1。
        """
        def mock_get_uncommitted(path):
            return 0

        def mock_is_pushed(branch):
            return True

        def mock_is_merged(branch, base="main"):
            return False

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W9-002 (branch refs/heads/feat/0.1.1-W9-002)")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W9-002", "branch": "feat/0.1.1-W9-002"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", mock_is_merged)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-002", force=False)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "警告" in captured.out

    def test_cleanup_level3_warning_with_force_proceed(self, monkeypatch, capsys):
        """場景 14: cleanup — Level 3 警告，加 --force

        加 --force 後應略過警告並執行清理，exit code 為 0。
        """
        def mock_get_uncommitted(path):
            return 0

        def mock_is_pushed(branch):
            return True

        def mock_is_merged(branch, base="main"):
            return False

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W9-002 (branch refs/heads/feat/0.1.1-W9-002)")
            elif "worktree" in args and "remove" in args:
                return (True, "")
            elif "branch" in args and "-d" in args:
                return (True, "")
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W9-002", "branch": "feat/0.1.1-W9-002"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", mock_is_merged)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-002", force=True)

        assert exit_code == 0
        captured = capsys.readouterr()
        assert "清理完成" in captured.out


class TestCleanupScan:
    """cleanup 掃描模式測試"""

    def test_cleanup_scan_mode_mixed_status_worktrees(self, monkeypatch, capsys):
        """場景 15: cleanup — 掃描模式，混合狀態 worktree

        應輸出分類報告（建議清理、警告、不安全），exit code 為 0。
        """
        def mock_get_uncommitted(path):
            if "W9-001" in path:
                return 0
            elif "W9-002" in path:
                return 0
            elif "W10-001" in path:
                return 3
            return 0

        def mock_is_pushed(branch):
            return True

        def mock_is_merged(branch, base="main"):
            if "W9-001" in branch:
                return True
            elif "W9-002" in branch:
                return False
            return False

        def mock_get_worktree_list():
            return [
                {"path": "/path/ccsession", "branch": "main"},
                {"path": "/path/ccsession-0.1.1-W9-001", "branch": "feat/0.1.1-W9-001"},
                {"path": "/path/ccsession-0.1.1-W9-002", "branch": "feat/0.1.1-W9-002"},
                {"path": "/path/ccsession-0.1.1-W10-001.1", "branch": "feat/0.1.1-W10-001.1"}
            ]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", mock_is_merged)
        monkeypatch.setattr("cleanup_command.not_removable_reasons",
                            lambda wt: [] if "W9-001" in wt["branch"] else ["票狀態為 in_progress"])
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup(None)  # 掃描模式

        assert exit_code == 0
        captured = capsys.readouterr()
        assert "建議清理" in captured.out
        assert "需注意" in captured.out
        assert "不安全" in captured.out

    def test_cleanup_scan_mode_no_worktree(self, monkeypatch, capsys):
        """場景 16: cleanup — 掃描模式，無任何 worktree

        應輸出提示訊息，exit code 為 0。
        """
        def mock_get_worktree_list():
            return [{"path": "/path/ccsession", "branch": "main"}]

        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup(None)

        assert exit_code == 0
        captured = capsys.readouterr()
        assert "沒有需要清理" in captured.out


class TestCleanupError:
    """cleanup 錯誤場景"""

    def test_cleanup_error_worktree_not_found(self, monkeypatch, capsys):
        """場景 17: cleanup — 找不到對應的 worktree（精確模式）

        worktree 不存在時，應輸出錯誤，exit code 為 1。
        """
        def mock_get_worktree_list():
            return [
                {"path": "/path/ccsession", "branch": "main"},
                {"path": "/path/ccsession-0.1.1-W9-001", "branch": "feat/0.1.1-W9-001"}
            ]

        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-999")

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "錯誤" in captured.out

    def test_cleanup_partial_success_branch_delete_failed(self, monkeypatch, capsys):
        """場景 18: cleanup — 部分成功，git branch -d 失敗

        worktree 移除成功但分支刪除失敗時，應輸出部分成功訊息，exit code 為 0。
        """
        def mock_get_uncommitted(path):
            return 0

        def mock_is_pushed(branch):
            return True

        def mock_is_merged(branch, base="main"):
            return True

        def mock_run_git(args, cwd=None, timeout=10):
            if "worktree" in args and "list" in args:
                return (True, "/path/ccsession-0.1.1-W9-001 (branch refs/heads/feat/0.1.1-W9-001)")
            elif "worktree" in args and "remove" in args:
                return (True, "")
            elif "branch" in args and "-d" in args:
                return (False, "error: branch not merged")  # 失敗
            return (True, "")

        def mock_get_worktree_list():
            return [{"path": "/path/ccsession-0.1.1-W9-001", "branch": "feat/0.1.1-W9-001"}]

        monkeypatch.setattr("worktree_manager.get_worktree_uncommitted_count", mock_get_uncommitted)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", mock_is_pushed)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", mock_is_merged)
        monkeypatch.setattr("worktree_manager.run_git_command", mock_run_git)
        monkeypatch.setattr("cleanup_command.run_git_command", mock_run_git)
        monkeypatch.setattr("worktree_manager.get_worktree_list", mock_get_worktree_list)
        monkeypatch.setattr("cleanup_command.get_worktree_list", mock_get_worktree_list)

        exit_code = cmd_cleanup("0.1.1-W9-001")

        # 分支殘留屬清理未完成：rc 非 0（原行為回 0，失敗被當成功）
        assert exit_code == 1
        captured = capsys.readouterr()
        assert "Worktree 已移除" in captured.out
        assert "刪除失敗" in captured.out or "git branch -D" in captured.out


# ===== 以臨時 git repo 驗證移除逾時、半刪收尾、鎖處理 =====

import os
import subprocess

import cleanup_command
import worktree_manager


def _git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main repo（含 a.txt、b.txt）與一個位於 main HEAD 的 worktree。"""
    root = tmp_path / "main"
    root.mkdir()
    _git(root, "init", "-b", "main")
    (root / "a.txt").write_text("a")
    (root / "b.txt").write_text("b")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "init")
    wt = tmp_path / "wt"
    _git(root, "worktree", "add", "-b", "worktree-agent-x", str(wt))
    monkeypatch.chdir(root)
    monkeypatch.setattr(worktree_manager, "get_project_root", lambda: str(tmp_path / "logroot"))
    monkeypatch.setattr(cleanup_command, "get_project_root", lambda: str(tmp_path / "logroot"))
    return {"root": root, "wt": wt, "log": tmp_path / "logroot"}


def _registered(root, wt):
    return os.path.realpath(str(wt)) in [
        os.path.realpath(line[len("worktree "):])
        for line in _git(root, "worktree", "list", "--porcelain").splitlines()
        if line.startswith("worktree ")
    ]


def _branches(root):
    return _git(root, "branch", "--list", "worktree-agent-x").strip()


def _inject_remove_timeout(monkeypatch, repo, delete_tracked=True, untracked=False):
    """首次非 --force 的 remove 模擬逾時被殺：留下半刪（刪光 tracked）後回傳逾時失敗；其餘命令走真實 git。"""
    real = worktree_manager.run_git_command
    seen = {"timeouts": []}

    def fake(args, cwd=None, timeout=10):
        if args[:2] == ["worktree", "remove"] and "--force" not in args:
            seen["timeouts"].append(timeout)
            if delete_tracked:
                for name in ("a.txt", "b.txt"):
                    (repo["wt"] / name).unlink()
            if untracked:
                (repo["wt"] / "scratch.txt").write_text("u")
            return False, f"Command timed out after {timeout}s"
        return real(args, cwd=cwd, timeout=timeout)

    monkeypatch.setattr(worktree_manager, "run_git_command", fake)
    monkeypatch.setattr(cleanup_command, "run_git_command", fake)
    return seen


class TestRemoveTimeoutAndRecovery:
    def test_remove_timeout_constant_is_300(self):
        assert cleanup_command.WORKTREE_REMOVE_TIMEOUT_SECONDS == 300

    def test_remove_uses_constant_and_logs_elapsed(self, repo, monkeypatch):
        monkeypatch.setattr(cleanup_command, "WORKTREE_REMOVE_TIMEOUT_SECONDS", 7)
        seen = _inject_remove_timeout(monkeypatch, repo)
        cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert seen["timeouts"] == [7]
        log = next(repo["log"].rglob("worktree-merge.log"))
        assert "耗時" in log.read_text(encoding="utf-8")

    def test_half_removed_with_both_conditions_is_recovered(self, repo, monkeypatch):
        """E1 正向：逾時半刪 + 兩條件成立 → 目錄、登記、分支皆清除。"""
        _inject_remove_timeout(monkeypatch, repo)
        ok, _ = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok
        assert not repo["wt"].exists()
        assert not _registered(repo["root"], repo["wt"])
        assert _branches(repo["root"]) == ""

    def test_half_removed_stays_when_recovery_disabled(self, repo, monkeypatch):
        """E1 對照：同 fixture 關閉收尾 → 半刪殘留且 rc 非 0。"""
        _inject_remove_timeout(monkeypatch, repo)
        monkeypatch.setattr(cleanup_command, "_cleanup_recover", lambda p, e: (False, e))
        ok, _ = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok
        assert repo["wt"].exists()
        assert _registered(repo["root"], repo["wt"])
        assert "D" in _git(repo["wt"], "status", "--porcelain")

    def test_untracked_blocks_recovery(self, repo, monkeypatch):
        """E2：存在 untracked 時不收尾，並列出不成立項。"""
        _inject_remove_timeout(monkeypatch, repo, untracked=True)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok
        assert "非 tracked 刪除" in msg
        assert repo["wt"].exists() and _registered(repo["root"], repo["wt"])

    def test_modified_blocks_recovery(self, repo, monkeypatch):
        """E2：存在 modified 時不收尾。"""
        _inject_remove_timeout(monkeypatch, repo, delete_tracked=False)
        (repo["wt"] / "a.txt").write_text("changed")
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok
        assert "非 tracked 刪除" in msg
        assert repo["wt"].exists()

    def test_head_not_ancestor_blocks_recovery(self, repo, monkeypatch):
        """E2：HEAD 未併入 main 時不收尾。"""
        (repo["wt"] / "c.txt").write_text("c")
        _git(repo["wt"], "add", "c.txt")
        _git(repo["wt"], "commit", "-m", "extra")
        _inject_remove_timeout(monkeypatch, repo)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok
        assert "不是 main 的祖先" in msg
        assert repo["wt"].exists()


class TestLevel1HalfRemoved:
    def _half_delete(self, repo, untracked=False):
        for name in ("a.txt", "b.txt"):
            (repo["wt"] / name).unlink()
        if untracked:
            (repo["wt"] / "scratch.txt").write_text("u")

    def test_half_removed_cleaned_by_fresh_run(self, repo):
        """E1：先前留下的半刪 worktree，全新一次 cleanup 即可清除。"""
        self._half_delete(repo)
        rc = cmd_cleanup(branch="worktree-agent-x", force=True)
        assert rc == 0
        assert not repo["wt"].exists()
        assert not _registered(repo["root"], repo["wt"])
        assert _branches(repo["root"]) == ""

    def test_half_removed_with_untracked_blocked_by_level1(self, repo, capsys):
        """E2：半刪但有 untracked，Level 1 擋下、不移除。"""
        self._half_delete(repo, untracked=True)
        rc = cmd_cleanup(branch="worktree-agent-x", force=True)
        assert rc == 1
        assert "拒絕" in capsys.readouterr().out
        assert repo["wt"].exists()


class TestWorktreeLock:
    def _lock(self, repo, pid):
        _git(repo["root"], "worktree", "lock", "--reason", f"claude agent x (pid {pid})", str(repo["wt"]))

    def test_locked_worktree_is_not_removed_by_default(self, repo):
        self._lock(repo, os.getpid())
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok
        assert "claude agent x" in msg
        assert f"pid {os.getpid()} 存活" in msg
        assert repo["wt"].exists()

    def test_dead_pid_reported(self, repo):
        self._lock(repo, 99999999)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok
        assert "已不存在" in msg

    def test_unlock_flag_unlocks_then_removes(self, repo, capsys):
        self._lock(repo, os.getpid())
        ok, _ = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x", unlock=True)
        assert ok
        assert not repo["wt"].exists()
        assert _branches(repo["root"]) == ""
        assert "已解鎖（--unlock）" in capsys.readouterr().out

    def _deliver(self, repo):
        """代理人交回：分支上有自己的提交，且已快轉併入 main。"""
        (repo["wt"] / "delivered.txt").write_text("d")
        _git(repo["wt"], "add", "delivered.txt")
        _git(repo["wt"], "commit", "-m", "agent work")
        _git(repo["root"], "merge", "--ff-only", "worktree-agent-x")

    def test_lock_held_by_parent_session_is_unlocked(self, repo, capsys):
        """派發方 session（呼叫者的祖先行程）持有的鎖、分支已交回：不需 --unlock，解鎖後完成並寫明。"""
        parent = os.getppid()
        self._deliver(repo)
        self._lock(repo, parent)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok, msg
        assert not repo["wt"].exists() and _branches(repo["root"]) == ""
        assert f"已解鎖：鎖的 pid {parent} 是呼叫者的祖先行程" in capsys.readouterr().out

    def test_lock_held_by_grandparent_is_unlocked(self, repo):
        grandparent = cleanup_command._parent_pid(os.getppid())
        if grandparent is None or grandparent <= 1:
            pytest.skip("測試環境的行程鏈不足兩層")
        self._deliver(repo)
        self._lock(repo, grandparent)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok, msg

    def test_parent_lock_on_undelivered_branch_still_stops(self, repo):
        """正向對照：祖先持有但分支尚無自己的提交（代理人可能仍在執行），停手。

        此分支等於 main，Level 3 會判為已合併；只看 pid 會刪掉執行中代理人的 worktree。
        """
        self._lock(repo, os.getppid())
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok and "[停手]" in msg
        assert "代理人可能仍在執行" in msg
        assert repo["wt"].exists()

    def test_parent_lock_on_unmerged_commits_still_stops(self, repo):
        """祖先持有、分支有提交但未併入 main：停手。"""
        (repo["wt"] / "wip.txt").write_text("w")
        _git(repo["wt"], "add", "wip.txt")
        _git(repo["wt"], "commit", "-m", "wip")
        self._lock(repo, os.getppid())
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok and "代理人可能仍在執行" in msg

    def test_lock_held_by_other_live_process_still_stops(self, repo):
        """正向對照：存活但不在祖先鏈上的行程持有的鎖，仍停手並說明持有者。"""
        other = subprocess.Popen(["sleep", "30"])
        try:
            self._lock(repo, other.pid)
            ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        finally:
            other.kill()
            other.wait()
        assert not ok
        assert f"pid {other.pid} 存活" in msg and "[停手]" in msg
        assert repo["wt"].exists()

    def test_ancestor_walk_failure_falls_back_to_stop(self, repo, monkeypatch):
        """ps 查不到父行程時只認直接父行程；更上層的鎖當成他人持有，停手。"""
        grandparent = cleanup_command._parent_pid(os.getppid())
        if grandparent is None or grandparent <= 1:
            pytest.skip("測試環境的行程鏈不足兩層")
        monkeypatch.setattr(cleanup_command, "_parent_pid", lambda pid: None)
        self._deliver(repo)
        self._lock(repo, grandparent)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert not ok and "[停手]" in msg

    def test_pid_one_is_never_treated_as_own(self, monkeypatch):
        monkeypatch.setattr(cleanup_command.os, "getppid", lambda: 1)
        assert cleanup_command._ancestor_pids() == set()


class TestFailurePathsReturnNonZero:
    def test_branch_delete_failure_after_remove_is_nonzero(self, repo, capsys):
        """A4 第一例 rc=0 路徑：worktree 已移除、分支因未併入而 branch -d 失敗，原回 0。"""
        (repo["wt"] / "c.txt").write_text("c")
        _git(repo["wt"], "add", "c.txt")
        _git(repo["wt"], "commit", "-m", "extra")
        rc = cmd_cleanup(branch="worktree-agent-x", force=True)
        assert rc == 1
        assert not repo["wt"].exists()
        assert _branches(repo["root"]) != ""

    def test_locked_cleanup_via_cmd_is_nonzero_and_unlock_is_zero(self, repo):
        _git(repo["root"], "worktree", "lock", "--reason", "claude agent x", str(repo["wt"]))
        assert cmd_cleanup(branch="worktree-agent-x", force=True) == 1
        assert repo["wt"].exists()
        assert cmd_cleanup(branch="worktree-agent-x", force=True, unlock=True) == 0
        assert not repo["wt"].exists()


class TestLevel1StatusFailure:
    """Level 1 在 git status 失敗時阻擋，通過訊息依實際檢查結果（3.1.0-W1-050）"""

    WT = "/path/ccsession-0.1.1-W9-001"

    def _setup(self, monkeypatch, status_result):
        removed = []

        def mock_run_git(args, cwd=None, timeout=10):
            if args[:2] == ["status", "--porcelain"]:
                return status_result
            if "remove" in args or "-d" in args or "-D" in args:
                removed.append(args)
            return (True, "")

        wts = lambda: [{"path": self.WT, "branch": "feat/0.1.1-W9-001"}]  # noqa: E731
        for mod in ("worktree_manager", "cleanup_command"):
            monkeypatch.setattr(f"{mod}.run_git_command", mock_run_git)
            monkeypatch.setattr(f"{mod}.get_worktree_list", wts)
        monkeypatch.setattr("cleanup_command._is_branch_pushed", lambda b: True)
        monkeypatch.setattr("cleanup_command._is_branch_merged_to_base", lambda b, base="main": True)
        return removed

    def test_status_failure_blocks_even_with_force(self, monkeypatch, capsys):
        """E2 正向對照：git status 失敗時 Level 1 擋下（--force 無效），不執行移除。"""
        removed = self._setup(monkeypatch, (False, "fatal: not a git repository"))
        assert cmd_cleanup("0.1.1-W9-001", force=True) == 1
        out = capsys.readouterr().out
        assert "not a git repository" in out and "無法確認" in out
        assert "Level 1 檢查：通過" not in out and removed == []

    def test_level1_helper_returns_reason_on_failure(self, monkeypatch):
        self._setup(monkeypatch, (False, "Command timed out after 10s"))
        passed, detail = _cleanup_check_level1(self.WT)
        assert not passed and "timed out" in detail

    def test_pass_message_only_when_zero_changes(self, monkeypatch, capsys):
        self._setup(monkeypatch, (True, ""))
        assert cmd_cleanup("0.1.1-W9-001") == 0
        assert "Level 1 檢查：通過（無未 commit 變更）" in capsys.readouterr().out

    def test_half_removed_worktree_pass_message_states_changes(self, monkeypatch, capsys):
        """半刪 worktree 走收尾路徑時有變更，不得印「無未 commit 變更」。"""
        self._setup(monkeypatch, (True, " D a.txt\n D b.txt"))
        monkeypatch.setattr("cleanup_command._recovery_unmet_conditions", lambda p: [])
        cmd_cleanup("0.1.1-W9-001")
        out = capsys.readouterr().out
        assert "無未 commit 變更" not in out and "2 個變更皆為已追蹤檔刪除" in out


# ===== DerivedData：只刪 WorkspacePath 位於該 worktree 內的目錄 =====

import plistlib

import xcode_derived_data


def _derived_entry(root, name, workspace=None, fmt=plistlib.FMT_XML):
    """建立一個 DerivedData 子目錄；workspace 為 None 時不寫 info.plist（如 ModuleCache.noindex）。"""
    entry = root / name
    entry.mkdir(parents=True)
    (entry / "Build").mkdir()
    if workspace is not None:
        with open(entry / "info.plist", "wb") as fh:
            plistlib.dump({"WorkspacePath": str(workspace), "LastAccessedDate": "x"}, fh, fmt=fmt)
    return entry


@pytest.fixture
def derived(repo, tmp_path, monkeypatch):
    """DerivedData 根目錄含：指向 wt 的（XML 與 binary 各一）、指向前綴相同的 wt2、指向主 repo、無 info.plist。"""
    root = tmp_path / "DerivedData"
    monkeypatch.setattr(xcode_derived_data, "DERIVED_DATA_ROOT", root)
    monkeypatch.setattr(xcode_derived_data, "PLATFORM", "darwin")
    wt = repo["wt"]
    return {
        "root": root,
        "hit_xml": _derived_entry(root, "Runner-aaa", wt / "ios" / "Runner.xcworkspace"),
        "hit_bin": _derived_entry(root, "Runner-bbb", wt / "macos" / "Runner.xcodeproj", plistlib.FMT_BINARY),
        "sibling": _derived_entry(root, "Runner-ccc", f"{wt}2/ios/Runner.xcworkspace"),
        "main": _derived_entry(root, "Runner-ddd", repo["root"] / "ios" / "Runner.xcworkspace"),
        "no_plist": _derived_entry(root, "ModuleCache.noindex"),
    }


class TestDerivedDataCleanup:
    def test_cleanup_uses_the_patched_module(self):
        assert cleanup_command.remove_derived_data_for is xcode_derived_data.remove_derived_data_for

    def test_only_entries_inside_worktree_are_removed(self, repo, derived):
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok, msg
        assert not derived["hit_xml"].exists() and not derived["hit_bin"].exists()
        for kept in ("sibling", "main", "no_plist"):
            assert derived[kept].exists(), kept
        assert f"已移除 DerivedData：{derived['hit_xml']}" in msg
        assert f"已移除 DerivedData：{derived['hit_bin']}" in msg

    def test_symlinked_worktree_path_still_matches(self, repo, derived, tmp_path):
        link = tmp_path / "wt-link"
        link.symlink_to(repo["wt"])
        assert [e.name for e in xcode_derived_data.find_derived_data_for(str(link))] == ["Runner-aaa", "Runner-bbb"]

    def test_non_macos_leaves_derived_data(self, repo, derived, monkeypatch):
        monkeypatch.setattr(xcode_derived_data, "PLATFORM", "linux")
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok, msg
        assert derived["hit_xml"].exists() and derived["hit_bin"].exists()
        assert msg == CleanupMessages.CLEANUP_SUCCESS.format(path=str(repo["wt"]), branch="worktree-agent-x")

    def test_missing_root_leaves_message_unchanged(self, repo, tmp_path, monkeypatch):
        monkeypatch.setattr(xcode_derived_data, "DERIVED_DATA_ROOT", tmp_path / "absent")
        monkeypatch.setattr(xcode_derived_data, "PLATFORM", "darwin")
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok, msg
        assert msg == CleanupMessages.CLEANUP_SUCCESS.format(path=str(repo["wt"]), branch="worktree-agent-x")

    def test_removal_failure_is_reported_without_failing_cleanup(self, repo, derived, monkeypatch, capsys):
        def deny(path):
            raise PermissionError(13, "Permission denied", str(path))

        monkeypatch.setattr(xcode_derived_data.shutil, "rmtree", deny)
        ok, msg = cleanup_command._cleanup_execute(str(repo["wt"]), "worktree-agent-x")
        assert ok, msg
        assert f"DerivedData 未移除：{derived['hit_xml']}" in msg
        assert "DerivedData 移除失敗" in capsys.readouterr().err
        assert derived["hit_xml"].exists()


# ===== 可清判定 not_removable_reasons、--merged、--if-removable（3.11.0-W1-518）=====


class _Lab:
    """拋棄式 repo：以真實 git 建立各種狀態的 worktree；票狀態以替身提供。"""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.root = tmp_path / "main"
        self.state_file = tmp_path / "logroot" / ".claude" / "dispatch-active.json"
        self.statuses = {}
        self.root.mkdir()
        _git(self.root, "init", "-b", "main")
        (self.root / "a.txt").write_text("a")
        (self.root / ".gitignore").write_text("scratch/\n")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-m", "init")

    def add(self, seq, status="completed", commit=True, merge=True, branch=None):
        ticket_id = f"0.1.1-W9-{seq:03d}"
        branch = branch or f"feat/{ticket_id}"
        wt = self.tmp / f"wt-{seq}"
        _git(self.root, "worktree", "add", "-b", branch, str(wt), "main")
        if commit:
            (wt / f"f{seq}.txt").write_text("x")
            _git(wt, "add", f"f{seq}.txt")
            _git(wt, "commit", "-m", f"work {seq}")
        if merge:
            _git(self.root, "merge", "--no-ff", "-m", f"merge {seq}", branch)
        self.statuses[ticket_id] = status
        return {"ticket": ticket_id, "branch": branch, "path": wt}

    def query(self, ticket_id):
        status = self.statuses.get(ticket_id)
        if status is None:
            raise worktree_manager.TicketStatusUnavailable("查無此票")
        return status

    def dispatch(self, *entries, raw=None):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(raw if raw is not None else json.dumps({"dispatches": list(entries)}))

    def reasons(self, item):
        worktree = {"path": str(item["path"]), "branch": item["branch"]}
        return cleanup_command.not_removable_reasons(worktree)

    def exists(self, item):
        listed = _git(self.root, "branch", "--list", item["branch"]).strip()
        return item["path"].exists(), bool(listed)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    lab = _Lab(tmp_path)
    monkeypatch.chdir(lab.root)
    for module in (worktree_manager, cleanup_command):
        monkeypatch.setattr(module, "get_project_root", lambda: str(tmp_path / "logroot"))
    monkeypatch.setattr(cleanup_command, "_query_ticket_status", lab.query, raising=False)
    return lab


def _run_cli(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["worktree_manager.py", "cleanup", *argv])
    return worktree_manager.main()


class TestNotRemovableReasons:
    def test_all_conditions_met_is_removable(self, lab):
        assert lab.reasons(lab.add(1)) == []

    def test_closed_ticket_is_removable(self, lab):
        assert lab.reasons(lab.add(1, status="closed")) == []

    def test_new_worktree_without_commit_is_not_removable(self, lab, monkeypatch, capsys):
        """正向對照：改前掃描列為建議清理。"""
        item = lab.add(1, commit=False, merge=False)
        assert lab.reasons(item) == ["分支沒有自己的提交、reflog 缺失或尚未併入 main"]
        assert _run_cli(monkeypatch, "--merged") == 0
        assert lab.exists(item) == (True, True)

    def test_fast_forwarded_with_ticket_in_progress_is_not_removable(self, lab, monkeypatch, capsys):
        item = lab.add(1, status="in_progress", merge=False)
        _git(lab.root, "merge", "--ff-only", item["branch"])
        assert lab.reasons(item) == ["票狀態為 in_progress"]
        assert _run_cli(monkeypatch, "--merged") == 0
        assert lab.exists(item) == (True, True)

    def test_branch_without_ticket_id(self, lab):
        item = lab.add(1, branch="worktree-agent-x")
        assert lab.reasons(item) == ["分支沒有對應票號"]

    def test_ticket_query_failure(self, lab):
        item = lab.add(1)
        lab.statuses.clear()
        assert lab.reasons(item) == ["查票失敗：查無此票"]

    def test_uncommitted_changes(self, lab):
        item = lab.add(1)
        (item["path"] / "dirty.txt").write_text("d")
        assert lab.reasons(item) == ["1 個未 commit 變更"]

    def test_half_removed_is_not_removable(self, lab):
        item = lab.add(1)
        (item["path"] / "a.txt").unlink()
        assert lab.reasons(item) == ["1 個未 commit 變更"]

    def test_unreadable_working_tree(self, lab, monkeypatch):
        item = lab.add(1)

        def fail(path):
            raise worktree_manager.WorkingTreeStatusUnavailable("git status 失敗：boom")

        monkeypatch.setattr(cleanup_command, "_check_working_tree_clean", fail)
        assert lab.reasons(item) == ["讀不到工作區狀態：git status 失敗：boom"]

    def test_missing_reflog(self, lab):
        item = lab.add(1)
        _git(lab.root, "reflog", "expire", "--expire=all", f"refs/heads/{item['branch']}")
        assert lab.reasons(item) == ["分支沒有自己的提交、reflog 缺失或尚未併入 main"]

    def test_lock_held_by_other(self, lab):
        item = lab.add(1)
        _git(lab.root, "worktree", "lock", "--reason", "claude agent x", str(item["path"]))
        assert lab.reasons(item) == ["有鎖：claude agent x"]

    def test_own_lock_is_removable_and_not_unlocked(self, lab):
        item = lab.add(1)
        _git(lab.root, "worktree", "lock", "--reason", f"claude agent x (pid {os.getppid()})", str(item["path"]))
        assert lab.reasons(item) == []
        assert "locked" in _git(lab.root, "worktree", "list", "--porcelain")

    def test_unreadable_lock_state(self, lab, monkeypatch):
        item = lab.add(1)
        real = cleanup_command.run_git_command

        def fake(args, cwd=None, timeout=10):
            if args[:2] == ["worktree", "list"]:
                return False, "boom"
            return real(args, cwd=cwd, timeout=timeout)

        monkeypatch.setattr(cleanup_command, "run_git_command", fake)
        assert lab.reasons(item) == ["有鎖：讀不到鎖狀態（boom）"]

    @pytest.mark.parametrize("key", ["work_checkout", "branch_name"])
    def test_dispatch_in_turn(self, lab, key):
        item = lab.add(1)
        value = str(item["path"]) if key == "work_checkout" else item["branch"]
        lab.dispatch({key: value, "ticket_id": item["ticket"], "turn_ended_at": None})
        assert lab.reasons(item) == ["有派發指向此 worktree"]

    def test_dispatch_ended_same_ticket_is_ignored(self, lab):
        item = lab.add(1)
        lab.dispatch({"work_checkout": str(item["path"]), "ticket_id": item["ticket"],
                      "turn_ended_at": "2026-01-01T00:00:00+00:00"})
        assert lab.reasons(item) == []

    def test_dispatch_ended_other_ticket_still_blocks(self, lab):
        item = lab.add(1)
        lab.dispatch({"branch_name": item["branch"], "ticket_id": "0.1.1-W9-999",
                      "turn_ended_at": "2026-01-01T00:00:00+00:00"})
        assert lab.reasons(item) == ["有派發指向此 worktree"]

    def test_unrelated_dispatch_is_ignored(self, lab):
        item = lab.add(1)
        lab.dispatch({"work_checkout": str(lab.root), "branch_name": "", "ticket_id": "0.1.1-W9-999"})
        assert lab.reasons(item) == []

    @pytest.mark.parametrize("raw", ["", "{broken", "[]", "{}", '{"dispatches": {}}', '{"dispatches": [1]}'])
    def test_unparsable_dispatch_state(self, lab, raw):
        item = lab.add(1)
        lab.dispatch(raw=raw)
        [reason] = lab.reasons(item)
        assert reason.startswith("派發狀態讀不到：")

    def test_dispatch_tracker_import_failure(self, lab, monkeypatch):
        item = lab.add(1)
        monkeypatch.setitem(sys.modules, "lib.dispatch_tracker", None)
        [reason] = lab.reasons(item)
        assert reason.startswith("派發狀態讀不到：")

    def test_caller_inside_worktree(self, lab, monkeypatch):
        item = lab.add(1)
        (item["path"] / "scratch").mkdir()
        monkeypatch.chdir(item["path"] / "scratch")
        assert lab.reasons(item) == ["呼叫者在此 worktree 內"]

    def test_multiple_reasons_are_all_listed(self, lab):
        item = lab.add(1, status="pending")
        (item["path"] / "dirty.txt").write_text("d")
        assert lab.reasons(item) == ["票狀態為 pending", "1 個未 commit 變更"]


def _record_main_checkout_style_dispatch(lab, item, work_checkout, branch_name=""):
    """以 dispatch_tracker 寫出條目：非隔離派發記的是派發者 checkout，branch_name 不是分支名。"""
    from lib import dispatch_tracker

    dispatch_tracker.record_dispatch(
        lab.state_file.parents[1], "agent", ticket_id=item["ticket"],
        branch_name=branch_name, work_checkout=work_checkout)


class TestSameTicketRunningDispatch:
    """同票且回合未結束的派發一律擋下，不論它指向哪裡。"""

    @pytest.mark.parametrize("location, branch_name", [
        ("main", ""), ("empty", ""), ("elsewhere", ""), ("main", "worktree")])
    def test_blocks_every_entry_point(self, lab, monkeypatch, capsys, location, branch_name):
        item = lab.add(1)
        value = {"main": str(lab.root), "empty": "", "elsewhere": str(lab.tmp / "other")}[location]
        _record_main_checkout_style_dispatch(lab, item, value, branch_name)
        assert lab.reasons(item) == ["有派發指向此 worktree"]
        assert _run_cli(monkeypatch, "--merged") == 0
        assert _run_cli(monkeypatch, item["ticket"], "--if-removable") == 0
        assert lab.exists(item) == (True, True)


class TestMainCheckoutIsNeverRemovable:
    def _main_checkout_on_done_branch(self, lab, monkeypatch):
        """主 checkout 停在已完成票、已併入的分支；呼叫者在另一個 worktree。"""
        caller = lab.add(2, status="pending")
        ticket_id = "0.1.1-W9-001"
        branch = f"feat/{ticket_id}"
        _git(lab.root, "checkout", "-b", branch)
        (lab.root / "m.txt").write_text("m")
        _git(lab.root, "add", "m.txt")
        _git(lab.root, "commit", "-m", "m")
        _git(lab.root, "branch", "-f", "main", branch)
        lab.statuses[ticket_id] = "completed"
        monkeypatch.chdir(caller["path"])
        return {"ticket": ticket_id, "branch": branch, "path": lab.root}

    def test_not_removable_from_another_worktree(self, lab, monkeypatch, capsys):
        item = self._main_checkout_on_done_branch(lab, monkeypatch)
        assert lab.reasons(item) == ["主 checkout 不可清除"]
        assert _run_cli(monkeypatch, "--merged") == 0
        assert _run_cli(monkeypatch, item["ticket"], "--if-removable") == 0
        out = capsys.readouterr().out
        assert "略過：主 checkout 不可清除" in out and "移除 worktree 失敗" not in out
        assert lab.exists(item) == (True, True)


class TestCleanupMerged:
    def test_removes_removable_and_reports_skipped(self, lab, monkeypatch, capsys):
        done = lab.add(1)
        busy = lab.add(2, status="in_progress")
        (done["path"] / "scratch" / "sub").mkdir(parents=True)
        (done["path"] / "scratch" / "sub" / "note.txt").write_text("n")
        assert not lab.state_file.exists()
        assert _run_cli(monkeypatch, "--merged") == 0
        out = capsys.readouterr().out
        assert lab.exists(done) == (False, False)
        assert lab.exists(busy) == (True, True)
        assert done["ticket"] in out and "scratch/sub/note.txt" in out
        assert busy["ticket"] in out and "票狀態為 in_progress" in out

    def test_nothing_removable_is_zero(self, lab, monkeypatch, capsys):
        lab.add(1, status="pending")
        assert _run_cli(monkeypatch, "--merged") == 0
        assert "票狀態為 pending" in capsys.readouterr().out

    def test_no_worktree_is_zero(self, lab, monkeypatch, capsys):
        assert _run_cli(monkeypatch, "--merged") == 0

    def test_removal_failure_is_one_and_others_continue(self, lab, monkeypatch, capsys):
        first, second = lab.add(1), lab.add(2)
        real = cleanup_command._cleanup_execute

        def fake(path, branch, unlock=False):
            if branch == first["branch"]:
                return False, "injected failure"
            return real(path, branch, unlock)

        monkeypatch.setattr(cleanup_command, "_cleanup_execute", fake)
        assert _run_cli(monkeypatch, "--merged") == 1
        assert lab.exists(second) == (False, False)

    @pytest.mark.parametrize("extra", [
        ["0.1.1-W9-001"], ["--branch", "x"], ["--force"], ["--unlock"], ["--if-removable"]])
    def test_exclusive_flags_exit_two(self, lab, monkeypatch, capsys, extra):
        item = lab.add(1)
        assert _run_cli(monkeypatch, "--merged", *extra) == 2
        assert lab.exists(item) == (True, True)


class TestCleanupIfRemovable:
    def test_removable_is_removed(self, lab, monkeypatch, capsys):
        item, other = lab.add(1), lab.add(2)
        assert _run_cli(monkeypatch, item["ticket"], "--if-removable") == 0
        assert lab.exists(item) == (False, False)
        assert lab.exists(other) == (True, True)

    def test_not_removable_is_zero_and_kept(self, lab, monkeypatch, capsys):
        item = lab.add(1)
        lab.dispatch(raw="{broken")
        assert _run_cli(monkeypatch, item["ticket"], "--if-removable") == 0
        assert "略過：派發狀態讀不到" in capsys.readouterr().out
        assert lab.exists(item) == (True, True)

    def test_no_worktree_is_silent(self, lab, monkeypatch, capsys):
        assert _run_cli(monkeypatch, "0.1.1-W9-404", "--if-removable") == 0
        assert capsys.readouterr().out == ""

    @pytest.mark.parametrize("argv", [["--if-removable"], ["--branch", "x", "--if-removable"]])
    def test_without_ticket_id_exits_two(self, lab, monkeypatch, capsys, argv):
        assert _run_cli(monkeypatch, *argv) == 2


class TestScanUsesRemovableJudgement:
    def test_passes_gates_but_not_removable_has_no_command(self, lab, monkeypatch, capsys):
        item = lab.add(1, status="in_progress")
        assert cmd_cleanup(None) == 0
        out = capsys.readouterr().out
        assert "需注意" in out and "票狀態為 in_progress" in out
        assert "建議清理" not in out and "/worktree cleanup" not in out

    def test_removable_is_suggested(self, lab, capsys):
        item = lab.add(1)
        assert cmd_cleanup(None) == 0
        out = capsys.readouterr().out
        assert "建議清理" in out and f"/worktree cleanup {item['ticket']}" in out


class TestBranchDeleteFailure:
    def _lock_packed_refs(self, lab, monkeypatch):
        # 只替換模組層接縫；替換 time.sleep 會波及 subprocess 的等待輪詢（TEST-GPD-003）
        monkeypatch.setattr(cleanup_command, "_sleep", lambda s: None)
        lock = lab.root / ".git" / "packed-refs.lock"
        lock.write_bytes(b"")
        return lock

    def test_packed_refs_lock_is_reported_without_force_delete(self, lab, monkeypatch):
        item = lab.add(1)
        self._lock_packed_refs(lab, monkeypatch)
        ok, msg = cleanup_command._cleanup_execute(str(item["path"]), item["branch"])
        assert not ok
        assert f"分支鎖被占用，稍後重試 git branch -d {item['branch']}" in msg
        assert "-D" not in msg

    def test_retry_succeeds_after_lock_released(self, lab, monkeypatch):
        item = lab.add(1)
        lock = self._lock_packed_refs(lab, monkeypatch)
        monkeypatch.setattr(cleanup_command, "_sleep", lambda s: lock.unlink(missing_ok=True))
        ok, msg = cleanup_command._cleanup_execute(str(item["path"]), item["branch"])
        assert ok, msg
        assert lab.exists(item) == (False, False)

    def test_retry_is_bounded(self, lab, monkeypatch):
        item = lab.add(1)
        self._lock_packed_refs(lab, monkeypatch)
        waits = []
        monkeypatch.setattr(cleanup_command, "_sleep", waits.append)
        cleanup_command._cleanup_execute(str(item["path"]), item["branch"])
        assert waits == [0.5, 0.5, 0.5]

    def test_merged_to_main_but_refused_never_suggests_force(self, lab):
        """呼叫者 HEAD 落後 main 時 branch -d 拒絕；分支已併入 main，不建議 -D。"""
        item = lab.add(1)
        _git(lab.root, "checkout", "-b", "old", "main~1")
        ok, msg = cleanup_command._cleanup_execute(str(item["path"]), item["branch"])
        assert not ok and "-D" not in msg and "已併入 main" in msg

    def test_unmerged_keeps_current_message(self, lab):
        item = lab.add(1, merge=False)
        ok, msg = cleanup_command._cleanup_execute(str(item["path"]), item["branch"])
        assert not ok and f"git branch -D {item['branch']}" in msg


class TestLevel1HalfRemovedMessage:
    """半刪 worktree 的 Level 1 訊息（3.10.0-W1-718 的對照測試）"""

    def test_half_removed_message_has_count_and_path(self, lab, capsys):
        item = lab.add(1)
        (item["path"] / "a.txt").unlink()
        cmd_cleanup(item["ticket"])
        out = capsys.readouterr().out
        assert "通過（1 個變更皆為已追蹤檔刪除，走半刪收尾路徑）" in out

    def test_clean_message_unchanged(self, lab, capsys):
        item = lab.add(1)
        cmd_cleanup(item["ticket"])
        out = capsys.readouterr().out
        assert "Level 1 檢查：通過（無未 commit 變更）" in out and "半刪" not in out
