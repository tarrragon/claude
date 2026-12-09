"""
Test: git-ref-transaction-guard-install-hook（SessionStart，冪等安裝
`.git/hooks/reference-transaction` shim）。

驗證項目：
1. `_shim_body`：內容含 SHIM_MARKER 與 prepared 狀態過濾
2. `main()` 整合行為（以拋棄式 git repo 隔離）：
   - 目標檔案不存在 -> 寫入、可執行
   - 目標檔案已存在且含 SHIM_MARKER -> 覆寫更新
   - 目標檔案已存在但不含 SHIM_MARKER（使用者自訂 hook）-> 不覆寫，
     stderr 含可見 WARNING
   - 冪等：內容已是最新版本時重跑不報錯（第二次呼叫仍 exit 0）
   - 非 git repo（無 `.git`）-> 略過，exit 0，不建立任何檔案

Source: 0.2.1-W3-1151
"""

import importlib.util
import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
CLAUDE_DIR = HOOKS_DIR.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(CLAUDE_DIR))

_spec = importlib.util.spec_from_file_location(
    "git_ref_transaction_guard_install_hook",
    HOOKS_DIR / "git-ref-transaction-guard-install-hook.py",
)
hook_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_module)


def _run_git(args, cwd):
    result = subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


@pytest.fixture(scope="module")
def _empty_repo_template(tmp_path_factory):
    """每個測試檔只 init 一次，各測試以目錄複製取得隔離副本（避免每測試重付
    git 子程序啟動成本，高負載主機上每個約 70-400ms）。"""
    repo = tmp_path_factory.mktemp("template") / "repo"
    repo.mkdir()
    _run_git(["init", "-q"], cwd=repo)
    return repo


@pytest.fixture()
def scratch_repo(tmp_path, _empty_repo_template):
    repo = tmp_path / "scratch"
    shutil.copytree(_empty_repo_template, repo, symlinks=True)
    return repo


def _run_installer(repo):
    result = subprocess.run(
        [sys.executable, str(HOOKS_DIR / "git-ref-transaction-guard-install-hook.py")],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"},
    )
    return result


class TestShimBody:
    def test_contains_marker(self):
        body = hook_module._shim_body()
        assert hook_module.SHIM_MARKER in body

    def test_only_runs_target_on_prepared_state(self):
        body = hook_module._shim_body()
        assert 'if [ "$1" != "prepared" ]; then' in body


class TestInstall:
    def test_installs_when_absent(self, scratch_repo):
        target = scratch_repo / ".git" / "hooks" / hook_module.HOOK_FILENAME
        assert not target.exists()

        result = _run_installer(scratch_repo)

        assert result.returncode == 0
        assert target.exists()
        assert hook_module.SHIM_MARKER in target.read_text(encoding="utf-8")
        assert target.stat().st_mode & stat.S_IXUSR

    def test_idempotent_second_run(self, scratch_repo):
        _run_installer(scratch_repo)
        result = _run_installer(scratch_repo)
        assert result.returncode == 0

    def test_overwrites_stale_marker_content(self, scratch_repo):
        target = scratch_repo / ".git" / "hooks" / hook_module.HOOK_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            f"#!/bin/sh\n{hook_module.SHIM_MARKER} -- 舊版本\nexit 0\n",
            encoding="utf-8",
        )

        result = _run_installer(scratch_repo)

        assert result.returncode == 0
        assert target.read_text(encoding="utf-8") == hook_module._shim_body()

    def test_does_not_overwrite_foreign_hook(self, scratch_repo):
        target = scratch_repo / ".git" / "hooks" / hook_module.HOOK_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
        foreign_content = "#!/bin/sh\necho custom user hook\nexit 0\n"
        target.write_text(foreign_content, encoding="utf-8")

        result = _run_installer(scratch_repo)

        assert result.returncode == 0
        assert target.read_text(encoding="utf-8") == foreign_content
        assert "非本機制所裝" in result.stderr

    def test_non_git_repo_skips_without_error(self, tmp_path):
        non_repo = tmp_path / "not-a-repo"
        non_repo.mkdir()

        result = _run_installer(non_repo)

        assert result.returncode == 0
        assert not (non_repo / ".git").exists()


class TestCoreHooksPath:
    """core.hooksPath 有設定時 git 不讀 .git/hooks：兩支 shim 都不裝，並對用戶與模型警告。"""

    def test_hooks_path_set_skips_both_shims_and_warns(self, scratch_repo):
        _run_git(["config", "core.hooksPath", ".husky"], cwd=scratch_repo)
        hooks = scratch_repo / ".git" / "hooks"

        result = _run_installer(scratch_repo)

        assert result.returncode == 0
        assert not (hooks / hook_module.HOOK_FILENAME).exists()
        assert not (hooks / hook_module.PRECOMMIT_FILENAME).exists()
        assert not (scratch_repo / ".husky").exists()
        assert "core.hooksPath" in result.stderr
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        assert "core.hooksPath" in context and "reference-transaction" in context

    @pytest.mark.parametrize("form", ["relative", "absolute"])
    def test_hooks_path_pointing_to_default_dir_installs_both(self, scratch_repo, form):
        """hooksPath 就是 .git/hooks 時 git 仍讀該目錄：兩支 shim 都寫入，不發警告。"""
        hooks = scratch_repo / ".git" / "hooks"
        value = ".git/hooks" if form == "relative" else str(hooks.resolve())
        _run_git(["config", "core.hooksPath", value], cwd=scratch_repo)

        result = _run_installer(scratch_repo)

        assert result.returncode == 0
        assert (hooks / hook_module.HOOK_FILENAME).exists()
        assert (hooks / hook_module.PRECOMMIT_FILENAME).exists()
        assert "core.hooksPath" not in result.stdout + result.stderr

    def test_hooks_path_unset_installs_without_model_output(self, scratch_repo):
        """對照：未設 hooksPath 時照常安裝，stdout 不輸出警告。"""
        result = _run_installer(scratch_repo)

        assert result.returncode == 0
        assert (scratch_repo / ".git" / "hooks" / hook_module.HOOK_FILENAME).exists()
        assert "core.hooksPath" not in result.stdout + result.stderr


def _install_shim_with_fake_uv(repo, tmp_path, uv_rc):
    """安裝 shim，並讓 repo 內存在 guard 檔、PATH 內的 uv 以 uv_rc 結束。
    uv_rc 為 None 時 PATH 不含 uv（模擬 rc=127）。回傳 env。"""
    _run_installer(repo)
    guard = repo / ".claude" / "hooks" / "git-ref-transaction-content-guard.py"
    guard.parent.mkdir(parents=True, exist_ok=True)
    guard.write_text("", encoding="utf-8")
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir()
    if uv_rc is not None:
        uv = fakebin / "uv"
        uv.write_text(f"#!/bin/sh\nexit {uv_rc}\n", encoding="utf-8")
        uv.chmod(0o755)
    # 系統路徑不含 uv（uv 在 homebrew / ~/.local），故 None 即 127
    return {"PATH": f"{fakebin}:/usr/bin:/bin", "HOME": str(tmp_path),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _commit(repo, env):
    (repo / "f.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "f.txt"], cwd=str(repo), env=env, check=True)
    return subprocess.run(["git", "commit", "-qm", "m"], cwd=str(repo),
                          capture_output=True, text=True, env=env)


class TestShimExitSemantics:
    def test_guard_block_code_aborts_ref_write(self, scratch_repo, tmp_path):
        env = _install_shim_with_fake_uv(
            scratch_repo, tmp_path, hook_module.GUARD_BLOCK_EXIT_CODE)
        result = _commit(scratch_repo, env)
        assert result.returncode != 0
        head = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"],
                              cwd=str(scratch_repo), capture_output=True, env=env)
        assert head.returncode != 0

    @pytest.mark.parametrize("rc", [1, 2, 101])
    def test_uv_failure_fails_open_with_warning(self, scratch_repo, tmp_path, rc):
        env = _install_shim_with_fake_uv(scratch_repo, tmp_path, rc)
        result = _commit(scratch_repo, env)
        assert result.returncode == 0, result.stderr
        assert "reference-transaction" in result.stderr

    def test_uv_missing_fails_open_with_warning(self, scratch_repo, tmp_path):
        env = _install_shim_with_fake_uv(scratch_repo, tmp_path, None)
        result = _commit(scratch_repo, env)
        assert result.returncode == 0, result.stderr
        assert "reference-transaction" in result.stderr


class TestShimVersion:
    def test_body_carries_version_marker(self):
        assert f"shim-version: {hook_module.SHIM_VERSION}" in hook_module._shim_body()

    def test_old_shim_without_version_is_upgraded(self, scratch_repo):
        target = scratch_repo / ".git" / "hooks" / hook_module.HOOK_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            f"#!/bin/sh\n{hook_module.SHIM_MARKER} -- old\nexec uv run --quiet x\n",
            encoding="utf-8")
        _run_installer(scratch_repo)
        assert f"shim-version: {hook_module.SHIM_VERSION}" in target.read_text(encoding="utf-8")


class TestShimWarningRcExpansion:
    def test_rc_is_brace_delimited_before_fullwidth_punctuation(self):
        """警告訊息中 rc 須寫成 ${rc}。

        bash 在 C locale 會把緊接的全形標點位元組併入變數名，`$rc）` 展開為空值並輸出亂碼，
        使「guard 啟動失敗（rc=...）」看不到實際離開碼。
        """
        body = hook_module._shim_body()
        assert "rc=${rc}" in body
        assert "rc=$rc）" not in body


class TestShimPrevalidatedHit:
    """GUARD_PREVALIDATED 命中條件：整段 stdin 與 `<old> <new> <ref>` 單行全等。
    假 uv 離開碼為 87（guard 判定阻擋）：命中時 uv 不得被呼叫（寫入成功），
    未命中時 uv 必被呼叫並阻擋（E2 正向對照：每個不符條件都有一個該被擋的輸入）。"""

    @pytest.fixture()
    def shim_repo(self, scratch_repo, tmp_path):
        env = _install_shim_with_fake_uv(scratch_repo, tmp_path, 0)
        assert _commit(scratch_repo, env).returncode == 0
        self.repo, self.env = scratch_repo, env
        self.calls = tmp_path / "uv-calls.log"
        self.stdin_log = tmp_path / "uv-stdin.log"
        self.old = self._git("rev-parse", "HEAD")
        self.branch = self._git("symbolic-ref", "HEAD")
        self.new = self._git("commit-tree", "HEAD^{tree}", "-p", self.old, "-m", "n")
        self._git("branch", "other", self.old)  # 須在假 uv 改為阻擋前建立
        uv = tmp_path / "fakebin" / "uv"
        uv.write_text(
            f"#!/bin/sh\necho called >> {self.calls}\ncat >> {self.stdin_log}\nexit 87\n",
            encoding="utf-8",
        )
        uv.chmod(0o755)
        return scratch_repo

    def _git(self, *args, extra_env=None, stdin=None):
        env = dict(self.env, **(extra_env or {}))
        r = subprocess.run(["git", *args], cwd=str(self.repo), capture_output=True,
                           text=True, env=env, input=stdin)
        if extra_env is None and stdin is None:
            assert r.returncode == 0, r.stderr
            return r.stdout.strip()
        return r

    def _called(self):
        return self.calls.exists()

    def test_exact_match_skips_python(self, shim_repo):
        pv = f"{self.new}:{self.old}:{self.branch}"
        r = self._git("update-ref", self.branch, self.new, self.old,
                      extra_env={"GUARD_PREVALIDATED": pv})
        assert r.returncode == 0, r.stderr
        assert not self._called()
        assert self._git("rev-parse", self.branch) == self.new

    # 其餘「不符即不命中」對照案例見 test_git_ref_transaction_guard_install_hook_e2e.py

    def test_multi_ref_transaction_not_hit_and_stdin_passed_through(self, shim_repo):
        """R3：多 ref 交易即使第一行與 env 全等也不命中；未命中時 python 收到完整 stdin。"""
        pv = f"{self.new}:{self.old}:{self.branch}"
        script = (f"start\nupdate {self.branch} {self.new} {self.old}\n"
                  f"update refs/heads/other {self.new} {self.old}\nprepare\ncommit\n")
        r = self._git("update-ref", "--stdin", extra_env={"GUARD_PREVALIDATED": pv}, stdin=script)
        assert r.returncode != 0
        assert self._called()
        lines = self.stdin_log.read_text(encoding="utf-8").splitlines()
        assert f"{self.old} {self.new} {self.branch}" in lines
        assert f"{self.old} {self.new} refs/heads/other" in lines

    def _run_shim(self, stdin_text):
        """直接把 stdin 餵給已安裝的 shim（不依賴本機 git 版本送幾行）。"""
        shim = self.repo / ".git" / "hooks" / "reference-transaction"
        env = dict(self.env, GUARD_PREVALIDATED=f"{self.new}:{self.old}:{self.branch}")
        return subprocess.run([str(shim), "prepared"], cwd=str(self.repo), capture_output=True,
                              text=True, env=env, input=stdin_text)

    def test_branch_plus_head_two_lines_hit(self, shim_repo):
        """git 2.39 形態：分支行 + HEAD 行，快速路徑命中，uv 不被呼叫。"""
        stdin = (f"{self.old} {self.new} {self.branch}\n"
                 f"{self.old} {self.new} HEAD\n")
        assert self._run_shim(stdin).returncode == 0
        assert not self._called()

    def test_head_line_first_also_hit(self, shim_repo):
        stdin = (f"{self.old} {self.new} HEAD\n"
                 f"{self.old} {self.new} {self.branch}\n")
        assert self._run_shim(stdin).returncode == 0
        assert not self._called()

    def test_single_line_still_hit(self, shim_repo):
        assert self._run_shim(f"{self.old} {self.new} {self.branch}\n").returncode == 0
        assert not self._called()

    def test_extra_non_head_ref_not_hit(self, shim_repo):
        """E2 對照：額外 ref 非 HEAD 時不命中，uv 被呼叫並阻擋（87 -> 1）。"""
        stdin = (f"{self.old} {self.new} {self.branch}\n"
                 f"{self.old} {self.new} HEAD\n"
                 f"{self.old} {self.new} refs/heads/other\n")
        assert self._run_shim(stdin).returncode == 1
        assert self._called()

    def test_head_line_with_different_values_not_hit(self, shim_repo):
        stdin = (f"{self.old} {self.new} {self.branch}\n"
                 f"{self.new} {self.old} HEAD\n")
        assert self._run_shim(stdin).returncode == 1
        assert self._called()

    def test_head_only_not_hit(self, shim_repo):
        assert self._run_shim(f"{self.old} {self.new} HEAD\n").returncode == 1
        assert self._called()

    def test_trailing_blank_line_not_hit(self, shim_repo):
        assert self._run_shim(f"{self.old} {self.new} {self.branch}\n\n").returncode == 1
        assert self._called()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
