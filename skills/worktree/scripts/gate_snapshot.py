"""
合併快照：建立、移除、清掃殘留快照，以及中斷訊號的處理。
"""

import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # .claude/，供 import lib
from lib import slot_gate  # noqa: E402

try:
    from .gate_common import SNAPSHOT_DIR, SNAPSHOT_PREFIX, _LOG_FILE, _git
except ImportError:
    from gate_common import SNAPSHOT_DIR, SNAPSHOT_PREFIX, _LOG_FILE, _git


def _remove_snapshot(repo: str, path: str) -> None:
    """移除快照；git 移除失敗時退回直接刪目錄，最後 prune 清掉登記。

    本函式在 merge_snapshot 的 finally 內執行。git 逾時或無法啟動時只記錄、不往外拋：
    finally 內穿出的例外會取代閘門本身的結果（綠燈、紅燈或原例外），使回報的原因錯誤。
    """
    _snapshot_git(["worktree", "remove", "--force", path], repo, "改以直接刪除目錄收尾")
    if os.path.lexists(path):
        shutil.rmtree(path, ignore_errors=True)
    _snapshot_git(["worktree", "prune"], repo, "快照的 worktree 登記可能殘留，可手動執行 git worktree prune")
    if os.path.lexists(path):
        _snapshot_warning(repo, f"快照未移除：{path}（請手動刪除後執行 git worktree prune）")


def _snapshot_git(args: list, repo: str, fallback: str) -> None:
    """執行快照清理用的 git 命令；逾時或無法啟動時記錄後回傳，不影響閘門結果。"""
    try:
        _git(args, repo)
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"快照清理 git {' '.join(args[:2])} 失敗（{exc}）；{fallback}")


def _snapshot_warning(repo: str, message: str) -> None:
    """快照清理失敗寫 stderr 與 worktree-merge.log；日誌寫入失敗只再警告一次。"""
    line = f"[合併閘門] WARNING：{message}"
    sys.stderr.write(line + "\n")
    try:
        log = Path(repo) / _LOG_FILE
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] worktree-merge 日誌寫入失敗：{exc}\n")


def _pid_is_dead(pid: int) -> bool:
    """pid 確定不存在才回傳 True；存活、無權限或無法判定一律視為存活。"""
    return slot_gate._pid_gone(pid)


def _sweep_dead_snapshots(repo: str) -> None:
    """清掃 SIGKILL 等不可攔截結束留下的快照：SNAPSHOT_PREFIX 開頭且尾段 pid 已死者。"""
    try:
        proc = _git(["worktree", "list", "--porcelain"], repo)
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"快照殘留清掃略過：git worktree list 失敗（{exc}）")
        return
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if not line.startswith("worktree "):
            continue
        path = line[len("worktree "):]
        name = Path(path).name
        pid_text = name.rsplit("-", 1)[-1]
        if name.startswith(SNAPSHOT_PREFIX) and pid_text.isdigit() and _pid_is_dead(int(pid_text)):
            _snapshot_warning(repo, f"清掃已死行程（pid {pid_text}）殘留的快照：{name}")
            _remove_snapshot(repo, path)


@contextmanager
def merge_snapshot(repo: str, commit: str) -> Iterator[str]:
    """建立合併 commit 的 detached worktree 快照；離開（成功、例外、中斷）時一律移除。"""
    parent = Path(repo) / SNAPSHOT_DIR
    parent.mkdir(parents=True, exist_ok=True)
    _sweep_dead_snapshots(repo)
    path = str(parent / f"{SNAPSHOT_PREFIX}{commit[:12]}-{os.getpid()}")
    try:
        proc = _git(["worktree", "add", "--detach", path, commit], repo)
        if proc.returncode != 0:
            raise RuntimeError(f"建立快照失敗：{proc.stderr.decode('utf-8', 'replace').strip()}")
        yield path
    finally:
        _remove_snapshot(repo, path)


@contextmanager
def _sigterm_as_interrupt() -> Iterator[None]:
    """SIGTERM 轉為 KeyboardInterrupt，使 finally 有機會移除快照；非主執行緒不處理。"""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def _raise(signum, _frame):
        raise KeyboardInterrupt(f"收到 {signal.Signals(signum).name}")

    # Windows 沒有 SIGHUP
    signals = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    previous = {sig: signal.signal(sig, _raise) for sig in signals}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
