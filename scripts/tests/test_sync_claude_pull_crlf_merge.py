"""sync-claude-pull three_way_merge_file 的 CRLF 工作區處理（tarrragon/claude#158）。"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_crlf", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_crlf"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

BASE = b"line1\nline2\nline3\n"
UP_MOD = b"line1\nline2 changed\nline3\n"


def _crlf(b: bytes) -> bytes:
    return b.replace(b"\n", b"\r\n")


def _merge(tmp_path, base, local, upstream):
    lp = up = None
    if local is not None:
        lp = tmp_path / "local.txt"
        lp.write_bytes(local)
    if upstream is not None:
        up = tmp_path / "up.txt"
        up.write_bytes(upstream)
    return pull.three_way_merge_file(base, lp, up)


def test_crlf_only_upstream_modified_takes_upstream(tmp_path):
    merged, conflict = _merge(tmp_path, BASE, _crlf(BASE), UP_MOD)
    assert not conflict
    assert merged == _crlf(UP_MOD)


def test_crlf_only_upstream_deleted_follows_delete(tmp_path):
    assert _merge(tmp_path, BASE, _crlf(BASE), None) == (None, False)


def test_lf_control_unchanged(tmp_path):
    assert _merge(tmp_path, BASE, BASE, UP_MOD) == (UP_MOD, False)
    assert _merge(tmp_path, BASE, BASE, None) == (None, False)


def test_crlf_with_real_local_edit_retained_on_delete(tmp_path):
    local = _crlf(b"line1\nmine\nline3\n")
    assert _merge(tmp_path, BASE, local, None) == (local, False)


def test_crlf_with_real_local_edit_merges_non_overlapping(tmp_path):
    base = b"a\nb\nc\nd\ne\n"
    local = _crlf(b"A\nb\nc\nd\ne\n")
    upstream = b"a\nb\nc\nd\nE\n"
    merged, conflict = _merge(tmp_path, base, local, upstream)
    assert not conflict
    assert merged == _crlf(b"A\nb\nc\nd\nE\n")


def test_crlf_real_conflict_still_conflicts(tmp_path):
    local = _crlf(b"line1\nmine\nline3\n")
    _, conflict = _merge(tmp_path, BASE, local, UP_MOD)
    assert conflict


def test_mixed_newlines_lone_lf_not_converted(tmp_path):
    base = b"a\nb\nc\nd\ne\n"
    local = b"A\r\nb\nc\nd\ne\n"
    upstream = b"a\nb\nc\nd\nE\n"
    merged, conflict = _merge(tmp_path, base, local, upstream)
    assert not conflict
    assert merged == b"A\r\nb\nc\nd\nE\n"


def test_mixed_vs_pure_crlf_positive_control(tmp_path):
    # 正向對照：純 CRLF 仍還原為 CRLF，混用檔不轉換
    base = b"a\nb\nc\nd\ne\n"
    upstream = b"a\nb\nc\nd\nE\n"
    pure, _ = _merge(tmp_path, base, _crlf(base), upstream)
    mixed, _ = _merge(tmp_path, base, b"a\r\nb\nc\nd\ne\n", upstream)
    assert pure == _crlf(upstream)
    assert mixed == b"a\r\nb\nc\nd\nE\n"


def test_binary_with_nul_not_treated_as_crlf_checkout(tmp_path):
    base = b"\x00a\nb\n"
    upstream = b"\x00a\nB\n"
    merged, _ = _merge(tmp_path, base, _crlf(base), upstream)
    assert merged != _crlf(upstream)


def _git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    assert result.returncode == 0, f"{args}: {result.stderr}"
    return result.stdout.strip()


@pytest.fixture
def autocrlf_upstream(tmp_path, monkeypatch):
    """本地上游 repo（base 與 head 兩個 commit），之後以系統層 core.autocrlf=true 執行。

    用 GIT_CONFIG_SYSTEM 而非 GIT_CONFIG_COUNT：後者屬命令層級，優先於
    clone -c 寫入的 repo 設定，模擬不到系統層的情境。
    """
    src = tmp_path / "upstream"
    _git("init", "-q", str(src))
    for key, value in (
        ("user.email", "f@x"),
        ("user.name", "f"),
        ("core.autocrlf", "false"),
        ("uploadpack.allowFilter", "true"),
    ):
        _git("-C", str(src), "config", key, value)
    (src / ".claude").mkdir()
    (src / ".claude" / "a.md").write_bytes(BASE)
    _git("-C", str(src), "add", "-A")
    _git("-C", str(src), "commit", "-qm", "base")
    base_sha = _git("-C", str(src), "rev-parse", "HEAD")
    (src / ".claude" / "a.md").write_bytes(UP_MOD)
    _git("-C", str(src), "commit", "-qam", "head")

    system_config = tmp_path / "system.gitconfig"
    system_config.write_text("[core]\n\tautocrlf = true\n")
    for name in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_NOSYSTEM"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(system_config))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(
        sys.modules["lib.sync_pull_merge"], "REPO_URL", "file://" + str(src)
    )
    return base_sha


def _fail_partial_clone(monkeypatch) -> list[list[str]]:
    """讓帶 --filter 的 clone 失敗，回傳實際被攔下的命令。"""
    real_run = subprocess.run
    blocked: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        if "--filter=blob:none" in cmd:
            blocked.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, "", "filter unsupported")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_run)
    return blocked


@pytest.mark.parametrize("fallback", [False, True], ids=["partial", "full"])
def test_clone_repo_worktree_has_no_cr_under_autocrlf(
    autocrlf_upstream, tmp_path, monkeypatch, fallback
):
    blocked = _fail_partial_clone(monkeypatch) if fallback else []
    clone = tmp_path / "clone"
    pull.clone_repo(clone)
    assert bool(blocked) is fallback
    assert (clone / ".claude" / "a.md").read_bytes() == UP_MOD


def test_crlf_local_equal_to_base_not_conflict_under_autocrlf(
    autocrlf_upstream, tmp_path
):
    clone = tmp_path / "clone"
    pull.clone_repo(clone)
    local = tmp_path / "local.md"
    local.write_bytes(_crlf(BASE))
    base = pull._read_upstream_blob(clone, autocrlf_upstream, ".claude/a.md")
    merged, conflict = pull.three_way_merge_file(base, local, clone / ".claude" / "a.md")
    assert not conflict
    assert merged == _crlf(UP_MOD)
