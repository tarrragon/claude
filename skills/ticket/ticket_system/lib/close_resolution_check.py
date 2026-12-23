"""close 與 set-closed-by 共用的 closed_by 檢查入口。

值域判定委派 `.claude/lib/close_resolution.py`（hook 也呼叫同一個函式，
三個端點值域一致）；本模組只補上 CLI 端才做的 I/O 檢查：值為 Ticket ID
時，該票須存在。

共用模組載入失敗時回傳錯誤（不放行）：值域檢查是關票的前置條件，
檢查本身無法執行時保守拒絕，並在訊息中寫出缺的檔案。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Optional

from ticket_system.constants import TICKET_ID_RE
from ticket_system.lib import paths
from ticket_system.lib.claude_lib_loader import load_claude_lib
from ticket_system.lib.parser import YAMLParseError, parse_frontmatter

SHARED_MODULE_PATH = ".claude/lib/close_resolution.py"


def check_closed_by(
    close_reason: Optional[str],
    value: Optional[str],
    load_ticket: Callable[[str, str], Any],
) -> Optional[str]:
    """檢查 closed_by 值：先驗值域，再驗 Ticket ID 指向的票存在。

    Args:
        close_reason: 該票的 close_reason
        value: 欲寫入的 closed_by 值
        load_ticket: 呼叫端模組的 `load_ticket`（由呼叫端傳入，讓呼叫端模組
            層級的替換在測試中生效）

    Returns:
        不合法時回傳錯誤訊息（含 `[Error]` 前綴）；合法時回傳 None。
    """
    shared = load_claude_lib("close_resolution")
    if shared is None:
        return (
            f"[Error] 無法載入 closed_by 值域驗證模組 {SHARED_MODULE_PATH}，"
            "為避免寫入未驗證的值，本操作不執行"
        )

    domain_error = shared.validate_closed_by(close_reason, value)
    if domain_error:
        return f"[Error] {domain_error}"

    if shared.classify_closed_by(value) == shared.KIND_TICKET_ID:
        ticket_id = (value or "").strip()
        if not _ticket_exists(ticket_id, load_ticket):
            return f"[Error] closed_by 指向的 Ticket 不存在：{ticket_id}"

    return None


def _ticket_exists(ticket_id: str, load_ticket: Callable[[str, str], Any]) -> bool:
    """票是否存在：先查 ID 前綴的版本，查無再全域找票檔並核對內容。

    票搬到其他版本目錄時保留原 ID，ID 前綴不代表所在版本。全域查找只看檔名，
    故找到後還須能解析且檔內 id 相符。全域查找的模組載不進來時視為不存在
    （不放行），並在 stderr 說明沒有查。
    """
    match = TICKET_ID_RE.match(ticket_id)
    if not match:
        return False
    if load_ticket(match.group(1), ticket_id):
        return True
    hook_ticket = load_claude_lib("hook_ticket")
    if hook_ticket is None:
        sys.stderr.write(
            f"[WARNING] 無法載入 .claude/lib/hook_ticket.py，未在其他版本目錄查找 {ticket_id}\n"
        )
        return False
    found = hook_ticket.find_ticket_file(ticket_id, project_root=paths.get_ticket_state_root())
    return found is not None and _holds_ticket(found, ticket_id)


def _holds_ticket(path: Path, ticket_id: str) -> bool:
    """檔案能讀、能解析且檔內 id 等於 ticket_id；否則在 stderr 說明原因並回 False。"""
    try:
        frontmatter, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLParseError) as exc:
        reason = f"無法讀取或解析（{type(exc).__name__}）"
    else:
        if not frontmatter:
            reason = "沒有 frontmatter"
        elif not isinstance(frontmatter, dict):
            reason = f"frontmatter 不是欄位對應（{type(frontmatter).__name__}）"
        elif frontmatter.get("id") == ticket_id:
            return True
        else:
            reason = f"檔內 id 為 {frontmatter.get('id')!r}"
    sys.stderr.write(f"[WARNING] 找到 {ticket_id} 的同名檔但不採用，{reason}：{path}\n")
    return False
