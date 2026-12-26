"""備妥核對紀錄模組的測試：文法解析、前置條件驗證、票面指紋、同名檔候選。

fixture 在 tmp_path 內 git init 並提交檔案，不讀本 repo 的程式碼。
"""

import copy
import re
import subprocess
from pathlib import Path

import pytest

from ticket_system.lib.prepared_record import (
    CHECK_ITEM_IDS,
    compute_fingerprint,
    parse_record,
    validate_record,
)

ITEM_LINES = [f"{item}｜通過｜讀過 lib/a.py" for item in CHECK_ITEM_IDS]
ANCHOR_A = "錨點｜lib/a.py｜def alpha"
NEW_FILE = "新建｜lib/new.py"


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


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """兩個提交：base 有 lib/a.py 等；其後新增 lib/late.py。

    整個模組共用一份（建 repo 的 git 子行程占大部分時間），測試只能讀、不得改動。
    """
    root = tmp_path_factory.mktemp("prepared_repo")
    _git(root, "init", "-q")
    base = _commit(root, {
        "lib/a.py": "def alpha():\n    return 1\n",
        "other/dup.py": "x = 1\n",
        "CHANGELOG.md": "# log\n",
        **{f"m{i}/many.py": "y = 1\n" for i in range(7)},
    })
    _commit(root, {
        "lib/late.py": "def late():\n    return 2\n",
        "lib/a.py": "def alpha():\n    return 1\n\n\ndef gamma():\n    return 3\n",
    })
    return root, base


def _ticket(files, **overrides):
    ticket = {
        "type": "IMP",
        "what": "新增 X",
        "where": {"files": files},
        "how": {"strategy": "照做"},
        "acceptance": ["[ ] 條件一", "[ ] 條件二"],
    }
    ticket.update(overrides)
    return ticket


def _validate(repo, files, lines):
    root, base = repo
    return validate_record(parse_record("\n".join(lines)), _ticket(files), root, base)


def _only(messages):
    assert len(messages) == 1, messages
    return messages[0]


# ---- 對照組 ----


def test_complete_record_passes(repo):
    files = ["lib/a.py", "lib/new.py", "CHANGELOG.md", "other/dup.py::read"]
    assert _validate(repo, files, [*ITEM_LINES, ANCHOR_A, NEW_FILE]) == []


# ---- 輸入類別盤點：各類輸入的完整回傳 ----


@pytest.mark.parametrize("files, lines, expected", [
    pytest.param(["lib/a.py", "lib/new.py"], [*ITEM_LINES, ANCHOR_A, NEW_FILE], [],
                 id="complete"),
    pytest.param(["lib/a.py"], [*ITEM_LINES[:2], *ITEM_LINES[3:], ANCHOR_A],
                 ["缺核對項 甲3"], id="missing-item"),
    pytest.param(["lib/a.py"], ["甲1｜不通過｜x", *ITEM_LINES[1:], ANCHOR_A],
                 ["核對項 甲1 的結果為「不通過」，只接受通過或不適用"], id="failed-item"),
    pytest.param(["lib/a.py"], ITEM_LINES, ["寫入檔 lib/a.py 缺錨點"], id="no-anchor"),
    pytest.param(["lib/a.py"], [*ITEM_LINES, "錨點｜lib/a.py｜def beta"],
                 ["錨點不在基準 commit 的 lib/a.py 內容中：def beta"], id="anchor-not-in-base"),
    pytest.param(["lib/late.py"], [*ITEM_LINES, "錨點｜lib/late.py｜def late"],
                 ["寫入檔 lib/late.py 在基準之後才出現，請以較新的 commit 為基準"], id="after-base"),
    pytest.param(["lib/a.py", "lib/dup.py"], [*ITEM_LINES, ANCHOR_A],
                 ["寫入檔 lib/dup.py 不存在，且未宣告新建；同名檔：other/dup.py"],
                 id="undeclared-with-same-name"),
    pytest.param(["lib/a.py", "lib/new.py"], [*ITEM_LINES, ANCHOR_A],
                 ["寫入檔 lib/new.py 不存在，且未宣告新建"], id="undeclared-no-same-name"),
    pytest.param(["lib/a.py"], [*ITEM_LINES, ANCHOR_A, "新建｜lib/a.py"],
                 ["宣告新建的 lib/a.py 已存在"], id="new-path-exists"),
    pytest.param(["lib/a.py", "lib/"], [*ITEM_LINES, ANCHOR_A],
                 ["where.files 含目錄宣告 lib/：先以 ticket track set-where 改成精確路徑"],
                 id="directory"),
    pytest.param(["CHANGELOG.md"], ITEM_LINES,
                 ["既有寫入檔全為聚合檔，須有一行「聚合｜<理由>」且理由非空"], id="aggregate-only"),
    pytest.param(["lib/a.py", "other/dup.py::read"], [*ITEM_LINES, ANCHOR_A], [],
                 id="read-only-entry"),
    pytest.param(["lib//a.py"], [*ITEM_LINES, "新建｜lib//a.py"],
                 ["路徑 lib//a.py 不是正規寫法，請改為 lib/a.py"], id="path-alias"),
    pytest.param(["../x.py"], [*ITEM_LINES, "新建｜../x.py"],
                 ["路徑 ../x.py 指向 repo 之外"], id="path-outside"),
    pytest.param(["lib/*.py"], [*ITEM_LINES, "新建｜lib/*.py"],
                 ["路徑 lib/*.py 含萬用字元，請列出精確路徑"], id="path-wildcard"),
])
def test_input_categories_return_exact_messages(repo, files, lines, expected):
    assert _validate(repo, files, lines) == expected


# ---- 核對項 ----


def test_missing_check_item_is_rejected(repo):
    lines = [line for line in ITEM_LINES if not line.startswith("甲3")]
    assert "甲3" in _only(_validate(repo, ["lib/a.py"], [*lines, ANCHOR_A]))


def test_failed_result_is_rejected(repo):
    lines = [line.replace("甲2｜通過", "甲2｜不通過") for line in ITEM_LINES]
    message = _only(_validate(repo, ["lib/a.py"], [*lines, ANCHOR_A]))
    assert "甲2" in message and "不通過" in message


def test_not_applicable_with_reason_passes(repo):
    lines = [line.replace("甲5｜通過", "甲5｜不適用") for line in ITEM_LINES]
    assert _validate(repo, ["lib/a.py"], [*lines, ANCHOR_A]) == []


@pytest.mark.parametrize("line", ["甲1｜通過｜", "甲1｜通過｜  ", "甲1｜通過"])
def test_empty_basis_is_rejected(repo, line):
    message = _only(_validate(repo, ["lib/a.py"], [line, *ITEM_LINES[1:], ANCHOR_A]))
    assert "甲1" in message and "依據" in message


def test_duplicate_check_item_is_rejected(repo):
    message = _only(_validate(repo, ["lib/a.py"], [*ITEM_LINES, ITEM_LINES[0], ANCHOR_A]))
    assert "甲1" in message and "重複" in message


# ---- 錨點 ----


def test_existing_file_without_anchor_is_rejected(repo):
    message = _only(_validate(repo, ["lib/a.py"], ITEM_LINES))
    assert "lib/a.py" in message and "錨點" in message


def test_anchor_absent_from_base_content_is_rejected(repo):
    message = _only(_validate(repo, ["lib/a.py"], [*ITEM_LINES, "錨點｜lib/a.py｜def beta"]))
    assert "lib/a.py" in message and "def beta" in message


def test_anchor_is_checked_against_base_not_head(repo):
    """def gamma 只在 HEAD、不在基準：以 HEAD 查驗會誤放行。"""
    message = _only(_validate(repo, ["lib/a.py"], [*ITEM_LINES, "錨點｜lib/a.py｜def gamma"]))
    assert "def gamma" in message


def test_every_anchor_of_a_file_is_checked(repo):
    lines = [*ITEM_LINES, ANCHOR_A, "錨點｜lib/a.py｜def beta"]
    assert "def beta" in _only(_validate(repo, ["lib/a.py"], lines))


def test_file_added_after_base_asks_for_newer_commit(repo):
    message = _only(_validate(repo, ["lib/late.py"], [*ITEM_LINES, "錨點｜lib/late.py｜def late"]))
    assert "lib/late.py" in message and "基準之後" in message


def test_anchor_outside_write_set_is_rejected(repo):
    message = _only(_validate(
        repo, ["lib/a.py", "other/dup.py::read"],
        [*ITEM_LINES, ANCHOR_A, "錨點｜other/dup.py｜x = 1"],
    ))
    assert "other/dup.py" in message and "寫入檔" in message


def test_read_only_entry_needs_no_anchor(repo):
    assert _validate(repo, ["lib/a.py", "other/dup.py::read"], [*ITEM_LINES, ANCHOR_A]) == []


# ---- 新建、目錄、聚合 ----


def test_declared_new_path_that_exists_is_rejected(repo):
    message = _only(_validate(repo, ["lib/a.py"], [*ITEM_LINES, ANCHOR_A, "新建｜lib/a.py"]))
    assert "lib/a.py" in message and "已存在" in message


@pytest.mark.parametrize("directory", ["lib/", "lib"])
def test_directory_declaration_is_rejected(repo, directory):
    """不帶結尾斜線的目錄只有以 repo_root 判定才認得。"""
    message = _only(_validate(repo, ["lib/a.py", directory], [*ITEM_LINES, ANCHOR_A]))
    assert directory in message and "set-where" in message


def test_aggregate_only_write_set_requires_reason(repo):
    message = _only(_validate(repo, ["CHANGELOG.md"], ITEM_LINES))
    assert "聚合" in message
    assert _validate(repo, ["CHANGELOG.md"], [*ITEM_LINES, "聚合｜只補版本紀錄"]) == []
    assert "聚合" in _only(_validate(repo, ["CHANGELOG.md"], [*ITEM_LINES, "聚合｜"]))


# ---- 路徑寫法 ----


@pytest.mark.parametrize("alias, hint", [
    ("lib//a.py", "lib/a.py"),
    ("./lib/a.py", "lib/a.py"),
    ("lib/../lib/a.py", "lib/a.py"),
    ("../outside.py", "repo 之外"),
    ("lib/*.py", "萬用字元"),
    ("lib/?.py", "萬用字元"),
])
def test_path_alias_declared_new_is_rejected(repo, alias, hint):
    """別名在 git 查不到，會被當成新檔而免附錨點。"""
    lines = [*ITEM_LINES, ANCHOR_A, f"新建｜{alias}"]
    message = _only(_validate(repo, ["lib/a.py", alias], lines))
    assert alias in message and hint in message


def test_absolute_path_is_rejected_with_relative_form(repo):
    absolute = f"{repo[0]}/lib/a.py"
    message = _only(_validate(repo, [absolute], [*ITEM_LINES, f"新建｜{absolute}"]))
    assert absolute in message and "請改為 lib/a.py" in message
    outside = _only(_validate(repo, ["/etc/hosts"], [*ITEM_LINES, "新建｜/etc/hosts"]))
    assert "repo 之外" in outside


@pytest.mark.parametrize("line", ["新建｜lib//new.py", "錨點｜lib//a.py｜def alpha"])
def test_path_alias_in_record_line_is_rejected(repo, line):
    message = _only(_validate(repo, ["lib/a.py"], [*ITEM_LINES, ANCHOR_A, line]))
    assert "lib//" in message


def test_canonical_path_with_brackets_is_accepted(repo):
    """方括號是合法檔名字元（如路由檔），不當成萬用字元。"""
    lines = [*ITEM_LINES, ANCHOR_A, "新建｜lib/[id].py"]
    assert _validate(repo, ["lib/a.py", "lib/[id].py"], lines) == []


# ---- 同名檔候選 ----


def test_same_name_candidates_only_when_undeclared_and_present(repo):
    with_candidate = _only(_validate(repo, ["lib/a.py", "lib/dup.py"], [*ITEM_LINES, ANCHOR_A]))
    without_candidate = _only(_validate(repo, ["lib/a.py", "lib/new.py"], [*ITEM_LINES, ANCHOR_A]))
    assert "lib/dup.py" in with_candidate and "other/dup.py" in with_candidate
    assert "lib/new.py" in without_candidate and "同名檔" not in without_candidate
    declared = [*ITEM_LINES, ANCHOR_A, "新建｜lib/dup.py"]
    assert _validate(repo, ["lib/a.py", "lib/dup.py"], declared) == []


def test_same_name_candidates_are_capped_at_five(repo):
    message = _only(_validate(repo, ["lib/a.py", "lib/many.py"], [*ITEM_LINES, ANCHOR_A]))
    assert len(re.findall(r"m\d/many\.py", message)) == 5


# ---- 文法 ----


def test_last_field_keeps_further_separators():
    record = parse_record("甲1｜通過｜依據｜含分隔符\n錨點｜a.py｜x｜y\n")
    assert record.items["甲1"].basis == "依據｜含分隔符"
    assert record.anchors == {"a.py": ["x｜y"]}
    assert record.errors == []


@pytest.mark.parametrize("line", [
    "隨手寫的一行", "錨點｜a.py", "錨點｜a.py｜", "新建｜", "豁免｜x.y", "豁免｜x.y｜", "豁免｜｜理由",
])
def test_malformed_line_is_reported_and_rejected(repo, line):
    assert line in _only(parse_record(line).errors)
    assert line in _only(_validate(repo, ["lib/a.py"], [*ITEM_LINES, ANCHOR_A, line]))


def test_exemption_lines_are_collected_by_id(repo):
    lines = ["豁免｜x.one｜理由｜含分隔符", "豁免 ｜ x.two ｜ 另一個理由"]
    record = parse_record("\n".join(lines))
    assert record.exemptions == {"x.one": "理由｜含分隔符", "x.two": "另一個理由"}
    assert record.errors == []
    # 豁免的 id 是否成立由標記命令對當次檢查結果判定，紀錄驗證不管
    assert _validate(repo, ["lib/a.py"], [*ITEM_LINES, ANCHOR_A, *lines]) == []


@pytest.mark.parametrize("reason, accepted", [
    ("<理由>", False), (" <填寫原因> ", False), ("<>", False),
    ("<id> 是字面", True), ("<a> 與 <b>", True), ("字面 <id>", True),
])
def test_exemption_reason_left_as_placeholder_is_rejected(reason, accepted):
    record = parse_record(f"豁免｜x.one｜{reason}")
    assert bool(record.exemptions) is accepted
    assert bool(record.errors) is not accepted


def test_duplicate_exemption_is_rejected():
    record = parse_record("豁免｜x.one｜甲\n豁免｜x.one｜乙")
    assert record.exemptions == {"x.one": "甲"}
    assert "重複" in _only(record.errors)


def test_removal_lines_are_collected_once_each():
    record = parse_record("移除｜alpha\n移除 ｜ Beta \n移除｜alpha")
    assert record.removed_symbols == ["alpha", "Beta"]
    assert record.no_removal is False
    assert record.errors == []
    assert parse_record("移除｜無").no_removal is True


# ---- 指紋 ----


def test_fingerprint_tracks_ticket_content_not_checkbox_or_order():
    record_text = "\n".join(ITEM_LINES)
    ticket = _ticket(["b.py", "a.py"])
    original = compute_fingerprint(ticket, record_text)
    assert re.fullmatch(r"[0-9a-f]{16}\.[0-9a-f]{16}", original)

    changed_files = _ticket(["b.py", "c.py"])
    assert compute_fingerprint(changed_files, record_text) != original

    checked = copy.deepcopy(ticket)
    checked["acceptance"] = ["[x] 條件一", "[ ] 條件二"]
    assert compute_fingerprint(checked, record_text) == original

    assert compute_fingerprint(_ticket([" a.py ", "b.py"]), record_text) == original


@pytest.mark.parametrize("overrides", [
    {"what": "新增 Y"},
    {"how": {"strategy": "改做"}},
    {"acceptance": ["[ ] 條件一"]},
])
def test_fingerprint_ticket_half_changes_with_each_field(overrides):
    before = compute_fingerprint(_ticket(["a.py"]), "甲1｜通過｜x").split(".")
    after = compute_fingerprint(_ticket(["a.py"], **overrides), "甲1｜通過｜x").split(".")
    assert before[0] != after[0] and before[1] == after[1]


def test_fingerprint_record_half_ignores_blank_lines_only():
    ticket = _ticket(["a.py"])
    base = compute_fingerprint(ticket, "甲1｜通過｜x\n甲2｜通過｜y").split(".")
    spaced = compute_fingerprint(ticket, "\n 甲1｜通過｜x \n\n甲2｜通過｜y\n").split(".")
    changed = compute_fingerprint(ticket, "甲1｜通過｜z\n甲2｜通過｜y").split(".")
    assert spaced == base
    assert changed[0] == base[0] and changed[1] != base[1]


def test_fingerprint_record_half_covers_exemptions():
    ticket = _ticket(["a.py"])
    before = compute_fingerprint(ticket, "甲1｜通過｜x").split(".")
    after = compute_fingerprint(ticket, "甲1｜通過｜x\n豁免｜x.one｜誤報").split(".")
    assert after[0] == before[0]
    assert after[1] != before[1]


# ---- 權威同步 ----


def test_check_item_ids_match_readiness_standard():
    path = Path(__file__).resolve().parents[3] / "references" / "implementation-ticket-readiness.md"
    text = path.read_text(encoding="utf-8")
    section = text.split("\n## 核對項\n", 1)[1].split("\n## ", 1)[0]
    documented = re.findall(r"^\| (甲\d+) \|", section, re.MULTILINE)
    assert documented and set(documented) == set(CHECK_ITEM_IDS)
