#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
AskUserQuestion Option Form Check Hook - PreToolUse Hook

功能：送出前檢查 AUQ payload 的選項說明形式缺漏，命中時以 additionalContext 提示
（只提示不阻擋，exit 0）。受眾：模型（additionalContext 為模型可見管道）。

三類缺漏：
1. option.description 空白
2. option.description 去頭尾空白後與 label 相同
3. question 含指示詞代替具體名稱

規則來源：.claude/pm-rules/askuserquestion-rules.md〈選項說明最低結構〉
異常語意：fail-open（解析失敗、非預期結構一律放行並記 warning）
"""

import json
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # .claude/ — for `from lib import ...`

from lib import setup_hook_logging, run_hook_safely, read_json_from_stdin  # noqa: E402
from lib.hook_io import emit_hook_output  # noqa: E402

HOOK_NAME = "askuserquestion-option-form-check"
RULES_PATH = ".claude/pm-rules/askuserquestion-rules.md"

# 不收單獨的「這個」「以上」：常見合法用法，誤判率高
DEMONSTRATIVES = (
    "上述", "前述", "如上", "上文", "上面", "剛才",
    "這個方案", "這個選項", "這些方案", "這些選項",
)


def find_form_issues(questions: list) -> List[str]:
    """回傳 '<欄位路徑>：<缺漏類別>' 清單；非預期結構的項目略過。"""
    issues: List[str] = []
    for qi, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        text = q.get("question")
        if isinstance(text, str):
            for word in DEMONSTRATIVES:
                if word in text:
                    issues.append(
                        f"questions[{qi}].question：以指示詞「{word}」代替具體名稱"
                    )
                    break
        options = q.get("options")
        if not isinstance(options, list):
            continue
        for oi, opt in enumerate(options):
            if not isinstance(opt, dict):
                continue
            path = f"questions[{qi}].options[{oi}].description"
            desc = opt.get("description")
            label = opt.get("label")
            if desc is None or (isinstance(desc, str) and not desc.strip()):
                issues.append(f"{path}：說明空白")
            elif isinstance(desc, str) and isinstance(label, str) \
                    and desc.strip() == label.strip():
                issues.append(f"{path}：說明與 label 相同")
    return issues


def main() -> int:
    logger = setup_hook_logging(HOOK_NAME)
    try:
        input_data = read_json_from_stdin(logger)
    except (json.JSONDecodeError, EOFError):
        logger.warning("無法解析 stdin JSON，放行")
        return 0
    if not input_data or input_data.get("tool_name") != "AskUserQuestion":
        return 0

    raw_input = input_data.get("tool_input") or "{}"
    if isinstance(raw_input, str):
        try:
            tool_input = json.loads(raw_input)
        except json.JSONDecodeError:
            logger.warning("tool_input JSON 解析失敗，放行")
            return 0
    else:
        tool_input = raw_input

    questions = tool_input.get("questions") if isinstance(tool_input, dict) else None
    if not isinstance(questions, list) or not questions:
        logger.warning("tool_input 結構非預期（無 questions 清單），放行")
        return 0

    issues = find_form_issues(questions)
    if not issues:
        logger.info("通過：AUQ 選項說明形式無缺漏")
        return 0

    message = (
        f"[AUQ 選項說明形式檢查] 偵測到 {len(issues)} 處形式缺漏（僅提示，未阻擋）：\n"
        + "\n".join(f"  - {i}" for i in issues)
        + f"\n請對照 {RULES_PATH}〈選項說明最低結構〉；若有必要，修正後重送。"
    )
    emit_hook_output("PreToolUse", additional_context=message)
    logger.info("提示：%d 處缺漏：%s", len(issues), issues)
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, HOOK_NAME))
