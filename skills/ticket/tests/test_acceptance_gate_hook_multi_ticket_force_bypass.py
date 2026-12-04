"""acceptance-gate 多票命令不遮蔽父票 --force 旁路提示（3.7.0-W1-198）。

命令「complete 子 ; complete 父 --force」時 main() 逐張檢查，修正前只輸出首張
（子票）的結果，父票的旁路清單不進 additionalContext。正向對照：單張父 --force
照舊顯示；無 --force 的多票命令不出現旁路提示（E1／E2）。
"""
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

PARENT = "0.0.0-W1-920"
CHILD = PARENT + ".1"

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
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_mtf", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path):
    root = (tmp_path / "repo").resolve()
    tickets = root / "docs" / "work-logs" / "v0.0.0" / "tickets"
    tickets.mkdir(parents=True)
    (root / "CLAUDE.md").write_text("x", encoding="utf-8")
    (tickets / f"{PARENT}.md").write_text(
        PARENT_BODY.format(pid=PARENT, cid=CHILD), encoding="utf-8"
    )
    (tickets / f"{CHILD}.md").write_text(CHILD_BODY.format(cid=CHILD), encoding="utf-8")
    return root


def _run_main(root, command, capsys):
    module = _load()
    payload = {"tool_name": "Bash", "cwd": str(root), "tool_input": {"command": command}}
    with patch.object(module, "read_json_from_stdin", return_value=payload), \
         patch.object(module, "get_project_root", return_value=root), \
         patch.object(module, "get_shared_state_root", return_value=root), \
         patch.object(module, "_route_by_command_scope", return_value=None), \
         patch.object(module, "save_check_log"):
        try:
            module.main()
        except SystemExit:
            pass
    out = capsys.readouterr().out
    return json.loads(out)["hookSpecificOutput"].get("additionalContext", "")


def test_multi_ticket_force_bypass_listed(root, capsys):
    """修正前為紅：子票先出結果，父票旁路清單不出現。"""
    context = _run_main(
        root, f"ticket track complete {CHILD} ; ticket track complete {PARENT} --force", capsys
    )
    assert "complete --force 旁路 children" in context, context
    assert PARENT in context


def test_single_parent_force_still_listed(root, capsys):
    """正向對照：單張父 --force 照舊顯示旁路清單。"""
    context = _run_main(root, f"ticket track complete {PARENT} --force", capsys)
    assert "complete --force 旁路 children" in context, context
    assert CHILD in context


def test_multi_ticket_without_force_has_no_bypass_note(root, capsys):
    """正向對照：多票命令無 --force 時不應出現旁路提示。"""
    context = _run_main(
        root, f"ticket track complete {CHILD} ; ticket track complete {PARENT}", capsys
    )
    assert "complete --force 旁路 children" not in context, context
