"""track commit 提交 hook 檔、tracking_schema.py 前的兩項檢查。

真實 git repo 與真實的兩支 hook 模組；只有 `uv` 換成假執行檔，由 fake-uv/ 下的檔案
決定結束碼與輸出，並把每次呼叫記在 calls，供斷言有沒有啟動子行程。
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from ticket_system.commands import track_commit as tc

TID = "0.5.0-W1-901"
VERSION = "0.5.0"
CLAUDE_DIR = Path(__file__).resolve().parents[3]

PLAIN = "src/a.py"
HOOK = ".claude/hooks/foo-hook.py"
HOOK_TEST = ".claude/hooks/tests/test_foo_hook.py"
UNTESTED_HOOK = ".claude/hooks/bar-hook.py"
SCHEMA_PY = ".claude/skills/doc/doc_system/core/tracking_schema.py"
SCHEMA_JSON = ".claude/skills/doc/doc_system/core/tracking_schema.json"
TEST_GATE = ".claude/hooks/hooks-test-gate-hook.py"
SCHEMA_GATE = ".claude/hooks/tracking-schema-json-staleness-guard-hook.py"

RETRY_TEXT = "請先重跑本命令"
REGEN_COMMAND = "doc schema export"

FAKE_UV = """#!/bin/sh
dir="{state}"
echo "$PWD $*" >> "$dir/calls"
case "$*" in
  *pytest*) cat "$dir/pytest.out"; exit "$(cat "$dir/pytest.rc")" ;;
  *) cat "$dir/schema.out"; exit "$(cat "$dir/schema.rc")" ;;
esac
"""


def _git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, check=True
    ).stdout.strip()


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class _Uv:
    """假 uv 的控制檔。"""

    def __init__(self, state):
        self.state = state
        state.mkdir()
        self.pytest(0, "1 passed in 0.01s")
        self.schema(0, {"v": 1})

    def pytest(self, rc, out):
        (self.state / "pytest.rc").write_text(str(rc))
        (self.state / "pytest.out").write_text(out + "\n")

    def schema(self, rc, data):
        (self.state / "schema.rc").write_text(str(rc))
        (self.state / "schema.out").write_text(json.dumps(data))

    @property
    def calls(self):
        path = self.state / "calls"
        return path.read_text().splitlines() if path.exists() else []


@pytest.fixture
def uv(tmp_path, monkeypatch):
    fake = _Uv(tmp_path / "fake-uv")
    binary = tmp_path / "bin" / "uv"
    binary.parent.mkdir()
    binary.write_text(FAKE_UV.format(state=fake.state))
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(binary.parent), prepend=":")
    return fake


@pytest.fixture
def repo(tmp_path, monkeypatch, uv):
    root = tmp_path / "repo"
    (root / ".claude" / "hooks").mkdir(parents=True)
    for rel in (TEST_GATE, SCHEMA_GATE):
        shutil.copy(CLAUDE_DIR.parent / rel, root / rel)
    shutil.copytree(CLAUDE_DIR / "lib", root / ".claude" / "lib",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"))
    for rel in (PLAIN, HOOK, UNTESTED_HOOK, SCHEMA_PY):
        _write(root, rel, "a = 1\n")
    _write(root, HOOK_TEST, "def test_x():\n    pass\n")
    _write(root, SCHEMA_JSON, json.dumps({"v": 1}))
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "core.hooksPath", str(root / ".git" / "hooks"))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    for rel in (PLAIN, HOOK, UNTESTED_HOOK, SCHEMA_PY):
        _write(root, rel, "a = 2\n")

    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")
    monkeypatch.setattr(tc, "load_ticket", lambda v, t: {"id": t, "type": "IMP"})
    monkeypatch.setattr(tc, "write_files", lambda t: ["src/", ".claude/"])
    monkeypatch.setattr(tc, "_resolve_repo_root", lambda w: str(w or root))
    monkeypatch.setattr(tc, "_cli_managed_paths", lambda *a: set())
    monkeypatch.setattr(tc, "_split_shared_append_files", lambda n, *a: (n, {}))
    monkeypatch.setattr(tc, "apply_attribution", lambda m, r: (m, None))

    # hook 模組會改 sys.path 並載入頂層套件 lib，測試後還原
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = {k: v for k, v in sys.modules.items() if k == "lib" or k.startswith("lib.")}
    yield root
    for name in [k for k in sys.modules if k == "lib" or k.startswith("lib.")]:
        del sys.modules[name]
    sys.modules.update(before)


def _commit(capsys, *files, worktree=None):
    args = argparse.Namespace(
        ticket_id=TID, message="m", files=list(files), worktree=worktree)
    rc = tc.execute_commit(args, VERSION)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _assert_rejected(repo, head, rc, out):
    assert rc == 1, out
    assert _git(repo, "rev-parse", "HEAD") == head
    assert "[OK] 已提交" not in out
    assert RETRY_TEXT not in out
    assert "不得改走 fallback" in out


def test_red_hook_test_blocks(repo, uv, capsys):
    uv.pytest(1, "FAILED test_foo_hook.py::test_x\n1 failed in 0.01s")
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys, HOOK)
    _assert_rejected(repo, head, rc, out)
    assert "test_foo_hook.py" in out and "測試紅燈" in out


def test_green_hook_test_commits(repo, uv, capsys):
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys, HOOK)
    assert rc == 0, out
    assert _git(repo, "rev-parse", "HEAD") != head
    # 測試在專案根執行，不沿用 CLI 行程的工作目錄
    assert [c.split()[0] for c in uv.calls] == [str(repo.resolve())]


def test_plain_file_starts_no_subprocess(repo, uv, capsys, monkeypatch):
    def _must_not_load(*_a):
        raise AssertionError("不應載入判定模組")

    monkeypatch.setattr(tc, "_load_gate_module", _must_not_load)
    rc, out, _err = _commit(capsys, PLAIN)
    assert rc == 0, out
    assert uv.calls == []


def test_untested_hook_commits_with_reminder(repo, uv, capsys):
    rc, _out, err = _commit(capsys, UNTESTED_HOOK)
    assert rc == 0
    assert "bar-hook.py" in err and "未受測試保護" in err
    assert uv.calls == []


def test_deleted_hook_is_not_judged(repo, uv, capsys):
    uv.pytest(1, "1 failed in 0.01s")
    (repo / HOOK).unlink()
    rc, out, _err = _commit(capsys, HOOK)
    assert rc == 0, out
    assert uv.calls == []


def test_stale_schema_json_blocks(repo, uv, capsys):
    uv.schema(0, {"v": 2})
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys, SCHEMA_PY)
    _assert_rejected(repo, head, rc, out)
    assert REGEN_COMMAND in out


def test_synced_schema_json_commits(repo, uv, capsys):
    rc, out, _err = _commit(capsys, SCHEMA_PY)
    assert rc == 0, out
    assert len(uv.calls) == 1


def test_schema_expected_value_unavailable_fails_open(repo, uv, capsys):
    uv.schema(3, {})
    rc, out, err = _commit(capsys, SCHEMA_PY)
    assert rc == 0, out
    assert "無法計算預期 schema" in err


# 舊版 hook：能載入、能建 logger，但沒有判定函式
_OLD_GATE = "import logging\nHOOK_NAME = 'old'\nsetup_hook_logging = logging.getLogger\n"


@pytest.mark.parametrize("body", ["raise RuntimeError('boom')\n", "raise SystemExit(0)\n", _OLD_GATE],
                         ids=["load-fails", "load-exits", "function-missing"])
def test_hook_judgement_unavailable_fails_closed(repo, uv, capsys, body):
    _write(repo, TEST_GATE, body)
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys, HOOK)
    _assert_rejected(repo, head, rc, out)
    assert "無法執行" in out


def test_schema_judgement_unavailable_fails_open(repo, uv, capsys):
    _write(repo, SCHEMA_GATE, "raise RuntimeError('boom')\n")
    rc, out, err = _commit(capsys, SCHEMA_PY)
    assert rc == 0, out
    assert "boom" in err


@pytest.mark.parametrize("gate,target", [(TEST_GATE, HOOK), (SCHEMA_GATE, SCHEMA_PY)])
def test_missing_gate_file_is_skipped_visibly(repo, uv, capsys, gate, target):
    (repo / gate).unlink()
    rc, out, err = _commit(capsys, target)
    assert rc == 0, out
    assert gate in err and "略過" in err


def test_both_blocks_are_reported_together(repo, uv, capsys):
    uv.pytest(1, "1 failed in 0.01s")
    uv.schema(0, {"v": 2})
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys, HOOK, SCHEMA_PY)
    _assert_rejected(repo, head, rc, out)
    assert "測試紅燈" in out and REGEN_COMMAND in out


def test_worktree_files_are_judged_in_the_worktree(repo, uv, capsys, tmp_path):
    """--worktree：以該 worktree 的檔案與測試判定，主 checkout 不受影響。"""
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "feat", str(wt))
    _write(wt, HOOK, "a = 3\n")
    uv.pytest(1, "1 failed in 0.01s")
    head = _git(wt, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys, HOOK, worktree=str(wt))
    _assert_rejected(wt, head, rc, out)
    assert uv.calls and all(c.split()[0] == str(wt.resolve()) for c in uv.calls)


def test_working_directory_restored(repo, uv, capsys):
    before = Path.cwd()
    _commit(capsys, HOOK)
    assert Path.cwd() == before
