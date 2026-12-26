"""track commit 對 reference-transaction 輸出的處理（真實 git repo 與真實 git hook）。

- 被 hook 中止：歸判準性、帶守衛訊息原文，不引導重跑或手動 CAS。
- 成功而 hook 寫了 stderr：加標頭後全文轉印，結束碼維持 0。
分類依據是 git 自己輸出的文字，故不 mock update-ref。
"""
import argparse
import os
import subprocess
import time

import pytest

from ticket_system.commands import track_commit as tc
from ticket_system.lib import git_ops, git_utils

TID = "0.5.0-W1-901"
VERSION = "0.5.0"
TARGET = "src/a.py"

RETRY_TEXT = "請先重跑本命令"
MANUAL_CAS_TEXT = "手動完成 CAS"
NO_UPDATE_REF_TEXT = "不要自行執行 update-ref"
RESUBMIT_TEXT = "以 ticket track commit 重新提交，不要重跑原本的寫入命令"
NO_FALLBACK_TEXT = "不得改走 fallback"
RELAY_HEADER = "[track commit] reference-transaction 輸出："

CONTENT_BLOCK = "[test-guard] 內容檢查命中：src/a.py"
# 格式照 git-ref-transaction-content-guard 的 _gate_holder_block_message：路徑以 list repr
# 列出，含 .lock 時與 git 撞鎖訊息的單引號路徑同形
LOCK_FILE = "uv.lock"
GATE_BLOCK = (
    "[git-ref-transaction-content-guard] 合併閘門持有名額中（持有者分支 feat/x，pid=1，"
    f"target=main），本次推進含豁免清單外路徑 ['{LOCK_FILE}']，會使閘門驗證結果過期。"
)
WARN_LINES = ("[test-guard] 提醒第一行", "  提醒第二行（縮排保留）")


def _git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, check=True
    ).stdout.strip()


def _install_hook(repo, body):
    hook = repo / ".git" / "hooks" / "reference-transaction"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f'#!/bin/sh\n[ "$1" = prepared ] || exit 0\n{body}\n', encoding="utf-8")
    hook.chmod(0o755)


def _install_rejecting_hook(repo, message):
    """中止交易的 hook；每次執行在 hook-runs 記一行，供斷言有無重試。"""
    (repo / ".git" / "hook-message").write_text(message + "\n", encoding="utf-8")
    _install_hook(repo, "echo run >> .git/hook-runs\ncat .git/hook-message >&2\nexit 1")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "core.hooksPath", str(root / ".git" / "hooks"))
    (root / TARGET).write_text("a = 1\n", encoding="utf-8")
    (root / LOCK_FILE).write_text("version = 1\n", encoding="utf-8")
    os.utime(root / LOCK_FILE, (0, 0))  # 早於殘骸鎖齡門檻：誤判為鎖時會附殘骸診斷
    _git(root, "add", TARGET, LOCK_FILE)
    _git(root, "commit", "-q", "-m", "init")
    (root / TARGET).write_text("a = 2\n", encoding="utf-8")

    monkeypatch.setattr(tc, "load_ticket", lambda v, t: {"id": t, "type": "IMP"})
    monkeypatch.setattr(tc, "write_files", lambda t: [TARGET])
    monkeypatch.setattr(tc, "_resolve_repo_root", lambda w: str(root))
    monkeypatch.setattr(tc, "_cli_managed_paths", lambda *a: set())
    monkeypatch.setattr(tc, "_split_shared_append_files", lambda n, *a: (n, {}))
    monkeypatch.setattr(tc, "apply_attribution", lambda m, r: (m, None))
    return root


def _commit(capsys):
    args = argparse.Namespace(ticket_id=TID, message="m", files=[TARGET], worktree=None)
    rc = tc.execute_commit(args, VERSION)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


@pytest.mark.parametrize("message", [CONTENT_BLOCK, GATE_BLOCK])
def test_hook_rejection_is_not_reported_as_environment_failure(repo, capsys, message):
    _install_rejecting_hook(repo, message)
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, _err = _commit(capsys)
    assert rc == 1
    assert _git(repo, "rev-parse", "HEAD") == head
    assert message in out
    assert NO_FALLBACK_TEXT in out
    assert RETRY_TEXT not in out
    assert MANUAL_CAS_TEXT not in out
    assert "[殘骸診斷]" not in out
    # 範圍判準的指引建議 set-where，對守衛拒絕不適用
    assert tc.CRITERIA_REJECTION_GUIDANCE not in out


def test_parallel_head_move_keeps_environment_guidance(repo, capsys, monkeypatch):
    """對照組：真實的 CAS 失敗（HEAD 在 update-ref 前被移動）維持環境性指引。"""
    real = git_ops._prevalidate_guard_env

    def move_head(*args):
        _git(repo, "commit", "-q", "--allow-empty", "-m", "並行提交")
        return real(*args)

    monkeypatch.setattr(git_ops, "_prevalidate_guard_env", move_head)
    rc, out, _err = _commit(capsys)
    assert rc == 1
    assert tc.ENVIRONMENT_FAILURE_GUIDANCE in out
    assert NO_UPDATE_REF_TEXT in out
    assert RESUBMIT_TEXT in out
    assert "重跑原命令即可" not in out
    assert MANUAL_CAS_TEXT not in out
    assert NO_FALLBACK_TEXT not in out


def test_hook_warning_is_relayed_on_success(repo, capsys):
    _install_hook(repo, "\n".join(f"echo '{ln}' >&2" for ln in WARN_LINES) + "\nexit 0")
    head = _git(repo, "rev-parse", "HEAD")
    rc, out, err = _commit(capsys)
    assert rc == 0
    assert _git(repo, "rev-parse", "HEAD") != head
    assert "[OK] 已提交" in out
    assert f"{RELAY_HEADER}\n" + "\n".join(WARN_LINES) in err


def test_silent_hook_prints_no_relay_header(repo, capsys):
    """對照組：hook 無輸出時不印標頭。"""
    _install_hook(repo, "exit 0")
    rc, out, err = _commit(capsys)
    assert rc == 0
    assert "[OK] 已提交" in out
    assert RELAY_HEADER not in out + err


@pytest.mark.parametrize("age_seconds", [0, 3600])
def test_hook_rejection_with_lock_path_is_not_lock_contention(repo, age_seconds):
    """守衛訊息含 .lock 路徑時不得當成鎖競爭：hook 只跑一次，錯誤為守衛原文。

    兩種檔齡對應誤判的兩條分支：較新者重試、較舊者附殘骸診斷。
    """
    mtime = time.time() - age_seconds
    os.utime(repo / LOCK_FILE, (mtime, mtime))
    _install_rejecting_hook(repo, GATE_BLOCK)
    result = git_ops.commit_files_isolated([TARGET], "m", cwd=str(repo))
    assert result["failure_kind"] == git_ops.FAILURE_HOOK_REJECTED
    assert result["error"] == f"{GATE_BLOCK}\nfatal: {git_ops._HOOK_REJECTION_TEXT}"
    runs = (repo / ".git" / "hook-runs").read_text(encoding="utf-8").splitlines()
    assert len(runs) == 1
    assert not git_utils._is_retryable_commit_failure(result["error"])
