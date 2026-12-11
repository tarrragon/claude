"""
路徑管理模組

提供專案根目錄、Tickets 目錄和 Ticket 檔案路徑的取得功能。
"""
# 防止直接執行此模組
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from .constants import WORK_LOGS_DIR, TICKETS_DIR, BACKLOG_VERSION
from .ui_constants import VERSION_PREFIX, VERSION_PREFIX_LENGTH

# git rev-parse 執行超時時限（秒）
GIT_TOPLEVEL_TIMEOUT = 5

#get_project_root() 程序內快取。CLI 每次呼叫為獨立 process，
# 快取生命週期即單次呼叫，解析結果在呼叫內為常數，語意安全（見
# get_project_root docstring「快取語意」段）。測試需在每個 test 前呼叫
# reset_project_root_cache() 清除，見 .claude/skills/ticket/conftest.py
# 的 _isolate_project_root autouse fixture。
_project_root_cache: Path | None = None

# get_ticket_state_root() 程序內快取（2026-09-02 新增，語意同 _project_root_cache）。
_ticket_state_root_cache: Path | None = None

# worktree 導回主倉庫的 [INFO] 提示是否已輸出（每程序一次；隨快取一併重置）。
_worktree_redirect_notice_emitted = False


def _git_toplevel() -> Path | None:
    """
    執行 git rev-parse --show-toplevel 取得當前 cwd 所屬的 git 工作樹根目錄。

    在 worktree 環境下回傳 worktree 自己的根目錄（git 標準行為），
    供 get_project_root() 偵測「當前是否在 worktree 中」。

    Returns:
        Path | None: git 工作樹根目錄；git 不可用 / 超時 / 失敗時回傳 None
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=GIT_TOPLEVEL_TIMEOUT
        )
        if result.returncode == 0:
            return Path(result.stdout.strip())
    except (FileNotFoundError, subprocess.TimeoutExpired):
        # git 命令不存在或超時，視為無法取得 git root
        pass
    return None


def _linked_worktree_root() -> Path | None:
    """
    偵測當前 cwd 是否位於 git 的「linked worktree」（git worktree add 建立），
    若是則回傳該 worktree 的根目錄；否則回傳 None。

    判據（git-native）：linked worktree 的 `--git-dir`（worktree 私有 .git 目錄）
    與 `--git-common-dir`（主 repo 共享 .git）不同；主 repo 本身兩者相同。
    此判據精確區分「真的在 worktree 中」與「只是 cwd 在主 repo」，
    避免誤把主 repo 當 worktree 而覆蓋 CLAUDE_PROJECT_DIR（根因 1 修復，
    且不破壞「CLAUDE_PROJECT_DIR 為主 repo 內測試 fixture」的既有契約）。

    Returns:
        Path | None: linked worktree 根目錄；非 worktree / git 不可用時回傳 None
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-dir", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=GIT_TOPLEVEL_TIMEOUT
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        # git 不可用 / 超時：無法判斷，視為非 worktree
        return None

    if result.returncode != 0:
        return None

    lines = result.stdout.strip().split("\n")
    if len(lines) < 2:
        return None

    # git 可能一個回絕對路徑、另一個回相對路徑（取決於 cwd 在 repo 的深度），
    # 兩者可能指向同一目錄。必須 resolve 為真實絕對路徑再比較，否則
    # 主 repo 子目錄會因字串不同被誤判為 linked worktree（實證）。
    git_dir = Path(lines[0].strip()).resolve()
    git_common_dir = Path(lines[1].strip()).resolve()
    # 主 repo：git_dir == git_common_dir；linked worktree：兩者不同
    if git_dir == git_common_dir:
        return None

    return _git_toplevel()


def get_project_root() -> Path:
    """
    取得專案根目錄（程序內快取）

    快取語意：本函式的解析結果在單次 CLI 呼叫（一個 process 的生命週期）內
    恆為常數——cwd 不會在同一 process 執行期間變更，環境變數與 git 拓樸亦然。
    首次呼叫解析並存入 module-level cache，後續呼叫直接回傳快取值，省去
    重複的 git subprocess 呼叫（量測：264 張 ticket 的載入路徑
    各呼叫一次、每次 2 個 git subprocess，合計 530 次佔總耗時 91.4%）。

    快取生命週期不可跨 process：不同 CLI 呼叫各自是獨立 process，無共享
    記憶體，故快取天然不會夾帶跨呼叫的過期值。測試環境同一 process 內
    執行多個 test case，須在每個 test 前呼叫 reset_project_root_cache()
    清除，見 `.claude/skills/ticket/conftest.py` 的 `_isolate_project_root`
    autouse fixture。

    Returns:
        Path: 專案根目錄路徑

    Examples:
        >>> root = get_project_root()
        >>> (root / "CLAUDE.md").exists() or (root / "go.mod").exists() or (root / "pubspec.yaml").exists()
        True
    """
    global _project_root_cache
    if _project_root_cache is not None:
        return _project_root_cache
    _project_root_cache = _resolve_project_root()
    return _project_root_cache


# CLI 程式碼自身位置；獨立成模組變數供測試替換（推導 code checkout 用）。
_CODE_FILE = Path(__file__)


def get_cli_code_root() -> Path:
    """取得 CLI 程式碼所在 checkout 的根目錄，供讀框架設定（registry、.claude/lib）。

    取根順序：
    1. 從本檔位置往上，第一個含 `.claude/lib` 的目錄（程式碼與設定同一 checkout，
       cwd-resolving shim 在 env=MAIN、cwd=WT 時也取 WT）。
    2. 找不到（uv tool 安裝的副本等無對應 checkout 的形態）：取 cwd 的 git 頂層。
    3. 仍找不到：退回 get_project_root()。

    限制：形態 2、3 下程式碼與設定可能分屬不同 checkout，無法保證一致。
    與 claude_lib_loader.current_project_root 無關（後者是 registry project 欄位
    比對鍵，維持純 git 頂層語意）。
    """
    for parent in _CODE_FILE.resolve().parents:
        if (parent / ".claude" / "lib").is_dir():
            return parent
    return _git_toplevel() or get_project_root()


def reset_project_root_cache() -> None:
    """清除 get_project_root() 的程序內快取（測試專用）。

    生產路徑不需呼叫——CLI 每次呼叫是獨立 process，快取隨 process 結束
    自然失效。pytest 測試在同一 process 內執行大量 test case，且多數測試
    仰賴 `.claude/skills/ticket/conftest.py` 的 `_isolate_project_root`
    autouse fixture 各自注入獨立的 CLAUDE_PROJECT_DIR（tmp 目錄）以避免
    跨測試污染真實 repo；若無此重置，第二個 test 起會沿用第一個 test 快取
    的舊 CLAUDE_PROJECT_DIR，使測試隔離失效。
    """
    global _project_root_cache
    _project_root_cache = None


def _resolve_project_root() -> Path:
    """實際解析專案根目錄（原 get_project_root 本體，供快取包裝呼叫）。

    搜尋優先級：
    0. 測試隔離逃生艙（`TICKET_SYSTEM_TEST_ISOLATION=1` 時）：直接採用
       CLAUDE_PROJECT_DIR，略過 worktree 偵測。僅供測試 fixture 使用（見
       `.claude/skills/ticket/conftest.py` 的 `_isolate_project_root`），
       生產路徑不設此旗標故不受影響（PC-BAL-022）。
    1. worktree 感知：當前位於 git linked worktree（git worktree add 建立）時，
       優先用該 worktree 的根目錄。避免 worktree 內的 ticket CRUD / append-log /
       auto-commit 因 CLAUDE_PROJECT_DIR 恆指向主 repo 而洩漏到主 repo（根因 1）。
    2. CLAUDE_PROJECT_DIR 環境變數（非 worktree 場景，維持原行為）
    3. git rev-parse --show-toplevel（git-native，未設環境變數時）
    4. 向上搜尋 CLAUDE.md（通用框架標準入口，支援 Go/混合型專案）
    5. 向上搜尋 go.mod（Go 專案）
    6. 向上搜尋 pubspec.yaml（Flutter 專案）
    7. fallback: Path.cwd()

    Returns:
        Path: 專案根目錄路徑
    """
    # 0. 測試隔離逃生艙：僅供 conftest 的 autouse fixture 使用，避免 pytest
    #    本身在 git linked worktree 內執行時，第 1 步的 worktree 偵測蓋過
    #    測試刻意注入的 CLAUDE_PROJECT_DIR 隔離（修復）。
    if os.environ.get("TICKET_SYSTEM_TEST_ISOLATION") == "1":
        isolated_dir = os.environ.get("CLAUDE_PROJECT_DIR")
        if isolated_dir:
            return Path(isolated_dir)

    # 1. worktree 感知（優先於 CLAUDE_PROJECT_DIR）：
    #    僅在「git linked worktree」中才覆蓋，主 repo（即使 cwd 在主 repo）不觸發。
    worktree_root = _linked_worktree_root()
    if worktree_root is not None:
        return worktree_root

    # 2. 環境變數優先（非 worktree 場景，維持原行為）
    claude_project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    if claude_project_dir:
        return Path(claude_project_dir)

    # 3. git rev-parse --show-toplevel（git-native，支援 worktree）
    git_root = _git_toplevel()
    if git_root is not None:
        return git_root

    # 向上搜尋標記檔案（依通用性排序）
    markers = ["CLAUDE.md", "go.mod", "pubspec.yaml"]
    current = Path.cwd()
    while current != current.parent:
        for marker in markers:
            if (current / marker).exists():
                return current
        current = current.parent

    return Path.cwd()


def get_tickets_dir_under_root(root: Path, version: str) -> Path:
    """
    在指定的專案根目錄下解析 Tickets 目錄路徑（純函式）。

    抽出自 get_tickets_dir 的階層式/flat 判斷邏輯：跨 worktree 掃描
    （ticket_builder.list_ticket_files_from_sibling_worktrees，解決跨
    worktree 並行 create 配出同一 ID 的問題）需要對「非目前 process 的
    get_project_root()」的其他 worktree 根目錄計算 tickets_dir，不能透過
    get_tickets_dir(version) 的全域 get_project_root() 解析（該函式恆指向
    呼叫端自己所在的 worktree）。

    支援階層式目錄結構：docs/work-logs/v{major}/v{major}.{minor}/v{version}/tickets/

    Args:
        root: 專案根目錄（可以是任意 worktree 的根目錄）。
        version: 版本號（可以帶 v 前綴，可以不帶）

    Returns:
        Path: 該 root 下的 Tickets 目錄路徑

    Examples:
        >>> from pathlib import Path
        >>> tickets_dir = get_tickets_dir_under_root(Path("/repo"), "0.31.0")
        >>> tickets_dir.name
        'tickets'
    """
    # backlog 不是 SemVer：目錄為 work-logs/backlog/tickets，不加 v 前綴、無階層
    if version == BACKLOG_VERSION:
        return root / WORK_LOGS_DIR / BACKLOG_VERSION / TICKETS_DIR

    # 標準化版本號（去掉 v 前綴再加回）
    bare_version = version.lstrip("v").lstrip(VERSION_PREFIX)
    versioned = f"{VERSION_PREFIX}{bare_version}"

    # 解析 major.minor 用於階層路徑。
    #新建 ticket 一律三層（避免未存在主版本建在 flat 造成殘留 +
    #   與三層規則不一致）。
    # issue #1 問題4：補既有 flat 結構（docs/work-logs/v{version}/
    #   tickets/）的「讀取」相容——hierarchical 存在用之；否則 flat 實際存在
    #   才回 flat（讀既有）；兩者皆不存在時 default hierarchical。新版本（flat
    #   不存在）仍一律三層，新建一律三層的不變式不破。
    parts = bare_version.split(".")
    if len(parts) >= 2:
        major = parts[0]
        minor = f"{parts[0]}.{parts[1]}"
        hierarchical = root / WORK_LOGS_DIR / f"v{major}" / f"v{minor}" / versioned / TICKETS_DIR
        if hierarchical.exists():
            return hierarchical
        flat = root / WORK_LOGS_DIR / versioned / TICKETS_DIR
        if flat.exists():
            return flat
        return hierarchical

    # 最終 safety net：版本字串無法解析 major.minor 時使用 flat 結構
    flat = root / WORK_LOGS_DIR / versioned / TICKETS_DIR
    return flat


def iter_ticket_dirs(root: Path) -> "list[Path]":
    """列出 root 下全部票目錄（flat、三層階層、backlog），路徑排序；work-logs 不存在回空清單。

    只回傳實際存在的 tickets 目錄。供需要「掃全部票」的呼叫端使用，取代各自拼
    `v*/tickets`、`v*/v*/v*/tickets` 的 glob（那些 glob 看不到 backlog）。
    """
    work_logs = root / WORK_LOGS_DIR
    if not work_logs.is_dir():
        return []
    dirs = set(work_logs.glob(f"v*/{TICKETS_DIR}")) | set(work_logs.glob(f"v*/v*/v*/{TICKETS_DIR}"))
    dirs.add(work_logs / BACKLOG_VERSION / TICKETS_DIR)
    return sorted(d for d in dirs if d.is_dir())


def get_tickets_dir(version: str) -> Path:
    """
    取得 Tickets 目錄路徑（ticket 狀態根目錄下的 tickets 目錄）

    支援階層式目錄結構：docs/work-logs/v{major}/v{major}.{minor}/v{version}/tickets/

    Args:
        version: 版本號（可以帶 v 前綴，可以不帶）

    Returns:
        Path: Tickets 目錄路徑

    Examples:
        >>> tickets_dir = get_tickets_dir("0.31.0")
        >>> tickets_dir.name
        'tickets'
    """
    return get_tickets_dir_under_root(get_ticket_state_root(), version)


def _resolve_git_common_dir_from_fs(start: Path) -> Optional[Path]:
    """以檔案系統解析 git common dir（不啟動子程序）；無法判定回傳 None。

    從 start 往上找第一個含 `.git` 的目錄：`.git` 為目錄即 common dir；
    為檔案（linked worktree）則讀 `gitdir:` 指向的目錄，再讀其下 `commondir`
    檔（可為相對路徑，相對於該 gitdir）。
    """
    start = start.resolve()
    for base in (start, *start.parents):
        dot_git = base / ".git"
        try:
            if dot_git.is_dir():
                return dot_git.resolve()
            if not dot_git.is_file():
                continue
            text = dot_git.read_text(encoding="utf-8").strip()
            if not text.startswith("gitdir:"):
                return None
            gitdir = Path(text[len("gitdir:"):].strip())
            if not gitdir.is_absolute():
                gitdir = base / gitdir
            commondir_file = gitdir / "commondir"
            if not commondir_file.is_file():
                return gitdir.resolve()
            common = Path(commondir_file.read_text(encoding="utf-8").strip())
            if not common.is_absolute():
                common = gitdir / common
            return common.resolve()
        except OSError:
            # 讀取失敗交由 caller 退回 git 子程序解析
            return None
    return None


def get_git_common_dir(cwd: Optional[Path] = None) -> Optional[Path]:
    """
    取得 git 的 common dir：所有 linked worktree 共用的 `.git` 目錄，
    可作為跨 worktree 共享狀態（如序列化鎖檔）的落點。

    與 _linked_worktree_root 的差異：後者只在「確認位於 linked worktree」
    時才回傳（回傳的是該 worktree 自己的根目錄）；本函式無條件回傳
    common dir 本身，主 repo 與任一 linked worktree 呼叫皆回傳同一絕對路徑
    （git-native 語意：common dir 對整個 repo 唯一）。

    Args:
        cwd: 執行 git 指令的工作目錄；None 時使用目前 process 的 cwd。

    Returns:
        Path | None: git common dir 的絕對路徑；非 git 環境 / git 不存在 /
            逾時 / 指令失敗時回傳 None（caller 應降級處理）。
    """
    fs_result = _resolve_git_common_dir_from_fs(
        cwd if cwd is not None else Path.cwd()
    )
    if fs_result is not None:
        return fs_result
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(cwd) if cwd is not None else None,
            capture_output=True,
            text=True,
            timeout=GIT_TOPLEVEL_TIMEOUT,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    raw = result.stdout.strip()
    if not raw:
        return None
    common_dir = Path(raw)
    if not common_dir.is_absolute():
        base = cwd if cwd is not None else Path.cwd()
        common_dir = base / common_dir
    return common_dir.resolve()


def get_ticket_state_root() -> Path:
    """
    取得 ticket 狀態操作（read/write ticket md、claim/append-log/set-acceptance
    等）應使用的根目錄（程序內快取，2026-09-02 新增）。

    快取語意：與 get_project_root() 的既有程序內快取相同——本函式的解析結果
    在單次 CLI 呼叫（一個 process 的生命週期）內恆為常數，cwd 與 git 拓樸不會
    在同一 process 執行期間變更。首次呼叫解析並存入 module-level cache，
    後續呼叫直接回傳快取值。

    Why（cProfile 量測，來源票 Problem Analysis）：本函式內部呼叫
    `_linked_worktree_root()`（每次執行 1 個 git subprocess），且被
    `get_ticket_path()` -> `get_tickets_dir()` 逐票呼叫一次。未快取前，
    `list_tickets()` 對全票池即產生等票數次的 git subprocess，實測合計占
    `list_tickets()` 總耗時約八成，是 conflicts --for/--among 票面讀取瓶頸
    的真正成因——frontmatter/YAML 解析僅占約一成。快取後同一 process 內僅
    需 1 次 git subprocess，N 票的重複呼叫成本歸零。

    測試需在每個 test 前呼叫 reset_ticket_state_root_cache() 清除，見
    `.claude/skills/ticket/conftest.py` 的 `_isolate_project_root` autouse
    fixture（與 reset_project_root_cache() 一併呼叫）。

    與 get_project_root() 的差異僅在 linked worktree 場景：get_project_root()
    優先回傳呼叫端自己所在 worktree 的根目錄（供程式碼/測試隔離使用）；本函式
    則反向回推「主倉庫」根目錄，使 ticket 狀態統一寫入單一位置。

    Why：ticket CLI 為 cwd-resolving shim，若 ticket 狀態沿用 get_project_root()
    的 worktree 感知，多個 worktree 隔離的 agent 各自把票面寫入自己的 worktree
    分支，PM 在主倉庫看不到最新狀態（觀察性失效），且 body 內容不會隨 worktree
    分支合併帶回主倉庫（受控實驗實測：並行派發的 worktree agent 全數出現票面
    分裂）。統一寫入主倉庫消除此分裂——單一事實來源。

    此函式僅影響 ticket 狀態的 root 解析（get_tickets_dir / get_ticket_path
    的呼叫鏈）；`ticket track commit`（程式碼提交）維持 resolve_project_cwd
    的原 worktree 感知行為不變，程式碼隔離不受影響。

    Returns:
        Path: linked worktree 場景回傳主倉庫根目錄（git-common-dir 的父目錄）；
            其餘場景委派 get_project_root()（含 CLAUDE_PROJECT_DIR、
            git rev-parse --show-toplevel、marker 搜尋、cwd fallback）。

    Examples:
        >>> root = get_ticket_state_root()
        >>> (root / "CLAUDE.md").exists() or (root / "go.mod").exists() or (root / "pubspec.yaml").exists()
        True
    """
    global _ticket_state_root_cache
    if _ticket_state_root_cache is not None:
        return _ticket_state_root_cache
    _ticket_state_root_cache = _resolve_ticket_state_root()
    return _ticket_state_root_cache


def reset_ticket_state_root_cache() -> None:
    """清除 get_ticket_state_root() 的程序內快取（測試專用）。

    生產路徑不需呼叫——CLI 每次呼叫是獨立 process，快取隨 process 結束
    自然失效。語意與 reset_project_root_cache() 相同（見該函式 docstring）。
    """
    global _ticket_state_root_cache, _worktree_redirect_notice_emitted
    _ticket_state_root_cache = None
    _worktree_redirect_notice_emitted = False


def _emit_worktree_redirect_notice(main_root: Path) -> None:
    """linked worktree 導回主倉庫時於 stderr 輸出一行 [INFO]（每程序一次）。

    Why：worktree 對票務寫入不構成隔離，導向無輸出會讓呼叫者誤把 worktree
    當實驗沙盒，寫入命令直接改到主倉庫的真票。提示只走 stderr，不影響 stdout。
    """
    global _worktree_redirect_notice_emitted
    if _worktree_redirect_notice_emitted:
        return
    _worktree_redirect_notice_emitted = True
    sys.stderr.write(
        f"[INFO] 偵測到 linked worktree，票務狀態改作用於主倉庫：{main_root}"
        "（worktree 不隔離票務寫入）\n"
    )


def _resolve_ticket_state_root() -> Path:
    """實際解析 ticket 狀態根目錄（原 get_ticket_state_root 本體，供快取包裝呼叫）。"""
    # 1. worktree 感知（與 get_project_root() 方向相反）：偵測到 linked
    #    worktree 時，回推主倉庫根目錄而非 worktree 自己的根目錄。
    #    非 worktree 場景一律委派 get_project_root()（步驟 2），使既有呼叫端
    #    對 get_project_root() 的 mock／CLAUDE_PROJECT_DIR 設定原樣生效
    #    ——本函式不重複 get_project_root() 的解析鏈，只在偵測到 worktree
    #    時才插入不同分支。
    if _linked_worktree_root() is not None:
        # 測試隔離逃生艙：僅在確實偵測到 worktree 時才需要考慮——pytest 本身
        # 若在 git linked worktree 內執行（如 .claude/worktrees/agent-*），
        # 下方 git-common-dir 回推會蓋過測試刻意注入的 CLAUDE_PROJECT_DIR
        # 隔離（get_project_root() 曾因同型風險洩漏測試治具的 ticket 檔案至
        # 真實 worktree，故沿用同一優先序修復方式）。非 worktree 場景不受
        # 此分支影響，讓步驟 2 委派 get_project_root() 走其自身逃生艙。
        #
        # 委派 get_project_root()（而非直接讀 CLAUDE_PROJECT_DIR）：worktree
        # 環境下先前直接讀環境變數會繞過測試對 get_project_root 的 mock
        # （mock 不在呼叫路徑上），造成大量測試在 worktree 環境下假失敗。
        # get_project_root() 本身的逃生艙分支（步驟 0）同樣檢查
        # TICKET_SYSTEM_TEST_ISOLATION/CLAUDE_PROJECT_DIR，行為等價，
        # 差異僅在於 mock 是否位於呼叫路徑上。
        if os.environ.get("TICKET_SYSTEM_TEST_ISOLATION") == "1":
            return get_project_root()

        # git-common-dir 是主倉庫的 .git 目錄本身（主 repo 與任一 linked
        # worktree 呼叫皆回傳同一絕對路徑，見 get_git_common_dir docstring），
        # 其父目錄即主倉庫根目錄。
        common_dir = get_git_common_dir()
        if common_dir is not None:
            _emit_worktree_redirect_notice(common_dir.parent)
            return common_dir.parent

    # 2. 非 worktree（或 git-common-dir 無法解析時的降級）：委派
    #    get_project_root() 既有解析鏈，行為與其一致。
    return get_project_root()


def get_ticket_path(version: str, ticket_id: str) -> Path:
    """
    取得 Ticket 檔案路徑

    優先傳回存在的 .md 檔案，次選 .yaml 檔案。
    若都不存在，預設傳回 .md 路徑。

    Args:
        version: 版本號
        ticket_id: Ticket ID（不含副檔名）

    Returns:
        Path: Ticket 檔案路徑

    Examples:
        >>> path = get_ticket_path("0.31.0", "<ticket-id>")
        >>> path.suffix
        '.md'
    """
    tickets_dir = get_tickets_dir(version)

    md_path = tickets_dir / f"{ticket_id}.md"
    yaml_path = tickets_dir / f"{ticket_id}.yaml"

    if md_path.exists():
        return md_path
    if yaml_path.exists():
        return yaml_path

    # 直接路徑落空：票可能已搬出出生版本目錄，改走全域索引
    indexed = _find_ticket_path_in_global_index(ticket_id)
    if indexed is not None and _frontmatter_version_matches(indexed, version):
        return indexed

    # 預設返回 .md 路徑
    return md_path


def _frontmatter_version_matches(ticket_path: Path, version: str) -> bool:
    """索引命中的票，其 frontmatter version 須與呼叫者明示的 version 相符。

    frontmatter 無 version 欄位或讀取失敗時視為相符（無從比對，不否決索引結果）。
    """
    try:
        text = ticket_path.read_text(encoding="utf-8")
    except OSError:
        return True
    if not text.startswith("---"):
        return True
    front = text.split("---", 2)[1] if text.count("---") >= 2 else ""
    for line in front.splitlines():
        if line.startswith("version:"):
            found = line.split(":", 1)[1].strip().strip("'\"")
            return found.lstrip("v") == version.lstrip("v")
    return True


def _find_ticket_path_in_global_index(ticket_id: str) -> Optional[Path]:
    """經 001.1.1 全域索引找票檔；hook_ticket 不可用時回傳 None。"""
    from .claude_lib_loader import load_claude_lib

    hook_ticket = load_claude_lib("hook_ticket")
    if hook_ticket is None:
        return None
    return hook_ticket.find_ticket_file(
        ticket_id, project_root=get_ticket_state_root()
    )


if __name__ == "__main__":
    from ticket_system.lib.messages import print_not_executable_and_exit
    print_not_executable_and_exit()
