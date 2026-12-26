"""
Worktree SKILL 訊息常數

集中管理所有使用者可見的提示、警告和錯誤訊息。
"""


class CommonMessages:
    """兩個以上子命令共用的訊息常數"""

    WORKTREE_NOT_FOUND = "[錯誤] 找不到 Ticket {ticket_id} 對應的 worktree。"

    # M7 修復：集中 Ticket ID 驗證錯誤訊息
    INVALID_TICKET_ID_FORMAT = "[錯誤] 無效的 Ticket ID 格式：\"{ticket_id}\"\n\nTicket ID 格式應為 X.X.X-WN-NNN"


class MergeMessages:
    """merge 子命令訊息常數"""

    # ===== 阻擋訊息（exit 1）=====
    TICKET_NOT_COMPLETED = (
        "[阻擋] Ticket {ticket_id} 狀態為 {status}，尚未完成。\n"
        "先合併、驗收後再 complete（worktree 派發都走這條）：\n"
        "  worktree merge {ticket_id} --pre-acceptance \"<已核對的三項驗收結果>\"\n"
        "不是 worktree 派發、且票確實已做完時，才先執行：\n"
        "  ticket track complete {ticket_id}"
    )

    DIRTY_WORKING_TREE = "[阻擋] Working tree 有 {count} 個未 commit 的變更。\n請先 commit 或 stash 後再執行 merge。"

    WORKING_TREE_STATUS_UNAVAILABLE = "[阻擋] 無法確認 working tree 是否乾淨：{reason}\n排除原因後再執行 merge。"

    # ===== 警告/提示訊息（不阻擋，exit 0）=====
    WHERE_FILES_MISSING_LIST = "[提示] 分支改動了不在 Ticket {ticket_id} where.files 內的檔案：\n{files}"
    WHERE_FILES_READONLY_MODIFIED = "[提示] 宣告為唯讀（::read）但分支有修改：\n{files}"
    WHERE_FILES_SET_WHERE = (
        "驗收第 2 項「有沒有動到範圍外的檔案」以 where.files 為準，補登命令（--files 覆寫整個清單）：\n"
        "  ticket track set-where {ticket_id} --files {args}"
    )
    WHERE_FILES_NOT_COMPARED = (
        "[警告] 未比對 Ticket {ticket_id} 的 where.files：{reason}\n"
        "合併照常進行，但範圍外的改動不會被提示，請自行以 git diff --name-only 核對。"
    )

    TICKET_STATUS_UNAVAILABLE = (
        "[阻擋] 無法讀取 Ticket {ticket_id} 的狀態：{reason}\n"
        "合併前須確認票已 completed。若要在票完成前合併，改用 --pre-acceptance <理由>。"
    )

    NO_NEW_COMMITS = "[提示] 此分支沒有超前 {base} 的新 commit（ahead = 0）。\n可能此分支已合併，或尚未進行任何開發。"


    # ===== 驗證進度訊息 =====
    VERIFICATION_IN_PROGRESS = "正在驗證 Ticket 的合併前置條件..."

    # 依實際處置三選一：沒有查票時不得寫 checked
    VERIFICATION_TICKET_STATUS = "  Ticket 狀態：checked"
    VERIFICATION_TICKET_STATUS_PRE_ACCEPTANCE = "  Ticket 狀態：未查（--pre-acceptance）"
    VERIFICATION_TICKET_STATUS_BRANCH = "  Ticket 狀態：未查（--branch 不查票狀態）"

    VERIFICATION_WORKING_TREE = "  Working tree：乾淨（無未 commit 變更）"

    # ===== 成功輸出 =====
    MERGE_COMMAND_HEADER = "驗證通過。執行以下指令合併分支："

    MERGE_COMMAND_HINT = "（合併後建議執行 /worktree cleanup {ticket_id} 清理 worktree）"

    MERGE_EXECUTING = "正在合併分支 {branch} 到 {base}..."

    # cleanup_args 由 worktree_manager.cleanup_suggestion_args 依合併方式產生（票號或 --branch <分支>）
    MERGE_SUCCESS = "合併成功。\n建議執行 /worktree cleanup {cleanup_args} 清理 worktree。"

    MERGE_FAILED = "[錯誤] 合併失敗：{error}"

    # ===== 隔離索引 CAS 合併 =====
    CAS_CONFLICT = "合併有文字衝突，已中止，未寫入任何 ref：{detail}"
    CAS_MERGE_TREE_FAILED = "merge-tree 失敗"
    CAS_CHECK_RAISED = "合併前檢查執行失敗：{error}"
    CAS_CHECK_FAILED = "合併前檢查未通過"
    CAS_REF_UNRESOLVED = "無法解析 {base} 或 {branch}"
    CAS_ALREADY_MERGED = "分支 {branch} 已被 {base} 包含，無可合併內容"
    CAS_EMPTY_MERGE = "拒絕空合併：合併結果的 tree 等於第一親代，分支變更全未進入結果"
    CAS_COMMIT_TREE_FAILED = "commit-tree 失敗：{error}"
    CAS_RETRY_LIMIT = "CAS 重試超過上限 {limit} 次，已中止，未寫入任何 ref；最後一次失敗原因：{error}"
    SKIP_GATE_NEEDS_REASON = "[錯誤] --skip-gate 必須附理由"
    CAS_SYNC_FAILED = "(同步共用 index 失敗：{error})"
    CAS_SYNC_FAILED_GUIDE = (
        "[merge-cas] [警告] 共用 index 同步重試後仍失敗，下列檔案的 index 與工作區停在合併前版本，"
        "status 會呈現為 staged 反向變更：此狀態下勿裸 commit，否則會把本次合併回退。"
        "處置：先 git diff --cached --name-only 確認受影響檔，確認 .git/index.lock 已不存在且無 git 行程後，"
        "對這些檔執行 git restore --staged --worktree --source=HEAD -- <檔案> 回到 HEAD。"
        "最後一次失敗原因：{error}"
    )
    CAS_RESULT ="合併提交：{commit}（嘗試 {attempts} 次）\n同步共用 index/工作區：{synced} 檔；三平面核對不一致：{bad} 檔"
    CAS_SKIPPED_FILE = "  [未同步，index 或工作區已被改動] {path}"
    CAS_PLANE_MISMATCH = "  [三平面不一致] {path}"
    CAS_PLANE_TRANSIENT = "  [他線暫態，不計入上列不一致；判讀見 multi-session-orchestration shared-resources §1] {path}"


class CreateMessages:
    """create 子命令訊息常數"""

    # blockedBy 依賴合併
    DEPENDENCY_MERGED = "已合併依賴分支：{branch}"
    DEPENDENCY_MERGE_FAILED = "[警告] 合併依賴分支失敗：{branch}，請手動處理"
    DEPENDENCY_BRANCH_NOT_FOUND = "依賴分支不存在，跳過：{branch}"
    DEPENDENCY_TICKET_NOT_COMPLETED = "依賴 Ticket {ticket_id} 狀態非 completed（{status}），跳過合併"
    DEPENDENCY_SECTION_HEADER = "正在檢查 blockedBy 依賴分支..."
    DEPENDENCY_MERGE_ABORT_HINT = "放棄本次合併：\n  cd {worktree_path}\n  git merge --abort"

    # 合併失敗的共用訊息（併 main 與併依賴分支）
    GIT_NO_OUTPUT = "git 沒有輸出訊息"
    MERGE_INCOMPLETE = "合併未完成（沒有衝突檔）：git merge --abort 後重新合併"
    LEFTOVER_LOCK = "殘留鎖檔：{path}（{size} 位元組）"
    LEFTOVER_LOCK_HINT = "確認沒有 git 程序在執行後再刪除；refs/heads 的鎖會擋住其他票的自動提交"
    TICKET_FILE_NOT_FOUND = "[警告] 找不到 Ticket 檔案：{path}"
    TICKET_FILE_PARSE_ERROR = "[警告] 解析 Ticket 檔案失敗：{error}"

    # main baseline 同步（issue #77 決議 A：worktree 建立後確定性 merge main，
    # 消除 base 解析與 worktree 可用之間，其他 worktree 併行推進 main 的競態視窗）
    MAIN_MERGE_HEADER = "正在同步最新 {base}..."
    MAIN_MERGE_UP_TO_DATE = "{base} 無新變更，worktree 已是最新。"
    MAIN_MERGE_SUCCESS = "已合併 {base}，worktree 為最新狀態。"
    MAIN_MERGE_CONFLICT = (
        "[阻擋] 合併 {base} 發生衝突，worktree 需要人工處理才能安全使用。\n\n"
        "衝突詳情：\n{output}\n\n"
        "請手動處理：\n"
        "  cd {worktree_path}\n"
        "  git status              # 檢視衝突檔案\n"
        "  # 編輯解決衝突後：\n"
        "  git add <file>\n"
        "  GIT_EDITOR=true git merge --continue\n\n"
        "或放棄本次合併：\n"
        "  cd {worktree_path} && git merge --abort"
    )
    MAIN_MERGE_FAILED = (
        "[警告] 合併 {base} 失敗：{error}\n"
        "請手動檢查 worktree 狀態：\n"
        "  cd {worktree_path} && git status"
    )

    # macOS 建置前置檔案自動補齊
    MACOS_XCCONFIG_SYNCED = "已補齊 macOS 建置所需的 xcconfig 檔案（{files}）。"
    MACOS_PODS_HINT = (
        "提示：如需執行 flutter build macos / flutter test -d macos，"
        "請先安裝 CocoaPods 依賴：\n"
        "  cd {worktree_path}/macos && pod install"
    )


class CleanupMessages:
    """cleanup 子命令訊息常數"""

    # ===== Level 1 拒絕訊息（永不可繞過）=====
    LEVEL1_REJECTED = "[拒絕] Working tree 有 {count} 個未 commit 的變更。\n此安全閘門無法繞過（--force 無效）。\n請先 commit 或 stash 後再清理。"

    LEVEL1_STATUS_UNAVAILABLE = (
        "[拒絕] 無法確認 working tree 是否有未 commit 的變更：{reason}\n"
        "此安全閘門無法繞過（--force 無效）。排除原因後再清理。"
    )

    # ===== Level 2 訊息 =====
    LEVEL2_WARNING = "[警告] 分支 {branch} 尚未 push 到 origin，也未併入本機 base。\n若繼續清理，此分支的本地 commit 將無法恢復。\n使用 --force 略過此警告。"
    LEVEL2_PASS_PUSHED = "已 push 到 origin"
    LEVEL2_PASS_MERGED = "已併入本機 {base}"

    # ===== Level 3 警告訊息 =====
    LEVEL3_WARNING = "[警告] 分支 {branch} 尚未合併到 {base}。\n若繼續清理，未合併的 commit 將無法恢復。\n使用 --force 略過此警告。"

    # ===== 成功訊息 =====
    CLEANUP_SUCCESS = "清理完成：\n  已移除 worktree：{path}\n  已刪除分支：{branch}"

    BRANCH_DELETE_FAILED = "[提示] Worktree 已移除，但分支 {branch} 刪除失敗（可能未完全合併）。\n若確認不需要，可手動執行：\n  git branch {force_flag} {branch}"

    BRANCH_LOCKED = "[提示] Worktree 已移除，但分支 {branch} 未刪除：分支鎖被占用，稍後重試 git branch -d {branch}\n  git：{error}"

    BRANCH_DELETE_FAILED_MERGED = "[提示] Worktree 已移除，但分支 {branch} 刪除失敗（分支已併入 main）。\n  git：{error}\n排除原因後重試 git branch -d {branch}"

    # ===== 不可清理由（not_removable_reasons）=====
    NOT_REMOVABLE_NO_TICKET = "分支沒有對應票號"
    NOT_REMOVABLE_TICKET_STATUS = "票狀態為 {status}"
    NOT_REMOVABLE_TICKET_QUERY = "查票失敗：{reason}"
    NOT_REMOVABLE_DIRTY = "{count} 個未 commit 變更"
    NOT_REMOVABLE_STATUS_UNAVAILABLE = "讀不到工作區狀態：{reason}"
    NOT_REMOVABLE_NOT_DELIVERED = "分支沒有自己的提交、reflog 缺失或尚未併入 main"
    NOT_REMOVABLE_LOCKED = "有鎖：{reason}"
    NOT_REMOVABLE_LOCK_UNAVAILABLE = "讀不到鎖狀態（{error}）"
    NOT_REMOVABLE_DISPATCHED = "有派發指向此 worktree"
    NOT_REMOVABLE_DISPATCH_UNAVAILABLE = "派發狀態讀不到：{reason}"
    NOT_REMOVABLE_CALLER_INSIDE = "呼叫者在此 worktree 內"
    NOT_REMOVABLE_MAIN_CHECKOUT = "主 checkout 不可清除"
    NOT_REMOVABLE_MAIN_UNKNOWN = "無法確認是否為主 checkout：{error}"
    REASON_SEPARATOR = "；"

    # ===== --merged / --if-removable =====
    MERGED_REMOVE_HEADER = "將清除："
    MERGED_SKIP_HEADER = "略過："
    MERGED_NONE = "  （無）"
    SKIPPED = "略過：{reasons}"
    MERGED_EXCLUSIVE = "[錯誤] --merged 不可與 <ticket-id>、--branch、--force、--unlock、--if-removable 併用"
    IF_REMOVABLE_NEEDS_TICKET = "[錯誤] --if-removable 需指定 <ticket-id>，且不可與 --branch 併用"

    # ===== 掃描模式訊息 =====
    SCAN_HEADER = "Worktree 清理建議報告"

    SCAN_SAFE_TO_CLEAN = "建議清理（已合併，無未儲存工作）："

    SCAN_WARNING = "需注意（警告）："

    SCAN_UNSAFE = "不安全（有未 commit 變更）："

    SCAN_NO_CLEANUP_NEEDED = "目前沒有需要清理的 worktree。"

    SCAN_CLEANUP_HINT = "  執行清理：/worktree cleanup {target}"

    SCAN_FORCE_HINT = "  強制清理（略過警告）：/worktree cleanup {target} --force"

    # ===== 錯誤訊息 =====
    REMOVE_FAILED = "[錯誤] 移除 worktree 失敗：{error}"

    REMOVE_LOCKED = "[停手] worktree 已被鎖定，未移除。\n  鎖原因：{reason}\n  持鎖者：{holder}\n鎖可能屬仍在使用的代理人；確認後以 --unlock 解鎖並移除。"

    UNLOCK_FAILED = "[錯誤] 解鎖 worktree 失敗：{error}"

    UNLOCKED_OWN_LOCK = "  已解鎖：鎖的 pid {pid} 是呼叫者的祖先行程（派發方 session 自身持有），且分支已有提交併入 main（代理人已交回）\n  鎖原因：{reason}"

    LOCK_ANCESTOR_NOT_DELIVERED = "（呼叫者的祖先行程，但分支尚無已併入 main 的提交，代理人可能仍在執行，不自動解鎖）"

    UNLOCKED_BY_FLAG = "  已解鎖（--unlock）：\n  鎖原因：{reason}\n  持鎖者：{holder}"

    RECOVER_REFUSED = "[錯誤] 移除 worktree 失敗：{error}\n未自動收尾，以下條件不成立：\n{unmet}"
