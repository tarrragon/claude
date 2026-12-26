"""submit_material.py 測試：gh 與 ticket 以替身執行檔取代，不真的發 issue。

E1：同一份材料的乾淨版本送出、含細節版本拒送，兩者輸出不同。
E2：機械掃描每一類各一個應被擋的輸入；缺換名測試自檢句、身分欄位不合格也要拒送。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "submit_material.py"
TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "blog-material.md"
PROJECT = "acme-shop"

CLEAN_MATERIAL = """---
title: 並行提交時共用 index 會吸入他人的暫存檔
form: 事後檢討
topic: git
category: inbox
---

## 背景

兩個 session 共用同一個 working tree 時，各自 git add 後提交。

## 主張

### 主張 1：pathspec 提交會丟棄既有 index

- 身分：實測
- 條件：macOS、git 2.4x、N=5、量測點為 commit 後的 git show --stat
- 重現：附在本 issue 的重現腳本段

說明。

## 換名測試

換名測試：把專案名換成任何名稱，git index 的行為都相同。
"""

STUB_GH = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    sys.exit(int(os.environ.get("STUB_AUTH_RC", "0")))
if args[:2] == ["label", "list"]:
    print(os.environ.get("STUB_LABELS", "[]"))
    sys.exit(int(os.environ.get("STUB_LABEL_LIST_RC", "0")))
if args[:2] == ["issue", "list"]:
    print(os.environ.get("STUB_ISSUES", "[]"))
    sys.exit(int(os.environ.get("STUB_ISSUE_LIST_RC", "0")))
if args[:2] == ["issue", "create"]:
    print("https://github.com/tarrragon/blog/issues/7")
    sys.exit(int(os.environ.get("STUB_CREATE_RC", "0")))
if args[:2] == ["issue", "view"]:
    print(os.environ.get("STUB_COMMENTS", '{"comments": []}'))
    sys.exit(int(os.environ.get("STUB_VIEW_RC", "0")))
sys.exit(0)
'''

STUB_TICKET = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_TICKET_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(sys.argv[1:], ensure_ascii=False) + "\n")
sys.exit(int(os.environ.get("STUB_TICKET_RC", "0")))
'''


@pytest.fixture
def env(tmp_path):
    repo = tmp_path / PROJECT
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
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
    return {"repo": repo, "vars": variables, "tmp": tmp_path}


def submit(env, text, *extra, **overrides):
    material = env["tmp"] / "material.md"
    material.write_text(text, encoding="utf-8")
    variables = {**env["vars"], **overrides}
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(material), *extra],
        cwd=env["repo"],
        env=variables,
        capture_output=True,
        text=True,
    )


def gh_calls(env):
    log = Path(env["vars"]["STUB_LOG"])
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def issue_create_call(env):
    calls = [c for c in gh_calls(env) if c[:2] == ["issue", "create"]]
    assert len(calls) == 1
    return calls[0]


def test_clean_and_detailed_versions_differ(env):
    """E1：乾淨版本送出、含細節版本拒送，結束碼與輸出皆不同。"""
    clean = submit(env, CLEAN_MATERIAL)
    clean_calls = gh_calls(env)
    detailed = submit(env, CLEAN_MATERIAL.replace("兩個 session", f"{PROJECT} 的兩個 session"))

    assert clean.returncode == 0
    assert detailed.returncode == 1
    assert clean.stdout != detailed.stdout
    assert "tarrragon/blog#7" in clean.stdout
    assert "來源專案名" in detailed.stderr
    assert gh_calls(env) == clean_calls  # 拒送時沒有任何 gh 呼叫


def test_issue_has_labels_and_no_project_name(env):
    result = submit(env, CLEAN_MATERIAL)
    assert result.returncode == 0
    call = issue_create_call(env)
    assert call[call.index("-R") + 1] == "tarrragon/blog"
    labels = [call[i + 1] for i, arg in enumerate(call) if arg == "--label"]
    assert labels == ["form:事後檢討", "topic:git", "category:inbox"]
    title = call[call.index("--title") + 1]
    body = call[call.index("--body") + 1]
    assert PROJECT not in title and PROJECT not in body
    label_creates = [c for c in gh_calls(env) if c[:2] == ["label", "create"]]
    assert [c[2] for c in label_creates] == labels


@pytest.mark.parametrize(
    "inserted, category",
    [
        (f"在 {PROJECT.upper()} 裡發生", "來源專案名"),
        ("檔案在 /Users/someone/work/notes.md", "本機路徑"),
        ("檔案在 /home/someone/notes.md", "本機路徑"),
        ("見 3.9.2-W1-123 的紀錄", "ticket ID"),
        ("聯絡 someone@example.com", "email"),
        ("參考 tarrragon/claude 的實作", "非 blog 的 repo 名"),
        ("參考 https://github.com/other/private-repo", "非 blog 的 repo 名"),
        # 以下為 3.10.0-W1-502 補上的漏擋類別，每類至少一個該紅輸入（E2）
        ("見 tarrragon/blog-private 的設定", "非 blog 的 repo 名"),
        ("參考tarrragon/claude的實作", "非 blog 的 repo 名"),
        ("見3.9.2-W1-123的紀錄", "ticket ID"),
        (r"檔案在 C:\Users\someone\notes.md", "本機路徑"),
        ("設定在 ~/work/notes.md", "本機路徑"),
        ("暫存在/private/var/folders/xy", "本機路徑"),
        ("工具在 /opt/tools/bin", "本機路徑"),
        ("資料在 /Volumes/Data/notes", "本機路徑"),
        ("掛載在 /mnt/data/notes", "本機路徑"),
        ("參考 https://gitlab.com/other/private-repo", "非 blog 的 repo 名"),
        ("參考 git.example.org/other/private-repo", "非 blog 的 repo 名"),
        ("見 other/private-repo#12 的討論", "非 blog 的 repo 名"),
        ("clone other/private-repo.git 後", "非 blog 的 repo 名"),
        ("登入 deploy@buildbox 後", "user@host"),
        ("遠端是 git@github.com:other/repo.git", "SSH URL"),
        ("遠端是 ssh://deploy@buildbox/srv/repo", "SSH URL"),
    ],
)
def test_scan_rejects_each_category(env, inserted, category):
    """E2：每類掃描規則各一個應被擋的輸入，拒送並列出行號與類別。"""
    text = CLEAN_MATERIAL.replace("說明。", f"說明。{inserted}")
    result = submit(env, text)
    assert result.returncode == 1
    assert f"[{category}]" in result.stderr
    assert "第 " in result.stderr and " 行" in result.stderr
    assert gh_calls(env) == []


def test_blog_repo_reference_is_allowed(env):
    text = CLEAN_MATERIAL.replace("說明。", "說明。相關文章在 tarrragon/blog。")
    assert submit(env, text).returncode == 0


@pytest.mark.parametrize(
    "inserted",
    [
        "相關文章在tarrragon/blog的文章",
        "見 https://github.com/tarrragon/blog/issues/7",
        "見 tarrragon/blog#7",
        "文章在 https://tarrragon.github.io/blog/monitoring/",
        "本文以 v3.9.2 版號為例",
        "用 actions/checkout@v4 取程式碼",
        "以 npm i foo@latest 安裝",
        "文件在 https://example.com/home/page",
        "macOS/Linux 皆同",
    ],
)
def test_scan_allows_non_leaking_references(env, inserted):
    """收緊樣式後，blog 自身、版號與常見非洩漏寫法仍放行（與上方該紅輸入成對照）。"""
    text = CLEAN_MATERIAL.replace("說明。", f"說明。{inserted}")
    result = submit(env, text)
    assert result.returncode == 0, result.stderr


def test_worktree_and_remote_names_are_forbidden(env):
    """worktree 目錄名帶後綴時，主 checkout 名與 origin repo 名仍要被擋。"""
    repo = env["repo"]
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "init"],
                   check=True, env={**env["vars"], "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    "git@github.com:someone/hidden-remote.git"], check=True)
    worktree = env["tmp"] / f"{PROJECT}-feature-x"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(worktree)], check=True)
    material = env["tmp"] / "material.md"
    for leaked in (PROJECT, "hidden-remote"):
        material.write_text(CLEAN_MATERIAL.replace("說明。", f"說明。來自 {leaked}。"), encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPT), str(material), "--dry-run"],
                                cwd=worktree, env=env["vars"], capture_output=True, text=True)
        assert result.returncode == 1, leaked
        assert "[來源專案名]" in result.stderr


def test_project_name_option_adds_forbidden_name(env):
    text = CLEAN_MATERIAL.replace("說明。", "說明。來自 secret-app。")
    assert submit(env, text).returncode == 0
    assert submit(env, text, "--project-name", "secret-app").returncode == 1


def test_missing_self_check_sentence_rejected(env):
    """E2：缺換名測試自檢句時拒送。"""
    text = CLEAN_MATERIAL.replace("換名測試：把專案名換成任何名稱，git index 的行為都相同。", "")
    result = submit(env, text)
    assert result.returncode == 1
    assert "缺換名測試自檢句" in result.stderr
    assert gh_calls(env) == []


@pytest.mark.parametrize("value", ["", "猜的"])
def test_invalid_identity_rejected(env, value):
    """E2：身分欄位空白或不屬允許值時拒送。"""
    text = CLEAN_MATERIAL.replace("- 身分：實測", f"- 身分：{value}")
    result = submit(env, text)
    assert result.returncode == 1
    assert "身分欄位" in result.stderr


def test_unfilled_template_rejected(env):
    """範本原樣送出必須被擋：佔位符不是合法身分值。"""
    result = submit(env, TEMPLATE.read_text(encoding="utf-8"))
    assert result.returncode == 1
    assert gh_calls(env) == []


def test_gh_unauthenticated_degrades_visibly(env):
    result = submit(env, CLEAN_MATERIAL, STUB_AUTH_RC="1")
    assert result.returncode == 3
    assert "未送出" in result.stderr
    assert [c for c in gh_calls(env) if c[:2] == ["issue", "create"]] == []


def test_gh_missing_degrades_visibly(env):
    result = submit(env, CLEAN_MATERIAL, TEACHING_SYNC_GH_BIN=str(env["tmp"] / "no-such-gh"))
    assert result.returncode == 3
    assert "找不到 gh" in result.stderr


def test_dry_run_does_not_call_gh(env):
    result = submit(env, CLEAN_MATERIAL, "--dry-run")
    assert result.returncode == 0
    assert gh_calls(env) == []


def test_source_ticket_write_back(env):
    result = submit(env, CLEAN_MATERIAL, "--source-ticket", "9.9.9-W1-001")
    assert result.returncode == 0
    calls = [json.loads(line) for line in Path(env["vars"]["STUB_TICKET_LOG"]).read_text().splitlines()]
    assert calls == [
        ["track", "append-log", "9.9.9-W1-001", "--section", "Solution", "blog 送件：tarrragon/blog#7"]
    ]
    body = issue_create_call(env)
    assert "9.9.9-W1-001" not in " ".join(body)


def test_write_back_failure_is_visible(env):
    result = submit(env, CLEAN_MATERIAL, "--source-ticket", "9.9.9-W1-001", STUB_TICKET_RC="1")
    assert result.returncode == 4
    assert "已建立" in result.stderr and "手動執行" in result.stderr


def test_without_source_ticket_no_write_back(env):
    assert submit(env, CLEAN_MATERIAL).returncode == 0
    assert not Path(env["vars"]["STUB_TICKET_LOG"]).exists()


# --- 送件成功後附帶列出既有送件的待回覆更正 ---

ONE_PENDING = json.dumps({"comments": [{"author": {"login": "blogger"}, "body": "數字不符"}]})
PENDING_LINE = "tarrragon/blog#3：1 則"


@pytest.fixture
def submitted_env(env):
    """本專案已有一筆送件紀錄（#3）。"""
    tickets = env["repo"] / "docs" / "work-logs" / "v1" / "tickets"
    tickets.mkdir(parents=True)
    (tickets / "1.0.0-W1-001.md").write_text("blog 送件：tarrragon/blog#3\n", encoding="utf-8")
    return env


def test_pending_replies_listed_only_when_present(submitted_env):
    """E1：同一 fixture 有 1 則與 0 則待回覆，輸出不同，結束碼皆 0。"""
    pending = submit(submitted_env, CLEAN_MATERIAL, STUB_COMMENTS=ONE_PENDING)
    none = submit(submitted_env, CLEAN_MATERIAL)
    assert pending.returncode == none.returncode == 0
    assert PENDING_LINE in pending.stdout and "/teaching-sync correct" in pending.stdout
    assert "待回覆" not in none.stdout


def test_pending_replies_unread_is_not_zero(submitted_env):
    result = submit(submitted_env, CLEAN_MATERIAL, STUB_VIEW_RC="1")
    assert result.returncode == 0
    assert "待回覆更正：未查" in result.stderr
    assert "待回覆" not in result.stdout


def test_pending_replies_listed_when_write_back_fails(submitted_env):
    result = submit(submitted_env, CLEAN_MATERIAL, "--source-ticket", "9.9.9-W1-001",
                    STUB_COMMENTS=ONE_PENDING, STUB_TICKET_RC="1")
    assert result.returncode == 4
    assert PENDING_LINE in result.stdout


def test_pending_replies_error_does_not_skip_write_back(submitted_env):
    """issue 已公開，附帶查詢拋例外時仍要回寫來源票。"""
    broken = submitted_env["repo"] / "docs" / "work-logs" / "v1" / "tickets" / "broken.md"
    broken.write_bytes(b"\xff\xfe\xff")
    result = submit(submitted_env, CLEAN_MATERIAL, "--source-ticket", "9.9.9-W1-001")
    assert result.returncode == 0
    assert "待回覆更正：未查" in result.stderr
    assert "tarrragon/blog#7" in Path(submitted_env["vars"]["STUB_TICKET_LOG"]).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "text, extra, overrides, code",
    [
        pytest.param(CLEAN_MATERIAL, ["--dry-run"], {}, 0, id="dry-run"),
        pytest.param(CLEAN_MATERIAL.replace("換名測試：", "自檢："), [], {}, 1, id="rejected"),
        pytest.param(CLEAN_MATERIAL, [], {"STUB_AUTH_RC": "1"}, 3, id="gh-unavailable"),
    ],
)
def test_pending_replies_not_queried_when_not_submitted(submitted_env, text, extra, overrides, code):
    result = submit(submitted_env, text, *extra, STUB_COMMENTS=ONE_PENDING, **overrides)
    assert result.returncode == code
    assert "待回覆" not in result.stdout + result.stderr
    calls = gh_calls(submitted_env)
    assert [c for c in calls if c[:2] == ["issue", "view"]] == []
    if code != 3:
        assert calls == []


# --- 3.10.0-W1-503：專案名變形、cwd 與來源不同、短名 ---


@pytest.mark.parametrize(
    "inserted",
    [
        "在 acme_shop 裡發生",
        "在 acme shop 裡發生",
        "在 AcmeShop 裡發生",
        "在 AcmeShopApp 裡發生",
        "在 acme-\nshop 裡發生",  # 跨行（切半在行尾）
        "在 ａｃｍｅ－ｓｈｏｐ 裡發生",  # 全形
        "在 acme\u200b-shop 裡發生",  # 零寬字元
        "在 ac\u200bme-shop 裡發生",  # 零寬字元切在詞中
        "在acme-shop裡發生",  # 中文緊鄰
    ],
)
def test_project_name_variants_rejected(env, inserted):
    """E2：專案名的各種變形都要被擋，並回報類別與行號。"""
    text = CLEAN_MATERIAL.replace("說明。", f"說明。{inserted}")
    result = submit(env, text, "--dry-run")
    assert result.returncode == 1, inserted
    assert "[來源專案名]" in result.stderr
    assert "第 " in result.stderr


def test_collected_names_are_listed_on_stderr(env):
    """實際收集到的來源專案名寫到 stderr，偵測漏收時看得出來。"""
    result = submit(env, CLEAN_MATERIAL, "--dry-run")
    assert result.returncode == 0
    assert "來源專案名：" in result.stderr and PROJECT in result.stderr


def _init_repo(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def test_material_from_other_repo_requires_project_name(env):
    """E1：材料位於 cwd 以外的 repo 時，未指定 --project-name 拒送，指定後放行。"""
    other = _init_repo(env["tmp"] / "other-proj")
    material = other / "material.md"
    material.write_text(CLEAN_MATERIAL, encoding="utf-8")
    base = [sys.executable, str(SCRIPT), str(material), "--dry-run"]
    run = lambda *extra: subprocess.run(  # noqa: E731
        [*base, *extra], cwd=env["repo"], env=env["vars"], capture_output=True, text=True
    )
    without = run()
    with_name = run("--project-name", "other-proj")
    assert without.returncode == 1
    assert "--project-name" in without.stderr
    assert with_name.returncode == 0, with_name.stderr


def test_material_from_other_repo_scans_that_repo_name(env):
    other = _init_repo(env["tmp"] / "other-proj")
    material = other / "material.md"
    material.write_text(CLEAN_MATERIAL.replace("說明。", "說明。來自 other_proj。"), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(material), "--dry-run", "--project-name", "x-y-z"],
        cwd=env["repo"], env=env["vars"], capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert "[來源專案名]" in result.stderr


@pytest.fixture
def short_env(env):
    """目錄名為單一詞（app）的 repo。"""
    repo = _init_repo(env["tmp"] / "app")
    return {**env, "repo": repo}


def test_single_word_project_requires_project_name(short_env):
    """E1：單一詞專案名無法與一般用字區分，未指定 --project-name 時拒送並要求指定。"""
    text = CLEAN_MATERIAL.replace("說明。", "說明。the app crashed。")
    without = submit(short_env, text, "--dry-run")
    with_name = submit(short_env, text, "--dry-run", "--project-name", "my-secret-app")
    assert without.returncode == 1
    assert "--project-name" in without.stderr and "app" in without.stderr
    assert with_name.returncode == 0, with_name.stderr


def test_explicit_short_name_uses_word_boundary(short_env):
    """明確指定的單一詞以詞界比對：整詞擋下，作為其他詞的一部分不擋。"""
    blocked = CLEAN_MATERIAL.replace("說明。", "說明。用 api 呼叫。")
    allowed = CLEAN_MATERIAL.replace("說明。", "說明。rapid 與 apis 不算。")
    assert submit(short_env, blocked, "--dry-run", "--project-name", "api").returncode == 1
    assert submit(short_env, allowed, "--dry-run", "--project-name", "api").returncode == 0


# --- 3.10.0-W1-506：Action 觸發字樣、佔位值、身分欄位與 email 邊界 ---


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(CLEAN_MATERIAL.replace("說明。", "說明。請 @claude 看。"), id="body"),
        pytest.param(CLEAN_MATERIAL.replace("title: 並行", "title: @Claude 並行"), id="title"),
    ],
)
def test_action_trigger_rejected(env, text):
    result = submit(env, text)
    assert result.returncode == 1
    assert "會觸發 blog Action 的字樣" in result.stderr
    assert gh_calls(env) == []


def test_frontmatter_values(env):
    """佔位值拒送、未閉合指出原因、成對引號不進標籤。"""
    placeholder = submit(env, CLEAN_MATERIAL.replace("form: 事後檢討", "form: <實作紀錄｜取捨>"))
    assert placeholder.returncode == 1
    assert "frontmatter 欄位 form 仍是範本佔位字：<實作紀錄｜取捨>" in placeholder.stderr

    unclosed = submit(env, CLEAN_MATERIAL.replace("category: inbox\n---", "category: inbox"))
    assert unclosed.returncode == 1
    assert "frontmatter 沒有結尾的 ---" in unclosed.stderr
    assert "缺欄位" not in unclosed.stderr
    assert gh_calls(env) == []

    for quoted in ('"實測"', "'實測'"):
        Path(env["vars"]["STUB_LOG"]).unlink(missing_ok=True)
        result = submit(env, CLEAN_MATERIAL.replace("form: 事後檢討", f"form: {quoted}"))
        assert result.returncode == 0, result.stderr
        assert "form:實測" in issue_create_call(env)


SECOND_CLAIM = "### 主張 2：第二條\n\n- 條件：x\n\n## 換名測試"


def test_each_claim_needs_identity(env):
    text = CLEAN_MATERIAL.replace("## 換名測試", SECOND_CLAIM)
    lineno = text.splitlines().index("### 主張 2：第二條") + 1
    result = submit(env, text)
    assert result.returncode == 1
    assert f"第 {lineno} 行的主張沒有身分欄位" in result.stderr
    assert gh_calls(env) == []

    blank = submit(env, text.replace("- 條件：x", "- 身分："))
    assert blank.returncode == 1
    assert "拒送：1 項" in blank.stderr

    no_heading = CLEAN_MATERIAL.replace("### 主張 1：", "### ")
    assert submit(env, no_heading, "--dry-run").returncode == 0
    missing_all = submit(env, no_heading.replace("- 身分：實測", ""), "--dry-run")
    assert missing_all.returncode == 1
    assert "材料沒有任何" in missing_all.stderr


@pytest.mark.parametrize(
    "inserted, category",
    [
        ("用 node@20.1.0 。", None),
        ("用 pkg@1.2.3-beta 。", None),
        ("寄 a@b.com 。", "email"),
        ("寄 a@b.com.tw 。", "email"),
        ("登入 root@10.0.0.1 後", "user@host"),
        ("login root@10.0.0.1.", "user@host"),
        ("登入 user+tag@10.0.0.1 後", "user@host"),
        ("路徑 /root@10.0.0.1 後", "user@host"),
        # 五段以上不是 IPv4，兩條規則都不命中；記錄現行判定
        ("登入 root@10.0.0.1.2 後", None),
        ("登入 x@1.2.3.4.5 後", None),
    ],
)
def test_email_rule_boundaries(env, inserted, category):
    result = submit(env, CLEAN_MATERIAL.replace("說明。", f"說明。{inserted}"), "--dry-run")
    if category is None:
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode == 1
        assert f"[{category}]" in result.stderr


# --- 3.10.0-W1-505：公開 repo 的副作用與送出順序 ---

TITLE = "並行提交時共用 index 會吸入他人的暫存檔"
LABELS = ["form:事後檢討", "topic:git", "category:inbox"]


def calls_of(env, *prefix):
    return [c for c in gh_calls(env) if c[:2] == list(prefix)]


def named(*names):
    return json.dumps([{"name": name} for name in names], ensure_ascii=False)


def issue_list(*titles):
    return json.dumps([{"number": n, "title": t} for n, t in enumerate(titles, start=3)], ensure_ascii=False)


@pytest.mark.parametrize(
    "existing, created",
    [
        pytest.param([], LABELS, id="none-exist"),
        pytest.param(LABELS, [], id="all-exist"),
        pytest.param(["Form:事後檢討", "topic:git"], ["category:inbox"], id="case-insensitive"),
    ],
)
def test_labels_created_only_when_missing(env, existing, created):
    result = submit(env, CLEAN_MATERIAL, STUB_LABELS=named(*existing))
    assert result.returncode == 0, result.stderr
    creates = calls_of(env, "label", "create")
    assert [c[2] for c in creates] == created
    assert all("--force" not in c for c in creates)


def test_duplicate_title_rejected(env):
    """E1：同標題拒送，標題不同的材料照常送出。"""
    duplicate = submit(env, CLEAN_MATERIAL, "--source-ticket", "9.9.9-W1-001",
                       STUB_ISSUES=issue_list("別的題目", f"  {TITLE} "))
    assert duplicate.returncode == 1
    assert calls_of(env, "issue", "create") == []
    assert calls_of(env, "label", "create") == []
    assert "#4" in duplicate.stderr
    assert ('ticket track append-log 9.9.9-W1-001 --section Solution "blog 送件：tarrragon/blog#4"'
            in duplicate.stderr)

    without_ticket = submit(env, CLEAN_MATERIAL, STUB_ISSUES=issue_list(TITLE))
    assert "ticket track append-log <來源票> --section Solution" in without_ticket.stderr

    different = submit(env, CLEAN_MATERIAL, STUB_ISSUES=issue_list(TITLE + "二"))
    assert different.returncode == 0, different.stderr
    assert len(calls_of(env, "issue", "create")) == 1


def test_issue_list_at_limit_is_noted(env):
    result = submit(env, CLEAN_MATERIAL, STUB_ISSUES=issue_list(*["別的題目"] * 1000))
    assert result.returncode == 0, result.stderr
    assert "只比對最近 1000 筆" in result.stderr


@pytest.mark.parametrize(
    "overrides, code, creates",
    [
        pytest.param({"STUB_LABEL_LIST_RC": "1"}, 5, 0, id="label-list-fails"),
        pytest.param({"STUB_LABELS": "not json"}, 5, 0, id="label-list-unparsable"),
        pytest.param({"STUB_ISSUE_LIST_RC": "1"}, 5, 0, id="issue-list-fails"),
        pytest.param({"STUB_ISSUES": "not json"}, 5, 0, id="issue-list-unparsable"),
        pytest.param({"STUB_CREATE_RC": "1"}, 5, 1, id="issue-create-fails"),
        pytest.param({"STUB_AUTH_RC": "1"}, 3, 0, id="gh-unauthenticated"),
    ],
)
def test_exit_codes_distinguish_create_failure(env, overrides, code, creates):
    result = submit(env, CLEAN_MATERIAL, **overrides)
    assert result.returncode == code, result.stderr
    assert "未送出" in result.stderr
    assert len(calls_of(env, "issue", "create")) == creates


@pytest.mark.parametrize(
    "overrides, kind",
    [
        pytest.param({"STUB_ISSUES": "null"}, "issue", id="issue-list-null"),
        pytest.param({"STUB_LABELS": "null"}, "label", id="label-list-null"),
        pytest.param({"STUB_ISSUES": '{"x": 1}'}, "issue", id="issue-list-object"),
    ],
)
def test_list_output_not_array_is_not_submitted(env, overrides, kind):
    result = submit(env, CLEAN_MATERIAL, **overrides)
    assert result.returncode == 5, result.stderr
    assert f"未送出：{kind} 清單格式不符" in result.stderr
    assert calls_of(env, "issue", "create") == []


def run_in_process(env, monkeypatch, patch, *extra):
    """在行程內呼叫 main，用於需要替換模組函式的案例；gh 與 ticket 仍是替身。"""
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import submit_material

    for name, value in env["vars"].items():
        if name.startswith(("TEACHING_SYNC_", "STUB_")):
            monkeypatch.setenv(name, value)
    monkeypatch.chdir(env["repo"])
    patch(submit_material)
    material = env["tmp"] / "material.md"
    material.write_text(CLEAN_MATERIAL, encoding="utf-8")
    return submit_material.main([str(material), *extra])


def test_interrupt_during_query_keeps_write_back(env, monkeypatch):
    def interrupt():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_in_process(
            env,
            monkeypatch,
            lambda module: monkeypatch.setattr(module, "report_pending_replies", interrupt),
            "--source-ticket",
            "9.9.9-W1-001",
        )
    log = Path(env["vars"]["STUB_TICKET_LOG"]).read_text(encoding="utf-8")
    assert "blog 送件：tarrragon/blog#7" in log


def test_create_without_result_says_outcome_unknown(env, monkeypatch, capsys):
    def patch(module):
        real = module.gh
        monkeypatch.setattr(module, "gh", lambda args: None if args[:2] == ["issue", "create"] else real(args))

    assert run_in_process(env, monkeypatch, patch) == 5
    assert "結果不明，先到 issue 清單確認再重跑" in capsys.readouterr().err


def test_material_from_other_repo_queries_cwd_submissions(submitted_env):
    """送件紀錄以 cwd 的 repo 為準：材料所在 repo 的紀錄（#9）不查。"""
    other = _init_repo(submitted_env["tmp"] / "other-proj")
    tickets = other / "docs" / "work-logs" / "v1" / "tickets"
    tickets.mkdir(parents=True)
    (tickets / "2.0.0-W1-001.md").write_text("blog 送件：tarrragon/blog#9\n", encoding="utf-8")
    material = other / "material.md"
    material.write_text(CLEAN_MATERIAL, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(material), "--project-name", "other-proj"],
        cwd=submitted_env["repo"],
        env={**submitted_env["vars"], "STUB_COMMENTS": ONE_PENDING},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert PENDING_LINE in result.stdout
    assert [c[2] for c in calls_of(submitted_env, "issue", "view")] == ["3"]
