"""框架角色判定：專案是主控方（master）、consumer，或判讀不了（unknown）。

唯一判準是專案根 `CLAUDE.md` 的第一行逐字等於 `MASTER_ROLE_MARKER`。
散文宣告不決定角色：引述、條件句都會命中文字比對，把 consumer 誤判為主控方。
角色定義見 `.claude/skills/framework-issue/references/escalation-flow.md`
〈角色：主控方與 consumer〉。

命令列：`python3 .claude/lib/framework_role.py [專案根]`，省略時取目前工作目錄；
印出一行判定，結束碼 0（判定結果看輸出，不看結束碼）。
"""

import re
import sys
from pathlib import Path

MASTER_ROLE_MARKER = "<!-- claude-framework-role: master -->"

# 只用來提示「有散文宣告但缺標記」，不參與判定
_MASTER_DECLARATION_RE = re.compile(r"本\s*(?:repo|專案)\s*(?:是|為)\s*框架(?:的)?\s*主控方")
MISSING_MARKER_HINT = (
    "偵測到主控方散文宣告但第一行缺標記，確為主控方請在 CLAUDE.md 第一行加上標記"
)


def detect_pusher_role(project_root: Path) -> tuple[str, str]:
    """傳回 (role, 說明)；role 為 master / consumer / unknown（缺檔或非 UTF-8）。"""
    claude_md = project_root / "CLAUDE.md"
    try:
        text = claude_md.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return "unknown", f"無法讀取 {claude_md}（{exc}），判讀不了角色"
    first_line = text.removeprefix("\ufeff").split("\n", 1)[0].rstrip()
    if first_line == MASTER_ROLE_MARKER:
        return "master", "CLAUDE.md 第一行是主控方標記"
    reason = "CLAUDE.md 第一行不是主控方標記"
    if _MASTER_DECLARATION_RE.search(text):
        reason += f"；{MISSING_MARKER_HINT}"
    return "consumer", reason


def format_role(role: str, reason: str) -> str:
    return f"推送者角色判定: {role}（{reason}）"


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()
    print(format_role(*detect_pusher_role(root)))
