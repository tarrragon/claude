"""adopt 子命令：暫存區 clone 框架、導入前偵測既有 .claude/ 與 CLAUDE.md.

source 一律用本地 fixture git repo，不連網。
"""

import subprocess
import sys
from pathlib import Path

import pytest

from project_init.commands import adopt
from project_init.commands.adopt import (
    EXIT_CONFLICT,
    EXIT_ERROR,
    EXIT_OK,
    classify,
    run_adopt,
)


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_framework(tmp_path: Path) -> Path:
    repo = tmp_path / "framework"
    repo.mkdir()
    _git("init", "-q", cwd=repo)
    _write(repo / ".claude" / "rules" / "a.md", "framework a\n")
    _write(repo / ".claude" / "settings.json", '{"fw": 1}\n')
    _write(repo / "CLAUDE.md", "framework claude\n")
    _git("add", "-A", cwd=repo)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init", cwd=repo)
    return repo


def _make_project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    return project


def test_conflict_aborts_and_lists_diff(tmp_path, capsys):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    _write(project / ".claude" / "rules" / "a.md", "project a\n")
    _write(project / ".claude" / "rules" / "mine.md", "custom\n")

    code = run_adopt(project, str(fw))

    out = capsys.readouterr().out
    assert code == EXIT_CONFLICT
    assert "rules/a.md" in out
    assert "-project a" in out and "+framework a" in out
    assert "rules/mine.md" in out  # 自訂檔列入報告
    # 中止：不得寫入框架其他檔，也不得覆寫衝突檔
    assert (project / ".claude" / "rules" / "a.md").read_text(encoding="utf-8") == "project a\n"
    assert not (project / ".claude" / "settings.json").exists()


def test_existing_root_claude_md_differs_aborts(tmp_path, capsys):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    _write(project / "CLAUDE.md", "project claude\n")

    code = run_adopt(project, str(fw))

    assert code == EXIT_CONFLICT
    assert "CLAUDE.md" in capsys.readouterr().out
    assert (project / "CLAUDE.md").read_text(encoding="utf-8") == "project claude\n"


def test_settings_same_name_is_reported_as_settings(tmp_path):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    _write(project / ".claude" / "settings.json", '{"mine": 1}\n')

    report = classify(project, fw)

    assert report.settings == [".claude/settings.json"]
    assert ".claude/settings.json" not in report.conflicts


def test_no_existing_claude_dir_adopts_directly(tmp_path):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)

    code = run_adopt(project, str(fw))

    assert code == EXIT_OK
    assert (project / ".claude" / "rules" / "a.md").read_text(encoding="utf-8") == "framework a\n"
    assert (project / ".claude" / "settings.json").exists()
    assert not (project / ".git").exists()  # 不帶入框架 .git


def test_custom_only_files_do_not_block_and_are_kept(tmp_path):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    _write(project / ".claude" / "rules" / "mine.md", "custom\n")

    code = run_adopt(project, str(fw))

    assert code == EXIT_OK
    assert (project / ".claude" / "rules" / "mine.md").read_text(encoding="utf-8") == "custom\n"
    assert (project / ".claude" / "rules" / "a.md").exists()


def test_clone_failure_returns_nonzero(tmp_path, capsys):
    project = _make_project(tmp_path)

    code = run_adopt(project, str(tmp_path / "does-not-exist"))

    assert code not in (EXIT_OK, EXIT_CONFLICT)
    assert capsys.readouterr().err


def _load_preserve(claude_dir: Path) -> set[str]:
    lib_dir = Path(__file__).resolve().parents[3] / "lib"
    sys.path.insert(0, str(lib_dir))
    try:
        from sync_pull_preserve import load_preserve_list
    finally:
        sys.path.remove(str(lib_dir))
    return load_preserve_list(claude_dir)


def test_custom_files_registered_in_sync_preserve(tmp_path, capsys):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    _write(project / ".claude" / "rules" / "mine.md", "custom\n")
    _write(project / ".claude" / "commands" / "my-cmd.md", "cmd\n")

    code = run_adopt(project, str(fw))

    assert code == EXIT_OK
    preserve = _load_preserve(project / ".claude")
    # 正向對照：自訂檔在 preserve 集合內，框架檔不在
    assert {"rules/mine.md", "commands/my-cmd.md"} <= preserve
    assert "rules/a.md" not in preserve
    assert (project / ".claude" / "rules" / "mine.md").read_text(encoding="utf-8") == "custom\n"
    assert "rules/mine.md" in capsys.readouterr().out


def test_existing_preserve_entries_are_merged(tmp_path):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    _write(project / ".claude" / "sync-preserve.yaml", "preserve:\n  - old/keep.md\n")
    _write(project / ".claude" / "rules" / "mine.md", "custom\n")

    code = run_adopt(project, str(fw))

    assert code == EXIT_OK
    assert _load_preserve(project / ".claude") == {"old/keep.md", "rules/mine.md"}


def test_no_custom_files_writes_no_preserve(tmp_path):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)

    run_adopt(project, str(fw))

    assert not (project / ".claude" / "sync-preserve.yaml").exists()


def _run_with_preserve(tmp_path: Path, content: bytes, *, custom: bool = True):
    """以指定的既有 sync-preserve.yaml 內容執行導入，回傳 (結束碼, 專案路徑)."""
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    (project / ".claude").mkdir()
    (project / ".claude" / "sync-preserve.yaml").write_bytes(content)
    if custom:
        _write(project / ".claude" / "rules" / "mine.md", "custom\n")
    return run_adopt(project, str(fw)), project


def _assert_aborted(project: Path, err: str) -> None:
    assert "[adopt] 無法解析 .claude/sync-preserve.yaml" in err
    assert "未做任何變更" in err
    assert not (project / ".claude" / "rules" / "a.md").exists()
    assert not (project / ".claude" / "settings.json").exists()
    assert not (project / "CLAUDE.md").exists()


def test_inline_flow_preserve_entries_are_kept(tmp_path):
    code, project = _run_with_preserve(tmp_path, b"preserve: [a.md, skills/x/b.md]\n")

    assert code == EXIT_OK
    assert _load_preserve(project / ".claude") == {"a.md", "skills/x/b.md", "rules/mine.md"}


def test_entries_needing_quotes_survive_rewrite(tmp_path):
    content = b'preserve:\n  - "*x.md"\n  - "a # b.md"\n  - "123"\n  - "c.md"  # note\n'

    code, project = _run_with_preserve(tmp_path, content)

    assert code == EXIT_OK
    assert _load_preserve(project / ".claude") == {
        "*x.md",
        "a # b.md",
        "123",
        "c.md",
        "rules/mine.md",
    }


def test_invalid_date_like_entry_survives_rewrite(tmp_path):
    # 形似日期但數值不合法：不加引號時 yaml.safe_load 拋 ValueError，非 YAMLError
    code, project = _run_with_preserve(tmp_path, b'preserve:\n  - "2001-99-99"\n')

    assert code == EXIT_OK
    assert _load_preserve(project / ".claude") == {"2001-99-99", "rules/mine.md"}


@pytest.mark.parametrize(
    "content",
    [b"", b"# only comment\n", b"preserve: []\n"],
    ids=["empty-file", "comment-only", "empty-list"],
)
def test_empty_preserve_is_accepted(tmp_path, content):
    code, project = _run_with_preserve(tmp_path, content)

    assert code == EXIT_OK
    assert _load_preserve(project / ".claude") == {"rules/mine.md"}


@pytest.mark.parametrize(
    "content",
    [
        b"preserve: a.md\n",
        b"preserve:\n",
        b"preserve:\n  - {a: b}\n",
        b"preserve:\n  - 123\n",
        b"preserve: [a.md\n",
        b"other: 1\n",
        b"preserve:\n  - \xff.md\n",
    ],
    ids=["string", "null", "mapping-item", "number-item", "syntax", "no-key", "non-utf8"],
)
def test_unparsable_preserve_aborts_before_install(tmp_path, capsys, content):
    code, project = _run_with_preserve(tmp_path, content)

    assert code == EXIT_ERROR
    assert (project / ".claude" / "sync-preserve.yaml").read_bytes() == content
    _assert_aborted(project, capsys.readouterr().err)


def test_unparsable_preserve_aborts_without_custom_files(tmp_path, capsys):
    code, project = _run_with_preserve(tmp_path, b"preserve: a.md\n", custom=False)

    assert code == EXIT_ERROR
    _assert_aborted(project, capsys.readouterr().err)


def test_unreadable_preserve_aborts_before_install(tmp_path, capsys):
    fw = _make_framework(tmp_path)
    project = _make_project(tmp_path)
    (project / ".claude" / "sync-preserve.yaml").mkdir(parents=True)

    code = run_adopt(project, str(fw))

    assert code == EXIT_ERROR
    _assert_aborted(project, capsys.readouterr().err)


def test_unloadable_shared_parser_aborts_before_install(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(adopt, "PRESERVE_MODULE_PATH", tmp_path / "missing.py")
    content = b"preserve:\n  - old.md\n"

    code, project = _run_with_preserve(tmp_path, content)

    assert code == EXIT_ERROR
    assert (project / ".claude" / "sync-preserve.yaml").read_bytes() == content
    _assert_aborted(project, capsys.readouterr().err)
