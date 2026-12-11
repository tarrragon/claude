"""create 子命令測試。"""

import argparse
from pathlib import Path
from unittest.mock import patch

import yaml

from doc_system.commands.create import _get_templates_dir, execute, execute_next_id
from doc_system.core.file_locator import FileLocator


def _setup_project(tmp_path):
    """在 tmp_path 建立基礎專案結構（含模板）。"""
    # 建立必要目錄
    (tmp_path / "docs" / "proposals").mkdir(parents=True)
    (tmp_path / "docs" / "usecases").mkdir(parents=True)
    (tmp_path / "docs" / "spec").mkdir(parents=True)

    # 建立模板目錄和模板檔案
    templates_dir = tmp_path / "templates"
    templates_dir.mkdir()

    (templates_dir / "proposal-template.md").write_text(
        '---\nid: PROP-NNN\ntitle: "{提案標題}"\nstatus: draft\n'
        'proposed_date: "YYYY-MM-DD"\n---\n# PROP-{NNN}: {提案標題}\n'
    )
    (templates_dir / "usecase-template.md").write_text(
        '---\nid: UC-XX\ntitle: "{用例名稱}"\nstatus: draft\n'
        'created: "YYYY-MM-DD"\nupdated: "YYYY-MM-DD"\n---\n# UC-{XX}\n'
    )
    (templates_dir / "spec-template.md").write_text(
        '---\nid: SPEC-NNN\ntitle: "{規格標題}"\nstatus: draft\n'
        'created: "YYYY-MM-DD"\n---\n# SPEC-{NNN}\n'
    )
    (templates_dir / "data-contract-template.md").write_text(
        '---\nid: SPEC-NNN\ntitle: "{資料表/契約標題}"\nstatus: draft\n'
        'created: "YYYY-MM-DD"\n---\n# SPEC-{NNN} 資料契約\n'
    )
    (templates_dir / "event-template.md").write_text(
        '---\nid: EVT-DOMAIN-NNN\nname: "{事件名稱}"\ncategory: domain_event\n'
        'created: "YYYY-MM-DD"\nupdated: "YYYY-MM-DD"\n'
        'producers: []\nconsumers: []\n---\n# EVT-{DOMAIN}-{NNN}\n'
    )

    return str(tmp_path)


class TestCreateProposal:
    """create proposal 的測試案例。"""

    def test_create_proposal_basic(self, tmp_path, capsys):
        """建立 proposal 應產生檔案並更新 tracking.yaml。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="proposal", id="PROP-006", title="test-feature", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "已建立" in output
        assert "PROP-006" in output

        # 檢查檔案是否存在
        created_file = tmp_path / "docs" / "proposals" / "PROP-006-test-feature.md"
        assert created_file.is_file()

        # 檢查 frontmatter 中的 id 已替換
        content = created_file.read_text()
        assert "id: PROP-006" in content

        # 檢查 tracking.yaml 已新增 entry
        tracking = tmp_path / "docs" / "proposals-tracking.yaml"
        assert tracking.is_file()
        data = yaml.safe_load(tracking.read_text())
        assert isinstance(data["proposals"], list)
        entry = next(e for e in data["proposals"] if e["id"] == "PROP-006")
        assert entry["status"] == "draft"
        assert "confirmed_at" in entry
        # 對齊真實 proposals-tracking.yaml schema：頂層僅 proposals/usecases/specs 三區塊
        assert "last_updated" not in data
        assert "version" not in data
        assert set(data.keys()) == {"proposals", "usecases", "specs"}

    def test_create_proposal_against_real_list_format_tracking_file(self, tmp_path, capsys):
        """對真實 list-based tracking.yaml 新增 proposal 不應 crash（活 bug 回歸測試）。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        tracking = tmp_path / "docs" / "proposals-tracking.yaml"
        tracking.write_text(
            yaml.dump(
                {
                    "proposals": [
                        {"id": "PROP-001", "title": "既有提案", "status": "confirmed"},
                    ],
                    "usecases": [],
                    "specs": [],
                },
                allow_unicode=True,
                sort_keys=False,
            )
        )

        args = argparse.Namespace(
            type="proposal", id="PROP-007", title="new-feature", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        data = yaml.safe_load(tracking.read_text())
        assert isinstance(data["proposals"], list)
        ids = [e["id"] for e in data["proposals"]]
        assert "PROP-001" in ids
        assert "PROP-007" in ids

    def test_create_usecase(self, tmp_path, capsys):
        """建立 usecase 應產生檔案，不更新 tracking.yaml。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="usecase", id="UC-09", title="scan-book", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "已建立" in output

        created_file = tmp_path / "docs" / "usecases" / "UC-09-scan-book.md"
        assert created_file.is_file()

        content = created_file.read_text()
        assert "id: UC-09" in content

        # tracking.yaml 不應被建立（非 proposal）
        tracking = tmp_path / "docs" / "proposals-tracking.yaml"
        assert not tracking.is_file()

    def test_create_duplicate_id_fails(self, tmp_path, capsys):
        """建立已存在的 ID 應報錯並結束。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        # 先建立一個 proposal
        existing = tmp_path / "docs" / "proposals" / "PROP-006-existing.md"
        existing.write_text("---\nid: PROP-006\nstatus: draft\n---\n# Existing\n")

        args = argparse.Namespace(
            type="proposal", id="PROP-006", title="new-title", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            try:
                execute(args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "ID 已存在" in output

    def test_create_spec_requires_domain(self, tmp_path, capsys):
        """建立 spec 時未指定 --domain 應報錯。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="spec", id="SPEC-009", title="test-spec", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            try:
                execute(args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "domain" in output.lower()

    def test_create_spec_with_domain(self, tmp_path, capsys):
        """建立 spec 時指定 --domain 應在正確子目錄建立檔案。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="spec", id="SPEC-009", title="auth-flow", domain="auth",
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "已建立" in output

        created_file = tmp_path / "docs" / "spec" / "auth" / "SPEC-009-auth-flow.md"
        assert created_file.is_file()

        content = created_file.read_text()
        assert "id: SPEC-009" in content


class TestCreateDataContract:
    """create data-contract 的測試案例（0.2.1-W1-001：接線 DOC_TYPE_CONFIG）。"""

    def test_create_data_contract_with_domain(self, tmp_path, capsys):
        """建立 data-contract 應在 docs/spec/{domain}/ 產生檔案。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="data-contract", id="SPEC-010", title="accounts-data-contract", domain="balance-sheet",
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "已建立" in output

        created_file = tmp_path / "docs" / "spec" / "balance-sheet" / "SPEC-010-accounts-data-contract.md"
        assert created_file.is_file()
        content = created_file.read_text()
        assert "id: SPEC-010" in content

    def test_create_data_contract_requires_domain(self, tmp_path, capsys):
        """建立 data-contract 時未指定 --domain 應報錯。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="data-contract", id="SPEC-010", title="accounts-data-contract", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            try:
                execute(args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "domain" in output.lower()

    def test_data_contract_shares_spec_number_sequence(self, tmp_path, capsys):
        """data-contract 與 spec 共用同一 SPEC-NNN 編號空間，不可各自從頭編。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        # 既有一筆 spec，序號為 SPEC-009
        existing_spec_dir = tmp_path / "docs" / "spec" / "balance-sheet"
        existing_spec_dir.mkdir(parents=True)
        (existing_spec_dir / "SPEC-009-existing.md").write_text("---\nid: SPEC-009\n---\n")

        args = argparse.Namespace(
            type="data-contract", id=None, title="accounts-data-contract", domain="balance-sheet",
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "SPEC-010" in output

        created_file = tmp_path / "docs" / "spec" / "balance-sheet" / "SPEC-010-accounts-data-contract.md"
        assert created_file.is_file()


class TestCreateEvent:
    """create event 的測試案例（EVT 型別：domain-scoped 配號）。"""

    def test_create_event_with_domain(self, tmp_path, capsys):
        """建立 event 應在 docs/events/{domain}/ 產生檔案，ID 帶 domain-scoped 前綴。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="event", id=None, title="checkout", domain="library",
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "已建立" in output
        assert "EVT-LIBRARY-001" in output

        created_file = tmp_path / "docs" / "events" / "library" / "EVT-LIBRARY-001-checkout.md"
        assert created_file.is_file()
        content = created_file.read_text()
        assert "id: EVT-LIBRARY-001" in content

    def test_create_event_requires_domain(self, tmp_path, capsys):
        """建立 event 時未指定 --domain 應報錯（domain-scoped 配號無 domain 無法分配）。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        args = argparse.Namespace(
            type="event", id=None, title="checkout", domain=None,
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            try:
                execute(args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "domain" in output.lower()

    def test_create_event_domain_scoped_numbering_does_not_collide(self, tmp_path, capsys):
        """EVT-LIBRARY-001 不匹配全域 `^EVT-(\\d+)`；domain-scoped 配號須各自獨立累加。

        回歸測試：修復前配號器對 `EVT-LIBRARY-001` 這類 domain 內嵌 ID 視而不見
        （正則只認 `^EVT-(\\d+)`），導致同一 domain 下第二次建立仍配發 EVT-LIBRARY-001，
        撞上既存 ID 檢查而失敗。
        """
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        existing_dir = tmp_path / "docs" / "events" / "library"
        existing_dir.mkdir(parents=True)
        (existing_dir / "EVT-LIBRARY-001-scan.md").write_text(
            "---\nid: EVT-LIBRARY-001\n---\n"
        )

        args = argparse.Namespace(
            type="event", id=None, title="checkout", domain="library",
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "EVT-LIBRARY-002" in output

    def test_create_event_different_domains_number_independently(self, tmp_path, capsys):
        """不同 domain 的 EVT 各自從 001 起算，不共用全域序列。"""
        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        existing_dir = tmp_path / "docs" / "events" / "library"
        existing_dir.mkdir(parents=True)
        (existing_dir / "EVT-LIBRARY-001-scan.md").write_text(
            "---\nid: EVT-LIBRARY-001\n---\n"
        )

        args = argparse.Namespace(
            type="event", id=None, title="checkout", domain="checkout",
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            execute(args)

        output = capsys.readouterr().out
        assert "EVT-CHECKOUT-001" in output


class TestNextId:
    """doc next-id 子命令測試（0.2.1-W1-001：唯讀查詢，不建立檔案）。"""

    def test_next_id_returns_next_number_without_creating_file(self, tmp_path, capsys):
        """next-id 應輸出下一個序號但不建立任何檔案。"""
        project_root = _setup_project(tmp_path)

        existing = tmp_path / "docs" / "proposals" / "PROP-006-existing.md"
        existing.write_text("---\nid: PROP-006\n---\n")

        args = argparse.Namespace(type="proposal")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            execute_next_id(args)

        output = capsys.readouterr().out.strip()
        assert output == "PROP-007"
        # 未建立任何新檔案
        assert list((tmp_path / "docs" / "proposals").iterdir()) == [existing]

    def test_next_id_shares_spec_sequence_with_data_contract(self, tmp_path, capsys):
        """next-id spec 應計入既有 data-contract 檔案的編號（共用序列）。"""
        project_root = _setup_project(tmp_path)

        contract_dir = tmp_path / "docs" / "spec" / "balance-sheet"
        contract_dir.mkdir(parents=True)
        (contract_dir / "SPEC-010-accounts-data-contract.md").write_text("---\nid: SPEC-010\n---\n")

        args = argparse.Namespace(type="spec")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            execute_next_id(args)

        output = capsys.readouterr().out.strip()
        assert output == "SPEC-011"

    def test_next_id_event_requires_domain(self, tmp_path, capsys):
        """next-id event 未帶 --domain 應報錯（domain-scoped 配號無 domain 無法分配）。"""
        project_root = _setup_project(tmp_path)
        args = argparse.Namespace(type="event", domain=None)

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            try:
                execute_next_id(args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "domain" in output.lower()

    def test_next_id_event_domain_scoped(self, tmp_path, capsys):
        """next-id event 帶 --domain 應回傳該 domain 序列的下一個號碼。"""
        project_root = _setup_project(tmp_path)

        existing_dir = tmp_path / "docs" / "events" / "library"
        existing_dir.mkdir(parents=True)
        (existing_dir / "EVT-LIBRARY-001-scan.md").write_text(
            "---\nid: EVT-LIBRARY-001\n---\n"
        )

        args = argparse.Namespace(type="event", domain="library")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            execute_next_id(args)

        output = capsys.readouterr().out.strip()
        assert output == "EVT-LIBRARY-002"

    def test_next_id_unsupported_type_exits(self, tmp_path, capsys):
        """不支援的文件類型應報錯並結束。"""
        project_root = _setup_project(tmp_path)
        args = argparse.Namespace(type="unknown")

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            try:
                execute_next_id(args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "不支援" in output


class TestGetTemplatesDir:
    """_get_templates_dir 候選路徑 fallback 邏輯測試（W1-013 修復）。

    舊實作以固定相對層數（__file__ 上溯 3 層）推算 templates/，該假設僅在
    原始碼樹成立；安裝後 doc_system 落在 site-packages/ 下，同樣層數指向
    不存在的路徑，doc create 全數類型皆 FileNotFoundError。修復後改為依序
    嘗試套件內建（doc_system/templates/，由 pyproject.toml force-include
    打包）與原始碼樹（skill 根目錄 templates/）兩個候選，取第一個實際存在者。
    """

    def _package_bundled_path(self) -> Path:
        from doc_system.commands import create as create_module
        return Path(create_module.__file__).resolve().parent.parent / "templates"

    def _source_tree_path(self) -> Path:
        from doc_system.commands import create as create_module
        return Path(create_module.__file__).resolve().parent.parent.parent / "templates"

    def test_prefers_package_bundled_when_exists(self):
        """套件內建位置（doc_system/templates/）存在時優先採用（uv tool install 後主路徑）。"""
        package_bundled = self._package_bundled_path()

        with patch.object(Path, "is_dir", lambda self: self == package_bundled):
            result = _get_templates_dir()

        assert result == package_bundled

    def test_falls_back_to_source_tree_when_package_bundled_missing(self):
        """套件內建位置不存在、原始碼樹位置存在時，回退採用原始碼樹位置。"""
        source_tree = self._source_tree_path()

        with patch.object(Path, "is_dir", lambda self: self == source_tree):
            result = _get_templates_dir()

        assert result == source_tree

    def test_returns_package_bundled_as_default_when_neither_exists(self):
        """兩個候選皆不存在時，回傳套件內建路徑（讓錯誤訊息指向預期安裝位置，利於除錯）。"""
        package_bundled = self._package_bundled_path()

        with patch.object(Path, "is_dir", lambda self: False):
            result = _get_templates_dir()

        assert result == package_bundled


class TestCliArgparseEventWiring:
    """經真實 argparse 解析路徑驗證 event 型別可達（非直接呼叫 execute()）。

    回歸測試：修復前 cli.py 的 create/next-id `choices` 清單硬排除 "event"，
    argparse 在到達 execute() 前即以 SystemExit(2) 拒絕，即使 execute() 本身
    邏輯全對，`doc create event ...` 仍完全無法使用。本測試組經
    `build_parser().parse_args()` + `COMMAND_HANDLERS` 走完整 CLI 入口路徑，
    而非繞過 argparse 直接建構 `argparse.Namespace` 呼叫 execute()。
    """

    def test_create_event_via_real_argv_parsing(self, tmp_path, capsys):
        """`doc create event --title x --domain library` 經真實 argv 解析應成功建立檔案。"""
        from doc_system.cli import COMMAND_HANDLERS, build_parser

        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        parser = build_parser()
        args = parser.parse_args(
            ["create", "event", "--title", "checkout", "--domain", "library"]
        )

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            COMMAND_HANDLERS[args.command](args)

        output = capsys.readouterr().out
        assert "已建立" in output
        assert "EVT-LIBRARY-001" in output

        created_file = tmp_path / "docs" / "events" / "library" / "EVT-LIBRARY-001-checkout.md"
        assert created_file.is_file()

    def test_next_id_event_via_real_argv_parsing(self, tmp_path, capsys):
        """`doc next-id event --domain library` 經真實 argv 解析應成功回傳 domain-scoped ID。"""
        from doc_system.cli import COMMAND_HANDLERS, build_parser

        project_root = _setup_project(tmp_path)

        parser = build_parser()
        args = parser.parse_args(["next-id", "event", "--domain", "library"])

        with patch.object(FileLocator, "get_project_root", return_value=project_root):
            COMMAND_HANDLERS[args.command](args)

        output = capsys.readouterr().out.strip()
        assert output == "EVT-LIBRARY-001"

    def test_create_event_rejected_without_domain_via_real_argv_parsing(self, tmp_path, capsys):
        """`doc create event`（缺 --domain）經真實 argv 解析仍應在 execute() 內報錯（非 argparse 攔截）。"""
        from doc_system.cli import COMMAND_HANDLERS, build_parser

        project_root = _setup_project(tmp_path)
        templates_dir = tmp_path / "templates"

        parser = build_parser()
        args = parser.parse_args(["create", "event", "--title", "checkout"])

        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=templates_dir),
        ):
            try:
                COMMAND_HANDLERS[args.command](args)
            except SystemExit:
                pass

        output = capsys.readouterr().out
        assert "domain" in output.lower()


def _seed(directory, ids, frontmatter_only=False):
    """在目錄放既有文件；frontmatter_only 時以 slug 命名，ID 只寫在 frontmatter。"""
    directory.mkdir(parents=True, exist_ok=True)
    for doc_id in ids:
        name = f"slug-{doc_id.lower()}.md" if frontmatter_only else f"{doc_id}-seed.md"
        (directory / name).write_text(f"---\nid: {doc_id}\n---\n", encoding="utf-8")


def _next(tmp_path, capsys, doc_type, domain=None):
    args = argparse.Namespace(type=doc_type, domain=domain)
    with patch.object(FileLocator, "get_project_root", return_value=str(tmp_path)):
        execute_next_id(args)
    return capsys.readouterr().out.strip()


class TestAllocationWidth:
    """配號位數（3.1.0-W1-033）：沿用既有位數；無既有編號時取 tracking_schema 宣告位數。"""

    def test_two_digit_corpus_continues_two_digits(self, tmp_path, capsys):
        _seed(tmp_path / "docs" / "usecases", [f"UC-0{n}" for n in range(1, 7)])
        assert _next(tmp_path, capsys, "usecase") == "UC-07"

    def test_create_usecase_on_two_digit_corpus_writes_uc_07(self, tmp_path, capsys):
        project_root = _setup_project(tmp_path)
        _seed(tmp_path / "docs" / "usecases", [f"UC-0{n}" for n in range(1, 7)])
        args = argparse.Namespace(type="usecase", id=None, title="seventh", domain=None)
        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=tmp_path / "templates"),
        ):
            execute(args)
        assert (tmp_path / "docs" / "usecases" / "UC-07-seventh.md").is_file()

    def test_three_digit_corpus_continues_three_digits(self, tmp_path, capsys):
        _seed(tmp_path / "docs" / "usecases", ["UC-004", "UC-005"])
        _seed(tmp_path / "docs" / "proposals", ["PROP-012"])
        assert _next(tmp_path, capsys, "usecase") == "UC-006"
        assert _next(tmp_path, capsys, "proposal") == "PROP-013"

    def test_width_follows_highest_number(self, tmp_path, capsys):
        _seed(tmp_path / "docs" / "usecases", ["UC-01", "UC-099"])
        assert _next(tmp_path, capsys, "usecase") == "UC-100"

    def test_empty_corpus_uses_schema_declared_width(self, tmp_path, capsys):
        assert _next(tmp_path, capsys, "usecase") == "UC-01"
        assert _next(tmp_path, capsys, "proposal") == "PROP-001"
        assert _next(tmp_path, capsys, "spec") == "SPEC-001"
        assert _next(tmp_path, capsys, "event", "library") == "EVT-LIBRARY-001"

    def test_empty_corpus_width_read_from_schema_not_hardcoded(self, tmp_path, capsys, monkeypatch):
        """同一空語料：schema 宣告改為四位後配號隨之改變。"""
        from doc_system.core import tracking_schema

        before = _next(tmp_path, capsys, "usecase")
        patched = dict(tracking_schema.GRAPH_NODE_TYPES["UC"], id_pattern=r"^UC-\d{4,}$")
        monkeypatch.setitem(tracking_schema.GRAPH_NODE_TYPES, "UC", patched)
        after = _next(tmp_path, capsys, "usecase")

        assert (before, after) == ("UC-01", "UC-0001")

    def test_frontmatter_only_ids_counted(self, tmp_path, capsys):
        """以 slug 命名、ID 只在 frontmatter 的 SPEC 也計入（原 batch-init 配號的行為）。"""
        _seed(tmp_path / "docs" / "spec" / "auth", ["SPEC-007"], frontmatter_only=True)
        assert _next(tmp_path, capsys, "spec") == "SPEC-008"


class TestCreateUsecaseRegistersSsot:
    """doc create usecase 須在 docs/app-use-cases.md 追加 `## UC-XX: 標題`，uc verify 才有白名單。"""

    def _create(self, tmp_path, uc_id, title):
        project_root = _setup_project(tmp_path)
        args = argparse.Namespace(type="usecase", id=uc_id, title=title, domain=None)
        with (
            patch.object(FileLocator, "get_project_root", return_value=project_root),
            patch("doc_system.commands.create._get_templates_dir", return_value=tmp_path / "templates"),
        ):
            execute(args)
        return project_root

    def test_creates_ssot_when_missing(self, tmp_path):
        from doc_system.core.uc_registry import get_valid_uc_map

        project_root = self._create(tmp_path, "UC-01", "scan-book")
        assert get_valid_uc_map(project_root) == {"UC-01": "scan-book"}

    def test_appends_to_existing_ssot_without_dropping_entries(self, tmp_path):
        from doc_system.core.uc_registry import get_valid_uc_map

        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "app-use-cases.md").write_text("## UC-01: 既有\n內容\n", encoding="utf-8")
        project_root = self._create(tmp_path, "UC-02", "second")
        assert set(get_valid_uc_map(project_root)) == {"UC-01", "UC-02"}

    def test_empty_title_falls_back_to_id(self, tmp_path):
        from doc_system.core.uc_registry import get_valid_uc_map

        project_root = self._create(tmp_path, "UC-03", "")
        assert get_valid_uc_map(project_root) == {"UC-03": "UC-03"}
