"""備妥狀態判定函式的測試：7 個狀態代號、4 個過期原因、兩層與排除規則。

fixture 在 tmp_path 內 git init；基準之後的變動由各案例自行提交，所以 repo
不跨測試共用。票面子節與指紋由 prepared_record 產生，不手寫雜湊。
"""

import subprocess
import time
from datetime import datetime, timedelta

import pytest

from ticket_system.lib import prepared_state
from ticket_system.lib.managed_subsections import PREPARED_SECTION_HEADING
from ticket_system.lib.prepared_record import CHECK_ITEM_IDS, compute_fingerprint
from ticket_system.lib.prepared_state import OUTDATED_REASON_TEXT, evaluate_prepared_state

TICKET_ID = "9.9.9-W1-001"
TICKET_FILE = f"docs/tickets/{TICKET_ID}.md"
DEPENDENCY_ID = "9.9.9-W1-002"

BASE_FILES = {
    "lib/a.py": "def alpha():\n    return 1\n",
    "lib/read_only.py": "x = 1\n",
    "CHANGELOG.md": "# log\n",
    TICKET_FILE: "票面\n",
}
WRITE_SET = ["lib/a.py", "CHANGELOG.md", "lib/new.py", TICKET_FILE, "lib/read_only.py::read"]
RECORD_LINES = [
    *(f"{item}｜通過｜讀過 lib/a.py" for item in CHECK_ITEM_IDS),
    "錨點｜lib/a.py｜def alpha",
    "新建｜lib/new.py",
]


@pytest.fixture(autouse=True)
def _taipei_timezone(monkeypatch):
    """固定非 UTC 時區：把 completed_at 誤當 UTC 的實作在 UTC 機器上測不出來。"""
    monkeypatch.setenv("TZ", "Asia/Taipei")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True, capture_output=True, text=True,
    )
    return result.stdout.strip()


def _commit(repo, files):
    for path, content in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "fixture")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _commit(root, BASE_FILES)
    return root


def _body(record_lines, heading=PREPARED_SECTION_HEADING):
    return "\n".join([
        "# Execution Log", "",
        "## Problem Analysis", "",
        "### 問題根因", "", "人寫的分析", "",
        f"### {heading}", "",
        "基準：abc", "核對者：someone", "時間：2026-01-01 00:00", "",
        *record_lines, "",
        "### 派發日誌", "", "不屬於紀錄的行", "",
        "---", "",
        "## Solution", "",
    ])


def _ticket(base_commit, record_lines=RECORD_LINES, files=WRITE_SET, **overrides):
    """以 base_commit 標記備妥的票；overrides 在算完指紋後套用，模擬標記後的改動。"""
    ticket = {
        "id": TICKET_ID,
        "type": "IMP",
        "status": "pending",
        "what": "新增 X",
        "where": {"files": list(files)},
        "how": {"strategy": "照做"},
        "acceptance": ["[ ] 條件一"],
        "blockedBy": [],
        "_body": _body(record_lines),
    }
    ticket["prepared_commit"] = base_commit
    ticket["prepared_fingerprint"] = compute_fingerprint(ticket, "\n".join(record_lines))
    ticket.update(overrides)
    return ticket


def _head(repo):
    return _git(repo, "rev-parse", "HEAD")


def _no_dependency(ticket_id):
    raise AssertionError(f"沒有依賴的票不應查詢 {ticket_id}")


def _evaluate(ticket, repo, resolve_ticket=_no_dependency):
    return evaluate_prepared_state(ticket, repo, resolve_ticket=resolve_ticket)


# ---------------------------------------------------------------------------
# 不需讀 git 的狀態
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("overrides", [
    {"type": "ANA"}, {"status": "in_progress"}, {"status": "blocked"}, {"status": "completed"},
])
def test_not_applicable(repo, overrides):
    assert _evaluate(_ticket(_head(repo), **overrides), repo).code == "na"


def test_unmarked_ticket_is_none(repo):
    ticket = _ticket(_head(repo))
    del ticket["prepared_commit"], ticket["prepared_fingerprint"]
    state = _evaluate(ticket, repo)
    assert (state.code, state.base_commit) == ("none", None)


@pytest.mark.parametrize(
    "overrides, expected_reason",
    [
        ({"prepared_commit": "abc123"}, "prepared_commit"),
        ({"prepared_commit": None}, "prepared_commit"),
        ({"prepared_fingerprint": None}, "prepared_fingerprint"),
        ({"_body": _body(RECORD_LINES, heading="別的子節")}, PREPARED_SECTION_HEADING),
        ({"_body": "## Solution\n\n### 備妥核對\n\n甲1｜通過｜x\n"}, PREPARED_SECTION_HEADING),
        ({"_body": _body([*RECORD_LINES, "備註｜x"])}, "不認得的行"),
    ],
    ids=["short-commit", "null-commit", "no-fingerprint", "no-section",
         "section-outside-analysis", "bad-line"],
)
def test_invalid(repo, overrides, expected_reason):
    state = _evaluate(_ticket(_head(repo), **overrides), repo)
    assert state.code == "invalid"
    assert expected_reason in state.reason


# ---------------------------------------------------------------------------
# 無法判定
# ---------------------------------------------------------------------------


def test_unknown_when_base_commit_does_not_exist(repo):
    state = _evaluate(_ticket("0" * 40), repo)
    assert state.code == "unknown"
    assert "不存在" in state.reason


def test_unknown_when_base_is_not_ancestor_of_head(repo):
    main = _head(repo)
    _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, {"lib/side.py": "s = 1\n"})
    _git(repo, "checkout", "-q", "--detach", main)
    state = _evaluate(_ticket(side), repo)
    assert state.code == "unknown"
    assert "祖先" in state.reason


def test_unknown_when_git_cannot_run(repo, monkeypatch):
    ticket = _ticket(_head(repo))
    monkeypatch.setenv("PATH", "")
    state = _evaluate(ticket, repo)
    assert state.code == "unknown"
    assert "git" in state.reason


def test_unknown_when_diff_fails(repo):
    """diff 失敗時不得當成沒有變動。"""
    base = _head(repo)
    ticket = _ticket(base, files=["../outside.py"], record_lines=RECORD_LINES[:7])
    assert _evaluate(ticket, repo).code == "unknown"


# ---------------------------------------------------------------------------
# 過期
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"what": "改過的目標"},
        {"_body": _body([RECORD_LINES[0] + "（改）", *RECORD_LINES[1:]])},
    ],
    ids=["ticket-part", "record-part"],
)
def test_outdated_when_ticket_edited(repo, overrides):
    state = _evaluate(_ticket(_head(repo), **overrides), repo)
    assert (state.code, state.reason) == ("outdated", "fingerprint")


def test_outdated_when_anchor_disappears(repo):
    base = _head(repo)
    _commit(repo, {"lib/a.py": "def renamed():\n    return 1\n"})
    state = _evaluate(_ticket(base), repo)
    assert (state.code, state.reason) == ("outdated", "anchor")


def test_outdated_when_anchored_file_deleted(repo):
    base = _head(repo)
    _git(repo, "rm", "-q", "lib/a.py")
    _git(repo, "commit", "-q", "-m", "rm")
    state = _evaluate(_ticket(base), repo)
    assert (state.code, state.reason) == ("outdated", "anchor")


def test_outdated_when_declared_new_path_exists(repo):
    base = _head(repo)
    _commit(repo, {"lib/new.py": "n = 1\n"})
    state = _evaluate(_ticket(base), repo)
    assert (state.code, state.reason) == ("outdated", "new_path_exists")


@pytest.mark.parametrize(
    "offset_hours, expected",
    [(1, ("outdated", "dependency")), (-1, ("ok", ""))],
    ids=["completed-after-base", "completed-before-base"],
)
def test_dependency_completion_time(repo, offset_hours, expected):
    base = _head(repo)
    base_time = datetime.fromtimestamp(int(_git(repo, "show", "-s", "--format=%ct", base)))
    completed_at = (base_time + timedelta(hours=offset_hours)).isoformat(timespec="seconds")
    dependency = {"id": DEPENDENCY_ID, "completed_at": completed_at}
    state = _evaluate(
        _ticket(base, blockedBy=[DEPENDENCY_ID]), repo, resolve_ticket={DEPENDENCY_ID: dependency}.get
    )
    assert (state.code, state.reason) == expected


@pytest.mark.parametrize("dependency", [None, {}, {"completed_at": None}])
def test_unresolved_or_open_dependency_does_not_count(repo, dependency):
    ticket = _ticket(_head(repo), blockedBy=[DEPENDENCY_ID])
    assert _evaluate(ticket, repo, resolve_ticket=lambda _id: dependency).code == "ok"


def test_default_resolver_reads_ticket_file(repo, tmp_path, monkeypatch):
    dependency_file = tmp_path / "dependency.md"
    dependency_file.write_text(
        f"---\nid: {DEPENDENCY_ID}\ncompleted_at: '2999-01-01T00:00:00'\n---\n\nbody\n",
        encoding="utf-8",
    )
    paths = {DEPENDENCY_ID: dependency_file}
    monkeypatch.setattr(prepared_state, "find_ticket_path_by_id", paths.get)
    ticket = _ticket(_head(repo), blockedBy=[DEPENDENCY_ID])
    assert evaluate_prepared_state(ticket, repo).reason == "dependency"
    paths.clear()
    assert evaluate_prepared_state(ticket, repo).code == "ok"


def _later(repo, base):
    """晚於基準提交時間一小時的本機時間字串。"""
    epoch = int(_git(repo, "show", "-s", "--format=%ct", base))
    return (datetime.fromtimestamp(epoch) + timedelta(hours=1)).isoformat(timespec="seconds")


@pytest.mark.parametrize("blocked_by", [["other", DEPENDENCY_ID], f"other, {DEPENDENCY_ID}"])
def test_every_dependency_is_checked(repo, blocked_by):
    """清單與逗號分隔字串都逐一查詢，不只看第一個。"""
    base = _head(repo)
    completed = {DEPENDENCY_ID: {"completed_at": _later(repo, base)}}
    state = _evaluate(_ticket(base, blockedBy=blocked_by), repo, resolve_ticket=completed.get)
    assert state.reason == "dependency"


def test_annotated_tag_as_base_does_not_raise(repo):
    _git(repo, "tag", "-a", "v1", "-m", "tag")
    ticket = _ticket(_git(repo, "rev-parse", "v1"), blockedBy=[DEPENDENCY_ID])
    assert _evaluate(ticket, repo, resolve_ticket=lambda _id: None).code == "ok"


@pytest.mark.parametrize("content", ["---\n- a\n- b\n---\n", "---\nid: [\n---\n"])
def test_malformed_dependency_file_does_not_raise(repo, tmp_path, monkeypatch, content):
    dependency_file = tmp_path / "dependency.md"
    dependency_file.write_text(content, encoding="utf-8")
    monkeypatch.setattr(prepared_state, "find_ticket_path_by_id", lambda _id: dependency_file)
    ticket = _ticket(_head(repo), blockedBy=[DEPENDENCY_ID])
    assert evaluate_prepared_state(ticket, repo).code == "ok"


@pytest.mark.parametrize(
    "changed, expected",
    [
        ({"lib/a.py": "def alpha():\n    return 2\n"}, "anchor"),
        ({"lib/b.py": "def renamed():\n    pass\n"}, "anchor"),
        ({"lib/new2.py": "n = 1\n"}, "new_path_exists"),
    ],
    ids=["second-literal", "second-file", "second-new-path"],
)
def test_every_anchor_and_new_path_is_checked(repo, changed, expected):
    base = _commit(repo, {"lib/b.py": "def beta():\n    pass\n"})
    record = [
        *RECORD_LINES[:7],
        "錨點｜lib/a.py｜def alpha", "錨點｜lib/a.py｜return 1", "錨點｜lib/b.py｜def beta",
        "新建｜lib/new.py", "新建｜lib/new2.py",
    ]
    files = ["lib/a.py", "lib/b.py", "lib/new.py", "lib/new2.py"]
    ticket = _ticket(base, record_lines=record, files=files)
    assert _evaluate(ticket, repo).code == "ok"
    _commit(repo, changed)
    assert _evaluate(ticket, repo).reason == expected


def test_first_matching_reason_wins(repo):
    """四個條件同時成立時依序回報；逐一解除前一個，露出下一個。"""
    base = _head(repo)
    dependency = {"completed_at": _later(repo, base)}
    _commit(repo, {"lib/a.py": "gone\n", "lib/new.py": "n = 1\n"})

    def reason(**overrides):
        ticket = _ticket(base, blockedBy=[DEPENDENCY_ID], **overrides)
        return _evaluate(ticket, repo, resolve_ticket=lambda _id: dependency).reason

    assert reason(what="改過的目標") == "fingerprint"
    assert reason() == "anchor"
    _commit(repo, {"lib/a.py": BASE_FILES["lib/a.py"]})
    assert reason() == "new_path_exists"
    _git(repo, "rm", "-q", "lib/new.py")
    _git(repo, "commit", "-q", "-m", "rm")
    assert reason() == "dependency"


def test_outdated_reason_text_covers_every_reason():
    assert set(OUTDATED_REASON_TEXT) == {"fingerprint", "anchor", "new_path_exists", "dependency"}
    assert all(isinstance(text, str) and text for text in OUTDATED_REASON_TEXT.values())


# ---------------------------------------------------------------------------
# 有變動與備妥
# ---------------------------------------------------------------------------


def test_ok_when_nothing_changed(repo):
    base = _head(repo)
    state = _evaluate(_ticket(base), repo)
    assert (state.code, state.reason, state.changed_files, state.base_commit) == ("ok", "", [], base)


@pytest.mark.parametrize(
    "changed, expected_code, expected_files",
    [
        ({"CHANGELOG.md": "# log\nmore\n"}, "ok", []),
        ({"lib/a.py": "def alpha():\n    return 2\n"}, "changed", ["lib/a.py"]),
        ({"lib/read_only.py": "x = 2\n"}, "ok", []),
        ({TICKET_FILE: "票面改過\n"}, "ok", []),
        ({"lib/unrelated.py": "u = 1\n"}, "ok", []),
    ],
    ids=["aggregate", "write-file", "read-file", "own-ticket-file", "unrelated"],
)
def test_changed_counts_only_non_aggregate_write_files(repo, changed, expected_code, expected_files):
    base = _head(repo)
    _commit(repo, changed)
    state = _evaluate(_ticket(base), repo)
    assert (state.code, state.changed_files) == (expected_code, expected_files)


def test_only_aggregate_files_ignores_unrelated_changes(repo):
    """濾完為空的寫入集不得交給 git diff：空的路徑清單會變成比對整個 repo。"""
    base = _head(repo)
    _commit(repo, {"lib/a.py": "def alpha():\n    return 2\n", "CHANGELOG.md": "# new\n"})
    record = [*RECORD_LINES[:7], "聚合｜只加一條紀錄"]
    state = _evaluate(_ticket(base, record_lines=record, files=["CHANGELOG.md"]), repo)
    assert (state.code, state.changed_files) == ("ok", [])


def test_working_tree_edits_are_ignored(repo):
    """比較端是 HEAD，不是工作區。"""
    ticket = _ticket(_head(repo))
    (repo / "lib/a.py").write_text("broken\n", encoding="utf-8")
    (repo / "lib/new.py").write_text("n = 1\n", encoding="utf-8")
    assert _evaluate(ticket, repo).code == "ok"


@pytest.mark.parametrize("entry", [" lib/a.py", "lib/a.py ", "lib/a.py ::write"])
def test_surrounding_whitespace_in_path_is_ignored(repo, entry):
    """核對驗證與指紋都先去空白，這裡不去會漏報變動。"""
    base = _head(repo)
    _commit(repo, {"lib/a.py": "def alpha():\n    return 2\n"})
    state = _evaluate(_ticket(base, files=[entry, "", "lib/new.py"]), repo)
    assert (state.code, state.changed_files) == ("changed", ["lib/a.py"])


def test_added_and_deleted_files_count_as_changed(repo):
    """寫入檔沒有錨點也未宣告新建時，新增與刪除仍算變動。"""
    base = _commit(repo, {"lib/b.py": "b = 1\n"})
    ticket = _ticket(base, files=[*WRITE_SET, "lib/b.py", "lib/added.py"])
    _git(repo, "rm", "-q", "lib/b.py")
    _commit(repo, {"lib/added.py": "b = 1\n"})
    assert _evaluate(ticket, repo).changed_files == ["lib/added.py", "lib/b.py"]


def test_path_with_brackets_is_literal(repo):
    """方括號是合法檔名字元，不得被 git 當成樣式。"""
    base = _commit(repo, {"lib/[id].py": "def page():\n    pass\n", "lib/i.py": "i = 1\n"})
    record = [*RECORD_LINES[:7], "錨點｜lib/[id].py｜def page"]
    ticket = _ticket(base, record_lines=record, files=["lib/[id].py"])
    _commit(repo, {"lib/i.py": "i = 2\n"})
    assert _evaluate(ticket, repo).code == "ok"
    _commit(repo, {"lib/[id].py": "def page():\n    return 1\n"})
    assert _evaluate(ticket, repo).changed_files == ["lib/[id].py"]
