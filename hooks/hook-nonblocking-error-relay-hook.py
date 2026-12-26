#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""hook-nonblocking-error-relay-hook（UserPromptSubmit、PostToolUse）

Why:
  直接註冊的 hook 若在 import 期崩潰（exit 1），runtime 記為 non-blocking
  error：stderr 只寫進 transcript 的 attachment（type=hook_non_blocking_error），
  不送模型，工具照常執行。框架的 liveness 寫在 run_hook_safely 內，崩潰的
  hook 到不了那裡，因此兩邊都沒有模型看得到的紀錄（2026-11 實測，
  SessionStart、UserPromptSubmit、PreToolUse、PostToolUse 四個事件結果相同）。

Consequence:
  防護類 hook 在 import 期壞掉時，模型與 liveness 查詢都看不出它沒有在運作，
  守衛失效與「沒有違規」同形。

Action:
  在後續事件讀取 transcript 自上次位置之後新增的完整行，挑出
  hook_non_blocking_error 與逾時（hook_cancelled 且 timedOut 為 true），以
  additionalContext 告知模型 hook 檔名、事件與一行摘要；同時每筆寫一行紀錄到
  hook-logs/_nonblocking_errors/<session>.jsonl，供 `ticket track hook-liveness`
  統計。

  - 逾時紀錄的 command 欄有兩種形狀：註冊命令原文（含 .py），以及
    「command hook 12」這種沒有檔名的文字；取不到檔名時以 command 原文代替。
  - 讀取來源：payload 的 transcript_path；payload 不是代理人環境時，另讀
    <transcript 去副檔名>/subagents/agent-*.jsonl 中修改時間不早於 last_scan 者。
    代理人環境不讀該目錄，也不更新 last_scan。
  - 增量讀取：state 記 {offsets: {檔案路徑: offset}, last_scan, recent_uuids}，
    只讀 offset 之後的完整行；檔案變短（offset 超過檔案大小）時從頭讀，以
    recent_uuids（跨檔共用）去重。舊格式的單一 offset 視為 transcript_path 的。
  - 並行：state 不加鎖，重疊的呼叫可能重送同一筆提醒、重複寫紀錄（後果只是
    多一則訊息；hook-liveness 以 uuid 去重）。
  - 註冊事件：UserPromptSubmit（回合起點，涵蓋 SessionStart 與上回合 Stop
    的錯誤）與 PostToolUse（回合中，涵蓋 PreToolUse／PostToolUse 的錯誤）。
    不註冊 PreToolUse：PostToolUse 已在下一個工具前送達，再加 PreToolUse
    只會讓每次工具呼叫多跑一次。
  - 摘要行：Traceback 的首行固定是 "Traceback (most recent call last):"，
    看不出原因，改取末行（例外類型與訊息）；其餘取首行。
  - 受眾：模型（additionalContext）。
  - 失敗語意：不阻擋任何操作。讀取端執行期例外由 run_hook_safely 寫日誌檔、
    本 hook 寫 stderr 摘要，以 exit 1 結束：runtime 記為 non-blocking error，
    下一次 relay 成功執行時轉告模型（以 uuid 去重，同一筆不重複；累積多筆
    合併為一則，提醒次數不超過失敗次數）。若改回 exit 0，runtime 不留紀錄，
    relay 自己的失敗沒有任何讀取端看得到。
    觸發條件：state 或紀錄目錄無法寫入、payload 解析失敗等。transcript 不存在
    不算失敗（無可讀內容），exit 0。
    已知限制：relay 持續失敗（含 import 期）時無法轉告自己，需要另一個讀取端。

環境變數（測試隔離）：
  HOOK_NONBLOCKING_RELAY_STATE_DIR、HOOK_NONBLOCKING_RELAY_RECORDS_DIR
"""

import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import emit_hook_output, run_hook_safely  # noqa: E402
from lib.hook_base import get_shared_state_root  # noqa: E402
from lib.hook_io import is_subagent_environment  # noqa: E402

HOOK_NAME = "hook-nonblocking-error-relay"
ERROR_TYPE = "hook_non_blocking_error"
CANCELLED_TYPE = "hook_cancelled"
ATTACHMENT_MARKERS = (ERROR_TYPE.encode("utf-8"), CANCELLED_TYPE.encode("utf-8"))
KIND_ERROR = "error"
KIND_TIMEOUT = "timeout"
# runtime 寫入 stderr 欄位時一律加此前綴；hook 無 stderr 時其後接 NO_STDERR_MARK
RUNTIME_STDERR_PREFIX = "Failed with non-blocking status code:"
NO_STDERR_MARK = "No stderr output"
TRACEBACK_PREFIX = "Traceback (most recent call last)"
SUMMARY_MAX_CHARS = 200
MAX_LISTED_ERRORS = 5
RECENT_UUID_LIMIT = 200
_HOOK_FILE_RE = re.compile(r"([\w.-]+\.py)\b")

ENV_STATE_DIR = "HOOK_NONBLOCKING_RELAY_STATE_DIR"
ENV_RECORDS_DIR = "HOOK_NONBLOCKING_RELAY_RECORDS_DIR"


def _warn(message: str) -> None:
    """stderr 通道（完整 traceback 由 run_hook_safely 寫日誌檔）。"""
    sys.stderr.write(f"[{HOOK_NAME}] {message}\n")


def _hook_logs_dir() -> Path:
    return get_shared_state_root() / ".claude" / "hook-logs"


def _state_dir() -> Path:
    override = os.environ.get(ENV_STATE_DIR)
    return Path(override) if override else _hook_logs_dir() / HOOK_NAME / "state"


def _records_dir() -> Path:
    override = os.environ.get(ENV_RECORDS_DIR)
    return Path(override) if override else _hook_logs_dir() / "_nonblocking_errors"


def _safe_session_id(session_id: str) -> str:
    return re.sub(r"[^\w.-]", "_", session_id) or "unknown"


# ---------------------------------------------------------------------------
# 摘要與檔名
# ---------------------------------------------------------------------------


def _non_empty_lines(text: str) -> List[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def summarize_output(stderr: str, stdout: str) -> str:
    """取一行摘要：先去掉 runtime 前綴；Traceback 取末行，其餘取首行；
    runtime 標示無 stderr 時改用 stdout 首行。"""
    text = (stderr or "").strip()
    if text.startswith(RUNTIME_STDERR_PREFIX):
        text = text[len(RUNTIME_STDERR_PREFIX):].strip()
    lines = _non_empty_lines(text)
    if not lines or lines[0] == NO_STDERR_MARK:
        lines = _non_empty_lines(stdout)
        summary = lines[0] if lines else "（無輸出）"
    elif lines[0].startswith(TRACEBACK_PREFIX):
        summary = lines[-1]
    else:
        summary = lines[0]
    if len(summary) > SUMMARY_MAX_CHARS:
        summary = summary[:SUMMARY_MAX_CHARS] + "…"
    return summary


def extract_hook_file(command: str) -> Optional[str]:
    """從註冊命令取 hook 檔名（最後一個 *.py）。"""
    matches = _HOOK_FILE_RE.findall(command or "")
    return matches[-1] if matches else None


# ---------------------------------------------------------------------------
# 增量讀取
# ---------------------------------------------------------------------------


def _is_relayable(attachment: object) -> bool:
    """非阻擋錯誤，或逾時造成的取消（其他原因的取消不收）。"""
    if not isinstance(attachment, dict):
        return False
    if attachment.get("type") == ERROR_TYPE:
        return True
    return attachment.get("type") == CANCELLED_TYPE and attachment.get("timedOut") is True


def read_new_errors(transcript: Path, offset: int) -> Tuple[List[dict], int]:
    """讀 offset 之後的完整行，回傳 (錯誤 entry 清單, 新 offset)。

    先以位元組比對 marker 再解析 JSON，避免逐行解析整份 transcript。
    檔案比 offset 短時視為重寫，從頭讀。末行未寫完（無換行）不推進位置。
    """
    size = transcript.stat().st_size
    if offset > size:
        offset = 0
    with transcript.open("rb") as fh:
        fh.seek(offset)
        chunk = fh.read(size - offset)
    last_newline = chunk.rfind(b"\n")
    if last_newline < 0:
        return [], offset
    complete = chunk[: last_newline + 1]
    errors: List[dict] = []
    for raw in complete.split(b"\n"):
        if not any(marker in raw for marker in ATTACHMENT_MARKERS):
            continue
        try:
            entry = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue  # 非 JSON 行不屬於本 hook 要找的 attachment，略過
        attachment = entry.get("attachment") if isinstance(entry, dict) else None
        if _is_relayable(attachment):
            errors.append(entry)
    return errors, offset + len(complete)


def _changed_agent_files(transcript: Path, last_scan: float) -> Tuple[List[Path], bool]:
    """回傳 (修改時間不早於 last_scan 的代理人檔, 是否全部都判讀得到)。"""
    changed: List[Path] = []
    complete = True
    for path in sorted((transcript.with_suffix("") / "subagents").glob("agent-*.jsonl")):
        try:
            if path.stat().st_mtime >= last_scan:
                changed.append(path)
        except OSError as exc:
            _warn(f"代理人檔無法讀取，下次再試: {path.name}: {exc}")
            complete = False
    return changed, complete


def _read_sources(
    transcript: Path, offsets: dict, last_scan: float, include_agents: bool
) -> Tuple[List[Tuple[dict, str]], float]:
    """讀主 transcript 與代理人檔，就地更新 offsets。

    回傳 ((entry, 代理人檔名；主 transcript 為空字串) 清單, 新的 last_scan)。
    有代理人檔讀不到時保留舊 last_scan，下次仍會開啟它。
    """
    scan_started = time.time()
    agent_files, complete = (
        _changed_agent_files(transcript, last_scan) if include_agents else ([], False)
    )
    found: List[Tuple[dict, str]] = []
    for path in [transcript] + agent_files:
        key = str(path)
        offset = offsets.get(key, 0)
        if not isinstance(offset, int) or offset < 0:
            offset = 0
        try:
            entries, offsets[key] = read_new_errors(path, offset)
        except OSError as exc:
            if path == transcript:
                raise
            _warn(f"代理人檔無法讀取，下次再試: {path.name}: {exc}")
            complete = False
            continue
        agent_file = "" if path == transcript else path.name
        found.extend((entry, agent_file) for entry in entries)
    return found, scan_started if complete else last_scan


# ---------------------------------------------------------------------------
# state 與紀錄
# ---------------------------------------------------------------------------


def _empty_state() -> dict:
    return {"offsets": {}, "last_scan": 0, "recent_uuids": []}


def _parse_state(state: dict, transcript_key: str) -> Tuple[dict, float, list]:
    """取出 (offsets, last_scan, recent_uuids)；舊格式的 offset 屬於 transcript_path。"""
    offsets = state.get("offsets")
    if not isinstance(offsets, dict):
        offsets = {transcript_key: state["offset"]} if "offset" in state else {}
    last_scan = state.get("last_scan", 0)
    if not isinstance(last_scan, (int, float)):
        last_scan = 0
    recent = state.get("recent_uuids", [])
    if not isinstance(recent, list):
        recent = []
    return dict(offsets), last_scan, recent


def load_state(path: Path) -> dict:
    if not path.is_file():
        return _empty_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _warn(f"state 讀取失敗，從頭讀取: {exc}")
        return _empty_state()
    return data if isinstance(data, dict) else _empty_state()


def save_state(path: Path, state: dict) -> None:
    """原子寫入 state。

    同一 session 的 hook 呼叫會重疊（主線程與 subagent 並行）；暫存檔名每次唯一，
    先完成的一方才不會把另一方的暫存檔改名走。並行時以後寫入者為準。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(state, ensure_ascii=False))
        os.replace(tmp, path)
    except BaseException:
        # 名稱唯一，殘檔不會被下次寫入覆蓋，須自行清除；例外由 main 寫 stderr 與日誌
        Path(tmp).unlink(missing_ok=True)
        raise


def _to_record(entry: dict, session_id: str, agent_file: str) -> dict:
    att = entry["attachment"]
    command = att.get("command", "")
    if att.get("type") == CANCELLED_TYPE:
        kind = KIND_TIMEOUT
        fallback = command or att.get("hookName", "")
        summary = f"逾時（{att.get('timeoutMs')} 毫秒）"
    else:
        kind = KIND_ERROR
        fallback = att.get("hookName", "")
        summary = summarize_output(att.get("stderr", ""), att.get("stdout", ""))
    return {
        "kind": kind,
        "agent_file": agent_file,
        "hook_file": extract_hook_file(command) or fallback,
        "hook_name": att.get("hookName", ""),
        "hook_event": att.get("hookEvent", ""),
        "exit_code": att.get("exitCode"),
        "summary": summary,
        "uuid": entry.get("uuid", ""),
        "session_id": session_id,
        "ts": datetime.now().isoformat(timespec="seconds"),
    }


def append_records(path: Path, records: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _format_header(records: List[dict]) -> str:
    timeouts = sum(1 for rec in records if rec["kind"] == KIND_TIMEOUT)
    errors = len(records) - timeouts
    parts = []
    if errors:
        parts.append(
            f"{errors} 筆 hook 非阻擋錯誤"
            "（exit 非 0 非 2：runtime 只寫進 transcript、不送模型，工具照常執行，"
            "該 hook 這次沒有發揮作用）"
        )
    if timeouts:
        parts.append(f"{timeouts} 筆 hook 逾時（runtime 終止該 hook，輸出沒有送達）")
    return f"[{HOOK_NAME}] runtime 記錄到 {'、'.join(parts)}："


def _format_row(rec: dict) -> str:
    status = "" if rec["kind"] == KIND_TIMEOUT else f"，exit {rec['exit_code']}"
    row = f"- {rec['hook_file']}（{rec['hook_name']}{status}）：{rec['summary']}"
    if rec["agent_file"]:
        row += f"［代理人檔 {rec['agent_file']}］"
    return row


def format_reminder(records: List[dict]) -> str:
    lines = [_format_header(records)]
    lines.extend(_format_row(rec) for rec in records[:MAX_LISTED_ERRORS])
    remaining = len(records) - MAX_LISTED_ERRORS
    if remaining > 0:
        lines.append(f"- 另有 {remaining} 筆未列出")
    lines.append(
        "請告知用戶哪支 hook 失效；累計筆數可用 `ticket track hook-liveness <hook 路徑>` 查詢。"
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _read_payload() -> dict:
    raw = sys.stdin.read()
    if not raw.strip():
        return {}
    payload = json.loads(raw)
    return payload if isinstance(payload, dict) else {}


def relay(payload: dict) -> Optional[str]:
    """處理一次事件，回傳要送模型的提醒（無則 None）。"""
    transcript_path = payload.get("transcript_path") or ""
    session_id = _safe_session_id(str(payload.get("session_id") or ""))
    transcript = Path(transcript_path)
    if not transcript_path or not transcript.is_file():
        return None

    state_path = _state_dir() / f"{session_id}.json"
    offsets, last_scan, recent = _parse_state(load_state(state_path), str(transcript))
    found, last_scan = _read_sources(
        transcript, offsets, last_scan, not is_subagent_environment(payload)
    )
    seen = set(recent)
    fresh = [(e, agent) for e, agent in found if e.get("uuid") not in seen]

    # 先寫 state：state 無法保存時不送提醒，避免每個事件重複同一批錯誤
    recent = (recent + [e.get("uuid", "") for e, _ in fresh])[-RECENT_UUID_LIMIT:]
    save_state(
        state_path,
        {"offsets": offsets, "last_scan": last_scan, "recent_uuids": recent},
    )

    if not fresh:
        return None
    records = [_to_record(e, session_id, agent) for e, agent in fresh]
    try:
        append_records(_records_dir() / f"{session_id}.jsonl", records)
    except OSError as exc:
        _warn(f"紀錄寫入失敗（hook-liveness 將少計）: {exc}")
    return format_reminder(records)


def main() -> int:
    try:
        payload = _read_payload()
        event = str(payload.get("hook_event_name") or "UserPromptSubmit")
        reminder = relay(payload)
    except Exception as exc:  # noqa: BLE001
        # 先寫 stderr 摘要（runtime 寫進 transcript 供下次轉告），
        # 再交給 run_hook_safely 寫完整 traceback 到日誌檔並回傳 exit 1
        _warn(f"讀取 transcript 失敗，略過本次轉告: {type(exc).__name__}: {exc}")
        raise
    if reminder:
        emit_hook_output(event, reminder)
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, HOOK_NAME))
