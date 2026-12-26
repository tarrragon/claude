"""ticket track mark-prepared 的測試：驗證、寫入、--dry-run、--clear、判定紀錄。

fixture 為 tmp_path 內的 git repo 加一張 pending IMP 票；命令經 track 的 parser
執行，參數註冊與處理器對應一併覆蓋。
"""

import argparse
import json
import subprocess

import pytest
import yaml

from ticket_system.commands import track, track_dispatch_validate, track_prepared
from ticket_system.lib import git_utils, prepared_record
from ticket_system.lib.prepared_record import CHECK_ITEM_IDS
from ticket_system.lib.prepared_state import evaluate_prepared_state

TICKET_ID = "9.9.9-W1-001"
TICKET_FILE = f"docs/work-logs/v9/v9.9/v9.9.9/tickets/{TICKET_ID}.md"
RECORD_LINES = [
    *(f"{item}｜通過｜讀過 lib/a.py" for item in CHECK_ITEM_IDS),
    "錨點｜lib/a.py｜def alpha",
    "新建｜lib/new.py",
]
RECORD = "\n".join(RECORD_LINES)
ITEMS_ONLY = "\n".join(RECORD_LINES[: len(CHECK_ITEM_IDS)])
PLACEHOLDER = "validate.acceptance-placeholder"
WRITE_DECLARATION = "readiness.write-declaration"
UNFILLED = ["[ ] 文件內容完整：包含標題、背景、正文、結論、附錄等 {N} 部分"]
BODY ="""# Execution Log

## Problem Analysis
<!-- Schema -->

### 問題根因

人寫的分析

### 派發日誌

- 一筆派發

---

## Solution

（選填）
"""


def _git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _commit_all(repo):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "fixture")
    return _git(repo, "rev-parse", "HEAD")


class Env:
    """一個 repo、一張票與判定紀錄檔。"""

    def __init__(self, repo, logs):
        self.repo = repo
        self.ticket_file = repo / TICKET_FILE
        self.log_file = logs / "cli-prepared-decisions.jsonl"

    def write_ticket(self, body=BODY, **overrides):
        frontmatter = {
            "id": TICKET_ID, "title": "T", "type": "IMP", "status": "pending",
            "version": "9.9.9", "wave": 1, "priority": "P2", "what": "新增 X",
            "where": {"layer": "x", "files": ["lib/a.py", "lib/new.py"]},
            "how": {"strategy": "照做"}, "acceptance": ["[ ] 條件一"], "blockedBy": [],
        }
        frontmatter.update(overrides)
        self.ticket_file.parent.mkdir(parents=True, exist_ok=True)
        dumped = yaml.dump(frontmatter, allow_unicode=True, sort_keys=False)
        self.ticket_file.write_text(f"---\n{dumped}---\n\n{body}", encoding="utf-8")
        return _commit_all(self.repo)

    def run(self, *args):
        parser = argparse.ArgumentParser()
        track.register(parser.add_subparsers())
        return track.execute(
            parser.parse_args(["track", "mark-prepared", TICKET_ID, "--as", "reviewer", *args])
        )

    def mark(self, *extra, record=RECORD, base="HEAD"):
        return self.run("--at-commit", base, "--record", record, *extra)

    def ticket(self):
        _, frontmatter, body = self.ticket_file.read_text(encoding="utf-8").split("---\n", 2)
        return {**yaml.safe_load(frontmatter), "_body": body}

    def section_count(self):
        return self.ticket_file.read_text(encoding="utf-8").splitlines().count("### 備妥核對")

    def head(self):
        return _git(self.repo, "rev-parse", "HEAD")

    def decisions(self):
        if not self.log_file.exists():
            return []
        return [json.loads(line) for line in self.log_file.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "lib").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.com")
    (repo / "CLAUDE.md").write_text("# x\n", encoding="utf-8")
    (repo / ".gitignore").write_text("*.lock\n", encoding="utf-8")
    (repo / "lib/a.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    logs = tmp_path / "logs"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setenv("HOOK_LOGS_DIR", str(logs))
    monkeypatch.chdir(repo)
    # UC 對齊每次都啟動 doc 子行程，且最多只到 warn，不影響標記
    monkeypatch.setattr(
        track_dispatch_validate, "check_acceptance_uc_alignment", lambda ticket_id: (True, "略過")
    )
    environment = Env(repo, logs)
    environment.write_ticket()
    return environment


# ---------------------------------------------------------------------------
# 寫入
# ---------------------------------------------------------------------------


def test_mark_writes_keys_and_section_in_one_commit(env, capsys):
    base = env.head()
    assert env.mark() == 0
    ticket = env.ticket()
    assert ticket["prepared_commit"] == base
    assert ticket["prepared_fingerprint"]
    assert env.section_count() == 1
    assert "核對者：reviewer" in ticket["_body"]
    assert f"基準：{base}" in ticket["_body"]
    assert "\n時間：20" in ticket["_body"]
    assert capsys.readouterr().out.startswith(f"[OK] {TICKET_ID} 已標記備妥（基準 {base[:7]}）")
    assert _git(env.repo, "rev-list", "--count", f"{base}..HEAD") == "1"
    assert _git(env.repo, "status", "--porcelain") == ""


def test_marked_ticket_evaluates_as_ok(env):
    """寫入的子節與指紋須能被判定函式讀回；重標後亦同。"""
    for _ in range(2):
        assert env.mark() == 0
        assert evaluate_prepared_state(env.ticket(), env.repo).code == "ok"


def test_remark_keeps_one_section_and_other_content(env):
    assert env.mark() == 0
    first = env.ticket_file.read_text(encoding="utf-8")
    assert env.mark(record=RECORD.replace("讀過", "重讀")) == 0
    second = env.ticket_file.read_text(encoding="utf-8")
    assert env.section_count() == 1
    assert "重讀 lib/a.py" in second and "｜讀過 lib/a.py" not in second
    # 行數不變：重標不得每次多出空行
    assert len(second.splitlines()) == len(first.splitlines())
    for kept in ("人寫的分析", "### 派發日誌", "- 一筆派發", "## Solution"):
        assert second.count(kept) == 1


def test_section_stays_inside_problem_analysis(env):
    assert env.mark() == 0
    body = env.ticket()["_body"]
    assert body.index("## Problem Analysis") < body.index("### 備妥核對") < body.index("## Solution")


def test_section_in_the_middle_keeps_what_follows(env):
    """子節之後另有人寫的 H3 時，重標與清除都不得動到它。"""
    env.mark()
    ticket = env.ticket()
    body = ticket.pop("_body").replace("\n---\n\n## Solution", "\n### 後加的分析\n\n後加內容\n\n---\n\n## Solution")
    env.write_ticket(body=body, **ticket)
    for args in (["--at-commit", "HEAD", "--record", RECORD], ["--clear"]):
        assert env.run(*args) == 0
        body = env.ticket()["_body"]
        assert body.count("### 後加的分析\n\n後加內容") == body.count("人寫的分析") == 1
        assert body.index("後加內容") < body.index("## Solution")


@pytest.mark.parametrize(
    "gap", ["\n", "\n\n", "\n\n\n---\n\n"], ids=["adjacent", "blank-line", "separator"]
)
def test_empty_problem_analysis_keeps_its_heading(env, gap):
    env.write_ticket(body=f"# Execution Log\n\n## Problem Analysis{gap}## Solution\n\n內容\n")
    for _ in range(2):
        assert env.mark() == 0
        lines = env.ticket()["_body"].splitlines()
        assert [lines.count(h) for h in ("## Problem Analysis", "### 備妥核對", "## Solution")] == [1, 1, 1]
        assert evaluate_prepared_state(env.ticket(), env.repo).code == "ok"
    assert env.run("--clear") == 0
    assert "## Problem Analysis" in env.ticket()["_body"].splitlines()


def test_heading_inside_code_fence_is_not_overwritten(env):
    fenced = "```\n### 備妥核對\n範例\n```\n\n圍欄後的分析"
    env.write_ticket(body=BODY.replace("人寫的分析", fenced))
    for args in (["--at-commit", "HEAD", "--record", RECORD], ["--clear"]):
        assert env.run(*args) == 0
        assert fenced in env.ticket()["_body"]


@pytest.mark.parametrize("args", [["--at-commit", "HEAD", "--record", RECORD], ["--clear"]])
def test_auto_commit_failure_exits_75(env, monkeypatch, args):
    env.mark()
    failed = {"status": "git_failed", "error": "模擬失敗", "attempts": 1}
    monkeypatch.setattr(git_utils, "auto_commit_ticket_md_with_retry", lambda *a, **k: failed)
    assert env.run(*args) == git_utils.EXIT_AUTO_COMMIT_FAILED == 75
    assert env.section_count() == (0 if args == ["--clear"] else 1)


def test_runs_from_subdirectory(env, monkeypatch):
    monkeypatch.chdir(env.repo / "lib")
    assert env.mark() == 0


# ---------------------------------------------------------------------------
# 驗證未過
# ---------------------------------------------------------------------------


def _assert_rejected(env, capsys, expected, **mark_args):
    before = env.ticket_file.read_bytes()
    head = env.head()
    assert env.mark(**mark_args) == 1
    error = capsys.readouterr().err
    assert error.startswith("[mark-prepared] 未標記，未過的驗證 ")
    assert expected in error
    assert env.ticket_file.read_bytes() == before
    assert env.head() == head


@pytest.mark.parametrize(
    "mark_args, expected",
    [
        ({"record": RECORD.replace(RECORD_LINES[2] + "\n", "")}, "甲3"),
        ({"record": RECORD.replace("def alpha", "def missing")}, "def missing"),
        ({"record": RECORD + "\n備註｜x"}, "不認得的行"),
        ({"base": "0" * 40}, "--at-commit"),
    ],
    ids=["missing-item", "anchor-not-found", "bad-line", "unknown-commit"],
)
def test_rejected_record_or_commit(env, capsys, mark_args, expected):
    _assert_rejected(env, capsys, expected, **mark_args)


@pytest.mark.parametrize("overrides", [{"type": "ANA"}, {"status": "in_progress"}])
def test_rejected_ticket_kind(env, capsys, overrides):
    env.write_ticket(**overrides)
    _assert_rejected(env, capsys, "只接受 pending 的 IMP 票")


def test_rejected_when_base_is_not_ancestor(env, capsys):
    main = env.head()
    _git(env.repo, "checkout", "-q", "-b", "side")
    (env.repo / "lib/side.py").write_text("s = 1\n", encoding="utf-8")
    side = _commit_all(env.repo)
    _git(env.repo, "checkout", "-q", "--detach", main)
    _assert_rejected(env, capsys, "祖先", base=side)


def test_rejected_inside_linked_worktree(env, capsys, tmp_path, monkeypatch):
    linked = tmp_path / "linked"
    _git(env.repo, "worktree", "add", "-q", "--detach", str(linked))
    monkeypatch.chdir(linked)
    _assert_rejected(env, capsys, "主 checkout")


def test_rejected_without_problem_analysis(env, capsys):
    env.write_ticket(body="# Execution Log\n\n## Solution\n")
    _assert_rejected(env, capsys, "Problem Analysis")


def test_rejected_when_git_cannot_run(env, capsys, monkeypatch):
    before = env.ticket_file.read_bytes()
    with monkeypatch.context() as patch:
        patch.setenv("PATH", "")
        assert env.mark() == 1
    assert "git 無法執行" in capsys.readouterr().err
    assert env.ticket_file.read_bytes() == before


def test_all_problems_are_listed_with_count(env, capsys):
    env.write_ticket(type="ANA")
    assert env.mark(record="甲1｜通過｜x") == 1
    lines = capsys.readouterr().err.splitlines()
    assert lines[0] == f"[mark-prepared] 未標記，未過的驗證 {len(lines) - 1} 項："
    assert len(lines) > 7


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--at-commit", "HEAD"],
        ["--record", RECORD],
        ["--clear", "--at-commit", "HEAD"],
        ["--clear", "--record", RECORD],
        ["--clear", "--dry-run"],
        ["--as", "two\nlines", "--at-commit", "HEAD", "--record", RECORD],
        ["--as", " ", "--at-commit", "HEAD", "--record", RECORD],
    ],
)
def test_usage_errors_do_not_write(env, capsys, args):
    before = env.ticket_file.read_bytes()
    assert env.run(*args) == 1
    assert "[Error]" in capsys.readouterr().err
    assert env.ticket_file.read_bytes() == before


# ---------------------------------------------------------------------------
# 前置檢查與豁免
# ---------------------------------------------------------------------------


def _exempt(item_id, reason="確認為誤報", record=RECORD):
    return f"{record}\n豁免｜{item_id}｜{reason}"


def test_fail_item_needs_exemption(env, capsys):
    env.write_ticket(acceptance=UNFILLED)
    _assert_rejected(env, capsys, f"{PLACEHOLDER} 為 fail：acceptance 含 1 項未填樣板")
    assert env.mark("--dry-run", record=_exempt(PLACEHOLDER)) == 0
    assert env.mark(record=_exempt(PLACEHOLDER)) == 0
    assert evaluate_prepared_state(env.ticket(), env.repo).code == "ok"
    assert [e["exempted"] for e in env.decisions()] == [[], [PLACEHOLDER], [PLACEHOLDER]]


def test_rejection_prints_a_usable_exemption_line(env, capsys):
    """訊息裡的豁免行換上理由後即可使用；原樣貼回則仍被拒。"""
    env.write_ticket(acceptance=UNFILLED)
    assert env.mark() == 1
    error = capsys.readouterr().err
    template = f"豁免｜{PLACEHOLDER}｜<理由>"
    assert template in error
    _assert_rejected(env, capsys, "換成實際理由", record=f"{RECORD}\n{template}")
    assert env.mark(record=f"{RECORD}\n{template.replace('<理由>', '誤報')}") == 0


def test_exemption_reason_may_mention_angle_brackets(env):
    env.write_ticket(acceptance=UNFILLED)
    assert env.mark(record=_exempt(PLACEHOLDER, reason="{version} 與 <id> 是要驗證的字面")) == 0


def test_every_fail_item_needs_its_own_exemption(env, capsys):
    env.write_ticket(acceptance=UNFILLED, where={"files": []})
    _assert_rejected(env, capsys, WRITE_DECLARATION, record=_exempt(PLACEHOLDER, record=ITEMS_ONLY))
    both = _exempt(WRITE_DECLARATION, record=_exempt(PLACEHOLDER, record=ITEMS_ONLY))
    assert env.mark(record=both) == 0


def test_warn_items_do_not_block(env, capsys):
    env.write_ticket(acceptance=[f"[ ] 條件{i}" for i in range(6)])
    assert env.mark("--dry-run") == 0
    listed = capsys.readouterr().out
    assert "[warn] readiness.acceptance-count" in listed and "[fail]" not in listed
    assert env.mark() == 0


def test_blank_exemption_reason_is_rejected(env, capsys):
    env.write_ticket(acceptance=UNFILLED)
    _assert_rejected(env, capsys, "豁免行缺", record=_exempt(PLACEHOLDER, reason=""))


def test_reasonless_exemption_in_a_marked_ticket_is_invalid(env):
    """票面上的豁免行被手改成缺理由時，狀態判定要說明原因。"""
    assert env.mark() == 0
    ticket = env.ticket()
    ticket["_body"] = ticket["_body"].replace(RECORD_LINES[-1], f"{RECORD_LINES[-1]}\n豁免｜x")
    state = evaluate_prepared_state(ticket, env.repo)
    assert state.code == "invalid"
    assert "豁免行缺檢查項 id 或理由" in state.reason


@pytest.mark.parametrize("item_id", ["readiness.test-path", "no.such-item"], ids=["not-fail", "unknown"])
def test_exemption_for_a_non_fail_item_is_rejected(env, capsys, item_id):
    env.write_ticket(acceptance=UNFILLED)
    record = _exempt(item_id, record=_exempt(PLACEHOLDER))
    _assert_rejected(env, capsys, f"當次為 fail 的：{PLACEHOLDER}", record=record)


def test_directory_declaration_cannot_be_exempted(env, capsys):
    env.write_ticket(where={"files": ["lib/"]})
    record = _exempt("readiness.directory-declaration", record=ITEMS_ONLY)
    _assert_rejected(env, capsys, "目錄宣告 lib/", record=record)
    assert env.decisions()[-1]["exempted"] == []


@pytest.mark.parametrize("files", [[], ["lib/a.py::read"]], ids=["empty", "read-only"])
def test_empty_write_set_needs_exemption(env, capsys, files):
    env.write_ticket(where={"files": files})
    _assert_rejected(env, capsys, WRITE_DECLARATION, record=ITEMS_ONLY)
    assert env.mark(record=_exempt(WRITE_DECLARATION, record=ITEMS_ONLY)) == 0


@pytest.mark.parametrize(
    "flags, error", [([], KeyError), (["--dry-run"], RuntimeError)], ids=["write", "dry-run"]
)
def test_precheck_exception_is_a_rejection(env, capsys, monkeypatch, flags, error):
    def broken(*args, **kwargs):
        raise error("壞掉")

    before = env.ticket_file.read_bytes()
    monkeypatch.setattr(track_prepared, "collect_precheck_items", broken)
    assert env.mark(*flags) == 1
    assert error.__name__ in capsys.readouterr().err
    assert env.ticket_file.read_bytes() == before


def test_only_dry_run_lists_non_pass_items(env, capsys):
    env.write_ticket(acceptance=UNFILLED)
    assert env.mark("--dry-run") == 1
    listed = capsys.readouterr().out
    assert f"[fail] {PLACEHOLDER}" in listed
    assert "[info] validate.acceptance-min-count" in listed
    assert WRITE_DECLARATION not in listed
    assert env.mark() == 1
    assert PLACEHOLDER not in capsys.readouterr().out


def test_dry_run_lists_items_even_when_record_is_incomplete(env, capsys):
    env.write_ticket(acceptance=UNFILLED)
    assert env.mark("--dry-run", record="甲1｜通過｜x") == 1
    captured = capsys.readouterr()
    assert f"[fail] {PLACEHOLDER}" in captured.out
    assert "缺核對項 甲2" in captured.err


# ---------------------------------------------------------------------------
# --dry-run 與 --clear
# ---------------------------------------------------------------------------


def test_dry_run_validates_without_writing(env, capsys):
    before, head = env.ticket_file.read_bytes(), env.head()
    assert env.mark("--dry-run") == 0
    assert "未寫入" in capsys.readouterr().out
    assert (env.ticket_file.read_bytes(), env.head()) == (before, head)
    assert env.mark() == 0
    assert env.ticket_file.read_bytes() != before


def test_dry_run_reports_failures_with_same_exit_code(env, capsys):
    bad = RECORD.replace("def alpha", "def missing")
    assert env.mark("--dry-run", record=bad) == env.mark(record=bad) == 1
    first, second = capsys.readouterr().err.split("[mark-prepared]")[1:]
    assert first == second


@pytest.mark.parametrize("body", [BODY, BODY.replace("<!-- Schema -->\n", "")], ids=["schema", "blank-line"])
def test_clear_removes_keys_and_section(env, body):
    env.write_ticket(body=body)
    original = env.ticket()
    assert env.mark() == 0
    marked_head = env.head()
    assert env.run("--clear") == 0
    ticket = env.ticket()
    assert not {"prepared_commit", "prepared_fingerprint"} & set(ticket)
    assert env.section_count() == 0
    assert ticket["_body"].strip() == original["_body"].strip()
    assert _git(env.repo, "rev-list", "--count", f"{marked_head}..HEAD") == "1"


def test_clear_removes_partial_state(env):
    env.write_ticket(prepared_commit="0" * 40)
    assert env.run("--clear") == 0
    assert "prepared_commit" not in env.ticket()


def test_clear_without_state_is_noop(env, capsys):
    before, head = env.ticket_file.read_bytes(), env.head()
    assert env.run("--clear") == 0
    assert capsys.readouterr().out.strip() == f"[OK] {TICKET_ID} 沒有備妥狀態"
    assert (env.ticket_file.read_bytes(), env.head()) == (before, head)


# ---------------------------------------------------------------------------
# 判定紀錄
# ---------------------------------------------------------------------------


def test_every_attempt_is_logged(env):
    base = env.head()
    env.mark()
    env.mark(record="甲1｜通過｜x")
    env.mark("--dry-run")
    env.run("--clear")
    written, rejected, dry_run, cleared = env.decisions()
    assert [e["result"] for e in (written, rejected, dry_run, cleared)] == [
        "written", "rejected", "dry-run", "cleared",
    ]
    assert set(written) == {
        "timestamp", "ticket_id", "command", "result", "failed", "as",
        "base_commit", "ticket_fingerprint_changed", "exempted",
    }
    assert [e["exempted"] for e in (written, rejected, dry_run, cleared)] == [[]] * 4
    assert (written["ticket_id"], written["command"], written["as"]) == (
        TICKET_ID, "mark-prepared", "reviewer",
    )
    assert (written["base_commit"], written["failed"]) == (base, [])
    assert any("甲2" in message for message in rejected["failed"])


def test_fingerprint_change_is_logged_on_remark(env):
    env.mark()
    env.mark()
    ticket = env.ticket()
    env.write_ticket(
        body=ticket.pop("_body"), **{**ticket, "how": {"strategy": "改過的做法"}}
    )
    env.mark()
    assert [e["ticket_fingerprint_changed"] for e in env.decisions()] == [None, False, True]


def test_log_failure_warns_but_keeps_exit_code(env, capsys, tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("HOOK_LOGS_DIR", str(blocker))
    assert env.mark() == 0
    assert "判定紀錄" in capsys.readouterr().err


def test_help_lists_at_commit_and_exemption_grammar(capsys):
    parser = argparse.ArgumentParser()
    track.register(parser.add_subparsers())
    with pytest.raises(SystemExit) as exit_info:
        parser.parse_args(["track", "mark-prepared", "--help"])
    assert exit_info.value.code == 0
    help_text = capsys.readouterr().out
    assert "--at-commit" in help_text
    assert "豁免｜" in help_text
    assert "移除｜符號" in help_text and "移除｜無" in help_text


# ---------------------------------------------------------------------------
# 移除或改名的符號：引用檔須全部列入 where.files
# ---------------------------------------------------------------------------

USAGE_FILE = "tests/test_alpha_usage.py"
LISTED = ["lib/a.py", "lib/new.py"]
HINT = "[mark-prepared] 提示："


def _add_files(env, files):
    for path, content in files.items():
        target = env.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _commit_all(env.repo)


def _removal(*symbols, record=RECORD):
    return "\n".join([record, *(f"移除｜{symbol}" for symbol in symbols)])


def test_unlisted_reference_file_is_rejected_and_named(env, capsys):
    """定義檔已列、另一支測試檔以字串引用符號而未列：拒絕並列出檔名。"""
    _add_files(env, {USAGE_FILE: 'PATCHED = "lib.a.alpha"\n'})
    _assert_rejected(env, capsys, USAGE_FILE, record=_removal("alpha"))


@pytest.mark.parametrize("entry", [USAGE_FILE, f"{USAGE_FILE}::read"], ids=["write", "read"])
def test_listed_reference_files_can_be_marked(env, entry):
    _add_files(env, {USAGE_FILE: "from lib.a import alpha\n"})
    env.write_ticket(where={"files": [*LISTED, entry]})
    record = _removal("alpha")
    if not entry.endswith("::read"):
        record += f"\n錨點｜{USAGE_FILE}｜import alpha"
    assert env.mark(record=record) == 0
    assert evaluate_prepared_state(env.ticket(), env.repo).code == "ok"


def test_every_symbol_line_is_checked(env, capsys):
    _add_files(env, {"lib/one.py": "first_symbol = 1\n", "conf/two.yaml": "key: second_symbol\n"})
    assert env.mark(record=_removal("first_symbol", "second_symbol")) == 1
    error = capsys.readouterr().err
    assert "lib/one.py" in error and "conf/two.yaml" in error


def test_documents_and_partial_words_are_not_references(env):
    _add_files(env, {"docs/note.md": "alpha\n", "docs/note.rst": "alpha\n", "lib/b.py": "alphabet = 1\n"})
    assert env.mark(record=_removal("alpha")) == 0


@pytest.mark.parametrize("path", ["CMakeLists.txt", "requirements-dev.txt", "web/page.mdx"])
def test_txt_and_mdx_files_are_searched(env, capsys, path):
    _add_files(env, {path: "alpha\n"})
    _assert_rejected(env, capsys, path, record=_removal("alpha"))


@pytest.mark.parametrize("symbol", ["def alpha", "alpha()", "alpha（）", "items[alpha]", "{alpha}", "a\u3000b"])
def test_symbol_line_carrying_syntax_is_rejected(env, capsys, symbol):
    """夾帶語法的寫法只命中部分引用，不得因此通過。"""
    _add_files(env, {USAGE_FILE: "from lib.a import alpha\n"})
    _assert_rejected(env, capsys, "只寫名稱", record=_removal(symbol))


def test_unreadable_object_is_a_query_failure(env, capsys):
    """git grep 讀不到物件時結束碼仍可能為 0 或 1，只寫 stderr。"""
    _add_files(env, {USAGE_FILE: "from lib.a import alpha\n"})
    blob = _git(env.repo, "rev-parse", f"HEAD:{USAGE_FILE}")
    (env.repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    before = env.ticket_file.read_bytes()
    assert env.mark(record=_removal("alpha")) == 1
    error = capsys.readouterr().err
    assert "引用查詢失敗" in error and "unable to read" in error
    assert env.ticket_file.read_bytes() == before


def test_symbol_absent_at_base_is_rejected(env, capsys):
    """打錯的符號查不到任何檔案，不得因此通過。"""
    _assert_rejected(
        env, capsys, "查無；拼字有誤時更正；只出現在文件的名稱不寫移除行", record=_removal("alhpa")
    )


def test_reference_added_after_base_is_not_counted(env):
    base = env.head()
    _add_files(env, {USAGE_FILE: "from lib.a import alpha\n"})
    assert env.mark(record=_removal("alpha"), base=base) == 0


@pytest.mark.parametrize("failure", ["exit-128", "os-error"])
def test_grep_failure_rejects_and_writes_stderr(env, capsys, monkeypatch, failure):
    real_git = prepared_record._git

    def broken(repo_root, *args):
        if "grep" not in args:
            return real_git(repo_root, *args)
        if failure == "os-error":
            raise OSError("模擬無法執行")
        return subprocess.CompletedProcess(args, 128, b"", b"fatal: simulated")

    monkeypatch.setattr(prepared_record, "_git", broken)
    _assert_rejected(env, capsys, "引用查詢失敗", record=_removal("alpha"))


@pytest.mark.parametrize("word", ["刪除", "移除", "改名"])
def test_missing_removal_line_prints_a_hint(env, capsys, word):
    env.write_ticket(how={"strategy": f"{word} alpha"})
    assert env.mark() == 0
    assert HINT in capsys.readouterr().err


@pytest.mark.parametrize("strategy, record", [
    ("刪除 alpha", _removal("無")),
    ("照做", RECORD),
], ids=["declared-none", "no-removal-word"])
def test_no_hint_when_declared_or_not_removing(env, capsys, strategy, record):
    env.write_ticket(how={"strategy": strategy})
    assert env.mark(record=record) == 0
    assert HINT not in capsys.readouterr().err


@pytest.mark.parametrize("symbols, expected", [
    (["無", "alpha"], "不可同時"),
    ([""], "缺符號"),
    (["<符號>"], "佔位字"),
], ids=["none-and-symbol", "empty", "placeholder"])
def test_malformed_removal_lines(env, capsys, symbols, expected):
    _assert_rejected(env, capsys, expected, record=_removal(*symbols))
