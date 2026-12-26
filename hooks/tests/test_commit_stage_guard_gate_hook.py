"""
Test: commit-stage-guard-gate-hook（0.2.1-W3-893，源自 0.2.1-W3-825 ANA
B 組結論）——commit 階段補網，統一轉呼 12 支既有 Edit/Write-only guard
的核心判斷函式，對 staged 內容做事後掃描。

驗證項目：
1. `_get_staged_file_list` / `_git_show` / `_get_added_text`：三種文字
   重建（pre/post/added）在隔離 git repo 下的行為
2. `_check_rule8`：staged 內容新增 ticket ID 命中 -> deny；無新增命中
   （或全屬既有存量）-> 放行
3. `_check_ticket_path`：staged 路徑落在 `.claude/tickets/` -> deny
4. `_check_error_pattern_flat`：新建 flat 號 error-pattern -> deny；
   前綴號 -> 放行
5. `main()` 整合行為：
   - 非 Bash 工具 / 非 git commit 命令 -> 放行（exit 0）
   - 無 staged 檔案 -> 放行（exit 0）
   - staged 內容命中 deny 級發現 -> exit 2，stderr 含逐項訊息
   - staged 內容僅命中 warn 級發現 -> exit 0，stderr 含提醒
   - staged 內容無發現 -> 靜默 exit 0
6. dogfooding 實地觸發（對本專案真實 staged 內容，見
   `test_dogfooding_live_trigger_on_project`）：模擬含違規檔與乾淨檔
   各一，驗證 trigger 邏輯與設計相符，並落檔供 acceptance-gate 稽核。

Source: ticket 0.2.1-W3-893（來源 ANA 0.2.1-W3-825）
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
CLAUDE_DIR = HOOKS_DIR.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(CLAUDE_DIR))

_spec = importlib.util.spec_from_file_location(
    "commit_stage_guard_gate_hook",
    HOOKS_DIR / "commit-stage-guard-gate-hook.py",
)
hook_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_module)


def _run_git(args, cwd):
    result = subprocess.run(
        ["git"] + args, cwd=str(cwd), capture_output=True, text=True
    )
    return result.returncode, result.stdout, result.stderr


@pytest.fixture()
def scratch_repo(tmp_path):
    """建立最小化隔離 git repo，含一個已 commit 的 HEAD 基準，供 staged
    diff 相關測試使用（不影響真實專案 repo 的 index/HEAD）。"""
    repo = tmp_path / "scratch"
    repo.mkdir()
    _run_git(["init", "-q"], cwd=repo)
    _run_git(["config", "user.email", "test@example.com"], cwd=repo)
    _run_git(["config", "user.name", "Test"], cwd=repo)
    (repo / "README.md").write_text("baseline\n", encoding="utf-8")
    _run_git(["add", "README.md"], cwd=repo)
    _run_git(["commit", "-q", "-m", "baseline"], cwd=repo)
    return repo


class TestStagedTextReconstruction:
    def test_get_staged_file_list_returns_added_file(self, scratch_repo):
        new_file = scratch_repo / "new.md"
        new_file.write_text("hello\n", encoding="utf-8")
        _run_git(["add", "new.md"], cwd=scratch_repo)

        files = hook_module._get_staged_file_list(scratch_repo)

        assert files == ["new.md"]

    def test_get_staged_file_list_empty_when_nothing_staged(self, scratch_repo):
        files = hook_module._get_staged_file_list(scratch_repo)
        assert files == []

    def test_build_staged_file_pre_text_empty_for_new_file(self, scratch_repo):
        new_file = scratch_repo / "new.md"
        new_file.write_text("line one\n", encoding="utf-8")
        _run_git(["add", "new.md"], cwd=scratch_repo)

        sf = hook_module._build_staged_file("new.md", scratch_repo)

        assert sf.pre_text == ""
        assert "line one" in sf.post_text
        assert "line one" in sf.added_text

    def test_build_staged_file_pre_text_nonempty_for_modified_file(self, scratch_repo):
        readme = scratch_repo / "README.md"
        readme.write_text("baseline\nnew line\n", encoding="utf-8")
        _run_git(["add", "README.md"], cwd=scratch_repo)

        sf = hook_module._build_staged_file("README.md", scratch_repo)

        assert "baseline" in sf.pre_text
        assert "new line" in sf.post_text
        assert sf.added_text.strip() == "new line"


class TestRenameHandling:
    """rename 檔案的 pre_text/added_text 重建（0.2.1-W3-1139）：純 rename
    應零命中不阻擋；rename 併內容變更僅掃真正新增的內容。"""

    def test_pure_rename_pre_text_equals_post_text(self, scratch_repo):
        old_file = scratch_repo / "sub"
        old_file.mkdir()
        (old_file / "old.md").write_text("W9-100 既有內容\n", encoding="utf-8")
        _run_git(["add", "sub/old.md"], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "add old.md"], cwd=scratch_repo)

        _run_git(["mv", "sub/old.md", "sub/new.md"], cwd=scratch_repo)

        rename_map = hook_module._get_staged_rename_map(scratch_repo)
        assert rename_map == {"sub/new.md": "sub/old.md"}

        sf = hook_module._build_staged_file("sub/new.md", scratch_repo, rename_map)

        assert sf.pre_text == sf.post_text
        assert sf.added_text == ""

    def test_pure_rename_produces_zero_rule8_findings(self, scratch_repo):
        old_file = scratch_repo / ".claude" / "references"
        old_file.mkdir(parents=True)
        (old_file / "old.md").write_text(
            "既有內容引用 W9-101 的分析結論。\n", encoding="utf-8"
        )
        _run_git(["add", ".claude/references/old.md"], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "add old.md"], cwd=scratch_repo)

        _run_git(
            ["mv", ".claude/references/old.md", ".claude/references/new.md"],
            cwd=scratch_repo,
        )

        rename_map = hook_module._get_staged_rename_map(scratch_repo)
        sf = hook_module._build_staged_file(
            ".claude/references/new.md", scratch_repo, rename_map
        )
        findings = hook_module._check_rule8(sf, logger=_NullLogger())

        assert findings == []

    def test_rename_with_content_change_only_scans_true_new_content(self, scratch_repo):
        old_file = scratch_repo / "sub"
        old_file.mkdir()
        (old_file / "old.md").write_text(
            "line1\nline2\nline3\n", encoding="utf-8"
        )
        _run_git(["add", "sub/old.md"], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "add old.md"], cwd=scratch_repo)

        _run_git(["mv", "sub/old.md", "sub/new.md"], cwd=scratch_repo)
        (old_file / "new.md").write_text(
            "line1\nline2\nline3\nline4 新增\n", encoding="utf-8"
        )
        _run_git(["add", "sub/new.md"], cwd=scratch_repo)

        rename_map = hook_module._get_staged_rename_map(scratch_repo)
        sf = hook_module._build_staged_file("sub/new.md", scratch_repo, rename_map)

        assert "line1" in sf.pre_text
        assert sf.added_text.strip() == "line4 新增"

    def test_rename_with_content_change_denies_only_on_new_ticket_id(self, scratch_repo):
        old_file = scratch_repo / ".claude" / "references"
        old_file.mkdir(parents=True)
        (old_file / "old.md").write_text(
            "既有內容，不含引用。\n", encoding="utf-8"
        )
        _run_git(["add", ".claude/references/old.md"], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "add old.md"], cwd=scratch_repo)

        _run_git(
            ["mv", ".claude/references/old.md", ".claude/references/new.md"],
            cwd=scratch_repo,
        )
        (old_file / "new.md").write_text(
            "既有內容，不含引用。\n引用 W9-102 的分析結論。\n", encoding="utf-8"
        )
        _run_git(["add", ".claude/references/new.md"], cwd=scratch_repo)

        rename_map = hook_module._get_staged_rename_map(scratch_repo)
        sf = hook_module._build_staged_file(
            ".claude/references/new.md", scratch_repo, rename_map
        )
        findings = hook_module._check_rule8(sf, logger=_NullLogger())

        assert len(findings) == 1
        assert findings[0].severity == "deny"

    def test_main_integration_pure_rename_allows_commit(self, scratch_repo):
        old_file = scratch_repo / ".claude" / "references"
        old_file.mkdir(parents=True)
        (old_file / "old.md").write_text(
            "既有內容引用 W9-103 的分析結論。\n", encoding="utf-8"
        )
        _run_git(["add", ".claude/references/old.md"], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "add old.md"], cwd=scratch_repo)

        _run_git(
            ["mv", ".claude/references/old.md", ".claude/references/new.md"],
            cwd=scratch_repo,
        )

        result = TestMainIntegration()._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}},
            scratch_repo,
        )

        assert result.returncode == 0


class TestCheckRule8:
    def test_deny_when_new_ticket_id_hit_in_framework_path(self, scratch_repo):
        target = scratch_repo / ".claude" / "references" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("既有內容，不含引用。\n", encoding="utf-8")
        _run_git(["add", "."], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "add x.md"], cwd=scratch_repo)

        # 模擬繞過寫入：新增一行含裸格式 ticket ID
        target.write_text(
            "既有內容，不含引用。\n引用 W9-001 的分析結論。\n", encoding="utf-8"
        )
        _run_git(["add", ".claude/references/x.md"], cwd=scratch_repo)

        sf = hook_module._build_staged_file(".claude/references/x.md", scratch_repo)
        findings = hook_module._check_rule8(sf, logger=_NullLogger())

        assert len(findings) == 1
        assert findings[0].severity == "deny"
        assert "reference-stability-rule8-guard" == findings[0].source

    def test_allow_when_no_new_ticket_id(self, scratch_repo):
        target = scratch_repo / ".claude" / "references" / "clean.md"
        target.parent.mkdir(parents=True)
        target.write_text("無任何 ticket ID 引用的一般內容。\n", encoding="utf-8")
        _run_git(["add", "."], cwd=scratch_repo)

        sf = hook_module._build_staged_file(".claude/references/clean.md", scratch_repo)
        findings = hook_module._check_rule8(sf, logger=_NullLogger())

        assert findings == []

    def test_allow_when_path_outside_claude_scope(self, scratch_repo):
        target = scratch_repo / "docs" / "notes.md"
        target.parent.mkdir(parents=True)
        target.write_text("引用 W9-001 的分析結論（非 .claude/ 範圍）。\n", encoding="utf-8")
        _run_git(["add", "."], cwd=scratch_repo)

        sf = hook_module._build_staged_file("docs/notes.md", scratch_repo)
        findings = hook_module._check_rule8(sf, logger=_NullLogger())

        assert findings == []


class TestCheckTicketPath:
    def test_deny_when_staged_path_is_forbidden_ticket_dir(self):
        sf = hook_module.StagedFile(
            rel_path=".claude/tickets/foo.md",
            pre_text="",
            post_text="content",
            added_text="content",
        )
        findings = hook_module._check_ticket_path(sf, logger=_NullLogger())

        assert len(findings) == 1
        assert findings[0].severity == "deny"
        assert findings[0].source == "ticket-path-guard"

    def test_allow_when_staged_path_is_correct_ticket_dir(self):
        sf = hook_module.StagedFile(
            rel_path="docs/work-logs/v0.2.1/tickets/foo.md",
            pre_text="",
            post_text="content",
            added_text="content",
        )
        findings = hook_module._check_ticket_path(sf, logger=_NullLogger())

        assert findings == []


class TestCheckErrorPatternFlat:
    def test_deny_new_flat_id_error_pattern(self, tmp_path):
        rel_path = "error-patterns/process-compliance/PC-999-scratch.md"
        (tmp_path / rel_path).parent.mkdir(parents=True, exist_ok=True)
        # 不建立實體檔案：decide() 以 Path(file_path).exists() 判斷是否新建，
        # rel_path 相對路徑在測試環境下天然不存在於磁碟絕對路徑，語意上等同新建。
        sf = hook_module.StagedFile(
            rel_path=rel_path, pre_text="", post_text="x", added_text="x"
        )
        findings = hook_module._check_error_pattern_flat(sf, logger=_NullLogger())

        assert len(findings) == 1
        assert findings[0].severity == "deny"
        assert findings[0].source == "error-pattern-flat-gate"

    def test_allow_prefixed_id_error_pattern(self):
        sf = hook_module.StagedFile(
            rel_path="error-patterns/process-compliance/PC-V1-999-scratch.md",
            pre_text="",
            post_text="x",
            added_text="x",
        )
        findings = hook_module._check_error_pattern_flat(sf, logger=_NullLogger())

        assert findings == []


class _NullLogger:
    def debug(self, *a, **k):
        pass

    def info(self, *a, **k):
        pass

    def warning(self, *a, **k):
        pass

    def error(self, *a, **k):
        pass


class TestMainIntegration:
    def _run_hook(self, stdin_payload: dict, cwd: Path):
        result = subprocess.run(
            [sys.executable, str(HOOKS_DIR / "commit-stage-guard-gate-hook.py")],
            input=json.dumps(stdin_payload),
            cwd=str(cwd),
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin:/usr/local/bin", "CLAUDE_PROJECT_DIR": str(cwd)},
        )
        return result

    def test_non_bash_tool_allows(self, scratch_repo):
        result = self._run_hook({"tool_name": "Write", "tool_input": {}}, scratch_repo)
        assert result.returncode == 0

    def test_non_commit_command_allows(self, scratch_repo):
        result = self._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git status"}}, scratch_repo
        )
        assert result.returncode == 0

    def test_no_staged_files_allows(self, scratch_repo):
        result = self._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}},
            scratch_repo,
        )
        assert result.returncode == 0

    def test_staged_violation_denies_commit(self, scratch_repo):
        target = scratch_repo / ".claude" / "references" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("baseline\n", encoding="utf-8")
        _run_git(["add", "."], cwd=scratch_repo)
        _run_git(["commit", "-q", "-m", "baseline2"], cwd=scratch_repo)

        target.write_text("baseline\n引用 W9-002 的分析結論。\n", encoding="utf-8")
        _run_git(["add", ".claude/references/x.md"], cwd=scratch_repo)

        result = self._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}},
            scratch_repo,
        )

        assert result.returncode == 2
        assert "commit-stage-guard-gate" in result.stderr
        assert "reference-stability-rule8-guard" in result.stderr

    def test_same_skill_dir_multi_files_single_warn_with_count(self, scratch_repo):
        """3.3.0-W1-048：同一 skill 目錄多檔 staged 只出一則 skill-trigger 提醒並附檔數。"""
        for i in range(3):
            target = scratch_repo / ".claude" / "skills" / "demo-skill" / f"r{i}.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"內容 {i}\n", encoding="utf-8")
        _run_git(["add", "."], cwd=scratch_repo)

        result = self._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}},
            scratch_repo,
        )

        assert result.returncode == 0
        assert result.stderr.count("[skill-trigger]") == 1, result.stderr
        assert ".claude/skills/demo-skill/ 下 3 個檔案" in result.stderr

    def test_staged_clean_content_allows_commit(self, scratch_repo):
        target = scratch_repo / ".claude" / "references" / "clean.md"
        target.parent.mkdir(parents=True)
        target.write_text("一般內容，無違規。\n", encoding="utf-8")
        _run_git(["add", "."], cwd=scratch_repo)

        result = self._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}},
            scratch_repo,
        )

        assert result.returncode == 0


class TestWorktreeBranchResolution:
    """W1-028：PreToolUse 路徑在 worktree 情境的雙向判定。cwd 為提交發生處，
    CLAUDE_PROJECT_DIR 刻意指向另一個 checkout。"""

    @pytest.fixture()
    def wt_repo(self, scratch_repo, tmp_path):
        _run_git(["branch", "-M", "main"], cwd=scratch_repo)
        wt = tmp_path / "feat-wt"
        rc, _o, err = _run_git(["worktree", "add", "-q", "-b", "feat/x", str(wt)], cwd=scratch_repo)
        assert rc == 0, err
        return scratch_repo, wt

    def _commit_check(self, cwd, project_dir):
        payload = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}}
        return subprocess.run(
            [sys.executable, str(HOOKS_DIR / "commit-stage-guard-gate-hook.py")],
            input=json.dumps(payload), cwd=str(cwd), capture_output=True, text=True,
            env={"PATH": "/usr/bin:/bin:/usr/local/bin", "CLAUDE_PROJECT_DIR": str(project_dir)},
        )

    def _stage(self, repo, rel):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("內容\n", encoding="utf-8")
        _run_git(["add", rel], cwd=repo)

    def test_feature_worktree_commit_allowed_when_env_points_to_main(self, wt_repo):
        main, wt = wt_repo
        self._stage(wt, "src/legit.txt")
        # 對照：env 指向的 main checkout 自己有違規 staged，錯用 env 根即被擋
        self._stage(main, "src/violation.txt")
        result = self._commit_check(wt, project_dir=main)
        assert result.returncode == 0, result.stderr

    def test_protected_branch_violation_denied_when_env_points_to_feature_worktree(self, wt_repo):
        main, wt = wt_repo
        self._stage(main, "src/violation.txt")
        result = self._commit_check(main, project_dir=wt)
        assert result.returncode == 2
        assert "branch-verify" in result.stderr

    def test_control_protected_branch_violation_denied_with_matching_env(self, wt_repo):
        main, wt = wt_repo
        self._stage(main, "src/violation.txt")
        result = self._commit_check(main, project_dir=main)
        assert result.returncode == 2

    def test_control_feature_worktree_violation_free_commit_with_matching_env(self, wt_repo):
        main, wt = wt_repo
        self._stage(wt, "src/legit.txt")
        result = self._commit_check(wt, project_dir=wt)
        assert result.returncode == 0, result.stderr

    def test_skill_py_commit_on_main_denied(self, wt_repo):
        main, wt = wt_repo
        rel = ".claude/skills/x/y.py"
        self._stage(wt, rel)
        allowed = self._commit_check(wt, project_dir=main)
        assert allowed.returncode == 0, allowed.stderr
        self._stage(main, rel)
        result = self._commit_check(main, project_dir=main)
        assert result.returncode == 2
        assert "branch-verify" in result.stderr

    def test_skill_md_commit_on_main_allowed(self, wt_repo):
        main, _ = wt_repo
        self._stage(main, ".claude/skills/x/SKILL.md")
        result = self._commit_check(main, project_dir=main)
        assert result.returncode == 0, result.stderr

    def test_skill_py_merge_commit_on_main_allowed(self, wt_repo):
        main, wt = wt_repo
        self._stage(wt, ".claude/skills/x/y.py")
        _run_git(["commit", "-q", "-m", "skill"], cwd=wt)
        rc, _o, err = _run_git(["merge", "-q", "--no-ff", "--no-commit", "feat/x"], cwd=main)
        assert rc == 0, err
        result = self._commit_check(main, project_dir=main)
        assert result.returncode == 0, result.stderr

    def test_skill_version_only_commit_on_main_allowed(self, wt_repo):
        main, _ = wt_repo
        init = main / ".claude/skills/x/pkg/__init__.py"
        init.parent.mkdir(parents=True)
        init.write_text('__version__ = "1.0.0"\n', encoding="utf-8")
        _run_git(["add", "."], cwd=main)
        _run_git(["commit", "-q", "-m", "init"], cwd=main)
        init.write_text('__version__ = "1.0.1"\n', encoding="utf-8")
        _run_git(["add", "."], cwd=main)
        result = self._commit_check(main, project_dir=main)
        assert result.returncode == 0, result.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))


class TestScanModeE2:
    """scan=True（0.5.0-W1-120.7.9.3）：僅掃描命中的 git commit 與位置命中同等處置。"""

    def _stage_violation(self, repo):
        target = repo / ".claude" / "references" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("baseline\n", encoding="utf-8")
        _run_git(["add", "."], cwd=repo)
        _run_git(["commit", "-q", "-m", "baseline2"], cwd=repo)
        target.write_text("baseline\n引用 W9-002 的分析結論。\n", encoding="utf-8")
        _run_git(["add", ".claude/references/x.md"], cwd=repo)

    def _run(self, repo, command):
        return TestMainIntegration()._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": command}}, repo
        )

    def test_scan_only_commit_denied_with_violation(self, scratch_repo):
        self._stage_violation(scratch_repo)
        result = self._run(scratch_repo, "setsid git commit -m x")
        assert result.returncode == 2
        assert "reference-stability-rule8-guard" in result.stderr

    def test_find_exec_commit_denied_with_violation(self, scratch_repo):
        self._stage_violation(scratch_repo)
        result = self._run(
            scratch_repo, "find . -maxdepth 0 -exec git commit -m x \\;"
        )
        assert result.returncode == 2

    def test_scan_only_commit_allowed_without_staged(self, scratch_repo):
        assert self._run(scratch_repo, "setsid git commit -m x").returncode == 0

    def test_grep_quoted_commit_allowed_with_violation(self, scratch_repo):
        self._stage_violation(scratch_repo)
        assert self._run(scratch_repo, "grep 'git commit' notes.txt").returncode == 0

    def test_mutation_without_scan_flips_to_allow(self, scratch_repo, monkeypatch, capsys):
        self._stage_violation(scratch_repo)
        orig = hook_module.find_git_invocations
        monkeypatch.setattr(
            hook_module,
            "find_git_invocations",
            lambda command, subs, *a, **k: orig(command, subs),
        )
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": "setsid git commit -m x"}}
        )))
        monkeypatch.chdir(scratch_repo)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(scratch_repo))
        assert hook_module.main() == 0


class TestCommitTargetRepo:
    """commit 的目標 repo 取命令實際作用的目錄（-C 與子 shell cd），非 hook 行程 cwd。

    內容守衛只套用在 session 所屬的同一 repo（主 checkout 與其 worktree）；
    他 repo 維持修改前不擋的結果（用戶裁定 2026-11-13）。
    """

    def _make_repo(self, path: Path) -> Path:
        path.mkdir()
        _run_git(["init", "-q", "-b", "main"], cwd=path)
        _run_git(["config", "user.email", "test@example.com"], cwd=path)
        _run_git(["config", "user.name", "Test"], cwd=path)
        (path / "README.md").write_text("x\n", encoding="utf-8")
        _run_git(["add", "README.md"], cwd=path)
        _run_git(["commit", "-q", "-m", "baseline"], cwd=path)
        return path

    def _run(self, session_repo: Path, command: str):
        return TestMainIntegration()._run_hook(
            {"tool_name": "Bash", "cwd": str(session_repo), "tool_input": {"command": command}},
            session_repo,
        )

    @pytest.fixture
    def same_repo_pair(self, tmp_path):
        """session 主 checkout（分支 work，乾淨）與同 repo 的 linked worktree（有 staged 違規）。"""
        session = self._make_repo(tmp_path / "session")
        _run_git(["checkout", "-q", "-b", "work"], cwd=session)
        wt = tmp_path / "wt"
        _run_git(["worktree", "add", "-q", "-b", "feat-x", str(wt)], cwd=session)
        TestScanModeE2()._stage_violation(wt)
        return session, wt

    @pytest.fixture
    def other_repo(self, tmp_path):
        """他 repo，在 main 上，有 staged 違規。"""
        other = self._make_repo(tmp_path / "other")
        TestScanModeE2()._stage_violation(other)
        return other

    def test_direct_commit_in_violating_checkout_denied(self, same_repo_pair):
        """正向對照：在有違規的 checkout 直接 commit 應擋。"""
        _, wt = same_repo_pair
        assert self._run(wt, "git commit -m x").returncode == 2

    def test_subshell_cd_to_same_repo_worktree_denied(self, same_repo_pair):
        """修正誤放：session 乾淨、子 shell cd 到同 repo 有違規的 worktree，應擋。"""
        session, wt = same_repo_pair
        result = self._run(session, f"(cd {wt} && git commit -m x)")
        assert result.returncode == 2
        assert "reference-stability-rule8-guard" in result.stderr

    def test_dash_c_to_same_repo_worktree_denied(self, same_repo_pair):
        """修正誤放：-C 指向同 repo 有違規的 worktree，應擋（修改前只看 hook 行程 cwd）。"""
        session, wt = same_repo_pair
        assert self._run(session, f"git -C {wt} commit -m x").returncode == 2

    def test_subshell_cd_to_clean_checkout_allowed(self, same_repo_pair):
        """修正誤擋：session 有違規、子 shell cd 到同 repo 乾淨的主 checkout，應放。"""
        session, wt = same_repo_pair
        assert self._run(wt, f"(cd {session} && git commit -m x)").returncode == 0

    def test_same_repo_worktree_on_protected_branch_denied(self, tmp_path):
        """同 repo 的 worktree 在保護分支上 commit，仍會擋（branch-verify）。"""
        session = self._make_repo(tmp_path / "session")
        _run_git(["checkout", "-q", "-b", "work"], cwd=session)
        wt = tmp_path / "wt-main"
        _run_git(["worktree", "add", "-q", str(wt), "main"], cwd=session)
        (wt / "notes.md").write_text("x\n", encoding="utf-8")
        _run_git(["add", "notes.md"], cwd=wt)
        assert self._run(session, f"git -C {wt} commit -m x").returncode == 2

    def test_dash_c_to_other_repo_on_protected_branch_allowed(self, tmp_path):
        """他 repo 在保護分支上、staged 內容會觸發 branch-verify：不擋，交由該 repo 自己管。"""
        session = self._make_repo(tmp_path / "session")
        other = self._make_repo(tmp_path / "other")
        (other / "notes.md").write_text("x\n", encoding="utf-8")
        _run_git(["add", "notes.md"], cwd=other)
        assert self._run(other, "git commit -m x").returncode == 2  # 正向對照
        assert self._run(session, f"git -C {other} commit -m x").returncode == 0

    def test_subshell_cd_to_other_repo_allowed(self, tmp_path, other_repo):
        """他 repo 有 staged 違規：子 shell cd 進去 commit 不擋。"""
        session = self._make_repo(tmp_path / "session")
        assert self._run(session, f"(cd {other_repo} && git commit -m x)").returncode == 0

    def test_unresolvable_dir_denied(self, same_repo_pair):
        """目錄無法靜態解析時擋下並要求字面路徑。"""
        session, _ = same_repo_pair
        result = self._run(session, 'cd "$TARGET" && git commit -m x')
        assert result.returncode == 2
        assert "無法靜態解析" in result.stderr

    def test_non_git_dir_falls_back_to_process_cwd(self, same_repo_pair, tmp_path):
        """cd 目標不是 git repo：沿用修改前的 hook 行程 cwd 判定。"""
        session, wt = same_repo_pair
        plain = tmp_path / "plain"
        plain.mkdir()
        assert self._run(wt, f"(cd {plain} && git commit -m x)").returncode == 2
        assert self._run(session, f"(cd {plain} && git commit -m x)").returncode == 0


_EVT_PATH = "docs/events/EVT-DEMO-001-demo.md"
_EVT_HEAD = "---\nid: EVT-DEMO-001\nname: demo\ncanonical_name: Demo\ncategory: domain_event\n"
_EVT_OK = _EVT_HEAD + "producers: [a]\nconsumers: [b]\n---\n# demo\n"
_EVT_NO_CONSUMER = _EVT_HEAD + "producers: [a]\n---\n# demo\n"


class TestDocValidateGate:
    """3.3.0-W1-018：觸及的 docs 節點跑 doc validate，只擋新增錯誤；他 repo 不跑。

    repo 在非保護分支 work 上，避免 branch-verify 介入。
    """

    def _make_repo(self, path: Path) -> Path:
        repo = TestCommitTargetRepo()._make_repo(path)
        _run_git(["checkout", "-q", "-b", "work"], cwd=repo)
        return repo

    def _stage(self, repo: Path, text: str) -> None:
        target = repo / _EVT_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        _run_git(["add", _EVT_PATH], cwd=repo)

    def _commit_baseline(self, repo: Path, text: str) -> None:
        self._stage(repo, text)
        _run_git(["commit", "-q", "--no-verify", "-m", "doc baseline"], cwd=repo)

    def test_new_doc_error_denied(self, tmp_path):
        repo = self._make_repo(tmp_path / "session")
        self._stage(repo, _EVT_NO_CONSUMER)
        result = TestCommitTargetRepo()._run(repo, "git commit -m x")
        assert result.returncode == 2
        assert "[doc-validate]" in result.stderr
        assert "缺少 consumer" in result.stderr

    def test_clean_doc_allowed(self, tmp_path):
        repo = self._make_repo(tmp_path / "session")
        self._stage(repo, _EVT_OK)
        result = TestCommitTargetRepo()._run(repo, "git commit -m x")
        assert result.returncode == 0, result.stderr
        assert "[doc-validate]" not in result.stderr

    def test_existing_doc_error_not_blocked(self, tmp_path):
        """存量錯誤：HEAD 已缺 consumer，本次只改內文，不擋。"""
        repo = self._make_repo(tmp_path / "session")
        self._commit_baseline(repo, _EVT_NO_CONSUMER)
        self._stage(repo, _EVT_NO_CONSUMER + "補一段說明。\n")
        result = TestCommitTargetRepo()._run(repo, "git commit -m x")
        assert result.returncode == 0, result.stderr

    def test_other_repo_commit_skips_doc_validate(self, tmp_path):
        """commit 到他 repo 不跑 doc validate（內容守衛只對 session 所屬 repo）。"""
        session = self._make_repo(tmp_path / "session")
        other = self._make_repo(tmp_path / "other")
        self._stage(other, _EVT_NO_CONSUMER)
        assert TestCommitTargetRepo()._run(other, "git commit -m x").returncode == 2  # 正向對照
        result = TestCommitTargetRepo()._run(session, f"git -C {other} commit -m x")
        assert result.returncode == 0
        assert "[doc-validate]" not in result.stderr


class TestSettingsJsonSyntaxOnGitCommit:
    """`git commit` 路徑：pre-commit 閘門原本就擋語法錯誤；本層共用檢查同樣阻擋。"""

    _REL = ".claude/settings.json"

    def _make_repo(self, path: Path) -> Path:
        repo = TestDocValidateGate()._make_repo(path)
        self._stage(repo, '{"hooks": {}}\n')
        _run_git(["commit", "-q", "--no-verify", "-m", "settings"], cwd=repo)
        return repo

    def _stage(self, repo: Path, text: str) -> None:
        target = repo / self._REL
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        _run_git(["add", self._REL], cwd=repo)

    @staticmethod
    def _precommit(repo: Path) -> int:
        script = HOOKS_DIR / "settings-json-syntax-precommit.py"
        return subprocess.run([sys.executable, str(script)], cwd=str(repo), capture_output=True).returncode

    def test_invalid_json_denied_by_both_layers(self, tmp_path):
        repo = self._make_repo(tmp_path / "session")
        self._stage(repo, '{"hooks": {},}\n')
        result = TestCommitTargetRepo()._run(repo, "git commit -m x")
        assert self._precommit(repo) == 87
        assert result.returncode == 2
        assert "[settings-json-syntax]" in result.stderr

    def test_valid_json_and_deletion_allowed_by_both_layers(self, tmp_path):
        repo = self._make_repo(tmp_path / "session")
        self._stage(repo, '{"hooks": {"x": 1}}\n')
        valid = TestCommitTargetRepo()._run(repo, "git commit -m x")
        assert (self._precommit(repo), valid.returncode) == (0, 0), valid.stderr
        _run_git(["rm", "-q", "-f", self._REL], cwd=repo)
        removed = TestCommitTargetRepo()._run(repo, "git commit -m x")
        assert (self._precommit(repo), removed.returncode) == (0, 0), removed.stderr


class TestHomoglyphOnGitCommit:
    """`git commit` 路徑由 homoglyph-guard-hook 判定；本層不提供訊息，不重複判定。"""

    _REL = ".claude/notes/water.md"

    def _repo_with_staged_swap(self, path: Path) -> Path:
        repo = TestDocValidateGate()._make_repo(path)
        target = repo / self._REL
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("這是汙染的說明\n", encoding="utf-8")
        _run_git(["add", self._REL], cwd=repo)
        _run_git(["commit", "-q", "--no-verify", "-m", "note"], cwd=repo)
        target.write_text("這是汲染的說明\n", encoding="utf-8")
        _run_git(["add", self._REL], cwd=repo)
        return repo

    @staticmethod
    def _homoglyph_hook(repo: Path, command: str) -> int:
        return subprocess.run(
            [sys.executable, str(HOOKS_DIR / "homoglyph-guard-hook.py")],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
            cwd=str(repo), capture_output=True, text=True,
            env={"PATH": "/usr/bin:/bin:/usr/local/bin", "CLAUDE_PROJECT_DIR": str(repo)},
        ).returncode

    @pytest.mark.parametrize("command,expected", [
        ("git commit -m x", 2),
        ("git commit -m 'x [skip homoglyph]'", 0),
    ], ids=["hit", "marker"])
    def test_verdict_comes_from_homoglyph_hook_only(self, tmp_path, command, expected):
        repo = self._repo_with_staged_swap(tmp_path / "session")
        gate = TestCommitTargetRepo()._run(repo, command)
        assert self._homoglyph_hook(repo, command) == expected
        assert gate.returncode == 0 and "homoglyph" not in gate.stderr


class TestBinaryContentSkip:
    """3.10.0-W1-005：二進位 / 非 UTF-8 內容明確略過並寫 stderr，不影響同次提交的其他檔。"""

    _VIOLATION = "既有內容。\n引用 W9-002 的分析結論。\n"
    _INFO = "[Info] 略過內容檢查：二進位檔 "

    @staticmethod
    def _commit(repo):
        return TestMainIntegration()._run_hook(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}}, repo)

    @staticmethod
    def _stage(repo, files):
        for rel, data in files.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            _run_git(["add", rel], cwd=repo)

    def test_binary_with_violating_text_reports_skip_and_still_denies(self, scratch_repo):
        self._stage(scratch_repo, {
            "img.png": b"\x89PNG\r\n\x1a\n\xff\xfe",
            ".claude/references/v.md": self._VIOLATION.encode(),
        })
        result = self._commit(scratch_repo)
        assert result.returncode == 2
        assert self._INFO + "img.png" in result.stderr
        assert "reference-stability-rule8-guard" in result.stderr

    def test_binary_only_allows(self, scratch_repo):
        # 路徑用 .claude/notes/（保護分支豁免前綴），避免 branch-verify 介入
        self._stage(scratch_repo, {".claude/notes/img.png": b"\x89PNG\r\n\x1a\n\xff\xfe"})
        result = self._commit(scratch_repo)
        assert result.returncode == 0, result.stderr
        assert self._INFO + ".claude/notes/img.png" in result.stderr

    def test_non_utf8_text_file_reports_skip(self, scratch_repo):
        self._stage(scratch_repo, {".claude/references/l.md": "引用 W9-002 的分析".encode("big5") + b"\n"})
        result = self._commit(scratch_repo)
        assert result.returncode == 0, result.stderr
        assert self._INFO + ".claude/references/l.md" in result.stderr

    def test_utf8_text_gives_no_skip_message(self, scratch_repo):
        """對照：純文字不產生略過訊息。"""
        self._stage(scratch_repo, {".claude/references/ok.md": "一般內容。\n".encode()})
        result = self._commit(scratch_repo)
        assert result.returncode == 0
        assert self._INFO not in result.stderr

    @pytest.mark.parametrize("read", [
        lambda repo: hook_module._git_show(":img.png", repo),
        lambda repo: hook_module._get_added_text("img.png", repo),
    ], ids=["_git_show", "_get_added_text"])
    def test_each_reader_reports_skip_once(self, scratch_repo, capsys, read):
        """逐一直接呼叫：整體執行時同一檔會由多條路徑印出，分不出哪個呼叫點漏印。"""
        self._stage(scratch_repo, {"img.png": b"\x89PNG\r\n\x1a\n\xff\xfe"})
        assert read(scratch_repo) == ""
        assert capsys.readouterr().err == self._INFO + "img.png\n"

    def test_non_utf8_settings_json_still_denied(self, scratch_repo):
        self._stage(scratch_repo, {".claude/settings.json": b'{"k": "\xff\xfe"}\n'})
        result = self._commit(scratch_repo)
        assert result.returncode == 2
        assert "[settings-json-syntax]" in result.stderr


class TestDirectCommitHint:
    """保護分支上的直接提交提示會影響哪些套件。只改輸出，放行結果不變。"""

    _HINT = "[直接提交提示] 這次提交不經合併閘門，會影響套件："
    _UNDETERMINED = "無法判定受影響套件，照常放行："
    _RULE = ".claude/rules/core/a.md"

    @pytest.fixture()
    def repo(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        _run_git(["init", "-q", "-b", "main"], cwd=repo)
        _run_git(["config", "user.email", "test@example.com"], cwd=repo)
        _run_git(["config", "user.name", "Test"], cwd=repo)
        (repo / "README.md").write_text("x\n", encoding="utf-8")
        _run_git(["add", "README.md"], cwd=repo)
        _run_git(["commit", "-q", "-m", "baseline"], cwd=repo)
        return repo

    @pytest.fixture()
    def fake_uv(self, tmp_path):
        """假 uv：記下被呼叫過並以結束碼 2 結束。回傳 (bin 目錄, 標記檔)。"""
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        marker = tmp_path / "uv-called"
        script = bin_dir / "uv"
        script.write_text(f"#!/bin/sh\n: > '{marker}'\necho boom >&2\nexit 2\n", encoding="utf-8")
        script.chmod(0o755)
        return bin_dir, marker

    def _write(self, repo, rel, text="內容\n", stage=True):
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if stage:
            _run_git(["add", rel], cwd=repo)

    def _run(self, repo, command="git commit -m x", path_prefix=None):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo))
        if path_prefix:
            env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
        return subprocess.run(
            [sys.executable, str(HOOKS_DIR / "commit-stage-guard-gate-hook.py")],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command},
                              "cwd": str(repo)}),
            cwd=str(repo), capture_output=True, text=True, env=env,
        )

    def _context(self, result):
        if not result.stdout.strip():
            return ""
        return json.loads(result.stdout)["hookSpecificOutput"].get("additionalContext", "")

    def test_rule_file_on_main_hints_hooks_suite(self, repo):
        self._write(repo, self._RULE)
        result = self._run(repo)
        assert result.returncode == 0, result.stderr
        assert self._HINT + "hooks。" in self._context(result)

    def test_declared_docs_scope_hints_declared_suite(self, repo):
        self._write(repo, ".claude/project-integration/merge-gate.yaml",
                    'suites:\n  spec-check:\n    prefixes: ["docs/spec/"]\n    command: ["true"]\n',
                    stage=False)
        self._write(repo, "docs/spec/a.md")
        result = self._run(repo)
        assert result.returncode == 0, result.stderr
        assert self._HINT + "spec-check。" in self._context(result)

    @pytest.mark.parametrize("command", [
        "git add .claude/rules/core/a.md && git commit -m x",
        "git add .claude/rules && git commit -m x",
        "git -C {repo} add .claude/rules/core/a.md && git -C {repo} commit -m x",
    ], ids=["file", "directory", "dash-C"])
    def test_add_and_commit_in_one_command_hints(self, repo, command):
        self._write(repo, self._RULE, stage=False)
        result = self._run(repo, command.format(repo=repo))
        assert result.returncode == 0, result.stderr
        assert self._HINT + "hooks。" in self._context(result)

    @pytest.mark.parametrize("case", ["ticket-only", "merge", "feature-branch"])
    def test_no_hint_and_no_subprocess(self, repo, fake_uv, case):
        bin_dir, marker = fake_uv
        if case == "ticket-only":
            self._write(repo, "docs/work-logs/v1/v1.0/v1.0.0/tickets/t.md")
        elif case == "feature-branch":
            _run_git(["checkout", "-q", "-b", "feat/x"], cwd=repo)
            self._write(repo, self._RULE)
        else:
            _run_git(["checkout", "-q", "-b", "side"], cwd=repo)
            self._write(repo, self._RULE)
            _run_git(["commit", "-q", "-m", "side"], cwd=repo)
            _run_git(["checkout", "-q", "main"], cwd=repo)
            _run_git(["merge", "-q", "--no-ff", "--no-commit", "side"], cwd=repo)
            assert (repo / ".git" / "MERGE_HEAD").is_file()
        result = self._run(repo, path_prefix=bin_dir)
        assert result.returncode == 0, result.stderr
        assert self._HINT not in result.stdout
        assert not marker.exists()

    def test_denied_commit_does_not_query(self, repo, fake_uv):
        bin_dir, marker = fake_uv
        self._write(repo, ".claude/tickets/a.md")
        result = self._run(repo, path_prefix=bin_dir)
        assert result.returncode == 2
        assert not marker.exists()

    def test_query_failure_allows_with_reason(self, repo, fake_uv):
        bin_dir, marker = fake_uv
        self._write(repo, self._RULE)
        result = self._run(repo, path_prefix=bin_dir)
        assert marker.exists()
        assert result.returncode == 0
        assert self._HINT not in result.stdout
        assert self._UNDETERMINED + "結束碼 2：boom" in result.stderr

    def test_broken_declaration_allows_with_reason(self, repo):
        self._write(repo, ".claude/project-integration/merge-gate.yaml", "suites: [\n", stage=False)
        self._write(repo, self._RULE)
        result = self._run(repo)
        assert result.returncode == 0, result.stderr
        assert self._HINT not in result.stdout
        assert self._UNDETERMINED in result.stderr
        assert "merge-gate.yaml" in result.stderr

    # 無法解析成路徑的 git add 引數：realpath 拋 ValueError（含 UnicodeEncodeError）
    _BAD_PATHS = pytest.mark.parametrize("bad", ["a\x00b", "a\ud800b"], ids=["nul", "surrogate"])

    @_BAD_PATHS
    def test_unresolvable_add_path_keeps_deny(self, repo, bad):
        self._write(repo, self._RULE, "引用 W9-002 的分析\n")
        result = self._run(repo, f"git add '{bad}' && git commit -m x")
        assert result.returncode == 2, result.stderr
        assert "reference-stability-rule8-guard" in result.stderr

    @_BAD_PATHS
    def test_unresolvable_add_path_allows_with_reason(self, repo, bad):
        self._write(repo, self._RULE)
        result = self._run(repo, f"git add '{bad}' && git commit -m x")
        assert result.returncode == 0, result.stderr
        assert result.stderr.count(self._UNDETERMINED) == 1

    def test_hint_exception_keeps_warn(self, repo, monkeypatch, capsys):
        def boom(paths, project_root):
            raise KeyError("boom")

        self._write(repo, ".claude/skills/x/SKILL.md")
        monkeypatch.setattr(hook_module, "_query_suites", boom)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": str(repo)}
        )))
        monkeypatch.chdir(repo)
        assert hook_module.main() == 0
        err = capsys.readouterr().err
        assert self._UNDETERMINED in err
        assert "WARN 級發現" in err

    def test_query_timeout_allows_with_reason(self, repo, monkeypatch, capsys):
        def timeout(paths, project_root):
            raise subprocess.TimeoutExpired("uv", 20)

        self._write(repo, self._RULE)
        monkeypatch.setattr(hook_module, "_query_suites", timeout)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
            {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": str(repo)}
        )))
        monkeypatch.chdir(repo)
        assert hook_module.main() == 0
        captured = capsys.readouterr()
        assert self._HINT not in captured.out
        assert self._UNDETERMINED in captured.err
