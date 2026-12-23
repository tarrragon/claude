"""dispatch 前置檢查彙整入口：readiness 與 validate 的結構化清單相接。

純函式，不寫 stdout、不改票、不取鎖。
"""

from __future__ import annotations

from typing import List, Optional

from ticket_system.commands.track_dispatch_readiness import collect_readiness_items
from ticket_system.commands.track_dispatch_validate import collect_validate_items
from ticket_system.lib.dispatch_common import PrecheckItem


def collect_precheck_items(
    ticket: dict, body: str, project_root, ticket_id: Optional[str] = None
) -> List[PrecheckItem]:
    """回傳 readiness（7 項）接 validate（6 項）的清單。"""
    return collect_readiness_items(
        ticket, body, project_root, ticket_id
    ) + collect_validate_items(ticket, body, project_root, ticket_id)
