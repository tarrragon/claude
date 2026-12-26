"""
合併閘門各模組共用的底層：git 呼叫、常數、型別別名、狀態鎖與例外。不匯入其他 gate_ 模組。
"""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # .claude/，供 import lib
from lib import slot_gate  # noqa: E402

# 單一套件的逾時秒數（不含排隊時間，排隊由 run-with-timeout 的名額閘門處理）
SUITE_TIMEOUT_SECONDS = 3600
# 快照目錄（位於 .claude/worktrees/，已被 gitignore）
SNAPSHOT_DIR = ".claude/worktrees"
SNAPSHOT_PREFIX = "merge-gate-"
_GIT_TIMEOUT_SECONDS = 120
_FAILED_ITEMS_MAX = 20
_OUTPUT_TAIL_LINES = 15

SUITE_FLUTTER = "flutter"
SUITE_HOOKS = "hooks"
SUITE_SCRIPTS = "scripts"
SUITE_SKILL_PREFIX = "skill:"

# 宣告：套件名 -> {"prefixes": tuple, "files": tuple, "command": list, "artifacts": tuple[(path, generate)]}
Declaration = Optional[dict]

# (完整 argv, 工作目錄) -> (結束碼, 合併輸出)
SuiteRunner = Callable[[list, str], tuple]


def _git(args: list, repo: str):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, env=env, timeout=_GIT_TIMEOUT_SECONDS)


HANG_RC = -1000
HANG_STATUS = "無輸出卡住"
_PARTIAL_SUFFIX = ".partial"
_LAST_LINE_MAX_CHARS = 200
_LOG_FILE = ".claude/logs/worktree-merge.log"


@contextmanager
def _state_lock(state_path: Path) -> Iterator[None]:
    lock = state_path.with_name(state_path.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        slot_gate.lock_blocking(fd)
        yield
    finally:
        slot_gate.close_locked(fd)


class PeriodicStateError(ValueError):
    """定期全套件狀態檔存在但無法解析；呼叫端須落在保守一側。"""
