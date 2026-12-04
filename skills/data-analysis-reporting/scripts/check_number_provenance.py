#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""數字出處檢查：敘述中的每個數字必須出現在工具輸出（JSON/CSV）中。

用法：
    check_number_provenance.py --narrative <敘述檔> --output <輸出檔> \
        [--output <另一份>] [--ignore <regex>]...

結束碼：0 全數比對成功；1 有未比對數字；2 輸入錯誤。
"""
import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterable, Sequence

EXIT_OK, EXIT_UNMATCHED, EXIT_INPUT_ERROR = 0, 1, 2

MULTIPLIERS = {
    "萬": Decimal(10**4),
    "億": Decimal(10**8),
    "K": Decimal(10**3),
    "M": Decimal(10**6),
    "B": Decimal(10**9),
}

# 不屬資料主張的片段：先遮蔽再抽取。順序有意義（完整日期先於西元年）。
EXCLUDE_PATTERNS = [
    r"\d{4}[-/]\d{1,2}[-/]\d{1,2}",
    r"\d{4}年\d{1,2}月\d{1,2}日",
    r"\b\d{1,2}:\d{2}(?::\d{2})?\b",
    r"(?:19|20)\d{2}年",
    r"\b[QH][1-4]\b",
    r"\bv\d+(?:\.\d+)+\b",
    r"^\s*\d+[.)]\s",
    r"(?<![A-Za-z0-9])[A-Za-z]+[-_]?\d+(?:[-_]\d+)*",  # 編號：P-007、SKU_123、A1
]

NUMBER_RE = re.compile(
    r"(?<![\w])(?P<open>\()?(?P<cur>NT\$|US\$|\$|¥|€)?(?P<sign>[-−])?"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<pct>%)?(?P<mult>萬|億|[KMB]\b)?(?P<close>\))?"
)


@dataclass(frozen=True)
class ParsedNumber:
    """敘述中的一個數字。value 為顯示值（12.3% 為 12.3），倍率另存。"""

    line: int
    raw: str
    value: Decimal
    decimals: int
    is_percent: bool = False
    multiplier: Decimal = Decimal(1)


def _mask(line: str, patterns: Iterable[str]) -> str:
    for pattern in patterns:
        line = re.sub(pattern, lambda m: " " * len(m.group()), line)
    return line


def _to_parsed(match: re.Match, line_no: int) -> ParsedNumber:
    digits = match.group("num").replace(",", "")
    value = Decimal(digits)
    accounting = bool(match.group("open") and match.group("close"))
    if match.group("sign") or accounting:
        value = -value
    return ParsedNumber(
        line=line_no,
        raw=match.group().strip(),
        value=value,
        decimals=len(digits.split(".")[1]) if "." in digits else 0,
        is_percent=bool(match.group("pct")),
        multiplier=MULTIPLIERS.get(match.group("mult"), Decimal(1)),
    )


def extract_numbers(text: str, ignore: Sequence[str] = ()) -> list[ParsedNumber]:
    """抽出敘述中的資料數字，已排除日期、時間、年份、季度、清單編號、版本號。"""
    patterns = [*EXCLUDE_PATTERNS, *ignore]
    found = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        masked = _mask(line, patterns)
        found.extend(_to_parsed(m, line_no) for m in NUMBER_RE.finditer(masked))
    return found


def _parse_decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text.strip().replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def flatten_json(node) -> list[Decimal]:
    """遞迴取所有數值葉節點，含可解析為數字的字串；布林不算數值。"""
    if isinstance(node, bool) or node is None:
        return []
    if isinstance(node, (int, float)):
        return [Decimal(str(node))]
    if isinstance(node, str):
        parsed = _parse_decimal(node)
        return [] if parsed is None else [parsed]
    children = node.values() if isinstance(node, dict) else node
    return [v for child in children for v in flatten_json(child)]


def _load_csv(path: Path) -> list[Decimal]:
    with path.open(newline="", encoding="utf-8") as handle:
        cells = (cell for row in csv.reader(handle) for cell in row)
        return [v for v in map(_parse_decimal, cells) if v is not None]


def load_output_values(paths: Sequence[Path]) -> list[Decimal]:
    """讀取工具輸出。格式無法解析時拋 ValueError。"""
    values: list[Decimal] = []
    for path in paths:
        suffix = path.suffix.lower()
        if suffix == ".json":
            values.extend(flatten_json(json.loads(path.read_text(encoding="utf-8"))))
        elif suffix == ".csv":
            values.extend(_load_csv(path))
        else:
            raise ValueError(f"不支援的輸出格式：{path}")
    return values


def numbers_match(claimed: ParsedNumber, actual: Decimal) -> bool:
    """敘述數字與工具輸出數值是否視為相符。

    判準：actual 換算到敘述顯示單位後，與 claimed.value 的差距不超過
    顯示精度的半個單位（含剛好半個，故同時接受四捨五入與銀行家捨入）。
    - 四捨五入：半個單位 = 10^(-decimals) / 2
    - 百分比：is_percent 時嘗試 actual（百分點）與 actual * 100（比例）
    - 倍率：換算為 actual * 尺度 / multiplier，精度跟著倍率走
    - 正負：claimed.value < 0 時比帶號值，否則只比絕對值（方向由文字表達）
    """
    half_unit = Decimal(1).scaleb(-claimed.decimals) / 2
    scales = (Decimal(1), Decimal(100)) if claimed.is_percent else (Decimal(1),)
    for scale in scales:
        shown = actual * scale / claimed.multiplier
        if claimed.value >= 0:
            shown = abs(shown)
        if abs(shown - claimed.value) <= half_unit:
            return True
    return False


def check(
    narrative_numbers: Sequence[ParsedNumber],
    output_values: Sequence[Decimal],
    matcher: Callable[[ParsedNumber, Decimal], bool] = numbers_match,
) -> list[ParsedNumber]:
    """回傳在 output_values 中找不到相符值的敘述數字。"""
    return [
        n for n in narrative_numbers
        if not any(matcher(n, actual) for actual in output_values)
    ]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="敘述數字出處檢查")
    parser.add_argument("--narrative", required=True, type=Path)
    parser.add_argument("--output", required=True, action="append", type=Path)
    parser.add_argument("--ignore", action="append", default=[])
    return parser


def _report(unmatched: Sequence[ParsedNumber], total: int) -> None:
    for n in unmatched:
        print(f"行 {n.line}：{n.raw}（解析值 {n.value}）")
    print(f"未比對 {len(unmatched)} 筆／共 {total} 筆")


def main(argv: Sequence[str] | None = None, matcher=numbers_match) -> int:
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exc:
        return EXIT_INPUT_ERROR if exc.code else EXIT_OK
    try:
        text = args.narrative.read_text(encoding="utf-8")
        output_values = load_output_values(args.output)
        numbers = extract_numbers(text, args.ignore)
    except (OSError, ValueError, re.error) as exc:
        # json.JSONDecodeError 為 ValueError 子類；一律走 stderr 並以 2 結束
        sys.stderr.write(f"輸入錯誤：{exc}\n")
        return EXIT_INPUT_ERROR
    unmatched = check(numbers, output_values, matcher)
    _report(unmatched, len(numbers))
    return EXIT_UNMATCHED if unmatched else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
