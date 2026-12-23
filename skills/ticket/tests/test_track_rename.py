"""ticket track rename（3.10.0-W1-199）。

fixture 在 tmp git repo 建跨三個版本目錄、互相引用的票；rename 一律只對 tmp repo 實跑。

E1 對照（各測試內成對）：
  - 拒絕分支：執行前後全部票檔雜湊相同；去掉拒絕條件後同一輸入成功
  - --dry-run：同一 fixture 傳與不傳，前者雜湊不變、後者票檔已改
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

import pytest
import yaml

from ticket_system.commands.track_query import resolve_previous_id
from ticket_system.lib import git_ops, git_utils
from ticket_system.lib.parser import parse_frontmatter
from ticket_system.lib.paths import get_tickets_dir

VER = "3.10.0"
ROOT = "3.10.0-W1-410"
CHILD = f"{ROOT}.1"
GRAND = f"{ROOT}.1.2"
NEW = "3.10.0-W1-450"
NEW_CHILD = f"{NEW}.1"
NEW_GRAND = f"{NEW}.1.2"

# 七個結構欄位各由一張票引用舊號（票號、所在版本、欄位、值）
REFERRERS = {
    "children": ("3.10.0", "3.10.0-W1-420", [ROOT]),
    "parent_id": ("3.9.0", "3.9.0-W2-030", ROOT),
    "blockedBy": ("3.10.0", "3.10.0-W1-421", [ROOT, "3.10.0-W1-499"]),
    "spawned_tickets": ("3.11.0", "3.11.0-W1-005", [ROOT]),
    "source_ticket": ("3.11.0", "3.11.0-W1-006", ROOT),
    "relatedTo": ("3.9.0", "3.9.0-W2-031", [ROOT]),
    "closed_by": ("3.9.0", "3.9.0-W2-032", ROOT),
}
BODY_REF = "3.10.0-W1-430"
BYSTANDER = "3.10.0-W1-440"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True
    ).stdout


def _write(version: str, tid: str, status: str = "pending", body: str = "歷史內容\n",
           **extra) -> Path:
    fm = {
        "id": tid, "title": f"票 {tid}", "type": "IMP", "status": status,
        "version": version, "wave": int(tid.split("-W")[1].split("-")[0]),
        "priority": "P2", "what": "w", "when": "n", "why": "y",
        "children": [], "blockedBy": [], "relatedTo": [], "spawned_tickets": [],
        "source_ticket": None, "acceptance": ["[ ] a1"], "assigned": False,
    }
    fm.update(extra)
    path = get_tickets_dir(version) / f"{tid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    dumped = yaml.dump(fm, allow_unicode=True, default_flow_style=False,
                       sort_keys=False, width=1000)
    path.write_text(f"---\n{dumped}---\n\n{body}", encoding="utf-8")
    return path


def _seed_family(**overrides) -> None:
    """根票、子票、孫票；overrides 以票號為鍵覆寫該票的 status。"""
    status = lambda tid: overrides.get(tid, "pending")  # noqa: E731
    _write(VER, ROOT, status(ROOT), children=[CHILD], previous_ids=["3.10.0-W1-099"])
    _write(VER, CHILD, status(CHILD), parent_id=ROOT, children=[GRAND])
    _write(VER, GRAND, status(GRAND), parent_id=CHILD)


def _seed_referrers() -> None:
    for field, (version, tid, value) in REFERRERS.items():
        _write(version, tid, **{field: value})
    _write(VER, BYSTANDER, children=["3.10.0-W1-499"])


def _snapshot(root: Path) -> Dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*.md"))
        if ".git" not in p.parts
    }


def _fm(version: str, tid: str) -> dict:
    path = get_tickets_dir(version) / f"{tid}.md"
    return parse_frontmatter(path.read_text(encoding="utf-8"))[0]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("TICKET_SYSTEM_TEST_ISOLATION", "1")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "todolist.yaml").write_text(
        yaml.dump({"versions": [{"version": v, "status": "active"}
                                for v in ("3.9.0", VER, "3.11.0")]}),
        encoding="utf-8")
    (tmp_path / ".gitignore").write_text(
        "*.md.lock\n.claude/hook-logs/\n.claude/migration-backups/\n", encoding="utf-8")
    _seed_family()
    _seed_referrers()
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "seed")
    monkeypatch.setattr(git_utils, "_COMMIT_RETRY_BUDGET_SECONDS", 0.0)
    monkeypatch.setattr(git_utils, "_sleep", lambda _s: None)
    monkeypatch.setattr(git_ops.time, "sleep", lambda _s: None)
    return tmp_path


def _commit_pending(repo: Path) -> None:
    """把測試中途 _write 造成的未提交內容入庫；工作區乾淨時什麼都不做。"""
    if _git(repo, "status", "--porcelain", "--untracked-files=all").strip():
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "test setup")


def _run(monkeypatch, *argv: str, committed: bool = True) -> int:
    """跑 rename；預設先把工作區入庫（rename 拒絕未提交內容），committed=False 時不處理。"""
    from ticket_system.scripts import ticket as cli

    if committed:
        _commit_pending(Path(__import__("os").environ["CLAUDE_PROJECT_DIR"]))

    monkeypatch.setattr(sys, "argv", ["ticket", "track", "rename", *argv, "--version", VER])
    try:
        return cli.main() or 0
    except SystemExit as exc:
        return int(exc.code or 0)


def _commit_count(repo: Path) -> int:
    return int(_git(repo, "rev-list", "--count", "HEAD").strip())


class TestRelationFieldRewrite:
    def test_rename_rewrites_all_relation_fields(self, repo, monkeypatch, capsys):
        assert _run(monkeypatch, ROOT, NEW) == 0, capsys.readouterr()
        for field, (version, tid, value) in REFERRERS.items():
            expected = ([NEW if v == ROOT else v for v in value]
                        if isinstance(value, list) else NEW)
            assert _fm(version, tid)[field] == expected, field
        # 同一票內不相關的值不動
        assert _fm("3.10.0", "3.10.0-W1-421")["blockedBy"] == [NEW, "3.10.0-W1-499"]
        assert _fm(VER, BYSTANDER)["children"] == ["3.10.0-W1-499"]

    def test_old_id_resolvable_after_rename(self, repo, monkeypatch):
        assert _run(monkeypatch, ROOT, NEW) == 0
        matches = resolve_previous_id(ROOT)
        assert [(m["id"], m["relation"]) for m in matches] == [(NEW, "previous")]
        assert _fm(VER, NEW)["previous_ids"] == ["3.10.0-W1-099", ROOT]

    def test_one_commit_and_clean_worktree(self, repo, monkeypatch, capsys):
        before = _commit_count(repo)
        assert _run(monkeypatch, ROOT, NEW) == 0, capsys.readouterr()
        assert _commit_count(repo) == before + 1
        assert _git(repo, "status", "--porcelain") == ""
        raw = _git(repo, "diff-tree", "--no-renames", "--name-status", "-r",
                   "--no-commit-id", "HEAD")
        assert any(l.startswith("D") and f"{ROOT}.md" in l for l in raw.splitlines())
        assert any(l.startswith("A") and f"{NEW}.md" in l for l in raw.splitlines())

    def test_other_fields_and_body_preserved(self, repo, monkeypatch):
        path = get_tickets_dir(VER) / f"{ROOT}.md"
        fm_before, body_before = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert _run(monkeypatch, ROOT, NEW) == 0
        new_path = get_tickets_dir(VER) / f"{NEW}.md"
        fm_after, body_after = parse_frontmatter(new_path.read_text(encoding="utf-8"))
        assert body_after == body_before
        changed = {"id", "previous_ids", "children"}
        assert {k: v for k, v in fm_after.items() if k not in changed} == \
            {k: v for k, v in fm_before.items() if k not in changed}
        assert fm_after["version"] == VER and not path.exists()


class TestSubtreeRename:
    def test_children_renamed_with_parent(self, repo, monkeypatch):
        assert _run(monkeypatch, ROOT, NEW) == 0
        names = {p.name for p in get_tickets_dir(VER).glob("*.md")}
        assert {f"{NEW}.md", f"{NEW_CHILD}.md", f"{NEW_GRAND}.md"} <= names
        assert not names & {f"{ROOT}.md", f"{CHILD}.md", f"{GRAND}.md"}
        assert _fm(VER, NEW)["children"] == [NEW_CHILD]
        assert _fm(VER, NEW_CHILD)["parent_id"] == NEW
        assert _fm(VER, NEW_CHILD)["children"] == [NEW_GRAND]
        assert _fm(VER, NEW_GRAND)["parent_id"] == NEW_CHILD
        assert _fm(VER, NEW_GRAND)["id"] == NEW_GRAND
        assert _fm(VER, NEW_GRAND)["previous_ids"] == [GRAND]

    def test_child_rename_changes_only_last_segment(self, repo, monkeypatch):
        assert _run(monkeypatch, CHILD, f"{ROOT}.7") == 0
        assert _fm(VER, f"{ROOT}.7")["parent_id"] == ROOT
        assert _fm(VER, ROOT)["children"] == [f"{ROOT}.7"]
        assert _fm(VER, f"{ROOT}.7.2")["parent_id"] == f"{ROOT}.7"


class TestDryRun:
    def test_dry_run_writes_nothing(self, repo, monkeypatch, capsys):
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW, "--dry-run") == 0
        out = capsys.readouterr().out
        assert _snapshot(repo) == before
        assert f"{ROOT}.md → {NEW}.md" in out
        assert "children" in out and "[DRY-RUN]" in out
        # 對照：不傳 --dry-run 同一輸入，票檔已改
        assert _run(monkeypatch, ROOT, NEW) == 0
        assert _snapshot(repo) != before
        assert (get_tickets_dir(VER) / f"{NEW}.md").exists()


class TestReportOnly:
    def test_body_references_reported_not_rewritten(self, repo, monkeypatch, capsys):
        body = f"第一行\n提到 {ROOT} 的歷史\n第三行 {CHILD}\n接近號 {ROOT}9 不算\n"
        path = _write(VER, BODY_REF, body=body,
                      discovered_during=ROOT,
                      chain={"root": ROOT, "parent": ROOT, "depth": 1, "sequence": [1, 1]})
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "body ref")
        before = path.read_text(encoding="utf-8")
        assert _run(monkeypatch, ROOT, NEW) == 0
        out = capsys.readouterr().out
        assert path.read_text(encoding="utf-8") == before
        lines = before.splitlines()
        expected = sorted(
            f"  {BODY_REF}:{i + 1}" for i, l in enumerate(lines)
            if (ROOT in l and f"{ROOT}9" not in l)
            and (l.startswith("discovered_during:") or l.startswith("提到") or l.startswith("第三行")
                 or "root:" in l or "parent:" in l))
        reported = sorted(l for l in out.splitlines() if l.startswith(f"  {BODY_REF}:"))
        assert reported == expected
        assert len(reported) == 5  # discovered_during、chain.root、chain.parent、兩行內文


class TestNewIdRules:
    @pytest.mark.parametrize("old,new,message", [
        (ROOT, "3.11.0-W1-450", "版本前綴與波次須相同"),      # 換版本前綴
        (ROOT, "3.10.0-W2-450", "版本前綴與波次須相同"),      # 換波次
        (ROOT, "3.10.0-W1-450.1", "層級與父號須相同"),        # 根票改成子票號
        (CHILD, "3.10.0-W1-451.1", "層級與父號須相同"),       # 子票換父
        (ROOT, ROOT, "新號與舊號相同"),                        # 新舊相同
        (ROOT, "W1-450", "新號 W1-450 格式不符"),              # 格式不符
    ])
    def test_rejected_without_changes(self, repo, monkeypatch, capsys, old, new, message):
        before = _snapshot(repo)
        assert _run(monkeypatch, old, new) == 1
        assert _snapshot(repo) == before
        out = capsys.readouterr().out
        assert f"[ERROR] " in out and message in out

    def test_same_prefix_and_wave_succeeds(self, repo, monkeypatch):
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_unknown_old_id_rejected(self, repo, monkeypatch):
        before = _snapshot(repo)
        assert _run(monkeypatch, "3.10.0-W1-777", NEW) == 1
        assert _snapshot(repo) == before


class TestOccupied:
    def test_existing_new_id_rejected_without_changes(self, repo, monkeypatch, capsys):
        _write(VER, NEW)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "occupy")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert f"新號 {NEW} 已有票檔" in capsys.readouterr().out

    def test_existing_new_child_id_rejected(self, repo, monkeypatch):
        _write(VER, NEW_CHILD)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before

    def test_new_id_in_previous_ids_rejected(self, repo, monkeypatch, capsys):
        _write("3.9.0", "3.9.0-W2-040", previous_ids=[NEW])
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "previous_ids" in capsys.readouterr().out


class TestDuplicateFiles:
    """同一票號在兩個版本目錄各有一個票檔（撞號後其中一方搬過版本）。"""

    @pytest.mark.parametrize("dup", [ROOT, CHILD], ids=["根票", "只有子票"])
    @pytest.mark.parametrize("extra", [(), ("--dry-run",)], ids=["實改", "dry-run"])
    def test_duplicate_ticket_files_rejected(self, repo, monkeypatch, capsys, dup, extra):
        other = _write("3.11.0", dup, body="另一張票\n")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW, *extra) == 1
        assert _snapshot(repo) == before
        out = capsys.readouterr().out
        for path in (get_tickets_dir(VER) / f"{dup}.md", other):
            assert str(path.relative_to(repo)) in out
        assert f"{dup} 有 2 個票檔" in out
        assert "〈多個 clone 同時建票〉處置第 2 項" in out
        other.unlink()  # 對照：只留一個檔時成功
        assert _run(monkeypatch, ROOT, NEW, *extra) == 0


class TestStateRefusals:
    def test_in_progress_ticket_rejected(self, repo, monkeypatch):
        _write(VER, ROOT, "in_progress", children=[CHILD])
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        _write(VER, ROOT, "pending", children=[CHILD])  # 對照：去掉條件後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_in_progress_descendant_blocks_parent_rename(self, repo, monkeypatch, capsys):
        _write(VER, GRAND, "in_progress", parent_id=CHILD)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert GRAND in capsys.readouterr().out
        _write(VER, GRAND, "pending", parent_id=CHILD)  # 對照：去掉條件後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_existing_feat_branch_rejected(self, repo, monkeypatch):
        _git(repo, "branch", f"feat/{ROOT}")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        _git(repo, "branch", "-D", f"feat/{ROOT}")  # 對照：去掉條件後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_descendant_feat_branch_blocks_parent_rename(self, repo, monkeypatch):
        _git(repo, "branch", f"feat/{GRAND}")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        _git(repo, "branch", "-D", f"feat/{GRAND}")  # 對照：去掉條件後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_branch_of_unrelated_ticket_does_not_block(self, repo, monkeypatch):
        _git(repo, "branch", f"feat/{BYSTANDER}")
        assert _run(monkeypatch, ROOT, NEW) == 0


class TestWarnOnlyFiles:
    def test_dispatch_and_handoff_mentions_warn_only(self, repo, monkeypatch, capsys):
        claude = repo / ".claude"
        (claude / "handoff" / "pending").mkdir(parents=True)
        dispatch = claude / "dispatch-active.json"
        handoff = claude / "handoff" / "pending" / "h1.json"
        dispatch.write_text(json.dumps({"dispatches": [{"ticket_id": ROOT}]}), encoding="utf-8")
        handoff.write_text(json.dumps({"ticket_id": CHILD}), encoding="utf-8")
        clean = claude / "handoff" / "pending" / "h2.json"
        clean.write_text(json.dumps({"ticket_id": BYSTANDER}), encoding="utf-8")
        before = [p.read_bytes() for p in (dispatch, handoff, clean)]
        assert _run(monkeypatch, ROOT, NEW) == 0
        out = capsys.readouterr().out
        warnings = [l for l in out.splitlines() if l.startswith("[警告]")]
        assert len(warnings) == 2
        assert any("dispatch-active.json" in l for l in warnings)
        assert any("h1.json" in l for l in warnings)
        assert [p.read_bytes() for p in (dispatch, handoff, clean)] == before


class TestMalformedInput:
    def test_broken_yaml_ticket_rejected(self, repo, monkeypatch, capsys):
        broken = get_tickets_dir(VER) / "3.10.0-W1-460.md"
        broken.write_text("---\nid: [unclosed\ntitle: x: y\n---\n\nbody\n", encoding="utf-8")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "3.10.0-W1-460.md" in capsys.readouterr().out
        broken.unlink()  # 對照：移除壞檔後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_non_string_values_without_old_id_are_ignored(self, repo, monkeypatch):
        _write(VER, "3.10.0-W1-461", children=[123, None], relatedTo=7,
               parent_id=42, blockedBy=[ROOT])
        assert _run(monkeypatch, ROOT, NEW) == 0
        fm = _fm(VER, "3.10.0-W1-461")
        assert fm["children"] == [123, None] and fm["relatedTo"] == 7
        assert fm["parent_id"] == 42 and fm["blockedBy"] == [NEW]

    @pytest.mark.parametrize("field,value", [
        ("relatedTo", ROOT),                       # 該是清單卻是字串
        ("parent_id", [ROOT]),                     # 該是字串卻是清單
        ("children", [[ROOT]]),                    # 清單內巢狀清單
        ("source_ticket", {"id": ROOT}),
    ])
    def test_non_string_value_containing_old_id_rejected(self, repo, monkeypatch, field, value):
        _write(VER, "3.10.0-W1-461", **{field: value})
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before

    def test_non_list_previous_ids_on_renamed_ticket_rejected(self, repo, monkeypatch):
        _write(VER, ROOT, children=[CHILD], previous_ids="3.10.0-W1-099")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before


class TestFailureHandling:
    def test_dependency_import_failure_changes_nothing(self, repo, monkeypatch, capsys):
        monkeypatch.setitem(sys.modules, "ticket_system.commands.migrate", None)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "匯入失敗" in capsys.readouterr().err
        monkeypatch.delitem(sys.modules, "ticket_system.commands.migrate")  # 對照：恢復後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_midway_write_failure_rolls_back(self, repo, monkeypatch, capsys):
        from ticket_system.lib import parser

        real = parser._atomic_write_text
        calls = {"n": 0}

        def flaky(path, content):
            calls["n"] += 1
            if calls["n"] == 5:
                raise OSError("disk full")
            real(path, content)

        monkeypatch.setattr(parser, "_atomic_write_text", flaky)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert calls["n"] > 5  # 回復也走寫入函式
        assert _snapshot(repo) == before
        assert "已完整回復" in capsys.readouterr().out
        calls["n"] = -100  # 對照：不再失敗時同一輸入成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_ticket_changed_after_check_aborts(self, repo, monkeypatch, capsys):
        from ticket_system.commands import track_rename

        real_build = track_rename._build_plan
        target = get_tickets_dir("3.10.0") / "3.10.0-W1-420.md"

        def build_then_race(deps, old_id, new_id):
            plan = real_build(deps, old_id, new_id)
            target.write_text(target.read_text(encoding="utf-8") + "他方追加\n", encoding="utf-8")
            return plan

        monkeypatch.setattr(track_rename, "_build_plan", build_then_race)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert "被他方改動" in capsys.readouterr().out
        assert not (get_tickets_dir(VER) / f"{NEW}.md").exists()
        assert (get_tickets_dir(VER) / f"{ROOT}.md").exists()

    def test_commit_failure_exits_75_with_files_written(self, repo, monkeypatch, capsys):
        (repo / ".git" / "refs" / "heads" / "main.lock").write_text("residue\n")
        before = _commit_count(repo)
        assert _run(monkeypatch, ROOT, NEW) == 75
        assert "[WARNING]" in capsys.readouterr().err
        assert _commit_count(repo) == before
        assert (get_tickets_dir(VER) / f"{NEW}.md").exists()


def _direct(old: str = ROOT, new: str = NEW) -> int:
    """直接呼叫 execute_rename（KeyboardInterrupt 不經 CLI main 轉換）。"""
    import argparse

    from ticket_system.commands.track_rename import execute_rename

    return execute_rename(argparse.Namespace(old_id=old, new_id=new, dry_run=False), VER)


class TestInterruptAndRollback:
    @pytest.mark.parametrize("after_write", [False, True], ids=["寫入前", "寫入後"])
    def test_keyboard_interrupt_rolls_back_then_reraises(self, repo, monkeypatch, after_write):
        from ticket_system.lib import parser

        real = parser._atomic_write_text
        calls = {"n": 0}

        def interrupted(path, content):
            calls["n"] += 1
            if calls["n"] == 5 and not after_write:
                raise KeyboardInterrupt
            real(path, content)
            if calls["n"] == 5:
                raise KeyboardInterrupt

        monkeypatch.setattr(parser, "_atomic_write_text", interrupted)
        before = _snapshot(repo)
        with pytest.raises(KeyboardInterrupt):
            _direct()
        assert _snapshot(repo) == before
        calls["n"] = -100  # 對照：不中斷時同一輸入成功
        assert _direct() == 0

    def test_keyboard_interrupt_right_after_delete_restores_file(self, repo, monkeypatch):
        real_unlink = Path.unlink
        fired = []

        def interrupted_unlink(self, *args, **kwargs):
            real_unlink(self, *args, **kwargs)
            if self.name == f"{CHILD}.md" and not fired:
                fired.append(self.name)
                raise KeyboardInterrupt

        monkeypatch.setattr(Path, "unlink", interrupted_unlink)
        before = _snapshot(repo)
        with pytest.raises(KeyboardInterrupt):
            _direct()
        assert fired == [f"{CHILD}.md"]
        assert _snapshot(repo) == before

    def test_failure_while_deleting_old_files_restores_them(self, repo, monkeypatch, capsys):
        family_names = {f"{ROOT}.md", f"{CHILD}.md", f"{GRAND}.md"}
        real_unlink = Path.unlink
        calls = {"n": 0}

        def flaky_unlink(self, *args, **kwargs):
            if self.name in family_names:
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("unlink denied")
            return real_unlink(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", flaky_unlink)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert calls["n"] == 2  # 第 1 個刪除成功、第 2 個失敗，回復走過「還原已刪舊檔」
        assert _snapshot(repo) == before
        assert "已完整回復" in capsys.readouterr().out
        calls["n"] = -100  # 對照：不再失敗時成功
        assert _run(monkeypatch, ROOT, NEW) == 0


class TestLockHandling:
    def test_new_paths_are_locked_too(self, repo, monkeypatch):
        from contextlib import contextmanager

        from ticket_system.lib import file_lock as file_lock_module

        locked = []
        real = file_lock_module.file_lock

        @contextmanager
        def recording(path):
            locked.append(Path(path).name)
            with real(path):
                yield

        monkeypatch.setattr(file_lock_module, "file_lock", recording)
        assert _run(monkeypatch, ROOT, NEW) == 0
        assert {f"{NEW}.md", f"{NEW_CHILD}.md", f"{NEW_GRAND}.md"} <= set(locked)
        assert {f"{ROOT}.md", f"{CHILD}.md", f"{GRAND}.md"} <= set(locked)

    def test_lock_acquisition_failure_reports_without_traceback(self, repo, monkeypatch, capsys):
        from contextlib import contextmanager

        from ticket_system.lib import file_lock as file_lock_module

        @contextmanager
        def denied(path):
            raise PermissionError(f"read-only: {path}")
            yield  # pragma: no cover

        before = _snapshot(repo)
        monkeypatch.setattr(file_lock_module, "file_lock", denied)
        assert _run(monkeypatch, ROOT, NEW) == 1
        captured = capsys.readouterr()
        assert "無法取得" in captured.out and "PermissionError" in captured.out
        assert "Traceback" not in captured.out + captured.err
        assert _snapshot(repo) == before


class TestLateReferences:
    def _race(self, monkeypatch, mutate):
        """計畫算完後、上鎖前，由 mutate 模擬他方動作。"""
        from ticket_system.commands import track_rename

        real_build = track_rename._build_plan

        def build_then_mutate(deps, old_id, new_id):
            plan = real_build(deps, old_id, new_id)
            mutate()
            return plan

        monkeypatch.setattr(track_rename, "_build_plan", build_then_mutate)

    def test_previously_unrelated_ticket_now_referencing_old_id_aborts(
            self, repo, monkeypatch, capsys):
        self._race(monkeypatch, lambda: _write(VER, BYSTANDER, blockedBy=[CHILD]))
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert "檢查後出現新的舊號引用" in capsys.readouterr().out
        assert not (get_tickets_dir(VER) / f"{NEW}.md").exists()
        assert (get_tickets_dir(VER) / f"{ROOT}.md").exists()
        assert _fm(VER, BYSTANDER)["blockedBy"] == [CHILD]

    def test_new_ticket_referencing_old_id_aborts(self, repo, monkeypatch):
        self._race(monkeypatch, lambda: _write(VER, "3.10.0-W1-462", spawned_tickets=[ROOT]))
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert not (get_tickets_dir(VER) / f"{NEW}.md").exists()
        assert (get_tickets_dir(VER) / f"{ROOT}.md").exists()

    def test_unrelated_changes_do_not_abort(self, repo, monkeypatch):
        def unrelated():
            _write(VER, BYSTANDER, children=["3.10.0-W1-498"], body="他方追加內文\n")
            _write(VER, "3.10.0-W1-463", children=["3.10.0-W1-4100"])  # 近似號不算引用

        self._race(monkeypatch, unrelated)
        assert _run(monkeypatch, ROOT, NEW) == 0
        assert (get_tickets_dir(VER) / f"{NEW}.md").exists()


class TestInexactReferenceStrings:
    @pytest.mark.parametrize("field,value", [
        ("parent_id", f"{ROOT}（等 API）"),
        ("source_ticket", f"see {CHILD}"),
        ("children", [f"{ROOT}（等 API）"]),
        ("blockedBy", [ROOT, f"{GRAND} 之後"]),
    ])
    def test_string_containing_old_id_but_not_equal_rejected(
            self, repo, monkeypatch, capsys, field, value):
        _write(VER, "3.10.0-W1-461", **{field: value})
        _commit_pending(repo)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "不完全等於舊號" in capsys.readouterr().out

    def test_similar_but_different_number_is_not_a_reference(self, repo, monkeypatch):
        _write(VER, "3.10.0-W1-461", parent_id="3.10.0-W1-4100", blockedBy=["13.10.0-W1-410"])
        assert _run(monkeypatch, ROOT, NEW) == 0


class TestBodyReportBoundaries:
    def test_prefixes_reported_and_look_alike_numbers_not(self, repo, monkeypatch, capsys):
        short = "3.10.0-W1-19"
        _write(VER, short)
        body = (
            f"路徑 llm-dev-{short}/x\n"          # 前綴 -
            f"版 v{short} 說明\n"                # 前綴 v
            f"依{short}。\n"                     # 前綴中文字、後接句點
            f"另見 13.{short}\n"                 # 前面是數字加點：不列
            f"另見 1{short}\n"                   # 前一字元是數字：不列
            "另見 3.10.0-W1-190\n"               # 後接數字：不列
            f"行首 {short}\n"                    # 正常列
        )
        _write(VER, BODY_REF, body=body)
        assert _run(monkeypatch, short, "3.10.0-W1-18") == 0
        out = capsys.readouterr().out
        lines = (get_tickets_dir(VER) / f"{BODY_REF}.md").read_text(encoding="utf-8").splitlines()
        reported = sorted(l.strip() for l in out.splitlines() if l.startswith(f"  {BODY_REF}:"))
        expected = sorted(
            f"{BODY_REF}:{i + 1}" for i, l in enumerate(lines)
            if l.startswith(("路徑", "版 v", "依", "行首")))
        assert reported == expected and len(reported) == 4


class TestUncommittedContent:
    def _target(self) -> Path:
        return get_tickets_dir(VER) / f"{CHILD}.md"

    def test_modified_file_rejected(self, repo, monkeypatch, capsys):
        self._target().write_text(self._target().read_text(encoding="utf-8") + "他方未提交\n",
                                  encoding="utf-8")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 1
        assert _snapshot(repo) == before
        assert f"{CHILD}.md" in capsys.readouterr().out
        _commit_pending(repo)  # 對照：入庫後成功
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 0

    def test_staged_file_rejected(self, repo, monkeypatch, capsys):
        self._target().write_text(self._target().read_text(encoding="utf-8") + "暫存\n",
                                  encoding="utf-8")
        _git(repo, "add", str(self._target()))
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 1
        assert _snapshot(repo) == before
        assert f"{CHILD}.md" in capsys.readouterr().out
        _commit_pending(repo)
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 0

    @pytest.mark.parametrize("show_untracked", ["normal", "no"])
    def test_untracked_file_rejected(self, repo, monkeypatch, capsys, show_untracked):
        _git(repo, "config", "status.showUntrackedFiles", show_untracked)
        _write(VER, "3.10.0-W1-461", blockedBy=[ROOT])  # 引用舊號、將被改寫、尚未入庫
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 1
        assert _snapshot(repo) == before
        assert "3.10.0-W1-461.md" in capsys.readouterr().out
        _commit_pending(repo)
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 0

    def test_unrelated_uncommitted_file_not_blocked_and_not_committed(self, repo, monkeypatch):
        other = get_tickets_dir(VER) / f"{BYSTANDER}.md"
        other.write_text(other.read_text(encoding="utf-8") + "他人未提交\n", encoding="utf-8")
        assert _run(monkeypatch, ROOT, NEW, committed=False) == 0
        committed = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD")
        assert f"{BYSTANDER}.md" not in committed
        assert f"{BYSTANDER}.md" in _git(repo, "status", "--porcelain")
        assert "他人未提交" in other.read_text(encoding="utf-8")

    def test_dry_run_prints_plan_then_fails_on_uncommitted(self, repo, monkeypatch, capsys):
        self._target().write_text(self._target().read_text(encoding="utf-8") + "他方未提交\n",
                                  encoding="utf-8")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW, "--dry-run", committed=False) == 1
        out = capsys.readouterr().out
        assert "[DRY-RUN]" in out and f"{CHILD}.md → {NEW_CHILD}.md" in out
        assert f"{CHILD}.md" in out.split("未提交")[-1]
        assert _snapshot(repo) == before
        _commit_pending(repo)  # 對照：入庫後 dry-run 回 0
        assert _run(monkeypatch, ROOT, NEW, "--dry-run", committed=False) == 0

    def test_git_query_failure_rejected(self, repo, monkeypatch, capsys):
        from ticket_system.commands import track_rename

        real_run = subprocess.run

        def failing_status(cmd, *args, **kwargs):
            if "status" in cmd:
                return subprocess.CompletedProcess(cmd, 128, "", "fatal: not a git repository")
            return real_run(cmd, *args, **kwargs)

        monkeypatch.setattr(track_rename.subprocess, "run", failing_status)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "git 查詢失敗" in capsys.readouterr().out
        monkeypatch.setattr(track_rename.subprocess, "run", real_run)  # 對照
        assert _run(monkeypatch, ROOT, NEW) == 0


class TestAuxiliaryAndBrokenFiles:
    def _aux(self, name: str, text: str = "附屬報告\n") -> Path:
        path = get_tickets_dir(VER) / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_auxiliary_document_untouched_and_reported(self, repo, monkeypatch, capsys):
        aux = self._aux(f"{ROOT}-layer2-report.md", f"報告\n提到 {ROOT} 與 llm-dev-{ROOT}\n結尾\n")
        digest = hashlib.sha256(aux.read_bytes()).hexdigest()
        assert _run(monkeypatch, ROOT, NEW) == 0
        out = capsys.readouterr().out
        assert hashlib.sha256(aux.read_bytes()).hexdigest() == digest
        assert f"{ROOT}-layer2-report:2" in out
        assert f"{ROOT}-layer2-report.md（檔名）" in out

    @pytest.mark.parametrize("name", [f"{ROOT}.9.md", f"{NEW}.md", f"{NEW}.1.md"])
    def test_auxiliary_named_like_old_or_new_id_rejected(self, repo, monkeypatch, capsys, name):
        aux = self._aux(name)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "附屬文件" in capsys.readouterr().out
        aux.unlink()  # 對照：移除後成功
        assert _run(monkeypatch, ROOT, NEW) == 0

    @pytest.mark.parametrize("text", ["---\n---\n\nbody\n", "---\n- a\n- b\n---\n\nbody\n"])
    def test_empty_or_non_dict_frontmatter_rejected(self, repo, monkeypatch, capsys, text):
        bad = self._aux("3.10.0-W1-470.md", text)
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        assert "3.10.0-W1-470.md" in capsys.readouterr().out
        bad.unlink()
        assert _run(monkeypatch, ROOT, NEW) == 0

    def test_unreadable_file_rejected(self, repo, monkeypatch, capsys):
        bad = get_tickets_dir(VER) / "3.10.0-W1-471.md"
        bad.write_bytes(b"\xff\xfe\x00bad bytes")
        before = _snapshot(repo)
        assert _run(monkeypatch, ROOT, NEW) == 1
        assert _snapshot(repo) == before
        out = capsys.readouterr().out
        assert "票檔無法解析，拒絕改號" in out and "3.10.0-W1-471.md" in out
        bad.unlink()
        assert _run(monkeypatch, ROOT, NEW) == 0
