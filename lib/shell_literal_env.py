#!/usr/bin/env python3
"""
同一命令內的字面變數賦值解析

供 Bash PreToolUse 守衛把 `W=/path; git -C $W commit` 的 `$W` 換成值。
用途是放寬阻擋，所以判準只往「不採用」偏：靜態值可能與 shell 實際值不同的
情形一律不列入，呼叫端維持原本的阻擋。

主要功能:
- literal_assignments: 命令內可確定值的變數 {名稱: 值}
- expand_known: 以已知變數展開字串，無法完全展開回 None
- statement_index: 語句在命令中的序號，供 literal_assignments 的 before 使用

語句切分沿用 git_command_parse，與守衛看到的 GitInvocation.statement 一致。
"""

import re
from typing import Dict, List, Optional, Tuple

from .git_command_parse import (
    _STATEMENT_SEPARATORS,
    _skip_wrappers,
    _tokenize_command,
)

_ASSIGNMENT_RE = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.DOTALL)
_REFERENCE_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
# zsh 的參照後修飾詞（$W:h）與下標（$W[1]）會改變值
_ZSH_SUFFIX_RE = re.compile(r":[A-Za-z&]|\[")

# 前一個分隔符：語句是否執行不確定，或在子 shell 執行
_BAD_PREVIOUS = frozenset({"||", "|", "&"})
# 後一個分隔符：語句在子 shell 執行（管線、背景），或是陣列賦值 NAME=(...)
_BAD_NEXT = frozenset({"|", "&", "("})

_OPENERS = frozenset({"if", "while", "until", "for", "select", "repeat", "{"})
_CLOSERS = frozenset({"fi", "done", "}"})
_PASS_KEYWORDS = frozenset({"then", "else", "elif", "do", "!", "time"})

# 出現即整條不採用：可改寫任意變數而靜態無法得知內容的命令；另含 case，
# 其樣式的 `)` 沒有對應的 `(`，括號深度無法可靠計算
_OPAQUE_COMMANDS = frozenset(
    {"eval", "source", ".", "trap", "let", "read", "mapfile", "readarray", "getopts", "case"}
)
_DECLARE_COMMANDS = frozenset(
    {"export", "local", "declare", "readonly", "typeset", "unset"}
)
# shell 會自行改寫或影響分詞的變數
_VOLATILE_NAMES = frozenset(
    {"PWD", "OLDPWD", "IFS", "RANDOM", "SECONDS", "LINENO", "UID", "EUID", "_"}
)
# 展開後仍含這些字元時，shell 可能再分詞或做 glob（bash）
_UNSAFE_VALUE_RE = re.compile(r"[\s*?\[\\$`~]")

_Statement = Tuple[List[str], str, str, int]  # (tokens, 前分隔符, 後分隔符, 括號深度)


def _statements(command: str) -> Optional[List[_Statement]]:
    tokens = _tokenize_command(command)
    if tokens is None:
        return None
    result: List[_Statement] = []
    current: List[str] = []
    previous = ""
    parens = 0
    for token in tokens + [""]:
        if token and token not in _STATEMENT_SEPARATORS:
            current.append(token)
            continue
        if current:
            result.append((current, previous, token, parens))
            current = []
            previous = token
        elif previous not in _BAD_PREVIOUS:
            # 連續分隔符（`)` 後接 `;` 等）：保留限制性較高的一個
            previous = token
        # 逐一計數：連續分隔符中的括號不可漏算
        parens = max(0, parens + (token == "(") - (token == ")"))
    return result


def statement_index(command: str, statement: List[str]) -> Optional[int]:
    """第一個與 statement 相同的頂層語句序號；找不到（如巢狀 `bash -c`）回 None。"""
    for index, (tokens, _, _, _) in enumerate(_statements(command) or []):
        if tokens == statement:
            return index
    return None


def _has_opaque_write(statements: List[_Statement]) -> bool:
    for tokens, _, _, _ in statements:
        idx = _skip_wrappers(tokens)
        if idx is None or idx >= len(tokens):
            continue
        head, args = tokens[idx], tokens[idx + 1:]
        if head in _OPAQUE_COMMANDS:
            return True
        if head in ("printf", "print") and any(a.startswith("-v") for a in args):
            return True
        if head in _DECLARE_COMMANDS and any(
            "$" in a.split("=", 1)[0] or (a.startswith("-") and "n" in a) for a in args
        ):
            return True  # 動態變數名稱或 nameref
    return False


def _write_count(name: str, command: str, statements: List[_Statement]) -> int:
    """名稱以「非參照」形式出現的次數。

    除賦值外，for／export／unset／`(( ))` 等寫入形式都讓名稱以裸字或
    `NAME<運算子>` 出現；一併計入，寧可多算。
    """
    if re.search(r"\$\{%s:{0,2}=" % name, command):
        return 2  # ${NAME=值}、zsh ${NAME::=值} 在展開時賦值
    pattern = re.compile(
        r"^(?:\+\+|--)?%s(?:$|\[|\+\+|--|(?:[-+*/%%&|^]|<<|>>)?=)" % name
    )
    return sum(1 for tokens, _, _, _ in statements for t in tokens if pattern.match(t))


def _depth_after_keywords(tokens: List[str], depth: int) -> int:
    """依語句頭的控制結構關鍵字更新深度。"""
    idx = 0
    while idx < len(tokens):
        token = tokens[idx]
        if token in _OPENERS:
            depth += 1
        elif token in _CLOSERS:
            depth -= 1
        elif token == "function":
            idx += 1
        elif token not in _PASS_KEYWORDS:
            break
        idx += 1
    return depth


def expand_known(text: str, assignments: Dict[str, str]) -> Optional[str]:
    """把 `$NAME` 與 `${NAME}` 換成值；仍有未知展開語法時回 None。"""
    pieces: List[str] = []
    end = 0
    for match in _REFERENCE_RE.finditer(text):
        name = match.group(1) or match.group(2)
        if name not in assignments:
            return None
        if match.group(2) and _ZSH_SUFFIX_RE.match(text, match.end()):
            return None
        pieces.append(text[end:match.start()])
        pieces.append(assignments[name])
        end = match.end()
    pieces.append(text[end:])
    value = "".join(pieces)
    if "$" in value or "`" in value or "~" in value:
        return None
    return value


def literal_assignments(command: str, before: Optional[int] = None) -> Dict[str, str]:
    """回傳命令中可確定值的變數。

    採用條件（全部成立）：語句只由 `NAME=value` 組成；名稱在整條命令只被寫入
    一次；不在控制結構、大括號或括號內；不接在 `||`、`|`、`&` 之後，也不接
    `|`、`&` 之前；值不含命令替換，值內變數已在結果中。

    before 為使用端的語句序號，只回傳在它之前的賦值；次數仍以整條命令計算。
    無法切分時回空字典。
    """
    statements = _statements(command)
    if statements is None or _has_opaque_write(statements):
        return {}
    result: Dict[str, str] = {}
    depth = 0
    for index, (tokens, previous, following, parens) in enumerate(statements):
        if before is not None and index >= before:
            break
        depth = _depth_after_keywords(tokens, depth)
        if depth > 0 or parens > 0 or previous in _BAD_PREVIOUS or following in _BAD_NEXT:
            continue
        matches = [_ASSIGNMENT_RE.match(t) for t in tokens]
        if not all(matches):
            continue
        for match in matches:
            name, raw = match.group(1), match.group(2)
            if name in _VOLATILE_NAMES or _write_count(name, command, statements) != 1:
                continue
            value = expand_known(raw, result)
            if value is not None and not _UNSAFE_VALUE_RE.search(value):
                result[name] = value
    return result
