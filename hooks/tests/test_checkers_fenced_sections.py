"""結案 checker 的章節擷取認得 code fence：fence 內的 H2 不截斷章節。

每個 checker 一組「必要內容在含 H2 的 fence 之後」與一組「真正缺少」對照。
"""

import logging
import sys
from pathlib import Path

_hooks_dir = Path(__file__).parent.parent
if str(_hooks_dir) not in sys.path:
    sys.path.insert(0, str(_hooks_dir))

from acceptance_checkers import ana_spawn_consistency_checker as ana
from acceptance_checkers import hook_protection_acceptance_checker as hp
from acceptance_checkers import multi_view_checker as mv
from acceptance_checkers import phase4_review_checker as p4
from acceptance_checkers import self_check_visibility_checker as sc

_LOG = logging.getLogger("test_checkers_fenced_sections")
_LOG.addHandler(logging.NullHandler())

_FENCE = "```markdown\n## 範例標題\n範例內文\n```\n"


def _ticket(section: str, after_fence: str) -> str:
    return (
        "---\nid: test\ntype: IMP\n---\n\n"
        "## %s\n\n%s\n%s\n## Completion Info\n" % (section, _FENCE, after_fence)
    )


def test_self_check_found_after_fence():
    content = _ticket("Solution", "### 自檢結果\n- [x] 已檢視")
    assert sc.check_self_check_visibility(content, "IMP", _LOG) is None
    assert sc.solution_has_self_check_subsection(content) is True


def test_self_check_still_missing():
    content = _ticket("Solution", "只有摘要")
    assert sc.check_self_check_visibility(content, "IMP", _LOG) is not None


def test_phase4_evidence_found_after_fence():
    content = _ticket("Solution", "Phase 4 重構評估：無需重構")
    assert p4.check_phase4_review_evidence(content, "IMP", _LOG) is None


def test_phase4_evidence_still_missing():
    content = _ticket("Solution", "只有摘要")
    assert p4.check_phase4_review_evidence(content, "IMP", _LOG) is not None


def test_multi_view_status_found_after_fence(tmp_path):
    content = _ticket("Solution", "multi_view_status: n_a\nreason: 單一事實查證")
    result = mv.check_multi_view_status(content, {"type": "ANA", "id": "t"}, tmp_path, _LOG)
    assert result == (False, None)


def test_multi_view_status_still_missing(tmp_path):
    content = _ticket("Solution", "只有摘要")
    _, message = mv.check_multi_view_status(content, {"type": "ANA", "id": "t"}, tmp_path, _LOG)
    assert message is not None


_PLAN = "| 項 | 型別 | 優先級 | 項目 |\n|---|---|---|---|\n| 1 | IMP | P2 | 落地 A |\n"


def test_ana_spawn_exemption_found_after_fence():
    content = (
        "---\nid: test\ntype: ANA\n---\n\n## Solution\n\n%s\n%s\n"
        "無需建 ticket：已由既有票涵蓋\n" % (_PLAN, _FENCE)
    )
    blocked, _ = ana.check_ana_spawn_consistency(content, {"type": "ANA", "id": "test"}, _LOG)
    assert blocked is False


def test_ana_spawn_planning_after_fence_still_needs_ticket():
    content = _ticket("Solution", _PLAN)
    blocked, _ = ana.check_ana_spawn_consistency(content, {"type": "ANA", "id": "test"}, _LOG)
    assert blocked is True


_INVENTORY = (
    "| 產生路徑 | 是否覆蓋 | 未覆蓋原因 |\n|---|---|---|\n| Edit 寫入 | 是 | |\n"
)


def _hook_frontmatter() -> dict:
    return {
        "id": "test",
        "type": "IMP",
        "where": {"files": [".claude/hooks/x-hook.py"]},
        "acceptance": ["[ ] 本 session 實地觸發", "[ ] liveness 確認", "[ ] fail-open"],
        "how": {"strategy": ""},
    }


def test_hook_protection_inventory_found_after_fence():
    content = _ticket("Solution", _INVENTORY)
    blocked, message = hp.check_hook_protection_acceptance(_hook_frontmatter(), _LOG, content)
    assert blocked is False, message


def test_hook_protection_inventory_still_missing():
    content = _ticket("Solution", "只有摘要")
    blocked, _ = hp.check_hook_protection_acceptance(_hook_frontmatter(), _LOG, content)
    assert blocked is True


def test_hook_protection_evidence_section_found_after_fence():
    content = _ticket("Test Results", "hook-logs/x-hook/x.log 觸發")
    assert "hook-logs/x-hook" in hp._extract_section(content, "Test Results")


def test_hook_protection_evidence_section_absent():
    content = _ticket("Solution", "只有摘要")
    assert hp._extract_section(content, "Test Results") == ""
