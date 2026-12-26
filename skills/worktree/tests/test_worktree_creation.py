"""
Test create 子命令

涵蓋正常建立、各種錯誤情況、dry-run 模式等
"""

import pytest
import sys
import os
import signal
import subprocess
from pathlib import Path
from unittest.mock import patch, MagicMock

# 動態新增 scripts 目錄到 Python 路徑
scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(scripts_dir))

import worktree_manager
from worktree_manager import cmd_create, derive_worktree_path


class TestCreateCommand:
    """create 子命令測試"""

    def test_create_invalid_ticket_id(self, capsys):
        """場景 5.1：Ticket ID 格式無效"""
        result = cmd_create("my-feature")
        assert result == 1

        captured = capsys.readouterr()
        assert "無效的 Ticket ID 格式" in captured.out
        assert "my-feature" in captured.out

    def test_create_dry_run_valid_ticket(self, capsys):
        """場景 4.3：dry-run 模式"""
        result = cmd_create("0.1.1-W9-002.1", dry_run=True)
        assert result == 0

        captured = capsys.readouterr()
        assert "Dry Run" in captured.out
        assert "git worktree add" in captured.out
        assert "feat/0.1.1-W9-002.1" in captured.out

    @patch('worktree_manager.check_branch_exists')
    def test_create_branch_already_exists(self, mock_check_branch, capsys):
        """場景 5.2：分支已存在"""
        # 第一次檢查 base 分支（main），第二次檢查 feat 分支
        mock_check_branch.side_effect = [True, True]

        result = cmd_create("0.1.1-W9-002.1")
        assert result == 1

        captured = capsys.readouterr()
        assert "分支已存在" in captured.out

    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.os.path.exists')
    def test_create_worktree_path_exists(self, mock_path_exists, mock_check_branch, capsys):
        """場景 5.3：worktree 路徑已存在"""
        # 第一次檢查 base 分支（存在），第二次檢查 feat 分支（不存在）
        mock_check_branch.side_effect = [True, False]
        mock_path_exists.return_value = True

        result = cmd_create("0.1.1-W9-002.1")
        assert result == 1

        captured = capsys.readouterr()
        assert "目錄已存在" in captured.out

    @patch('worktree_manager.check_branch_exists')
    def test_create_base_branch_not_exists(self, mock_check_branch, capsys):
        """場景 5.4：base 分支不存在"""
        # 模擬 base 分支不存在
        mock_check_branch.side_effect = lambda b: False if b == "develop" else True

        result = cmd_create("0.1.1-W9-002.1", base="develop")
        assert result == 1

        captured = capsys.readouterr()
        assert "基礎分支不存在" in captured.out
        assert "develop" in captured.out

    @patch('worktree_manager.check_branch_exists')
    def test_create_with_custom_base_dry_run(self, mock_check_branch, capsys):
        """場景 4.2：指定 base 分支 + dry-run"""
        # dry-run 模式下不需要檢查分支，但為了測試完整性，模擬分支存在
        mock_check_branch.return_value = True

        result = cmd_create("0.1.1-W9-002.1", base="develop", dry_run=True)
        assert result == 0

        captured = capsys.readouterr()
        assert "develop" in captured.out

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.os.path.exists')
    def test_create_success_valid_ticket(self, mock_path_exists, mock_check_branch, mock_run_git, capsys):
        """場景 5.5：成功建立 worktree（#5 修復：補充成功路徑測試）"""
        # 模擬檢查：base 分支存在，feat 分支不存在
        mock_check_branch.side_effect = [True, False]
        # 模擬路徑不存在
        mock_path_exists.return_value = False
        # 模擬 git worktree add 成功
        mock_run_git.return_value = (True, "正在建立 worktree")

        result = cmd_create("0.1.1-W9-002.1")
        assert result == 0

        captured = capsys.readouterr()
        assert "建立成功" in captured.out
        assert "0.1.1-W9-002.1" in captured.out
        assert "feat/0.1.1-W9-002.1" in captured.out

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.os.path.exists')
    def test_create_success_with_custom_base(self, mock_path_exists, mock_check_branch, mock_run_git, capsys):
        """場景 5.6：成功建立 worktree（自訂 base 分支）

        base != main 時 _merge_main_baseline 會額外檢查 main 是否存在
        （0.2.1-W3-554.3），故 check_branch_exists 第 3 次呼叫（main 存在）。
        """
        # 模擬檢查：develop 分支存在，feat 分支不存在，main 存在
        mock_check_branch.side_effect = [True, False, True]
        # 模擬路徑不存在
        mock_path_exists.return_value = False
        # 模擬 git worktree add 成功
        mock_run_git.return_value = (True, "")

        result = cmd_create("0.1.1-W9-002.1", base="develop")
        assert result == 0

        captured = capsys.readouterr()
        assert "建立成功" in captured.out
        assert "develop" in captured.out


class TestCreateMergesMainBaseline:
    """0.2.1-W3-554.3：worktree create 完成後確定性 merge main（issue #77 決議 A）"""

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.os.path.exists')
    def test_create_merges_main_after_success(
        self, mock_path_exists, mock_check_branch, mock_run_git, capsys
    ):
        """create 成功後自動執行 git merge main，並輸出同步成功訊息。"""
        mock_check_branch.side_effect = [True, False]  # base(main) 存在, feat 分支不存在
        mock_path_exists.return_value = False

        merge_calls = []

        def _fake_run_git(args, cwd=None, timeout=10):
            if args[:2] == ["worktree", "add"]:
                return (True, "")
            if args[:2] == ["merge", "main"]:
                merge_calls.append((args, cwd))
                return (True, "Updating abc123..def456\nFast-forward")
            return (True, "")

        mock_run_git.side_effect = _fake_run_git

        result = cmd_create("0.1.1-W9-002.1")

        assert result == 0
        assert len(merge_calls) == 1
        args, cwd = merge_calls[0]
        assert "--no-edit" in args
        assert cwd == derive_worktree_path("0.1.1-W9-002.1")  # 於新 worktree 目錄下執行
        captured = capsys.readouterr()
        assert "已合併 main" in captured.out

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.os.path.exists')
    def test_create_merge_main_up_to_date_no_conflict_message(
        self, mock_path_exists, mock_check_branch, mock_run_git, capsys
    ):
        """main 無新變更時（no-op fast-forward）不視為衝突，輸出「已是最新」訊息。"""
        mock_check_branch.side_effect = [True, False]
        mock_path_exists.return_value = False

        def _fake_run_git(args, cwd=None, timeout=10):
            if args[:2] == ["worktree", "add"]:
                return (True, "")
            if args[:2] == ["merge", "main"]:
                return (True, "Already up to date.")
            return (True, "")

        mock_run_git.side_effect = _fake_run_git

        result = cmd_create("0.1.1-W9-002.1")

        assert result == 0
        captured = capsys.readouterr()
        assert "無新變更" in captured.out
        assert "阻擋" not in captured.out

class TestCreateSyncsMacosXcconfig:
    """0.2.1-W3-1069：worktree create 補齊 gitignored 的 macOS xcconfig 建置檔案

    macos/Flutter/Flutter-Debug.xcconfig、Flutter-Release.xcconfig 被 .gitignore
    的 /macos/ 規則排除，git worktree add 建立的新 worktree 不會帶有這兩個檔案，
    導致 flutter build macos / flutter test -d macos 找不到 include 檔而失敗。
    兩檔內容為固定的 Flutter 樣板（僅 #include 相對路徑，無機器相依內容），
    故用固定內容寫入取代「從主 checkout 複製」，避免帶入非標準本機修改。
    """

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.derive_worktree_path')
    def test_create_writes_missing_xcconfig_when_macos_platform_present(
        self, mock_derive_path, mock_check_branch, mock_run_git, tmp_path, capsys
    ):
        """macos/ 平台目錄存在（git worktree add 帶出 tracked 檔案）時，
        缺失的 xcconfig 應被自動補齊。"""
        worktree_path = str(tmp_path / "wt")
        mock_derive_path.return_value = worktree_path
        mock_check_branch.side_effect = [True, False]

        def _fake_run_git(args, cwd=None, timeout=10):
            if args[:2] == ["worktree", "add"]:
                os.makedirs(os.path.join(worktree_path, "macos", "Flutter"), exist_ok=True)
                return (True, "")
            return (True, "")

        mock_run_git.side_effect = _fake_run_git

        result = cmd_create("0.1.1-W9-002.1")

        assert result == 0
        debug_path = os.path.join(worktree_path, "macos", "Flutter", "Flutter-Debug.xcconfig")
        release_path = os.path.join(worktree_path, "macos", "Flutter", "Flutter-Release.xcconfig")
        assert os.path.exists(debug_path)
        assert os.path.exists(release_path)
        with open(debug_path, encoding="utf-8") as f:
            assert "ephemeral/Flutter-Generated.xcconfig" in f.read()
        captured = capsys.readouterr()
        assert "xcconfig" in captured.out.lower()

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.derive_worktree_path')
    def test_create_skips_xcconfig_sync_when_no_macos_platform(
        self, mock_derive_path, mock_check_branch, mock_run_git, tmp_path
    ):
        """worktree 沒有 macos/ 平台目錄時（非本專案或無 macOS target），不應建立任何檔案。"""
        worktree_path = str(tmp_path / "wt")
        mock_derive_path.return_value = worktree_path
        mock_check_branch.side_effect = [True, False]

        def _fake_run_git(args, cwd=None, timeout=10):
            if args[:2] == ["worktree", "add"]:
                os.makedirs(worktree_path, exist_ok=True)
                return (True, "")
            return (True, "")

        mock_run_git.side_effect = _fake_run_git

        result = cmd_create("0.1.1-W9-002.1")

        assert result == 0
        assert not os.path.exists(os.path.join(worktree_path, "macos"))

    @patch('worktree_manager.run_git_command')
    @patch('worktree_manager.check_branch_exists')
    @patch('worktree_manager.derive_worktree_path')
    def test_create_does_not_overwrite_existing_xcconfig(
        self, mock_derive_path, mock_check_branch, mock_run_git, tmp_path
    ):
        """xcconfig 已存在（如使用者已手動補過）時不覆寫，避免蓋掉本機自訂內容。"""
        worktree_path = str(tmp_path / "wt")
        mock_derive_path.return_value = worktree_path
        mock_check_branch.side_effect = [True, False]

        def _fake_run_git(args, cwd=None, timeout=10):
            if args[:2] == ["worktree", "add"]:
                flutter_dir = os.path.join(worktree_path, "macos", "Flutter")
                os.makedirs(flutter_dir, exist_ok=True)
                debug_path = os.path.join(flutter_dir, "Flutter-Debug.xcconfig")
                with open(debug_path, "w", encoding="utf-8") as f:
                    f.write("# 自訂內容，不應被覆寫\n")
                return (True, "")
            return (True, "")

        mock_run_git.side_effect = _fake_run_git

        result = cmd_create("0.1.1-W9-002.1")

        assert result == 0
        debug_path = os.path.join(worktree_path, "macos", "Flutter", "Flutter-Debug.xcconfig")
        with open(debug_path, encoding="utf-8") as f:
            assert "自訂內容" in f.read()


# ===== 合併失敗：真實 git fixture =====

TICKET = "0.1.1-W9-002.1"
DEP_TICKET = "0.1.1-W9-001"
BRANCH = f"feat/{TICKET}"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def _commit(repo: Path, name: str, content: str) -> None:
    (repo / name).write_text(content)
    _git(repo, "add", name)
    _git(repo, "commit", "-m", f"{name}={content}")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """拋棄式 repo：main 上只有 a.txt；不讀使用者的全域 git 設定。"""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, "a.txt", "base")
    monkeypatch.chdir(root)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return root


def _diverge(repo: Path, branch: str, name: str) -> None:
    """自目前的 main 分出 branch，兩邊各提交一次；name 為 a.txt 時兩邊衝突。"""
    _git(repo, "checkout", "-b", branch)
    _commit(repo, name, "branch-side")
    _git(repo, "checkout", "main")
    _commit(repo, "a.txt", "main-side")


def _declare_dependencies(monkeypatch, *dep_ids: str) -> None:
    monkeypatch.setattr(
        worktree_manager, "_parse_ticket_blocked_by", lambda _id: list(dep_ids)
    )
    monkeypatch.setattr(
        worktree_manager, "_query_ticket_file_status", lambda _id: "completed"
    )


def _install_hook(repo: Path, name: str, body: str) -> None:
    hooks = repo / "test-hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / name
    hook.write_text("#!/bin/sh\n" + body)
    hook.chmod(0o755)
    _git(repo, "config", "core.hooksPath", str(hooks))


class TestCreateMergeFailureWithRealGit:
    """合併失敗以 git 狀態判定：衝突、其他失敗、逾時各走各的訊息。"""

    def test_create_stops_on_main_merge_conflict(self, repo, capsys):
        """併 main 衝突：結束碼 1、列衝突檔與中止命令、不印建立成功、不自動解。"""
        _diverge(repo, "other", "a.txt")

        result = cmd_create(TICKET, base="other")

        out = capsys.readouterr().out
        print(out)
        assert result == 1
        assert "[阻擋]" in out
        assert "衝突詳情：\na.txt\n" in out
        assert "git status" in out
        assert "git merge --abort" in out
        assert "GIT_EDITOR=true git merge --continue" in out
        assert "git commit" not in [line.strip() for line in out.splitlines()]
        assert "建立成功" not in out
        assert "已自動" not in out
        assert _git(Path(derive_worktree_path(TICKET)), "rev-parse", "-q", "--verify", "MERGE_HEAD")

    def test_create_main_merge_conflict_skips_blocked_by_merge(self, repo, monkeypatch, capsys):
        """main 合併衝突後不疊加 blockedBy 合併。"""
        _diverge(repo, "other", "a.txt")
        _declare_dependencies(monkeypatch, DEP_TICKET)

        result = cmd_create(TICKET, base="other")

        out = capsys.readouterr().out
        assert result == 1
        assert "blockedBy" not in out
        assert "依賴分支" not in out

    def test_dependency_merge_conflict_fails_create(self, repo, monkeypatch, capsys):
        _diverge(repo, f"feat/{DEP_TICKET}", "a.txt")
        _declare_dependencies(monkeypatch, DEP_TICKET)

        result = cmd_create(TICKET)

        out = capsys.readouterr().out
        print(out)
        assert result == 1
        assert f"合併依賴分支失敗：feat/{DEP_TICKET}" in out
        assert "a.txt" in out
        assert f"cd {derive_worktree_path(TICKET)}" in out
        assert "git merge --abort" in out
        assert "建立成功" not in out

    def test_dependency_merge_rejected_by_hook_shows_git_error(self, repo, monkeypatch, capsys):
        """合併停在「合併中、沒有衝突檔」時要印出原因，否則重做會再被同一個 hook 拒絕。"""
        _diverge(repo, f"feat/{DEP_TICKET}", "b.txt")
        _declare_dependencies(monkeypatch, DEP_TICKET)
        _install_hook(repo, "commit-msg", 'echo "hook-reject-reason-493" >&2\nexit 1\n')

        result = cmd_create(TICKET)

        out = capsys.readouterr().out
        print(out)
        assert result == 1
        assert "合併未完成（沒有衝突檔）" in out
        assert "hook-reject-reason-493" in out

    def test_dependency_merge_failure_stops_later_dependencies(self, repo, monkeypatch, capsys):
        _diverge(repo, f"feat/{DEP_TICKET}", "a.txt")
        _git(repo, "branch", "feat/0.1.1-W9-003", "main")
        _declare_dependencies(monkeypatch, DEP_TICKET, "0.1.1-W9-003")

        assert cmd_create(TICKET) == 1
        assert "feat/0.1.1-W9-003" not in capsys.readouterr().out

    @pytest.mark.parametrize("with_dependency", [False, True])
    def test_no_conflict_reports_success_after_sync(
        self, repo, monkeypatch, capsys, with_dependency
    ):
        _diverge(repo, "other", "b.txt")
        if with_dependency:
            _git(repo, "checkout", "-b", f"feat/{DEP_TICKET}")
            _commit(repo, "c.txt", "dep")
            _git(repo, "checkout", "main")
            _declare_dependencies(monkeypatch, DEP_TICKET)

        result = cmd_create(TICKET, base="other")

        out = capsys.readouterr().out
        assert result == 0
        assert out.index("已合併 main") < out.index("建立成功。")
        if with_dependency:
            assert out.index("已合併依賴分支") < out.index("建立成功。")

    def test_unrelated_history_is_failure_not_conflict(self, repo, capsys):
        _git(repo, "checkout", "--orphan", "other")
        _commit(repo, "a.txt", "orphan")
        _git(repo, "checkout", "main")

        result = cmd_create(TICKET, base="other")

        out = capsys.readouterr().out
        assert result == 1
        assert "合併 main 失敗：" in out
        assert "unrelated histories" in out
        assert "[阻擋]" not in out
        assert "合併未完成" not in out
        assert "殘留鎖檔" not in out
        assert "建立成功" not in out

    def test_empty_git_error_is_spelled_out(self, repo, monkeypatch, capsys):
        real = worktree_manager.run_git_command

        def fake(args, cwd=None, timeout=10):
            if args[:1] == ["merge"]:
                return (False, "")
            return real(args, cwd=cwd, timeout=timeout)

        monkeypatch.setattr(worktree_manager, "run_git_command", fake)

        assert cmd_create(TICKET) == 1
        assert "合併 main 失敗：git 沒有輸出訊息" in capsys.readouterr().out

    def test_leftover_index_lock_is_reported_and_kept(self, repo, capsys):
        _diverge(repo, "other", "b.txt")
        _install_hook(repo, "post-checkout", ': > "$(git rev-parse --git-path index.lock)"\n')

        result = cmd_create(TICKET, base="other")

        out = capsys.readouterr().out
        worktree = Path(derive_worktree_path(TICKET))
        lock = Path(_git(worktree, "rev-parse", "--git-dir")) / "index.lock"
        assert result == 1
        assert f"殘留鎖檔：{lock}（0 位元組）" in out
        assert "[阻擋]" not in out
        assert lock.exists()

    def test_merge_timeout_reports_locks_and_incomplete_merge(self, repo, monkeypatch, capsys):
        """更新分支時 hook 睡眠，git 逾時被終止：留下 HEAD.lock、分支鎖與 MERGE_HEAD。"""
        _diverge(repo, "other", "b.txt")
        pid_file = repo.parent / "hook.pid"
        # 只在合併中更新 feat 分支時睡眠；worktree add 也會更新該分支，但沒有 MERGE_HEAD
        _install_hook(repo, "reference-transaction", f"""
[ "$1" = prepared ] || exit 0
[ -e "$(git rev-parse --git-path MERGE_HEAD)" ] || exit 0
while read -r old new ref; do
  case "$ref" in refs/heads/feat/*) echo $$ > "{pid_file}"; exec sleep 60 ;; esac
done
exit 0
""")
        monkeypatch.setattr(worktree_manager, "MAIN_MERGE_TIMEOUT_SECONDS", 1, raising=False)
        try:
            result = cmd_create(TICKET, base="other")
        finally:
            if pid_file.exists():
                os.kill(int(pid_file.read_text()), signal.SIGKILL)

        out = capsys.readouterr().out
        print(out)
        worktree = Path(derive_worktree_path(TICKET))
        head_lock = Path(_git(worktree, "rev-parse", "--git-dir")) / "HEAD.lock"
        ref_lock = repo.resolve() / ".git" / "refs" / "heads" / f"{BRANCH}.lock"
        assert result == 1
        assert str(head_lock) in out
        assert str(ref_lock) in out
        assert "合併未完成（沒有衝突檔）：git merge --abort 後重新合併" in out
        assert "確認沒有 git 程序在執行後再刪除" in out
        assert "[阻擋]" not in out
        assert "建立成功" not in out
        assert head_lock.exists() and ref_lock.exists()
