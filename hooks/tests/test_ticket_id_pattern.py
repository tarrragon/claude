"""Ticket ID pattern SSOT util 測試（收斂 hooks 全域約 10 份 TICKET_ID_PATTERN
定義後的行為快照）。

驗證：
- 各具名變體的比對行為與原各 hook 定義點逐一對齊（byte-exact 正則字面）
- extract_ticket_id_anchored 的標籤錨定優先語意（多票號同行殘留缺口修正）
"""

import sys
from pathlib import Path

_hooks_dir = Path(__file__).resolve().parent.parent  # .claude/hooks
if str(_hooks_dir) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent.parent))
sys.path.insert(0, str(_hooks_dir))

from lib.ticket_id_pattern import (  # noqa: E402
    SEARCH_NO_SUFFIX_RE,
    SEARCH_SINGLE_SUFFIX_RE,
    SEARCH_WITH_SUFFIX_RE,
    SEARCH_WITH_SUFFIX_AND_SLUG_RE,
    SEARCH_BOUNDED_RE,
    MATCH_GROUPED_STR,
    FULL_ANCHORED_RE,
    BARE_START_BOUNDED_RE,
    BARE_BOTH_BOUNDED_RE,
    extract_ticket_id_anchored,
    SEARCH_LOOKBEHIND_RE,
    SEARCH_LOOKAROUND_RE,
    FEAT_BRANCH_ANCHORED_RE,
    SHORT_ID_ANCHORED_RE,
    WAVE_ONLY_BOUNDED_RE,
    PREFIX_WAVE_TAIL_RE,
    PREFIX_WAVE_SPLIT_RE,
    LOOSE_SEQ_VERSIONED_RE,
    LOOSE_SEQ_BARE_RE,
    FILENAME_PREFIX_RE,
    WHEN_TICKET_REF_RE,
    SCHEMA_LOOSE_PREFIX_STR,
    RESIDUE_BOUNDED_RE,
    BARE_SUFFIX_RE,
    COORDINATOR_ID_ANCHORED_RE,
    SHORT_ID_TAIL_CAPTURE_RE,
    FEAT_BRANCH_PREFIX_RE,
    VERSION_PREFIX_RE,
    WAVE_INFIX_RE,
)

import re


# --- 各變體字面與原定義點逐一對齊（byte-exact，防後續誤改分歧） ---


def test_search_no_suffix_matches_original_literal():
    assert SEARCH_NO_SUFFIX_RE.pattern == r"\d+\.\d+\.\d+-W\d+-\d+"


def test_search_single_suffix_matches_original_literal():
    assert SEARCH_SINGLE_SUFFIX_RE.pattern == r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)?"


def test_search_with_suffix_matches_original_literal():
    assert SEARCH_WITH_SUFFIX_RE.pattern == r"(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)"


def test_search_with_suffix_and_slug_matches_original_literal():
    assert SEARCH_WITH_SUFFIX_AND_SLUG_RE.pattern == (
        r"\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*(?:-[a-z0-9][a-z0-9-]{0,59})?"
    )


def test_search_bounded_matches_original_literal():
    assert SEARCH_BOUNDED_RE.pattern == r"\b\d+\.\d+\.\d+-W\d+-\d+\b"


def test_match_grouped_str_matches_original_literal():
    assert MATCH_GROUPED_STR == r"(\d+\.\d+\.\d+)-W(\d+)-(\d+(?:\.\d+)*)"


def test_full_anchored_matches_original_literal():
    assert FULL_ANCHORED_RE.pattern == (
        r"^(\d+\.\d+\.\d+)-W(\d+)-(\d+(?:\.\d+)*)(-[a-z0-9][a-z0-9-]{0,59})?$"
    )


def test_bare_start_bounded_matches_original_literal():
    assert BARE_START_BOUNDED_RE.pattern == r"\bW\d+-\d+"


def test_bare_both_bounded_matches_original_literal():
    assert BARE_BOTH_BOUNDED_RE.pattern == r"\bW\d+-\d+\b"


# --- 各變體行為快照（來自原 hook 的實際用法） ---


def test_search_no_suffix_findall_multiple():
    assert SEARCH_NO_SUFFIX_RE.findall(
        "0.2.1-W3-100 and 0.2.1-W3-200"
    ) == ["0.2.1-W3-100", "0.2.1-W3-200"]


def test_search_single_suffix_no_multi_level():
    """單層可選後綴不吃多層（僅取第一層 `.5`，不含 `.2`）。"""
    m = SEARCH_SINGLE_SUFFIX_RE.search("0.2.1-W3-100.5.2")
    assert m.group(0) == "0.2.1-W3-100.5"


def test_search_with_suffix_multi_level_capture():
    m = SEARCH_WITH_SUFFIX_RE.search("0.18.0-W10-017.9.1 執行清理")
    assert m.group(1) == "0.18.0-W10-017.9.1"


def test_match_grouped_str_three_groups():
    m = re.match(MATCH_GROUPED_STR, "0.2.1-W3-100.5")
    assert m.groups() == ("0.2.1", "3", "100.5")


def test_full_anchored_rejects_trailing_garbage():
    """全字串錨定：結尾多餘字元應拒絕（不同於 MATCH_GROUPED_STR 的前綴 match）。"""
    assert FULL_ANCHORED_RE.match("0.2.1-W3-100 trailing") is None
    assert FULL_ANCHORED_RE.match("0.2.1-W3-100") is not None


def test_full_anchored_accepts_optional_slug():
    assert FULL_ANCHORED_RE.match("0.2.1-W3-100-fix-typo") is not None


def test_bare_start_bounded_no_trailing_boundary_required():
    """起始邊界版本：緊接非邊界字元（如 `-extra`）後仍可命中前段。"""
    m = BARE_START_BOUNDED_RE.search("W3-100-extra")
    assert m.group(0) == "W3-100"


def test_bare_both_bounded_rejects_substring():
    assert BARE_BOTH_BOUNDED_RE.search("XW3-100") is None


# --- extract_ticket_id_anchored：標籤錨定優先語意 ---


def test_anchored_label_colon_form():
    assert extract_ticket_id_anchored("Ticket: 1.0.0-W2-001") == "1.0.0-W2-001"


def test_anchored_label_bracket_form():
    assert extract_ticket_id_anchored("[Ticket] 1.5.0-W5-005.2") == "1.5.0-W5-005.2"


def test_anchored_label_hash_dash_form():
    assert (
        extract_ticket_id_anchored("#Ticket-0.18.0-W10-017.9.1 執行清理")
        == "0.18.0-W10-017.9.1"
    )


def test_anchored_no_label_falls_back_to_first_match():
    """無標籤時退回純位置優先（既有行為，不可被本次改動破壞）。"""
    assert extract_ticket_id_anchored("0.2.1-W3-100 依規格實作") == "0.2.1-W3-100"


def test_anchored_no_id_returns_none():
    assert extract_ticket_id_anchored("探索 src/ 目錄結構並回報") is None


def test_anchored_prefers_labeled_over_earlier_positional_decoy():
    """多票號同行殘留缺口修正核心場景：背景票在前（無標籤）、目標票在後
    （有『Ticket:』標籤）時，優先回傳標籤命中的目標票，而非位置在前的
    背景票。"""
    line = "承接 0.2.1-W3-100 的結論，目標票 Ticket: 0.2.1-W3-547"
    assert extract_ticket_id_anchored(line) == "0.2.1-W3-547"


def test_anchored_multiple_unlabeled_ids_uses_first_positional():
    """多票號同行但皆無標籤時，維持原始純位置優先（第一個命中）。"""
    line = "0.2.1-W3-100 與 0.2.1-W3-200 兩票相關"
    assert extract_ticket_id_anchored(line) == "0.2.1-W3-100"


# --- 464.2：唯讀派發首行 Dispatch-Mode 宣告時改讀第二行 ---


def test_prompt_ticket_line_readonly_reads_second_line():
    from lib.ticket_id_pattern import prompt_ticket_line

    assert (
        prompt_ticket_line("Dispatch-Mode: readonly\nTicket: 1.2.3-W4-5\nx")
        == "Ticket: 1.2.3-W4-5"
    )


def test_prompt_ticket_line_normal_reads_first_line():
    from lib.ticket_id_pattern import prompt_ticket_line

    assert (
        prompt_ticket_line("Ticket: 1.2.3-W4-5\nDispatch-Mode: readonly")
        == "Ticket: 1.2.3-W4-5"
    )


def test_prompt_ticket_line_readonly_without_second_line():
    from lib.ticket_id_pattern import prompt_ticket_line

    assert prompt_ticket_line("Dispatch-Mode: readonly") == ""
    assert prompt_ticket_line("") == ""


# ---- B0 新增常數：每個常數一個該命中、一個不該命中（E2） ----

def test_search_lookbehind():
    assert SEARCH_LOOKBEHIND_RE.search("see 1.2.3-W4-5.6 x").group(1) == "1.2.3-W4-5.6"
    assert SEARCH_LOOKBEHIND_RE.search("see W4-5 x").group(1) == "W4-5"
    assert SEARCH_LOOKBEHIND_RE.search("x-1.2.3-W4-5") is None


def test_search_lookaround():
    assert SEARCH_LOOKAROUND_RE.search("a 1.2.3-W4-5.1 b").group(1) == "1.2.3-W4-5.1"
    assert SEARCH_LOOKAROUND_RE.search("a1.2.3-W4-5") is None


def test_feat_branch_anchored():
    assert FEAT_BRANCH_ANCHORED_RE.match("feat/1.2.3-W4-5.1").group(1) == "1.2.3-W4-5.1"
    assert FEAT_BRANCH_ANCHORED_RE.match("fix/1.2.3-W4-5") is None


def test_short_id_anchored():
    assert SHORT_ID_ANCHORED_RE.match("W4-5.1")
    assert SHORT_ID_ANCHORED_RE.match("1.2.3-W4-5") is None


def test_wave_only_bounded():
    assert WAVE_ONLY_BOUNDED_RE.search("in W12 now")
    assert WAVE_ONLY_BOUNDED_RE.search("AW12 x") is None


def test_prefix_wave_tail():
    assert PREFIX_WAVE_TAIL_RE.match("1.2.3-W4-").group(1) == "1.2.3"
    assert PREFIX_WAVE_TAIL_RE.match("1.2.3-W4-5") is None


def test_prefix_wave_split():
    assert PREFIX_WAVE_SPLIT_RE.match("1.2.3-W4-5.1").groups() == ("1.2.3", "W4-")
    assert PREFIX_WAVE_SPLIT_RE.match("W4-x") is None


def test_loose_seq():
    assert LOOSE_SEQ_VERSIONED_RE.search("1.2.3-W4-abc").groups() == ("1.2.3", "W4-abc")
    assert LOOSE_SEQ_VERSIONED_RE.search("W4-abc") is None
    assert LOOSE_SEQ_BARE_RE.search("x W4-5.1 y").group(1) == "W4-5.1"
    assert LOOSE_SEQ_BARE_RE.search("W4") is None


def test_filename_prefix():
    assert FILENAME_PREFIX_RE.match("1.2.3-W4-foo.md")
    assert FILENAME_PREFIX_RE.match("foo.md") is None


def test_when_ticket_ref():
    assert WHEN_TICKET_REF_RE.search("after W4-5.1").group(0) == "W4-5.1"
    assert WHEN_TICKET_REF_RE.search("after W4") is None


def test_schema_loose_prefix_str():
    assert re.match(SCHEMA_LOOSE_PREFIX_STR, "a.b-W4-5.1")
    assert re.match(SCHEMA_LOOSE_PREFIX_STR, "W4-5") is None


def test_full_anchored_equals_legacy_public_string():
    assert FULL_ANCHORED_RE.pattern == (
        r"^(\d+\.\d+\.\d+)-W(\d+)-(\d+(?:\.\d+)*)(-[a-z0-9][a-z0-9-]{0,59})?$"
    )


# --- 001.2.8：以原 regex 字面為規格的等價對照（同語料 span/groups 相同，含正反對照）---

_CORPUS = [
    "3.9.0-W1-001", "3.9.0-W1-001.2.8", "v3.9.0-W1-001.2", "x3.9.0-W1-001", "3.9.0-W1-001x",
    "xW1-001", "W1-1.2.3", "W1-1", "W1", "W1-", "a 3.9.0-W12-34.5 b", "feat/3.9.0-W1-001",
    "feat/3.9.0-W1-001.2", "feat/v1-W1-1", "xfeat/3.9.0-W1-1", "3.9.0-W", "1.2-W3-4",
    "foo-W7-bar", "-W9-", "W1-001.2 rest", "W1-001.2.", "", "feat/1.2-W3-4",
]


def _same(new, legacy, method):
    for text in _CORPUS:
        a = getattr(new, method)(text)
        b = getattr(legacy, method)(text)
        assert (a is None) == (b is None), (new.pattern, text)
        if a is not None:
            assert a.span() == b.span() and a.groups() == b.groups(), (new.pattern, text)


def test_residue_bounded_equivalent():
    legacy = re.compile(r"\b(\d+\.\d+\.\d+)-W\d+-\d+(?:\.\d+)*\b")
    _same(RESIDUE_BOUNDED_RE, legacy, "search")
    assert RESIDUE_BOUNDED_RE.search("3.9.0-W1-001.2.8").group(1) == "3.9.0"
    assert RESIDUE_BOUNDED_RE.search("x3.9.0-W1-001") is None


def test_bare_suffix_equivalent():
    legacy = re.compile(r"W\d+-\d+(?:\.\d+)*")
    _same(BARE_SUFFIX_RE, legacy, "search")
    assert BARE_SUFFIX_RE.search("xW1-001").group(0) == "W1-001"
    assert BARE_SUFFIX_RE.search("W1-1.2.3").group(0) == "W1-1.2.3"
    assert BARE_SUFFIX_RE.search("W1") is None


def test_coordinator_id_anchored_equivalent():
    legacy = re.compile(r"^v?(\d+\.\d+\.\d+)-(W\d+)-\d+(?:\.\d+)*$")
    _same(COORDINATOR_ID_ANCHORED_RE, legacy, "search")
    _same(COORDINATOR_ID_ANCHORED_RE, legacy, "match")
    assert COORDINATOR_ID_ANCHORED_RE.match("v3.9.0-W1-001.2").groups() == ("3.9.0", "W1")
    assert COORDINATOR_ID_ANCHORED_RE.match("3.9.0-W1-001x") is None


def test_short_id_tail_capture_equivalent():
    legacy = re.compile(r"^(W\d+-\d+(?:\.\d+)*)(.*)$")
    _same(SHORT_ID_TAIL_CAPTURE_RE, legacy, "match")
    assert SHORT_ID_TAIL_CAPTURE_RE.match("W1-001.2 rest").groups() == ("W1-001.2", " rest")
    assert SHORT_ID_TAIL_CAPTURE_RE.match("xW1-001") is None


def test_feat_branch_prefix_equivalent():
    legacy = re.compile(r"feat/(?P<id>[0-9.]+-W\d+-\d+)")
    _same(FEAT_BRANCH_PREFIX_RE, legacy, "match")
    assert FEAT_BRANCH_PREFIX_RE.match("feat/3.9.0-W1-001.2").group("id") == "3.9.0-W1-001"
    assert FEAT_BRANCH_PREFIX_RE.match("xfeat/3.9.0-W1-1") is None


def test_version_prefix_equivalent():
    legacy = re.compile(r"(\d+\.\d+\.\d+)-W")
    _same(VERSION_PREFIX_RE, legacy, "match")
    assert VERSION_PREFIX_RE.match("3.9.0-W1-001").group(1) == "3.9.0"
    assert VERSION_PREFIX_RE.match("1.2-W3-4") is None


def test_wave_infix_equivalent():
    legacy = re.compile(r"-W(\d+)-")
    _same(WAVE_INFIX_RE, legacy, "search")
    assert WAVE_INFIX_RE.search("3.9.0-W12-34").group(1) == "12"
    assert WAVE_INFIX_RE.search("W1-001") is None
