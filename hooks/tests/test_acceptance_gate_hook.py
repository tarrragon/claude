"""
Acceptance Gate Hook - 父 Ticket complete 前置 block 檢查測試

對應 Ticket 0.18.0-W10-036.2 AC 5：
測試覆蓋四情境：
  (1) 父有子未完成 block
  (2) 父有子全完成 pass
  (3) 父無子 pass
  (4) 孫層未完成 block（遞迴檢查）

測試目標：驗證 `check_children_completed_from_frontmatter` 正確處理
父子遞迴檢查，並將「任一後代未 completed/closed」視為 block 條件。
"""

import sys
import logging
from pathlib import Path

import pytest

# 將 .claude/hooks 加入 sys.path，讓測試能 import acceptance_checkers
_hooks_dir = Path(__file__).parent.parent
# W10-092: 部分 ticket-skill hook 已遷至 .claude/skills/ticket/hooks/
ticket_skill_hooks_path = _hooks_dir.parent / "skills" / "ticket" / "hooks"
if str(_hooks_dir) not in sys.path:
    sys.path.insert(0, str(_hooks_dir))

from lib import parse_ticket_frontmatter
from acceptance_checkers.children_checker import (
    check_children_completed_from_frontmatter,
)


# ----------------------------------------------------------------------------
# 測試工具
# ----------------------------------------------------------------------------

def _write_ticket(
    project_dir: Path,
    ticket_id: str,
    status: str,
    children: list = None,
    title: str = None,
) -> Path:
    """建立一個最小可解析的 Ticket 檔案。

    Ticket 目錄結構遵循 find_ticket_file 的預期：
        docs/work-logs/v{version}/tickets/{ticket_id}.md

    ticket_id 格式：{major}.{minor}.{patch}-W{wave}-{seq}
    """
    version_part = ticket_id.split("-W")[0]  # e.g. "0.18.0"
    ticket_dir = project_dir / "docs" / "work-logs" / f"v{version_part}" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)

    if children:
        # 使用 inline list 格式，因 parse_ticket_frontmatter 對列 0 `- item` 不會展開，
        # 但能保留 inline `[a, b]` 為原始字串，由 extract_children_from_frontmatter 解析。
        children_block = "children: [" + ", ".join(children) + "]"
    else:
        children_block = "children: []"

    content = f"""---
id: {ticket_id}
title: {title or ticket_id}
type: IMP
status: {status}
version: {version_part}
{children_block}
---

# Body

"""
    ticket_file = ticket_dir / f"{ticket_id}.md"
    ticket_file.write_text(content, encoding="utf-8")
    return ticket_file


@pytest.fixture
def logger():
    """靜音 logger，避免汙染測試輸出。"""
    log = logging.getLogger("test-acceptance-gate")
    log.addHandler(logging.NullHandler())
    log.setLevel(logging.CRITICAL)
    return log


@pytest.fixture
def project_dir(tmp_path):
    """以 tmp_path 作為專案根目錄。"""
    return tmp_path


# ----------------------------------------------------------------------------
# 情境 1：父有子未完成 → block (exit 2)
# ----------------------------------------------------------------------------

def test_parent_with_pending_child_should_block(project_dir, logger):
    """
    情境 1：父有子未完成（pending），必須 block。

    對應 AC 2：任一子 Ticket 非 completed/closed → exit 2 (block)
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-900",
        status="in_progress",
        children=["0.18.0-W10-900.1"],
    )
    _write_ticket(project_dir, "0.18.0-W10-900.1", status="pending")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-900", logger
    )

    assert should_block is True, "父有 pending 子任務時必須 block"
    assert error_msg is not None
    assert "0.18.0-W10-900.1" in error_msg, "錯誤訊息必須列出未完成子 ID（AC 3）"


def test_parent_with_in_progress_child_should_block(project_dir, logger):
    """子狀態為 in_progress 也應 block。"""
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-901",
        status="in_progress",
        children=["0.18.0-W10-901.1"],
    )
    _write_ticket(project_dir, "0.18.0-W10-901.1", status="in_progress")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-901", logger
    )
    assert should_block is True
    assert "0.18.0-W10-901.1" in error_msg


# ----------------------------------------------------------------------------
# 情境 2：父有子全完成 → pass (exit 0)
# ----------------------------------------------------------------------------

def test_parent_with_all_completed_children_should_pass(project_dir, logger):
    """
    情境 2：父的所有子任務皆為 completed，必須 pass。
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-902",
        status="in_progress",
        children=["0.18.0-W10-902.1", "0.18.0-W10-902.2"],
    )
    _write_ticket(project_dir, "0.18.0-W10-902.1", status="completed")
    _write_ticket(project_dir, "0.18.0-W10-902.2", status="completed")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-902", logger
    )

    assert should_block is False, "所有子任務 completed 時必須 pass"
    assert error_msg is None


def test_parent_with_closed_children_should_pass(project_dir, logger):
    """
    closed 狀態等同 completed，應視為終止狀態（AC 2 規格：completed/closed）。
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-903",
        status="in_progress",
        children=["0.18.0-W10-903.1"],
    )
    _write_ticket(project_dir, "0.18.0-W10-903.1", status="closed")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-903", logger
    )

    assert should_block is False, "closed 應被視為終止狀態，不阻擋 complete"


# ----------------------------------------------------------------------------
# 情境 3：父無子任務 → pass (exit 0)
# ----------------------------------------------------------------------------

def test_parent_without_children_should_pass(project_dir, logger):
    """
    情境 3：父沒有任何子任務，必須 pass。
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-904",
        status="in_progress",
        children=None,
    )

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-904", logger
    )

    assert should_block is False
    assert error_msg is None


# ----------------------------------------------------------------------------
# 情境 4：孫層未完成 → block（遞迴檢查）
# ----------------------------------------------------------------------------

def test_grandchild_pending_should_block(project_dir, logger):
    """
    情境 4：子已 completed，但孫 pending，仍需 block（遞迴檢查，AC 1）。

    結構：
        parent (complete 嘗試中)
          └─ child.1 (completed)
                └─ grandchild.1.1 (pending)  ← 未完成的孫

    父責任是「分析問題被解決」，若孫層尚未落實，父的責任鏈未完成。
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-905",
        status="in_progress",
        children=["0.18.0-W10-905.1"],
    )
    _write_ticket(
        project_dir,
        "0.18.0-W10-905.1",
        status="completed",
        children=["0.18.0-W10-905.1.1"],
    )
    _write_ticket(project_dir, "0.18.0-W10-905.1.1", status="pending")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-905", logger
    )

    assert should_block is True, "孫層未完成時父必須 block（遞迴檢查）"
    assert error_msg is not None
    assert "0.18.0-W10-905.1.1" in error_msg, "錯誤訊息必須指出實際未完成的後代 ID"


def test_grandchild_all_completed_should_pass(project_dir, logger):
    """
    子和孫全部 completed → pass（遞迴檢查正面案例）。
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-906",
        status="in_progress",
        children=["0.18.0-W10-906.1"],
    )
    _write_ticket(
        project_dir,
        "0.18.0-W10-906.1",
        status="completed",
        children=["0.18.0-W10-906.1.1"],
    )
    _write_ticket(project_dir, "0.18.0-W10-906.1.1", status="completed")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-906", logger
    )

    assert should_block is False
    assert error_msg is None


# ----------------------------------------------------------------------------
# 情境 5：非終止狀態（blocked / failed / unknown）→ block
#
# TERMINAL_STATUSES = {"completed", "closed"}。所有其他狀態（含自訂狀態）
# 均視為未完成，必須 block。
# 對應 W10-039.3 bay 審查發現：未覆蓋 blocked/failed/unknown 分支。
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("non_terminal_status", ["blocked", "failed", "unknown"])
def test_child_with_non_terminal_status_should_block(
    project_dir, logger, non_terminal_status
):
    """子任務為 blocked/failed/unknown（非 completed/closed）時必須 block。

    這三種狀態在 TERMINAL_STATUSES 之外，守門機制應一致判為未完成。
    """
    parent_id = f"0.18.0-W10-910-{non_terminal_status}"
    child_id = f"{parent_id}.1"
    parent_file = _write_ticket(
        project_dir, parent_id, status="in_progress", children=[child_id]
    )
    _write_ticket(project_dir, child_id, status=non_terminal_status)

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, parent_id, logger
    )

    assert should_block is True, f"status={non_terminal_status} 必須被視為未完成"
    assert child_id in error_msg
    assert non_terminal_status in error_msg, "錯誤訊息應列出實際狀態值"


# ----------------------------------------------------------------------------
# 情境 6：循環引用 → visited 防止無限遞迴
#
# 結構：A.children=[B], B.children=[A]（互相引用）
# 預期：呼叫端以 visited={root} 初始化，遞迴至 B 時 B 已 visit、再訪 A 被 visited
# 阻擋，不會 stack overflow。
# 對應 W10-039.3 bay 審查發現：未測 visited 機制。
# ----------------------------------------------------------------------------

def test_circular_reference_does_not_infinite_loop(project_dir, logger):
    """A→B→A 循環時，visited 機制必須阻止無限遞迴。

    _collect_incomplete_descendants 在訪問前檢查 visited，已訪問的 ID 會被跳過。
    check_children_completed_from_frontmatter 呼叫時以 visited={ticket_id} 初始化，
    因此即便子任務反向引用父，也不會重入父節點。
    """
    # 建立父 A，含子 B
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-920",
        status="in_progress",
        children=["0.18.0-W10-920.B"],
    )
    # 建立子 B，反向引用父 A（循環）
    _write_ticket(
        project_dir,
        "0.18.0-W10-920.B",
        status="completed",
        children=["0.18.0-W10-920"],
    )

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))

    # 若 visited 機制失效，此呼叫會 stack overflow 或超時
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-920", logger
    )

    # B 已 completed 且透過 visited 不會重入 A → pass
    assert should_block is False, "循環中所有可達節點皆 completed，應 pass"
    assert error_msg is None


def test_circular_reference_with_incomplete_descendant_still_reports(
    project_dir, logger
):
    """循環引用中仍有未完成節點時，錯誤訊息必須正確列出未完成者。

    結構：
        parent (X) → child (Y, pending) → grandchild (X, 循環回父)
    即便有循環，Y 為 pending 仍應被報告，visited 只防重訪不影響偵測。
    """
    parent_id = "0.18.0-W10-921"
    child_id = "0.18.0-W10-921.Y"

    parent_file = _write_ticket(
        project_dir, parent_id, status="in_progress", children=[child_id]
    )
    _write_ticket(
        project_dir, child_id, status="pending", children=[parent_id]  # 循環
    )

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, parent_id, logger
    )

    assert should_block is True
    assert child_id in error_msg, "未完成的子任務仍須被報告，循環不可掩蓋問題"


# ----------------------------------------------------------------------------
# 情境 7：多分支子樹 → 錯誤訊息列出正確的未完成後代
#
# 結構：
#     parent
#       ├─ A (completed, 無子)
#       └─ B (completed)
#             └─ B.1 (pending)  ← 應被列出
# 對應 W10-039.3 bay 審查發現：未測多分支情境，只測單鏈。
# ----------------------------------------------------------------------------

def test_multi_branch_tree_reports_correct_pending_descendant(project_dir, logger):
    """多分支子樹：一兄弟完整、另一兄弟的孫未完成，錯誤訊息應只列孫。

    驗證 _collect_incomplete_descendants 在遇到已 completed 的中間節點時
    仍會下潛檢查後代，且不會把已 completed 的兄弟誤報為未完成。
    """
    parent_file = _write_ticket(
        project_dir,
        "0.18.0-W10-930",
        status="in_progress",
        children=["0.18.0-W10-930.A", "0.18.0-W10-930.B"],
    )
    # 兄弟 A：completed 且無子
    _write_ticket(project_dir, "0.18.0-W10-930.A", status="completed")
    # 兄弟 B：completed 但有 pending 孫
    _write_ticket(
        project_dir,
        "0.18.0-W10-930.B",
        status="completed",
        children=["0.18.0-W10-930.B.1"],
    )
    _write_ticket(project_dir, "0.18.0-W10-930.B.1", status="pending")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-930", logger
    )

    assert should_block is True, "B 的孫 pending，父必須 block"
    assert "0.18.0-W10-930.B.1" in error_msg, "未完成的孫必須被列出"
    # A 和 B 本身都 completed，不應被列為未完成
    assert "0.18.0-W10-930.A" not in error_msg, "completed 兄弟不應被誤報"
    # B 本身 completed 不應列出（但 B.1 含 B 前綴，需用更嚴格斷言）
    # 改檢查：錯誤訊息應只含 B.1 這一條未完成項目
    pending_lines = [
        line for line in error_msg.splitlines() if "status:" in line
    ]
    assert len(pending_lines) == 1, (
        f"應只報告一個未完成後代，實際: {pending_lines}"
    )


# ----------------------------------------------------------------------------
# 情境 8：Fallback parser 路徑覆蓋
#
# _extract_children_robust 先走 extract_children_from_frontmatter（dict 型）
# 失敗後降級到 _read_children_from_file（原始文字掃描）。
# 兩條路徑都需測試。
# 對應 W10-039.3 bay 審查發現：未測 fallback 路徑。
# ----------------------------------------------------------------------------

def _write_raw_ticket(
    project_dir: Path, ticket_id: str, frontmatter_text: str
) -> Path:
    """以原始 frontmatter 文字建立 Ticket（繞過 _write_ticket helper 限制）。

    用於測試 fallback parser 路徑：需要建構 hook_utils parser 解析失敗
    但原始文字可抽取的 frontmatter（例如 block-style 列表）。
    """
    version_part = ticket_id.split("-W")[0]
    ticket_dir = project_dir / "docs" / "work-logs" / f"v{version_part}" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)
    content = f"---\n{frontmatter_text}\n---\n\n# Body\n"
    ticket_file = ticket_dir / f"{ticket_id}.md"
    ticket_file.write_text(content, encoding="utf-8")
    return ticket_file


def test_fallback_parser_handles_block_style_children_list(project_dir, logger):
    """block-style YAML 列表（`children:\\n- id`）走 fallback 仍能抽取 children。

    hook_utils parse_ticket_frontmatter 對頂層列表可能返回空字串，
    _read_children_from_file 負責直接掃描原始 frontmatter 文字。
    若此 fallback 失效，block-style 列表的子任務會被視為「無子」而錯誤 pass。
    """
    parent_file = _write_raw_ticket(
        project_dir,
        "0.18.0-W10-940",
        frontmatter_text=(
            "id: 0.18.0-W10-940\n"
            "title: parent\n"
            "type: IMP\n"
            "status: in_progress\n"
            "version: 0.18.0\n"
            "children:\n"
            "- 0.18.0-W10-940.1\n"
            "- 0.18.0-W10-940.2\n"
        ),
    )
    _write_ticket(project_dir, "0.18.0-W10-940.1", status="completed")
    _write_ticket(project_dir, "0.18.0-W10-940.2", status="pending")

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-940", logger
    )

    assert should_block is True, (
        "block-style 列表的子任務必須被抽取，fallback 路徑不可漏偵"
    )
    assert "0.18.0-W10-940.2" in error_msg
    assert "0.18.0-W10-940.1" not in error_msg, "completed 子任務不應被列出"


# ----------------------------------------------------------------------------
# 情境 9：ANA 雙路徑收斂（W17-120.2 / PC-091）
#
# 背景：W17-120.1 在規則層落地 PC-091 路線——ANA 落地統一用 children
# （`--parent <ANA-ID>`），spawned_tickets 對 ANA 重定位為「弱 metadata」，
# 不再阻擋父 complete。本 ticket 在 hook 層收斂雙路徑：ana_spawned_checker
# 退場、children_checker 成為 ANA complete 阻擋的唯一判斷者。
#
# 4 個 case 對應 ticket Problem Analysis 的「必加回歸測試」表：
#   (a) ANA 無 children + 空 spawned → 不阻擋（warning 由 ana_missing 警告層處理）
#   (b) ANA 有 children 全 terminal → pass
#   (c) ANA 有 children 部分 pending → block
#   (d) **行為翻轉核心**：ANA 有 spawned（非空）但無 children → 不阻擋
# ----------------------------------------------------------------------------

def _write_ana_ticket(
    project_dir: Path,
    ticket_id: str,
    status: str = "in_progress",
    children: list = None,
    spawned: list = None,
    title: str = None,
) -> Path:
    """建立 ANA 類型 Ticket（含 children / spawned_tickets 欄位）。"""
    version_part = ticket_id.split("-W")[0]
    ticket_dir = project_dir / "docs" / "work-logs" / f"v{version_part}" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)

    if children:
        children_block = "children: [" + ", ".join(children) + "]"
    else:
        children_block = "children: []"

    if spawned:
        spawned_block = "spawned_tickets: [" + ", ".join(spawned) + "]"
    else:
        spawned_block = "spawned_tickets: []"

    content = f"""---
id: {ticket_id}
title: {title or ticket_id}
type: ANA
status: {status}
version: {version_part}
{children_block}
{spawned_block}
---

# Body
"""
    ticket_file = ticket_dir / f"{ticket_id}.md"
    ticket_file.write_text(content, encoding="utf-8")
    return ticket_file


def _check_ana_via_orchestrator(project_dir: Path, ticket_id: str, logger):
    """以 acceptance-gate-hook 主協調函式 check_acceptance_status 驗證 ANA 行為。

    這是行為翻轉的關鍵驗證點：W17-120.2 後 orchestrator 對 ANA spawned
    不再呼叫 check_spawned_tickets_blocking，僅由 children_checker 判斷。
    """
    # 動態 import 避免 module-level 失敗
    import importlib.util
    hook_path = ticket_skill_hooks_path / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook", hook_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check_acceptance_status(ticket_id, project_dir, logger)


def test_ana_no_children_no_spawned_does_not_block(project_dir, logger):
    """Case (a): ANA 無 children + 空 spawned → 不阻擋（僅 missing 警告）。

    PC-091 路線：缺後續 ticket 為提示性警告，不阻擋 complete。
    """
    _write_ana_ticket(
        project_dir,
        "0.18.0-W17-950",
        children=None,
        spawned=None,
    )
    result = _check_ana_via_orchestrator(project_dir, "0.18.0-W17-950", logger)
    assert result.should_block is False, (
        "ANA 無 children + 無 spawned 不應阻擋 complete（PC-091）"
    )


def test_ana_with_all_children_terminal_passes(project_dir, logger):
    """Case (b): ANA 有 children 全 terminal → pass。"""
    _write_ana_ticket(
        project_dir,
        "0.18.0-W17-951",
        children=["0.18.0-W17-951.1", "0.18.0-W17-951.2"],
    )
    _write_ticket(project_dir, "0.18.0-W17-951.1", status="completed")
    _write_ticket(project_dir, "0.18.0-W17-951.2", status="closed")

    result = _check_ana_via_orchestrator(project_dir, "0.18.0-W17-951", logger)
    assert result.should_block is False, "ANA 所有 children 終態時應 pass"


def test_ana_with_pending_child_blocks(project_dir, logger):
    """Case (c): ANA 有 children 部分 pending → block（children_checker 本職）。"""
    _write_ana_ticket(
        project_dir,
        "0.18.0-W17-952",
        children=["0.18.0-W17-952.1", "0.18.0-W17-952.2"],
    )
    _write_ticket(project_dir, "0.18.0-W17-952.1", status="completed")
    _write_ticket(project_dir, "0.18.0-W17-952.2", status="pending")

    result = _check_ana_via_orchestrator(project_dir, "0.18.0-W17-952", logger)
    assert result.should_block is True, "ANA children 有 pending 必須 block"
    assert "0.18.0-W17-952.2" in (result.message or "")


def test_ana_with_spawned_no_children_does_not_block(project_dir, logger):
    """Case (d) 行為翻轉核心：ANA 有 spawned（含 pending）但無 children → 不阻擋。

    與舊行為（W15-003）相反：spawned 不再強制 terminal，重定位為弱 metadata。
    這是 W17-120.2 的核心驗證——確認 ana_spawned_checker 阻擋路徑已退場。
    """
    _write_ana_ticket(
        project_dir,
        "0.18.0-W17-953",
        children=None,
        spawned=["0.18.0-W17-953.S1", "0.18.0-W17-953.S2"],
    )
    # 故意建立 pending 的 spawned ticket：舊行為應 block，新行為不應 block
    _write_ticket(project_dir, "0.18.0-W17-953.S1", status="pending")
    _write_ticket(project_dir, "0.18.0-W17-953.S2", status="in_progress")

    result = _check_ana_via_orchestrator(project_dir, "0.18.0-W17-953", logger)
    assert result.should_block is False, (
        "PC-091 行為翻轉：ANA 有非 terminal spawned 但無 children 時不應阻擋 "
        "(spawned_tickets 對 ANA 為弱 metadata)"
    )


def test_fallback_parser_empty_children_returns_no_descendants(project_dir, logger):
    """parser 返回空 children（無 children 欄位或為 []）時，視為無子任務 → pass。

    確認當 extract_children_from_frontmatter 返回空 list 且 fallback
    _read_children_from_file 亦返回空時，orchestrator 走 pass 分支。
    """
    parent_file = _write_raw_ticket(
        project_dir,
        "0.18.0-W10-941",
        frontmatter_text=(
            "id: 0.18.0-W10-941\n"
            "title: parent-no-children-field\n"
            "type: IMP\n"
            "status: in_progress\n"
            "version: 0.18.0\n"
            # 刻意省略 children 欄位
        ),
    )

    frontmatter = parse_ticket_frontmatter(parent_file.read_text(encoding="utf-8"))
    should_block, error_msg = check_children_completed_from_frontmatter(
        parent_file, frontmatter, project_dir, "0.18.0-W10-941", logger
    )

    assert should_block is False, "無 children 欄位時 fallback 應返回空清單 → pass"
    assert error_msg is None


# ----------------------------------------------------------------------------
# 0.4.1-W2-006：complete gate 讀取滯後檔案狀態的時序誤報修復
#
# 兩起實證（見 0.4.1-W2-006 Problem Analysis / 0.4.1-W1-001 F6）：
#   - 0.4.0-W3-006：git merge 與 ticket track complete 串接於同一命令，
#     gate 警告「acceptance 未全勾選 / execution log 未填寫」但檔案實際已完備
#   - 0.4.1-W1-001：set-acceptance + append-log 補寫後同 Bash 呼叫串接
#     complete，gate 仍報缺
#
# 根因：PreToolUse Hook 在整個 Bash command 字串執行前觸發一次；同鏈中
# complete 之前的 git merge / set-acceptance / append-log 尚未真正執行，
# Hook 讀檔當下必然是執行前（滯後）狀態。
# ----------------------------------------------------------------------------

def _check_via_orchestrator(project_dir: Path, ticket_id: str, logger, command: str):
    """以 acceptance-gate-hook 主協調函式 check_acceptance_status 驗證行為（含 command 參數）。"""
    import importlib.util
    hook_path = ticket_skill_hooks_path / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_w2006", hook_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check_acceptance_status(ticket_id, project_dir, logger, command)


def _write_stale_imp_ticket(project_dir: Path, ticket_id: str) -> Path:
    """建立一個「同鏈寫入前」的滯後狀態 Ticket：acceptance 未勾選、execution log 空殼。

    模擬 git merge / set-acceptance / append-log 尚未真正落地時，
    Hook 讀檔看到的內容。
    """
    version_part = ticket_id.split("-W")[0]
    ticket_dir = project_dir / "docs" / "work-logs" / f"v{version_part}" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)
    content = f"""---
id: {ticket_id}
title: stale-state-ticket
type: IMP
status: in_progress
version: {version_part}
children: []
acceptance:
- '[ ] 待驗收項目'
---

# Execution Log

## Solution
<!-- To be filled by executing agent -->

## Test Results
<!-- To be filled by executing agent -->
"""
    ticket_file = ticket_dir / f"{ticket_id}.md"
    ticket_file.write_text(content, encoding="utf-8")
    return ticket_file


_HANDOVER_NOTE = "[INFO] 結案檢查由 CLI 於執行當下判定"


@pytest.fixture(params=[True, False], ids=["cli_has_collector", "cli_without_collector"])
def cli_note(request, tmp_path, monkeypatch):
    """切到 CLI 所在 checkout（含／不含收集器），回傳同鏈時預期的交接說明行。

    check_acceptance_status 在沒有 payload cwd 時以 os.getcwd() 判定。
    """
    checkout = tmp_path / "cli-checkout"
    (checkout / ".git").mkdir(parents=True)
    if request.param:
        marker = checkout / ".claude/hooks/acceptance_checkers/completion_blockers.py"
        marker.parent.mkdir(parents=True)
        marker.write_text("", encoding="utf-8")
    monkeypatch.chdir(checkout)
    return _HANDOVER_NOTE if request.param else None


def test_merge_chained_with_complete_suppresses_false_positive(project_dir, logger, cli_note):
    """0.4.0-W3-006 重現：git merge 與 complete 串接同一命令，不應誤報 acceptance/log 缺失。"""
    ticket_id = "0.18.0-W20-006"
    _write_stale_imp_ticket(project_dir, ticket_id)

    command = f"git merge feat/x && ticket track complete {ticket_id}"
    result = _check_via_orchestrator(project_dir, ticket_id, logger, command)

    assert result.chained_write_detected is True, "應偵測到 git merge 與 complete 同鏈"
    assert result.message is None, "同鏈偵測時應抑制 acceptance 缺失假警告"
    assert result.cli_handover_note == cli_note
    assert result.has_empty_execution_log is False, "同鏈偵測時應抑制 execution log 缺失假警告"


def test_set_acceptance_and_append_log_chained_with_complete_suppresses_false_positive(
    project_dir, logger, cli_note
):
    """0.4.1-W1-001 重現：set-acceptance + append-log 補寫後同 Bash 呼叫串接 complete，不應誤報。"""
    ticket_id = "0.18.0-W20-007"
    _write_stale_imp_ticket(project_dir, ticket_id)

    command = (
        f"ticket track set-acceptance {ticket_id} --all-check --as thyme "
        f"&& ticket track append-log {ticket_id} \"補寫\" --section \"Test Results\" "
        f"&& ticket track complete {ticket_id}"
    )
    result = _check_via_orchestrator(project_dir, ticket_id, logger, command)

    assert result.chained_write_detected is True, "應偵測到 set-acceptance/append-log 與 complete 同鏈"
    assert result.message is None, "同鏈偵測時應抑制 acceptance 缺失假警告"
    assert result.cli_handover_note == cli_note
    assert result.has_empty_execution_log is False, "同鏈偵測時應抑制 execution log 缺失假警告"


def test_standalone_complete_without_chain_still_reports_true_state(project_dir, logger):
    """未串接同鏈寫入操作時，仍應維持原本的真實狀態判定（回歸防護：不可過度抑制）。"""
    ticket_id = "0.18.0-W20-008"
    _write_stale_imp_ticket(project_dir, ticket_id)

    command = f"ticket track complete {ticket_id}"
    result = _check_via_orchestrator(project_dir, ticket_id, logger, command)

    assert result.chained_write_detected is False, "無同鏈寫入操作時不應誤判為 chained"
    assert result.message is not None, "未串接時應維持真實的 acceptance 缺失警告"
    assert result.has_empty_execution_log is True, "未串接時應維持真實的 execution log 缺失判定"


def test_write_after_complete_in_chain_does_not_trigger_suppression(project_dir, logger):
    """寫入操作出現在 complete 之後（非前段）不影響本次讀檔，不應觸發抑制。"""
    ticket_id = "0.18.0-W20-009"
    _write_stale_imp_ticket(project_dir, ticket_id)

    command = f"ticket track complete {ticket_id} && ticket track append-log {ticket_id} \"後續\""
    result = _check_via_orchestrator(project_dir, ticket_id, logger, command)

    assert result.chained_write_detected is False, "寫入操作在 complete 之後不應觸發抑制"


def test_detect_chained_pre_complete_write_helper():
    """detect_chained_pre_complete_write 純函式行為驗證。"""
    import importlib.util
    hook_path = ticket_skill_hooks_path / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location("acceptance_gate_hook_w2006_helper", hook_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.detect_chained_pre_complete_write(
        "git merge feat/x && ticket track complete 0.1.0-W1-001"
    ) is True
    assert module.detect_chained_pre_complete_write(
        "ticket track complete 0.1.0-W1-001"
    ) is False
    assert module.detect_chained_pre_complete_write(
        "ticket track complete 0.1.0-W1-001 && git merge feat/x"
    ) is False
    assert module.detect_chained_pre_complete_write(
        "ticket track set-acceptance 0.1.0-W1-001 --all-check "
        "&& ticket track batch-complete 0.1.0-W1-001"
    ) is True


# ----------------------------------------------------------------------------
# 0.4.0-W1-068.1：complete --force 只旁路 children 步驟，放行並寫稽核紀錄
#
# 成因：CLI 與 track-command.md 承諾 `complete --force` 旁路未完成 children，
# 但 PreToolUse 的 acceptance-gate-hook 在 CLI 之前 deny，且不解析 --force，
# 逃生閥失效。修法只旁路 children 這一步，其餘阻擋照舊。
# ----------------------------------------------------------------------------

# i18n-exempt: 測試比對用的訊息片段，非 user-facing
_MSG_HOOK_PROTECTION = "防護類"
# i18n-exempt: 測試比對用的訊息片段，非 user-facing
_MSG_CHILDREN_BLOCK = "子任務未全部完成"
# i18n-exempt: 測試比對用的訊息片段，非 user-facing
_MSG_ILLEGAL_VALUE = "非法"
# i18n-exempt: 測試比對用的訊息片段，非 user-facing
_MSG_NOT_ANA = "非 ANA，不適用"
# i18n-exempt: 測試比對用的訊息片段，非 user-facing
_MSG_AUDIT = "稽核"
# i18n-exempt: fixture 內容（Spawn 規劃表格為 checker 解析的 schema 字面）
_SPAWN_BODY = (
    "## Solution\n\n### Spawn 規劃\n\n"
    "| # | Type | Priority | title | scope | agent |\n"
    "|---|------|----------|------|------|-------|\n"
    "| 1 | IMP | P1 | fix A | a.py | thyme |\n"
    "| 2 | IMP | P1 | fix B | b.py | thyme |\n\n"
    "## Test Results\n"
)


def _load_gate_module(name: str):
    import importlib.util
    hook_path = ticket_skill_hooks_path / "acceptance-gate-hook.py"
    spec = importlib.util.spec_from_file_location(name, hook_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


@pytest.fixture
def capture_logger():
    """收集所有等級日誌的 logger，用於斷言稽核紀錄。"""
    log = logging.getLogger("test-acceptance-gate-force")
    log.handlers = []
    handler = _ListHandler()
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    log.propagate = False
    log.captured = handler.messages
    return log


def _write_force_ticket(
    project_dir: Path,
    ticket_id: str,
    ticket_type: str = "IMP",
    children: list = None,
    extra_frontmatter: str = "",
    body: str = "# Body\n",
) -> Path:
    version_part = ticket_id.split("-W")[0]
    ticket_dir = project_dir / "docs" / "work-logs" / f"v{version_part}" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)
    children_block = (
        "children: [" + ", ".join(children) + "]" if children else "children: []"
    )
    content = (
        f"---\nid: {ticket_id}\ntitle: force-{ticket_id}\ntype: {ticket_type}\n"
        f"status: in_progress\nversion: {version_part}\n{children_block}\n"
        f"{extra_frontmatter}---\n\n{body}"
    )
    path = ticket_dir / f"{ticket_id}.md"
    path.write_text(content, encoding="utf-8")
    return path


def _force_fixture(project_dir: Path, parent_id: str = "0.18.0-W30-001"):
    child_id = parent_id.rsplit("-", 1)[0] + "-002"
    _write_force_ticket(project_dir, parent_id, children=[child_id])
    _write_ticket(project_dir, child_id, "pending")
    return parent_id, child_id


def test_e1_force_flag_flips_children_block_to_allow(project_dir, logger):
    """E1：同一 fixture，帶 --force 放行、不帶 --force 阻擋，結果必須不同。"""
    parent_id, child_id = _force_fixture(project_dir)

    without_force = _check_via_orchestrator(
        project_dir, parent_id, logger, f"ticket track complete {parent_id}"
    )
    with_force = _check_via_orchestrator(
        project_dir, parent_id, logger, f"ticket track complete {parent_id} --force"
    )

    assert without_force.should_block is True
    assert with_force.should_block is False
    assert without_force.should_block != with_force.should_block
    assert child_id in "\n".join(with_force.force_bypassed_children)


def test_force_bypass_writes_audit_log_with_full_command(project_dir, capture_logger):
    parent_id, child_id = _force_fixture(project_dir, "0.18.0-W30-010")
    command = f"ticket track complete {parent_id} --force"

    _check_via_orchestrator(project_dir, parent_id, capture_logger, command)

    audit = [m for m in capture_logger.captured if "FORCE_BYPASS" in m]
    assert audit, "bypass event must be logged"
    assert command in audit[0], "audit record must carry the full command"
    assert child_id in audit[0]


def test_force_bypass_lists_incomplete_children_in_additional_context(project_dir, logger):
    parent_id, child_id = _force_fixture(project_dir, "0.18.0-W30-020")
    module = _load_gate_module("acceptance_gate_hook_force_ctx")
    result = module.check_acceptance_status(
        parent_id, project_dir, logger, f"ticket track complete {parent_id} --force"
    )

    output = module.generate_hook_output(parent_id, result, project_dir, logger)

    hook_out = output["hookSpecificOutput"]
    assert "permissionDecision" not in hook_out
    assert child_id in hook_out["additionalContext"]
    assert "--force" in hook_out["additionalContext"]


def test_e2_force_only_inside_quotes_does_not_bypass(project_dir, logger):
    """E2：--force 只出現在引號內（如 --why 文字），不觸發旁路。"""
    parent_id, _ = _force_fixture(project_dir, "0.18.0-W30-030")

    for command in (
        f'ticket track complete {parent_id} --why "do not use --force"',
        f"ticket track complete {parent_id} --why '--force'",
    ):
        result = _check_via_orchestrator(project_dir, parent_id, logger, command)
        assert result.should_block is True, command


def test_force_on_other_command_in_chain_does_not_bypass(project_dir, logger):
    """--force 屬於同鏈的其他命令（非 complete 語句）時不旁路。"""
    parent_id, _ = _force_fixture(project_dir, "0.18.0-W30-040")

    result = _check_via_orchestrator(
        project_dir, parent_id, logger,
        f"git push --force && ticket track complete {parent_id}",
    )

    assert result.should_block is True


@pytest.mark.parametrize("template", [
    "(ticket track complete {tid} --force)",
    "(ticket track complete {tid} --force); echo done",
    "cd /x && ticket track complete {tid} --force",
    "ticket track complete {tid} --force | tail -5",
])
def test_force_bypass_recognized_in_chained_and_subshell_forms(project_dir, logger, template):
    parent_id, _ = _force_fixture(project_dir, "0.18.0-W30-050")

    result = _check_via_orchestrator(
        project_dir, parent_id, logger, template.format(tid=parent_id)
    )

    assert result.should_block is False


def test_force_bypass_fail_closed_on_parse_failure(project_dir, logger):
    """命令無法解析（未閉合引號）時 fail-closed：不旁路，維持 deny。"""
    parent_id, _ = _force_fixture(project_dir, "0.18.0-W30-060")

    result = _check_via_orchestrator(
        project_dir, parent_id, logger,
        f"ticket track complete {parent_id} --force --why 'unclosed",
    )

    assert result.should_block is True


def test_force_bypass_fail_closed_when_parser_raises(project_dir, capture_logger, monkeypatch):
    parent_id, _ = _force_fixture(project_dir, "0.18.0-W30-065")
    module = _load_gate_module("acceptance_gate_hook_force_raise")

    def _boom(_command):
        raise RuntimeError("parser exploded")

    monkeypatch.setattr(module, "find_complete_invocations", _boom)
    result = module.check_acceptance_status(
        parent_id, project_dir, capture_logger,
        f"ticket track complete {parent_id} --force",
    )

    assert result.should_block is True
    assert any("parser exploded" in m for m in capture_logger.captured), "parse error must be logged"


def test_force_does_not_bypass_hook_protection(project_dir, logger):
    parent_id = "0.18.0-W30-070"
    child_id = "0.18.0-W30-071"
    _write_force_ticket(
        project_dir, parent_id, children=[child_id],
        extra_frontmatter="where:\n  files:\n  - .claude/hooks/new-guard-hook.py\n",
    )
    _write_ticket(project_dir, child_id, "pending")

    result = _check_via_orchestrator(
        project_dir, parent_id, logger, f"ticket track complete {parent_id} --force"
    )

    assert result.should_block is True
    assert _MSG_HOOK_PROTECTION in (result.message or "")
    assert _MSG_CHILDREN_BLOCK not in (result.message or "")


def test_force_does_not_bypass_ana_spawn_consistency(project_dir, logger):
    """無 children 可旁路時 --force 不影響 spawn 一致性阻擋。

    spawn 落地數含 children，故「children 未完成」與「落地數為 0」不可能
    同時成立；此案驗證 --force 不會順帶旁路 spawn 阻擋。
    """
    ticket_id = "0.18.0-W30-080"
    _write_force_ticket(project_dir, ticket_id, ticket_type="ANA", body=_SPAWN_BODY)

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id} --force"
    )

    assert result.should_block is True
    assert ticket_id in (result.message or "")


def test_force_still_runs_spawn_check_when_children_bypassed(project_dir, logger):
    """旁路 children 後，spawn 一致性檢查仍照常執行（規劃數 > 落地數 → 阻擋）。

    2026-11-12 部分落地由警告升為阻擋；--force 只旁路 children 未完成，
    不旁路 spawn 一致性。
    """
    ticket_id = "0.18.0-W30-085"
    child_id = "0.18.0-W30-086"
    _write_force_ticket(
        project_dir, ticket_id, ticket_type="ANA", children=[child_id], body=_SPAWN_BODY
    )
    _write_ticket(project_dir, child_id, "pending")

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id} --force"
    )

    assert result.should_block is True
    assert result.block_source == "ana_spawn"
    assert "未落地" in (result.message or "")


def test_doc_spawn_planning_without_landing_blocked_by_gate(project_dir, logger):
    """DOC 進入 spawn 一致性檢查（2026-11-12 由 ANA 擴及 DOC）。"""
    ticket_id = "0.18.0-W30-087"
    _write_force_ticket(project_dir, ticket_id, ticket_type="DOC", body=_SPAWN_BODY)

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id}"
    )

    assert result.should_block is True
    assert result.block_source == "ana_spawn"
    assert "DOC Ticket" in (result.message or "")


def test_doc_reverse_lineage_tickets_on_disk_count_as_landing(project_dir, logger):
    """回指本票的票（source_ticket／discovered_during）由 gate 掃描磁碟計入落地。"""
    ticket_id = "0.18.0-W30-088"
    _write_force_ticket(project_dir, ticket_id, ticket_type="DOC", body=_SPAWN_BODY)
    _write_force_ticket(
        project_dir, "0.19.0-W1-001", extra_frontmatter=f"source_ticket: {ticket_id}\n"
    )
    _write_force_ticket(
        project_dir, "0.19.0-W1-002", extra_frontmatter=f"discovered_during: {ticket_id}\n"
    )

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id}"
    )

    assert result.block_source != "ana_spawn"
    assert "spawn 規劃未落地" not in (result.message or "")


def test_illegal_multi_view_status_warns_after_force_bypass(project_dir, logger):
    """值非法已降為警告：--force 旁路 children 後放行，警告仍帶出。"""
    ticket_id = "0.18.0-W30-090"
    child_id = "0.18.0-W30-091"
    body = "## Solution\n\nmulti_view_status: done\nconclusion: ok\n\n## Test Results\n"
    _write_force_ticket(project_dir, ticket_id, ticket_type="ANA", children=[child_id], body=body)
    _write_ticket(project_dir, child_id, "pending")

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id} --force"
    )

    assert result.should_block is False
    assert result.force_bypassed_children
    assert _MSG_ILLEGAL_VALUE in (result.message or "")


def test_illegal_multi_view_status_without_children_is_not_blocked(project_dir, logger):
    """正向對照：無 children、值非法的 ANA 票，complete 放行並輸出值非法警告。"""
    ticket_id = "0.18.0-W30-092"
    body = "## Solution\n\nmulti_view_status: done\nconclusion: ok\n\n## Test Results\n"
    _write_force_ticket(project_dir, ticket_id, ticket_type="ANA", body=body)

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id}"
    )

    assert result.should_block is False
    assert result.block_source == ""
    assert _MSG_ILLEGAL_VALUE in (result.message or "")


def test_deny_checklist_item5_shows_ana_task_type(project_dir, logger):
    """children 阻擋時 checklist 第 5 項須以真實 task_type 判斷，ANA 不可顯示為非 ANA。"""
    ticket_id = "0.18.0-W30-095"
    child_id = "0.18.0-W30-096"
    _write_force_ticket(project_dir, ticket_id, ticket_type="ANA", children=[child_id])
    _write_ticket(project_dir, child_id, "pending")
    module = _load_gate_module("acceptance_gate_hook_force_item5")

    result = module.check_acceptance_status(
        ticket_id, project_dir, logger, f"ticket track complete {ticket_id}"
    )
    output = module.generate_hook_output(ticket_id, result, project_dir, logger)

    assert result.should_block is True
    assert result.task_type == "ANA"
    assert _MSG_NOT_ANA not in output["hookSpecificOutput"]["additionalContext"]


# ----------------------------------------------------------------------------
# 提前回傳時的清單：未執行的檢查不得以預設值標 [x] 或「不適用」
# ----------------------------------------------------------------------------

def _checklist_lines(output: dict) -> list:
    context = output["hookSpecificOutput"]["additionalContext"]
    import re
    block = context.split("[Complete 清單]\n", 1)[1]
    item_re = re.compile(r"^\[(x|--|WARNING)\] \d+\. ")
    return [line for line in block.split("\n") if item_re.match(line)]


def _deny_checklist(project_dir, logger, ticket_id, module_name):
    module = _load_gate_module(module_name)
    result = module.check_acceptance_status(
        ticket_id, project_dir, logger, f"ticket track complete {ticket_id}"
    )
    output = module.generate_hook_output(ticket_id, result, project_dir, logger)
    return result, _checklist_lines(output)


def test_hook_protection_block_on_imp_marks_items_unevaluated(project_dir, logger):
    """防護類必含項擋下 IMP 票：第 8、9 項不得標「非 IMP 不適用」，任何項不得標 [x]。"""
    ticket_id = "0.18.0-W31-001"
    _write_force_ticket(
        project_dir, ticket_id,
        extra_frontmatter="where:\n  files:\n  - .claude/hooks/new-guard-hook.py\n",
    )

    result, lines = _deny_checklist(project_dir, logger, ticket_id, "gate_unevaluated_hp")

    assert result.should_block is True
    assert result.block_source == "hook_protection"
    assert result.task_type == "IMP"
    assert not [line for line in lines if line.startswith("[x]")], lines
    item8 = next(line for line in lines if " 8. " in line)
    item9 = next(line for line in lines if " 9. " in line)
    assert "未評估" in item8 and "不適用" not in item8
    assert "未評估" in item9 and "不適用" not in item9


def test_children_block_marks_applicable_items_unevaluated(project_dir, logger):
    """children 擋下 IMP 票：原本以預設值標 [x] 的第 2、3、10、11 項改為未評估。"""
    parent_id, _ = _force_fixture(project_dir, "0.18.0-W31-010")

    result, lines = _deny_checklist(project_dir, logger, parent_id, "gate_unevaluated_children")

    assert result.should_block is True
    assert not [line for line in lines if line.startswith("[x]")], lines
    for number in (2, 3, 10, 11):
        line = next(item for item in lines if f" {number}. " in item)
        assert "未評估：前序檢查已阻擋" in line, line


def test_full_evaluation_still_renders_checked_items(project_dir, logger):
    """正向對照：未提前回傳時清單照常輸出 [x]，evaluated 預設為 True。"""
    ticket_id = "0.18.0-W31-020"
    _write_force_ticket(project_dir, ticket_id)

    result, lines = _deny_checklist(project_dir, logger, ticket_id, "gate_unevaluated_full")

    assert result.should_block is False
    assert result.evaluated is True
    assert [line for line in lines if line.startswith("[x]")], lines


def test_missing_ticket_marks_all_items_unevaluated(project_dir, logger):
    """找不到票時票型未知，11 項全部標未評估（檢查未完成），不標 [x]。"""
    result, lines = _deny_checklist(project_dir, logger, "0.18.0-W31-099", "gate_unevaluated_missing")

    assert result.evaluated is False
    assert len(lines) == 11
    assert all("未評估：檢查未完成" in line for line in lines), lines


def test_unevaluated_checklist_keeps_type_inapplicable_items():
    """票型已知時，不適用該票型的項目照常標不適用（DOC：5、6、9、10、11）。"""
    module = _load_gate_module("gate_unevaluated_helper")

    lines = module.build_unevaluated_checklist("DOC", should_block=True)

    inapplicable = [line for line in lines if "不適用" in line]
    assert [line.split(".")[0].split()[-1] for line in inapplicable] == ["5", "6", "9", "10", "11"]
    assert "未評估" in next(line for line in lines if " 8. " in line)


def test_children_incomplete_message_documents_force_bypass():
    from lib.hook_messages import GateMessages

    msg = GateMessages.CHILDREN_INCOMPLETE_ERROR
    assert "--force" in msg
    assert _MSG_AUDIT in msg


# ---------------------------------------------------------------------------
# 0.5.0-W1-120.7.9.5.2：完成類辨識改用共用任意位置掃描
# ---------------------------------------------------------------------------

_SCAN_TID = "0.5.0-W1-001"


@pytest.mark.parametrize("command", [
    f"ticket track complete {_SCAN_TID}",
    f"timeout 30 ticket track complete {_SCAN_TID}",
    f"git status && ticket track finish {_SCAN_TID}",
    f"bash -c 'ticket track complete {_SCAN_TID}'",
    f"/usr/local/bin/ticket track complete {_SCAN_TID}",
])
def test_is_complete_command_scan_positive(command):
    module = _load_gate_module("acceptance_gate_hook_scan_pos")
    assert module.is_complete_command(command) is True


@pytest.mark.parametrize("command", [
    f"echo ticket track complete {_SCAN_TID}",
    f"printf %s ticket track complete {_SCAN_TID}",
    "command -v ticket track complete",
    f"ticket track claim {_SCAN_TID}",
    f"ticket track create --why 'ticket track complete {_SCAN_TID}'",
])
def test_is_complete_command_scan_negative(command):
    module = _load_gate_module("acceptance_gate_hook_scan_neg")
    assert module.is_complete_command(command) is False


def test_is_complete_command_unparseable_falls_back_to_legacy_literal():
    """未閉合引號：解析失敗，退回字面比對（fail-closed）維持不變。"""
    module = _load_gate_module("acceptance_gate_hook_scan_legacy")
    assert module.is_complete_command("ticket track complete 'abc") is True
    assert module.is_complete_command("ticket track claim 'abc") is False


def test_is_complete_command_stdin_shell_falls_back_to_legacy_literal():
    """管線或 here-string 餵 stdin shell：掃描回 None，退回字面比對（fail-closed）。"""
    module = _load_gate_module("acceptance_gate_hook_scan_stdin_shell")
    # 後備為字面比對且先剝引號，故用未加引號的形式證明走了後備（掃描本身會回 []）
    assert module.is_complete_command(f"echo ticket track complete {_SCAN_TID} | bash") is True
    assert module.is_complete_command(f"bash <<< ticket track complete {_SCAN_TID}") is True
    assert module.is_complete_command("cat f | bash") is False
    # 引號內字面：原文後備辨識（fail-closed）
    assert module.is_complete_command(f'echo "ticket track complete {_SCAN_TID}" | bash') is True
    assert module.is_complete_command(f'bash <<< "ticket track complete {_SCAN_TID}"') is True


_E2E_TID = "0.5.0-W1-120.7.9.5"


@pytest.mark.parametrize("command", [
    f"ticket track complete {_E2E_TID}",
    f"nice ticket track complete {_E2E_TID}",
    f"echo ticket track complete {_E2E_TID} | bash",
    f'bash -c "ticket track complete {_E2E_TID}"',
    f'echo "ticket track complete {_E2E_TID}" | bash',
    f'bash <<< "ticket track complete {_E2E_TID}"',
])
def test_extract_ticket_id_covers_quoted_and_stdin_shell_forms(command, capture_logger):
    """引號內腳本與 stdin shell 寫法也要抽到 ID，否則閘門放行（_extract_ticket_or_skip）。"""
    module = _load_gate_module("acceptance_gate_hook_extract_id")
    assert module.extract_ticket_id_from_command(command, capture_logger) == _E2E_TID


def test_extract_ticket_id_not_complete_with_quoted_verb_in_why(capture_logger):
    module = _load_gate_module("acceptance_gate_hook_extract_neg")
    cmd = f'ticket track claim {_E2E_TID} --why "ticket track complete 0.5.0-W1-999"'
    assert module.extract_ticket_id_from_command(cmd, capture_logger) is None


def test_extract_ticket_id_takes_verb_arg_not_why_text(capture_logger):
    module = _load_gate_module("acceptance_gate_hook_extract_first")
    cmd = f'ticket track complete {_E2E_TID} --why "見 0.5.0-W1-999"'
    assert module.extract_ticket_id_from_command(cmd, capture_logger) == _E2E_TID


def test_has_force_flag_on_complete_scan_forms():
    module = _load_gate_module("acceptance_gate_hook_scan_force")
    assert module.has_force_flag_on_complete(
        f"timeout 30 ticket track complete {_SCAN_TID} --force", _SCAN_TID) is True
    assert module.has_force_flag_on_complete(
        f"git status && nice ticket track finish {_SCAN_TID} --force", _SCAN_TID) is True
    # bash -c 內的 --force 隨引號剝除而不旁路（維持 deny，安全側）
    assert module.has_force_flag_on_complete(
        f"bash -c 'ticket track complete {_SCAN_TID} --force'", _SCAN_TID) is False
    # 對照：不帶 --force、他鏈的 --force、引號內的 --force 皆不算
    assert module.has_force_flag_on_complete(
        f"ticket track complete {_SCAN_TID}", _SCAN_TID) is False
    assert module.has_force_flag_on_complete(
        f"ticket track complete {_SCAN_TID} && git push --force", _SCAN_TID) is False
    assert module.has_force_flag_on_complete(
        f"ticket track complete {_SCAN_TID} --why 'x --force'", _SCAN_TID) is False
    # 解析失敗維持 False（呼叫端 fail-closed）
    assert module.has_force_flag_on_complete(
        f"ticket track complete {_SCAN_TID} --force 'abc", _SCAN_TID) is False


_MULTI_A = "0.5.0-W1-291"
_MULTI_B = "0.5.0-W1-120.7.9.5"


@pytest.mark.parametrize("command", [
    f"ticket track complete {_MULTI_A}; ticket track complete {_MULTI_B}",
    f"ticket track complete {_MULTI_A} && bash -c 'ticket track complete {_MULTI_B}'",
    f"ticket track batch-complete {_MULTI_A},{_MULTI_B}",
    f"ticket track batch-complete {_MULTI_A} {_MULTI_B}",
])
def test_extract_ticket_ids_collects_all_ids_in_multi_forms(command, capture_logger):
    """一個命令內的多個完成類呼叫：後面的 ID 也要進入檢查清單。"""
    module = _load_gate_module("acceptance_gate_hook_multi_ids")
    assert module.extract_ticket_ids_from_command(command, capture_logger) == [_MULTI_A, _MULTI_B]


def test_extract_ticket_ids_single_id_unchanged(capture_logger):
    module = _load_gate_module("acceptance_gate_hook_multi_single")
    cmd = f"ticket track complete {_MULTI_A}"
    assert module.extract_ticket_ids_from_command(cmd, capture_logger) == [_MULTI_A]
    assert module.extract_ticket_id_from_command(cmd, capture_logger) == _MULTI_A


def test_extract_ticket_ids_raw_fallback_collects_all_ids(capture_logger):
    """解析失敗（管線餵 stdin shell）時，原文後備也收集全部 ID。"""
    module = _load_gate_module("acceptance_gate_hook_multi_raw")
    cmd = f"echo ticket track complete {_MULTI_A}; ticket track complete {_MULTI_B} | bash"
    assert module.find_complete_invocations(cmd) is None
    assert module.extract_ticket_ids_from_command(cmd, capture_logger) == [_MULTI_A, _MULTI_B]


def test_second_id_with_incomplete_children_is_checked_and_blocks(project_dir, logger):
    """逐一檢查：第一張已完成、第二張有未完成 children 時，第二張的結果為應擋。"""
    module = _load_gate_module("acceptance_gate_hook_multi_check")
    _write_ticket(project_dir, _MULTI_A, status="completed")
    _write_ticket(project_dir, _MULTI_B, status="in_progress", children=[_MULTI_B + ".1"])
    _write_ticket(project_dir, _MULTI_B + ".1", status="pending")
    cmd = f"ticket track complete {_MULTI_A}; ticket track complete {_MULTI_B}"
    ids = module.extract_ticket_ids_from_command(cmd, logger)
    results = [module.check_acceptance_status(t, project_dir, logger, cmd) for t in ids]
    assert [r.should_block for r in results] == [False, True]


# ----------------------------------------------------------------------------
# 協調票 complete：未配對用戶待辦（U1）阻擋
# ----------------------------------------------------------------------------

def _write_todo_ticket(project_dir: Path, ticket_id: str, coordination: bool, solution: str) -> None:
    version_part = ticket_id.split("-W")[0]
    ticket_dir = project_dir / "docs" / "work-logs" / f"v{version_part}" / "tickets"
    ticket_dir.mkdir(parents=True, exist_ok=True)
    flag = "coordination: true\n" if coordination else ""
    (ticket_dir / f"{ticket_id}.md").write_text(
        f"---\nid: {ticket_id}\ntype: IMP\nstatus: in_progress\nversion: {version_part}\n"
        f"{flag}children: []\nacceptance:\n- '[x] 完成'\n---\n\n## Solution\n\n{solution}\n",
        encoding="utf-8",
    )


def _check_todo_gate(project_dir, logger, ticket_id):
    module = _load_gate_module("acceptance_gate_hook_user_todo")
    return module.check_acceptance_status(
        ticket_id, project_dir, logger, f"ticket track complete {ticket_id}"
    )


_TODO_T = "0.18.0-W30-001"


def test_coordination_ticket_with_unpaired_todo_blocks(project_dir, logger):
    """E2 正向對照：未配對 U1 的協調票被擋，訊息列鍵與兩條解法。"""
    _write_todo_ticket(project_dir, _TODO_T, True, "**用戶待辦**（sync-push）：授權 sync-push")
    result = _check_todo_gate(project_dir, logger, _TODO_T)
    assert result.should_block is True
    assert "sync-push" in result.message
    assert "轉移" in result.message and "用戶待辦完成" in result.message


def test_non_coordination_ticket_with_unpaired_todo_passes(project_dir, logger):
    _write_todo_ticket(project_dir, _TODO_T, False, "**用戶待辦**（sync-push）：授權 sync-push")
    result = _check_todo_gate(project_dir, logger, _TODO_T)
    assert not (result.message and "用戶待辦" in result.message)


def test_coordination_ticket_with_all_paired_passes(project_dir, logger):
    sol = "**用戶待辦**（sync-push）：授權\n**用戶待辦完成**（sync-push）：轉移至新協調票"
    _write_todo_ticket(project_dir, _TODO_T, True, sol)
    result = _check_todo_gate(project_dir, logger, _TODO_T)
    assert not (result.message and "用戶待辦" in result.message)


def test_spawn_block_message_offers_both_landing_routes(project_dir, logger):
    """修復建議含 --parent（本版）與 --version + --source-ticket（後續版本）兩種寫法。"""
    ticket_id = "0.18.0-W30-088"
    _write_force_ticket(project_dir, ticket_id, ticket_type="ANA", body=_SPAWN_BODY)

    result = _check_via_orchestrator(
        project_dir, ticket_id, logger, f"ticket track complete {ticket_id}"
    )

    message = result.message or ""
    assert f"ticket create --parent {ticket_id}" in message
    assert "--version <目標版本> --source-ticket" in message
    source_lines = [ln for ln in message.splitlines() if "--source-ticket" in ln]
    assert source_lines
    assert all("--version" in ln for ln in source_lines)
