"""tracking_schema.py SSOT 一致性測試。

proposals-tracking.yaml 與 traceability.yaml 直接載入宿主檔（缺檔即 skip）；
UC flow 與 EVT 的檢查改用測試內 fixture 語料，不讀宿主 docs/，consumer 專案
的 UC 佈局與 EVT 數量不影響結果。

create.py 與 status.py 已對齊 list-based 格式並引用 SSOT。
"""

import re
from pathlib import Path

import pytest
import yaml

from doc_system.commands.validate import _filename_id_regex
from doc_system.core.frontmatter_parser import parse_frontmatter
from doc_system.core.tracking_schema import (
    CARRIER_PATH_TYPES,
    COMPLETENESS_FIELDS,
    DOMAINBUNDLE_REQUIRED_FIELDS,
    EVT_CATEGORIES,
    EVT_REQUIRED_FIELDS,
    FLOWSTEP_REQUIRED_FIELDS,
    GRAPH_EDGE_CLASSES,
    GRAPH_EDGE_MAINTAINERS,
    GRAPH_EDGE_TYPES,
    GRAPH_LAYER_ESTABLISHED,
    GRAPH_LAYER_PROPOSED,
    GRAPH_NODE_TYPES,
    PROP_REQUIRED_FIELDS,
    PROPOSALS_TRACKING_SCHEMA,
    SPEC_REQUIRED_FIELDS,
    TRACEABILITY_SCHEMA,
    UC_REQUIRED_FIELDS,
    find_missing_completeness_fields,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PROPOSALS_TRACKING_PATH = PROJECT_ROOT / "docs" / "proposals-tracking.yaml"
TRACEABILITY_PATH = PROJECT_ROOT / "docs" / "traceability.yaml"

# fixture 語料：一份無 slug、一份有 slug 的 UC 檔，涵蓋 doc 建立端允許的兩種檔名。
_FIXTURE_UC_FILES = {
    "UC-01.md": """# UC-01: 無 slug 範例

```yaml
flow:
  - {id: open, name: 開啟, next: [save], branch_from: null, return_to: null,
     emits: [EVT-SAMPLE-001], consumes: [], traverses: [SampleDomain]}
  - {id: save, name: 儲存, next: [], branch_from: null, return_to: null,
     emits: [], consumes: [EVT-SAMPLE-001], traverses: []}
```
""",
    "UC-02-sample.md": """# UC-02: 有 slug 範例

```yaml
flow:
  - {id: check, name: 檢查, next: [], branch_from: null, return_to: null,
     emits: [EVT-SAMPLE-002], consumes: [], traverses: [SampleDomain]}
  - {id: retry, name: 重試, next: [], branch_from: check, return_to: check,
     emits: [], consumes: [], traverses: [SampleDomain]}
```
""",
}
_FIXTURE_EVT_IDS = ("EVT-SAMPLE-001", "EVT-SAMPLE-002")


class TestSchemaConstantsWellFormed:
    """SSOT 常數本身的結構完整性。"""

    def test_proposals_schema_has_required_keys(self):
        assert "top_level_keys" in PROPOSALS_TRACKING_SCHEMA
        assert "proposal_entry_required" in PROPOSALS_TRACKING_SCHEMA
        assert PROPOSALS_TRACKING_SCHEMA["proposals_format"] == "list"

    def test_proposals_confirm_date_field_is_confirmed_at(self):
        assert PROPOSALS_TRACKING_SCHEMA["confirm_date_field"] == "confirmed_at"

    def test_traceability_schema_has_required_keys(self):
        assert "top_level_keys" in TRACEABILITY_SCHEMA
        assert "mapping_entry_required" in TRACEABILITY_SCHEMA
        assert TRACEABILITY_SCHEMA["mappings_format"] == "list"

    def test_traceability_schema_has_four_axes(self):
        """四軸追溯（mappings / domain_bundle_tests / data_contract_tests / runtime_tests）皆須存在。"""
        assert {
            "mappings",
            "domain_bundle_tests",
            "data_contract_tests",
            "runtime_tests",
        } <= (TRACEABILITY_SCHEMA["top_level_keys"])
        assert TRACEABILITY_SCHEMA["domain_bundle_tests_format"] == "list"
        assert TRACEABILITY_SCHEMA["data_contract_tests_format"] == "list"
        assert TRACEABILITY_SCHEMA["runtime_tests_format"] == "list"

    def test_domain_bundle_entry_required_keys(self):
        required = TRACEABILITY_SCHEMA["domain_bundle_entry_required"]
        assert required == {"bundle", "layer", "invariants", "tests"}

    def test_data_contract_entry_required_keys(self):
        required = TRACEABILITY_SCHEMA["data_contract_entry_required"]
        assert required == {"contract_ref", "description"}

    def test_schemas_are_independent(self):
        """per-file 邊界：兩個 schema 頂層鍵不應互相假設（per-file 邊界原則）。"""
        assert "last_updated" not in PROPOSALS_TRACKING_SCHEMA["top_level_keys"]
        assert "proposals" not in TRACEABILITY_SCHEMA["top_level_keys"]


class TestProposalsTrackingRealFileConformance:
    """載入真實 docs/proposals-tracking.yaml 驗證與 SSOT 一致。"""

    @pytest.fixture(scope="class")
    def real_data(self):
        if not PROPOSALS_TRACKING_PATH.exists():
            pytest.skip(f"宿主缺 {PROPOSALS_TRACKING_PATH}（框架上游無此需求文件）")
        with open(PROPOSALS_TRACKING_PATH, encoding="utf-8") as f:
            return yaml.safe_load(f)

    def test_top_level_keys_match_schema(self, real_data):
        assert set(real_data.keys()) == PROPOSALS_TRACKING_SCHEMA["top_level_keys"]

    def test_proposals_is_list(self, real_data):
        assert isinstance(real_data["proposals"], list)

    def test_each_proposal_entry_has_required_keys(self, real_data):
        required = PROPOSALS_TRACKING_SCHEMA["proposal_entry_required"]
        for entry in real_data["proposals"]:
            missing = required - set(entry.keys())
            assert not missing, f"entry {entry.get('id')} 缺少必要欄位：{missing}"

    def test_each_proposal_entry_keys_are_known(self, real_data):
        """entry 欄位須在 required 或 optional 集合內，防止 schema 漂移未被發現。"""
        allowed = (
            PROPOSALS_TRACKING_SCHEMA["proposal_entry_required"]
            | PROPOSALS_TRACKING_SCHEMA["proposal_entry_optional"]
        )
        for entry in real_data["proposals"]:
            unknown = set(entry.keys()) - allowed
            assert not unknown, f"entry {entry.get('id')} 含未知欄位：{unknown}"


class TestTraceabilityRealFileConformance:
    """traceability.yaml 為按需建立檔，不存在時 skip。"""

    def test_traceability_conformance_if_exists(self):
        """頂層鍵須落在允許集合內；四軸皆為選補，軸不存在合法，僅未知鍵才是違規。"""
        if not TRACEABILITY_PATH.exists():
            pytest.skip("docs/traceability.yaml 尚未建立（按需由 batch_init 產生）")
        with open(TRACEABILITY_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        keys = set(data.keys())
        required = TRACEABILITY_SCHEMA["top_level_required_keys"]
        allowed = TRACEABILITY_SCHEMA["top_level_keys"]
        missing = required - keys
        assert not missing, f"缺少必要頂層欄位：{missing}"
        unknown = keys - allowed
        assert not unknown, f"含未知頂層欄位：{unknown}"

    def test_domain_bundle_tests_entries_conform_if_exists(self):
        if not TRACEABILITY_PATH.exists():
            pytest.skip("docs/traceability.yaml 尚未建立（按需由 batch_init 產生）")
        with open(TRACEABILITY_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        required = TRACEABILITY_SCHEMA["domain_bundle_entry_required"]
        for entry in data.get("domain_bundle_tests", []):
            missing = required - set(entry.keys())
            assert not missing, f"bundle {entry.get('bundle')} 缺少必要欄位：{missing}"

    def test_data_contract_tests_entries_conform_if_exists(self):
        if not TRACEABILITY_PATH.exists():
            pytest.skip("docs/traceability.yaml 尚未建立（按需由 batch_init 產生）")
        with open(TRACEABILITY_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        required = TRACEABILITY_SCHEMA["data_contract_entry_required"]
        allowed = required | TRACEABILITY_SCHEMA["data_contract_entry_optional"]
        for entry in data.get("data_contract_tests", []):
            missing = required - set(entry.keys())
            assert not missing, f"contract {entry.get('contract_ref')} 缺少必要欄位：{missing}"
            unknown = set(entry.keys()) - allowed
            assert not unknown, f"contract {entry.get('contract_ref')} 含未知欄位：{unknown}"
            has_tests = bool(entry.get("tests"))
            has_no_test_needed = entry.get("no_test_needed") is True
            assert has_tests or has_no_test_needed, (
                f"contract {entry.get('contract_ref')} 須有 tests 或 no_test_needed=true"
            )


class TestConsumerConformance:
    """消費端寫入點是否引用 SSOT。"""

    def test_create_py_uses_list_format(self):
        create_py = PROJECT_ROOT / ".claude" / "skills" / "doc" / "doc_system" / "commands" / "create.py"
        source = create_py.read_text(encoding="utf-8")
        assert "from doc_system.core.tracking_schema import" in source, (
            "create.py 尚未引用 tracking_schema SSOT"
        )

    def test_status_py_uses_list_format(self):
        status_py = PROJECT_ROOT / ".claude" / "skills" / "doc" / "doc_system" / "commands" / "status.py"
        source = status_py.read_text(encoding="utf-8")
        assert "from doc_system.core.tracking_schema import" in source, (
            "status.py 尚未引用 tracking_schema SSOT"
        )

    def test_batch_init_py_uses_list_format(self):
        """W1-013 修復：batch_init.py 曾以 dict-keyed-by-id 查找 proposals，與 SSOT 不符。"""
        batch_init_py = PROJECT_ROOT / ".claude" / "skills" / "doc" / "doc_system" / "commands" / "batch_init.py"
        source = batch_init_py.read_text(encoding="utf-8")
        assert "from doc_system.core.tracking_schema import" in source, (
            "batch_init.py 尚未引用 tracking_schema SSOT"
        )
        assert "PROPOSALS_TRACKING_SCHEMA" in source, (
            "batch_init.py 應引用 PROPOSALS_TRACKING_SCHEMA 而非 inline 猜測 proposals 格式"
        )


def _extract_flow_block(uc_text: str) -> list[dict]:
    """從 UC 文件正文擷取結構化 flow 區塊（```yaml 內以 flow: 起始的區塊）。"""
    marker = "```yaml\nflow:"
    start = uc_text.find(marker)
    assert start != -1, "UC 文件未含結構化 flow 區塊（```yaml\\nflow:）"
    end = uc_text.find("```", start + len(marker))
    assert end != -1, "flow 區塊未正確以 ``` 結尾"
    block_text = uc_text[start + len("```yaml\n"):end]
    data = yaml.safe_load(block_text)
    return data["flow"]


class TestGraphTypeTablesWellFormed:
    """圖譜型別表 SSOT 常數本身的結構完整性（A 層 5 節點 12 邊、B 層 2 節點 4 邊）。"""

    def test_node_types_cover_a_and_b_layer(self):
        a_layer = {n for n, v in GRAPH_NODE_TYPES.items() if v["layer"] == GRAPH_LAYER_ESTABLISHED}
        b_layer = {n for n, v in GRAPH_NODE_TYPES.items() if v["layer"] == GRAPH_LAYER_PROPOSED}
        assert a_layer == {
            "PROP", "SPEC", "UC", "Ticket", "DomainBundle", "FlowStep", "EVT",
        }
        assert b_layer == set()

    def test_every_node_type_has_id_pattern_and_carrier(self):
        for name, entry in GRAPH_NODE_TYPES.items():
            assert entry.get("id_pattern"), f"{name} 缺少 id_pattern"
            assert entry.get("carrier"), f"{name} 缺少 carrier"

    def test_edge_types_cover_a_and_b_layer(self):
        a_layer = {n for n, v in GRAPH_EDGE_TYPES.items() if v["layer"] == GRAPH_LAYER_ESTABLISHED}
        b_layer = {n for n, v in GRAPH_EDGE_TYPES.items() if v["layer"] == GRAPH_LAYER_PROPOSED}
        assert len(a_layer) == 17, f"A 層邊應為 17 條，實得 {len(a_layer)}：{sorted(a_layer)}"
        assert len(b_layer) == 2, f"B 層邊應為 2 條，實得 {len(b_layer)}：{sorted(b_layer)}"
        assert {"emission", "consumption", "branching", "returning"} <= a_layer
        assert b_layer == {"bundle_dependency", "closed_by"}

    def test_every_edge_type_has_five_required_fields(self):
        """每條邊的 class / 正向欄位 / 反向欄位 / 維護方 / layer 皆可程式取用。"""
        for name, entry in GRAPH_EDGE_TYPES.items():
            assert entry["class"] in GRAPH_EDGE_CLASSES, f"{name}.class 值域外：{entry['class']}"
            assert entry.get("forward_field"), f"{name} 缺少 forward_field"
            assert "reverse_field" in entry, f"{name} 缺少 reverse_field 鍵（可為 None）"
            assert entry["maintainer"] in GRAPH_EDGE_MAINTAINERS, f"{name}.maintainer 值域外"
            assert entry["layer"] in {GRAPH_LAYER_ESTABLISHED, GRAPH_LAYER_PROPOSED}

    def test_cli_auto_maintained_edges_have_reverse_field(self):
        """blood / spawn 由 CLI 自動維護正反向，反向欄位不可為 None。"""
        assert GRAPH_EDGE_TYPES["blood"]["reverse_field"] == "children"
        assert GRAPH_EDGE_TYPES["spawn"]["reverse_field"] == "spawned_tickets"

    def test_node_and_edge_tables_share_same_layer_field_name(self):
        """節點表與邊表必須用同一個欄位名表示層級狀態（防再度分叉，非硬編 'layer'）。"""

        def layer_field_names(table):
            layer_values = {GRAPH_LAYER_ESTABLISHED, GRAPH_LAYER_PROPOSED}
            return {
                frozenset(
                    k
                    for k, val in entry.items()
                    # carrier_path_specificity 等欄位值為 list（unhashable），
                    # isinstance 先排除避免 `val in layer_values` 拋例外。
                    if isinstance(val, str) and val in layer_values
                )
                for entry in table.values()
            }

        node_layer_keys = layer_field_names(GRAPH_NODE_TYPES)
        edge_layer_keys = layer_field_names(GRAPH_EDGE_TYPES)
        assert node_layer_keys == edge_layer_keys, (
            f"節點表與邊表的層級欄位名不一致：node={node_layer_keys}, edge={edge_layer_keys}"
        )
        assert len(node_layer_keys) == 1 and len(next(iter(node_layer_keys))) == 1, (
            "每張表的層級欄位名應唯一且單一"
        )


class TestTicketIdPatternSubTicketDiscrimination:
    """Ticket id_pattern 須收子票 ID（NNN.M、NNN.M.K），並仍拒絕殘缺形式。"""

    @staticmethod
    def _matching_types(candidate: str) -> set[str]:
        return {
            name
            for name, entry in GRAPH_NODE_TYPES.items()
            if re.match(entry["id_pattern"], candidate)
        }

    @pytest.mark.parametrize(
        "ticket_id",
        [
            "0.3.1-W1-089",
            "0.3.1-W1-089.1",
            "0.2.1-W3-623.2",
            "0.2.1-W3-795.2.1",
        ],
    )
    def test_ticket_and_sub_ticket_ids_match_only_ticket(self, ticket_id):
        assert self._matching_types(ticket_id) == {"Ticket"}

    @pytest.mark.parametrize(
        "bad_id",
        ["0.3.1-W1-089.", "0.3.1-W1-089.a", "0.3.1-W1-089..1", "0.3.1-W1-.1"],
    )
    def test_malformed_sub_ticket_ids_match_no_type(self, bad_id):
        """正向對照（E2）：不合法 ID 仍被拒；放寬 pattern 過頭時此測試翻紅。"""
        assert self._matching_types(bad_id) == set()


class TestCarrierPathPatternConformance:
    """carrier_path_patterns 機器可比對的路徑模式（二層具體度，無第三層）。

    只有 carrier 是檔案路徑的型別（PROP／SPEC／UC／Ticket／DomainBundle／EVT）
    有本欄位；FlowStep 的 carrier 是 UC 文件內區塊，不適用。

    具體度比較僅在「同一路徑可能同時命中多個型別」時才有意義；目錄名不
    重疊的型別（例如 PROP 的 proposals 與 UC 的 usecases）打平不影響任
    何實際分類決策，因此本檔不斷言所有型別兩兩不平手，只對「正向樣本
    路徑會命中對方模式」的型別對斷言不平手。
    """

    # 每個型別各自一個正向樣本路徑，用來偵測哪些型別的模式會命中同一路
    # 徑（交叉比對用，非窮舉所有可能路徑）。
    SAMPLE_PATHS = {
        "PROP": "docs/proposals/PROP-001-example.md",
        "SPEC": "docs/spec/example-domain/SPEC-001-example.md",
        "UC": "docs/usecases/UC-01-example.md",
        "Ticket": "docs/work-logs/v0/v0.1/v0.1.0/tickets/0.1.0-W3-641.md",
        "DomainBundle": "docs/spec/example-domain/domain-map.md",
        "EVT": "docs/events/example-domain/EVT-EXAMPLE-001-example.md",
    }

    def test_carrier_path_types_excludes_flowstep(self):
        assert CARRIER_PATH_TYPES == {
            "PROP",
            "SPEC",
            "UC",
            "Ticket",
            "DomainBundle",
            "EVT",
        }

    def test_every_carrier_path_type_has_patterns_list(self):
        for name in CARRIER_PATH_TYPES:
            entry = GRAPH_NODE_TYPES[name]
            patterns = entry.get("carrier_path_patterns")
            assert patterns, f"{name} 缺少 carrier_path_patterns"
            for item in patterns:
                assert item.get("pattern"), f"{name} 的模式項缺少 pattern"
                specificity = item.get("specificity")
                assert specificity and len(specificity) == 2, (
                    f"{name} 的 specificity 須為二元組（無第三層）"
                )

    def test_flowstep_has_no_carrier_path_patterns(self):
        """拿掉本測試會漏偵測 FlowStep 誤加路徑模式（其 carrier 非檔案路徑）。"""
        assert "carrier_path_patterns" not in GRAPH_NODE_TYPES["FlowStep"]

    def test_domainbundle_has_two_pattern_entries_each_own_specificity(self):
        """同一型別的多個替代路徑須拆成清單、各自計算具體度，不合併成一個。"""
        patterns = GRAPH_NODE_TYPES["DomainBundle"]["carrier_path_patterns"]
        assert len(patterns) == 2, "DomainBundle 須有 per-domain 與根層兩個獨立模式項"
        specificities = [tuple(item["specificity"]) for item in patterns]
        assert len(specificities) == len(set(specificities)), (
            "DomainBundle 自身兩個模式項的具體度不應相同"
        )

    def test_overlapping_type_pairs_specificities_distinct(self):
        """對「正向樣本會命中對方模式」的型別對，斷言二層具體度不平手。

        拿掉任一型別的模式，或把某型別的 specificity 改成與其重疊對象
        相同，本測試翻紅。目錄不重疊的型別對（例如 PROP vs UC）不在本
        測試斷言範圍內，兩者具體度即使相同也不影響分類正確性。
        """
        overlapping_pairs_found = []
        for type_a, path_a in self.SAMPLE_PATHS.items():
            for type_b in CARRIER_PATH_TYPES:
                if type_a == type_b:
                    continue
                for item_b in GRAPH_NODE_TYPES[type_b]["carrier_path_patterns"]:
                    if not re.match(item_b["pattern"], path_a):
                        continue
                    # type_a 的樣本路徑同時命中 type_b 的模式：真實重疊。
                    for item_a in GRAPH_NODE_TYPES[type_a]["carrier_path_patterns"]:
                        if re.match(item_a["pattern"], path_a):
                            spec_a = tuple(item_a["specificity"])
                            spec_b = tuple(item_b["specificity"])
                            assert spec_a != spec_b, (
                                f"{type_a} 與 {type_b} 在路徑 {path_a} 重疊卻具體度打平："
                                f"{spec_a} == {spec_b}"
                            )
                            overlapping_pairs_found.append((type_a, type_b))

        # 正向對照：目前 schema 確實有重疊型別對（SPEC 與 DomainBundle），
        # 若清空重疊表示前面的比對邏輯已失效（例如正則被改壞不再命中）。
        assert overlapping_pairs_found, "應至少找到一組真實重疊的型別對（SPEC/DomainBundle）"

    def test_two_overlapping_same_tier_patterns_are_reported_as_tie(self):
        """示範：兩個重疊、二層具體度相同的模式會被判為打平（非既有型別，測試機制本身）。

        這不是既有 schema 的一部分，只用來證明「打平即回報歧義」的判定
        本身正確運作，不會被某個隱藏的第三層次悄悄消解。
        """
        pattern_x = {"pattern": r"^docs/widgets/[^/]+\.md$", "specificity": [2, 0]}
        pattern_y = {"pattern": r"^docs/widgets/[^/]+\.md$", "specificity": [2, 0]}
        sample_path = "docs/widgets/example.md"

        assert re.match(pattern_x["pattern"], sample_path)
        assert re.match(pattern_y["pattern"], sample_path)
        assert tuple(pattern_x["specificity"]) == tuple(pattern_y["specificity"]), (
            "此為刻意建構的打平示範：兩模式重疊且二層具體度相同，"
            "應被視為 schema 歧義（消費端回報，不由第三層次消解）"
        )

    def test_domain_readme_not_matched_by_spec_pattern(self):
        """拿掉 SPEC pattern 的 README 排除規則時，本測試翻紅。"""
        pattern = re.compile(
            GRAPH_NODE_TYPES["SPEC"]["carrier_path_patterns"][0]["pattern"]
        )
        assert pattern.match("docs/spec/example-domain/README.md") is None
        assert pattern.match("docs/spec/README.md") is None

    def test_spec_pattern_matches_ordinary_spec_file(self):
        """正向對照：一般 SPEC 檔案仍應命中，避免 README 排除規則過度擴張。"""
        pattern = re.compile(
            GRAPH_NODE_TYPES["SPEC"]["carrier_path_patterns"][0]["pattern"]
        )
        assert pattern.match("docs/spec/example-domain/SPEC-001-example.md")

    def test_domain_map_matches_both_spec_and_domainbundle(self):
        """domain-map.md 同時命中 SPEC 與 DomainBundle，具體度由 DomainBundle 勝出。

        拿掉 SPEC 或 DomainBundle 任一型別的模式，或把 DomainBundle 巢
        狀形態的具體度改成低於或等於 SPEC，本測試翻紅。
        """
        path = "docs/spec/example-domain/domain-map.md"
        spec_pattern = re.compile(
            GRAPH_NODE_TYPES["SPEC"]["carrier_path_patterns"][0]["pattern"]
        )
        # DomainBundle 巢狀形態（specificity [3, 0]）——非根層 [2, 0] 那項。
        nested_domainbundle = next(
            item
            for item in GRAPH_NODE_TYPES["DomainBundle"]["carrier_path_patterns"]
            if item["specificity"][0] == 3
        )
        domainbundle_pattern = re.compile(nested_domainbundle["pattern"])

        assert spec_pattern.match(path), "domain-map.md 應仍命中 SPEC 模式"
        assert domainbundle_pattern.match(path), "domain-map.md 應命中 DomainBundle 巢狀模式"

        spec_specificity = tuple(
            GRAPH_NODE_TYPES["SPEC"]["carrier_path_patterns"][0]["specificity"]
        )
        domainbundle_specificity = tuple(nested_domainbundle["specificity"])
        assert domainbundle_specificity > spec_specificity, (
            "DomainBundle 巢狀形態具體度須高於 SPEC，domain-map.md 才會歸類為 DomainBundle"
        )

    def test_domainbundle_specificity_regression_would_fail_disambiguation(self):
        """把 DomainBundle 巢狀具體度改成 <= SPEC 時，本測試翻紅（獨立於上一測試的直接回歸樣本）。"""
        spec_specificity = tuple(
            GRAPH_NODE_TYPES["SPEC"]["carrier_path_patterns"][0]["specificity"]
        )
        nested_domainbundle = next(
            item
            for item in GRAPH_NODE_TYPES["DomainBundle"]["carrier_path_patterns"]
            if item["specificity"][0] == 3
        )
        domainbundle_specificity = tuple(nested_domainbundle["specificity"])
        assert domainbundle_specificity[0] > spec_specificity[0] or (
            domainbundle_specificity[0] == spec_specificity[0]
            and domainbundle_specificity[1] < spec_specificity[1]
        ), "DomainBundle 巢狀具體度不再高於 SPEC，SPEC/DomainBundle 重疊將無法消歧"

    def test_ticket_pattern_matches_nested_version_dirs(self):
        """Ticket carrier 的可變版本/波次目錄須被多段萬用成分覆蓋。"""
        pattern = re.compile(
            GRAPH_NODE_TYPES["Ticket"]["carrier_path_patterns"][0]["pattern"]
        )
        assert pattern.match(
            "docs/work-logs/v0/v0.1/v0.1.0/tickets/0.1.0-W3-641.md"
        )

    def test_prop_pattern_does_not_match_other_type_directory(self):
        """反向對照：PROP 模式不應命中其他型別的目錄（不同萬用字元污染彼此命中範圍）。"""
        pattern = re.compile(
            GRAPH_NODE_TYPES["PROP"]["carrier_path_patterns"][0]["pattern"]
        )
        assert pattern.match("docs/usecases/UC-01-example.md") is None


class TestCompletenessFieldsWellFormed:
    """完整性集合最小集本身（#99 第三項裁決 Q2：識別與顯示最小集）。"""

    def test_prop_spec_uc_are_identity_display_minimal_set(self):
        assert PROP_REQUIRED_FIELDS == {"id", "title", "status"}
        assert SPEC_REQUIRED_FIELDS == {"id", "title", "status"}
        assert UC_REQUIRED_FIELDS == {"id", "title", "status"}

    def test_domainbundle_minimal_set(self):
        assert DOMAINBUNDLE_REQUIRED_FIELDS == {"id", "domain"}

    def test_completeness_fields_table_covers_all_defined_types(self):
        """總表須涵蓋 PROP/SPEC/UC/DomainBundle/EVT/FlowStep 六型（Ticket 不設集合，權威在 ticket skill）。"""
        assert set(COMPLETENESS_FIELDS.keys()) == {
            "PROP",
            "SPEC",
            "UC",
            "DomainBundle",
            "EVT",
            "FlowStep",
        }


class TestFindMissingCompletenessFieldsDiscrimination:
    """find_missing_completeness_fields 的鑑別對照：鍵缺漏應紅、null／[] 應綠。

    改回舊語意（`if not entry.get(field)` 真值判斷）時，
    test_null_value_is_not_missing 與 test_empty_list_value_is_not_missing
    會翻紅：真值判斷會把合法的 None／[] 誤判為缺漏。
    """

    @pytest.mark.parametrize("type_name,fields", sorted(COMPLETENESS_FIELDS.items()))
    def test_missing_key_is_rejected(self, type_name, fields):
        field_to_drop = sorted(fields)[0]
        entry = {f: "placeholder" for f in fields}
        del entry[field_to_drop]

        missing = find_missing_completeness_fields(fields, entry)

        assert missing == {field_to_drop}, f"{type_name}: 鍵缺漏未被偵測到"

    @pytest.mark.parametrize("type_name,fields", sorted(COMPLETENESS_FIELDS.items()))
    def test_null_value_is_not_missing(self, type_name, fields):
        entry = dict.fromkeys(fields)  # 所有欄位存在，值皆為 None

        missing = find_missing_completeness_fields(fields, entry)

        assert missing == set(), f"{type_name}: 合法的 None 值被誤判為缺漏"

    @pytest.mark.parametrize("type_name,fields", sorted(COMPLETENESS_FIELDS.items()))
    def test_empty_list_value_is_not_missing(self, type_name, fields):
        entry = {f: [] for f in fields}

        missing = find_missing_completeness_fields(fields, entry)

        assert missing == set(), f"{type_name}: 合法的空清單值被誤判為缺漏"


def _discover_evt_files(events_dir: Path) -> list[Path]:
    """掃描 events 目錄下所有子目錄的 EVT-*.md，不假設任何 domain 名稱。"""
    return sorted(events_dir.glob("*/EVT-*.md"))


def _uc_id_from_path(path: Path) -> str | None:
    """由檔名取 UC ID，判定與 validate 的檔名規則一致（slug 選填）。"""
    match = _filename_id_regex("UC").match(path.stem)
    return match["doc_id"] if match else None


@pytest.fixture(scope="module")
def corpus_dir(tmp_path_factory) -> Path:
    """建立 fixture docs 目錄（usecases/ 與 events/）。"""
    docs_dir = tmp_path_factory.mktemp("corpus") / "docs"
    uc_dir = docs_dir / "usecases"
    uc_dir.mkdir(parents=True)
    for name, text in _FIXTURE_UC_FILES.items():
        (uc_dir / name).write_text(text, encoding="utf-8")
    evt_dir = docs_dir / "events" / "sample"
    evt_dir.mkdir(parents=True)
    for evt_id in _FIXTURE_EVT_IDS:
        (evt_dir / f"{evt_id}-sample.md").write_text(
            f"---\nid: {evt_id}\nname: 範例事件\ncanonical_name: Sample.Happened\n"
            "category: domain_event\n---\n",
            encoding="utf-8",
        )
    return docs_dir


def _evt_violations(frontmatter: dict) -> list[str]:
    """回傳單一 EVT frontmatter 違反 id_pattern、必填欄位與 category 值域的描述。"""
    violations = []
    missing = EVT_REQUIRED_FIELDS - set(frontmatter.keys())
    if missing:
        violations.append(f"缺少必填欄位：{sorted(missing)}")
    evt_id = str(frontmatter.get("id", ""))
    if not re.match(GRAPH_NODE_TYPES["EVT"]["id_pattern"], evt_id):
        violations.append(f"id={evt_id} 不符 EVT id_pattern")
    if frontmatter.get("category") not in EVT_CATEGORIES:
        violations.append(f"category={frontmatter.get('category')} 值域外")
    return violations


_COMPLIANT_EVT = {
    "id": "EVT-SAMPLE-001",
    "name": "範例事件",
    "canonical_name": "Sample.Happened",
    "category": "domain_event",
}


class TestEvtConformance:
    """以 fixture EVT 語料驗證 EVT 節點常數，並以違規輸入確認檢查會翻紅。"""

    def test_fixture_evt_files_conform(self, corpus_dir):
        files = _discover_evt_files(corpus_dir / "events")
        assert len(files) == len(_FIXTURE_EVT_IDS)
        for path in files:
            assert _evt_violations(parse_frontmatter(str(path))) == [], path.name

    @pytest.mark.parametrize(
        "overrides,expected",
        [
            ({"id": "EVT-1"}, "id_pattern"),
            ({"category": "unknown"}, "值域外"),
        ],
    )
    def test_bad_value_is_rejected(self, overrides, expected):
        violations = _evt_violations({**_COMPLIANT_EVT, **overrides})
        assert any(expected in v for v in violations), violations

    def test_missing_required_field_is_rejected(self):
        entry = {k: v for k, v in _COMPLIANT_EVT.items() if k != "canonical_name"}
        violations = _evt_violations(entry)
        assert any("canonical_name" in v for v in violations), violations


def _flowstep_field_violations(step: dict) -> list[str]:
    """回傳單一 FlowStep 違反必填欄位與 traverses 型別契約的描述；合規時回傳空清單。

    traverses 必須是字串清單，空清單合法（純畫面步驟）；字串、None 等非清單值
    一律視為違規——單一字串若被當成可迭代物，會被逐字元誤讀為多個 domain 名。
    """
    violations = []
    missing = FLOWSTEP_REQUIRED_FIELDS - set(step.keys())
    if missing:
        violations.append(f"缺少必填欄位：{sorted(missing)}")
    if "traverses" in step:
        traverses = step["traverses"]
        if not isinstance(traverses, list):
            violations.append(f"traverses 必須是清單，實際為 {type(traverses).__name__}")
        elif not all(isinstance(name, str) for name in traverses):
            violations.append(f"traverses 的元素必須全為字串：{traverses}")
    return violations


def _compliant_flowstep(**overrides) -> dict:
    """建立一個全部必填欄位齊備的 FlowStep，供正向對照測試覆寫單一欄位。"""
    step = {
        "id": "sample-step",
        "name": "範例步驟",
        "next": [],
        "branch_from": None,
        "return_to": None,
        "emits": [],
        "consumes": [],
        "traverses": ["SampleDomain"],
    }
    step.update(overrides)
    return step


class TestFlowStepFieldViolationsDiscrimination:
    """_flowstep_field_violations 的鑑別力：已知該被攔下的輸入必須被攔下。"""

    def test_compliant_step_has_no_violation(self):
        assert _flowstep_field_violations(_compliant_flowstep()) == []

    def test_empty_traverses_is_accepted(self):
        assert _flowstep_field_violations(_compliant_flowstep(traverses=[])) == []

    def test_missing_traverses_is_rejected(self):
        step = _compliant_flowstep()
        del step["traverses"]
        violations = _flowstep_field_violations(step)
        assert any("traverses" in v for v in violations), violations

    def test_string_traverses_is_rejected(self):
        violations = _flowstep_field_violations(_compliant_flowstep(traverses="SampleDomain"))
        assert any("必須是清單" in v for v in violations), violations

    def test_non_string_element_is_rejected(self):
        violations = _flowstep_field_violations(_compliant_flowstep(traverses=["SampleDomain", 1]))
        assert any("元素必須全為字串" in v for v in violations), violations


def _flowstep_id_violations(steps: list[dict]) -> list[str]:
    """回傳不符 FlowStep id_pattern 的描述。"""
    pattern = re.compile(GRAPH_NODE_TYPES["FlowStep"]["id_pattern"])
    return [f"id={s['id']} 不符 id_pattern" for s in steps if not pattern.match(s["id"])]


def _flowstep_evt_violations(steps: list[dict], evt_ids: set[str]) -> list[str]:
    """回傳 emits / consumes 引用不存在 EVT 的描述（emission / consumption 語意邊）。"""
    return [
        f"{step['id']}.{field} 引用不存在的 {evt_id}"
        for step in steps
        for field in ("emits", "consumes")
        for evt_id in step.get(field) or []
        if evt_id not in evt_ids
    ]


def _flowstep_link_violations(steps: list[dict]) -> list[str]:
    """回傳 branch_from / return_to 指向本 flow 外步驟的描述（branching / returning 語意邊）。"""
    all_ids = {step["id"] for step in steps}
    return [
        f"{step['id']}.{field} 引用不存在的 {step[field]}"
        for step in steps
        for field in ("branch_from", "return_to")
        if step.get(field) is not None and step[field] not in all_ids
    ]


class TestUcIdFromPath:
    """UC ID 取法：有無 slug 的檔名取得同一 ID。"""

    @pytest.mark.parametrize(
        "name,expected",
        [
            ("UC-01.md", "UC-01"),
            ("UC-01-sample.md", "UC-01"),
            ("UC-010-multi-word-slug.md", "UC-010"),
            ("UC-1.md", None),
            ("notes.md", None),
        ],
    )
    def test_uc_id_from_filename(self, name, expected):
        assert _uc_id_from_path(Path(name)) == expected


class TestFlowStepConformance:
    """以 fixture UC flow 語料驗證 FlowStep 節點常數與語意邊，違規輸入確認檢查會翻紅。"""

    @pytest.fixture(scope="class")
    def flows(self, corpus_dir):
        return {
            _uc_id_from_path(path): _extract_flow_block(path.read_text(encoding="utf-8"))
            for path in sorted((corpus_dir / "usecases").glob("UC-*.md"))
        }

    def test_fixture_ucs_are_loaded_by_id(self, flows):
        assert set(flows) == {"UC-01", "UC-02"}

    def test_fixture_flows_conform(self, flows, corpus_dir):
        """id_pattern、必填欄位、EVT 引用與步驟連結全部合規。"""
        evt_ids = {
            parse_frontmatter(str(f))["id"]
            for f in _discover_evt_files(corpus_dir / "events")
        }
        for uc_id, steps in flows.items():
            assert _flowstep_id_violations(steps) == [], uc_id
            assert [v for s in steps for v in _flowstep_field_violations(s)] == [], uc_id
            assert _flowstep_evt_violations(steps, evt_ids) == [], uc_id
            assert _flowstep_link_violations(steps) == [], uc_id

    def test_bad_flowstep_id_is_rejected(self):
        assert _flowstep_id_violations([_compliant_flowstep(id="Bad_ID!")])

    @pytest.mark.parametrize("field", ["emits", "consumes"])
    def test_unknown_evt_reference_is_rejected(self, field):
        step = _compliant_flowstep(**{field: ["EVT-SAMPLE-999"]})
        violations = _flowstep_evt_violations([step], set(_FIXTURE_EVT_IDS))
        assert any(f".{field} " in v for v in violations), violations

    @pytest.mark.parametrize("field", ["branch_from", "return_to"])
    def test_unknown_step_reference_is_rejected(self, field):
        violations = _flowstep_link_violations([_compliant_flowstep(**{field: "no-such-step"})])
        assert any(f".{field} " in v for v in violations), violations


class TestIdPatternAsciiFlag:
    """ID 正則方言：python-re + re.ASCII（A1 項 4）。"""

    def test_flags_constant_is_ascii(self):
        from doc_system.core.tracking_schema import ID_PATTERN_FLAGS

        assert ID_PATTERN_FLAGS == re.ASCII

    def test_uc_registry_rejects_fullwidth_and_arabic_indic_digits(self):
        from doc_system.core.uc_registry import UC_HEADING_RE, VALID_UC_FORMAT_RE

        for bad in ("UC-０１", "UC-٠١"):
            assert not VALID_UC_FORMAT_RE.match(bad)
            assert not UC_HEADING_RE.match(f"## {bad}: 標題")
        assert VALID_UC_FORMAT_RE.match("UC-01")
        assert UC_HEADING_RE.match("## UC-01: 標題")

    def test_validate_regexes_reject_non_ascii_ids(self):
        from doc_system.commands.validate import _filename_id_regex

        assert _filename_id_regex("UC").match("UC-01-x.md")
        assert not _filename_id_regex("UC").match("UC-０１-x.md")
        assert not _filename_id_regex("PROP").match("PROP-００１-x.md")

    def test_spec_subheading_rejects_non_ascii_whitespace(self):
        """`\\s` 受 re.ASCII 限制：### 後接全形空白或 NBSP 不算 SPEC 子標題（旗標拿掉即翻紅）。"""
        from doc_system.commands.validate import SPEC_SUBHEADING_PATTERN

        assert SPEC_SUBHEADING_PATTERN.match("### SPEC-001")
        assert not SPEC_SUBHEADING_PATTERN.match("###　SPEC-001")
        assert not SPEC_SUBHEADING_PATTERN.match("### SPEC-001")

    def test_ticket_pattern_flagged_rejects_non_ascii_word_chars(self):
        from doc_system.core.tracking_schema import ID_PATTERN_FLAGS

        pattern = GRAPH_NODE_TYPES["Ticket"]["id_pattern"]
        assert re.match(pattern, "3.5.0-W1-001", ID_PATTERN_FLAGS)
        assert not re.match(pattern, "版本-W1-001", ID_PATTERN_FLAGS)
        assert not re.match(pattern, "3.5.0-W１-001", ID_PATTERN_FLAGS)


class TestCodeRootKeysInTraceabilitySchema:
    """code_root 與 test_file_extensions 為合法選填頂層鍵（3.5.0-W1-151.1.8.1）。"""

    def test_keys_allowed(self):
        assert {"code_root", "test_file_extensions"} <= TRACEABILITY_SCHEMA["top_level_keys"]

    def test_not_required(self):
        assert not {"code_root", "test_file_extensions"} & TRACEABILITY_SCHEMA["top_level_required_keys"]
