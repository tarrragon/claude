"""全量 overlay 判斷、目錄同步、清理與預覽、備份與確認（自 sync-claude-pull.py 純搬移）。"""

import filecmp
import shutil
import sys
from pathlib import Path, PurePosixPath

from lib.executable_bits import (
    iter_shebang_files,
)
from lib.sync_conflict_residue import (
    REMOTE_ONLY,
    SYNC_CONFLICTS_DIR,
    is_outside_pull_scope,
)
from lib.sync_exclude_manifest import (
    ALL_TOOL_ARTIFACT_PATTERNS,
    LOCAL_ONLY_PATTERNS,
    TOOL_ARTIFACT_DIR_SUFFIXES,
    _is_skill_path,
    is_preserved as _is_preserved,
    preserve_touches_dir as _preserve_touches_dir,
    should_exclude_on_pull as should_exclude,
    should_exclude_skill,
)
from lib.sync_pull_merge import (
    _OVERRIDE_SKIPPED,
    _ensure_conflicts_dir,
    _is_crlf_checkout,
    _is_overridden_skill,
    print_color,
    run_git,
)
from lib.sync_pull_state import (
    read_base_sha,
)


# --confirm-overlay <sha> 接受的最短 SHA 前綴長度（git 預設 short sha 為 7）。
MIN_BOUND_SHA_LENGTH = 7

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
# 只在 .claude 根層排除：linked worktree 是另外的 checkout，同步不寫入，還原時也不需要
BACKUP_ROOT_EXCLUDES = frozenset({"worktrees"})
OVERLAY_LIST_FILE_NAME = "overlay-dry-run-list.txt"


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


def _files_differ(upstream: Path, local: Path) -> bool:
    """比對上游檔與本地檔是否不同；引數順序有意義（上游, 本地）。

    只差 autocrlf 換行（本地全為 CRLF、上游不含 CR、非二進位）視為相同，僅限
    兩檔都不超過大檔門檻。大小相同時，大檔以 size 判斷，小檔做完整內容比對。
    """
    # 拒絕比對符號連結，視為不同以確保安全
    if upstream.is_symlink() or local.is_symlink():
        return True
    upstream_size = upstream.stat().st_size
    local_size = local.stat().st_size
    if upstream_size != local_size:
        if max(upstream_size, local_size) > _LARGE_FILE_THRESHOLD:
            return True
        return not _differs_only_by_crlf(upstream, local)
    # 大檔案：大小相同就視為相同（避免全量比對）
    if upstream_size > _LARGE_FILE_THRESHOLD:
        return False
    # 小檔案：完整內容比對
    return not filecmp.cmp(str(upstream), str(local), shallow=False)


def _differs_only_by_crlf(upstream: Path, local: Path) -> bool:
    """本地為上游的 autocrlf 檢出版本時為 True；讀取失敗回 False（視為不同）。"""
    try:
        upstream_content = upstream.read_bytes()
        local_content = local.read_bytes()
    except OSError as exc:
        sys.stderr.write(f"[sync-pull] 無法讀取檔案以比對換行，視為不同: {exc}\n")
        return False
    if not _is_crlf_checkout(local_content, None, upstream_content):
        return False
    return local_content.replace(b"\r\n", b"\n") == upstream_content


def _reset_override_skipped() -> None:
    _OVERRIDE_SKIPPED.clear()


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
    """備份 .claude 目錄至 dest，排除工具產物（Q）與根層 worktrees。

    使用 shutil.ignore_patterns 排除 BACKUP_IGNORE_PATTERNS（manifest 工具產物類別），
    避免備份 bloat / 變慢 / 遇 broken symlink 拋例外。BACKUP_ROOT_EXCLUDES 只在
    來源根層排除，其他層同名目錄照常備份。symlinks=False
    沿用主同步行為（複製 symlink 指向的內容而非連結本身）。

    參數:
        claude_dir: 來源 .claude 目錄
        dest: 備份目標路徑（例如 backup_dir / ".claude"）
    """
    ignore_artifacts = shutil.ignore_patterns(*BACKUP_IGNORE_PATTERNS)

    def _ignore(dir_path, names):
        ignored = set(ignore_artifacts(dir_path, names))
        if Path(dir_path) == claude_dir:
            ignored |= BACKUP_ROOT_EXCLUDES & set(names)
        return ignored

    shutil.copytree(claude_dir, dest, symlinks=False, ignore=_ignore)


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
    isatty() 為真但 input() 讀到 EOF 同樣視為無法詢問（Windows 的 /dev/null 對應
    NUL，isatty() 回報真）。副作用：在真的終端機按 Ctrl+D 也得到 NON_INTERACTIVE，
    呼叫端會改以詢問取得確認；取得確認前 overlay 不套用，安全性不變。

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
    except EOFError:
        raise SyncAborted(backup_dir, reason=SyncAborted.NON_INTERACTIVE)
    except KeyboardInterrupt:
        answer = ""
    if answer != "y":
        print_color("  Aborted.", "yellow")  # i18n-exempt
        raise SyncAborted(backup_dir)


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
    list_file = backup_dir / OVERLAY_LIST_FILE_NAME
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return list_file
