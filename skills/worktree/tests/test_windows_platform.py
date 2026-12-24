"""
merge_gate 與 cleanup_command 的 Windows 分支（在 POSIX 上模擬）
"""

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import cleanup_command as cc  # noqa: E402
import merge_gate as mg  # noqa: E402

PID = 424240


@pytest.fixture()
def no_os_kill(monkeypatch):
    def forbidden(pid, sig):
        raise AssertionError(f"Windows 分支不得呼叫 os.kill({pid}, {sig})")

    monkeypatch.setattr(os, "kill", forbidden)


@pytest.mark.parametrize("module", ["merge_gate", "cleanup_command", "worktree_manager"])
def test_importable_without_fcntl(module):
    code = f"import sys; sys.modules['fcntl'] = None; sys.path.insert(0, {str(SCRIPTS)!r}); import {module}"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_sigterm_as_interrupt_without_sighup(monkeypatch):
    """沒有 SIGHUP 時仍攔 SIGTERM，離開後還原處理器。"""
    before = signal.getsignal(signal.SIGTERM)
    monkeypatch.delattr(signal, "SIGHUP")
    with pytest.raises(KeyboardInterrupt):
        with mg._sigterm_as_interrupt():
            signal.raise_signal(signal.SIGTERM)
    assert signal.getsignal(signal.SIGTERM) == before


@pytest.mark.parametrize("gone, text", [(True, "已不存在"), (False, "存活")])
def test_pid_queries_do_not_signal_on_windows(monkeypatch, no_os_kill, gone, text):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(mg.slot_gate, "_windows_pid_gone", lambda pid: gone, raising=False)
    assert mg._pid_is_dead(PID) is gone
    assert cc._lock_holder_alive(f"claude agent (pid {PID})") == f"pid {PID} {text}"


def test_os_kill_tripwire_is_effective(no_os_kill):
    """正向對照：POSIX 分支會觸發守衛，證明上面的測試有鑑別力。"""
    with pytest.raises(AssertionError, match="os.kill"):
        mg._pid_is_dead(PID)
    with pytest.raises(AssertionError, match="os.kill"):
        cc._lock_holder_alive(f"claude agent (pid {PID})")


def test_launch_detached_passes_windows_flags(monkeypatch, tmp_path):
    """Windows 的建立旗標存在時才帶入；POSIX 上須為 0，否則 Popen 會拋 ValueError。"""
    calls = []
    monkeypatch.setattr(mg.subprocess, "Popen", lambda *a, **kw: calls.append(kw["creationflags"]))
    mg.launch_detached(str(tmp_path))
    monkeypatch.setattr(mg.subprocess, "DETACHED_PROCESS", 0x8, raising=False)
    monkeypatch.setattr(mg.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200, raising=False)
    monkeypatch.setattr(mg.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    mg.launch_detached(str(tmp_path))
    # 整值相等：含 CREATE_NO_WINDOW 與 CREATE_NEW_PROCESS_GROUP，且不含 DETACHED_PROCESS
    assert calls == [0, 0x08000200]
