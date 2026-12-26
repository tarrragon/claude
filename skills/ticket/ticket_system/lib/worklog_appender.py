"""
Worklog 進度行自動追加模組

在 Ticket 完成時，自動追加一行進度記錄到 main worklog。

併發安全（multi-PM 協調層 Phase 4）：main worklog 是多 session 共用的
tracked 檔案，`complete` / `batch-complete` 兩呼叫端的 read-modify-write
序列若無鎖保護，雙 session 同時 complete 不同 ticket 時會發生 lost
update（後寫者以自己讀到的舊內容覆寫檔案，先寫者的進度行消失；已有
真實案例 commit a6d1e8dd 為此問題的實例）。編輯段改用
`ticket_system.lib.file_lock.file_lock` 包圍（與 `lifecycle.py` 保護
ticket md load-modify-save 序列同一鎖模式，見該模組 docstring），寫入
後在鎖持有期間內重讀驗證自身行確實落地，缺行時 stderr 告警而非靜默
（PC-092「操作後主動驗證而非被動信任已成功」原則的落地）。
"""

import re
import sys
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from .constants import WORK_LOGS_DIR
from .file_lock import file_lock
from .git_ops import AppendSpec
from .paths import get_ticket_state_root

# main worklog 檔名格式
MAIN_WORKLOG_FILENAME_TEMPLATE = "v{version}-main.md"

# 日期標題的正則（### YYYY-MM-DD 開頭）
DATE_HEADING_PATTERN = re.compile(r"^### \d{4}-\d{2}-\d{2}")

# 開發日誌章節標題（無日期標題時，當日標題建立於此章節末尾）
DEV_LOG_HEADING = "## 開發日誌"

# 區段結束標記（下一個 ### 或 --- 或 ## ）
SECTION_END_PATTERN = re.compile(r"^(### |---|## )")

# 還原行（append_worklog_restore 寫入），group(1) 為票號
RESTORE_LINE_PATTERN = re.compile(r"^- \d{4}-\d{2}-\d{2}: (\S+) 退回 in_progress -- ")


def _build_worklog_path(version: str) -> Path:
    """
    根據版本號構建 main worklog 路徑

    Args:
        version: 版本號，例如 "0.31.1"

    Returns:
        Path: worklog 檔案路徑
    """
    bare_version = version.lstrip("v")
    parts = bare_version.split(".")
    major = parts[0]
    minor = f"{parts[0]}.{parts[1]}" if len(parts) >= 2 else bare_version

    # 根目錄改用 get_ticket_state_root()（非 get_project_root()，
    # 2026-09-02）：main worklog 的完成進度行是 ticket 狀態的一部分，
    # 在 linked worktree 內執行時必須統一寫入主倉庫，理由與票面 md /
    # topic-assignments.txt 統一寫入主倉庫相同（見 get_ticket_state_root
    # docstring）。
    root = get_ticket_state_root()
    filename = MAIN_WORKLOG_FILENAME_TEMPLATE.format(version=bare_version)

    return root / WORK_LOGS_DIR / f"v{major}" / f"v{minor}" / f"v{bare_version}" / filename


def _find_last_date_section_end(lines: list[str]) -> int | None:
    """
    找到最後一個日期標題區段的末尾位置（插入點）

    搜尋最後一個 '### YYYY-MM-DD' 標題，然後找該區段的最後一行
    （下一個 ###、---、## 之前，或檔案尾部的非空行之後）

    Args:
        lines: 檔案內容的行列表

    Returns:
        插入行的索引（在此索引之前插入），或 None 表示找不到
    """
    last_heading_idx = None
    for i, line in enumerate(lines):
        if DATE_HEADING_PATTERN.match(line):
            last_heading_idx = i

    if last_heading_idx is None:
        return None

    # 從標題之後開始，找區段結束位置
    for i in range(last_heading_idx + 1, len(lines)):
        if SECTION_END_PATTERN.match(lines[i]):
            # 在區段結束標記之前插入，跳過前面的空行
            insert_at = i
            while insert_at > last_heading_idx + 1 and lines[insert_at - 1].strip() == "":
                insert_at -= 1
            return insert_at

    # 沒有後續區段，插入到檔案末尾（最後一個非空行之後）
    insert_at = len(lines)
    while insert_at > last_heading_idx + 1 and lines[insert_at - 1].strip() == "":
        insert_at -= 1
    return insert_at


def _find_dev_log_section_end(lines: list[str]) -> int | None:
    """找「## 開發日誌」章節末尾插入點；無該章節回傳 None。"""
    start = next((i for i, ln in enumerate(lines) if ln.strip() == DEV_LOG_HEADING), None)
    if start is None:
        return None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("---") or lines[i].startswith("## "):
            end = i
            break
    while end > start + 1 and lines[end - 1].strip() == "":
        end -= 1
    return end


def _build_new_date_block(today: str, progress_line: str) -> str:
    """當日標題 + 進度行區塊（前置空行與前段分隔）。"""
    return f"\n### {today}\n\n{progress_line}"


def append_worklog_progress(version: str, ticket_id: str, title: str) -> Optional[str]:
    """
    在 main worklog 的最後一個日期區段末尾追加進度行

    格式：- {YYYY-MM-DD}: {ticket_id} 完成 -- {title}

    失敗時輸出 WARNING 但不拋出異常，不阻擋 complete 流程。

    整段 read-modify-write（含冪等性檢查、插入點計算、寫入、寫後重讀
    驗證）皆在 `file_lock(worklog_path)` 持有期間內完成，確保雙 session
    對同一 worklog 的並行 complete 序列化執行，不發生 lost update。

    Args:
        version: 版本號，例如 "0.31.1"
        ticket_id: Ticket ID，例如 "<ticket-id>"
        title: Ticket 標題

    Returns:
        實際插入的進度行（含結尾換行）；None 表示未寫入（檔案不存在、
        冪等跳過、無日期標題區段、寫後驗證失敗、例外）。呼叫端據此決定
        是否提交，並以 ``worklog_append_spec`` 包成行層級提交（只提交本次
        的行，不整檔提交 worklog）。
    """
    # 冪等性：該票最後一筆事件已是完成行時跳過，避免重複 append
    return _append_event_line(
        version,
        ticket_id,
        f"{ticket_id} 完成 -- {title}",
        skip_if=lambda lines: _is_completion_last_event(lines, ticket_id),
    )


def append_worklog_restore(version: str, ticket_id: str, reason: str) -> Optional[str]:
    """
    在 main worklog 追加「completed 退回 in_progress」行。

    格式：- {YYYY-MM-DD}: {ticket_id} 退回 in_progress -- {理由}
    理由內的換行與連續空白併成一個空格。插入位置、鎖、寫後重讀與回傳值
    語意同 ``append_worklog_progress``；本函式不做防重複。
    """
    event = f"{ticket_id} 退回 in_progress -- {' '.join(reason.split())}"
    return _append_event_line(version, ticket_id, event)


def _is_completion_last_event(lines: list[str], ticket_id: str) -> bool:
    """該票在檔內的最後一筆事件是否為完成行。

    他票的還原行整行略過：其理由可能提到本票「完成」。
    """
    completed = False
    for line in lines:
        restored = RESTORE_LINE_PATTERN.match(line)
        if restored:
            if restored.group(1) == ticket_id:
                completed = False
        elif f"{ticket_id} 完成" in line:
            completed = True
    return completed


def _append_event_line(
    version: str,
    ticket_id: str,
    event: str,
    skip_if: Optional[Callable[[list[str]], bool]] = None,
) -> Optional[str]:
    """持鎖插入一行 ``- {今日}: {event}``；``skip_if`` 收既有各行，回 True 則不寫。"""
    worklog_path = _build_worklog_path(version)

    if not worklog_path.exists():
        print(f"[WARNING] worklog 檔案不存在，跳過進度追加：{worklog_path}")
        return None

    try:
        with file_lock(worklog_path):
            content = worklog_path.read_text(encoding="utf-8")

            # 移除 keepends 用於搜尋，保留原始行用於寫回
            search_lines = content.splitlines()

            if skip_if and skip_if(search_lines):
                return None

            lines = content.splitlines(keepends=True)
            today = date.today().isoformat()
            event_line = f"- {today}: {event}"
            progress_line = f"{event_line}\n"

            insert_at = _find_last_date_section_end(search_lines)
            if insert_at is None:
                # 無任何日期標題：於「## 開發日誌」末尾建立當日標題再追加
                insert_at = _find_dev_log_section_end(search_lines)
                if insert_at is None:
                    print(
                        f"[WARNING] worklog 缺少「{DEV_LOG_HEADING}」章節與"
                        f"「### YYYY-MM-DD」日期標題，跳過進度追加：{worklog_path}"
                    )
                    return None
                progress_line = _build_new_date_block(today, progress_line)
            lines.insert(insert_at, progress_line)

            worklog_path.write_text("".join(lines), encoding="utf-8")

            # 寫後重讀驗證：自身行是否確實落地，缺行必須可見（規則 4）
            verify_content = worklog_path.read_text(encoding="utf-8")
            if event_line not in verify_content.splitlines():
                sys.stderr.write(
                    f"[WARNING] worklog 進度行寫入後重讀驗證失敗，"
                    f"未在檔案中找到自身行：{ticket_id}（{worklog_path}）\n"
                )
                return None

            return progress_line

    except Exception as e:
        print(f"[WARNING] worklog 進度追加失敗：{e}")
        return None


def _replay_progress_lines(base: str, text: str) -> str:
    """在 HEAD 版本全文 ``base`` 的最後日期區段末尾插入 ``text`` 各行。

    工作區不是「HEAD + 本次行」的超集（他人改了既有行）時由 git_ops 呼叫。
    無日期標題時插在「## 開發日誌」章節末尾；仍無則接在檔尾
    （與 AppendSpec 無 replay 的退回一致）。
    """
    lines = base.splitlines(keepends=True)
    stripped = [ln.rstrip("\n") for ln in lines]
    insert_at = _find_last_date_section_end(stripped)
    if insert_at is None:
        insert_at = _find_dev_log_section_end(stripped)
    if insert_at is None:
        return base + text
    return "".join(lines[:insert_at]) + text + "".join(lines[insert_at:])


def worklog_append_spec(progress_text: str) -> AppendSpec:
    """進度行 -> ``commit_files_isolated`` 的 ``append_lines`` 值（含 HEAD 重放）。"""
    return AppendSpec(progress_text, _replay_progress_lines)
