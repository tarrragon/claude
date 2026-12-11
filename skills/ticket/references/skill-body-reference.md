# SKILL.md 外移內容

自 `SKILL.md` 外移的情境性內容（SKILL.md 體量收斂至 5000 tokens 預算內）。內容逐字搬移，入口見 `SKILL.md` 對應小節的路由。

本檔章節：〈batch-create 與 show 補充〉〈PM 先 claim 再派發時的身份死結（已修復）〉〈worktree 票務寫入提醒與整版改號〉。

## batch-create 與 show 補充


`batch-create` 只建立 tickets，不派發 agents。多任務派發前先寫 dispatch-plan（欄位定義見 `agent-dispatch-template`），保留每張 ticket 的獨立 prompt、commit policy 與 Exit Status；禁止把 batch-create 誤用為 batch dispatch CLI。

```bash
# 基本用法
ticket batch-create --template impl-parsley --targets "目標1,目標2,目標3" --wave 28

# 指定版本
ticket batch-create --template impl-parsley --targets "a,b,c" --version 0.31.0 --wave 28

# 預演模式（只顯示摘要，不建立檔案）
ticket batch-create --template impl-parsley --targets "a,b,c" --dry-run

# 建立子任務
ticket batch-create --template impl-parsley --targets "a,b" --parent <id>
```

**參數說明**：`--template`（必填，模板名稱如 `impl-parsley`）／`--targets`（必填，逗號分隔目標清單）／`--version`（建議明示；本專案自動偵測失效，缺此參數會回「無法偵測版本，請使用 --version 指定」，版本偵測與 `create` 不同源，屬已知限制）／`--wave`（必填；缺或 < 1 會回「Wave 編號無效」）／`--parent`（可選，建立子任務）／`--dry-run`（預演模式）。

**預定義模板**：`impl-parsley`（parsley-flutter-developer 實作 Ticket 模板，type: IMP, who: parsley-flutter-developer）；更多模板可在 `ticket_system/templates/` 目錄中定義。

### show 補充

TTY 下自動以 `glow`/`mdcat`/`bat` 渲染；pipe 時自動降純文字，避免汙染下游消費者。

```bash
ticket show <full-id>          # 完整 ID（含版本號）
ticket show <short-id>         # 短 ID（自動補當前版本）
ticket show <short-id> -r      # 純文字（同 track full）
ticket show <short-id> -R bat  # 指定渲染器
ticket show <short-id> -P      # 停用分頁
```

短 flag：`-r` raw / `-R` renderer / `-p` pager / `-P` no-pager。完整說明 `ticket show --help`。

與 `ticket track full <id>` 差異：`track full` 永遠純文字（腳本友善，向後相容）；`show` 預設渲染（閱讀友善）。

## PM 先 claim 再派發時的身份死結（已修復）


PM 依 pm-role 流程先 `claim`（無 `--as` 或 `--as rosemary-project-manager`）
再派發時，`who.current` 停在 PM。派發的代理人執行 `complete --as <self>` 曾
兩條路徑皆被擋：帶 `--as` 被 identity-guard 以身份不符拒絕，不帶 `--as`
則被要求必須提供——且 who 是權責歸屬欄位，不該由執行者自行 `set-who` 繞過。
三個代理人各自獨立撞上同一狀態後，補上讓出機制（本次起，派發 hook 不再預綁 PM 持有的票，讓出收斂為單一入口）：

| 防線 | 機制 | 生效時機 |
|------|------|---------|
| 派發 hook 只綁無主態 | `dispatch-identity-bind-hook.py` 的 `UNBOUND_WHO_VALUES` 不含 PM 身份；僅 `pending`／`待派發`／`?`／空時以 `set-who --current` 綁定。PM 持有的票不變，避免唯讀審查者覆寫 who | 每次派發 |
| `--as` 寫入命令前置自動讓出 | `identity_guard.check_identity` 比對前，若 `who.current` 仍是 PM 且 `--as` 為具名非 PM 執行者，自動重新指派（`reassign_who_from_pm_if_takeover`，保留 history）；涵蓋 `check-acceptance`／`set-acceptance`／`complete`／`finish` 等所有走守衛的命令 | 實作代理人首次帶 `--as` 的寫入命令 |

兩道防線皆不需執行者自行 `set-who`，也不需 PM 代跑 `complete`。若仍出現
`who.current` 與具名執行者不符的 deny，訊息本身已含具體指令（`ticket track
set-who <id> --current <agent>`）——回報 PM 執行該指令重新指派，而非執行者
自行執行。

**`who.current` 的值因票而異，派發者無法預知**：上述兩道防線只處理
「PM 先 claim 再派發」這一種情況。若 ticket 從建立時就由另一代理人指定
具名執行者（`who.current` 從一開始就不是 PM），派發 prompt 若沿用經驗
寫死 `--as rosemary-project-manager`，反而會撞上情境 4（身份不符）——
因為真正該用的值其實是 `who.current` 目前的具體值，而這個值因票而異，
連派發者都無法預先猜對。故 deny 訊息本身直接把當前值印出來，不留占位符：

| 情境 | 訊息內容 |
|------|---------|
| 1a：缺 `--as`，`who.current` 已有具體值 | 直接給出可複製的 `--as <who.current 值>` 建議指令 |
| 1a：缺 `--as`，`who.current` 真無主 | 維持 `--as <agent-name>` 占位符提示 |
| 4：身份不符，`who.current` 已有具體值 | 並列兩條出口：(a) 若你就是該值，改用 `--as <值>` 自行重試；(b) 若指派本身錯誤，回報 PM 執行 `set-who` |
| 4：身份不符，`who.current` 真無主 | 僅出口 (b)（回報 PM `set-who`），不印出無法執行的 `--as (未指派)` |

執行者收到 deny 訊息時應直接依訊息內容判斷下一步，不需另外查
`ticket track who <id>` 才知道該填什麼。

## worktree 票務寫入提醒與整版改號
**整版搬票**（`version-shift` 已於 2.44.21 移除）：`ticket migrate --config` 把票搬到另一版本，票 ID 不變，只改 `version` 欄位並搬檔；配置每筆 `{source, target_version}`，用法與衝突處理見 `references/migrate-command.md`〈批量遷移配置檔案格式〉〈目標檔衝突〉。todolist 版本條目、worklog 主檔、舊目錄不由 migrate 處理，需手動。
提醒：worktree 不隔離票務寫入；票務 CLI 實驗請用獨立 clone 或 tmp_path 測試 repo（導回主倉庫時 stderr 會輸出 `[INFO]`）。詳見 `.claude/error-patterns/process-compliance/PC-GPD-030-worktree-not-isolated-for-ticket-cli-writes.md`。
