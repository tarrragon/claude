#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Merge Gate Paused Reminder Hook - SessionStart

main 定期全套件紅燈時會暫停受影響套件的合併，通知只寫日誌與脫離 session 的子程序輸出。
本 hook 在 session 啟動時讀狀態檔，列出暫停中的套件。沒有暫停時不輸出。

Hook 類型：SessionStart
退出碼：永遠 0（只提醒）
"""

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lib.hook_base import get_shared_state_root
from lib.hook_io import emit_model_reminder
from lib.hook_logging import run_hook_safely, setup_hook_logging

HOOK_NAME = "merge-gate-paused-reminder"
STATE_FILE = Path(".claude") / "logs" / "merge-gate-periodic.json"
HEADER = "[定期全套件] 下列套件暫停合併中，觸及它們的合併一律實跑且紅燈不放行："
FOOTER = (
    "處置：修正或 revert 合入 main 後會自動重跑；沒有定位時先建票，再執行 "
    "uv run --project .claude/skills/worktree python .claude/skills/worktree/scripts/merge_gate.py "
    "periodic-run --repo {root}"
)


def read_blocked(path: Path) -> dict:
    """狀態檔的 blocked；檔案不存在或沒有該欄位時回空 dict，格式不符時拋 ValueError。"""
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    blocked = state.get("blocked", {}) if isinstance(state, dict) else None
    if not isinstance(blocked, dict):
        raise ValueError("blocked 不是物件")
    return blocked


def _paused_days(since, now: datetime) -> str:
    try:
        return f"已 {(now - datetime.strptime(since, '%Y-%m-%dT%H:%M:%S')).days} 天（自 {since}）"
    except (TypeError, ValueError):
        return "天數不明"


def suite_line(suite: str, info, now: datetime) -> str:
    if not isinstance(info, dict):
        return f"- {suite}｜紀錄格式不符"
    parts = [f"- {suite}", _paused_days(info.get("since"), now),
             f"定位 {str(info.get('culprit') or '')[:12] or '未定位'}", f"票 {info.get('ticket') or '未建票'}"]
    if info.get("reason"):
        parts.append(str(info["reason"]))
    return "｜".join(parts)


def main() -> int:
    logger = setup_hook_logging(HOOK_NAME)
    root = get_shared_state_root()
    path = root / STATE_FILE
    try:
        blocked = read_blocked(path)
    except (OSError, ValueError) as exc:
        logger.warning("讀不到狀態檔 %s：%s", path, exc)
        text = f"[定期全套件] 讀不到定期全套件狀態檔 {path}：{exc}"
    else:
        if not blocked:
            logger.info("沒有暫停中的套件：%s", path)
            return 0
        logger.info("暫停中的套件：%s", sorted(blocked))
        now = datetime.now()
        text = "\n".join([HEADER, *(suite_line(s, blocked[s], now) for s in sorted(blocked)), FOOTER.format(root=root)])
    sys.stderr.write(text + "\n")
    emit_model_reminder("SessionStart", text)
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, HOOK_NAME))
