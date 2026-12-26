#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""
Global Pkill Guard Hook - PreToolUse Hook

功能: 拒絕 Bash 命令位置出現 pkill / killall（以名稱或樣式比對全機程序），
      以及 `orphan-test-procs.py --kill` 搭配 `--root` 的越界用法。

Hook Event: PreToolUse
Matcher: Bash
Decision: DENY（exit 2，stderr 訊息）| allow（無輸出）

Why: 代理人停手時以 pkill 終止全機測試程序，波及其他 worktree 與其他專案
     且未回報。
Consequence: 被擋的一方若不知替代做法會繞道，故訊息必含替代做法。
Action: 孤兒清理改用 `python3 .claude/scripts/orphan-test-procs.py`；
        已知目標改用 `kill <PID>` 或 `kill -- -<PGID>`。

判準: 以 lib.git_command_parse.parse_command_statements 切語句，掃描語句內
      任何位置的 pkill/killall token。`bash|sh|zsh -c '<script>'` 遞迴解析
      其腳本字串。無法 tokenize（未閉合引號）fail-open。以下放行：
      - 閱讀類命令（echo/grep 等，帶執行類選項時除外）。
      - 語句第一個字是裸名稱 git／gh／ticket／doc 時的引數（包裝命令、環境
        變數賦值、帶路徑、`sh -c` 字串內都不算）。git 的全域選項只認
        `-C <路徑>`，子命令限 _GIT_DATA_SUBCOMMANDS 與不帶 -O／
        --open-files-in-pager 的 grep；gh 限 _GH_DATA_SUBCOMMANDS。
      - `for NAME in …` 清單中的字樣；其後引用 NAME 的語句代入字樣後判定。
      引號或反斜線跳脫改變切分結果（如引號內的分隔符）時整段不豁免。
      豁免判定拋例外時整段命令改以完整掃描判定，並寫 stderr 與日誌。

框架內既有用法盤點（2026-10-14，.claude 下 hooks/scripts/lib/skills/
references/pm-rules/rules/methodologies/agents）:
  - 可執行程式碼中無任何 pkill / killall 呼叫，無須放行例外。
  - hooks/tests/test_post_test_hook.py: 斷言輸出不含 pkill 字樣，非呼叫。
  - skills/test-assertion-design/references/dart.md、references/agent-dispatch-
    template.md: 文件中「禁用」敘述，非呼叫。

範疇邊界（刻意不做）:
  - 僅見 Bash 工具的字面命令；腳本檔或 hook 以程式碼方式（subprocess、
    os.kill 等）執行全機終止，本守衛結構性不可見。該路徑由測試監控 hook
    的零終止斷言承擔（其清單外的 os.spawn / os.exec / asyncio 子程序
    仍屬該 hook 的缺口，不由本守衛承擔）。
  - `xargs kill`、`kill $(pgrep ...)` 形態不攔截（kill 本身以 PID 作用，
    且 pgrep 為唯讀）。
"""

import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib import setup_hook_logging, run_hook_safely, read_json_from_stdin
from lib.git_command_parse import (
    parse_command_statements,
    skip_prefix_wrapper_count,
    strip_heredoc_bodies,
    strip_line_comments,
)
from lib.hook_io import BLOCK_REASON_FALLBACK, build_text_or_fallback

_BANNED = frozenset({"pkill", "killall"})
_SHELLS = frozenset({"bash", "sh", "zsh"})
# 非執行者清單：漏收錄的方向是多擋而非放行
_VIEW_PROGS = frozenset({
    "echo", "printf", "grep", "egrep", "fgrep", "rg", "man", "which", "type",
    "ls", "cat", "head", "tail", "less", "whereis", "apropos",
})
_ORPHAN_SCRIPT = "orphan-test-procs.py"
_MAX_DEPTH = 3
# 引數不被執行的命令；git 另依子命令判定
_DATA_PROGS = frozenset({"ticket", "doc"})
# 正面清單：清單外一律掃描（grep 另看是否開啟 pager）
_GIT_DATA_SUBCOMMANDS = frozenset({
    "log", "show", "diff", "status", "commit", "add", "tag", "notes", "blame",
    "branch", "stash", "reflog", "shortlog", "rev-parse", "rev-list",
    "ls-files", "cat-file",
})
_GH_DATA_SUBCOMMANDS = frozenset(
    {"issue", "pr", "search", "api", "release", "run", "label"})
_GREP_PAGER_SHORT_RE = re.compile(r"-[A-Za-z0-9]*O")
# 由左至右取：反斜線跳脫、單引號片段、雙引號片段
_QUOTING_RE = re.compile(r"""\\.|'[^']*'|"(?:\\.|[^"\\])*\"""", re.DOTALL)
_SHELL_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "{", "!"})
_CONTROL_TOKEN_RE = re.compile(r"[;&|]+")


# 閱讀類命令中可執行外部命令的選項（exact 為整個 token，prefix 為字首比對）。
# 環境變數（PAGER、LESSOPEN 等）與設定檔內的執行器不在命令文字，屬已知殘留。
_EXEC_OPTS = {
    "rg": {"exact": ("--pre",), "prefix": ("--pre=",)},
    "man": {"exact": ("-P", "--pager"), "prefix": ("-P", "--pager=", "-H", "--html=")},
    "less": {"exact": (), "prefix": ("+",)},
}
_SPLIT_RE = re.compile(r"[\s=]+")


def _has_exec_option(prog: str, rest: List[str]) -> bool:
    spec = _EXEC_OPTS.get(prog)
    if not spec:
        return False
    return any(t in spec["exact"] or t.startswith(spec["prefix"]) for t in rest)


def _expand_tokens(stmt: List[str]) -> List[str]:
    """把含空白、等號的 token 拆成片段，並去掉 less 啟動命令的 +/! 前綴。"""
    out: List[str] = []
    for tok in stmt:
        out.append(tok)
        if _SPLIT_RE.search(tok) or tok.startswith(("+", "!")):
            out.extend(p.lstrip("+!") for p in _SPLIT_RE.split(tok) if p)
        if tok.startswith("-") and not tok.startswith("--") and len(tok) > 2:
            out.append(tok[2:])  # 黏寫短選項值（-Hpkill、-Ppkill）
    return out


def _is_view_statement(prog: str, rest: List[str]) -> bool:
    """命令位置為閱讀類（非執行者）時，其引數中的 pkill 字樣只是文字。"""
    if prog in _VIEW_PROGS:
        return not _has_exec_option(prog, rest)
    if prog != "command":
        return False
    # 只看 command 自身的選項（命令名之前、以 - 開頭），遇第一個非選項即停；
    # 其後的 -v/-V 屬被執行命令（如 pkill -v）的參數，不得豁免。
    for t in rest:
        if not t.startswith("-") or t == "-":
            return False
        if t in ("-v", "-V"):
            return True
    return False


def _scan_any_position(stmt: List[str], depth: int, exempt: bool) -> Optional[str]:
    """語句內任何 token 的 basename 為 pkill/killall 即命中；shell -c 遞迴。"""
    for i, tok in enumerate(stmt):
        base = os.path.basename(tok)
        if base in _BANNED:
            return base
        if base in _SHELLS and depth < _MAX_DEPTH:
            rest = stmt[i + 1:]
            for j, t in enumerate(rest[:-1]):
                if t.startswith("-") and not t.startswith("--") and "c" in t:
                    found = _judge(rest[j + 1], depth + 1, exempt)
                    if found:
                        return found
                    break
    return None


def _opens_pager(token: str) -> bool:
    """git grep 的 -O（含合併短選項）與 --open-files-in-pager（含縮寫）會執行其值。"""
    if _GREP_PAGER_SHORT_RE.match(token):
        return True
    name = token.split("=", 1)[0]
    return name.startswith("--op") and "--open-files-in-pager".startswith(name)


def _is_non_exec_git(stmt: List[str]) -> bool:
    """子命令在正面清單內且其前只有 `-C <路徑>` 時回 True。"""
    i = 1
    while i + 1 < len(stmt) and stmt[i] == "-C":
        i += 2
    if i >= len(stmt):
        return False
    if stmt[i] == "grep":
        return not any(_opens_pager(t) for t in stmt[i + 1:])
    return stmt[i] in _GIT_DATA_SUBCOMMANDS


def _is_non_exec_statement(stmt: List[str]) -> bool:
    """第一個 token 是裸名稱 git／gh／ticket／doc 且引數只是資料。

    包裝命令、環境變數賦值、帶路徑的命令字都不符合此條件。
    """
    # `|&`、`;;` 等未被切開的控制運算子：後段是另一個命令，不得豁免
    if any(_CONTROL_TOKEN_RE.fullmatch(t) for t in stmt):
        return False
    if stmt[0] == "git":
        return _is_non_exec_git(stmt)
    if stmt[0] == "gh":
        return len(stmt) > 1 and stmt[1] in _GH_DATA_SUBCOMMANDS
    return stmt[0] in _DATA_PROGS


def _scan_statement(stmt: List[str], depth: int, exempt: bool) -> Optional[str]:
    """單一語句的 pkill/killall 判定。"""
    vidx = skip_prefix_wrapper_count(stmt, extended=True)
    if vidx >= len(stmt):
        vidx = skip_prefix_wrapper_count(stmt)
    if vidx >= len(stmt):
        return None
    vprog = os.path.basename(stmt[vidx])
    if _is_view_statement(vprog, stmt[vidx + 1:]):
        return None
    # `sh -c` 字串內的語句前面有包裝，不豁免
    if exempt and depth == 0 and _is_non_exec_statement(stmt):
        return None
    found = _scan_any_position(stmt, depth, exempt)
    if not found and vprog in _EXEC_OPTS:
        found = _scan_any_position(_expand_tokens(stmt), depth, exempt)
    return found


def _strip_keywords(stmt: List[str]) -> List[str]:
    """去掉語句開頭的 shell 關鍵字，讓命令位置回到第一個 token。"""
    i = 0
    while i < len(stmt) and stmt[i] in _SHELL_KEYWORDS:
        i += 1
    return stmt[i:]


def _substitute(stmt: List[str], name: str, word: str) -> List[str]:
    """把 `$name`、`${name...}`（含修飾寫法）代換成 word。"""
    ref = re.compile(r"\$(?:\{[!#]?%s(?![A-Za-z0-9_])[^}]*\}|%s(?![A-Za-z0-9_]))" % (name, name))
    return [ref.sub(lambda _: word, t) for t in stmt]


def _expand_loop_vars(stmt: List[str], bindings: Dict[str, List[str]]) -> List[List[str]]:
    """回傳代入迴圈變數後的語句（每個禁用字樣至多一份）；沒有代入時回空清單。"""
    variants: List[List[str]] = []
    for pick in sorted(_BANNED):
        replaced = stmt
        for name, words in bindings.items():
            word = next((w for w in words if os.path.basename(w) == pick), words[0])
            replaced = _substitute(replaced, name, word)
        if replaced != stmt and replaced not in variants:
            variants.append(replaced)
    return variants


def _bind_loop(stmt: List[str], bindings: Dict[str, List[str]]) -> bool:
    """`for NAME in …` 清單含 pkill/killall 時記錄綁定並回 True（清單本身不判定）。"""
    head = _strip_keywords(stmt)
    if len(head) < 4 or head[0] != "for" or head[2] != "in" or not head[1].isidentifier():
        return False
    # zsh `for k in … { 主體 }` 不會被切開，主體不是清單
    if any(t.startswith("{") for t in head[3:]):
        return False
    items = [t for v in (_expand_loop_vars(head[3:], bindings) or [head[3:]]) for t in v]
    words = sorted({t for t in items if os.path.basename(t) in _BANNED})
    if not words:
        return False
    bindings[head[1]] = words
    return True


def _scan_with_bindings(stmt: List[str], bindings: Dict[str, List[str]],
                        depth: int, exempt: bool) -> Optional[str]:
    """引用迴圈變數的語句以代入後的內容判定，其餘照原樣判定。"""
    variants = _expand_loop_vars(stmt, bindings) if bindings else []
    if not variants:
        return _scan_statement(stmt, depth, exempt)
    for variant in variants:
        found = _scan_statement(_strip_keywords(variant), depth, exempt)
        if found:
            return found
    return None


def _split_shape(statements: List[List[str]]) -> List[tuple]:
    """每條語句的（第一個字, 字數）。"""
    return [(stmt[0], len(stmt)) for stmt in statements]


def _quoting_keeps_split(command: str) -> bool:
    """引號片段與反斜線跳脫換成佔位字後，語句切分不變時回 True。

    切分端取到的是去引號後的字，引號內的分隔符與真正的分隔符同形；
    切分因此改變時，「語句第一個字」不可信。判別不出時回 False。
    """
    # heredoc 本體與註解內的引號不成對，先剝除
    code = strip_line_comments(strip_heredoc_bodies(command))
    # `$'…'` 的跳脫規則與單引號不同，佔位替換無法對齊
    if "$'" in code:
        return False
    masked = _QUOTING_RE.sub(lambda m: "" if m.group() == "\\\n" else "Q", code)
    original = parse_command_statements(command)
    blind = parse_command_statements(masked)
    if original is None or blind is None:
        return False
    return _split_shape(original) == _split_shape(blind)


def _find_violation(command: str) -> Optional[str]:
    """套用豁免判定；判定過程拋例外時不豁免，整段命令改以完整掃描判定。"""
    try:
        return _judge(command, 0, True)
    except Exception as exc:  # 任何例外都不得讓守衛以非阻擋的結束碼離開
        notice = f"[global-pkill-guard] 豁免判定失敗，改為完整掃描：{exc!r}"
        sys.stderr.write(notice + "\n")
        logging.getLogger("global-pkill-guard").error(notice, exc_info=True)
        return _judge(command, 0, False)


def _judge(command: str, depth: int, exempt: bool) -> Optional[str]:
    """回傳違規類別（'pkill'／'killall'／'orphan-root'）或 None。"""
    statements = parse_command_statements(command)
    if not statements:
        return None
    exempt = exempt and _quoting_keeps_split(command)
    bindings: Dict[str, List[str]] = {}
    for stmt in statements:
        idx = skip_prefix_wrapper_count(stmt)
        if idx >= len(stmt):
            continue
        if not (exempt and _bind_loop(stmt, bindings)):
            found = _scan_with_bindings(stmt, bindings, depth, exempt)
            if found:
                return found
        # 直接或經 python 直譯器呼叫孤兒清理腳本
        args = stmt[idx:]
        if any(os.path.basename(t) == _ORPHAN_SCRIPT for t in args):
            has_kill = "--kill" in args
            has_root = any(t == "--root" or t.startswith("--root=") for t in args)
            if has_kill and has_root:
                return "orphan-root"
    return None


def _message(kind: str, command: str) -> str:
    head = f"被攔截的命令：{command[:200]}\n\n"
    if kind == "orphan-root":
        why = ("理由：`orphan-test-procs.py --kill` 搭配 `--root` 會終止指定目錄下"
               "所有符合條件的程序，指向專案以外的目錄即波及其他專案。\n\n")
    else:
        why = (f"理由：`{kind}` 以名稱或樣式比對全機程序，會終止其他 worktree 與"
               "其他專案的測試程序。\n\n")
    alt = (
        "替代做法：\n"
        "  1. 清理本專案逾時或中斷留下的孤兒測試程序：\n"
        "     python3 .claude/scripts/orphan-test-procs.py        # 預設只列出\n"
        "     python3 .claude/scripts/orphan-test-procs.py --kill # 只終止本專案範圍\n"
        "     （不帶 --root；--root 僅供測試縮小範圍）\n"
        "  2. 已知目標：`kill <PID>`，或終止整個程序群組 `kill -- -<PGID>`。\n"
        "  3. 逾時控制：python3 .claude/scripts/run-with-timeout.py\n"
        "誤擋時的改寫方式（守衛掃描語句內任何位置的 pkill/killall token）：\n"
        "  - 閱讀類命令（echo/printf/grep/rg/man/which/type/ls/cat/command -v）已放行，無須改寫。\n"
        "    例外：帶執行類選項（rg --pre、man -P/--pager/-H/--html=、less +）時，"
        "上述放行不適用，選項值會被當成執行器掃描。\n"
        "  - 語句第一個字是裸名稱 git、gh、ticket、doc 時引數放行：直接以裸名稱開頭執行，"
        "不加 sudo／env／xargs／timeout 等包裝、環境變數賦值、路徑或 sh -c。\n"
        "    git 只認 -C <路徑> 這一個全域選項，子命令限 log、show、diff、grep（不帶 -O／"
        "--open-files-in-pager）、status、commit、add、tag、notes、blame、branch、stash、"
        "reflog、shortlog、rev-parse、rev-list、ls-files、cat-file；\n"
        "    gh 子命令限 issue、pr、search、api、release、run、label。\n"
        "    命令字不加引號或反斜線，引號內避免單獨成字的分號等分隔符與反引號。\n"
        "  - 遠端或容器內執行（ssh/docker exec/kubectl exec）：改 `kill <PID>`，或在目標端另行處理。\n"
    )
    return "[全機 pkill/killall 被阻擋]\n\n" + head + why + alt


def main() -> int:
    logger = setup_hook_logging("global-pkill-guard")
    try:
        input_data = read_json_from_stdin(logger)
    except (json.JSONDecodeError, EOFError):
        logger.info("無法解析 stdin JSON，放行")
        return 0
    if not input_data or input_data.get("tool_name") != "Bash":
        return 0
    command = (input_data.get("tool_input") or {}).get("command", "") or ""
    if not command or not any(k in command for k in ("pkill", "killall", _ORPHAN_SCRIPT)):
        return 0
    kind = _find_violation(command)
    if kind is None:
        logger.debug("無違規命令位置 token，放行")
        return 0
    logger.warning("全機終止命令被阻擋（%s）：%s", kind, command[:200])
    text = build_text_or_fallback(
        lambda: _message(kind, command), BLOCK_REASON_FALLBACK, "global-pkill-guard", logger)
    print(text, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "global-pkill-guard"))
