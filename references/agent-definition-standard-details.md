# Agent Definition 結構標準（詳細版）

> **定位**：本檔為 `.claude/pm-rules/agent-definition-standard.md`（按需讀取的速查 stub）的完整 substance。stub 含三強制區塊一表、豁免類別表、驗證 grep 指令；本檔含各區塊必含元素細節、跨 ticket 物件操作禁令論證、執行責任兩大章（body 填寫 + 收尾）、違規偵測表。按需讀取。

本文件規範 `.claude/agents/*.md` 的主文（YAML frontmatter 之後）必須具備的結構，使 PM 派發前可查表確認職責邊界，並為 Hook 解析職責提供穩定錨點。

> **背景**：某次 Phase 2 派發 sage 越界事件根因 A——agent 職責邊界模糊，外部派發者難以在 prompt 之外推論 agent 可做/不可做的範圍。標準化結構讓「可做」「不可做」「何時派發」三件事顯性化。

---

## 適用範圍

| 對象 | 是否需符合本標準 |
|------|----------------|
| `.claude/agents/*.md`（實質 agent） | 是 |
| 元文件（如 `AGENT_PRELOAD.md`） | 否（豁免） |
| 已 DEPRECATED 的 agent | 否（須在檔案開頭明示 `DEPRECATED` 標記與重定向目標） |

---

## 強制區塊

每個實質 agent 的主文必須包含以下三個區塊（標題層級為 `##`）：

### 區塊 1：允許產出

明列此 agent 可產生的產出類型。

| 必含元素 | 說明 |
|---------|------|
| 檔案類別 | 例如 `.py` / `.md` / `tests/` 下測試檔 |
| 操作類型 | 例如 Edit / Write / 執行測試 / 產出分析報告 |
| 路徑範圍 | 與 frontmatter 的 Tools / permissions 對應 |

### 區塊 2：禁止行為

明列此 agent 不可做的事。

| 必含元素 | 說明 |
|---------|------|
| 禁止檔案類別 | 例如「禁止修改 `src/` 下產品程式碼」 |
| 禁止操作類型 | 例如「禁止 git commit」「禁止跨 ticket 範圍編輯程式碼」 |
| 禁止職責越界 | 例如「禁止替代 PM 進行派發決策」 |
| 禁止跨 ticket 物件操作 | 例如「禁止對非派發範圍的 ticket 執行 `ticket track close` / `set-status` / 編輯他人 ticket md」（即使發現重複或衝突）|

**跨 ticket 物件操作禁令的依據**：subagent 在派發中發現的 ticket 衝突（重複、孤兒、範圍交叉）應透過審查報告 / Exit Status / NeedsContext 上報 PM，由 PM 統一決策。

**Why**：ticket 的生命週期由派發者（PM）管理。subagent 自行修改他人 ticket 違反「ticket 派發者統一管理」原則，且會造成並行 claim race condition 下的雙重寫入（PM 寫入結論 vs subagent 寫入 close 標記）。

**Consequence**：越界 close 會讓 PM 已寫入的 ANA 結論變成孤兒資料、ticket history 缺一致來源、後人審計無法判斷 close 是 PM 決定或 subagent 自主行為。

**Action**：所有實質 agent 的「禁止行為」區塊必須包含此項（即使 frontmatter 無 Edit / Write 工具，agent 仍可透過 Bash 執行 `ticket track close`，純文字禁令是最後一道自律防線）。

**邊界：建立自身衍生票不在禁止範圍**

本禁令的對象是「他人既有 ticket」。`ticket create --source-ticket <自身 ticket id>` 與 `--parent <自身 ticket id>` 建立的是尚不存在的 ticket，既非他人 ticket 亦非修改操作，不落在禁止範圍。撰寫此禁令時**必須明寫這條邊界**。

**Why**：禁止項通常以「包括 `close` / `set-status` / 編輯他人 ticket md 等」列舉，以「等」結尾且未劃邊界，讀者需自行判斷未列舉項的歸屬。`create` 的字面與 `close` / `set-status` 同屬 ticket CLI 動詞，極易被歸入同一類。此讀法與 `AGENT_PRELOAD.md` 規則 2.6、`.claude/references/agent-dispatch-template.md`「建票血緣回填義務」的兩通道設計相反——後者明列 `create --source-ticket` 為 agent 的合法通道之一。

**Consequence**：已發生實際誤讀。一次 ANA 執行以此禁令為由認定自身不得建票，改以 spawn request 登記並等待 PM 補建，而 acceptance-gate 在 complete 前即要求落地證據，該票因此停手上報。停手對 PM 表現為代理人阻塞，須人工介入才化解；同型誤讀會在每個依本標準撰寫的新 agent 定義上重演。

**Action**：禁令條目後接一句邊界說明，明示 `create --source-ticket` / `--parent` 不受限，並指向 `.claude/references/agent-dispatch-template.md`「建票血緣回填義務」節的兩通道判準。若該 agent 定義另有「禁止在未建立 Ticket 的情況下提出建議」一類條目，一併說明兩者互為表裡——一個要求以建票提出發現，一個規範不得越界動別人的票。

### 區塊 3：適用情境

明列何時應派發此 agent。

| 必含元素 | 說明 |
|---------|------|
| TDD Phase 標註 | Phase 0 / 1 / 2 / 3a / 3b / 4 之一或多個；獨立任務類型可標 N/A |
| 觸發條件 | 描述任務特徵（如「測試紅燈時」「需要多視角分析時」） |
| 排除情境 | 何時不該派發此 agent，建議改派發誰 |

---

## 豁免類別

以下檔案不需符合本標準：

| 類別 | 範例 | 說明 |
|------|------|------|
| 元文件 | `AGENT_PRELOAD.md` | 共享 preamble，非 agent 定義 |
| 已 DEPRECATED | `john-carmack.md`、`memory-network-builder.md` | 須在檔案開頭明示 DEPRECATED 與重定向目標 |
| 範本 | `language-agent-template.md` | 範本檔（如有），用途為新 agent 樣板 |

---

## 驗證方式

```bash
# 確認某 agent 含三區塊
grep -E "^## (允許產出|禁止行為|適用情境)" .claude/agents/<agent>.md | wc -l
# 預期輸出：3
```

---

## 與 frontmatter 的關係

| 欄位 | 用途 | 與三區塊關係 |
|------|------|------------|
| `description` | 一句話說明 agent 用途 | 區塊 3「適用情境」的精簡版 |
| `tools` / Tools | runtime 可用工具清單 | 區塊 1「允許產出」的能力上界 |
| `permissionMode` | runtime 寫入權限 | 區塊 1/2 的執行邊界 |

**重要**：本標準只規範主文區塊，不修改 frontmatter。frontmatter 的 description 應保持原樣，三區塊在主文補充細節。

---

## 執行責任：Ticket body 填寫

實作類 agent（thyme-python-developer / parsley-flutter-developer / fennel-go-developer 及其他執行代理人）完成任務前必須依 ticket type schema 填寫 body 章節。**Why**: Hook 擋是安全網，agent 主動填才是主責；agent 定義若不寫入此責任，agent 不會自律。**Consequence**: body 空白或佔位符未替換會造成後人（審查者、後續承接者）無法理解任務脈絡，ticket 失去歷史價值。**Action**: 本章節必須在實作類 agent 的區塊 1「允許產出」或 agent 通用責任段落中引用。

### 必填章節（依 ticket type）

| Type | 必填章節 |
|------|---------|
| IMP | Problem Analysis / Solution / Test Results |
| ANA | Problem Analysis / Analysis Result |
| DOC | Solution（文件變更摘要） |

> 具體章節清單以 type-aware body schema 為權威來源。

### 填寫時機

| 時機 | 對應章節 |
|------|---------|
| claim 後 | Problem Analysis（ticket md 若為空需補完） |
| 實作中 | Solution（遞增式 append-log） |
| complete 前 | Test Results（含測試指令與摘要輸出） |

### 填寫方式

使用 `ticket track append-log <id> --section "<章節名>"` 搭配 heredoc 傳長文字（參考 `.claude/rules/core/bash-tool-usage-rules.md` 規則五）。

**禁止行為**：

| 反模式 | 原因 |
|-------|------|
| 佔位符「（待填寫：...）」未替換就 complete | 等同空白 body |
| 以「見 commit message」「略」「同上」迴避填寫 | ticket body 與 commit 各自承擔不同讀者 |
| 寫 `/tmp/*.md` 作 CLI 中介（PC-087） | heredoc 容量足夠，無需繞路 |
| 寫自定義 H2（`## 實作摘要` / `## 驗證指令與結果` 等非 Schema 章節） | 自定義 H2 會切斷 Schema section 擷取範圍，與 PC-110 false negative 共振造成空殼 ticket 漏擋 |

### 章節結構規則

**Why**：PC-110 事件暴露 agent 寫自定義 H2（`## 實作摘要` / `## 驗證指令與結果`）繞過 Schema section，與 validator 漏判分隔符共振導致空殼 complete 放行。validator 側已另行修正，本條款堵住源頭（agent 行為層）。

**Consequence**：違反此條款會讓 ticket body 被切斷成多個 H2 章節，後人審查時難以定位 Schema 章節邊界，且各語言 CLI 工具（如 `ticket track validate`）的 section 擷取邏輯會失準。

**Action**：

| 規則 | 允許 | 禁止 |
|------|------|------|
| H2 章節（`## 標題`） | 僅使用 Schema 定義章節名（Problem Analysis / Solution / Test Results / Context Bundle 等） | 自創 H2 標題（`## 實作摘要` / `## 驗證指令與結果` / `## 修復摘要` 等） |
| H3 子章節（`### 標題`） | 在 Schema 章節內自由組織（例：`## Solution` 下可用 `### 修復摘要` / `### 設計決策` / `### 不在本 ticket 範圍`） | — |
| 更深層標題（`#### / #####`） | 按需使用 | — |

**Schema 章節清單**（來源 `.claude/pm-rules/ticket-body-schema.md`）：`Task Summary` / `Problem Analysis` / `重現實驗結果` / `Solution` / `Test Results` / `Context Bundle` / `NeedsContext` / `Exit Status` / `Spawn Requests` / `Completion Info`

### 違規偵測

| 違規類型 | 偵測時機 | 行為 |
|---------|---------|------|
| 必填 Schema 章節缺失或佔位符未替換 | complete 前 | 阻擋 complete（`--force` / `--skip-body-check` 可豁免，使用會被追蹤） |
| 自定義 H2 章節 | complete 前 | 輸出 warning（不阻擋，提示 agent / PM 修正） |

### 不適用範圍

| 類別 | 說明 |
|------|------|
| 純分析型 agent（如 bay-quality-auditor、saffron-system-analyst） | 產出即 body 內容，由 PM 派發時明確指示寫入章節 |
| DEPRECATED agent | 豁免 |
| ANA 類 ticket 的子任務分派者 | 本體職責已明確，不加此段 |

---

## 執行責任：Ticket 完成（收尾）

實作類 agent 完成 commit 與 body 填寫後，必須自律執行 `ticket track check-acceptance --all <id>` 與 `ticket track complete <id>`。**Why**：歷史設計將 complete 視為 PM 專屬，導致 PM 每個 ticket 需多 2-3 tool call 補做收尾（實測）；agent 自律 + acceptance-gate-hook 安全網的組合成本最低。**Consequence**：缺收尾責任會讓 ticket 滯留 in_progress、PM 在 handoff 時才發現未 complete，違反代理人自律主責原則。**Action**：本章節內容必須直接寫入實作類 agent 自身定義檔（`.claude/agents/<name>.md`）的「收尾責任」段落——這是唯一已實測確認會送達該 agent 的路徑；AGENT_PRELOAD.md 規則 2.4 僅供代理人主動 Read 時參考，`.claude/agents/*.md` 主文的 `@-import` 已實測不會展開為內容，不構成自動送達路徑（mint-format-specialist.md 的「收尾責任：自律 complete」段落為此模式的落地範例）。

### 收尾步驟（依序執行）

| 步驟 | 操作 | 條件 |
|------|------|------|
| 1 | `ticket track check-acceptance --all <id>` | body 填寫完畢 + commit 完成 |
| 2 | `ticket track complete <id>` | acceptance 全數通過 |
| 例外 | 在 NeedsContext 記錄缺口、**不 complete** | acceptance 有未通過 |

### 隔離派發的收尾界線（worktree，用戶裁決，2026-10-14）

上方兩步收尾適用於**非隔離派發**（代理人 cwd 為主 checkout）。以 `Agent(isolation: "worktree")` 派發時，代理人只做到 worktree commit，**complete 由 PM 於合併並驗證後在主 checkout 執行**。

**Why**：隔離代理人在合併前 complete，會讓票面在程式碼尚未進 main 時即為完成。平台對隔離代理人的 `complete` 另有阻擋；別名 `finish` 雖能通過且同樣經 acceptance-gate 驗收（gate 辨識 finish 並讀主倉庫票面），收尾時點仍在合併之前。把 complete 移到合併與測試之後，票面完成狀態才與 main 一致，自檢仍由執行期的代理人撰寫。

**Consequence**：隔離代理人 complete 或 finish，票面狀態領先程式碼狀態，合併衝突或合併後測試失敗時票面已是完成；PM 代填自檢則破壞「執行期的代理人才是自檢正確供給側」的設計。

**Action**：

| 角色 | 動作 |
|------|------|
| 隔離代理人 | `set-acceptance` 勾選 → `append-log` 填 Solution（含 `### 自檢結果與 Phase 4 評估`）與 Test Results → `ticket track commit <id> -m "..." --worktree <路徑> -- <檔案>` → 回報 PM；**不執行 complete 與 finish** |
| PM | 以 `/worktree merge <ticket-id> --pre-acceptance "<理由>"` 合併 worktree 分支（此時票尚未 completed，不帶旗標會被合併前置檢查擋下。理由寫三項驗收結果；不為了通過閘門而先 complete），驗證測試後於主 checkout 執行 complete；只執行 complete，不代填自檢 |

**PM 收尾身份（用戶裁決，2026-12-22）**：PM 執行 `ticket track complete <id> --as rosemary-project-manager`，who.current 由 complete 在同一把鎖內自動交接給 PM，原執行者與交接時間記入 who.history，Executing Agent 欄保留實作者，票面同時可查「誰實作」與「誰收尾」。此裁決取代 2026-10-14 的「先 `set-who` 再 `complete`」做法（多一條命令）。不採改派非隔離代理人代為 complete（多一次派發，且收尾者實際未做事）。依據：實測候選做法的身份紀錄、成本與 gate 相容性比較。

**例外**：acceptance 有未通過項時，代理人於 NeedsContext 記錄缺口並回報 PM，PM 不 complete。

### 安全網設計

acceptance-gate-hook 在 complete 觸發前自動驗證，無論由 agent 或 PM 執行皆會觸發。故 agent 自律 complete 無安全風險，hook 失敗時依訊息修補後重試即可。

### 不適用範圍（與 body 填寫責任同）

| 類別 | 說明 |
|------|------|
| 純分析型 agent（bay-quality-auditor、saffron-system-analyst 等） | 由 PM 派發時明確指示是否 complete |
| DEPRECATED agent | 豁免 |
| 多 agent 協作的 group ticket | 由協調者（PM 或 group coordinator）統一 complete |

### 違規偵測

| 違規類型 | 偵測時機 | 行為 |
|---------|---------|------|
| 實作類 agent commit 後未 complete 也未回報缺口（worktree 隔離派發不適用：其 complete 由 PM 於合併後執行） | PM handoff 時發現 ticket 仍 in_progress | 視為 PC-105 模式（subagent-no-complete-after-commit），PM 補做但記錄為待防護 |

---

**Last Updated**: 2026-12-23 | **Version**: 1.9.0 — 〈隔離派發的收尾界線〉PM 收尾身份改為 `complete --as rosemary-project-manager`，who 交接由 complete 自動記錄（用戶裁決，2026-12-22）。
**Last Updated**: 2026-10-14 | **Version**: 1.8.0 — 「執行責任：Ticket 完成」新增「隔離派發的收尾界線」小節：worktree 隔離代理人止於 worktree commit，complete 由 PM 於合併後在主 checkout 執行，PM 收尾身份採 set-who 後 complete；違規偵測表補隔離派發排除（用戶裁決，2026-10-14）。
**Last Updated**: 2026-08-23 | **Version**: 1.7.0 — 跨 ticket 物件操作禁令新增「邊界：建立自身衍生票不在禁止範圍」小節（含三明示）：禁令對象限他人既有 ticket，`create --source-ticket` / `--parent` 不受限，撰寫禁令時須明寫此邊界。因「包括 close / set-status / 編輯他人 ticket md 等」以「等」結尾未劃邊界，`create` 與同列動詞字面相近而被讀成禁止建票，已發生代理人停手上報的實際誤讀。
**Version**: 1.6.0 — 「執行責任：Ticket 完成」章節 Action 句改述：三探針實測證實 `.claude/agents/*.md` 主文 `@-import` 不展開為內容，AGENT_PRELOAD.md 規則 2.4 非有效送達路徑，改要求直接寫入實作類 agent 自身定義檔主文（mint-format-specialist.md 為落地範例）
**Version**: 1.5.0 — 主文 substance 自 `.claude/pm-rules/agent-definition-standard.md`（當時位於 rules/core/）外移至本檔（auto-load token 收斂）；原檔降為速查 stub。歷史 1.1–1.4 版見 git log。**Source**: 派發越界根因 A + PC-110 + SA 跨 ticket close 事件（並行 claim race condition 暴露）。
