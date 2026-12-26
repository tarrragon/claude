"""correction.py 測試：gh 與 ticket 以替身取代，不真的讀寫 issue。

E1：票面沒有送件紀錄時印「無已送出的 issue」（結束碼 0），與 gh 不可用時的「未查」（結束碼 3）輸出不同。
E2：缺核對來源、來源檔不存在、文件來源缺段名或段名不存在、回覆內容命中機械掃描，各自拒回覆。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "correction.py"
PROJECT = "acme-shop"
TICKET_ID = "1.0.0-W1-001"
REPLY_MARKER = "<!-- teaching-sync:reply -->"  # 已發出的公開留言帶此字面，改動會使舊回覆失去標記
OWN_REPLY = f"已更正\n\n{REPLY_MARKER}"

STUB_GH = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    sys.exit(int(os.environ.get("STUB_AUTH_RC", "0")))
if args[:2] == ["issue", "view"]:
    if os.environ.get("STUB_VIEW_RC", "0") != "0":
        sys.exit(int(os.environ["STUB_VIEW_RC"]))
    if args[2] == os.environ.get("STUB_VIEW_FAIL_ISSUE"):
        sys.exit(1)
    print(os.environ.get("STUB_COMMENTS", '{"comments": []}'))
elif args[:2] == ["issue", "comment"]:
    sys.exit(int(os.environ.get("STUB_COMMENT_RC", "0")))
sys.exit(0)
'''

STUB_TICKET = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_TICKET_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
sys.exit(int(os.environ.get("STUB_TICKET_RC", "0")))
'''


def comments(*pairs):
    return json.dumps({"comments": [{"author": {"login": a}, "body": b} for a, b in pairs]})


@pytest.fixture
def env(tmp_path):
    repo = tmp_path / PROJECT
    tickets = repo / "docs" / "work-logs" / "v1" / "tickets"
    tickets.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "docs" / "notes.md").write_text("# 量測\n\n## 冷啟動時間\n\n結果。\n", encoding="utf-8")
    (repo / "docs" / "bench.csv").write_text("n,ms\n1,20\n", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("gh", STUB_GH), ("ticket", STUB_TICKET)):
        path = stubs / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
    variables = dict(os.environ)
    variables.update(
        TEACHING_SYNC_GH_BIN=str(stubs / "gh"),
        TEACHING_SYNC_TICKET_BIN=str(stubs / "ticket"),
        STUB_LOG=str(tmp_path / "gh.log"),
        STUB_TICKET_LOG=str(tmp_path / "ticket.log"),
    )
    return {"repo": repo, "tickets": tickets, "vars": variables, "tmp": tmp_path}


def record_submission(env, number=7):
    (env["tickets"] / f"{TICKET_ID}.md").write_text(
        f"## Solution\n\nblog 送件：tarrragon/blog#{number}\n", encoding="utf-8"
    )


def run(env, *args, cwd=None, **overrides):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd or env["repo"],
        env={**env["vars"], **overrides},
        capture_output=True,
        text=True,
    )


def make_source_files(env):
    docs = env["repo"] / "docs"
    sections = (
        "# 量測\n\n## 冷啟動時間\n\n只在內文\n\n````text\n```\n# 區塊內\n````\n"
        "~~~\n## 波浪區塊內\n~~~\n## 區塊後的標題\n## C#\n## 結尾井號 ##\n"
    )
    for name in ("sections.md", "UPPER.MD", "long.markdown"):
        (docs / name).write_text(sections, encoding="utf-8")
    (docs / "bom.md").write_text("# 首行標題\n", encoding="utf-8-sig")
    (docs / "latin.md").write_bytes(b"# \xff\xfe\n")
    (env["tmp"] / "x.csv").write_text("n\n", encoding="utf-8")
    (docs / "outside_link.csv").symlink_to(env["tmp"] / "x.csv")


def gh_calls(env):
    log = Path(env["vars"]["STUB_LOG"])
    return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []


def test_no_submission_differs_from_gh_unavailable(env):
    """E1：無送件紀錄與 gh 不可用，結束碼與輸出皆不同。"""
    none_recorded = run(env, "list", STUB_AUTH_RC="1")
    record_submission(env)
    unavailable = run(env, "list", STUB_AUTH_RC="1")

    assert none_recorded.returncode == 0
    assert "無已送出的 issue" in none_recorded.stdout
    assert unavailable.returncode == 3
    assert "未查" in unavailable.stderr
    assert none_recorded.stdout != unavailable.stdout


def test_list_shows_only_comments_after_own_reply(env):
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments(
        ("blogger", "舊留言，已回覆過"), ("me", OWN_REPLY), ("blogger", "第二處數字不符"),
    ))
    assert result.returncode == 0
    assert "tarrragon/blog#7（來源票 1.0.0-W1-001）：1 則未回覆" in result.stdout
    assert "第二處數字不符" in result.stdout
    assert "舊留言" not in result.stdout


def test_list_without_pending_comments(env):
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments(("blogger", "x"), ("me", OWN_REPLY)))
    assert result.returncode == 0
    assert "0 則未回覆" in result.stdout and "無待回覆的更正" in result.stdout


def test_list_counts_new_comment_from_same_account(env):
    """正向對照：兩端共用同一個 gh 帳號時，blog 端的新留言仍列為待回覆。"""
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments(("me", "第二處數字不符")))
    assert result.returncode == 0
    assert "1 則未回覆" in result.stdout
    assert "第二處數字不符" in result.stdout


@pytest.mark.parametrize(
    "pairs, count",
    [
        pytest.param([], 0, id="no-comment"),
        pytest.param([("me", OWN_REPLY)], 0, id="only-marked"),
        pytest.param([("blogger", "數字不符")], 1, id="only-unmarked-other-account"),
        pytest.param([("me", "改版前的回覆")], 1, id="only-unmarked-own-legacy-reply"),
        pytest.param([("blogger", "舊"), ("me", OWN_REPLY), ("blogger", "已發佈")], 1,
                     id="new-after-marked"),
        pytest.param([("me", "舊"), ("me", OWN_REPLY), ("me", "第二處不符")], 1,
                     id="same-account-new-after-marked"),
    ],
)
def test_list_pending_count_by_input_class(env, pairs, count):
    """待回覆只看標記位置：最後一則帶標記的留言之後、不帶標記的全部留言。"""
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments(*pairs))
    assert result.returncode == 0
    assert f"：{count} 則未回覆" in result.stdout
    assert ("無待回覆的更正" in result.stdout) == (count == 0)


def test_list_reports_unread_comments(env):
    """留言讀取失敗印「未查」，不當成 0 則。"""
    record_submission(env)
    result = run(env, "list", STUB_VIEW_RC="1")
    assert result.returncode == 3
    assert "未查，讀取失敗" in result.stdout
    assert "則未回覆" not in result.stdout
    assert "無待回覆的更正" not in result.stdout


def test_list_excludes_action_traffic(env):
    """觸發 Action 的留言與 Action 回覆不算待回覆，但列出則數。"""
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments(
        ("me", "@claude 請依材料提對齊提案"), ("claude", "提案如下"),
        ("me", "@claude 照提案寫"), ("claude", "已開 PR"),
    ))
    assert result.returncode == 0, result.stderr
    assert "：0 則未回覆" in result.stdout
    assert "不計入：觸發 Action 的留言 2 則、Action 回覆 2 則（內容仍要看過，Action 可能指出材料有誤）" in result.stdout
    assert "無待回覆的更正" in result.stdout


@pytest.mark.parametrize(
    "author, body, pending",
    [
        pytest.param("me", " \n\t@Claude 請看", 0, id="trigger-leading-space-mixed-case"),
        pytest.param("claude[bot]", "提案如下", 0, id="action-bot-login"),
        pytest.param("me", "這段請 @claude 看", 1, id="mention-mid-text"),
        pytest.param("me", "> @claude 請看\n數字不符", 1, id="quoted-trigger"),
        pytest.param("claudette", "數字不符", 1, id="similar-login"),
    ],
)
def test_list_action_traffic_variants(env, author, body, pending):
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments((author, body)))
    assert result.returncode == 0, result.stderr
    assert f"：{pending} 則未回覆" in result.stdout
    assert ("不計入：" in result.stdout) == (pending == 0)


@pytest.mark.parametrize(
    "body, pending",
    [
        pytest.param(f"還是不符\n\n> {REPLY_MARKER}", 1, id="quoted-marker"),
        pytest.param(f"回覆裡的 {REPLY_MARKER}", 1, id="inline-marker"),
        pytest.param(f"{OWN_REPLY}  \r\n\r\n", 0, id="own-reply-trailing-blank-lines"),
    ],
)
def test_quoted_marker_is_not_own_reply(env, body, pending):
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=comments(("blogger", body)))
    assert result.returncode == 0, result.stderr
    assert f"：{pending} 則未回覆" in result.stdout


@pytest.mark.parametrize(
    "payload, pending",
    [
        pytest.param({"comments": None}, 0, id="null-comments"),
        pytest.param({"comments": [{"author": None, "body": "數字不符"}]}, 1, id="null-author"),
        pytest.param({"comments": [{"author": {"login": "blogger"}, "body": None}]}, 1, id="null-body"),
    ],
)
def test_list_tolerates_null_fields(env, payload, pending):
    record_submission(env)
    result = run(env, "list", STUB_COMMENTS=json.dumps(payload))
    assert result.returncode == 0, result.stderr
    assert f"：{pending} 則未回覆" in result.stdout
    assert "None" not in result.stdout


def add_submission(env, ticket_id, number):
    (env["tickets"] / f"{ticket_id}.md").write_text(
        f"blog 送件：tarrragon/blog#{number}\n", encoding="utf-8"
    )


def test_list_partial_failure(env):
    """一則讀取失敗時其他照列，且不宣稱沒有待回覆。"""
    record_submission(env)
    add_submission(env, "1.0.0-W1-002", 8)
    result = run(env, "list", STUB_VIEW_FAIL_ISSUE="7")
    assert result.returncode == 3
    assert "tarrragon/blog#8（來源票 1.0.0-W1-002）：0 則未回覆" in result.stdout
    assert "無待回覆的更正" not in result.stdout
    assert "未查：#7" in result.stderr


def test_list_unparsable_comments_exits_degraded(env):
    record_submission(env)
    add_submission(env, "1.0.0-W1-002", 8)
    result = run(env, "list", STUB_COMMENTS="not json")
    assert result.returncode == 3
    assert "未查：#7、#8" in result.stderr
    assert "無待回覆的更正" not in result.stdout


def test_list_duplicate_issue_reports_both_tickets(env):
    record_submission(env)
    add_submission(env, "1.0.0-W1-002", 7)
    result = run(env, "list")
    assert result.returncode == 0
    assert TICKET_ID in result.stderr and "1.0.0-W1-002" in result.stderr
    assert "（來源票 1.0.0-W1-002）" in result.stdout
    assert "teaching-sync correct" not in result.stderr


@pytest.mark.parametrize(
    "source, reason",
    [
        ("", "缺核對來源"),
        ("docs/missing.md#冷啟動時間", "不存在"),
        ("docs/notes.md", "要附段名"),
        ("docs/notes.md#熱啟動時間", "找不到段名"),
        ("../x.csv", "須在 repo 內"),
        ("{tmp}/x.csv", "須在 repo 內"),
        ("docs/outside_link.csv", "須在 repo 內"),
        ("docs/UPPER.MD", "要附段名"),
        ("docs/long.markdown", "要附段名"),
        ("docs/sections.md#只在內文", "須為標題全文"),
        ("docs/sections.md#冷啟動", "須為標題全文"),
        ("docs/sections.md#區塊內", "須為標題全文"),
        ("docs/sections.md#波浪區塊內", "須為標題全文"),
        ("docs/latin.md#冷啟動時間", "不是 UTF-8 文字檔"),
    ],
)
def test_reply_rejects_bad_source(env, source, reason):
    """E2：核對來源不合格時拒回覆，且沒有發任何留言。"""
    record_submission(env)
    make_source_files(env)
    result = run(env, "reply", "7", "--source", source.format(tmp=env["tmp"]), "--body", "已更正數字")
    assert result.returncode == 1
    assert reason in result.stderr
    assert "Traceback" not in result.stderr
    assert gh_calls(env) == []


@pytest.mark.parametrize(
    "source",
    [
        "{repo}/docs/bench.csv",
        "docs/sections.md#冷啟動時間",
        "docs/sections.md#區塊後的標題",
        "docs/sections.md#C#",
        "docs/sections.md#結尾井號",
        "docs/bom.md#首行標題",
        "docs/long.markdown#冷啟動時間",
    ],
)
def test_reply_accepts_good_source(env, source):
    """正向對照：完整標題、量測檔與 repo 內絕對路徑放行。"""
    record_submission(env)
    make_source_files(env)
    result = run(env, "reply", "7", "--source", source.format(repo=env["repo"]), "--body", "已更正數字")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("body", ["", "  \n\t "])
def test_reply_rejects_blank_body(env, body):
    record_submission(env)
    result = run(env, "reply", "7", "--source", "docs/bench.csv", "--body", body)
    assert result.returncode == 1
    assert "拒回覆：回覆內容是空的" in result.stderr
    assert gh_calls(env) == []


@pytest.mark.parametrize(
    "repo_name, git, extra, body, code, message",
    [
        pytest.param("app", True, [], "已更正", 1, "為單一詞", id="single-word-unspecified"),
        pytest.param("app", True, ["--project-name", "my-shop"], "已更正", 0, "", id="single-word-specified"),
        pytest.param("app", True, ["--project-name", "my-shop"], "在 my-shop 更正", 1, "[來源專案名]",
                     id="single-word-specified-leak"),
        pytest.param("plain-dir", False, [], "已更正", 1, "無法判定來源專案名", id="no-git-unspecified"),
        pytest.param("plain-dir", False, ["--project-name", "my-shop"], "已更正", 0, "",
                     id="no-git-specified"),
    ],
)
def test_reply_project_name_resolution(env, repo_name, git, extra, body, code, message):
    cwd = env["tmp"] / repo_name
    tickets = cwd / "docs" / "work-logs" / "v1" / "tickets"
    tickets.mkdir(parents=True)
    if git:
        subprocess.run(["git", "init", "-q", str(cwd)], check=True)
    record_submission({"tickets": tickets})
    (cwd / "bench.csv").write_text("n,ms\n", encoding="utf-8")
    result = run(env, "reply", "7", "--source", "bench.csv", "--body", body, *extra, cwd=cwd)
    assert result.returncode == code, result.stderr
    assert message in result.stderr
    posted = [c for c in gh_calls(env) if c[:2] == ["issue", "comment"]]
    assert len(posted) == (1 if code == 0 else 0)


@pytest.mark.parametrize(
    "body, category",
    [
        (f"已在 {PROJECT} 更正", "來源專案名"),
        ("見 /Users/someone/x", "本機路徑"),
        ("見 1.0.0-W1-001", "ticket ID"),
        ("寄到 a@example.com", "email"),
        ("連到 root@10.0.0.1", "user@host"),
        ("@claude 請看", "會觸發 blog Action 的字樣"),
        ("取自 ssh://host/x", "SSH URL"),
        ("見 github.com/someone/thing", "非 blog 的 repo 名"),
    ],
)
def test_reply_scan_categories(env, body, category):
    record_submission(env)
    result = run(env, "reply", "7", "--source", "docs/bench.csv", "--body", body)
    assert result.returncode == 1
    assert f"[{category}]" in result.stderr
    assert gh_calls(env) == []


def test_reply_comment_failure_exits_degraded(env):
    record_submission(env)
    result = run(env, "reply", "7", "--source", "docs/bench.csv", "--body", "已更正", STUB_COMMENT_RC="1")
    assert result.returncode == 3
    assert "gh issue comment 失敗" in result.stderr
    assert "結果不明" not in result.stderr
    assert not Path(env["vars"]["STUB_TICKET_LOG"]).exists()


def test_reply_comment_timeout_reports_unknown_result(env, monkeypatch, capsys):
    """gh() 回 None（逾時）時留言可能已送出，訊息要求先查再重送。"""
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import correction

    record_submission(env)
    monkeypatch.setattr(correction, "preflight_gh", lambda: None)
    monkeypatch.setattr(correction, "gh", lambda args: None)
    code = correction.cmd_reply(env["repo"], 7, "docs/bench.csv", "已更正", [PROJECT])
    assert code == 3
    assert "結果不明，先查 #7 的留言再重送" in capsys.readouterr().err


def test_reply_writeback_failure_exit_code(env):
    record_submission(env)
    result = run(env, "reply", "7", "--source", "docs/bench.csv", "--body", "已更正", STUB_TICKET_RC="1")
    assert result.returncode == 4
    assert "回寫 1.0.0-W1-001 失敗" in result.stderr


def test_reply_rejects_leaking_body(env):
    """E2：回覆會公開，內容命中機械掃描時拒回覆。"""
    record_submission(env)
    result = run(env, "reply", "7", "--source", "docs/notes.md#冷啟動時間",
                 "--body", f"已在 {PROJECT} 更正")
    assert result.returncode == 1
    assert "[來源專案名]" in result.stderr
    assert gh_calls(env) == []


def test_reply_rejects_unknown_issue(env):
    record_submission(env)
    result = run(env, "reply", "8", "--source", "docs/bench.csv", "--body", "已更正")
    assert result.returncode == 1
    assert "不在本專案票面" in result.stderr


@pytest.mark.parametrize("source", ["docs/notes.md#冷啟動時間", "docs/bench.csv"])
def test_reply_posts_and_logs_source_locally(env, source):
    record_submission(env)
    result = run(env, "reply", "7", "--source", source, "--body", "已更正：中位數為 20 ms")
    assert result.returncode == 0
    comment = [c for c in gh_calls(env) if c[:2] == ["issue", "comment"]]
    assert len(comment) == 1
    body = comment[0][comment[0].index("--body") + 1]
    assert body.count(REPLY_MARKER) == 1
    assert source not in body  # 核對來源只回寫本地票
    log = [json.loads(l) for l in Path(env["vars"]["STUB_TICKET_LOG"]).read_text().splitlines()]
    assert log == [["track", "append-log", TICKET_ID, "--section", "Solution",
                    f"blog 更正回覆：tarrragon/blog#7；核對來源：{source}"]]
