"""
Ticket lifecycle 操作模組

負責 Ticket 生命週期的核心操作：claim（認領）、complete（完成）、release（釋放）
"""

import argparse
import logging
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Literal, Sequence, Tuple, Optional

from ticket_system.lib.constants import (
    STATUS_PENDING,
    STATUS_IN_PROGRESS,
    STATUS_COMPLETED,
    STATUS_BLOCKED,
    STATUS_CLOSED,
    STATUS_LABELS,
    TERMINAL_STATUSES,
    CLOSE_REASONS,
    CLOSE_REASON_RETROSPECTIVE_UNKNOWN,
)
from ticket_system.lib.close_resolution_check import check_closed_by
from ticket_system.lib.file_conflict import write_files
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.identity_guard import PM_AGENT_NAME
from ticket_system.lib.who_history import last_non_pm_executor, record_who_change
from ticket_system.lib.managed_subsections import DISPATCH_LOG_SECTION, find_h3_subsection
from ticket_system.lib.section_locator import find_section
from ticket_system.lib.precondition import require_in_progress, write_force_usage_log
from ticket_system.lib.ticket_loader import (
    get_project_root,
    get_ticket_path,
    list_tickets,
    load_ticket,
    save_ticket,
)
from ticket_system.lib.staleness import format_stale_warning
from ticket_system.lib.ticket_validator import (
    validate_claimable_status,
    validate_completable_status,
    validate_acceptance_criteria,
    validate_execution_log,
    validate_execution_log_by_type,
    validate_self_check_subsection,
    extract_version_from_ticket_id,
)
from ticket_system.lib.messages import (
    ErrorMessages,
    InfoMessages,
    WarningMessages,
    format_error,
    format_info,
    format_warning,
)
from ticket_system.lib.command_lifecycle_messages import (
    LifecycleMessages,
    format_msg,
)
from ticket_system.lib.command_tracking_messages import (
    ClaimWrapMessages,
)
from ticket_system.lib.claude_lib_loader import load_claude_lib
from ticket_system.lib.git_ops import AppendSpec, commit_files_isolated
from ticket_system.lib import git_utils, pending_commit
from ticket_system.lib.git_utils import (
    EXIT_AUTO_COMMIT_FAILED,
    format_write_command_commit_failure,
)
from ticket_system.lib.paths import get_ticket_state_root
from ticket_system.lib.tdd_sequence import (
    validate_phase_prerequisite,
    PHASE_LABELS,
)
from ticket_system.lib.tdd_phase_inference import (
    infer_next_tdd_phase,
    TDD_PHASE_SOURCE_AUTO,
    TDD_PHASE_SOURCE_MANUAL,
)
from ticket_system.lib.ticket_builder import get_schema_note
from ticket_system.lib.ticket_ops import (
    load_and_validate_ticket,
    resolve_ticket_path,
)
from ticket_system.lib.worklog_appender import (
    append_worklog_progress,
    worklog_append_spec,
    _build_worklog_path,
)


def _build_worklog_path_for_stage(version: str) -> str:
    """取得 worklog 絕對路徑供 git add 使用。

    薄封裝 `_build_worklog_path`，回傳 str 並隔離測試替身（test 可 patch
    此 symbol 而不影響 worklog_appender 內部呼叫）。
    """
    return str(_build_worklog_path(version))
from ticket_system.lib.ui_constants import SEPARATOR_PRIMARY
from ticket_system.lib.project_root import resolve_project_cwd
from ticket_system.lib.blocker_resolution import is_fully_unblocked, list_open_versions
from ticket_system.lib.where_overlap import (
    normalized_where_files,
    overlapping_paths,
    where_file_entries,
)
from ticket_system.lib.machine_path_detector import scan_ticket_file_for_machine_paths
from ticket_system.commands.claim_verification import (
    collect_ac_verifications,
    prompt_user_decision,
    render_results,
    run_all_verifications,
    summarize_results,
)


# ============================================================================
# Source ANA 完成提示
# ============================================================================

def _print_source_ana_complete_hint(ticket: Dict[str, Any], version: str) -> None:
    """IMP complete 後檢查 source ANA 的 spawned 是否全 completed，給出提示。

    觸發條件：
    - 完成的 ticket type=IMP
    - source_ticket 非空
    - source ANA 存在且 status=in_progress
    - source ANA 的 spawned_tickets 全部 completed

    輸出（stdout，非阻擋）：
      → Source ANA <id> spawned 全 completed，可考慮 ticket track complete <id>
    """
    if ticket.get("type") != "IMP":
        return
    source_id = ticket.get("source_ticket")
    if not source_id:
        return

    source = load_ticket(
        extract_version_from_ticket_id(source_id) or version, source_id
    )
    if not source:
        return
    if source.get("type") != "ANA":
        return
    if source.get("status") != STATUS_IN_PROGRESS:
        return

    spawned_ids = source.get("spawned_tickets") or []
    if not spawned_ids:
        return

    for sid in spawned_ids:
        spawned = load_ticket(extract_version_from_ticket_id(sid) or version, sid)
        if not spawned:
            return
        if spawned.get("status") not in TERMINAL_STATUSES:
            return

    print(
        f"  → Source ANA {source_id} spawned 全 completed，"
        f"可考慮 ticket track complete {source_id}"
    )


# ============================================================================
# where.files 重疊 pending 票提示
# ============================================================================

def _compute_file_heat(ticket_map: Dict[str, Any]) -> Dict[str, int]:
    """計算每個 where.files 路徑跨 ticket_map 全部票（不分狀態）出現的次數。

    熱度越低代表該路徑越罕見；兩票同時碰到罕見路徑比同時碰到熱門路徑
    （如共用設定檔、共用目錄宣告）更可能是同一議題的重複，而非同子系統
    的巧合共用。直接走訪既有 ticket_map（complete 已載入）以 Counter 累加，
    不另發起 IO。
    """
    heat: Dict[str, int] = {}
    for other in ticket_map.values():
        for file_path in normalized_where_files(other):
            heat[file_path] = heat.get(file_path, 0) + 1
    return heat


def _print_overlapping_pending_hint(
    ticket: Dict[str, Any], ticket_map: Dict[str, Any]
) -> None:
    """complete 成功後列出 where.files 與 pending 票有交集者，依特異性排序。

    介入點置於 complete：收尾者剛讀完程式碼，是全流程中對「本次變更實際
    涵蓋範圍」資訊量最高的角色，而建票時可得的標題文字與 where.files 粒度
    不足以支撐判定。提示為純 stdout 輸出，不改變 exit code，不阻擋 complete。

    交集判定刻意使用「有交集」（`own_files & other_files != set()`）而非
    子集測試：子集測試會漏掉宣告了自己專屬測試檔的吸收方（其檔案集合因此
    不成為另一票的子集），且以子集結果作阻擋依據時誤攔率過高（實測涵蓋
    三成以上的 pending backlog，多數為同檔不同議題的合法票）。觸發判準與
    候選集合本身不因排序而改變，僅輸出順序調整——收緊判準會弄丟低出現
    次數的真陽性樣本，故改以排序降低閱讀成本：候選依交集檔案的特異性
    （交集中最低的檔案熱度）由低到高排序，熱度越低代表該檔案越罕見、
    兩票同時命中它就越可疑，故排在越前面，每列並標註該數值供收尾者自行
    判斷可信度。最終是否吸收仍由收尾者人工判定，本函式不做過濾。
    """
    own_id = ticket.get("id", "")
    own_entries = where_file_entries(ticket)
    if not own_entries:
        return

    file_heat = _compute_file_heat(ticket_map)

    overlapping: List[Tuple[str, str, int]] = []
    for other_id, other in ticket_map.items():
        if other_id == own_id:
            continue
        if other.get("status") != STATUS_PENDING:
            continue
        intersection = overlapping_paths(own_entries, where_file_entries(other))
        if not intersection:
            continue
        specificity = min(file_heat.get(f, 0) for f in intersection)
        overlapping.append((other_id, other.get("title", ""), specificity))

    if not overlapping:
        return

    overlapping.sort(key=lambda item: item[2])

    print()
    print(
        "  → where.files 與以下 pending 票有交集，請確認是否已吸收其範圍"
        "（依交集特異性排序，熱度越低越前面）："
    )
    for other_id, other_title, specificity in overlapping:
        print(f"     - {other_id}: {other_title}（特異性：熱度 {specificity}）")
    print(
        f"     若已吸收，請標記 relatedTo："
        f"ticket track set-related-to {own_id} \"{overlapping[0][0]}\" --add"
    )
    print("     若無吸收，可略過此提示")


# ============================================================================
# 自動 Handoff 輔助函式
# ============================================================================

def _auto_handoff_if_needed(ticket: Dict[str, Any], analysis: Dict[str, Any], version: str) -> None:
    """
    完成 Ticket 後，若有建議的下一步任務，自動建立 handoff 檔案

    Args:
        ticket: 已完成的 Ticket 資料
        analysis: 任務鏈分析結果（包含 suggestions）
        version: Ticket 所屬版本
    """
    # 若任務鏈全部完成，不建立 handoff
    if analysis.get("chain_complete", False):
        return

    # 若無建議的下一步，不建立 handoff
    suggestions = analysis.get("suggestions", [])
    if not suggestions:
        return

    # 選擇優先級最高的建議任務
    next_suggestion = suggestions[0]
    next_ticket_id = next_suggestion.get("ticket_id")
    next_title = next_suggestion.get("title", "")

    if not next_ticket_id:
        return

    # 載入下一步任務
    next_ticket = load_ticket(
        extract_version_from_ticket_id(next_ticket_id) or version, next_ticket_id
    )
    if not next_ticket:
        return

    # 調用 handoff.py 的內部函式建立 handoff 檔案
    try:
        from ticket_system.commands.handoff import _create_handoff_file_internal
        exit_code = _create_handoff_file_internal(next_ticket, "auto")
        if exit_code == 0:
            _print_auto_handoff_prompt(next_ticket_id, next_title)
    except ImportError:
        # 如果無法匯入，靜默跳過自動 handoff
        pass


def _print_auto_handoff_prompt(next_ticket_id: str, next_title: str) -> None:
    """
    印出自動 handoff 完成後的提示訊息

    Args:
        next_ticket_id: 下一步任務 ID
        next_title: 下一步任務標題
    """
    print()
    print(LifecycleMessages.AUTO_HANDOFF_SEPARATOR)
    print(LifecycleMessages.AUTO_HANDOFF_HEADER)
    print(LifecycleMessages.AUTO_HANDOFF_SEPARATOR)
    print()
    print(format_msg(LifecycleMessages.AUTO_HANDOFF_NEXT_TASK, next_ticket_id=next_ticket_id))
    print(format_msg(LifecycleMessages.AUTO_HANDOFF_NEXT_TASK_TITLE, next_title=next_title))
    print()
    print(LifecycleMessages.AUTO_HANDOFF_CLEAR_PROMPT)
    print()
    print(LifecycleMessages.AUTO_HANDOFF_AUTO_LOAD)
    print(LifecycleMessages.AUTO_HANDOFF_SEPARATOR)
    print()


# ============================================================================
# Phase 前置條件驗證輔助函式
# ============================================================================

def _get_completed_phases_in_chain(ticket: Dict[str, Any], version: str) -> List[str]:
    """
    取得同任務鏈中已完成的所有 Phase。

    根據 Ticket 的 tdd_phase 欄位和任務鏈結構，找出該任務鏈中
    所有已完成（status: completed）的 Phase。

    Args:
        ticket: 當前 Ticket 資料
        version: Ticket 所屬版本

    Returns:
        List[str]: 已完成的 Phase 清單（如 ["phase1", "phase2", "phase3a"]）
    """
    completed_phases = []

    # Guard Clause：若無 chain 資訊，無法分析
    chain = ticket.get("chain", {})
    if not chain:
        return completed_phases

    # 取得任務鏈根 ID
    root_id = chain.get("root", ticket.get("id", ""))

    # 列出所有 Ticket 並建立映射
    all_tickets = list_tickets(version)
    ticket_map = {t.get("id"): t for t in all_tickets}

    # Guard Clause：無法取得所有 Ticket
    if not all_tickets:
        return completed_phases

    # 找出所有屬於同一任務鏈的 Ticket（透過 chain.root）
    chain_tickets = [
        t for t in all_tickets
        if t.get("chain", {}).get("root") == root_id
    ]

    # 遍歷任務鏈中的所有 Ticket，收集已完成且有 tdd_phase 的任務
    for t in chain_tickets:
        status = t.get("status", "")
        tdd_phase = t.get("tdd_phase", "")

        # 只收集已完成且有 tdd_phase 的任務
        if status == STATUS_COMPLETED and tdd_phase:
            # 正規化 phase 名稱（確保格式一致）
            normalized_phase = _normalize_phase_name(tdd_phase)
            if normalized_phase and normalized_phase not in completed_phases:
                completed_phases.append(normalized_phase)

    return completed_phases


def _normalize_phase_name(phase: str) -> str:
    """
    正規化 Phase 名稱，確保與標準格式一致。

    支援各種輸入格式：
    - "phase1", "Phase 1", "phase1", "Phase 1（功能設計）" → "phase1"
    - "phase3a", "Phase 3a", "phase3a" → "phase3a"
    - "Phase 2（測試設計）" → "phase2"

    Args:
        phase: 原始 Phase 名稱

    Returns:
        str: 正規化後的 Phase 名稱（如 "phase1"），若無效返回空字符串
    """
    if not phase:
        return ""

    # 轉換為小寫並移除空格
    normalized = phase.lower().strip()

    # 移除中括弧及其內容（如 "Phase 1（功能設計）" → "phase 1"）
    if "（" in normalized:
        normalized = normalized.split("（")[0].strip()
    if "(" in normalized:
        normalized = normalized.split("(")[0].strip()

    # 移除 "phase" 前綴，解析數字部分
    if normalized.startswith("phase"):
        # 提取數字部分（如 "phase1" → "1", "phase3a" → "3a"）
        num_part = normalized[5:].strip()
        # 重新組合為標準格式
        if num_part:
            return f"phase{num_part}"

    # 若不符合預期格式，返回空字符串
    return ""


def _print_phase_prerequisite_warning(
    ticket_id: str,
    current_phase: str,
    missing_prerequisites: List[str],
    version: str,
) -> None:
    """
    印出 Phase 前置條件警告訊息。

    顯示缺失的前置 Phase 及其對應的 Ticket ID。

    Args:
        ticket_id: 當前 Ticket ID
        current_phase: 當前 Phase
        missing_prerequisites: 缺失的前置 Phase 清單
        version: 版本號
    """
    print()
    print(LifecycleMessages.PHASE_PREREQUISITE_WARNING_SEPARATOR)
    print(LifecycleMessages.PHASE_PREREQUISITE_WARNING_HEADER)
    print(LifecycleMessages.PHASE_PREREQUISITE_WARNING_SEPARATOR)
    print()

    # 顯示當前 Ticket 的 Phase
    current_phase_label = PHASE_LABELS.get(current_phase, current_phase)
    print(format_msg(LifecycleMessages.PHASE_PREREQUISITE_CURRENT, ticket_id=ticket_id, current_phase_label=current_phase_label))

    # 顯示缺失的前置 Phase
    if missing_prerequisites:
        print()
        print(LifecycleMessages.PHASE_PREREQUISITE_MISSING_HEADER)
        for missing_phase in missing_prerequisites:
            missing_label = PHASE_LABELS.get(missing_phase, missing_phase)
            print(format_msg(LifecycleMessages.PHASE_PREREQUISITE_MISSING_ITEM, missing_label=missing_label))

        # 嘗試找到同任務鏈中對應的 Ticket
        all_tickets = list_tickets(version)
        ticket = load_ticket(version, ticket_id)
        if ticket and all_tickets:
            chain = ticket.get("chain", {})
            root_id = chain.get("root", ticket_id)

            # 找出屬於同任務鏈的缺失 Phase 對應 Ticket
            print()
            print(LifecycleMessages.PHASE_PREREQUISITE_CORRESPONDING)
            for missing_phase in missing_prerequisites:
                for t in all_tickets:
                    t_root = t.get("chain", {}).get("root", t.get("id", ""))
                    t_phase = _normalize_phase_name(t.get("tdd_phase", ""))
                    if t_root == root_id and t_phase == missing_phase:
                        t_id = t.get("id", "")
                        t_status = t.get("status", "pending")
                        t_title = t.get("title", "")
                        print(format_msg(LifecycleMessages.PHASE_PREREQUISITE_CORRESPONDING_ID, ticket_id=t_id))
                        print(format_msg(LifecycleMessages.PHASE_PREREQUISITE_CORRESPONDING_TITLE, title=t_title))
                        print(format_msg(LifecycleMessages.PHASE_PREREQUISITE_CORRESPONDING_STATUS, status=t_status))

    print()
    print(LifecycleMessages.PHASE_PREREQUISITE_SUGGESTION)
    print()


# ============================================================================
# Body 同步輔助函式
# ============================================================================

def sync_completion_body_fields(
    body: str,
    completed_at: str,
    executing_agent: str = "",
    overwrite_agent: bool = False,
    review_status: Optional[str] = None,
) -> str:
    """
    將 frontmatter 的完成資訊同步寫回 body 的 Completion Info 區塊。

    處理三個欄位（僅替換 placeholder，不覆蓋已填值）：
    - **Completion Time**: (pending) → completed_at ISO
    - **Executing Agent**: 若為空或 placeholder，填入 executing_agent
    - **Review Status**: review_status 非空時，僅替換 pending；否則保留現狀

    Args:
        body: Ticket body 文字
        completed_at: ISO 時間字串
        executing_agent: 執行者（可為空）
        overwrite_agent: True 時覆寫已填的 Executing Agent（執行者由 who.history 推導時）
        review_status: 判定後的審查狀態（None 表示不寫）

    Returns:
        更新後的 body 文字；若無相符欄位則原樣返回。
    """
    if not body:
        return body

    # Completion Time: 僅替換 (pending) placeholder
    body = re.sub(
        r"(\*\*Completion Time\*\*:\s*)\(pending\)",
        lambda m: f"{m.group(1)}{completed_at}",
        body,
    )

    # Executing Agent: 僅當為空或 placeholder 時填入
    if executing_agent:
        value_pattern = r"[^\n]*" if overwrite_agent else r"(?:\(pending\)|TBD|未指派)?"
        body = re.sub(
            r"(\*\*Executing Agent\*\*:[ \t]*)" + value_pattern + r"[ \t]*$",
            lambda m: f"{m.group(1)}{executing_agent}",
            body,
            flags=re.MULTILINE,
        )

    # Review Status: 僅替換 pending，已填值不覆蓋
    if review_status:
        body = re.sub(
            r"(\*\*Review Status\*\*:[ \t]*)pending[ \t]*$",
            lambda m: f"{m.group(1)}{review_status}",
            body,
            flags=re.MULTILINE,
        )

    return body


def _judge_review_status(ticket: Dict[str, Any]) -> Optional[str]:
    """依 Phase 4 審查證據判定 Review Status。

    重用 acceptance_checkers.phase4_review_checker 的證據判定（gate 同一份）：
    非 IMP 回 "n/a"；IMP 有證據回 "reviewed"；無證據或判定器不可用回 None（維持 pending）。
    """
    if (ticket.get("type") or "").upper() != "IMP":
        return "n/a"
    try:
        hooks_dir = str(Path(__file__).resolve().parents[4] / "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        from acceptance_checkers import phase4_review_checker as p4
    except Exception as exc:  # noqa: BLE001 — 判定器不可用時維持 pending
        sys.stderr.write(f"[complete] Review Status 判定器不可用，維持 pending: {exc}\n")
        return None
    if p4.has_phase4_review_evidence(ticket.get("_body", "")):
        return "reviewed"
    return None


def _print_runtime_review_warnings(ticket: Dict[str, Any]) -> None:
    """complete 執行期輸出 ANA multi_view_status 與 IMP 審查者身份警告（不阻擋）。

    重用 hooks/acceptance_checkers 的判定（與 gate 同一份）；判定器不可用或
    判定拋例外時寫 stderr 後略過，不影響 complete 結果。
    """
    root = Path(__file__).resolve().parents[5]
    hooks_dir = str(root / ".claude" / "hooks")
    if hooks_dir not in sys.path:
        sys.path.insert(0, hooks_dir)
    log = logging.getLogger(__name__)
    try:
        from acceptance_checkers.multi_view_checker import check_multi_view_status
        _, mv_msg = check_multi_view_status(ticket.get("_body", ""), ticket, root, log)
    except Exception as exc:  # noqa: BLE001 — 警告類重判失敗不阻擋 complete
        sys.stderr.write(f"[complete] 執行期 multi_view 重判失敗，略過: {exc}\n")
        mv_msg = None
    if mv_msg:
        print()
        print(format_warning(mv_msg))

    try:
        from acceptance_checkers.phase4_review_checker import check_reviewer_identity
        reviewer_msg = check_reviewer_identity(ticket.get("_body", ""), ticket, log)
    except Exception as exc:  # noqa: BLE001 — 警告類重判失敗不阻擋 complete
        sys.stderr.write(f"[complete] 執行期審查者身份重判失敗，略過: {exc}\n")
        return
    if reviewer_msg:
        print()
        print(format_warning(f"[審查者身份] {ticket.get('id')}：{reviewer_msg}"))


_GATE_LOG_NAME = "ticket-complete-gate"


def _open_gate_logger() -> logging.Logger:
    """結案判定日誌：hook-logs/ticket-complete-gate/；目錄不可寫時改寫 stderr。"""
    logger = logging.Logger(_GATE_LOG_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        log_dir = _hook_logs_root() / _GATE_LOG_NAME
        log_dir.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.FileHandler(
            log_dir / f"{_GATE_LOG_NAME}-{datetime.now():%Y%m%d}.log",
            encoding="utf-8",
            delay=True,
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
    except OSError as exc:
        sys.stderr.write(f"[{_GATE_LOG_NAME}] 日誌檔無法開啟，改寫 stderr：{exc}\n")
        handler = logging.StreamHandler(sys.stderr)
    logger.addHandler(handler)
    return logger


def _used_bypass_flags(
    unmerged_ok: Optional[str], force: bool, skip_body_check: bool
) -> List[str]:
    """本次命令實際帶的旁路旗標名，順序固定。"""
    used = (
        ("unmerged-ok", unmerged_ok is not None),
        ("force", force),
        ("skip-body-check", skip_body_check),
    )
    return [name for name, present in used if present]


def _log_gate_verdict(
    command: str,
    ticket_id: str,
    sources: List[str],
    collector_ran: bool = True,
    bypass_flags: Sequence[str] = (),
) -> None:
    """記錄一次結案判定：票號、結果、命中來源、帶了哪些旁路旗標。

    收集器沒有執行時加 collector=not_run；無其他未滿足項時 result 為 not_run，
    不得與通過同形。
    """
    if sources:
        result = "blocked"
    else:
        result = "passed" if collector_ran else "not_run"
    logger = _open_gate_logger()
    try:
        logger.info(
            "ticket=%s command=%s result=%s sources=%s%s bypass=%s",
            ticket_id,
            command,
            result,
            ",".join(sources) or "-",
            "" if collector_ran else " collector=not_run",
            ",".join(bypass_flags) or "none",
        )
    finally:
        for handler in logger.handlers:
            handler.close()


def _collect_gate_blockers(
    ticket: Dict[str, Any],
    ticket_id: str,
    version: str,
    sources: Optional[Tuple[str, ...]] = None,
) -> Optional[List[Tuple[str, str]]]:
    """以磁碟上的票檔執行 gate 同款阻擋檢查（completion_blockers）。

    收集器無法匯入或票檔讀不到時寫 stderr 並回傳 None（未執行，呼叫端放行）。
    """
    logger = _open_gate_logger()
    try:
        hooks_dir = str(Path(__file__).resolve().parents[4] / "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        from acceptance_checkers.completion_blockers import collect_completion_blockers
        from lib import parse_ticket_frontmatter

        path = Path(ticket.get("_path") or get_ticket_path(version, ticket_id))
        content = path.read_text(encoding="utf-8")
        return collect_completion_blockers(
            ticket_id,
            content,
            parse_ticket_frontmatter(content),
            get_ticket_state_root(),
            logger,
            sources=sources,
        )
    except Exception as exc:  # noqa: BLE001 — 收集器故障不得封死所有結案
        notice = f"[{_GATE_LOG_NAME}] {ticket_id} 無法執行結案阻擋檢查，放行: {exc}"
        sys.stderr.write(notice + "\n")
        logger.error(notice)
        return None
    finally:
        for handler in logger.handlers:
            handler.close()


_GIT_STATUS_TIMEOUT_SECONDS = 5


def _git_status_of(paths: List[str]) -> List[str]:
    """回傳 paths 中有未提交修改（含未追蹤）的路徑；git 無法判定時拋出 OSError 或逾時。

    --untracked-files=all：未追蹤目錄內的宣告檔以檔名列出，且不受使用者的
    status.showUntrackedFiles=no 影響。
    """
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", "status", "--porcelain",
         "--untracked-files=all", "--", *paths],
        cwd=get_project_root(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_GIT_STATUS_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git 結束碼 {result.returncode}")
    return [line[3:] for line in result.stdout.splitlines()]


def _warn_uncommitted_write_files(ticket: Dict[str, Any], ticket_id: str) -> None:
    """結案前列出仍有未提交修改的寫入宣告檔；只警告，不影響結束碼與票的寫入。"""
    paths = write_files(ticket)
    if not paths:
        return

    count = "unknown"
    try:
        dirty = _git_status_of(paths)
    except (OSError, subprocess.TimeoutExpired) as exc:
        reason = (
            f"git status 逾時（{_GIT_STATUS_TIMEOUT_SECONDS} 秒）"
            if isinstance(exc, subprocess.TimeoutExpired)
            else " ".join(str(exc).split())
        )
        sys.stderr.write(f"[警告] 無法檢查宣告檔的提交狀態：{reason}\n")
    else:
        count = str(len(dirty))
        if dirty:
            sys.stderr.write(
                "[警告] 寫入宣告檔仍有未提交的修改，結案後不會自動提交：\n"
                + "".join(f"  {path}\n" for path in dirty)
                + "可能是本票的產出，也可能是他人的修改。"
                f"屬本票時請以 ticket track commit {ticket_id} 提交。\n"
            )

    # 不帶「 command=」欄：與 _log_gate_verdict 的判定行區分
    logger = _open_gate_logger()
    try:
        logger.info("ticket=%s uncommitted_write_files=%s", ticket_id, count)
    finally:
        for handler in logger.handlers:
            handler.close()


def _find_unfilled_sections(
    ticket_type: str, body: str
) -> Tuple[List[str], Optional[str]]:
    """回傳 (未填的必填章節, 缺自檢子章節時的標籤)。"""
    _, typed_unfilled = validate_execution_log_by_type(ticket_type, body)
    # Layer 1 自檢子章節（`### 自檢結果`）warning 升 gate。
    # IMP/ANA 缺該子章節時併入同一阻擋輸出；DOC 沿用免填規則（函式內
    # 已對非 IMP/ANA type 直接放行，見 validate_self_check_subsection）。
    self_check_passed, self_check_label = validate_self_check_subsection(
        ticket_type, body
    )
    return list(typed_unfilled), None if self_check_passed else self_check_label


def _print_unfilled_sections(
    ticket_id: str,
    ticket_type: str,
    typed_unfilled: List[str],
    self_check_label: Optional[str],
) -> None:
    """印出必填章節缺項與修法命令。"""
    unfilled_sections = list(typed_unfilled)
    if self_check_label:
        unfilled_sections.append(self_check_label)
    print()
    print(f"[Error] {ticket_id} body 未依 {ticket_type} schema 填寫必填章節")
    print()
    print("   未填寫的必填章節：")
    for section in unfilled_sections:
        note = get_schema_note(ticket_type, section)
        suffix = f"（{note}）" if note else ""
        print(f"   - {section}{suffix}")
    print()
    print("   依 .claude/pm-rules/ticket-body-schema.md，此 type 以下章節為必填且須替換佔位符：")
    for section in typed_unfilled:
        print(f'   ticket track append-log {ticket_id} "內容" --section "{section}"')
    if self_check_label:
        print(f'   ticket track append-log {ticket_id} "內容" --section "Solution"')
        print(
            "     # 於 Solution 內新增 ### 自檢結果 子章節"
            "（依 .claude/references/agent-self-check-template.md）"
        )
        print(
            "     # 標題須為 ### 自檢結果，後接空白、括號或「與」"
            "（### 自檢結果摘要 不合格）"
        )
    print()
    print("   逃生閥：--skip-body-check（需附理由於 Completion Info）")


def _advance_tdd_phase_on_complete(ticket: Dict[str, Any]) -> None:
    """complete 時 tdd_phase 推進為 tdd_stage 最後一項（manual 來源或 tdd_stage 為空不動）。"""
    stages = ticket.get("tdd_stage")
    if not stages or ticket.get("tdd_phase_source") == TDD_PHASE_SOURCE_MANUAL:
        return
    if ticket.get("tdd_phase") == stages[-1]:
        return
    ticket["tdd_phase"] = stages[-1]
    ticket["tdd_phase_source"] = TDD_PHASE_SOURCE_AUTO


def _check_ticket_branch_merged(ticket_id: str) -> Tuple[str, str]:
    """查詢 feat/<ticket_id> 是否已合入 main。

    Returns:
        (狀態, 說明)：狀態為 no_branch／merged／unmerged／unknown；
        只有 unknown 帶說明（git 的錯誤文字）。
    """
    branch = f"feat/{ticket_id}"

    def run_git(*args: str) -> "subprocess.CompletedProcess[str]":
        return subprocess.run(
            ["git", *args],
            cwd=get_project_root(),
            capture_output=True,
            text=True,
            timeout=5,
        )

    try:
        result = run_git("rev-parse", "-q", "--verify", f"refs/heads/{branch}")
        if result.returncode == 1:
            return "no_branch", ""
        if result.returncode == 0:
            result = run_git("merge-base", "--is-ancestor", branch, "main")
            if result.returncode in (0, 1):
                return ("merged" if result.returncode == 0 else "unmerged"), ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "unknown", str(exc)
    return "unknown", result.stderr.strip() or f"git 結束碼 {result.returncode}"


def _is_branch_unmerged(ticket_id: str) -> bool:
    """feat/<ticket_id> 未合入 main 時為 True；查不出來時警告並回 False。"""
    state, detail = _check_ticket_branch_merged(ticket_id)
    if state == "unknown":
        sys.stderr.write(
            f"[警告] 無法確認 feat/{ticket_id} 是否已合入 main：{detail}；略過分支合入檢查\n"
        )
    return state == "unmerged"


def _check_unmerged_branch(
    ticket_id: str, unmerged_ok: Optional[str]
) -> Tuple[bool, str]:
    """回傳 (是否阻擋, 已採用的旁路理由)；阻擋時印出說明。"""
    if not _is_branch_unmerged(ticket_id):
        return False, ""

    reason = (unmerged_ok or "").strip()
    if reason:
        return False, reason
    sys.stderr.write(
        f"[阻擋] Ticket {ticket_id} 的分支 feat/{ticket_id} 尚未合入 main，不能完成。\n"
        "請由 PM 合併並驗證後，在主 checkout 執行 complete。\n"
        "確定要在合入前完成時，加上 --unmerged-ok <理由>（會記入 hook-logs）。\n"
    )
    return True, ""


def _record_unmerged_bypass(ticket_id: str, status: str, reason: str) -> None:
    """全部檢查通過後記錄 --unmerged-ok 旁路。"""
    try:
        write_force_usage_log(
            ticket_id, "complete", status, reason=f"unmerged-ok: {reason}"
        )
    except OSError as exc:
        sys.stderr.write(f"[Warning] force-log 寫入失敗（不阻斷主流程）：{exc}\n")
    print(f"[提示] 已以 --unmerged-ok 略過分支合入檢查：{reason}")


def _check_acceptance_requirement(ticket: Dict[str, Any], ticket_id: str) -> bool:
    """驗收條件未全勾時列出並回 True。"""
    passed, incomplete_items = validate_acceptance_criteria(
        ticket_id, ticket.get("acceptance")
    )
    if passed:
        return False
    print(f"[Error] {ticket_id} 有未完成的驗收條件")
    print()
    print("   未完成項:")
    for item in incomplete_items:
        print(f"   {item}")
    print()
    print("   請完成所有驗收條件後再執行 complete")
    print(f"   ticket track set-acceptance {ticket_id} --check <編號>")
    return True


def _check_body_requirement(
    ticket: Dict[str, Any], ticket_id: str, skip_body_check: bool
) -> bool:
    """必填章節或自檢缺漏時列出並回 True；--skip-body-check 只提醒。

    對照 .claude/pm-rules/ticket-body-schema.md 各 type 必填章節；含佔位符則阻擋。
    """
    body = ticket.get("_body", "")
    ticket_type = ticket.get("type", "")
    if not body:
        return False
    if not skip_body_check:
        typed_unfilled, self_check_label = _find_unfilled_sections(ticket_type, body)
        if not typed_unfilled and not self_check_label:
            return False
        _print_unfilled_sections(ticket_id, ticket_type, typed_unfilled, self_check_label)
        return True

    # 逃生閥啟用：仍執行舊 soft check 作為可見提醒
    log_filled, unfilled_sections = validate_execution_log(ticket_id, body)
    self_check_passed, self_check_label = validate_self_check_subsection(
        ticket_type, body
    )
    if not log_filled or not self_check_passed:
        print()
        print(format_warning(WarningMessages.EXECUTION_LOG_NOT_FILLED))
        for section in unfilled_sections:
            print(f"   - {section}")
        if not self_check_passed:
            print(f"   - {self_check_label}")
        print()
        print("   --skip-body-check 已啟用，強制完成；請於 Completion Info 記錄理由")
        print()
    return False


def _check_completion_requirements(
    ticket: Dict[str, Any],
    ticket_id: str,
    version: str,
    unmerged_ok: Optional[str],
    skip_body_check: bool,
    force: bool,
) -> Tuple[List[str], str, bool]:
    """依序執行單張 complete 的全部阻擋檢查，逐項印出、不提前返回。

    --force 只略過 children（狀態檢查在呼叫端）；--skip-body-check 只略過章節類。

    Returns:
        (未滿足的來源清單, 已採用的 --unmerged-ok 理由, 收集器是否執行)
    """
    unmet: List[str] = []

    branch_blocked, bypass_reason = _check_unmerged_branch(ticket_id, unmerged_ok)
    if branch_blocked:
        unmet.append("unmerged_branch")
    if _check_acceptance_requirement(ticket, ticket_id):
        unmet.append("acceptance")
    if _check_body_requirement(ticket, ticket_id, skip_body_check):
        unmet.append("body_sections")
    if not force:
        _print_runtime_review_warnings(ticket)
    if _handle_pending_children_block(ticket, version, force) is not None:
        unmet.append("children")
    blockers = _collect_gate_blockers(ticket, ticket_id, version)
    for source, message in blockers or []:
        print()
        print(f"[Error] [{source}] {message}")
        unmet.append(source)

    return unmet, bypass_reason, blockers is not None


# ============================================================================
# TicketLifecycle 物件層 - 封裝生命週期操作
# ============================================================================

class TicketLifecycle:
    """
    Ticket 生命週期管理物件層

    封裝 claim、complete、release 的核心邏輯，提高可測試性和程式碼組織。
    version 成為實例變數，減少函式參數傳遞冗餘。
    """

    def __init__(self, version: str) -> None:
        """
        初始化生命週期物件

        Args:
            version: Ticket 所屬版本，例如 "0.31.0"
        """
        self.version = version

    def claim(
        self,
        ticket_id: str,
        as_agent: Optional[str] = None,
        acknowledge: Optional[str] = None,
    ) -> int:
        """
        認領 Ticket - 將狀態從 pending 變更為 in_progress

        執行步驟：
        1. 載入 Ticket 並驗證存在
        2. 驗證狀態（是否可認領）
        3. 若有 tdd_phase，驗證前置 Phase 條件
        4. 若前置條件未滿足，顯示警告但允許使用者決定是否繼續
        5. 更新 Ticket 狀態（含 as_agent 申報時寫入 who.current）
        6. 顯示認領檢查清單

        Args:
            ticket_id: Ticket ID，例如 "<ticket-id>"
            as_agent: 認領時申報的執行身份。非空時寫入 who.current，
                使後續 ``complete --as <self>`` 對稱通過 identity-guard，無需
                set-who 繞過。None / 空字串時維持現行為（不碰 who.current，
                向後相容）。

        Returns:
            0 表示成功，非 0 表示失敗
        """
        # file_lock 包圍 load → modify → save，消除 logical race
        # （同類型 pattern 重現實驗 lost rate 55.6%~71.9%）。
        # Lock target 用 get_ticket_path 計算路徑（不依賴 load 後的 _path）。
        lock_target = Path(get_ticket_path(self.version, ticket_id))
        with file_lock(lock_target):
            ticket, error = load_and_validate_ticket(self.version, ticket_id)
            if error:
                return 1

            status = ticket.get("status", STATUS_PENDING)

            # 驗證是否可認領
            can_claim, error_msg = validate_claimable_status(ticket_id, status)
            if not can_claim:
                if status != STATUS_IN_PROGRESS:
                    print(f"[Warning] {error_msg}")
                    return 1
                if _take_over_by_dispatch(ticket, as_agent):
                    save_ticket(ticket, resolve_ticket_path(ticket, self.version, ticket_id))
                    print(f"[OK] {ticket_id} 已由 {as_agent.strip()} 接手（派發紀錄指名）")
                    return 0
                print(f"[Warning] {error_msg}")
                print("   需由 PM 以 ticket track dispatch <id> --as <代理人> 指名，或執行 set-who")
                return 1

            # 目錄級寫入宣告：與 dispatch 同一判定。函式內匯入避免模組載入環
            from ticket_system.commands.track_dispatch import (
                _directory_declaration_block_message,
            )

            block_message = _directory_declaration_block_message(
                ticket, ticket_id, self.version, action="拒絕認領"
            )
            if block_message:
                print(block_message)
                return 1

            # 檢查 Phase 前置條件（若 Ticket 有 tdd_phase 欄位）
            tdd_phase = ticket.get("tdd_phase", "")
            if tdd_phase:
                # 正規化 Phase 名稱
                normalized_phase = _normalize_phase_name(tdd_phase)

                # 取得同任務鏈中已完成的 Phase
                completed_phases = _get_completed_phases_in_chain(ticket, self.version)

                # 驗證前置條件
                validation_result = validate_phase_prerequisite(
                    normalized_phase,
                    completed_phases
                )

                # 若前置條件未滿足，顯示警告
                if not validation_result.valid:
                    _print_phase_prerequisite_warning(
                        ticket_id,
                        normalized_phase,
                        validation_result.missing_prerequisites,
                        self.version,
                    )

            # 更新 Ticket 狀態
            ticket["status"] = STATUS_IN_PROGRESS
            ticket["assigned"] = True
            ticket["started_at"] = datetime.now().isoformat(timespec="seconds")

            # 申報執行身份時寫入 who.current（與 complete --as 對稱）
            _apply_claim_identity(ticket, as_agent)

            # --acknowledge：兄弟結構警告的顯式確認，理由追加到票面（不改 claim 語意）
            if acknowledge and acknowledge.strip():
                ticket["_body"] = (
                    (ticket.get("_body") or "").rstrip("\n")
                    + f"\n\n[claim acknowledge] {acknowledge.strip()}\n"
                )

            # 依 registry agent -> tdd_phases 對應自動推進 tdd_phase
            _apply_auto_tdd_phase(ticket, as_agent)

            ticket_path = resolve_ticket_path(ticket, self.version, ticket_id)
            save_ticket(ticket, ticket_path)

        print(format_info(InfoMessages.TICKET_CLAIMED, ticket_id=ticket_id))
        print(f"   開始時間: {ticket['started_at']}")

        # 顯示認領檢查清單
        _print_claim_checklist(ticket)

        return 0

    def claim_with_verification(
        self,
        ticket_id: str,
        auto_yes: bool = False,
        as_agent: Optional[str] = None,
        acknowledge: Optional[str] = None,
    ) -> int:
        """整合 AC 自動驗證的 claim 主流程入口（PROP-010 方案 2）。

        決策樹：

        - ``collect_ac_verifications`` 拋 ``ValueError`` → 降級直接 claim。
        - Ticket 無 AC（S1） → 直接 claim。
        - ``run_all_verifications`` 拋 ``KeyboardInterrupt`` → return 130。
        - ``summary.status == 'none_verifiable'``（S2） → 顯示摘要後 claim。
        - ``summary.status == 'all_passed'``（S4） → stderr 拒絕訊息 + return 1。
        - ``summary.status == 'has_failures'``（S3） → render + prompt。
          y → claim；n → return 1。

        已移除 ``skip_verify`` 參數（兩輪觀察期
        累計 24hr / 75 commits / 5 ticket cycles 驗證：外部依賴 = 0、
        runtime deprecation 觸發 = 0）。如需單獨執行驗證（不 claim）請改用
        ``ticket track verify <id>`` 子命令；如需跳過驗證直接 claim，
        不傳 ``--verify`` 旗標即為預設行為。

        Args:
            ticket_id: Ticket ID。
            auto_yes: ``--yes`` flag，非互動模式自動選 y。

        Returns:
            0 / 1 / 130 exit code。
        """
        ack_kw = {"acknowledge": acknowledge} if acknowledge else {}
        # 非 tty 且無 --yes：fail-closed 拒絕 claim（§B.4）
        if not sys.stdin.isatty() and not auto_yes:
            print(
                "[AC verification] 非互動環境且未指定 --yes，"
                "已取消；請顯式傳 --yes 表明意圖",
                file=sys.stderr,
            )
            return 1

        # 嘗試解析 AC 與模板配對
        try:
            pairs = collect_ac_verifications(ticket_id)
        except ValueError as err:
            print(
                f"[Warning] AC 解析失敗：{err}；降級為直接 claim",
                file=sys.stderr,
            )
            return self.claim(ticket_id, as_agent=as_agent, **ack_kw)

        # S1：無 AC
        if not pairs:
            return self.claim(ticket_id, as_agent=as_agent, **ack_kw)

        # 執行驗證
        cwd = resolve_project_cwd()
        try:
            results = run_all_verifications(pairs, cwd)
        except KeyboardInterrupt:
            print(
                "[AC verification] 中斷：未更新 Ticket 狀態",
                file=sys.stderr,
            )
            return 130

        summary = summarize_results(results)

        # S2：全部不可驗證
        if summary.status == "none_verifiable":
            print(
                f"[AC verification] Ticket {ticket_id}：{summary.total} 項 AC "
                f"皆無法自動驗證（跳過驗證，直接 claim）"
            )
            return self.claim(ticket_id, as_agent=as_agent, **ack_kw)

        # S4：全部可驗證 AC 已達成 → 拒絕 claim
        if summary.status == "all_passed":
            print(
                f"[AC verification] Ticket {ticket_id}：{summary.passed} 項可驗證 "
                f"AC 皆已達成",
                file=sys.stderr,
            )
            print(
                f"建議改用 `ticket track complete {ticket_id}`，"
                "或檢討 Ticket 是否需拆分",
                file=sys.stderr,
            )
            return 1

        # S3：has_failures → 顯示結果 + prompt
        rendered = render_results(summary, results, ticket_id)
        if rendered:
            print(rendered)
        decision = prompt_user_decision(summary, auto_yes)
        if decision == "y":
            return self.claim(ticket_id, as_agent=as_agent, **ack_kw)
        return 1

    def verify_only(self, ticket_id: str) -> int:
        """執行 AC verification 但不 claim（與 claim 解耦）。

        提供 ``ticket track verify <id>`` 子命令的後端實作。語意為「我只想
        看 AC 驗證結果，不變更 ticket 狀態」，補足 claim 預設
        不驗證所造成的查詢缺口（PM 想巡檢 AC 漂移卻不想 claim）。

        Args:
            ticket_id: Ticket ID。

        Returns:
            0: 驗證流程正常完成（不論 pass/fail，視為查詢成功）。
            1: 無法解析 AC / 執行失敗。
            130: 用戶以 Ctrl-C 中斷。
        """
        try:
            pairs = collect_ac_verifications(ticket_id)
        except ValueError as err:
            print(
                f"[AC verification] AC 解析失敗：{err}",
                file=sys.stderr,
            )
            return 1

        if not pairs:
            print(
                f"[AC verification] Ticket {ticket_id}：無 AC，跳過驗證"
            )
            return 0

        cwd = resolve_project_cwd()
        try:
            results = run_all_verifications(pairs, cwd)
        except KeyboardInterrupt:
            print(
                "[AC verification] 中斷：未變更 Ticket 狀態",
                file=sys.stderr,
            )
            return 130

        summary = summarize_results(results)
        rendered = render_results(summary, results, ticket_id)
        if rendered:
            print(rendered)
        else:
            print(
                f"[AC verification] Ticket {ticket_id}："
                f"{summary.total} 項 AC，{summary.passed} 通過，"
                f"{summary.failed} 失敗"
            )
        return 0

    def complete(
        self,
        ticket_id: str,
        yes_spawned: bool = False,
        skip_body_check: bool = False,
        force: bool = False,
        no_stage: bool = False,
        as_agent: Optional[str] = None,
        unmerged_ok: Optional[str] = None,
    ) -> int:
        """
        完成 Ticket - 使用「先查後做」驗證流程

        驗證步驟：
        1. 載入 Ticket
        2. 檢查狀態（已完成 → 友好訊息；未認領/被阻塞 → 阻止）
        3. 全部阻擋檢查（分支合入、驗收、章節與自檢、children、completion_blockers），
           逐項列出；任一未滿足回傳 1 且票不變
        3.6. ANA spawned 非 terminal blocking confirmation
        4. 執行完成操作

        Args:
            ticket_id: Ticket ID，例如 "<ticket-id>"
            yes_spawned: 非互動環境下旁路 ANA spawned 非 terminal 的 confirmation
            as_agent: --as 申報的身份；為 PM 時自動把 who.current 交接給 PM
            unmerged_ok: feat/<id> 未合入 main 時仍要完成的理由；空白視為未帶

        Returns:
            0 表示成功，2 表示 spawned 阻擋/取消，其他非 0 表示失敗
        """
        # file_lock 包圍 load → 驗證 → modify → save 全段，消除 logical race。
        # 互動 prompt（_handle_ana_spawned_confirmation）持鎖屬可接受設計（complete
        # 本身互斥；非互動環境鎖持有 < 1 秒）。Cascade 在 save 後（鎖外）執行，
        # 操作 children 不同檔，無巢狀風險。
        lock_target = Path(get_ticket_path(self.version, ticket_id))
        with file_lock(lock_target):
            # Step 1：載入 Ticket
            ticket, error = load_and_validate_ticket(self.version, ticket_id)
            if error:
                return 1

            # Step 2：驗證狀態
            status = ticket.get("status", STATUS_PENDING)
            completed_at = ticket.get("completed_at")

            can_complete, status_msg, is_already_complete = validate_completable_status(
                ticket_id,
                status,
                completed_at
            )

            # 若已完成，顯示友好訊息並返回 0
            if is_already_complete:
                print(format_info(status_msg))
                # 前次結案若在收尾前中斷，派發紀錄會留下；只清紀錄，不動 worktree
                _clear_dispatch_for_completed_ticket(ticket_id)
                return 0

            # body-op precondition（status 必須 in_progress；force 旁路與既有 children-force 共用旗標）
            ok, error_msg = require_in_progress(
                ticket,
                ticket_id,
                "complete",
                allow_completed=False,  # already_complete 已 short-circuit
                force=force,
            )
            if not ok:
                sys.stderr.write(error_msg + "\n")
                return 2

            # 若不可完成，阻止操作
            if not can_complete:
                print(f"[Error] {status_msg}")
                return 1

            # Step 3：全部阻擋檢查先收集再判定，一次列出全部未滿足項
            unmet, bypass_reason, collector_ran = _check_completion_requirements(
                ticket, ticket_id, self.version, unmerged_ok, skip_body_check, force
            )
            _log_gate_verdict(
                "complete",
                ticket_id,
                unmet,
                collector_ran=collector_ran,
                bypass_flags=_used_bypass_flags(unmerged_ok, force, skip_body_check),
            )
            if unmet:
                print()
                print(
                    f"[阻擋] {ticket_id} 有 {len(unmet)} 項未滿足，票未變更："
                    + " ".join(f"[{source}]" for source in unmet)
                )
                return 1
            if bypass_reason:
                _record_unmerged_bypass(ticket_id, status, bypass_reason)

            # Step 3.6：ANA spawned 非 terminal blocking confirmation
            spawned_exit = _handle_ana_spawned_confirmation(ticket, self.version, yes_spawned)
            if spawned_exit is not None:
                return spawned_exit

            # Step 4：執行完成操作
            _warn_uncommitted_write_files(ticket, ticket_id)
            _handoff_who_to_pm_on_complete(ticket, as_agent)  # 驗證全部通過後才改 who
            ticket["status"] = STATUS_COMPLETED
            ticket["completed_at"] = datetime.now().isoformat(timespec="seconds")
            _advance_tdd_phase_on_complete(ticket)

            # 同步 completed_at / Executing Agent 寫回 body
            existing_body = ticket.get("_body", "")
            if existing_body:
                who = ticket.get("who") or {}
                history_agent = last_non_pm_executor(who)
                current_agent = who.get("current") if isinstance(who, dict) else ""
                new_body = sync_completion_body_fields(
                    existing_body,
                    ticket["completed_at"],
                    history_agent or current_agent or "",
                    overwrite_agent=bool(history_agent),
                    review_status=_judge_review_status(ticket),
                )
                # Layer 2：complete 寫回 body 前 idempotent dedupe Schema H2
                try:
                    from ticket_system.lib.ticket_builder import dedupe_schema_sections
                    new_body = dedupe_schema_sections(new_body)
                except Exception as exc:
                    import sys as _sys
                    _sys.stderr.write(
                        f"[complete] dedupe_schema_sections skipped: {exc}\n"
                    )
                ticket["_body"] = new_body

            ticket_path = resolve_ticket_path(ticket, self.version, ticket_id)
            save_ticket(ticket, ticket_path)

        print(format_info(InfoMessages.TICKET_COMPLETED, ticket_id=ticket_id))

        # self-verify — 讀回真實 status 附在 stdout（opinionated-default）
        verified_ticket = load_ticket(self.version, ticket_id)
        if verified_ticket:
            v_status = verified_ticket.get("status", "unknown")
            v_completed_at = verified_ticket.get("completed_at", "unknown")
            print(f"[verify] status={v_status}, completed_at={v_completed_at}")

        # 自動追加 worklog 進度行
        ticket_title = ticket.get("title", "")
        worklog_line = append_worklog_progress(
            self.version, ticket_id, ticket_title
        )

        # 驗收提示
        _print_stage_separator("驗收提示")
        print()
        print("Ticket 完成後，請執行驗收流程：")
        print()
        print("  1. 確認所有驗收條件已勾選")
        print("  2. 確認所有建議已處理（無 pending）")
        print("  3. 派發 acceptance-auditor 執行驗收")
        print()
        print("  豁免條件：P0 緊急任務、純文件更新、任務範圍單純")
        print()
        print(
            f"  [Proposals 同步] 若此 Ticket ({ticket_id}) 被 proposals-tracking.yaml 引用，"
        )
        print(
            "  請同步更新對應提案的 checklist 狀態和 verified_by 欄位"
        )

        # 任務鏈後續步驟建議
        # 頂層統一載入 all_tickets，建立 ticket_map 一次後下傳
        # 給 _analyze_next_steps 與 _post_complete_cascade，消除 cascade 內重複 I/O
        all_tickets = list_tickets(self.version)
        ticket_map: Dict[str, Any] = {t.get("id"): t for t in all_tickets}
        analysis = _analyze_next_steps(ticket, all_tickets)
        _print_next_steps(analysis)

        # 父 complete → 子 cascade 解鎖 + 未完成 children 警告
        # 置於 _auto_handoff_if_needed 之前，讓解鎖後的子狀態可影響 handoff 建議
        # 被解鎖且 save 成功的票檔路徑（可跨版本）經 unblocked_paths 帶回，
        # 併入下方 post-completion commit：解鎖寫入屬 complete 的連帶寫入，
        # 留在工作區會被他人提交吸入或被 restore 回 blocked。
        unblocked_paths = run_terminal_side_effects(
            ticket, self.version, ticket_map, clear_dispatch=False
        )

        # 方案 D：IMP complete 後檢查 source ANA 是否可 complete
        _print_source_ana_complete_hint(ticket, self.version)

        # where.files 重疊 pending 票提示：純提示不阻擋，判定交由收尾者
        _print_overlapping_pending_hint(ticket, ticket_map)

        # 自動 handoff：若有後續任務，自動建立 handoff 檔案
        _auto_handoff_if_needed(ticket, analysis, self.version)

        # 自動以隔離索引提交 metadata：範圍為本票 md + worklog index + 本次
        # 被解鎖且 save 成功的票檔（children 與 blockedBy 引用者，可跨版本）。
        # 改用 commit_files_isolated（GIT_INDEX_FILE 隔離
        # + 提交前自檢），不再把 staged 狀態留在共用 index 等人工裸 commit——
        # 留 staged 狀態曾造成同儕誤把過期 index 快照裸 commit 進 HEAD。
        if not no_stage:
            modified_paths: List[str] = []
            try:
                modified_paths.append(str(ticket_path))
            except Exception:
                pass
            # 只有本次確實寫入進度行才提交 worklog，且只提交那一行（行層級，
            # 不整檔 stage）：工作區 worklog 可能含他人未提交的修改。
            worklog_append: Dict[str, AppendSpec] = {}
            if worklog_line:
                try:
                    worklog_append[_build_worklog_path_for_stage(self.version)] = (
                        worklog_append_spec(worklog_line)
                    )
                except Exception as exc:
                    sys.stderr.write(
                        f"[auto-commit] worklog 路徑解析失敗（略過）：{exc}\n"
                    )
            modified_paths.extend(unblocked_paths)
            marker_written: List[bool] = []
            if _auto_commit_completion_files(
                ticket_id, modified_paths, unblocked_paths, worklog_append,
                marker_out=marker_written,
            ):
                # 狀態已寫入 working tree 但未入庫：以專用 exit code 反映，
                # 與 complete 本身失敗（1）區分；WARNING 已由函式輸出。
                # stdout 的 [OK] 已完成 之後補一行，避免被讀成已入庫。
                print(
                    "尚未入庫，已留接手標記" if marker_written == [True] else "尚未入庫"
                )
                finalize_concluded_ticket(ticket_id, committed=False)
                return EXIT_AUTO_COMMIT_FAILED

        finalize_concluded_ticket(ticket_id, committed=not no_stage)
        return 0

    def release(self, ticket_id: str) -> int:
        """
        釋放 Ticket - 將進行中的 Ticket 退回等待態。

        目標狀態依 blockedBy 決定，取代先前一律設為 blocked 的語意缺口。
        - blockedBy 為空（trigger ticket、主動讓出的 ready ticket）→ 退回 pending 休眠態。
        - blockedBy 非空（確實被其他 ticket 擋著）→ 設為 blocked。
        blocked 語意是「被其他 ticket 擋著」；無 blocker 卻設 blocked 會讓 dashboard
        與後續接手者誤判該 ticket 有依賴未解。

        Args:
            ticket_id: Ticket ID，例如 "<ticket-id>"

        Returns:
            0 表示成功，非 0 表示失敗
        """
        # file_lock 包圍 load → modify → save
        lock_target = Path(get_ticket_path(self.version, ticket_id))
        with file_lock(lock_target):
            ticket, error = load_and_validate_ticket(self.version, ticket_id)
            if error:
                return 1

            status = ticket.get("status", STATUS_PENDING)

            # 只有進行中的 Ticket 可以釋放
            if status == STATUS_PENDING:
                print(f"[Warning] {ticket_id} 尚未被接手，無法釋放")
                return 1
            if status == STATUS_COMPLETED:
                print(f"[Warning] {ticket_id} 已完成，無法釋放")
                return 1
            if status == STATUS_BLOCKED:
                print(f"[Warning] {ticket_id} 已被阻塞，無法釋放")
                return 1
            if status == STATUS_CLOSED:
                print(
                    f"[Warning] {ticket_id} 已關閉，無法釋放。"
                    f"closed 的合法出邊只有 pending，且僅能由 `ticket track restore` 觸發"
                )
                return 1

            # 依 blockedBy 是否為空決定目標狀態（沿用同檔 blockedBy 慣例）
            blocked_by = ticket.get("blockedBy") or []
            target_status = STATUS_BLOCKED if blocked_by else STATUS_PENDING

            # 釋放 Ticket
            ticket["status"] = target_status
            ticket["assigned"] = False
            ticket["started_at"] = None

            ticket_path = resolve_ticket_path(ticket, self.version, ticket_id)
            save_ticket(ticket, ticket_path)

        # 狀態顯示名集中於 STATUS_LABELS（禁散落字面）
        status_label = STATUS_LABELS.get(target_status, target_status)
        print(format_info(InfoMessages.TICKET_RELEASED, ticket_id=ticket_id))
        print(f"   狀態: {status_label}")
        return 0

    # resolved_by 依 reason 限定的值域由 .claude/lib/close_resolution.py 定義
    # （close、set-closed-by、version-tracking-consistency-guard-hook 共用）：
    # - superseded_by / duplicate：Ticket ID（須存在）
    # - transferred_to_issue：issue 參照 owner/repo#N
    # - 其餘：none 或 Ticket ID（須存在）
    # requirement_vanished / cancelled_by_user 無後繼票可指名，另要求 reason_note 必填。
    _CLOSE_REASONS_REQUIRE_NOTE: frozenset = frozenset(
        {"requirement_vanished", "cancelled_by_user"}
    )
    _DEFER_SEMANTIC_PATTERN = re.compile(r"延後|移到|後續")

    def _validate_close_resolution(
        self,
        resolved_by: str,
        reason_code: str,
        reason_note: str,
    ) -> Optional[str]:
        """
        驗證 close 的 resolved_by / reason_note 依 reason_code 分歧的合法性。

        - 任一 reason 的 resolved_by 或 reason_note 含延後語意（延後/移到/後續）：一律 reject，
          引導改用 `ticket track migrate`（延後的唯一合法通道是保留 pending 移版本，close 不承載延後語意）
        - resolved_by 值域：委派 check_closed_by（共用值域 + Ticket ID 指向的票須存在）
        - requirement_vanished / cancelled_by_user：reason_note 必填

        Args:
            resolved_by: Ticket ID、none 或 issue 參照（owner/repo#N），依 reason_code 限定
            reason_code: close_reason 枚舉值
            reason_note: 關閉原因補充說明

        Returns:
            Optional[str]: 驗證失敗時回傳錯誤訊息字串；驗證通過回傳 None
        """
        guidance = (
            "        參見：.claude/error-patterns/process-compliance/"
            "PC-MON-002-required-field-without-value-validation.md"
        )

        # 延後語意偵測優先於其他分歧驗證：無論 reason_code 為何，一旦偵測到延後語意即 reject。
        combined_text = f"{resolved_by or ''} {reason_note or ''}"
        if self._DEFER_SEMANTIC_PATTERN.search(combined_text):
            return (
                "[Error] resolved_by / reason_note 含延後語意（延後/移到/後續）。"
                "close 不承載延後語意，延後的唯一合法通道是 `ticket track migrate`"
                "（保留 pending 移版本）\n"
                f"        resolved_by={resolved_by!r} reason_note={reason_note!r}\n"
                f"{guidance}"
            )

        domain_error = check_closed_by(reason_code, resolved_by, load_ticket)
        if domain_error:
            return f"{domain_error}\n{guidance}"

        if reason_code in self._CLOSE_REASONS_REQUIRE_NOTE and not reason_note:
            return (
                f"[Error] --reason {reason_code} 要求 --reason-note 必填"
                f"（--resolved-by 可為 'none'，但須說明理由）\n"
                f"        收到：resolved_by={resolved_by!r} reason_note={reason_note!r}\n"
                f"{guidance}"
            )

        return None

    def close(
        self,
        ticket_id: str,
        resolved_by: str,
        reason_code: str,
        reason_note: str = "",
        retrospective: bool = False,
        unblocked_paths: Optional[List[str]] = None,
    ) -> int:
        """
        關閉 Ticket - 問題已在其他 Ticket 一併解決，無需獨立處理

        與 complete 的區別：
        - complete：自己做完（需 who + acceptance 全勾）
        - close：被其他 Ticket 解決（需 resolved_by）

        / PC-090：reason_code 必填且須為 CLOSE_REASONS 枚舉之一。
        retrospective=True 時允許填 'unknown'（C4 回顧式 close 補填場景）。

        Args:
            ticket_id: 要關閉的 Ticket ID
            resolved_by: Ticket ID、none 或 issue 參照，值域依 reason_code 限定
            reason_code: close_reason 枚舉值（必填，PC-090 C1）
            reason_note: 關閉原因補充說明（選填）
            retrospective: 是否為回顧式 close 補填（允許 unknown）
            unblocked_paths: 選用，被解鎖且存檔成功的票檔路徑會 append 於此

        Returns:
            0 表示成功，非 0 表示失敗
        """
        # Step 0：驗證 reason_code 枚舉（PC-090 C1/C4）
        valid_codes = set(CLOSE_REASONS)
        if retrospective:
            valid_codes = valid_codes | {CLOSE_REASON_RETROSPECTIVE_UNKNOWN}

        if not reason_code or reason_code not in valid_codes:
            sorted_codes = sorted(CLOSE_REASONS)
            print(
                f"[Error] --reason 必填且須為合法枚舉：{sorted_codes}"
                f"（retrospective 模式額外允許 '{CLOSE_REASON_RETROSPECTIVE_UNKNOWN}'）\n"
                f"        收到：{reason_code!r}\n"
                f"        參見：.claude/error-patterns/process-compliance/"
                f"PC-090-deferred-close-anti-pattern.md"
            )
            return 1

        # Step 0.5：驗證 resolved_by / reason_note 依 reason_code 分歧的合法性
        # （正規化規則 / PC-MON-002：必填欄位缺值驗證）
        error_msg = self._validate_close_resolution(
            resolved_by=resolved_by,
            reason_code=reason_code,
            reason_note=reason_note,
        )
        if error_msg:
            sys.stderr.write(error_msg + "\n")
            print(error_msg)
            return 1

        # file_lock 包圍 load → modify → save
        lock_target = Path(get_ticket_path(self.version, ticket_id))
        with file_lock(lock_target):
            # Step 1：載入 Ticket
            ticket, error = load_and_validate_ticket(self.version, ticket_id)
            if error:
                return 1

            # Step 2：驗證狀態
            status = ticket.get("status", STATUS_PENDING)

            if status == STATUS_CLOSED:
                print(format_error(
                    ErrorMessages.CLOSE_ALREADY_CLOSED, ticket_id=ticket_id
                ))
                return 1

            # 以 goal_achieved 關閉等同宣告 IMP 做完，須有 Phase 4 審查證據；
            # 未開工（started_at 空）的票沒有可審查的實作，不查
            if (
                reason_code == "goal_achieved"
                and str(ticket.get("type") or "").upper() == "IMP"
                and ticket.get("started_at")
            ):
                blockers = _collect_gate_blockers(
                    ticket, ticket_id, self.version, sources=("phase4_review",)
                )
                unmet = [source for source, _ in blockers or []]
                _log_gate_verdict(
                    "close", ticket_id, unmet, collector_ran=blockers is not None
                )
                if blockers:
                    message = blockers[0][1].replace("complete 被阻擋", "close 被阻擋")
                    print(f"[Error] [phase4_review] {message}")
                    return 1

            # completed 可轉為 closed（事後發現應為 close 而非 complete）
            if status == STATUS_COMPLETED:
                print(f"[INFO] {ticket_id} 從 completed 轉為 closed")
                ticket.pop("completed_at", None)

            # Step 3：執行關閉操作
            default_note = f"已在 {resolved_by} 一併解決"
            close_note = reason_note if reason_note else default_note

            ticket["status"] = STATUS_CLOSED
            ticket["closed_at"] = datetime.now().isoformat(timespec="seconds")
            ticket["closed_by"] = resolved_by
            ticket["close_reason"] = reason_code
            ticket["close_reason_note"] = close_note
            if retrospective:
                ticket["retrospective"] = True

            ticket_path = resolve_ticket_path(ticket, self.version, ticket_id)
            save_ticket(ticket, ticket_path)

        print(format_info(InfoMessages.TICKET_CLOSED, ticket_id=ticket_id))
        print(f"   解決者: {resolved_by}")
        print(f"   原因代碼: {reason_code}")
        if retrospective:
            print(f"   回顧式補填（retrospective: true）")
        print(f"   補充說明: {close_note}")
        print(f"   關閉時間: {ticket['closed_at']}")

        # 鎖外執行：cascade 只寫其他票檔
        ticket_map = {t.get("id"): t for t in list_tickets(self.version)}
        saved = run_terminal_side_effects(ticket, self.version, ticket_map)
        if unblocked_paths is not None:
            unblocked_paths.extend(saved)
        # 關閉的票分支可能沒有合併，只列出不移除
        _report_remaining_worktree(ticket_id)

        return 0


# ============================================================================
# 生命週期階段提示模組
# ============================================================================

def _print_stage_separator(title: str) -> None:
    """印出階段分隔線"""
    print()
    print(SEPARATOR_PRIMARY)
    print(f"[{title}]")
    print(SEPARATOR_PRIMARY)


def _check_pending_children(
    ticket: Dict[str, Any],
    ticket_map: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    優先級 1：檢查待處理的子 Ticket
    """
    suggestions = []
    children = ticket.get("children", [])
    for child_id in children:
        child = ticket_map.get(child_id)
        if child and child.get("status") == "pending":
            suggestions.append({
                "priority": 1,
                "ticket_id": child_id,
                "title": child.get("title", ""),
                "reason": "子 Ticket 現在可以開始",
                "status_change": "pending → 可認領",
            })
    return suggestions


def _check_unblocked_tickets(
    ticket_id: str,
    all_tickets: List[Dict[str, Any]],
    ticket_map: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    優先級 2：檢查被解除阻塞的 Ticket
    """
    suggestions = []
    for t in all_tickets:
        blocked_by = t.get("blockedBy", [])
        if ticket_id in blocked_by and t.get("status") in ["pending", "blocked"]:
            # 僅 completed 視為解除（保留原行為，不含 closed）
            if is_fully_unblocked(t, ticket_map, include_closed_as_resolved=False):
                suggestions.append({
                    "priority": 2,
                    "ticket_id": t.get("id"),
                    "title": t.get("title", ""),
                    "reason": f"阻塞已解除（blockedBy {ticket_id} 已完成）",
                    "status_change": f"{t.get('status')} → 可認領",
                })
    return suggestions


def _check_siblings(
    ticket: Dict[str, Any],
    ticket_map: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    優先級 3：檢查同層兄弟 Ticket
    """
    suggestions = []
    ticket_id = ticket.get("id", "")
    chain_info = ticket.get("chain", {})
    parent_id = chain_info.get("parent")

    if not parent_id:
        return suggestions

    parent = ticket_map.get(parent_id)
    if not parent:
        return suggestions

    siblings = parent.get("children", [])
    for sibling_id in siblings:
        if sibling_id != ticket_id:
            sibling = ticket_map.get(sibling_id)
            if sibling and sibling.get("status") == "pending":
                suggestions.append({
                    "priority": 3,
                    "ticket_id": sibling_id,
                    "title": sibling.get("title", ""),
                    "reason": "同層兄弟 Ticket 待處理",
                    "status_change": "pending",
                })
    return suggestions


_WORK_SELECTION_RULE = ".claude/pm-rules/work-selection-priority.md"


def _rank_same_wave(
    ticket_id: str,
    candidate_ids: List[str],
    ticket_map: Dict[str, Any],
) -> List[str]:
    """經共用模組排序同 Wave 候選票（與 acceptance-gate hook 同一份判準）。"""
    order = load_claude_lib("work_selection_order")
    if order is None:
        raise RuntimeError("找不到 .claude/lib/work_selection_order.py")

    def resolve(blocker_id: str) -> Optional[Dict[str, Any]]:
        version = extract_version_from_ticket_id(blocker_id)
        return load_ticket(version, blocker_id) if version else None

    return order.order_candidates(
        candidate_ids, ticket_map, resolve=resolve, treat_done=[ticket_id]
    )


def _log_ranking_failure(exc: Exception) -> None:
    """排序失敗只略過同 Wave 建議（fail-open），寫 stderr 與 hook-logs。"""
    message = f"選票排序失敗，略過同 Wave 建議: {exc}"
    sys.stderr.write(f"[ticket complete] {message}\n")
    try:
        hook_logging = load_claude_lib("hook_logging")
        if hook_logging is not None:
            hook_logging.setup_hook_logging("work-selection-order").warning(message)
    except Exception as log_exc:
        # 例外不得穿出：此時票已存為 completed，後續解鎖與 auto-commit 仍須執行
        sys.stderr.write(f"[ticket complete] 排序失敗日誌寫入失敗: {log_exc}\n")


def _check_same_wave(
    ticket: Dict[str, Any],
    all_tickets: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """
    優先級 4：同 Wave 的 pending Ticket，依選票判準取第一張

    Returns:
        (建議清單, 無可建議時的說明)
    """
    ticket_id = ticket.get("id", "")
    current_wave = ticket.get("wave")

    if not current_wave:
        return [], None

    ticket_map = {t.get("id"): t for t in all_tickets}
    pending_ids = [
        t.get("id") for t in all_tickets
        if t.get("wave") == current_wave
        and t.get("status") == "pending"
        and t.get("id") != ticket_id
    ]
    if not pending_ids:
        return [], None

    try:
        ranked = _rank_same_wave(ticket_id, pending_ids, ticket_map)
    except Exception as exc:
        _log_ranking_failure(exc)
        return [], None

    total = len(pending_ids)
    if not ranked:
        return [], f"同 Wave 還有 {total} 個待處理，都還有未完成前置，不建議票號"

    next_ticket = ticket_map[ranked[0]]
    return [{
        "priority": 4,
        "ticket_id": ranked[0],
        "title": next_ticket.get("title", ""),
        "reason": f"同 Wave 還有 {total} 個待處理，依 {_WORK_SELECTION_RULE} 排序第一張",
        "status_change": "pending",
        "same_wave": True,
    }], None


def _calc_chain_progress(
    ticket: Dict[str, Any],
    all_tickets: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    優先級 5：計算任務鏈進度
    """
    ticket_id = ticket.get("id", "")
    chain_info = ticket.get("chain", {})
    root_id = chain_info.get("root", ticket_id)

    # 嘗試從 chain.root 取得鏈票
    chain_tickets = [t for t in all_tickets if t.get("chain", {}).get("root") == root_id]
    # 備用方案：使用 parent_id 關係
    if not chain_tickets:
        chain_tickets = [t for t in all_tickets if t.get("id") == root_id or t.get("parent_id") == root_id]

    completed_count = sum(1 for t in chain_tickets if t.get("status") in TERMINAL_STATUSES)
    total_count = len(chain_tickets)

    return {
        "completed": completed_count,
        "total": total_count,
        "root_id": root_id,
    }


def _analyze_next_steps(ticket: Dict[str, Any], all_tickets: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    分析任務鏈後續步驟

    優先級：
    1. 有子 Ticket 可開始
    2. 有被解除阻塞的 Ticket
    3. 有同層兄弟 Ticket
    4. 同 Wave 有其他 pending
    5. 任務鏈全部完成
    """
    ticket_id = ticket.get("id", "")

    result = {
        "completed_id": ticket_id,
        "completed_title": ticket.get("title", ""),
        "suggestions": [],
        "chain_progress": {"completed": 0, "total": 0},
        "chain_complete": False,
    }

    # 建立 ticket_id -> ticket 的映射
    ticket_map = {t.get("id"): t for t in all_tickets}

    # 優先級 1：檢查子 Ticket
    suggestions = _check_pending_children(ticket, ticket_map)
    result["suggestions"].extend(suggestions)

    # 優先級 2：檢查被解除阻塞的 Ticket
    suggestions = _check_unblocked_tickets(ticket_id, all_tickets, ticket_map)
    result["suggestions"].extend(suggestions)

    # 優先級 3：檢查兄弟 Ticket
    suggestions = _check_siblings(ticket, ticket_map)
    result["suggestions"].extend(suggestions)

    # 優先級 4：檢查同 Wave 的其他 pending Ticket
    suggestions, result["same_wave_note"] = _check_same_wave(ticket, all_tickets)
    result["suggestions"].extend(suggestions)

    # 優先級 5：計算任務鏈進度
    progress = _calc_chain_progress(ticket, all_tickets)
    result["chain_progress"] = progress

    # 檢查任務鏈是否全部完成
    if progress["completed"] == progress["total"] and progress["total"] > 0:
        result["chain_complete"] = True

    # 按優先級排序建議
    result["suggestions"].sort(key=lambda x: x["priority"])

    return result


def _merge_same_wave(suggestions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """鏈關係建議取前 3 個，再加同 Wave 項；同一張票併為一項。"""
    shown = [s for s in suggestions if not s.get("same_wave")][:3]
    for same_wave in (s for s in suggestions if s.get("same_wave")):
        for index, item in enumerate(shown):
            if item["ticket_id"] == same_wave["ticket_id"]:
                shown[index] = {**item, "reason": f"{item['reason']}；{same_wave['reason']}"}
                break
        else:
            shown.append(same_wave)
    return shown


def _print_next_steps(analysis: Dict[str, Any]) -> None:
    """印出任務鏈後續步驟建議"""
    _print_stage_separator("任務鏈後續步驟建議")
    print()

    # 已完成的 Ticket
    print(f"已完成: {analysis['completed_id']}")
    if analysis['completed_title']:
        print(f"        [{analysis['completed_title']}]")
    print()

    # 任務鏈進度
    progress = analysis["chain_progress"]
    if progress["total"] > 0:
        print(f"任務鏈進度: {progress['completed']}/{progress['total']} completed")
        print(f"   Root: {progress.get('root_id', 'N/A')}")
        print()

    suggestions = analysis["suggestions"]
    note = analysis.get("same_wave_note")

    # 任務鏈全部完成（仍可能有同 Wave 等建議，不提早返回）
    if analysis["chain_complete"]:
        print("任務鏈全部完成!")
        print()
        if not suggestions and not note:
            return

    # 建議：鏈關係最多 3 個，同 Wave 項不受此上限截斷
    shown = _merge_same_wave(suggestions)
    if shown:
        print("建議下一步:")
        for i, s in enumerate(shown, 1):
            print(f"   {i}. {s['ticket_id']}")
            print(f"      [{s['title']}]")
            print(f"      原因: {s['reason']}")
            print(f"      狀態: {s['status_change']}")
            print()
    elif not note:
        print("無建議的下一步 Ticket")
        print("   可能原因：同 Wave 無待處理 Ticket，或需要開始新 Wave")
        print()
    if note:
        print(note)
        print()


def _print_hook_closing_prerequisites(ticket: Dict[str, Any]) -> None:
    """IMP hook 票認領時列結案前提（checker 只適用 IMP；措辭對齊派發範本〈結案前提清單〉）。"""
    if ticket.get("type") != "IMP":
        return
    from ticket_system.commands.track_dispatch import _touches_hook_protection_scope

    if not _touches_hook_protection_scope(ticket):
        return
    print("hook 票結案前提（缺項 complete 被阻擋）:")
    print("  - 產生路徑盤點表：寫在 how.strategy（閘門不讀 Solution），格式見 ticket-body-schema「防護類 ticket」節")
    print("  - hook-logs 引文：Test Results 貼 hook-logs/ 實地觸發日誌行，或 `ticket track hook-liveness` 輸出")
    print("  - fail-open / fail-closed：標明其一並附「觸發條件：...」")
    print()


def _print_claim_checklist(ticket: Dict[str, Any]) -> None:
    """印出認領時的檢查清單"""
    _print_stage_separator("認領檢查清單")
    print()

    # 檢查阻塞依賴
    blocked_by = ticket.get("blockedBy", [])
    if blocked_by:
        print(f"[WARNING] 此 Ticket 有阻塞依賴:")
        for b in blocked_by:
            print(f"   - {b}")
        print("   請確認這些依賴已完成後再開始")
        print()

    # 標準檢查項目
    print("開始前請確認:")
    print(LifecycleMessages.CHECKLIST_DESIGN_DOCS)
    print(LifecycleMessages.CHECKLIST_ACCEPTANCE)
    # Context 驗證
    print(LifecycleMessages.CHECKLIST_TARGET_EXISTS)
    print(LifecycleMessages.CHECKLIST_ASSUMPTIONS_VALID)
    print(LifecycleMessages.CHECKLIST_CROSS_PROJECT)
    print(LifecycleMessages.CHECKLIST_DEV_ENV)

    # 根據 Ticket 類型給出特定提示
    ticket_type = ticket.get("type", "IMP")
    if ticket_type in ["IMP", "ADJ"]:
        print(LifecycleMessages.CHECKLIST_ERROR_PATTERNS)
        print(LifecycleMessages.CHECKLIST_CONTEXT_BUNDLE)

    print(LifecycleMessages.CHECKLIST_SCOPE_VERIFICATION)
    print(LifecycleMessages.CHECKLIST_EXECUTION_LOG)
    print()

    _print_hook_closing_prerequisites(ticket)

    # 2026-11-13：動手前就列出相關 error-pattern，不等到 complete 才比對
    _print_error_pattern_candidates(ticket)

    # 附加簡化 WRAP 三問提示
    _print_claim_wrap_prompt(ticket_type, ticket)


# claim 時 error-pattern 候選的列出上限，與 acceptance-gate 的
# ERROR_PATTERN_CONFLICT_DISPLAY_LIMIT 取同值，兩端看到的前段清單一致
CLAIM_ERROR_PATTERN_CANDIDATE_LIMIT = 10
_CLAIM_EP_LOG_FILENAME = "claim-error-pattern-candidates.log"
_CLAIM_EP_LOGGER_NAME = "ticket.claim.error_pattern_candidates"


def _print_error_pattern_candidates(ticket: Dict[str, Any]) -> None:
    """claim 成功後列出與 where.files 相關的 error-pattern 候選（2026-11-13 新增）。

    比對沿用 complete 閘門（acceptance-gate Step 2.7）的同一函式，排序與豁免
    型別（DOC/ANA/REF）一致；where.files 為空或豁免型別時該函式回傳空清單，
    本函式不輸出任何內容。比對失敗不影響 claim（狀態已在呼叫前落盤）：
    失敗原因寫 stderr 並寫入 hook-logs 日誌後返回。
    """
    logger = _claim_candidate_logger()
    try:
        candidates = _find_error_pattern_candidates(ticket, logger)
    except Exception as e:  # noqa: BLE001 — 任何比對失敗都不可中斷 claim
        message = (
            f"[error-pattern 候選] 比對失敗，略過候選清單（claim 不受影響）："
            f"{type(e).__name__}: {e}"
        )
        sys.stderr.write(message + "\n")
        logger.error(f"{ticket.get('id', '?')} {message}")
        return
    finally:
        for handler in logger.handlers:
            handler.close()

    if not candidates:
        return

    shown = candidates[:CLAIM_ERROR_PATTERN_CANDIDATE_LIMIT]
    print(
        f"[error-pattern 候選] 與 {len(candidates)} 個 error-pattern 相關，"
        f"依相關度列出前 {len(shown)} 個（動手前先讀，complete 時閘門會再比對一次）:"
    )
    for path in shown:
        print(f"   - {path}")
    print()


def _find_error_pattern_candidates(
    ticket: Dict[str, Any], logger: logging.Logger
) -> List[str]:
    """以 acceptance_checkers 的比對函式取得已排序的候選路徑清單。

    比對函式的模組取自本檔所在的 .claude/（與 _resolve_framework_path_checker
    相同的上溯方式），error-patterns 目錄取自專案根目錄。
    """
    claude_dir = Path(__file__).resolve().parents[4]
    for import_root in (claude_dir, claude_dir / "hooks"):
        if str(import_root) not in sys.path:
            sys.path.insert(0, str(import_root))
    from acceptance_checkers.error_pattern_checker import (  # noqa: WPS433
        check_error_pattern_conflicts,
    )
    return check_error_pattern_conflicts(ticket, get_project_root(), logger)


def _hook_logs_root() -> Path:
    """hook-logs 根目錄：優先經 hook_logging.get_hook_log_dir（linked worktree 內為主 repo）。

    載不到 .claude/lib 時改用 get_ticket_state_root()（同為共用狀態根），
    因 ticket CLI 可能在無 .claude/lib 的環境執行。
    """
    mod = load_claude_lib("hook_logging")
    if mod is not None:
        return mod.get_hook_log_dir("")
    return get_ticket_state_root() / ".claude" / "hook-logs"


def _claim_candidate_logger() -> logging.Logger:
    """候選比對的日誌：寫入 .claude/hook-logs/，日誌目錄不可寫時只留 stderr。

    每次呼叫建立未註冊於全域 logging manager 的獨立 logger，handler 由呼叫端
    用畢關閉；不沿用具名 logger，避免 handler 綁在第一次解析到的專案根上。
    """
    logger = logging.Logger(_CLAIM_EP_LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        log_dir = _hook_logs_root()
        log_dir.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = logging.FileHandler(
            log_dir / _CLAIM_EP_LOG_FILENAME, encoding="utf-8", delay=True
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
    except OSError as e:
        sys.stderr.write(f"[error-pattern 候選] 日誌檔無法開啟，改寫 stderr：{e}\n")
        handler = logging.StreamHandler(sys.stderr)
    logger.addHandler(handler)
    return logger


def _has_framework_path(ticket: Dict[str, Any]) -> bool:
    """檢查 ticket where.files 是否任一路徑命中 framework 路徑前綴。

    改用 .claude/lib/framework_paths 為唯一 SSOT，
    移除原 _FRAMEWORK_PATH_PREFIXES inline 清單（避免 SSOT 漂移）。
    改用 is_framework_path_broad（strict + .claude/hooks/）：
    hook 內警告訊息屬規範性產物，編輯時亦應觸發 S 問提示讀 SKILL。
    若 lib 不可用（隔離測試環境）則 fallback 至既有前綴清單以維持向後相容。
    """
    where = ticket.get("where") or {}
    files = where.get("files") or []
    if not isinstance(files, list):
        return False

    is_fw = _resolve_framework_path_checker()
    for path in files:
        if not isinstance(path, str):
            continue
        if is_fw(path):
            return True
    return False


def _resolve_framework_path_checker():
    """取得 framework path 判定函式（lib SSOT 為主，fallback 至 inline 前綴）。

    Lazy import：避免 lifecycle 模組於非 hook 環境（如純 ticket CLI 單元測試）
    強依賴 lib 與 PyYAML。失敗時降級至 inline 前綴比對，保留既有行為。
    """
    try:
        # 將 .claude/ 加入 sys.path（從專案根目錄推導）
        # lifecycle.py: .claude/skills/ticket/ticket_system/commands/lifecycle.py
        # → 上溯 5 層至 .claude/
        claude_dir = Path(__file__).resolve().parents[4]
        if str(claude_dir) not in sys.path:
            sys.path.insert(0, str(claude_dir))
        from lib import framework_paths  # noqa: WPS433
        return framework_paths.is_framework_path_broad
    except Exception:  # noqa: BLE001 — 任何 import 失敗皆 fallback
        return _fallback_is_framework_path


# Fallback 前綴清單（與 .claude/config/framework-paths.yaml 的 framework_paths_broad 對齊）
# 僅在 lib.framework_paths 不可用時使用；正常路徑由 lib SSOT 負責。
# 加入 .claude/hooks/ 對齊 broad 範圍。
_FALLBACK_FRAMEWORK_PREFIXES = (
    ".claude/rules/",
    ".claude/pm-rules/",
    ".claude/references/",
    ".claude/skills/",
    ".claude/methodologies/",
    ".claude/agents/",
    ".claude/error-patterns/",
    ".claude/hooks/",
)


def _fallback_is_framework_path(path: str) -> bool:
    """lib.framework_paths 不可用時的降級判定。"""
    if not isinstance(path, str) or not path:
        return False
    return any(path.startswith(p) for p in _FALLBACK_FRAMEWORK_PREFIXES)


def _print_claim_wrap_prompt(
    ticket_type: str,
    ticket: Optional[Dict[str, Any]] = None,
) -> None:
    """
    印出認領時的簡化 WRAP 三問提示。

    所有 ticket 類型共用三問區段；ANA 類型額外附加完整 /wrap-decision 提示。
    type=IMP 且 where.files 含 framework 路徑時額外附加 S 問（SKILL trigger）。
    來源：ANA 分析結論與 S 問擴增。

    Args:
        ticket_type: Ticket 類型（IMP/ANA/DOC 等），用於條件式輸出與文案格式化
        ticket: 完整 ticket dict（用於 S 問 framework 路徑偵測，向後相容可為 None）
    """
    _print_stage_separator(ClaimWrapMessages.WRAP_SECTION_TITLE)
    print()
    print(ClaimWrapMessages.WRAP_INTRO)
    print()
    print(ClaimWrapMessages.WRAP_WIDEN)
    print()
    print(ClaimWrapMessages.WRAP_ATTAIN_DISTANCE)
    print()
    print(ClaimWrapMessages.WRAP_PREPARE_WRONG)
    print()
    print(ClaimWrapMessages.WRAP_APPLIES_TO.format(ticket_type=ticket_type))
    print()

    # S 問（SKILL trigger）：type=IMP 且涉及 framework 路徑
    # 來源：ANA Solution Layer B
    if ticket_type == "IMP" and ticket is not None and _has_framework_path(ticket):
        print(ClaimWrapMessages.WRAP_SKILL_TRIGGER)
        print()

    if ticket_type == "ANA":
        print(ClaimWrapMessages.ANA_REALITY_TEST)
        print()
        print(ClaimWrapMessages.ANA_EXTRA_HEADER)
        print(ClaimWrapMessages.ANA_EXTRA_BODY)
        print()


# ============================================================================
# 父子 cascade 解鎖 + children 警告
# ============================================================================


def _can_cascade_unblock(
    child: Dict[str, Any],
    ticket_map: Dict[str, Any],
) -> bool:
    """
    判斷 blocked 的 child 是否可被解鎖。

    依 Phase 1 §6.8 AND 語義：child.blockedBy 中所有 ticket 皆 completed/closed
    才可解鎖。blockedBy 為空時視為可解鎖（異常狀態處理）。找不到 blocker 時保守
    保留 blocked。

    Args:
        child: 子 Ticket dict
        ticket_map: 版本內所有 ticket 的 id → dict 映射

    Returns:
        True 表示可解鎖（blocked → pending），False 表示保留 blocked
    """
    return is_fully_unblocked(child, ticket_map, include_closed_as_resolved=True)


# ============================================================================
# ANA spawned 非 terminal 檢查
# ============================================================================

# Terminal 狀態由 ticket_system/lib/constants.TERMINAL_STATUSES 統一提供，
# 與 .claude/hooks/acceptance_checkers/children_checker 的檢查同源。


def _find_non_terminal_by_id(
    ticket_ids: List[str], version: str
) -> List[Tuple[str, str]]:
    """依票 ID 解析其所屬版本後查詢非 terminal 項目（跨版本）。

    前移規則讓已完成子孫留在舊版本，故不能只載入呼叫端所在版本：
    先以 ID 前綴推導版本，載入不到再退回呼叫端版本。

    Returns:
        List[(ticket_id, status)] — 非 terminal 項目；兩處皆載入不到者
        以 status="not_found" 回報。
    """
    non_terminal: List[Tuple[str, str]] = []
    for tid in ticket_ids:
        id_version = extract_version_from_ticket_id(tid)
        candidates = [v for v in (id_version, version) if v]
        found = None
        for candidate in dict.fromkeys(candidates):
            found = load_ticket(candidate, tid)
            if found is not None:
                break
        if found is None:
            non_terminal.append((tid, "not_found"))
            continue
        status = found.get("status", "unknown")
        if status not in TERMINAL_STATUSES:
            non_terminal.append((tid, status))
    return non_terminal


def _collect_non_terminal_spawned(
    spawned_ids: List[str], version: str
) -> List[Tuple[str, str]]:
    """查詢 spawned ticket 清單中非 terminal 的項目。

    依票 ID 跨版本載入（load_ticket 有 process-scoped 快取）。

    Args:
        spawned_ids: spawned_tickets 欄位 ID 清單
        version: 版本字串

    Returns:
        List[(ticket_id, status)] — 非 terminal 項目。
        找不到的 ticket 以 status="not_found" 回報。
    """
    if not spawned_ids:
        return []

    return _find_non_terminal_by_id(spawned_ids, version)


def _print_spawned_list(non_terminal: List[Tuple[str, str]]) -> None:
    """印出 spawned 非 terminal 項目清單至 stderr（格式：  - {id}: {status}）。"""
    for sid, status in non_terminal:
        print(
            format_msg(
                LifecycleMessages.SPAWNED_NON_TERMINAL_ITEM,
                spawned_id=sid,
                status=status,
            ),
            file=sys.stderr,
        )


def _version_tuple(version: Optional[str]) -> Optional[Tuple[int, ...]]:
    """版本字串轉整數元組（3.10.0 > 3.9.0）；無法解析返回 None。"""
    if not version:
        return None
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return None


def _split_deferred_spawned(
    non_terminal: List[Tuple[str, str]], ana_version: Optional[str]
) -> Tuple[List[Tuple[str, str, str]], List[Tuple[str, str]]]:
    """把非 terminal spawned 分成「後續版本」與「需確認」兩組。

    後續版本：spawned 版本（由 ID 推得）數值上嚴格大於 ANA 版本。
    其餘（同版本、較早版本、not_found、版本無法解析）保守歸入需確認組。

    Returns:
        (deferred[(id, status, version)], needs_confirm[(id, status)])
    """
    ana_tuple = _version_tuple(ana_version)
    deferred: List[Tuple[str, str, str]] = []
    needs_confirm: List[Tuple[str, str]] = []
    for sid, status in non_terminal:
        spawned_version = extract_version_from_ticket_id(sid)
        spawned_tuple = _version_tuple(spawned_version)
        is_later = (
            status != "not_found"
            and ana_tuple is not None
            and spawned_tuple is not None
            and spawned_tuple > ana_tuple
        )
        if is_later:
            deferred.append((sid, status, spawned_version))
        else:
            needs_confirm.append((sid, status))
    return deferred, needs_confirm


def _print_deferred_spawned(
    ticket_id: str, deferred: List[Tuple[str, str, str]]
) -> None:
    """印出落地在後續版本的 spawned 資訊段至 stderr。"""
    if not deferred:
        return
    print(
        format_msg(
            LifecycleMessages.SPAWNED_DEFERRED_HEADER,
            ticket_id=ticket_id,
            count=len(deferred),
        ),
        file=sys.stderr,
    )
    for sid, status, spawned_version in deferred:
        print(
            format_msg(
                LifecycleMessages.SPAWNED_DEFERRED_ITEM,
                spawned_id=sid,
                status=status,
                spawned_version=spawned_version,
            ),
            file=sys.stderr,
        )


def _handle_ana_spawned_confirmation(
    ticket: Dict[str, Any], version: str, yes_spawned: bool
) -> Optional[int]:
    """檢查 ANA type Ticket 的 spawned 非 terminal 狀態，必要時阻擋 complete。

    流程（方案 K — blocking confirmation）：
      1. 非 ANA type → 跳過（返回 None）
      2. spawned_tickets 空 → 跳過
      3. 全 terminal → 跳過
      3.5. 非 terminal 全在後續版本 → 只印資訊，不要求確認（返回 None）
      4. 含需確認的非 terminal（同版本／較早／not_found／版本無法解析）：
         - 互動環境（isatty）：顯示清單 + y/N prompt
           - y → 返回 None（繼續 complete）
           - 其他 → 返回 2（取消）
         - 非互動：
           - yes_spawned=True → 顯示清單（flag 旁路）返回 None
           - 否則 → 顯示 ERROR + 引導，返回 2

    Args:
        ticket: 當前 Ticket dict
        version: 版本字串
        yes_spawned: CLI --yes-spawned flag

    Returns:
        None — 通過檢查，繼續 complete
        int  — exit code（2 表示取消/阻擋）
    """
    if ticket.get("type") != "ANA":
        return None

    spawned_ids = ticket.get("spawned_tickets") or []
    if not spawned_ids:
        return None

    non_terminal = _collect_non_terminal_spawned(spawned_ids, version)
    if not non_terminal:
        return None

    ticket_id = ticket.get("id", "未知")
    ana_version = (
        ticket.get("version") or extract_version_from_ticket_id(ticket_id) or version
    )
    deferred, non_terminal = _split_deferred_spawned(non_terminal, ana_version)
    _print_deferred_spawned(ticket_id, deferred)
    if not non_terminal:
        return None

    count = len(non_terminal)
    # 明示旗標優先於 isatty 判斷（Git Bash 等環境 isatty 可能誤判為真，issue #167）
    if yes_spawned:
        print(
            format_msg(
                LifecycleMessages.SPAWNED_FLAG_BYPASS_HEADER,
                ticket_id=ticket_id,
                count=count,
            ),
            file=sys.stderr,
        )
        _print_spawned_list(non_terminal)
        return None

    is_interactive = sys.stdin.isatty()

    if is_interactive:
        # 互動環境：顯示清單 + y/N prompt
        print(
            format_msg(
                LifecycleMessages.SPAWNED_NON_TERMINAL_HEADER,
                ticket_id=ticket_id,
                count=count,
            ),
            file=sys.stderr,
        )
        _print_spawned_list(non_terminal)
        answer = input(LifecycleMessages.SPAWNED_INTERACTIVE_PROMPT)
        if answer.strip().lower() == "y":
            return None
        print(LifecycleMessages.SPAWNED_CANCELLED_INFO, file=sys.stderr)
        return 2

    # 非互動環境且無旗標
    print(
        format_msg(
            LifecycleMessages.SPAWNED_NON_INTERACTIVE_ERROR,
            ticket_id=ticket_id,
            count=count,
        ),
        file=sys.stderr,
    )
    _print_spawned_list(non_terminal)
    print(
        format_msg(
            LifecycleMessages.SPAWNED_NON_INTERACTIVE_USAGE,
            ticket_id=ticket_id,
        ),
        file=sys.stderr,
    )
    return 2


def _collect_pending_children(
    children_ids: List[str], version: str
) -> List[Tuple[str, str]]:
    """查詢 children 清單中非 terminal（pending / in_progress / blocked）的項目。

    Args:
        children_ids: children 欄位 ID 清單
        version: 版本字串

    Returns:
        List[(ticket_id, status)] — 非 terminal 項目。
        找不到的 ticket 以 status="not_found" 回報。
    """
    if not children_ids:
        return []

    return _find_non_terminal_by_id(children_ids, version)


def _handle_pending_children_block(
    ticket: Dict[str, Any], version: str, force: bool
) -> Optional[int]:
    """檢查 ticket 的 children 狀態，必要時阻擋 complete。

    流程：
      1. children 空 → 跳過（返回 None）
      2. children 全 terminal → 跳過
      3. 含非 terminal：
         - force=True → stderr 警告但繼續（返回 None）
         - force=False → stderr 列出 + 引導 --force，返回 1

    Args:
        ticket: 當前 Ticket dict
        version: 版本字串
        force: CLI --force flag

    Returns:
        None — 通過檢查，繼續 complete
        int  — exit code（1 表示阻擋）
    """
    children_ids = ticket.get("children") or []
    if not children_ids:
        return None

    pending = _collect_pending_children(children_ids, version)
    if not pending:
        return None

    ticket_id = ticket.get("id", "未知")
    count = len(pending)

    if force:
        print(
            f"[Warning] {ticket_id} 有 {count} 個未完成 children，--force 旁路強制完成：",
            file=sys.stderr,
        )
        for cid, status in pending:
            print(f"  - {cid}: {status}", file=sys.stderr)
        return None

    print(
        f"[Error] {ticket_id} 有 {count} 個未完成 children，阻擋 complete：",
        file=sys.stderr,
    )
    for cid, status in pending:
        print(f"  - {cid}: {status}", file=sys.stderr)
    print(
        f"  建議：先完成上述 children，或使用 --force 旁路（會記錄警告）",
        file=sys.stderr,
    )
    print(
        f"  用法: ticket track complete {ticket_id} --force",
        file=sys.stderr,
    )
    return 1


def _load_dispatch_tracker():
    """Lazy 載入 `.claude/lib/dispatch_tracker`（薄封裝，供測試直接
    `monkeypatch.setattr(lifecycle, "_load_dispatch_tracker", ...)` 覆寫，
    比照 `lease.py` `_load_pm_registry` 既有慣例）。"""
    return load_claude_lib("dispatch_tracker")


def _clear_dispatch_for_completed_ticket(ticket_id: str) -> None:
    """Ticket 轉終態（complete、batch-complete、close）時清除 `dispatch-active.json` 對應條目。

    背景：ticket 綁定派發在此之前完全沒有隨 complete 事件清除的路徑——
    `clear_dispatch_by_id` 等舊有刪除式函式已不由 SubagentStop 呼叫（見
    `dispatch_tracker` 模組 docstring「turn_ended_at 欄位」段），只剩
    `cleanup_expired` 的 24 小時 TTL 兜底，使已完成票的派發宣告可殘留
    最長 24 小時，期間持續讓依賴此檔案判斷活躍派發範圍的消費端（如
    並行提交守衛）誤判已完成的票仍在派發中。

    Fail-open：dispatch_tracker 模組不可用，或清除過程拋任何例外，寫
    stderr 後直接返回——本清理是輔助性質，阻擋 complete() 已完成的狀態
    轉換的代價遠高於殘留一筆 dispatch 記錄（後者仍有 24 小時 TTL 兜底）。
    """
    try:
        dispatch_tracker = _load_dispatch_tracker()
        if dispatch_tracker is None:
            sys.stderr.write(
                "[complete] dispatch_tracker 模組不可用，"
                "略過 dispatch-active 清除\n"
            )
            return
        removed = dispatch_tracker.clear_dispatch_by_ticket_id(
            get_ticket_state_root(), ticket_id
        )
        if removed:
            print(
                f"[dispatch-cleanup] 已清除 {removed} 筆 dispatch-active "
                f"條目（ticket={ticket_id}）"
            )
    except Exception as exc:  # noqa: BLE001 — fail-open，見函式 docstring
        sys.stderr.write(
            f"[complete] dispatch-active 清除失敗（略過，不阻擋 complete）："
            f"{exc}\n"
        )


def run_terminal_side_effects(
    ticket: Dict[str, Any],
    version: str,
    ticket_map: Dict[str, Any],
    clear_dispatch: bool = True,
) -> List[str]:
    """票轉終態（complete、batch-complete、close）並存檔後的結案後處理。

    依序清除派發紀錄、解鎖 blocked children、解鎖 blockedBy 引用者。
    呼叫端須先存檔本票；`ticket_map` 會被原地 mutate。

    Args:
        ticket: 已轉終態且已存檔的 ticket dict
        version: 版本字串
        ticket_map: 本版本 {ticket_id: ticket_dict}
        clear_dispatch: complete 與 batch-complete 傳 False，派發紀錄改由
            finalize_concluded_ticket 在 worktree 清理判定之後清除

    Returns:
        被解鎖且存檔成功的票檔路徑（可跨版本），供呼叫端併入提交範圍
    """
    ticket_id = ticket.get("id")
    if clear_dispatch:
        _clear_dispatch_for_completed_ticket(ticket_id)
    saved_paths: List[str] = []
    _post_complete_cascade(ticket, version, ticket_map, saved_paths=saved_paths)
    # children cascade 之外，反向掃描 blockedBy 引用者解鎖非 children 關係的兄弟票
    _reverse_unblock_blockedby(ticket_id, version, ticket_map, saved_paths=saved_paths)
    return saved_paths


# 移除本身上限 300 秒，外層多留 30 秒給 uv 啟動與判定
_WORKTREE_CLEANUP_TIMEOUT_SECONDS = 330


def _warn_worktree_cleanup_failed(reason: str) -> None:
    sys.stderr.write(f"[complete] worktree 清理失敗（不影響結案）：{reason}\n")


def _find_ticket_worktree(ticket_id: str) -> Optional[str]:
    """回傳分支為 feat/<ticket_id> 的 worktree 路徑；沒有回 None。

    查詢失敗時印一行原因並回 None。
    """
    try:
        result = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            cwd=get_ticket_state_root(),
            capture_output=True,
            text=True,
            # git 以 UTF-8 輸出路徑，不隨系統編碼
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _warn_worktree_cleanup_failed(str(exc))
        return None
    if result.returncode != 0:
        _warn_worktree_cleanup_failed(
            result.stderr.strip() or f"git 結束碼 {result.returncode}"
        )
        return None
    path = None
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line == f"branch refs/heads/feat/{ticket_id}":
            return path
    return None


def _report_remaining_worktree(ticket_id: str) -> None:
    # 列出路徑是附加動作，close 此時尚未提交：任何失敗（如系統編碼印不出路徑）都不可中斷
    try:
        path = _find_ticket_worktree(ticket_id)
        if path:
            print(f"此票仍有 worktree：{path}，未自動清理")
    except Exception as exc:  # noqa: BLE001
        _warn_worktree_cleanup_failed(f"{type(exc).__name__}: {exc}")


def _cleanup_delivered_worktree(ticket_id: str) -> None:
    """有該票的 worktree 時交給 worktree skill 判定並移除；失敗只印原因。

    不指定子行程 cwd：worktree CLI 以呼叫者目錄判定「呼叫者在此 worktree 內」。
    """
    if not _find_ticket_worktree(ticket_id):
        return
    skill_dir = get_ticket_state_root() / ".claude" / "skills" / "worktree"
    try:
        result = subprocess.run(
            ["uv", "run", "--quiet", "--project", str(skill_dir),
             "worktree", "cleanup", ticket_id, "--if-removable"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_WORKTREE_CLEANUP_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        _warn_worktree_cleanup_failed(f"逾時（{_WORKTREE_CLEANUP_TIMEOUT_SECONDS} 秒）")
        return
    except OSError as exc:
        _warn_worktree_cleanup_failed(f"無法執行 uv：{exc}")
        return
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        _warn_worktree_cleanup_failed(f"cleanup 結束碼 {result.returncode}")


def finalize_concluded_ticket(ticket_id: str, committed: bool) -> None:
    """complete／batch-complete 的最後一步：處理該票的 worktree，再清派發紀錄。

    順序固定：清理判定要看得到本票的派發條目，代理人回合未結束時才不會被清。
    票面未提交時不移除 worktree，只列出。任何例外都不改變結案結果。
    """
    try:
        if committed:
            _cleanup_delivered_worktree(ticket_id)
        else:
            _report_remaining_worktree(ticket_id)
    except Exception as exc:  # noqa: BLE001 — 結案已完成，清理屬附加動作
        _warn_worktree_cleanup_failed(f"{type(exc).__name__}: {exc}")
    finally:
        _clear_dispatch_for_completed_ticket(ticket_id)


def _auto_commit_completion_files(
    ticket_id: str,
    modified_paths: List[str],
    unblocked_paths: Optional[List[str]] = None,
    append_lines: Optional[Dict[str, AppendSpec]] = None,
    marker_out: Optional[List[bool]] = None,
) -> bool:
    """complete 後以隔離索引自動提交已知 modified 路徑，取代原「auto-stage +
    人工裸 commit」流程。

    改造動機：留 staged 狀態等人工裸 commit，本身就是過期 index 快照被誤
    掃入 HEAD 的入口——並行環境下，人工 commit 前的核對窗口存在 TOCTOU，
    無法保證裸 commit 時共用 index 內容仍等於核對當下所見。改用
    ``commit_files_isolated``（``GIT_INDEX_FILE`` 全程隔離 + 提交前自檢
    範圍）後，提交內容只由本函式傳入的 ``modified_paths`` 決定，不留任何
    staged 殘留於共用 index，從源頭消除此入口。

    清單來源獨立於共用 index（隔離完整性要件 1）：``modified_paths`` 由
    呼叫端（``complete()``）直接組裝自 ``ticket_path`` 與 worklog 路徑，
    不讀取 ``git diff --cached`` 或任何共用 index 目前 staged 狀態。

    鎖競爭與 CAS 拒絕（HEAD 被並行提交前進）由 ``git_utils`` 的退避重試處理
    （與 append-log 同預算、同日誌）；重試預算耗盡仍失敗則此處 graceful degrade（stderr 警告 + 不中斷 complete 流程），
    不留任何 staged 殘留（本函式全程不呼叫 ``git add`` 於共用 index）。

    cwd 錨定為 ``modified_paths`` 第一個路徑（票面 md）所在目錄，與
    ``git_utils._auto_commit_ticket_md`` 的 ``cwd=md_path.parent`` 同一
    模式。若不傳 cwd，``commit_files_isolated`` 內部
    ``git rev-parse --show-toplevel`` 會以呼叫端 process cwd 解析 repo；
    代理人在 linked worktree 內執行完成流程時，票面 md 已由
    ``get_ticket_state_root()`` 統一落在主倉庫，process cwd 卻是
    worktree，對主倉庫路徑執行 ``git add`` 會得到
    ``fatal: ... is outside repository``。錨定 cwd 後 git 依檔案實際所屬
    repo 解析，不受呼叫端 process cwd 影響；worklog 路徑（同樣統一落在
    主倉庫）與票面 md 同屬一個 repo，共用同一 cwd 錨點即可正確正規化為
    repo-relative 路徑（見 ``commit_files_isolated`` 的
    ``_to_repo_relative``）。

    Args:
        ticket_id: 主 ticket id（用於 commit 訊息）
        modified_paths: complete 流程實際寫入的檔案路徑清單（含被解鎖票檔）
        unblocked_paths: 其中被 cascade／反向 blockedBy 解鎖的票檔路徑，
            僅用於 commit body 列出被解鎖的票 ID
        append_lines: 以行層級提交的檔案（worklog 進度行）：路徑 -> AppendSpec。
            不整檔 stage，工作區內他人未提交的修改不會被帶入；失敗警告的
            補救指令仍列出這些路徑。
        marker_out: 選用；最終失敗時 append 接手標記是否寫入成功。

    Returns:
        True 表最終提交失敗（含例外），已輸出含原因與補救指令的 WARNING；
        呼叫端以 ``EXIT_AUTO_COMMIT_FAILED`` 結束。committed / empty 回 False。
    """
    deduped: List[str] = list(dict.fromkeys(p for p in modified_paths if p))
    if not deduped:
        return False
    appended = list(append_lines or {})
    reported = deduped + [p for p in appended if p not in deduped]

    cwd = str(Path(deduped[0]).parent)
    message = f"chore({ticket_id}): metadata sync post-completion"
    unblocked_ids = [Path(p).stem for p in dict.fromkeys(unblocked_paths or [])]
    if unblocked_ids:
        message += "\n\n被解鎖的票：" + "、".join(unblocked_ids)
    def leave_marker() -> None:
        # 整檔路徑只取 deduped：append_lines 的檔案以行層級提交
        written = pending_commit.write(
            ticket_id, deduped, message,
            append_lines={p: spec.text for p, spec in (append_lines or {}).items()},
        )
        if marker_out is not None:
            marker_out.append(written)

    try:
        # append_lines 僅在有值時才傳入，無 worklog 行時呼叫形態不變
        extra_kwargs = {"append_lines": append_lines} if append_lines else {}
        result = git_utils.commit_files_isolated_with_retry(
            commit_files_isolated, deduped, message, ticket_id, cwd, **extra_kwargs
        )
    except Exception as exc:
        sys.stderr.write(_format_complete_commit_failure(
            ticket_id, reported, f"{type(exc).__name__}: {exc}"
        ))
        leave_marker()
        return True

    status = result.get("status")
    if status == "committed":
        commit_sha = result.get("commit_sha") or ""
        print()
        print(
            f"  [Auto-commit] 已隔離提交 {len(reported)} 個 metadata 檔案 "
            f"({commit_sha[:8]})："
        )
        for path in reported:
            print(f"    - {path}")
    elif status == "empty":
        # 工作區內容與 HEAD 相同，無需提交（正常情況，非錯誤）
        pass
    else:
        sys.stderr.write(_format_complete_commit_failure(
            ticket_id, reported, str(result.get("error") or ""),
            int(result.get("attempts") or 1),
        ))
        leave_marker()
        return True
    return False


def _format_complete_commit_failure(
    ticket_id: str, paths: List[str], error: str, attempts: int = 1
) -> str:
    """complete 的 metadata 提交最終失敗警告：原因、鎖檔路徑、補救指令。"""
    return format_write_command_commit_failure(
        "complete", paths[0], ticket_id, "post-completion", "metadata sync",
        error, attempts, extra_paths=paths[1:],
    )


def _post_complete_cascade(
    parent_ticket: Dict[str, Any],
    version: str,
    ticket_map: Dict[str, Any],
    saved_paths: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    complete() 後處理：cascade 解鎖子 Ticket + 印出解鎖/警告訊息。

    從 complete() 抽出，讓 complete() 主體只做編排。
    回傳 unblocked 清單供呼叫端顯示或未來擴充（先前無回傳）。
    被解鎖且 save 成功的票檔路徑經 ``saved_paths`` 帶回，由呼叫端併入提交範圍。
    若 parent 無 children，回傳空 list。

    Args:
        parent_ticket: 已完成的父 Ticket dict
        version: 版本字串
        ticket_map: 預先載入的 {ticket_id: ticket_dict} map（complete 流程已載入）
        saved_paths: 選用，save 成功的被解鎖票檔路徑會 append 於此

    Returns:
        unblocked list of {id, title}（與 _cascade_unblock_children 第一回傳值同型）
    """
    children_ids = parent_ticket.get("children", [])
    if not children_ids:
        return []

    unblocked, pending = _cascade_unblock_children(
        parent_ticket, version, ticket_map=ticket_map, saved_paths=saved_paths
    )
    if unblocked:
        _print_cascade_unblocked(unblocked)
    if pending:
        _print_children_warnings(pending)
    return unblocked


ChildOutcomeKind = Literal[
    "unblock",  # blocked → 可解鎖（dispatch 階段嘗試 save）
    "blocked_pending",  # blocked 但 blockedBy 仍有未完成依賴
    "in_progress_warning",  # pending / in_progress（含其他非 terminal 狀態）
    "skip",  # completed / closed / 找不到 child（不報告）
]


@dataclass
class ChildOutcome:
    """單一 child 的分類結果（純資料，無副作用）。

    classify 階段產出；dispatch 階段依 ``kind`` 決定是否 save，並把最終
    結果（含 save_failed）收集成 unblocked/warnings 兩個清單。

    Attributes:
        id: child ticket id（skip 時可能為原始 child_id）
        title: child 標題（skip 時為空字串）
        kind: 分類結果類型
        status_for_warning: in_progress_warning / blocked_pending 時要顯示的 status；
            其他 kind 為 None
    """

    id: str
    title: str
    kind: ChildOutcomeKind
    status_for_warning: Optional[str] = None


def _classify_child(
    child_id: str,
    child: Optional[Dict[str, Any]],
    ticket_map: Dict[str, Any],
) -> ChildOutcome:
    """純函式：依 Phase 1 §2.2 規則決策 child 的 outcome（不執行 save）。

    - child 找不到（§6.5）/ completed / closed → skip
    - blocked + 可解鎖（§6.8 AND 語義）→ unblock
    - blocked + 仍有未完成依賴 → blocked_pending
    - 其他（pending / in_progress / 異常狀態）→ in_progress_warning
    """
    if child is None:
        return ChildOutcome(id=child_id, title="", kind="skip")

    status = child.get("status", STATUS_PENDING)
    title = child.get("title", "")

    if status in (STATUS_COMPLETED, STATUS_CLOSED):
        return ChildOutcome(id=child_id, title=title, kind="skip")

    if status == STATUS_BLOCKED:
        if _can_cascade_unblock(child, ticket_map):
            return ChildOutcome(id=child_id, title=title, kind="unblock")
        return ChildOutcome(
            id=child_id,
            title=title,
            kind="blocked_pending",
            status_for_warning=STATUS_BLOCKED,
        )

    # pending / in_progress / 其他非 terminal → 警告但不改動
    return ChildOutcome(
        id=child_id,
        title=title,
        kind="in_progress_warning",
        status_for_warning=status,
    )


def _cascade_unblock_children(
    parent_ticket: Dict[str, Any],
    version: str,
    ticket_map: Optional[Dict[str, Any]] = None,
    saved_paths: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    對 parent 的 blocked children 執行 cascade 解鎖，並收集未完成 children 清單。

    重構：classify → dispatch → collect 三步資料流。
    - classify：純函式 ``_classify_child`` 決策每個 child 的 ``ChildOutcome``
    - dispatch：對 unblock 類別嘗試 save_ticket；成功歸入 unblocked，失敗歸入 save_failed
    - collect：unblocked 清單回傳；blocked_pending / in_progress_warning / save_failed
      合併成統一 warnings 清單回傳（save_failed 之前隱藏於 stderr-style print，
      現在進入 warnings 並由 ``_print_children_warnings`` 顯示）

    依 Phase 1 §2.2 規則：
    - children 中 blocked 且 blockedBy 僅剩 completed/closed → 解鎖為 pending
    - children 中 blocked 但仍有其他未完成依賴 → 保留 blocked，列入警告
    - children 中 pending/in_progress → 不改狀態，列入警告
    - children 中 completed/closed → 忽略
    - children 中找不到（資料不一致） → 跳過
    - save 失敗（§6.7） → non-fail-fast，列入警告（不再隱藏）

    呼叫契約：
    - **caller 必須在呼叫前已將 parent 落盤為 completed**：cascade 透過
      ``_can_cascade_unblock`` → ``is_fully_unblocked`` 檢查 child.blockedBy
      中每個 blocker（含 parent）的 status；若 parent 尚未 save，fallback 路徑
      （ticket_map=None → list_tickets）會從 disk 讀到舊 status，導致 child
      不會被解鎖。``execute_complete`` 已先 ``save_ticket(parent)`` 才呼叫本函式
      （lifecycle.py 約 L726 → L762），重構此順序前請同步更新測試契約。
    - **ticket_map 中 child dict 會被原地 mutate**：dispatch unblock 階段
      直接 ``child["status"] = STATUS_PENDING``；caller 不應在 cascade 後重用
      同一 map 做後續決策（避免 in-memory 狀態與 disk 不一致的混淆）。
    - **save 失敗不 fail-fast**：單一 child save 失敗只列入 warnings，其餘
      children 仍會嘗試解鎖；caller 不應假設回傳的 unblocked 數量等於
      blocked children 數量。

    Args:
        parent_ticket: 已完成的父 Ticket dict（caller 須先 save_ticket 落盤）
        version: 版本字串
        ticket_map: 可選，預先載入的 {ticket_id: ticket_dict} map。
            若為 None，內部 fallback 走 list_tickets(version)（向後相容）；
            此 fallback 路徑下 parent 必須已落盤，否則讀到舊 status。
            注意：傳入的 map 中 child dict 在 dispatch unblock 時會被原地 mutate
            （status → pending），caller 不應在 cascade 後重用同一 map 做後續決策。
        saved_paths: 選用，save 成功的 child 票檔路徑會 append 於此（save 失敗不列入）

    Returns:
        (unblocked_list, warnings_list)
        - unblocked_list: [{id, title}, ...] 已 cascade 解鎖的 children
        - warnings_list:  [{id, title, status}, ...] 未完成或 save 失敗的 children；
          status 為 ``blocked`` / ``pending`` / ``in_progress`` / ``save_failed``
    """
    unblocked: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    children_ids = parent_ticket.get("children") or []
    if not children_ids:
        return unblocked, warnings

    if ticket_map is None:
        all_tickets = list_tickets(version)
        ticket_map = {t.get("id"): t for t in all_tickets}

    # Step 1: classify (pure)
    outcomes: List[ChildOutcome] = [
        _classify_child(child_id, ticket_map.get(child_id), ticket_map)
        for child_id in children_ids
    ]

    # Step 2 + 3: dispatch + collect
    for outcome in outcomes:
        if outcome.kind == "skip":
            continue
        if outcome.kind == "unblock":
            child = ticket_map[outcome.id]
            child["status"] = STATUS_PENDING
            try:
                child_path = resolve_ticket_path(child, version, outcome.id)
                save_ticket(child, child_path)
                if saved_paths is not None:
                    saved_paths.append(str(child_path))
                unblocked.append({"id": outcome.id, "title": outcome.title})
            except Exception as err:
                # §6.7 non-fail-fast：列入 warnings 而非隱藏
                print(format_warning(
                    format_msg(
                        LifecycleMessages.CASCADE_SAVE_FAILED,
                        ticket_id=outcome.id,
                        error=err,
                    )
                ))
                warnings.append({
                    "id": outcome.id,
                    "title": outcome.title,
                    "status": "save_failed",
                })
            continue
        # blocked_pending / in_progress_warning
        warnings.append({
            "id": outcome.id,
            "title": outcome.title,
            "status": outcome.status_for_warning,
        })

    return unblocked, warnings


def _reverse_unblock_candidates(
    version: str, ticket_map: Dict[str, Any]
) -> List[Tuple[str, str, Dict[str, Any]]]:
    """回傳反向解鎖的候選票 (版本, id, ticket)：本版本全集 + 其他未完成版本。

    其他版本以 id 去重（本版本全集優先），避免同一票重複 save／印出。
    掃描範圍取 todolist 中尚未 completed 的版本：已完成版本不再有 blocked 票，
    全掃所有版本目錄則每次 complete 都要載入歷史全部 ticket。
    """
    candidates = [(version, tid, t) for tid, t in ticket_map.items()]
    seen = set(ticket_map)
    for other in list_open_versions():
        if other == version:
            continue
        for t in list_tickets(other):
            tid = t.get("id")
            if tid in seen:
                continue
            seen.add(tid)
            candidates.append((other, tid, t))
    return candidates


def _reverse_unblock_blockedby(
    completed_ticket_id: str,
    version: str,
    ticket_map: Dict[str, Any],
    saved_paths: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    complete() 後反向掃描 blockedBy 引用者，解鎖非 children 關係的兄弟 Ticket。

    `_post_complete_cascade` 只走 children 路徑，遺漏 blockedBy 引用
    已完成 Ticket、但未登記為 children 的兄弟 Ticket。本函式
    獨立於 children 關係，全量掃描 ticket_map 找出 status=blocked 且
    blockedBy 含 completed_ticket_id 的 Ticket，通過 is_fully_unblocked 檢查
    （AND 語義，closed 亦視為已解除）後解鎖為 pending。

    與 `_post_complete_cascade` 的呼叫順序耦合：ticket_map 中已由 children
    路徑解鎖的 Ticket，其 status 已被原地 mutate 為 pending，本函式的
    `status == STATUS_BLOCKED` 篩選會自然跳過，不會重複 save/印出訊息。

    Args:
        completed_ticket_id: 剛完成的 Ticket id
        version: 版本字串
        ticket_map: 預先載入的 {ticket_id: ticket_dict} map（可能已被
            `_post_complete_cascade` 原地 mutate）
        saved_paths: 選用，save 成功的被解鎖票檔路徑（可跨版本）會 append 於此

    Returns:
        unblocked list of {id, title}（與 `_cascade_unblock_children` 第一
        回傳值同型）
    """
    unblocked: List[Dict[str, Any]] = []

    for cand_version, tid, candidate in _reverse_unblock_candidates(
        version, ticket_map
    ):
        if tid == completed_ticket_id:
            continue
        if candidate.get("status") != STATUS_BLOCKED:
            continue
        if completed_ticket_id not in (candidate.get("blockedBy") or []):
            continue
        if not is_fully_unblocked(
            candidate, ticket_map, include_closed_as_resolved=True
        ):
            continue

        candidate["status"] = STATUS_PENDING
        try:
            cand_path = resolve_ticket_path(candidate, cand_version, tid)
            save_ticket(candidate, cand_path)
            if saved_paths is not None:
                saved_paths.append(str(cand_path))
            unblocked.append({"id": tid, "title": candidate.get("title", "")})
        except Exception as err:
            # §6.7 non-fail-fast：列入 stderr 警告而非隱藏
            print(format_warning(
                format_msg(
                    LifecycleMessages.CASCADE_SAVE_FAILED,
                    ticket_id=tid,
                    error=err,
                )
            ))

    if unblocked:
        _print_blockedby_unblocked(unblocked)
    return unblocked


def _print_blockedby_unblocked(unblocked: List[Dict[str, Any]]) -> None:
    """印出 blockedBy 反向掃描解鎖訊息。"""
    print()
    print(LifecycleMessages.BLOCKEDBY_UNBLOCKED_HEADER)
    for item in unblocked:
        print(format_msg(
            LifecycleMessages.BLOCKEDBY_UNBLOCKED_ITEM,
            id=item['id'],
            title=item.get('title', ''),
        ))


def _print_cascade_unblocked(unblocked: List[Dict[str, Any]]) -> None:
    """印出 cascade 解鎖訊息（Phase 1 §3.3）。"""
    print()
    print(LifecycleMessages.CASCADE_UNBLOCKED_HEADER)
    for item in unblocked:
        print(format_msg(
            LifecycleMessages.CASCADE_UNBLOCKED_ITEM,
            id=item['id'],
            title=item.get('title', ''),
        ))


def _print_children_warnings(pending: List[Dict[str, Any]]) -> None:
    """印出未完成 children 警告訊息（Phase 1 §3.4）。"""
    print()
    print(LifecycleMessages.CHILDREN_PENDING_WARNING_HEADER)
    for item in pending:
        print(format_msg(
            LifecycleMessages.CHILDREN_PENDING_WARNING_ITEM,
            id=item['id'],
            status=item['status'],
            title=item.get('title', ''),
        ))
    print(LifecycleMessages.CHILDREN_PENDING_WARNING_HINT)


# ============================================================================
# 核心生命週期函式（導出給外部使用）
# ============================================================================

def _apply_claim_identity(ticket: Dict[str, Any], as_agent: Optional[str]) -> None:
    """認領時將申報身份寫入 ticket who.current。

    as_agent 為 None / 空字串時不做任何事（維持現行為，向後相容）。
    防禦 who 可能為 legacy string 格式（v0.16/v0.17 早期）或缺失：
    dict → 原地更新 current 並保留 history；str / 缺失 → 重建為 dict。

    Args:
        ticket: 已載入的 ticket frontmatter（原地修改）。
        as_agent: claim --as 申報的執行身份。
    """
    if not as_agent or not as_agent.strip():
        return

    who = ticket.get("who")
    if isinstance(who, dict):
        record_who_change(who, as_agent)
        who["current"] = as_agent
        who.setdefault("history", {})
    else:
        ticket["who"] = {"current": as_agent, "history": {}}


# 派發日誌行：`- [時間] {--note｜}對象=<代理人>｜readiness=N ...`（track_dispatch 寫入）
_DISPATCH_TARGET_LINE = re.compile(
    r"^- \[[^\]]+\] (?:.*｜)?對象=([^｜\s]+)｜readiness=", re.MULTILINE
)


def _dispatched_agent(ticket: Dict[str, Any]) -> Optional[str]:
    """回傳派發日誌中最近一筆指名的代理人；沒有指名紀錄回傳 None。"""
    parent = find_section(ticket.get("_body") or "", "Problem Analysis")
    if not parent.found:
        return None
    log = find_h3_subsection(parent.content, DISPATCH_LOG_SECTION)
    if not log:
        return None
    targets = _DISPATCH_TARGET_LINE.findall(log[3])
    return targets[-1] if targets else None


def _take_over_by_dispatch(ticket: Dict[str, Any], as_agent: Optional[str]) -> bool:
    """進行中的票由派發指名者接手 who.current（原地修改，不存檔）。

    Returns:
        bool: 是否實際接手。未帶 --as、已是持有者、未被最近一筆指名皆為 False。
    """
    agent = (as_agent or "").strip()
    if not agent or _dispatched_agent(ticket) != agent:
        return False
    who = ticket.get("who")
    current = who.get("current") if isinstance(who, dict) else who
    if current == agent:
        return False
    _apply_claim_identity(ticket, agent)
    return True


def reassign_who_from_pm_if_takeover(
    version: str, ticket_id: str, as_agent: Optional[str]
) -> bool:
    """complete/finish 前置：PM 暫代管票遇具名執行者申報時重新指派 who.current。

    背景：PM 依 pm-role 流程先 claim 再派發時，who.current 停在 PM
    （rosemary-project-manager）。派發的代理人執行 ``complete --as <self>``
    會因 who.current 為 PM 而非自己被 identity_guard 以身份不符 deny
    （情境 4）——兩條既有出口（帶 --as 被拒 / PM 代跑 complete）都不是正確
    處置，執行者也不該自行 set-who（who 是權責歸屬欄位）。

    本函式在 identity_guard.check_identity 之前執行：僅當目前持有者確實是
    PM 本人（who.current == PM_AGENT_NAME）且申報身份為具名非 PM 執行者時，
    才將 who.current 重新指派為該執行者——語意上等同「PM 讓出暫代管」，
    使後續 check_identity 走「相符放行」（情境 3），不需新增判定分支。
    who.current 已是其他具名代理人（非 PM）時的不符攔截完全不受影響，
    維持 identity_guard 既有的錯誤指派保護（PC-V1-002）。

    Args:
        version: 版本號。
        ticket_id: Ticket ID。
        as_agent: complete/finish --as 申報的執行身份（可為 None）。

    Returns:
        bool: 是否實際執行了重新指派（供呼叫端決定是否記錄）。
    """
    if not as_agent or not as_agent.strip():
        return False
    as_agent = as_agent.strip()
    if as_agent == PM_AGENT_NAME:
        return False

    lock_target = Path(get_ticket_path(version, ticket_id))
    with file_lock(lock_target):
        ticket, error = load_and_validate_ticket(
            version, ticket_id, auto_print_error=False
        )
        if error or not ticket:
            return False

        who = ticket.get("who")
        current = who.get("current") if isinstance(who, dict) else who
        if current != PM_AGENT_NAME:
            return False

        _apply_claim_identity(ticket, as_agent)

        ticket_path = resolve_ticket_path(ticket, version, ticket_id)
        save_ticket(ticket, ticket_path)

    return True


def _handoff_who_to_pm_on_complete(ticket: Dict[str, Any], as_agent: Optional[str]) -> bool:
    """PM 以 --as 完成具名執行者持有的票時，把 who.current 交接給 PM（原地修改，不存檔）。

    結果與先手動 set-who 再 complete 相同：原執行者與交接時間記入 history，
    Executing Agent 仍由 last_non_pm_executor 取回實作者。佔位值不算具名，不交接。

    Returns:
        bool: 是否實際交接。
    """
    if (as_agent or "").strip() != PM_AGENT_NAME:
        return False
    who = ticket.get("who")
    if not isinstance(who, dict):
        return False
    if last_non_pm_executor({"current": who.get("current")}) is None:
        return False
    record_who_change(who, PM_AGENT_NAME)
    who["current"] = PM_AGENT_NAME
    return True


def _apply_auto_tdd_phase(ticket: Dict[str, Any], as_agent: Optional[str]) -> None:
    """claim --as 時依 registry agent -> tdd_phases 對應自動推進 tdd_phase。

    `ticket track phase` 手動設定過（tdd_phase_source == "manual"）時不覆蓋，
    保留手動意圖。agent 在 registry 無 tdd_phases 對應、或無法判斷「最早未完成
    phase」時，``infer_next_tdd_phase`` 回傳 None，本函式靜默略過（tdd_phase
    保持原值不動）。

    Args:
        ticket: 已載入的 ticket frontmatter（原地修改）。
        as_agent: claim --as 申報的執行身份。
    """
    if not as_agent or not as_agent.strip():
        return
    if ticket.get("tdd_phase_source") == TDD_PHASE_SOURCE_MANUAL:
        return

    inferred = infer_next_tdd_phase(ticket, as_agent)
    if not inferred or inferred == ticket.get("tdd_phase"):
        return

    ticket["tdd_phase"] = inferred
    ticket["tdd_phase_source"] = TDD_PHASE_SOURCE_AUTO


def _commit_lifecycle_write(
    label: str,
    version: str,
    ticket_id: str,
    rc: int,
    extra_paths: Optional[List[str]] = None,
) -> int:
    """claim/release/close 成功寫入後的 auto-commit 收尾，回傳最終 exit code。

    rc 非 0 表命令本身未寫入（驗證失敗等），原樣回傳；提交最終失敗以 75 反映。
    extra_paths 為同一命令連帶寫入的票檔（close 解鎖的下游），併入同一筆提交。
    """
    if rc != 0:
        return rc
    ticket = load_ticket(version, ticket_id)
    if not ticket:
        return rc
    ticket_path = resolve_ticket_path(ticket, version, ticket_id)
    if extra_paths:
        failed = git_utils.commit_ticket_mds_reporting(
            label, [str(ticket_path), *extra_paths], ticket_id, "status",
            operation=label,
        )
    else:
        failed = git_utils.commit_ticket_md_reporting(
            label, str(ticket_path), ticket_id, "status", operation=label,
        )
    if failed:
        return EXIT_AUTO_COMMIT_FAILED
    return rc


def execute_claim(args: argparse.Namespace, version: str) -> int:
    """
    認領 Ticket - 函式包裝層（向後相容）

    使用 TicketLifecycle 物件執行實際操作。``--verify`` 旗標明示啟用時走
    ``claim_with_verification``；否則走預設 ``claim``（不執行 AC 驗證）。

    PROP-010 方案 4：claim 前若 Ticket 建立已超過 INFO 閾值（7 天），
    輸出 stale 提示供 PM 重新評估。

    已移除 ``--skip-verify`` 旗標（兩輪觀察期累計
    24hr / 75 commits / 5 ticket cycles 驗證：外部依賴 = 0、runtime
    deprecation 觸發 = 0）。需單獨驗證請改用 ``ticket track verify <id>``。
    """
    # claim 前的兩項提示（皆為附加資訊，任一失敗都不得阻擋 claim 主流程）
    try:
        ticket = load_ticket(version, args.ticket_id)
        if ticket:
            # Stale 提示（pending 超過 7 天）
            warning = format_stale_warning(ticket)
            if warning:
                print(warning)

            # 機器專屬絕對路徑提示（PC-BAL-029 預防措施）：認領是接手者即將
            # 照著 ticket 內路徑操作的時刻，此時提示可讓後續的「路徑不存在」
            # 被正確歸因為跨機殘留，而非誤判為自己操作錯誤。掃全檔而非僅
            # frontmatter——實測路徑多寫在 Problem Analysis 與 Solution 的
            # 內文，那正是接手者要照著做的部分。
            for path_warning in scan_ticket_file_for_machine_paths(
                resolve_ticket_path(ticket, version, args.ticket_id)
            ):
                print(format_warning(path_warning))
    except Exception as exc:  # 不可因附加提示失敗阻擋 claim
        sys.stderr.write(f"[claim-precheck] claim 前檢查異常：{exc}\n")

    lifecycle = TicketLifecycle(version)
    auto_yes = bool(getattr(args, "yes", False))
    verify_opt_in = bool(getattr(args, "verify", False))
    as_agent = getattr(args, "as_agent", None)

    # (Strategy B): 預設不執行 AC verification，避免 claim 觸發 npm test
    # 全套件造成同 wave 並行 claim 衝突（PC-078 根本解）。--verify 旗標明示啟用
    # 才走 claim_with_verification（保留除錯場景）。
    # --skip-verify 旗標已移除（兩輪觀察期 trigger 達成）；單獨驗證
    # 請改用 ticket track verify 子命令（與 claim 解耦）。
    if verify_opt_in:
        acknowledge = getattr(args, "acknowledge", None)
        ack_kw = {"acknowledge": acknowledge} if acknowledge else {}
        rc = lifecycle.claim_with_verification(
            args.ticket_id, auto_yes=auto_yes, as_agent=as_agent, **ack_kw
        )
    else:
        acknowledge = getattr(args, "acknowledge", None)
        ack_kw = {"acknowledge": acknowledge} if acknowledge else {}
        rc = lifecycle.claim(args.ticket_id, as_agent=as_agent, **ack_kw)

    # claim 成功後自動抽取 Context Bundle（異常降級；idempotent merge 自然防止重複）
    if rc == 0:
        _auto_extract_context_bundle_post_claim(
            version,
            args.ticket_id,
            quiet=bool(getattr(args, "quiet", False)),
            verbose=bool(getattr(args, "verbose", False)),
            json_output=bool(getattr(args, "json_output", False)),
        )

    # Context Bundle 抽取也會改票面，故提交置於其後，讓 claim 的全部寫入一次入庫
    return _commit_lifecycle_write("claim", version, args.ticket_id, rc)


def _auto_extract_context_bundle_post_claim(
    version: str,
    ticket_id: str,
    quiet: bool = False,
    verbose: bool = False,
    json_output: bool = False,
) -> None:
    """Claim 後的 Context Bundle 自動抽取 wire-in。

    觸發條件：target ticket 具 source_ticket / blocked_by / related_to 其一。
    冪等性：依賴 `merge_auto_extracted_block` 的 sources 主鍵冪等保證，
    若 Context Bundle 已存在同 sources 的 auto block，不再重寫（no_change_idempotent）。
    異常降級：任何例外寫 stderr traceback，退出碼保 0。

    設計依據：claim-insert 虛擬碼規格（與 create-insert 對稱，皆為降級不拋錯）。
    """
    import traceback as _tb
    try:
        from ticket_system.lib.context_bundle_extractor import (
            extract_and_write_context_bundle,
            format_cli_summary,
            format_cli_summary_json,
        )

        target = load_ticket(version, ticket_id)
        if target is None:
            return
        if not (
            target.get("source_ticket")
            or target.get("blocked_by")
            or target.get("blockedBy")
            or target.get("related_to")
            or target.get("relatedTo")
        ):
            return

        result, _notes = extract_and_write_context_bundle(version, ticket_id)
        if json_output:
            print(format_cli_summary_json(result))
        else:
            print(format_cli_summary(result, quiet=quiet, verbose=verbose))
    except Exception:
        sys.stderr.write(_tb.format_exc())
        sys.stderr.write("[Context Bundle] 抽取失敗，不影響 ticket 認領\n")


def execute_complete(args: argparse.Namespace, version: str) -> int:
    """
    完成 Ticket - 函式包裝層（向後相容）

    使用 TicketLifecycle 物件執行實際操作。

    新增 --yes-spawned flag 傳遞（ANA spawned 非 terminal 非互動旁路）。
    """
    lifecycle = TicketLifecycle(version)
    yes_spawned = bool(getattr(args, "yes_spawned", False))
    skip_body_check = bool(getattr(args, "skip_body_check", False))
    force = bool(getattr(args, "force", False))
    no_stage = bool(getattr(args, "no_stage", False))
    return lifecycle.complete(
        args.ticket_id,
        yes_spawned=yes_spawned,
        skip_body_check=skip_body_check,
        force=force,
        no_stage=no_stage,
        as_agent=getattr(args, "as_agent", None),
        unmerged_ok=getattr(args, "unmerged_ok", None),
    )


def execute_close(args: argparse.Namespace, version: str) -> int:
    """
    關閉 Ticket - 問題已在其他 Ticket 一併解決

    必填參數：
    - --resolved-by：解決此問題的 Ticket ID
    - --reason：close_reason 枚舉（PC-090 C1，六種合法值）

    選填參數：
    - --reason-note：關閉原因補充說明
    - --retrospective：回顧式補填模式，允許 reason=unknown（PC-090 C4）
    """
    resolved_by = args.resolved_by
    reason_code = getattr(args, "reason", "") or ""
    reason_note = getattr(args, "reason_note", "") or ""
    retrospective = bool(getattr(args, "retrospective", False))
    lifecycle = TicketLifecycle(version)
    unblocked_paths: List[str] = []
    rc = lifecycle.close(
        args.ticket_id,
        resolved_by,
        reason_code,
        reason_note=reason_note,
        retrospective=retrospective,
        unblocked_paths=unblocked_paths,
    )
    return _commit_lifecycle_write(
        "close", version, args.ticket_id, rc, extra_paths=unblocked_paths
    )


def execute_release(args: argparse.Namespace, version: str) -> int:
    """
    釋放 Ticket - 函式包裝層（向後相容）

    使用 TicketLifecycle 物件執行實際操作。
    """
    lifecycle = TicketLifecycle(version)
    rc = lifecycle.release(args.ticket_id)
    return _commit_lifecycle_write("release", version, args.ticket_id, rc)
