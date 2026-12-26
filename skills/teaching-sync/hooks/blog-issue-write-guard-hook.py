#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""
Blog Issue Write Guard Hook

Purpose: 公開 blog issue（tarrragon/blog）送出後收不回，內容檢查只在
teaching-sync 的 submit／correct 腳本內；本守衛攔下不經腳本的直接寫入。

Trigger: PreToolUse（Bash 經分派器；GitHub MCP 的 issue 寫入工具直接註冊）

決定:
  - deny: 開新 issue（指向 submit）
  - ask : 留言、編輯、關閉、label 寫入、其他 gh api 寫入、graphql mutation、
          無法解析但含 gh 與 tarrragon/blog 的命令
  - 放行時不輸出決定
  - session 自己的專案（CLAUDE_PROJECT_DIR 的 origin）為 tarrragon/blog 時，
    上列 deny／ask 都改為不輸出決定；無法判定視為不是 blog 專案

例外語意: run_hook_safely 預設（不阻擋，寫 stderr 與日誌）。
射程外的路徑見 teaching-sync SKILL.md。
"""

import os
import re
import subprocess
import sys
from pathlib import Path

_CLAUDE_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_CLAUDE_DIR))

from lib import setup_hook_logging, run_hook_safely
from lib.hook_io import (
    BLOCK_REASON_FALLBACK,
    build_text_or_fallback,
    create_pretooluse_output,
    read_json_from_stdin,
    write_hook_output,
)
# _skip_wrappers／_nested_script：與 git 呼叫定位共用同一套包裝命令與巢狀 shell 判讀
from lib.git_command_parse import (
    _nested_script,
    _skip_wrappers,
    parse_command_statements_with_dirs,
    strip_heredoc_bodies,
    strip_line_comments,
)
from lib.test_command_parse import _read_substitution

HOOK_NAME = "blog-issue-write-guard"
BLOG_REPO = "tarrragon/blog"
DENY, ASK = "deny", "ask"
MAX_NESTING = 5
REMOTE_TIMEOUT_SEC = 3

ISSUE_CREATE = {"create", "new"}
ISSUE_WRITE = {"comment", "edit", "close", "reopen", "delete", "transfer",
               "lock", "unlock", "pin", "unpin", "develop"}
LABEL_WRITE = {"create", "edit", "delete", "clone"}
# 不帶值的旗標；issue 子命令的其他旗標一律視為吃掉下一個 token
ISSUE_BOOL_FLAGS = {"-w", "--web", "-e", "--editor", "--yes", "--edit-last", "--delete-last",
                    "--create-if-none", "--remove-milestone", "--list", "--checkout", "--force"}
API_VALUE_FLAGS = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header",
                   "--input", "-q", "--jq", "-t", "--template", "--hostname", "-p",
                   "--preview", "--cache"}
API_BODY_FLAGS = {"-f", "--raw-field", "-F", "--field", "--input"}

MCP_PREFIX = "mcp__github__"
MCP_WRITE_TOOLS = {"issue_write", "add_issue_comment", "update_issue_comment",
                   "sub_issue_write", "update_issue_status", "assign_copilot_to_issue"}

_ISSUE_URL_RE = re.compile(r"^https?://github\.com/([^/]+/[^/]+)/(?:issues|pull)/\d+")
_REPO_PREFIX_RE = re.compile(
    r"^(?:(?:https?|ssh)://(?:[^@/]+@)?github\.com/|git@github\.com:|github\.com/)")

DENY_REASON = (
    "[blog-issue-write-guard] 已擋下：直接對公開 repo tarrragon/blog 開 issue 會跳過內容檢查，"
    "送出後收不回。改用 teaching-sync 的 submit：\n"
    "  python3 .claude/skills/teaching-sync/scripts/submit_material.py <材料檔> --dry-run\n"
    "  取得用戶同意後：python3 .claude/skills/teaching-sync/scripts/submit_material.py "
    "<材料檔> --source-ticket <來源票 ID>\n"
    "材料格式見 .claude/skills/teaching-sync/SKILL.md〈submit〉。"
)
ASK_REASON = (
    "[blog-issue-write-guard] 這個操作可能寫入公開 repo tarrragon/blog，內容會公開且收不回。"
    "請確認內容不含專案細節。回覆 blog 端更正留言可改用 "
    ".claude/skills/teaching-sync/scripts/correction.py reply（附機械掃描）。"
)


def normalize_repo(value: str) -> str:
    """repo 字串（URL／SSH／HOST/OWNER/REPO）收斂為小寫 owner/repo。"""
    repo = _REPO_PREFIX_RE.sub("", value.strip().lower()).rstrip("/")
    return repo[:-len(".git")] if repo.endswith(".git") else repo


def is_blog(repo) -> bool:
    return bool(repo) and normalize_repo(repo) == BLOG_REPO


def remote_repo(directory, logger):
    """該目錄 origin remote 的 URL；目錄未知或讀不到回 None。"""
    if not directory:
        return None
    # GIT_DIR 等變數會蓋過 -C，使讀到的不是該目錄的 repo
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        proc = subprocess.run(["git", "-C", directory, "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=REMOTE_TIMEOUT_SEC, env=env)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.info("讀取 origin remote 失敗 dir={}: {}".format(directory, exc))
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def split_repo_flag(args: list) -> tuple:
    """取出 -R／--repo 的值（含 `--repo=` 與黏寫），回傳 (值或 None, 其餘引數)。"""
    repo, rest, i = None, [], 0
    while i < len(args):
        tok = args[i]
        if tok in ("-R", "--repo") and i + 1 < len(args):
            repo, i = args[i + 1], i + 2
            continue
        if tok.startswith("--repo="):
            repo = tok[len("--repo="):]
        elif tok.startswith("-R") and len(tok) > 2:
            repo = tok[2:].lstrip("=")
        else:
            rest.append(tok)
        i += 1
    return repo, rest


def positionals(args: list) -> list:
    """略過旗標與旗標值後的位置引數；旗標值（如 --body 的內文）不參與判定。"""
    found, i = [], 0
    while i < len(args):
        tok = args[i]
        if tok.startswith("-") and len(tok) > 1:
            i += 1 if "=" in tok or tok in ISSUE_BOOL_FLAGS else 2
            continue
        found.append(tok)
        i += 1
    return found


def judge_issue_or_label(args: list, repo_flag, env_repo, directory, logger):
    """`gh issue …`／`gh label …`（args 已去掉 -R／--repo）。"""
    words = positionals(args)
    if len(words) < 2:
        return None
    group, action, targets = words[0], words[1], words[2:]
    if group == "issue" and action in ISSUE_CREATE:
        decision = DENY
    elif (group == "issue" and action in ISSUE_WRITE) or (group == "label" and action in LABEL_WRITE):
        decision = ASK
    else:
        return None

    if action == "transfer" and any(is_blog(t) for t in targets[1:]):
        return ASK  # 轉入 blog：目的地是位置引數
    url = _ISSUE_URL_RE.match(targets[0]) if targets else None
    repo = repo_flag or (url.group(1) if url else None) or env_repo or remote_repo(directory, logger)
    return decision if is_blog(repo) else None


def _parse_api_args(args: list) -> tuple:
    """回傳 (endpoint, method)；沒指定 method 而帶欄位或 --input 時視為 POST。"""
    endpoint, method, has_body, i = None, None, False, 0
    while i < len(args):
        tok = args[i]
        flag, value = tok, None
        if tok.startswith("--") and "=" in tok:
            flag, value = tok.split("=", 1)
        elif tok[:2] in ("-X", "-f", "-F") and len(tok) > 2:
            flag, value = tok[:2], tok[2:].lstrip("=")
        if flag in API_VALUE_FLAGS:
            if value is None:
                value = args[i + 1] if i + 1 < len(args) else ""
                i += 1
            if flag in ("-X", "--method"):
                method = value.upper()
            has_body = has_body or flag in API_BODY_FLAGS
        elif not tok.startswith("-") and endpoint is None:
            endpoint = tok
        i += 1
    return endpoint, method or ("POST" if has_body else "GET")


def judge_api(args: list, env_repo, directory, logger):
    """`gh api …`（args 為 api 之後的引數）。"""
    endpoint, method = _parse_api_args(args)
    if endpoint is None:
        return None
    path = re.sub(r"^https?://api\.github\.com", "", endpoint).split("?", 1)[0].strip("/")
    if path == "graphql":
        return ASK if any("mutation" in a for a in args) else None
    if method in ("GET", "HEAD"):
        return None
    if "{owner}" in path or "{repo}" in path:
        current = normalize_repo(env_repo or remote_repo(directory, logger) or "")
        owner, _, name = current.partition("/")
        path = path.replace("{owner}", owner).replace("{repo}", name)
    parts = path.lower().split("/")
    if len(parts) < 3 or parts[0] != "repos" or not is_blog("/".join(parts[1:3])):
        return None
    return DENY if parts[3:] == ["issues"] else ASK


def judge_statement(statement: list, directory, logger, depth: int):
    idx = _skip_wrappers(statement)
    if idx is None or idx >= len(statement):
        return None
    script = _nested_script(statement, idx)
    if script is not None:
        return judge_command(script, directory, logger, depth + 1)
    if os.path.basename(statement[idx]) != "gh":
        return None

    env_repo = os.environ.get("GH_REPO")
    for token in statement[:idx]:
        if token.startswith("GH_REPO="):
            env_repo = token[len("GH_REPO="):]

    repo_flag, args = split_repo_flag(statement[idx + 1:])
    if args[:1] == ["api"]:
        return judge_api(args[1:], env_repo, directory, logger)
    return judge_issue_or_label(args, repo_flag, env_repo, directory, logger)


def strictest(decisions: list):
    if DENY in decisions:
        return DENY
    return ASK if ASK in decisions else None


def _unparseable_decision(command: str):
    """無法解析時：命令含 gh 與 tarrragon/blog 才要求確認。"""
    if re.search(r"(?<![\w-])gh(?![\w-])", command) and BLOG_REPO in command.lower():
        return ASK
    return None


def quoted_substitutions(command: str) -> list:
    """雙引號內 `$(...)` 的本體：shell 會執行它，但語句切分把整段引號視為一個引數。"""
    text = strip_line_comments(strip_heredoc_bodies(command))
    bodies, quote, i = [], "", 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and quote != "'":
            i += 2
            continue
        if quote == '"' and text.startswith("$(", i):
            body, i = _read_substitution(text, i + 2)
            bodies.append(body)
            continue
        if ch == quote:
            quote = ""
        elif not quote and ch in "'\"":
            quote = ch
        i += 1
    return bodies


def judge_command(command: str, cwd, logger, depth: int = 0):
    if depth >= MAX_NESTING:
        return _unparseable_decision(command)
    statements = parse_command_statements_with_dirs(command, cwd)
    if statements is None:
        return _unparseable_decision(command)
    decisions = [judge_statement(statement, directory, logger, depth)
                 for statement, directory, _unknown in statements]
    # 引號內替換的目錄以 payload cwd 計（不追蹤其前的 cd）
    decisions += [judge_command(body, cwd, logger, depth + 1)
                  for body in quoted_substitutions(command)]
    return strictest(decisions)


def judge_mcp(tool_name: str, tool_input: dict):
    tool = tool_name[len(MCP_PREFIX):]
    repo = "{}/{}".format(tool_input.get("owner", ""), tool_input.get("repo", ""))
    if tool not in MCP_WRITE_TOOLS or not is_blog(repo):
        return None
    if tool == "issue_write" and tool_input.get("method") == "create":
        return DENY
    return ASK


def is_blog_project(logger) -> bool:
    """session 自己的專案（非命令的 cwd）是否為 blog；無法判定一律 False。"""
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    repo = remote_repo(project_dir, logger)
    if repo is None:
        logger.info("reason=project-repo-unknown dir={}".format(project_dir))
    return is_blog(repo)


def main() -> int:
    logger = setup_hook_logging(HOOK_NAME)
    data = read_json_from_stdin(logger)
    if data is None:
        return 0

    tool_name = data.get("tool_name", "")
    tool_input = data.get("tool_input") or {}
    decision = None
    if tool_name == "Bash":
        command = tool_input.get("command", "")
        if "gh" in command:  # 快速略過：沒有 gh 字樣就不解析
            decision = judge_command(command, data.get("cwd"), logger)
    elif tool_name.startswith(MCP_PREFIX):
        decision = judge_mcp(tool_name, tool_input)

    if decision is None:
        return 0
    if is_blog_project(logger):
        logger.info("reason=blog-project-exempt decision={} tool={}".format(decision, tool_name))
        return 0
    logger.info("decision={} tool={}".format(decision, tool_name))
    reason = build_text_or_fallback(
        lambda: DENY_REASON if decision == DENY else ASK_REASON,
        BLOCK_REASON_FALLBACK, HOOK_NAME, logger)
    write_hook_output(create_pretooluse_output(decision, reason))
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, HOOK_NAME))
