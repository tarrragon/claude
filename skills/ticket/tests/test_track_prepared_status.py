"""ticket track prepared-status 的測試：列出範圍、三種輸出、唯讀。

一個 git repo 與一組票由整個模組共用；已標記的票以 mark-prepared 產生，
不手寫指紋。命令只讀，測試也不得改動 fixture。
"""

import argparse
import subprocess

import pytest
import yaml

from ticket_system.commands import track
from ticket_system.lib.paths import reset_project_root_cache, reset_ticket_state_root_cache
from ticket_system.lib.prepared_record import CHECK_ITEM_IDS
from ticket_system.lib.prepared_state import OUTDATED_REASON_TEXT

TICKETS_DIR = "docs/work-logs/v9/v9.9/v9.9.9/tickets"
OK, CHANGED, OUTDATED, SELECTED, UNSELECTED, ANALYSIS, STARTED = (
    f"9.9.9-W1-00{n}" for n in range(1, 8)
)
OTHER_VERSION = "9.8.0-W1-001"
DEFAULT_IDS = [OK, CHANGED, OUTDATED, SELECTED]
BODY = "# Execution Log\n\n## Problem Analysis\n\n### 問題根因\n\n---\n\n## Solution\n"


def _git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _commit_all(repo):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fixture")


def _write_ticket(repo, ticket_id, directory=TICKETS_DIR, write_files=("lib/a.py",), **overrides):
    frontmatter = {
        "id": ticket_id, "title": "T", "type": "IMP", "status": "pending",
        "version": ticket_id.split("-")[0], "wave": 1, "priority": "P2", "what": "新增 X",
        "where": {"layer": "x", "files": list(write_files)}, "how": {"strategy": "照做"},
        "acceptance": ["[ ] 條件一"], "blockedBy": [], "scope_blocker": None,
    }
    frontmatter.update(overrides)
    path = repo / directory / f"{ticket_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    dumped = yaml.dump(frontmatter, allow_unicode=True, sort_keys=False)
    path.write_text(f"---\n{dumped}---\n\n{BODY}", encoding="utf-8")
    return path


def _track(*args):
    parser = argparse.ArgumentParser()
    track.register(parser.add_subparsers())
    return track.execute(parser.parse_args(["track", *args]))


def _mark(ticket_id, anchors):
    record = [
        *(f"{item}｜通過｜讀碼" for item in CHECK_ITEM_IDS),
        *(f"錨點｜{path}｜{literal}" for path, literal in anchors.items()),
    ]
    assert _track("mark-prepared", ticket_id, "--as", "reviewer", "--at-commit", "HEAD",
                  "--record", "\n".join(record)) == 0


def _use_repo(patch, repo):
    patch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    patch.setenv("TICKET_SYSTEM_TEST_ISOLATION", "1")
    patch.setenv("HOOK_LOGS_DIR", str(repo.parent / "logs"))
    patch.chdir(repo)
    reset_project_root_cache()
    reset_ticket_state_root_cache()


@pytest.fixture(scope="module")
def shared_repo(tmp_path_factory):
    repo = tmp_path_factory.mktemp("prepared_status") / "repo"
    (repo / "lib").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.com")
    (repo / "CLAUDE.md").write_text("# x\n", encoding="utf-8")
    (repo / ".gitignore").write_text("*.lock\n", encoding="utf-8")
    (repo / "lib/a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    for name in ("b", "c"):
        (repo / f"lib/{name}.py").write_text("def beta():\n    return 1\n", encoding="utf-8")
    _write_ticket(repo, OK)
    _write_ticket(repo, CHANGED, write_files=["lib/b.py", "lib/c.py"])
    outdated = _write_ticket(repo, OUTDATED)
    _write_ticket(repo, SELECTED, scope_blocker="契約")
    _write_ticket(repo, UNSELECTED)
    _write_ticket(repo, ANALYSIS, type="ANA", scope_blocker="契約")
    _write_ticket(repo, STARTED, status="in_progress", scope_blocker="契約")
    _write_ticket(repo, OTHER_VERSION, directory="docs/work-logs/v9/v9.8/v9.8.0/tickets")
    _commit_all(repo)
    with pytest.MonkeyPatch.context() as patch:
        _use_repo(patch, repo)
        _mark(OK, {"lib/a.py": "def alpha"})
        _mark(CHANGED, {"lib/b.py": "def beta", "lib/c.py": "def beta"})
        _mark(OUTDATED, {"lib/a.py": "def alpha"})
    for name in ("b", "c"):
        (repo / f"lib/{name}.py").write_text("def beta():\n    return 2\n", encoding="utf-8")
    edited = outdated.read_text(encoding="utf-8").replace("what: 新增 X", "what: 改過的目標")
    outdated.write_text(edited, encoding="utf-8")
    _commit_all(repo)
    return repo


@pytest.fixture
def status(shared_repo, monkeypatch, capsys):
    """執行命令並回傳 (stdout, stderr)；結束碼一律須為 0。"""
    _use_repo(monkeypatch, shared_repo)

    def run(*args):
        assert _track("prepared-status", *args) == 0
        return capsys.readouterr()

    return run


def _rows(output):
    """table 的票列：{票號: [狀態, 原因, 變動檔數, 基準]}。"""
    cells = (line.split(" | ") for line in output.splitlines())
    return {row[0]: row[1:] for row in cells if row[0][:1].isdigit()}


# ---------------------------------------------------------------------------
# 列出範圍
# ---------------------------------------------------------------------------


def test_default_lists_selected_or_marked_and_all_adds_the_rest(status):
    assert list(_rows(status("--version", "9.9.9").out)) == DEFAULT_IDS
    assert list(_rows(status("--version", "9.9.9", "--all").out)) == [*DEFAULT_IDS, UNSELECTED]


def test_version_defaults_to_active(status):
    assert list(_rows(status().out)) == DEFAULT_IDS


def test_every_active_version_is_listed(status, shared_repo):
    todolist = shared_repo / "docs/todolist.yaml"
    versions = [{"version": v, "status": "active"} for v in ("9.8.0", "9.9.9")]
    todolist.write_text(yaml.safe_dump({"versions": versions}), encoding="utf-8")
    try:
        assert set(_rows(status("--all").out)) == {OTHER_VERSION, *DEFAULT_IDS, UNSELECTED}
    finally:
        todolist.unlink()


def test_compares_against_main_checkout_from_linked_worktree(status, shared_repo, tmp_path, monkeypatch):
    """linked worktree 停在變動之前的 commit；比較端仍是主 checkout 的 HEAD。"""
    linked = tmp_path / "linked"
    _git(shared_repo, "worktree", "add", "-q", "--detach", str(linked), "HEAD~1")
    try:
        monkeypatch.chdir(linked)
        assert _rows(status("--ids", CHANGED).out)[CHANGED][0] == "有變動（changed）"
    finally:
        monkeypatch.chdir(shared_repo)
        _git(shared_repo, "worktree", "remove", "--force", str(linked))


def test_ids_ignore_the_default_scope(status):
    args = ["--ids", f"{UNSELECTED},{ANALYSIS}", "--ids", f" {OTHER_VERSION} ,{UNSELECTED}"]
    result = status(*args)
    assert _rows(result.out)[ANALYSIS][0] == "不適用（na）"
    assert result.out.splitlines()[-1] == "合計 3：無狀態（none）2、不適用（na）1"
    assert result.err == ""
    # _rows 收成 dict 會吃掉重複列，順序與去重改用 ids 格式驗證
    assert status(*args, "--format", "ids").out.splitlines() == [UNSELECTED, ANALYSIS, OTHER_VERSION]


def test_missing_ids_warn_and_are_not_listed(status):
    result = status("--ids", f"9.9.9-W1-999,not-an-id,{OK}")
    assert list(_rows(result.out)) == [OK]
    assert result.err.splitlines() == [
        "[WARNING] 找不到票：9.9.9-W1-999", "[WARNING] 找不到票：not-an-id",
    ]


def test_ids_and_all_are_mutually_exclusive(status, capsys):
    with pytest.raises(SystemExit) as exit_info:
        status("--ids", OK, "--all")
    assert exit_info.value.code == 2
    assert "not allowed with argument --ids" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 輸出
# ---------------------------------------------------------------------------


def test_table_cells(status, shared_repo):
    rows = _rows(status("--version", "9.9.9").out)
    base = {
        ticket_id: yaml.safe_load(
            (shared_repo / TICKETS_DIR / f"{ticket_id}.md").read_text(encoding="utf-8").split("---\n")[1]
        )["prepared_commit"][:7]
        for ticket_id in (OK, CHANGED, OUTDATED)
    }
    assert rows == {
        OK: ["備妥（ok）", "-", "-", base[OK]],
        CHANGED: ["有變動（changed）", "-", "2", base[CHANGED]],
        OUTDATED: ["過期（outdated）", OUTDATED_REASON_TEXT["fingerprint"], "-", base[OUTDATED]],
        SELECTED: ["無狀態（none）", "-", "-", "-"],
    }


def test_total_line_counts_each_state(status):
    last_line = status("--version", "9.9.9", "--all").out.splitlines()[-1]
    assert last_line == "合計 5：備妥（ok）1、有變動（changed）1、過期（outdated）1、無狀態（none）2"


def test_ids_and_yaml_formats_match_the_table(status):
    ids = status("--version", "9.9.9", "--format", "ids").out.splitlines()
    assert ids == DEFAULT_IDS
    entries = yaml.safe_load(status("--version", "9.9.9", "--format", "yaml").out)
    assert [(e["id"], e["code"], e["reason"], e["changed_files"]) for e in entries] == [
        (OK, "ok", "", []),
        (CHANGED, "changed", "", ["lib/b.py", "lib/c.py"]),
        (OUTDATED, "outdated", "fingerprint", []),
        (SELECTED, "none", "", []),
    ]
    assert len(entries[0]["base_commit"]) == 40 and entries[3]["base_commit"] is None


@pytest.mark.parametrize(
    "output_format, expected",
    [("table", "（無符合條件的票）\n"), ("yaml", "[]\n"), ("ids", "")],
)
def test_empty_result(status, output_format, expected):
    result = status("--version", "9.8.0", "--format", output_format)
    assert (result.out, result.err) == (expected, "")


def test_unknown_state_is_labelled_as_such(status, shared_repo):
    """基準 commit 不存在時不得顯示成備妥；結束碼仍為 0。"""
    marked = (shared_repo / TICKETS_DIR / f"{OK}.md").read_text(encoding="utf-8")
    base = yaml.safe_load(marked.split("---\n")[1])["prepared_commit"]
    path = shared_repo / "docs/work-logs/v9/v9.7/v9.7.0/tickets/9.7.0-W1-003.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(marked.replace(base, "f" * 40).replace(OK, "9.7.0-W1-003"), encoding="utf-8")
    try:
        output = status("--version", "9.7.0").out
        assert _rows(output)["9.7.0-W1-003"] == ["無法判定（unknown）", "基準 commit 不存在", "-", "fffffff"]
        assert output.splitlines()[-1] == "合計 1：無法判定（unknown）1"
    finally:
        path.unlink()


@pytest.mark.parametrize("prepared_commit", ["abc: 'x'", None])
def test_invalid_state_shows_its_reason(status, shared_repo, prepared_commit):
    """格式錯誤的原因是說明文字，直接顯示；不得讓 YAML 輸出無法解析。"""
    path = _write_ticket(shared_repo, "9.7.0-W1-001", directory="docs/work-logs/v9/v9.7/v9.7.0/tickets",
                         prepared_commit=prepared_commit)
    try:
        row = _rows(status("--version", "9.7.0").out)["9.7.0-W1-001"]
        assert row[0] == "格式錯誤（invalid）" and "prepared_commit" in row[1]
        entry, = yaml.safe_load(status("--version", "9.7.0", "--format", "yaml").out)
        assert entry["code"] == "invalid" and "prepared_commit" in entry["reason"]
    finally:
        path.unlink()


def test_unreadable_ticket_warns(status, shared_repo):
    """frontmatter 損壞的票不得靜默略過或列為不適用。"""
    path = shared_repo / "docs/work-logs/v9/v9.7/v9.7.0/tickets/9.7.0-W1-002.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nid: [\n---\n\nbody\n", encoding="utf-8")
    try:
        for args in (["--ids", "9.7.0-W1-002"], ["--version", "9.7.0"]):
            result = status(*args)
            assert _rows(result.out) == {}
            assert "[WARNING]" in result.err and "9.7.0-W1-002" in result.err
    finally:
        path.unlink()


def test_command_is_read_only(status, shared_repo):
    def snapshot():
        files = sorted((shared_repo / "docs").rglob("*.md"))
        return [(f, f.read_bytes()) for f in files], _git(shared_repo, "rev-parse", "HEAD")

    before = snapshot()
    for output_format in ("table", "ids", "yaml"):
        status("--all", "--format", output_format)
    assert snapshot() == before
