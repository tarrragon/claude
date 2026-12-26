"""
main 定期全套件：觸發、二分定位、暫停受影響套件。

頂層匯入 merge_gate；merge_gate 只能經 _periodic_module() 延遲匯入本模組。
"""

import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # .claude/，供 import lib
from lib import slot_gate  # noqa: E402

try:
    from .gate_common import (
        SUITE_FLUTTER, SUITE_HOOKS, SUITE_SCRIPTS, SUITE_SKILL_PREFIX, PeriodicStateError,
        SuiteRunner, _LAST_LINE_MAX_CHARS, _git, _state_lock,
    )
    from .gate_result import (
        ENV_DETAIL_HEAD, _emit_result, _not_executed_verdict, _rc_reason, suite_estimate_seconds,
    )
    from .gate_snapshot import _sigterm_as_interrupt, _snapshot_warning, merge_snapshot
    from .merge_cas import (
        ENV_ERROR_ADVICE, GREEN, KIND_GREEN, KIND_RED, SuiteVerdict, has_no_result, is_env_error,
        is_not_executed, is_undetermined,
    )
    from .merge_gate import (
        BATCH_MAX_ENV, FLUTTER_MARKER_FILE, _python_suite_parts, _run_suites, _short, _skill_has_tests,
        _skill_names, _suite_result_line, _suite_roots, changed_paths_between, default_runner,
        load_base_declaration, load_declaration, select_suites, source_scan_cache,
    )
except ImportError:
    from gate_common import (
        SUITE_FLUTTER, SUITE_HOOKS, SUITE_SCRIPTS, SUITE_SKILL_PREFIX, PeriodicStateError,
        SuiteRunner, _LAST_LINE_MAX_CHARS, _git, _state_lock,
    )
    from gate_result import (
        ENV_DETAIL_HEAD, _emit_result, _not_executed_verdict, _rc_reason, suite_estimate_seconds,
    )
    from gate_snapshot import _sigterm_as_interrupt, _snapshot_warning, merge_snapshot
    from merge_cas import (
        ENV_ERROR_ADVICE, GREEN, KIND_GREEN, KIND_RED, SuiteVerdict, has_no_result, is_env_error,
        is_not_executed, is_undetermined,
    )
    from merge_gate import (
        BATCH_MAX_ENV, FLUTTER_MARKER_FILE, _python_suite_parts, _run_suites, _short, _skill_has_tests,
        _skill_names, _suite_result_line, _suite_roots, changed_paths_between, default_runner,
        load_base_declaration, load_declaration, select_suites, source_scan_cache,
    )


# ---------- main 定期全套件：觸發、二分定位、暫停受影響套件（2026-11-20） ----------
#
# 計數不存檔：自上次定期全套件完成的 head 起，main 的 first-parent commit 數（世界平面推得，
# 批次多筆與 --skip-gate 合併都計入）。狀態檔只存基準、各套件最近綠燈 head、暫停中套件與執行中標記。
# 讀不到狀態或基準時一律落在多跑、多擋的一側。觸發條件與紅燈處置為用戶裁定（2026-11-20）。

PERIODIC_STATE_FILE = ".claude/logs/merge-gate-periodic.json"
PERIODIC_OUT_FILE = ".claude/logs/merge-gate-periodic.out"  # 脫離 session 的 periodic-run 輸出
PERIODIC_ENV = "MERGE_GATE_PERIODIC"  # 設 0 停用 MergeGate 預設的定期全套件
PERIODIC_IDLE_COUNT = 4  # 累計到此數且名額空閒時執行
PERIODIC_FORCE_COUNT = 8  # 累計到此數不論空閒強制排入
PERIODIC_LINE_PREFIX = "[定期全套件]"
TRIGGER_IDLE, TRIGGER_FORCED = "空閒", "強制"
TRIGGER_UNKNOWN = "狀態不明"  # 狀態檔或基準讀不到：保守觸發
TRIGGER_BLOCKED = "暫停重跑"  # 暫停中套件在紅燈 head 之後有改動（修正或 revert）：重跑以判定解除
TRIGGER_STALE = "執行中殘留"  # 執行中標記的程序已消失、逾時或標記讀不懂：強制重跑
# 執行中標記的逾時：只用於無法比對程序身分時（標記沒有 proc_started，或查不到現況）。
# 可比對時不看時間：每個套件各自排名額，一輪可能超過任何固定上限；卡住由套件層的無輸出判定、
# 單一套件逾時與名額持有者判定處理
PERIODIC_RUNNING_TIMEOUT_SECONDS = 4 * 3600
RUNNING_NONE, RUNNING_LIVE, RUNNING_STALE = "none", "live", "stale"
_LSTART_FORMAT = "%a %b %d %H:%M:%S %Y"  # LC_ALL=C 下 ps lstart 的格式
_LSTART_TOLERANCE_SECONDS = 2
_PS_TIMEOUT_SECONDS = 10
# 一輪結束時寫回狀態檔的欄位（last_green 另依本輪結果決定）
_RESULT_FIELDS = ("suite_green", "blocked", "undetermined", "not_executed", "env_errors", "unstable",
                  "last_run", "rounds_since_full")
# 沿用未觸及套件的綠燈會讓環境變動與間歇失敗不再每輪重驗：每 N 輪強制全部實跑一次作補償
PERIODIC_FULL_RUN_EVERY = 2
# 沿用的紀錄來源：定期全套件實跑的綠燈、合併閘門跑全套件的綠燈（後者不作二分基準）
_GREEN_RECORDS = ("suite_green", "merge_green")

# 分段：列出的套件依測試檔切成至多 N 段，每段各取一次名額（暫停中的套件不分段）。
# 分段後跨段的行程內狀態汙染抓不到（放寬）；段紅燈以整套重跑確認，紅燈判定與二分沿用整套。
PERIODIC_SEGMENT_COUNTS = {SUITE_HOOKS: 4, SUITE_SCRIPTS: 4,
                           f"{SUITE_SKILL_PREFIX}ticket": 4, f"{SUITE_SKILL_PREFIX}worktree": 4}
# 每段啟動前有合併排隊或持有名額時讓位；連續讓位達上限即排入佇列（先到先得，之後必定輪到）
PERIODIC_YIELD_LIMIT_SECONDS = 900.0
PERIODIC_YIELD_POLL_SECONDS = 5.0
_MERGE_COMMAND_HEAD = "merge-gate"  # merge_gate 取名額時的 command[0]
_SEGMENT_COMMAND_HEAD = "periodic-segment"
_DEFAULT_PYTHON_FILES = ["test_*.py", "*_test.py"]
_NORECURSE = (".*", "*.egg", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}", "__pycache__")
_COLLECT_HOOKS = ("collect_ignore", "pytest_ignore_collect", "pytest_collect_file")
_sleep = time.sleep


def _collected_files(suite: str, snap: str) -> Optional[list]:
    """套件收集清單（repo 相對路徑）。收集規則有本函式看不懂的客製時回 None，呼叫端整套執行。"""
    import tomllib  # 缺席時由呼叫端轉為整套執行

    roots = _suite_roots(suite, snap)
    _argv, directory, _test_paths = _python_suite_parts(suite, snap)
    config = os.path.join(snap, directory, "pyproject.toml")
    options = {}
    if os.path.isfile(config):
        with open(config, "rb") as fh:
            options = tomllib.load(fh).get("tool", {}).get("pytest", {}).get("ini_options", {})
    if "norecursedirs" in options or "--ignore" in str(options.get("addopts", "")):
        return None
    patterns = options.get("python_files") or _DEFAULT_PYTHON_FILES
    patterns = patterns.split() if isinstance(patterns, str) else patterns
    found = []
    for root in roots:
        for base, dirs, names in os.walk(os.path.join(snap, root)):
            if any(os.path.islink(os.path.join(base, d)) for d in dirs):
                return None  # pytest 會跟隨目錄連結，os.walk 不會
            dirs[:] = sorted(d for d in dirs if not any(fnmatch.fnmatch(d, p) for p in _NORECURSE))
            if "conftest.py" in names:
                text = Path(base, "conftest.py").read_text(encoding="utf-8", errors="replace")
                if any(hook in text for hook in _COLLECT_HOOKS):
                    return None
            found += [Path(base, n).relative_to(snap).as_posix() for n in sorted(names)
                      if any(fnmatch.fnmatch(n, p) for p in patterns)]
    return found


def _segments(suite: str, snap: str) -> list:
    """套件的分段 [[測試檔]]；不分段回空清單。各段聯集等於收集清單。"""
    count = PERIODIC_SEGMENT_COUNTS.get(suite)
    decl = load_declaration(snap)
    if not count or (decl is not None and suite in decl):
        return []
    try:
        files = _collected_files(suite, snap)
    except (OSError, ValueError, ImportError) as exc:
        sys.stderr.write(f"merge-gate: 套件 {suite} 無法列出測試檔，不分段：{exc}\n")
        return []
    if not files or len(files) < count:
        return []
    size = -(-len(files) // count)
    return [files[i:i + size] for i in range(0, len(files), size)]


def _yield_to_merges(repo: str, unit: str) -> None:
    """有合併排隊或持有名額時等待，至多 PERIODIC_YIELD_LIMIT_SECONDS。判定失敗不讓位（照常排隊）。"""
    start = time.monotonic()
    announced = False
    while True:
        try:
            present = slot_gate.command_present(slot_gate.slot_dir(), _MERGE_COMMAND_HEAD)
        except Exception as exc:  # 判定失敗退回原行為（直接排隊），不得讓定期全套件中斷或停住
            sys.stderr.write(f"merge-gate: 合併排隊判定失敗，不讓位：{exc}\n")
            return
        if not present:
            return
        if time.monotonic() - start >= PERIODIC_YIELD_LIMIT_SECONDS:
            _emit_result(repo, f"{PERIODIC_LINE_PREFIX} 讓位達上限，排入名額佇列｜{unit}")
            return
        if not announced:
            _emit_result(repo, f"{PERIODIC_LINE_PREFIX} 讓位給合併｜{unit}")
            announced = True
        _sleep(PERIODIC_YIELD_POLL_SECONDS)


def proc_started(pid: int) -> Optional[str]:
    """程序開始時刻（ps lstart）。固定語系與時區，不同 session 對同一程序取到相同字串。

    查不到回 None：ps 不存在或不支援 -o（含 Windows）、程序不存在、逾時。
    """
    try:
        proc = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                              env={**os.environ, "LC_ALL": "C", "TZ": "UTC0"}, timeout=_PS_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"merge-gate: 無法取得程序 {pid} 的開始時刻：{exc}\n")
        return None
    # 非零結束即程序不存在或 ps 不支援 -o，由呼叫端改用逾時判定
    return (proc.stdout.strip() or None) if proc.returncode == 0 else None


def _same_start(recorded: str, current: str) -> bool:
    try:
        delta = datetime.strptime(recorded, _LSTART_FORMAT) - datetime.strptime(current, _LSTART_FORMAT)
    except ValueError:  # 格式非預期：退回原字串比較
        return recorded == current
    return abs(delta.total_seconds()) <= _LSTART_TOLERANCE_SECONDS


def running_status(running, now: Optional[float] = None) -> str:
    """執行中標記的判定：無標記、執行中、殘留。pid 與開始時間任一讀不懂皆判殘留（保守：重跑）。

    標記與現況都取得到程序開始時刻時只比對身分；否則沿用逾時上限。
    """
    if running is None:
        return RUNNING_NONE
    if not isinstance(running, dict):
        return RUNNING_STALE
    pid, started = running.get("pid"), running.get("started_epoch")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return RUNNING_STALE
    if not isinstance(started, (int, float)) or isinstance(started, bool):
        return RUNNING_STALE
    if not _pid_alive(pid):
        return RUNNING_STALE
    recorded = running.get("proc_started")
    current = proc_started(pid) if isinstance(recorded, str) and recorded else None
    if current is not None:
        return RUNNING_LIVE if _same_start(recorded, current) else RUNNING_STALE
    if (time.time() if now is None else now) - started > PERIODIC_RUNNING_TIMEOUT_SECONDS:
        return RUNNING_STALE
    return RUNNING_LIVE
_MERGE_SUBJECT = re.compile(r"Merge branch '([^']+)'(?:\s*\(([^)]+)\))?")


def all_suites(root: str) -> list:
    """快照內的全部套件：宣告套件或內建 flutter、hooks／scripts（目錄存在者）、帶 pytest 測試的 skill。"""
    decl = load_declaration(root)
    if decl is not None:
        suites = list(decl)
    else:
        suites = [SUITE_FLUTTER] if os.path.isfile(os.path.join(root, FLUTTER_MARKER_FILE)) else []
    suites += [s for s, sub in ((SUITE_HOOKS, "hooks"), (SUITE_SCRIPTS, "scripts"))
               if os.path.isdir(os.path.join(root, ".claude", sub))]
    return suites + [f"{SUITE_SKILL_PREFIX}{n}" for n in _skill_names(root) if _skill_has_tests(root, n)]


def slot_idle() -> bool:
    """全機名額無持有者且佇列無人；查不到（目錄不可用）時視為空閒（保守：多跑）。"""
    try:
        directory = slot_gate.slot_dir()
        return not slot_gate._all_slots_busy(directory) and not slot_gate.list_waiting(directory)
    except OSError as exc:
        sys.stderr.write(f"merge-gate: 名額空閒判定失敗，視為空閒：{exc}\n")
        return True


def launch_detached(repo: str) -> None:
    """以脫離 session 的子程序執行 periodic-run，合併不等全套件；輸出附加到 PERIODIC_OUT_FILE。"""
    out = Path(repo) / PERIODIC_OUT_FILE
    out.parent.mkdir(parents=True, exist_ok=True)
    # periodic-run 不組批，移除 BATCH_MAX；靜默門檻要讓它讀到，保留
    env = {k: v for k, v in os.environ.items() if k not in (slot_gate.HELD_ENV, BATCH_MAX_ENV)}
    # start_new_session 只在 POSIX 有效；Windows 以建立旗標讓子程序使用無視窗的主控台（旗標在 POSIX 不存在，取 0）。
    # 不併用 DETACHED_PROCESS：兩者併用時 CREATE_NO_WINDOW 會被忽略
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(out, "a", encoding="utf-8") as fh:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve().with_name("merge_gate.py")), "periodic-run", "--repo", repo],
                         cwd=repo, stdin=subprocess.DEVNULL, stdout=fh, stderr=fh, env=env,
                         start_new_session=True, creationflags=flags)


def _pid_alive(pid) -> bool:
    return isinstance(pid, int) and pid > 0 and not slot_gate._pid_gone(pid)


class _BisectUndetermined(Exception):
    """二分途中某個點卡住或逾時：沒有結果，不指名任何提交。"""


_LAST_LINE_FIELD = re.compile(r"最後一行輸出：(.*)")


def _dict_field(state: dict, key: str) -> dict:
    """狀態欄位若是 dict 則複製一份；缺漏或型別不符視為空（只影響未判定的紀錄，不影響暫停判定）。"""
    value = state.get(key)
    return dict(value) if isinstance(value, dict) else {}


def _env_detail(reason: str) -> str:
    """環境錯誤理由中的判定依據；沒有該行（合併前檢查的例外）取第一行。"""
    for line in reason.splitlines():
        if line.strip().startswith(ENV_DETAIL_HEAD):
            return line.strip()[len(ENV_DETAIL_HEAD):]
    return reason.splitlines()[0][:_LAST_LINE_MAX_CHARS]


def _count_undetermined(prev, head: str, reason: str) -> dict:
    """連續未判定紀錄：沿用上一筆的起始時間並累加次數；上一筆不合格式則從 1 起算。"""
    valid = isinstance(prev, dict) and isinstance(prev.get("count"), int) and isinstance(prev.get("since"), str)
    found = _LAST_LINE_FIELD.search(reason)
    return {"count": prev["count"] + 1 if valid else 1,
            "since": prev["since"] if valid else time.strftime("%Y-%m-%dT%H:%M:%S"),
            "head": head, "last_line": found.group(1) if found else reason.splitlines()[0][:_LAST_LINE_MAX_CHARS]}


class PeriodicSuite:
    """main 定期全套件：評估觸發、在 main head 快照跑全部套件、紅燈二分定位並維護暫停中套件。"""

    def __init__(self, repo: str, runner: Optional[SuiteRunner] = None,
                 slot_idle: Optional[Callable[[], bool]] = None,
                 launcher: Optional[Callable[[str], None]] = None, base: str = "main"):
        self.repo = repo
        self.runner = runner or default_runner
        self.slot_idle = slot_idle or globals()["slot_idle"]
        self.launcher = launcher or launch_detached
        self.ref = f"refs/heads/{base}"
        self.state_path = Path(repo) / PERIODIC_STATE_FILE

    # ----- 狀態檔 -----

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with _state_lock(self.state_path):
            yield

    def _read(self) -> dict:
        if not self.state_path.exists():
            return {}
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PeriodicStateError(f"{PERIODIC_STATE_FILE} 無法讀取：{exc}") from exc
        if not isinstance(state, dict) or not isinstance(state.get("blocked", {}), dict):
            raise PeriodicStateError(f"{PERIODIC_STATE_FILE} 格式不符")
        return state

    def _write(self, state: dict) -> None:
        tmp = self.state_path.with_name(f".{self.state_path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def read_state(self) -> dict:
        with self._locked():
            return self._read()

    def blocked_suites(self) -> dict:
        """暫停中的套件 -> 暫停資訊；狀態檔不存在回空 dict，無法解析拋 PeriodicStateError。"""
        return dict(self.read_state().get("blocked") or {})

    # ----- 觸發 -----

    def _head(self) -> Optional[str]:
        proc = _git(["rev-parse", "--verify", "--quiet", self.ref], self.repo)
        return proc.stdout.decode().strip() if proc.returncode == 0 else None

    def _first_parent(self, old: str, new: str) -> Optional[list]:
        """old（不含）到 new 的 first-parent commit，時間序；old 不是 new 的祖先或 git 失敗回 None。"""
        if _git(["merge-base", "--is-ancestor", old, new], self.repo).returncode != 0:
            return None
        proc = _git(["rev-list", "--first-parent", "--reverse", f"{old}..{new}"], self.repo)
        return proc.stdout.decode().split() if proc.returncode == 0 else None

    def pending_count(self, state: Optional[dict] = None) -> Optional[int]:
        """上次定期全套件之後 main 的 first-parent commit 數；無基準或基準不在 main 上回 None。"""
        state = self.read_state() if state is None else state
        base = (state.get("last_run") or {}).get("head")
        head = self._head()
        if not isinstance(base, str) or not base or head is None:
            return None
        commits = self._first_parent(base, head)
        return None if commits is None else len(commits)

    def _touches_blocked(self, blocked: dict) -> bool:
        """暫停中套件在各自紅燈 head 之後是否有改動；算不出來時視為有（保守：重跑）。"""
        head = self._head()
        for suite, info in blocked.items():
            red_head = info.get("red_head") if isinstance(info, dict) else None
            if not red_head or head is None:
                return True
            if red_head == head:
                continue
            diff = changed_paths_between(self.repo, red_head, head)
            if diff is None or suite in select_suites(diff, self.repo, load_base_declaration(self.repo, red_head)):
                return True
        return False

    def decide(self) -> Optional[str]:
        """觸發類別或 None（不跑）。不啟動任何程序。"""
        try:
            state = self.read_state()
        except PeriodicStateError:
            return TRIGGER_UNKNOWN
        running = running_status(state.get("running"))
        if running == RUNNING_LIVE:
            return None  # 已有一輪在跑：它結束時會更新基準
        if running == RUNNING_STALE:  # 子程序中途消失或卡住：標記不會自己清掉，不重跑就永不再觸發
            _snapshot_warning(self.repo, f"定期全套件執行中標記已殘留（{state.get('running')!r}），重新觸發")
            return TRIGGER_STALE
        count = self.pending_count(state)
        if count is None:
            return TRIGGER_UNKNOWN
        blocked = state.get("blocked") or {}
        if blocked and self._touches_blocked(blocked):
            return TRIGGER_BLOCKED
        if count >= PERIODIC_FORCE_COUNT:
            return TRIGGER_FORCED
        if count >= PERIODIC_IDLE_COUNT and self.slot_idle():
            return TRIGGER_IDLE
        return None

    def maybe_trigger(self) -> Optional[str]:
        """成立時記一行並啟動 periodic-run；回傳觸發類別或 None。"""
        decision = self.decide()
        if decision is None:
            return None
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 觸發｜{decision}｜main {_short(self._head())}")
        self.launcher(self.repo)
        return decision

    # ----- 執行 -----

    def _claim(self) -> Optional[tuple]:
        """取得執行權：回 (head, 執行前狀態)；他方執行中回 None。狀態檔壞掉時以空狀態重建。"""
        with self._locked():
            try:
                state = self._read()
            except PeriodicStateError as exc:
                _snapshot_warning(self.repo, f"{exc}；定期全套件以空狀態重建（暫停紀錄遺失，本輪結果為準）")
                state = {}
            running = state.get("running")
            mine = isinstance(running, dict) and running.get("pid") == os.getpid()
            if not mine and running_status(running) == RUNNING_LIVE:
                return None
            if running is not None and not mine:
                _snapshot_warning(self.repo, f"接手殘留的定期全套件執行中標記（{running!r}）")
            head = self._head()
            if head is None:
                raise RuntimeError(f"無法解析 {self.ref}")
            state["running"] = {"pid": os.getpid(), "head": head, "started_epoch": time.time(),
                                "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
            identity = proc_started(os.getpid())
            if identity:
                state["running"]["proc_started"] = identity
            self._write(state)
            return head, state

    def run(self) -> dict:
        """在 main head 快照跑全部套件；紅燈套件二分定位並暫停，綠燈套件解除暫停。"""
        claimed = self._claim()
        if claimed is None:
            return {"result": "skipped", "reason": "已有一輪定期全套件在執行"}
        head, state = claimed
        claimed_last_run = state.get("last_run")
        try:
            result = self._run_at(head, state)
        finally:
            # _update 每輪換上新的 last_run 物件：仍是認領時那一份表示本輪沒有結果
            self._release(head, state, finished=state.get("last_run") is not claimed_last_run)
        return result

    def _release(self, head: str, state: dict, finished: bool) -> None:
        """移除自己的執行中標記，有結果時寫回；以鎖內重讀的最新狀態為底，不蓋掉他輪寫入的內容。"""
        with self._locked():
            own = state.pop("running")
            try:
                latest = self._read()
            except PeriodicStateError as exc:
                _snapshot_warning(self.repo, f"{exc}；以本輪持有的狀態整份寫回")
                self._write(state)
                return
            marker = latest.get("running")
            if isinstance(marker, dict) and all(marker.get(k) == own.get(k) for k in ("pid", "proc_started")):
                latest.pop("running")
            if finished:
                self._merge_results(head, state, latest)
            self._write(latest)

    def _merge_results(self, head: str, state: dict, latest: dict) -> None:
        """把本輪結果併入 latest；已有 main 上較新的一輪寫入時整輪不寫回。"""
        newer = (latest.get("last_run") or {}).get("head")
        if newer and newer != head and _git(["merge-base", "--is-ancestor", head, newer], self.repo).returncode == 0:
            _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 結果不寫回｜main {_short(head)}｜"
                                    f"已有較新的一輪 {_short(newer)}")
            return
        latest.update({key: state[key] for key in _RESULT_FIELDS})
        if "merge_green" in latest:  # 本輪沒有可信綠燈的套件：先前的合併綠燈不再可沿用
            stale = {*state["blocked"], *state["undetermined"], *state["unstable"], *state["env_errors"]}
            latest["merge_green"] = {s: c for s, c in _dict_field(latest, "merge_green").items() if s not in stale}
        if state["last_run"]["result"] == "green":  # 非綠燈的一輪沒有 last_green 可寫
            latest["last_green"] = state["last_green"]

    def _changed_ranges(self, suites: list, state: dict, head: str, snap: str) -> dict:
        """宣告 changed_files 的套件 -> 本輪改動範圍；其他套件不用改動範圍，不列入。

        起點是套件自己的 suite_green：紅燈、未判定、未執行的輪次不推進它，下一輪仍檢查到壞檔。
        沒有綠燈基準或差異算不出來時取 head 的全部檔案。
        """
        decl = load_declaration(snap) or {}
        green = _dict_field(state, "suite_green")
        ranges = {}
        for suite in (s for s in suites if s in decl and decl[s].get("changed_files") is not None):
            last = green.get(suite)
            diff = changed_paths_between(self.repo, last, head) if isinstance(last, str) and last else None
            ranges[suite] = self._tracked_files(head) if diff is None else diff
        return ranges

    def _tracked_files(self, head: str) -> list:
        """head 的全部檔案。失敗時拋例外讓本輪沒有結果：空清單會免跑並被當成綠燈。"""
        proc = _git(["ls-tree", "-r", "-z", "--name-only", head], self.repo)
        if proc.returncode != 0:
            raise RuntimeError(f"git ls-tree {head} 失敗：{proc.stderr.decode(errors='replace').strip()}")
        return [p.decode("utf-8", "surrogateescape") for p in proc.stdout.split(b"\0") if p]

    def _run_at(self, head: str, state: dict) -> dict:
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 開始｜main {_short(head)}")
        forced, since = self._round_counter(state)
        if forced:
            _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 本輪強制全部實跑｜每 {PERIODIC_FULL_RUN_EVERY} 輪一次")
        with _sigterm_as_interrupt(), merge_snapshot(self.repo, head) as snap, source_scan_cache():
            suites = all_suites(snap)
            reused = [] if forced else self._reuse(suites, state, head, snap)
            todo = [s for s in suites if s not in reused]
            ranges = self._changed_ranges(todo, state, head, snap)
            red, hung, not_run, unstable, env_failed = self._run_all(
                todo, snap, head, ranges, state.get("blocked") or {})
            self._update(state, head, suites, red, snap, hung, not_run, unstable, reused, env_failed)
        state["rounds_since_full"] = since
        outcome = state["last_run"]["result"]
        parts = ([f"紅燈 {', '.join(red)}"] if red else []) + ([f"未判定 {', '.join(hung)}"] if hung else [])
        parts += [f"未執行 {', '.join(not_run)}"] if not_run else []
        parts += [f"環境錯誤 {', '.join(env_failed)}"] if env_failed else []
        parts += [f"不穩定 {', '.join(unstable)}"] if unstable else []
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 結束｜main {_short(head)}｜結果 {'；'.join(parts) or '綠燈'}")
        return {"result": outcome, "head": head, "suites": suites, "red": red, "undetermined": list(hung)}

    @staticmethod
    def _round_counter(state: dict) -> tuple:
        """回 (本輪是否強制全部實跑, 本輪之後的計數)。計數缺漏或格式不符視為須強制（保守：多跑）。"""
        since = state.get("rounds_since_full")
        if type(since) is int and 0 <= since < PERIODIC_FULL_RUN_EVERY - 1:
            return False, since + 1
        return True, 0

    def _reuse(self, suites: list, state: dict, head: str, snap: str) -> list:
        """可沿用綠燈、本輪不實跑的套件；每個寫一行日誌。"""
        reused = []
        for suite in suites:
            last = self._reusable_green(suite, state, head, snap)
            if last is None:
                continue
            _emit_result(self.repo, _suite_result_line(
                suite, "沿用", f"沿用 {last[:12]} 的驗證結果", 0.0, PERIODIC_LINE_PREFIX))
            reused.append(suite)
        return reused

    def _reusable_green(self, suite: str, state: dict, head: str, snap: str) -> Optional[str]:
        """綠燈紀錄中與 head 的差異不觸及此套件者（同 MergeGate._reusable，不收窄 lib）；沒有則 None。

        暫停中、未判定、未執行、環境錯誤、不穩定的套件一律實跑；git 失敗保守視為觸及。
        """
        keys = ("blocked", "undetermined", "not_executed", "env_errors", "unstable")
        if any(suite in _dict_field(state, key) for key in keys):
            return None
        for record in _GREEN_RECORDS:
            last = _dict_field(state, record).get(suite)
            if not isinstance(last, str) or not last:
                continue
            diff = changed_paths_between(self.repo, last, head)
            if diff is not None and suite not in select_suites(diff, snap, load_base_declaration(self.repo, last)):
                return last
        return None

    def record_green(self, suites: list, commit: str) -> None:
        """記下合併閘門跑全套件的綠燈供沿用。狀態檔不存在時不建（首輪本就全部實跑），讀寫失敗只警告。"""
        try:
            with self._locked():
                if not self.state_path.exists():
                    return
                state = self._read()
                state["merge_green"] = {**_dict_field(state, "merge_green"), **{s: commit for s in suites}}
                self._write(state)
        except (OSError, PeriodicStateError) as exc:
            _snapshot_warning(self.repo, f"合併綠燈未記入定期全套件狀態（{exc}）；下一輪照常實跑")

    def _run_all(self, suites: list, snap: str, head: str, ranges: dict, blocked: dict) -> tuple:
        """逐套件實跑並分類，回傳 (紅燈, 卡住 -> 理由, 未執行, 不穩定 -> 紀錄, 環境錯誤 -> 判定依據)。"""
        red, hung, not_run, unstable, env_failed = [], {}, [], {}, {}
        for suite in suites:
            paths = ranges.get(suite)
            segments = [] if suite in blocked else _segments(suite, snap)
            verdict = (self._run_segmented(suite, segments, snap, head, paths) if segments
                       else self._run_one(suite, snap, head, paths))
            if verdict.kind != KIND_GREEN and suite not in blocked and not has_no_result(verdict.kind):
                verdict = self._run_one(suite, snap, head, paths)  # 新紅燈：同一快照重跑一次再決定暫停
                if verdict.kind == KIND_GREEN:
                    unstable[suite] = self._notify_unstable(suite, head)
                    continue
            if is_undetermined(verdict.kind):  # 卡住或總時長逾時：不是紅燈，不二分、不暫停
                hung[suite] = verdict.reason
            elif is_not_executed(verdict.kind):  # 名額等待逾時：沒跑，結果不能歸給任何提交
                not_run.append(suite)
            elif is_env_error(verdict.kind):  # 環境失敗：同樣沒有結果
                env_failed[suite] = _env_detail(verdict.reason)
            elif verdict.kind != KIND_GREEN:
                red.append(suite)
        return red, hung, not_run, unstable, env_failed

    def _run_one(self, suite: str, snap: str, tag: str, paths: Optional[list] = None,
                 files: Optional[list] = None) -> SuiteVerdict:
        return _run_suites([suite], snap, self.repo, self.runner, self.repo, tag=tag, paths=paths,
                           line_prefix=PERIODIC_LINE_PREFIX, subsets={suite: files} if files else None,
                           pin_config=bool(files))

    def _run_segmented(self, suite: str, segments: list, snap: str, head: str, paths: list) -> SuiteVerdict:
        """逐段讓位、取名額、執行；第一個非綠燈的段即回傳其裁決。全綠回 GREEN。"""
        estimate = suite_estimate_seconds([suite], self.repo) / len(segments)
        for index, files in enumerate(segments, 1):
            unit = f"套件 {suite}｜{index}/{len(segments)}"
            _yield_to_merges(self.repo, unit)
            # 指定測試檔的命令在 run-with-timeout 判為 light 而不取名額，故由本行程持有
            held, early = slot_gate.acquire_slot(
                [_SEGMENT_COMMAND_HEAD, suite, f"{index}/{len(segments)}"], lambda: None,
                label="merge-gate-periodic", estimate_seconds=estimate)
            if early == slot_gate.SLOT_WAIT_EXIT_CODE:  # 名額閘門放棄等待：本行程直接取名額，不經執行器
                return _not_executed_verdict(suite)
            if early is not None:  # 訊號中斷
                return SuiteVerdict(KIND_RED, _rc_reason(suite, early, "", disk_path=snap))
            try:
                with slot_gate.export_hold(held) if held else nullcontext():
                    _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 分段｜{unit}｜{len(files)} 檔")
                    verdict = self._run_one(suite, snap, head, paths, files=files)
            finally:
                if held:
                    held.release()
            if verdict.kind != KIND_GREEN:
                return verdict
        return GREEN

    def _notify_unstable(self, suite: str, head: str) -> dict:
        """記一行不穩定通知，回傳寫入 unstable 欄位的紀錄。"""
        _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 不穩定｜套件 {suite}｜main {_short(head)}｜同一提交重跑轉綠")
        return {"head": head, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}

    def _update(self, state: dict, head: str, suites: list, red: list, snap: str,
                hung: Optional[dict] = None, not_run: Optional[list] = None,
                unstable: Optional[dict] = None, reused: Optional[list] = None,
                env_failed: Optional[dict] = None) -> None:
        """hung：本輪卡住（或總時長逾時）的套件 -> 理由。它們不算綠燈（不推進 suite_green、不解除既有暫停），
        也不算紅燈（不二分、不新增暫停）；只累計連續次數。
        not_run：名額等待逾時而未執行的套件。同樣不算綠燈或紅燈，且不累計次數；記在 not_executed 欄位，
        每輪重寫（跑出紅、綠或未判定即不在內），閘門據此對它跑全套件。
        unstable：紅燈後同一快照重跑轉綠的套件。不推進 suite_green、不暫停；清除未判定紀錄；每輪重寫。
        reused：沿用而未實跑的套件。不推進 suite_green，下一輪仍對實際跑過的 commit 比對差異。
        env_failed：環境錯誤的套件 -> 判定依據。同未執行（不推進、不暫停、不累計），記在 env_errors，每輪重寫。"""
        hung, not_run, unstable = hung or {}, not_run or [], unstable or {}
        env_failed = env_failed or {}
        suite_green = dict(state.get("suite_green") or {})
        blocked = dict(state.get("blocked") or {})
        undetermined = _dict_field(state, "undetermined")
        for suite in unstable:
            undetermined.pop(suite, None)
        no_green = {*red, *hung, *not_run, *unstable, *env_failed, *(reused or [])}
        for suite in (s for s in suites if s not in no_green):
            suite_green[suite] = head
            undetermined.pop(suite, None)
            if blocked.pop(suite, None) is not None:
                _emit_result(self.repo, f"{PERIODIC_LINE_PREFIX} 解除｜套件 {suite}｜main {_short(head)} 重跑綠燈")
        for suite, reason in hung.items():
            undetermined[suite] = _count_undetermined(undetermined.get(suite), head, reason)
            self._notify_undetermined(suite, undetermined[suite])
        for suite in red:
            undetermined.pop(suite, None)
            if suite in blocked:  # 已暫停且仍紅：沿用原定位，不重複二分
                blocked[suite] = {**blocked[suite], "red_head": head}
                self._notify(suite, blocked[suite], "維持暫停")
                continue
            blocked[suite] = self._locate(suite, suite_green.get(suite), head, snap)
            self._notify(suite, blocked[suite], "紅燈")
        undetermined = {s: v for s, v in undetermined.items() if s in suites}  # 已不存在的套件不留紀錄
        not_executed = {s: {"head": head, "at": time.strftime("%Y-%m-%dT%H:%M:%S")} for s in not_run}
        for suite, info in not_executed.items():
            self._notify_not_executed(suite, info)
        env_errors = {s: {"head": head, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "detail": d}
                      for s, d in env_failed.items()}
        for suite, info in env_errors.items():
            self._notify_env_error(suite, info)
        result = "red" if red else ("undetermined" if hung or not_run or unstable or env_errors else "green")
        state.update(suite_green=suite_green, blocked=blocked, undetermined=undetermined, not_executed=not_executed,
                     env_errors=env_errors, unstable=unstable,
                     last_run={"head": head, "result": result, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        if result == "green":  # 有套件沒有結果或不穩定時整輪不算綠燈，last_green 不推進
            state["last_green"] = head

    def _notify_undetermined(self, suite: str, info: dict) -> None:
        """未判定通知：每次都寫 worktree-merge.log（同行 stdout）與 stderr，附連續次數與最後一行。"""
        line = (f"{PERIODIC_LINE_PREFIX} 未判定｜套件 {suite}｜連續 {info['count']} 次｜自 {info['since']}｜"
                f"main {_short(info['head'])}｜不二分、不暫停、不推進綠燈基準｜最後一行：{info['last_line'] or '無'}")
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def undetermined_suites(self) -> dict:
        """未判定中的套件 -> {count, since, head, last_line}；狀態檔不存在回空 dict，無法解析拋 PeriodicStateError。"""
        return _dict_field(self.read_state(), "undetermined")

    def _notify_not_executed(self, suite: str, info: dict) -> None:
        """未執行通知：寫 worktree-merge.log（同行 stdout）與 stderr。"""
        line = (f"{PERIODIC_LINE_PREFIX} 未執行｜套件 {suite}｜名額等待逾時｜main {_short(info['head'])}｜"
                f"不二分、不暫停、不推進綠燈基準；下一輪有結果前，觸及它的合併跑全套件")
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def not_executed_suites(self) -> dict:
        """最近一輪未執行的套件 -> {head, at}；欄位缺漏（舊狀態檔）回空 dict，無法解析拋 PeriodicStateError。"""
        return _dict_field(self.read_state(), "not_executed")

    def _notify_env_error(self, suite: str, info: dict) -> None:
        """環境錯誤通知：寫 worktree-merge.log（同行 stdout）與 stderr。"""
        line = (f"{PERIODIC_LINE_PREFIX} 環境錯誤｜套件 {suite}｜{info['detail']}｜main {_short(info['head'])}｜"
                f"{ENV_ERROR_ADVICE}；不二分、不暫停、不推進綠燈基準")
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def env_error_suites(self) -> dict:
        """最近一輪環境錯誤的套件 -> {head, at, detail}；欄位缺漏回空 dict，無法解析拋 PeriodicStateError。"""
        return _dict_field(self.read_state(), "env_errors")

    def _notify(self, suite: str, info: dict, label: str) -> None:
        """通知必寫 worktree-merge.log（同行 stdout），並寫 stderr。"""
        line = (f"{PERIODIC_LINE_PREFIX} {label}｜套件 {suite}｜定位 {_short(info.get('culprit'))}｜"
                f"分支 {info.get('branch') or '不明'}｜票 {info.get('ticket') or '不明'}｜"
                f"暫停受影響套件的合併，修正或 revert 合入後重跑全綠才解除")
        if info.get("reason"):
            line += f"｜{info['reason']}"
        _emit_result(self.repo, line)
        sys.stderr.write(line + "\n")

    def _locate(self, suite: str, green: Optional[str], head: str, snap: str) -> dict:
        info = {"culprit": None, "branch": "", "ticket": "", "red_head": head,
                "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": ""}
        if not green:
            info["reason"] = "無該套件的綠燈基準，未二分"
            return info
        try:
            culprit = self._bisect(suite, green, head, snap)
        except _BisectUndetermined as exc:  # 停止二分；套件在 head 已實測紅燈，仍照紅燈暫停
            info["reason"] = f"二分途中未判定（{str(exc).splitlines()[0]}），未指名提交"
            return info
        except Exception as exc:  # 二分失敗仍須暫停（保守一側），原因寫進暫停資訊與日誌
            info["reason"] = f"二分失敗：{exc}"
            return info
        if culprit is None:
            info["reason"] = "綠燈基準不在 main 歷史上或其後無 commit，未二分"
            return info
        subject = _git(["log", "-1", "--format=%s", culprit], self.repo).stdout.decode().strip()
        m = _MERGE_SUBJECT.search(subject)
        info.update(culprit=culprit, branch=m.group(1) if m else "", ticket=(m.group(2) or "") if m else "")
        return info

    def _bisect(self, suite: str, green: str, head: str, snap: str) -> Optional[str]:
        """沿用 _BatchRun 的前綴對半：points[lo] 綠、points[hi] 紅，測 mid 收斂到 hi=lo+1，回 points[hi]。"""
        commits = self._first_parent(green, head)
        if not commits:
            return None
        points = [green] + commits
        lo, hi = 0, len(points) - 1
        while hi > lo + 1:
            mid = (lo + hi) // 2
            if self._red_at(suite, points[lo], points[mid], points[hi], snap):
                hi = mid
            else:
                lo = mid
        return points[hi]

    def _red_at(self, suite: str, green: str, cand: str, red: str, snap: str) -> bool:
        """沿用 MergeGate 的規則：與綠端差異不觸及該套件即綠、與紅端差異不觸及即紅，否則在 cand 快照實跑。"""
        for old, new, verdict in ((green, cand, False), (cand, red, True)):
            diff = changed_paths_between(self.repo, old, new)
            if diff is not None and suite not in select_suites(diff, snap, load_base_declaration(self.repo, old)):
                return verdict
        with merge_snapshot(self.repo, cand) as cand_snap:
            verdict = self._run_one(suite, cand_snap, cand)
        if has_no_result(verdict.kind):
            raise _BisectUndetermined(verdict.reason)
        return verdict.kind != KIND_GREEN
