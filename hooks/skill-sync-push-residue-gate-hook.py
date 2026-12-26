#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""PreToolUse: 阻擋帶他專案殘留的 skill 被 push 至 canonical，以及阻擋
private skill 被 push 至任何遠端。

攔在 Bash 工具層而非改 skill-sync 內部：skill-sync 是零框架依賴的獨立 uv
套件，讓它 import `.claude/scripts/` 或 `.claude/lib/` 會使其不再能單獨安裝
於沒有本框架的環境。攔截層放在框架這一側，兩者的邊界因此不動。

只擋 blocking 級（引用的路徑或腳本不存在）。advisory 級的他專案 ticket ID
存量上百，擋下來的結果是每次 push 都要 --force，而習慣性加 --force 會連帶
讓 blocking 級的真訊號失去效力。

旁路：同一推送陳述帶 `--force` 時，殘留檢查放行——push 本身已用該旗標表達
「我知道自己在做什麼」，再要一個獨立旗標只是增加記憶負擔。其他陳述的
`--force` 不算。例外：名稱只由 regex 取到時（例如推送寫在另一個程式執行的
引號字串內），無陳述可對應，`--force` 看整條命令。

private skill 守衛：`.claude/sync-skills.yaml` 的 `private` 清單宣告該
skill 設計上不進任何遠端（框架 repo 與 skill 發佈庫皆不進）。skill-sync
套件的 push 命令對此清單全無感知——實作全文無 private 判斷，若不在 Bash
工具層擋下，drift report 對 private skill 的「遠端無記錄」誤報會誘導使用者
把專案特化 skill 實際推上公開發佈庫，這是比誤報本身更嚴重的實害路徑。

裁示：private 守衛**不接受 `--force` 旁路**（無條件 deny）。殘留檢查的
旁路理由（「push 本身已表達知情」）不自動適用於此——殘留檢查擋的是可由
使用者評估風險後自行放行的「內容品質問題」；private 守衛擋的是「設計上
本不該存在的遠端副本」，一旦推送即產生無法靠旗標撤回的外部可見狀態（公開
repo 的歷史紀錄），唯一正確的解除方式是先把該 skill 從 `sync-skills.yaml`
的 private 清單移除，而非在單次呼叫加旗標繞過。故本守衛判斷順序排在
`--force` 檢查之前，且不讀取該旗標。
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from lib import setup_hook_logging, run_hook_safely  # noqa: E402
from lib.git_command_parse import parse_command_statements  # noqa: E402
from lib.test_command_parse import executable_text, split_redirections  # noqa: E402
from lib.sync_exclude_manifest import load_sync_skills_config  # noqa: E402
from skill_residue_detector import (  # noqa: E402
    EXEMPT_HINT,
    blocking_only,
    format_report,
    scan_skill,
)

_SKILL_NAME_RE = re.compile(r"[\w.-]+")

# 直接比對原命令（含引號與 heredoc 內文）：允許名稱帶引號
_PUSH_RE = re.compile(r"skill-sync\s+(?:[-\w]+\s+)*?push\s+(?:-\S+\s+)*[\"']?([\w.-]+)")

# 豁免判定：引號外出現任一字元即不豁免；雙引號內另一組
_UNQUOTED_SHELL_CHARS = frozenset(";|&()<>`$\\\n\r{}!*?~#")
_DOUBLE_QUOTED_SHELL_CHARS = frozenset("$`\\")


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _push_args(statement: list[str]) -> list[str] | None:
    """陳述為 skill-sync push 時回傳 push 之後的 token（不含重導向），否則 None。"""
    tokens, _ = split_redirections(statement)
    for index, token in enumerate(tokens):
        if Path(token).name != "skill-sync":
            continue
        rest = tokens[index + 1:]
        while rest and rest[0].startswith("-"):
            rest.pop(0)
        if rest and rest[0] == "push":
            return rest[1:]
    return None


def _name_in(args: list[str]) -> str | None:
    first = next((t for t in args if not t.startswith("-")), None)
    return first if first and _SKILL_NAME_RE.fullmatch(first) else None


def _regex_targets(command: str) -> dict[str, bool]:
    """regex 對原命令比對到的全部名稱；--force 看整條命令。"""
    forced = "--force" in command
    return {match.group(1): forced for match in _PUSH_RE.finditer(command)}


def _named_pushes(statements: list[list[str]]) -> list[tuple[str, bool]]:
    """取得到名稱的推送陳述：(名稱, 該陳述是否帶 --force)。"""
    found = []
    for statement in statements:
        args = _push_args(statement)
        name = _name_in(args) if args is not None else None
        if name is not None:
            found.append((name, "--force" in statement))
    return found


def _statement_targets(command: str) -> dict[str, bool]:
    """推送陳述的目標；可執行文字與原命令各切一次，切分失敗的一方不提供名稱。

    原命令那次取回引號內的名稱。同一名稱出現多次時，每個陳述都帶 --force 才算帶。
    """
    targets: dict[str, bool] = {}
    for text in (executable_text(command), command):
        for name, forced in _named_pushes(parse_command_statements(text) or []):
            targets[name] = targets.get(name, True) and forced
    return targets


def _is_single_ticket_command(command: str) -> bool:
    """整條命令是否為單一 ticket 呼叫且不含任何會被 shell 解讀的語法。

    逐字掃描，不依賴陳述切分：辨識不出的寫法一律回 False（落在檢查側）。
    """
    text = command.strip(" \t\n")
    if not text.startswith(("ticket ", "ticket\t")):
        return False
    quote = ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            elif quote == '"' and char in _DOUBLE_QUOTED_SHELL_CHARS:
                return False
        elif char in "\"'":
            quote = char
        elif char in _UNQUOTED_SHELL_CHARS:
            return False
    return not quote


def parse_push_targets(command: str, logger=None) -> dict[str, bool]:
    """回傳要檢查的 {推送目標: 是否帶 --force}；判定沒有推送時為空。

    推送陳述與 regex 兩個來源聯集；唯一豁免是單一 ticket 命令。
    """
    if _is_single_ticket_command(command):
        if logger:
            logger.info("單一 ticket 命令，引數只是文字，不檢查")
        return {}
    targets = _statement_targets(command)
    for name, forced in _regex_targets(command).items():
        if name in targets:
            continue  # 陳述與 regex 都取到時以陳述為準
        targets[name] = forced
        if logger:
            logger.info("只由 regex 取到，視為 push %s（--force=%s）", name, forced)
    return targets


def extract_target(command: str) -> str | None:
    """第一個要檢查的推送目標；沒有推送時為 None。"""
    return next(iter(parse_push_targets(command)), None)


def is_private_skill(target: str, root: Path) -> bool:
    """判斷 target 是否命中 sync-skills.yaml 的 private 清單。

    獨立函式以利測試 monkeypatch，並讓 main() 的判斷順序清楚可讀。
    """
    config = load_sync_skills_config(root / ".claude")
    return target in config.get("private", [])


def main() -> int:
    logger = setup_hook_logging("skill-sync-push-residue-gate-hook")

    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning("無法解析 stdin（%s），放行", exc)
        return 0

    command = payload.get("tool_input", {}).get("command", "")
    if not command or "skill-sync" not in command:
        return 0

    try:
        targets = parse_push_targets(command, logger)
    except Exception as exc:  # 解析失敗不放行 private：退回 regex 判定
        logger.error("命令解析失敗，改以 regex 判定推送：%s", exc, exc_info=True)
        sys.stderr.write(f"[Skill Residue Gate] 命令解析失敗（{exc}），改以 regex 判定推送。\n")
        targets = _regex_targets(command)

    for target, forced in targets.items():
        exit_code = _guarded_check_push(target, forced, logger)
        if exit_code:
            return exit_code
    return 0


def _guarded_check_push(target: str, forced: bool, logger) -> int:
    # 已確認是 skill-sync push：判定本身失敗時落在阻擋側。
    # push 到 canonical 屬對外發佈，consumer 可能在修正前取走殘留，放行後無法收回。
    # 不在 run_hook_safely 宣告整支 fail-closed：本 hook 對每個 Bash 命令都執行，
    # 整支 fail-closed 會讓模組層故障擋下所有 Bash；只在 push 命令內收緊。
    try:
        return _check_push(target, forced, logger)
    except Exception as exc:  # 例外不吞：寫日誌與 stderr 後阻擋
        logger.error("push %s 判定失敗，保守阻擋：%s", target, exc, exc_info=True)
        sys.stderr.write(
            f"\n[Skill Residue Gate] 阻擋 push '{target}'：殘留檢查本身失敗（{exc}）。\n"
            "push 到 canonical 後無法收回，判定失敗時不放行。\n"
            "請先排除錯誤（日誌：.claude/hook-logs/skill-sync-push-residue-gate-hook/），\n"
            "或確知無妨時於 push 命令加 --force 旁路殘留檢查。\n"
        )
        return 2


def _check_push(target: str, forced: bool, logger) -> int:
    """對已確認的 push 目標執行 private 與殘留檢查。回傳 exit code。"""
    root = project_root()

    # private 守衛先於 --force 判斷：無條件 deny，不讀取該旗標（見檔頭裁示）。
    if is_private_skill(target, root):
        logger.warning("阻擋 push %s：private skill，設計上不推送任何遠端", target)
        sys.stderr.write(
            f"\n[Skill Residue Gate] 阻擋 push '{target}'：此 skill 為專案特化 private "
            "skill，設計上不推送至任何遠端（.claude/sync-skills.yaml 的 private 清單）。\n"
            "此檢查不接受 --force 旁路。若確實要推送，須先從 sync-skills.yaml 的 private\n"
            "清單移除該 skill，而非在單次呼叫加旗標繞過。\n"
        )
        return 2

    if forced:
        logger.info("push %s 帶 --force，略過殘留檢查", target)
        return 0

    skill_dir = root / ".claude" / "skills" / target
    if not skill_dir.is_dir():
        return 0

    findings = blocking_only({target: scan_skill(skill_dir, root)})
    if not findings:
        logger.info("push %s 殘留檢查通過", target)
        return 0

    total = sum(len(v) for v in findings.values())
    logger.warning("阻擋 push %s：%d 項殘留", target, total)

    sys.stderr.write(
        f"\n[Skill Residue Gate] 阻擋 push '{target}'：{total} 項引用指向本專案不存在的檔案\n\n"
    )
    for line in format_report(findings):
        sys.stderr.write(line + "\n")
    sys.stderr.write(
        "\n這些內容推上 canonical 後會被其他 consumer 取走，把讀者導向不存在的檔案。\n"
        "處理方式擇一：\n"
        "  1. 修正引用，或改為不指名具體路徑的描述性敘述\n"
        f"  2. {EXEMPT_HINT}\n"
        "  3. 確知無妨時，於 push 命令加 --force 旁路\n"
    )
    return 2


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "skill-sync-push-residue-gate-hook"))
