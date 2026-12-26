"""接手標記（pending_commit）的寫入、合併、讀取失敗與位置。

正向對照：每個「不寫／不拋」的斷言同檔都有寫入成功的對照。
"""
import json
import subprocess
from pathlib import Path

import pytest

from ticket_system.lib import pending_commit

_TID = "0.0.0-W0-001"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """使用真實標記位置（git common dir），故清掉 conftest 的導向。"""
    monkeypatch.setattr(pending_commit, "_PENDING_DIR", None)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-a")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / f"{_TID}.md").write_text("v1\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def _write(repo: Path, paths=None, append=None, message="m1") -> bool:
    return pending_commit.write(
        _TID, paths or [str(repo / f"{_TID}.md")], message, append_lines=append
    )


def test_write_creates_marker_in_common_dir(repo):
    assert _write(repo, append={str(repo / "log.md"): "- line\n"}) is True
    marker = repo / ".git" / "ticket-pending" / f"{_TID}-commit.json"
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["ticket_id"] == _TID
    assert data["kind"] == "commit"
    assert Path(data["repo"]).resolve() == repo.resolve()
    assert data["paths"] == [str(repo / f"{_TID}.md")]
    assert data["append_lines"] == {str(repo / "log.md"): "- line\n"}
    assert data["message"] == "m1"
    assert data["session_id"] == "sess-a"
    assert data["created_at"]
    assert _git(repo, "status", "--porcelain") == ""


def test_same_ticket_merges_paths_and_lines(repo):
    log = str(repo / "log.md")
    _write(repo, append={log: "- line\n"})
    _write(repo, paths=[str(repo / f"{_TID}.md"), str(repo / "other.md")],
           append={log: "- line\n- second\n"}, message="m2")
    [(_, data)] = pending_commit.list_markers(cwd=str(repo))
    assert data["paths"] == [str(repo / f"{_TID}.md"), str(repo / "other.md")]
    assert data["append_lines"][log] == "- line\n- second\n"
    assert data["message"] == "m2"


def test_linked_worktree_shares_marker_dir(repo, tmp_path_factory):
    wt = tmp_path_factory.mktemp("wt") / "wt"
    _git(repo, "worktree", "add", "-q", str(wt), "-b", "side")
    assert _write(wt, paths=[str(wt / f"{_TID}.md")]) is True
    assert len(pending_commit.list_markers(cwd=str(repo))) == 1


def test_outside_repo_returns_false_with_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pending_commit, "_PENDING_DIR", None)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert pending_commit.write(_TID, [str(tmp_path / "a.md")], "m") is False
    assert "接手標記寫入失敗" in capsys.readouterr().err


def test_missing_directory_returns_false_with_stderr(repo, capsys):
    assert _write(repo, paths=[str(repo / "nope" / "a.md")]) is False
    assert "接手標記寫入失敗" in capsys.readouterr().err


def test_list_empty_when_dir_absent(repo):
    assert pending_commit.list_markers(cwd=str(repo)) == []


@pytest.mark.parametrize("content", ["", "{}", "not json", "[1]"])
def test_unreadable_marker_is_skipped_with_stderr(repo, capsys, content):
    _write(repo)
    bad = repo / ".git" / "ticket-pending" / "bad-commit.json"
    bad.write_text(content)
    markers = pending_commit.list_markers(cwd=str(repo))
    assert [d["ticket_id"] for _, d in markers] == [_TID]
    assert "bad-commit.json" in capsys.readouterr().err


def test_delete_removes_marker(repo):
    _write(repo)
    [(path, _)] = pending_commit.list_markers(cwd=str(repo))
    pending_commit.delete(path)
    assert pending_commit.list_markers(cwd=str(repo)) == []


def test_unrecorded_lines_drops_only_lines_already_in_head(repo):
    log = repo / "log.md"
    log.write_text("### d\n\n- old\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "log")
    strip = pending_commit.unrecorded_lines
    assert strip(str(repo), str(log), "- old\n") == ""
    assert strip(str(repo), str(log), "\n### d\n\n- old\n") == ""
    assert strip(str(repo), str(log), "- new\n") == "- new\n"
    assert strip(str(repo), str(log), "\n### d\n\n- new\n") == "- new\n"
    assert strip(str(repo), str(log), "\n### e\n\n- new\n") == "\n### e\n\n- new\n"
