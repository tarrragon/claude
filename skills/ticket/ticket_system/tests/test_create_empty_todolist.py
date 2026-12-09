"""3.8.1-W1-004：todolist.yaml 為空檔或只有註解時，ticket create 不拋例外（#55 觀測）。"""
import argparse
import io
from contextlib import redirect_stderr, redirect_stdout

import pytest

from ticket_system.commands import create as create_cmd
from ticket_system.lib import version as version_lib


def _make_root(tmp_path_factory, monkeypatch, todolist_text):
    root = tmp_path_factory.mktemp("todolist-root")
    (root / "docs" / "work-logs").mkdir(parents=True, exist_ok=True)
    (root / "CLAUDE.md").write_text("# CLAUDE.md\n", encoding="utf-8")
    (root / "docs" / "todolist.yaml").write_text(todolist_text, encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return root


def _args():
    return argparse.Namespace(
        version=None, wave=1, seq=None, action="修正", target="空 todolist",
        title=None, type="ADJ", priority=None, who=None, what=None, when=None,
        where_layer=None, where_files=None, why="重現", how_type=None,
        how_strategy=None, parent=None, source_ticket=None, blocked_by=None,
        related_to=None, acceptance=None, decision_tree_entry=None,
        decision_tree_decision=None, decision_tree_rationale=None,
        quiet=False, verbose=False, json_output=False, force=False,
    )


def _run():
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = create_cmd.execute(_args())
    except SystemExit as exc:
        code = exc.code
    return out.getvalue() + err.getvalue(), code


@pytest.mark.parametrize("content", ["", "# 尚未登記任何版本\n"], ids=["zero-byte", "comment-only"])
def test_create_does_not_raise_on_empty_todolist(tmp_path_factory, monkeypatch, content):
    _make_root(tmp_path_factory, monkeypatch, content)
    output, code = _run()
    assert code == 1
    assert "AttributeError" not in output
    assert "errno: VERSION_NOT_DETECTED" in output


@pytest.mark.parametrize("content", ["", "# 只有註解\n"], ids=["zero-byte", "comment-only"])
def test_version_readers_tolerate_empty_todolist(tmp_path_factory, monkeypatch, content):
    _make_root(tmp_path_factory, monkeypatch, content)
    assert version_lib.suggest_version_for_ticket("IMP", "實作") is None
    assert version_lib.get_active_versions() == []
    assert version_lib.is_version_registered("3.8.1") is False
    assert version_lib.is_version_scope_frozen("3.8.1") is False
    assert version_lib.find_open_successor("3.8.1") is None


def test_suggest_version_unchanged_when_versions_exist(tmp_path_factory, monkeypatch):
    todolist = (
        "versions:\n"
        "  - version: '3.8.0'\n"
        "    status: completed\n"
        "  - version: '3.8.1'\n"
        "    status: active\n"
    )
    _make_root(tmp_path_factory, monkeypatch, todolist)
    assert version_lib.get_active_versions() == ["v3.8.1"]
    assert version_lib.is_version_registered("3.8.1") is True
    suggestion = version_lib.suggest_version_for_ticket("ADJ", "修正")
    assert suggestion is not None
