"""pull 收入新版時處理遠端已刪除的檔（3.7.0-W1-155）。

只存在本地的檔分三類，依發佈庫歷史判定：
- 歷史上有這個路徑、且某一版的 blob 與本地相同 -> 遠端已刪、本地未改，刪除
- 歷史上有這個路徑、但沒有任何一版與本地相同 -> 遠端已刪、本地改過，保留並列出
- 歷史上沒有這個路徑 -> 本地自有檔，保留（原行為）
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import skill_sync.cli as cli_module  # noqa: E402
from skill_sync.cli import _git_blob_sha, cmd_pull  # noqa: E402


def _setup(tmp_path: Path, monkeypatch, history: dict[str, set[str]] | None):
    """本地與遠端共有 SKILL.md；history 為 None 表示歷史查詢失敗。"""
    skills_dir = tmp_path / "skills"
    target = skills_dir / "demo-skill"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("old")
    monkeypatch.setattr(cli_module, "get_skills_dir", lambda: skills_dir)

    scratch = tmp_path / "scratch"
    remote_skill = scratch / "repo" / "demo-skill"
    remote_skill.mkdir(parents=True)
    (remote_skill / "SKILL.md").write_text("new")

    @contextlib.contextmanager
    def _fixed():
        yield str(scratch)

    monkeypatch.setattr(cli_module.tempfile, "TemporaryDirectory", _fixed)
    monkeypatch.setattr(cli_module, "run_git", lambda args, cwd=None: None)

    def _history(repo_url, skill_name):
        if history is None:
            raise RuntimeError("clone failed")
        return history

    monkeypatch.setattr(cli_module, "_remote_path_blob_history", _history)
    return target


def _blob(text: str) -> str:
    return _git_blob_sha(text.encode("utf-8"))


def test_git_blob_sha_matches_git_hash_object():
    # `printf 'hello\n' | git hash-object --stdin`
    assert _git_blob_sha(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_pull_deletes_remote_deleted_file_unmodified_locally(tmp_path, monkeypatch):
    target = _setup(tmp_path, monkeypatch, {"references/old.md": {_blob("v1"), _blob("v2")}})
    (target / "references").mkdir()
    (target / "references" / "old.md").write_text("v2")

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert not (target / "references" / "old.md").exists()
    assert not (target / "references").exists()
    assert (target / "SKILL.md").read_text() == "new"


def test_pull_keeps_and_lists_remote_deleted_file_modified_locally(tmp_path, monkeypatch, capsys):
    target = _setup(tmp_path, monkeypatch, {"notes.md": {_blob("v1")}})
    (target / "notes.md").write_text("local edit")

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert (target / "notes.md").read_text() == "local edit"
    out = capsys.readouterr().out
    assert "notes.md" in out
    assert "modified locally" in out


def test_pull_keeps_local_only_file_never_in_remote_history(tmp_path, monkeypatch):
    target = _setup(tmp_path, monkeypatch, {"references/old.md": {_blob("v1")}})
    (target / "project-notes.md").write_text("mine")

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert (target / "project-notes.md").read_text() == "mine"


def test_pull_preview_lists_files_to_be_deleted(tmp_path, monkeypatch, capsys):
    target = _setup(tmp_path, monkeypatch, {"old.md": {_blob("v1")}})
    (target / "old.md").write_text("v1")
    monkeypatch.setattr("builtins.input", lambda *_: "n")

    try:
        cmd_pull(argparse.Namespace(name="demo-skill", force=False))
    except SystemExit:
        pass

    out = capsys.readouterr().out
    assert "[DEL" in out
    assert "- old.md" in out
    assert (target / "old.md").exists()


def test_pull_with_only_deletions_is_not_up_to_date(tmp_path, monkeypatch, capsys):
    target = _setup(tmp_path, monkeypatch, {"old.md": {_blob("v1")}})
    (target / "SKILL.md").write_text("new")
    (target / "old.md").write_text("v1")

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert not (target / "old.md").exists()
    assert "is up to date" not in capsys.readouterr().out
    assert cli_module._read_sync_base(target) == cli_module.compute_content_hash(target)


def test_pull_keeps_all_local_only_files_when_history_lookup_fails(tmp_path, monkeypatch, capsys):
    target = _setup(tmp_path, monkeypatch, None)
    (target / "old.md").write_text("v1")

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert (target / "old.md").exists()
    assert "could not" in capsys.readouterr().err


def test_parse_raw_log_from_real_git_history(tmp_path):
    """以真實 git 歷史驗證解析：新增、修改、刪除與非 ASCII 檔名（core.quotePath）。"""
    import subprocess

    from skill_sync.cli import _parse_raw_log_blobs

    repo = tmp_path / "repo"
    skill = repo / "demo-skill"
    skill.mkdir(parents=True)

    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=repo, check=True, capture_output=True,
        )

    git("init", "-q")
    (skill / "old.md").write_text("v1")
    (skill / "中文.md").write_text("c1")
    git("add", "-A")
    git("commit", "-qm", "add")
    (skill / "old.md").write_text("v2")
    git("commit", "-qam", "modify")
    (skill / "old.md").unlink()
    git("commit", "-qam", "delete")

    raw = subprocess.run(
        ["git", "-c", "core.quotePath=false", "log", "--raw", "--no-renames",
         "--no-abbrev", "--format=", "--", "demo-skill/"],
        cwd=repo, capture_output=True, text=True, check=True,
    ).stdout
    history = _parse_raw_log_blobs(raw, "demo-skill")

    assert history["old.md"] == {_blob("v1"), _blob("v2")}
    assert history["中文.md"] == {_blob("c1")}


def test_pull_never_deletes_ignored_or_excluded_paths_even_if_in_history(tmp_path, monkeypatch):
    """正向對照（E2）：排除路徑即使出現在發佈庫歷史且內容相同，也不得被刪。"""
    target = _setup(tmp_path, monkeypatch, {
        "project-integration/x.md": {_blob("p")},
        "notes/kept.md": {_blob("n")},
        "old.md": {_blob("v1")},
    })
    (target / "project-integration").mkdir()
    (target / "project-integration" / "x.md").write_text("p")
    (target / "notes").mkdir()
    (target / "notes" / ".skill-sync-ignore").write_text("")
    (target / "notes" / "kept.md").write_text("n")
    (target / "old.md").write_text("v1")

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert not (target / "old.md").exists()
    assert (target / "project-integration" / "x.md").exists()
    assert (target / "notes" / "kept.md").exists()


def test_pull_deletion_keeps_unrelated_empty_directories(tmp_path, monkeypatch):
    target = _setup(tmp_path, monkeypatch, {"old.md": {_blob("v1")}})
    (target / "old.md").write_text("v1")
    (target / "drafts").mkdir()

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert not (target / "old.md").exists()
    assert (target / "drafts").is_dir()


def test_history_not_queried_when_no_local_only_files(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, {})
    calls = []
    monkeypatch.setattr(
        cli_module, "_remote_path_blob_history", lambda *a: calls.append(a) or {}
    )

    cmd_pull(argparse.Namespace(name="demo-skill", force=True))

    assert calls == []
