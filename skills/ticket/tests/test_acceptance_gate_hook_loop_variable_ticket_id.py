"""acceptance-gate 對票號後接 shell 展開的 complete 命令不截成父票（3.9.0-W1-434）。

for 迴圈內 `complete <父票>.$i` 無法靜態判定實際票號；舊行為在 `.` 前截斷成
父票 ID，以父票專屬的 children 檢查誤擋。修正後票號緊接展開符號即阻擋並提示
改寫為字面 ID；字面父票仍照 children 檢查。
"""
import importlib.util
import json
import logging
from pathlib import Path

import pytest

PARENT = "0.0.0-W1-920"
CHILD = PARENT + ".1"
LOG = logging.getLogger("test-w1-434")

PARENT_BODY = """---
id: {pid}
title: parent
type: IMP
status: in_progress
version: 0.0.0
priority: P2
children: [{cid}]
acceptance:
- '[x] a'
---

## Solution

x
"""

CHILD_BODY = """---
id: {cid}
title: child
type: IMP
status: in_progress
version: 0.0.0
children: []
---

# Body
"""


def _load():
    path = Path(__file__).resolve().parents[1] / "hooks" / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_w434", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path):
    r = (tmp_path / "repo").resolve()
    tickets = r / "docs" / "work-logs" / "v0.0.0" / "tickets"
    tickets.mkdir(parents=True)
    (r / "CLAUDE.md").write_text("x", encoding="utf-8")
    (tickets / f"{PARENT}.md").write_text(
        PARENT_BODY.format(pid=PARENT, cid=CHILD), encoding="utf-8"
    )
    (tickets / f"{CHILD}.md").write_text(CHILD_BODY.format(cid=CHILD), encoding="utf-8")
    return r


@pytest.mark.parametrize(
    "suffix",
    ["$i", "${i}", "$(echo $i)", "`echo $i`"],
)
def test_expanded_child_id_blocked_with_rewrite_hint(suffix, capsys):
    """修正前為紅：回傳 [父票]，之後以 children 檢查擋；修正後 deny 並提示字面 ID。"""
    module = _load()
    command = "for i in 1 2 3; do ticket track complete " + PARENT + "." + suffix + "; done"

    with pytest.raises(SystemExit) as exc:
        module._extract_ticket_ids_or_skip("Bash", command, LOG)

    assert exc.value.code == module.EXIT_BLOCK
    out = json.loads(capsys.readouterr().out)
    context = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "字面票號" in context


def test_literal_child_id_not_blocked_by_expansion_guard(capsys):
    """對照：字面子票照常提取，不觸發展開阻擋。"""
    module = _load()
    ids = module._extract_ticket_ids_or_skip(
        "Bash", f"ticket track complete {CHILD}", LOG
    )
    assert ids == [CHILD]


def test_quoted_why_text_with_dollar_not_blocked(capsys):
    """單引號內的 $ 不展開，不誤判。"""
    module = _load()
    assert module._find_expanded_ticket_id(
        f"ticket track complete {CHILD} --why '{PARENT}.$i 說明'"
    ) is None


def test_literal_parent_with_open_children_still_blocked(root):
    """正向對照：字面 complete 父票且子票未完成，仍被 children 檢查擋下。"""
    module = _load()
    result = module.check_acceptance_status(
        PARENT, root, LOG, f"ticket track complete {PARENT}"
    )
    assert result.should_block is True
    assert result.block_source == "children"
