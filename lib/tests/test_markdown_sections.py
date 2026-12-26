"""`.claude/lib/markdown_sections.py`：fence 判定與 H2 章節擷取。"""

import sys
from pathlib import Path

_claude_dir = Path(__file__).resolve().parents[2]
if str(_claude_dir) not in sys.path:
    sys.path.insert(0, str(_claude_dir))

from lib.markdown_sections import extract_h2_section, fenced_line_flags, mask_fenced_lines


def test_fenced_h2_does_not_end_section():
    text = "## Solution\n```md\n## 範例\n```\n尾段\n## Next\nx\n"
    section = extract_h2_section(text, "Solution")
    assert "## 範例" in section and "尾段" in section
    assert "## Next" not in section


def test_returns_original_text_not_masked_copy():
    assert "## 範例" in extract_h2_section("## S\n~~~\n## 範例\n~~~\n", "S")


def test_missing_section_returns_none():
    assert extract_h2_section("## Other\nx\n", "Solution") is None
    assert extract_h2_section("", "Solution") is None


def test_empty_section_returns_empty_string():
    assert extract_h2_section("## Solution", "Solution") == ""
    assert extract_h2_section("## Solution\n## Next\n", "Solution") == ""


def test_heading_must_end_after_name():
    assert extract_h2_section("## Solution 草案\nx\n", "Solution") is None
    assert extract_h2_section("## Solutions\nx\n", "Solution") is None
    assert extract_h2_section("### Solution\nx\n", "Solution") is None
    assert extract_h2_section("## Solution  \r\nx\n", "Solution").strip() == "x"


def test_heading_only_inside_fence_is_not_a_section():
    assert extract_h2_section("```\n## Solution\nx\n```\n", "Solution") is None


def test_single_unclosed_fence_is_not_a_fence():
    text = "## Solution\n```\n前\n## Next\n後\n"
    assert extract_h2_section(text, "Solution") == "```\n前\n"


def test_two_unclosed_openers_pair_up():
    text = "## Solution\n```\n## A\n```\n尾\n"
    assert extract_h2_section(text, "Solution").endswith("尾\n")


def test_frontmatter_fence_does_not_pair_with_body_fence():
    text = "---\nid: t\nhow: |\n  ```\n---\n\n## Solution\n內容\n```\ncode\n```\n"
    assert "內容" in extract_h2_section(text, "Solution")


def test_mask_keeps_length_and_flags_match():
    text = "a\n```\nbb\n```\nc"
    assert len(mask_fenced_lines(text)) == len(text)
    assert fenced_line_flags(text.split("\n")) == [False, True, True, True, False]
