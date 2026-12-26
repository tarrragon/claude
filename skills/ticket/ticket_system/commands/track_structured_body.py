"""
ticket track set-exit-status / set-completion-info 子命令

Exit Status 和 Completion Info 章節有確定性 schema，過去由 agent 自由撰寫再靠
hook 事後檢查格式，格式錯誤率中（ANA 分析結論）。依制式化內容生成
方法論（.claude/methodologies/structured-content-generation-methodology.md），
本模組將格式結構收斂到 CLI：agent 只提供語意值，CLI 負責產生正確的
Markdown / YAML 結構並寫入 ticket body。

實作策略：組出符合 schema 的內容字串後，委派給既有 `execute_append_log`
（`track_acceptance.py`）完成實際寫入（file_lock / precondition / placeholder
替換 / dedupe / auto-commit 皆沿用同一套邏輯，避免重複實作）。
"""

if __name__ == "__main__":
    import sys
    print("[ERROR] 此檔案不支援直接執行，請使用 ticket track set-exit-status / set-completion-info")
    sys.exit(1)


import argparse
from datetime import datetime

from ticket_system.lib.messages import ErrorMessages, format_error

# Exit Status 合法枚舉（Exit Status schema）
VALID_EXIT_STATUSES = ("success", "needs_context", "blocked", "partial_success", "failed")
# Completion Info review-status 合法枚舉
VALID_REVIEW_STATUSES = ("pending", "reviewed", "n/a")


def _yaml_list_literal(values: list[str] | None) -> str:
    """將字串清單轉為 YAML flow-style 清單字面值（如 `[1, 2]` 或 `[]`）。"""
    if not values:
        return "[]"
    return "[" + ", ".join(values) + "]"


def _build_exit_status_content(args: argparse.Namespace) -> str:
    """依語意值組出 Exit Status fenced YAML 區塊內容。"""
    acceptance_met = _yaml_list_literal(getattr(args, "acceptance_met", None))
    acceptance_unmet = _yaml_list_literal(getattr(args, "acceptance_unmet", None))
    artifacts_raw = getattr(args, "artifacts", None) or []
    artifacts = _yaml_list_literal([f'"{a}"' for a in artifacts_raw])
    reason = (getattr(args, "reason", None) or "").replace('"', '\\"')

    return (
        "```yaml\n"
        f"exit_status: {args.status}\n"
        f'reason: "{reason}"\n'
        f"confidence: {args.confidence}\n"
        f"acceptance_met: {acceptance_met}\n"
        f"acceptance_unmet: {acceptance_unmet}\n"
        f"artifacts: {artifacts}\n"
        "```"
    )


def _build_completion_info_content(args: argparse.Namespace) -> str:
    """依語意值組出 Completion Info Markdown 內容。"""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    return (
        f"**Completion Time**: {timestamp}\n"
        f"**Executing Agent**: {args.agent}\n"
        f"**Review Status**: {getattr(args, 'review_status', 'pending')}\n"
        f"**Summary**: {getattr(args, 'summary', '') or ''}"
    )


def _delegate_to_append_log(
    args: argparse.Namespace, version: str, section: str, content: str
) -> int:
    """組出 append-log 相容的 args 並委派給 execute_append_log。

    帶 replace=True，使 execute_append_log 對本次寫入的固定 schema
    章節（Exit Status / Completion Info）採取「取代既有內容」而非「追加」
    語意——這兩個命令每次呼叫都代表該章節的最新狀態（非累積日誌），重複
    呼叫應冪等，不應在 body 留下多筆歷史區塊。
    """
    from ticket_system.commands.track_acceptance import execute_append_log

    append_args = argparse.Namespace(
        ticket_id=args.ticket_id,
        section=section,
        content=content,
        version=version,
        force=bool(getattr(args, "force", False)),
        replace=True,
        # 固定 schema 章節每次整章重寫是正常語意，不要求 --confirm-drop
        fixed_schema=True,
    )
    return execute_append_log(append_args, version)


def execute_set_exit_status(args: argparse.Namespace, version: str) -> int:
    """執行 set-exit-status 命令：CLI 生成 Exit Status fenced YAML 區塊。

    set-exit-status 原無身份檢查，接手者可代填他人票的 Exit Status
    章節，製造 reclaim 鑑識三查第 3 查（Exit Status 存在）通過的假象。
    加 --as／who.current 比對（複用既有 identity_guard，非重造）；
    set-exit-status 不屬 ENFORCED_COMMANDS，未提供 --as 維持 warn-only
    向後相容，提供 --as 且與 who.current 不符則 deny。--force 僅旁路下方
    委派寫入時的 status precondition（逃生閥），與身份檢查獨立，不可用於
    旁路本檢查。
    """
    from ticket_system.lib.identity_guard import check_identity

    deny = check_identity(
        version,
        args.ticket_id,
        getattr(args, "as_agent", None),
        command="set-exit-status",
    )
    if deny is not None:
        return deny

    if args.status not in VALID_EXIT_STATUSES:
        print(format_error(ErrorMessages.INVALID_SECTION, section=args.status))
        print(f"   有效值: {', '.join(VALID_EXIT_STATUSES)}")
        return 1

    try:
        confidence = float(args.confidence)
    except (TypeError, ValueError):
        print(f"[ERROR] --confidence 必須為 0.0-1.0 之間的數字：'{args.confidence}'")
        return 1
    if not (0.0 <= confidence <= 1.0):
        print(f"[ERROR] --confidence 超出範圍（0.0-1.0）：{confidence}")
        return 1
    args.confidence = confidence

    content = _build_exit_status_content(args)
    result = _delegate_to_append_log(args, version, "Exit Status", content)
    if result == 0:
        print(f"[INFO] {args.ticket_id} Exit Status 已設定：status={args.status}")
    return result


def execute_set_completion_info(args: argparse.Namespace, version: str) -> int:
    """執行 set-completion-info 命令：CLI 生成 Completion Info 區塊。"""
    review_status = getattr(args, "review_status", "pending")
    if review_status not in VALID_REVIEW_STATUSES:
        print(format_error(ErrorMessages.INVALID_SECTION, section=review_status))
        print(f"   有效值: {', '.join(VALID_REVIEW_STATUSES)}")
        return 1

    content = _build_completion_info_content(args)
    result = _delegate_to_append_log(args, version, "Completion Info", content)
    if result == 0:
        print(f"[INFO] {args.ticket_id} Completion Info 已設定：agent={args.agent}")
        if not (getattr(args, "summary", None) or "").strip():
            # 提示不阻擋：Summary 有正當的省略情境（純機械同步、metadata 修正）。
            # 但實測 completed ticket 的留空率達 46%，是「參數存在卻沒人用」的
            # opinionated-default 信號——工具在使用點提示，比再寫一條文件規範有效。
            print(
                "[WARNING] Completion Info 的 Summary 欄留空。"
                "該欄是接手者第一個讀到的收斂點（做了什麼 + 落點），"
                "留空會使其退化為裝飾"
            )
            print(
                f'   補寫：ticket track set-completion-info {args.ticket_id} '
                f'--agent {args.agent} --summary "<做了什麼 + 落在哪>"'
            )
    return result
