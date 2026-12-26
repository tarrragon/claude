"""
套件前後比對主 checkout 的 .claude/state，並依寫入登記判定變更歸屬。
"""

import hashlib
import sys
from pathlib import Path
from typing import NamedTuple, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # .claude/，供 import lib
from lib import state_write_ledger  # noqa: E402


# ---------- 套件前後比對主 checkout 的 .claude/state ----------
#
# 快照 worktree 內跑的測試若經 get_shared_state_root 解析到主 checkout，會把假資料寫進真實狀態檔，
# 套件全綠時污染隨合併靜默留下。閘門於跑套件前後各取一次狀態目錄快照，有差異時依寫入登記
# （lib/state_write_ledger.py）判歸屬：能證明全由並行 session 寫入才放行，其餘判紅並列檔名。
STATE_DIR = ".claude/state"
# 他線 session 層 hook 隨時寫入、與本次套件無關的檔（來源：hook-health-monitor.py 於 SessionStart 寫入；
# 讀取端 lib/hook_health.py）。其餘狀態檔（如 framework-issue-*.json）由 CLI 寫入，靠登記判歸屬。
STATE_WRITER_EXCLUDES = frozenset({"last-session-start.marker"})
STATE_WRITE_MESSAGE = "[狀態污染] 測試寫入了主 checkout 的狀態檔（.claude/state）："
STATE_UNKNOWN_MESSAGE = ("[狀態變動] 來源未定：套件執行期間主 checkout 的狀態檔（.claude/state）有變動，"
                         "寫入登記無法證明是並行 session 所為：")
# 不可只叫人重跑：測試若只在檔案不存在時寫入，第一次的假資料會成為重跑的基準而過關
STATE_UNKNOWN_HINT = "先檢查所列檔案有沒有測試假資料，確認內容正確再重跑合併；重跑仍判紅時，檢查測試是否直接寫入該檔。\n"
STATE_EXTERNAL_MESSAGE = "[合併前測試] INFO：狀態檔由並行 session 寫入，不影響判定："
_STATE_TMP_SUFFIX = ".tmp"  # 登記檔模組先寫 <檔名>.tmp 再 os.replace，快照可能落在中間


def state_snapshot(repo: str) -> dict:
    """主 checkout 狀態目錄下各檔 {相對路徑: (大小, mtime_ns, sha256)}；排除清單內的檔不計；目錄不存在回空。"""
    root = Path(repo) / STATE_DIR
    snap = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if rel in STATE_WRITER_EXCLUDES:
            continue
        try:
            if not path.is_file():
                continue
            stat = path.stat()
            snap[rel] = (stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
        except OSError as exc:  # 讀不到的檔以不可比對標記保守計入，避免靜默漏判
            sys.stderr.write(f"merge-gate: 狀態檔快照讀取失敗 {rel}：{exc}\n")
            snap[rel] = ("unreadable", str(exc), "")
    return snap


def state_changes(before: dict, after: dict) -> list:
    """前後快照的新增、刪除、變動檔名（排序）。"""
    return sorted(rel for rel in before.keys() | after.keys() if before.get(rel) != after.get(rel))


class StateAttribution(NamedTuple):
    """變動檔依來源分組；tests 與 unknown 任一非空即判紅。note 為登記檔不可用的原因。"""

    tests: list
    unknown: list
    external: list
    note: str = ""


def ledger_offset(repo: str) -> Optional[int]:
    """套件開始前的登記檔大小；取不到回 None，之後有變動時一律判來源未定。"""
    try:
        return state_write_ledger.ledger_size(Path(repo))
    except OSError as exc:
        sys.stderr.write(f"merge-gate: 狀態檔寫入登記大小讀取失敗：{exc}\n")
        return None


def _chain_reaches(entries: list, start: Optional[str], end: Optional[str]) -> bool:
    """未標記登記能否由套件前雜湊逐筆接到套件後雜湊（至少一筆）。

    接不上的登記略過而不改變目前位置，所以直接寫入的內容不會因後續登記而被接受；
    到達 end 後即成立，容忍其後已登記、尚未落地的項目。
    """
    current = start
    for entry in entries:
        if entry["before"] != current:
            continue
        current = entry["after"]
        if current == end:
            return True
    return False


def _snapshot_hash(snap: dict, rel: str) -> Optional[str]:
    """快照中的雜湊；檔案不存在為 None，讀不到為空字串（不等於任何登記）。"""
    return snap[rel][2] if rel in snap else None


def _written_by_sessions(rel: str, entries: list, before: dict, after: dict) -> bool:
    start, end = _snapshot_hash(before, rel), _snapshot_hash(after, rel)
    if rel.endswith(_STATE_TMP_SUFFIX):  # 暫存檔沒有自己的登記：出現過的內容都須是某筆登記的寫入內容
        registered = {entry["after"] for entry in entries}
        return all(value in registered for value in (start, end) if value is not None)
    return end is not None and _chain_reaches(entries, start, end)


def classify_state_changes(repo: str, before: dict, after: dict, offset: Optional[int]) -> StateAttribution:
    """依寫入登記把套件期間的狀態檔變動分成測試、來源未定、並行 session 三組。"""
    changed = state_changes(before, after)
    if not changed:
        return StateAttribution([], [], [])
    if offset is None:
        return StateAttribution([], changed, [], "套件開始前讀不到登記檔")
    try:
        earlier, window = state_write_ledger.read_entries(Path(repo), offset)
    except state_write_ledger.LedgerError as exc:
        return StateAttribution([], changed, [], str(exc))
    result = StateAttribution([], [], [])
    for rel in changed:
        name = rel[:-len(_STATE_TMP_SUFFIX)] if rel.endswith(_STATE_TMP_SUFFIX) else rel
        mine = [entry for entry in window if entry["file"] == name]
        if any(entry["gate"] for entry in mine):  # 只看起點之後：歷史標記不影響本次
            result.tests.append(rel)
            continue
        # 起點前最後一筆可能已登記而在套件期間才落地
        last = [entry for entry in earlier if entry["file"] == name][-1:]
        usable = [entry for entry in last if not entry["gate"]] + mine
        (result.external if _written_by_sessions(rel, usable, before, after) else result.unknown).append(rel)
    return result


def _state_list(rels: list) -> str:
    return "".join(f"  - {STATE_DIR}/{rel}\n" for rel in rels)


def _state_violation(attribution: StateAttribution) -> str:
    """判紅理由；全部歸給並行 session 或沒有變動時為空字串。"""
    text = ""
    if attribution.tests:
        text += f"{STATE_WRITE_MESSAGE}\n{_state_list(attribution.tests)}"
    if attribution.unknown:
        note = f"（登記檔不可用：{attribution.note}）\n" if attribution.note else ""
        text += f"{STATE_UNKNOWN_MESSAGE}\n{_state_list(attribution.unknown)}{note}{STATE_UNKNOWN_HINT}"
    return text
