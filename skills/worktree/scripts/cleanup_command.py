#!/usr/bin/env python3
"""
cleanup 子命令：三閘門安全清理 worktree

cmd_cleanup 為入口；Level 1（未 commit）、Level 2（未推送）、Level 3（未合併）閘門、
鎖處理、逾時移除與半刪收尾皆在本模組。共用的 worktree 查找與 git 包裝自 worktree_manager 匯入。
WORKTREE_REMOVE_TIMEOUT_SECONDS 是測試注入點，只在本模組替換。
"""

import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple, Optional

try:
    from .constants import (
        BRANCH_FORCE_DELETE_FLAG, CLEANUP_OUTPUT_WIDTH, DEFAULT_BASE_BRANCH, TICKET_COMPLETED_STATUS,
    )
    from .messages import CleanupMessages
    from .merge_gate import _pid_is_dead, emit_gate_line
    from .merge_cas import resolve_main_checkout_root
    from .xcode_derived_data import remove_derived_data_for
    from .worktree_manager import (
        _check_working_tree_clean, _extract_ticket_id_from_worktree, _find_target_worktree,
        _query_ticket_status, _validate_and_find_worktree,
        TicketStatusUnavailable, WorkingTreeStatusUnavailable,
        get_project_root, get_worktree_list, is_protected_branch, is_valid_ticket_id, run_git_command,
    )
except ImportError:
    # Fallback when running with scripts/ on sys.path (test 與直接執行情境)
    from constants import (
        BRANCH_FORCE_DELETE_FLAG, CLEANUP_OUTPUT_WIDTH, DEFAULT_BASE_BRANCH, TICKET_COMPLETED_STATUS,
    )
    from messages import CleanupMessages
    from merge_gate import _pid_is_dead, emit_gate_line
    from merge_cas import resolve_main_checkout_root
    from xcode_derived_data import remove_derived_data_for
    from worktree_manager import (
        _check_working_tree_clean, _extract_ticket_id_from_worktree, _find_target_worktree,
        _query_ticket_status, _validate_and_find_worktree,
        TicketStatusUnavailable, WorkingTreeStatusUnavailable,
        get_project_root, get_worktree_list, is_protected_branch, is_valid_ticket_id, run_git_command,
    )

# 可批次清理的票終態（completed 之外）
TICKET_CLOSED_STATUS = "closed"

# branch -d 撞到 ref 鎖檔（packed-refs.lock 等）時的重試
BRANCH_LOCK_MARKER = ".lock"
BRANCH_DELETE_RETRIES = 3
BRANCH_DELETE_RETRY_INTERVAL_SECONDS = 0.5
# 重試等待的接縫：測試只替換本名稱，不替換全域 time.sleep
_sleep = time.sleep


def _is_branch_merged_to_base(branch: str, base: str = DEFAULT_BASE_BRANCH) -> bool:
    """
    判斷分支是否已合併到 base 分支

    使用 git merge-base --is-ancestor <branch> <base>，只看結束碼，
    不解析 git branch --merged 的輸出（worktree 已 checkout 的分支帶「+ 」前綴）。
    分支不存在與未合併皆回傳非零，判為未合併。

    Args:
        branch: 分支名稱
        base: 基礎分支，預設 "main"

    Returns:
        bool: True 表示已合併，False 表示未合併或無法判斷
    """
    success, _ = run_git_command(["merge-base", "--is-ancestor", branch, base])
    return success


def _is_branch_pushed(branch: str) -> bool:
    """
    判斷本地分支 tip 是否已在任一遠端 ref 上

    feat／agent 分支從不推送同名分支，合併後只推 main；故不比對 origin 同名分支，
    改問「哪些遠端 ref 含此 tip」（for-each-ref --contains，--format 輸出無行首標記）。
    分支不存在時 git 回非零，判為未推送。

    Args:
        branch: 分支名稱（短名稱）

    Returns:
        bool: True 表示至少一個遠端 ref 含此分支 tip，False 表示未推送或無法判斷
    """
    success, output = run_git_command(
        ["for-each-ref", f"--contains=refs/heads/{branch}",
         "--format=%(refname)", "refs/remotes"]
    )
    return success and bool(output.strip())


def _cleanup_check_level1(worktree_path: str) -> tuple[bool, "int | str"]:
    """
    Level 1 閘門：檢查未 commit 變更（永不可繞過）

    Args:
        worktree_path: worktree 絕對路徑

    Returns:
        tuple[bool, int | str]:
            - bool: True 表示通過
            - int: 未 commit 變更數量；str: git status 失敗的原因（此時一律不通過）
    """
    try:
        clean, count = _check_working_tree_clean(worktree_path)
    except WorkingTreeStatusUnavailable as exc:  # 狀態不明不得視為乾淨：此閘門不可繞過
        return False, str(exc)
    if clean:
        return True, count
    # 半刪 worktree（status 全為 tracked 刪除且 HEAD 為 main 祖先）改走收尾路徑，
    # 判定重用 _recovery_unmet_conditions；有 untracked 或 modified 照樣擋下
    if not _recovery_unmet_conditions(worktree_path):
        return True, count
    return False, count


def _cleanup_check_level2(branch: str, base: str = DEFAULT_BASE_BRANCH) -> tuple[bool, str]:
    """
    Level 2 閘門：檢查分支 commit 是否另有保存處（可被 --force 略過）

    分支 tip 已在任一遠端 ref 上，或已併入本機 base 時通過：單一主控方流程下分支不推遠端，
    併入 base 後 commit 已由 base 保存，刪分支不會遺失。兩者皆否才警告。

    Args:
        branch: 分支名稱（如 "feat/<ticket-id>"）

    Returns:
        tuple[bool, str]:
            - bool: True 表示通過
            - str: 通過時為通過理由（供輸出），不通過時為警告說明訊息
    """
    if _is_branch_pushed(branch):
        return True, CleanupMessages.LEVEL2_PASS_PUSHED
    if _is_branch_merged_to_base(branch, base):
        return True, CleanupMessages.LEVEL2_PASS_MERGED.format(base=base)

    warning_msg = CleanupMessages.LEVEL2_WARNING.format(branch=branch)
    return False, warning_msg


def _cleanup_check_level3(branch: str, base: str = DEFAULT_BASE_BRANCH) -> tuple[bool, str]:
    """
    Level 3 閘門：檢查分支是否已合併到 base（可被 --force 略過）

    透過 git branch --merged 判斷分支是否已被合併。

    Args:
        branch: 分支名稱（如 "feat/<ticket-id>"）
        base: 基礎分支，預設 "main"

    Returns:
        tuple[bool, str]:
            - bool: True 表示通過（已合併到 base）
            - str: 若 False，包含警告說明訊息
    """
    if _is_branch_merged_to_base(branch, base):
        return True, ""

    warning_msg = CleanupMessages.LEVEL3_WARNING.format(branch=branch, base=base)
    return False, warning_msg


# worktree remove 逐檔刪除，大型工作樹（數千檔）在高負載下遠超 git_utils 預設 10 秒；
# 逾時殺掉 git 會留下全量 tracked 刪除的半刪 worktree
WORKTREE_REMOVE_TIMEOUT_SECONDS = 300


def _parse_worktree_lock(porcelain: str, worktree_path: str) -> Optional[str]:
    """從 `git worktree list --porcelain` 輸出取得指定 worktree 的鎖原因；未鎖回 None（無原因的鎖回空字串）。"""
    target = os.path.realpath(worktree_path)
    for block in porcelain.split("\n\n"):
        lines = block.strip().splitlines()
        if not lines or not lines[0].startswith("worktree "):
            continue
        if os.path.realpath(lines[0][len("worktree "):]) != target:
            continue
        for line in lines[1:]:
            if line == "locked" or line.startswith("locked "):
                return line[len("locked"):].strip()
    return None


def _lock_pid(reason: str) -> Optional[int]:
    match = re.search(r"pid (\d+)", reason)
    return int(match.group(1)) if match else None


# 往上追溯的層數上限；正常行程鏈（終端 → shell → claude → shell → cleanup）遠低於此
_ANCESTOR_MAX_DEPTH = 64
_PS_TIMEOUT_SECONDS = 5


def _parent_pid(pid: int) -> Optional[int]:
    """以 ps 查 pid 的父行程；查不到或 ps 失敗回 None。"""
    try:
        proc = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True,
                              text=True, timeout=_PS_TIMEOUT_SECONDS)
    except (subprocess.TimeoutExpired, OSError) as exc:
        sys.stderr.write(f"[WARNING] cleanup 查詢行程 {pid} 的父行程失敗：{exc}\n")
        return None
    text = proc.stdout.strip()
    return int(text) if proc.returncode == 0 and text.isdigit() else None


def _ancestor_pids() -> set:
    """呼叫者的祖先行程（不含自身與 pid 1）。

    追溯中斷時只回傳已取得的部分：漏判只會讓鎖被當成他人持有而停手，不會誤解他人的鎖。
    """
    ancestors = set()
    pid = os.getppid()
    for _ in range(_ANCESTOR_MAX_DEPTH):
        if pid is None or pid <= 1 or pid in ancestors:
            break
        ancestors.add(pid)
        pid = _parent_pid(pid)
    return ancestors


def _branch_delivered(branch: str, base: str = DEFAULT_BASE_BRANCH) -> bool:
    """分支已交回：有自己的提交（tip 不等於 reflog 記錄的建立點），且已併入 base。

    隔離派發的代理人與派發方 session 同一行程，鎖 pid 無法區分代理人是否仍在執行；
    剛開工、尚無提交的分支會被 Level 3 判為已合併，只靠 pid 會刪掉執行中的 worktree。
    reflog 缺失或任何 git 失敗回 False（不自動解鎖）。
    """
    ok, tip = run_git_command(["rev-parse", "--verify", f"refs/heads/{branch}"])
    ok_log, log = run_git_command(["reflog", "show", "--format=%H", f"refs/heads/{branch}"])
    if not (ok and ok_log) or not log.strip():
        return False
    created = log.strip().splitlines()[-1].strip()
    return tip.strip() != created and _is_branch_merged_to_base(branch, base)


def _lock_holder_alive(reason: str) -> str:
    """從鎖原因擷取 pid 並判斷存活；回傳訊息用字串。"""
    pid = _lock_pid(reason)
    if pid is None:
        return "原因未含 pid，無法判斷存活"
    if sys.platform == "win32":  # os.kill(pid, 0) 在 Windows 會送出 Ctrl+C；此處也無從區分其他使用者
        return f"pid {pid} 已不存在" if _pid_is_dead(pid) else f"pid {pid} 存活"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return f"pid {pid} 已不存在"
    except PermissionError:
        return f"pid {pid} 存活（屬其他使用者）"
    return f"pid {pid} 存活"


class LockState(NamedTuple):
    """worktree 鎖的判定結果。error 非空表示讀不到 worktree 清單；reason 為 None 表示未上鎖。"""

    error: str = ""
    reason: Optional[str] = None
    pid: Optional[int] = None
    held_by_ancestor: bool = False
    own_lock: bool = False


def _inspect_lock(worktree_path: str, branch: Optional[str]) -> LockState:
    """讀鎖並判定是否為呼叫者自己的鎖（鎖 pid 為祖先行程且分支已交回）；不解鎖。"""
    ok, porcelain = run_git_command(["worktree", "list", "--porcelain"])
    if not ok:
        return LockState(error=porcelain)
    reason = _parse_worktree_lock(porcelain, worktree_path)
    if reason is None:
        return LockState()
    pid = _lock_pid(reason)
    ancestor = pid is not None and pid in _ancestor_pids()
    own_lock = ancestor and branch is not None and _branch_delivered(branch)
    return LockState("", reason, pid, ancestor, own_lock)


def _cleanup_handle_lock(worktree_path: str, unlock: bool, branch: Optional[str] = None) -> tuple[bool, str]:
    """移除前處理 worktree 鎖。回傳 (可繼續, 說明)；可繼續時說明為解鎖紀錄（未上鎖時為空字串）。

    鎖可能屬仍在使用的代理人，未明示 --unlock 不解鎖。例外：鎖的 pid 是呼叫者的祖先行程
    （派發方 session 自己），且分支已交回（_branch_delivered），此時解鎖並寫明。
    """
    state = _inspect_lock(worktree_path, branch)
    reason, pid, own_lock = state.reason, state.pid, state.own_lock
    if reason is None:  # 含讀不到清單：交由 git worktree remove 自身的鎖檢查
        return True, ""
    holder = _lock_holder_alive(reason)
    if state.held_by_ancestor and not own_lock:
        holder += CleanupMessages.LOCK_ANCESTOR_NOT_DELIVERED
    if not unlock and not own_lock:
        return False, CleanupMessages.REMOVE_LOCKED.format(reason=reason or "（無原因）", holder=holder)
    ok, output = run_git_command(["worktree", "unlock", worktree_path])
    if not ok:
        return False, CleanupMessages.UNLOCK_FAILED.format(error=output)
    if own_lock:
        return True, CleanupMessages.UNLOCKED_OWN_LOCK.format(reason=reason, pid=pid)
    return True, CleanupMessages.UNLOCKED_BY_FLAG.format(reason=reason or "（無原因）", holder=holder)


def _timed_git_remove(worktree_path: str, extra_args: list[str]) -> tuple[bool, str]:
    """以 WORKTREE_REMOVE_TIMEOUT_SECONDS 執行 worktree remove，實際耗時寫入 worktree-merge.log。"""
    started = time.monotonic()
    ok, output = run_git_command(
        ["worktree", "remove", *extra_args, worktree_path], timeout=WORKTREE_REMOVE_TIMEOUT_SECONDS
    )
    elapsed = time.monotonic() - started
    result = "成功" if ok else "失敗"
    flags = "".join(f" {arg}" for arg in extra_args)
    emit_gate_line(
        resolve_main_checkout_root(str(get_project_root())),  # 與 merge 端同一份 worktree-merge.log（MR）
        f"[清理移除]worktree remove{flags}｜target {worktree_path}"
        f"｜耗時 {elapsed:.1f}s｜上限 {WORKTREE_REMOVE_TIMEOUT_SECONDS}s｜結果 {result}",
    )
    return ok, output


def _recovery_unmet_conditions(worktree_path: str) -> list[str]:
    """半刪收尾的兩條件：status 全為 tracked 刪除、HEAD 為 main 祖先。回傳不成立項（空表示可收尾）。"""
    unmet = []
    ok, status = run_git_command(["status", "--porcelain"], cwd=worktree_path, timeout=WORKTREE_REMOVE_TIMEOUT_SECONDS)
    lines = [line for line in status.splitlines() if line] if ok else []
    others = [line for line in lines if not line.startswith(" D")]
    if not ok:
        unmet.append(f"無法讀取 status：{status}")
    elif not lines:
        unmet.append("status 無任何 tracked 刪除（不是半刪狀態）")
    elif others:
        unmet.append(f"status 含非 tracked 刪除項 {len(others)} 筆（untracked 或 modified），例：{others[0]}")
    ancestor_ok, _ = run_git_command(
        ["merge-base", "--is-ancestor", "HEAD", DEFAULT_BASE_BRANCH], cwd=worktree_path
    )
    if not ancestor_ok:
        unmet.append(f"HEAD 不是 {DEFAULT_BASE_BRANCH} 的祖先（有未併入的 commit）")
    return unmet


def _cleanup_recover(worktree_path: str, original_error: str) -> tuple[bool, str]:
    """remove 失敗後的收尾：兩條件皆成立才 remove --force 並 prune，否則停手並列出不成立項。"""
    unmet = _recovery_unmet_conditions(worktree_path)
    if unmet:
        return False, CleanupMessages.RECOVER_REFUSED.format(
            error=original_error, unmet="\n".join(f"  - {item}" for item in unmet)
        )
    ok, output = _timed_git_remove(worktree_path, ["--force"])
    if not ok:
        return False, CleanupMessages.REMOVE_FAILED.format(error=output)
    run_git_command(["worktree", "prune"])
    return True, ""


def _delete_branch(branch: str) -> tuple[bool, str]:
    """git branch -d；輸出指向鎖檔時間隔後重試，最多 BRANCH_DELETE_RETRIES 次。"""
    ok, output = run_git_command(["branch", "-d", branch])
    for _ in range(BRANCH_DELETE_RETRIES):
        if ok or BRANCH_LOCK_MARKER not in output:
            break
        _sleep(BRANCH_DELETE_RETRY_INTERVAL_SECONDS)
        ok, output = run_git_command(["branch", "-d", branch])
    return ok, output


def _branch_delete_failure_message(branch: str, error: str) -> str:
    """刪分支失敗訊息；只有未併入 base 的分支才建議強制刪除。"""
    # git 的 hint 行本身會建議 git branch -D，不轉印
    detail = "\n".join(line for line in error.splitlines() if not line.startswith("hint:"))
    if BRANCH_LOCK_MARKER in error:
        return CleanupMessages.BRANCH_LOCKED.format(branch=branch, error=detail)
    if _is_branch_merged_to_base(branch):
        return CleanupMessages.BRANCH_DELETE_FAILED_MERGED.format(branch=branch, error=detail)
    return CleanupMessages.BRANCH_DELETE_FAILED.format(branch=branch, force_flag=BRANCH_FORCE_DELETE_FLAG)


def _cleanup_execute(worktree_path: str, branch: str, unlock: bool = False) -> tuple[bool, str]:
    """
    執行 worktree 清理（移除 worktree 目錄和分支）

    依序執行：
    1. 讀鎖：有鎖停手回報，--unlock 或鎖 pid 為呼叫者祖先行程時解鎖，解鎖紀錄先印出
    2. git worktree remove <path>（逾時 WORKTREE_REMOVE_TIMEOUT_SECONDS）；
       失敗時若為可證明安全的半刪狀態則 --force 收尾並 prune
    3. git branch -d <branch>；失敗視為清理未完成（回傳 False，rc 非 0）

    Returns:
        tuple[bool, str]: (worktree 與分支均已清理, 結果說明)
    """
    can_continue, lock_msg = _cleanup_handle_lock(worktree_path, unlock, branch)
    if not can_continue:
        return False, lock_msg
    if lock_msg:
        print(lock_msg)  # 解鎖紀錄：之後無論移除成敗都已解鎖，先印出

    success, output = _timed_git_remove(worktree_path, [])
    if not success:
        success, output = _cleanup_recover(worktree_path, output)
        if not success:
            return False, output

    # worktree 已移除：DerivedData 失去對應，與分支刪除成敗無關，先清
    derived = remove_derived_data_for(worktree_path)
    derived_suffix = "".join("\n" + line for line in derived)

    success, output = _delete_branch(branch)
    if not success:
        return False, _branch_delete_failure_message(branch, output) + derived_suffix

    success_msg = CleanupMessages.CLEANUP_SUCCESS.format(path=worktree_path, branch=branch)
    return True, success_msg + derived_suffix


def _cleanup_check_level2_and_3(branch: str, force: bool) -> tuple[bool, int]:
    """
    執行 Level 2/3 驗證並輸出結果（M2 修復：從 _cleanup_single 拆分）

    Args:
        branch: 分支名稱
        force: 是否略過警告

    Returns:
        tuple[bool, int]: (驗證通過, exit_code)
            - 若 exit_code != 0 表示被阻擋，應立即返回
            - 若 exit_code == 0 表示通過或被 --force 略過
    """
    # Level 2: 未 push 檢查
    passed, warning_msg = _cleanup_check_level2(branch)
    if not passed:
        print(f"  Level 2 檢查：失敗")
        print()
        print(warning_msg)
        if not force:
            return False, 1
        print()
        print("[警告] 使用 --force 略過此警告，繼續清理")
    else:
        print(f"  Level 2 檢查：通過（{warning_msg}）")

    # Level 3: 未合併檢查
    passed, warning_msg = _cleanup_check_level3(branch)
    if not passed:
        print(f"  Level 3 檢查：失敗")
        print()
        print(warning_msg)
        if not force:
            return False, 1
        print()
        print("[警告] 使用 --force 略過此警告，繼續清理")
    else:
        print(f"  Level 3 檢查：通過（已合併到 main）")

    return True, 0


def _cleanup_print_initial_header(ticket_id: str) -> None:
    """
    輸出清理操作的開始標題

    W16 修復：認知負擔指數 = 2 (<= 10)

    Args:
        ticket_id: Ticket ID
    """
    print(f"正在清理 Ticket {ticket_id} 的 worktree...")
    print()


def _cleanup_execute_and_report(
    path: str,
    branch: str,
    unlock: bool = False
) -> int:
    """
    執行清理操作並輸出結果

    W16 修復：認知負擔指數 = 6 (<= 10)

    Args:
        path: worktree 絕對路徑
        branch: 分支名稱

    Returns:
        int: exit code（0 成功，1 失敗）
    """
    success, result_msg = _cleanup_execute(path, branch, unlock)
    print(result_msg)
    return 0 if success else 1


def _cleanup_verify_all_gates(
    path: str,
    branch: str,
    force: bool
) -> int:
    """
    執行三閘門驗證

    返回 0 表示全部通過（可進行清理），1 表示被阻擋。

    W16 修復：認知負擔指數 = 10 (<= 10)

    Args:
        path: worktree 絕對路徑
        branch: 分支名稱
        force: 是否略過 Level 2/3 警告

    Returns:
        int: 0 表示通過，1 表示阻擋
    """
    # Level 1: 未 commit 檢查（永不可繞過）
    passed, uncommitted_count = _cleanup_check_level1(path)
    if not passed:
        if isinstance(uncommitted_count, str):
            print(CleanupMessages.LEVEL1_STATUS_UNAVAILABLE.format(reason=uncommitted_count))
        else:
            print(CleanupMessages.LEVEL1_REJECTED.format(count=uncommitted_count))
        return 1

    if uncommitted_count == 0:
        print(f"  Level 1 檢查：通過（無未 commit 變更）")
    else:  # 半刪 worktree：變更皆為已追蹤檔刪除，走收尾路徑
        print(f"  Level 1 檢查：通過（{uncommitted_count} 個變更皆為已追蹤檔刪除，走半刪收尾路徑）")

    # M2 修復：拆分 Level 2/3 驗證邏輯
    passed, exit_code = _cleanup_check_level2_and_3(branch, force)
    if exit_code != 0:
        return exit_code

    print()
    return 0


def _cleanup_single(
    worktree: dict,
    ticket_id: str,
    force: bool,
    unlock: bool = False
) -> int:
    """
    清理指定 worktree（精確模式核心邏輯）

    依序執行三閘門安全檢查，通過後執行 git worktree remove + git branch -d。

    W16 修復：認知負擔指數 = 8 (<= 10)
    拆分出：_cleanup_verify_all_gates(指數 10), _cleanup_execute_and_report(指數 6),
    _cleanup_print_initial_header(指數 2)

    Args:
        worktree: worktree 資訊字典（含 path, branch 等欄位）
        ticket_id: Ticket ID（用於錯誤訊息）
        force: 是否略過 Level 2/3 警告閘門

    Returns:
        int: exit code（0 成功，1 被閘門阻擋或執行失敗）
    """
    path = worktree.get("path", "")
    branch = worktree.get("branch", f"feat/{ticket_id}")

    _cleanup_print_initial_header(ticket_id)

    # 執行三閘門驗證
    if _cleanup_verify_all_gates(path, branch, force) != 0:
        return 1

    # 執行清理
    return _cleanup_execute_and_report(path, branch, unlock)


def _cleanup_filter_feature_worktrees(worktrees: list[dict]) -> list[dict]:
    """
    篩選非保護分支的 worktree

    Args:
        worktrees: 完整 worktree 列表

    Returns:
        list[dict]: 只含 feature worktree 的列表
    """
    feature_worktrees = []
    for wt in worktrees:
        branch = wt.get("branch", "")
        # H2 修復：改用 is_protected_branch() 函式，消除定義不同步
        is_protected = is_protected_branch(branch) if branch else False
        if not is_protected and not wt.get("detached", False):
            feature_worktrees.append(wt)
    return feature_worktrees


def _ticket_not_removable_reason(ticket_id: Optional[str]) -> Optional[str]:
    """票號缺席、非終態或查不到時回理由。"""
    if not ticket_id:
        return CleanupMessages.NOT_REMOVABLE_NO_TICKET
    try:
        status = _query_ticket_status(ticket_id)
    except (TicketStatusUnavailable, OSError) as exc:
        return CleanupMessages.NOT_REMOVABLE_TICKET_QUERY.format(reason=exc)
    if status.lower() in (TICKET_COMPLETED_STATUS, TICKET_CLOSED_STATUS):
        return None
    return CleanupMessages.NOT_REMOVABLE_TICKET_STATUS.format(status=status)


def _tree_not_removable_reason(worktree_path: str) -> Optional[str]:
    """不接受半刪狀態：直接讀 status，不經 Level 1 的收尾放行。"""
    try:
        clean, count = _check_working_tree_clean(worktree_path)
    except WorkingTreeStatusUnavailable as exc:
        return CleanupMessages.NOT_REMOVABLE_STATUS_UNAVAILABLE.format(reason=exc)
    return None if clean else CleanupMessages.NOT_REMOVABLE_DIRTY.format(count=count)


def _lock_not_removable_reason(worktree_path: str, branch: str) -> Optional[str]:
    state = _inspect_lock(worktree_path, branch)
    if state.error:
        return CleanupMessages.NOT_REMOVABLE_LOCKED.format(
            reason=CleanupMessages.NOT_REMOVABLE_LOCK_UNAVAILABLE.format(error=state.error))
    if state.reason is None or state.own_lock:
        return None
    return CleanupMessages.NOT_REMOVABLE_LOCKED.format(reason=state.reason or "（無原因）")


def _load_dispatches() -> list[dict]:
    """讀派發狀態檔；檔案不存在回空清單。

    不用 dispatch_tracker._read_state：它讀檔失敗時也回空清單，分不出「沒有派發」與「讀不到」。

    Raises:
        ImportError / OSError / ValueError: 讀不到（呼叫端據此判為不可清）
    """
    from lib.dispatch_tracker import get_state_file_path

    state_file = get_state_file_path(Path(get_project_root()))
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    entries = data.get("dispatches") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError(f"{state_file} 沒有 dispatches 清單")
    return entries


def _dispatch_points_to(entry: dict, worktree_path: str, branch: str) -> bool:
    checkout = str(entry.get("work_checkout") or "")
    if checkout and os.path.realpath(checkout) == os.path.realpath(worktree_path):
        return True
    return entry.get("branch_name") == branch


def _dispatch_not_removable_reason(worktree_path: str, branch: str, ticket_id: Optional[str]) -> Optional[str]:
    """擋下：同票且回合未結束的條目（不論指向何處），或指向此 worktree 的他票條目。

    非隔離派發的 work_checkout 記的是派發者所在 checkout、branch_name 不是分支名，
    只比對指向會漏掉在此 worktree 工作中的同票代理人。同票且回合已結束者不擋。
    """
    try:
        entries = _load_dispatches()
    except (ImportError, OSError, ValueError) as exc:
        return CleanupMessages.NOT_REMOVABLE_DISPATCH_UNAVAILABLE.format(reason=exc)
    for entry in entries:
        if ticket_id and entry.get("ticket_id") == ticket_id:
            blocks = not entry.get("turn_ended_at")
        else:
            blocks = _dispatch_points_to(entry, worktree_path, branch)
        if blocks:
            return CleanupMessages.NOT_REMOVABLE_DISPATCHED
    return None


def _main_checkout_not_removable_reason(worktree_path: str) -> Optional[str]:
    """主 checkout 的 git-dir 與 common-dir 相同（linked worktree 則否）。"""
    ok, output = run_git_command(["rev-parse", "--git-dir", "--git-common-dir"], cwd=worktree_path)
    lines = output.splitlines()
    if not ok or len(lines) != 2:
        return CleanupMessages.NOT_REMOVABLE_MAIN_UNKNOWN.format(error=output)
    git_dir, common_dir = (os.path.realpath(os.path.join(worktree_path, line)) for line in lines)
    return CleanupMessages.NOT_REMOVABLE_MAIN_CHECKOUT if git_dir == common_dir else None


def _caller_is_inside(worktree_path: str) -> bool:
    """呼叫者 cwd 位於 worktree 內；cwd 讀不到時視為在內（不清除）。"""
    try:
        cwd = os.path.realpath(os.getcwd())
    except OSError as exc:
        sys.stderr.write(f"[WARNING] cleanup 讀不到呼叫者 cwd：{exc}\n")
        return True
    root = os.path.realpath(worktree_path)
    return cwd == root or cwd.startswith(root + os.sep)


def not_removable_reasons(worktree: dict) -> list[str]:
    """worktree 不可自動清理的理由；空清單表示可清。

    掃描、--merged、--if-removable 是否可清都只由本函式判定。
    """
    path = worktree.get("path", "")
    branch = worktree.get("branch", "")
    ticket_id = _extract_ticket_id_from_worktree(worktree)
    reasons = [
        _main_checkout_not_removable_reason(path),
        _ticket_not_removable_reason(ticket_id),
        _tree_not_removable_reason(path),
        None if _branch_delivered(branch) else CleanupMessages.NOT_REMOVABLE_NOT_DELIVERED,
        _lock_not_removable_reason(path, branch),
        _dispatch_not_removable_reason(path, branch, ticket_id),
        CleanupMessages.NOT_REMOVABLE_CALLER_INSIDE if _caller_is_inside(path) else None,
    ]
    return [reason for reason in reasons if reason]


def _gate_category(worktree: dict) -> tuple[str, "int | str | None"]:
    """不可清者在三層閘門中的分類：(unsafe, 變更數或原因)、(未 push／未合併, None)、("", None)。"""
    passed_l1, uncommitted = _cleanup_check_level1(worktree.get("path", ""))
    if not passed_l1:
        return "unsafe", uncommitted
    branch = worktree.get("branch", "")
    if not _cleanup_check_level2(branch)[0]:
        return "未 push", None
    if not _cleanup_check_level3(branch)[0]:
        return "未合併", None
    return "", None


def _cleanup_classify_worktrees(
    feature_worktrees: list[dict],
) -> tuple[list[str], list[tuple], list[tuple], list[tuple]]:
    """
    分類 feature worktree

    是否列入 safe_to_clean 只由 not_removable_reasons 決定；不可清者再依三層閘門分組：
    - warnings: 未 push 或未合併（附 --force 提示）
    - unsafe: 有未 commit 變更
    - blocked: 通過三層閘門但不可清（附理由，不給清理指令）

    Args:
        feature_worktrees: feature worktree 列表

    Returns:
        tuple[list, list, list, list]: (safe_to_clean, warnings, unsafe, blocked)
    """
    safe_to_clean, warnings, unsafe, blocked = [], [], [], []

    for wt in feature_worktrees:
        branch = wt.get("branch", "")
        name = _extract_ticket_id_from_worktree(wt) or branch
        reasons = not_removable_reasons(wt)
        if not reasons:
            safe_to_clean.append(name)
            continue
        category, uncommitted = _gate_category(wt)
        if category == "unsafe":
            unsafe.append((name, uncommitted))
        elif category:
            warnings.append((name, branch, category))
        else:
            blocked.append((name, branch, CleanupMessages.REASON_SEPARATOR.join(reasons)))

    return safe_to_clean, warnings, unsafe, blocked


def _cleanup_target_arg(identifier: str) -> str:
    """掃描識別字轉為 cleanup 可解析的參數：ticket ID 走 positional，其餘分支名走 --branch。"""
    if is_valid_ticket_id(identifier):
        return identifier
    return f"--branch {shlex.quote(identifier)}"


def _cleanup_print_scan_report(
    safe_to_clean: list[str],
    warnings: list[tuple],
    unsafe: list[tuple],
    blocked: list[tuple],
) -> None:
    """
    格式化輸出 cleanup 掃描報告

    Args:
        safe_to_clean: 建議清理的 ticket ID 清單
        warnings: 警告清單（ticket_id, branch, reason）
        unsafe: 不安全清單（ticket_id, uncommitted_count）
        blocked: 通過三層閘門但不可清者（ticket_id, branch, reasons），不印清理指令
    """
    print(CleanupMessages.SCAN_HEADER)
    print("━" * CLEANUP_OUTPUT_WIDTH)
    print()

    # 建議清理
    if safe_to_clean:
        print(CleanupMessages.SCAN_SAFE_TO_CLEAN)
        for ticket_id in safe_to_clean:
            print(f"  - {ticket_id}")
            print(f"    {CleanupMessages.SCAN_CLEANUP_HINT.format(target=_cleanup_target_arg(ticket_id))}")
        print()

    # 警告
    if warnings or blocked:
        print(CleanupMessages.SCAN_WARNING)
        for ticket_id, branch, reason in warnings:
            print(f"  - {ticket_id} ({branch})  [{reason}]")
            print(f"    {CleanupMessages.SCAN_FORCE_HINT.format(target=_cleanup_target_arg(ticket_id))}")
        for ticket_id, branch, reason in blocked:
            print(f"  - {ticket_id} ({branch})  [{reason}]")
        print()

    # 不安全
    if unsafe:
        print(CleanupMessages.SCAN_UNSAFE)
        for ticket_id, uncommitted in unsafe:
            detail = f"無法確認狀態：{uncommitted}" if isinstance(uncommitted, str) else f"{uncommitted} 個未 commit 變更"
            print(f"  - {ticket_id}  [{detail}]")
            print("    請先 commit 後再清理。")
        print()


def _cleanup_scan_all() -> int:
    """
    掃描所有 worktree 並分類輸出建議（掃描模式）

    逐一評估每個 worktree 的安全狀態，輸出分類報告：
    - 建議清理（已合併、乾淨）
    - 警告（未 push 或未合併）
    - 不安全（有未 commit 變更）

    Returns:
        int: exit code（永遠返回 0，僅輸出資訊）
    """
    worktrees = get_worktree_list()

    # 篩選非主倉庫的 worktree
    feature_worktrees = _cleanup_filter_feature_worktrees(worktrees)

    if not feature_worktrees:
        print(CleanupMessages.SCAN_NO_CLEANUP_NEEDED)
        return 0

    # 分類 worktree
    # 輸出報告
    _cleanup_print_scan_report(*_cleanup_classify_worktrees(feature_worktrees))

    return 0


def _scratch_files(worktree_path: str) -> list[str]:
    """worktree 內 scratch/ 的檔案（相對 worktree 根），供清除前列出。"""
    root = Path(worktree_path)
    return sorted(
        item.relative_to(root).as_posix()
        for item in (root / "scratch").rglob("*")
        if item.is_file() or item.is_symlink()
    )


def _print_merged_plan(removable: list[dict], skipped: list[tuple]) -> None:
    """執行前先印出將清除與略過的清單。"""
    print(CleanupMessages.MERGED_REMOVE_HEADER)
    for wt in removable:
        print(f"  - {_extract_ticket_id_from_worktree(wt)} ({wt['branch']})  {wt['path']}")
        for name in _scratch_files(wt["path"]):
            print(f"      {name}")
    if not removable:
        print(CleanupMessages.MERGED_NONE)
    print(CleanupMessages.MERGED_SKIP_HEADER)
    for wt, reasons in skipped:
        name = _extract_ticket_id_from_worktree(wt) or wt.get("branch", "")
        print(f"  - {name}  [{CleanupMessages.REASON_SEPARATOR.join(reasons)}]")
    if not skipped:
        print(CleanupMessages.MERGED_NONE)


def cmd_cleanup_merged() -> int:
    """--merged：清除全部可清的 worktree。任一移除失敗回 1，其餘照常處理。"""
    judged = [
        (wt, not_removable_reasons(wt))
        for wt in _cleanup_filter_feature_worktrees(get_worktree_list())
    ]
    removable = [wt for wt, reasons in judged if not reasons]
    _print_merged_plan(removable, [(wt, reasons) for wt, reasons in judged if reasons])
    exit_codes = [_cleanup_execute_and_report(wt["path"], wt["branch"]) for wt in removable]
    return 1 if any(exit_codes) else 0


def cmd_cleanup_if_removable(ticket_id: str) -> int:
    """--if-removable：可清就清；不可清印理由回 0；沒有對應 worktree 不輸出回 0。"""
    worktree = _find_target_worktree(get_worktree_list(), ticket_id)
    if worktree is None:
        return 0
    reasons = not_removable_reasons(worktree)
    if reasons:
        print(CleanupMessages.SKIPPED.format(reasons=CleanupMessages.REASON_SEPARATOR.join(reasons)))
        return 0
    return _cleanup_execute_and_report(worktree["path"], worktree["branch"])


def _cleanup_find_by_branch(branch: str) -> Optional[dict]:
    """以分支名查詢 worktree；找不到輸出訊息並回傳 None。"""
    for wt in get_worktree_list():
        if wt.get("branch") == branch:
            return wt
    print(f"[阻擋] 找不到分支 {branch} 的 worktree")
    return None


def cmd_cleanup(
    ticket_id: Optional[str] = None, force: bool = False, branch: Optional[str] = None,
    unlock: bool = False,
) -> int:
    """
    cleanup 子命令 — 三閘門安全清理 worktree

    無參數時執行掃描模式，列出可清理和需注意的 worktree。
    有 ticket_id 時執行精確模式，清理指定 worktree。
    --force 略過 Level 2 和 Level 3 警告（但 Level 1 永不可繞過）。

    Args:
        ticket_id: 可選，指定清理特定 Ticket 的 worktree
        force: 若 True，略過警告閘門直接執行

    Returns:
        int: exit code（0 成功/掃描完成，1 失敗/被阻擋）
    """
    # --branch：用於萃取不到 ticket ID 的 worktree-agent-<id>，同樣經三閘門
    if branch:
        worktree = _cleanup_find_by_branch(branch)
        if worktree is None:
            return 1
        return _cleanup_single(worktree, branch, force, unlock)

    # 無參數：掃描模式
    if ticket_id is None:
        return _cleanup_scan_all()

    # 有參數：精確模式

    # Step 1-2: 驗證 Ticket ID 格式並查詢 worktree（共用函式）
    worktree = _validate_and_find_worktree(ticket_id)
    if worktree is None:
        return 1

    # Step 3: 執行清理
    return _cleanup_single(worktree, ticket_id, force, unlock)
