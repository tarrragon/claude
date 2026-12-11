"""
Worktree SKILL 常數定義

集中管理所有魔法數字、字面值和配置常數。
"""

# ===== 分支前綴常數 =====

# feat/ 前綴長度，用於 extract_ticket_id_from_branch 中去掉前綴
FEAT_PREFIX = "feat/"
FEAT_PREFIX_LEN = len(FEAT_PREFIX)  # 5




# ===== Ticket ID 正則表達式 =====

# ===== Ticket ID 正則表達式 =====
#
# M8 修復：本地定義 TICKET_ID_PATTERN 的原因說明
#
# 來源：.claude/skills/ticket/ticket_system/lib/constants.py
# 版本要求：v0.31.0 及更高版本
#
# 為何需要本地定義（不能引用）：
#   1. ticket_system 位於 .claude/skills/ticket/，距離此處相對路徑複雜
#   2. 避免循環依賴：ticket_system 內部可能引用 worktree_manager
#   3. worktree SKILL 需要獨立執行，不依賴其他 SKILL 的初始化
#   4. 正則表達式為常數，複製開銷低，修改時需同步兩處
#
# 支援的格式：
#   - 無限深度子任務：seq.seq.seq...
#   - 可選描述性後綴：-phase1-design, -analysis 等
#
# 範例：
#   <版號>-W<波次>-<序號>              (根任務)
#   <版號>-W<波次>-<序號>.1            (子任務)
#   <版號>-W<波次>-<序號>.1.1          (孫任務)
#   <版號>-W<波次>-<序號>-phase1-design (TDD Phase 文件)
#   <版號>-W<波次>-<序號>-analysis     (分析文件)
#
# 維護建議：
#   如果修改正則表達式邏輯，請同時更新：
#   - .claude/skills/ticket/ticket_system/lib/constants.py
#   - .claude/skills/worktree/scripts/constants.py （本檔）
def _load_ticket_id_ssot():
    """依檔案路徑載入 .claude/lib/ticket_id_pattern.py（SSOT，僅依賴 re，無循環依賴）。"""
    import importlib.util
    from pathlib import Path

    ssot_path = Path(__file__).resolve().parents[3] / "lib" / "ticket_id_pattern.py"
    spec = importlib.util.spec_from_file_location("_ticket_id_pattern_ssot", ssot_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# re-export SSOT：.claude/lib/ticket_id_pattern.py FULL_ANCHORED_RE
TICKET_ID_PATTERN = _load_ticket_id_ssot().FULL_ANCHORED_RE.pattern


# ===== Worktree 相關常數 =====

WORKTREE_STATUS_OUTPUT_WIDTH = 50  # 狀態輸出寬度（分隔線）
DEFAULT_BASE_BRANCH = "main"  # create 子命令預設基礎分支


# ===== merge 子命令常數 =====

# ticket track 查詢超時秒數（避免 merge 流程卡住）
TICKET_QUERY_TIMEOUT = 5

# Ticket 已完成的狀態值
TICKET_COMPLETED_STATUS = "completed"


# ===== cleanup 子命令常數 =====

# cleanup 輸出寬度（與 status 使用相同常數）
CLEANUP_OUTPUT_WIDTH = WORKTREE_STATUS_OUTPUT_WIDTH

# git branch -d 失敗時，提示使用者的強制刪除指令中的 flag
BRANCH_FORCE_DELETE_FLAG = "-D"


# ===== macOS 建置前置檔案常數 =====
#
# macos/Flutter/Flutter-Debug.xcconfig、Flutter-Release.xcconfig 被
# .gitignore 的 /macos/ 規則排除，git worktree add 建立的新 worktree
# 不會帶有這兩個檔案，導致 flutter build macos / flutter test -d macos
# 找不到 include 檔而失敗。內容為固定的 Flutter 樣板（僅 #include 相對
# 路徑，無機器相依內容），故用固定內容寫入補齊，不從主 checkout 複製
# （避免帶入非標準本機修改）。

MACOS_XCCONFIG_TEMPLATES = {
    "Flutter-Debug.xcconfig": (
        '#include? "Pods/Target Support Files/Pods-Runner/Pods-Runner.debug.xcconfig"\n'
        '#include "ephemeral/Flutter-Generated.xcconfig"\n'
    ),
    "Flutter-Release.xcconfig": (
        '#include? "Pods/Target Support Files/Pods-Runner/Pods-Runner.release.xcconfig"\n'
        '#include "ephemeral/Flutter-Generated.xcconfig"\n'
    ),
}
