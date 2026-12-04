"""version-release start 的殘留檢查：已合併的 worktree、孤兒分支、閘門快照。

三類各有安全判定，任一條件不成立只列出不清：
- worktree：領先 base 0、無未提交變更、所屬票為終態，三者同時成立才移除
- 無 worktree 的分支：領先 base 0 才以 git branch -d 刪除，git 拒刪時回報不中止
- 合併閘門快照：建立程序 pid 已不在才列為可清；回收路徑未定案，一律只列出

正向對照（E2）：pending 票剛開、領先 0 且無變更的 worktree 不被移除；pid 存活的
快照不列為可清。--dry-run 對照（E1）：同一批 fixture 傳與不傳，結果不同。
"""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import version_release as vr  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout


def _ticket(repo: Path, ticket_id: str, status: str) -> None:
    path = repo / "docs" / "work-logs" / "v1" / "tickets" / f"{ticket_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nid: {ticket_id}\nstatus: {status}\n---\n", encoding="utf-8")


def _dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def _fixture(tmp_path: Path) -> dict:
    repo = tmp_path / "proj"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("x", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")

    _ticket(repo, "1.0.0-W1-001", "completed")
    _ticket(repo, "1.0.0-W1-002", "pending")
    _ticket(repo, "1.0.0-W1-003", "completed")

    wts = tmp_path / "wts"
    done = wts / "done"
    _git(repo, "worktree", "add", "-q", "-b", "feat/1.0.0-W1-001", str(done))
    fresh = wts / "fresh"
    _git(repo, "worktree", "add", "-q", "-b", "feat/1.0.0-W1-002", str(fresh))
    dirty = wts / "dirty"
    _git(repo, "worktree", "add", "-q", "-b", "feat/1.0.0-W1-003", str(dirty))
    (dirty / "wip.txt").write_text("wip", encoding="utf-8")

    _git(repo, "branch", "orphan-merged")
    _git(repo, "branch", "orphan-ahead")
    ahead_wt = wts / "ahead-tmp"
    _git(repo, "worktree", "add", "-q", str(ahead_wt), "orphan-ahead")
    (ahead_wt / "n.txt").write_text("n", encoding="utf-8")
    _git(ahead_wt, "add", "n.txt")
    _git(ahead_wt, "commit", "-q", "-m", "ahead")
    _git(repo, "worktree", "remove", str(ahead_wt))

    snap_dir = repo / ".claude" / "worktrees"
    alive = snap_dir / f"merge-gate-aaaa11112222-{os.getpid()}"
    dead = snap_dir / f"merge-gate-bbbb33334444-{_dead_pid()}"
    _git(repo, "worktree", "add", "-q", "--detach", str(alive))
    _git(repo, "worktree", "add", "-q", "--detach", str(dead))

    return {"repo": repo, "done": done, "fresh": fresh, "dirty": dirty, "alive": alive, "dead": dead}


def _by_branch(items):
    return {item["branch"]: item for item in items}


def test_lists_three_categories_with_evidence(tmp_path):
    f = _fixture(tmp_path)
    residue = vr.collect_start_residue(f["repo"])

    worktrees = _by_branch(residue["worktrees"])
    assert set(worktrees) == {"feat/1.0.0-W1-001", "feat/1.0.0-W1-002", "feat/1.0.0-W1-003"}
    done = worktrees["feat/1.0.0-W1-001"]
    assert (done["ahead"], done["dirty"], done["ticket_status"]) == (0, 0, "completed")

    branches = _by_branch(residue["branches"])
    assert set(branches) == {"orphan-merged", "orphan-ahead"}
    assert branches["orphan-merged"]["ahead"] == 0
    assert branches["orphan-ahead"]["ahead"] == 1

    snapshots = {Path(s["path"]).name: s for s in residue["snapshots"]}
    assert len(snapshots) == 2


def test_worktree_removed_only_when_all_three_conditions_hold(tmp_path):
    f = _fixture(tmp_path)
    vr.apply_start_residue(f["repo"], vr.collect_start_residue(f["repo"]), dry_run=False)

    assert not f["done"].exists()
    assert f["dirty"].exists()
    branches = _git(f["repo"], "branch", "--format=%(refname:short)").split()
    assert "feat/1.0.0-W1-001" not in branches


def test_fresh_worktree_of_pending_ticket_is_kept(tmp_path):
    """E2 正向對照：領先 0、無變更，但票是 pending → 不移除。"""
    f = _fixture(tmp_path)
    residue = vr.collect_start_residue(f["repo"])
    fresh = _by_branch(residue["worktrees"])["feat/1.0.0-W1-002"]
    assert (fresh["ahead"], fresh["dirty"]) == (0, 0)
    assert fresh["removable"] is False
    assert "pending" in fresh["reason"]

    vr.apply_start_residue(f["repo"], residue, dry_run=False)
    assert f["fresh"].exists()


def test_orphan_branch_deleted_only_when_not_ahead(tmp_path):
    f = _fixture(tmp_path)
    vr.apply_start_residue(f["repo"], vr.collect_start_residue(f["repo"]), dry_run=False)
    branches = _git(f["repo"], "branch", "--format=%(refname:short)").split()
    assert "orphan-merged" not in branches
    assert "orphan-ahead" in branches


def test_git_refusal_is_reported_and_does_not_abort(tmp_path, monkeypatch):
    f = _fixture(tmp_path)
    monkeypatch.setattr(vr, "_delete_branch", lambda root, name: (False, "error: not fully merged"))
    lines = vr.apply_start_residue(f["repo"], vr.collect_start_residue(f["repo"]), dry_run=False)
    assert any("orphan-merged" in line and "not fully merged" in line for line in lines)
    assert not f["done"].exists()


def test_live_snapshot_is_not_cleanable(tmp_path):
    """E2 正向對照：建立程序 pid 存活的快照不列為可清。"""
    f = _fixture(tmp_path)
    snapshots = {Path(s["path"]).name: s for s in vr.collect_start_residue(f["repo"])["snapshots"]}
    assert snapshots[f["alive"].name]["pid_alive"] is True
    assert snapshots[f["alive"].name]["cleanable"] is False
    assert snapshots[f["dead"].name]["pid_alive"] is False
    assert snapshots[f["dead"].name]["cleanable"] is True


def test_snapshots_are_listed_not_removed(tmp_path):
    f = _fixture(tmp_path)
    vr.apply_start_residue(f["repo"], vr.collect_start_residue(f["repo"]), dry_run=False)
    assert f["dead"].exists() and f["alive"].exists()


def test_dry_run_lists_without_cleaning(tmp_path):
    """E1：同一批 fixture 傳與不傳 --dry-run，結果不同。"""
    f = _fixture(tmp_path)
    lines = vr.apply_start_residue(f["repo"], vr.collect_start_residue(f["repo"]), dry_run=True)
    assert f["done"].exists()
    assert "orphan-merged" in _git(f["repo"], "branch", "--format=%(refname:short)").split()
    assert any("feat/1.0.0-W1-001" in line for line in lines)

    vr.apply_start_residue(f["repo"], vr.collect_start_residue(f["repo"]), dry_run=False)
    assert not f["done"].exists()
