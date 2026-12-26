"""
ticket track commit 子命令

代理人端以隔離索引（`git_ops.commit_files_isolated`）提交 ticket where.files
子集內的指定檔案，全程不觸碰共用 index。取代裸 `git add` + `git commit` 的
制式句路徑：裸 commit 即使遵循「精確 git add + git diff --cached
--name-only 核對」的操作紀律，仍在並行條件下反覆吸入他票內容，本命令從
工具層消除共用 index 這個風險來源，而非再依賴一次操作紀律複述。

用法：
    ticket track commit <ticket-id> -m <message> -- <exact files...>

檔案清單須為 ticket where.files（寫入意圖）宣告路徑的子集，超出宣告範圍
一律拒絕提交（不部分提交、不自動裁切清單）。
"""
if __name__ == "__main__":
    import sys
    print("[ERROR] 此檔案不支援直接執行，請使用 ticket track commit")
    sys.exit(1)


import argparse
import hashlib
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Callable, Dict, Iterator, List, Optional, Set, Tuple

from ticket_system.lib.commit_attribution import apply_attribution
from ticket_system.lib.file_conflict import files_intersect, parse_file_intent, write_files
from ticket_system.lib.git_ops import (
    FAILURE_CAS,
    FAILURE_GIT_STEP,
    FAILURE_HOOK_REJECTED,
    AppendSpec,
    commit_files_isolated,
    relay_guard_stderr,
)
from ticket_system.lib.git_utils import commit_files_isolated_with_retry
from ticket_system.lib.messages import ErrorMessages, format_error
from ticket_system.lib.write_scope import (
    out_of_scope_files as _out_of_scope_files,
    resolve_repo_root,
    to_repo_relative as _to_repo_relative,
    unsafe_paths,
)
from ticket_system.lib.paths import get_ticket_path, get_ticket_state_root
from ticket_system.lib.project_root import resolve_project_cwd
from ticket_system.lib.topic_assignments import TOPIC_ASSIGNMENTS_RELATIVE_PATH
from ticket_system.lib.worklog_appender import _build_worklog_path
from ticket_system.lib.ticket_loader import load_ticket


FAILURE_CRITERIA = "criteria"
FAILURE_ENVIRONMENT = "environment"

# 判準性拒絕：命令正在執行範圍保護，走 fallback 等於繞過該保護。
CRITERIA_REJECTION_GUIDANCE = (
    "[NEXT] 此為範圍判準拒絕，不得改走 fallback（裸 git commit）；"
    "請停手回報 PM，以 set-where 補宣告，或從輸入移除該檔案後重跑本命令。"
)
# 事件層守衛中止：同屬判準性，但處置不是補 where.files 宣告，故另設指引。
# 須對兩種來源都成立：內容檢查命中、合併閘門持有名額。
HOOK_REJECTION_GUIDANCE = (
    "[NEXT] 提交被事件層守衛中止；不得改走 fallback，也不要原樣立即重跑；"
    "依上方守衛訊息處置後重新提交（內容被拒時修正內容，合併閘門持有名額時等名額釋放）。"
)
# 提交前檢查（hook 測試、tracking_schema）擋下：同屬判準性，處置是修正內容。
GATE_REJECTION_GUIDANCE = (
    "[NEXT] 提交前檢查未通過，未提交；不得改走 fallback（裸 git commit），"
    "也不要原樣重跑；依上方訊息修正後重新提交。"
)
HOOK_TEST_GATE = ".claude/hooks/hooks-test-gate-hook.py"
SCHEMA_GATE = ".claude/hooks/tracking-schema-json-staleness-guard-hook.py"
SCHEMA_SOURCE = ".claude/skills/doc/doc_system/core/tracking_schema.py"
_HOOK_FILE_RE = re.compile(r"\.claude/hooks/([\w.\-]+\.py)")
GUARD_RELAY_HEADER = "[track commit] reference-transaction 輸出："
# 環境性失敗：隔離索引機制本身故障，範圍判準已通過。
ENVIRONMENT_FAILURE_GUIDANCE = (
    "[NEXT] 此為環境性失敗；請先重跑本命令（index.lock／HEAD 競爭通常重跑即成功），"
    "持續失敗才走規則七 fallback。"
)

FAILURE_WORKTREE_CHANGED = "worktree_changed"
WORKTREE_CHANGED_GUIDANCE = (
    "[NEXT] 重試前的提交前檢查不涵蓋改後內容；請重跑本命令（會重新檢查），"
    "不得改走 fallback（裸 git commit）。"
)

_ENVIRONMENT_KINDS = frozenset({FAILURE_CAS, FAILURE_GIT_STEP})


def classify_failure(failure_kind: Optional[str]) -> str:
    """依 ``failure_kind`` 將失敗分為判準性或環境性。

    只讀結構化欄位。僅明確的環境類型判為環境性；None 或無法辨識者
    fail-closed 歸判準性（不引導走 fallback，停手回報）。
    """
    if failure_kind in _ENVIRONMENT_KINDS:
        return FAILURE_ENVIRONMENT
    return FAILURE_CRITERIA


def _resolve_repo_root(worktree: Optional[str]) -> Optional[str]:
    """解析本次提交操作的 repo root。

    ``--worktree`` 未指定時沿用既有行為（``resolve_project_cwd()``，即
    process cwd 所屬 repo；agent 慣例於主 repo cwd 執行 ticket CLI，故此
    路徑恆解析為主 repo）。``--worktree`` 指定時改以該路徑對應的 git
    repo root 為準，讓後續所有 git 操作（read-tree/add/diff/空 tree 比對）
    綁定在檔案實際變更所在的 linked worktree，而非主 repo working tree
    （根因：linked worktree 有獨立 working tree 與 index，主 repo
    working tree 對 worktree 內的變更零感知）。

    Returns:
        repo root 絕對路徑；``--worktree`` 指定但非合法 git 目錄時回傳
        None（呼叫端應視為錯誤並拒絕提交）。
    """
    return resolve_repo_root(worktree, resolve_project_cwd())


def _own_ticket_md(version: str, ticket_id: str, repo_root: str) -> str:
    """票自身 md 的 repo-relative posix 路徑（隱含可寫範圍，不需 ::write）。

    get_ticket_path 依主 repo 解析；linked worktree 下該絕對路徑落在
    repo_root 之外時，改以票務狀態根目錄為基準取相對路徑（相對部分相同）。
    """
    abs_path = str(get_ticket_path(version, ticket_id))
    rel = _to_repo_relative(abs_path, repo_root, repo_root)
    if rel.startswith(".."):
        rel = _to_repo_relative(abs_path, str(get_ticket_state_root()), repo_root)
    return rel


def _cli_managed_paths(version: str, ticket_id: str, repo_root: str) -> set:
    """CLI 自己寫入的檔案（隱含可寫，不需列入 where.files），repo-relative posix。

    票自身 md、票所屬版本的工作日誌、topic-assignments.txt。complete／create
    收尾 CAS 失敗的補救指令會同時帶這幾個檔；不放行則照抄補救指令仍被拒。
    清單固定三項，不放寬到任意 docs/ 路徑（他票票檔與一般 docs 檔仍須在 where.files）。
    """
    worklog = _to_repo_relative(
        str(_build_worklog_path(version)), str(get_ticket_state_root()), repo_root
    )
    return {
        _own_ticket_md(version, ticket_id, repo_root),
        worklog,
        TOPIC_ASSIGNMENTS_RELATIVE_PATH,
    }


def _git_status_porcelain(repo_root: str) -> str:
    """回傳 `git status --porcelain -z` 原始輸出（NUL 分隔、路徑不跳脫），
    供展開目錄型宣告為具體變更檔案清單。獨立為模組層函式以便測試 monkeypatch。"""
    result = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--no-renames"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout


def _other_ticket_declared_files(own_ticket_id: str) -> Set[str]:
    """讀取 `.claude/dispatch-active.json`，回傳除本票外其他活躍派發宣告的
    where.files 路徑集合（已剝除 `::read`／`::write` 標記）。

    目錄型宣告展開（`_expand_directory_to_changed_files`）原以
    `git status --porcelain` 取整個目錄下全部變更檔，無 session／
    where.files 歸屬過濾，並行下會把他 session 的變更一併吸入本次提交
    （Round 3 finding 3-B B1）。本函式提供排除集合：目錄展開時，凡命中
    其他活躍派發（`ticket_id` 不等於本票）宣告路徑的變更檔一律排除，
    使目錄展開只保留「未被他票宣告」的變更（本票或無人宣告皆保留，
    僅排除已知歸屬他票者，非要求逐檔正向證明歸屬本票——registry 無法
    做到後者）。

    讀取失敗（檔案不存在／JSON 格式錯誤／結構不符）一律視為無其他
    派發，回傳空集合（fail-open）：目錄展開的安全邊界仍是 where.files
    子集檢查（`_out_of_scope_files`），本過濾為並行防護的加強層，不因
    registry 讀取失敗而擋下本應正常提交。
    """
    dispatch_file = get_ticket_state_root() / ".claude" / "dispatch-active.json"
    try:
        raw = dispatch_file.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return set()

    if not isinstance(data, dict):
        return set()
    dispatches = data.get("dispatches")
    if not isinstance(dispatches, list):
        return set()

    other_files: Set[str] = set()
    for entry in dispatches:
        if not isinstance(entry, dict):
            continue
        if entry.get("ticket_id") == own_ticket_id:
            continue
        files = entry.get("files")
        if not isinstance(files, list):
            continue
        for f in files:
            path, _ = parse_file_intent(str(f))
            other_files.add(path)
    return other_files


def _expand_directory_to_changed_files(
    directory: str, repo_root: str, exclude: Optional[Set[str]] = None
) -> List[str]:
    """將目錄型宣告展開為該目錄底下、working tree 對 HEAD 有變更（含未
    追蹤）的具體檔案清單。

    commit_files_isolated 的自我驗證比對 `git diff --name-only` 的實際
    變更檔案，目錄字面值永遠不會出現在該輸出中，直接傳目錄本身必然自我
    驗證失敗。在呼叫端先展開為具體檔案，讓 commit_files_isolated 恆收到
    與其自我驗證邏輯同構的輸入，不改動該函式既有的精確比對契約（隔離
    索引 CAS 三要件之一）。

    `exclude`：其他活躍派發宣告的路徑集合（見 `_other_ticket_declared_files`），
    命中則跳過，避免並行下把他 session 的變更一併展開進本次提交
    （3-B B1）。為 None 時等同空集合（既有行為不變）。
    """
    status_out = _git_status_porcelain(repo_root)
    exclude = exclude or set()
    changed = []
    for line in status_out.split("\0"):
        if len(line) < 4:
            continue
        # 解析依賴 _git_status_porcelain 帶 --no-renames：拿掉該旗標，R 項
        # 會帶出舊名（多一段 NUL 欄位），line[3:] 會截壞路徑。
        path = line[3:]
        if not files_intersect(path, directory):
            continue
        if any(files_intersect(path, other) for other in exclude):
            continue
        changed.append(path)
    return changed


def _expand_directories(
    input_files: List[str], repo_root: str, base_dir: str, own_ticket_id: str
) -> List[str]:
    """將 input_files 中屬目錄的項目展開為具體變更檔案，其餘項目原樣
    保留。回傳恆為具體檔案路徑清單（可能為空，呼叫端需另行判斷）。

    `_other_ticket_declared_files` 僅在確實需要展開目錄時才呼叫一次
    （lazy，非目錄型輸入不觸發 registry 讀取），排除結果套用至本次呼叫
    中所有目錄型宣告的展開。
    """
    exclude: Optional[Set[str]] = None
    expanded: List[str] = []
    for orig in input_files:
        normalized = _to_repo_relative(orig, repo_root, base_dir)
        abs_path = os.path.join(repo_root, normalized)
        if os.path.isdir(abs_path):
            if exclude is None:
                exclude = _other_ticket_declared_files(own_ticket_id)
            expanded.extend(
                _expand_directory_to_changed_files(normalized, repo_root, exclude)
            )
        else:
            expanded.append(normalized)
    return expanded


def _head_lines(rel: str, repo_root: str) -> List[str]:
    """HEAD 版本的檔案各行；HEAD 無此檔（新檔）回傳空清單。"""
    result = subprocess.run(
        ["git", "show", f"HEAD:{rel}"],
        cwd=repo_root, capture_output=True, text=True, check=False,
    )
    return result.stdout.splitlines() if result.returncode == 0 else []


def _own_new_lines(
    rel: str, repo_root: str, is_own_line: Callable[[str], bool]
) -> List[str]:
    """工作區相對 HEAD 新增、且 is_own_line 判定屬本票的行（保留工作區行序）。"""
    try:
        with open(os.path.join(repo_root, rel), encoding="utf-8") as fh:
            work = fh.read().splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        print(f"[WARNING] 無法讀取共用檔 {rel}：{exc}，視為無本票的行")
        return []
    budget = Counter(_head_lines(rel, repo_root))
    own: List[str] = []
    for line in work:
        if budget[line] > 0:
            budget[line] -= 1  # HEAD 已有的行
        elif is_own_line(line):
            own.append(line)
    return own


def _own_deleted_lines(
    rel: str, repo_root: str, is_own_line: Callable[[str], bool]
) -> List[str]:
    """HEAD 有、工作區已無，且 is_own_line 判定屬本票的行（追加機制無法提交）。"""
    try:
        with open(os.path.join(repo_root, rel), encoding="utf-8") as fh:
            work = Counter(fh.read().splitlines())
    except (OSError, UnicodeDecodeError):
        return []  # 讀不到工作區：_own_new_lines 已警告，不重複判定刪除
    deleted: List[str] = []
    for line in _head_lines(rel, repo_root):
        if work[line] > 0:
            work[line] -= 1
        elif is_own_line(line):
            deleted.append(line)
    return deleted


def _warn_uncommitted_deletions(rel: str, deleted: List[str]) -> None:
    """列出改寫／刪除後仍留在 HEAD 的本票行。"""
    print(
        f"[WARNING] 共用檔 {rel} 有 {len(deleted)} 行本票行的未提交的刪除"
        "（共用檔只追加新行，舊行仍留在 HEAD）："
    )
    for line in deleted:
        print(f"  - {line}")


def _ticket_id_pattern(ticket_id: str) -> "re.Pattern[str]":
    """票 ID 字面比對（排除較長 ID 的前綴命中與 `.N` 子票）。"""
    return re.compile(rf"(?<![\w.-]){re.escape(ticket_id)}(?![\w-]|\.\d)")


def _split_shared_append_files(
    files: List[str], ticket_id: str, version: str, repo_root: str
) -> Tuple[List[str], Dict[str, AppendSpec]]:
    """把 append-only 共用檔（topic-assignments、版本工作日誌）從整檔提交
    路徑移出，改成只追加本票的行（他票未提交的行留在工作區）。

    topic 行以票 ID 為首欄；工作日誌行含票 ID。共用檔無本票的行時不提交
    該檔並輸出提示。
    """
    worklog = _to_repo_relative(
        str(_build_worklog_path(version)), str(get_ticket_state_root()), repo_root
    )
    pattern = _ticket_id_pattern(ticket_id)
    rules: Dict[str, Callable[[str], bool]] = {
        TOPIC_ASSIGNMENTS_RELATIVE_PATH: lambda ln: (ln.split() or [""])[0] == ticket_id,
        worklog: lambda ln: bool(pattern.search(ln)),
    }
    paths: List[str] = []
    appends: Dict[str, AppendSpec] = {}
    for rel in files:
        rule = rules.get(rel)
        if rule is None:
            paths.append(rel)
            continue
        own = _own_new_lines(rel, repo_root, rule)
        deleted = _own_deleted_lines(rel, repo_root, rule)
        if deleted:
            _warn_uncommitted_deletions(rel, deleted)
        if own:
            appends[rel] = AppendSpec("".join(f"{ln}\n" for ln in own))
        else:
            print(f"[INFO] 共用檔 {rel} 無本票（{ticket_id}）新增的行，不提交該檔")
    return paths, appends


def _load_gate_module(rel: str, repo_root: str) -> Optional[ModuleType]:
    """以檔案路徑載入 repo_root 內的 hook 模組；檔案不存在時印一行並回傳 None。"""
    path = os.path.join(repo_root, rel)
    if not os.path.isfile(path):
        sys.stderr.write(f"[track commit] {rel} 不存在，略過該項提交前檢查\n")
        return None
    name = "track_commit_gate_" + re.sub(r"\W", "_", os.path.basename(rel)[:-3])
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@contextmanager
def _working_directory(path: str) -> Iterator[None]:
    """暫時切到 path。ticket shim 的行程 cwd 是 skill 目錄，hook 測試須在專案根執行。"""
    previous = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)


def _hook_test_block(files: List[str], repo_root: str) -> Optional[str]:
    """清單含 `.claude/hooks/` 直接子層的 *.py 時跑其對應測試；應阻擋時回傳訊息。

    判定無法執行（載入失敗、例外）時 fail-closed：無法驗證等同未通過。
    """
    touched = {
        m.group(1) for f in files
        if (m := _HOOK_FILE_RE.fullmatch(f)) and os.path.isfile(os.path.join(repo_root, f))
    }
    if not touched:
        return None
    try:
        gate = _load_gate_module(HOOK_TEST_GATE, repo_root)
        if gate is None:
            return None
        logger = gate.setup_hook_logging(gate.HOOK_NAME)
        logger.info("track commit 呼叫判定：%s", sorted(touched))
        with _working_directory(repo_root):
            blocked, message = gate.evaluate_touched_hooks(touched, repo_root, logger)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — 無法驗證等同未通過，原因隨阻擋訊息印出
        return f"hook 測試的判定無法執行，無法驗證等同未通過：{type(exc).__name__}: {exc}"
    if blocked:
        return message
    if message:
        sys.stderr.write(message + "\n")
    return None


def _schema_block(files: List[str], repo_root: str) -> Optional[str]:
    """清單含 tracking_schema.py 時比對 JSON 是否過期；應阻擋時回傳訊息。

    預期值無法計算、判定無法執行時 fail-open：放行並在 stderr 印原因。
    """
    if SCHEMA_SOURCE not in files:
        return None
    # hook 的 logger 只把 CRITICAL 送 stderr；放行原因是 WARNING，另掛輸出
    relay = logging.StreamHandler(sys.stderr)
    relay.setLevel(logging.WARNING)
    relay.setFormatter(logging.Formatter("[track commit] %(message)s"))
    try:
        gate = _load_gate_module(SCHEMA_GATE, repo_root)
        if gate is None:
            return None
        logger = gate.setup_hook_logging(gate.HOOK_NAME)
        logger.info("track commit 呼叫判定：%s", SCHEMA_SOURCE)
        logger.addHandler(relay)
        try:
            return gate.evaluate_schema_staleness(Path(repo_root), logger)
        finally:
            logger.removeHandler(relay)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — 沿用原 hook 的 fail-open，原因寫 stderr
        sys.stderr.write(
            f"[track commit] tracking_schema 過期檢查無法執行，放行：{type(exc).__name__}: {exc}\n")
        return None


def _pre_commit_blocks(files: List[str], repo_root: str) -> List[str]:
    """提交前檢查的阻擋訊息；全部通過或清單不含相關檔案時為空清單。

    這兩類檔在 `git commit` 路徑由 PreToolUse hook 檢查；本命令不含該字面，
    故以自己的檔案清單直接呼叫同一判定函式。
    """
    blocks = (_hook_test_block(files, repo_root), _schema_block(files, repo_root))
    return [b for b in blocks if b]


def _relay_guard_stderr(result: Dict[str, object]) -> None:
    """以 track commit 的標頭轉印守衛輸出。"""
    relay_guard_stderr(result, GUARD_RELAY_HEADER)


def _join_message_parts(raw: "str | List[str]") -> Optional[str]:
    """依 git 慣例以空行合併多個 -m；字串視為單段。任一段空白時回傳 None。"""
    parts = [raw] if isinstance(raw, str) else raw
    if any(not part.strip() for part in parts):
        return None
    return "\n\n".join(parts)


def _file_fingerprint(path: str) -> Tuple[bool, str]:
    """回傳 ``(是否為符號連結, 內容指紋)``；不存在或讀不到以錯誤類別名表示。"""
    is_link = os.path.islink(path)
    try:
        if is_link:
            return is_link, os.readlink(path)
        with open(path, "rb") as fh:
            return is_link, hashlib.sha256(fh.read()).hexdigest()
    except OSError as exc:
        return is_link, type(exc).__name__


def _commit_if_unchanged(paths: List[str], repo_root: str) -> Callable[..., Dict[str, object]]:
    """包住 ``commit_files_isolated``：第二次以後的嘗試先核對 ``paths`` 未變。

    提交前三項檢查只涵蓋呼叫本函式當下的內容，而每次嘗試都重讀工作區；重試期間
    被改即回傳不可重試的失敗（訊息不含鎖或 CAS 字樣），由呼叫端要求重跑。
    """

    def snapshot() -> Dict[str, Tuple[bool, str]]:
        return {p: _file_fingerprint(os.path.join(repo_root, p)) for p in paths}

    checked = snapshot()
    attempted = False

    def commit(*args, **kwargs) -> Dict[str, object]:
        nonlocal attempted
        if attempted:
            current = snapshot()
            changed = [p for p in paths if current[p] != checked[p]]
            if changed:
                return {
                    "status": "failed",
                    "commit_sha": None,
                    "failure_kind": FAILURE_WORKTREE_CHANGED,
                    "error": "工作區在重試期間被改，未提交：" + ", ".join(changed),
                }
        attempted = True
        return commit_files_isolated(*args, **kwargs)

    return commit


def execute_commit(args: argparse.Namespace, version: str) -> int:
    """`ticket track commit <ticket-id> -m <msg> -- <files>`：驗證 files
    為 where.files 寫入子集後，透過 commit_files_isolated 隔離提交。

    Returns:
        0：commit 成功或空 tree 短路（視為成功，無需提交）
        1：-m 任一段空白 / ticket 不存在 / where.files 未宣告 / 檔案超出宣告範圍 /
           提交失敗
    """
    joined_message = _join_message_parts(args.message)
    if joined_message is None:
        print("[ERROR] -m 訊息為空或僅空白，拒絕提交")
        return 1

    ticket = load_ticket(version, args.ticket_id)
    if not ticket:
        print(format_error(ErrorMessages.TICKET_NOT_FOUND, ticket_id=args.ticket_id))
        return 1

    worktree = getattr(args, "worktree", None)
    repo_root = _resolve_repo_root(worktree)
    if repo_root is None:
        print(
            f"[ERROR] --worktree {worktree} 不是合法的 git 目錄，或不屬本 repo 的 "
            "git worktree list（rev-parse／worktree list 失敗亦拒絕），拒絕提交"
        )
        return 1

    declared = set(write_files(ticket))
    # base_dir 固定為 repo_root（而非 os.getcwd()）：ticket shim 透過
    # `uv run --directory <skill_dir>` 呼叫，process 實際 cwd 會被切換到
    # skill_dir，與呼叫者鍵入指令時所在目錄（通常是 repo 根）不同。
    # where.files 宣告值本身即為 repo-root-relative 路徑，files 引數依
    # 慣例採同一格式，故兩側一律以 repo_root 為基準正規化，
    # 不依賴易被 shim 改變的 os.getcwd()。
    base_dir = repo_root
    normalized_declared = {
        _to_repo_relative(p, repo_root, repo_root) for p in declared
    }

    own_md = _own_ticket_md(version, args.ticket_id, repo_root)
    implicit_writable = _cli_managed_paths(version, args.ticket_id, repo_root)
    non_own_inputs = [
        f for f in args.files
        if _to_repo_relative(f, repo_root, base_dir) not in implicit_writable
    ]
    own_md_inputs = [
        f for f in args.files if _to_repo_relative(f, repo_root, base_dir) == own_md
    ]

    # 票面依 root 分離設計由主 repo CLI 寫入並自動提交；linked worktree 內的
    # 票面只可能是舊副本，提交它會使合回 main 的票面狀態倒退。
    if worktree and own_md_inputs:
        print(
            f"[ERROR] Ticket {args.ticket_id} 的票面不可在 worktree 提交：票面由主 repo "
            "CLI 寫入並自動提交，worktree 內的副本是舊版本，提交會使合回 main 的"
            "票面狀態倒退。請從輸入移除票面，只提交產品檔。\n"
            + CRITERIA_REJECTION_GUIDANCE
        )
        return 1

    # 「未宣告」以使用者宣告集合為準；輸入僅票自身 md 時不視為未宣告。
    if not normalized_declared and non_own_inputs:
        message = (
            f"[ERROR] Ticket {args.ticket_id} 的 where.files 未宣告任何寫入路徑，"
            "無法判斷提交範圍是否合法，拒絕提交"
        )
        if ticket.get("type") == "ANA":
            # ANA 型 where.files 預設全為唯讀（file_conflict._default_intent），
            # 逐檔未標 ::write 時 write_files() 恆回空集合——即使檔案清單本身
            # 非空。不補這段說明，讀者看到「未宣告任何寫入路徑」會誤判為 CLI
            # bug（本 session 已有兩個代理人各自誤判並繞道）。
            message += (
                "\n[NOTE] 本票為 ANA 型，where.files 預設唯讀（用於標記影響面，"
                "非寫入意圖）；若確有寫入需求，請於該路徑後加 ::write 標記，"
                "例如：path/to/file.py::write"
            )
        print(message + "\n" + CRITERIA_REJECTION_GUIDANCE)
        return 1

    out_of_scope = _out_of_scope_files(
        args.files, normalized_declared | implicit_writable, repo_root, base_dir
    )
    if out_of_scope:
        print(
            "[ERROR] 以下檔案不在 ticket where.files 宣告的寫入範圍內，拒絕提交：\n"
            + "\n".join(f"  - {f}" for f in out_of_scope)
            + "\n宣告範圍：\n"
            + "\n".join(f"  - {f}" for f in sorted(normalized_declared))
            + "\n"
            + CRITERIA_REJECTION_GUIDANCE
        )
        return 1

    unsafe = unsafe_paths(args.files, repo_root, base_dir)

    # 目錄型輸入展開為具體變更檔案：commit_files_isolated 的自我驗證比對
    # 精確檔案清單，目錄字面值不會出現在該比對結果中（見
    # _expand_directory_to_changed_files docstring）。展開後恆為具體檔案。
    normalized_input = _expand_directories(
        args.files, repo_root, base_dir, args.ticket_id
    )
    # 展開結果（git status 列出的 symlink 項目）須再過同一判準
    unsafe += [
        f for f in unsafe_paths(normalized_input, repo_root, repo_root)
        if f not in unsafe
    ]
    if unsafe:
        print(
            "[ERROR] 以下檔案是 symlink 或解析後落在 repo 之外，拒絕提交：\n"
            + "\n".join(f"  - {f}" for f in unsafe)
            + "\n"
            + CRITERIA_REJECTION_GUIDANCE
        )
        return 1
    if not normalized_input:
        print(
            "[ERROR] 宣告範圍內的目錄底下無任何變更檔案，無可提交內容，拒絕提交：\n"
            + "\n".join(f"  - {f}" for f in args.files)
        )
        return 1

    normalized_input, append_lines = _split_shared_append_files(
        normalized_input, args.ticket_id, version, repo_root
    )
    if not normalized_input and not append_lines:
        print("[INFO] 無可提交內容（共用檔沒有本票的行），未提交")
        return 0
    if not normalized_input:
        # commit_files_isolated 在 paths 為空時直接回 empty、不處理 append_lines；
        # 以票自身 md 作主路徑（內容未變時淨變更為零，屬合法）。
        # worktree 內票面是舊副本（見上方票面拒絕），不可借作主路徑。
        if worktree:
            print(
                "[ERROR] worktree 模式下只提交共用檔的本票行需要主路徑，但票面副本不可"
                "在 worktree 提交；請連同產品檔一起提交，或在主 repo 執行"
            )
            return 1
        if not os.path.isfile(os.path.join(repo_root, own_md)):
            print(f"[ERROR] 只提交共用檔的本票行需要主路徑，但票面 {own_md} 不存在於 {repo_root}")
            return 1
        normalized_input = [own_md]

    blocks = _pre_commit_blocks(normalized_input, repo_root)
    if blocks:
        print("[ERROR] 提交前檢查未通過，拒絕提交：\n" + "\n\n".join(blocks)
              + "\n" + GATE_REJECTION_GUIDANCE)
        return 1

    message, attribution_warning = apply_attribution(joined_message, repo_root)
    if attribution_warning:
        print(attribution_warning)
    result = commit_files_isolated_with_retry(
        _commit_if_unchanged(normalized_input, repo_root),
        normalized_input,
        message,
        args.ticket_id,
        repo_root,
        log_path=str(get_ticket_path(version, args.ticket_id)),
        append_lines=append_lines or None,
        relay_header=None,
    )
    status = result["status"]
    if status == "committed":
        print(f"[OK] 已提交 {result['commit_sha']}")
        for p in list(normalized_input) + list(append_lines):
            print(f"  - {p}")
        _relay_guard_stderr(result)
        return 0
    if status == "empty":
        # 3-H 案 3：主倉庫 cwd 對 linked worktree 內的變更零感知，未帶
        # --worktree 時空 tree 短路與「內容真的與 HEAD 相同」同形，僅憑
        # exit code 0 無法區分。明確在 stdout 提示，避免代理人把此 exit 0
        # 誤判為「已提交」（危險答案：exit 0 判定成功 -> complete -> worktree
        # 分支零 commit）。
        print(
            "[INFO] 檔案內容與 HEAD 相同，無需提交（空 tree 短路）。"
            "若變更實際發生在 linked worktree 但未帶 --worktree，"
            "本命令對該變更零感知；請確認已加 --worktree <worktree 絕對路徑>。"
        )
        return 0

    print(f"[ERROR] 提交失敗：{result['error']}")
    failure_kind = result.get("failure_kind")
    if failure_kind == FAILURE_HOOK_REJECTED:
        print(HOOK_REJECTION_GUIDANCE)
    elif failure_kind == FAILURE_WORKTREE_CHANGED:
        print(WORKTREE_CHANGED_GUIDANCE)
    elif classify_failure(failure_kind) == FAILURE_CRITERIA:
        print(CRITERIA_REJECTION_GUIDANCE)
    else:
        print(ENVIRONMENT_FAILURE_GUIDANCE)
    return 1


def register_commit_command(subparsers: "argparse._SubParsersAction") -> None:
    """註冊 commit 子命令。"""
    p_commit = subparsers.add_parser(
        "commit",
        help="以隔離索引提交 where.files 子集內的指定檔案（不觸碰共用 index）",
    )
    p_commit.add_argument("ticket_id", help="Ticket ID")
    p_commit.add_argument(
        "-m",
        "--message",
        dest="message",
        required=True,
        action="append",
        help="commit message；可重複給，各段以一個空行相接",
    )
    p_commit.add_argument(
        "--worktree",
        dest="worktree",
        default=None,
        help=(
            "檔案實際變更所在的 linked worktree 絕對路徑。ticket CLI 慣例於"
            "主 repo cwd 執行，若變更發生在 linked worktree（而非主 repo），"
            "必須指定此參數，否則 git 操作會綁定在主 repo working tree，對"
            "worktree 內的新檔/修改一律讀不到（新檔無法 add、已修改檔誤判"
            "空 tree 短路）"
        ),
    )
    p_commit.add_argument(
        "files",
        nargs="+",
        help="欲提交的檔案路徑（須為 ticket where.files 寫入子集，超出範圍拒絕提交）",
    )
