"""Solution 章節 `key: value` 欄位行的定位與取值（單一定義）。

acceptance-gate 的 multi_view checker、`ticket complete` 的執行期警告與
`ticket track fix-multi-view-status` 共用本檔，避免讀取端與寫入端各自定位到
不同行。

只用標準函式庫：hook 的執行環境沒有 ticket 套件的相依；ticket 套件以檔案路徑
載入本檔（其套件名稱同為 `lib`）。合法值域不在本檔。
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import List, Optional, Tuple

_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


def _load_markdown_sections():
    """依檔案路徑載入同目錄的 markdown_sections.py。"""
    path = Path(__file__).resolve().with_name("markdown_sections.py")
    spec = importlib.util.spec_from_file_location("_markdown_sections_for_fields", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_mask_fenced_lines = _load_markdown_sections().mask_fenced_lines


def _mask_hidden(section: str) -> str:
    """HTML 註解與 code fence 內容換成等長空白，索引與原文一一對應。"""
    uncommented = _HTML_COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), section)
    return _mask_fenced_lines(uncommented)


def iter_field_lines(section: str, key: str = "multi_view_status") -> List[re.Match]:
    """依出現順序回傳全部欄位行。

    欄位行可帶 `-`／`*` 清單符號，冒號接受半形與全形，不分大小寫。
    group(1) 是縮排加清單符號，group(2) 是值；索引對應原文。
    冒號後為空時向下取值（巢狀 YAML 得到「子鍵: 值」），但不越過下一個同名
    欄位行，也不越過被遮罩的內容。
    """
    escaped = re.escape(key)
    pattern = re.compile(
        rf"^([^\S\n]*(?:[-*][^\S\n]+)?){escaped}[^\S\n]*[:：]"
        rf"\s*(?=\S)(?!(?:[-*][^\S\n]+)?{escaped}[^\S\n]*[:：])(.+?)[^\S\n]*$",
        re.MULTILINE | re.IGNORECASE,
    )
    masked = _mask_hidden(section)
    return [
        hit for hit in pattern.finditer(masked)
        if section[hit.start():hit.start(2)] == masked[hit.start():hit.start(2)]
    ]


def effective_field(section: str, key: str) -> Tuple[Optional[str], Optional[re.Match]]:
    """回傳生效值（最後一行，小寫、去引號）與其 Match；無欄位行回傳 (None, None)。"""
    hits = iter_field_lines(section, key)
    if not hits:
        return None, None
    value = hits[-1].group(2).strip().strip("\"'`").lower()
    if value in ("n/a", "na"):
        value = "n_a"
    return value, hits[-1]
