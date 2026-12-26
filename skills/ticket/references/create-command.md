# create 子命令

建立 Atomic Ticket，遵循 5W1H 引導式建立。

> **何時讀**：建立 Atomic Ticket 時——需確認版本歸屬、主題歸屬自動推導、多值參數格式、type 分類、決策樹路由參數，或需判斷 `--parent` 與 `--source-ticket` 該用哪個時。**亦由此進入**：`field-semantics.md`〈相關文件〉（`--parent` vs `--source-ticket` CLI 副作用對比指標）。
>
> **同目錄**：`workflow-create.md`（建立決策樹）、`field-semantics.md`（欄位選擇決策樹）。
>
> **溯源**：本檔於本專案匯入 commit `f375ae675` 時即已存在；2026-09-07 一次外移為 `SKILL.md`〈子命令詳細說明〉create 節的增量內容（依去重比對表判定為非重疊部分）搬入本檔，`SKILL.md` 對應節收斂為摘要句 + 路由指標（可用 `git log --oneline -- references/create-command.md` 查證）。

本檔章節：〈基本用法〉〈版本歸屬引導〉〈主題歸屬（自動推導）〉〈多值參數格式〉〈類型說明〉〈決策樹路由參數〉〈重複偵測（兩層防護）〉〈--source-ticket 參數（衍生關係）〉。

## 基本用法

```bash
# 建立根任務（必填項完整清單見下方「重要」段）
/ticket create --version 0.31.0 --wave 1 --action "實作" --target "XXX" \
  --who "parsley-flutter-developer" --when "Phase 3b 開始時" \
  --why "需求依據" --how-strategy "TDD 循環" \
  --where-files "lib/path/to/file.dart" \
  --acceptance "驗收條件描述" \
  --decision-tree-entry "第五層:TDD" \
  --decision-tree-decision "Phase 完成後建立 Ticket" \
  --decision-tree-rationale "quality-baseline-rule"

# 完整 5W1H 建立 + 決策樹
/ticket create \
  --version 0.31.0 \
  --wave 1 \
  --action "實作" \
  --target "XXX" \
  --who "parsley-flutter-developer" \
  --what "任務描述" \
  --when "Phase 3b 開始時" \
  --where-layer "Domain" \
  --where-files "lib/path/to/file.dart" \
  --why "需求依據" \
  --how-type "Implementation" \
  --how-strategy "TDD 循環" \
  --priority "P1" \
  --acceptance "驗收條件描述" \
  --decision-tree-entry "第五層:TDD" \
  --decision-tree-decision "Phase 完成後建立 Ticket" \
  --decision-tree-rationale "quality-baseline-rule"

# 建立子任務（可省略 decision-tree 參數；其餘必填項不變）
/ticket create --parent 1.0.0-W1-001 --action "更新" --target "XXX" \
  --who "parsley-flutter-developer" --when "父票 Phase 3b 時" \
  --why "需求依據" --how-strategy "實作策略" \
  --where-files "lib/path/to/file.dart" --acceptance "驗收條件描述"

# 建立衍生任務（與 --parent 互斥，見下方「--parent vs --source-ticket 對比表」章節）
/ticket create --version 0.31.0 --wave 1 --action "實作" --target "XXX" \
  --who "parsley-flutter-developer" --when "來源票完成後" \
  --why "需求依據" --how-strategy "實作策略" \
  --where-files "lib/path/to/file.dart" --acceptance "驗收條件描述" \
  --decision-tree-entry "第三層半:執行中額外發現" \
  --decision-tree-decision "建立衍生 Ticket" \
  --decision-tree-rationale "quality-baseline-rule-5" \
  --source-ticket 0.18.0-W17-001 --type IMP

# 建立 DOC 類型（可省略 decision-tree 參數與 --why；其餘必填項不變）
/ticket create --version 0.31.0 --wave 1 --action "撰寫" --target "工作日誌" --type DOC \
  --who "thyme-documentation-integrator" --when "版本收尾時" \
  --how-strategy "彙整本版 worklog" \
  --where-files "docs/work-logs/v0.31.0/topic.md" --acceptance "驗收條件描述"
```

> 版本目錄無獨立初始化子命令（`ticket --help` 無 `init`）：`create` 執行時以 `get_tickets_dir(version)` 自動 `mkdir(parents=True, exist_ok=True)`，版本目錄不存在時 `create` 直接建立。

**重要**：`create` 於持久化前以 `ticket_builder.py` 的 `validate_create_checklist` 檢查下列必填項，缺任一項即 `exit 1` 阻擋（`CHECKLIST_VALIDATION_FAILED`），`--force` 可跳過此檢查（僅印 WARNING）：

| 必填項 | 對應參數 | 判為缺失的值 | 豁免 |
|--------|---------|-------------|------|
| where.files | `--where-files`（或 `--where`），至少一項 | 未提供 | 無 |
| acceptance | `--acceptance`，至少一項 | 未提供 | 無 |
| decision_tree_path | `--decision-tree-entry`、`--decision-tree-decision`、`--decision-tree-rationale` 三者皆非空 | 任一為空 | 子任務（`--parent`）、DOC 類型 |
| when | `--when` | 省略時的預設字面「待定義」 | 無 |
| who | `--who` | 空值、`pending`、「待定義」 | 無 |
| what | `--what`，省略時由 `--action` + `--target` 組成 | 空值 | 無 |
| why | `--why` | 空值、「待定義」 | DOC 類型 |
| how_strategy | `--how-strategy` | 空值、「待定義」 | 無 |

**退出碼與 auto-commit 失敗**：`create` 落盤後會自動提交票檔。提交有兩種重試，分開計次：HEAD 被並行推進（CAS 拒絕）時短暫等待（至多 0.05 秒）後以新 HEAD 重建，前 3 次必做，其後在自首次嘗試起 60 秒內至多重試到第 20 次；暫時性鎖競爭時以帶隨機量的退避重試（基準 0.5、1、2 秒乘 0.5 至 1.5，前 3 次必做，其後受等待總和 5 秒與牆鐘 20 秒限制）。最終仍失敗時 stderr 輸出 `[WARNING]`（含失敗原因、鎖檔路徑、補救指令），票檔保留在 working tree、不回滾建票，並以專用退出碼 **75**（`EXIT_AUTO_COMMIT_FAILED`，`ticket_system/lib/git_utils.py`）結束，與建票失敗（1）區分。工具絕不自動刪除鎖檔：過期鎖須先確認沒有 git 行程在執行，再由人依鎖檔內容判斷後手動移除。目錄非 git repo 時僅 stderr 提示、退出碼維持 0。呼叫端判成敗讀 `$?`：75 代表「票已建、未入庫」，補救為逐行執行警告列出的命令。

## 版本歸屬引導

`create` 建根票時依下列順序建議目標版本。未指定 `--version` 時自動套用建議；指定但與建議不符時輸出 WARNING（不阻擋）。子票（`--parent`）一律繼承父票版本，不適用本節。

1. `--source-ticket` 所指票的現行版本（已遷移票取 frontmatter `version`，非票號前綴）已在 todolist.yaml 登記時：
   - `active` 或 `planned` 且未 `scope: frozen`：沿用該版本。
   - 已凍結或 `completed`：取該版本的溢出目標（見〈版本範圍凍結硬閘門〉溢出目標表）。
2. 沒有來源票，或其版本未登記、為 `backlog`、狀態非上述時，依票型：
   - 新功能（IMP + 實作/新增/建立/開發）與 INV：帶 `proposals` 且未凍結的 `active` 版本；否則取 `active` 或 `planned`、未凍結、patch 為 0、且不小於第一個 `active` 版本的最小版本（沒有 `active` 時不設下限）；都沒有時取最高登記版本 minor+1。
   - 其他票型：第一個 `active` 版本（凍結時取 patch+1）。

根票在版本決定後一律印 `[版本] 選定 <版本>（<依據>）`，依據為建議的理由、「使用者以 --version 指定」或「自動偵測的目前版本」。

## 主題歸屬（自動推導）

未指定 `--topic` / `--new-topic` 時，`create` 依三條判準自動推導主題，命中即自動指派並印出依據，建票者可否決後改派：

| 判準 | 條件 | 成本 |
|------|------|------|
| S1 上游繼承 | `--source-ticket` 或 `--parent` 的上游已有主題 | 約 32 ms |
| S2 檔案叢集 | `--where` 路徑與某主題既有涵蓋路徑交集達 3 段特異性 | 約 350-490 ms（僅 S1 未命中時執行） |
| S3 ANA 標記 | `--type ANA` 且 S1/S2 皆未命中 | 僅輸出提示，不阻擋 |

> 兩者皆為單次 dogfooding 量測值（於含約 230 張已指派票的真實票庫執行），非可重現效能基準；數值隨已指派票數增長會浮動，僅供 S1／S2 相對成本比例參考，不驅動任何判斷分支或告警門檻。

三判準皆未命中時印 WARNING 但**不改 rc**（過渡期 warn-only）：以 exit code 表達強制力會讓代理人誤判建票失敗而重試。要免除警告有兩條路——指定主題，或以 `--no-topic` 明示不指派（該旗標與 `--topic` / `--new-topic` 互斥，同給時於任何持久化前 exit 1）。

顯式 `--topic` / `--new-topic` 一律優先，推導只在兩者皆未給時啟動。S2 設 3 段特異性門檻是因為 `docs/` 這類單段路徑與該目錄下任何路徑都相交，不設門檻會使擁有淺層路徑的主題成為所有新票的推導結果。改派用 `ticket track topic-backfill-assign --file <輸入檔> --reassign`（`--file` 為必填參數）。

## 多值參數格式

```bash
#   --acceptance：多次指定或用分隔符（vertical bar）分隔
ticket create ... --acceptance "條件A" --acceptance "條件B"
ticket create ... --acceptance "條件A|條件B|條件C"
#   注意：分隔符是 --acceptance 的多條拆分字元。
#   若 acceptance 內文本身需含該字元（如描述 shell pipe「-q | tail」），
#   用反斜線跳脫保留字面，避免被靜默拆條：
ticket create ... --acceptance "重現實證 -q \| tail 導致 0 行"
#   shell 的「或」（雙分隔符）同樣會被拆，中間的空段被丟棄，一條變兩條；需寫成 \|\|：
ticket create ... --acceptance "a \|\| b 兩種寫法都被擋"
#   未跳脫時，單一 --acceptance 值被拆成多條會印出 [WARNING] 供確認（輸出到 stderr；
#   以 2>&1 擷取後若再用 grep 白名單過濾，警告行會被濾掉，見 bash-tool-usage-rules 規則二）。
#
#   建立成功訊息一律回報本次實際存入的驗收條數與逐條內容（不限分隔符拆條
#   時才印）。--acceptance 不吃逗號分隔（與 --where 等三參數不同），逗號
#   串接會被整段收下為單一條目；對照輸出的條數與自己輸入的預期條數，
#   即可當場發現任何摺疊形態（逗號、頓號等），不限已知的分隔符拆條情境。

#   --where：逗號分隔（不接受直線 | 分隔，含直線即拒絕建票）
ticket create ... --where "file1.py,file2.py"

#   --blocked-by / --related-to：逗號分隔
#   （搭配 --parent 時，blockedBy 至多含一個同父兄弟票，超過即拒絕，見 ARCH-017）
#   （--blocked-by 不可指向自己的祖先票，父票等子票完成會互鎖）
ticket create ... --blocked-by "<id-a>,<id-b>"
```

`--where` 建立階段僅接受上述逗號分隔語法，不含 `::read`／`::write` 讀寫意圖後綴；後綴標記須於建票後以 `set-where` 附加（直接 Edit frontmatter 會被 ticket-file-access-guard 擋下）。後綴語法、type 預設意圖與目錄型宣告展開規則見 `field-semantics.md`〈where.files 宣告語意〉。

## 類型說明

正典 4 型（SSOT：`ticket_system/constants.py` 的 `TICKET_TYPES`；CLI `--type` 以 argparse choices 強制）：

| 類型           | 代號 | 用途             |
| -------------- | ---- | ---------------- |
| Implementation | IMP  | 開發新功能       |
| Adjustment     | ADJ  | 調整/修復問題    |
| Analysis       | ANA  | 理解現狀和問題（含研究/調查類任務） |
| Documentation  | DOC  | 記錄和傳承經驗   |

> 歷史化石：TST / RES / INV 已移出正典（TST 職能由 `tdd_phase` 欄位承載、RES/INV 併入 ANA）。語料既存化石票（INV 3 筆）讀取/審計容忍、不回填；新票使用化石 type 會被 CLI 拒絕。

## 決策樹路由參數

`decision_tree_path` 記錄 Ticket 建立時的決策樹路由資訊，用於追蹤任務來源。

| 參數 | 必填？ | 說明 | 範例 |
|------|--------|------|------|
| `--decision-tree-entry` | **(必填)** | 進入決策樹的層級/觸發點 | `第三層:命令處理`, `第五層:TDD`, `第六層:事件回應` |
| `--decision-tree-decision` | **(必填)** | 做出的決策 | `create-refactor-ticket`, `dispatch-fix`, `派發 parsley 實作` |
| `--decision-tree-rationale` | **(必填)** | 決策理由 | `quality-baseline-rule-5`, `test-failure`, `Phase 3b 完成` |

### 必填條件

三個參數**必須同時提供或同時省略**。

**必須提供**：建立根任務（非子任務）且 Ticket 類型不是 DOC 時（兩條件同時成立）。

**可省略**的情況（任一成立即可省略）：
- 建立子任務（`--parent` 參數）
- Ticket 類型為 DOC（`--type DOC`）

### 常見 entry 值

| 層級 | 說明 | 常見值 |
|------|------|-------|
| 第三層 | 命令處理 | `第三層:命令處理` |
| 第三層半 | 執行中額外發現 | `第三層半:執行中額外發現` |
| 第五層 | TDD Phase 完成 | `第五層:TDD`, `第五層:Phase 4a 完成` |
| 第六層 | 事件回應（錯誤修復） | `第六層:事件回應`, `第六層:測試失敗` |
| 其他層級 | 其他決策點 | `Wave 完成`, `並行評估` |

### 範例

```bash
# 根任務 — 必須提供 decision-tree 三參數（其餘必填項見〈基本用法〉「重要」段）
ticket create --wave 2 --action "實作" --target "HTTP Handler" \
  --who "fennel-go-developer" --when "Phase 4 開始時" \
  --why "Phase 3b 發現重構需求" --how-strategy "抽出共用 handler" \
  --where-files "internal/http/handler.go" --acceptance "驗收條件描述" \
  --decision-tree-entry "第五層:TDD" \
  --decision-tree-decision "Phase 3b 完成後建立重構 Ticket" \
  --decision-tree-rationale "quality-baseline-rule-5"

# 子任務 — 可省略 decision-tree 參數
ticket create --parent 1.0.0-W2-001 --action "實作" --target "事件融合層" \
  --who "fennel-go-developer" --when "父票 Phase 3b 時" \
  --why "需求依據" --how-strategy "實作策略" \
  --where-files "internal/fusion/layer.go" --acceptance "驗收條件描述"

# DOC 類型 — 可省略 decision-tree 參數與 --why
ticket create --wave 2 --action "撰寫" --target "工作日誌" --type DOC \
  --who "thyme-documentation-integrator" --when "版本收尾時" \
  --how-strategy "彙整本版 worklog" \
  --where-files "docs/work-logs/topic.md" --acceptance "驗收條件描述"
```

## 重複偵測（兩層防護）

`create` 在持久化前對既有 Ticket 做語意相似度（Jaccard）比對，分兩層防護。閾值設定依據五場景 Jaccard 相似度實測定調：TP 逐字相同 1.000、TP 近似改寫 0.688（阻擋目標）、FP 兄弟票真實標題 0.031／0.069、FP batch 同質模板 0.400（皆不阻擋），量測資料見 `ticket_system/constants.py` 閾值常數註解。

| 層 | 觸發條件 | 行為 | 旁路 |
|----|---------|------|------|
| Tier 1 清單層 | 本版加 active／planned 版本的 pending / in_progress / completed(7d)；相似度（標題、標題加 what 取大者）>= `DUPLICATE_DETECTION_THRESHOLD`（0.3），或 where.files 重疊且至少一方寫入 | stdout `[相近既有票]` 清單，最多 5 張，**不阻擋** | 無需（不阻擋） |
| Tier 2 阻擋層 | 同版本 pending / in_progress + 相似度 >= `DUPLICATE_BLOCK_THRESHOLD`（0.6） + 候選建立時間在 `DUPLICATE_BLOCK_WINDOW_MINUTES`（60 分鐘）內 | `[ERROR]` + `exit 1` 阻擋 | `--allow-duplicate` |

清單的排序值是相似度，有重疊檔時加 0.1；同分依重疊檔數、票號排序。重疊判定不計 `SKILL.md`、`CHANGELOG.md`、`pyproject.toml`、`__init__.py`、`uv.lock`。清單在寫檔前輸出，`--dry-run` 輸出相同清單列（不含關閉新票命令）。

先以 `--dry-run` 預檢，看過清單後再另一次呼叫實建，不把兩者串在同一個命令。串在一起時清單尚未被讀到，票已建成。

```bash
ticket create ... --dry-run   # 第一次呼叫：看清單
ticket create ...             # 第二次呼叫：確認不重複後實建
```

候選建立時間以 ticket md 檔案 birth time（fallback mtime）判定，frontmatter `created` 僅日期粒度不足以支撐 60 分鐘級窗口。

### --allow-duplicate 旁路

被 Tier 2 擋下先問：是同 turn 重複 spawn 嗎？是 -> 放棄本次建立；否（失誤後刻意重建）-> 加 `--allow-duplicate`。依據：Tier 2 用三條件交集（高相似 + 60 分鐘短窗口 + 未完成）鎖定 ghost 雙執行流同 turn 重複 spawn 的簽名，同時排除真實兄弟票、batch 同質模板、合法重做已完成票等誤報情境。

```bash
# 失誤後刻意重建近似 Ticket 的合法情境
ticket create --wave 1 --action "實作" --target "XXX" --allow-duplicate \
  --decision-tree-entry "..." --decision-tree-decision "..." --decision-tree-rationale "..."
```

使用 `--allow-duplicate` 時放行建立，並在 stdout 標註 `[INFO] --allow-duplicate 已啟用，略過同窗口高相似度阻擋`。

> **batch-create 差異**：`batch-create` 不印上述清單，僅套用同版本、標題加 what 相似度的 `[WARNING]` 警告，**不套用** Tier 2 阻擋層——批次內部同質性高，阻擋誤報風險大。

## 可攜問題分流硬閘門

`--where` 提供的路徑（逗號分隔的 where.files）非空且**全數**以 `.claude/` 開頭時，判定為「可攜問題」：替換掉專案名稱與路徑後仍成立、根源在框架通用資產的問題（見 `framework-issue` skill〈決策入口〉）。此類問題的合法收件方是 canonical framework issue（`tarrragon/claude`），非本地 ticket；命中時 `[ERROR]` + `exit 1` 阻擋，須附 `--dedup-checked` 查重結論才放行。

| 情境 | 行為 |
|------|------|
| where.files 含任一非 `.claude/` 路徑（如 `lib/`、`src/`、`test/`） | 不觸發，正常建票 |
| where.files 全數 `.claude/` 下 + 未帶 `--dedup-checked` | 阻擋，印出查重指令範本與二擇一處置 |
| where.files 全數 `.claude/` 下 + `--dedup-checked ""`（空字串） | 阻擋（只給旗標不給結論仍視為未查重） |
| where.files 全數 `.claude/` 下 + `--dedup-checked <issue號>` | 放行 |
| where.files 全數 `.claude/` 下 + `--dedup-checked` 值非 none 且非 issue 參照（如 `no`、`-`、`0`、`n/a`） | 阻擋（`PORTABLE_ISSUE_DEDUP_VALUE_INVALID`） |
| where.files 全數 `.claude/` 下 + `--dedup-checked none` 未附 `--dedup-keywords` | 阻擋（`PORTABLE_ISSUE_DEDUP_KEYWORDS_MISSING`） |
| where.files 全數 `.claude/` 下 + `--dedup-checked none --dedup-keywords "k1" "k2"` | 放行；關鍵字逐字寫入新票 Problem Analysis〈查重紀錄〉 |

`--dedup-checked` 的值即查重結論本身（命中的 issue 號如 `#102`，或確認未命中的 `none`），不是純存在性旗標。`none` 須附 `--dedup-keywords`（一至多組查重所用關鍵字）：未查重填 `none` 與已查重得 `none` 在票面無從區分，關鍵字留在〈查重紀錄〉供覆核。值只接受 `none`（大小寫與空白不拘）或 issue 參照：`#N`、`N`、`owner/repo#N`，可逗號分隔多個（如 `tarrragon/claude#102,#105`）；其他值一律阻擋。附 `--dedup-keywords` 時 create 會以子程序執行 `section_comment.py dedup`，把命中 issue（號碼＋標題）寫入〈查重紀錄〉供覆核；命中與否不阻擋建票。dedup 失敗（離線、逾時、非零退出）時建票照常，〈查重紀錄〉寫「查重未完成：<錯誤摘要>」並於 stderr 警告。部分 token 查詢失敗時，保留已有的命中，並標「查重部分未完成」。範例：`--dedup-checked none --dedup-keywords "關鍵字一" "關鍵字二"`。

**命中 issue 不等於不該建票**：`framework-issue` skill 的核心模型是「ticket 記執行，issue 記問題」。命中既有 issue 後要先判斷本票性質：

| 本票性質 | 命中 issue 時的處置 |
|---------|---------------------|
| 記錄/分析問題本身（問題可完整寫進 issue 文字，如 ANA/DOC） | 以 `observe` 附加既有 issue，**不建本地票** |
| 執行程式碼變更（修改 `.claude/`），**只適用主控方** | issue 號本身就是查重結論，**仍應建票**，加 `--dedup-checked <issue 號>` 放行 |
| 執行程式碼變更，本專案是 consumer | **不建修改 `.claude/` 的本地票**（下次 sync-pull 會覆蓋）：到 issue 回報，以 `observe` 附加既有 issue 或開新 issue，附 `.claude/VERSION` |

角色判定見 `framework-issue` skill `references/escalation-flow.md`〈角色：主控方與 consumer〉。

```bash
# 查重指令範本（阻擋訊息會原樣印出）
uv run --no-project .claude/skills/framework-issue/scripts/section_comment.py dedup \
  --keywords "關鍵字一" "關鍵字二"

# 情境 a：本票只記錄/分析問題 → 命中既有 issue 以 observe 附加，不呼叫 create
uv run --no-project .claude/skills/framework-issue/scripts/section_comment.py observe \
  <issue-ref> --body "..."

# 情境 b：本票要執行程式碼變更 → 命中 issue 仍建票，issue 號即查重結論
ticket create --wave 3 --action "修復" --target "XXX" \
  --where ".claude/hooks/foo.py" \
  --dedup-checked "#102" \
  --why "..."
```

只做路徑層級的機械判準（where.files 是否全數 `.claude/` 開頭），不判斷 why 欄語意、同根因計次、或本票是分析票還是執行票；這些需要語意判斷，誤擋成本高會推高建票摩擦力，故不在此閘門範圍——判斷交還給建票者，訊息只負責把分流提問講清楚。

## 版本範圍凍結硬閘門

`docs/todolist.yaml` 的版本條目新增選填欄位 `scope`（值 `frozen`；缺席即開放，向後相容）。目標版本 `scope: frozen` 時，判定為「範圍已凍結不再收新根票」——與可攜問題分流閘門同形：預設路徑（建票）需被硬擋，逼出「這張票該不該進這個版本」的判斷，非靜默流入既有池。僅套用於**根票**；`--parent` 子票繼承父票版本，屬已在範圍內工作的細分，不經此閘門。`--version` 明示指向凍結版本仍須經過，避免習慣性繞過。

| 情境 | 行為 |
|------|------|
| 目標版本 `scope` 欄位缺席或非 `frozen` | 不觸發，正常建票 |
| 目標版本未凍結 + `--scope-blocker "<理由>"` | 正常建票，`[WARNING]` 提示版本未凍結：這個阻擋只在發該版本時檢查，要擋的是已凍結版本時以 `--version` 指定 |
| `--coordination`（協調票） | 放行，協調票不計入版本範圍；版本凍結時印「免凍結檢查」，不寫入 `scope_blocker` |
| `--coordination` + `--scope-blocker "<理由>"`（不論是否凍結） | 放行並寫入理由，`[WARNING]` 提示協調票不需要此旗標，寫入後會擋下該版本的發版 |
| 目標版本 `scope: frozen` + 未帶 `--scope-blocker` | 阻擋，印出相對凍結版本計算的溢出目標與二擇一處置 |
| 目標版本 `scope: frozen` + `--scope-blocker ""`（空字串） | 阻擋（只給旗標不給理由仍視為未給） |
| 目標版本 `scope: frozen` + `--scope-blocker "<理由>"` | 放行（`[WARNING]` 印出放行理由） |
| `--parent <父票 ID>`（子票） | 不經此閘門，繼承父票版本 |

`--scope-blocker` 的值即放行理由本身，不是純存在性旗標，須帶非空文字才放行；放行時理由同時持久化為 frontmatter `scope_blocker` 欄位（選填字串），供發版側後續查詢「哪些票是被明確放行進已凍結版本」，`ticket track full` 可直接查看。

`--version` 指向的版本狀態須為 `planned` 或 `active` 才收票（`completed` 仍拒）；情境 b 改投的溢出目標版本若尚未在 todolist.yaml 註冊，登記為 `planned` 即可直接建票，不須等該版本轉為 `active`。

**溢出目標計算**（相對被擋下的凍結版本本身；WRAP canonical #55 定案：優先路由至最近的開放後繼版本，未命中才依 `_FEAT_ACTIONS` 分類算 patch+1／minor+1）：

| 條件 | 溢出目標 |
|------|---------|
| todolist.yaml 中存在版本號大於基準、狀態為 `planned` 或 `active`、且未 `scope: frozen` 的版本 | 路由至其中最小者（開放後繼優先，避免建議未註冊版本的噪音）；新功能只取其中 patch 為 0 者 |
| 無開放後繼 + IMP 且 `--action` 屬新功能動詞（實作/新增/建立/開發） | minor+1.0（如 `0.1.0` → `0.2.0`） |
| 無開放後繼 + 其餘（含修復/改善/分析/文件） | patch+1（如 `0.1.0` → `0.1.1`） |

```bash
# 情境 a：todolist.yaml 中 0.1.0 標記 scope: frozen，直接建票被阻擋
ticket create --wave 3 --action "新增" --target "XXX" \
  --where "<path>" --why "..."
# [ERROR] VERSION_SCOPE_FROZEN: 版本 0.1.0 已標記 scope: frozen...
#   建議溢出目標: 0.2.0（新功能歸下一個小版本...）

# 情境 b：改投溢出目標版本（該版本須先在 todolist.yaml 註冊）
ticket create --version 0.2.0 --wave 1 --action "新增" --target "XXX" \
  --where "<path>" --why "..."

# 情境 c：必要 bugfix 須進已凍結版本，附放行理由
ticket create --wave 3 --action "修復" --target "XXX" \
  --where "<path>" \
  --scope-blocker "阻擋發佈的回歸缺陷，須在 0.1.0 修復" \
  --why "..."
```

只做 `scope` 欄位的機械檢查，不判斷 why 欄語意或票的緊急程度；`--scope-blocker` 的理由是否合理留給後續審查（如版本回顧），閘門本身不做語意判斷。

## 指向 ANA 的耦合後果提示

ANA 掛著非終態 children 時不能 complete，被 blockedBy 的 ANA 不 complete，依賴它的票就一直等。建票當下命中下列三種情況時，stdout 印一行 `[HINT] ...`（受眾含模型，stderr 對模型不可見），**只提示、不阻擋、exit code 不變**：

| 情況 | 提示內容 |
|------|---------|
| `--parent <ANA>`，ANA 所在版本 `scope: frozen`，且未帶 `--scope-blocker` | 子票版本繼承父票、會落在凍結版本內；落地屬後續版本者改用 `--version <目標版本> --source-ticket <ANA-ID>`，屬本版範圍的拆票維持 `--parent` 並加 `--scope-blocker <理由>` |
| `--parent <ANA>`，且該 ANA 已被其他非終態票 blockedBy | ANA 將保持開啟到本票終態；列出 N 張 blockedBy 本 ANA 的票 |
| `--blocked-by <ANA>`，且該 ANA 有非終態 children | 列出 ANA 的非終態 children；本票等到它們全部終態後 ANA 才能 complete |

父票或 blockedBy 目標不是 ANA、ANA 無 blockedBy 依賴者、ANA 的 children 皆已終態時不提示。`ticket track set-blocked-by`（replace／`--add`，不含 `--remove`）指向有非終態 children 的 ANA 時同型提示。

## --source-ticket 參數（衍生關係）

`--source-ticket <SOURCE-ID>` 用於建立「衍生 Ticket」關係（spawned_tickets），典型場景為執行中發現、結論未要求的獨立工作（獨立 bug、技術債）。ANA 結論要求的落地不屬此參數，改用 `--parent`（PC-091）。

### --discovered-during vs --source-ticket（發現衍生 vs 規劃衍生）

兩者皆記錄衍生血緣，但語意不同、彼此互斥（同給時於任何持久化前 exit 1）：

| 旗標 | 適用情境 | 上游主題的意義 | 對 S1 判準的影響 |
|------|---------|---------------|-----------------|
| `--source-ticket` | 規劃衍生：上游本就決定了新票主題的獨立延伸工作（ANA 結論要求的落地用 `--parent`，PC-091；父票拆子票同用 `--parent`） | 主題必然相同 | S1 正常繼承 |
| `--discovered-during` | 發現衍生：執行中撞到跨主題問題，主題取決於撞到什麼，與上游無關 | 只反映「當時剛好在改哪個檔案」 | S1 短路不觸發 |

新票的 `discovered_during` frontmatter 欄位記錄血緣供追溯，但不驅動任何主題指派——S2 檔案叢集判準不受影響，仍依新票自身 `--where` 正常運作（可能命中，也可能未命中）。

### 兩個副作用（顯性契約）

建立新 Ticket 時帶 `--source-ticket <SOURCE-ID>`，CLI 會執行以下兩個副作用：

| # | 副作用 | 寫入位置 |
|---|------|---------|
| 1 | 在**新 Ticket** 設定 `source_ticket: <SOURCE-ID>` 欄位 | 新 Ticket YAML frontmatter |
| 2 | **自動**將新 Ticket ID 追加至 `<SOURCE-ID>` 的 `spawned_tickets` 清單 | source Ticket YAML frontmatter |

副作用 2 為 CLI 自動完成，無需人工編輯 source Ticket；成功時 stdout 顯示 `[INFO] 已自動追加 <new_id> 至 <source_id>.spawned_tickets（雙向關聯）`，失敗時顯示 `[WARNING]` 提示手動檢查。

### 前置驗證（fail-fast）

| 檢查 | 說明 |
|------|------|
| 互斥檢查 | `--source-ticket` 與 `--parent` 不可同時使用（血緣語意不同） |
| ID 格式 | 沿用 `validate_ticket_id` |
| 存在性 | source Ticket 必須存在，否則拒絕建立 |
| 狀態提醒 | source 狀態為 `completed` 時輸出 WARNING，仍允許建立 |

### --parent vs --source-ticket 對比表

| 面向 | `--parent` | `--source-ticket` |
|------|-----------|-------------------|
| 語意 | 血緣關係（直系子任務） | 衍生關係（副產品 / 延伸） |
| 關係欄位 | `parent_id` + `<parent>.children[]` | `source_ticket` + `<source>.spawned_tickets[]` |
| Complete 阻擋 | 父 Ticket 被未完成 children 阻擋（永遠） | 非 ANA source：不被 spawned 阻擋（獨立排程）；ANA source：仍阻擋——`lifecycle.py` 的 `_handle_ana_spawned_confirmation` 確認關卡與 `acceptance_auditor.py` 的 `validate_spawned_tickets_completed`稽核 FAIL 皆為現行已定案設計（hook 層 `ana_spawned_checker` 已退場為 warn-only，但阻擋機制本身未隨之移除，詳見 `field-semantics.md`〈阻擋語意對照表〉現況分層說明） |
| 序號規則 | 自動子序號（如 `<id>.1`） | 獨立 Ticket ID（不繼承序號） |
| 版本歸屬 | 必然與父票同版本（子票 ID 含父票 ID） | 由 `--version` 決定，可建在後續版本 |
| 使用時機 | 功能拆分、ANA 結論要求且屬本版範圍的落地（PC-091 路線） | ANA 結論要求、依〈兩期〉排入後續版本的落地（在目標版本建根票）；規劃波建的本版執行期票（可附規劃票血緣）；執行中發現獨立 bug / 技術債（PC-073 殘存範圍） |
| 典型場景 | ANA Solution 落地為本版的 IMP/DOC | ANA 落地排入下一個 minor；執行 IMP/DOC 中發現 bug/技術債另開單獨追蹤 |
| 決策樹參數 | 可省略（繼承自 parent） | 不可省略（root ticket 規則） |

> **判別問題**：新 Ticket 是上游 ANA 結論「要求」的落地，還是執行中「衍生」的副產品？落地票屬於哪個版本？
> - ANA 結論要求、屬本版範圍的落地 → `--parent <ANA-ID>`（PC-091）
> - ANA 結論要求、依 `.claude/pm-rules/version-progression.md`〈兩期：規劃期與執行期〉排入後續版本的落地 → `--version <目標版本> --source-ticket <ANA-ID>`（目標版本未登記先登記）
> - 執行中發現的獨立技術債 → `--source-ticket <CURRENT>`（PC-073 殘存範圍）
>
> 完整決策樹與用戶情境對照表：`.claude/skills/ticket/references/field-semantics.md`「欄位選擇決策樹」。
> 規則來源：`.claude/pm-rules/ticket-lifecycle.md`「ANA Ticket 落地下游血緣選擇」與 PC-091（ANA 落地）+ PC-073（執行中發現）。
