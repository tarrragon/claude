"""合併閘門跑套件前後比對主 checkout 的 .claude/state：測試寫入真實狀態檔時判紅並列檔名。

正向對照：假套件在主 checkout 狀態目錄寫新檔、改既有檔、刪檔 -> 判紅並列檔名，ref 不推進。
反向對照：套件不碰狀態目錄 -> 判定不變（綠燈合併）。
排除清單：session 層 hook 隨時寫入的檔（STATE_WRITER_EXCLUDES）變動不判紅，清單外的檔照判。
套件執行器一律注入假的，fixture 為 tmp repo，不碰真實主 checkout。
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / ".claude"))

import merge_gate as mg  # noqa: E402
import worktree_manager as wm  # noqa: E402
import merge_cas as mc  # noqa: E402

HOOK_TEST = ".claude/hooks/tests/test_h.py"
MARKER = ".claude/state/last-session-start.marker"
POLLUTED = ".claude/state/framework-issue-todo-pending.json"


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def write(repo, rel, text):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_sleep", lambda _s: None)
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    write(r, ".claude/hooks/pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    write(r, HOOK_TEST, "def test_h():\n    assert True\n")
    write(r, ".gitignore", ".claude/state/\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feat", "main")
    write(r, HOOK_TEST, "def test_h():\n    assert 1 == 1\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "feat change")
    git(r, "checkout", "-q", "main")
    slots = tmp_path / "slots"
    slots.mkdir(mode=0o700)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(slots))
    monkeypatch.chdir(r)
    monkeypatch.setattr(wm, "get_project_root", lambda: str(r))
    monkeypatch.setattr(wm, "get_worktree_list", lambda: [])
    return r


def merge(repo, runner):
    gate = mg.MergeGate(str(repo), runner, periodic=None)
    return wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=gate)


def writing_runner(repo, effects):
    """綠燈的假套件；跑的過程中對主 checkout 做 effects（相對路徑 -> 內容，None 表刪除）。"""
    def run(argv, cwd):
        for rel, text in effects.items():
            if text is None:
                (repo / rel).unlink()
            else:
                write(repo, rel, text)
        return 0, "1 passed in 0.1s"
    return run


class TestStateWriteIsRed:
    def test_new_state_file_is_red_and_named(self, repo):
        """正向對照：套件在主 checkout 新建狀態檔 -> 判紅、列檔名、ref 不推進。"""
        old = git(repo, "rev-parse", "main")
        out = merge(repo, writing_runner(repo, {POLLUTED: "[1,2,3,4]"}))
        assert not out.ok
        assert "測試寫入了主 checkout 的狀態檔" in out.error
        assert "framework-issue-todo-pending.json" in out.error
        assert git(repo, "rev-parse", "main") == old

    def test_modified_existing_state_file_is_red(self, repo):
        write(repo, POLLUTED, "[]")
        out = merge(repo, writing_runner(repo, {POLLUTED: "[1]"}))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error

    def test_deleted_state_file_is_red(self, repo):
        write(repo, POLLUTED, "[]")
        out = merge(repo, writing_runner(repo, {POLLUTED: None}))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error

    def test_nested_state_file_is_red(self, repo):
        out = merge(repo, writing_runner(repo, {".claude/state/sub/x.json": "{}"}))
        assert not out.ok
        assert "sub/x.json" in out.error


class TestStateUntouched:
    def test_untouched_state_keeps_verdict(self, repo):
        """反向對照：套件不碰狀態目錄，既有狀態檔原樣 -> 綠燈合併。"""
        write(repo, POLLUTED, "[]")
        out = merge(repo, writing_runner(repo, {}))
        assert out.ok, out.error

    def test_no_state_dir_keeps_verdict(self, repo):
        out = merge(repo, writing_runner(repo, {}))
        assert out.ok, out.error


class TestConcurrentWriterExclusion:
    def test_excluded_marker_change_is_not_red(self, repo):
        """他線 SessionStart hook 隨時改寫的 marker 不讓閘門誤紅。"""
        write(repo, MARKER, "2026-01-01T00:00:00")
        out = merge(repo, writing_runner(repo, {MARKER: "2026-12-10T00:00:00"}))
        assert out.ok, out.error

    def test_excluded_marker_does_not_mask_other_file(self, repo):
        out = merge(repo, writing_runner(repo, {MARKER: "x", POLLUTED: "[1]"}))
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error
        assert "last-session-start.marker" not in out.error

    def test_red_suite_still_reports_state_write(self, repo):
        def run(argv, cwd):
            write(repo, POLLUTED, "[1]")
            return 1, "FAILED tests/test_h.py::test_h - assert False\n"
        out = merge(repo, run)
        assert not out.ok
        assert "framework-issue-todo-pending.json" in out.error
        assert "test_h.py" in out.error
