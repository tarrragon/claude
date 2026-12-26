"""todo delta 待處理清單本地登記檔：schema、路徑解析、讀寫，供
section_comment.py（寫入端 cmd_init／cmd_add／cmd_update）與
session-start-todo-delta-hook.py（讀取端）共用。

背景：「待辦與來源*」表格逐列無任何日期欄位，時間軸只能由本地快照製造；
而 SessionStart 路徑硬性禁止呼叫 `todo --json`（該呼叫預設範圍實測數秒
等級，SessionStart 已註冊數十支 hook，一支慢 hook 會改變整個啟動序列的
成本結構）。本登記檔把「有哪些列尚未被處理」這件事，改由**寫入端在每次
成功寫入後增量維護**，讀取端因此只需一次本地檔案讀取，不需任何 gh 呼叫。

同步模型（`sync_section_rows`）：呼叫端傳入一個「issue+owner+comment_id
範圍（即一個區段）內，此次寫入後的完整列集合」，本模組對該範圍做全量同
步，同一 owner 的其他區段不受影響——狀態為「待裁票」的列
upsert 進 pending；範圍內原本在 pending 但這次不再是「待裁票」（狀態改變
或整列消失）的項目視為**已處理**（ack）並移除。ack 訊號因此不是獨立的
「已讀」動作，而是隨 curator 正常的裁票／更新流程自然發生——這是
ack-based（而非 seen-based：本模組從不因為「被 SessionStart 印過」而
移除 pending 項目，只有底層資料真正變化才會移除）。

沒有 comment_id 的舊項目：來源票出現在本次的列中（不論狀態）即併入本次
範圍、由本次結果取代，否則保留。

推送範圍的裁決：本登記檔只記錄**本 consumer 透過本機 section_comment.py
寫入**所產生的列——他方 consumer 或繞過本 CLI、直接以 `gh api` 寫入的列
不會出現在此登記檔，也就不會被推送。這是成本約束下的必然選擇：偵測他方
寫入需要重新拉取全量資料（即 `todo --json`），而 SessionStart 路徑禁止
此呼叫。此範圍限制記錄於此，供日後重評。

落點：`.claude/state/framework-issue-todo-pending.json`（per-worktree，
`.claude/state/` 已列入 .gitignore，不入版控、不跨機器同步、不寫入
canonical issue——與 `owned_issues_registry` 同一層級的本機快取，遺失
或損毀時的退化行為見 `load_pending` 與呼叫端 hook 的文件）。

Schema（v1）：
    {
      "schema_version": 1,
      "pending": [
        {
          "issue": 33,
          "owner": "graph-project-docs-manager-66",
          "comment_id": "5523472948",  // 選填：舊項目無此欄或為 null
          "source_ticket": "<ticket-id>",
          "type": "IMP",
          "task": "...",
          "acceptance_count": "5",
          "priority": "P1",
          "stage": "可立即執行",
          "updated_at": "<ISO8601>"
        }
      ]
    }

讀取失敗語意：缺檔／JSON 損毀／結構不符 schema 一律回傳 None（同
`owned_issues_registry` 慣例）。None 代表「無法判定目前有哪些未處理
項目」；`load_status` 進一步區分缺檔（missing）與損毀（corrupt），呼叫端
（`session-start-todo-delta-hook.py`）依此通報「這次沒有完成檢查」並附
重建命令（`section_comment.py todo --rebuild-pending`），不在 SessionStart
重建。空清單（pending=[]）代表「已確認目前無未處理項目」，兩者語意不同，
呼叫端不可合併判斷。

誤報定義：本登記檔的內容可能落後於 canonical 真實狀態——若某列被
繞過本 CLI 的方式（直接 `gh api` 編輯 comment）標記為已處理，本登記檔
不會得知，會持續通報一個實際已處理的項目，直到下一次透過本 CLI 對同一
issue+owner 範圍執行寫入操作、觸發一次全量同步為止。這是本機快取類
機制共有的已知限制（同 `owned_issues_registry` 檔頭「遺失/不同步時...
只影響是否能走快速路徑」的定位），不是本模組的判定錯誤。
"""

import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# 掛載 `.claude` 根目錄以 import lib（scripts -> framework-issue -> skills -> .claude）。
_CLAUDE_ROOT = Path(__file__).resolve().parents[3]
if str(_CLAUDE_ROOT) not in sys.path:
    sys.path.insert(0, str(_CLAUDE_ROOT))

from lib.hook_base import get_shared_state_root  # noqa: E402
from lib.state_write_ledger import record_state_write  # noqa: E402

SCHEMA_VERSION = 1
REGISTRY_RELATIVE_PARTS = (".claude", "state", "framework-issue-todo-pending.json")

# 待通報狀態值：與 section_comment.py 的 TODO_STATUS_VALUES 語意一致，但
# 本模組刻意不 import section_comment（維持與 owned_issues_registry 同一
# 取向的零耦合），故獨立定義；兩者若未來分岔須同步維護，見上方 docstring。
PENDING_STATUS_VALUE = "待裁票"


def registry_path(project_root: Optional[Path] = None) -> Path:
    """回傳登記檔絕對路徑；傳入 project_root 時以其為根（呼叫端已決定根，
    讀寫兩端各自傳入共用根），未傳入時才經 get_shared_state_root 解析
    （linked worktree 內落在主倉庫）。不對傳入根再包一層，否則呼叫端或
    測試傳入的暫存根在 linked worktree 內會被改寫到主倉庫。"""
    root = project_root if project_root is not None else get_shared_state_root()
    for part in REGISTRY_RELATIVE_PARTS:
        root = root / part
    return root


def normalize_source_ticket(value: str) -> str:
    """正規化「來源票」欄位：去除前後空白與反引號包法差異（實測：同一份
    資料內兩種寫法並存，屬正規化不屬判定）。"""
    return (value or "").strip().strip("`").strip()


def _identity(issue: int, owner: str, source_ticket: str) -> str:
    return f"{issue}|{owner}|{normalize_source_ticket(source_ticket)}"


def load_pending(project_root: Optional[Path] = None) -> Optional[Dict]:
    """讀取登記檔。缺檔／JSON 損毀／schema 不符一律回傳 None（見檔頭
    讀取失敗語意）。"""
    path = registry_path(project_root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("schema_version") != SCHEMA_VERSION:
        return None
    if not isinstance(data.get("pending"), list):
        return None
    return data


def load_status(project_root: Optional[Path] = None) -> str:
    """回傳 "ok"、"missing"、"corrupt" 之一；讀不到內容（含非 UTF-8、權限）
    一律算 corrupt。"""
    try:
        if not registry_path(project_root).exists():
            return "missing"
        return "ok" if load_pending(project_root) is not None else "corrupt"
    except (OSError, ValueError):
        return "corrupt"


def reset_pending(project_root: Optional[Path] = None) -> None:
    """以空清單覆寫登記檔（供重建命令使用）；寫入失敗拋 OSError。"""
    _write_atomic({"schema_version": SCHEMA_VERSION, "pending": []}, project_root)


def pending_entries(project_root: Optional[Path] = None) -> Optional[List[Dict]]:
    """回傳登記檔內的 pending 項目清單；registry 缺失／損毀回傳 None。"""
    data = load_pending(project_root)
    if data is None:
        return None
    return [entry for entry in data["pending"] if isinstance(entry, dict)]


def _write_atomic(data: Dict, project_root: Optional[Path]) -> None:
    path = registry_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    record_state_write(path, payload)  # 先登記再寫入，供合併閘門判定變動來源
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, path)


def _in_sync_scope(
    entry: Dict,
    issue_number: int,
    owner: str,
    comment_id: Optional[str],
    row_tickets: set,
) -> bool:
    """既有項目是否屬於本次同步範圍（舊項目規則見檔頭「同步模型」）。"""
    if entry.get("issue") != issue_number or entry.get("owner") != owner:
        return False
    entry_comment_id = entry.get("comment_id")
    if entry_comment_id is not None:
        return entry_comment_id == comment_id
    if comment_id is None:
        return True
    return normalize_source_ticket(entry.get("source_ticket", "")) in row_tickets


def sync_section_rows(
    issue_number: int,
    owner: str,
    rows: List[Dict[str, str]],
    updated_at: str,
    project_root: Optional[Path] = None,
    *,
    comment_id: Optional[str] = None,
) -> Tuple[int, int]:
    """對 `(issue_number, owner, comment_id)` 範圍做一次全量同步，`rows` 為
    此次寫入後該區段的完整表格列集合（`來源票`／`做什麼`／`acceptance 條數`／
    `優先級`／`階段`／`狀態`，選填 `型別`）。`comment_id` 為 None 時只處理
    沒有 comment_id 的項目。

    狀態為 `PENDING_STATUS_VALUE`（待裁票）的列 upsert 進 pending；範圍內
    原本在 pending 但本次不再是「待裁票」（狀態改變或整列消失）的項目
    視為已處理並移除（見檔頭「同步模型」）。回傳 `(新增數, 移除數)` 供
    呼叫端即時回印（輔通道）。

    寫入失敗（權限、磁碟空間等）不重拋——同 `owned_issues_registry` 取向，
    本登記為 best-effort 局部加速快取，非核心功能；呼叫端已完成的
    GitHub 寫入不應因本機快取寫入失敗而回報錯誤。
    """
    try:
        data = load_pending(project_root) or {
            "schema_version": SCHEMA_VERSION,
            "pending": [],
        }
        comment_id = None if comment_id is None else str(comment_id)
        row_tickets = {normalize_source_ticket(row.get("來源票", "")) for row in rows}
        out_of_scope = []
        in_scope = set()
        for entry in data["pending"]:
            if _in_sync_scope(entry, issue_number, owner, comment_id, row_tickets):
                in_scope.add(
                    _identity(issue_number, owner, entry.get("source_ticket", ""))
                )
            else:
                out_of_scope.append(entry)

        new_scoped = []
        current_ids = set()
        added = 0
        for row in rows:
            if row.get("狀態") != PENDING_STATUS_VALUE:
                continue
            source_ticket = normalize_source_ticket(row.get("來源票", ""))
            ident = _identity(issue_number, owner, source_ticket)
            current_ids.add(ident)
            if ident not in in_scope:
                added += 1
            new_scoped.append(
                {
                    "issue": issue_number,
                    "owner": owner,
                    "comment_id": comment_id,
                    "source_ticket": source_ticket,
                    "type": row.get("型別", ""),
                    "task": row.get("做什麼", ""),
                    "acceptance_count": row.get("acceptance 條數", ""),
                    "priority": row.get("優先級", ""),
                    "stage": row.get("階段", ""),
                    "updated_at": updated_at,
                }
            )

        removed = sum(1 for ident in in_scope if ident not in current_ids)
        data["pending"] = out_of_scope + new_scoped
        _write_atomic(data, project_root)
        return added, removed
    except OSError:
        # best-effort 快取，寫入失敗不影響呼叫端已完成的 GitHub 寫入結果
        # （同 owned_issues_registry.record_owned_issue 取向）。
        return 0, 0
