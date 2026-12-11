"""acceptance-gate-hook：IMP 缺 Phase 4 審查證據且無豁免行時 complete 被擋。

正向對照：缺證據無豁免 -> should_block；三類豁免各放行一則；豁免理由空白仍擋；
同鏈 append-log 補寫仍抑制（讀檔滯後，不擋）。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_TICKET_ID = "0.0.0-W1-996"


def _load_hook_module():
    hook_path = Path(__file__).resolve().parents[1] / "hooks" / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_p4_block", hook_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeLogger:
    def info(self, *a, **k):
        pass

    debug = warning = error = info


def _write_ticket(tmp_path: Path, solution: str) -> None:
    ticket_dir = tmp_path / "docs" / "work-logs" / "v0.0.0" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)
    (ticket_dir / f"{_TICKET_ID}.md").write_text(
        f"---\nid: {_TICKET_ID}\ntitle: dummy\ntype: IMP\nstatus: in_progress\n"
        f"children: []\n---\n\n## Solution\n\n{solution}\n\n## Test Results\n通過。\n",
        encoding="utf-8",
    )


def _check(tmp_path, solution, command=None):
    module = _load_hook_module()
    _write_ticket(tmp_path, solution)
    command = command or f"ticket track complete {_TICKET_ID}"
    return module, module.check_acceptance_status(
        _TICKET_ID, tmp_path, _FakeLogger(), command=command
    )


def test_missing_evidence_no_exemption_blocks(tmp_path):
    module, result = _check(tmp_path, "### 修復摘要\n做了 X。")
    assert result.should_block is True
    assert result.block_source == "phase4_review"
    assert "Phase 4" in module.describe_block_reason(result)
    output = module.generate_hook_output(_TICKET_ID, result, tmp_path, _FakeLogger())
    assert output["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize(
    "line",
    [
        "Phase 4 審查豁免：純文件或設定：只改 md 文字",
        "Phase 4 審查豁免：單行修正且無邏輯分支：常數改值",
        "Phase 4 審查豁免：審查已於父票或同批審查票完成：3.9.0-W1-464.2 已審",
    ],
)
def test_exemption_categories_pass(tmp_path, line):
    _, result = _check(tmp_path, f"### 修復摘要\n做了 X。\n{line}")
    assert result.should_block is False
    assert result.phase4_review_warning is None


def test_blank_reason_exemption_still_blocks(tmp_path):
    _, result = _check(tmp_path, "做了 X。\nPhase 4 審查豁免：純文件或設定：")
    assert result.should_block is True
    assert result.block_source == "phase4_review"


def test_evidence_present_does_not_block(tmp_path):
    _, result = _check(tmp_path, "### 並行評估\n結論：通過")
    assert result.should_block is False


def test_chained_append_log_not_blocked(tmp_path):
    cmd = (
        f'ticket track append-log {_TICKET_ID} --section "Solution" '
        f'"### Phase 4 評估\\n- 重構需要：否" && ticket track complete {_TICKET_ID}'
    )
    _, result = _check(tmp_path, "做了 X。", command=cmd)
    assert result.should_block is False


def test_force_does_not_bypass_phase4_block(tmp_path):
    _, result = _check(
        tmp_path, "做了 X。", command=f"ticket track complete {_TICKET_ID} --force"
    )
    assert result.should_block is True
