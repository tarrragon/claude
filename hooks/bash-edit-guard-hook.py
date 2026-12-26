#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///

"""
Bash Edit Guard Hook - PreToolUse Hook

功能: 偵測 Bash 中的高風險操作。寫入受管文件依路徑分級處置，
      主線程的裸 cd / pushd 直接擋下並指引 git -C；子代理人的 cd 後面接命令時放行

觸發時機: 執行 Bash 工具時

檢測模式 A（以 Bash 寫入檔案，建議改用 Edit 工具）:
  寫入目標取自 lib/bash_write_targets.py 的 iter_checkout_write_targets
  （一般 import，兩支守衛判定同源），涵蓋直譯器內嵌寫入、heredoc、重導向、
  awk -i inplace、ed／ex、sed -i、perl -pi 等；目標換算成 checkout 相對路徑後分級：
  - ticket md（目錄名取自 ticket 系統常數 WORK_LOGS_DIR／TICKETS_DIR）：deny，
    指引 ticket CLI 與 Edit，Edit 不可用時停手回報
  - 其餘受管路徑（docs/**、CLAUDE.md、CHANGELOG.md）：代理人（payload 帶 agent_id）
    deny；主線程只送 additionalContext 警告，不帶 permission_decision（不擴大略過
    權限提示的範圍）
  - 非受管路徑：只對 sed -i／perl -pi 字面送 additionalContext 警告（不帶
    permission_decision），重導向不警告；代理人（payload 帶 agent_id）的全部寫入
    目標都在 checkout 外或非受管第一層時不警告，任一目標推不出來仍警告
  共用抽取解析失敗時退回非受管路徑的現行行為（fail-open），寫日誌與 stderr；
  共用模組缺失則 import 期失敗，hook 進程非 0 結束（不吞成 exit 0）。

檢測模式 B（裸 cd / pushd，建議改用 git -C 或子 shell）:
  - 行首裸 cd / pushd（含多行命令第二行行首，connector 集涵蓋 \\n）
  - 串接後裸 cd / pushd（&& cd、; cd、|| cd）
  - pushd 與 cd 同樣改變持久 cwd 並觸發 chpwd（IMP-056），一併偵測
  - 排除子 shell 形式：以括號深度追蹤，未閉合子 shell 內的所有 cd/pushd
    （不論 connector 為 (、&& 或 ;）皆不改變持久 cwd，一致排除
  - 排除 git -C / uv --directory（不含 cd 指令，天然不命中）
  - 排除還原至作用根 cd /<作用根>（污染後補救的合法用途；作用根為 payload.cwd
    所屬 checkout 的根，在 linked worktree 內即該 worktree 的根）

行為:
  - 模式 A: 依上述分級；ticket md 與裸 cd 同時命中時兩段 reason 併列。
  - 模式 B（裸 cd / pushd）: 呼叫者為子代理人（payload 帶 agent_id）時，只有下列條件
    全部成立才放行、不輸出決定：所有巢狀深度合計恰一個 cd 類語句；它是命令的第一個語句、
    目標單一且靜態、沒有寫到檔案的重導向；最外層第一個連接符是 &&，其後只有 && 與管線。
    其餘一律擋下，另含：整個呼叫只有 cd；pushd／popd；eval、source 或變數組出的命令字；
    引號內有 heredoc 標頭字樣；cd 之後接 git commit（保護分支守衛不解析開頭 cd 之後的
    commit，該守衛改為解析後可檢討本項）；命令無法切分語句；同一 agent_id 的 payload cwd
    與第一次不同；判定拋例外或 cwd 狀態檔讀寫失敗；命令超過長度上限；payload 沒有 cwd 而
    有相對路徑寫入。已知保守誤擋：引號內單獨的分號或 cd 詞、大括號群組、迴圈。
    身份判定拋例外時視為主線程。
    其餘情形 permission_decision=deny（IMP-008 三度復發後根治）。
    命中即在命令送出前擋下，cwd 不因該次命令改變；reason 附 git -C / 子 shell /
    uv --directory 替代指引。兩個已知放行面（皆非缺陷，但「永不改變 cwd」不成立）：
    還原至作用根的 cd 屬刻意排除（見上）；偵測為正則掃描字面命令，
    `bash -c 'cd x'`、`eval`、變數展開、`builtin cd` 等非字面形式不在範圍。
    cd + edit 同時命中以 deny 為準。
    FP 抑制：heredoc body 與單/雙引號字串內的字面 cd 不算裸 cd，避免擋掉合法 script 撰寫。
"""

import json
import os
import sys
import re
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib import setup_hook_logging, run_hook_safely, read_json_from_stdin, emit_hook_output
from lib.hook_io import BLOCK_REASON_FALLBACK, build_text_or_fallback, is_subagent_environment
from lib.hook_messages import ValidationMessages, format_message
from lib.git_utils import get_action_root
from lib.bash_write_targets import iter_checkout_write_targets
from lib.git_command_parse import (
    find_git_invocations, parse_command_statements, skip_wrappers)
from lib.hook_base import get_project_root, get_shared_state_root

_TICKET_SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "ticket"
_boundary_guard_cache: dict = {}

# 受管路徑：ticket md 之外的其餘受管範圍（checkout 相對路徑）
_MANAGED_TOP_DIRS = frozenset({"docs"})
_MANAGED_ROOT_FILES = frozenset({"CLAUDE.md", "CHANGELOG.md"})
# 代理人原地編輯仍提示的第一層目錄（tool-selection 規則 1 的受管路徑）
_SUBAGENT_WARN_TOP_DIRS = frozenset(
    {".claude", "docs", "lib", "test", "integration_test", "src"})
# 就地編輯的檔案運算元不是字面寫在命令上（由 xargs／find 代入）；比對整條命令，寧可多提示
_INDIRECT_OPERAND_PATTERN = re.compile(r"(?<![\w-])(?:xargs|-exec|-execdir|-ok|-okdir)(?![\w-])")

# 裸 cd 的呼叫者分流：判定「整個呼叫只有 cd」用的命令集合
_CD_FAMILY = frozenset({"cd", "pushd", "popd"})
_NOOP_COMMANDS = frozenset({"true", ":", "exit", "return"})
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# 命令替換與 process substitution 的開頭；內層不算最外層命令
_SUBSTITUTION_OPENER = re.compile(r"([$<>=])\(")
_SINGLE_QUOTED = re.compile(r"'[^']*'")
_ANSI_QUOTED = re.compile(r"\$'(?:\\.|[^'\\])*'", re.DOTALL)
_CASE_WORD = re.compile(r"(?<![\w-])case(?![\w-])")
# 子代理人首次裸 cd 時的 payload cwd 記錄
AGENT_CWD_STATE_PREFIX = "bare-cd-agent-cwd-"
AGENT_CWD_STATE_MAX_AGE_SECONDS = 7 * 24 * 3600
# 裸 cd 命中的規則代號；只有 RULE_CHAINED 放行
RULE_MAIN = "bare_cd_main"
RULE_CHAINED = "bare_cd_subagent_chained"
RULE_CD_ONLY = "bare_cd_subagent_cd_only"
RULE_GIT_COMMIT = "bare_cd_subagent_git_commit"
RULE_UNPARSED = "bare_cd_subagent_unparsed"
RULE_CWD_DRIFT = "bare_cd_subagent_cwd_drift"
RULE_NOT_SINGLE_STATIC = "bare_cd_subagent_not_single_static"
RULE_JUDGE_FAILED = "bare_cd_subagent_judge_failed"

# 單一靜態 cd 的判定
_DIR_STACK_WORDS = frozenset({"pushd", "popd"})
_CD_WORD = re.compile(r"(?<![\w-])(?:cd|pushd|popd)(?![\w-])")
_LEADING_CD = re.compile(r"\s*cd(?=\s)")
# 最外層第一個運算子須為 &&，其後只容許 && 與管線
_ALLOWED_OPERATORS = frozenset({"&&", "|", "|&"})
_OPERATOR_RUN = re.compile(r"[;&|]+")
_HEREDOC_HEADER = re.compile(r"<<(-?)[ \t]*(\\?)(['\"]?)([A-Za-z0-9_.-]+)\3")
_COMMENT_BOUNDARY = " \t\n;&|("
# 命令位置之前可出現的保留字
_SHELL_PREFIX_WORDS = frozenset(
    {"{", "!", "do", "then", "else", "elif", "if", "while", "until", "time", "coproc",
     "noglob", "nocorrect", "-"})  # 末三個是 zsh 的 precommand modifier
_CD_OPTIONS = frozenset({"-P", "-L", "-e", "-@", "--"})
_DYNAMIC_TARGET = re.compile(r"__SUB__|[$`*?\[{]|^~(?!/|$)|^-")
_REDIRECT_TOKEN = re.compile(r"^&?\d*(?:>>?|<|>&|>\|)&?\d*$")
# 可能在本 shell 換目錄的命令：出現時不放行
_SCRIPT_RUNNERS = frozenset({"eval", "source", "."})
# 子代理人裸 cd 判定的命令長度上限：shlex 對超長 token 為平方時間，超過 hook 逾時等於放行
_MAX_JUDGED_COMMAND_LENGTH = 100_000


def _ticket_md_pattern():
    """ticket md 的 checkout 相對路徑樣式，目錄名取自 ticket 系統常數；取不到回傳 None。"""
    if "ticket" in _boundary_guard_cache:
        return _boundary_guard_cache["ticket"]
    pattern = None
    try:
        if str(_TICKET_SKILL_DIR) not in sys.path:
            sys.path.insert(0, str(_TICKET_SKILL_DIR))
        from ticket_system.constants import WORK_LOGS_DIR, TICKETS_DIR
        pattern = re.compile(r"^%s/(?:.+/)?%s/[^/]+\.md$" % (
            re.escape(WORK_LOGS_DIR.strip("/")), re.escape(TICKETS_DIR.strip("/"))))
    except Exception as e:  # 取不到時 ticket md 退為其餘受管路徑（docs/** 仍警告）
        sys.stderr.write("[bash-edit-guard] 讀取 ticket 目錄常數失敗: %s\n" % e)
    _boundary_guard_cache["ticket"] = pattern
    return pattern


def _managed_write_targets(command: str, cwd: str, logger):
    """命令的寫入目標中落在受管路徑者，回傳 (ticket md 清單, 其餘受管清單)。

    解析異常時回傳 None（呼叫端退回現行行為）。
    """
    ticket_pattern = _ticket_md_pattern()
    ticket_hits, managed_hits = [], []
    opaque: list = []
    try:
        for _raw, rel, _why in iter_checkout_write_targets(command, cwd, opaque):
            if not rel:
                continue
            if ticket_pattern is not None and ticket_pattern.match(rel):
                ticket_hits.append(rel)
            elif rel.split("/", 1)[0] in _MANAGED_TOP_DIRS or rel in _MANAGED_ROOT_FILES:
                managed_hits.append(rel)
    except Exception as e:  # 解析異常不得連帶取消裸 cd 判定：退回現行行為並留痕
        logger.error("共用寫入目標抽取不可用（解析異常: %s），退回現行行為", e)
        sys.stderr.write("[bash-edit-guard] 寫入目標解析異常: %s\n" % e)
        return None
    # 目標不可常數化的 python 寫入：命令內含 ticket md 目錄字面即視為寫 ticket md
    # （觸發條件：opaque 非空 + 字面命中；讀取模式不計入 opaque，不受影響）
    if opaque and not ticket_hits:
        pattern = _ticket_dir_literal_pattern()
        if pattern is not None and pattern.search(command):
            ticket_hits.append("<不可常數化的 python 寫入目標，命令含 ticket md 目錄>")
            logger.info("opaque_ticket_md_write cmd=%s", command)
    return list(dict.fromkeys(ticket_hits)), list(dict.fromkeys(managed_hits))


def _ticket_dir_literal_pattern():
    """命令文字中 ticket md 目錄字面（docs/work-logs/.../tickets/）的樣式；取不到回傳 None。"""
    if "ticket_dir" in _boundary_guard_cache:
        return _boundary_guard_cache["ticket_dir"]
    pattern = None
    try:
        if str(_TICKET_SKILL_DIR) not in sys.path:
            sys.path.insert(0, str(_TICKET_SKILL_DIR))
        from ticket_system.constants import WORK_LOGS_DIR, TICKETS_DIR
        pattern = re.compile(r"%s/(?:[^\s'\"]+/)?%s/" % (
            re.escape(WORK_LOGS_DIR.strip("/")), re.escape(TICKETS_DIR.strip("/"))))
    except Exception as e:
        sys.stderr.write("[bash-edit-guard] 讀取 ticket 目錄常數失敗: %s\n" % e)
    _boundary_guard_cache["ticket_dir"] = pattern
    return pattern


def _all_targets_unmanaged(command: str, cwd: str, logger) -> bool:
    """寫入目標至少一個，且全部在 checkout 外或非受管第一層時回 True。

    任一目標推不出來（unresolvable、opaque，或命令含 _INDIRECT_OPERAND_PATTERN 的
    間接呼叫）或解析拋例外回 False（照舊提示）。
    """
    opaque: list = []
    try:
        if _INDIRECT_OPERAND_PATTERN.search(command):
            return False
        targets = list(iter_checkout_write_targets(command, cwd, opaque))
    except Exception as e:
        logger.error("非受管判定失敗（解析異常: %s），照舊提示", e)
        sys.stderr.write("[bash-edit-guard] 非受管判定解析異常: %s\n" % e)
        return False
    if not targets or opaque:
        return False
    for _raw, rel, why in targets:
        if rel is None:
            if why != "out_of_scope":
                return False
        elif rel.split("/", 1)[0] in _SUBAGENT_WARN_TOP_DIRS or rel in _MANAGED_ROOT_FILES:
            return False
    return True


def _ticket_md_deny_reason(paths) -> str:
    return (
        "Bash 寫入 ticket md 被擋下（path={}）。ticket md 由 ticket 系統維護："
        "狀態與章節用 ticket track（append-log、set-acceptance、set-how 等），"
        "其餘內容用 Edit 工具。不得改用其他 Bash 寫法（python、heredoc、重導向、"
        "awk、ed、sed、perl 等）重試同一寫入；Edit 不可用時停手，"
        "於 ticket NeedsContext 記錄並回報 PM。"
    ).format(", ".join(paths))


def _managed_write_warning(paths) -> str:
    return (
        "[Bash Edit Guard] 偵測到以 Bash 寫入受管文件（path={}）。"
        "docs/**、CLAUDE.md、CHANGELOG.md 請改用 Edit／Write 工具修改："
        "Edit 的變更範圍可審查，且經過文件類守衛檢查，Bash 寫入不經過。本次放行。"
    ).format(", ".join(paths))


def _managed_write_deny_reason(paths) -> str:
    return (
        "Bash 寫入受管文件被擋下（path={}）。docs/**、CLAUDE.md、CHANGELOG.md "
        "請改用 Edit／Write 工具修改；搬移用 git mv，刪除用 git rm。"
        "要把範本複製進 docs 時，先 Read 範本再以 Write 建立。"
        "工具清單沒有 Edit 與 Write 時停手，於 ticket NeedsContext 回報。"
        "不得改用其他 Bash 寫法（python、heredoc、重導向、cp、sed 等）重試同一寫入。"
    ).format(", ".join(paths))


def _detect_bash_edit_patterns(command: str, literal_ranges=None) -> bool:
    """
    檢測是否為高風險原地編輯操作（白名單降級版本）

    降級策略：
    原始 6 個 pattern 中保留 2 個高風險原地編輯模式（sed -i / perl -pi），
    移除 4 個噪音模式（輸出重定向 / awk 重定向 / 通用 > 檔案）。
    實測分析：3 天內 1662 次 Action 中不可逆風險佔比 ~0%；
    保留的兩個 pattern 才是真正的原地編輯不可逆風險。

    保留模式:
    1. sed -i 或 sed --in-place（原地編輯，不可逆）
    2. perl -pi 或 perl -i.bak（原地編輯，不可逆）

    移除模式（觀察期起）:
    - sed/awk + > file 重定向（多為合法產出）
    - 通用命令 > 程式碼檔（多為合法產出，誤報率高）

    FP 抑制（單趟狀態機修復）：與模式 B 共用
    _literal_offset_ranges()，落在 heredoc body / 引號字串內的字面命中不
    視為真正執行的原地編輯；引號外的真實命中不受影響仍會觸發。

    Args:
        command: Bash 命令
        literal_ranges: 字面區段範圍清單（未提供時內部計算）

    Returns:
        bool - 是否偵測到高風險原地編輯模式
    """
    if literal_ranges is None:
        literal_ranges = _literal_offset_ranges(command)

    # 模式 1: sed -i 或 sed --in-place（原地編輯）
    for match in re.finditer(r'sed\s+(-i|--in-place)', command):
        if not _offset_in_literal(match.start(), literal_ranges):
            return True

    # 模式 2: perl -pi 或 perl -i.bak（原地編輯）
    for match in re.finditer(r'perl\s+(-pi|-i\.bak)', command):
        if not _offset_in_literal(match.start(), literal_ranges):
            return True

    return False


# 裸 cd / pushd 出現點掃描樣式
# connector 涵蓋：行首(^)、換行(\n)、&&、;、||、左括號(()
# \bcd\b / \bpushd\b 後須接空白 + 引數，避免命中 cdrom / pushder 等字面
# target 遇連接符（; & | 括號）即截斷：cd <root>;cmd 的 target 不含分號，
# 作用根還原的比對才不會失敗
_BARE_CD_PATTERN = re.compile(
    r'(^|\n|&&|;|\|\||\()\s*\b(cd|pushd)\s+([^\s;&|()]+)'
)


# heredoc 標頭樣式：<< 或 <<- 後可選空白，delimiter 可被單/雙引號包住
_HEREDOC_HEADER_PATTERN = re.compile(r'<<-?\s*([\'"]?)([A-Za-z_][A-Za-z0-9_]*)\1')


def _find_closing_quote(command: str, start: int, quote_char: str) -> int:
    """
    從 start（開引號位置）之後尋找配對的收尾引號 offset，依 shell 語意
    區分單雙引號的跳脫行為：

    - 雙引號（quote_char == '"'）：反斜線具跳脫作用，`\\"` 不會提前收尾。
    - 單引號：反斜線不具跳脫作用，是字面字元，遇到第一個單引號即收尾。

    Returns:
        int - 收尾引號的 offset，找不到時回傳 -1（未閉合）
    """
    i = start + 1
    length = len(command)
    while i < length:
        ch = command[i]
        if quote_char == '"' and ch == '\\' and i + 1 < length:
            i += 2
            continue
        if ch == quote_char:
            return i
        i += 1
    return -1


def _literal_offset_ranges(command: str):
    """
    回傳命令中「字面文字區段」的 offset 範圍清單 [(start, end), ...]，
    供 DENY 升級後抑制誤擋——落在這些區段內的 cd/pushd 是腳本內容而非
    真正執行的裸 cd（避免擋掉合法 script 撰寫）。

    單趟 left-to-right 狀態機掃描，帶引號與 heredoc 狀態：
    1. 引號優先消耗：掃描到 ' 或 " 時，整段引號字串（含引號本身）直接記
       為一段字面區段並跳過，區段內容不再被個別檢視——因此引號內出現的
       `<<DELIM` 字面不會被誤判為真 heredoc 標頭（修復先前遺留
       的兩趟獨立掃描互不知情問題）。
    2. heredoc 標頭僅在引號外承認：只有在非引號消耗狀態下掃描到 `<<` 時
       才嘗試比對 heredoc 標頭。
    3. 未閉合 heredoc 不產生 range：標頭比對成功但找不到結束 delimiter
       時，直接跳過標頭本身繼續掃描，不再抑制任何區段（移除舊版「延伸至
       命令結尾」的行為，那是抑制最激進、也是漏放缺陷的根因）。

    務實邊界（PreToolUse 只見 raw 字串、無完整 shell parse）：

    - heredoc 結束 delimiter 比照常見用法（行首可選空白 + delimiter 單
      獨成行）。
    - **未閉合引號 → 不足額抑制**。掃描到未配對引號即中止，其後不再產生
      任何字面區段。呼叫端仍對整條原始命令做 regex 掃描，故未被抑制的
      字面內容（例如 heredoc body 內的 `cd`）會被當成真實命中。後果是
      假 DENY——擋掉合法工作。此方向刻意選擇，理由不是「比較安全」而是
      **可觀測性不對稱**：漏放無聲無息，假 DENY 會立刻被使用者回報並修正。
      代價須誠實計入：擋錯一次，使用者學到的是繞過本 hook。

    跳脫引號處理：反斜線跳脫依 shell 語意分流處理，不採
    「不分單雙引號一律處理」的簡化版——單雙引號跳脫語意不同（雙引號內
    `\\"` 是跳脫、單引號內反斜線是字面字元），簡化版會在單引號含反斜線
    的合法命令上再造成新的配對錯位，等同把一個已知漏放換成另一個。實作
    上：引號外的反斜線一律跳脫下一字元（含引號字元本身，故 `\\"` 不會
    被誤判為開啟一段引號）；雙引號內的反斜線依樣跳脫下一字元（`\\"` 不
    提前收尾）；單引號內的反斜線不具跳脫作用，遇到即以一般字元處理，第
    一個引號字元就收尾。

    **仍存在的漏放（已另票追蹤）：命令替換巢狀。**本實作看不到
    `$(...)` 內部重新開啟的引號脈絡，實測反例：

        echo "$(echo "x") && cd /tmp"   → 真實裸 cd 被劃進字面區而放行

    首個引號與 `$(echo "` 的引號配對，錯位後把後續真實命令吞掉。
    `${var#"x"}`、`$((...))` 同類。方向與已修掉的缺陷相同
    （漏放、無聲）。另有兩個方向無害的失準：backtick 完全不視為引號
    （零抑制，誤報方向）、ANSI-C quoting `$'...'` 內的反斜線按普通單引號
    處理（收尾早一位，實測方向無害但屬測資巧合非結構保證）。

    **這三者不是三個獨立 case，是同一個缺失概念——沒有引號脈絡堆疊。**
    下次再出現引號類漏放時，禁止加第四條分支；正解是把 quote、heredoc、
    command substitution 統一為 push/pop 的 context stack，三者會一起
    消失（該解法與觸發條件記錄於追蹤票）。

    Returns:
        list[tuple[int, int]] - 字面區段的 [start, end) offset 範圍
    """
    ranges = []
    length = len(command)
    i = 0
    while i < length:
        ch = command[i]

        if ch == '\\' and i + 1 < length:
            # 引號外的跳脫：反斜線與下一字元一併跳過，避免 \" 之類的
            # 跳脫引號被誤判為開啟一段引號
            i += 2
            continue

        if ch in ("'", '"'):
            close = _find_closing_quote(command, i, ch)
            if close == -1:
                # 未閉合引號：中止掃描，不再產生後續字面區段
                break
            ranges.append((i, close + 1))
            i = close + 1
            continue

        if ch == '<':
            header = _HEREDOC_HEADER_PATTERN.match(command, i)
            if header:
                delim = header.group(2)
                header_end = header.end()
                nl = command.find('\n', header_end)
                if nl == -1:
                    # 標頭後無換行 → 無 body 內容，跳過標頭本身
                    i = header_end
                    continue
                body_start = nl + 1
                end_delim_re = re.compile(
                    r'(?m)^[ \t]*' + re.escape(delim) + r'[ \t]*$'
                )
                end_match = end_delim_re.search(command, body_start)
                if end_match:
                    ranges.append((body_start, end_match.start()))
                    i = end_match.end()
                else:
                    # 未閉合 heredoc：不產生 range，僅跳過標頭本身
                    i = header_end
                continue

        i += 1

    return ranges


def _offset_in_literal(offset: int, literal_ranges) -> bool:
    """offset 是否落在任一字面區段內（用於抑制 DENY）。"""
    for start, end in literal_ranges:
        if start <= offset < end:
            return True
    return False


def _paren_depth(command: str, end: int, literal_ranges) -> int:
    """command[:end] 中字面區段以外的括號淨深度（左括號數減右括號數）。"""
    depth = 0
    for i, ch in enumerate(command[:end]):
        if ch in '()' and not _offset_in_literal(i, literal_ranges):
            depth += 1 if ch == '(' else -1
    return depth


def _find_bare_cd_target(
    command: str, literal_ranges=None, action_root: str | None = None
) -> str | None:
    """
    掃描命令，回傳第一個構成「裸 cd / pushd」的命中 target，無命中回傳 None。

    本環境 zsh 有 chpwd hook，裸 cd / pushd 會觸發 ls 淹沒工具結果（IMP-056），
    是 confabulation 觸發鏈第 1 環。規則建議改用 git -C 或子 shell。

    命中模式:
    - 行首 cd / pushd（含換行後的行首，connector 集涵蓋 \\n —— 修復多行漏報）
    - 串接後 cd / pushd（&& cd、; cd、|| cd）
    - pushd 與 cd 同樣改變持久 cwd 並觸發 chpwd，一併偵測

    排除（不視為裸 cd）:
    - 子 shell 內的 cd / pushd：以括號深度追蹤命中位置，凡命中點落在未閉合
      子 shell 內（depth > 0）一律排除，不論該命中 connector 為 (、&& 或 ;。
      修復前 (cd a && cd b) 第二個 cd 因 connector 為 && 誤報，現一致排除。
    - git -C <path> / uv --directory <path>：不含 cd 指令，天然不命中
    - 還原至作用根 cd /<作用根>：污染後補救的合法用途。作用根為 payload.cwd 所屬
      checkout 的根（action_root）；在 linked worktree 內即該 worktree 的根，
      此時 cd <主 checkout 根> 不算還原、照常命中。

    收窄修正:
    舊版排除所有絕對路徑 cd，導致 cd /<repo-root>/subdir（絕對子目錄）被靜默放行。
    現收窄為「target 正規化後恰等於作用根」才排除，絕對子目錄照常命中。
    作用根與 CLAUDE_PROJECT_DIR 都取不到時保守不排除（任何 cd 都命中）。

    命中後的處置在 main()：一律 deny（模式 B），本函式只回傳命中 target。

    False-positive 務實邊界（限制）:
    PreToolUse 只見 raw command 字串，無完整 shell parse。heredoc 與引號內的
    字面 cd 已由 literal_ranges 排除；其餘無法 parse 的寫法仍可能誤判而被 deny。

    Args:
        command: Bash 命令
        action_root: payload.cwd 所屬 checkout 根（get_action_root）；
            None 時沿用 CLAUDE_PROJECT_DIR

    Returns:
        str | None - 命中的 cd/pushd target；無命中回傳 None
    """
    # 還原比對用的根（用於排除「污染後還原至作用根」的合法 cd）
    # 優先採作用根（情境 C：env=MAIN、cwd=WT 時還原目標是 WT）；
    # 無作用根且 CLAUDE_PROJECT_DIR 未設時為 None，保守不排除任何絕對路徑
    project_root = action_root or os.environ.get('CLAUDE_PROJECT_DIR')
    if project_root:
        project_root = project_root.rstrip('/')

    # FP 抑制（DENY 升級配套）：heredoc body 與單/雙引號字串內的字面 cd 是
    # 腳本內容而非真正執行的裸 cd，命中點落在這些區段一律 skip。
    if literal_ranges is None:
        literal_ranges = _literal_offset_ranges(command)

    for match in _BARE_CD_PATTERN.finditer(command):
        target = match.group(3)

        # 排除 0: 命中的 cd/pushd 關鍵字落在字面區段（heredoc/quoted）內 → 非裸 cd
        if _offset_in_literal(match.start(2), literal_ranges):
            continue

        # 排除 1: 子 shell 內的 cd / pushd — 關鍵字落在未閉合括號內則排除。
        # 以「cd/pushd 關鍵字起點」之前的括號淨深度判定（含 connector 的左括號）：
        # 對 (cd a && cd b)，兩個關鍵字起點前的 depth 皆為 1 → 一致排除。
        # 對 cd outer && (cd inner)，外層前 depth=0（命中），內層前 depth=1（排除）。
        # 引號與 heredoc 內的括號是字面文字，不是子 shell 邊界
        if _paren_depth(command, match.start(2), literal_ranges) > 0:
            continue

        # 排除 2: 還原至作用根 cd /<作用根> — 污染後補救的合法用途
        # 收窄：僅 target 正規化後恰等於作用根才排除；絕對子目錄照常命中
        if project_root and target.rstrip('/') == project_root:
            continue

        # 命中：裸 cd / pushd（行首或串接後，且非作用根還原、非子 shell）
        return target

    # 排除 3 & 4: git -C / uv --directory 不含 cd 指令，天然不命中上方掃描
    return None


def _detect_bare_cd(command: str) -> bool:
    """偵測裸 cd / pushd，回傳是否命中（細節見 _find_bare_cd_target）。

    test-only：main() 流程直接呼叫 _find_bare_cd_target() 取得 target 供
    DENY reason 使用，本函式僅供測試以布林斷言簡化呼叫。
    """
    return _find_bare_cd_target(command) is not None


def _print_warning_message(command: str) -> None:
    """
    輸出警告訊息到 stderr

    Args:
        command: 檢測到的 Bash 命令
    """
    # 截短命令顯示（最多 100 字元）
    display_command = command[:100] + ('...' if len(command) > 100 else '')

    warning = format_message(
        ValidationMessages.BASH_EDIT_DETAILED_WARNING,
        command=display_command
    )
    return warning


def _bare_cd_warning_message(command: str) -> str:
    """
    產生裸 cd 警告訊息（走 ValidationMessages 常數）。

    Args:
        command: 偵測到裸 cd 的 Bash 命令

    Returns:
        str - 格式化後的提示訊息
    """
    display_command = command[:100] + ('...' if len(command) > 100 else '')
    return format_message(
        ValidationMessages.BARE_CD_WARNING,
        command=display_command
    )


def _bare_cd_deny_reason(target: str) -> str:
    """
    產生裸 cd DENY 的 permission_decision_reason（含命中 target + 替代指引）。

    DENY 在命令送出前擋下，cwd 不因該次命令改變（IMP-008 三度復發後由 warn
    升級為 DENY）。已知放行面見檔頭「行為」段——本函式不宣稱涵蓋所有改變
    cwd 的形式。reason 提供 git -C / 子 shell / uv --directory 三種合法替代。

    Args:
        target: 命中的裸 cd/pushd target 路徑

    Returns:
        str - DENY reason 文字
    """
    return (
        "偵測到裸 cd/pushd（target={}）。主線程的 cd 會延續到之後的 Bash 呼叫，"
        "後續相對路徑改以新目錄解析（IMP-008）。請改用以下合法替代：\n"
        "  - git 操作：git -C <abs> <cmd>（首選，完全不換 cwd）\n"
        "  - 一般命令：子 shell (cd <dir> && <cmd>)\n"
        "  - uv 專案：uv --directory <dir> run <cmd>\n"
        "詳見 .claude/rules/core/bash-tool-usage-rules.md 規則一"
    ).format(target)


def _caller_is_subagent(input_data: dict, logger) -> bool:
    """呼叫者是否為子代理人；判定失敗視為主線程（擋下側）。"""
    try:
        return is_subagent_environment(input_data)
    except Exception as e:
        logger.error("呼叫身份判定失敗，裸 cd 視為主線程: %s", e)
        sys.stderr.write("[bash-edit-guard] 呼叫身份判定失敗，裸 cd 視為主線程: %s\n" % e)
        return False


def _heredoc_end(text: str, pos: int, heredocs):
    """pos 起依序吃掉各 heredoc 本體，回傳最後一個結束行的行尾位置。

    找不到結束行，或未引號的本體含命令替換（會在本 shell 之前展開）時回傳 None。
    """
    for delimiter, strips_tabs, quoted in heredocs:
        while True:
            if pos >= len(text):
                return None
            end = text.find("\n", pos + 1)
            end = len(text) if end < 0 else end
            line = text[pos + 1:end]
            pos = end
            if (line.lstrip("\t") if strips_tabs else line) == delimiter:
                break
            if not quoted and ("$(" in line or "`" in line):
                return None
    return pos


def _scan_shell(text: str, start: int, closer: str, inners: list):
    """掃描到 closer（"" 為字串結尾）。

    回傳 (去掉註解與 heredoc 本體、替換內層改為佔位詞的文字, 本層不在引號與括號內的
    運算子, closer 之後位置)；替換內層另收進 inners。引號、括號或 heredoc 無法配對，
    或替換內含 case（其 `)` 無法配對）時回傳 None。
    """
    out, ops, nests, heredocs = [], [], [], []
    i, in_double, has_word = start, False, False
    while i < len(text):
        char = text[i]
        if char == "\\":
            if text[i + 1:i + 2] != "\n":  # 行接續整組丟棄
                out.append(text[i:i + 2])
                has_word = True
            i += 2
            continue
        if not in_double and not nests and char == closer:
            return None if heredocs else ("".join(out), ops, i + 1)
        opener = _SUBSTITUTION_OPENER.match(text, i)
        if char == "`" or (opener and (not in_double or opener.group(1) == "$")):
            inner = _scan_shell(text, i + (1 if char == "`" else 2),
                                "`" if char == "`" else ")", inners)
            if inner is None or _CASE_WORD.search(inner[0]):
                return None
            inners.append(inner[0])
            out.append(("=" if opener and opener.group(1) == "=" else "") + "__SUB__")
            i, has_word = inner[2], True
            continue
        if text.startswith("${", i):
            nests.append("}")
            out.append("${")
            i, has_word = i + 2, True
            continue
        if nests and char == nests[-1] and (char == "}" or not in_double):
            nests.pop()
        elif not in_double:
            if char == "'" or text.startswith("$'", i):
                quoted = (_ANSI_QUOTED if char == "$" else _SINGLE_QUOTED).match(text, i)
                if quoted is None:
                    return None
                out.append(quoted.group(0))
                i, has_word = quoted.end(), True
                continue
            if char == "#" and (i == start or text[i - 1] in _COMMENT_BOUNDARY):
                end = text.find("\n", i)
                i = len(text) if end < 0 else end
                continue
            if text.startswith("<<<", i):
                out.append("<<<")
                i, has_word = i + 3, True
                continue
            if text.startswith("<<", i):
                header = _HEREDOC_HEADER.match(text, i)
                if header is None:
                    return None
                dash, escaped, quote, delimiter = header.groups()
                heredocs.append((delimiter, bool(dash), bool(escaped or quote)))
                out.append("< __HEREDOC__")
                i, has_word = header.end(), True
                continue
            if char == "(":
                nests.append(")")
            elif char == ")":
                return None
            elif char == "\n":
                if heredocs:
                    i = _heredoc_end(text, i, heredocs)
                    if i is None:
                        return None
                    heredocs = []
                    continue
                if not nests and has_word:
                    ops.append("\n")
                    has_word = False
                out.append(char)
                i += 1
                continue
            elif char in ";&|" and not nests:
                # >&、<&、&>、>| 是重導向的一部分
                redirect = ((char in "&|" and text[i - 1:i] in (">", "<"))
                            or (char == "&" and text[i + 1:i + 2] == ">"))
                if not redirect:
                    run = _OPERATOR_RUN.match(text, i).group(0)
                    ops.append(run)
                    out.append(run)
                    i, has_word = i + len(run), False
                    continue
        if char == '"':
            in_double = not in_double
        out.append(char)
        has_word = has_word or not char.isspace()
        i += 1
    if closer or in_double or nests:
        return None
    if ops and not has_word and ops[-1] in (";", "\n"):
        ops.pop()  # 結尾的分號與換行後面沒有命令
    return "".join(out), ops, i


def _scan_command(command: str):
    """(最外層文字, 最外層運算子, 各命令替換內層文字)；無法確定時回傳 None。"""
    if "((" in command and "<<" in command:  # 算術的位移運算會被當成 heredoc 標頭
        return None
    inners: list = []
    try:
        scanned = _scan_shell(command, 0, "", inners)
    except RecursionError:  # 巢狀過深視為無法確定（擋下側），呼叫端記 decision=deny
        return None
    return None if scanned is None else (scanned[0], scanned[1], inners)


def _command_and_args(statement):
    """(命令位置的字, 其後引數)；略過保留字與前置重導向，沒有命令位置時回傳 ("", [])。"""
    start = 0
    while start < len(statement):
        if statement[start] in _SHELL_PREFIX_WORDS:
            start += 1
        elif _REDIRECT_TOKEN.match(statement[start]):
            start += 2
        else:
            break
    statement = statement[start:]
    index = skip_wrappers(statement)
    if index is None or index >= len(statement):
        return "", []
    return statement[index], statement[index + 1:]


def _changes_directory(statement) -> bool:
    word, args = _command_and_args(statement)
    return word in _CD_FAMILY or (
        word in ("eval", "trap") and bool(_CD_WORD.search(" ".join(args))))


def _structure_cause(every):
    """呼叫內（所有巢狀深度）不是恰好一個 cd 類語句的原因；通過回傳 None。"""
    if any(token in _DIR_STACK_WORDS for statement in every for token in statement):
        return "呼叫內有 pushd 或 popd"
    if sum(1 for statement in every if _changes_directory(statement)) != 1:
        return "呼叫內的 cd 類語句不是恰好一個（子殼、大括號群組、迴圈、命令替換內層一併計數）"
    return None


def _cd_target_cause(args):
    """cd 的引數不是單一靜態目標、或把輸出重導向到檔案的原因；通過回傳 None。"""
    targets, redirects = [], []
    tokens = iter(args)
    for token in tokens:
        if _REDIRECT_TOKEN.match(token):
            if targets and targets[-1].isdigit():
                targets.pop()  # `2>/dev/null` 切成 2、>、/dev/null
            if not token[-1].isdigit():
                redirects.append(next(tokens, ""))
        elif token not in _CD_OPTIONS:
            targets.append(token)
    if len(targets) != 1 or _DYNAMIC_TARGET.search(targets[0]):
        return "cd 的目標含變數、命令替換、萬用字元或折返，或引數不是恰好一個"
    if any(dest != "/dev/null" and not dest.isdigit() for dest in redirects):
        return "cd 語句帶有寫到檔案的重導向（寫入位置在原目錄）"
    return None


def _quoted_heredoc_marker(command: str, literal_ranges) -> bool:
    """引號內是否有 `<<`：寫入目標抽取的 heredoc 剝除可能因此吃掉後續的真實命令行。"""
    return any(command[start] in "'\"" and "<<" in command[start:end]
               for start, end in literal_ranges)


def _shape_cause(command: str, outer: str, ops, every):
    """cd 之後的命令不保證只在 cd 成功後執行的原因；通過回傳 None。"""
    if not _LEADING_CD.match(outer):
        return "cd 不是命令的第一個語句"
    cause = _cd_target_cause(_command_and_args(parse_command_statements(outer)[0])[1])
    if cause is not None:
        return cause
    if ops[:1] != ["&&"] or any(op not in _ALLOWED_OPERATORS for op in ops):
        return "cd 之後的最外層連接符不全是 &&（管線只能接在 && 之後）"
    if any(_may_change_directory(_command_and_args(statement)[0]) for statement in every):
        return "呼叫內有 eval、source 或以變數組出的命令字"
    if _quoted_heredoc_marker(command, _literal_offset_ranges(command)):
        return "引號內有 heredoc 標頭字樣"
    return None


def _may_change_directory(word: str) -> bool:
    """命令字可能在本 shell 換目錄。

    含 eval／source、變數、命令替換或大括號展開組出的字，以及 zsh AUTO_CD 的目錄寫法。
    """
    return (word in _SCRIPT_RUNNERS or "$" in word or "__SUB__" in word or "{" in word
            or word.endswith(("..", "/")))


def _has_unanchored_write(command: str, cwd: str) -> bool:
    """命令是否有需要 payload cwd 才能判定位置的寫入。"""
    opaque: list = []
    targets = list(iter_checkout_write_targets(command, cwd, opaque))
    return bool(opaque) or any(not raw.startswith("/") for raw, _rel, _why in targets)


def _chained_write_failure(command, input_data, cwd, managed, logger):
    """放行前寫入目標無法判定的原因（呼叫端擋下）；可判定回傳 None。"""
    try:
        if managed is None:
            return "寫入目標抽取失敗"
        if not input_data.get("cwd") and _has_unanchored_write(command, cwd):
            return "payload 沒有 cwd，寫入目標的位置無法判定"
        return None
    except Exception as e:  # 判定失敗落在擋下側
        logger.error("子代理人裸 cd 寫入判定失敗，擋下: %s", e)
        sys.stderr.write("[bash-edit-guard] 子代理人裸 cd 判定失敗，擋下: %s\n" % e)
        return str(e)


def _is_cd_only(statements) -> bool:
    """語句只含 cd 類命令與無作用語句（純賦值、true、exit 等），且至少一條 cd 類。"""
    seen_cd = False
    for tokens in statements:
        statement = [token for token in tokens if token not in ("{", "}")]
        if not statement:
            continue
        if statement[0] in _CD_FAMILY:
            seen_cd = True
        elif not (statement[0] in _NOOP_COMMANDS
                  or all(_ASSIGNMENT_RE.match(token) for token in statement)):
            return False
    return seen_cd


def get_agent_cwd_state_dir() -> Path:
    """子代理人 cwd 狀態檔目錄（主倉庫的 .claude/hook-state）。"""
    return get_shared_state_root(get_project_root()) / ".claude" / "hook-state"


def _remove_expired_cwd_states(state_dir: Path) -> None:
    expired_before = time.time() - AGENT_CWD_STATE_MAX_AGE_SECONDS
    for path in state_dir.glob(AGENT_CWD_STATE_PREFIX + "*"):
        try:
            if path.stat().st_mtime < expired_before:
                path.unlink(missing_ok=True)
        except FileNotFoundError:  # 另一個 hook 行程已刪除，非本次呼叫的狀態檔
            continue


def _agent_cwd_drift(input_data: dict, logger):
    """同一 agent_id 的 payload cwd 與首次不同時回傳 (首次, 本次)，其餘回傳 None。

    cwd 不同代表平台可能延續了 cd（子代理人放行的前提不成立）。首次呼叫記錄 cwd。
    狀態檔讀寫失敗拋例外，由呼叫端擋下。
    """
    cwd = str(input_data.get("cwd") or "").rstrip("/")
    if not cwd:
        logger.info("premise_check=skipped reason=no_cwd")
        return None
    agent_key = re.sub(r"[^A-Za-z0-9_-]", "_", str(input_data.get("agent_id")))
    state_dir = get_agent_cwd_state_dir()
    state_file = state_dir / (AGENT_CWD_STATE_PREFIX + agent_key)
    if state_file.exists():
        first = state_file.read_text(encoding="utf-8")
        return None if first == cwd else (first, cwd)
    state_dir.mkdir(parents=True, exist_ok=True)
    _remove_expired_cwd_states(state_dir)
    state_file.write_text(cwd, encoding="utf-8")
    return None


def _bare_cd_rule_for_caller(command: str, input_data: dict, logger):
    """裸 cd 命中後依呼叫者與命令形態回傳 (規則代號, 附帶資料)。"""
    if not _caller_is_subagent(input_data, logger):
        return RULE_MAIN, None
    try:
        return _subagent_bare_cd_rule(command, input_data, logger)
    except Exception as e:  # 判定失敗落在擋下側，不落到 main 最外層的放行
        logger.error("子代理人裸 cd 判定失敗，擋下: %s", e)
        sys.stderr.write("[bash-edit-guard] 子代理人裸 cd 判定失敗，擋下: %s\n" % e)
        return RULE_JUDGE_FAILED, str(e)


def _subagent_bare_cd_rule(command: str, input_data: dict, logger):
    if len(command) > _MAX_JUDGED_COMMAND_LENGTH:
        return RULE_JUDGE_FAILED, "命令超過 %d 字元" % _MAX_JUDGED_COMMAND_LENGTH
    scanned = _scan_command(command)
    if scanned is None or parse_command_statements(command) is None:
        return RULE_UNPARSED, None
    outer, ops, inners = scanned
    parsed = [parse_command_statements(part) for part in [outer] + inners]
    if any(part is None for part in parsed):
        return RULE_UNPARSED, None
    statements = parsed[0]
    every = [statement for part in parsed for statement in part]
    cause = _structure_cause(every)
    if cause is not None:
        return RULE_NOT_SINGLE_STATIC, cause
    if _is_cd_only(statements):
        return RULE_CD_ONLY, None
    commits = find_git_invocations(command, {"commit"}, scan=True)
    if commits is None:
        return RULE_UNPARSED, None
    if commits:
        return RULE_GIT_COMMIT, None
    cause = _shape_cause(command, outer, ops, every)
    if cause is not None:
        return RULE_NOT_SINGLE_STATIC, cause
    drift = _agent_cwd_drift(input_data, logger)
    if drift is not None:
        return RULE_CWD_DRIFT, drift
    return RULE_CHAINED, None


def _bare_cd_subagent_deny_reason(rule: str, target: str, detail) -> str:
    """子代理人仍擋下時的理由。"""
    if rule == RULE_NOT_SINGLE_STATIC:
        return (
            "子代理人的 cd 不延續到下一次 Bash 呼叫，只有單一、靜態目標的 cd 放在第一個語句、"
            "之後以 && 接命令才放行（原因：{}；target={}），裸 cd 仍擋下。可行寫法："
            "cd <dir> && <cmd>、子 shell (cd <dir> && <cmd>)、git -C <abs> 或絕對路徑。"
        ).format(detail, target)
    if rule == RULE_JUDGE_FAILED:
        return (
            "裸 cd 的判定失敗（{}），無法確認放行條件，仍擋下（target={}）。可行寫法："
            "cd <dir> && <cmd>、子 shell (cd <dir> && <cmd>)、git -C <abs> 或絕對路徑。"
        ).format(detail, target)
    if rule == RULE_CD_ONLY:
        return (
            "整個 Bash 呼叫只有 cd/pushd（target={}）。子代理人的 cd 不延續到下一次 "
            "Bash 呼叫，單獨 cd 不會改變之後命令的目錄。請把 cd 與要執行的命令寫在同一次"
            "呼叫（cd <dir> && <cmd>），或改用絕對路徑、git -C <abs>。"
        ).format(target)
    if rule == RULE_GIT_COMMIT:
        return (
            "cd 之後接 git commit 仍擋下（target={}）：保護分支守衛只解析 "
            "git -C <abs> commit 與子 shell (cd <abs> && git commit) 兩種寫法。"
            "請改用其中一種。"
        ).format(target)
    if rule == RULE_CWD_DRIFT:
        return (
            "同一代理人的工作目錄與第一次不同（首次 {}，本次 {}）：平台可能延續了 cd，"
            "裸 cd 改回擋下（target={}）。請改用 git -C <abs>、子 shell "
            "(cd <dir> && <cmd>) 或絕對路徑，並在回報中附上本訊息。"
        ).format(detail[0], detail[1], target)
    return (
        "命令無法切分語句，無法確認 cd 之後是否接其他命令（target={}），裸 cd 仍擋下。"
        "請改用 git -C <abs>、子 shell (cd <dir> && <cmd>) 或絕對路徑。"
    ).format(target)


def _safe_text(builder, fallback: str, logger) -> str:
    """判定完成後組文字；組裝失敗回傳固定文字，判定結果不變。"""
    return build_text_or_fallback(builder, fallback, "bash-edit-guard", logger)


def _join_context(parts):
    """以空行相接，濾掉組裝失敗的空提醒；全空回傳 None（不送 additionalContext）。"""
    return "\n\n".join(p for p in parts if p) or None


def main() -> int:
    """主入口點"""
    logger = setup_hook_logging("bash-edit-guard")

    try:
        # 讀取 JSON 輸入
        input_data = read_json_from_stdin(logger)
        if input_data is None:
            return 0
        tool_name = input_data.get("tool_name", "")
        tool_input = input_data.get("tool_input") or {}

        # 檢查是否為 Bash 工具
        if tool_name != "Bash":
            # 非 Bash 工具：直接允許
            logger.info("跳過: 工具類型 %s 不是 Bash", tool_name)
            return 0

        # 取得命令內容
        command = tool_input.get("command", "")

        # 兩偵測獨立：原地編輯偵測 + 裸 cd 偵測，各自蒐集警告
        # 兩者共用同一套字面區段抑制，避免重複計算
        warnings = []
        literal_ranges = _literal_offset_ranges(command)

        cwd = input_data.get("cwd") or os.getcwd()

        if _detect_bash_edit_patterns(command, literal_ranges):
            # 診斷日誌記錄完整命令（不截斷）以利 FP 診斷；UI 訊息仍截短顯示
            logger.info("警告: 偵測到編輯操作 - %s", command)
            if (_caller_is_subagent(input_data, logger)
                    and _all_targets_unmanaged(command, cwd, logger)):
                logger.info("decision=allow reason=unmanaged_subagent_edit cmd=%s", command)
            else:
                warnings.append(_safe_text(lambda: _print_warning_message(command), "", logger))

        # payload 缺 cwd 時不呼叫 helper（其缺 cwd 會寫 stderr），沿用環境變數
        env_root = os.environ.get('CLAUDE_PROJECT_DIR')
        action_root = (
            str(get_action_root(input_data, Path(env_root) if env_root else None))
            if input_data.get("cwd") else None
        )
        bare_cd_target = _find_bare_cd_target(command, literal_ranges, action_root)
        bare_cd_rule, bare_cd_detail = None, None
        if bare_cd_target is not None:
            # 診斷日誌記錄完整命令 + 命中 target（不截斷）以利 FP 診斷
            logger.info(
                "提示: 偵測到裸 cd/pushd（target=%s）- %s",
                bare_cd_target,
                command,
            )
            bare_cd_rule, bare_cd_detail = _bare_cd_rule_for_caller(command, input_data, logger)
            if bare_cd_rule == RULE_MAIN:
                warnings.append(_safe_text(
                    lambda: _bare_cd_warning_message(command), "", logger))

        # 受管路徑分級：寫入目標由 bash-write-boundary-guard 的抽取判定
        managed = _managed_write_targets(command, cwd, logger)
        if bare_cd_rule == RULE_CHAINED:
            failure = _chained_write_failure(command, input_data, cwd, managed, logger)
            if failure is None:
                logger.info("decision=allow reason=%s target=%s agent_id=%s cmd=%s",
                            bare_cd_rule, bare_cd_target, input_data.get("agent_id"), command)
                bare_cd_target = None
            else:
                bare_cd_rule, bare_cd_detail = RULE_JUDGE_FAILED, failure
        ticket_hits, managed_hits = managed if managed is not None else ([], [])

        # 子代理人被擋的裸 cd 沒有提醒（warnings 為空），須另行檢查 bare_cd_target
        if not warnings and not ticket_hits and not managed_hits and bare_cd_target is None:
            # 不符合任何偵測模式：直接允許
            logger.info("允許: 正常 Bash 命令")
            return 0

        is_agent = _caller_is_subagent(input_data, logger)
        source = "agent" if is_agent else "main"
        deny_managed = is_agent and bool(managed_hits)

        # bare cd、ticket md、代理人寫受管路徑任一命中 → DENY（命令送出前擋下）。
        # 裸 cd 的已知放行面見檔頭「行為」段。cd + edit 同時命中以 deny 為準。
        if bare_cd_target is not None or ticket_hits or deny_managed:
            reasons = []
            if ticket_hits:
                logger.info("decision=deny reason=ticket_md paths=%s cmd=%s", ticket_hits, command)
                reasons.append(_safe_text(
                    lambda: _ticket_md_deny_reason(ticket_hits), BLOCK_REASON_FALLBACK, logger))
            if deny_managed:
                logger.info("decision=deny reason=managed_path source=%s paths=%s cmd=%s",
                            source, managed_hits, command)
                reasons.append(_safe_text(
                    lambda: _managed_write_deny_reason(managed_hits),
                    BLOCK_REASON_FALLBACK, logger))
            if bare_cd_target is not None:
                logger.info("decision=deny reason=%s target=%s agent_id=%s cmd=%s",
                            bare_cd_rule, bare_cd_target, input_data.get("agent_id"), command)
                if bare_cd_rule == RULE_MAIN:
                    builder = lambda: _bare_cd_deny_reason(bare_cd_target)
                else:
                    builder = lambda: _bare_cd_subagent_deny_reason(
                        bare_cd_rule, bare_cd_target, bare_cd_detail)
                reasons.append(_safe_text(builder, BLOCK_REASON_FALLBACK, logger))
            emit_hook_output(
                "PreToolUse",
                additional_context=_join_context(warnings),
                permission_decision="deny",
                permission_decision_reason="\n\n".join(reasons),
            )
            return 0

        # 主線程寫其餘受管路徑 → 只送 additionalContext，不帶 permission_decision
        # （不擴大略過權限提示的範圍）
        if managed_hits:
            logger.info("decision=warn reason=managed_path source=%s paths=%s cmd=%s",
                        source, managed_hits, command)
            emit_hook_output(
                "PreToolUse",
                additional_context=_join_context([_managed_write_warning(managed_hits)] + warnings),
            )
            return 0

        # 僅 sed/perl 原地編輯 → 只送 additionalContext 警告，不帶 permission_decision
        # （allow 會略過平台的權限提示，等於代用戶核可）
        emit_hook_output(
            "PreToolUse",
            additional_context=_join_context(warnings),
        )

        return 0

    except json.JSONDecodeError as e:
        logger.error("JSON 解析錯誤: %s", e)
        # JSON 解析失敗：直接允許執行，不阻塊
        return 0
    except Exception as e:
        logger.error("執行錯誤: %s", e)
        sys.stderr.write("[bash-edit-guard] 執行錯誤，放行: %s\n" % e)
        # 任何錯誤都不阻塊（非阻塞原則）
        return 0


if __name__ == "__main__":
    exit_code = run_hook_safely(main, "bash-edit-guard")
    sys.exit(exit_code)
