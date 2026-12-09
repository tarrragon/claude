#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6.0"]
# ///
"""
.claude 資料夾同步腳本 - 從獨立 repo 拉取更新

跨平台支援：macOS / Linux / Windows
依賴：Python 3.8+, git

拉取內容:
  - .claude/ 目錄所有檔案（同步覆蓋 + 清理遠端已刪除的檔案）
  - FLUTTER.md（若遠端 project-templates 中存在）

不覆蓋內容:
  - 根目錄 CLAUDE.md（保留專案特定配置）
  - .claude/hook-logs/（本地日誌）
  - .claude/handoff/（本地交接檔案）

Safety net:
  上游 repo 的 hook 檔案 mode 可能已損壞（Windows 推送時 NTFS 無 exec bit），
  本腳本會在同步後自動對 .claude/hooks/**/*.py 強制 chmod +x。
  完整背景與除錯指南詳見 WINDOWS-NOTES.md。
"""

import argparse
import copy
import filecmp
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

try:
    import yaml
except ImportError:
    yaml = None

# 排除分類與 should_exclude 由 SSOT manifest 統一提供（ARCH-020）。
# pull 端的三方合併用 should_exclude 過濾 LOCAL_ONLY / 憑證檔，避免本地 runtime
# state 被遠端 delta 蓋掉，與 push/status 端共用同一判定避免漂移。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.sync_exclude_manifest import (  # noqa: E402
    ALL_TOOL_ARTIFACT_PATTERNS,
    LOCAL_ONLY_PATTERNS,
    TOOL_ARTIFACT_DIR_SUFFIXES,
    is_preserved as _is_preserved,  # preserve 判定與 push 共用（目錄項以前綴比對）
    preserve_touches_dir as _preserve_touches_dir,
    should_exclude_on_pull as should_exclude,  # pull 方向多排除 .github/（發佈通道資產）
    should_exclude_skill,
    _is_skill_path,
    load_sync_skills_config,
)
# 衝突標記殘留掃描與 REMOTE_ONLY 由可重用模組提供（tarrragon/claude#88），
# 與 SessionStart hook 共用同一範圍判準。
from lib.sync_conflict_residue import (  # noqa: E402
    REMOTE_ONLY,
    SYNC_CONFLICTS_DIR,
    detect_conflict_residue,
    is_outside_pull_scope,
    scan_conflict_marker_residue,
)
from lib.skill_version_diff import (  # noqa: E402
    LOC_CHANGELOG,
    LOC_DUNDER,
    LOC_PLUGIN,
    LOC_PYPROJECT,
    SKILL_DRIFT_PREVIEW_LIMIT,
    check_skill_versions,
    extract_frontmatter_metadata_version,
    extract_skill_versions,
    format_skill_version_diff,
    replace_frontmatter_metadata_version,
    report_skill_repo_drift,
)
from lib.executable_bits import (  # noqa: E402,F401
    iter_shebang_files,
    restore_shebang_exec_bits,  # 保留匯入：test_sync_exec_bit_shebang 以此斷言 pull/push 共用判定
)
# base 與 pin 存在入版控的 sync-base.json，與 push/status 共用同一讀寫入口
from lib.sync_base_store import (  # noqa: E402
    BASE_ACQUIRED_HEAD_FIELD,
    BASE_SHA_FIELD,
    PINNED_VERSION_FIELD,
    read_sync_base_field,
    write_sync_base_field,
)
from lib.hook_registry import COMMAND_TEMPLATE, merge_dispatch_registry  # noqa: E402
from lib.project_hook_registry import manifest_commands, sync as project_hook_registry_sync  # noqa: E402

# skill-sync 是零框架依賴的獨立 uv 套件，未安裝為本腳本的 import 路徑；以 sys.path
# 取用其 public API（與 sync-claude-push.py 對稱）。report_skill_repo_drift 內部
# 延遲 import skill_sync.cli，須在呼叫前確保此路徑已在 sys.path（ARCH-BAL-016：
# pull 端若各自重寫取檔與 repo 來源會與 push 端比對不同的遠端）。
sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "skills" / "skill-sync")
)

# ============================================================================
# Constants
# ============================================================================

REPO_URL = "https://github.com/tarrragon/claude.git"

# Git clone timeout protection (in seconds)
# L1：三方合併需完整 git 歷史（git diff BASE HEAD / git show BASE:path），
# shallow clone 取不到 base commit；改用較寬的 300s timeout 容納 full / blob:none clone。
GIT_CLONE_TIMEOUT_SECONDS = 300

# 全量 overlay 等待確認而中止（SyncAborted.NON_INTERACTIVE）的專屬結束碼。
# 避開 0（成功）、1（其他中止與使用者回答 N）、2（argparse 參數錯誤）；
# /sync-pull 判斷表依此碼進入確認步驟，--confirm-overlay 後續相關檢查可沿用。
EXIT_CONFIRM_REQUIRED = 10

# --confirm-overlay <sha> 接受的最短 SHA 前綴長度（git 預設 short sha 為 7）。
MIN_BOUND_SHA_LENGTH = 7

# sync-pull 完成後的 hook import 煙霧測試（issue #10 斷裂 4）。
# py_compile 只檢查語法不執行 import，無法偵測上游 lib 重構 / 新增 dependency
# 導致的 runtime import 斷裂；本驗證複用 test-hook-imports.sh。
HOOK_IMPORT_TEST_RELPATH = "scripts/test-hook-imports.sh"
HOOK_IMPORT_TEST_TIMEOUT_SECONDS = 300
# post-sync 檢查中「未驗證」的項目名稱；pull 收尾時於 stderr 末段摘要
_UNVERIFIED_CHECKS: list[str] = []
_UPSTREAM_STATUS_LINES: list[str] = []
# test-hook-imports.sh 在有 hook 無法判定（依賴環境不可用）時印出的摘要行開頭
HOOK_IMPORT_INCOMPLETE_MARKER = "Hook import check incomplete:"

# 本機同步狀態檔（pending base、自動登記紀錄等）。base 與 pin 不在此檔，
# 見 lib/sync_base_store.py。
SYNC_STATE_FILENAME = ".sync-state.json"

# 三方合併衝突暫存目錄（M3：local-only，不推送）：SYNC_CONFLICTS_DIR 定義在
# lib/sync_conflict_residue.py，頂部匯入。

# 版本檔衝突自動採 upstream 的白名單（相對 .claude/ 的路徑）。
# 背景：push 腳本只 bump 遠端 repo 的 VERSION / CHANGELOG.md，本地副本永遠 stale，
# 屬每次 pull 必重演的系統性衝突，無人工判斷價值。自動採 upstream 時仍寫
# .sync-conflicts/ 對照副本（含衝突標記），保留人工事後檢視的依據。
VERSION_FILES_TAKE_UPSTREAM = frozenset({"VERSION", "CHANGELOG.md"})
GIT_HTTP_LOW_SPEED_LIMIT_BYTES = "1000"
GIT_HTTP_LOW_SPEED_TIME_SECONDS = "30"

# Changed files display limit
MAX_CHANGED_FILES_DISPLAY = 3
# cleanup_stale_files 為變空的目錄加在 removed 條目的字尾；對帳端據此分流（不計入檔案數）
EMPTY_DIR_SUFFIX = "/ (empty dir)"

# 大檔案比對閾值（超過此大小只比 size，不做全量內容比對）
_LARGE_FILE_THRESHOLD = 1_048_576  # 1MB

# 遠端 repo 專有（REMOTE_ONLY）：定義在 lib/sync_conflict_residue.py，頂部匯入。

# 本地專有：只存在於本地，同步時不刪除也不覆蓋
#
# 名稱集改由 manifest 的 LOCAL_ONLY_PATTERNS 推導，不再本檔獨立
# 維護第二份清單——原 SKIP_DURING_SYNC（O(1) 名稱早退，效能層）與 should_exclude
# 消費的 LOCAL_ONLY_PATTERNS（完整路徑比對，正確性層）為雙 SOT，曾漂移 6 項
# （.sync-conflicts / .version-release.yaml / TASK_AVOIDANCE_FIX_MODE /
# dispatch-active.lock / scheduled_tasks.lock / sync-skills.yaml）。
# 推導後兩者結構上不可能再漂移；LOCAL_ONLY_PATTERNS 本身即名稱集，故 SKIP_DURING_SYNC
# 仍保有 O(1) 名稱早退特性，未退化為逐項 should_exclude 路徑比對。
# 分類定義（A - Runtime state / B - Local-only settings / C - Session-bound log）
# 見 .claude/lib/sync_exclude_manifest.py 與 .claude/references/sync-exclusion-guide.md。
SKIP_DURING_SYNC = REMOTE_ONLY | LOCAL_ONLY_PATTERNS

# Q：備份 .claude 時排除的工具產物，避免備份 bloat / 變慢
# / 遇 broken symlink 拋例外。由 manifest 的工具產物類別推導，不在本檔另列名單
# （原為獨立宣告的 3 個名稱，manifest 新增 .ruff_cache 等之後即漂移）。
# 只取工具產物、不取 LOCAL_ONLY 全集：備份供使用者手動還原，本地狀態必須留在備份內。
BACKUP_IGNORE_PATTERNS = tuple(sorted(ALL_TOOL_ARTIFACT_PATTERNS)) + tuple(
    f"*{suffix}" for suffix in sorted(TOOL_ARTIFACT_DIR_SUFFIXES)
)

# 同步後還原 executable bit 的判準（首行 shebang 即 +x，非 shebang 不動）在
# lib/executable_bits.py，與 sync-claude-push.py 共用（tarrragon/claude#21）。
# 舊判準以目錄名 hooks/ 加 settings.json 反查為邊界，hooks/ 外的 shebang 腳本
# 在上游以 100644 追蹤時，pull 後失去執行權限。


# extract_skill_versions / format_skill_version_diff / report_skill_repo_drift /
# SKILL_DRIFT_PREVIEW_LIMIT 已提升至 .claude/lib/skill_version_diff.py，由本檔
# 頂部 import（消除與 sync-claude-push.py 的逐字重複）。


class PreserveParseError(ValueError):
    """備用解析器無法可靠解析 sync-preserve.yaml（訊息含原因、位置、處置）。"""


def load_preserve_list(claude_dir: Path) -> set[str]:
    """讀取 sync-preserve.yaml 中的本地特化檔案清單。

    若檔案不存在，回傳空集合（合法情境：專案未定義 preserve 清單）。
    若檔案存在但解析失敗，fail-loud（stderr 警告 + raise），不靜默回空集合。

    H：靜默回空集合會關閉全部 preserve 保護，導致本地
    特化檔案（settings.local.json 等）被遠端覆蓋。違反 quality-baseline
    規則 4（禁止靜默失敗），故 malformed preserve 改為 fail-loud。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        set[str]: 需要保留的相對路徑集合（相對於 .claude/）

    例外:
        Exception: sync-preserve.yaml 存在但無法解析時拋出（fail-loud）。
    """
    preserve_file = claude_dir / "sync-preserve.yaml"
    if not preserve_file.exists():
        return set()

    content = preserve_file.read_text(encoding="utf-8")

    # 嘗試使用 PyYAML，若未安裝則用簡易解析
    if yaml is not None:
        try:
            data = yaml.safe_load(content)
        except Exception as exc:
            # fail-loud：雙通道可觀測性（stderr + raise），禁止靜默回空集合
            sys.stderr.write(
                f"[sync-pull] preserve 清單解析失敗，sync 中止以避免關閉全部 "
                f"preserve 保護: {preserve_file}: {exc}\n"
            )
            raise
        if isinstance(data, dict) and isinstance(data.get("preserve"), list):
            return set(data["preserve"])
        # 結構不符（非 dict 或 preserve 非 list）：可能 YAML 合法但格式錯誤
        if data is None:
            return set()
        sys.stderr.write(
            f"[sync-pull] preserve 清單格式錯誤（預期 dict 含 preserve list）"
            f"，sync 中止以避免關閉全部 preserve 保護: {preserve_file}\n"
        )
        raise ValueError(
            f"sync-preserve.yaml 格式錯誤：預期 'preserve:' 為 list，"
            f"實際得到 {type(data).__name__}"
        )

    # 簡易 fallback 解析：讀取 "- path" 格式的行
    #
    # fail-loud：簡易解析器只支援「preserve: 後接 '- path' 區塊清單」這一種
    # 格式。遇到無法可靠解析的結構（tab 縮排、inline flow 清單 'preserve: [...'）
    # 時，必須 fail-loud（stderr 警告 + raise），不可靜默回空集合——靜默回空
    # 會關閉全部 preserve 保護，導致本地特化檔案被遠端覆蓋（違反 quality-baseline
    # 規則 4，禁止靜默失敗）。
    paths: set[str] = set()
    in_preserve = False
    for line in content.splitlines():
        if "\t" in line:
            # tab 縮排是 YAML 語法錯誤，簡易解析器無法可靠處理
            raise PreserveParseError(
                f"sync-preserve.yaml 含 tab 縮排，無 PyYAML 時無法可靠解析"
                f"（位置：{preserve_file}）。處置：改用空白縮排，或安裝 PyYAML 後重跑。"
            )
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        # 鍵行值：去除 YAML 行尾註解（'#' 前須有空白才算註解）與所有空白
        key_value = re.split(r"\s#", stripped[len("preserve:"):], maxsplit=1)[0]
        key_value = "".join(key_value.split())
        is_preserve_key = stripped.startswith("preserve:")
        if is_preserve_key and key_value == "":
            in_preserve = True
            continue
        if is_preserve_key and key_value == "[]":
            # 合法 YAML、語意為空清單（有 PyYAML 時同樣解析為空）
            in_preserve = False
            continue
        if is_preserve_key:
            # 非空 inline flow 清單，簡易解析器無法處理
            raise PreserveParseError(
                f"sync-preserve.yaml 使用非空 inline flow 清單，無 PyYAML 時無法"
                f"可靠解析（位置：{preserve_file}）。處置：改寫成區塊清單"
                f"（preserve: 後每行 '- path'），或安裝 PyYAML 後重跑。"
            )
        if in_preserve and stripped.startswith("- "):
            # 去除行尾註解（'#' 前須有空白才算註解），與鍵行規則一致
            paths.add(re.split(r"\s#", stripped[2:], maxsplit=1)[0].strip())
        elif stripped and not stripped.startswith("#"):
            # 只有非空、非註解的行才關閉 preserve 區塊
            in_preserve = False
        # 空行和註解行不影響 in_preserve 狀態
    return paths


def print_color(msg: str, color: str = "yellow") -> None:
    """輸出彩色訊息到標準輸出。

    使用 ANSI 顏色代碼，在 Windows 無終端環境下自動降級為無色輸出。

    參數:
        msg: 要輸出的訊息文字
        color: 顏色名稱，支援 "green"、"yellow"、"red"，預設為 "yellow"

    異常:
        無，異常情況會自動降級處理
    """
    colors = {"green": "\033[0;32m", "yellow": "\033[1;33m", "red": "\033[0;31m"}
    nc = "\033[0m"
    if sys.platform == "win32" and not os.environ.get("TERM"):
        print(msg)
    else:
        print(f"{colors.get(color, '')}{msg}{nc}")


def run_git(args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
    """執行 git 命令並回傳結果。

    以子流程方式執行 git 命令，捕獲標準輸出和標準錯誤，
    結果以文字格式儲存在 CompletedProcess 物件中。

    參數:
        args: git 命令的引數清單（不包含 "git" 本身）
        cwd: 執行命令的工作目錄，預設為 None（使用目前工作目錄）

    傳回:
        subprocess.CompletedProcess: 包含 returncode、stdout、stderr 的結果物件
    """
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


def find_project_root() -> Path:
    """向上尋找專案根目錄。

    從目前工作目錄開始，逐層向上尋找 .claude 目錄。
    若找不到，輸出錯誤訊息並終止程式。

    傳回:
        Path: 專案根目錄路徑（包含 .claude 的目錄）

    異常:
        呼叫 sys.exit(1)，如果找不到 .claude 目錄則終止程式
    """
    current = Path.cwd()
    while current != current.parent:
        if (current / ".claude").is_dir():
            return current
        current = current.parent
    print_color("找不到 .claude 目錄，請在專案根目錄執行此腳本", "red")
    sys.exit(1)


def check_uncommitted_changes(project_root: Path) -> None:
    """檢查 .claude 的未提交變更。

    執行 git diff 檢查工作目錄和暫存區是否有未提交的變更。
    若發現變更則輸出警告訊息並終止程式，防止同步時發生衝突。

    參數:
        project_root: 專案根目錄路徑

    異常:
        呼叫 sys.exit(1)，若有未提交變更或 git 命令失敗則終止程式
    """
    result = run_git(
        ["diff", "--name-only", "--", ".claude"],
        cwd=str(project_root),
    )
    cached = run_git(
        ["diff", "--cached", "--name-only", "--", ".claude"],
        cwd=str(project_root),
    )
    if result.returncode != 0 or cached.returncode != 0:
        print_color("警告: git diff 執行失敗，請確認 git 狀態正常", "red")
        sys.exit(1)
    has_changes = bool(result.stdout.strip() or cached.stdout.strip())
    if has_changes:
        print_color("警告: .claude 有未提交的變更", "red")
        print("請先提交或暫存變更，避免衝突")
        sys.exit(1)


def clone_repo(temp_dir: Path) -> None:
    """從遠端 repo 克隆最新版本到臨時目錄。

    L1：三方合併需要 base commit 可達（git diff BASE HEAD / git show BASE:path），
    淺層 clone（--depth 1）取不到歷史。改用 --filter=blob:none 的 partial clone：
    保留完整 commit graph（base commit 可達），blob 按需 lazy fetch，兼顧速度與可達性。
    若 partial clone 不被遠端支援，降級為 full clone。timeout 拉寬至 300s。

    參數:
        temp_dir: 臨時目錄路徑，克隆內容將放置於此

    異常:
        subprocess.TimeoutExpired: 若克隆超過設定的超時時間
        呼叫 sys.exit(1)，若克隆命令失敗則終止程式
    """
    env = os.environ.copy()
    env["GIT_HTTP_LOW_SPEED_LIMIT"] = GIT_HTTP_LOW_SPEED_LIMIT_BYTES
    env["GIT_HTTP_LOW_SPEED_TIME"] = GIT_HTTP_LOW_SPEED_TIME_SECONDS

    # 先嘗試 blob:none partial clone（保留 commit graph，blob lazy fetch）
    result = subprocess.run(
        ["git", "clone", "--filter=blob:none", REPO_URL, str(temp_dir)],
        capture_output=True,
        text=True,
        env=env,
        timeout=GIT_CLONE_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        # 降級為 full clone（partial clone 不被遠端支援時）
        print_color("   partial clone 失敗，降級為 full clone...", "yellow")  # i18n-exempt
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
        temp_dir.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            ["git", "clone", REPO_URL, str(temp_dir)],
            capture_output=True,
            text=True,
            env=env,
            timeout=GIT_CLONE_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            print_color(f"git clone 失敗: {result.stderr}", "red")
            sys.exit(1)
    _disable_auto_gc(temp_dir)


def _disable_auto_gc(temp_dir: Path) -> None:
    """關閉暫存 clone 的 auto gc 與 maintenance。

    partial clone 逐檔 lazy fetch base blob，每次新增一個 pack；累積約 50 個
    pack 會觸發 auto gc 使 clone 損壞（tarrragon/claude#143）。暫存 clone
    用完即棄，不需要 gc。
    """
    for key, value in (("gc.auto", "0"), ("maintenance.auto", "false")):
        run_git(["config", key, value], cwd=str(temp_dir))


# ============================================================================
# 三方合併核心（A3+L+M）：base snapshot delta + 逐檔三方合併 + 原子套用
# ============================================================================


# sentinel：區分「完全未帶 --bump」與「帶 --bump 但無版本值」（後者的 argparse
# 值為 None，語意等同 bump 至 latest；兩者不可共用同一個 None）。
_BUMP_NOT_SET = object()


def read_base_sha(claude_dir: Path) -> str | None:
    """讀取 last_synced_base_sha（sync-base.json，缺值時回退舊位置 .sync-state.json）。

    無檔案 / 無欄位 / 解析失敗皆回傳 None（觸發全量 overlay fallback）。不寫檔。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        str | None: 上次同步的上游 base commit SHA，無則 None
    """
    return read_sync_base_field(claude_dir, BASE_SHA_FIELD)


def write_base_sha(claude_dir: Path, base_sha: str) -> None:
    """同步成功後，將上游 HEAD SHA 寫入 sync-base.json 的 last_synced_base_sha。

    單一 base 欄位（H1：禁雙欄位）；舊位置的 base、pin 同時遷移到 sync-base.json。

    參數:
        claude_dir: .claude 目錄路徑
        base_sha: 本次同步上游 HEAD 的 commit SHA
    """
    write_sync_base_field(claude_dir, BASE_SHA_FIELD, base_sha)
    # 記下取得 base 當下的本地 HEAD，供 push --clean 判斷刪除 commit 是否早於 base。
    # 取不到（非 git 專案、空 repo）時，只在已有舊值時寫空字串清掉，讀端視同缺值。
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(claude_dir.parent),
        capture_output=True, text=True,
    )
    acquired = head.stdout.strip() if head.returncode == 0 else ""
    if acquired or read_sync_base_field(claude_dir, BASE_ACQUIRED_HEAD_FIELD):
        write_sync_base_field(claude_dir, BASE_ACQUIRED_HEAD_FIELD, acquired)


# 衝突輪的待確認 base（tarrragon/claude#88）。衝突輪不推進 base，改把本輪上游
# HEAD 記在這個欄位；操作者解完衝突後以 --resolve-done 確認無殘留標記，再升為
# base。與 BASE_SHA_FIELD 語意不同（候選 vs 已確認），不屬 H1 禁止的雙欄位。
PENDING_BASE_SHA_FIELD = "pending_base_sha"


def _load_sync_state(claude_dir: Path) -> dict:
    """讀取 .sync-state.json；無檔案或解析失敗回空 dict。"""
    state_file = claude_dir / SYNC_STATE_FILENAME
    if not state_file.exists():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        # 狀態檔損毀視同無狀態（與 read_base_sha 一致，退回全量 overlay 路徑）
        return {}
    return data if isinstance(data, dict) else {}


def _save_sync_state(claude_dir: Path, data: dict) -> None:
    (claude_dir / SYNC_STATE_FILENAME).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def read_pending_base_sha(claude_dir: Path) -> str | None:
    """讀取衝突輪記錄的待確認 base；無則 None。"""
    sha = _load_sync_state(claude_dir).get(PENDING_BASE_SHA_FIELD)
    return sha if isinstance(sha, str) and sha else None


PENDING_DELTA_FILES_FIELD = "pending_delta_files"


def write_pending_base_sha(
    claude_dir: Path, pending_sha: str | None, delta_files: list[str] | None = None
) -> None:
    """寫入（或以 None 清除）待確認 base，保留其他欄位。

    delta_files：該輪上游 A/M 檔（相對 .claude/），供 resolve_done 核對本地是否都在。
    """
    data = _load_sync_state(claude_dir)
    if pending_sha:
        data[PENDING_BASE_SHA_FIELD] = pending_sha
        if delta_files is not None:
            data[PENDING_DELTA_FILES_FIELD] = delta_files
    else:
        data.pop(PENDING_BASE_SHA_FIELD, None)
        data.pop(PENDING_DELTA_FILES_FIELD, None)
    _save_sync_state(claude_dir, data)


def _pending_round_delta_files(
    temp_dir: Path, base_sha: str, preserve: set[str]
) -> list[str]:
    """本輪上游 A/M 且屬同步範圍的檔案（相對 .claude/），已排序。"""
    files = []
    for repo_rel, status in compute_upstream_delta(temp_dir, base_sha).items():
        claude_rel = _rel_under_claude(repo_rel)
        if status not in ("A", "M") or claude_rel is None:
            continue
        if should_exclude(Path(claude_rel)) or claude_rel in preserve:
            continue
        files.append(claude_rel)
    return sorted(files)


def resolve_done(claude_dir: Path) -> int:
    """--resolve-done：確認衝突已解，把 pending base 升為 base。

    先以 scan_conflict_marker_residue 掃同步範圍內的殘留標記：有殘留即拒絕
    並在 stderr 列出檔名，base 與 pending 都不動；無殘留才推進 base 並清除
    pending。不 clone、不寫其他檔案。

    Why：衝突輪不推進 base 時，下一輪 pull 以舊 base 合併，已解的衝突會重報；
    過去只能手改 .sync-state.json，沒有「是否真的解完」的防呆。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        int: 0 = 已推進或無待確認 base；1 = 有殘留標記，拒絕推進
    """
    pending = read_pending_base_sha(claude_dir)
    if not pending:
        print_color("沒有待確認的 pending base，無需 --resolve-done", "green")  # i18n-exempt
        return 0
    hits = scan_conflict_marker_residue(claude_dir)
    if hits:
        sys.stderr.write(
            f"[sync-pull] 仍有 {len(hits)} 個同步範圍內的檔案殘留衝突標記，"
            "拒絕推進 base；解完後再執行 --resolve-done:\n"  # i18n-exempt
        )
        for hit in hits:
            sys.stderr.write(f"  - {hit}\n")
        return 1
    recorded = _load_sync_state(claude_dir).get(PENDING_DELTA_FILES_FIELD) or []
    missing = [rel for rel in recorded if not (claude_dir / rel).exists()]
    if missing:
        # 不新增拒絕條件（刻意刪除亦屬合法）；列出供操作者確認，exit code 不變
        sys.stderr.write(
            f"[sync-pull] 警示: 本輪上游 A/M 檔有 {len(missing)} 個本地缺漏"
            "（可能是解衝突時被丟棄）；推進 base 後這些檔不會再自動帶入，"
            "需要的話請手動從上游複製:\n"  # i18n-exempt
        )
        for rel in missing:
            sys.stderr.write(f"  - {rel}\n")
    write_base_sha(claude_dir, pending)
    write_pending_base_sha(claude_dir, None)
    print_color(f"已將 pending base 升為 base SHA: {pending[:12]}", "green")  # i18n-exempt
    return 0


def warn_pending_base(claude_dir: Path) -> str | None:
    """一般 pull 開始時，若有 pending base 則提示先執行 --resolve-done（不阻擋）。"""
    pending = read_pending_base_sha(claude_dir)
    if pending:
        print_color(
            f"提示: 上次 pull 有衝突，pending base {pending[:12]} 尚未確認。"  # i18n-exempt
            "解完衝突後請先執行 sync-pull --resolve-done 推進 base，"  # i18n-exempt
            "否則本次 pull 會以舊 base 合併，已解的衝突可能重報。",  # i18n-exempt
            "yellow",
        )
    return pending


# 版本 pin（存於 sync-base.json，欄位名見 lib/sync_base_store.py）。值為 "latest" 或
# "vX.Y.Z"（亦接受無 v 前綴的 X.Y.Z）。未設或 "latest" 時 target = 上游 HEAD。
PIN_LATEST = "latest"


def read_pinned_version(claude_dir: Path) -> str | None:
    """讀取 pinned_version（sync-base.json，缺值時回退舊位置；pin-aware pull）。

    無檔案 / 無欄位 / 解析失敗皆回傳 None。None 與 "latest" 在 resolve_target_ref
    皆解析為上游 HEAD（向後相容：未設 pin 的既有 consumer 行為不變）。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        str | None: pin 值（"latest" 或版本字串），未設則 None
    """
    return read_sync_base_field(claude_dir, PINNED_VERSION_FIELD)


def resolve_target_ref(temp_dir: Path, pinned_version: str | None) -> str:
    """將 pinned_version 解析為上游 clone 中的目標 commit SHA。

    向後相容核心：pinned_version 為 None 或 "latest" 時回傳上游 HEAD 的 SHA，
    與現行（pull 永遠對齊 HEAD）行為完全一致，不破既有 consumer。

    pin 特定版時，正規化為 v<X.Y.Z> tag（接受帶或不帶 v 前綴的輸入）並解析該
    tag 指向的 commit。tag 不存在時 fail-loud（sys.exit）——pin 至不存在版本是
    使用者明確錯誤，靜默退回 HEAD 會讓 consumer 誤以為 pin 生效（違反 quality-
    baseline 規則 4：禁靜默失敗）。

    參數:
        temp_dir: 上游 repo clone 路徑
        pinned_version: pin 值（None / "latest" / 版本字串）

    傳回:
        str: 目標 commit SHA

    例外:
        SystemExit: pin 特定版但對應 tag 不存在 / HEAD 無法解析時終止。
    """
    if pinned_version is None or pinned_version == PIN_LATEST:
        result = run_git(["rev-parse", "HEAD"], cwd=str(temp_dir))
        if result.returncode != 0 or not result.stdout.strip():
            print_color("無法解析上游 HEAD，pull 中止", "red")
            sys.exit(1)
        return result.stdout.strip()

    tag_name = pinned_version if pinned_version.startswith("v") else f"v{pinned_version}"
    result = run_git(
        ["rev-list", "-n", "1", f"refs/tags/{tag_name}"], cwd=str(temp_dir)
    )
    if result.returncode != 0 or not result.stdout.strip():
        print_color(
            f"pin 版本 {tag_name} 在上游不存在（無對應 tag），pull 中止。"
            f"請確認 pinned_version 正確或改用 --bump latest。",
            "red",
        )
        sys.stderr.write(
            f"[sync-pull] pinned_version {tag_name} 對應 tag 不存在於上游\n"
        )
        sys.exit(1)
    return result.stdout.strip()


def update_pinned_version(claude_dir: Path, version: str | None) -> None:
    """--bump：更新 sync-base.json 的 pinned_version 欄位。

    version 為 None 時設為 "latest"（bump 至最新）；否則設為指定版本字串。
    保留既有欄位（last_synced_base_sha），僅覆寫 pinned_version；無檔時建立。

    參數:
        claude_dir: .claude 目錄路徑
        version: 目標 pin 版本；None 表示 "latest"
    """
    write_sync_base_field(claude_dir, PINNED_VERSION_FIELD, version if version else PIN_LATEST)


def is_base_reachable(temp_dir: Path, base_sha: str) -> bool:
    """驗證 base_sha 在上游 clone 中可達為 commit 物件（H4）。

    用 git cat-file -e <sha>^{commit}：物件存在且可解析為 commit 才回 True。
    不可達（上游 force-push / GC / partial clone 未抓到）回 False，呼叫端降級全量 overlay。

    參數:
        temp_dir: 上游 repo clone 路徑
        base_sha: 待驗證的 base commit SHA

    傳回:
        bool: base commit 可達為 True
    """
    if not base_sha:
        return False
    result = run_git(
        ["cat-file", "-e", f"{base_sha}^{{commit}}"], cwd=str(temp_dir)
    )
    return result.returncode == 0


def compute_upstream_delta(temp_dir: Path, base_sha: str) -> dict[str, str]:
    """計算上游從 base_sha 到 HEAD 的檔案變更 delta（H3）。

    用 git diff --name-status --no-renames base HEAD：
      - --no-renames 使 rename 退化為 D(舊路徑) + A(新路徑)，避免 rename 偵測的
        路徑對應複雜度，三方合併端只需處理 A/M/D 三種狀態。
      - 輸出每行格式 "<status>\\t<path>"，以 split('\\t') 解析並斷言欄位數，
        防止含空白路徑被空白切割誤判。

    參數:
        temp_dir: 上游 repo clone 路徑
        base_sha: base commit SHA

    傳回:
        dict[str, str]: {相對 repo root 的路徑: 狀態字母}，狀態 ∈ {A, M, D}
    """
    result = run_git(
        ["diff", "--name-status", "--no-renames", "-z", base_sha, "HEAD"],
        cwd=str(temp_dir),
    )
    delta: dict[str, str] = {}
    if result.returncode != 0:
        return delta
    # -z 格式："<status>\0<path>\0"；--no-renames 保證恆為兩段一組（無 rename 三段形態）
    fields = result.stdout.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    assert len(fields) % 2 == 0, f"非預期的 diff -z 格式（欄位數為奇數）: {fields!r}"
    for status, path in zip(fields[0::2], fields[1::2]):
        # 只取狀態首字母（A/M/D），忽略 score 後綴
        delta[path] = status.strip()[:1]
    return delta


_CLONE_CORRUPTION_MARKERS = (
    "bad object", "corrupt", "packfile", "missing blob", "missing tree",
    "unable to read", "invalid object", "did not match", "loose object",
)


def _is_clone_corruption(detail: str) -> bool:
    """stderr 含物件庫損壞特徵（而非網路錯誤）時回 True。"""
    lowered = detail.lower()
    return any(marker in lowered for marker in _CLONE_CORRUPTION_MARKERS)


class BaseBlobReadError(RuntimeError):
    """base 版本的檔案存在但讀取失敗（與「base 無此路徑」不同）。"""

    def __init__(self, sha: str, rel_path: str, stderr: bytes) -> None:
        detail = stderr.decode("utf-8", errors="replace").strip()
        if _is_clone_corruption(detail):
            action = (
                "判定為暫存 clone 損壞（非網路問題，單純重跑通常無效）；"
                "處置：以 GIT_CONFIG_COUNT 等環境變數關閉 gc.auto 與 "
                "maintenance.auto 後重跑 sync-pull（見 tarrragon/claude#143）"
            )
        else:
            action = "判定為網路錯誤；處置：確認網路與上游 remote 可達後重跑 sync-pull"
        super().__init__(
            f"無法讀取 base {sha[:12]} 的 {rel_path}（{detail}）；"
            f"{action}，本次未套用任何變更"
        )


class PendingBaseBlobReadError(BaseBlobReadError):
    """pending base 版本的檔案讀取失敗；訊息標明是 pending base 並給 pending 專用處置。"""

    def __init__(self, sha: str, rel_path: str, stderr: bytes) -> None:
        detail = stderr.decode("utf-8", errors="replace").strip()
        RuntimeError.__init__(
            self,
            f"無法讀取 pending base {sha[:12]} 的 {rel_path}（{detail}）；"
            "處置：網路或 remote 暫時不可達 -> 確認後重跑 sync-pull；"
            "若 pending base 已不存在於上游（上游改寫歷史）-> 重跑仍會失敗，"
            "且不要執行 --resolve-done（它會把不存在的 SHA 升為 base）："
            "先確認同步範圍內已無衝突標記，再從 .claude/.sync-state.json 刪除 "
            "pending_base_sha 與 pending_delta_files 兩個欄位後重跑，"
            "本次以舊 base 合併；本次未套用任何變更",  # i18n-exempt
        )


def _read_upstream_blob(
    temp_dir: Path, sha: str, rel_path: str,
    error_cls: type[BaseBlobReadError] = BaseBlobReadError,
) -> bytes | None:
    """讀取上游 repo 在 sha 版本下指定路徑的檔案內容（git show sha:path）。

    路徑不存在於該版本時回 None（例如 A 狀態檔在 base 無內容）。
    路徑存在但讀取失敗（如 partial clone 的 promisor 不可達）時 fail-loud 拋
    BaseBlobReadError，不與「base 無此檔」混為同值，否則 local==base 會被
    誤判為 add/add 整檔衝突。

    參數:
        temp_dir: 上游 repo clone 路徑
        sha: commit SHA
        rel_path: 相對 repo root 的路徑

    傳回:
        bytes | None: 檔案內容，base 確實無此路徑回 None

    拋出:
        BaseBlobReadError: 無法判定路徑是否存在，或路徑存在但內容讀取失敗
    """
    tree = subprocess.run(
        ["git", "ls-tree", sha, "--", rel_path],
        cwd=str(temp_dir),
        capture_output=True,
    )
    if tree.returncode != 0:
        raise error_cls(sha, rel_path, tree.stderr)
    if not tree.stdout.strip():
        return None
    result = subprocess.run(
        ["git", "show", f"{sha}:{rel_path}"],
        cwd=str(temp_dir),
        capture_output=True,
    )
    if result.returncode != 0:
        raise error_cls(sha, rel_path, result.stderr)
    return result.stdout


# SKILL.md 檔名（大小寫敏感，符合專案慣例）：三方合併時用來判斷是否嘗試
# metadata.version 專屬解衝突。
_SKILL_MD_FILENAME = "SKILL.md"


def _semver_key(version: str) -> tuple[int, int, int]:
    """將版本字串解析為整數 tuple 供比較（非嚴格 semver，容錯非數字段為 0）。

    只取前三段（major.minor.patch），任何一段非純數字時取其中的數字字元、
    無數字字元則視為 0（防禦性，不因非常規版號格式拋例外中斷合併流程）。
    """
    parts: list[int] = []
    for part in version.split(".")[:3]:
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def _resolve_skill_metadata_version_conflict(
    base_content: bytes, local_content: bytes, upstream_content: bytes
) -> bytes | None:
    """嘗試將 SKILL.md 的三方衝突縮限為 metadata.version 欄位並自動解決。

    Why：skill 版號屬 skill-sync 通道管轄，git pull 的 canonical 只是快照；
    本地與上游各自獨立 bump 版號（consumer 透過 skill-sync 本地更新、canonical
    透過另一 consumer push 更新）是正常情境而非真正內容衝突。若比照 VERSION
    檔案單純採 upstream，會反向丟棄本地已完成的合法 bump；若照一般三方合併
    寫入衝突標記，會使 SKILL.md frontmatter YAML 不可解析、skill 靜默失效
    且無任何錯誤訊號（本函式修復的直接動機）。

    判定：三份內容以同一哨兵值覆寫 metadata.version 欄位後逐字相同，才代表
    差異真的僅限版號欄位；任一方無法擷取到版號、或覆寫後仍不同（代表版號
    之外另有真實內容差異），一律回 None 交由標準三方合併/標記流程處理，
    避免把真正的內容衝突誤判為版號衝突而靜默吃掉對方修改。

    解決：取三者版號中語意最大者（依 _semver_key 比較），以此值覆寫 upstream
    內容的 metadata.version 欄位後回傳——以 upstream 為底本可保留該側除版號
    外的其他合法修改（frontmatter 其餘欄位差異已由上方逐字比對排除）。

    參數:
        base_content, local_content, upstream_content: 三方原始位元組內容

    傳回:
        bytes | None: 可自動解決時回傳合併後內容；否則 None
    """
    try:
        base_text = base_content.decode("utf-8")
        local_text = local_content.decode("utf-8")
        upstream_text = upstream_content.decode("utf-8")
    except UnicodeDecodeError:
        return None

    base_version = extract_frontmatter_metadata_version(base_text)
    local_version = extract_frontmatter_metadata_version(local_text)
    upstream_version = extract_frontmatter_metadata_version(upstream_text)
    if not base_version or not local_version or not upstream_version:
        return None

    sentinel = "0.0.0-version-normalized"
    base_normalized = replace_frontmatter_metadata_version(base_text, sentinel)
    local_normalized = replace_frontmatter_metadata_version(local_text, sentinel)
    upstream_normalized = replace_frontmatter_metadata_version(upstream_text, sentinel)
    if not (base_normalized == local_normalized == upstream_normalized):
        return None

    resolved_version = max(
        local_version, upstream_version, key=_semver_key
    )
    merged_text = replace_frontmatter_metadata_version(upstream_text, resolved_version)
    return merged_text.encode("utf-8")


def three_way_merge_file(
    base_content: bytes | None,
    local_path: Path | None,
    upstream_path: Path | None,
    local_deleted: bool = False,
) -> tuple[bytes | None, bool]:
    """對單一檔案執行三方合併。

    回傳 (merged_content, conflict)：
      - merged_content is None 表示「此檔不應寫入本地」（本地刪除優先保留）
      - conflict True 表示 local 與 upstream 各自修改同一處，需人工處理

    合併規則：
      - 本地已刪除（local_deleted）：保留刪除，回 (None, False)（遷移天然保留）
      - upstream 新增（base 無、local 無）：直接採 upstream
      - 三方齊備：用 git merge-file 做標準三方合併，衝突回 (..., True)
      - 純二進位差異無法 merge 時退化為衝突標記

    參數:
        base_content: base 版本內容（None 表 base 無此檔）
        local_path: 本地檔案路徑（None 表本地無此檔）
        upstream_path: 上游檔案路徑（None 表上游刪除此檔）
        local_deleted: 本地是否已主動刪除此檔

    傳回:
        tuple[bytes | None, bool]: (合併後內容或 None, 是否衝突)
    """
    # 本地刪除優先：不論上游如何，保留本地刪除
    if local_deleted:
        return None, False

    upstream_content = (
        upstream_path.read_bytes() if upstream_path and upstream_path.exists() else None
    )
    local_content = (
        local_path.read_bytes() if local_path and local_path.exists() else None
    )

    # core.autocrlf=true 的工作區為 CRLF、blob 為 LF（#158）：比較前把本地轉為
    # LF 形式，輸出再轉回 CRLF，避免「只差換行」被判為本地修改
    local_original = local_content
    local_is_crlf = _is_crlf_checkout(local_content, base_content, upstream_content)
    if local_is_crlf:
        local_content = local_content.replace(b"\r\n", b"\n")

    merged, conflict = _merge_normalized(
        base_content, local_content, upstream_content, local_path, upstream_path
    )
    if local_is_crlf and merged is not None:
        # 保留本地（含上游刪除而本地確有修改）時，回原始位元組
        if merged == local_content:
            return local_original, conflict
        merged = merged.replace(b"\n", b"\r\n")
    return merged, conflict


def _is_crlf_checkout(
    local_content: bytes | None,
    base_content: bytes | None,
    upstream_content: bytes | None,
) -> bool:
    """本地含 CRLF 而 base/upstream blob 皆無 CR 時，視為 autocrlf 檢出。"""
    if local_content is None or b"\r\n" not in local_content:
        return False
    return all(c is None or b"\r" not in c for c in (base_content, upstream_content))


def _merge_normalized(
    base_content: bytes | None,
    local_content: bytes | None,
    upstream_content: bytes | None,
    local_path: Path | None,
    upstream_path: Path | None,
) -> tuple[bytes | None, bool]:
    """三方內容比較與合併（換行已正規化後的核心邏輯）。"""
    # upstream 刪除此檔
    if upstream_content is None:
        # 上游刪除：若本地未修改（local == base）則跟著刪，否則保留本地
        if local_content is None or local_content == base_content:
            return None, False
        return local_content, False

    # 本地無此檔（upstream 新增）→ 直接採 upstream
    if local_content is None:
        return upstream_content, False

    # 本地與 upstream 內容相同 → 無需合併
    if local_content == upstream_content:
        return upstream_content, False

    # base 無此檔但 local/upstream 皆有且不同 → add/add 衝突
    if base_content is None:
        return upstream_content, True

    # local 未改（== base）→ 採 upstream
    if local_content == base_content:
        return upstream_content, False

    # upstream 未改（== base）→ 採 local（理論上不會進到此函式，防禦性處理）
    if upstream_content == base_content:
        return local_content, False

    # 三方皆不同 → 先嘗試 SKILL.md 版號欄位專屬解衝突（見
    # _resolve_skill_metadata_version_conflict docstring），僅在差異確認
    # 縮限於 metadata.version 欄位時生效；無法縮限（含真實內容差異、非
    # SKILL.md 檔名）則落回標準三方合併，維持既有標記行為不變。
    is_skill_md = (
        (local_path is not None and local_path.name == _SKILL_MD_FILENAME)
        or (upstream_path is not None and upstream_path.name == _SKILL_MD_FILENAME)
    )
    if is_skill_md:
        resolved = _resolve_skill_metadata_version_conflict(
            base_content, local_content, upstream_content
        )
        if resolved is not None:
            return resolved, False

    # 三方皆不同 → git merge-file 標準三方合併
    return _git_merge_three_files(base_content, local_content, upstream_content)


def _git_merge_three_files(
    base_content: bytes, local_content: bytes, upstream_content: bytes
) -> tuple[bytes | None, bool]:
    """用 git merge-file 對三份內容做三方合併，回 (merged, conflict)。"""
    with tempfile.TemporaryDirectory(prefix="claude-merge-") as td:
        tdir = Path(td)
        local_f = tdir / "local"
        base_f = tdir / "base"
        upstream_f = tdir / "upstream"
        local_f.write_bytes(local_content)
        base_f.write_bytes(base_content)
        upstream_f.write_bytes(upstream_content)
        # git merge-file <current> <base> <other>；結果寫回 <current>。
        # -L 自訂標籤取代預設的暫存檔絕對路徑：merged 現在會寫回工作區被人
        # 看到，而非只留在 .sync-conflicts/ 供對照，暫存檔路徑標籤對人工
        # 解衝突無意義。
        result = subprocess.run(
            [
                "git", "merge-file", "-p",
                "-L", "local", "-L", "base", "-L", "upstream",
                str(local_f), str(base_f), str(upstream_f),
            ],
            capture_output=True,
        )
        # returncode: 0 = 乾淨合併；>0 = 衝突數；<0 = 錯誤
        merged = result.stdout
        conflict = result.returncode != 0
        return merged, conflict


def _detect_case_only_renames(delta: dict[str, str]) -> dict[str, str]:
    """偵測 delta 中「純大小寫改名」的 D+A 配對。

    compute_upstream_delta 用 --no-renames，使上游純大小寫改名（如
    skill.md -> SKILL.md）拆為獨立的 D(舊路徑) + A(新路徑) 兩筆 delta。逐一
    處理時，D 半邊以路徑字串構造 local_file，在大小寫不敏感檔案系統上會解析
    到 A 半邊已寫入（或即將寫入）的同一實體檔案，導致誤刪。本函式在套用前找出
    這類配對，使呼叫端能將其還原為單一 rename 操作處理，而非各自獨立套用。

    判定條件（皆須成立）：
      - 存在 D 狀態路徑 old 與 A 狀態路徑 new
      - old.lower() == new.lower()（純大小寫差異，其餘字元相同）
      - old != new（非同一路徑）
      - 同一 lower() 對應恰好一個 D 與一個 A（模糊配對保守略過，交由原有
        逐檔邏輯處理，避免誤配對到無關檔案）

    參數:
        delta: compute_upstream_delta 回傳的 {路徑: 狀態} 字典

    傳回:
        dict[str, str]: {新路徑（A 狀態）: 舊路徑（D 狀態）}
    """
    by_lower: dict[str, dict[str, list[str]]] = {}
    for path, status in delta.items():
        if status not in ("A", "D"):
            continue
        bucket = by_lower.setdefault(path.lower(), {"A": [], "D": []})
        bucket[status].append(path)

    renames: dict[str, str] = {}
    for bucket in by_lower.values():
        a_paths, d_paths = bucket["A"], bucket["D"]
        if len(a_paths) == 1 and len(d_paths) == 1 and a_paths[0] != d_paths[0]:
            renames[a_paths[0]] = d_paths[0]
    return renames


def _find_case_variant_dirent(parent: Path, filename: str) -> str | None:
    """在 parent 目錄以 os.scandir 尋找與 filename 大小寫不敏感相符的真實檔名。

    只用 os.scandir 讀取真實 dirent，不用 Path.exists()：Path.exists() 在
    大小寫不敏感檔案系統上會依路徑字串「別名」解析到實際存在的另一大小寫
    變體，使呼叫端誤判磁碟狀態；os.scandir 回傳的是目錄項本身的真實名稱，
    不受檔案系統大小寫敏感度影響。

    參數:
        parent: 欲搜尋的目錄
        filename: 欲比對的檔名（大小寫不敏感）

    傳回:
        str | None: 找到則回真實檔名（保留原始大小寫），不存在回 None
    """
    target_lower = filename.lower()
    try:
        with os.scandir(parent) as it:
            for entry in it:
                if entry.name.lower() == target_lower and entry.is_file():
                    return entry.name
    except FileNotFoundError:
        return None
    return None


def _apply_case_rename_pair(
    claude_dir: Path,
    temp_dir: Path,
    base_sha: str,
    new_repo_rel: str,
    old_repo_rel: str,
    local_file: Path,
    rollback_log: list,
) -> tuple[int, str | None]:
    """套用單一「純大小寫改名」配對。

    以 old_repo_rel 讀 base 內容、new_repo_rel 讀 upstream 內容；本地內容以
    _find_case_variant_dirent 取得的真實 dirent 讀取（不透過路徑字串
    .exists()，避免大小寫不敏感檔案系統上的路徑別名誤判）。若真實 dirent
    的大小寫與目標新路徑不同（case-sensitive 檔案系統尚未改名，或本地磁碟
    落後於本次改名），先移除舊 dirent 再寫入新路徑，完成實際改名。

    參數:
        claude_dir: .claude 目錄路徑
        temp_dir: 上游 repo clone 路徑
        base_sha: base commit SHA
        new_repo_rel: 新路徑（A 狀態，相對 repo root）
        old_repo_rel: 舊路徑（D 狀態，相對 repo root）
        local_file: 本地目標檔案路徑（claude_dir / 新路徑對應的相對路徑）
        rollback_log: 原子寫入/刪除的回滾記錄（由呼叫端於失敗時統一回滾）

    傳回:
        tuple[int, str | None]: (套用成功數 0 或 1, 衝突時的 claude_rel 或
            None)
    """
    base_content = _read_upstream_blob(temp_dir, base_sha, old_repo_rel)
    upstream_path = temp_dir / new_repo_rel

    real_name = _find_case_variant_dirent(local_file.parent, local_file.name)
    real_local_path = local_file.parent / real_name if real_name else None
    local_deleted = real_local_path is None and base_content is not None

    merged, conflict = three_way_merge_file(
        base_content=base_content,
        local_path=real_local_path,
        upstream_path=upstream_path,
        local_deleted=local_deleted,
    )

    claude_rel = str(local_file.relative_to(claude_dir))

    if conflict:
        conflicts_dir = _ensure_conflicts_dir(claude_dir)
        conflict_target = conflicts_dir / claude_rel
        conflict_target.parent.mkdir(parents=True, exist_ok=True)
        conflict_target.write_bytes(merged if merged is not None else b"")
        return 0, claude_rel

    if merged is None:
        # 本地已刪除（新舊大小寫皆不存在於磁碟）：無需動作
        return 0, None

    # 舊 dirent 仍以不同大小寫存在（case-sensitive 檔案系統尚未改名，或本地
    # 磁碟落後於本次改名）：先移除舊 dirent 再寫入新路徑，完成實際改名。
    if real_local_path is not None and real_local_path.name != local_file.name:
        _atomic_remove(real_local_path, rollback_log)

    _atomic_write(local_file, merged, rollback_log)
    return 1, None


def should_use_full_overlay(claude_dir: Path, base_reachable: bool) -> bool:
    """判定是否走全量 overlay fallback（H4 向後相容）。

    當無 base SHA 或 base 不可達時，無法做三方合併 → 走舊版全量 overlay 路徑。

    參數:
        claude_dir: .claude 目錄路徑
        base_reachable: base commit 是否在上游 clone 可達

    傳回:
        bool: True 表應走全量 overlay；False 表可走三方合併
    """
    base_sha = read_base_sha(claude_dir)
    if base_sha is None:
        return True
    return not base_reachable


def _files_differ(src: Path, dst: Path) -> bool:
    """比對兩個檔案是否不同。大檔案用 size 快速判斷，小檔案做完整內容比對。"""
    # 拒絕比對符號連結，視為不同以確保安全
    if src.is_symlink() or dst.is_symlink():
        return True
    src_stat = src.stat()
    dst_stat = dst.stat()
    # 大小不同一定不同
    if src_stat.st_size != dst_stat.st_size:
        return True
    # 大檔案：大小相同就視為相同（避免全量比對）
    if src_stat.st_size > _LARGE_FILE_THRESHOLD:
        return False
    # 小檔案：完整內容比對
    return not filecmp.cmp(str(src), str(dst), shallow=False)


OVERRIDE_MARKER = ".skill-sync-override"

# 本次 pull 因帶 override 標記而略過的 skill：{skill 名: 標記相對 .claude 路徑}
_OVERRIDE_SKIPPED: dict[str, str] = {}


def _reset_override_skipped() -> None:
    _OVERRIDE_SKIPPED.clear()


def _is_overridden_skill(claude_dir: Path, rel: Path) -> bool:
    """rel 落在 skills/<name>/ 且該 skill 根層有 .skill-sync-override 時為 True。

    四個框架通道路徑（sync_directory / cleanup_stale_files /
    preview_overlay_changes / apply_upstream_delta）共用本判準，與
    should_exclude_skill 同為 skill 層級略過。命中時記錄略過清單供結尾輸出。
    """
    skill_name = _is_skill_path(rel)
    if skill_name is None:
        return False
    marker = claude_dir / "skills" / skill_name / OVERRIDE_MARKER
    if not marker.exists():
        return False
    _OVERRIDE_SKIPPED[skill_name] = f"skills/{skill_name}/{OVERRIDE_MARKER}"
    return True


def _report_override_skipped() -> None:
    """列出因 override 標記略過的 skill 與逃生指令（結束碼不受影響）。"""
    for name, marker_rel in sorted(_OVERRIDE_SKIPPED.items()):
        print_color(  # i18n-exempt
            f"   [OVERRIDE] 略過 skill: {name}（標記: {marker_rel}）；"
            f"放棄本地覆寫改用上游: skill-sync pull {name} --discard-local",
            "yellow",
        )


def _claude_root_of(dst: Path, prefix: Path) -> Path:
    """由遞迴中的 dst 與其相對前綴還原 .claude 根目錄。"""
    root = dst
    for _ in prefix.parts:
        root = root.parent
    return root


def _should_skip_sync_item(item: Path, rel: Path) -> bool:
    """判斷單一項目是否應在 sync 走訪中跳過（2026-08）。

    四個獨立走訪路徑——sync_directory 的逐項迴圈、cleanup_stale_files._walk、
    preview_overlay_changes 的 _walk / _walk_upstream——過去各自內聯相同的
    「SKIP_DURING_SYNC 名稱早退 + 符號連結排除 + should_exclude 完整判斷」
    三段判斷，其中一處遺漏 should_exclude 即造成預覽與實際執行行為漂移
    （C5/C6，分次修復）。抽成單一判準函式後，四個走訪路徑呼叫同一函式，
    結構上不再可能重演此類單點遺漏。

    參數:
        item: 目前項目的絕對路徑（用於檢查名稱與符號連結）
        rel: 項目相對 claude_dir 的路徑（should_exclude 判斷用）

    傳回:
        bool: True 表應跳過（不遞迴、不處理）

    判準委派 lib/sync_conflict_residue.is_outside_pull_scope，與衝突標記殘留
    掃描共用同一定義（tarrragon/claude#88）。SKIP_DURING_SYNC 中的 LOCAL_ONLY
    名稱已被 should_exclude 的逐段比對涵蓋，故委派後判定結果不變。
    """
    return is_outside_pull_scope(item, rel)


def _make_should_exclude_ignore(src_root: Path, base_prefix: Path):
    """建構 shutil.copytree 用的 ignore callback，逐層套用 should_exclude。

    shutil.copytree 走訪來源樹每一層時會呼叫 ignore(dir_path, names)，
    dir_path 為當前層絕對路徑。本函式在每次呼叫時重建該層相對 .claude 的路徑
    （base_prefix 為 src_root 本身相對 .claude 的路徑），對每個候選名稱組出
    完整相對路徑後交給 should_exclude 判斷——與非捷徑路徑（逐項迴圈）使用
    完全相同的判斷語意與路徑上下文（正確保留 rule 5 root-anchored 判斷所需
    的根層資訊，不會因為只看裸名稱而誤殺巢狀同名目錄，如 skills/*/state/）。

    Args:
        src_root: 本次 copytree 的來源根目錄（絕對路徑）
        base_prefix: src_root 相對 .claude 的路徑

    Returns:
        Callable[[str, list[str]], set[str]]: shutil.copytree 相容的 ignore callback
    """

    def _ignore(dir_path: str, names: list[str]) -> set[str]:
        current_dir = Path(dir_path)
        rel_dir = base_prefix / current_dir.relative_to(src_root)
        ignored: set[str] = set()
        for name in names:
            if name in SKIP_DURING_SYNC:
                ignored.add(name)
                continue
            if should_exclude(rel_dir / name):
                ignored.add(name)
        return ignored

    return _ignore


def sync_directory(
    src: Path,
    dst: Path,
    preserve: set[str] | None = None,
    prefix: Path = Path(),
    project_root: Path | None = None,
    skills_config: dict | None = None,
) -> int:
    """增量同步來源目錄到目標目錄。

    遞迴地同步檔案和目錄，跳過排除清單中的項目和符號連結。
    對於已存在的目錄進行增量同步，對於新目錄則整體複製。
    在 preserve 清單中的檔案不會被覆蓋。

    參數:
        src: 來源目錄路徑
        dst: 目標目錄路徑
        preserve: 需要保留的本地特化檔案相對路徑集合
        prefix: 目前遞迴的相對路徑前綴
        project_root: git repo root，預設 dst.parent（git-delete 復活防護判定基準）
        skills_config: load_sync_skills_config 回傳值（None 不過濾）

    傳回:
        int: 更新或複製的檔案總數

    說明:
        - 跳過 SKIP_DURING_SYNC 清單中的目錄和檔案
        - 跳過所有符號連結
        - 跳過 preserve 清單中的本地特化檔案
        - 跳過本地刻意刪除（git 史最後事件為 D）的復活（M2）
        - 跳過 skills_config 排除的 skill 目錄
        - 保留檔案的修改時間戳（使用 shutil.copy2）
    """
    if preserve is None:
        preserve = set()
    if project_root is None:
        project_root = dst.parent
    count = 0
    for item in src.iterdir():
        rel = prefix / item.name
        dest_item = dst / item.name

        # per-project 落地層（should_exclude 命中，如 project-integration/）
        # 不受上游內容覆蓋——三方合併路徑（apply_upstream_delta）已呼叫
        # should_exclude 跳過，full overlay 路徑須對齊，否則上游若恰好也有
        # 同名目錄/檔案會覆蓋本地落地層內容。與 cleanup_stale_files /
        # preview_overlay_changes 共用 _should_skip_sync_item 判準。
        if _should_skip_sync_item(item, rel):
            continue

        # override 標記的 skill（本地覆寫協定）整個略過
        if _is_overridden_skill(_claude_root_of(dst, prefix), rel):
            continue

        # skills_config 過濾：在目錄層級即跳過排除的 skill
        if skills_config is not None:
            skill_name = _is_skill_path(rel)
            if skill_name is not None and should_exclude_skill(skill_name, skills_config, "pull"):
                continue

        if item.is_dir():
            if dest_item.exists():
                count += sync_directory(item, dest_item, preserve, rel, project_root, skills_config)
            elif _preserve_touches_dir(str(rel).replace("\\", "/"), preserve):
                # 整批複製捷徑會繞過逐檔的 preserve 判定，把本地已刪除的本地特化
                # 帶回來；preserve 清單涉及此目錄時改走逐項迴圈。
                dest_item.mkdir(parents=True)
                count += sync_directory(item, dest_item, preserve, rel, project_root, skills_config)
            else:
                # shutil.copytree 為新目錄樹的整批複製捷徑，
                # shutil.ignore_patterns 只按純名稱比對 SKIP_DURING_SYNC，不會
                # 逐層呼叫 should_exclude——若新目錄樹內巢狀含 project-integration/
                # 等 per-project 落地層，會被整批帶入（繞過上方逐項 should_exclude
                # 早退）。改用 _make_should_exclude_ignore 建構的 ignore callback，
                # 該 callback 在 copytree 走訪每一層時重建正確的相對 .claude 路徑，
                # 與逐項迴圈使用相同的 should_exclude 判斷語意。
                shutil.copytree(
                    item, dest_item, symlinks=False,
                    ignore=_make_should_exclude_ignore(item, rel),
                )
                count += sum(1 for f in dest_item.rglob("*") if f.is_file())
        else:
            rel_str = str(rel).replace("\\", "/")
            # M2：上游有、本地磁碟無、git 史最後事件為刪除 → 不復活  # i18n-exempt
            if not dest_item.exists() and _is_intentionally_deleted(
                f".claude/{rel_str}", project_root
            ):
                print_color(  # i18n-exempt
                    f"   跳過復活本地刻意刪除檔: {rel_str}", "yellow"
                )
                continue
            if _is_preserved(rel_str, preserve):
                if not dest_item.exists():
                    print_color(f"   sync-preserve 列入的檔案不存在（可能已刪除）: {rel_str}", "yellow")  # i18n-exempt
                else:
                    try:
                        if _files_differ(item, dest_item):
                            print_color(f"   sync-preserve 列入的檔案有遠端更新可用: {rel_str}", "yellow")  # i18n-exempt
                        else:
                            print_color(f"   保留 sync-preserve 列入的檔案: {rel_str}", "green")  # i18n-exempt
                    except (FileNotFoundError, OSError):
                        print_color(f"   警告: 無法比對檔案 {rel_str}", "yellow")  # i18n-exempt
                continue
            dest_item.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest_item)
            count += 1
    return count


def restore_executable_bits(claude_dir: Path) -> int:
    """對 claude_dir 下首行為 shebang 的檔案加入 executable bit（非 shebang 不動）。

    背景：上游 tarrragon/claude.git 的 mode 可能損壞（以 100644 追蹤），
    shutil.copy2 雖保留來源 mode，但來源本身就錯。以 shell 直接執行的腳本
    （hook、scripts/、skills/<name>/scripts/ 等）需要 +x，否則 Permission denied。

    本函式作 safety net，獨立於上游 mode 狀態。判準委派 lib/executable_bits：
    首行為 shebang（`#!`）即加 +x（u/g/o 皆加），與 sync-claude-push.py 共用同一
    函式（tarrragon/claude#21）。

    參數:
        claude_dir: .claude 目錄的絕對路徑

    傳回:
        int: 實際變更 mode 的檔案數（已是可執行者不計）
    """
    tracked_644 = _git_tracked_644_paths(claude_dir)
    count = 0
    for path in iter_shebang_files(claude_dir):
        if path.resolve() in tracked_644:
            continue  # git 記為 644 者不改，避免上游只產生權限 diff
        mode = path.stat().st_mode
        if mode | 0o111 != mode:
            path.chmod(mode | 0o111)
            count += 1
    return count


def _git_tracked_644_paths(claude_dir: Path) -> set[Path]:
    """回傳 claude_dir 下 git index 記為 100644 的檔案絕對路徑集合。

    非 git 環境或 git 失敗回空集合（維持原還原行為）。
    """
    root = claude_dir.parent
    result = run_git(["ls-files", "-s", "-z", "--", claude_dir.name], cwd=str(root))
    if result.returncode != 0:
        return set()
    paths: set[Path] = set()
    for entry in result.stdout.split("\0"):
        meta, _, rel = entry.partition("\t")
        if meta.startswith("100644 ") and rel:
            paths.add((root / rel).resolve())
    return paths


def collect_remote_files(src: Path, prefix: Path = Path()) -> set[Path]:
    """遞迴蒐集遠端 repo 中所有檔案的相對路徑。

    跳過排除清單中的項目和符號連結，返回所有檔案的相對路徑集合，
    用於後續的過時檔案清理工作。

    參數:
        src: 來源目錄路徑
        prefix: 相對於起始目錄的路徑前綴，用於遞迴調用

    傳回:
        set[Path]: 所有檔案的相對路徑集合
    """
    files: set[Path] = set()
    for item in src.iterdir():
        if item.name in SKIP_DURING_SYNC:
            continue
        if item.is_symlink():
            continue
        rel = prefix / item.name
        if item.is_dir():
            files.update(collect_remote_files(item, rel))
        else:
            files.add(rel)
    return files


def _is_git_tracked(rel_under_root: str, project_root: Path) -> bool:
    """判斷相對 project_root 的路徑是否受 git 追蹤。

    用 git ls-files --error-unmatch <path>：受追蹤回 returncode 0。
    非 git 環境或路徑未追蹤回 False，呼叫端視為可刪除的 runtime/stale 檔。

    案例級大小寫 fallback（2026-08）：`rel_under_root` 來自呼叫端對「磁碟
    dirent」的走訪結果（見 cleanup_stale_files._walk 的 item.name），而非 git index
    的實際條目名稱。macOS/Windows 等大小寫不敏感檔案系統上，過去的大小寫改名可能
    只更新 index 條目、未真正改寫磁碟 dirent（case-preserving 特性），使兩者長期
    分歧。`git ls-files --error-unmatch` 的 pathspec 比對固定為大小寫敏感，
    即使 core.ignorecase=true 亦不受影響（已實測驗證：core.ignorecase 只影響
    checkout/status 等操作，不影響 --error-unmatch 的 literal pathspec 比對）。
    exact match 失敗時，改列出同目錄下的 git 追蹤條目做大小寫不敏感比對，避免
    此安全網因大小寫查詢失準而誤判為未追蹤，導致已追蹤內容被 unlink（而非移至
    .sync-conflicts/）。

    參數:
        rel_under_root: 相對 git repo root 的路徑（如 .claude/error-patterns/PC-x.md）
        project_root: git repo root 路徑

    傳回:
        bool: 受 git 追蹤為 True
    """
    result = run_git(
        ["ls-files", "--error-unmatch", rel_under_root], cwd=str(project_root)
    )
    if result.returncode == 0:
        return True
    parent = str(PurePosixPath(rel_under_root).parent)
    listing = run_git(["ls-files", "-z", "--", parent], cwd=str(project_root))
    if listing.returncode != 0:
        return False
    target_lower = rel_under_root.lower()
    return any(
        entry.lower() == target_lower for entry in listing.stdout.split("\0") if entry
    )


def _is_intentionally_deleted(rel_under_root: str, project_root: Path) -> bool:
    """判斷相對 project_root 的路徑是否為「本地刻意刪除」。

    full overlay 復活防護（M2）：用本地 git 史（隨 repo clone 而存在，survives
    fresh clone）作刪除 SSOT，判定上游有但本地刻意刪除的孤兒檔不應被復活。

    判定為刻意刪除須同時滿足：
    1. 該檔目前不在本地磁碟（在磁碟者屬 overwrite 非復活，不適用）。
    2. 本地 git 史最後一次涉及該檔的事件為刪除（D），非後續 re-add。

    用 git log -1 --name-status 取最近一次涉及該檔的 commit 的 status：
    最後事件 status 為 D（刪除）→ 刻意刪除。從未在 git 史出現（如上游新檔）
    或最後事件為 A/M（新增/修改，re-add 後磁碟也應 present）→ 非刻意刪除。

    參數:
        rel_under_root: 相對 git repo root 的路徑（如 .claude/orphan.md）
        project_root: git repo root 路徑

    傳回:
        bool: 為本地刻意刪除（磁碟 absent 且最後 git 事件為 D）為 True
    """
    # 條件 1：磁碟存在者不適用復活防護（屬 overwrite）
    if (project_root / rel_under_root).exists():
        return False
    # 條件 2：最後一次涉及該檔的 git 事件 status
    result = run_git(
        ["log", "-1", "--name-status", "--format=", "--", rel_under_root],
        cwd=str(project_root),
    )
    if result.returncode != 0:
        return False
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        # name-status 行形如 "D\t.claude/orphan.md" 或 "R100\told\tnew"
        status = line.split("\t", 1)[0]
        return status.startswith("D")
    # 無任何 commit 涉及此檔（從未在 git 史出現）→ 非刻意刪除
    return False


def cleanup_stale_files(
    claude_dir: Path,
    remote_files: set[Path],
    preserve: set[str] | None = None,
    project_root: Path | None = None,
) -> tuple[list[str], list[str]]:
    """移除本地有但遠端 repo 中不存在的過時檔案（git 追蹤感知）。

    git 追蹤感知：受 git 追蹤的本地獨有檔（= 本地累積、上游 repo 無）
    不靜默刪除，改移至 .sync-conflicts/ 並計入 preserved_as_conflict；僅非追蹤檔
    （runtime / 真 stale）維持原 unlink。preserve 清單中的檔案不刪也不移。

    背景：full overlay fallback 下本函式曾誤刪上游 repo 不存在但本地累積的防護檔
    （未列於 sync-preserve.yaml）。git 追蹤狀態是「本地有意保留內容」的可靠訊號，
    比手動維護的 preserve 清單更不易遺漏。

    參數:
        claude_dir: .claude 目錄路徑
        remote_files: 遠端 repo 檔案相對路徑集合
        preserve: 本地特化檔案相對路徑集合（不動）
        project_root: git repo root，預設 claude_dir.parent（git ls-files 判定基準）

    傳回:
        tuple[list[str], list[str]]:
          (removed, preserved_as_conflict)
          removed = 真正刪除（非 git 追蹤）的相對路徑清單
          preserved_as_conflict = git 追蹤而移至 .sync-conflicts 的相對路徑清單
    """
    if preserve is None:
        preserve = set()
    if project_root is None:
        project_root = claude_dir.parent
    removed: list[str] = []
    preserved_as_conflict: list[str] = []
    conflicts_dir: Path | None = None

    def _walk(directory: Path, prefix: Path = Path()) -> None:
        """遞迴走訪目錄，處理不存在於遠端 repo 中的過時檔案。

        跳過排除清單中的項目、符號連結和 preserve 清單中的檔案。
        受 git 追蹤的本地獨有檔移至 .sync-conflicts/（不刪）；其餘 unlink。
        對於空目錄在清理後自動刪除。
        """
        nonlocal conflicts_dir
        if not directory.exists():
            return
        for item in sorted(directory.iterdir()):
            rel = prefix / item.name
            # per-project 落地層（should_exclude 命中，如 project-integration/）
            # 在三方合併路徑本就跳過（apply_upstream_delta 已呼叫
            # should_exclude），full overlay 路徑須對齊——完全跳過整個項目
            # （不遞迴、不判定 stale），而非移到 .sync-conflicts/ 或刪除。移到
            # conflicts 仍會使該目錄離開原路徑，破壞 hook/skill 對其的引用。
            # 與 sync_directory / preview_overlay_changes 共用
            # _should_skip_sync_item 判準。
            if _should_skip_sync_item(item, rel):
                continue
            if _is_overridden_skill(claude_dir, rel):
                continue
            if item.is_dir():
                _walk(item, rel)
                # Remove empty directories after cleaning files
                if item.exists() and not any(item.iterdir()):
                    item.rmdir()
                    removed.append(f"{rel}{EMPTY_DIR_SUFFIX}")
            elif rel not in remote_files:
                rel_str = str(rel).replace("\\", "/")
                if _is_preserved(rel_str, preserve):
                    print_color(f"   保留 sync-preserve 列入的檔案: {rel_str}", "green")
                    continue
                if _is_git_tracked(f".claude/{rel_str}", project_root):
                    # 本地累積內容：移至 .sync-conflicts，不靜默刪除
                    if conflicts_dir is None:
                        conflicts_dir = _ensure_conflicts_dir(claude_dir)
                    dest = conflicts_dir / rel_str.replace("/", "__")
                    shutil.move(str(item), str(dest))
                    preserved_as_conflict.append(rel_str)
                    print_color(
                        f"   本地獨有 git 追蹤檔不刪，移至 {SYNC_CONFLICTS_DIR}/: {rel_str}",
                        "yellow",
                    )
                else:
                    item.unlink()
                    removed.append(str(rel))

    _walk(claude_dir)
    return removed, preserved_as_conflict


def reconcile_declared_deletions(
    declared_count: int,
    actual_removed: list[str],
) -> tuple[bool, list[str]]:
    """對帳「宣稱刪除數」與「實際刪除清單」，不符時於 stdout 列出超出宣稱的檔。

    PC-APP-002 防護 (b)：c014eccf 的孤兒清理 commit 訊息宣稱「清 16 孤兒」，
    實際 diff-filter=D 刪 30，超出宣稱的 14 個含 preserve 標記的專案特化檔被靜默
    誤刪。宣稱數遮蔽實際刪除數是三因素之一——審查者核對訊息即放行，無從察覺超刪。

    本函式在孤兒清理結束後比對宣稱與實際刪除數：
      - 數量相符 → 對帳通過，回 (True, [])。
      - 實際 > 宣稱 → 取實際清單超過宣稱數的尾段為「超出清單」，stdout 完整逐一列出
        （不可只給數字），回 (False, 超出清單）。
      - 實際 < 宣稱 → 仍視為不符（宣稱與現實脫節），但無超出檔可列，回 (False, [])。

    僅報告不阻擋（鏡像 warn_conflict_residue / warn_upstream_deleted_residue 模式）：
    對帳的價值在於讓「宣稱與實際的落差」對人可見，由人判斷誤刪，腳本不自動回滾。

    參數:
        declared_count: 本次孤兒清理「宣稱」要刪除的檔數（如 dry-run 預覽預測值）。
        actual_removed: cleanup_stale_files 回傳的實際刪除相對路徑清單。

    傳回:
        tuple[bool, list[str]]:
          (matched, excess)
          matched = 宣稱數與實際刪除數是否相符
          excess = 超出宣稱的檔清單（actual_removed 超過 declared_count 的尾段）；
                   實際 <= 宣稱時為空清單
    """
    actual_removed_files = [r for r in actual_removed if not r.endswith(EMPTY_DIR_SUFFIX)]
    empty_dir_count = len(actual_removed) - len(actual_removed_files)
    if empty_dir_count:
        print_color(f"   另移除 {empty_dir_count} 個變空的目錄（不計入對帳）", "green")
    actual_removed = actual_removed_files
    actual_count = len(actual_removed)
    if actual_count == declared_count:
        return True, []

    excess = actual_removed[declared_count:] if actual_count > declared_count else []
    print_color(
        f"   [刪除對帳] 宣稱刪除 {declared_count} 個，實際刪除 {actual_count} 個，數量不符",
        "red",
    )
    if excess:
        print_color(
            f"   超出宣稱的 {len(excess)} 個檔（請確認是否誤刪專案特化內容，"
            f"可從刪除 commit 父版復原）:",
            "red",
        )
        for rel in excess:
            print_color(f"     ! {rel}")
    else:
        print_color(
            "   實際刪除少於宣稱數（無超出檔可列）；請確認宣稱來源是否高估", "yellow"
        )
    return False, excess


def preview_overlay_changes(
    temp_dir: Path,
    claude_dir: Path,
    remote_files: set[Path],
    preserve: set[str] | None = None,
    project_root: Path | None = None,
) -> tuple[list[str], list[tuple[str, bool]], list[str]]:
    """full overlay 前的 dry-run 預覽。

    在實際 sync_directory + cleanup_stale_files 前，收集本次 overlay 的影響清單，
    讓使用者在覆蓋/刪除/跳過復活發生前看見受影響的檔案。

    參數:
        temp_dir: 上游 repo clone 路徑
        claude_dir: .claude 目錄路徑
        remote_files: 遠端 repo 檔案相對路徑集合
        preserve: 本地特化檔案相對路徑集合（不計入預覽）
        project_root: git repo root，預設 claude_dir.parent

    傳回:
        tuple[list[str], list[tuple[str, bool]], list[str]]:
          (will_overwrite, will_delete, will_skip_resurrection)
          will_overwrite = 本地存在且與遠端內容不同的相對路徑（會被覆蓋）
          will_delete = [(rel, is_tracked)] 本地有遠端無的檔；is_tracked True 者
                        將轉存 .sync-conflicts（非真刪），False 者真刪
          will_skip_resurrection = 上游有、本地磁碟無、git 史最後事件為刪除的相對
                        路徑（M2 跳過復活，消除復活靜默）
    """
    if preserve is None:
        preserve = set()
    if project_root is None:
        project_root = claude_dir.parent
    will_overwrite: list[str] = []
    will_delete: list[tuple[str, bool]] = []
    will_skip_resurrection: list[str] = []

    # SKIP_DURING_SYNC 只做 O(1) 名稱早退，覆蓋不到 should_exclude 額外判斷的
    # 憑證副檔名 / 名稱前綴 / root-anchored 目錄（logs、state、worktrees
    # 等）——sync_directory 等實際執行路徑皆已呼叫 should_exclude，預覽路徑須
    # 對齊，否則會把這些本不會被刪除的項目誤列入 will_delete（C5/C6）。與
    # sync_directory / cleanup_stale_files 共用 _should_skip_sync_item 判準，
    # 結構上消除預覽與實際執行漂移的可能。
    def _walk(directory: Path, prefix: Path = Path()) -> None:
        if not directory.exists():
            return
        for item in sorted(directory.iterdir()):
            rel = prefix / item.name
            if _should_skip_sync_item(item, rel):
                continue
            if _is_overridden_skill(claude_dir, rel):
                continue
            if item.is_dir():
                _walk(item, rel)
                continue
            rel_str = str(rel).replace("\\", "/")
            if _is_preserved(rel_str, preserve):
                continue
            if rel not in remote_files:
                will_delete.append(
                    (rel_str, _is_git_tracked(f".claude/{rel_str}", project_root))
                )
            else:
                upstream_item = temp_dir / rel
                if upstream_item.exists() and _files_differ(upstream_item, item):
                    will_overwrite.append(rel_str)

    def _walk_upstream(directory: Path, prefix: Path = Path()) -> None:
        """走訪上游目錄，找出本地磁碟無但屬刻意刪除的復活候選。"""  # i18n-exempt
        if not directory.exists():
            return
        for item in sorted(directory.iterdir()):
            rel = prefix / item.name
            if _should_skip_sync_item(item, rel):
                continue
            if _is_overridden_skill(claude_dir, rel):
                continue
            if item.is_dir():
                _walk_upstream(item, rel)
                continue
            rel_str = str(rel).replace("\\", "/")
            if _is_preserved(rel_str, preserve):
                continue
            local_item = claude_dir / rel
            if not local_item.exists() and _is_intentionally_deleted(
                f".claude/{rel_str}", project_root
            ):
                will_skip_resurrection.append(rel_str)

    _walk(claude_dir)
    _walk_upstream(temp_dir)
    return will_overwrite, will_delete, will_skip_resurrection


def _ensure_conflicts_dir(claude_dir: Path) -> Path:
    """建立 .sync-conflicts/ 目錄與 .gitignore（M3：local-only，不推送）。

    .gitignore 內容 `*`：整個衝突目錄不納入版控也不被 sync 推送
    （目錄名 .sync-conflicts 屬 manifest LOCAL_ONLY_PATTERNS，已由 SKIP_DURING_SYNC /
    should_exclude 排除；.gitignore 為第二道保險，避免衝突暫存誤入版控）。

    傳回:
        Path: .sync-conflicts/ 目錄路徑
    """
    conflicts_dir = claude_dir / SYNC_CONFLICTS_DIR
    conflicts_dir.mkdir(parents=True, exist_ok=True)
    gitignore = conflicts_dir / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text("*\n", encoding="utf-8")
    return conflicts_dir


# detect_conflict_residue（.sync-conflicts/ 既有殘留列舉）在
# lib/sync_conflict_residue.py，本檔於頂部匯入；SessionStart 衝突殘留 hook 共用。


def warn_conflict_residue(claude_dir: Path) -> list[str]:
    """pull 開始時警告列出 .sync-conflicts/ 既有殘留（stdout 可見，不阻擋）。

    殘留代表前次 pull 衝突未走完「pull 後檢查清單」（commands/sync-pull.md），
    僅警告不中止：殘留不影響本次 pull 正確性，但需人工處理避免持續累積。

    傳回:
        list[str]: 殘留檔清單（同 detect_conflict_residue）
    """
    residue = detect_conflict_residue(claude_dir)
    if residue:
        print_color(
            f"警告: {SYNC_CONFLICTS_DIR}/ 有 {len(residue)} 個前次 pull 衝突殘留未處理:",
            "yellow",
        )
        for rel in residue:
            print_color(f"   ! {rel}")
        print_color(
            "   請依 .claude/commands/sync-pull.md「pull 後檢查清單」處理後清空",
            "yellow",
        )
    return residue


# pull 收尾的衝突標記殘留掃描（scan_conflict_marker_residue）在
# lib/sync_conflict_residue.py，本檔於頂部匯入；SessionStart hook 重用同一判準
# （tarrragon/claude#88：只掃 pull 同步範圍，非同步範圍檔案含標記字樣不計入）。


def detect_upstream_renames(temp_dir: Path, base_sha: str) -> dict[str, tuple[str, int]]:
    """base..HEAD 之間上游的改名配對，只供回報使用：{舊路徑: (新路徑, 相似度%)}。

    compute_upstream_delta 刻意以 --no-renames 套用（rename 退化為 D + A），
    此處另以 -M 取配對，讓「上游已刪除但本地已修改而保留」的提示能標明改名後繼，
    不影響任何套用行為。路徑為相對 .claude/。git 失敗時回空 dict 並寫 stderr。
    """
    try:
        result = run_git(
            ["diff", "-M", "--name-status", "--diff-filter=R", "-z", base_sha, "HEAD"],
            cwd=str(temp_dir),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(f"[sync-pull] 改名偵測失敗，提示不含改名後繼: {exc}\n")
        return {}
    if result.returncode != 0:
        sys.stderr.write(
            f"[sync-pull] 改名偵測失敗，提示不含改名後繼: {result.stderr.strip()}\n"
        )
        return {}
    # -z 格式："R<相似度>\0<舊路徑>\0<新路徑>\0"
    fields = result.stdout.split("\0")
    renames: dict[str, tuple[str, int]] = {}
    for i in range(0, len(fields) - 2, 3):
        status, old, new = fields[i], fields[i + 1], fields[i + 2]
        if not status.startswith("R"):
            continue
        old_rel, new_rel = _rel_under_claude(old), _rel_under_claude(new)
        if old_rel is None or new_rel is None:
            continue
        similarity = int(status[1:]) if status[1:].isdigit() else 0
        renames[old_rel] = (new_rel, similarity)
    return renames


def _settings_registered_scripts(claude_dir: Path) -> set[str] | None:
    """settings.json 目前註冊的腳本路徑；讀不到或不是合法 JSON 時回 None。"""
    try:
        data = json.loads((claude_dir / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _collect_registered_hook_script_paths(data) if isinstance(data, dict) else None


def warn_upstream_deleted_residue(
    residue: list[str],
    renames: dict[str, tuple[str, int]] | None = None,
    registered_scripts: set[str] | None = None,
) -> None:
    """pull 結尾通報「上游已刪除但本地分歧而保留」之檔（缺口 1）。

    背景：上游 delta 標記某框架檔為刪除，但本地已修改過該檔，three_way_merge_file
    保留本地（conflict=False），不進 .sync-conflicts/，pull 原本完全無通報——客製過
    框架檔後被上游刪除的孤兒於是靜默殘留。此處於 pull 結尾把這些案例列出（stdout
    可見），鏡像 warn_conflict_residue 模式。

    措辭刻意非阻擋（Premortem R1）：保留的檔可能是應清理的孤兒，也可能是
    刻意客製，腳本無法自動判別，故僅提醒不自動刪、不阻擋、不視為失敗。

    改名前身（tarrragon/claude#68）：上游其實是改名移位時，單列路徑讀起來像本地
    客製。有改名配對的檔逐行標明新路徑與相似度，舊路徑仍在 settings.json 註冊時
    一併標明（新舊兩支會同時執行）。

    參數:
        residue: apply_upstream_delta 回傳的上游已刪保留檔清單（相對 .claude/）
        renames: detect_upstream_renames 的配對；None 表示未偵測
        registered_scripts: settings.json 已註冊的腳本路徑；None 表示未知
    """
    if not residue:
        return
    renames = renames or {}
    print_color(
        f"提醒: {len(residue)} 個檔案上游已刪除，但本地版本已修改而保留:",
        "yellow",
    )
    for rel in sorted(residue):
        line = f"   ! {rel}"
        if rel in renames:
            new_rel, similarity = renames[rel]
            line += f"（上游已改名為 {new_rel}，相似度 {similarity}%）"
            if registered_scripts and rel in registered_scripts:
                line += "；settings.json 仍註冊舊路徑，新舊兩支會同時執行"
        print_color(line)
    print_color(
        "   若為應清理的孤兒請手動移除；若為刻意客製可忽略此提醒。",
        "yellow",
    )
    if any(rel in renames for rel in residue):
        print_color(
            "   標明改名者是上游改名的前身：把本地修改移到新路徑後刪除舊檔；"
            "settings.json 仍註冊舊路徑時，同時刪除該筆註冊。",
            "yellow",
        )


def _rel_under_claude(repo_rel_path: str) -> str | None:
    """將上游 repo root 相對路徑轉為 .claude/ 內相對路徑。

    上游獨立 repo 的 root 直接對應本地 .claude/（如 repo 的 "rules/x.md" →
    本地 ".claude/rules/x.md"）。repo root 的 REMOTE_ONLY 項（project-templates、
    .git）不屬 .claude/ 同步範疇，由 _update_project_templates 另行處理，回 None 跳過。
    """
    top_segment = repo_rel_path.split("/", 1)[0]
    if top_segment in REMOTE_ONLY:
        return None
    return repo_rel_path


# ============================================================================
# PC 編號撞號偵測與自動重編號（瑕疵 D / D3 import-time）
#
# 背景：上游框架 repo 與本專案各自獨立累積 error-pattern PC 編號。pull 把上游
# PC 檔帶入時，同一 PC 號可能已被本地不同 pattern 佔用（如上游 PC-165 auq-dispatch
# vs 本地 PC-165 false-positive-fix-chain）。本 session 手動以 PC-171 重編號處置，
# 此處將該流程自動化為 import-time 強制層。
# ============================================================================

import re as _re  # noqa: E402

# 刻意只認 flat 凍結核心格式（PC-NNN），不拓寬至前綴格式（決策）。
# 本子系統是 flat 整數撞號解析（int(group(1)) + numbers: dict[int,set[str]] +
# _next_available_pc_number 整數遞增）。Model 1 前綴格式（PC-V1-001）天生不參與
# flat 撞號——各專案在自己前綴空間累加，零協調防碰撞。現值 regex 對前綴檔匹配失敗
# 回 None（'V' 非 \d），正是正確排除行為；拓寬反而會把前綴檔誤拉進整數撞號路徑
# （int("V1-") → ValueError / group 錯位）。識別任意 ID 字串的用途請改用
# lib/pattern_id.py 的 PATTERN_ID_RE（error_pattern_attribution 已採用）。
_PC_FILENAME_RE = _re.compile(r"^PC-(\d+)-(.+)\.md$")
# 溯源註記內辨識上游號（與重編號寫入的註記字面對稱）
_PROVENANCE_UPSTREAM_RE = _re.compile(r"編號溯源.*?編號為\s*PC-(\d+)", _re.DOTALL)

# 凍結重號登記（PC 列）：同一 flat 號對應兩個教訓、跨專案一致的 legacy 碰撞，
# 一律不重編。正本為 methodologies/error-pattern-numbering-methodology.md
# 〈已知 legacy intra-dir 重號（凍結保留，不重編）〉表格；IMP 等其他前綴列不在
# 本子系統範圍。以常數表達而非執行期解析 markdown，一致性由
# tests/test_sync_claude_pull_pc_collision.py 的常數比對測試把關。
FROZEN_PC_DUPLICATES: dict[int, frozenset[str]] = {
    10: frozenset({
        "pm-skipped-checkpoint-after-ticket-complete",
        "task-tracking-in-memory",
    }),
    19: frozenset({
        "design-decision-memory-only",
        "worktree-merge-state-loss",
    }),
    20: frozenset({
        "fix-at-consumer-instead-of-producer",
        "plan-execution-dispatch-mismatch",
    }),
    30: frozenset({
        "agent-slash-command-unreachable",
        "phase4-unused-code-incomplete-grep",
    }),
    105: frozenset({
        "feature-implemented-without-doc-integration",
        "pm-cli-syntax-autopilot",
    }),
}


def parse_pc_filename(repo_rel: str) -> tuple[int, str] | None:
    """解析 error-patterns 下 PC 檔的 (編號, slug)。

    僅匹配 error-patterns/ 範圍內、檔名形如 PC-<NNN>-<slug>.md 者。
    非 PC（README、IMP/TEST/ARCH 等其他前綴）回 None。
    """
    parts = repo_rel.split("/")
    if len(parts) < 2 or parts[0] != "error-patterns":
        return None
    m = _PC_FILENAME_RE.match(parts[-1])
    if not m:
        return None
    return int(m.group(1)), m.group(2)


def build_local_pc_index(claude_dir: Path) -> dict:
    """掃描本地 error-patterns/ 建立 PC 索引。

    回傳:
        {
          "numbers": {編號: {slug, ...}, ...},    # 本地已佔用的 PC 號 → slug 集合
          "provenance": {(上游號, slug): 本地號},  # 已重編過的溯源映射（去重用）
        }

    numbers 一號收多個 slug：凍結重號組（FROZEN_PC_DUPLICATES）同號兩檔並存，
    只記一個 slug 會把另一檔誤判為撞號。

    provenance 由本地檔內的「編號溯源」註記解析：若某本地 PC 檔記載「上游編號為
    PC-X」，即建立 (X, 該檔 slug) → 該檔本地號 的映射，供 dedup 辨識上游帶回的
    同一 pattern。
    """
    numbers: dict[int, set[str]] = {}
    provenance: dict[tuple[int, str], int] = {}
    ep_root = claude_dir / "error-patterns"
    if not ep_root.is_dir():
        return {"numbers": numbers, "provenance": provenance}

    for path in ep_root.rglob("PC-*.md"):
        m = _PC_FILENAME_RE.match(path.name)
        if not m:
            continue
        local_num = int(m.group(1))
        slug = m.group(2)
        numbers.setdefault(local_num, set()).add(slug)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            # 號與 slug 已入索引；只是無法解析溯源註記，dedup 可能失效，須可見
            sys.stderr.write(
                f"[WARNING] PC 索引讀取 {path} 失敗，略過溯源註記解析：{exc}\n"
            )
            continue
        prov = _PROVENANCE_UPSTREAM_RE.search(text)
        if prov:
            upstream_num = int(prov.group(1))
            provenance[(upstream_num, slug)] = local_num
    return {"numbers": numbers, "provenance": provenance}


def _next_available_pc_number(numbers: dict[int, set[str]], start: int) -> int:
    """從 start 起找第一個未被本地佔用的 PC 號。"""
    candidate = max(numbers, default=start - 1) + 1
    candidate = max(candidate, start + 1)
    while candidate in numbers:
        candidate += 1
    return candidate


def _build_provenance_note(upstream_num: int, local_num: int) -> str:
    """產生與本 session 手動格式對稱的溯源註記行。"""
    return (
        f"> **編號溯源**：本 pattern 在上游框架 repo（tarrragon/claude.git）"
        f"編號為 PC-{upstream_num}。因本專案 PC-{upstream_num} 已被既有 pattern 佔用，"
        f"於本專案重新編號為 PC-{local_num}。下次 sync-pull 仍會帶回上游 "
        f"PC-{upstream_num}，屆時應辨識為同一 pattern 並去重。\n"
    )


def resolve_pc_collision(
    repo_rel: str,
    upstream_content: bytes,
    local_index: dict,
) -> tuple[str, bytes, str]:
    """偵測上游 PC 檔是否與本地撞號並決定處置。

    回傳 (new_repo_rel, new_content, action)，action 枚舉：
      - "none"        無衝突（號未佔用、該號 slug 集合已含此 slug、或屬凍結重號組），
                      原樣交三方合併
      - "dedup_skip"  上游帶回的是先前已重編過的同一 pattern，跳過不匯入
      - "renumber"    撞號（同號且 slug 不在本地集合、亦非凍結組成員），重編為本地
                      可用號 + 注入溯源註記

    僅處理 error-patterns 下 PC 檔；其餘一律回 "none"。
    """
    parsed = parse_pc_filename(repo_rel)
    if parsed is None:
        return repo_rel, upstream_content, "none"

    upstream_num, slug = parsed
    numbers: dict[int, set[str]] = local_index.get("numbers", {})
    provenance: dict[tuple[int, str], int] = local_index.get("provenance", {})

    # dedup：上游號 + slug 已在本地以重編號收錄 → 同一 pattern，跳過
    if (upstream_num, slug) in provenance:
        return repo_rel, upstream_content, "dedup_skip"

    # 凍結重號組成員：即使本地缺其中一檔也不重編（登記表豁免）
    if slug in FROZEN_PC_DUPLICATES.get(upstream_num, frozenset()):
        return repo_rel, upstream_content, "none"

    existing_slugs = numbers.get(upstream_num)
    # 無人佔用該號 → 無衝突
    if not existing_slugs:
        return repo_rel, upstream_content, "none"
    # 該號的 slug 集合已含此 slug → 本就是同一檔，正常三方合併
    if slug in existing_slugs:
        return repo_rel, upstream_content, "none"

    # 撞號（同號且 slug 不在集合內）：重編號
    new_num = _next_available_pc_number(numbers, upstream_num)
    prefix = repo_rel.rsplit("/", 1)[0]
    new_repo_rel = f"{prefix}/PC-{new_num}-{slug}.md"
    new_content = _renumber_pc_content(
        upstream_content, upstream_num, new_num
    )
    return new_repo_rel, new_content, "renumber"


def _renumber_pc_content(content: bytes, upstream_num: int, local_num: int) -> bytes:
    """更新 PC 檔內容：frontmatter id 改為新號 + 插入溯源註記。

    溯源註記插在 frontmatter 結束（第二個 `---`）後第一個空行處；若無 frontmatter
    則插在檔首。frontmatter / H1 內的 PC-<upstream> 字面不全域替換，避免破壞其他
    對該編號的合法引用。
    """
    text = content.decode("utf-8")
    note = _build_provenance_note(upstream_num, local_num)

    lines = text.split("\n")
    # 更新 frontmatter id 欄位
    in_fm = False
    fm_end_idx: int | None = None
    for i, line in enumerate(lines):
        if i == 0 and line.strip() == "---":
            in_fm = True
            continue
        if in_fm and line.strip() == "---":
            fm_end_idx = i
            break
        if in_fm and line.startswith("id:"):
            lines[i] = _re.sub(
                rf"PC-{upstream_num}\b", f"PC-{local_num}", line
            )

    if fm_end_idx is not None:
        insert_at = fm_end_idx + 1
        # 跳過 frontmatter 後緊接的空行
        while insert_at < len(lines) and lines[insert_at].strip() == "":
            insert_at += 1
        lines.insert(insert_at, "")
        lines.insert(insert_at + 1, note.rstrip("\n"))
        lines.insert(insert_at + 2, "")
    else:
        lines.insert(0, note.rstrip("\n"))
        lines.insert(1, "")

    return "\n".join(lines).encode("utf-8")


def _apply_renumbered_pc(
    claude_dir: Path,
    new_repo_rel: str,
    new_content: bytes,
    local_pc_index: dict,
    rollback_log: list,
) -> int:
    """原子寫入重編號後的 PC 檔，並更新索引避免後續同號再撞。

    重編後的新號視為已佔用，且其溯源映射納入 provenance，使同批 delta 內後續
    若再帶回同 pattern 也能被 dedup。回傳寫入檔數（恆為 1）。
    """
    parsed = parse_pc_filename(new_repo_rel)
    local_file = claude_dir / new_repo_rel
    _atomic_write(local_file, new_content, rollback_log)
    if parsed is not None:
        new_num, slug = parsed
        local_pc_index.setdefault("numbers", {}).setdefault(new_num, set()).add(slug)
        prov = _PROVENANCE_UPSTREAM_RE.search(new_content.decode("utf-8"))
        if prov:
            upstream_num = int(prov.group(1))
            local_pc_index.setdefault("provenance", {})[(upstream_num, slug)] = new_num
    return 1


_CHANGELOG_VERSION_RE = re.compile(
    r"^(\*\*Version\*\*:[ \t]*v?)(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)", re.MULTILINE
)


def _rewrite_version_address(
    path: Path, location: str, found: str, authority: str
) -> bytes | None:
    """回傳改寫後內容；該住址無法以單點取代對齊時回 None。"""
    text = path.read_text(encoding="utf-8")
    old = re.escape(found)
    if location == LOC_CHANGELOG:
        new, n = _CHANGELOG_VERSION_RE.subn(
            lambda m: m.group(1) + authority, text, count=1
        )
    elif location == LOC_PYPROJECT:
        new, n = re.subn(
            rf'^(version\s*=\s*["\']){old}(["\'])', rf"\g<1>{authority}\g<2>",
            text, count=1, flags=re.MULTILINE,
        )
    elif location == LOC_PLUGIN:
        new, n = re.subn(
            rf'("version"\s*:\s*"){old}(")', rf"\g<1>{authority}\g<2>", text, count=1
        )
    elif location.startswith(LOC_DUNDER):
        new, n = re.subn(
            rf'^(__version__\s*=\s*["\']){old}(["\'])', rf"\g<1>{authority}\g<2>",
            text, count=1, flags=re.MULTILINE,
        )
    else:
        return None
    return new.encode("utf-8") if n else None


def _address_path(skill_dir: Path, location: str) -> Path | None:
    if location == LOC_CHANGELOG:
        return skill_dir / "CHANGELOG.md"
    if location == LOC_PYPROJECT:
        return skill_dir / "pyproject.toml"
    if location == LOC_PLUGIN:
        return skill_dir / ".claude-plugin" / "plugin.json"
    if location.startswith(LOC_DUNDER) and "（" in location:
        return skill_dir / location.split("（", 1)[1].rstrip("）")
    return None


def _align_skill_version_addresses(
    claude_dir: Path, skills: set[str], rollback_log: list[tuple[Path, Path | None]]
) -> list[str]:
    """以合併後 SKILL.md 的 metadata.version 為準，對齊 skills 的衍生版號住址。

    偵測複用 check_skill_versions。能單點取代者改寫（經 _atomic_write，可回滾）；
    不能機械對齊（SKILL.md 正文版號行、讀不出版號、缺權威欄位）者回傳待處理清單，
    由呼叫端列為衝突交用戶。
    """
    if not skills:
        return []
    skills_dir = claude_dir / "skills"
    check = check_skill_versions(skills_dir)
    unresolved: list[str] = []
    for skill in sorted(check.missing_authority):
        if skill in skills:
            unresolved.append(f"skills/{skill}（缺 metadata.version）")
    for s in check.skipped:
        if s.skill in skills:
            unresolved.append(f"skills/{s.skill}（{s.location}：{s.reason}）")
    for m in check.mismatches:
        if m.skill not in skills:
            continue
        path = _address_path(skills_dir / m.skill, m.location)
        new = (
            _rewrite_version_address(path, m.location, m.found, m.expected)
            if path is not None and m.expected is not None else None
        )
        if new is None:
            unresolved.append(f"skills/{m.skill}（{m.location} = {m.found}，應為 {m.expected}）")
            continue
        _atomic_write(path, new, rollback_log)
    return unresolved


def apply_upstream_delta(
    project_root: Path,
    temp_dir: Path,
    base_sha: str,
    preserve: set[str] | None = None,
    skills_config: dict | None = None,
    pending_base_sha: str | None = None,
) -> tuple[int, list[str], list[str]]:
    """以三方合併方式套用上游 delta，原子置換只搬 delta 涉及的檔案（H2）。

    pending_base_sha：衝突輪未解除的待確認 base。base 無此檔、pending base 有此檔
    且本地已存在時，以 pending blob 作合併基準（該檔是前一輪帶入，本地增補不是
    add/add 衝突）；不改變 base 不推進的語意。

    流程：
      1. compute_upstream_delta 取 .claude/ 範圍的 A/M/D 變更
      2. 過濾 should_exclude（LOCAL_ONLY / 憑證）與 preserve 清單（M4）
      3. 逐檔三方合併（base=上游 base 版本 / local=本地 / upstream=上游 HEAD 版本）
      4. 衝突檔寫入 .sync-conflicts/ 供對照（M3），並將合併結果（含 git 衝突
         標記）寫回工作區本檔，使 upstream 非重疊 hunk 不隨衝突一併靜默丟棄
      5. 原子套用：先寫 staging 檔再 os.replace 置換（rename 級，跨 fs fallback copy）
      6. 任一步失敗自動回滾已置換的檔案

    參數:
        project_root: 專案根目錄
        temp_dir: 上游 repo clone 路徑
        base_sha: 上游 base commit SHA
        preserve: sync-preserve.yaml 的 preserve 清單（相對 .claude/）

    傳回:
        tuple[int, list[str], list[str]]: (套用成功檔數, 衝突檔清單,
            上游已刪除但本地分歧而保留之檔清單)

    上游刪除但本地分歧保留（缺口 1）：
        上游 delta 標記某檔為 D（刪除），但本地已修改過該檔（local != base），
        three_way_merge_file 回 (local_content, False)——保留本地、不視為衝突、
        不進 .sync-conflicts/。此路徑使「客製過框架檔後被上游刪除」的孤兒靜默殘留，
        pull 無任何通報。此處收集這些案例於第三個回傳值，由呼叫端 pull 結尾通報，
        鏡像 .sync-conflicts 殘留警告模式（非阻擋、非自動刪，僅提醒人工判斷）。
    """
    if preserve is None:
        preserve = set()
    claude_dir = project_root / ".claude"
    # 上游獨立 repo 的 root 直接對應本地 .claude/（repo 無 .claude/ 前綴）
    delta = compute_upstream_delta(temp_dir, base_sha)
    # 純大小寫改名配對（{新路徑: 舊路徑}）：D+A 兩筆 delta 還原為單一 rename
    # 操作處理，避免舊路徑半邊在大小寫不敏感檔案系統上誤刪新路徑半邊的實體檔。
    case_renames = _detect_case_only_renames(delta)
    case_rename_old_paths = set(case_renames.values())

    applied = 0
    conflicts: list[str] = []
    # 上游已刪除但本地分歧而保留（缺口 1）：靜默殘留候選清單
    upstream_deleted_residue: list[str] = []
    # 上游 M 但本地缺檔且無法判定刪除/從未取得者，結尾以 stderr 警示
    unknown_missing: list[str] = []
    # preserve 命中且上游有 delta 而未套用的檔：(相對路徑, 改動類型)
    preserve_skipped: list[tuple[str, str]] = []
    # 回滾記錄：(目標路徑, 備份路徑 or None 表原本不存在)
    rollback_log: list[tuple[Path, Path | None]] = []
    # SKILL.md 版號衝突被自動解決的 skill 目錄名（收尾對齊衍生住址用）
    version_resolved_skills: set[str] = set()
    # PC 撞號偵測索引（瑕疵 D）：合併前一次性掃描本地 error-patterns。
    local_pc_index = build_local_pc_index(claude_dir)

    try:
        for repo_rel, status in sorted(delta.items()):
            if repo_rel in case_rename_old_paths:
                # 純大小寫改名的舊路徑半邊，改由新路徑半邊統一處理（見下方
                # case_renames 分支），此處單獨略過避免路徑別名誤刪。
                continue

            # 瑕疵 D：error-patterns PC 檔在套用前先偵測撞號 / dedup / 重編號。
            # 僅對 A/M（上游新增或修改）的 PC 檔生效；D（上游刪除）不改名。
            if status in ("A", "M"):
                pc_upstream_path = temp_dir / repo_rel
                pc_content = (
                    pc_upstream_path.read_bytes()
                    if pc_upstream_path.exists() else None
                )
                if pc_content is not None:
                    new_rel, new_content, pc_action = resolve_pc_collision(
                        repo_rel, pc_content, local_pc_index
                    )
                    if pc_action == "dedup_skip":
                        print_color(
                            f"   PC 去重（上游帶回先前已重編 pattern）: {repo_rel}",
                            "green",
                        )
                        continue
                    if pc_action == "renumber":
                        applied += _apply_renumbered_pc(
                            claude_dir, new_rel, new_content,
                            local_pc_index, rollback_log,
                        )
                        print_color(
                            f"   PC 撞號自動重編: {repo_rel} → {new_rel}",
                            "yellow",
                        )
                        continue

            claude_rel = _rel_under_claude(repo_rel)
            if claude_rel is None:
                continue  # 非 .claude/ 檔，跳過
            rel_path = Path(claude_rel)
            # M4：preserve 與 LOCAL_ONLY / 憑證在合併前先過濾，完全跳過判定
            if should_exclude(rel_path):
                continue
            if _is_preserved(claude_rel, preserve):
                label = PRESERVE_DELTA_LABELS.get(status, status)
                print_color(
                    f"   保留 sync-preserve 列入的檔案（上游有改動未套用，{label}）: {claude_rel}",
                    "yellow",
                )
                preserve_skipped.append((claude_rel, label))
                continue
            if skills_config is not None:
                skill_name = _is_skill_path(rel_path)
                if skill_name is not None and should_exclude_skill(skill_name, skills_config, "pull"):
                    continue
            if _is_overridden_skill(claude_dir, rel_path):
                continue

            local_file = claude_dir / rel_path

            if repo_rel in case_renames:
                # 純大小寫改名的新路徑半邊：以真實 dirent 讀取本地內容，
                # 統一還原為單一 rename 操作，不落入下方路徑字串判斷。
                applied_n, conflict_rel = _apply_case_rename_pair(
                    claude_dir, temp_dir, base_sha,
                    repo_rel, case_renames[repo_rel],
                    local_file, rollback_log,
                )
                applied += applied_n
                if conflict_rel is not None:
                    conflicts.append(conflict_rel)
                    print_color(
                        f"   衝突: {conflict_rel}（已存 {SYNC_CONFLICTS_DIR}/，本地原檔保留）",
                        "red",
                    )
                continue

            local_exists = local_file.exists()
            # 本地刪除：上游有但本地無，且 base 有（曾存在後被本地刪除）
            base_content = _read_upstream_blob(temp_dir, base_sha, repo_rel)
            if (
                base_content is None and local_exists and pending_base_sha
                and status in ("A", "M")
            ):
                base_content = _read_upstream_blob(
                    temp_dir, pending_base_sha, repo_rel,
                    error_cls=PendingBaseBlobReadError,
                )
            local_deleted = (not local_exists) and (base_content is not None) and (status != "A")
            if local_deleted and status == "M":
                # base 有此檔、本地缺，不一定是本地刪除——base 可能是在本地從未
                # 取得該檔時推進的。以本地 git 歷史區分。
                ever_had = _local_ever_had_path(project_root, claude_rel)
                if ever_had is False:
                    # 本地從未取得：視為上游新增，帶入
                    local_deleted = False
                    base_content = None
                    print_color(
                        f"   本地從未取得此檔，自上游帶入: {claude_rel}", "green"
                    )  # i18n-exempt
                elif ever_had is None:
                    # 無法判定：保守沿用刪除語意，但結尾明確警示，不靜默略過
                    unknown_missing.append(claude_rel)

            upstream_file = temp_dir / repo_rel  # 上游 repo root 直接對應 .claude/
            upstream_path = upstream_file if status in ("A", "M") else None

            merged, conflict = three_way_merge_file(
                base_content=base_content,
                local_path=local_file if local_exists else None,
                upstream_path=upstream_path,
                local_deleted=local_deleted,
            )

            if (
                not conflict and merged is not None and local_exists
                and base_content is not None and upstream_path is not None
                and local_file.name == _SKILL_MD_FILENAME
                and len({base_content, local_file.read_bytes(), upstream_path.read_bytes()}) == 3
            ):
                # 三方皆不同且無衝突 = 版號專屬解衝突生效：該 skill 的衍生住址待對齊
                version_resolved_skills.add(local_file.parent.name)

            if conflict:
                merged_bytes = merged if merged is not None else b""
                # M3：衝突檔寫 .sync-conflicts/（含衝突標記的合併結果，供人工對照）
                conflicts_dir = _ensure_conflicts_dir(claude_dir)
                conflict_target = conflicts_dir / rel_path
                conflict_target.parent.mkdir(parents=True, exist_ok=True)
                conflict_target.write_bytes(merged_bytes)

                # 版本檔系統性衝突自動採 upstream：
                # 本地版本檔必 stale（push 只 bump 遠端），自動以 upstream 覆蓋，
                # .sync-conflicts/ 仍留對照副本。非版本檔走下方寫回工作區路徑。
                if (
                    claude_rel in VERSION_FILES_TAKE_UPSTREAM
                    and upstream_path is not None
                    and upstream_path.exists()
                ):
                    _atomic_write(local_file, upstream_path.read_bytes(), rollback_log)
                    applied += 1
                    print_color(
                        f"   版本檔衝突自動採 upstream: {claude_rel}"
                        f"（對照副本已存 {SYNC_CONFLICTS_DIR}/）",
                        "yellow",
                    )
                    continue

                # merged 已含 git merge-file 三方合併結果：非重疊區塊已正確
                # 套用 upstream 變更，只有真正重疊處留下 <<<<<<< 標記。整檔
                # continue（跳過工作區寫入）會把已正確合併的 upstream 內容
                # 一併丟棄——這是本次修復的根因，故改寫回工作區本檔。
                #
                # add/add（three_way_merge_file 的 base_content is None 分支）
                # 不經 git merge-file，merged 是 upstream 全文、無標記；若原樣
                # 寫回會反向靜默丟棄本地版本。偵測 merged 是否已含標記，沒有
                # 則手動包一層標記讓兩側皆可在工作區取得。
                if local_exists and b"<<<<<<<" not in merged_bytes:
                    local_bytes = local_file.read_bytes()
                    merged_bytes = (
                        b"<<<<<<< local\n" + local_bytes
                        + b"=======\n" + merged_bytes
                        + b">>>>>>> upstream\n"
                    )
                marker_count = merged_bytes.count(b"<<<<<<<")

                _atomic_write(local_file, merged_bytes, rollback_log)

                conflicts.append(claude_rel)
                print_color(
                    f"   衝突: {claude_rel}（{marker_count} 處合併標記待人工解決，"
                    f"upstream 其餘變更已套用；對照副本已存 {SYNC_CONFLICTS_DIR}/）",
                    "red",
                )
                # quality-baseline 規則 4：hooks/ 或 lib/（被 hook import）檔案
                # 寫入合併標記後語法必壞，導致該 Hook 之後每次呼叫都可能靜默
                # 失敗或被跳過（並非「避免這個結果」，而是確保它一旦發生時可
                # 被追溯）。stdout 之外多開 stderr 通道，讓只監看 stderr 的
                # 呼叫端（CI/log 收集器等分流 stdout/stderr 的環境）也能截獲
                # 此風險最高的一類衝突，不因單一通道漏看而錯過。
                if claude_rel.startswith(("hooks/", "lib/")):
                    sys.stderr.write(
                        f"衝突標記寫入已載入的 Hook/lib 檔案 {claude_rel}，"
                        "語法可能因標記而損毀；此 Hook 之後在 session 中若靜默"
                        "失敗或被跳過，來源即在此，請優先人工解決此檔案\n"
                    )
                continue

            if merged is None:
                # 本地刪除優先 or 雙方刪除 → 確保本地不存在
                if local_exists:
                    _atomic_remove(local_file, rollback_log)
                    applied += 1
                continue

            # 缺口 1：上游刪除（status==D → upstream_path is None）但本地
            # 分歧而保留——three_way_merge_file 回 (local_content, False)，merged 即
            # 本地原內容。收集為靜默殘留候選，於 pull 結尾通報供人工判斷孤兒/客製。
            # 排除 local_deleted（本地已刪走 merged is None 路徑）與本地未改（已跟刪）。
            if status == "D" and not local_deleted:
                upstream_deleted_residue.append(claude_rel)

            # 原子套用：staging → os.replace
            _atomic_write(local_file, merged, rollback_log)
            applied += 1

        for unresolved in _align_skill_version_addresses(
            claude_dir, version_resolved_skills, rollback_log
        ):
            conflicts.append(unresolved)
            print_color(f"   版號住址無法機械對齊: {unresolved}", "red")

    except Exception as exc:  # noqa: BLE001
        print_color(f"   套用 delta 失敗，回滾中: {exc}", "red")
        _rollback(rollback_log)
        # 同步寫 stderr 確保可見（quality-baseline 規則 4）
        sys.stderr.write(f"apply_upstream_delta 失敗已回滾: {exc}\n")
        raise

    if unknown_missing:
        sys.stderr.write(
            f"[sync-pull] 警示: {len(unknown_missing)} 個上游已修改的檔案本地缺漏，"
            "且無法判定是本地刪除或從未取得（非 git 專案或 git 失敗），已略過未帶入；"
            "需要的話請手動從上游複製:\n"  # i18n-exempt
        )
        for rel in unknown_missing:
            sys.stderr.write(f"  - {rel}\n")

    _report_preserve_skipped(preserve_skipped)
    return applied, conflicts, upstream_deleted_residue


PRESERVE_DELTA_LABELS = {"A": "新增", "M": "修改", "D": "刪除"}


def _report_preserve_skipped(skipped: list[tuple[str, str]]) -> None:
    """於 stderr 摘要列出 preserve 清單內、上游有改動而未套用的檔。"""
    if not skipped:
        return
    lines = [f"[WARNING] preserve 清單內 {len(skipped)} 個檔上游有改動，未套用："]
    lines.extend(f"  - {rel}（{label}）" for rel, label in skipped)
    lines.append(
        "處置：檢視上游改動後決定是否仍需 preserve；"
        "不需要則自 preserve 清單移出後重跑 sync-pull。"
    )
    sys.stderr.write("\n".join(lines) + "\n")


def _local_ever_had_path(project_root: Path, claude_rel: str) -> bool | None:
    """本地 git 歷史（HEAD）是否曾含 .claude/<claude_rel>。

    傳回 True＝曾存在（缺檔屬本地刪除）、False＝從未存在（本地從未取得）、
    None＝無法判定（非 git 專案或 git 失敗）。
    """
    cwd = str(project_root)
    inside = run_git(["rev-parse", "--is-inside-work-tree"], cwd=cwd)
    if inside.returncode != 0:
        return None
    log = run_git(
        ["log", "-1", "--format=%H", "HEAD", "--", f".claude/{claude_rel}"], cwd=cwd
    )
    if log.returncode != 0:
        return None
    return bool(log.stdout.strip())


def _atomic_write(target: Path, content: bytes, rollback_log: list) -> None:
    """原子寫入：先寫 .tmp 同目錄檔再 os.replace，跨 fs 失敗時 fallback copy。

    置換前先把原檔備份到 rollback_log，供失敗時回滾。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    if target.exists():
        backup = Path(tempfile.mktemp(prefix="claude-rb-"))
        shutil.copy2(target, backup)
    rollback_log.append((target, backup))

    tmp = target.with_suffix(target.suffix + ".sync-tmp")
    tmp.write_bytes(content)
    try:
        os.replace(tmp, target)
    except OSError:
        # 跨檔案系統 fallback：copy + unlink tmp
        shutil.copy2(tmp, target)
        tmp.unlink(missing_ok=True)


def _atomic_remove(target: Path, rollback_log: list) -> None:
    """移除檔案並記錄回滾資訊（保留本地刪除時用）。"""
    backup = Path(tempfile.mktemp(prefix="claude-rb-"))
    shutil.copy2(target, backup)
    rollback_log.append((target, backup))
    target.unlink()


def _rollback(rollback_log: list) -> None:
    """回滾所有已套用的變更（反序還原）。"""
    for target, backup in reversed(rollback_log):
        try:
            if backup is None:
                # 原本不存在 → 刪除新寫入的檔
                if target.exists():
                    target.unlink()
            else:
                shutil.copy2(backup, target)
        except OSError as exc:
            sys.stderr.write(f"回滾 {target} 失敗: {exc}\n")
            print_color(f"   警告: 回滾 {target} 失敗: {exc}", "red")


def detect_changed_packages(project_root: Path) -> None:
    """偵測 .claude/skills/*/pyproject.toml 的變更檔案。

    使用 git diff --name-only 避免 glob pathspec 問題，改由 Python 端過濾檔案。

    使用三層 fallback 策略：
    1. origin/HEAD...HEAD（標準情況）
    2. HEAD~1...HEAD（無 origin/HEAD 時）
    3. HEAD（最後手段）

    不會中止主流程，僅記錄警告。
    """
    changed_pyproject_files = []

    # Try git diff --name-only with fallback strategy
    # 使用 --name-only 取得變更檔案列表，避免 glob 被 shell 展開
    git_commands = [
        ["diff", "--name-only", "origin/HEAD...HEAD"],
        ["diff", "--name-only", "HEAD~1...HEAD"],
        ["diff", "--name-only", "HEAD"],
    ]

    for git_args in git_commands:
        result = run_git(git_args, cwd=str(project_root))
        if result.returncode == 0:
            # 解析檔案列表並過濾 .claude/skills/*/pyproject.toml
            for line in result.stdout.splitlines():
                line = line.strip()
                # 篩選符合模式的檔案
                if ".claude/skills/" in line and "pyproject.toml" in line:
                    changed_pyproject_files.append(line)
            break  # Found a working git command
    else:
        # All git commands failed
        print_color("   提示: 無法執行 git diff，跳過套件版本檢查", "yellow")
        return

    if not changed_pyproject_files:
        print_color("   無套件版本變更", "green")
        return

    print_color(f"   偵測到 {len(changed_pyproject_files)} 個套件版本變更", "yellow")

    # For now, we only log the detection
    # The actual reinstallation will happen when the hook runs
    for file_path in changed_pyproject_files[:MAX_CHANGED_FILES_DISPLAY]:
        print_color(f"     - {file_path}")
    if len(changed_pyproject_files) > MAX_CHANGED_FILES_DISPLAY:
        print_color(f"     ... 及 {len(changed_pyproject_files) - MAX_CHANGED_FILES_DISPLAY} 個檔案")

    print_color("   套件將在下次 SessionStart 自動重新安裝", "green")


def backup_claude_dir(claude_dir: Path, dest: Path) -> None:
    """備份 .claude 目錄至 dest，排除工具產物（Q）。

    使用 shutil.ignore_patterns 排除 BACKUP_IGNORE_PATTERNS（manifest 工具產物類別），
    避免備份 bloat / 變慢 / 遇 broken symlink 拋例外。symlinks=False
    沿用主同步行為（複製 symlink 指向的內容而非連結本身）。

    參數:
        claude_dir: 來源 .claude 目錄
        dest: 備份目標路徑（例如 backup_dir / ".claude"）
    """
    shutil.copytree(
        claude_dir,
        dest,
        symlinks=False,
        ignore=shutil.ignore_patterns(*BACKUP_IGNORE_PATTERNS),
    )


class SyncAborted(Exception):
    """全量 overlay 確認未獲同意；main 據此非 0 結束。

    reason：DECLINED（互動終端機回答非 y、EOF 或中斷）或 NON_INTERACTIVE
    （stdin 非 tty 且未帶 --confirm-overlay，無從詢問）。
    """

    DECLINED = "declined"
    NON_INTERACTIVE = "non_interactive"
    # --confirm-overlay <sha> 綁定的 commit 與本次實際 target 不符（上游在兩次執行間移動）
    SHA_MISMATCH = "sha_mismatch"

    def __init__(
        self, backup_dir: Path, reason: str = DECLINED, target_sha: str = ""
    ) -> None:
        super().__init__("full overlay 確認未獲同意")
        self.backup_dir = backup_dir
        self.reason = reason
        self.target_sha = target_sha


def _sha_matches(bound: str, target_sha: str) -> bool:
    """綁定的 SHA（完整或至少 7 碼前綴）是否對應 target。"""
    bound = bound.strip().lower()
    return len(bound) >= MIN_BOUND_SHA_LENGTH and target_sha.lower().startswith(bound)


def _confirm_full_overlay(
    backup_dir: Path, confirm_overlay: bool | str, target_sha: str = ""
) -> None:
    """全量 overlay 套用前的確認（2026-11）。

    確認來源依序：明示旗標 → 互動終端機 y/N。stdin 非 tty 且未帶旗標時無從
    詢問，直接中止並指出旗標，不把 EOF 當成回答 N（/sync-pull command 以
    AskUserQuestion 取得確認後帶旗標執行，腳本自己的 input() 在該環境必讀到 EOF）。

    參數:
        backup_dir: 備份目錄，中止時隨 SyncAborted 帶回 main
        confirm_overlay: False 未帶；True 為裸 --confirm-overlay（不綁定，相容舊
            sync-pull.md）；字串為 --confirm-overlay <sha>，須與 target_sha 相符
        target_sha: 本次實際解析出的上游 commit

    例外:
        SyncAborted: 未獲確認（reason 為 NON_INTERACTIVE、DECLINED 或 SHA_MISMATCH）
    """
    if isinstance(confirm_overlay, str) and not _sha_matches(confirm_overlay, target_sha):
        raise SyncAborted(backup_dir, reason=SyncAborted.SHA_MISMATCH, target_sha=target_sha)
    if confirm_overlay:
        print_color("  已帶 --confirm-overlay，套用全量 overlay。", "green")  # i18n-exempt
        return
    if not sys.stdin.isatty():
        raise SyncAborted(backup_dir, reason=SyncAborted.NON_INTERACTIVE)
    try:
        answer = input("  Apply full overlay? [y/N] ").strip().lower()  # i18n-exempt
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer != "y":
        print_color("  Aborted.", "yellow")  # i18n-exempt
        raise SyncAborted(backup_dir)


# 上游腳本較新時的重新執行。上游 repo root 對應本地 .claude/，
# 故上游腳本相對路徑為 scripts/sync-claude-pull.py。
UPSTREAM_SCRIPT_REL = "scripts/sync-claude-pull.py"
SCRIPT_RERUN_GUARD_ENV = "SYNC_CLAUDE_PULL_RERUN_GUARD"


class ScriptUpgradeRerun(Exception):
    """上游腳本較本地新：本輪合併改由上游腳本重新執行，main 據此接手。

    temp_dir 由 _clone_and_backup 補上（建立者才知道），main 在 finally 清理。
    """

    def __init__(self, upstream_sha: str, backup_dir: Path) -> None:
        super().__init__("上游 sync-claude-pull.py 較新，改由上游版本重新執行")
        self.upstream_sha = upstream_sha
        self.backup_dir = backup_dir
        self.temp_dir: Path | None = None


def _local_script_path() -> Path:
    """本地正在執行的腳本路徑（獨立函式供測試替換）。"""
    return Path(__file__).resolve()


def _decide_script_upgrade(
    temp_dir: Path,
    base_sha: str | None,
    base_reachable: bool,
    preserve: set[str],
    claude_dir: Path,
) -> tuple[bool, str | None]:
    """判定本輪是否改由上游腳本執行。傳回 (是否重新執行, 不重新執行時的說明)。

    不重新執行且無說明 = 無需處理（守衛已設、上游無腳本、兩者位元組相同）。
    """
    if os.environ.get(SCRIPT_RERUN_GUARD_ENV):
        return False, None
    upstream_script = temp_dir / UPSTREAM_SCRIPT_REL
    if not upstream_script.is_file():
        return False, None
    try:
        local_bytes = _local_script_path().read_bytes()
        upstream_bytes = upstream_script.read_bytes()
    except OSError as exc:
        sys.stderr.write(f"[sync-pull] 無法比對腳本版本，沿用本地腳本: {exc}\n")
        return False, None
    if local_bytes == upstream_bytes:
        return False, None
    if UPSTREAM_SCRIPT_REL in preserve:
        return False, "本地腳本列在 sync-preserve（preserve），沿用本地腳本執行本輪合併"
    if base_reachable and base_sha:
        base_bytes = _read_upstream_blob(temp_dir, base_sha, UPSTREAM_SCRIPT_REL)
        if base_bytes is not None and local_bytes != base_bytes:
            return False, "本地腳本與上次同步版本不同（本地特化），沿用本地腳本執行本輪合併"
    return _upstream_version_is_newer(temp_dir, claude_dir)


_STRICT_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


def _read_version_tuple(version_file: Path) -> tuple[int, int, int] | None:
    """嚴格解析 VERSION 檔的 major.minor.patch；讀不到或解析不了回 None。"""
    try:
        text = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    match = _STRICT_SEMVER_RE.match(text)
    if not match:
        return None
    return tuple(int(g) for g in match.groups())  # type: ignore[return-value]


def _upstream_version_is_newer(
    temp_dir: Path, claude_dir: Path
) -> tuple[bool, str | None]:
    """只有上游 VERSION 數值高於本地 VERSION 時才允許重新執行。"""
    upstream_v = _read_version_tuple(temp_dir / "VERSION")
    local_v = _read_version_tuple(claude_dir / "VERSION")
    if upstream_v is None or local_v is None:
        return False, "VERSION 讀不到或無法解析（上游或本地），沿用本地腳本執行本輪合併"
    if upstream_v > local_v:
        return True, None
    up_txt = ".".join(map(str, upstream_v))
    local_txt = ".".join(map(str, local_v))
    return False, (
        f"上游版本 {up_txt} 不高於本地版本 {local_txt}，沿用本地腳本執行本輪合併"
    )


def _rerun_with_upstream_script(exc: ScriptUpgradeRerun, project_root: Path) -> int:
    """以上游腳本重新執行本輪 pull，傳回子程序結束碼；finally 清理 temp_dir 與備份。"""
    temp_dir = exc.temp_dir
    try:
        print_color(
            f"上游 sync-claude-pull.py 已更新（上游 {exc.upstream_sha[:12]}），"
            "改由上游版本執行本輪合併",
            "green",
        )
        env = os.environ.copy()
        env[SCRIPT_RERUN_GUARD_ENV] = "1"
        result = subprocess.run(
            [sys.executable, str(temp_dir / UPSTREAM_SCRIPT_REL), *sys.argv[1:]],
            cwd=str(project_root),
            env=env,
        )
        return result.returncode
    except OSError as err:
        sys.stderr.write(f"[sync-pull] 無法啟動上游腳本: {err}\n")
        return 1
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
        shutil.rmtree(exc.backup_dir, ignore_errors=True)


def _write_overlay_list_file(
    backup_dir: Path,
    target_sha: str,
    will_overwrite: list[str],
    will_delete: list[tuple[str, bool]],
    will_skip_resurrection: list[str],
) -> Path:
    """將全量 overlay dry-run 的完整清單（不截斷）寫入 backup_dir。

    放 backup_dir 而非 .claude/：中止時 .claude/ 須不變，且備份目錄跨兩段式存活。
    條目行格式與 stdout 一致，另記錄 target SHA 供與確認綁定的 commit 對照。

    Returns:
        清單檔路徑
    """
    lines = [f"target SHA: {target_sha}", ""]
    lines.append(f"將覆蓋 {len(will_overwrite)} 個本地檔案")
    lines += [f"~ {w}" for w in will_overwrite]
    lines.append(f"本地獨有檔 {len(will_delete)} 個")
    lines += [f"-> conflict: {r}" for r, t in will_delete if t]
    lines += [f"- delete: {r}" for r, t in will_delete if not t]
    lines.append(f"跳過復活 {len(will_skip_resurrection)} 個")
    lines += [f"x skip-resurrection: {r}" for r in will_skip_resurrection]
    list_file = backup_dir / "overlay-dry-run-list.txt"
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return list_file


def _sync_with_backup(
    project_root: Path,
    temp_dir: Path,
    confirm_overlay: bool | str = False,
    bump_target: object = _BUMP_NOT_SET,
) -> Path:
    """執行備份和同步操作。

    備份當前配置，然後同步遠端更新至本地。
    返回備份目錄路徑。

    參數:
        project_root: 專案根目錄
        temp_dir: 臨時目錄（含遠端 repo 內容）
        confirm_overlay: 全量 overlay 是否已由呼叫端明示確認（--confirm-overlay）
        bump_target: --bump 目標（_BUMP_NOT_SET = 未帶 --bump；None = latest；
            字串 = 指定版）。tag 解析成功後才寫入 pin，失敗時狀態檔不變。

    傳回:
        backup_dir: 備份目錄路徑
    """
    claude_dir = project_root / ".claude"

    # 備份當前配置
    print_color("備份當前配置...")
    backup_dir = Path(tempfile.mkdtemp(prefix="claude-backup-"))
    backup_claude_dir(claude_dir, backup_dir / ".claude")
    flutter_md = project_root / "FLUTTER.md"
    if flutter_md.exists():
        shutil.copy2(flutter_md, backup_dir / "FLUTTER.md")

    # 載入本地特化檔案清單
    preserve = load_preserve_list(claude_dir)
    if preserve:
        print_color(f"   載入 {len(preserve)} 個 sync-preserve 路徑", "green")
        for rel_path in sorted(preserve):
            full_path = claude_dir / rel_path
            if not full_path.exists():
                print_color(f"   警告: preserve 清單中的檔案不存在: {rel_path}", "yellow")

    # 載入 sync-skills.yaml 選擇性同步設定
    skills_config = load_sync_skills_config(claude_dir)
    if skills_config["mode"] != "all" or skills_config["private"]:
        print_color(  # i18n-exempt
            f"   sync-skills: mode={skills_config['mode']}"
            + (f", include={skills_config['include']}" if skills_config["mode"] == "select" else "")
            + (f", private={skills_config['private']}" if skills_config["private"] else ""),
            "green",
        )

    # pin-aware：解析目標 commit（pin 特定版 = tag commit；latest/未設 = HEAD）。
    # pin 特定版時 checkout 該 commit，使後續流程（diff/show/rev-parse HEAD）皆對齊
    # pinned target 而非上游最新 HEAD，收斂壞變更爆炸半徑。latest/未設時 target ==
    # HEAD，不 checkout，行為與現行完全一致（向後相容硬約束）。
    bumping = bump_target is not _BUMP_NOT_SET
    pinned_version = bump_target if bumping else read_pinned_version(claude_dir)
    target_sha = resolve_target_ref(temp_dir, pinned_version)
    head_sha = run_git(["rev-parse", "HEAD"], cwd=str(temp_dir)).stdout.strip()
    if target_sha != head_sha:
        print_color(
            f"   版本 pin：{pinned_version} → 對齊上游 {target_sha[:12]}（非最新 HEAD）",
            "green",
        )
        checkout = run_git(["checkout", "--detach", target_sha], cwd=str(temp_dir))
        if checkout.returncode != 0:
            print_color(
                f"   無法 checkout pin 目標 {target_sha[:12]}: {checkout.stderr.strip()}",
                "red",
            )
            sys.exit(1)

    # 快照同步前 skill 版本（pull 尾端輸出 skill 版本 diff 摘要）
    skill_versions_before = extract_skill_versions(claude_dir / "skills")

    # 決定同步策略：三方合併（有可達 base）或全量 overlay（向後相容 fallback）
    base_sha = read_base_sha(claude_dir)
    base_reachable = (
        is_base_reachable(temp_dir, base_sha) if base_sha else False
    )
    use_full_overlay = should_use_full_overlay(claude_dir, base_reachable)
    _reset_override_skipped()

    # 上游腳本較新時改由上游腳本執行本輪（在任何寫入 .claude/ 之前，
    # 含 --bump 的 pin：交棒後的上游腳本會把先寫入的 pin 判為未提交變更而中止）
    rerun, script_note = _decide_script_upgrade(
        temp_dir, base_sha, base_reachable, preserve, claude_dir
    )
    if script_note:
        sys.stderr.write(f"[sync-pull] {script_note}\n")
    if rerun:
        raise ScriptUpgradeRerun(target_sha, backup_dir)

    # 確定由本腳本執行本輪後才寫入 pin（交棒時由上游腳本自行寫入）
    if bumping:
        update_pinned_version(claude_dir, pinned_version)
        print_color(
            f"已更新 pinned_version 為 {pinned_version or PIN_LATEST}",  # i18n-exempt
            "green",
        )

    # base SHA 是否可推進的判定旗標。full overlay 路徑無三方合併衝突
    # 概念（其 preserved_conflicts 是本地獨有檔轉存，非上游內容遺失），維持
    # 空清單即代表「無阻擋理由」；三方合併路徑於下方賦予實際衝突清單。
    conflicts: list[str] = []

    if use_full_overlay:
        # H4 fallback：無 base SHA 或 base 不可達 → 全量 overlay（舊版行為）
        if base_sha and not base_reachable:
            print_color(
                f"   警告: base SHA {base_sha[:12]} 在上游不可達（force-push/GC？），"
                "降級為全量 overlay", "yellow"
            )
        print_color("更新 .claude 資料夾（全量 overlay）...")
        print_color(f"   [dry-run] 上游 target SHA: {target_sha}", "yellow")  # i18n-exempt
        remote_files = collect_remote_files(temp_dir)

        # full overlay 前 dry-run 預覽（讓覆蓋/刪除/跳過復活在發生前可見）
        will_overwrite, will_delete, will_skip_resurrection = preview_overlay_changes(
            temp_dir, claude_dir, remote_files, preserve, project_root
        )
        if will_overwrite:
            print_color(f"   [dry-run] 將覆蓋 {len(will_overwrite)} 個本地檔案", "yellow")
            for w in will_overwrite[:50]:
                print_color(f"     ~ {w}")
        if will_delete:
            tracked = [r for r, t in will_delete if t]
            untracked = [r for r, t in will_delete if not t]
            print_color(
                f"   [dry-run] {len(will_delete)} 個本地獨有檔："
                f"{len(tracked)} 個 git 追蹤將轉 {SYNC_CONFLICTS_DIR}/、"
                f"{len(untracked)} 個非追蹤將刪除", "yellow"
            )
            for r in tracked[:50]:
                print_color(f"     -> conflict: {r}")
            for r in untracked[:50]:
                print_color(f"     - delete: {r}")
        if will_skip_resurrection:
            print_color(
                f"   [dry-run] 將跳過復活 {len(will_skip_resurrection)} 個本地刻意刪除檔"
                "（git 史最後事件為刪除）:", "yellow"
            )
            for r in will_skip_resurrection[:50]:
                print_color(f"     x skip-resurrection: {r}")

        if will_overwrite or will_delete or will_skip_resurrection:
            list_file = _write_overlay_list_file(
                backup_dir, target_sha, will_overwrite, will_delete, will_skip_resurrection
            )
            print_color(f"   [dry-run] 完整清單檔: {list_file}", "yellow")  # i18n-exempt

        # overlay 有本地變更時需確認才執行
        if will_overwrite or will_delete:
            _confirm_full_overlay(backup_dir, confirm_overlay, target_sha)

        file_count = sync_directory(temp_dir, claude_dir, preserve, project_root=project_root, skills_config=skills_config)
        print_color(f"   已更新 {file_count} 個檔案", "green")

        # PC-APP-002 防護 (b)：以 dry-run 預覽的「非追蹤真刪」數為宣稱數，孤兒清理
        # 後與實際刪除清單對帳。預覽（刪除前的全量差集預測）與實際（cleanup 後）若
        # 脫節，列出超出宣稱的檔，消除「宣稱遮蔽實際刪除」的盲區。
        declared_delete_count = sum(1 for _rel, is_tracked in will_delete if not is_tracked)

        removed, preserved_conflicts = cleanup_stale_files(
            claude_dir, remote_files, preserve
        )
        if removed:
            # 2026-08：刪除是不可逆動作，過去以 green + 「已清理」措辭呈現，讀來
            # 像例行成功訊息而非需要留意的資料刪除；即使本清單已排除 git 追蹤檔
            # （_is_git_tracked 案例級大小寫 fallback 修復後才成立），仍改用醒目
            # 的 red + 「刪除」措辭，讓刪除類訊號不被排版弱化為版本統計。
            print_color(
                f"   [警示] 刪除 {len(removed)} 個非 git 追蹤的過時檔案"
                "（若非預期請立即檢查）:",
                "red",
            )
            for r in removed:
                print_color(f"     - {r}")
        else:
            print_color("   無過時檔案需清理", "green")

        reconcile_declared_deletions(declared_delete_count, removed)
        if preserved_conflicts:
            print_color(
                f"   {len(preserved_conflicts)} 個本地獨有 git 追蹤檔已轉存 "
                f"{SYNC_CONFLICTS_DIR}/（非刪除）:", "yellow"
            )
            for p in preserved_conflicts:
                print_color(f"     -> {p}")
    else:
        # A3 三方合併：只搬 base→HEAD delta 涉及的檔案，保留本地刪除與 runtime state
        print_color("更新 .claude 資料夾（三方合併）...")
        applied, conflicts, upstream_deleted_residue = apply_upstream_delta(
            project_root, temp_dir, base_sha, preserve, skills_config,
            pending_base_sha=read_pending_base_sha(claude_dir),
        )
        print_color(f"   已套用 {applied} 個 delta 變更", "green")
        if conflicts:
            print_color(
                f"   {len(conflicts)} 個檔案衝突，upstream 非衝突變更已套用至工作區，"
                f"衝突區塊以標記待人工解決（對照副本存 {SYNC_CONFLICTS_DIR}/）:",
                "red",
            )
            for c in conflicts:
                print_color(f"     - {c}")
            # VERSION/CHANGELOG.md 等版本檔不受本次未解衝突阻擋，會照常前進；
            # 明示此落差，不靠讀者自行推論版本號代表全量同步完成
            print_color(
                "   警告: 版本號/CHANGELOG 可能已依 upstream 前進，"
                "但上列檔案仍含未解衝突標記，內容與版本號未必完全一致，"
                "請人工解決衝突後再次確認",
                "yellow",
            )
        else:
            print_color("   無衝突", "green")
        # 缺口 1：上游已刪但本地分歧保留之檔，pull 結尾通報（非阻擋）
        if upstream_deleted_residue:
            warn_upstream_deleted_residue(
                upstream_deleted_residue,
                renames=detect_upstream_renames(temp_dir, base_sha),
                registered_scripts=_settings_registered_scripts(claude_dir),
            )

    _report_override_skipped()

    # 全量反向比對：列出上游有但本地無的遺漏檔案
    reverse_orphans = compute_reverse_orphan_candidates(
        claude_dir, temp_dir, preserve
    )
    _print_reverse_orphans(claude_dir, reverse_orphans)

    # IMP-BAL-002 根本修復第二項：有未解衝突時不推進 base SHA，
    # 對齊 git merge 語意——衝突未解則 HEAD 不動。base 停留舊點使下次 pull
    # 從舊 base 重算 delta：已套用的檔此時本地已等於 upstream，三方合併對它們
    # 為 no-op；未解的衝突會被重新提出，直到人工處理（.sync-conflicts/ 解完後
    # 再次 pull 即可推進）。已知取捨：衝突長期未解，base 永久停留於舊點，每次
    # pull 重算全量 delta 並重複告警（fail-visible，優於原行為的 fail-silent
    # 永久遺失）。
    #
    # 上一段「已套用的檔此時本地已等於 upstream」的前提，在衝突分支寫回
    # 工作區之前並不成立——衝突檔原本整檔 continue、本地檔完全不動，故
    # local != upstream 卻仍被當作 no-op 對待，delta 只會隨每次 pull 累積、
    # 衝突只會更多（單向棘輪）。本次修復（衝突結果寫回工作區，含合併標記）
    # 使前提成立：本地檔已含 upstream 非衝突 hunk，人工解完標記後即與
    # upstream 一致，下次 pull 才真的收斂。
    #
    # base 收斂（tarrragon/claude#88）：衝突輪把本輪上游 HEAD 記為 pending base，
    # 操作者解完衝突後以 --resolve-done 確認無殘留標記再升為 base，不需手改
    # 狀態檔。無衝突輪直接推進 base 並清除舊的 pending。
    head_result = run_git(["rev-parse", "HEAD"], cwd=str(temp_dir))
    upstream_head = head_result.stdout.strip() if head_result.returncode == 0 else ""
    if conflicts:
        print_color(  # i18n-exempt
            f"   有 {len(conflicts)} 個未解衝突，暫不推進 base SHA",  # i18n-exempt
            "yellow",
        )
        if upstream_head:
            write_pending_base_sha(
                claude_dir,
                upstream_head,
                _pending_round_delta_files(temp_dir, base_sha, preserve),
            )
            print_color(  # i18n-exempt
                f"   已記錄 pending base: {upstream_head[:12]}；解完衝突後執行"  # i18n-exempt
                " sync-pull --resolve-done 推進 base",  # i18n-exempt
                "yellow",
            )
    elif upstream_head:
        write_base_sha(claude_dir, upstream_head)
        write_pending_base_sha(claude_dir, None)
        print_color(f"   已記錄 base SHA: {upstream_head[:12]}", "green")  # i18n-exempt

    # 還原 hook 檔案的 executable bit（上游 mode 損壞的 safety net）
    restored = restore_executable_bits(claude_dir)
    if restored:
        print_color(f"   已還原 {restored} 個 shebang 檔案的執行權限", "green")

    # 偵測套件版本變更
    print_color("檢查套件版本變更...")  # i18n-exempt
    detect_changed_packages(project_root)

    # Skill 版本 diff 摘要
    skill_versions_after = extract_skill_versions(claude_dir / "skills")
    skill_diff = format_skill_version_diff(skill_versions_before, skill_versions_after)
    if skill_diff:
        # 2026-08：format_skill_version_diff 把「移除」與「新增/更新」放在同一
        # 段 green 文字裡，讀來像例行版本統計而非刪除告警（P0 事故的兩則被弱化
        # 訊號之一）。不改動共用函式（push 端亦消費，語意不同），改在呼叫端用
        # before/after 快照自行判定移除項，於例行摘要前插入獨立的 red 警示行。
        removed_skill_names = sorted(set(skill_versions_before) - set(skill_versions_after))
        if removed_skill_names:
            print_color(
                f"   [警示] {len(removed_skill_names)} 個 skill 入口檔在本次同步後"
                f"消失：{', '.join(removed_skill_names)}"
                "（若非刻意移除，請用 git status 檢查 .claude/skills/ 是否有非預期刪除）",
                "red",
            )
        print_color(skill_diff, "green")

    # Skill 庫內容漂移檢查（與 push 端對稱恢復）。pull 是本地
    # skills 被遠端覆寫的時刻，漂移在 pull 之後產生的機率高於 push 之後，
    # 原本只在 push 端呼叫使收尾區塊失去對稱性。比對邏輯與呈現格式與 push 端
    # 共用同一份 .claude/lib/skill_version_diff.py::report_skill_repo_drift。
    drift_report = report_skill_repo_drift(claude_dir)
    print_color(drift_report, "yellow")

    return backup_dir


def _update_project_templates(temp_dir: Path, project_root: Path) -> None:
    """更新專案模板檔案。

    從遠端 repo 的 project-templates 目錄更新 FLUTTER.md。
    不覆蓋根目錄的 CLAUDE.md（保留專案特定配置）。

    參數:
        temp_dir: 臨時目錄（含遠端 repo 內容）
        project_root: 專案根目錄
    """
    templates_dir = temp_dir / "project-templates"
    if templates_dir.is_dir():
        print_color("更新專案模板檔案...")
        src_flutter = templates_dir / "FLUTTER.md"
        if src_flutter.exists():
            shutil.copy2(src_flutter, project_root / "FLUTTER.md")
            print_color("   已更新 FLUTTER.md", "green")
        print_color("   注意: CLAUDE.md 未被覆蓋（保留專案特定配置）")


def _finalize_sync(backup_dir: Path) -> None:
    """完成同步並輸出提示訊息。

    顯示成功訊息、備份位置和初始化提示。

    參數:
        backup_dir: 備份目錄路徑
    """
    print_color("成功拉取 .claude 更新！", "green")
    print_color(f"備份位置: {backup_dir}", "green")
    print_color("請檢查變更並測試 Hook 系統是否正常運作", "green")
    print_color(f"如需還原，執行: cp -r {backup_dir}/.claude .")
    print()
    print_color("=== 新專案初始化提示 ===")
    print_color("如果是新專案，依 .claude/README.md 〈首次安裝〉進行。")


def _validate_environment(project_root: Path) -> None:
    """驗證專案環境和本地狀態。

    檢查專案根目錄有效性和本地未提交變更。若檢查失敗則終止程式。

    參數:
        project_root: 專案根目錄路徑

    異常:
        呼叫 sys.exit(1)，若檢查失敗則終止程式
    """
    print_color("檢查本地狀態...", "yellow")
    check_uncommitted_changes(project_root)


def _clone_and_backup(
    project_root: Path,
    confirm_overlay: bool | str = False,
    bump_target: object = _BUMP_NOT_SET,
) -> tuple[Path, Path]:
    """克隆遠端 repo 並執行備份和同步。

    建立臨時目錄、克隆遠端 repo、執行備份和同步操作。
    返回臨時目錄和備份目錄路徑。

    參數:
        project_root: 專案根目錄路徑
        confirm_overlay: 全量 overlay 是否已明示確認（--confirm-overlay）
        bump_target: --bump 目標，原樣傳給 _sync_with_backup（見該函式說明）

    傳回:
        tuple[Path, Path]: (臨時目錄路徑, 備份目錄路徑)

    異常:
        subprocess.TimeoutExpired: 若克隆超過設定的超時時間
    """
    print_color("從獨立 repo 拉取更新...", "yellow")
    temp_dir = Path(tempfile.mkdtemp())
    clone_repo(temp_dir)
    try:
        backup_dir = _sync_with_backup(
            project_root, temp_dir, confirm_overlay, bump_target
        )
    except ScriptUpgradeRerun as rerun:
        rerun.temp_dir = temp_dir
        raise
    return temp_dir, backup_dir


BACKUP_DIR_PREFIX = "claude-backup-"
DEFAULT_BACKUP_RETENTION_DAYS = 7


def cleanup_old_backups(retention_days: int = DEFAULT_BACKUP_RETENTION_DAYS,
                        temp_root: Path | None = None) -> int:
    """清理系統 temp 目錄下超過保留期的 claude-backup-* 備份目錄。

    僅刪除符合 claude-backup-* 前綴且 mtime 超過 retention_days 的目錄。
    符號連結、其他前綴目錄、rmtree 失敗皆跳過並 log warning。

    參數:
        retention_days: 保留天數（含），預設 7 天
        temp_root: 掃描根目錄，預設 tempfile.gettempdir()

    傳回:
        已刪除的目錄數量
    """
    if temp_root is None:
        temp_root = Path(tempfile.gettempdir())

    if not temp_root.exists() or not temp_root.is_dir():
        print_color(f"   系統 temp 目錄不存在或無法存取: {temp_root}", "yellow")
        return 0

    cutoff = time.time() - retention_days * 86400
    removed_count = 0

    try:
        entries = list(temp_root.iterdir())
    except (OSError, PermissionError) as exc:
        print_color(f"   無法列出 temp 目錄: {exc}", "yellow")
        return 0

    for entry in entries:
        if not entry.name.startswith(BACKUP_DIR_PREFIX):
            continue
        if entry.is_symlink():
            # 安全起見不刪符號連結
            continue
        if not entry.is_dir():
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError as exc:
            print_color(f"   無法讀取 mtime: {entry} ({exc})", "yellow")
            continue
        if mtime >= cutoff:
            continue
        try:
            shutil.rmtree(entry)
            removed_count += 1
        except OSError as exc:
            print_color(f"   無法刪除 {entry}: {exc}", "yellow")

    return removed_count


def cleanup_legacy_github_dir(claude_dir: Path, temp_dir: Path) -> list[str]:
    """清除與 canonical 相同的 .claude/.github/ 殘留。

    來源依可觀測事實區分：.claude/.git 存在視為直接 clone canonical 帶入；
    否則為舊版 pull 或手動複製帶入（中性描述）。

    與 canonical 根目錄 .github/ 同路徑且內容相同者刪除；內容不同或 canonical 無此檔者
    視為 consumer 自有，保留並輸出提示。傳回被保留的相對路徑清單。
    """
    legacy = claude_dir / ".github"
    if not legacy.is_dir():
        return []
    canonical = temp_dir / ".github"
    if (claude_dir / ".git").exists():
        origin = "直接 clone canonical 帶入"
    else:
        origin = "與 canonical 範本相同的殘留（舊版 pull 或手動複製帶入）"
    kept: list[str] = []
    for path in sorted(p for p in legacy.rglob("*") if p.is_file()):
        rel = path.relative_to(legacy)
        ref = canonical / rel
        if _is_git_tracked(f".claude/.github/{rel.as_posix()}", claude_dir.parent):
            # 上游：受追蹤的檔是 canonical .github 的來源，刪除會連帶刪 canonical 範本
            print_color(f"   保留受 git 追蹤的 .claude/.github/{rel.as_posix()}", "green")
            continue
        if ref.is_file() and filecmp.cmp(path, ref, shallow=False):
            path.unlink()
            print_color(f"   已清除 {origin}的 .claude/.github/{rel.as_posix()}", "green")
        else:
            kept.append(rel.as_posix())
            print_color(
                f"   保留 .claude/.github/{rel.as_posix()}（與 canonical 範本不同或為自有檔，請自行確認）",
                "yellow",
            )
    for d in sorted((p for p in legacy.rglob("*") if p.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    if legacy.is_dir() and not any(legacy.iterdir()):
        legacy.rmdir()
    return kept


def _complete_sync(temp_dir: Path, project_root: Path, backup_dir: Path) -> None:
    """完成同步：更新專案模板和輸出結果。

    更新專案模板檔案、清理臨時目錄、輸出完成訊息。

    參數:
        temp_dir: 臨時目錄路徑
        project_root: 專案根目錄路徑
        backup_dir: 備份目錄路徑
    """
    _update_project_templates(temp_dir, project_root)
    cleanup_legacy_github_dir(project_root / ".claude", temp_dir)
    collect_upstream_status_summary(temp_dir, project_root)
    shutil.rmtree(temp_dir, ignore_errors=True)

    # 清理超期 backup_dir
    print_color("清理超期備份目錄...")
    removed = cleanup_old_backups(DEFAULT_BACKUP_RETENTION_DAYS)
    if removed > 0:
        print_color(f"   已清理 {removed} 個超過 {DEFAULT_BACKUP_RETENTION_DAYS} 天的備份目錄", "green")
    else:
        print_color(f"   無超過 {DEFAULT_BACKUP_RETENTION_DAYS} 天的備份需清理", "green")

    _finalize_sync(backup_dir)


def compute_orphan_candidates(
    claude_dir: Path,
    upstream_dir: Path,
    preserve: set[str] | None = None,
) -> list[str]:
    """列出本地 .claude/ 有但上游 HEAD 無之檔（孤兒候選，缺口 2）。

    主動孤兒稽核：delta 路徑（base..HEAD）只看上次同步後的窗，看不到早於 base
    即已分歧的孤兒。本函式以「上游 HEAD 全檔集」對比「本地全檔集」做全量差集，
    涵蓋所有「本地有上游無」之檔（含早於 base 不在 delta 窗者）。

    過濾規則與同步主流程一致：collect_remote_files 已跳過 SKIP_DURING_SYNC 與
    symlink；再排除 preserve 清單與 should_exclude（LOCAL_ONLY / 憑證），
    避免本地特化 / runtime state 被誤列為孤兒。

    措辭刻意非阻擋（Premortem R1）：列出之檔可能是應清理的孤兒，也可能是
    刻意本地特化，腳本無法自動判別，僅供人工判斷，不自動刪、不阻擋。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/）
        preserve: sync-preserve.yaml 的 preserve 清單（相對 .claude/）

    傳回:
        list[str]: 孤兒候選相對 .claude/ 的路徑清單，已排序
    """
    if preserve is None:
        preserve = set()
    local_files = collect_remote_files(claude_dir)
    upstream_files = collect_remote_files(upstream_dir)
    orphans: list[str] = []
    for rel in local_files - upstream_files:
        rel_str = str(rel).replace("\\", "/")
        if _is_preserved(rel_str, preserve) or should_exclude(rel):
            continue
        orphans.append(rel_str)
    return sorted(orphans)


def compute_reverse_orphan_candidates(
    claude_dir: Path,
    upstream_dir: Path,
    preserve: set[str] | None = None,
) -> list[str]:
    """列出上游 HEAD 有但本地 .claude/ 無之檔（反向孤兒候選）。

    與 compute_orphan_candidates 互補：正向偵測「本地有上游無」，本函式偵測
    「上游有本地無」——即本地遺漏的上游檔案。

    過濾規則與正向一致：排除 preserve 清單與 should_exclude 範圍內的檔案，
    避免刻意不同步的檔案被誤列為遺漏。

    判準精確地只讀「集合差集」：collect_remote_files 回傳的是逐段大小寫敏感
    的相對路徑字串集合，故本函式的結論只代表「本地找不到與上游路徑逐字元
    相同的 dirent」，不代表「本地磁碟完全沒有對應內容」——上游為 SKILL.md
    而本地磁碟有 skill.md 時，兩者被視為不同元素而回傳為反向孤兒。呼叫端
    若要區分「真缺漏」與「僅大小寫不同」，須另呼叫
    _classify_reverse_orphans_by_case 對本函式的回傳結果分類，不可直接以
    此函式的回傳值等同「本地遺漏」下結論或建議操作。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/）
        preserve: sync-preserve.yaml 的 preserve 清單（相對 .claude/）

    傳回:
        list[str]: 反向孤兒候選相對 .claude/ 的路徑清單，已排序
    """
    if preserve is None:
        preserve = set()
    local_files = collect_remote_files(claude_dir)
    upstream_files = collect_remote_files(upstream_dir)
    reverse_orphans: list[str] = []
    for rel in upstream_files - local_files:
        rel_str = str(rel).replace("\\", "/")
        if _is_preserved(rel_str, preserve) or should_exclude(rel):
            continue
        reverse_orphans.append(rel_str)
    return sorted(reverse_orphans)


def _classify_reverse_orphans_by_case(
    claude_dir: Path, reverse_orphans: list[str]
) -> tuple[list[str], list[tuple[str, str]]]:
    """將反向孤兒候選依「本地是否存在僅大小寫不同的真實 dirent」分類。

    compute_reverse_orphan_candidates 的判準是逐字元集合差集（見該函式
    docstring），故候選清單裡混有兩種完全不同的情況：本地真的沒有對應內容
    （genuinely_missing），以及本地其實有內容、只是檔名大小寫與上游不同
    （case_variant_pairs）。後者若比照前者建議刪除/補齊，會把已完成的大小寫
    修復抵銷（實證見票面 Problem Analysis）。

    只用 _find_case_variant_dirent（os.scandir 讀真實 dirent）判定，不使用
    Path.exists()，與三方合併路徑的大小寫判定共用同一組工具函式。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        reverse_orphans: compute_reverse_orphan_candidates 的回傳清單

    傳回:
        tuple[list[str], list[tuple[str, str]]]:
          (genuinely_missing, case_variant_pairs)
          genuinely_missing: 本地同目錄內找不到任何大小寫變體的候選（真缺漏）
          case_variant_pairs: [(上游路徑, 本地真實 dirent 相對路徑)]
    """
    genuinely_missing: list[str] = []
    case_variant_pairs: list[tuple[str, str]] = []
    for rel_str in reverse_orphans:
        rel_path = Path(rel_str)
        local_dir = claude_dir / rel_path.parent
        real_name = _find_case_variant_dirent(local_dir, rel_path.name)
        if real_name is None:
            genuinely_missing.append(rel_str)
        else:
            local_rel = str(rel_path.parent / real_name).replace("\\", "/")
            case_variant_pairs.append((rel_str, local_rel))
    return genuinely_missing, case_variant_pairs


def _print_reverse_orphans(claude_dir: Path, reverse_orphans: list[str]) -> None:
    """輸出反向孤兒結果：先依大小寫分類，真缺漏維持警示措辭，大小寫變體改述。

    真缺漏（genuinely_missing）措辭不變（見 compute_reverse_orphan_candidates
    呼叫端沿革：曾以 yellow + 「提醒」呈現，讀來像常規版本差異提示；此訊號
    字面意義是「上游有、本地此刻缺漏」，可能正是資料被非預期刪除的直接
    證據，改用 red + 「警示」不讓其被排版弱化為與新增/更新同級的例行清單
    差異）。

    大小寫變體（case_variant_pairs）不建議補齊：判準讀的是逐字元集合差集
    （見 compute_reverse_orphan_candidates docstring），對這組候選而言「本地
    缺漏」的結論本身不成立——本地確有內容，補齊會在該檔案系統上覆蓋既有的
    大小寫修復（IMP-BAL-017：措辭須複述判準實際讀的東西，不複述它想代表的
    東西）。

    參數:
        claude_dir: 本地 .claude 目錄路徑
        reverse_orphans: compute_reverse_orphan_candidates 的回傳清單
    """
    if not reverse_orphans:
        return
    genuinely_missing, case_variant_pairs = _classify_reverse_orphans_by_case(
        claude_dir, reverse_orphans
    )
    if genuinely_missing:
        print_color(  # i18n-exempt
            f"   [警示] {len(genuinely_missing)} 個上游檔案本地缺漏:", "red"
        )
        for rel in genuinely_missing:
            print_color(f"   + {rel}")
        print_color(  # i18n-exempt
            "   這些檔案存在於上游但同步後本地仍缺漏，可能為排除設定所致，"
            "亦可能為非預期刪除（如剛完成的同步過程本身刪除了它們），請立即確認。",
            "red",
        )
    if case_variant_pairs:
        print_color(  # i18n-exempt
            f"   {len(case_variant_pairs)} 個檔案僅本地與上游大小寫不一致"
            "（非缺漏，不建議補齊——若近期執行過大小寫修復，補齊會抵銷該修復）:",
            "yellow",
        )
        for upstream_rel, local_rel in case_variant_pairs:
            print_color(f"   ~ 上游: {upstream_rel}｜本地: {local_rel}")


def _list_base_files(temp_dir: Path, base_sha: str) -> set[str] | None:
    """列出 base_sha 版本下上游 repo 的全部檔案相對路徑（audit 刪除預測用）。

    base_sha 不可達（force-push / GC / partial clone 未抓到）時回傳 None。
    呼叫端必須將 None 視為「無法預測」並明示降級，不可誤用為空集合——
    空集合會使所有正向孤兒被判定為「從未存在於 base」，產生「0 個將被
    刪除」的假預覽，與本函式要修的缺陷同形。

    參數:
        temp_dir: 上游 repo clone 路徑
        base_sha: 待列出的 base commit SHA

    傳回:
        set[str] | None: base 版本下的相對路徑集合（forward slash），
        base 不可達或 ls-tree 失敗回 None
    """
    if not is_base_reachable(temp_dir, base_sha):
        return None
    result = run_git(
        ["ls-tree", "-r", "--name-only", "-z", base_sha], cwd=str(temp_dir)
    )
    if result.returncode != 0:
        return None
    return {entry for entry in result.stdout.split("\0") if entry}


def classify_orphans_by_base(
    orphans: list[str], base_files: set[str]
) -> tuple[list[str], list[str]]:
    """依正向孤兒是否曾存在於 base，分為「將被刪除」與「將保留」兩組。

    三方合併的刪除判定依 base：base 有、上游已刪、本地未改的檔案會套用
    刪除 delta。故曾存在於 base 的正向孤兒會被下次 pull 刪除；從未進入
    base 者屬本地特化，pull 不會動它。

    參數:
        orphans: compute_orphan_candidates 產出的正向孤兒相對路徑清單
        base_files: _list_base_files 產出的 base 版本相對路徑集合

    傳回:
        tuple[list[str], list[str]]: (將被刪除, 將保留)，皆已排序
    """
    will_delete = sorted(rel for rel in orphans if rel in base_files)
    will_keep = sorted(rel for rel in orphans if rel not in base_files)
    return will_delete, will_keep


def _classify_orphans_by_case(
    upstream_dir: Path, orphans: list[str]
) -> tuple[list[str], list[tuple[str, str]]]:
    """將正向孤兒候選依「上游是否存在僅大小寫不同的真實 dirent」分類。

    compute_orphan_candidates 的判準是逐字元集合差集（見該函式 docstring），
    故候選清單裡混有兩種完全不同的情況：本地檔真的不存在於上游
    （genuinely_orphan），以及上游其實有對應內容、只是檔名大小寫與本地不同
    （case_variant_pairs）。後者若比照前者建議手動移除，會刪除本地實際上與
    上游同名（僅大小寫不同）的正常檔案，屬本地內容遺失，與
    _classify_reverse_orphans_by_case 對稱（IMP-BAL-017）。

    呼叫時機要求：upstream_dir（上游 repo clone）須仍存在於磁碟——本函式以
    os.scandir 讀取真實 dirent，呼叫端不可在 clone 目錄已被清理（如
    shutil.rmtree）後才呼叫。

    只用 _find_case_variant_dirent（os.scandir 讀真實 dirent）判定，不使用
    Path.exists()，與三方合併路徑、反向孤兒分類共用同一組工具函式。

    參數:
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/），
            呼叫時必須仍存在於磁碟
        orphans: compute_orphan_candidates 的回傳清單

    傳回:
        tuple[list[str], list[tuple[str, str]]]:
          (genuinely_orphan, case_variant_pairs)
          genuinely_orphan: 上游同目錄內找不到任何大小寫變體的候選（真孤兒）
          case_variant_pairs: [(本地路徑, 上游真實 dirent 相對路徑)]
    """
    genuinely_orphan: list[str] = []
    case_variant_pairs: list[tuple[str, str]] = []
    for rel_str in orphans:
        rel_path = Path(rel_str)
        upstream_subdir = upstream_dir / rel_path.parent
        real_name = _find_case_variant_dirent(upstream_subdir, rel_path.name)
        if real_name is None:
            genuinely_orphan.append(rel_str)
        else:
            upstream_rel = str(rel_path.parent / real_name).replace("\\", "/")
            case_variant_pairs.append((rel_str, upstream_rel))
    return genuinely_orphan, case_variant_pairs


def _print_file_list(header: str, files: list[str], color: str, marker: str) -> None:
    """列印一組檔案清單：標題行 + 逐檔案帶前綴符號的明細行。

    供 _print_orphan_fallback / _print_orphan_split 共用，避免重複列印邏輯。
    """
    print_color(header, color)
    for rel in files:
        print_color(f"   {marker} {rel}")


def _print_orphan_fallback(orphans: list[str], base_sha: str | None) -> None:
    """base sha 缺失或不可達：明示無法預測刪除，降級為現行單一清單。

    禁止靜默降級——不得省略「無法預測」措辭，避免使用者誤讀為「已確認
    不會被刪除」（驗收條件之一）。
    """
    reason = (
        "base sha 缺失（sync-base.json 與舊位置 .sync-state.json 都沒有 last_synced_base_sha）"  # i18n-exempt
        if base_sha is None
        else f"base sha {base_sha} 在上游不可達"  # i18n-exempt
    )
    _print_file_list(
        f"   {len(orphans)} 個本地有上游無之檔（正向孤兒候選，"  # i18n-exempt
        f"{reason}，無法預測是否會被下次 pull 刪除）:",  # i18n-exempt
        orphans,
        "yellow",
        "!",
    )
    print_color(  # i18n-exempt
        "   沒有基準點，無法判定這些檔是否為本地特化。下次拉取走全量 overlay，"
        "未列入 sync-preserve.yaml 者，已追蹤的會轉存到 .sync-conflicts/，"
        "未追蹤的會被刪除。自建的檔請先列入 .claude/sync-preserve.yaml 再拉取；"
        "應清理的孤兒請手動移除。",
        "yellow",
    )


def _print_orphan_split(orphans: list[str], base_files: set[str]) -> None:
    """base sha 可達：依三方合併規則分「將被刪除」與「將保留」兩組列印。

    分組依據見 classify_orphans_by_base 函式實作與備註。
    """
    will_delete, will_keep = classify_orphans_by_base(orphans, base_files)
    if will_delete:
        _print_file_list(
            f"   {len(will_delete)} 個將被刪除（曾存在於 base，"  # i18n-exempt
            "下次 pull 三方合併會套用上游刪除 delta）:",  # i18n-exempt
            will_delete,
            "red",
            "!",
        )
    if will_keep:
        _print_file_list(
            f"   {len(will_keep)} 個將保留（從未存在於 base，屬本地特化）:",  # i18n-exempt
            will_keep,
            "yellow",
            "+",
        )
    print_color(  # i18n-exempt
        "   將被刪除者若非預期請於 pull 前手動處理；將保留者若為應清理的孤兒可手動移除。",
        "yellow",
    )


def _print_orphan_audit(
    upstream_dir: Path,
    orphans: list[str],
    base_sha: str | None,
    base_files: set[str] | None,
) -> None:
    """輸出正向孤兒稽核結果：先依大小寫分類，真孤兒分組措辭不變，
    大小寫變體改獨立區塊並明述不建議手動移除。

    大小寫變體判準與呈現對稱於 _print_reverse_orphans /
    _classify_reverse_orphans_by_case（見 _classify_orphans_by_case docstring，
    IMP-BAL-017）：本函式讀的是 compute_orphan_candidates 的逐字元集合差集
    結果，「孤兒」的結論對大小寫變體候選不成立——上游確有對應內容，只是
    檔名大小寫不同，若比照真孤兒建議手動移除，會刪除本地與上游同名（僅
    大小寫不同）的正常檔案。

    呼叫時機要求：upstream_dir（temp_dir clone）須仍存在於磁碟，大小寫變體
    判定需讀取其真實 dirent（見 _classify_orphans_by_case）。

    參數:
        upstream_dir: 上游 repo clone 路徑（其 root 對應本地 .claude/），
            呼叫時必須仍存在於磁碟
        orphans: 正向孤兒相對路徑清單（compute_orphan_candidates 原始輸出，
            尚未依大小寫分類）
        base_sha: 讀取自 sync-base.json 的 base commit SHA，缺失為 None
        base_files: base 版本檔案集合，base 缺失或不可達為 None
    """
    if not orphans:
        print_color("   無正向孤兒（本地 .claude/ 皆存在於上游 HEAD）", "green")  # i18n-exempt
        return
    genuinely_orphan, case_variant_pairs = _classify_orphans_by_case(
        upstream_dir, orphans
    )
    if genuinely_orphan:
        if base_files is None:
            _print_orphan_fallback(genuinely_orphan, base_sha)
        else:
            _print_orphan_split(genuinely_orphan, base_files)
    if case_variant_pairs:
        print_color(  # i18n-exempt
            f"   {len(case_variant_pairs)} 個檔案僅本地與上游大小寫不一致"
            "（非孤兒，不建議手動移除——若近期執行過大小寫修復，"
            "移除會抵銷該修復）:",
            "yellow",
        )
        for local_rel, upstream_rel in case_variant_pairs:
            print_color(f"   ~ 本地: {local_rel}｜上游: {upstream_rel}")


def detect_pending_case_renames(temp_dir: Path, base_sha: str) -> list[str]:
    """列出 base..HEAD 之間待套用的純大小寫改名，唯讀不套用（自檢用）。

    只呼叫 compute_upstream_delta + _detect_case_only_renames，不套用任何
    變更、不寫入本地檔案。回傳偵測到的新路徑（A 狀態）清單。

    涵蓋範圍（僅涵蓋此一項，非通用「同步刪除風險」全稽核）：

    涵蓋：base..upstream 之間 --no-renames 可偵測的純大小寫改名（內容不變、
    僅路徑大小寫不同的 D+A 配對）。apply_upstream_delta 已修復此路徑的套用
    邏輯，此函式回傳非空清單代表「下次 pull 會安全套用這些改名」，非「有
    刪除風險」——風險已在套用邏輯層消除，此處純粹提供變更可見度。

    不涵蓋：
      (a) cleanup_stale_files 全量 overlay 路徑的 index/disk/upstream 三方
          大小寫不一致風險（該路徑已由 _is_git_tracked 的大小寫不敏感
          fallback 機制與獨立回歸測試矩陣涵蓋，非本函式職責）；
      (b) 改名同時內容也變更的一般 rename（--no-renames 下退化為獨立
          D/A，不落在本函式「純大小寫」判定式範圍內，交由既有逐檔三方
          合併處理，不需要、也不會被本函式偵測）；
      (c) 目錄層級的大小寫改名（本函式僅比對檔案路徑字串，不展開目錄樹
          做遞迴比對）。

    參數:
        temp_dir: 上游 repo clone 路徑
        base_sha: base commit SHA

    傳回:
        list[str]: 偵測到的純大小寫改名新路徑（排序），無則為空清單
    """
    delta = compute_upstream_delta(temp_dir, base_sha)
    return sorted(_detect_case_only_renames(delta))


def run_audit() -> None:  # i18n-exempt
    """sync-pull --audit：唯讀稽核正反向孤兒候選（不動同步主流程）。

    clone 上游 → 計算正向孤兒（本地有上游無）與反向孤兒（上游有本地無）
    → 若 base sha 可達，依三方合併規則將正向孤兒分為「將被刪除」與
    「將保留」；base sha 缺失或不可達則明示無法預測刪除，降級為現行
    單一清單（不可讓空集合靜默通過造成假預覽）。另列出
    base..HEAD 之間待套用的純大小寫改名（資訊性，見
    detect_pending_case_renames 涵蓋範圍說明）。
    stdout 列出（非阻擋提醒）。不寫入任何本地檔，不更新 base SHA，純唯讀分支。
    """
    print_color("孤兒稽核：比對本地 .claude/ 與上游 HEAD...", "yellow")  # i18n-exempt
    project_root = find_project_root()
    claude_dir = project_root / ".claude"
    temp_dir = Path(tempfile.mkdtemp())
    try:
        clone_repo(temp_dir)
        preserve = load_preserve_list(claude_dir)
        orphans = compute_orphan_candidates(claude_dir, temp_dir, preserve)
        reverse_orphans = compute_reverse_orphan_candidates(
            claude_dir, temp_dir, preserve
        )
        base_sha = read_base_sha(claude_dir)
        base_files = _list_base_files(temp_dir, base_sha) if base_sha else None
        pending_renames = (
            detect_pending_case_renames(temp_dir, base_sha) if base_sha else []
        )
        # 大小寫變體分類需讀取 temp_dir 的真實 dirent（_classify_orphans_by_case），
        # 故列印須在 finally 清理 temp_dir 前完成，不可移到 try 區塊外。
        _print_orphan_audit(temp_dir, orphans, base_sha, base_files)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    if not reverse_orphans:
        print_color(  # i18n-exempt
            "   無反向孤兒（本地 .claude/ 涵蓋上游 HEAD 所有檔案）", "green"
        )
    else:
        _print_reverse_orphans(claude_dir, reverse_orphans)

    if pending_renames:
        print_color(  # i18n-exempt
            f"   {len(pending_renames)} 個待套用的純大小寫改名"
            "（下次 pull 會安全套用，資訊性列出）:",
            "yellow",
        )
        for rel in pending_renames:
            print_color(f"   ~ {rel}")
    print_color(  # i18n-exempt
        "   [自檢涵蓋範圍] 純大小寫改名項僅涵蓋 base..upstream 的路徑層純"
        "大小寫差異；不涵蓋 index/disk/upstream 三方大小寫不一致（已由"
        "_is_git_tracked fallback 涵蓋）、內容同時變更的改名、目錄層級改名。"
        "詳見 detect_pending_case_renames 文件字串。",
        "yellow",
    )


def verify_hook_imports(project_root: Path) -> int:
    """sync-pull 完成後執行 hook import 煙霧測試（issue #10 斷裂 4）。

    py_compile 只檢查語法不執行 import，consumer sync-pull 後若上游 lib 重構或
    新增 dependency 導致 runtime import 斷裂（ModuleNotFoundError），同步主流程
    全綠卻在 hook 實際觸發時才崩潰。本函式呼叫 scripts/test-hook-imports.sh
    對所有 hook 做 import-level 煙霧測試。

    腳本的失敗清單原本輸出至 stdout；本函式於非零 returncode 時將其轉發到
    stderr，使 sync-pull 的失敗訊號集中於 stderr 並回傳非零 exit code。

    腳本不存在 / 子進程無法執行（OSError / Timeout）時 log warning 並回 0，
    不阻擋同步主流程（同步本體已完成，驗證僅為後置安全網）。

    參數:
        project_root: 專案根目錄路徑

    傳回:
        test-hook-imports.sh 的 exit code（0=全通過或 graceful skip，非零=有失敗）
    """
    _UNVERIFIED_CHECKS.clear()
    script = project_root / ".claude" / HOOK_IMPORT_TEST_RELPATH
    if not script.exists():
        print_color(f"   hook import 驗證腳本不存在，跳過: {script}", "yellow")  # i18n-exempt
        return 0

    print_color("執行 hook import 煙霧測試（issue #10 runtime 驗證）...", "yellow")  # i18n-exempt
    try:
        result = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            timeout=HOOK_IMPORT_TEST_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        reason = (
            f"逾時（{HOOK_IMPORT_TEST_TIMEOUT_SECONDS} 秒）"
            if isinstance(exc, subprocess.TimeoutExpired)
            else f"無法執行（{exc}）"
        )
        # 結束碼維持 0（同步本體已完成），但 stderr 明示未驗證，不與通過同形
        sys.stderr.write(  # i18n-exempt
            f"\n[sync-pull] hook import 煙霧測試未驗證：{reason}。"
            "處置：手動執行 bash .claude/scripts/test-hook-imports.sh\n"
        )
        _UNVERIFIED_CHECKS.append("hook import 煙霧測試（逾時或無法執行）")
        return 0

    if result.returncode == 0:
        if HOOK_IMPORT_INCOMPLETE_MARKER in (result.stdout or ""):
            # 依賴環境建不起來（uv 不存在、離線）的 hook 無法判定：示警但不阻擋，
            # 且不可印「全數通過」，否則與真的通過同形
            sys.stderr.write("\n[sync-pull] hook import 煙霧測試未完整：部分 hook 無法判定\n")  # i18n-exempt
            sys.stderr.write(result.stdout)
            print_color("   hook import 煙霧測試未完整（見上方無法判定清單），未阻擋同步", "yellow")  # i18n-exempt
            _UNVERIFIED_CHECKS.append("hook import 煙霧測試（部分 hook 無法判定）")
            return 0
        print_color("   hook import 煙霧測試全數通過", "green")  # i18n-exempt
        return 0

    # 失敗：將腳本的失敗清單（stdout）與任何 stderr 轉發到 stderr
    sys.stderr.write("\n[sync-pull] hook import 驗證失敗：\n")  # i18n-exempt
    if result.stdout:
        sys.stderr.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    sys.stderr.write("\n")
    return result.returncode


def rebuild_local_hooks_from_registry(project_root: Path) -> str:
    """pull 收尾依專案 hook 清冊重建 settings.local.json 的 hooks 區段；回傳報告。

    失敗不改 pull 結束碼，但寫 stderr 並記日誌（品質基線規則 4）。
    """
    import logging

    logger = logging.getLogger("project-hook-registry-sync")
    try:
        report = project_hook_registry_sync(project_root, logger)
    except ImportError as e:
        report = f"[project-hook-registry-sync] 缺 pyyaml，未重建 settings.local.json：{e}"  # i18n-exempt
    except Exception as e:  # 重建失敗不中止 pull；錯誤以 stderr 呈現
        report = f"[project-hook-registry-sync] 重建 settings.local.json 失敗：{e}"  # i18n-exempt
    if report:
        # 用 info 而非 warning：pull 未設定 logging handler，warning 會經 lastResort 再印一次 stderr
        logger.info(report)
        sys.stderr.write(report + "\n")
    return report


def verify_local_settings_no_hooks(project_root: Path) -> None:
    """Post-sync 告警：settings.local.json 不該含 hook 註冊（framework issue #11）。

    註冊分流（與 sync-pull.md〈幽靈註冊處置〉一致）：框架 hook 由上游註冊於
    settings.json；專案自有 hook 寫進專案 hook 清冊（.claude/project-integration/
    hook-registry.yaml），由框架產生 settings.local.json 的註冊，清冊產生的條目
    不告警。其餘 local 註冊：settings.local.json 為 sync 排除檔（local-only），
    框架版本遷移 / relocate 無法觸及，殘留註冊 relocate 後成幽靈
    （ARCH-TUNL-001、PC-148）。本檢查於 sync-pull 完成後告警，
    warn-only 不阻擋同步——同步本體已完成，此為後置安全網，對齊 SessionStart
    find_local_hook_registrations 的偵測，補上「sync 端」的告警時機。

    讀檔 / 解析失敗時靜默跳過（後置安全網不應因 local 檔異常中斷同步收尾）。
    """
    local_path = project_root / ".claude" / "settings.local.json"
    if not local_path.is_file():
        return
    try:
        data = json.loads(local_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict) or not hooks:
        return
    # 專案 hook 清冊產生的條目合法，不示警；與 coverage check 用同一判定（lib.project_hook_registry）。
    # 清冊無法判定（無 pyyaml、格式錯誤）時回傳 None，照舊對全部條目示警並註明。
    legitimate = manifest_commands(project_root)
    unlisted_events = sorted({
        event
        for event, groups in hooks.items()
        if isinstance(groups, list)
        for group in groups
        if isinstance(group, dict)
        for hook in group.get("hooks", [])
        if isinstance(hook, dict) and hook.get("command") not in (legitimate or set())
    })
    if not unlisted_events:
        return
    events = ", ".join(unlisted_events)
    undetermined = "（專案 hook 清冊無法判定，全部列入）" if legitimate is None else ""  # i18n-exempt
    sys.stderr.write(
        f"\n[sync-pull] 警告：settings.local.json 含不在專案 hook 清冊的 hook 註冊{undetermined}（事件: {events}）。\n"  # i18n-exempt
    )
    advice = (
        "   框架 hook 應只註冊於 settings.json（PC-148 單一註冊來源）；"  # i18n-exempt
        "settings.local.json 為 sync 排除檔，殘留註冊 relocate 後會成幽靈。"  # i18n-exempt
        "處置：幽靈註冊執行 hook-registration-coverage-check.py --fix 清理；"  # i18n-exempt
        "框架 hook 上游已註冊者刪除 settings.local.json 的重複；"  # i18n-exempt
        "上游未註冊的框架 hook 回報 framework issue；"  # i18n-exempt
        "專案自有 hook 寫進 .claude/project-integration/hook-registry.yaml（見 sync-pull.md〈幽靈註冊處置〉）。"  # i18n-exempt
    )
    print_color(advice, "yellow")


# settings.json 中 hook command 字串萃取「.claude/ 之後腳本相對路徑」的正則。
# 容錯呼叫前綴（uv run --quiet / python3 等 shell 包裝）與 $CLAUDE_PROJECT_DIR
# 變數——這些前綴不影響「是哪支腳本」的身分，只影響「怎麼呼叫」。
_HOOK_CMD_SCRIPT_RE = re.compile(r"\.claude/([^\s'\"]+?\.py)")


def _collect_registered_hook_script_paths(settings_data: dict) -> set[str]:
    """從 settings.json 的 hooks 區塊萃取已註冊腳本的正規化路徑集合。

    去重 key 必須是腳本身分（如 `hooks/foo.py`），不能是完整 command 字串——
    同一腳本在 settings.json 可能同時以裸路徑與 `uv run --quiet` 前綴兩種形式
    存在，字串比對會把兩者判為不同項而重複登記，且登記與檢查用的是同一組
    字串，此類分裂無法自我發現（永遠自洽）。改用剝除呼叫前綴與
    $CLAUDE_PROJECT_DIR 變數後的腳本路徑作 key，才能正確辨識「同一腳本」。

    參數:
        settings_data: 已解析的 settings.json 內容

    傳回:
        set[str]: 正規化後的腳本相對路徑（如 `hooks/foo.py`、
        `skills/bar/hooks/baz.py`），不含呼叫前綴與 $CLAUDE_PROJECT_DIR 變數
    """
    paths: set[str] = set()
    for entries in settings_data.get("hooks", {}).values():
        for entry in entries:
            for hook in entry.get("hooks", []):
                match = _HOOK_CMD_SCRIPT_RE.search(hook.get("command", ""))
                if match:
                    paths.add(match.group(1))
    return paths


def _warn_missing_optional_dependency(  # i18n-exempt
    project_root: Path, func_name: str, module_name: str
) -> None:
    """降級路徑雙通道可觀測性：stderr 即時可見 + 檔案日誌持久化。

    Why：呼叫端因軟性依賴缺失而降級回傳 0 時，該回傳值與「無事可做」的
    正常結果不可區分，呼叫端與使用者皆無訊號可辨別是降級還是正常結果
    （observability-rules 規則 1 / quality-baseline 規則 4）。

    Action：僅補訊號，不改變降級行為本身（缺相依仍應跳過而非中止整個
    pull），故回傳值語意不變，本函式無回傳值。
    """
    message = (
        f"[sync-pull] {func_name} 降級：缺少 {module_name}，"
        f"已跳過 hook 自動登記（回傳 0，與「無 hook 需登記」的正常結果同值）\n"
    )
    sys.stderr.write(message)
    log_dir = project_root / ".claude" / "hook-logs" / "sync-claude-pull"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"sync-claude-pull-{time.strftime('%Y%m%d')}.log"
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] WARNING - {message}")
    except OSError:
        pass  # 日誌檔寫入失敗不可阻斷主流程；stderr 已提供即時訊號


def _warn_auto_register_skipped(rel_path: str, exc: Exception) -> None:  # i18n-exempt
    """auto_register 因讀取/解析失敗略過時，寫 stderr 指出失敗檔與例外摘要。"""
    summary = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    sys.stderr.write(
        f"[WARNING] auto_register 已略過：{rel_path} 讀取或解析失敗"
        f"（{type(exc).__name__}: {summary}）\n"
    )


def auto_register_hooks(project_root: Path) -> int:  # i18n-exempt
    """Post-sync: reconcile hook-registry.yaml into settings.json."""
    claude_dir = project_root / ".claude"
    registry_path = claude_dir / "config" / "hook-registry.yaml"
    settings_path = claude_dir / "settings.json"
    exclude_path = claude_dir / "hooks" / "hook-exclude-list.json"

    if not registry_path.is_file() or not settings_path.is_file():
        return 0
    if yaml is None:
        _warn_missing_optional_dependency(project_root, "auto_register_hooks", "pyyaml")
        return 0

    try:
        registry_data = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        _warn_auto_register_skipped(".claude/config/hook-registry.yaml", exc)
        return 0
    try:
        settings_data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _warn_auto_register_skipped(".claude/settings.json", exc)
        return 0

    excluded: set[str] = set()
    if exclude_path.is_file():
        try:
            exc_data = json.loads(exclude_path.read_text(encoding="utf-8"))
            excluded = set(exc_data.get("exclude", []))
        except (OSError, ValueError):
            pass

    listed_scripts = _listed_registry_scripts(registry_data, claude_dir, excluded)
    dispatch_scripts = _collect_registered_hook_script_paths(
        merge_dispatch_registry({}, project_root)
    )
    recorded = _load_auto_registered(claude_dir)

    # 收回在新增之前做：上游改名時舊註冊先移除，新路徑才不會與舊路徑並存。
    reclaimed = _reclaim_auto_registered(
        settings_data, recorded, listed_scripts, dispatch_scripts
    )
    kept_recorded = recorded - set(reclaimed)

    # 已登記 = settings.json 的註冊 + hook-dispatch-registry 的成員。
    # dispatch registry 的 hook 由 hook-dispatcher 以 --group 執行；再以獨立項目寫進
    # settings.json 時兩者 command 字串不同，Claude Code 不去重，每次事件執行兩次。
    # 併入只作判斷用，寫回的仍是未併入的 settings_data。registry 讀取失敗時
    # merge_dispatch_registry 已寫 stderr，此處退回只看 settings.json。
    registered_scripts = _collect_registered_hook_script_paths(
        merge_dispatch_registry(copy.deepcopy(settings_data), project_root)
    )

    added = 0
    added_commands: list[str] = []

    for filename, meta in (registry_data.get("hooks") or {}).items():
        if filename in excluded:
            continue
        if not (claude_dir / "hooks" / filename).is_file():
            continue
        if f"hooks/{filename}" in registered_scripts:
            continue
        # 一律帶 uv run --quiet 前綴（與 dispatch registry 併入時同一模板）：
        # 裸路徑由 OS 依可執行位元與 shebang 執行，可執行位遺失即不執行且無訊號
        cmd = COMMAND_TEMPLATE.format(path=f".claude/hooks/{filename}")
        event = meta.get("event", "")
        matcher = meta.get("matcher", "")
        timeout = meta.get("timeout")
        if not event:
            continue
        _insert_hook_into_settings(settings_data, event, matcher, cmd, timeout)
        added_commands.append(cmd)
        added += 1

    for key, meta in (registry_data.get("skill_hooks") or {}).items():
        parts = key.split("/", 1)
        if len(parts) != 2:
            continue
        skill_name, filename = parts
        if not (claude_dir / "skills" / skill_name / "hooks" / filename).is_file():
            continue
        if f"skills/{skill_name}/hooks/{filename}" in registered_scripts:
            continue
        cmd = COMMAND_TEMPLATE.format(
            path=f".claude/skills/{skill_name}/hooks/{filename}"
        )
        event = meta.get("event", "")
        matcher = meta.get("matcher", "")
        timeout = meta.get("timeout")
        if not event:
            continue
        _insert_hook_into_settings(settings_data, event, matcher, cmd, timeout)
        added_commands.append(cmd)
        added += 1

    if added > 0 or reclaimed:
        settings_path.write_text(
            json.dumps(settings_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if reclaimed:
        print_color(
            f"   收回 {len(reclaimed)} 筆先前自動登記、清冊已不列或已改由他處註冊的 hook:",  # i18n-exempt
            "yellow",
        )
        for cmd in reclaimed:
            print_color(f"     - {cmd}", "yellow")
    if added > 0:
        print_color(f"   auto-registered {added} hooks into settings.json", "green")  # i18n-exempt
    elif not reclaimed:
        print_color("   all hooks already registered", "green")  # i18n-exempt

    # 紀錄只留仍在 settings.json 的項目：使用者手動刪掉的 command 不再追蹤
    present = {
        hook.get("command", "")
        for entries in settings_data.get("hooks", {}).values()
        for entry in entries
        for hook in entry.get("hooks", [])
    }
    final_recorded = (kept_recorded | set(added_commands)) & present
    _save_auto_registered(claude_dir, final_recorded)
    _warn_unrecorded_dispatch_duplicates(settings_data, final_recorded, dispatch_scripts)

    return added


# .sync-state.json 中記錄 auto_register_hooks 寫進 settings.json 的 command 字串。
# 收回只對這份紀錄內的項目做：沒有紀錄的項目無法證明是本工具產生（可能是上游
# settings.json 原有或使用者手寫），一律不移除。
AUTO_REGISTERED_FIELD = "auto_registered_hook_commands"


def _load_auto_registered(claude_dir: Path) -> set[str]:
    """讀取先前 auto_register 寫入的 command 紀錄；無紀錄或格式不符回空集合。"""
    value = _load_sync_state(claude_dir).get(AUTO_REGISTERED_FIELD)
    if not isinstance(value, list):
        return set()
    return {item for item in value if isinstance(item, str)}


def _save_auto_registered(claude_dir: Path, commands: set[str]) -> None:
    """寫回 command 紀錄，保留 .sync-state.json 其他欄位。

    狀態檔存在但無法解析成 dict 時不寫入：_load_sync_state 對損毀檔回空 dict，
    此時寫回會把損毀檔整個覆寫，原有欄位（基準點等）無從人工救回。
    """
    state_file = claude_dir / SYNC_STATE_FILENAME
    if state_file.exists():
        try:
            parsed = json.loads(state_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            parsed = exc
        if not isinstance(parsed, dict):
            sys.stderr.write(
                f"[sync-pull] {state_file} 無法解析，未寫入 hook 自動登記紀錄"
                "（保留原檔供人工檢查；本次寫入的註冊下次 pull 不會被收回）\n"
            )
            return
    data = _load_sync_state(claude_dir)
    data[AUTO_REGISTERED_FIELD] = sorted(commands)
    _save_sync_state(claude_dir, data)


def _listed_registry_scripts(
    registry_data: dict, claude_dir: Path, excluded: set[str]
) -> set[str]:
    """hook-registry.yaml 目前列出、檔案存在、未被排除的腳本路徑（與新增判準同一組條件）。"""
    scripts: set[str] = set()
    for filename in (registry_data.get("hooks") or {}):
        if filename in excluded:
            continue
        if (claude_dir / "hooks" / filename).is_file():
            scripts.add(f"hooks/{filename}")
    for key in (registry_data.get("skill_hooks") or {}):
        parts = key.split("/", 1)
        if len(parts) != 2:
            continue
        rel = f"skills/{parts[0]}/hooks/{parts[1]}"
        if (claude_dir / rel).is_file():
            scripts.add(rel)
    return scripts


def _script_of(command: str) -> str | None:
    match = _HOOK_CMD_SCRIPT_RE.search(command)
    return match.group(1) if match else None


def _reclaim_auto_registered(
    settings_data: dict,
    recorded: set[str],
    listed_scripts: set[str],
    dispatch_scripts: set[str],
) -> list[str]:
    """從 settings_data 移除該收回的紀錄項，回傳被移除的 command（就地修改）。

    該收回：腳本已不在清冊（上游改名或移除），或已由 dispatch registry 執行，
    或 settings.json 另有不在紀錄內的項目註冊同一腳本（再留著會跑兩次）。
    """
    if not recorded:
        return []
    others: set[str] = set()
    for entries in settings_data.get("hooks", {}).values():
        for entry in entries:
            for hook in entry.get("hooks", []):
                command = hook.get("command", "")
                if command not in recorded:
                    script = _script_of(command)
                    if script:
                        others.add(script)

    def should_reclaim(command: str) -> bool:
        script = _script_of(command)
        if script is None:
            return False
        return (
            script not in listed_scripts
            or script in dispatch_scripts
            or script in others
        )

    reclaimed: list[str] = []
    hooks_section = settings_data.get("hooks", {})
    for event in list(hooks_section):
        kept_entries = []
        for entry in hooks_section[event]:
            kept_hooks = []
            for hook in entry.get("hooks", []):
                command = hook.get("command", "")
                if command in recorded and should_reclaim(command):
                    reclaimed.append(command)
                else:
                    kept_hooks.append(hook)
            if kept_hooks or not entry.get("hooks"):
                entry["hooks"] = kept_hooks
                kept_entries.append(entry)
        if kept_entries:
            hooks_section[event] = kept_entries
        else:
            del hooks_section[event]
    return reclaimed


def _warn_unrecorded_dispatch_duplicates(
    settings_data: dict, recorded: set[str], dispatch_scripts: set[str]
) -> None:
    """沒有紀錄、但腳本已由 dispatch registry 執行的 settings.json 項目：只警告不移除。

    典型來源是 dispatch registry 成員在去重修正前被自動登記進 settings.json，
    當時沒有寫入紀錄，無法證明是本工具產生，故列出移除方法交 consumer 自行處理。
    """
    duplicates: list[tuple[str, str, str]] = []
    for event, entries in settings_data.get("hooks", {}).items():
        for entry in entries:
            for hook in entry.get("hooks", []):
                command = hook.get("command", "")
                if command in recorded:
                    continue
                if _script_of(command) in dispatch_scripts:
                    duplicates.append((event, entry.get("matcher", ""), command))
    if not duplicates:
        return
    print_color(
        f"   警告: settings.json 有 {len(duplicates)} 筆 hook 也由 hook-dispatch-registry 執行，"  # i18n-exempt
        "每次事件會執行兩次（未自動移除：沒有自動登記紀錄，無法確認不是手動加入）:",  # i18n-exempt
        "yellow",
    )
    for event, matcher, command in duplicates:
        print_color(
            f"     - .claude/settings.json → hooks.{event}（matcher: {matcher or '（無）'}）: {command}",  # i18n-exempt
            "yellow",
        )
    print_color(
        "   處置：確認不是刻意保留後，從上列區段的 hooks 陣列刪除該筆 command 物件；"  # i18n-exempt
        "該 hook 仍會由 hook-dispatcher 執行。",  # i18n-exempt
        "yellow",
    )


def _insert_hook_into_settings(  # i18n-exempt
    settings_data: dict, event: str, matcher: str, cmd: str, timeout: int | None
) -> None:
    hooks_section = settings_data.setdefault("hooks", {})
    event_entries = hooks_section.setdefault(event, [])

    target = None
    for entry in event_entries:
        if entry.get("matcher", "") == matcher:
            target = entry
            break

    if target is None:
        target = {"hooks": []}
        if matcher:
            target["matcher"] = matcher
        event_entries.append(target)

    hook_entry: dict = {"type": "command", "command": cmd}
    if timeout:
        hook_entry["timeout"] = timeout
    target["hooks"].append(hook_entry)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """以 argparse 解析命令列參數（PC-V1-001 / IMP-BAL-002 同家族防護）。

    Why：舊版手動 argv 比對（`if "--audit" in argv` / `if "--bump" in argv`）
    對 `--help` 與未知旗標 fail-open，兩者皆會落入正常同步主流程，觸發真實
    不可逆 pull（PM 於 ccsession worktree 實測：`--help` 未印用法，直接輸出
    「開始從獨立 repo 拉取 .claude 更新...」，clone / 套 delta / 寫 base SHA
    皆會執行，僅因當次工作區有未提交變更觸發前置檢查才停下）。與 push 端
    v1.48.6 誤推（PC-V1-001）同家族根因，push 端已用 argparse 防護
    （`sync-claude-push.py::parse_args`），pull 端此前未套用。

    Consequence：缺此防護時，使用者敲 `sync-pull --help` 期望看用法，實際
    觸發一次真實 clone + delta 套用 + base SHA 寫入的不可逆同步。

    Action：main 改呼叫本函式取結構化參數；`--help`（exit 0）/ 未知旗標
    （exit 2）皆在解析階段中止，不進入 clone。

    參數:
        argv: 不含程式名的參數列（通常為 `sys.argv[1:]`）

    傳回:
        argparse.Namespace: 含
          - audit（bool）：`--audit` 是否出現
          - bump：`_BUMP_NOT_SET`（完全未帶 `--bump`）/ `None`（帶 `--bump`
            但無版本值，代表 latest）/ 版本字串（帶 `--bump <版本>`）

    例外:
        SystemExit: `--help`（code 0）或未知旗標 / 參數錯誤（code 2）時由
            argparse 拋出，呼叫端不應吞掉，使其終止於解析階段不觸發同步。
    """
    parser = argparse.ArgumentParser(
        prog="sync-pull",
        description="從獨立框架 repo 拉取 .claude 更新",  # i18n-exempt
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="唯讀孤兒稽核（列本地有上游無之檔），不執行同步主流程",  # i18n-exempt
    )
    parser.add_argument(
        "--bump",
        nargs="?",
        const=None,
        default=_BUMP_NOT_SET,
        metavar="版本",  # i18n-exempt
        help="更新 pinned_version 後重跑同步。無參數 bump 至 latest；帶版本（如 v1.2.0）pin 至該版",  # i18n-exempt
    )
    parser.add_argument(
        "--resolve-done",
        action="store_true",
        help="衝突解完後確認：無殘留標記才把 pending base 升為 base（不 clone、不同步）",  # i18n-exempt
    )
    parser.add_argument(
        "--confirm-overlay",
        nargs="?",
        const=True,
        default=False,
        metavar="SHA",
        help=(  # i18n-exempt
            "全量 overlay 已在呼叫端確認，套用時不再以 y/N 詢問（非互動環境必帶）。"
            "可帶 dry-run 印出的 target SHA：與實際上游 commit 不符即中止（結束碼 10）；"
            "不帶 SHA 則不綁定"
        ),
    )
    args = parser.parse_args(argv)
    if args.resolve_done and (args.audit or args.bump is not _BUMP_NOT_SET):
        parser.error("--resolve-done 不可與 --audit 或 --bump 併用")  # i18n-exempt
    return args


def main() -> None:
    """同步 .claude 配置從獨立 repo。

    主要流程：
    1. 找出專案根目錄
    2. 驗證環境和本地狀態
    3. 克隆遠端 repo 並執行備份同步
    4. 完成同步（更新模板、清理、輸出結果）

    旗標：
        --audit         唯讀孤兒稽核（列本地有上游無之檔），不執行同步主流程。
        --bump [版本]   更新 sync-base.json 的 pinned_version 後重跑同步。
                        無參數 = bump 至 latest；帶版本（如 v1.2.0）= pin 至該版。
        --resolve-done  衝突解完後確認：同步範圍內無殘留標記才把 pending base
                        升為 base；有殘留即拒絕（exit 1）並列出檔名。

    參數解析改用 argparse：--help 印用法後 exit 0、未知旗標
    exit 2，兩者皆在解析階段中止，不落入下方同步主流程（PC-V1-001 /
    IMP-BAL-002 同家族防護，詳見 parse_args docstring）。
    """
    args = parse_args(sys.argv[1:])

    if args.resolve_done:
        sys.exit(resolve_done(find_project_root() / ".claude"))

    if args.audit:
        run_audit()
        return

    # --bump [版本]：不在此寫 pin；bump 目標往下傳，環境檢查與 tag 解析成功後
    # 才由 _sync_with_backup 寫入（失敗時狀態檔不變）。

    print_color("開始從獨立 repo 拉取 .claude 更新...")

    project_root = find_project_root()
    _validate_environment(project_root)

    # 偵測前次 pull 的衝突殘留（在本次新衝突寫入前列出，避免新舊混雜）
    warn_conflict_residue(project_root / ".claude")
    # 前次衝突輪留下未確認的 pending base 時提示先 --resolve-done（不阻擋）
    warn_pending_base(project_root / ".claude")

    try:
        temp_dir, backup_dir = _clone_and_backup(
            project_root,
            confirm_overlay=args.confirm_overlay,
            bump_target=args.bump,
        )
        _complete_sync(temp_dir, project_root, backup_dir)
    except subprocess.TimeoutExpired:
        print_color(f"git clone 超時（{GIT_CLONE_TIMEOUT_SECONDS} 秒），請檢查網路連線", "red")  # i18n-exempt
        sys.exit(1)
    except ScriptUpgradeRerun as rerun:
        sys.exit(_rerun_with_upstream_script(rerun, project_root))
    except SyncAborted as aborted:
        if aborted.reason == SyncAborted.SHA_MISMATCH:
            print_color("拉取已中止：--confirm-overlay 綁定的上游 commit 與本次實際 target 不符（上游在兩次執行間有新提交）。", "red")  # i18n-exempt
            print_color(f"新的 target SHA: {aborted.target_sha}；上方為依新 target 重算的 dry-run 清單。", "red")  # i18n-exempt
            print_color("未更新 .claude、未寫入基準點、未執行模板更新。", "red")  # i18n-exempt
            print_color("處置：確認新清單後，以 --confirm-overlay <新 SHA> 重跑。", "red")  # i18n-exempt
        elif aborted.reason == SyncAborted.NON_INTERACTIVE:
            print_color("拉取已中止：全量 overlay 需要確認，但 stdin 不是互動終端機，無法詢問 y/N。", "red")  # i18n-exempt
            print_color("未更新 .claude、未寫入基準點、未執行模板更新。", "red")  # i18n-exempt
            print_color("處置：確認要套用時加上 --confirm-overlay 重跑；或在可互動的終端機重跑並回答 y。", "red")  # i18n-exempt
        else:
            print_color("拉取已中止：全量 overlay 未獲確認（回答非 y，或 stdin 為 EOF）。", "red")  # i18n-exempt
            print_color("未更新 .claude、未寫入基準點、未執行模板更新。", "red")  # i18n-exempt
            print_color("處置：在可互動的終端機重跑並回答 y，或先建立基準點後再拉取。", "red")  # i18n-exempt
        print_color(f"備份位置: {aborted.backup_dir}", "yellow")  # i18n-exempt
        sys.exit(
            EXIT_CONFIRM_REQUIRED
            if aborted.reason in (SyncAborted.NON_INTERACTIVE, SyncAborted.SHA_MISMATCH)
            else 1
        )
    except BaseBlobReadError as blob_error:
        # fail-loud 但不印 traceback：訊息已含處置；變更已於 apply 階段回滾
        print_color(str(blob_error), "red")
        sys.stderr.write(f"[sync-pull] 中止：{blob_error}\n")
        sys.exit(1)

    # post-sync: hook-registry.yaml -> settings.json auto-registration
    print_color("Hook 自動登記...")  # i18n-exempt
    auto_register_hooks(project_root)

    # post-sync: 專案 hook 清冊 -> settings.local.json（與 SessionStart 共用同一函式）
    rebuild_local_hooks_from_registry(project_root)

    # post-sync 安全網：settings.local.json 不該含 hook（issue #11，warn-only）
    verify_local_settings_no_hooks(project_root)

    # post-sync runtime 驗證：偵測 py_compile 無法捕捉的 import 斷裂（issue #10）
    import_rc = verify_hook_imports(project_root)
    if import_rc != 0:
        sys.exit(import_rc)

    marker_rc = check_conflict_marker_residue(project_root / ".claude")
    if marker_rc != 0:
        sys.exit(marker_rc)

    report_unverified_summary()
    report_upstream_status_summary()


def collect_upstream_status_summary(temp_dir: Path, project_root: Path) -> None:
    """clone 目錄刪除前，比對本地與上游 error-patterns，結果暫存供結尾摘要印出。

    判定邏輯在 error-pattern skill 的 upstream_status.py；只讀本地與已 clone 的
    上游樹，不新增網路讀取。skill 檔缺失或比對失敗時寫 stderr 並略過（摘要不影響 exit code）。
    """
    _UPSTREAM_STATUS_LINES.clear()
    lib_path = project_root / ".claude/skills/error-pattern/lib/upstream_status.py"
    try:
        spec = importlib.util.spec_from_file_location("upstream_status", lib_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        status = module.classify(
            project_root / ".claude/error-patterns",
            temp_dir / ".claude/error-patterns",
        )
        _UPSTREAM_STATUS_LINES.extend(module.format_summary_lines(status))
    except Exception as exc:  # 摘要為輔助資訊，失敗不阻擋同步，但必須可見
        sys.stderr.write(f"[sync-pull] error-pattern 上游狀態比對略過：{exc}\n")  # i18n-exempt


def report_upstream_status_summary() -> None:
    """於 stderr 末段印出待回報 error-pattern 摘要（無項目則不印）。"""
    for line in _UPSTREAM_STATUS_LINES:
        sys.stderr.write(f"[sync-pull] {line}\n")  # i18n-exempt


def report_unverified_summary() -> None:
    """post-sync 檢查全部跑完後，若有未驗證項目，於 stderr 末段印一行摘要。"""
    if not _UNVERIFIED_CHECKS:
        return
    sys.stderr.write(  # i18n-exempt
        "[sync-pull] 未驗證項目：" + "、".join(_UNVERIFIED_CHECKS) + "\n"
    )


def check_conflict_marker_residue(claude_dir: Path) -> int:
    """pull 收尾安全網：同步範圍內正式檔殘留未解三方合併標記即判定 pull 失敗。

    不只靠 apply_upstream_delta 的 conflicts 清單自我回報（該清單無法涵蓋人工
    手動合併階段誤把標記寫回正式檔的情境）。命中即 stderr 列出檔名並回傳 1，
    stderr 與結束碼兩個管道同時給出訊號。掃描範圍限 pull 同步範圍，
    hook-logs 等非同步範圍檔案不影響結束碼（tarrragon/claude#88）。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        int: 0 表示無殘留；1 表示有殘留（已寫 stderr）
    """
    marker_hits = scan_conflict_marker_residue(claude_dir)
    if not marker_hits:
        return 0
    sys.stderr.write(
        f"[sync-pull] 偵測到 {len(marker_hits)} 個正式檔殘留未解三方合併"
        "衝突標記，pull 判定失敗；請依 .claude/commands/sync-pull.md"
        "「衝突解決決策表」逐一處理後再次確認:\n"
    )
    for hit in marker_hits:
        sys.stderr.write(f"  - {hit}\n")
    return 1


if __name__ == "__main__":
    try:
        main()
    except PreserveParseError as preserve_error:
        # fail-loud 但不印 traceback：可讀訊息 + 非 0 結束碼，避免關閉 preserve 保護
        sys.stderr.write(f"[sync-pull] 中止：{preserve_error}\n")
        sys.exit(1)
