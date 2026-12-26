"""阻擋型 PreToolUse hook 的列舉（測試輔助，不依賴 hook 執行環境）。

範圍：settings.json 經 hook_registry.merge_dispatch_registry 合併後的 PreToolUse
hook，扣除分派器本身。以 ast 判定原始碼是否具阻擋能力。
"""

import ast
import json
import re
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from lib.hook_registry import merge_dispatch_registry  # noqa: E402

_DISPATCHER_NAME = "hook-dispatcher.py"
_BLOCK_CONSTANT_NAMES = frozenset({"EXIT_BLOCK", "EXIT_DENY"})
_EXIT_CALL_NAMES = frozenset({"exit", "_exit", "SystemExit"})
_HOOK_PATH_RE = re.compile(r"\$\{?CLAUDE_PROJECT_DIR\}?\"?/([^\s\"']+\.py)")


def _is_block_value(node) -> bool:
    """節點是否為阻擋結束碼（整數 2、EXIT_BLOCK、EXIT_DENY，含條件運算式任一邊）。"""
    if isinstance(node, ast.IfExp):
        return _is_block_value(node.body) or _is_block_value(node.orelse)
    if isinstance(node, ast.Constant):
        return type(node.value) is int and node.value == 2
    name = getattr(node, "id", None) or getattr(node, "attr", None)
    return name in _BLOCK_CONSTANT_NAMES


def _call_name(node: ast.Call) -> str:
    return getattr(node.func, "id", None) or getattr(node.func, "attr", None) or ""


def is_blocking_source(text: str) -> bool:
    """原始碼有字串常數 deny，或 return／exit 呼叫的值為阻擋結束碼。"""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Constant) and node.value == "deny":
            return True
        if isinstance(node, ast.Return) and _is_block_value(node.value):
            return True
        if isinstance(node, ast.Call) and _call_name(node) in _EXIT_CALL_NAMES:
            if any(_is_block_value(arg) for arg in node.args):
                return True
    return False


def calls_function(text: str, function_name: str) -> bool:
    """原始碼是否有呼叫指定名稱的函式。"""
    return any(
        isinstance(node, ast.Call) and _call_name(node) == function_name
        for node in ast.walk(ast.parse(text))
    )


def list_blocking_pretooluse_hooks(root: Path) -> List[Path]:
    """回傳 root 專案中已註冊且具阻擋能力的 PreToolUse hook 路徑（排序、不重複）。"""
    root = Path(root)
    settings = json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))
    merged = merge_dispatch_registry(settings, root)
    paths = set()
    for entry in merged.get("hooks", {}).get("PreToolUse", []):
        for hook in entry.get("hooks", []):
            match = _HOOK_PATH_RE.search(hook.get("command", ""))
            if match and Path(match.group(1)).name != _DISPATCHER_NAME:
                paths.add(root / match.group(1))
    return sorted(p for p in paths if is_blocking_source(p.read_text(encoding="utf-8")))
