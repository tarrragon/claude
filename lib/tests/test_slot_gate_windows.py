"""
slot_gate 的 Windows 分支（在 POSIX 上模擬）

模擬方式：重新載入一份 slot_gate，載入時 fcntl 不可 import、msvcrt 為替身，並把 sys.platform 設為 win32、
移除 os 內只在 POSIX 存在的名稱。替身只驗證分支與呼叫方式，不代表真實 Windows 核心的行為。
"""

import ctypes
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

import pytest

SLOT_GATE = Path(__file__).resolve().parents[1] / "slot_gate.py"
COMMAND = ["flutter", "test"]


class FakeMsvcrt(types.ModuleType):
    """以 inode 記錄持有者的 msvcrt.locking 替身；被他方持有時與真實版本同樣拋 PermissionError。"""

    LK_UNLCK, LK_LOCK, LK_NBLCK = 0, 1, 2

    def __init__(self):
        super().__init__("msvcrt")
        self.owners = {}

    def locking(self, fd, mode, nbytes):
        assert nbytes == 1
        assert os.lseek(fd, 0, os.SEEK_CUR) == 0, "鎖的是目前位置起算的位元組，位置須為 0"
        inode = os.fstat(fd).st_ino
        if mode == self.LK_UNLCK:
            if self.owners.get(inode) != fd:
                raise PermissionError(13, "not locked by this fd")
            del self.owners[inode]
        elif mode == self.LK_NBLCK:
            if inode in self.owners:
                raise PermissionError(13, "locked")
            self.owners[inode] = fd
        else:
            raise AssertionError(f"未預期的模式 {mode}")


class FakeKernel32:
    """OpenProcess 替身：alive／exited／denied 為 pid 集合，其餘 pid 視為不存在。"""

    def __init__(self, alive=(), exited=(), denied=()):
        self.alive, self.exited, self.denied = set(alive), set(exited), set(denied)
        self.last_error = 0
        self.open_handles = set()
        # 產品碼會對函式設 argtypes／restype，bound method 不接受屬性，故包成函式
        self.OpenProcess = lambda access, inherit, pid: self._open(access, pid)
        self.WaitForSingleObject = lambda handle, ms: 0 if handle in self.exited else 258
        self.CloseHandle = lambda handle: self.open_handles.discard(handle)

    def _open(self, access, pid):
        assert access == 0x00100000, "WaitForSingleObject 需要 SYNCHRONIZE 權限"
        assert self.OpenProcess.restype is ctypes.c_void_p, "handle 為指標寬度，預設 int 會截斷"
        if pid in self.alive | self.exited:
            self.open_handles.add(pid)
            return pid
        self.last_error = 5 if pid in self.denied else 87
        return None


@pytest.fixture()
def kernel32(monkeypatch):
    fake = FakeKernel32(alive={os.getpid()})
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, use_last_error=False: fake, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: fake.last_error, raising=False)
    return fake


def _load(name):
    spec = importlib.util.spec_from_file_location(name, SLOT_GATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def win(monkeypatch, tmp_path, kernel32):
    """模擬 Windows 載入的 slot_gate；os.kill 被呼叫即失敗（在 Windows 上會送出 Ctrl+C）。"""
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.setitem(sys.modules, "msvcrt", FakeMsvcrt())
    for name in ("O_NOFOLLOW", "getuid", "getloadavg"):
        monkeypatch.delattr(os, name)
    monkeypatch.setattr(sys, "platform", "win32")

    def forbidden(pid, sig):
        raise AssertionError(f"Windows 分支不得呼叫 os.kill({pid}, {sig})")

    monkeypatch.setattr(os, "kill", forbidden)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(tmp_path / "slots"))
    monkeypatch.delenv("CLAUDE_SLOT_HELD_BY", raising=False)
    return _load("slot_gate_win")


def test_acquire_excludes_others_until_release(win, capsys):
    """真的互斥：持有期間他方搶不到，釋放後搶得到，且全程沒有落入「略過閘門」的降級。"""
    hold, early = win.acquire_slot(COMMAND, lambda: None)
    assert early is None and hold is not None
    directory = win.slot_dir()
    assert json.loads(Path(hold.holder_path).read_text())["load"] == "不可得"
    assert win._all_slots_busy(directory) is True
    assert win._try_acquire(directory) is None
    hold.release()
    assert win._all_slots_busy(directory) is False
    again = win._try_acquire(directory)
    assert again is not None
    win.close_locked(again[0])
    assert "略過排隊" not in capsys.readouterr().err


def test_lock_blocking_waits_until_released(win, monkeypatch, tmp_path):
    path = tmp_path / "state.lock"
    first = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    second = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    win.lock_blocking(first)
    sleeps = []

    def release_on_third(_seconds):
        sleeps.append(1)
        assert len(sleeps) <= 3, "鎖已釋放仍搶不到"  # 解鎖退化時翻紅，不無限等待
        if len(sleeps) == 3:
            win.close_locked(first)

    monkeypatch.setattr(win.time, "sleep", release_on_third)
    win.lock_blocking(second)
    assert len(sleeps) == 3
    win.close_locked(second)


@pytest.mark.parametrize("group, gone", [("alive", False), ("denied", False), ("exited", True), (None, True)])
def test_pid_gone_uses_openprocess(win, kernel32, group, gone):
    """不呼叫 os.kill（fixture 會使其失敗）；無權限視為存在，已結束但 handle 未關者視為不存在。"""
    pid = 424240
    if group is not None:
        getattr(kernel32, group).add(pid)
    assert win._pid_gone(pid) is gone
    assert kernel32.open_handles == set(), "handle 未關閉"


def test_os_kill_tripwire_is_effective(win, monkeypatch):
    """正向對照：同一個 fixture 下走 POSIX 分支會觸發 os.kill 的守衛，證明上面的測試有鑑別力。"""
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(AssertionError, match="os.kill"):
        win._pid_gone(424240)


def test_prepare_dir_skips_mode_check_only_on_windows(win, monkeypatch, tmp_path):
    """同一個 0o755 目錄：Windows 分支接受，POSIX 分支拒絕。"""
    loose = tmp_path / "loose"
    loose.mkdir()
    loose.chmod(0o755)
    win._prepare_dir(str(loose))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(win, "_owner_uid", lambda: loose.stat().st_uid)
    with pytest.raises(PermissionError):
        win._prepare_dir(str(loose))


def test_prepare_dir_still_rejects_symlink(win, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(PermissionError):
        win._prepare_dir(str(link))


def test_no_lock_module_skips_gate_visibly(monkeypatch, tmp_path, capsys):
    """fcntl 與 msvcrt 都沒有：可 import，取名額時寫一行 stderr 後略過，不拋例外。"""
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.setitem(sys.modules, "msvcrt", None)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(tmp_path / "slots"))
    module = _load("slot_gate_nolock")
    assert module.acquire_slot(COMMAND, lambda: None) == (None, None)
    assert "無法取得檔案鎖" in capsys.readouterr().err
