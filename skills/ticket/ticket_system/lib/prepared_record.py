"""實作票備妥核對紀錄：文法解析、前置條件驗證、票面指紋。

核對項的定義以 `.claude/references/implementation-ticket-readiness.md`〈核對項〉
為權威，本模組只持有代號常數，由測試鎖定兩邊相等。

本模組只讀 git 與傳入的票 dict，不寫票、不印輸出；標記命令與狀態查詢共用。

紀錄文法（一行一筆，欄位以全形直線分隔，切到第二個分隔符為止，其後整段屬
最後一欄，所以依據與錨點字面可以含分隔符）：

    <核對項代號>｜通過｜<依據>
    <核對項代號>｜不適用｜<理由>
    錨點｜<寫入檔路徑>｜<該檔內的字面字串>
    新建｜<路徑>
    聚合｜<理由>
    豁免｜<前置檢查項 id>｜<理由>
    移除｜<符號>            （可多行；要刪除或改名的符號）
    移除｜無                （沒有要刪除或改名的符號）

移除行的每個符號都在基準 commit 查引用檔，未列入 where.files（含 ::read）即未過；
錨點仍照寫。移除行不是必填：缺行時只在票面策略提到刪除、移除、改名時提示。
豁免的 id 是否成立取決於當次的前置檢查結果，由標記命令判定，本模組只解析。
"""

import hashlib
import posixpath
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Set

from ticket_system.lib.file_contention import is_aggregate_file
from ticket_system.lib.file_conflict import is_directory_declaration, where_files, write_files

CHECK_ITEM_IDS = ("甲1", "甲2", "甲3", "甲4", "甲5", "甲6", "甲7")

FIELD_SEPARATOR = "｜"
RESULT_PASS = "通過"
RESULT_NOT_APPLICABLE = "不適用"
ACCEPTED_RESULTS = (RESULT_PASS, RESULT_NOT_APPLICABLE)
LINE_ANCHOR = "錨點"
LINE_NEW = "新建"
LINE_AGGREGATE = "聚合"
LINE_EXEMPT = "豁免"
LINE_REMOVED = "移除"
NO_REMOVAL = "無"

# 票面策略出現任一字樣而紀錄沒有移除行時提示
REMOVAL_WORDS = ("刪除", "移除", "改名")
# 引用查詢的範圍是受版控的程式與設定檔；文件類排除，二進位檔由 -I 略過
_DOCUMENT_PATHSPECS = tuple(
    f":(exclude,icase,glob)**/*.{extension}"
    for extension in ("md", "markdown", "rst", "adoc")
)
# 移除行只收名稱：空白與括號代表夾帶了語法，整詞比對只會命中部分引用
_SYMBOL_SYNTAX_RE = re.compile(r"[\s()\[\]{}<>（）]")

# 方括號不列入：它是合法檔名字元（例如 `[id].tsx`）
WILDCARD_CHARS = "*?"
MAX_SAME_NAME_CANDIDATES = 5
FINGERPRINT_LENGTH = 16

_CHECKBOX_RE = re.compile(r"^\s*\[[ xX]\]\s*")
# 整段是一組角括號：拒絕訊息附的範例行被原樣貼回，等同沒有理由
_PLACEHOLDER_REASON_RE = re.compile(r"<[^<>]*>")


@dataclass
class CheckResult:
    """單一核對項的結果與依據（原樣保留，合法性由 validate_record 判定）。"""

    result: str
    basis: str


@dataclass
class PreparedRecord:
    """解析後的核對紀錄；exemptions 為前置檢查項 id 對豁免理由，errors 為無法採用的行與原因。"""

    items: Dict[str, CheckResult] = field(default_factory=dict)
    anchors: Dict[str, List[str]] = field(default_factory=dict)
    new_paths: List[str] = field(default_factory=list)
    aggregate_reason: Optional[str] = None
    exemptions: Dict[str, str] = field(default_factory=dict)
    removed_symbols: List[str] = field(default_factory=list)
    no_removal: bool = False
    errors: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------


def parse_record(text: str) -> PreparedRecord:
    """解析核對紀錄全文；空行略過，格式錯誤的行收進 errors。"""
    record = PreparedRecord()
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if line:
            _parse_line(line, record)
    if record.no_removal and record.removed_symbols:
        record.errors.append(f"「{LINE_REMOVED}{FIELD_SEPARATOR}{NO_REMOVAL}」與符號行不可同時出現")
    return record


def _parse_line(line: str, record: PreparedRecord) -> None:
    kind, _, rest = (part.strip() for part in line.partition(FIELD_SEPARATOR))
    if kind in CHECK_ITEM_IDS:
        _parse_check_item(kind, rest, line, record)
    elif kind == LINE_ANCHOR:
        _parse_anchor(rest, line, record)
    elif kind == LINE_NEW:
        if rest:
            record.new_paths.append(rest)
        else:
            record.errors.append(f"新建行缺路徑：{line}")
    elif kind == LINE_AGGREGATE:
        record.aggregate_reason = rest
    elif kind == LINE_EXEMPT:
        _parse_exemption(rest, line, record)
    elif kind == LINE_REMOVED:
        _parse_removal(rest, line, record)
    else:
        record.errors.append(f"不認得的行：{line}")


def _parse_check_item(item_id: str, rest: str, line: str, record: PreparedRecord) -> None:
    if item_id in record.items:
        record.errors.append(f"核對項 {item_id} 重複：{line}")
        return
    result, _, basis = (part.strip() for part in rest.partition(FIELD_SEPARATOR))
    record.items[item_id] = CheckResult(result=result, basis=basis)


def _parse_anchor(rest: str, line: str, record: PreparedRecord) -> None:
    path, _, literal = (part.strip() for part in rest.partition(FIELD_SEPARATOR))
    if path and literal:
        record.anchors.setdefault(path, []).append(literal)
    else:
        record.errors.append(f"錨點行缺路徑或字面字串：{line}")


def _parse_exemption(rest: str, line: str, record: PreparedRecord) -> None:
    item_id, _, reason = (part.strip() for part in rest.partition(FIELD_SEPARATOR))
    if not item_id or not reason:
        record.errors.append(f"豁免行缺檢查項 id 或理由：{line}")
    elif _PLACEHOLDER_REASON_RE.fullmatch(reason):
        record.errors.append(f"豁免行的理由仍是佔位字，請換成實際理由：{line}")
    elif item_id in record.exemptions:
        record.errors.append(f"豁免項 {item_id} 重複：{line}")
    else:
        record.exemptions[item_id] = reason


def _parse_removal(symbol: str, line: str, record: PreparedRecord) -> None:
    if not symbol:
        record.errors.append(f"移除行缺符號：{line}")
    elif _PLACEHOLDER_REASON_RE.fullmatch(symbol):
        record.errors.append(f"移除行的符號仍是佔位字，請換成實際符號：{line}")
    elif _SYMBOL_SYNTAX_RE.search(symbol):
        record.errors.append(f"移除行只寫名稱，不帶空白、括號或關鍵字（衍生寫法各寫一行）：{line}")
    elif symbol == NO_REMOVAL:
        record.no_removal = True
    elif symbol not in record.removed_symbols:
        record.removed_symbols.append(symbol)


# ---------------------------------------------------------------------------
# git 讀取
# ---------------------------------------------------------------------------


def _git(repo_root: Path, *args: str) -> "subprocess.CompletedProcess[bytes]":
    return subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True)


def _file_exists_at(repo_root: Path, ref: str, path: str) -> bool:
    """path 在 ref 是否為檔案；目錄（tree）不算。"""
    result = _git(repo_root, "cat-file", "-t", f"{ref}:{path}")
    return result.returncode == 0 and result.stdout.strip() == b"blob"


def _content_at(repo_root: Path, ref: str, path: str) -> str:
    result = _git(repo_root, "cat-file", "blob", f"{ref}:{path}")
    return result.stdout.decode("utf-8", errors="replace")


def _same_name_candidates(repo_root: Path, path: str) -> List[str]:
    """repo 內檔名相同的已追蹤路徑，最多 MAX_SAME_NAME_CANDIDATES 個。"""
    name = PurePosixPath(path).name
    listing = _git(repo_root, "ls-files", "-z").stdout.decode("utf-8", errors="replace")
    matches = [p for p in listing.split("\0") if p and PurePosixPath(p).name == name]
    return matches[:MAX_SAME_NAME_CANDIDATES]


# ---------------------------------------------------------------------------
# 驗證
# ---------------------------------------------------------------------------


def validate_record(
    record: PreparedRecord,
    ticket: Dict[str, Any],
    repo_root: Path,
    base_commit: str,
    head_ref: str = "HEAD",
) -> List[str]:
    """回傳未過的訊息清單；空清單即全部通過。

    base_commit 為核對者讀碼時的基準，錨點以該版內容查驗；寫入檔是否存在以
    head_ref 判定。兩者是否為有效的 commit 由呼叫端先行確認。
    """
    repo_root = Path(repo_root)
    write_set = list(dict.fromkeys(p.strip() for p in write_files(ticket) if p.strip()))
    directories = [p for p in write_set if is_directory_declaration(p, project_root=repo_root)]
    path_problems = _path_form_problems(
        [p for p in write_set if p not in directories] + [*record.anchors, *record.new_paths],
        repo_root,
    )
    files = [p for p in write_set if p not in directories and p not in path_problems]
    new_paths = [p for p in dict.fromkeys(record.new_paths) if p not in path_problems]
    existing = [p for p in files if _file_exists_at(repo_root, head_ref, p)]
    missing = [p for p in files if p not in existing]

    return [
        *record.errors,
        *_check_item_problems(record),
        *(
            f"where.files 含目錄宣告 {path}：先以 ticket track set-where 改成精確路徑"
            for path in directories
        ),
        *path_problems.values(),
        *_anchor_problems(record, {*write_set, *path_problems}, existing, repo_root, base_commit),
        *_new_path_problems(new_paths, missing, repo_root, head_ref),
        *_aggregate_problems(record, existing),
        *_removal_problems(record, ticket, repo_root, base_commit),
    ]


def removal_hint(record: PreparedRecord, ticket: Dict[str, Any]) -> Optional[str]:
    """票面策略提到刪除類字樣而紀錄沒有移除行時回傳提示；只提示，不影響標記。"""
    if record.removed_symbols or record.no_removal:
        return None
    how = ticket.get("how")
    strategy = str(how.get("strategy") or "") if isinstance(how, dict) else ""
    words = [word for word in REMOVAL_WORDS if word in strategy]
    if not words:
        return None
    return (
        f"how.strategy 含「{'、'.join(words)}」但紀錄沒有移除行；要移除或改名符號時逐個寫"
        f"「{LINE_REMOVED}{FIELD_SEPARATOR}<符號>」，沒有則寫"
        f"「{LINE_REMOVED}{FIELD_SEPARATOR}{NO_REMOVAL}」"
    )


def _path_form_problems(paths: List[str], repo_root: Path) -> Dict[str, str]:
    """回傳 {寫法不合的路徑: 訊息}。

    別名（`lib//a.py`、絕對路徑等）在 git 查不到，會被當成不存在的檔案而以新建
    通過。不自動正規化：where.files 另有其他讀者，寫法須在票面改正。
    """
    problems = {}
    for path in paths:
        problem = _path_form_problem(path, repo_root)
        if problem:
            problems[path] = f"路徑 {path} {problem}"
    return problems


def _path_form_problem(path: str, repo_root: Path) -> Optional[str]:
    if any(char in path for char in WILDCARD_CHARS):
        return "含萬用字元，請列出精確路徑"
    normalized = posixpath.normpath(path)
    if posixpath.isabs(normalized):
        try:
            normalized = str(PurePosixPath(normalized).relative_to(repo_root.as_posix()))
        except ValueError:
            return "指向 repo 之外"
    if normalized.split("/", 1)[0] == "..":
        return "指向 repo 之外"
    if normalized != path:
        return f"不是正規寫法，請改為 {normalized}"
    return None


def _check_item_problems(record: PreparedRecord) -> List[str]:
    problems = []
    for item_id in CHECK_ITEM_IDS:
        item = record.items.get(item_id)
        if item is None:
            problems.append(f"缺核對項 {item_id}")
        elif item.result not in ACCEPTED_RESULTS:
            problems.append(
                f"核對項 {item_id} 的結果為「{item.result}」，只接受{'或'.join(ACCEPTED_RESULTS)}"
            )
        elif not item.basis:
            problems.append(f"核對項 {item_id} 的依據為空")
    return problems


def _anchor_problems(
    record: PreparedRecord,
    known_paths: Set[str],
    existing: List[str],
    repo_root: Path,
    base_commit: str,
) -> List[str]:
    """known_paths 為寫入集加上已回報寫法問題的路徑，後者不重複回報。"""
    problems = [
        f"錨點指向的 {path} 不是本票的寫入檔" for path in record.anchors if path not in known_paths
    ]
    for path in existing:
        literals = record.anchors.get(path, [])
        if not literals:
            if not is_aggregate_file(path):
                problems.append(f"寫入檔 {path} 缺錨點")
            continue
        if not _file_exists_at(repo_root, base_commit, path):
            problems.append(f"寫入檔 {path} 在基準之後才出現，請以較新的 commit 為基準")
            continue
        content = _content_at(repo_root, base_commit, path)
        problems.extend(
            f"錨點不在基準 commit 的 {path} 內容中：{literal}"
            for literal in literals
            if literal not in content
        )
    return problems


def _new_path_problems(
    new_paths: List[str], missing: List[str], repo_root: Path, head_ref: str
) -> List[str]:
    problems = [
        f"宣告新建的 {path} 已存在"
        for path in new_paths
        if _file_exists_at(repo_root, head_ref, path)
    ]
    for path in missing:
        if path in new_paths:
            continue
        message = f"寫入檔 {path} 不存在，且未宣告新建"
        candidates = _same_name_candidates(repo_root, path)
        if candidates:
            message += f"；同名檔：{'、'.join(candidates)}"
        problems.append(message)
    return problems


def _aggregate_problems(record: PreparedRecord, existing: List[str]) -> List[str]:
    if not existing or not all(is_aggregate_file(path) for path in existing):
        return []
    if record.aggregate_reason:
        return []
    return ["既有寫入檔全為聚合檔，須有一行「聚合｜<理由>」且理由非空"]


def _removal_problems(
    record: PreparedRecord, ticket: Dict[str, Any], repo_root: Path, base_commit: str
) -> List[str]:
    listed = {path.strip() for path in where_files(ticket)}
    problems = []
    for symbol in record.removed_symbols:
        try:
            referencing = _referencing_files(repo_root, base_commit, symbol)
        except (OSError, _ReferenceQueryFailed) as error:
            # 查詢失敗不得當成沒有引用
            problems.append(f"符號 {symbol} 的引用查詢失敗：{error}")
            continue
        if not referencing:
            problems.append(
                f"移除的符號 {symbol} 在基準 commit 的程式與設定檔中查無；"
                "拼字有誤時更正；只出現在文件的名稱不寫移除行"
            )
            continue
        unlisted = [path for path in referencing if path not in listed]
        if unlisted:
            problems.append(
                f"移除的符號 {symbol} 另有引用檔未列入 where.files（不修改的加 ::read）："
                f"{'、'.join(unlisted)}"
            )
    return problems


class _ReferenceQueryFailed(Exception):
    """git grep 以 0（有命中）、1（無命中）以外的結束碼結束。"""


def _referencing_files(repo_root: Path, ref: str, symbol: str) -> List[str]:
    """ref 中以整詞字面引用 symbol 的程式與設定檔；字串內的名稱也算。"""
    result = _git(
        repo_root, "grep", "-z", "-l", "-w", "-F", "-I", "--no-color",
        "-e", symbol, ref, "--", *_DOCUMENT_PATHSPECS,
    )
    stderr = result.stderr.decode("utf-8", errors="replace").strip()
    # 讀不到物件時結束碼仍是 0 或 1、只寫 stderr，結果不完整
    if result.returncode not in (0, 1) or stderr:
        raise _ReferenceQueryFailed(f"git grep 結束碼 {result.returncode}：{stderr}")
    if result.returncode == 1:
        return []
    output = result.stdout.decode("utf-8", errors="replace")
    # 指定 ref 時每筆為「<ref>:<路徑>」
    return [entry[len(ref) + 1:] for entry in output.split("\0") if entry]


# ---------------------------------------------------------------------------
# 指紋
# ---------------------------------------------------------------------------


def compute_fingerprint(ticket: Dict[str, Any], record_text: str) -> str:
    """回傳 `<票面段>.<紀錄段>`，各為 SHA-256 十六進位前 16 位。

    票面段不受驗收勾選狀態與 where.files 順序影響：兩者改變時，核對過的內容
    並沒有變。
    """
    where = ticket.get("where")
    how = ticket.get("how")
    raw_files = where.get("files") if isinstance(where, dict) else None
    if isinstance(raw_files, str):
        raw_files = raw_files.split(",")
    acceptance = ticket.get("acceptance") or []
    ticket_lines = [
        str(ticket.get("what") or ""),
        *sorted(str(path).strip() for path in raw_files or []),
        str(how.get("strategy") or "") if isinstance(how, dict) else "",
        *(_CHECKBOX_RE.sub("", str(entry)).strip() for entry in acceptance),
    ]
    record_lines = [line.strip() for line in record_text.splitlines() if line.strip()]
    return f"{_digest(ticket_lines)}.{_digest(record_lines)}"


def _digest(lines: List[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:FINGERPRINT_LENGTH]
