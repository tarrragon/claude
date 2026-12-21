#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Output Style Plugin Override Hook（SessionStart）

用途：explanatory-output-style / learning-output-style 插件在 SessionStart 注入的
Insight 標題格式含 U+2605，與 language-constraints 規則 3 衝突。偵測任一插件實際
啟用時，以 additionalContext 注入不帶符號的替代標題格式；未啟用時零輸出。

啟用判定：依序讀 ~/.claude/settings.json、<專案>/.claude/settings.json、
<專案>/.claude/settings.local.json 的 enabledPlugins，後者覆寫前者。

異常：fail-open（不注入），寫 stderr 與日誌。
觸發條件：任一層 settings 讀檔或 JSON 解析失敗。

受眾：模型（additionalContext）。
"""

import json
import os
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))
from lib import (  # noqa: E402
    setup_hook_logging,
    run_hook_safely,
    read_json_from_stdin,
    get_project_root,
)
from lib.hook_io import emit_hook_output  # noqa: E402

HOOK_NAME = "output-style-plugin-override"
PLUGIN_NAMES = ("explanatory-output-style", "learning-output-style")

# 文字本身不得含 U+2600-27BF 與 U+1F300 以上字元（PC-080），故只以碼位描述
OVERRIDE_TEXT = (
    "輸出風格覆寫：Insight 區塊保留，但標題不得使用 U+2605 或任何符號字元"
    "（依 .claude/rules/core/language-constraints.md 規則 3 禁止 emoji 與裝飾符號）。"
    "標題改用純文字 Insight 加框線（U+2500），格式如下：\n"
    "\n"
    "`──── Insight ─────────────────────────────`\n"
    "[2-3 個教育性重點]\n"
    "`─────────────────────────────────────────`\n"
    "\n"
    "此格式取代插件注入的標題格式，其餘 Insight 內容規則不變。"
)


def _read_enabled_plugins(path: Path, logger) -> Optional[dict]:
    """讀單層 settings 的 enabledPlugins；檔案不存在回空 dict，解析失敗回 None。"""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        plugins = data.get("enabledPlugins", {}) if isinstance(data, dict) else {}
        return plugins if isinstance(plugins, dict) else {}
    except Exception as exc:  # noqa: BLE001 - fail-open，已寫 stderr 與日誌
        msg = "%s: 解析 settings 失敗 %s: %s，不注入" % (HOOK_NAME, path, exc)
        sys.stderr.write(msg + "\n")
        logger.error(msg)
        return None


def _any_plugin_enabled(root: Path, logger) -> Optional[bool]:
    """三層合併後任一目標插件為 true 則 True；任一層解析失敗回 None。"""
    paths = [
        Path(os.path.expanduser("~")) / ".claude" / "settings.json",
        root / ".claude" / "settings.json",
        root / ".claude" / "settings.local.json",
    ]
    merged = {}
    for p in paths:
        layer = _read_enabled_plugins(p, logger)
        if layer is None:
            return None
        merged.update(layer)
    return any(
        value is True and key.split("@")[0] in PLUGIN_NAMES
        for key, value in merged.items()
    )


def main() -> int:
    logger = setup_hook_logging(HOOK_NAME)
    input_data = read_json_from_stdin(logger)
    if input_data is None:
        return 0
    enabled = _any_plugin_enabled(get_project_root(), logger)
    if enabled is None:
        return 0
    if not enabled:
        logger.debug("輸出風格插件未啟用，不注入")
        return 0
    emit_hook_output("SessionStart", OVERRIDE_TEXT, audience="all", input_data=input_data)
    logger.info("輸出風格插件已啟用，已注入 Insight 標題覆寫")
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, HOOK_NAME))
