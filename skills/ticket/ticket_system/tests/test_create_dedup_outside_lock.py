"""create 的 issue 查重在配號鎖外執行（3.11.0-W1-553）。

查重（子程序打 gh）耗時數十秒；放在 create_id_allocation_lock 內會使各 session
建票互相等待。本檔以替身記錄事件順序與呼叫次數，不以耗時斷言。
"""

from __future__ import annotations

import argparse
import contextlib
import subprocess
from pathlib import Path

import pytest

from ticket_system.commands import create as create_cmd
from ticket_system.lib import dedup_runner, ticket_builder
from ticket_system.lib.dedup_runner import DedupOutcome
from ticket_system.lib.paths import (
    reset_project_root_cache,
    reset_ticket_state_root_cache,
)

VERSION = "3.9.0"
HITS = DedupOutcome(hits=[(102, "查重閘門缺口")])
RECORD_HEADER = (
    "### 查重紀錄\n\n"
    "`--dedup-checked none`，查重關鍵字（逐字）：\n\n"
    "- `閘門`\n\n"
)
HIT_SECTION = (
    "dedup 命中 issue（請覆核關係：重複／切分／引用）：\n\n- 僅列出：#102 查重閘門缺口\n\n"
)


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """tmp git repo（含初始 commit），使 create 可完整走到 auto-commit。"""
    (tmp_path / "CLAUDE.md").write_text("# c\n", encoding="utf-8")
    (tmp_path / "docs" / "work-logs").mkdir(parents=True)
    (tmp_path / "docs" / "todolist.yaml").write_text(
        f"versions:\n  - version: {VERSION}\n    status: active\n", encoding="utf-8"
    )
    for cmd in (
        ["init", "-q"],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.com"],
        ["add", "-A"],
        ["commit", "-q", "-m", "init"],
    ):
        subprocess.run(["git", "-C", str(tmp_path), *cmd], check=True)
    monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    for name in (
        "list_ticket_files_from_main",
        "list_ticket_files_from_sibling_worktrees",
        "list_ticket_files_from_remote_tracking",
    ):
        monkeypatch.setattr(ticket_builder, name, lambda v: [])
    return tmp_path


@pytest.fixture
def events(monkeypatch) -> list:
    """依序記錄 lock_acquire / dedup / lock_release。"""
    log: list = []
    real_lock = create_cmd.create_id_allocation_lock

    @contextlib.contextmanager
    def recording_lock(tickets_dir):
        with real_lock(tickets_dir):
            log.append("lock_acquire")
            try:
                yield
            finally:
                log.append("lock_release")

    monkeypatch.setattr(create_cmd, "create_id_allocation_lock", recording_lock)
    _fake_dedup(monkeypatch, log, HITS)
    return log


def _fake_dedup(monkeypatch, log: list, outcome: DedupOutcome) -> None:
    def run(keywords, **_kw):
        log.append("dedup")
        return outcome

    monkeypatch.setattr(dedup_runner, "run_dedup", run)


def _args(**overrides) -> argparse.Namespace:
    values = dict(
        version=VERSION, wave=1, seq=None, action="修正", target="閘門", title=None,
        type="IMP", priority=None, who="x", what=None, when="w",
        where_layer="x", where_files=["src/a.py"], why="w", how_type=None,
        how_strategy="s", parent=None, source_ticket=None, blocked_by=None,
        related_to=None, acceptance=["a"], decision_tree_entry="e",
        decision_tree_decision="d", decision_tree_rationale="r", quiet=False,
        verbose=False, json_output=False, force=False, allow_duplicate=False,
        dry_run=False, topic=None, new_topic=None, no_topic=True,
        dedup_checked="none", dedup_keywords=["閘門"],
    )
    values.update(overrides)
    return argparse.Namespace(**values)


def _execute(args: argparse.Namespace) -> int:
    try:
        return create_cmd.execute(args)
    except SystemExit as exc:
        return exc.code


def _ticket_path(root: Path, ticket_id: str) -> Path:
    return (
        root / "docs" / "work-logs" / "v3" / "v3.9" / f"v{VERSION}" / "tickets"
        / f"{ticket_id}.md"
    )


def test_dedup_runs_before_lock(repo, events):
    assert _execute(_args()) == 0
    assert events == ["dedup", "lock_acquire", "lock_release"]


def test_no_keywords_skips_dedup(repo, events):
    assert _execute(_args(dedup_checked=None, dedup_keywords=None)) == 0
    assert "dedup" not in events


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"where_files": None}, id="checklist-missing-field"),
        pytest.param({"wave": None}, id="missing-wave"),
        pytest.param({"source_ticket": "3.9.0-W1-999"}, id="source-not-found"),
        pytest.param({"blocked_by": ["3.9.0-W1-999"]}, id="blocked-by-not-found"),
        pytest.param({"dry_run": True}, id="dry-run"),
    ],
)
def test_rejected_or_preview_input_skips_dedup(repo, events, overrides):
    expected_rc = 0 if overrides.get("dry_run") else 1
    assert _execute(_args(**overrides)) == expected_rc
    assert events.count("dedup") == 0

    events.clear()
    assert _execute(_args()) == 0
    assert events.count("dedup") == 1


def test_tier2_blocked_skips_dedup(repo, events):
    assert _execute(_args()) == 0
    events.clear()

    assert _execute(_args()) == 1
    assert events.count("dedup") == 0

    events.clear()
    assert _execute(_args(allow_duplicate=True)) == 0
    assert events.count("dedup") == 1


def test_collision_retry_reuses_one_dedup(repo, events, monkeypatch):
    real_build = create_cmd._build_and_save_ticket
    first_id = f"{VERSION}-W1-001"

    def racing(version, ticket_id, config):
        if ticket_id == first_id:  # 另一 session 搶先落盤同號
            path = _ticket_path(repo, ticket_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                f"---\nid: {ticket_id}\ntitle: other\ntype: IMP\n"
                f"status: pending\nversion: {version}\n---\n\n# other\n",
                encoding="utf-8",
            )
        return real_build(version, ticket_id, config)

    monkeypatch.setattr(create_cmd, "_build_and_save_ticket", racing)

    assert _execute(_args()) == 0
    assert events.count("dedup") == 1
    retried = _ticket_path(repo, f"{VERSION}-W1-002").read_text(encoding="utf-8")
    assert RECORD_HEADER + HIT_SECTION in retried


@pytest.mark.parametrize(
    "outcome, section",
    [
        pytest.param(HITS, HIT_SECTION, id="hits"),
        pytest.param(DedupOutcome(), "dedup 命中 issue：無\n\n", id="no-hits"),
        pytest.param(
            DedupOutcome(error="TimeoutExpired: 90s"),
            "查重未完成：TimeoutExpired: 90s\n\n",
            id="failed",
        ),
        pytest.param(
            DedupOutcome(hits=HITS.hits, error="2 個", partial=True),
            "查重部分未完成：2 個\n\n" + HIT_SECTION,
            id="partial",
        ),
    ],
)
def test_dedup_record_content(repo, monkeypatch, outcome, section):
    log: list = []
    _fake_dedup(monkeypatch, log, outcome)

    assert _execute(_args()) == 0

    body = _ticket_path(repo, f"{VERSION}-W1-001").read_text(encoding="utf-8")
    assert RECORD_HEADER + section + "<!-- 調查過程記錄（可選）：" in body
    assert log == ["dedup"]
