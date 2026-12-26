"""覆寫會刪掉人寫內容時的判定、票面紀錄與日誌（append-log --replace 與 set-how 共用）。"""

import json
import re
import sys
from datetime import datetime
from typing import Optional

from ticket_system.lib.managed_subsections import (
    CONTRACT_CHANGE_SECTION_HEADING,
    find_h3_subsection,
)
from ticket_system.lib.section_locator import fenced_line_flags, find_section
from ticket_system.lib.ticket_validator import _is_placeholder

_PARENT_SECTION = "Problem Analysis"
_EMPTY_STRATEGY = "待定義"
# 行首編號（數字加 . 、 )）與項目符號（- * +）；「3.12」的小數點與「**粗體**」不算
_LINE_PREFIX = re.compile(r"^\s*(?:(?:\d+(?:\.(?!\d)|[、)])|[-*+](?=\s))\s*)+")


def normalize_reason(raw: object) -> Optional[str]:
    """--confirm-drop 的理由收成單行；去空白後為空視為未帶。"""
    if not isinstance(raw, str):
        return None
    return " ".join(raw.split()) or None


def _unfenced_h3_blocks(content: str) -> list:
    """code fence 外的 H3 子節清單 [(標題行, 內文)]。"""
    lines = content.split("\n")
    fenced = fenced_line_flags(lines)
    boundaries = [
        i for i, line in enumerate(lines)
        if not fenced[i] and re.match(r"#{2,3}\s", line)
    ]
    ends = boundaries[1:] + [len(lines)]
    return [
        (lines[start].strip(), "\n".join(lines[start + 1:end]))
        for start, end in zip(boundaries, ends)
        if lines[start].startswith("###")
    ]


def dropped_h3_titles(section_content: str, human_titles: list, new_content: str) -> list:
    """回傳覆寫後會消失、且內文不是佔位的人寫 H3（只比標題）。"""
    kept = {title for title, _ in _unfenced_h3_blocks(new_content)}
    dropped: list = []
    for title, body in _unfenced_h3_blocks(section_content):
        if title not in human_titles or title in kept or _is_placeholder(body):
            continue
        label = f"子節「{title.lstrip('#').strip()}」"
        if label not in dropped:
            dropped.append(label)
    return dropped


def dropped_sentences(old: object, new: object) -> list:
    """回傳舊 strategy 中不再出現於新文的句子（忽略行首編號與所有空白）。"""
    old_text = str(old or "")
    if old_text.strip() in ("", _EMPTY_STRATEGY):
        return []
    compact_new = "".join(str(new or "").split())
    dropped = []
    for line in old_text.split("\n"):
        for sentence in _LINE_PREFIX.sub("", line).split("。"):
            compact = "".join(sentence.split())
            if compact and compact not in compact_new:
                dropped.append(sentence.strip())
    return dropped


def append_contract_record(body: str, command: str, reason: str, items: list) -> str:
    """把一筆紀錄追加到 Problem Analysis 的「契約變更紀錄」子節（不存在則建立）。"""
    from ticket_system.commands.track_dispatch import _ensure_managed_section

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = "\n".join(
        [f"- [{timestamp}] {command}；理由：{reason}"]
        + [f"  - 移除：{item}" for item in items]
    )
    parent = find_section(body, _PARENT_SECTION)
    sub = (
        find_h3_subsection(parent.content, CONTRACT_CHANGE_SECTION_HEADING)
        if parent.found else None
    )
    if sub:
        existing = sub[3].partition("\n")[2].strip("\n")
        entry = f"{existing}\n{entry}" if existing else entry
    return _ensure_managed_section(body, CONTRACT_CHANGE_SECTION_HEADING, entry)


def write_overwrite_log(ticket_id: str, command: str, dropped: int, confirmed: bool) -> None:
    """寫一行 JSON 到 hook-logs/ticket-overwrite/；失敗只印 stderr，不影響命令結果。"""
    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "ticket_id": ticket_id,
        "command": command,
        "dropped": dropped,
        "confirmed": confirmed,
    }
    try:
        from ticket_system.lib.precondition import _resolve_hook_logs_dir

        log_dir = _resolve_hook_logs_dir() / "ticket-overwrite"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "ticket-overwrite.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:  # 日誌是旁路紀錄，任何失敗都不得改變命令結果
        sys.stderr.write(f"[WARNING] ticket-overwrite 日誌寫入失敗：{exc}\n")


def refuse_unconfirmed_drop(
    ticket_id: str, command: str, items: list, reason: Optional[str]
) -> bool:
    """有刪除項目而未帶理由時印出清單、記日誌並回傳 True（呼叫端不得寫入）。"""
    if not items or reason:
        return False
    name = command.split("（")[0]
    lines = [f"[ERROR] {name} 會刪除 {ticket_id} 的既有內容（{len(items)} 項），未寫入："]
    lines += [f"  - {item}" for item in items]
    lines.append("要保留請把它們併入新內容；確定要刪除時加 --confirm-drop <理由>（理由與被刪項目記入票面）")
    sys.stderr.write("\n".join(lines) + "\n")
    write_overwrite_log(ticket_id, command, len(items), confirmed=False)
    return True
