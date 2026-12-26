#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""
Bash Git Add Broad Guard Hook - PreToolUse Hook

功能: 偵測廣域 git add / git stage（`.` / `./` / `:/` / 萬用字元 / 尾斜線
      目錄 / `-A`｜`--all` / `-u`｜`--update` 等無法靜態列舉為具體檔案的
      pathspec），且目前 git index 存在未提交變更時 DENY，阻擋 PC-092 型
      跨 ticket 汙染（廣域 add 把不屬於本次工作、擁有者尚未 commit 的變更
      一併掃入 staged）。

Hook Event: PreToolUse
Matcher: Bash
Decision: DENY（exit 2，stderr 訊息）| allow（無輸出）

Source: PC-092 執行期防線補位（提交側守衛既有裁決的 add 側對稱延伸，
        經多視角審查後修正判準資料選擇與三類漏放）

============================================================
背景與定位（沿用提交側守衛既有裁決，理由同源不重複論證）
============================================================
提交側守衛 bare-commit-guard-hook.py 已對「裸 git commit 併吞他人 staged
檔案」建立完整設計裁決。本 hook 是 add 側的對稱補位：PC-092 壞狀態不只
發生在 commit 當下，廣域 add 本身已把其他人尚未 commit 的變更一併掃進
共用 index，是更早的攔截點——雖非取代提交側守衛，但能在 stage 階段就
攔下風險，不必依賴後續是否有人記得用 path-limited commit 補救。
bash-git-protected-branch-guard-hook.py 雖也解析 `git add`，但目的是保護
分支寫入判定，且該 hook 自陳廣域 add 形式「無法靜態列舉」而不處理（見該
檔 add-and-commit 串接繞道章節）；本 hook 要處理的正是它明文排除的那一類。

============================================================
判準（多視角審查修正：移除並行派發依賴，直接對齊壞狀態定義）
============================================================
壞狀態定義本身沒有「並行派發中」這個條件——「共用 index 中出現不屬於
本次工作、且擁有者尚未提交的變更被置入 staged」，任何時候只要廣域 add
遇上目前已有未提交變更，risk 就成立：即使前一個 agent 已結束派發，只要
其變更仍未 commit，同一命令仍造成一模一樣的汙染。原設計曾以
`.claude/dispatch-active.json` 是否有活躍記錄分級 DENY/WARN，但那是
代理訊號不是不變量，且 WARN 對 AI agent 無約束力已四次實證（見提交側
守衛裁決記錄）。故判準改為：**廣域 add（pathspec 無法靜態列舉為具體
檔案）且目前存在未提交變更 → 一律 DENY，不分並行與否**；無未提交變更
時廣域 add 本身無害（沒有東西可污染），直接放行。移除對
dispatch-active.json 的依賴後，判決分支數不增反減。

「廣域」的判定方式同步修正為「pathspec 是否可靜態列舉為具體檔案」，
不可列舉即視為廣域——取代原本的硬編清單式判斷。硬編清單無法涵蓋
`./`、`:/`、萬用字元、尾斜線目錄（如 `src/`）、`git stage`（官方別名）
等與 `.`/`-A`/`-u` 等價的寫法，見 `_is_literal_pathspec_token`。

豁免通道：worktree 隔離（目標 repo 為 git worktree，擁有獨立 index，
與主 repo 共用 index 無關，PC-092 語意不成立）自然豁免，不設顯式 marker。

============================================================
結構性限制（既有同類 hook 共通探針結論，非本 hook 新增，須明示避免誤判覆蓋範圍）
============================================================
PreToolUse Bash hook 僅檢視 Bash 工具收到的**字面命令字串**
（tool_input.command），不追蹤該命令執行時內部產生的子行程呼叫。CLI 內部
以 Python subprocess 呼叫 `git add` 的路徑對本 hook 結構性不可見，與同類
既有 hook 的偵測模型一致。**Action**：若未來需要覆蓋 CLI 內部呼叫 git add
的路徑，攔截點應設在該 CLI 本身（呼叫 subprocess 前的入口做檢查），不要
為此擴充本檔案的字面命令解析——PreToolUse 時機結構上看不到子行程呼叫，
往這個方向硬做只會不斷追加特例卻不可能真正涵蓋。

============================================================
既有守衛的引用誤報與本 hook 的防範設計（解析層已收斂至共用 lib）
============================================================
派發前實測發現：bare-commit-guard-hook.py 對 heredoc 內文中「描述」提交
命令的文字字面（而非實際要執行的命令）誤判為真實命令，導致寫入操作類
CLI 呼叫被誤擋。成因是該 hook 當時對命令做全字串子字串比對，無法區分
「這是要執行的命令」與「這是在描述命令的文字」。

本 hook 從一開始即避免重演同一缺陷，採 argv 結構解析而非全字串子字串
比對。三個 Bash git 守衛（本檔、bare-commit-guard-hook.py、
bash-git-protected-branch-guard-hook.py）各自解析出的「什麼算一次 git
呼叫」定義曾經互不相同，已收斂至 `.claude/lib/git_command_parse.py` 的
`find_git_invocations()`——本檔不再自行維護 heredoc 剝離、換行正規化、
tokenize、語句切分等解析細節，機制說明見該共用模組 docstring；本檔僅
保留「什麼算廣域 add」的判決邏輯（`_is_broad_add`）。

============================================================
範疇邊界（刻意不做，非遺漏，比照 bare-commit-guard-hook.py 同類邊界）
============================================================
- 目標 repo 取共用解析的 `effective_dir`：以 payload cwd 為基準，依語句前的
  `cd` 與全部 `-C` 串接（2026-11-13 起；原本只看第一個 `-C`，子 shell
  `(cd <他 repo> && git add -A)` 會改讀 session repo，誤放與誤擋同時存在）。
- 目錄含變數、命令替換等無法靜態解析時擋下，要求改用字面路徑（落在阻擋側；
  原本會讀 session repo 或因路徑不存在而放行）。
- 解析出的目錄不是 git repo 時（git 本身也會失敗），沿用修改前的目標
  （`-C` 第一個路徑，無則 hook 行程 cwd）。
- worktree 豁免判定依上述目標 repo 當下的 git-dir / git-common-dir 差異。
- 短選項組合（如 `-vA`、`-uv`）僅掃描是否含 `A` 或 `u` 字元即視為命中，
  可能對「恰好命中字母但語意不同」的極端組合誤判。方向安全（誤判方向是
  「該擋的沒擋」或「保守多擋」而非放過真正的廣域 add）。
- 前綴包裹、引號不平衡失敗語意、
  多語句解析已由共用 lib 層處理，見下方 main() 的處置說明。

============================================================
交互風險（記錄不修）
============================================================
worktree-auto-commit-hook.py 內有現役的廣域 add 呼叫，其安全論證前提是
「無活躍代理人」，與本 hook（原設計）的觸發條件互為鏡像——移除
dispatch-active.json 依賴後，本 hook 已不再共享同一前提失準風險，但
worktree-auto-commit-hook.py 本身的前提仍待該 hook 自身覆核，非本票範圍。
"""

import json
import shlex
import sys
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib import setup_hook_logging, run_hook_safely, read_json_from_stdin
from lib.git_command_parse import (
    GitInvocation,
    find_git_invocations,
    is_literal_pathspec_token,
)
from lib.hook_io import BLOCK_REASON_FALLBACK, build_text_or_fallback
from lib.git_utils import (
    run_git_command,
    get_uncommitted_files_strict,
    FileStatus,
    GitStatusError,
)


# git add/stage 無法靜態列舉的 flag（目錄列舉語意，需實際檔案系統狀態）
_ADD_UNENUMERABLE_FLAGS = {
    "-A", "--all", "-u", "--update", "-i", "--interactive", "-p", "--patch",
    "-e", "--edit", "-N", "--intent-to-add",
}

# 供訊息顯示的廣域 flag 提示（單一來源組出，避免各處手寫重複）
_BROAD_FLAG_HINT = "、".join(
    ["`.`", "`./`", "`:/`", "萬用字元", "尾斜線目錄", "-A/--all", "-u/--update"]
)


_PATHSPEC_FROM_FILE = "--pathspec-from-file"
_PATHSPEC_FILE_NUL = "--pathspec-file-nul"


def _resolve_base_dir(entry: GitInvocation, cwd: Optional[str]) -> Path:
    """清單檔與其中相對路徑的解析基準：git 實際作用目錄，缺省為 hook 的 cwd。"""
    base = Path(cwd) if cwd else Path.cwd()
    if entry.effective_dir:
        eff = Path(entry.effective_dir)
        base = eff if eff.is_absolute() else base / eff
    return base


def _fallback_logger():
    """直接呼叫 `_is_broad_add` 且未傳 logger 時的備援（main 一律傳 named logger）。"""
    import logging
    return logging.getLogger("bash-git-add-broad-guard")


def _report_list_read_failure(list_file: str, exc: Exception, logger) -> None:
    """R5：讀清單失敗不靜默（規則 4）：stderr + 日誌；呼叫端據此視為廣域。"""
    message = f"[bash-git-add-broad-guard] 無法讀取清單檔 {list_file}：{exc}，視為廣域"
    logger.warning(message)
    print(message, file=sys.stderr)


def _list_entries(text: str, nul_separated: bool) -> List[str]:
    """切出清單條目。非 NUL 模式 git 會去掉行尾 CR（R3），這裡同樣剝除，
    否則目錄條目帶 `\\r` 使 is_dir() 為 False 而繞過。NUL 模式 git 不剝，不處理。"""
    if nul_separated:
        return [e for e in text.split("\0") if e]
    return [e for e in (line.rstrip("\r") for line in text.split("\n")) if e]


def _entry_is_enumerable(entry_path: str, nul_separated: bool, base_dir: Path) -> bool:
    """單一清單條目是否為具體檔案（形式：literal、非 magic、非 C 引號、非磁碟目錄）。"""
    if not is_literal_pathspec_token(entry_path):
        return False
    if entry_path.startswith(":"):
        return False
    if not nul_separated and entry_path.startswith('"'):
        return False
    return not (base_dir / entry_path).is_dir()


def _list_rewritten_in_same_command(list_file: str, command: Optional[str]) -> bool:
    """R2：清單檔名在整條命令中出現超過一次，視為同命令改寫或複用清單。

    hook 在命令執行前讀檔，同命令先改寫清單再 add 時讀到舊內容（TOCTOU）。
    以檔名（basename）計次，涵蓋相對／絕對路徑混用的寫入；兩個 add 共用同一
    清單也會命中，屬保守多擋（拆成各自一個 Bash 呼叫即可）。"""
    if not command or list_file == "-":
        return False
    name = Path(list_file).name
    return bool(name) and command.count(name) > 1


def _pathspec_file_is_enumerable(
    list_file: str, nul_separated: bool, base_dir: Path, logger=None
) -> bool:
    """`--pathspec-from-file` 的清單檔內容是否全為可靜態列舉的具體檔案。

    判準與命令列逐一列舉一致（`is_literal_pathspec_token`），另補三項檔案形式
    才有的檢查：`:` 開頭的 magic pathspec、磁碟上實為目錄的條目（清單內的
    `.claude` 與命令列 `git add .claude` 等價，是目錄層級 add）、非 NUL 模式下
    被 C 引號包住的條目（無法在此安全還原，保守視為不可列舉）。
    stdin（`-`）無法靜態讀取、檔案不存在或讀取失敗、清單為空，一律視為廣域。
    """
    if list_file == "-":
        return False
    path = Path(list_file)
    if not path.is_absolute():
        path = base_dir / path
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _report_list_read_failure(list_file, exc, logger or _fallback_logger())
        return False
    entries = _list_entries(text, nul_separated)
    if not entries:
        return False
    return all(_entry_is_enumerable(e, nul_separated, base_dir) for e in entries)


def _parse_add_args(args: List[str]) -> Tuple[bool, bool, Optional[str], bool, List[str]]:
    """掃描 add 引數。

    Returns:
        (命中不可列舉 flag 或 pathspec, 是否見到 pathspec, 清單檔, NUL 模式, 命令列 pathspec)
    """
    saw_pathspec = False
    list_file: Optional[str] = None
    nul_separated = False
    skip_next = False
    cli_paths: List[str] = []
    for index, arg in enumerate(args):
        if skip_next:
            skip_next = False
            continue
        if arg == "--":
            continue
        if arg in _ADD_UNENUMERABLE_FLAGS:
            return True, saw_pathspec, list_file, nul_separated, cli_paths
        if arg == _PATHSPEC_FILE_NUL:
            nul_separated = True
            continue
        if arg.startswith(_PATHSPEC_FROM_FILE + "="):
            list_file = arg.split("=", 1)[1]
            continue
        if arg == _PATHSPEC_FROM_FILE:
            if index + 1 >= len(args):
                return True, saw_pathspec, list_file, nul_separated, cli_paths
            list_file = args[index + 1]
            skip_next = True
            continue
        if arg.startswith("--"):
            continue  # 其餘長 flag 不影響列舉（如 --verbose --dry-run）
        if arg.startswith("-") and len(arg) > 1:
            if "A" in arg[1:] or "u" in arg[1:]:
                return True, saw_pathspec, list_file, nul_separated, cli_paths
            continue  # 其餘短 flag（如 -v）不影響列舉
        if not is_literal_pathspec_token(arg):
            return True, saw_pathspec, list_file, nul_separated, cli_paths
        saw_pathspec = True
        cli_paths.append(arg)
    return False, saw_pathspec, list_file, nul_separated, cli_paths


def _is_broad_add(
    entry: GitInvocation,
    cwd: Optional[str] = None,
    command: Optional[str] = None,
    logger=None,
) -> bool:
    """判定 git add 呼叫是否為廣域 add：pathspec 是否可靜態列舉為具體檔案，
    不可列舉（含目錄 / 萬用字元 / 特殊 pathspec / 廣域 flag）即視為廣域。

    `--pathspec-from-file=<檔>` 讀取清單檔內容後以同一判準判定（見
    `_pathspec_file_is_enumerable`）；清單檔須在命令執行前已存在，
    同一命令內才產生的清單讀不到，視為廣域。"""
    broad, saw_pathspec, list_file, nul_separated, cli_paths = _parse_add_args(entry.args)
    if broad:
        return True
    logger = logger or _fallback_logger()
    if cli_paths and not entry.dir_unknown:
        # R31：無尾斜線的既有目錄（如 `.claude`）是目錄層級 add，與清單條目判準一致
        base_dir = _resolve_base_dir(entry, cwd)
        if any((base_dir / path).is_dir() for path in cli_paths):
            return True
    if list_file is not None:
        if entry.dir_unknown:
            return True  # 目標目錄未知，清單檔與其條目都無從解析
        if _list_rewritten_in_same_command(list_file, command):
            logger.warning("清單檔 %s 在同一命令內另有出現（可能改寫），不信任既有內容", list_file)
            return True
        if not _pathspec_file_is_enumerable(
            list_file, nul_separated, _resolve_base_dir(entry, cwd), logger
        ):
            return True
        saw_pathspec = True
    return not saw_pathspec  # 無任何具體 pathspec（如裸 `git add`）視為廣域


def _is_target_worktree(cwd: Optional[str]) -> bool:
    """判定目標 repo（cwd 或 -C 路徑）是否為 git worktree（非主 repo）。

    在 worktree 中 `git rev-parse --git-dir` 與 `--git-common-dir` 不同
    （前者含 /worktrees/name），在主 repo 中兩者相同。讀取失敗時保守回傳
    False（非 worktree，不豁免，方向安全）。
    """
    success_common, common_dir = run_git_command(
        ["rev-parse", "--git-common-dir"], cwd=cwd
    )
    if not success_common:
        return False
    success_dir, git_dir = run_git_command(["rev-parse", "--git-dir"], cwd=cwd)
    if not success_dir:
        return False
    return Path(common_dir).resolve() != Path(git_dir).resolve()


def _is_git_dir(path: str) -> bool:
    """目錄是否位於 git repo 內（rev-parse 成功即是）。"""
    success, _ = run_git_command(["rev-parse", "--git-dir"], cwd=path)
    return success


def _resolve_target_dir(
    entry: GitInvocation, logger
) -> Tuple[Optional[str], bool]:
    """取廣域 add 實際作用的目錄。

    Returns:
        (目標目錄, 是否無法靜態解析)。目標為 None 代表 hook 行程 cwd。
    """
    if entry.dir_unknown:
        return None, True
    legacy = entry.dash_c_path
    target = entry.effective_dir or legacy
    if target and target != legacy and not _is_git_dir(target):
        # 解析出的目錄不在 git repo 內，git add 本身會失敗；沿用修改前的目標
        logger.info("effective_dir 不在 git repo 內，沿用修改前的目標: %s -> %s", target, legacy)
        return legacy, False
    return target, False


def _build_unknown_dir_message(broad_command: str) -> str:
    """目標目錄無法靜態解析時的 deny 訊息。"""
    return "\n".join([
        "[bash-git-add-broad-guard] 廣域 git add 的目標目錄無法靜態解析",
        "",
        f"命令：{broad_command}",
        "",
        "`cd` 或 `-C` 的目錄含變數、命令替換、`cd -` 等，hook 在命令執行前",
        "看不出 add 會作用在哪個 repo，也就無法確認該 repo 有沒有不該納入的變更。",
        "",
        "請改用展開後的字面絕對路徑重新執行，例如：git -C /abs/path add <檔案>",
    ])


def _build_status_failure_message(broad_command: str, reason: str) -> str:
    """git status 失敗時的 deny 訊息：失敗原因 + 重試方式。"""
    return "\n".join([
        "[廣域 git add 被阻擋：git status 執行失敗]",
        "",
        f"被攔截的命令：{broad_command}",
        f"失敗原因：{reason}",
        "",
        "hook 無法確認目前有沒有他方未提交的變更，廣域 add 可能把它們一併 stage，",
        "故保守阻擋，不當作「無變更」放行。",
        "",
        "重試方式：先排除 git status 失敗的原因（路徑是否為 git repo、git 是否可用、",
        "index 是否損壞），再重新執行同一命令；或改用精準 add（git add <檔案>）。",
    ])


def _build_pathspec_review_command(uncommitted: List[FileStatus]) -> str:
    """依目前未提交變更組出**待人工篩選**的 add pathspec 骨架（rename 取新路徑）。

    刻意不稱「可直接複製」：hook 無法判斷這些檔案哪些屬於當前工作，若把
    這串路徑包裝成「照做即正確」的命令，讀者字面執行就會把他人未提交的
    變更一併 stage——那正是本 hook 要防的 PC-092 壞狀態本身。此函式只
    負責把 porcelain 轉成骨架文字，是否使用、如何刪減由讀者自行判斷
    （見 _build_deny_message 的措辭）。
    """
    paths: List[str] = []
    for entry in uncommitted:
        path = entry.file_path
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        paths.append(shlex.quote(path))

    if not paths:
        return "git add <你 ticket 相關的檔案>"

    shown = paths[:10]
    skeleton = "git add " + " ".join(shown)
    if len(paths) > 10:
        skeleton += f"  # 另有 {len(paths) - 10} 筆同樣需要判斷歸屬，未列出不代表可略過"
    return skeleton


def _build_deny_message(broad_command: str, uncommitted: List[FileStatus]) -> str:
    """組出 DENY 訊息：被攔截命令優先呈現，接理由，再給待篩選的 pathspec 骨架。

    骨架命令刻意不稱「可直接複製」——見 _build_pathspec_review_command
    docstring：hook 無法知道哪些檔案屬於當前工作，若暗示照做即正確，
    讀者字面執行就會複製出本 hook 要防的壞狀態本身。
    """
    status_lines = [str(entry) for entry in uncommitted]
    status_block = "\n".join(f"  {line}" for line in status_lines[:10])
    if len(status_lines) > 10:
        status_block += f"\n  ...（另 {len(status_lines) - 10} 筆）"

    review_command = _build_pathspec_review_command(uncommitted)

    return (
        "[廣域 git add 被阻擋]\n\n"
        f"被攔截的命令：{broad_command}\n\n"
        "理由：目前 git index 有未提交變更，廣域 add"
        f"（{_BROAD_FLAG_HINT} 等無法靜態列舉為具體檔案的 pathspec）會把"
        "其中不屬於本次工作、且擁有者尚未 commit 的變更一併 stage，造成 "
        "PC-092 型跨 ticket 汙染——此判定不依賴是否有並行派發活躍記錄"
        "（WARN 對 AI agent 無約束力已四次實證，見提交側守衛裁決記錄）。\n\n"
        "目前未提交變更（git status --porcelain）：\n"
        f"{status_block}\n\n"
        "只有以下三條路徑，沒有第四條：\n"
        "  1. 改用精準 add——下方是目前所有未提交檔案組成的骨架命令，"
        "本 hook 無法判斷哪些屬於你的工作，執行前請逐筆確認並"
        "刪去不屬於本次工作的路徑，不要照原樣執行：\n"
        f"     {review_command}\n"
        "  2. 整批但範圍已確認（如 sync-pull 的 delta）：先以獨立一個 Bash 呼叫產出"
        "路徑清單檔（`git ls-files -z -m -d -o --exclude-standard -- <範圍> > sync-pull-paths.lst`），"
        "再以另一個 Bash 呼叫 `git add --pathspec-from-file=sync-pull-paths.lst --pathspec-file-nul`；"
        "清單檔用 repo 根目錄的相對路徑（不用 /tmp，Windows Git Bash 上守衛讀不到），"
        "commit 後刪除。清單須在 add "
        "命令執行前已存在，內容全為具體檔案（無目錄、萬用字元、`:` 開頭），"
        "stdin（`-`）形式不放行。\n"
        "  3. 確需整批加入所有變更，改在 worktree 隔離環境操作"
        "（各自獨立 index，不受本守衛限制）。\n"
    )


def _print_deny(builder, logger) -> None:
    """deny 已判定後輸出理由；組裝失敗改印固定文字，結束碼仍由呼叫端回 2。"""
    text = build_text_or_fallback(
        builder, BLOCK_REASON_FALLBACK, "bash-git-add-broad-guard", logger)
    print(text, file=sys.stderr)


def main() -> int:
    """Hook 主邏輯：廣域 add 且目前有未提交變更即 DENY，worktree 豁免。"""
    logger = setup_hook_logging("bash-git-add-broad-guard")

    try:
        input_data = read_json_from_stdin(logger)
    except (json.JSONDecodeError, EOFError):
        logger.warning("無法解析 stdin JSON，放行")
        return 0

    if not input_data:
        return 0

    tool_name = input_data.get("tool_name", "")
    if tool_name != "Bash":
        return 0

    tool_input = input_data.get("tool_input") or {}
    raw_command = tool_input.get("command", "") or ""
    if not raw_command:
        return 0

    invocations = find_git_invocations(
        raw_command, {"add"}, base_dir=input_data.get("cwd") or None, scan=True
    )
    if invocations is None:
        # 無法安全 tokenize（未閉合引號等）：既有設計選擇 fail-open——
        # 無法靜態確認時傾向不誤擋非本 hook 意圖攔截的命令，簽名收斂後
        # 明確判斷（不再與「可解析但無命中」的空清單混淆），語意不變。
        logger.debug("命令無法安全解析（未閉合引號等），fail-open 放行")
        return 0
    if not invocations:
        logger.debug("命令不含 git add/stage 呼叫，放行")
        return 0

    broad_entry: Optional[GitInvocation] = None
    for entry in invocations:
        if _is_broad_add(entry, input_data.get("cwd") or None, raw_command, logger):
            broad_entry = entry
            break

    if broad_entry is None:
        logger.debug("命令含 git add 但 pathspec 皆可靜態列舉，放行")
        return 0

    broad_command = " ".join(broad_entry.statement)
    target_cwd, dir_unknown = _resolve_target_dir(broad_entry, logger)
    if dir_unknown:
        logger.warning("廣域 git add 目標目錄無法靜態解析，阻擋：%s", broad_command)
        _print_deny(lambda: _build_unknown_dir_message(broad_command), logger)
        return 2
    logger.info("廣域 git add 目標目錄：%s", target_cwd or "(hook 行程 cwd)")

    if _is_target_worktree(target_cwd):
        logger.debug("目標 repo 為 worktree 隔離環境，豁免放行")
        return 0

    try:
        uncommitted = get_uncommitted_files_strict(cwd=target_cwd)
    except GitStatusError as exc:
        # fail-closed：無法確認有無他方未提交變更時，不能當作「無變更」放行
        logger.warning("git status 失敗，廣域 git add 保守阻擋：%s（%s）", broad_command, exc)
        reason = str(exc)
        _print_deny(lambda: _build_status_failure_message(broad_command, reason), logger)
        return 2
    if not uncommitted:
        logger.debug("廣域 add 但目前無未提交變更，無汙染風險，放行")
        return 0

    logger.warning(
        "廣域 git add 被阻擋（未提交變更數=%d）：%s",
        len(uncommitted), broad_command,
    )
    _print_deny(lambda: _build_deny_message(broad_command, uncommitted), logger)
    return 2


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "bash-git-add-broad-guard"))
