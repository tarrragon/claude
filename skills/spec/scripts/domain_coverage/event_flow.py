"""事件流標記檢查：FR 段落命中事件流訊號詞者，須在 domain map 通道表有到達類別與級別標定。"""

import re

from .attribution import extract_fr_attribution
from .fr_extract import extract_fr_ids, extract_spec_id, split_fr_sections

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


def _labeled_frs_for_spec(table, spec_id):
    """子表中屬於受檢 spec 的已標定 FR 編號。

    比對鍵為（spec 識別, FR 編號）：明示歸屬他 spec 的 FR 不計入；未歸屬的 FR
    沿用相容語意計給受檢 spec。spec 識別取不到時退回不分 spec 的編號比對。
    """
    if spec_id is None:
        return extract_fr_ids(table)
    attributed, unattributed = extract_fr_attribution(table)
    return attributed.get(spec_id, set()) | unattributed


def check_event_flow_labeling_union(spec_text, map_texts, signal_words=EVENT_FLOW_SIGNAL_WORDS,
                                    spec_path=None):
    """多份 map 版：逐檔取通道章節與到達級別子表，聯集受檢 spec 已標定的 FR 後再比對。"""
    signaled = extract_event_signaled_frs(spec_text, signal_words)
    if not signaled:
        return []
    spec_id = extract_spec_id(spec_text, spec_path)
    labeled = set()
    for text in map_texts:
        table = extract_arrival_level_table(extract_channel_section(text))
        if table:
            labeled |= _labeled_frs_for_spec(table, spec_id)
    return sorted(signaled - labeled)
