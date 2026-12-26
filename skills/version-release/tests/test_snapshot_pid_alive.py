"""快照建立程序的存活查詢：委由 slot_gate，Windows 上不可呼叫 os.kill。

Windows 的 os.kill(pid, 0) 等於送出 CTRL_C_EVENT。本檔以替換 slot_gate 的
平台判定模擬 Windows，未在實機執行。
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import version_release as vr  # noqa: E402
import lib  # noqa: E402
from lib import slot_gate  # noqa: E402


@pytest.fixture
def kill_calls(monkeypatch):
    """以記錄器取代 os.kill，回傳呼叫參數清單。"""
    calls = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: calls.append((pid, sig)))
    return calls


@pytest.mark.parametrize("gone, expected", [(True, False), (False, True)])
def test_windows_queries_without_os_kill(monkeypatch, kill_calls, gone, expected):
    queried = []
    monkeypatch.setattr(slot_gate, "_is_windows", lambda: True)
    monkeypatch.setattr(slot_gate, "_windows_pid_gone", lambda pid: queried.append(pid) or gone)

    assert vr._pid_alive(4321) is expected
    assert queried == [4321]
    assert kill_calls == []


def test_posix_branch_calls_os_kill(monkeypatch, kill_calls):
    """正向對照：記錄器在 POSIX 分支確實收得到呼叫。"""
    monkeypatch.setattr(slot_gate, "_is_windows", lambda: False)

    assert vr._pid_alive(4321) is True
    assert kill_calls == [(4321, 0)]


def test_exited_child_is_dead_and_current_process_is_alive():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()

    assert vr._pid_alive(child.pid) is False
    assert vr._pid_alive(os.getpid()) is True


def test_unimportable_slot_gate_counts_as_alive_and_warns(monkeypatch, capsys, kill_calls):
    monkeypatch.delattr(lib, "slot_gate")
    monkeypatch.setitem(sys.modules, "lib.slot_gate", None)

    assert vr._pid_alive(4321) is True
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("[version-release] 無法載入 slot_gate（")
    assert lines[0].endswith("），快照的建立程序一律視為存活")
    assert kill_calls == []
