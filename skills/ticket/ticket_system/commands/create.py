"""
Ticket create 命令模組

負責建立新的 Atomic Ticket。
"""
# 防止直接執行此模組
if __name__ == "__main__":
    from ..lib.messages import print_not_executable_and_exit
    print_not_executable_and_exit()



import argparse
import logging
import re
import sys
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

from ticket_system.constants import BACKLOG_VERSION, PRIORITY_LEVELS, TICKET_TYPES
from ticket_system.lib.git_utils import EXIT_AUTO_COMMIT_FAILED
from ticket_system.lib.list_args import (
    expand_list_arg,
    pipe_separated_items,
    pipe_separator_hint,
)
from ticket_system.lib.ticket_loader import (
    get_tickets_dir,
    save_ticket,
    load_ticket,
    resolve_version,
    get_ticket_path,
)
from ticket_system.lib.version import suggest_version_for_ticket
from ticket_system.lib.ticket_validator import extract_version_from_ticket_id
from ticket_system.lib.terminal_parent_guard import terminal_parent_hint
from ticket_system.lib.sibling_predecessor_guard import check_sibling_predecessors
from ticket_system.lib.messages import (
    ErrorEnvelope,
    ErrorMessages,
    WarningMessages,
    InfoMessages,
    format_error,
    format_warning,
    format_info,
)
from ticket_system.lib.command_lifecycle_messages import (
    CreateMessages,
    format_msg,
)
from ticket_system.lib.command_tracking_messages import (
    CreateCollisionMessages,
    TrackMessages,
)
from ticket_system.lib.ambiguous_prefix import register_ambiguous_prefix
from ticket_system.lib.acceptance_parser import parse_acceptance_items
from ticket_system.lib.ticket_id_allocator import (
    resolve_id_prefix_version,
    resolve_ticket_id_and_wave,
)
from ticket_system.lib.field_validators import (
    build_decision_tree_path,
    check_when_blocked_by_consistency,
    directory_declaration_warnings,
    missing_where_paths,
    resolve_reference_version,
    validate_blocked_by_references,
    validate_discovered_during_arg,
    validate_portable_issue_gate,
    validate_source_ticket_arg,
    validate_version_scope_gate,
    validate_where_files,
)
from ticket_system.lib.topic_inference import (
    NO_TOPIC,
    infer_topic,
    requires_topic_assignment,
    validate_topic_selection,
)
from ticket_system.lib.constants import (
    DEFAULT_PRIORITY,
    DEFAULT_HOW_TASK_TYPE,
    DEFAULT_UNDEFINED_VALUE,
)
from ticket_system.lib import dedup_runner
from ticket_system.lib.file_conflict import no_write_entry_hint
from ticket_system.lib.tdd_sequence import suggest_tdd_sequence
from ticket_system.lib.ticket_builder import (
    TicketConfig,
    create_ticket_frontmatter,
    create_ticket_body,
    insert_dedup_record,
    ticket_id_in_use,
    update_parent_children,
    update_source_spawned_tickets,
    validate_create_checklist,
)
from ticket_system.lib.file_lock import create_id_allocation_lock
from ticket_system.lib.duplicate_detector import (
    detect_in_progress_groups,
    enforce_blocking_duplicate,
    print_similar_tickets,
    _find_blocking_duplicate,
)
from ticket_system.lib.create_reporter import print_create_checklist
from ticket_system.lib.ana_coupling_hint import (
    hint_blocked_by_ana,
    hint_frozen_version_ana_parent,
    hint_parent_is_ana,
)









def _print_in_progress_group_hint(
    version: str, wave: Optional[int], new_ticket_id: str
) -> None:
    """印出 in_progress group 提示（不阻擋）。

    若新 ticket 自身即為某 group 的子（ID 前綴匹配），跳過提示避免噪音。
    """
    groups = detect_in_progress_groups(version, wave)
    if not groups:
        return

    for group in groups:
        gid = group.get("id") or ""
        if gid and new_ticket_id.startswith(gid + "."):
            return

    print()
    for group in groups:
        gid = group.get("id", "<unknown>")
        children_count = len(group.get("children") or [])
        print(
            f"  → 偵測到 in_progress group：{gid} "
            f"({children_count} children)。是否該 --parent {gid}？"
        )




def _inherit_parent_who(parent_ticket: Optional[Dict[str, Any]]) -> str:
    """從 parent ticket 取 who.current，相容舊字串格式。

    舊 ticket（v0.16/v0.17 早期）who 為字串；新格式為 dict {current, history}。
    型別防護策略：dict 走 .get("current")、str 直接使用、None/缺失 fallback "pending"。
    """
    if not parent_ticket:
        return "pending"
    who = parent_ticket.get("who")
    if isinstance(who, dict):
        return who.get("current") or "pending"
    if isinstance(who, str) and who:
        return who
    return "pending"


def _inherit_parent_where_layer(parent_ticket: Optional[Dict[str, Any]]) -> str:
    """從 parent ticket 取 where.layer，相容舊字串格式。

    舊 ticket where 為字串（即 layer 描述），新格式為 dict {layer, files}。
    型別防護策略：dict 走 .get("layer")、str 直接使用、None/缺失 fallback DEFAULT_UNDEFINED_VALUE。
    """
    if not parent_ticket:
        return DEFAULT_UNDEFINED_VALUE
    where = parent_ticket.get("where")
    if isinstance(where, dict):
        return where.get("layer") or DEFAULT_UNDEFINED_VALUE
    if isinstance(where, str) and where:
        return where
    return DEFAULT_UNDEFINED_VALUE






def _parse_cli_args_to_config(
    args: argparse.Namespace,
    version: str,
    ticket_id: str,
    wave: int,
    tdd_result: Any,
) -> Optional[TicketConfig]:
    """Step 2: CLI 參數轉換為 TicketConfig。

    Args:
        args: 命令行參數
        version: 版本號
        ticket_id: 已解析的 Ticket ID
        wave: Wave 編號
        tdd_result: TDD 序列建議結果

    Returns:
        TicketConfig 或 None（失敗）
    """
    # 處理 where_files
    where_files = expand_list_arg(args.where_files)

    if pipe_separated_items(where_files):
        trailing = f' --where-layer "{args.where_layer}"' if args.where_layer else ""
        if args.version:
            trailing += f" --version {args.version}"
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_where_files",
            errno="WHERE_PIPE_SEPARATOR",
            hint=pipe_separator_hint(where_files, "--where-files", trailing),
        )))
        return None

    # 驗證路徑 token：reject 非路徑髒值（如 src=.claude/x、layer=core）。
    # 髒值若寫入 where.files 會致下游派發路徑分類誤判，故前置攔下。
    where_errors = validate_where_files(where_files)
    if where_errors:
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_where_files",
            errno="INVALID_WHERE_FILE_TOKEN",
            hint="--where 含非路徑 token（key=value 前綴髒值），請改用純路徑：\n"
            + "\n".join(f"  - {e}" for e in where_errors),
        )))
        return None

    # 目錄級 where.files 宣告 WARNING（PC-BAL-040）：建票時檔案未必可知，
    # 故此層僅警告非硬擋（硬擋在 `ticket track dispatch`，見 track_dispatch.py）。
    for warning in directory_declaration_warnings(where_files, args.type or "IMP"):
        print(warning)

    # where.files 路徑存在性 WARNING：建票時新檔案的 where 宣告合法
    # （如尚未建立的測試檔），故此層僅警告不阻擋。
    from ticket_system.lib.paths import get_project_root

    for missing in missing_where_paths(get_project_root(), where_files):
        print(format_warning(
            CreateMessages.WHERE_PATH_NOT_FOUND_WARNING,
            path=missing,
        ))

    # 可攜問題分流硬閘門：where.files 全數落在 .claude/ 下時，須先查重並
    # 附查重結論（--dedup-checked）才放行，否則阻擋建票（詳見
    # validate_portable_issue_gate docstring）。
    dedup_checked = getattr(args, "dedup_checked", None)
    dedup_keywords = getattr(args, "dedup_keywords", None)
    if not validate_portable_issue_gate(where_files, dedup_checked, dedup_keywords):
        return None

    # 處理 blocked_by
    blocked_by = expand_list_arg(args.blocked_by)

    # 處理 related_to
    related_to = expand_list_arg(args.related_to)

    # 處理 acceptance（支援多次 --acceptance 和分隔符拆條 + 反斜線跳脫 + 拆條警告）
    acceptance = None
    if args.acceptance:
        acceptance, accept_warnings = parse_acceptance_items(args.acceptance)
        for warning in accept_warnings:
            print(warning, file=sys.stderr)

    # 識別任務類型
    ticket_type = args.type or "IMP"

    # 建立決策樹路徑
    try:
        decision_tree_path = build_decision_tree_path(
            entry=args.decision_tree_entry,
            decision=args.decision_tree_decision,
            rationale=args.decision_tree_rationale,
            is_child=bool(args.parent),
            ticket_type=ticket_type,
        )
    except ValueError:
        return None

    # 如果是子任務，載入父 Ticket 以繼承欄位
    parent_ticket: Optional[Dict[str, Any]] = None
    if args.parent:
        parent_ticket = load_ticket(
            extract_version_from_ticket_id(args.parent) or version, args.parent
        )

    # 若有 TDD Phase 順序，取第一個 Phase 作為初始階段
    tdd_phase = tdd_result.phases[0] if tdd_result.phases else None

    # PC-018: why 必填（DOC 類型豁免）。不在此提前退出——統一交給
    # _validate_create_checklist 與 when/who/how_strategy 等缺漏一次列全，
    # 避免分批報錯造成多輪試錯
    why_value = args.why or (parent_ticket.get("why") if parent_ticket else DEFAULT_UNDEFINED_VALUE)

    return {
        "ticket_id": ticket_id,
        "version": version,
        "wave": wave,
        "title": args.title or f"{args.action} {args.target}",
        "ticket_type": ticket_type,
        "priority": args.priority or DEFAULT_PRIORITY,
        "who": args.who or _inherit_parent_who(parent_ticket),
        "what": args.what or f"{args.action} {args.target}",
        "when": args.when or DEFAULT_UNDEFINED_VALUE,
        "where_layer": args.where_layer or _inherit_parent_where_layer(parent_ticket),
        "where_files": where_files,
        "why": why_value,
        "how_task_type": args.how_type or DEFAULT_HOW_TASK_TYPE,
        "how_strategy": args.how_strategy or DEFAULT_UNDEFINED_VALUE,
        "parent_id": args.parent,
        "blocked_by": blocked_by if blocked_by else None,
        "related_to": related_to if related_to else None,
        "source_ticket": args.source_ticket,
        "discovered_during": getattr(args, "discovered_during", None),
        "scope_blocker": getattr(args, "scope_blocker", None) or None,
        "coordination": bool(getattr(args, "coordination", False)),
        # 紀錄文字寫的是「--dedup-checked none」，僅 none 時寫入
        "dedup_keywords": (
            getattr(args, "dedup_keywords", None)
            if (getattr(args, "dedup_checked", None) or "").strip().lower() == "none"
            else None
        ) or None,
        "acceptance": acceptance,
        "tdd_phase": tdd_phase,
        "tdd_stage": tdd_result.phases,
        "decision_tree_path": decision_tree_path,
    }


def _related_ids(config: TicketConfig) -> frozenset:
    """本票明示關聯、重複偵測應略過的票號（來源票、父票）。

    discovered_during 不在此列：它表示跨主題的發現，仍須比對。
    """
    candidates = (config.get("source_ticket"), config.get("parent_id"))
    return frozenset(ticket_id for ticket_id in candidates if ticket_id)


def _validate_before_persist(
    version: str,
    ticket_id: str,
    config: TicketConfig,
    allow_duplicate: bool = False,
) -> bool:
    """驗證層：執行持久化前的所有驗證。

    負責：
    1. 驗證 blockedBy 存在性和循環依賴
    2. Tier 2 阻擋層：同窗口高相似度冪等防護（命中且未旁路時阻擋）
    3. Tier 1 警告層：when-blockedBy 一致性（僅警告不阻擋）

    Args:
        version: 版本號
        ticket_id: Ticket ID
        config: Ticket 配置
        allow_duplicate: --allow-duplicate 旁路 Tier 2 阻擋層

    Returns:
        True 表示驗證通過，False 表示驗證失敗
    """
    blocked_by = config.get("blocked_by")

    # 驗證 blockedBy 存在性
    if not validate_blocked_by_references(version, ticket_id, blocked_by):
        return False

    # 兄弟前驅數（ARCH-017）：以寫入後的 parent_id 與 blockedBy 判定
    sibling_hint = check_sibling_predecessors(
        ticket_id,
        blocked_by or [],
        config.get("parent_id"),
        lambda tid: load_ticket(resolve_reference_version(version, tid), tid),
        unchanged_note="本票未建立",
    )
    if sibling_hint:
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_blocked_by",
            errno="BLOCKED_BY_MULTI_SIBLING",
            hint=sibling_hint,
        )))
        return False

    # Tier 2 阻擋層：命中且未旁路 → 阻擋
    if not enforce_blocking_duplicate(
        version=version,
        new_title=config["title"],
        new_what=config["what"],
        new_ticket_id=ticket_id,
        allow_duplicate=allow_duplicate,
        related_ids=_related_ids(config),
    ):
        return False

    # Tier 1 警告層：when-blockedBy 一致性檢查（僅警告不阻擋）
    check_when_blocked_by_consistency(
        when=config.get("when"),
        blocked_by=blocked_by,
    )

    return True


# _validate_create_checklist 已下沉至 lib/ticket_builder.py（
# 三建票路徑共用驗證邏輯，根除散落漂移 ARCH-020）。保留私有別名以向後相容
# 既有 import（tests/test_create_ux_merged_validation.py）與本檔呼叫鏈。
_validate_create_checklist = validate_create_checklist


def _suggest_field_value(field: str, ticket_type: str, action: str) -> str | None:
    """根據 ticket_type + action 推導缺失欄位的建議值。"""
    suggestions: dict[str, dict[str, str | None]] = {
        "who": {
            "ANA": "主線程",
            "DOC": "主線程",
            "IMP": "待派發",
            "ADJ": "待派發",
            "TST": "待派發",
            "RES": "主線程",
            "INV": "主線程",
        },
        "acceptance": {
            "ANA": "產出分析報告，含具體改進建議與 IMP spawn 規劃",
            "IMP": "測試通過 + 功能驗證",
            "DOC": "文件更新完成",
            "ADJ": "改善項目驗證通過",
        },
    }
    return suggestions.get(field, {}).get(ticket_type)


def _enforce_create_checklist(missing: List[str], force: bool,
                              ticket_type: str = "IMP", action: str = "") -> None:
    """將清單式驗證從 WARNING 升級為阻擋建立。

    根據缺失欄位清單與 --force 旗標決定行為：
    - 無缺失：直接 return（不阻擋）
    - 有缺失 + 未 --force：印錯誤訊息、建議值並 sys.exit(1)
    - 有缺失 + --force：印 WARNING 但允許繼續（保留快速建立逃生閥）

    缺失欄位附帶基於 type+action 的建議值，從「攔截」改為「攔截+引導」。

    Args:
        missing: _validate_create_checklist 回傳的缺失欄位清單
        force: 是否啟用 --force 跳過阻擋
        ticket_type: Ticket 類型（用於推導建議值）
        action: --action 參數值（用於推導建議值）
    """
    if not missing:
        return

    if force:
        print()
        print(format_warning("Create 清單驗證：以下欄位未填寫（已 --force 跳過阻擋）"))
        for field in missing:
            suggestion = _suggest_field_value(field, ticket_type, action)
            hint = f"  [建議] --{field.replace('.', '-')} \"{suggestion}\"" if suggestion else ""
            print(f"  - {field}{hint}")
        print()
        return

    print()
    print(format_error(ErrorEnvelope(
        component="create",
        action="enforce_checklist",
        errno="CHECKLIST_VALIDATION_FAILED",
        hint=f"以下欄位為必填（缺失將阻擋建立）: {', '.join(missing)}",
    )))
    for field in missing:
        suggestion = _suggest_field_value(field, ticket_type, action)
        if suggestion:
            print(f"  - {field}")
            print(f"    [建議] --{field.replace('.', '-')} \"{suggestion}\"")
        else:
            print(f"  - {field}")
    print()
    print(
        "請補齊上述欄位後重試。若需快速建立可加 --force 跳過此檢查"
        "（不建議用於正式 Ticket，後續仍需補齊以利交接）。"
    )
    print()
    sys.exit(1)


def _report_dry_run_preview(ticket_id: str, config: TicketConfig) -> None:
    """輸出 --dry-run 預覽訊息：會配到哪個 ticket_id、關鍵欄位為何，不落地。

    只列驗收（acceptance）與 why 兩個最常見的「使用者想預覽是否正確」欄位，
    其餘欄位可用 `ticket track full` 在真正建立後查看，避免預覽輸出過長。
    """
    print(f"[DRY-RUN] 將建立 Ticket: {ticket_id}（不落地，未寫入任何檔案）")
    print(f"   Title: {config.get('title')}")
    print(f"   Type: {config.get('ticket_type')}")
    print(f"   Why: {config.get('why')}")
    acceptance = config.get("acceptance") or []
    if acceptance:
        print("   Acceptance:")
        for item in acceptance:
            print(f"     - {item}")


# 防護類 hook 票的四條 acceptance 模板（label 對應 hook_protection_acceptance_checker
# 的 _CATEGORY_KEYWORDS，第四條對應 how.strategy 的盤點表）。文字刻意避開 gate
# 關鍵詞，使未填的模板本身不會讓 gate 通過；<待填> 為佔位。
#
# 佔位符以「<待填：」起頭、「>」結尾，內含改寫指引與該項證據的形式與位置；
# 前綴（佔位符之前）只留穩定的條目名稱，不放說明性括號（改寫者會刪，使前綴比對失準）。
#（須為純字面常數：hooks 測試以 ast.literal_eval 讀取，不可用 f-string 或變數）
_HOOK_ACCEPTANCE_TEMPLATES = (
    ("本 session 實地觸發確認",
     "[ ] 當次執行環境下的觸發驗證結果：<待填：以 ticket track set-acceptance <id> "
     "--edit <編號> 改寫本條，勾選不算填寫；"
     "證據寫在 Test Results 或 Solution，貼 hook-logs/ 日誌行引文，"
     "且須證明修改點有執行，擇一：只有修改後分支才會產生的日誌行或輸出；"
     "或同一輸入跑修改前與修改後版本、兩者輸出不同並列出差異"
     "；或本票宣告行為不變時，以同一組輸入（至少含一個會觸發判定的輸入）"
     "跑修改前與修改後版本、兩者輸出相同，並附修改後版本的檔案路徑與 git hash-object 值"
     "（fixture 建置要件與先跑修改前版本的步驟見 "
     ".claude/references/hook-system-operations.md〈執行期驗證的 fixture 建置要件〉）。"
     "入口、提取票號、讀票等每次都寫的行，以及修改點之前提前回傳的判定行，不算證據>"),
    ("liveness 驗證方式",
     "[ ] 載入與執行的確認方式：<待填：以 ticket track set-acceptance <id> "
     "--edit <編號> 改寫本條，勾選不算填寫；"
     "證據寫在 Test Results 或 Solution，貼 hook-logs/ 引文或 hook 存活查詢輸出（含「解析名稱:」）>"),
    ("失敗語意（fail-open/fail-closed）",
     "[ ] 異常時的放行或阻擋行為：<待填：以 ticket track set-acceptance <id> "
     "--edit <編號> 改寫本條，勾選不算填寫；"
     "證據寫在 Test Results 或 Solution，明寫放行或阻擋並附「觸發條件：」>"),
    ("產生路徑盤點結果",
     "[ ] 產生路徑盤點表已寫入 how.strategy：<待填：以 ticket track set-acceptance <id> "
     "--edit <編號> 改寫本條，勾選不算填寫；"
     "盤點表須併入 how.strategy，gate 不讀 Solution；"
     "表頭| 產生路徑 | 是否覆蓋 | 未覆蓋原因 |，下一行為分隔列，"
     "資料列如| <路徑> | 是 | |，是否覆蓋欄只寫是或否>"),
)
_PATH_INVENTORY_LABEL = "產生路徑盤點結果"

# 建票端視為已具備該類別的同義詞。只放建票端：gate 對「字面命中但無證據」
# 的類別會放行，加進 gate 會讓實地觸發的證據要求失效。
_COVERED_SYNONYMS = {
    "本 session 實地觸發確認": ("觸發驗證",),
    "liveness 驗證方式": ("載入與執行確認", "載入確認"),
    "失敗語意（fail-open/fail-closed）": ("異常時放行", "異常時阻擋"),
}


def _load_hook_protection_checker() -> Any:
    """匯入 hook 防護 checker 模組；失敗時雙通道記錄並回傳 None（不帶模板）。"""
    try:
        import importlib
        hooks_dir = Path(__file__).resolve().parents[4] / "hooks"
        if str(hooks_dir) not in sys.path:
            sys.path.insert(0, str(hooks_dir))
        return importlib.import_module(
            "acceptance_checkers.hook_protection_acceptance_checker"
        )
    except Exception as exc:  # noqa: BLE001 — 降級：不帶模板，但必須可見
        sys.stderr.write(
            f"[WARNING] _load_hook_protection_checker: 無法匯入 hook 防護 checker，"
            f"略過 acceptance 模板帶入：{exc}\n"
        )
        return None


def _strip_checkbox(item: str) -> str:
    """去除條目開頭的核取框（[ ]／[x]／[X]）與空白。"""
    return re.sub(r"^\s*\[[ xX]\]\s*", "", item)


_PATH_INVENTORY_FORMAT_HINT = (
    "gate 接受的格式（ticket-body-schema.md「防護類 hook ticket 額外 acceptance」節）：\n"
    "  - 表頭須含「產生路徑」欄與含「覆蓋」字樣的欄，表頭下一行緊接分隔列\n"
    "  - 覆蓋欄每列只接受「是」或「否」，至少一列資料\n"
    "  | 產生路徑 | 是否覆蓋 | 未覆蓋原因 |\n"
    "  |---------|---------|-----------|\n"
    "  | <路徑> | 是 | |\n"
)


def _has_table_missing_inventory_header(checker: Any, text: str) -> bool:
    """有含「覆蓋」欄的表格，但表頭不含「產生路徑」（gate 判為 absent）。"""
    lines = text.split("\n")
    for i in range(len(lines) - 1):
        stripped = lines[i].strip()
        if not stripped.startswith("|"):
            continue
        if checker._INVENTORY_HEADER_MARKER in stripped:
            continue
        if checker._COVERAGE_HEADER_MARKER not in stripped:
            continue
        if checker._TABLE_SEPARATOR_ROW_RE.match(lines[i + 1].strip()):
            return True
    return False


def describe_path_inventory_problem(checker: Any, how_strategy: str) -> Optional[str]:
    """回傳 how.strategy 盤點表的格式問題警告；無問題（含無表）回傳 None。

    判定沿用 gate 的 parse_path_inventory_table，使建票端與完成端接受範圍一致：
      - failed：表格存在但覆蓋欄缺失、值非「是／否」或無資料列，
        gate 會略過計數（fail-open），盤點結果不被記錄
      - absent 且有含「覆蓋」欄的表格：表頭缺「產生路徑」，gate 判為無表並阻擋 complete
    """
    text = how_strategy or ""
    status = checker.parse_path_inventory_table(text).status
    if status == "failed":
        reason = (
            "盤點表存在但格式不符（缺「覆蓋」欄、覆蓋值非「是／否」或無資料列），"
            "acceptance-gate 會略過本項計數"
        )
    elif status == "absent" and _has_table_missing_inventory_header(checker, text):
        reason = (
            "how.strategy 有含「覆蓋」欄的表格，但表頭缺「產生路徑」，"
            "acceptance-gate 會判為無盤點表並阻擋 complete"
        )
    else:
        return None
    return f"[WARNING] 產生路徑盤點表：{reason}\n{_PATH_INVENTORY_FORMAT_HINT}"


def apply_hook_acceptance_template(
    where_files: List[str],
    acceptance: Optional[List[str]],
    how_strategy: str = "",
    ticket_type: Optional[str] = "IMP",
) -> tuple:
    """where 觸及 hook 本體時，於 acceptance 追加缺少類別的模板。

    要不要帶模板由 gate 的 ``requires_hook_evidence`` 判定（票型與寫入集）。
    前三類另以 ``_COVERED_SYNONYMS`` 認定既有條目已具備。第四條（產生路徑
    盤點）只看 how_strategy 內是否有盤點表
    （parse_path_inventory_table 非 absent/no_separator）。

    Returns:
        (新 acceptance 清單, 是否觸及 hook 範圍)。未觸及、票型不適用或
        checker 不可用時原樣回傳 acceptance 與 False。已含對應類別的條目
        不重複追加。
    """
    checker = _load_hook_protection_checker()
    if checker is None:
        return acceptance, False
    frontmatter = {"type": ticket_type, "where": {"files": where_files or []}}
    if not checker.requires_hook_evidence(frontmatter, logging.getLogger(__name__)):
        return acceptance, False

    current = list(acceptance or [])
    text = "\n".join(str(item) for item in current)
    plain_text = "\n".join(_strip_checkbox(str(item)) for item in current)
    missing = {
        label
        for label in checker._missing_categories(text)
        if not any(word in text for word in _COVERED_SYNONYMS.get(label, ()))
    }
    inventory = checker.parse_path_inventory_table(how_strategy or "")
    problem = describe_path_inventory_problem(checker, how_strategy)
    if problem:
        # CLI 經 Bash 執行，stderr 與 stdout 同樣回到模型；用 stderr 與錯誤通道一致
        sys.stderr.write(problem)
    if inventory.status in ("absent", "no_separator"):
        missing.add(_PATH_INVENTORY_LABEL)
    for label, template in _HOOK_ACCEPTANCE_TEMPLATES:
        # 模板文字刻意避開 gate 關鍵詞，_missing_categories 看不見已帶入的模板，
        # 故以模板前綴（<待填> 之前）比對既有條目，不論有無填寫皆視為已帶入。
        # 呼叫端傳入的條目可能尚未補核取框，兩側皆去框後再比對。
        prefix = _strip_checkbox(template.split("<待填")[0])
        if label in missing and prefix not in plain_text:
            current.append(template)
    return current, True


def withdraw_unfilled_hook_templates(acceptance: Optional[List[str]]) -> tuple:
    """移除仍含佔位的 hook 範本條目，回傳 (新清單, 移除條數)；已改寫者保留。"""
    prefixes = tuple(
        _strip_checkbox(template.split("<待填")[0])
        for _, template in _HOOK_ACCEPTANCE_TEMPLATES
    )
    current = list(acceptance or [])
    kept = [
        item
        for item in current
        if not (
            _strip_checkbox(str(item)).startswith(prefixes) and "<待填" in str(item)
        )
    ]
    return kept, len(current) - len(kept)


def print_hook_ticket_reminder() -> None:
    """印出 dispatch 同款的 hook 票必含項提醒。"""
    from ticket_system.lib.dispatch_skeleton import HOOK_TICKET_REMINDER

    print(HOOK_TICKET_REMINDER)


def _build_and_save_ticket(
    version: str,
    ticket_id: str,
    config: TicketConfig,
) -> Dict[str, Any]:
    """持久化層：建構並儲存 Ticket。

    負責：
    1. 建立 Ticket frontmatter 和 body
    2. 建立相應目錄
    3. 儲存 Ticket 到檔案系統

    Args:
        version: 版本號
        ticket_id: Ticket ID
        config: Ticket 配置

    Returns:
        Dict[str, Any]: 建立的 Ticket 物件
    """
    frontmatter = create_ticket_frontmatter(config)
    body = create_ticket_body(
        frontmatter["what"],
        frontmatter["who"]["current"],
        frontmatter.get("type", ""),
    )
    body = insert_dedup_record(
        body, config.get("dedup_keywords"), config.get("dedup_outcome")
    )
    ticket = frontmatter.copy()
    ticket["_body"] = body

    tickets_dir = get_tickets_dir(version)
    tickets_dir.mkdir(parents=True, exist_ok=True)
    ticket_path = get_ticket_path(version, ticket_id)

    # 落盤前存在性檢查：create 只能新增，不可覆寫既有 ticket。get_next_seq
    # 的三來源聯集（本地 ∪ main ref ∪ sibling worktree）理論上保證 candidate
    # 不撞已知來源，但掃描完成到落盤之間仍有極短時間窗，且降級分支（sibling
    # worktree 掃描失敗 / 非 git 環境鎖亦降級）下該保證會弱化。此處作最後一道
    # 防線：若目標路徑已存在，一律拒絕覆寫並清楚報錯，不靜默覆寫既有內容
    # （quality-baseline 規則 4：異常必須可觀測）。顯式 --seq 模式已在更早的
    # resolve_ticket_id_and_wave 檢查過存在性，故此處命中只會是 auto-seq
    # 計算出撞號候選值（並行 create race 的殘跡）。
    # 全域存在性：票 migrate 後 ID 不變、檔案在其他版本目錄，ticket_path 查不到
    if ticket_path.exists() or ticket_id_in_use(ticket_id):
        sys.stderr.write(
            f"[ERROR] _build_and_save_ticket: ticket {ticket_id} 目標路徑已存在"
            f"（{ticket_path}），拒絕覆寫。可能為並行 create 撞號（跨 worktree /"
            f"跨 session），請以 --seq 指定其他序號重試\n"
        )
        raise FileExistsError(
            f"Ticket {ticket_id} 已存在於 {ticket_path}，create 拒絕覆寫既有 ticket"
        )

    save_ticket(ticket, ticket_path)

    # 落盤後驗證：確認檔案確實寫入預期路徑。
    # 事件中出現「記錄平面幻影但世界平面無檔案落盤」，此驗證使
    # 落盤失敗成為顯性錯誤而非靜默成功（規則 4：異常可觀測）。
    if not ticket_path.exists():
        sys.stderr.write(
            f"[ERROR] _build_and_save_ticket: ticket {ticket_id} save_ticket 後 "
            f"檔案不存在於預期路徑 {ticket_path}（落盤驗證失敗）\n"
        )
        raise FileNotFoundError(
            f"Ticket {ticket_id} 落盤驗證失敗：{ticket_path} 不存在"
        )

    return ticket


def _bump_ticket_id(ticket_id: str) -> str:
    """遞增票號最後一段數字（根票 seq 或子票 child seq），直到未被占用。"""
    match = re.match(r"^(.*?)(\d+)$", ticket_id)
    if match is None:
        return ticket_id
    prefix, digits = match.group(1), match.group(2)
    number, width = int(digits), len(digits)
    candidate = ticket_id
    while ticket_id_in_use(candidate) or candidate == ticket_id:
        number += 1
        candidate = f"{prefix}{number:0{width}d}"
    return candidate


def _print_collision_envelope(hint: str) -> None:
    print(format_error(ErrorEnvelope(
        component=CreateCollisionMessages.COMPONENT,
        action=CreateCollisionMessages.ACTION,
        errno=CreateCollisionMessages.ERRNO,
        hint=hint,
    )))


def _run_dedup_outside_lock(
    args: argparse.Namespace,
    version: str,
    config: TicketConfig,
    placeholder_id: str,
) -> Optional[dedup_runner.DedupOutcome]:
    """執行 issue 查重；不需要查重時回傳 None。

    不查重：無關鍵字、--dry-run、或預查已知會被 Tier 2 擋下（阻擋訊息由鎖內的
    enforce_blocking_duplicate 輸出）。
    """
    keywords = config.get("dedup_keywords")
    if not keywords or getattr(args, "dry_run", False):
        return None
    if not getattr(args, "allow_duplicate", False) and _find_blocking_duplicate(
        version, config["title"], config["what"], placeholder_id, _related_ids(config)
    ):
        return None
    return dedup_runner.run_dedup(keywords)


def _prepare_config_outside_lock(
    args: argparse.Namespace, version: str
) -> Optional[TicketConfig]:
    """取得配號鎖之前：跑不依賴票號的檢查，通過後查重。

    查重耗時數十秒，放在鎖內會使各 session 建票互相等待。依賴票號或須讀最新
    票庫的檢查仍在鎖內。

    Returns:
        帶 dedup_outcome 的 TicketConfig（ticket_id 為占位值）；None 表示檢查
        未通過（訊息已輸出）。缺必填欄位時由 _enforce_create_checklist 直接結束。
    """
    if not args.parent and not args.wave:
        # 借配號函式輸出 MISSING_WAVE_PARAMETER；缺 wave 時它在掃描票號前即返回
        resolve_ticket_id_and_wave(args, version)
        return None
    if not validate_discovered_during_arg(args):
        return None
    # PC-073：互斥 → 格式 → 存在 → 狀態
    if not validate_source_ticket_arg(args):
        return None

    placeholder_id = f"{args.parent}.0" if args.parent else ""
    tdd_result = suggest_tdd_sequence(task_type=args.type or "IMP")
    config = _parse_cli_args_to_config(
        args, version, placeholder_id, args.wave, tdd_result
    )
    if config is None:
        return None
    if not validate_blocked_by_references(
        version, placeholder_id, config.get("blocked_by")
    ):
        return None

    # PROP-009 清單式欄位驗證
    ticket_type = config.get("ticket_type", "IMP")
    _enforce_create_checklist(
        _validate_create_checklist(config, ticket_type),
        force=bool(getattr(args, "force", False)),
        ticket_type=ticket_type,
        action=config.get("action", ""),
    )

    config["dedup_outcome"] = _run_dedup_outside_lock(
        args, version, config, placeholder_id
    )
    return config


def _config_for_ticket_id(
    args: argparse.Namespace,
    version: str,
    ticket_id: str,
    wave: int,
    tdd_result: Any,
    prepared: Optional[TicketConfig],
) -> Optional[TicketConfig]:
    """配號後組出設定：有 prepared 時只代入票號與 wave，否則由 CLI 參數解析。"""
    if prepared is not None:
        return {**prepared, "ticket_id": ticket_id, "wave": wave}
    return _parse_cli_args_to_config(args, version, ticket_id, wave, tdd_result)


def _persist_with_collision_retry(
    args: argparse.Namespace,
    version: str,
    ticket_id: str,
    wave: int,
    tdd_result: Any,
    prepared: Optional[TicketConfig] = None,
) -> int:
    """持久化並處理撞號：自動配號時撞號回 error envelope 並換號重試一次。

    顯式 --seq 不重試（尊重使用者指定）；重試仍撞即以 envelope 失敗並回傳 1。
    """
    config = _config_for_ticket_id(
        args, version, ticket_id, wave, tdd_result, prepared
    )
    if config is None:
        return 1
    try:
        return _persist_and_report(args, config, version, ticket_id, tdd_result)
    except FileExistsError as first:
        auto_seq = bool(args.parent) or args.seq is None
        if not auto_seq:
            _print_collision_envelope(format_msg(
                CreateCollisionMessages.EXPLICIT_SEQ_HINT,
                ticket_id=ticket_id, reason=first,
            ))
            return 1
        new_id = _bump_ticket_id(ticket_id)
        _print_collision_envelope(format_msg(
            CreateCollisionMessages.RETRY_HINT, ticket_id=ticket_id, new_id=new_id,
        ))
    args.resolved_ticket_id = new_id
    config = _config_for_ticket_id(
        args, version, new_id, wave, tdd_result, prepared
    )
    if config is None:
        return 1
    try:
        return _persist_and_report(args, config, version, new_id, tdd_result)
    except FileExistsError as second:
        _print_collision_envelope(format_msg(
            CreateCollisionMessages.FAILED_HINT, ticket_id=new_id, reason=second,
        ))
        return 1


def _update_parent_and_get_parent_info(
    args: argparse.Namespace,
    version: str,
    ticket_id: str,
) -> Optional[Dict[str, Any]]:
    """關係層：更新父 Ticket 並取得其資訊。

    負責：
    1. 若為子任務，更新父 Ticket 的 children 欄位
    2. 載入並回傳父 Ticket 資訊（用於並行分析）

    Args:
        args: 命令行參數（含 parent 欄位）
        version: 版本號
        ticket_id: 新建立的 Ticket ID

    Returns:
        父 Ticket 資訊（Dict）或 None（非子任務）
    """
    parent_info: Optional[Dict[str, Any]] = None

    if args.parent:
        if update_parent_children(version, args.parent, ticket_id):
            print(format_msg(CreateMessages.PARENT_UPDATED, parent_id=args.parent))
            parent_info = load_ticket(
                extract_version_from_ticket_id(args.parent) or version, args.parent
            )
        else:
            print(format_warning(
                WarningMessages.PARENT_UPDATE_FAILED,
                parent_id=args.parent,
                child_id=ticket_id
            ))

    return parent_info


def _report_creation_success(
    ticket_id: str,
    config: TicketConfig,
    args: argparse.Namespace,
    ticket: Dict[str, Any],
    parent_info: Optional[Dict[str, Any]],
    tdd_result: Any,
    ticket_path: str,
) -> None:
    """報告層：輸出建立成功的完整報告。

    負責：
    1. 輸出建立訊息（建立成功、檔案位置、任務類型）
    2. 輸出建立時檢查清單
    3. 輸出 TDD 順序建議
    4. 輸出並行分析結果（如適用）

    Args:
        ticket_id: Ticket ID
        config: Ticket 配置
        args: 命令行參數（含 parent 欄位）
        ticket: 新建立的 Ticket 物件
        parent_info: 父 Ticket 資訊（若為子任務）
        tdd_result: TDD 序列建議結果
        ticket_path: Ticket 檔案路徑
    """
    # 輸出建立訊息
    print(format_info(InfoMessages.TICKET_CREATED, ticket_id=ticket_id))
    print(format_msg(CreateMessages.TICKET_LOCATION, ticket_path=ticket_path))
    print(format_msg(CreateMessages.TASK_TYPE_LABEL, task_type=config["ticket_type"]))

    # 一律回報本次實際存入的驗收條數與逐條內容（不限分隔符拆條時），
    # 呼叫者對照自己輸入的預期條數即可當場發現摺疊（逗號、頓號等任何形態）
    stored_acceptance = ticket.get("acceptance") or []
    acceptance_preview = "\n".join(
        f"   {i + 1}. {item}" for i, item in enumerate(stored_acceptance)
    )
    print(format_msg(
        CreateMessages.ACCEPTANCE_STORED_REPORT,
        count=len(stored_acceptance),
        preview=acceptance_preview,
    ))

    used_default_acceptance = config.get("acceptance") is None
    print_create_checklist(
        ticket_id=ticket_id,
        ticket_type=config["ticket_type"],
        parent_id=args.parent,
        parent_info=parent_info,
        new_ticket=ticket,
        used_default_acceptance=used_default_acceptance,
        tdd_result=tdd_result,
    )


def _persist_and_report(
    args: argparse.Namespace,
    config: TicketConfig,
    version: str,
    ticket_id: str,
    tdd_result: Any,
) -> int:
    """Step 3: 協調層 — 驗證、持久化、更新關係、回報結果。

    協調四個子函式完成 Ticket 建立流程：
    1. 驗證層：檢查 blockedBy 和重複阻擋；通過後列出相近既有票
    2. 持久化層：建構並儲存 Ticket
    3. 關係層：更新父子關係
    4. 報告層：輸出建立報告

    Args:
        args: 命令行參數
        config: Ticket 配置
        version: 版本號
        ticket_id: Ticket ID
        tdd_result: TDD 序列建議結果

    Returns:
        0（成功）或 1（失敗）
    """
    # 步驟 1：驗證
    allow_duplicate = bool(getattr(args, "allow_duplicate", False))
    if not _validate_before_persist(version, ticket_id, config, allow_duplicate):
        return 1

    # 步驟 1.5：相近既有票清單（不阻擋），早於 --dry-run 返回與寫檔
    print_similar_tickets(
        version=version,
        title=config["title"],
        what=config["what"],
        where_files=config.get("where_files"),
        new_ticket_id=ticket_id,
        related_ids=_related_ids(config),
        dry_run=bool(getattr(args, "dry_run", False)),
    )

    # --dry-run：驗證層（清單驗證與步驟 1）全數跑完後即停止，不進入持久化/關係更新/
    # 報告層。預覽用途是「示範會建立什麼」而非「示範完整建立流程」，故只需
    # 回報 ticket_id + 關鍵欄位，不需模擬 print_create_checklist 的完整輸出。
    if bool(getattr(args, "dry_run", False)):
        _report_dry_run_preview(ticket_id, config)
        return 0

    # 步驟 1.8：where 觸及 hook 本體時帶入 acceptance 模板並印提醒。
    # config 的 acceptance 為 None 表示使用型別預設；觸及時需先展開預設再追加。
    base_acceptance = config.get("acceptance")
    if base_acceptance is None:
        from ticket_system.lib.ticket_builder import get_default_acceptance_criteria
        base_acceptance = get_default_acceptance_criteria(config["ticket_type"])
    new_acceptance, touches_hook = apply_hook_acceptance_template(
        config.get("where_files") or [], base_acceptance,
        str(config.get("how_strategy") or ""),
        ticket_type=config["ticket_type"],
    )
    if touches_hook:
        config["acceptance"] = new_acceptance
        print_hook_ticket_reminder()

    # 步驟 2：持久化
    ticket = _build_and_save_ticket(version, ticket_id, config)
    ticket_path = str(get_ticket_path(version, ticket_id))

    # auto-commit 呼叫已移至 execute() 內、Context Bundle 寫入
    # （_auto_extract_context_bundle_post_create）之後，使既有的那一筆 commit
    # 涵蓋完整內容；graceful degrade 與 worktree force-remove 防護說明見該處。

    # 步驟 3：更新關係
    parent_info = _update_parent_and_get_parent_info(args, version, ticket_id)

    # 步驟 3.5：更新 source 的 spawned_tickets（PC-073；與 --parent 互斥，兩者不會同時觸發）
    if args.source_ticket:
        if update_source_spawned_tickets(args.source_ticket, ticket_id):
            print(format_msg(
                CreateMessages.SOURCE_TICKET_UPDATED,
                source_id=args.source_ticket,
                new_id=ticket_id,
            ))
        else:
            print(format_warning(
                CreateMessages.SOURCE_UPDATE_FAILED,
                source_id=args.source_ticket,
            ))

    # 步驟 4：回報結果
    _report_creation_success(
        ticket_id=ticket_id,
        config=config,
        args=args,
        ticket=ticket,
        parent_info=parent_info,
        tdd_result=tdd_result,
        ticket_path=ticket_path,
    )

    # 步驟 4.5：指向 ANA 的耦合後果提示（寫 stdout，不影響 exit code）
    if args.parent:
        hint_parent_is_ana(version, args.parent, ticket_id)
        hint_frozen_version_ana_parent(
            version, args.parent, ticket_id, getattr(args, "scope_blocker", None)
        )
    hint_blocked_by_ana(version, config.get("blocked_by") or [], ticket_id)

    hint = no_write_entry_hint(ticket)
    if hint:
        print(hint)

    # 步驟 5：未帶 --parent 時提示 in_progress group
    if not args.parent:
        wave_for_hint = config.get("wave") if isinstance(config, dict) else None
        _print_in_progress_group_hint(version, wave_for_hint, ticket_id)

    return 0




def _verify_ticket_intact(version: str, ticket_id: str) -> bool:
    """重新讀取 ticket 判斷其是否仍完整（未因寫入失敗而受損）。

    繞過 process-scoped 快取（parser._ticket_cache）：save_ticket 只在
    成功寫入後才失效快取，寫入失敗的路徑不會失效，直接呼叫 load_ticket
    可能讀到快取住的舊值而非磁碟現況，掩蓋真正的受損狀態。先清該 ticket
    的快取鍵，確保讀到磁碟當下內容。

    load_ticket 對 0 byte / 無 frontmatter 檔案回傳 None，對 YAML 解析
    失敗回傳含 `_yaml_error` 的字典；兩者皆視為受損信號。
    """
    from ticket_system.lib import parser as _parser

    # 快取鍵須用 parser.get_ticket_path（parser.load_ticket 內部實際解析
    # 路徑時所綁定的同一個名稱），而非 ticket_loader/paths 各自獨立綁定
    # 的版本——三者在生產環境等價，但測試以 monkeypatch 個別替換路徑時
    # 只有前者保證與 parser.load_ticket 讀到的快取鍵一致，否則快取鍵不
    # 匹配、pop 不到目標鍵，讀到的仍是損毀前的舊快取值。
    try:
        ticket_path = _parser.get_ticket_path(version, ticket_id)
        _parser._ticket_cache.pop(str(ticket_path), None)
    except Exception:
        pass

    reloaded = _parser.load_ticket(version, ticket_id)
    if reloaded is None:
        return False
    if "_yaml_error" in reloaded:
        return False
    return True


def _auto_extract_context_bundle_post_create(
    version: str,
    ticket_id: str,
    quiet: bool = False,
    verbose: bool = False,
    json_output: bool = False,
) -> bool:
    """Create 後的 Context Bundle 自動抽取 wire-in。

    僅當 target ticket 具備 source_ticket / blocked_by / related_to 之一時才觸發。
    異常降級：任何例外都寫入 stderr traceback，不 re-raise（主流程不因此中斷）。

    設計依據：create-insert 虛擬碼規格；驗證失敗採 Non-raising（降級不拋錯，
    主流程不因 Context Bundle 抽取失敗而中斷）。

    Returns:
        bool: True 表示 ticket 檔案完整（抽取成功，或抽取失敗但票面未受
        影響）；False 表示抽取失敗且事後驗證票面已受損。呼叫端應據此決定
        退出碼與是否略過 auto-commit——不可無條件宣稱「不影響 ticket
        建立」而不驗證（先前的重複故障：連續四次寫入失敗把票面清空為
        0 byte，訊息仍宣稱無影響，且被 auto-commit 提交入庫）。
    """
    try:
        from ticket_system.lib.context_bundle_extractor import (
            extract_and_write_context_bundle,
            format_cli_summary,
            format_cli_summary_json,
        )
        from ticket_system.lib.ticket_loader import load_ticket

        target = load_ticket(version, ticket_id)
        if target is None:
            return True
        if not (
            target.get("source_ticket")
            or target.get("blocked_by")
            or target.get("blockedBy")
            or target.get("related_to")
            or target.get("relatedTo")
        ):
            return True

        result, _notes = extract_and_write_context_bundle(version, ticket_id)
        if json_output:
            print(format_cli_summary_json(result))
        else:
            print(format_cli_summary(result, quiet=quiet, verbose=verbose))
        return True
    except Exception:
        sys.stderr.write(traceback.format_exc())
        intact = _verify_ticket_intact(version, ticket_id)
        if intact:
            sys.stderr.write(
                "[Context Bundle] 抽取失敗，已重新讀取驗證 ticket 檔案完整"
                "未受影響\n"
            )
        else:
            sys.stderr.write(
                "[Context Bundle] 抽取失敗且 ticket 檔案已受損（重新讀取驗證"
                "失敗，內容可能已被截斷），請立即檢查 git diff 並視需要以 "
                "git checkout 還原\n"
            )
        return intact


def execute(args: argparse.Namespace) -> int:
    """執行 create 命令 — 協調四個步驟

    版本歸屬引導（建議版本 / VERSION_NOT_REGISTERED 檢查）僅對根票生效。
    子任務（--parent 存在）無條件繼承父票 version/wave，不受引導與註冊檢查
    影響（子票版本應與父票綁定，引導推導值可能未在 todolist
    註冊而導致子票建立 hard-fail）。
    """
    ticket_type = args.type or "IMP"
    action = args.action or ""
    is_child = bool(args.parent)
    user_specified_version = args.version is not None

    # 主題選取驗證：先於任何版本解析/持久化動作執行，拒絕不存在的主題名
    # 時直接中止，不建立任何 ticket。--new-topic 的實際寫入延後至建票
    # 成功後才執行（見 validate_topic_selection docstring）。
    topic, topic_error, new_topic_to_register = validate_topic_selection(args)
    topic_basis = None
    if topic_error:
        print(format_error(ErrorEnvelope(
            component="create",
            action="resolve_topic",
            errno="INVALID_TOPIC",
            hint=topic_error,
        )))
        return 1

    # 判準 S1/S2 自動推導：僅在三個顯式旗標皆未給時啟動，不改寫顯式選擇
    # （顯式優先是 Never break userspace 的要求）。
    # --no-topic 以 NO_TOPIC 哨兵表達，在此即短路推導：若改由推導後的
    # 報告分支攔截，旗標只能在推導本來就落空時生效，命中時反被覆蓋。
    if topic is NO_TOPIC:
        topic = None
    elif topic is None:
        topic, topic_basis = infer_topic(args)

    if is_child:
        # 子任務：version 無條件繼承父票，跳過版本歸屬引導與註冊檢查。
        # 優先從 --parent ticket ID 解析版本（父票版本為唯一權威來源），
        # 僅在 --parent 格式異常無法解析時才 fallback 至 resolve_version()。
        version = extract_version_from_ticket_id(args.parent)
        if not version:
            version = resolve_version(args.version)
        if not version:
            print(format_error(ErrorEnvelope(
                component="create",
                action="resolve_version",
                errno="VERSION_NOT_DETECTED",
                hint="無法從 --parent 解析版本號，請確認 --parent 格式正確",
            )))
            return 1
        # 父票已結案時拒絕：先於 ID 配置與任何寫入，不留下半成品子票
        terminal_hint = terminal_parent_hint(args.parent, load_ticket(version, args.parent))
        if terminal_hint:
            print(format_error(ErrorEnvelope(
                component="create",
                action="validate_parent",
                errno="PARENT_TERMINAL",
                hint=terminal_hint,
            )))
            return 1
    else:
        # 根票：版本歸屬引導：依來源票版本、type + action 建議目標版本
        # 明示 --version backlog 是「刻意不排版本」，不做版本歸屬引導與不符警告
        source_version = (
            extract_version_from_ticket_id(args.source_ticket)
            if args.source_ticket else None
        )
        suggestion = (
            None if args.version == BACKLOG_VERSION
            else suggest_version_for_ticket(
                ticket_type, action, source_version=source_version
            )
        )

        if user_specified_version:
            selection_basis = "使用者以 --version 指定"
        elif suggestion:
            args.version, selection_basis = suggestion
        else:
            selection_basis = "自動偵測的目前版本"

        version = resolve_version(args.version)
        if not version:
            print(format_error(ErrorEnvelope(
                component="create",
                action="resolve_version",
                errno="VERSION_NOT_DETECTED",
                hint=(
                    "無法自動偵測版本號。偵測規則：取 docs/todolist.yaml 的 versions 中"
                    "第一個 status: active 的版本，取不到時改取 docs/work-logs/ 下的最高版本目錄。"
                    "處置：以 --version 明確指定，或把目標版本在 todolist.yaml 標為 status: active"
                ),
            )))
            return 1

        print(format_info(
            "[版本] 選定 {version}（{basis}）",
            version=version,
            basis=selection_basis,
        ))

        # 版本歸屬 warning：用戶指定版本但與建議不符
        if suggestion and user_specified_version:
            suggested_ver, reason = suggestion
            if version != suggested_ver:
                print(format_warning(
                    "[版本歸屬引導] 指定版本 {version} 與建議版本 {suggested} 不符"
                    "（{reason}）。如有意為之請忽略此警告",
                    version=version,
                    suggested=suggested_ver,
                    reason=reason,
                ))

        # 驗證版本已在 todolist.yaml 中註冊（僅根票；子票版本繼承父票，無需重複驗證）
        from ticket_system.lib.version import (
            determine_fallback_version,
            is_version_registered,
            validate_version_registered,
        )
        is_valid, error_msg = validate_version_registered(version)
        if not is_valid:
            # 僅完全未註冊（非「已註冊但非 active」）時附加繞過指令：
            # 完全未註冊時使用者多半是被動詞分類誤導至錯誤版本，此時提供
            # 現成的 --version 候選值最有幫助；已註冊但非 active 的情境
            # 語意不同（版本存在但被關閉/尚未開始），不適用同一套推導。
            if not is_version_registered(version):
                fallback = determine_fallback_version(args.source_ticket)
                if fallback:
                    fallback_version, fallback_reason = fallback
                    error_msg = error_msg + ErrorMessages.VERSION_NOT_REGISTERED_FALLBACK_SUFFIX.format(
                        fallback_version=fallback_version,
                        fallback_reason=fallback_reason,
                    )
            print(format_error(ErrorEnvelope(
                component="create",
                action="validate_version",
                errno="VERSION_NOT_REGISTERED",
                hint=error_msg,
            )))
            return 1

        # 版本範圍凍結硬閘門（僅根票；子票繼承父票版本，屬已在範圍內
        # 工作的細分，不經此閘門）。--version 明示指向凍結版本仍須經過，
        # 避免習慣性繞過（詳見 validate_version_scope_gate docstring）。
        scope_blocker = getattr(args, "scope_blocker", None)
        if not validate_version_scope_gate(
            version,
            ticket_type,
            action,
            scope_blocker,
            coordination=bool(getattr(args, "coordination", False)),
        ):
            return 1

    # 不依賴票號的檢查與 issue 查重在鎖外執行
    prepared = _prepare_config_outside_lock(args, version)
    if prepared is None:
        return 1

    # IMP-072 方案 A：Step 1（ID 分配）到 Step 3（落盤）之間原本無鎖，跨
    # process / 跨 session 並行 create 會同讀相同 max seq 配出同一 ID，後寫者
    # 靜默覆寫前者。目錄級 fcntl lock 將整段臨界區序列化；lock 取得失敗時
    # graceful degradation（stderr warn + 無鎖續行），不阻斷單 process create。
    # 鎖定「票號前綴版本」的目錄：backlog 根票以 active 版本為前綴取號，須與該版本的
    # 一般 create 序列化，否則兩邊同讀相同 max seq。無前綴版本時（無 active）退回自身目錄，
    # 由 resolve_ticket_id_and_wave 報錯。
    lock_version = (
        version if args.parent else (resolve_id_prefix_version(version) or version)
    )
    with create_id_allocation_lock(get_tickets_dir(lock_version)):
        # Step 1: 解析版本和 Ticket ID
        resolved = resolve_ticket_id_and_wave(args, version)
        if resolved is None:
            return 1
        version, ticket_id, wave = resolved

        # 識別任務類型並取得 TDD 順序建議（需要在 Step 2 使用）
        ticket_type = args.type or "IMP"
        tdd_result = suggest_tdd_sequence(task_type=ticket_type)

        # Step 2 + 3: CLI 參數轉 TicketConfig、驗證、持久化、輸出；
        # 撞號時回 error envelope 並換號重試一次（換號後的票號寫回 args）
        rc = _persist_with_collision_retry(
            args, version, ticket_id, wave, tdd_result, prepared
        )
        ticket_id = getattr(args, "resolved_ticket_id", None) or ticket_id

    dry_run = bool(getattr(args, "dry_run", False))

    # 主題狀態回報：既有主題選取/新增不阻擋建票，僅於報告階段明確表示
    # 結果（已標記主題名 / 未指派），不寫入任何 ticket frontmatter 欄位。
    # 映射寫入（ticket_id -> topic）與 --new-topic 的主題名註冊皆延後至
    # 此（rc == 0 之後）才執行，避免建票失敗時已寫入 append-only 清單而
    # 留下孤兒主題或孤兒映射（修復缺口：原本只呼叫 append_topic 寫主題名
    # 清單，未寫入 ticket_id -> topic 映射，選定的主題不留下任何票與
    # 主題的關聯；append_assignment 內部已含冪等的 append_topic 呼叫，
    # 故 --new-topic 的主題名註冊亦一併由它完成，不再單獨呼叫）。
    # --dry-run 時 rc==0 但 ticket 從未落盤，主題映射寫入的對象是不存在的
    # ticket_id，故一併略過（與 Step 4 Context Bundle/auto-commit 同理）。
    # 旁路寫入的提交範圍：主題行以「HEAD + 該行」進同一提交（不整檔，避免吸入
    # 他人未提交的行）；來源票回填整檔進同一提交。
    topic_append_lines: dict = {}
    if rc == 0 and not dry_run:
        if topic:
            from ticket_system.lib.topic_assignments import (
                _assignments_path,
                append_assignment,
            )
            from ticket_system.lib.topic_registry import (
                _registry_path,
                append_topic,
            )
            try:
                # 先註冊主題名（append_assignment 內部的註冊隨後冪等跳過），
                # 才知道本次是否真的追加了 registry 行。
                if append_topic(topic):
                    topic_append_lines[str(_registry_path())] = f"{topic.strip()}\n"
                if append_assignment(ticket_id, topic):
                    topic_append_lines[str(_assignments_path())] = (
                        f"{ticket_id}\t{topic.strip()}\n"
                    )
            except Exception as exc:
                # 映射寫入失敗降級為非致命：ticket 已成功建立，不應因
                # side-channel 映射寫入失敗而回頭判定整體建票失敗
                # （observability-rules 規則 1：降級處理需可見）。
                sys.stderr.write(
                    f"[create] 主題映射寫入失敗（非致命，ticket {ticket_id} "
                    f"已建立）：{exc}\n"
                )
            if topic_basis:
                print(format_info(
                    "[主題] 依 {basis} 自動指派主題：{topic}"
                    "（已記錄於主題中央清單與票-主題映射，未寫入 ticket "
                    "frontmatter；如需更正可用 topic-backfill-assign --reassign 改派）",
                    basis=topic_basis,
                    topic=topic,
                ))
            else:
                print(format_info(
                    "[主題] 已標記主題：{topic}（已記錄於主題中央清單與"
                    "票-主題映射，未寫入 ticket frontmatter）",
                    topic=topic,
                ))
        elif getattr(args, "no_topic", False):
            print(format_info(
                "[主題] 未指派主題（--no-topic 明示不指派）",
            ))
        elif requires_topic_assignment(args):
            # 判準 S3：ANA 未歸屬會使其整串衍生票一併失明，訊息須說明後果
            # 而非僅陳述狀態。
            print(format_warning(
                "[主題] 未指派主題且無法自動推導。此票為 ANA 型（判準 S3），"
                "其衍生票會經上游繼承取得主題，未歸屬將使整串後續票不出現於"
                "任何主題分組。請以 --topic 或 --new-topic 指定，"
                "或以 --no-topic 明示不指派",
            ))
        else:
            print(format_warning(
                "[主題] 未指派主題且無法自動推導。未歸屬票不出現於主題分組的"
                "任何群組，需另查 runqueue 才找得到。請以 --topic 或 "
                "--new-topic 指定，或以 --no-topic 明示不指派",
            ))

    # Step 4：Context Bundle 自動抽取（post-persist enhancement）
    # --dry-run 時 ticket 未落盤，抽取與 auto-commit 的對象不存在，一併略過。
    ticket_intact = True
    commit_failed = False
    if rc == 0 and not dry_run:
        try:
            ticket_intact = _auto_extract_context_bundle_post_create(
                version,
                ticket_id,
                quiet=bool(getattr(args, "quiet", False)),
                verbose=bool(getattr(args, "verbose", False)),
                json_output=bool(getattr(args, "json_output", False)),
            )
        finally:
            # create 落盤後 auto-commit ticket md，與 append-log/set-acceptance
            # 同保護等級。順序調整為在 Context Bundle 寫入之後才 commit，使
            # 既有的那一筆 commit 涵蓋完整內容（含 Context Bundle 區塊），不
            # 新增第二次 commit。以 try/finally 包住 Context Bundle 抽取，
            # 確保即使該步驟拋出例外，commit 仍會執行。
            #
            # 根因：worktree 內 create 產出的 ticket md 若停留 untracked，
            # `git diff`/`git diff --staged` 皆偵測不到，分支合併不會帶入該
            # 檔案的任何內容（merge 只作用於已 commit 的物件，未 commit 的
            # index/working tree 狀態不隨 merge 傳遞），`git worktree remove
            # --force` 會連同該 worktree 目錄整個丟棄——「先 git add 再等下次
            # append-log 補 commit」不足以防護：force 移除不看 staged 與否，
            # 只看 committed 與否。故直接複用 _auto_commit_ticket_md 完整
            # add+commit，不僅 add。
            # graceful degrade：非 git repo / index.lock 競爭 / commit 失敗
            # → create 仍 exit 0 + stderr 警告，body 已由 save_ticket 落於
            # working tree。
            #
            # 票面受損時（ticket_intact=False）略過 auto-commit：commit
            # 一個已知受損的檔案等於把破壞永久寫入 git 歷史，且會誤導後續
            # 讀者以為此狀態是刻意的。改為留在 working tree 讓人工介入。
            if ticket_intact:
                ticket_path = str(get_ticket_path(version, ticket_id))
                from ticket_system.lib import git_utils
                extra_paths = _source_backfill_paths(args, ticket_id)
                try:
                    commit_result = git_utils.auto_commit_ticket_md_with_retry(
                        ticket_path, ticket_id, "Task Summary", operation="create",
                        extra_paths=extra_paths,
                        append_lines=topic_append_lines or None,
                    )
                    commit_status = commit_result["status"]
                    if commit_status == "not_git_repo":
                        sys.stderr.write(
                            "[create] auto-commit skipped（not_git_repo，非致命）；"
                            "ticket md 已保留 working tree，可手動 git commit 持久化。\n"
                        )
                    elif commit_status == "git_failed":
                        commit_failed = True
                        sys.stderr.write(_format_commit_failure_warning(
                            ticket_path, ticket_id,
                            str(commit_result.get("error") or ""),
                            int(commit_result.get("attempts") or 1),
                            related_paths=tuple(extra_paths),
                            appended_paths=tuple(topic_append_lines),
                        ))
                except Exception as exc:
                    commit_failed = True
                    sys.stderr.write(_format_commit_failure_warning(
                        ticket_path, ticket_id, f"{type(exc).__name__}: {exc}", 1,
                        related_paths=tuple(extra_paths),
                        appended_paths=tuple(topic_append_lines),
                    ))
            else:
                sys.stderr.write(
                    "[create] 偵測到 ticket 檔案受損，已略過 auto-commit 避免"
                    "將受損內容提交入庫；請人工檢查並修復後手動 git add + commit\n"
                )

    if not ticket_intact:
        # 票面已受損：即使前面步驟回報 rc == 0，最終退出碼仍須反映失敗，
        # 不可讓 CLI 以成功狀態結束（先前故障：訊息宣稱不影響、退出碼 0，
        # 連續四次相同失敗都被讀成成功）。
        rc = 1
    elif commit_failed and rc == 0:
        # 票已建但未入庫：以專用 exit code 反映，與建票失敗（1）區分。
        rc = EXIT_AUTO_COMMIT_FAILED

    return rc


def _format_commit_failure_warning(
    ticket_path: str, ticket_id: str, error: str, attempts: int,
    related_paths: tuple = (), appended_paths: tuple = (),
) -> str:
    """組出 auto-commit 最終失敗的可見警告：原因、鎖檔路徑、補救指令。"""
    from ticket_system.lib.git_ops import _lock_paths_from_error

    lock_paths = _lock_paths_from_error(error, str(Path(ticket_path).parent))
    lines = [
        f"[WARNING] [create] {ticket_id} 已建立但 auto-commit 失敗"
        f"（嘗試 {attempts} 次）；票檔保留在 working tree 尚未入庫，"
        f"exit code {EXIT_AUTO_COMMIT_FAILED}。",
        f"失敗原因：{error or '（git 未回報原因）'}",
    ]
    if lock_paths:
        lines.append("鎖檔路徑：" + "；".join(lock_paths))
        lines.append(
            "鎖檔處置：工具不會自動刪除鎖。先確認沒有任何 git 行程在執行"
            "（例如 `pgrep -lf git`），再依鎖檔內容與時間判斷是否為殘骸，"
            "確認後才可手動移除。"
        )
    lines.append(
        f"補救指令{'（鎖排除後）' if lock_paths else ''}，"
        "逐行執行（隔離索引提交；不要用裸 git commit）："
    )
    lines.extend(
        f"  {command}"
        for command in _remedy_commit_commands(
            ticket_path, ticket_id, related_paths, appended_paths
        )
    )
    return "\n".join(lines) + "\n"


def _remedy_commit_commands(
    ticket_path: str, ticket_id: str, related_paths: tuple, appended_paths: tuple
) -> list:
    """補救命令清單：新票、各關聯票、主題名清單各一行。

    關聯票不可併入新票那一行：track commit 以超出 where.files 拒絕。
    主題名清單檔 track commit 不收，故用 git add + git commit。
    """
    from ticket_system.lib.topic_registry import _registry_path

    registry = str(_registry_path())
    new_ticket_paths = [ticket_path, *(p for p in appended_paths if p != registry)]
    commands = [
        f"ticket track commit {ticket_id} "
        f"-m \"chore({ticket_id}): create Task Summary\" "
        f"-- {' '.join(new_ticket_paths)}"
    ]
    for related_path in related_paths:
        related_id = Path(related_path).stem
        commands.append(
            f"ticket track commit {related_id} "
            f"-m \"chore({related_id}): link {ticket_id}\" -- {related_path}"
        )
    if registry in appended_paths:
        commands.append(
            f"git add {registry} && "
            f"git commit -m \"chore({ticket_id}): register topic\""
        )
    return commands



def _source_backfill_paths(args: argparse.Namespace, ticket_id: str) -> list:
    """回填改到的關聯票 md 路徑，供併入 auto-commit。

    涵蓋 --source-ticket（spawned_tickets）與 --parent（children）兩種回填
    （兩者互斥）。回填在 execute 前段已落盤；此處只解析路徑。未指定、版本無法
    解析、檔案不存在或內容不含新票 ID（回填失敗，檔案無變更）的項目略過——
    納入無變更的檔案會使提交範圍自我驗證失敗、整批放棄。
    """
    paths: list = []
    for related_id in (getattr(args, "source_ticket", None), getattr(args, "parent", None)):
        if not related_id:
            continue
        related_version = extract_version_from_ticket_id(related_id)
        if related_version is None:
            continue
        related_path = get_ticket_path(related_version, related_id)
        try:
            backfilled = ticket_id in Path(related_path).read_text(encoding="utf-8")
        except OSError:
            continue
        if backfilled and str(related_path) not in paths:
            paths.append(str(related_path))
    return paths


# 縮寫歧義攔截已抽為共用 helper，泛化原 _AmbiguousHowAction。
# 共用 hint 文字常數，供 --how / --ho 等更短前綴共用同一提示（DRY）。
_HOW_AMBIGUOUS_HINT = (
    "--how 不是有效旗標，請使用完整旗標名："
    "--how-type（任務類型，如 Implementation / Analysis）"
    "或 --how-strategy（實作策略）"
)


def register(subparsers: argparse._SubParsersAction) -> None:
    """註冊 create 子命令"""
    parser = subparsers.add_parser(
        "create",
        help="建立新的 Atomic Ticket",
        epilog=(
            "範例:\n"
            "  ticket create --action 實作 --target 'SessionListPage 排序功能' --wave 3\n"
            "  ticket create --action 修復 --target 'ticket CLI 錯誤提示' --wave 3 --type ADJ\n"
            "  ticket create --action 分析 --target 'Monorepo 版本策略' --wave 1 --type ANA\n"
            "  ticket create --action 實作 --target '子任務描述' --parent <ticket-id>\n"
            "\n"
            "必填參數: --action（動詞）、--target（目標）\n"
            "根任務還需: --wave（Wave 編號）\n"
            "子任務需: --parent（父 Ticket ID，wave 和 seq 自動產生）"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument("--version", help="版本號（自動偵測）")
    parser.add_argument("--wave", type=int, required=False, help="Wave 編號（建立根任務時必須，子任務可省略）")
    parser.add_argument("--seq", type=int, help="序號（自動產生，子任務由 --parent 決定，通常不需指定）")
    parser.add_argument("--action", required=True, help=TrackMessages.ARG_CREATE_ACTION)
    parser.add_argument("--target", required=True, help=TrackMessages.ARG_CREATE_TARGET)
    parser.add_argument("--title", help="標題（預設: action + target）")
    parser.add_argument(
        "--type",
        choices=list(TICKET_TYPES),
        help="類型: IMP, ADJ, ANA, DOC（預設: IMP；TST/RES/INV 已收斂為歷史化石，新票不可用）",
    )
    parser.add_argument(
        "--priority",
        choices=PRIORITY_LEVELS,
        help="優先級: P0, P1, P2, P3（預設: P2）",
    )
    parser.add_argument("--who", help="執行代理人")
    parser.add_argument("--what", help="任務描述（預設: action + target）")
    parser.add_argument("--when", help="觸發時機")
    parser.add_argument(
        "--where-layer", help="架構層級: Domain, Application, Infrastructure, Presentation"
    )
    parser.add_argument("--where", "--where-files", dest="where_files", action="append", help="影響檔案（逗號分隔，如 'file1.py,file2.py'；可重複給）")
    parser.add_argument("--why", help="需求依據（IMP/ANA/ADJ 類型必填）")
    parser.add_argument(
        "--dedup-checked",
        dest="dedup_checked",
        help=(
            "可攜問題分流硬閘門的查重結論：where.files 全數落在 .claude/ 下時"
            "必填，值為命中的 issue 號（如 '#102'）或 'none'；僅給旗標不給"
            "結論仍阻擋建票"
        ),
    )
    parser.add_argument(
        "--dedup-keywords",
        dest="dedup_keywords",
        nargs="+",
        help=(
            "查重所用關鍵字（一至多組）：--dedup-checked none 時必填，"
            "逐字寫入新票 Problem Analysis〈查重紀錄〉供覆核"
        ),
    )
    parser.add_argument(
        "--scope-blocker",
        dest="scope_blocker",
        help=(
            "版本範圍凍結硬閘門的放行理由：目標版本 scope: frozen 時"
            "必填，須帶非空理由才放行；僅給旗標不給理由仍阻擋建票"
        ),
    )
    parser.add_argument(
        "--coordination",
        action="store_true",
        help="標記為協調票（frontmatter 寫入 coordination: true，供 multi-session-orchestration 消費）",
    )
    # --how / --ho 攔截：exact match 優先於縮寫展開，給友善提示
    #。--ho 為更短前綴同類誤打，
    # 共用同一中文提示（約束 2 落地：攔截而非懸而未決）。
    register_ambiguous_prefix(parser, "--how", _HOW_AMBIGUOUS_HINT)
    register_ambiguous_prefix(parser, "--ho", _HOW_AMBIGUOUS_HINT)
    parser.add_argument("--how-type", help="Task Type: Implementation, Analysis, etc.")
    parser.add_argument("--how-strategy", help="實作策略")
    parser.add_argument("--parent", help="父 Ticket ID（子任務序號自動產生，勿指定 --seq）")
    parser.add_argument(
        "--source-ticket",
        dest="source_ticket",
        help=(
            "衍生來源 Ticket ID（建立 spawned_tickets 衍生關係，與 --parent 互斥）；"
            "衍生項獨立排程，不阻擋 source complete（PC-073）"
        ),
    )
    parser.add_argument(
        "--discovered-during",
        dest="discovered_during",
        help=(
            "發現衍生來源 Ticket ID（記錄發現脈絡，與 --source-ticket 互斥）；"
            "與 --source-ticket 的差異：--source-ticket 是規劃衍生，會經 S1 判準"
            "繼承上游主題；--discovered-during 是執行中撞到的跨主題發現，"
            "上游主題與新票內容無關，S1 不觸發，主題仍可能經 S2 檔案叢集推導"
        ),
    )
    parser.add_argument(
        "--topic",
        help="指定既有主題名（須為主題中央清單既有名稱；未命中會列出既有主題名並拒絕）",
    )
    parser.add_argument(
        "--new-topic",
        dest="new_topic",
        help="以顯式旗標新增主題並指派給本票（--topic 僅能選既有主題，新增須用此旗標）",
    )
    parser.add_argument(
        "--no-topic",
        dest="no_topic",
        action="store_true",
        help="明示本票不指派主題（略過自動推導未命中時的警告；與 --topic / --new-topic 互斥）",
    )
    parser.add_argument("--blocked-by", action="append", help="依賴的 Ticket IDs（逗號分隔，如 'ID1,ID2'；可重複給）")
    parser.add_argument("--related-to", action="append", help="相關的 Ticket IDs（逗號分隔，如 'ID1,ID2'；可重複給）")
    parser.add_argument("--acceptance", action="append", help="驗收條件（多次 --acceptance 或 | 分隔，如 '條件A|條件B'）")
    # --decision-tree 攔截：撞 --decision-tree-entry/-decision/-rationale
    register_ambiguous_prefix(
        parser,
        "--decision-tree",
        "--decision-tree 不是有效旗標，請使用完整旗標名："
        "--decision-tree-entry（進入決策樹的層級）、"
        "--decision-tree-decision（做出的決策）"
        "或 --decision-tree-rationale（決策理由）",
    )
    parser.add_argument("--decision-tree-entry", help="進入決策樹的層級")
    parser.add_argument("--decision-tree-decision", help="做出的決策")
    parser.add_argument("--decision-tree-rationale", help="決策理由")
    parser.add_argument(
        "--quiet",
        dest="quiet",
        action="store_true",
        help="Context Bundle 抽取摘要單行輸出",
    )
    parser.add_argument(
        "--verbose",
        dest="verbose",
        action="store_true",
        help="Context Bundle 抽取摘要附欄位預覽",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="Context Bundle 抽取結果以 JSON 結構化輸出",
    )
    parser.add_argument(
        "--force",
        dest="force",
        action="store_true",
        help=(
            "跳過 PROP-009 清單式欄位驗證（5W1H/acceptance/decision_tree_path）"
            "的阻擋"
        ),
    )

    parser.add_argument(
        "--allow-duplicate",
        dest="allow_duplicate",
        action="store_true",
        help=(
            "旁路 Tier 2 同窗口高相似度阻擋層；"
            "用於失誤後刻意重建近似 Ticket 的合法情境"
        ),
    )

    parser.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help=(
            "驗證全部通過但不落地：不寫入 ticket 檔案、不更新父子/衍生關係、"
            "不寫主題映射、不抽取 Context Bundle、不 auto-commit。"
            "用於預覽會配到的 ticket_id 與關鍵欄位（文件示範建票用法時可用）"
        ),
    )

    parser.set_defaults(func=execute)
