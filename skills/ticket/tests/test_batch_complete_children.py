"""batch-complete 未完成 children 檢查測試（比照單張 complete 的 Step 3.7）。

E2 正向對照：子票在批次中失敗時，父票必須被擋；子票成功時同形輸入的父票通過。
"""

import argparse

import yaml

from ticket_system.commands import track_batch
from ticket_system.commands.track_batch import execute_batch_complete

VERSION = "9.9.9"
PARENT = "9.9.9-W1-001"
CHILD = "9.9.9-W1-001.1"
OTHER = "9.9.9-W1-002"


def _create(tmp_path, ticket_id, acceptance, children=None):
    d = tmp_path / "docs/work-logs/v9/v9.9/v9.9.9/tickets"
    d.mkdir(parents=True, exist_ok=True)
    fm = {
        "id": ticket_id, "title": "T", "type": "IMP", "status": "in_progress",
        "version": VERSION, "wave": 1, "priority": "P2", "what": "w",
        "acceptance": acceptance, "children": children or [],
    }
    p = d / f"{ticket_id}.md"
    p.write_text(
        "---\n" + yaml.dump(fm, allow_unicode=True) + "---\n\n# Execution Log\n\n"
        "## Solution\n\n### 自檢結果\n\n- [x] 已自檢\n\n"
        "Phase 4 審查豁免：單行修正且無邏輯分支：測試 fixture\n\n"
        "## Test Results\n\npytest passed\n",
        encoding="utf-8",
    )
    return p


def _status(path):
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])["status"]


def _run(tmp_path, monkeypatch, ids):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(
        track_batch.git_utils, "commit_ticket_mds_reporting", lambda *a, **k: False
    )
    monkeypatch.setattr(track_batch, "append_worklog_progress", lambda *a, **k: "")
    monkeypatch.setattr(track_batch, "claim_lease", lambda *a, **k: None)
    monkeypatch.setattr(track_batch, "release_lease", lambda *a, **k: None)
    args = argparse.Namespace(ticket_ids=ids, dry_run=False)
    return execute_batch_complete(args, VERSION)


DONE = ["[x] a"]
NOT_DONE = ["[ ] a"]


def test_parent_with_pending_child_is_blocked_others_proceed(tmp_path, monkeypatch):
    parent = _create(tmp_path, PARENT, DONE, children=[CHILD])
    _create(tmp_path, CHILD, DONE)
    other = _create(tmp_path, OTHER, DONE)
    rc = _run(tmp_path, monkeypatch, f"{PARENT},{OTHER}")
    assert rc == 0
    assert _status(parent) == "in_progress"
    assert _status(other) == "completed"


def test_child_before_parent_succeeds_parent_passes(tmp_path, monkeypatch):
    parent = _create(tmp_path, PARENT, DONE, children=[CHILD])
    child = _create(tmp_path, CHILD, DONE)
    rc = _run(tmp_path, monkeypatch, f"{CHILD},{PARENT}")
    assert rc == 0
    assert _status(child) == "completed"
    assert _status(parent) == "completed"


def test_child_fails_in_batch_parent_blocked(tmp_path, monkeypatch):
    """E2 正向對照：與上一測試同順序輸入，僅子票驗收未完成，父票必須被擋。"""
    parent = _create(tmp_path, PARENT, DONE, children=[CHILD])
    child = _create(tmp_path, CHILD, NOT_DONE)
    rc = _run(tmp_path, monkeypatch, f"{CHILD},{PARENT}")
    assert rc == 2
    assert _status(child) == "in_progress"
    assert _status(parent) == "in_progress"
