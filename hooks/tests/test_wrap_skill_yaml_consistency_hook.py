"""
Unit tests for wrap-skill-yaml-consistency-hook.py

驗收項目：
  AC3 Version 非回退：YAML version 與 SKILL footer Version 各自 >= git HEAD（警告級）
  （AC1/AC2/AC4 與映射檔依賴已移除）

測試策略：
  - 直接 import hook module 測純函式（不需 stdin / settings.json）
  - 使用 tmp_path 建立 fake project root + 各檔案內容變體
"""

import ast
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def _additional_context(stdout: str) -> str:
    """解析 hook stdout 的 additionalContext；無輸出時返回空字串。"""
    if not stdout.strip():
        return ""
    specific = json.loads(stdout)["hookSpecificOutput"]
    assert specific["hookEventName"] == "PreToolUse"
    assert "permissionDecision" not in specific
    return specific.get("additionalContext", "")


# ============================================================================
# 動態載入 hook（檔名含 dash，無法直接 import）
# ============================================================================

HOOK_PATH = (
    Path(__file__).resolve().parents[2] / "skills" / "wrap-decision" / "hooks" / "wrap-skill-yaml-consistency-hook.py"
)


@pytest.fixture(scope="module")
def hook_module():
    spec = importlib.util.spec_from_file_location(
        "wrap_skill_yaml_consistency_hook", HOOK_PATH
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["wrap_skill_yaml_consistency_hook"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def logger():
    return MagicMock()


# ============================================================================
# AC3：Version 非回退檢查
# ============================================================================

class TestVersionNoRegress:
    def _setup_project(self, tmp_path: Path, yaml_content: str, skill_content: str):
        (tmp_path / ".claude" / "config").mkdir(parents=True)
        (tmp_path / ".claude" / "skills" / "wrap-decision").mkdir(parents=True)
        (tmp_path / ".claude" / "config" / "wrap-triggers.yaml").write_text(
            yaml_content, encoding="utf-8"
        )
        (tmp_path / ".claude" / "skills" / "wrap-decision" / "SKILL.md").write_text(
            skill_content, encoding="utf-8"
        )

    def test_no_git_history_no_warning(self, hook_module, logger, tmp_path):
        """當 git show 失敗（無 HEAD），返回空 warnings。"""
        self._setup_project(
            tmp_path,
            'version: "1.2.0"\n',
            "# SKILL\n\n**Version**: 2.3.0\n",
        )
        with patch.object(hook_module, "_git_show", return_value=None):
            warnings = hook_module.check_version_no_regress(tmp_path, logger)
        assert warnings == []

    def test_yaml_version_regress_warns(self, hook_module, logger, tmp_path):
        self._setup_project(
            tmp_path,
            'version: "1.0.0"\n',  # current
            "# SKILL\n\n**Version**: 2.3.0\n",
        )

        def fake_git_show(rev, rel_path, _root):
            if rel_path.endswith("wrap-triggers.yaml"):
                return 'version: "1.2.0"\n'  # HEAD higher
            return "# SKILL\n\n**Version**: 2.3.0\n"

        with patch.object(hook_module, "_git_show", side_effect=fake_git_show):
            warnings = hook_module.check_version_no_regress(tmp_path, logger)
        assert any("AC3" in w and "1.0.0" in w and "1.2.0" in w for w in warnings)

    def test_skill_footer_version_regress_warns(
        self, hook_module, logger, tmp_path
    ):
        self._setup_project(
            tmp_path,
            'version: "1.2.0"\n',
            "# SKILL\n\n**Version**: 2.0.0\n",  # current
        )

        def fake_git_show(rev, rel_path, _root):
            if rel_path.endswith("wrap-triggers.yaml"):
                return 'version: "1.2.0"\n'
            return "# SKILL\n\n**Version**: 2.3.0\n"  # HEAD higher

        with patch.object(hook_module, "_git_show", side_effect=fake_git_show):
            warnings = hook_module.check_version_no_regress(tmp_path, logger)
        assert any("AC3" in w and "SKILL.md" in w for w in warnings)

    def test_no_regress_no_warning(self, hook_module, logger, tmp_path):
        self._setup_project(
            tmp_path,
            'version: "1.3.0"\n',
            "# SKILL\n\n**Version**: 2.4.0\n",
        )

        def fake_git_show(rev, rel_path, _root):
            if rel_path.endswith("wrap-triggers.yaml"):
                return 'version: "1.2.0"\n'
            return "# SKILL\n\n**Version**: 2.3.0\n"

        with patch.object(hook_module, "_git_show", side_effect=fake_git_show):
            warnings = hook_module.check_version_no_regress(tmp_path, logger)
        assert warnings == []


# ============================================================================
# main() 判定：不讀映射檔；AC3 警告放行（正向對照）
# ============================================================================

class TestMainDecision:
    """main() 層判定：映射檔不再參與，僅 AC3 Version 回退警告（exit 0）。"""

    def _run_main(self, hook_module, tmp_path, file_rel, check_result=None, check_exc=None):
        payload = {
            "tool_name": "Edit",
            "tool_input": {"file_path": str(tmp_path / file_rel)},
        }
        check_mock = MagicMock(return_value=check_result or [], side_effect=check_exc)
        with patch.object(hook_module, "read_json_from_stdin", return_value=payload), \
             patch.object(hook_module, "get_target_root", return_value=tmp_path), \
             patch.object(hook_module, "setup_hook_logging", return_value=MagicMock()), \
             patch.object(hook_module, "check_version_no_regress", check_mock):
            return hook_module.main()

    def test_missing_alignment_no_alignment_output(self, hook_module, tmp_path, capsys):
        code = self._run_main(hook_module, tmp_path, hook_module.SKILL_REL_PATH)
        out = capsys.readouterr()
        assert code == 0
        assert "映射檔" not in out.err
        assert "映射檔" not in out.out

    def test_removed_alignment_symbols(self, hook_module):
        for name in ("load_alignment", "check_signal_orphan",
                     "check_keyword_orphan", "ALIGNMENT_REL_PATH"):
            assert not hasattr(hook_module, name)

    def test_version_regress_input_still_warns(self, hook_module, tmp_path, capsys):
        """正向對照：Version 回退輸入仍輸出 AC3 警告。"""
        code = self._run_main(
            hook_module, tmp_path, hook_module.SKILL_REL_PATH,
            check_result=["AC3 Version 回退：x"],
        )
        out = capsys.readouterr()
        assert code == 0
        context = _additional_context(out.out)
        assert "AC3 Version 回退" in context
        assert "映射檔" not in context
        assert "AC3 Version 回退" not in out.err

    def test_check_exception_allows(self, hook_module, tmp_path, capsys):
        code = self._run_main(
            hook_module, tmp_path, hook_module.SKILL_REL_PATH,
            check_exc=RuntimeError("boom"),
        )
        assert code == 0
        out = capsys.readouterr()
        assert "boom" in out.err
        assert out.out == ""

    def test_unwatched_file_skips(self, hook_module, tmp_path):
        code = self._run_main(hook_module, tmp_path, "docs/other.md")
        assert code == 0


# ============================================================================
# 公用工具：路徑正規化、版本提取
# ============================================================================

class TestUtilities:
    def test_is_watched_relative_path(self, hook_module, tmp_path):
        result = hook_module._is_watched(
            ".claude/config/wrap-triggers.yaml", tmp_path
        )
        assert result == ".claude/config/wrap-triggers.yaml"

    def test_is_watched_absolute_path(self, hook_module, tmp_path):
        abs_path = tmp_path / ".claude" / "config" / "wrap-triggers.yaml"
        abs_path.parent.mkdir(parents=True)
        abs_path.touch()
        result = hook_module._is_watched(str(abs_path), tmp_path)
        assert result == ".claude/config/wrap-triggers.yaml"

    def test_is_watched_unrelated_returns_none(self, hook_module, tmp_path):
        assert hook_module._is_watched("src/foo.py", tmp_path) is None

    def test_extract_yaml_version(self, hook_module):
        text = '# comment\nversion: "1.2.0"\nfoo: bar\n'
        assert hook_module._extract_yaml_version(text) == "1.2.0"

    def test_extract_yaml_version_unquoted(self, hook_module):
        text = "version: 2.0.5\n"
        assert hook_module._extract_yaml_version(text) == "2.0.5"

    def test_extract_yaml_version_missing(self, hook_module):
        assert hook_module._extract_yaml_version("foo: bar\n") is None

    def test_extract_skill_version_takes_last(self, hook_module):
        text = "\n".join(
            ["# Title"]
            + ["filler"] * 50
            + [
                "**Last Updated**: 2026",
                "**Version**: 2.3.0 — note",
                "**Source**: book",
            ]
        )
        assert hook_module._extract_skill_version(text) == "2.3.0"

    def test_extract_skill_version_missing(self, hook_module):
        assert hook_module._extract_skill_version("# title only\n") is None

    def test_semver_tuple(self, hook_module):
        assert hook_module._semver_tuple("1.2.3") == (1, 2, 3)
        assert hook_module._semver_tuple("  2.0.5  ") == (2, 0, 5)
        assert hook_module._semver_tuple("not-semver") is None
        assert hook_module._semver_tuple(None) is None


# ============================================================================
# get_target_root：以 file_path 所屬 checkout 為根（真實 git worktree，不 mock 根解析）
# ============================================================================

class TestTargetRoot:
    def _git(self, repo: Path, *args: str) -> None:
        import subprocess
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
            check=True, capture_output=True,
        )

    def _make(self, tmp_path: Path):
        """主 checkout（yaml 2.0.0 已 commit）+ worktree（磁碟上 yaml 改為 1.0.0，相對 HEAD 回退）。"""
        main_root, wt = tmp_path / "main", tmp_path / "wt"
        (main_root / ".claude" / "config").mkdir(parents=True)
        (main_root / ".claude" / "config" / "wrap-triggers.yaml").write_text(
            'version: "2.0.0"\n', encoding="utf-8")
        (main_root / "CLAUDE.md").write_text("x\n", encoding="utf-8")
        self._git(main_root, "init", "-q")
        self._git(main_root, "add", "-A")
        self._git(main_root, "commit", "-qm", "init")
        self._git(main_root, "worktree", "add", "-q", "-b", "wtb", str(wt))
        (wt / ".claude" / "config" / "wrap-triggers.yaml").write_text(
            'version: "1.0.0"\n', encoding="utf-8")
        return main_root, wt

    def _run(self, hook_module, monkeypatch, main_root: Path, file_path: Path) -> int:
        monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main_root))
        monkeypatch.chdir(main_root)
        payload = {"tool_name": "Edit", "tool_input": {"file_path": str(file_path)}}
        with patch.object(hook_module, "read_json_from_stdin", return_value=payload), \
             patch.object(hook_module, "setup_hook_logging", return_value=MagicMock()):
            return hook_module.main()

    def test_worktree_file_reads_worktree_yaml(self, hook_module, tmp_path, monkeypatch, capsys):
        """正向對照（E2）：session 在主 checkout、file_path 在 worktree，讀 worktree 的 yaml 並警告回退。
        改前（get_project_root 讀主 checkout，yaml 2.0.0 無回退）此輸入無任何警告。"""
        main_root, wt = self._make(tmp_path)
        code = self._run(hook_module, monkeypatch, main_root,
                         wt / ".claude" / "config" / "wrap-triggers.yaml")
        assert code == 0
        assert "AC3 Version 回退" in _additional_context(capsys.readouterr().out)

    def test_main_checkout_file_behavior_unchanged(self, hook_module, tmp_path, monkeypatch, capsys):
        """反向對照：file_path 在主 checkout 時讀主 checkout（2.0.0 = HEAD），無警告。"""
        main_root, _wt = self._make(tmp_path)
        code = self._run(hook_module, monkeypatch, main_root,
                         main_root / ".claude" / "config" / "wrap-triggers.yaml")
        assert code == 0
        out = capsys.readouterr()
        assert out.err == ""
        assert out.out == ""

    def test_other_repo_file_falls_back_to_session_root(self, hook_module, tmp_path, monkeypatch, capsys):
        """跨 repo：file_path 在他 repo 時回退 session 根；他 repo 的 yaml 不被讀（main 無回退，無警告）。"""
        main_root, _wt = self._make(tmp_path)
        other = tmp_path / "other"
        (other / ".claude" / "config").mkdir(parents=True)
        (other / ".claude" / "config" / "wrap-triggers.yaml").write_text(
            'version: "0.0.1"\n', encoding="utf-8")
        self._git(other, "init", "-q")
        code = self._run(hook_module, monkeypatch, main_root,
                         other / ".claude" / "config" / "wrap-triggers.yaml")
        assert code == 0
        assert capsys.readouterr().out == ""


# ============================================================================
# 子行程端到端：與 settings.json 註冊命令同形（uv run --quiet），真實 git repo
# ============================================================================

YAML_REL = ".claude/config/wrap-triggers.yaml"
SKILL_REL = ".claude/skills/wrap-decision/SKILL.md"
SUBPROCESS_TIMEOUT_SECONDS = 60
HEAD_YAML_VERSION = "1.2.0"
HEAD_SKILL_VERSION = "2.3.0"
NON_UTF8_BYTES = b"\xff\xfe\n"
# -S 停用 site-packages，保證 pyyaml 不可匯入
NO_SITE_COMMAND = [sys.executable, "-S"]
REGISTERED_COMMAND = ["uv", "run", "--quiet"]


def _yaml_bytes(version: str) -> bytes:
    return f'version: "{version}"\n'.encode()


def _skill_bytes(version: str) -> bytes:
    return f"# SKILL\n\n**Version**: {version}\n".encode()


def _run_subprocess(repo: Path, command: list, yaml_now: bytes, skill_now: bytes, target: str):
    """建立 HEAD 版本的暫存 repo，覆寫工作區版本後以子行程執行 hook。"""
    for rel, data in (
        (YAML_REL, _yaml_bytes(HEAD_YAML_VERSION)),
        (SKILL_REL, _skill_bytes(HEAD_SKILL_VERSION)),
    ):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_bytes(data)
    (repo / "CLAUDE.md").write_text("x\n", encoding="utf-8")
    git = TestTargetRoot()._git
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    (repo / YAML_REL).write_bytes(yaml_now)
    (repo / SKILL_REL).write_bytes(skill_now)

    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(repo))
    env.pop("HOOK_TEST_ISOLATION", None)
    payload = {"tool_name": "Edit", "tool_input": {"file_path": str(repo / target)}}
    result = subprocess.run(
        [*command, str(HOOK_PATH)],
        input=json.dumps(payload), cwd=repo, env=env,
        capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )
    # -s 執行時作為改前／改後對照紀錄
    print(f"rc={result.returncode} stdout={result.stdout!r} stderr={result.stderr!r}")
    for log in sorted(repo.glob(".claude/hook-logs/**/*.log")):
        for line in log.read_text(encoding="utf-8").splitlines():
            if "AC3" in line:
                print(f"log[{log.relative_to(repo)}] {line}")
    return result


@pytest.mark.parametrize("command", [REGISTERED_COMMAND, NO_SITE_COMMAND], ids=["uv", "no-site"])
class TestSubprocessOutput:
    @pytest.mark.parametrize(
        "yaml_version, skill_version, target, expected",
        [
            ("1.1.0", HEAD_SKILL_VERSION, YAML_REL, [(YAML_REL, "1.1.0", "1.2.0")]),
            (HEAD_YAML_VERSION, "2.0.0", SKILL_REL, [(SKILL_REL, "2.0.0", "2.3.0")]),
            ("1.1.0", "2.0.0", YAML_REL,
             [(YAML_REL, "1.1.0", "1.2.0"), (SKILL_REL, "2.0.0", "2.3.0")]),
        ],
        ids=["yaml-regress", "skill-regress", "both-regress"],
    )
    def test_regress_reaches_model(
        self, tmp_path, command, yaml_version, skill_version, target, expected
    ):
        result = _run_subprocess(
            tmp_path.resolve(), command,
            _yaml_bytes(yaml_version), _skill_bytes(skill_version), target,
        )
        assert result.returncode == 0
        context = _additional_context(result.stdout)
        lines = context.splitlines()
        assert lines[0] == f"[WRAP Consistency] 偵測到 {len(expected)} 項一致性警告："
        for line, (rel, current, head) in zip(lines[1:-1], expected):
            assert line.startswith("  - AC3 Version 回退：")
            assert rel in line and f"{current} < HEAD {head}" in line
        assert lines[-1] == "[WRAP Consistency] 建議：修正 version 使其不低於 git HEAD。"
        assert result.stderr == ""

    @pytest.mark.parametrize(
        "yaml_now, skill_now, target",
        [
            (_yaml_bytes(HEAD_YAML_VERSION), _skill_bytes(HEAD_SKILL_VERSION), YAML_REL),
            (_yaml_bytes("1.3.0"), _skill_bytes("2.4.0"), YAML_REL),
            (_yaml_bytes("1.1.0"), _skill_bytes(HEAD_SKILL_VERSION), "CLAUDE.md"),
        ],
        ids=["same-version", "higher-version", "unwatched-file"],
    )
    def test_no_regress_is_silent(self, tmp_path, command, yaml_now, skill_now, target):
        result = _run_subprocess(tmp_path.resolve(), command, yaml_now, skill_now, target)
        assert result.returncode == 0
        assert result.stdout == ""
        assert result.stderr == ""

    def test_check_exception_stays_on_stderr(self, tmp_path, command):
        result = _run_subprocess(
            tmp_path.resolve(), command,
            NON_UTF8_BYTES, _skill_bytes(HEAD_SKILL_VERSION), YAML_REL,
        )
        assert result.returncode == 0
        assert result.stdout == ""
        assert "check_version_no_regress 例外（放行）" in result.stderr


# ============================================================================
# 相依宣告：無未使用的匯入、PEP 723 不含 pyyaml
# ============================================================================

class TestDeclaredDependencies:
    def test_no_unused_imports(self):
        tree = ast.parse(HOOK_PATH.read_text(encoding="utf-8"))
        imported = {
            (alias.asname or alias.name).split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        used = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
        assert "re" in imported & used  # 正向對照：蒐集器確實看得到匯入與使用
        assert imported - used == set()

    def test_script_metadata_declares_no_dependencies(self):
        assert "# dependencies = []" in HOOK_PATH.read_text(encoding="utf-8").splitlines()
