"""sync-claude-pull.py --commit-delta：consumer main 提交含 core .py 的 delta（issue #168）。

問題：3.9.0 主 checkout 守衛拒絕 main 上的 core .py 一般提交，sync-pull 收尾
整批提交無路可走。修法：子命令在暫時 worktree 提交 delta，再以 merge --no-ff
帶入 main（MERGE_HEAD 存在時守衛既有豁免）。

測試以 tmp_path 建立暫時 repo，並把真實 git-ref-transaction-content-guard
掛成該 repo 的 reference-transaction hook，不動本 repo 的 git 狀態。
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_commit_delta", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_commit_delta"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

_GUARD = Path(__file__).resolve().parents[2] / "hooks" / "git-ref-transaction-content-guard.py"
_CORE_PY = ".claude/hooks/sample_hook.py"
_LIB_PY = ".claude/lib/sample_lib.py"


def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        capture_output=True, text=True, check=check,
    )


def _write(root: Path, rel: str, text: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "consumer"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    # 守衛寫的 hook-logs 在 consumer 端屬忽略路徑；不排除會被當成未追蹤的 delta
    _write(root, ".git/info/exclude", ".claude/hook-logs/\n")
    _write(root, _CORE_PY, "VALUE = 1\n")
    _write(root, ".claude/sync-base.json", '{"last_synced_base_sha": "aaa"}\n')
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    # 把真實守衛掛成本 repo 的 reference-transaction hook
    hook = root / ".git" / "hooks" / "reference-transaction"
    hook.write_text(f'#!/bin/sh\nexec uv run --quiet --script "{_GUARD}" "$@"\n')
    hook.chmod(0o755)
    return root


def _make_delta(root: Path) -> None:
    _write(root, _CORE_PY, "VALUE = 2\n")
    _write(root, _LIB_PY, "NEW = True\n")
    _write(root, ".claude/sync-base.json", '{"last_synced_base_sha": "bbb"}\n')


def test_plain_core_py_commit_on_main_still_blocked(repo: Path) -> None:
    """正向對照：一般 core .py 提交在 main 仍被守衛擋下。"""
    _make_delta(repo)
    _git(repo, "add", "-A")
    result = _git(repo, "commit", "-q", "-m", "plain", check=False)
    assert result.returncode != 0, "守衛未生效，對照組失去鑑別力"


def test_commit_delta_lands_core_py_on_main(repo: Path) -> None:
    _make_delta(repo)
    before = _git(repo, "rev-parse", "HEAD").stdout.strip()
    rc = pull.commit_delta(repo, "abc1234")
    assert rc == 0
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert head != before
    parents = _git(repo, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 3, "應為 merge commit（兩個 parent）"
    assert "chore(sync)" in _git(repo, "log", "-1", "--format=%s").stdout
    assert (repo / _LIB_PY).read_text() == "NEW = True\n"
    # 守衛自己寫的 hook-logs 不屬 delta，排除後工作樹應乾淨
    dirty = [l for l in _git(repo, "status", "--porcelain").stdout.splitlines() if "hook-logs" not in l]
    assert dirty == []
    assert _git(repo, "stash", "list").stdout.strip() == ""
    assert _git(repo, "branch", "--list", "chore/sync-*").stdout.strip() == ""
    assert len(_git(repo, "worktree", "list").stdout.strip().splitlines()) == 1


def test_commit_delta_no_changes_is_noop(repo: Path) -> None:
    before = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert pull.commit_delta(repo, "abc1234") == 0
    assert _git(repo, "rev-parse", "HEAD").stdout.strip() == before


def test_commit_delta_lands_skill_only_py_on_main(repo: Path) -> None:
    skill_py = ".claude/skills/x/y.py"
    _write(repo, skill_py, "VALUE = 1\n")
    _git(repo, "add", "--", skill_py)
    plain = _git(repo, "commit", "-q", "-m", "plain", check=False)
    assert plain.returncode != 0, "守衛未擋下 skill .py 的一般提交"
    assert pull.commit_delta(repo, "abc1234") == 0
    assert _head_changes(repo) == {f"A\t{skill_py}"}
    _assert_clean_landing(repo)


def test_commit_delta_ignores_non_claude_changes(repo: Path) -> None:
    _make_delta(repo)
    _write(repo, "other.txt", "unrelated\n")
    assert pull.commit_delta(repo, "abc1234") == 0
    assert (repo / "other.txt").exists()
    assert "other.txt" in _git(repo, "status", "--porcelain").stdout


def test_parse_args_commit_delta() -> None:
    assert pull.parse_args(["--commit-delta"]).commit_delta is True
    assert pull.parse_args([]).commit_delta is False


_OLD_PY = ".claude/lib/old_lib.py"


def _commit_old_lib(root: Path) -> None:
    """預先提交一個供刪除情境使用的檔案（以 .claude/ 下的非 core 路徑繞過守衛）。"""
    _write(root, ".claude/notes.md", "old\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "notes")


def _head(root: Path) -> str:
    return _git(root, "rev-parse", "HEAD").stdout.strip()


def _head_changes(root: Path) -> set[str]:
    out = _git(root, "diff", "--name-status", "--no-renames", "HEAD^1", "HEAD").stdout
    return {line for line in out.splitlines() if "hook-logs" not in line}


_EXPECTED_CHANGES = {
    f"M\t{_CORE_PY}",
    f"A\t{_LIB_PY}",
    "M\t.claude/sync-base.json",
    "D\t.claude/notes.md",
}


def _assert_clean_landing(root: Path) -> None:
    dirty = [l for l in _git(root, "status", "--porcelain").stdout.splitlines() if "hook-logs" not in l]
    assert dirty == []
    assert _git(root, "stash", "list").stdout.strip() == ""
    assert _git(root, "branch", "--list", "chore/sync-*").stdout.strip() == ""


def test_commit_delta_with_all_delta_staged(repo: Path) -> None:
    _commit_old_lib(repo)
    _make_delta(repo)
    (repo / ".claude/notes.md").unlink()
    _git(repo, "add", "-A", "--", _CORE_PY, _LIB_PY, ".claude/sync-base.json", ".claude/notes.md")
    before = _head(repo)
    assert pull.commit_delta(repo, "abc1234") == 0
    assert _head(repo) != before
    assert _head_changes(repo) == _EXPECTED_CHANGES
    _assert_clean_landing(repo)


def test_commit_delta_with_partially_staged_delta(repo: Path) -> None:
    _commit_old_lib(repo)
    _make_delta(repo)
    (repo / ".claude/notes.md").unlink()
    _git(repo, "add", "--", _CORE_PY, ".claude/notes.md")
    assert pull.commit_delta(repo, "abc1234") == 0
    assert _head_changes(repo) == _EXPECTED_CHANGES
    _assert_clean_landing(repo)


@pytest.mark.parametrize("stage_delta", [True, False])
def test_commit_delta_stops_on_staged_non_claude_change(
    repo: Path, stage_delta: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    _make_delta(repo)
    if stage_delta:
        _git(repo, "add", "--", ".claude")
    _write(repo, "other.txt", "unrelated\n")
    _git(repo, "add", "other.txt")
    before_head = _head(repo)
    before_index = _git(repo, "write-tree").stdout.strip()
    assert pull.commit_delta(repo, "abc1234") == 1
    assert "other.txt" in capsys.readouterr().out
    assert _head(repo) == before_head
    assert _git(repo, "write-tree").stdout.strip() == before_index
    assert _git(repo, "stash", "list").stdout.strip() == ""
    assert _git(repo, "branch", "--list", "chore/sync-*").stdout.strip() == ""
    assert len(_git(repo, "worktree", "list").stdout.strip().splitlines()) == 1
