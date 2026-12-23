"""測試 ticket track dispatch-readiness 命令（0.18.0-W17-053 + 0.2.1-W3-249）。

涵蓋三項核心閾值 + 第四項一致性檢查 + 第五項路徑存在性檢查 + 第六項路徑
涵蓋性檢查 + exit code 矩陣：
- 閾值 1（功能職責數 / acceptance 近似）：≤4 pass / >4 warn（592.3 起不產生 fail）
- 閾值 2（修改檔案數，寫入集）：≤5 pass / >5 warn（592.3 起不產生 fail）
- 閾值 3（Context Bundle tokens 近似）：≤3000 pass / >3000 warn（592.3 起不產生 fail）
- 檢查 7（寫入宣告）：IMP 缺漏 fail、ANA 缺 ::write info；檢查 8（目錄級寫入宣告）fail
- 檢查 4（acceptance 測試類關鍵詞 vs where.files 測試路徑一致性）：
  無關鍵詞 pass / 命中但無測試路徑 warn（不含 fail）/ 命中且有測試路徑 pass
- 檢查 5（where.files 路徑存在性）：路徑全存在 pass / 曾受版控而現已不在 warn /
  從未存在 info（3.10.0-W1-592.2 起；原本依 acceptance 新建關鍵詞判定）
- 檢查 6（acceptance 提及路徑 vs where.files 涵蓋性）：未提及路徑 pass /
  提及且被涵蓋 pass / 提及且解析到既有受版控檔卻未涵蓋 warn（592.2 起不再 fail）
- ticket 不存在 / IO 錯誤 → exit 2
- 任一 fail（檢查 7 的 IMP 分支、檢查 8）→ exit 2；任一 warn 無 fail → exit 1；全 pass → exit 0
"""

from __future__ import annotations

import argparse
import io
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from typing import Optional
from unittest.mock import patch

from ticket_system.commands.track_dispatch_readiness import (
    check_acceptance_path_coverage,
    check_acceptance_writeset_consistency,
    check_context_bundle_tokens,
    check_file_count,
    check_responsibility_count,
    check_where_paths_existence,
    execute_dispatch_readiness,
)


# ---------------------------------------------------------------------------
# 純函式單元測試
# ---------------------------------------------------------------------------


class TestResponsibilityCount:
    def test_two_or_fewer_pass(self):
        status, n, _ = check_responsibility_count(["a", "b"])
        assert status == "pass"
        assert n == 2

    def test_three_to_four_pass(self):
        # 592.3：軟上限 2 → 4，3、4 條由 warn 改 pass
        status, _, _ = check_responsibility_count(["a", "b", "c"])
        assert status == "pass"
        status2, _, _ = check_responsibility_count(["a", "b", "c", "d"])
        assert status2 == "pass"

    def test_more_than_four_warn(self):
        # 592.3：大於 4 由 fail 改 warn
        status, n, _ = check_responsibility_count(["a", "b", "c", "d", "e"])
        assert status == "warn"
        assert n == 5

    def test_none_treated_as_zero(self):
        status, n, _ = check_responsibility_count(None)
        assert status == "pass"
        assert n == 0


class TestResponsibilityCountHookTemplate:
    """0.5.0-W1-387：閾值 1 計數前排除 hook 證據模板條目。"""

    # 取自 create 的模板常數（0.5.0-W1-394：佔位符改寫後硬編碼副本會漂移）
    from ticket_system.commands.create import _HOOK_ACCEPTANCE_TEMPLATES

    TEMPLATES = [t for _, t in _HOOK_ACCEPTANCE_TEMPLATES]

    def test_templates_excluded_from_count(self):
        """E2：4 項模板 + 3 項功能項 → 以 3 計並註明排除 4 項。
        592.3：3 項在新軟上限 4 內為 pass；若模板未排除會計 7 而 warn，故 pass 仍鑑別排除。"""
        acc = self.TEMPLATES + ["[ ] f1", "[ ] f2", "[ ] f3"]
        status, n, msg = check_responsibility_count(acc)
        assert n == 3
        assert status == "pass"
        assert "排除" in msg and "4" in msg

    def test_filled_template_still_excluded(self):
        acc = ["[x] 當次執行環境下的觸發驗證結果：已確認", "[ ] f1"]
        _, n, _ = check_responsibility_count(acc)
        assert n == 1

    def test_functional_over_max_still_warns(self):
        """E2：扣除模板後功能項仍 > 4 照樣 warn（592.3：原 fail 改 warn）。"""
        acc = self.TEMPLATES + [f"[ ] f{i}" for i in range(5)]
        status, n, _ = check_responsibility_count(acc)
        assert n == 5
        assert status == "warn"

    def test_no_template_count_unchanged(self):
        """E1：無模板條目計數不變，訊息不含排除字樣（592.3：3 項改 pass）。"""
        status, n, msg = check_responsibility_count(["[ ] a", "[ ] b", "[ ] c"])
        assert (status, n) == ("pass", 3)
        assert "排除" not in msg

    def test_template_load_failure_counts_all(self):
        """模板清單載入失敗 → 保守退回全數計入。"""
        acc = self.TEMPLATES + ["[ ] f1"]
        with patch(
            "ticket_system.commands.track_dispatch_readiness._load_hook_template_prefixes",
            side_effect=RuntimeError("boom"),
        ):
            status, n, _ = check_responsibility_count(acc)
        assert n == 5
        assert status == "warn"  # 592.3：原 fail 改 warn（全數計入 5 > 4；若有排除則 n=1 為 pass）


class TestFileCount:
    def test_five_or_fewer_pass(self):
        status, _, _ = check_file_count(["a", "b", "c", "d", "e"])
        assert status == "pass"

    def test_six_to_ten_warn(self):
        status, _, _ = check_file_count([f"f{i}" for i in range(6)])
        assert status == "warn"
        status2, _, _ = check_file_count([f"f{i}" for i in range(10)])
        assert status2 == "warn"

    def test_more_than_ten_warn(self):
        # 592.3：原 fail 改 warn
        status, n, _ = check_file_count([f"f{i}" for i in range(11)])
        assert status == "warn"
        assert n == 11

    def test_empty_pass(self):
        status, n, _ = check_file_count([])
        assert status == "pass"
        assert n == 0

    def test_filters_empty_strings(self):
        status, n, _ = check_file_count(["a", "", "b"])
        assert status == "pass"
        assert n == 2


class TestContextBundleTokens:
    def test_missing_section_pass(self):
        status, est, _ = check_context_bundle_tokens("no section")
        assert status == "pass"
        assert est == 0

    def test_small_pass(self):
        body = "## Context Bundle\n\n" + ("x" * 200) + "\n\n## Next\n"
        status, est, _ = check_context_bundle_tokens(body)
        assert status == "pass"
        assert est < 3000

    def test_above_soft_warn(self):
        # > 3000 tokens ≈ > 12000 chars
        body = "## Context Bundle\n\n" + ("x" * 13000) + "\n\n## Next\n"
        status, est, _ = check_context_bundle_tokens(body)
        assert status == "warn"
        assert est > 3000 and est <= 5000

    def test_above_hard_warn(self):
        # > 5000 tokens ≈ > 20000 chars；592.3：原 fail 改 warn，訊息保留 5000 門檻數字
        body = "## Context Bundle\n\n" + ("x" * 25000) + "\n\n## Next\n"
        status, est, msg = check_context_bundle_tokens(body)
        assert status == "warn"
        assert est > 5000
        assert "5000" in msg


class TestAcceptanceWritesetConsistency:
    """0.2.1-W3-249：acceptance 測試類關鍵詞 vs where.files 測試路徑一致性。"""

    def test_no_test_keyword_pass(self):
        status, items, _ = check_acceptance_writeset_consistency(
            ["兩個實測反例皆不再繞過", "引號配對不再因跳脫序列而錯位"],
            ["a.md"],  # 592.2：寫入集含程式檔即 warn，改用文件檔以鎖定「無關鍵詞」
        )
        assert status == "pass"
        assert items == []

    def test_keyword_with_test_path_pass(self):
        status, items, _ = check_acceptance_writeset_consistency(
            ["新增測試涵蓋識別成功與不誤觸發兩側"],
            [".claude/hooks/post-test-hook.py", ".claude/hooks/tests/test_post_test_hook.py"],
        )
        assert status == "pass"
        assert items == []

    def test_empty_acceptance_pass(self):
        status, items, _ = check_acceptance_writeset_consistency(None, [])
        assert status == "pass"
        assert items == []

    def test_regression_w3_234_shim_regression_no_test_path_warns(self):
        """0.2.1-W3-234 實例：acceptance 含「回歸驗證」但 where.files 僅
        `check.py`，無測試路徑——測試缺口後續另需補票（0.2.1-W3-248）。"""
        acceptance = [
            "_check_single_package() 引用 package_manager.SHIM_CLIS，check.py 內無獨立 shim 清單",
            "三個 shim CLI（ticket / doc / worktree）在 check 輸出中不再標記 OUTDATED 或 MISSING",
            "check 輸出不再對 shim CLI 建議 uv tool install --force --reinstall",
            "非 shim 套件的既有判定行為不變（回歸驗證）",
        ]
        where_files = [
            ".claude/skills/project-init/project_init/commands/check.py",
        ]
        status, items, msg = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "warn"
        # 592.2：details 先列命中的程式檔，再列命中的 acceptance 條目
        assert len(items) == 2
        assert items[0].endswith("check.py")
        assert "回歸驗證" in items[1]
        assert "false positive" in msg

    def test_regression_w3_233_two_scenarios_coverage_no_test_path_warns(self):
        """0.2.1-W3-233 實例：acceptance 明文要求「兩情形皆有測試覆蓋」但
        寫入集僅含 hook + lib 兩檔，無測試路徑——執行者後來自行納入測試檔
        （test_parallel_suggestion_hook.py）並透明記錄，本檢查應能命中此矛盾。"""
        acceptance = [
            "extract_ticket_info 回傳含 wave 欄位，既有呼叫端不受影響",
            "訊息輸出含真實 pending 數，且與 ticket track list --wave N --status pending 結果一致（實測記錄兩者輸出）",
            "pending 為零與非零兩情形皆有測試覆蓋",
            "hooks 全量測試套件通過，無新增失敗",
        ]
        where_files = [
            ".claude/hooks/parallel-suggestion-hook.py",
            ".claude/lib/ask_user_question_reminders.py",
        ]
        status, items, msg = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "warn"
        # 592.2：details 先列 2 個程式檔，再列「測試覆蓋」與「全量測試套件」兩條關鍵詞條目
        assert len(items) == 4
        assert items[:2] == where_files
        assert any("測試覆蓋" in item for item in items[2:])
        assert any("全量測試套件" in item for item in items[2:])
        assert "false positive" in msg

    def test_regression_w3_233_resolved_once_test_path_added(self):
        """同一實例：若寫入集事後補上測試路徑（W3-249 修復後的正確派發方式），
        檢查應轉為 pass，證明本檢查可用來驗證矛盾已解除。"""
        acceptance = ["pending 為零與非零兩情形皆有測試覆蓋"]
        where_files = [
            ".claude/hooks/parallel-suggestion-hook.py",
            ".claude/hooks/tests/test_parallel_suggestion_hook.py",
        ]
        status, items, _ = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "pass"
        assert items == []

    def test_glob_mention_covered_by_full_path_pass(self):
        """0.2.1-W3-1147：acceptance 提及 glob 形式路徑（星號斷開字面 token，
        第六項檢查的字元類無法涵蓋），where.files 內有檔案可被該樣式 fnmatch
        涵蓋 → pass（以真實票面案例的路徑措辭為輸入，非人造字串）。"""
        acceptance = ["lib/l10n/generated/app_localizations*.dart 三份生成檔皆需同步更新版號"]
        where_files = [
            "lib/l10n/generated/app_localizations.dart",
            "lib/l10n/generated/app_localizations_en.dart",
            "lib/l10n/generated/app_localizations_zh.dart",
            "test/l10n_test.dart",  # 592.2：寫入集含程式檔須有測試路徑，才只鎖 glob 訊號
        ]
        status, items, _ = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "pass"
        assert items == []

    def test_glob_mention_uncovered_warns(self):
        """反例：where.files 內無檔案可被該 glob 樣式涵蓋 → warn，且矛盾條目
        列出、訊息點名文件 ID 形態不在本檢查範圍。"""
        acceptance = ["lib/l10n/generated/app_localizations*.dart 三份生成檔皆需同步更新版號"]
        where_files = ["lib/l10n/generated/other_widget.dart", "test/other_widget_test.dart"]
        status, items, msg = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "warn"
        assert len(items) == 1
        assert "app_localizations*.dart" in items[0]
        assert "glob 路徑提及" in msg
        assert "SPEC-002" in msg and "PROP-003" in msg

    def test_glob_mention_bare_filename_covered_by_full_path_pass(self):
        """0.2.1-W3-1147 AC1：acceptance 寫裸檔名 glob、where.files 寫完整
        路徑，兩側正規化至同一粒度後不得產生 false positive。"""
        acceptance = ["app_localizations*.dart 三份生成檔皆需同步更新版號"]
        where_files = ["lib/l10n/generated/app_localizations_en.dart", "test/l10n_test.dart"]
        status, items, _ = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "pass"
        assert items == []

    def test_glob_mention_and_keyword_both_matched_combined_in_message(self):
        """關鍵詞與 glob 兩種訊號同時命中時，兩者矛盾條目皆列出且訊息分別
        計數，不互相覆蓋。"""
        acceptance = [
            "新增測試涵蓋 app_localizations*.dart 的產出範圍",
        ]
        where_files = ["lib/l10n/generated/other_widget.dart"]  # 無測試路徑，glob 未涵蓋
        status, items, msg = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "warn"
        # 592.2：details 先列程式檔；同一條 acceptance 文字兩訊號命中同一項不重複列
        assert items == ["lib/l10n/generated/other_widget.dart", acceptance[0]]
        assert "測試類關鍵詞" in msg and "glob 路徑提及" in msg

    def test_literal_uncovered_path_not_flagged_by_check4(self):
        """分工邊界：不含 `*` 的字面路徑提及一律歸第六項檢查（fail），本檢查
        （檢查 4）刻意不重複判定，避免同一 acceptance 條目被兩項檢查以不同
        severity 判定（見模組 docstring「與第六項檢查的分工」）。"""
        acceptance = ["核對 lib/l10n/generated/app_localizations.dart 內容是否正確"]
        # 未涵蓋，但屬檢查 6 範圍；592.2：補測試路徑，使本測試只鎖「檢查 4 不判字面路徑」
        where_files = ["lib/l10n/generated/other_widget.dart", "test/other_widget_test.dart"]
        status, items, _ = check_acceptance_writeset_consistency(acceptance, where_files)
        assert status == "pass"
        assert items == []


class TestWherePathsExistence:
    """where.files 路徑存在性檢查（純函式，project_root 直接注入）。"""

    def test_all_exist_pass(self, tmp_path):
        (tmp_path / "a.py").write_text("", encoding="utf-8")
        status, missing, _ = check_where_paths_existence(["a.py"], ["實作"], tmp_path)
        assert status == "pass"
        assert missing == []

    def test_missing_without_creation_keyword_warns(self, tmp_path):
        # 592.2：warn 的條件由「acceptance 無新建關鍵詞」改為「曾受版控而現已不在」
        _make_repo(tmp_path, ["not-there.py"])
        (tmp_path / "not-there.py").unlink()
        status, details, msg = check_where_paths_existence(
            ["not-there.py"], ["修正既有邏輯"], tmp_path
        )
        assert status == "warn"
        assert any("not-there.py" in d for d in details)
        assert "啟發式" in msg

    def test_missing_with_creation_keyword_pass(self, tmp_path):
        # 592.2：從未存在的路徑一律為 info（視為新建），不再由 acceptance 關鍵詞決定
        _make_repo(tmp_path, ["other.py"])
        status, details, _ = check_where_paths_existence(
            ["not-there.py"], ["新增測試檔涵蓋此情境"], tmp_path
        )
        assert status == "info"
        assert details == ["not-there.py"]

    def test_empty_files_pass(self, tmp_path):
        status, missing, _ = check_where_paths_existence([], ["a"], tmp_path)
        assert status == "pass"
        assert missing == []


class TestAcceptancePathCoverage:
    """0.2.1-W3-1221：acceptance 提及的檔案路徑須落在 where.files 內，否則 fail。"""

    def test_no_path_mentioned_pass(self):
        status, uncovered, _ = check_acceptance_path_coverage(
            ["實作查重邏輯", "回歸驗證既有行為不變"], ["a.py"]
        )
        assert status == "pass"
        assert uncovered == []

    def test_mentioned_basename_covered_by_full_path_pass(self, tmp_path):
        _make_repo(tmp_path, [".claude/skills/framework-issue/SKILL.md"])
        status, uncovered, _ = check_acceptance_path_coverage(
            ["核對 SKILL.md 並直接修文件"],
            [".claude/skills/framework-issue/SKILL.md"],
            tmp_path,
        )
        assert status == "pass"
        assert uncovered == []

    def test_mentioned_basename_uncovered_warns(self, tmp_path):
        """0.2.1-W3-1217.3 實例：acceptance 要求核對 SKILL.md，但 where.files
        只列了另兩個檔案——此為本檢查應攔下的宣告不一致。592.2：判準改為
        解析到既有受版控檔才列出，status 由 fail 改 warn，details 列完整路徑。"""
        _make_repo(tmp_path, [".claude/skills/framework-issue/SKILL.md"])
        status, details, msg = check_acceptance_path_coverage(
            ["核對 SKILL.md 並直接修文件"],
            [
                ".claude/skills/framework-issue/scripts/section_comment.py",
                ".claude/skills/framework-issue/tests/test_section_comment.py",
            ],
            tmp_path,
        )
        assert status == "warn"
        assert details == ["SKILL.md -> .claude/skills/framework-issue/SKILL.md"]
        assert "where.files" in msg

    def test_mentioned_full_path_covered_pass(self, tmp_path):
        _make_repo(tmp_path, [".claude/skills/ticket/SKILL.md"])
        status, uncovered, _ = check_acceptance_path_coverage(
            ["確認 .claude/skills/ticket/SKILL.md 內容與實作一致"],
            [".claude/skills/ticket/SKILL.md"],
            tmp_path,
        )
        assert status == "pass"
        assert uncovered == []

    def test_mentioned_full_path_uncovered_warns(self, tmp_path):
        # 592.2：解析到既有受版控檔才列出，status 由 fail 改 warn
        _make_repo(tmp_path, [".claude/skills/ticket/SKILL.md"])
        status, details, _ = check_acceptance_path_coverage(
            ["確認 .claude/skills/ticket/SKILL.md 內容與實作一致"],
            [".claude/skills/ticket/ticket_system/commands/track_dispatch_readiness.py"],
            tmp_path,
        )
        assert status == "warn"
        assert details == [".claude/skills/ticket/SKILL.md -> .claude/skills/ticket/SKILL.md"]

    def test_phase_notation_not_treated_as_path(self):
        """「3a/3b」等 Phase 標號不具已知副檔名，不應誤判為路徑。"""
        from ticket_system.commands.track_dispatch_readiness import _extract_mentioned_paths

        assert _extract_mentioned_paths(["TDD Phase 3a/3b 皆需通過"]) == []
        status, uncovered, _ = check_acceptance_path_coverage(
            ["TDD Phase 3a/3b 皆需通過"], ["a.py"]
        )
        assert status == "pass"
        assert uncovered == []

    def test_ticket_id_not_treated_as_path(self):
        from ticket_system.commands.track_dispatch_readiness import _extract_mentioned_paths

        assert _extract_mentioned_paths(["承接 0.2.1-W3-1217.3 的驗收結論"]) == []
        status, uncovered, _ = check_acceptance_path_coverage(
            ["承接 0.2.1-W3-1217.3 的驗收結論"], ["a.py"]
        )
        assert status == "pass"
        assert uncovered == []

    def test_where_files_intent_marker_stripped_before_match(self, tmp_path):
        _make_repo(tmp_path, [".claude/skills/framework-issue/SKILL.md"])
        status, uncovered, _ = check_acceptance_path_coverage(
            ["核對 SKILL.md 並直接修文件"],
            [".claude/skills/framework-issue/SKILL.md::read"],
            tmp_path,
        )
        assert status == "pass"
        assert uncovered == []

    def test_empty_acceptance_pass(self):
        status, uncovered, _ = check_acceptance_path_coverage(None, [])
        assert status == "pass"
        assert uncovered == []


# ---------------------------------------------------------------------------
# CLI 整合測試（mock load_ticket + get_project_root）
# ---------------------------------------------------------------------------


def _args(ticket_id: str = "0.18.0-W17-053") -> argparse.Namespace:
    return argparse.Namespace(
        operation="dispatch-readiness",
        ticket_id=ticket_id,
        version=None,
    )


def _seed_where_files(root: Path, ticket_dict: dict) -> None:
    """在 root 下建立 ticket_dict['where']['files'] 列出的每個檔案。

    檢查 5 新增後，既有測試用的假路徑（a.py / f0.py 等）若不預先建立會被
    判定為不存在而觸發非預期的 warn，故整合測試統一以 tmp_path 作為
    project_root 並預先建檔，維持既有三項閾值 + 檢查 4 的測試意圖不變。
    """
    for token in (ticket_dict.get("where", {}) or {}).get("files", []) or []:
        path = token.split("::", 1)[0]
        if not path:
            continue
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", encoding="utf-8")


def _run(
    ticket_dict: Optional[dict], tmp_path: Path, *, seed: bool = True
) -> tuple[int, str, str]:
    if ticket_dict is not None and seed:
        _seed_where_files(tmp_path, ticket_dict)
    out, err = io.StringIO(), io.StringIO()
    with patch(
        "ticket_system.lib.dispatch_common.load_ticket",
        return_value=ticket_dict,
    ), patch(
        "ticket_system.commands.track_dispatch_readiness.get_project_root",
        return_value=tmp_path,
    ), redirect_stdout(out), redirect_stderr(err):
        rc = execute_dispatch_readiness(_args(), "0.18.0")
    return rc, out.getvalue(), err.getvalue()


class TestExecuteDispatchReadiness:
    def test_ticket_not_found_returns_2(self, tmp_path):
        rc, _out, err = _run(None, tmp_path)
        assert rc == 2
        assert "不存在" in err

    def test_yaml_error_returns_2(self, tmp_path):
        rc, _out, err = _run({"_yaml_error": "bad yaml"}, tmp_path)
        assert rc == 2
        assert "YAML" in err

    def test_all_pass_returns_0(self, tmp_path):
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": ["a", "b"],
            "where": {"files": ["a.md", "b.md"]},  # 592.2：程式檔無測試路徑會使檢查 4 warn
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 0
        assert "全數通過" in out

    def test_warn_acceptance_returns_1(self, tmp_path):
        # 592.3：warn 起點由 3 條改為 5 條
        ticket = {
            "_body": "",
            "acceptance": ["a", "b", "c", "d", "e"],
            "where": {"files": []},
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 1
        assert "軟性警告" in out

    def test_warn_files_returns_1(self, tmp_path):
        ticket = {
            "_body": "",
            "acceptance": ["a"],
            # 592.3：改文件檔，使 exit 1 的唯一成因是閾值 2（.py 無測試路徑會使檢查 4 也 warn）
            "where": {"files": [f"f{i}.md" for i in range(7)]},
        }
        rc, _out, _err = _run(ticket, tmp_path)
        assert rc == 1

    def test_over_threshold_acceptance_returns_1_not_2(self, tmp_path):
        # 592.3：條目數大於 4 由 fail（結束碼 2）改 warn（結束碼 1），總結行不再建議拆票
        ticket = {
            "_body": "",
            "acceptance": [f"a{i}" for i in range(8)],
            "where": {"files": []},
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 1
        assert "拆 ticket" not in out

    def test_over_ten_files_returns_1_not_2(self, tmp_path):
        # 592.3：寫入集大於 10 檔由 fail 改 warn
        ticket = {
            "_body": "",
            "acceptance": ["a"],
            "where": {"files": [f"f{i}.md" for i in range(12)]},  # 文件檔：成因僅閾值 2
        }
        rc, _out, _err = _run(ticket, tmp_path)
        assert rc == 1

    def test_over_5000_cb_tokens_returns_1_not_2(self, tmp_path):
        # 592.3：Context Bundle 大於 5000 tokens 由 fail 改 warn
        ticket = {
            "_body": "## Context Bundle\n\n" + ("x" * 25000) + "\n",
            "acceptance": ["a"],
            "where": {"files": []},
        }
        rc, _out, _err = _run(ticket, tmp_path)
        assert rc == 1

    def test_fail_overrides_warn(self, tmp_path):
        # 一項 warn + 一項 fail → exit 2（592.3：fail 改用確定性項目：IMP 沒有寫入宣告）
        ticket = {
            "type": "IMP",
            "_body": "",
            "acceptance": ["a", "b", "c", "d", "e"],  # warn
            "where": {"files": []},  # 檢查 7 fail
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 2
        assert "[FAIL]" in out and "檢查 7" in out

    def test_check4_contradiction_warns_with_item_listed(self, tmp_path):
        """0.2.1-W3-249：檢查 4 命中矛盾時 exit 1，且矛盾條目印出於 stdout。"""
        ticket = {
            "_body": "",
            "acceptance": ["非 shim 套件的既有判定行為不變（回歸驗證）"],
            "where": {"files": ["check.py"]},
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 1
        assert "回歸驗證" in out
        assert "啟發式" in out

    def test_check4_pass_does_not_affect_existing_three_thresholds(self, tmp_path):
        """AC3：既有三項閾值全 pass 且無測試關鍵詞矛盾時仍 exit 0（三項閾值行為不變）。"""
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": ["a", "b"],
            "where": {"files": ["a.md", "b.md"]},  # 592.2：同上，改文件檔
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 0
        assert "全數通過" in out

    def test_check5_missing_path_without_creation_keyword_warns(self, tmp_path):
        """檢查 5：曾受版控而現已不在的路徑 → warn，exit 1（592.2：判準改看版控歷史；
        改用文件檔，使 exit 1 的成因仍是檢查 5 而非檢查 4）。"""
        _make_repo(tmp_path, ["not-there.md"])
        (tmp_path / "not-there.md").unlink()
        ticket = {
            "_body": "",
            "acceptance": ["修正既有排序邏輯"],
            "where": {"files": ["not-there.md"]},
        }
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 1
        assert "not-there.md" in out
        assert "路徑存在性" in out

    def test_check5_missing_path_with_creation_keyword_pass(self, tmp_path):
        """檢查 5：路徑不存在但 acceptance 含新建語意 → 不影響 exit code
        （592.2：從未存在的路徑為 info；改用文件檔，使 exit 0 不受檢查 4 影響）。"""
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": ["新增設定檔案供此情境使用"],
            "where": {"files": ["not-there.md"]},
        }
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 0
        assert "全數通過" in out

    def test_check5_all_exist_does_not_affect_pass(self, tmp_path):
        """檢查 5：路徑全存在時不影響既有 pass 結論。"""
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": ["a", "b"],
            "where": {"files": ["a.md", "b.md"]},  # 592.2：同上，改文件檔
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 0
        assert "全數通過" in out

    def test_check6_mentioned_path_uncovered_warns(self, tmp_path):
        """0.2.1-W3-1221：acceptance 提及 SKILL.md 但 where.files 未涵蓋 → exit 1。
        592.2：status 由 fail 改 warn，且須解析到既有受版控檔；where 改文件檔，
        使 exit 1 的成因是檢查 6。"""
        _make_repo(tmp_path, ["docs/section_comment.md", "docs/SKILL.md"])
        ticket = {
            "_body": "",
            "acceptance": ["核對 SKILL.md 並直接修文件"],
            "where": {"files": ["docs/section_comment.md"]},
        }
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 1
        assert "SKILL.md" in out
        assert "where.files" in out

    def test_check6_mentioned_path_covered_passes(self, tmp_path):
        """反例：acceptance 提及的路徑已在 where.files 內 → 不影響 pass 結論。"""
        _make_repo(tmp_path, ["SKILL.md"])
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": ["核對 SKILL.md 並直接修文件"],
            "where": {"files": ["SKILL.md"]},
        }
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 0
        assert "全數通過" in out

    def test_check4_glob_mention_uncovered_warns(self, tmp_path):
        """0.2.1-W3-1147：檢查 4 涵蓋 glob 形式路徑提及，未涵蓋時 exit 1，
        且訊息點名文件 ID 形態不在本檢查範圍（AC2）。"""
        ticket = {
            "_body": "",
            "acceptance": [
                "lib/l10n/generated/app_localizations*.dart 三份生成檔皆需同步更新版號"
            ],
            "where": {"files": ["lib/l10n/generated/other_widget.dart"]},
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 1
        assert "app_localizations*.dart" in out
        assert "SPEC-002" in out and "PROP-003" in out

    def test_check4_glob_mention_covered_does_not_affect_pass(self, tmp_path):
        """反例：glob 樣式已被 where.files 涵蓋 → 不影響 pass 結論。"""
        ticket = {
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": [
                "lib/l10n/generated/app_localizations*.dart 三份生成檔皆需同步更新版號"
            ],
            "where": {
                "files": [
                    "lib/l10n/generated/app_localizations.dart",
                    "lib/l10n/generated/app_localizations_en.dart",
                    "lib/l10n/generated/app_localizations_zh.dart",
                    "test/l10n_test.dart",  # 592.2：寫入集含程式檔須有測試路徑
                ]
            },
        }
        rc, out, _err = _run(ticket, tmp_path)
        assert rc == 0
        assert "全數通過" in out


class TestWhereWriteDeclaration:
    """檢查 7（3.2.0-W1-069）：where.files 寫入宣告派發前檢查。"""

    @staticmethod
    def _ticket(ticket_type, files):
        return {
            "type": ticket_type,
            "_body": "## Context Bundle\n\n短內容\n",
            "acceptance": ["a"],
            "where": {"files": files},
        }

    def test_ana_without_write_marker_is_info(self, tmp_path):
        # 592.3：ANA 沒有 ::write 由 fail 改 info，結束碼不再因它為 2
        rc, out, _err = _run(self._ticket("ANA", ["docs/a.md"]), tmp_path)
        assert rc == 0
        assert "[INFO] 檢查 7" in out
        assert "::write" in out and "set-where" in out

    def test_ana_with_write_marker_passes(self, tmp_path):
        # 對照：同 fixture 加上 ::write 標記
        rc, out, _err = _run(self._ticket("ANA", ["docs/a.md::write"]), tmp_path)
        assert rc == 0
        assert "[PASS] 檢查 7" in out

    def test_imp_with_empty_where_fails(self, tmp_path):
        rc, out, _err = _run(self._ticket("IMP", []), tmp_path)
        assert rc == 2
        assert "[FAIL] 檢查 7" in out and "set-where" in out

    def test_imp_with_only_undefined_fails(self, tmp_path):
        rc, out, _err = _run(self._ticket("IMP", ["待定義"]), tmp_path)
        assert rc == 2
        assert "[FAIL] 檢查 7" in out

    def test_imp_with_declared_paths_passes(self, tmp_path):
        rc, out, _err = _run(self._ticket("IMP", ["a.md"]), tmp_path)  # 592.2：改文件檔
        assert rc == 0
        assert "[PASS] 檢查 7" in out


# ---------------------------------------------------------------------------
# 3.10.0-W1-592.2：檢查 4、5、6 判準修正（去佔位、寫入集結構、版控歷史分級、可解析路徑）
# ---------------------------------------------------------------------------

import subprocess  # noqa: E402

from ticket_system.commands.track_dispatch_readiness import (  # noqa: E402
    collect_readiness_items,
)

_BODY = "## Context Bundle\n\n短內容\n"
_TEMPLATE_ITEM = "[ ] 證據：<待填：寫在 Test Results，見 ref/guide.md>"


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _make_repo(root: Path, files: list[str]) -> None:
    """在 root 建 git repo，建立 files 並提交。"""
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "user.name", "t")
    for rel in files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")


def _items(root: Path, files: list[str], acceptance: list[str]) -> dict:
    ticket = {
        "id": "9.9.9-W1-001",
        "type": "IMP",
        "where": {"files": files},
        "acceptance": acceptance,
    }
    return {i.id.split(".", 1)[1]: i for i in collect_readiness_items(ticket, _BODY, root)}


class TestStripPlaceholder:
    def test_cuts_at_placeholder_marker(self):
        from ticket_system.commands.track_dispatch_readiness import _strip_placeholder

        assert _strip_placeholder("[ ] 證據：<待填：寫在 Test Results>") == "[ ] 證據："

    def test_without_marker_unchanged(self):
        from ticket_system.commands.track_dispatch_readiness import _strip_placeholder

        assert _strip_placeholder("核對 SKILL.md") == "核對 SKILL.md"


class TestCheck4WriteSetStructure:
    def test_code_file_without_test_path_warns(self, tmp_path):
        _make_repo(tmp_path, ["a.py"])
        got = _items(tmp_path, ["a.py::write"], ["完成實作"])
        assert got["test-path"].status == "warn"

    def test_code_file_with_test_path_passes(self, tmp_path):
        _make_repo(tmp_path, ["a.py", "tests/test_a.py"])
        got = _items(tmp_path, ["a.py::write", "tests/test_a.py::write"], ["完成實作"])
        assert got["test-path"].status == "pass"

    def test_test_path_only_listed_as_read_warns(self, tmp_path):
        _make_repo(tmp_path, ["a.py", "tests/test_a.py"])
        got = _items(tmp_path, ["a.py::write", "tests/test_a.py::read"], ["測試通過"])
        assert got["test-path"].status == "warn"

    def test_details_list_code_file_first_and_fix_hint(self, tmp_path):
        _make_repo(tmp_path, ["a.py"])
        got = _items(tmp_path, ["a.py::write"], ["測試通過"])["test-path"]
        assert got.details[0] == "a.py"
        assert "where.files" in got.message and "無測試路徑" in got.message


class TestTemplatePlaceholderIgnored:
    def test_check4_same_status_with_and_without_template(self, tmp_path):
        _make_repo(tmp_path, ["doc.md"])
        base = _items(tmp_path, ["doc.md::write"], ["完成文件"])
        with_tpl = _items(tmp_path, ["doc.md::write"], ["完成文件", _TEMPLATE_ITEM])
        assert base["test-path"].status == with_tpl["test-path"].status == "pass"

    def test_check6_same_status_with_and_without_template(self, tmp_path):
        _make_repo(tmp_path, ["doc.md", "ref/guide.md"])
        base = _items(tmp_path, ["doc.md::write"], ["完成文件"])
        with_tpl = _items(tmp_path, ["doc.md::write"], ["完成文件", _TEMPLATE_ITEM])
        key = "acceptance-path-coverage"
        assert base[key].status == with_tpl[key].status == "pass"


class TestCheck5VcsHistory:
    def test_deleted_tracked_path_warns_with_short_hash(self, tmp_path):
        _make_repo(tmp_path, ["gone.md"])
        (tmp_path / "gone.md").unlink()
        got = _items(tmp_path, ["gone.md::write"], ["修正內容"])["where-path-exists"]
        short = subprocess.run(
            ["git", "-C", str(tmp_path), "log", "-1", "--format=%h", "--", "gone.md"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        assert got.status == "warn"
        assert any("gone.md" in d and short in d for d in got.details)

    def test_never_existed_path_is_info(self, tmp_path):
        _make_repo(tmp_path, ["doc.md"])
        got = _items(tmp_path, ["new.md::write"], ["修正內容"])["where-path-exists"]
        assert got.status == "info"
        assert "視為新建" in got.message

    def test_creation_keyword_does_not_hide_tracked_path(self, tmp_path):
        _make_repo(tmp_path, ["gone.md"])
        (tmp_path / "gone.md").unlink()
        got = _items(tmp_path, ["gone.md::write"], ["新增內容"])["where-path-exists"]
        assert got.status == "warn"

    def test_info_only_returns_exit_0(self, tmp_path):
        _make_repo(tmp_path, ["doc.md"])
        ticket = {
            "type": "IMP",
            "_body": _BODY,
            "acceptance": ["修正內容"],
            "where": {"files": ["doc.md::write", "new.md::write"]},
        }
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 0
        assert "[INFO]" in out


class TestCheck6Resolvable:
    def test_tracked_file_not_in_where_warns_with_full_path_exit_1(self, tmp_path):
        _make_repo(tmp_path, ["docs/doc.md", "docs/other.md"])
        ticket = {
            "type": "IMP",
            "_body": _BODY,
            "acceptance": ["核對 other.md 內容"],
            "where": {"files": ["docs/doc.md::write"]},
        }
        got = _items(tmp_path, ["docs/doc.md::write"], ["核對 other.md 內容"])
        item = got["acceptance-path-coverage"]
        assert item.status == "warn"
        assert any("docs/other.md" in d for d in item.details)
        rc, _out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 1

    def test_listed_in_where_not_reported(self, tmp_path):
        _make_repo(tmp_path, ["doc.md", "docs/other.md"])
        got = _items(tmp_path, ["doc.md::write", "docs/other.md::write"], ["核對 other.md 內容"])
        assert got["acceptance-path-coverage"].status == "pass"

    def test_placeholder_only_path_not_reported(self, tmp_path):
        _make_repo(tmp_path, ["doc.md", "ref/guide.md"])
        got = _items(tmp_path, ["doc.md::write"], [_TEMPLATE_ITEM])
        assert got["acceptance-path-coverage"].status == "pass"

    def test_unresolvable_name_not_reported(self, tmp_path):
        _make_repo(tmp_path, ["doc.md"])
        got = _items(tmp_path, ["doc.md::write"], ["核對 ghost.md 內容"])
        assert got["acceptance-path-coverage"].status == "pass"


def _check6(tmp_path, tracked, where, mention):
    """在 tmp git repo 提交 tracked 後跑檢查 6，回傳 (status, details, msg)。"""
    _make_repo(tmp_path, tracked)
    return check_acceptance_path_coverage([f"核對 {mention} 內容"], where, tmp_path)


class TestCheck6Resolution:
    """592.2 審查補強：檢查 6 的解析規則逐條鎖定。"""

    def test_same_name_different_dir_pass(self, tmp_path):
        status, details, _ = _check6(
            tmp_path, ["a/SKILL.md", "b/SKILL.md"], ["a/SKILL.md"], "b/SKILL.md"
        )
        assert status == "pass"
        assert details == []

    def test_dir_token_resolves_via_claude_prefix(self, tmp_path):
        # 另有結尾相符的檔，使結尾規則有 2 個命中而不列；只有 .claude/ 前綴規則能命中
        status, details, _ = _check6(
            tmp_path,
            [".claude/skills/x/SKILL.md", "other/skills/x/SKILL.md"],
            ["doc.md"],
            "skills/x/SKILL.md",
        )
        assert status == "warn"
        assert details == ["skills/x/SKILL.md -> .claude/skills/x/SKILL.md"]

    def test_dir_token_unique_suffix_listed(self, tmp_path):
        status, details, _ = _check6(tmp_path, ["p/x/y.md"], ["doc.md"], "x/y.md")
        assert status == "warn"
        assert details == ["x/y.md -> p/x/y.md"]

    def test_dir_token_ambiguous_suffix_not_listed(self, tmp_path):
        status, details, _ = _check6(
            tmp_path, ["p/x/y.md", "q/x/y.md"], ["doc.md"], "x/y.md"
        )
        assert status == "pass"
        assert details == []

    def test_bare_name_walks_up_before_claude_fallback(self, tmp_path):
        # .claude/ 下另有同名檔：逐層往上的結果須優先，兩條規則不互相遮蔽
        status, details, _ = _check6(
            tmp_path, ["docs/n.md", ".claude/o/n.md"], ["docs/sub/doc.md"], "n.md"
        )
        assert status == "warn"
        assert details == ["n.md -> docs/n.md"]

    def test_bare_name_walk_stops_at_claude_dir(self, tmp_path):
        status, details, _ = _check6(
            tmp_path, ["n.md"], [".claude/skills/t/doc.md"], "n.md"
        )
        assert status == "pass"
        assert details == []

    def test_bare_name_claude_fallback_unique_listed(self, tmp_path):
        status, details, _ = _check6(tmp_path, [".claude/a/n.md"], ["docs/doc.md"], "n.md")
        assert status == "warn"
        assert details == ["n.md -> .claude/a/n.md"]

    def test_bare_name_claude_fallback_ambiguous_not_listed(self, tmp_path):
        status, details, _ = _check6(
            tmp_path, [".claude/a/n.md", ".claude/b/n.md"], ["docs/doc.md"], "n.md"
        )
        assert status == "pass"
        assert details == []

    def test_project_root_none_uses_get_project_root(self, tmp_path):
        _make_repo(tmp_path, ["docs/n.md"])
        with patch(
            "ticket_system.commands.track_dispatch_readiness.get_project_root",
            return_value=tmp_path,
        ):
            status, details, _ = check_acceptance_path_coverage(
                ["核對 n.md 內容"], ["docs/doc.md"]
            )
        assert status == "warn"
        assert details == ["n.md -> docs/n.md"]


class TestCheck5Mixed:
    def test_tracked_and_never_existed_warns_listing_both(self, tmp_path):
        _make_repo(tmp_path, ["gone.md"])
        (tmp_path / "gone.md").unlink()
        got = _items(tmp_path, ["gone.md::write", "new.md::write"], ["修正內容"])
        item = got["where-path-exists"]
        assert item.status == "warn"
        assert any(d.startswith("曾受版控：gone.md") for d in item.details)
        assert "從未存在：new.md" in item.details


class TestCheck4GlobInPlaceholder:
    def test_glob_only_inside_placeholder_not_matched(self, tmp_path):
        _make_repo(tmp_path, ["doc.md"])
        got = _items(tmp_path, ["doc.md::write"], ["[ ] 證據：<待填：同步 app_x*.dart>"])
        assert got["test-path"].status == "pass"


class TestGitFailureMessages:
    def test_check5_notes_git_unavailable(self, tmp_path):
        with patch(
            "ticket_system.commands.track_dispatch_readiness._run_git", return_value=None
        ):
            status, _details, msg = check_where_paths_existence(["new.md"], [], tmp_path)
        assert status == "info"
        assert "無法查版控歷史" in msg

    def test_check6_notes_ls_files_failed_and_passes(self, tmp_path):
        with patch(
            "ticket_system.commands.track_dispatch_readiness._run_git", return_value=None
        ):
            status, details, msg = check_acceptance_path_coverage(
                ["核對 n.md 內容"], ["doc.md"], tmp_path
            )
        assert status == "pass"
        assert details == []
        assert "無法取得受版控檔清單，未檢查" in msg


# ---------------------------------------------------------------------------
# 3.10.0-W1-592.3：結束碼 2 只留確定性項目（閾值 1-3 不產生 fail、檢查 7 ANA 降 info、
# 新增檢查 8 目錄級寫入宣告）
# ---------------------------------------------------------------------------

_SHORT_CB = "## Context Bundle\n\n短內容\n"


def _t3(files, *, acc=1, body=_SHORT_CB, ticket_type="IMP"):
    return {
        "id": "9.9.9-W1-003",
        "type": ticket_type,
        "_body": body,
        "acceptance": [f"[ ] a{i}" for i in range(acc)],
        "where": {"files": files},
    }


def _prep(root: Path, ticket: dict) -> dict:
    """建好非目錄路徑的檔案與 sub/ 目錄，使其餘檢查維持 pass。"""
    (root / "sub").mkdir(exist_ok=True)
    for token in ticket["where"]["files"]:
        path = token.split("::", 1)[0]
        if path and not path.endswith("/") and path != "sub":
            (root / path).write_text("", encoding="utf-8")
    return ticket


def _status_by_id(root: Path, ticket: dict) -> dict:
    return {i.id: i.status for i in collect_readiness_items(ticket, ticket["_body"], root)}


class TestExitCodeSemantics592_3:
    def test_threshold1_boundary_and_exit_code(self, tmp_path):
        got4 = _status_by_id(tmp_path, _prep(tmp_path, _t3(["a.md"], acc=4)))
        got5 = _status_by_id(tmp_path, _prep(tmp_path, _t3(["a.md"], acc=5)))
        assert got4["readiness.acceptance-count"] == "pass"
        assert got5["readiness.acceptance-count"] == "warn"
        rc, _out, _err = _run(_prep(tmp_path, _t3(["a.md"], acc=5)), tmp_path, seed=False)
        assert rc == 1

    def test_threshold2_counts_write_set_only(self, tmp_path):
        eleven = _prep(tmp_path, _t3([f"f{i}.md" for i in range(11)]))
        assert _status_by_id(tmp_path, eleven)["readiness.file-count"] == "warn"
        mixed = _prep(
            tmp_path,
            _t3([f"w{i}.md" for i in range(4)] + [f"r{i}.md::read" for i in range(2)]),
        )
        assert _status_by_id(tmp_path, mixed)["readiness.file-count"] == "pass"

    def test_threshold3_above_5000_is_warn_exit_1(self, tmp_path):
        ticket = _prep(tmp_path, _t3(["a.md"], body="## Context Bundle\n\n" + "x" * 25000 + "\n"))
        assert _status_by_id(tmp_path, ticket)["readiness.context-bundle-tokens"] == "warn"
        rc, _out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 1

    def test_imp_all_read_still_fails_exit_2(self, tmp_path):
        ticket = _prep(tmp_path, _t3(["a.md::read"]))
        assert _status_by_id(tmp_path, ticket)["readiness.write-declaration"] == "fail"
        rc, _out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 2

    def test_ana_without_write_is_info_not_exit_2(self, tmp_path):
        ticket = _prep(tmp_path, _t3(["a.md"], ticket_type="ANA"))
        assert _status_by_id(tmp_path, ticket)["readiness.write-declaration"] == "info"
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc != 2
        assert "commit 會拒絕" in out

    def test_directory_declaration_fails_exit_2_and_read_passes(self, tmp_path):
        bad = _prep(tmp_path, _t3(["a.md", "sub/"]))
        assert _status_by_id(tmp_path, bad)["readiness.directory-declaration"] == "fail"
        rc, out, _err = _run(bad, tmp_path, seed=False)
        assert rc == 2
        assert "sub/" in out
        ok = _prep(tmp_path, _t3(["a.md", "sub/::read"]))
        assert _status_by_id(tmp_path, ok)["readiness.directory-declaration"] == "pass"

    def test_directory_declaration_matches_dispatch_block(self, tmp_path):
        from ticket_system.commands.track_dispatch import _directory_declaration_block_message

        cases = [
            (["a.md", "sub/"], True, "IMP"),
            (["a.md", "sub"], True, "IMP"),
            (["a.md", "sub/::read"], False, "IMP"),
            (["a.md"], False, "IMP"),
            (["a.md", "sub/", "sub/::read"], True, "IMP"),
            (["a.md", "sub/::write"], True, "ANA"),
            (["a.md", "sub/"], False, "ANA"),
            (["a.md", "sub/"], True, "DOC"),
            (["a.md", "b.md", "c.md", "sub/"], True, "IMP"),
        ]
        for files, blocked, ticket_type in cases:
            ticket = _prep(tmp_path, _t3(files, ticket_type=ticket_type))
            with patch("ticket_system.lib.paths.get_project_root", return_value=tmp_path), patch(
                "ticket_system.lib.ticket_loader.list_tickets", return_value=[]
            ):
                msg = _directory_declaration_block_message(ticket, ticket["id"], "9.9.9")
            status = _status_by_id(tmp_path, ticket)["readiness.directory-declaration"]
            assert (msg is not None) == (status == "fail") == blocked, files

    def test_unmet_items_exit_code_1(self, tmp_path):
        _make_repo(tmp_path, ["docs/x.md", "docs/SKILL.md"])
        (tmp_path / "sub").mkdir()
        check6 = _t3(["docs/x.md"])
        check6["acceptance"] = ["核對 SKILL.md 並直接修文件"]
        cases = {
            "t1": _t3(["docs/x.md"], acc=5),
            "t2": _t3(["docs/x.md"] + [f"docs/y{i}.md" for i in range(11)]),
            "t3": _t3(["docs/x.md"], body="## Context Bundle\n\n" + "x" * 25000 + "\n"),
            "c6": check6,
        }
        for name, ticket in cases.items():
            for token in ticket["where"]["files"]:
                (tmp_path / token).write_text("x\n", encoding="utf-8")
            rc, _out, _err = _run(ticket, tmp_path, seed=False)
            assert rc == 1, name

    def test_summary_without_split_hint_when_only_check7_fails(self, tmp_path):
        ticket = _prep(tmp_path, _t3([]))
        rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert rc == 2
        assert "拆 ticket" not in out
        assert "[FAIL]" in out and "檢查 7" in out

    def test_directory_declaration_message_has_fix_hint(self, tmp_path):
        ticket = _prep(tmp_path, _t3(["a.md", "sub/"]))
        item = {i.id: i for i in collect_readiness_items(ticket, ticket["_body"], tmp_path)}[
            "readiness.directory-declaration"
        ]
        assert "改列精確路徑" in item.message and "::read" in item.message

    def test_threshold3_exact_boundary(self):
        body = lambda n: "## Context Bundle\n\n" + "x" * n + "\n"  # noqa: E731
        assert check_context_bundle_tokens(body(12000))[0] == "pass"
        assert check_context_bundle_tokens(body(12004))[0] == "warn"

    def test_summary_line_exact_strings(self):
        from ticket_system.commands.track_dispatch_readiness import _summary_line
        from ticket_system.lib.dispatch_common import PrecheckItem

        def mk(label, status):
            return PrecheckItem(f"id.{label}", status, label, "m", [])

        assert _summary_line([mk("F1", "fail"), mk("W1", "warn")]) == "[FAIL] 照票執行會被下游拒絕：F1"
        assert _summary_line([mk("F1", "fail"), mk("F2", "fail")]) == "[FAIL] 照票執行會被下游拒絕：F1、F2"
        assert _summary_line([mk("W1", "warn"), mk("W2", "warn")]) == "[WARN] 軟性警告：W1、W2"
        assert (
            _summary_line([mk("P", "pass"), mk("I", "info")])
            == "[PASS] 全數通過（沒有 FAIL 或 WARN 項目）"
        )

    def test_fail_overrides_warn_last_line(self, tmp_path):
        ticket = _prep(tmp_path, _t3([], acc=5))
        _rc, out, _err = _run(ticket, tmp_path, seed=False)
        assert out.strip().splitlines()[-1] == (
            "[FAIL] 照票執行會被下游拒絕：檢查 7 where.files 寫入宣告（強制）"
        )

    def test_collect_returns_8_items_with_directory_id(self, tmp_path):
        items = collect_readiness_items(_prep(tmp_path, _t3(["a.md"])), _SHORT_CB, tmp_path)
        assert len(items) == 8
        assert "readiness.directory-declaration" in [i.id for i in items]
