"""IMP 票分析章節是否仍為 placeholder 的判定（單一來源，不依賴 filelock）。

兩支 hook 共用：analysis-before-edit-checkpoint（代理人寫產品檔前 deny／提醒）與
agent-dispatch-validation（派發時提示 PM）。hook 檔名含連字號不能互相匯入，
故判定放在 lib；只匯入 hook 環境保證可用的 ticket_system.lib 模組。
"""

from pathlib import Path
from typing import Dict, Optional, Tuple

from ticket_system.lib.dispatch_skeleton import RED_RUN_LINE, requires_red_run
from ticket_system.lib.managed_subsections import (
    CLI_MANAGED_H3_HEADINGS,
    CREATE_GENERATED_H3_HEADINGS,
    find_h3_subsection,
)
from ticket_system.lib.section_locator import find_section
from ticket_system.lib.ticket_validator import _is_placeholder

TICKET_TYPE_IMP = "IMP"
SECTION_TEST_RESULTS = "Test Results"
SECTION_PROBLEM_ANALYSIS = "Problem Analysis"

GUIDANCE_T = "先實跑新增測試，把紅燈輸出寫入 Test Results。" + RED_RUN_LINE
GUIDANCE_P = "先讀票面與相關程式碼，把問題根因與預計修改點寫入 Problem Analysis。"


def _strip_cli_generated(content: str) -> str:
    """移除 CLI 自動寫入的子節（查重紀錄、派發日誌、Commit 規範）。

    這些子節由 ticket create／dispatch 寫入，不代表執行者已做分析；不先移除，
    分析未填的票會被判成已填而放行。子節清單取自 ticket_system 的單一定義。
    """
    for heading in (*CLI_MANAGED_H3_HEADINGS, *CREATE_GENERATED_H3_HEADINGS):
        sub = find_h3_subsection(content, heading)
        if sub:
            content = content[: sub[0]] + content[sub[2]:]
    return content


def pending_section(path: Path, fm: Dict, logger) -> Optional[Tuple[str, str]]:
    """回傳 (章節名, 補寫指引)；章節已填、不存在或非 IMP 時回傳 None。"""
    ticket_type = fm.get("type")
    if ticket_type != TICKET_TYPE_IMP:
        # 證據只來自實作票；DOC／ANA 的分析章節為選填，且 .claude/**/*.md 皆屬產品檔
        logger.info("非 IMP 票（%s），放行: %s", ticket_type, path.name)
        return None
    form_t = requires_red_run(ticket_type, fm.get("acceptance"))
    section, guidance = (
        (SECTION_TEST_RESULTS, GUIDANCE_T) if form_t else (SECTION_PROBLEM_ANALYSIS, GUIDANCE_P)
    )
    match = find_section(path.read_text(encoding="utf-8"), section)
    if not match.found:
        logger.info("票面無 %s 章節，放行: %s", section, path.name)
        return None
    if not _is_placeholder(_strip_cli_generated(match.content)):
        return None
    return section, guidance
