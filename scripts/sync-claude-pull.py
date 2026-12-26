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
import filecmp
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

# 排除分類與 should_exclude 由 SSOT manifest 統一提供（ARCH-020）。
# pull 端的三方合併用 should_exclude 過濾 LOCAL_ONLY / 憑證檔，避免本地 runtime
# state 被遠端 delta 蓋掉，與 push/status 端共用同一判定避免漂移。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.sync_exclude_manifest import (  # noqa: E402,F401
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
from lib.sync_conflict_residue import (  # noqa: E402,F401
    REMOTE_ONLY,
    SYNC_CONFLICTS_DIR,
    detect_conflict_residue,
    is_outside_pull_scope,
    scan_conflict_marker_residue,
)
from lib.skill_version_diff import (  # noqa: E402,F401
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
from lib.sync_base_store import (  # noqa: E402,F401
    BASE_ACQUIRED_HEAD_FIELD,
    BASE_SHA_FIELD,
    PINNED_VERSION_FIELD,
    read_sync_base_field,
    write_sync_base_field,
)
from lib.hook_registry import COMMAND_TEMPLATE, merge_dispatch_registry  # noqa: E402,F401
from lib.project_hook_registry import manifest_commands, sync as project_hook_registry_sync  # noqa: E402,F401
# 拆分自本檔的六個 sync_pull_* 模組；本檔頂層 re-import 所有搬走的名稱，
# 供 main 協調層與以本檔為命名空間的測試取用。
# base 與 pin 存在入版控的 sync-base.json（讀寫入口見 lib/sync_base_store.py，
# 與 push/status 共用），其狀態操作在 sync_pull_state。
from lib.sync_pull_preserve import (  # noqa: E402,F401
    PreserveParseError,
    load_preserve_list,
)
from lib.sync_pull_merge import (  # noqa: E402,F401
    BaseBlobReadError,
    FROZEN_PC_DUPLICATES,
    GIT_CLONE_TIMEOUT_SECONDS,
    GIT_HTTP_LOW_SPEED_LIMIT_BYTES,
    GIT_HTTP_LOW_SPEED_TIME_SECONDS,
    OVERRIDE_MARKER,
    PRESERVE_DELTA_LABELS,
    PendingBaseBlobReadError,
    REPO_URL,
    VERSION_FILES_TAKE_UPSTREAM,
    _CHANGELOG_VERSION_RE,
    _CLONE_CORRUPTION_MARKERS,
    _OVERRIDE_SKIPPED,
    _PC_FILENAME_RE,
    _PROVENANCE_UPSTREAM_RE,
    _SKILL_MD_FILENAME,
    _re,
    _address_path,
    _align_skill_version_addresses,
    _apply_case_rename_pair,
    _apply_renumbered_pc,
    _atomic_remove,
    _atomic_write,
    _build_provenance_note,
    _detect_case_only_renames,
    _disable_auto_gc,
    _ensure_conflicts_dir,
    _find_case_variant_dirent,
    _git_merge_three_files,
    _is_clone_corruption,
    _is_crlf_checkout,
    _is_overridden_skill,
    _local_ever_had_path,
    _merge_normalized,
    _next_available_pc_number,
    _read_upstream_blob,
    _rel_under_claude,
    _renumber_pc_content,
    _report_preserve_skipped,
    _resolve_skill_metadata_version_conflict,
    _rewrite_version_address,
    _rollback,
    _semver_key,
    apply_upstream_delta,
    build_local_pc_index,
    clone_repo,
    compute_upstream_delta,
    find_project_root,
    parse_pc_filename,
    print_color,
    resolve_pc_collision,
    run_git,
    three_way_merge_file,
)
from lib.sync_pull_state import (  # noqa: E402,F401
    PENDING_BASE_SHA_FIELD,
    PENDING_DELTA_FILES_FIELD,
    PIN_LATEST,
    SYNC_STATE_FILENAME,
    _BUMP_NOT_SET,
    _load_sync_state,
    _pending_round_delta_files,
    _save_sync_state,
    is_base_reachable,
    read_base_sha,
    read_pending_base_sha,
    read_pinned_version,
    resolve_done,
    resolve_target_ref,
    update_pinned_version,
    warn_pending_base,
    write_base_sha,
    write_pending_base_sha,
)
from lib.sync_pull_overlay import (  # noqa: E402,F401
    BACKUP_IGNORE_PATTERNS,
    EMPTY_DIR_SUFFIX,
    MAX_CHANGED_FILES_DISPLAY,
    MIN_BOUND_SHA_LENGTH,
    SKIP_DURING_SYNC,
    SyncAborted,
    _LARGE_FILE_THRESHOLD,
    _claude_root_of,
    _confirm_full_overlay,
    _files_differ,
    _git_tracked_644_paths,
    _is_git_tracked,
    _is_intentionally_deleted,
    _make_should_exclude_ignore,
    _report_override_skipped,
    _reset_override_skipped,
    _sha_matches,
    _should_skip_sync_item,
    _write_overlay_list_file,
    OVERLAY_LIST_FILE_NAME,
    backup_claude_dir,
    cleanup_stale_files,
    collect_remote_files,
    detect_changed_packages,
    preview_overlay_changes,
    reconcile_declared_deletions,
    restore_executable_bits,
    should_use_full_overlay,
    sync_directory,
)
from lib.sync_pull_hooks import (  # noqa: E402,F401
    AUTO_REGISTERED_FIELD,
    HOOK_IMPORT_INCOMPLETE_MARKER,
    HOOK_IMPORT_TEST_RELPATH,
    HOOK_IMPORT_TEST_TIMEOUT_SECONDS,
    _HOOK_CMD_SCRIPT_RE,
    _UNVERIFIED_CHECKS,
    _collect_registered_hook_script_paths,
    _insert_hook_into_settings,
    _listed_registry_scripts,
    _load_auto_registered,
    _reclaim_auto_registered,
    _save_auto_registered,
    _script_of,
    _warn_auto_register_skipped,
    _warn_missing_optional_dependency,
    _warn_unrecorded_dispatch_duplicates,
    auto_register_hooks,
    rebuild_local_hooks_from_registry,
    verify_hook_imports,
    verify_local_settings_no_hooks,
)
from lib.sync_pull_audit import (  # noqa: E402,F401
    _classify_orphans_by_case,
    _classify_reverse_orphans_by_case,
    _list_base_files,
    _print_file_list,
    _print_orphan_audit,
    _print_orphan_fallback,
    _print_orphan_split,
    _print_reverse_orphans,
    _settings_registered_scripts,
    classify_orphans_by_base,
    compute_orphan_candidates,
    compute_reverse_orphan_candidates,
    detect_pending_case_renames,
    detect_upstream_renames,
    run_audit,
    warn_conflict_residue,
    warn_upstream_deleted_residue,
)

# skill-sync 是零框架依賴的獨立 uv 套件，未安裝為本腳本的 import 路徑；以 sys.path
# 取用其 public API（與 sync-claude-push.py 對稱）。report_skill_repo_drift 內部
# 延遲 import skill_sync.cli，須在呼叫前確保此路徑已在 sys.path（ARCH-BAL-016：
# pull 端若各自重寫取檔與 repo 來源會與 push 端比對不同的遠端）。
sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "skills" / "skill-sync")
)

# 全量 overlay 等待確認而中止（SyncAborted.NON_INTERACTIVE）的專屬結束碼。
# 避開 0（成功）、1（其他中止與使用者回答 N）、2（argparse 參數錯誤）；
# /sync-pull 判斷表依此碼進入確認步驟，--confirm-overlay 後續相關檢查可沿用。
EXIT_CONFIRM_REQUIRED = 10
_UPSTREAM_STATUS_LINES: list[str] = []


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
    # autocrlf 檢出（#166）：與三方合併相同，比對前本地 CRLF 轉 LF（base 另行檢查）
    if _is_crlf_checkout(local_bytes, None, upstream_bytes):
        local_bytes = local_bytes.replace(b"\r\n", b"\n")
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


class BackupFailed(Exception):
    """建立備份失敗（磁碟空間不足等）；main 據此印原因與處置後以 1 結束。

    temp_root 是備份所在的系統暫存目錄，cause 是原始例外。
    """

    def __init__(self, temp_root: Path, cause: OSError) -> None:
        super().__init__(str(cause))
        self.temp_root = temp_root
        self.cause = cause


def _discard_backup(backup_dir: Path) -> None:
    """刪除備份內容，保留 backup_dir 內的 dry-run 清單檔。"""
    shutil.rmtree(backup_dir / ".claude", ignore_errors=True)
    (backup_dir / "FLUTTER.md").unlink(missing_ok=True)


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
    flutter_md = project_root / "FLUTTER.md"
    try:
        backup_claude_dir(claude_dir, backup_dir / ".claude")
        if flutter_md.exists():
            shutil.copy2(flutter_md, backup_dir / "FLUTTER.md")
    except OSError as err:  # 含 shutil.Error
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise BackupFailed(backup_dir.parent, err) from err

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
    except BaseException:
        shutil.rmtree(temp_dir, ignore_errors=True)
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


def _run_git(root: Path, *args: str, input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    """在 root 執行 git（bytes 輸出），不拋例外，由呼叫端判讀 returncode。"""
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, input=input_bytes)


def _git_text(root: Path, *args: str) -> str:
    return _run_git(root, *args).stdout.decode("utf-8", "replace").strip()


_CLAUDE_DELTA_PATHSPEC = (".claude", ":(exclude).claude/.sync-conflicts")


def _nul_paths(output: bytes) -> list[bytes]:
    return [p for p in output.split(b"\0") if p]


def _list_unstaged_claude_delta(root: Path) -> list[bytes]:
    """列出 .claude/ 下尚未暫存的 delta 路徑（含修改、刪除、新增）。"""
    return _nul_paths(_run_git(
        root, "ls-files", "-z", "-m", "-d", "-o", "--exclude-standard",
        "--", *_CLAUDE_DELTA_PATHSPEC,
    ).stdout)


def _list_staged_paths(root: Path, *pathspec: str) -> list[bytes]:
    """列出 index 相對 HEAD 有變更的路徑（含已暫存刪除）。"""
    return _nul_paths(_run_git(
        root, "diff", "--cached", "--name-only", "-z", "--no-renames", "--", *pathspec,
    ).stdout)


def _list_claude_delta(root: Path) -> list[bytes]:
    """列出 .claude/ 下本次 pull 的 delta 路徑（已暫存與未暫存的聯集）。"""
    staged = _list_staged_paths(root, *_CLAUDE_DELTA_PATHSPEC)
    return sorted(set(_list_unstaged_claude_delta(root)) | set(staged))


def commit_delta(project_root: Path, short_sha: str) -> int:
    """在 consumer main 提交含 core .py 的 pull delta（issue #168）。

    Why：主 checkout 守衛拒絕 main 上的 core .py 一般提交；合併提交
    （MERGE_HEAD 存在）是守衛既有豁免。流程：暫時 worktree 以 apply --index
    落地 delta 並提交 -> 主 checkout stash delta -> merge --no-ff -> 核對三方
    tree 一致才清理。
    Consequence：任一步失敗即停手保留 stash／worktree／分支並回報，不丟 delta。
    Action：成功傳回 0；失敗傳回 1，訊息含現場位置。
    """
    root = project_root

    def fail(msg: str) -> int:
        print_color(f"commit-delta 中止：{msg}", "red")  # i18n-exempt
        return 1

    # 同步提交的 patch 取自整個 index，.claude/ 以外的暫存內容會一併帶入
    outside = _list_staged_paths(root, ":/", ":(exclude).claude")
    if outside:
        listed = "\n".join(f"  {p.decode('utf-8', 'replace')}" for p in outside)
        return fail(  # i18n-exempt
            f"index 有 .claude/ 以外的暫存變更，請先提交或取消暫存後重跑：\n{listed}"
        )

    if not _list_claude_delta(root):
        print_color("沒有 .claude/ 下的 delta，無需提交")  # i18n-exempt
        return 0

    # 只 add 未暫存部分：已暫存刪除的路徑不存在於工作區與 index，add 會失敗
    unstaged = _list_unstaged_claude_delta(root)
    if unstaged and _run_git(
        root, "add", "--pathspec-from-file=-", "--pathspec-file-nul",
        input_bytes=b"\0".join(sorted(set(unstaged))),
    ).returncode:
        return fail("git add 失敗")  # i18n-exempt
    patch = _run_git(root, "diff", "--cached", "--binary").stdout
    staged_tree = _git_text(root, "write-tree")
    branch = f"chore/sync-{short_sha}"
    wt_dir = Path(tempfile.mkdtemp(prefix="sync-commit-delta-"))
    wt = wt_dir / "wt"
    msg = f"chore(sync): pull .claude 更新（上游 {short_sha}）"  # i18n-exempt

    if _run_git(root, "worktree", "add", "-q", "-b", branch, str(wt), "HEAD").returncode:
        _run_git(root, "reset", "-q")
        shutil.rmtree(wt_dir, ignore_errors=True)
        return fail(f"建立 worktree/分支 {branch} 失敗（分支已存在？）")  # i18n-exempt
    if _run_git(wt, "apply", "--index", "--binary", input_bytes=patch).returncode:
        return fail(f"worktree 套用 delta 失敗，現場保留：{wt}")  # i18n-exempt
    if _git_text(wt, "write-tree") != staged_tree:
        return fail(f"worktree tree 與 delta tree 不一致，現場保留：{wt}")  # i18n-exempt
    if _run_git(wt, "commit", "-q", "-m", msg).returncode:
        return fail(f"worktree 提交失敗，現場保留：{wt}")  # i18n-exempt

    stash = _run_git(root, "stash", "push", "-q", "--include-untracked", "--", ".claude")
    if stash.returncode:
        return fail(f"stash delta 失敗，現場保留：{wt}")  # i18n-exempt
    stash_index_tree = _git_text(root, "rev-parse", "stash@{0}^2^{tree}")
    merge = _run_git(root, "merge", "--no-ff", "-q", "-m", msg, branch)
    if merge.returncode:
        return fail(  # i18n-exempt
            "merge 失敗；delta 仍在 stash@{0}，請 git merge --abort 後處理。"
            + merge.stderr.decode("utf-8", "replace")
        )
    head_tree = _git_text(root, "rev-parse", "HEAD^{tree}")
    wt_tree = _git_text(wt, "rev-parse", "HEAD^{tree}")
    if not (head_tree == wt_tree == stash_index_tree):
        return fail("HEAD／worktree／stash 三方 tree 不一致，保留 stash 與 worktree 供核對")  # i18n-exempt

    _run_git(root, "stash", "drop", "-q")
    _run_git(root, "worktree", "remove", "--force", str(wt))
    _run_git(root, "branch", "-q", "-d", branch)
    shutil.rmtree(wt_dir, ignore_errors=True)
    print_color(f"delta 已以合併提交落地：{msg}", "green")  # i18n-exempt
    return 0


def _commit_delta_short_sha(project_root: Path) -> str:
    """提交訊息用的上游 short sha：取 sync-base.json 的基準點，缺值用 unknown。"""
    base = read_base_sha(project_root / ".claude")
    return base[:7] if base else "unknown"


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
    parser.add_argument(
        "--commit-delta",
        action="store_true",
        help="在 main 以暫時 worktree + 合併提交落地 .claude/ delta（含 core .py；不 clone、不同步）",  # i18n-exempt
    )
    args = parser.parse_args(argv)
    if args.commit_delta and (args.audit or args.resolve_done or args.bump is not _BUMP_NOT_SET):
        parser.error("--commit-delta 不可與其他模式旗標併用")  # i18n-exempt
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

    if args.commit_delta:
        root = find_project_root()
        sys.exit(commit_delta(root, _commit_delta_short_sha(root)))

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
        _discard_backup(aborted.backup_dir)
        print_color(f"完整清單檔: {aborted.backup_dir / OVERLAY_LIST_FILE_NAME}（備份已刪除）", "yellow")  # i18n-exempt
        sys.exit(
            EXIT_CONFIRM_REQUIRED
            if aborted.reason in (SyncAborted.NON_INTERACTIVE, SyncAborted.SHA_MISMATCH)
            else 1
        )
    except BackupFailed as failed:
        cause = failed.cause
        first = cause.args[0][0] if isinstance(cause, shutil.Error) and cause.args and cause.args[0] else cause
        print_color(f"拉取已中止：備份 .claude 失敗（{first}）", "red")  # i18n-exempt
        print_color(".claude/ 未改動，不完整的備份已刪除。", "red")
        print_color(f"處置：清出 {failed.temp_root} 的空間，或把 TMPDIR、TEMP、TMP 指到空間足夠的磁碟後重跑。", "red")
        sys.exit(1)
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

    record_missing_pyyaml_unverified()
    report_unverified_summary()
    report_upstream_status_summary()


def record_missing_pyyaml_unverified() -> None:
    """缺 pyyaml 時 hook 自動登記被跳過（結束碼仍 0），列入結尾未驗證摘要。

    須在 verify_hook_imports 之後呼叫：該函式開頭會清空 _UNVERIFIED_CHECKS。
    """
    if yaml is None:
        _UNVERIFIED_CHECKS.append("hook 自動登記（缺 pyyaml，已跳過）")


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
            temp_dir / "error-patterns",  # clone 根即 .claude 內容根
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
