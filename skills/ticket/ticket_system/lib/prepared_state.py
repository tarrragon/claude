"""實作票備妥狀態的判定：由票面與 repo 算出狀態代號與原因。

狀態是「核對時的基準 commit 對現行主線」的衍生值，讀取時計算、不回寫票面。
比較端固定為 repo_root 的 HEAD，只讀 git 物件庫，不讀工作區；呼叫端傳入
`paths.get_ticket_state_root()`，在 linked worktree 內它仍是主 checkout 的根。

兩層：寫入檔有內容差異只是「有變動」；票面被改、錨點消失、宣告新建的路徑
已存在、依賴在核對後完成，才是「過期」。
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional

from ticket_system.constants import STATUS_PENDING
from ticket_system.lib.file_conflict import write_files
from ticket_system.lib.file_contention import is_aggregate_file
from ticket_system.lib.managed_subsections import PREPARED_SECTION_HEADING, find_h3_subsection
from ticket_system.lib.parser import YAMLParseError
from ticket_system.lib.prepared_record import (
    PreparedRecord,
    _content_at,
    _file_exists_at,
    _git,
    compute_fingerprint,
    parse_record,
)
from ticket_system.lib.section_locator import find_section
# ticket_loader 須先於 ticket_ops 載入：兩者互相匯入，順序相反時 ImportError
from ticket_system.lib.ticket_loader import parse_frontmatter
from ticket_system.lib.ticket_ops import find_ticket_path_by_id, resolve_id_from_ref

logger = logging.getLogger(__name__)

STATE_NOT_APPLICABLE = "na"
STATE_NONE = "none"
STATE_INVALID = "invalid"
STATE_UNKNOWN = "unknown"
STATE_OUTDATED = "outdated"
STATE_CHANGED = "changed"
STATE_OK = "ok"

OUTDATED_FINGERPRINT = "fingerprint"
OUTDATED_ANCHOR = "anchor"
OUTDATED_NEW_PATH_EXISTS = "new_path_exists"
OUTDATED_DEPENDENCY = "dependency"

# 過期原因的對外說明；清單命令與派發提示都取這裡，不各自重寫
OUTDATED_REASON_TEXT = {
    OUTDATED_FINGERPRINT: "票面在核對後被修改",
    OUTDATED_ANCHOR: "錨點消失",
    OUTDATED_NEW_PATH_EXISTS: "宣告新建的路徑已存在",
    OUTDATED_DEPENDENCY: "依賴在核對後完成",
}

# 子節內不屬紀錄內容的行：解析與指紋都略過
RECORD_META_PREFIXES = ("基準：", "核對者：", "時間：")

_COMMIT_RE = re.compile(r"[0-9a-fA-F]{40}")

TicketResolver = Callable[[str], Optional[Dict[str, Any]]]


@dataclass
class PreparedState:
    """判定結果。

    reason 在 outdated 時為 OUTDATED_REASON_TEXT 的鍵，在 invalid 與 unknown 時
    為說明文字，其餘為空字串。
    """

    code: str
    reason: str = ""
    changed_files: List[str] = field(default_factory=list)
    base_commit: Optional[str] = None


class _GitFailed(Exception):
    """git 命令以非 0 結束；判定改報 unknown，不當成沒有差異。"""


def evaluate_prepared_state(
    ticket: Dict[str, Any],
    repo_root: Path,
    resolve_ticket: Optional[TicketResolver] = None,
) -> PreparedState:
    """依序判定備妥狀態，先命中者為準。ticket 須含 `_body`。

    resolve_ticket 由票號取依賴票的 frontmatter，未傳入時讀票檔。
    """
    if ticket.get("status") != STATUS_PENDING or ticket.get("type") != "IMP":
        return PreparedState(STATE_NOT_APPLICABLE)
    if "prepared_commit" not in ticket:
        return PreparedState(STATE_NONE)

    base = str(ticket["prepared_commit"])
    if not _COMMIT_RE.fullmatch(base):
        return PreparedState(STATE_INVALID, "prepared_commit 不是 40 位十六進位")
    if not ticket.get("prepared_fingerprint"):
        return PreparedState(STATE_INVALID, "缺 prepared_fingerprint", base_commit=base)
    record_text = extract_record_text(ticket.get("_body") or "")
    if record_text is None:
        reason = f"Problem Analysis 下找不到〈{PREPARED_SECTION_HEADING}〉子節"
        return PreparedState(STATE_INVALID, reason, base_commit=base)
    record = parse_record(record_text)
    if record.errors:
        return PreparedState(STATE_INVALID, "；".join(record.errors), base_commit=base)

    try:
        return _evaluate_against_head(
            ticket, record, record_text, Path(repo_root), base, resolve_ticket or _read_ticket
        )
    except (OSError, _GitFailed) as error:
        logger.warning("備妥狀態無法判定（%s）：%s", ticket.get("id"), error)
        return PreparedState(STATE_UNKNOWN, f"git 執行失敗：{error}", base_commit=base)


def extract_record_text(body: str) -> Optional[str]:
    """取〈備妥核對〉子節的紀錄內容行；子節不在 Problem Analysis 下時回傳 None。"""
    analysis = find_section(body, "Problem Analysis")
    subsection = find_h3_subsection(analysis.content, PREPARED_SECTION_HEADING) if analysis.found else None
    if subsection is None:
        return None
    _, content_start, end, _ = subsection
    lines = analysis.content[content_start:end].splitlines()
    return "\n".join(line for line in lines if not line.strip().startswith(RECORD_META_PREFIXES))


def _evaluate_against_head(
    ticket: Dict[str, Any],
    record: PreparedRecord,
    record_text: str,
    repo_root: Path,
    base: str,
    resolve_ticket: TicketResolver,
) -> PreparedState:
    if _git(repo_root, "cat-file", "-e", f"{base}^{{commit}}").returncode != 0:
        return PreparedState(STATE_UNKNOWN, "基準 commit 不存在", base_commit=base)
    if _git(repo_root, "merge-base", "--is-ancestor", base, "HEAD").returncode != 0:
        return PreparedState(STATE_UNKNOWN, "基準不是 HEAD 的祖先", base_commit=base)

    if compute_fingerprint(ticket, record_text) != ticket["prepared_fingerprint"]:
        outdated = OUTDATED_FINGERPRINT
    elif _anchor_missing(record, repo_root):
        outdated = OUTDATED_ANCHOR
    elif any(_file_exists_at(repo_root, "HEAD", path) for path in record.new_paths):
        outdated = OUTDATED_NEW_PATH_EXISTS
    elif _dependency_completed_after(ticket, repo_root, base, resolve_ticket):
        outdated = OUTDATED_DEPENDENCY
    else:
        changed = _changed_files(ticket, repo_root, base)
        code = STATE_CHANGED if changed else STATE_OK
        return PreparedState(code, changed_files=changed, base_commit=base)
    return PreparedState(STATE_OUTDATED, outdated, base_commit=base)


def _anchor_missing(record: PreparedRecord, repo_root: Path) -> bool:
    for path, literals in record.anchors.items():
        # 檔案不存在時內容為空字串；字面非空由 parse_record 保證，必然判為消失
        content = _content_at(repo_root, "HEAD", path)
        if any(literal not in content for literal in literals):
            return True
    return False


def _dependency_completed_after(
    ticket: Dict[str, Any], repo_root: Path, base: str, resolve_ticket: TicketResolver
) -> bool:
    dependency_ids = _dependency_ids(ticket)
    if not dependency_ids:
        return False
    # ^{commit}：基準若是 annotated tag，git show 會先印 tag 標頭
    base_epoch = int(
        _git_output(
            repo_root, "show", "-s", "--no-show-signature", "--format=%ct", f"{base}^{{commit}}"
        )
    )
    for dependency_id in dependency_ids:
        completed_at = (resolve_ticket(dependency_id) or {}).get("completed_at")
        if completed_at and _to_epoch(completed_at, dependency_id) > base_epoch:
            return True
    return False


def _dependency_ids(ticket: Dict[str, Any]) -> List[str]:
    """blockedBy 的票號；清單以外的值當成逗號分隔字串。"""
    refs = ticket.get("blockedBy") or []
    if not isinstance(refs, list):
        refs = str(refs).split(",")
    ids = (resolve_id_from_ref(ref).strip() for ref in refs)
    return [ticket_id for ticket_id in ids if ticket_id]


def _to_epoch(completed_at: Any, ticket_id: str) -> float:
    """票面時間不含時區，以本機時區解讀。"""
    try:
        return datetime.fromisoformat(str(completed_at)).timestamp()
    except ValueError:
        logger.warning("依賴票 %s 的 completed_at 無法解析，不計入過期判定：%s", ticket_id, completed_at)
        return 0.0


def _read_ticket(ticket_id: str) -> Optional[Dict[str, Any]]:
    path = find_ticket_path_by_id(ticket_id)
    if path is None:
        return None
    try:
        frontmatter = parse_frontmatter(Path(path).read_text(encoding="utf-8"))[0]
    except (OSError, UnicodeDecodeError, YAMLParseError) as error:
        logger.warning("依賴票 %s 讀取失敗，不計入過期判定：%s", ticket_id, error)
        return None
    if not isinstance(frontmatter, dict):
        logger.warning("依賴票 %s 的 frontmatter 不是鍵值對，不計入過期判定", ticket_id)
        return None
    return frontmatter


def _changed_files(ticket: Dict[str, Any], repo_root: Path, base: str) -> List[str]:
    own_file = f"{ticket.get('id')}.md"
    paths = [
        path
        for path in (raw.strip() for raw in write_files(ticket))
        if path and not is_aggregate_file(path) and PurePosixPath(path).name != own_file
    ]
    # 空的路徑清單會讓 git diff 比對整個 repo
    if not paths:
        return []
    output = _git_output(
        repo_root, "--literal-pathspecs", "diff", "--name-only", "--no-renames", "-z", base, "HEAD", "--", *paths
    )
    return [path for path in output.split("\0") if path]


def _git_output(repo_root: Path, *args: str) -> str:
    result = _git(repo_root, *args)
    if result.returncode != 0:
        raise _GitFailed(result.stderr.decode("utf-8", errors="replace").strip())
    return result.stdout.decode("utf-8", errors="replace")
