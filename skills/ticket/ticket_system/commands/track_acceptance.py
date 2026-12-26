"""
Ticket 驗收條件和執行日誌模組

負責管理驗收條件的勾選和執行日誌的追加。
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
    print("  ticket track summary")
    print("  ticket track claim <ticket-id>")
    print()
    print("如尚未安裝，請在專案根目錄執行：")
    print("  python3 .claude/scripts/install-skill-clis.py")
    print()
    print("詳見 SKILL.md")
    print(SEPARATOR_PRIMARY)
    sys.exit(1)



import argparse
import re
from ticket_system.lib.list_args import expand_list_arg
from datetime import datetime
from pathlib import Path
from typing import Optional

from ticket_system.lib.file_lock import file_lock
from ticket_system.lib.ticket_loader import (
    get_ticket_path,
    load_ticket,
    save_ticket,
)
from ticket_system.lib.messages import (
    ErrorMessages,
    WarningMessages,
    InfoMessages,
    format_error,
    format_warning,
    format_info,
)
from ticket_system.lib.command_tracking_messages import (
    TrackAcceptanceMessages,
    format_msg,
)
from ticket_system.lib.precondition import (
    PRE_DISPATCH_SECTIONS,
    require_in_progress,
)
from ticket_system.lib.ticket_ops import (
    load_and_validate_ticket,
    resolve_ticket_path,
    check_reverse_source_conflict,
)
from ticket_system.constants import VALID_TICKET_TYPES, VALID_PRIORITIES


def _validate_acceptance_context(
    ticket_id: str, ticket_body: str
) -> tuple[bool, str, str, str]:
    """
    驗證驗收條件上下文

    檢查 Ticket 是否包含有效的 Acceptance Criteria 區段。

    Args:
        ticket_id: Ticket ID
        ticket_body: Ticket body 內容

    Returns:
        (成功, 錯誤訊息, acceptance_section, acceptance_content)
        - 成功時返回 (True, "", section, content)
        - 失敗時返回 (False, 錯誤訊息, "", "")
    """
    if not ticket_body:
        return False, format_error(ErrorMessages.BODY_CONTENT_NOT_FOUND, ticket_id=ticket_id), "", ""

    acceptance_pattern = r"## Acceptance Criteria\n\n(.*?)(?=\n##|\Z)"
    match = re.search(acceptance_pattern, ticket_body, re.DOTALL)

    if not match:
        return False, format_error(ErrorMessages.ACCEPTANCE_CRITERIA_NOT_FOUND, ticket_id=ticket_id), "", ""

    acceptance_section = match.group(0)
    acceptance_content = match.group(1)
    return True, "", acceptance_section, acceptance_content


def _is_valid_data_row(line: str) -> bool:
    """
    判斷一行是否是有效的資料行

    檢查行是否以 | 開頭、不是分隔線、且第一個欄位是數字。

    Args:
        line: 表格行

    Returns:
        True 如果是有效的資料行
    """
    if not line.startswith("|") or "---" in line:
        return False

    cols = line.split("|")
    if len(cols) <= 1:
        return False

    first_col = cols[1].strip()
    if first_col == "#":
        return False

    try:
        int(first_col)
        return True
    except ValueError:
        return False


def _extract_data_rows(table_lines: list[str]) -> list[tuple[int, str]]:
    """
    提取表格中的資料行

    從 Markdown 表格中過濾出實際資料行（跳過標題、分隔線）。

    Args:
        table_lines: 表格所有行

    Returns:
        資料行清單，每個元素為 (行索引, 行內容)
    """
    return [(i, line) for i, line in enumerate(table_lines)
            if _is_valid_data_row(line)]


def _parse_acceptance_table(
    ticket_id: str, acceptance_content: str, index: int
) -> tuple[bool, str, list, int]:
    """
    解析驗收條件表格並驗證 index

    從 Markdown 表格中提取資料行，並驗證 index 是否有效。

    Args:
        ticket_id: Ticket ID（用於錯誤訊息）
        acceptance_content: Acceptance Criteria 區段的內容
        index: 目標行的索引（1-based）

    Returns:
        (成功, 錯誤訊息, data_lines, target_line_idx)
        - 成功時返回 (True, "", data_lines, target_line_idx)
        - 失敗時返回 (False, 錯誤訊息, [], -1)
    """
    table_lines = acceptance_content.strip().split("\n")
    data_lines = _extract_data_rows(table_lines)

    if not data_lines:
        return False, format_error(ErrorMessages.ACCEPTANCE_CRITERIA_PARSE_FAILED), [], -1

    # 驗證 index 範圍
    if index < 1 or index > len(data_lines):
        msg = format_error(ErrorMessages.ACCEPTANCE_CRITERIA_INDEX_OUT_OF_RANGE, max_index=len(data_lines), index=index)
        return False, msg, [], -1

    target_line_idx, target_line = data_lines[index - 1]
    return True, "", data_lines, target_line_idx


def _update_acceptance_status(
    table_lines: list[str],
    target_line_idx: int,
    new_status: str,
) -> str:
    """
    更新驗收條件狀態

    更新表格中目標行的狀態欄位。

    Args:
        table_lines: 表格所有行
        target_line_idx: 目標行的索引
        new_status: 新狀態（例：[x] 或 [ ]）

    Returns:
        更新後的表格內容（join 後的字串）
    """
    target_line = table_lines[target_line_idx]
    columns = target_line.split("|")

    # 狀態在最後一個 | 之前的欄位
    status_idx = len(columns) - 2
    columns[status_idx] = f" {new_status} "

    # 更新行
    table_lines[target_line_idx] = "|".join(columns)

    return "\n".join(table_lines)


def _parse_acceptance_index(index_input: str, acceptance_items: list) -> tuple[bool, str, int]:
    """
    解析驗收條件索引，支援三種輸入方式。

    Args:
        index_input: 使用者輸入，可以是：
                     - 1-based 整數："1", "2", "3"（現有功能）
                     - 0-based 整數："0"（新功能，轉換為 1-based）
                     - 文字搜尋："任務實作完成"（新功能，模糊比對）
        acceptance_items: 驗收條件清單

    Returns:
        (成功, 錯誤訊息或資訊, 1-based 索引)
        - 成功時返回 (True, "", 1-based 索引)
        - 失敗時返回 (False, 錯誤訊息, -1)
    """
    # 先嘗試解析為整數
    try:
        n = int(index_input)

        # 特殊情況：0 被視為 0-based 索引，對應第 1 個項目（1-based）
        if n == 0:
            if len(acceptance_items) >= 1:
                return True, "", 1
            else:
                msg = format_error(
                    ErrorMessages.ACCEPTANCE_CRITERIA_INDEX_OUT_OF_RANGE,
                    max_index=len(acceptance_items),
                    index=0
                )
                return False, msg, -1

        # 檢查是否為有效的 1-based（1 到 len 範圍）
        if 1 <= n <= len(acceptance_items):
            return True, "", n

        # 超出範圍
        msg = format_error(
            ErrorMessages.ACCEPTANCE_CRITERIA_INDEX_OUT_OF_RANGE,
            max_index=len(acceptance_items),
            index=n
        )
        return False, msg, -1

    except ValueError:
        # 不是整數，嘗試文字搜尋
        pass

    # 文字搜尋（模糊比對）
    matches = []
    for i, item in enumerate(acceptance_items):
        # 提取文字（移除前綴如 [x] 或 [ ]）
        item_text = item
        if item.startswith("["):
            # 移除 [x] 或 [ ] 前綴
            item_text = item.split("]", 1)[1].strip() if "]" in item else item

        if index_input in item_text:
            matches.append(i + 1)  # 1-based

    if len(matches) == 1:
        return True, "", matches[0]
    elif len(matches) > 1:
        msg = format_error(
            ErrorMessages.ACCEPTANCE_CRITERIA_INDEX_NOT_INTEGER,
            value=f"'{index_input}' 匹配到 {len(matches)} 個項目，請使用索引"
        )
        return False, msg, -1
    else:
        msg = format_error(
            ErrorMessages.ACCEPTANCE_CRITERIA_INDEX_NOT_INTEGER,
            value=f"找不到包含 '{index_input}' 的驗收條件"
        )
        return False, msg, -1


def execute_check_acceptance(args: argparse.Namespace, version: str) -> int:
    """
    勾選或取消勾選驗收條件（在 frontmatter 中操作）

    支援命令格式：
    - ticket track check-acceptance <id> <index>               # 單一勾選（1-based 整數或文字搜尋）
    - ticket track check-acceptance <id> <index> --uncheck     # 單一取消勾選
    - ticket track check-acceptance <id> --all                 # 批量勾選全部
    - ticket track check-acceptance <id> --all --uncheck       # 批量取消勾選全部

    支援三種 index 格式：
    - 1-based 整數："1", "2", "3"（現有功能）
    - 0-based 整數："0", "1", "2"（自動換算為 1-based）
    - 文字搜尋："任務實作完成"（模糊比對驗收條件文字）
    """
    # --as 身份申報對照（純前置檢查，deny 不寫入任何狀態）
    # 傳入 command 名稱，使 telemetry 可做 per-command 歸因
    from ticket_system.lib.identity_guard import check_identity
    deny = check_identity(
        version,
        args.ticket_id,
        getattr(args, "as_agent", None),
        command="check-acceptance",
    )
    if deny is not None:
        return deny

    # 驗證參數互斥性
    use_all = getattr(args, "all", False)
    index_arg = getattr(args, "index", None)

    # 用戶輸入錯誤路徑均為業務拒絕（return 2），詳見 cli-exit-code-rules.md 規則 2
    if use_all and index_arg is not None:
        print(format_error(ErrorMessages.CHECK_ACCEPTANCE_ALL_WITH_INDEX))
        return 2

    if not use_all and index_arg is None:
        print(format_error(ErrorMessages.CHECK_ACCEPTANCE_MISSING_INDEX))
        return 2

    # file_lock 包圍 load → modify → save，消除 logical race。
    # Lock 範圍涵蓋 _execute_single_check_acceptance / _execute_batch_check_acceptance
    # 內部的 save_ticket 呼叫。
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        # 載入 Ticket（找不到 ticket 為用戶輸入錯誤 → return 2）
        ticket, error = load_and_validate_ticket(version, args.ticket_id)
        if error:
            return 2

        # 取得 acceptance 列表（來自 frontmatter）
        acceptance_list = ticket.get("acceptance", [])
        if not acceptance_list:
            # 業務拒絕：ticket 無 acceptance 條件可勾選
            print(format_error(ErrorMessages.ACCEPTANCE_CRITERIA_NOT_FOUND, ticket_id=args.ticket_id))
            return 2

        uncheck = getattr(args, "uncheck", False)

        if use_all:
            # 批量操作
            return _execute_batch_check_acceptance(
                args, version, ticket, acceptance_list, uncheck
            )
        else:
            # 單一操作
            return _execute_single_check_acceptance(
                args, version, ticket, acceptance_list, index_arg, uncheck
            )


def _execute_single_check_acceptance(
    args: argparse.Namespace,
    version: str,
    ticket: dict,
    acceptance_list: list,
    index_arg: str,
    uncheck: bool,
) -> int:
    """執行單一驗收條件勾選/取消勾選"""
    # 解析 index 參數（支援三種格式）
    success, msg, index = _parse_acceptance_index(index_arg, acceptance_list)
    if not success:
        # 業務拒絕：用戶輸入的 index 無法解析（不存在或格式錯誤）
        print(msg)
        return 2

    # 取得目標項目
    target_item = acceptance_list[index - 1]

    # 判斷當前狀態和新狀態
    if uncheck:
        # 取消勾選：[x] ... → [ ] ...
        if target_item.startswith("[x]"):
            new_item = target_item.replace("[x]", "[ ]", 1)
        elif target_item.startswith("[ ]"):
            print(format_msg(TrackAcceptanceMessages.ALREADY_UNCHECKED_INFO, index=index))
            return 0
        else:
            # 無前綴的項視為未勾選，無需更新
            print(format_msg(TrackAcceptanceMessages.ALREADY_UNCHECKED_INFO, index=index))
            return 0
    else:
        # 勾選：[ ] ... → [x] ... 或無前綴 → [x]
        if target_item.startswith("[x]"):
            print(format_msg(TrackAcceptanceMessages.ALREADY_CHECKED_INFO, index=index))
            return 0
        elif target_item.startswith("[ ]"):
            new_item = target_item.replace("[ ]", "[x]", 1)
        else:
            # 無前綴的項，加上 [x] 前綴
            new_item = f"[x] {target_item}"

    # 更新 acceptance 列表
    acceptance_list[index - 1] = new_item
    ticket["acceptance"] = acceptance_list

    # 保存
    ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
    save_ticket(ticket, ticket_path)

    # 寫入後 auto-commit ticket md，對齊 set-acceptance 的保護等級
    # （path-limited + graceful degrade）。與 set-acceptance 同置於 file_lock 內
    # （execute_check_acceptance 的 with file_lock 區塊涵蓋本函式），避免並發窗口。
    from ticket_system.lib import git_utils
    commit_failed = git_utils.commit_ticket_md_reporting(
        "check-acceptance", str(ticket_path), args.ticket_id,
        "Acceptance Criteria", operation="check-acceptance",
    )

    # 輸出結果
    status_text = TrackAcceptanceMessages.STATUS_TEXT_CHECKED if not uncheck else TrackAcceptanceMessages.STATUS_TEXT_UNCHECKED
    new_status = new_item.split(" ", 1)[0]  # 取前綴如 [x] 或 [ ]
    print(format_info(InfoMessages.ACCEPTANCE_CRITERIA_UPDATED, ticket_id=args.ticket_id, index=index, status_text=status_text))
    print(f"{TrackAcceptanceMessages.NEW_STATUS_PREFIX} {new_status}")

    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _apply_check_to_item(item: str, uncheck: bool) -> tuple[str | None, bool]:
    """
    應用勾選/取消勾選操作到單一驗收條件項目

    根據 uncheck 參數決定勾選或取消勾選行為。
    返回 (更新後的項目, 是否有變更)。
    無變更時返回 (None, False)。

    Args:
        item: 驗收條件項目文本
        uncheck: True 表示取消勾選，False 表示勾選

    Returns:
        (更新後的項目或 None, 是否有變更)
    """
    if uncheck:
        # 取消勾選：[x] ... → [ ] ...
        if item.startswith("[x]"):
            return item.replace("[x]", "[ ]", 1), True
        # [ ] 或無前綴視為已經未勾選
        return None, False

    # 勾選：[ ] ... → [x] ... 或無前綴 → [x]
    if item.startswith("[x]"):
        # 已經勾選
        return None, False
    elif item.startswith("[ ]"):
        return item.replace("[ ]", "[x]", 1), True
    else:
        # 無前綴的項，加上 [x] 前綴
        return f"[x] {item}", True


def _execute_batch_check_acceptance(
    args: argparse.Namespace,
    version: str,
    ticket: dict,
    acceptance_list: list,
    uncheck: bool,
) -> int:
    """執行批量驗收條件勾選/取消勾選"""
    count = 0

    # 遍歷所有驗收條件，應用狀態變更
    for i, item in enumerate(acceptance_list):
        updated_item, changed = _apply_check_to_item(item, uncheck)
        if changed:
            acceptance_list[i] = updated_item
            count += 1

    # 更新 acceptance 列表
    ticket["acceptance"] = acceptance_list

    # 保存
    ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
    save_ticket(ticket, ticket_path)

    # 寫入後 auto-commit ticket md，對齊 set-acceptance 的保護等級
    # （path-limited + graceful degrade）。與 set-acceptance 同置於 file_lock 內
    # （execute_check_acceptance 的 with file_lock 區塊涵蓋本函式），避免並發窗口。
    from ticket_system.lib import git_utils
    commit_failed = git_utils.commit_ticket_md_reporting(
        "check-acceptance", str(ticket_path), args.ticket_id,
        "Acceptance Criteria", operation="check-acceptance",
    )

    # 輸出結果
    total_count = len(acceptance_list)
    checked_total = sum(1 for item in acceptance_list if item.startswith("[x]"))
    # 本次變更數與目前已勾選數分開呈現，避免 (n/m) 被讀成目前進度
    print(format_info(
        InfoMessages.ACCEPTANCE_CRITERIA_UPDATED,
        ticket_id=args.ticket_id,
        index=f"全部（本次變更 {count} 項）",
        status_text=(TrackAcceptanceMessages.STATUS_TEXT_UNCHECKED if uncheck
                     else TrackAcceptanceMessages.STATUS_TEXT_CHECKED),
    ))
    summary_format = (TrackAcceptanceMessages.BATCH_UNCHECK_SUMMARY_FORMAT if uncheck
                      else TrackAcceptanceMessages.BATCH_CHECK_SUMMARY_FORMAT)
    print(format_msg(
        summary_format,
        ticket_id=args.ticket_id,
        changed_count=count,
        checked_total=checked_total,
        total_count=total_count,
    ))

    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


# ticket create 寫入的 H3 子節（非人寫）；append-log --replace 一併保留。
# 單一定義在 ticket_system.lib.managed_subsections（hooks 亦從該處匯入）。
from ticket_system.lib.managed_subsections import CREATE_GENERATED_H3_HEADINGS  # noqa: E402


def _split_generated_content(section_content: str) -> tuple:
    """切出章節內 CLI 自動產生的內容與人寫 H3 標題。

    回傳 ``(auto_block, managed_texts, human_titles)``：
    - auto_block：Context Bundle 的 auto-extracted 區塊全文（marker 起至區塊終點），
      邊界沿用 context_bundle_extractor 重抽時的同一判定；無則為空字串。
    - managed_texts：派發日誌、Commit 規範、查重紀錄等子節全文，依原出現順序。
    - human_titles：其餘（人寫）H3 標題，供覆寫前摘要。
    """
    from ticket_system.commands.track_dispatch import _find_h3_subsection, split_managed_h3
    from ticket_system.lib.context_bundle_extractor import (
        _AUTO_MARKER_ONLY_PATTERN,
        _find_auto_block_end,
    )

    auto_block = ""
    rest = section_content
    marker = _AUTO_MARKER_ONLY_PATTERN.search(section_content)
    if marker:
        block_end = _find_auto_block_end(section_content, marker.end())
        auto_block = section_content[marker.start():block_end]
        rest = section_content[: marker.start()] + section_content[block_end:]

    managed_texts, human_titles = split_managed_h3(rest)
    found = []
    for heading in CREATE_GENERATED_H3_HEADINGS:
        sub = _find_h3_subsection(rest, heading)
        if sub:
            found.append((sub[0], sub[3].rstrip()))
    generated_titles = {f"### {h}" for h in CREATE_GENERATED_H3_HEADINGS}
    human_titles = [t for t in human_titles if t not in generated_titles]
    return auto_block, managed_texts + [text for _, text in sorted(found)], human_titles


def _preserved_labels(auto_block: str, managed_texts: list) -> list:
    """保留項目的可讀標籤（覆寫前提示用）。"""
    labels = ["Context Bundle 自動抽取區塊"] if auto_block else []
    for text in managed_texts:
        first = text.splitlines()[0] if text else ""
        labels.append(first.lstrip("#").strip())
    return labels


def _html_comment_line_flags(lines: list[str]) -> list[bool]:
    """標記每一行是否落在 HTML 註解內（含 `<!--` 開頭行與 `-->` 結尾行）。"""
    flags = []
    in_comment = False
    for line in lines:
        starts_here = "<!--" in line
        flags.append(in_comment or starts_here)
        if starts_here and "-->" not in line[line.index("<!--"):]:
            in_comment = True
        elif in_comment and "-->" in line:
            in_comment = False
    return flags


def _strip_visible_placeholder_lines(section_text: str) -> str:
    """刪除章節裡整行都是舊形態可見佔位符的行（「（待填寫：…）」等四種前綴）。

    只動 fence 外、HTML 註解外的行：fence 內是範例，註解內是 Schema 行或模板說明。
    判定沿用建票時改寫佔位符用的同一個 regex（ticket_builder），以及 section_locator
    的 fence 判定，不另寫一份。刪掉一行後若前後都是空行，連帶吃掉後面那個空行，
    避免留下連續三個換行。
    """
    from ticket_system.lib.section_locator import fenced_line_flags
    from ticket_system.lib.ticket_builder import _VISIBLE_PLACEHOLDER_LINE

    lines = section_text.split("\n")
    protected = [
        fenced or commented
        for fenced, commented in zip(fenced_line_flags(lines), _html_comment_line_flags(lines))
    ]
    kept: list[str] = []
    drop_next_blank = False
    last_index = len(lines) - 1
    for index, (line, is_protected) in enumerate(zip(lines, protected)):
        if drop_next_blank:
            drop_next_blank = False
            if line == "" and index != last_index:
                continue
        if not is_protected and _VISIBLE_PLACEHOLDER_LINE.fullmatch(line):
            drop_next_blank = bool(kept) and kept[-1] == ""
            continue
        kept.append(line)
    return "\n".join(kept)


def _trim_before_separator(updated_section: str, rest_of_body: str) -> str:
    """章節後緊接 `---` 分隔線時，去掉新章節尾端多餘換行，維持分隔線前一個空行。"""
    if rest_of_body.lstrip("\n").startswith("---"):
        return updated_section.rstrip("\n")
    return updated_section


def _replace_or_append_section_content(
    *,
    section_text: str,
    section_content: str,
    new_entry: str,
    before_generated: bool = False,
) -> str:
    """Schema 章節含 placeholder 時替換，否則正常 append。

    before_generated 為 True 時（Problem Analysis：CLI 只在此章節寫入派發日誌、
    Commit 規範、查重紀錄），追加內容插在這些子節之前而非尾端；其餘章節維持附加在尾端，
    人寫的同名標題不影響落點。

    Why: 4/9 W3 ANA saffron 都遇到 append-log 不替換 placeholder 導致
    body-schema-checker false positive 阻擋 complete，被迫用 --skip-body-check。

    策略：
    1. 用 ticket_validator._is_placeholder 偵測 section_content 是否僅含 placeholder
       （已內建剝除 HTML 註解 / 分隔符 / 表格的邏輯，與 body-schema-checker 一致）
    2. 是 placeholder：保留 section header + Schema HTML 註解，移除待填寫文字，
       再 append new_entry
    3. 否：正常 section_text + new_entry

    Args:
        section_text: 完整 section（含 header + content）
        section_content: section content only（不含 header）
        new_entry: 要追加的新內容（已含開頭換行）

    Returns:
        重組後的完整 section 文字
    """
    from ticket_system.lib.ticket_validator import _is_placeholder

    if not _is_placeholder(section_content):
        # 已有實質內容（例如 create 寫入的查重紀錄）：逐行剝掉舊形態的可見佔位符後追加，
        # 否則「（選填：…）」會永遠留在章節開頭
        stripped = _strip_visible_placeholder_lines(section_text)
        if not before_generated:
            return stripped + new_entry
        # 插在 CLI 產生的子節之前，不落進派發日誌／Commit 規範／查重紀錄（見 insert_before_generated）
        from ticket_system.lib.managed_subsections import insert_before_generated

        return insert_before_generated(stripped, new_entry)

    # placeholder-only：保留 header + Schema HTML 註解，移除其他 placeholder 文字
    # section_text 結構：`## Header\n[content_with_placeholders]`
    # 提取 header line
    header_end = section_text.find("\n")
    if header_end == -1:
        # 不可能發生（find_section 保證有 header），保守處理
        return section_text + new_entry

    header_line = section_text[: header_end + 1]  # 含換行
    content_part = section_text[header_end + 1 :]

    # 保留 Schema 註解行（`<!-- Schema[...]: ... -->`），可能跨多行
    preserved_lines = []
    schema_pattern = re.compile(r"<!--\s*Schema\[[^\]]+\]:")
    # 逐行處理：保留 Schema 註解（含其多行延續）；丟棄其他 placeholder 文字
    lines = content_part.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        line = lines[i]
        if schema_pattern.search(line):
            # 收集此 Schema 註解（可能跨多行直到 `-->`）
            preserved_lines.append(line)
            if "-->" not in line:
                # 多行 Schema 註解：繼續收集直到 -->
                j = i + 1
                while j < len(lines):
                    preserved_lines.append(lines[j])
                    if "-->" in lines[j]:
                        break
                    j += 1
                i = j + 1
            else:
                i += 1
            continue
        # 其他行（placeholder 文字 / 空行 / 一般 HTML 註解）一律丟棄
        i += 1

    preserved_content = "".join(preserved_lines).rstrip()
    if preserved_content:
        # header + Schema 註解 + 新內容
        return header_line + preserved_content + "\n" + new_entry.lstrip("\n") + "\n"
    # 無 Schema 註解：純 header + 新內容
    return header_line + new_entry.lstrip("\n") + "\n"


def execute_append_log(args: argparse.Namespace, version: str) -> int:
    """
    追加執行日誌

    支援命令格式：
    - ticket track append-log <id> --section "Problem Analysis" "內容"
    - ticket track append-log <id> --section "Solution" "內容"
    - ticket track append-log <id> --section "Test Results" "內容"

    有效 --section 值見 CANONICAL_BODY_SECTIONS（單一序列來源）。body 的 H1
    容器標題 "Execution Log" 不是合法值，沿革見 DOC-007。
    """
    if not _resolve_content_file(args):
        return 1

    # file_lock 包圍 load → modify → save，消除 logical race。
    # append-log 為高頻並發 caller（PM/agent 持續寫入），race 風險最高。
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        return _execute_append_log_locked(args, version)


def _resolve_content_file(args: argparse.Namespace) -> bool:
    """解析 content 來源（位置參數 xor --content-file），失敗時不碰票面。

    --content-file 的內容逐字讀入並寫回 args.content，後續流程與位置參數一致。
    """
    import sys as _sys

    content_file = getattr(args, "content_file", None)
    content = getattr(args, "content", None)
    if content_file is None:
        if content is None:
            _sys.stderr.write("[ERROR] 需提供 content 位置參數或 --content-file 擇一\n")
            return False
        if not content.strip():
            _sys.stderr.write("[ERROR] content 為空或僅空白，拒絕寫入\n")
            return False
        return True
    if content is not None:
        _sys.stderr.write("[ERROR] content 位置參數與 --content-file 不可同時使用\n")
        return False
    try:
        with open(content_file, encoding="utf-8", newline="") as fh:
            args.content = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        _sys.stderr.write(f"[ERROR] 無法讀取 --content-file {content_file}: {exc}\n")
        return False
    if not args.content.strip():
        _sys.stderr.write(f"[ERROR] --content-file {content_file} 內容為空或僅空白，拒絕寫入\n")
        return False
    return True


def _execute_append_log_locked(args: argparse.Namespace, version: str) -> int:
    """append-log 主邏輯（已位於 file_lock 內）。"""
    import sys as _sys

    from ticket_system.lib.section_locator import demote_h2_outside_fences, find_section
    from ticket_system.lib.ticket_builder import insert_missing_schema_section

    ticket = load_ticket(version, args.ticket_id)
    if not ticket:
        print(format_error(ErrorMessages.TICKET_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    # 前置檢核聚合 —— status / section 白名單 / 章節存在性三項一次評估、
    # 一次列全失敗原因（取代逐項 fail-fast 的三輪往返）。
    # 動機：append-log 為高頻命令，fail-fast 時呼叫端需修一項重跑一次才看到
    # 下一項失敗；聚合後單次呼叫即得完整修復清單。
    # 各失敗訊息維持既有輸出通道（status → stderr；section 類 → stdout），
    # exit code 維持既有契約（status 失敗 = 2，其餘 = 1）。

    # body-op precondition 檢查（status 必須 in_progress 或 completed-allow）
    # 派發前章節（Problem Analysis / Context Bundle）額外允許 pending
    # 直寫——PM 依 PC-040 / PC-100 於 create 後立即寫入派發 context 屬合法
    # bookkeeping，不應消耗 --force 逃生閥（保留其警示價值）。其餘章節維持
    # in_progress 限制。
    force = bool(getattr(args, "force", False))
    status_ok, status_error = require_in_progress(
        ticket,
        args.ticket_id,
        "append-log",
        allow_completed=True,  # append-log 支援 completed 補 review
        allow_pending=args.section in PRE_DISPATCH_SECTIONS,
        force=force,
    )
    if not status_ok:
        _sys.stderr.write(status_error + "\n")

    # 驗證 section 參數（白名單）
    valid_sections = TrackAcceptanceMessages.VALID_SECTIONS
    section = args.section
    section_valid = section in valid_sections
    if not section_valid:
        print(format_error(ErrorMessages.INVALID_SECTION, section=section))
        print(f"{TrackAcceptanceMessages.VALID_VALUES_PREFIX} {', '.join(valid_sections)}")

    # 章節存在性（統一 section_locator helper）。
    # 白名單章節缺失走寫入階段的自動補建，不構成錯誤。白名單與
    # SCHEMA_H2_SECTIONS 現完全等價，故通過白名單檢查的 section 必屬 Schema
    # 章節，缺失時一律可補建；此處只需定位，不需缺失判定。
    body = ticket.get("_body", "")
    match = find_section(body, section) if (section_valid and body) else None

    if not status_ok or not section_valid:
        return 2 if not status_ok else 1

    # 取得內容
    content = args.content

    # 偵測寫入 Schema 章節時內容含 ## H2 標題
    # (stderr warning) + 方案 B（自動降級 H2 → H3 源頭阻斷）
    # 動機：append-log 寫入應為既有章節 H3 子節；H2 會切斷 Schema 章節範圍
    # ANA 結論：source code 規範化（re.sub）比事後偵測更可靠，
    # 避免多個 agent 連續違規 + PM 批次降級連帶 H4 false negative 鏈
    # 修改注意：移除 re.sub 自動降級前須評估 complete 層是否獨立足夠，
    # 並更新 .claude/pm-rules/context-bundle-spec.md 條款 2「雙層防護」表格。
    schema_sections_for_h2_check = {
        "Solution", "Test Results", "Problem Analysis",
        "Context Bundle", "NeedsContext", "Exit Status", "Completion Info",
    }
    if section in schema_sections_for_h2_check and content:
        # 自動降級 H2 → H3 規範化（只匹配行首 H2，不影響 H3+）。
        # code fence 內的 `## ` 是範例文字，與 find_section 共用同一個 fence 判定而保留原樣。
        content, demoted = demote_h2_outside_fences(content)
        if demoted:
            import sys as _sys
            _sys.stderr.write(
                "[append-log] WARNING: 偵測到內容含 H2 標題；append-log 寫入應為既有章節的 "
                "H3 子節，避免切斷 Schema 章節範圍。"
                "已自動降級 H2 → H3。\n"
            )

    # 獲取 Ticket 內容（body 已於前置檢核載入）
    if not body:
        print(format_error(ErrorMessages.BODY_CONTENT_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    # 生成時間戳（供下方確認訊息使用）
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")

    new_entry = f"\n{content}"
    # --replace 移除人寫 H3 且已帶理由時的 (命令標籤, 理由, 被刪項目)
    confirmed_drop = None

    if match is None or not match.found:
        # 白名單合法但 body 缺失的 Schema 章節 → 於 canonical 順序位置
        # 自動補建（含首筆內容一次寫入）。動機：IMP create 模板未預生成
        # Context Bundle 等章節，append-log 原回報 SECTION_NOT_FOUND，呼叫端
        # 被迫繞道手動 Edit。白名單與 Schema 章節等價，故通過白名單檢查的
        # section 必可補建。
        new_body = insert_missing_schema_section(
            body, section, content, ticket_type=str(ticket.get("type", "") or "")
        )
        if new_body is None:
            # 防禦：理論上前置檢核已排除非 Schema 章節缺失（不可達路徑），
            # 保守回退既有 SECTION_NOT_FOUND 錯誤
            print(format_error(ErrorMessages.SECTION_NOT_FOUND, ticket_id=args.ticket_id, section=section))
            return 1
        print(format_msg(TrackAcceptanceMessages.SECTION_AUTO_CREATED_FORMAT, section=section))
    else:
        # 擷取整個 section 範圍（從標題行到下一個 ## 或文件結尾）
        section_start = match.start
        section_end = match.end
        section_text = match.text
        section_content = match.content

        # replace=True（set-exit-status / set-completion-info 等固定
        # schema 章節）採冪等取代語意——不論既有內容是 placeholder 或前次
        # 已寫入的實質內容，一律用本次內容整段覆寫，維持 header 不變、章節
        # 在 body 中的原位置不動。
        if getattr(args, "replace", False):
            header_end = section_text.find("\n")
            header_line = section_text[: header_end + 1] if header_end != -1 else section_text

            # 只覆寫人寫部分：CLI 自動產生的內容（Context Bundle 抽取區塊、
            # 派發日誌、Commit 規範、查重紀錄）一律保留
            auto_block, managed_texts, human_titles = _split_generated_content(section_content)
            # fixed_schema（set-exit-status / set-completion-info）每次都是整章重寫，不檢查
            if not getattr(args, "fixed_schema", False):
                from ticket_system.lib import overwrite_guard

                items = overwrite_guard.dropped_h3_titles(section_content, human_titles, content)
                reason = overwrite_guard.normalize_reason(getattr(args, "confirm_drop", None))
                command = f"append-log --replace（{section}）"
                if overwrite_guard.refuse_unconfirmed_drop(args.ticket_id, command, items, reason):
                    return 1
                if items:
                    confirmed_drop = (command, reason, items)
            updated_section = header_line
            if auto_block:
                updated_section += auto_block.rstrip() + "\n\n"
            updated_section += new_entry.lstrip("\n") + "\n"
            if managed_texts:
                updated_section += "\n" + "\n\n".join(managed_texts) + "\n"
            preserved = _preserved_labels(auto_block, managed_texts)
            if preserved:
                print("[append-log] --replace 保留自動產生的子節：" + "、".join(preserved))

            # 覆寫為不可逆操作（ticket md 受 hook 保護無法手工還原），寫回前
            # 印出將被取代的內容摘要供呼叫端核對，作為防呆。有人寫 H3 時列標題。
            if human_titles:
                old_summary = "將被取代的子節：\n" + "\n".join(human_titles)
            else:
                old_summary = section_content.strip()
                if len(old_summary) > 200:
                    old_summary = old_summary[:200] + "...(truncated)"
            print(
                f"[append-log] --replace 將取代 section '{section}' 既有內容："
                f"\n{old_summary}\n"
            )
        else:
            # 若 section_content 為 placeholder-only（含 Schema 註解 +
            # 待填寫文字），改用 new_entry 替換 placeholder 而非 append，避免
            # placeholder 殘留導致 body-schema-checker false positive 阻擋 complete。
            updated_section = _replace_or_append_section_content(
                section_text=section_text,
                section_content=section_content,
                new_entry=new_entry,
                before_generated=section == "Problem Analysis",
            )

        # 更新 body
        updated_section = _trim_before_separator(updated_section, body[section_end:])
        new_body = body[:section_start] + updated_section + body[section_end:]

    if confirmed_drop:
        from ticket_system.lib import overwrite_guard

        new_body = overwrite_guard.append_contract_record(new_body, *confirmed_drop)

    # Layer 2：寫回前 idempotent dedupe 重複 Schema H2，避免歷史殘留 placeholder
    # 與當前內容並存造成 acceptance-auditor 誤報（PC-110 同源防護）
    try:
        from ticket_system.lib.ticket_builder import dedupe_schema_sections
        new_body = dedupe_schema_sections(new_body)
    except Exception as exc:
        # 失敗時保留原 body 寫入；同時將異常訊息輸出到 stderr 供觀察（quality-baseline 規則 4）
        import sys as _sys
        _sys.stderr.write(f"[append-log] dedupe_schema_sections skipped: {exc}\n")

    # 更新 Ticket
    ticket["_body"] = new_body

    # 保存
    ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
    save_ticket(ticket, ticket_path)
    if confirmed_drop:
        command, _, items = confirmed_drop
        overwrite_guard.write_overwrite_log(args.ticket_id, command, len(items), confirmed=True)

    # append-log 寫入後 auto-commit ticket md（根因解）。
    # body 即時進 commit 歷史，使三種 git 還原（checkout -- / reset --hard / stash）
    # 全失效，避免未 commit working tree 被覆蓋回 placeholder。
    # graceful degrade：非 git repo / index.lock 競爭 / commit 失敗 → append-log
    # 仍 exit 0 + stderr 警告，body 保留 working tree（下次操作或手動 commit 持久化）。
    # 函式內 import（非循環依賴規避——git_utils 僅 import subprocess+pathlib，
    # 無循環）。理由：(1) 便於測試在此 import 點 patch git_utils 替身，隔離真實
    # git 副作用；(2) 將 auto-commit 限定於此 graceful degrade 邊界內，import
    # 失敗不影響 append-log 主流程（body 已 save_ticket 寫入 working tree）。
    from ticket_system.lib import git_utils
    # 最終失敗（含例外）由 commit_ticket_md_reporting 輸出 WARNING（原因 + 補救指令），
    # 並以 EXIT_AUTO_COMMIT_FAILED 結束（body 已在 working tree，與寫入失敗的 1 區分）。
    commit_failed = git_utils.commit_ticket_md_reporting(
        "append-log", str(ticket_path), args.ticket_id, section
    )

    # 輸出結果
    print(format_info(InfoMessages.LOG_APPENDED, ticket_id=args.ticket_id, section=section))
    print(f"{TrackAcceptanceMessages.TIMESTAMP_PREFIX} {timestamp}")
    print(f"{TrackAcceptanceMessages.CONTENT_PREFIX} {content}")

    # self-verify — 讀回寫入後的檔案行數（opinionated-default）
    try:
        with open(ticket_path, "r", encoding="utf-8") as _vf:
            line_count = sum(1 for _ in _vf)
        print(f"[verify] ticket md: {line_count} lines after write")
    except OSError:
        pass

    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


_SR_ENTRY_PATTERN = re.compile(r"^- \*\*SR-(\d+)\*\*", re.MULTILINE)


def _next_spawn_request_number(section_content: str) -> int:
    """回傳 Spawn Requests 章節內結構化條目（`- **SR-N**` 行首）最大號 +1。"""
    numbers = [int(n) for n in _SR_ENTRY_PATTERN.findall(section_content)]
    return max(numbers, default=0) + 1


def execute_add_spawn_request(args: argparse.Namespace, version: str) -> int:
    """
    追加結構化 spawn request 至 Spawn Requests 章節

    仿照 append-log 模式（file_lock 包圍 load → modify → save + auto-commit）。
    語意：agent 執行中發現應開新 ticket 的議題，寫入建議（request），
    由 PM 讀取後決定是否建 ticket（fulfillment）。
    """
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        return _execute_add_spawn_request_locked(args, version)


def _execute_add_spawn_request_locked(args: argparse.Namespace, version: str) -> int:
    """add-spawn-request 主邏輯（已位於 file_lock 內）。"""
    import sys as _sys

    from ticket_system.lib.section_locator import find_section
    from ticket_system.lib.ticket_builder import insert_missing_schema_section

    ticket = load_ticket(version, args.ticket_id)
    if not ticket:
        print(format_error(ErrorMessages.TICKET_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    # 前置檢核聚合：status / 枚舉值一次評估完整回報
    force = bool(getattr(args, "force", False))
    status_ok, status_error = require_in_progress(
        ticket,
        args.ticket_id,
        "add-spawn-request",
        allow_completed=True,
        allow_pending=False,
        force=force,
    )
    if not status_ok:
        _sys.stderr.write(status_error + "\n")

    type_valid = args.type in VALID_TICKET_TYPES
    if not type_valid:
        print(format_error(ErrorMessages.INVALID_SECTION, section=args.type))
        print(f"   有效值: {', '.join(sorted(VALID_TICKET_TYPES))}")

    priority_valid = args.priority in VALID_PRIORITIES
    if not priority_valid:
        print(format_error(ErrorMessages.INVALID_SECTION, section=args.priority))
        print(f"   有效值: {', '.join(sorted(VALID_PRIORITIES))}")

    if not status_ok or not type_valid or not priority_valid:
        return 2 if not status_ok else 1

    body = ticket.get("_body", "")
    if not body:
        print(format_error(ErrorMessages.BODY_CONTENT_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    section = "Spawn Requests"
    match = find_section(body, section)

    # 自動編號：只看 Spawn Requests 章節內的結構化條目，不掃正文
    section_content = match.content if match is not None and match.found else ""
    sr_label = f"SR-{_next_spawn_request_number(section_content)}"

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    files_value = ",".join(expand_list_arg(args.files))
    context_value = args.context if args.context else ""
    new_entry = (
        f"\n- **{sr_label}** ({timestamp})\n"
        f"  - what: {args.what}\n"
        f"  - why: {args.why}\n"
        f"  - suggested_type: {args.type}\n"
        f"  - suggested_priority: {args.priority}\n"
        f"  - related_files: {files_value}\n"
        f"  - context: {context_value}\n"
        f"  - status: pending\n"
    )

    if match is None or not match.found:
        new_body = insert_missing_schema_section(
            body, section, new_entry.lstrip("\n"), ticket_type=str(ticket.get("type", "") or "")
        )
        if new_body is None:
            print(format_error(ErrorMessages.SECTION_NOT_FOUND, ticket_id=args.ticket_id, section=section))
            return 1
        print(format_msg(TrackAcceptanceMessages.SECTION_AUTO_CREATED_FORMAT, section=section))
    else:
        section_start = match.start
        section_end = match.end
        section_text = match.text
        section_content = match.content

        updated_section = _replace_or_append_section_content(
            section_text=section_text,
            section_content=section_content,
            new_entry=new_entry,
        )
        updated_section = _trim_before_separator(updated_section, body[section_end:])
        new_body = body[:section_start] + updated_section + body[section_end:]

    # 寫回前 idempotent dedupe 重複 Schema H2（與 append-log 同防護，PC-110）
    try:
        from ticket_system.lib.ticket_builder import dedupe_schema_sections
        new_body = dedupe_schema_sections(new_body)
    except Exception as exc:
        _sys.stderr.write(f"[add-spawn-request] dedupe_schema_sections skipped: {exc}\n")

    ticket["_body"] = new_body

    ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
    save_ticket(ticket, ticket_path)

    # auto-commit（與 append-log 同機制；graceful degrade）
    # 傳入 operation="add-spawn-request"，commit 訊息不再誤標為 append-log
    from ticket_system.lib import git_utils
    commit_failed = git_utils.commit_ticket_md_reporting(
        "add-spawn-request", str(ticket_path), args.ticket_id, section,
        operation="add-spawn-request",
    )

    print(format_info(InfoMessages.LOG_APPENDED, ticket_id=args.ticket_id, section=section))
    print(f"   編號: {sr_label}")
    print(f"   what: {args.what}")

    try:
        with open(ticket_path, "r", encoding="utf-8") as _vf:
            line_count = sum(1 for _ in _vf)
        print(f"[verify] ticket md: {line_count} lines after write")
    except OSError:
        pass

    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0


def _build_spawn_request_status_value(
    status: str, spawned_tickets: list, reason: Optional[str]
) -> str:
    """組出 spawn request status 行的新值。

    對齊既有手改慣用格式（全形括號說明文字，如
    ``processed（已建 <ticket-id>）``）；processed 帶多個 spawned ticket 時
    以「、」連接。不解析既有內容——呼叫端一律整行覆蓋（見
    ``_execute_resolve_spawn_request_locked`` 的替換邏輯），故本函式只需
    產生新值，不需相容舊格式。
    """
    if status == "processed" and spawned_tickets:
        note = f"已建 {'、'.join(spawned_tickets)}"
        if reason:
            note = f"{note}，{reason}"
        return f"processed（{note}）"
    if reason:
        return f"{status}（{reason}）"
    return status


def execute_resolve_spawn_request(args: argparse.Namespace, version: str) -> int:
    """
    標記指定 spawn request（SR-N）狀態為 processed 或 dismissed。

    仿照 append-log / add-spawn-request 模式（file_lock 包圍 load → modify →
    save + auto-commit，path-limited）。語意：PM 處理完 agent 提出的 spawn
    request 建議後，用本命令收斂狀態，取代直接手改 ticket md——繞道手改會
    失去 auto-commit 保護（body 停留於未 commit 的 working tree，可能被
    git checkout/reset/stash 覆蓋回舊版本），高並行下標記累積量放大此風險。
    """
    lock_target = Path(get_ticket_path(version, args.ticket_id))
    with file_lock(lock_target):
        return _execute_resolve_spawn_request_locked(args, version)


def _execute_resolve_spawn_request_locked(args: argparse.Namespace, version: str) -> int:
    """resolve-spawn-request 主邏輯（已位於 file_lock 內）。"""
    import sys as _sys

    from ticket_system.lib.section_locator import find_section

    ticket = load_ticket(version, args.ticket_id)
    if not ticket:
        print(format_error(ErrorMessages.TICKET_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    force = bool(getattr(args, "force", False))
    status_ok, status_error = require_in_progress(
        ticket,
        args.ticket_id,
        "resolve-spawn-request",
        allow_completed=True,
        allow_pending=False,
        force=force,
    )
    if not status_ok:
        _sys.stderr.write(status_error + "\n")
        return 2

    body = ticket.get("_body", "")
    if not body:
        print(format_error(ErrorMessages.BODY_CONTENT_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    section = "Spawn Requests"
    match = find_section(body, section)
    if match is None or not match.found:
        print(format_error(ErrorMessages.SECTION_NOT_FOUND, ticket_id=args.ticket_id, section=section))
        return 1

    sr_label = args.sr_label

    # 定位單一 SR 條目：從 `- **SR-N**` 行起，到下一個 `- **SR-\d+**` 行或章節結尾
    # 為止（容忍條目內任意手改內容，包括既有全形括號說明文字，因為只需定位
    # 條目邊界，不需解析內容）。
    entry_pattern = re.compile(
        rf"(^- \*\*{re.escape(sr_label)}\*\*.*?)(?=^- \*\*SR-\d+\*\*|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    entry_match = entry_pattern.search(match.content)
    if entry_match is None:
        print(
            format_error(
                f"[Error] {args.ticket_id} 的 Spawn Requests 章節找不到 {sr_label}"
            )
        )
        return 1

    entry_text = entry_match.group(1)
    # 只定位 status 行位置並整行覆蓋，不解析行內既有內容——與既有手改格式
    # （含括號說明文字）天然相容，不會誤判破壞。
    status_line_pattern = re.compile(r"^(\s*-\s*status:\s*).*$", re.MULTILINE)
    if not status_line_pattern.search(entry_text):
        print(
            format_error(
                f"[Error] {sr_label} 條目缺少 status 行，格式無法辨識（未修改，未破壞既有內容）"
            )
        )
        return 1

    spawned_values = args.spawned_ticket or []
    new_value = _build_spawn_request_status_value(args.status, spawned_values, args.reason)
    new_entry_text = status_line_pattern.sub(
        lambda m: m.group(1) + new_value, entry_text, count=1
    )

    new_content = (
        match.content[: entry_match.start()]
        + new_entry_text
        + match.content[entry_match.end() :]
    )
    new_body = body[: match.content_start] + new_content + body[match.end :]

    # 寫回前 idempotent dedupe 重複 Schema H2（與 append-log / add-spawn-request 同防護，PC-110）
    try:
        from ticket_system.lib.ticket_builder import dedupe_schema_sections
        new_body = dedupe_schema_sections(new_body)
    except Exception as exc:
        _sys.stderr.write(f"[resolve-spawn-request] dedupe_schema_sections skipped: {exc}\n")

    ticket["_body"] = new_body

    # processed 帶 spawned ticket 時同步回填 spawned_tickets（與 add-spawned 同 dedupe 邏輯）
    added: list[str] = []
    skipped: list[str] = []
    if args.status == "processed" and spawned_values:
        existing = ticket.get("spawned_tickets") or []
        for value in spawned_values:
            if value in existing:
                skipped.append(value)
                continue
            existing.append(value)
            added.append(value)
        ticket["spawned_tickets"] = existing

    ticket_path = resolve_ticket_path(ticket, version, args.ticket_id)
    save_ticket(ticket, ticket_path)

    # auto-commit（與 append-log / add-spawn-request 同機制；graceful degrade；path-limited）
    # 傳入 operation="resolve-spawn-request"，commit 訊息不再誤標為 append-log
    from ticket_system.lib import git_utils
    commit_failed = git_utils.commit_ticket_md_reporting(
        "resolve-spawn-request", str(ticket_path), args.ticket_id, section,
        operation="resolve-spawn-request",
    )

    print(
        format_info(
            InfoMessages.FIELD_UPDATED, ticket_id=args.ticket_id, field_name=f"{sr_label} status"
        )
    )
    print(f"   status: {new_value}")
    if added:
        print(f"   spawned_tickets 新增: {', '.join(added)}")
    if skipped:
        print(f"   spawned_tickets 已存在略過: {', '.join(skipped)}")
    # 血緣衝突提示（best-effort、僅 WARNING）：此路徑接受任意既有 ticket ID
    # 作為 --spawned-ticket，是本命令補齊 remove-spawned 前的錯誤源頭
    # （見 check_reverse_source_conflict docstring）
    for value in added:
        conflict_warning = check_reverse_source_conflict(value, args.ticket_id)
        if conflict_warning:
            print(format_warning(conflict_warning), file=_sys.stderr)

    try:
        with open(ticket_path, "r", encoding="utf-8") as _vf:
            line_count = sum(1 for _ in _vf)
        print(f"[verify] ticket md: {line_count} lines after write")
    except OSError:
        pass

    return git_utils.EXIT_AUTO_COMMIT_FAILED if commit_failed else 0
