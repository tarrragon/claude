"""Ticket md auto-commit 薄封裝。

承接 ANA 結論：ticket body 經 append-log 寫入後若停留於
未 commit 的 working tree，會被 ``git checkout -- <file>`` / ``git reset --hard``
/ ``git stash`` 還原回 create commit 的 placeholder 版本而遺失。

根因解：append-log 寫入後立即 auto-commit ticket md，使 body 即時進 commit
歷史，三種 git 還原全失效。

本模組僅提供薄封裝（便於測試 patch），不含 append-log 主邏輯。

提交機制由「精確路徑 add + pathspec commit」改為委派
``ticket_system.lib.git_ops.commit_files_isolated``（GIT_INDEX_FILE 全程隔離
共用 index，與 ``ticket-md-auto-commit-hook.py``、``lifecycle.complete()``
共用同一實作）。原本自帶的 ``_run_git`` / 重試 / timeout 常數已隨此改動
移除——提交機制的 git 呼叫、重試、timeout 全由 ``git_ops`` 負責，測試涵蓋
移至 ``test_git_ops.py``。本模組保留的職責收斂為：commit message 組裝
（含 session trailer）與狀態字串轉譯。
"""
from __future__ import annotations

import os
import random
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Sequence, Tuple

from .git_ops import (
    AUTO_COMMIT_RELAY_HEADER,
    _is_cas_rejection,
    _is_lock_contention,
    _lock_paths_from_error,
    _run_git,
    commit_files_isolated,
    hook_log_dir,
    relay_guard_stderr,
)
from .lease import resolve_current_session_id
from . import pending_commit
from .ticket_validator import validate_ticket_id

# ``ticket create`` 建票成功但 auto-commit 最終失敗時的專用 exit code。取 75
# （sysexits EX_TEMPFAIL：暫時性失敗，稍後可重試），與建票失敗（1）、用法錯誤（2）區分。
EXIT_AUTO_COMMIT_FAILED = 75

# git_ops._stale_lock_diagnosis 附在過期殘骸鎖錯誤文字內的標記；出現即不重試。
_STALE_DIAGNOSIS_MARK = "[殘骸診斷]"

# 暫時性鎖競爭的退避重試：等待（sleep）總和上限 5 秒，依序等 0.5、1、2 秒，其後每次 2 秒，
# 超出預算即停；預算只計 sleep，不含 git 嘗試本身耗時。
_COMMIT_RETRY_BUDGET_SECONDS = 5.0
# 重試等待的接縫：測試只替換此名稱，不改寫全域 ``time.sleep``
# （後者會被 subprocess 輪詢呼叫，污染測試假時鐘）。
_sleep = time.sleep
_COMMIT_RETRY_BACKOFF_SECONDS = (0.5, 1.0, 2.0)
# 可重試失敗至少重試的次數，不受牆鐘影響（高負載下單次嘗試可耗時數秒，
# 若牆鐘先用盡會在零重試下放棄）。
_COMMIT_MIN_RETRIES = 3
# 最少重試次數之外的額外重試，其牆鐘（自首次嘗試起算）上限；須遠小於呼叫端 hook timeout（30 秒）。
_COMMIT_RETRY_WALL_CAP_SECONDS = 20.0
# CAS 拒絕的重試：與鎖競爭分開計次。上限取 60 秒是因單次嘗試含守衛預驗證可耗時數秒。
_CAS_RETRY_MAX = 20
_CAS_RETRY_WALL_CAP_SECONDS = 60.0
_CAS_RETRY_DELAY_MAX_SECONDS = 0.05
# 亂數接縫：測試替換此名稱以固定等待秒數。
_random = random.random
# 時鐘接縫：測試可注入假時鐘，使重試判定不受 git 子程序實際耗時影響。
_clock = time.monotonic

# git_ops.commit_files_isolated 回傳的 status（committed/empty/failed）轉譯為
# 本模組既有呼叫端（ticket_system.commands.*）慣用的狀態字串。「not_git_repo」
# 與「git_failed」在 git_ops 的回傳裡已無法區分（皆為 "failed"）——查證所有
# 呼叫端（grep `commit_status in`）皆以 `("not_git_repo", "git_failed")` 群組
# 判斷，從未單獨比對 "not_git_repo"，故此收斂不改變任何呼叫端行為。
_STATUS_MAP = {
    "committed": "committed",
    "empty": "no_change",
    "failed": "git_failed",
}


def _auto_commit_ticket_md(
    path: str,
    ticket_id: str,
    section: str,
    operation: str = "append-log",
    extra_paths: Optional[Sequence[str]] = None,
    append_lines: Optional[Dict[str, str]] = None,
    result_out: Optional[dict] = None,
) -> str:
    """精確路徑 auto-commit 單一 ticket md。

    ``result_out`` 給定時以 ``commit_files_isolated`` 的完整結果（含 ``error``）
    填入，供呼叫端輸出失敗原因；回傳值語意不變。目錄非 git repo 時回傳
    ``"not_git_repo"``（無 repo 可提交，與提交失敗區分）。

    設計（改用隔離索引 CAS）：
    - 提交機制委派 ``git_ops.commit_files_isolated``：``GIT_INDEX_FILE`` 指向
      獨立臨時 index，全程不觸碰共用 index，提交內容只由本函式傳入的單一
      路徑決定，不受共用 index 任何並行寫入影響（舊版「add 後再 pathspec
      commit」在 add 與 commit 之間仍有 TOCTOU 窗口——並行寫入者可在此窗口
      覆寫共用 index 中本路徑的 entry，使提交後共用 index 停在過期快照）。
    - commit message 格式：``chore(<ticket_id>): <operation> <section>``；
      session_id 可解析時附加 git trailer ``Session: <id>``（空白行分隔，
      多 PM session 協調層落地：commit author 同名無法歸屬 session，
      trailer 提供機械可讀的歸屬欄位）。無法解析時完全省略此段，不虛構
      session_id。``%s``（subject）不受影響，僅 body 新增此段。
    - 空 commit 防護：``commit_files_isolated`` 內建「write-tree 結果與
      HEAD tree 相同」短路（狀態 ``empty``），不產生空 commit、不報錯。
    - 不使用 ``--no-verify``（``commit_files_isolated`` 走 plumbing
      commit-tree，天然不觸發任何 pre-commit/commit-msg hook——非刻意繞過，
      guard 存在的目的是攔截「範圍不明的裸 commit」，此路徑以提交前後的
      自我驗證取代 guard 的把關角色，見 ``git_ops`` 模組 docstring）。

    cwd 採 ticket md 所在目錄，讓 git 自動解析其所屬 repo（worktree 場景下
    commit 進 worktree 分支，complete merge 帶回 main）。

    新增 operation 參數取代原硬編 "append-log" 字面，避免
    add-spawn-request / resolve-spawn-request 等非 append-log 呼叫端的
    commit 訊息被誤標。預設值維持 "append-log"，既有呼叫端（未傳此參數）
    的 commit 訊息格式逐字不變（向後相容）。

    Args:
        path: ticket md 絕對路徑
        ticket_id: 主 ticket id（用於 commit message）
        section: 寫入的 section 名稱（用於 commit message）
        operation: 實際呼叫端操作名（用於 commit message，預設
            "append-log" 保留既有呼叫端行為不變）
        extra_paths: 同一提交要一併整檔納入的旁路寫入檔（如 create 的
            ``--source-ticket`` 來源票）。預設 None，既有呼叫端不變。
        append_lines: 路徑 -> 本次追加文字，該檔以「HEAD 版本 + 追加文字」
            提交而非整檔（如 topic-assignments.txt 這類多寫入者 append-only
            檔，整檔提交會吸入他人未提交的行）。預設 None。

    Returns:
        其中一個狀態字串：
        - ``"committed"``  已產生 commit
        - ``"no_change"``  body 無變更，graceful skip（不產生空 commit；正常情況，呼叫端不警告）
        - ``"git_failed"`` git 操作失敗（含目錄非 git repo、add/commit 步驟失敗、
          提交範圍自我驗證不符、HEAD 並行移動導致 CAS 放棄），graceful skip
          （呼叫端應警告）。改用 ``git_ops.commit_files_isolated`` 前另有獨立的
          ``"not_git_repo"`` 狀態；改用後兩者在底層已無法區分（皆回傳
          "failed"），故收斂為單一狀態——既有呼叫端一律以
          ``in ("not_git_repo", "git_failed")`` 群組判斷，行為不受影響。

    Raises:
        本函式不主動拋例外；呼叫端仍應以 try/except 包圍以涵蓋
        subprocess 環境級異常（如 git 未安裝 OSError），符合 graceful degrade。
    """
    md_path = Path(path)
    cwd = str(md_path.parent)

    message = f"chore({ticket_id}): {operation} {section}"
    session_id = resolve_current_session_id()
    if session_id:
        # git trailer 慣例：空白行 + "Key: Value"；session_id 無法解析
        # 時完全省略此段，不虛構值（規則 4 可觀測性的反面：寧缺不假）。
        message = f"{message}\n\nSession: {session_id}"

    paths = [str(md_path), *(extra_paths or ())]
    # append_lines 僅在有值時才傳入，既有呼叫端的 commit_files_isolated 呼叫形態不變
    extra_kwargs = {"append_lines": append_lines} if append_lines else {}
    result = commit_files_isolated(paths, message, cwd=cwd, **extra_kwargs)
    relay_guard_stderr(result, AUTO_COMMIT_RELAY_HEADER)
    if result_out is not None:
        result_out.update(result)
    status = _STATUS_MAP[result["status"]]
    if status == "git_failed" and "not a git repository" in (result.get("error") or "").lower():
        return "not_git_repo"
    return status


def _is_retryable_commit_failure(error: str) -> bool:
    """暫時性競爭（鎖或 HEAD 前進的 CAS 拒絕）才值得重試；殘骸鎖重試只是空等。

    CAS 先判：殘骸診斷掃描全部 ref 鎖，無關分支的過期鎖也會附在 CAS 錯誤之後。
    """
    if _is_cas_rejection(error):
        return True
    if _STALE_DIAGNOSIS_MARK in error:
        return False
    return _is_lock_contention(error)


def _failure_class(error: str) -> str:
    """日誌用失敗類別，判定順序與重試分類一致。"""
    if _is_cas_rejection(error):
        return "cas"
    return "lock" if _is_lock_contention(error) else "other"


_RETRY_LOG_NAME = "ticket-commit-retry"
# 測試 seam：None 走 hook_log_dir（worktree 內解析到主 repo）；非 None 時相對 repo root
# 拼接（絕對路徑原樣使用），供 conftest 把日誌導向 tmp。
_RETRY_LOG_DIR: Optional[str] = None


def _retry_log_dir(base: str) -> str:
    if _RETRY_LOG_DIR is not None:
        return os.path.join(base, _RETRY_LOG_DIR)
    return hook_log_dir(_RETRY_LOG_NAME)


def _failure_reason(error: str) -> str:
    """日誌用失敗原因：CAS 拒絕與鎖名分開記，供統計並行失敗率。"""
    if _is_cas_rejection(error):
        return "cas_rejected"
    locks = _lock_paths_from_error(error)
    return "lock:" + ",".join(os.path.basename(p) for p in locks) if locks else "other"


def _log_commit_event(
    ticket_path: str, event: str, ticket_id: str, attempt: int, waited_s: float, error: str
) -> None:
    """重試／最終失敗寫入檔案日誌；寫入失敗只寫 stderr，不影響提交結果。"""
    import sys

    cwd = str(Path(ticket_path).parent)
    ticket_file_exists = Path(ticket_path).is_file()

    detail = (error or "").splitlines()[0] if error else ""
    line = (
        f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {event} ticket={ticket_id} "
        f"attempt={attempt} waited_s={waited_s:.2f} class={_failure_class(error)} "
        f"reason={_failure_reason(error)} detail={detail}\n"
    )
    try:
        # 票檔不存在或解析不到 repo root 時不退回 process cwd（會寫進無關 repo
        # 的日誌），只寫 stderr
        ok, root, _err = _run_git(["git", "rev-parse", "--show-toplevel"], cwd=cwd)
        if not (ticket_file_exists and ok and root.strip()):
            sys.stderr.write(f"[WARNING] 提交重試日誌未寫檔（無法解析 repo）：{line}")
            return
        base = root.strip()
        log_dir = _retry_log_dir(base)
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, "retry-" + time.strftime("%Y%m%d") + ".log")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError as exc:
        sys.stderr.write(f"[WARNING] 提交重試日誌寫入失敗：{exc}\n")


def _plan_cas_retry(retry_no: int, elapsed: float) -> Tuple[float, bool]:
    """CAS 拒絕的第 ``retry_no`` 次重試：回傳 ``(等待秒數, 是否可重試)``。

    HEAD 已前進，重建 commit 即可再試，故只加短隨機量打散同步的競爭者。
    """
    delay = _random() * _CAS_RETRY_DELAY_MAX_SECONDS
    may_retry = retry_no <= _COMMIT_MIN_RETRIES or (
        retry_no <= _CAS_RETRY_MAX and elapsed + delay <= _CAS_RETRY_WALL_CAP_SECONDS
    )
    return delay, may_retry


def _plan_lock_retry(retry_no: int, elapsed: float, waited: float) -> Tuple[float, bool]:
    """鎖競爭的第 ``retry_no`` 次重試：回傳 ``(等待秒數, 是否可重試)``。"""
    base = _COMMIT_RETRY_BACKOFF_SECONDS[
        min(retry_no - 1, len(_COMMIT_RETRY_BACKOFF_SECONDS) - 1)
    ]
    delay = base * (0.5 + _random())
    may_retry = retry_no <= _COMMIT_MIN_RETRIES or (
        waited + delay <= _COMMIT_RETRY_BUDGET_SECONDS
        and elapsed + delay <= _COMMIT_RETRY_WALL_CAP_SECONDS
    )
    return delay, may_retry


def retry_commit_attempt(
    attempt: Callable[[], Tuple[str, str]], log_path: str, ticket_id: str
) -> Dict[str, object]:
    """執行 ``attempt``（回傳 ``(status, error)``），git_failed 且屬暫時性競爭時重試。

    CAS 拒絕與鎖競爭分開計次與等待：
    - CAS 拒絕：短隨機等待後重建。前 ``_COMMIT_MIN_RETRIES`` 次必做，其後至多到
      ``_CAS_RETRY_MAX`` 次且牆鐘不超過 ``_CAS_RETRY_WALL_CAP_SECONDS``。
    - 鎖競爭：帶隨機係數的退避。前 ``_COMMIT_MIN_RETRIES`` 次必做，其後須同時滿足
      鎖競爭累計 sleep 不超過 ``_COMMIT_RETRY_BUDGET_SECONDS`` 與牆鐘不超過
      ``_COMMIT_RETRY_WALL_CAP_SECONDS``。
    牆鐘自首次嘗試起算。絕不移除任何鎖檔。每次重試與最終失敗各寫一筆檔案日誌
    （``log_path`` 用於解析 repo root）。回傳 ``{"status", "error", "attempts"}``；
    ``error`` 僅在最終 status 為 git_failed 時有值，供呼叫端輸出失敗原因。
    """
    start = _clock()
    attempts = cas_retries = lock_retries = 0
    waited = lock_waited = 0.0
    while True:
        status, error = attempt()
        attempts += 1
        if status != "git_failed":
            return {"status": status, "error": None, "attempts": attempts}
        delay, may_retry = 0.0, False
        is_cas = _is_cas_rejection(error)
        if _is_retryable_commit_failure(error):
            elapsed = _clock() - start
            if is_cas:
                cas_retries += 1
                delay, may_retry = _plan_cas_retry(cas_retries, elapsed)
            else:
                lock_retries += 1
                delay, may_retry = _plan_lock_retry(lock_retries, elapsed, lock_waited)
        if not may_retry:
            _log_commit_event(log_path, "final_failure", ticket_id, attempts, waited, error)
            return {"status": status, "error": error, "attempts": attempts}
        _log_commit_event(log_path, "retry", ticket_id, attempts, delay, error)
        _sleep(delay)
        waited += delay
        if not is_cas:
            lock_waited += delay


def auto_commit_ticket_md_with_retry(*args, **kwargs) -> Dict[str, object]:
    """呼叫 ``_auto_commit_ticket_md``，git_failed 且屬暫時性競爭時退避重試。

    預算語意見 ``retry_commit_attempt``。回傳 ``{"status", "error", "attempts"}``。
    """
    ticket_id = str(args[1]) if len(args) > 1 else str(kwargs.get("ticket_id", ""))
    log_path = str(args[0] if args else kwargs["path"])

    def attempt() -> Tuple[str, str]:
        detail: Dict[str, Optional[str]] = {}
        status = _auto_commit_ticket_md(*args, result_out=detail, **kwargs)
        return status, detail.get("error") or ""

    return retry_commit_attempt(attempt, log_path, ticket_id)


def commit_files_isolated_with_retry(
    commit_fn: Callable[..., Dict[str, object]],
    paths: Sequence[str],
    message: str,
    ticket_id: str,
    cwd: str,
    log_path: Optional[str] = None,
    relay_header: Optional[str] = AUTO_COMMIT_RELAY_HEADER,
    **kwargs,
) -> Dict[str, object]:
    """以 ``commit_fn``（``commit_files_isolated`` 形）提交，鎖競爭與 CAS 拒絕時重試。

    供 complete 收尾與 track commit 使用；回傳 ``commit_fn`` 最後一次的完整結果並附
    ``attempts``。``commit_fn`` 由呼叫端傳入，使呼叫端模組的測試替身仍有效。
    ``log_path`` 為重試日誌解析 repo 用的票檔路徑，預設取 ``paths`` 第一項。
    提交成功時以 ``relay_header`` 轉印守衛的 stderr；呼叫端自行轉印時傳 None。
    """
    last: Dict[str, object] = {}

    def attempt() -> Tuple[str, str]:
        last.clear()
        last.update(commit_fn(list(paths), message, cwd=cwd, **kwargs))
        return _STATUS_MAP[str(last.get("status"))], str(last.get("error") or "")

    outcome = retry_commit_attempt(attempt, str(log_path or paths[0]), ticket_id)
    if relay_header is not None:
        relay_guard_stderr(last, relay_header)
    return {**last, "attempts": outcome["attempts"]}


_CONTENT_GUARD_NAME = "git-ref-transaction-content-guard"
_HOMOGLYPH_GUARD_NAME = "homoglyph-guard"
_HOMOGLYPH_SKIP_MARKER = "[skip homoglyph]"


def classify_commit_failure(error: str) -> str:
    """失敗原文分類：lock / cas / content_guard / hook / other，供補救文案分支。"""
    if _is_cas_rejection(error):
        return "cas"
    if _lock_paths_from_error(error):
        return "lock"
    if _CONTENT_GUARD_NAME in error:
        return "content_guard"
    if "hook" in error.lower() or "DENY" in error:
        return "hook"
    return "other"


def paths_in_head(paths: Sequence[str], cwd: str) -> Optional[list]:
    """回傳 ``paths`` 中存在於 HEAD 的路徑；查詢失敗（非 repo、尚無提交）回 None。"""
    found = []
    for path in paths:
        ok, out, _err = _run_git(["git", "ls-tree", "--name-only", "HEAD", "--", path], cwd=cwd)
        if not ok:
            return None
        if out.strip():
            found.append(path)
    return found


def _committable_paths(paths: Sequence[str], cwd: str) -> list:
    """去掉工作區與 HEAD 皆無的路徑（交給 git 會 pathspec 不符）；查詢失敗不過濾。"""
    missing = [p for p in paths if not os.path.exists(p)]
    tracked = paths_in_head(missing, cwd) if missing else []
    if tracked is None:
        return list(paths)
    return [p for p in paths if p not in missing or p in tracked]


def _group_paths_by_ticket(ticket_id: str, paths: Sequence[str]) -> Dict[str, list]:
    """依票檔檔名分組；非票檔併入主票（``ticket track commit`` 拒收他票的票檔）。"""
    groups: Dict[str, list] = {ticket_id: []}
    for path in paths:
        stem = Path(path).stem
        owner = stem if path.endswith(".md") and validate_ticket_id(stem) else ticket_id
        groups.setdefault(owner, []).append(path)
    return {owner: owned for owner, owned in groups.items() if owned}


def _track_commit_line(ticket_id: str, message: str, paths: Sequence[str]) -> str:
    return (
        f"補救指令：ticket track commit {ticket_id} -m \"{message}\" -- {' '.join(paths)}"
        "（隔離索引提交；不要用裸 git commit）"
    )


def _per_ticket_remedies(
    kind: str, error: str, ticket_id: str, operation: str, section: str,
    paths: Sequence[str],
) -> list:
    """content_guard 與 cas 的補救：每張票各一條 ``ticket track commit``。"""
    marker, lead = "", "重跑下列指令即可。"
    if kind == "content_guard" and _HOMOGLYPH_GUARD_NAME in error:
        marker = f" {_HOMOGLYPH_SKIP_MARKER}"
        lead = (
            "形似字檢查擋下：請先核對上方命中行，確認為有意內容後才執行下列指令"
            f"（放行標記 {_HOMOGLYPH_SKIP_MARKER} 不會自動加入）。"
        )
    elif kind == "content_guard":
        lead = "內容守衛擋下：依守衛訊息修正內容後，執行下列指令。"
    return [lead] + [
        _track_commit_line(owner, f"chore({owner}): {operation} {section}{marker}", owned)
        for owner, owned in _group_paths_by_ticket(ticket_id, paths).items()
    ]


def format_write_command_commit_failure(
    label: str, ticket_path: str, ticket_id: str, section: str,
    operation: str, error: str, attempts: int,
    extra_paths: Sequence[str] = (),
) -> str:
    """寫入命令 auto-commit 最終失敗的可見警告：原因、鎖檔路徑、補救指令。

    與 create 的警告同形（見 ``create._format_commit_failure_warning``），差別是
    寫入已落在 working tree 的既有票檔，補救指令的 commit message 依 operation 組出。
    多票命令以 ``extra_paths`` 傳入其餘票檔：content_guard 與 cas 逐票各給一條指令，
    其餘類別以單一指令列出全部路徑。
    """
    lines = [
        f"[WARNING] [{label}] {ticket_id} 已寫入 working tree 但 auto-commit 失敗"
        f"（嘗試 {attempts} 次）；尚未入庫，exit code {EXIT_AUTO_COMMIT_FAILED}。",
        f"失敗原因：{error or '（git 未回報原因）'}",
    ]
    lock_paths = _lock_paths_from_error(error, str(Path(ticket_path).parent))
    if lock_paths:
        lines.append("鎖檔路徑：" + "；".join(lock_paths))
        lines.append(
            "鎖檔處置：工具不會自動刪除鎖。先確認沒有任何 git 行程在執行"
            "（例如 `pgrep -lf git`），再依鎖檔內容與時間判斷是否為殘骸，"
            "確認後才可手動移除。"
        )
    paths = [ticket_path, *extra_paths]
    paths = _committable_paths(paths, str(Path(ticket_path).parent)) or paths
    all_paths = " ".join(paths)
    message = f"chore({ticket_id}): {operation} {section}"
    kind = classify_commit_failure(error)
    # cas／content_guard／hook 無鎖可排除；並行派發期間裸 git commit 會被 bare-commit-guard 攔下
    if kind in ("content_guard", "cas"):
        lines += _per_ticket_remedies(kind, error, ticket_id, operation, section, paths)
    elif kind == "hook":
        lines.append(_track_commit_line(ticket_id, message, paths))
    else:
        lines.append(
            f"補救指令（鎖排除後）：git add {all_paths} && "
            f"git commit -m \"{message}\""
            "（或 `ticket track commit` 以隔離索引提交）"
        )
    return "\n".join(lines) + "\n"


def commit_ticket_md_reporting(
    label: str, ticket_path: str, ticket_id: str, section: str,
    operation: str = "append-log", **kwargs,
) -> bool:
    """寫入命令共用的 auto-commit 收尾：提交、重試、失敗時輸出 WARNING。

    多票寫入請用 ``commit_ticket_mds_reporting``（單一 commit）。

    Returns:
        True 表最終失敗（git_failed 或例外），呼叫端應以 ``EXIT_AUTO_COMMIT_FAILED``
        結束。``not_git_repo`` 印 skipped 訊息但不算失敗（無 repo 可提交）。
    """
    import sys

    extra_paths = tuple(kwargs.get("extra_paths") or ())

    def leave_marker() -> None:
        pending_commit.write(
            ticket_id, [ticket_path, *extra_paths],
            f"chore({ticket_id}): {operation} {section}",
            # 值可能是 AppendSpec（batch-complete 的工作日誌行），標記只存文字
            append_lines={
                path: getattr(value, "text", value)
                for path, value in (kwargs.get("append_lines") or {}).items()
            },
        )

    try:
        result = auto_commit_ticket_md_with_retry(
            ticket_path, ticket_id, section, operation=operation, **kwargs
        )
    except Exception as exc:
        sys.stderr.write(format_write_command_commit_failure(
            label, ticket_path, ticket_id, section, operation,
            f"{type(exc).__name__}: {exc}", 1, extra_paths,
        ))
        leave_marker()
        return True
    status = result["status"]
    if status == "not_git_repo":
        sys.stderr.write(
            f"[{label}] auto-commit skipped（not_git_repo，非致命）；"
            "body 已保留 working tree，可手動 git commit 持久化。\n"
        )
        return False
    if status == "git_failed":
        sys.stderr.write(format_write_command_commit_failure(
            label, ticket_path, ticket_id, section, operation,
            str(result.get("error") or ""), int(result.get("attempts") or 1),
            extra_paths,
        ))
        leave_marker()
        return True
    return False


def commit_ticket_mds_reporting(
    label: str, ticket_paths: Sequence[str], ticket_id: str, section: str,
    operation: str = "append-log", **kwargs,
) -> bool:
    """多票寫入命令的 auto-commit 收尾：所有票檔以單一 commit 提交。

    ``ticket_paths`` 去重、略過空字串並保留順序；第一個路徑為主票（決定 commit
    訊息的 ``ticket_id`` 與 git cwd），其餘走 ``extra_paths`` 併入同一提交。
    空清單視為無事可做（回 False，不產生 commit）。回傳語意同
    ``commit_ticket_md_reporting``。

    為何單一 commit：多票寫入是一個邏輯操作（如 set-parent 同時改舊父、新父、
    子三張），拆成逐票提交會讓中途失敗留下半套關係於歷史，也放大鎖競爭窗口。
    """
    paths = list(dict.fromkeys(str(p) for p in ticket_paths if p))
    if not paths:
        return False
    merged_extra = [*paths[1:], *(kwargs.pop("extra_paths", None) or ())]
    return commit_ticket_md_reporting(
        label, paths[0], ticket_id, section, operation=operation,
        extra_paths=list(dict.fromkeys(merged_extra)), **kwargs,
    )
