#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""提交前權限位與 shebang 一致性提示 hook（PreToolUse Bash）。

職責：
    git commit 執行前，檢查本次 staged 的新增／修改檔：
    - 有 shebang 卻 index mode 100644 -> 提示應 +x
    - 無 shebang 卻 index mode 100755 -> 提示應 -x
    提示受眾含模型，走 additionalContext，不阻擋（exit 0）。

判準：一律呼叫 lib/executable_bits.has_shebang；staged 內容以 `git show :<path>`
寫入暫存檔後交給該函式，不另寫判準。index mode 取自 `git ls-files -s`。

失敗語意：任何內部例外 -> 寫日誌 + stderr 一行，exit 0（放行，失敗可見）。
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib import (  # noqa: E402
    setup_hook_logging,
    run_hook_safely,
    read_json_from_stdin,
    get_project_root,
    emit_hook_output,
)
from lib.executable_bits import has_shebang  # noqa: E402

HOOK_NAME = "commit-exec-bit-consistency-hook"
EXIT_SUCCESS = 0
MODE_PLAIN = "100644"
MODE_EXEC = "100755"
GIT_COMMIT_PATTERN = re.compile(r"(?:^|[;&|(]\s*)git(?:\s+-C\s+(?:\"[^\"]*\"|'[^']*'|\S+))*\s+commit\b")


def is_git_commit_command(command: str) -> bool:
    return bool(GIT_COMMIT_PATTERN.search(command))


def _git(cwd: str, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", cwd, *args],
        capture_output=True, timeout=10,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} rc={result.returncode}: {result.stderr.decode(errors='replace')}")
    return result.stdout


def _resolve_cwd(command: str, base_dir: str, logger) -> Optional[str]:
    """命令含 `git -C <path>` 時以該 path 為 cwd；無法靜態解析回 None。"""
    try:
        tokens = shlex.split(command)
    except ValueError as e:
        logger.debug("命令無法 shlex 解析，略過: %s", e)
        return None
    for i, tok in enumerate(tokens[:-2]):
        if tok == "git" and tokens[i + 1] == "-C":
            path = tokens[i + 2]
            if any(c in path for c in "$`~*"):
                logger.debug("git -C 路徑無法靜態解析，略過: %s", path)
                return None
            return str(Path(base_dir) / path)
    return base_dir


def evaluate_staged(cwd: str, logger) -> Optional[str]:
    """回傳提示文字；staged 檔全部一致回傳 None。"""
    raw = _git(cwd, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=AM", "-z")
    paths = [p for p in raw.decode("utf-8", errors="replace").split("\0") if p]
    if not paths:
        return None
    modes = {}
    entries = _git(cwd, "ls-files", "-s", "-z", "--", *paths).decode("utf-8", errors="replace")
    for entry in entries.split("\0"):
        if not entry:
            continue
        meta, _, name = entry.partition("\t")
        modes[name] = meta.split()[0]
    need_exec: List[str] = []
    need_plain: List[str] = []
    for name in paths:
        mode = modes.get(name)
        if mode not in (MODE_PLAIN, MODE_EXEC):
            continue  # 符號連結、子模組等不屬判定對象
        blob = _git(cwd, "show", f":{name}")
        with tempfile.NamedTemporaryFile() as tmp:
            tmp.write(blob)
            tmp.flush()
            shebang = has_shebang(Path(tmp.name))
        if shebang and mode == MODE_PLAIN:
            need_exec.append(name)
        elif not shebang and mode == MODE_EXEC:
            need_plain.append(name)
    if not need_exec and not need_plain:
        return None
    lines = ["[權限位與 shebang 不一致提示]（判準：lib/executable_bits.has_shebang，staged 內容）"]
    for name in need_exec:
        lines.append(f"  有 shebang 但 index mode 100644，應 +x: {name}")
    for name in need_plain:
        lines.append(f"  無 shebang 但 index mode 100755，應 -x: {name}")
    lines.append("修正：git update-index --chmod=+x|-x <path>（於提交前執行）。本提示不阻擋提交。")
    return "\n".join(lines)


def check_commit(input_data: dict, logger) -> Optional[str]:
    command = (input_data.get("tool_input") or {}).get("command", "")
    if not is_git_commit_command(command):
        return None
    base = input_data.get("cwd") or get_project_root()
    cwd = _resolve_cwd(command, base, logger)
    if cwd is None:
        return None
    return evaluate_staged(cwd, logger)


def main() -> int:
    logger = setup_hook_logging(HOOK_NAME)
    input_data = read_json_from_stdin(logger)
    if input_data is None or input_data.get("tool_name", "") != "Bash":
        return EXIT_SUCCESS
    try:
        msg = check_commit(input_data, logger)
    except Exception as e:
        logger.error("權限位一致性檢查失敗: %s", e, exc_info=True)
        sys.stderr.write(f"[{HOOK_NAME}] 檢查失敗（不阻擋）: {e}\n")
        return EXIT_SUCCESS
    if msg:
        logger.info("提示權限位不一致: %s", msg.replace("\n", " | "))
        emit_hook_output("PreToolUse", additional_context=msg, audience="all", input_data=input_data)
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, HOOK_NAME))
