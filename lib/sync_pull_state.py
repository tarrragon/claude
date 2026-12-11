"""base / pending / pin 狀態讀寫與目標 ref 解析（自 sync-claude-pull.py 純搬移）。"""

import json
import subprocess
import sys
from pathlib import Path

from lib.sync_base_store import (
    BASE_ACQUIRED_HEAD_FIELD,
    BASE_SHA_FIELD,
    PINNED_VERSION_FIELD,
    read_sync_base_field,
    write_sync_base_field,
)
from lib.sync_conflict_residue import (
    scan_conflict_marker_residue,
)
from lib.sync_exclude_manifest import (
    should_exclude_on_pull as should_exclude,
)
from lib.sync_pull_merge import (
    _rel_under_claude,
    compute_upstream_delta,
    print_color,
    run_git,
)


# 本機同步狀態檔（pending base、自動登記紀錄等）。base 與 pin 不在此檔，
# 見 lib/sync_base_store.py。
SYNC_STATE_FILENAME = ".sync-state.json"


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
