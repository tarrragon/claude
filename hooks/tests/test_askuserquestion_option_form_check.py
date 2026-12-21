#!/usr/bin/env python3
"""AskUserQuestion Option Form Check Hook 測試（3.9.2-W1-514）。

E2：三類缺漏各一個輸入斷言提示含欄位路徑；E1：完整 payload 不觸發且輸出與缺漏不同。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

HOOK_PATH = Path(__file__).parent.parent / "askuserquestion-option-form-check-hook.py"


def _run(payload, raw=None):
    env = dict(os.environ, HOOK_TEST_ISOLATION="1")
    proc = subprocess.run(
        [sys.executable, str(HOOK_PATH)],
        input=raw if raw is not None else json.dumps(payload),
        capture_output=True, text=True, timeout=20, env=env,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _auq(question, options, tool_input_as_str=False):
    ti = {"questions": [{"question": question, "header": "h", "options": options}]}
    return {
        "tool_name": "AskUserQuestion",
        "tool_input": json.dumps(ti) if tool_input_as_str else ti,
    }


GOOD_OPTS = [
    {"label": "方案甲", "description": "採用甲，結果是延遲降低，代價是需要改寫兩個模組"},
    {"label": "方案乙", "description": "維持現狀，結果是無風險，代價是問題延續"},
]
GOOD_Q = "hook 檢查要採用方案甲還是方案乙？"


def test_good_payload_no_hint():
    code, out, _ = _run(_auq(GOOD_Q, GOOD_OPTS))
    assert code == 0
    assert "askuserquestion-rules" not in out
    assert "additionalContext" not in out


def test_blank_description_hits_with_path():
    opts = [{"label": "甲", "description": "   "}, GOOD_OPTS[1]]
    code, out, _ = _run(_auq(GOOD_Q, opts))
    assert code == 0
    assert "questions[0].options[0].description" in out
    assert "askuserquestion-rules" in out


def test_description_equals_label_hits():
    opts = [GOOD_OPTS[0], {"label": "方案乙", "description": " 方案乙 "}]
    code, out, _ = _run(_auq(GOOD_Q, opts))
    assert code == 0
    assert "questions[0].options[1].description" in out
    assert "與 label 相同" in out


def test_demonstrative_question_hits():
    code, out, _ = _run(_auq("上述方案要採用哪一個？", GOOD_OPTS))
    assert code == 0
    assert "questions[0].question" in out
    assert "上述" in out


def test_good_differs_from_defective():
    _, good, _ = _run(_auq(GOOD_Q, GOOD_OPTS))
    _, bad, _ = _run(_auq("上述方案要採用哪一個？", GOOD_OPTS))
    assert good != bad and "questions[0].question" in bad


def test_common_words_not_flagged():
    code, out, _ = _run(_auq("這個問題以上都不是，要選哪個？", GOOD_OPTS))
    assert code == 0 and "additionalContext" not in out


def test_tool_input_string_form():
    code, out, _ = _run(_auq("上述方案？", GOOD_OPTS, tool_input_as_str=True))
    assert code == 0 and "questions[0].question" in out


def test_non_auq_passes():
    code, out, _ = _run({"tool_name": "Bash", "tool_input": {"command": "ls"}})
    assert code == 0 and "additionalContext" not in out


def test_bad_json_fail_open():
    code, out, _ = _run(None, raw="{not json")
    assert code == 0 and "additionalContext" not in out


def test_unexpected_structure_fail_open():
    code, out, _ = _run({"tool_name": "AskUserQuestion",
                         "tool_input": {"questions": [{"options": "oops"}, 5]}})
    assert code == 0
