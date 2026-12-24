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

判準：一律呼叫 lib/executable_bits.is_shebang_bytes，不另寫判準。index mode 與
物件 ID 取自 `git ls-files -s`，staged 內容以一次 `git cat-file --batch` 全部讀出，
git 子程序數不隨 staged 檔數增加（逐檔啟動在 Windows 上會超過 hook 逾時）。

失敗語意：任何內部例外 -> 寫日誌 + stderr 一行，exit 0（放行，失敗可見）。
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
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
from lib.executable_bits import is_shebang_bytes  # noqa: E402

HOOK_NAME = "commit-exec-bit-consistency-hook"
EXIT_SUCCESS = 0
MODE_PLAIN = "100644"
MODE_EXEC = "100755"
GIT_COMMIT_PATTERN = re.compile(r"(?:^|[;&|(]\s*)git(?:\s+-C\s+(?:\"[^\"]*\"|'[^']*'|\S+))*\s+commit\b")


def is_git_commit_command(command: str) -> bool:
    return bool(GIT_COMMIT_PATTERN.search(command))


def _git(cwd: str, *args: str, stdin: Optional[bytes] = None) -> bytes:
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", cwd, *args],
        input=stdin, capture_output=True, timeout=10,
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


def _read_blobs(cwd: str, object_ids: List[str]) -> List[bytes]:
    """以一次 `git cat-file --batch` 依序讀出 blob；輸出與請求不符即拋 RuntimeError。"""
    if not object_ids:
        return []
    request = "".join(f"{oid}\n" for oid in object_ids).encode("ascii")
    output = _git(cwd, "cat-file", "--batch", stdin=request)
    blobs: List[bytes] = []
    pos = 0
    for oid in object_ids:
        # 每筆格式："<oid> blob <size>\n<內容>\n"
        header_end = output.find(b"\n", pos)
        header = output[pos:header_end].split() if header_end >= 0 else []
        if len(header) != 3 or header[1] != b"blob":
            raise RuntimeError(f"git cat-file --batch 輸出筆數不符或缺物件: {oid}")
        start = header_end + 1
        end = start + int(header[2])
        if output[end:end + 1] != b"\n":
            raise RuntimeError(f"git cat-file --batch 內容長度不符: {oid}")
        blobs.append(output[start:end])
        pos = end + 1
    return blobs


def evaluate_staged(cwd: str, logger) -> Optional[str]:
    """回傳提示文字；staged 檔全部一致回傳 None。"""
    raw = _git(cwd, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=AM", "-z")
    paths = [p for p in raw.decode("utf-8", errors="replace").split("\0") if p]
    if not paths:
        return None
    index = {}
    entries = _git(cwd, "ls-files", "-s", "-z", "--", *paths).decode("utf-8", errors="replace")
    for entry in entries.split("\0"):
        if not entry:
            continue
        meta, _, name = entry.partition("\t")
        mode, object_id = meta.split()[:2]
        index[name] = (mode, object_id)
    # 符號連結、子模組等不屬判定對象
    targets = [
        (name, *index[name]) for name in paths
        if name in index and index[name][0] in (MODE_PLAIN, MODE_EXEC)
    ]
    blobs = _read_blobs(cwd, [object_id for _, _, object_id in targets])
    logger.info("批次讀取 staged blob: %d 個（單次 git cat-file --batch）", len(blobs))
    need_exec: List[str] = []
    need_plain: List[str] = []
    for (name, mode, _), blob in zip(targets, blobs):
        shebang = is_shebang_bytes(blob)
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
