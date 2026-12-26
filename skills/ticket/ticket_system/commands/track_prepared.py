"""
ticket track mark-prepared、prepared-status 子命令

mark-prepared 驗證實作票的核對紀錄，再核對派發前置檢查的 fail 項都有豁免行，全部
通過才寫入備妥欄位（prepared_commit、prepared_fingerprint）與 Problem Analysis 下
的〈備妥核對〉子節，是備妥狀態的唯一寫入者。prepared-status 只讀，列出各票的
狀態；狀態由 lib/prepared_state.py 在讀取時計算。

格式：
  ticket track mark-prepared <id> --as <核對者> --at-commit <sha> --record "<多行紀錄>" [--dry-run]
  ticket track mark-prepared <id> --as <核對者> --clear
  ticket track prepared-status [--version <版本>] [--ids <票號>[,<票號>...] | --all]
      [--format table|ids|yaml]

紀錄文法見 lib/prepared_record.py。
"""

if __name__ == "__main__":
    import sys
    print("[ERROR] 此檔案不支援直接執行，請使用 ticket track mark-prepared 或 prepared-status")
    sys.exit(1)


import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from ticket_system.commands.dispatch_precheck import collect_precheck_items
from ticket_system.constants import STATUS_PENDING
from ticket_system.lib import git_utils
from ticket_system.lib.dispatch_common import PrecheckItem
from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.managed_subsections import PREPARED_SECTION_HEADING, find_h3_subsection
from ticket_system.lib.paths import _linked_worktree_root, get_ticket_state_root
from ticket_system.lib.precondition import _resolve_hook_logs_dir
from ticket_system.lib.prepared_record import (
    FIELD_SEPARATOR,
    LINE_EXEMPT,
    PreparedRecord,
    _git,
    compute_fingerprint,
    parse_record,
    removal_hint,
    validate_record,
)
from ticket_system.lib.prepared_state import (
    OUTDATED_REASON_TEXT,
    STATE_CHANGED,
    STATE_INVALID,
    STATE_NONE,
    STATE_NOT_APPLICABLE,
    STATE_OK,
    STATE_OUTDATED,
    STATE_UNKNOWN,
    PreparedState,
    evaluate_prepared_state,
)
from ticket_system.lib.section_locator import find_section, mask_fenced_lines
from ticket_system.lib.ticket_loader import (
    get_ticket_path,
    list_tickets,
    load_ticket,
    save_ticket,
)
from ticket_system.lib.ticket_ops import load_and_validate_ticket, resolve_ticket_path
from ticket_system.lib.ticket_validator import extract_version_from_ticket_id
from ticket_system.lib.version import get_active_versions

COMMAND = "mark-prepared"
DECISION_LOG_FILENAME = "cli-prepared-decisions.jsonl"
PREPARED_KEYS = ("prepared_commit", "prepared_fingerprint")

RESULT_WRITTEN = "written"
RESULT_REJECTED = "rejected"
RESULT_DRY_RUN = "dry-run"
RESULT_CLEARED = "cleared"


def execute_mark_prepared(args: argparse.Namespace, version: str) -> int:
    """標記、試跑或清除一張票的備妥狀態。"""
    usage_error = _usage_error(args)
    if usage_error:
        sys.stderr.write(f"[Error] {usage_error}\n")
        return 1

    ticket_id = args.ticket_id
    with file_lock(Path(get_ticket_path(version, ticket_id))):
        ticket, load_error = load_and_validate_ticket(version, ticket_id)
        if load_error:
            return 1
        ticket_path = resolve_ticket_path(ticket, version, ticket_id)
        if args.clear:
            return _clear(ticket, ticket_path, args)
        return _mark(ticket, ticket_path, args)


def _usage_error(args: argparse.Namespace) -> Optional[str]:
    reviewer = args.as_agent.strip()
    if not reviewer or len(reviewer.splitlines()) > 1:
        return "--as 須為非空的單行文字"
    if args.clear:
        if args.at_commit is not None or args.record is not None or args.dry_run:
            return "--clear 與 --at-commit、--record、--dry-run 互斥"
        return None
    if args.at_commit is None or args.record is None:
        return "標記時 --at-commit 與 --record 皆為必填（要移除狀態請用 --clear）"
    return None


def _mark(ticket: Dict[str, Any], ticket_path: Path, args: argparse.Namespace) -> int:
    record_text = "\n".join(line.strip() for line in args.record.splitlines() if line.strip())
    record = parse_record(record_text)
    base, problems = _validate(ticket, record, args.at_commit)
    if args.dry_run or not problems:
        problems = _apply_precheck(ticket, record, problems, show_items=args.dry_run)
    # 沒有未過項時，豁免行與 fail 項必然一一對應
    exempted = [] if problems else list(record.exemptions)
    # 寫入前先算：重標時要與舊指紋比較
    fingerprint_changed = _ticket_fingerprint_changed(ticket)

    if args.dry_run:
        result = RESULT_DRY_RUN
    else:
        result = RESULT_REJECTED if problems else RESULT_WRITTEN

    commit_failed = False
    if result == RESULT_WRITTEN:
        section = _render_section(base, args.as_agent.strip(), record_text)
        ticket["prepared_commit"] = base
        ticket["prepared_fingerprint"] = compute_fingerprint(ticket, record_text)
        ticket["_body"] = _replace_section(ticket["_body"], section)
        commit_failed = _save_and_commit(ticket, ticket_path, args.ticket_id)
    _log_decision(args, result, problems, base, fingerprint_changed, exempted)

    if problems:
        sys.stderr.write(f"[{COMMAND}] 未標記，未過的驗證 {len(problems)} 項：\n")
        sys.stderr.writelines(f"  - {problem}\n" for problem in problems)
    hint = removal_hint(record, ticket)
    if hint:
        sys.stderr.write(f"[{COMMAND}] 提示：{hint}\n")
    if problems:
        return 1
    if args.dry_run:
        print(f"[OK] {args.ticket_id} 驗證全部通過（--dry-run，未寫入）")
        return 0
    print(f"[OK] {args.ticket_id} 已標記備妥（基準 {base[:7]}）")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _clear(ticket: Dict[str, Any], ticket_path: Path, args: argparse.Namespace) -> int:
    had_state = any(key in ticket for key in PREPARED_KEYS)
    commit_failed = False
    if had_state:
        for key in PREPARED_KEYS:
            ticket.pop(key, None)
        ticket["_body"] = _replace_section(ticket.get("_body") or "", None)
        commit_failed = _save_and_commit(ticket, ticket_path, args.ticket_id)
    _log_decision(args, RESULT_CLEARED, [], None, None, [])

    print(f"[OK] {args.ticket_id} {'已清除備妥狀態' if had_state else '沒有備妥狀態'}")
    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


# ---------------------------------------------------------------------------
# 驗證
# ---------------------------------------------------------------------------


def _validate(
    ticket: Dict[str, Any], record: PreparedRecord, at_commit: str
) -> Tuple[Optional[str], List[str]]:
    """驗證票與紀錄。回傳 (40 位基準 commit, 未過的訊息)；一次列出全部，不在第一項停下。"""
    problems = []
    status, ticket_type = ticket.get("status"), ticket.get("type")
    if status != STATUS_PENDING or ticket_type != "IMP":
        problems.append(f"只接受 pending 的 IMP 票（目前 type={ticket_type}、status={status}）")
    if _linked_worktree_root() is not None:
        problems.append("目前在 linked worktree 內；基準以主線為準，請在主 checkout 執行")
    if not find_section(ticket.get("_body") or "", "Problem Analysis").found:
        problems.append("票面沒有 Problem Analysis 章節，無處寫入核對紀錄")

    repo_root = get_ticket_state_root()
    base, base_problem = _resolve_base(repo_root, at_commit)
    if base_problem:
        return base, [*problems, base_problem, *record.errors]
    return base, [*problems, *validate_record(record, ticket, repo_root, base)]


def _apply_precheck(
    ticket: Dict[str, Any], record: PreparedRecord, problems: List[str], show_items: bool
) -> List[str]:
    """執行派發前置檢查，回傳併入結果後的未過訊息。

    紀錄驗證已有未過項時不核對豁免：目錄級宣告因此在紀錄驗證就被拒，不可豁免。
    """
    try:
        items = collect_precheck_items(ticket, ticket.get("_body") or "", get_ticket_state_root())
    except Exception as error:  # 檢查跑不起來時拒絕標記；訊息經 stderr 與判定紀錄送出
        return [*problems, f"前置檢查無法執行（{type(error).__name__}）：{error}"]
    if show_items:
        _print_non_pass_items(items)
    return problems or _exemption_problems(record, items)


def _print_non_pass_items(items: List[PrecheckItem]) -> None:
    non_pass = [item for item in items if item.status != "pass"]
    print(f"前置檢查的非 pass 項 {len(non_pass)} 項：")
    for item in non_pass:
        print(f"  - [{item.status}] {item.id}：{item.message}")


def _exemption_problems(record: PreparedRecord, items: List[PrecheckItem]) -> List[str]:
    """fail 項與豁免行須一一對應；兩個方向的缺漏都列出。"""
    failed = {item.id: item.message for item in items if item.status == "fail"}
    missing = [
        f"前置檢查 {item_id} 為 fail：{message}。先修正票面；確認為誤報時在紀錄加一行："
        + FIELD_SEPARATOR.join((LINE_EXEMPT, item_id, "<理由>"))
        for item_id, message in failed.items()
        if item_id not in record.exemptions
    ]
    unneeded = [
        f"豁免項 {item_id} 當次不是 fail，請移除該行；當次為 fail 的：{'、'.join(failed) or '無'}"
        for item_id in record.exemptions
        if item_id not in failed
    ]
    return [*missing, *unneeded]


def _resolve_base(repo_root: Path, at_commit: str) -> Tuple[Optional[str], Optional[str]]:
    """把 --at-commit 解析成 40 位 commit，並確認它在主線歷史上。"""
    try:
        resolved = _git(repo_root, "rev-parse", "--verify", f"{at_commit}^{{commit}}")
        if resolved.returncode != 0:
            return None, f"--at-commit 指向的 commit 不存在：{at_commit}"
        base = resolved.stdout.decode("ascii").strip()
        if _git(repo_root, "merge-base", "--is-ancestor", base, "HEAD").returncode != 0:
            return base, f"--at-commit 不是主 checkout HEAD 的祖先：{base}"
    except OSError as error:
        return None, f"git 無法執行，無法確認 --at-commit：{error}"
    return base, None


def _ticket_fingerprint_changed(ticket: Dict[str, Any]) -> Optional[bool]:
    """票面段指紋與上次標記時是否不同；沒有標記過為 None。"""
    previous = ticket.get("prepared_fingerprint")
    if not previous:
        return None
    return compute_fingerprint(ticket, "").split(".")[0] != str(previous).split(".")[0]


# ---------------------------------------------------------------------------
# 寫入
# ---------------------------------------------------------------------------


def _render_section(base: str, reviewer: str, record_text: str) -> str:
    return "\n".join([
        f"### {PREPARED_SECTION_HEADING}",
        "",
        f"基準：{base}",
        f"核對者：{reviewer}",
        f"時間：{datetime.now().isoformat(timespec='seconds')}",
        "",
        record_text,
    ])


def _replace_section(body: str, section: Optional[str]) -> str:
    """覆寫〈備妥核對〉子節；section 為 None 時移除。原本沒有時加在 Problem Analysis 尾端。"""
    analysis = find_section(body, "Problem Analysis")
    if not analysis.found:
        return body
    content = analysis.content
    # 在遮罩 fence 的等長副本上定位：fence 內的同名範例不是子節，不得覆寫
    existing = find_h3_subsection(mask_fenced_lines(content), PREPARED_SECTION_HEADING)
    if existing is None and section is None:
        return body
    start, end = (existing[0], existing[2]) if existing else (len(content), len(content))
    # 第一段連同章節標題一起去尾端換行：標題下沒有內容時，子節才不會黏在標題行
    before = body[analysis.start : analysis.content_start + start].rstrip("\n")
    parts = [before, section or "", content[end:].strip("\n")]
    # 章節後的空行固定為一行：沿用原有空行會讓每次重標多出一行
    updated = "\n\n".join(part for part in parts if part)
    return body[: analysis.start] + updated + "\n\n" + body[analysis.end :].lstrip("\n")


def _save_and_commit(ticket: Dict[str, Any], ticket_path: Path, ticket_id: str) -> bool:
    """存檔並自動提交一次；回傳提交是否失敗。"""
    save_ticket(ticket, ticket_path)
    return git_utils.commit_ticket_md_reporting(
        COMMAND, str(ticket_path), ticket_id, PREPARED_SECTION_HEADING, operation=COMMAND
    )


def _log_decision(
    args: argparse.Namespace,
    result: str,
    failed: List[str],
    base_commit: Optional[str],
    ticket_fingerprint_changed: Optional[bool],
    exempted: List[str],
) -> None:
    """每次嘗試寫一筆判定紀錄；寫入失敗只警告，不影響結束碼。"""
    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "ticket_id": args.ticket_id,
        "command": COMMAND,
        "result": result,
        "failed": failed,
        "as": args.as_agent.strip(),
        "base_commit": base_commit,
        "ticket_fingerprint_changed": ticket_fingerprint_changed,
        "exempted": exempted,
    }
    try:
        logs_dir = _resolve_hook_logs_dir()
        logs_dir.mkdir(parents=True, exist_ok=True)
        with open(logs_dir / DECISION_LOG_FILENAME, mode="a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as error:
        sys.stderr.write(f"[{COMMAND}] 判定紀錄寫入失敗（不影響結果）：{error}\n")


# ---------------------------------------------------------------------------
# prepared-status：列出狀態（唯讀）
# ---------------------------------------------------------------------------

# 合計行依此順序列出
STATE_LABELS = {
    STATE_OK: "備妥",
    STATE_CHANGED: "有變動",
    STATE_OUTDATED: "過期",
    STATE_NONE: "無狀態",
    STATE_INVALID: "格式錯誤",
    STATE_UNKNOWN: "無法判定",
    STATE_NOT_APPLICABLE: "不適用",
}

StatusRow = Tuple[str, PreparedState]


def execute_prepared_status(args: argparse.Namespace) -> int:
    """列出各票的備妥狀態；結束碼恆為 0，與列出的狀態無關。"""
    if args.ids is not None:
        tickets = _tickets_by_ids(args.ids)
    else:
        tickets = _tickets_in_scope(args.version, include_all=args.all)
    repo_root = get_ticket_state_root()
    rows = [(str(ticket.get("id")), evaluate_prepared_state(ticket, repo_root)) for ticket in tickets]

    output = _STATUS_RENDERERS[args.format](rows)
    if output:
        print(output)
    return 0


def _tickets_by_ids(raw_ids: List[str]) -> List[Dict[str, Any]]:
    """依輸入順序載入指定的票，不套用預設範圍；重複的票號只列一次。"""
    ids = (part.strip() for raw in raw_ids for part in raw.split(","))
    tickets = []
    for ticket_id in dict.fromkeys(ticket_id for ticket_id in ids if ticket_id):
        version = extract_version_from_ticket_id(ticket_id)
        ticket = load_ticket(version, ticket_id) if version else None
        if not ticket:
            sys.stderr.write(f"[WARNING] 找不到票：{ticket_id}\n")
        elif _is_readable(ticket):
            tickets.append(ticket)
    return tickets


def _tickets_in_scope(version: Optional[str], include_all: bool) -> List[Dict[str, Any]]:
    """版本內 pending 的 IMP 票；預設只留已選入（scope_blocker 非空）或已標記的。"""
    versions = [version] if version else get_active_versions()
    candidates = [ticket for v in versions for ticket in list_tickets(v) if _is_readable(ticket)]
    return [
        ticket
        for ticket in candidates
        if ticket.get("status") == STATUS_PENDING
        and ticket.get("type") == "IMP"
        and (include_all or ticket.get("scope_blocker") or "prepared_commit" in ticket)
    ]


def _is_readable(ticket: Dict[str, Any]) -> bool:
    """frontmatter 損壞的票沒有狀態可判，警告後略過，不列為不適用。"""
    if "_yaml_error" not in ticket:
        return True
    sys.stderr.write(f"[WARNING] 票面無法解析，未列出：{ticket.get('id')}\n")
    return False


def _render_status_table(rows: List[StatusRow]) -> str:
    if not rows:
        return "（無符合條件的票）"
    lines = ["票號 | 狀態 | 原因 | 變動檔數 | 基準"]
    for ticket_id, state in rows:
        # outdated 的 reason 是代號，其餘狀態的 reason 已是說明文字
        reason = OUTDATED_REASON_TEXT.get(state.reason, state.reason)
        lines.append(" | ".join([
            ticket_id,
            _state_label(state.code),
            " ".join(reason.split()) or "-",
            str(len(state.changed_files)) if state.code == STATE_CHANGED else "-",
            state.base_commit[:7] if state.base_commit else "-",
        ]))
    counts = Counter(state.code for _, state in rows)
    totals = "、".join(f"{_state_label(code)}{counts[code]}" for code in STATE_LABELS if counts[code])
    lines.append(f"合計 {len(rows)}：{totals}")
    return "\n".join(lines)


def _state_label(code: str) -> str:
    return f"{STATE_LABELS[code]}（{code}）"


def _render_status_ids(rows: List[StatusRow]) -> str:
    return "\n".join(ticket_id for ticket_id, _ in rows)


def _render_status_yaml(rows: List[StatusRow]) -> str:
    entries = [
        {
            "id": ticket_id,
            "code": state.code,
            "reason": state.reason,
            "changed_files": state.changed_files,
            "base_commit": state.base_commit,
        }
        for ticket_id, state in rows
    ]
    return yaml.safe_dump(entries, allow_unicode=True, sort_keys=False).rstrip("\n")


_STATUS_RENDERERS = {
    "table": _render_status_table,
    "ids": _render_status_ids,
    "yaml": _render_status_yaml,
}


def register_prepared_status(subparsers: argparse._SubParsersAction) -> argparse.ArgumentParser:
    """註冊 prepared-status 子命令 parser。"""
    parser = subparsers.add_parser(
        "prepared-status",
        help="列出 pending 實作票的備妥狀態（唯讀；預設只列已選入或已標記的票）",
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--ids", action="append", metavar="ID[,ID...]",
                       help="只列指定的票，不套用預設範圍；可重複給")
    scope.add_argument("--all", action="store_true",
                       help="列出版本內所有 pending 的 IMP 票")
    parser.add_argument("--version", default=None, help="指定版本（預設為所有 active 版本；--ids 時不使用）")
    parser.add_argument("--format", choices=list(_STATUS_RENDERERS), default="table",
                        help="輸出格式（預設 table）")
    return parser
