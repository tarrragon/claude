"""Lease 生命週期管理（multi-PM 協調層 Phase 3：claim/complete/release/reclaim）。

claim/complete/release 對稱寫入 `.claude/lib/pm_registry.py` 的 lease 欄位
（session entry 的 tickets/files），並提供 `ticket track reclaim` 所需的
reclaim 前 ghost 鑑識三查（PC-166 防護 D 同款）。

層級邊界：本模組刻意不 import `ticket_system.commands.*`（lib 依賴方向單向
朝下，commands 依賴 lib，不可反向）。交集判定（`files_intersect` /
`where_files`）改為 import 同層 `ticket_system.lib.file_conflict`（AC-3
共用實作，Phase 4 審查修正：先前本模組自帶一份簡化複本，與
`track_conflicts.py` 邏輯有分裂風險，已刪除改為單一來源）。

registry 讀寫一律經 `.claude/lib/pm_registry` 動態載入（lazy import 經
`ticket_system.lib.claude_lib_loader` 共用實作）；git 查詢
（branch/status）一律經 `.claude/lib/git_utils.run_git_command`（已內建
`--no-optional-locks`，避免與並行 PM session 競爭 `.git/index.lock`）。
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ticket_system.constants import STATUS_IN_PROGRESS, STATUS_PENDING
from ticket_system.lib.claude_lib_loader import (
    empty_registry_skeleton,
    load_claude_lib,
    resolve_toplevel,
)
from ticket_system.lib.file_conflict import files_intersect, where_files, write_files
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.section_locator import find_section
from ticket_system.lib.ticket_loader import get_ticket_path, load_ticket, save_ticket
from ticket_system.lib.ticket_ops import load_and_validate_ticket, resolve_ticket_path
from ticket_system.lib.ticket_validator import (
    _is_placeholder,
    extract_version_from_ticket_id,
)

# 與 .claude/lib/hook_logging.py 的 ENV_SESSION_ID 一致。
ENV_SESSION_ID = "CLAUDE_CODE_SESSION_ID"


# ============================================================================
# Lib 載入：lazy import `.claude/lib/{pm_registry,git_utils}`
# （收斂自五處近乎相同複本，共用實作見 ticket_system.lib.claude_lib_loader）
# ============================================================================


def _load_pm_registry():
    """Lazy 載入 `.claude/lib/pm_registry`（薄封裝，保留模組內名稱供既有
    測試 `monkeypatch.setattr(lease, "_load_pm_registry", ...)` 直接覆寫）。"""
    return load_claude_lib("pm_registry")


def _load_git_utils():
    """Lazy 載入 `.claude/lib/git_utils`（薄封裝，同 `_load_pm_registry`）。"""
    return load_claude_lib("git_utils")


def _run_git_lines(args: List[str], cwd: Optional[str] = None) -> Optional[List[str]]:
    """執行 git 命令並回傳 stdout 行清單。

    查詢本身失敗（git_utils 模組不可用，或 `run_git_command` 回傳失敗）時
    回傳 `None`——不可與「查詢成功但無輸出」的空清單 `[]` 混為一談。Phase 4
    審查修正 1：舊版兩種情形皆回傳 `[]`，使 ghost 鑑識把「查不到」與「查詢
    失敗」都當「無命中」，查詢失敗時反而放行（安全方向錯誤——失敗應偏向
    拒絕，非偏向通過）。呼叫端（`run_ghost_forensics`）須依 `None` 標記
    對應檢查項為「無法判定」，`reclaim_ticket` 的 `--confirm` 路徑遇任一
    「無法判定」即拒絕。
    """
    git_utils = _load_git_utils()
    if git_utils is None:
        return None
    ok, output = git_utils.run_git_command(args, cwd=cwd)
    if not ok:
        return None
    if not output:
        return []
    return output.splitlines()


# ============================================================================
# 路徑判定
# ============================================================================


def _current_project_root() -> Optional[str]:
    """取得當前 git toplevel 絕對路徑字串，供 registry `project` 欄位比對。
    核心解析算法（git rev-parse --show-toplevel + 路徑正規化）收斂至
    `ticket_system.lib.claude_lib_loader.resolve_toplevel`；本模組繼續
    提供 `_run_git_lines` 包裝為執行 callable，既有測試對 `_run_git_lines`
    的直接 patch 不受影響。
    """
    def _run_git(*args: str) -> Optional[str]:
        lines = _run_git_lines(list(args))
        return lines[0].strip() if lines else None

    return resolve_toplevel(_run_git)


# ============================================================================
# session_id 解析
# ============================================================================


def _resolve_session_id(
    pm_registry, registry: Dict[str, Any], project_root: str, now: datetime
) -> Optional[str]:
    """解析當前 CLI 呼叫所屬 session_id。

    優先序：
    1. `CLAUDE_CODE_SESSION_ID` 環境變數（CC runtime 對所有子行程曝露）。
    2. registry 內與當前專案相符的唯一 FRESH session（找不到、或找到多筆
       同專案 FRESH session 時無法唯一判定，回傳 None）。

    兩者皆缺時回傳 None，呼叫端 stderr 告知並跳過 registry 寫入
    （不可虛構 session_id，Context Bundle 明文約束）。
    """
    env_value = os.environ.get(ENV_SESSION_ID, "").strip()
    if env_value:
        return env_value

    sessions = registry.get("sessions")
    if not isinstance(sessions, dict):
        return None

    matches = [
        sid
        for sid, data in sessions.items()
        if isinstance(data, dict)
        and data.get("project") == project_root
        and pm_registry.is_fresh(data.get("heartbeat_ts"), now)
    ]
    return matches[0] if len(matches) == 1 else None


def _find_lease_owner(registry: Dict[str, Any], ticket_id: str) -> Optional[str]:
    """回傳持有 ticket_id lease 的 session_id；registry 未追蹤該票時回傳 None。"""
    sessions = registry.get("sessions")
    if not isinstance(sessions, dict):
        return None
    for session_id, data in sessions.items():
        if not isinstance(data, dict):
            continue
        if ticket_id in (data.get("tickets") or []):
            return session_id
    return None


def load_registry_snapshot() -> Tuple[Dict[str, Any], Any]:
    """讀取當前 registry 快照，供 `sessions` / `runqueue` 等顯示層一次性載入
    （避免每筆列都各自觸發模組載入 + 檔案讀取）。

    Returns:
        (registry_dict, pm_registry_module_or_None) —— registry 不可用（模組
        載入失敗 / 非 git 環境 / `read_registry` 命中缺檔、空白、損毀、schema
        不合任一降級分支）時回傳空骨架 + None，呼叫端應視為「無法判定，不
        標記 reclaimable」而非報錯（保守降級：無法判定時不標記，同 Registry
        Schema 契約既有語意）。降級讀取與 pm_registry 模組本身不可用同等
        對待：兩者皆代表「registry 內容不可信」，不可與「registry 有效但
        目前無任何 session」（合法狀態，owner 恆為 None）混為一談——後者
        才會走 `determine_lease_state` / `is_lease_reclaimable` 的
        owner=None -> RECLAIMABLE 分支。
    """
    pm_registry = _load_pm_registry()
    if pm_registry is None:
        return empty_registry_skeleton(), None
    paths = pm_registry.get_registry_paths()
    if paths is None:
        return empty_registry_skeleton(), None
    registry = pm_registry.read_registry(paths[0])
    if registry.get(pm_registry.DEGRADED_READ_KEY):
        return empty_registry_skeleton(), None
    return registry, pm_registry


# 顯示層 lease 三態（`dashboard` In Progress 標記用，CQ-001 防護：公開入口
# 供跨模組呼叫，避免呼叫端直接 import 本模組的 `_find_lease_owner` 私有函式）。
LEASE_STATE_LIVE = "live"
LEASE_STATE_RECLAIMABLE = "reclaimable"
LEASE_STATE_UNTRACKED = "untracked"

# 文字標記後綴（`dashboard`／`list` 兩處 In Progress 渲染共用單一來源。
# list 原僅渲染狀態不含 lease 標記，使依賴其輸出帶 [RECLAIMABLE] 的假設
# 落空；改由本函式統一供應，避免各呼叫端各自維護一份對照表分裂）。
LEASE_TAG_LIVE = "LIVE"
LEASE_TAG_RECLAIMABLE = "RECLAIMABLE"

_LEASE_TEXT_TAGS = {
    LEASE_STATE_LIVE: f" [{LEASE_TAG_LIVE}]",
    LEASE_STATE_RECLAIMABLE: f" [{LEASE_TAG_RECLAIMABLE}]",
}


def format_lease_tag(state: Optional[str]) -> str:
    """將 `determine_lease_state` 回傳的三態轉為顯示用文字標記後綴。

    LIVE/RECLAIMABLE 回傳對應標記（如 `" [LIVE]"`，含前導空格便於直接
    附加於既有行尾）；UNTRACKED 或未知值回傳空字串（Never break
    userspace：既有無 lease 資訊的呼叫端輸出格式不受影響）。
    """
    return _LEASE_TEXT_TAGS.get(state, "")


def determine_lease_state(
    registry: Dict[str, Any],
    ticket: Dict[str, Any],
    pm_registry,
    now: datetime,
) -> str:
    """顯示層通用判定：ticket 的 lease 三態（唯一實作，`is_lease_reclaimable`
    為本函式的 derived predicate，見下方）。

    owner 為 FRESH session -> LEASE_STATE_LIVE（不可接手）；owner 為 STALE
    session，或 registry 已載入但未追蹤該票 lease（無 FRESH session 佐證，
    含 graceful SessionEnd 已刪除 entry 的情形）-> LEASE_STATE_RECLAIMABLE。
    registry 本身不可用（`pm_registry` 為 None）或未提供 `ticket["id"]`
    時，回傳 LEASE_STATE_UNTRACKED（唯一語意：無法判定，非「非 in_progress」
    的替代用途——呼叫端須自行只對 in_progress 票呼叫本函式，或改用
    `is_lease_reclaimable` 取得含 status 守衛的 derived predicate）。

    owner 為 None 時判為 RECLAIMABLE 而非 UNTRACKED，語意對齊
    `check_reclaimable`（實際 reclaim 命令）既有邏輯：registry 未追蹤 lease
    不阻擋 ghost 鑑識三查繼續判定。本函式僅是顯示層輕量篩選（不含 ghost
    鑑識），標記 RECLAIMABLE 不代表立即可 reclaim，仍須經
    `ticket track reclaim` 的三查關卡（ghost 鑑識保守原則未被放寬）。
    """
    ticket = ticket or {}
    ticket_id = ticket.get("id")
    if pm_registry is None or not ticket_id:
        return LEASE_STATE_UNTRACKED
    owner = _find_lease_owner(registry, ticket_id)
    if owner is None:
        return LEASE_STATE_RECLAIMABLE
    owner_data = (registry.get("sessions") or {}).get(owner) or {}
    if pm_registry.is_fresh(owner_data.get("heartbeat_ts"), now):
        return LEASE_STATE_LIVE
    return LEASE_STATE_RECLAIMABLE


def is_lease_reclaimable(
    registry: Dict[str, Any], ticket: Dict[str, Any], pm_registry, now: datetime
) -> bool:
    """顯示層輕量判定（`runqueue` 用；`sessions` 的 `reclaimable` 欄不呼叫
    本函式，自算 `status == "STALE"`，判準已分岔，見 references/track-command.md
    「track sessions 子命令」）：ticket 的 in_progress lease 是否已知無
    FRESH session 佐證持有（可能已 STALE，或 registry 未追蹤此票——含
    graceful SessionEnd 釋放後 entry 已刪除的情形）。

    `determine_lease_state` 的 derived predicate：status 守衛（僅
    in_progress 票才有意義判定 lease）於本函式收斂，owner/heartbeat 判定
    委派給 `determine_lease_state`。呼叫端不需在呼叫前自行篩選
    `status == "in_progress"`，對非 in_progress 票（如 pending）呼叫本函式
    不會誤標為可接手。

    僅檢查 heartbeat 新鮮度，不含 `reclaim_ticket` 實際執行前的 ghost 鑑識
    三查——鑑識涉及 git 呼叫，不適合逐票渲染表格時觸發。
    """
    ticket = ticket or {}
    if ticket.get("status") != STATUS_IN_PROGRESS:
        return False
    state = determine_lease_state(registry, ticket, pm_registry, now)
    return state == LEASE_STATE_RECLAIMABLE


def resolve_current_session_id() -> Optional[str]:
    """通用 session_id 解析入口，供 claim/reclaim 情境之外的呼叫端複用
    （例如 ticket md auto-commit 的 Session trailer 歸屬）。

    解析順序與 `claim_lease` 內部呼叫的 `_resolve_session_id` 一致：
    `CLAUDE_CODE_SESSION_ID` 環境變數優先，其次 registry 內與當前專案
    相符的唯一 FRESH session。任一步驟不可用（模組載入失敗 / 非 git
    環境 / 無法唯一判定）一律回傳 `None`，呼叫端不可虛構 session_id
    （同 claim_lease 契約）。
    """
    env_value = os.environ.get(ENV_SESSION_ID, "").strip()
    if env_value:
        return env_value

    registry, pm_registry = load_registry_snapshot()
    if pm_registry is None:
        return None
    project_root = _current_project_root()
    if project_root is None:
        return None
    now = datetime.now(timezone.utc)
    return _resolve_session_id(pm_registry, registry, project_root, now)


def _make_files_loader(fallback_version: str):
    """建立 `pm_registry.recompute_lease` 所需的 files_loader 閉包。

    files 欄位是 tickets 的推導物化值（非獨立累積狀態，設計裁決見團隊
    裁示）：每次 lease 事件皆以「調整後 tickets 清單當下的 write 集合
    聯集」整組重算覆蓋（並行安全判定改用 write 集合，ANA 型全唯讀宣告
    不再計入 registry.files），不做增量 append/merge——票面 where.files
    改窄後重跑 claim，registry.files 需同步縮窄，否則 track_conflicts 的
    registry/票面交叉比對會產生假陰性。

    `fallback_version` 供 ticket_id 無法從自身格式解析版本時使用（理論上
    不應發生，tickets 皆為 `{version}-W{wave}-{seq}` 格式，仍防禦）。
    """

    def _loader(ticket_id: str) -> List[str]:
        version = extract_version_from_ticket_id(ticket_id) or fallback_version
        ticket = load_ticket(version, ticket_id)
        if ticket is None:
            return []
        return write_files(ticket)

    return _loader


# ============================================================================
# claim 前置衝突警告（Phase 2 缺口 1、2 落地：僅比對 FRESH，不硬擋）
# ============================================================================


def _warn_fresh_conflicts(
    pm_registry,
    registry: Dict[str, Any],
    self_session_id: str,
    ticket_files: List[str],
    project_root: str,
    now: datetime,
) -> None:
    """claim 前置衝突檢查：比對其他 FRESH session 已宣告的 files，命中僅
    輸出警告，不阻擋 claim（父票設計要點 1）。

    自身 session 亦納入比對：同一 PM session 兩輪之間 claim 撞上自己已
    佔用的檔案時，先前版本直接跳過，完全無警告。自身 session 恆視為
    存活中，不受 `pm_registry.is_fresh` 的 FRESH 檢查限制——自撞的有效
    窗口是整個 session 生命週期（或直到 `release_lease` 把票移出），與
    跨 session 判定所依賴的 heartbeat TTL 不同源。
    """
    sessions = registry.get("sessions")
    if not isinstance(sessions, dict) or not ticket_files:
        return

    for session_id, data in sessions.items():
        if not isinstance(data, dict):
            continue
        if data.get("project") != project_root:
            continue
        is_self = session_id == self_session_id
        if not is_self and not pm_registry.is_fresh(data.get("heartbeat_ts"), now):
            continue

        other_files = data.get("files") or []
        matched = sorted({
            (tf if tf == of else f"{tf} ~ {of}")
            for tf in ticket_files
            for of in other_files
            if files_intersect(tf, of)
        })
        if not matched:
            continue
        if is_self:
            sys.stderr.write(
                "[lease] 檔案宣告與本 session 先前已認領的檔案有交集："
                f"{', '.join(matched)}（僅警告，不阻擋 claim）\n"
            )
        else:
            sys.stderr.write(
                f"[lease] 檔案宣告與 session {session_id} 的 FRESH lease 有交集："
                f"{', '.join(matched)}（僅警告，不阻擋 claim）\n"
            )


# ============================================================================
# claim / release 公開入口
# ============================================================================


def claim_lease(version: str, ticket_id: str) -> None:
    """claim 成功後呼叫：寫入 registry lease（自身 session tickets 加入本票，
    files 依調整後 tickets 清單整組重算覆蓋，非增量併入）+ FRESH session
    前置衝突警告。

    任何一步不可用（模組載入失敗 / 非 git 環境 / session_id 無法解析 /
    registry 無對應 entry）一律 stderr 告知並跳過，不影響已完成的 claim
    主流程——lease 寫入是 claim 的附加動作而非前提，契約降級語意與
    Phase 1/2 registry 讀寫一致。
    """
    ticket = load_ticket(extract_version_from_ticket_id(ticket_id) or version, ticket_id)
    if ticket is None:
        return
    ticket_files = write_files(ticket)

    pm_registry = _load_pm_registry()
    if pm_registry is None:
        sys.stderr.write("[lease] pm_registry 模組不可用，跳過 lease 寫入\n")
        return

    paths = pm_registry.get_registry_paths()
    if paths is None:
        sys.stderr.write("[lease] 非 git 環境，跳過 lease 寫入\n")
        return
    registry_file, lock_file = paths

    now = datetime.now(timezone.utc)
    registry = pm_registry.read_registry(registry_file)
    project_root = _current_project_root()
    if project_root is None:
        sys.stderr.write("[lease] 無法解析 git toplevel，跳過 lease 寫入\n")
        return

    session_id = _resolve_session_id(pm_registry, registry, project_root, now)
    if session_id is None:
        sys.stderr.write(
            "[lease] 無法判定當前 session_id（CLAUDE_CODE_SESSION_ID 未設定，"
            "且 registry 無法唯一匹配 FRESH session），跳過 lease 寫入\n"
        )
        return

    _warn_fresh_conflicts(pm_registry, registry, session_id, ticket_files, project_root, now)

    ok = pm_registry.recompute_lease(
        registry_file,
        lock_file,
        session_id,
        add_ticket_id=ticket_id,
        files_loader=_make_files_loader(version),
    )
    if not ok:
        sys.stderr.write(
            f"[lease] registry 無 session {session_id} 的 entry，跳過 lease 寫入\n"
        )


def release_lease(version: str, ticket_id: str) -> None:
    """complete/release 成功後呼叫：從 registry 移除本票 lease（tickets 移除
    + files 依剩餘 tickets 整組重算覆蓋，非增量移除）。

    找不到持有本票的 session 時視為無 lease 可清（正常情況，例如 claim
    時 lease 寫入已因故降級跳過），靜默返回，不視為錯誤。
    """
    pm_registry = _load_pm_registry()
    if pm_registry is None:
        return
    paths = pm_registry.get_registry_paths()
    if paths is None:
        return
    registry_file, lock_file = paths
    registry = pm_registry.read_registry(registry_file)

    owner = _find_lease_owner(registry, ticket_id)
    if owner is None:
        return

    pm_registry.recompute_lease(
        registry_file,
        lock_file,
        owner,
        remove_ticket_id=ticket_id,
        files_loader=_make_files_loader(version),
    )


class ReleaseGuardReason(Enum):
    """`check_release_guard` 放行/拒絕原因的結構化列舉。

    呼叫端（如 track.py 的 INFO 提示）依此列舉判定，不可再比對 reason
    文字——文字僅供人讀輸出，措辭調整不影響列舉值，判定不會靜默失效。
    `NO_LEASE_TRACKED` 專屬 release 路徑；reclaim 路徑的對應語意
    （`check_reclaimable` 回傳 owner is None）為獨立字串，不共用本列舉
    的任何成員。
    """

    MODULE_UNAVAILABLE = auto()
    NO_LEASE_TRACKED = auto()
    SELF_OWNED = auto()
    STALE_OWNER = auto()
    FRESH_OTHER_OWNER = auto()


def check_release_guard(
    ticket_id: str, now: Optional[datetime] = None
) -> Tuple[bool, ReleaseGuardReason, str]:
    """`ticket track release` 前置閘門：ticket_id 由「非自身」FRESH session
    持有時拒絕，呼叫端須依 `--force-release-others` 顯式旁路。

    release 先前對任何 in_progress 票不查 lease owner/FRESH 即轉 pending
    並清 registry lease，可完全繞過 reclaim 三道防線（STALE 判定 + ghost
    鑑識三查 + `--confirm`），並行 PM 誤操作會清掉活 session 的 lease。
    本函式補上與 `claim_lease` 對稱的前置檢查。

    fail-open 設計（與 `check_reclaimable` 的 fail-closed 方向相反，是刻意
    的）：release 是常用命令，lease 僅為附加防護層，任一步驟不可用（模組
    載入失敗 / 非 git 環境 / session_id 無法解析 / registry 未追蹤此票）
    一律放行，不阻塞正常釋放流程。`check_reclaimable` 操作的是「他人持有」
    的票，本質是破門而入，寧可誤拒也不可誤放；兩者防護方向依操作語意各自
    獨立設計，非共用同一保守原則。

    Args:
        now: 供測試注入固定時間點（同 `reclaim_ticket` 的 `now` 慣例），
            預設 None 時採用真實 UTC 現在時刻。

    Returns:
        (allowed, reason_code, reason) —— reason_code 為 `ReleaseGuardReason`
        列舉，供呼叫端結構化判定（不可比對 reason 文字）；reason 為人讀
        文字，allowed=False 時作警告輸出並要求顯式 `--force-release-others`，
        allowed=True 時附放行原因（供除錯與測試斷言）。
    """
    registry, pm_registry = load_registry_snapshot()
    if pm_registry is None:
        return (
            True,
            ReleaseGuardReason.MODULE_UNAVAILABLE,
            f"{ticket_id}: pm_registry 模組不可用，無法判定 lease owner，允許 release",
        )

    owner = _find_lease_owner(registry, ticket_id)
    if owner is None:
        return (
            True,
            ReleaseGuardReason.NO_LEASE_TRACKED,
            f"{ticket_id}: registry 未追蹤此票 lease，允許 release",
        )

    now = now or datetime.now(timezone.utc)
    project_root = _current_project_root()
    self_session_id = (
        _resolve_session_id(pm_registry, registry, project_root, now)
        if project_root is not None
        else None
    )
    if self_session_id is not None and owner == self_session_id:
        return (
            True,
            ReleaseGuardReason.SELF_OWNED,
            f"{ticket_id}: 由自身 session 持有，允許 release",
        )

    owner_data = (registry.get("sessions") or {}).get(owner) or {}
    if not pm_registry.is_fresh(owner_data.get("heartbeat_ts"), now):
        return (
            True,
            ReleaseGuardReason.STALE_OWNER,
            f"{ticket_id}: 持有 session {owner} 已逾時（STALE），允許 release",
        )

    return (
        False,
        ReleaseGuardReason.FRESH_OTHER_OWNER,
        f"{ticket_id} 由其他存活中的 session {owner}（FRESH）持有，"
        "release 會清除其 lease、可能繞過 reclaim 三道防線；"
        "如確認要強制釋放，請加 --force-release-others",
    )


# ============================================================================
# reclaim：ghost 鑑識三查
# ============================================================================


@dataclass
class GhostReport:
    """reclaim 前 ghost 鑑識三查結果（PC-166 防護 D 同款：未合併分支／髒檔
    交集任一命中即拒絕；Phase 4 審查修正 1：查詢本身失敗的「無法判定」亦
    視為拒絕，不與「查詢成功且無命中」的通過混淆——見
    `unmerged_branch_unknown` / `dirty_intersection_unknown`）。

    第 3 查（Exit Status 缺失）為 soft warning，不計入 `clean`：遺留票的
    定義正是執行者已不在，此章節必然無人能填，把常態當拒絕條件會使
    reclaim 對它最該服務的對象不可用，逼流量繞去零鑑識的
    `ticket track release`。「執行中票不可 reclaim」的性質已由
    `check_reclaimable` 的 FRESH lease 判定於呼叫 `run_ghost_forensics`
    之前獨立把關（見 `reclaim_ticket`），owner 為 None（registry 未追蹤
    lease）時則由未合併分支／髒檔交集兩查覆蓋——執行中的代理人通常仍有
    未合併分支或未提交變更，經測試驗證見
    `TestExitStatusMissingSoftWarningCoverage`。
    """

    unmerged_branch: bool = False
    unmerged_branch_names: List[str] = field(default_factory=list)
    unmerged_branch_unknown: bool = False
    dirty_intersection: bool = False
    dirty_files: List[str] = field(default_factory=list)
    dirty_intersection_unknown: bool = False
    exit_status_missing: bool = False
    dispatch_record_unknown: bool = False
    # 警告欄位（不計入 clean）：已合併分支的 worktree 已失效（需 prune）、
    # 不與 ticket_files 交集的未追蹤檔（多為建置產物）
    stale_worktrees: List[str] = field(default_factory=list)
    untracked_warning_files: List[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (
            self.unmerged_branch
            or self.dirty_intersection
            or self.dispatch_record_unknown
            or self.unmerged_branch_unknown
            or self.dirty_intersection_unknown
        )


def _dirty_file_paths(status_lines: List[str]) -> List[str]:
    """由已取得的 `git status --porcelain` 行清單解出路徑（rename 取新
    路徑），複用 `.claude/lib/git_utils.FileStatus` 的欄位切分常數
    （`GIT_STATUS_CODE_LEN`），不重寫解析邏輯（Phase 4 審查修正 7）。

    `git_utils` 不可用時退回原生切片長度 2（porcelain 格式恆定，同
    `GIT_STATUS_CODE_LEN` 現行值），僅為極端降級路徑防禦。
    """
    git_utils = _load_git_utils()
    code_len = git_utils.GIT_STATUS_CODE_LEN if git_utils is not None else 2

    paths: List[str] = []
    for line in status_lines:
        if len(line) < code_len + 1:
            continue
        file_path = line[code_len + 1:]
        if " -> " in file_path:
            file_path = file_path.split(" -> ", 1)[1].strip()
        file_path = file_path.strip('"')
        if file_path:
            paths.append(file_path)
    return paths


def _branch_names_ticket(branch: str, ticket_id: str) -> bool:
    """分支名含 ticket_id 且前後皆為票號邊界才算命中。

    前邊界：行首或非數字、非點字元（字母緊接如 `fix<id>` 仍命中，偏向不漏判殘留）；後邊界：行尾，或接非英數、非 `.`
    的字元（`X-36` 不命中 `X-363`，也不命中子票 `X-36.1`）。
    """
    pattern = r"(?<![0-9.])" + re.escape(ticket_id) + r"(?![0-9A-Za-z]|\.[0-9])"
    return re.search(pattern, branch) is not None


AGENT_BRANCH_PREFIX = "worktree-agent-"


def _dispatch_state_path() -> Optional[Path]:
    """dispatch-active.json 路徑（經 dispatch_tracker 公開函式；模組不可用回 None）。"""
    tracker = load_claude_lib("dispatch_tracker")
    root = _current_project_root()
    if tracker is None or root is None:
        return None
    return tracker.get_state_file_path(Path(root))


def _dispatch_branches_for_ticket(ticket_id: str) -> Optional[List[str]]:
    """dispatch-active 中 ticket_id 全等本票的紀錄所推得的 worktree-agent 分支名。

    檔案不存在回 `[]`（僅用輔訊號）；路徑無法解析或內容讀取／解析失敗回
    `None`（無法判定）。
    """
    path = _dispatch_state_path()
    if path is None:
        return None
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        records = data["dispatches"]
        return [
            AGENT_BRANCH_PREFIX + str(r["agent_id"])
            for r in records
            if r.get("ticket_id") == ticket_id and r.get("agent_id")
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.stderr.write(f"[lease] dispatch-active 讀取失敗，判無法判定: {exc}\n")
        return None


_WORKTREE_LIST_FAILED = object()


def _worktree_of_branch(branch: str) -> Any:
    """分支所在 worktree：`(路徑, 是否 prunable)`；無此分支回 None；
    `git worktree list` 失敗回 `_WORKTREE_LIST_FAILED`（與「無此分支」區分）。
    """
    lines = _run_git_lines(["worktree", "list", "--porcelain"])
    if lines is None:
        return _WORKTREE_LIST_FAILED
    path: Optional[str] = None
    prunable = False
    found = False
    for line in lines + [""]:
        if line.startswith("worktree "):
            path, prunable, found = line[len("worktree "):], False, False
        elif line.startswith("prunable"):
            prunable = True
        elif line == f"branch refs/heads/{branch}":
            found = True
        elif line == "" and found and path is not None:
            return (path, prunable)
    return None


def _worktree_hit_by_changes(
    wt: str, report: "GhostReport", ticket_files: List[str]
) -> bool:
    """worktree 有已追蹤未提交變更、未追蹤檔與 ticket_files 交集、或查詢失敗即命中。

    其餘未追蹤檔（建置產物）只記入 `untracked_warning_files`。
    """
    status = _run_git_lines(["status", "--porcelain", "--untracked-files=no"], cwd=wt)
    if status is None or status:
        return True
    untracked = _run_git_lines(["ls-files", "--others", "--exclude-standard"], cwd=wt)
    if untracked is None:
        return True
    hit = False
    for path in untracked:
        if any(files_intersect(path, tf) for tf in ticket_files):
            hit = True
        elif path not in report.untracked_warning_files:
            report.untracked_warning_files.append(path)
    return hit


def _branch_hit_by_dispatch(
    branch: str, unmerged: List[str], report: "GhostReport", ticket_files: List[str]
) -> bool:
    """分支未合併，或其 worktree 有未提交變更，即判殘留。

    worktree 已失效（prunable）、僅有不相關未追蹤檔屬放寬方向，只記警告；
    `worktree list` 失敗標 `unmerged_branch_unknown`（偏向拒絕）。
    """
    if branch in unmerged:
        return True
    info = _worktree_of_branch(branch)
    if info is _WORKTREE_LIST_FAILED:
        report.unmerged_branch_unknown = True
        return False
    if info is None:
        return False
    wt, prunable = info
    if prunable:
        if branch not in report.stale_worktrees:
            report.stale_worktrees.append(branch)
        return False
    return _worktree_hit_by_changes(wt, report, ticket_files)


def _subject_hit_branches(unmerged: List[str], ticket_id: str) -> Optional[List[str]]:
    """未合併 worktree-agent-* 分支中，commit 主旨命中本票號的分支；git 失敗回 None。"""
    hits: List[str] = []
    for name in unmerged:
        if not name.startswith(AGENT_BRANCH_PREFIX):
            continue
        subjects = _run_git_lines(["log", "--format=%s", name, "--not", "HEAD"])
        if subjects is None:
            return None
        if any(_branch_names_ticket(s, ticket_id) for s in subjects):
            hits.append(name)
    return hits


def _apply_dispatch_signals(
    report: "GhostReport", ticket_id: str, unmerged: List[str],
    ticket_files: List[str],
) -> None:
    """主訊號（dispatch-active 全等票號）與輔訊號（commit 主旨）補命中。"""
    candidates = _dispatch_branches_for_ticket(ticket_id)
    if candidates is None:
        report.dispatch_record_unknown = True
        candidates = []
    hits = [
        b for b in candidates
        if _branch_hit_by_dispatch(b, unmerged, report, ticket_files)
    ]
    subject_hits = _subject_hit_branches(unmerged, ticket_id)
    if subject_hits is None:
        report.unmerged_branch_unknown = True
        subject_hits = []
    for name in hits + subject_hits:
        report.unmerged_branch = True
        if name not in report.unmerged_branch_names:
            report.unmerged_branch_names.append(name)


def run_ghost_forensics(ticket_id: str, ticket_files: List[str], body: str) -> GhostReport:
    """執行 reclaim 前 ghost 鑑識三查：

    1. 未合併分支：`git branch --no-merged` 中存在含 ticket_id 的分支名（hard fail）。
    2. 髒檔交集：`git status --porcelain` 路徑與 ticket_files 有交集（hard fail）。
    3. 缺 Exit Status：票面 Exit Status 章節仍為佔位符 / 未找到（soft
       warning，僅記錄於報告，不影響 `GhostReport.clean`）。

    第 1、2 查依賴 git 查詢，查詢本身失敗（`_run_git_lines` 回傳 `None`）
    時標記對應 `*_unknown` 欄位為 `True`（無法判定，非「無命中」，仍計入
    `GhostReport.clean`，見該屬性定義）。第 3 查為純票面內容比對，不受此
    影響，且不參與 `clean` 判定。
    """
    report = GhostReport()

    branch_lines = _run_git_lines(
        ["for-each-ref", "--no-merged=HEAD", "--format=%(refname:short)", "refs/heads"]
    )
    if branch_lines is None:
        report.unmerged_branch_unknown = True
    else:
        unmerged = [line.strip() for line in branch_lines]
        for name in unmerged:
            if _branch_names_ticket(name, ticket_id):
                report.unmerged_branch = True
                report.unmerged_branch_names.append(name)
        _apply_dispatch_signals(report, ticket_id, unmerged, ticket_files)

    if ticket_files:
        status_lines = _run_git_lines(["status", "--porcelain"])
        if status_lines is None:
            report.dirty_intersection_unknown = True
        else:
            for dirty_path in _dirty_file_paths(status_lines):
                for tf in ticket_files:
                    if files_intersect(dirty_path, tf):
                        report.dirty_intersection = True
                        report.dirty_files.append(dirty_path)
                        break

    section = find_section(body or "", "Exit Status")
    if not section.found or _is_placeholder(section.content):
        report.exit_status_missing = True

    return report


def _check_status_label(hit: bool, unknown: bool) -> str:
    """三查單項狀態標籤：無法判定優先於命中/通過（查詢失敗時不可宣稱通過）。"""
    if unknown:
        return "無法判定（git 查詢失敗）"
    return "命中" if hit else "通過"


def render_ghost_report(ticket_id: str, report: GhostReport) -> str:
    lines = [f"=== Ghost 鑑識報告: {ticket_id} ==="]
    branch_detail = f"（{', '.join(report.unmerged_branch_names)}）" if report.unmerged_branch_names else ""
    branch_status = _check_status_label(report.unmerged_branch, report.unmerged_branch_unknown)
    lines.append(f"  1. 未合併分支: {branch_status}{branch_detail}")
    dirty_detail = f"（{', '.join(report.dirty_files)}）" if report.dirty_files else ""
    dirty_status = _check_status_label(report.dirty_intersection, report.dirty_intersection_unknown)
    lines.append(f"  2. 髒檔交集: {dirty_status}{dirty_detail}")
    exit_status_label = "缺失/佔位符（警告，不影響鑑識結果）" if report.exit_status_missing else "已填寫"
    lines.append(f"  3. Exit Status 章節: {exit_status_label}")
    if report.dispatch_record_unknown:
        lines.append("  4. dispatch-active 紀錄: 無法判定（讀取失敗）")
    if report.stale_worktrees:
        lines.append(
            f"  警告: worktree 已失效（需 prune）: {', '.join(report.stale_worktrees)}"
        )
    if report.untracked_warning_files:
        lines.append(
            f"  警告: worktree 內有未追蹤檔（與本票檔案無交集，不影響鑑識）: "
            f"{', '.join(report.untracked_warning_files)}"
        )
    verdict = '鑑識通過，允許 reclaim' if report.clean else '鑑識未通過，拒絕 reclaim'
    if report.untracked_warning_files:
        verdict += "；有未追蹤檔，接手前先檢查舊 worktree"
    lines.append(f"  結論: {verdict}")
    return "\n".join(lines)


def check_reclaimable(
    ticket: Dict[str, Any],
    ticket_id: str,
    registry: Dict[str, Any],
    pm_registry,
    now: datetime,
) -> Tuple[bool, str, Optional[str]]:
    """判定票是否可 reclaim。

    Returns:
        (reclaimable, reason, owner_session_id) —— owner_session_id 為 None
        代表 registry 未追蹤此票 lease（無 FRESH session 佐證資料），仍允許
        依 ghost 三查判定（registry 缺失非阻擋條件，見 Registry Schema 契約
        「損毀/缺檔處置」降級語意）。
    """
    if ticket.get("status") != STATUS_IN_PROGRESS:
        return False, f"{ticket_id} 非 in_progress 狀態，無法 reclaim", None

    owner = _find_lease_owner(registry, ticket_id)
    if owner is None:
        return (
            True,
            "registry 未追蹤此票 lease（無 FRESH session 佐證），允許依 ghost 鑑識判定",
            None,
        )

    if pm_registry is not None:
        owner_data = (registry.get("sessions") or {}).get(owner) or {}
        if pm_registry.is_fresh(owner_data.get("heartbeat_ts"), now):
            return False, f"{ticket_id} 持有 session {owner} 仍存活（FRESH），無需 reclaim", owner

    return True, f"{ticket_id} 持有 session {owner} 已逾時（STALE），可 reclaim", owner


def _apply_reclaim(version: str, ticket_id: str) -> Optional[str]:
    """三查通過 + --confirm 後：票面轉回 pending，清 started_at/assigned。

    Returns:
        Optional[str]: 成功回傳 None；失敗回傳 `load_and_validate_ticket`
            的原始錯誤訊息（供呼叫端 stderr 輸出，Phase 4 審查修正 10：
            舊版僅回傳 bool，錯誤原因被吞掉）。
    """
    version = extract_version_from_ticket_id(ticket_id) or version
    lock_target = Path(get_ticket_path(version, ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(version, ticket_id)
        if error:
            return error
        ticket["status"] = STATUS_PENDING
        ticket["assigned"] = False
        ticket["started_at"] = None
        ticket_path = resolve_ticket_path(ticket, version, ticket_id)
        save_ticket(ticket, ticket_path)
    return None


def reclaim_ticket(
    version: str,
    ticket_id: str,
    *,
    confirm: bool,
    now: Optional[datetime] = None,
    landing_report_hook: Optional[Callable[[str, str, str, datetime], None]] = None,
) -> int:
    """`ticket track reclaim` 主邏輯。

    僅接受 reclaimable 票（in_progress 且無 FRESH session 佐證，或
    registry 未追蹤）；強制 ghost 鑑識三查，任一命中或無法判定即拒絕。
    預設 dry-run 僅印鑑識報告；`--confirm` 且三查全過才轉回 pending 並清
    registry lease。

    `landing_report_hook`：`--confirm` 落地成功後呼叫，簽章為
    `(version, ticket_id, report_text, now)`，供呼叫端把鑑識報告落票
    （3-F 共用原則：前置檢查衡量的是可寫 artifact，鑑識結果原僅印在
    終端機不落票，`--confirm` 決策無法回溯稽核）。本模組刻意不 import
    `ticket_system.commands.*`（見檔頭層級邊界說明），落票所需的
    `execute_append_log` 由 commands 層（`track.py`）注入本 hook 完成，
    `reclaim_ticket` 本身不知道落票的具體實作。hook 拋出的例外由呼叫端
    （hook 自身）吞下並記 stderr，不影響 reclaim 狀態轉換已完成的事實
    （落票為稽核強化，非 reclaim 成功的前提）；為 None（預設）時行為與
    既有呼叫端逐字一致（回歸不變）。

    外層流程跨兩把獨立鎖，非單一原子操作（Phase 4 審查修正 3，誠實記載
    非改架構）：`check_reclaimable` 讀取 registry（無鎖快照）→ ghost 鑑識
    （純讀取，無鎖）→ `_apply_reclaim` 持 ticket md 的 `file_lock` → 之後
    才呼叫 `recompute_lease` 持 registry 的 `_registry_lock`。STALE 判定
    讀取與票面/registry 落地之間存在窄視窗：理論上 owner session 可能在
    此視窗內恢復心跳，但視窗內完成的 reclaim 已通過鑑識（無在途工作跡證），
    影響侷限於「STALE 誤判為短暫失聯的 session 遺失一張已無在途工作證據
    的票」，非資料損毀風險。

    Args:
        now: 供測試注入固定時間點（同 track_sessions.py 的 `_now` 慣例），
            預設 None 時採用真實 UTC 現在時刻。

    Returns:
        int: exit code（0 成功或 dry-run 完成，1 拒絕）
    """
    ticket = load_ticket(extract_version_from_ticket_id(ticket_id) or version, ticket_id)
    if ticket is None:
        sys.stderr.write(f"[reclaim] 找不到 Ticket: {ticket_id}\n")
        return 1

    pm_registry = _load_pm_registry()
    now = now or datetime.now(timezone.utc)
    registry: Dict[str, Any] = empty_registry_skeleton()
    registry_paths = None
    if pm_registry is not None:
        registry_paths = pm_registry.get_registry_paths()
        if registry_paths is not None:
            registry = pm_registry.read_registry(registry_paths[0])

    reclaimable, reason, owner = check_reclaimable(ticket, ticket_id, registry, pm_registry, now)
    print(f"[reclaim] {ticket_id}: {reason}")
    if not reclaimable:
        return 1

    ticket_files = where_files(ticket)
    body = ticket.get("_body", "")
    report = run_ghost_forensics(ticket_id, ticket_files, body)
    print(render_ghost_report(ticket_id, report))

    if not report.clean:
        print(
            f"[reclaim] {ticket_id}: 鑑識未通過，拒絕 reclaim"
            "（命中項代表可能存在 ghost 工作，先對帳未合併分支/髒檔再重試）"
        )
        return 1

    if not confirm:
        print(f"[reclaim] {ticket_id}: dry-run 完成，鑑識通過；加 --confirm 執行實際 reclaim")
        return 0

    apply_error = _apply_reclaim(version, ticket_id)
    if apply_error is not None:
        sys.stderr.write(f"[reclaim] {ticket_id}: 票面更新失敗：{apply_error}\n")
        return 1

    if owner is not None and pm_registry is not None and registry_paths is not None:
        registry_file, lock_file = registry_paths
        pm_registry.recompute_lease(
            registry_file,
            lock_file,
            owner,
            remove_ticket_id=ticket_id,
            files_loader=_make_files_loader(version),
        )

    if landing_report_hook is not None:
        try:
            landing_report_hook(version, ticket_id, render_ghost_report(ticket_id, report), now)
        except Exception as exc:  # noqa: BLE001 - 落票失敗不影響 reclaim 已完成的狀態轉換
            sys.stderr.write(
                f"[reclaim] {ticket_id}: 鑑識報告落票失敗（不影響 reclaim 本身）：{exc}\n"
            )

    print(f"[reclaim] {ticket_id}: 已轉回 pending，registry lease 已清除")
    return 0


if __name__ == "__main__":
    from ticket_system.lib.messages import print_not_executable_and_exit
    print_not_executable_and_exit()
