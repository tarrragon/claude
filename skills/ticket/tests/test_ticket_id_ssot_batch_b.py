"""3.9.0-W1-001.2.3：批 B 檔案改用 ticket_id_pattern SSOT 的驗證。

- 來源檔不再自帶 ticket ID regex（G1 字面計數為 0）
- 常數與原 regex 命中集合等價（正對照 + 反對照，E2）
"""

import importlib.util
import re
from pathlib import Path

CLAUDE_DIR = Path(__file__).resolve().parents[3]
TICKET_DIR = CLAUDE_DIR / "skills" / "ticket"

BATCH_FILES = [
    TICKET_DIR / "hooks" / "stop-worklog-handoff-sync-check-hook.py",
    TICKET_DIR / "ticket_system" / "lib" / "worklog_parser.py",
    TICKET_DIR / "ticket_system" / "commands" / "show.py",
    TICKET_DIR / "ticket_system" / "lib" / "exempt_marker.py",
    TICKET_DIR / "hooks" / "ticket-frontmatter-validator-hook.py",
]

# 與 3.9.0-W1-001.2 的 G1 grep 同一組字面樣式
G1_LITERAL = re.compile(r"W\\d|W\(\\d|W\[0-9|W\(\[0-9")


def _load_ssot():
    path = CLAUDE_DIR / "lib" / "ticket_id_pattern.py"
    spec = importlib.util.spec_from_file_location("_ssot_batch_b", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SSOT = _load_ssot()

# 原 regex（收斂前字面），僅用於等價對照，不屬產品碼
_ORIG_FULL = re.compile("\\b(\\d+\\.\\d+\\.\\d+)-(W\\d+-[\\d\\w]+(?:\\.\\d+)?)\\b")
_ORIG_SHORT = re.compile("\\b(W\\d+-[\\d\\w]+(?:\\.\\d+)?)\\b")
_ORIG_SHORT_ID = re.compile("^W\\d+-\\d+(?:\\.\\d+)*$")

SAMPLES = [
    "3.9.0-W1-001.2.3",
    "3.9.0-W1-abc",
    "3.9.0-W1-001.2.3.4",
    "W1-001.2",
    "W1-001",
    "W12-9x.1",
    "no ticket here",
    "x3.9.0-W1-001y",
    "W1-",
    "3.9-W1-001",
]


def test_batch_files_have_no_own_ticket_id_regex():
    for path in BATCH_FILES:
        assert not G1_LITERAL.search(path.read_text(encoding="utf-8")), path.name


def test_g1_control_detects_literal_regex():
    # 正對照：G1 樣式確實能抓到自帶 regex
    assert G1_LITERAL.search(r're.compile(r"^W\d+-\d+$")')


def test_loose_seq_equivalent_to_original():
    for s in SAMPLES:
        assert [m.span() for m in SSOT.LOOSE_SEQ_VERSIONED_RE.finditer(s)] == [
            m.span() for m in _ORIG_FULL.finditer(s)
        ]
        assert [m.span() for m in SSOT.LOOSE_SEQ_BARE_RE.finditer(s)] == [
            m.span() for m in _ORIG_SHORT.finditer(s)
        ]
    assert SSOT.LOOSE_SEQ_VERSIONED_RE.pattern == _ORIG_FULL.pattern
    assert SSOT.LOOSE_SEQ_BARE_RE.pattern == _ORIG_SHORT.pattern


def test_short_id_anchored_equivalent_and_controls():
    assert SSOT.SHORT_ID_ANCHORED_RE.pattern == _ORIG_SHORT_ID.pattern
    assert SSOT.SHORT_ID_ANCHORED_RE.match("W1-2.3")
    assert not SSOT.SHORT_ID_ANCHORED_RE.match("3.9.0-W1-2")


def test_frontmatter_filename_pattern_equivalent_to_original():
    path = TICKET_DIR / "hooks" / "ticket-frontmatter-validator-hook.py"
    spec = importlib.util.spec_from_file_location("_fm_hook_batch_b", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    orig = re.compile(
        "(\\d+\\.\\d+\\.\\d+-W\\d+-\\d+(?:\\.\\d+)*(?:-[a-z0-9][a-z0-9-]*)?)\\.md$"
    )
    long_slug = "a" * 80
    names = [
        "docs/t/3.9.0-W1-001.2.3.md",
        "docs/t/3.9.0-W1-001-some-slug.md",
        f"docs/t/3.9.0-W1-001-{long_slug}.md",  # 正對照：slug 超過 60 字元仍須命中
        "docs/t/3.9.0-W1-001.2.3.txt",  # 反對照
        "docs/t/W1-001.md",  # 反對照：無版本
    ]
    for name in names:
        got, want = module._TICKET_ID_FROM_FILENAME.search(name), orig.search(name)
        assert (got and got.group(1)) == (want and want.group(1)), name
    assert module._TICKET_ID_FROM_FILENAME.search(names[2])
    assert not module._TICKET_ID_FROM_FILENAME.search(names[3])


def test_worklog_parser_uses_ssot_objects():
    from ticket_system.lib import worklog_parser as wp

    assert wp.TICKET_ID_FULL_PATTERN.pattern == SSOT.LOOSE_SEQ_VERSIONED_RE.pattern
    assert wp.TICKET_ID_SHORT_PATTERN.pattern == SSOT.LOOSE_SEQ_BARE_RE.pattern


def test_show_short_id_uses_ssot():
    from ticket_system.commands import show

    assert show.SHORT_ID_RE.pattern == SSOT.SHORT_ID_ANCHORED_RE.pattern


def test_exempt_marker_resolves_bare_start_bounded():
    from ticket_system.lib.exempt_marker import resolve_ticket_id_pattern

    assert resolve_ticket_id_pattern().pattern == SSOT.BARE_START_BOUNDED_RE.pattern
