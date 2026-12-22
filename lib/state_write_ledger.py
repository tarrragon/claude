"""`.claude/state` 狀態檔的寫入登記：讓合併閘門能判定變動來自套件測試或並行 session。

寫入端（framework-issue 的兩個登記檔模組）在寫入前呼叫 record_state_write；
讀取端（合併閘門）以 read_entries 取得登記並驗證雜湊鏈。

- 先登記再寫入：快照看到的合法變動必有登記；已登記而尚未落地的項目由讀取端容忍。
- 登記檔在 `.claude/logs/`，不在被比對的狀態目錄內。
- 身分：合併閘門對套件子行程設 GATE_MARKER_ENV，寫入端照實記錄。清掉該變數再寫入的
  子行程會被當成並行 session，這是已接受的殘留。
- 失敗方向：寫入端登記失敗只寫 stderr，不影響原寫入；讀取端遇到任何不可信的登記檔
  拋 LedgerError，由閘門判紅。
"""

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

GATE_MARKER_ENV = "CLAUDE_MERGE_GATE_SUITE"
_LEDGER_PARTS = (".claude", "logs", "state-writes.jsonl")
_HASH_TYPES = (str, type(None))


class LedgerError(RuntimeError):
    """登記檔讀不到、格式錯誤或變小：不可作為歸屬依據。"""


def ledger_path(root: Path) -> Path:
    return Path(root).joinpath(*_LEDGER_PARTS)


def _file_hash(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None  # 尚未建立的檔，以 null 表示寫入前狀態


def _text_hash(text: str) -> str:
    # 寫入端用 write_text，會把換行轉成平台換行；雜湊須對應實際落地的位元組
    return hashlib.sha256(text.replace("\n", os.linesep).encode("utf-8")).hexdigest()


def record_state_write(target: Path, content: str) -> None:
    """登記「即將把 content 寫入 target」；target 為 <root>/.claude/state/<檔名>。失敗不拋出。"""
    root = target.parents[2]
    try:
        entry = {
            "file": target.name,
            "before": _file_hash(target),
            "after": _text_hash(content),
            "gate": bool(os.environ.get(GATE_MARKER_ENV)),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        path = ledger_path(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as fh:  # 單次附加整行，並行寫入不交錯
            fh.write((json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError as exc:
        sys.stderr.write(f"[state_write_ledger] 狀態檔寫入登記失敗 {target.name}：{exc}\n")


def ledger_size(root: Path) -> int:
    """登記檔目前大小，作為 read_entries 的起點；不存在為 0。"""
    try:
        return ledger_path(root).stat().st_size
    except FileNotFoundError:
        return 0  # 還沒有任何登記


def _parse(raw: bytes) -> List[Dict]:
    entries = []
    for line in raw.decode("utf-8").splitlines():
        entry = json.loads(line)
        valid = (isinstance(entry, dict) and isinstance(entry.get("file"), str)
                 and isinstance(entry.get("after"), str) and isinstance(entry.get("gate"), bool)
                 and "before" in entry and isinstance(entry["before"], _HASH_TYPES))
        if not valid:
            raise ValueError(f"欄位不符：{line[:80]}")
        entries.append(entry)
    return entries


def read_entries(root: Path, offset: int) -> Tuple[List[Dict], List[Dict]]:
    """回傳 (起點前, 起點後) 的登記；缺檔且起點為 0 時皆為空，其餘不可信情形拋 LedgerError。"""
    path = ledger_path(root)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = b""  # 起點大於 0 時由下方的大小檢查判為不可信
    except OSError as exc:
        raise LedgerError(f"讀取失敗：{exc}") from exc
    if len(raw) < offset:
        raise LedgerError(f"登記檔變小（{offset} -> {len(raw)} bytes）")
    try:
        return _parse(raw[:offset]), _parse(raw[offset:])
    except ValueError as exc:  # 含 JSON 與 UTF-8 解碼錯誤
        raise LedgerError(f"格式錯誤：{exc}") from exc
