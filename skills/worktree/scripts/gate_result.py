"""
套件結果：失敗摘要與輸出保存、耗時預估、閘門結果行。
"""

import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # .claude/，供 import lib

try:
    from .gate_common import (
        HANG_RC, HANG_STATUS, SUITE_FLUTTER, SUITE_HOOKS, SUITE_SCRIPTS, SUITE_TIMEOUT_SECONDS,
        _FAILED_ITEMS_MAX, _LAST_LINE_MAX_CHARS, _LOG_FILE, _OUTPUT_TAIL_LINES, _PARTIAL_SUFFIX,
        _git,
    )
    from .gate_snapshot import _snapshot_warning
    from .merge_cas import (
        CAUSE_OTHER, ENV_ERROR_ADVICE, KIND_ENV_ERROR, KIND_NOT_EXECUTED, KIND_RED, KIND_UNDETERMINED,
        SLOT_WAIT_TIMEOUT_TEXT, UNDETERMINED_MARKER, SuiteVerdict,
    )
except ImportError:
    from gate_common import (
        HANG_RC, HANG_STATUS, SUITE_FLUTTER, SUITE_HOOKS, SUITE_SCRIPTS, SUITE_TIMEOUT_SECONDS,
        _FAILED_ITEMS_MAX, _LAST_LINE_MAX_CHARS, _LOG_FILE, _OUTPUT_TAIL_LINES, _PARTIAL_SUFFIX,
        _git,
    )
    from gate_snapshot import _snapshot_warning
    from merge_cas import (
        CAUSE_OTHER, ENV_ERROR_ADVICE, KIND_ENV_ERROR, KIND_NOT_EXECUTED, KIND_RED, KIND_UNDETERMINED,
        SLOT_WAIT_TIMEOUT_TEXT, UNDETERMINED_MARKER, SuiteVerdict,
    )


_TEST_ID_LINE = re.compile(r"^\S+::\S+\s*$")


def last_started_test(output: str) -> Optional[str]:
    """pytest -v 輸出中最後開始而未結束的測試：測試名先印出，結果接在同一行，沒有結果的最後一行即是。"""
    lines = [ln for ln in output.splitlines() if ln.strip()]
    if lines and _TEST_ID_LINE.match(lines[-1]):
        return lines[-1].strip()
    return None


def last_output_line(output: str) -> str:
    """最後一個非空行；單行、不含全形「｜」（結果行以它分欄），過長截斷。"""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    if not lines:
        return ""
    return lines[-1].replace("｜", "|")[:_LAST_LINE_MAX_CHARS]


def _failed_items(output: str, failure: Optional["re.Pattern"] = None) -> list:
    """從輸出摘出失敗項：宣告的 failure 正規式優先；否則 pytest／flutter 規則（含 E 行）；再退回輸出尾段。"""
    lines = output.splitlines()
    if failure is not None:
        declared = [ln.strip() for ln in lines if failure.search(ln)]
        if declared:
            return declared[:_FAILED_ITEMS_MAX]
    items = [ln.strip() for ln in lines if ln.startswith("FAILED ") or "[E]" in ln]
    items += [ln.rstrip() for ln in lines if ln.startswith("E  ")]
    if not items:
        # 排除 run-with-timeout 的名額等待訊息（接在測試輸出之後，會被誤當成失敗資訊）
        body = [ln for ln in lines if ln.strip() and not ln.startswith("run-with-timeout:")]
        if not body:
            return ["未能抽取失敗名稱：輸出為空"]
        items = ["未能抽取失敗名稱，以下為輸出尾段"] + body[-_OUTPUT_TAIL_LINES:]
    return items[:_FAILED_ITEMS_MAX]


_FAILURE_DIR = ".claude/logs/merge-gate-failures"
_MEMORY_PROBE_TIMEOUT_SECONDS = 10
_PAGEOUTS_LINE = re.compile(r"^Pageouts:\s*(\d+)", re.MULTILINE)
_MEMORY_FREE_LINE = re.compile(r"^System-wide memory free percentage:.*$", re.MULTILINE)


def _probe(argv: list) -> str:
    """執行唯讀記憶體探針；取不到（非 macOS、命令缺、逾時）回空字串並寫 stderr，不影響閘門判定。"""
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                              timeout=_MEMORY_PROBE_TIMEOUT_SECONDS)
        return proc.stdout or ""
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"[WARNING] merge-gate 記憶體快照 {argv[0]} 取得失敗（fail-open）：{exc}\n")
        return ""


def memory_snapshot() -> str:
    """紅燈當下的 memory_pressure 摘要與 vm_stat pageouts 計數，供比對失敗時點是否落在換頁激增時段。"""
    pressure = _MEMORY_FREE_LINE.search(_probe(["memory_pressure"]))
    pageouts = _PAGEOUTS_LINE.search(_probe(["vm_stat"]))
    swap = _probe(["sysctl", "vm.swapusage"]).strip()
    return (f"memory_pressure: {pressure.group(0).strip() if pressure else '取不到'}\n"
            f"vm_stat pageouts: {pageouts.group(1) if pageouts else '取不到'}\n"
            f"swap: {swap or '取不到'}")


def failure_output_path(log_root: str, tag: str, suite: str) -> str:
    """失敗細節旁置檔的正式路徑；執行中的輸出寫在同名加 .partial 的檔。"""
    safe_suite = re.sub(r"[^A-Za-z0-9_.-]", "_", suite)
    return str(Path(log_root) / _FAILURE_DIR / f"{tag[:12]}-{safe_suite}.log")


def discard_partial(path: str) -> None:
    """移除 <路徑>.partial；不存在視為已清；移除失敗只警告。"""
    if not path:
        return
    try:
        Path(path + _PARTIAL_SUFFIX).unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(f"[WARNING] merge-gate 輸出旁置檔 {path}{_PARTIAL_SUFFIX} 移除失敗：{exc}\n")


def save_failure_output(log_root: str, tag: str, suite: str, rc: int, output: str, snapshot: str = "") -> str:
    """紅燈、卡住、逾時時把全輸出（附記憶體快照與程序快照）寫入旁置檔，回傳路徑；寫入失敗回空字串（只警告）。

    寫入成功即移除同名的 .partial；失敗時保留 .partial，輸出不致遺失。
    """
    if not log_root:
        sys.stderr.write("[WARNING] merge-gate 無 log_root，略過失敗細節旁置檔\n")
        return ""
    path = Path(failure_output_path(log_root, tag, suite))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        header = (f"# suite={suite} exit={rc} time={time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
                  f"{memory_snapshot()}\n")
        if snapshot:
            header += f"---- 程序快照（終止前） ----\n{snapshot}\n"
        path.write_text(header + "---- 全輸出 ----\n" + output, encoding="utf-8")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] merge-gate 失敗細節旁置檔寫入失敗：{exc}\n")
        return ""
    discard_partial(str(path))
    return str(path)


FAILURE_REF_NAMESPACE = "refs/merge-gate-failures"
FAILURE_REF_RETENTION_SECONDS = 30 * 24 * 3600
_FULL_SHA = re.compile(r"[0-9a-f]{40}")


def _prune_failure_refs(repo: str, now: float) -> None:
    """刪除 committer date 超過保留期的 ref；失敗只警告。"""
    listing = _git(["for-each-ref", "--format=%(refname) %(committerdate:unix)", FAILURE_REF_NAMESPACE], repo)
    if listing.returncode != 0:
        raise OSError(listing.stderr.decode(errors="replace").strip() or "for-each-ref 失敗")
    for line in listing.stdout.decode().splitlines():
        name, _, stamp = line.partition(" ")
        if stamp.isdigit() and now - int(stamp) > FAILURE_REF_RETENTION_SECONDS:
            _git(["update-ref", "-d", name], repo)


def preserve_failure_commit(repo: str, commit: str, now: Optional[float] = None) -> str:
    """紅燈時建 refs/merge-gate-failures/<sha> 保住合併 commit（gc 後仍可回放），回傳 ref 名。

    建立失敗回空字串並寫 stderr 與 worktree-merge.log（fail-open，不改變閘門結果）；
    建立後順手清理超過 30 天的舊 ref，清理失敗只警告。
    """
    if not _FULL_SHA.fullmatch(commit or ""):
        return ""
    ref = f"{FAILURE_REF_NAMESPACE}/{commit}"
    try:
        proc = _git(["update-ref", ref, commit], repo)
        if proc.returncode != 0:
            raise OSError(proc.stderr.decode(errors="replace").strip() or f"exit {proc.returncode}")
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"紅燈合併 commit 保留 ref {ref} 建立失敗（{exc}）；gc 後該 commit 可能不可回放")
        return ""
    try:
        _prune_failure_refs(repo, time.time() if now is None else now)
    except (subprocess.TimeoutExpired, OSError) as exc:
        _snapshot_warning(repo, f"過期 {FAILURE_REF_NAMESPACE} 清理失敗（{exc}）")
    return ref


def _not_executed_verdict(suite: str) -> SuiteVerdict:
    return SuiteVerdict(KIND_NOT_EXECUTED, f"[{suite}] {SLOT_WAIT_TIMEOUT_TEXT}，全套件未執行")


ENV_FREE_DISK_MIN_BYTES = 1024 ** 3
_ENV_OUTPUT_MARKERS = ("No space left on device", "[Errno 28]", "Cannot allocate memory", "[Errno 12]")
ENV_DETAIL_HEAD = "判定依據："
_GIB = 1024 ** 3
_SWAP_USED = re.compile(r"used = (\S+)")


def _free_disk_bytes(path: str) -> Optional[int]:
    """path 所在磁碟的可用位元組；讀不到回 None。測試以替換本函式模擬低磁碟。"""
    try:
        return shutil.disk_usage(path).free
    except OSError as exc:
        sys.stderr.write(f"[WARNING] merge-gate 可用磁碟取得失敗（{path}）：{exc}\n")
        return None


def env_error_detail(output: str, snapshot: str) -> str:
    """沒有測試摘要的失敗是否為環境錯誤：回命中的字樣或可用磁碟；不是（含讀不到磁碟）回空字串。"""
    for marker in _ENV_OUTPUT_MARKERS:
        if marker in output:
            return f"輸出含「{marker}」"
    free = _free_disk_bytes(snapshot)
    if free is not None and free < ENV_FREE_DISK_MIN_BYTES:
        return f"可用磁碟 {free / _GIB:.2f} GiB 低於 {ENV_FREE_DISK_MIN_BYTES / _GIB:g} GiB"
    return ""


def resource_line(disk_path: str) -> str:
    """失敗當下的負載、可用磁碟與 swap；取不到的欄寫「未知」。"""
    try:
        load = "/".join(f"{value:.2f}" for value in os.getloadavg())
    except (AttributeError, OSError):  # Windows 沒有此函式
        load = "未知"
    free = _free_disk_bytes(disk_path)
    disk = "未知" if free is None else f"{free / _GIB:.1f} GiB"
    swap = _SWAP_USED.search(_probe(["sysctl", "vm.swapusage"]))
    return f"資源：負載 {load}｜可用磁碟 {disk}｜swap {swap.group(1) if swap else '未知'}"


def _env_error_verdict(suite: str, rc: int, detail: str, disk_path: str, detail_path: str = "") -> SuiteVerdict:
    lines = [f"[{suite}] 環境錯誤（exit {rc}，沒有測試摘要）；{ENV_ERROR_ADVICE}",
             f"  {ENV_DETAIL_HEAD}{detail}", f"  {resource_line(disk_path)}"]
    if detail_path:
        lines.append(f"  全輸出與記憶體快照：{detail_path}")
    return SuiteVerdict(KIND_ENV_ERROR, "\n".join(lines))


def _rc_reason(suite: str, rc: int, output: str, detail_path: str = "",
               failure: Optional["re.Pattern"] = None, ref: str = "",
               subset_count: Optional[int] = None, disk_path: str = ".") -> str:
    """紅燈理由；subset_count 有值表示只跑了子集或只檢查改動檔（檔數）。disk_path 供資源行讀可用磁碟。"""
    head = f"全套件紅燈（exit {rc}）" if subset_count is None else f"測試子集紅燈（{subset_count} 檔，exit {rc}）"
    reason = f"[{suite}] {head}，失敗項：\n  " + "\n  ".join(_failed_items(output, failure))
    reason += f"\n  {resource_line(disk_path)}"
    if detail_path:
        reason += f"\n  全輸出與記憶體快照：{detail_path}"
    if ref:
        reason += f"\n  合併 commit 回放 ref：{ref}"
    return reason


def _hang_cause(limit: Optional[float]) -> str:
    shown = f"{limit:g} 秒" if limit is not None else "未知"
    return f"無輸出卡住（超過門檻 {shown}沒有新輸出，已記錄程序快照並終止程序群組）"


TIMEOUT_CAUSE = f"全套件逾時（{SUITE_TIMEOUT_SECONDS} 秒，總時長逾時）"


def tail_streams(outcome, output: str) -> tuple:
    """(判斷最後開始測試的文字, 取最後一行的文字)：以 stdout 為先（pytest -v 的測試名在 stdout，
    stderr 常有名額排隊提示）；最後一行在 stdout 無內容時才取 stderr。執行器沒有分開兩股輸出時用合併輸出。"""
    stdout = getattr(outcome, "stdout", None)
    if stdout is None:
        return output, output
    stderr = getattr(outcome, "stderr", "")
    return stdout, stdout if stdout.strip() else (stderr if stderr.strip() else output)


def _undetermined_reason(suite: str, streams: tuple, detail_path: str, cause: str, started_test: bool) -> str:
    """未判定的理由：標記起頭；寫明原因、最後開始而未結束的測試、最後一行與旁置檔。streams 見 tail_streams。"""
    lines = [f"{UNDETERMINED_MARKER} [{suite}] {cause}；測試沒有跑出結果，不是紅燈，不歸咎任何一張票"]
    started = last_started_test(streams[0]) if started_test else None
    if started:
        lines.append(f"  最後開始而未結束的測試：{started}")
    last = last_output_line(streams[1])
    if last:
        lines.append(f"  最後一行輸出：{last}")
    if detail_path:
        lines.append(f"  輸出旁置檔（含程序快照）：{detail_path}")
    return "\n".join(lines)


def _hang_summary(lead: str, streams: tuple, started_test: bool) -> str:
    """結果行的摘要欄：無輸出卡住與總時長逾時共用，lead 為原因；附最後開始的測試與最後一行；單行、不含「｜」。"""
    started = last_started_test(streams[0]) if started_test else None
    parts = [lead]
    if started:
        parts.append(f"最後開始的測試 {started}")
    parts.append(f"最後一行：{last_output_line(streams[1]) or '無輸出'}")
    return "；".join(parts)


def _with_verbose(command: list) -> list:
    """在 pytest 之後插入 -v（測試路徑仍在命令尾端）。"""
    if "pytest" not in command:
        return command + ["-v"]
    idx = command.index("pytest") + 1
    return command[:idx] + ["-v"] + command[idx:]


_TOTAL_WORD = (r"(?:passed|failed|errors?|skipped|deselected|xfailed|xpassed|warnings?|rerun|"
               r"subtests passed)")
# 顯示用：只認整行符合的總結行（比對前去掉行頭尾的 =、空白與 \r）
_SUMMARY_PATTERNS = (
    re.compile(rf"\d+ {_TOTAL_WORD}(?:, \d+ {_TOTAL_WORD})* in \d+(?:\.\d+)?s(?: \(\d+:\d\d:\d\d\))?"),
    re.compile(r"\d+:\d\d \+\d+(?: ~\d+)?(?: -\d+)?: (?:All tests passed!|Some tests failed\.)"),  # flutter
)
# 環境判定用的寬鬆樣式：判斷「測試有沒有留下摘要」，收窄它會把紅燈改判為環境錯誤
_LOOSE_SUMMARY_PATTERNS = (
    re.compile(r"\d+ (?:passed|failed|error)[^\n]*"),
    re.compile(r"[^\n]*All tests passed[^\n]*"),
    re.compile(r"[^\n]*Some tests failed[^\n]*"),
)
_FAILED_TOTAL = re.compile(r"\b[1-9]\d* (?:failed|errors?)\b|Some tests failed")
INCOMPLETE_SUMMARY_TEXT = "無完整總結行"

_FAIL_WORDS = re.compile(r"\b(?:failed|errors?)\b|Some tests failed", re.IGNORECASE)

_FAILED_NAMES_SHOWN = 3
_FLUTTER_PROGRESS_PREFIX = re.compile(r"^\d+:\d\d \+\d+[^:]*: ")


def _declared_lines(lines: list, summary: Optional["re.Pattern"]) -> list:
    if summary is None:
        return []
    return [m.group(0).strip(" =") for ln in lines for m in [summary.search(ln)] if m]


def _summary_lines(lines: list, summary: Optional["re.Pattern"]) -> list:
    """寬鬆收集摘要行（宣告的 summary 有命中時只用它）；只供環境判定，不供顯示。"""
    return _declared_lines(lines, summary) or [
        m.group(0).strip(" =") for ln in lines for p in _LOOSE_SUMMARY_PATTERNS for m in [p.search(ln)] if m]


def _total_lines(lines: list) -> list:
    stripped = (ln.strip("= \t\r") for ln in lines)
    return [ln for ln in stripped if any(p.fullmatch(ln) for p in _SUMMARY_PATTERNS)]


def failed_names_note(output: str) -> str:
    """紅燈結果行附加段「；失敗：a、b（共 N 個）」；取不到名稱回空字串。自完整輸出擷取，不受理由的筆數上限影響。"""
    names = []
    for line in output.splitlines():
        text = line.rstrip()
        if text.startswith("FAILED "):
            names.append(text[len("FAILED "):].split(" - ", 1)[0])
        elif text.endswith("[E]"):
            names.append(_FLUTTER_PROGRESS_PREFIX.sub("", text[:-len("[E]")].strip()))
    names = [name.strip().replace("｜", "/") for name in names if name.strip()]
    if not names:
        return ""
    return f"；失敗：{'、'.join(names[:_FAILED_NAMES_SHOWN])}（共 {len(names)} 個）"


def summarize_output(output: str, summary: Optional["re.Pattern"] = None, rc: Optional[int] = None) -> str:
    """彙總全部測試摘要行，任一檔失敗即以失敗為準（多檔輸出不取最後一個通過行）；取不到回傳「無摘要」。

    rc 非 0（且非逾時 124）而摘要只含通過行時附註結束碼。回傳維持單行、不含全形「｜」。
    """
    lines = output.strip().splitlines()
    found, failure_mark = _declared_lines(lines, summary), _FAIL_WORDS
    if not found:
        found, failure_mark = _total_lines(lines), _FAILED_TOTAL
    if not found:
        return "無摘要"
    failed = [s for s in found if failure_mark.search(s)]
    if failed:
        note = f"（共 {len(failed)} 個失敗摘要行）" if len(failed) > 1 else ""
        return failed[-1] + note
    if rc not in (None, 0, 124):
        return f"{found[-1]}（結束碼 {rc}，摘要行未顯示失敗）"
    return found[-1]


# 名額預估：各套件取日誌中最近 N 筆綠燈耗時的中位數；無資料用預設值（依 2026-10-15 實測，保守取偏高）
ESTIMATE_SAMPLE_COUNT = 5
_LOG_TAIL_BYTES = 256 * 1024  # 只讀日誌尾段，避免日誌長大後每次合併都全檔解析
_DEFAULT_SUITE_SECONDS = {SUITE_FLUTTER: 600.0, SUITE_HOOKS: 230.0, SUITE_SCRIPTS: 60.0, "skill:ticket": 580.0}
_DEFAULT_SKILL_SECONDS = 120.0
_GREEN_LINE = re.compile(r"\[合併前測試\] 套件 (\S+)：綠燈｜.*｜耗時 ([0-9.]+)s")


def default_suite_seconds(suite: str) -> float:
    return _DEFAULT_SUITE_SECONDS.get(suite, _DEFAULT_SKILL_SECONDS)


def _recent_green_seconds(log_root: str) -> dict:
    """worktree-merge.log 尾段中各套件的綠燈耗時（時間序）；日誌不存在或不可讀回空 dict。"""
    log = Path(log_root) / _LOG_FILE
    try:
        with open(log, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(fh.tell() - _LOG_TAIL_BYTES, 0))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return {}  # 無日誌：全部用預設值
    out: dict = {}
    for m in _GREEN_LINE.finditer(text):
        out.setdefault(m.group(1), []).append(float(m.group(2)))
    return out


def suite_estimate_seconds(suites: list, log_root: str) -> float:
    """各套件近期綠燈耗時中位數加總；某套件無歷史則用其預設值。"""
    history = _recent_green_seconds(log_root)
    total = 0.0
    for suite in suites:
        samples = history.get(suite, [])[-ESTIMATE_SAMPLE_COUNT:]
        total += statistics.median(samples) if samples else default_suite_seconds(suite)
    return total


def _suite_result_line(suite: str, status: str, summary: str, seconds: float,
                       line_prefix: str = "[合併前測試]") -> str:
    """名額預估只認預設前綴；定期全套件傳自己的前綴，其含排隊時間的耗時不進樣本。"""
    return f"{line_prefix} 套件 {suite}：{status}｜{summary}｜耗時 {seconds:.1f}s"


def _load_now() -> str:
    """最近 1 分鐘的系統負載；平台不支援（Windows 沒有此函式）或取不到時回「無」。"""
    try:
        return f"{os.getloadavg()[0]:.2f}"
    except (AttributeError, OSError):  # 負載只供判讀靜默值，缺值以「無」寫進同一行日誌
        return "無"


def _silence_line(suite: str, full: bool, silence: Optional[float], seconds: float,
                  load_before: str, load_after: str, status: str) -> str:
    """靜默紀錄行；前綴與結果行不同，名額預估不會取到它。silence 為 None 表示執行器未量測。"""
    measured = "未量測" if silence is None else f"{silence:.1f}s"
    return (f"[套件靜默] 套件 {suite}｜{'全套件' if full else '子集'}｜最長靜默 {measured}"
            f"｜耗時 {seconds:.1f}s｜負載 {load_before}/{load_after}｜{status}")


def _emit_result(log_root: str, line: str) -> None:
    """結果行同時寫 stdout 與 worktree-merge.log；日誌寫入失敗只警告，不影響閘門判定。"""
    print(line)
    if not log_root:
        sys.stderr.write("[WARNING] worktree-merge 無 log_root，結果行未寫日誌\n")
        return
    _append_log(log_root, line)


def _append_log(log_root: str, line: str) -> None:
    """附時間寫入 worktree-merge.log；失敗只警告。"""
    try:
        log = Path(log_root) / _LOG_FILE
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] worktree-merge 日誌寫入失敗：{exc}\n")


_STATUS_BY_RC = {0: "綠燈", 124: "逾時", HANG_RC: HANG_STATUS}
SLOT_REFUSED_STATUS = "名額等待逾時"  # 不以結束碼查表：命令自己的 125 是紅燈

# 閘門開始／結束行：前綴與套件結果行（[合併前測試]）刻意不同，名額預估只認後者
GATE_LINE_PREFIX = "[合併閘門]"
COMMIT_UNLOCATED = "未定位"  # 本票 merge commit 找不到時的回報值（不以 target tip 代替）
GATE_WRITTEN, GATE_REFUSED, GATE_RED, GATE_TIMEOUT, GATE_ABORTED = "寫入", "拒絕", "紅燈", "逾時", "中止"
GATE_UNDETERMINED = "未判定"  # 無輸出卡住或總時長逾時：測試沒有跑出結果，不是紅燈
GATE_PRECHECK_CONFLICT = "預檢衝突"
GATE_PRECHECK_CLEAR = "無衝突"
GATE_ENV_ERROR = "環境錯誤"

class SlotWaitRefused(RuntimeError):
    """名額等待未取得（預估拒絕、等待逾時、收到訊號）：預期內結果，由呼叫端轉成結束碼，不是故障。"""

    def __init__(self, exit_code: int):
        super().__init__(f"等待本機名額失敗（exit {exit_code}）")
        self.exit_code = exit_code


_LABEL_BY_KIND = {KIND_UNDETERMINED: GATE_UNDETERMINED, KIND_NOT_EXECUTED: GATE_TIMEOUT, KIND_RED: GATE_RED,
                  KIND_ENV_ERROR: GATE_ENV_ERROR}


def gate_result_label(kind: str) -> str:
    """合併失敗的類別 -> 結果字樣（未判定／紅燈／逾時／環境錯誤／中止）。

    逾時只剩名額閘門放棄等待：總時長逾時（124）與無輸出卡住一併為未判定。
    """
    return _LABEL_BY_KIND.get(kind, GATE_ABORTED)


def gate_line(phase: str, target: str, branch: str, commit: str, result: Optional[str] = None,
              batch: str = "", cause: str = CAUSE_OTHER) -> str:
    """閘門開始／結束行。commit：開始行為 base HEAD，結束行寫入時為合併 commit、其餘仍為 base HEAD。

    batch 非空：本票屬該批次（領導者與跟隨者共用同一識別字串）。
    cause：只在結果為「中止」時附在行末。
    """
    tail = f"｜結果 {result}" if result else ""
    if batch:
        tail += f"｜批次 {batch}"
    if result == GATE_ABORTED:
        tail += f"｜原因 {cause}"
    return f"{GATE_LINE_PREFIX} {phase}｜target {target}｜分支 {branch}｜commit {commit[:12]}{tail}"


def emit_gate_line(log_root: str, line: str) -> None:
    _emit_result(log_root, line)
