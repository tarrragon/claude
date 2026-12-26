"""守衛擋下 PreToolUse 操作時附加的同一則提醒。

共用讀取函式以 note_event() 記下事件，共用輸出層以 take_hint() 取提醒。
`reason`（deny JSON 的理由）與 `stderr` 兩個管道分開記：同時有 deny JSON 與
結束碼 2 時模型只看得到 JSON 的理由，共用一個旗標會讓提醒只留在看不到的一邊。

本模組的任何失敗都不得改變守衛的判定。
"""

DENIAL_HINT = (
    "這個操作被擋下。先讀訊息寫的依據與替代做法；不要換工具或換寫法完成同一件事。"
    "判斷是誤擋時，先重現，再以 /wrap-decision 比較修法。"
)

# 分派器內的各支 hook 已自行附過，且分派器無法分辨結束碼 2 是判定還是故障
DISPATCHER_HOOK_NAME = "hook-dispatcher"

_PRE_TOOL_USE = "PreToolUse"

_noted = {"event": None, "tool_use_id": None}
_sent_channels = set()


def _report(where: str, exc: Exception) -> None:
    """寫 stderr 與 hook 日誌；回報本身失敗時放棄，判定優先。"""
    try:
        from lib.hook_logging import setup_hook_logging

        setup_hook_logging("denial-hint").critical(
            "%s 失敗: %s: %s", where, type(exc).__name__, exc)
    except Exception:
        # 日誌與 stderr 皆不可用，沒有其他回報管道
        pass


def note_event(payload) -> None:
    """記下事件名稱；tool_use_id 改變或不存在時清掉「已送過」的紀錄。"""
    try:
        data = payload if isinstance(payload, dict) else {}
        tool_use_id = data.get("tool_use_id")
        if tool_use_id is None or tool_use_id != _noted["tool_use_id"]:
            _sent_channels.clear()
        _noted["event"] = data.get("hook_event_name")
        _noted["tool_use_id"] = tool_use_id
    except Exception as exc:
        _report("note_event", exc)


def take_hint(channel: str) -> str:
    """事件為 PreToolUse 且該管道尚未送過時回傳 DENIAL_HINT，否則回空字串。"""
    try:
        if _noted["event"] != _PRE_TOOL_USE or channel in _sent_channels:
            return ""
        _sent_channels.add(channel)
        return DENIAL_HINT
    except Exception as exc:
        _report("take_hint", exc)
        return ""
