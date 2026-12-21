"""validate 子命令測試。"""

import argparse
from pathlib import Path
from unittest.mock import patch

import pytest

from doc_system.commands.validate import EXIT_UNVERIFIED, execute, execute_filenames
from doc_system.core.file_locator import FileLocator


PROJECT_ROOT = Path(__file__).resolve().parents[4]
REAL_DATA_CONTRACT = (
    PROJECT_ROOT
    / "docs"
    / "spec"
    / "balance-sheet"
    / "SPEC-002-accounts-snapshots-data-contract.md"
)


def _violations_section(output: str) -> str:
    """從 execute_filenames 輸出中取出「驗證失敗」區段（排除 INFO 豁免清單）。"""
    marker = "驗證失敗"
    idx = output.find(marker)
    return output[idx:] if idx != -1 else ""


def _setup_spec(tmp_path, spec_id, subdomain, body):
    """建立最小 spec md 檔於 tmp_path/docs/spec/{domain}/{spec_id}-x.md。"""
    spec_dir = tmp_path / "docs" / "spec" / "demo"
    spec_dir.mkdir(parents=True)
    md = spec_dir / f"{spec_id}-x.md"
    frontmatter = f"---\nid: {spec_id}\ntitle: \"Test\"\nstatus: draft\nsubdomain: {subdomain}\n---\n"
    md.write_text(frontmatter + body, encoding="utf-8")
    return str(tmp_path)


FULL_DATA_CONTRACT_BODY = """
## 可攜性邊界原則

內容

## A 區：邏輯契約（DB-agnostic）

### A.1 表/欄位語意
內容
### A.2 狀態責任分層
內容
### A.3 不變式清單
內容
### A.4 交易邊界
內容
### A.5 錯誤語意契約
內容
### A.6 恢復模型
內容

## B 區：實作綁定（DB-specific）

### B.1 保證層歸屬
內容
### B.2 邊界行為的引擎機制
內容
### B.3 Schema 演進策略與 Seed 資料政策
內容

## 適用判準（本文件是否需要撰寫）

| 旗標 | 判定 | 理由 |
|------|------|------|
| 契約文件 | 要 | 理由 |
| migration 治理 | **不要** | 理由 |
"""


class TestValidateDataContract:
    def test_full_schema_passes(self, tmp_path, capsys):
        """章節齊全且旗標已填時應通過（exit 0）。"""
        project_root = _setup_spec(tmp_path, "SPEC-100", "data-contract", FULL_DATA_CONTRACT_BODY)
        args = argparse.Namespace(doc_id="SPEC-100")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        assert exc.value.code == 0
        assert "通過" in capsys.readouterr().out

    def test_missing_sections_exit_1(self, tmp_path, capsys):
        """人工構造缺章節樣本應回報缺失並 exit 1。"""
        body = """
## 可攜性邊界原則
內容

### A.1 表/欄位語意
內容
"""
        project_root = _setup_spec(tmp_path, "SPEC-101", "data-contract", body)
        args = argparse.Namespace(doc_id="SPEC-101")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        assert exc.value.code == 1
        output = capsys.readouterr().out
        assert "A.2" in output
        assert "B.1" in output
        assert "適用判準" in output

    def test_empty_flag_reported(self, tmp_path, capsys):
        """適用判準節存在但旗標判定欄留白（模板佔位符）時應回報。"""
        body = FULL_DATA_CONTRACT_BODY.replace(
            "| 契約文件 | 要 | 理由 |", "| 契約文件 | {要/不要} | 理由 |"
        )
        project_root = _setup_spec(tmp_path, "SPEC-102", "data-contract", body)
        args = argparse.Namespace(doc_id="SPEC-102")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        assert exc.value.code == 1
        assert "契約文件" in capsys.readouterr().out

    def test_non_data_contract_routes_message(self, tmp_path, capsys):
        """非 data-contract 文件應明確路由至 /spec validate，不誤報。"""
        project_root = _setup_spec(tmp_path, "SPEC-103", "null", "## 概述\n內容\n")
        args = argparse.Namespace(doc_id="SPEC-103")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        # 語料無 DomainBundle，唯一適用檢查略過，結束碼為未驗證（3）；路由提示仍須印出
        assert exc.value.code == EXIT_UNVERIFIED
        assert "/spec validate" in capsys.readouterr().out

    def test_nonexistent_doc_exit_2(self, tmp_path, capsys):
        """文件不存在時 exit 2。"""
        (tmp_path / "docs" / "spec").mkdir(parents=True)
        args = argparse.Namespace(doc_id="SPEC-999")

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        assert exc.value.code == 2
        assert "找不到文件" in capsys.readouterr().out

    def test_unparsable_frontmatter_exit_2(self, tmp_path, capsys):
        """frontmatter 無法解析時 exit 2。"""
        spec_dir = tmp_path / "docs" / "spec" / "demo"
        spec_dir.mkdir(parents=True)
        (spec_dir / "SPEC-104-x.md").write_text("no frontmatter here\n", encoding="utf-8")
        args = argparse.Namespace(doc_id="SPEC-104")

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        assert exc.value.code == 2
        assert "無法解析" in capsys.readouterr().out

    @pytest.mark.skipif(
        not REAL_DATA_CONTRACT.is_file(), reason="專案實際 data-contract 文件不存在"
    )
    def test_real_project_data_contract_passes(self, capsys):
        """對本專案實際 data-contract 文件（SPEC-002）驗證應通過。"""
        args = argparse.Namespace(doc_id="SPEC-002")

        with patch.object(FileLocator, "get_project_root", return_value=str(PROJECT_ROOT)):
            with pytest.raises(SystemExit) as exc:
                execute(args)

        assert exc.value.code == 0
        assert "通過" in capsys.readouterr().out


class TestValidateFilenames:
    """檔名慣例驗證（配號器盲區防護，0.2.1-W3-006）。"""

    def test_nonconforming_filename_reported(self, tmp_path, capsys):
        """不符 {PREFIX}-數字 慣例的檔名應被列出。"""
        spec_dir = tmp_path / "docs" / "spec" / "demo"
        spec_dir.mkdir(parents=True)
        (spec_dir / "資料契約-v2.md").write_text(
            "---\nid: SPEC-200\ntitle: \"Test\"\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        assert exc.value.code == 1
        output = capsys.readouterr().out
        assert "檔名開頭不是合法 SPEC ID" in output
        assert "資料契約-v2.md" in output
        # 訊息只寫判定結果，不指名未經查證的成因（tarrragon/claude#98）
        assert "配號器" not in output

    def test_conforming_filename_not_reported(self, tmp_path, capsys):
        """符合慣例且 frontmatter id 一致的檔名不應誤報。"""
        spec_dir = tmp_path / "docs" / "spec" / "demo"
        spec_dir.mkdir(parents=True)
        (spec_dir / "SPEC-201-x.md").write_text(
            "---\nid: SPEC-201\ntitle: \"Test\"\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        assert exc.value.code == 0
        assert "通過" in capsys.readouterr().out

    def test_frontmatter_id_mismatch_reported(self, tmp_path, capsys):
        """檔名前綴 ID 與 frontmatter id 不一致時應回報。"""
        spec_dir = tmp_path / "docs" / "spec" / "demo"
        spec_dir.mkdir(parents=True)
        (spec_dir / "SPEC-202-x.md").write_text(
            "---\nid: SPEC-999\ntitle: \"Test\"\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        assert exc.value.code == 1
        output = capsys.readouterr().out
        assert "frontmatter id 與檔名不一致" in output
        assert "SPEC-202" in output

    def test_template_file_excluded(self, tmp_path, capsys):
        """template 檔名（-template.md）不受檔名慣例約束，不應誤報。"""
        proposal_dir = tmp_path / "docs" / "proposals"
        proposal_dir.mkdir(parents=True)
        (proposal_dir / "proposal-template.md").write_text(
            "---\nid: PLACEHOLDER\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        assert exc.value.code == 0

    def test_spec_and_data_contract_share_dedup_scan(self, tmp_path, capsys):
        """spec 與 data-contract 共用 docs/spec + SPEC 前綴，掃描不應重複回報同一檔案。"""
        spec_dir = tmp_path / "docs" / "spec" / "demo"
        spec_dir.mkdir(parents=True)
        (spec_dir / "not-conforming.md").write_text(
            "---\nid: SPEC-300\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        assert exc.value.code == 1
        output = capsys.readouterr().out
        assert output.count("not-conforming.md") == 1

    def test_fixed_name_file_exempted_and_reported_as_info(self, tmp_path, capsys):
        """框架約定固定命名文件（有對應 template）不報違規，且以 INFO 顯性列出。"""
        # 置於 carrier 目錄內（docs/spec/{domain}/）；docs/spec/ 根層屬 carrier 外，不再掃描
        spec_dir = tmp_path / "docs" / "spec" / "platform"
        spec_dir.mkdir(parents=True)
        (spec_dir / "design-system-spec.md").write_text(
            "---\nid: N/A\ntitle: \"Design System\"\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        output = capsys.readouterr().out
        assert exc.value.code == 0
        assert "INFO" in output
        assert "design-system-spec.md" in output
        assert "檔名開頭不是合法" not in output

    def test_domain_map_exempted_via_template_derivation(self, tmp_path, capsys):
        """domain-map.md 有對應 domain-map-template.md，經模板推導豁免（1.4.0-W1-013）。"""
        spec_dir = tmp_path / "docs" / "spec" / "platform"
        spec_dir.mkdir(parents=True)
        (spec_dir / "domain-map.md").write_text(
            "---\nid: N/A\ntitle: \"Domain Map\"\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        output = capsys.readouterr().out
        assert exc.value.code == 0
        assert "INFO" in output
        assert "domain-map.md" in output
        assert "檔名開頭不是合法" not in output

    def test_uc_numbering_convention_exempted_without_template(self, tmp_path, capsys):
        """uc-numbering-convention.md 無對應模板，須靠顯式清單豁免（1.4.0-W1-013）。"""
        # 置於 carrier 目錄內（docs/spec/{domain}/）；docs/spec/ 根層屬 carrier 外，不再掃描
        spec_dir = tmp_path / "docs" / "spec" / "platform"
        spec_dir.mkdir(parents=True)
        (spec_dir / "uc-numbering-convention.md").write_text(
            "---\nid: N/A\ntitle: \"UC 編號慣例\"\n---\n內容\n", encoding="utf-8"
        )
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        output = capsys.readouterr().out
        assert exc.value.code == 0
        assert "INFO" in output
        assert "uc-numbering-convention.md" in output
        assert "檔名開頭不是合法" not in output

    def test_real_project_fixed_name_files_not_violations(self, capsys):
        """本專案實際的 component-library-spec.md / design-system-spec.md 不應被列為違規。"""
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(PROJECT_ROOT)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        output = capsys.readouterr().out
        assert "component-library-spec.md" not in _violations_section(output)
        assert "design-system-spec.md" not in _violations_section(output)

    def test_real_project_scan_executes(self, capsys):
        """對本專案實際文件目錄執行應可完成掃描（不驗證結果為 0，因既有檔案可能
        存在歷史遺留違規，見 0.2.1-W3-006 Solution 記錄的實際發現）。"""
        args = argparse.Namespace()

        with patch.object(FileLocator, "get_project_root", return_value=str(PROJECT_ROOT)):
            with pytest.raises(SystemExit) as exc:
                execute_filenames(args)

        assert exc.value.code in (0, 1)


def _write_domain_map(root: Path, source_specs: str, section7_specs: list[str]) -> None:
    """建立含 §7 與 source_specs 的最小 domain-map。"""
    path = root / "docs" / "spec" / "alpha" / "domain-map.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    headings = "".join(f"### {spec}（x）\n內容\n\n" for spec in section7_specs)
    path.write_text(
        f"---\nid: DOMAIN-MAP-alpha\ndomain: alpha\nsource_specs: {source_specs}\n---\n"
        f"# map\n\n## 6. 其他\n\n### SPEC-999 非 §7 不計\n\n## 7. 覆蓋對照\n\n{headings}## 8. 後記\n",
        encoding="utf-8",
    )


def _validate_alpha(root: Path, capsys) -> tuple[int, str]:
    with patch.object(FileLocator, "get_project_root", return_value=str(root)):
        with pytest.raises(SystemExit) as exc:
            execute(argparse.Namespace(doc_id="DOMAIN-MAP-alpha"))
    return exc.value.code, capsys.readouterr().out


class TestDomainMapSourceSpecsMatchSection7:
    def test_consistent_passes(self, tmp_path, capsys):
        _write_domain_map(tmp_path, "[SPEC-001, SPEC-002]", ["SPEC-001", "SPEC-002"])
        code, _ = _validate_alpha(tmp_path, capsys)
        assert code == 0

    def test_section7_has_extra_spec_fails_with_diff(self, tmp_path, capsys):
        _write_domain_map(tmp_path, "[SPEC-001]", ["SPEC-001", "SPEC-002"])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "§7 有但 source_specs 無: SPEC-002" in out

    def test_source_specs_has_extra_spec_fails_with_diff(self, tmp_path, capsys):
        _write_domain_map(tmp_path, "[SPEC-001, SPEC-003]", ["SPEC-001"])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "source_specs 有但 §7 無: SPEC-003" in out


class TestDomainMapSection7LegacyAndNamedIds:
    """151.1.7.1：舊單表降為提示；新結構漏列仍報錯；SPEC 子標題取自 id_pattern；判定失敗落報錯側。"""

    def test_new_structure_missing_spec_still_fails(self, tmp_path, capsys):
        # 正向對照（放行安全條件）：新結構已有子標題但漏列 source_specs 中的 spec
        _write_domain_map(tmp_path, "[SPEC-001, SPEC-002]", ["SPEC-001"])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "source_specs 有但 §7 無: SPEC-002" in out

    def test_legacy_single_table_only_hints(self, tmp_path, capsys):
        _write_domain_map(tmp_path, "[SPEC-001, SPEC-002]", [])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 0
        assert "舊結構" in out and "遷移" in out

    def test_named_spec_id_subheading_recognized(self, tmp_path, capsys):
        _write_domain_map(tmp_path, "[SPEC-AUTH]", ["SPEC-AUTH"])
        code, _ = _validate_alpha(tmp_path, capsys)
        assert code == 0

    def test_named_spec_id_missing_fails(self, tmp_path, capsys):
        _write_domain_map(tmp_path, "[SPEC-AUTH, SPEC-001]", ["SPEC-001"])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "SPEC-AUTH" in out

    @pytest.mark.parametrize("spec_id", ["SPEC-001", "SPEC-1234", "SPEC-AUTH", "SPEC-UI-001"])
    def test_subheading_id_not_truncated(self, tmp_path, capsys, spec_id):
        # 3 位數、4 位數、具名、帶後綴標題（_write_domain_map 內為「### <id>（x）」）皆完整取值
        _write_domain_map(tmp_path, f"[{spec_id}]", [spec_id])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 0, out

    def test_long_numeric_subheading_vs_other_id_still_fails(self, tmp_path, capsys):
        # 正向對照：SPEC-1234 子標題不得被截成 SPEC-123 而湊巧對上 source_specs
        _write_domain_map(tmp_path, "[SPEC-123]", ["SPEC-1234"])
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "SPEC-123" in out

    @staticmethod
    def _write_without_section7(root: Path, source_specs: str) -> None:
        path = root / "docs" / "spec" / "alpha" / "domain-map.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"---\nid: DOMAIN-MAP-alpha\ndomain: alpha\nsource_specs: {source_specs}\n---\n"
            "# map\n\n## 6. 其他\n\n## 8. 後記\n",
            encoding="utf-8",
        )

    def test_missing_section7_with_source_specs_fails(self, tmp_path, capsys):
        # 正向對照：§7 整段缺席不是舊結構，維持報錯
        self._write_without_section7(tmp_path, "[SPEC-001]")
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "source_specs 有但 §7 無: SPEC-001" in out

    def test_missing_section7_with_empty_source_specs_passes_without_hint(self, tmp_path, capsys):
        self._write_without_section7(tmp_path, "[]")
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 0
        assert "舊結構" not in out

    def test_read_failure_falls_on_error_side(self, tmp_path, capsys):
        # 失敗側：讀檔例外不得被當成舊結構放行
        _write_domain_map(tmp_path, "[SPEC-001]", ["SPEC-001"])
        with patch("doc_system.commands.validate._extract_section7_specs", side_effect=OSError("boom")):
            code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "無法判定" in out


class TestDomainEqualsIdSuffix:
    """DomainBundle 的 domain 須等於 id 後綴（DOMAIN-MAP-<後綴>）。"""

    @staticmethod
    def _bundle(root: Path, domain_line: str) -> None:
        path = root / "docs" / "spec" / "alpha" / "domain-map.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\nid: DOMAIN-MAP-alpha\n{domain_line}source_specs: []\n---\n# map\n", encoding="utf-8")

    def test_equal_passes(self, tmp_path, capsys):
        self._bundle(tmp_path, "domain: alpha\n")
        assert _validate_alpha(tmp_path, capsys)[0] == 0

    def test_mismatch_fails_and_names_both_values(self, tmp_path, capsys):
        self._bundle(tmp_path, "domain: beta\n")
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1
        assert "'beta'" in out and "'alpha'" in out

    def test_empty_domain_fails(self, tmp_path, capsys):
        self._bundle(tmp_path, "domain: \n")
        code, out = _validate_alpha(tmp_path, capsys)
        assert code == 1 and "id 後綴" in out

    def test_absent_domain_fails(self, tmp_path, capsys):
        self._bundle(tmp_path, "")
        assert _validate_alpha(tmp_path, capsys)[0] == 1

    def test_validate_paths_reports_mismatch(self, tmp_path, capsys):
        from doc_system.commands.validate import execute_paths

        self._bundle(tmp_path, "domain: beta\n")
        with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
            with pytest.raises(SystemExit) as exc:
                execute_paths(argparse.Namespace())
        assert exc.value.code == 1
        assert "'beta'" in capsys.readouterr().out
