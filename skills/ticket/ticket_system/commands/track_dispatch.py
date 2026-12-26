"""
Ticket track dispatch 子命令模組

負責「派發即落票」：將派發瞬間才被 articulate 的約束/步驟（`--note`）落票至
「派發日誌」章節，並輸出骨架 prompt（normal/review 兩變體）供 PM 直接複製派發。

背景：一次派發 prompt 基線量測顯示，多數派發 prompt 的非骨架文字為票內
不存在的補洞內容，主因不是 PM 重述而是約束/步驟只存在於派發瞬間的對話、
無處可落。本模組把落票與骨架輸出合併為單一原子命令，取代 PM 自律記得補
Context Bundle。

CLI 為單一權威：SKELETON_TEMPLATE_NORMAL / SKELETON_TEMPLATE_REVIEW 為骨架
文字的權威來源，`.claude/references/agent-dispatch-template.md` 改為引用
本模組輸出，不再手動同步逐字模板。
"""
# 防止直接執行此模組
if __name__ == "__main__":
    import sys
    from ticket_system.lib.ui_constants import SEPARATOR_PRIMARY
    print(SEPARATOR_PRIMARY)
    print("[ERROR] 此檔案不支援直接執行")
    print(SEPARATOR_PRIMARY)
    print()
    print("正確使用方式：")
    print("  ticket track dispatch <ticket_id> --as <agent_name>")
    print()
    print("如尚未安裝，請在專案根目錄執行：")
    print("  python3 .claude/scripts/install-skill-clis.py")
    print()
    print("詳見 SKILL.md")
    print(SEPARATOR_PRIMARY)
    sys.exit(1)


import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from ticket_system.commands.track_dispatch_readiness import collect_readiness_items
from ticket_system.commands.track_dispatch_validate import (
    check_section_present,
    collect_validate_items,
)
from ticket_system.commands.track_prepared import DECISION_LOG_FILENAME
from ticket_system.constants import STATUS_PENDING
from ticket_system.lib.dispatch_common import PrecheckItem, exit_code_for
from ticket_system.lib.paths import get_project_root, get_ticket_state_root
from ticket_system.lib.precondition import _resolve_hook_logs_dir
from ticket_system.lib.prepared_state import (
    OUTDATED_REASON_TEXT,
    STATE_INVALID,
    STATE_NONE,
    STATE_OUTDATED,
    STATE_UNKNOWN,
    PreparedState,
    evaluate_prepared_state,
)
from ticket_system.lib.file_conflict import write_files
from ticket_system.lib.dispatch_skeleton import (
    GATE_DECLARATION_PATH,
    GateDeclarationError,
    entry_commands_for_files,
    gate_check_commands,
    DRY_RUN_WATERMARK,
    HOOK_CLOSING_PREREQ_CONTENT,
    HOOK_TICKET_REMINDER,
    SKELETON_TEMPLATE_NORMAL,
    SKELETON_TEMPLATE_REVIEW,
    STAGING_PHRASE_AGENT,
    STAGING_PHRASE_AGENT_PROMPT,
    STAGING_PHRASE_NONE,
    STAGING_PHRASE_PM,
    build_skeleton,
    requires_red_run,
    non_exempt_paths,
)
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.section_locator import find_section
from ticket_system.lib import git_utils
from ticket_system.lib.ticket_loader import get_ticket_path, load_ticket, save_ticket
from ticket_system.lib.messages import ErrorMessages, format_error
from ticket_system.lib.ticket_ops import resolve_ticket_path

# 本程式碼所在 checkout 的根（測試入口推導用；skill 目錄存在性以此判斷）。
_CHECKOUT_ROOT = Path(__file__).resolve().parents[5]

# 派發日誌與 Commit 規範皆掛在 Schema H2「Problem Analysis」下的 H3 子節（非獨立 H2，
# 不受 SCHEMA_H2_SECTIONS canonical 順序與 body-schema-checker 必填檢查約束）：
# - 派發日誌：只承載暫態內容（commit 歸屬、臨時能力調整等），依父票 Solution 判定
#   不可進 Context Bundle。原為獨立 H2，觸發 acceptance-gate 對非 Schema H2 的固定
#   WARNING；改掛 Problem Analysis 下 H3 消除該噪音。
# - Commit 規範：**冪等覆寫**的固定內容（每次 dispatch 覆寫為 STAGING_PHRASE_AGENT
#   最新文字，不逐次累加），供骨架瘦身後代理人透過 `ticket track full` 讀取完整
#   staging 制式句——骨架本身只保留 STAGING_PHRASE_AGENT_PROMPT 短版指標句，避免
#   骨架超出 agent-prompt-length-guard 的 30 行硬上限（PC-040）。
# 標題常數與 CLI_MANAGED_H3_HEADINGS 的單一定義在 ticket_system.lib.managed_subsections
# （不依賴 filelock，hooks 也從那裡匯入）；此處匯入以維持既有引用。
from ticket_system.lib.managed_subsections import (  # noqa: E402
    CLI_MANAGED_H3_HEADINGS,
    CLOSING_PREREQ_SECTION,
    COMMIT_SECTION_HEADING,
    DISPATCH_LOG_SECTION,
    find_h3_subsection as _find_h3_subsection,
)

PARENT_SCHEMA_SECTION = "Problem Analysis"

# 骨架常數與純組裝邏輯已抽離至 ticket_system.lib.dispatch_skeleton（不
# import filelock，供 CLI 與 hooks 測試套件共用同一份組裝路徑）。本模組
# import 上方常數僅為向後相容既有引用（如逐字同步文件的比對），CLI 呼叫
# 一律走下方 `_build_skeleton` 轉呼叫的 `build_skeleton`。


def _gate_checks_for(files) -> list:
    """讀 checkout 根的閘門宣告，推出 where.files 對應的逐檔檢查命令。

    宣告不存在回空清單（無閘門宣告的專案骨架不變）；無法讀取或解析時寫 stderr
    WARNING 並回空清單——骨架照常輸出，派發不因宣告損壞而中斷，但 PM 看得到
    本次骨架缺了逐檔檢查。
    """
    path = _CHECKOUT_ROOT / GATE_DECLARATION_PATH
    if not path.is_file():
        return []
    try:
        return gate_check_commands(files, path.read_text(encoding="utf-8"))
    except (OSError, GateDeclarationError) as exc:
        sys.stderr.write(
            f"[WARNING] 閘門宣告 {GATE_DECLARATION_PATH} 無法解析，"
            f"骨架未含閘門逐檔檢查：{exc}\n"
        )
        return []


def _build_skeleton(args: argparse.Namespace, test_entries=(), gate_checks=()) -> str:
    """依 --kind 產生骨架文字（review 變體不含 claim/收尾協議）。

    薄轉接層：將 argparse.Namespace 攤平為關鍵字參數後轉呼叫
    `dispatch_skeleton.build_skeleton`（純函式，不觸碰檔案系統/filelock）。
    """
    task_summary = args.task_summary or "{一句話動作描述，≤ 40 字}"
    agent_name = args.as_agent or "{agent_name}"
    commit_policy = getattr(args, "commit_policy", "agent") or "agent"

    return build_skeleton(
        kind=args.kind,
        ticket_id=args.ticket_id,
        task_summary=task_summary,
        agent_name=agent_name,
        review_perspective=args.review_perspective or "{審查視角}",
        decision_question=args.decision_question or "{裁決問題}",
        commit_policy=commit_policy,
        touches_hook_scope=getattr(args, "_touches_hook_scope", False),
        isolation=getattr(args, "isolation", None) or "none",
        require_red_run=getattr(args, "_require_red_run", False),
        test_entries=test_entries,
        gate_checks=gate_checks,
        ticket_type=getattr(args, "_ticket_type", "") or "",
        closing=getattr(args, "closing", None) or "complete",
        has_context_bundle=getattr(args, "_has_context_bundle", True),
    )


def split_managed_h3(section_content: str) -> tuple:
    """切出 CLI 管理的 H3 子節與人寫的 H3 標題。

    回傳 `(managed_texts, human_titles)`：managed_texts 為管理子節全文，依在
    原內容中的出現順序；human_titles 為不屬 CLI_MANAGED_H3_HEADINGS 的 H3 標題。
    """
    found = []
    for heading in CLI_MANAGED_H3_HEADINGS:
        sub = _find_h3_subsection(section_content, heading)
        if sub:
            found.append((sub[0], sub[3].rstrip()))
    found.sort()
    managed_titles = {f"### {h}" for h in CLI_MANAGED_H3_HEADINGS}
    human_titles = [
        m.group(0).strip()
        for m in re.finditer(r"^###\s+.*$", section_content, re.MULTILINE)
        if m.group(0).strip() not in managed_titles
    ]
    return [text for _, text in found], human_titles


def _append_dispatch_note(body: str, note: str) -> str:
    """將 --note 帶時間戳寫入「## Problem Analysis」下的「### 派發日誌」
    子節。Problem Analysis 章節缺失時自動建立於 body 末尾（連同 H3 子節一併
    建立，不可靜默丟 note；不走 insert_missing_schema_section 的 canonical
    順序插入，因本子節非必填 Schema 內容）。
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = f"- [{timestamp}] {note}\n"

    parent_match = find_section(body, PARENT_SCHEMA_SECTION)
    if not parent_match.found:
        # Problem Analysis 章節不存在：建立該 H2，內含 ### 派發日誌 子節。
        separator = "" if body.endswith("\n\n") else ("\n" if body.endswith("\n") else "\n\n")
        new_block = (
            f"{separator}## {PARENT_SCHEMA_SECTION}\n\n"
            f"### {DISPATCH_LOG_SECTION}\n\n{entry}\n---\n\n"
        )
        return body.rstrip("\n") + "\n\n" + new_block.lstrip("\n")

    section_start = parent_match.start
    section_end = parent_match.end
    section_content = parent_match.content

    sub_match = _find_h3_subsection(section_content, DISPATCH_LOG_SECTION)
    if sub_match:
        sub_start, _sub_content_start, sub_end, sub_text = sub_match
        header_end = sub_text.find("\n")
        header_line = sub_text[: header_end + 1] if header_end != -1 else sub_text
        rest = sub_text[header_end + 1:] if header_end != -1 else ""
        updated_sub = header_line + rest.rstrip("\n") + ("\n" if rest.strip() else "") + entry
        updated_content = section_content[:sub_start] + updated_sub + section_content[sub_end:]
    else:
        # Problem Analysis 存在但無 ### 派發日誌 子節：附加於該子節理應所在
        # 位置的緊鄰處，不影響其他既有手足子節（如 ### Commit 規範）。若已
        # 有 ### Commit 規範 子節，插在其之前；否則附加於 H2 內容末尾。
        commit_sub = _find_h3_subsection(section_content, COMMIT_SECTION_HEADING)
        insertion_block = f"### {DISPATCH_LOG_SECTION}\n\n{entry}\n"
        if commit_sub:
            insert_at = commit_sub[0]
            updated_content = section_content[:insert_at] + insertion_block + "\n" + section_content[insert_at:]
        else:
            updated_content = section_content.rstrip("\n") + f"\n\n{insertion_block}"

    updated_section = body[section_start:parent_match.content_start] + updated_content
    return body[:section_start] + updated_section + body[section_end:]


def _ensure_managed_section(body: str, heading: str, content: str) -> str:
    """確保「## Problem Analysis」下含「### {heading}」子節，內容**冪等
    覆寫**為 `content`。用於「Commit 規範」（`STAGING_PHRASE_AGENT` 全文）與
    「結案前提」（`HOOK_CLOSING_PREREQ_CONTENT`）。

    與 `_append_dispatch_note` 的差異：後者每次 dispatch 累加一筆帶時間戳的
    暫態紀錄；本函式維護的是單一固定區塊，每次呼叫覆寫為最新內容，不隨
    dispatch 次數增長，代理人 `ticket track full` 讀取到的永遠是與常數同步
    的全文（骨架瘦身後，骨架本體只留短版指標句，見
    `STAGING_PHRASE_AGENT_PROMPT`）。

    Returns:
        更新後的 body；若既有內容已與 `content` 相同則原樣回傳（呼叫端可用
        `body_before == body_after` 判斷是否需要落盤，避免無變更也觸發 save）。
    """
    parent_match = find_section(body, PARENT_SCHEMA_SECTION)
    if not parent_match.found:
        separator = "" if body.endswith("\n\n") else ("\n" if body.endswith("\n") else "\n\n")
        new_block = (
            f"{separator}## {PARENT_SCHEMA_SECTION}\n\n"
            f"### {heading}\n\n{content}\n\n---\n\n"
        )
        return body.rstrip("\n") + "\n\n" + new_block.lstrip("\n")

    section_start = parent_match.start
    section_end = parent_match.end
    section_content = parent_match.content

    sub_match = _find_h3_subsection(section_content, heading)
    if sub_match:
        sub_start, _sub_content_start, sub_end, existing_text = sub_match
        new_sub = f"### {heading}\n\n{content}\n"
        if existing_text.rstrip("\n") == new_sub.rstrip("\n"):
            return body  # 內容未變，不需重寫（避免無變更也觸發 save）
        updated_content = section_content[:sub_start] + new_sub + section_content[sub_end:]
    else:
        updated_content = section_content.rstrip("\n") + f"\n\n### {heading}\n\n{content}\n"

    updated_section = body[section_start:parent_match.content_start] + updated_content
    return body[:section_start] + updated_section + body[section_end:]


_RELAYED_STATUSES = ("fail", "warn")


def _collapse_newlines(text: str) -> str:
    """換行收成單一空格，確保一項只佔一行（避免內文形成假的項目行）。"""
    return " ".join(text.splitlines())


def _relay_precheck_items(
    ticket_id: str,
    readiness_items: List[PrecheckItem],
    validate_items: List[PrecheckItem],
) -> None:
    """把前置檢查的 fail、warn 項轉述到 stderr（info、pass 不轉述；無項目不輸出）。

    走 stderr：stdout 是要整段貼入 prompt 的骨架，不能混入其他行。
    fail 在前、warn 在後，同級依清單順序。
    """
    relayed = [
        item
        for status in _RELAYED_STATUSES
        for item in [*readiness_items, *validate_items]
        if item.status == status
    ]
    if not relayed:
        return
    fail_count = sum(1 for item in relayed if item.status == "fail")
    commands = []
    if any(item.status in _RELAYED_STATUSES for item in readiness_items):
        commands.append(f"ticket track dispatch-readiness {ticket_id}")
    if any(item.status in _RELAYED_STATUSES for item in validate_items):
        commands.append(f"ticket track dispatch-validate {ticket_id}")
    lines = [
        f"[派發前檢查] {ticket_id}：FAIL {fail_count}、WARN {len(relayed) - fail_count}"
        f"（完整輸出：{'、'.join(commands)}）"
    ]
    for item in relayed:
        line = f"  [{item.status.upper()}] {item.label}：{item.message}"
        if item.details:
            line += f"（{'、'.join(str(detail) for detail in item.details[:3])}）"
        lines.append(_collapse_newlines(line))
    sys.stderr.write("\n".join(lines) + "\n")


# 不在表內的狀態（ok、changed）不提示；changed 只在 prepared-status 看得到
_PREPARED_HINTS = {
    STATE_OUTDATED: "備妥核對已過期（{reason}；基準 {base}）；重新核對後以 ticket track mark-prepared 重標",
    STATE_NONE: "本票已選入但未標記備妥；核對後以 ticket track mark-prepared 標記",
    STATE_INVALID: "備妥欄位格式錯誤（{reason}）；請以 ticket track mark-prepared 重標",
    STATE_UNKNOWN: "備妥狀態無法判定（{reason}）",
}


def _evaluate_prepared(ticket: dict) -> Optional[PreparedState]:
    """已選入或已標記的 pending 實作票回傳備妥狀態，其餘回傳 None。

    提示不阻擋派發：判定的任何例外都視為無法判定，由提示行說明例外類別。
    """
    selected = bool(ticket.get("scope_blocker")) or "prepared_commit" in ticket
    if ticket.get("status") != STATUS_PENDING or ticket.get("type") != "IMP" or not selected:
        return None
    try:
        return evaluate_prepared_state(ticket, get_ticket_state_root())
    except Exception as error:  # noqa: BLE001 — 見 docstring
        return PreparedState(STATE_UNKNOWN, type(error).__name__)


def _hint_prepared(prepared: Optional[PreparedState]) -> None:
    """未備妥、過期、格式錯誤、無法判定時在 stderr 提示一行。"""
    hint = _PREPARED_HINTS.get(prepared.code) if prepared else None
    if hint is None:
        return
    # outdated 的 reason 是代號，其餘狀態的 reason 已是說明文字
    reason = OUTDATED_REASON_TEXT.get(prepared.reason, prepared.reason)
    text = hint.format(reason=reason, base=(prepared.base_commit or "")[:7])
    sys.stderr.write(f"[WARNING] {_collapse_newlines(text)}。不阻擋派發\n")


def _log_prepared_decision(ticket_id: str, prepared: PreparedState) -> None:
    """每次判定寫一筆紀錄；寫入失敗只警告，不影響派發。"""
    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "ticket_id": ticket_id,
        "command": "dispatch",
        "code": prepared.code,
        "reason": prepared.reason,
    }
    try:
        logs_dir = _resolve_hook_logs_dir()
        logs_dir.mkdir(parents=True, exist_ok=True)
        with open(logs_dir / DECISION_LOG_FILENAME, mode="a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as error:
        sys.stderr.write(f"[dispatch] 判定紀錄寫入失敗（不影響派發）：{error}\n")


def _directory_declaration_block_message(
    ticket: dict, ticket_id: str, version: str, action: str = "dispatch 拒絕輸出骨架"
) -> Optional[str]:
    """目錄級寫入宣告硬擋判定（PC-BAL-040）。

    claim／batch-claim／dispatch 共用：對無 `::read` 的目錄級寫入宣告一律
    拒絕（create/set-where 層只發 WARNING，因建票時檔案未必可知；認領與
    派發時機已知曉具體路徑，應硬擋）。`action` 是呼叫端被拒絕的動作名稱。

    Returns:
        None：無目錄級寫入宣告，可繼續
        str：命中時的錯誤訊息（含每個目錄下其他活躍票的受影響清單）
    """
    from ticket_system.lib.file_conflict import files_intersect, is_directory_declaration, write_files
    from ticket_system.lib.ticket_loader import list_tickets

    dir_paths = [p for p in write_files(ticket) if is_directory_declaration(p)]
    if not dir_paths:
        return None

    try:
        others = list_tickets(version) or []
    except Exception:
        others = []
    active_others = [
        t for t in others
        if t.get("id") != ticket_id and t.get("status") in ("pending", "in_progress")
    ]

    lines = [
        "[BLOCKED] where.files 含目錄級寫入宣告（結尾 '/' 或指向既有目錄），"
        f"未帶 ::read 標記，{action}（PC-BAL-040）：",
    ]
    for dp in dir_paths:
        lines.append(f"  - {dp}")
        affected = sorted({
            o.get("id")
            for o in active_others
            for op in write_files(o)
            if files_intersect(dp, op)
        })
        if affected:
            lines.append(f"    受影響（同目錄下已有其他活躍票宣告寫入）: {', '.join(affected)}")
    lines.append("請改列精確路徑，或若僅需唯讀存取請加註 ::read（如 'path::read'）。")
    return "\n".join(lines)


def _print_if_directory_declared(ticket: dict, ticket_id: str, version: str) -> bool:
    """命中目錄級寫入宣告時印出訊息並回傳 True。"""
    message = _directory_declaration_block_message(ticket, ticket_id, version)
    if message:
        print(message)
    return bool(message)


def _touches_hook_protection_scope(ticket: dict) -> bool:
    """ticket 的 where.files（寫入意圖）是否觸及 `.claude/hooks/` 或
    `.claude/skills/<skill>/hooks/`（防護類 hook 票判定範圍）。

    Lazy import `.claude/hooks/acceptance_checkers` 共用判定邏輯（避免與
    acceptance-gate 的 hook_protection_acceptance_checker 雙實作漂移，
    沿用 ticket_validator._detect_self_check_subsection 既有慣例）；
    import 失敗時降級為 False（不阻擋派發，僅少提醒一次）。
    """
    if not isinstance(ticket, dict):
        return False
    try:
        import logging
        import sys
        from pathlib import Path as _Path

        # track_dispatch.py: .claude/skills/ticket/ticket_system/commands/track_dispatch.py
        # → 上溯 4 層至 .claude/
        claude_dir = _Path(__file__).resolve().parents[4]
        hooks_dir = claude_dir / "hooks"
        if str(hooks_dir) not in sys.path:
            sys.path.insert(0, str(hooks_dir))
        from acceptance_checkers.hook_protection_acceptance_checker import (
            touches_hook_protection_scope,
        )
        from acceptance_checkers.ticket_parser import extract_where_files_write_only

        where_files = extract_where_files_write_only(ticket, logging.getLogger(__name__))
        return any(touches_hook_protection_scope(f) for f in where_files)
    except Exception:  # noqa: BLE001 — import 失敗降級為不提醒
        return False


def _is_hook_imp_ticket(ticket: dict) -> bool:
    """結案閘門會要求 hook 證據與盤點表的票：IMP 且寫入集觸及 hook 防護範圍。"""
    return ticket.get("type") == "IMP" and _touches_hook_protection_scope(ticket)


def _warn_missing_isolation(ticket: dict, args: argparse.Namespace) -> None:
    """未帶 --isolation 且 where.files 含非豁免路徑時，stderr 印 WARNING（不阻擋）。

    帶任一 --isolation 值視為 PM 已明示，不警告。
    """
    if getattr(args, "isolation", None) or args.kind != "normal":
        return
    from ticket_system.lib.file_conflict import write_files

    risky = non_exempt_paths(write_files(ticket))
    if not risky:
        return
    sys.stderr.write(
        "[WARNING] where.files 含非豁免路徑但未帶 --isolation："
        f"{', '.join(risky)}。實作派發應使用 worktree 隔離"
        "（--isolation worktree），確屬主工作樹派發請明示 --isolation none。"
        "判準見 .claude/pm-rules/parallel-dispatch.md〈派發位置判準（強制）〉。\n"
    )


DISPATCH_PUSH_HINT = (
    "[提示] 派發日誌已提交到 local main。worktree 隔離以 origin/main 為基底，"
    "派發前先執行 git push origin main，否則 worktree-commit-before-dispatch-hook "
    "會以目標票未同步擋下派發。\n"
)


def _hint_push_after_dispatch_commit(log_committed: bool, args: argparse.Namespace) -> None:
    """本次寫入派發日誌 commit 且以 worktree 隔離派發時，stderr 提示先推送。

    走 stderr：stdout 是要整段貼入 prompt 的骨架，不能混入其他行。
    未寫入 commit（dry-run、票面未變、提交失敗）或非 worktree 派發時不提示。
    """
    if log_committed and getattr(args, "isolation", None) == "worktree":
        sys.stderr.write(DISPATCH_PUSH_HINT)


CLOSING_ISOLATION_CONFLICT_MESSAGE = (
    "[ERROR] --closing complete 與 --isolation worktree 不能併用：worktree 派發的收尾止於 "
    "ticket track commit，complete 由 PM 於合併後執行。"
    "請移除 --closing，或改用 --isolation none。"
)


def _closing_conflicts_with_isolation(args: argparse.Namespace) -> bool:
    """normal 派發明示 --closing complete 又指定 worktree 隔離時為 True。"""
    return (
        args.kind == "normal"
        and getattr(args, "closing", None) == "complete"
        and getattr(args, "isolation", None) == "worktree"
    )


def execute_dispatch(args: argparse.Namespace, version: str) -> int:
    """派發即落票：--note 寫入派發日誌章節 + kind="normal" 且
    commit_policy="agent" 時冪等寫入/更新「### Commit 規範」固定章節（骨架
    瘦身落地：骨架本體只留短版指標句，全文由此章節承載） + hook 類 IMP 票
    冪等寫入「### 結案前提」子節 + 輸出骨架 prompt。

    `--dry-run` 時完全略過票面寫入（不落盤、不觸發 file_lock、不呼叫派發前
    檢查），僅唯讀確認票存在；骨架輸出與非 dry-run 共用同一份
    `_build_skeleton` 組裝結果，差異僅在輸出首行前綴的浮水印
    （`DRY_RUN_WATERMARK`，3-F M-7）——供 PM 量測骨架行數或預覽 prompt 時
    可自由重複執行，不再需要事後 checkout 還原票面（2026-09-02 新增），且
    貼入 prompt 後仍可辨識是否曾落票。

    非 dry-run 落票時，一律（不論是否帶 `--note`）取 dispatch-readiness／
    dispatch-validate 的結構化檢查結果，將兩者 exit code 記入派發日誌
    （3-F M-5），並把 FAIL、WARN 項轉述到 stderr（骨架與結束碼不受影響）。

    已選入或已標記的 pending 實作票另判定一次備妥狀態：未備妥或過期時在
    stderr 提示（含 `--dry-run`），非 dry-run 時代號記入派發日誌。

    Args:
        args: 需含 ticket_id / as_agent / note / kind / task_summary /
            review_perspective / decision_question / commit_policy / dry_run
        version: 已解析版本號

    Returns:
        0 成功；1 票不存在或 body 缺失
    """
    if _closing_conflicts_with_isolation(args):
        sys.stderr.write(CLOSING_ISOLATION_CONFLICT_MESSAGE + "\n")
        return 1

    ticket_path = get_ticket_path(version, args.ticket_id)
    commit_policy = getattr(args, "commit_policy", "agent") or "agent"
    dry_run = getattr(args, "dry_run", False)
    needs_commit_section = args.kind == "normal" and commit_policy == "agent"
    commit_failed = False
    log_committed = False

    if dry_run:
        # --dry-run：僅唯讀確認票存在，避免對不存在的票輸出骨架造成誤
        # 派發；不落盤、不呼叫派發前檢查。
        ticket = load_ticket(version, args.ticket_id)
        if not ticket:
            print(format_error(ErrorMessages.TICKET_NOT_FOUND, ticket_id=args.ticket_id))
            return 1
        if _print_if_directory_declared(ticket, args.ticket_id, version):
            return 1
        prepared = _evaluate_prepared(ticket)
    else:
        with file_lock(ticket_path):
            ticket = load_ticket(version, args.ticket_id)
            if not ticket:
                print(format_error(ErrorMessages.TICKET_NOT_FOUND, ticket_id=args.ticket_id))
                return 1

            # 先判定再寫票面：被擋時不寫派發日誌、不跑前置檢查
            if _print_if_directory_declared(ticket, args.ticket_id, version):
                return 1

            body = ticket.get("_body", "")
            if not body:
                print(format_error(ErrorMessages.BODY_CONTENT_NOT_FOUND, ticket_id=args.ticket_id))
                return 1

            readiness_items = collect_readiness_items(
                ticket, body, get_project_root(), ticket_id=args.ticket_id
            )
            validate_items = collect_validate_items(
                ticket, body, get_project_root(), ticket_id=args.ticket_id
            )
            precheck_note = (
                f"readiness={exit_code_for(readiness_items)} "
                f"validate={exit_code_for(validate_items)}"
            )
            prepared = _evaluate_prepared(ticket)
            if prepared:
                precheck_note += f" prepared={prepared.code}"
                _log_prepared_decision(args.ticket_id, prepared)
            # claim --as 依「對象=」判定接手者；放在 readiness 之前，行尾欄位不變
            if args.as_agent:
                precheck_note = f"對象={args.as_agent}｜{precheck_note}"
            if args.note:
                # 一筆日誌須為單行：claim --as 只比對行首為時間戳的那一行
                note = " ".join(args.note.splitlines())
                precheck_note = f"{note}｜{precheck_note}"

            updated_body = _append_dispatch_note(body, precheck_note)
            if needs_commit_section:
                updated_body = _ensure_managed_section(
                    updated_body, COMMIT_SECTION_HEADING, STAGING_PHRASE_AGENT)
            if _is_hook_imp_ticket(ticket):
                updated_body = _ensure_managed_section(
                    updated_body, CLOSING_PREREQ_SECTION, HOOK_CLOSING_PREREQ_CONTENT)

            if updated_body != body:
                ticket["_body"] = updated_body
                save_path = resolve_ticket_path(ticket, version, args.ticket_id)
                save_ticket(ticket, save_path)
                commit_failed = git_utils.commit_ticket_md_reporting(
                    "dispatch", str(save_path), args.ticket_id, "dispatch-log",
                    operation="dispatch",
                )
                log_committed = not commit_failed

            _relay_precheck_items(args.ticket_id, readiness_items, validate_items)

    _warn_missing_isolation(ticket, args)
    args._ticket_type = ticket.get("type")
    # 與 dispatch-validate 的 validate.context-bundle-present 同一個檢查函式，
    # 只取回傳的第一個元素；不呼叫整份 collect_validate_items（dry-run 不跑前置檢查）
    args._has_context_bundle = check_section_present(ticket.get("_body", "") or "")[0]
    # hook 類提醒對應 hook_protection checker（只適用 IMP），ANA/DOC 不顯示
    args._touches_hook_scope = _is_hook_imp_ticket(ticket)
    args._require_red_run = requires_red_run(
        ticket.get("type"), ticket.get("acceptance")
    )

    test_entries = entry_commands_for_files(write_files(ticket), _CHECKOUT_ROOT)
    gate_checks = _gate_checks_for(write_files(ticket))

    skeleton = _build_skeleton(args, test_entries, gate_checks)
    if dry_run:
        skeleton = f"{DRY_RUN_WATERMARK}\n{skeleton}"
    _hint_prepared(prepared)
    print(skeleton)
    _hint_push_after_dispatch_commit(log_committed, args)
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def register_dispatch_command(subparsers: "argparse._SubParsersAction") -> None:
    """註冊 dispatch 子命令。"""
    p_dispatch = subparsers.add_parser(
        "dispatch",
        help="派發即落票：--note 寫入派發日誌章節 + 輸出骨架 prompt（normal/review）",
    )
    p_dispatch.add_argument("ticket_id", help="Ticket ID")
    p_dispatch.add_argument("--version", help="版本號（自動偵測）")
    p_dispatch.add_argument(
        "--as",
        dest="as_agent",
        default=None,
        metavar="AGENT_NAME",
        help="派發對象 agent 名稱，代入骨架的 claim/complete --as",
    )
    p_dispatch.add_argument(
        "--note",
        dest="note",
        default=None,
        help="派發瞬間的暫態約束/步驟，帶時間戳寫入票的「派發日誌」章節（不進 Context Bundle）",
    )
    p_dispatch.add_argument(
        "--kind",
        dest="kind",
        choices=["normal", "review"],
        default="normal",
        help="骨架變體：normal（預設，含 claim/收尾協議）或 review（審查派發，不含 claim/收尾）",
    )
    p_dispatch.add_argument(
        "--task-summary",
        dest="task_summary",
        default=None,
        help="一句話動作描述（≤ 40 字），代入骨架任務段",
    )
    p_dispatch.add_argument(
        "--review-perspective",
        dest="review_perspective",
        default=None,
        help="--kind review 專用：審查視角，代入骨架",
    )
    p_dispatch.add_argument(
        "--decision-question",
        dest="decision_question",
        default=None,
        help="--kind review 專用：裁決問題，代入骨架",
    )
    p_dispatch.add_argument(
        "--commit-policy",
        dest="commit_policy",
        choices=["agent", "pm", "none"],
        default="agent",
        help=(
            "commit 歸屬：agent（預設，嵌入精準 staging 制式句權威版全文）/"
            " pm（PM 統一 commit，agent 不執行）/ none（本次派發不涉及 commit）"
        ),
    )
    p_dispatch.add_argument(
        "--isolation",
        dest="isolation",
        choices=["worktree", "none"],
        default=None,
        help=(
            "派發位置：worktree（收尾止於 ticket track commit 並回報 PM，complete 由 PM 於合併後執行）/ none（主工作樹，"
            "收尾 complete；未帶且 where.files 含非豁免路徑時 stderr 警告）"
        ),
    )
    p_dispatch.add_argument(
        "--closing",
        dest="closing",
        choices=["complete", "report"],
        default=None,
        help=(
            "收尾模式：complete 為代理人執行 ticket track complete，report 為收尾到 commit 為止並回報 PM、"
            "complete 由 PM 執行；未帶時照 --isolation 的既有收尾"
        ),
    )
    p_dispatch.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        default=False,
        help="只輸出骨架，不寫入票面（不落 --note、不冪等寫入 Commit 規範子節）；預設行為不變",
    )
