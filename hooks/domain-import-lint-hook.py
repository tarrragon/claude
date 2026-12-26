#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""domain-import-lint-hook.py — domain 層 import 方向 lint（ARCH-BAL-001 防護）

lib/domain/ 禁止 import data/ / presentation/ / flutter/ / riverpod。
掛載於 PreToolUse:Bash（commit 時觸發），違反 exit 2 阻擋。

事件層守衛 git-ref-transaction-content-guard.py 經
`.claude/lib/commit_content_guards.py` 的 `_check_domain_import` 重用
`match_forbidden_import`，只看該次提交新增的行，命中時印警告、不阻擋。

由專案套件名（作用根 pubspec.yaml 的 name）衍生的樣式只擋相對 HEAD 的新增行；
存量行命中時以 additionalContext 輸出一行提醒、不擋。取不到新增行時無法區分
新增與存量，命中全部擋下。讀不到套件名時輸出一行「未檢查」提醒。不含套件名的
樣式為全量掃描。受眾：提醒給模型，日誌給營運。

2026-09-04 遷移至 hook_utils 統一日誌
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent.parent))  # .claude/ — for `from lib import ...`

from lib import (  # noqa: E402
    emit_hook_output,
    read_json_from_stdin,
    run_hook_safely,
    setup_hook_logging,
)
from lib.hook_base import get_project_root, has_parallel_dispatch  # noqa: E402
from lib.git_utils import get_action_root  # noqa: E402
from lib.git_command_parse import (  # noqa: E402
    classify_parse_cause,
    contains_git_word,
    explain_parse_cause,
    find_git_invocations,
)

DOMAIN_DIR = "lib/domain"

PACKAGE_SUBPATHS = ("data", "presentation", "core/ui")
_GIT_TIMEOUT_SECONDS = 10

UNRESOLVED_NOTICE = (
    "[domain-import-lint] 無法取得新增行，無法區分新增與存量，套件名樣式的命中全部擋下。"
    "排除 git 失敗的原因後重試同一命令。"
)
NO_PACKAGE_NAME_NOTICE = (
    "[domain-import-lint] 提醒（不阻擋）：讀不到套件名，套件名衍生的三條樣式本次未檢查。"
)

# 不含套件名的樣式（全量掃描）；套件名衍生樣式見 build_package_patterns
FORBIDDEN_PATTERNS = [
    re.compile(r"import\s.*package:flutter/"),
    re.compile(r"import\s.*package:flutter_riverpod/"),
    re.compile(r"import\s.*package:riverpod/"),
    re.compile(r"import\s.*dart:ui"),
]


def is_commit_command(command: str) -> Optional[bool]:
    """判斷是否為 git commit 或 git merge 呼叫（含 amend，維持原掃描範圍）。

    以共用解析器判定（涵蓋 git -C x commit、bash -c 等；echo 與引號內文字不誤判）。
    回傳 None 表示命令含 git 字樣但無法解析，由 main() 決定處置。
    """
    return classify_commit_command(command)[0]


def classify_commit_command(command: str) -> Tuple[Optional[bool], Optional[str]]:
    """同 is_commit_command，另回傳無法確認的成因（tokenize 失敗或僅掃描命中）。"""
    if not contains_git_word(command):
        return False, None
    invocations = find_git_invocations(command, {"commit", "merge"}, scan=True)
    cause = classify_parse_cause(invocations)
    if cause is not None:
        return None, cause  # tokenize 失敗，或僅掃描命中（辨識不確定）：比照無法解析
    return bool(invocations), None


def read_package_name(project_root: str, logger=None) -> Optional[str]:
    """`<project_root>/pubspec.yaml` 頂層 name；讀不到時回傳 None。"""
    try:
        text = (Path(project_root) / "pubspec.yaml").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        reason = f"{type(exc).__name__}: {exc}"
    else:
        found = re.search(r"^name:[ \t]*([A-Za-z0-9_]+)", text, re.MULTILINE)
        if found:
            return found.group(1)
        reason = "pubspec.yaml 沒有頂層 name"
    if logger is not None:
        logger.info("讀不到套件名，只判定不含套件名的樣式：%s", reason)
    return None


def build_package_patterns(package_name: Optional[str]) -> list[re.Pattern]:
    if not package_name:
        return []
    return [
        re.compile(rf"import\s.*package:{re.escape(package_name)}/{re.escape(sub)}/")
        for sub in PACKAGE_SUBPATHS
    ]


def match_forbidden_import(line: str, package_name: Optional[str] = None) -> list[re.Pattern]:
    """該行命中的樣式（含套件名衍生者，package_name 有值時）；沒有命中時為空清單。"""
    patterns = FORBIDDEN_PATTERNS + build_package_patterns(package_name)
    return [pattern for pattern in patterns if pattern.search(line)]


def scan_domain_imports(project_root: str) -> list[str]:
    domain_path = Path(project_root) / DOMAIN_DIR
    if not domain_path.is_dir():
        return []

    violations = []
    for dart_file in domain_path.rglob("*.dart"):
        with open(dart_file, "r", encoding="utf-8") as f:
            for line_no, line in enumerate(f, 1):
                stripped = line.strip()
                if not stripped.startswith("import"):
                    continue
                for _pattern in match_forbidden_import(stripped):
                    rel = dart_file.relative_to(project_root)
                    violations.append(f"  {rel}:{line_no}: {stripped}")
    return violations


def _git_output(project_root: str, *args: str) -> str:
    """執行 git 並回傳 stdout；失敗時拋 OSError 或 subprocess.SubprocessError。"""
    return subprocess.run(
        ["git", "-C", str(project_root), "-c", "core.quotePath=false", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_GIT_TIMEOUT_SECONDS,
        check=True,
    ).stdout


def _parse_added_lines(diff_text: str) -> list[Tuple[str, int, str]]:
    """`git diff -U0` 輸出中 .dart 檔的新增行：（路徑, 行號, 文字）。

    路徑被 git 加引號（含引號、反斜線、控制字元）時拋 ValueError：認不出檔案
    就無法區分新增與存量。
    """
    added = []
    path: Optional[str] = None
    line_no = 0
    in_header = False
    for line in diff_text.split("\n"):
        if line.startswith("diff --git "):
            in_header, path = True, None
        elif line.startswith("@@"):
            in_header = False
            line_no = int(re.match(r"@@ -\S+ \+(\d+)", line).group(1))
        elif in_header:
            if line.startswith('+++ "'):
                raise ValueError(f"無法解析的 diff 路徑：{line}")
            if line.startswith("+++ b/"):
                # 含空白的路徑，git 在行尾補一個 tab
                path = line[len("+++ b/"):].rstrip("\t")
        elif line.startswith("+"):
            if path is not None and path.endswith(".dart"):
                added.append((path, line_no, line[1:]))
            line_no += 1
    return added


def _added_domain_lines(
    project_root: str, logger=None
) -> Optional[list[Tuple[str, int, str]]]:
    """lib/domain 相對 HEAD 的新增行與未追蹤檔全部行；取不到時回傳 None。

    路徑相對 project_root（--relative：作用根可能是 repo 的子目錄）。其餘旗標
    固定輸出格式，使用者的 diff 設定不得讓新增行被誤判為存量。
    """
    try:
        added = _parse_added_lines(_git_output(
            project_root, "diff", "HEAD", "-U0", "--no-color", "--no-ext-diff",
            "--no-textconv", "--text", "--relative", "--inter-hunk-context=0",
            "--src-prefix=a/", "--dst-prefix=b/", "--", DOMAIN_DIR,
        ))
        untracked = _git_output(
            project_root, "ls-files", "-z", "--others", "--exclude-standard", "--", DOMAIN_DIR,
        )
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        if logger is not None:
            logger.info("取不到新增行，套件名樣式不判定：%s: %s", type(exc).__name__, exc)
        return None

    for rel in untracked.split("\0"):
        if not rel.endswith(".dart"):
            continue
        try:
            with open(Path(project_root) / rel, "r", encoding="utf-8") as f:
                added.extend((rel, no, line.rstrip("\n")) for no, line in enumerate(f, 1))
        except (OSError, UnicodeDecodeError) as exc:
            if logger is not None:
                logger.info("未追蹤檔讀取失敗，略過 %s: %s", rel, exc)
    return added


def scan_package_imports(
    project_root: str, package_name: Optional[str], logger=None
) -> Tuple[list[str], list[str], list[str]]:
    """套件名衍生樣式的命中：（新增行, 存量行, 無法區分）三個清單。"""
    patterns = build_package_patterns(package_name)
    domain_path = Path(project_root) / DOMAIN_DIR
    if not patterns or not domain_path.is_dir():
        return [], [], []

    hits = []
    for dart_file in sorted(domain_path.rglob("*.dart")):
        rel = str(dart_file.relative_to(project_root))
        with open(dart_file, "r", encoding="utf-8") as f:
            for line_no, line in enumerate(f, 1):
                stripped = line.strip()
                if stripped.startswith("import") and any(p.search(stripped) for p in patterns):
                    hits.append((rel, line_no, f"  {rel}:{line_no}: {stripped}"))

    added = _added_domain_lines(project_root, logger)
    if added is None:
        return [], [], [text for _, _, text in hits]
    added_keys = {(path, no) for path, no, _ in added}
    new_hits = [text for rel, no, text in hits if (rel, no) in added_keys]
    stock_hits = [text for rel, no, text in hits if (rel, no) not in added_keys]
    return new_hits, stock_hits, []


def build_stock_reminder(stock_hits: list[str]) -> str:
    first = stock_hits[0].strip().split(": ", 1)[0]
    return (
        f"[domain-import-lint] 提醒（不阻擋）：lib/domain 內有 {len(stock_hits)} 行既有的 "
        "import 違反方向（專案套件的 data、presentation、core/ui），"
        f"第一筆：{first}。這些行已在版本庫內，本次不擋；新增的違規行會被擋下。"
    )


def _resolve_action_root(hook_input: dict) -> str:
    """lib/domain 掃描的作用根。

    基底取 CLAUDE_PROJECT_DIR，未設定時退回 get_project_root()；payload 帶 cwd
    時改取 cwd 所屬 checkout（情境 C：env 指向 MAIN、cwd 在 linked worktree）。
    缺 cwd 不呼叫 get_action_root（其缺 cwd 會寫 stderr），沿用基底。
    """
    root = os.environ.get("CLAUDE_PROJECT_DIR", "") or str(get_project_root())
    if hook_input.get("cwd"):
        return str(get_action_root(hook_input, Path(root)))
    return root


def _has_domain_dir(root: str) -> bool:
    """作用根下是否有 lib/domain（掃描與阻擋的前提）。"""
    return (Path(root) / DOMAIN_DIR).is_dir()


def main() -> int:
    logger = setup_hook_logging("domain-import-lint-hook")

    hook_input = read_json_from_stdin(logger)
    if hook_input is None:
        return 0

    tool_name = hook_input.get("tool_name", "")
    if tool_name != "Bash":
        logger.debug("非 Bash 工具，跳過: %s", tool_name)
        return 0

    # 專案沒有 lib/domain 時沒有可保護的對象：直接放行，連同下方「無法解析」
    # 的並行期阻擋一起略過（否則非 Flutter 專案在並行期會被擋下而毫無保護作用）
    action_root = _resolve_action_root(hook_input)
    if not _has_domain_dir(action_root):
        logger.debug("專案無 %s，跳過", DOMAIN_DIR)
        return 0

    tool_input = hook_input.get("tool_input", {})
    command = tool_input.get("command", "")
    is_commit, parse_cause = classify_commit_command(command)
    if is_commit is None:
        # 無法解析：比照 bare-commit-guard，並行期保守擋下、非並行期僅提醒。
        # 提醒走 stderr 直接 print（logger.warning 會觸發 hook error 顯示）。
        if has_parallel_dispatch(get_project_root()):
            logger.info("命令含 git 字樣但無法安全解析，並行期保守阻擋")
            print(
                "[domain-import-lint] 命令無法安全解析，並行派發期間保守阻擋。"
                f"{explain_parse_cause(parse_cause)}請改寫後重送。",
                file=sys.stderr,
            )
            return 2
        logger.info("命令含 git 字樣但無法安全解析，非並行期提醒放行")
        print(
            "[domain-import-lint] 提醒：命令無法安全解析，未檢查 domain import 方向。"
            f"{explain_parse_cause(parse_cause)}",
            file=sys.stderr,
        )
        return 0
    if not is_commit:
        logger.debug("非 commit/merge 命令，跳過")
        return 0

    if not os.environ.get("CLAUDE_PROJECT_DIR", ""):
        logger.info("CLAUDE_PROJECT_DIR 未設定，跳過掃描")
        return 0

    return _judge_domain_imports(action_root, logger)


def _judge_domain_imports(action_root: str, logger) -> int:
    full_hits = scan_domain_imports(action_root)
    package_name = read_package_name(action_root, logger)
    new_hits, stock_hits, unresolved = scan_package_imports(action_root, package_name, logger)

    reminder = None
    if package_name is None:
        reminder = NO_PACKAGE_NAME_NOTICE
        logger.info("domain import lint 未檢查：讀不到套件名，套件名衍生的三條樣式未判定")
    elif stock_hits:
        reminder = build_stock_reminder(stock_hits)
        logger.info("domain import lint 提醒：套件名樣式存量命中 %d 行", len(stock_hits))

    violations = full_hits + new_hits + unresolved
    if violations:
        msg = (
            "[domain-import-lint] domain 層 import 方向違規\n\n"
            + "\n".join(violations)
            + "\n\ndomain/ 禁止 import data/ / presentation/ / flutter/ / riverpod\n"
            "（ARCH-BAL-001 防護）"
        )
        if unresolved:
            msg += "\n\n" + UNRESOLVED_NOTICE
        if reminder:
            msg += "\n\n" + reminder
        logger.info(
            "domain import lint 阻擋：全量掃描 %d 處、相對 HEAD 新增行的套件名樣式 %d 處、"
            "無法區分新增與存量 %d 處",
            len(full_hits), len(new_hits), len(unresolved),
        )
        print(msg, file=sys.stderr)
        return 2

    if reminder:
        emit_hook_output("PreToolUse", additional_context=reminder)
    else:
        logger.debug("domain import lint 通過（無違規）")
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "domain-import-lint-hook"))
