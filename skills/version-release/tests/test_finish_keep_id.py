"""
finish 前移端到端（3.9.0-W1-001.3）：migrate 不發新 ID，前移後票號不變。

以本 checkout 的 ticket CLI 實跑（`uv run --project <ticket skill>`），只把 finish 組出的
`ticket migrate ...` 命令的執行檔換成這個 CLI；命令列本身由 version_release 組裝，
舊介面（目標票號、--reserve-id）在新 CLI 下會 rc 非 0，使前移失敗。
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import version_release as vr  # noqa: E402

TICKET_SKILL = Path(__file__).resolve().parents[2] / "ticket"
SRC_VERSION = "0.1.0"
DST_VERSION = "0.1.1"
PARENT = "0.1.0-W1-001"
CHILD = "0.1.0-W1-001.1"

pytestmark = pytest.mark.skipif(
    shutil.which("uv") is None or not TICKET_SKILL.exists(), reason="需要 uv 與 ticket skill"
)


def _tickets_dir(root: Path, version: str) -> Path:
    major, minor, _ = version.split(".")
    return root / "docs" / "work-logs" / f"v{major}" / f"v{major}.{minor}" / f"v{version}" / "tickets"


def _write_ticket(root: Path, ticket_id: str, **extra) -> Path:
    path = _tickets_dir(root, SRC_VERSION) / f"{ticket_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---", f"id: {ticket_id}", "title: t", "type: IMP", "status: pending",
             f"version: {SRC_VERSION}", "wave: 1"]
    lines += [f"{key}: {value}" for key, value in extra.items()]
    path.write_text("\n".join(lines + ["---", "", "# Body", ""]), encoding="utf-8")
    return path


def _frontmatter_version(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("version:"):
            return line.split(":", 1)[1].strip()
    return ""


def _real_cli_run(root: Path):
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd and cmd[0] == "ticket":
            cmd = ["uv", "run", "--quiet", "--project", str(TICKET_SKILL), "ticket", *cmd[1:]]
            kwargs["cwd"] = str(root)
            kwargs["env"] = {**os.environ, "CLAUDE_PROJECT_DIR": str(root),
                             "TICKET_SYSTEM_TEST_ISOLATION": "1"}
        return real_run(cmd, *args, **kwargs)

    return run


def test_finish_overflow_keeps_ids_and_moves_files(tmp_path):
    parent = _write_ticket(tmp_path, PARENT, children=f"[{CHILD}]")
    child = _write_ticket(tmp_path, CHILD, parent_id=PARENT)
    (tmp_path / "docs" / "todolist.yaml").write_text(
        f"versions:\n  - version: {SRC_VERSION}\n    status: active\n"
        f"  - version: {DST_VERSION}\n    status: planned\n", encoding="utf-8")
    config = dict(vr.DEFAULT_VERSION_RELEASE_CONFIG)

    with patch.object(vr, "get_project_root", return_value=tmp_path), \
            patch.object(vr, "load_version_release_config", return_value=config), \
            patch.object(vr.subprocess, "run", side_effect=_real_cli_run(tmp_path)):
        ok = vr.migrate_overflow_tickets(SRC_VERSION)

    dst = _tickets_dir(tmp_path, DST_VERSION)
    assert ok is True
    for ticket_id in (PARENT, CHILD):
        moved = dst / f"{ticket_id}.md"
        assert moved.exists(), f"{ticket_id} 未搬到目標版本目錄"
        assert _frontmatter_version(moved) == DST_VERSION
        assert f"id: {ticket_id}" in moved.read_text(encoding="utf-8")
    assert not parent.exists() and not child.exists()
    assert not (dst / "0.1.1-W1-001.md").exists()  # 沒有發新號


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout


def test_full_finish_flow_forwards_pending_tickets_with_ids_unchanged(tmp_path, capsys):
    """完整 finish（vr.main）：凍結版本、2 張 pending 票（父子）觸發前移，真的搬檔。

    fixture 無 remote，Step 3 的 git pull 會失敗使 rc 非 0；本測試只斷言前移步驟
    （Step 0）與其落地結果，不斷言整體 rc。
    """
    root = tmp_path.resolve()  # macOS tmp 為 /var -> /private/var 符號連結，git 以真實路徑比對
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "pubspec.yaml").write_text("name: s\nversion: 0.1.0\n", encoding="utf-8")
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## [0.1.0] - 2026-09-01\n\nx\n",
                                       encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "todolist.yaml").write_text(
        'versions:\n  - version: "0.1.0"\n    status: active\n    scope: frozen\n'
        '  - version: "0.1.1"\n    status: planned\n', encoding="utf-8")
    parent = _write_ticket(root, PARENT, children=f"[{CHILD}]")
    child = _write_ticket(root, CHILD, parent_id=PARENT)
    (_tickets_dir(root, SRC_VERSION).parent / "v0.1.0-main.md").write_text("# main\n",
                                                                           encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "seed")

    os.environ["CLAUDE_PROJECT_DIR"] = str(root)
    try:
        with patch.object(vr, "get_project_root", return_value=root), \
                patch.object(vr.subprocess, "run", side_effect=_real_cli_run(root)), \
                patch.object(sys, "argv", ["version_release", "finish", "--version",
                                           SRC_VERSION]):
            vr.main()
    finally:
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    out = capsys.readouterr().out
    dst = _tickets_dir(root, DST_VERSION)
    assert f"前移 {PARENT} -> 版本 {DST_VERSION}（票 ID 不變）" in out
    assert f"已遷移 {PARENT} 至版本 {DST_VERSION}" in out
    assert f"略過 {CHILD}：已隨父票子樹遷移搬到目標版本" in out
    assert "Overflow Ticket Mapping" not in out  # 票號不變，沒有對照表
    for ticket_id in (PARENT, CHILD):
        assert (dst / f"{ticket_id}.md").exists()
        assert _frontmatter_version(dst / f"{ticket_id}.md") == DST_VERSION
        assert f"docs/work-logs/v0/v0.1/v0.1.1/tickets/{ticket_id}.md" in _git(
            root, "ls-files").splitlines()
    assert not parent.exists() and not child.exists()
