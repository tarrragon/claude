"""
Phase 4 Review Evidence Checker

IMP ticket complete 時檢查 Solution 章節是否含 Phase 4 審查證據。
缺少且無有效豁免行時回傳阻擋訊息（呼叫端 acceptance-gate-hook 據此擋 complete）。
豁免行格式：Phase 4 審查豁免：<類別>：<理由>，理由空白不豁免。

觸發範圍：僅 IMP type（ANA/DOC 不適用 Phase 4 重構評估）。
行為：block（由 gate 以 deny 阻擋）；同鏈 append-log 補寫時由 gate 抑制。

Phase 4 證據關鍵字：審查結果以多種形式記錄在 Solution 中，
任一命中即視為有審查證據（寬鬆匹配避免 false positive）。
"""

import re
import sys
from pathlib import Path
from typing import Optional

_claude_dir = Path(__file__).parent.parent.parent
if str(_claude_dir) not in sys.path:
    sys.path.insert(0, str(_claude_dir))

from lib.ticket_id_pattern import SEARCH_WITH_SUFFIX_RE

_APPLICABLE_TYPES = {"IMP"}

_PHASE4_EVIDENCE_KEYWORDS = [
    "並行評估",
    "parallel-evaluation",
    "多視角",
    "Phase 4",
    "phase4",
    "重構評估",
    "code-reviewer",
    "code review",
    "Layer 2",
]


def _strip_frontmatter(content: str) -> str:
    if not content.startswith("---"):
        return content
    match = re.search(r"^---\s*$", content[3:], flags=re.MULTILINE)
    if not match:
        return content
    return content[3 + match.end():]


def _extract_solution_section(body: str) -> Optional[str]:
    pattern = r"^## Solution\s*$(.*?)(?=^## |\Z)"
    match = re.search(pattern, body, flags=re.MULTILINE | re.DOTALL)
    if not match:
        return None
    return match.group(1)


# 豁免行：「Phase 4 審查豁免：<類別>：<理由>」。類別三選一，理由不可空白；
# 「審查已於父票或同批審查票完成」類別的理由須引用票號。
_EXEMPT_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?Phase 4 審查豁免[:：][ \t]*"
    r"(純文件或設定|單行修正且無邏輯分支|審查已於父票或同批審查票完成)"
    r"[ \t]*[:：][ \t]*(\S.*)$",
    flags=re.MULTILINE,
)
_EXEMPT_LINE_PREFIX_RE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?Phase 4 審查豁免.*$", flags=re.MULTILINE)
_TICKET_ID_RE = SEARCH_WITH_SUFFIX_RE
_REVIEWED_IN_OTHER_TICKET = "審查已於父票或同批審查票完成"


def _has_valid_exemption(solution_text: str) -> bool:
    for match in _EXEMPT_LINE_RE.finditer(solution_text):
        category, reason = match.group(1), match.group(2)
        if category == _REVIEWED_IN_OTHER_TICKET and not _TICKET_ID_RE.search(reason):
            continue
        return True
    return False


def _has_phase4_evidence(solution_text: str) -> bool:
    # 豁免行本身含「Phase 4」關鍵字，先剝除，避免理由空白的豁免行被當成證據
    solution_text = _EXEMPT_LINE_PREFIX_RE.sub("", solution_text)
    text_lower = solution_text.lower()
    for keyword in _PHASE4_EVIDENCE_KEYWORDS:
        if keyword.lower() in text_lower:
            return True
    return False


def has_phase4_review_evidence(body: str) -> bool:
    """公開判定：ticket body 的 Solution 章節是否含 Phase 4 審查證據。

    gate 與 lifecycle（complete 的 Review Status）共用此判定。
    """
    solution_text = _extract_solution_section(body)
    return bool(solution_text) and _has_phase4_evidence(solution_text)


def check_phase4_review_evidence(
    content: str, ticket_type: str, logger
) -> Optional[str]:
    """檢查 IMP ticket Solution 是否含 Phase 4 審查證據。

    Returns:
        warning 訊息（違規時）；通過或不適用則 None。
    """
    type_upper = (ticket_type or "").upper()
    if type_upper not in _APPLICABLE_TYPES:
        logger.debug(f"ticket type={type_upper} 非 IMP，跳過 Phase 4 審查檢查")
        return None

    body = _strip_frontmatter(content)
    solution_text = _extract_solution_section(body)

    if solution_text is None:
        logger.debug("ticket body 無 ## Solution 章節，跳過 Phase 4 審查檢查")
        return None

    if _has_phase4_evidence(solution_text):
        logger.info("Phase 4 審查證據已存在，靜默通過")
        return None

    if _has_valid_exemption(solution_text):
        logger.info("Phase 4 審查豁免行有效，靜默通過")
        return None

    logger.info(f"ticket type={type_upper} 的 Solution 缺 Phase 4 審查證據且無有效豁免行，阻擋 complete")
    return (
        "[Phase 4 審查] Solution 中未見 Phase 4 審查證據，complete 被阻擋\n"
        "依 quality-baseline 規則 2，IMP ticket 必須完成 Phase 4 重構評估（無論是否走 TDD 流程）。\n"
        "修正途徑一：執行 /parallel-evaluation 並將結論記錄到 Solution。\n"
        "修正途徑二：Solution 加一行豁免：Phase 4 審查豁免：<類別>：<理由>\n"
        "類別三選一：純文件或設定 / 單行修正且無邏輯分支 / "
        "審查已於父票或同批審查票完成（理由須引用票號）；理由空白不豁免。"
    )
