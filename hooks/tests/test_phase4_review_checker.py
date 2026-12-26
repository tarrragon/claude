"""Phase 4 Review Evidence Checker 測試（W1-080.1）。"""

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from acceptance_checkers.phase4_review_checker import check_phase4_review_evidence


def _logger():
    return logging.getLogger("test_phase4_review_checker")


def _make_content(ticket_type="IMP", solution_body=""):
    fm = f"---\ntype: {ticket_type}\n---\n"
    if solution_body:
        return f"{fm}\n## Solution\n{solution_body}\n\n## Test Results\n"
    return f"{fm}\n## Test Results\n"


class TestPhase4ReviewChecker:
    def test_imp_with_parallel_evaluation_passes(self):
        content = _make_content(solution_body="### 並行評估報告\n結論：通過")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None

    def test_imp_with_phase4_keyword_passes(self):
        content = _make_content(solution_body="Phase 4 重構評估完成")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None

    def test_imp_with_code_review_passes(self):
        content = _make_content(solution_body="code review 完成，Layer 2 by basil")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None

    def test_imp_with_multi_view_passes(self):
        content = _make_content(solution_body="5 視角多視角審查完成")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None

    def test_imp_without_evidence_warns(self):
        content = _make_content(solution_body="實作完成，測試通過")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is not None
        assert "Phase 4 審查" in result
        assert "阻擋" in result
        assert "不阻擋" not in result

    def test_imp_empty_solution_warns(self):
        content = _make_content(solution_body="")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None  # No Solution section = skip

    def test_imp_no_solution_section_skips(self):
        content = "---\ntype: IMP\n---\n\n## Test Results\n"
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None

    def test_ana_type_skips(self):
        content = _make_content(ticket_type="ANA", solution_body="無審查")
        result = check_phase4_review_evidence(content, "ANA", _logger())
        assert result is None

    def test_doc_type_skips(self):
        content = _make_content(ticket_type="DOC", solution_body="無審查")
        result = check_phase4_review_evidence(content, "DOC", _logger())
        assert result is None

    def test_case_insensitive_keyword(self):
        content = _make_content(solution_body="parallel-evaluation 完成")
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None

    def test_self_check_with_layer2_passes(self):
        content = _make_content(
            solution_body="### 自檢結果\nLayer 2 審查完成"
        )
        result = check_phase4_review_evidence(content, "IMP", _logger())
        assert result is None


class TestPhase4ReviewExemption:
    """豁免行：Phase 4 審查豁免：<類別>：<理由>；理由空白不豁免。"""

    def _check(self, solution_body):
        return check_phase4_review_evidence(
            _make_content(solution_body=solution_body), "IMP", _logger()
        )

    def test_exempt_docs_or_config_passes(self):
        assert self._check("Phase 4 審查豁免：純文件或設定：僅改 yaml 註解") is None

    def test_exempt_single_line_fix_passes(self):
        assert self._check("- Phase 4 審查豁免：單行修正且無邏輯分支：常數改值") is None

    def test_exempt_reviewed_in_parent_passes(self):
        body = "Phase 4 審查豁免：審查已於父票或同批審查票完成：3.9.0-W1-464.2 已多視角審查"
        assert self._check(body) is None

    def test_exempt_blank_reason_still_blocks(self):
        assert self._check("Phase 4 審查豁免：純文件或設定：") is not None
        assert self._check("Phase 4 審查豁免：純文件或設定：   ") is not None

    def test_exempt_category_only_still_blocks(self):
        assert self._check("Phase 4 審查豁免：單行修正且無邏輯分支") is not None

    def test_exempt_reviewed_without_ticket_id_still_blocks(self):
        body = "Phase 4 審查豁免：審查已於父票或同批審查票完成：之前審過了"
        assert self._check(body) is not None

    def test_exempt_unknown_category_still_blocks(self):
        assert self._check("Phase 4 審查豁免：時間緊迫：先上線") is not None


_EXECUTOR = "thyme-python-developer"
_PM = "rosemary-project-manager"
_SELF_ONLY = "審查者只有執行者本人"
_MISSING = "未列出審查者，請補一行 審查者：<名稱>"


def _identity(solution_body, ticket_type="IMP", who=None):
    """延遲匯入：函式不存在時只讓本組轉紅，不影響既有測試收集。"""
    from acceptance_checkers.phase4_review_checker import check_reviewer_identity

    if who is None:
        who = {"current": _EXECUTOR, "history": {"2026-01-01T00:00:00": _PM}}
    return check_reviewer_identity(
        _make_content(ticket_type, solution_body),
        {"type": ticket_type, "who": who},
        _logger(),
    )


class TestReviewerIdentity:
    @pytest.mark.parametrize(
        "line",
        [
            f"審查者：{_EXECUTOR}",
            f"審查者: {_EXECUTOR}（自審）",
            f"- 審查者：{_EXECUTOR} (自審，未另派)",
            f"* Phase 4 審查者：{_EXECUTOR}。另見紀錄",
            f"1. 審查者：{_EXECUTOR}；linux 未參與",
            f"審查者：{_EXECUTOR}、{_EXECUTOR}（補審）",
            f"審查者：{_EXECUTOR}（自審。一次）",
            f"審查者：{_EXECUTOR}（自審（二次））",
            f"審查者：{_EXECUTOR}（自審",
        ],
    )
    def test_executor_only_warns(self, line):
        assert _identity(f"Phase 4 評估完成\n{line}") == _SELF_ONLY

    def test_history_executor_counts_as_executor(self):
        who = {"current": _PM, "history": {"t1": _EXECUTOR}}
        assert _identity(f"審查者：{_EXECUTOR}", who=who) == _SELF_ONLY

    @pytest.mark.parametrize(
        "body",
        [
            "Phase 4 審查（linux，唯讀）：通過",
            "執行者自審，未另派審查者",
            "審查者：",
            "審查者：、，,",
            "審查者：（自審）",
        ],
    )
    def test_no_reviewer_line_prompts(self, body):
        assert _identity(body) == _MISSING

    def test_no_solution_section_prompts(self):
        assert _identity("") == _MISSING

    @pytest.mark.parametrize(
        "line",
        [
            "審查者：linux",
            f"審查者：linux（設計）、{_EXECUTOR}",
            f"審查者：{_EXECUTOR}, linux",
            f"審查者：{_EXECUTOR}，linux",
            f"審查者：{_EXECUTOR}\n審查者：linux",
            f"審查者：{_PM}",
        ],
    )
    def test_other_reviewer_silent(self, line):
        assert _identity(line) is None

    def test_empty_history(self):
        who = {"current": _EXECUTOR, "history": {}}
        assert _identity(f"審查者：{_EXECUTOR}", who=who) == _SELF_ONLY
        assert _identity("審查者：linux", who=who) is None

    def test_valid_exemption_silent(self):
        body = f"Phase 4 審查豁免：純文件或設定：僅改註解\n審查者：{_EXECUTOR}"
        assert _identity(body) is None

    def test_blank_exemption_not_silent(self):
        assert _identity("Phase 4 審查豁免：純文件或設定：") == _MISSING

    @pytest.mark.parametrize("ticket_type", ["DOC", "ANA"])
    def test_non_imp_silent(self, ticket_type):
        assert _identity(f"審查者：{_EXECUTOR}", ticket_type=ticket_type) is None
