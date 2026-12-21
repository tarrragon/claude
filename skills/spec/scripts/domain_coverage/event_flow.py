"""事件流標記檢查：FR 段落命中事件流訊號詞者，須在 domain map 通道表有到達類別與級別標定。"""

import re
import sys
from typing import NamedTuple

from .attribution import _line_fr_owners, extract_fr_attribution
from .fr_extract import extract_spec_id, split_fr_sections
from .map_locate import _parse_source_specs

# 事件流訊號詞：與 /spec validate Layer 2 維度 5「資源競爭」共用單一常數，避免
# Layer 1 腳本檢核與 Layer 2 語意維度各自維護清單而漂移（SKILL.md 維度 5 掃描說明）。
EVENT_FLOW_SIGNAL_WORDS = (
    "事件", "通知", "提示", "背景", "排程", "佇列", "推送", "webhook", "isolate",
)

# domain map 章節標題比對：以標題文字定位，不依編號（章節編號在既有專案可能已
# 被其他內容佔用，如本專案 docs/domain-map.md 的「## 2.5」已用於他途）。
CHANNEL_SECTION_TITLE_RE = re.compile(r"^(#{1,6})\s*.*通道與協調圖.*$", re.MULTILINE)
ARRIVAL_LEVEL_TABLE_TITLE_RE = re.compile(r"^(#{1,6})\s*.*到達類別與級別.*$", re.MULTILINE)


def extract_event_signaled_frs(spec_text, signal_words=EVENT_FLOW_SIGNAL_WORDS):
    """回傳 spec 中，FR 段落內文命中任一事件流訊號詞的 FR 編號集合（int）。

    段落切分用 fr_extract.split_fr_sections（與 FR 抽取同一份規則），
    避免與 API surface 檢核各自維護一份切段邏輯。
    """
    signaled = set()
    for fr_id, section in split_fr_sections(spec_text):
        lowered = section.lower()
        if any(word.lower() in lowered for word in signal_words):
            signaled.add(int(fr_id.split("-")[1]))
    return signaled


def _extract_section_by_title(text, title_re):
    """依標題文字定位一個章節（不依編號），回傳從該標題到下一個同級或更高階標題前的內容。

    找不到標題時回傳 None。「同級或更高階」判定以 `#` 數決定，使巢狀子節（較深階
    標題）不會被誤判為章節邊界。
    """
    match = title_re.search(text)
    if not match:
        return None
    level = len(match.group(1))
    start = match.start()
    next_heading_re = re.compile(r"^#{1," + str(level) + r"}\s+", re.MULTILINE)
    next_match = next_heading_re.search(text, match.end())
    end = next_match.start() if next_match else len(text)
    return text[start:end]


def extract_channel_section(domain_map_text):
    """定位 domain map 的『通道與協調圖』節（標題文字比對，不依編號）。"""
    return _extract_section_by_title(domain_map_text, CHANNEL_SECTION_TITLE_RE)


def extract_arrival_level_table(channel_section_text):
    """在『通道與協調圖』節內，定位含到達類別與級別欄的『到達類別與級別實例』子節。"""
    if channel_section_text is None:
        return None
    return _extract_section_by_title(channel_section_text, ARRIVAL_LEVEL_TABLE_TITLE_RE)


def has_channel_section(map_texts):
    """任一份 map 含「通道與協調圖」節即為 True；全無代表找不到節（與節內缺標定是不同成因）。"""
    return any(extract_channel_section(text) is not None for text in map_texts)


def check_event_flow_labeling(spec_text, domain_map_text, signal_words=EVENT_FLOW_SIGNAL_WORDS):
    """回傳命中事件流訊號詞、但 domain map 通道表未見對應標定的 FR 編號（排序 list）。

    未命中任何訊號詞的 spec 回傳空 list（維度 5 同形的條件式觸發：無事件流訊號時不檢核）。
    """
    return check_event_flow_labeling_union(spec_text, [domain_map_text], signal_words)


# 到達級別子表的歸屬載體是表格列：範本以「引用來源」欄逐列寫 `SPEC-NNN FR-NN`。
# 子表章節內的散文與標題不計為標定（散文提到 FR 多半是在說明涵蓋關係，不是標定）。
TABLE_ROW_RE = re.compile(r"^\s*\|")


class EventFlowResult(NamedTuple):
    """事件流標定判定：missing＝未標定；unverified＝只出現在無 SPEC id 的列、且 map 服務多個 spec。"""
    missing: list
    unverified: list


def _row_attribution(table):
    """只讀表格列，回傳 ({spec_id: FR 編號集合}, 列內無 SPEC id 的 FR 編號集合)。"""
    attributed, unattributed = {}, set()
    for row in table.splitlines():
        if not TABLE_ROW_RE.match(row):
            continue
        for owner, nums in _line_fr_owners(row, None):
            if owner:
                attributed.setdefault(owner, set()).update(nums)
            else:
                unattributed |= nums
    return attributed, unattributed


def _single_service_owner(map_text, spec_id):
    """map 只服務單一 spec 時回傳該 spec，否則回傳 None（列內無 id 的 FR 無從歸屬）。

    source_specs 單值：該 spec。未宣告（或無法解析）且整檔無任何 SPEC 歸屬：受檢 spec（相容語意）。
    source_specs 多值，或檔內已有任何 SPEC 歸屬而未宣告單值：None。
    """
    declared = _parse_source_specs(map_text)
    if declared and len(declared) == 1:
        return next(iter(declared))
    if not declared and not extract_fr_attribution(map_text)[0]:
        return spec_id
    return None


def _labels_in_map(map_text, spec_id):
    """一份 map 中受檢 spec 的（已標定, 未驗證）FR 編號集合。spec_id 為 None 時不分 spec。"""
    table = extract_arrival_level_table(extract_channel_section(map_text))
    if not table:
        return set(), set()
    attributed, unattributed = _row_attribution(table)
    if spec_id is None:
        return set().union(unattributed, *attributed.values()), set()
    labeled = set(attributed.get(spec_id, set()))
    owner = _single_service_owner(map_text, spec_id)
    if owner == spec_id:
        return labeled | unattributed, set()
    return labeled, (unattributed if owner is None else set())


def _labels_in_spec(spec_text, spec_id):
    """受檢 spec 內「到達類別與級別」指派表標定的 FR 編號（方法論允許標定寫在規格內）。

    表的定位與 map 子表相同（標題字面比對，不需上層「通道與協調圖」節），同一套表格列
    歸屬規則；spec 內的列未寫 SPEC id 時歸受檢 spec，寫他 spec id 的列不計入。
    """
    table = _extract_section_by_title(spec_text, ARRIVAL_LEVEL_TABLE_TITLE_RE)
    if not table:
        return set()
    attributed, unattributed = _row_attribution(table)
    if spec_id is None:
        return set().union(unattributed, *attributed.values())
    return attributed.get(spec_id, set()) | unattributed


def evaluate_event_flow_labeling(spec_text, map_texts, signal_words=EVENT_FLOW_SIGNAL_WORDS, spec_path=None):
    """受檢 spec 內的指派表加多份 map 的到達級別子表，聯集受檢 spec 的標定後比對，回傳 EventFlowResult。

    比對鍵為（spec 識別, FR 編號）。列內無 SPEC id 的 FR，只在 map 服務單一 spec 時計入；
    map 服務多個 spec 時列為未驗證（另段輸出，不併入未標定）。取不到 spec 識別時於 stderr
    印 WARNING，改為不分 spec 比對（仍只讀表格列）。
    """
    signaled = extract_event_signaled_frs(spec_text, signal_words)
    if not signaled:
        return EventFlowResult([], [])
    spec_id = extract_spec_id(spec_text, spec_path)
    if spec_id is None:
        sys.stderr.write("WARNING: 事件流標定檢核取不到 spec 識別（frontmatter id / 檔名 SPEC-NNN），"
                         "改為不分 spec 比對：他 spec 的標定也會消去本 spec 的命中\n")
    labeled, unverified = _labels_in_spec(spec_text, spec_id), set()
    for text in map_texts:
        map_labeled, map_unverified = _labels_in_map(text, spec_id)
        labeled |= map_labeled
        unverified |= map_unverified
    remaining = signaled - labeled
    return EventFlowResult(sorted(remaining - unverified), sorted(remaining & unverified))


def check_event_flow_labeling_union(spec_text, map_texts, signal_words=EVENT_FLOW_SIGNAL_WORDS,
                                    spec_path=None):
    """未標定的 FR 編號（排序 list）；未驗證項見 evaluate_event_flow_labeling。"""
    return evaluate_event_flow_labeling(spec_text, map_texts, signal_words, spec_path).missing
