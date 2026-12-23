"""測試 ticket track dispatch-validate 命令（0.18.0-W17-003）。

涵蓋合理性檢查規則 + exit code 對應（3.10.0-W1-592.4 調整級別後）：
- 規則 1（欄位非空）→ 違反時資訊，exit 0
- 規則 2（內容長度 >= 50）→ 違反時資訊，exit 0；章節不存在時通過
- 規則 4a（acceptance >= 3 項）→ 違反時資訊，exit 0
- 規則 4b（未填樣板）→ 違反時 exit 2
- 規則 5（UC 對齊）→ 違反時 exit 1
- ticket 不存在 / IO 錯誤 → exit 2
規則 3（where.files 存在）已移除，由 dispatch-readiness 檢查 5 負責。
"""

from __future__ import annotations

import argparse
import io
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

import pytest

from ticket_system.commands.track_dispatch_validate import (
    check_acceptance_count,
    check_content_length,
    check_section_present,
    execute_dispatch_validate,
)


# ---------------------------------------------------------------------------
# 純函式單元測試（不需 ticket fixture）
# ---------------------------------------------------------------------------


class TestRule1SectionPresent:
    def test_missing_section_fails(self):
        ok, _msg = check_section_present("# Title\n\n## Other\n\ncontent")
        assert ok is False

    def test_empty_section_fails(self):
        body = "## Context Bundle\n\n   \n\n## Next\n"
        ok, _ = check_section_present(body)
        assert ok is False

    def test_non_empty_section_passes(self):
        body = "## Context Bundle\n\n背景說明。\n\n## Next\n"
        ok, _ = check_section_present(body)
        assert ok is True


class TestSectionMatchCacheReuse:
    """W17-212 AC: 規則 1+2 共用 find_section 結果（cache 不重複解析）。"""

    def test_passing_precomputed_match_avoids_reparse(self):
        from ticket_system.lib.section_locator import find_section

        body = "## Context Bundle\n\n" + ("x" * 60) + "\n\n## Next\n"
        cached = find_section(body, "Context Bundle")
        # 傳入 cached match，函式應產出與重新解析一致的結果
        ok1, _ = check_section_present(body, match=cached)
        ok2, _ = check_content_length(body, match=cached)
        assert ok1 is True
        assert ok2 is True


class TestRule2ContentLength:
    def test_short_content_fails(self):
        body = "## Context Bundle\n\n短\n\n## Next\n"
        ok, _ = check_content_length(body)
        assert ok is False

    def test_long_content_passes(self):
        body = "## Context Bundle\n\n" + ("x" * 60) + "\n\n## Next\n"
        ok, _ = check_content_length(body)
        assert ok is True

    def test_missing_section_passes_without_duplicating_rule_1(self):
        ok, _ = check_content_length("no section here")
        assert ok is True


class TestRule4AcceptanceCount:
    def test_fewer_than_three_fails(self):
        ok, _ = check_acceptance_count(["a", "b"])
        assert ok is False

    def test_exactly_three_passes(self):
        ok, _ = check_acceptance_count(["a", "b", "c"])
        assert ok is True

    def test_none_treated_as_zero(self):
        ok, _ = check_acceptance_count(None)
        assert ok is False


# ---------------------------------------------------------------------------
# CLI 入口整合測試（mock load_ticket / get_project_root）
# ---------------------------------------------------------------------------


def _args(ticket_id: str = "0.18.0-W17-003") -> argparse.Namespace:
    return argparse.Namespace(
        operation="dispatch-validate",
        ticket_id=ticket_id,
        version=None,
    )


def _run(ticket_dict, *, project_root: Path | None = None) -> tuple[int, str, str]:
    pr = project_root or Path("/tmp")
    out, err = io.StringIO(), io.StringIO()
    with patch(
        "ticket_system.lib.dispatch_common.load_ticket",
        return_value=ticket_dict,
    ), patch(
        "ticket_system.commands.track_dispatch_validate.get_project_root",
        return_value=pr,
    ), redirect_stdout(out), redirect_stderr(err):
        rc = execute_dispatch_validate(_args(), "0.18.0")
    return rc, out.getvalue(), err.getvalue()


class TestExecuteDispatchValidate:
    def test_ticket_not_found_returns_2(self):
        rc, _out, err = _run(None)
        assert rc == 2
        assert "不存在" in err

    def test_yaml_error_returns_2(self):
        rc, _out, err = _run({"_yaml_error": "bad yaml"})
        assert rc == 2
        assert "YAML" in err

    def test_missing_context_bundle_returns_0(self):
        ticket = {
            "_body": "## Problem Analysis\n\n內容\n",
            "acceptance": ["a", "b", "c"],
            "where": {"files": []},
        }
        rc, out, _err = _run(ticket)
        assert rc == 0
        assert any(ln.startswith("  [INFO] 規則 1 ") for ln in out.splitlines())

    def test_all_rules_pass_returns_0(self, tmp_path):
        (tmp_path / "src.py").write_text("x")
        ticket = {
            "_body": "## Context Bundle\n\n" + ("a" * 100) + "\n\n## Next\n",
            "acceptance": ["a", "b", "c", "d"],
            "where": {"files": ["src.py"]},
        }
        rc, out, _err = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert "全部規則通過" in out

    def test_short_content_returns_0(self, tmp_path):
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n\n## Next\n",
            "acceptance": ["a", "b", "c"],
            "where": {"files": []},
        }
        rc, out, _err = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert any(ln.startswith("  [INFO] 規則 2 ") for ln in out.splitlines())

    def test_missing_file_returns_0_without_rule_3(self, tmp_path):
        ticket = {
            "_body": "## Context Bundle\n\n" + ("a" * 100) + "\n",
            "acceptance": ["a", "b", "c"],
            "where": {"files": ["missing.py"]},
        }
        rc, out, _err = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert "規則 3" not in out

    def test_empty_where_files_emits_info_hint(self, tmp_path):
        """W17-212 AC: where.files 為空時 stdout 應含 [INFO] 提示。"""
        ticket = {
            "_body": "## Context Bundle\n\n" + ("a" * 100) + "\n",
            "acceptance": ["a", "b", "c"],
            "where": {"files": []},
        }
        rc, out, _err = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert "[INFO] where.files 為空" in out

    def test_non_empty_where_files_no_info_hint(self, tmp_path):
        """W17-212 AC: where.files 非空時不應印 [INFO] 提示。"""
        (tmp_path / "src.py").write_text("x")
        ticket = {
            "_body": "## Context Bundle\n\n" + ("a" * 100) + "\n",
            "acceptance": ["a", "b", "c"],
            "where": {"files": ["src.py"]},
        }
        rc, out, _err = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert "[INFO] where.files 為空" not in out

    def test_few_acceptance_returns_0(self, tmp_path):
        ticket = {
            "_body": "## Context Bundle\n\n" + ("a" * 100) + "\n",
            "acceptance": ["only-one"],
            "where": {"files": []},
        }
        rc, out, _err = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert any(ln.startswith("  [INFO] 規則 4a ") for ln in out.splitlines())


# ---------------------------------------------------------------------------
# 3.10.0-W1-592.4：規則 1、2、4a 改為資訊，規則 3 移除
# ---------------------------------------------------------------------------

_GOOD_BODY = "## Context Bundle\n\n" + ("a" * 100) + "\n\n## Next\n"
_NO_CB_BODY = "## Problem Analysis\n\n內容\n"
_PLACEHOLDER_ACCEPTANCE = ["[ ] {feature_name} 完成", "[ ] b", "[ ] c"]


def _lines(out: str) -> list[str]:
    return out.splitlines()


def _ticket(**override) -> dict:
    base = {
        "_body": _GOOD_BODY,
        "acceptance": ["a", "b", "c"],
        "where": {"files": []},
    }
    base.update(override)
    return base


class TestLevelsAfterRelaxation:
    def test_missing_context_bundle_is_info_exit_0(self, tmp_path):
        rc, out, _ = _run(_ticket(_body=_NO_CB_BODY), project_root=tmp_path)
        assert rc == 0
        assert (
            "  [INFO] 規則 1 欄位非空: Context Bundle section 不存在（規則 1 違反）"
            in _lines(out)
        )
        assert _lines(out)[-1] == "[PASS] 全部規則通過"

    def test_short_context_bundle_is_info_exit_0(self, tmp_path):
        body = "## Context Bundle\n\n短內容\n\n## Next\n"
        rc, out, _ = _run(_ticket(_body=body), project_root=tmp_path)
        assert rc == 0
        rule2 = [ln for ln in _lines(out) if ln.startswith("  [INFO] 規則 2 ")]
        assert len(rule2) == 1

    def test_missing_section_does_not_report_rule_2(self, tmp_path):
        _rc, out, _ = _run(_ticket(_body=_NO_CB_BODY), project_root=tmp_path)
        rule2 = [ln for ln in _lines(out) if ln.startswith("  [PASS] 規則 2 ")]
        assert len(rule2) == 1

    def test_two_acceptance_is_info_exit_0(self, tmp_path):
        rc, out, _ = _run(_ticket(acceptance=["a", "b"]), project_root=tmp_path)
        assert rc == 0
        rule4a = [ln for ln in _lines(out) if ln.startswith("  [INFO] 規則 4a ")]
        assert len(rule4a) == 1

    def test_nonexistent_where_files_exit_0_without_rule_3(self, tmp_path):
        ticket = _ticket(where={"files": ["missing.py"]})
        rc, out, _ = _run(ticket, project_root=tmp_path)
        assert rc == 0
        assert "規則 3" not in out

    def test_placeholder_acceptance_exit_2_and_control_exit_0(self, tmp_path):
        rc_bad, out_bad, _ = _run(
            _ticket(acceptance=_PLACEHOLDER_ACCEPTANCE), project_root=tmp_path
        )
        assert rc_bad == 2
        assert _lines(out_bad)[-1] == "[FAIL] 規則 4b 違反，視為硬性失敗"
        rc_ok, _out, _ = _run(_ticket(), project_root=tmp_path)
        assert rc_ok == 0

    def test_missing_bundle_and_placeholder_summary_lists_only_4b(self, tmp_path):
        ticket = _ticket(_body=_NO_CB_BODY, acceptance=_PLACEHOLDER_ACCEPTANCE)
        rc, out, _ = _run(ticket, project_root=tmp_path)
        assert rc == 2
        assert _lines(out)[-1] == "[FAIL] 規則 4b 違反，視為硬性失敗"

    def test_uc_misalignment_still_exit_1(self, tmp_path):
        with patch(
            "ticket_system.commands.track_dispatch_validate."
            "check_acceptance_uc_alignment",
            return_value=(False, "UC-1=DRIFT"),
        ):
            rc, out, _ = _run(_ticket(), project_root=tmp_path)
        assert rc == 1
        assert _lines(out)[-1] == "[WARN] 軟性警告：規則 5 違反，建議修正後派發"
        assert sum(ln.startswith("  [WARN] 規則 5 ") for ln in _lines(out)) == 1

    def _mixed_ticket(self, acceptance):
        body = "## Context Bundle\n\n短內容\n\n## Next\n"
        return _ticket(_body=body, acceptance=acceptance)

    def test_info_plus_uc_warn_summary_lists_only_rule_5(self, tmp_path):
        with patch(
            "ticket_system.commands.track_dispatch_validate."
            "check_acceptance_uc_alignment",
            return_value=(False, "UC-1=DRIFT"),
        ):
            rc, out, _ = _run(self._mixed_ticket(["a", "b"]), project_root=tmp_path)
        assert rc == 1
        assert _lines(out)[-1] == "[WARN] 軟性警告：規則 5 違反，建議修正後派發"

    def test_info_plus_uc_warn_plus_placeholder_summary_lists_only_4b(self, tmp_path):
        with patch(
            "ticket_system.commands.track_dispatch_validate."
            "check_acceptance_uc_alignment",
            return_value=(False, "UC-1=DRIFT"),
        ):
            rc, out, _ = _run(
                self._mixed_ticket(["{feature_name} 完成", "b"]),
                project_root=tmp_path,
            )
        assert rc == 2
        assert _lines(out)[-1] == "[FAIL] 規則 4b 違反，視為硬性失敗"

    def test_rule_2_threshold_boundary(self):
        def body(n):
            return "## Context Bundle\n\n" + "x" * n + "\n\n## Next\n"

        assert check_content_length(body(49))[0] is False
        assert check_content_length(body(50))[0] is True

    def test_rule_2_length_counts_stripped_content(self):
        padded_49 = "## Context Bundle\n\n   " + "x" * 49 + "   \n\n## Next\n"
        padded_50 = "## Context Bundle\n\n   " + "x" * 50 + "   \n\n## Next\n"
        assert check_content_length(padded_49)[0] is False
        assert check_content_length(padded_50)[0] is True

    def test_empty_where_files_hint_does_not_mention_rule_3(self, tmp_path):
        _rc, out, _ = _run(_ticket(), project_root=tmp_path)
        expected = (
            "  [INFO] where.files 為空。若本 ticket 應修改檔案，"
            "請確認 frontmatter where.files 已正確填寫（DOC 類 ticket 可忽略）"
        )
        assert expected in _lines(out)

    def test_collect_validate_items_returns_5_without_rule_3(self, tmp_path):
        from ticket_system.commands.track_dispatch_validate import (
            collect_validate_items,
        )

        with patch("subprocess.run", side_effect=OSError("no doc")):
            items = collect_validate_items(_ticket(), _GOOD_BODY, tmp_path, "X-1")
        ids = [i.id for i in items]
        assert len(ids) == 5
        assert "validate.where-files-exist" not in ids
