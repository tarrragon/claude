"""認得 code fence 的 Markdown 章節定位（結案檢查與 ticket CLI 共用）。

只用標準函式庫：hook 的執行環境沒有 ticket 套件的相依（例如 filelock）。
ticket 套件的 `section_locator` 以檔案路徑載入本檔，避免與該套件的 `lib` 同名碰撞。
"""

from __future__ import annotations

import re
from typing import Optional

# Code fence 開頭行：行首最多 3 個空白，接 3 個以上 ` 或 ~（CommonMark fenced code block）
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")

_H2_LINE = re.compile(r"^## ", re.MULTILINE)

# 票檔開頭的 YAML frontmatter：首行 `---`、次行為 `key:`，到下一個 `---` 行為止
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(?=\w+:).*?^---[ \t]*\r?$", re.MULTILINE | re.DOTALL)


def _find_fence_close(lines: list[str], open_index: int, marker: str) -> Optional[int]:
    """從 open_index 之後找關閉行：同字元、長度不短於開頭、該行只有 fence 字元。"""
    close = re.compile(rf"^ {{0,3}}{re.escape(marker[0])}{{{len(marker)},}}\s*$")
    for index in range(open_index + 1, len(lines)):
        if close.match(lines[index]):
            return index
    return None


def fenced_line_flags(lines: list[str]) -> list[bool]:
    """標記每一行是否位於 code fence 內（含開頭與關閉行）。

    章節定位與 append-log 的 H2 降級共用本判定：fence 內的 `## ` 是範例文字，
    不是章節標題。未關閉的 fence 不視為 fence——若照 CommonMark 延伸到文件結尾，
    一個遺漏的關閉行會讓其後所有章節消失，定位失敗的代價高於維持既有行為。
    """
    flags = [False] * len(lines)
    index = 0
    while index < len(lines):
        opening = _FENCE_OPEN.match(lines[index])
        if not opening:
            index += 1
            continue
        marker = opening.group(1)
        # backtick fence 的 info string 不可含 backtick，否則該行是行內程式碼而非 fence
        if marker[0] == "`" and "`" in lines[index][opening.end():]:
            index += 1
            continue
        close_index = _find_fence_close(lines, index, marker)
        if close_index is None:
            index += 1
            continue
        for fenced in range(index, close_index + 1):
            flags[fenced] = True
        index = close_index + 1
    return flags


def mask_fenced_lines(text: str) -> str:
    """把 fence 內各行換成等長空白，保留換行；回傳字串與原文索引一一對應。"""
    lines = text.split("\n")
    flags = fenced_line_flags(lines)
    return "\n".join(" " * len(line) if fenced else line for line, fenced in zip(lines, flags))


def extract_h2_section(text: str, name: str) -> Optional[str]:
    """回傳 `## <name>` 章節的原文內容（至下一個 H2 或結尾）；無此章節回傳 None。

    標題行只認 `## <name>` 後接空白或行尾。fence 內的 `## ` 既不是標題也不是邊界。
    frontmatter 不參與 fence 配對：YAML 多行值裡的 fence 字元會與內文的 fence
    配成一對，把中間的章節標題遮掉。
    """
    if not text:
        return None
    frontmatter = _FRONTMATTER.match(text)
    body = text[frontmatter.end():] if frontmatter else text
    masked = mask_fenced_lines(body)
    heading = re.search(rf"^## {re.escape(name)}[^\S\n]*$", masked, re.MULTILINE)
    if not heading:
        return None
    start = heading.end() + 1
    boundary = _H2_LINE.search(masked, start)
    return body[start:boundary.start() if boundary else len(body)]
