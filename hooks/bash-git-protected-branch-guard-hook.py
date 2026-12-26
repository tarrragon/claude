#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""
Bash Git Protected-Branch Guard Hook - PreToolUse Hook

功能: 封閉 branch-verify-hook 的 Bash 層繞道路徑（PC-V1-012 實例），
並封閉後續發現的 add-and-commit 串接繞道。
branch-verify-hook 只註冊於 Edit/Write matcher，以 file_path 判斷保護分支；
Bash `git commit` 可達成同一後果（外部 repo 保護分支被寫入）卻不受檢查。
本 hook 專責 Bash 路徑，與 branch-verify-hook（Edit/Write 路徑）分離。

Hook Event: PreToolUse
Matcher: Bash
Decision: "allow"（無輸出，沿用 bash-edit-guard-hook 慣例）| "deny"

============================================================
方案取捨（原票 Solution 摘要，完整記錄見該 ticket md）
============================================================
選定：另建專責 Bash 守衛（而非擴充 branch-verify-hook 加 Bash matcher）。

理由：
1. 輸入形態不同 —— Edit/Write 的 tool_input 有 file_path，Bash 只有 command
   字串。混進同一 main() 需整段分支兩種形狀，膨脹既有已測試路徑的變更半徑
   （branch-verify-hook 的 Edit/Write 行為是「不可回歸項」，風險最高）。
2. Bash 是最高頻工具（已有 15 個 PreToolUse Bash hook），需要在昂貴解析前
   做便宜的前置判斷；獨立 hook 可讓非 git 命令在第一行 regex 後就短路，
   不需先經過 Edit/Write 路徑無關的程式碼。
3. 豁免清單語意仍須與 Edit/Write 路徑一致 —— 透過 lib/git_utils.py 的
   GENERIC_EXEMPT_EXACT（SSOT）共用，而非各自維護一份清單。

============================================================
add-and-commit 串接繞道與修復設計
============================================================
根因：PreToolUse 評估時機在 Bash 命令「執行前」。若命令為
`git add X && git commit`，hook 評估當下 `add` 尚未真正跑，`git diff --cached`
讀到的仍是「執行前」的舊狀態（空），命中舊版「無 staged 即 no-op」的假設——
該假設在串接情境不成立，commit 實際上會把 add 的檔案一併提交。

修復：不再只讀「當下」的 staged 狀態，改為從命令字串本身**額外推導**本次
commit 完成後會納入的檔案集合，三個來源取聯集：
1. commit 呼叫自身的明確 pathspec（如 `git commit README.md`）。
2. 同範圍內（同 -C 目標 repo字串 / 同子 shell）先出現的 `git add <path...>`
   之 path 引數（字面路徑，不含萬用字元 / `-A` / `.` 等目錄列舉語意）。
3. 呼叫當下已 staged 的檔案（沿用舊邏輯，涵蓋「commit 前已用獨立 Bash 呼叫
   add 過」的情況——這個來源本身沒有問題，問題出在「只看這個來源」）。

三者任一無法靜態列舉（萬用字元、`git add -A`/`.`、`git commit -a`/`-am`/
`--all`）→ **fail-closed**（deny，要求拆成獨立 Bash 呼叫）。這與舊版「無法
確認 staged 清單則 deny」是同一保守方向的延伸，但新增「無法從命令字串靜態
推導」也視為無法確認。`git commit -a`/`-am`/`--all` 一律 fail-closed（不嘗試
用 `git diff --name-only` 反推，理由：與同鏈的 `git add` 疊加時，何者最終被
`-a` 涵蓋在字串層無法可靠判定，寧可要求使用者明確拆分）。

三者皆可列舉且聯集為空集合 → 真正 no-op，放行（不誤擋，acceptance 3）。

============================================================
-C 目標 shell 展開語法繞道與修復設計
============================================================
根因：串接繞道修復落地後 PM 以 scratchpad 臨時 repo 實測，同一違規情境
（外部 repo 在保護分支、add 非豁免檔後 commit）依 `-C` 目標的字面形式產生
相反結果——目標為字面絕對路徑正確 deny；目標為 shell 變數（如
`git -C $T add x && git -C $T commit`）時靜默放行。成因：PreToolUse 時機看到
的是命令的**原始未展開文字**，`$T` 這個字面字串不以 `/` 開頭，舊版
`_resolve_repo_root` 判定「非絕對路徑」即回 None，`_resolve_cross_repo_
protected_target` 將 None 一律視為「無法解析，安全放行」——這與同 hook 對
pathspec 無法靜態列舉時採 fail-closed 的原則矛盾：兩種「不確定」情境本應
採同一保守方向。

修復：`_resolve_repo_root` 拆分「無法解析」的兩種成因，分別對應不同處置：
1. **含 shell 展開語法**（`$`/反引號/`~`）→ `outcome="shell_expansion"`，
   呼叫端 **fail-closed**（deny）。理由：這些字元的實際值只有 shell 真正
   執行時才知道，PreToolUse 時機的字面文字不可信，無法透過任何靜態手段
   確認其真實指向（Bash 工具的持久 shell 狀態、環境變數皆不透傳給 hook
   子行程，見下方殘留限制）。
2. **純粹不含展開語法但無法解析**（相對路徑、或指向不存在的字面絕對路徑）
   → `outcome="unresolvable"`，維持 **fail-open**（allow，沿用
   本 hook 既有邊界）。理由：該命令本身在真正執行時就會因路徑不存在
   而失敗，不需要 hook 額外把關。

**同命令字面賦值例外**：變數在同一命令內以字面值賦值一次且早於使用處時
（`W=/path; git -C $W commit`），以賦值結果判定目標；採用條件見
`.claude/lib/shell_literal_env.py`。展開值須指向既有 repo 的絕對路徑。

**其餘含展開語法的目標一律 fail-closed，不分是否恰好指向本專案**——
`os.environ` 不含 Bash 工具 shell 內的變數值，無從靜態得知。可改用字面
絕對路徑，或省略 `-C`（cwd 隱含形式不受本 hook 解析）。

同批修復 pathspec 解析誤把 shell 重導向 token（`2>`、`2>&1`、`>>` 等）當
路徑的問題（acceptance 5）：`_parse_literal_paths`/`_parse_commit_pathspec`
新增 `_is_shell_redirection_token()` 過濾，命中即略過（不計入路徑，也不
fail-closed——重導向 token 本身不影響「是否有未知內容待提交」的判斷）。
已知殘留：僅涵蓋「重導向符號單獨成 token」（如 `2>&1`），不含與路徑黏在
一起無空格的形式（如 `2>/dev/null`），此形式仍會被當作路徑列出（多報不
漏報，方向安全，未進一步處理）。

============================================================
範疇邊界（刻意不做，非遺漏）
============================================================
- 僅偵測 `git commit`。不含 merge/rebase/cherry-pick/revert/push——這些
  子命令在 write 前無法可靠取得「即將變更的檔案清單」，若要涵蓋需要不同的
  豁免判斷設計，留待實際發現繞道案例時再開票（quality-baseline 規則 5，
  非預先臆測擴大範疇）。
- 僅解析 `git -C <abs> commit` 與 `(cd <abs> && ... git commit ...)` 兩種
  明確表達目標 repo 的形式。cwd 隱含形式（無 -C、無 cd）不解析——Bash 工具
  的持久 cwd 對 hook 進程不可見，猜測會有誤判風險。未解析到明確目標 repo
  且不含 shell 展開語法時一律 allow（安全預設：寧可漏放，不誤擋本專案）。
- `-C`/`cd` 目標為相對路徑（不含展開語法）時不解析，維持 allow（同上理由）。
- `git add`/`git commit` 的路徑引數若含跳脫字元或無法被 `shlex.split` 正確
  切分（如未閉合引號），視為無法靜態列舉，fail-closed。

============================================================
效能設計
============================================================
`contains_git_word()`（共用 lib）為第一道便宜判斷（單一 regex 搜尋 "git"
字樣）。非 git 命令（Bash 工具最大宗）在此短路，不進入 `_find_write_
invocations()` 的完整解析，避免每次 Bash 呼叫都承擔完整解析成本。

============================================================
解析層收斂至共用 lib（後續修正）
============================================================
本 hook 原本自行維護 `git commit`/`git add` 呼叫的 regex 解析（
`_GIT_DASH_C_WRITE_RE`/`_SUBSHELL_GIT_WRITE_RE` 等），與另兩個 Bash git
守衛（bare-commit-guard-hook.py、bash-git-add-broad-guard-hook.py）各自
維護的解析邏輯屬同一類問題——三處對「什麼算一次 git 呼叫」的定義互不
相同，各自留下不同破口（本 hook 原本完全沒有 heredoc 剝離，逐字引用本
hook 攔截對象的文字若含 heredoc 本體理論上同樣可能誤判，只是此前未被
觀測到實際觸發案例）。已收斂至 `.claude/lib/git_command_parse.py` 的
`find_git_invocations()`：`_find_write_invocations()` 與 `_find_add_
rests()`（改名 `_find_add_invocations_in_scope()`）改為呼叫該共用函式，
本 hook 保留的是「-C / 子 shell cd 兩種目標 repo 表達形式」與「三來源
聯集判斷檔案集合」這兩層本 hook 專屬的判決邏輯，不下放給共用 lib（子
shell 範圍隔離需求是本 hook 獨有，見共用模組 `_split_statements` docstring
「範圍隔離」段的職責邊界說明）。

`_parse_literal_paths` / `_parse_commit_pathspec` 改吃已 tokenize 過的
token 清單（不再自行 `shlex.split`），未閉合引號的失敗語意上移至
`find_git_invocations` 層級（回傳 None，見共用模組「失敗語意」段），
兩函式的回傳語意收斂為只代表「明確不可列舉」（unenumerable_flags 命中 /
`is_literal_pathspec_token` 判定為廣域）。兩函式的廣域 pathspec 判準
統一改用 `is_literal_pathspec_token`（與 bash-git-add-broad-guard-hook.py
共用同一 SSOT）——本 hook 原本的判準只檢查字面 `.`，未涵蓋 `./` / `:/` /
尾斜線目錄，統一後這三類會改為正確 fail-closed（行為變化，非本次收斂
職責延伸，詳見 ticket Solution）。`_parse_commit_pathspec` 額外套用同一
判準亦使 `git commit .` 由「誤把 . 當成單一字面路徑」改為正確 fail-closed
（原設計缺口，非本次引入，詳見 ticket Solution）。

版本歷史補記（2026-09-30）：(1) 跨專案 deny 訊息由「checkout -b」改為
`git -C <repo> worktree add`，與「禁止在共用主工作樹切換分支」條款一致；
(2) `_parse_commit_pathspec` 辨識合併短旗標（-qm init 的 init 是訊息值，
值黏在旗標後如 -mq 則不吃下一 token）；(3) 共用 tokenizer 把 shlex 切開的
`2>&1` 還原為單一 token，消除 2 / 1 被列為 pathspec 的誤擋。
"""

import re
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib.git_command_parse import (
    GitInvocation,
    contains_git_word,
    find_git_invocations,
    is_literal_pathspec_token,
    is_shell_redirection_token,
    normalize_msys_path,
)
from lib.shell_literal_env import expand_known, literal_assignments, statement_index
from lib.git_utils import (
    GENERIC_EXEMPT_EXACT,
    find_target_repo,
    get_action_root,
    get_current_branch,
    get_project_root,
    is_protected_branch,
    run_git_command,
)
from lib import setup_hook_logging, run_hook_safely, read_json_from_stdin, emit_hook_output


# 目前僅涵蓋 commit（範疇邊界見檔頭說明）
WRITE_SUBCOMMANDS = frozenset({"commit"})

# 子 shell 內容擷取：本 hook 專屬需求（add+commit 同範圍關聯），不下放
# 共用 lib（見檔頭「解析層收斂至共用 lib」段的職責邊界說明）
_SUBSHELL_RE = re.compile(r"\(([^()]*)\)")
_SUBSHELL_CD_RE = re.compile(r"^\s*cd\s+(?P<repo>\S+)\s*(?:&&|;)")

# git add 無法靜態列舉的 flag（目錄列舉語意，需實際檔案系統狀態）
_ADD_UNENUMERABLE_FLAGS = {
    "-A", "--all", "-u", "--update", "-i", "--interactive", "-p", "--patch",
    "-e", "--edit", "-N", "--intent-to-add",
}

# git commit 會消耗下一個 token 作為值的 flag（該值不是 pathspec）
_COMMIT_VALUE_FLAGS = {
    "-m", "--message", "-c", "--reuse-message", "-C", "--reedit-message",
    "--fixup", "--author", "--date", "-F", "--file", "-t", "--template",
    "--squash",
}

# 需要值的短旗標字元（合併短旗標組尾端判斷用）
_SHORT_VALUE_FLAG_CHARS = frozenset("mcCFt")

# 短 flag 組合偵測：含 'a' 字元的短 flag（如 -a / -am / -av）視為隱含
# stage-all，一律 fail-closed（範疇邊界：不嘗試用 git diff --name-only 反推）
_SHORT_FLAG_RE = re.compile(r"^-[a-zA-Z]+$")

# -C/cd 目標含 shell 展開語法（$變數/`反引號`/~家目錄）時，
# PreToolUse 看到的是未展開的原始文字，無法信任其字面內容，須 fail-closed。
_SHELL_EXPANSION_RE = re.compile(r"[$`~]")


def _has_shell_expansion_syntax(s: str) -> bool:
    """判斷字串是否含 shell 展開語法（$/`` ` ``/~）。

    命令字串在 PreToolUse 時機為原始未展開文字，這些字元代表實際執行時
    的值會與此刻看到的字面文字不同，靜態比對其字面內容不可靠
    """
    if not s:
        return False
    return bool(_SHELL_EXPANSION_RE.search(s))


def _find_write_invocations(command: str) -> Optional[List[Dict[str, object]]]:
    """解析命令中的 git write 呼叫，改用共用 lib `find_git_invocations`。

    回傳 [{"repo_hint": str, "subcmd": str, "args": List[str],
           "scope_content": str|None}, ...]；回傳 None 表示命令（或其中
    某段子 shell 內容）無法安全 tokenize，呼叫端應 fail-closed（本 hook
    既有設計對「無法確認」的一貫反應，見檔頭 stage-all / 萬用字元 / shell
    展開語法等既有 fail-closed 案例）。

    涵蓋兩種目標 repo 表達形式（範疇邊界見檔頭）：
    1. `git -C <path> commit ...`（scope_content=None，代表「同範圍」的
       `git add` 需以相同 repo_hint 字串在整個命令內搜尋）
    2. `(cd <dir> && ... git commit ...)`（scope_content=該子 shell 內容，
       「同範圍」的 `git add` 只在此子 shell 內容內搜尋）

    repo_hint 可能是相對路徑或絕對路徑，是否可解析交由呼叫端
    `_resolve_repo_root()` 決定（相對路徑一律視為無法解析）。
    """
    invocations: List[Dict[str, object]] = []

    top_level = find_git_invocations(command, WRITE_SUBCOMMANDS, scan=True)
    if top_level is None:
        return None
    for inv in top_level:
        if inv.dash_c_path is None:
            continue  # cwd 隱含形式不解析（範疇邊界，見檔頭說明）
        invocations.append(
            {
                "repo_hint": inv.dash_c_path,
                "subcmd": inv.subcommand,
                "args": inv.args,
                "scope_content": None,
                "statement": inv.statement,
            }
        )

    for sub_match in _SUBSHELL_RE.finditer(command):
        content = sub_match.group(1)
        cd_match = _SUBSHELL_CD_RE.match(content.strip())
        if not cd_match:
            continue
        sub_invocations = find_git_invocations(content, WRITE_SUBCOMMANDS, scan=True)
        if sub_invocations is None:
            return None
        for inv in sub_invocations:
            if inv.dash_c_path is not None:
                continue  # 子 shell 內若改用 -C，已由上方 -C 分支涵蓋
            invocations.append(
                {
                    "repo_hint": cd_match.group("repo"),
                    "subcmd": inv.subcommand,
                    "args": inv.args,
                    "scope_content": content,
                    # 變數賦值須早於 cd 語句（shlex 已去引號，故比對時一併去除）
                    "statement": ["cd", cd_match.group("repo").strip('"')],
                }
            )

    return invocations


def _resolve_repo_root(repo_hint: str) -> Tuple[str, Optional[str]]:
    """將 repo_hint 解析為實際 repo 根目錄，並標註無法解析時的成因。

    回傳 (outcome, target_root)：
    - outcome="resolved"：target_root 為實際 repo 根目錄。
    - outcome="shell_expansion"：repo_hint 含 $/`` ` ``/~ 等 shell 展開語法，
      target_root 恆為 None，呼叫端應 fail-closed。
    - outcome="unresolvable"：不含展開語法但非絕對路徑，或指向不存在的
      git repo，target_root 恆為 None，呼叫端維持 fail-open（該命令本身
      在真正執行時會失敗，範疇邊界沿用本 hook 既有設計）。

    repo_hint 可能指向 repo 內任意子目錄（git -C 語意），用 find_target_repo
    向上尋找 .git 標記取得真正的 repo 根目錄。
    """
    if _has_shell_expansion_syntax(repo_hint):
        return "shell_expansion", None
    if not repo_hint or not repo_hint.startswith("/"):
        return "unresolvable", None
    target_root = find_target_repo(repo_hint)
    if target_root is None:
        return "unresolvable", None
    return "resolved", target_root


def _resolve_host_root(payload: Dict[str, object]) -> str:
    """host 為 payload.cwd 所屬 checkout；缺 cwd 時沿用 get_project_root。

    情境 C（env=MAIN、cwd=linked worktree）下 get_project_root 恆回 MAIN，
    與命令實際作用面不一致。缺 cwd 不呼叫 get_action_root，避免新增 stderr。
    """
    project_root = get_project_root()
    cwd = payload.get("cwd")
    if not cwd or not isinstance(cwd, str):
        return str(project_root)
    return str(get_action_root(payload, fallback_root=project_root))


def _is_host_repo(target_root: str, host_root: str) -> bool:
    """判斷 target_root 是否與本專案（host）相同 repo。"""
    return os.path.realpath(target_root) == os.path.realpath(host_root)


def _get_staged_files(target_root: str, logger) -> Optional[List[str]]:
    """回傳 target_root 內已 staged（--cached）的相對路徑清單。

    回傳 None 表示無法確認（git 命令失敗），呼叫端應保守判定為 deny——
    此時已確認目標是跨專案保護分支的 commit 呼叫，無法驗證安全性時
    寧可擋下讓使用者重試，也不放行未知內容。
    """
    success, output = run_git_command(["diff", "--cached", "--name-only"], cwd=target_root)
    if not success:
        logger.warning(
            "無法讀取 %s 的 staged 檔案清單，保守判定為 deny: %s", target_root, output
        )
        return None
    if not output:
        return []
    return [line for line in output.split("\n") if line.strip()]


def _parse_literal_paths(tokens: List[str], unenumerable_flags: "set") -> Optional[List[str]]:
    """將已 tokenize 過的 token 清單解析為明確的字面路徑清單。

    回傳 None 表示無法靜態列舉（fail-closed 訊號）：命中 unenumerable_flags，
    或 `is_literal_pathspec_token` 判定為廣域（`.` / `./` / `:/` / 萬用
    字元 / 尾斜線目錄）。未閉合引號等 tokenize 失敗已由呼叫鏈上游
    `find_git_invocations` 處理（回傳 None），不在本函式重複判斷。
    """
    paths: List[str] = []
    for tok in tokens:
        if tok in unenumerable_flags:
            return None
        if tok == "--":
            continue
        if is_shell_redirection_token(tok):
            continue  # shell 重導向 token（2>&1 等）不是路徑，略過
        if tok.startswith("-"):
            continue  # 其餘 flag（如 -v/--verbose）不影響列舉，略過
        if not is_literal_pathspec_token(tok):
            return None
        paths.append(tok)
    return paths


def _short_group_ends_with_value_flag(tok: str) -> bool:
    """合併短旗標組（如 -qm）尾端為需要值的旗標時為 True，下一 token 是其值。

    值黏在旗標後（-minit、-mq）時尾字元不是旗標字母語意，git 不會吃下一 token；
    以「組內第一個需要值的字母是否恰為最後一字元」判斷。單一旗標（-m）已由
    _COMMIT_VALUE_FLAGS 處理，此處只管 2 字元以上的組合。
    """
    if len(tok) < 3 or not _SHORT_FLAG_RE.match(tok):
        return False
    first_value_idx = next(
        (i for i, ch in enumerate(tok[1:], start=1) if ch in _SHORT_VALUE_FLAG_CHARS),
        None,
    )
    return first_value_idx == len(tok) - 1


def _parse_commit_pathspec(tokens: List[str]) -> Tuple[bool, Optional[List[str]]]:
    """解析 commit 呼叫自身的 args token 清單，回傳 (has_stage_all_flag, paths)。

    has_stage_all_flag=True：命中 -a/-am/--all 等隱含 stage-all 的 flag，
      paths 恆為 None，呼叫端一律 fail-closed（範疇邊界，理由見檔頭）。
    否則 paths 為明確 pathspec 清單（可能為空清單），None 表示無法靜態
    列舉——`is_literal_pathspec_token` 判定為廣域（含萬用字元，亦含 `.`
    等既有設計缺口修正，見檔頭「解析層收斂至共用 lib」段）。未閉合引號
    等 tokenize 失敗已由呼叫鏈上游處理，不在本函式重複判斷。
    """
    paths: List[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]

        if tok == "--all" or (_SHORT_FLAG_RE.match(tok) and "a" in tok[1:]):
            return True, None

        if tok in _COMMIT_VALUE_FLAGS or _short_group_ends_with_value_flag(tok):
            i += 2  # 跳過 flag 及其值（值不是 pathspec）
            continue

        if tok == "--":
            i += 1
            continue

        if is_shell_redirection_token(tok):
            i += 1  # shell 重導向 token（2>&1 等）不是路徑，略過
            continue

        if tok.startswith("-"):
            i += 1  # 其餘無值旗標（如 --amend、-n、-v），略過
            continue

        if not is_literal_pathspec_token(tok):
            return False, None

        paths.append(tok)
        i += 1

    return False, paths


def _repo_path(inv: Dict[str, object]) -> str:
    """目標 repo 路徑：有字面賦值展開值時用展開值，否則用原字串。"""
    return str(inv.get("repo_path") or inv["repo_hint"])


def _expand_repo_hint(command: str, inv: Dict[str, object]) -> Optional[str]:
    """以同命令內的字面賦值展開 repo_hint；不能確定目標時回 None（維持阻擋）。

    展開值必須是指向既有 git repo 的絕對路徑。不存在的路徑可能在同一命令內
    才建立（symlink、worktree add），視為無法判定。命令另以 --git-dir、
    --work-tree 或第二個 -C 改變目標時，`$W` 不代表實際目標，同樣不展開。
    """
    statement = inv["statement"]
    if "--git-dir" in command or "--work-tree" in command:
        return None
    if statement[0] != "cd":
        global_part = statement[: statement.index(inv["subcmd"])]
        if sum(token.startswith("-C") for token in global_part) > 1:
            return None
    hint = str(inv["repo_hint"])
    if len(hint) > 1 and hint[0] == hint[-1] == '"':
        hint = hint[1:-1]  # 子 shell cd 形式的 repo_hint 保留引號
    before = statement_index(command, inv["statement"])
    if before is None:
        return None
    value = expand_known(hint, literal_assignments(command, before=before))
    if value is None:
        return None
    value = normalize_msys_path(value)
    if _resolve_repo_root(value)[0] != "resolved":
        return None
    return value


def _find_add_invocations_in_scope(
    command: str,
    repo_hint: str,
    scope_content: Optional[str],
    repo_path: Optional[str] = None,
) -> Optional[List[List[str]]]:
    """回傳同範圍內 `git add` 呼叫的 args（token 清單）清單。

    回傳 None 表示範圍內容無法安全 tokenize，呼叫端應 fail-closed。

    -C 形式（scope_content=None）：在整個命令內搜尋相同 repo_hint 的
    `git -C <repo_hint> add ...`（字面字串比對，非路徑語意等價比對，
    已知限制見檔頭範疇邊界）。
    repo_path 為 repo_hint 的展開值：另併入展開後同值的 add（`$W`、`${W}`、
    字面路徑混寫），只增不減。
    子 shell 形式（scope_content 非 None）：只在該子 shell 內容內搜尋。
    """
    if scope_content is not None:
        sub_invocations = find_git_invocations(scope_content, {"add"}, scan=True)
        if sub_invocations is None:
            return None
        return [inv.args for inv in sub_invocations]

    top_level = find_git_invocations(command, {"add"}, scan=True)
    if top_level is None:
        return None
    values = literal_assignments(command) if repo_path else {}
    return [
        inv.args
        for inv in top_level
        if inv.dash_c_path == repo_hint
        or (repo_path and expand_known(inv.dash_c_path or "", values) == repo_path)
    ]


def _normalize_paths(paths: List[str], repo_hint: str, target_root: str) -> List[str]:
    """將 add/commit 引數路徑正規化為相對 repo root 的路徑。

    repo_hint 恆為絕對路徑（呼叫時機已通過 `_resolve_repo_root` 篩選；變數
    目標傳入展開值）。
    repo_hint 可能指向 repo 內子目錄（git -C 語意），故相對路徑引數需先
    併入 repo_hint 相對 root 的偏移，才是相對 root 的正確路徑。
    """
    hint_rel = os.path.relpath(repo_hint, target_root)
    normalized = []
    for p in paths:
        if os.path.isabs(p):
            normalized.append(os.path.normpath(os.path.relpath(p, target_root)))
        elif hint_rel == ".":
            normalized.append(os.path.normpath(p))
        else:
            normalized.append(os.path.normpath(os.path.join(hint_rel, p)))
    return normalized


def build_bash_cross_repo_deny_message(
    target_repo: str,
    target_branch: str,
    non_exempt_files: List[str],
    suggested_branch: str = "feat/cross-repo-edit",
    fail_closed: bool = False,
) -> str:
    """跨專案保護分支 Bash commit 的 deny 訊息，與 Write 路徑語意一致。

    附目標 repo/branch、非豁免檔案清單（或 fail-closed 說明）、可執行的
    下一步指令（呼叫端依此決定執行方式）。
    """
    if fail_closed:
        files_block = (
            "  (無法從命令字串靜態確認本次 commit 完成後的完整檔案集合，\n"
            "   可能含 git commit -a/-am/--all、git add 萬用字元或目錄列舉，\n"
            "   為避免遺漏保護，已保守阻擋)"
        )
        next_step = (
            "請拆成獨立 Bash 呼叫：先執行 git add <明確檔案清單>，\n"
            "以 git -C {repo} status 確認 staged 內容後，再單獨執行 git commit。"
        ).format(repo=target_repo)
    elif non_exempt_files:
        files_block = "\n".join(f"  - {f}" for f in non_exempt_files)
        next_step = (
            "跨專案豁免清單僅含通用文件（README.md / CHANGELOG.md / .gitignore / "
            ".gitattributes），此次提交內容不在豁免清單內，需先切換到 feature 分支再提交。"
        )
    else:
        files_block = "  (無法確認 staged 檔案清單，保守阻擋)"
        next_step = "無法確認提交內容是否安全，需先切換到 feature 分支再提交。"

    return f"""保護分支寫入被阻止（跨專案，Bash git commit）

目標 repo 當前在保護分支：
- 目標 repo：{target_repo}
- 目標 branch：{target_branch}
- 非豁免檔案：
{files_block}

{next_step}

禁止在共用主工作樹切換或建立分支。請在目標 repo 另建工作樹後於其中提交：

  git -C {target_repo} status
  git -C {target_repo} worktree add <路徑> -b {suggested_branch}

判準見 .claude/pm-rules/parallel-dispatch.md〈派發位置判準（強制）〉。"""


def build_shell_expansion_deny_message(repo_hint: str) -> str:
    """`-C`/`cd` 目標含 shell 展開語法時的 deny 訊息。

    PreToolUse 時機看到的是命令的原始未展開文字，`$` 變數 / 反引號指令
    替換 / `~` 家目錄展開的實際值只有 shell 真正執行時才知道，靜態比對
    其字面內容不可靠，故一律 deny，而非嘗試臆測其展開後的值。
    """
    return f"""保護分支寫入被阻止（git -C 目標無法靜態解析）

git -C（或子 shell 內的 cd）目標含 shell 展開語法：
- 目標字串：{repo_hint}

PreToolUse 檢查時機在命令真正執行之前，看到的是未展開的原始文字，無法
確認其實際指向哪個 repo，也就無法確認是否為受保護分支。為避免遺漏保護，
已保守阻擋（無法區分是否恰好指向本專案）。

請改用展開後的字面絕對路徑重新執行本次 git 操作。可先用獨立的 Bash 呼叫
確認實際路徑（例如 `echo {repo_hint}`），再用該字面路徑呼叫 git -C。"""


def _resolve_cross_repo_protected_target(
    inv: Dict[str, object], host_root: str, logger
) -> Tuple[str, Optional[Dict[str, str]]]:
    """判斷此 invocation 的解析結果。

    回傳 (outcome, target)：
    - outcome="shell_expansion"：-C/cd 目標含 shell 展開語法，target=None，
      呼叫端應 fail-closed deny（無法區分是否恰好指向本專案，
      見檔頭殘留限制說明）。
    - outcome="skip"：其餘安全放行條件（不含展開語法但無法解析 / 同 host
      repo / 無法取得分支 / 非保護分支），target=None，呼叫端允許。
    - outcome="hit"：命中跨專案保護分支，target={"target_root":..., "branch":...}，
      交由呼叫端做檔案集合檢查。
    """
    resolve_outcome, target_root = _resolve_repo_root(_repo_path(inv))

    if resolve_outcome == "shell_expansion":
        logger.info(
            "repo_hint=%s 含 shell 展開語法，PreToolUse 時機無法信任字面內容，fail-closed",
            inv["repo_hint"],
        )
        return "shell_expansion", None

    if not target_root:
        logger.debug("repo_hint=%s 無法解析為絕對路徑下的 git repo，略過", inv["repo_hint"])
        return "skip", None

    if _is_host_repo(target_root, host_root):
        logger.debug("目標 repo %s 與本專案相同，允許", target_root)
        return "skip", None

    current_branch = get_current_branch(cwd=target_root)
    if not current_branch:
        logger.debug("無法取得 %s 的分支資訊，允許", target_root)
        return "skip", None

    if not is_protected_branch(current_branch):
        logger.debug("%s 當前分支 '%s' 非保護分支，允許", target_root, current_branch)
        return "skip", None

    return "hit", {"target_root": target_root, "branch": current_branch}


def _files_from_commit_pathspec(
    inv: Dict[str, object], target_root: str
) -> Optional[List[str]]:
    """來源 1：commit 呼叫自身的明確 pathspec。

    回傳 None 表示無法靜態列舉（-a/-am/--all，或萬用字元/無法切分），
    呼叫端應 fail-closed。
    """
    commit_args = inv.get("args") or []
    has_stage_all, commit_paths = _parse_commit_pathspec(list(commit_args))
    if has_stage_all or commit_paths is None:
        return None
    return _normalize_paths(commit_paths, _repo_path(inv), target_root)


def _files_from_git_add(
    command: str, inv: Dict[str, object], target_root: str
) -> Optional[List[str]]:
    """來源 2：同範圍（同 -C 目標字串 / 同子 shell）內 git add 呼叫的路徑引數。

    回傳 None 表示任一 add 呼叫含無法列舉引數（-A/./萬用字元等），或範圍
    內容無法安全 tokenize，呼叫端應 fail-closed。
    """
    files: List[str] = []
    add_invocations = _find_add_invocations_in_scope(
        command, str(inv["repo_hint"]), inv.get("scope_content"), inv.get("repo_path")
    )
    if add_invocations is None:
        return None
    for args in add_invocations:
        add_paths = _parse_literal_paths(args, _ADD_UNENUMERABLE_FLAGS)
        if add_paths is None:
            return None
        files.extend(_normalize_paths(add_paths, _repo_path(inv), target_root))
    return files


def _determine_pending_files(
    command: str, inv: Dict[str, object], target_root: str, logger
) -> Tuple[bool, List[str]]:
    """推導本次 commit 完成後會納入的完整檔案集合（相對 repo root）。

    三來源聯集：commit pathspec（來源 1）/ 同範圍 git add（來源 2）/
    呼叫當下已 staged（來源 3，沿用既有邏輯）。

    回傳 (fail_closed, files)：
    - fail_closed=True：任一來源無法靜態列舉，files 恆為空清單，
      呼叫端應直接 deny（add-and-commit 串接範疇：-a/-am/--all、萬用字元、
      shlex 無法切分、staged 清單讀取失敗）。
    - fail_closed=False：files 為三來源聯集後的完整清單，可能為空
      （真正 no-op）。
    """
    from_commit = _files_from_commit_pathspec(inv, target_root)
    if from_commit is None:
        logger.info(
            "%s commit 呼叫含 -a/-am/--all 或 pathspec 無法靜態列舉，fail-closed", target_root
        )
        return True, []

    from_add = _files_from_git_add(command, inv, target_root)
    if from_add is None:
        logger.info(
            "%s 同範圍 git add 含無法列舉引數（-A/./萬用字元等），fail-closed", target_root
        )
        return True, []

    staged = _get_staged_files(target_root, logger)
    if staged is None:
        return True, []

    return False, sorted(set(from_commit) | set(from_add) | set(staged))


def _check_files_for_target(
    command: str, inv: Dict[str, object], target: Dict[str, str], logger
) -> Optional[str]:
    """已確認命中跨專案保護分支，檢查待提交檔案集合，回傳 deny 訊息（None 表示允許）。"""
    target_root = target["target_root"]
    current_branch = target["branch"]

    fail_closed, files = _determine_pending_files(command, inv, target_root, logger)
    if fail_closed:
        logger.info("跨專案保護分支 commit 被阻止（fail-closed）：%s", target_root)
        return build_bash_cross_repo_deny_message(
            target_repo=target_root,
            target_branch=current_branch,
            non_exempt_files=[],
            fail_closed=True,
        )

    if not files:
        logger.debug("%s 本次 commit 完成後無任何變更檔案，允許（真正 no-op）", target_root)
        return None

    non_exempt = [f for f in files if f not in GENERIC_EXEMPT_EXACT]
    if not non_exempt:
        logger.debug("%s 本次 commit 完成後檔案皆在豁免清單，允許", target_root)
        return None

    logger.info(
        "跨專案保護分支 commit 被阻止：%s，非豁免檔案 %d 個", target_root, len(non_exempt)
    )
    return build_bash_cross_repo_deny_message(
        target_repo=target_root, target_branch=current_branch, non_exempt_files=non_exempt
    )


def _check_invocation(command: str, inv: Dict[str, object], host_root: str, logger) -> Optional[str]:
    """檢查單一 write 呼叫，回傳 deny 訊息（None 表示允許）。

    Phase 4 重構：拆為「解析 invocation 的三態結果」與「命中時
    的檔案集合檢查」兩段，前者交由 `_resolve_cross_repo_protected_target`，
    後者交由 `_check_files_for_target`，本函式僅負責依 outcome 分派。

    repo_hint 含展開語法時先以同命令內的字面賦值展開；展開不成即沿用原字串，
    走 shell_expansion 阻擋。
    """
    if _has_shell_expansion_syntax(str(inv["repo_hint"])):
        value = _expand_repo_hint(command, inv)
        if value is not None:
            logger.info("repo_hint_expanded raw=%s value=%s", inv["repo_hint"], value)
            inv = dict(inv, repo_path=value)

    outcome, target = _resolve_cross_repo_protected_target(inv, host_root, logger)

    if outcome == "shell_expansion":
        return build_shell_expansion_deny_message(str(inv["repo_hint"]))

    if outcome != "hit":
        return None

    return _check_files_for_target(command, inv, target, logger)


# ============================================================================
# 主 checkout 改變 HEAD 的 checkout／switch
# ============================================================================
# 共用主工作樹由並行 session 與 hook 共用，HEAD 離開 main 會把它們一併帶到錯誤分支
# （.claude/pm-rules/parallel-dispatch.md〈禁止在共用主工作樹切換或建立分支（強制）〉）。
# 範圍：只判定本專案 repo 的主 checkout（git-dir 等於 common-dir，且 common-dir 與 host 相同）；
# 其他 repo 與 linked worktree 不判定。目錄含變數等無法靜態判定時放行並記日誌。

HEAD_CHANGE_SUBCOMMANDS = frozenset({"checkout", "switch"})
# 主 checkout 可停留的分支：切回這些分支放行
_MAIN_BRANCH_NAMES = frozenset({"main", "master"})
# 建立分支的旗標（checkout -b/-B/--orphan、switch -c/-C/--create/--force-create/--orphan）
_CREATE_BRANCH_FLAGS = frozenset({"-b", "-B", "-c", "-C", "--create", "--force-create", "--orphan"})
# 會消耗下一個 token 作為值、且值不是目標 ref 的旗標
_HEAD_VALUE_FLAGS = frozenset({"--conflict", "--pathspec-from-file"})


def _is_commitish(target_dir: str, ref: str) -> bool:
    """ref 可解析為 commit，或為某個 remote 上的同名分支（checkout 會 DWIM 建立追蹤分支）。"""
    ok, _ = run_git_command(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=target_dir)
    if ok:
        return True
    ok, out = run_git_command(["for-each-ref", "--count=1", f"refs/remotes/*/{ref}"], cwd=target_dir)
    return ok and bool(out.strip())


def _head_change_reason(subcmd: str, args: List[str], target_dir: str) -> Optional[str]:
    """checkout／switch 是否改變 HEAD；會改變時回傳原因，否則 None。

    放行：帶 `--`（還原檔案）、無目標、目標為 main／master、checkout 多個位置引數（<tree-ish> <paths>）、
    checkout 的單一引數不是 ref（視為路徑，如 `git checkout .`）。
    """
    if "--" in args:
        return None
    positional: List[str] = []
    skip_next = False
    for tok in args:
        if skip_next:
            skip_next = False
            continue
        flag = tok.split("=", 1)[0]
        if flag in _CREATE_BRANCH_FLAGS:
            return f"建立分支（{flag}）"
        if flag == "--detach" or (subcmd == "switch" and tok == "-d"):
            return "detach HEAD"
        if flag in _HEAD_VALUE_FLAGS and "=" not in tok:
            skip_next = True
            continue
        if tok.startswith("-") and tok != "-":
            continue
        positional.append(tok)
    if len(positional) != 1:
        return None
    ref = positional[0]
    if ref == "-":
        return "切回前一個分支（git checkout -）"
    if ref in _MAIN_BRANCH_NAMES:
        return None
    if subcmd == "checkout" and not _is_commitish(target_dir, ref):
        return None
    return f"切換到 {ref}"


def _git_dirs(directory: str) -> Optional[Tuple[str, str]]:
    """(git-dir, common-dir) 的絕對真實路徑；不在 git repo 內時回傳 None。"""
    # 不使用 --path-format=absolute：該選項需 git 2.31，舊版不報錯而是把選項
    # 原樣印成第一行（rc=0），整組輸出錯位一行。改接受 git 原生輸出，
    # 相對路徑以 directory（git 的執行 cwd）為基準 resolve。
    ok, out = run_git_command(["rev-parse", "--git-dir", "--git-common-dir"], cwd=directory)
    lines = out.strip().splitlines() if ok else []
    if len(lines) != 2:
        return None
    return (
        os.path.realpath(os.path.join(directory, lines[0])),
        os.path.realpath(os.path.join(directory, lines[1])),
    )


def _is_host_main_checkout(target_dir: str, host_root: str) -> bool:
    """target_dir 位於本專案 repo 的主 checkout（非 linked worktree）。"""
    target = _git_dirs(target_dir)
    host = _git_dirs(host_root)
    if target is None or host is None:
        return False
    git_dir, common_dir = target
    return git_dir == common_dir and common_dir == host[1]


def build_main_checkout_head_deny_message(statement: str, target_dir: str, reason: str) -> str:
    return (
        f"[主 checkout 分支保護] 共用主工作樹禁止改變 HEAD（{reason}）\n"
        f"被攔截的命令: {statement}\n"
        f"主 checkout: {target_dir}\n\n"
        "主工作樹由並行 session 與 hook 共用，HEAD 離開 main 會把它們一併帶到錯誤分支。\n"
        "改在 linked worktree 進行：\n"
        "  git worktree add <路徑> -b <新分支>          # 建立新分支\n"
        "  git worktree add <路徑> <既有分支>           # 切到既有分支\n"
        "  git worktree add --detach <路徑> <commit>    # 檢視舊 commit\n"
        "  或 /worktree create <ticket-id>\n"
        "切回 main（git checkout main）與還原檔案（git checkout -- <path>）不受限制。\n"
        "依據：.claude/pm-rules/parallel-dispatch.md〈禁止在共用主工作樹切換或建立分支（強制）〉"
    )


def _check_main_checkout_head_change(command: str, payload: Dict[str, object], logger) -> Optional[str]:
    """命令中任一 checkout／switch 會改變本專案主 checkout 的 HEAD 時回傳 deny 訊息。"""
    host_root = _resolve_host_root(payload)
    cwd = payload.get("cwd")
    base_dir = cwd if isinstance(cwd, str) and cwd else host_root
    invocations = find_git_invocations(command, HEAD_CHANGE_SUBCOMMANDS, base_dir=base_dir)
    if not invocations:
        return None
    for inv in invocations:
        if inv.dir_unknown:
            logger.info("checkout/switch 目錄無法靜態判定（含變數等），放行: %s", " ".join(inv.statement))
            continue
        target_dir = inv.effective_dir or base_dir
        reason = _head_change_reason(inv.subcommand, inv.args, target_dir)
        if reason is None:
            continue
        if not _is_host_main_checkout(target_dir, host_root):
            logger.debug("checkout/switch 目標非本專案主 checkout，放行: %s", target_dir)
            continue
        statement = " ".join(inv.statement)
        logger.info("主 checkout 改變 HEAD，阻擋: %s（%s，目錄 %s）", statement, reason, target_dir)
        return build_main_checkout_head_deny_message(statement, target_dir, reason)
    return None


def main() -> int:
    logger = setup_hook_logging("bash-git-protected-branch-guard")

    input_data = read_json_from_stdin(logger)
    if input_data is None:
        logger.debug("無有效輸入，允許")
        return 0

    tool_name = input_data.get("tool_name", "")
    if tool_name != "Bash":
        logger.debug("工具 %s 不需要 Bash git 守衛檢查", tool_name)
        return 0

    tool_input = input_data.get("tool_input") or {}
    command = tool_input.get("command", "")

    if not contains_git_word(command):
        logger.debug("命令不含 git 字樣，短路允許")
        return 0

    head_deny = _check_main_checkout_head_change(command, input_data, logger)
    if head_deny:
        emit_hook_output(
            "PreToolUse",
            permission_decision="deny",
            permission_decision_reason=head_deny,
        )
        return 0

    invocations = _find_write_invocations(command)
    if invocations is None:
        # 無法安全 tokenize：既定選擇 fail-open，與既有「cwd 隱含形式無法
        # 解析目標 repo 即安全放行」同一方向——本 hook 只在確認命中明確的
        # 外部目標 repo 表達形式（-C / 子 shell cd）後才升級為 fail-closed
        # 判斷，無法解析結構時連目標 repo 表達形式本身都無法確認，維持
        # 既有的保守放行方向，不視為新的獨立 fail-closed 訊號（見檔頭
        # 「解析層收斂至共用 lib」段）。
        logger.debug("命令無法安全 tokenize（未閉合引號等），fail-open 放行")
        return 0
    if not invocations:
        logger.debug("命令含 git 但無可解析的 write 呼叫（-C 或子 shell cd 形式），允許")
        return 0

    host_root = _resolve_host_root(input_data)

    for inv in invocations:
        deny_message = _check_invocation(command, inv, host_root, logger)
        if deny_message:
            emit_hook_output(
                "PreToolUse",
                permission_decision="deny",
                permission_decision_reason=deny_message,
            )
            return 0

    logger.debug("所有偵測到的 git write 呼叫皆通過檢查，允許")
    return 0


if __name__ == "__main__":
    # 不整支宣告 fail_closed：本 hook 經 dispatcher 對每個 Bash 命令執行，整支宣告時
    # 單支逾時或載入期例外會擋下全部 Bash 命令。保護分支 commit 的高風險分支已在
    # _determine_pending_files 內保守處理（檔案集合無法靜態列舉或 staged 讀取失敗即阻擋）。
    exit_code = run_hook_safely(main, "bash-git-protected-branch-guard")
    sys.exit(exit_code)
