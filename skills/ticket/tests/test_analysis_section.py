"""ticket_system.lib.analysis_section.pending_section 的單元測試（3.10.0-W1-048）。

判定自 analysis-before-edit-checkpoint-hook 搬入；形態 P 讀 Problem Analysis，
形態 T（IMP 且 acceptance 含測試字樣）讀 Test Results。
"""

import logging
from pathlib import Path

from ticket_system.lib.analysis_section import (
    GUIDANCE_P,
    GUIDANCE_T,
    SECTION_PROBLEM_ANALYSIS,
    SECTION_TEST_RESULTS,
    pending_section,
)

LOG = logging.getLogger("test-analysis-section")

PA_PLACEHOLDER = "### 問題根因\n\n（選填：問題如何發現？直接原因是什麼？）\n"
PA_FILLED = "### 問題根因\n\n讀票確認：寫入點在 foo.py 的 bar()。\n"
PA_CLI_ONLY = (
    "### 問題根因\n\n（選填：問題如何發現？直接原因是什麼？）\n\n"
    "### 派發日誌\n\n- 2026-11-13 派發 thyme-python-developer\n\n"
    "### Commit 規範\n\n- 提交訊息以票號開頭\n"
)
TR_PLACEHOLDER = "（必填：測試執行指令、通過數/失敗數或 commit SHA）\n"
TR_FILLED = "紅燈：pytest tests/test_foo.py -> 1 failed\n"


def _write(tmp_path: Path, pa: str, tr: str) -> Path:
    text = (
        "---\nid: 9.9.0-W1-001\ntype: IMP\n---\n\n# Execution Log\n\n"
        "## Problem Analysis\n\n%s\n---\n\n## Test Results\n\n%s\n---\n" % (pa, tr)
    )
    path = tmp_path / "9.9.0-W1-001.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_form_p_placeholder_returns_problem_analysis(tmp_path):
    path = _write(tmp_path, PA_PLACEHOLDER, TR_FILLED)
    fm = {"type": "IMP", "acceptance": ["[ ] 行為正確"]}
    assert pending_section(path, fm, LOG) == (SECTION_PROBLEM_ANALYSIS, GUIDANCE_P)


def test_form_t_placeholder_returns_test_results(tmp_path):
    path = _write(tmp_path, PA_FILLED, TR_PLACEHOLDER)
    fm = {"type": "IMP", "acceptance": ["[ ] E1：傳旗標與不傳旗標產物不同"]}
    assert pending_section(path, fm, LOG) == (SECTION_TEST_RESULTS, GUIDANCE_T)


def test_non_imp_returns_none(tmp_path):
    path = _write(tmp_path, PA_PLACEHOLDER, TR_PLACEHOLDER)
    assert pending_section(path, {"type": "ANA", "acceptance": []}, LOG) is None


def test_filled_section_returns_none(tmp_path):
    path = _write(tmp_path, PA_FILLED, TR_FILLED)
    fm = {"type": "IMP", "acceptance": ["[ ] 行為正確"]}
    assert pending_section(path, fm, LOG) is None


def test_cli_written_subsections_only_still_pending(tmp_path):
    path = _write(tmp_path, PA_CLI_ONLY, TR_FILLED)
    fm = {"type": "IMP", "acceptance": ["[ ] 行為正確"]}
    assert pending_section(path, fm, LOG) == (SECTION_PROBLEM_ANALYSIS, GUIDANCE_P)
