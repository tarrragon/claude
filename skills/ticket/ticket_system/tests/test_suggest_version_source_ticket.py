"""根票自動選版：沿用來源票版本、歸最近的未凍結 minor、印出選定版本與依據。

測試以 tmp 專案根（CLAUDE_PROJECT_DIR）種入 todolist 與票檔，經 `create.execute`
端到端執行；只替換 git auto-commit（外部依賴）。
"""
import argparse
import re

import pytest
import yaml

from ticket_system.commands import create as create_cmd
from ticket_system.lib import version as version_lib

_SELECTED_LINE = re.compile(r"^.*\[版本\] 選定 (\S+?)（(.+)）$", re.MULTILINE)


def _entry(version, status, frozen=False):
    entry = {"version": version, "status": status}
    if frozen:
        entry["scope"] = "frozen"
    return entry


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "docs" / "work-logs").mkdir(parents=True)
    (tmp_path / "CLAUDE.md").write_text("# CLAUDE.md\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(
        "ticket_system.lib.git_utils.auto_commit_ticket_md_with_retry",
        lambda *a, **k: {"status": "committed", "error": None, "attempts": 1},
    )
    return tmp_path


def _write_todolist(root, *entries):
    (root / "docs" / "todolist.yaml").write_text(
        yaml.safe_dump({"versions": list(entries)}), encoding="utf-8"
    )


def _write_source_ticket(root, ticket_id, directory_version, version_field=None):
    """種入來源票；version_field 與 ID 前綴不同代表已遷移票。"""
    major, minor, _ = directory_version.split(".")
    tickets = (
        root / "docs" / "work-logs" / f"v{major}" / f"v{major}.{minor}"
        / f"v{directory_version}" / "tickets"
    )
    tickets.mkdir(parents=True, exist_ok=True)
    (tickets / f"{ticket_id}.md").write_text(
        f"---\nid: {ticket_id}\ntitle: src\nstatus: in_progress\ntype: ANA\n"
        f"version: {version_field or directory_version}\nwave: 1\n---\n\nbody\n",
        encoding="utf-8",
    )


def _args(**overrides):
    defaults = dict(
        version=None, wave=1, seq=None, action="修復", target="選版測試目標",
        title=None, type="IMP", priority=None, who="thyme-python-developer",
        what="選版測試", when="測試時", where_layer="Infrastructure",
        where_files="src/a.py", why="驗證選版", how_type=None,
        how_strategy="測試策略", parent=None, source_ticket=None,
        blocked_by=None, related_to=None, acceptance=["驗收條件 A"],
        decision_tree_entry="第三層", decision_tree_decision="建立 IMP",
        decision_tree_rationale="測試", quiet=False, verbose=False,
        json_output=False, force=False,
    )
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def _run(capsys, **overrides):
    """執行 create，回傳 (exit code, stdout, 新建票的版本清單)。"""
    import os
    from pathlib import Path

    work_logs = Path(os.environ["CLAUDE_PROJECT_DIR"]) / "docs" / "work-logs"
    before = set(work_logs.rglob("*.md"))
    exit_code = create_cmd.execute(_args(**overrides))
    out = capsys.readouterr().out
    created = [
        p.parent.parent.name.lstrip("v")
        for p in set(work_logs.rglob("tickets/*.md")) - before
    ]
    return exit_code, out, created


def _selected(out):
    return _SELECTED_LINE.findall(out)


class TestSourceTicketVersion:
    def test_open_source_version_is_inherited(self, project, capsys):
        _write_todolist(project, _entry("9.9.0", "active"), _entry("9.10.0", "planned"))
        _write_source_ticket(project, "9.10.0-W1-001", "9.10.0")

        rc, out, created = _run(capsys, source_ticket="9.10.0-W1-001")

        assert (rc, created) == (0, ["9.10.0"])
        assert _selected(out) == [("9.10.0", "沿用來源票版本")]

    def test_same_input_without_source_stays_on_active(self, project, capsys):
        _write_todolist(project, _entry("9.9.0", "active"), _entry("9.10.0", "planned"))

        rc, _, created = _run(capsys)

        assert (rc, created) == (0, ["9.9.0"])

    @pytest.mark.parametrize("status,frozen", [("planned", True), ("completed", False)])
    def test_closed_source_version_routes_to_successor(
        self, project, capsys, status, frozen
    ):
        _write_todolist(
            project,
            _entry("9.9.0", "active"),
            _entry("9.10.0", status, frozen),
            _entry("9.11.0", "planned"),
        )
        _write_source_ticket(project, "9.10.0-W1-001", "9.10.0")

        rc, out, created = _run(capsys, source_ticket="9.10.0-W1-001")

        assert (rc, created) == (0, ["9.11.0"])
        assert _selected(out) == [(
            "9.11.0",
            "來源票版本 9.10.0 已凍結或已完成，路由至最近的開放後繼版本",
        )]

    def test_migrated_source_uses_current_version(self, project, capsys):
        _write_todolist(project, _entry("9.9.0", "active"), _entry("9.11.0", "planned"))
        _write_source_ticket(project, "9.10.0-W1-001", "9.11.0")

        rc, _, created = _run(capsys, source_ticket="9.10.0-W1-001")

        assert (rc, created) == (0, ["9.11.0"])

    @pytest.mark.parametrize(
        "source_version", [None, "backlog", "8.0.0", "9.12.0"],
        ids=["none", "backlog", "unregistered", "registered-without-open-status"],
    )
    def test_unusable_source_version_falls_back_to_type(self, project, source_version):
        _write_todolist(
            project, _entry("9.9.0", "active"), _entry("9.12.0", "backlog")
        )

        suggestion = version_lib.suggest_version_for_ticket(
            "IMP", "修復", source_version=source_version
        )

        assert suggestion == ("9.9.0", "非功能動詞歸目前進行中版本（未凍結）")


class TestNewFeatureNearestMinor:
    def _frozen_active(self, project):
        _write_todolist(
            project,
            _entry("9.9.0", "active", frozen=True),
            _entry("9.9.1", "planned"),
            _entry("9.11.0", "planned"),
            _entry("9.10.0", "planned"),
        )

    def test_new_feature_takes_nearest_open_minor(self, project, capsys):
        self._frozen_active(project)

        rc, out, created = _run(capsys, action="新增")

        assert (rc, created) == (0, ["9.10.0"])
        assert _selected(out) == [("9.10.0", "新功能歸最近的未凍結 minor")]

    @pytest.mark.parametrize(
        "action,expected", [("新增", "9.10.0"), ("修復", "9.9.1")]
    )
    def test_explicit_frozen_version_overflow_hint(
        self, project, capsys, action, expected
    ):
        self._frozen_active(project)

        rc, out, created = _run(capsys, action=action, version="9.9.0")

        assert (rc, created) == (1, [])
        assert f"建議溢出目標: {expected}" in out

    def test_frozen_proposals_active_is_skipped(self, project):
        _write_todolist(
            project,
            {**_entry("9.9.0", "active", frozen=True), "proposals": ["PROP-1"]},
            _entry("9.10.0", "planned"),
        )

        assert version_lib.suggest_version_for_ticket("IMP", "新增") == (
            "9.10.0", "新功能歸最近的未凍結 minor",
        )

    def test_minor_below_first_active_is_skipped(self, project):
        _write_todolist(
            project, _entry("9.8.0", "planned"), _entry("9.9.0", "active")
        )

        assert version_lib.suggest_version_for_ticket("IMP", "新增")[0] == "9.9.0"

    def test_no_active_version_has_no_lower_bound(self, project):
        _write_todolist(
            project, _entry("9.8.0", "planned"), _entry("9.9.0", "planned")
        )

        assert version_lib.suggest_version_for_ticket("INV", "調查")[0] == "9.8.0"

    def test_patch_only_successor_falls_back_to_minor_bump(self, project):
        _write_todolist(
            project,
            _entry("9.9.0", "active", frozen=True),
            _entry("9.9.1", "planned"),
        )

        assert version_lib.suggest_overflow_version("9.9.0", "IMP", "新增")[0] == "9.10.0"


class TestSelectedVersionLine:
    def test_explicit_version_reason(self, project, capsys):
        _write_todolist(project, _entry("9.9.0", "active"))
        _write_source_ticket(project, "9.9.0-W1-001", "9.9.0")

        rc, out, _ = _run(capsys, version="9.9.0")

        assert rc == 0
        assert _selected(out) == [("9.9.0", "使用者以 --version 指定")]

    def test_auto_detected_reason_when_no_suggestion(
        self, project, capsys, monkeypatch
    ):
        _write_todolist(project, _entry("9.9.0", "active"))
        monkeypatch.setattr(
            "ticket_system.commands.create.suggest_version_for_ticket",
            lambda ticket_type, action, source_version=None: None,
        )

        rc, out, _ = _run(capsys)

        assert rc == 0
        assert _selected(out) == [("9.9.0", "自動偵測的目前版本")]

    def test_child_ticket_has_no_selected_line(self, project, capsys):
        _write_todolist(project, _entry("9.9.0", "active"), _entry("9.10.0", "planned"))
        _write_source_ticket(project, "9.10.0-W1-001", "9.10.0")

        rc, out, _ = _run(capsys, parent="9.10.0-W1-001")

        assert rc == 0
        assert _selected(out) == []
