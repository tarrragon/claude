"""取號全域掃描（3.9.0-W1-001.6，S4）。

票 migrate 到其他版本目錄後 ID 不變，取號若只掃出生版本目錄會重配已搬走的號。
本檔驗證：get_next_seq / get_next_child_seq 掃所有版本目錄與 previous_ids、
create 存在性檢查跨版本目錄、撞號時回 error envelope 並換號重試一次。
"""

from __future__ import annotations

import argparse
from pathlib import Path
from unittest.mock import patch

from ticket_system.commands import create as create_cmd
from ticket_system.lib import ticket_builder
from ticket_system.lib.paths import (
    reset_project_root_cache,
    reset_ticket_state_root_cache,
)
from ticket_system.lib.ticket_builder import get_next_child_seq, get_next_seq


def _tickets_dir(root: Path, version: str) -> Path:
    major, minor, _ = version.split(".")
    return (
        root / "docs" / "work-logs" / f"v{major}" / f"v{major}.{minor}"
        / f"v{version}" / "tickets"
    )


def _write_ticket(root: Path, dir_version: str, ticket_id: str, previous=()) -> None:
    d = _tickets_dir(root, dir_version)
    d.mkdir(parents=True, exist_ok=True)
    prev = ""
    if previous:
        prev = "previous_ids:\n" + "".join(f"- {p}\n" for p in previous)
    (d / f"{ticket_id}.md").write_text(
        f"---\nid: {ticket_id}\ntitle: t\ntype: IMP\nstatus: pending\n"
        f"version: {dir_version}\n{prev}---\n\n# Body\n",
        encoding="utf-8",
    )


def _use_root(monkeypatch, root: Path) -> None:
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    # 其餘三個取號來源與本檔無關：降級為空，避免觸發 git
    monkeypatch.setattr(ticket_builder, "list_ticket_files_from_main", lambda v: [])
    monkeypatch.setattr(
        ticket_builder, "list_ticket_files_from_sibling_worktrees", lambda v: []
    )
    monkeypatch.setattr(
        ticket_builder, "list_ticket_files_from_remote_tracking", lambda v: []
    )


class TestNextSeqGlobalScan:
    def test_migrated_ticket_number_not_reassigned(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-001")
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-002")
        # 003 已搬到 3.10.0 目錄，ID 不變
        _write_ticket(tmp_path, "3.10.0", "3.9.0-W1-003")
        assert get_next_seq("3.9.0", 1) == 4

    def test_other_version_prefix_not_counted(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-001")
        _write_ticket(tmp_path, "3.10.0", "3.10.0-W1-050")
        assert get_next_seq("3.9.0", 1) == 2

    def test_previous_ids_are_skipped(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-001")
        _write_ticket(
            tmp_path, "3.10.0", "3.10.0-W1-001", previous=["3.9.0-W1-007"]
        )
        assert get_next_seq("3.9.0", 1) == 8

    def test_scan_does_not_call_git_per_version_dir(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        for v in ("3.9.0", "3.10.0", "3.11.0"):
            _write_ticket(tmp_path, v, f"{v}-W1-001")
        ticket_builder.get_ticket_state_root()  # 根目錄解析有程序內快取，先暖機
        with patch.object(ticket_builder.subprocess, "run") as run:
            ticket_builder.collect_global_ticket_ids()
        assert run.call_count == 0


class TestNextChildSeqGlobalScan:
    def test_moved_child_not_reassigned(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-001")
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-001.1")
        _write_ticket(tmp_path, "3.10.0", "3.9.0-W1-001.2")
        assert get_next_child_seq("3.9.0-W1-001") == 3

    def test_previous_ids_child_skipped(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        _write_ticket(tmp_path, "3.9.0", "3.9.0-W1-001")
        _write_ticket(
            tmp_path, "3.10.0", "3.10.0-W1-009", previous=["3.9.0-W1-001.4"]
        )
        assert get_next_child_seq("3.9.0-W1-001") == 5


class TestCreateExistenceCheckGlobal:
    def test_same_id_in_other_version_dir_blocks_create(self, tmp_path, monkeypatch):
        _use_root(monkeypatch, tmp_path)
        _write_ticket(tmp_path, "3.10.0", "3.9.0-W1-005")
        frontmatter = {"what": "w", "who": {"current": "x"}, "type": "IMP"}
        with patch.object(
            create_cmd, "create_ticket_frontmatter", return_value=frontmatter
        ), patch.object(create_cmd, "create_ticket_body", return_value="b"), patch.object(
            create_cmd, "save_ticket"
        ) as save:
            try:
                create_cmd._build_and_save_ticket("3.9.0", "3.9.0-W1-005", {})
            except FileExistsError:
                pass
            else:
                raise AssertionError("應拒絕覆寫其他版本目錄的同 ID 票")
        assert save.call_count == 0


def _args(seq=None, parent=None) -> argparse.Namespace:
    return argparse.Namespace(seq=seq, parent=parent, wave=1)


class TestCollisionRetry:
    def _run(self, args, side_effects, capsys):
        seen = []

        def _persist(a, config, version, ticket_id, tdd):
            seen.append(ticket_id)
            effect = side_effects[len(seen) - 1]
            if isinstance(effect, Exception):
                raise effect
            return effect

        with patch.object(
            create_cmd, "_parse_cli_args_to_config",
            side_effect=lambda a, v, tid, w, t: {"ticket_id": tid},
        ), patch.object(create_cmd, "_persist_and_report", side_effect=_persist):
            rc = create_cmd._persist_with_collision_retry(
                args, "3.9.0", "3.9.0-W1-005", 1, None
            )
        return rc, seen, capsys.readouterr()

    def test_retries_once_with_new_id_and_prints_envelope(
        self, tmp_path, monkeypatch, capsys
    ):
        _use_root(monkeypatch, tmp_path)
        rc, seen, out = self._run(_args(), [FileExistsError("x"), 0], capsys)
        assert rc == 0
        assert seen == ["3.9.0-W1-005", "3.9.0-W1-006"]
        assert "TICKET_ID_COLLISION" in out.out + out.err

    def test_second_collision_fails_nonzero(self, tmp_path, monkeypatch, capsys):
        _use_root(monkeypatch, tmp_path)
        rc, seen, out = self._run(
            _args(), [FileExistsError("x"), FileExistsError("y")], capsys
        )
        assert rc != 0
        assert len(seen) == 2

    def test_explicit_seq_not_retried(self, tmp_path, monkeypatch, capsys):
        _use_root(monkeypatch, tmp_path)
        rc, seen, out = self._run(_args(seq=5), [FileExistsError("x")], capsys)
        assert rc != 0
        assert seen == ["3.9.0-W1-005"]


def _init_commit_ready_repo(root: Path, monkeypatch) -> None:
    """tmp git repo：有 user 設定與初始 commit，使 create 的 auto-commit 能真正成功。"""
    import subprocess

    from ticket_system.lib import dedup_runner

    (root / "CLAUDE.md").write_text("# c\n", encoding="utf-8")
    (root / "docs" / "work-logs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "todolist.yaml").write_text(
        "versions:\n  - version: 3.9.0\n    status: active\n", encoding="utf-8"
    )
    for cmd in (
        ["init", "-q"],
        ["config", "user.name", "t"],
        ["config", "user.email", "t@example.com"],
        ["add", "-A"],
        ["commit", "-q", "-m", "init"],
    ):
        subprocess.run(["git", "-C", str(root), *cmd], check=True)
    monkeypatch.setenv("HOOK_LOGS_DIR", str(root / "logs"))
    _use_root(monkeypatch, root)
    monkeypatch.setattr(
        dedup_runner, "run_dedup", lambda k, **kw: dedup_runner.DedupOutcome()
    )


def _root_create_args(**overrides) -> argparse.Namespace:
    values = dict(
        version="3.9.0", wave=1, seq=None, action="a", target="b", title=None,
        type="IMP", priority=None, who=None, what=None, when=None,
        where_layer=None, where_files=None, why="w", how_type=None,
        how_strategy=None, parent=None, source_ticket=None, blocked_by=None,
        related_to=None, acceptance=None, decision_tree_entry=None,
        decision_tree_decision=None, decision_tree_rationale=None, quiet=False,
        verbose=False, json_output=False, force=True, allow_duplicate=True,
        dry_run=False, topic=None, new_topic=None, no_topic=True,
    )
    values.update(overrides)
    return argparse.Namespace(**values)


class TestCollisionRetryExitCode:
    """重試成功回 0（auto-commit 真實成功），重試仍撞回 1。"""

    def _race(self, monkeypatch, racer_ids):
        real = create_cmd._build_and_save_ticket

        def racing(version, ticket_id, config):
            if ticket_id in racer_ids:
                d = _tickets_dir(Path(ticket_builder.get_ticket_state_root()), version)
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{ticket_id}.md").write_text(
                    f"---\nid: {ticket_id}\ntitle: other\ntype: IMP\n"
                    f"status: pending\nversion: {version}\n---\n\n# other\n",
                    encoding="utf-8",
                )
            return real(version, ticket_id, config)

        monkeypatch.setattr(create_cmd, "_build_and_save_ticket", racing)

    def test_retry_success_returns_zero(self, tmp_path, monkeypatch):
        _init_commit_ready_repo(tmp_path, monkeypatch)
        self._race(monkeypatch, {"3.9.0-W1-001"})
        rc = create_cmd.execute(_root_create_args())
        assert rc == 0
        assert (_tickets_dir(tmp_path, "3.9.0") / "3.9.0-W1-002.md").exists()

    def test_retry_still_colliding_returns_one(self, tmp_path, monkeypatch):
        _init_commit_ready_repo(tmp_path, monkeypatch)
        self._race(monkeypatch, {"3.9.0-W1-001", "3.9.0-W1-002"})
        rc = create_cmd.execute(_root_create_args())
        assert rc == 1


class TestCollisionRetryDownstream:
    """--parent + --topic 撞號重試：父票 children 與主題映射記錄的都是換號後的新號。"""

    def test_children_and_topic_mapping_use_new_id(self, tmp_path, monkeypatch):
        import subprocess

        from ticket_system.lib import dedup_runner
        from ticket_system.lib.topic_assignments import _assignments_path

        (tmp_path / "CLAUDE.md").write_text("# c\n", encoding="utf-8")
        (tmp_path / "docs" / "work-logs").mkdir(parents=True)
        (tmp_path / "docs" / "todolist.yaml").write_text(
            "versions:\n  - version: 3.9.0\n    status: active\n", encoding="utf-8"
        )
        subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
        monkeypatch.setenv("HOOK_LOGS_DIR", str(tmp_path / "logs"))
        _use_root(monkeypatch, tmp_path)
        monkeypatch.setattr(
            dedup_runner, "run_dedup", lambda k, **kw: dedup_runner.DedupOutcome()
        )
        parent_id = "3.9.0-W1-010"
        old_id, new_id = f"{parent_id}.1", f"{parent_id}.2"
        d = _tickets_dir(tmp_path, "3.9.0")
        d.mkdir(parents=True)
        (d / f"{parent_id}.md").write_text(
            f"---\nid: {parent_id}\ntitle: p\ntype: IMP\nstatus: in_progress\n"
            f"version: 3.9.0\nwave: 1\nchildren: []\n---\n\n# Body\n",
            encoding="utf-8",
        )

        real = create_cmd._build_and_save_ticket

        def racing(version, ticket_id, config):
            if ticket_id == old_id:  # 另一 session 搶先落盤同號
                (d / f"{old_id}.md").write_text(
                    f"---\nid: {old_id}\ntitle: other\ntype: IMP\nstatus: pending\n"
                    f"version: 3.9.0\n---\n\n# other\n",
                    encoding="utf-8",
                )
            return real(version, ticket_id, config)

        monkeypatch.setattr(create_cmd, "_build_and_save_ticket", racing)
        args = argparse.Namespace(
            version="3.9.0", wave=1, seq=None, action="a", target="b", title=None,
            type="IMP", priority=None, who=None, what=None, when=None,
            where_layer=None, where_files=None, why="w", how_type=None,
            how_strategy=None, parent=parent_id, source_ticket=None, blocked_by=None,
            related_to=None, acceptance=None, decision_tree_entry=None,
            decision_tree_decision=None, decision_tree_rationale=None, quiet=False,
            verbose=False, json_output=False, force=True, allow_duplicate=True,
            dry_run=False, topic=None, new_topic="collision-topic", no_topic=False,
        )
        create_cmd.execute(args)

        parent_text = (d / f"{parent_id}.md").read_text(encoding="utf-8")
        assert new_id in parent_text
        assert old_id not in parent_text
        mapping = _assignments_path().read_text(encoding="utf-8")
        assert new_id in mapping
        assert old_id not in mapping
