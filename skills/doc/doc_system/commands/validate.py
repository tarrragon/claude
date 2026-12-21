"""validate 子命令 — 依 frontmatter subdomain 分派章節 schema 驗證。

目前僅實作 subdomain: data-contract 的驗證（可攜性邊界原則節 / A.1-A.6 /
B.1-B.3 / 適用判準節兩旗標非空）。非 data-contract 文件明確路由至
`/spec validate`，避免誤報。
"""

import argparse
import re
import sys
from pathlib import Path

from doc_system.commands.create import DOC_TYPE_CONFIG, _get_templates_dir
from doc_system.core.file_locator import FileLocator
from doc_system.core.frontmatter_parser import parse_frontmatter
from doc_system.core.tracking_schema import (
    DOC_STATUSES_BY_TYPE,
    EVT_CATEGORIES,
    EVT_REQUIRED_FIELDS,
    NON_DOMAIN_PATHS_FILE,
    SYSTEM_LAYER_FILE,
    LayerNamesFormatError,
    NonDomainPathsFormatError,
    find_domain_id_suffix_problem,
    read_layer_names,
    check_path_pattern_format,
    find_non_domain_path_problems,
    read_non_domain_paths,
    read_path_patterns,
    COMPLETENESS_FIELDS,
    extract_bundle_dependencies,
    find_dangling_bundle_dependencies,
    find_missing_completeness_fields,
    find_missing_path_patterns,
    find_path_pattern_problems,
    find_undeclared_domain_names,
    GRAPH_NODE_TYPES,
    id_pattern_body,
    id_pattern_search,
    ID_PATTERN_FLAGS,
)
from doc_system.core.uc_registry import _extract_structured_flow_steps


# 錨點關鍵字：容忍章節標題的合理變體（如「A.1 表/欄位語意」「A.1：xxx」等），
# 以子字串比對 header 行是否含此關鍵字，不要求完全比對整行標題。
DATA_CONTRACT_ANCHORS: list[tuple[str, str]] = [
    ("可攜性邊界原則", r"可攜性邊界原則"),
    ("A.1", r"A\.1"),
    ("A.2", r"A\.2"),
    ("A.3", r"A\.3"),
    ("A.4", r"A\.4"),
    ("A.5", r"A\.5"),
    ("A.6", r"A\.6"),
    ("B.1", r"B\.1"),
    ("B.2", r"B\.2"),
    ("B.3", r"B\.3"),
    ("適用判準", r"適用判準"),
]

# 適用判準節內兩個必填旗標的表格列關鍵字
FLAG_ROW_KEYWORDS = ["契約文件", "migration 治理"]

# 判定「旗標未填」的佔位符樣式（模板留白），非空但仍視為未填
_PLACEHOLDER_PATTERN = re.compile(r"^\{.*\}$")

# EVT 型別必填 frontmatter 欄位改讀 tracking_schema.EVT_REQUIRED_FIELDS
# （單一 SSOT，見 #99 第三項裁決：完整性集合語意為「欄位必須存在，值可
# 為 null 或 []」）。category 值域讀 tracking_schema.EVT_CATEGORIES
# （建立端定義），本檔不自持；訊息中依字母序列出以保持輸出穩定。
EVENT_VALID_CATEGORIES = tuple(sorted(EVT_CATEGORIES))

# 此 category 的 EVT 允許無 consumer（步驟進行中標記），其餘 category 必有 consumer
EVENT_CATEGORY_WITHOUT_CONSUMER = "process_event"

# UC／SPEC 的全部適用檢查皆因前提不成立而略過時的結束碼（未驗證）。
# 比照 pytest：有 skip 仍為 0，一個測試都沒收集到才回獨立值；0／1／2 已有語意。
EXIT_UNVERIFIED = 3


def _extract_headers(text: str) -> list[str]:
    """取出所有 Markdown 標題行（# 開頭），保留原文供錨點比對。"""
    return [line for line in text.splitlines() if line.lstrip().startswith("#")]


def _find_missing_anchors(headers: list[str]) -> list[str]:
    """回傳未在任何標題行中命中的錨點名稱清單。"""
    missing = []
    for anchor_name, pattern in DATA_CONTRACT_ANCHORS:
        if not any(re.search(pattern, header) for header in headers):
            missing.append(anchor_name)
    return missing


def _extract_section(text: str, section_pattern: str) -> str | None:
    """擷取指定章節標題後、下一個同層或更高層標題前的內容。

    以「適用判準」錨點所在標題行為起點，擷取到下一個 `##` 標題（不含）
    為止；找不到起點時回傳 None。
    """
    lines = text.splitlines()
    start = None
    start_level = None
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("#") and re.search(section_pattern, line):
            start = i
            start_level = len(stripped) - len(stripped.lstrip("#"))
            break
    if start is None:
        return None

    end = len(lines)
    for j in range(start + 1, len(lines)):
        stripped = lines[j].lstrip()
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            if level <= start_level:
                end = j
                break
    return "\n".join(lines[start:end])


def _flag_value_filled(row_line: str) -> bool:
    """判斷「適用判準」表格列的判定欄位是否已填寫（非空、非模板佔位符）。

    row_line 格式：`| 旗標 | 判定 | 理由 |`，取第二個 cell 作為判定欄。
    """
    cells = [cell.strip() for cell in row_line.strip().strip("|").split("|")]
    if len(cells) < 2:
        return False
    judgment = cells[1].strip("*")  # 容忍 **不要** 等強調語法
    if not judgment:
        return False
    return not _PLACEHOLDER_PATTERN.match(judgment)


def _find_empty_flags(applicability_section: str | None) -> list[str]:
    """回傳「適用判準」節中判定欄仍空白/佔位符的旗標名稱清單。"""
    if applicability_section is None:
        # 章節本身缺失時，由 _find_missing_anchors 報告，這裡不重複報
        return []

    empty = []
    for keyword in FLAG_ROW_KEYWORDS:
        row_lines = [
            line
            for line in applicability_section.splitlines()
            if line.strip().startswith("|") and keyword in line
        ]
        if not row_lines:
            empty.append(keyword)
            continue
        if not any(_flag_value_filled(line) for line in row_lines):
            empty.append(keyword)
    return empty


def _validate_data_contract(text: str) -> list[str]:
    """驗證 data-contract 章節 schema，回傳缺失項清單（空清單代表通過）。"""
    headers = _extract_headers(text)
    missing = _find_missing_anchors(headers)

    applicability_section = _extract_section(text, r"適用判準")
    empty_flags = _find_empty_flags(applicability_section)
    missing.extend(f"適用判準旗標未填：{name}" for name in empty_flags)

    return missing


def _validate_event(frontmatter: dict) -> list[str]:
    """驗證 EVT frontmatter，回傳缺失項清單（空清單代表通過）。

    完整性（欄位存在）與值非空是兩條獨立規則（#99 第三項裁決）：
    `find_missing_completeness_fields` 只判斷欄位是否存在，id/name/
    canonical_name/category 這四個識別/顯示欄位額外要求值非空——這是
    EVT 型別的附加規則，不屬圖譜 schema 的通用完整性語意（該語意允許
    FlowStep 等型別的欄位為 null/[]）。producers 對所有 category 必填；
    consumers 依 category 分流（依 tracking_schema.EVT_CATEGORIES 定義）：
    domain_event 必填，process_event 允許為空或缺鍵。缺必填端代表事件的
    發送方或接收方未被記錄，交叉驗證正是為了在文件層攔截這類缺口。
    """
    missing: list[str] = []

    missing_fields = find_missing_completeness_fields(EVT_REQUIRED_FIELDS, frontmatter)
    missing.extend(f"缺少必填欄位: {field}" for field in sorted(missing_fields))

    empty_fields = sorted(
        field
        for field in EVT_REQUIRED_FIELDS - missing_fields
        if not frontmatter.get(field)
    )
    missing.extend(f"必填欄位值不可為空: {field}" for field in empty_fields)

    category = frontmatter.get("category")
    if category and category not in EVENT_VALID_CATEGORIES:
        missing.append(
            f"category 值不合法: {category}（須為 {' 或 '.join(EVENT_VALID_CATEGORIES)}）"
        )

    status_problem = _status_domain_problem("EVT", frontmatter)
    if status_problem:
        missing.append(status_problem)

    if not frontmatter.get("producers"):
        missing.append("缺少 producer：EVT 必須至少一個 producer")
    if category != EVENT_CATEGORY_WITHOUT_CONSUMER and not frontmatter.get("consumers"):
        missing.append("缺少 consumer：EVT 必須至少一個 consumer")

    return missing


def _missing_field_messages(node_type: str, entry: dict) -> list[str]:
    """依 COMPLETENESS_FIELDS[node_type] 回傳缺漏欄位訊息（鍵存在即算齊全，null／[] 合法）。"""
    missing = find_missing_completeness_fields(COMPLETENESS_FIELDS[node_type], entry)
    return [f"缺少必填欄位: {field}" for field in sorted(missing)]


def _status_domain_problem(doc_type: str, frontmatter: dict) -> str | None:
    """status 不在該型別值域時回傳訊息，否則 None。

    缺鍵由完整性檢查負責（此處不報）；值為 null 視為欄位存在但未填，
    與完整性語意一致，放行。空字串、大小寫不符等任何非 null 的越域值皆報錯。
    """
    value = frontmatter.get("status")
    allowed = DOC_STATUSES_BY_TYPE[doc_type]
    if value is None or value in allowed:
        return None
    return f"status 值不合法: {value!r}（{doc_type} 須為 {' / '.join(allowed)}）"


_DOC_ID_PREFIX_NODE_TYPES = {"PROP-": "PROP", "SPEC-": "SPEC", "UC-": "UC"}


def _fail_on_missing_completeness(doc_id: str, file_path: str, frontmatter: dict) -> None:
    """PROP／SPEC／UC 缺完整性欄位時列出欄位並 exit 1。"""
    prefix = next((p for p in _DOC_ID_PREFIX_NODE_TYPES if doc_id.upper().startswith(p)), None)
    if prefix is None:
        return
    node_type = _DOC_ID_PREFIX_NODE_TYPES[prefix]
    problems = _missing_field_messages(node_type, frontmatter)
    if not problems:
        domain_problem = _status_domain_problem(node_type, frontmatter)
        if domain_problem is None:
            return
        print(f"驗證失敗: {doc_id} status 不在值域內")
        print(f"  - {file_path}: {domain_problem}")
        sys.exit(1)
    print(f"驗證失敗: {doc_id} 缺少完整性欄位")
    for item in problems:
        print(f"  - {file_path}: {item}")
    sys.exit(1)


def _find_flowstep_missing_fields(steps: list) -> list[str]:
    """FlowStep 缺 FLOWSTEP_REQUIRED_FIELDS 欄位的位置描述（空清單代表通過）。"""
    problems: list[str] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        label = f"flow[{step.get('id', f'#{index}')}]"
        problems.extend(f"{label}: {msg}" for msg in _missing_field_messages("FlowStep", step))
    return problems


def _fail_on_flowstep_completeness(doc_id: str, file_path: str) -> None:
    """UC 結構化 flow 區塊的步驟缺必填欄位時列出位置並 exit 1。"""
    if not doc_id.upper().startswith("UC-"):
        return
    problems = _find_flowstep_missing_fields(_read_flow_steps(file_path))
    if not problems:
        return
    print(f"驗證失敗: {doc_id} 的 flow 步驟缺少必填欄位")
    for item in problems:
        print(f"  - {file_path}: {item}")
    sys.exit(1)


def _execute_event_validation(project_root: str, doc_id: str) -> None:
    """EVT 型別的 validate 分派路徑（獨立於 data-contract 的章節錨點驗證）。"""
    file_path_str = FileLocator(project_root).find_event(doc_id)
    if file_path_str is None:
        print(f"找不到文件: {doc_id}")
        sys.exit(2)
    file_path = Path(file_path_str)

    frontmatter = parse_frontmatter(str(file_path))
    if frontmatter is None:
        print(f"無法解析 frontmatter: {file_path}")
        sys.exit(2)

    missing = _validate_event(frontmatter)
    if not missing:
        print(f"通過: {doc_id} 符合 EVT schema")
        sys.exit(0)

    print(f"驗證失敗: {doc_id} 缺少以下項目")
    for item in missing:
        print(f"  - {item}")
    sys.exit(1)


def _iter_bundle_carriers(project_root: str) -> list[tuple[Path, dict]]:
    """所有帶 id 的 domain-map 載體，依序回傳 (路徑, frontmatter)；同 id 的多份不合併。"""
    root = Path(project_root)
    paths = [root / "docs" / "domain-map.md", *sorted(root.glob("docs/spec/*/domain-map.md"))]
    carriers: list[tuple[Path, dict]] = []
    for path in paths:
        if not path.is_file():
            continue
        frontmatter = parse_frontmatter(str(path))
        if frontmatter and frontmatter.get("id"):
            carriers.append((path, frontmatter))
    return carriers


def _scan_domain_bundles(project_root: str) -> dict[str, tuple[Path, dict]]:
    """掃描所有 domain-map 檔，回傳 bundle id → (實際載體路徑, frontmatter)。"""
    return {str(fm["id"]): (path, fm) for path, fm in _iter_bundle_carriers(project_root)}


def _domain_suffix_problems(carriers: list[tuple[Path, dict]]) -> list[str]:
    """domain 缺席、為空或不等於 id 後綴的載體，含檔案位置。"""
    found = [(path, find_domain_id_suffix_problem(str(fm["id"]), fm.get("domain"))) for path, fm in carriers]
    return [f"{path}: {msg}" for path, msg in found if msg]


def _load_domain_bundles(project_root: str) -> dict[str, dict]:
    """回傳 bundle id → frontmatter。"""
    return {bid: fm for bid, (_, fm) in _scan_domain_bundles(project_root).items()}


def _find_duplicate_domains(project_root: str) -> dict[str, list[Path]]:
    """回傳 domain 值 → 宣告該值的 bundle 載體路徑（僅含出現兩次以上者）。"""
    by_domain: dict[str, list[Path]] = {}
    for path, fm in _iter_bundle_carriers(project_root):
        if fm.get("domain"):
            by_domain.setdefault(str(fm["domain"]), []).append(path)
    return {d: paths for d, paths in by_domain.items() if len(paths) > 1}


def _format_duplicate_domain(domain: str, paths: list[Path]) -> str:
    return f"domain {domain!r} 被多份 DomainBundle 宣告: " + "、".join(str(p) for p in paths)


def _find_reachable_cycles(graph: dict[str, list[str]], start: str) -> list[list[str]]:
    """自 start 深度優先走訪，回傳遇到的環（每個環為首尾同節點的路徑）。

    只沿 graph 內存在的節點走；指向不存在節點的邊不屬於環，由其他檢查負責。
    """
    cycles: list[list[str]] = []
    done: set[str] = set()

    def visit(node: str, trail: list[str]) -> None:
        if node in trail:
            cycles.append(trail[trail.index(node):] + [node])
            return
        if node in done or node not in graph:
            return
        for target in graph[node]:
            visit(target, trail + [node])
        done.add(node)

    visit(start, [])
    return cycles


def _find_bundle_dependency_cycles(bundles: dict[str, dict], doc_id: str) -> list[str]:
    """回傳自 doc_id 可達的 depends_on_bundles 成環路徑（空清單代表通過）。"""
    graph = {bid: extract_bundle_dependencies(fm) for bid, fm in bundles.items()}
    return [" -> ".join(cycle) for cycle in _find_reachable_cycles(graph, doc_id)]


DOMAIN_MAP_SECTION7_PATTERN = r"^#{2}\s+7[.\s]"
SPEC_SUBHEADING_PATTERN = re.compile(rf"^###\s+(?P<spec_id>{id_pattern_search('SPEC')})", ID_PATTERN_FLAGS)
LEGACY_SECTION7_HINT = (
    "提示: {doc_id} 的 §7 沒有任何 SPEC 子標題，視為舊結構（範本 2.4.0 以前），略過 source_specs 比對。"
    "遷移：把 §7 單表拆成每個 spec 一組 '### SPEC-xxx' 子標題，FR 列依各 spec 原文歸屬（見 CHANGELOG 2.89.0）"
)


def _extract_section7_specs(text: str) -> set[str]:
    """取出 §7 下 '### SPEC-NNN' 子標題的 spec 集合；無 §7 回傳空集合。"""
    section = _extract_section(text, DOMAIN_MAP_SECTION7_PATTERN) or ""
    found = (SPEC_SUBHEADING_PATTERN.match(line) for line in section.splitlines())
    return {m.group("spec_id") for m in found if m}


def _find_source_specs_mismatch(path: Path, frontmatter: dict) -> tuple[list[str], bool]:
    """比對 §7 子標題 spec 集合與 source_specs，回傳（差集描述, 是否舊結構）。

    §7 無任何 SPEC 子標題視為舊結構（不報錯）；判定本身失敗落在報錯側。
    """
    try:
        declared = set(_as_name_list(frontmatter.get("source_specs")))
        text = path.read_text(encoding="utf-8")
        in_section7 = _extract_section7_specs(text)
        has_section7 = _extract_section(text, DOMAIN_MAP_SECTION7_PATTERN) is not None
    except Exception as exc:
        sys.stderr.write(f"[validate] §7 判定失敗 {path}: {exc!r}\n")
        return [f"無法判定 §7 結構: {exc!r}"], False
    if not in_section7 and has_section7:
        return [], True
    problems = []
    if declared - in_section7:
        problems.append(f"source_specs 有但 §7 無: {', '.join(sorted(declared - in_section7))}")
    if in_section7 - declared:
        problems.append(f"§7 有但 source_specs 無: {', '.join(sorted(in_section7 - declared))}")
    return problems, False


def _execute_domain_bundle_validation(project_root: str, doc_id: str) -> None:
    """DomainBundle 的 validate 分派路徑：depends_on_bundles 出邊目標須存在且不成環。"""
    bundles = _load_domain_bundles(project_root)
    if doc_id not in bundles:
        print(f"找不到文件: {doc_id}")
        sys.exit(2)

    targets = find_dangling_bundle_dependencies(bundles).get(doc_id, [])
    cycles = _find_bundle_dependency_cycles(bundles, doc_id)
    path_problems = _collect_path_pattern_problems(project_root, bundles, doc_id)
    own_path = _scan_domain_bundles(project_root)[doc_id][0]
    duplicates = [
        _format_duplicate_domain(d, paths)
        for d, paths in _find_duplicate_domains(project_root).items()
        if own_path in paths
    ]
    spec_problems, is_legacy = _find_source_specs_mismatch(own_path, bundles[doc_id])
    if is_legacy:
        print(LEGACY_SECTION7_HINT.format(doc_id=doc_id))
    missing = _missing_field_messages("DomainBundle", bundles[doc_id])
    suffix_problems = _domain_suffix_problems([(own_path, bundles[doc_id])])
    if not (targets or cycles or path_problems or duplicates or spec_problems or missing or suffix_problems):
        print(f"通過: {doc_id} 的 depends_on_bundles 出邊、path_patterns、domain 唯一性、domain 與 id 後綴與 source_specs 皆有效")
        sys.exit(0)

    if suffix_problems:
        print(f"驗證失敗: {doc_id} 的 domain 與 id 後綴不符")
        for item in suffix_problems:
            print(f"  - {item}")

    if missing:
        print(f"驗證失敗: {doc_id} 缺少完整性欄位")
        for item in missing:
            print(f"  - {item}")

    if spec_problems:
        print(f"驗證失敗: {doc_id} 的 source_specs 與 §7 子標題集合不一致")
        for item in spec_problems:
            print(f"  - {item}")

    if duplicates:
        print(f"驗證失敗: {doc_id} 的 domain 與其他 DomainBundle 重複")
        for item in duplicates:
            print(f"  - {item}")

    if cycles:
        print(f"驗證失敗: {doc_id} 的 depends_on_bundles 成環")
        for item in cycles:
            print(f"  - {item}")
    if targets:
        print(f"驗證失敗: {doc_id} 的 depends_on_bundles 指向不存在的 bundle")
        for target in targets:
            print(f"  - {target}")
    if path_problems:
        print(f"驗證失敗: {doc_id} 的 path_patterns 無效")
        for item in path_problems:
            print(f"  - {item}")
    sys.exit(1)


def _collect_path_pattern_problems(project_root: str, bundles: dict[str, dict], doc_id: str) -> list[str]:
    """回傳該 bundle 的 path_patterns 問題（格式、重複、路徑不存在），含檔案位置。"""
    root = Path(project_root)
    frontmatter = bundles[doc_id]
    location = str(_scan_domain_bundles(project_root)[doc_id][0])
    problems = find_path_pattern_problems(bundles).get(doc_id, [])
    missing = find_missing_path_patterns(frontmatter, lambda v: _path_matches_kind(root, v))
    problems += [f"path_patterns 值 {v!r}: 專案根目錄下不存在對應的目錄或檔案" for v in missing]
    return [f"{location}: {item}" for item in problems]


def _path_matches_kind(root: Path, pattern: str) -> bool:
    """`/` 結尾的前綴須為目錄，否則須為檔案。"""
    target = root / pattern
    return target.is_dir() if pattern.endswith("/") else target.is_file()


def _collect_all_path_problems(project_root: str) -> list[str]:
    """全部 DomainBundle 的 path_patterns 問題，加上非 domain 路徑清單檔的問題。"""
    root = Path(project_root)
    scanned = _scan_domain_bundles(project_root)
    bundles = {bid: fm for bid, (_, fm) in scanned.items()}
    problems = []
    for bid in bundles:
        problems += _collect_path_pattern_problems(project_root, bundles, bid)
    bundle_patterns = {
        bid: raw for bid, fm in bundles.items() if isinstance(raw := read_path_patterns(fm), list)
    }
    location = str(root / NON_DOMAIN_PATHS_FILE)
    try:
        values = read_non_domain_paths(root)
    except NonDomainPathsFormatError as exc:
        return problems + [f"{location}: {exc}"]
    if values is None:
        return problems
    found = find_non_domain_path_problems(values, bundle_patterns)
    found += [
        f"non_domain_path_patterns 值 {v!r}: 專案根目錄下不存在對應的目錄或檔案"
        for v in values
        if isinstance(v, str) and check_path_pattern_format(v) is None and not _path_matches_kind(root, v)
    ]
    return problems + [f"{location}: {item}" for item in found]


def _collect_layer_names_problems(project_root: str) -> list[str]:
    """系統層檔 layer_names 存在但不是字串清單的問題（缺席為合法的未宣告，不報）。"""
    try:
        read_layer_names(project_root)
    except LayerNamesFormatError as exc:
        return [f"{Path(project_root) / SYSTEM_LAYER_FILE}: {exc}"]
    return []


def execute_paths(args: argparse.Namespace) -> None:
    """doc validate-paths：一次檢查全部 path_patterns 與非 domain 路徑清單檔（供 CI）。"""
    project_root = FileLocator.get_project_root()
    duplicates = [
        _format_duplicate_domain(d, paths) for d, paths in _find_duplicate_domains(project_root).items()
    ]
    suffix_problems = _domain_suffix_problems(_iter_bundle_carriers(project_root))
    problems = duplicates + suffix_problems + _collect_layer_names_problems(project_root)
    problems += _collect_all_path_problems(project_root)
    if not problems:
        print("通過: 全部 path_patterns、非 domain 路徑清單、domain 唯一性、domain 與 id 後綴與 layer_names 皆有效")
        sys.exit(0)
    print("驗證失敗: path_patterns／非 domain 路徑清單／domain 唯一性／domain 與 id 後綴／layer_names 無效")
    for item in problems:
        print(f"  - {item}")
    sys.exit(1)


def _as_name_list(value) -> list[str]:
    """frontmatter／flow 欄位值正規化為字串清單（缺失或 None 為空）。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


def _collect_domain_references(doc_id: str, file_path: str, frontmatter: dict) -> list[tuple[str, str]]:
    """回傳文件內的 (欄位位置, domain 名稱) 引用；僅 UC 與 SPEC 帶此類欄位。"""
    prefix = doc_id.upper()
    if prefix.startswith("SPEC-"):
        names = _as_name_list(frontmatter.get("depends_on_domains"))
        return [("depends_on_domains", name) for name in names]
    if prefix.startswith("UC-"):
        with open(file_path, encoding="utf-8") as f:
            steps = _extract_structured_flow_steps(f.read().splitlines()) or []
        return [
            (f"flow[{step.get('id')}].traverses", name)
            for step in steps
            if isinstance(step, dict)
            for name in _as_name_list(step.get("traverses"))
        ]
    return []


def _declared_domains(project_root: str) -> set[str]:
    """所有 DomainBundle 宣告的 domain 名稱；空集合代表語料沒有宣告來源。"""
    return {
        str(fm["domain"]) for fm in _load_domain_bundles(project_root).values() if fm.get("domain")
    }


def _find_undeclared_domain_references(
    project_root: str, doc_id: str, file_path: str, frontmatter: dict
) -> list[str]:
    """回傳未被任何 DomainBundle 宣告的 domain 引用（空清單代表通過）。

    語料沒有任何 DomainBundle 時不檢查（舊版語料沒有宣告來源可比對）。
    """
    declared = _declared_domains(project_root)
    if not declared:
        return []
    references = _collect_domain_references(doc_id, file_path, frontmatter)
    undeclared = set(find_undeclared_domain_names([name for _, name in references], declared))
    return [
        f"{file_path}: {location} 值 {name!r} 不是已宣告的 domain"
        for location, name in references
        if name in undeclared
    ]


def _fail_on_undeclared_domains(project_root: str, doc_id: str, file_path: str, frontmatter: dict) -> None:
    """有未宣告的 domain 引用時列出位置並 exit 1。"""
    problems = _find_undeclared_domain_references(project_root, doc_id, file_path, frontmatter)
    if not problems:
        return
    print(f"驗證失敗: {doc_id} 引用了未宣告的 domain（須為 DomainBundle 的 domain）")
    for item in problems:
        print(f"  - {item}")
    sys.exit(1)


def _read_flow_steps(file_path: str) -> list:
    """讀取 UC 結構化 flow 區塊的步驟；沒有 flow 區塊回傳空清單。"""
    with open(file_path, encoding="utf-8") as f:
        return _extract_structured_flow_steps(f.read().splitlines()) or []


def _find_flow_order_problems(steps: list) -> list[str]:
    """主線步驟（branch_from 為空）的 next 須等於清單中下一個主線步驟（末步為空）。

    分支步的 next 不受限。回傳問題描述清單（空清單代表通過）。
    """
    mainline = [s for s in steps if isinstance(s, dict) and not s.get("branch_from")]
    problems: list[str] = []
    for index, step in enumerate(mainline):
        expected = [str(mainline[index + 1].get("id"))] if index + 1 < len(mainline) else []
        actual = _as_name_list(step.get("next"))
        if actual != expected:
            unfilled = [v for v in actual if "{" in v and "}" in v]
            hint = f"；含未填的佔位符 {unfilled}，請填入實際步驟 id" if unfilled else ""
            problems.append(f"flow[{step.get('id')}].next 為 {actual}，依清單順序應為 {expected}{hint}")
    return problems


def _find_branch_from_problems(steps: list) -> list[str]:
    """branch_from 須指向 flow 內存在的其他步驟，且沿 branch_from 不成環。

    回傳問題描述清單（空清單代表通過）；自指與成環分開描述。
    """
    dict_steps = [s for s in steps if isinstance(s, dict)]
    ids = {str(s.get("id")) for s in dict_steps}
    graph: dict[str, list[str]] = {}
    problems: list[str] = []
    for step in dict_steps:
        step_id, parent = str(step.get("id")), step.get("branch_from")
        if not parent:
            continue
        location = f"flow[{step_id}].branch_from"
        if str(parent) == step_id:
            problems.append(f"{location} 自指（{step_id}）")
        elif str(parent) not in ids:
            problems.append(f"{location} 指向不存在的步驟 {str(parent)!r}")
        else:
            graph[step_id] = [str(parent)]
    reported: set[frozenset] = set()
    for step_id in graph:
        for cycle in _find_reachable_cycles(graph, step_id):
            if frozenset(cycle) not in reported:
                reported.add(frozenset(cycle))
                problems.append("branch_from 成環：" + " -> ".join(cycle))
    return problems


def _fail_on_branch_from_structure(doc_id: str, file_path: str) -> None:
    """UC 結構化 flow 區塊 branch_from 懸空、自指或成環時列出位置並 exit 1。"""
    if not doc_id.upper().startswith("UC-"):
        return
    problems = _find_branch_from_problems(_read_flow_steps(file_path))
    if not problems:
        return
    print(f"驗證失敗: {doc_id} 的 branch_from 結構無效")
    for item in problems:
        print(f"  - {file_path}: {item}")
    sys.exit(1)


def _fail_on_flow_order(doc_id: str, file_path: str) -> None:
    """UC 結構化 flow 區塊主線 next 與清單順序不一致時列出位置並 exit 1。"""
    if not doc_id.upper().startswith("UC-"):
        return
    problems = _find_flow_order_problems(_read_flow_steps(file_path))
    if not problems:
        return
    print(f"驗證失敗: {doc_id} 主線 next 與 flow 清單順序不一致")
    for item in problems:
        print(f"  - {file_path}: {item}")
    sys.exit(1)


def _report_non_data_contract_pass(project_root: str, doc_id: str, file_path: str, subdomain) -> bool:
    """非 data-contract 文件通過時：依文件型別列出實際執行的檢查，再列略過與不適用項。

    「通過」只列真正檢查過內容的項目；前提不成立而未檢查的項目列為「略過」。
    只有 SPEC 印 /spec validate 路由提示，UC 與其他型別都不印。

    回傳是否至少有一項適用檢查被執行；UC／SPEC 的適用檢查全部略過時回傳 False，
    由呼叫端以 EXIT_UNVERIFIED 結束。其他型別本來就沒有適用檢查，回傳 True 維持 exit 0。
    """
    prefix = doc_id.upper()
    is_uc, is_spec = prefix.startswith("UC-"), prefix.startswith("SPEC-")
    if not (is_uc or is_spec):
        print(f"通過: {doc_id} 沒有適用的檢查（doc validate 的內容檢查僅涵蓋 UC／SPEC／EVT／DOMAIN-MAP）")
        return True
    field = "flow 的 traverses" if is_uc else "depends_on_domains"
    passed: list[str] = []
    skipped: list[str] = []
    if _declared_domains(project_root):
        passed.append(f"domain 引用宣告（{field}）")
    else:
        skipped.append(f"未驗證：無 domain map，domain 引用宣告（{field}）：語料沒有 DomainBundle，無宣告來源可比對")
    if is_uc:
        if _read_flow_steps(file_path):
            passed += ["flow branch_from 結構", "flow 主線 next 與清單順序"]
        else:
            skipped.append("flow branch_from 結構、主線 next 順序：文件沒有結構化 flow 區塊")
    print(f"已執行的檢查: {doc_id}")
    for item in passed:
        print(f"通過: {item}")
    for item in skipped:
        print(f"略過: {item}")
    if not passed:
        print(f"未驗證: {doc_id} 沒有任何適用檢查被執行（全部略過），exit {EXIT_UNVERIFIED}；前提成立後重跑")
    if is_uc:
        print("不適用: data-contract 章節 schema（僅適用 subdomain 為 data-contract 的 SPEC）")
        return bool(passed)
    print(f"不適用: UC flow 檢查（僅適用 UC）；data-contract 章節 schema（subdomain={subdomain!r}）")
    print("SPEC 章節驗證請用 /spec validate")
    return bool(passed)


def execute(args: argparse.Namespace) -> None:
    """依 frontmatter subdomain 分派章節 schema 驗證。"""
    doc_id = args.doc_id
    project_root = FileLocator.get_project_root()

    if doc_id.startswith("DOMAIN-MAP-"):
        _execute_domain_bundle_validation(project_root, doc_id)
        return

    if doc_id.upper().startswith("EVT-"):
        _execute_event_validation(project_root, doc_id)
        return

    locator = FileLocator(project_root)

    file_path = locator.resolve_file(doc_id)
    if file_path is None:
        print(f"找不到文件: {doc_id}")
        sys.exit(2)

    frontmatter = parse_frontmatter(file_path)
    if frontmatter is None:
        print(f"無法解析 frontmatter: {file_path}")
        sys.exit(2)

    _fail_on_missing_completeness(doc_id, file_path, frontmatter)
    _fail_on_flowstep_completeness(doc_id, file_path)
    _fail_on_undeclared_domains(project_root, doc_id, file_path, frontmatter)
    _fail_on_branch_from_structure(doc_id, file_path)
    _fail_on_flow_order(doc_id, file_path)

    subdomain = frontmatter.get("subdomain")
    if subdomain != "data-contract":
        verified = _report_non_data_contract_pass(project_root, doc_id, file_path, subdomain)
        sys.exit(0 if verified else EXIT_UNVERIFIED)

    with open(file_path, encoding="utf-8-sig") as f:
        text = f.read()

    missing = _validate_data_contract(text)
    if not missing:
        print(f"通過: {doc_id} 符合 data-contract 章節 schema")
        sys.exit(0)

    print(f"驗證失敗: {doc_id} 缺少以下項目")
    for item in missing:
        print(f"  - {item}")
    sys.exit(1)


def _unique_prefix_targets() -> list[tuple[str, str]]:
    """從 DOC_TYPE_CONFIG 取出去重後的 (target_dir, id_prefix) 組合。

    多個 doc type 可能共用同一 target_dir + id_prefix（如 spec 與
    data-contract 皆為 docs/spec + SPEC），去重避免重複掃描同一檔案。
    """
    seen: set[tuple[str, str]] = set()
    for config in DOC_TYPE_CONFIG.values():
        seen.add((config["target_dir"], config["id_prefix"]))
    return sorted(seen)


# 無對應模板的固定命名文件（doc SKILL.md 直接指名路徑，非透過模板 cp 建立）。
# 純模板推導機制對這類檔案天生盲區——沒有模板可推導，必須顯式宣告。
# 新增固定命名文件且無模板時，於此補上檔名（見 doc SKILL.md 文件類型定義）。
_NON_TEMPLATE_FIXED_NAME_EXEMPTIONS: set[str] = {
    "uc-numbering-convention.md",  # doc SKILL.md 指名 docs/spec/uc-numbering-convention.md
}


def _fixed_name_exemptions() -> set[str]:
    """回傳框架約定的固定命名文件檔名清單（豁免檔名慣例檢查）。

    兩個來源聯集：
    1. `templates/` 下 `*-template.md` 命名推導——模板檔 `{name}-template.md`
       對應的固定命名文件即為 `{name}.md`（如 `component-library-spec-template.md`
       -> `component-library-spec.md`、`domain-map-template.md` -> `domain-map.md`）。
       不限 `*-spec-template.md`，涵蓋所有模板類型（DomainMap 等非 spec 命名文件）。
    2. `_NON_TEMPLATE_FIXED_NAME_EXEMPTIONS` 顯式清單——涵蓋無對應模板、
       純模板推導機制天生盲區的固定命名文件（如 uc-numbering-convention.md）。

    不另手維護一份完整獨立名單，避免重演配號器 allowlist 判準與成員脫節
    問題（見 ARCH-BAL-003）；顯式清單僅補模板推導覆蓋不到的缺口。

    這類文件由 doc SKILL.md 明文指示以 `cp` 建立或直接指名路徑（非透過
    `doc create` 配號流程），且被其他 SKILL.md（如 version-bootstrap）直接
    以固定路徑引用，因此刻意不進 `{PREFIX}-{數字}` 編號空間。
    """
    templates_dir = _get_templates_dir()
    exemptions = set(_NON_TEMPLATE_FIXED_NAME_EXEMPTIONS)

    if not templates_dir.is_dir():
        return exemptions

    for template_file in templates_dir.glob("*-template.md"):
        fixed_name = template_file.name.removesuffix("-template.md") + ".md"
        exemptions.add(fixed_name)
    return exemptions


def _filename_id_regex(node_type: str) -> re.Pattern[str]:
    """檔名開頭的 ID 判定正則：ID 本體取自 GRAPH_NODE_TYPES 的 id_pattern，其後須接 `-` 或結尾。"""
    return re.compile(rf"^(?P<doc_id>{id_pattern_body(node_type)})(?:-|$)", ID_PATTERN_FLAGS)


_UNESCAPED_SLASH = re.compile(r"(?<!\^)/")


def _carrier_dir_regexes(node_type: str) -> list[re.Pattern[str]] | None:
    """各 carrier_path_patterns 的「目錄部分」正則（去掉最後一段檔名）。

    carrier 的檔名段（含 README 排除、ID 前綴）正是本命令要檢查的對象，
    只用目錄部分決定範圍，檔名壞的 carrier 內檔案才不會被範圍判定放過。
    切點為最後一個不在字元類 `[^/]` 內的 `/`。

    回傳 None 代表「取不到範圍資訊」，呼叫端須退回改動前的行為（全部檢查）：
    型別沒有 carrier_path_patterns（缺鍵或空清單），或任一 pattern 沒有目錄
    切點。理由：範圍限縮是收窄檢查，資訊不足時寧可多檢查，也不讓檔名檢查
    靜默失效；視為根目錄範圍則會把 docs/ 下所有檔案跳過，同樣是靜默失效。
    """
    patterns = [e["pattern"] for e in GRAPH_NODE_TYPES[node_type].get("carrier_path_patterns", [])]
    if not patterns:
        return None
    regexes = []
    for pattern in patterns:
        cuts = [m.start() for m in _UNESCAPED_SLASH.finditer(pattern)]
        if not cuts:
            return None
        regexes.append(re.compile(pattern[: cuts[-1]] + "$", ID_PATTERN_FLAGS))
    return regexes


def _in_carrier_scope(project_root: Path, item: Path, regexes: list[re.Pattern[str]] | None) -> bool:
    """檔案所在目錄是否落在該型別任一 carrier 路徑的目錄範圍內；regexes 為 None 時一律在範圍內。"""
    if regexes is None:
        return True
    parent = item.relative_to(project_root).parent.as_posix()
    return any(r.match(parent) for r in regexes)


def _check_filename_conventions(project_root: Path) -> tuple[list[str], list[str]]:
    """掃描各 doc type 目錄，回傳 (違規訊息清單, 已豁免檔案清單)。

    檔名須以該型別合法 ID 開頭（格式取自 tracking_schema 的 id_pattern，
    含 EVT 這類分 domain 編號），否則配號掃描與 ID 查找都看不到該檔，
    可能導致號碼重複配發（曾於下游專案發生）。本檢查讓這類檔案顯性化：
    - 檔名開頭不是合法 ID -> 違規（框架約定固定命名文件除外）
    - 檔名開頭的 ID 與 frontmatter id 不一致 -> 違規

    違規訊息只寫判定結果與所用格式，不推測成因（tarrragon/claude#98）。
    豁免項不可靜默略過（本命令存在的理由正是防止靜默盲區），故以第二個
    回傳值顯性回報，由呼叫端以 INFO 級列出。
    """
    violations: list[str] = []
    exempted: list[str] = []
    fixed_name_exemptions = _fixed_name_exemptions()

    for target_dir_rel, prefix in _unique_prefix_targets():
        target_dir = Path(project_root) / target_dir_rel
        if not target_dir.exists():
            continue

        pattern = _filename_id_regex(prefix)
        carrier_dirs = _carrier_dir_regexes(prefix)
        for item in sorted(target_dir.rglob("*.md")):
            if item.name.endswith("-template.md"):
                continue
            if not _in_carrier_scope(Path(project_root), item, carrier_dirs):
                continue

            match = pattern.match(item.stem)
            if match is None:
                if item.name in fixed_name_exemptions:
                    exempted.append(str(item))
                    continue
                violations.append(
                    f"檔名開頭不是合法 {prefix} ID: {item} "
                    f"（{prefix} 的 id_pattern：{GRAPH_NODE_TYPES[prefix]['id_pattern']}）"
                )
                continue

            frontmatter = parse_frontmatter(str(item))
            if frontmatter is None:
                continue
            frontmatter_id = frontmatter.get("id")
            filename_id = match.group("doc_id")
            if frontmatter_id and str(frontmatter_id) != filename_id:
                violations.append(
                    f"frontmatter id 與檔名不一致: {item} "
                    f"（檔名={filename_id}, frontmatter.id={frontmatter_id}）"
                )

    return violations, exempted


def execute_filenames(args: argparse.Namespace) -> None:
    """掃描 doc type 目錄，驗證檔名慣例與 frontmatter id 一致性。"""
    project_root = FileLocator.get_project_root()
    violations, exempted = _check_filename_conventions(project_root)

    if exempted:
        print(f"INFO: 已豁免 {len(exempted)} 項（框架約定固定命名文件）")
        for item in exempted:
            print(f"  - {item}")

    if not violations:
        print("通過: 所有文件檔名以合法 ID 開頭（格式取自 id_pattern）")
        sys.exit(0)

    print("驗證失敗: 發現檔名慣例違規")
    for item in violations:
        print(f"  - {item}")
    sys.exit(1)
