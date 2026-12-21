#!/usr/bin/env python3
"""teaching-sync correct：讀取自己送出的 blog issue 留言，核對後回覆。

blog 端寫文章時發現材料與事實不符，會在 issue 留言回報差異。送件端以來源票上
`blog 送件：tarrragon/blog#N` 這一行（submit 回寫）找回自己送出的 issue。

子命令：
- list：列出有未回覆留言的 issue。未回覆指「最後一則自己的留言之後，他人寫的留言」
- reply：回覆一則 issue。必須附核對來源（`<檔案>#<段名>` 或量測檔路徑），
  來源不存在即拒回覆。回覆內容發到公開 issue，送出前以 submit 的機械掃描檢查；
  核對來源只回寫到本地來源票，不寫進公開留言

結束碼：0 成功（含「無已送出的 issue」）；1 拒回覆或參數錯誤；3 gh 不可用；
4 留言已發出但回寫來源票失敗。測試替身同 submit_material.py 的環境變數。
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
    detect_project_names,
    gh,
    git_output,
    preflight_gh,
    run_tool,
    scan_material,
)

SUBMISSION_RE = re.compile(r"blog 送件：tarrragon/blog#(\d+)")
TICKET_GLOB = "docs/work-logs/**/tickets/*.md"


def log(message: str) -> None:
    sys.stderr.write(f"[teaching-sync correct] {message}\n")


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
            found[int(match.group(1))] = ticket.stem
    return found


def gh_detail(result) -> str:
    return "" if result is None else (result.stderr or result.stdout).strip()


def current_login() -> str | None:
    result = gh(["api", "user", "--jq", ".login"])
    if result is None or result.returncode != 0:
        log(f"取不到 gh 登入帳號：{gh_detail(result)}")
        return None
    return result.stdout.strip() or None


def pending_comments(number: int, login: str) -> list[dict] | None:
    """回傳最後一則自己的留言之後、他人寫的留言；讀取失敗回傳 None。"""
    result = gh(["issue", "view", str(number), "-R", BLOG_REPO, "--json", "comments"])
    if result is None or result.returncode != 0:
        log(f"讀不到 #{number} 的留言：{gh_detail(result)}")
        return None
    try:
        comments = json.loads(result.stdout).get("comments", [])
    except json.JSONDecodeError as exc:
        log(f"#{number} 的留言格式無法解析：{exc}")
        return None
    authors = [c.get("author", {}).get("login") for c in comments]
    last_own = max((i for i, a in enumerate(authors) if a == login), default=-1)
    return [c for c, a in zip(comments[last_own + 1 :], authors[last_own + 1 :]) if a != login]


def cmd_list(root: Path) -> int:
    submissions = find_submissions(root)
    if not submissions:
        print("無已送出的 issue（票面沒有 `blog 送件：tarrragon/blog#N` 紀錄）")
        return 0
    reason = preflight_gh()
    login = None if reason else current_login()
    if reason or not login:
        log(f"未查：{reason or '取不到 gh 登入帳號'}")
        return EXIT_DEGRADED
    pending_total = 0
    for number, ticket in sorted(submissions.items()):
        comments = pending_comments(number, login)
        if comments is None:
            print(f"{BLOG_REPO}#{number}（來源票 {ticket}）：未查，讀取失敗")
            continue
        pending_total += len(comments)
        print(f"{BLOG_REPO}#{number}（來源票 {ticket}）：{len(comments)} 則未回覆")
        for comment in comments:
            first_line = comment.get("body", "").strip().splitlines()[:1]
            print(f"  - {comment.get('author', {}).get('login')}：{first_line[0] if first_line else ''}")
    if pending_total == 0:
        print("無待回覆的更正")
    return 0


def check_source(root: Path, source: str) -> str | None:
    """核對來源合格時回傳 None，否則回傳拒回覆理由。"""
    if not source.strip():
        return "缺核對來源：以 --source 指定 `<檔案>#<段名>` 或量測檔路徑"
    path_part, _, section = source.partition("#")
    path = root / path_part
    if not path.is_file():
        return f"核對來源檔不存在：{path_part}"
    if path.suffix == ".md":
        if not section.strip():
            return f"文件來源要附段名：{path_part}#<段名>"
        if section.strip() not in path.read_text(encoding="utf-8"):
            return f"核對來源檔內找不到段名：{section.strip()}"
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
    result = gh(["issue", "comment", str(number), "-R", BLOG_REPO, "--body", body])
    if result is None or result.returncode != 0:
        log(f"未回覆：gh issue comment 失敗：{gh_detail(result)}")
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
    project_names = list(args.project_name) + detect_project_names(cwd)
    return cmd_reply(root, args.issue, args.source, args.body, project_names)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
