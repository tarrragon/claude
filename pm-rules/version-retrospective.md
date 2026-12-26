# 版本發布前檢討流程（Version Retrospective）

本文件定義版本發布前的標準化開發經驗回收機制。

---

## 目的

每個版本開發過程中累積的經驗教訓（error patterns、工作流程改善、規範缺漏）應在發布前結構化地整合回專案規範和代理人設定，避免同類問題反覆出現。

---

## 觸發時機

在執行期的結束點、`/version-release check`（Pre-flight 檢查）之前執行。major、minor、patch 每個版本都執行。觸發條件以 `.claude/pm-rules/version-progression.md`〈兩期：規劃期與執行期〉與〈版本生命週期〉為正本：

| 條件 | 說明 |
|------|------|
| 版本契約必要的票已全部終態 | 帶 `scope_blocker` 的票全部 completed 或 closed。發版判準是契約阻擋而非 pending 池清空，不帶 `scope_blocker` 的未完成票不阻擋檢討 |
| 其餘未完成票的去向已定 | 前移目標由 minor 完成後的分診指定；分診未指定者，以最近的開放後繼為預設，目標版本須已登記（〈版本生命週期〉〈minor 完成後的分診與去向〉前移列） |

**Why**：版本在執行期已凍結，「功能是否達標」不再由 PM 臨場判斷，而由契約票的終態決定；以「所有 Ticket 完成」為條件，會讓不屬於契約的前移票擋住檢討與發版。**Consequence**：條件與發版判準不一致時，檢討不是遲遲不觸發，就是在契約未完成時提前進行。**Action**：以上兩項成立即執行本流程；minor 的檢討產出同時作為〈minor 完成後的分診〉的輸入。

---

## 檢討流程（5 步驟）

### Step 1: 收集經驗素材

| 素材來源 | 收集方式 | 重點 |
|---------|---------|------|
| Error Patterns | `git log --diff-filter=A --name-only --format= --since=<上一版發版日> -- .claude/error-patterns` | 本版本新增的模式 |
| Ticket 執行日誌 | `ticket track list --version X.Y.Z` | 失敗、阻擋、重試記錄 |
| Session 教訓 | Memory 系統 | 跨 session 累積的教訓 |
| 測試結果 | 區塊測試記錄 | 重複失敗的測試類型 |
| 前次檢討的問題 | 讀前兩次 minor 檢討與其間 patch 檢討的分類表（版本工作日誌主檔的〈版本檢討〉段） | 逐項核對本版有沒有同根的新實例 |

### Step 2: 分類和評估

將收集到的經驗分為三類：

| 分類 | 目標文件 | 範例 |
|------|---------|------|
| **專案規範** | CLAUDE.md | 技術選型、測試指令、架構決策 |
| **代理人設定** | `.claude/agents/` 定義 | 代理人觸發條件調整、職責釐清 |
| **流程規則** | `.claude/pm-rules/`、`.claude/rules/` | 新增防護規則、檢查清單 |

**評估原則**：
- 發生 2 次以上的問題 → 必須寫入規範
- 發生 1 次但影響大（阻擋 > 1 小時）→ 建議寫入規範
- 純一次性問題 → 記錄在 error-pattern 即可

**證據來源標註**：每項經驗素材標明證據來源為「已觀測」或「只有推導」，已觀測者寫出來源（回報者原文、真實使用資料、以回報者形狀重現的實驗）。兩者的定義以 `.claude/methodologies/pre-stage-understand-before-fix-methodology.md`〈推導形狀與已觀測形狀〉為準，本檔不另寫。標註結果是 Step 4 分流的輸入。

### Step 2 補充：零派發盤點

**規則**：連續兩個 minor 版本零派發的代理人，在版本回顧列出，並逐名判定 active、reserve 或退役。

**Why**：名冊只增不減時，PM 要從全名冊挑人，選擇成本隨在冊人數增加；零派發的代理人佔著名額卻不被用。**Consequence**：沒有盤點規則，零派發者無限期留在名冊，且沒人知道它是還有用、還是沒被想起。**Action**：依下列步驟執行並把結果寫入〈版本檢討〉段。

1. 取派發資料。兩個來源都要取：本 repo 的 `.claude/logs/agent-dispatch*.jsonl*`（現行檔 `agent-dispatch.jsonl`、依序編號的輪替封存 `agent-dispatch.<N>.jsonl.old`、舊版單檔 `agent-dispatch.jsonl.old`；輪替不刪除，兩個 minor 的紀錄都要讀，不只讀現行檔），以及 consumer 端的觀測（`tarrragon/claude` 上的 framework issue，以 `ticket` 或 `gh` 查近兩個 minor 的相關 issue）。
2. 以 `.claude/agents/registry.yaml` 的 `agents` 為名冊，列出兩個 minor 內兩個來源都沒有派發紀錄的代理人。
3. 對每名判定並更新 registry 的 `tier`：

| 判定 | 條件 | 動作 |
|------|------|------|
| active | 有派發需求，只是這兩版沒遇到對應任務 | `tier: active` |
| reserve | 專長有效但需求稀少 | `tier: reserve`，`index` 中保留，PM 預設不選 |
| 退役 | 職責已被其他代理人涵蓋，或定義已 DEPRECATED | 自 registry `agents` 與 `index` 移除；定義檔依 `agent-definition-standard` 保留重定向 |

**資料來源不可只看本 repo**：本 repo 沒有產品碼，TDD 階段與語言實作代理人在這裡不會被派，單看本 repo 紀錄會把它們全判成零派發。已為 `reserve` 的代理人重新被派發時，下次回顧改回 `active`。

### Step 2 補充：讀者問句批次回顧

**規則**：對本版本新增的每一個 error-pattern 補問一次讀者問句，列出答是但沒有送成 blog 材料的筆數。問句的字面與判準見 `.claude/skills/teaching-sync/SKILL.md`〈`/teaching-sync submit` — 送經驗材料到 blog issue〉，本節不重寫。

**Why**：讀者問句在記錄經驗的當下提出，被略過時不會留下任何訊號；版本檢討是固定會執行的時點，能一次看完整版的新增模式。**Consequence**：沒有這一步，值得寫成文章的經驗停在 error-pattern，也沒有人知道問句有沒有被執行。**Action**：依下列步驟執行，並把結果寫入〈版本檢討〉段。

1. 取清單：Step 1 素材表「Error Patterns」列的命令輸出，扣除不是 pattern 的檔（如 `INDEX.md`）。
2. 逐筆過讀者問句，由 PM 判讀。
3. 判定是否已送件：以 `grep -rn "blog 送件：" docs/work-logs` 列出本版票目錄下全部送件紀錄（issue 號與來源票），再以 `gh issue view <N> -R tarrragon/blog --json title` 取各 issue 標題，由 PM 對照 pattern 標題判定。gh 不可用時，issue 標題欄記「未查：gh 不可用」，不當作未送件。
4. 寫入版本檢討：下列格式的表，加一行「通過但未送件：N 筆」。

| pattern ID | 是否通過問句 | 是否已送件 | 處置 |
|-----------|-------------|-----------|------|
| `<ID>` | 是／否 | issue 號與 issue 標題／未送件／未查：gh 不可用 | 依 `/teaching-sync submit` 送件，或不送並寫理由 |

處置只有表內兩種。送件照 `/teaching-sync submit` 的流程取得用戶同意；沒有通過問句的 pattern，處置欄寫「不送：未通過問句」。

**teaching-sync 未安裝的專案**：略過本步，版本檢討寫「略過：teaching-sync 未安裝」。

### Step 2 補充：已備妥票的抽樣複核

**規則**：從本版執行期內標記過備妥的實作票抽樣，複核標記當時是否真的對過現行碼。備妥的定義與核對項見 `.claude/references/implementation-ticket-readiness.md`〈核對項〉。

**Why**：備妥標記由核對者填寫，錨點只要求指出一個存在的字串，未讀碼也能填出來；抽樣是發現這種情況的手段。**Consequence**：沒有複核，標記會退化為形式，實作者照樣收到不能照票執行的票。**Action**：依下列步驟執行，並把結果寫入〈版本檢討〉段。

1. 列出母體：本版執行期內標記過備妥的實作票，依票號排序。
2. 等距取 8 張；母體不足 8 張時全取。
3. 逐張以核對紀錄的基準 commit 複核：以 `git show <基準>:<檔>` 查錨點與依據是否對得上該檔內容；再查該票執行中有無 NeedsContext、退票、提交範圍被拒。
4. 把抽樣張數、不合格張數與各張原因寫入版本檢討。

### Step 2 補充：前次問題的再發核對

**規則**：核對前次檢討提出的問題本版有沒有再發生；有新實例就寫進同一張既有票，供規劃期依兩軸判準選入。

**Why**：`.claude/pm-rules/work-selection-priority.md`〈兩軸條件〉把同一根因的多件獨立實例判為重要，但分診讀的是票面，只留在各版檢討紀錄裡的跨版實例看不到。實例：一項問題在某次檢討已提出並附多次實例，修法票以低 priority 留在候選池，之後同一問題又發生，由用戶糾正。**Consequence**：修法票一直以單一事件的份量排序，問題逐版重複發生。**Action**：依下列步驟執行，並把結果寫入〈版本檢討〉段。

1. 取清單：讀 Step 1 素材表「前次檢討的問題」一列指定的分類表，列出各項問題。
2. 逐項核對本版有沒有同根的新實例，依下表處置：

| 情形 | 動作 |
|------|------|
| 有新實例 | 以 `ticket track append-log` 把日期、情境、出處寫進既有票的 Problem Analysis，不另建新票 |
| 原票已完成而仍再發生 | 寫明原修法為何沒擋住，再建後續票 |
| 沒有新實例 | 不調整 |

3. 寫入版本檢討：下列格式的表。

| 問題 | 既有票 | 本版新實例 | 動作 |
|------|--------|-----------|------|
| 問題摘要 | 票號；沒有則寫「無」 | 日期、情境、出處；沒有則寫「無」 | 補記實例／建後續票／不調整 |

**選入與上限**：改善項不設數量上限，也不保留名額。選入依 `.claude/pm-rules/work-selection-priority.md` 的兩軸判準與 `.claude/pm-rules/version-progression.md`〈收斂：patch 線與 minor 推進〉規則 5。

**交用戶裁定**：同一項連續兩次檢討都再發生而沒有執行時，列出來交用戶裁定。

### Step 3: 多視角審查檢討結論

以 `/parallel-evaluation` 情境 F（結論審查）審查 Step 2 的分類與評估結果，審查問題聚焦：證據是否支撐「重複發生」的判定、是否漏列本版的經驗素材、目標文件的分類是否正確、判為承諾未達成者有無回報者原文或真實資料佐證（只有推導者依 Step 4 改列）。

**產出位置**：審查結論寫入版本工作日誌主檔 `docs/work-logs/v{major}/v{major.minor}/v{version}/v{version}-main.md` 的〈版本檢討〉段，連同 Step 2 的分類表。審查發現依 `.claude/rules/core/quality-baseline.md` 規則 5 建票。

**Why**：檢討結論決定哪些經驗被固化為規則，單一視角容易把一次性事件判成重複、或漏掉跨票的同根問題。**Consequence**：未經審查的檢討結論直接寫進規範，錯誤的歸納會在後續版本以規則的形式被執行。**Action**：Step 4 只對審查後保留的項目建票。

### Step 4: 產出改善 Ticket

本版已在執行期，改善項不進本版（`.claude/pm-rules/version-progression.md`〈兩期〉），依〈版本生命週期〉的凍結分流決定目標版本後建票。建票前先查既有票：有就併入既有票，沒有才建票。

```bash
ticket create --version {目標版本} \
  --action "更新" --target "{具體規範文件名}" --type DOC
```

| 改善項性質 | 證據來源（Step 2 標註） | 目標版本 |
|-----------|----------------------|---------|
| 承諾未達成 | 已觀測 | 下一個 patch |
| 承諾未達成 | 只有推導 | 下一個 minor 的候選池；該版規劃期先以真實使用資料查基本率，查到已觀測形狀時改列下一個 patch |
| 改善、技術債 | 不限 | 下一個 minor 的候選池 |
| 框架問題（consumer 專案） | 不限 | canonical framework issue，不建本地票 |

**Why**：只有推導的「承諾未達成」若取得 patch 優先序，會排在已觀測的同類缺陷之前，而已觀測的傷害反而沒被檢討捕捉。**Consequence**：patch 由推導需求觸發，規劃期查證後修法常需整個改向。**Action**：依證據來源欄分流；推導項進候選池時，在票面寫出待查的真實資料範圍。

### Step 5: 執行和驗證

- 改善 Ticket 在目標版本的規劃期裁決、執行期執行，不回頭修改本版
- 唯一例外：檢討中發現讓本版跑不起來的問題，於本版建票並帶 `--scope-blocker <理由>`，處理完才進入 `/version-release check`

---

## 檢討檢查清單

每次版本檢討時確認：

- [ ] 本版本新增的 error-patterns 是否都有對應的防護規則？
- [ ] 本版本重複出現的問題是否已寫入規範？
- [ ] 前次檢討的問題是否已核對再發生，新實例已寫進既有票，結果表已寫入〈版本檢討〉，連續兩次再發生而未執行者已交用戶裁定（Step 2 補充）？
- [ ] 代理人定義是否需要調整（觸發條件、職責邊界）？
- [ ] 連續兩個 minor 零派發的代理人是否已列出並判定 active／reserve／退役（Step 2 補充）？
- [ ] 讀者問句批次回顧是否已執行，「通過但未送件」的筆數與各筆處置是否已寫入〈版本檢討〉（Step 2 補充）？
- [ ] 已備妥票的抽樣複核是否已執行，不合格張數與原因是否已寫入〈版本檢討〉（Step 2 補充）？
- [ ] CLAUDE.md 是否反映最新的技術選型？
- [ ] 測試策略是否需要根據失敗模式調整？

---

## 與現有流程的關係

```
版本契約必要的票（scope_blocker）全部終態
    |
    v
[Version Retrospective] ← 本文件定義的流程（含 parallel-evaluation）
    |
    v
/version-release check（Pre-flight 檢查）
    |
    v
文件更新 → Git 操作 → 發布
```

---

## 相關文件

- .claude/skills/version-release/SKILL.md - 版本發布流程
- .claude/pm-rules/version-progression.md - 版本進程規劃
- .claude/error-patterns/ - 錯誤模式知識庫
- .claude/rules/core/quality-baseline.md - 品質基線（規則 5：所有發現必須追蹤）

---

**Last Updated**: 2026-12-25
**Version**: 1.5.0 - 新增〈Step 2 補充：前次問題的再發核對〉：新實例寫進既有票、不設改善項上限也不保留名額、連續兩次再發生而未執行者交用戶裁定；Step 1 素材表加「前次檢討的問題」列；Step 4 改為先併入既有票；檢查清單同步新增一項
**Version**: 1.4.0 - 新增〈Step 2 補充：讀者問句批次回顧〉：對本版新增的 error-pattern 補問讀者問句，記錄通過但未送件的筆數與處置；Step 1 素材表的 Error Patterns 列改用可重現的列舉命令；檢查清單同步新增一項
**Version**: 1.3.0 - 新增〈Step 2 補充：已備妥票的抽樣複核〉：從本版標記過備妥的實作票等距抽樣，以核對紀錄的基準 commit 複核錨點與依據，不合格張數與原因寫入版本檢討；檢查清單同步新增一項
**Version**: 1.2.0 - 新增〈Step 2 補充：零派發盤點〉：連續兩個 minor 零派發的代理人在版本回顧列出並判定 active／reserve／退役，資料來源含本 repo 派發紀錄與 consumer 端觀測；檢查清單同步新增一列（350 S5）。
**Last Updated**: 2026-12-21
**Version**: 1.2.0 - Step 2 加證據來源標註（已觀測／只有推導，定義引用前置階段方法論〈推導形狀與已觀測形狀〉）；Step 3 審查問題補「承諾未達成有無回報者原文或真實資料佐證」；Step 4 分流表加證據來源欄，只有推導的承諾未達成改進下一個 minor 候選池並先查基本率
**Version**: 1.1.0 - 觸發時機改以 version-progression〈兩期〉〈版本生命週期〉為正本：條件改為版本契約必要的票（scope_blocker）全部終態、其餘未完成票去向已定，取代「所有功能 Ticket 完成」；流程新增 Step 3 parallel-evaluation 情境 F 審查檢討結論，產出寫入版本工作日誌主檔〈版本檢討〉段；改善 Ticket 改依凍結分流建在目標版本，不在本版完成（讓本版跑不起來者除外）。
**Version**: 1.0.0 - 初版
