#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""
Git Ref Transaction Content Guard - 原生 git `reference-transaction` hook

背景（實測，非文件敘述，見同節「已知邊界」段落與
`.claude/references/rule-enforcement-binding-points.md`）：
commit-stage-guard-gate-hook.py 掛 PreToolUse（Bash matcher），觸發判準是
命令字面含 `git commit` 子命令。實測確認以下寫入 ref 的路徑不含此字面，
對該 hook 完全零命中：

1. 隔離索引提交（`commit-tree` + `update-ref`）——`ticket track commit`
   （`.claude/skills/ticket/ticket_system/lib/git_ops.py`
   `commit_files_isolated`）與 `ticket-md-auto-commit-hook.py`
   （PostToolUse 自動提交，獨立實作同一手法）皆走此路徑；且該路徑由
   ticket CLI 內部以 subprocess 發出，PreToolUse 收到的命令首 token 是
   `ticket` 非 `git`，屬雙重繞過。
2. `git merge --continue`（子命令為 `merge`，非 `commit`）。

本 hook 改綁「ref 寫入」這個**事件**本身，而非任何命令字面——不論呼叫端
是 `git commit`、`ticket track commit` 內部的 plumbing 呼叫、或未來任何
新寫法，只要最終落地為對 `refs/heads/*` 的一次寫入，就會被本 hook 看見。
此為本票選型依據的核心（掃描點的正確綁定對象是事件而非命令）。

============================================================
選型依據（實測，非文件敘述）
============================================================
`pre-commit` / `commit-msg` 等傳統 git hook 一樣綁在 `git commit` 命令
上，對 `commit-tree` + `update-ref` 路徑同樣零命中（本身也是「綁命令」
的變體，只是換了一層）。`reference-transaction`（git 2.28+）是本機唯一
綁「ref transaction 事件」而非命令的原生掛載點，實測（git 2.50.1）：

| 路徑 | `reference-transaction` |
|------|:---:|
| `git commit` | 觸發 |
| `git commit --no-verify` | 觸發（`--no-verify` 只跳過 pre-commit/commit-msg，不影響本掛載點） |
| `commit-tree` + `update-ref`（隔離索引） | 觸發 |
| `git merge --continue` | 觸發 |

四項皆以拋棄式 repo 實測確認（`prepared` 狀態回傳非零離開碼可中止該次
ref transaction，`fatal: ref updates aborted by hook`）。

============================================================
`prepared` / `committed` / `aborted` 三態
============================================================
`reference-transaction` 對每次 ref transaction 觸發多次（`prepared` ->
`committed` 或 `aborted`）。**只有 `prepared` 狀態的非零離開碼會中止交易**
（手冊所載，實測相符）；`committed`/`aborted` 狀態的離開碼被忽略。本 hook
只在 `state == "prepared"` 時執行實質檢查，其餘狀態立即 exit 0（避免對
`committed`/`aborted` 的無意義呼叫重複付出檢查成本）。

============================================================
判定「本次 transaction 引入哪些新內容」
============================================================
stdin 收到的是 `<old-oid> SP <new-oid> SP <ref-name>` 逐行清單（不是
diff）。`old-oid` 是否可靠因命令而異（部分命令不提供 CAS 期望值時一律送
全零，即使該 ref 早已存在，如 `git checkout -b` 建立指向既有 commit 的新
分支），故不直接以 `old-oid` 是否全零判斷「建立」或「更新」。

改用 `git rev-list <new-oid> --not --all`：在 `prepared` 階段，本次
transaction 尚未寫入 ref，`--all` 反映的是**交易前**的既有 ref 集合，故
此指令的結果精確等於「本次 transaction 引入、且不曾被任何既有 ref
涵蓋的 commit 集合」——不論該 ref 是全新建立還是既有更新皆適用同一條
指令，不需分支判斷建立/更新。若結果為空（如 `git checkout -b` 建立分支
指向已被其他 ref 涵蓋的既有 commit），代表無新內容，直接放行，避免對
「純 ref 重新指向」的常見操作（如新建分支、fast-forward）付出無意義的
掃描成本。

同一次 transaction 若有多個 `refs/heads/*` 行（如合併同時動到多個 ref），
每個新 commit 只掃描一次（跨行去重），對每個新 commit 以其第一個 parent
為基準做 diff（根 commit 則以 git 空樹 SHA 為基準）——多 parent 的合併
commit 因其他分支的祖先若「新」也會各自出現在 rev-list 結果中並被獨立
掃描，故以 first-parent 為單一 commit 的 diff 基準不會漏掃合併帶入的新
內容。

============================================================
已知邊界（刻意不做，非遺漏）
============================================================
- 只處理 `refs/heads/*` 與裸 `HEAD`（detached HEAD commit 直接寫
  `HEAD` 而非任何分支 ref）。其餘 ref（`refs/tags/*`、
  `refs/remotes/*`、`refs/stash`、rebase 期間的 `refs/rewritten/*` 等）
  一律略過——這些 ref 的內容變更若引入新 commit，該 commit 必然也會經由
  某個 `refs/heads/*` 更新被掃到（tag/remote-tracking ref 本身不是「新
  內容的原始來源」）；`HEAD` 這一分支目前未經實測覆蓋，屬推論式涵蓋。
- `git push` 更新的是遠端 repo 的 ref，屬另一個 repo 的
  `reference-transaction`（若遠端有安裝的話），本 hook 只在本機 repo
  生效，不涵蓋伺服器端。伺服器端把關（`pre-receive`）需另外評估，未經
  本票實測。
- 效能成本未經量測：`git rev-list <new-oid> --not --all` 隨全域 ref 數量
  增長而變貴，`reference-transaction` 對 fetch/reset/checkout 等高頻操作
  也會觸發（僅 `prepared` 狀態才執行實質工作，已降低一半觸發成本，但未
  對大型 repo 做效能基準測試）。
- 各 guard 若依賴 `tool_input`（如 Edit 的 old_string/new_string 部分替換
  語意）之處，改用「整個新 commit 相對其 first-parent 的 pre/post/added
  文字」近似，與 commit-stage-guard-gate-hook.py（掃 index）的既知邊界
  相同（見該檔檔頭「已知邊界」段）。

============================================================
安裝方式
============================================================
`.git/hooks/` 不受版本控制，本檔不會被 git 自動安裝為
`reference-transaction` hook。安裝由
`.claude/hooks/git-ref-transaction-guard-install-hook.py`（SessionStart）
負責：於 `git rev-parse --git-common-dir` 解析出的共用 hooks 目錄寫入一個
極小 shim，執行時以 `uv run --quiet` 呼叫本檔（shim 內容與安裝／冪等策略
見該檔 docstring）。

失敗語意：內部例外一律 fail-open（exit 0，放行本次 ref transaction），
但異常訊息必寫 stderr（git hook 的 stderr 會直接顯示於使用者終端機，
不同於 Claude Code PreToolUse 的 JSON channel）並記錄檔案日誌，避免單一
guard 載入失敗或程式錯誤全域擋下團隊所有 git 操作，同時符合「Hook 失敗
必須可見」的可觀測性要求。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib import setup_hook_logging  # noqa: E402
from lib.git_utils import (  # noqa: E402
    get_project_root,
    decode_git_text,
    parse_name_status_z,
    run_git_command,
    run_git_command_bytes,
)
from lib.commit_content_guards import (  # noqa: E402
    Finding,
    StagedFile,
    _run_all_checks,
    _build_deny_message,
    _build_warn_message,
)

EXIT_ALLOW = 0
# 專用離開碼，須與 install hook 的 GUARD_BLOCK_EXIT_CODE 一致；shim 只在收到
# 此碼時中止 ref transaction，其他非零（uv 失敗等）一律 fail-open。
EXIT_BLOCK = 87

# 預驗證模式（呼叫端在 update-ref 前以同一份 guard 試跑）：設為 "1" 時，
# 只有「無任何發現（含 WARN）、非合併」才在 stdout 輸出 PREVALIDATE_CLEAN；
# 其餘判定（deny、WARN、內部錯誤）照常以離開碼與 stderr 表達，呼叫端據此
# 決定是否為該次 update-ref 帶 GUARD_PREVALIDATED（見 install hook 的 shim）。
ENV_PREVALIDATE_ONLY = "GIT_REF_GUARD_PREVALIDATE_ONLY"
PREVALIDATE_CLEAN_TOKEN = "PREVALIDATE_CLEAN"

_HEADS_PREFIX = "refs/heads/"
_HEAD_REF = "HEAD"
_STATUS_DELETED = "D"  # git diff --name-status 的刪除狀態
_EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git 內建空樹物件


def _is_zero_oid(oid: str) -> bool:
    """判斷 oid 是否為全零（刪除訊號，或部分命令未提供 CAS 期望值時的
    佔位值——後者不代表刪除，見檔頭「判定新內容」段落，故只用於過濾
    `new-oid` 全零的刪除情境，不用於推斷建立/更新）。"""
    return bool(oid) and set(oid) == {"0"}


def _read_ref_transaction_lines() -> List[Tuple[str, str, str]]:
    """讀取 stdin 的 `<old-oid> SP <new-oid> SP <ref-name>` 逐行清單。"""
    lines: List[Tuple[str, str, str]] = []
    for raw in sys.stdin:
        parts = raw.rstrip("\n").split(" ", 2)
        if len(parts) != 3:
            continue
        old_oid, new_oid, ref_name = parts
        if not new_oid or not ref_name:
            continue
        lines.append((old_oid, new_oid, ref_name))
    return lines


def _collect_new_commits(new_oid: str, project_root: Path) -> List[str]:
    """`git rev-list <new_oid> --not --all`：prepared 階段尚未寫入 ref，
    `--all` 反映交易前的既有 ref 集合，結果即本次 transaction 引入且未被
    任何既有 ref 涵蓋的 commit 集合（見檔頭「判定新內容」段落）。"""
    ok, out = run_git_command(
        ["rev-list", new_oid, "--not", "--all"], cwd=str(project_root)
    )
    if not ok or not out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def _first_parent(commit_sha: str, project_root: Path) -> Optional[str]:
    ok, out = run_git_command(
        ["rev-parse", "--quiet", "--verify", f"{commit_sha}^"], cwd=str(project_root)
    )
    if not ok or not out.strip():
        return None
    return out.strip()


def _merge_in_progress(project_root: Path) -> bool:
    """判斷 repo 目前是否處於合併中（`MERGE_HEAD` 可解析）。

    偵測時機：本函式在 `main()` 呼叫一次，於 `prepared` 階段執行——此時
    git 已完成合併計算並寫入 index、建立 `MERGE_HEAD`，但尚未更新
    `refs/heads/*`（見檔頭「已知邊界」與本票背景）。`MERGE_HEAD` 只在
    `git merge` 啟動合併時建立，`commit-tree` + `update-ref` 隔離索引提交
    路徑與一般 `git commit` 皆不會建立此檔，故此判準不會誤判非合併路徑。
    `git merge --squash` 不建立 `MERGE_HEAD`（其結果為單 parent commit，
    與逐檔直接提交同視為需受 branch-verify 檢查，不豁免）。
    """
    ok, _ = run_git_command(
        ["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=str(project_root)
    )
    return ok


def _changed_files(pre_rev: str, new_rev: str, project_root: Path) -> List[str]:
    ok, out = run_git_command(
        ["diff", "--name-only", "-z", pre_rev, new_rev], cwd=str(project_root)
    )
    if not ok or not out:
        return []
    return [path for path in out.split("\0") if path]


def _rename_map(pre_rev: str, new_rev: str, project_root: Path) -> Dict[str, str]:
    """新路徑 -> 舊路徑對照表，語意與
    commit-stage-guard-gate-hook.py 的 `_get_staged_rename_map` 相同，
    差別僅在比對對象是兩個 commit revision 而非 index。"""
    ok, out = run_git_command(
        ["diff", "-M", "--name-status", "-z", pre_rev, new_rev],
        cwd=str(project_root),
    )
    if not ok or not out:
        return {}
    return {
        new_path: old_path
        for status, old_path, new_path in parse_name_status_z(out)
        if status.startswith("R") and old_path is not None
    }


def _deleted_paths(pre_rev: str, new_rev: str, project_root: Path) -> Set[str]:
    """在 new_rev 已不存在的路徑，含改名的舊路徑（不受 diff.renames 設定影響）。"""
    ok, out = run_git_command(
        ["diff", "--no-renames", "--name-only", "--diff-filter=D", "-z", pre_rev, new_rev],
        cwd=str(project_root),
    )
    return {path for path in out.split("\0") if path} if ok and out else set()


def _commit_message(commit_sha: str, project_root: Path, logger) -> Optional[str]:
    """commit 的完整訊息；取不到（含無法解碼）回 None，形似字檢查略過，其他檢查照跑。"""
    ok, out = run_git_command(["log", "-1", "--format=%B", commit_sha], cwd=str(project_root))
    if ok:
        return out
    msg = f"讀不到 commit {commit_sha[:12]} 的訊息，形似字檢查略過：{out}"
    sys.stderr.write(f"[git-ref-transaction-content-guard] {msg}\n")
    logger.warning(msg)
    return None


def _git_show(rev_spec: str, project_root: Path) -> str:
    ok, raw = run_git_command_bytes(["show", rev_spec], cwd=str(project_root))
    return decode_git_text(raw, rev_spec.split(":", 1)[-1]) if ok else ""


def _added_text(
    pre_rev: str,
    new_rev: str,
    rel_path: str,
    project_root: Path,
    old_path: Optional[str] = None,
) -> str:
    args = ["diff"]
    if old_path is not None:
        args.append("-M")
    args += [pre_rev, new_rev, "--"]
    if old_path is not None:
        args.append(old_path)
    args.append(rel_path)
    ok, raw = run_git_command_bytes(args, cwd=str(project_root))
    if not ok:
        return ""
    out = decode_git_text(raw, rel_path)
    if not out:
        return ""
    return "\n".join(
        line[1:]
        for line in out.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def _build_commit_scan_file(
    rel_path: str,
    pre_rev: str,
    new_rev: str,
    project_root: Path,
    rename_map: Dict[str, str],
    deleted_paths: Set[str],
) -> StagedFile:
    old_path = rename_map.get(rel_path)
    pre_path = old_path if old_path is not None else rel_path
    pre_text = _git_show(f"{pre_rev}:{pre_path}", project_root)
    post_text = _git_show(f"{new_rev}:{rel_path}", project_root)
    added_text = _added_text(pre_rev, new_rev, rel_path, project_root, old_path=old_path)
    return StagedFile(
        rel_path, pre_text, post_text, added_text, deleted=rel_path in deleted_paths)


def _build_scan_files_legacy(commit_sha: str, project_root: Path) -> List[StagedFile]:
    """逐檔實作：每個變更檔各自 `git show` 兩次 + `git diff` 一次。

    批次路徑（`_build_scan_files_batched`）無法確認結果與此等價時的 fallback，
    同時是等價性測試的對照基準——兩者對同一輸入必須產生逐項相同的 StagedFile。
    """
    parent = _first_parent(commit_sha, project_root)
    pre_rev = parent if parent is not None else _EMPTY_TREE_SHA
    changed = _changed_files(pre_rev, commit_sha, project_root)
    if not changed:
        return []
    rename_map = _rename_map(pre_rev, commit_sha, project_root)
    deleted_paths = _deleted_paths(pre_rev, commit_sha, project_root)
    return [
        _build_commit_scan_file(p, pre_rev, commit_sha, project_root, rename_map, deleted_paths)
        for p in changed
    ]


# ----------------------------------------------------------------------------
# 批次路徑：git 子程序數與變更檔數 F 無關
#
# 逐檔實作的子程序數為 O(F)，而本 hook 在 `prepared` 階段執行、期間持有 ref
# 鎖，所有並行 git 寫入都在等它。批次後每個新 commit 固定 2 個 diff
# （name-status、全量 patch），全部 blob 共用 1 個 `cat-file --batch`。
# ----------------------------------------------------------------------------

_DIFF_HEADER_PREFIX = "diff --git "
_GIT_BATCH_TIMEOUT_SECONDS = 30


def _collect_new_commits_with_parents(
    new_oids: List[str], project_root: Path
) -> Dict[str, Optional[str]]:
    """`git rev-list --parents <oids...> --not --all`：一次取得新 commit 集合
    與各自的第一個 parent（根 commit 為 None），取代逐 commit 的
    `rev-parse <sha>^`。多個 oid 的聯集等於逐 oid 結果的聯集。
    """
    if not new_oids:
        return {}
    ok, out = run_git_command(
        ["rev-list", "--parents"] + list(new_oids) + ["--not", "--all"],
        cwd=str(project_root),
    )
    if not ok:
        if len(new_oids) == 1:
            return {}  # 單一 oid 已是同一查詢，失敗即無新內容（與逐 oid 版相同）
        # 合併查詢失敗（如其中一個 oid 不可解析）：退回逐 oid 查詢，維持
        # 「單一 oid 失敗只影響該 oid」的原語意。
        merged: Dict[str, Optional[str]] = {}
        for oid in new_oids:
            merged.update(_collect_new_commits_with_parents([oid], project_root))
        return merged
    commits: Dict[str, Optional[str]] = {}
    for line in out.splitlines():
        parts = line.split()
        if parts:
            commits[parts[0]] = parts[1] if len(parts) > 1 else None
    return commits


def _collect_parent_counts(
    new_oids: List[str], project_root: Path
) -> Dict[str, int]:
    """各新 commit 的 parent 數（`rev-list --parents` 同一查詢語意）。

    合併豁免依此逐 commit 判定（parent 數 > 1），不依賴 MERGE_HEAD：
    `merge-tree` + `commit-tree` + `update-ref` 的 CAS 合併路徑不建立
    MERGE_HEAD，而 MERGE_HEAD 存在時的單 parent 提交也不是合併。
    """
    if not new_oids:
        return {}
    ok, out = run_git_command(
        ["rev-list", "--parents"] + list(new_oids) + ["--not", "--all"],
        cwd=str(project_root),
    )
    if not ok:
        return {}  # 取不到 parent 數 -> 全部視為非合併（保守：不給豁免）
    counts: Dict[str, int] = {}
    for line in out.splitlines():
        parts = line.split()
        if parts:
            counts[parts[0]] = len(parts) - 1
    return counts


def _split_patch_sections(patch_text: str) -> List[str]:
    """把全量 patch 依 `diff --git ` 標頭切成每個檔案一段（順序即 diff 佇列
    順序，與 name-status 的條目一一對應）。

    只以 "\\n" 切行：hunk 內容行必有 ` `/`+`/`-`/`\\` 前綴，以 `diff --git `
    開頭的行只可能是真標頭；若用 splitlines() 會被內容中的 U+2028 等分隔字元
    切出假標頭。
    """
    sections: List[List[str]] = []
    for line in patch_text.split("\n"):
        if line.startswith(_DIFF_HEADER_PREFIX):
            sections.append([])
        if sections:
            sections[-1].append(line)
    return ["\n".join(lines) for lines in sections]


def _added_text_from_section(section: str) -> str:
    return "\n".join(
        line[1:]
        for line in section.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def _cat_file_batch(specs: List[str], project_root: Path) -> Optional[List[str]]:
    """單一 `git cat-file --batch` 取回所有 `<rev>:<path>` 的文字內容。

    回傳與 specs 等長的清單；不存在 / 非 blob / 無法解碼者為 ""。文字正規化
    與逐檔實作的 `git show` + run_git_command 一致（換行統一為 \\n、去除尾端
    換行）。子程序失敗回傳 None，由呼叫端退回逐檔實作。
    """
    if not specs:
        return []
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.quotepath=false", "cat-file", "--batch"],
            input=("\n".join(specs) + "\n").encode("utf-8"),
            cwd=str(project_root),
            capture_output=True,
            timeout=_GIT_BATCH_TIMEOUT_SECONDS,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    data = result.stdout
    texts: List[str] = []
    pos = 0
    for _ in specs:
        newline = data.find(b"\n", pos)
        if newline < 0:
            return None
        header = data[pos:newline].split(b" ")
        pos = newline + 1
        if len(header) == 3 and header[1] == b"blob" and header[2].isdigit():
            size = int(header[2])
            raw = data[pos:pos + size]
            pos += size + 1  # 內容之後固定多一個換行
            # 無法解碼回 ""，並寫一行略過訊息（settings.json 除外，由語法檢查阻擋）
            texts.append(decode_git_text(raw, specs[len(texts)].split(":", 1)[-1]))
        elif len(header) == 3 and header[2].isdigit():
            pos += int(header[2]) + 1  # 非 blob（tree 等）：跳過內容，視為空
            texts.append("")
        else:
            texts.append("")  # missing / ambiguous
    return texts


def _build_scan_files_batched(
    commits: Dict[str, Optional[str]], project_root: Path
) -> Dict[str, List[StagedFile]]:
    """批次建立各新 commit 的 StagedFile；任何一步無法確認與逐檔實作等價時，
    該 commit（或整批）退回 `_build_scan_files_legacy`。"""
    result: Dict[str, List[StagedFile]] = {}
    pending = []  # (commit, pre_rev, entries, added_texts)
    for commit_sha, parent in commits.items():
        pre_rev = parent if parent is not None else _EMPTY_TREE_SHA
        ok, out = run_git_command(
            ["diff", "-M", "--name-status", "-z", pre_rev, commit_sha],
            cwd=str(project_root),
        )
        if not ok or not out:
            result[commit_sha] = []
            continue
        entries = parse_name_status_z(out)
        ok, raw_patch = run_git_command_bytes(
            ["diff", "-M", pre_rev, commit_sha], cwd=str(project_root))
        # 整體 patch 含非 UTF-8 位元組時 decode_git_text 回 ""（不印訊息，label=None）：
        # 區段數與條目數不符，退回逐檔實作，由逐檔路徑對無法解碼的檔印略過訊息，
        # 其餘文字檔照常被檢查。
        patch = decode_git_text(raw_patch) if ok else ""
        sections = _split_patch_sections(patch) if ok else []
        if len(sections) != len(entries):
            result[commit_sha] = _build_scan_files_legacy(commit_sha, project_root)
            continue
        pending.append((commit_sha, pre_rev, entries, [_added_text_from_section(s) for s in sections]))

    specs: List[str] = []
    for commit_sha, pre_rev, entries, _added in pending:
        for _status, old_path, new_path in entries:
            specs.append(f"{pre_rev}:{old_path if old_path is not None else new_path}")
            specs.append(f"{commit_sha}:{new_path}")
    texts = None if any("\n" in spec for spec in specs) else _cat_file_batch(specs, project_root)
    if texts is None:
        for commit_sha, _pre, _entries, _added in pending:
            result[commit_sha] = _build_scan_files_legacy(commit_sha, project_root)
        return result

    cursor = 0
    for commit_sha, _pre_rev, entries, added_texts in pending:
        files = []
        for (status, _old_path, new_path), added in zip(entries, added_texts):
            pre_text, post_text = texts[cursor], texts[cursor + 1]
            cursor += 2
            files.append(StagedFile(
                new_path, pre_text, post_text, added, deleted=status == _STATUS_DELETED))
        result[commit_sha] = files
    return result


# ----------------------------------------------------------------------------
# 合併閘門持有名額期間，擋非豁免檔推進閘門 target
# ----------------------------------------------------------------------------

ENV_HOLDER_BYPASS_REASON = "MERGE_GATE_HOLDER_BYPASS_REASON"
_GATE_COMMAND = "merge-gate"


def _is_reuse_exempt_fn():
    """載入 merge_gate.is_reuse_exempt（豁免清單唯一來源）。"""
    import importlib.util

    scripts = Path(__file__).resolve().parent.parent / "skills" / "worktree" / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("merge_gate_for_ref_guard", scripts / "merge_gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.is_reuse_exempt


def _common_dir(cwd: str) -> Optional[str]:
    """cwd 所在 repo 的 git common dir 絕對真實路徑；cwd 不存在或解析失敗回 None。"""
    if not cwd or not os.path.isdir(cwd):
        return None
    ok, out = run_git_command(["rev-parse", "--git-common-dir"], cwd=cwd)
    out = out.strip() if ok and out else ""
    if not out:
        return None
    return os.path.realpath(out if os.path.isabs(out) else os.path.join(cwd, out))


def _env_without_git_locals() -> Dict[str, str]:
    """去掉 git 本地環境變數（GIT_DIR 等）的環境。

    hook 由 git 呼叫時環境帶著本次交易 repo 的 GIT_DIR；沿用它解析別的目錄，
    得到的仍是交易 repo，holder 會被誤判為同 repo。清單取自 git 本身。
    """
    env = dict(os.environ)
    result = subprocess.run(["git", "rev-parse", "--local-env-vars"],
                            capture_output=True, text=True, env=env, timeout=10)
    if result.returncode != 0:
        raise RuntimeError(f"git rev-parse --local-env-vars 失敗：{result.stderr.strip()}")
    for name in result.stdout.split():
        env.pop(name, None)
    return env


def _holder_common_dir(cwd: str) -> Optional[str]:
    """holder.cwd 所在 repo 的 git common dir；不繼承本次交易的 git 本地環境變數。"""
    if not cwd or not os.path.isdir(cwd):
        return None
    result = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=cwd,
                            capture_output=True, text=True, env=_env_without_git_locals(), timeout=10)
    out = result.stdout.strip() if result.returncode == 0 else ""
    if not out:
        return None
    return os.path.realpath(out if os.path.isabs(out) else os.path.join(cwd, out))


def _holder_in_same_repo(info: dict, tx_common_dir: Optional[str], logger) -> bool:
    """holder.cwd 的 common dir 等於本次交易 repo 才算同 repo；無法解析視為不同 repo，寫 stderr 與日誌後放行。"""
    holder_common = _holder_common_dir(str(info.get("cwd") or ""))
    if holder_common is None or tx_common_dir is None:
        msg = f"holder.cwd 或本 repo 的 git common dir 無法解析，視為不同 repo 放行：cwd={info.get('cwd')}"
        sys.stderr.write(f"[git-ref-transaction-content-guard] {msg}\n")
        logger.warning(msg)
        return False
    return holder_common == tx_common_dir


def _live_gate_holder(targets: List[str], project_root: Path, logger) -> Optional[dict]:
    """同 repo、target 在 targets 內、command[0]==merge-gate 且 pid 存活的 holder；holder 不可讀時寫 stderr 與日誌並略過。"""
    from lib import slot_gate

    tx_common_dir = _common_dir(str(project_root))
    for path, info in slot_gate.read_holders(slot_gate.slot_dir()):
        if info is None:
            msg = f"holder 檔不可讀，放行（不判定閘門持有）：{path}"
            sys.stderr.write(f"[git-ref-transaction-content-guard] {msg}\n")
            logger.warning(msg)
            continue
        command, pid = info.get("command"), info.get("pid")
        if not (isinstance(command, list) and command[:1] == [_GATE_COMMAND] and isinstance(pid, int)):
            continue
        if info.get("target") in targets and not slot_gate._pid_gone(pid):
            if _holder_in_same_repo(info, tx_common_dir, logger):
                return info
    return None


def _holder_branch(holder: dict) -> str:
    command = holder.get("command") or []
    return str(holder.get("branch") or (command[1] if len(command) > 1 else "?"))


def _gate_holder_block_message(holder: dict, paths: List[str]) -> str:
    return (
        f"[git-ref-transaction-content-guard] 合併閘門持有名額中（持有者分支 {_holder_branch(holder)}，"
        f"pid={holder.get('pid')}，target={holder.get('target')}），本次推進含豁免清單外路徑 {paths[:3]}，"
        f"會使閘門驗證結果過期。\n"
        f"請等閘門釋放名額後再提交；確需立即提交時，在命令前加 {ENV_HOLDER_BYPASS_REASON}=<理由>（理由寫入日誌）。\n"
    )


def _check_gate_holder(targets: List[str], new_commits: Dict[str, Optional[str]],
                       project_root: Path, logger) -> bool:
    """回 True 表示應阻擋。"""
    if not targets:
        return False
    holder = _live_gate_holder(targets, project_root, logger)
    if holder is None:
        return False
    from lib import slot_gate

    if os.environ.get(slot_gate.HELD_ENV) == str(holder.get("pid")):
        return False  # 閘門自身（或其子程序鏈）的寫入
    is_exempt = _is_reuse_exempt_fn()
    outside: List[str] = []
    for sha, parent in new_commits.items():
        for path in _changed_files(parent or _EMPTY_TREE_SHA, sha, project_root):
            if not is_exempt(path) and path not in outside:
                outside.append(path)
    if not outside:
        return False
    reason = os.environ.get(ENV_HOLDER_BYPASS_REASON, "").strip()
    if reason:
        msg = f"閘門持有期間以逃生閥放行：理由={reason} holder_pid={holder.get('pid')} paths={outside[:3]}"
        sys.stderr.write(f"[git-ref-transaction-content-guard] {msg}\n")
        logger.warning(msg)
        return False
    logger.warning("閘門持有期間阻擋：holder=%s paths=%s", holder, outside[:5])
    sys.stderr.write(_gate_holder_block_message(holder, outside))
    return True


def main() -> int:
    logger = setup_hook_logging("git-ref-transaction-content-guard")

    state = sys.argv[1] if len(sys.argv) > 1 else ""
    ref_lines = _read_ref_transaction_lines()

    if state != "prepared":
        # 僅 prepared 狀態的非零離開碼會中止交易，其餘狀態無需執行實質
        # 檢查（見檔頭「prepared / committed / aborted 三態」段落）。
        logger.debug("state=%s 非 prepared，略過（無需實質檢查）", state)
        return EXIT_ALLOW

    # 本 hook 由寫入發生的 worktree 為 cwd 呼叫；根以 cwd 的 toplevel 為準，
    # 不讓 CLAUDE_PROJECT_DIR 指向別的 checkout。
    ok, top = run_git_command(["rev-parse", "--show-toplevel"])
    project_root = Path(top) if ok and top else get_project_root()

    new_oids: List[str] = []
    written_branch: Optional[str] = None
    for old_oid, new_oid, ref_name in ref_lines:
        if not (ref_name.startswith(_HEADS_PREFIX) or ref_name == _HEAD_REF):
            continue
        if _is_zero_oid(new_oid):
            continue  # 刪除，無新內容
        if new_oid not in new_oids:
            new_oids.append(new_oid)
        # 分支以本次寫入的 ref 為準；HEAD（detached）不帶分支名，維持讀 HEAD。
        if ref_name.startswith(_HEADS_PREFIX) and written_branch is None:
            written_branch = ref_name[len(_HEADS_PREFIX):]

    new_commits = _collect_new_commits_with_parents(new_oids, project_root)

    if not new_commits:
        logger.debug("本次 transaction 無新 commit（純 ref 重新指向），放行")
        return EXIT_ALLOW

    try:
        gate_blocked = _check_gate_holder(
            [r[len(_HEADS_PREFIX):] for _o, n, r in ref_lines
             if r.startswith(_HEADS_PREFIX) and not _is_zero_oid(n)],
            new_commits, project_root, logger)
    except Exception as exc:  # noqa: BLE001 — 閘門持有檢查失敗 fail-open，但必須可見
        gate_blocked = False
        sys.stderr.write(f"[git-ref-transaction-content-guard] 閘門持有檢查失敗，放行：{exc}\n")
        logger.error("閘門持有檢查失敗：%s", exc)
    if gate_blocked:
        return EXIT_BLOCK

    # MERGE_HEAD 只留給 deny 提示與預驗證 token；合併豁免改逐 commit 依 parent 數判定。
    merge_head_present = _merge_in_progress(project_root)
    parent_counts = _collect_parent_counts(new_oids, project_root)
    merge_flags = {sha: parent_counts.get(sha, 0) > 1 for sha in new_commits}
    for sha in sorted(new_commits):
        logger.info(
            "commit %s parents=%d is_merge=%s merge_head_present=%s",
            sha[:12], parent_counts.get(sha, 0), merge_flags[sha], merge_head_present,
        )

    scan_files = _build_scan_files_batched(new_commits, project_root)
    findings: List[Finding] = []
    for commit_sha in sorted(new_commits):
        files = scan_files.get(commit_sha, [])
        if files:
            findings.extend(
                _run_all_checks(
                    files, project_root, logger,
                    is_merge_commit=merge_flags[commit_sha], branch=written_branch,
                    commit_message=_commit_message(commit_sha, project_root, logger),
                )
            )

    deny_findings = [f for f in findings if f.severity == "deny"]
    warn_findings = [f for f in findings if f.severity == "warn"]

    if deny_findings:
        logger.warning(
            "ref transaction 被阻擋：deny=%d warn=%d new_commits=%d merge_head_present=%s",
            len(deny_findings), len(warn_findings), len(new_commits), merge_head_present,
        )
        header = (
            "[git-ref-transaction-content-guard] ref 寫入被阻擋：新提交內容經"
            f"事後掃描命中 {len(deny_findings)} 項 guard 違規（此路徑不經 "
            "`git commit` 命令，commit-stage-guard-gate 的 PreToolUse 層看不到，"
            "故由本 reference-transaction 原生 hook 補上）。\n"
            "請修正後重新提交：\n"
        )
        if merge_head_present:
            # merge 情境下 git 已在本次 ref 寫入被擋前完成合併計算，寫入
            # index 並建立 MERGE_HEAD——本次 deny 只中止 ref 更新，不會撤銷
            # 這兩者，終端上除本訊息外不會有其他提示（規則 4：Hook 失敗必須
            # 可見）。branch-verify 本身已對 merge 事件豁免（見
            # lib/commit_content_guards.py 的 is_merge_commit），能走到這裡
            # 代表是其他 guard（rule8 等內容正確性檢查）攔下，需先清理殘局
            # 才能重試。
            header += (
                "\n[merge 殘局提醒] 本次 ref 寫入源自進行中的合併，index 與 "
                "MERGE_HEAD 已寫入但不會隨本次 deny 自動撤銷。請先執行 "
                "`git merge --abort` 清理後，再依上列訊息修正內容並重新合併。\n"
            )
        sys.stderr.write(_build_deny_message(deny_findings, header) + "\n")
        return EXIT_BLOCK

    if warn_findings:
        logger.info(
            "ref transaction 放行但有 WARN 發現：warn=%d new_commits=%d",
            len(warn_findings), len(new_commits),
        )
        header = f"[git-ref-transaction-content-guard] 提醒：新提交內容命中 {len(warn_findings)} 項 WARN 級發現（不阻擋）：\n"
        sys.stderr.write(_build_warn_message(warn_findings, header) + "\n")
        return EXIT_ALLOW

    logger.debug("新 commit 內容無發現，放行：new_commits=%d", len(new_commits))
    if os.environ.get(ENV_PREVALIDATE_ONLY) == "1" and not merge_head_present:
        sys.stdout.write(PREVALIDATE_CLEAN_TOKEN + "\n")
    return EXIT_ALLOW


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 — 頂層防護，見檔頭「安裝方式」段落失敗語意
        # fail-open：內部錯誤不應全域擋下所有 git 操作，但必須可見（規則 4）。
        sys.stderr.write(
            f"[git-ref-transaction-content-guard] 內部錯誤（已放行，未阻擋本次 ref 寫入）：{exc}\n"
        )
        try:
            import traceback

            _logger = setup_hook_logging("git-ref-transaction-content-guard")
            _logger.critical(
                "git-ref-transaction-content-guard 內部錯誤：%s\n%s",
                exc,
                traceback.format_exc(),
            )
        except Exception:  # noqa: BLE001 — 日誌本身失敗不應影響 fail-open 決策
            pass
        sys.exit(EXIT_ALLOW)
