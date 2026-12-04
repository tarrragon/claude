"""場景 #17 錯誤經驗改進提醒的選項文字。

機械式改寫票（只改出處、版本、欄位）歸屬正確仍會觸發場景 #17；提醒須提供
「無教訓、不建票」的選項，且「建立改進 Ticket」不得無條件標 Recommended。
"""

from lib.hook_messages import AskUserQuestionMessages

REMINDER = AskUserQuestionMessages.ERROR_PATTERN_REMINDER.format(
    file_list="  - .claude/error-patterns/process-compliance/PC-001-x.md"
)


def _option_line(prefix: str) -> str:
    for line in REMINDER.splitlines():
        if line.startswith(prefix):
            return line
    raise AssertionError(f"提醒缺少選項 {prefix!r}")


def test_create_ticket_option_not_unconditionally_recommended():
    assert "Recommended" not in _option_line("1. ")


def test_mechanical_rewrite_option_present():
    mechanical = [line for line in REMINDER.splitlines() if "機械式改寫" in line]
    assert mechanical, "提醒缺少機械式改寫、不建票的選項"


def test_no_recommended_marker_anywhere():
    # 選項依本票內容由 PM 判斷，提醒本身不預設推薦
    assert "Recommended" not in REMINDER
