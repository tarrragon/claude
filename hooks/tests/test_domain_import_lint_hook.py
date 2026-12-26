"""
Test: domain-import-lint-hook（ARCH-BAL-001 防護，ticket 0.1.0-W2-015）

0.2.1-W3-1232 ANA 盤點確認本 hook 為「執法型（PreToolUse:Bash，違規 exit 2
阻擋）+ tests/ 全目錄零提及」，本檔補上功能性測試；同 wave 另將本 hook 遷移
至 hook_utils 統一日誌（原完全無 setup_hook_logging/run_hook_safely，
hook-logs 落檔數為 0），本檔一併驗證遷移後落檔行為。

驗證項目：
1. is_commit_command：git commit / git merge 字串匹配判斷
2. scan_domain_imports：掃描 lib/domain/ 下違反 import 方向規則的行
3. main() 整合行為：
   - 非 Bash 工具短路（不觸發掃描）
   - Bash 但非 commit/merge 命令短路
   - CLAUDE_PROJECT_DIR 未設定時短路
   - 正常放行路徑（Bash + commit/merge 命令，domain 目錄無違規）
   - 觸發阻擋路徑（Bash + commit/merge 命令，domain 目錄含違規 import，
     exit 2 + stderr 含違規檔案位置與 ARCH-BAL-001 訊息）
4. hook_utils 遷移後可觀測性：main() 經 run_hook_safely 執行後，放行／
   阻擋兩分支皆實測 `.claude/hook-logs/domain-import-lint-hook/*.log`
   落檔，且 liveness 索引 `.claude/hook-logs/_liveness/<session>.jsonl`
   記錄本 hook 已進入（liveness 驗證方式）

Source: ticket 0.2.1-W3-1238（來源 ANA 0.2.1-W3-1232）
"""

import io
import json
import sys
import importlib.util
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(HOOKS_DIR.parent))

_spec = importlib.util.spec_from_file_location(
    "domain_import_lint_hook",
    HOOKS_DIR / "domain-import-lint-hook.py",
)
hook_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_module)

is_commit_command = hook_module.is_commit_command
scan_domain_imports = hook_module.scan_domain_imports
main = hook_module.main


def _make_domain_project(tmp_path: Path, dart_content: str = "") -> Path:
    """建立最小化假專案：lib/domain/foo.dart 內容為 dart_content（空字串則
    不建立檔案，模擬 domain 目錄存在但無檔案）。"""
    project_root = tmp_path / "fake_project"
    domain_dir = project_root / "lib" / "domain"
    domain_dir.mkdir(parents=True, exist_ok=True)
    if dart_content:
        (domain_dir / "foo.dart").write_text(dart_content, encoding="utf-8")
    return project_root


def _run_hook(
    monkeypatch,
    command: str,
    project_root: "Path | None" = None,
    tool_name: str = "Bash",
) -> int:
    """以 monkeypatch 模擬 stdin + CLAUDE_PROJECT_DIR，執行 main()。

    HOOK_TEST_ISOLATION=1 使 get_project_root()（供 setup_hook_logging 內部
    解析日誌根目錄使用）優先採用 CLAUDE_PROJECT_DIR，不受 pytest 進程實際
    cwd 是否位於 git linked worktree 影響（conftest.hook_project_env 同一
    逃生艙，見 lib/hook_base.py 優先級 0）。
    """
    payload = {"tool_name": tool_name, "tool_input": {"command": command}}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    if project_root is not None:
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project_root))
        monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")
    else:
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
        monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
    return main()


# ============================================================================
# is_commit_command
# ============================================================================


class TestIsCommitCommand:
    def test_git_commit_matches(self):
        assert is_commit_command('git commit -m "x"') is True

    def test_git_merge_matches(self):
        assert is_commit_command("git merge feature-branch") is True

    def test_unrelated_command_does_not_match(self):
        assert is_commit_command("git status") is False

    def test_empty_command(self):
        assert is_commit_command("") is False


# ============================================================================
# scan_domain_imports
# ============================================================================


class TestScanDomainImports:
    def test_no_domain_dir_returns_empty(self, tmp_path):
        assert scan_domain_imports(str(tmp_path)) == []

    def test_clean_domain_file_returns_empty(self, tmp_path):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter_balance/domain/entity.dart';\n"
        )
        assert scan_domain_imports(str(project_root)) == []

    def test_package_import_not_listed_by_full_scan(self, tmp_path):
        """套件名衍生樣式不在全量掃描內（只判定新增行）。"""
        project_root = _make_domain_project(
            tmp_path, "import 'package:other_app/data/repo.dart';\n"
        )
        assert scan_domain_imports(str(project_root)) == []

    def test_forbidden_flutter_import_detected(self, tmp_path):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        assert len(scan_domain_imports(str(project_root))) == 1

    def test_non_import_lines_ignored(self, tmp_path):
        """非 import 起始的行（含字面提及 forbidden pattern 的註解/字串）
        不應誤判。"""
        project_root = _make_domain_project(
            tmp_path,
            "// 不要 import 'package:flutter/material.dart';\n"
            "class Foo {}\n",
        )
        assert scan_domain_imports(str(project_root)) == []

    def test_line_matching_two_patterns_listed_twice(self, tmp_path):
        """同一行命中兩條規則時列兩次；抽出 match_forbidden_import 前後相同。"""
        line = "import 'package:flutter/a.dart'; import 'package:riverpod/b.dart';"
        project_root = _make_domain_project(tmp_path, line + "\n")
        assert scan_domain_imports(str(project_root)) == [f"  lib/domain/foo.dart:1: {line}"] * 2


class TestMatchForbiddenImport:
    def test_forbidden_line_matches_and_allowed_line_does_not(self):
        match = hook_module.match_forbidden_import
        assert match("import 'package:flutter/material.dart';")
        assert not match("import 'package:flutter_balance/domain/entity.dart';")


# ============================================================================
# main() 整合：短路路徑
# ============================================================================


class TestMainShortCircuit:
    def test_non_bash_tool_short_circuits(self, monkeypatch, tmp_path, capsys):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "x"',
            project_root=project_root,
            tool_name="Edit",
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_non_commit_command_short_circuits(self, monkeypatch, tmp_path, capsys):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        exit_code = _run_hook(monkeypatch, "git status", project_root=project_root)
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_missing_project_root_short_circuits(self, monkeypatch):
        exit_code = _run_hook(monkeypatch, 'git commit -m "x"', project_root=None)
        assert exit_code == 0


# ============================================================================
# main() 整合：正常放行路徑
# ============================================================================


class TestMainAllowPath:
    def test_commit_with_clean_domain_allowed(self, monkeypatch, tmp_path, capsys):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter_balance/domain/entity.dart';\n"
        )
        exit_code = _run_hook(monkeypatch, 'git commit -m "x"', project_root=project_root)
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_commit_with_no_domain_files_allowed(self, monkeypatch, tmp_path, capsys):
        project_root = _make_domain_project(tmp_path)
        exit_code = _run_hook(monkeypatch, 'git commit -m "x"', project_root=project_root)
        assert exit_code == 0
        assert capsys.readouterr().err == ""


# ============================================================================
# main() 整合：觸發阻擋路徑
# ============================================================================


class TestMainBlockPath:
    def test_commit_with_violation_denied(self, monkeypatch, tmp_path, capsys):
        project_root = _make_domain_project(
            tmp_path,
            "import 'package:flutter_riverpod/flutter_riverpod.dart';\n",
        )
        exit_code = _run_hook(monkeypatch, 'git commit -m "x"', project_root=project_root)
        assert exit_code == 2
        err = capsys.readouterr().err
        assert "domain-import-lint" in err
        assert "ARCH-BAL-001" in err
        assert "foo.dart:1" in err

    def test_merge_with_violation_denied(self, monkeypatch, tmp_path, capsys):
        project_root = _make_domain_project(
            tmp_path,
            "import 'package:flutter/widgets.dart';\n",
        )
        exit_code = _run_hook(monkeypatch, "git merge feature", project_root=project_root)
        assert exit_code == 2
        assert "flutter" in capsys.readouterr().err


# ============================================================================
# hook_utils 遷移後可觀測性：hook-logs 落檔 + liveness 索引
# ============================================================================


class TestHookLogsMigration:
    def test_allow_path_writes_log_file(self, monkeypatch, tmp_path):
        """遷移前本 hook 無 hook_utils logging，hook-logs 落檔數為 0；遷移後
        放行分支經 run_hook_safely 執行應可實測落檔。"""
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter_balance/domain/entity.dart';\n"
        )
        monkeypatch.setattr(
            sys,
            "stdin",
            io.StringIO(json.dumps(
                {"tool_name": "Bash", "tool_input": {"command": 'git commit -m "x"'}}
            )),
        )
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project_root))
        monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")

        exit_code = hook_module.run_hook_safely(main, "domain-import-lint-hook")
        assert exit_code == 0

        log_dir = project_root / ".claude" / "hook-logs" / "domain-import-lint-hook"
        log_files = list(log_dir.glob("*.log"))
        assert log_files, (
            f"預期 hook-logs 落檔，實際目錄：{list(log_dir.iterdir()) if log_dir.exists() else '不存在'}"
        )
        assert log_files[0].read_text(encoding="utf-8").strip() != ""

    def test_deny_path_also_writes_log_file(self, monkeypatch, tmp_path):
        """阻擋分支（exit 2）同樣應落日誌，確認遷移後阻擋路徑亦可觀測，
        非僅放行分支才寫日誌。"""
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        monkeypatch.setattr(
            sys,
            "stdin",
            io.StringIO(json.dumps(
                {"tool_name": "Bash", "tool_input": {"command": 'git commit -m "x"'}}
            )),
        )
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project_root))
        monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")

        exit_code = hook_module.run_hook_safely(main, "domain-import-lint-hook")
        assert exit_code == 2

        log_dir = project_root / ".claude" / "hook-logs" / "domain-import-lint-hook"
        log_files = list(log_dir.glob("*.log"))
        assert log_files
        content = log_files[0].read_text(encoding="utf-8")
        assert "阻擋" in content

    def test_liveness_index_recorded(self, monkeypatch, tmp_path):
        """run_hook_safely 於 main_func 執行前呼叫 mark_hook_entry，應在
        `.claude/hook-logs/_liveness/<session>.jsonl` 留下本 hook 已進入的
        訊號（liveness 驗證方式：比對此索引檔是否含本 hook 名稱，供確認
        hook 確實被 runtime 載入並執行，非僅函式層級驗證）。"""
        project_root = _make_domain_project(tmp_path)
        monkeypatch.setattr(
            sys,
            "stdin",
            io.StringIO(json.dumps(
                {"tool_name": "Bash", "tool_input": {"command": "git status"}}
            )),
        )
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project_root))
        monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")

        hook_module.run_hook_safely(main, "domain-import-lint-hook")

        liveness_dir = project_root / ".claude" / "hook-logs" / "_liveness"
        jsonl_files = list(liveness_dir.glob("*.jsonl"))
        assert jsonl_files, "預期 liveness 索引檔存在"
        entries = [
            json.loads(line)
            for line in jsonl_files[0].read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert any(e.get("hook") == "domain-import-lint-hook" for e in entries)


# ============================================================================
# 解析器判定（E2 正反向對照）與無法解析（None）處置
# ============================================================================


class TestParserJudgement:
    def test_dash_c_commit_hits(self):
        assert is_commit_command("git -C x commit -m y") is True

    def test_dash_c_merge_hits(self):
        assert is_commit_command("git -C x merge feature") is True

    def test_amend_still_hits(self):
        assert is_commit_command("git commit --amend -m y") is True

    def test_echo_commit_not_hit(self):
        assert is_commit_command("echo git commit") is False

    def test_echo_merge_not_hit(self):
        assert is_commit_command("echo git merge") is False

    def test_unparseable_returns_none(self):
        assert is_commit_command("git commit -m 'unclosed") is None

    def test_mutation_substring_would_miss_dash_c(self):
        """變異確認：舊的子字串判定對 git -C x commit 漏判，本測試證明對照有鑑別力。"""
        old = lambda c: "git commit" in c or "git merge" in c  # noqa: E731
        assert old("git -C x commit -m y") is False
        assert old("git -C x merge f") is False


class TestUnparseableDisposition:
    def _run(self, monkeypatch, tmp_path, parallel):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        monkeypatch.setattr(hook_module, "has_parallel_dispatch", lambda root: parallel)
        return _run_hook(monkeypatch, "git commit -m 'unclosed", project_root=project_root)

    def test_parallel_blocks(self, monkeypatch, tmp_path, capsys):
        assert self._run(monkeypatch, tmp_path, True) == 2
        assert "保守阻擋" in capsys.readouterr().err

    def test_non_parallel_warns_and_passes(self, monkeypatch, tmp_path, capsys):
        assert self._run(monkeypatch, tmp_path, False) == 0
        assert "提醒" in capsys.readouterr().err

    def test_dash_c_commit_with_violation_denied(self, monkeypatch, tmp_path):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        assert _run_hook(monkeypatch, "git -C x commit -m y", project_root=project_root) == 2

    def test_dash_c_merge_with_violation_denied(self, monkeypatch, tmp_path):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        assert _run_hook(monkeypatch, "git -C x merge f", project_root=project_root) == 2

    def test_has_parallel_dispatch_reads_state(self, tmp_path):
        assert hook_module.has_parallel_dispatch(tmp_path) is False


# ============================================================================
# scan 模式：僅掃描命中的呼叫比照無法解析（0.5.0-W1-120.7.9.2）
# ============================================================================

import pytest  # noqa: E402

_SCAN_ONLY = "find . -exec git commit -m x \\;"


class TestScanOnlyDisposition:
    def _run(self, monkeypatch, tmp_path, command, parallel):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        monkeypatch.setattr(hook_module, "has_parallel_dispatch", lambda root: parallel)
        return _run_hook(monkeypatch, command, project_root=project_root)

    def test_is_commit_command_scan_only_none(self):
        assert is_commit_command(_SCAN_ONLY) is None
        assert is_commit_command("taskset 1 git merge x") is None

    def test_parallel_blocks(self, monkeypatch, tmp_path, capsys):
        assert self._run(monkeypatch, tmp_path, _SCAN_ONLY, True) == 2
        assert "保守阻擋" in capsys.readouterr().err

    def test_non_parallel_warns_and_passes(self, monkeypatch, tmp_path, capsys):
        assert self._run(monkeypatch, tmp_path, _SCAN_ONLY, False) == 0
        assert "提醒" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "command", ["grep git commit notes.txt", "grep 'git commit' notes.txt", "man git-commit"]
    )
    def test_text_lookup_not_blocked_when_non_parallel(self, monkeypatch, tmp_path, command):
        assert self._run(monkeypatch, tmp_path, command, False) == 0

    def test_position_hit_unchanged(self, monkeypatch, tmp_path):
        assert self._run(monkeypatch, tmp_path, "git commit -m x", False) == 2
        assert self._run(monkeypatch, tmp_path, "git -C x merge f", True) == 2

    def test_mutation_without_scan_scan_only_slips_through(self, monkeypatch, tmp_path):
        """變異確認：移除 scan=True 後，僅掃描命中輸入並行期放行。"""
        orig = hook_module.find_git_invocations
        monkeypatch.setattr(
            hook_module, "find_git_invocations", lambda c, s, *a, **k: orig(c, s)
        )
        assert self._run(monkeypatch, tmp_path, _SCAN_ONLY, True) == 0


class TestNoDomainDirAllows:
    """專案沒有 lib/domain：沒有可保護的對象，連並行期的「無法解析」阻擋也略過。

    正向對照為上方並行期測試（_make_domain_project 建立 lib/domain，仍回 2）。
    """

    def _run(self, monkeypatch, tmp_path, command, parallel):
        monkeypatch.setattr(hook_module, "has_parallel_dispatch", lambda root: parallel)
        return _run_hook(monkeypatch, command, project_root=tmp_path)

    def test_unparseable_in_parallel_allowed_without_domain(self, monkeypatch, tmp_path, capsys):
        assert self._run(monkeypatch, tmp_path, "git commit -m 'unclosed", True) == 0
        assert capsys.readouterr().err == ""

    def test_commit_allowed_without_domain(self, monkeypatch, tmp_path):
        assert self._run(monkeypatch, tmp_path, "git commit -m x", True) == 0

    def test_unparseable_in_parallel_still_blocks_with_domain(self, monkeypatch, tmp_path):
        """正向對照：有 lib/domain 時，並行期無法解析仍阻擋。"""
        project_root = _make_domain_project(tmp_path)
        monkeypatch.setattr(hook_module, "has_parallel_dispatch", lambda root: True)
        assert _run_hook(monkeypatch, "git commit -m 'unclosed", project_root=project_root) == 2


class TestParseCauseMessages:
    def _run(self, monkeypatch, tmp_path, command, parallel):
        project_root = _make_domain_project(
            tmp_path, "import 'package:flutter/material.dart';\n"
        )
        monkeypatch.setattr(hook_module, "has_parallel_dispatch", lambda root: parallel)
        return _run_hook(monkeypatch, command, project_root=project_root)

    @pytest.mark.parametrize("parallel", [True, False])
    def test_tokenize_failure_message(self, monkeypatch, tmp_path, capsys, parallel):
        self._run(monkeypatch, tmp_path, "git commit -m 'unclosed", parallel)
        err = capsys.readouterr().err
        assert "未閉合引號" in err
        assert "非命令位置" not in err

    @pytest.mark.parametrize("parallel", [True, False])
    def test_scan_only_message(self, monkeypatch, tmp_path, capsys, parallel):
        self._run(monkeypatch, tmp_path, _SCAN_ONLY, parallel)
        err = capsys.readouterr().err
        assert "非命令位置" in err
        assert "未閉合引號" not in err


# ============================================================================
# 套件名衍生樣式：只擋相對 HEAD 的新增行
# ============================================================================

import subprocess  # noqa: E402

_DATA = "import 'package:other_app/data/repo.dart';"
_PRESENTATION = "import 'package:other_app/presentation/page.dart';"
_CORE_UI = "import 'package:other_app/core/ui/button.dart';"
_ALLOWED = "import 'package:other_app/domain/entity.dart';"
_THIRD_DATA = "import 'package:third_party/data/x.dart';"
_FLUTTER = "import 'package:flutter/material.dart';"
_FOO = "lib/domain/foo.dart"
_NOT_CHECKED = "讀不到套件名，套件名衍生的三條樣式本次未檢查"
_UNRESOLVED = "無法取得新增行，無法區分新增與存量"


def _git(root, *args):
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
         "-c", "core.hooksPath=/dev/null", *args],
        check=True, capture_output=True,
    )


def _write(root, rel, *lines):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def _commit_all(root):
    _git(root, "init", "-q", "-b", "fixture")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")


def _repo(root, *lines, pubspec="name: other_app\n", commit=True, rel=_FOO):
    """建 git repo（pubspec + 一個 domain 檔）並提交；回傳作用根。"""
    root.mkdir(parents=True, exist_ok=True)
    if pubspec is not None:
        (root / "pubspec.yaml").write_text(pubspec, encoding="utf-8")
    _write(root, rel, *lines)
    if commit:
        _commit_all(root)
    return root


def _exec(monkeypatch, capsys, root, command='git commit -m "x"'):
    capsys.readouterr()
    code = _run_hook(monkeypatch, command, project_root=root)
    out = capsys.readouterr()
    return code, out.out, out.err


def _context(stdout):
    payload = json.loads(stdout)["hookSpecificOutput"]
    assert "permissionDecision" not in payload
    return payload["additionalContext"]


def _log(root):
    files = (root / ".claude" / "hook-logs" / "domain-import-lint-hook").glob("*.log")
    return "".join(f.read_text(encoding="utf-8") for f in files)


class TestPackagePatternsAddedLinesOnly:
    @pytest.fixture
    def root(self, tmp_path):
        return tmp_path / "app"

    def test_existing_line_in_head_reminds_without_blocking(
        self, monkeypatch, capsys, root
    ):
        _repo(root, _DATA, _ALLOWED, _PRESENTATION)
        code, out, err = _exec(monkeypatch, capsys, root)
        assert (code, err) == (0, "")
        note = _context(out)
        assert "\n" not in note
        assert "提醒（不阻擋）" in note and "2 行" in note and f"{_FOO}:1" in note

    def test_no_stock_no_reminder(self, monkeypatch, capsys, root):
        _repo(root, _ALLOWED, _THIRD_DATA)
        assert _exec(monkeypatch, capsys, root) == (0, "", "")

    def test_added_line_blocked_and_stock_reminder_in_message(
        self, monkeypatch, capsys, root
    ):
        _repo(root, _DATA)
        _write(root, _FOO, _DATA, _PRESENTATION)
        code, out, err = _exec(monkeypatch, capsys, root)
        assert (code, out) == (2, "")
        assert f"  {_FOO}:2: {_PRESENTATION}" in err
        assert "1 行" in err and f"{_FOO}:1" in err

    def test_stock_reminder_logged(self, monkeypatch, capsys, root):
        _repo(root, _DATA)
        _exec(monkeypatch, capsys, root)
        assert "套件名樣式存量命中 1 行" in _log(root)

    @pytest.mark.parametrize("line", [_DATA, _PRESENTATION, _CORE_UI],
                             ids=["data", "presentation", "core-ui"])
    def test_added_unstaged_line_blocked(self, monkeypatch, capsys, root, line):
        _repo(root, _DATA, _ALLOWED)
        _write(root, _FOO, _DATA, _ALLOWED, line)
        code, _out, err = _exec(monkeypatch, capsys, root)
        assert code == 2
        assert f"  {_FOO}:3: {line}" in err
        assert f"{_FOO}:1: " not in err

    def test_added_staged_line_blocked(self, monkeypatch, capsys, root):
        _repo(root, _ALLOWED)
        _write(root, _FOO, _ALLOWED, _DATA)
        _git(root, "add", _FOO)
        code, _out, err = _exec(monkeypatch, capsys, root)
        assert code == 2 and f"{_FOO}:2: {_DATA}" in err

    def test_untracked_new_file_blocked(self, monkeypatch, capsys, root):
        _repo(root, _ALLOWED)
        _write(root, "lib/domain/bar.dart", _ALLOWED, _DATA)
        code, _out, err = _exec(monkeypatch, capsys, root)
        assert code == 2 and f"lib/domain/bar.dart:2: {_DATA}" in err

    def test_merge_command_uses_same_rule(self, monkeypatch, capsys, root):
        _repo(root, _DATA)
        code, out, _err = _exec(monkeypatch, capsys, root, "git merge feature")
        assert code == 0 and "提醒（不阻擋）" in _context(out)
        _write(root, "lib/domain/bar.dart", _DATA)
        assert _exec(monkeypatch, capsys, root, "git merge feature")[0] == 2

    def test_third_party_data_import_added_not_blocked(self, monkeypatch, capsys, root):
        _repo(root, _ALLOWED)
        _write(root, _FOO, _ALLOWED, _THIRD_DATA)
        assert _exec(monkeypatch, capsys, root)[0] == 0

    def test_base_pattern_existing_line_still_blocked(self, monkeypatch, capsys, root):
        _repo(root, _FLUTTER)
        code, _out, err = _exec(monkeypatch, capsys, root)
        assert code == 2 and f"{_FOO}:1: {_FLUTTER}" in err

    @pytest.mark.parametrize("pubspec", [None, "version: 1.0.0\n"],
                             ids=["no-pubspec", "no-name"])
    def test_no_package_name_reminds_check_skipped(
        self, monkeypatch, capsys, root, pubspec
    ):
        _repo(root, _ALLOWED, pubspec=pubspec)
        _write(root, _FOO, _ALLOWED, _DATA)
        code, out, err = _exec(monkeypatch, capsys, root)
        assert (code, err) == (0, "")
        note = _context(out)
        assert "\n" not in note and _NOT_CHECKED in note
        log = _log(root)
        assert "讀不到套件名，只判定不含套件名的樣式" in log
        assert "未檢查：讀不到套件名" in log

    def test_no_package_name_with_base_violation_blocked_and_notice_in_message(
        self, monkeypatch, capsys, root
    ):
        _repo(root, _FLUTTER, pubspec=None)
        code, out, err = _exec(monkeypatch, capsys, root)
        assert (code, out) == (2, "")
        assert f"{_FOO}:1: {_FLUTTER}" in err and _NOT_CHECKED in err

    def test_package_name_readable_no_skip_notice(self, monkeypatch, capsys, root):
        _repo(root, _ALLOWED)
        assert _exec(monkeypatch, capsys, root) == (0, "", "")

    def test_not_a_git_repo_package_hits_blocked(self, monkeypatch, capsys, root):
        _repo(root, _DATA, commit=False)
        code, out, err = _exec(monkeypatch, capsys, root)
        assert (code, out) == (2, "")
        assert f"{_FOO}:1: {_DATA}" in err
        assert _UNRESOLVED in err and "重試" in err
        log = _log(root)
        assert "取不到新增行" in log and "無法區分新增與存量 1 處" in log

    def test_git_failure_blocks_stock_lines(self, monkeypatch, capsys, root):
        _repo(root, _DATA)
        assert _exec(monkeypatch, capsys, root)[0] == 0
        monkeypatch.setattr(hook_module, "_added_domain_lines", lambda *a, **k: None)
        code, _out, err = _exec(monkeypatch, capsys, root)
        assert code == 2 and "無法取得新增行" in err

    def test_not_a_git_repo_without_package_hits_not_blocked(
        self, monkeypatch, capsys, root
    ):
        _repo(root, _THIRD_DATA, commit=False)
        assert _exec(monkeypatch, capsys, root) == (0, "", "")

    def test_block_log_states_both_counts(self, monkeypatch, capsys, root):
        _repo(root, _ALLOWED)
        _write(root, _FOO, _ALLOWED, _DATA)
        _exec(monkeypatch, capsys, root)
        assert (
            "全量掃描 0 處、相對 HEAD 新增行的套件名樣式 1 處、無法區分新增與存量 0 處"
            in _log(root)
        )

    def test_match_forbidden_import_with_package_name(self):
        match = hook_module.match_forbidden_import
        assert match(_DATA, "other_app") and not match(_DATA)
        assert not match(_THIRD_DATA, "other_app")
        assert match(_FLUTTER, "other_app")

    def test_no_consumer_package_literal_in_module(self):
        source = (HOOKS_DIR / "domain-import-lint-hook.py").read_text(encoding="utf-8")
        assert "flutter_" + "balance" not in source

    # 以下：git 輸出格式隨設定與路徑改變時，新增行仍須認得出來（認不出即
    # 落入存量而放行）。

    @pytest.mark.parametrize("key", ["diff.noprefix", "diff.mnemonicprefix"])
    def test_added_line_blocked_under_diff_prefix_config(
        self, monkeypatch, capsys, root, key
    ):
        _repo(root, _ALLOWED)
        _git(root, "config", key, "true")
        _write(root, _FOO, _ALLOWED, _DATA)
        assert _exec(monkeypatch, capsys, root)[0] == 2

    @pytest.mark.parametrize("name", ["訂單.dart", "has space.dart"])
    @pytest.mark.parametrize("tracked", [True, False], ids=["tracked", "untracked"])
    def test_added_line_blocked_in_special_filename(
        self, monkeypatch, capsys, root, name, tracked
    ):
        rel = f"lib/domain/{name}"
        _repo(root, _ALLOWED, rel=rel if tracked else _FOO)
        _write(root, rel, _ALLOWED, _DATA)
        code, _out, err = _exec(monkeypatch, capsys, root)
        assert code == 2 and f"{rel}:2: {_DATA}" in err

    def test_added_line_blocked_when_action_root_is_repo_subdirectory(
        self, monkeypatch, capsys, tmp_path
    ):
        repo = tmp_path / "mono"
        app = _repo(repo / "app", _ALLOWED, commit=False)
        _commit_all(repo)
        _write(app, _FOO, _ALLOWED, _DATA)
        code, _out, err = _exec(monkeypatch, capsys, app)
        assert code == 2 and f"{_FOO}:2: {_DATA}" in err
