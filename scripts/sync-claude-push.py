#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""
.claude 資料夾同步腳本 - 推送到獨立 repo

跨平台支援：macOS / Linux / Windows
依賴：Python 3.8+, git

推送內容（C1）:
  - .claude/ 內 **git tracked** 的檔案（以 git archive HEAD -- .claude 取得 tracked
    樹，非從磁碟 walk）。tracked 但須排除者（如 settings.local.json、.sync-state.json、
    憑證）仍經 should_exclude 過濾擋下。
  - project-templates/FLUTTER.md

不推送內容:
  - 根目錄 CLAUDE.md（專案特定配置）
  - 任何 untracked / gitignored 檔（git archive 只取 tracked 樹，從架構層
    消滅 secret-leak 風險——機密檔只要未 git add 就不可能被推上去）

commit-first 行為（M1 根因解）:
  push 前以 git status --porcelain --untracked=all -- .claude 取工作區全狀態，
  再以 manifest should_exclude 過濾 local-only / 憑證後判定。過濾後仍有變更時
  abort，要求先 commit。因 push 取的是 git tracked 樹（HEAD），未 commit 的變更
  不會被推送——若不先 commit，推上去的內容會與工作區不一致，故強制 commit-first。
  缺陷 T 修復：未進 .gitignore 的 local-only untracked 檔（如 .zhtw-mcp-skip）
  被 should_exclude 過濾，不再誤判為未提交變更而 abort。

刪除傳播（K）:
  本地 git rm 的檔案自然不在 git archive HEAD 的 tracked 樹中 → 遠端 git diff
  顯示 D(elete) → commit 帶刪除，刪除自動傳播到遠端。

發版推送（3.0.0）:
  推送版號 = 本地 .claude/VERSION，腳本不推算、不遞增、不回寫。發版流程：先更新
  .claude/CHANGELOG.md 與 .claude/VERSION 並 commit，再執行本腳本。
  - 本地版號須數值上高於遠端 VERSION，否則 exit 1
  - 遠端已有 tag v<版號> 時 exit 1
  - 遠端 VERSION、CHANGELOG.md 逐位元取自本地 .claude/，腳本不產生 CHANGELOG 條目
  - push 成功後對該 commit 打 annotated tag v<版號> 並推送；tag 失敗 exit 1
  base 錨點由 sync-base.json（入版控）的 last_synced_base_sha 承擔。

commit 訊息生成:
  - 無參數時自動分析 .claude/ 相關 commit 生成結構化摘要（只作 commit 訊息）
  - 提供參數時使用用戶指定的訊息

Windows 使用者特別注意:
  Windows NTFS 無 executable bit 概念，git 對新增 .py 檔案的 mode
  預設記為 100644（非 100755），會導致下游 pull 後 hook Permission denied。
  本腳本已內建 restore_executable_bits() safety net 防護，
  完整說明與除錯指南詳見 WINDOWS-NOTES.md。
"""

import argparse
import importlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# 排除分類與 should_exclude / compute_content_hash 由 SSOT manifest 統一提供
# （ARCH-020：消除 push/status 重複定義漂移）。manifest 位於 .claude/lib/。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# skill-sync 是零框架依賴的獨立 uv 套件，未安裝為本腳本的 import 路徑；以 sys.path
# 取用其 public API（與上一行取用 lib/ 同機制）。skill 庫漂移檢查的 repo 解析、
# 取檔、分類全在該套件內，本檔不再持有第二份（ARCH-BAL-016）。
sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "skills" / "skill-sync")
)
from lib.sync_exclude_manifest import (  # noqa: E402
    is_preserved,  # preserve 判定與 pull 共用（目錄項以前綴比對）
    should_exclude,
    should_exclude_skill,
    _is_skill_path,
    load_sync_skills_config,
    compute_content_hash as _compute_content_hash,
)
from lib.executable_bits import (  # noqa: E402
    iter_shebang_files,
    restore_shebang_exec_bits,
)
from lib.skill_version_diff import (  # noqa: E402
    SKILL_DRIFT_PREVIEW_LIMIT,
    extract_skill_versions,
    format_skill_version_diff,
    report_skill_repo_drift,
)
from lib.skill_case_guard import check_git_tree_skill_md_case  # noqa: E402
from lib.sync_cli_io import print_color, run_git  # noqa: E402
from lib.sync_base_store import (  # noqa: E402
    BASE_ACQUIRED_HEAD_FIELD,
    BASE_SHA_FIELD,
    read_sync_base_field,
    write_sync_base_field,
)
from lib.canonical_drift import describe_canonical_drift  # noqa: E402
from lib.unpushed_claude_commits import (  # noqa: E402
    count_unpushed_claude_commits,
    format_unpushed_line,
)
# commit 訊息生成群（含 PROJECT_SPECIFIC_PATTERNS、VERSION_BUMP_WEIGHTS）與框架
# smoke test 群已搬到 lib/；此處以同名匯入保留，使既有呼叫點與測試不變。
from lib.sync_commit_summary import (  # noqa: E402
    PROJECT_SPECIFIC_PATTERNS,
    VERSION_BUMP_WEIGHTS,
    _is_bare_paren_scope,
    strip_project_specific_info,
    parse_commit_type,
    parse_revert_info,
    _is_project_specific_ref,
    get_last_sync_timestamp,
    collect_claude_commits,
    _commit_touches_only_version_file,
    filter_out_version_only_commits,
    _normalize_subject_for_match,
    categorize_commits,
    suggest_version_bump,
    generate_commit_summary,
)
from lib.framework_smoke_test import (  # noqa: E402
    FRAMEWORK_CORE_PACKAGE_DIR,
    FRAMEWORK_CORE_PACKAGE_NAME,
    SMOKE_TEST_TOLERATED_MISSING,
    _is_tolerated_import_error,
    run_framework_smoke_test,
)

REPO_URL = "https://github.com/tarrragon/claude.git"

# 本機同步狀態檔（last_push_*）。base 存於入版控的 sync-base.json，單一欄位、
# pull/push 共用（H1：對 commit SHA 用 max 會選錯共同祖先），見 lib/sync_base_store.py。
SYNC_STATE_FILENAME = ".sync-state.json"

# 專案特化檔清單檔名（與 sync-claude-pull.py 對稱）。push 端讀此清單，使
# preserve-listed 的 APP 特化檔不被推上共享框架 repo（v1.48.6 誤推根因）。
PRESERVE_FILENAME = "sync-preserve.yaml"

# Push 前還原 executable bit 的判準在 lib/executable_bits.py（首行 shebang 即 +x），
# 與 sync-claude-pull.py 匯入同一函式（tarrragon/claude#21）。


_RULE8_REPORT_SCRIPT = Path(__file__).resolve().parent / "rule8-stock-report.py"
_CLAUDE_PREFIX = ".claude/"


RULE8_OVERRIDE_FLAG = "--rule8-override"


def report_rule8_hits_before_push(temp_dir: Path) -> bool:
    """報告待推送內容的規則 8 未豁免命中；回傳是否應阻擋推送。

    掃描對象是本次將改變遠端的檔案（暫存 repo 已 `git add -A` 後的新增、修改、改名），
    判定沿用 rule8-stock-report.py（即 rule8 守衛自身的函式）。全樹 overlay 推送會把
    本端存量帶進 canonical，推送前是截斷這個迴路的唯一位置。

    阻擋條件（用戶裁定）：ticket ID 軌有未豁免命中，或掃描本身失敗（fail-closed：
    無法確認內容乾淨時不推送）。專案路徑軌只提示，不列入阻擋。本函式只報告並回傳
    判定，是否放行由呼叫端依 --rule8-override 決定。
    """
    try:
        spec = importlib.util.spec_from_file_location("rule8_stock_report", _RULE8_REPORT_SCRIPT)
        report = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(report)
        guard = report.load_guard()
        if guard is None:
            raise RuntimeError("無法載入 rule8 守衛")
        diff = run_git(
            ["diff", "--cached", "--name-only", "--diff-filter=AMR", "-z"],
            cwd=str(temp_dir), check=False,
        )
        if diff.returncode != 0:
            raise RuntimeError(f"git diff 失敗：{diff.stderr.strip()}")
        rel_paths = [_CLAUDE_PREFIX + p for p in diff.stdout.split("\0") if p]
        result = report.scan(
            temp_dir, guard, rel_paths,
            read_path=lambda rel: temp_dir / rel[len(_CLAUDE_PREFIX):],
        )
    except Exception as exc:  # noqa: BLE001 — 掃描失敗即 fail-closed，原因寫 stderr
        sys.stderr.write(
            f"[rule8 推送前報告] 掃描失敗，無法確認待推送內容，視為應阻擋：{exc}\n"
        )
        return True
    path_files = getattr(result, "path_files", ())
    unreadable = _report_unreadable(result.unreadable)
    if not result.files and not path_files:
        if not unreadable:
            print_color(f"   rule8 推送前報告：待推送 {len(rel_paths)} 檔，無未豁免命中", "green")
        return unreadable
    if result.files:
        total = sum(len(fh.ids) for fh in result.files)
        print_color(
            f"[rule8 推送前報告] 待推送內容有 {len(result.files)} 檔含未豁免的專案 ticket ID，"
            f"共 {total} 個：",
            "yellow",
        )
        for fh in sorted(result.files, key=lambda f: f.rel_path):
            print(f"     - {fh.rel_path}: {', '.join(fh.ids)}")
    else:
        print_color(f"   rule8 推送前報告：待推送 {len(rel_paths)} 檔，無未豁免的專案 ticket ID", "green")
    _report_path_track(path_files)
    return bool(result.files) or unreadable


def _report_unreadable(unreadable) -> bool:
    """列出讀不到的待推送檔；有則回傳 True（應阻擋）。

    scan 遇到讀取失敗或非 UTF-8 內容時不拋例外，只把檔案放進 unreadable——這些檔
    沒有被掃過，內容無法確認，依 fail-closed 裁定與掃描失敗同等處置。不區分二進位
    與讀取失敗：守衛的掃描範圍不看副檔名，讀不到即無法確認。
    """
    if not unreadable:
        return False
    print_color(
        f"[rule8 推送前報告] 待推送內容有 {len(unreadable)} 檔無法讀取（非 UTF-8 或讀取失敗），"
        "未經掃描，視為應阻擋：",
        "yellow",
    )
    for rel in sorted(unreadable):
        print(f"     - {rel}")
    return True


def enforce_rule8_before_push(temp_dir: Path, override_reason: str | None) -> None:
    """推送前 rule8 閘門：應阻擋且未帶覆寫時 exit 1；帶覆寫時放行並印出覆寫理由。

    呼叫點在 commit 之前、`git add -A` 之後；exit 1 時遠端未有任何寫入，暫存目錄由
    main 的 finally 清理。覆寫理由由 compose_push_commit_message 寫進 commit 訊息。
    """
    if not report_rule8_hits_before_push(temp_dir):
        return
    if override_reason:
        print_color(f"[rule8 推送前檢查] 已以 {RULE8_OVERRIDE_FLAG} 放行：{override_reason}", "yellow")
        return
    print_color("[FAIL] rule8 推送前檢查未通過，拒絕推送（遠端未寫入任何內容）。", "red")
    print_color(
        "處置：移除或改寫上列 ticket ID，或依規則 8 加 rule8-exempt marker 後重新推送；"
        f"確認需照常推送時帶 {RULE8_OVERRIDE_FLAG} \"<理由>\"，理由會寫進推送的 commit 訊息。",
        "yellow",
    )
    sys.exit(1)


def _report_path_track(path_files) -> None:
    """推送前報告的專案路徑軌：與 ticket ID 軌分開列出，只提示。

    路徑軌在守衛端只提示不阻擋（判準見守衛的路徑軌升級結論），此處同口徑。
    """
    if not path_files:
        return
    total = sum(len(fh.ids) for fh in path_files)
    print_color(
        f"[rule8 推送前報告｜專案路徑軌] 待推送內容有 {len(path_files)} 檔含未豁免的專案路徑，"
        f"共 {total} 處（只提示）：",
        "yellow",
    )
    for fh in sorted(path_files, key=lambda f: f.rel_path):
        print(f"     - {fh.rel_path}: {', '.join(fh.ids)}")


def find_project_root() -> Path:
    """Find the project root by looking for .claude/ directory upward."""
    current = Path.cwd()
    while current != current.parent:
        if (current / ".claude").is_dir():
            return current
        current = current.parent
    print_color("找不到 .claude 目錄，請在專案根目錄執行此腳本", "red")
    sys.exit(1)


# 主控方宣告：專案 CLAUDE.md 須有「本 repo／本專案 是／為 (框架的)主控方」句式
# （角色判定見 .claude/skills/framework-issue/references/escalation-flow.md
# 〈角色：主控方與 consumer〉）。「不是」「非」等否定句式不匹配。
_MASTER_DECLARATION_RE = re.compile(r"本\s*(?:repo|專案)\s*(?:是|為)\s*框架(?:的)?\s*主控方")


def detect_pusher_role(project_root: Path) -> tuple[str, str]:
    """判定推送者角色，傳回 (role, 說明)；role 為 master / consumer / unknown。

    unknown（CLAUDE.md 缺檔或讀取失敗）與 consumer 一樣拒絕推送（fail-closed）。
    後續項：抽成 .claude/lib 共用函式供 error-pattern add 步驟 6b 沿用。
    """
    claude_md = project_root / "CLAUDE.md"
    try:
        text = claude_md.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return "unknown", f"無法讀取 {claude_md}（{exc}），判讀不了角色"
    if _MASTER_DECLARATION_RE.search(text):
        return "master", "CLAUDE.md 宣告本專案為框架主控方"
    return "consumer", "CLAUDE.md 未宣告本專案為框架主控方"


def require_master_role(project_root: Path) -> bool:
    """印出角色判定；非主控方印拒絕說明並傳回 False。"""
    role, reason = detect_pusher_role(project_root)
    print_color(f"推送者角色判定: {role}（{reason}）", "green" if role == "master" else "red")
    if role == "master":
        return True
    print("sync-push 只由框架主控方在發版時執行；本次拒絕推送，未建立 commit 與 tag。")
    print("consumer 回報框架問題請走 framework-issue（建 issue 或 observe 附加既有 issue）；")
    print("skill 開發上游的例外只走 skill-sync push（見 escalation-flow.md〈角色：主控方與 consumer〉）。")
    return False


def read_base_sha(claude_dir: Path) -> str | None:
    """讀取 last_synced_base_sha（與 pull 共用 lib/sync_base_store.py）。

    sync-base.json 缺值時回退舊位置 .sync-state.json；無檔案 / 無欄位 / 解析失敗皆
    回傳 None（無 base 時 fallback）。不寫檔。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        str | None: 上次同步的上游 base commit SHA，無則 None
    """
    return read_sync_base_field(claude_dir, BASE_SHA_FIELD)


def write_base_sha(claude_dir: Path, base_sha: str) -> None:
    """push 成功後將遠端 HEAD SHA 寫入 sync-base.json 的 last_synced_base_sha。

    單一 base 欄位（H1：禁雙欄位，禁對 commit SHA 用 max），與 pull 寫同一欄位。
    last_push_* 留在本機 .sync-state.json，不經此函式。

    參數:
        claude_dir: .claude 目錄路徑
        base_sha: 本次 push 後遠端 HEAD 的 commit SHA
    """
    write_sync_base_field(claude_dir, BASE_SHA_FIELD, base_sha)


def _classify_entry_form(status_code: str) -> str:
    """依 porcelain XY 狀態碼分類為 staged / unstaged / untracked 形態。

    參數:
        status_code: porcelain 輸出每行前 2 字元（X、Y 兩欄）

    傳回:
        str: "untracked"（XY 為 "??"）/ "staged"（僅 X 欄有值）/
        "unstaged"（僅 Y 欄有值）/ "staged+unstaged"（X、Y 皆有值，
        如先 add 後又修改的 "MM"）
    """
    if status_code == "??":
        return "untracked"
    x, y = status_code[0], status_code[1]
    has_staged = x not in (" ", "?")
    has_unstaged = y not in (" ", "?")
    if has_staged and has_unstaged:
        return "staged+unstaged"
    if has_staged:
        return "staged"
    return "unstaged"


def _list_blocking_entries(project_root: Path) -> list[tuple[str, str]] | None:
    """列舉 push 前被擋下的項目：(狀態形態, 相對 .claude 的路徑)。

    與 ensure_committed 共用「porcelain 取全狀態 + should_exclude 過濾」邏輯，
    差別在本函式回傳明細供呼叫端列出具體受阻檔案，而非單一 bool。

    參數:
        project_root: 專案根目錄（含 .claude/ 與 .git/）

    傳回:
        list[tuple[str, str]] | None: 過濾後仍存在的項目清單；git status
        執行失敗時回傳 None（呼叫端應保守視為不乾淨，但因無法取得明細，
        不列出具體檔案）
    """
    result = run_git(
        ["status", "--porcelain", "-z", "--untracked=all", "--", ".claude"],
        cwd=str(project_root),
        check=False,
    )
    if result.returncode != 0:
        return None
    entries: list[tuple[str, str]] = []
    # -z 格式："XY path"；X 或 Y 為 R/C 時後接一段 "origPath"（取新路徑判定，跳過舊路徑段）
    fields = result.stdout.split("\0")
    idx = 0
    while idx < len(fields):
        record = fields[idx]
        idx += 1
        if len(record) < 4:
            continue
        status_code = record[:2]
        path_field = record[3:]
        if "R" in status_code or "C" in status_code:
            idx += 1
        # path 相對 project_root（含 .claude/ 前綴）；should_exclude 契約要求相對
        # claude_dir，故 strip 前綴
        rel_str = path_field
        prefix = ".claude/"
        if rel_str.startswith(prefix):
            rel_str = rel_str[len(prefix):]
        if not rel_str:
            continue
        if should_exclude(Path(rel_str)):
            continue
        # 過濾後仍存在的變更 → 真的需要先 commit
        entries.append((_classify_entry_form(status_code), rel_str))
    return entries


def ensure_committed(project_root: Path) -> bool:
    """確認 .claude/ 已全數 commit（M1 根因解）。

    push 取的是 git tracked 樹（HEAD，見 stage_tracked_tree）；若 .claude/ 有
    本應反映在推送內容中卻尚未 commit 的變更，該變更不會進入 push（git archive
    只取 tracked 樹），使推上去的內容與工作區不一致——不是外洩風險，是內容
    缺席風險。故 push 前強制 commit-first。

    M1 根因解（缺陷 T）：改用 `git status --porcelain --untracked=all -- .claude`
    取工作區全狀態（含 untracked），再以 manifest should_exclude 過濾掉
    local-only / 憑證後判定。

    Why：舊版用 `git diff --quiet` 只看 tracked 檔的 unstaged/staged 變更，完全
    忽略 untracked。這造成兩個反向問題：
      - 缺陷 T 的對稱風險：若改用未過濾的 porcelain，未進 .gitignore 的
        local-only untracked 檔（如 .zhtw-mcp-skip）會被誤判為「未提交變更」
        而 abort——但這類檔本就不會被 push（git archive 只取 tracked 樹），
        不應阻擋 push。
      - 真正的 untracked 框架檔（如新增的 rule.md 尚未 git add）會被舊 git diff
        靜默漏過，使 push 推出與工作區不一致的內容。

    Consequence：未做此修復時，push clean-check 會在「local-only untracked 存在」
    時誤 abort（缺陷 T），且在「真正 untracked 框架檔存在」時靜默放行不一致內容。

    Action：以 porcelain 取全狀態 + should_exclude 過濾。過濾後仍有任何條目
    （tracked 的 unstaged/staged 變更、或非 local-only 的 untracked 檔）即回 False
    要求先 commit；過濾後乾淨才回 True。實際明細列舉見 _list_blocking_entries。

    參數:
        project_root: 專案根目錄（含 .claude/ 與 .git/）

    傳回:
        bool: True 表示無本應被推送卻尚未 commit 的變更，可安全 push
    """
    entries = _list_blocking_entries(project_root)
    if entries is None:
        # git status 失敗時保守視為「不乾淨」，避免推出未知狀態
        return False
    return len(entries) == 0


def stage_tracked_tree(
    project_root: Path, staging_dir: Path, ref: str = "HEAD"
) -> int:
    """以 git archive <ref> -- .claude 取本地 git tracked 樹解到 staging_dir（C1）。

    ref 預設 HEAD（行為與歷史一致）；可指定分支、tag 或 commit，使 patch 能從
    維護 worktree 或上一版發版 tag 推送，不受 main 上後繼改動影響。

    取代舊 copy_filtered 的磁碟 walk。git archive 只含 tracked 檔案，帶來兩個
    架構層保證：
      - 安全（消滅 secret-leak 風險）：untracked / gitignored 機密檔不在 tracked 樹中，
        不可能被推上公開 repo，無需 detect_secret_leak_risk interim 防護。
      - 刪除傳播（K）：git rm 的檔自然不在 archive，下游 git diff 顯示 D(elete)。

    archive 內路徑帶 `.claude/` 前綴，解壓時 strip 該層，使 staging_dir 直接對應
    .claude/ 內容（與舊 copy_filtered(claude_dir, temp_dir) 的目標結構一致）。

    注意：本函式只負責「取 tracked 樹」，should_exclude 過濾由
    copy_filtered_from_staging 在複製到遠端 temp_dir 時施加（M1：tracked 但須
    排除者如 settings.local.json / .sync-state.json / 憑證仍要擋）。

    參數:
        project_root: 專案根目錄（含 .claude/ 與 .git/）
        staging_dir: 解壓目的地（呼叫端建立的暫存目錄）
        ref: git tree-ish，預設 HEAD

    傳回:
        int: 解出的檔案數
    """
    staging_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["git", "archive", "--format=tar", ref, "--", ".claude"],
        cwd=str(project_root),
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        print_color(
            f"git archive 失敗: {result.stderr.decode('utf-8', 'replace')}", "red"
        )
        sys.exit(1)

    count = 0
    prefix = ".claude/"
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            name = member.name
            if not name.startswith(prefix):
                continue
            rel = name[len(prefix):]  # strip .claude/ 前綴
            if not rel:
                continue
            dest = staging_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is None:
                continue
            dest.write_bytes(extracted.read())
            count += 1
    return count


# extract_skill_versions / format_skill_version_diff / report_skill_repo_drift /
# SKILL_DRIFT_PREVIEW_LIMIT 已提升至 .claude/lib/skill_version_diff.py，由本檔
# 頂部 import（消除與 sync-claude-pull.py 的逐字重複）。


def load_preserve_list(claude_dir: Path) -> set[str]:
    """讀取 sync-preserve.yaml 中的本地特化檔案清單（與 sync-claude-pull.py 對稱）。

    Why：push 用 git archive HEAD 全樹 overlay，僅靠 should_exclude（manifest）
    過濾。但 APP 專案特化檔（skills/wrap-decision/references/project-integration/*
    等）不在 manifest 排除清單，會被推上共享框架 repo（v1.48.6 誤推實證）。
    pull 端已以 sync-preserve.yaml 原地保留這些檔，push 端須對稱地排除，否則
    「保留」與「推送」兩端不一致，本地特化內容反向污染框架。

    Consequence：若不讀 preserve，push 把專案特化檔推上框架，其他專案 pull 後
    收到不屬於自己的特化內容。

    Action：本函式讀清單，由 copy_filtered_from_staging / clean_stale_files /
    detect_uncleaned_deletions 在過濾階段排除。

    無 sync-preserve.yaml 時回傳空集合（合法：專案未定義 preserve）。本環境無
    PyYAML（與 pull 端 fallback 一致），採行掃描解析 "- path" 格式。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        set[str]: 需保留（不推送）的相對路徑集合（相對於 .claude/）
    """
    preserve_file = claude_dir / PRESERVE_FILENAME
    if not preserve_file.exists():
        return set()
    content = preserve_file.read_text(encoding="utf-8")
    paths: set[str] = set()
    in_preserve = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        if stripped == "preserve:":
            in_preserve = True
            continue
        if in_preserve and stripped.startswith("- "):
            path = stripped[2:].strip()
            paths.add(path)
        elif stripped and not stripped.startswith("#"):
            # 非空、非註解行關閉 preserve 區塊
            in_preserve = False
    return paths


def copy_filtered_from_staging(
    src: Path, dst: Path, preserve: set[str] | None = None,
    skills_config: dict | None = None,
) -> int:
    """從 staging（git tracked 樹）複製到遠端 temp_dir，施加 should_exclude + preserve + skills 過濾（M1）。

    git archive 取的是 tracked 全部；tracked 但屬 local-only / 憑證者（如誤被
    commit 的 settings.local.json）仍須在此被 should_exclude 擋下，避免外洩至
    公開 repo。should_exclude 契約要求相對 claude_dir 的路徑，故傳 item 相對
    src 的路徑判定。

    preserve：sync-preserve.yaml 列出的 APP 專案特化檔不推上
    共享框架，與 pull 端原地保留對稱。

    skills_config：sync-skills.yaml 設定，過濾 skills/ 目錄。
    None 時不過濾（向後相容）。

    參數:
        src: staging_dir（已 strip .claude/ 前綴，內容對應 .claude/）
        dst: 遠端 repo 本地暫存根目錄（temp_dir）
        preserve: 不推送的相對路徑集合（None 視為空集合，向後相容）
        skills_config: load_sync_skills_config 回傳值（None 不過濾）

    傳回:
        int: 實際複製的檔案數
    """
    preserve = preserve or set()
    count = 0
    for item in sorted(src.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src)  # 相對 .claude/ 的路徑
        if should_exclude(rel):
            continue
        if is_preserved(rel.as_posix(), preserve):
            continue
        if skills_config is not None:
            skill_name = _is_skill_path(rel)
            if skill_name is not None and should_exclude_skill(skill_name, skills_config, "push"):
                continue
        dest_item = dst / rel
        dest_item.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dest_item)
        count += 1
    return count


def restore_executable_bits(root: Path) -> int:
    """對 root 下首行為 shebang 的檔案加入 filesystem executable bit。

    呼叫時機：copy_filtered_from_staging 把 tracked 樹複製到 temp_dir 後、git add -A 前。
    在 POSIX 環境有效（macOS/Linux）；Windows NTFS 無 exec bit 概念，此操作無效果，
    但不會失敗或污染狀態。

    判準委派 lib/executable_bits（首行 shebang 即 +x，非 shebang 不動），與
    sync-claude-pull.py::restore_executable_bits 共用同一函式（tarrragon/claude#21）。

    跨平台治本方案見 git_update_index_chmod()（在 git add 後呼叫）。

    參數:
        root: 遠端 repo 的本地暫存根目錄（temp_dir）

    傳回:
        int: 實際變更 mode 的檔案數
    """
    return restore_shebang_exec_bits(root)


def git_update_index_chmod(root: Path) -> int:
    """對 root 下首行為 shebang 的檔案，將 git index mode 設為 100755。

    Windows NTFS 無 executable bit 概念，filesystem chmod 對 git index 無作用；
    `git update-index --chmod=+x` 直接寫入 git index，不依賴 filesystem 語意，
    跨平台一致。這是治本方案，覆蓋 restore_executable_bits 在
    Windows 上的盲點。

    對象判定與 restore_executable_bits 相同（lib/executable_bits.iter_shebang_files）。
    與 git-archive push 流程相容：archive 解出的 tracked 樹保留目錄結構，
    本函式仍以 git update-index --chmod=+x 顯式校正 index mode。

    呼叫時機：`git add -A` 之後（檔案已 tracked），`git commit` 之前。

    背景：IMP-067 v1.36.2 事件——Windows push 使 379 個新 .py 檔案 mode
    在 remote 記為 100644；需此函式顯式確保 index mode 正確。

    參數:
        root: 遠端 repo 的本地暫存根目錄（temp_dir）

    傳回:
        int: 成功設定 mode 的檔案數
    """
    count = 0
    for shebang_file in iter_shebang_files(root):
        rel = shebang_file.relative_to(root).as_posix()
        result = run_git(
            ["update-index", "--chmod=+x", rel],
            cwd=str(root),
            check=False,
        )
        if result.returncode == 0:
            count += 1
    return count




def extract_version_string(content: str) -> str:
    """從可能包含多行或註解的 VERSION 檔案內容中提取版本號。

    跳過空行和 # 開頭的註解行，取第一行有效內容並移除 v 前綴。
    移除 UTF-8 BOM（Windows 環境 VERSION 檔案可能含 BOM，
    若未 strip 會導致版號格式 parse 失敗）。
    """
    for line in content.split("\n"):
        line = line.strip().lstrip("\ufeff")
        if line and not line.startswith("#"):
            return line.lstrip("v")
    return ""


def read_local_release_version(claude_dir: Path) -> str:
    """讀本地 .claude/VERSION 作為本次發版的版號（不含 v 前綴）。

    本地 VERSION 是版號唯一來源，腳本不推算、不遞增、不回寫。
    檔案缺失或內容為空時 exit 1。
    """
    version_path = claude_dir / "VERSION"
    if not version_path.exists():
        print_color(f"[FAIL] 找不到本地版號檔: {version_path}", "red")
        sys.exit(1)
    version = extract_version_string(version_path.read_text(encoding="utf-8"))
    if not version:
        print_color(f"[FAIL] 本地版號檔內容為空: {version_path}", "red")
        sys.exit(1)
    return version


def _parse_version_tuple(version: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def is_same_version_clean(
    local_version: str, remote_version: str | None, clean_mode: bool
) -> bool:
    """本次是否為同版號清理推送：帶 --clean 且本地與遠端版號數值相等。

    同版號清理推送只用來補傳播本版已刪除、遠端殘留的檔（發版首次推送漏帶
    --clean 的補救路徑）。版號不變，故後續閘門只允許刪除，並把同名 tag 移到
    新 commit；其餘同版號推送仍由 check_release_version 拒絕。
    """
    if not clean_mode or remote_version is None:
        return False
    local = _parse_version_tuple(local_version)
    return local is not None and local == _parse_version_tuple(remote_version)


def check_release_version(
    local_version: str, remote_version: str | None, allow_equal: bool = False
) -> None:
    """本地版號須為合法 X.Y.Z 且數值上高於遠端版號，否則 exit 1。

    remote_version 為 None 表示遠端尚無 VERSION（首次推送），只驗格式。
    allow_equal=True（同版號清理推送）時版號相等也放行，低於遠端仍拒絕。
    """
    local = _parse_version_tuple(local_version)
    if local is None:
        print_color(f"[FAIL] 本地版號格式無法解析: {local_version!r}", "red")
        sys.exit(1)
    if remote_version is None:
        return
    remote = _parse_version_tuple(remote_version)
    if remote is None:
        print_color(f"[FAIL] 遠端版號格式無法解析: {remote_version!r}", "red")
        sys.exit(1)
    if allow_equal and local == remote:
        return
    if local <= remote:
        print_color(
            f"[FAIL] 本地版號 v{local_version} 不高於遠端 v{remote_version}，拒絕推送。",
            "red",
        )
        print_color(
            "請先更新 .claude/VERSION 與 .claude/CHANGELOG.md（發版流程見 "
            "docs/roadmap.md），commit 後再推送。",
            "yellow",
        )
        if local == remote:
            print_color(
                "若只要把本版已刪除的檔傳播到遠端，改帶 --clean（同版號只允許刪除）。",
                "yellow",
            )
        sys.exit(1)


def require_tag_at_remote_head(repo_dir: Path, version: str) -> str:
    """同版號清理推送的 tag 前提：遠端 tag v<version> 存在且指向遠端 main HEAD。

    回傳 tag ref 目前的物件 SHA，供移動 tag 時作為 force-with-lease 的預期值。
    tag 不存在、或已不指向 main HEAD（本版之後遠端另有推送）時 exit 1——此時把
    tag 移到新 commit 會連帶改變該版號底下的其他內容，不屬於只補刪除。

    參數:
        repo_dir: 剛 clone 的遠端 repo（HEAD 即遠端 main）
        version: 純版本號（不含 v 前綴）
    """
    tag_name = f"v{version}"
    tag_result = run_git(
        ["rev-parse", "--verify", "--quiet", f"refs/tags/{tag_name}"],
        cwd=str(repo_dir),
        check=False,
    )
    if tag_result.returncode != 0 or not tag_result.stdout.strip():
        print_color(
            f"[FAIL] 同版號清理推送需要遠端已有 tag {tag_name}，但查無此 tag，拒絕推送。",
            "red",
        )
        sys.exit(1)
    peeled = run_git(
        ["rev-parse", f"refs/tags/{tag_name}^{{commit}}"], cwd=str(repo_dir), check=False
    ).stdout.strip()
    head = run_git(["rev-parse", "HEAD"], cwd=str(repo_dir), check=False).stdout.strip()
    if not peeled or peeled != head:
        print_color(
            f"[FAIL] 遠端 tag {tag_name}（{peeled[:12] or '?'}）不指向遠端 main HEAD"
            f"（{head[:12] or '?'}），拒絕同版號清理推送。",
            "red",
        )
        sys.exit(1)
    return tag_result.stdout.strip()


def ensure_deletions_only(repo_dir: Path) -> None:
    """同版號清理推送的內容閘門：暫存區相對 HEAD 只能有刪除，否則 exit 1。

    版號不變代表發版內容不變；任何新增、修改（含 VERSION、CHANGELOG 或檔案權限）
    都屬新版內容，須提高版號後推送。須在 `git add -A` 之後、commit 之前呼叫。
    """
    result = run_git(
        ["diff", "--cached", "--name-status", "--no-renames"],
        cwd=str(repo_dir),
        check=False,
    )
    if result.returncode != 0:
        print_color(f"[FAIL] 無法讀取暫存區變更: {result.stderr.strip()}", "red")
        sys.exit(1)
    non_deletions = [
        line for line in result.stdout.splitlines() if line and not line.startswith("D")
    ]
    if not non_deletions:
        return
    print_color(
        f"[FAIL] 同版號清理推送只允許刪除，但有 {len(non_deletions)} 項新增或修改，拒絕推送：",
        "red",
    )
    for line in non_deletions[:20]:
        print(f"   {line}")
    if len(non_deletions) > 20:
        print(f"   ...（另有 {len(non_deletions) - 20} 項）")
    print_color(
        "請先更新 .claude/VERSION 與 .claude/CHANGELOG.md 發新版號，commit 後再推送。",
        "yellow",
    )
    sys.exit(1)


def list_staged_deletions(repo_dir: Path) -> list[str]:
    """回傳暫存區相對 HEAD 被刪除的路徑（排序後），供 push commit 訊息對帳用。

    須在 `git add -A` 之後、commit 之前呼叫。取暫存區而非 clean 計畫，記錄的是
    實際會進入 commit 的刪除。改名以 --no-renames 拆成刪除加新增，舊路徑計入。
    讀取失敗時回傳空清單並警告：訊息少了清單不影響推送本身，不中止。
    """
    result = run_git(
        ["diff", "--cached", "--name-only", "--no-renames", "--diff-filter=D"],
        cwd=str(repo_dir),
        check=False,
    )
    if result.returncode != 0:
        print_color(  # i18n-exempt
            f"[WARNING] 無法讀取暫存區刪除清單，commit 訊息不附刪除清單: {result.stderr.strip()}",
            "yellow",
        )
        return []
    return sorted(line for line in result.stdout.splitlines() if line)


def build_push_commit_message(
    version: str, summary: str, deleted_paths: list[str],
    rule8_override: str | None = None,
) -> str:
    """組 push commit 訊息：首行固定 `v<版號>: <摘要>`；有 rule8 覆寫或刪除時加 body。

    body 依序為 `--rule8-override: <理由>`、`--clean 刪除 N 個檔案:` 與路徑清單。

    Why：--clean 的刪除在 canonical 歷史只留檔案異動，訊息原本只取摘要首行，
    宣稱的變更與實際刪除無從對帳。body 只在有刪除時出現，未刪檔時訊息不變。
    """
    first_line = f"v{version}: {summary}"
    body_lines: list[str] = []
    if rule8_override:
        body_lines.append(f"{RULE8_OVERRIDE_FLAG}: {rule8_override}")
    if deleted_paths:
        body_lines.append(f"--clean 刪除 {len(deleted_paths)} 個檔案:")  # i18n-exempt
        body_lines.extend(f"- {path}" for path in deleted_paths)
    if not body_lines:
        return first_line
    return first_line + "\n\n" + "\n".join(body_lines)


def compose_push_commit_message(
    repo_dir: Path, version: str, summary: str, clean_mode: bool,
    rule8_override: str | None = None,
) -> str:
    """推送 commit 訊息的入口：只有 --clean 會刪檔，未帶時不讀暫存區、訊息維持單行。

    rule8_override：帶 --rule8-override 時的理由，寫進 body 供事後追查放行原因。
    """
    deleted_paths = list_staged_deletions(repo_dir) if clean_mode else []
    return build_push_commit_message(version, summary, deleted_paths, rule8_override)


def move_version_tag(repo_dir: Path, version: str, expected_tag_sha: str) -> None:
    """把遠端 tag v<version> 移到 repo_dir 目前 HEAD（同版號清理推送的 tag 處置）。

    以 force-with-lease 推送 tag：遠端 tag 已不是 expected_tag_sha（期間有人動過）
    時推送被拒。失敗一律 exit 1（main 已推送，須人工處理 tag）。
    """
    tag_name = f"v{version}"
    create_result = run_git(
        ["tag", "-fa", tag_name, "-m", f"Release {tag_name}"],
        cwd=str(repo_dir),
        check=False,
    )
    if create_result.returncode != 0:
        print_color(
            f"[FAIL] 移動 tag {tag_name} 失敗: {create_result.stderr.strip()}", "red"
        )
        sys.exit(1)
    push_result = run_git(
        [
            "push",
            f"--force-with-lease=refs/tags/{tag_name}:{expected_tag_sha}",
            "origin",
            f"refs/tags/{tag_name}",
        ],
        cwd=str(repo_dir),
        check=False,
    )
    if push_result.returncode != 0:
        print_color(
            f"[FAIL] 推送移動後的 tag {tag_name} 失敗（main 已推送成功，請人工處理 tag）: "
            f"{push_result.stderr.strip()}",
            "red",
        )
        sys.exit(1)
    print_color(f"   已把版本 tag {tag_name} 移到本次清理推送的 commit", "green")


def ensure_tag_absent_on_remote(repo_dir: Path, version: str) -> None:
    """遠端已有 tag v<version> 時 exit 1；查詢失敗也 exit 1（無法確認即不推）。"""
    tag_name = f"v{version}"
    result = run_git(
        ["ls-remote", "--tags", "origin", f"refs/tags/{tag_name}"],
        cwd=str(repo_dir),
        check=False,
    )
    if result.returncode != 0:
        print_color(
            f"[FAIL] 無法查詢遠端 tag {tag_name}: {result.stderr.strip()}", "red"
        )
        sys.exit(1)
    if result.stdout.strip():
        print_color(
            f"[FAIL] 遠端已存在 tag {tag_name}，拒絕推送。"
            "請提高 .claude/VERSION 並更新 .claude/CHANGELOG.md。",
            "red",
        )
        sys.exit(1)


def copy_release_files(repo_dir: Path, claude_dir: Path) -> None:
    """將本地 .claude/VERSION 與 CHANGELOG.md 逐位元複製到 repo_dir 根。

    腳本不產生 CHANGELOG 條目；本地檔即發版內容。缺任一檔 exit 1。
    """
    for name in ("VERSION", "CHANGELOG.md"):
        source = claude_dir / name
        if not source.exists():
            print_color(f"[FAIL] 缺少本地發版檔: {source}", "red")
            sys.exit(1)
        (repo_dir / name).write_bytes(source.read_bytes())


def create_and_push_version_tag(repo_dir: Path, version: str) -> None:
    """對 repo_dir 當前 HEAD 打 annotated tag v<version> 並 push 到 origin。

    每次發版推送對應一個 v<版號> tag，供下游 pin 特定版。tag 建立或推送
    失敗一律 exit 1（main 已推送，須人工處理 tag 後補推）。

    參數:
        repo_dir: 已 push 成功的本地 clone 路徑（含 origin remote）
        version: 純版本號（不含 v 前綴，如 "1.0.1"）
    """
    tag_name = f"v{version}"
    create_result = run_git(
        ["tag", "-a", tag_name, "-m", f"Release {tag_name}"],
        cwd=str(repo_dir),
        check=False,
    )
    if create_result.returncode != 0:
        print_color(
            f"[FAIL] 建立 tag {tag_name} 失敗: {create_result.stderr.strip()}", "red"
        )
        sys.exit(1)

    push_result = run_git(
        ["push", "origin", tag_name], cwd=str(repo_dir), check=False
    )
    if push_result.returncode != 0:
        print_color(
            f"[FAIL] 推送 tag {tag_name} 失敗（main 已推送成功，請補推 tag）: "
            f"{push_result.stderr.strip()}",
            "red",
        )
        sys.exit(1)
    print_color(f"   已打並推送版本 tag {tag_name}", "green")


def _should_check_no_change(
    user_message: str | None, force_mode: bool, clean_mode: bool
) -> bool:
    """判斷本次 push 是否應執行 no-change early-exit 檢查。

    三個旗標任一成立即跳過檢查：user 明確提供 commit message（既有）、--force
    （既有）、或 --clean（本次新增）。--clean 的意圖是把本地已刪除的檔案傳播到
    遠端；這類刪除早於本次呼叫就已反映在本地 tracked 樹與其 content hash 中，
    --clean 要處理的是「遠端尚未同步該次刪除」，不是「本地有新變更」。換言之
    hash 未變、無新 commit 正是 --clean 的正常前提，early-exit 的 hash 判準與
    --clean 語意正交，繼續攔下會使孤兒提醒建議的命令本身被另一守衛擋下
    （ARCH-BAL-013 第三例）。

    Consequence（不修）：使用者依孤兒提醒執行 `sync-push --clean` 會撞上
    early-exit，須自行推導追加 --force 才能完成刪除傳播，孤兒在此之前持續殘留，
    可能被下次 full overlay sync 複製回下游專案。

    參數:
        user_message: 使用者提供的 commit 訊息（None 表示未提供）
        force_mode: 是否帶 --force
        clean_mode: 是否帶 --clean

    傳回:
        bool: True 表示應執行 early-exit 檢查；False 表示跳過（直接進入推送流程）
    """
    return not user_message and not force_mode and not clean_mode


def check_no_change_early_exit(
    claude_dir: Path,
    project_root: Path,
) -> tuple[bool, str]:
    """偵測 .claude/ 自上次推送後是否無實質變更，回傳是否應 early-exit。

    雙重訊號設計：
      - hash 訊號：當前 .claude/ 內容指紋與 .sync-state.json `last_push_hash` 相符
      - commit 訊號：自 `last_push_time` 之後無新的 .claude/ commit

    兩個訊號同時為「無變更」才回傳 should_exit=True（保守設計）。

    邊界處理：
      - .sync-state.json 不存在 → 首次推送 → (False, ...)
      - JSON 解析失敗 / 欄位缺失 → 視為狀態未知，正常流程 → (False, ...)

    回傳值：(should_exit, reason)
      - should_exit=True 時 reason 為 abort 訊息
      - should_exit=False 時 reason 為「為何不 abort」說明（含診斷資訊）
    """
    state_path = claude_dir / ".sync-state.json"
    if not state_path.exists():
        return False, "首次推送（.sync-state.json 不存在）"

    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return False, f".sync-state.json 解析失敗（{exc}），走正常流程"

    last_hash = state.get("last_push_hash")
    last_time = state.get("last_push_time")
    if not last_hash or not last_time:
        return False, ".sync-state.json 缺欄位，走正常流程"

    current_hash = _compute_content_hash(claude_dir)
    hash_unchanged = current_hash == last_hash

    new_commits = collect_claude_commits(str(project_root), last_time)
    no_new_commits = len(new_commits) == 0

    # tarrragon/claude#66：新 commit 存在時，進一步過濾掉僅回寫 VERSION 的記帳
    # commit——這類 commit 不代表實質變更，卻會讓上面的 no_new_commits 訊號誤判
    # 為「有新變更」，截斷不了 VERSION 回寫的自反饋迴路。filter 傳回 None 表示
    # 無法判定（例如非 git repo），此時 fail-safe 維持既有訊號不變。
    if not no_new_commits:
        substantive_commits = filter_out_version_only_commits(str(project_root), last_time)
        if substantive_commits is not None and len(substantive_commits) == 0:
            no_new_commits = True

    if hash_unchanged and no_new_commits:
        return True, (
            f"無實質變更可推送（hash={current_hash} 與上次推送相同，"  # i18n-exempt
            f"自 {last_time} 以來無新 .claude/ commit，或僅有 VERSION 回寫記帳 commit）"  # i18n-exempt
        )

    diag = (
        f"hash {'相同' if hash_unchanged else '不同'}"  # i18n-exempt
        f"（current={current_hash} last={last_hash}）；"  # i18n-exempt
        f"自上次推送有 {len(new_commits)} 個新 commit"  # i18n-exempt
    )
    return False, diag


# 任意深度豁免的目錄名：VCS 內部目錄出現在路徑任一層都不該被清理。
_CLEAN_EXCLUDE_DIRS = {".git"}

# 僅目標 repo 根目錄豁免的 metadata 檔名。
#
# 這些是 canonical repo 自身的 metadata：LICENSE 與 .gitignore 在本地 .claude/
# 並不存在，全靠本豁免避免 clean 把它們當成「本地已刪除」而傳播刪除。
#
# 比對必須錨定根目錄（len(rel.parts) == 1）。改用檔名比對會豁免樹中每一個同名檔，
# 而框架幾乎每個目錄都放 README.md 作入口說明，clean 因此結構性地無法完整刪除
# 任何目錄——每次都留下一個孤兒 README（IMP-BAL-004）。巢狀同名檔屬框架內容，
# 需要保留者走 sync-preserve.yaml 的 preserve 機制，不由本集合涵蓋。
_CLEAN_EXCLUDE_ROOT_FILES = {"CHANGELOG.md", "VERSION", "README.md", "LICENSE", ".gitignore"}


def _should_skip_clean_file(  # i18n-exempt
    rel: Path,
    preserve: set[str],
    lineage_claimed: set[str],
    skills_config: dict | None,
    include_local_only: bool = False,
) -> bool:
    """clean_stale_files / detect_uncleaned_deletions shared filter.

    include_local_only=True：should_exclude 命中（LOCAL_ONLY / 憑證）的路徑不再
    一律跳過，交由呼叫端以「推送方 tracked 樹是否有此檔」判定；其餘保護不變。
    """
    if any(part in _CLEAN_EXCLUDE_DIRS for part in rel.parts):
        return True
    if len(rel.parts) == 1 and rel.name in _CLEAN_EXCLUDE_ROOT_FILES:
        return True
    if not include_local_only and should_exclude(rel):
        return True
    if is_preserved(rel.as_posix(), preserve):
        return True
    if rel.as_posix() in lineage_claimed:
        return True
    if skills_config is not None:
        skill_name = _is_skill_path(rel)
        if skill_name is not None and should_exclude_skill(skill_name, skills_config, "push"):
            return True
    return False


# 孤兒偵測三格分類：canonical 有、推送方 tracked 樹無的路徑，可能是真的
# 刪除過（真孤兒）、從未擁有過（他方貢獻）、或本地有但未被 git 追蹤
# （如被 .gitignore 排除）三種成因之一，三者在 tracked 樹比對視角下同形。
_ORPHAN_TRUE = "true_orphan"
_ORPHAN_OTHER_CONTRIBUTION = "other_contribution"
_ORPHAN_UNTRACKED_LOCAL = "untracked_local"


def _is_ancestor_of(project_root: Path, commit: str, descendant: str) -> bool | None:
    """commit 是否為 descendant 的祖先；descendant 不可解析時回 None（無法判定）。"""
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, descendant],
        cwd=str(project_root),
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    return None


def _has_local_deletion_history(
    project_root: Path,
    repo_rel_posix: str,
    acquired_head: str | None = None,
) -> bool:
    """查詢 project_root 的 git 歷史是否曾追蹤並刪除過 repo_rel_posix 路徑。

    Why：孤兒偵測比對「canonical 樹 vs 推送方 tracked 樹」，兩者不同不足以判定
    推送方是否真的刪除過該檔——也可能是推送方從未擁有過（他方貢獻），兩者在
    tracked 樹視角下完全同形。用 `--diff-filter=D` 查本地歷史是否曾有過該
    路徑的刪除紀錄，是唯一能區分兩者的判定依據。

    Consequence（不查）：他方貢獻的檔案與真孤兒同形，`--clean` 會誤刪其他
    consumer 的貢獻（實測案例：另一 consumer 先前推上的 uv.lock，本專案
    之後帶 `--clean` 推送時誤判為孤兒並清除）。

    Action：零輸出僅代表「本專案 git 歷史無此路徑的刪除記錄」，語意限定於
    本專案（相當於「不是我刪的」），不可推論為「此檔從未被任何人刪除」——
    呼叫端組成提醒文字時須遵守此邊界，不可宣稱成因超出此範圍。

    判定範圍：只看 HEAD 歷史上該路徑最近一次的新增或刪除，最近一次是刪除才
    算「刪過」。不用 `--all`：廢棄分支、stash、遠端追蹤 ref 上的刪除不代表
    推送方目前的決定；刪除後又加回的路徑也不算（canonical #63：pull 帶入的
    舊刪除紀錄會讓復原的檔在下次 --clean 時再被刪）。未加 `--no-renames`：
    改名記為 R 不計入，維持偏向保留。

    參數:
        project_root: 專案根目錄（含 .git/）
        repo_rel_posix: 相對 project_root 的路徑（含 .claude/ 前綴）
        acquired_head: pull 取得 base 當下的本地 HEAD SHA。刪除 commit 是它的祖先
            （取得 base 之前，pull 後未 commit 時仍是 HEAD 最近一次）不算刪過。
            None 或不可解析時維持只看最近一次 A／D 的行為。

    傳回:
        bool: True 表示 HEAD 歷史上該路徑最近一次的變動是刪除
    """
    result = subprocess.run(
        [
            "git", "log", "-1", "--format=%H", "--name-status",
            "--diff-filter=AD", "HEAD", "--", repo_rel_posix,
        ],
        cwd=str(project_root),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        # HEAD 不存在（空 repo）等情況：查不到即視為未刪過，偏向保留
        return False
    lines = [ln for ln in result.stdout.splitlines() if ln.strip()]
    if len(lines) < 2 or not lines[1].startswith("D"):
        return False
    # 取得 base 之前的 D 只在「pull 把檔帶回工作樹」時才是被 pull 蓋過的舊紀錄
    # （canonical #63）；檔仍不在工作樹，代表這次刪除仍然有效（本地先刪、之後才 pull）。
    if (
        acquired_head
        and (project_root / repo_rel_posix).exists()
        and _is_ancestor_of(project_root, lines[0], acquired_head)
    ):
        return False
    return True


def classify_orphan_candidate(
    rel: Path,
    claude_dir: Path | None,
    project_root: Path | None,
) -> str:
    """三格分類 canonical 有而推送方 tracked 樹無的路徑。

    判別順序（正確性考量，非效能考量）：先查磁碟存在性，再查 git 歷史。
    前兩格（true_orphan / other_contribution）都以 tracked 樹為視角比對；
    磁碟存在性檢查是唯一跳出 tracked 樹視角的判定，必須先排除「視角本身
    有盲區」（本地磁碟存在但因 .gitignore 等原因未被追蹤）的情況，才輪到
    在 tracked 樹視角內分真孤兒與他方貢獻。

    Consequence（順序反過來）：未追蹤的本地檔會直接落入歷史查詢，因從未
    被 git 追蹤過而回零命中，被歸類為 other_contribution——動作恰好正確
    （不清），但理由錯誤，且遺漏提示使用者本地與 canonical 因 .gitignore
    分歧的核心資訊（實測案例：`.claude/scripts/uv.lock` 因
    `.gitignore` 內 `.claude/**/*.lock` 這條 pattern 被忽略，本地存在卻
    未被追蹤）。

    claude_dir 或 project_root 為 None 時（呼叫端未在真實 git 專案內取得
    這些路徑）降級為舊行為，一律回傳 true_orphan，保留既有呼叫端在無法
    查詢磁碟/歷史時的既有行為。

    參數:
        rel: 相對 .claude/ 的路徑
        claude_dir: 本地 .claude 目錄路徑（磁碟存在性檢查用），None 則跳過此檢查
        project_root: 專案根目錄（git 歷史查詢用），None 則跳過此檢查並回退舊行為

    傳回:
        str: "untracked_local"（磁碟上存在但未被 git 追蹤，不可清，需提示
        .gitignore 分歧）/ "true_orphan"（本專案 git 歷史曾刪除過，可
        `--clean`）/ "other_contribution"（磁碟無此檔且本專案歷史無刪除
        紀錄，可能為他方貢獻，不可清）
    """
    if claude_dir is not None and (claude_dir / rel).exists():
        return _ORPHAN_UNTRACKED_LOCAL
    if project_root is None:
        return _ORPHAN_TRUE
    repo_rel_posix = (Path(".claude") / rel).as_posix()
    acquired_head = (
        read_sync_base_field(claude_dir, BASE_ACQUIRED_HEAD_FIELD)
        if claude_dir is not None
        else None
    )
    if _has_local_deletion_history(project_root, repo_rel_posix, acquired_head):
        return _ORPHAN_TRUE
    return _ORPHAN_OTHER_CONTRIBUTION


def _list_base_files(temp_dir: Path, base_sha: str) -> set[str]:
    """列出 base SHA 時的所有檔案路徑（用於三方比對）。

    base_sha 不可達時回傳空集合（降級為無三方比對的舊行為）。

    注意：本函式的空集合同時代表「base 確實無檔案」與
    「base 不可達」兩種語意。呼叫端若需要區分這兩種情況（例如判斷是否安全
    執行 --clean），不應依賴本函式的回傳值推論，改用 `_is_base_sha_reachable`
    獨立判定可達性。本函式契約維持不變（既有多個呼叫端依賴空集合語意）。
    """
    result = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "-z", base_sha],
        cwd=temp_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return set()
    return {p for p in result.stdout.split("\0") if p}


def _is_base_sha_reachable(temp_dir: Path, base_sha: str | None) -> bool:
    """獨立判定 base_sha 在 temp_dir（遠端 clone）內是否可達。

    不依賴 `_list_base_files` 的空集合語意（該函式的空集合同時代表「base
    確實無檔案」與「base 不可達」，兩種語意在此處必須區分——見
    `clean_stale_files` 的三方保護 `if base_files and rel_posix not in
    base_files`，base_files 為空時保護整條失效）。用 `git cat-file -e` 直接
    檢查物件是否存在且為有效 commit，不受空集合歧義影響。

    Args:
        temp_dir: 遠端 repo 的本地 clone 暫存根目錄
        base_sha: 待檢查的 commit SHA，None 或空字串視為不可達

    Returns:
        bool: True 表示 base_sha 存在且為有效 commit
    """
    if not base_sha:
        return False
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{base_sha}^{{commit}}"],
        cwd=temp_dir,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def _estimate_clean_deletion_scale(temp_dir: Path, reference_dir: Path) -> tuple[int, int]:
    """粗估 --clean 若在無 base 保護下執行的刪除規模。

    回傳 (canonical_count, local_count)：分別為 temp_dir（遠端 canonical
    全樹，此時已被本地檔案 overlay）與 reference_dir（本地 tracked 樹
    staging）的檔案數。兩者差值即量級提示——未精算 `_should_skip_clean_file`
    的排除項（.git / CHANGELOG / preserve / lineage 等），故為「預估」而非
    `clean_stale_files` 實際刪除數的精確預測，足以讓使用者判斷風險量級。

    Args:
        temp_dir: 遠端 repo 的本地 clone 暫存根目錄（已 overlay 本地檔）
        reference_dir: 本地 git tracked 樹 staging 目錄

    Returns:
        tuple[int, int]: (canonical 檔案數, 本地檔案數)
    """
    canonical_count = sum(1 for p in temp_dir.rglob("*") if p.is_file())
    local_count = sum(1 for p in reference_dir.rglob("*") if p.is_file())
    return canonical_count, local_count


def _clean_requires_abort(clean_mode: bool, base_sha: str | None, temp_dir: Path) -> bool:
    """純判斷：本次 push 是否應因「無 base 保護卻要求 --clean」而中止。

    純函式（不含 print/sys.exit 副作用），供測試直接驗證判斷邏輯本身，
    與 `_abort_clean_without_base_protection` 的實際中止動作分離。

    Args:
        clean_mode: 本次 push 是否帶 --clean
        base_sha: `read_base_sha` 讀到的 base commit SHA（可能為 None）
        temp_dir: 遠端 repo 的本地 clone 暫存根目錄（供可達性檢查）

    Returns:
        bool: True 表示應中止（未帶 --clean 時恆為 False，不影響既有流程）
    """
    if not clean_mode:
        return False
    return not _is_base_sha_reachable(temp_dir, base_sha)


def _abort_clean_without_base_protection(
    temp_dir: Path, staging_dir: Path, base_sha: str | None
) -> None:
    """無可達 base 卻帶 --clean 時中止 push。

    三方比對（見 `clean_stale_files` docstring）是區分「其他 consumer 在
    base 後新增」與「本地已 git rm」的唯一依據。base 不可達時
    `_list_base_files` 回空集合，`if base_files and ...` 整條保護失效，
    所有「canonical 有而本地無」的檔案一律視為待刪除——這與檔案是否被
    其他專案新增或本地刻意保留無關，純粹因為保護機制本身失效
    （一次實測：blog 無 sync-state 時會刪除 1991 個 canonical 檔案）。

    Args:
        temp_dir: 遠端 repo 的本地 clone 暫存根目錄
        staging_dir: 本地 git tracked 樹 staging 目錄
        base_sha: `read_base_sha` 讀到的 base commit SHA（可能為 None，僅用於訊息顯示）
    """
    canonical_count, local_count = _estimate_clean_deletion_scale(temp_dir, staging_dir)
    estimated_deletions = max(canonical_count - local_count, 0)

    print_color("[中止] --clean 需要三方比對，但 base SHA 不可達，繼續執行不安全", "red")  # i18n-exempt
    if base_sha:
        print_color(f"   base SHA: {base_sha[:12]}（在遠端 clone 內找不到對應 commit）", "red")  # i18n-exempt
    else:
        print_color("   本專案無 .sync-state.json（尚未建立任何 base 記錄）", "red")  # i18n-exempt
    print(f"   canonical 檔案數: {canonical_count}")
    print(f"   本地檔案數: {local_count}")
    print(f"   預估刪除規模: {estimated_deletions} 個檔案（canonical 有、本地無，未精算排除項）")
    print()
    print("   為何不安全：三方比對用 base 時的檔案清單區分「其他 consumer 在 base")
    print("   後新增」與「本地已 git rm」；base 不可達時此區分機制失效，所有")
    print("   canonical 有而本地無的檔案會被無差別視為應刪除，與檔案實際來源無關。")
    print()
    print("   下一步：先執行一次帶 --no-clean 的 push 建立 base（寫入")
    print("   .sync-state.json 的 last_synced_base_sha），確認後再重跑 --clean。")

    sys.exit(1)


# clean 計畫的條目種類：前兩種會刪，後三種保留。
_CLEAN_DELETE_LOCAL_ONLY = "delete_local_only"
_CLEAN_DELETE_STALE = "delete_stale"
_CLEAN_KEEP_UNTRACKED_LOCAL = "keep_untracked_local"
_CLEAN_KEEP_OTHER_CONTRIBUTION = "keep_other_contribution"
_CLEAN_KEEP_OTHER_CONSUMER = "keep_other_consumer"
_CLEAN_DELETE_KINDS = (_CLEAN_DELETE_LOCAL_ONLY, _CLEAN_DELETE_STALE)

_CLEAN_ENTRY_LABELS = {
    _CLEAN_DELETE_LOCAL_ONLY: "刪除遠端已追蹤的 local-only 檔案",
    _CLEAN_DELETE_STALE: "刪除過時檔案",
    _CLEAN_KEEP_UNTRACKED_LOCAL: "[保留] 本地磁碟存在但未被追蹤，可能與 .gitignore 分歧",
    _CLEAN_KEEP_OTHER_CONTRIBUTION: "[保留] 本專案 git 歷史無刪除記錄，可能為他方貢獻",
    _CLEAN_KEEP_OTHER_CONSUMER: "[保留] 其他 consumer 新增",
}


@dataclass
class CleanPlan:
    """--clean 的判定結果：entries 依路徑排序，每項為 (相對路徑, 種類)。"""

    entries: list[tuple[str, str]] = field(default_factory=list)

    @property
    def deletions(self) -> list[tuple[str, str]]:
        return [e for e in self.entries if e[1] in _CLEAN_DELETE_KINDS]

    def count(self, kind: str) -> int:
        return sum(1 for _, k in self.entries if k == kind)


def plan_clean_deletions(
    temp_dir: Path,
    reference_dir: Path,
    preserve: set[str],
    lineage_claimed: set[str],
    skills_config: dict | None,
    base_files: set[str],
    claude_dir: Path | None = None,
    project_root: Path | None = None,
) -> CleanPlan:
    """純判定 --clean 會刪哪些檔、保留哪些候選，不動任何檔案。

    clean_stale_files 執行本函式的計畫，dry-run 列印本函式的計畫。兩者共用同一份
    判定，dry-run 列出的清單就是正式推送會刪的清單；各自實作時，預覽與實際刪除
    會隨其中一方修改而分歧，預覽便失去作用。判定規則見 clean_stale_files
    docstring；base_files 為空時不做三方比對。
    """
    plan = CleanPlan()
    for file_path in sorted(temp_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(temp_dir)
        if _should_skip_clean_file(
            rel, preserve, lineage_claimed, skills_config, include_local_only=True
        ):
            continue
        if (reference_dir / rel).exists():
            continue
        plan.entries.append((rel.as_posix(), _classify_clean_candidate(
            rel, base_files, claude_dir, project_root
        )))
    return plan


def _classify_clean_candidate(
    rel: Path,
    base_files: set[str],
    claude_dir: Path | None,
    project_root: Path | None,
) -> str:
    """canonical 有、推送方 tracked 樹無的單一路徑，判定為哪一種 clean 條目。"""
    if should_exclude(rel):
        # 遠端已追蹤、推送方不追蹤的 local-only 名稱：直接傳播刪除
        # （磁碟上的未追蹤副本不構成保留理由，也無需三方比對）
        return _CLEAN_DELETE_LOCAL_ONLY
    classification = classify_orphan_candidate(rel, claude_dir, project_root)
    if classification == _ORPHAN_UNTRACKED_LOCAL:
        return _CLEAN_KEEP_UNTRACKED_LOCAL
    if classification == _ORPHAN_OTHER_CONTRIBUTION:
        return _CLEAN_KEEP_OTHER_CONTRIBUTION
    if base_files and rel.as_posix() not in base_files:
        return _CLEAN_KEEP_OTHER_CONSUMER
    return _CLEAN_DELETE_STALE


def _print_clean_plan_entries(plan: CleanPlan) -> None:
    for rel_posix, kind in plan.entries:
        print(f"   {_CLEAN_ENTRY_LABELS[kind]}: {rel_posix}")


def _print_clean_plan_summary(plan: CleanPlan) -> None:
    other_consumer = plan.count(_CLEAN_KEEP_OTHER_CONSUMER) + plan.count(
        _CLEAN_KEEP_OTHER_CONTRIBUTION
    )
    untracked_local = plan.count(_CLEAN_KEEP_UNTRACKED_LOCAL)
    if other_consumer:
        print(f"   [三方比對] 保留 {other_consumer} 個其他 consumer 新增的檔案")
    if untracked_local:
        print(
            f"   [未追蹤] 保留 {untracked_local} 個本地磁碟存在但未被追蹤"
            "的檔案（請檢查 .gitignore 是否與 canonical 分歧）"
        )


def clean_stale_files(
    temp_dir: Path,
    reference_dir: Path,
    preserve: set[str] | None = None,
    lineage_claimed: set[str] | None = None,
    skills_config: dict | None = None,
    base_sha: str | None = None,
    claude_dir: Path | None = None,
    project_root: Path | None = None,
) -> int:
    """刪除 clone 目錄中存在但 reference_dir（git tracked 樹 staging）沒有的過時檔案。

    C1 後 reference_dir 改為 git archive 解出的 tracked 樹（staging），而非本地磁碟
    .claude/，使刪除傳播（K）對齊 git tracked 狀態：git rm 的檔不在 staging → 從
    遠端刪除。

    三方比對：若提供 base_sha，會比對 base 時的檔案清單。
    「base 無 + staging 無 + upstream 有」= 其他 consumer 在 base 後新增，不刪除。
    「base 有 + staging 無 + upstream 有」= 本地 git rm，應刪除。
    base_sha 不可達時降級為舊行為（不做三方比對）。

    三格分類（claude_dir / project_root 提供時啟用）：對「canonical 有、staging
    無」的候選，先用 classify_orphan_candidate 分辨磁碟上未追蹤（不清）與
    tracked 樹歷史上真的刪除過（可清）/ 從未擁有過（不清，可能為他方貢獻）；
    只有 true_orphan 才繼續套用下方的三方比對判斷。claude_dir / project_root
    皆為 None 時退化為 true_orphan（維持既有無此二參數呼叫端的行為）。

    排除 .git 目錄、CHANGELOG.md、VERSION 等遠端獨有檔案；另對 should_exclude
    命中的檔（local-only / 憑證）不刪除（這類檔本就不該被本腳本管理，可能是其他
    專案推送內容）。

    preserve：sync-preserve.yaml 列出的專案特化檔不刪除。

    skills_config：被 skills_config 排除的 skill 不視為 stale。

    回傳已刪除的檔案數量。
    """
    preserve = preserve or set()
    lineage_claimed = lineage_claimed or set()

    base_files: set[str] = set()
    if base_sha:
        base_files = _list_base_files(temp_dir, base_sha)
        if base_files:
            print(f"   三方比對已啟用（base: {base_sha[:12]}，{len(base_files)} 個檔案）")
        else:
            print(f"   [WARNING] base SHA {base_sha[:12]} 不可達，降級為無三方比對")

    plan = plan_clean_deletions(
        temp_dir, reference_dir, preserve, lineage_claimed, skills_config,
        base_files=base_files, claude_dir=claude_dir, project_root=project_root,
    )
    _print_clean_plan_entries(plan)

    deleted_count = 0
    for rel_posix, _kind in plan.deletions:
        (temp_dir / rel_posix).unlink()
        deleted_count += 1

    for dir_path in sorted(
        temp_dir.rglob("*"),
        key=lambda p: len(p.parts),
        reverse=True,
    ):
        if not dir_path.is_dir():
            continue
        if any(part in _CLEAN_EXCLUDE_DIRS for part in dir_path.relative_to(temp_dir).parts):
            continue
        try:
            if not any(dir_path.iterdir()):
                dir_path.rmdir()
                deleted_count += 1
        except OSError:
            pass

    _print_clean_plan_summary(plan)
    return deleted_count


def detect_uncleaned_deletions(
    temp_dir: Path,
    reference_dir: Path,
    preserve: set[str] | None = None,
    lineage_claimed: set[str] | None = None,
    skills_config: dict | None = None,
    claude_dir: Path | None = None,
    project_root: Path | None = None,
    base_sha: str | None = None,
) -> list[str]:
    """回傳本次若帶 --clean 會從遠端刪除的檔（相對路徑，已排序）。

    這些檔在本地已 git rm（不在 staging tracked 樹），但因本次 push 未帶 --clean，
    clean_stale_files 不會執行，遠端會殘留為孤兒。回傳清單供 main 在結尾輸出
    soft 警告（不阻擋、不改 --clean 預設，R2）。

    判定直接取 plan_clean_deletions 的刪除清單，與 clean_stale_files 同一份判定，
    參數相同時「警告的檔」就是「--clean 會刪的檔」。各自實作會在其中一方修改後
    分歧：曾發生警告略過遠端已追蹤的 local-only 名稱、--clean 卻會刪除它們，
    提醒因此低報。三格分類、local-only 名稱與三方比對（base_sha）的規則見
    clean_stale_files docstring。

    Why：刪除跨專案傳播仰賴 --clean opt-in（預設關，刻意安全設計避免誤刪）。本地
    git rm tracked .claude/ 檔後若 push 未帶 --clean，遠端殘留孤兒，full overlay
    sync 會把孤兒複製回下游。
    Consequence：孤兒長期累積（一次實測遠端殘留 755 孤兒），下游反覆收到應已
    刪除的檔。
    Action：本函式偵測此情境，main 結尾以 stdout soft 警告提示可考慮帶 --clean
    重推以傳播刪除；不阻擋本次 push（避免誤刪風險）。

    參數:
        temp_dir: 遠端 repo 的本地 clone 暫存根目錄
        reference_dir: git archive 解出的本地 tracked 樹（staging）
        claude_dir: 本地 .claude 目錄路徑（三格分類的磁碟存在性檢查用）
        project_root: 專案根目錄（三格分類的 git 歷史查詢用）
        base_sha: 上次同步的 base SHA（三方比對用），None 或不可達時不做三方比對

    傳回:
        list[str]: --clean 會刪除的相對路徑（已排序），無則空 list
    """
    base_files = _list_base_files(temp_dir, base_sha) if base_sha else set()
    plan = plan_clean_deletions(
        temp_dir, reference_dir, preserve or set(), lineage_claimed or set(),
        skills_config, base_files=base_files,
        claude_dir=claude_dir, project_root=project_root,
    )
    return [rel_posix for rel_posix, _kind in plan.deletions]


def _dry_run_report_pc_collision(claude_dir: Path, upstream_clone: Path) -> None:
    """dry-run 階段列印 PC 撞號對帳計畫，不寫任何檔（規則 3 驗證入口）。

    流程：
      1. snapshot 上游 PC 純態 → plan_upstream_mess_reconciliation 列既存 mess。
      2. 掃本地 error-patterns，對每個 bare PC 檔跑 plan_push_pc_action，分類列出
         排除（artifact）/ 賦 canonical / 原樣推送，模擬實際 push 處置。

    純讀取：只讀檔不寫檔，可安全反覆執行驗證辨識正確性。
    """
    upstream_index = build_upstream_pc_index(upstream_clone)
    reconciliation = plan_upstream_mess_reconciliation(upstream_index)
    print_color("--- PC 撞號對帳預覽（規則 3，dry-run）---", "yellow")
    if reconciliation:
        print_color(f"   上游既存 mess（同 slug 重複號）：{len(reconciliation)} 項")
        for item in reconciliation:
            print_color(
                f"     [重複] slug={item['slug']}"
                f" canonical=PC-{item['canonical_num']}"
                f" / 誤推鏡像=PC-{item['duplicate_num']}（高號該移除）"
            )
    else:
        print_color("   上游無既存 PC mess", "green")

    ep_root = claude_dir / "error-patterns"
    excluded = renumbered = untouched = 0
    reserved: set[int] = set()
    if ep_root.is_dir():
        for path in sorted(ep_root.rglob("PC-*.md")):
            repo_rel = path.relative_to(claude_dir).as_posix()
            if parse_pc_filename(repo_rel) is None:
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            plan = plan_push_pc_action(repo_rel, content, upstream_index, reserved)
            if plan["action"] == "exclude_lineage_artifact":
                excluded += 1
                print_color(
                    f"     [排除] {repo_rel}"
                    f"（lineage 上游 PC-{plan['upstream_num']}"
                    f" / 本地 PC-{plan['local_num']}，不外推）"
                )
            elif plan["action"] == "assign_canonical":
                renumbered += 1
                print_color(
                    f"     [賦號] PC-{plan['old_num']} -> PC-{plan['new_num']}"
                    f"（slug={plan['slug']}）"
                )
            else:
                untouched += 1
    print_color(
        f"   本地 PC 處置模擬：排除 {excluded} / 賦 canonical {renumbered}"
        f" / 原樣推送 {untouched}",
        "green",
    )

    # 孤兒辨識預覽（PC-APP-002）：列出「上游有、本地 PC 重編後已無同名檔」
    # 的上游 PC 檔，並標明哪些受 lineage 認領保護（不清）、哪些為真孤兒（讓位後的
    # native intruder，可清）。純讀取，供 step-4 驗證辨識正確性。
    lineage_claimed = compute_lineage_claimed_upstream_files(claude_dir)
    local_pc_rel: set[str] = set()
    if ep_root.is_dir():
        for path in ep_root.rglob("PC-*.md"):
            rel = path.relative_to(claude_dir).as_posix()
            if parse_pc_filename(rel) is not None:
                local_pc_rel.add(rel)
    up_ep = upstream_clone / "error-patterns"
    protected = true_orphans = 0
    if up_ep.is_dir():
        print_color("   上游 PC 孤兒辨識（本地重編後上游殘留）：")
        for path in sorted(up_ep.rglob("PC-*.md")):
            rel = path.relative_to(upstream_clone).as_posix()
            if parse_pc_filename(rel) is None or rel in local_pc_rel:
                continue
            if rel in lineage_claimed:
                protected += 1
                print_color(f"     [保留] {rel}（lineage 認領的框架 canonical）", "green")
            else:
                true_orphans += 1
                print_color(f"     [真孤兒] {rel}（無人認領，--clean 可清）", "yellow")
        print_color(
            f"   孤兒辨識：受 lineage 保護 {protected} / 真孤兒可清 {true_orphans}",
            "green",
        )
    print_color("--- PC 撞號對帳預覽結束 ---", "yellow")


def _dry_run_report_clean_plan(
    project_root: Path, upstream_clone: Path, ref: str
) -> CleanPlan | None:
    """dry-run 列出 --clean 會刪的遠端檔與保留的候選，不刪任何檔。

    判定與正式推送的 --clean 共用 plan_clean_deletions，輸入也取同樣來源：推送
    ref 的 tracked 樹、目前 checkout 的 preserve／lineage／base SHA。base 不可達
    時正式推送的 --clean 會中止，此處照實回報並回傳 None。
    """
    checkout_claude = project_root / ".claude"
    print_color("--- --clean 刪除預覽（dry-run，不刪任何檔）---", "yellow")
    base_sha = read_base_sha(checkout_claude)
    if not _is_base_sha_reachable(upstream_clone, base_sha):
        print_color(
            "   base SHA 不可達：帶 --clean 推送會中止（需先做一次帶 --no-clean 的"
            "推送建立 base）",
            "yellow",
        )
        print_color("--- --clean 刪除預覽結束 ---", "yellow")
        return None
    staging = Path(tempfile.mkdtemp(prefix="claude-dry-run-staging-"))
    try:
        stage_tracked_tree(project_root, staging, ref)
        plan = plan_clean_deletions(
            upstream_clone,
            staging,
            load_preserve_list(checkout_claude),
            compute_lineage_claimed_upstream_files(checkout_claude),
            load_sync_skills_config(checkout_claude),
            base_files=_list_base_files(upstream_clone, base_sha),
            claude_dir=checkout_claude,
            project_root=project_root,
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _print_clean_plan_entries(plan)
    _print_clean_plan_summary(plan)
    deletions = len(plan.deletions)
    if deletions:
        print_color(
            f"   遠端有 {deletions} 個本地已刪除的檔：首次推送即帶 --clean 才會一併刪除。"
            "正式推送須明示 --clean 或 --no-clean，兩者都沒帶時推送前以 1 結束",
            "yellow",
        )
    else:
        print_color("   遠端無待刪除的檔，不需 --clean 或 --no-clean", "green")
    print_color("--- --clean 刪除預覽結束 ---", "yellow")
    return plan


def _dry_run_report_rule8(project_root: Path, upstream_clone: Path, ref: str) -> None:
    """dry-run 輸出推送前 rule8 報告，與正式推送呼叫同一個 report_rule8_hits_before_push。

    報告掃的是暫存 repo 在 `git add -A` 後的變更，故依正式推送的順序在 upstream_clone
    上準備同樣的內容：overlay → PC 撞號處置 → 執行權限 → 發版檔 → `git add -A`。
    不含 --clean 刪除（報告只看新增、修改、改名）。upstream_clone 會被改寫，
    呼叫端須在其他預覽之後呼叫，用完即丟，不 commit、不 push。
    """
    checkout_claude = project_root / ".claude"
    upstream_pc_index = build_upstream_pc_index(upstream_clone)
    staging = Path(tempfile.mkdtemp(prefix="claude-dry-run-rule8-"))
    try:
        stage_tracked_tree(project_root, staging, ref)
        copy_filtered_from_staging(
            staging, upstream_clone,
            load_preserve_list(checkout_claude), load_sync_skills_config(checkout_claude),
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    apply_push_pc_collision(upstream_clone, upstream_pc_index, dry_run=False)
    restore_executable_bits(upstream_clone)
    # 缺發版檔時正式推送會在 copy_release_files exit 1；預覽不因此中止，略過即可
    if all((checkout_claude / name).exists() for name in ("VERSION", "CHANGELOG.md")):
        copy_release_files(upstream_clone, checkout_claude)
    run_git(["add", "-A"], cwd=str(upstream_clone), check=False)
    git_update_index_chmod(upstream_clone)
    print_color("--- 推送前 rule8 報告（dry-run）---", "yellow")
    if report_rule8_hits_before_push(upstream_clone):
        print_color(
            f"[dry-run] 正式推送會被擋：rule8 推送前檢查未通過（未帶 {RULE8_OVERRIDE_FLAG} 時 exit 1）",
            "red",
        )
    print_color("--- 推送前 rule8 報告結束 ---", "yellow")


def _stage_ref_claude_dir(project_root: Path, ref: str) -> Path:
    """把 ref 的 .claude/ 樹解到新建暫存目錄並回傳；呼叫端負責 rmtree。"""
    resolve_ref_or_exit(project_root, ref)
    staged = Path(tempfile.mkdtemp())
    stage_tracked_tree(project_root, staged, ref)
    return staged


def _report_canonical_drift(project_root: Path, clone_dir: Path) -> None:
    """印出 base 與 canonical HEAD 的比對結果（落後或 base 不在歷史中時警告）。

    只印不阻擋，dry-run 與正式推送共用。base 一律讀工作區的 sync-base.json，
    不取 --ref 的樹：base 記錄的是本地上次同步到 canonical 的位置，與推送哪個
    ref 無關。判斷邏輯見 .claude/lib/canonical_drift.py。
    """
    base_sha = read_base_sha(project_root / ".claude")
    for line in describe_canonical_drift(clone_dir, base_sha):
        print_color(line, "yellow")


def run_dry_run(ref: str = "HEAD") -> None:
    """Dry-run 模式：預覽推送內容，不 push、不修改 VERSION/CHANGELOG。

    輸出四段：PC 撞號對帳預覽、--clean 刪除預覽、推送前 rule8 報告、自上次推送
    以來的 commit 摘要。clone 遠端取 last-sync timestamp 與上游樹；clone 為完整
    歷史，--clean 預覽的三方比對需要 base SHA 可達。clone 失敗時略過前三段，
    摘要 fallback 至全歷史。
    """
    print_color(
        "[DRY-RUN] 預覽 PC 撞號、--clean 刪除範圍、rule8 報告與 commit 摘要，不執行 push",
        "yellow",
    )
    project_root = find_project_root()
    if not require_master_role(project_root):
        print_color("[DRY-RUN] 正式推送會被擋（非主控方）", "red")
        return
    claude_dir = project_root / ".claude"
    last_sync: str | None = None
    temp_dir = Path(tempfile.mkdtemp())
    ref_tree: Path | None = None
    if ref != "HEAD":
        ref_tree = _stage_ref_claude_dir(project_root, ref)
        claude_dir = ref_tree
        print_color(f"   預覽內容取自 ref={ref}", "yellow")
    # 預覽對應的 commit：正式推送帶 --expect-head <此值>，把查證與推送綁定
    preview_head = run_git(["rev-parse", f"{ref}^{{commit}}"], cwd=str(project_root), check=False)
    if preview_head.returncode == 0:
        print_color(
            f"   預覽 commit：{preview_head.stdout.strip()}"
            f"（正式推送可帶 --expect-head {preview_head.stdout.strip()[:12]}）",
            "green",
        )
    try:
        clone_result = run_git(["clone", REPO_URL, str(temp_dir)], check=False)
        if clone_result.returncode == 0:
            last_sync = get_last_sync_timestamp(str(temp_dir))
            print_color(f"   上次推送時間: {last_sync}", "green")
            _report_canonical_drift(project_root, temp_dir)
            # PC 撞號對帳預覽（規則 3）：snapshot 上游 PC 純態 →
            # 列既存 mess 修正計畫；再對本地 PC 檔模擬 push 處置（不寫任何檔）。
            _dry_run_report_pc_collision(claude_dir, temp_dir)
            _dry_run_report_clean_plan(project_root, temp_dir, ref)
            # 會改寫暫存 clone，須排在前兩段唯讀預覽之後
            _dry_run_report_rule8(project_root, temp_dir, ref)
        else:
            print_color("   clone 失敗，使用全歷史", "yellow")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
        if ref_tree is not None:
            shutil.rmtree(ref_tree, ignore_errors=True)

    subjects = collect_claude_commits(str(project_root), last_sync)
    print_color(f"   找到 {len(subjects)} 個相關 commit", "green")
    # 位置維度：本地有多少 .claude/ commit 還沒推到 canonical（不阻擋，只在
    # dry-run 這個決策點列出；判準見 .claude/lib/unpushed_claude_commits.py）
    print_color(
        f"   {format_unpushed_line(count_unpushed_claude_commits(project_root))}", "yellow"
    )
    if not subjects:
        print_color("   無 commit 可分析", "yellow")
        return
    categories = categorize_commits(subjects)
    bump_suggestion = suggest_version_bump(categories)
    commit_message = generate_commit_summary(categories, bump_suggestion)
    print_color("--- 自動生成的 commit 摘要 ---")
    print(commit_message)
    print_color("--- 摘要結束 ---")
    print_color(f"本次推送版號取自本地 .claude/VERSION: v{read_local_release_version(find_project_root() / '.claude')}", "green")




# ============================================================================
# PC 編號撞號對稱（push 端，鏡像 sync-claude-pull.py 行 1329+ 的撞號邏輯）
#
# 背景：sync-pull 已有「PC 撞號偵測 + 自動重編號」
# （_next_available_pc_number），把上游 PC 撞本地時重編並注入 lineage 註記。
# sync-push 卻無對稱邏輯——full-overlay 推全部，把本地原生 PC（bare 號）+ pull
# 重編 artifact（含 lineage 的 181/182）一併推上 canonical 上游，製造撞號 + 重複
# mess（GitHub API 實證：上游 PC-177×2 / 178×2 / 181 / 182 共 6 檔）。
#
# 本模組補三規則，方向與 PC-APP-002「於 sync-push 時由框架賦予 canonical 編號」一致：
#   1. 辨識 pull 重編 artifact（含 lineage 標記）不外推——canonical 版已在上游。
#   2. 本地原生 bare PC 若號已被上游不同 slug 佔用 → 賦 next-available canonical
#      號、回寫本地 + 注入 lineage 標記（與 pull 重編對稱）。
#   3. 首跑對帳：辨識並修正當前上游既存 mess。
#
# 設計刻意只認 flat 凍結核心格式（PC-NNN），不拓寬至前綴格式（PC-V1-/PC-APP-/
# PC-TUNL-）——前綴格式各專案在自己命名空間累加，天生不參與 flat 整數撞號。
# 與 pull 端 _PC_FILENAME_RE 決策一致。
# ============================================================================

# 與 pull 端 _PC_FILENAME_RE 對稱：只匹配 bare PC-<NNN>-<slug>.md（前綴格式回 None）
_PUSH_PC_FILENAME_RE = re.compile(r"^PC-(\d+)-(.+)\.md$")
# 解析本地 lineage 註記（與 pull 的 _build_provenance_note 寫入字面對稱）：
# 「...編號為 PC-<上游號>...重新編號為 PC-<本地號>」。同時抓上游號與本地號。
_PUSH_LINEAGE_RE = re.compile(
    r"編號溯源.*?編號為\s*PC-(\d+).*?重新編號為\s*PC-(\d+)",
    re.DOTALL,
)


def parse_pc_filename(repo_rel: str) -> tuple[int, str] | None:
    """解析 error-patterns 下 bare PC 檔的 (編號, slug)；與 pull 端對稱。

    僅匹配 error-patterns/ 範圍內、檔名形如 PC-<NNN>-<slug>.md 者。
    前綴格式（PC-V1-/PC-APP-/PC-TUNL-）與非 PC 檔（README、IMP/TEST/ARCH）回 None
    ——刻意排除於 flat 撞號子系統（前綴空間各專案獨立累加，零協調防碰撞）。
    """
    parts = repo_rel.split("/")
    if len(parts) < 2 or parts[0] != "error-patterns":
        return None
    m = _PUSH_PC_FILENAME_RE.match(parts[-1])
    if not m:
        return None
    return int(m.group(1)), m.group(2)


def parse_local_lineage(content: str) -> tuple[int, int] | None:
    """從本地 PC 檔內容解析 lineage 標記，回 (上游號, 本地號)；無標記回 None。

    lineage 標記由 sync-pull 撞號重編時注入（_build_provenance_note）。其存在
    即代表此檔是「pull 端撞號產物」——canonical 版本已在上游以「上游號」存在，
    本地版只是重編號的鏡像，push 時不應外推（規則 1）。
    """
    m = _PUSH_LINEAGE_RE.search(content)
    if m is None:
        return None
    return int(m.group(1)), int(m.group(2))


def compute_lineage_claimed_upstream_files(claude_dir: Path) -> set[str]:
    """掃描本地 error-patterns，回傳「被本地 lineage 重編號檔以溯源註解認領」的
    上游 repo 相對路徑集合（form: error-patterns/.../PC-<上游號>-<slug>.md）。

    Why（PC-APP-002）：detect_uncleaned_deletions / clean_stale_files
    以純檔名比對判孤兒（上游有、本地 tracked 樹無 → 孤兒）。但本地把上游 canonical
    PC-<N> 重編為 PC-<M>（注入 lineage 註解，保留 slug）後，上游的 PC-<N>-<slug>
    在本地已無同名檔，會被誤列孤兒——若帶 --clean 會刪掉上游 canonical（PC-APP-002
    近失）。本函式重建「本地 lineage 檔認領了哪些上游 (號, slug)」，供孤兒偵測排除，
    使框架 canonical 受保護。

    Consequence（不做）：renumber native intruder 讓位後，--clean 無法區分
    「上游 canonical（被 lineage 認領，應保留）」與「上游 native intruder（無人認領，
    應清）」，兩者同列孤兒——保守起見只能整批不清（intruder 永留），或誤刪 canonical。

    Action：對每個本地 bare PC 檔，若含 lineage 註解（上游號, 本地號）且檔名 slug 與
    本地號一致，則認領上游 `error-patterns/<同子目錄>/PC-<上游號>-<slug>.md`。回傳這些
    上游路徑集合。native intruder（如 PC-184-malformed，lineage None）不認領任何上游檔，
    故上游殘留的 PC-177-malformed 仍為真孤兒可清——這正是讓位後欲達成的辨識。

    純讀取：只讀本地檔，不碰網路 / 上游。
    """
    claimed: set[str] = set()
    ep_root = claude_dir / "error-patterns"
    if not ep_root.is_dir():
        return claimed
    for path in sorted(ep_root.rglob("PC-*.md")):
        repo_rel = path.relative_to(claude_dir).as_posix()
        parsed = parse_pc_filename(repo_rel)
        if parsed is None:
            continue
        _local_num, slug = parsed
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        lineage = parse_local_lineage(content)
        if lineage is None:
            continue
        upstream_num, _ln = lineage
        prefix = repo_rel.rsplit("/", 1)[0]
        claimed.add(f"{prefix}/PC-{upstream_num}-{slug}.md")
    return claimed


def build_upstream_pc_index(upstream_root: Path) -> dict:
    """掃描 clone 下來的上游 error-patterns/ 建立 PC 佔用索引。

    上游現況可能本身有 mess（同號多 slug），故 numbers 對每個號收 slug 集合，
    不假設一號一 slug（與 pull 的 numbers: dict[int,str] 差異——pull 假設本地
    乾淨，push 端面對的上游可能已被先前誤推弄髒，須容納 mess 才能正確對帳）。

    必須在 copy_filtered_from_staging 把本地檔覆蓋上去之前呼叫，否則拿到的是
    覆蓋後的混合樹而非上游純態。

    回傳:
        {
          "numbers": {編號: set(slug, ...)},        # 上游已佔用號 → slug 集合
          "by_slug": {(編號, slug): repo_rel},       # 反查 repo 相對路徑
        }
    """
    numbers: dict[int, set[str]] = defaultdict(set)
    by_slug: dict[tuple[int, str], str] = {}
    ep_root = upstream_root / "error-patterns"
    if not ep_root.is_dir():
        return {"numbers": {}, "by_slug": by_slug}
    for path in ep_root.rglob("PC-*.md"):
        m = _PUSH_PC_FILENAME_RE.match(path.name)
        if not m:
            continue
        num = int(m.group(1))
        slug = m.group(2)
        numbers[num].add(slug)
        rel = path.relative_to(upstream_root).as_posix()
        by_slug[(num, slug)] = rel
    return {"numbers": dict(numbers), "by_slug": by_slug}


def _next_available_canonical_number(
    upstream_numbers: dict, start: int, reserved: set[int] | None = None
) -> int:
    """從 start 起找第一個上游未佔用、且未被本輪 reserved 的 PC 號。

    鏡像 pull 的 _next_available_pc_number，並加上 reserved 集合避免同輪多檔
    撞同一新號。候選取 max(已佔用號 ∪ reserved)+1 與 start+1 的較大者，再往上
    找同時不在 upstream_numbers 與 reserved 的空號。
    upstream_numbers 為 {號: set(slug)}（push 端容納 mess 的形態）。
    """
    reserved = reserved or set()
    occupied = set(upstream_numbers) | reserved
    candidate = max(occupied, default=start - 1) + 1
    candidate = max(candidate, start + 1)
    while candidate in occupied:
        candidate += 1
    return candidate


def _build_push_lineage_note(upstream_num: int, local_num: int) -> str:
    """產生 lineage 註記行（與 pull 的 _build_provenance_note 字面對稱）。

    push 端賦 canonical 號後回寫本地時注入，使本地保留「我重編過」的記憶，
    下次 push 即被規則 1 辨識為 artifact 不再外推（與 pull dedup 對稱）。
    """
    return (
        f"> **編號溯源**：本 pattern 在上游框架 repo（tarrragon/claude.git）"
        f"編號為 PC-{upstream_num}。因本專案 PC-{upstream_num} 已被既有 pattern 佔用，"
        f"於本專案重新編號為 PC-{local_num}。下次 sync-pull 仍會帶回上游 "
        f"PC-{upstream_num}，屆時應辨識為同一 pattern 並去重。\n"
    )


def _inject_lineage_into_local(content: str, upstream_num: int, local_num: int) -> str:
    """把 lineage 註記插入本地 PC 檔內容首行（若尚無 lineage）。

    push 端賦 canonical 號的 local_num 即上游配給的新號；upstream_num 在此語境
    指「本地原檔名的舊號」（被上游佔用而需讓位者）。回寫後本地檔名改為 local_num，
    內文記「曾以 upstream_num 存在、現重編 local_num」，與 pull 重編記憶對稱。
    """
    if _PUSH_LINEAGE_RE.search(content):
        return content
    note = _build_push_lineage_note(upstream_num, local_num)
    return note + "\n" + content


def plan_push_pc_action(
    repo_rel: str,
    local_content: str,
    upstream_index: dict,
    reserved: set[int] | None = None,
) -> dict:
    """對單一本地 PC 檔決定 push 處置（規則 1 + 規則 2）。

    reserved（選填）：本輪已賦給其他撞號檔的新 canonical 號集合。多個本地原生
    撞號同輪賦號時必須傳入，否則每個都算到同一 next-available 號（全部撞 PC-184）。
    本函式賦號後會把新號加入 reserved（就地 mutate），供下一檔避開。

    回傳 dict（action 枚舉）：
      - {"action": "none"}                    非 PC / 無撞號，原樣推送
      - {"action": "exclude_lineage_artifact",
         "upstream_num": int, "local_num": int}
            含 lineage（pull 重編產物）→ 不外推（canonical 版已在上游）
      - {"action": "assign_canonical",
         "old_num": int, "slug": str,
         "new_num": int, "old_repo_rel": str,
         "new_repo_rel": str, "new_content": str}
            本地原生 bare 號被上游不同 slug 佔用 → 賦 next-available canonical 號

    純函式：不碰檔案系統，便於單元測試。實際 IO（改檔名、回寫本地、排除複製）
    由 apply_push_pc_collision orchestrator 依本計畫執行。
    """
    parsed = parse_pc_filename(repo_rel)
    if parsed is None:
        return {"action": "none"}
    num, slug = parsed

    # 規則 1：含 lineage = pull 重編 artifact，canonical 版已在上游 → 不外推
    lineage = parse_local_lineage(local_content)
    if lineage is not None:
        upstream_num, local_num = lineage
        return {
            "action": "exclude_lineage_artifact",
            "upstream_num": upstream_num,
            "local_num": local_num,
        }

    # 規則 2：本地原生 bare 號。檢查上游此號的佔用狀況。
    upstream_numbers: dict = upstream_index.get("numbers", {})
    occupant_slugs = upstream_numbers.get(num, set())
    # 上游無此號 → 本地此 pattern 是該號的 canonical，正常推送。
    if not occupant_slugs:
        return {"action": "none"}
    # 本地 slug 已在上游此號的佔用集合中 → 同一 pattern 已在上游 canonical
    # （含「同號合法多 pattern」設計態：上游 PC-010 兩 slug 與本地兩 slug 一致）。
    # 不視為撞號，原樣推送交三方合併（Never break userspace——不動既有合法配號）。
    if slug in occupant_slugs:
        return {"action": "none"}
    # 上游此號只被「別的 slug」佔、本地此 slug 不在其中 → 真撞號，本地讓位賦新號。
    new_num = _next_available_canonical_number(upstream_numbers, num, reserved)
    if reserved is not None:
        reserved.add(new_num)
    prefix = repo_rel.rsplit("/", 1)[0]
    new_repo_rel = f"{prefix}/PC-{new_num}-{slug}.md"
    new_content = _inject_lineage_into_local(local_content, num, new_num)
    return {
        "action": "assign_canonical",
        "old_num": num,
        "slug": slug,
        "new_num": new_num,
        "old_repo_rel": repo_rel,
        "new_repo_rel": new_repo_rel,
        "new_content": new_content,
    }


def plan_upstream_mess_reconciliation(upstream_index: dict) -> list[dict]:
    """首跑對帳：辨識上游既存 mess 並產出修正計畫（規則 3）。

    mess 的可操作定義（精準，不誤報合法態）：**同一 slug 在上游同時以兩個以上不同
    PC 號存在**——這只可能來自「sync-push 把本地 pull 重編 artifact（如 PC-181=
    上游 PC-177 的重編鏡像）誤推上游」，使同一 pattern 在上游既有 canonical 低號、
    又多一份高號鏡像。高號份應移除（canonical 是低號）。

    刻意**不**把「同一號被多個不同 slug 佔用」列為 mess：上游本就允許同號合法承載
    多個不同 pattern（如 PC-010 同時有 task-tracking-in-memory 與 pm-skipped-...，
    兩者皆 canonical、設計如此）。把它列為 mess 會對合法配號誤報（PC-010/019/020/
    030/105 即此類），故排除。本地原生撞號（本地 slug 不在上游此號）的讓位由 push
    規則 2 per-file 處理，不需在對帳階段重複列舉。

    已知限制（native-already-pushed 模糊性）：若先前不對稱 push 已把本地原生 PC
    （如 PC-177-malformed）推上一個本由框架 canonical 佔用的號，上游此號變成
    「foreign canonical + native intruder」兩 slug。單看上游無法判別哪個是 native
    intruder（需與本地全索引對照才能斷定），故本函式不自動讓位這類已誤推的 native。
    可操作的去重訊號（同 slug 重複號，如 181/182）仍被精準辨識並由規則 1 排除
    本地 artifact + overlay/unlink 移除上游重複份；剩餘 foreign+native 並存的兩
    slug 待人工或後續 ticket 以本地索引對照解（避免誤刪框架 canonical）。

    回傳修正項目 list，每項：
      {"kind": "duplicate_renumbered_slug", "slug": str,
       "canonical_num": int, "duplicate_num": int,
       "canonical_repo_rel": str, "duplicate_repo_rel": str}

    純函式：只讀 upstream_index，不碰網路 / 檔案。輸出供 dry-run 列印與審查。
    """
    plan: list[dict] = []
    by_slug: dict = upstream_index.get("by_slug", {})

    # 偵測同 slug 重複（canonical 低號 + 誤推高號鏡像）——唯一可操作的 mess 訊號
    slug_to_nums: dict[str, list[int]] = defaultdict(list)
    for (num, slug) in by_slug:
        slug_to_nums[slug].append(num)
    for slug, nums in slug_to_nums.items():
        if len(nums) < 2:
            continue
        nums_sorted = sorted(nums)
        canonical_num = nums_sorted[0]
        for dup_num in nums_sorted[1:]:
            plan.append({
                "kind": "duplicate_renumbered_slug",
                "slug": slug,
                "canonical_num": canonical_num,
                "duplicate_num": dup_num,
                "canonical_repo_rel": by_slug[(canonical_num, slug)],
                "duplicate_repo_rel": by_slug[(dup_num, slug)],
            })
    return plan


def apply_push_pc_collision(
    remote_dir: Path,
    upstream_index: dict,
    dry_run: bool = False,
) -> dict:
    """orchestrator：依 plan_push_pc_action 對 remote_dir 內已複製的本地 PC 檔
    施加撞號對稱（規則 1 + 2）。

    時機：copy_filtered_from_staging 之後、git add 之前。此時 remote_dir 含
    上游 clone + 已覆蓋的本地檔；upstream_index 須為 copy 之前快照的上游純態。

    動作（僅作用於 remote_dir，即將推上游的樹）：
      - exclude_lineage_artifact：從 remote_dir 移除該檔（不外推 artifact）
      - assign_canonical：把舊號檔改名為新 canonical 號 + 寫入新內容（含 lineage）

    本地 working tree 的回寫（讓本地檔保留 lineage 記憶）不在此處——由 main 在
    push 成功後依本函式回傳的 renumbered 計畫另行套用至 claude_dir，避免 dry-run
    或 push 失敗時污染本地源（規則 1.5：世界副作用 at-least-once，記憶寫入須晚於
    確認推送成功）。

    回傳統計 dict：{"excluded": [...], "renumbered": [...], "untouched": int}。
    每個 renumbered 項含完整 plan，供 main 套回 working tree。

    注意：本函式只動 error-patterns 下 bare PC 檔；其餘檔案完全不碰
    （Never break userspace——既有 push 行為對非 PC 檔零變更）。
    """
    excluded: list[dict] = []
    renumbered: list[dict] = []
    untouched = 0
    reserved: set[int] = set()  # 本輪已賦的新號，避免多檔撞同一 next-available

    ep_root = remote_dir / "error-patterns"
    if not ep_root.is_dir():
        return {"excluded": excluded, "renumbered": renumbered, "untouched": 0}

    # 收集 remote_dir 內所有 bare PC 檔（這些是「本地剛覆蓋上去的」候選）
    for path in sorted(ep_root.rglob("PC-*.md")):
        repo_rel = path.relative_to(remote_dir).as_posix()
        if parse_pc_filename(repo_rel) is None:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            untouched += 1
            continue
        plan = plan_push_pc_action(repo_rel, content, upstream_index, reserved)
        action = plan["action"]
        if action == "none":
            untouched += 1
            continue
        if action == "exclude_lineage_artifact":
            # artifact 不外推：從 remote 樹移除（canonical 已在上游）
            if not dry_run:
                path.unlink(missing_ok=True)
            excluded.append({
                "repo_rel": repo_rel,
                "upstream_num": plan["upstream_num"],
                "local_num": plan["local_num"],
            })
            continue
        if action == "assign_canonical":
            new_path = remote_dir / plan["new_repo_rel"]
            if not dry_run:
                # remote：移除舊號檔、寫入新 canonical 號檔（含 lineage）
                path.unlink(missing_ok=True)
                new_path.parent.mkdir(parents=True, exist_ok=True)
                new_path.write_text(plan["new_content"], encoding="utf-8")
            # 完整 plan 帶回，供 push 成功後套回本地 working tree
            renumbered.append(dict(plan))
    return {
        "excluded": excluded,
        "renumbered": renumbered,
        "untouched": untouched,
    }


def writeback_local_canonical_assignments(
    claude_dir: Path, renumbered: list[dict]
) -> int:
    """push 成功後把賦 canonical 號的結果套回本地 working tree。

    對每個 assign_canonical 項：刪本地舊號檔、寫新號檔（含 lineage 註記），使
    本地源保留「已重編」記憶——下次 push 即被規則 1（exclude_lineage_artifact）
    辨識為 artifact 不再外推，達成自癒收斂。

    僅在 push 成功後呼叫（規則 1.5：記憶寫入 at-most-once，須晚於確認世界副作用）。
    回傳實際回寫的檔案數。
    """
    written = 0
    for plan in renumbered:
        old_local = claude_dir / plan["old_repo_rel"]
        new_local = claude_dir / plan["new_repo_rel"]
        if old_local.exists():
            old_local.unlink()
        new_local.parent.mkdir(parents=True, exist_ok=True)
        new_local.write_text(plan["new_content"], encoding="utf-8")
        written += 1
    return written


def resolve_ref_or_exit(project_root: Path, ref: str) -> None:
    """確認 ref 可解析為 tree，否則在任何 clone / push 前中止。"""
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{tree}}"],
        cwd=str(project_root),
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        print_color(f"--ref 無法解析為 git tree-ish: {ref}", "red")
        sys.exit(1)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """以 argparse 解析命令列參數（PC-V1-001 防護）。

    Why：舊版手動 `sys.argv[1]` 把任何位置參數當 commit 訊息，導致 --help /
    未知旗標被誤認為 commit message 而觸發真實不可逆推送（v1.48.6 誤推實證）。
    argparse 對 --help 自動 exit 0、對未知旗標 exit 2，兩者都在解析階段中止，
    不進入 clone / push 流程。

    Consequence：缺此防護時，使用者敲 `sync-push --help` 期望看用法，實際推出
    一次以「--help」為 commit 訊息的不可逆框架更新。

    Action：main 改呼叫本函式取結構化參數；--help / 未知旗標經 argparse 攔截。

    參數:
        argv: 不含程式名的參數列（通常為 sys.argv[1:]）

    傳回:
        argparse.Namespace: 含 message / clean / force / dry_run 欄位

    例外:
        SystemExit: --help（code 0）或未知旗標 / 參數錯誤（code 2）時由
            argparse 拋出，呼叫端不應吞掉，使其終止於解析階段不觸發推送。
    """
    parser = argparse.ArgumentParser(
        prog="sync-push",
        description=".claude 資料夾推送到獨立框架 repo（git archive HEAD overlay）",
    )
    parser.add_argument(
        "message",
        nargs="?",
        default=None,
        help="commit 訊息（省略時自動分析 .claude/ commit 生成摘要）",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help=(
            "清理遠端過時檔案（傳播本地刪除）。本地版號等於遠端時，只允許僅含刪除的"
            "推送，完成後把同名 tag 移到新 commit"
        ),
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help=(
            "明示本次不傳播本地刪除。偵測到真孤兒（本地已刪、遠端殘留）時，"
            "必須帶 --clean 或 --no-clean 其中之一，否則推送前以 1 結束"
        ),
    )
    parser.add_argument(
        "--expect-head",
        default=None,
        metavar="SHA",
        help=(
            "推送前確認要推送的 commit（HEAD，或 --ref 指定的 ref）等於 SHA；"
            "不一致時以 1 結束並列出差異 commit。用於把查證時的 HEAD 與實際推送綁定"
        ),
    )
    parser.add_argument(
        "--force", action="store_true", help="跳過 no-change early-exit 檢查"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="預覽 PC 撞號、--clean 會刪除的遠端檔、推送前 rule8 報告與 commit 摘要，不 push",
    )
    parser.add_argument(
        "--ref",
        default="HEAD",
        metavar="REF",
        help=(
            "推送內容取自該 git ref（分支 / tag / commit）的 .claude/ 樹，"
            "預設 HEAD。用於 patch：main 已含後繼改動時，傳上一版發版 tag "
            "（例 --ref v3.1.0，通常在維護 worktree 內執行）。"
            "指定 ref 時略過「工作區已 commit」檢查（推送內容不取自工作區）；"
            "版本、base SHA 等仍以目前 checkout 為準，請在對應 worktree 執行。"
            "--dry-run 預覽與 skill 殘留檢查同取該 ref 的樹（殘留檢查的引用存在性"
            "仍以目前 checkout 判定）；commit 摘要與版號仍以目前 checkout 為準"
        ),
    )
    parser.add_argument(
        RULE8_OVERRIDE_FLAG,
        dest="rule8_override",
        default=None,
        metavar="理由",
        help=(
            "推送前 rule8 檢查未通過（待推送內容含未豁免的專案 ticket ID，或掃描失敗）時"
            "仍照常推送；理由必填，寫進推送 commit 訊息的 body。例行推送不帶"
        ),
    )
    args = parser.parse_args(argv)
    if args.clean and args.no_clean:
        parser.error("--clean 與 --no-clean 不可同時使用")
    if args.rule8_override is not None and not args.rule8_override.strip():
        parser.error(f"{RULE8_OVERRIDE_FLAG} 的理由不可為空")
    return args


def check_expect_head(project_root: Path, ref: str, expected: str | None) -> None:
    """--expect-head 給定時，確認 ref 解析出的 commit 等於 expected，否則以 1 結束。

    Why：dry-run 查證到推送之間，他方可能已合入新 commit，推送會把未查證的
    內容一併推出。帶 --expect-head 時以 commit 比對把兩者綁定。
    expected 接受縮寫 SHA；無法解析也以 1 結束（無法確認即不推）。
    """
    if expected is None:
        return

    def _resolve(rev: str) -> str | None:
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
            cwd=str(project_root), capture_output=True, text=True, check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else None

    actual = _resolve(ref)
    wanted = _resolve(expected)
    if wanted is None or actual is None:
        print_color(
            f"--expect-head 無法解析：expected={expected}，ref={ref}；無法確認推送內容，中止",
            "red",
        )
        sys.exit(1)
    if actual == wanted:
        print_color(f"   --expect-head 一致：{actual[:9]}", "green")
        return
    print_color(
        f"--expect-head 不一致：預期 {wanted[:9]}，實際要推送 {actual[:9]}（ref={ref}）。"
        "推送中止，請重新 dry-run 查證後再推送。",
        "red",
    )
    for direction, rng in (("預期之後新增", f"{wanted}..{actual}"), ("預期中有、實際沒有", f"{actual}..{wanted}")):
        log = subprocess.run(
            ["git", "log", "--oneline", rng],
            cwd=str(project_root), capture_output=True, text=True, check=False,
        )
        if log.stdout.strip():
            print_color(f"   {direction}：", "red")
            for line in log.stdout.strip().splitlines():
                print_color(f"     {line}", "red")
    sys.exit(1)


def require_orphan_decision(
    orphans: list[str], clean_mode: bool, no_clean: bool, clean_would_abort: bool
) -> None:
    """有真孤兒且未明示 --clean／--no-clean 時，推送前以 1 結束。

    Why：未帶 --clean 的推送會讓本地已刪的檔留在遠端，下游 pull 再把它拉回。
    原本只在推送完成後提醒，下游可能已先拉到殘留；改為推送前要求推送者明示。
    只對真孤兒生效（他方貢獻與未追蹤檔不在清單內），誤擋面窄。
    """
    if not orphans or clean_mode or no_clean:
        return
    preview = orphans[:10]
    print_color(
        f"偵測到 {len(orphans)} 個真孤兒（本地已刪除、遠端仍有的 tracked .claude/ 檔），"
        "推送前必須明示處置：",
        "red",
    )
    for rel in preview:
        print_color(f"   - {rel}", "red")
    if len(orphans) > len(preview):
        print_color(f"   ...（另有 {len(orphans) - len(preview)} 個）", "red")
    if clean_would_abort:
        print_color(
            "   base SHA 不可達，清單未經三方比對，--clean 會被三方保護中止。"
            "先以 --dry-run 確認〈--clean 刪除預覽〉；本次只推送不刪除時帶 --no-clean。",
            "red",
        )
    else:
        print_color(
            "   要一併刪除遠端孤兒帶 --clean；本次只推送不刪除帶 --no-clean。",
            "red",
        )
    sys.exit(1)


def check_skill_residue(
    claude_dir: Path, force_mode: bool, skills_dir: Path | None = None
) -> bool:
    """回報 skill 內指向不存在檔案的引用；有 blocking 級即回傳 False。

    偵測邏輯取自 `skill_residue_detector`，與 SessionStart hook 和
    skill-sync push gate 共用同一份判準——三個入口各寫一套的結果是同一份內容
    在不同關卡得到不同結論，使用者無從判斷哪個算數。

    本函式的輸出為開發者工具的終端訊息，不進使用者介面，故不走 i18n。
    """
    try:
        from skill_residue_detector import (
            EXEMPT_HINT,
            blocking_only,
            format_report,
            scan_all,
        )
    except ImportError as exc:
        print_color(
            # i18n-exempt: 開發者工具終端輸出
            f"[提醒] 無法載入 skill 殘留偵測器（{exc}），本次略過該檢查",
            "yellow",
        )
        return True

    findings = blocking_only(scan_all(skills_dir or claude_dir / "skills", claude_dir.parent))
    if not findings:
        # i18n-exempt: 開發者工具終端輸出
        print_color("   skill 殘留檢查通過", "green")
        return True

    total = sum(len(v) for v in findings.values())
    if force_mode:
        print_color(
            # i18n-exempt: 開發者工具終端輸出
            f"[提醒] 偵測到 {total} 項 skill 殘留，因 --force 仍繼續推送",
            "yellow",
        )
        return True

    print_color(
        # i18n-exempt: 開發者工具終端輸出
        f"偵測到 {total} 項 skill 引用指向本專案不存在的檔案，已中止推送：",
        "red",
    )
    for line in format_report(findings):
        print(line)
    print()
    print("這些內容推上 canonical 後會被其他 consumer 取走。處理方式擇一：")
    print("  1. 修正引用，或改為不指名具體路徑的描述性敘述")
    print(f"  2. {EXEMPT_HINT}")
    print("  3. 確知無妨時加 --force 旁路")
    return False


def main() -> None:
    args = parse_args(sys.argv[1:])

    # --dry-run：只生成 commit message 不 push
    if args.dry_run:
        run_dry_run(args.ref)
        return

    clean_mode = args.clean
    force_mode = args.force
    # commit message is now optional - auto-generated when not provided
    user_message = args.message

    print_color("開始推送 .claude 資料夾到獨立 repo...")

    # 1. Find project root
    project_root = find_project_root()
    claude_dir = project_root / ".claude"

    # 1.1 推送者角色檢查（fail-closed）：早於 commit-first、clone、commit、tag
    if not require_master_role(project_root):
        sys.exit(1)

    # 2. commit-first 檢查（M1 根因解）：push 取 git tracked 樹（HEAD），
    # tracked 檔案未 commit 的變更不會進入推送內容。clean-check 改用 git status
    # --porcelain 全狀態 + should_exclude 過濾：local-only / 憑證 untracked 檔
    # （如 .zhtw-mcp-skip）不再誤判為未提交變更而 abort（缺陷 T），但真正未 commit
    # 的 tracked 變更與非 local-only untracked 框架檔仍被攔截。
    # --ref 指定非 HEAD 時：推送內容取自該 ref 的 git 物件，與工作區無關，
    # 工作區未 commit 的變更不影響推送內容，故略過 commit-first（取捨見 --help）。
    ref = args.ref
    if ref != "HEAD":
        resolve_ref_or_exit(project_root, ref)
        print_color(f"指定 ref={ref}：推送內容取自該 ref，略過工作區 commit-first 檢查")
    print_color("檢查 .claude 資料夾狀態（commit-first）...")
    if ref == "HEAD" and not ensure_committed(project_root):
        print_color(
            "警告: .claude 有未提交的變更（不會被推送，會從此次推送內容中缺席）",
            "red",
        )
        print("push 取的是 git tracked 樹（HEAD）；請先 git add .claude && git commit")
        blocking_entries = _list_blocking_entries(project_root)
        if blocking_entries:
            print("受阻檔案：")
            for form_label, rel_path in blocking_entries:
                print(f"  [{form_label}] {rel_path}")
        print(
            "若只需推送單一 skill 至發佈庫（非整個 .claude 框架 canonical），"
            "改用 skill-sync push（.claude/skills/skill-sync），該路徑無此全樹 "
            "commit-first 前置條件"
        )
        sys.exit(1)
    # 2.1. --expect-head：查證時的 HEAD 與實際推送的 commit 綁定，不一致即在 clone
    # 前中止（越早失敗越好，早於推送前 rule8 報告與孤兒判定）。
    check_expect_head(project_root, ref, args.expect_head)
    # 安全說明（C1）：push 改以 git archive HEAD 取 tracked 樹，untracked / gitignored
    # 機密檔不在 tracked 樹中，從架構層消滅 secret-leak 風險，故無需 interim
    # detect_secret_leak_risk 防護（已隨 C1 移除）。

    # 2.4. Skill 殘留 gate：他專案的檔案路徑與腳本名隨 skill 內容流入本地後，
    # 這一步是它們擴散回 canonical 前的最後一道關卡。只擋 blocking 級（引用的
    # 路徑或腳本在本專案不存在）；他專案 ticket ID 屬 advisory，存量上百，
    # 擋下來只會讓 --force 變成常態動作而使真訊號一併失效。
    if ref == "HEAD":
        residue_ok = check_skill_residue(claude_dir, force_mode)
    else:
        ref_tree = _stage_ref_claude_dir(project_root, ref)
        try:
            residue_ok = check_skill_residue(
                claude_dir, force_mode, skills_dir=ref_tree / "skills"
            )
        finally:
            shutil.rmtree(ref_tree, ignore_errors=True)
    if not residue_ok:
        sys.exit(1)

    # 2.5. No-change early-exit：避免空 commit 污染歷史
    # 跳過條件：user 提供 commit message（明確意圖）、--force 旗標，或 --clean 旗標
    # （--clean 的刪除傳播不依賴內容 hash 變化，見 _should_check_no_change）
    if _should_check_no_change(user_message, force_mode, clean_mode):
        should_exit, reason = check_no_change_early_exit(claude_dir, project_root)
        if should_exit:
            print_color(f"Early-exit: {reason}", "yellow")
            print_color("如需強制推送，請使用 --force 旗標或提供 commit message")
            return
        else:
            print_color(f"   no-change 檢查通過：{reason}", "green")

    # 偵測「本地已 git rm 但未帶 --clean」的遠端孤兒清單（R2 soft 警告用）。
    # 預設空 list；僅 not clean_mode 時於 staging 比對後填入，push 成功後結尾警告。
    uncleaned_deletions: list[str] = []
    clean_would_abort = False

    # 3. Clone remote repo (preserve history)
    print_color("Clone 遠端 repo（保留歷史）...")
    temp_dir = Path(tempfile.mkdtemp())
    try:
        run_git(["clone", REPO_URL, str(temp_dir)])

        # 3.1. base 與 canonical HEAD 比對：本地副本落後時，推送會把他方在
        # canonical 上的修改整樹蓋回。只警告不阻擋，dry-run 印同一段。
        _report_canonical_drift(project_root, temp_dir)

        # 3.5. 前置檢查：git tree 記錄的 skill.md 大小寫（推送前，來源端仍看得見）。
        # 必須讀 git ls-tree 而非本地檔案系統列目錄——core.ignorecase=true 時
        # checkout 只覆寫既有 dirent 的內容位元組，本地列目錄看不出遠端 tree
        # 實際記錄的大小寫是否已分歧，唯有讀 tree object bytes 才能穿透此正
        # 規化（見 lib/skill_case_guard.py check_git_tree_skill_md_case 說明）。
        # 只告警不阻擋：此為既有分歧的早期預警，非本次推送新增的變更。
        tree_case_warnings = check_git_tree_skill_md_case(temp_dir)
        if tree_case_warnings:
            print_color("警告: 遠端 canonical 的 skill 目錄檔名大小寫異常", "yellow")
            for warning in tree_case_warnings:
                print_color(f"   {warning}", "yellow")

        # 快照遠端 skill 版本（push 尾端輸出 skill 版本 diff 摘要）
        skill_versions_before = extract_skill_versions(temp_dir / "skills")

        # 4.0 快照上游 PC 純態（copy 覆蓋前）+ 首跑對帳計畫（規則 3）。
        # 必須在 copy_filtered_from_staging 之前——之後 temp_dir 已被本地覆蓋，
        # 拿到的是混合樹而非上游純態。
        upstream_pc_index = build_upstream_pc_index(temp_dir)
        reconciliation_plan = plan_upstream_mess_reconciliation(upstream_pc_index)
        if reconciliation_plan:
            print_color(
                f"偵測上游既存 PC mess（同 slug 重複號）：{len(reconciliation_plan)} 項待對帳",
                "yellow",
            )
            for item in reconciliation_plan:
                print_color(
                    f"   [重複] slug={item['slug']} canonical=PC-{item['canonical_num']}"
                    f" 誤推鏡像=PC-{item['duplicate_num']}（高號該移除）"
                )

        # 4. Read remote version
        print_color("讀取遠端版本號...")
        version_file = temp_dir / "VERSION"
        if version_file.exists():
            remote_version = extract_version_string(version_file.read_text(encoding="utf-8"))
            print_color(f"   遠端版本: v{remote_version}", "green")
        else:
            remote_version = None
            print_color("   遠端無版本檔案（首次推送）")

        # 4.5 發版閘門：版號取自本地 .claude/VERSION，須高於遠端且遠端無同名 tag。
        # 同版號且帶 --clean：只補傳播刪除，tag 已存在，後續改走內容閘門與 tag 移動。
        new_version = read_local_release_version(claude_dir)
        same_version_clean = is_same_version_clean(new_version, remote_version, clean_mode)
        check_release_version(new_version, remote_version, allow_equal=same_version_clean)
        old_tag_sha = ""
        if same_version_clean:
            old_tag_sha = require_tag_at_remote_head(temp_dir, new_version)
            print_color(
                f"同版號清理推送: v{new_version}（只允許刪除，完成後移動同名 tag）",
                "yellow",
            )
        else:
            ensure_tag_absent_on_remote(temp_dir, new_version)
        print_color(f"推送版本: v{new_version}（取自本地 .claude/VERSION）", "green")

        # 5. Auto-analyze commits since last sync（僅用於 commit 訊息）
        if user_message:
            commit_message = user_message
            print_color(f"使用用戶指定的 commit 訊息: {commit_message}")
        else:
            print_color("分析自上次推送以來的 .claude/ 變更...")
            last_sync = get_last_sync_timestamp(str(temp_dir))
            if last_sync:
                print_color(f"   上次推送時間: {last_sync}", "green")

            subjects = collect_claude_commits(str(project_root), last_sync)
            if subjects:
                print_color(f"   找到 {len(subjects)} 個相關 commit", "green")
                categories = categorize_commits(subjects)
                commit_message = generate_commit_summary(
                    categories, suggest_version_bump(categories)
                )
                print_color("--- 自動生成的 commit 摘要 ---")
                print(commit_message)
                print_color("--- 摘要結束 ---")
            else:
                print_color("   未找到新的 .claude/ commit，使用預設訊息")
                commit_message = "sync .claude configuration"

        # 6. Merge 模式：不清空遠端內容，直接增量覆蓋
        # 保留遠端獨有的檔案（其他專案推送的內容）

        # 7. 取 git tracked 樹（C1）→ staging → should_exclude 過濾後複製到遠端 temp_dir
        # git archive HEAD 只含 tracked 檔案：untracked / gitignored 機密檔不可能外洩，
        # git rm 的檔自然不在 archive（K：刪除傳播）。
        print_color(f"取 .claude git tracked 樹（git archive {ref}）...")
        staging_dir = Path(tempfile.mkdtemp(prefix="claude-push-staging-"))
        try:
            staged_count = stage_tracked_tree(project_root, staging_dir, ref)
            print_color(f"   git archive 取得 {staged_count} 個 tracked 檔案", "green")
            # C1 生產閘：在 push / tag 任何階段之前，於 staging 樹做框架 import
            # smoke test。紅燈時 sys.exit(1)，確保損壞框架不會被 push 或打 tag。
            run_framework_smoke_test(staging_dir)
            # 載入 preserve 清單：APP 專案特化檔不推上共享框架，
            # 與 pull 端原地保留對稱。傳入 copy / clean / detect 全程一致排除。
            preserve = load_preserve_list(claude_dir)
            if preserve:
                print_color(f"   preserve 清單：{len(preserve)} 個專案特化檔不推送", "green")  # i18n-exempt
            skills_config = load_sync_skills_config(claude_dir)
            if skills_config["mode"] != "all" or skills_config["private"]:
                print_color(  # i18n-exempt
                    f"   sync-skills: mode={skills_config['mode']}"
                    + (f", include={skills_config['include']}" if skills_config["mode"] == "select" else "")
                    + (f", private={skills_config['private']}" if skills_config["private"] else ""),
                    "green",
                )
            file_count = copy_filtered_from_staging(staging_dir, temp_dir, preserve, skills_config)
            print_color(  # i18n-exempt
                f"   過濾後複製 {file_count} 個檔案（should_exclude + preserve + skills 已套用）",
                "green",
            )
            print_color("   注意: CLAUDE.md 不再同步（專案特定配置）")

            # 孤兒偵測前重建 lineage 認領集（PC-APP-002）：本地 lineage
            # 重編號檔認領的上游 canonical（如 PC-181 認領上游 PC-177-defensive）不算
            # 孤兒，避免 --clean 誤刪框架 canonical。讓位後的 native intruder（PC-184
            # 等，無 lineage）不認領上游，故上游殘留 PC-177-malformed 仍為真孤兒可清。
            lineage_claimed = compute_lineage_claimed_upstream_files(claude_dir)
            if lineage_claimed:
                print_color(
                    f"   lineage 認領上游 canonical：{len(lineage_claimed)} 個（孤兒偵測排除）",
                    "green",
                )

            # 7.5. 清理遠端過時檔案（僅 --clean 模式）。
            # 以 staging（tracked 樹）為基準：git rm 的檔不在 staging → 從遠端刪除（K）。
            if clean_mode:
                # 三方比對：用 base SHA 區分「本地 git rm」vs「其他 consumer 新增」
                print_color("清理遠端過時檔案（對齊 git tracked 樹）...")  # i18n-exempt
                sync_base_sha = read_base_sha(claude_dir)
                # base 不可達時三方保護整條失效，--clean 會把所有
                # 「canonical 有而本地無」的檔案無差別刪除，先行中止而非降級繼續。
                if _clean_requires_abort(clean_mode, sync_base_sha, temp_dir):
                    _abort_clean_without_base_protection(temp_dir, staging_dir, sync_base_sha)
                deleted = clean_stale_files(
                    temp_dir, staging_dir, preserve, lineage_claimed, skills_config,
                    base_sha=sync_base_sha,
                    claude_dir=claude_dir, project_root=project_root,
                )
                print_color(f"   已清理 {deleted} 個遠端過時檔案", "green")  # i18n-exempt
            else:
                # 未帶 --clean 時偵測本地已 git rm 但遠端殘留的孤兒（R2 soft 警告，
                # 不阻擋、不改 --clean 預設）。在 staging rmtree 前計算並暫存，
                # 待 push 成功後於結尾輸出提醒。
                sync_base_sha = read_base_sha(claude_dir)
                clean_would_abort = not _is_base_sha_reachable(temp_dir, sync_base_sha)
                uncleaned_deletions = detect_uncleaned_deletions(
                    temp_dir, staging_dir, preserve, lineage_claimed, skills_config,
                    claude_dir=claude_dir, project_root=project_root,
                    base_sha=sync_base_sha,
                )
                # 有真孤兒時推送前要求明示 --clean／--no-clean（外層 finally 清 temp_dir、
                # 本層 finally 清 staging_dir，以 sys.exit 中止不留暫存）
                require_orphan_decision(
                    uncleaned_deletions, clean_mode, args.no_clean, clean_would_abort
                )
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

        # 7.55. PC 編號撞號對稱（規則 1 + 2）：對 temp_dir 內剛覆蓋
        # 的本地 PC 檔施加 push 端撞號處置——排除 lineage artifact、本地原生撞號
        # 賦 canonical 號。upstream_pc_index 為 copy 之前快照的上游純態。
        pc_collision_result = apply_push_pc_collision(
            temp_dir, upstream_pc_index, dry_run=False
        )
        if pc_collision_result["excluded"]:
            print_color(
                f"   排除 {len(pc_collision_result['excluded'])} 個 pull 重編 artifact"
                "（不外推，canonical 已在上游）",
                "green",
            )
            for item in pc_collision_result["excluded"]:
                print_color(
                    f"     - {item['repo_rel']}"
                    f"（lineage: 上游 PC-{item['upstream_num']} / 本地 PC-{item['local_num']}）"
                )
        if pc_collision_result["renumbered"]:
            print_color(
                f"   {len(pc_collision_result['renumbered'])} 個本地原生撞號賦 canonical 號",
                "green",
            )
            for item in pc_collision_result["renumbered"]:
                print_color(
                    f"     - PC-{item['old_num']} -> PC-{item['new_num']}（slug={item['slug']}）"
                )

        # 7.6. 還原 hook 檔案 executable bit（防止 push 出損壞 mode 到遠端）
        restored = restore_executable_bits(temp_dir)
        if restored:
            print_color(f"   已還原 {restored} 個 shebang 檔案的執行權限（push 前 safety net）", "green")

        # 8-9. 發版檔：VERSION 與 CHANGELOG.md 逐位元取自本地 .claude/，腳本不產生條目
        copy_release_files(temp_dir, claude_dir)
        print_color(f"版本: v{new_version}", "green")

        # 10. Commit and push
        # For git commit, use only the summary line to keep it clean
        commit_summary = commit_message.split("\n")[0] if "\n" in commit_message else commit_message
        print_color("提交變更...")
        run_git(["add", "-A"], cwd=str(temp_dir))

        # 10.5. 跨平台 hook mode 治本：直接寫 git index mode 為 100755
        # Windows NTFS 無 exec bit，filesystem chmod 對 git index 無效；
        # 此處 git update-index --chmod=+x 不依賴 filesystem，跨平台一致
        index_fixed = git_update_index_chmod(temp_dir)
        if index_fixed:
            print_color(f"   git index mode 設定 {index_fixed} 個 shebang 檔案為 100755", "green")

        # Check if there are actual changes
        diff_result = run_git(["diff", "--cached", "--quiet"], cwd=str(temp_dir), check=False)
        if diff_result.returncode == 0:
            print_color("沒有變更需要推送")
            return

        if same_version_clean:
            ensure_deletions_only(temp_dir)

        enforce_rule8_before_push(temp_dir, args.rule8_override)

        commit_msg = compose_push_commit_message(
            temp_dir, new_version, commit_summary, clean_mode,
            rule8_override=args.rule8_override,
        )
        run_git(["commit", "-m", commit_msg], cwd=str(temp_dir))

        # 推送前版本衝突檢測：確認遠端版本未被其他人變更
        print_color("檢查遠端版本是否變更...")
        fetch_result = run_git(["fetch", "origin"], cwd=str(temp_dir), check=False)
        if fetch_result.returncode != 0:
            print_color("警告: fetch 失敗，跳過版本衝突檢測（網路問題？）", "yellow")
        else:
            current_remote_result = run_git(
                ["show", "origin/main:VERSION"], cwd=str(temp_dir), check=False
            )
            if current_remote_result.returncode == 0:
                current_remote = extract_version_string(current_remote_result.stdout)
                if current_remote != remote_version:
                    print_color(
                        f"遠端版本已變更（{remote_version} → {current_remote}），請先 pull 再 push",
                        "red",
                    )
                    sys.exit(1)
            else:
                print_color(
                    f"   警告: 無法讀取遠端 VERSION（{current_remote_result.stderr.strip()}），跳過版本衝突檢測",
                    "yellow",
                )

        print_color("推送到獨立 repo...")
        push_result = run_git(
            ["push", "--force-with-lease", "origin", "main"],
            cwd=str(temp_dir),
            check=False,
        )
        if push_result.returncode != 0:
            if "stale info" in push_result.stderr or "rejected" in push_result.stderr:
                print_color(
                    "推送被拒絕：遠端已有更新的變更。請先執行 sync-pull 再重試。",
                    "red",
                )
            else:
                print_color(f"推送失敗: {push_result.stderr}", "red")
            sys.exit(1)

        # PC 撞號賦 canonical 後，push 成功才把結果套回本地 working tree（規則 1.5：
        # 記憶寫入須晚於確認世界副作用，避免 push 失敗時本地殘留未實際外推的重編）。
        if pc_collision_result["renumbered"]:
            written = writeback_local_canonical_assignments(
                claude_dir, pc_collision_result["renumbered"]
            )
            if written:
                print_color(
                    f"   已回寫 {written} 個本地 PC 檔（賦 canonical 號 + lineage 記憶），"
                    "請 git add .claude && git commit 持久化",
                    "yellow",
                )

        # tagged-release：push 成功後對本版打 git tag（remote 可見），供下游 pin 特定版。
        # 同版號清理推送改為把既有 tag 移到新 commit，下游 pin 該版取得補刪後的內容。
        if same_version_clean:
            move_version_tag(temp_dir, new_version, old_tag_sha)
        else:
            create_and_push_version_tag(temp_dir, new_version)

        # 不回寫本地 .claude/VERSION：本地即版號來源（3.0.0 發版推送）。

        # 計算內容指紋並寫入本機 .sync-state.json（保留其他欄位；base 另寫 sync-base.json）
        content_hash = _compute_content_hash(claude_dir)
        sync_state_path = claude_dir / ".sync-state.json"
        existing_state: dict = {}
        if sync_state_path.exists():
            try:
                existing_state = json.loads(sync_state_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                existing_state = {}
        existing_state.update({
            "last_push_hash": content_hash,
            "last_push_version": new_version,
            "last_push_time": datetime.now().isoformat(timespec="seconds"),
        })
        sync_state_path.write_text(
            json.dumps(existing_state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        # 寫入單一 last_synced_base_sha：push 成功後遠端 HEAD 即
        # 新 base 錨點，供下次 pull/push 三方合併使用（H1：禁雙欄位）。
        head_result = run_git(
            ["rev-parse", "HEAD"], cwd=str(temp_dir), check=False
        )
        if head_result.returncode == 0 and head_result.stdout.strip():
            base_sha = head_result.stdout.strip()
            write_base_sha(claude_dir, base_sha)
            print_color(f"已更新同步狀態 (hash: {content_hash}, base: {base_sha[:12]})", "green")
        else:
            print_color(
                f"已更新同步狀態 (hash: {content_hash})；警告：無法取得遠端 HEAD SHA，"
                "未寫入 last_synced_base_sha",
                "yellow",
            )

        print_color("成功推送 .claude 到獨立 repo！", "green")  # i18n-exempt
        print_color(f"Remote: {REPO_URL}", "green")
        print_color("遠端 commit 歷史已保留", "green")  # i18n-exempt
        print_color("注意: 根目錄 CLAUDE.md 未被推送（專案特定配置）")  # i18n-exempt

        # Skill 版本 diff 摘要
        skill_versions_after = extract_skill_versions(claude_dir / "skills")
        skill_diff = format_skill_version_diff(skill_versions_before, skill_versions_after)
        if skill_diff:
            print_color(skill_diff, "green")

        # Skill 庫內容漂移檢查（曾建立後移除，再以重用實作的形式恢復）：
        # 比對邏輯來自 skill_sync/cli.py::_classify_sync_status，本檔不維護第二套——
        # 舊實作移除的理由是兩套實作各自隨 versions.json schema 漂移，重用即解除該
        # 顧慮；當時改印的靜態提示則指向不存在的子命令，無自動檢查亦無可執行指引。
        drift_report = report_skill_repo_drift(claude_dir)
        print_color(drift_report, "yellow")

        # R2 soft 警告：本次未帶 --clean，但本地已 git rm 的 tracked .claude/ 檔
        # 在遠端殘留為孤兒。僅提醒（不阻擋、不改 --clean 預設），避免誤刪風險。
        if uncleaned_deletions:
            preview = uncleaned_deletions[:10]
            more = len(uncleaned_deletions) - len(preview)
            print_color(
                f"[提醒] 本次 push 未帶 --clean，偵測到 {len(uncleaned_deletions)} 個"
                "本地已刪除但遠端殘留的 tracked .claude/ 檔（孤兒）：",
                "yellow",
            )
            for rel in preview:
                print_color(f"   - {rel}", "yellow")
            if more > 0:
                print_color(f"   ...（另有 {more} 個）", "yellow")
            if clean_would_abort:
                # base 不可達時 --clean 會被三方保護中止，不建議一個會被擋下的命令
                print_color(
                    "本次推送前 base SHA 不可達，此清單未經三方比對；本次推送已寫入新 base，"
                    "先以 sync-push --dry-run 確認〈--clean 刪除預覽〉，再決定是否重跑 "
                    "sync-push --clean",
                    "yellow",
                )
            else:
                print_color(
                    "若要將這些刪除傳播到遠端（避免 full overlay sync 把孤兒複製回下游），"
                    "請重跑：sync-push --clean",
                    "yellow",
                )

    except subprocess.TimeoutExpired:
        print_color("git 操作超時，請檢查網路連線", "red")
        sys.exit(1)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
