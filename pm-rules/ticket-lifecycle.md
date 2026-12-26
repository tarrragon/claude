# Ticket 生命週期流程

> 操作指南：.claude/skills/ticket/SKILL.md
> AskUserQuestion 規則：.claude/pm-rules/askuserquestion-rules.md

---

## 狀態定義

```
pending → claim → in_progress → complete → completed
                                    ↑ release → blocked → 升級 PM
```

| 狀態 | 允許操作 |
|------|---------|
| pending | claim |
| in_progress | complete, release |
| completed | 就地修正（不變更狀態）或建立修正子 Ticket；合併失敗或誤結案時 restore |
| blocked | claim（重新認領） |

> **completed 修正規則**：completed 預設不回退；只有 complete 之後合併失敗或誤結案時，以 `ticket track restore <id> --reason <理由>` 退回 in_progress。
> 完成後才發現的新問題仍走「完成後發現」流程：`.claude/pm-rules/execution-discovery-rules.md` 3.5-B 層。

---

## 階段-標準流程總覽

| 階段 | 強制規則 | AskUserQuestion |
|------|---------|----------------|
| **建立** | 必須用 `/ticket create`，禁止直接寫 .md | 任務拆分確認（認知 > 10） |
| **建立後** | 建立通過硬閘門即寫 `creation_accepted: true`；品質審核（acceptance-auditor + system-analyst 並行）對命中觸發條件的票為必審（P0/P1、跨模組、框架資產、ANA 落地 IMP），其餘由 PM 判斷，無機械閘門 | - |
| **認領** | 阻塞依賴檢查 + **5W1H 待定義欄位補全（強制）** + **簡化 WRAP 三問（W/A/P，強制）** | - |
| **執行** | 錯誤強制派發 incident-responder；日誌必填 | - |
| **驗收** | **主動勾選驗收條件**（`check-acceptance`）→ acceptance-gate-hook 事後驗證 | **驗收方式確認**（標準/簡化/先完成後補） |
| **完成** | 所有驗收條件已勾選後執行 `/ticket track complete`；complete 後處理 #17（錯誤學習） | **後續步驟選擇** |
| **收尾** | PM 主動告知變更狀態 + 查詢待處理 | **Wave 收尾確認** |

> 各階段詳細規則：.claude/references/ticket-lifecycle-phases.md

---

## Ticket 建立強制規則

| 規則 | 說明 |
|------|------|
| 必須使用命令 | `/ticket create` |
| 唯一存放路徑 | `docs/work-logs/v{version}/tickets/` |
| 子任務建立 | `/ticket create --parent {parent_id}` |
| 任務層級判斷 | 因執行現有 Ticket 產生 → 子任務；獨立問題 → 新任務鏈 |
| **ANA 衍生 Ticket 溯源驗證** | **AC 必須 1:1 對應來源 ANA Solution 修改項（PC-041）** |
| **骨架/references 雙向檢查** | where.files 必須同時列骨架索引路徑與 references 實質路徑（詳見 `.claude/methodologies/atomic-ticket-methodology.md` §「where.files 撰寫指引：拆分檔案配對」） |
| 實作票備妥核對 | 建票時不要求票面完整；選入版本範圍之後、凍結或派發之前，依〈實作票備妥標準〉（`.claude/references/implementation-ticket-readiness.md`）逐項核對 |

### ANA 衍生 Ticket 溯源驗證（強制）

> **來源**：PC-041 — 分析 Ticket 結論的落地執行不完整，PM 只執行部分項目就標記完成。

從 ANA Ticket 衍生執行 Ticket 時，建立階段必須執行溯源驗證：

| 步驟 | 動作 | 說明 |
|------|------|------|
| 0 | 建立 FR↔Ticket 覆蓋矩陣（有 source spec 時） | 列出 source spec 所有 FR 及驗收標準數，逐一標記「覆蓋 ticket ID」或「本版不覆蓋（附理由）」，確認每個 FR 驗收標準有對應 ticket AC |
| 1 | 列出 ANA Solution 所有修改項 | 逐項列出，不遺漏 |
| 2 | 合併背景代理人分析結果 | 等待通知或查閱 output |
| 3 | 建立執行 Ticket 的 AC | 每個修改項對應一條 AC |
| 4 | 交叉驗證覆蓋率 | AC 合集覆蓋 Solution 所有項 = 100% |

**禁止行為**：

| 禁止 | 原因 |
|------|------|
| 依記憶建立 AC，不逐項對照 Solution | 容易遺漏（PC-041 根因） |
| 背景代理人未完成就建立執行 Ticket | 延遲分析結果被跳過 |
| 執行 Ticket AC 比 ANA Solution 少 | 修改不完整，驗收失效 |

---

## 建立後審核流程

`/ticket create` 通過硬閘門（欄位清單驗證、可攜問題查重、重複偵測）後，直接寫入 `creation_accepted: true`；認領不再有 `creation_accepted` 閘門（原 UserPromptSubmit 閘門只解析使用者輸入文字，從未檢查到代理人經 Bash 執行的 claim，已於 2026-10-14 移除，`track accept-creation` 同步移除）。2026-10-14 之前建立的票，此欄位值不具意義（多為 false），不回填。

以下審核不再由閘門強制。符合下列任一條件的票，PM 必須在派發前完成審核並將結果記入票面；其餘的票由 PM 依風險判斷是否派發。審核結果不影響認領。

**Why**：原條文寫明強制，但唯一的機械強制點（認領前的 creation_accepted 閘門）從未檢查到真實的 claim；一個版本共 397 張票，實測無一張有審核紀錄。條文與實際不一致時，讀者無從分辨哪些「強制」是真的。改為以具體條件界定必審範圍，讓義務可以查核。

**Consequence**：只寫「視需要」而不列條件，等同刪除本流程；高風險票的設計缺陷（範圍錯、驗收不可驗）會到執行中才被發現，屆時必須改範圍或重開。

### 觸發條件

| 條件 | 必審 |
|------|------|
| 優先級為 P0 或 P1 | 是 |
| where.files 跨兩個以上模組或架構層 | 是 |
| 修改 `.claude/` 框架資產（rules／pm-rules／skills／hooks／lib） | 是 |
| 由 ANA 結論落地的 IMP（`--parent` 或 `--source-ticket` 指向 ANA，見〈ANA Ticket 落地下游血緣選擇〉） | 是 |
| 其他 | PM 判斷 |

**Action**：建票後對照上表；命中任一列即並行派發下方兩位審核者，未通過依「判定標準」處理後再派發執行。

### 審核內容

| 審核者 | 面向 | 檢查項目 |
|--------|------|---------|
| acceptance-auditor | 品質 | 驗收條件 4V 合規、where.files 完整性（含骨架/references 配對完整性）、數字正確性 |
| system-analyst | 設計 | 設計合理性、重複實作檢查、範圍適當性 |

### 審核流程

```
/ticket create → creation_accepted: true（硬閘門已通過）
    |
    v
[命中觸發條件：必審／其餘：PM 判斷] 並行派發 acceptance-auditor + system-analyst
    |
    v
彙整結果 → 通過（無高/中缺陷）→ 可認領
         → 未通過 → 修正 → 重新審核
```

### 判定標準

| 缺陷等級 | 判定 | 處理 |
|---------|------|------|
| 無/僅低缺陷 | 通過 | 可認領 |
| 中缺陷 | 不通過 | PM 修正後重新審核或確認 |
| 高缺陷 | 不通過 | 必須修正後重新審核 |

### 豁免條件

| 條件 | 說明 |
|------|------|
| 已審核父 Ticket 的子任務 | 範圍已確認，可跳過 |

> 來源：PC-002 錯誤模式 — Ticket 建立後未經審核直接派發

---

## 驗收流程

| 任務類型 | 驗收深度 |
|---------|---------|
| IMP/ADJ/TDD Phase/複雜/安全 | 完整驗收（acceptance-auditor） |
| DOC/簡單（任務範圍單純） | 簡化驗收 |

### Complete 前主動勾選驗收條件（強制）

> **來源**：用戶反饋 — 每次 complete 都被 CLI 擋回才補勾驗收條件，浪費 context 和耐心。

PM 執行 `ticket track complete` **前**，必須先主動勾選所有驗收條件。禁止依賴 CLI 的錯誤提示才補勾。

**強制步驟順序**：

```
任務執行完成
    |
    v
Step 1: 逐條確認驗收條件已滿足
    |
    v
Step 1.5: [IMP/ADJ] error-pattern 衝突檢查（PC-052 預防）
    |       列出修改的核心函式/模組 → /error-pattern query <函式名>
    |       有衝突 → 暫停，評估是否需調整方案
    |       無衝突 → 繼續
    |
    v
Step 2: 執行 ticket track check-acceptance <id>
    |
    v
Step 3: 執行 ticket track complete <id>
    |
    v
acceptance-gate-hook 事後驗證（最後防線）
```

### Complete 前 error-pattern 衝突檢查（IMP/ADJ 強制）

> **來源**：PC-052 — 修改核心函式完成後，才發現 IMP-049 已記錄相同修改失敗 2 次。如果 complete 前查詢 error-pattern，問題在驗收階段就能攔截。

**觸發條件**：IMP 或 ADJ 類型 Ticket 執行 complete 前。

**執行方式**：

| 步驟 | 動作 | 範例 |
|------|------|------|
| 1 | 列出 Ticket 修改的核心函式/模組 | `run_hook_safely`, `sys.exit` |
| 2 | 用每個名稱查詢 error-pattern | `/error-pattern query run_hook_safely` |
| 3 | 檢查是否有衝突 | 找到 IMP-049 警告不要修改 |
| 4a | 有衝突 → 暫停 complete，評估方案 | WRAP 決策或調整修改 |
| 4b | 無衝突 → 繼續正常 complete | — |

**與認領時查詢的差異**：

| 時機 | 查詢重點 | 目的 |
|------|---------|------|
| 認領時 | 問題描述關鍵字 | 了解歷史上類似問題的處理方式 |
| complete 前 | 修改的核心函式名 | 確認修改不與已知失敗經驗衝突 |

**豁免條件**：DOC/ANA/REF 類型 Ticket（不涉及程式碼修改）。

**禁止行為**：

| 禁止 | 說明 |
|------|------|
| 直接執行 complete 不先 check-acceptance | 會被 CLI 擋回，浪費 context |
| 被擋回後才補勾 | 應主動確認，不依賴被動提醒 |

---

## Acceptance 設計規範

### 核心原則：Complete-Time Verification Semantics（L3-b 後）

Acceptance 欄位表達的是 **complete 時的驗收條件**，而非 claim 時的早期回饋。

**為何**：實作 L3-b 策略 B 後，claim 階段移除 AC verification，所有驗收測試延遲到 complete。若 acceptance 寫「npm test 100%」，應理解為「complete 時驗收 npm test 100% 通過」，而非「claim 時驗證」。

**邊界**：
- **包含測試驗收的 acceptance**（如「npm test 全綠」「pytest 通過」）→ **complete-time** 驗收條件，應明示驗收時機
- **包含中間檢查點的 acceptance**（如「檔案結構驗證」「linter 無錯誤」）→ 可在 claim 驗證，亦可延遲至 complete（建議明示時機避免歧義）
- **包含功能行為的 acceptance**（如「3 個檔案的測試通過」「特定模組無回歸」）→ 建議明示驗收範圍（相對檔案測試 vs 全套件）

### Action：撰寫 acceptance 的操作步驟

撰寫新 ticket acceptance 時依序執行：

1. **判斷時機**：本 acceptance 是 complete-time 驗收（測試類）還是中間檢查點（檔案結構 / lint 類）
2. **明示時機**：對測試類前綴「complete 時驗收：」；對中間檢查點明示「claim 後驗證：」或省略
3. **明示範圍**：避免「全套件」字面（PC-078 並行衝突）；改用「相關檔案測試 (X.test.js)」或「complete 時驗收 npm test」
4. **對照反模式與有效範例**：執行前 Read `.claude/pm-rules/ticket-body-schema.md` `## Acceptance 欄位設計指引`（含完整反模式對照表 + IMP/DOC/ANA 三類有效範例，單一權威源）

> **DRY 分工**：本檔保留語義原則與 Action 步驟；具體反模式對照表與範例集中於 `ticket-body-schema.md` 避免雙處維護漂移

### 歷史遷移

- **L3-b 前（舊 acceptance）**：「npm test 100%」表達「claim 時驗證全套件」 → 經 DOC ticket 清理，改為 complete-time 語義
- **L3-b 後（新 acceptance）**：所有新建 ticket 遵循 complete-time 語義；既有 completed 的 ticket 作為歷史紀錄保留

---

## AC 漂移偵測（claim 階段）

> **來源**：PC-055 — Ticket AC 與實況漂移未被系統偵測。PROP-010 Phase 1 MVP 透過兩項自動機制防護。
>
> **claim 預設變更（重要）**：原 claim 自動執行 AC verification（含 npm_test_pass 模板跑全套件 npm test）會在同 wave 並行 claim 時造成 PC-078 衝突。依 ANA 共識（linux + basil + bay 三視角），claim 預設**不執行** AC verification；需明示 `--verify` 旗標才啟用（保留除錯場景）。Stale 警告（>= 7 天）不受影響仍預設啟用。
>
> **Why**：claim 是狀態切換動作，不應綁全域測試副作用；同 wave 並行 claim 必然撞 Jest 暫存 / git stash 中間狀態。
>
> **Consequence**：原預設行為已造成多次 false test failure。新預設改為「不執行 verification」+「明示 --verify 啟用」，將決策權交回 PM。如需單獨執行 AC 驗證（不 claim），另拆出 `ticket track verify <id>` 子命令補足查詢缺口。
>
> **Action**：日常 claim 直接 `ticket track claim <id>`；除錯/AC 漂移巡檢場景才用 `ticket track claim <id> --verify`。
>
> **觸發時機**：執行 `ticket track claim <id> --verify` 時，CLI 觸發 AC 驗證 + stale 警告。未帶 `--verify` 時僅輸出 stale 警告。

### 機制總覽

| 機制 | 實作位置 | 觸發條件 | 來源 Ticket |
|------|---------|---------|------------|
| AC 自動驗證（opt-in） | `lifecycle.py` / `claim_verification.py` | `--verify` 旗標明示啟用後執行可機器驗證項 | claim 預設變更 |
| Stale 年齡警告（預設啟用） | `lib/staleness.py` | Ticket 建立距今 >= 7/14/30 天 | Stale 警告 |

### Claim 時三決策路徑

claim 命令整合上述兩機制後，PM 面對的決策空間為：

| 情境（驗證結果 + 年齡） | CLI 行為 | PM 三選一決策 |
|-----------------------|---------|--------------|
| S1: AC 全未達成 + fresh (<7d) | 通過，直接進入 in_progress | 無需決策 |
| S2: AC 部分未達成（N/A 或跳過） | 輸出結果，問 y/n | **繼續 claim** / **取消** |
| S3: AC 部分已達成（外溢） | 輸出已達成明細，問 y/n | **繼續 claim（重做）** / **取消後轉 complete** |
| S4: AC 全部已達成（S4） | **拒絕 claim**，提示改用 complete 記錄外溢 | **轉 complete** / **取消** |
| 任一 + stale WARNING (>14d) | claim 前輸出 WARNING，續接上述 y/n | 同上 + 考慮重新規劃 |
| 任一 + stale CRITICAL (>30d) | claim 前強烈警告「標記 stale 或重新規劃」 | 同上 + 建議拆分/關閉 |

**三選一決策總綱**：

| 決策 | 適用情境 | 後續動作 |
|------|---------|---------|
| 繼續 claim（y） | AC 未達成或部分達成屬預期 | 正常進入 in_progress |
| 取消（n） | 疑似外溢或規格需重評估 | 暫緩 claim，重新評估 Ticket |
| 轉 complete | AC 已全部或多數被上游 Ticket 外溢達成 | `check-acceptance --all` → `complete` 並 append-log 記錄外溢來源 |

### 實例範例

**範例 A：Ticket 已達成（外溢）**

```
# 情境：某 ticket pending 18 天，PC-055 觸發案例。
# 上游某 ticket 的重構已順帶修復 AC[0]「測試全綠」和 AC[1]「lint 0 warning」。

$ ticket track claim {ticket_id} --verify   # 須 opt-in
[WARNING] Ticket 建立已 18 天，超過 14 天警告閾值
[AC 驗證] 解析 4 條 AC，執行 2 條可機器驗證：
  [x] AC[0] 測試全綠（npm test 0 failure）— 已達成（外溢）
  [x] AC[1] lint 0 warning — 已達成（外溢）
  [-] AC[2] 補 worklog — 無法自動驗證
  [-] AC[3] 文件更新 — 無法自動驗證
[S3] 部分 AC 已達成。繼續 claim (y) / 取消 (n)? n

# PM 選擇 n → 改用 complete：
$ ticket track append-log {ticket_id} "AC[0-1] 由上游 ticket 外溢達成，AC[2-3] 手動確認"
$ ticket track check-acceptance {ticket_id} --all
$ ticket track complete {ticket_id}
```

**範例 B：Ticket 尚未達成（正常 claim）**

```
# 情境：某 ticket 昨天建立，AC 要求實作新功能。

$ ticket track claim {ticket_id} --verify   # 須 opt-in
[AC 驗證] 解析 3 條 AC，執行 1 條可機器驗證：
  [ ] AC[0] 新指令 `track snapshot` 可執行 — 未達成
  [-] AC[1] 整合測試通過 — 待實作後驗證
  [-] AC[2] 文件更新 — 無法自動驗證
[S2] AC 未達成。繼續 claim (y) / 取消 (n)? y
[OK] claim 成功，進入 in_progress
```

### PM 行為規範

| 行為 | 強制性 |
|------|-------|
| 不可跳過 claim 時的 AC 驗證輸出 | 強制閱讀 |
| S3/S4 情境不可直接 y 重做 | 強制評估是否為外溢 |
| CRITICAL 級 stale 警告不可忽略 | 強制決定「繼續 / 拆分 / 關閉」 |
| 轉 complete 時必須 `append-log` 記錄外溢來源 | 強制，保留追溯 |

### 豁免條件

| 條件 | 處理 |
|------|------|
| 預設（無 `--verify`） | 跳過 AC 驗證直接 claim，避免 PC-078 並行衝突（新預設） |
| `--verify` 旗標 | 明示啟用 AC 驗證，保留除錯/AC 漂移巡檢場景（新增） |
| `ticket track verify <id>` 子命令 | 單獨執行 AC 驗證，不變更 ticket 狀態（與 claim 解耦，補足查詢缺口） |
| `--yes` 旗標 | 配合 `--verify` 使用，自動選 y 繼續；S4 仍拒絕（S4 優先於 --yes） |
| 無可機器驗證 AC 的 Ticket | `--verify` 啟用時 CLI 輸出「無可驗證項」，不阻擋 claim |

> AC 驗證實作細節：`.claude/skills/ticket/ticket_system/commands/claim_verification.py`
> Stale 閾值常數：`.claude/skills/ticket/ticket_system/lib/staleness.py`（7/14/30 天）
> PC-055 完整症狀與根因：`.claude/error-patterns/process-compliance/PC-055-ticket-ac-drift-undetected.md`

---

## 完成階段錯誤學習驗證

`ticket track complete` 執行前，acceptance-gate-hook 會自動檢查是否有新增 error-pattern，並輸出場景 #17 提醒。

**強制時序**：先執行 complete，後處理 #17（避免死鎖）。

| 條件 | 處理 |
|------|------|
| 有新增 error-pattern | complete 後執行 AskUserQuestion #17 |
| 無新增 error-pattern | 跳過 #17，正常完成 |

> 執行時序詳細說明和死鎖防護：.claude/references/ticket-lifecycle-phases.md（完成階段錯誤學習驗證章節）
> 場景定義：.claude/pm-rules/askuserquestion-rules.md（場景 #17）

---

## Complete 後 cleanup checklist（PC-149）

> **Why**：`ticket track complete` 呼叫當下即以隔離索引**自動提交**本票 md / worklog index（精準路徑，不夾帶 WIP，不觸碰共用 index，成功時 stdout 印出 commit SHA），不需 PM 手動執行 commit；但**仍不會清理已合併的 worktree**（見 `.claude/skills/ticket/references/track-command.md`〈complete 副作用：ticket metadata 與程式碼變更恆分兩個 commit〉）。session 邊界處長期累積會造成 worktree 殘留缺口（一次審計發現 8 個 worktree 殘留，最久 35 天）。
>
> **範圍含本次被解鎖的票**：auto-commit 涵蓋本票 md、worklog index，以及本次 complete 以 cascade 或反向 blockedBy 解鎖、且 save 成功的票檔（可跨版本），commit body 列出被解鎖的票 ID。**Why**：解鎖寫入屬於 complete 的連帶寫入；若只寫磁碟不提交，被解鎖的票會一直留在工作區，可能被他人的提交吸入，或被 restore 回 blocked，使歷史留下半套關係。**邊界**：只收本次寫入的票檔；未被本次寫入的 children 與 siblings 不進入提交範圍。被解鎖票整檔提交時，若該票有他人未提交的修改，會一併帶入；所有 CLI 寫入都會自動提交，且直接 Edit 票檔被 hook 擋下，這種殘留只會來自提交失敗的票，風險低。
>
> **Consequence**：未清理 worktree 會造成 disk / 視圖污染；PM 若對已由 CLI 自動提交的檔案再手動 `git commit`，會在共用 index 上裸 commit，正是隔離索引機制要消除的路徑（禁止此動作）。
>
> **Action**：complete 後依下表逐項處理。Hook 層已有對應提醒，本 checklist 是規則層雙保險。

| 步驟 | 動作 | Hook 對應提醒 |
|------|------|--------------|
| 1 | 核對 complete 後 stdout 印出的 commit SHA，確認隔離索引已自動提交（無需手動 `git commit`） | complete CLI stdout 直接輸出 `[Auto-commit] 已隔離提交 ... (<SHA>)` |
| 2 | 想讓 ticket metadata 與程式碼變更合併成單一 commit：改用 `ticket track complete <id> --no-stage` 完整跳過本次 auto-commit，票 md 留在 working tree 未提交，再與程式碼變更一併 `git add` 後裸 commit（無 pathspec） | `--no-stage` flag 保留 auto-commit 導入前的純 frontmatter 更新行為 |
| 3 | 若 ticket 用 worktree 開發：合併後執行 `git worktree remove <path>` 清理目錄 | `worktree-merge-reminder-hook.py` PostToolUse 階段（擴充後）會輸出 cleanup 建議 |
| 4 | dirty worktree（含未提交變更）先處理變更再移除（或 `--force` 強制移除已備份檔案） | 同 #3 hook 會額外提示 `dirty` 狀態 |
| 5 | 確認 metadata commit 已落地（避免 orphan ticket md） | `session-start-merged-worktree-audit-hook.py` 下次 session 啟動會列出 orphan ticket |

### `--no-stage` 使用時機

| 情境 | 建議 |
|------|------|
| 一般 ticket complete（僅 metadata + body 變更） | 不加 flag，使用 auto-commit 預設行為 |
| 想讓 ticket metadata 與程式碼變更合併成單一 commit | 加 `--no-stage`，完整跳過 auto-commit，事後與程式碼變更一併裸 commit（見上表步驟 2） |
| Hook / lib 修改需與 complete 分開各自獨立 commit | 不加 flag；auto-commit 已保證 metadata 與程式碼變更分屬兩個 commit（見 track-command.md 同節） |

完整覆蓋範圍與語意見 `.claude/skills/ticket/references/track-command.md`〈`--no-stage` 的覆蓋範圍〉。

**驗證**：下次 session 啟動時 `session-start-merged-worktree-audit-hook.py` 兩 section 皆 `suppressOutput=true` 代表已乾淨。

---

## 父 Ticket complete 前置檢查（強制）

> **來源**：`.claude/methodologies/atomic-ticket-methodology.md` 「任務鏈核心哲學 — 父子責任傳遞」+ `.claude/methodologies/ticket-lifecycle-management-methodology.md` 「父 complete 前置條件」。
>
> **範圍邊界**：本節僅涵蓋「子 Ticket 完成度」一項。`ticket track complete` 實際依序檢查的完整清單（含防護類 hook 必含項、驗收記錄、ANA spawn 一致性、5W1H 完整性、Phase 4 審查證據等共 13 項，各項阻擋／警告分級與準備方式）見 `.claude/skills/ticket/references/track-command.md`〈complete 前置清單〉，非僅本節所述的子任務完成度一項。

**核心原則**：父文件完成 ≠ 父責任履行。父 complete 需滿足「所有子 Ticket 已 completed 或 closed」。

### 強制規則表

| 場景 | 父 Ticket 狀態 | PM 行為 |
|------|--------------|--------|
| 子 Ticket 全 completed/closed | 可 complete | 執行 `ticket track complete <父ID>` |
| 任一子 Ticket pending/in_progress/blocked | **禁止 complete** | 繼續處理子 Ticket，父保持 in_progress |
| 父需抽離 context（未準備 complete） | 保持 in_progress | 用 `ticket handoff <父ID>` 而非 `complete` |
| 父 AC 全勾但有子未完成 | **禁止 complete** | AC 勾選是文件完成，非責任履行 |

### 禁止行為

| 禁止 | 原因 |
|------|------|
| 子未完成時強制 complete 父 | 父責任尚未由子履行，違反任務鏈哲學 |
| 將父回退為 pending 等待子 | completed 只能退回 in_progress，且限合併失敗或誤結案；但父未 complete 時保持 in_progress 本身就是等待 |
| 以「只是個 ANA 分析完成了就 complete」為由越過 | ANA 父的責任是「分析結論被解決」，不是「分析報告寫完」 |

### CLI 層強制

acceptance-gate-hook 將於後續實作根任務 complete 前的遞迴子狀態檢查（exit 2 block）。在該 Hook 落地前，本規則由 PM 自律 + 方法論文件約束。

---

## ANA 子分類：研究性 vs 防護性

> **來源**：ANA Reality Test 事實 4 + 多視角審查 / PC-091 路線。

ANA Ticket 分為兩類，差異在於「分析結論是否需要後續實作才算解決」。兩類的 complete 觸發時機不同，混淆會導致 PM 誤認「分析報告寫完就可 complete」。

### 兩類定義與判別準則

| 維度 | 研究性 ANA | 防護性 ANA |
|------|-----------|-----------|
| **定義** | 分析結論本身即為產出（文件/規則/error-pattern/方法論），無需後續實作驗證 | 分析結論需要後續 IMP/DOC 落地執行才算解決，建立 children 追蹤 |
| **判別問題** | 分析報告寫完後，問題是否已被解決？ | 分析報告寫完後，仍有具體實作/修復需要執行？ |
| **children 使用** | 不建 children（或無 children） | 必須建落地票：本版範圍用 children（`--parent <ANA-id>`）；依〈兩期〉排入後續版本者在目標版本以 `--source-ticket <ANA-id>` 建根票（見〈ANA Ticket 落地下游血緣選擇〉） |
| **complete 觸發時機** | 分析結論寫入文件/規則後即可 complete | 本版範圍的 children 全部 completed/closed；排入後續版本的落地票建立後即可 complete（步驟 2.5.2 以 `spawned_tickets` 與回指本票的 `source_ticket` 計入落地數） |
| **典型產出** | error-pattern 新增、方法論補強、規則釐清 | hook 實作修復、系統重構、多個 IMP 落地 |

**判別準則**（建立 ANA 時自問）：

> 「若分析報告今天完成，一週後回頭看，問題是否已被解決？」
> - 是 → 研究性 ANA，分析本身即為解法
> - 否，還需要有人去改程式/改 hook → 防護性 ANA，建 children 追蹤落地

> **盤點/規劃型 ANA 屬防護性（Option A 釐清）**：盤點型 ANA（產出分類處置計畫，如載體盤點）的交付物雖是「計畫」，但**問題（如載體錯置）需後續清理才算解決** → 屬**防護性**，清理落地用 children，ANA 保持 in_progress 直到清理 children 完成。
>
> **陷阱（實測案例）**：勿因「交付物是計畫」誤判為研究性而用 spawned + --yes-spawned 強制完成——「產出計畫」不等於「問題已解決」。判別關鍵是**問題是否已解決**，非「是否產出了文件」。盤點計畫只是解法藍圖，清理執行才解決問題。清理延後時 ANA 跨 round 維持 in_progress（由 `stuck-anas` 追蹤），不強制本輪 complete。詳見 PC-091 v1.2.0。

### 各類範例

**研究性 ANA 範例**：

分析「ANA 路線釐清」（如本 ticket 的 context）——結論是補強方法論文件，分析結論本身即為文件修改。無需建 children，文件更新完成後直接 complete。

```
{ticket_id}（DOC，本 ticket）
  └─ 目的：方法論補強（研究性 ANA 結論落地為文件）
  └─ complete 觸發：文件章節新增完成 + AC 全勾
```

**防護性 ANA 範例**：

分析「hook 誤觸發」——結論需要修改 hook 程式碼（IMP），建立 4 個 children 追蹤。ANA 本身保持 in_progress，等 4 個 children 全部 completed/closed 後才 complete。

```
{ticket_id}（ANA，防護性）
  ├─ {ticket_id}.1（IMP）phase-completion-gate 路徑黑名單擴展
  ├─ {ticket_id}.2（IMP）acceptance-gate 純文件 IMP 訊息差異化
  ├─ {ticket_id}.3（DOC）ANA 路線釐清方法論補強
  └─ {ticket_id}.4（ANA）ticket-quality-gate 觸發來源驗證
     └─ complete 觸發：上述 4 個子 ticket 全部 completed/closed
```

### Complete 觸發時機對照表

| ANA 類型 | children 狀態 | complete 條件 | 被 acceptance-gate-hook 阻擋？ |
|---------|--------------|--------------|-------------------------------|
| 研究性 | 無 children | 分析結論已寫入產出文件 + AC 全勾 | 不阻擋（無 children 不觸發父 complete 前置檢查） |
| 研究性 | 有 children（全 completed/closed） | AC 全勾 + children 全完成 | 不阻擋 |
| 防護性 | children 有 pending/in_progress | **禁止 complete** | **阻擋**（acceptance-gate-hook 父 complete 前置規則） |
| 防護性 | children 全 completed/closed | AC 全勾 | 不阻擋 |
| 防護性 | 落地全數排入後續版本（已在目標版本以 `--source-ticket` 建根票，本版無 children） | AC 全勾 + 落地票已建 | 不阻擋（步驟 2.5.2 的落地數計入 `spawned_tickets` 與回指本票的 `source_ticket`） |

**Why**：acceptance-gate-hook 對所有 type 一視同仁要求 children 進入 TERMINAL_STATUSES。研究性 ANA 因無 children 自然不受此規則影響；防護性 ANA 的阻擋是設計正確——分析結論若未落地即 complete，等同「只診斷不開藥」。

**Consequence**：混淆兩類 ANA 會導致 PM 誤以為「完成分析報告就能 complete 防護性 ANA」，被 hook 阻擋時誤判為 hook bug（該 ANA 的 Problem Analysis 初版即屬此誤解）。

**Action**：建立 ANA ticket 時依判別問題自問並在 how.strategy 標注類型（「研究性」或「防護性」）；若為防護性，在 Solution 完成後立即依〈ANA Ticket 落地下游血緣選擇〉的版本維度建落地票再繼續。

### 防護性 ANA 與 blockedBy 下游的耦合，以及 `--force` 使用條件

**Why**：防護性 ANA 要等全部 children 進入終態才能 complete（見上表）。下游 ticket 若 `blockedBy` 這張 ANA，實際等待的是「ANA 的所有落地都完成」，而非「ANA 的結論寫定」；落地中有一張與下游無關的 child 拖延，下游就被鎖住。

**Consequence**：下游只需要結論卻 blockedBy 整張 ANA，會被無關的落地工作鎖死（曾有案例：某專案的防護性 ANA 因 children 中含長期後續工作而遲遲無法 complete，下游全被阻塞）；為解鎖而對 ANA 直接 `complete --force`，則繞過落地檢查，落地責任靜默消失。

**Action**：

| 情境 | 處置 |
|------|------|
| 下游只依賴 ANA 的結論 | blockedBy 改指產出結論的 child，不指 ANA 本身 |
| ANA 結論寫定、children 已建 | 由 PM 檢視所有 blockedBy 這張 ANA 的下游，逐張判斷並改指具體 child |
| 下游確實依賴全部落地 | 維持 blockedBy ANA（等待全部落地是預期效果） |
| `complete --force` | 只在 children 屬「非前置的後續工作」（不影響結論成立、下游不依賴）時使用；並在 Completion Info 記錄理由（哪些 children 未終態、為何非前置）。hook 會留下稽核紀錄 |

> **權威來源**：多視角審查共識；PC-091 ANA 落地血緣選擇。

---

## ANA Ticket 落地下游血緣選擇（強制）

> **來源**：PC-091 — PM 將 ANA Solution 的「落地行動」建立為兄弟 Ticket（同 Wave 獨立編號），導致血緣斷裂、`tree`/`chain` 看不到延伸鏈。
>
> **2026-05-03 升格**：多視角審查共識——本規則為 ANA 落地唯一指引。PC-073 對 ANA 衍生 IMP 用 spawned 的舊指引已 deprecated。權威語意彙總：`.claude/skills/ticket/references/field-semantics.md`。

ANA 結論要求的落地，不可建立為無血緣的兄弟票；血緣怎麼表達，由落地票所屬的版本決定。

| 場景 | 血緣選擇 | 命令 | ANA complete 時點 |
|------|---------|------|------------------|
| **ANA 結論的落地，屬本版範圍**（規劃期票面寫明本版實作的決策點 ANA：ANA 在凍結前已選入本版範圍，且票面的 acceptance、`how.strategy` 或子主題範圍清單在凍結前已寫明落地於本版，落地票不論規劃期或執行期建立；或執行期讓本版跑不起來而帶 `--scope-blocker`） | **children**（PC-091 路線） | `--parent <ANA-id>`（自動子序號） | children 全部終態 |
| **ANA 結論的落地，依〈兩期〉排入後續版本** | 目標版本的根票，以 `source_ticket` 保留血緣 | `--version <目標版本> --source-ticket <ANA-id>`；目標版本未登記先登記（`.claude/pm-rules/version-progression.md`〈版本登記規則〉），不得停在當前凍結版本 | 落地票建立後即可 complete（步驟 2.5.2 以 `spawned_tickets` 計入落地數） |
| 規劃波建立的本版執行期票（來源是規劃票，不是 ANA；來源是規劃期完成分析的 ANA 時照第 1 列） | 不是 ANA 的落地，是版本契約的工作：本版根票，可附 `--source-ticket <規劃票>` 保留血緣 | 必要票的 `scope_blocker` 由 `.claude/pm-rules/version-progression.md`〈版本生命週期〉「凍結程序」回溯標記（理由寫對應契約項） | 規劃票於凍結時結案；必要票的完成由發版檢查（`scope_blocker`）保證 |
| 執行 Ticket 過程中發現獨立 bug / 技術債（與當前 ticket 無因果，結論未要求） | spawned_tickets | `--source-ticket <CURRENT-ID>`（CLI 自動雙向追加）；版本依〈兩期〉決定 | 不影響來源票 |
| 完全獨立的新需求（非任何上游觸發） | sibling | 不指定 `--parent` / `--source-ticket` | — |

**後續版本落地票被放棄時回寫來源 ANA**：建在後續版本的落地票不帶 `scope_blocker`，可能在該版本規劃時依〈收斂：patch 線與 minor 推進〉規則 4 被放棄，此時來源 ANA 已 complete。關閉 `source_ticket` 指向 ANA 的落地票時，關票理由寫明對該 ANA 結論的處置（改由哪張票或哪個 issue 承接，或結論撤回），並以 `ticket track append-log <ANA-id> --section Solution` 回寫到來源 ANA。

**判別問題**（PM 建立下游 Ticket 前自問）：

> 這個 Ticket 的存在是因為「上游 Ticket 的結論要求」嗎？
> - 是，且屬本版範圍 → children
> - 是，但依〈兩期〉排入後續版本 → 目標版本根票 + `--source-ticket <ANA-id>`
> - 否，但發現於上游執行中 → spawned_tickets
> - 否，獨立發現/規劃 → sibling

**Why**：children 同時承擔血緣、落地追蹤、完成閘門、版本歸屬四項職責。前兩項是 PC-091「防止只診斷不開藥」的防護所在；後兩項與〈兩期〉衝突——子票 ID 為 `<父票 ID>.N`，必然落在父票的版本，執行期 ANA 的落地若用 children，只能落在已凍結的本版，違反「新發現排進後續版本」。`--source-ticket` 會回寫來源票的 `spawned_tickets`，acceptance-gate 步驟 2.5.2 以 `spawned_tickets` 加 `children` 計算落地數，所以落地追蹤不依賴 children。**Consequence**：不分版本一律用 `--parent`，執行期 ANA 沒有合規的建票方式：要嘛違反〈兩期〉在凍結版本開衍生票，要嘛不建落地票、只診斷不開藥；後續版本的落地票被放棄而不回寫，來源 ANA 的結論會靜默失效。**Action**：建落地票前先判定它屬本版範圍還是後續版本，依上表選關係；放棄後續版本的落地票時，同一動作內回寫來源 ANA。

**禁止行為**：
- 把「執行獨立性」（可獨立執行）誤當「血緣獨立性」（與上游無關）→ 仍應以 children 或 `--source-ticket` 保留血緣
- 對本版範圍的落地用 `spawned_tickets` 代替 `parent_id` 表達血緣（spawned 是衍生副產品語意，非直系後代）
- 對排入後續版本的落地用 `--parent`，使落地票落在已凍結的本版

> **CLI 對照**：`--parent` vs `--source-ticket` 的副作用、欄位寫入、阻擋規則完整對比表，見 `.claude/skills/ticket/references/create-command.md`「--parent vs --source-ticket 對比表」章節。`--source-ticket <SOURCE-ID>` 會自動追加新 Ticket ID 至 source 的 `spawned_tickets`，無需人工編輯。

### 落地票引用 ANA 結論原文

同一張 ANA 建出多張落地票時，各票的 `how.strategy` 與 `acceptance` 引用 ANA 結論或規則檔的原文，並寫出原文所在的節名作為錨點；不轉述，也就是不各自改寫成自己的話。

**Why**：各票各自轉述時，同一個結論會在不同票上出現不一致的版本。**Consequence**：實作者各照自己那張票做，產出互相矛盾，要到合併前或合併後才看得出來。**Action**：建票者貼原文並附節名；結論要修訂時只改 ANA 那一處，落地票以節名指回。

**反例**：一次維護版本中，同一張 ANA 建出兩張落地票。一張的票面把排序鍵寫成先看 `scope_blocker`，另一張寫入規則檔的是先看 P0；兩者不一致，實作線送合併閘門前才攔下。

---

## ANA 衍生 Ticket 的 Priority 判定（強制）

**衍生 Ticket（children 或 spawned）依自己的條件判定 priority，不繼承 source ANA**。條件與寫回欄位見 `.claude/pm-rules/work-selection-priority.md`〈兩軸條件〉與〈分診：判象限並寫回〉，本節不重寫。

**Why**：分析急不急，與它的每一項落地急不急，是兩件事。**Consequence**：一律繼承時，衍生鏈的每一層都取得來源的 priority，擋住發版的票反而排在後面；但不繼承又不寫去向，分析結論會無人落地（PC-075）。

**Action**（PM 建立 ANA 衍生 Ticket 時）：

- [ ] 以 `--priority` 指定依判準得出的值，並在 `decision_tree_path.rationale` 或 Problem Analysis 寫一句依據
- [ ] 每張落地票都有去向：本版、後續版本或放棄（附理由）
- [ ] 本版範圍內、ANA complete 所需的 children 帶 `scope_blocker`（source ANA 帶 `scope_blocker` 時）

---

## ANA Ticket 完成階段衍生 Ticket 檢查（強制）

> **來源**：ANA Ticket 完成時未強制確認分析結論是否需要建立衍生 Ticket，導致建議被遺忘需事後人工補建。

`ticket track complete` 對 ANA 類型 Ticket 執行時，`children` 由 acceptance-gate-hook 檢查，`spawned_tickets` 由 CLI 檢查，兩者的處理不同：

| 情況 | 處理方式 |
|------|---------|
| children 與 spawned_tickets 全 completed/closed | 通過，可 complete |
| children 有未完成 | **阻止 complete**（適用父 complete 前置規則） |
| spawned_tickets 有未完成，屬同版本或較早版本 | CLI 要求確認；非互動環境未帶 `--yes-spawned` 時阻止。帶旗標前先確認每張都有去向 |
| spawned_tickets 有未完成，全在後續版本 | 印出資訊，不阻止 |
| 兩者皆為空 | 輸出 WARNING，提醒 PM 確認是否需要建立衍生 Ticket |

**PM 在看到 WARNING 後必須二選一**：

| 選擇 | 動作 |
|------|------|
| 需要衍生 Ticket | 屬本版範圍：以 `--parent` 建立，並**等待其 completed/closed** 後才 complete 父。排入後續版本：以 `--source-ticket` 建立後即可 complete |
| 不需要 | 在 Ticket 執行日誌中記錄理由（如「分析結論為維持現狀，無需修改」）|

> **重要澄清**：對 children，「建立」不等於「父責任已履行」，children 須 completed/closed，父才可 complete，見本文件上方「父 Ticket complete 前置檢查」章節。建立時點與血緣選擇見〈ANA Ticket 落地下游血緣選擇〉。

> 實作：hook 的步驟 2.5（`check_ana_has_spawned_tickets`）只輸出缺少後續票的 WARNING；spawned 的確認在 `lifecycle.py` 的 `_handle_ana_spawned_confirmation`。分層說明見 `.claude/skills/ticket/references/field-semantics.md`。

---

## ANA Solution Spawn 規劃落地（強制）

> **來源**：ANA L3 結論 — 現行檢查只看 `spawned_tickets`/`children` 是否為空，不檢查 Solution 章節 spawn 規劃表格 vs 實際 ticket 數量的一致性。歷史觸發案例與漏建事件證實此漏洞需正式規則化。

ANA complete 前置條件追加：若 Solution 章節含 IMP/DOC/ANA spawn 規劃表格，**規劃項目必須全部轉為實際 ticket，或在 Solution 顯性標註豁免理由**。本規則是規則 5（所有發現必須追蹤）在 ANA Solution 場景的延伸。

**Why**：acceptance 勾選「產出 spawned IMP/DOC 清單」只檢查文字產出（表格寫了沒），不檢查 ticket 是否實際建立。Solution 寫了規劃但未建 ticket 等同無 trigger 延後決策（PC-093 模式），分析結論會在 complete 後永久遺忘。

**Consequence**：未強制此前置條件，ANA 由分析代理人（saffron 等）執行時 frontmatter 必然為空（分析代理人無 ticket create 權限），PM 若未察覺則 spawn 規劃靜默丟失。該 ANA 自身即重現此反模式（saffron 在分析此問題時自身 spawned_tickets=[] 即 complete）。

**Action**：

| 情境 | PM 必要動作 |
|------|-----------|
| Solution 含 spawn 規劃表格，全部已建 ticket | 確認落地數（`spawned_tickets` + `children` + 已判定 spawn request + 回指本票的票）≥ 規劃數量，正常 complete |
| Solution 含 spawn 規劃表格，部分或全部未建 | complete 前先建 ticket（PM 接手 ticket create 職責），回填欄位 |
| 經評估後不需建立 ticket | 在 Solution 顯性標註「無需建 ticket：[具體理由]」 |
| 分析代理人 complete 時 frontmatter 為空 | PM 驗收時立即比對 Solution 表格，缺漏立即補建（事後補建可，但不可遺忘） |

**強制層**：acceptance-gate-hook Step 2.5.2 對 ANA 與 DOC 掃描 Solution spawn 規劃表格（三策略取最大值：含優先級的型別列、標題含 Spawn 與型別、spawn 區段內的型別欄），有規劃區段時不計落地確認區段。落地數為 `spawned_tickets` + `children` + 已判定 spawn request，不足時再計入以 `source_ticket`／`discovered_during`／`parent_id` 回指本票、或 `previous_ids` 含本票子號的票。落地少於規劃即阻擋 complete，部分落地亦同。豁免：Solution 每則「無需建 ticket」「不 spawn」等顯性否定宣告扣抵一項。

**Schema 層**：ticket-body-schema.md ANA Solution 章節新增「Spawn 落地確認」子節 checklist（與本條款互補）。

**規則層**：本條款是 quality-baseline.md 規則 5「適用場景：ANA Solution 內 spawn 規劃」的執行細則，引用同一來源。

---

## Close 條件規則

> **來源**：某 ANA — 一次決策中 PM 提議「閘門未觸發時 close ticket」，被用戶指正：ticket 只能「做任務」或「收狀（completed/closed）」，不可有「留待之後判斷」。本章節固化 close 合法條件，防止推延性 close 反模式重犯。

---

### C1. close 合法理由（frontmatter 必填 close_reason）

執行 `ticket track close <id>` 時，`close_reason` 必填，且必須為下表枚舉之一（權威：`ticket_system/constants.py` 的 `CLOSE_REASONS`）。`--resolved-by` 的值域依 reason 限定：`superseded_by`、`duplicate` 填 ticket ID；`transferred_to_issue` 填 issue 參照 `owner/repo#N`；其餘填 `none` 或 ticket ID（close、`set-closed-by` 與 session 啟動稽核共用 `.claude/lib/close_resolution.py`）：

| close_reason | 語意 | 使用要求 |
|-------------|------|---------|
| `goal_achieved` | 目標已達成 | 正常完成路徑（一般用 `complete` 取代） |
| `requirement_vanished` | 需求消失（環境變更使 ticket 無意義） | 需在執行日誌說明外部變更事由 |
| `superseded_by` | 被上游 ticket 取代 | 必須附 ticket ID（如 `superseded_by: {ticket_id}`） |
| `not_executable_knowledge_captured` | 無法執行且知識已轉移至 error-pattern | 必須附 error-pattern 檔案路徑 |
| `duplicate` | 與既有 ticket 重複 | 必須附重複 ticket ID |
| `cancelled_by_user` | 用戶明示取消 | 必須在執行日誌附理由（一句即可） |
| `transferred_to_issue` | 工作移交 framework issue 承接 | `--resolved-by` 填 issue 參照 `owner/repo#N`；配方見 `.claude/skills/framework-issue/references/ticket-intake.md`〈步驟五：ticket 處置〉 |

**回溯 close（retrospective）**：既有 closed ticket 若無 close_reason，允許補填 `unknown`，但需標記 `retrospective: true` 供 audit 使用。

---

### C2. 禁止的假 close（推延性 close 反模式）

以下動機**不構成合法 close 理由**，違反者視為推延性 close 反模式（PC-090）：

| 禁止說法 | 真實動機 | 正確處理 |
|---------|---------|---------|
| 「等 data / 等觀察再說」 | 決策疲勞 / 成本迴避 | migrate 至下版本，或 rescope 條件 |
| 「暫緩 / 之後再說」 | 成本迴避 | migrate 或拆 ANA 改設計 |
| 「算了不重要了」 | 決策疲勞 | close `cancelled_by_user` 並在日誌記錄決策依據 |
| 「閘門未達，先 close」 | 閘門混淆（把 ANA 成本閘門當目標達成） | 評估條件型 ticket 三後果（見 C3） |
| 「follow-up 已建立，原 ticket 收掉」 | 責任轉移錯誤 | follow-up completed 後父才可 close/complete |

**識別信號**：close 理由描述含「等」「暫」「之後」「再觀察」「不急」時，必須重新評估是否符合 C1 枚舉。

---

### C3. 條件型 Ticket 建立時預定義三後果

條件觸發型 ticket（例：「E3 > 0.3 才投入 E2 實驗」「指標達標才執行 X」）**建立時必須在 how.strategy 預定義三後果**：

```markdown
how:
  strategy: |
    條件：[描述觸發條件，如「E3 > 0.3」]
    - 觸發 → [執行動作，如「實作 E2 實驗」]
    - 未觸發 → close `not_executable_knowledge_captured`，error-pattern 位置：[路徑 TBD]
    - 未觸發但條件仍有價值 → rescope 條件或 migrate 至下版本
```

**為何強制預定義**：

| 問題 | 後果 |
|------|------|
| 未預定義 → 條件未觸發時 PM 不知道如何處置 | 推延性 close（或假 close）風險極高 |
| 未預定義 → 沒有 error-pattern 落地路徑 | 知識損失 |
| 建立時預定義 → PM 執行時有明確路徑 | 防止同類重犯 |

---

### C4. CLI 驗證規範

> **實作 Ticket**：ticket CLI close command 加 `--reason` 必填枚舉驗證

`ticket track close` 指令的驗證行為（CLI 驗證落地後生效）：

| 驗證項目 | CLI 行為 |
|---------|---------|
| `--reason` 未填 | 拒絕執行，列出 6 枚舉提示 |
| `--reason` 不在枚舉內 | 拒絕執行，提示最近似枚舉 |
| `superseded_by` 未附 ticket ID | 拒絕執行，提示補填 `--ref <ticket_id>` |
| `not_executable_knowledge_captured` 未附 error-pattern 路徑 | 拒絕執行，提示補填 `--ref <file_path>` |
| `duplicate` 未附 ticket ID | 拒絕執行，提示補填 `--ref <ticket_id>` |
| `unknown`（retrospective） | 允許，自動加 `retrospective: true` 標記 |

**CLI 驗證落地前過渡期**：PM 自律補填 `close_reason` 至 frontmatter，CLI 不阻擋但 acceptance-gate-hook 輸出 WARNING。

---

## 相關文件

- .claude/references/ticket-lifecycle-phases.md - 各階段詳細規則
- .claude/skills/ticket/references/ticket-lifecycle-details.md - 格式和 Hook 技術細節
- .claude/pm-rules/decision-tree.md - 主線程決策樹
- .claude/pm-rules/incident-response.md - 事件回應流程
- .claude/error-patterns/process-compliance/PC-090（建立中）- 推延性 close 反模式

---

**Last Updated**: 2026-12-23
**Version**: 7.2.0 — 〈Ticket 建立強制規則〉表新增「實作票備妥核對」一列：建票時不要求票面完整，選入後、凍結或派發前依備妥標準核對。
**Version**: 7.1.0 — 〈ANA Ticket 落地下游血緣選擇〉新增〈落地票引用 ANA 結論原文〉：同一張 ANA 的多張落地票引用結論或規則檔的原文並附節名，不轉述；附 1 則反例。來源：一次維護版本中，兩張落地票的排序鍵不一致。
**Version**: 7.0.0 — 〈ANA 衍生 Ticket Priority 繼承〉改為〈ANA 衍生 Ticket 的 Priority 判定〉：不繼承來源，依 `work-selection-priority.md` 判定；〈ANA Ticket 完成階段衍生 Ticket 檢查〉分開寫 children（hook 阻擋）與 spawned（CLI 依版本確認或放行）。來源：用戶裁定（2026-12-22）。
**Version**: 6.8.0 — 〈ANA Ticket 落地下游血緣選擇〉第 1 列寫明「屬本版範圍」含規劃期票面寫明本版實作的決策點 ANA（凍結前已選入範圍且票面寫明本版落地，落地票不論何時建立）；第 3 列補分界：來源是規劃票才照該列，來源是規劃期完成分析的 ANA 照第 1 列。判準與 version-progression〈兩期〉〈規劃票與 ANA 落地的版本歸屬〉一致。來源：一次 minor 凍結時第 1 列與第 3 列在同一情境都讀得通，執行線停手等裁定。
**Version**: 6.7.1 — 〈ANA Solution Spawn 規劃落地〉強制層段與兩處步驟 2.5.2 引用對齊 checker 現行判定：適用 ANA 與 DOC、落地確認區段不計入規劃數、回指本票的票計入落地、部分落地亦阻擋、豁免逐項扣抵。
**Version**: 6.7.0 — 〈ANA Ticket 落地下游血緣選擇〉加版本維度：本版範圍的落地用 `--parent`（children 全部終態才 complete）；依〈兩期〉排入後續版本的落地在目標版本以 `--source-ticket` 建根票（建好即可 complete，目標版本未登記先登記）；規劃波建的本版執行期票為本版根票，規劃票於凍結時結案；後續版本落地票被放棄時，關票理由寫明對來源 ANA 結論的處置並回寫來源 ANA。〈ANA 子分類〉兩表與 Action、〈建立後審核流程〉觸發條件同步。來源：用戶裁定（2026-11-09）。
**Version**: 6.6.0 — 「建立後審核流程」：移除 creation_accepted 認領閘門（該閘門註冊於 UserPromptSubmit，從未檢查到真實 claim），建票通過硬閘門即寫 true；審核由「強制」改為依觸發條件必審（P0/P1、跨模組、框架資產、ANA 落地 IMP），其餘由 PM 判斷，並補 Why／Consequence／Action（用戶經 WRAP 裁決）。
**Version**: 6.5.0 — 「Complete 後 cleanup checklist」的範圍說明改為「含本次被解鎖的票」：complete 的 auto-commit 併入本次 cascade 與反向 blockedBy 解鎖、且 save 成功的票檔（可跨版本），未被本次寫入的 children／siblings 仍不進入提交範圍；與 ticket skill 2.44.15 的行為變更同步。
**Version**: 6.4.0 — 「ANA 子分類」節新增「防護性 ANA 與 blockedBy 下游的耦合，以及 --force 使用條件」子節（三明示）。
**Version**: 6.3.0 — 新增「ANA Solution Spawn 規劃落地（強制）」章節（L3 落地，含 Why/Consequence/Action 三明示 + 強制/Schema/規則層交叉引用，配合 hook + quality-baseline 規則 5 / ticket-body-schema 同步修訂）

**Version**: 6.2.0 — 新增「ANA 子分類：研究性 vs 防護性」章節（兩類定義 + 判別準則 + 各 1 個範例 + complete 觸發時機對照表 + Why/Consequence/Action），來源 ANA 事實 4 + 多視角審查 / PC-091

**Version**: 6.1.0 — 新增「ANA 衍生 Ticket Priority 繼承」章節（預設繼承 + 三種降級情境 + 降級明示要求 + 檢查清單），來源 PC-075 下游傳播路徑軸 B

**Version**: 6.0.0 - 新增「Close 條件規則」章節（C1 close_reason 6 枚舉、C2 禁止假 close 案例、C3 條件型 ticket 三後果模板、C4 CLI 驗證規範），來源 ANA
