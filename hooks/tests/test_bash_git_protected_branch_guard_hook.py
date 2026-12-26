"""
Test: bash-git-protected-branch-guard-hook（0.2.1-W3-151 / 154 / 156）

驗證項目：
1. _contains_git_word: 便宜前置判斷（非 git 命令短路）
2. _find_write_invocations: git -C 形式 + 子 shell cd 形式兩種目標 repo 表達
3. _resolve_repo_root: 三態回傳（resolved / shell_expansion / unresolvable）
4. main() 整合行為：
   - 本專案內的 git 操作不被誤擋（含 git -C 指向本專案的形式、add-and-commit 串接）
   - 跨專案保護分支 + 非豁免 staged 檔案 → deny
   - 跨專案保護分支 + 全豁免 staged 檔案 → allow
   - 跨專案非保護分支 → allow
   - 非 git 命令不進入解析路徑（行為斷言，非計時斷言）
5. 0.2.1-W3-154 add-and-commit 串接繞道修復：
   - git add <非豁免檔> && git commit → deny（PreToolUse 時機 add 尚未執行，
     需從命令字串推導，而非只讀當下 staged 狀態）
   - git commit -a/-am/--all → fail-closed deny
   - git add 含萬用字元 / -A / . → fail-closed deny
   - git commit 帶明確 pathspec → 併入檔案集合判斷
   - 真正無變更的 commit（無 add、無 -a、無 staged）→ 仍放行
6. 0.2.1-W3-156 -C 目標 shell 展開語法繞道修復：
   - -C/cd 目標含 $/`` ` ``/~ → fail-closed deny（不分是否指向本專案，殘留限制）
   - -C 目標為不存在的字面絕對路徑 → 維持 fail-open（該命令本身會失敗）
   - pathspec 解析不再把 shell 重導向 token（2>&1 等）誤列為檔案

Source: ticket 0.2.1-W3-151（PC-V1-012 實例）、0.2.1-W3-154（add-and-commit 串接繞道）、
0.2.1-W3-156（-C 目標 shell 展開語法繞道）
"""

import io
import json
import subprocess
import sys
import importlib.util
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(HOOKS_DIR.parent))

_spec = importlib.util.spec_from_file_location(
    "bash_git_protected_branch_guard_hook",
    HOOKS_DIR / "bash-git-protected-branch-guard-hook.py",
)
hook_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_module)

_contains_git_word = hook_module.contains_git_word
_find_write_invocations = hook_module._find_write_invocations
_resolve_repo_root = hook_module._resolve_repo_root
build_bash_cross_repo_deny_message = hook_module.build_bash_cross_repo_deny_message


def _init_git_repo(path: Path, branch: str = "main") -> None:
    subprocess.run(["git", "init", "-q", "-b", branch], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)


def _stage_file(repo: Path, rel_path: str, content: str = "x") -> None:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    subprocess.run(["git", "add", rel_path], cwd=repo, check=True)


# ============================================================================
# _contains_git_word：便宜前置判斷
# ============================================================================


class TestContainsGitWord:
    def test_git_word_present(self):
        assert _contains_git_word("git -C /repo commit -m x") is True

    def test_no_git_word(self):
        assert _contains_git_word("ls -la && pytest tests/") is False

    def test_empty_command(self):
        assert _contains_git_word("") is False

    def test_git_as_substring_not_word_boundary(self):
        """'digit' 含 'git' 子字串但非獨立單詞，不應命中。"""
        assert _contains_git_word("echo digit") is False


# ============================================================================
# _find_write_invocations：兩種目標 repo 表達形式
# ============================================================================


def _invocation_keys(inv):
    """僅比對穩定的 repo_hint/subcmd 欄位（rest/scope_content 由個別測試檢查）。"""
    return {"repo_hint": inv["repo_hint"], "subcmd": inv["subcmd"]}


class TestFindWriteInvocations:
    def test_dash_c_form(self):
        invocations = _find_write_invocations('git -C /Users/x/repo commit -m "msg"')
        assert [_invocation_keys(i) for i in invocations] == [
            {"repo_hint": "/Users/x/repo", "subcmd": "commit"}
        ]
        assert invocations[0]["scope_content"] is None

    def test_dash_c_form_captures_args(self):
        """0.2.1-W3-154：args 用於後續推導 pathspec/flag（-a/-am/--all）。"""
        invocations = _find_write_invocations("git -C /repo commit -a")
        assert "-a" in invocations[0]["args"]

    def test_subshell_cd_form(self):
        invocations = _find_write_invocations('(cd /Users/x/repo && git commit -m "msg")')
        assert [_invocation_keys(i) for i in invocations] == [
            {"repo_hint": "/Users/x/repo", "subcmd": "commit"}
        ]
        assert invocations[0]["scope_content"] is not None

    def test_subshell_cd_semicolon_form(self):
        invocations = _find_write_invocations("(cd /Users/x/repo; git commit -m x)")
        assert [_invocation_keys(i) for i in invocations] == [
            {"repo_hint": "/Users/x/repo", "subcmd": "commit"}
        ]

    def test_dash_c_non_write_subcommand_no_match(self):
        """git -C <path> status 非 write 子命令，不命中。"""
        assert _find_write_invocations("git -C /Users/x/repo status") == []

    def test_no_c_no_subshell_cwd_implied_no_match(self):
        """cwd 隱含形式（無 -C、無子 shell cd）不解析，範疇邊界。"""
        assert _find_write_invocations('git commit -m "msg"') == []

    def test_plain_non_git_command_no_match(self):
        assert _find_write_invocations("ls -la") == []

    def test_subshell_without_cd_no_match(self):
        """子 shell 內無 cd（例如僅 git -C），不套用子 shell cd 規則（由 -C 規則涵蓋）。"""
        invocations = _find_write_invocations("(git -C /repo commit)")
        assert [_invocation_keys(i) for i in invocations] == [
            {"repo_hint": "/repo", "subcmd": "commit"}
        ]


# ============================================================================
# _resolve_repo_root：只接受絕對路徑
# ============================================================================


class TestResolveRepoRoot:
    """0.2.1-W3-156：回傳型別改為 (outcome, target_root) 三態。"""

    def test_relative_path_unresolvable(self):
        outcome, target_root = _resolve_repo_root("../sibling")
        assert outcome == "unresolvable"
        assert target_root is None

    def test_empty_unresolvable(self):
        outcome, target_root = _resolve_repo_root("")
        assert outcome == "unresolvable"
        assert target_root is None

    def test_absolute_path_resolves_to_repo_root(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        _init_git_repo(repo)
        sub = repo / "sub"
        sub.mkdir()
        # git -C 語意：路徑可指向 repo 內任意子目錄，仍解析回 repo 根
        outcome, target_root = _resolve_repo_root(str(sub))
        assert outcome == "resolved"
        assert Path(target_root).resolve() == repo.resolve()

    def test_nonexistent_absolute_path_unresolvable(self):
        """acceptance 3：不存在的字面絕對路徑維持 unresolvable（fail-open）。"""
        outcome, target_root = _resolve_repo_root("/nonexistent/path/xyz")
        assert outcome == "unresolvable"
        assert target_root is None

    def test_dollar_variable_shell_expansion(self):
        outcome, target_root = _resolve_repo_root("$T")
        assert outcome == "shell_expansion"
        assert target_root is None

    def test_dollar_variable_embedded_in_path_shell_expansion(self):
        outcome, target_root = _resolve_repo_root("/Users/$USER/project/blog")
        assert outcome == "shell_expansion"

    def test_backtick_command_substitution_shell_expansion(self):
        outcome, target_root = _resolve_repo_root("`pwd`/repo")
        assert outcome == "shell_expansion"

    def test_tilde_home_expansion_shell_expansion(self):
        outcome, target_root = _resolve_repo_root("~/project/blog")
        assert outcome == "shell_expansion"


# ============================================================================
# build_bash_cross_repo_deny_message
# ============================================================================


class TestBuildDenyMessage:
    def test_contains_target_repo_and_branch(self):
        msg = build_bash_cross_repo_deny_message(
            target_repo="/repo", target_branch="main", non_exempt_files=["src/x.py"]
        )
        assert "/repo" in msg
        assert "main" in msg
        assert "src/x.py" in msg

    def test_guides_worktree_add_not_checkout(self):
        for kwargs in ({"non_exempt_files": ["a.py"]}, {"non_exempt_files": [], "fail_closed": True}):
            msg = build_bash_cross_repo_deny_message(
                target_repo="/repo", target_branch="main", **kwargs
            )
            assert "checkout -b" not in msg
            assert "git -C /repo worktree add" in msg
            assert "派發位置判準（強制）" in msg

    def test_empty_non_exempt_files_shows_uncertain_note(self):
        msg = build_bash_cross_repo_deny_message(
            target_repo="/repo", target_branch="main", non_exempt_files=[]
        )
        assert "無法確認" in msg


# ============================================================================
# main() 整合行為
# ============================================================================


def _run_main(monkeypatch, capsys, input_dict):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(input_dict)))
    exit_code = hook_module.main()
    captured = capsys.readouterr()
    return exit_code, captured.out


class TestMainNonGitOrNonBash:
    def test_non_bash_tool_skipped(self, monkeypatch, capsys):
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Edit", "tool_input": {}}
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_non_git_bash_command_no_output(self, monkeypatch, capsys):
        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {"tool_name": "Bash", "tool_input": {"command": "pytest tests/ -q"}},
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_non_git_command_short_circuits_before_parsing(self, monkeypatch, capsys):
        """行為斷言（非計時斷言）：非 git 命令不應進入 _find_write_invocations 解析路徑。"""

        def _boom(command):
            raise AssertionError("非 git 命令不應進入解析路徑")

        monkeypatch.setattr(hook_module, "_find_write_invocations", _boom)
        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {"tool_name": "Bash", "tool_input": {"command": "npm install && npm test"}},
        )
        assert exit_code == 0
        assert out.strip() == ""


class TestMainHostRepoNeverBlocked:
    """不可回歸項：本專案內的正常 git 操作不被誤擋（含 git -C 指向本專案的形式）。"""

    def test_git_dash_c_pointing_to_host_repo_allowed(self, monkeypatch, capsys):
        host_root = str(hook_module.get_project_root())
        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {"command": f'git -C {host_root} commit -m "msg"'},
            },
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_git_commit_no_c_no_subshell_allowed(self, monkeypatch, capsys):
        """cwd 隱含形式（PM 日常最常見寫法）無法解析目標 repo，安全預設放行。"""
        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {"tool_name": "Bash", "tool_input": {"command": 'git commit -m "msg"'}},
        )
        assert exit_code == 0
        assert out.strip() == ""


class TestMainCrossRepoProtectedBranch:
    def test_non_exempt_staged_files_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        _stage_file(external, ".claude/skills/x/y.md")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {"command": f'git -C {external} commit -m "msg"'},
            },
        )
        assert exit_code == 0
        payload = json.loads(out)
        hso = payload["hookSpecificOutput"]
        assert hso["permissionDecision"] == "deny"
        reason = hso["permissionDecisionReason"]
        assert str(external) in reason
        assert ".claude/skills/x/y.md" in reason
        assert "main" in reason

    def test_all_staged_files_exempt_allowed(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        _stage_file(external, "README.md")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {"command": f'git -C {external} commit -m "msg"'},
            },
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_non_protected_branch_allowed(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="feat/wip")
        _stage_file(external, "src/x.py")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {"command": f'git -C {external} commit -m "msg"'},
            },
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_subshell_cd_form_denied(self, monkeypatch, capsys, tmp_path):
        """子 shell cd 形式與 git -C 形式行為一致（acceptance：兩種形式測試覆蓋）。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        _stage_file(external, "src/x.py")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {"command": f'(cd {external} && git commit -m "msg")'},
            },
        )
        assert exit_code == 0
        payload = json.loads(out)
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_no_staged_files_allowed(self, monkeypatch, capsys, tmp_path):
        """保護分支但無 staged 檔案（commit 本身會 no-op），允許。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {"command": f'git -C {external} commit -m "msg"'},
            },
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_nonexistent_target_repo_allowed(self, monkeypatch, capsys, tmp_path):
        """target repo 不存在（find_target_repo 回 None）：無法確認一律放行。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        exit_code, out = _run_main(
            monkeypatch,
            capsys,
            {
                "tool_name": "Bash",
                "tool_input": {
                    "command": 'git -C /nonexistent/path/xyz commit -m "msg"'
                },
            },
        )
        assert exit_code == 0
        assert out.strip() == ""


# ============================================================================
# 0.2.1-W3-154: add-and-commit 串接繞道修復
# ============================================================================
#
# 根因：舊版只讀「PreToolUse 評估當下」的 git diff --cached，串接命令中的
# git add 尚未執行、staged 為空，誤判為 no-op 而放行。新版改為從命令字串
# 額外推導 commit 完成後的完整檔案集合（commit pathspec + 同範圍 git add +
# 當下已 staged 三者聯集），無法靜態推導者 fail-closed。


class TestAddAndCommitChain:
    def test_add_non_exempt_file_then_commit_denied(self, monkeypatch, capsys, tmp_path):
        """PM 實測案例：git add <非豁免檔> && git commit 對外部保護分支應被攔截。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        (external / "content").mkdir()
        (external / "content" / "note.md").write_text("hi")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = (
            f'git -C {external} add content/note.md && '
            f'git -C {external} commit -m "msg"'
        )
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        hso = payload["hookSpecificOutput"]
        assert hso["permissionDecision"] == "deny"
        assert "content/note.md" in hso["permissionDecisionReason"]

    def test_add_exempt_file_then_commit_allowed(self, monkeypatch, capsys, tmp_path):
        """git add <豁免檔> && git commit：豁免檔案不受攔截。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        (external / "README.md").write_text("hi")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = (
            f'git -C {external} add README.md && git -C {external} commit -m "msg"'
        )
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_subshell_add_then_commit_denied(self, monkeypatch, capsys, tmp_path):
        """子 shell 形式的 add-and-commit 串接同樣受偵測。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        (external / "src").mkdir()
        (external / "src" / "x.py").write_text("hi")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'(cd {external} && git add src/x.py && git commit -m "msg")'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_host_repo_add_and_commit_chain_unaffected(self, monkeypatch, capsys):
        """acceptance 4：本專案內的 add-and-commit 串接不受影響（host repo 一律放行）。"""
        host_root = str(hook_module.get_project_root())
        command = (
            f'git -C {host_root} add docs/some-note.md && '
            f'git -C {host_root} commit -m "msg"'
        )
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""


class TestCommitAllFlagFailClosed:
    def test_commit_dash_a_denied(self, monkeypatch, capsys, tmp_path):
        """acceptance 2：git commit -a 對外部保護分支應被攔截（fail-closed）。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit -a -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_commit_dash_am_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit -am "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_commit_dash_dash_all_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit --all -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_host_repo_commit_dash_a_unaffected(self, monkeypatch, capsys):
        """host repo 的 -a 不受影響（host-repo skip 在 pending-files 推導之前）。"""
        host_root = str(hook_module.get_project_root())
        command = f'git -C {host_root} commit -a -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""


class TestUnenumerableAddFailClosed:
    def test_add_wildcard_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} add *.py && git -C {external} commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "無法" in payload["hookSpecificOutput"]["permissionDecisionReason"]

    def test_add_dash_capital_a_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} add -A && git -C {external} commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_add_dot_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} add . && git -C {external} commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_add_dot_slash_denied(self, monkeypatch, capsys, tmp_path):
        """0.2.1-W3-708 行為變化：統一 is_literal_pathspec_token 後，`./`
        亦視為廣域（原判準只檢查字面 `.`，未涵蓋 `./`，會被誤放行）。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} add ./ && git -C {external} commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_add_trailing_slash_directory_denied(self, monkeypatch, capsys, tmp_path):
        """0.2.1-W3-708 行為變化：尾斜線目錄（如 `src/`）亦視為廣域。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} add src/ && git -C {external} commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"


# ============================================================================
# 0.2.1-W3-708：無法安全 tokenize 時的明確失敗語意（fail-open，與既有
# 「cwd 隱含形式無法解析目標 repo」同一方向）
# ============================================================================


class TestUnparsableCommandFailOpen:
    def test_unparsable_command_with_c_target_allowed(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = 'git -C /some/repo commit -m "unterminated'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_unparsable_subshell_content_allowed(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = '(cd /some/repo && git commit -m "unterminated)'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""


class TestCommitExplicitPathspec:
    def test_commit_with_non_exempt_pathspec_denied(self, monkeypatch, capsys, tmp_path):
        """git commit <path> 明確 pathspec：併入檔案集合判斷。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        (external / "src").mkdir()
        (external / "src" / "x.py").write_text("hi")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit -m "msg" src/x.py'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "src/x.py" in payload["hookSpecificOutput"]["permissionDecisionReason"]

    def test_commit_with_exempt_pathspec_allowed(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        (external / "README.md").write_text("hi")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit -m "msg" README.md'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""


class TestTrueNoOpStillAllowed:
    def test_bare_commit_no_add_no_staged_allowed(self, monkeypatch, capsys, tmp_path):
        """acceptance 3：真正無變更的 commit 仍放行（無 add、無 -a、無 staged）。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit -m "empty"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""


# ============================================================================
# 內部推導函式單元測試（_determine_pending_files 及其輔助函式）
# ============================================================================

_parse_literal_paths = hook_module._parse_literal_paths
_parse_commit_pathspec = hook_module._parse_commit_pathspec
_ADD_UNENUMERABLE_FLAGS = hook_module._ADD_UNENUMERABLE_FLAGS


class TestParseLiteralPaths:
    """0.2.1-W3-708：改吃已 tokenize 過的 token 清單，不再自行 shlex.split。"""

    def test_simple_paths(self):
        assert _parse_literal_paths(["a.py", "b.py"], _ADD_UNENUMERABLE_FLAGS) == ["a.py", "b.py"]

    def test_dash_capital_a_unenumerable(self):
        assert _parse_literal_paths(["-A"], _ADD_UNENUMERABLE_FLAGS) is None

    def test_dot_unenumerable(self):
        assert _parse_literal_paths(["."], _ADD_UNENUMERABLE_FLAGS) is None

    def test_dot_slash_unenumerable(self):
        """統一 SSOT 後新增涵蓋：`./` 亦視為廣域（原判準只檢查字面 `.`）。"""
        assert _parse_literal_paths(["./"], _ADD_UNENUMERABLE_FLAGS) is None

    def test_colon_slash_unenumerable(self):
        """統一 SSOT 後新增涵蓋：`:/`（worktree 根目錄語意）亦視為廣域。"""
        assert _parse_literal_paths([":/"], _ADD_UNENUMERABLE_FLAGS) is None

    def test_trailing_slash_directory_unenumerable(self):
        """統一 SSOT 後新增涵蓋：尾斜線目錄（如 `src/`）亦視為廣域。"""
        assert _parse_literal_paths(["src/"], _ADD_UNENUMERABLE_FLAGS) is None

    def test_wildcard_unenumerable(self):
        assert _parse_literal_paths(["*.py"], _ADD_UNENUMERABLE_FLAGS) is None

    def test_flag_then_path(self):
        assert _parse_literal_paths(["-v", "a.py"], _ADD_UNENUMERABLE_FLAGS) == ["a.py"]


class TestParseCommitPathspec:
    """0.2.1-W3-708：改吃已 tokenize 過的 token 清單，不再自行 shlex.split。"""

    def test_message_only_no_pathspec(self):
        has_all, paths = _parse_commit_pathspec(["-m", "msg"])
        assert has_all is False
        assert paths == []

    def test_dash_a_flag(self):
        has_all, paths = _parse_commit_pathspec(["-a", "-m", "msg"])
        assert has_all is True
        assert paths is None

    def test_dash_am_combined_flag(self):
        has_all, paths = _parse_commit_pathspec(["-am", "msg"])
        assert has_all is True
        assert paths is None

    def test_dash_dash_all_flag(self):
        has_all, paths = _parse_commit_pathspec(["--all", "-m", "msg"])
        assert has_all is True
        assert paths is None

    def test_explicit_pathspec(self):
        has_all, paths = _parse_commit_pathspec(["-m", "msg", "src/x.py"])
        assert has_all is False
        assert paths == ["src/x.py"]

    def test_amend_not_treated_as_all(self):
        """--amend 不含 'a' 短 flag 語意，不應誤判為 stage-all。"""
        has_all, paths = _parse_commit_pathspec(["--amend", "--no-edit"])
        assert has_all is False
        assert paths == []

    def test_combined_short_flag_value_not_pathspec(self):
        """E2：-qm init 的 init 是訊息值，不是 pathspec。"""
        assert _parse_commit_pathspec(["-qm", "init"]) == (False, [])

    def test_combined_short_flag_with_real_pathspec(self):
        assert _parse_commit_pathspec(["-qm", "init", "--", "docs/x.md"]) == (
            False, ["docs/x.md"])

    def test_value_glued_after_flag_does_not_consume_next(self):
        """-mq：q 是黏著的訊息值，其後 token 仍是 pathspec。"""
        assert _parse_commit_pathspec(["-mq", "docs/x.md"]) == (False, ["docs/x.md"])
        assert _parse_commit_pathspec(["-mq"]) == (False, [])

    def test_am_still_stage_all(self):
        assert _parse_commit_pathspec(["-am", "msg"]) == (True, None)

    def test_split_redirection_digits_not_pathspec(self):
        """2>&1 被 tokenizer 切成 2 / >& / 1，數字不得列為 pathspec。"""
        invs = hook_module.find_git_invocations(
            "git commit -m msg docs/x.md 2>&1", {"commit"})
        assert invs is not None and len(invs) == 1
        assert _parse_commit_pathspec(list(invs[0].args)) == (False, ["docs/x.md"])
        add_invs = hook_module.find_git_invocations("git add -A 2>&1", {"add"})
        assert "2" not in add_invs[0].args and "1" not in add_invs[0].args

    def test_dot_pathspec_now_unenumerable(self):
        """統一 SSOT 後行為變化：原設計把 `.` 當成單一字面路徑加入 paths
        （未正確反映其『目錄樹』語意），統一後正確判定為無法列舉、
        fail-closed（見 ticket Solution 行為變化說明）。"""
        has_all, paths = _parse_commit_pathspec(["-m", "msg", "."])
        assert has_all is False
        assert paths is None


# ============================================================================
# 0.2.1-W3-156: -C 目標 shell 展開語法繞道修復
# ============================================================================
#
# 根因：舊版 _resolve_repo_root 對非絕對路徑字串（含未展開的 $VAR）一律回
# None，呼叫端一律視為「無法解析、安全放行」（fail-open）。這與同 hook 對
# pathspec 無法靜態列舉時採 fail-closed 的原則矛盾。新版區分「含 shell 展開
# 語法」（fail-closed）與「純粹無法解析的字面路徑」（維持 fail-open）。


class TestShellExpansionFailClosed:
    def test_dollar_variable_c_target_denied(self, monkeypatch, capsys, tmp_path):
        """PM 實測案例：git -C $T add x && git -C $T commit 應被攔截。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = 'git -C $T add x && git -C $T commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        hso = payload["hookSpecificOutput"]
        assert hso["permissionDecision"] == "deny"
        assert "$T" in hso["permissionDecisionReason"]
        assert "無法" in hso["permissionDecisionReason"]

    def test_backtick_command_substitution_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = 'git -C `pwd`/repo commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_tilde_expansion_denied(self, monkeypatch, capsys, tmp_path):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = 'git -C ~/project/blog commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_subshell_cd_dollar_variable_denied(self, monkeypatch, capsys, tmp_path):
        """子 shell cd 形式的變數目標同樣受偵測。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = '(cd $T && git commit -m "msg")'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_nonexistent_literal_absolute_path_still_allowed(self, monkeypatch, capsys, tmp_path):
        """acceptance 3：不存在的字面絕對路徑（不含展開語法）維持放行。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = 'git -C /nonexistent/absolute/path commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_host_repo_shell_expansion_target_documented_residual(
        self, monkeypatch, capsys, tmp_path
    ):
        """同命令以字面值賦值一次的變數目標依賦值結果判定（3.11.0-W1-812）。

        指向本專案時放行；跨 Bash 呼叫的變數（命令內無賦值）仍 fail-closed。
        """
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)
        command = f'T={host}; git -C $T commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""

    def test_variable_in_commit_message_not_c_target_unaffected(
        self, monkeypatch, capsys, tmp_path
    ):
        """變數出現在非 -C 目標位置（如 commit message）不觸發 shell 展開偵測；
        本專案內操作仍走既有 host-repo skip 放行（acceptance 4 的可行讀法）。
        """
        host_root = str(hook_module.get_project_root())
        command = f'git -C {host_root} add docs/note.md && git -C {host_root} commit -m "$MSG"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        assert out.strip() == ""


# ============================================================================
# 3.11.0-W1-812：同命令字面賦值解析目標 repo
# ============================================================================


class TestLiteralAssignmentTarget:
    @pytest.fixture
    def repos(self, monkeypatch, tmp_path):
        made = {}
        for name, branch in (("host", "main"), ("feat", "feat/x"), ("other", "main")):
            repo = tmp_path / name
            repo.mkdir()
            _init_git_repo(repo, branch=branch)
            made[name] = repo
        monkeypatch.setattr(hook_module, "get_project_root", lambda: made["host"])
        made["tmp"] = tmp_path
        return made

    def _reason(self, monkeypatch, capsys, command: str, repos):
        """回傳 deny 理由；放行時回傳 None。"""
        command = command.format(**{k: str(v) for k, v in repos.items()})
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        if not out.strip():
            return None
        hso = json.loads(out)["hookSpecificOutput"]
        assert hso["permissionDecision"] == "deny"
        return hso["permissionDecisionReason"]

    @pytest.mark.parametrize(
        "command",
        [
            "W={feat}; git -C $W commit -m x",
            "W={feat}; git -C ${{W}} commit -m x",
            'W="{feat}"; git -C "$W" commit -m x',
            "W={feat}; (cd $W && git commit -m x)",
            'W={feat}; (cd "$W" && git commit -m x)',
            "M={tmp}; W=$M/feat; git -C $W commit -m x",
            "W={feat}; git -C $W add a.py && git -C $W commit -m x",
        ],
    )
    def test_feature_branch_target_allowed(self, monkeypatch, capsys, repos, command):
        assert self._reason(monkeypatch, capsys, command, repos) is None

    @pytest.mark.parametrize(
        "command",
        [
            "W={other}; git -C $W commit -m x",
            "W={other}; (cd $W && git commit -m x)",
        ],
    )
    def test_protected_branch_target_denied_as_protected(
        self, monkeypatch, capsys, repos, command
    ):
        _stage_file(repos["other"], "a.py")
        reason = self._reason(monkeypatch, capsys, command, repos)
        assert "保護分支寫入被阻止（跨專案" in reason
        assert "a.py" in reason
        assert "無法靜態解析" not in reason

    @pytest.mark.parametrize(
        "command",
        [
            "W={other}; git -C $W add a.py && git -C $W commit -m x",
            "W={other}; git -C ${{W}} add a.py && git -C $W commit -m x",
            "W={other}; git -C {other} add a.py && git -C $W commit -m x",
        ],
    )
    def test_add_in_same_command_still_counted(self, monkeypatch, capsys, repos, command):
        reason = self._reason(monkeypatch, capsys, command, repos)
        assert "a.py" in reason

    @pytest.mark.parametrize(
        "command",
        [
            "git -C $W commit -m x",
            "W={feat}; W={other}; git -C $W commit -m x",
            "W=$(echo {feat}); git -C $W commit -m x",
            "git -C $W commit -m x; W={feat}",
            "false || W={feat}; git -C $W commit -m x",
            "for W in {feat}; do git -C $W commit -m x; done",
            "export W={feat}; git -C $W commit -m x",
            "W={feat} git -C $W commit -m x",
            "W={feat}; bash -c 'git -C $W commit -m x'",
            "W={tmp}/absent; git -C $W commit -m x",
            "W=feat; git -C $W commit -m x",
            "W={feat}; git -C $W -C {other} commit -m x",
            "W={feat}; git -C $W --git-dir={other}/.git commit -m x",
            "W={feat}; (cd $W && git --work-tree {other} --git-dir {other}/.git commit -m x)",
            "ln -s {other} {tmp}/late; W={tmp}/late; git -C $W commit -m x",
        ],
    )
    def test_uncertain_value_keeps_blocking(self, monkeypatch, capsys, repos, command):
        reason = self._reason(monkeypatch, capsys, command, repos)
        assert "無法靜態解析" in reason

    def test_existing_symlink_to_protected_repo_denied(self, monkeypatch, capsys, repos):
        (repos["tmp"] / "link").symlink_to(repos["other"])
        _stage_file(repos["other"], "a.py")
        reason = self._reason(
            monkeypatch, capsys, "W={tmp}/link; git -C $W commit -m x", repos
        )
        assert "a.py" in reason

    def test_expansion_is_logged(self, monkeypatch, capsys, repos, caplog):
        import logging

        monkeypatch.setattr(
            hook_module, "setup_hook_logging", lambda name: logging.getLogger("test-w812")
        )
        with caplog.at_level(logging.INFO, logger="test-w812"):
            self._reason(monkeypatch, capsys, "W={feat}; git -C $W commit -m x", repos)
        assert f"repo_hint_expanded raw=$W value={repos['feat']}" in caplog.text


class TestRedirectionTokenFiltering:
    def test_stderr_redirect_not_listed_as_file(self, monkeypatch, capsys, tmp_path):
        """acceptance 5：2>&1 等重導向 token 不應被解析為非豁免檔案。"""
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)

        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        (external / "src").mkdir()
        (external / "src" / "x.py").write_text("hi")

        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)

        command = f'git -C {external} commit -m "msg" src/x.py 2>&1'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": command}}
        )
        assert exit_code == 0
        payload = json.loads(out)
        reason = payload["hookSpecificOutput"]["permissionDecisionReason"]
        assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "src/x.py" in reason
        assert "2>" not in reason

    def test_redirection_token_unit(self):
        _is_shell_redirection_token = hook_module.is_shell_redirection_token
        assert _is_shell_redirection_token("2>&1") is True
        assert _is_shell_redirection_token(">") is True
        assert _is_shell_redirection_token(">>") is True
        assert _is_shell_redirection_token("<") is True
        assert _is_shell_redirection_token("&>") is True
        assert _is_shell_redirection_token("src/x.py") is False
        assert _is_shell_redirection_token("2") is False


class TestHasShellExpansionSyntaxUnit:
    def test_dollar(self):
        assert hook_module._has_shell_expansion_syntax("$T") is True

    def test_backtick(self):
        assert hook_module._has_shell_expansion_syntax("`pwd`") is True

    def test_tilde(self):
        assert hook_module._has_shell_expansion_syntax("~/x") is True

    def test_plain_absolute_path_false(self):
        assert hook_module._has_shell_expansion_syntax("/Users/x/repo") is False

    def test_empty_false(self):
        assert hook_module._has_shell_expansion_syntax("") is False


# ============================================================================
# scan=True（0.5.0-W1-120.7.9.3）：僅掃描命中的 git write 與位置命中同等處置
# ============================================================================


class TestScanModeE2:
    def _setup(self, monkeypatch, tmp_path, staged: bool):
        host = tmp_path / "host"
        host.mkdir()
        _init_git_repo(host)
        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external, branch="main")
        if staged:
            _stage_file(external, ".claude/skills/x/y.md")
        monkeypatch.setattr(hook_module, "get_project_root", lambda: host)
        return external

    def _deny(self, out: str) -> bool:
        if not out.strip():
            return False
        hso = json.loads(out)["hookSpecificOutput"]
        return hso["permissionDecision"] == "deny"

    def test_setsid_commit_denied_on_protected_branch(self, monkeypatch, capsys, tmp_path):
        external = self._setup(monkeypatch, tmp_path, staged=True)
        cmd = f'setsid git -C {external} commit -m "msg"'
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": cmd}}
        )
        assert exit_code == 0
        assert self._deny(out)

    def test_find_exec_commit_denied_on_protected_branch(self, monkeypatch, capsys, tmp_path):
        external = self._setup(monkeypatch, tmp_path, staged=True)
        cmd = f"find . -maxdepth 0 -exec git -C {external} commit -m msg \\;"
        _, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": cmd}}
        )
        assert self._deny(out)

    def test_setsid_commit_allowed_without_staged(self, monkeypatch, capsys, tmp_path):
        external = self._setup(monkeypatch, tmp_path, staged=False)
        cmd = f'setsid git -C {external} commit -m "msg"'
        _, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": cmd}}
        )
        assert not self._deny(out)

    def test_grep_quoted_text_allowed(self, monkeypatch, capsys, tmp_path):
        external = self._setup(monkeypatch, tmp_path, staged=True)
        cmd = f"grep 'git -C {external} commit' notes.txt"
        exit_code, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": cmd}}
        )
        assert exit_code == 0
        assert not self._deny(out)

    def test_mutation_without_scan_flips_to_allow(self, monkeypatch, capsys, tmp_path):
        external = self._setup(monkeypatch, tmp_path, staged=True)
        orig = hook_module.find_git_invocations
        monkeypatch.setattr(
            hook_module,
            "find_git_invocations",
            lambda command, subs, *a, **k: orig(command, subs),
        )
        cmd = f'setsid git -C {external} commit -m "msg"'
        _, out = _run_main(
            monkeypatch, capsys, {"tool_name": "Bash", "tool_input": {"command": cmd}}
        )
        assert not self._deny(out)


# ============================================================================
# 3.3.0-W1-204.1.3.5：情境 C（env=MAIN、cwd=linked worktree）的 host 判定
# ============================================================================


class TestScenarioCHostFollowsActionRoot:
    """host 以 payload.cwd 所屬 checkout 判定，而非 CLAUDE_PROJECT_DIR 指向的根。

    真實 linked worktree fixture；移除 HOOK_TEST_ISOLATION，
    CLAUDE_PROJECT_DIR 明確指向 MAIN 以重現情境 C。
    """

    _NON_EXEMPT = ".claude/skills/x/y.md"

    @pytest.fixture
    def repos(self, monkeypatch, tmp_path):
        main = tmp_path / "main_checkout"
        main.mkdir()
        _init_git_repo(main)
        (main / "README.md").write_text("r")
        subprocess.run(["git", "add", "README.md"], cwd=main, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main, check=True)
        wt = tmp_path / "wt_feat"
        wt2 = tmp_path / "wt_develop"
        subprocess.run(["git", "worktree", "add", "-q", "-b", "feat", str(wt)], cwd=main, check=True)
        subprocess.run(["git", "worktree", "add", "-q", "-b", "develop", str(wt2)], cwd=main, check=True)
        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external)
        for repo in (main, wt2, external):
            _stage_file(repo, self._NON_EXEMPT)
        monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
        return {"main": main, "wt": wt, "wt2": wt2, "external": external}

    def _decision(self, monkeypatch, capsys, target: Path, cwd: Path = None) -> str:
        payload = {
            "tool_name": "Bash",
            "tool_input": {"command": f'git -C {target} commit -m "msg"'},
        }
        if cwd is not None:
            payload["cwd"] = str(cwd)
        exit_code, out = _run_main(monkeypatch, capsys, payload)
        assert exit_code == 0
        if not out.strip():
            return "allow"
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"]

    def test_main_target_from_worktree_cwd_is_cross_repo_denied(self, repos, monkeypatch, capsys):
        """舊：allow（host 恆 MAIN）；新：deny（host=WT，MAIN 在 main 且有非豁免檔）。"""
        assert self._decision(monkeypatch, capsys, repos["main"], cwd=repos["wt"]) == "deny"

    def test_e1_old_host_source_flips_main_target_to_allow(self, repos, monkeypatch, capsys):
        """E1 對照：同 fixture 把 host 來源換回舊行為（env 優先），結果翻轉為 allow。"""
        monkeypatch.setattr(
            hook_module, "_resolve_host_root", lambda payload: str(hook_module.get_project_root())
        )
        assert self._decision(monkeypatch, capsys, repos["main"], cwd=repos["wt"]) == "allow"

    def test_external_repo_protected_commit_still_denied(self, repos, monkeypatch, capsys):
        """正向對照：跨 repo 保護分支 commit 在情境 C 下仍 deny。"""
        assert self._decision(monkeypatch, capsys, repos["external"], cwd=repos["wt"]) == "deny"

    def test_sibling_worktree_on_protected_branch_still_denied(self, repos, monkeypatch, capsys):
        """同 repo 另一 linked worktree 在保護分支：新舊皆 deny（方向 2 才會放寬，本修法不放寬）。"""
        assert self._decision(monkeypatch, capsys, repos["wt2"], cwd=repos["wt"]) == "deny"

    def test_own_worktree_target_allowed(self, repos, monkeypatch, capsys):
        """目標即 cwd 所在 worktree：新舊皆 allow。"""
        assert self._decision(monkeypatch, capsys, repos["wt"], cwd=repos["wt"]) == "allow"

    def test_user_main_checkout_daily_operation_unchanged(self, repos, monkeypatch, capsys):
        """env=MAIN、cwd=MAIN、-C MAIN：新舊皆 allow（用戶主 checkout 日常操作不受影響）。"""
        assert self._decision(monkeypatch, capsys, repos["main"], cwd=repos["main"]) == "allow"

    def test_missing_cwd_keeps_original_root_without_stderr(self, repos, monkeypatch, capsys):
        """payload 缺 cwd：沿用 get_project_root（MAIN），-C MAIN allow，且不新增 stderr。"""
        assert self._decision(monkeypatch, capsys, repos["main"], cwd=None) == "allow"
        assert capsys.readouterr().err == ""


# ============================================================================
# 主 checkout 改變 HEAD 的 checkout／switch
# ============================================================================


class TestMainCheckoutHeadChange:
    """本專案 repo 的主 checkout（git-dir 等於 common-dir）內，建立或切換到 main／master 以外的分支、
    detach、orphan 一律 deny；linked worktree、還原檔案、切回 main 放行。"""

    @pytest.fixture
    def repos(self, monkeypatch, tmp_path):
        main = tmp_path / "main_checkout"
        main.mkdir()
        _init_git_repo(main)
        (main / "README.md").write_text("r")
        subprocess.run(["git", "add", "README.md"], cwd=main, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=main, check=True)
        subprocess.run(["git", "branch", "feat/x"], cwd=main, check=True)
        wt = tmp_path / "wt_feat"
        subprocess.run(["git", "worktree", "add", "-q", "-b", "feat/wt", str(wt)], cwd=main, check=True)
        external = tmp_path / "external"
        external.mkdir()
        _init_git_repo(external)
        (external / "a.txt").write_text("a")
        subprocess.run(["git", "add", "a.txt"], cwd=external, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=external, check=True)
        monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=main, check=True, capture_output=True, text=True
        ).stdout.strip()
        return {"main": main, "wt": wt, "external": external, "sha": sha}

    def _run(self, monkeypatch, capsys, command: str, cwd: Path):
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
        exit_code, out = _run_main(monkeypatch, capsys, payload)
        assert exit_code == 0
        if not out.strip():
            return "allow", ""
        spec = json.loads(out)["hookSpecificOutput"]
        return spec["permissionDecision"], spec.get("permissionDecisionReason", "")

    @pytest.mark.parametrize("command", [
        "git checkout -b feat/new",
        "git checkout -B feat/new",
        "git switch -c feat/new",
        "git switch -C feat/new",
        "git switch --create feat/new",
        "git checkout feat/x",
        "git switch feat/x",
        "git checkout --detach",
        "git switch --detach",
        "git switch -d HEAD",
        "git checkout --orphan o",
        "git switch --orphan o",
        "git checkout -",
        "git fetch -q . && git checkout -b feat/new",
    ])
    def test_main_checkout_head_change_denied(self, repos, monkeypatch, capsys, command):
        """正向對照：主 checkout 內改變 HEAD 的形式全部 deny，訊息給 git worktree add"""
        decision, reason = self._run(monkeypatch, capsys, command, repos["main"])
        assert decision == "deny", command
        assert "git worktree add" in reason

    def test_checkout_sha_detach_denied(self, repos, monkeypatch, capsys):
        decision, _ = self._run(monkeypatch, capsys, f"git checkout {repos['sha']}", repos["main"])
        assert decision == "deny"

    @pytest.mark.parametrize("form", ["git -C {main} checkout -b y", "(cd {main} && git checkout -b y)"])
    def test_dash_c_or_subshell_into_main_from_worktree_denied(self, repos, monkeypatch, capsys, form):
        """cwd 在 linked worktree，但 -C 或子 shell cd 指向主 checkout：同樣 deny"""
        decision, _ = self._run(monkeypatch, capsys, form.format(main=repos["main"]), repos["wt"])
        assert decision == "deny"

    @pytest.mark.parametrize("command", [
        "git checkout main",
        "git switch main",
        "git checkout -- README.md",
        "git checkout HEAD -- README.md",
        "git checkout README.md",
        "git checkout .",
        "git checkout",
        "git status",
    ])
    def test_main_checkout_non_head_change_allowed(self, repos, monkeypatch, capsys, command):
        decision, _ = self._run(monkeypatch, capsys, command, repos["main"])
        assert decision == "allow", command

    def test_linked_worktree_branch_ops_allowed(self, repos, monkeypatch, capsys):
        for command in ("git checkout -b z", "git switch --detach", "git checkout feat/x"):
            decision, _ = self._run(monkeypatch, capsys, command, repos["wt"])
            assert decision == "allow", command

    def test_dash_c_into_worktree_from_main_allowed(self, repos, monkeypatch, capsys):
        decision, _ = self._run(monkeypatch, capsys, f"git -C {repos['wt']} checkout --detach", repos["main"])
        assert decision == "allow"

    def test_external_repo_main_checkout_not_checked(self, repos, monkeypatch, capsys):
        """範圍：只管本專案 repo 的主 checkout，其他 repo 不判定"""
        decision, _ = self._run(monkeypatch, capsys, f"git -C {repos['external']} checkout -b f", repos["main"])
        assert decision == "allow"

    def test_unknown_dir_fails_open(self, repos, monkeypatch, capsys):
        """目錄含變數無法靜態判定：放行（記日誌），不擋所有帶變數的命令"""
        decision, _ = self._run(monkeypatch, capsys, 'git -C "$X" checkout -b f', repos["main"])
        assert decision == "allow"

    def test_e1_same_command_main_vs_worktree(self, repos, monkeypatch, capsys):
        """E1：同一命令，cwd 在主 checkout deny、在 linked worktree allow"""
        assert self._run(monkeypatch, capsys, "git switch -c e1", repos["main"])[0] == "deny"
        assert self._run(monkeypatch, capsys, "git switch -c e1", repos["wt"])[0] == "allow"

    @pytest.fixture
    def old_git(self, monkeypatch):
        """模擬 git 2.30：--path-format=absolute 不報錯，把選項原樣印成第一行（rc=0）"""
        real = hook_module.run_git_command

        def fake(args, cwd=None, timeout=10):
            ok, out = real([a for a in args if not a.startswith("--path-format")], cwd=cwd, timeout=timeout)
            if ok and any(a.startswith("--path-format") for a in args):
                out = "--path-format=absolute\n" + out
            return ok, out

        monkeypatch.setattr(hook_module, "run_git_command", fake)

    def test_old_git_main_checkout_head_change_still_denied(self, repos, old_git, monkeypatch, capsys):
        """E2 正向對照：舊版 git 行為下，主 checkout 改 HEAD 仍 deny；linked worktree 仍 allow"""
        for command in ("git checkout -b feat/new", "git switch --detach", "git checkout feat/x"):
            assert self._run(monkeypatch, capsys, command, repos["main"])[0] == "deny", command
        assert self._run(monkeypatch, capsys, "git switch -c e2", repos["wt"])[0] == "allow"

    def test_git_dirs_resolves_relative_output(self, repos):
        """相對輸出（主 checkout 頂層回 .git）以目錄為基準 resolve，且不傳 --path-format"""
        main = repos["main"]
        git_dir, common = hook_module._git_dirs(str(main))
        assert git_dir == common == str((main / ".git").resolve())
        wt_dir, wt_common = hook_module._git_dirs(str(repos["wt"]))
        assert wt_dir != wt_common and wt_common == common
