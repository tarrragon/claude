#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""
Version Release Guard Hook

Purpose: 攔截版本推進相關的 git commit，確保透過正式版本發布流程執行

Trigger: PreToolUse (Bash git commit)
Detection: 只看實際執行的 git commit 呼叫的引數（含引數內命令替換的 heredoc 正文、
`-F -` 提交自身的 heredoc 正文），
比對 feat(v 或版本號加 release／version 字樣；無法解析的命令判為非提交

Checks:
1. 是否透過 version_release.py 執行
2. pubspec.yaml 版本是否已更新
3. CHANGELOG.md 版本是否一致

重構紀錄 (v0.28.0):
- 使用 .claude/lib/hook_io 共用模組
- 使用 .claude/lib/git_utils 共用模組
- 消除重複程式碼

重構紀錄:
- 遷移至統一日誌系統 (hook_utils)
"""

import logging
import os
import re
import sys
from collections import Counter
from pathlib import Path

_CLAUDE_DIR = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_CLAUDE_DIR))
sys.path.insert(0, str(_CLAUDE_DIR / "hooks"))

from lib.hook_io import read_hook_input
from lib.git_command_parse import find_git_invocations
from lib.git_utils import get_action_root, get_project_root
from lib import setup_hook_logging, run_hook_safely, emit_hook_output

_HEREDOC_OPEN_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1")
_SUBSTITUTION_HEREDOC_RE = re.compile(r"\$\(\s*cat\s+<<-?\s*(['\"]?)(\w+)\1")
_GIT_COMMIT_RE = re.compile(r"\bgit\b[\s\S]*\bcommit\b")
_COMMAND_SEPARATOR_RE = re.compile(r"&&|\|\||[;|\n]")


def _stdin_heredoc_marker(args: list) -> str:
    """提交以 stdin 讀訊息且自身帶 heredoc 時回標記名，否則回空字串。"""
    pairs = list(zip(args, args[1:]))
    if "--file=-" not in args and ("-F", "-") not in pairs and ("--file", "-") not in pairs:
        return ""
    if "<<" not in args:
        return ""
    # `<<-EOF` 切成 `<<`、`-EOF`；`<<- EOF` 切成 `<<`、`-`、`EOF`
    words = (word.lstrip("-") for word in args[args.index("<<") + 1:])
    return next((word for word in words if word), "")


def _message_heredoc_bodies(command: str, markers: Counter, stdin_markers: Counter) -> list:
    """取回屬於提交訊息的 heredoc 正文（解析器已先剝除正文）。

    `markers` 是引數中 `$(cat <<標記` 的次數：開頭行須位於 `git ... commit` 之後。
    `stdin_markers` 是 `-F -` 提交自身的 heredoc：`<<` 須與 `git ... commit`
    在同一個簡單命令上。其他指令的 heredoc 不屬於提交訊息。
    """
    bodies = []
    outside = []  # 上一個非訊息 heredoc 之後、不屬於任何正文的行
    lines = command.split("\n")
    i = 0
    while i < len(lines) and sum(markers.values()) + sum(stdin_markers.values()) > 0:
        line = lines[i]
        i += 1
        outside.append(line)
        opened = _HEREDOC_OPEN_RE.search(line)
        if not opened:
            continue
        marker = opened.group(2)
        end = next((j for j in range(i, len(lines)) if lines[j].strip() == marker), None)
        if end is None:
            break
        before = "\n".join(outside[:-1] + [line[:opened.start()]]).replace("\\\n", " ")
        if (
            _SUBSTITUTION_HEREDOC_RE.search(line)
            and markers[marker] > 0
            and _GIT_COMMIT_RE.search("\n".join(outside))
        ):
            bodies.append("\n".join(lines[i:end]))
            markers[marker] -= 1
        elif stdin_markers[marker] > 0 and _GIT_COMMIT_RE.search(
            _COMMAND_SEPARATOR_RE.split(before)[-1]
        ):
            bodies.append("\n".join(lines[i:end]))
            stdin_markers[marker] -= 1
        else:
            outside = []
        i = end + 1
    return bodies


def _commit_message_text(command: str, logger: logging.Logger) -> str:
    """回傳實際執行的 git commit 的引數文字；沒有這種呼叫時回空字串。"""
    invocations = find_git_invocations(command, {"commit"})
    # None（無法解析）與空清單處置相同：本守衛只提醒，判為非提交
    if not invocations:
        reason = "unparseable" if invocations is None else "no git commit invocation"
        logger.debug(f"Not a git commit: {reason}")
        return ""
    args = [arg for invocation in invocations for arg in invocation.args]
    markers = Counter(
        match.group(2) for arg in args for match in _SUBSTITUTION_HEREDOC_RE.finditer(arg)
    )
    stdin_markers = Counter(filter(None, (_stdin_heredoc_marker(i.args) for i in invocations)))
    return "\n".join(args + _message_heredoc_bodies(command, markers, stdin_markers))


def is_version_release_commit(tool_input: dict, logger: logging.Logger) -> tuple:
    """檢查是否為版本發布相關的 commit。"""
    text = _commit_message_text(tool_input.get("command", ""), logger)
    if not text:
        return False, None

    # 檢查是否包含版本號模式
    # 模式 1: feat(v0.XX.X): 或 feat(vX.X.X):
    version_pattern_feat = r"feat\(v\d+\.\d+\.?\d*\)"
    # 模式 2: 直接包含版本號 v0.XX.X
    version_pattern_direct = r"v\d+\.\d+\.?\d*"

    match_feat = re.search(version_pattern_feat, text)
    match_direct = re.search(version_pattern_direct, text)

    if match_feat:
        logger.debug(f"Detected version release commit (feat pattern): {match_feat.group()}")
        return True, match_feat.group()
    elif match_direct and ("release" in text.lower() or "version" in text.lower()):
        logger.debug(f"Detected version release commit (direct pattern): {match_direct.group()}")
        return True, match_direct.group()

    return False, None


def is_via_version_release_script(logger: logging.Logger) -> bool:
    """檢查是否透過 version_release.py 執行。"""
    result = os.environ.get("VERSION_RELEASE_SCRIPT") == "1"
    logger.debug(f"Version release script check: {result}")
    return result


def check_pubspec_version(logger: logging.Logger, payload: dict) -> tuple:
    """檢查 pubspec.yaml 版本是否符合 CHANGELOG 版本（讀 payload.cwd 所屬 checkout）。"""
    # payload 無 cwd 時直接用 get_project_root，避免 helper 的 stderr 噪音
    project_root = Path(get_action_root(payload) if payload.get("cwd") else get_project_root())
    pubspec_path = project_root / "pubspec.yaml"
    changelog_path = project_root / "CHANGELOG.md"

    if not pubspec_path.exists():
        logger.debug(f"no pubspec, skipping version check: {pubspec_path}")
        return True, "no pubspec"

    if not changelog_path.exists():
        error_msg = "CHANGELOG.md 不存在"
        logger.warning(error_msg)
        return False, error_msg

    # 讀取 pubspec.yaml 版本
    pubspec_content = pubspec_path.read_text()
    pubspec_match = re.search(r"version:\s*(\d+\.\d+\.?\d*)", pubspec_content)
    if not pubspec_match:
        error_msg = "無法從 pubspec.yaml 解析版本號"
        logger.warning(error_msg)
        return False, error_msg
    pubspec_version = pubspec_match.group(1)

    # 讀取 CHANGELOG.md 最新版本
    changelog_content = changelog_path.read_text()
    changelog_match = re.search(r"\[(\d+\.\d+\.?\d*)\]", changelog_content)
    if not changelog_match:
        error_msg = "無法從 CHANGELOG.md 解析版本號"
        logger.warning(error_msg)
        return False, error_msg
    changelog_version = changelog_match.group(1)

    # 比較版本
    if pubspec_version != changelog_version:
        error_msg = f"版本不一致: pubspec.yaml={pubspec_version}, CHANGELOG.md={changelog_version}"
        logger.warning(error_msg)
        return False, error_msg

    logger.info(f"Version check passed: {pubspec_version}")
    return True, pubspec_version


def main() -> int:
    """主函式。"""
    logger = setup_hook_logging("version-release-guard")

    hook_input = read_hook_input()
    tool_name = hook_input.get("tool_name", "")
    tool_input = hook_input.get("tool_input") or {}

    # 只處理 Bash 工具
    if tool_name != "Bash":
        logger.debug("Tool is not Bash, skipping version check")
        return 0

    # 檢查是否為版本發布相關的 commit
    is_version_commit, version_tag = is_version_release_commit(tool_input, logger)

    if not is_version_commit:
        logger.debug("Not a version release commit")
        return 0

    logger.info(f"Detected version release commit: {version_tag}")
    warnings = []

    # 檢查 1: 是否透過 version_release.py 執行
    if not is_via_version_release_script(logger):
        # 不強制攔截，改為警告提示
        warning_msg = f"""
[Version Release Guard] 版本推進檢測

偵測到版本相關 commit: {version_tag}

建議使用正式版本發布流程:
  uv run .claude/skills/version-release/scripts/version_release.py check
  uv run .claude/skills/version-release/scripts/version_release.py release

若確認要直接 commit，請確保:
1. pubspec.yaml 版本已更新
2. CHANGELOG.md 已更新
3. 所有相關 Tickets 已完成

繼續執行中...
"""
        logger.warning("Not executing via version_release.py")
        warnings.append(warning_msg)

    # 檢查 2: pubspec.yaml 版本一致性
    version_ok, version_info = check_pubspec_version(logger, hook_input)
    if not version_ok:
        warnings.append(f"[Version Release Guard] 警告: {version_info}")

    # 通過檢查（改為警告模式而非阻止）
    logger.info("Version release guard passed")
    if warnings:
        # 提醒走 additionalContext，不帶決定（allow 會讓整條 Bash 命令略過權限提示）
        emit_hook_output(
            "PreToolUse",
            additional_context="\n".join(warnings),
            input_data=hook_input,
        )
    return 0


if __name__ == "__main__":
    exit_code = run_hook_safely(main, "version-release-guard")
    sys.exit(exit_code)
