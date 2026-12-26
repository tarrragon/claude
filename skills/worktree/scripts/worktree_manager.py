#!/usr/bin/env python3
"""
Worktree Manager - /worktree SKILL 的核心邏輯

提供 create 和 status 子命令，支援從 Ticket ID 自動推導分支名和 worktree 路徑。

主要功能:
- cmd_create: 建立新 worktree
- cmd_status: 查看 worktree 狀態
- 輔助函式：Ticket ID 驗證、推導、反推等
"""

import os
import re
import shlex
import sys
from pathlib import Path
from typing import Optional
import subprocess
import time

try:
    from .constants import (
        FEAT_PREFIX,
        FEAT_PREFIX_LEN,
        TICKET_ID_PATTERN,
        WORKTREE_STATUS_OUTPUT_WIDTH,
        DEFAULT_BASE_BRANCH,
        TICKET_QUERY_TIMEOUT,
        TICKET_COMPLETED_STATUS,
        MACOS_XCCONFIG_TEMPLATES,
    )
    from .messages import MergeMessages, CleanupMessages, CommonMessages, CreateMessages
    from .merge_cas import (
        CheckResult, MergeOutcome, PreMergeCheck, _git_out, _verify_three_planes, merge_branch_cas,
        precheck_merge_conflict, resolve_main_checkout_root,
    )
    from .merge_gate import (
        GATE_MAX_RETRIES, GATE_ABORTED, GATE_PRECHECK_CLEAR, GATE_PRECHECK_CONFLICT, GATE_REFUSED, GATE_WRITTEN, MergeGate,
        SlotWaitRefused, SuiteRunner, is_reuse_exempt,
        emit_gate_line, gate_line, gate_result_label,
    )
except ImportError:
    # Fallback when running with scripts/ on sys.path (test 與直接執行情境)
    from constants import (
        FEAT_PREFIX,
        FEAT_PREFIX_LEN,
        TICKET_ID_PATTERN,
        WORKTREE_STATUS_OUTPUT_WIDTH,
        DEFAULT_BASE_BRANCH,
        TICKET_QUERY_TIMEOUT,
        TICKET_COMPLETED_STATUS,
        MACOS_XCCONFIG_TEMPLATES,
    )
    from messages import MergeMessages, CleanupMessages, CommonMessages, CreateMessages
    from merge_cas import (
        CheckResult, MergeOutcome, PreMergeCheck, _git_out, _verify_three_planes, merge_branch_cas,
        precheck_merge_conflict, resolve_main_checkout_root,
    )
    from merge_gate import (
        GATE_MAX_RETRIES, GATE_ABORTED, GATE_PRECHECK_CLEAR, GATE_PRECHECK_CONFLICT, GATE_REFUSED, GATE_WRITTEN, MergeGate,
        SlotWaitRefused, SuiteRunner, is_reuse_exempt,
        emit_gate_line, gate_line, gate_result_label,
    )

# 動態定位專案根目錄（雙策略 fallback）
#
# 背景：worktree skill 安裝為 uv tool 後，__file__ 位於 uv tool venv，
#       原本的 `Path(__file__).parent * 5` 推導會指向 uv tool root 而非專案根目錄，
#       導致 git_utils 找不到、所有 git 操作失敗、誤判「基礎分支不存在 main」。
#
# 策略：
#   1. 優先讀 CLAUDE_PROJECT_DIR 環境變數（Claude Code 慣例）
#   2. Fallback：subprocess git rev-parse --show-toplevel 從 cwd 上溯
#   3. 雙雙失敗才報錯（保留明確錯誤訊息）
def _resolve_project_root() -> Path:
    """雙策略定位專案根目錄。

    Returns:
        Path: 專案根目錄絕對路徑

    Raises:
        RuntimeError: 環境變數未設且 git rev-parse 失敗
    """
    # 策略 1：CLAUDE_PROJECT_DIR 環境變數
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    if env_root:
        candidate = Path(env_root).resolve()
        if candidate.exists():
            return candidate

    # 策略 2：git rev-parse --show-toplevel 從 cwd 上溯
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=os.getcwd(),
            timeout=5,
        )
        if result.returncode == 0:
            toplevel = result.stdout.strip()
            if toplevel:
                return Path(toplevel).resolve()
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        print(f"[Warning] git rev-parse --show-toplevel 失敗: {e}", file=sys.stderr)

    raise RuntimeError(
        "無法定位專案根目錄。請設定環境變數 CLAUDE_PROJECT_DIR，"
        "或在 git 工作目錄中執行 worktree 命令。"
    )


CALLER_CWD_ENV = "SKILL_CLI_CALLER_CWD"


def restore_caller_cwd() -> None:
    """還原呼叫者的 cwd，使相對路徑引數與專案根目錄以呼叫者所在目錄解析。

    shim 以 `uv run --directory <skill_dir>` 啟動，行程 cwd 被改為 skill 目錄
    （PWD 也被 uv 改寫，不可信）。shim 在切換前把呼叫者 cwd 放進
    SKILL_CLI_CALLER_CWD，此處讀回；未設定（非 shim 啟動）時不動 cwd。
    值無效（非絕對路徑或非目錄）時寫 stderr 警告並保持現有 cwd。
    本函式在 ticket、worktree、doc 三個 skill 內嵌同一份，行為由測試鎖定一致。
    """
    caller = os.environ.pop(CALLER_CWD_ENV, None)  # 讀一次即移除，避免子行程繼承
    if not caller:
        return
    if os.path.isabs(caller) and os.path.isdir(caller):
        os.chdir(caller)
        return
    sys.stderr.write(
        f"[Warning] {CALLER_CWD_ENV}={caller!r} 無效（需為存在的絕對目錄），"
        f"改用目前目錄 {os.getcwd()}\n"
    )


# 須早於下方模組層的 _resolve_project_root()（以 os.getcwd() 求值）
restore_caller_cwd()

try:
    project_root = _resolve_project_root()
    sys.path.insert(0, str(project_root / ".claude"))
except RuntimeError as e:
    print(f"[Warning] {e}", file=sys.stderr)
    print("[Warning] Worktree SKILL may not function properly", file=sys.stderr)
    project_root = Path(os.getcwd())  # 保底，後續 git_utils import 也會 fallback

try:
    from lib.git_utils import (
        run_git_command,
        get_project_root,
        get_current_branch,
        get_worktree_list,
        is_protected_branch,
        is_allowed_branch,
    )
except ImportError as e:
    # #4 修復：ImportError 應寫入 stderr 和日誌，但不中斷程式
    # 改為優雅降級：寫 stderr 提示，但允許程式繼續執行
    import sys
    print(f"[Warning] Failed to import git_utils: {e}", file=sys.stderr)
    print(f"[Warning] Worktree SKILL may not function properly", file=sys.stderr)

    # Fallback 模式下的保護分支和允許模式定義
    _fallback_protected_branches = ["main", "master", "develop", "release"]
    _fallback_allowed_patterns = ["feat/", "feature/", "fix/", "hotfix/", "bugfix/", "chore/", "docs/", "refactor/", "test/"]

    # 定義 fallback 函式，但在呼叫時輸出警告並返回安全預設值
    def run_git_command(args: list[str], cwd: Optional[str] = None, timeout: int = 10) -> tuple[bool, str]:
        """Fallback: 執行 git 命令（降級模式）"""
        return False, "git_utils unavailable"

    def get_project_root() -> str:
        """Fallback: 獲取專案根目錄（降級模式）"""
        return os.getcwd()

    def get_current_branch() -> Optional[str]:
        """Fallback: 獲取當前分支（降級模式）"""
        return None

    def get_worktree_list() -> list[dict]:
        """Fallback: 獲取 worktree 列表（降級模式）"""
        return []

    def is_protected_branch(branch: str) -> bool:
        """Fallback: 檢查保護分支（降級模式）"""
        return branch in _fallback_protected_branches

    def is_allowed_branch(branch: str) -> bool:
        """Fallback: 檢查允許編輯分支（降級模式）"""
        return any(branch.startswith(p) for p in _fallback_allowed_patterns)


def _main_root() -> str:
    """合併路徑的主 checkout 根（MR）：CAS repo、MergeGate 根、閘門日誌都用它，與 cleanup 同一份日誌。"""
    return resolve_main_checkout_root(str(get_project_root()))


# ===== 核心函式 =====


def is_valid_ticket_id(ticket_id: str) -> bool:
    """
    驗證 Ticket ID 格式是否合法

    Args:
        ticket_id: Ticket ID 字串

    Returns:
        bool: 格式合法返回 True，否則 False

    Example:
        is_valid_ticket_id("<ticket-id>")  # True（合法格式）
        is_valid_ticket_id("my-feature")      # False
    """
    return bool(re.match(TICKET_ID_PATTERN, ticket_id))




def derive_branch_name(ticket_id: str) -> str:
    """
    從 Ticket ID 推導分支名稱

    Args:
        ticket_id: 合法格式的 Ticket ID

    Returns:
        str: 分支名稱 (feat/{ticket_id})

    Example:
        derive_branch_name("<ticket-id>")  # "feat/<ticket-id>"
    """
    return f"feat/{ticket_id}"


def derive_worktree_path(ticket_id: str) -> str:
    """
    從 Ticket ID 推導 worktree 絕對路徑

    Args:
        ticket_id: 合法格式的 Ticket ID

    Returns:
        str: worktree 絕對路徑

    Example:
        derive_worktree_path("<ticket-id>")
        # "{worktree 父目錄}/ccsession-<ticket-id>"
    """
    project_root = get_project_root()
    project_name = os.path.basename(project_root)
    parent_dir = os.path.dirname(project_root)
    return os.path.join(parent_dir, f"{project_name}-{ticket_id}")


def check_branch_exists(branch: str) -> bool:
    """
    檢查分支是否存在

    Args:
        branch: 分支名稱

    Returns:
        bool: 分支存在返回 True
    """
    success, _ = run_git_command(["rev-parse", "--verify", branch])
    return success


def extract_ticket_id_from_branch(branch: str) -> Optional[str]:
    """
    從分支名稱反推 Ticket ID

    Args:
        branch: 分支名稱（如 "feat/<ticket-id>"）

    Returns:
        str | None: Ticket ID，或 None 如果無法辨識

    Example:
        extract_ticket_id_from_branch("feat/<ticket-id>")  # "<ticket-id>"
        extract_ticket_id_from_branch("main")                  # None
    """
    if not branch.startswith(FEAT_PREFIX):
        return None

    # #10 修復：使用常數 FEAT_PREFIX_LEN 而非魔法數字 5
    potential_ticket_id = branch[FEAT_PREFIX_LEN:]

    if is_valid_ticket_id(potential_ticket_id):
        return potential_ticket_id

    return None


def merge_suggestion_command(branch: str) -> str:
    """分支名轉為經合併閘門的 `/worktree merge` 建議字串（供 hook 提示使用）。

    feat/<ticket-id> 印 ticket 形式，其餘分支印 `--branch <quoted>`。
    """
    ticket_id = extract_ticket_id_from_branch(branch)
    if ticket_id:
        return f"/worktree merge {ticket_id}"
    return f"/worktree merge --branch {shlex.quote(branch)}"


def get_worktree_ahead_behind(branch: str, base: str = DEFAULT_BASE_BRANCH) -> tuple[int, int]:
    """
    計算分支相對於 base 的 ahead/behind commit 數

    Args:
        branch: 分支名稱（短名稱，如 "feat/<ticket-id>"）
        base: 基礎分支，預設為 DEFAULT_BASE_BRANCH

    Returns:
        tuple[int, int]: (ahead, behind)
            - ahead: branch 比 base 多幾個 commit
            - behind: base 比 branch 多幾個 commit

    Example:
        ahead, behind = get_worktree_ahead_behind("feat/<ticket-id>", "main")
        # 如果 branch 領先 3 commit，落後 0 commit：(3, 0)
    """
    try:
        # 計算 branch 超前 base 的 commit 數
        ahead_result = run_git_command(["rev-list", "--count", f"{base}..{branch}"])
        ahead = int(ahead_result[1]) if ahead_result[0] else 0

        # 計算 branch 落後 base 的 commit 數
        behind_result = run_git_command(["rev-list", "--count", f"{branch}..{base}"])
        behind = int(behind_result[1]) if behind_result[0] else 0

        return (ahead, behind)
    except Exception as e:
        # H3 修復：加入 stderr 輸出符合 quality-baseline 規則 4 雙通道要求
        # 原因：ahead/behind 計算失敗時仍降級返回 (0, 0) 是合理的（保守行為）
        print(f"[Warning] Failed to calculate ahead/behind for {branch}: {e}", file=sys.stderr)
        return (0, 0)


class WorkingTreeStatusUnavailable(Exception):
    """git status 無法取得結果（非零結束、逾時、找不到 git、例外）；訊息即原因。"""


def get_worktree_uncommitted_count(worktree_path: str) -> int:
    """
    計算 worktree 中未 commit 的變更數；git status 失敗時拋例外，不以 0 代替

    閘門（merge 前置、cleanup Level 1）經 _check_working_tree_clean 使用，失敗即阻擋；
    status 顯示改用 _uncommitted_count_for_display。

    Raises:
        WorkingTreeStatusUnavailable: git status 失敗，訊息含原因
    """
    try:
        success, output = run_git_command(["status", "--porcelain"], cwd=worktree_path)
    except Exception as e:  # run_git_command 自身已攔多數例外；此處防替換實作外洩
        raise WorkingTreeStatusUnavailable(f"git status 執行例外：{e}") from e
    if not success:
        raise WorkingTreeStatusUnavailable(f"git status 失敗：{output.strip() or '無輸出'}")
    return len([line for line in output.splitlines() if line.strip()])


def _uncommitted_count_for_display(worktree_path: str) -> int:
    """status 顯示用：失敗時寫 stderr 並顯示 0（只影響顯示，不作為任何放行依據）。"""
    try:
        return get_worktree_uncommitted_count(worktree_path)
    except WorkingTreeStatusUnavailable as e:
        print(f"[Warning] Failed to count uncommitted changes in {worktree_path}: {e}", file=sys.stderr)
        return 0


# ===== 子命令函式 =====


def _cmd_create_dry_run(ticket_id: str, branch_name: str, worktree_path: str, base: str) -> int:
    """
    create 子命令的 dry-run 模式（#13 修復：從 cmd_create 拆分出來）

    Args:
        ticket_id: Ticket ID
        branch_name: 推導的分支名
        worktree_path: 推導的 worktree 路徑
        base: 基礎分支

    Returns:
        int: exit code (0)
    """
    git_cmd = ["worktree", "add", "-b", branch_name, worktree_path, base]
    print("[Dry Run] 將要執行的操作：")
    print()
    print(f"  git {' '.join(git_cmd)}")
    print()
    print("實際執行請移除 --dry-run 參數。")
    return 0


def _cmd_create_validate_preconditions(
    base: str,
    branch_name: str,
    worktree_path: str
) -> tuple[bool, str]:
    """
    驗證 create 前置條件（M1 修復：從 _cmd_create_validate_and_execute 拆分）

    Args:
        base: 基礎分支
        branch_name: 推導的分支名
        worktree_path: 推導的 worktree 路徑

    Returns:
        tuple[bool, str]: (驗證通過, 錯誤訊息或空字串)
    """
    # 驗證基礎分支存在
    if not check_branch_exists(base):
        return False, f"[錯誤] 基礎分支不存在：{base}\n\n請確認分支名稱，或省略 --base 參數使用預設的 {DEFAULT_BASE_BRANCH}"

    # 檢查分支已存在
    if check_branch_exists(branch_name):
        return False, f"[錯誤] 分支已存在：{branch_name}\n\n如需重新建立，請先刪除分支：\n  git branch -d {branch_name}"

    # 檢查 worktree 路徑已存在
    if os.path.exists(worktree_path):
        return False, f"[錯誤] 目錄已存在：{worktree_path}\n\n如需重新建立，請先移除目錄或使用其他 ticket-id"

    return True, ""


def _cmd_create_print_success(
    ticket_id: str,
    branch_name: str,
    base: str,
    worktree_path: str
) -> None:
    """
    輸出 worktree 建立成功訊息（M1 修復：從 _cmd_create_validate_and_execute 拆分）

    Args:
        ticket_id: Ticket ID
        branch_name: 推導的分支名
        base: 基礎分支
        worktree_path: 推導的 worktree 路徑
    """
    print("正在建立 worktree...")
    print(f"  Ticket: {ticket_id}")
    print(f"  分支:   {branch_name}")
    print(f"  基礎:   {base}")
    print(f"  路徑:   {worktree_path}")
    print()
    print("建立成功。")
    print()
    print("下一步：")
    print(f"  cd {worktree_path}")


def _find_ticket_file(ticket_id: str) -> Optional[str]:
    """
    根據 Ticket ID 以全域索引找到對應的 Ticket 檔案路徑

    不由 ID 前綴推導版本目錄：票搬出出生版本目錄後仍可定位。

    Args:
        ticket_id: Ticket ID

    Returns:
        str | None: 檔案絕對路徑，或 None 表示找不到
    """
    from lib.hook_ticket import find_ticket_path_in_index

    found = find_ticket_path_in_index(ticket_id, Path(project_root))
    return str(found) if found is not None else None


def _parse_ticket_blocked_by(ticket_id: str) -> list[str]:
    """
    解析 Ticket 檔案的 blockedBy 欄位

    讀取 Ticket Markdown 的 YAML frontmatter，提取 blockedBy 列表。

    Args:
        ticket_id: Ticket ID

    Returns:
        list[str]: blockedBy Ticket ID 列表（可為空）
    """
    ticket_path = _find_ticket_file(ticket_id)
    if ticket_path is None:
        return []

    try:
        with open(ticket_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 解析 YAML frontmatter（--- 區塊）
        if not content.startswith("---"):
            return []

        end_index = content.index("---", 3)
        frontmatter = content[3:end_index].strip()

        # 簡易 YAML 解析：找 blockedBy 欄位
        blocked_by = []
        in_blocked_by = False
        for line in frontmatter.split("\n"):
            if line.startswith("blockedBy:"):
                # 檢查行內列表格式：blockedBy: [a, b]
                value = line[len("blockedBy:"):].strip()
                if value.startswith("["):
                    # 行內列表
                    inner = value.strip("[]").strip()
                    if inner:
                        blocked_by = [item.strip().strip("'\"") for item in inner.split(",")]
                    return blocked_by
                # 若值為空，後續行可能是 YAML 列表項
                in_blocked_by = True
                continue

            if in_blocked_by:
                if line.startswith("- "):
                    blocked_by.append(line[2:].strip())
                else:
                    # 遇到其他欄位，結束 blockedBy 解析
                    break

        return blocked_by
    except Exception as e:
        print(CreateMessages.TICKET_FILE_PARSE_ERROR.format(error=str(e)), file=sys.stderr)
        return []


MAIN_MERGE_TIMEOUT_SECONDS = 120


def _merge_state(worktree_path: str) -> tuple[bool, list[str]]:
    """以 git 狀態回報合併結果：（是否仍在合併中, 衝突檔清單）。

    不比對 git merge 的輸出文字：CONFLICT 寫在 stdout，run_git_command 失敗時只回傳 stderr。
    """
    merging, _ = run_git_command(
        ["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=worktree_path
    )
    listed, output = run_git_command(
        ["diff", "--name-only", "--diff-filter=U"], cwd=worktree_path
    )
    return merging, output.splitlines() if listed else []


def _print_leftover_locks(worktree_path: str) -> None:
    """列出合併失敗後殘留的 HEAD、index 與分支鎖檔。只回報，不刪除。"""
    names = ["HEAD.lock", "index.lock"]
    on_branch, branch = run_git_command(
        ["symbolic-ref", "-q", "--short", "HEAD"], cwd=worktree_path
    )
    if on_branch:
        names.append(f"refs/heads/{branch}.lock")

    found = False
    for name in names:
        ok, git_path = run_git_command(["rev-parse", "--git-path", name], cwd=worktree_path)
        if not ok:
            print(f"[警告] 無法檢查鎖檔 {name}：{git_path}", file=sys.stderr)
            continue
        path = os.path.join(worktree_path, git_path)
        try:
            size = os.path.getsize(path)
        except FileNotFoundError:
            continue  # 沒有殘留是常態
        print(CreateMessages.LEFTOVER_LOCK.format(path=path, size=size))
        found = True

    if found:
        print(CreateMessages.LEFTOVER_LOCK_HINT)


def _merge_main_baseline(worktree_path: str, base: str) -> bool:
    """worktree 建立後確定性同步 main（issue #77 決議 A：治本）。

    共享 .git 下 local main 為全機單一事實來源；`git worktree add` 的 base
    解析與 worktree 實際可用之間存在時間差——其他 worktree 在此視窗內對
    main 的併行 commit 不會反映在新 worktree 的分支起點。明確在新 worktree
    內執行一次 `git merge main`，消除此視窗（無新變更時為 no-op fast-forward，
    不影響正常流程）。合併目標固定為 main（非 create 的 `--base` 參數）——
    即使以其他分支為 base 建立 worktree，仍應與 main 這個 SSOT 同步。

    衝突時明確停下並輸出後果與下一步，不自動解（不執行 `git merge --abort`
    或自動選邊）——worktree 已存在於磁碟，僅標記為需要人工介入。main 分支
    不存在時視為無可合併對象，靜默略過（比照 `_merge_blocked_by_branches`
    對不存在分支的降級處理）；`base == main` 時該存在性已於
    `_cmd_create_validate_preconditions` 驗證過，不重複檢查。

    Args:
        worktree_path: 新建 worktree 的路徑（合併於此目錄下執行）
        base: create 子命令實際使用的 base 分支（用於判斷是否需重新檢查
            main 存在性；main 本身固定為合併目標，不受此參數影響）

    Returns:
        bool: True 表示已同步（成功合併、無新變更、或 main 不存在無需同步）；
            False 表示衝突或合併失敗，訊息已輸出，呼叫端應中止後續流程
            （不疊加 blockedBy 合併，避免在已衝突的 working tree 上繼續操作）。
    """
    if base != DEFAULT_BASE_BRANCH and not check_branch_exists(DEFAULT_BASE_BRANCH):
        return True

    print(CreateMessages.MAIN_MERGE_HEADER.format(base=DEFAULT_BASE_BRANCH))
    success, output = run_git_command(
        ["merge", DEFAULT_BASE_BRANCH, "--no-edit"], cwd=worktree_path,
        timeout=MAIN_MERGE_TIMEOUT_SECONDS,
    )
    if success:
        if "up to date" in output.lower() or not output.strip():
            print(CreateMessages.MAIN_MERGE_UP_TO_DATE.format(base=DEFAULT_BASE_BRANCH))
        else:
            print(CreateMessages.MAIN_MERGE_SUCCESS.format(base=DEFAULT_BASE_BRANCH))
        return True

    merging, conflicts = _merge_state(worktree_path)
    if conflicts:
        print(CreateMessages.MAIN_MERGE_CONFLICT.format(
            base=DEFAULT_BASE_BRANCH, worktree_path=worktree_path,
            output="\n".join(conflicts),
        ))
    else:
        print(CreateMessages.MAIN_MERGE_FAILED.format(
            base=DEFAULT_BASE_BRANCH, error=output or CreateMessages.GIT_NO_OUTPUT,
            worktree_path=worktree_path,
        ))
        if merging:
            print(CreateMessages.MERGE_INCOMPLETE)
    _print_leftover_locks(worktree_path)
    return False


def _sync_macos_xcconfig(worktree_path: str) -> None:
    """補齊 gitignored 的 macOS xcconfig 建置檔案。

    macos/Flutter/*.xcconfig 被 .gitignore 的 /macos/ 規則排除，git worktree
    add 建立的新 worktree 不會帶有這兩個檔案，導致 flutter build macos /
    flutter test -d macos 找不到 include 檔而失敗。內容為固定的 Flutter
    樣板（僅 #include 相對路徑，無機器相依內容），故用固定內容寫入補齊。

    僅在 worktree 內確實存在 macos/Flutter/ 目錄（即本次 worktree 涵蓋
    macOS 平台）時才動作，避免對不需要 macOS 建置的 worktree 產生無意義
    輸出。已存在的檔案不覆寫，保留使用者可能的本機自訂內容。

    CocoaPods（Pods/ 目錄）刻意不在此自動執行 pod install：該操作需要
    網路且耗時，多數 worktree 不會跑 macOS build，預設路徑不應為少數
    案例支付全體成本；改為輸出提示，需要時由使用者自行執行。

    Args:
        worktree_path: 新建 worktree 的路徑
    """
    macos_flutter_dir = os.path.join(worktree_path, "macos", "Flutter")
    if not os.path.isdir(macos_flutter_dir):
        return

    written = []
    for filename, content in MACOS_XCCONFIG_TEMPLATES.items():
        target_path = os.path.join(macos_flutter_dir, filename)
        if os.path.exists(target_path):
            continue
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(content)
        written.append(filename)

    if written:
        print(CreateMessages.MACOS_XCCONFIG_SYNCED.format(files="、".join(written)))

    if not os.path.isdir(os.path.join(worktree_path, "macos", "Pods")):
        print(CreateMessages.MACOS_PODS_HINT.format(worktree_path=worktree_path))


def _report_dependency_merge_failure(branch: str, worktree_path: str, error: str) -> None:
    """依賴分支合併失敗：列衝突檔或未完成狀態、中止命令與殘留鎖檔。"""
    print(f"  {CreateMessages.DEPENDENCY_MERGE_FAILED.format(branch=branch)}")
    merging, conflicts = _merge_state(worktree_path)
    if conflicts:
        print("衝突詳情：\n" + "\n".join(conflicts))
    elif merging:
        print(error or CreateMessages.GIT_NO_OUTPUT)
        print(CreateMessages.MERGE_INCOMPLETE)
    else:
        print(error or CreateMessages.GIT_NO_OUTPUT)
    if merging:
        print(CreateMessages.DEPENDENCY_MERGE_ABORT_HINT.format(worktree_path=worktree_path))
    _print_leftover_locks(worktree_path)


def _merge_blocked_by_branches(ticket_id: str, worktree_path: str) -> bool:
    """
    合併 blockedBy 依賴的 feat 分支到新建的 worktree

    對每個 blockedBy ticket：
    1. 檢查該 ticket 是否已完成（透過查詢 ticket 檔案的 status）
    2. 檢查對應的 feat/{ticket-id} 分支是否存在
    3. 若存在且已完成，自動執行 git merge

    Args:
        ticket_id: 當前 Ticket ID
        worktree_path: 新建 worktree 的路徑（用於在其中執行 git merge）

    Returns:
        bool: False 表示某個依賴合併失敗（訊息已輸出，其後的依賴不再合併）
    """
    blocked_by_ids = _parse_ticket_blocked_by(ticket_id)
    if not blocked_by_ids:
        return True

    print()
    print(CreateMessages.DEPENDENCY_SECTION_HEADER)

    for dep_id in blocked_by_ids:
        dep_branch = derive_branch_name(dep_id)

        # 檢查 feat 分支是否存在
        if not check_branch_exists(dep_branch):
            # 靜默跳過不存在的分支
            continue

        # 檢查依賴 Ticket 是否已完成（透過檔案 status 欄位）
        dep_status = _query_ticket_file_status(dep_id)
        if dep_status is not None and dep_status.lower() != TICKET_COMPLETED_STATUS:
            print(f"  {CreateMessages.DEPENDENCY_TICKET_NOT_COMPLETED.format(ticket_id=dep_id, status=dep_status)}")
            continue

        # 執行 git merge（在 worktree 目錄下）
        success, output = run_git_command(
            ["merge", dep_branch, "--no-edit"],
            cwd=worktree_path,
            timeout=MAIN_MERGE_TIMEOUT_SECONDS,
        )

        if success:
            print(f"  {CreateMessages.DEPENDENCY_MERGED.format(branch=dep_branch)}")
        else:
            _report_dependency_merge_failure(dep_branch, worktree_path, output)
            return False

    return True


def _query_ticket_file_status(ticket_id: str) -> Optional[str]:
    """
    從 Ticket 檔案讀取 status 欄位

    直接解析檔案 frontmatter，不依賴 ticket CLI。

    Args:
        ticket_id: Ticket ID

    Returns:
        str | None: status 值（如 "completed"），或 None 表示無法讀取
    """
    ticket_path = _find_ticket_file(ticket_id)
    if ticket_path is None:
        return None

    try:
        with open(ticket_path, "r", encoding="utf-8") as f:
            content = f.read()

        if not content.startswith("---"):
            return None

        end_index = content.index("---", 3)
        frontmatter = content[3:end_index].strip()

        for line in frontmatter.split("\n"):
            if line.startswith("status:"):
                return line[len("status:"):].strip()

        return None
    except Exception:
        return None


WORKTREE_ADD_TIMEOUT_SECONDS = 120


def _cleanup_failed_create(branch_name: str, worktree_path: str) -> None:
    """add 失敗或逾時後，清掉本次自建的 worktree 與分支。

    前置驗證已確保分支與路徑在 add 前不存在，故兩者若存在皆為本次所建。
    """
    root = _main_root()  # 僅作日誌根；git 步驟仍在呼叫端 cwd 執行
    # 逾時被殺的 worktree 會停在 locked initializing，需雙 --force 才能移除
    _run_cleanup_step(root, "worktree remove", worktree_path,
                      ["worktree", "remove", "--force", "--force", worktree_path])
    _run_cleanup_step(root, "worktree prune", worktree_path, ["worktree", "prune"])
    if check_branch_exists(branch_name):
        ok = _run_cleanup_step(root, "branch -D", branch_name, ["branch", "-D", branch_name])
        if not ok:
            print(f"[警告] 清理分支 {branch_name} 失敗，見 worktree-merge.log", file=sys.stderr)


def _run_cleanup_step(root: str, step: str, target: str, git_args: list[str]) -> bool:
    """執行一個清理步驟，結果（成功或失敗＋git 輸出摘要）寫入 worktree-merge.log。"""
    ok, output = run_git_command(git_args)
    result = "成功" if ok else "失敗"
    summary = output.replace("\n", " ")[:200]
    detail = f"｜輸出 {summary}" if (not ok and summary) else ""
    emit_gate_line(root, f"[建立清理]{step}｜target {target}｜結果 {result}{detail}")
    return ok


def _cmd_create_validate_and_execute(
    ticket_id: str,
    branch_name: str,
    worktree_path: str,
    base: str
) -> int:
    """
    create 子命令的實際執行邏輯（#13 修復：從 cmd_create 拆分出來）

    Args:
        ticket_id: Ticket ID
        branch_name: 推導的分支名
        worktree_path: 推導的 worktree 路徑
        base: 基礎分支

    Returns:
        int: exit code (0 成功，1 失敗)
    """
    # 驗證前置條件
    passed, error_msg = _cmd_create_validate_preconditions(base, branch_name, worktree_path)
    if not passed:
        print(error_msg)
        return 1

    # 構建 git 命令並執行
    git_cmd = ["worktree", "add", "-b", branch_name, worktree_path, base]
    success, output = run_git_command(git_cmd, timeout=WORKTREE_ADD_TIMEOUT_SECONDS)
    if not success:
        _cleanup_failed_create(branch_name, worktree_path)
        reason = "逾時" if "timed out" in output else "失敗"
        print(f"[錯誤] 建立 worktree {reason}：{output}")
        return 1

    # 補齊 gitignored 的 macOS 建置前置檔案（xcconfig）
    _sync_macos_xcconfig(worktree_path)

    # 確定性同步 main（issue #77 決議 A）：衝突時中止，不疊加後續合併
    if not _merge_main_baseline(worktree_path, base):
        return 1

    # 自動合併 blockedBy 依賴的 feat 分支
    if not _merge_blocked_by_branches(ticket_id, worktree_path):
        return 1

    # 兩種合併都成功才回報建立成功
    _cmd_create_print_success(ticket_id, branch_name, base, worktree_path)

    return 0


def cmd_create(ticket_id: str, base: str = DEFAULT_BASE_BRANCH, dry_run: bool = False) -> int:
    """
    create 子命令 - 建立新 worktree

    Args:
        ticket_id: Ticket ID
        base: 基礎分支，預設 "main"
        dry_run: 如果為 True，只顯示操作不執行

    Returns:
        int: exit code (0 成功，1 失敗)
    """
    # Step 1: 驗證 Ticket ID 格式
    if not is_valid_ticket_id(ticket_id):
        print(CommonMessages.INVALID_TICKET_ID_FORMAT.format(ticket_id=ticket_id))
        return 1

    # Step 2: 推導分支名和 worktree 路徑
    branch_name = derive_branch_name(ticket_id)
    worktree_path = derive_worktree_path(ticket_id)

    # Step 3: 區分 dry-run 和實際執行
    if dry_run:
        return _cmd_create_dry_run(ticket_id, branch_name, worktree_path, base)
    else:
        return _cmd_create_validate_and_execute(ticket_id, branch_name, worktree_path, base)


def _get_feature_branch_metrics(branch: str) -> tuple[str, int, int]:
    """
    取得 feature 分支的 Ticket ID 和 ahead/behind metrics

    W16 修復：認知負擔指數 = 8 (<= 10)

    Args:
        branch: 分支名稱

    Returns:
        tuple[str, int, int]: (ticket_label, ahead, behind)
    """
    ticket_label = extract_ticket_id_from_branch(branch) or "無法辨識"
    ahead, behind = get_worktree_ahead_behind(branch, DEFAULT_BASE_BRANCH)
    return ticket_label, ahead, behind


def _determine_ticket_label_and_metrics(
    branch: str,
    is_detached: bool,
    is_main: bool
) -> tuple[str, int, int]:
    """
    判定 ticket label 和 commit metrics (ahead/behind)

    根據 branch 類型判定 label：
    - detached HEAD: "detached"
    - 保護分支（主倉庫）: "主倉庫"
    - feature 分支: Ticket ID 或 "無法辨識"

    W16 修復：認知負擔指數 = 5 (<= 10)

    Args:
        branch: 分支名稱
        is_detached: 是否 detached HEAD
        is_main: 是否保護分支

    Returns:
        tuple[str, int, int]: (ticket_label, ahead, behind)
    """
    if is_detached:
        return "detached", 0, 0
    if is_main:
        return "主倉庫", 0, 0
    return _get_feature_branch_metrics(branch)


def _build_worktree_display_info(wt: dict) -> dict:
    """
    將單個 worktree 轉換為顯示用資訊字典

    W16 修復：認知負擔指數 = 5 (<= 10)

    Args:
        wt: worktree 資訊字典

    Returns:
        dict: 顯示用資訊字典
    """
    path = wt.get("path", "")
    branch = wt.get("branch", "")
    is_detached = wt.get("detached", False)

    # M3 修復：前置計算 uncommitted，消除三處重複呼叫
    uncommitted = _uncommitted_count_for_display(path)

    # H2 修復：改用 is_protected_branch() 函式，消除定義不同步
    is_main = is_protected_branch(branch) if not is_detached else False

    # W16 修復：拆分狀態判定邏輯至 _determine_ticket_label_and_metrics
    ticket_label, ahead, behind = _determine_ticket_label_and_metrics(
        branch, is_detached, is_main
    )

    return {
        "label": ticket_label,
        "path": path,
        "branch": branch if not is_detached else "detached",
        "ahead": ahead,
        "behind": behind,
        "uncommitted": uncommitted,
        "is_main": is_main,
        "is_detached": is_detached
    }


def _collect_worktree_info(worktrees: list[dict]) -> list[dict]:
    """
    收集 worktree 資訊（#7 修復：從 cmd_status 拆分出來降低認知負擔）

    W16 修復：認知負擔指數 = 3 (<= 10)
    拆分出：_build_worktree_display_info(指數 5), _determine_ticket_label_and_metrics(指數 5),
    _get_feature_branch_metrics(指數 8)

    Args:
        worktrees: worktree 列表

    Returns:
        list[dict]: 包含顯示用資訊的字典列表
    """
    return [_build_worktree_display_info(wt) for wt in worktrees]


def _print_worktree_status(display_info: list[dict]) -> None:
    """
    格式化輸出 worktree 狀態（#7 修復：從 cmd_status 拆分出來）

    Args:
        display_info: 包含顯示用資訊的字典列表
    """
    print(f"Worktree 狀態（共 {len(display_info)} 個）")
    print("━" * WORKTREE_STATUS_OUTPUT_WIDTH)
    print()

    for i, info in enumerate(display_info):
        print(f"[{info['label']}]")
        print(f"  路徑：   {info['path']}")
        print(f"  分支：   {info['branch']}")

        if not info['is_main']:
            # H3 修復：behind 不應加 + 前綴，only ahead（領先）加 + 符合 git 慣例
            ahead_str = f"+{info['ahead']}" if info['ahead'] > 0 else f"{info['ahead']}"
            behind_str = str(info['behind'])  # behind 不需要 + 號
            print(f"  領先：   {ahead_str} commits ahead of main")
            print(f"  落後：   {behind_str} commits behind main")

        print(f"  變更：   {info['uncommitted']} 個未 commit")

        if i < len(display_info) - 1:
            print()


def _extract_ticket_id_from_worktree(worktree: dict) -> Optional[str]:
    """
    從 worktree 字典中提取 Ticket ID

    共用函式，用於從 worktree 列表中提取 Ticket ID。
    避免重複的 extract_ticket_id_from_branch() 呼叫邏輯。

    Args:
        worktree: worktree 資訊字典

    Returns:
        str | None: 提取的 Ticket ID，或 None
    """
    # H4 修復：detached HEAD 沒有 branch 欄位，先檢查以避免傳空字串給 extract_ticket_id_from_branch
    if worktree.get("detached", False):
        return None
    branch = worktree.get("branch", "")
    return extract_ticket_id_from_branch(branch)


def _find_target_worktree(worktrees: list[dict], ticket_id: str) -> Optional[dict]:
    """
    在 worktree 列表中查詢特定 Ticket 對應的 worktree（#7 修復：從 cmd_status 拆分出來）

    Args:
        worktrees: worktree 列表
        ticket_id: 欲查詢的 Ticket ID

    Returns:
        dict | None: 找到的 worktree，或 None
    """
    for wt in worktrees:
        extracted_id = _extract_ticket_id_from_worktree(wt)
        if extracted_id == ticket_id:
            return wt
    return None


def cmd_status(ticket_id: Optional[str] = None) -> int:
    """
    status 子命令 - 查看 worktree 狀態

    Args:
        ticket_id: 可選，指定查詢特定 Ticket

    Returns:
        int: exit code (0 成功，1 失敗)
    """
    # Step 1: 取得全部 worktree 列表
    worktrees = get_worktree_list()

    # Step 2: 如果指定 ticket_id，進行篩選
    if ticket_id is not None:
        target_worktree = _find_target_worktree(worktrees, ticket_id)

        if target_worktree is None:
            print(f"[錯誤] 找不到 Ticket {ticket_id} 對應的 worktree。")
            print()

            # H7 修復：統一使用 _print_existing_worktrees() 消除重複邏輯
            _print_existing_worktrees()
            print()

            print("建立此 Ticket 的 worktree：")
            print(f"  /worktree create {ticket_id}")
            return 1

        worktrees = [target_worktree]

    # Step 3: 如果無任何 worktree（除主倉庫外）
    if ticket_id is None and len(worktrees) <= 1:
        print("目前沒有任何 worktree（除主倉庫外）。")
        print()
        print("建立新的 worktree：")
        print("  /worktree create <ticket-id>")
        return 0

    # Step 4: 收集 worktree 資訊
    display_info = _collect_worktree_info(worktrees)

    # Step 5: 格式化輸出
    _print_worktree_status(display_info)

    return 0


# ===== merge 子命令相關函式 =====


class TicketStatusUnavailable(Exception):
    """讀不到票的 status：查無票、ticket CLI 不可用／逾時／失敗、票檔無 frontmatter status。訊息即原因。"""


_FRONTMATTER_STATUS = re.compile(r"^status:[ \t]*['\"]?([^'\"\s#]+)", re.MULTILINE)


def _parse_frontmatter_status(text: str) -> Optional[str]:
    """從原始票檔取 frontmatter 的頂層 status 鍵；只認第 0 欄起首的鍵，其他欄位值內的 status 字樣不算。"""
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    match = _FRONTMATTER_STATUS.search(text[3:end])
    return match.group(1) if match else None


def _error_line(output: str) -> str:
    """CLI 失敗輸出中最能說明原因的一行：含 Error／錯誤者優先，否則取最後一行（前段常是 INFO）。"""
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    for ln in lines:
        if "error" in ln.lower() or "錯誤" in ln:
            return ln
    return lines[-1] if lines else "無輸出"


def _query_ticket_status(ticket_id: str) -> str:
    """
    查詢 Ticket 的 status 欄位

    以 `ticket show <id> -r` 取原始票檔，讀 frontmatter 的 status 鍵；不解析人讀輸出。

    Raises:
        TicketStatusUnavailable: 讀不到狀態，訊息寫明原因（呼叫端據此阻擋，不放行）
    """
    try:
        result = subprocess.run(
            ["ticket", "show", ticket_id, "-r"],
            capture_output=True,
            text=True,
            timeout=TICKET_QUERY_TIMEOUT,
            cwd=str(get_project_root()),
        )
    except subprocess.TimeoutExpired as exc:
        raise TicketStatusUnavailable(f"ticket CLI 查詢逾時（{TICKET_QUERY_TIMEOUT} 秒）") from exc
    except FileNotFoundError as exc:
        raise TicketStatusUnavailable("找不到 ticket CLI") from exc
    if result.returncode != 0:
        raise TicketStatusUnavailable(
            f"ticket show 失敗（結束碼 {result.returncode}）：{_error_line(result.stderr + result.stdout)}")
    status = _parse_frontmatter_status(result.stdout)
    if status is None:
        raise TicketStatusUnavailable("票檔 frontmatter 沒有 status 欄位")
    return status


def _merge_validate_ticket_status(ticket_id: str) -> tuple[bool, str]:
    """
    驗證 Ticket 狀態是否為 completed

    讀不到狀態時不放行（fail-closed），訊息寫明原因；要在票未完成時合併，改用 --pre-acceptance。

    Returns:
        tuple[bool, str]: (可否繼續, 阻擋原因；可繼續時為空字串)
    """
    try:
        status = _query_ticket_status(ticket_id)
    except TicketStatusUnavailable as exc:
        print(f"[合併前置] 無法讀取 {ticket_id} 狀態：{exc}", file=sys.stderr)
        return False, MergeMessages.TICKET_STATUS_UNAVAILABLE.format(ticket_id=ticket_id, reason=exc)
    if not status:  # 防禦：注入的查詢回空值時同樣不放行
        return False, MergeMessages.TICKET_STATUS_UNAVAILABLE.format(ticket_id=ticket_id, reason="狀態為空")

    if status.lower() == TICKET_COMPLETED_STATUS:
        return True, ""

    # Ticket 未完成，阻擋
    return False, MergeMessages.TICKET_NOT_COMPLETED.format(ticket_id=ticket_id, status=status)




def _merge_ticket_status_line(branch: Optional[str], pre_acceptance_reason: Optional[str]) -> str:
    """驗證結果區塊的票狀態訊息。判斷順序同 _merge_resolve_target：--branch 一律不查票。"""
    if branch:
        return MergeMessages.VERIFICATION_TICKET_STATUS_BRANCH
    if pre_acceptance_reason:
        return MergeMessages.VERIFICATION_TICKET_STATUS_PRE_ACCEPTANCE
    return MergeMessages.VERIFICATION_TICKET_STATUS


def _merge_build_output(
    ticket_id: str,
    branch_name: str,
    ahead: int,
    behind: int,
    warnings: list[str],
    status_line: str,
) -> None:
    """
    輸出驗證結果和相關提示訊息

    Args:
        ticket_id: Ticket ID
        branch_name: 分支名稱（如 "feat/<ticket-id>"）
        ahead: 分支領先 main 的 commit 數
        behind: 分支落後 main 的 commit 數
        warnings: 需要顯示的警告訊息列表（可為空）
        status_line: 票狀態訊息，由 _merge_ticket_status_line 依合併路徑選出
    """
    print(MergeMessages.VERIFICATION_IN_PROGRESS)
    print()
    print(status_line)
    print(MergeMessages.VERIFICATION_WORKING_TREE)
    print(f"  領先 main：{ahead} 個 commit")
    print(f"  落後 main：{behind} 個 commit")
    print()

    # 輸出任何警告
    for warning in warnings:
        print(warning)
        print()


def _print_existing_worktrees() -> None:
    """
    格式化列出所有現有的 worktree（含 Ticket ID）

    遍歷所有 worktree，提取 Ticket ID 並輸出清單。
    主要用於錯誤訊息（找不到指定 Ticket）。
    """
    existing_worktrees = get_worktree_list()
    existing = []
    for wt in existing_worktrees:
        extracted_id = _extract_ticket_id_from_worktree(wt)
        if extracted_id:
            branch = wt.get("branch", "")
            existing.append(f"  - {extracted_id} ({branch})")

    if existing:
        print("目前存在的 worktree：")
        for item in existing:
            print(item)


def _merge_build_warnings_list(ahead: int, behind: int, status_msg: str) -> list[str]:
    """
    根據 metrics 和狀態訊息構建警告清單

    W16 修復：認知負擔指數 = 7 (<= 10)

    Args:
        ahead: branch 領先 main 的 commit 數
        behind: branch 落後 main 的 commit 數
        status_msg: Ticket 狀態訊息（可為空）

    Returns:
        list[str]: 警告訊息列表
    """
    warnings = []
    if status_msg:
        warnings.append(status_msg)
    if ahead == 0:
        warnings.append(MergeMessages.NO_NEW_COMMITS.format(base=DEFAULT_BASE_BRANCH))
    return warnings


def _merge_collect_warnings_for_branch(branch_name: str, ticket_id: str) -> tuple[int, int, list[str]]:
    """
    計算 ahead/behind 並根據 metrics 收集警告訊息

    W16 修復：認知負擔指數 = 6 (<= 10)

    Args:
        branch_name: 分支名稱
        ticket_id: Ticket ID

    Returns:
        tuple[int, int, list[str]]: (ahead, behind, warnings)
    """
    ahead, behind = get_worktree_ahead_behind(branch_name, DEFAULT_BASE_BRANCH)

    # 檢查 Ticket 狀態降級警告
    _, status_msg = _merge_validate_ticket_status(ticket_id)

    warnings = _merge_build_warnings_list(ahead, behind, status_msg or "")
    return ahead, behind, warnings


def _merge_validate_preconditions(
    ticket_id: str,
    worktree_path: str
) -> bool:
    """
    驗證 merge 前置條件（Ticket 狀態和 working tree 乾淨）

    W16 修復：認知負擔指數 = 9 (<= 10)

    Args:
        ticket_id: Ticket ID
        worktree_path: worktree 絕對路徑

    Returns:
        bool: 驗證通過

    若驗證失敗，會直接 print 錯誤訊息
    """
    # 驗證 Ticket 狀態
    can_continue, msg = _merge_validate_ticket_status(ticket_id)
    if not can_continue:
        print(msg)
        return False

    return _merge_working_tree_ok(worktree_path)


def _merge_working_tree_ok(worktree_path: str) -> bool:
    """merge 前置的 working tree 檢查：乾淨回 True；有變更或 git status 失敗時印出原因並回 False。"""
    try:
        is_clean, uncommitted = _check_working_tree_clean(worktree_path)
    except WorkingTreeStatusUnavailable as exc:
        print(MergeMessages.WORKING_TREE_STATUS_UNAVAILABLE.format(reason=exc))
        return False
    if not is_clean:
        print(MergeMessages.DIRTY_WORKING_TREE.format(count=uncommitted))
        return False
    return True


def _merge_find_by_branch(branch: str) -> Optional[dict]:
    """以分支名查詢合併對象：有 worktree 回傳其 dict；無 worktree 但分支存在回傳 path=None；皆無回傳 None。"""
    for wt in get_worktree_list():
        if wt.get("branch") == branch:
            return wt
    ok, _ = run_git_command(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"])
    return {"path": None, "branch": branch} if ok else None


def _merge_log_pre_acceptance(label: str, reason: str, tag: str = "合併前驗收") -> None:
    """旗標與理由輸出並追加到 .claude/logs/worktree-merge.log（合併前驗收、略過合併前測試共用）。"""
    line = f"[{tag}] target={label} reason={reason}"
    print(line)
    try:
        log_dir = Path(_main_root()) / ".claude" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "worktree-merge.log", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] worktree-merge 日誌寫入失敗：{exc}\n")


def _merge_log_line(line: str) -> None:
    """追加一行到 .claude/logs/worktree-merge.log 並寫 stderr（不進 stdout）。"""
    sys.stderr.write(f"{line}\n")
    try:
        log_dir = Path(_main_root()) / ".claude" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "worktree-merge.log", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n")
    except OSError as exc:
        sys.stderr.write(f"[WARNING] worktree-merge 日誌寫入失敗：{exc}\n")


_INTENT_SUFFIX = re.compile(r"(?<!\\)::(?:read|write)$")
_LIST_ITEM = re.compile(r"^\s+-\s+['\"]?(.*?)['\"]?\s*$")


def _parse_frontmatter_where_files(text: str) -> Optional[list]:
    """從原始票檔 frontmatter 取 where.files 條目（去 ::read／::write 後綴與引號）；無該欄回傳 None。"""
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    in_where = in_files = False
    entries: list = []
    for line in text[3:end].splitlines():
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")):
            in_where, in_files = line.startswith("where:"), False
        elif in_where and line.strip() == "files:":
            in_files = True
        elif in_where and in_files:
            match = _LIST_ITEM.match(line)
            if not match:
                in_files = False
            else:
                entries.append(match.group(1))
        elif in_files:
            in_files = False
    return entries if in_files or entries else None


def _query_ticket_raw(ticket_id: str) -> str:
    """以 `ticket show <id> -r` 取原始票檔；失敗拋 TicketStatusUnavailable。"""
    try:
        result = subprocess.run(
            ["ticket", "show", ticket_id, "-r"], capture_output=True, text=True,
            timeout=TICKET_QUERY_TIMEOUT, cwd=str(get_project_root()),
        )
    except subprocess.TimeoutExpired as exc:
        raise TicketStatusUnavailable(f"ticket CLI 查詢逾時（{TICKET_QUERY_TIMEOUT} 秒）") from exc
    except FileNotFoundError as exc:
        raise TicketStatusUnavailable("找不到 ticket CLI") from exc
    if result.returncode != 0:
        raise TicketStatusUnavailable(
            f"ticket show 失敗（結束碼 {result.returncode}）：{_error_line(result.stderr + result.stdout)}")
    return result.stdout


def _branch_changed_files(branch_name: str) -> list:
    """分支相對 base 的改動檔（`git diff --name-only base...branch`，三點，merge-base 起算）。"""
    ok, out = _git_out(["diff", "--name-only", f"{DEFAULT_BASE_BRANCH}...{branch_name}"], _main_root())
    if not ok:
        raise TicketStatusUnavailable(f"git diff 失敗：{out}")
    return [ln for ln in out.splitlines() if ln]


def _covered_by_where(path: str, entries: list) -> bool:
    """path 與條目相同，或條目是目錄且 path 位於其下（條目可帶或不帶結尾 /）。"""
    bare = [_INTENT_SUFFIX.sub("", e).rstrip("/") for e in entries]
    return any(path == e or path.startswith(e + "/") for e in bare)


def _merge_hint_missing_where_files(ticket_id: str, branch_name: str) -> list:
    """送閘預檢：分支改動檔不在票 where.files 內者印出並提示 set-where；只提示不阻擋。

    讀不到票或 git diff 失敗時印警告並寫日誌；票沒有 where.files 時只寫日誌。票自身 md 不算漏列。
    Returns: 漏列檔案清單（略過時為空）。
    """
    try:
        entries = _parse_frontmatter_where_files(_query_ticket_raw(ticket_id))
        changed = _branch_changed_files(branch_name)
    except (TicketStatusUnavailable, OSError, subprocess.SubprocessError) as exc:
        _merge_log_line(f"[where.files 比對] 略過 {ticket_id}：{exc}")
        print(MergeMessages.WHERE_FILES_NOT_COMPARED.format(ticket_id=ticket_id, reason=exc))
        return []
    if entries is None:
        _merge_log_line(f"[where.files 比對] 略過 {ticket_id}：票檔沒有 where.files")
        return []
    own_md = f"/tickets/{ticket_id}.md"
    changed = [p for p in changed if not p.endswith(own_md)]
    write_entries = [e for e in entries if not e.endswith("::read")]
    read_entries = [e for e in entries if e.endswith("::read")]
    rest = [p for p in changed if not _covered_by_where(p, write_entries)]
    readonly = [p for p in rest if _covered_by_where(p, read_entries)]
    missing = [p for p in rest if p not in readonly]
    if missing or readonly:
        _print_where_hint(ticket_id, entries, missing, readonly)
    return missing


def _print_where_hint(ticket_id: str, entries: list, missing: list, readonly: list) -> None:
    """印漏列與唯讀被改兩份清單，共用一行單一逗號分隔 --files 的補登命令。"""
    files = [f"{p}::write" if f"{p}::read" in entries else None for p in readonly]
    rewritten = [f"{e[:-6]}::write" if e[:-6] in readonly else e for e in entries]
    appended = [f"{p}::write" for p, f in zip(readonly, files) if f is None]
    sections = []
    if missing:
        sections.append(MergeMessages.WHERE_FILES_MISSING_LIST.format(
            ticket_id=ticket_id, files="\n".join(f"  - {p}" for p in missing)))
    if readonly:
        sections.append(MergeMessages.WHERE_FILES_READONLY_MODIFIED.format(
            files="\n".join(f"  - {p}" for p in readonly)))
    print("\n".join(sections))
    print(MergeMessages.WHERE_FILES_SET_WHERE.format(
        ticket_id=ticket_id, args=shlex.quote(",".join([*rewritten, *appended, *missing]))))


def _merge_resolve_target(
    ticket_id: Optional[str], branch: Optional[str], pre_acceptance_reason: Optional[str]
) -> Optional[tuple[dict, str, str]]:
    """解析合併對象並做前置驗證。回傳 (worktree, branch_name, label)；驗證失敗回傳 None（訊息已輸出）。"""
    if branch:
        worktree = _merge_find_by_branch(branch)
        if worktree is None:
            print(f"[阻擋] 找不到分支 {branch}")
            return None
        if worktree.get("path") and not _merge_working_tree_ok(worktree["path"]):
            return None
        return worktree, branch, branch

    worktree = _validate_and_find_worktree(ticket_id)
    if worktree is None:
        return None
    if pre_acceptance_reason:
        if not _merge_working_tree_ok(worktree["path"]):
            return None
    elif not _merge_validate_preconditions(ticket_id, worktree["path"]):
        return None
    return worktree, worktree.get("branch", f"feat/{ticket_id}"), ticket_id


def cmd_merge(
    ticket_id: Optional[str],
    pre_merge_check: "Optional[PreMergeCheck]" = None,
    *,
    branch: Optional[str] = None,
    pre_acceptance_reason: Optional[str] = None,
    skip_gate_reason: Optional[str] = None,
    gate_runner: "Optional[SuiteRunner]" = None,
    message: Optional[str] = None,
    ticket: Optional[str] = None,
) -> int:
    """
    merge 子命令 — 前置驗證後以隔離索引 CAS 直接完成合併

    合併 commit 訊息：message 非空時原文使用（含換行與 trailer）；否則在預設訊息
    `Merge branch '<分支>'` 後附 `(<票號>)`，票號取 ticket 參數，缺省為 ticket_id；
    兩者皆無時維持預設訊息。

    對象由 ticket_id 或 branch 指定（branch 用於萃取不到 ticket ID 的 worktree-agent-<id>，
    不查票狀態）。有票號時（ticket_id，或 branch 帶 ticket）比對該票 where.files，只提示不阻擋。
    預設要求票 completed 且 working tree 乾淨；pre_acceptance_reason 非空時
    允許票未 completed（合併前驗收），旗標與理由寫入日誌。落後 base 僅提示，不阻擋；
    衝突由 merge_branch_cas 中止且 ref 不變。pre_merge_check 為可注入的合併前檢查掛點；
    未注入時預設掛上合併前全套件閘門（merge_gate.MergeGate，gate_runner 可替換套件執行器），
    skip_gate_reason 非空時略過閘門，旗標與理由寫入日誌。

    Returns:
        int: exit code（0 合併成功，1 驗證失敗或合併中止）
    """
    target = _merge_resolve_target(ticket_id, branch, pre_acceptance_reason)
    if target is None:
        return 1
    _worktree, branch_name, label = target

    ahead, behind = get_worktree_ahead_behind(branch_name, DEFAULT_BASE_BRANCH)
    warnings = _merge_build_warnings_list(ahead, behind, "")
    if pre_acceptance_reason:
        _merge_log_pre_acceptance(label, pre_acceptance_reason)
    elif ticket_id and not branch:
        _, status_msg = _merge_validate_ticket_status(ticket_id)
        warnings = _merge_build_warnings_list(ahead, behind, status_msg or "")
    scope_ticket = ticket if branch else ticket_id
    if scope_ticket:
        _merge_hint_missing_where_files(scope_ticket, branch_name)
    if behind > 0:
        warnings.append(
            f"[提示] 分支落後 {DEFAULT_BASE_BRANCH} {behind} 個 commit，"
            "由三方合併處理；衝突時將中止且 ref 不變。"
        )

    _merge_build_output(label, branch_name, ahead, behind, warnings,
                        _merge_ticket_status_line(branch, pre_acceptance_reason))
    print()
    print(MergeMessages.MERGE_EXECUTING.format(branch=branch_name, base=DEFAULT_BASE_BRANCH))
    merge_message = _compose_merge_message(branch_name, message, ticket or ticket_id)
    max_retries = None
    if pre_merge_check is None:
        if skip_gate_reason is not None:
            if not skip_gate_reason.strip():
                print(MergeMessages.SKIP_GATE_NEEDS_REASON)
                return 1
            _merge_log_pre_acceptance(label, skip_gate_reason, tag="略過合併前測試")
        else:
            pre_merge_check = MergeGate(_main_root(), runner=gate_runner)
            max_retries = GATE_MAX_RETRIES
    cleanup_args = cleanup_suggestion_args(ticket_id, branch)
    if isinstance(pre_merge_check, MergeGate):
        return _merge_through_gate(pre_merge_check, branch_name, cleanup_args, max_retries, merge_message)
    outcome = merge_branch_cas(branch_name, repo=_main_root(), pre_merge_check=pre_merge_check,
                               max_retries=max_retries, message=merge_message, exempt_paths=is_reuse_exempt)
    return _print_merge_outcome(outcome, cleanup_args)


def cleanup_suggestion_args(ticket_id: Optional[str], branch: Optional[str]) -> str:
    """合併成功後建議的 `/worktree cleanup` 參數：依合併方式給 cleanup 實際接受的形態。

    以分支合併者印 `--branch <quoted>`（cleanup 的位置參數只收票號），以票號合併者印票號。
    """
    if branch:
        return f"--branch {shlex.quote(branch)}"
    return ticket_id or ""


def _compose_merge_message(branch_name: str, message: Optional[str], ticket: Optional[str]) -> Optional[str]:
    """決定合併 commit 訊息：明示 message 優先；否則有票號時附在預設訊息後；皆無回傳 None。"""
    if message and message.strip():
        return message
    if ticket:
        return f"Merge branch '{branch_name}' ({ticket})"
    return None


_BATCH_LANDED = "[合併] 分支已由 {via} 寫入 {commit}；本行程不重複同步共用 checkout"
_GUARD_RELAY_HEADER = "[worktree merge] reference-transaction 輸出："


def _merge_through_gate(
    gate: MergeGate, branch_name: str, cleanup_args: str, max_retries: Optional[int],
    message: Optional[str] = None,
) -> int:
    """經合併閘門合併，並在閘門開始與結束各記一行（stdout 與 worktree-merge.log）。

    名額未取得（預估拒絕、等待逾時、訊號）是預期內結果：說明行已由名額閘門輸出，這裡只回傳
    其結束碼（拒絕／逾時為 125）；其餘例外記一行「中止」後原樣再拋，保留 traceback。
    """
    root = _main_root()
    ok, base_head = _git_out(["rev-parse", DEFAULT_BASE_BRANCH], root)
    base_head = base_head if ok else "未知"

    def record(phase: str, commit: str, result: Optional[str] = None, **cause: str) -> None:
        line = gate_line(phase, DEFAULT_BASE_BRANCH, branch_name, commit, result, gate.batch_id, **cause)
        emit_gate_line(root, line)

    record("開始", base_head)
    try:
        conflict = precheck_merge_conflict(branch_name, DEFAULT_BASE_BRANCH, root)
        if conflict:  # 排隊前即知必敗：不占名額佇列
            print(MergeMessages.MERGE_FAILED.format(error=conflict))
            record("結束", base_head, GATE_PRECHECK_CONFLICT)
            return 1
        record("預檢", base_head, GATE_PRECHECK_CLEAR)
        outcome = merge_branch_cas(branch_name, repo=root, pre_merge_check=gate, max_retries=max_retries,
                                   message=message, exempt_paths=is_reuse_exempt,
                                   batch=gate.batch_hooks(branch_name, DEFAULT_BASE_BRANCH, message),
                                   hold=gate.hold(branch_name, DEFAULT_BASE_BRANCH))
    except SlotWaitRefused as refused:
        # 等待逾時或被取消時，領導者可能已寫入本票：以「分支是 target 祖先」為準，不回報失敗
        outcome = gate.landed_outcome(DEFAULT_BASE_BRANCH, require_claim=False)
        if outcome is None:
            record("結束", base_head, GATE_REFUSED if refused.exit_code == 125 else GATE_ABORTED)
            return refused.exit_code
    except KeyboardInterrupt:
        landed = gate.landed_outcome(DEFAULT_BASE_BRANCH, require_claim=False)
        if landed is not None:
            print(_BATCH_LANDED.format(via=landed.via, commit=landed.commit_sha))
        record("結束", landed.commit_sha if landed else base_head, GATE_WRITTEN if landed else GATE_ABORTED)
        raise
    except BaseException:  # 非預期例外與中斷：留一行紀錄後原樣再拋
        record("結束", base_head, GATE_ABORTED)
        raise
    if outcome.ok:
        record("結束", outcome.commit_sha, GATE_WRITTEN)
    else:
        record("結束", base_head, gate_result_label(outcome.kind), cause=outcome.cause)
    return _print_merge_outcome(outcome, cleanup_args)


def _print_merge_outcome(outcome: MergeOutcome, cleanup_args: str) -> int:
    if not outcome.ok:
        print(MergeMessages.MERGE_FAILED.format(error=outcome.error))
        return 1
    if outcome.via:  # 他方已寫入並同步共用 checkout：不重複同步與核對
        print(_BATCH_LANDED.format(via=outcome.via, commit=outcome.commit_sha))
        print(MergeMessages.MERGE_SUCCESS.format(cleanup_args=cleanup_args))
        return 0
    bad, transient = _verify_three_planes(_main_root(), outcome.synced, outcome.commit_sha, outcome.own_files)
    print(MergeMessages.CAS_RESULT.format(
        commit=outcome.commit_sha, attempts=outcome.attempts, synced=len(outcome.synced), bad=len(bad)))
    for path in outcome.skipped:
        print(MergeMessages.CAS_SKIPPED_FILE.format(path=path))
    for path in bad:
        print(MergeMessages.CAS_PLANE_MISMATCH.format(path=path))
    for path in transient:
        print(MergeMessages.CAS_PLANE_TRANSIENT.format(path=path))
    if outcome.guard_stderr.strip():
        print(f"{_GUARD_RELAY_HEADER}\n{outcome.guard_stderr.rstrip()}")
    print(MergeMessages.MERGE_SUCCESS.format(cleanup_args=cleanup_args))
    return 0


# ===== 共用驗證函式 =====


def _validate_and_find_worktree(ticket_id: str) -> Optional[dict]:
    """
    驗證 Ticket ID 格式並查詢對應的 worktree

    此函式提取 cmd_merge 和 cmd_cleanup 中的共同驗證模式。
    若驗證失敗，會直接輸出錯誤訊息；若 worktree 不存在，也會輸出錯誤訊息並列出現有 worktree。

    Args:
        ticket_id: Ticket ID 字串

    Returns:
        Optional[dict]: 若驗證成功且 worktree 存在，返回 worktree dict；
                       若驗證失敗或 worktree 不存在，返回 None（錯誤訊息已輸出）
    """
    # Step 1: 驗證 Ticket ID 格式
    if not is_valid_ticket_id(ticket_id):
        print(CommonMessages.INVALID_TICKET_ID_FORMAT.format(ticket_id=ticket_id))
        return None

    # Step 2: 查詢對應的 worktree
    worktree = _find_target_worktree(get_worktree_list(), ticket_id)
    if worktree is None:
        print(CommonMessages.WORKTREE_NOT_FOUND.format(ticket_id=ticket_id))
        print()
        _print_existing_worktrees()
        return None

    return worktree


# ===== cleanup 子命令相關函式 =====


def _check_working_tree_clean(worktree_path: str) -> tuple[bool, int]:
    """
    檢查 worktree 的 working tree 是否乾淨

    共用檢查函式，用於 merge 和 cleanup 子命令。

    Args:
        worktree_path: worktree 絕對路徑

    Returns:
        tuple[bool, int]:
            - bool: True 表示乾淨（無未 commit 變更），False 表示有變更
            - int: 未 commit 變更數量

    Raises:
        WorkingTreeStatusUnavailable: git status 失敗；呼叫端（閘門）須阻擋並印出原因
    """
    uncommitted = get_worktree_uncommitted_count(worktree_path)
    return (uncommitted == 0, uncommitted)


# ===== cleanup 子命令（實作在 cleanup_command） =====
#
# cleanup_command 自本模組匯入共用函式，本模組若在頂層匯入它會形成循環匯入，
# 故以模組層 __getattr__（PEP 562）延遲轉出：`worktree_manager.<名稱>` 與
# `from worktree_manager import <名稱>` 仍可取得。轉出只保住取用，保不住 patch：
# 測試要替換 cleanup 的函式或它查找的名稱，patch cleanup_command。
# WORKTREE_REMOVE_TIMEOUT_SECONDS 是測試注入點，只留在 cleanup_command，不轉出。

_CLEANUP_REEXPORTS = frozenset({
    "_ancestor_pids",
    "_branch_delete_failure_message",
    "_branch_delivered",
    "_caller_is_inside",
    "_cleanup_check_level1",
    "_cleanup_check_level2",
    "_cleanup_check_level2_and_3",
    "_cleanup_check_level3",
    "_cleanup_classify_worktrees",
    "_cleanup_execute",
    "_cleanup_execute_and_report",
    "_cleanup_filter_feature_worktrees",
    "_cleanup_find_by_branch",
    "_cleanup_handle_lock",
    "_cleanup_print_initial_header",
    "_cleanup_print_scan_report",
    "_cleanup_recover",
    "_cleanup_scan_all",
    "_cleanup_single",
    "_cleanup_target_arg",
    "_cleanup_verify_all_gates",
    "_delete_branch",
    "_dispatch_not_removable_reason",
    "_dispatch_points_to",
    "_gate_category",
    "_inspect_lock",
    "_is_branch_merged_to_base",
    "_is_branch_pushed",
    "_load_dispatches",
    "_lock_holder_alive",
    "_lock_not_removable_reason",
    "_lock_pid",
    "_main_checkout_not_removable_reason",
    "_parent_pid",
    "_parse_worktree_lock",
    "_print_merged_plan",
    "_recovery_unmet_conditions",
    "_scratch_files",
    "_ticket_not_removable_reason",
    "_timed_git_remove",
    "_tree_not_removable_reason",
    "cmd_cleanup",
    "cmd_cleanup_if_removable",
    "cmd_cleanup_merged",
    "not_removable_reasons",
})


def _load_cleanup_command():
    """載入 cleanup_command（套件與 scripts 目錄兩種執行情境）。"""
    try:
        from . import cleanup_command
    except ImportError:
        import cleanup_command
    return cleanup_command


def __getattr__(name: str):
    if name in _CLEANUP_REEXPORTS:
        return getattr(_load_cleanup_command(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _dispatch_cleanup(args) -> int:
    """cleanup 子命令的參數互斥檢查與分派；新旗標的互斥違反以 2 結束。"""
    if args.merged:
        if args.ticket_id or args.branch or args.force or args.unlock or args.if_removable:
            print(CleanupMessages.MERGED_EXCLUSIVE)
            return 2
        return _load_cleanup_command().cmd_cleanup_merged()
    if args.if_removable:
        if not args.ticket_id or args.branch:
            print(CleanupMessages.IF_REMOVABLE_NEEDS_TICKET)
            return 2
        return _load_cleanup_command().cmd_cleanup_if_removable(args.ticket_id)
    if args.ticket_id and args.branch:
        print("[錯誤] cleanup 的 <ticket-id> 與 --branch 擇一，不可同時指定")
        return 1
    return _load_cleanup_command().cmd_cleanup(
        args.ticket_id, force=args.force, branch=args.branch, unlock=args.unlock
    )


# ===== 主程式入口 =====


def main():
    """主程式入口 - 支援 create 和 status 子命令"""
    import argparse

    parser = argparse.ArgumentParser(
        description="Git Worktree 管理工具 - 從 Ticket ID 自動推導分支名和路徑"
    )

    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # create 子命令
    create_parser = subparsers.add_parser(
        "create",
        help="建立新 worktree"
    )
    create_parser.add_argument(
        "ticket_id",
        help="Ticket ID (格式：<version>-W<wave>-<seq>)"
    )
    create_parser.add_argument(
        "--base",
        default=DEFAULT_BASE_BRANCH,
        help=f"基礎分支，預設為 {DEFAULT_BASE_BRANCH}"
    )
    create_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只顯示操作，不執行"
    )

    # status 子命令
    status_parser = subparsers.add_parser(
        "status",
        help="查看 worktree 狀態"
    )
    status_parser.add_argument(
        "ticket_id",
        nargs="?",
        help="可選：指定查詢特定 Ticket ID"
    )

    # merge 子命令
    merge_parser = subparsers.add_parser(
        "merge",
        help="前置驗證並輸出 git merge 指令"
    )
    merge_parser.add_argument(
        "ticket_id",
        nargs="?",
        help="Ticket ID (格式：<version>-W<wave>-<seq>)；與 --branch 擇一"
    )
    merge_parser.add_argument(
        "--branch",
        help="以分支名指定合併對象（如 worktree-agent-<id>），不查票狀態"
    )
    merge_parser.add_argument(
        "--skip-gate",
        metavar="REASON",
        help="略過合併前全套件閘門（須帶理由，理由寫入日誌）"
    )
    merge_parser.add_argument(
        "--message", "-m",
        help="合併 commit 訊息（原文使用，可含換行與 trailer）；省略則用預設訊息"
    )
    merge_parser.add_argument(
        "--ticket",
        metavar="TICKET_ID",
        help="票號：預設訊息附上 (<票號>)；以 <ticket-id> 合併時自動帶入；--message 優先"
    )
    merge_parser.add_argument(
        "--pre-acceptance",
        metavar="REASON",
        help="合併前驗收：票未 completed 也允許合併，理由寫入日誌"
    )

    # cleanup 子命令
    cleanup_parser = subparsers.add_parser(
        "cleanup",
        help="三閘門安全清理 worktree"
    )
    cleanup_parser.add_argument(
        "ticket_id",
        nargs="?",
        help="可選：指定清理特定 Ticket（若省略則掃描所有 worktree）"
    )
    cleanup_parser.add_argument(
        "--branch",
        help="以分支名指定清理對象（如 worktree-agent-<id>），與 ticket_id 擇一"
    )
    cleanup_parser.add_argument(
        "--force",
        action="store_true",
        help="略過 Level 2（未 push）和 Level 3（未合併）警告（Level 1 永不可繞過）"
    )

    cleanup_parser.add_argument(
        "--unlock",
        action="store_true",
        help="worktree 被鎖時解鎖後再移除（預設遇鎖停手；鎖可能屬仍在使用的代理人）"
    )
    cleanup_parser.add_argument(
        "--merged",
        action="store_true",
        help="清除全部可清的 worktree 與分支（票終態、乾淨、已併入、無他人鎖與派發）"
    )
    cleanup_parser.add_argument(
        "--if-removable",
        action="store_true",
        help="指定票號：可清就清，不可清印理由並以 0 結束"
    )

    args = parser.parse_args()

    if args.command == "create":
        return cmd_create(
            args.ticket_id,
            base=args.base,
            dry_run=args.dry_run
        )
    elif args.command == "status":
        return cmd_status(args.ticket_id)
    elif args.command == "merge":
        if bool(args.ticket_id) == bool(args.branch):
            print("[錯誤] merge 需指定 <ticket-id> 或 --branch 其中之一")
            return 1
        return cmd_merge(
            args.ticket_id, branch=args.branch, pre_acceptance_reason=args.pre_acceptance,
            skip_gate_reason=args.skip_gate, message=args.message, ticket=args.ticket,
        )
    elif args.command == "cleanup":
        return _dispatch_cleanup(args)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
