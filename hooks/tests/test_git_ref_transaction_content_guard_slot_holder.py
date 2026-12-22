"""
Test: reference-transaction 在合併閘門持有名額期間阻擋非豁免檔推進 target（3.9.0-W1-087）。

阻擋條件五項皆成立：更新 refs/heads/<holder.target>、holder 為 merge-gate 且 pid 存活、
holder.cwd 的 git common dir 等於本次交易 repo 的 common dir、
本程序 CLAUDE_SLOT_HELD_BY 不等於 holder pid、新 commit 的 diff 有路徑在豁免清單外。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from .test_git_ref_transaction_content_guard import (  # noqa: F401  (fixture 須在本模組命名空間)
    HOOKS_DIR,
    _baseline_template,
    _capture,
    _clone_baseline,
    _make_dangling_commit,
    scratch_repo,
)

ESCAPE_ENV = "MERGE_GATE_HOLDER_BYPASS_REASON"
EXEMPT_PATH = "docs/work-logs/v3/v3.9/v3.9.0/tickets/3.9.0-W1-001.md"
NON_EXEMPT_PATH = "src/app.py"
HOLDER_PID = os.getpid()  # 本測試程序必定存活


def _write_holder(slot_dir, cwd, pid=HOLDER_PID, command=("merge-gate", "feat/x"), target="integration"):
    slot_dir.mkdir(exist_ok=True)
    info = {"pid": pid, "cwd": str(cwd), "command": list(command), "started": "t", "estimate": 1.0}
    if target is not None:
        info["target"] = target
    (slot_dir / "heavy-slot-0.holder.json").write_text(json.dumps(info), encoding="utf-8")


def _run(repo, slot_dir, rel_path, extra_env=None, ref="refs/heads/integration"):
    base = _capture(["rev-parse", "HEAD"], cwd=repo)
    new = _make_dangling_commit(repo, base, rel_path, "content\n")
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
           "CLAUDE_SLOT_LOCK_DIR": str(slot_dir), "HOME": str(slot_dir.parent)}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, str(HOOKS_DIR / "git-ref-transaction-content-guard.py"), "prepared"],
        input=f"{base} {new} {ref}\n", cwd=str(repo), capture_output=True, text=True, env=env)


@pytest.fixture()
def slot_dir(tmp_path):
    return tmp_path / "slots"


def test_blocks_non_exempt_when_gate_holds_target(scratch_repo, slot_dir):
    """對照 B：holder 與交易同 repo，非豁免檔直寫 target 被中止。"""
    _write_holder(slot_dir, scratch_repo)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 87, result.stderr
    assert "feat/x" in result.stderr
    assert ESCAPE_ENV in result.stderr


def test_allows_when_holder_in_other_repo(scratch_repo, slot_dir, tmp_path):
    """對照 A：名額由他 repo 的 merge-gate 持有，本 repo 推進放行（重現第一版誤攔 fixture repo 的情境）。"""
    other = tmp_path / "other-repo"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    _write_holder(slot_dir, other)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 0, result.stderr


def test_allows_other_repo_holder_when_hook_env_has_git_dir(scratch_repo, slot_dir, tmp_path):
    """對照 A 加 GIT_DIR：git 呼叫 hook 時帶交易 repo 的 GIT_DIR，解析 holder.cwd 不可繼承它。

    第二版在此情境把他 repo 的 holder 解析成交易 repo 而誤擋（001.6 閘門 skill:ticket 紅燈）。
    """
    other = tmp_path / "other-repo"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    _write_holder(slot_dir, other)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, {"GIT_DIR": str(scratch_repo / ".git")})
    assert result.returncode == 0, result.stderr


def test_blocks_same_repo_holder_when_hook_env_has_git_dir(scratch_repo, slot_dir):
    """對照 B 加 GIT_DIR：同 repo 的 holder 在 hook 環境帶 GIT_DIR 時仍阻擋。"""
    _write_holder(slot_dir, scratch_repo)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, {"GIT_DIR": str(scratch_repo / ".git")})
    assert result.returncode == 87, result.stderr


def test_blocks_when_holder_cwd_is_linked_worktree_of_same_repo(scratch_repo, slot_dir, tmp_path):
    """holder.cwd 是同 repo 的 linked worktree（common dir 相同）仍判定為持有。"""
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(scratch_repo), "worktree", "add", "-q", "-b", "wtb", str(wt)], check=True)
    _write_holder(slot_dir, wt)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 87, result.stderr


def test_missing_holder_cwd_allows_with_stderr(scratch_repo, slot_dir, tmp_path):
    """holder.cwd 不存在：視為不同 repo，放行並寫 stderr。"""
    _write_holder(slot_dir, tmp_path / "gone")
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 0, result.stderr
    assert "holder" in result.stderr


def test_allows_gate_itself(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, {"CLAUDE_SLOT_HELD_BY": str(HOLDER_PID)})
    assert result.returncode == 0, result.stderr


def test_allows_exempt_only_commit(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo)
    result = _run(scratch_repo, slot_dir, EXEMPT_PATH)
    assert result.returncode == 0, result.stderr


def test_allows_when_no_holder(scratch_repo, slot_dir):
    slot_dir.mkdir()
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 0, result.stderr


def test_allows_dead_holder_pid(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo, pid=2 ** 22 + 12345)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 0, result.stderr


def test_allows_non_merge_gate_holder(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo, command=("pytest", "tests"))
    assert _run(scratch_repo, slot_dir, NON_EXEMPT_PATH).returncode == 0


def test_allows_other_target_branch(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo, target="release")
    assert _run(scratch_repo, slot_dir, NON_EXEMPT_PATH).returncode == 0


def test_escape_hatch_with_reason_allows_and_logs(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, {ESCAPE_ENV: "緊急修復 main 紅燈"})
    assert result.returncode == 0, result.stderr
    assert "緊急修復 main 紅燈" in result.stderr


def test_escape_hatch_empty_reason_still_blocks(scratch_repo, slot_dir):
    _write_holder(slot_dir, scratch_repo)
    assert _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, {ESCAPE_ENV: "  "}).returncode == 87


def test_unreadable_holder_allows_with_stderr(scratch_repo, slot_dir):
    slot_dir.mkdir()
    (slot_dir / "heavy-slot-0.holder.json").write_text("{not json", encoding="utf-8")
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH)
    assert result.returncode == 0, result.stderr
    assert "holder" in result.stderr


@pytest.fixture()
def no_fcntl_env(tmp_path):
    """讓 hook 子程序無法 import fcntl（如 Windows）：以 sitecustomize 在啟動時擋下該模組。"""
    site = tmp_path / "no-fcntl"
    site.mkdir()
    (site / "sitecustomize.py").write_text("import sys\nsys.modules['fcntl'] = None\n", encoding="utf-8")
    return {"PYTHONPATH": str(site)}


def test_without_fcntl_no_holder_is_silent(scratch_repo, slot_dir, no_fcntl_env):
    """每次 commit 都會走到的情境：沒有持有者時放行，且不印檢查失敗。"""
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, no_fcntl_env)
    assert result.returncode == 0, result.stderr
    assert "閘門持有檢查失敗" not in result.stderr


def test_without_fcntl_still_blocks_when_gate_holds_target(scratch_repo, slot_dir, no_fcntl_env):
    """正向對照：上一個測試的安靜來自檢查真的執行，不是檢查被略過。"""
    _write_holder(slot_dir, scratch_repo)
    result = _run(scratch_repo, slot_dir, NON_EXEMPT_PATH, no_fcntl_env)
    assert result.returncode == 87, result.stderr
