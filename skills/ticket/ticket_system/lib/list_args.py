"""可重複給且可逗號分隔的 CLI 參數展開。"""

from typing import Any


def expand_list_arg(raw: Any) -> list[str]:
    """展開可重複且可逗號分隔的 CLI 參數：去空白、去空項、保序去重。

    接受 None、單一字串（舊寫法）或 append 產生的字串清單。
    """
    if not raw:
        return []
    chunks = [raw] if isinstance(raw, str) else list(raw)
    result: list[str] = []
    for chunk in chunks:
        for item in chunk.split(","):
            item = item.strip()
            if item and item not in result:
                result.append(item)
    return result


def pipe_separated_items(raw: Any) -> list[str]:
    """展開後仍含直線（U+007C）的項目；路徑清單只接受逗號分隔。"""
    return [item for item in expand_list_arg(raw) if "|" in item]


def pipe_separator_hint(raw: Any, command: str, trailing_args: str = "") -> str:
    """直線分隔的修正提示：列出違規項目與改用逗號的完整命令。

    command 以接收清單的旗標結尾；trailing_args 是呼叫時給的其他參數，原樣接在
    清單之後。切分後沒有任何路徑時不給命令（空清單照做會清空 where.files）。
    """
    bad_items = "、".join(pipe_separated_items(raw))
    head = f"路徑以逗號分隔，不接受直線：{bad_items}。"
    full_list = ",".join(
        expand_list_arg([item.replace("|", ",") for item in expand_list_arg(raw)])
    )
    if not full_list:
        list_flag = command.split()[-1]
        return f'{head}切分後沒有任何路徑，請以 {list_flag} "<以逗號分隔的清單>" 指定路徑'
    return f'{head}請改用：{command} "{full_list}"{trailing_args}'
