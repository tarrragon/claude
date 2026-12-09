#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# ///
"""
Git Ref Transaction Guard Install Hook - SessionStart Hook

安裝（冪等）原生 git `reference-transaction` hook shim，掛載內容掃描見
`.claude/hooks/git-ref-transaction-content-guard.py`（該檔 docstring含
完整選型依據與已知邊界）。

同一機制另安裝 `pre-commit` shim，掛載 settings.json 語法閘門
`.claude/hooks/settings-json-syntax-precommit.py`；安裝與串接規則見下方
「pre-commit：settings.json 語法閘門」區段。

Hook Event: SessionStart

為何需要安裝步驟（而非直接把內容掃描腳本放進 `.git/hooks/`）：
`.git/` 不受版本控制，新 clone / 新 worktree 開啟新 session 時，
`.git/hooks/reference-transaction` 必然不存在，須每次 SessionStart 檢查
並補裝——與 `install-skill-clis.py`（`~/.local/bin/` shim）、
`ticket-reinstall-hook.py` 同一模式：機器產物由 SessionStart 冪等重建，
不依賴版本控制同步。

安裝位置：`git rev-parse --git-common-dir` 解析出的共用 hooks 目錄
（worktree 之間共用同一份，安裝一次即涵蓋所有 worktree，不需逐一安裝）。

冪等 / 所有權判斷（避免覆蓋使用者自訂 hook——outward-facing 且難以復原
的動作，覆蓋前必須能辨識所有權）：
- 檔案不存在 -> 直接寫入。
- 檔案存在且含 SHIM_MARKER -> 視為本機制先前所裝，覆寫更新（shim 本體
  可能隨版本演進而變動）。
- 檔案存在但不含 SHIM_MARKER -> 視為使用者自訂 hook，不覆寫，寫可見
  WARNING（規則 4：Hook 失敗必須可見，此處延伸為「保護未生效」亦須可見，
  避免使用者誤以為 commit-tree/update-ref/merge --continue 等路徑已有
  內容掃描保護）。

Shim 本體極小（純 POSIX sh）：只在 `prepared` 狀態才呼叫實質檢查腳本
（`committed`/`aborted` 狀態的離開碼被 git 忽略，呼叫無意義，見
git-ref-transaction-content-guard.py 檔頭「prepared / committed /
aborted 三態」段落），且以 `git rev-parse --show-toplevel` 於執行當下
即時解析專案路徑（與 install-skill-clis.py 的 shim 設計原則一致：shim
本身幾乎不含邏輯，實際邏輯由目標腳本承載，shim 只負責路徑解析與呼叫）。
"""

from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from lib import setup_hook_logging, run_hook_safely  # noqa: E402
from lib.git_utils import get_project_root  # noqa: E402
from lib.hook_io import emit_model_reminder  # noqa: E402

SHIM_MARKER = "# git-ref-transaction-content-guard shim"
HOOK_FILENAME = "reference-transaction"
SHIM_VERSION = 5  # 5：命中判斷略過 ref 為 HEAD 的行；4：先存整段 stdin，GUARD_PREVALIDATED 全等命中即放行不啟動 python；3：警告訊息改用 ${rc}

# guard 判定阻擋的專用離開碼，須與 git-ref-transaction-content-guard.py 的
# EXIT_BLOCK 一致。選 87 的理由：避開 uv / python / shell 的一般錯誤碼——
# 1（python 未捕獲例外、uv 解析失敗）、2（argparse / clap 用法錯誤）、
# 101（rust panic）、126/127（無法執行 / 找不到）、128+N（訊號）；
# 87 不在其中，也不屬 sysexits 64-78 慣例區間。
GUARD_BLOCK_EXIT_CODE = 87


def _git_common_dir(project_root: Path) -> Optional[Path]:
    """`git rev-parse --git-common-dir`：worktree 間共用的 hooks 目錄
    所在，非各 worktree 各自的 `.git`。非 git repo 或命令失敗回傳 None。
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    out = result.stdout.strip()
    if not out:
        return None
    return (project_root / out).resolve()


def _shim_body() -> str:
    # 預驗證命中（GUARD_PREVALIDATED=<new>:<old>:<ref>）：呼叫端在 update-ref 前已
    # 以同一份 guard 掃過同一個 commit 且無任何發現。命中條件是「略過 ref 為 HEAD
    # 且 old/new 相同的行後，stdin 與 `<old> <new> <ref>\n` 逐字全等」，ref、old、new 三項一次綁定；任何
    # 不符（多 ref 交易、他 ref、old/new 不同）都不命中，原 stdin 原樣交給 python
    # 完整掃描。命令替換會吞尾端換行，故追加 x 再剝除以保留原字節。
    return f"""#!/bin/sh
{SHIM_MARKER} -- 由 .claude/hooks/git-ref-transaction-guard-install-hook.py 產生，勿手動修改。
# shim-version: {SHIM_VERSION}
if [ "$1" != "prepared" ]; then
  exit 0
fi
input=$(cat; printf x)
input=${{input%x}}
if [ -n "$GUARD_PREVALIDATED" ]; then
  pv_new=${{GUARD_PREVALIDATED%%:*}}
  pv_rest=${{GUARD_PREVALIDATED#*:}}
  pv_old=${{pv_rest%%:*}}
  pv_ref=${{pv_rest#*:}}
  nl='
'
  case "$pv_new$pv_old" in
    ""|*[!0-9a-f]*) ;;
    *)
      case "$pv_ref" in
        refs/heads/?*)
          # 略過 ref 欄為 HEAD 的行：git 2.39（Apple Git-154）對 HEAD 所指分支的
          # update-ref 會多送一行 `<old> <new> HEAD`（只寫 reflog），其餘行仍須
          # 與預驗證的單行全等。HEAD 行的 old/new 須與預驗證值相同才略過。
          # 追加 x 再剝除，避免命令替換吞掉尾端空行而誤命中。
          kept=$(printf '%s' "$input" | while IFS= read -r line; do
            if [ "$line" != "$pv_old $pv_new HEAD" ]; then
              printf '%s\\n' "$line"
            fi
          done; printf x)
          kept=${{kept%x}}
          if [ "$kept" = "$pv_old $pv_new $pv_ref$nl" ]; then
            exit 0
          fi
          ;;
      esac
      ;;
  esac
fi
root=$(git rev-parse --show-toplevel 2>/dev/null)
target="$root/.claude/hooks/git-ref-transaction-content-guard.py"
if [ -n "$root" ] && [ -f "$target" ]; then
  printf '%s' "$input" | uv run --quiet "$target" "$@"
  rc=$?
  if [ "$rc" -eq 0 ]; then
    exit 0
  fi
  if [ "$rc" -eq {GUARD_BLOCK_EXIT_CODE} ]; then
    exit 1
  fi
  # 非判定型失敗（uv 解析失敗 rc=1、uv 不存在 rc=127 等）：fail-open 但必須可見
  echo "[reference-transaction shim] guard 啟動失敗（rc=${{rc}}），已放行本次 ref 寫入，內容掃描未生效" >&2
fi
exit 0
"""


def _write_executable(target: Path, body: str) -> None:
    target.write_text(body, encoding="utf-8")
    mode = target.stat().st_mode
    target.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _install_reference_transaction(hooks_dir: Path, logger) -> None:
    target = hooks_dir / HOOK_FILENAME
    if target.exists():
        existing = target.read_text(encoding="utf-8", errors="replace")
        if SHIM_MARKER not in existing:
            sys.stderr.write(
                f"[git-ref-transaction-guard-install] 偵測到既有的 {target}"
                "（非本機制所裝），跳過安裝以免覆蓋使用者自訂 hook。"
                "commit-tree/update-ref/merge --continue 等路徑目前無內容掃描"
                "保護，請手動整合本機制或改用其他掛載方式。\n"
            )
            logger.warning("既有 %s 非本機制所裝，跳過安裝", target)
            return
        if existing == _shim_body():
            logger.debug("shim 已是最新版本，略過重寫：%s", target)
            return

    _write_executable(target, _shim_body())
    logger.info("已安裝/更新 reference-transaction shim（version=%s）：%s", SHIM_VERSION, target)


# ---------------------------------------------------------------------------
# pre-commit：settings.json 語法閘門（tarrragon/claude#97）
# ---------------------------------------------------------------------------
# settings.json 語法錯誤會讓全部 CC hook 不載入且無訊號；CC hook 無法守住自身
# 的載入來源，閘門放在 git pre-commit。安裝規則：
# - 無 pre-commit -> 寫入 shim
# - 已是本 shim -> 內容相同略過，不同則更新
# - 使用者自訂的 pre-commit（不含 PRECOMMIT_MARKER）-> 改名為 pre-commit.local，
#   由 shim 在檢查後串接呼叫，不覆蓋其內容；pre-commit.local 已存在時無法串接，
#   跳過安裝並寫可見警告
# - core.hooksPath 有設定時 git 不讀 .git/hooks，安裝無效：本 shim 與
#   reference-transaction shim 一併跳過，由 main() 的 _skip_for_hooks_path 統一判斷
#   並寫可見警告（hooksPath 常指向受版控的目錄，如 husky，不寫入以免汙染專案檔案）
# 移除方式見 .claude/references/hook-architect-technical-reference.md
# 〈git 原生 hook 的安裝與移除〉。
PRECOMMIT_FILENAME = "pre-commit"
PRECOMMIT_CHAINED_FILENAME = "pre-commit.local"
PRECOMMIT_MARKER = "# settings-json-syntax-precommit shim"
PRECOMMIT_SHIM_VERSION = 1
# 須與 settings-json-syntax-precommit.py 的 EXIT_BLOCK 一致
PRECOMMIT_BLOCK_EXIT_CODE = 87


def _precommit_shim_body() -> str:
    # 只在 settings.json 位於 staged 名單時才啟動 python；其他 commit 只多一次
    # git diff --cached 的成本。判定阻擋（87）轉為 exit 1；其他非 0 結束碼
    # （python 不存在 127、腳本未捕獲例外 1）放行但寫 stderr。
    return f"""#!/bin/sh
{PRECOMMIT_MARKER} -- 由 .claude/hooks/git-ref-transaction-guard-install-hook.py 產生，勿手動修改。
# shim-version: {PRECOMMIT_SHIM_VERSION}
root=$(git rev-parse --show-toplevel 2>/dev/null)
target="$root/.claude/hooks/settings-json-syntax-precommit.py"
if [ -n "$root" ] && [ -f "$target" ] && \\
   git diff --cached --name-only --diff-filter=ACMR -- .claude/settings.json | grep -qx '.claude/settings.json'; then
  python3 "$target"
  rc=$?
  if [ "$rc" -eq {PRECOMMIT_BLOCK_EXIT_CODE} ]; then
    exit 1
  fi
  if [ "$rc" -ne 0 ]; then
    echo "[pre-commit shim] settings.json 語法閘門啟動失敗（rc=${{rc}}），已放行本次 commit，語法檢查未生效" >&2
  fi
fi
chained="$(dirname "$0")/{PRECOMMIT_CHAINED_FILENAME}"
if [ -x "$chained" ]; then
  exec "$chained" "$@"
fi
exit 0
"""


def _core_hooks_path(project_root: Path) -> Optional[str]:
    try:
        result = subprocess.run(
            ["git", "config", "--get", "core.hooksPath"],
            cwd=str(project_root), capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else None


def _points_to_default_hooks_dir(hooks_path: str, project_root: Path, common_dir: Path) -> bool:
    """hooksPath 解析後是否就是 common_dir/hooks（相對路徑以 project_root 為基準）。
    解析失敗回傳 False，由呼叫端維持跳過並警告。"""
    try:
        candidate = Path(hooks_path).expanduser()
        if not candidate.is_absolute():
            candidate = project_root / candidate
        return candidate.resolve() == (common_dir / "hooks").resolve()
    except (OSError, RuntimeError):
        # 解析失敗：視為非預設目錄，交由呼叫端跳過並寫可見警告
        return False


def _skip_for_hooks_path(project_root: Path, common_dir: Path, logger) -> bool:
    """core.hooksPath 指向預設目錄以外的位置時回傳 True，並對用戶（stderr）與模型
    （additionalContext）發出警告：git 只讀 hooksPath 目錄，裝在 .git/hooks 的兩支
    shim 不會被執行。hooksPath 就是預設目錄時視同未設定，照常安裝。"""
    hooks_path = _core_hooks_path(project_root)
    if not hooks_path:
        return False
    if _points_to_default_hooks_dir(hooks_path, project_root, common_dir):
        logger.debug("core.hooksPath=%s 指向預設 hooks 目錄，照常安裝", hooks_path)
        return False
    text = (
        f"[git-ref-transaction-guard-install] core.hooksPath 已設為 {hooks_path}，"
        "git 不讀 .git/hooks，跳過 reference-transaction 與 pre-commit 安裝。"
        "commit-tree、update-ref、merge --continue 等路徑的內容掃描與 settings.json "
        "語法閘門都未生效。如需啟用，請在該 hooks 目錄的 reference-transaction 呼叫 "
        ".claude/hooks/git-ref-transaction-content-guard.py，pre-commit 呼叫 "
        ".claude/hooks/settings-json-syntax-precommit.py。"
    )
    sys.stderr.write(text + "\n")
    logger.warning("core.hooksPath=%s，跳過 reference-transaction 與 pre-commit 安裝", hooks_path)
    emit_model_reminder("SessionStart", text)
    return True


def _install_precommit(hooks_dir: Path, logger) -> None:
    target = hooks_dir / PRECOMMIT_FILENAME
    body = _precommit_shim_body()
    if target.exists():
        existing = target.read_text(encoding="utf-8", errors="replace")
        if PRECOMMIT_MARKER in existing:
            if existing == body:
                logger.debug("pre-commit shim 已是最新版本，略過重寫：%s", target)
                return
        else:
            chained = hooks_dir / PRECOMMIT_CHAINED_FILENAME
            if chained.exists():
                sys.stderr.write(
                    f"[settings-json-syntax-precommit-install] 既有 {target} 非本機制所裝，"
                    f"且 {chained} 已存在，無法串接；跳過安裝，settings.json 語法閘門未生效。\n"
                )
                logger.warning("pre-commit 與 pre-commit.local 皆存在，跳過安裝")
                return
            target.rename(chained)
            sys.stderr.write(
                f"[settings-json-syntax-precommit-install] 既有的 pre-commit 已改名為 "
                f"{chained.name}，由新 shim 在 settings.json 語法檢查後串接呼叫，內容未變更。\n"
            )
            logger.info("既有 pre-commit 改名為 %s 並串接", chained)

    _write_executable(target, body)
    logger.info("已安裝/更新 pre-commit shim（version=%s）：%s", PRECOMMIT_SHIM_VERSION, target)


def main() -> int:
    logger = setup_hook_logging("git-ref-transaction-guard-install-hook")
    project_root = get_project_root()

    common_dir = _git_common_dir(project_root)
    if common_dir is None:
        logger.debug("非 git repo 或無法解析 git-common-dir，略過安裝")
        return 0

    if _skip_for_hooks_path(project_root, common_dir, logger):
        return 0

    hooks_dir = common_dir / "hooks"
    try:
        hooks_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        sys.stderr.write(f"[git-ref-transaction-guard-install] 無法建立 {hooks_dir}：{exc}\n")
        logger.warning("mkdir 失敗：%s", exc)
        return 0

    _install_reference_transaction(hooks_dir, logger)
    _install_precommit(hooks_dir, logger)
    return 0


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "git-ref-transaction-guard-install-hook"))
