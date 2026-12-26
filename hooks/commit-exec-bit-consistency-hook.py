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

判準：一律呼叫 lib/executable_bits.is_shebang_bytes，不另寫判準。index mode、
物件 ID 與路徑取自一次 `git diff --cached --raw`，路徑只作顯示、不傳回給 git
（不受命令列上限、cwd 子目錄與 pathspec 語法影響）。staged 內容以一次
`git cat-file --batch` 串流讀出，每筆只保留開頭。git 子程序數與引數長度不隨
staged 檔數增加（逐檔啟動在 Windows 上會超過 hook 逾時）。

失敗語意：任何內部例外 -> 寫日誌 + stderr 一行，exit 0（放行，失敗可見）。
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import threading
from pathlib import Path
from typing import IO, List, Optional, Tuple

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
# is_shebang_bytes 只看開頭兩個位元組
BLOB_HEAD_BYTES = 2
DRAIN_CHUNK_BYTES = 1024 * 1024
CAT_FILE_TIMEOUT_SECONDS = 10
GIT_COMMIT_PATTERN = re.compile(r"(?:^|[;&|(]\s*)git(?:\s+-C\s+(?:\"[^\"]*\"|'[^']*'|\S+))*\s+commit\b")


def is_git_commit_command(command: str) -> bool:
    return bool(GIT_COMMIT_PATTERN.search(command))


def _git_argv(cwd: str, *args: str) -> List[str]:
    return ["git", "--no-optional-locks", "-C", cwd, *args]


def _git(cwd: str, *args: str) -> bytes:
    result = subprocess.run(_git_argv(cwd, *args), capture_output=True, timeout=10)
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


def _write_object_ids(stream: IO[bytes], object_ids: List[str]) -> None:
    try:
        stream.write("".join(f"{oid}\n" for oid in object_ids).encode("ascii"))
        stream.close()
    except OSError:
        # git 提前結束（含逾時被終止）；失敗由讀取端以輸出不足回報
        pass


def _read_one_head(stream: IO[bytes]) -> Optional[bytes]:
    """讀一筆 "<oid> blob <size>\\n<內容>\\n"，回傳內容開頭；格式不符回 None。"""
    header = stream.readline().split()
    if len(header) != 3 or header[1] != b"blob":
        return None
    size = int(header[2])
    head = stream.read(min(size, BLOB_HEAD_BYTES))
    remaining = size - len(head)
    while remaining > 0:
        chunk = stream.read(min(remaining, DRAIN_CHUNK_BYTES))
        if not chunk:
            return None
        remaining -= len(chunk)
    return head if stream.read(1) == b"\n" else None


def _read_heads(stream: IO[bytes], total: int) -> List[bytes]:
    heads: List[bytes] = []
    for number in range(1, total + 1):
        head = _read_one_head(stream)
        if head is None:
            raise RuntimeError(f"git cat-file --batch 輸出不符（第 {number} 筆，共 {total} 筆）")
        heads.append(head)
    return heads


def _read_blob_heads(cwd: str, object_ids: List[str]) -> List[bytes]:
    """以一次 `git cat-file --batch` 依序讀出各 blob 的開頭。

    寫入放在另一個執行緒，避免兩端管線互相塞滿。逾時拋 TimeoutExpired，
    輸出與請求不符或結束碼非 0 拋 RuntimeError；訊息不含 staged 路徑。
    """
    if not object_ids:
        return []
    argv = _git_argv(cwd, "cat-file", "--batch", "--buffer")
    process = subprocess.Popen(
        argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        process.kill()

    timer = threading.Timer(CAT_FILE_TIMEOUT_SECONDS, expire)
    writer = threading.Thread(target=_write_object_ids, args=(process.stdin, object_ids), daemon=True)
    try:
        timer.start()
        writer.start()
        heads = _read_heads(process.stdout, len(object_ids))
        returncode = process.wait()
        if returncode != 0:
            raise RuntimeError(f"git cat-file --batch rc={returncode}")
        return heads
    except RuntimeError:
        # 逾時終止子程序造成的輸出不足，回報為逾時
        if expired.is_set():
            raise subprocess.TimeoutExpired(argv, CAT_FILE_TIMEOUT_SECONDS) from None
        raise
    finally:
        timer.cancel()
        process.kill()
        writer.join()
        process.stdout.close()
        process.wait()


def _staged_targets(cwd: str, logger) -> List[Tuple[str, str, str]]:
    """回傳本次新增／修改的一般檔 (路徑, index mode, 物件 ID)。"""
    raw = _git(cwd, "diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "--diff-filter=AM", "-z")
    # -z 格式為「":<舊 mode> <新 mode> <舊 ID> <新 ID> <狀態>"、路徑」成對出現
    fields = raw.split(b"\0")
    targets: List[Tuple[str, str, str]] = []
    for meta, raw_name in zip(fields[::2], fields[1::2]):
        _, mode, _, object_id = meta.decode("ascii").split()[:4]
        # 符號連結、子模組等不屬判定對象
        if mode not in (MODE_PLAIN, MODE_EXEC):
            continue
        try:
            name = raw_name.decode("utf-8")
        except UnicodeDecodeError:
            logger.debug("檔名非 UTF-8，略過: %r", raw_name)
            continue
        targets.append((name, mode, object_id))
    return targets


def evaluate_staged(cwd: str, logger) -> Optional[str]:
    """回傳提示文字；staged 檔全部一致回傳 None。"""
    targets = _staged_targets(cwd, logger)
    heads = _read_blob_heads(cwd, [object_id for _, _, object_id in targets])
    logger.info("批次讀取 staged blob 開頭: %d 個（git diff --raw + 單次 git cat-file --batch）", len(heads))
    need_exec: List[str] = []
    need_plain: List[str] = []
    for (name, mode, _), head in zip(targets, heads):
        shebang = is_shebang_bytes(head)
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
