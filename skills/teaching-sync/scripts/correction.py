#!/usr/bin/env python3
"""teaching-sync correct：讀取自己送出的 blog issue 留言，核對後回覆。

blog 端寫文章時發現材料與事實不符，會在 issue 留言回報差異。送件端以來源票上
`blog 送件：tarrragon/blog#N` 這一行（submit 回寫）找回自己送出的 issue。

子命令：
- list：列出有未回覆留言的 issue。未回覆指「最後一則自己的回覆（最後一個非空行
  是回覆標記）之後的留言」，扣掉觸發 Action 的留言（`@claude` 開頭）與 Action
  回覆（claude、claude[bot]），扣掉的另列則數。兩端可能共用同一個 gh 登入，
  所以帳號只用來認 Action，不用來分辨兩端的人
- reply：回覆一則 issue。必須附核對來源（`<檔案>#<段名>` 或量測檔路徑），
  來源不存在即拒回覆。回覆內容發到公開 issue，送出前以 submit 的機械掃描檢查，
  通過後在結尾附回覆標記；核對來源只回寫到本地來源票，不寫進公開留言

結束碼：0 成功（含「無已送出的 issue」）；1 拒回覆或參數錯誤；3 gh 不可用，
或 list 有 issue 的留言讀取失敗；4 留言已發出但回寫來源票失敗。
測試替身同 submit_material.py 的環境變數。
"""

import argparse
import json
import re
import sys
from pathlib import Path

from submit_material import (
    BLOG_REPO,
    EXIT_DEGRADED,
    EXIT_REJECTED,
    EXIT_WRITEBACK_FAILED,
    build_scan_rules,
    gh,
    git_output,
    preflight_gh,
    resolve_project_names,
    run_tool,
    scan_material,
)

SUBMISSION_RE = re.compile(r"blog 送件：tarrragon/blog#(\d+)")
TICKET_GLOB = "docs/work-logs/**/tickets/*.md"
# 已發出的公開留言帶此字面，改動會使舊回覆失去標記、重新列為待回覆
REPLY_MARKER = "<!-- teaching-sync:reply -->"
ACTION_TRIGGER = "@claude"  # 開頭帶此字面的留言是在叫 blog repo 的 Action（小寫比對）
ACTION_LOGINS = ("claude", "claude[bot]")
DOCUMENT_SUFFIXES = (".md", ".markdown")  # 須附段名的來源副檔名（小寫比對）
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")


def log(message: str) -> None:
    sys.stderr.write(f"[teaching-sync] {message}\n")


def repo_root(cwd: Path) -> Path:
    toplevel = git_output(cwd, ["rev-parse", "--show-toplevel"])
    return Path(toplevel) if toplevel else cwd


def find_submissions(root: Path) -> dict[int, str]:
    """掃票面上的送件回寫行，回傳 {issue 號: 來源票 ID}。"""
    found = {}
    for ticket in sorted(root.glob(TICKET_GLOB)):
        try:
            text = ticket.read_text(encoding="utf-8")
        except OSError as exc:
            log(f"讀不到 {ticket}：{exc}")
            continue
        for match in SUBMISSION_RE.finditer(text):
            number = int(match.group(1))
            previous = found.get(number, ticket.stem)
            if previous != ticket.stem:
                log(f"#{number} 的送件紀錄出現在 {previous} 與 {ticket.stem}，採用 {ticket.stem}")
            found[number] = ticket.stem
    return found


def gh_detail(result) -> str:
    return "" if result is None else (result.stderr or result.stdout).strip()


def comment_body(comment: dict) -> str:
    return comment.get("body") or ""


def comment_login(comment: dict) -> str:
    return (comment.get("author") or {}).get("login") or ""


def is_own_reply(comment: dict) -> bool:
    """最後一個非空行就是回覆標記才算；引述或行內夾帶的標記不算。"""
    lines = [line.strip() for line in comment_body(comment).splitlines() if line.strip()]
    return bool(lines) and lines[-1] == REPLY_MARKER


def classify_comments(comments: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """把最後一則自己的回覆之後的留言分成 (待回覆, 觸發留言, Action 回覆)。"""
    last_own = max((i for i, c in enumerate(comments) if is_own_reply(c)), default=-1)
    pending, triggers, action_replies = [], [], []
    for comment in comments[last_own + 1 :]:
        if comment_body(comment).lstrip().lower().startswith(ACTION_TRIGGER):
            triggers.append(comment)
        elif comment_login(comment) in ACTION_LOGINS:
            action_replies.append(comment)
        else:
            pending.append(comment)
    return pending, triggers, action_replies


def read_comments(number: int) -> list[dict] | None:
    """回傳 issue 的全部留言；讀取失敗回傳 None。"""
    result = gh(["issue", "view", str(number), "-R", BLOG_REPO, "--json", "comments"])
    if result is None or result.returncode != 0:
        log(f"讀不到 #{number} 的留言：{gh_detail(result)}")
        return None
    try:
        return json.loads(result.stdout).get("comments") or []
    except json.JSONDecodeError as exc:
        log(f"#{number} 的留言格式無法解析：{exc}")
        return None


def pending_comments(number: int) -> list[dict] | None:
    """回傳待回覆的留言；讀取失敗回傳 None。"""
    comments = read_comments(number)
    return None if comments is None else classify_comments(comments)[0]


def print_issue(title: str, comments: list[dict]) -> int:
    """印出一則 issue 的待回覆留言與不計入則數，回傳待回覆則數。"""
    pending, triggers, action_replies = classify_comments(comments)
    print(f"{title}：{len(pending)} 則未回覆")
    for comment in pending:
        first_line = comment_body(comment).strip().splitlines()[:1]
        print(f"  - {comment_login(comment)}：{first_line[0] if first_line else ''}")
    if triggers or action_replies:
        print(
            f"  不計入：觸發 Action 的留言 {len(triggers)} 則、Action 回覆 {len(action_replies)} 則"
            "（內容仍要看過，Action 可能指出材料有誤）"
        )
    return len(pending)


def cmd_list(root: Path) -> int:
    submissions = find_submissions(root)
    if not submissions:
        print("無已送出的 issue（票面沒有 `blog 送件：tarrragon/blog#N` 紀錄）")
        return 0
    reason = preflight_gh()
    if reason:
        log(f"未查：{reason}")
        return EXIT_DEGRADED
    pending_total, unread = 0, []
    for number, ticket in sorted(submissions.items()):
        title = f"{BLOG_REPO}#{number}（來源票 {ticket}）"
        comments = read_comments(number)
        if comments is None:
            print(f"{title}：未查，讀取失敗")
            unread.append(f"#{number}")
            continue
        pending_total += print_issue(title, comments)
    if unread:
        log(f"未查：{'、'.join(unread)}")
        return EXIT_DEGRADED
    if pending_total == 0:
        print("無待回覆的更正")
    return 0


def heading_titles(text: str) -> set[str]:
    """回傳 Markdown 的 ATX 標題文字（去掉 `#` 與頭尾空白），程式碼區塊內的行不算。"""
    titles = set()
    fence = ""  # 目前所在區塊的開頭 fence，空字串表示不在區塊內
    for line in text.splitlines():
        marker = FENCE_RE.match(line)
        if fence:
            # 收尾 fence 須同字元、不短於開頭、之後沒有其他字
            if marker and marker.group(1).startswith(fence) and not marker.group(2).strip():
                fence = ""
        elif marker and not (marker.group(1)[0] == "`" and "`" in marker.group(2)):
            fence = marker.group(1)
        else:
            heading = HEADING_RE.match(line)
            if heading:
                titles.add(heading.group(1))
    return titles


def check_source(root: Path, source: str) -> str | None:
    """核對來源合格時回傳 None，否則回傳拒回覆理由。"""
    if not source.strip():
        return "缺核對來源：以 --source 指定 `<檔案>#<段名>` 或量測檔路徑"
    path_part, _, section = source.partition("#")
    path = root / path_part
    if not path.is_file():
        return f"核對來源檔不存在：{path_part}"
    if not path.resolve().is_relative_to(root.resolve()):
        return f"核對來源須在 repo 內：{path_part}"
    if path.suffix.lower() in DOCUMENT_SUFFIXES:
        if not section.strip():
            return f"文件來源要附段名：{path_part}#<段名>"
        try:
            text = path.read_text(encoding="utf-8-sig")  # -sig：BOM 不擋住首行標題
        except UnicodeDecodeError:
            return f"核對來源不是 UTF-8 文字檔：{path_part}"
        if section.strip() not in heading_titles(text):
            return f"核對來源檔內找不到段名（須為標題全文）：{section.strip()}"
    return None


def append_reply_log(ticket: str, number: int, source: str) -> bool:
    entry = f"blog 更正回覆：{BLOG_REPO}#{number}；核對來源：{source}"
    result = run_tool(
        "TEACHING_SYNC_TICKET_BIN",
        "ticket",
        ["track", "append-log", ticket, "--section", "Solution", entry],
    )
    if result is None or result.returncode != 0:
        log(f"留言已發出，但回寫 {ticket} 失敗：{gh_detail(result)}")
        log(f"請手動執行：ticket track append-log {ticket} --section Solution \"{entry}\"")
        return False
    return True


def cmd_reply(root: Path, number: int, source: str, body: str, project_names: list[str]) -> int:
    submissions = find_submissions(root)
    if number not in submissions:
        log(f"拒回覆：#{number} 不在本專案票面的送件紀錄中")
        return EXIT_REJECTED
    if not body.strip():
        log("拒回覆：回覆內容是空的")
        return EXIT_REJECTED
    problem = check_source(root, source)
    if problem:
        log(f"拒回覆：{problem}")
        return EXIT_REJECTED
    hits = scan_material(body, build_scan_rules(project_names))
    if hits:
        log(f"拒回覆：回覆內容會公開，{len(hits)} 處命中機械掃描")
        for hit in hits:
            log(f"  - {hit}")
        return EXIT_REJECTED
    reason = preflight_gh()
    if reason:
        log(f"未回覆：{reason}")
        return EXIT_DEGRADED
    marked_body = f"{body}\n\n{REPLY_MARKER}"
    result = gh(["issue", "comment", str(number), "-R", BLOG_REPO, "--body", marked_body])
    if result is None or result.returncode != 0:
        # None 表示沒拿到 gh 的結果（逾時等），留言可能已送出
        unknown = f"結果不明，先查 #{number} 的留言再重送" if result is None else ""
        log(f"未回覆：gh issue comment 失敗：{gh_detail(result)}{unknown}")
        return EXIT_DEGRADED
    print(f"已回覆：{BLOG_REPO}#{number}")
    if not append_reply_log(submissions[number], number, source):
        return EXIT_WRITEBACK_FAILED
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="讀取並回覆自己送出的 blog issue 留言")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="列出有未回覆留言的 issue")
    reply = sub.add_parser("reply", help="附核對來源回覆一則 issue")
    reply.add_argument("issue", type=int, help="issue 號")
    reply.add_argument("--source", default="", help="核對來源：<檔案>#<段名> 或量測檔路徑（相對 repo 根）")
    reply.add_argument("--body", required=True, help="回覆內容（會公開，送出前做機械掃描）")
    reply.add_argument("--project-name", action="append", default=[], help="額外禁止出現的專案名")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    cwd = Path.cwd()
    root = repo_root(cwd)
    if args.command == "list":
        return cmd_list(root)
    # 第二個參數只用來判斷內容所屬 repo；傳 cwd 內的路徑表示回覆內容來自本專案
    project_names, problems = resolve_project_names(cwd, cwd / "reply", args.project_name)
    if not project_names and not problems:
        problems = ["無法判定來源專案名（不在 git repo 內），請以 --project-name 指定"]
    if problems:
        for problem in problems:
            log(f"拒回覆：{problem}")
        return EXIT_REJECTED
    return cmd_reply(root, args.issue, args.source, args.body, project_names)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
