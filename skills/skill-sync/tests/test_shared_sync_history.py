"""同步基準改存 git common dir 共用歷史清單（3.7.0-W1-294）。

worktree 內 pull 記下的基準須在合併、清理 worktree 後仍可被 main 讀到，
main 報告才不把已收入的 skill 誤判為 CONFLICT。以真實 git repo 與 worktree 驗證。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skill_sync.cli import (  # noqa: E402
    SKILL_SYNC_BASE_MARKER,
    SYNC_HISTORY_MAX,
    _read_sync_base,
    _read_sync_history,
    _record_sync_base,
    _resolve_diverge_direction,
    _write_sync_base,
    compute_content_hash,
)

SKILL = "demo"


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd,
        capture_output=True,
        check=True,
    )


def _set_content(skill_dir: Path, text: str) -> str:
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(text)
    h = compute_content_hash(skill_dir)
    assert h is not None
    return h


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    main = tmp_path / "main"
    main.mkdir()
    _git("init", "-q", "-b", "main", cwd=main)
    (main / ".gitignore").write_text(f"{SKILL_SYNC_BASE_MARKER}\n")  # 與真實專案一致：標記不進 git
    _set_content(main / ".claude" / "skills" / SKILL, "v0")
    _git("add", ".", cwd=main)
    _git("commit", "-q", "-m", "init", cwd=main)
    linked = tmp_path / "linked"
    _git("worktree", "add", "-q", "-b", "feat", str(linked), cwd=main)
    return main.resolve(), linked.resolve()


def test_direction_history_rules():
    h = ["a", "b", "c"]
    assert _resolve_diverge_direction([], "x", "y") == "unknown"
    assert _resolve_diverge_direction(None, "x", "y") == "unknown"
    assert _resolve_diverge_direction(h, "a", "z") == "pull"
    assert _resolve_diverge_direction(h, "z", "c") == "unknown"
    assert _resolve_diverge_direction(h, "z", "c", "c") == "push"
    assert _resolve_diverge_direction(h, "a", "c") == "pull"
    assert _resolve_diverge_direction(h, "b", "a") == "conflict"
    # local 為最新一筆：沿用舊語意判 pull，遠端回退交 suspect-revert 檢查標示
    assert _resolve_diverge_direction(h, "c", "a") == "pull"
    assert _resolve_diverge_direction(h, "x", "y") == "unknown"
    assert _resolve_diverge_direction(h, "x", "y", "a") == "conflict"
    assert _resolve_diverge_direction("a", "a", "z") == "pull"


def test_worktree_pull_merge_cleanup_main_not_conflict(tmp_path):
    main, linked = _repo(tmp_path)
    main_skill = main / ".claude" / "skills" / SKILL
    wt_skill = linked / ".claude" / "skills" / SKILL
    v0 = compute_content_hash(main_skill)
    _record_sync_base(main_skill)

    # worktree 內 pull：內容前進到遠端 R，記下基準
    r = _set_content(wt_skill, "remote-r")
    _record_sync_base(wt_skill)

    # 合併前：main 本地 v0、遠端 r -> 應判 pull，不可判 push（防倒推）
    assert _resolve_diverge_direction(_read_sync_history(main_skill), v0, r) == "pull"

    _git("add", ".claude/skills", cwd=linked)
    _git("commit", "-q", "-m", "pull", cwd=linked)
    _git("merge", "-q", "feat", cwd=main)
    _git("worktree", "remove", "--force", str(linked), cwd=main)

    assert compute_content_hash(main_skill) == r
    # 遠端再前進到 r2：local(r) 在歷史、remote 不在 -> pull，不列 CONFLICT
    assert _resolve_diverge_direction(_read_sync_history(main_skill), r, "r2-hash") == "pull"
    assert _read_sync_history(main_skill)[-1] == r
    # main 自己的 per-checkout base 仍是舊值 v0，舊規則下此情境會判 conflict
    assert _read_sync_base(main_skill) == v0
    assert _resolve_diverge_direction(v0, r, "r2-hash") == "conflict"


def test_history_shared_and_per_checkout_base_both_written(tmp_path):
    main, linked = _repo(tmp_path)
    wt_skill = linked / ".claude" / "skills" / SKILL
    main_skill = main / ".claude" / "skills" / SKILL
    _write_sync_base(wt_skill, "h1")
    assert (wt_skill / SKILL_SYNC_BASE_MARKER).read_text().strip() == "h1"
    assert _read_sync_history(main_skill) == ["h1"]
    assert _read_sync_base(main_skill) is None  # per-checkout base 不跨 checkout


def test_parallel_checkouts_do_not_judge_push(tmp_path):
    """A 從 R2 改出 L'（未推），B pull 了 R3 寫進共用清單：A 不得判 push。"""
    main, linked = _repo(tmp_path)
    a = main / ".claude" / "skills" / SKILL
    b = linked / ".claude" / "skills" / SKILL
    _write_sync_base(a, "R2")
    _write_sync_base(b, "R3")
    hist = _read_sync_history(a)
    assert "R3" in hist
    # A 無 per-checkout base 時：unknown
    (a / SKILL_SYNC_BASE_MARKER).unlink()
    assert _resolve_diverge_direction(_read_sync_history(a), "Lp", "R3", _read_sync_base(a)) == "unknown"
    # A 有 base=R2 時：conflict
    (a / SKILL_SYNC_BASE_MARKER).write_text("R2\n")
    assert _resolve_diverge_direction(_read_sync_history(a), "Lp", "R3", _read_sync_base(a)) == "conflict"
    # local 不在清單、remote 等於自己的 base：仍為 push
    assert _resolve_diverge_direction(_read_sync_history(a), "Lp", "R2", _read_sync_base(a)) == "push"


def test_legacy_marker_migrates_as_oldest(tmp_path):
    main, _ = _repo(tmp_path)
    skill = main / ".claude" / "skills" / SKILL
    (skill / SKILL_SYNC_BASE_MARKER).write_text("old\n")
    assert _read_sync_history(skill) == ["old"]
    _write_sync_base(skill, "new")
    assert _read_sync_history(skill) == ["old", "new"]
    assert _resolve_diverge_direction(_read_sync_history(skill), "old", "new") == "pull"


def test_history_dedup_keeps_last_and_caps(tmp_path):
    main, _ = _repo(tmp_path)
    skill = main / ".claude" / "skills" / SKILL
    _write_sync_base(skill, "a")
    _write_sync_base(skill, "b")
    _write_sync_base(skill, "a")
    assert _read_sync_history(skill) == ["b", "a"]
    for i in range(SYNC_HISTORY_MAX + 5):
        _write_sync_base(skill, f"h{i}")
    assert len(_read_sync_history(skill)) == SYNC_HISTORY_MAX


def test_non_git_falls_back_to_marker_file(tmp_path):
    skill = tmp_path / "plain" / SKILL
    skill.mkdir(parents=True)
    _write_sync_base(skill, "z")
    assert (skill / SKILL_SYNC_BASE_MARKER).read_text().strip() == "z"
    assert _read_sync_base(skill) == "z"
