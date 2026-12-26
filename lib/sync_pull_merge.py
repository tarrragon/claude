"""上游 delta 計算、三方合併、PC 撞號與版本位址對齊、delta 套用與回滾，及各 sync_pull 模組共用的底層工具（自 sync-claude-pull.py 純搬移）。"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lib.skill_version_diff import (
    LOC_CHANGELOG,
    LOC_DUNDER,
    LOC_PLUGIN,
    LOC_PYPROJECT,
    check_skill_versions,
    extract_frontmatter_metadata_version,
    replace_frontmatter_metadata_version,
)
from lib.sync_conflict_residue import (
    REMOTE_ONLY,
    SYNC_CONFLICTS_DIR,
)
from lib.sync_exclude_manifest import (
    _is_skill_path,
    is_preserved as _is_preserved,
    should_exclude_on_pull as should_exclude,
    should_exclude_skill,
)


# ============================================================================
# Constants
# ============================================================================

REPO_URL = "https://github.com/tarrragon/claude.git"

# Git clone timeout protection (in seconds)
# L1：三方合併需完整 git 歷史（git diff BASE HEAD / git show BASE:path），
# shallow clone 取不到 base commit；改用較寬的 300s timeout 容納 full / blob:none clone。
GIT_CLONE_TIMEOUT_SECONDS = 300

# 三方合併衝突暫存目錄（M3：local-only，不推送）：SYNC_CONFLICTS_DIR 定義在
# lib/sync_conflict_residue.py，頂部匯入。

# 版本檔衝突自動採 upstream 的白名單（相對 .claude/ 的路徑）。
# 背景：push 腳本只 bump 遠端 repo 的 VERSION / CHANGELOG.md，本地副本永遠 stale，
# 屬每次 pull 必重演的系統性衝突，無人工判斷價值。自動採 upstream 時仍寫
# .sync-conflicts/ 對照副本（含衝突標記），保留人工事後檢視的依據。
VERSION_FILES_TAKE_UPSTREAM = frozenset({"VERSION", "CHANGELOG.md"})
GIT_HTTP_LOW_SPEED_LIMIT_BYTES = "1000"
GIT_HTTP_LOW_SPEED_TIME_SECONDS = "30"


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

    # 暫存 clone 的工作樹須與 blob 同為 LF，否則系統層 core.autocrlf=true 會使
    # _is_crlf_checkout 的換行正規化失效而產生假衝突（#158）。clone -c 寫入新 repo，
    # 之後在該 clone 內的 checkout 也沿用。
    clone_command = ["git", "clone", "-c", "core.autocrlf=false"]

    # 先嘗試 blob:none partial clone（保留 commit graph，blob lazy fetch）
    result = subprocess.run(
        [*clone_command, "--filter=blob:none", REPO_URL, str(temp_dir)],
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
            [*clone_command, REPO_URL, str(temp_dir)],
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
        result = run_git(["config", key, value], cwd=str(temp_dir))
        if result.returncode != 0:
            sys.stderr.write(
                f"[sync-pull] 無法關閉暫存 clone 的 {key}（{result.stderr.strip()}）；"
                "大量讀取時 clone 可能損壞，屆時依錯誤訊息處置\n"
            )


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


def _blob_read_action(detail: str) -> str:
    """依 stderr 特徵回傳 blob 讀取失敗的判定與處置文字（clone 損壞或網路錯誤）。"""
    if _is_clone_corruption(detail):
        return (
            "判定為暫存 clone 損壞（非網路問題，單純重跑通常無效）；"
            "處置：以 GIT_CONFIG_COUNT 等環境變數關閉 gc.auto 與 "
            "maintenance.auto 後重跑 sync-pull（見 tarrragon/claude#143）"
        )
    return "判定為網路錯誤；處置：確認網路與上游 remote 可達後重跑 sync-pull"


class BaseBlobReadError(RuntimeError):
    """base 版本的檔案存在但讀取失敗（與「base 無此路徑」不同）。"""

    def __init__(self, sha: str, rel_path: str, stderr: bytes) -> None:
        detail = stderr.decode("utf-8", errors="replace").strip()
        super().__init__(
            f"無法讀取 base {sha[:12]} 的 {rel_path}（{detail}）；"
            f"{_blob_read_action(detail)}，本次未套用任何變更"
        )


class PendingBaseBlobReadError(BaseBlobReadError):
    """pending base 版本的檔案讀取失敗；訊息標明是 pending base 並給 pending 專用處置。"""

    def __init__(self, sha: str, rel_path: str, stderr: bytes) -> None:
        detail = stderr.decode("utf-8", errors="replace").strip()
        header = f"無法讀取 pending base {sha[:12]} 的 {rel_path}（{detail}）；"
        if _is_clone_corruption(detail):
            RuntimeError.__init__(
                self, f"{header}{_blob_read_action(detail)}；本次未套用任何變更"
            )
            return
        RuntimeError.__init__(
            self,
            f"{header}"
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

    # autocrlf 工作區（#158）：本地為 CRLF、blob 為 LF。
    # 處理：比較前本地轉 LF，輸出再轉回 CRLF。
    # 目的：避免「只差換行」被判為本地修改。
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
    """本地全部換行皆為 CRLF、非二進位，且 base/upstream blob 皆無 CR 時，視為 autocrlf 檢出。

    換行混用（有單獨 LF）或含 NUL 位元組的檔不是 autocrlf 檢出，不做換行轉換。
    """
    if local_content is None or b"\x00" in local_content:
        return False
    crlf_count = local_content.count(b"\r\n")
    if crlf_count == 0 or crlf_count != local_content.count(b"\n"):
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


OVERRIDE_MARKER = ".skill-sync-override"

# 本次 pull 因帶 override 標記而略過的 skill：{skill 名: 標記相對 .claude 路徑}
_OVERRIDE_SKIPPED: dict[str, str] = {}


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
