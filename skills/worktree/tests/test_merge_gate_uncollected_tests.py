"""合併閘門擋下不屬任何套件收集範圍的 .claude/ 測試檔。

正向對照：含測試函式、位於套件收集範圍外的 test_*.py 判紅並列名，不跑任何套件。
放行對照：沒有測試函式、位於 tests/、位於 .claude/hooks/archived/、落在專案宣告套件範圍、刪除該檔。
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / ".claude"))

import merge_gate as mg  # noqa: E402

WITH_TEST = "def test_a():\n    assert True\n"
WITHOUT_TEST = "def helper():\n    return 1\n"
DECLARATION = (
    "suites:\n"
    "  xsuite:\n"
    "    prefixes: ['.claude/skills/x/']\n"
    "    command: ['true']\n"
)
BASE = {
    ".claude/skills/x/SKILL.md": "x\n",
    ".claude/skills/x/tests/test_base.py": WITH_TEST,
    ".claude/hooks/pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
    ".claude/hooks/tests/test_h.py": WITH_TEST,
}


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def commit_files(repo, files, message):
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def make_repo(tmp_path, monkeypatch):
    slots = tmp_path / "slots"
    slots.mkdir(mode=0o700)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(slots))

    def make(extra=None):
        repo = tmp_path / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "t")
        commit_files(repo, {**BASE, **(extra or {})}, "base")
        monkeypatch.chdir(repo)
        return repo

    return make


def run_gate(repo, base):
    calls = []

    def runner(argv, cwd):
        calls.append(argv)
        return 0, "1 passed in 0.1s"

    gate = mg.MergeGate(str(repo), runner, periodic=None)
    result = gate(git(repo, "rev-parse", "HEAD"), "refs/heads/main", base, 1)
    return result, calls


def change_and_run(repo, files):
    base = git(repo, "rev-parse", "HEAD")
    commit_files(repo, files, "change")
    return run_gate(repo, base)


@pytest.mark.parametrize("path", [
    ".claude/skills/x/scripts/test_a.py",
    ".claude/skills/x/archived/test_a.py",
], ids=["scripts_dir", "archived_outside_hooks"])
def test_uncollected_test_file_is_red(make_repo, path):
    result, calls = change_and_run(make_repo(), {path: WITH_TEST})
    assert not result.passed
    assert "[漏收測試]" in result.reason and path in result.reason
    assert mg.DECLARATION_PATH in result.reason
    assert calls == []


@pytest.mark.parametrize("path,text,base_extra", [
    (".claude/skills/x/scripts/test_a.py", WITHOUT_TEST, None),
    (".claude/skills/x/tests/test_a.py", WITH_TEST, None),
    (".claude/hooks/archived/test_a.py", WITH_TEST, None),
    (".claude/skills/x/scripts/test_a.py", WITH_TEST, {mg.DECLARATION_PATH: DECLARATION}),
], ids=["no_test_function", "in_tests_dir", "hooks_archived", "declared_scope"])
def test_other_test_files_pass(make_repo, path, text, base_extra):
    result, calls = change_and_run(make_repo(base_extra), {path: text})
    assert result.passed, result.reason
    assert calls


def test_deleting_uncollected_test_file_passes(make_repo):
    path = ".claude/skills/x/scripts/test_a.py"
    repo = make_repo({path: WITH_TEST})
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "rm", "-q", path)
    git(repo, "commit", "-q", "-m", "delete")
    result, calls = run_gate(repo, base)
    assert result.passed, result.reason
    assert calls
