"""check_number_provenance 測試。比對相關測試一律注入 exact matcher。"""
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import check_number_provenance as cnp  # noqa: E402

SCRIPT = SCRIPT_DIR / "check_number_provenance.py"


def exact(claimed, actual):
    return claimed.value * claimed.multiplier == actual


def values(text, ignore=()):
    return [n.value for n in cnp.extract_numbers(text, ignore)]


class TestExtract:
    def test_integer_and_decimal(self):
        nums = cnp.extract_numbers("共 42 筆，平均 3.50")
        assert [n.value for n in nums] == [Decimal("42"), Decimal("3.50")]
        assert [n.decimals for n in nums] == [0, 2]

    def test_thousands(self):
        assert values("營收 1,234,567.89 元") == [Decimal("1234567.89")]

    def test_percent(self):
        n = cnp.extract_numbers("成長 12.3%")[0]
        assert n.value == Decimal("12.3") and n.is_percent and n.decimals == 1

    @pytest.mark.parametrize("text", ["-5", "−5", "(5)"])
    def test_negative_forms(self, text):
        assert values(f"變動 {text} 件") == [Decimal("-5")]

    def test_accounting_negative_with_thousands(self):
        assert values("虧損 (1,234)") == [Decimal("-1234")]

    @pytest.mark.parametrize("text", ["$100", "NT$100", "US$100", "¥100", "€100"])
    def test_currency_prefix(self, text):
        assert values(text) == [Decimal("100")]

    @pytest.mark.parametrize(
        "text,mult",
        [("5萬", 10**4), ("3億", 10**8), ("2K", 10**3), ("2M", 10**6), ("2B", 10**9)],
    )
    def test_multiplier(self, text, mult):
        n = cnp.extract_numbers(text)[0]
        assert n.multiplier == Decimal(mult)

    def test_line_number_and_raw(self):
        n = cnp.extract_numbers("第一行\n成長 7%")[0]
        assert n.line == 2 and n.raw == "7%"


class TestExclude:
    @pytest.mark.parametrize(
        "text",
        [
            "日期 2024-03-05",
            "日期 2024/03/05",
            "日期 2024年3月5日",
            "時間 09:30",
            "2024年 表現",
            "Q3 與 H1 回顧",
            "版本 v1.2.3 發布",
        ],
    )
    def test_not_extracted(self, text):
        assert cnp.extract_numbers(text) == []

    @pytest.mark.parametrize("text", ["P-007", "C-0001", "SKU_123", "A1"])
    def test_identifier_digits_not_extracted(self, text):
        assert cnp.extract_numbers(f"商品 {text} 表現") == []

    def test_identifier_does_not_swallow_neighbors(self):
        assert values("P-007 為 37.5%，P-002 為 8.1%") == [Decimal("37.5"), Decimal("8.1")]

    @pytest.mark.parametrize("text,expected", [("NT$1,234", "1234"), ("US$100", "100")])
    def test_currency_prefix_not_treated_as_identifier(self, text, expected):
        assert values(text) == [Decimal(expected)]

    def test_ordered_list_marker(self):
        assert values("1. 營收 100\n2. 成本 50") == [Decimal("100"), Decimal("50")]

    def test_ignore_regex(self):
        assert values("訂單 A-77 共 5 筆", ignore=[r"A-77"]) == [Decimal("5")]


class TestFlatten:
    def test_nested_json(self):
        data = {"a": 1, "b": [{"c": 2.5, "d": "3"}, "x"], "e": {"f": "1,000"}, "g": True}
        got = cnp.flatten_json(data)
        assert sorted(got) == [Decimal("1"), Decimal("2.5"), Decimal("3"), Decimal("1000")]

    def test_csv(self, tmp_path):
        p = tmp_path / "o.csv"
        p.write_text("name,qty,rate\nfoo,10,0.5\nbar,x,3\n", encoding="utf-8")
        assert sorted(cnp.load_output_values([p])) == [
            Decimal("0.5"), Decimal("3"), Decimal("10")]


class TestCheck:
    def test_all_matched(self):
        nums = cnp.extract_numbers("共 10 筆")
        assert cnp.check(nums, [Decimal("10")], exact) == []

    def test_unmatched_positive_control(self):
        nums = cnp.extract_numbers("共 10 筆，另有 99 筆")
        bad = cnp.check(nums, [Decimal("10")], exact)
        assert [n.value for n in bad] == [Decimal("99")]



def match(text, actual):
    return cnp.numbers_match(cnp.extract_numbers(text)[0], Decimal(actual))


@pytest.mark.parametrize(
    "text,actual,expected",
    [
        ("8.4", "8.4372", True),
        ("8.5", "8.4372", False),
        ("2.2", "2.25", True),
        ("2.3", "2.25", True),
        ("37.5%", "0.375", True),
        ("37.5%", "37.5", True),
        ("37.5%", "0.38", False),
        ("37.5", "0.375", False),  # E1 對照組：無 % 不套百分比尺度
        ("5.2萬", "52345", True),
        ("5.2萬", "53000", False),
        ("5%", "-0.05", True),
        ("-5", "5", False),
        ("(1,234)", "-1234", True),
    ],
)
def test_numbers_match_rules(text, actual, expected):
    assert match(text, actual) is expected


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
    )


def write_inputs(tmp_path, narrative):
    narr = tmp_path / "n.md"
    out = tmp_path / "o.json"
    narr.write_text(narrative, encoding="utf-8")
    out.write_text(json.dumps({"n": 10}), encoding="utf-8")
    return ["--narrative", str(narr), "--output", str(out)]


class TestCli:
    def test_exit_1_on_unmatched(self, tmp_path):
        args = write_inputs(tmp_path, "共 10 筆，另有 99 筆")
        assert cnp.main(args, matcher=exact) == 1

    def test_exit_0(self, tmp_path):
        args = write_inputs(tmp_path, "共 10 筆")
        assert cnp.main(args, matcher=exact) == 0

    def test_report_format(self, tmp_path, capsys):
        args = write_inputs(tmp_path, "共 10 筆，另有 99 筆")
        cnp.main(args, matcher=exact)
        out = capsys.readouterr().out
        assert out.strip().splitlines()[-1] == "未比對 1 筆／共 2 筆"
        assert "99" in out and "1" in out.splitlines()[0]

    def test_cli_e2e_exit_0_default_matcher(self, tmp_path):
        args = write_inputs(tmp_path, "共 10 筆")
        assert run(*args).returncode == 0

    def test_cli_e2e_exit_1_default_matcher(self, tmp_path):
        args = write_inputs(tmp_path, "共 10 筆，另有 99 筆")
        r = run(*args)
        assert r.returncode == 1 and "未比對 1 筆／共 2 筆" in r.stdout

    def test_cli_e2e_identifier_exit_0(self, tmp_path):
        narr = tmp_path / "n.md"
        out = tmp_path / "o.json"
        narr.write_text("報酬率最高的是 P-007，為 37.5%", encoding="utf-8")
        out.write_text(json.dumps({"roi": {"P-007": 0.3749}}), encoding="utf-8")
        assert run("--narrative", str(narr), "--output", str(out)).returncode == 0

    def test_exit_2_missing_file(self, tmp_path):
        r = run("--narrative", str(tmp_path / "no.md"),
                "--output", str(tmp_path / "no.json"))
        assert r.returncode == 2 and r.stderr

    def test_exit_2_bad_json(self, tmp_path):
        narr = tmp_path / "n.md"
        out = tmp_path / "o.json"
        narr.write_text("1", encoding="utf-8")
        out.write_text("{bad", encoding="utf-8")
        r = run("--narrative", str(narr), "--output", str(out))
        assert r.returncode == 2

    def test_exit_2_bad_args(self):
        assert run().returncode == 2
