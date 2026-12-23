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
if args[:2] == ["api", "user"]:
    print("me")
elif args[:2] == ["issue", "view"]:
    if os.environ.get("STUB_VIEW_RC", "0") != "0":
        sys.exit(int(os.environ["STUB_VIEW_RC"]))
    print(os.environ.get("STUB_COMMENTS", '{"comments": []}'))
sys.exit(0)
'''

STUB_TICKET = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_TICKET_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
sys.exit(0)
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


def run(env, *args, **overrides):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=env["repo"],
        env={**env["vars"], **overrides},
        capture_output=True,
        text=True,
    )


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
    assert result.returncode == 0
    assert "未查，讀取失敗" in result.stdout
    assert "則未回覆" not in result.stdout


@pytest.mark.parametrize(
    "source, reason",
    [
        ("", "缺核對來源"),
        ("docs/missing.md#冷啟動時間", "不存在"),
        ("docs/notes.md", "要附段名"),
        ("docs/notes.md#熱啟動時間", "找不到段名"),
    ],
)
def test_reply_rejects_bad_source(env, source, reason):
    """E2：核對來源不合格時拒回覆，且沒有發任何留言。"""
    record_submission(env)
    result = run(env, "reply", "7", "--source", source, "--body", "已更正數字")
    assert result.returncode == 1
    assert reason in result.stderr
    assert gh_calls(env) == []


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
