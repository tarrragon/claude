"""signals.py 的 ticket ID 提取改用 ticket_id_pattern 常數（3.9.0-W1-001.2.7）。

兩類測試：
- 行為對照：AnaClaimStrategy._extract_ticket_id 對固定輸入的輸出（改前改後須相同）。
- 結構守衛：_extract_ticket_id 不再自帶 wave 解析 regex（改前為紅）。
"""

import inspect
import sys
from pathlib import Path

import pytest

_CLAUDE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_CLAUDE))
sys.path.insert(0, str(_CLAUDE / "skills" / "wrap-decision" / "hooks"))

from tripwire import signals  # noqa: E402


@pytest.fixture
def strategy():
    return signals.AnaClaimStrategy()


@pytest.mark.parametrize(
    "cmd, expected",
    [
        ("ticket track claim 3.9.0-W1-001.2.7", "3.9.0-W1-001"),
        ("ticket track claim W1-001", "W1-001"),
        ("ticket track claim 3.9.0-W1-001 --as x", "3.9.0-W1-001"),
        ("echo 3.9.0-W1-001x", None),
        ("ticket track claim W12-34 and 1.0.0-W2-5", "1.0.0-W2-5"),
        ("no id here", None),
    ],
)
def test_extract_ticket_id_behavior(strategy, cmd, expected):
    assert strategy._extract_ticket_id(cmd) == expected


def test_extract_ticket_id_uses_ssot_not_inline_regex():
    src = inspect.getsource(signals.AnaClaimStrategy._extract_ticket_id)
    assert "re.search" not in src
    assert "W\\d" not in src
