"""
Ticket 驗證模組

提供 Ticket 格式和欄位驗證功能。
"""
# 防止直接執行此模組
import re
from typing import List, Optional, Tuple, Dict, Any

from .claude_lib_loader import load_claude_lib
from .constants import TICKET_ID_RE
from .cycle_detector import CycleDetector
from .section_locator import extract_h2_section, mask_fenced_lines


def _load_shared_extract_version():
    """取得 `.claude/lib/hook_ticket.extract_version_from_ticket_id`（全專案唯一定義）。"""
    hook_ticket = load_claude_lib("hook_ticket")
    if hook_ticket is None:
        raise ImportError("找不到 .claude/lib/hook_ticket.py：無法取得版本取值函式")
    return hook_ticket.extract_version_from_ticket_id


# 相容入口：舊呼叫端仍由本模組匯入，定義已收斂至 hook_ticket（讀票檔 version 欄位）
extract_version_from_ticket_id = _load_shared_extract_version()


def _load_wave_infix_re():
    """取得 `.claude/lib/ticket_id_pattern.WAVE_INFIX_RE`（ticket ID 解析 SSOT）。"""
    pattern_module = load_claude_lib("ticket_id_pattern")
    if pattern_module is None:
        raise ImportError("找不到 .claude/lib/ticket_id_pattern.py：無法取得 wave 解析常數")
    return pattern_module.WAVE_INFIX_RE


_WAVE_INFIX_RE = _load_wave_infix_re()


def extract_wave_from_ticket_id(ticket_id: str) -> Optional[int]:
    """
    從 Ticket ID 提取 Wave 號（整數）。

    格式：<ticket-id> → 9（以 regex 匹配 -W{num}- 模式）

    Args:
        ticket_id: Ticket ID，格式如 "<ticket-id>"

    Returns:
        Optional[int]: Wave 號整數；格式不符時返回 None

    Examples:
        >>> extract_wave_from_ticket_id("<ticket-id>")
        9
        >>> extract_wave_from_ticket_id("invalid")
        None
    """
    match = _WAVE_INFIX_RE.search(ticket_id or "")
    return int(match.group(1)) if match else None


def validate_ticket_id(ticket_id: str) -> bool:
    """
    驗證 Ticket ID 格式。

    支援無限深度子任務的 Ticket ID 格式驗證。
    使用 Guard Clause 模式快速返回無效情況。

    格式規則:
    - 基本格式: {version}-W{wave}-{seq[.seq...]}
    - 版本: 數字.數字.數字（如 0.31.0）
    - 波次: W 後跟整數（如 W3, W4）
    - 序號: 整數序列，支援無限深度（如 001, 001.1, 001.1.2）
    - 常數: TICKET_ID_PATTERN 定義了完整的正則表達式

    Args:
        ticket_id: 要驗證的 Ticket ID 字串

    Returns:
        bool: 格式是否符合規則

    Raises:
        無，無效輸入返回 False 而非拋出異常

    Examples:
        >>> validate_ticket_id("<ticket-id>")
        True
        >>> validate_ticket_id("<ticket-id>.1")
        True
        >>> validate_ticket_id("<ticket-id>.1.1")
        True
        >>> validate_ticket_id("invalid")
        False
        >>> validate_ticket_id("")
        False
        >>> validate_ticket_id(None)
        False
    """
    # Guard Clause：輸入為空或非字串型
    if not ticket_id or not isinstance(ticket_id, str):
        return False

    # 返回匹配結果（bool 型，使用預編譯的正則避免重複編譯）
    return bool(TICKET_ID_RE.match(ticket_id))


def validate_ticket_fields(
    ticket: dict, required_fields: Optional[List[str]] = None
) -> List[str]:
    """
    驗證 Ticket 必填欄位。

    檢查指定的必填欄位是否存在且不為空。
    非常值型（None、空字串、空容器）都視為缺失。

    演算法:
    1. 若未指定必填欄位，使用預設清單（id、status）
    2. 遍歷所有必填欄位
    3. 使用 ticket.get() 安全取值（不存在時返回 None）
    4. 檢查值是否為「空」：None、""、[]、{}
    5. 若為空，加入缺失清單
    6. 返回缺失欄位清單

    Args:
        ticket: Ticket 資料字典（可能無某些欄位）
        required_fields: 必填欄位名稱清單
                        若為 None，使用預設值 ["id", "status"]

    Returns:
        List[str]: 缺失或為空的欄位名稱清單
                  空列表表示全部必填欄位都存在且有值

    Examples:
        >>> ticket = {"id": "test-001", "status": "pending"}
        >>> missing = validate_ticket_fields(ticket, ["id", "status", "title"])
        >>> "title" in missing
        True
        >>> missing
        ['title']
        >>> validate_ticket_fields(ticket)  # 使用預設欄位
        []
    """
    # Guard Clause：未指定欄位時使用預設值
    if required_fields is None:
        # 預設必填欄位：最基本的識別和狀態資訊
        required_fields = ["id", "status"]

    missing_fields = []

    # 檢查每個必填欄位
    for field in required_fields:
        # 安全取值：不存在的欄位返回 None
        value = ticket.get(field)

        # 判斷是否為「空」：None、空字串、空列表、空字典
        # 這些值都表示欄位未真正填充
        if value is None or value == "" or value == [] or value == {}:
            # 記錄缺失的欄位
            missing_fields.append(field)

    # 返回缺失欄位清單（空表示驗證通過）
    return missing_fields


def validate_ticket_dict(ticket: dict) -> Tuple[bool, List[str]]:
    """
    執行完整的 Ticket 驗證

    驗證 ID 格式和必填欄位。

    Args:
        ticket: Ticket 資料字典

    Returns:
        Tuple[bool, List[str]]: (驗證通過, 錯誤訊息列表)

    Examples:
        >>> ticket = {"id": "<ticket-id>", "status": "pending"}
        >>> passed, errors = validate_ticket_dict(ticket)
        >>> passed
        True
    """
    errors = []

    # 檢查 ID 格式
    ticket_id = ticket.get("id")
    if ticket_id:
        if not validate_ticket_id(ticket_id):
            errors.append(f"Invalid Ticket ID format: {ticket_id}")
    else:
        errors.append("Missing 'id' field")

    # 檢查必填欄位
    missing = validate_ticket_fields(ticket)
    if missing:
        errors.extend([f"Missing field: {field}" for field in missing])

    return len(errors) == 0, errors


def validate_claimable_status(
    ticket_id: str,
    current_status: str
) -> Tuple[bool, Optional[str]]:
    """
    驗證 Ticket 是否可被認領。

    檢查 Ticket 的當前狀態是否允許認領操作。
    - pending: 可認領（未被接手）
    - in_progress: 不可認領（已被接手）
    - completed: 不可認領（已完成）
    - blocked: 可認領（需要重新開始）

    使用 Guard Clause 模式判斷不可認領的狀態。

    Args:
        ticket_id: Ticket ID（用於錯誤訊息）
        current_status: 當前狀態（來自 Ticket 的 status 欄位）

    Returns:
        Tuple[bool, Optional[str]]: (可認領, 錯誤訊息)
        - (True, None): 允許認領（pending 或其他）
        - (False, error_message): 不允許認領且返回原因

    Examples:
        >>> validate_claimable_status("<ticket-id>", "pending")
        (True, None)
        >>> valid, msg = validate_claimable_status("<ticket-id>", "in_progress")
        >>> valid
        False
        >>> msg
        '<ticket-id> 已被接手'
    """
    from .constants import STATUS_IN_PROGRESS, STATUS_COMPLETED

    # Guard Clause 1：已被接手
    if current_status == STATUS_IN_PROGRESS:
        return False, f"{ticket_id} 已被接手"

    # Guard Clause 2：已完成
    if current_status == STATUS_COMPLETED:
        return False, f"{ticket_id} 已完成"

    # 其他狀態（pending、blocked）都允許認領
    return True, None


def validate_completable_status(
    ticket_id: str,
    current_status: str,
    completed_at: Optional[str] = None
) -> Tuple[bool, Optional[str], bool]:
    """
    驗證 Ticket 是否可被標記完成。

    檢查 Ticket 的當前狀態，判斷是否允許完成操作。
    返回三元組 (can_complete, message, is_already_complete)。

    狀態機制:
    - completed: 已完成（返回友好訊息，用於冪等操作）
    - pending: 未認領（阻止，需先 claim）
    - blocked: 被阻塞（阻止，需先解除依賴）
    - in_progress: 可完成

    使用 Guard Clause 模式逐一判斷異常情況。

    Args:
        ticket_id: Ticket ID（用於錯誤訊息和友好訊息）
        current_status: 當前狀態（STATUS_COMPLETED、STATUS_PENDING 等）
        completed_at: 完成時間戳（若狀態為 completed，傳入此值可生成詳細訊息）

    Returns:
        Tuple[bool, Optional[str], bool]: (可完成, 訊息, 已完成標誌)
        - (True, None, False): 允許完成（in_progress）
        - (False, error_message, False): 阻止完成，返回原因
        - (True, friendly_message, True): 已完成（冪等返回）

    Examples:
        >>> validate_completable_status("<ticket-id>", "in_progress")
        (True, None, False)
        >>> can, msg, is_complete = validate_completable_status("<ticket-id>", "completed", "2026-02-01T10:00:00")
        >>> can
        True
        >>> is_complete
        True
        >>> msg
        '<ticket-id> 已完成於 2026-02-01T10:00:00'
    """
    from .constants import STATUS_COMPLETED, STATUS_PENDING, STATUS_BLOCKED

    # Guard Clause 1：已完成的 Ticket
    # 返回友好訊息（實現冪等操作：多次 complete 都返回 0）
    if current_status == STATUS_COMPLETED:
        # 若提供了完成時間，包含在訊息中；否則簡短訊息
        friendly_msg = f"{ticket_id} 已完成於 {completed_at}" if completed_at else f"{ticket_id} 已完成"
        return True, friendly_msg, True

    # Guard Clause 2：未認領的 Ticket
    # 阻止完成，提示用戶先進行 claim 操作
    if current_status == STATUS_PENDING:
        error_msg = f"{ticket_id} 尚未被接手，請先執行 /ticket track claim {ticket_id}"
        return False, error_msg, False

    # Guard Clause 3：被阻塞的 Ticket
    # 阻止完成，提示用戶先解除依賴
    if current_status == STATUS_BLOCKED:
        error_msg = f"{ticket_id} 被阻塞，請先解除阻塞依賴"
        return False, error_msg, False

    # 預設情況：in_progress 可完成
    # 返回成功標誌，無訊息
    return True, None, False


def _is_placeholder(text: str) -> bool:
    """
    判斷文字是否為佔位符。

    判斷策略：
    1. 先剝除所有 HTML 註解。
    2. 再剝除 markdown 分隔符（`---+` 行首行尾獨立一行）。
    3. 剝除純 markdown ATX 子標題行（`#{1,6} 標題文字`），子標題是結構標記
       非實質內容，避免「子標題 + 純佔位符」章節因標題文字殘留而誤判為
       非 placeholder。
    4. 剝除 markdown 表格行（行首行尾為 `|` 的整行）。表格內的 keyword
       屬合法「不適用」/「待辦項目參考」標示（PC-138 / PC-144 共同治本）。
       - 剝除後仍有非表格文字：用 keyword 檢查該文字（表格外的 TODO/TBD/N/A 仍判 placeholder）
       - 剝除後為空且原本有表格：作者寫表格即實質內容，視為非 placeholder
    5. 剩餘內容為空 → placeholder（例如只有 HTML 註解 + 分隔符 + 子標題的空殼章節）。
    6. 剩餘內容含英文佔位符 `(pending)/TBD/TODO/N/A` → placeholder。
    7. 剩餘內容扣掉所有「（待填寫：...）/（必填：...）/（選填：...）/（免填：...）」
       後為空 → placeholder（不論是否還有其他佔位符文字以外的殘留，一律以「扣掉後
       是否為空」為唯一判準，不再有「文字含任一佔位符 pattern 即回 True」的
       獨立判斷——後者對「佔位符 + 真實內容並存」的章節會誤判，觸發
       _replace_or_append_section_content 的 REPLACE 分支把並存的真實內容
       一併丟棄，是資料遺失而非僅視覺殘留）。
    8. 否則非 placeholder（視為已有實質內容）。

    修復重點：`<!--.*?-->` 命中即回 True 會誤判
    「body schema 範本的 Schema 標註註解 + 實質內容」為 placeholder。

    修復重點：HTML 註解剝除後若剩下 markdown 分隔符 `---`
    （ticket body schema 章節間的水平分隔），`_is_placeholder` 原先回傳 False，
    導致空殼章節（只有 schema note + `---`）被放行。

    修復重點（PC-138 / PC-144 治本）：表格 cell 內的 N/A / TODO / TBD
    為合法標示，剝除表格行後再做 keyword 檢查避免誤判。

    此函式與 acceptance_auditor.py 中的同名函式功能一致，
    用於統一驗證邏輯。

    Args:
        text: 要檢查的文字內容

    Returns:
        bool: 若為佔位符格式返回 True，否則返回 False
    """
    if not text or not isinstance(text, str):
        return True

    stripped = text.strip()

    # 空白或僅有換行
    if not stripped:
        return True

    # 剝除所有 HTML 註解後檢視剩餘實質內容
    # （body schema 範本固定含 Schema 標註註解，不應誤判為 placeholder）
    content_no_html = re.sub(r"<!--.*?-->", "", stripped, flags=re.DOTALL).strip()
    if not content_no_html:
        return True

    #剝除 markdown 分隔符（行首行尾獨立一行的 `---+`）。
    # schema 範本使用 `---` 分隔章節，但分隔符本身非實質內容；
    # 原先未剝除導致「schema note + 分隔符」的空殼章節被誤判為非 placeholder。
    content_no_separator = re.sub(
        r"^[ \t]*-{3,}[ \t]*$", "", content_no_html, flags=re.MULTILINE
    ).strip()
    if not content_no_separator:
        return True

    # 剝除純 markdown ATX 子標題行（`#{1,6} 標題文字`，如 `### 問題根因`）。
    # 子標題是結構標記非實質內容，與上方 `---` 分隔符同層次處理：否則
    # 「子標題 + 純佔位符」的章節（如 Problem Analysis 模板的
    # `### 問題根因\n（待填寫：...）`）會因標題文字殘留而在下方
    # strip-then-check-empty 判準中被誤判為非 placeholder。標題行本身被
    # 整行移除，其後若接實質內容（獨立一行）不受影響——只有「標題本身即
    # 唯一內容、無任何後續正文」時才會連帶被視為空殼，此為已知邊界情境
    # （見 Solution 討論），非本次要處理的範圍。
    content_no_headers = re.sub(
        r"^[ \t]*#{1,6}[ \t]+.*$", "", content_no_separator, flags=re.MULTILINE
    ).strip()
    if not content_no_headers:
        return True

    # 剝除 markdown 表格行（PC-138 / PC-144 治本）。
    # 表格 cell 中的 N/A / TODO / TBD 屬合法標示（不適用 / 待辦項目參考），不應誤判。
    # 策略：剝除完整 table 行後檢查剩餘非表格內容。
    # - 若剝除後仍有實質非表格內容：以剩餘內容作 keyword 檢查
    # - 若剝除後為空且原本有表格：作者寫表格即實質內容，視為非 placeholder
    table_row_pattern = r"^\s*\|.*\|\s*$"
    has_table = bool(re.search(table_row_pattern, content_no_headers, re.MULTILINE))
    content_no_tables = re.sub(
        table_row_pattern, "", content_no_headers, flags=re.MULTILINE
    ).strip()
    if not content_no_tables and has_table:
        # 全部都是表格內容，作者寫表格 = 有實質內容
        return False

    # 待填寫標記（含英文/中文佔位符）— 對剝除 HTML 註解 + 分隔符 + 表格後的內容檢查
    # - 英文：(pending), TBD, TODO, N/A
    # - 中文：（待填寫：...）、（必填：...）——template 預設佔位符
    #加 \b 字邊界避免 substring 誤判（如 TodoList 內的 Todo）。
    #表格 cell 已先剝除，避免合法 N/A / TODO / TBD 標示誤判（PC-138 / PC-144）。
    # PC-138 家族延伸：剝除非表格描述性 `Layer N: N/A` / `Layer X N/A` /
    #   `Phase X N/A` 行。這類描述性標記在 ANA / IMP body 中為合法「該層級不適用」
    #   標示（如多視角審查表述 Layer 2: N/A），不應觸發 placeholder 誤判。
    #   保守設計：僅剝除整行 keyword 為 N/A 的情境；含 TODO/TBD 的混合行不豁免，
    #   避免「Layer 2: TODO N/A」這類真正 placeholder 被誤放行。
    target_content = content_no_tables if has_table else content_no_headers
    descriptive_na_line = re.compile(
        r"^[\s\-\*\+>]*(?:Layer\s+\w+|Phase\s+\w+)\s*[:：]?\s*N/A\s*\.?\s*$",
        re.MULTILINE | re.IGNORECASE,
    )
    target_after_descriptive = descriptive_na_line.sub("", target_content).strip()
    #英文佔位符改採「行首佔位標記」語意（對齊中文佔位符的 strip-and-check 精神）。
    # 真實佔位符 / 模板標記必為「行首關鍵字」（如 `TODO`、`TODO: 待處理`、`# TODO: implement`、
    # `(pending)`、`N/A`、`N/A.`），中段提及（如 Test Results 描述「修正內文字面 TODO 誤判」）
    # 屬合法正文，不應誤擋 complete。
    # 規則：keyword 必須位於行首（容許 markdown bullet `-*+` / heading `#` / 引用 `>` 前綴），
    # 其後僅接行尾、空白後跟非英數內容（如冒號 / 中文說明 / 標點），不允許接「英文單字延續」。
    # 保守設計：誤擋合法 complete（false-positive）比漏放空殼章節傷害大，本檢查刻意偏向少誤擋。
    placeholder_marker = re.compile(
        r"^[\s\-\*\+>#]*(?:\(pending\)|(?:TBD|TODO|N/A)\b)",
        re.MULTILINE | re.IGNORECASE,
    )
    #補「行尾空殼」偵測，修僅行首語意造成的回歸。
    # 改為「僅行首 keyword」後，會放行「label: keyword<行尾>」這類空殼
    #（如 `Found the root cause: N/A`、`Layer 1: TODO`、`這段需要實作: N/A`——
    # 看似填了值，實際值為 N/A/TODO 等於沒填），導致 4 個保護測試紅燈。
    # 精確區分點：prose 案例 keyword 後皆有內容延續（`N/A，因...`、`TODO 誤判...bug`），
    # 4 測試 shell 案例 keyword 為行尾最末 token（其後僅容許空白 + 至多一個尾標點 . / 。）。
    # 規則：keyword 出現在「行首」或「冒號標籤後」，且其後到行尾僅有空白 + 至多一個尾標點。
    # 兩者 OR 命中即判 placeholder；placeholder_marker 保留行首語意不破壞。
    shell_end_marker = re.compile(
        r"(?:^|[:：]\s*)(?:\(pending\)|(?:TBD|TODO|N/A))[ \t]*[.。]?[ \t]*$",
        re.MULTILINE | re.IGNORECASE,
    )
    # 改逐行判定，避免列表中單一「label: N/A」行（如「程式碼品質：N/A」）
    # 以 re.search 命中整段文字就使整段被判為 placeholder，丟棄同段其他實質內容
    # 行（PC-138 同家族）。規則：僅當「所有非空行皆為 placeholder 行」才判 True；
    # 只要有一行不是 placeholder_marker/shell_end_marker 命中的行，視為該段已有
    # 實質內容，不在此處提前回傳 True（交由下方中文佔位符邏輯續判）。
    non_empty_lines = [
        line for line in target_after_descriptive.split("\n") if line.strip()
    ]
    if non_empty_lines and all(
        placeholder_marker.match(line) or shell_end_marker.search(line)
        for line in non_empty_lines
    ):
        return True
    # 若剝除描述性 N/A 行後內容變空（且原本只由描述性 N/A 行組成），
    # 視為作者明示「該章節各層級皆不適用」，視為非 placeholder 直接返回。
    if not target_after_descriptive and descriptive_na_line.search(target_content):
        return False

    # 判定「整段只由中文佔位符組成」：移除所有已知中文佔位符 + 空白後為空。
    # 加「選填」——ticket_builder.py 範本以「（選填：...）」作 optional 章節
    # （test_results / pa_root_cause / pa_impact / pa_error_pattern / solution
    # 等）的佔位符文字，原本只認「待填寫」「必填」漏了這個變體，導致
    # append-log 誤判該章節「已有實質內容」而只 append、佔位符殘留在新內容
    # 之前。
    # 加「免填」——DOC 類型 ticket 的 schema 說明文字以「（免填：...）」
    # 標示無需測試 / 以 Completion Info 變更摘要取代，樣式以前綴涵蓋而非
    # 逐字列舉，避免下次新增免填說明文字時再漏。
    #
    # 移除前一版「文字含任一中文佔位符 pattern 即直接回 True」的獨立判斷：
    # 該判斷對「佔位符 + 真實內容並存」的章節會誤判為 placeholder-only，
    # 使 _replace_or_append_section_content 走上 REPLACE 分支、把並存的真實
    # 內容一併丟棄——不只是視覺殘留，是資料遺失。本函式唯一正確的判準應為
    # 「剝除所有已知佔位符後是否還剩內容」，故該判斷本身多餘且有害，直接
    # 刪除，只保留下方 strip-then-check-empty 邏輯。
    no_cn_placeholders = re.sub(
        r"（(?:待填寫|必填|選填|免填)[：:][^）]*）", "", target_after_descriptive
    ).strip()
    if not no_cn_placeholders:
        return True

    return False


#Schema 定義章節名清單（Ticket body template 使用的固定章節集合）。
# 擷取 section 內容時只把這些章節名當作邊界，避免 agent 自定義 H2
# （如 `## 實作摘要`）把 schema section 範圍切斷。
# 來源：.claude/pm-rules/ticket-body-schema.md
# Spawn Requests 後來補列（canonical 清單新增此成員後三處驗證端清單漏同步，
# PC-BAL-001；補列為資料層修正，不改依賴方向，方案 A「驗證端 import 建立端常數」仍排除）。
_SCHEMA_SECTION_NAMES: List[str] = [
    "Task Summary",
    "Problem Analysis",
    "Solution",
    "Test Results",
    "Completion Info",
    "NeedsContext",
    "Exit Status",
    "重現實驗結果",
    "Context Bundle",
    "Spawn Requests",
]


def _find_next_schema_section_boundary(body: str, content_start: int) -> int:
    """
    尋找 `content_start` 之後下一個 Schema 定義章節標題的起始位置。

    只把 Schema 定義的章節名（`_SCHEMA_SECTION_NAMES`）當作章節邊界；
    自定義 H2（如 `## 實作摘要`）或其他非 schema 章節不算邊界。
    若無後續 schema 章節，返回 `len(body)`。

    支援 `## SectionName` 與 `### SectionName` 兩種層級，行首匹配
    （避免 code block 內或段落中間的相似字串誤判）。

    Args:
        body: 完整 Ticket body 文字
        content_start: 從此位置開始尋找（通常是當前章節內容的起點）

    Returns:
        int: 下一個 schema 章節標題的起始位置；若無則返回 `len(body)`
    """
    next_idx = len(body)
    for name in _SCHEMA_SECTION_NAMES:
        # 行首 `## SectionName` 或 `### SectionName`；章節名後允許空白/換行結尾
        pattern = rf"^#{{2,3}} {re.escape(name)}\b"
        match = re.search(pattern, body[content_start:], re.MULTILINE)
        if match:
            absolute_idx = content_start + match.start()
            if absolute_idx < next_idx:
                next_idx = absolute_idx
    return next_idx


def validate_execution_log(
    ticket_id: str,
    body: str,
) -> tuple[bool, list[str]]:
    """
    檢查 Ticket 的執行日誌是否已填寫。

    掃描 Ticket body 內容，偵測是否仍包含佔位符。支援多種佔位符格式：
    - HTML 註解：<!-- To be filled by executing agent --> 等
    - 待填寫標記：(pending), TBD, TODO, N/A
    - 空白區段

    對於包含佔位符的區段，會回傳區段名稱清單。
    這是一個「軟檢查」：回傳結果供呼叫者決定是否警告或阻止。

    修復重點（root cause B）：原先使用「任意 `##` 或 `###`」作為
    章節邊界，agent 寫自定義 H2（如 `## 實作摘要`）會把 schema section 的
    內容切斷，導致 schema section 只剩 note + 分隔符被誤判為已填寫。
    改為僅以 Schema 定義的章節名（`_SCHEMA_SECTION_NAMES`）作為邊界。

    Args:
        ticket_id: Ticket ID（用於錯誤訊息）
        body: Ticket 的 body 文字內容（Markdown）

    Returns:
        tuple[bool, list[str]]:
            (已填寫, 未填寫區段名稱列表)
            - (True, []): 所有區段已填寫
            - (False, ["Problem Analysis", ...]): 仍有佔位符的區段

    Examples:
        >>> body = "## Execution Log\\n### Problem Analysis\\ncontent here"
        >>> validate_execution_log("<ticket-id>", body)
        (True, [])
        >>> body = "### Problem Analysis\\n<!-- To be filled by executing agent -->"
        >>> validate_execution_log("<ticket-id>", body)
        (False, ['Problem Analysis'])
        >>> body = "### Problem Analysis\\n(pending)"
        >>> validate_execution_log("<ticket-id>", body)
        (False, ['Problem Analysis'])
    """
    SECTIONS_TO_CHECK = ["Problem Analysis", "Solution", "Test Results"]

    # Guard Clause：無 body 內容時視為未填寫
    if not body or not isinstance(body, str):
        return False, SECTIONS_TO_CHECK[:]

    unfilled_sections: list[str] = []

    for section in SECTIONS_TO_CHECK:
        # 找到區段標題位置（支援 ### 或 ## 層級，行首匹配避免誤判）
        section_start = -1
        for level in ("###", "##"):
            pattern = rf"^{level} {re.escape(section)}\b"
            match = re.search(pattern, body, re.MULTILINE)
            if match:
                section_start = match.start()
                break

        # 若找不到此區段，視為未填寫
        if section_start == -1:
            unfilled_sections.append(section)
            continue

        # 擷取區段內容（從標題到下一個 Schema 章節或文件結尾）
        content_start = body.find("\n", section_start)
        if content_start == -1:
            # 標題之後沒有內容
            unfilled_sections.append(section)
            continue

        content_start += 1  # 跳過換行符

        #章節邊界限定為 Schema 定義的章節名；
        # 自定義 H2 不再截斷 schema section 範圍。
        next_section_idx = _find_next_schema_section_boundary(body, content_start)
        section_content = body[content_start:next_section_idx].strip()

        # 使用 _is_placeholder 進行更精確的檢查，支援多種佔位符格式
        if _is_placeholder(section_content):
            unfilled_sections.append(section)

    is_filled = len(unfilled_sections) == 0
    return is_filled, unfilled_sections


# Type-aware body schema（對齊 .claude/pm-rules/ticket-body-schema.md）
# 每個 type 列出 "必填" 章節；選填/免填不列入（不阻擋 complete）。
_TYPE_REQUIRED_SECTIONS: Dict[str, List[str]] = {
    "ANA": ["Problem Analysis", "Solution"],
    "IMP": ["Test Results"],
    "DOC": [],
    # 其他 type（TST/ADJ/RES/INV）沒定義 schema → 回退到通用檢查
}


def validate_execution_log_by_type(
    ticket_type: str,
    body: str,
) -> Tuple[bool, List[str]]:
    """
    依 type-aware schema 驗證 Ticket body 必填章節。

    對照 `.claude/pm-rules/ticket-body-schema.md`：
    - ANA: Problem Analysis + Solution 必填
    - IMP: Test Results 必填
    - DOC: 無強制 body 章節（僅 Completion Info 由別處驗證）

    每個必填章節需：
    1. 標題存在（## 或 ### 層級，line-anchored 匹配避免 backtick 內誤判）
    2. 內容非 placeholder（含 `（待填寫：...）` 中文佔位符）

    Args:
        ticket_type: Ticket type（ANA/IMP/DOC/...）
        body: Ticket body 文字

    Returns:
        (passed, unfilled_sections)
        - passed=True 表示所有必填章節已填寫
        - unfilled_sections 列出未填寫的章節名稱
    """
    required = _TYPE_REQUIRED_SECTIONS.get(ticket_type)
    if required is None:
        # 未知 type：回退到原始 validate_execution_log 的通用三章節
        return validate_execution_log("", body)
    if not required:
        # 顯式無必填章節（DOC）→ 直接通過
        return True, []

    # Guard Clause：無 body
    if not body or not isinstance(body, str):
        return False, list(required)

    unfilled: List[str] = []
    # 標題與邊界都在遮罩 code fence 的副本上找（索引與原文一致），內容取自原文
    masked = mask_fenced_lines(body)
    for section in required:
        #使用 line-anchored regex 定位章節 header，避免 body.find
        # substring 匹配命中 backtick 包住的章節名引用（如 `## Test Results`）。
        # 同家族修復對照：validate_execution_log 已使用相同 pattern。
        section_start = -1
        for level in ("###", "##"):
            pattern = rf"^{level} {re.escape(section)}\b"
            match = re.search(pattern, masked, re.MULTILINE)
            if match:
                section_start = match.start()
                break

        if section_start == -1:
            unfilled.append(section)
            continue

        content_start = body.find("\n", section_start)
        if content_start == -1:
            unfilled.append(section)
            continue
        content_start += 1

        # 章節邊界：僅 h2 (`## `) 行首才算下一章節起點
        #原本把 `### ` 也當邊界會誤切含 h3 子標題的章節；
        # 改用 re.MULTILINE 行首匹配，避免段落中間的 `## ` 字串誤判；
        # code fence 內的 `## ` 已由遮罩排除。
        next_section_idx = len(body)
        match = re.search(r"^## ", masked[content_start:], re.MULTILINE)
        if match:
            next_section_idx = content_start + match.start()

        section_content = body[content_start:next_section_idx].strip()
        if _is_placeholder(section_content):
            unfilled.append(section)

    return len(unfilled) == 0, unfilled


# Layer 1 自檢子章節（`### 自檢結果`）gate 阻擋適用範圍。
# DOC 沿用免填規則（不納入本檢查），對齊 ANA 決策。
_SELF_CHECK_GATE_TYPES = {"IMP", "ANA"}
_SELF_CHECK_MISSING_LABEL = "Solution > ### 自檢結果"


def _detect_self_check_subsection(body: str) -> bool:
    """
    偵測 body 之 Solution 章節是否含 `### 自檢結果` 子章節。

    Lazy import `.claude/hooks/acceptance_checkers` 共用判定邏輯（避免與
    PreToolUse hook 的 warning 判定雙實作漂移）；import 失敗（非 hook 環境）
    時降級為 inline 正則判斷，維持相同行為。
    """
    try:
        import sys
        from pathlib import Path as _Path

        # ticket_validator.py: .claude/skills/ticket/ticket_system/lib/ticket_validator.py
        # → 上溯 5 層至 .claude/
        claude_dir = _Path(__file__).resolve().parents[4]
        hooks_dir = claude_dir / "hooks"
        if str(hooks_dir) not in sys.path:
            sys.path.insert(0, str(hooks_dir))
        from acceptance_checkers.self_check_visibility_checker import (
            solution_has_self_check_subsection,
        )
        return solution_has_self_check_subsection(body)
    except Exception:  # noqa: BLE001 — import 失敗降級 inline 判斷
        solution = extract_h2_section(body, "Solution")
        if solution is None:
            return False
        return bool(
            re.search(
                r"^### 自檢結果(?:[\s（(與].*)?$",
                solution,
                flags=re.MULTILINE,
            )
        )


def validate_self_check_subsection(
    ticket_type: str,
    body: str,
) -> Tuple[bool, Optional[str]]:
    """
    驗證 IMP/ANA ticket 的 Solution 章節是否含 `### 自檢結果` 子章節。

    warning 級提示 8/8（共 9 次）全被忽略，
    ANA 決策供給側義務（dispatch template）落地後升級為 gate 阻擋。
    DOC 沿用免填規則，不納入本檢查。

    Args:
        ticket_type: Ticket type（IMP/ANA/DOC/...）
        body: Ticket body 文字（不含 frontmatter）

    Returns:
        (passed, missing_label)
        - passed=True：不適用 type，或 Solution 已含自檢子章節
        - missing_label：未通過時回傳可插入未填寫清單的標籤字串；否則 None

    Examples:
        >>> validate_self_check_subsection("DOC", "")
        (True, None)
        >>> validate_self_check_subsection("IMP", "## Solution\\n內容")
        (False, 'Solution > ### 自檢結果')
        >>> validate_self_check_subsection("IMP", "## Solution\\n### 自檢結果\\n- [x] 已檢視")
        (True, None)
    """
    if (ticket_type or "").upper() not in _SELF_CHECK_GATE_TYPES:
        return True, None

    if not body or not isinstance(body, str):
        return False, _SELF_CHECK_MISSING_LABEL

    if _detect_self_check_subsection(body):
        return True, None
    return False, _SELF_CHECK_MISSING_LABEL


def validate_acceptance_criteria(
    ticket_id: str,
    acceptance_list: Optional[List[str]] = None
) -> Tuple[bool, List[str]]:
    """
    驗證 Ticket 的驗收條件是否全部完成。

    檢查 acceptance 欄位中是否有未完成的項目。
    項目格式支援三種：
    - "[x] 描述" 表示完成（新格式）
    - "[ ] 描述" 表示未完成（新格式）
    - "描述"（無前綴） 表示未完成（舊格式，向後相容）

    演算法:
    1. Guard Clause：若無驗收條件，自動通過
    2. 遍歷每個條件項
    3. 移除前後空白
    4. 檢查是否以 "[x]" 開頭（完成標記）
    5. 若未完成，加入未完成清單（標準化為 "[ ] 內容" 格式）
    6. 返回結果

    向後相容性：
    - 舊格式（無前綴的純字串）視為未完成
    - 新建 Ticket 會自動加入 "[ ] " 前綴
    - 已存在的無前綴項目也會被正確識別為未完成

    Args:
        ticket_id: Ticket ID（當前未在函式中使用，保留以供擴展）
        acceptance_list: 驗收條件清單（YAML list 或 None）
                        可包含三種格式的字串

    Returns:
        Tuple[bool, List[str]]: (全部完成, 未完成項清單)
        - (True, []): 全部完成或無驗收條件
        - (False, [未完成項...]): 有未完成項（已標準化為 "[ ] ..." 格式）

    Examples:
        >>> validate_acceptance_criteria("<ticket-id>", None)
        (True, [])
        >>> validate_acceptance_criteria("<ticket-id>", [])
        (True, [])
        >>> criteria = ["[x] 完成項", "[ ] 未完成項", "[x] 另一完成項"]
        >>> complete, incomplete = validate_acceptance_criteria("<ticket-id>", criteria)
        >>> complete
        False
        >>> len(incomplete)
        1
        >>> incomplete[0]
        '[ ] 未完成項'
        >>> # 向後相容：舊格式無前綴
        >>> criteria = ["[x] 完成", "未完成", "[x] 另一完成"]
        >>> complete, incomplete = validate_acceptance_criteria("<ticket-id>", criteria)
        >>> complete
        False
        >>> incomplete[0]
        '[ ] 未完成'
    """
    # Guard Clause：無驗收條件
    # None 或空列表都視為「無驗收條件」，自動通過驗證
    if not acceptance_list:
        return True, []

    incomplete_items = []

    # 檢查每個驗收條件項
    for item in acceptance_list:
        # 僅處理字串型項目（跳過其他型態）
        if isinstance(item, str):
            # 移除項目前後的空白（包括換行、Tab等）
            stripped = item.strip()

            # 判斷完成狀態：以 "[x]" 開頭表示完成
            # 其他所有格式（如 "[ ]"、無前綴等）都視為未完成
            if not stripped.startswith("[x]"):
                # 將未完成項加入清單，統一標準化格式
                # 如果項目已有 "[ ] " 前綴，保留原樣
                # 如果項目無前綴（舊格式），加上 "[ ] " 前綴
                if stripped.startswith("[ ]"):
                    incomplete_items.append(stripped)
                else:
                    incomplete_items.append(f"[ ] {stripped}")

    # 若有未完成項，返回 False 和未完成清單
    if incomplete_items:
        return False, incomplete_items

    # 所有項都完成
    return True, []


def validate_blocked_by(
    ticket_id: str,
    blocked_by: Optional[List[str]] = None,
    all_tickets: Optional[List[Dict[str, Any]]] = None
) -> Tuple[bool, Optional[str], Optional[List[str]]]:
    """
    驗證 Ticket 的 blockedBy 依賴是否會產生循環。

    使用 CycleDetector 檢測設定 blockedBy 時是否會產生循環依賴。
    若會產生循環，應拒絕設定此依賴。

    演算法:
    1. Guard Clause：入參檢查
    2. 呼叫 CycleDetector.validate_blocked_by 進行循環檢測
    3. 返回驗證結果

    Args:
        ticket_id: 要設定依賴的 Ticket ID
        blocked_by: 要設定的依賴清單（List[str] 或 None）
        all_tickets: 現有的所有 Ticket 資料

    Returns:
        Tuple[bool, Optional[str], Optional[List[str]]]:
        - (True, None, None): 驗證通過，無循環依賴
        - (False, error_msg, cycle_path): 驗證失敗，返回錯誤訊息和環路

    Examples:
        >>> tickets = [
        ...     {"id": "B", "blockedBy": ["C"]},
        ...     {"id": "C", "blockedBy": ["A"]},
        ... ]
        >>> # 嘗試設定 A -> B（會產生環 A -> B -> C -> A）
        >>> valid, msg, path = validate_blocked_by("A", ["B"], tickets)
        >>> valid
        False
        >>> path
        ['A', 'B', 'C', 'A']

        >>> # 正常情況：無環
        >>> tickets = [
        ...     {"id": "B", "blockedBy": []},
        ... ]
        >>> valid, msg, path = validate_blocked_by("A", ["B"], tickets)
        >>> valid
        True
        >>> msg is None
        True
    """
    # Guard Clause 1：無依賴清單
    if not blocked_by:
        return True, None, None

    # Guard Clause 2：無其他 Ticket（無法形成環）
    if not all_tickets:
        return True, None, None

    # 呼叫 CycleDetector 進行循環檢測
    return CycleDetector.validate_blocked_by(
        ticket_id,
        blocked_by,
        all_tickets
    )


def validate_related_to(
    ticket_id: str,
    related_to: Optional[List[str]] = None
) -> Tuple[bool, Optional[str]]:
    """
    驗證 relatedTo 欄位的格式和內容。

    relatedTo 是一個資訊性欄位，表示與此 Ticket 相關但非層級的多對多關聯。
    與 blockedBy（執行順序）不同，relatedTo 不影響任務執行順序。

    驗證規則：
    1. relatedTo 為 None 或空清單時自動通過
    2. 每個 ID 必須符合 Ticket ID 格式
    3. ID 列表中不應出現重複
    4. ID 不應自我參考（不能指向當前 Ticket）

    Args:
        ticket_id: 當前 Ticket ID（用於自我參考檢查）
        related_to: 相關 Ticket IDs 清單（可為 None 或 []）

    Returns:
        Tuple[bool, Optional[str]]: (有效, 錯誤訊息)
        - (True, None): 驗證通過
        - (False, error_message): 驗證失敗，返回錯誤訊息

    Examples:
        >>> validate_related_to("<ticket-id>", None)
        (True, None)
        >>> validate_related_to("<ticket-id>", [])
        (True, None)
        >>> validate_related_to("<ticket-id>", ["<other-id>", "<other-id-2>"])
        (True, None)
        >>> valid, msg = validate_related_to("<ticket-id>", ["invalid-id"])
        >>> valid
        False
        >>> msg
        '<ticket-id>: relatedTo 包含無效的 Ticket ID: invalid-id'
        >>> valid, msg = validate_related_to("<ticket-id>", ["<ticket-id>"])
        >>> valid
        False
        >>> msg
        '<ticket-id>: relatedTo 不能包含自我參考'
        >>> valid, msg = validate_related_to("<ticket-id>", ["<other-id>", "<other-id>"])
        >>> valid
        False
    """
    # Guard Clause 1：無相關 Ticket（空或 None）
    if not related_to:
        return True, None

    # Guard Clause 2：檢查所有 ID 的格式
    for ticket_ref in related_to:
        if not validate_ticket_id(ticket_ref):
            return False, f"{ticket_id}: relatedTo 包含無效的 Ticket ID: {ticket_ref}"

    # Guard Clause 3：檢查自我參考
    if ticket_id in related_to:
        return False, f"{ticket_id}: relatedTo 不能包含自我參考"

    # Guard Clause 4：檢查重複
    if len(related_to) != len(set(related_to)):
        duplicates = [item for item in related_to if related_to.count(item) > 1]
        unique_duplicates = list(set(duplicates))
        return False, f"{ticket_id}: relatedTo 包含重複 ID: {', '.join(unique_duplicates)}"

    return True, None


if __name__ == "__main__":
    from ticket_system.lib.messages import print_not_executable_and_exit
    print_not_executable_and_exit()
