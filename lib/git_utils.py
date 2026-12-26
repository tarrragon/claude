#!/usr/bin/env python3
"""
Git 操作共用工具

提供統一的 Git 命令執行和分支管理功能。
消除 branch-verify-hook.py, branch-status-reminder.py 等檔案中的重複程式碼。

主要功能:
- run_git_command: 執行 git 命令
- get_current_branch: 獲取當前分支
- get_project_root: 獲取專案根目錄
- FileStatus: 結構化檔案狀態資訊（高階 API）
- get_uncommitted_files: 獲取未提交變更的結構化資訊（高階 API）
- _get_uncommitted_status_lines: 獲取未提交變更狀態行（內部 API）
- get_worktree_list: 獲取 worktree 列表
- is_protected_branch: 檢查是否為保護分支
- is_allowed_branch: 檢查是否為允許編輯的分支
"""

import fnmatch
import os
import signal
import sys
import subprocess
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from dataclasses import dataclass


# ===== 分支配置常數 =====

# Worktree 輸出前綴長度（避免魔法數字）
WORKTREE_PREFIX_LEN = len("worktree ")  # 9
BRANCH_PREFIX_LEN = len("branch ")      # 7
REFS_HEADS_PREFIX = "refs/heads/"

# Git status --porcelain 格式常數
GIT_STATUS_CODE_LEN = 2  # porcelain 格式的狀態碼長度

# worktree list 排除清單（get_worktree_list exclude_main=True 時套用）
WORKTREE_EXCLUDED_BRANCHES = ("main", "master")

# 保護分支列表（支援 glob 模式）
PROTECTED_BRANCHES = [
    "main",
    "master",
    "develop",
    "release/*",
    "production",
]

# 允許編輯的分支模式
ALLOWED_BRANCHES = [
    "feat/*",
    "feature/*",
    "fix/*",
    "hotfix/*",
    "bugfix/*",
    "chore/*",
    "docs/*",
    "refactor/*",
    "test/*",
]

# ===== 共用 index 裸操作可觀測性 tripwire =====
# 偵測未帶 GIT_INDEX_FILE 對共用 index 執行 read-tree/reset/checkout <commit> --
# 的操作，僅記錄 WARNING 不阻擋（fail-open）。目的是偵測任何執行體對共用
# index 的全量操作，作事後追蹤，不做預防性 DENY。
BARE_INDEX_RISK_OPS = {"read-tree", "reset"}
CHECKOUT_OP = "checkout"
GIT_INDEX_FILE_ENV = "GIT_INDEX_FILE"
INDEX_TRIPWIRE_LOG_NAME = "index-tripwire"

# 逾時後先送 SIGTERM，寬限此秒數仍未結束才 SIGKILL。取值依據：SIGKILL 終止持鎖 git
# 必殘留 0 位元組 index.lock，SIGTERM 則 git 自行清鎖；清鎖為毫秒級，5 秒足夠且
# 不致讓呼叫端無限等待。與 worktree-auto-commit-hook / ticket git_ops 兩份私有複本一致。
TERMINATE_GRACE_SECONDS = 5

# 沒有 os.killpg 的平台以 taskkill 終止行程樹；命令本身的逾時上限
TASKKILL_TIMEOUT_SECONDS = 10

# 跨專案豁免清單（原建立於 branch-verify-hook.py，已移至此處作 SSOT）：
# 當目標檔案/檔案不在本專案 repo 時，使用通用清單，不套用 .claude/、docs/ 等本專案約定。
# 供 branch-verify-hook.py（Edit/Write 路徑）與 bash-git-protected-branch-guard-hook.py
# （Bash git commit 路徑）共用，避免兩條路徑各自維護清單而語意漂移。
GENERIC_EXEMPT_EXACT = [
    "README.md",
    "CHANGELOG.md",
    ".gitignore",
    ".gitattributes",
]


@dataclass
class FileStatus:
    """
    結構化的檔案狀態資訊

    git status --porcelain 格式為：XY file_path
    - X: staged 狀態（M=modified, A=added, D=deleted, R=renamed, C=copied, ?=untracked）
    - Y: unstaged 狀態（同上）
    - file_path: 檔案路徑

    示例：
    - " M file.txt"：unstaged 修改
    - "A  file.py"：staged 新增
    - "?? untracked.txt"：未追蹤檔案
    - "RM old.txt -> new.txt"：renamed

    特殊限制：
    - Renamed/Copied 檔案：file_path 包含 " -> " 分隔符，格式為 "old_name -> new_name"
    """
    status: str  # 完整的 XY 狀態碼（如 " M"、"A "、"??"）
    file_path: str  # 檔案路徑

    @property
    def is_staged(self) -> bool:
        """檢查是否有 staged 變更（X 位置非空格和 ?）"""
        return self.status[0] not in (' ', '?')

    @property
    def is_modified(self) -> bool:
        """檢查是否為修改狀態（staged 或 unstaged 任一位置包含 'M'）"""
        return 'M' in self.status

    @property
    def is_added(self) -> bool:
        """檢查是否為新增狀態（staged 或 unstaged 任一位置包含 'A'）"""
        return 'A' in self.status

    @property
    def is_deleted(self) -> bool:
        """檢查是否為刪除狀態（staged 或 unstaged 任一位置包含 'D'）"""
        return 'D' in self.status

    @property
    def is_untracked(self) -> bool:
        """檢查是否為未追蹤"""
        return self.status == '??'

    def __str__(self) -> str:
        """格式化為可讀的字串"""
        return f"{self.status} {self.file_path}"


def _is_bare_index_risk_op(args: list[str]) -> bool:
    """
    判斷 git 命令是否為對共用 index 的裸風險操作

    風險操作範圍：read-tree、reset、checkout <commit> --（file-restore
    形式，會用 index/tree 內容覆寫 working tree 檔案）。一般
    `checkout <branch>` 切換分支不在此列。

    Args:
        args: git 命令參數列表（不含 'git'）

    Returns:
        bool: True 表示命中風險操作
    """
    if not args:
        return False
    cmd = args[0]
    if cmd in BARE_INDEX_RISK_OPS:
        return True
    if cmd == CHECKOUT_OP and "--" in args:
        return True
    return False


def _log_bare_index_operation(args: list[str], cwd: Optional[str]) -> None:
    """
    記錄裸操作共用 index 事件（executor + timestamp），fail-open

    雙通道輸出：stderr（即時可見）+ 檔案日誌（保留完整記錄）。本函式
    自身失敗不得影響呼叫端的 git 命令執行（觀測性功能不可拖垮主流程）。

    Args:
        args: 觸發風險判定的 git 命令參數列表
        cwd: 執行 git 命令的工作目錄
    """
    try:
        executor = os.environ.get("USER") or os.environ.get("USERNAME") or "unknown"
        timestamp = datetime.now(timezone.utc).isoformat()
        message = (
            f"[BARE-INDEX-RISK] executor={executor} timestamp={timestamp} "
            f"cmd={' '.join(args)} cwd={cwd or os.getcwd()}"
        )
        print(f"[WARNING] {message}", file=sys.stderr)

        # 延遲 import 避免 git_utils <-> hook_logging 循環依賴；linked worktree 內解析為主 repo
        from lib.hook_logging import get_hook_log_dir
        log_dir = get_hook_log_dir(INDEX_TRIPWIRE_LOG_NAME)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"{INDEX_TRIPWIRE_LOG_NAME}-{datetime.now().strftime('%Y%m%d')}.log"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(message + "\n")
    except Exception as e:
        # 觀測性功能本身失敗不可影響主流程（fail-open）；已盡力印出以維持可見性
        print(f"[Warning] index tripwire logging failed: {e}", file=sys.stderr)


def run_git_command(
    args: list[str],
    cwd: Optional[str] = None,
    timeout: int = 10
) -> tuple[bool, str]:
    """
    執行 git 命令並返回結果

    Args:
        args: git 命令參數列表（不含 'git'）
        cwd: 執行目錄，預設為當前目錄
        timeout: 命令超時時間（秒）

    Returns:
        tuple[bool, str]: (是否成功, 輸出內容或錯誤訊息)

    Example:
        success, output = run_git_command(["branch", "--show-current"])
        success, output = run_git_command(["status"], cwd="/path/to/repo")

    Note:
        對未帶 GIT_INDEX_FILE 環境變數的 read-tree/reset/checkout <commit> --
        裸操作，會先記錄 WARNING（executor + timestamp，見
        _log_bare_index_operation），僅觀測不阻擋。
    """
    if GIT_INDEX_FILE_ENV not in os.environ and _is_bare_index_risk_op(args):
        _log_bare_index_operation(args, cwd)
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        if result.returncode == 0:
            # 只移除尾端換行，保留行首空白（porcelain 格式 X 位置可能為空白，
            # 整體 strip() 會剝除首行前導空白，使 get_uncommitted_files 解析
            # 偏移一格，見 IMP-BAL-007）
            return True, result.stdout.rstrip("\n")
        else:
            return False, result.stderr.strip()
    except subprocess.TimeoutExpired:
        return False, f"Command timed out after {timeout}s"
    except FileNotFoundError:
        return False, "git command not found"
    except Exception as e:
        error_msg = str(e)
        print(f"[Error] git {args[0] if args else ''} 失敗: {error_msg}", file=sys.stderr)
        return False, error_msg


def run_git_command_bytes(
    args: list[str],
    cwd: Optional[str] = None,
    timeout: int = 10
) -> tuple[bool, bytes | str]:
    """
    執行 git 命令並以 bytes 返回 stdout（讀檔案內容用，內容可能不是 UTF-8）

    與 run_git_command 的差異：不帶 text=True，成功時回傳原始 bytes（不去尾端
    換行），由呼叫端決定解碼；失敗時回傳 str（stderr 以 utf-8 errors=replace
    解碼後 strip）。結束碼非 0 靜默（新增檔的改前側等屬正常情形）；逾時與泛用
    例外另寫 stderr 一行，帶子命令與參數（含路徑）。

    Returns:
        tuple[bool, bytes | str]: 成功 (True, bytes)；失敗 (False, 錯誤訊息 str)
    """
    command_text = " ".join(args)
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false"] + args,
            cwd=cwd,
            capture_output=True,
            timeout=timeout
        )
        if result.returncode == 0:
            return True, result.stdout
        return False, result.stderr.decode("utf-8", errors="replace").strip()
    except subprocess.TimeoutExpired:
        message = f"Command timed out after {timeout}s"
    except FileNotFoundError:
        return False, "git command not found"
    except Exception as e:
        message = str(e)
    print(f"[Error] git {command_text} 失敗: {message}", file=sys.stderr)
    return False, message


_SETTINGS_REL_PATH = ".claude/settings.json"


def decode_git_text(raw: bytes, label: Optional[str] = None) -> str:
    """把 run_git_command_bytes 取得的內容解成文字，正規化與 run_git_command 一致
    （換行統一為 \\n、去除尾端換行）。

    無法以 UTF-8 解碼時回空字串（fail-open：略過該檔的內容檢查）。label 為
    路徑時另寫 stderr 一行 `[Info] 略過內容檢查：二進位檔 <path>`；label 為 None
    （呼叫端自行處理回退）或為 .claude/settings.json（由語法檢查阻擋，不是略過）
    時不輸出。
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        if label is not None and label != _SETTINGS_REL_PATH:
            print(f"[Info] 略過內容檢查：二進位檔 {label}", file=sys.stderr)
        return ""
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")


def terminate_process_tree(pid: int) -> None:
    """在沒有行程群組的平台（Windows）強制終止整棵行程樹。

    taskkill 找不到、逾時或結束碼非 0 時退回 os.kill(pid, SIGTERM)（Windows 上等於
    TerminateProcess，只終止 pid 本身）。終止失敗只寫 stderr，不拋例外。
    此路徑沒有寬限期，被終止的 git 可能留下 index.lock。
    """
    try:
        result = subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            timeout=TASKKILL_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        reason = str(e)
    else:
        if result.returncode == 0:
            return
        reason = f"exit {result.returncode}"
    print(f"[Warning] taskkill {pid} failed: {reason}; falling back to os.kill", file=sys.stderr)
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        print(f"[Warning] os.kill {pid} failed (process may be gone): {e}", file=sys.stderr)


def _signal_process_group(proc, sig) -> None:
    """對 proc 的行程群組送訊號；行程已結束或群組不存在時寫 stderr 後返回。

    沒有 os.killpg 的平台忽略 sig，直接強制終止行程樹。
    """
    if not hasattr(os, "killpg"):
        terminate_process_tree(proc.pid)
        return
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        print(f"[Warning] process group {proc.pid} already gone ({sig.name})", file=sys.stderr)
    except OSError as e:
        print(f"[Warning] killpg {proc.pid} {sig.name} failed: {e}", file=sys.stderr)


class _SigtermForwarder:
    """持有子程序參照與「子程序建立前收到的 TERM」。"""

    def __init__(self):
        self.proc = None
        self.pending = None  # (signum, frame, finish)：子程序建立前收到的 TERM

    def attach(self, proc):
        """子程序建立後呼叫；補送建立前收到的 TERM 並交還原 handler。"""
        self.proc = proc
        if self.pending is not None:
            signum, frame, finish = self.pending
            self.pending = None
            finish(signum, frame)


@contextmanager
def _forward_sigterm_to_group():
    """子程序執行期間，hook 自身收到 SIGTERM 時先轉送給子群組。

    須在啟動子程序「之前」進入，yield 的 forwarder 於 Popen 後以 attach(proc) 綁定；
    子程序建立前收到的 TERM 先記下，attach 時補送給子群組（避免 Popen 與安裝 handler
    之間的空窗讓 TERM 由原 handler 接走而未轉送）。
    子程序以 start_new_session 自成群組，harness 對 hook 後代送 TERM 時可能漏掉它
    （hook 快速退出的輪次實測 1/5）。轉送後交還原 handler：SIG_DFL 則還原後對自身
    重送 TERM 使 hook 照常結束，SIG_IGN 維持忽略，可呼叫物件則呼叫之。
    非主執行緒無法安裝 signal handler，略過並寫 stderr。
    原 handler 非由 Python 安裝（getsignal 回傳 None）時 signal.signal 無法還原，
    故不安裝轉送，略過並寫 stderr。
    """
    forwarder = _SigtermForwarder()
    if threading.current_thread() is not threading.main_thread():
        print("[Warning] SIGTERM forwarding skipped: not in main thread", file=sys.stderr)
        yield forwarder
        return
    previous = signal.getsignal(signal.SIGTERM)
    if previous is None:
        print("[Warning] SIGTERM forwarding skipped: previous handler not installed by Python", file=sys.stderr)
        yield forwarder
        return

    def _hand_back(signum, frame):
        signal.signal(signal.SIGTERM, previous)
        if callable(previous):
            previous(signum, frame)
        elif previous == signal.SIG_DFL:
            os.kill(os.getpid(), signal.SIGTERM)

    def _finish(signum, frame):
        _signal_process_group(forwarder.proc, signal.SIGTERM)
        _hand_back(signum, frame)

    def _forward(signum, frame):
        if forwarder.proc is None:
            forwarder.pending = (signum, frame, _finish)
            return
        _finish(signum, frame)

    signal.signal(signal.SIGTERM, _forward)
    try:
        yield forwarder
    finally:
        signal.signal(signal.SIGTERM, previous)
        if forwarder.pending is not None:
            # Popen 失敗而離開：無子群組可轉送，TERM 交還原 handler，不吞掉
            signum, frame, _ = forwarder.pending
            forwarder.pending = None
            _hand_back(signum, frame)


def run_with_graceful_timeout(args, timeout, grace=None, **popen_kwargs):
    """執行子程序並在逾時時先 SIGTERM、寬限後才 SIGKILL。

    與 run_git_command 的分工：run_git_command 供唯讀查詢，固定帶
    --no-optional-locks 且逾時由 subprocess 直接 SIGKILL；本函式供會取鎖
    （寫入類 git、fetch）或需溫和終止的呼叫，args 須自帶完整命令（含 "git"）。

    支援參數：args、timeout（None 為不設）、grace（預設 TERMINATE_GRACE_SECONDS）、
    input（字串；有值才開 stdin）、其餘 popen_kwargs（cwd、env、text、encoding、errors）。
    stdout / stderr 一律擷取。回傳 CompletedProcess；逾時拋 subprocess.TimeoutExpired。
    一律以 start_new_session=True 啟動（自成行程群組）；逾時對整個群組先 SIGTERM、
    寬限後 SIGKILL，孫程序（如 git 的 filter 子行程）一併終止。逾時後只等行程本身
    結束，不等輸出管線 EOF（孫程序可能仍握著管線）。
    沒有行程群組的平台（無 os.killpg）沒有寬限期：逾時即以 terminate_process_tree
    強制終止，git 可能留下 index.lock。
    """
    if grace is None:
        grace = TERMINATE_GRACE_SECONDS
    input_text = popen_kwargs.pop("input", None)
    stdin = subprocess.PIPE if input_text is not None else None
    popen_kwargs["start_new_session"] = True
    with _forward_sigterm_to_group() as forwarder, subprocess.Popen(
        args, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **popen_kwargs
    ) as proc:
        forwarder.attach(proc)
        try:
            out, err = proc.communicate(input_text, timeout=timeout)
        except subprocess.TimeoutExpired:
            _signal_process_group(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                # Windows 沒有 SIGKILL；該平台的訊號值不被使用
                _signal_process_group(proc, getattr(signal, "SIGKILL", signal.SIGTERM))
                proc.wait()
            raise
        return subprocess.CompletedProcess(args, proc.returncode, out, err)


def parse_name_status_z(output: str) -> list[tuple[str, Optional[str], str]]:
    """解析 `git diff --name-status -z` 輸出為 (status, old_path, new_path) 清單。

    `-z` 以 NUL 分段：R／C 為 `Rnnn\\0舊路徑\\0新路徑`（消耗兩個路徑段），
    其他狀態為 `狀態\\0路徑`（消耗一個）。單路徑狀態的 old_path 為 None。
    路徑段數不足的殘缺記錄略過。
    """
    segments = [seg for seg in output.split("\0") if seg]
    entries: list[tuple[str, Optional[str], str]] = []
    index = 0
    while index < len(segments):
        status = segments[index]
        path_count = 2 if status[0] in ("R", "C") else 1
        paths = segments[index + 1 : index + 1 + path_count]
        index += 1 + path_count
        if len(paths) != path_count:
            continue
        entries.append((status, paths[0] if path_count == 2 else None, paths[-1]))
    return entries


# 合併 commit 取相對第一親代的 diff。不用 --diff-merges=first-parent：它需要
# git 2.31，框架支援下限是 2.28。
_FIRST_PARENT_DIFF_ARGS = ["-m", "--first-parent"]
# -m 的輸出格式受使用者的 log.diffMerges 影響（combined／off 會讓乾淨合併回空），
# 釘為 separate；不認得此鍵的舊版 git 忽略之。
_PIN_DIFF_MERGES = ["-c", "log.diffMerges=separate"]


def list_commit_files(repo: Path, rev: str = "HEAD") -> Optional[list[str]]:
    """取得單一 commit 的變更檔清單（合併 commit 取相對第一親代者）。

    Returns:
        list[str] - 相對 repo root 的原始路徑；空 commit 為空清單。
        None - git 失敗。呼叫端須與空清單分開處理，不可當成沒有變更。
    """
    success, output = run_git_command(
        [*_PIN_DIFF_MERGES, "show", "--name-only", "-z", "--pretty=format:",
         *_FIRST_PARENT_DIFF_ARGS, rev],
        cwd=str(repo),
        timeout=5,
    )
    if not success:
        return None
    # -z：以 NUL 分隔原始路徑，不受 quotepath 加引號/跳脫影響
    return [path for path in output.split("\0") if path]


def commit_added_lines_diff(repo: Path, path: str, rev: str = "HEAD") -> Optional[str]:
    """取得單一 commit 對 path 的 --unified=0 diff（合併 commit 取相對第一親代者）。

    Returns:
        str - diff 文字；該 commit 未改動 path 時為空字串。
        None - git 失敗。
    """
    success, output = run_git_command(
        [*_PIN_DIFF_MERGES, "show", "--unified=0", "--pretty=format:",
         *_FIRST_PARENT_DIFF_ARGS, rev, "--", path],
        cwd=str(repo),
        timeout=5,
    )
    return output if success else None


def get_current_branch(cwd: Optional[str] = None) -> Optional[str]:
    """
    獲取當前分支名稱

    Args:
        cwd: 執行 git 命令的工作目錄（支援 worktree 環境）

    Returns:
        str | None: 分支名稱，如果無法獲取則返回 None

    Example:
        branch = get_current_branch()
        if branch:
            print(f"Current branch: {branch}")
    """
    success, output = run_git_command(["branch", "--show-current"], cwd=cwd)
    return output if success and output else None


def find_target_repo(file_path: str) -> Optional[str]:
    """
    從檔案路徑往上搜尋所屬 git repo 根目錄

    沿著父目錄走訪，遇到 `.git`（目錄或檔案，後者為 worktree）即視為 repo 根目錄。
    對絕對路徑與已存在的相對路徑均適用；找不到則回傳 None。

    Args:
        file_path: 目標檔案路徑（絕對或相對）

    Returns:
        str | None: 該檔案所屬 repo 根目錄（絕對路徑），找不到則 None

    Example:
        repo = find_target_repo("/Users/foo/project_a/src/x.py")
        # 若 /Users/foo/project_a/.git 存在，回傳 "/Users/foo/project_a"

    Notes:
        - worktree 環境下 `.git` 為一個檔案（內含 gitdir 指標），仍視為 repo 根
        - 不依賴 `git` CLI，純檔案系統查找，效能較快且離線可用
    """
    if not file_path:
        return None

    try:
        path = Path(file_path).resolve()
    except (OSError, RuntimeError):
        return None

    # 起始點：若 file_path 指向檔案則從父目錄開始；目錄則從本身開始
    start = path if path.is_dir() else path.parent

    current = start
    # 走到根目錄為止
    while True:
        git_marker = current / ".git"
        if git_marker.exists():
            return str(current)
        if current.parent == current:
            # 到達檔案系統根目錄
            return None
        current = current.parent


def get_project_root(cwd: Optional[str] = None) -> Path:
    """
    獲取專案根目錄（SSOT，4-fallback，回傳 Path）

    優先順序：
    1. 環境變數 CLAUDE_PROJECT_DIR
    2. git rev-parse --show-toplevel（git-native，支援 worktree）
    3. 從 cwd 向上搜尋 CLAUDE.md（最多 5 層）
    4. Path.cwd() fallback（永不失敗）

    本函式為 hook_utils.hook_base.get_project_root 的 SSOT 實作，
    額外保留 cwd 參數以支援指定工作目錄執行 git rev-parse（branch-verify
    跨 repo 偵測需求，thyme R1）。回傳統一為 Path，消除 IMP-APP-001 的
    str/Path 型別發散根因。

    Args:
        cwd: 執行 git rev-parse 的工作目錄（支援 worktree / 跨 repo 偵測）

    Returns:
        Path: 專案根目錄路徑，所有失敗情況均有 fallback（永不拋例外）

    Example:
        root = get_project_root()
        config_path = root / ".claude" / "config.json"
    """
    # 優先級 1：環境變數
    env_dir = os.getenv("CLAUDE_PROJECT_DIR")
    if env_dir:
        return Path(env_dir)

    # 優先級 2：git rev-parse --show-toplevel（worktree / 跨 repo 偵測關鍵）
    success, output = run_git_command(["rev-parse", "--show-toplevel"], cwd=cwd)
    if success and output:
        return Path(output)

    # 優先級 3：從 cwd 向上搜尋 CLAUDE.md（最多 5 層）
    current_dir = Path(cwd) if cwd else Path.cwd()
    for _ in range(5):
        if (current_dir / "CLAUDE.md").exists():
            return current_dir
        parent = current_dir.parent
        if parent == current_dir:
            break
        current_dir = parent

    # 優先級 4：Fallback 到 cwd
    return Path(cwd) if cwd else Path.cwd()


def get_action_root(payload: Optional[dict], fallback_root: Optional[Path] = None) -> Path:
    """
    取得 payload.cwd 所屬 checkout 的根目錄（作用根）

    與 get_project_root 的差異：get_project_root 優先採 CLAUDE_PROJECT_DIR，
    恆指主 repo；本函式依 payload.cwd 解析，情境 C（env 指向 MAIN、cwd 在
    linked worktree）下回傳該 worktree 根。解析基礎為
    lib.checkout_identity.owning_checkout_root，不另寫第二份解析。

    payload 缺 cwd，或 cwd 不在任何 checkout 內時，退回 get_project_root()
    並寫 stderr。cwd 缺漏或解析不到 checkout 時，退回 get_project_root，不拋例外；
    lib.checkout_identity 匯入失敗時會拋出，交由呼叫端的 run_hook_safely 處理
    （fail_closed 的守衛會因此阻擋）。回傳 Path。

    Args:
        payload: hook payload（讀 cwd 欄位）
        fallback_root: 退回時採用的根（呼叫端已解析 get_project_root 時傳入，
            避免重複解析）；None 時呼叫 get_project_root()
    """
    from lib.checkout_identity import owning_checkout_root

    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if not cwd or not isinstance(cwd, str):
        sys.stderr.write("[get_action_root] payload 缺 cwd，退回 get_project_root\n")
        return fallback_root if fallback_root is not None else get_project_root()
    root = owning_checkout_root(os.path.join(os.path.abspath(cwd), "."))
    if root is None:
        sys.stderr.write(
            f"[get_action_root] cwd={cwd} 不在任何 checkout 內，退回 get_project_root\n"
        )
        return fallback_root if fallback_root is not None else get_project_root()
    return Path(root)


def get_target_root(
    file_path: Optional[str], payload: Optional[dict], original_root: Optional[Path] = None
) -> Optional[Path]:
    """
    取得編輯目標檔所屬 checkout 的根（權限守衛的路徑相對化作用根）

    順序：目標為絕對路徑且在 checkout 內 → owning_checkout_root(file_path)；
    否則 payload 有 cwd → get_action_root(payload, original_root)；
    payload 缺 cwd → 回傳 original_root（呼叫端沿用原根，不呼叫 get_action_root，
    不新增 stderr）。
    """
    from lib.checkout_identity import is_absolute_path, owning_checkout_root

    if file_path and is_absolute_path(file_path):
        root = owning_checkout_root(file_path)
        if root is not None:
            return Path(root)
    cwd = payload.get("cwd") if isinstance(payload, dict) else None
    if cwd and isinstance(cwd, str):
        return get_action_root(payload, original_root)
    return original_root


class GitStatusError(RuntimeError):
    """git status 執行失敗（與「無變更」區分）；訊息為 git 的錯誤輸出。"""


GIT_STATUS_FAILURE_LOG_NAME = "git-status-failure"


def _report_git_status_failure(cwd: Optional[str], error: str) -> None:
    """舊 API 吞掉 git status 失敗時留痕：stderr + 日誌檔（規則 4）。"""
    message = f"git status failed cwd={cwd or os.getcwd()} error={error}"
    print(f"[Warning] {message}", file=sys.stderr)
    try:
        from lib.hook_logging import get_hook_log_dir
        log_dir = get_hook_log_dir(GIT_STATUS_FAILURE_LOG_NAME)
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / f"{GIT_STATUS_FAILURE_LOG_NAME}-{datetime.now().strftime('%Y%m%d')}.log"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n")
    except Exception as e:
        # 日誌失敗不得影響呼叫端（fail-open）；stderr 已留痕
        print(f"[Warning] git status failure logging failed: {e}", file=sys.stderr)


def get_uncommitted_files_strict(cwd: Optional[str] = None) -> list[FileStatus]:
    """
    取得未提交變更，git status 失敗時拋 GitStatusError（可區分失敗與無變更）

    Returns:
        list[FileStatus]: 成功時的變更列表；無變更為空列表

    Raises:
        GitStatusError: git status 執行失敗（非 git 目錄、逾時、git 不存在等）
    """
    return _parse_status_lines(_get_status_lines_strict(cwd))


def get_uncommitted_files(cwd: Optional[str] = None) -> list[FileStatus]:
    """
    獲取未提交變更的結構化資訊（高階 API）

    已棄用：git status 失敗時仍回空列表（僅補 stderr 與日誌），無法與
    「無變更」區分；需區分者改用 get_uncommitted_files_strict()。

    內部呼叫 git status --porcelain，將結果解析為 FileStatus 物件列表。
    每個 FileStatus 物件包含狀態碼和檔案路徑的結構化資訊。Renamed/Copied
    項目的箭頭格式（`old -> new`）保留於 file_path 內，不另行拆解（見
    FileStatus docstring 的特殊限制說明），供各呼叫端統一沿用。

    Args:
        cwd: 執行 git status 的工作目錄，預設為當前目錄（
             支援指定 worktree 路徑，取代各 hook 各自 `git -C <path> status`
             的重複實作）

    Returns:
        list[FileStatus]: 未提交變更的 FileStatus 物件列表，
                         如果沒有變更或命令失敗則返回空列表

    Example:
        files = get_uncommitted_files()
        for file in files:
            if file.is_modified:
                print(f"Modified: {file.file_path}")
            elif file.is_untracked:
                print(f"Untracked: {file.file_path}")

        # 指定 worktree 路徑
        wt_files = get_uncommitted_files(cwd="/path/to/worktree")

        # 統計未提交檔案
        total = len(files)
        untracked = sum(1 for f in files if f.is_untracked)
        print(f"Total changes: {total}, Untracked: {untracked}")
    """
    return _parse_status_lines(_get_uncommitted_status_lines(cwd=cwd))


def _parse_status_lines(status_lines: list[str]) -> list[FileStatus]:
    """將 porcelain 狀態行解析為 FileStatus 列表。"""
    if not status_lines:
        return []

    files = []
    for line in status_lines:
        # porcelain 格式：XY file_path
        # 狀態碼長度為 2（X 和 Y），後跟空格，然後是檔案路徑
        if len(line) >= GIT_STATUS_CODE_LEN + 1:
            status = line[:GIT_STATUS_CODE_LEN]
            # 跳過狀態碼和分隔符（空格）
            file_path = line[GIT_STATUS_CODE_LEN + 1:]
            files.append(FileStatus(status=status, file_path=file_path))

    return files


def _get_uncommitted_status_lines(cwd: Optional[str] = None) -> list[str]:
    """
    獲取未提交變更的狀態行（內部低階 API，已棄用）

    執行 git status --porcelain，返回所有未提交變更的狀態行。
    每行格式為 git porcelain 格式（如 " M file.txt"、"?? new.txt"）。
    空輸出或 git 命令失敗時返回空列表。

    注意：此函式為內部實作，建議改用 get_uncommitted_files() 高階 API。

    Args:
        cwd: 執行 git status 的工作目錄，預設為當前目錄

    Returns:
        list[str]: 未提交變更的狀態行列表，如果沒有變更或命令失敗則返回空列表

    Example:
        status_lines = _get_uncommitted_status_lines()
        if status_lines:
            print(f"有 {len(status_lines)} 個未提交變更")
        for line in status_lines:
            print(f"  {line}")
    """
    # -z：路徑不加引號、不跳脫，以 NUL 分隔；Renamed/Copied 為 "XY new\0old\0"
    try:
        return _get_status_lines_strict(cwd)
    except GitStatusError as e:
        _report_git_status_failure(cwd, str(e))
        return []


def _get_status_lines_strict(cwd: Optional[str] = None) -> list[str]:
    """執行 git status --porcelain -z 並解析；命令失敗拋 GitStatusError。"""
    success, output = run_git_command(["status", "--porcelain", "-z"], cwd=cwd)

    if not success:
        raise GitStatusError(output)
    if not output:
        return []

    entries = output.split("\0")
    lines: list[str] = []
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if not entry.strip():
            continue
        status = entry[:GIT_STATUS_CODE_LEN]
        if ("R" in status or "C" in status) and index < len(entries):
            # 沿用非 -z 輸出的 "old -> new" 形式，維持 FileStatus 契約
            new_path = entry[GIT_STATUS_CODE_LEN + 1:]
            entry = f"{status} {entries[index]} -> {new_path}"
            index += 1
        lines.append(entry)
    return lines


def get_worktree_list(
    cwd: Optional[str] = None, exclude_main: bool = False
) -> list[dict]:
    """
    獲取所有 worktree 列表

    Args:
        cwd: 執行 git worktree list 的工作目錄，預設為當前目錄（
             支援指定路徑查詢，取代各 hook 各自解析 `git worktree list
             --porcelain` 的重複實作）
        exclude_main: True 時排除 branch 為 main/master 的項目（收斂三個
            hook 各自的 main/master 字面量排除判斷，見 WORKTREE_EXCLUDED_
            BRANCHES）。detached 項目（無 branch 值）不受此旗標影響——是否
            納入 detached 由呼叫端依需求另行過濾（如需 (path, branch)
            tuple 的呼叫端應對 `wt.get("branch")` 做真值檢查）。

    Returns:
        list[dict]: worktree 資訊列表，每個元素包含:
            - path: worktree 路徑
            - branch: 分支名稱（可選，detached 時不存在）
            - detached: 是否為 detached HEAD（可選）

    Example:
        worktrees = get_worktree_list()
        for wt in worktrees:
            print(f"{wt.get('branch', 'detached')}: {wt['path']}")

        # 排除 main/master，僅取有 branch 的項目
        feature_worktrees = [
            (wt["path"], wt["branch"])
            for wt in get_worktree_list(exclude_main=True)
            if wt.get("branch")
        ]
    """
    success, output = run_git_command(["worktree", "list", "--porcelain"], cwd=cwd)
    if not success:
        return []

    worktrees = []
    current_worktree: dict = {}

    for line in output.split("\n"):
        if line.startswith("worktree "):
            if current_worktree:
                worktrees.append(current_worktree)
            # 使用常數避免魔法數字
            current_worktree = {"path": line[WORKTREE_PREFIX_LEN:]}
        elif line.startswith("branch "):
            branch_ref = line[BRANCH_PREFIX_LEN:]
            # 移除 refs/heads/ 前綴
            if branch_ref.startswith(REFS_HEADS_PREFIX):
                branch_ref = branch_ref[len(REFS_HEADS_PREFIX):]
            current_worktree["branch"] = branch_ref
        elif line == "detached":
            current_worktree["detached"] = True

    if current_worktree:
        worktrees.append(current_worktree)

    if exclude_main:
        worktrees = [
            wt for wt in worktrees
            if wt.get("branch") not in WORKTREE_EXCLUDED_BRANCHES
        ]

    return worktrees


def is_protected_branch(branch: str) -> bool:
    """
    檢查是否為保護分支

    Args:
        branch: 分支名稱

    Returns:
        bool: 如果是保護分支返回 True

    Example:
        if is_protected_branch("main"):
            print("Warning: protected branch!")
    """
    for pattern in PROTECTED_BRANCHES:
        if fnmatch.fnmatch(branch, pattern):
            return True
    return False


def is_allowed_branch(branch: str) -> bool:
    """
    檢查是否為允許編輯的分支

    Args:
        branch: 分支名稱

    Returns:
        bool: 如果是允許編輯的分支返回 True

    Example:
        if is_allowed_branch("feat/new-feature"):
            print("Safe to edit")
    """
    for pattern in ALLOWED_BRANCHES:
        if fnmatch.fnmatch(branch, pattern):
            return True
    return False


def is_in_worktree() -> bool:
    """
    檢查當前工作目錄是否在 git worktree（非主倉庫）中

    在 worktree 中，git rev-parse --git-dir 返回的路徑會是
    /path/to/.git/worktrees/name，而 --git-common-dir 返回 /path/to/.git
    兩者不同即表示在 worktree 中。

    在主倉庫中，兩者都返回 /path/to/.git（相同）

    Returns:
        bool: True 表示在 worktree 中，False 表示在主倉庫或非 git 環境

    Example:
        if is_in_worktree():
            print("Currently in a feature worktree")
        else:
            print("Currently in the main repository")
    """
    try:
        # 取得主 .git 目錄路徑
        success_common, git_common_dir = run_git_command(["rev-parse", "--git-common-dir"])
        if not success_common:
            return False

        # 取得當前 .git 目錄路徑
        success_dir, git_dir = run_git_command(["rev-parse", "--git-dir"])
        if not success_dir:
            return False

        # 正規化路徑以便正確比較（移除相對路徑等）
        git_common_dir = os.path.abspath(git_common_dir)
        git_dir = os.path.abspath(git_dir)

        # 比較兩者
        # 在 worktree 中：不同（git_dir 包含 /worktrees/ 路徑）
        # 在主倉庫中：相同
        return git_common_dir != git_dir

    except Exception as e:
        # 錯誤時保守預設為主倉庫
        print(f"[Warning] is_in_worktree check failed: {e}", file=sys.stderr)
        return False



def generate_worktree_info() -> str:
    """
    生成 worktree 資訊字串（用於顯示）

    Returns:
        str: 格式化的 worktree 資訊，如果只有一個 worktree 則返回空字串
    """
    worktrees = get_worktree_list()
    if len(worktrees) <= 1:
        return ""

    info = "\n現有 Worktree:\n"
    for wt in worktrees:
        branch = wt.get("branch", "detached")
        path = wt.get("path", "unknown")
        info += f"  - {branch}: {path}\n"
    return info
