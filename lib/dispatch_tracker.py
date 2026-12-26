"""
Active Dispatch Tracker 共用模組

追蹤背景代理人的派發狀態，防止 PM 重複執行同一 Ticket。

狀態檔案：.claude/dispatch-active.json

公開 API：
- record_dispatch: 記錄新派發
- clear_dispatch: 清理已完成派發（description 比對，非 SubagentStop 路徑）
- clear_dispatch_by_ticket_id: 清理已轉終態 ticket 的所有派發記錄（ticket
  complete 事件驅動，非 SubagentStop 路徑）
- mark_turn_ended_by_handle: 依 agent_handle 錨定比對標記回合結束（named
  派發的精準路徑，先於 mark_turn_ended_by_id 呼叫）
- mark_turn_ended_by_id: 標記 agent_id 對應 entry 的回合結束時刻（不刪除，
  未命名派發的既有路徑）
- mark_oldest_active_null_agent_id_entry_turn_ended: 已停用（SubagentStop 不再
  呼叫 FIFO 後援，見該函式 docstring）
- get_active_dispatches: 取得所有活躍派發
- is_file_under_dispatch: 檢查檔案是否在派發中
- cleanup_expired: 清理超時記錄
- prune_dispatches: 依呼叫端提供的判準清理條目（`_state_lock` 保護的
  read-modify-write 週期，供 track_dispatch_check.py `--prune` 等
  需要自訂清理判準的呼叫端使用，不需各自重新實作鎖與原子寫）
- release_dispatch: PM 明示放棄恢復本 session 代理人時移除條目，並留下
  釋放紀錄（state["released"]，保留 RELEASED_MAX_AGE_HOURS）
- release_ticket_dispatches: 同上，一次處理本 session 某票的所有條目
- restore_released: SendMessage 送往已釋放的代理人時把條目放回
  （active-dispatch-tracker-hook 的 PostToolUse(SendMessage) 路徑）
- detect_orphan_branches: 偵測 orphan worktree 分支

turn_ended_at 欄位：
  SubagentStop 事件的觸發前提原被假設為「代理人真正停止才觸發」，實測
  不成立——代理人回合結束後轉入 idle 仍存活、仍列於代理人清單、仍可接受
  訊息並繼續工作。`clear_dispatch_by_id` / `clear_oldest_null_agent_id_
  entry` 兩個刪除式函式據此假設在 SubagentStop 觸發時清空記錄，會使唯一
  追蹤存活狀態的資料源在代理人尚未終止時即消失。

  `mark_turn_ended_by_id` / `mark_oldest_active_null_agent_id_entry_turn_
  ended` 取代刪除為標記：entry 保留，僅寫入 `turn_ended_at`（ISO8601，
  初始為 None）記錄「最後一次回合結束」時刻。consumer 讀取
  `get_active_dispatches` 時，entry 存在本身仍代表「該代理人未被確認
  終止」（保守存活語意，供 bare-commit-guard-hook.py 等並行安全防護使
  用）；`turn_ended_at` 是否為 None 則代表「當下是否正在執行某個回合」
  （供需要「真正忙碌中」語意的判斷使用，如本模組使用端的 [WAIT] 廣播）。

  目前無可靠的「代理人已真正終止」訊號（SubagentStop 不是、無 SessionEnd
  等價的 subagent 版本）。刻意不發明時間閾值式的終止判斷（如「idle 超過
  N 分鐘視為終止」）——此類判斷未經驗證，可能與 SubagentStop 前提失準
  同樣的方式錯誤。保留至 `cleanup_expired`（既有 TTL 機制）回收，為目前
  唯一的既定回收路徑；`clear_dispatch_by_id` / `clear_oldest_null_agent_id_
  entry` 兩個舊有刪除式函式保留於本模組（供未來若出現可靠終止訊號時使
  用），但不應再由 SubagentStop 呼叫。

  cleanup_expired 的 TTL 依 turn_ended_at 是否已設定分層（詳見該常數
  `TURN_ENDED_MAX_AGE_HOURS` 定義處的完整依據）：`turn_ended_at` 為 None
  （回合仍在進行中）維持呼叫端傳入的短 TTL（預設 1 小時，起算基準
  `dispatched_at`）不變；`turn_ended_at` 已設定者改用遠長的 TTL、起算
  基準改為 `turn_ended_at` 本身——該 entry 已結束當前回合、不再服務
  「檔案佔用中」的並行安全目的，短 TTL 的理由不再適用，且
  session-registry-start-hook.py 的 SessionStart 掃描依賴這批 entry 存活
  夠久才能被回報；若沿用舊有 1 小時 TTL，長時間閒置（實測樣本上界 17
  小時）的殘留代理人記錄會在掃描讀到之前就被刪除。

agent_handle 欄位（identifier namespace 修復）：
  `mark_turn_ended_by_id` 依賴 `tool_response.agentId` 記錄的 `agent_id`
  做精準比對。早期實測該欄位 68% 缺席（量測日期與 CC 版本未記錄）；
  2026-10-20 於 CC 2.1.303 複測 2026-10-13 至 2026-10-20 共 410 筆，
  缺席 0（未命名 309／309、named 101／101）。有值時仍屬不同識別碼命名
  空間：同日 SubagentStop 清理日誌 135 筆皆為無匹配，故保留 agent_handle。
  該欄位為未命名派發的純 hex（如 `ac6c923bb6253aa3a`），與 SubagentStop
  自己回報、CC runtime 保證存在的 `agent_id`（named 派發格式為
  `a<handle>-<hex>`，如 `afix-abc123-73070ca5c1d3f849`）對不上。named
  派發（帶 `name` 參數）在平行情境下（同批次派發多個代理人）必然產生
  多筆 `agent_id is None` 的候選，FIFO fallback（現已移除）於候選 > 1 時
  本就停用，故 `turn_ended_at` 在此主要情境下永遠不會被設定。

  `agent_handle` 欄位改在 dispatch 當下（`PostToolUse` 觸發時）同步
  擷取派發用的 `name` 參數（可定址短 handle，非 persona），不依賴任何
  非同步 `tool_response` 回應；`mark_turn_ended_by_handle` 以錨定 regex
  `^a<escaped-handle>-[0-9a-f]+$` 比對 SubagentStop 回報的 `agent_id`，
  取代對 named 派發已不可靠的舊路徑。未命名派發（無 `agent_handle`）
  不受影響，繼續走 `mark_turn_ended_by_id` 舊路徑。
"""

import copy
import json
import logging
import os
import re
import subprocess
import sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .git_utils import get_worktree_list

STATE_FILE_RELATIVE = ".claude/dispatch-active.json"
LOCK_FILE_RELATIVE = ".claude/dispatch-active.lock"

# turn_ended_at 已設定的 entry 的 TTL（小時），見模組 docstring
# 「turn_ended_at 欄位」段完整脈絡。
#
# 數值依據：實測殘留代理人樣本的 idle 時長上界為 17 小時，24 小時在此之上
# 留約 7 小時餘裕（涵蓋「PM 一個工作日未巡查」的情境），同時仍為有限值
# 而非無上限——除本機制外，目前沒有任何一條路徑會刪除已標記 turn_ended_at
# 的 entry（SubagentStop 已改標記不刪除；`clear_dispatch` 雖存在但未被
# 任何呼叫端實際呼叫，見本模組函式 docstring），若不設上限，
# dispatch-active.json 會單調成長，而它被多個防護 hook
# （active-dispatch-tracker-hook.py 的 PostToolUse、
# session-start-sync-exclusion-check-hook.py 的 SessionStart）逐次讀取，
# 成長不設界會拉高持續讀取成本。24 小時的有限視窗讓成長速率有上界；
# session-registry-start-hook.py 新增的 SessionStart 掃描本就會在這個
# 視窗內主動回報候選，本 TTL 只作為掃描未被查看時的最終回收 fallback，
# 不是偵測手段本身——偵測手段是該掃描，不是本 TTL 到期。
TURN_ENDED_MAX_AGE_HOURS = 24

# 回合結束墓碑 TTL（秒）。同步派發時 SubagentStop 早於 PostToolUse(Agent)
# 寫入記錄，兩事件相隔實測約數秒；墓碑只需撐過此間隔。10 分鐘留足餘裕，
# 逾時未被消費的墓碑於下次狀態寫入時剪除，不無限累積。
TOMBSTONE_TTL_SECONDS = 600

# 跨平台 file lock：Unix 走 fcntl.flock，Windows 走 msvcrt.locking。
# 目標：_state_lock 的 read-modify-write 互斥保護可在 Windows 執行，
# 不再以 `import fcntl` 直接失敗 (ModuleNotFoundError)。
if sys.platform == "win32":
    import msvcrt

    def _lock_fd(fd) -> None:
        """Windows 檔案鎖：msvcrt.locking 需檔案有內容才能鎖。"""
        try:
            fd.write(" ")
            fd.flush()
            fd.seek(0)
            msvcrt.locking(fd.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            # 鎖失敗不阻斷（Hook 非關鍵路徑），容忍極罕見 race
            pass

    def _unlock_fd(fd) -> None:
        try:
            fd.seek(0)
            msvcrt.locking(fd.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    def _lock_fd(fd) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock_fd(fd) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)

# 記憶體快取：避免同一 Hook 執行中重複讀取 JSON 檔案
# 鍵為解析後的狀態檔路徑，值為 (st_mtime_ns, data)；以奈秒整數比較 mtime，
# 命中時回傳 deepcopy，呼叫端就地修改不會污染快取
_state_cache: Dict[Path, Tuple[int, Dict]] = {}


def reset_cache() -> None:
    """重設記憶體快取（供測試使用）。"""
    _state_cache.clear()
    _SHARED_ROOT_CACHE.clear()


_SHARED_ROOT_CACHE: Dict[str, Path] = {}
_GIT_COMMON_DIR_TIMEOUT = 5


def _report_shared_root_failure(reason: str) -> None:
    """主倉庫根解析降級：stderr 加 log 雙通道（quality-baseline 規則 4）。"""
    msg = "dispatch_tracker 主倉庫根解析降級為傳入的 project_root: {}".format(reason)
    logging.getLogger("dispatch_tracker").warning(msg)
    sys.stderr.write(msg + "\n")


def resolve_shared_root(project_root: Path) -> Path:
    """以傳入的 project_root 推回主倉庫根，讓 linked worktree 與主倉庫共用同一份登記檔。

    不依賴 cwd、不匯入 hook_base（hook_base 反向匯入本模組，會形成循環）。
    僅當 project_root/.git 是檔案（linked worktree 或 submodule 的 gitdir 指標）
    時才查 `git -C <root> rev-parse --git-common-dir`（相對輸出以 -C 目錄為基準 resolve）；
    主倉庫（.git 為目錄）與非 repo 直接回傳原值，不起子程序。
    查詢失敗（逾時、git 不可用、rc 非 0）時回傳原值並寫 stderr 加 log。
    """
    key = str(project_root)
    cached = _SHARED_ROOT_CACHE.get(key)
    if cached is not None:
        return cached
    result = project_root
    if (project_root / ".git").is_file():
        try:
            proc = subprocess.run(
                ["git", "-C", key, "rev-parse", "--git-common-dir"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_GIT_COMMON_DIR_TIMEOUT,
            )
            out = proc.stdout.strip()
            if proc.returncode == 0 and out:
                # 不用 --path-format=absolute（需 git 2.31）；相對輸出以 -C 目錄為基準
                common = Path(os.path.normpath(os.path.join(key, out)))
                # submodule 的 common dir 為 .git/modules/x，父目錄不是工作樹根，不採用
                if common.name == ".git":
                    result = common.parent
            else:
                _report_shared_root_failure("git-common-dir 查詢失敗 rc={}".format(proc.returncode))
        except (OSError, subprocess.SubprocessError) as exc:
            _report_shared_root_failure("git-common-dir 查詢異常: {}".format(exc))
    _SHARED_ROOT_CACHE[key] = result
    return result


def get_state_file_path(project_root: Path) -> Path:
    """取得狀態檔路徑（linked worktree 內指向主倉庫那份）"""
    return resolve_shared_root(project_root) / STATE_FILE_RELATIVE


@contextmanager
def _state_lock(project_root: Path):
    """排他鎖保護 read-modify-write 週期，防止並行寫入資料遺失。"""
    lock_file = resolve_shared_root(project_root) / LOCK_FILE_RELATIVE
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    fd = lock_file.open("w")
    try:
        _lock_fd(fd)
        yield
    finally:
        _unlock_fd(fd)
        fd.close()


def _read_state(project_root: Path) -> Dict:
    """讀取狀態檔。檔案不存在或格式錯誤時回傳空結構。

    使用檔案 mtime 驅動的記憶體快取：檔案未變更時直接回傳快取，
    避免同一 session 中多次 Edit/Write 觸發重複 JSON 解析。
    """
    state_file = get_state_file_path(project_root)
    if not state_file.exists():
        return {"dispatches": []}
    try:
        current_mtime_ns = state_file.stat().st_mtime_ns
        cached = _state_cache.get(state_file)
        if cached is not None and cached[0] == current_mtime_ns:
            return copy.deepcopy(cached[1])

        content = state_file.read_text(encoding="utf-8")
        data = json.loads(content)
        if not isinstance(data, dict) or "dispatches" not in data:
            return {"dispatches": []}

        _state_cache[state_file] = (current_mtime_ns, copy.deepcopy(data))
        return data
    except (json.JSONDecodeError, OSError) as e:
        print(f"[dispatch_tracker] _read_state: 狀態檔讀取失敗 ({state_file}): {e}", file=sys.stderr)
        return {"dispatches": []}


def _write_state(project_root: Path, state: Dict) -> None:
    """寫入狀態檔。自動建立父目錄。寫入後使快取失效。

    寫暫存檔 + os.replace 原子替換：無鎖讀端（is_file_under_dispatch 等
    查詢路徑）任何時刻看到的檔案內容只會是完整的舊版或完整的新版，不會
    讀到半寫的中間狀態（torn write）。取代原先的 write_text 直寫（在同一
    檔案系統內非原子，寫入中途崩潰或讀端時間點不巧會讀到截斷/空內容）。

    fsync 失敗不阻斷寫入（os.replace 的原子替換保證仍成立，fsync 只是
    加強持久性——斷電情境下少一層保障，非功能性錯誤），但需可觀測（規則
    4）：寫 stderr 一筆提示，比照本模組 `_read_state` 既有的 stderr 通知
    慣例（本模組無 logger 參數貫穿全公開 API，不新增此依賴面）。
    """
    state_file = get_state_file_path(project_root)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
    tmp_path = state_file.with_name(
        state_file.name + ".tmp." + uuid.uuid4().hex[:8]
    )
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError as e:
                print(
                    f"[dispatch_tracker] _write_state: fsync 失敗（不影響本次寫入，"
                    f"僅持久性保障降級） ({tmp_path}): {e}",
                    file=sys.stderr,
                )
        os.replace(tmp_path, state_file)
    except OSError:
        if tmp_path.exists():
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    # 寫入後使該路徑的快取失效，下次 _read_state 會重新讀取
    _state_cache.pop(state_file, None)


def _prune_tombstones(state: Dict, now: datetime) -> None:
    """剪除逾 TTL 或格式不合的墓碑（就地修改 state，呼叫端須持鎖）。"""
    kept = []
    for t in state.get("tombstones", []):
        try:
            created = datetime.fromisoformat(t["created_at"])
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if (now - created).total_seconds() <= TOMBSTONE_TTL_SECONDS:
                kept.append(t)
        except (KeyError, ValueError, TypeError):
            continue  # 損毀墓碑直接丟棄（輔助資料，不影響 dispatches）
    if kept:
        state["tombstones"] = kept
    else:
        state.pop("tombstones", None)


def leave_turn_ended_tombstone(project_root: Path, agent_id: str) -> None:
    """SubagentStop 無匹配條目時留下墓碑，供稍後寫入的記錄消費。

    同步派發（非 run_in_background）時 SubagentStop 先於 PostToolUse(Agent)
    寫入記錄，標記函式找不到條目；墓碑保存該 agent_id 的回合結束時刻，
    `record_dispatch` 寫入時若 agent_id 或 agent_handle 匹配則直接帶入
    `turn_ended_at` 並刪除墓碑。清理條件：消費即刪 + TOMBSTONE_TTL_SECONDS。
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        now = datetime.now(timezone.utc)
        _prune_tombstones(state, now)
        state.setdefault("tombstones", []).append(
            {"agent_id": agent_id, "created_at": now.isoformat()}
        )
        _write_state(project_root, state)


def _consume_tombstone(
    state: Dict, agent_id: Optional[str], agent_handle: str
) -> Optional[str]:
    """若有匹配墓碑則自 state 移除並回傳其 created_at，否則 None。"""
    for t in state.get("tombstones", []):
        tid = t.get("agent_id", "")
        hit = bool(agent_id) and tid == agent_id
        if not hit and agent_handle:
            hit = re.match("^a" + re.escape(agent_handle) + "-[0-9a-f]+$", tid) is not None
        if hit:
            state["tombstones"].remove(t)
            if not state["tombstones"]:
                state.pop("tombstones")
            return t.get("created_at")
    return None


def record_dispatch(
    project_root: Path,
    agent_description: str,
    tool_use_id: str = "",
    ticket_id: str = "",
    files: Optional[List[str]] = None,
    branch_name: str = "",
    agent_id: Optional[str] = None,
    session_id: str = "",
    name: str = "",
    agent_handle: str = "",
    work_checkout: str = "",
) -> None:
    """記錄一個新的派發。寫入 dispatch-active.json。

    work_checkout：代理人工作所在 checkout 的根路徑。非隔離派發為派發者
        所在 checkout；隔離派發為其 linked worktree 根（runtime 未回報路徑
        時留空）。空值代表「位置不明」，並行期判定一律計入（保守）。
        見 `filter_dispatches_for_checkout`。

    Args:
        project_root: 專案根目錄
        agent_description: 代理人描述（用於比對清理）
        tool_use_id: CC runtime tool_use_id（用於 PostToolUse 補 agent_id）
        ticket_id: 關聯的 Ticket ID
        files: 代理人處理的檔案清單
        branch_name: worktree 分支名稱（用於 orphan 偵測精確比對）
        agent_id: 代理人 ID（可選，通常由 PostToolUse/SubagentStop 補寫）。
            `tool_response.agentId` 早期曾缺席，2026-10-20 複測缺席 0，但有值時
            仍與 SubagentStop 自己回報的 `agent_id` 屬不同識別碼命名空間
            （數字與樣本見模組 docstring「agent_handle 欄位」段）——本欄位對 named
            派發的精準比對已不可靠，named 派發請改用 `agent_handle`。
        session_id: 派發者（PM）的 CC session_id（multi-PM 協調層，
            供 pm-registry 交叉比對「哪個 PM session 派發了哪些工作」）
        name: named agent 的身份識別（如 `subagent_type`，例
            "thyme-python-developer"）。可合法為空——非綁定特定代理人身份
            的派發（如未指定 subagent_type 的通用 Task 呼叫）無此值。
            殘留代理人排查時，此欄位補足 agent-dispatch.jsonl 缺少的
            named-agent 身份資訊。**這是 persona 識別碼，不是可定址的
            派發 handle**——與 `agent_handle` 是兩個不同命名空間，不可
            混用（見 `agent_handle` 說明）。
        agent_handle: 派發時的可定址短 handle（來自 Agent 工具呼叫的
            `name` 參數，與上方 `name`/`subagent_type` 這個 persona
            欄位是兩個不同概念——一次派發可能同時有 handle 與 persona
            兩個值，例如 handle="fix-abc123"、
            persona="thyme-python-developer"）。CC runtime 會把此
            handle 編入 SubagentStop 回報的 `agent_id`，格式為
            `a<handle>-<hex>`（如 `afix-abc123-73070ca5c1d3f849`），
            故此欄位可在 dispatch 當下（`PostToolUse` 觸發時）同步取得，
            不依賴任何非同步 `tool_response` 回應，用於
            `mark_turn_ended_by_handle` 的精準比對。可合法為空——未命名
            派發（無 `name` 參數）無此值，此時 SubagentStop 比對維持
            沿用 `mark_turn_ended_by_id` 的舊路徑。

    Note:
        v1 曾另有 parent_session_id 欄位（恆等 session_id 的冗餘值），
        registry 契約 v2 審查判定其資訊量為零，已移除；nested spawn
        語意分化時再視需要新增，不沿用舊欄位名稱與語意。

        ticket_id / files 可合法為空：呼叫端（active-dispatch-tracker-
        hook.py）在無法從派發 prompt/description 解析出 ticket_id 時
        （例如非綁定特定 ticket 的 code-review 型派發），會以空字串／空
        清單寫入本函式，這是預期行為而非資料錯誤，本模組刻意不在寫入端
        擋下此類記錄——dispatch_count／orphan 偵測等用途仍需要這筆記錄
        存在。下游若需要「已知檔案範圍」語意（如判斷 staged 內容是否與
        某派發宣告範圍不相交），應在該消費端自行過濾空 files 記錄，不應
        依賴本模組事先過濾（見 bare-commit-guard-hook.py 的
        `_staged_scope_is_safe_for_bare_commit`）。
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        _prune_tombstones(state, datetime.now(timezone.utc))
        entry = {
            "agent_description": agent_description,
            "tool_use_id": tool_use_id,
            "agent_id": agent_id,
            "ticket_id": ticket_id,
            "files": files or [],
            "branch_name": branch_name,
            "dispatched_at": datetime.now(timezone.utc).isoformat(),
            "session_id": session_id,
            "name": name,
            "agent_handle": agent_handle,
            "work_checkout": work_checkout,
            "turn_ended_at": _consume_tombstone(state, agent_id, agent_handle),
        }
        state["dispatches"].append(entry)
        _write_state(project_root, state)


def clear_dispatch(project_root: Path, agent_description: str) -> bool:
    """清理已完成的派發。依 agent_description 比對。

    Args:
        project_root: 專案根目錄
        agent_description: 要清理的代理人描述

    Returns:
        是否成功找到並清理記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        original_count = len(state["dispatches"])
        state["dispatches"] = [
            d for d in state["dispatches"]
            if d.get("agent_description") != agent_description
        ]
        if len(state["dispatches"]) < original_count:
            _write_state(project_root, state)
            return True
        return False


def clear_dispatch_by_ticket_id(project_root: Path, ticket_id: str) -> int:
    """Ticket 轉終態（complete）時清除其對應的所有 dispatch 記錄。

    與 `clear_dispatch`（依 `agent_description` 比對，非 SubagentStop
    路徑）並列的另一條清除路徑：本函式由 ticket 生命週期事件驅動（見
    `ticket_system.commands.lifecycle.LifecycleCommands.complete`），非
    由代理人回合結束驅動。ticket-bound 派發在此之前完全沒有清除路徑——
    `clear_dispatch_by_id` / `clear_oldest_null_agent_id_entry` 已停用
    （見本模組 docstring「turn_ended_at 欄位」段），只剩 `cleanup_expired`
    的 24 小時 TTL 兜底，導致已完成票的派發宣告可殘留最長 24 小時，期間
    持續使 `bare-commit-guard-hook.py` 等消費端誤判為活躍派發（0.2.1-W3-
    1371 Problem Analysis 實測：119 筆記錄全數對應已完成或無票派發）。

    Args:
        project_root: 專案根目錄
        ticket_id: 已轉終態的 ticket ID。空字串一律視為無操作、回傳 0——
            空 `ticket_id` 代表無票派發（見 `record_dispatch` docstring
            的 `ticket_id` 說明），這批記錄沒有 ticket 事件可依附，其
            清除路徑是 agent 終止事件（`mark_turn_ended_by_handle` /
            `mark_turn_ended_by_id` 標記 + `cleanup_expired` 的 TTL 回
            收），與本函式無關；若不排除空字串，呼叫端誤傳空值會清空
            全部無票派發記錄。

    Returns:
        int: 清理的記錄數量（同一 ticket 可能有多筆派發記錄，如重派）。
    """
    if not ticket_id:
        return 0
    with _state_lock(project_root):
        state = _read_state(project_root)
        original_count = len(state["dispatches"])
        state["dispatches"] = [
            d for d in state["dispatches"]
            if d.get("ticket_id") != ticket_id
        ]
        removed = original_count - len(state["dispatches"])
        if removed > 0:
            _write_state(project_root, state)
        return removed


def update_dispatch_agent_id(
    project_root: Path, tool_use_id: str, agent_id: str
) -> bool:
    """依 tool_use_id 補寫 agent_id（PostToolUse 觸發時呼叫）。

    Returns:
        是否找到並更新記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        for entry in state["dispatches"]:
            if entry.get("tool_use_id") == tool_use_id:
                old_id = entry.get("agent_id")
                if old_id is not None and old_id != agent_id:
                    print(
                        f"[dispatch_tracker] update_dispatch_agent_id: "
                        f"覆寫 agent_id (tool_use_id={tool_use_id}, "
                        f"old={old_id}, new={agent_id})",
                        file=sys.stderr,
                    )
                entry["agent_id"] = agent_id
                _write_state(project_root, state)
                return True
        return False


def clear_dispatch_by_id(project_root: Path, agent_id: str) -> bool:
    """依 agent_id 精準清理 dispatch 記錄（刪除式）。

    警告：不應由 SubagentStop 呼叫。SubagentStop 只保證代理人本次回合
    結束，不保證代理人已真正終止（見模組 docstring「turn_ended_at 欄位」
    段）。SubagentStop 路徑請改用 `mark_turn_ended_by_id`（標記不刪除）。
    本函式保留供未來出現可靠終止訊號時使用。

    Returns:
        是否成功找到並清理記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        original_count = len(state["dispatches"])
        state["dispatches"] = [
            d for d in state["dispatches"]
            if d.get("agent_id") != agent_id
        ]
        removed = original_count - len(state["dispatches"])
        if removed > 1:
            print(
                f"[dispatch_tracker] clear_dispatch_by_id: "
                f"agent_id={agent_id} 重複匹配 {removed} 筆",
                file=sys.stderr,
            )
        if removed > 0:
            _write_state(project_root, state)
            return True
        return False


def mark_turn_ended_by_handle(project_root: Path, agent_id: str) -> bool:
    """依 agent_handle 錨定比對標記回合結束（named 派發的精準路徑，
    SubagentStop 觸發時應先呼叫本函式，失敗才 fallback 到
    `mark_turn_ended_by_id`）。

    比對邏輯：對每筆 `agent_handle` 非空的 entry，建構錨定 regex
    `^a<escaped-handle>-[0-9a-f]+$` 比對傳入的 `agent_id`（SubagentStop
    回報，CC runtime 保證存在）。採錨定 regex 而非單純
    `agent_id.startswith("a" + handle + "-")`，理由：

    - 右端錨定 `$` + `[0-9a-f]+` 限定 hex 字元集到字串結尾，排除
      「handle 是另一個 handle 的 hyphen-token 前綴」的邊界情況（例如
      handle="fix-abc" 與另一 handle="fix-abc-2"，若用前綴比對，
      `startswith("afix-abc-")` 對 `afix-abc-2-<hex>` 會誤判為匹配；
      錨定 regex 因為 `$` 要求整個剩餘部分只能是 hex，`abc-2-<hex>`
      含非 hex 字元 `-` 與可能的非 hex 字母，不會通過）
    - `re.escape(handle)` 防禦 handle 本身含 regex 特殊字元

    空字串 `agent_handle` 明確排除於比對迴圈之外（不嘗試對空 handle
    建 pattern），避免退化成 `^a-[0-9a-f]+$` 誤配未命名派發的純 hex
    `agent_id`（該格式無 `a` 前綴，理論上不會誤配，但顯式排除更穩固，
    不依賴這個觀察維持不變）。

    多筆匹配時的處理比照 `mark_turn_ended_by_id` 對 `agent_id` 重複
    匹配的既定慣例（stderr 提示 + 全部標記，不是拒絕標記）——理由是
    維持一致性優於為這個低機率情境（兩個 entry 使用完全相同的
    `agent_handle`）發明新語意，且「全部標記」對回合結束偵測目的的
    錯誤代價低於「都不標記」（後者會讓兩筆都繼續恆為 None，重現本函式
    要修的問題）。

    Returns:
        bool: 是否找到並標記至少一筆記錄（無 `agent_handle` 可比對，或
            比對無結果時回傳 False，呼叫端應 fallback 到
            `mark_turn_ended_by_id`）
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        matched = []
        for entry in state["dispatches"]:
            handle = entry.get("agent_handle")
            if not handle:
                continue
            pattern = "^a" + re.escape(handle) + "-[0-9a-f]+$"
            if re.match(pattern, agent_id):
                matched.append(entry)

        if not matched:
            return False

        if len(matched) > 1:
            print(
                f"[dispatch_tracker] mark_turn_ended_by_handle: "
                f"agent_id={agent_id} 比對到 {len(matched)} 筆 agent_handle "
                f"重複匹配",
                file=sys.stderr,
            )

        now = datetime.now(timezone.utc).isoformat()
        for entry in matched:
            entry["turn_ended_at"] = now
        _write_state(project_root, state)
        return True


def mark_turn_ended_by_id(project_root: Path, agent_id: str) -> bool:
    """依 agent_id 標記 dispatch 記錄的回合結束時刻。

    未命名派發（無 `agent_handle`）的比對路徑——SubagentStop 觸發時應
    先呼叫 `mark_turn_ended_by_handle`，該函式回傳 False（無 handle 可
    比對）才呼叫本函式。named 派發請改用 `mark_turn_ended_by_handle`，
    本函式依賴的 `tool_response.agentId` 對 named 派發已證實不可靠（見
    模組 docstring「agent_handle 欄位」段）。

    不刪除 entry：entry 保留，寫入 `turn_ended_at`（ISO8601）記錄本次
    SubagentStop 事件發生時刻。重複呼叫（同一代理人多回合對話）會覆寫
    為最新一次回合結束時刻，屬預期行為（冪等更新，非累加）。

    Returns:
        是否找到並標記記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        matched = [
            d for d in state["dispatches"]
            if d.get("agent_id") == agent_id
        ]
        if len(matched) > 1:
            print(
                f"[dispatch_tracker] mark_turn_ended_by_id: "
                f"agent_id={agent_id} 重複匹配 {len(matched)} 筆",
                file=sys.stderr,
            )
        if not matched:
            return False
        now = datetime.now(timezone.utc).isoformat()
        for entry in matched:
            entry["turn_ended_at"] = now
        _write_state(project_root, state)
        return True


def clear_dispatch_by_description_fallback(
    project_root: Path, description: str
) -> bool:
    """依 description 清理最早的一筆 dispatch 記錄（fallback 路徑）。

    Returns:
        是否成功找到並清理記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        candidates = [
            d for d in state["dispatches"]
            if d.get("agent_description") == description
        ]
        if not candidates:
            return False
        oldest = min(candidates, key=lambda d: d.get("dispatched_at", ""))
        state["dispatches"].remove(oldest)
        _write_state(project_root, state)
        return True


def clear_oldest_null_agent_id_entry(project_root: Path) -> bool:
    """清理 agent_id 為 null 且 dispatched_at 最早的一筆（刪除式 FIFO fallback）。

    警告：不應由 SubagentStop 呼叫（理由同 `clear_dispatch_by_id`）。
    SubagentStop 路徑請改用 `mark_oldest_active_null_agent_id_entry_turn_
    ended`（標記不刪除）。本函式保留供未來出現可靠終止訊號時使用。

    Returns:
        是否成功找到並清理記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        candidates = [
            d for d in state["dispatches"]
            if d.get("agent_id") is None
        ]
        if not candidates:
            return False
        oldest = min(candidates, key=lambda d: d.get("dispatched_at", ""))
        state["dispatches"].remove(oldest)
        _write_state(project_root, state)
        return True


def mark_oldest_active_null_agent_id_entry_turn_ended(project_root: Path) -> bool:
    """【已停用】標記 agent_id 為 null 且未結束回合的最早一筆（FIFO fallback）。

    SubagentStop 已不呼叫本函式：同步派發的 Stop 先於自身記錄寫入，唯一
    null 候選必屬他人運行中記錄，FIFO 會誤標；且 7 日派發日誌 321 筆中
    agent_id 為 None 為 0 筆，已無合法候選。精準匹配未命中一律走墓碑。
    保留函式僅為既有測試與外部相容，不應新增呼叫端。

    SubagentStop 觸發時 agent_id 精準匹配失敗後使用。因 SubagentStop
    input 無 description 欄位，改用 FIFO 語義。

    候選限定「尚未標記」（`turn_ended_at` 為 None）：entry 保留不刪除後，
    已標記過回合結束的 null-agent_id entry 會持續留在陣列中，若候選集合
    不排除它們，日後每次 SubagentStop 都會重新把它們計入候選數，使呼叫端
    「候選數 > 1 時停用 FIFO」防護（避免誤標仍在執行中的記錄）永久失效。

    Returns:
        是否找到並標記記錄
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        candidates = [
            d for d in state["dispatches"]
            if d.get("agent_id") is None and d.get("turn_ended_at") is None
        ]
        if not candidates:
            return False
        oldest = min(candidates, key=lambda d: d.get("dispatched_at", ""))
        oldest["turn_ended_at"] = datetime.now(timezone.utc).isoformat()
        _write_state(project_root, state)
        return True


def get_active_dispatches(project_root: Path) -> List[Dict]:
    """取得所有活躍的派發記錄。

    Returns:
        派發記錄清單
    """
    state = _read_state(project_root)
    return state["dispatches"]


def _same_path(a: str, b: str) -> bool:
    """以 inode 比對同一目錄（涵蓋 /tmp 與 /private/tmp、symlink、大小寫別名）；
    任一路徑不存在或無法解析視為相同（保守，計入並行期）。"""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return True


def filter_dispatches_for_checkout(
    dispatches: List[Dict], checkout: Optional[Path]
) -> List[Dict]:
    """並行期判定用：只保留工作位置與 checkout 相同的條目。

    保守方向（多擋不放行）：條目無 work_checkout 欄位或為空（舊條目、位置
    不明）、checkout 為 None、路徑解析失敗，一律保留。
    僅供「並行期判定」使用；隔離代理人的身分判定須讀全部條目，不得經此過濾。
    """
    if checkout is None:
        return list(dispatches)
    target = str(checkout)
    kept = []
    for d in dispatches:
        loc = d.get("work_checkout") or ""
        if not loc or _same_path(loc, target):
            kept.append(d)
    return kept


def is_file_under_dispatch(project_root: Path, filepath: str) -> Optional[Dict]:
    """檢查檔案是否正在被派發的代理人處理。

    略過 turn_ended_at 已設定的條目：本函式只供主線程編輯守衛提醒「有人正在
    寫」，回合結束後代理人不再寫檔。bare-commit、process-skip、workspace-wipe
    三支守衛刻意仍計入這些條目，它們防的是尚未提交的變更被掃入，不要改成一致。

    Args:
        project_root: 專案根目錄
        filepath: 要檢查的檔案路徑

    Returns:
        匹配的 dispatch 記錄，或 None
    """
    dispatches = get_active_dispatches(project_root)
    for dispatch in dispatches:
        if dispatch.get("turn_ended_at"):
            continue
        if filepath in dispatch.get("files", []):
            return dispatch
    return None


def _is_dispatch_expired(dispatch: Dict, now: datetime, max_age_hours: int) -> bool:
    """判斷單一派發記錄是否已超時。解析失敗視為超時。

    `turn_ended_at` 已設定時改以該欄位為起算基準並套用
    `TURN_ENDED_MAX_AGE_HOURS`（見模組層常數定義），取代呼叫端傳入的
    `max_age_hours`——該 entry 已不再服務並行安全目的，短 TTL 的理由不再
    適用。`turn_ended_at` 為 None（回合仍在進行中）維持原邏輯：以
    `dispatched_at` 起算、套用呼叫端傳入的 `max_age_hours`。
    """
    turn_ended_at_str = dispatch.get("turn_ended_at")
    if turn_ended_at_str:
        anchor_field = "turn_ended_at"
        anchor_str = turn_ended_at_str
        effective_max_age_hours = TURN_ENDED_MAX_AGE_HOURS
    else:
        anchor_field = "dispatched_at"
        anchor_str = dispatch.get("dispatched_at", "")
        effective_max_age_hours = max_age_hours
    try:
        anchor = datetime.fromisoformat(anchor_str)
        if anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=timezone.utc)
        return (now - anchor).total_seconds() / 3600 > effective_max_age_hours
    except (ValueError, TypeError) as e:
        print(
            f"[dispatch_tracker] cleanup_expired: 時間解析失敗 "
            f"({anchor_field}='{anchor_str}'): {e}",
            file=sys.stderr,
        )
        return True


def cleanup_expired(project_root: Path, max_age_hours: int = 1) -> int:
    """清理超時的派發記錄（防止遺留）。

    Args:
        project_root: 專案根目錄
        max_age_hours: 最大存活時數

    Returns:
        清理的記錄數量
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        now = datetime.now(timezone.utc)

        kept = [d for d in state["dispatches"] if not _is_dispatch_expired(d, now, max_age_hours)]
        removed_count = len(state["dispatches"]) - len(kept)

        if removed_count > 0:
            state["dispatches"] = kept
            _write_state(project_root, state)

        return removed_count


def prune_dispatches(
    project_root: Path,
    should_remove: Callable[[Dict], bool],
) -> Tuple[List[Dict], List[Dict]]:
    """依呼叫端提供的判準，在 `_state_lock` 保護下清理 dispatches 條目。

    供需要自訂清理判準的呼叫端（如 `track_dispatch_check.py` `--prune`）
    使用，取代各自在鎖外讀取狀態、鎖外直接 `write_text` 覆寫的做法（兩個
    獨立缺陷：未持 `_state_lock` 導致與 `record_dispatch` 等寫入路徑交錯
    時 lost update；`write_text` 直寫非原子，無鎖讀端可能讀到截斷內容）。
    整個 read-modify-write 週期在本函式內完成並共用 `_state_lock`，寫入
    沿用 `_write_state` 既有的暫存檔 + `os.replace` 原子替換，呼叫端不需
    重新實作鎖與原子寫。

    Args:
        project_root: 專案根目錄
        should_remove: 對單一 dispatch 條目（dict）判斷是否應移除的謂詞。
            非 dict 條目一律保留，不會被傳入此謂詞。

    Returns:
        (kept, removed) 二元組。`kept` 為套用判準後的最終 dispatches
        清單（無論是否有條目被移除，皆為鎖內讀到的最新資料，供呼叫端
        後續判斷/顯示，不需再次讀檔）；`removed` 為被移除的條目清單
        （供呼叫端做後續記錄輸出，如 stderr/hook-logs——該記錄輸出不需
        鎖保護，故留給呼叫端在鎖外處理）。
    """
    with _state_lock(project_root):
        state = _read_state(project_root)
        dispatches = state.get("dispatches", [])

        kept: List[Dict] = []
        removed: List[Dict] = []
        for entry in dispatches:
            if isinstance(entry, dict) and should_remove(entry):
                removed.append(entry)
            else:
                kept.append(entry)

        if removed:
            state["dispatches"] = kept
            _write_state(project_root, state)

    return kept, removed


# release_dispatch 的結果代碼。只有 RELEASE_OK 會改動狀態檔，其餘都保留條目。
RELEASE_OK = "released"
RELEASE_NOT_FOUND = "not_found"
RELEASE_OTHER_SESSION = "other_session"
RELEASE_AMBIGUOUS = "ambiguous"
RELEASE_ISOLATED = "isolated"
RELEASE_IN_TURN = "in_turn"
RELEASE_NO_SESSION = "no_session"

# SendMessage 允許以 `name [ref]` 指定對象；比對前剝除後綴。
_AGENT_REF_SUFFIX_RE = re.compile(r"\s+\[[^\[\]]*\]$")

# 釋放紀錄的保留時數，與 TURN_ENDED_MAX_AGE_HOURS 相同：釋放前的條目最長
# 也只會留這麼久，釋放紀錄不需要比它更久。
RELEASED_MAX_AGE_HOURS = TURN_ENDED_MAX_AGE_HOURS


def normalize_agent_key(key: str) -> str:
    """去除前後空白與 `[ref]` 後綴（`probe [abc123]` → `probe`）。"""
    return _AGENT_REF_SUFFIX_RE.sub("", (key or "").strip())


def _matches_agent_key(entry: Dict, key: str) -> bool:
    """以 agent_handle 或 agent_id 比對（key 為 SendMessage 的 to 或 CLI 參數）。"""
    key = normalize_agent_key(key)
    return bool(key) and key in (entry.get("agent_handle"), entry.get("agent_id"))


def _prune_released(state: Dict, now: datetime) -> None:
    """剪除逾 RELEASED_MAX_AGE_HOURS 或格式不合的釋放紀錄（就地修改，呼叫端須持鎖）。"""
    kept = []
    for r in state.get("released", []):
        try:
            released_at = datetime.fromisoformat(r["released_at"])
            if released_at.tzinfo is None:
                released_at = released_at.replace(tzinfo=timezone.utc)
            if (now - released_at).total_seconds() / 3600 <= RELEASED_MAX_AGE_HOURS:
                kept.append(r)
        except (KeyError, ValueError, TypeError):
            continue  # 損毀的釋放紀錄直接丟棄（輔助資料，不影響 dispatches）
    if kept:
        state["released"] = kept
    else:
        state.pop("released", None)


def _release_refusal(entry: Dict) -> Optional[str]:
    """本 session 單筆條目不可釋放的結果代碼；可釋放回傳 None。"""
    if entry.get("branch_name") == "worktree":
        return RELEASE_ISOLATED
    if not entry.get("turn_ended_at"):
        return RELEASE_IN_TURN
    return None


def _move_to_released(state: Dict, entries: List[Dict]) -> None:
    """把 entries 移出 dispatches 並寫入釋放紀錄（就地修改，呼叫端須持鎖）。"""
    now = datetime.now(timezone.utc)
    _prune_released(state, now)
    for entry in entries:
        state["dispatches"].remove(entry)
        record = dict(entry)
        record["released_at"] = now.isoformat()
        state.setdefault("released", []).append(record)


def release_dispatch(
    project_root: Path, key: str, session_id: str
) -> Tuple[str, List[Dict]]:
    """PM 明示放棄恢復某個本 session 代理人時，移除其派發條目並留下釋放紀錄。

    SubagentStop 只代表回合結束，代理人之後仍可能被 SendMessage 恢復並寫檔，
    所以不能自動移除條目；唯一可靠的移除訊號是 PM 明示放棄。釋放紀錄供
    `restore_released` 在 PM 改變主意、再次 SendMessage 時把條目放回。

    拒絕（不改動狀態檔）的情形：
    - session_id 為空：無法確認歸屬。
    - 比對不到條目，或比對到的條目都屬他 session。
    - 本 session 比對到多筆：需改用 agent_id 指定。
    - 條目為 isolation=worktree（branch_name == "worktree"）：
      isolated-subagent-main-write-guard 依此映射判定隔離代理人身分。
    - turn_ended_at 為空：代理人回合仍在進行，釋放會讓守衛立刻看不到它。
      卡住不結束的回合由 cleanup_expired 的回合中 TTL（以 dispatched_at 起算）回收。

    背景工作完成而恢復的代理人不經 SendMessage：條目在它第一次呼叫 Bash 時由
    `restore_released_by_agent_id`（released-dispatch-restore-hook）放回；之前只用
    Edit／Write 的期間仍不在派發清單上。

    key 先經 `normalize_agent_key` 去除 `[ref]` 後綴。

    Returns:
        (結果代碼, 相關條目)。RELEASE_OK 時為被釋放的條目；拒絕時為造成拒絕的條目
        （RELEASE_NOT_FOUND／RELEASE_NO_SESSION 為空清單）。
    """
    if not session_id:
        return RELEASE_NO_SESSION, []
    with _state_lock(project_root):
        state = _read_state(project_root)
        matches = [
            d for d in state["dispatches"]
            if isinstance(d, dict) and _matches_agent_key(d, key)
        ]
        if not matches:
            return RELEASE_NOT_FOUND, []
        own = [d for d in matches if d.get("session_id") == session_id]
        if not own:
            return RELEASE_OTHER_SESSION, matches
        if len(own) > 1:
            return RELEASE_AMBIGUOUS, own
        refusal = _release_refusal(own[0])
        if refusal:
            return refusal, own

        _move_to_released(state, own)
        _write_state(project_root, state)
        return RELEASE_OK, own


def release_ticket_dispatches(
    project_root: Path, ticket_id: str, session_id: str
) -> Tuple[List[Dict], List[Tuple[str, Dict]]]:
    """釋放本 session 綁定 ticket_id 且可釋放的所有條目（判準同 release_dispatch）。

    Returns:
        (已釋放條目, [(保留原因的結果代碼, 條目)])。ticket_id 或 session_id 為空、
        或沒有該票條目時兩者皆空；沒有任何條目被釋放時不寫入狀態檔。
    """
    released: List[Dict] = []
    kept: List[Tuple[str, Dict]] = []
    if not ticket_id or not session_id:
        return released, kept
    with _state_lock(project_root):
        state = _read_state(project_root)
        for entry in state["dispatches"]:
            if not isinstance(entry, dict) or entry.get("ticket_id") != ticket_id:
                continue
            if entry.get("session_id") != session_id:
                kept.append((RELEASE_OTHER_SESSION, entry))
                continue
            refusal = _release_refusal(entry)
            if refusal:
                kept.append((refusal, entry))
            else:
                released.append(entry)
        if released:
            _move_to_released(state, released)
            _write_state(project_root, state)
    return released, kept


def restore_released(
    project_root: Path, target: str, session_id: str
) -> Optional[Dict]:
    """SendMessage 送往已釋放的代理人時，把條目放回 dispatches。

    只比對本 session 的釋放紀錄（agent_handle 或 agent_id 等於 target）。
    放回的條目 turn_ended_at 清空（恢復即開始新回合）；dispatched_at 重設為
    現在，原值存於 first_dispatched_at——否則回合進行中的 1 小時 TTL 以舊的
    dispatched_at 起算，下一次 cleanup_expired 就會刪掉剛放回的條目。

    Returns:
        放回的條目；沒有匹配的釋放紀錄時回傳 None，且不寫入狀態檔。
    """
    if not target or not session_id:
        return None
    return _restore_first(
        project_root,
        lambda record: record.get("session_id") == session_id and _matches_agent_key(record, target),
    )


def restore_released_by_agent_id(project_root: Path, agent_id: str) -> Optional[Dict]:
    """子代理人自身的工具呼叫帶著 agent_id 時，把該代理人的釋放紀錄放回 dispatches。

    涵蓋不經 SendMessage 的恢復路徑（背景工作完成後代理人自行恢復）。比對為
    agent_id 完全相等（實機觀測：子代理人 payload 的 agent_id 與 spawn 回傳 ID 逐字相同）；
    不比對 session_id，因為 agent_id 本身全域唯一，且子代理人 payload 的 session_id
    在背景恢復路徑上未經觀測。放回欄位處理同 `restore_released`。

    Returns:
        放回的條目；沒有匹配的釋放紀錄時回傳 None，且不寫入狀態檔。
    """
    if not agent_id:
        return None
    return _restore_first(project_root, lambda record: record.get("agent_id") == agent_id)


def _restore_first(project_root: Path, matches) -> Optional[Dict]:
    """取第一筆 matches(record) 為真的釋放紀錄放回 dispatches；無匹配時不寫入。"""
    with _state_lock(project_root):
        state = _read_state(project_root)
        now = datetime.now(timezone.utc)
        for record in state.get("released", []):
            if isinstance(record, dict) and matches(record):
                state["released"].remove(record)
                _prune_released(state, now)
                entry = {k: v for k, v in record.items() if k != "released_at"}
                entry.setdefault("first_dispatched_at", record.get("dispatched_at"))
                entry["dispatched_at"] = now.isoformat()
                entry["resumed_at"] = now.isoformat()
                entry["turn_ended_at"] = None
                state["dispatches"].append(entry)
                _write_state(project_root, state)
                return entry
        return None


def _parse_agent_worktree_branches(project_root: Path) -> List[str]:
    """從 git worktree list 解析 agent- 前綴的分支名稱。

    改用 lib.git_utils.get_worktree_list；exclude_main 旗標
    對本函式無意義（agent- 前綴過濾已隱含排除 main/master），故不傳
    exclude_main，僅以 branch 前綴判斷等價於原實作。

    Returns:
        agent- 前綴的 worktree 分支名稱清單，失敗時回傳空清單
    """
    try:
        worktrees = get_worktree_list(cwd=str(project_root))
    except Exception as e:
        print(f"[dispatch_tracker] _parse_agent_worktree_branches: git worktree list 失敗: {e}", file=sys.stderr)
        return []

    return [
        wt["branch"]
        for wt in worktrees
        if wt.get("branch", "").startswith("agent-")
    ]


def detect_orphan_branches(project_root: Path) -> List[str]:
    """偵測 orphan worktree 分支（有 worktree 但無對應 dispatch 記錄）。

    Returns:
        orphan 分支名稱清單
    """
    worktree_branches = _parse_agent_worktree_branches(project_root)
    if not worktree_branches:
        return []

    dispatch_branch_names = {
        d.get("branch_name", "") for d in get_active_dispatches(project_root)
        if d.get("branch_name")
    }

    # 精確比對（子字串比對不可靠）
    return [b for b in worktree_branches if b not in dispatch_branch_names]
