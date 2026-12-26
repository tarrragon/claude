#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///

"""
Acceptance Gate Hook - 驗收流程完整引導（Orchestrator）

在 `ticket track complete` 執行前檢查並引導驗收流程。

功能：
- 監控 Bash 工具中的 ticket track complete 命令
- 協調 8 個獨立 checker 模組執行驗收檢查
- 生成 Hook 輸出（含 AskUserQuestion 場景提醒）

檢查項目（由 acceptance_checkers/ 模組執行）：
- 子任務完成度（阻塞）
- 驗收記錄（警告）
- ANA Ticket 後續 Ticket
- Error-pattern 衝突（Step 2.7）
- Error-pattern 新增（場景 #17）
- 5W1H 完整性
- Execution log 填寫
- 同 Wave pending sibling tickets（場景 #9）
- Ticket 規模（C1 移植）
- 檔案範圍職責邊界（C3 移植）
- 實驗器材殘留（阻擋）

Exit Code：
- 0 (EXIT_SUCCESS): 命令允許執行
- 2 (EXIT_BLOCK): 阻止執行（子任務未完成）
- 1 (EXIT_ERROR): Hook 執行錯誤

Hook 類型: PreToolUse
觸發時機: Bash 工具執行前，命令含 "ticket track complete" 或 "ticket track batch-complete"

使用方式:
    echo '{"tool_name":"Bash","tool_input":{"command":"ticket track complete <ticket-id>"}}' | python3 acceptance-gate-hook.py
"""

import sys
import json
import re
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional, Tuple, List, NamedTuple, TypedDict

# 加入 hook_utils 路徑（相同目錄）
_claude_dir = Path(__file__).resolve().parents[3]
_hooks_dir = _claude_dir / "hooks"
if str(_claude_dir) not in sys.path:
    sys.path.insert(0, str(_claude_dir))
if str(_hooks_dir) not in sys.path:
    sys.path.insert(0, str(_hooks_dir))

from lib import (
    setup_hook_logging,
    run_hook_safely,
    read_json_from_stdin,
    get_effort_level,
    extract_tool_input,
    parse_ticket_frontmatter,
    check_error_patterns_changed,
    get_project_root,
    find_ticket_file,
    save_check_log,
    validate_hook_input,
    is_subagent_environment,
)
from lib.hook_base import get_shared_state_root
from lib.hook_messages import GateMessages, CoreMessages, AskUserQuestionMessages, format_message
from lib.git_command_parse import parse_command_statements
from lib.work_selection_order import DISPLAY_LIMIT
from lib.ticket_id_pattern import SEARCH_WITH_SUFFIX_RE
from lib.ticket_command_parse import (
    COMPLETE_VERBS,
    SCOPE_MIXED,
    SCOPE_OTHER,
    SCOPE_UNKNOWN,
    classify_ticket_command_scope,
    find_complete_invocations,
    find_ticket_track_invocations,
    is_complete_statement,
)

from acceptance_checkers import (
    collect_incomplete_descendants_from_frontmatter,
    extract_children_from_frontmatter,
    is_doc_type,
    is_ana_type,
    check_children_completed_from_frontmatter,
    verify_acceptance_record,
    check_error_pattern_conflicts,
    check_5w1h_completeness,
    check_execution_log_filled,
    check_ana_has_spawned_tickets,
    find_pending_sibling_tickets,
    rank_sibling_tickets,
    check_multi_view_status,
    filter_error_patterns_by_ticket_scope,
    check_custom_h2_sections,
    check_self_check_visibility,
    check_spawn_requests,
    check_phase4_review_evidence,
    check_god_ticket_scale,
    check_file_scope_diversity,
)
# / PC-091: ana_spawned_checker 退場
# ANA complete 阻擋判斷統一收斂到 children_checker（PC-091 路線：
# 本版範圍落地用 --parent <ANA-ID>；排入後續版本者用 --version <目標版本>
# --source-ticket <ANA-ID>；spawned_tickets 由步驟 2.5.2 計入）。
# 既有 ana_spawned_checker.py 已 deprecated，僅保留 check_ana_has_spawned_tickets
# 作為「無後續 ticket」的 missing 警告（不阻擋）。
from acceptance_checkers.ticket_parser import get_ticket_start_time
from acceptance_checkers.coordination_todo_checker import check_unpaired_user_todos
from acceptance_checkers.phase4_review_checker import check_reviewer_identity
# 不以 try 包住：匯入失敗屬進程級失敗，讓 hook 以非 0 結束由 runtime 記錄
from acceptance_checkers.completion_blockers import (
    CLI_HANDOVER_NOTE,
    cli_enforces_blockers,
    collect_completion_blockers,
)


# ============================================================================
# 資料結構定義
# ============================================================================

class TicketFrontmatter(TypedDict, total=False):
    """Ticket Frontmatter 結構"""
    id: str
    title: str
    type: str
    status: str
    children: str
    spawned_tickets: str
    created: str
    started_at: str
    priority: str


class AcceptanceCheckResult(NamedTuple):
    """驗收狀態檢查結果"""
    should_block: bool
    has_acceptance: bool
    message: Optional[str]
    has_new_error_patterns: bool
    new_error_pattern_files: List[str]
    pending_sibling_tickets: List[str] = []
    task_type: str = ""
    priority: str = ""
    error_pattern_conflicts: List[str] = []
    incomplete_5w1h_fields: List[str] = []
    has_empty_execution_log: bool = False
    multi_view_warning: Optional[str] = None
    # Phase 1：ANA spawned 非 terminal 警告專用欄位
    # 獨立於 `message` 避免抑制 scene #9/#1 gate（`not check_result.message`）
    spawned_non_terminal_warning: Optional[str] = None
    # 非 Schema H2 章節清單（偵測 agent 自定義 H2 違規，warning 不阻擋）
    custom_h2_sections: List[str] = []
    # Layer 1 自檢可觀測性 warning（缺 `### 自檢結果` 時非 None，warning 不阻擋）
    self_check_warning: Optional[str] = None
    # Phase 4 審查證據訊息（IMP 缺 Phase 4 證據且無有效豁免行時非 None；
    # 非 None 時最終結果 should_block=True、block_source="phase4_review"）
    phase4_review_warning: Optional[str] = None
    # 規模判準（C1 移植）違規清單，warning 不阻擋
    god_ticket_scale_violations: List[str] = []
    # 職責邊界判準（C3 移植）違規清單，warning 不阻擋
    responsibility_scope_violations: List[str] = []
    # complete --force 旁路的未完成 children 清單（每項一行文字；空清單代表未旁路）
    force_bypassed_children: List[str] = []
    # 觸發旁路的命令全文（稽核用）
    force_bypass_command: str = ""
    # complete 與 git merge / set-acceptance / append-log 等寫入操作
    # 串接於同一 Bash 呼叫時為 True，代表 acceptance / execution log 檢查因讀檔
    # 時序早於同鏈操作執行而略過（避免滯後誤報，見 detect_chained_pre_complete_write）
    chained_write_detected: bool = False
    # 阻擋來源識別碼（should_block=True 時填入，供 WARNING 行寫出原因）；
    # 取值見 BLOCK_REASONS。空字串代表來源未標示，log 退回通用文字。
    block_source: str = ""
    # False 代表檢查流程提前回傳（前序阻擋、找不到票、例外），其餘欄位是
    # 預設值而非判定結果；清單據此把未執行的項目標為未評估，不以預設值
    # 渲染成 [x] 或「不適用」。
    evaluated: bool = True
    # True 代表缺 Phase 4 證據但本次交給 CLI 判定，清單不得標為已記錄
    phase4_deferred_to_cli: bool = False
    # 同鏈結案交給 CLI 時的說明行；獨立於 `message`，避免抑制 scene #9/#1/#2 提醒
    cli_handover_note: Optional[str] = None
    # 審查者身份警告，只併列在清單第 9 項，不影響放行或阻擋
    phase4_reviewer_warning: Optional[str] = None


# 阻擋來源 -> WARNING 行原因文字（鍵即 AcceptanceCheckResult.block_source）
BLOCK_REASONS = {
    "children": "子任務未完成",
    "hook_protection": "防護類 hook ticket 缺必含項目",
    "unpaired_user_todos": "協調票帶未配對用戶待辦",
    "ana_spawn": "ANA Solution spawn 規劃未落地",
    "experiment_artifact": "實驗器材殘留未處置",
    "phase4_review": "IMP 缺 Phase 4 審查證據且無有效豁免行",
}


def describe_block_reason(check_result: "AcceptanceCheckResult") -> str:
    """依阻擋來源回傳 WARNING 行原因；來源未標示時回通用文字。"""
    return BLOCK_REASONS.get(check_result.block_source, "驗收檢查未通過（來源未標示）")


# ============================================================================
# 常數定義
# ============================================================================

EXIT_SUCCESS = 0
EXIT_ERROR = 1
EXIT_BLOCK = 2

TICKET_ID_PATTERN = SEARCH_WITH_SUFFIX_RE

# Error-pattern 衝突提醒訊息模板
ERROR_PATTERN_CONFLICT_WARNING = (
    "[WARNING] error-pattern 衝突檢查（Step 2.7）\n"
    "本 Ticket 修改的模組與 {total} 個 error-pattern 相關，依相關度列出前 {shown} 個，"
    "請確認是否已考慮這些已知問題：\n"
    "{conflict_list}\n"
    "建議：complete 前確認修改未引入已知的錯誤模式。"
)

# 衝突清單顯示上限：完整清單已依相關度排序，超過上限只列前段並附總數，
# 避免數百筆清單淹沒 additionalContext 中的其他警告
ERROR_PATTERN_CONFLICT_DISPLAY_LIMIT = 10

# 自定義 H2 警告訊息模板
# 對應 `.claude/pm-rules/agent-definition-standard.md` v1.2.0「禁止自定義 H2」條款
# 與 PC-110 根因 B 防護。
CUSTOM_H2_WARNING = (
    "[WARNING] 偵測到非 Schema H2 章節\n"
    "本 Ticket body 含以下非 Schema H2 章節：\n"
    "{h2_list}\n"
    "依 `.claude/pm-rules/agent-definition-standard.md` v1.2.0「禁止自定義 H2」條款，\n"
    "實作內容應寫入 Schema 章節（Problem Analysis / Solution / Test Results 等），\n"
    "如需子結構請使用 H3（`### 子標題`）組織。\n"
    "建議：complete 前搬移自定義 H2 內容到對應 Schema 章節並降為 H3。"
)


# Layer 1 自檢可觀測性 warning 訊息由 checker 直接組裝（含 ticket type 條件性說明），
# 此處不另定義模板，warning 字串透過 `check_self_check_visibility` 回傳。


# 規模判準警告訊息模板（C1 God Ticket 移植）
GOD_TICKET_SCALE_WARNING = (
    "[WARNING] Ticket 規模偏大\n"
    "本 Ticket 的 where.files 檔案數已超過建議拆分閾值：\n"
    "{violation_list}\n"
    "建議：依 `.claude/rules/core/cognitive-load.md` 任務拆分閾值評估是否拆分為子 Ticket。"
)

# 職責邊界警告訊息模板（C3 Ambiguous Responsibility 移植）
RESPONSIBILITY_SCOPE_WARNING = (
    "[WARNING] Ticket 檔案範圍跨越多個 domain\n"
    "本 Ticket 的 where.files 涵蓋的頂層路徑 domain 數已超過建議閾值：\n"
    "{violation_list}\n"
    "建議：確認是否屬單一職責，或依 domain 拆分為子 Ticket。"
)


# 滯後讀檔誤報提示訊息模板
# 對應 merge 與 complete 同鏈、set-acceptance + append-log 與 complete 同鏈
# 兩起實證：PreToolUse Hook 在整個 Bash 命令字串
# 執行前觸發一次，若 complete 前段串接會改變驗收狀態的操作，Hook 讀檔當下這些
# 操作尚未真正執行，讀到的必然是執行前（滯後）狀態。
CHAINED_WRITE_INFO_NOTE = (
    "[INFO] 偵測到同一命令鏈於 complete 前包含 git merge / set-acceptance / "
    "append-log\n"
    "本次 Hook 讀檔時機早於同鏈操作實際執行，acceptance、execution log、"
    "Layer 1 自檢、Phase 4 審查證據（ANA 另含 multi_view_status）判定"
    "已略過以避免滯後誤報（清單項目標記為 [--]）；\n"
    "其中 Phase 4 審查證據與 ANA multi_view_status 未標註，改由 `ticket track "
    "complete` 執行期重讀票面後輸出警告（只警告，不阻擋）；\n"
    "請以 `ticket track complete` 實際執行後的結果為準，不需額外二次查證。"
)


# 擋下時的評估時點說明：complete 之前串有寫入時，閘門讀到的是寫入前的票面，
# 前段寫入也因整條命令被擋而未執行。只列缺項會讓執行者誤判為證據內容不合格。
CHAINED_BLOCK_TIMING_NOTE = (
    "[INFO] 評估時點：本命令在 complete 之前串有票面寫入（ticket track 寫入子命令"
    "或 git merge）。閘門在整條命令執行前評估一次，讀到的是這些寫入執行前的票面；"
    "命令被擋後，前段寫入也沒有執行。\n"
    "下一步：先單獨執行前段的寫入命令，確認寫入成功後，再單獨執行 "
    "ticket track complete。"
)


# 擋下說明用的寫入判定：比同鏈略過判定（_CHAINED_WRITE_TRIGGERS）寬，涵蓋所有
# ticket track 寫入子命令。略過判定只管會改變 warning 項的寫入；擋下來源（如
# how.strategy 盤點表）可由 set-how 等其他子命令改變，說明須一併涵蓋。
_PRE_COMPLETE_WRITE_FOR_NOTE_RE = re.compile(
    r"\bticket\s+track\s+(?:append-log|set-[a-z-]+|check-acceptance|add-[a-z-]+|resolve-[a-z-]+)\b"
    r"|\bgit\s+merge\b"
)


def _has_write_before_complete(command: str) -> bool:
    """complete 之前的同鏈片段是否含 ticket track 寫入子命令或 git merge。"""
    statements = parse_command_statements(command)
    if statements is None:
        return False
    for idx, tokens in enumerate(statements):
        if is_complete_statement(tokens):
            preceding = " ".join(" ".join(t) for t in statements[:idx])
            return bool(_PRE_COMPLETE_WRITE_FOR_NOTE_RE.search(preceding))
    return False


def with_chained_block_note(
    result: "AcceptanceCheckResult", command: str
) -> "AcceptanceCheckResult":
    """擋下且 complete 之前串有寫入時，於擋下訊息附加評估時點說明。

    未擋下、或 complete 單獨執行時原樣回傳。偵測失敗時原樣回傳（只少一行
    說明，擋下判定不變）。
    """
    if not result.should_block:
        return result
    try:
        chained = _has_write_before_complete(command or "")
    except Exception as exc:  # noqa: BLE001 — 說明行為輔助資訊，失敗不影響擋下
        sys.stderr.write(f"[acceptance-gate] 同鏈偵測失敗，略過評估時點說明: {exc}\n")
        return result
    if not chained:
        return result
    message = f"{result.message}\n\n{CHAINED_BLOCK_TIMING_NOTE}" if result.message else CHAINED_BLOCK_TIMING_NOTE
    return result._replace(message=message)


# ============================================================================
# 命令識別
# ============================================================================

def _strip_quoted_spans(command: str) -> str:
    """移除命令字串中單/雙引號包住的內容。

    `ticket track create` 常帶 `--why "..."` 等長文字參數，內容可能引用
    「ticket track complete」字面（例如描述本 Hook 行為的 why 文字）。
    is_complete_command 若直接對整串命令做子字串比對，會把這段引號內文字
    誤判為真正的 complete 呼叫，導致 create 命令被連帶擋下，形成死鎖
    （PM 兩度實證）。

    移除引號內容後再比對，可保留「真正的 complete 呼叫」偵測能力
    （不在引號內，仍會被找到），只排除引號內的字面引用。
    """
    return re.sub(r'"[^"]*"|\'[^\']*\'', "", command)


_RAW_COMPLETE_VERB_RE = re.compile(
    r"ticket\s+track\s+(?:complete|finish|batch-complete)\b(.*)", re.DOTALL
)


def _dedupe(ids: List[str]) -> List[str]:
    """保序去重。"""
    return list(dict.fromkeys(ids))


def extract_ticket_ids_from_command(command: str, logger) -> List[str]:
    """從命令中提取全部 Ticket ID（保序、去重）。

    能解析：每個完成類語句（`;`／`&&` 串接、shell -c 巢狀皆已由掃描展開）動詞之後
    所有符合 TICKET_ID_PATTERN 的 token 都收集；batch-complete 的逗號清單
    （`A,B`）拆開後逐項比對，空白分隔的多個參數本就是多個 token。
    無法解析（含 stdin shell）：在原始命令文字上找完成類動詞字樣，收集其後全部 ID
    （fail-closed，誤判只會多擋）；找不到再沿用既有行為（legacy 辨識 + 剝引號後
    收集全部 ID）。
    """
    ids: List[str] = []
    invocations = find_complete_invocations(command)
    if invocations is not None:
        for _verb, args in invocations:
            for token in args:
                for part in token.split(","):
                    if re.fullmatch(TICKET_ID_PATTERN, part):
                        ids.append(part)
    else:
        raw = _RAW_COMPLETE_VERB_RE.search(command)
        if raw:
            ids = [m.group(0) for m in re.finditer(TICKET_ID_PATTERN, raw.group(1))]
            if ids:
                logger.info(f"從無法解析的命令原文提取 Ticket ID: {ids}")
    if ids:
        ids = _dedupe(ids)
        logger.info(f"從命令中提取 Ticket ID: {ids}")
        return ids
    if not is_complete_command(command):
        return []
    stripped = _strip_quoted_spans(command)
    ids = _dedupe([m.group(0) for m in re.finditer(TICKET_ID_PATTERN, stripped)])
    if ids:
        logger.info(f"從命令中提取 Ticket ID: {ids}")
        return ids

    logger.debug(f"無法從命令中提取 Ticket ID: {command}")
    return []


def extract_ticket_id_from_command(command: str, logger) -> Optional[str]:
    """從命令中提取第一個 Ticket ID（單一 ID 相容介面；閘門改用複數版）。"""
    ids = extract_ticket_ids_from_command(command, logger)
    return ids[0] if ids else None


def has_force_flag_on_complete(command: str, ticket_id: str) -> bool:
    """命令中 `ticket track complete <ticket_id> ... --force` 語句是否存在。

    只認「complete 語句本身」的 --force：以共用掃描函式 find_complete_invocations
    找出完成類語句（任意位置，如前綴包裝、串接），比對含該票 ID 的語句是否帶
    `--force` token；引號內文字（--why 等參數值）先剝除。同鏈其他
    命令的 --force（如推送旗標）不算。無法解析（未閉合引號）回傳 False，
    由呼叫端維持 deny（fail-closed）；解析例外向上拋出，由呼叫端處置。
    """
    # 先剝引號：shlex 會去引號，`--why '--force'` 的值會與旗標同形。代價是
    # bash -c '...' 內的 --force 也被剝除而不旁路，方向為維持 deny（安全側）。
    invocations = find_complete_invocations(_strip_quoted_spans(command))
    if invocations is None:
        return False
    return any(
        verb in ("complete", "finish") and ticket_id in rest and "--force" in rest
        for verb, rest in invocations
    )


def _resolve_force_bypass(
    command: str,
    ticket_id: str,
    ticket_file: Path,
    frontmatter: Dict[str, Any],
    project_dir: Path,
    logger,
) -> Optional[List[str]]:
    """children 阻擋時判斷是否由 `complete --force` 旁路。

    Returns:
        旁路成立回傳未完成 children 的文字清單（並已寫稽核日誌）；
        不旁路或解析失敗回傳 None（呼叫端維持 deny，fail-closed）。
    """
    try:
        if not command or not has_force_flag_on_complete(command, ticket_id):
            return None
        incomplete = collect_incomplete_descendants_from_frontmatter(
            ticket_file, frontmatter, project_dir, ticket_id, logger
        )
        lines = [f"{cid}: {ctitle} (status: {cstatus})" for cid, ctitle, cstatus in incomplete]
        logger.warning(
            f"FORCE_BYPASS ticket={ticket_id} 旁路 {len(lines)} 個未完成後代: "
            f"{'; '.join(lines)} | command={command}"
        )
        return lines
    except Exception as e:
        logger.error(f"解析 --force 失敗，維持 deny（fail-closed）: {e}", exc_info=True)
        return None


def chained_completes_before(command: str, ticket_id: str) -> List[str]:
    """同一命令中排在 ticket_id 之前的完成類目標票號（保序）。

    閘門在整條命令執行前評估一次，讀到的是鏈前票面：同鏈先 complete 的
    子票此時仍是 in_progress。回傳這些票號，供 children 檢查略過。
    命令無法解析或 ticket_id 不在完成類目標中時回傳空清單（不略過任何
    子票，維持阻擋）。
    """
    invocations = find_complete_invocations(command) if command else None
    if not invocations:
        return []
    before: List[str] = []
    for _verb, args in invocations:
        for token in args:
            for part in token.split(","):
                if not re.fullmatch(TICKET_ID_PATTERN, part):
                    continue
                if part == ticket_id:
                    return before
                if part not in before:
                    before.append(part)
    return []


def _parent_single_complete_without_force(command: str, ticket_id: str) -> bool:
    """本票是否以單張 complete／finish 完成且未帶 --force。

    同鏈略過依賴 ticket CLI 單張 complete 的執行期 children 檢查作為補償，
    以下兩種情況補償不成立，不套用同鏈略過：
    - batch-complete：CLI 批次路徑不檢查 children，批次內子票失敗後迴圈
      照常往下，父票仍會被標為 completed。
    - --force：CLI 遇 --force 只發警告；且 --force 應走既有旁路，保留
      FORCE_BYPASS 稽核日誌與給模型的旁路清單。
    """
    if has_force_flag_on_complete(command, ticket_id):
        return False
    invocations = find_complete_invocations(command) if command else None
    if not invocations:
        return False
    for verb, args in invocations:
        ids = [p for token in args for p in token.split(",")]
        if ticket_id in ids:
            return verb != "batch-complete"
    return False


def _children_block_cleared_by_chain(
    command: str,
    ticket_id: str,
    ticket_file: Path,
    frontmatter: dict,
    project_dir: Path,
    logger,
) -> bool:
    """children 擋下時，判斷未完成後代是否全部在同鏈中先被 complete。

    全部在鏈內先 complete 才回傳 True（放行 children 檢查）；任一未完成後代
    不在鏈內、或判斷過程出錯，回傳 False（維持阻擋，fail-closed）。
    鏈內子票的 complete 本身也經本閘門逐張檢查，且 ticket CLI 執行
    complete 時另會檢查 children，鏈內子票實際執行失敗時父票仍會被擋。
    """
    try:
        if not _parent_single_complete_without_force(command, ticket_id):
            return False
        chained = set(chained_completes_before(command, ticket_id))
        if not chained:
            return False
        incomplete = collect_incomplete_descendants_from_frontmatter(
            ticket_file, frontmatter, project_dir, ticket_id, logger
        )
        remaining = [cid for cid, _title, _status in incomplete if cid not in chained]
        if remaining:
            logger.info(
                f"Ticket {ticket_id}：同鏈先 complete {sorted(chained)}，"
                f"仍有不在鏈內的未完成後代 {remaining}，維持 children 阻擋"
            )
            return False
        logger.info(
            f"Ticket {ticket_id}：未完成後代 {[c for c, _t, _s in incomplete]} "
            f"皆於同鏈先 complete，略過 children 阻擋（鏈前票面滯後）"
        )
        return True
    except Exception as e:  # noqa: BLE001 — 判斷失敗一律維持阻擋
        sys.stderr.write(f"[acceptance-gate] 同鏈 children 判斷失敗，維持阻擋: {e}\n")
        logger.error(f"同鏈 children 判斷失敗，維持 deny（fail-closed）: {e}", exc_info=True)
        return False


def _legacy_complete_substring(command: str) -> bool:
    """解析失敗時的保守後備：沿用字面比對（含 finish 別名），維持 fail-closed。"""
    stripped = _strip_quoted_spans(command)
    return any("ticket track " + v in stripped for v in COMPLETE_VERBS)


def is_complete_command(command: str) -> bool:
    """判斷是否為完成類命令（ticket track complete／finish／batch-complete）。

    走共用掃描函式 find_complete_invocations（任意位置、shell -c 巢狀；引號內
    字面、heredoc 內文與 echo／printf 之後不算命令）。
    無法解析（未閉合引號）時退回字面比對，維持阻擋類 hook 的 fail-closed。
    """
    invocations = find_complete_invocations(command)
    if invocations is None:
        # 後備先剝引號會漏掉 `echo "ticket track complete X" | bash` 這類引號內字面；
        # 原文再比對一次，fail-closed 方向，誤判只會多擋
        return _legacy_complete_substring(command) or bool(_RAW_COMPLETE_VERB_RE.search(command))
    return bool(invocations)


# complete 前段串接後可能改變驗收狀態的寫入操作。
# 命中任一 pattern 即代表「Hook 讀檔當下該操作尚未執行」，見
# detect_chained_pre_complete_write 說明。
_CHAINED_WRITE_TRIGGERS = (
    re.compile(r'\bgit\s+merge\b'),
    re.compile(r'\bticket\s+track\s+set-acceptance\b'),
    re.compile(r'\bticket\s+track\s+append-log\b'),
)


def detect_chained_pre_complete_write(command: str) -> bool:
    """偵測 complete 命令是否與可能改變驗收狀態的操作串接於同一 Bash 呼叫。

    PreToolUse Hook 在整個 command 字串執行前觸發一次；若同一命令鏈在
    complete 之前包含 git merge / set-acceptance / append-log，這些操作在
    Hook 讀檔當下尚未真正執行（Bash 尚未開始執行任何一段），讀到的必然是
    執行前（滯後）狀態，導致 acceptance 未勾選、execution log 未填寫等
    warning 級誤報。

    只檢查 complete 命令「之前」的片段：出現在 complete 之後的寫入操作
    （例如同鏈接續的收尾動作）不影響本次 complete 讀到的檔案狀態，不列入判定。
    """
    statements = parse_command_statements(command)
    if statements is None:
        return False
    for idx, tokens in enumerate(statements):
        if is_complete_statement(tokens):
            preceding = " ".join(" ".join(t) for t in statements[:idx])
            return any(pattern.search(preceding) for pattern in _CHAINED_WRITE_TRIGGERS)
    return False


_APPEND_LOG_RE = re.compile(r'\bticket\s+track\s+append-log\b')


def detect_chained_multi_view_write(command: str) -> bool:
    """偵測 complete 之前的同鏈片段是否有 append-log 且內容含 multi_view_status。

    比 detect_chained_pre_complete_write 窄：只有 git merge 或寫其他內容的
    append-log 不會補上 multi_view_status，不應略過其未標註警告。
    """
    statements = parse_command_statements(command)
    if statements is None:
        return False
    for idx, tokens in enumerate(statements):
        if is_complete_statement(tokens):
            for prev in statements[:idx]:
                text = " ".join(prev)
                if _APPEND_LOG_RE.search(text) and "multi_view_status" in text:
                    return True
            return False
    return False


# ============================================================================
# 主協調函式
# ============================================================================

def _early_block_result(
    message: Optional[str], block_source: str, frontmatter: Optional[dict]
) -> AcceptanceCheckResult:
    """前序檢查阻擋而提前回傳的結果：只帶阻擋訊息與票型，其餘檢查未執行。

    票型照實帶入，清單才能正確判斷各項是否適用該票型；evaluated=False
    讓清單把適用但未執行的項目標為未評估。
    """
    frontmatter = frontmatter or {}
    return AcceptanceCheckResult(
        should_block=True,
        has_acceptance=False,
        message=message,
        has_new_error_patterns=False,
        new_error_pattern_files=[],
        task_type=frontmatter.get("type", "") or "",
        priority=frontmatter.get("priority", "") or "",
        block_source=block_source,
        evaluated=False,
    )


# 步驟 1.5 向收集器要求的來源（依此順序併列訊息）
_GATE_BLOCKER_SOURCES = (
    "hook_protection",
    "unpaired_user_todos",
    "ana_spawn",
    "phase4_review",
    "experiment_artifact",
)


def _is_handed_to_cli(command: str, session_dir: Optional[str], logger) -> bool:
    """同鏈先寫票面再 complete，且 CLI 所在 checkout 會自行檢查。

    任一為假或判定失敗回 False（維持本閘門的判定）。
    """
    try:
        return _has_write_before_complete(command or "") and cli_enforces_blockers(
            command, session_dir
        )
    except Exception as exc:  # noqa: BLE001 — 判不出來照舊阻擋
        logger.warning(f"同鏈交接判定失敗，照舊判定: {exc}", exc_info=True)
        sys.stderr.write(f"[acceptance-gate] 同鏈交接判定失敗，照舊判定: {exc}\n")
        return False


# payload 的 cwd（main 設定）；None 時 cli_enforces_blockers 用 os.getcwd()
_session_dir: Optional[str] = None


def check_acceptance_status(
    ticket_id: str, project_dir: Path, logger, command: str = ""
) -> AcceptanceCheckResult:
    """
    檢查 Ticket 的驗收狀態（主協調函式）

    協調所有 checker 模組：
    1. 子任務完成度檢查
    2. 驗收記錄驗證
    2.5. ANA Ticket 後續 Ticket 檢查
    2.7. Error-pattern 衝突檢查
    3. Error-pattern 新增檢查
    4. Sibling tickets 完成度檢查（場景 #9）
    5. 5W1H 完整性
    6. Execution log 填寫

    Args:
        command: 觸發本次檢查的完整 Bash 命令字串（選填）。用於偵測 complete
            是否與 git merge / set-acceptance / append-log 串接於同一呼叫
，偵測到時略過 acceptance / execution log 的
            滯後誤報判定。空字串時行為與未偵測相同（向後相容）。
    """
    ticket_file = find_ticket_file(ticket_id, project_dir, logger)

    if not ticket_file:
        logger.error(f"找不到 Ticket 檔案: {ticket_id}")
        return AcceptanceCheckResult(False, False, None, False, [], evaluated=False)

    try:
        content = ticket_file.read_text(encoding="utf-8")
        frontmatter = parse_ticket_frontmatter(content)

        # 步驟 1：檢查子任務完成度
        should_block, error_msg = check_children_completed_from_frontmatter(
            ticket_file, frontmatter, project_dir, ticket_id, logger
        )
        force_bypassed_children: List[str] = []
        if should_block and _children_block_cleared_by_chain(
            command, ticket_id, ticket_file, frontmatter, project_dir, logger
        ):
            should_block = False
        if should_block:
            bypassed = _resolve_force_bypass(
                command, ticket_id, ticket_file, frontmatter, project_dir, logger
            )
            if bypassed is None:
                return _early_block_result(error_msg, "children", frontmatter)
            force_bypassed_children = bypassed

        # 偵測 complete 是否與同鏈寫入操作串接
        # 偵測本身拋例外時視為未命中（fail-toward-warn：照常輸出警告，不讓整個
        # 檢查因偵測失敗而中止、連同其他警告一起消失）
        try:
            chained_write_detected = bool(command) and detect_chained_pre_complete_write(command)
        except Exception as detect_exc:
            logger.warning(
                f"acceptance-gate-hook 同鏈偵測失敗，視為未串接（照常輸出警告）: {detect_exc}"
            )
            chained_write_detected = False
        if chained_write_detected:
            logger.info(
                f"Ticket {ticket_id}：偵測到 complete 與同鏈寫入操作串接，"
                "略過 acceptance / execution log / Layer 1 自檢 滯後誤報判定"
            )

        # 步驟 1.5：結案阻擋檢查（防護類 hook 票必含項、協調票用戶待辦、spawn 一致性、
        # Phase 4 證據、實驗器材），與 ticket CLI 同一收集器，一次列出全部未滿足項。
        # phase4_decision 由它自己的 hook 阻擋，不重複列出。
        spawn_warnings: List[str] = []
        blockers = collect_completion_blockers(
            ticket_id,
            content,
            frontmatter,
            project_dir,
            logger,
            sources=_GATE_BLOCKER_SOURCES,
            warnings=spawn_warnings,
        )
        cli_handover = _is_handed_to_cli(command, _session_dir, logger)
        if cli_handover:
            logger.info(
                f"Ticket {ticket_id}：{CLI_HANDOVER_NOTE}，本次不阻擋的來源: "
                f"{[source for source, _ in blockers]}"
            )
        elif any(source != "phase4_review" for source, _ in blockers):
            # 同鏈寫入時 Phase 4 證據讀到的是寫入前內容，不併列
            listed = [
                (source, message) for source, message in blockers
                if not (chained_write_detected and source == "phase4_review")
            ]
            return _early_block_result(
                "\n\n".join(message for _, message in listed), listed[0][0], frontmatter
            )

        # 步驟 2：驗證驗收記錄
        should_block, warning_msg, should_check_acceptance, has_acceptance = verify_acceptance_record(
            content, frontmatter, ticket_id, logger
        )

        # chained_write_detected 時，verify_acceptance_record 剛回傳的 warning_msg
        # 必然只承載「驗收記錄缺失」這一段（後續步驟才會疊加其他警告），可安全歸零，
        # 避免同鏈尚未執行的 set-acceptance 造成假警告。
        if chained_write_detected and warning_msg:
            warning_msg = None

        if not warning_msg:
            logger.info(f"Ticket {ticket_id} 驗收檢查通過")

        # 步驟 2.5：檢查 ANA Ticket 是否有後續 Ticket
        if is_ana_type(frontmatter.get("type")):
            ana_should_warn, ana_warning_msg = check_ana_has_spawned_tickets(frontmatter, logger)
            if ana_should_warn:
                if warning_msg:
                    warning_msg = warning_msg + "\n\n" + ana_warning_msg
                else:
                    warning_msg = ana_warning_msg

        # 步驟 2.5.1：[已退場 / PC-091]
        # 原 ana_spawned_checker 阻擋邏輯已移除。ANA complete 的阻擋判斷統一由
        # children_checker（步驟 1）負責——落地票屬本版範圍用 `--parent <ANA-ID>` 建 children，
        # 排入後續版本用 `--version <目標版本> --source-ticket <ANA-ID>` 建根票。
        # spawned_tickets 本步驟不阻擋父 complete（一致性由步驟 2.5.2 判定）。
        spawned_non_terminal_warning: Optional[str] = None  # 保留欄位向後相容

        # 步驟 2.5.2：ANA／DOC spawn 一致性。阻擋判定在步驟 1.5，此處只附反向血緣
        # 查詢失敗時的降級警告。
        for spawn_msg in spawn_warnings:
            if warning_msg:
                warning_msg = warning_msg + "\n\n" + spawn_msg
            else:
                warning_msg = spawn_msg

        # 步驟 2.6：ANA Ticket Solution 必須含 multi_view_status 標註
        # 非法值（值不在 reviewed/skipped/n_a 之列）與「未標註」（缺欄位／缺子欄位）
        # 同為警告，不阻擋：多視角審查的結論不影響收退（verification-framework
        # 〈驗收三項固定檢查〉），標註格式也不構成退件；非法值的警告附
        # `ticket track fix-multi-view-status` 修正途徑。
        multi_view_warning: Optional[str] = None
        if is_ana_type(frontmatter.get("type")):
            mv_should_warn, mv_msg = check_multi_view_status(
                content, frontmatter, project_dir, logger
            )
            if mv_should_warn and mv_msg and "值非法" in mv_msg:
                # 非法值不套同鏈略過：同鏈滯後只會讓「未標註」誤報，非法值是已寫入的內容
                mv_msg = mv_msg + (
                    "\n\n修正途徑：ticket track fix-multi-view-status "
                    f"{ticket_id} --value <reviewed|skipped|n_a> "
                    "--reason \"<修正理由，至少 10 字元>\""
                )
                logger.warning(f"Ticket {ticket_id}：multi_view_status 值非法，輸出警告（不阻擋）")
            elif mv_should_warn and mv_msg:
                try:
                    mv_chained = chained_write_detected and detect_chained_multi_view_write(command)
                except Exception as mv_exc:
                    logger.warning(
                        f"acceptance-gate-hook multi_view 同鏈偵測失敗，照常警告: {mv_exc}"
                    )
                    mv_chained = False
                if mv_chained:
                    # 同鏈 append-log 確實寫入 multi_view_status，讀到的是滯後內容；
                    # 僅此情況略過「未標註」警告
                    logger.info(
                        f"Ticket {ticket_id}：同命令鏈偵測命中，略過 multi_view_status 未標註警告"
                    )
                    mv_msg = None
            if mv_should_warn and mv_msg:
                multi_view_warning = mv_msg
                if warning_msg:
                    warning_msg = warning_msg + "\n\n" + mv_msg
                else:
                    warning_msg = mv_msg

        # 步驟 2.6.1：檢查 Spawn Requests 章節是否有未處理條目
        spawn_request_should_warn, spawn_request_msg = check_spawn_requests(
            content, frontmatter, logger
        )
        if spawn_request_should_warn and spawn_request_msg:
            if warning_msg:
                warning_msg = warning_msg + "\n\n" + spawn_request_msg
            else:
                warning_msg = spawn_request_msg

        # 步驟 2.7：檢查修改模組與既有 error-pattern 的衝突
        error_pattern_conflicts = check_error_pattern_conflicts(frontmatter, project_dir, logger)

        # 步驟 3：檢查 error-pattern 新增
        has_new_error_patterns = False
        new_error_pattern_files = []

        if should_check_acceptance:
            ticket_start_time = get_ticket_start_time(frontmatter, logger)
            if ticket_start_time:
                has_new_error_patterns, new_error_pattern_files = check_error_patterns_changed(
                    project_dir, ticket_start_time, logger
                )
                if has_new_error_patterns:
                    logger.info(
                        f"mtime 比對發現 {len(new_error_pattern_files)} 個候選 error-pattern，"
                        "進入 PC-099 歸屬過濾"
                    )
                    # PC-099 防護：僅保留 ticket md 執行者內容引用的 PC（讀檔失敗保守歸屬）
                    new_error_pattern_files = filter_error_patterns_by_ticket_scope(
                        new_error_pattern_files,
                        ticket_id,
                        content,
                        project_dir,
                        logger,
                    )
                    has_new_error_patterns = bool(new_error_pattern_files)
                    logger.info(
                        f"歸屬過濾後保留 {len(new_error_pattern_files)} 個真正屬於當前 ticket 的 error-pattern"
                    )
            else:
                logger.warning(f"無法取得 ticket 的開始時間，跳過 error-pattern 檢查")

        # 步驟 4：檢查 pending sibling tickets（場景 #9）
        pending_siblings = find_pending_sibling_tickets(ticket_id, project_dir, logger)
        logger.info(f"發現 {len(pending_siblings)} 個 pending sibling tickets")

        # 步驟 5：檢查 5W1H 完整性
        incomplete_5w1h = check_5w1h_completeness(frontmatter, logger)

        # 步驟 6：檢查 execution log 填寫
        has_empty_log = check_execution_log_filled(
            content, logger, ticket_type=frontmatter.get("type", "")
        )
        # chained_write_detected 時同鏈的 append-log 尚未執行，本次讀到的 log
        # 必然滯後，不視為真正「未填寫」（checklist 會改用 [--] 標記略過判定）
        if chained_write_detected:
            has_empty_log = False

        # 步驟 7：檢查自定義 H2 章節
        custom_h2 = check_custom_h2_sections(content, logger)

        # 步驟 8：檢查 Layer 1 自檢可觀測性
        self_check_warning = check_self_check_visibility(
            content, frontmatter.get("type", ""), logger
        )
        # chained_write_detected 時同鏈的 append-log（可能剛新增 ### 自檢結果
        # 子章節）尚未執行，本次讀到的 Solution 內容必然滯後，比照步驟 6 歸零
        # 避免假警告。PreToolUse 於整個 command 執行前觸發一次，磁碟上不存在
        # 同鏈已寫入的最新內容可讀，故僅能抑制而非改讀最新內容。
        if chained_write_detected:
            self_check_warning = None

        # 步驟 9：檢查 Phase 4 審查證據
        phase4_warning = check_phase4_review_evidence(
            content, frontmatter.get("type", ""), logger
        )
        # Phase 4 證據同樣讀 Solution：同鏈 append-log 補寫的段落本次讀不到，
        # 比照步驟 6／8 抑制，checklist 改標 [--]（2026-11 同鏈誤報修正）
        if chained_write_detected:
            phase4_warning = None
        phase4_deferred_to_cli = cli_handover and phase4_warning is not None
        if cli_handover:
            phase4_warning = None

        # 步驟 9.5：審查者身份（只警告）。同鏈寫入時讀到的是寫入前內容，略過
        reviewer_warning = None
        if not (chained_write_detected or cli_handover):
            try:
                reviewer_warning = check_reviewer_identity(content, frontmatter, logger)
            except Exception as exc:  # noqa: BLE001 — 警告類判定失敗不改放行或阻擋
                logger.warning(f"審查者身份判定失敗，略過: {exc}", exc_info=True)
                sys.stderr.write(f"[acceptance-gate] 審查者身份判定失敗，略過: {exc}\n")

        # 步驟 10：檢查規模判準
        god_ticket_scale_violations = check_god_ticket_scale(frontmatter, logger)

        # 步驟 11：檢查職責邊界判準
        responsibility_scope_violations = check_file_scope_diversity(frontmatter, logger)

        task_type = frontmatter.get("type", "")
        priority = frontmatter.get("priority", "")

        # Phase 4 缺證據且無豁免行：阻擋（--force 只旁路 children，不旁路本項）。
        # 不走 _early_block_result：其餘檢查已執行，沿用完整結果讓 checklist 與
        # 各警告一併呈現，使用者一次看到全部待修項。
        phase4_block = phase4_warning is not None

        return AcceptanceCheckResult(
            should_block=phase4_block,
            block_source="phase4_review" if phase4_block else "",
            has_acceptance=has_acceptance,
            message=warning_msg,
            has_new_error_patterns=has_new_error_patterns,
            new_error_pattern_files=new_error_pattern_files,
            pending_sibling_tickets=pending_siblings,
            task_type=task_type,
            priority=priority,
            error_pattern_conflicts=error_pattern_conflicts,
            incomplete_5w1h_fields=incomplete_5w1h,
            has_empty_execution_log=has_empty_log,
            multi_view_warning=multi_view_warning,
            spawned_non_terminal_warning=spawned_non_terminal_warning,
            custom_h2_sections=custom_h2,
            self_check_warning=self_check_warning,
            phase4_review_warning=phase4_warning,
            chained_write_detected=chained_write_detected,
            god_ticket_scale_violations=god_ticket_scale_violations,
            responsibility_scope_violations=responsibility_scope_violations,
            force_bypassed_children=force_bypassed_children,
            force_bypass_command=command if force_bypassed_children else "",
            phase4_deferred_to_cli=phase4_deferred_to_cli,
            phase4_reviewer_warning=reviewer_warning,
            cli_handover_note=CLI_HANDOVER_NOTE if cli_handover else None,
        )

    except Exception as e:
        logger.error(f"檢查驗收狀態失敗: {e}", exc_info=True)
        sys.stderr.write(f"ERROR: 檢查驗收狀態失敗: {e}\n")
        return AcceptanceCheckResult(False, False, None, False, [], evaluated=False)


# ============================================================================
# 輸出生成
# ============================================================================

# 清單項目：(編號, 名稱, 適用票型)；適用票型為 None 代表全票型適用，
# 與 generate_hook_output 各項的票型判斷一致。
_CHECKLIST_ITEMS = (
    (1, "acceptance", None),
    (2, "5W1H", None),
    (3, "error-pattern", None),
    (4, "execution log", None),
    (5, "ANA 後續 ticket", ("ANA",)),
    (6, "multi_view_status", ("ANA",)),
    (7, "body Schema 章節", None),
    (8, "Layer 1 自檢", ("IMP", "ANA", "DOC")),
    (9, "Phase 4 審查證據", ("IMP",)),
    (10, "規模判準", ("IMP", "ADJ")),
    (11, "職責邊界判準", ("IMP", "ADJ")),
)


def build_unevaluated_checklist(task_type: str, should_block: bool) -> List[str]:
    """提前回傳時的清單：未執行的項目標為未評估，不以預設值標 [x]。

    票型已知時，不適用該票型的項目照常標「不適用」；票型未知（找不到票、
    例外）時無從判斷適用性，全部標未評估。
    """
    reason = "前序檢查已阻擋" if should_block else "檢查未完成"
    type_upper = (task_type or "").upper()
    items = []
    for number, label, applicable in _CHECKLIST_ITEMS:
        if type_upper and applicable is not None and type_upper not in applicable:
            items.append(f"[--] {number}. {label}（{type_upper}，不適用）")
        else:
            items.append(f"[--] {number}. {label}（未評估：{reason}）")
    return items


def _build_handoff_reminder(
    ticket_id: str,
    siblings: List[str],
    project_dir: Path,
    logger,
) -> Optional[str]:
    """場景 #9 提醒文字；讀票或排序失敗時回 None（fail-open，不影響放行結果）。"""
    try:
        ranked = rank_sibling_tickets(ticket_id, siblings, project_dir, logger)
    except Exception as exc:
        logger.warning(f"選票排序失敗，略過場景 #9 提醒: {exc}", exc_info=True)
        sys.stderr.write(f"[acceptance-gate] 選票排序失敗，略過場景 #9 提醒: {exc}\n")
        return None

    if not ranked:
        return AskUserQuestionMessages.HANDOFF_ALL_BLOCKED_REMINDER.format(
            sibling_count=len(siblings)
        )
    return AskUserQuestionMessages.HANDOFF_DIRECTION_REMINDER.format(
        sibling_count=len(siblings),
        sibling_list="\n".join(f"  - {sid}" for sid in ranked[:DISPLAY_LIMIT]),
        next_ticket_id=ranked[0],
    )


def generate_hook_output(
    ticket_id: str,
    check_result: AcceptanceCheckResult,
    project_dir: Path,
    logger,
    is_subagent: bool = False,
) -> Dict[str, Any]:
    """生成 Hook 輸出

    Args:
        is_subagent: 是否為 subagent 環境（is_subagent_environment 判定）。
            為 True 時僅略過「PM 必須使用 AskUserQuestion」互動提醒（場景
            #1/#2/#9/#17），should_block 語意與其他 warning（checklist、
            error-pattern 衝突、H2、自檢、Phase 4、規模/職責判準等）不受
            影響，維持對 subagent 生效。
    """
    output = {"hookSpecificOutput": {"hookEventName": "PreToolUse"}}
    # 放行不帶 permissionDecision：allow 會略過平台的權限提示，等於代用戶核可
    if check_result.should_block:
        output["hookSpecificOutput"]["permissionDecision"] = "deny"

    context_parts = []

    # 統一清單輸出（PROP-009 面向 C）
    checklist_items = []

    # 項目 1: acceptance
    if check_result.chained_write_detected:
        checklist_items.append("[--] 1. acceptance（同命令鏈偵測，略過本次判定）")
    elif check_result.has_acceptance:
        checklist_items.append("[x] 1. acceptance 已全勾選")
    else:
        checklist_items.append("[WARNING] 1. acceptance 未全勾選")

    # 項目 2: 5W1H
    if not check_result.incomplete_5w1h_fields:
        checklist_items.append("[x] 2. 5W1H 已補完")
    else:
        fields_str = ", ".join(check_result.incomplete_5w1h_fields)
        checklist_items.append(f"[WARNING] 2. 5W1H 未補完（{fields_str}）")

    # 項目 3: error-pattern
    if check_result.error_pattern_conflicts:
        checklist_items.append("[WARNING] 3. error-pattern 衝突待確認")
    else:
        checklist_items.append("[x] 3. error-pattern 無衝突")

    # 項目 4: execution log
    if check_result.chained_write_detected:
        checklist_items.append("[--] 4. execution log（同命令鏈偵測，略過本次判定）")
    elif not check_result.has_empty_execution_log:
        checklist_items.append("[x] 4. execution log 已填寫")
    else:
        checklist_items.append("[WARNING] 4. execution log 未填寫")

    # 項目 5: ANA 後續 ticket
    # 路線：本版範圍用 children（`--parent <ANA-ID>`），後續版本用
    # `--version <目標版本> --source-ticket <ANA-ID>`；本步驟不阻擋。本項僅檢查「ANA 是否缺後續 ticket」（warning 層）。
    ticket_type_upper_for_checklist = (check_result.task_type or "").upper()
    if ticket_type_upper_for_checklist == "ANA":
        # 「未建立」訊息來自 GateMessages.ANA_MISSING_SPAWNED_TICKETS_WARNING
        followup_missing = bool(
            check_result.message and "缺少後續 Ticket" in check_result.message
        )
        if followup_missing:
            checklist_items.append(
                "[WARNING] 5. ANA 缺後續 ticket（本版範圍用 --parent，後續版本用 --version --source-ticket）"
            )
        else:
            checklist_items.append("[x] 5. ANA 已有後續 ticket")
    else:
        checklist_items.append("[--] 5. ANA 後續 ticket(非 ANA，不適用)")

    # 項目 6: multi_view_status
    if ticket_type_upper_for_checklist == "ANA":
        if check_result.chained_write_detected:
            checklist_items.append("[--] 6. multi_view_status（同命令鏈偵測，略過本次判定）")
        elif check_result.multi_view_warning:
            checklist_items.append("[WARNING] 6. multi_view_status 未標註或不完整（ANA）")
        else:
            checklist_items.append("[x] 6. multi_view_status 已標註（ANA）")
    else:
        checklist_items.append("[--] 6. multi_view_status(非 ANA，不適用)")

    # 項目 7: 自定義 H2 章節
    if check_result.custom_h2_sections:
        h2_count = len(check_result.custom_h2_sections)
        checklist_items.append(
            f"[WARNING] 7. 偵測到 {h2_count} 個非 Schema H2 章節"
        )
    else:
        checklist_items.append("[x] 7. body 僅使用 Schema 章節")

    # 項目 8: Layer 1 自檢可觀測性
    if ticket_type_upper_for_checklist in ("IMP", "ANA", "DOC"):
        if check_result.chained_write_detected:
            checklist_items.append("[--] 8. Layer 1 自檢（同命令鏈偵測，略過本次判定）")
        elif check_result.self_check_warning:
            checklist_items.append(
                "[WARNING] 8. Solution 缺 ### 自檢結果 子章節（Layer 1）"
            )
        else:
            checklist_items.append("[x] 8. Layer 1 自檢結果已記錄")
    else:
        checklist_items.append("[--] 8. Layer 1 自檢(非 IMP/ANA/DOC，不適用)")

    # 項目 9: Phase 4 審查證據
    if ticket_type_upper_for_checklist == "IMP":
        if check_result.chained_write_detected:
            checklist_items.append("[--] 9. Phase 4 審查證據（同命令鏈偵測，略過本次判定）")
        elif check_result.phase4_deferred_to_cli:
            checklist_items.append("[--] 9. Phase 4 審查證據（由 CLI 判定）")
        elif check_result.phase4_review_warning:
            checklist_items.append(
                "[WARNING] 9. Solution 缺 Phase 4 審查證據（阻擋 complete；補審查或加豁免行）"
            )
        else:
            checklist_items.append("[x] 9. Phase 4 審查證據已記錄")
    else:
        checklist_items.append("[--] 9. Phase 4 審查(非 IMP，不適用)")
    if check_result.phase4_reviewer_warning:
        checklist_items[-1] += f"；[WARNING] {check_result.phase4_reviewer_warning}"

    # 項目 10: 規模判準（C1 移植，僅對 IMP/ADJ 顯示，ANA/DOC 豁免）
    if ticket_type_upper_for_checklist in ("ANA", "DOC"):
        checklist_items.append("[--] 10. 規模判準(ANA/DOC，不適用)")
    elif check_result.god_ticket_scale_violations:
        checklist_items.append("[WARNING] 10. Ticket 規模偏大（建議評估拆分）")
    else:
        checklist_items.append("[x] 10. Ticket 規模在建議範圍內")

    # 項目 11: 職責邊界判準（C3 移植，僅對 IMP/ADJ 顯示，ANA/DOC 豁免）
    if ticket_type_upper_for_checklist in ("ANA", "DOC"):
        checklist_items.append("[--] 11. 職責邊界判準(ANA/DOC，不適用)")
    elif check_result.responsibility_scope_violations:
        checklist_items.append("[WARNING] 11. 檔案範圍跨越多個 domain（建議確認職責邊界）")
    else:
        checklist_items.append("[x] 11. 檔案範圍 domain 分散度在建議範圍內")

    # 提前回傳時上方各項讀到的是預設值而非判定結果，整份改為未評估清單
    if not check_result.evaluated:
        checklist_items = build_unevaluated_checklist(
            check_result.task_type, check_result.should_block
        )

    checklist_text = "[Complete 清單]\n" + "\n".join(checklist_items)
    context_parts.append(checklist_text)

    # 同鏈寫入偵測提示（緊接清單，優先於其他訊息）
    if check_result.chained_write_detected:
        context_parts.append(CHAINED_WRITE_INFO_NOTE)
        logger.info("新增同命令鏈滯後讀檔提示")
    if check_result.cli_handover_note:
        context_parts.append(check_result.cli_handover_note)

    # complete --force 旁路 children：列出被旁路的未完成 children（已寫稽核日誌）
    if check_result.force_bypassed_children:
        bypass_list = "\n".join(f"  - {c}" for c in check_result.force_bypassed_children)
        context_parts.append(
            f"[WARNING] complete --force 旁路 children 檢查（Ticket: {ticket_id}）\n"
            f"以下未完成後代被旁路，已寫入稽核日誌 .claude/hook-logs/acceptance-gate/：\n"
            f"{bypass_list}\n"
            "其他阻擋（hook 防護必含項、spawn 一致性、multi_view 非法值等）不受 --force 影響。"
        )
        logger.info("新增 --force 旁路 children 提示")

    # 優先級 1：錯誤或警告訊息
    if check_result.message:
        context_parts.append(check_result.message)

    # 優先級 1.5：[已退場 / PC-091] 原 ANA spawned 非 terminal 警告已移除
    # spawned_tickets 對 ANA 為弱 metadata，不再產生阻擋或專用警告
    if check_result.spawned_non_terminal_warning:
        # 保留輸出邏輯防呼叫端外掛行為，但 orchestrator 已不再 set 此欄位
        context_parts.append(check_result.spawned_non_terminal_warning)

    # 優先級 2：error-pattern 場景 #17 提醒（與 warning_msg 並存觸發）
    # subagent 環境略過：本提醒要求「PM 必須使用 AskUserQuestion」，對
    # subagent 不適用（is_subagent_environment docstring 原始範圍）。
    if check_result.has_new_error_patterns and not is_subagent:
        file_list_formatted = "\n".join(f"  - {f}" for f in (check_result.new_error_pattern_files or []))
        reminder_msg = AskUserQuestionMessages.ERROR_PATTERN_REMINDER.format(
            file_list=file_list_formatted
        )
        context_parts.append(reminder_msg)
        logger.info(f"新增場景 #17 (error-pattern) 提醒")
    elif check_result.has_new_error_patterns:
        logger.info("subagent 環境略過場景 #17 (error-pattern) AskUserQuestion 提醒")

    # 優先級 2.5：error-pattern 衝突提醒（Step 2.7，WARNING 不阻擋）
    if check_result.error_pattern_conflicts:
        all_conflicts = check_result.error_pattern_conflicts
        shown = all_conflicts[:ERROR_PATTERN_CONFLICT_DISPLAY_LIMIT]
        conflict_list_formatted = "\n".join(f"  - {f}" for f in shown)
        conflict_msg = ERROR_PATTERN_CONFLICT_WARNING.format(
            total=len(all_conflicts),
            shown=len(shown),
            conflict_list=conflict_list_formatted,
        )
        context_parts.append(conflict_msg)
        logger.info(f"新增 error-pattern 衝突提醒，衝突數量: {len(check_result.error_pattern_conflicts)}")

    # 優先級 2.6：自定義 H2 警告
    if check_result.custom_h2_sections:
        h2_list_formatted = "\n".join(
            f"  - `## {h2}`" for h2 in check_result.custom_h2_sections
        )
        h2_warning_msg = CUSTOM_H2_WARNING.format(h2_list=h2_list_formatted)
        context_parts.append(h2_warning_msg)
        logger.info(
            f"新增自定義 H2 警告，違規章節數: {len(check_result.custom_h2_sections)}"
        )

    # 優先級 2.7：Layer 1 自檢可觀測性 warning
    if check_result.self_check_warning:
        context_parts.append(check_result.self_check_warning)
        logger.info("新增 Layer 1 自檢可觀測性 warning")

    # 優先級 2.8：Phase 4 審查證據阻擋訊息
    if check_result.phase4_review_warning:
        context_parts.append(check_result.phase4_review_warning)
        logger.info("新增 Phase 4 審查證據阻擋訊息")

    # 優先級 2.9：規模判準 warning
    if check_result.god_ticket_scale_violations:
        violation_list_formatted = "\n".join(
            f"  - {v}" for v in check_result.god_ticket_scale_violations
        )
        context_parts.append(
            GOD_TICKET_SCALE_WARNING.format(violation_list=violation_list_formatted)
        )
        logger.info(
            f"新增規模判準 warning，違規數量: {len(check_result.god_ticket_scale_violations)}"
        )

    # 優先級 2.10：職責邊界判準 warning
    if check_result.responsibility_scope_violations:
        scope_violation_list_formatted = "\n".join(
            f"  - {v}" for v in check_result.responsibility_scope_violations
        )
        context_parts.append(
            RESPONSIBILITY_SCOPE_WARNING.format(violation_list=scope_violation_list_formatted)
        )
        logger.info(
            f"新增職責邊界判準 warning，違規數量: {len(check_result.responsibility_scope_violations)}"
        )

    # 優先級 3：Handoff 方向選擇 場景 #9（無訊息時，sibling >= 2）
    # subagent 環境略過：本提醒要求「PM 必須使用 AskUserQuestion」，對
    # subagent 不適用（is_subagent_environment docstring 原始範圍）。
    if (
        not check_result.message
        and len(check_result.pending_sibling_tickets) >= 2
        and not is_subagent
    ):
        reminder_msg = _build_handoff_reminder(
            ticket_id, check_result.pending_sibling_tickets, project_dir, logger
        )
        if reminder_msg:
            context_parts.append(reminder_msg)
            logger.info(f"新增場景 #9 (Handoff 方向) 提醒，sibling 數量: {len(check_result.pending_sibling_tickets)}")

    # 優先級 4：complete 流程提醒（驗收方式，場景 #1）
    # subagent 環境略過理由同上。
    if (
        not check_result.message
        and len(check_result.pending_sibling_tickets) < 2
        and not is_subagent
    ):
        ticket_type_upper = (check_result.task_type or "").upper()
        priority_upper = (check_result.priority or "").upper()
        is_auto_accept_type = ticket_type_upper in ("DOC", "ANA")
        needs_manual_confirmation = priority_upper == "P0" and not is_auto_accept_type

        if needs_manual_confirmation:
            context_parts.append(AskUserQuestionMessages.COMPLETE_REMINDER)
            logger.info(f"新增場景 #1 (complete 流程) 提醒（P0 Ticket，type={ticket_type_upper}）")
        else:
            logger.info(
                f"跳過場景 #1（自動簡化驗收，priority={priority_upper}, type={ticket_type_upper}）"
            )

    # 優先級 5：complete 後下一步提醒（路由選擇，場景 #2）
    # subagent 環境略過理由同上。
    if not check_result.message and not is_subagent:
        context_parts.append(AskUserQuestionMessages.COMPLETE_NEXT_STEP_REMINDER)
        logger.info("新增場景 #2 (complete 後下一步) 提醒")
    elif not check_result.message:
        logger.info("subagent 環境略過場景 #1/#2/#9 AskUserQuestion 提醒")

    if context_parts:
        output["hookSpecificOutput"]["additionalContext"] = "\n\n".join(context_parts)

    output["check_result"] = {
        "should_block": check_result.should_block,
        "timestamp": datetime.now().isoformat()
    }

    return output


# ============================================================================
# 主入口點輔助函式
# ============================================================================

def _pass_without_decision() -> None:
    """不檢查的路徑：不輸出任何內容，交回平台權限流程。

    輸出 allow 會略過平台的權限提示，等於代用戶核可，故放行不帶 decision。
    """


# 本 hook 會讀票判定的動詞（complete 類與 close）
_SCOPE_VERBS = COMPLETE_VERBS + ("close",)


def _route_by_command_scope(input_data: Optional[Dict[str, Any]], logger) -> Optional[int]:
    """依 ticket 命令實際作用的 repo 分流；回傳結束碼代表已處理，None 代表照常判定。

    - 作用在其他 repo：放行並寫日誌。其他 repo 的票由該 repo 自己的 session 與
      hook 管，不再讀 session repo 的同 ID 票（用戶裁定 2026-11-13）。
    - 目錄含變數、命令替換、`cd -` 等無法靜態解析：擋下，要求改用字面路徑。
    - 同時作用在 session repo 與其他 repo：沿用修改前的判定（讀 session repo）。
    - 其餘（含判不出 repo）：照常判定，讀票根與修改前相同。
    """
    if not input_data or input_data.get("tool_name") != "Bash":
        return None
    tool_input = input_data.get("tool_input") or {}
    command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    if not command:
        return None
    scope = classify_ticket_command_scope(command, _SCOPE_VERBS, input_data.get("cwd") or None)
    if scope == SCOPE_OTHER:
        logger.info("ticket 命令作用在其他 repo，由該 repo 的 session 與 hook 管，放行：%s", command[:200])
        _pass_without_decision()
        return EXIT_SUCCESS
    if scope == SCOPE_UNKNOWN:
        logger.warning("ticket 命令的目錄無法靜態解析，阻擋：%s", command[:200])
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": _UNKNOWN_DIR_MESSAGE,
            }
        }, ensure_ascii=False, indent=2))
        return EXIT_BLOCK
    if scope == SCOPE_MIXED:
        logger.info("ticket 命令同時作用在 session repo 與其他 repo，沿用修改前的判定：%s", command[:200])
    return None


_UNKNOWN_DIR_MESSAGE = (
    "[acceptance-gate] ticket 命令的執行目錄無法靜態解析\n"
    "`cd` 的目錄含變數、命令替換、`cd -` 等，hook 在命令執行前看不出 complete／close "
    "會作用在哪個 repo 的票，也就無法檢查驗收條件。\n"
    "請改用展開後的字面絕對路徑重新執行，例如：(cd /abs/path && ticket track complete <id>)"
)


def _parse_and_validate_input(input_data: Dict[str, Any], logger) -> Optional[Tuple[str, str]]:
    """解析並驗證輸入資料。"""
    if input_data is None:
        logger.debug("輸入資料為 None，跳過驗證")
        _pass_without_decision()
        return None

    if not validate_hook_input(input_data, logger, ("tool_name", "tool_input")):
        logger.error("輸入格式錯誤")
        _pass_without_decision()
        return None

    tool_name = input_data.get("tool_name", "")
    tool_input = extract_tool_input(input_data, logger)
    command = tool_input.get("command", "")

    return tool_name, command


# `ticket track close` 的帶值旗標（對齊 track.py 的 close argparse 定義）。
# 這些旗標的值不是要關閉的票：--resolved-by 必填且值常為票號，--reason-note
# 可能恰為票號；把它們當成關閉對象，會讓「以協調票作 resolved-by 關閉一般票」
# 被協調票的未配對待辦誤擋。
_CLOSE_VALUE_FLAGS = frozenset({"--resolved-by", "--reason", "--reason-note", "--version"})


def _close_positional_args(args: List[str]) -> List[str]:
    """取 close 參數中的位置參數：略過帶值旗標及其值、`--x=v` 形式與其他旗標。"""
    positionals: List[str] = []
    skip_next = False
    for token in args:
        if skip_next:
            skip_next = False
            continue
        if token in _CLOSE_VALUE_FLAGS:
            skip_next = True
            continue
        if token.startswith("-"):
            continue
        positionals.append(token)
    return positionals


def extract_close_ticket_ids(command: str, logger) -> List[str]:
    """掃描 `ticket track close` 命令，回傳要關閉的 Ticket ID（保序、去重）。

    只取 close 的位置參數 ticket_id；`--resolved-by`、`--reason`、`--reason-note`、
    `--version` 的值不納入（它們不是關閉對象）。同一命令串接多個 close 時，
    各自的位置參數皆納入。

    失敗語意：命令無法解析（掃描回 None）時視為非 close 命令，回空清單（fail-open）。
    觸發條件：未閉合引號、管線或 here-string 餵 stdin shell、巢狀過深。
    """
    invocations = find_ticket_track_invocations(command, ("close",))
    if invocations is None:
        logger.warning("close 命令掃描無法解析，略過協調票待辦檢查（fail-open）")
        return []
    return _dedupe([
        token
        for _verb, args in invocations
        for token in _close_positional_args(args)
        if re.fullmatch(TICKET_ID_PATTERN, token)
    ])


def check_close_coordination_todos(
    ticket_ids: List[str], project_dir: Path, logger, action: str = "close"
) -> Optional[Tuple[str, str]]:
    """close 專用：只做協調票未配對用戶待辦檢查，不套用 complete 的其他步驟。

    回傳第一張應擋票的 (ticket_id, message)；皆放行回 None。
    票檔不存在或讀取失敗時略過該張（fail-open，已寫日誌）。
    """
    for ticket_id in ticket_ids:
        ticket_file = find_ticket_file(ticket_id, project_dir, logger)
        if not ticket_file:
            logger.warning(f"close 檢查找不到 Ticket 檔案，略過: {ticket_id}")
            continue
        try:
            content = ticket_file.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error(f"close 檢查讀取票檔失敗，略過 {ticket_id}: {exc}")
            sys.stderr.write(f"[acceptance-gate] close 檢查讀取失敗，放行 {ticket_id}: {exc}\n")
            continue
        should_block, message = check_unpaired_user_todos(
            content, parse_ticket_frontmatter(content), ticket_id, logger, action=action
        )
        if should_block:
            return ticket_id, message
    return None


def _option_value(args: List[str], name: str) -> Optional[str]:
    """取 `--name V` 或 `--name=V` 的值；不存在回 None。"""
    for i, token in enumerate(args):
        if token == name and i + 1 < len(args):
            return args[i + 1]
        if token.startswith(name + "="):
            return token[len(name) + 1:]
    return None


def extract_batch_wave_selectors(command: str, logger) -> List[Tuple[int, str, Optional[str]]]:
    """掃描 `batch-complete --wave N`，回傳 (wave, status, version) 清單。

    失敗語意：掃描無法解析（回 None）、--wave 值非整數時略過該項（fail-open），
    已寫 logger.warning。觸發條件：未閉合引號、管線或 here-string 餵 stdin shell、
    巢狀過深、`--wave abc`。
    """
    invocations = find_ticket_track_invocations(command, ("batch-complete",))
    if invocations is None:
        logger.warning("batch-complete 掃描無法解析，略過 --wave 協調票待辦檢查（fail-open）")
        return []
    selectors: List[Tuple[int, str, Optional[str]]] = []
    for _verb, args in invocations:
        raw_wave = _option_value(args, "--wave")
        if raw_wave is None:
            continue
        if not re.fullmatch(r"\d+", raw_wave):
            logger.warning(f"--wave 值非整數，略過協調票待辦檢查（fail-open）: {raw_wave}")
            continue
        selectors.append((
            int(raw_wave),
            _option_value(args, "--status") or "in_progress",
            _option_value(args, "--version"),
        ))
    return selectors


def expand_wave_coordination_ids(
    selectors: List[Tuple[int, str, Optional[str]]], project_dir: Path, logger
) -> List[str]:
    """把 --wave 展開為符合條件的協調票 ID（frontmatter coordination: true）。

    與 CLI 一致以 wave 與 status 篩選；有 --version 時限該版本目錄，否則掃全部版本
    （hook 不知 CLI 自動選版結果，多擋不少放）。讀檔失敗略過該票並寫日誌（fail-open）。
    """
    ids: List[str] = []
    for wave, status, version in selectors:
        pattern = f"v{version}" if version else "v*"
        for ticket_file in sorted((project_dir / "docs" / "work-logs").glob(f"{pattern}/tickets/*.md")):
            try:
                fm = parse_ticket_frontmatter(ticket_file.read_text(encoding="utf-8"))
            except OSError as exc:
                logger.error(f"wave 展開讀取票檔失敗，略過 {ticket_file.name}: {exc}")
                continue
            if (
                str(fm.get("wave", "")).strip() == str(wave)
                and str(fm.get("status", "")).strip() == status
                and str(fm.get("coordination", "")).strip().lower() == "true"
                and fm.get("id")
            ):
                ids.append(str(fm["id"]))
    return _dedupe(ids)


def _handle_close_command(command: str, logger) -> int:
    """處理非 complete 的 Bash 命令：為 close 執行協調票待辦檢查，輸出 allow/deny。"""
    close_ids = extract_close_ticket_ids(command, logger) if command else []
    blocked = None
    if close_ids:
        project_dir = get_shared_state_root(get_project_root())
        blocked = check_close_coordination_todos(close_ids, project_dir, logger)
    if blocked is None:
        _pass_without_decision()
        return EXIT_SUCCESS
    ticket_id, message = blocked
    logger.warning(f"協調票 {ticket_id} close 被阻擋：未配對用戶待辦")
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "additionalContext": message,
        }
    }, ensure_ascii=False, indent=2))
    return EXIT_BLOCK


def _check_wave_coordination(selectors, logger) -> List[str]:
    """batch-complete --wave：展開協調票並檢查未配對待辦。

    擋下時輸出 deny 並以 SystemExit(EXIT_BLOCK) 結束；無協調票或皆已配對時
    輸出 allow，回空清單（主流程直接放行）。
    """
    project_dir = get_shared_state_root(get_project_root())
    coord_ids = expand_wave_coordination_ids(selectors, project_dir, logger)
    blocked = check_close_coordination_todos(
        coord_ids, project_dir, logger, action="complete"
    ) if coord_ids else None
    if blocked is None:
        _pass_without_decision()
        return []
    ticket_id, message = blocked
    logger.warning(f"協調票 {ticket_id} 經 batch-complete --wave 被阻擋：未配對用戶待辦")
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "additionalContext": message,
        }
    }, ensure_ascii=False, indent=2))
    raise SystemExit(EXIT_BLOCK)


def extract_batch_parent_ids(command: str, logger) -> List[str]:
    """掃描 `batch-complete --parent P`，回傳 P 清單。

    失敗語意：掃描無法解析（回 None）時回空清單（fail-open），已寫 logger.warning。
    觸發條件：未閉合引號、管線或 here-string 餵 stdin shell、巢狀過深。
    """
    invocations = find_ticket_track_invocations(command, ("batch-complete",))
    if invocations is None:
        logger.warning("batch-complete 掃描無法解析，略過 --parent 協調票待辦檢查（fail-open）")
        return []
    return _dedupe([
        value
        for _verb, args in invocations
        for value in [_option_value(args, "--parent")]
        if value
    ])


def expand_parent_coordination_ids(parent_ids: List[str], project_dir: Path, logger) -> List[str]:
    """把 --parent P 展開為 P 的子票中 coordination: true 者（對應 track_batch._collect_ids_from_parent）。

    parent 判定同 CLI：parent_id 或 parent 等於 P。讀檔失敗略過該票並寫日誌（fail-open）。
    """
    ids: List[str] = []
    # backlog 目錄的票也要展開（規則同 ticket skill 的 iter_ticket_dirs；hook 內複製，
    # 待統一為單一實作，另案追蹤）
    work_logs = project_dir / "docs" / "work-logs"
    for ticket_file in sorted((*work_logs.glob("v*/tickets/*.md"),
                               *work_logs.glob("backlog/tickets/*.md"))):
        try:
            fm = parse_ticket_frontmatter(ticket_file.read_text(encoding="utf-8"))
        except OSError as exc:
            logger.error(f"parent 展開讀取票檔失敗，略過 {ticket_file.name}: {exc}")
            continue
        parent = str(fm.get("parent_id") or fm.get("parent") or "").strip()
        if (
            parent in parent_ids
            and str(fm.get("coordination", "")).strip().lower() == "true"
            and fm.get("id")
        ):
            ids.append(str(fm["id"]))
    return _dedupe(ids)


def _check_parent_coordination(command: str, logger) -> None:
    """batch-complete --parent：展開子票協調票並檢查；擋下時輸出 deny 並 SystemExit(EXIT_BLOCK)，否則不輸出。"""
    parent_ids = extract_batch_parent_ids(command, logger)
    if not parent_ids:
        return
    project_dir = get_shared_state_root(get_project_root())
    coord_ids = expand_parent_coordination_ids(parent_ids, project_dir, logger)
    blocked = check_close_coordination_todos(
        coord_ids, project_dir, logger, action="complete"
    ) if coord_ids else None
    if blocked is None:
        return
    ticket_id, message = blocked
    logger.warning(f"協調票 {ticket_id} 經 batch-complete --parent 被阻擋：未配對用戶待辦")
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "additionalContext": message,
        }
    }, ensure_ascii=False, indent=2))
    raise SystemExit(EXIT_BLOCK)


# 票號 token 緊接展開符號（$、${、$(、反引號）：票號在命令字面不完整
_EXPANDED_TICKET_ID_RE = re.compile(TICKET_ID_PATTERN.pattern + r"[.\-]?(?:\$|`)")

EXPANDED_TICKET_ID_BLOCK_MESSAGE = (
    "[acceptance-gate] 阻擋：complete 命令的票號含 shell 展開（%s），"
    "hook 只能掃描命令字面，無法得知實際 complete 哪張票。\n"
    "若截成父票 ID 比對，會以父票專屬的 children 檢查誤判子票。\n"
    "下一步：把命令改寫為字面票號（逐張一條，例如 "
    "`ticket track complete <完整子票 ID>`），不在票號後接 $i、${i}、$(...) 或反引號。"
)


def _find_expanded_ticket_id(command: str) -> Optional[str]:
    """complete 動詞之後，票號緊接展開符號的 token；沒有回傳 None。

    單引號內不展開，先剝除；只掃動詞之後的片段，避免 create 的 --why 長文誤判。
    """
    raw = _RAW_COMPLETE_VERB_RE.search(re.sub(r"'[^']*'", "", command))
    if not raw:
        return None
    match = _EXPANDED_TICKET_ID_RE.search(raw.group(1))
    return match.group(0) if match else None


def _block_on_expanded_ticket_id(command: str, logger) -> None:
    """票號含展開符號時輸出 deny 並 SystemExit(EXIT_BLOCK)；否則不輸出。"""
    token = _find_expanded_ticket_id(command)
    if token is None:
        return
    logger.warning(f"complete 命令票號含 shell 展開 {token}，阻擋並要求改寫為字面票號")
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "additionalContext": EXPANDED_TICKET_ID_BLOCK_MESSAGE % token,
        }
    }, ensure_ascii=False, indent=2))
    raise SystemExit(EXIT_BLOCK)


def _extract_ticket_ids_or_skip(tool_name: str, command: str, logger) -> List[str]:
    """識別 complete 命令並提取全部 Ticket ID；非 complete 或無 ID 時輸出 allow 並回空清單。"""
    if tool_name != "Bash":
        logger.debug(f"非 Bash 工具: {tool_name}，直接放行")
        _pass_without_decision()
        return []

    if not is_complete_command(command):
        logger.debug(f"非 ticket track complete 命令: {command}")
        _pass_without_decision()
        return []

    logger.info(f"識別到 ticket track complete 命令: {command}")

    _check_parent_coordination(command, logger)
    _block_on_expanded_ticket_id(command, logger)

    ticket_ids = extract_ticket_ids_from_command(command, logger)
    if not ticket_ids:
        selectors = extract_batch_wave_selectors(command, logger)
        if selectors:
            return _check_wave_coordination(selectors, logger)
        logger.error("無法從命令中提取 Ticket ID")
        _pass_without_decision()
        return []

    logger.info(f"提取 Ticket ID: {ticket_ids}")
    return ticket_ids


def _extract_ticket_or_skip(tool_name: str, command: str, logger) -> Optional[str]:
    """單一 ID 相容介面：回傳第一個 Ticket ID。"""
    ticket_ids = _extract_ticket_ids_or_skip(tool_name, command, logger)
    return ticket_ids[0] if ticket_ids else None


# ============================================================================
# 主入口點
# ============================================================================

def main() -> int:
    """主入口點 - 驗收流程協調"""
    logger = setup_hook_logging("acceptance-gate")

    try:
        logger.info(CoreMessages.HOOK_START.format(hook_name="Acceptance Gate Hook"))

        # 步驟 1: 解析驗證輸入
        input_data = read_json_from_stdin(logger)

        # 命令作用在其他 repo 時不讀 session repo 的同 ID 票（2026-11-13 起；
        # 原本子 shell cd 到他 repo 時會以 session repo 的同 ID 票誤擋或誤放）
        scope_exit = _route_by_command_scope(input_data, logger)
        if scope_exit is not None:
            return scope_exit

        # 降級 fast-path：
        # ANA 觀察 3d 觸發 1667 次僅 36 Action（2.2%）。
        # 在執行 subagent 偵測 / 完整輸入驗證 / Ticket 提取 / 驗收檢查等
        # 重操作前，先以最低成本判斷命令是否為 ticket track complete；
        # 不是即直接放行，避免每次 Bash 命令都跑完整流程。
        # 此判斷必須先於 effort 短路：effort=low 不可豁免
        # complete 命令的驗收檢查，否則 acceptance-gate 形同虛設
        # （實證：非法 multi_view_status 值藉此成功 complete）。
        _fp_is_complete = False
        if input_data is not None:
            _fp_tool_input = input_data.get("tool_input") or {}
            _fp_command = _fp_tool_input.get("command", "") if isinstance(_fp_tool_input, dict) else ""
            _fp_is_complete = (
                input_data.get("tool_name") == "Bash" and is_complete_command(_fp_command)
            )
            if not _fp_is_complete:
                logger.debug("非 complete 命令：僅檢查 close 的協調票待辦")
                if input_data.get("tool_name") != "Bash":
                    _pass_without_decision()
                    return EXIT_SUCCESS
                return _handle_close_command(_fp_command, logger)

        # Effort 感知（v2.1.133+）：僅記錄 effort 供除錯，
        # 不再作為短路放行條件。此處已確定為
        # ticket track complete 命令（上方 fast-path 保證），故一律
        # 執行完整驗收檢查，effort=low 不豁免。
        effort = get_effort_level(input_data)
        logger.info("effort=%s，命令為 complete，執行完整 acceptance 驗證", effort)

        # subagent 環境僅跳過「PM 必須使用 AskUserQuestion」互動提醒文字
        # （is_subagent_environment docstring 原始範圍），blocking checker
        # （children_completed / hook_protection_acceptance 等）不受影響、
        # 仍對 subagent 生效。修復前此處直接 return EXIT_SUCCESS，使整條
        # 驗收流程（含硬擋）對 subagent 短路；subagent 是本框架絕大多數
        # ticket 執行主體，等同 acceptance-gate 對多數 complete 呼叫從未
        # 真正生效過（實測 hook-logs 證實）。
        is_subagent = is_subagent_environment(input_data)
        if is_subagent:
            logger.info(
                "偵測到 subagent 環境（agent_id=%s），將略過 AskUserQuestion 互動"
                "提醒；blocking checker 與其他 warning 仍照常執行",
                input_data.get("agent_id"),
            )

        parsed = _parse_and_validate_input(input_data, logger)
        if parsed is None:
            return EXIT_SUCCESS
        tool_name, command = parsed
        global _session_dir
        _session_dir = input_data.get("cwd") or None

        # 步驟 2: 識別命令並提取 Ticket ID
        ticket_ids = _extract_ticket_ids_or_skip(tool_name, command, logger)
        if not ticket_ids:
            return EXIT_SUCCESS

        # 步驟 3: 逐一檢查驗收狀態，任一張應擋即以該張為輸出依據並阻擋
        # 讀票面走共用狀態根：linked worktree 內讀主倉庫票面，非 worktree 同 get_project_root
        project_dir = get_shared_state_root(get_project_root())
        ticket_id = ticket_ids[0]
        result = None
        bypass_by_ticket: List[Tuple[str, List[str]]] = []
        for candidate in ticket_ids:
            candidate_result = check_acceptance_status(candidate, project_dir, logger, command)
            if candidate_result.force_bypassed_children:
                bypass_by_ticket.append((candidate, candidate_result.force_bypassed_children))
            if result is None:
                ticket_id, result = candidate, candidate_result
            if candidate_result.should_block:
                ticket_id, result = candidate, candidate_result
                break
        # 皆放行且多張時，任一張的 --force 旁路清單併入輸出（不被首張遮蔽）
        if not result.should_block and len(ticket_ids) > 1 and bypass_by_ticket:
            result = result._replace(
                force_bypassed_children=[
                    f"[{tid}] {line}" for tid, lines in bypass_by_ticket for line in lines
                ],
                force_bypass_command=command,
            )
        result = with_chained_block_note(result, command)
        logger.info(
            f"驗收結果: should_block={result.should_block}, "
            f"has_acceptance={result.has_acceptance}, "
            f"has_new_error_patterns={result.has_new_error_patterns}, "
            f"pending_siblings={len(result.pending_sibling_tickets)}"
        )

        # 步驟 4: 生成輸出並儲存日誌
        output = generate_hook_output(ticket_id, result, project_dir, logger, is_subagent=is_subagent)
        try:
            print(json.dumps(output, ensure_ascii=False, indent=2))
        except Exception as exc:
            if not result.should_block:
                raise
            # 不改用 emit_hook_output：既有輸出為 indent=2 且 allow/deny 共用
            # 含 additionalContext 的同一結構，改用會改變輸出位元組。
            # deny 輸出失敗若沿用原行為會落入下方 except 回 exit 1（放行），
            # 故在此以 exit 2 阻擋（SystemExit 不被 except Exception 攔截）。
            logger.critical(f"deny 輸出失敗，以 exit 2 阻擋: {exc}")
            try:
                sys.stderr.write(f"[deny 輸出失敗，以 exit 2 阻擋] {exc}\n")
            except Exception:
                # stderr 亦不可寫：無通道可回報，仍維持 exit 2 阻擋語意
                pass
            raise SystemExit(EXIT_BLOCK)
        status = "BLOCKED" if result.should_block else "ALLOWED"
        log_entry = f"""[{datetime.now().isoformat()}]
  TicketID: {ticket_id}
  Status: {status}

"""
        save_check_log("acceptance-gate", log_entry, logger)

        # 步驟 5: 決定 exit code
        if result.should_block:
            logger.warning(
                f"Acceptance Gate Hook：{describe_block_reason(result)}，阻止執行"
            )
            return EXIT_BLOCK
        logger.info("Acceptance Gate Hook 檢查完成：允許執行")
        return EXIT_SUCCESS

    except Exception as e:
        logger.critical(f"Hook 執行錯誤: {e}", exc_info=True)
        sys.stderr.write(f"[acceptance-gate] Hook 執行錯誤: {e}\n")
        # fail-open 不帶 permissionDecision：交回平台權限流程，不代用戶核可
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "additionalContext": "Hook 執行錯誤，詳見日誌: .claude/hook-logs/acceptance-gate/"
            },
            "error": {"type": type(e).__name__, "message": str(e)}
        }, ensure_ascii=False, indent=2))
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "acceptance-gate"))
