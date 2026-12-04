"""掃描計數 helper：零命中與沒掃到以不同結束碼區分（IMP-GPD-023）。

用法：python scan_count.py PATTERN FILE [FILE ...]

結束碼：
  0  全部檔案讀到；stdout 印命中行數（可為 0）
  2  參數錯誤（argparse）
  3  任一檔不存在或讀不到；stderr 逐行列出該檔，stdout 不印計數
"""

import argparse
import re
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

EXIT_OK = 0
EXIT_NOT_SCANNED = 3


def count_hits(pattern: str, files: Sequence[str]) -> Tuple[int, List[str]]:
    """回傳（命中行數, 沒掃到的檔案清單）。regex 樣式，逐行比對。"""
    regex = re.compile(pattern)
    hits = 0
    not_scanned: List[str] = []
    for name in files:
        try:
            text = Path(name).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            not_scanned.append(f"{name}: {exc.strerror or exc}")
            continue
        hits += sum(1 for line in text.splitlines() if regex.search(line))
    return hits, not_scanned


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="掃描計數（零命中與沒掃到分開）")
    parser.add_argument("pattern")
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)

    hits, not_scanned = count_hits(args.pattern, args.files)
    if not_scanned:
        for entry in not_scanned:
            sys.stderr.write(f"scan_count: 未掃描 {entry}\n")
        return EXIT_NOT_SCANNED
    print(hits)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
