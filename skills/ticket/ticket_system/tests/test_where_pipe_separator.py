"""where 相關參數以直線分隔時拒絕，並提示改用逗號的命令。

涵蓋 set-where 位置參數、set-where --files、create --where-files；
--acceptance 的直線分隔為既有語法，作為對照不受影響。
"""
from __future__ import annotations

import argparse

import pytest

from ticket_system.commands import create as create_cmd
from ticket_system.commands import fields as fields_mod

_TID = "0.0.0-W0-PIPESEP"


@pytest.fixture
def ticket_md(tmp_path, monkeypatch):
    md_path = tmp_path / f"{_TID}.md"
    md_path.write_text(
        f"---\nid: {_TID}\ntitle: test\ntype: IMP\nstatus: in_progress\n"
        "where:\n  layer: 待定義\n  files: []\n---\n\n# Execution Log\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(fields_mod, "get_ticket_path", lambda version, t: md_path)
    monkeypatch.setattr("ticket_system.lib.parser.get_ticket_path", lambda version, t: md_path)
    monkeypatch.setattr("ticket_system.lib.paths.get_project_root", lambda: tmp_path)
    return md_path


@pytest.mark.parametrize("value,layer,files,full_list", [
    ("docs/a.md|docs/b.md", None, None, "docs/a.md,docs/b.md"),
    ("docs/a.md | docs/b.md", "Domain", None, "docs/a.md,docs/b.md"),
    ("Domain|Application", None, None, "Domain,Application"),
    (None, None, ["docs/a.md|docs/b.md"], "docs/a.md,docs/b.md"),
    (None, "Domain", ["docs/c.md", "docs/a.md|docs/b.md"], "docs/c.md,docs/a.md,docs/b.md"),
    ("Domain", None, ["docs/a.md|docs/b.md"], "docs/a.md,docs/b.md"),
])
def test_set_where_pipe_rejected(ticket_md, capsys, value, layer, files, full_list):
    before = ticket_md.read_bytes()
    args = argparse.Namespace(ticket_id=_TID, value=value, layer=layer, files=files)

    rc = fields_mod.execute_set_where(args, "0.0.0")

    out = capsys.readouterr().out
    assert rc == 1
    assert ticket_md.read_bytes() == before
    assert "WHERE_PIPE_SEPARATOR" in out
    assert f'ticket track set-where {_TID} --files "{full_list}"' in out


def _create_args(*extra):
    root = argparse.ArgumentParser()
    create_cmd.register(root.add_subparsers(dest="command"))
    return root.parse_args([
        "create", "--version", "1.0.1", "--wave", "1", "--action", "實作",
        "--target", "直線分隔測試", "--why", "測試", "--how-strategy", "測試",
        "--when", "立即", "--who", "待派發", "--acceptance", "測試通過",
        "--decision-tree-entry", "Ticket", "--decision-tree-decision", "直接派發",
        "--decision-tree-rationale", "測試情境", "--dry-run", *extra,
    ])


@pytest.mark.parametrize("extra,full_list", [
    (["--where-files", "docs/a.md|docs/b.md"], "docs/a.md,docs/b.md"),
    (
        ["--where-files", "docs/c.md", "--where", "docs/a.md|docs/b.md"],
        "docs/c.md,docs/a.md,docs/b.md",
    ),
])
def test_create_where_files_pipe_rejected(seeded_repo_root, capsys, extra, full_list):
    rc = create_cmd.execute(_create_args(*extra))

    out = capsys.readouterr().out
    assert rc == 1
    assert "WHERE_PIPE_SEPARATOR" in out
    assert f'--where-files "{full_list}"' in out
    assert "[DRY-RUN]" not in out


@pytest.mark.parametrize("value,files", [
    ("|", None),
    (" | | ", None),
    (None, ["|"]),
])
def test_set_where_pipe_without_any_path_suggests_no_command(ticket_md, capsys, value, files):
    before = ticket_md.read_bytes()
    args = argparse.Namespace(ticket_id=_TID, value=value, layer=None, files=files)

    rc = fields_mod.execute_set_where(args, "0.0.0")

    out = capsys.readouterr().out
    assert rc == 1
    assert ticket_md.read_bytes() == before
    assert "WHERE_PIPE_SEPARATOR" in out
    assert "ticket track set-where" not in out
    assert '--files ""' not in out
    assert "--files" in out


def test_create_pipe_without_any_path_suggests_no_command(seeded_repo_root, capsys):
    rc = create_cmd.execute(_create_args("--where-files", "|"))

    out = capsys.readouterr().out
    assert rc == 1
    assert "WHERE_PIPE_SEPARATOR" in out
    assert '--where-files ""' not in out


def test_set_where_pipe_command_keeps_layer_and_version(ticket_md, capsys):
    args = argparse.Namespace(
        ticket_id=_TID, value=None, layer="Domain Layer",
        files=["docs/a.md|docs/b.md"], version="0.0.0",
    )

    rc = fields_mod.execute_set_where(args, "0.0.0")

    assert rc == 1
    assert (
        f'ticket track set-where {_TID} --files "docs/a.md,docs/b.md" '
        '--layer "Domain Layer" --version 0.0.0'
    ) in capsys.readouterr().out


def test_create_pipe_command_keeps_where_layer_and_version(seeded_repo_root, capsys):
    rc = create_cmd.execute(_create_args(
        "--where-files", "docs/a.md|docs/b.md", "--where-layer", "Domain Layer",
    ))

    assert rc == 1
    assert (
        '--where-files "docs/a.md,docs/b.md" --where-layer "Domain Layer" --version 1.0.1'
    ) in capsys.readouterr().out


def test_create_comma_where_files_accepted(seeded_repo_root, capsys):
    rc = create_cmd.execute(_create_args("--where-files", "docs/a.md,docs/b.md"))

    out = capsys.readouterr().out
    assert rc == 0
    assert "WHERE_PIPE_SEPARATOR" not in out


def test_create_acceptance_pipe_still_splits(seeded_repo_root, capsys):
    rc = create_cmd.execute(
        _create_args("--where-files", "docs/a.md", "--acceptance", "甲|乙|丙")
    )

    out = capsys.readouterr().out
    assert rc == 0
    for item in ("甲", "乙", "丙"):
        assert f"     - {item}\n" in out
