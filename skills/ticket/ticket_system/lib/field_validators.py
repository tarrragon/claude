"""建票參數的欄位合法性驗證。

建票前需確認多類欄位的形態與所指對象是否成立：where.files 的路徑 token 形態、
blockedBy 所引用的 ticket 是否存在且未完成、source_ticket 是否存在、
decision_tree 三參數是否齊備並可組成 decision_tree_path。這些檢查共通的性質是
**在任何持久化動作之前執行**——驗證失敗即中止建票，不留下半成品。

自 commands/create.py 抽出（分群結論第 C+D 群）：where 驗證與關聯欄位
驗證合併為單一模組，因兩者皆為「建票前的欄位合法性檢查」，分成兩個模組會讓呼叫端
import 兩次同性質函式。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from ticket_system.lib.blocker_resolution import resolve_blocker
from ticket_system.lib.command_lifecycle_messages import CreateMessages
from ticket_system.lib.constants import (
    STATUS_COMPLETED,
    STATUS_IN_PROGRESS,
    WHEN_TICKET_REF_RE,
)
from ticket_system.lib.cycle_detector import LoadFn, ancestor_ids, find_wait_cycle
from ticket_system.lib.messages import (
    ErrorEnvelope,
    format_error,
    format_info,
    format_warning,
)
from ticket_system.lib.ticket_loader import list_tickets, load_ticket
from ticket_system.lib.ticket_validator import (
    extract_version_from_ticket_id,
    validate_blocked_by,
    validate_ticket_id,
)


def resolve_reference_version(fallback_version: str, referenced_id: str) -> str:
    """回傳載入被引用 ticket 應使用的版本。

    以被引用 ID 自身的版本前綴為準（跨版本關聯）；ID 不含版本前綴時
    退回 fallback_version（目標票所在版本）。只決定版本，載入仍由呼叫端
    模組層的 load_ticket 執行，以維持既有 patch 點。
    """
    return extract_version_from_ticket_id(referenced_id) or fallback_version


def _with_cross_version_dependencies(
    version_tickets: List[Dict],
    blocked_by: List[str],
) -> List[Dict]:
    """回傳版本內票集合補上 blocked_by 可達的跨版本票，供循環偵測建圖。

    循環偵測的圖只含傳入的票；跨版本的依賴若不在其中，環會在版本邊界斷開而
    被漏判。從 blocked_by 沿 blockedBy 遍歷，缺席的票以 resolve_blocker 跨版本取得。
    """
    ticket_map = {t.get("id"): t for t in version_tickets}
    extra: List[Dict] = []
    seen = set()
    stack = list(blocked_by)
    while stack:
        dep_id = stack.pop()
        if not dep_id or dep_id in seen:
            continue
        seen.add(dep_id)
        dep = resolve_blocker(dep_id, ticket_map)
        if dep is None:
            continue
        if dep_id not in ticket_map:
            extra.append(dep)
        next_deps = dep.get("blockedBy") or []
        stack.extend(next_deps if isinstance(next_deps, list) else [])
    return version_tickets + extra


def ancestor_hint(
    ticket_id: str,
    blocked_by: List[str],
    load_fn: LoadFn,
    unchanged_note: str,
) -> Optional[str]:
    """blocked_by 含祖先票時回傳錯誤提示，否則 None。祖先是否終態不影響。"""
    ancestors = ancestor_ids(ticket_id, load_fn)
    hits = [bid for bid in blocked_by if bid in ancestors]
    if not hits:
        return None
    return (
        f"{ticket_id} 不能依賴自己的祖先票：{', '.join(hits)}。"
        "父票要等子票完成，互相等待會鎖死；先後關係請寫在 when 欄；"
        f"{unchanged_note}"
    )


def _reject_blocked_by(errno: str, hint: str) -> bool:
    print(format_error(ErrorEnvelope(
        component="create",
        action="validate_blocked_by",
        errno=errno,
        hint=hint,
    )))
    return False


def validate_blocked_by_references(
    version: str,
    ticket_id: str,
    blocked_by: Optional[List[str]],
) -> bool:
    """
    驗證 blockedBy 欄位的存在性和循環依賴。

    依序執行：
    1. 存在性檢查：所有 blockedBy 中的 Ticket ID 必須存在
    2. 祖先依賴檢查：不得依賴自己的祖先票
    3. 循環依賴檢測：blockedBy 與父子等待關係合併後不應成環

    Args:
        version: Ticket 版本號
        ticket_id: 當前要建立的 Ticket ID
        blocked_by: blockedBy 欄位清單（可為 None）

    Returns:
        bool: True 表示驗證通過，False 表示有錯誤（已輸出錯誤訊息）
    """
    # Guard Clause：無 blockedBy 欄位
    if not blocked_by:
        return True

    # 驗證 1：blockedBy 存在性檢查
    for bid in blocked_by:
        blocked_ticket = load_ticket(resolve_reference_version(version, bid), bid)
        if blocked_ticket is None:
            print(format_error(ErrorEnvelope(
                component="create",
                action="validate_blocked_by",
                errno="BLOCKED_BY_NOT_FOUND",
                hint=f"找不到依賴的 Ticket: {bid}（請確認 ID 正確且已建立）",
            )))
            return False

    def load_fn(tid: str) -> Optional[Dict]:
        return load_ticket(resolve_reference_version(version, tid), tid)

    hint = ancestor_hint(ticket_id, blocked_by, load_fn, "本票未建立")
    if hint:
        return _reject_blocked_by("BLOCKED_BY_ANCESTOR", hint)

    # 驗證 2：blockedBy 循環依賴檢測
    all_tickets = _with_cross_version_dependencies(
        list_tickets(version), blocked_by
    )
    valid, cycle_msg, cycle_path = validate_blocked_by(
        ticket_id,
        blocked_by,
        all_tickets
    )
    if not valid and cycle_msg:
        return _reject_blocked_by("BLOCKED_BY_CYCLE", cycle_msg)

    wait_cycle = find_wait_cycle(ticket_id, blocked_by, load_fn)
    if wait_cycle:
        return _reject_blocked_by(
            "BLOCKED_BY_CYCLE", f"設定依賴會產生循環：{wait_cycle}"
        )

    return True


def check_when_blocked_by_consistency(
    when: Optional[str],
    blocked_by: Optional[List[str]],
) -> None:
    """檢查 when 欄位提及的 ticket 引用是否已同步進 blockedBy（僅警告，不阻擋）。

    when 欄位若命中短格式 ticket 引用（如「W3-<序號>」）但 blockedBy 為空，
    代表此依賴未進入結構化欄位，dashboard/runqueue 的 ready 判定會忽略此依賴
    恆為真。僅發 WARNING：when 句型含方向性語彙（「先於」「協調」）或顯性
    不阻塞宣告（「即刻可執行」）時依賴方向可能與 blockedBy 相反，不可機械
    阻擋建票（2026-08-20）。

    Args:
        when: when 欄位原始字串（可為 None）
        blocked_by: blockedBy 欄位清單（可為 None）
    """
    if blocked_by:
        return
    if not when:
        return

    matches = WHEN_TICKET_REF_RE.findall(when)
    if not matches:
        return

    deduped = list(dict.fromkeys(matches))  # 去重且保留出現順序
    # 敘述位置用頓號（人類閱讀）；指令範例位置用空格（set-blocked-by 的
    # value 為單一 positional，要求空格分隔多個 ID，見 `set-blocked-by --help`）
    print(format_warning(
        CreateMessages.WHEN_BLOCKED_BY_INCONSISTENT_WARNING,
        ref_ids_display="、".join(deduped),
        ref_ids_cli=" ".join(deduped),
    ))


def validate_decision_tree_params(
    entry: Optional[str],
    decision: Optional[str],
    rationale: Optional[str],
) -> bool:
    """驗證 decision_tree 參數值的基本正確性。

    檢查內容：
    1. 無空字串值

    Args:
        entry: entry_point 參數值
        decision: final_decision 參數值
        rationale: rationale 參數值

    Returns:
        True 如果驗證通過，False 如果有空字串或其他問題
    """
    params = [(entry, "entry_point"), (decision, "final_decision"), (rationale, "rationale")]
    for value, name in params:
        if value == "":  # 空字串值
            print(format_error(ErrorEnvelope(
                component="create",
                action="validate_decision_tree",
                errno="DECISION_TREE_EMPTY_VALUE",
                hint=f"欄位 {name} 不可為空字串",
            )))
            return False
    return True

def build_decision_tree_path(
    entry: Optional[str],
    decision: Optional[str],
    rationale: Optional[str],
    is_child: bool,
    ticket_type: str,
) -> Optional[Dict[str, str]]:
    """驗證並構建 decision_tree_path 字典。

    邏輯：
    1. 豁免條件：子任務（is_child=True）或 DOC 類型
    2. 豁免時無參數 → 返回 None
    3. 豁免時有完整參數 → 返回字典（驗證後）
    4. 豁免時部分參數 → raise ValueError（拒絕）
    5. 非豁免時無參數 → 返回 None（不提前退出，交 _validate_create_checklist
       與其他必填欄位一次列全）
    6. 非豁免時有完整參數 → 返回字典（驗證後）
    7. 非豁免時部分參數 → raise ValueError（拒絕，保留參數級精確 hint）

    Args:
        entry: --decision-tree-entry 參數值
        decision: --decision-tree-decision 參數值
        rationale: --decision-tree-rationale 參數值
        is_child: 是否為子任務（args.parent 非空）
        ticket_type: Ticket 類型（args.type）

    Returns:
        - Dict[str, str]：包含 entry_point, final_decision, rationale 三個鍵
        - None：豁免且無參數

    Raises:
        ValueError: 驗證失敗（參數不完整或其他問題）
    """
    # 判斷是否豁免
    is_exempted = is_child or ticket_type == "DOC"

    # 計算提供的參數個數
    params = [entry, decision, rationale]
    provided_count = sum(1 for p in params if p is not None)

    # 使用 early return 簡化邏輯
    if provided_count == 0:
        # 無參數：豁免或非豁免皆 return None，不在此提前退出。
        # 非豁免全缺交給 _validate_create_checklist 的 decision_tree_path
        # 完整性檢查，與 when/who/how_strategy 等必填一次列全，避免跨階段
        # 分批報錯造成多輪試錯（對齊本檔 why 修復）。
        # PARTIAL（provided_count 1-2）與 EMPTY_VALUE 仍即時精確報錯，不退化。
        return None

    if provided_count == 3:
        # 完整三參數 - 驗證後返回字典
        if not validate_decision_tree_params(entry, decision, rationale):
            raise ValueError("決策樹參數驗證失敗")
        return {
            "entry_point": entry,
            "final_decision": decision,
            "rationale": rationale,
        }

    # 部分參數 - 全部拒絕
    if is_exempted:
        print(format_error(ErrorEnvelope(
            component="create",
            action="build_decision_tree",
            errno="EXEMPTED_PARTIAL_PARAMS",
            hint="子任務或 DOC 類型可豁免 decision-tree 參數，但若提供必須三參數齊備",
        )))
    else:
        missing_fields = []
        if entry is None:
            missing_fields.append("entry_point")
        if decision is None:
            missing_fields.append("final_decision")
        if rationale is None:
            missing_fields.append("rationale")
        print(format_error(ErrorEnvelope(
            component="create",
            action="build_decision_tree",
            errno="DECISION_TREE_MISSING_PARTIAL",
            hint=f"缺少欄位: {', '.join(missing_fields)}（三參數必須齊備）",
        )))
    raise ValueError("決策樹參數不完整")

def validate_where_file_token(token: str) -> tuple:
    """驗證單一 --where 路徑 token 是否為合法檔案路徑。

    防護 where.files 髒值：曾出現將 'key=value' 形式（如 src=.claude/x、
    layer=core）誤當路徑傳入 --where，髒值寫進 where.files 後致下游路徑
    分類器誤判（含前綴的 token 被當非框架路徑），級聯成派發誤診。

    判定規則：取路徑「第一段」（首個 '/' 之前的字串），若其中含 '='，
    視為 key=value 前綴髒值並 reject。'=' 出現在第一段之後（路徑中段或
    檔名）屬合法檔名字元，放行。空字串由上游過濾，此處視為合法。

    Args:
        token: 單一路徑 token

    Returns:
        (is_valid, hint) tuple：
        - is_valid: True 表示合法路徑；False 表示髒值
        - hint: 髒值時的修正提示（含剝除前綴後的建議路徑）；合法時為空字串
    """
    if not token:
        return True, ""

    first_segment = token.split("/", 1)[0]
    if "=" not in first_segment:
        return True, ""

    # 第一段含 '='：視為 key=value 前綴髒值，提供剝除前綴的修正建議
    stripped = token.split("=", 1)[1]
    hint = (
        f"路徑 token 含非路徑前綴（'='）於首段: '{token}'。"
        f"請改用純路徑，例如剝除前綴後的 '{stripped}'"
    )
    return False, hint

def validate_where_files(tokens: List[str]) -> List[str]:
    """批次驗證 --where 路徑 token，收集所有髒值錯誤訊息。

    Args:
        tokens: 已 strip 的路徑 token 列表

    Returns:
        錯誤訊息列表（每個髒值 token 一條）；全部合法時回空 list
    """
    errors: List[str] = []
    for token in tokens:
        is_valid, hint = validate_where_file_token(token)
        if not is_valid:
            errors.append(hint)
    return errors


# 讀取型建議預設的 ticket type（ANA/DOC 建票時不知會碰哪些檔案而先宣告目錄，
# 屬合理場景，優先建議加 ::read 而非改精確路徑；其餘型別優先建議改精確路徑）
_READ_SUGGESTED_TYPES = frozenset({"ANA", "DOC"})


def directory_declaration_warnings(
    tokens: List[str], ticket_type: Optional[str] = None
) -> List[str]:
    """批次檢查 where.files token 是否為目錄級宣告，回傳 WARNING 訊息清單
    （PC-BAL-040：create / set-where 對目錄級宣告發 WARNING，非硬擋——建票
    時檔案未必可知；`ticket track dispatch` 對無 `::read` 的目錄級寫入宣告
    才硬擋，見 track_dispatch.py）。

    token 已帶 `::read` 標記者不觸發 WARNING（唯讀宣告本就不會造成寫入衝突，
    是本規則要豁免的合法用法，非漏檢）。

    Args:
        tokens: 已 strip 的 where.files token 清單（未剝除意圖標記）
        ticket_type: 票類型（ANA/DOC 預設建議加 ::read，其餘建議改精確路徑）

    Returns:
        WARNING 訊息清單（每個目錄級宣告一條）；全部合法或皆為 ::read 時回空 list
    """
    from ticket_system.lib.file_conflict import is_directory_declaration, parse_file_intent

    warnings: List[str] = []
    suggest_read = ticket_type in _READ_SUGGESTED_TYPES
    for token in tokens:
        path, intent = parse_file_intent(token)
        if intent == "read":
            continue
        if not is_directory_declaration(path):
            continue
        stripped = path.rstrip("/")
        template = (
            CreateMessages.DIRECTORY_DECLARATION_WARNING_READ_SUGGESTED
            if suggest_read
            else CreateMessages.DIRECTORY_DECLARATION_WARNING
        )
        warnings.append(format_warning(template, path=path, stripped=stripped))
    return warnings

def missing_where_paths(project_root: Path, tokens: List[str]) -> List[str]:
    """回傳 where.files token 清單中，在 project_root 下不存在的路徑清單。

    純存在性檢查，不做形態或語意判斷（是否為新建語意、是否為目錄級宣告等
    交由呼叫端判斷）。輸入 token 允許帶 `::read` / `::write` 意圖標記，本函式
    以 `parse_file_intent` 剝除後再檢查存在性；回傳值保留原始 token 字面值，
    供呼叫端原樣顯示於 WARNING。供 create / set-where / dispatch-readiness
    三處防線共用。

    Args:
        project_root: 專案根目錄（呼叫端以 `ticket_system.lib.paths.get_project_root`
            解析後傳入，本函式不自行解析，維持純函式可測性）
        tokens: 待檢查的 where.files token 清單（已 strip，可含 `::read` 等標記）

    Returns:
        不存在的路徑 token 清單（保留原始字面值與輸入順序）；全部存在時回空 list
    """
    from ticket_system.lib.file_conflict import parse_file_intent

    missing: List[str] = []
    for token in tokens:
        if not token:
            continue
        path, _intent = parse_file_intent(token)
        if not (project_root / path).exists():
            missing.append(token)
    return missing


def validate_source_ticket_arg(args: argparse.Namespace) -> bool:
    """Step 1.5：--source-ticket 參數前置驗證（PC-073）。

    檢查順序（fail-fast，三視角共識）：
    1. 互斥檢查：--source-ticket 與 --parent 不可同用
    2. ID 格式檢查：沿用 validate_ticket_id
    3. 存在性檢查：載入 source ticket
    4. 狀態警告：completed / in_progress 皆允許但顯示 WARNING（allow + warning，
       不阻擋）。in_progress 分支在建票當下就提示改掛上游，取代原本依賴 PM
       記得告知的文件條款（parallel-dispatch.md）

    所有錯誤路徑在持久化前結束；fail-fast 順序一致。

    Args:
        args: 命令行參數（含 source_ticket 和 parent）

    Returns:
        bool: True 表示驗證通過（或未提供 --source-ticket）；False 表示應 early return 1
    """
    # Guard Clause：未提供 --source-ticket 則跳過
    if not args.source_ticket:
        return True

    # 子步驟 1：互斥檢查（最先；測試 B4 的 ordering 斷言依此成立）
    if args.parent:
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_source_ticket",
            errno="SOURCE_PARENT_MUTUALLY_EXCLUSIVE",
            hint="--source-ticket 與 --parent 不可同時使用（前者為衍生關係，後者為父子關係）",
        )))
        return False

    # 子步驟 2：ID 格式檢查（沿用 validate_ticket_id）
    if not validate_ticket_id(args.source_ticket):
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_source_ticket",
            errno="INVALID_TICKET_ID_FORMAT",
            hint=f"--source-ticket ID 格式無效: {args.source_ticket}",
        )))
        return False

    # 子步驟 3：存在性檢查
    source_version = extract_version_from_ticket_id(args.source_ticket)
    if source_version is None:
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_source_ticket",
            errno="SOURCE_TICKET_NOT_FOUND",
            hint=f"無法從 ID 推斷版本: {args.source_ticket}",
        )))
        return False
    source_ticket = load_ticket(source_version, args.source_ticket)
    if source_ticket is None:
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_source_ticket",
            errno="SOURCE_TICKET_NOT_FOUND",
            hint=f"找不到 source ticket: {args.source_ticket}（請確認 ID 正確且檔案存在）",
        )))
        return False

    # 子步驟 4：狀態警告（allow + warning；不阻擋）
    if source_ticket.get("status") == STATUS_COMPLETED:
        print(format_warning(
            CreateMessages.SOURCE_TICKET_COMPLETED_WARN,
            source_id=args.source_ticket,
        ))
        # 非 ANA type 無額外警告（pepper §8 決策：消除特例）
    elif source_ticket.get("status") == STATUS_IN_PROGRESS:
        parent_id = source_ticket.get("parent_id")
        parent_hint = f"（--parent {parent_id}）" if parent_id else ""
        print(format_warning(
            CreateMessages.SOURCE_TICKET_IN_PROGRESS_WARN,
            source_id=args.source_ticket,
            parent_hint=parent_hint,
        ))

    return True


def _is_pushed_to_canonical(rel_path: str) -> bool:
    """判斷相對 `.claude/` 的路徑是否會被 sync-push 推到 canonical。

    判準與推送範圍共用 `.claude/lib/sync_exclude_manifest.py`
    （`load_sync_skills_config` / `should_exclude_skill` / `should_exclude`），
    不另寫一份 private 判斷，避免閘門與推送範圍分岐。

    接法：`claude_lib_loader.load_claude_lib` lazy 載入（ticket CLI 的
    sys.path 不含 `.claude/lib`，此為 identity_guard 等既有模組的同一
    做法）。manifest 不可用或設定檔解析失敗時回 True（維持原本「`.claude/`
    下皆視為會推送」的保守行為，寧可多擋不可漏擋）。
    """
    from ticket_system.lib.claude_lib_loader import find_claude_dir, load_claude_lib

    manifest = load_claude_lib("sync_exclude_manifest")
    claude_dir = find_claude_dir("sync_exclude_manifest.py")
    if manifest is None or claude_dir is None:
        return True
    try:
        config = manifest.load_sync_skills_config(claude_dir)
    except ValueError as exc:
        # 設定無效：manifest 已寫 stderr；此處退回保守判定並留下可見訊息
        sys.stderr.write(
            f"[portable_issue_gate] sync-skills.yaml 無法解析，"
            f"視為會推送: {exc}\n"
        )
        return True

    rel = Path(rel_path)
    if manifest.should_exclude(rel):
        return False
    parts = rel.parts
    if len(parts) >= 2 and parts[0] == "skills":
        return not manifest.should_exclude_skill(parts[1], config, "push")
    return True


def is_portable_where_files(tokens: List[str]) -> bool:
    """判斷 where.files 是否全數落在 `.claude/` 之下且會被推送（可攜問題判準）。

    可攜問題定義：替換掉專案名稱與路徑後仍成立、根源在 `.claude/` 通用資產的
    問題（見 `.claude/skills/framework-issue/SKILL.md`「決策入口」）。此判準
    只做路徑層級的機械檢查——不判斷 why/語意，因語意判準誤擋成本高會推高
    建票摩擦力，而路徑判準機械可判、零誤判。

    「通用資產」以 sync-push 的推送範圍為準：sync-skills.yaml 宣告 private
    （或 mode=select 下不在 include）的 skill 屬專案特化，不算可攜。

    Args:
        tokens: 已 strip 的 where.files token 清單（可含 `::read` 等意圖標記）

    Returns:
        bool: True 表示全數落在 `.claude/` 之下，且至少一條路徑會被推送到
        canonical；空清單、含任一非 `.claude/` 路徑、或 `.claude/` 路徑
        全屬不推送範圍回 False（非可攜，不觸發閘門）
    """
    from ticket_system.lib.file_conflict import parse_file_intent

    if not tokens:
        return False
    any_pushed = False
    for token in tokens:
        if not token:
            return False
        path, _intent = parse_file_intent(token)
        if not path.startswith(".claude/"):
            return False
        if _is_pushed_to_canonical(path[len(".claude/"):]):
            any_pushed = True
    return any_pushed


_DEDUP_ISSUE_REF_RE = re.compile(
    r"(?:[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*#[1-9][0-9]*"
    r"|#?[1-9][0-9]*)"
)


def _is_valid_dedup_value(value: str) -> bool:
    """`--dedup-checked` 值：none，或逗號分隔的 issue 參照（#N、N、owner/repo#N）。"""
    if value.strip().lower() == "none":
        return True
    # 只剝空格與 tab：換行等其他空白視為不合法，不被 strip 吞掉
    parts = [p.strip(" \t") for p in value.split(",")]
    return all(_DEDUP_ISSUE_REF_RE.fullmatch(p) for p in parts)


def validate_portable_issue_gate(
    where_files: List[str],
    dedup_checked: Optional[str],
    dedup_keywords: Optional[List[str]] = None,
) -> bool:
    """可攜問題分流硬閘門。

    where.files 非空且全數以 `.claude/` 開頭時視為可攜問題：正確載體是
    canonical framework issue（tarrragon/claude），非本地 ticket——
    quality-baseline 規則 5「發現即建立」的預設載體是本地 ticket，但可攜
    問題的合法收件方不是它，兩者之間原本沒有分流閘門，導致本地池累積重複
    問題（實證：單一 session 內新建的多張票中，多數問題在 canonical 已有
    open issue，全程未查重）。既有的 where.files 撞檔熱度提示（僅警告不
    阻擋）已證實對此類失效無效（同一提示連續被略過），故本閘門為硬擋。

    `--dedup-checked` 必須同時帶查重結論本身（命中的 issue 號或 `none`），
    不接受純旗標存在——只給旗標不給結論等同宣稱查過但未留下可覆核的結論。

    命中 issue 不等於不該建票：`framework-issue` 的核心模型是「ticket 記
    執行，issue 記問題」（見該 skill〈定位〉）。若本票要做的是記錄/分析
    問題本身（問題可完整寫進 issue 文字），命中既有 issue 應 observe 附加
    後不建本地票；但若本票要做的是執行程式碼變更（該 issue 解法在本
    consumer 的落地實作），即使命中 issue 仍應建票——issue 號本身就是
    查重結論，執行不能只靠一段文字代替。此閘門只做路徑層級判準，無法
    區分這兩種情況，故訊息把判斷交還給建票者，見 hint 內的分流提問。

    Args:
        where_files: 已 strip 的 where.files token 清單
        dedup_checked: `--dedup-checked` 參數值（查重結論：issue 號或 "none"；
            未提供或空字串視為未給結論）
        dedup_keywords: `--dedup-keywords` 參數值。結論為 "none" 時必填
            （非空白關鍵字至少一組）：未查重填 none 與已查重得 none 在票面
            無從區分，關鍵字寫入〈查重紀錄〉供覆核。issue 號結論不需要。

    Returns:
        bool: True 表示通過（非可攜，或可攜但已附查重結論）；False 表示
        應阻擋建票（已印出錯誤與範本，呼叫端應 return None/1）
    """
    if not is_portable_where_files(where_files):
        return True

    if dedup_checked:
        if not _is_valid_dedup_value(dedup_checked):
            print(format_error(ErrorEnvelope(
                component="create",
                action="portable_issue_gate",
                errno="PORTABLE_ISSUE_DEDUP_VALUE_INVALID",
                hint=(
                    f"--dedup-checked 的值 {dedup_checked!r} 不合法：只接受 "
                    "none，或 issue 參照（#N、N、owner/repo#N，可逗號分隔"
                    "多個）。no、-、0、n/a 等值無法覆核，視同未查重。範例：\n"
                    "     --dedup-checked '#102'\n"
                    "     --dedup-checked tarrragon/claude#102,#105\n"
                    "     --dedup-checked none --dedup-keywords "
                    "\"關鍵字一\" \"關鍵字二\""
                ),
            )))
            return False
        if dedup_checked.strip().lower() == "none" and not any(
            (k or "").strip() for k in (dedup_keywords or [])
        ):
            print(format_error(ErrorEnvelope(
                component="create",
                action="portable_issue_gate",
                errno="PORTABLE_ISSUE_DEDUP_KEYWORDS_MISSING",
                hint=(
                    "--dedup-checked none 必須同時附 --dedup-keywords"
                    "（查重所用的關鍵字，一至多組）：未查重填 none 與已查重"
                    "得 none 在票面無從區分，關鍵字會逐字寫入新票 Problem "
                    "Analysis〈查重紀錄〉供覆核。範例：\n"
                    "     --dedup-checked none --dedup-keywords "
                    "\"關鍵字一\" \"關鍵字二\"\n"
                    "  查重指令範本：python3 .claude/skills/framework-issue/"
                    "scripts/section_comment.py dedup --keywords "
                    "\"關鍵字一\" \"關鍵字二\""
                ),
            )))
            return False
        return True

    print(format_error(ErrorEnvelope(
        component="create",
        action="portable_issue_gate",
        errno="PORTABLE_ISSUE_UNDEDUPED",
        hint=(
            "where.files 全數落在 .claude/ 之下，判定為可攜問題（跨專案可"
            "重現、根源在框架通用資產）。請先查重，再判斷這張票是「記錄/"
            "分析問題」還是「執行程式碼變更」——兩者處置不同：\n\n"
            "  1) 查重指令範本：\n"
            "     python3 .claude/skills/framework-issue/scripts/"
            "section_comment.py dedup --keywords \"關鍵字一\" \"關鍵字二\"\n\n"
            "  2) 判斷本票性質（ticket 記執行，issue 記問題）：\n"
            "     a) 本票只記錄/分析問題本身（問題可完整寫進 issue 文字）→ "
            "命中既有 issue 用 observe 附加，不建本地票；未命中則到 issue "
            "補區段，同樣不建本地票\n"
            "     b) 本票要執行程式碼變更（修改 .claude/）→ 此分支只適用主控方"
            "（CLAUDE.md 宣告為框架主控方的專案；角色判定見 framework-issue "
            "skill escalation-flow〈角色：主控方與 consumer〉）。主控方命中 "
            "issue 不代表不該建票，issue 號本身就是查重結論，加 "
            "--dedup-checked <issue 號> 建票執行；--why 建議引用該 issue "
            "號說明本票與其關係\n"
            "        consumer 不走此分支：到 issue 回報（以 observe 附加既有 "
            "issue，或開新 issue，附 .claude/VERSION），不建修改 .claude/ "
            "的本地票（下次 sync-pull 會覆蓋）\n"
            "     c) 查重確認全框架皆未命中 → --dedup-checked none "
            "--dedup-keywords \"關鍵字一\" \"關鍵字二\" 建票（none 必須附"
            "查重所用關鍵字），並視情況同步在 canonical 開新 issue\n\n"
            "  3) 帶查重結論重新執行本次建票，例如：\n"
            "     --dedup-checked '#102'  或  --dedup-checked none "
            "--dedup-keywords \"關鍵字一\" \"關鍵字二\""
        ),
    )))
    return False


def validate_discovered_during_arg(args: argparse.Namespace) -> bool:
    """--discovered-during 參數前置驗證：與 --source-ticket 互斥。

    --discovered-during 標記發現衍生（執行中撞到跨主題問題，記錄脈絡但
    不繼承主題），與 --source-ticket 的規劃衍生語意（繼承上游主題）互相
    矛盾，兩者同時指定時直接拒絕。

    只做互斥檢查，不做 ID 格式/存在性檢查：與 --source-ticket 不同，
    discovered_during 只作血緣記錄，不驅動 update_source_spawned_tickets
    等後續持久化步驟，無需同等的驗證深度。

    Args:
        args: 命令行參數（含 discovered_during 和 source_ticket）

    Returns:
        bool: True 表示驗證通過（或未提供 --discovered-during）；
              False 表示應 early return 1
    """
    if not getattr(args, "discovered_during", None):
        return True

    if args.source_ticket:
        print(format_error(ErrorEnvelope(
            component="create",
            action="validate_discovered_during",
            errno="DISCOVERED_DURING_SOURCE_MUTUALLY_EXCLUSIVE",
            hint=(
                "--discovered-during 與 --source-ticket 不可同時使用"
                "（前者為發現衍生，記錄脈絡但不繼承主題；後者為規劃衍生，"
                "繼承上游主題）"
            ),
        )))
        return False

    return True


def validate_version_scope_gate(
    version: str,
    ticket_type: str,
    action: str,
    scope_blocker: Optional[str],
    coordination: bool = False,
) -> bool:
    """版本範圍凍結硬閘門（僅根票，子票由呼叫端不經此函式）。

    協調票（`coordination=True`）不計入版本範圍，一律放行。

    todolist.yaml 版本條目標 `scope: frozen` 時，該版本判定為「範圍已凍結
    不再收新根票」——與可攜問題分流閘門同形：預設路徑（建票）需被硬擋，
    才能逼出「這張票該不該進這個版本」的判斷，而非靜默流入既有池。

    `--scope-blocker` 須帶非空理由才放行，僅給旗標或給空字串仍視為未給
    理由（與 `validate_portable_issue_gate` 的 `--dedup-checked` 同一設計：
    只給旗標不給結論等同宣稱評估過但未留下可覆核的理由）。

    Args:
        version: 已解析的版本號（無 v 前綴，如 "0.1.0"）
        ticket_type: Ticket 類型（IMP, ANA, DOC 等）
        action: --action 參數值
        scope_blocker: `--scope-blocker` 參數值（放行理由；未提供或空字串
            視為未給理由）
        coordination: `--coordination` 是否帶上（協調票免凍結檢查）

    Returns:
        bool: True 表示通過（協調票、版本未凍結，或已凍結但附放行理由）；
        False 表示應阻擋建票（已印出錯誤與二擇一處置，呼叫端應 return 1）
    """
    from ticket_system.lib.version import (
        is_version_scope_frozen,
        suggest_overflow_version,
    )

    frozen = is_version_scope_frozen(version)

    if coordination:
        if scope_blocker:
            print(format_warning(
                "[WARNING] 協調票免凍結檢查，不需要 --scope-blocker；寫入後會擋下 "
                "{version} 的發版",
                version=version,
            ))
        elif frozen:
            print(format_info(
                "[版本範圍凍結] 協調票不計入範圍，免凍結檢查",
            ))
        return True

    if not frozen:
        if scope_blocker:
            print(format_warning(
                "[WARNING] 版本 {version} 未凍結，這個阻擋只在發 {version} 時檢查；"
                "要擋的是已凍結版本時請以 --version 指定",
                version=version,
            ))
        return True

    if scope_blocker:
        print(format_warning(
            "[版本範圍凍結] {version} 已標記 scope: frozen，以 --scope-blocker "
            "理由放行：{reason}",
            version=version,
            reason=scope_blocker,
        ))
        return True

    overflow = suggest_overflow_version(version, ticket_type, action)
    overflow_hint = (
        f"建議溢出目標: {overflow[0]}（{overflow[1]}）"
        if overflow
        else "無法計算溢出目標（版本格式異常）"
    )

    print(format_error(ErrorEnvelope(
        component="create",
        action="version_scope_gate",
        errno="VERSION_SCOPE_FROZEN",
        hint=(
            f"版本 {version} 已標記 scope: frozen（範圍已凍結，不再收新根"
            f"票）。{overflow_hint}\n\n"
            "請二擇一：\n"
            f"  1) --version {overflow[0] if overflow else '<溢出目標>'}"
            "（若尚未在 todolist.yaml 註冊，須先登記該版本條目）\n"
            "  2) --scope-blocker \"<理由>\"（帶非空理由才放行，說明為何"
            "這張票必須進入已凍結的版本）"
        ),
    )))
    return False
