"""結案阻擋檢查的收集器（ticket CLI 執行端）。

依序呼叫 acceptance-gate-hook 與 phase4-decision-enforcement-hook 在 complete 前
使用的同一批阻擋判定，一次回傳全部未滿足項，不提前返回。判準在各 checker 內，
本模組不改寫、不新增。

本檔路徑是判斷「CLI 是否已含本檢查」的依據（cli_enforces_blockers），改名須同步
_BLOCKERS_RELPATH。

失敗時一律 fail-open，範圍分兩種：

- 單一 checker 在執行中拋例外（含函式內匯入失敗、phase4-decision hook 載入
  失敗）：寫 stderr 與日誌、略過該項，其餘照跑。
- acceptance_checkers 套件匯入即失敗（__init__.py 匯入的任一模組缺失或壞掉）：
  本模組匯入不了，整個收集器不執行，由呼叫端記為未執行。
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

_HOOKS_DIR = Path(__file__).resolve().parent.parent
# hooks/：acceptance_checkers 套件；.claude/：checker 依賴的 lib 套件
for _path in (str(_HOOKS_DIR), str(_HOOKS_DIR.parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

_PHASE4_DECISION_HOOK = "phase4-decision-enforcement-hook.py"
_PHASE4_DECISION_MODULE = "phase4_decision_enforcement_hook"
_BLOCKERS_RELPATH = os.path.join(
    ".claude", "hooks", "acceptance_checkers", "completion_blockers.py"
)

# 兩支 hook 把同鏈結案交給 CLI 時輸出的同一行
CLI_HANDOVER_NOTE = "[INFO] 結案檢查由 CLI 於執行當下判定"

# CLI 的版本不由 cwd 決定的寫法：uv 的 --project／--directory 選項、以路徑呼叫
# ticket。字面比對整條命令（含 shell -c 字串）；誤判成立只是回到阻擋。
_CLI_NOT_FROM_CWD_RE = re.compile(
    r"(?<![\w-])--(?:project|directory)(?![\w-])"
    r"|/ticket[\"']?\s+track\s+(?:complete|finish|batch-complete)(?![\w-])"
)


def cli_enforces_blockers(command: str, session_dir: Optional[str]) -> bool:
    """命令中每個結案命令所在的 checkout 是否都含本收集器（CLI 會自行檢查）。

    hook 讀主 checkout 的碼，ticket CLI 依 cwd 取所在 checkout 的碼，兩者可能
    不同版。任一判不出來即回 False（呼叫端照舊阻擋）：目錄含變數或不存在、
    找不到 checkout、沒有結案命令、拋例外。命令含 --project／--directory 或以
    路徑呼叫 ticket 時，執行的 CLI 不由 cwd 決定，同樣回 False。

    Args:
        command: Bash 命令全文
        session_dir: payload 的 cwd；None 時用 os.getcwd()
    """
    try:
        from lib.ticket_command_parse import (
            COMPLETE_VERBS,
            _checkout_root_of_dir,
            _scan_targets,
        )

        targets = _scan_targets(
            command, session_dir or os.getcwd(), False, 0, COMPLETE_VERBS
        )
        if not targets or _CLI_NOT_FROM_CWD_RE.search(command):
            return False
        for _verb, directory, unknown in targets:
            if unknown or not directory or not os.path.isdir(directory):
                return False
            root = _checkout_root_of_dir(directory)
            if not root or not os.path.isfile(os.path.join(root, _BLOCKERS_RELPATH)):
                return False
        return True
    except Exception as exc:  # noqa: BLE001 — 判不出來視為 CLI 未接手
        sys.stderr.write(f"[completion_blockers] 無法判定 CLI 是否接手，視為否: {exc}\n")
        return False


def _hook_protection(ticket_id, content, frontmatter, project_dir, logger):
    from acceptance_checkers.hook_protection_acceptance_checker import (
        check_hook_protection_acceptance,
    )

    blocked, message = check_hook_protection_acceptance(frontmatter, logger, content)
    return message if blocked else None


def _unpaired_user_todos(ticket_id, content, frontmatter, project_dir, logger):
    from acceptance_checkers.coordination_todo_checker import check_unpaired_user_todos

    blocked, message = check_unpaired_user_todos(content, frontmatter, ticket_id, logger)
    return message if blocked else None


def _ana_spawn(ticket_id, content, frontmatter, project_dir, logger, warnings=None):
    from acceptance_checkers.ana_spawn_consistency_checker import (
        check_ana_spawn_consistency,
        collect_reverse_lineage_ids,
    )

    blocked, message = check_ana_spawn_consistency(
        content,
        frontmatter,
        logger,
        reverse_lineage_lookup=lambda tid: collect_reverse_lineage_ids(project_dir, tid),
    )
    if blocked:
        return message
    if message:  # 反向血緣查詢失敗時的降級警告
        if warnings is None:
            sys.stderr.write(message + "\n")
        else:
            warnings.append(message)
    return None


def _phase4_review(ticket_id, content, frontmatter, project_dir, logger):
    from acceptance_checkers.phase4_review_checker import check_phase4_review_evidence

    return check_phase4_review_evidence(content, frontmatter.get("type", ""), logger)


def _experiment_artifact(ticket_id, content, frontmatter, project_dir, logger):
    from acceptance_checkers.experiment_artifact_checker import (
        check_experiment_artifact_residual,
    )

    blocked, message = check_experiment_artifact_residual(ticket_id, project_dir, logger)
    return message if blocked else None


def _load_phase4_decision_hook():
    """以檔案路徑載入 hook（檔名含連字號，無法 import）。"""
    module = sys.modules.get(_PHASE4_DECISION_MODULE)
    if module is not None:
        return module
    spec = importlib.util.spec_from_file_location(
        _PHASE4_DECISION_MODULE, _HOOKS_DIR / _PHASE4_DECISION_HOOK
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[_PHASE4_DECISION_MODULE] = module  # dataclass 需要模組已登記
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[_PHASE4_DECISION_MODULE]
        raise
    return module


def _phase4_decision(ticket_id, content, frontmatter, project_dir, logger):
    """只取「技術債務=發現而無票號」；延後話術在 hook 端僅警告，故不收。"""
    hook = _load_phase4_decision_hook()
    if hook.detect_hook_self_reference(content):
        return None
    hits = hook.find_untracked_tech_debt(content.split("\n"))
    if not hits:
        return None
    rows = "\n".join("  line {}: 「{}」".format(h.line_no, h.text) for h in hits)
    return hook.TECH_DEBT_UNFILED_MESSAGE.format(ticket_id=ticket_id) + "\n" + rows


_CHECKS: Dict[str, Callable] = {
    "hook_protection": _hook_protection,
    "unpaired_user_todos": _unpaired_user_todos,
    "ana_spawn": _ana_spawn,
    "phase4_review": _phase4_review,
    "experiment_artifact": _experiment_artifact,
    "phase4_decision": _phase4_decision,
}


def collect_completion_blockers(
    ticket_id: str,
    content: str,
    frontmatter: dict,
    project_dir: Path,
    logger,
    sources: Optional[Sequence[str]] = None,
    warnings: Optional[List[str]] = None,
) -> List[Tuple[str, str]]:
    """回傳全部未滿足的阻擋項 [(來源, 訊息)]。

    Args:
        ticket_id: 票號
        content: 票檔完整內容（含 frontmatter）
        frontmatter: lib.parse_ticket_frontmatter(content) 的結果
        project_dir: 票務狀態根目錄
        logger: 日誌物件
        sources: 只執行指定來源（依給定順序）；None 表示全部
        warnings: 給定時，ana_spawn 的不阻擋警告收進此清單、不寫 stderr
    """
    blockers: List[Tuple[str, str]] = []
    for source in sources or _CHECKS:
        extra = {"warnings": warnings} if source == "ana_spawn" else {}
        try:
            message = _CHECKS[source](
                ticket_id, content, frontmatter, project_dir, logger, **extra
            )
        except Exception as exc:  # noqa: BLE001 — 單項故障不得中斷其餘檢查
            notice = f"[completion_blockers] {ticket_id} 的 {source} 檢查失敗，略過該項: {exc}"
            sys.stderr.write(notice + "\n")
            logger.error(notice, exc_info=True)
            continue
        if message:
            blockers.append((source, message))
    return blockers
