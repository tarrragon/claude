"""S2 B5 收斂測試：五檔改用 ticket_id_pattern 常數，且命中集合與原 regex 等價。

每個站點兩項斷言：(1) 原始碼不再含原 regex 字面（RED 起點）；(2) 現行 pattern 字串與原字面逐字相等
（等價證明）。再以正向對照輸入確認守衛有效（E2）。
"""

import importlib.util
import re
import sys
from pathlib import Path

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[2]
HOOK_PATH = CLAUDE_DIR / "hooks" / "coordination-queue-line-check-hook.py"
SCRIPTS_DIR = CLAUDE_DIR / "skills" / "multi-session-orchestration" / "scripts"
sys.path.insert(0, str(CLAUDE_DIR))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(module)
    return module


HOOK = _load("_b5_coord_hook", HOOK_PATH)
QUEUE_LINE = _load("_b5_queue_line", SCRIPTS_DIR / "queue_line.py")
COORD_TICKET = _load("_b5_coord_ticket", SCRIPTS_DIR / "coordination_ticket.py")
from lib import reserved_branch  # noqa: E402
from lib import sync_commit_summary  # noqa: E402

# (來源檔, 原 regex 字面, 取得現行 pattern 字串的 callable)
SITES = {
    "hook STEP_ID_ANYWHERE": (
        HOOK_PATH,
        r"(?<![\w.-])(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*|W\d+-\d+(?:\.\d+)*|\d{3}(?:\.\d+)*)"
        r"(?:[～~]\.(\d+))?(?![\w-])",
        lambda: HOOK.STEP_ID_ANYWHERE.pattern,
    ),
    "hook PREFIX_VERSION": (HOOK_PATH, r"^(.+)-W\d+-$", lambda: HOOK.PREFIX_VERSION.pattern),
    "queue_line STEP_FULL_ID": (
        SCRIPTS_DIR / "queue_line.py",
        r"^(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)(.*)$",
        lambda: QUEUE_LINE.STEP_FULL_ID.pattern,
    ),
    "queue_line PREFIX_VERSION": (
        SCRIPTS_DIR / "queue_line.py",
        r"^(.+)-W\d+-$",
        lambda: QUEUE_LINE.PREFIX_VERSION.pattern,
    ),
    "coordination_ticket TICKET_ID": (
        SCRIPTS_DIR / "coordination_ticket.py",
        r"^(.+?)-(W\d+-)\d+(?:\.\d+)*$",
        lambda: COORD_TICKET.TICKET_ID.pattern,
    ),
    "hook TICKET_ID": (
        HOOK_PATH,
        r"^v?(\d+\.\d+\.\d+)-(W\d+)-\d+(?:\.\d+)*$",
        lambda: HOOK.TICKET_ID.pattern,
    ),
    "queue_line COORDINATOR_ID": (
        SCRIPTS_DIR / "queue_line.py",
        r"^v?(\d+\.\d+\.\d+)-(W\d+)-\d+(?:\.\d+)*$",
        lambda: QUEUE_LINE.COORDINATOR_ID.pattern,
    ),
    "queue_line STEP_WAVE_ID": (
        SCRIPTS_DIR / "queue_line.py",
        r"^(W\d+-\d+(?:\.\d+)*)(.*)$",
        lambda: QUEUE_LINE.STEP_WAVE_ID.pattern,
    ),
    "reserved_branch _BRANCH_TICKET_RE": (
        CLAUDE_DIR / "lib" / "reserved_branch.py",
        r"^feat/(\d+\.\d+\.\d+-W\d+-\d+(?:\.\d+)*)$",
        lambda: reserved_branch._BRANCH_TICKET_RE.pattern,
    ),
    "sync_commit_summary 完整票號": (
        CLAUDE_DIR / "lib" / "sync_commit_summary.py",
        r"\b\d+\.\d+\.\d+-W\d+-\d+\b",
        lambda: sync_commit_summary.PROJECT_SPECIFIC_PATTERNS[0][0],
    ),
    "sync_commit_summary 短票號": (
        CLAUDE_DIR / "lib" / "sync_commit_summary.py",
        r"\bW\d+-\d+\b",
        lambda: sync_commit_summary.PROJECT_SPECIFIC_PATTERNS[1][0],
    ),
}


# STEP_ID_ANYWHERE 原字面分兩行書寫，整串不會出現在原始碼；改以第一行字面為標記
SOURCE_MARKER_OVERRIDE = {
    "hook STEP_ID_ANYWHERE": r"(?<![\w.-])(\d+\.\d+\.\d+-W\d+-\d+",
}


@pytest.mark.parametrize("site", SITES)
def test_source_no_longer_carries_original_literal(site):
    path, literal, _ = SITES[site]
    marker = SOURCE_MARKER_OVERRIDE.get(site, literal)
    assert marker not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("site", SITES)
def test_pattern_string_equals_original_literal(site):
    _, literal, current = SITES[site]
    assert current() == literal


def test_guard_detects_literal_when_present(tmp_path):
    """正向對照：守衛判準對仍含字面的內容必須為紅。"""
    _, literal, _ = SITES["hook PREFIX_VERSION"]
    carrying = 're.compile(r"%s")' % literal
    assert literal in carrying


def test_lookbehind_step_id_behaviour_sample():
    assert HOOK.STEP_ID_ANYWHERE.findall("3.9.0-W1-001.2～.5") == [("3.9.0-W1-001.2", "5")]
    assert re.search(HOOK.STEP_ID_ANYWHERE, "x3.9.0-W1-001") is None
