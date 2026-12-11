"""ID 前綴推版本的三處呼叫點改以 frontmatter version 為準（3.9.0-W1-001.6 補改）。

fixture：票號前綴 3.9.0、frontmatter version 3.10.0、檔案放在 v3.10.0 目錄
（票被 migrate 後的形態）。改前三處都以前綴版本查 3.9.0 目錄而讀不到。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ticket_system.commands.track_parallel_check import execute_parallel_check
from ticket_system.lib import ac_parser, topic_inference
from ticket_system.lib.paths import (
    reset_project_root_cache,
    reset_ticket_state_root_cache,
)

MOVED_ID = "3.9.0-W1-020"
FIELD_VERSION = "3.10.0"


def _setup_moved_ticket(root: Path, monkeypatch, children=()) -> None:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    d = root / "docs" / "work-logs" / "v3" / "v3.10" / "v3.10.0" / "tickets"
    d.mkdir(parents=True, exist_ok=True)
    kids = "children:\n" + "".join(f"- {c}\n" for c in children) if children else "children: []\n"
    (d / f"{MOVED_ID}.md").write_text(
        f"---\nid: {MOVED_ID}\ntitle: moved\ntype: IMP\nstatus: pending\n"
        f"version: {FIELD_VERSION}\nwave: 1\n{kids}"
        "where:\n  files:\n  - a/b.py\nacceptance:\n- '[ ] first'\n---\n\n# Body\n",
        encoding="utf-8",
    )


def test_ac_parser_reads_moved_ticket(tmp_path, monkeypatch):
    _setup_moved_ticket(tmp_path, monkeypatch)
    assert len(ac_parser.parse_ac(MOVED_ID)) == 1


def test_topic_clusters_read_moved_ticket(tmp_path, monkeypatch):
    _setup_moved_ticket(tmp_path, monkeypatch)
    (tmp_path / "docs" / "topic-assignments.tsv").write_text("", encoding="utf-8")
    monkeypatch.setattr(
        "ticket_system.lib.topic_assignments.list_assignments",
        lambda: {MOVED_ID: "moved-topic"},
    )
    clusters = topic_inference.build_topic_file_clusters()
    assert clusters == {"moved-topic": {"a/b.py"}}


def test_parallel_check_finds_moved_ticket(tmp_path, monkeypatch, capsys):
    _setup_moved_ticket(tmp_path, monkeypatch, children=["3.9.0-W1-020.1"])
    d = tmp_path / "docs" / "work-logs" / "v3" / "v3.10" / "v3.10.0" / "tickets"
    (d / "3.9.0-W1-020.1.md").write_text(
        "---\nid: 3.9.0-W1-020.1\ntitle: c\ntype: IMP\nstatus: pending\n"
        f"version: {FIELD_VERSION}\nwave: 1\nparent_id: {MOVED_ID}\n"
        "where:\n  files:\n  - x/y.py\n---\n\n# Body\n",
        encoding="utf-8",
    )
    rc = execute_parallel_check(argparse.Namespace(ticket_id=MOVED_ID))
    err = capsys.readouterr().err
    assert "找不到 ticket" not in err
    assert rc in (0, 1)
