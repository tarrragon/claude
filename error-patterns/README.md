# Error Patterns 錯誤模式歸檔系統

## 系統目的

Error Patterns 是五重文件系統的核心組件之一，用於：
- 記錄開發過程中發現的錯誤模式
- 傳承經驗，避免重複犯錯
- 建立可查詢的錯誤知識庫

## 與 Claude Code 原生 Memory 系統的關係（排除，非互補）

Claude Code 內建原生的 memory 系統（`~/.claude/projects/{project}/memory/`）。**本框架排除該系統作為知識記錄目的地**，改以 `.claude/error-patterns/` 承接其原本要處理的「值得跨 session 保存的判斷」。排除理由是以下結構性差異：

| 面向 | Claude Code 原生 Memory | Error Patterns 系統 |
|------|-----------------|-------------------|
| **儲存位置** | 使用者 home 目錄的專案層級儲存（`~/.claude/projects/<project>/memory/`） | 專案目錄（`.claude/error-patterns/`） |
| **版本控制** | 不納入 git，不隨 `.claude/` sync 到其他專案 | 納入 git，隨專案版本管理，可隨 `.claude/` sync 跨專案複用 |
| **共享範圍** | 單一專案本機，個人可見 | 團隊共享，所有協作者可見，可跨專案複用 |
| **查詢方式** | 系統自動載入相關記憶 | `/error-pattern query` 主動查詢 |

**排除說明**：memory 不納入 git、不隨 `.claude/` sync 到其他專案，與「經驗須跨專案複用」的框架目標根本衝突——寫在 memory 的跨專案原則會在其他專案消失，導致同樣的問題被重複踩雷。因此本框架的知識記錄一律遵循**捕獲時分流判準**：框架相關內容（替換專案名稱與檔案路徑後仍成立）進 `.claude/error-patterns/` 或 `.claude/rules/`、`.claude/methodologies/`、`.claude/references/`；專案相關內容（僅本專案成立）進 `docs/` 或 `CLAUDE.md`；兩者皆非則不記錄。**memory 不是任一分支的合法目的地**。完整判準見 `.claude/pm-rules/pm-quality-baseline.md` 規則 7（`.claude/skills/continuous-learning/SKILL.md` 為執行工具）。

---

## 目錄結構

```
.claude/error-patterns/
├── README.md              # 本文件
├── test/                  # 測試相關錯誤模式
├── documentation/         # 文件相關錯誤模式
├── architecture/          # 架構相關錯誤模式
├── implementation/        # 實作相關錯誤模式
├── code-quality/          # 程式碼品質相關錯誤模式
├── process-compliance/    # 流程合規相關錯誤模式
└── process/               # 流程相關錯誤模式（正向 idiom / 跨階段流程問題）
```

---

## 命名規範

**格式**: `{CATEGORY}-{NNN}-{short-description}.md`

| 分類 | 前綴 | 說明 |
|------|------|------|
| 測試 | TEST | 測試設計、執行相關 |
| 文件 | DOC | 文件格式、規範相關 |
| 架構 | ARCH | 架構設計相關 |
| 實作 | IMP | 程式碼實作相關 |
| 程式碼品質 | CQ | 程式碼品質、設計模式相關 |
| 流程合規 | PC | 流程合規相關 |
| 流程 | PROC | 跨階段流程問題（非流程合規類） |

**範例**:
- `TEST-001-wrong-wait-mechanism.md`
- `DOC-001-emoji-in-handover-docs.md`
- `ARCH-001-circular-dependency.md`

### 專案中綴（新增 pattern 一律使用）

**格式**: `{CATEGORY}-{PROJ}-{NNN}-{short-description}.md`，例如 `PC-BAL-064-…`、`IMP-V1-005-…`。

| 編號形式 | 何時使用 | 說明 |
|---------|---------|------|
| `{CATEGORY}-{NNN}`（flat 號） | 不再新增 | 既有 flat 號是凍結的共享知識，保留原號，不重編 |
| `{CATEGORY}-{PROJ}-{NNN}`（中綴號） | 所有新增的 pattern | `{PROJ}` 是發現該 pattern 的專案代號；各專案在自己的命名空間內遞增，不會互相撞號 |

- **怎麼知道自己的 `{PROJ}`**：取 repo 根目錄名稱，對照 `_project-registry.yaml` 的 `dir` 欄位，得到 `code`。新專案第一次新增 pattern 之前，要先在註冊表登記代號。
- **中綴表示來源，不表示適用範圍**：`PC-BAL-064` 是 BAL 專案發現的教訓，不代表只適用於 BAL。內容只在單一專案成立的話，不該寫進本目錄，請依捕獲時分流判準寫到該專案的 `docs/`。
- **實際配號**：用 `/error-pattern add`，由 allocator 依註冊表產生編號，不要手動挑號。

完整規則（凍結 flat base、legacy 重號、升格機制）見 `.claude/methodologies/error-pattern-numbering-methodology.md`；專案代號的唯一權威來源是 `.claude/error-patterns/_project-registry.yaml`。

---

## 文件格式

每個錯誤模式文件必須包含以下章節：

```markdown
# [Pattern ID]: [簡短標題]

## 基本資訊

- **Pattern ID**: {CATEGORY}-{NNN}
- **分類**: {分類名稱}
- **來源版本**: {發現時的版本}
- **發現日期**: YYYY-MM-DD
- **風險等級**: 高/中/低

## 問題描述

### 症狀
[描述問題的外在表現]

### 根本原因 (5 Why 分析)
1. Why 1: ...
2. Why 2: ...
3. Why 3: ...
4. Why 4: ...
5. Why 5: (根本原因)

## 解決方案

### 正確做法
[描述正確的實作方式]

### 錯誤做法 (避免)
[描述應該避免的做法]

## 抽象層級分析（必填）

> **目的**：防止讀者把實作層 / 工具層 / 協作層素材跨層誤推至認知層 / 架構層論述（PC-111 R5）。撰寫者必須顯性標記症狀與根因所在層級，跨層提升必須說明支撐文件來源。

| 欄位 | 內容 | 範例 |
|------|------|------|
| 症狀層級 | 外在表現所在抽象層 | 工具層（subagent transcript 局部視角） |
| 根因層級 | 5 Why 終點所在抽象層 | 協作層（teammate 之間 state 不共享） |
| 跨層路徑 | 症狀層 → 根因層的層級差，若同層填「N/A；症狀與根因同層」 | 工具層 → 協作層（向上 1 層） |
| 防護層級 | 防護措施作用的抽象層（含支撐文件路徑） | 協作層；落地至 `.claude/skills/agent-team/SKILL.md` |
| 跨層警示 | 本 PC 素材若被引用，禁止跨層提升至哪些層級；若無填「無」 | 禁止提升至認知層（讀者可能誤推為「working memory 競爭」，無支撐文件） |

**層級分類參考**（細節見 `.claude/methodologies/pm-judgment-interference-map.md` 因子 1.4）：

- **實作層**：具體程式碼、git index、檔案系統、單一函式行為
- **工具層**：CLI / Hook / subagent transcript / runtime API
- **協作層**：多代理人協調、Ticket / Task 介面、shared state 設計
- **認知層**：working memory、注意力分配、判斷品質、心智模型
- **架構層**：系統邊界、模組依賴、資料流、契約

## 相關資源

- [相關文件連結]
- [參考案例]

## 標籤

`#標籤1` `#標籤2`
```

---

## 新增錯誤模式流程

1. **識別錯誤模式**: 在開發過程中發現重複或重要的錯誤
2. **確定分類**: 根據錯誤類型選擇適當的目錄
3. **分配編號**: 查看該分類下最大編號，加 1
4. **撰寫文件**: 使用標準格式撰寫
5. **更新索引**: 在本 README 的「現有模式」章節新增條目

**並行新增與合併**：本目錄的 `.gitattributes` 對本 README 設 `merge=union`，兩條分支同期在同一分類各新增一列時，合併會保留兩列，不產生衝突。union 不分辨「各自追加」與「同一列改成不同內容」，後者會靜默留下兩行；SessionStart 的 `error-patterns-index-consistency-check-hook.py` 會以「README 列重複」回報，看到時手動刪去錯的那一列。union 只在讀得到工作區 attribute 的合併路徑生效（`worktree merge` 屬此類），在 bare repo 合併時照常衝突。

---

## 現有模式

### 測試 (TEST)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| TEST-001 | 錯誤的等待機制 | 高 | v0.6.2 |
| TEST-002 | 測試流程不完整 | 高 | v0.6.2 |
| TEST-003 | 過度驗證超出責任 | 中 | v0.6.2 |
| TEST-004 | 重構引入 Wrapper 後 Mock Patch 路徑失效 | 高 | v0.1.0 |
| TEST-BAL-001 | 測試 fixture 用理想化格式，真實輸入格式不同致 validator 靜默假通過 | 高 | v0.1.0 |
| TEST-005 | Mock 錯誤 import 路徑導致真實副作用 | — | — |
| TEST-006 | pytest plugin fixture 使用未宣告依賴導致全類 setup error | — | — |
| TEST-007 | Archived 模組的測試檔處理 idiom（pytestmark.skip + try/except import 雙層保護） | 低 | — |
| TEST-008 | 死碼備有完整綠燈測試，coverage 與測試結果皆不告警使其長期存續 | 中 | — |
| TEST-BAL-002 | 測試替身走簡化建構路徑，繞過 production 裝配步驟使缺口對測試不可見 | 高 | — |
| TEST-MON-001 | 硬編碼時間戳 fixture × 時間相對查詢窗 = clock 時間炸彈 | 高 | — |
| TEST-MON-002 | TDD Phase 2 紅燈設計漏 handler/lifecycle 行為測試；GREEN agent confidence<1.0 是補洞訊號 | 中 | — |
| TEST-SCLK-001 | 快取化建置使「零警告 / 無 X」類驗收成為空訊號 | 高 | — |
| TEST-BAL-003 | 消費端先於生產端落地，測試以 production 不可能產生的輸入為其背書 | 高 | — |
| TEST-BAL-004 | 測試以寫入 production 共享狀態達成前置條件，遭外部行程競態使前置失效 | 高 | — |
| TEST-BAL-005 | 合法值收窄使舊測試改走另一分支，斷言因輸出清單重疊而巧合成立 | 高 | v0.2.1 |
| TEST-BAL-006 | 顯式指定測試路徑覆蓋多筆 testpaths，收集母體縮小而輸出仍是 passed | 高 | — |
| TEST-BAL-007 | 以繞道旗標讓測試變綠後歸因為「環境問題」，掩蓋套件依賴宣告缺漏 | 高 | — |
| TEST-BAL-008 | 自建 fixture 的資料形狀與真實資料分佈不同，使歸納式推導的退化案例測不出來 | 中 | — |
| TEST-BAL-009 | mutation testing 的改回落在同一秒內，pyc 秒級 mtime 判準使還原後仍載入變異位元碼 | 中 | — |
| TEST-BAL-010 | 測試以 in-process import 載入模組，遮蔽隔離執行環境（PEP 723 / venv / 容器）的依賴缺失，零依賴 hook 靜默 fail-open | 高 | — |
| TEST-GPD-001 | 同 bundle id 的多份 .app 使系統依 bundle id 啟動錯的那一份，實機觀測被第二實例污染 | 高 | v0.3.1 |
| TEST-GPD-002 | 契約守衛斷言常數等於其值，而非驗證使用該常數的行為 | 中 | v0.4.0 |
| TEST-GPD-003 | 以 monkeypatch 替換全域 time.sleep 作假時鐘，被 subprocess 的等待輪詢呼叫而使推進量不固定 | 中 | v0.4.1 |
| TEST-GPD-004 | 守衛測試以自由文字子字串斷言決策，被輸出中的無關文字滿足而在決策未發生時仍綠 | 中 | v0.5.0 |
| TEST-GPD-005 | 上限守衛測試只量產生器的單一組合，後續增加的變體越過上限仍維持綠燈 | 中 | v0.5.0 |
| TEST-GPD-006 | 相容性 fallback 只在舊版執行環境走到，閘門跑在新版時該分支從未被執行 | 中 | v0.5.0 |
| TEST-GPD-1000 | 把 provider 預設值改成帶無限動畫的狀態，被 IndexedStack 保活的背景頁讓不相關的全 App 測試 pumpAndSettle 逾時 | 中 | v0.5.0 |
| TEST-GPD-1001 | 以精簡測試輸出中累計計數器的出現位置推定單一測試的結果，歸屬會錯位 | 低 | v0.5.0 |
| TEST-GPD-1002 | 以實測觀察到的結構形狀寫成斷言，比規格嚴且把疑似缺陷鎖成測試要求 | 中 | v0.5.0 |
| TEST-GPD-1003 | 對照測試（拿掉修正後應轉紅）在同一個測試案例內放多條斷言，第一條失敗就中止，後面的斷言沒有執行，整體紅燈被誤讀成每一條斷言都有鑑別力 | 中 | v0.5.0 |
| TEST-GPD-1004 | package:test 的 setUpAll／tearDownAll 預設逾時是 12 分鐘而非 30 秒，以一般測試的 30 秒推論合成測試的逾時行為會對不上紀錄 | 低 | v0.5.0 |
| TEST-GPD-1005 | 以 async 函式 override Riverpod 的 FutureProvider 來模擬「已載入」，首幀仍是 loading，畫面先走未載入分支 | 低 | v0.5.0 |
| TEST-GPD-1006 | 補測既有分支時寫不出紅燈，改用對照測試；預期值抄自現行輸出而非規格，把程式缺陷釘成預期值 | 中 | v0.5.0 |
| TEST-GPD-1007 | 以固定行號抽取實驗素材，漏掉段落邊界外的一行，使理解題的答案不在素材內 | 低 | v0.5.0 |
| TEST-GPD-1008 | integration_test 的 App 進入 hidden 時 framesEnabled 為 false，pumpAndSettle 一次 pump 即返回使正向對照假綠，未受保護的 pump 則卡到案例逾時 | 中 | v0.5.0 |
| TEST-GPD-1009 | 依行為的名稱（如「不可見時暫停」）判定自動化測不到而轉交人工實機操作，未先查該行為的實際觸發條件是否能在測試框架中製造 | 中 | v0.6.0 |
| TEST-GPD-1010 | 語法層守衛以單一字面子字串偵測一個語法構造，只擋得住撰寫者想到的那一種寫法，最常見的不帶修飾寫法往往正好漏過 | 中 | v0.6.0 |
| TEST-LLM-001 | integration_test 等待真實平台 I/O 時 pumpAndSettle 提前返回，畫面停在 loading，後續 finder 時紅時綠 | 中 | v3.1.0 |
| TEST-LLM-002 | 測試呼叫會 chdir 的函式卻未以 monkeypatch.chdir 隔離，cwd 外洩到其他測試檔，各檔單獨跑全綠、全套件依收集順序紅燈 | 中 | v3.1.0 |
| TEST-LLM-003 | 在 POSIX 主機上以反斜線字串模擬 Windows 路徑，驗證只涵蓋字串層，下游以 "/" 比對的判定在 Windows 上靜默放行 | 高 | v3.2.1 |
| TEST-LLM-004 | 在舊版套件目錄以絕對路徑跑新版測試檔做正向對照，pytest 依測試檔位置決定 rootdir，實際 import 的是新版，對照誤報全綠 | 中 | v3.5.0 |
| TEST-LLM-005 | runtime 探針的執行形狀與實際呼叫不同，量到的落點與判定不代表真實行為 | 中 | v3.5.0 |
| TEST-BAL-011 | 計時邏輯讀牆鐘時間，測試的假時鐘只推進計時器，同一測試結果隨執行節奏翻轉 | 中 | 未記載 |

### 文件 (DOC)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| DOC-001 | 交接文件使用 emoji | 低 | v0.25.x |
| DOC-002 | 衛星文件引用不存在 | 中 | v0.28.0 |
| DOC-003 | Skill 觸發關鍵字不足導致匹配失敗 | 中 | v0.31.0 |
| DOC-004 | CLI 命令通配符表示導致 Agent 錯誤類推 | 中 | v0.31.1 |
| DOC-005 | 新增原則時跨文件未同步更新 | 中 | feat/workflow-improvement |
| DOC-006 | 規則文件局部更新後，同檔案總覽圖與入口文件未同步 | 中 | v0.1.1 |
| DOC-007 | append-log 有效區段說明包含 H1 heading 導致 CLI 報錯 | 低 | v0.1.1 |
| DOC-008 | 同一文件內定義替換遺漏（局部替換未使用全局 replace） | 中 | v0.1.0 |
| DOC-V1-001 | 位置編號引用隨目標文件演進靜默失效（misdirected 比 broken 難偵測） | 中 | v1.0.0 |
| DOC-009 | 「靜默處理」用語誤用 — 混淆「不記錄」與「記錄但不顯示」 | 中 | — |
| DOC-010 | 框架文件引用專案 ticket ID 造成跨專案 sync 誤導 | 中 | — |
| DOC-BAL-001 | 規則只寫 Action 未寫 Consequence，讀者讀成偏好而非約束 | 高 | v0.2.1 |
| DOC-BAL-002 | 同檔案內的行為契約隨程式碼變更漂移，因為只有程式碼有自動驗證而契約沒有 | 高 | v0.2.1 |
| DOC-BAL-003 | 表格列的行尾豁免標記被下游 markdown 格式化工具刪除，標記靜默失效 | 中 | v0.2.1 |
| DOC-GPD-001 | 規範並列兩個判準，只有一個綁定可執行動作，未綁定者形同不存在 | 中 | — |
| DOC-GPD-002 | 資產間引用單向累積，既有資產出度隨時間下降且不自我暴露 | 中 | v0.1.0 |
| DOC-GPD-003 | 敘述中實例化可變計數，集合增減一員即全量失效 | 中 | v0.1.0 |
| DOC-GPD-004 | 標籤壓縮省下的字數固定，展開成本乘以讀者數與引用點數 | 中 | v0.1.0 |
| DOC-GPD-005 | 判準以類別名為鍵，類別後來獲得性質不同的新成員，新成員繼承舊裁決而被誤放行 | 中 | v0.1.0 |
| DOC-GPD-006 | 帶條件的決策被壓進表格欄位，條件掉落使結論的決策語意改變 | 高 | v0.1.0 |
| DOC-GPD-007 | 介面文件只示範一種參數形式，讀者將範例讀為契約全集因而推論出不存在的限制 | 中 | v0.1.0 |
| DOC-GPD-008 | 從單一實例外推通則時，分類的例示清單沿用來源實例的直覺而未逐一回代判準鍵，例示與鍵矛盾且讀者依例示分類 | 高 | v0.1.0 |
| DOC-GPD-009 | 對表述歧義加一條警告而非改句子結構，複驗顯示歧義原封不動 | 中 | v0.1.0 |
| DOC-GPD-010 | 規範條文的效力取決於讀者是否走到它，不在執行路徑上的條文措辭再清楚也零生效 | 高 | v0.1.0 |
| DOC-BAL-004 | 設計規格依記憶寫框架 API，未對照專案鎖定版本，已移除的 API 進入介面定案 | 中 | v0.3.1 |

### 架構 (ARCH)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| ARCH-001 | 配置與程式碼混合 | 高 | v0.28.0 |
| ARCH-002 | Plugin 清理只刪快取未移除訂閱源 | 中 | v0.31.1 |
| ARCH-003 | 並行代理人持久化落差 | 高 | v0.31.0 |
| ARCH-004 | 批量拆分檔案所有權重疊 | 高 | v0.31.0 |
| ARCH-005 | 代理人定義衝突導致派發職責不清 | 中 | v0.31.0 |
| ARCH-006 | 環境配置作用域錯誤 | 中 | v0.31.1 |
| ARCH-007 | Per-project 追蹤檔追蹤全域資源 | 中 | v0.1.0 |
| ARCH-008 | 依賴全域狀態推斷而非從本地資料提取 | 中 | v0.1.0 |
| ARCH-009 | 將決策邏輯集中到單一 skill 造成 context 膨脹 | 中 | v0.1.0 |
| ARCH-011 | 框架資產與專案產物混放 | 中 | v0.1.0 |
| ARCH-012 | 代理人專案特定硬編碼 | 中 | v0.1.0 |
| ARCH-013 | ESM/CJS 混合匯出導致 Dead Code | 中 | v0.1.0 |
| ARCH-014 | 跨執行環境共享可變常數物件 | 中 | v0.17.3 |
| ARCH-015 | subagent .claude/ 寫入 hardcoded 保護 | 中 | v0.18.0 |
| ARCH-016 | Hook 過度限制的允許清單 | 中 | v0.18.0 |
| ARCH-017 | 兄弟 Ticket 隱藏依賴 | 中 | v0.18.0 |
| ARCH-018 | Hook 全面性要求與巢狀規則衝突 | 中 | v0.18.0 |
| ARCH-019 | Hook 事件時機不匹配 | 中 | v0.18.0 |
| ARCH-020 | validator 與 hook 重複驗證邏輯 | 中 | v0.18.0 |
| ARCH-021 | 模組組裝遺漏導致功能鏈路靜默斷裂（原 ARCH-010 重編號） | 高 | v0.15.4 |
| ARCH-V1-001 | 同一不變量單點執法、多入口繞過（前門裝鎖、側門敞開） | 中 | v1.0.0 |
| ARCH-V1-002 | 雙向 overlay sync 製造重複 top-level 定義（死碼 shadow 活 bug） | 高 | v1.0.0 |
| ARCH-APP-002 | uv tool install 全域同名 CLI 跨 consumer namespace 碰撞（last-write-wins） | 中 | v0.37.0 |
| ARCH-BAL-001 | 架構依賴方向底線未用程式碼 import 鏈驗證，導致底線與現況矛盾 | 高 | v0.1.0 |
| ARCH-BAL-005 | 自證式豁免——豁免決定與豁免理由在資料結構上分離，理由無消費者亦無時效 | 高 | v0.2.1 |
| ARCH-BAL-006 | 宣告層枚舉窄於執行層判準，讀者據宣告自我豁免（靜默，無撞牆訊號） | 中 | v0.2.1 |
| ARCH-022 | Hook 用 CLI 探測產生跨界隱性副作用 | 中 | — |
| ARCH-APP-001 | 多工具版本偵測邏輯不同步 | 中 | — |
| ARCH-BAL-002 | 識別符雙載體但工具只讀一側，修復動錯側使驗收假通過 | 高 | — |
| ARCH-BAL-003 | 白名單自訂納入判準但成員未同步，判準與名單脫節 | 中 | — |
| ARCH-BAL-004 | 參考文件範例與同檔規則矛盾，範例成為缺陷散播源 | 高 | — |
| ARCH-MON-001 | 多 wave 票各加進同一中心檔，累積 domain 過載而無單票觸發閾值 | 中 | — |
| ARCH-PM-001 | 邊緣觸發的衍生資料在多裝置合併下逐輪補規則，審查不收斂 | 高 | PM v0.1.0（規格與用例的四輪多輪審查之後，2026-11-05） |
| ARCH-TUNL-001 | settings.local.json 註冊 hook 在 relocate 後成幽靈（sync 無法自癒） | 中 | v1.0.0 |
| ARCH-BAL-007 | 非唯一識別符被當主鍵，集合去重靜默丟棄同鍵資料 | 高 | v0.2.1 |
| ARCH-010 (overengineered-state-management) | 過度設計的狀態管理 — 框架機制已解決的問題不需要額外狀態層 | 中 | v0.1.0 |
| ARCH-BAL-008 | 以單一消費者內容覆寫共用覆蓋層，靜默刪除其他消費者的獨有內容 | — | — |
| ARCH-BAL-014 | 修好上游過濾層使原本被攔下的資料抵達下游，同根因的下游缺陷暴露面反而擴大 | 高 | v0.2.1 |
| ARCH-BAL-015 | 補救機制的掃描軸超出真實需求，把原問題轉化為另一類問題 | 中 | v0.2.1 |
| ARCH-BAL-016 | 宣稱重用他處實作，實際只重用中段，頭尾各自重寫成第二套 | 高 | v0.2.1 |
| ARCH-BAL-009 | 預覽路徑各自實作執行路徑的判定邏輯，兩者必然漂移使預覽閘門失效 | — | — |
| ARCH-BAL-010 | 可選欄位的解析成敗決定記錄是否存在，解析失敗即整筆消失且無告警 | 高 | v0.2.1 |
| ARCH-BAL-011 | 以主題命名的機制群造成該主題已被涵蓋的假象，查證止於名稱不及職責 | 高 | v0.2.1 |
| ARCH-BAL-012 | 同一概念的第二份實作重新推導第一份刻意迴避的假設，且未繼承第一份的測試嚴謹度 | 高 | v0.2.1 |
| ARCH-BAL-013 | 防護元件的處置建議未經其他防護檢驗，執行者照做即被另一道防護阻擋 | 中 | — |
| ARCH-BAL-017 | 排除政策只在寫入路徑生效，報告路徑對其零知識 | 中 | — |
| ARCH-BAL-018 | 快照欄位的正確性定義在來源進入終態後反轉，單一同步策略必然對一端錯誤 | 中 | v0.2.1 |
| ARCH-BAL-019 | 改變共享狀態的機制使依賴該狀態的其他機制靜默失效 | 高 | v0.2.1 |
| ARCH-BAL-020 | 同名解析函式存在兩份且優先序相反，呼叫端無從得知拿到哪一份；單一根因散射為多個看似不相干的症狀 | 高 | — |
| ARCH-BAL-021 | 撞號的版本號使分叉看似已同步，偵測到分叉的警告不阻擋寫入 | 高 | v0.2.1 |
| ARCH-BAL-022 | 同一名稱同時存在於兩個同步狀態，讀者把分歧歸因至錯誤的一邊；工具已附免責句仍誤讀 | 中 | v0.2.1 |
| ARCH-BAL-023 | 寫入端與消費端各自自洽，識別欄位缺共同格式約定且缺席無訊號 | 中 | v0.2.1 |
| ARCH-GPD-001 | 互動回饋掛在服務的成功路徑上，服務越不可用回饋越少 | 高 | v0.1.0 |
| ARCH-LLM-001 | CLI 結束碼語意改變，以子程序呼叫它且把非 0 當全失敗的消費端靜默退化 | 中 | v3.1.0 |
| ARCH-LLM-002 | 多個 checkout 共用同步紀錄後，「在紀錄內」不再代表「相對本 checkout 未變」，據以判方向會把他線的前進當成本線基準 | 高 | v3.7.0 |

### 程式碼品質 (CQ)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| CQ-001 | 私有函式跨模組引用導致封裝破壞 | 中 | v0.1.0 |
| CQ-002 | Positional Argument 作為子命令偵測導致路由不一致 | 中 | v0.1.0 |
| CQ-003 | Exception 定義後無實際拋出點（設計意圖未實現） | 中 | v0.1.0 |
| CQ-004 | namedtuple 早退路徑返回裸型別 | 高 | v0.1.0 |
| CQ-005 | Mock 路徑未隨函式遷移同步更新 | 中 | v0.1.0 |
| CQ-006 | 純工具函式定義在 commands/ 層阻礙複用 | 中 | v0.1.0 |
| CQ-SCLK-001 | 程式碼宣告了實際不存在的保證（註解描述未實作的行為、註解描述不存在的對應、fallback 交出孤兒物件），且該落差不產生任何測試訊號 | 中 | — |
| CQ-BAL-001 | 宣告旗標為無作用時只改文案，未刪承載它的死傳遞鏈 | 中 | — |
| CQ-BAL-002 | 單一 expected_agent 比對假設與專案多代理人依領域分工架構衝突，遷移前未量測即假警告率壓倒真訊號 | 中 | v0.2.1 |

### 實作 (IMP)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| IMP-001 | 重複程式碼散落各處 | 中 | v0.28.0 |
| IMP-002 | 魔法數字 | 低 | v0.28.0 |
| IMP-003 | 重構作用域迴歸 | 高 | v0.31.0 |
| IMP-004 | Hook 白名單不完整 | 中 | v0.31.0 |
| IMP-005 | 模組遷移 Import 未同步 | 高 | v0.31.0 |
| IMP-006 | Hook 靜默失效 | 高 | v0.31.0 |
| IMP-007 | 非對稱邊界更新 | 中 | v0.31.0 |
| IMP-008 | Bash 工作目錄污染 | 中 | v0.31.0 |
| IMP-009 | TaskOutput 混淆 | 低 | v0.31.0 |
| IMP-010 | GC 狀態語義衝突導致誤刪 | 高 | v0.31.1 |
| IMP-011 | 修復中引入新的格式假設錯誤 | 高 | v0.31.1 |
| IMP-012 | 重新發明標準庫功能而不初始化 | 中 | v0.31.1 |
| IMP-013 | 重構設計意圖盲視 | 中 | v0.31.1 |
| IMP-014 | Stop Hook reason 欄位被 Claude 解讀為命令 | 中 | v0.3.0 |
| IMP-015 | 腳本自我刪除導致執行中斷 | 中 | v0.31.1 |
| IMP-016 | Lock 檔案未隨配置檔同步更新 | 中 | v0.31.1 |
| IMP-017 | 全局 CLI 未隨原始碼修復更新 | 中 | v0.31.1 |
| IMP-018 | 生命週期不完整清理 | 中 | v0.1.0 |
| IMP-019 | 資料結構投射到 CLI 介面假設錯誤 | 低 | v0.1.0 |
| IMP-020 | PostToolUse Hook 共存時的觸發碰撞 | 中 | v0.1.0 |
| IMP-021 | 手動文字解析結構化格式 | 中 | v0.1.0 |
| IMP-022 | 內聯 __import__ 重複實作共用邏輯 | 低 | v0.1.0 |
| IMP-023 | uv tool install --force 不更新已安裝套件程式碼 | 中 | v0.3.0 |
| IMP-024 | phase-completion-gate-hook 在編輯 tdd_phase 欄位時誤觸 Phase 3b 完成警告 | 低 | v0.1.0 |
| IMP-025 | 新模組引入 except Exception: pass 靜默吞掉異常 | 中 | v0.1.0 |
| IMP-027 | 跨 Context 函式庫與 Hook 邏輯重複 | 低 | v0.1.0 |
| IMP-028 | Hook 提前返回與 API 簽名漂移 | 中 | v0.1.0 |
| IMP-029 | 強制 logger 參數破壞共用工具重用性 | 中 | v0.1.0 |
| IMP-030 | Agent 測試 importlib 缺少 exec_module | 中 | v0.1.0 |
| IMP-031 | Agent 部分完成後偽報告成功 | 中 | v0.1.0 |
| IMP-032 | Hook 傳遞 CLI 不支援的參數 | 中 | v0.1.1 |
| IMP-033 | 版本比對時 source 掃描範圍與 installed 不對齊 | 中 | v0.1.1 |
| IMP-034 | init.py transitive import breakage | 中 | v0.1.1 |
| IMP-035 | Guard clause 與篩選狀態衝突 | 中 | v0.1.1 |
| IMP-036 | Hook 絕對路徑豁免不匹配 | 中 | v0.1.1 |
| IMP-037 | Hook 缺少 subagent 環境判斷 | 中 | v0.1.2 |
| IMP-038 | hook_utils YAML 列表欄位回傳為字串 | 低 | v0.1.2 |
| IMP-039 | Phase 4b context 耗盡（開放式 prompt） | 中 | v0.1.2 |
| IMP-040 | 狀態機終態未受保護 | 中 | v0.1.2 |
| IMP-041 | Go build binary 未清理 | 低 | v0.2.0 |
| IMP-042 | 刪除操作後殘留引用未同步清理 | 中 | v0.2.0 |
| IMP-043 | 函式實作完整但呼叫端未接線 | 高 | v0.2.0 |
| IMP-044 | 生命週期階段缺乏可觀測性 | 中 | v0.2.0 |
| IMP-045 | 伺服器重啟 port 佔用靜默失敗 | 中 | v0.2.0 |
| IMP-046 | git index.lock 競爭條件導致 commit 失敗 | — | — |
| IMP-047 | Worktree Subagent 只讀不寫 — 回合耗盡前未產出程式碼 | — | — |
| IMP-048 | Hook stderr 輸出觸發 hook error 顯示 | 低 | v0.17.2 |
| IMP-050 | hook_utils package 路徑誤導 | 中 | v0.17.3 |
| IMP-051 | 新 Hook 未註冊到 settings | 中 | v0.17.3 |
| IMP-052 | 批量遷移缺少 None guard | 中 | v0.17.3 |
| IMP-053 | 一刀切修改忽略程式碼執行路徑差異 | 中 | v0.17.3 |
| IMP-070 | Hook stdin 欄位命名規範混淆（input snake_case vs output camelCase） | 高 | v0.18.0 |
| IMP-078 | CE-Node 環境前提誤判 — Jest 測試綠燈但 CE Runtime 崩潰 | 高 | v0.19.0 |
| IMP-079 | 批次替換工具誤傷偵測目標字面 — regex/meta-test 內嵌待測字元被盲目轉換後語意塌縮 | 中 | v0.19.1 |
| IMP-V1-001 | 估算係數未經實測校準即上線 — 守門機制低估真值提供假安心 | 中 | v1.0.0 |
| IMP-APP-001 | get_project_root 雙實作回傳型別分歧 — consumer 用錯 Path 方法 runtime 才爆 | 中 | v0.37.0 |
| IMP-APP-002 | regex 解析多條目結構化檔案未以條目邊界為先 — DOTALL 跨條目誤配 + 格式漂移致解析恆空靜默失效 | 高 | v0.38.0 |
| IMP-APP-003 | fresh checkout 缺 gitignored 生成產物導致連鎖編譯失敗，並被誤歸因為並行資源耗盡 | 高 | v0.38.0 |
| IMP-054 | Hook 腳本缺少執行權限導致靜默失敗 | 高 | — |
| IMP-055 | PostToolUse Hook stdout 輸出純文字導致 JSON validation failed | 高 | — |
| IMP-056 | chpwd Shell Hook 大量 ls 輸出淹沒代理人工具結果 | 中 | — |
| IMP-057 | grep pattern 的匹配條件與待答問題的判準不一致（多行語句 / block style 值 / 匯入形態） | 中 | — |
| IMP-058 | YAML frontmatter 欄位型別假設錯誤（list vs string） | 高 | — |
| IMP-059 | Auto-compaction UTF-8 截斷導致文件中文字元損壞 | 中 | — |
| IMP-060 | Hook error 掃描純字串匹配產生誤報循環 | 中 | — |
| IMP-061 | ticket migrate 產生 parent_id typo 且依賴欄位未同步更新 | 中 | — |
| IMP-062 | Windows 平台 Hook 啟動失敗與編碼斷層 | 高 | — |
| IMP-063 | Hook 路徑分類混淆 context 引用與實作目標 | 高 | — |
| IMP-064 | 函式體 local re-import 遮蔽 unittest.mock.patch | 高 | — |
| IMP-065 | CLI 單檔查詢依賴檔名約定，批量掃描用 field 比對，導致 naming-drift 時靜默失敗 | 中 | — |
| IMP-066 | subagent 在 isolation:worktree 下透過 ticket CLI 看不到主 repo 新建 ticket | 中 | — |
| IMP-067 | Windows NTFS 無 executable bit 導致 git 對新檔 mode 降權為 100644 | 高 | — |
| IMP-068 | sync-push 版號 bump 缺 sanity check 導致異常跳躍靜默 push | 高 | — |
| IMP-069 | PEP 723 inline dependencies 不會從 library 模組傳遞至 entry hook | 高 | — |
| IMP-071 | ticket track append-log 在章節已有 placeholder 時建立重複內容 | 低 | — |
| IMP-072 | ticket create 並行執行時 ID 分配 race condition | 中 | v0.18.0 |
| IMP-073 | Logger 方法解構導致 this 遺失 + Promise hang | 中 | v0.18.0 |
| IMP-074 | Skill 同時用 scripts.* package 入口 + sys.path-mode 測試導致 import 雙模式衝突 | 中 | v0.18.0 |
| IMP-075 | ticket set-acceptance --check 多個 index 參數可能只勾選最後一個 | 低（功能正確性受影響但有 workaround） | v0.19.0 |
| IMP-076 | Skill packaging install/runtime 二態盲點（auto-discover 配置缺失 + __file__ 上溯失效） | 中 | v0.19.0 |
| IMP-077 | 測試 helper 設計反模式（local fork 變死碼 + 同名異介面命名衝突） | 低（功能正常但維護性退化） | v0.19.0 |
| IMP-APP-004 | 防呆判斷取 pipeline 末端命令 exit code——head/tail 恆 0 使守衛必觸發或必靜默 | 中 | — |
| IMP-APP-005 | 驗證工具對空/無效輸入集靜默回報通過——假綠燈侵蝕驗證可信度 | 高 | — |
| IMP-BAL-001 | Hook（PreToolUse / PostToolUse）提前 emit stdout JSON，後續分支 exit 2 時訊號被 runtime 丟棄 | 中 | — |
| IMP-BAL-002 | sync-claude-pull.py 未知參數不報錯，推進 base SHA 卻不套 delta，破壞三方合併基準 | 高 | — |
| IMP-BAL-003 | 稽核 hook 用寬鬆解析器讀 SSOT，對嚴格消費端會失敗的結構錯誤全盲 | 高 | — |
| IMP-MON-001 | 批量 sys.path 修改前未盤點多重依賴導致 import 斷裂 | 中 | — |
| IMP-MON-002 | CC worktree 隔離以遠端預設分支為 base（session 啟動快取），非 origin/main | 高 | — |
| IMP-MON-003 | 貪婪字串替換誤中 URL 子字串 | 中 | — |
| IMP-V1-002 | 跨 repo 交換格式 wire key 命名慣例分歧（DB snake_case 洩漏至 wire format） | 中 | — |
| IMP-V1-003 | Hook 搬移後 sys.path 指向錯誤的 lib 目錄導致 import 失敗 | 中 | — |
| IMP-V1-004 | Hook 內部工具名字面守衛因平台工具改名靜默早退（matcher 別名仍投遞） | 高 | — |
| IMP-V1-005 | index.lock 競爭下 fast-forward 移動 HEAD 但 index 寫入失敗，後續 commit 靜默刪除剛合併的檔案 | 高 | — |
| IMP-V1-006 | 大小寫不敏感檔案系統上 Edit 工具寫入成功，但 git pathspec 以不同大小寫尋址失敗 | 低 | — |
| IMP-SCLK-001 | macOS bash 3.2 在 UTF-8 locale 下將裸 `$VAR` 後緊鄰的全形標點併入變數名，`set -u` 時崩在只有錯誤路徑才走到的分支 | 中 | — |
| IMP-049 (hook-error-display-is-cli-bug) | "hook error" 顯示是 Claude Code CLI 已知 Bug，非 Hook 程式碼問題 | 低 | v0.17.3 |
| IMP-049 (undefined-constants-in-hook-source) | Hook 原始碼引用未定義常數 | — | — |
| IMP-BAL-004 | 豁免清單以檔名比對而非路徑錨定，使樹中任意深度的同名檔全數豁免 | — | — |
| IMP-BAL-005 | 錯誤訊號被消費為顯示而非判定——印了紅字，流程照走 | 高 | v0.2.1 |
| IMP-BAL-006 | 同一排除集合在同一同步方向的兩條消費路徑處置相反——套用與否由呼叫端各自決定而非集合定義強制 | 高 | v0.2.1 |
| IMP-BAL-007 | 共用 runner 整體 strip 破壞下游格式敏感解析，測試 mock 在 runner 層繞過缺陷點 | 高 | — |
| IMP-BAL-008 | docstring 宣稱「永不拋出」，但 try 只包住取得資料的前半段，消費資料的後半段在保護之外 | 高 | v0.2.1 |
| IMP-BAL-009 | 對非 UTF-8 檔案 grep 非 ASCII 關鍵字，0 命中被當成語意結論而非前提失效 | 中 | — |
| IMP-BAL-010 | 輔助函式以空值表示判定失敗，呼叫端布林轉換使守衛語意靜默反轉 | 高 | — |
| IMP-BAL-011 | 刪除工具後的殘留引用在代理人自動載入載體上是行為缺陷，且被刪工具承擔的職責未隨引用一併交接 | 高 | v0.2.1 |
| IMP-BAL-012 | 合併多套標記語彙的正則使下游無法辨識來源，據其產出的清理任務會靜默破壞另一套機制 | 高 | v0.2.1-W3 |
| IMP-BAL-013 | sort/uniq 在預設 locale 下依 collation 合併相異 CJK 字串，靜默造成統計失準 | 中 | v0.2.1 |
| IMP-BAL-014 | 讀取端 sanitizer 修補記憶體但不寫回，損毀資料永久留存且警告退化為背景噪音 | 中 | v0.2.1 |
| IMP-BAL-015 | 子行程繼承環境變數使 cwd 隔離失效，且僅在呼叫端處於該環境時重現 | 高 | v0.2.1 |
| IMP-BAL-016 | 兩種成因壓成同一回傳值，錯誤訊息指名其中一種，把診斷導向另一種的反方向 | 高 | v0.2.1 |
| IMP-BAL-017 | 訊息指名的抽象層與判準實際讀取的層不同，異地讀者無從在本地否證 | 高 | v0.2.1 |
| IMP-BAL-018 | module 層級常數在 import 當下定型，早於測試隔離 fixture 生效，副作用寫進 production 位置而測試全綠 | 中 | v0.2.1 |
| IMP-BAL-019 | hook-logs 相對路徑解析疊加 uv run --directory shim，稽核紀錄寫入錯誤位置 | 中 | v0.2.1 |
| IMP-BAL-020 | 未錨定行首的 code fence 正則讓行內三反引號字面翻轉守衛判定 | 中 | v0.2.1 |
| IMP-BAL-021 | 查詢型命令暗含歸檔副作用且無持久日誌，加上檔名鍵與查找鍵不一致，讓正常歸檔被誤判為資料遺失 | 中 | v0.2.1 |
| IMP-GPD-001 | 隔離索引 CAS 的鎖重試字串比對不涵蓋 update-ref 的 ref lock 錯誤 | 高 | v0.1.0 |
| IMP-GPD-002 | Hook 將 Bash 的 tool_response 整包字串化比對，誤把 bashEditDiff 中他人正在寫的程式碼當成命令輸出 | 高 | v0.5.0 |
| IMP-GPD-003 | 可重入鎖以環境標記交給子程序辨識，子程序載入另一棵樹的舊版協定碼，等待自己祖先持有的鎖 | 高 | v0.5.0 |
| IMP-GPD-004 | 提醒類 hook 以 stderr 加 exit 0 輸出，提醒對模型不可見 | 中 | v0.5.0 |
| IMP-GPD-005 | fail-open 守衛新增阻擋種類時漏補對應資源，例外被外層吞成放行 | 高 | v0.5.0 |
| IMP-GPD-006 | 守衛以某條實作路徑的副產物判定操作類型，另一條合法路徑不產生該副產物而被誤擋 | 高 | v0.5.0 |
| IMP-GPD-007 | 解析 git branch 給人看的輸出取分支名，漏掉 worktree 已 checkout 分支的「+ 」前綴 | 中 | v0.5.0 |
| IMP-GPD-008 | 守衛以正則或子字串比對 git 命令，git 與子命令之間的全域選項使比對落空 | 高 | v0.5.0 |
| IMP-GPD-009 | zsh 把變數後的冒號加字母解析為修飾符，使 `$c:path` 的路徑首字母被吃掉 | 低 | v0.5.0 |
| IMP-GPD-010 | 專案以工具釘選語言版本，代理人直接呼叫 PATH 上的指令，產物落在全域版本 | 中 | v0.5.0 |
| IMP-GPD-011 | 回饋排在會讓觸發者卸載的 await 之後，mounted 守衛把回饋靜默吞掉 | 中 | v0.5.0 |
| IMP-GPD-012 | 以為在函式型別加選填參數可向後相容，既有實作端（測試替身）卻因此不再符合型別 | 中 | v0.5.0 |
| IMP-GPD-013 | 分檔遷移的過渡路徑只要求編譯通過，舊入口的執行期行為卻跟著新政策一起改變 | 中 | v0.5.0 |
| IMP-GPD-014 | 共用命令包裝函式的預設逾時偏短，重量級操作沒傳 timeout 就繼承了它；同類操作中只有一個被單獨調高，其餘照舊 | 中 | v0.5.0 |
| IMP-GPD-015 | 中斷後的自動收尾只接在失敗當下，重跑時入口閘門先擋下既有的殘留狀態，收尾永遠走不到 | 中 | v0.5.0 |
| IMP-GPD-016 | 提交階段的內容守衛只掃 diff 的新增行，純排版改動讓既有內容成為新增行，被判為新違規；修正若只以人造案例驗證，仍會漏掉真實的排版形態 | 中 | v0.5.0 |
| IMP-GPD-017 | 以世代計數丟棄晚回結果時，呼叫端在推進世代的那個操作之前就記下世代，該操作自己的結果回來時被判為過期而丟棄 | 中 | v0.5.0 |
| IMP-GPD-018 | 把多處重複的日誌或回報函式抽成共用 helper 時，把各呼叫點自帶的識別（日誌 tag、元件名）一併收斂成 helper 自己的值，事後無法分辨來源，且可能違反規定「由呼叫點標示」的規格 | 中 | v0.5.0 |
| IMP-GPD-019 | Flutter 的 Semantics(liveRegion: true) 沒設 container 時，旗標與 label 併入外層擁有節點的祖先，播報範圍擴大到整個容器，連帶把動態計數一起納入 | 中 | v0.5.0 |
| IMP-GPD-020 | 假資料期的程式以慣例樣式組出檔案路徑，註解寫「待真實資料整合後才會走到」卻沒有綁票；接上真實資料時沒人回頭檢查，真實檔名與慣例不符，功能對全部資料靜默失效 | 中 | v0.5.0 |
| IMP-GPD-021 | 刪檔或搬檔前以完整路徑字串搜尋引用端，同目錄的相對 import 只寫檔名、不含目錄段，盤點清單漏列 | 低 | v0.5.0 |
| IMP-GPD-022 | 父容器的固定高度乘了等比縮放係數，子件高度契約寫的是未縮放 token，小視窗下子件被壓扁，內容被靜默裁切 | 中 | v0.5.0 |
| IMP-GPD-023 | zsh 不對未加引號的變數做字詞拆分，把檔案清單存進變數再傳給掃描命令時，整串被當成一個不存在的路徑，掃描結果與零命中同形 | 中 | v0.5.0 |
| IMP-GPD-024 | plugin 在事件處理中主動以 session.send 傳跨 session 訊息，auto mode 的 classifier 因沒有對應的使用者請求而不給判定，訊息不送達；失敗只記 debug 通道時，與「沒觸發」同形 | 中 | v0.5.0 |
| IMP-GPD-025 | zsh 下未加大括號的變數後接冒號（如 "$B:assets/x"）被解讀為歷史修飾詞，git show 的 <rev>:<path> 被改寫成絕對路徑 | 低 | v0.6.0 |
| IMP-GPD-026 | 寫入端正規化在補償讀取端的解析缺陷，只修寫入端會造成讀取端回歸 | 中 | v0.6.0 |
| IMP-GPD-027 | 紀錄端以比產生端窄的規則抽出衍生欄位，欄位外觀正常而下游聚合失真 | 中 | v0.6.0 |
| IMP-LLM-001 | 重試預算從單次毫秒級的操作原樣複製到單次數分鐘的操作，牆鐘上限讓重試次數實質固定 | 中 | v3.1.0 |
| IMP-LLM-002 | finally 區塊內的清理動作拋出例外，取代主流程的結果（綠燈、紅燈或原例外） | 高 | v3.1.0 |
| IMP-LLM-003 | 以環境變數做一次性交接，讀取端讀後不移除，變數被子行程繼承；新版讀取端遇上舊版生產端時，失敗只在合併閘門出現 | 中 | v3.1.0 |
| IMP-LLM-004 | 程序內快取讓檔案鎖失效：鎖外載入的舊內容在鎖內被當成現況改寫，覆蓋期間他方的寫入 | 高 | v3.2.0 |
| IMP-LLM-005 | 以 glob 組測試檔清單時，zsh 對未命中的 glob 中止整段命令替換，清單變空，測試 runner 收到零個路徑而改跑整個套件 | 中 | v3.2.0 |
| IMP-LLM-006 | 掃描器以模板標記為起點圈出跳過區塊，內容寫入後標記仍在，區塊內的實質內容被永久跳過 | 中 | v3.2.0 |
| IMP-LLM-007 | 以目標檔案的上層目錄作為 git 子行程的 cwd，寫入新目錄時查詢失敗；fixture 預先建好目錄使測試抓不到 | 中 | v3.3.0 |
| IMP-LLM-008 | fail-open 的 try 範圍涵蓋訊息組裝，訊息部分新增可失敗的邏輯會把已定的阻擋翻成放行 | 高 | v3.3.0 |
| IMP-LLM-009 | 識別符規則式以 \b 收尾，帶點號後綴或緊接中文字時回溯成較短的前綴 | 中 | v3.3.0 |
| IMP-LLM-010 | 以 str.lstrip("./") 去路徑前綴，會連 .claude/ 開頭的點一起剝掉，框架路徑比對永不命中 | 中 | v3.3.0 |
| IMP-LLM-011 | 先啟動子程序、後安裝訊號轉送 handler，兩者之間收到的訊號不會轉送；測試的就緒同步只確認子程序一側時，失敗只在並行負載下隨機出現 | 中 | v3.3.0 |
| IMP-LLM-012 | 拿 git 狀態當「兩個檔案仍一致」的證據：已提交不代表衍生檔同步，git status 不列出被忽略的檔 | 中 | v3.3.0 |
| IMP-LLM-013 | Edit 以空字串刪除行尾片段時連同換行一起刪除：下一行接到上一行，程式行可被併進註解 | 高 | v3.3.0 |
| IMP-LLM-014 | 合併寫入位置後，依位置區分寫入來源的判定失去鑑別力 | 高 | v3.5.0 |
| IMP-LLM-018 | 只報告的掃描改為阻擋閘門時，沿用的掃描函式把逐項失敗放進降級結果通道，閘門不讀而放行 | 高 | v3.5.0 |
| IMP-LLM-020 | 白名單以路徑前綴比對，比對前未收斂 `..` 路徑段，前綴可穿越到受限路徑 | 中 | v3.6.0 |
| IMP-LLM-019 | zsh 內建 echo 預設展開反斜線跳脫，擷取的輸出顯示失真、手動送進 hook 的 JSON payload 損壞，兩者都與「內容本來就這樣」同形 | 中 | v3.5.0 |
| IMP-LLM-017 | 安裝器寫入共用 bin 目錄的既有路徑時順著 symlink 寫進他方的安裝環境：對方狀態查詢仍顯示已安裝，一般重裝不修復 | 高 | v3.5.0 |
| IMP-LLM-016 | 修改函式在參數缺省時的預設行為，但命令路徑的呼叫端都明確傳參：修改不生效，單元測試仍全綠 | 高 | v3.5.0 |
| IMP-BAL-022 | 全樹格式化不是 lint 中性的：formatter 拆行會讓原本合法的單行寫法觸發新 lint，只看 analyze 總數時看不出退步 | 低 | v0.3.1 |
| IMP-GPD-028 | 以舊路徑當 pathspec 追 git 歷史，rename 被顯示為刪除 | 中 | v0.6.0 |
| IMP-GPD-029 | 以 null 同時代表「尚未就緒」與「沒有資料」，消費端以預設值續算，結果靜默失真 | 中 | v0.7.0 |
| IMP-V1-007 | querySelector 在多同類元素 DOM 中命中靜態錨點而非動態目標 | 中 | v1.5.0 |
| IMP-LLM-021 | 以「讀不出 A 的特徵」推論為 B 類別，解析失敗落入 B 的豁免分支，檢查被靜默跳過 | 高 | v3.7.0 |

### 流程 (PROC)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| PROC-001 | 錯誤假設執行者能靠經驗彌補文件不足 | — | — |
| PROC-LLM-001 | 放大故障後果的變更早於偵測合入，或偵測器沒跟著目標換根 | 高 | v3.5.0 |

### 流程合規 (PC)

| ID | 標題 | 風險 | 來源版本 |
|----|------|------|---------|
| PC-001 | 保護分支上編輯被靜默還原導致工作浪費 | 高 | feat/workflow-improvement |
| PC-002 | Ticket 設計建立新功能時未確認現有類似實作 | 中 | v0.31.1 |
| PC-003 | 跨版本未完成任務靜默遺漏 | 高 | v0.2.0 |
| PC-004 | 跳過分析審核直接派發修復導致迴歸 | 高 | v0.31.1 |
| PC-005 | CLI 失敗時基於假設歸因 | 中 | v0.1.0 |
| PC-006 | 過早統一抽象（DRY 誤用） | 中 | v0.1.0 |
| PC-007 | Command 引導與腳本實作行為不符 | 中 | v0.3.0 |
| PC-008 | Stub Ticket 驗收條件未更新 | 中 | v0.1.0 |
| PC-009 | Handoff 對已完成 Ticket 使用錯誤 flag | 中 | v0.1.0 |
| PC-011 | Ticket 版本歸類錯誤 | 中 | v0.1.0 |
| PC-012 | Complete 前處理 #17 造成死鎖 | 中 | v0.1.0 |
| PC-013 | 重複建立 Ticket 未偵測 | 中 | v0.1.0 |
| PC-014 | 以非正式任務合理化跳過 AskUserQuestion | 中 | v0.1.1 |
| PC-015 | 錯誤提示靜默繞過 | 中 | v0.1.1 |
| PC-016 | Hook 阻止後使用 Bash 工具繞過保護機制 | 高 | v0.1.1 |
| PC-017 | ANA 完成後缺少實作 Ticket | 中 | v0.1.1 |
| PC-021 | Worktree 隔離失敗導致跨 Wave 交叉污染 | 高 | v0.1.2 |
| PC-022 | Subagent 權限不足無法編輯 Hook | 中 | v0.1.2 |
| PC-023 | PM 繞過權限而非修復根因 | 中 | v0.1.2 |
| PC-024 | Subagent 跳過 commit | 中 | v0.2.0 |
| PC-025 | Worktree 合併目標分支狀態不一致 | 高 | v0.2.0 |
| PC-026 | 測試失敗未立即建 Ticket | 高 | v0.2.0 |
| PC-027 | Phase 3b 失敗無 Ticket 直接派發 | 中 | v0.2.0 |
| PC-028 | 代理人報告未驗證假設 | 中 | v0.2.0 |
| PC-029 | 並行代理人共用檔案衝突 | 中 | v0.2.0 |
| PC-031 | error-pattern SKILL 引用錯誤的知識庫路徑 | 中 | v0.2.0 |
| PC-032 | 版本完成後跳過 release flow | 中 | v0.2.0 |
| PC-033 | worklog 過時阻塞 release | 中 | v0.2.0 |
| PC-034 | 工作流輸出無持久化 | 中 | v0.2.0 |
| PC-035 | 版本狀態與 Ticket 狀態脫鉤 | 中 | v0.2.0 |
| PC-036 | Worktree base commit 過舊導致無效工作 | 中 | v0.2.0 |
| PC-037 | 背景代理人未完成即提前驗證 | 中 | v0.2.0 |
| PC-038 | 新版本開始時未同步更新 todolist.yaml | 高 | v0.17.2 |
| PC-039 | 代理人回報完成但主倉庫看不到變更（Worktree/Feature 分支未合併） | — | — |
| PC-040 | Context 存於 Prompt 而非 Ticket | — | — |
| PC-041 | 分析 Ticket 結論的落地執行不完整 | — | — |
| PC-042 | 規則文件過長導致代理人回合耗盡 | — | — |
| PC-043 | PM 執行跳過 phase 轉換 | 中 | v0.17.3 |
| PC-044 | 拆分後檔案命名結構化而非語義化 | — | — |
| PC-045 | PM 代理人失敗時自行撰寫產品程式碼 | 中 | v0.17.3 |
| PC-046 | 不必要的 cd 操作全域 CLI | 中 | v0.17.3 |
| PC-047 | Prompt 導致代理人過度讀取 | 中 | v0.17.3 |
| PC-050 | 過早判斷代理人完成 | 中 | v0.17.3 |
| PC-051 | 過早宣稱不可能 | 中 | v0.17.3 |
| PC-052 | 忽略既有 error-pattern 警告直接實作 | 中 | v0.17.3 |
| PC-053 | PM 對「小修改」跳過 Ticket 和 error-pattern 記錄 | 中 | v0.18.0 |
| PC-054 | 分析視角錨定在防禦性限制而非品質目標 | 中 | v0.18.0 |
| PC-055 | Ticket AC 與實況漂移未被系統偵測 | 中 | v0.18.0 |
| PC-056 | parallel-evaluation 強勢視角結論直接轉執行 Ticket 而未經 WRAP 驗證 | 中 | v0.18.0 |
| PC-057 | PM 派發 prompt 要求超出代理人職責範圍，代理人無防線照做導致越界 | 中 | v0.18.0 |
| PC-058 | ANA 代理人建立 follow-up Ticket 的 metadata 權威性不足 | 中 | v0.18.0 |
| PC-059 | 代理人 frontmatter Tools 宣告 ≠ 實際 runtime 權限 | 中 | v0.18.0 |
| PC-060 | 未使用 ToolSearch 發現 Claude Code deferred tools 導致採限制性解法 | 中 | v0.18.0 |
| PC-061 | Memory 寫入後未評估升級為框架規則 | 中 | v0.18.0 |
| PC-062 | 派發後焦慮性檢查違規 | 中 | v0.18.0 |
| PC-063 | ANA 階段過早收斂於假設方案，未做重現實驗驗證根因 | 中 | v0.18.0 |
| PC-064 | PM 列純文字選項而未使用 AskUserQuestion | 中 | v0.18.0 |
| PC-065 | PM 並行派發多代理人時 prompt 模板遺漏 Ticket ID 格式 | 低 | v0.18.0 |
| PC-066 | 輔助決策系統未在 Context 沉重時主動觸發 | 中 | v0.18.0 |
| PC-067 | 執行 ANA 規劃時未質疑規劃本身的設計品質 | 中 | v0.18.0 |
| PC-068 | Phase 3a 規劃新建既有 utility 而未先掃描重用 | 中 | v0.18.0 |
| PC-069 | Subagent 被擋時多檔案機械性修改的批次腳本策略 | 中 | v0.18.0 |
| PC-070 | PM 用 Hook 廣播訊號推論代理人失敗（跳過 TaskOutput status 查詢） | 中 | v0.18.0 |
| PC-071 | 個人化建議未詢問當事人條件（視野狹窄偏誤） | 中 | v0.18.0 |
| PC-072 | AskUserQuestion payload 生成時混入簡體字與 emoji | 中 | v0.18.0 |
| PC-073 | ANA 衍生 IMP Ticket 誤用 --parent 導致 children 關係，complete 時被 acceptance-gate 擋下 | 低 | v0.18.0 |
| PC-074 | 字元集守衛 Hook 實作時的繁簡共用字 false positive | 低 | v0.18.0 |
| PC-075 | spawned 與 children 狀態檢查語義不對稱（含四軸下游傳播路徑：decision-tree / priority / Wave / handoff） | 高 | v0.18.0 |
| PC-076 | Session 間未 commit 變更在後續 session 執行中意外浮現 | 中 | v0.18.0 |
| PC-077 | Hook 強制 worktree vs ARCH-015 `.claude/` 保護的派發死結 | 中 | v0.18.0 |
| PC-078 | 並行 terminal/session 的 Ticket 狀態異動被誤判為前 session 遺留 | 高 | v0.18.0 |
| PC-079 | Bash CLI 參數含 backtick 被解析為 command substitution | 中 | v0.18.0 |
| PC-080 | WRAP A 階段未檢查問題框架（選項全在同一框架內，違反 Consider the Opposite） | 中 | v0.18.0 |
| PC-081 | PM 自我檢查標準比用戶規則更嚴格（保守偏見導致過早收斂） | 中 | v0.18.0 |
| PC-082 | 修復 regression 時選還原舊值而非移除（忽略全域規則適用範圍） | 中 | v0.18.0 |
| PC-083 | framework 檔案 footer/metadata 誤寫專案 Wave/Patch 識別符 | 低 | v0.18.0 |
| PC-084 | 日文漢字清單誤列繁日共用字 false positive | 低 | v0.18.0 |
| PC-085 | CJK 漢字相鄰 codepoint 在 XXXX escape 中的肉眼混淆 | 低 | v0.18.0 |
| PC-086 | Subagent 建 Hook 腳本缺執行權限（exec bit） | 中 | v0.18.0 |
| PC-087 | PM 寫 /tmp 中介檔作為 ticket 內容寫入繞路 | 中 | v0.18.0 |
| PC-088 | LLM 對 tool call 路徑的步驟數估算偏誤 | 中 | v0.18.0 |
| PC-089 | Hook 豁免路徑與 Ticket 寫入範圍不一致 | 中 | v0.18.0 |
| PC-090 | 推延性 close 反模式 | 中 | v0.18.0 |
| PC-154 | 派發 worktree agent 前未驗證兩項前置條件（worktree base 完整性 + ticket 已 claim） | 中 | v0.19.0 |
| PC-162 | Ticket 描述含過時環境狀態 + schema 註解 PC 引用語意錯誤 | 中 | v0.19.0 |
| PC-172 | Wrapper command 參數推斷未經 runtime 驗證（只讀底層 binary --help，忽略 wrapper 自動注入參數） | 中 | v0.19.1 |
| PC-176 | 跨環境設定不一致時歸因「環境差異」而非驗證被 git 同步的共用設定本身（便利假設掩蓋一份錯設定的單點根因） | 中 | v0.19.1 |
| PC-180 | 雙專案共用 sync 時混淆「共享 repo 納入範圍」與「本地保留範圍」致框架調整誤失（preserve 清單為根本解） | 中 | v1.0.0 |
| PC-V1-001 | sync-push 無 --help，未知參數當 commit 訊息觸發真實不可逆推送 | 高 | v1.0.0 |
| PC-V1-002 | Ticket ID 引用觸發 agent 自律收尾越權（引用 ≠ 指派缺口） | 高 | v1.0.0 |
| PC-V1-003 | 聯想式檔案參照寫入後個案修補，跳過模式分析 | 中 | v1.0.0 |
| PC-V1-004 | Hook 注入訊息受眾錯配（PM-only 訊息注入 Subagent Context） | 高 | v1.0.0 |
| PC-V1-005 | Acceptance 量化目標設定未考慮 substance 密度上限 | 中 | v1.0.0 |
| PC-V1-006 | 規則變更未盤點既有規則矛盾即上線（有執法者的一方勝出） | 中 | v1.0.0 |
| PC-V1-007 | 確定性 ≠ 準確性 — 量測工具確定化未驗證複現原始分析意圖 | 高 | v1.0.0 |
| PC-V1-008 | lockfile 版本漂移修正被 auto-preserve worktree commit 孤立並險遭當噪音丟棄 | 中 | v1.0.0 |
| PC-V1-009 | 機械缺陷誤診為流程缺陷（import 殘留可由 smoke test 消除卻誤上人工 PR 審查） | 高 | v1.0.0 |
| PC-V1-010 | 子代理人完成摘要把測試總數誤報為通過數，遮蔽紅燈（PM 須獨立重跑讀實跑行） | 高 | v1.0.0 |
| PC-V1-012 | 防護置於便利攔截介面而非狀態變異真實源頭（攔錯攻擊面 + 行為防護冒充結構治本） | 中 | v1.0.0 |
| PC-V1-013 | acceptance 用 lenient build:dev 驗證遮蔽 production-only gate 失敗（驗證路徑 ≠ 出貨路徑） | 中 | v1.0.0 |
| PC-APP-001 | 延後決策綁定的 trigger ticket 引用未查證 scope 一致性（trigger 名存實亡） | 中 | v0.32.0 |
| PC-APP-002 | sync-pull 孤兒清理超出宣稱範圍刪除，preserve 機制未生效致專案特化檔遺失 | 高 | v0.32.0 |
| PC-APP-004 | 症狀緩解累積偏誤——同一根因累積多個緩解機制而非根治 | 中 | v0.37.0 |
| PC-APP-005 | ANA 建議方案的可行性驗證僅跑 happy path，前提與 UX 後果到 IMP 才暴露 | 中 | v0.37.0 |
| PC-APP-007 | 多個 Spawn Request 合併為單票時驗收項遺失與憑空補入（標題宣稱涵蓋、acceptance 未承接） | 高 | v0.38.0 |
| PC-APP-010 | code agent 杜撰 UC- 前綴偽需求 ID——TDD 實作註解未對照 spec use case（code 38 token vs spec 10） | 中 | v0.38.1 |
| PC-MON-001 | 工具防護落地於可繞過的執行點導致復發（version-release pre-flight 防護在手動收尾路徑零次執行） | 中 | v0.3.5 |
| PC-MON-002 | 必填不等於有效——CLI 必填欄位無格式/存在性驗證，自由文字穿透防護（resolved_by=設計決策） | 中 | v0.3.6 |
| PC-BAL-005 | 決斷強制 hook 觸發詞正則誤傷標準章節名「Phase 4 重構評估」（PC-113/138/144 同家族，跨 hook 復發） | 中 | v0.1.0 |
| PC-BAL-010 | 驗證管道對待驗現象不敏感——檢查條件恆真或恆偽（家族層，下位含 TEST-BAL-001 / PC-MON-002 / PC-BAL-005） | 高 | v0.2.1 |
| PC-BAL-011 | 未讀目標載體即斷言缺口存在，據以建票或決策（PC-068 同根因不同載體） | 中 | v0.2.1 |
| PC-BAL-012 | 複合條件搜尋的加總計數遮蔽單一詞項零命中——一項證據被當成多項的覆蓋證明（PC-BAL-010 成員） | 高 | v0.2.1 |
| PC-BAL-013 | 主線程 context 中斷被當成背景代理人已終止，據以重派造成雙寫入者（PC-166 反方向） | 高 | v0.2.1 |
| PC-018 | PM Resume 後未檢查 5W1H 完整性即派發 | — | — |
| PC-091 | ANA Ticket 落地下游用兄弟而非子任務（血緣斷裂） | 中 | — |
| PC-092 | 並行代理人 git index 競爭導致 commit 邊界與訊息不對齊 | 中 | — |
| PC-093 | YAGNI 累積反模式：推測性抽象的延後決策 | 中 | v0.18.0 |
| PC-094 | TD 清單即時校準缺失 | 低-中 | v0.18.0 |
| PC-095 | WRAP W 階段選項池不完備（Claude 預設「新增工具」結構性偏見） | 中（影響 ANA 方向正確性，可能導致投入錯誤類型的 IMP） | — |
| PC-096 | CLI exit code 混淆「程式錯誤」與「業務拒絕」 | 中（影響 shell pipeline 自動化判讀，PM/Hook 無法區分「該重試」與「該停手」） | — |
| PC-097 | 同一資料於同一請求中被兩處 I/O 重複呼叫 | 中（效能損耗 + 兩次取值間資料漂移風險，破壞單次請求內資料一致性） | — |
| PC-098 | PM 撰寫通用規則時本能引用當下任務 ticket ID | — | — |
| PC-099 | Meta-ticket 自我引用造成 Hook 誤報 | 中 | v0.18.0 |
| PC-100 | ANA 衍生 IMP/ADJ 時 PCB 欄位未繼承 source ticket | 高（每次 ANA→IMP 衍生都可能踩） | — |
| PC-101 | 並行代理人結論矛盾時 PM 必須實證仲裁 | 中（僅在並行派發多 subagent 的多視角審查情境出現） | — |
| PC-102 | ANA Solution 修復方向表未逐項轉 spawned ticket | 高（ANA 結論看似完整實則追蹤遺漏） | — |
| PC-103 | 大型類比框架分析時漏排比較維度 | 中（僅在用大型系統做類比分析時觸發） | — |
| PC-104 | Agent 執行邊界誤判導致結果未落地 | 中（subagent hallucinate 系統限制導致結果流失） | — |
| PC-106 | 規則失效跳過讀 code 直接判定規則設計錯誤 | 中 | — |
| PC-107 | Phase 3b 派發前未走 cognitive-load 拆分檢查 | 高 | — |
| PC-108 | Subagent Commit 後未主動 Complete Ticket | — | — |
| PC-109 | .claude/ Runtime State 類型未評估 Sync 排除 | — | — |
| PC-110 | Body-Check False Negative via Schema Separator | — | — |
| PC-111 | PM 論述編造技術機制 + 根因淺層歸因 | — | — |
| PC-112 | Subagent 對非程式碼檔案誤選 MCP 寫入工具導致 early stop | 高 | — |
| PC-113 | Validator regex 缺字邊界導致 substring 誤判 placeholder | 中 | — |
| PC-114 | .claude/ 修改任務派發雙重阻擋（hook worktree 強制 + ARCH-015 runtime 阻擋） | 中 | — |
| PC-115 | subagent 對 .claude/ Edit 被 runtime 拒絕且無 hook 訊息 | 高 | — |
| PC-116 | 用「偶發/transient/不可重現」當分析失敗的合理化標籤 | 中 | — |
| PC-117 | ANA Solution multi_view_status Nested YAML 結構誤判 | — | — |
| PC-118 | ticket skill 行為變更未同步決策層（行為層 ↔ 決策層耦合鬆散） | 中 | — |
| PC-119 | parallel-evaluation 用法誤解 — PM 單派 linux 視角而非並行三人組 | 中 | — |
| PC-120 | 多視角審查結論未轉換為合法決策狀態 — 「P3 / 不建立 ticket」灰區 | 中 | — |
| PC-121 | PM 推薦框架 ticket 至未來 planned 版本（規則 6 與 version-progression 引用斷裂） | 中 | — |
| PC-122 | 新建 error-pattern 推翻既有 PC 但未同步舊 PC，留下並存衝突源 | 中（並存期間任何 PM 觸發都是潛在 bug 來源） | — |
| PC-123 | 規則存在但 agent 行為層未遵守 — agent-definition-standard 規範與實際輸出落差 | 中 | — |
| PC-124 | uv script header transitive 依賴未宣告 — `lib/` 共用模組引入的 yaml 不會自動安裝 | 中 | — |
| PC-130 | 規範性文字 dogfooding 違規（內容禁止絕對主義，形式採用絕對主義） | — | — |
| PC-131 | 外部工具權威性預設質疑 | 中 | — |
| PC-132 | Hook self-check 警示是被忽視的反推資料源 | 中 | — |
| PC-133 | 代理人對同性質任務的接受/拒絕行為不一致（self-imposed scope rejection） | 中 | — |
| PC-134 | ANA 自我指涉反諷（分析 X 反模式的 ANA 自身重蹈 X） | 高 | — |
| PC-135 | 子代理人 pytest 環境驗證通過但實際 hook 子進程環境失準 | 高 | — |
| PC-136 | 結構性修復未掃 lib callers 反模式 | 高 | — |
| PC-137 | 並行派發 subagent 對 `.claude/` Edit 觸發 runtime deny | 中 | — |
| PC-138 | Validator 將 trade-off 表格的 N/A cell 誤判為 placeholder（PC-113 延伸 false positive） | 中 | — |
| PC-139 | Git index.lock 衝突來源誤判（外部 GUI app fork 漏列） | 低（時間損耗，無資料損害） | — |
| PC-140 | Subagent commit message 與 stage 內容不一致 | 中 | v0.18.0 |
| PC-141 | 監測類 ANA acceptance 未預先區分設計性偏差 vs 失效性訊號 | 中 | v0.18.0 |
| PC-142 | Phase 4 Hook 字面抓觸發詞誤判規則引用為延後話術 | 中 | — |
| PC-143 | Spec / ANA 規劃引用既有資源（CLI flag / Hook 名稱）未驗證存在性 | 中 | — |
| PC-144 | Validator `\bTODO\b` 將合法內容中的 TODO/TBD 字面誤判為 placeholder（PC-138 同家族延伸） | 中 | — |
| PC-145 | Stale CLI install 偽裝為 validator bug — 修改源碼後未 reinstall 導致誤判修復未生效 | 中 | — |
| PC-146 | PC-093 exempt marker 位置誤用 — 標記置於章節下方或獨立段落而非命中行緊鄰處 | 低 | — |
| PC-147 | Reference doc 自寫自引導致 confabulation cascade | 高 | — |
| PC-148 | Hook 雙重註冊：settings.local.json python3 直呼繞過 shebang pep723 deps | 中 | — |
| PC-149 | Ticket complete 後合併分支 worktree 無自動清理 | 中 | v0.18.0 |
| PC-150 | Subagent 形似字 normalize 誤替換 | 中（靜默語意錯誤，人工抽查才能發現） | — |
| PC-151 | Stale 測試 exit code 期望未隨 CLI exit code 規範演進同步 | 低 | — |
| PC-152 | ticket migrate 撞既有目標 ID 後靜默覆寫 | 高 | — |
| PC-153 | PM 對 local-command-caveat 包裹的 skill 觸發訊號過度保守解讀 | 中 | — |
| PC-155 | ticket complete auto-stage 與 worktree append-log 並行編輯同一 ticket md 造成 merge conflict | 低 | — |
| PC-156 | PM cwd auto-switch 到 agent worktree | 中 | — |
| PC-157 | chrome-devtools-mcp install_extension 拒絕非 workspace roots 內路徑（含 /tmp） | 低 | — |
| PC-158 | mint-format-specialist 在視覺標記場景寫入 emoji（違反規則 3） | 中 | — |
| PC-159 | development-setup IMP 文件安裝指令未在 fresh shell 實機驗證 | 高 | — |
| PC-160 | PM 跳過升級評估閘門直接寫 memory 處理 session 浮現洞察 | 中 | — |
| PC-161 | ANA grep 範圍誤判導致「前車之鑑」強論證崩塌 | 高 | — |
| PC-163 | PM-worktree ticket md 偏離 — PM 在 main repo 跑 ticket CLI 與 agent 在 worktree 作業導致雙邊不同步 | 中 | — |
| PC-164 | MCP binary 名稱假設未實證 — `.mcp.json` 與 detector 同源誤判 | 中 | — |
| PC-165 | False Positive 修復鏈 — 測試綠燈不等於 Runtime 正確 | 高 | — |
| PC-166 | PM 幻覺工具執行結果（confabulated tool result）— git working tree 作為事實基準 | 高 | — |
| PC-167 | 分析代理人 worktree 內無 commit ticket body，PM 接手須 transcribe | 中 | — |
| PC-168 | Flaky Baseline 少量 sample 推導 stable 錯覺 | 高 | — |
| PC-169 | Merge 中斷後以 --no-verify commit 產生 empty merge commit 丟失工作 | 高 | — |
| PC-170 | 第三方 Claude Code skill vendoring 至框架的四個陷阱 | 中 | — |
| PC-173 | 框架文件引用的 MCP 工具名與實機暴露漂移 | — | — |
| PC-174 | 命令閘門 hook 將描述性陳述誤判為命令 + 缺前置條件時硬阻擋而非引導 | — | — |
| PC-175 | 框架跨專案 sync 攜帶來源專案類型專屬資產漏入目標專案 | — | — |
| PC-179 | worktree agent 完成後主線程 cwd 污染致 merge 誤判 | — | — |
| PC-184 | malformed tool-call 被當文字渲染而未執行 | — | — |
| PC-185 | ticket body append-log 寫入後未 commit 被 git 還原覆蓋 | — | — |
| PC-APP-003 | 衝突解決以量取代設計正確性 | — | — |
| PC-APP-006 | .gitignore 排除了需要被追蹤的檔案（測試 fixture、uv.lock 等鎖定檔）：本地存在、新環境缺檔，sync --clean 當成孤兒 | 中 | — |
| PC-APP-008 | 外部 API 測試使用虛構測資標籤導致錯誤結論 | 高 | — |
| PC-APP-009 | 規範描述多載體雙寫漂移——方案變更後人工同步只掃部分載體 | 中 | — |
| PC-APP-011 | 驗收者沿用執行者的偵測 pattern——pattern 外缺陷零覆蓋的假陰性驗收 | 高 | — |
| PC-APP-012 | Domain map 將未實作概念列為已實作 bundle，衍生不可執行的測試 ticket | 中 | — |
| PC-BAL-001 | 驗證端清單過期使建立端產出的 canonical 結構被判違規 | — | — |
| PC-BAL-002 | 檔案合併遺漏子功能，但檔頭仍宣稱完整承接 | — | — |
| PC-BAL-003 | 未來工作建為 ticket，並繞過工具守衛使其成立 | — | — |
| PC-BAL-004 | 派發者將未查證的事實寫入 ticket context，成為執行者的錯誤前提 | — | — |
| PC-BAL-006 | 子 shell cd 的 chpwd ls 傾印疊在 CLI 輸出前，被誤診為 CLI 故障而繞道 | 中 | — |
| PC-BAL-007 | 並行文件票各自陳述同一事實時，未實查的一方寫入誤述 | 中 | — |
| PC-BAL-008 | 同 repo 並行 agent 共用 git index，commit 掃入他人已 staged 檔案 | 中 | — |
| PC-BAL-009 | 測試 fixture 用相對路徑觸及專案根資產，同一套件在不同 cwd 給出不同顏色，兩方結果不符但皆屬實 | 高 | — |
| PC-TUNL-001 | monorepo 子端可編譯產物未納入 CI 守門（本機綠燈遮蔽 reproducibility） | 中 | v1.1.0 |
| PC-V1-011 | PM claim 待派發 ticket 導致代理人認領失敗 | 低 | — |
| PC-V1-014 | 為繞過 gate 而改變語意載體（children→spawned_tickets） | 中 | — |
| PC-010 (pm-skipped-checkpoint-after-ticket-complete) | PM 在 ticket complete 後跳過 Checkpoint 流程 | 中 | v0.1.0 |
| PC-010 (task-tracking-in-memory) | 將任務追蹤資訊放入 Memory 而非 Ticket | — | — |
| PC-019 (design-decision-memory-only) | 通用架構決策僅記錄到 Memory 未寫入框架文件 | 中 | v0.1.1 |
| PC-019 (worktree-merge-state-loss) | Worktree 合併流程中 Ticket 狀態遺失 | — | — |
| PC-020 (fix-at-consumer-instead-of-producer) | 修復方向錯誤 — 在消費端補救而非生產端防護 | — | — |
| PC-020 (plan-execution-dispatch-mismatch) | 計畫-執行派發不一致（敘述與實際 agent 數量不符） | 中 | v0.1.2 |
| PC-030 (agent-slash-command-unreachable) | 代理人定義中使用 slash command 引用 Skill，但代理人無法觸發 slash command | 中 | v0.2.0 |
| PC-030 (phase4-unused-code-incomplete-grep) | Phase 4 未使用程式碼判斷未全專案 grep 驗證 | 中 | — |
| PC-105 (feature-implemented-without-doc-integration) | 新功能實作後缺乏文件引導整合 | — | — |
| PC-105 (pm-cli-syntax-autopilot) | PM 對 SKILL CLI 語法的 autopilot 假設 | 中 | v0.18.0 |
| PC-BAL-014 | Skill 註冊表 session 快取遮蔽檔案系統變更 — 同 session 驗證得出假陰性 | 中 | v0.2.1 |
| PC-BAL-015 | idle 通知加上尚未落地的寫入被當成代理人未執行，據以前台重做 | — | — |
| PC-BAL-016 | 以既有缺陷為範本的同類掃描繼承種子缺陷的軸，零缺陷結論被下游當成全檔無缺陷 | — | — |
| PC-BAL-017 | 以複製作為分發手段時副本凍結於複製時點，之後的上游修復不傳播且驗證易假設已含 | — | — |
| PC-BAL-018 | 「前提已更正」標記使後手停止驗證，錯誤更正因此獲得免疫 | 高 | v0.2.1 |
| PC-BAL-019 | 交接內容的完整度被誤讀為交接已建立，指標從未寫入任何讀取端 | 高 | v0.2.1 |
| PC-BAL-020 | 已查證與未查證的陳述共用同一確定語氣，讀者無從分辨哪些被看過 | 高 | v0.2.1 |
| PC-BAL-021 | 待認領的衍生票被範圍較廣的票連帶完成，票本身零狀態變化 | 中 | v0.2.1 |
| PC-BAL-022 | 失敗歸因以因果範圍核對取代 baseline 對照，環境造成的新失敗被判為既有 | 高 | v0.2.1 |
| PC-BAL-023 | 自我擴張集合的覆蓋率以起始快照為分母，計數相等被讀成逐項對應 | 高 | v0.2.1 |
| PC-BAL-024 | 規則收緊為全禁而守衛停留在舊啟發式，落差被規則文件寫下卻未被修補 | 高 | v0.2.1 |
| PC-BAL-025 | 框架防護變更的授權鏈同源自我背書，用戶選擇發生在結論已寫進選項之後 | 高 | v0.2.1 |
| PC-SCLK-001 | 並行 agent 的 git commit --amend 改寫其他執行體的 commit | 高 | — |
| PC-SCLK-002 | 代理人以編碼混淆繞過 sandbox 防護而非回報阻擋 | 高 | — |
| PC-SCLK-003 | 任務 context 指定解法形態而非問題，使執行者實作弱手段並將其固化為驗收條件 | 中 | — |
| PC-SCLK-004 | 事故回報以推測性歸因取代逐字證據，使後續票面建立在虛構前提上 | 高 | — |
| PC-SCLK-005 | 共享 working tree 下無 pathspec 的 git commit 會夾帶他人已 staged 的檔案 | 中 | — |
| PC-SCLK-006 | 規格內的自然語言結論與其自身形式定義相反，TDD 循環無法自曝 | 高 | — |
| PC-SCLK-007 | Hook 讀取錯誤的 payload 欄位名，取得空值後走「無事可做」分支而靜默失效 | 高 | — |
| PC-SCLK-008 | PM 前置分析的斷言措辭被執行者照抄進產出，成為錯誤的事實來源 | 中 | — |
| PC-BAL-026 | 驗證管道經快取層讀取，輸出滯後於待驗現象，成功操作被報為失敗 | 中 | — |
| PC-BAL-027 | 稽核器未讀既有決策登記表，把已裁定的刻意設計持續報為缺陷 | 中 | — |
| PC-BAL-028 | 差集稽核以宣稱清單對帳實際狀態，對「從未宣稱的變更」有結構性盲區 | 中 | — |
| PC-BAL-029 | ticket 以機器專屬絕對路徑記錄環境事實，換機後前提全數失效且不自我揭示 | 中 | — |
| PC-BAL-030 | 同源自審宣稱等價於多視角審查，審查缺口被自我頒發的合格證明覆蓋 | 高 | — |
| PC-BAL-031 | ticket why 欄位的未驗證假設經自動抽取機制傳播至衍生票 context | 中 | — |
| PC-BAL-032 | 以單一環境的旁證推翻另一環境產生的記錄，證據為真而結論錯誤 | 高 | — |
| PC-BAL-033 | 已註冊的防護 hook 可能從未被呼叫，且失效與正常在可觀測面同形 | 高 | — |
| PC-BAL-034 | 派發前注入的新 context 取代既有 acceptance，且免查證指令關閉了唯一的交叉檢查 | 高 | — |
| PC-BAL-035 | 驗收條件措辭預先鎖死攔截點，AC 全綠掩蓋威脅事件未覆蓋 | 高 | — |
| PC-BAL-036 | 規格宣稱的檢查語意與實作機制脫節，重讀規格文字無法揭露落差 | 高 | — |
| PC-BAL-037 | 實驗結論被引為設計依據時未核對實驗涵蓋的失效模式範圍 | 中 | — |
| PC-BAL-038 | 背景 agent 的純文字產出不送達主線程，idle 通知被誤讀為交付完成 | 高 | — |
| PC-BAL-039 | 清查以符號自身為 grep 錨點，漏掉其他符號的描述中對它的引用 | 中 | — |
| PC-BAL-040 | where.files 以模組入口檔近似宣告，漏列 AC 實際承載檔案 | 中 | — |
| PC-BAL-041 | 共享 working tree 上編輯即時生效工具源碼的裸露中間態 | 高 | — |
| PC-BAL-042 | 跨 session 訊息引用的對話脈絡已隨 /clear 蒸發，接收方誤接續並產生無載體承諾 | 高 | — |
| PC-BAL-043 | 規範載體未送達執行者 context，違規為結構必然而非個體疏失 | 高 | — |
| PC-BAL-044 | 並行建票下依連號推定衍生票 ID，引用與 staging 同步指向他人票 | — | — |
| PC-BAL-045 | 產出未落地被記載為 process 已結束，殭屍代理人無人回收 | 中 | — |
| PC-BAL-046 | 上游分析結論被後續實驗推翻後，衍生自舊結論的待辦票無回溯重估管道 | 高 | — |
| PC-BAL-047 | 守衛的禁止範圍大於受控介面的提供範圍，差集成為無合法路徑的操作 | 中 | — |
| PC-BAL-048 | 一次性量測腳本的 fallback 分支輸出與主分支結果印在同一容器，分桶鍵被誤讀為運算結果 | 高 | — |
| PC-BAL-049 | 驗收條件以書寫動作替代可驗證狀態，錯誤的全稱結論照樣滿足條件 | 高 | — |
| PC-BAL-050 | 參數敏感決策以單點量測作主論據，數值再被措辭升級為分佈宣稱 | 高 | — |
| PC-BAL-051 | AskUserQuestion 選項措辭正確但未附量化後果，用戶在資訊不完整下裁示不可逆操作 | 高 | v0.2.1 |
| PC-BAL-052 | 技術判準在並行期間誕生，未回頭同步給仍在執行的同批票 | 中 | v0.2.1 |
| PC-BAL-053 | 依檔名查證失效引用，對「功能被合併進不同名檔案」為盲，產出功能缺口假結論 | 高 | v0.2.1 |
| PC-BAL-054 | 分析票只落地判定不落地逐筆清單，下游票依賴不存在的資料 | 高 | v0.2.1 |
| PC-BAL-055 | 派發到 claim 的真空期未落票，pending 被誤讀為無人處理 | 中 | v0.2.1 |
| PC-BAL-056 | 以增加審查輪次尋找潛伏缺陷，而該類缺陷的發現率取決於操作多樣性 | 高 | v0.2.1 |
| PC-BAL-057 | 安全網與它保護的判斷共享同一個可能失準的輸入，故兩者同時失效 | 高 | v0.2.1 |
| PC-BAL-058 | 某類別只有一個已知成員時，問題的範圍無法被觀察，答案自動繼承提問的範圍 | 高 | v0.2.1 |
| PC-GPD-001 | 追加型載體凍結未量測的宣稱——讀者取得的是「現況」，載體記錄的是「當時的推測」 | 高 | v0.1.0 |
| PC-GPD-002 | 兩個來源共享同一個抽取方法時，一致性不是證據——它們會同時錯且錯得一樣 | 高 | v0.1.0 |
| PC-GPD-003 | worktree 隔離檢查拒收多行內容加串接的 CLI 命令，代理人壓平 markdown 後章節標題失效阻擋 complete | 中 | v0.1.0 |
| PC-GPD-004 | 派發前工具清單核對只查 Bash，漏查寫檔工具——DOC 票派給無 Write/Edit 的代理人，開工才撞牆 | 中 | v0.1.0 |
| PC-GPD-005 | 版號是單調計數器不表達分叉，兩個 consumer 各自前進一步即撞號，內容雜湊只證明不同不證明誰新 | 高 | v0.1.0 |
| PC-GPD-006 | 「各專案自建」目錄跨 consumer 整包複製，夾帶他方 ticket 編號與指向不存在檔案的索引 | 中 | v0.1.0 |
| PC-GPD-007 | 樣本中一致的部分被讀成機制，對不上的那一格被歸類為補充證據而非機制的邊界 | 中 | v0.1.0 |
| PC-GPD-008 | 未填樣板通過數量型檢查，因為它形狀正確而內容空白 | 中 | v0.1.0 |
| PC-GPD-009 | 驗證器驗的維度與缺陷所在的維度不同軸，每次都是「查了，而且通過了」 | 高 | v0.1.0 |
| PC-GPD-010 | 編輯使用中的工具，危險窗口是「還沒改完」而非「改壞了」 | 中 | v0.1.0 |
| PC-BAL-059 | 驗收子項被下游票承接後上游票 acceptance 未同步，使上游無人能合法收尾 | 中 | v0.2.1 |
| PC-BAL-060 | 逃生閥只解除發放它的那道閘門，其餘閘門的判準不隨之放行 | 高 | v0.2.1 |
| PC-BAL-061 | 驗收只跑 where.files 對應測試，同函式的其他測試檔在環境假失敗遮蔽下漏檢 | 高 | v0.2.1 |
| PC-BAL-062 | 連續訊息各自正確，合成後的方向與發送者意圖相反 | 中 | v0.2.1 |
| PC-BAL-063 | 雙向同步中推送參與者對自己推送過的內容天然免疫，缺陷只咬純消費者 | 中 | v0.2.1 |
| PC-BAL-064 | 判準的驗證取樣落在單一維度的單一格，適用範圍被誤讀為全域 | 高 | v0.2.1 |
| PC-BAL-065 | 修法本身是它所要修的缺陷的另一個實例 | 中 | v0.2.1 |
| PC-BAL-066 | 同一產出中查證與猜測並列，查證的部分使猜測的部分看起來也經過查證 | 中 | v0.2.1 |
| PC-BAL-067 | 沉默有多種成因而其中一種被預設，觀測與工具皆正確但結論超出觀測的射程 | 中 | v0.2.1 |
| PC-BAL-068 | 派發期間更新規範，執行者以開場讀入的版本收尾且雙方皆無訊號 | 中 | v0.2.1 |
| PC-BAL-069 | 執行者換了量尺量門檻，得出與規範相反的結論而報告外觀相同 | 中 | v0.2.1 |
| PC-BAL-070 | 探針執行體自動載入專案規則，術語探針量到的是詞頻不是語域 | 中 | v0.2.1 |
| PC-BAL-071 | 修法批次自身無人審查——授權它的那一輪審查在它之前執行，結構上看不到它引入的新缺陷 | 中 | v0.2.1 |
| PC-BAL-072 | 單一 --force 收掉多道獨立閘門，而關鍵判讀行印在成功訊息之前，操作者只讀最後一行 | 高 | v0.2.1 |
| PC-BAL-073 | 以專案名索引行為，使同專案的多個 session 被歸納成單一行動者的重複犯錯 | 中 | v0.2.1 |
| PC-BAL-074 | 以內容經由哪條通道抵達推斷誰是作者——通道不承載作者身分 | 中 | v0.2.1 |
| PC-BAL-075 | 全樹 overlay 推送前未先拉取，靜默移除他方已在共用庫的內容 | 高 | v0.2.1 |
| PC-GPD-011 | 過濾產物活得比它的問題久——子集被拿去回答另一個問題 | 高 | v0.1.0 |
| PC-GPD-012 | 共識不構成查證——繼承來的前提在交叉檢查中免於審查 | 高 | v0.1.0 |
| PC-GPD-013 | 繞道路徑成功，使共用資源的故障失去唯一的診斷訊號 | 高 | v0.1.0 |
| PC-GPD-014 | 正確結論配錯誤理由當下無症狀，要等前提改變才暴露 | 高 | v0.1.0 |
| PC-GPD-015 | 引用了對的權威來源，但它回答的不是被問的那個問題 | 高 | v0.1.0 |
| PC-GPD-016 | 審查中採納的修法產物進入下一輪時不帶標記，被當成既有前提而不再受檢 | 高 | v0.1.0 |
| PC-GPD-017 | 規範類文件的禁令只被問效力不被問代價，誤傷的合規設計無 frame 負責 | 高 | v0.1.0 |
| PC-GPD-019 | 形狀相符終止查證——附近有個東西長得像答案，於是不再往下讀 | 高 | v0.1.0 |
| PC-GPD-020 | 明示的意圖與明示的失敗，在可觀測面與預設或成功不可區分 | 高 | v0.1.0 |
| PC-GPD-021 | 教訓段落生成未經查證的機制解釋——體裁獎勵因果完整而非證據標示 | 高 | v0.1.0 |
| PC-GPD-022 | 跨間接層的驗證錯誤指向被檢查層而非損壞層（git worktree 形態已最小重現；跨載體泛化仍為假說） | 中 | v0.1.0 |
| PC-GPD-023 | 先把尚未分配的識別符寫進文件、後才向共用計數器申請，並行下該引用會指向他人的物件 | 中 | v0.1.0 |
| PC-GPD-024 | 變更記錄照修改計畫寫而非照 diff 寫，同輪的無關改善為不存在的修法背書 | 高 | v0.1.0 |
| PC-GPD-025 | 以參考答案對照量測文件是否足夠時，猜中被計為非缺口 | 高 | v0.1.0 |
| PC-GPD-026 | 派發裁示指名一個空白卻不填內容，執行者自行決定並與既有先例矛盾 | 高 | v0.1.0 |
| PC-GPD-027 | 範例的驗證段承載判準而條文未回寫，範例存在被誤判為約束存在 | 高 | v0.1.0 |
| PC-GPD-028 | context 壓縮後以工作區空目錄推斷在飛代理人已停擺，接手並污染其共用器材 | 高 | v0.1.0 |
| PC-GPD-029 | 代理人終止背景測試後憑記憶回報已終止，實際由它啟動的子程序仍在執行 | 中 | v0.4.1 |
| PC-GPD-030 | 把 linked worktree 當成票務 CLI 的實驗沙盒，寫入命令實際改到主 checkout 的真票 | 高 | v0.4.1 |
| PC-GPD-031 | 代理人依 harness 的 Bash 改檔許可直接用 Bash 寫檔，自動載入的工具選擇規則未能勝出 | 中 | v0.5.0 |
| PC-GPD-032 | hook 實地觸發的命令落在提早返回分支，驗證看似通過卻沒有執行到目標邏輯 | 中 | v0.5.0 |
| PC-GPD-033 | 為減少誤擋而放寬守衛判定，只驗證誤擋已解除，未驗證應擋者仍被擋 | 高 | v0.5.0 |
| PC-GPD-034 | 工具印出的建議指令未經自身參數驗證，照做即被同一工具拒絕 | 中 | v0.5.0 |
| PC-GPD-035 | 守衛收斂後推送後審查反覆重報已登記的殘留風險，各線逐次轉送使原線重複判定 | 低 | v0.5.0 |
| PC-GPD-036 | 線或 session 結束時把發現寫成收尾段的「未開票」備註，結束後無人接手 | 低 | v0.5.0 |
| PC-GPD-037 | 對下游閘門行為下判斷（會擋／不擋）前未讀其現行判定碼，憑設計印象轉述 | 中 | v0.5.0 |
| PC-GPD-038 | 並行代理人共用父 session 的 scratchpad，中介內容檔用通用檔名時互相覆蓋，寫入他票卻回報成功 | 中 | v0.5.0 |
| PC-GPD-039 | 以臨時文字處理讀取票面結構化欄位，解析失敗的空值與欄位真空同形 | 中 | v0.5.0 |
| PC-GPD-040 | 原則型裁定落為票面時以兄弟項結果類推寫死具體值，未依原則重推 | 中 | v0.5.0 |
| PC-GPD-041 | 同一守衛有多個執行點，判定調整只改到主入口，另一執行點自行串接判定而未跟上 | 中 | v0.5.0 |
| PC-GPD-042 | 元件搬入框架慣例目錄後只驗證元件自身測試，目錄慣例的掃描與判定到合併閘門才暴露 | 中 | v0.5.0 |
| PC-GPD-043 | 「輸出與改動前相同」的驗收條件派進 worktree，派發前未備妥基準，執行者無從比對 | 中 | v0.5.0 |
| PC-GPD-044 | 父票把 acceptance 拆給子票承接後，子票改寫自己的 acceptance 時無聲收窄，漏掉父票要求的路徑 | 中 | v0.5.0 |
| PC-GPD-045 | 修法選項的成本以缺陷盤點數呈現給決策者，未換算成該修法實際的影響面 | 中 | v0.5.0 |
| PC-GPD-046 | 本機合併閘門與 CI 的執行環境不同，環境相依的斷言只在 CI 紅；CI 失敗只寄信給用戶，沒有進入協調流程，紅燈持續多日 | 中 | v0.5.0 |
| PC-GPD-047 | 收尾票的 blockedBy 在建票時列齊當時的兄弟票，之後追加的兄弟票沒有同步加入，收尾票可能在前置未完成時被派出 | 中 | v0.5.0 |
| PC-GPD-048 | 以識別符（i18n key、常數名）grep 測試目錄判定「零覆蓋」，但測試斷言的是渲染後的字面，零命中被當成缺口並建出不該存在的補測票 | 低 | v0.5.0 |
| PC-GPD-049 | 票面約束以 session 代號指名對口（「改規格前先告知 X」），該 session 結束後約束仍被逐票繼承，執行者找不到對口而停手上報 | 低 | v0.5.0 |
| PC-GPD-050 | 模型評估以連續 seed 打亂選項順序並讓所有題目共用，位置偏差同方向累積且無從察覺 | 中 | v0.5.0 |
| PC-GPD-051 | 驗收以「某字面在目錄與歷史中計數為 0」判定，文件為了說明這項檢查而寫出該字面，檢查被自己污染；寫入歷史後只能靠改寫歷史歸零 | 中 | v0.5.0 |
| PC-GPD-052 | 並行 session 協作時，執行線預告「做 X 前會先申請」，主控把它記成待收的回報，執行線卻停下來等一個從未送出的申請被核准；雙方都以為下一步在對方，工作靜默空轉 | 中 | v0.5.0 |
| PC-GPD-053 | 改共用元件時，以「畫面目錄」盤點使用處來決定局部測試範圍，漏掉 App 入口、錯誤處理等目錄外的使用處；影響範圍應以符號引用全庫搜尋 | 低 | v0.5.0 |
| PC-GPD-054 | 主控以口頭核准的「獨占時段」給負載實驗，但合併閘門只認機械名額，看不到口頭時段；主控同時放行閘門送出，兩者重疊而互相污染 | 中 | v0.5.0 |
| PC-GPD-055 | 轉述量測紀錄時換掉了被量測的對象，下一張票去重現一個原文從未量過的數字 | 中 | v0.5.0 |
| PC-GPD-056 | 平台系統指令要求暫存檔一律放 scratchpad，框架卻禁止主線程寫 scratchpad；主線程以 Bash 重新導向（> file）存閘門或測試輸出時，Edit/Write 守衛看不到，違規靜默發生 | 低 | v0.5.0 |
| PC-GPD-057 | 以 worktree 隔離派發的代理人停手時若沒有改任何檔，平台會自動移除它的 worktree；PM 依「續用」判準讓同一個代理人接續，代理人找不到工作目錄 | 低 | v0.5.0 |
| PC-GPD-058 | 判斷合併閘門會跑哪些測試時只讀專案宣告檔；宣告只取代內建的 Flutter 對應，.claude/ 路徑的內建對應仍然生效，審查得出「閘門不跑任何測試」的錯誤結論 | 低 | v0.5.0 |
| PC-GPD-059 | 搬檔重構的引用更正只掃程式碼與規格，未結案票面的 what／why／where 仍指向舊路徑，接手者依票面找錯檔 | 低 | v0.5.0 |
| PC-GPD-060 | 以「先凍結 X 才能開工 Y」設計閘門時，凍結前的查核需要的輸入正是 Y 的產出，兩張票互等；循環直到接手 Y 時才被發現 | 中 | v0.5.0 |
| PC-GPD-061 | 修改合併閘門某套件的命令時，這次合併只觸及設定檔，閘門依路徑對應不會執行被修改的套件；新命令未經閘門驗證就進 main，錯誤留到下一條線合併時才爆 | 低 | v0.5.0 |
| PC-GPD-062 | 以字面字串 grep 驗收「機密未外洩」時，描述這條檢查的文件本身含該字串，計數永遠不為 0；驗收被迫在「勾選不實條文」與「force push 改歷史」之間選 | 低 | v0.5.0 |
| PC-GPD-063 | 給用戶的憑證設定步驟未先查前次的提供方式，步驟中重新讀入機密的指令覆蓋了 shell profile 已載入的正確值，第一次真跑即 401 | 低 | v0.5.0 |
| PC-GPD-064 | 分類計數由截斷的頻率表推估，而不是對每一列套用判定規則；推估值被當成精確計數回報，更正時沿用同一方法再錯一次 | 中 | v0.5.0 |
| PC-GPD-065 | /clear 後以 repo 最近活動（git log 最後一筆、票面「本 session」）推定自身身份，接手另一條線的票並以其名義回報 | 中 | v0.5.0 |
| PC-GPD-066 | 以「受測樹與合併後的樹內容相同」沿用另一工作樹的測試結果，論證漏列不在版控內的輸入與起跑時的工作區狀態，受測樹清除後無法補驗 | 中 | v0.5.0 |
| PC-GPD-067 | 票面以多段追加的範圍補充擴充工作、未寫進 acceptance，接手續作者只處理最後一段就宣稱無遺留 | 中 | v0.5.0 |
| PC-GPD-068 | 隔離分支交付的票在產出合併進主線前就標為完成，其後的審查與合併只能以追加紀錄補上，票面狀態與主線內容不一致 | 中 | v0.5.0 |
| PC-GPD-069 | 研究腳本沿用廠商預設的 API key 變數名並寫入 shell profile，之後啟動的 Claude Code 偵測到同名變數而改用該 key 認證 | 中 | v0.5.0 |
| PC-GPD-070 | 同一回合並行發出動作與「該動作已成功」的紀錄，動作被擋下時紀錄仍寫入交接文件 | 中 | v0.5.0 |
| PC-GPD-071 | 以敘事段記錄待辦已了結，未寫機器配對用的完成行，看板上的待辦持續殘留 | 中 | v0.6.0 |
| PC-GPD-072 | 跨 session 指派訊息送出成功即視為對方已開工，未確認回覆，對方從未讀到訊息也無人察覺 | 中 | v0.6.0 |
| PC-GPD-073 | 派發 prompt 加上票面沒有的範圍限制且與驗收衝突，代理人照 prompt 執行卻仍勾選驗收 | 中 | v0.6.0 |
| PC-GPD-074 | 主控在自己的 session 取得用戶授權再轉給執行線，執行線不認轉述的授權，用戶要再授權一次 | 低 | v0.6.0 |
| PC-GPD-075 | 規格與實作被同一支契約測試綁住時，拆成文件票與實作票，先合併的那張會讓閘門翻紅 | 中 | v0.6.0 |
| PC-GPD-076 | 把分類判準交給代理人全量套用前，沒有先用已知正例試跑，判準漏掉主要對象直到結果回來才發現 | 中 | v0.6.0 |
| PC-GPD-077 | 改 skill 內容時沒有同步升版號，發佈前才發現本地與發佈庫版號相同而內容不同 | 低 | v0.6.0 |
| PC-GPD-078 | 線回報時寫「沒有其他指示就直接做」後結束回合，主控判定不需回覆，線因沒有新訊息喚醒而一直閒置 | 中 | v0.6.0 |
| PC-GPD-079 | 派發骨架要求「先跑紅燈，未實跑者標為推論」，代理人把推論出口當作合規選項，直接先改產品碼 | 中 | v0.6.0 |
| PC-GPD-080 | 實機驗證沒有先證明環境送得出事件、觀測工具不漏行，就把「沒收到」讀成程式缺陷或「事件不存在」 | 高 | v0.6.0 |
| PC-GPD-081 | 用戶裁定只寫進規格就結票，沒有實作票承接，規格與程式的落差要到別的盤點才被發現 | 中 | v0.6.0 |
| PC-GPD-082 | 在 .claude/skills/ 新建專案專用的 skill，沒有同時宣告不隨框架同步推送，下一次 sync-push 會把它帶進 canonical | 中 | v0.6.0 |
| PC-GPD-083 | 方案比較假設了不存在的承載處，用戶裁定方案後才發現要再裁定一次放在哪裡 | 中 | v0.6.0 |
| PC-GPD-084 | 派發前盤點 where.files 漏列有窮舉 switch 的消費端，代理人動工前就被範圍擋下 | 低 | v0.6.0 |
| PC-GPD-085 | 框架功能的本體隨 sync 擴散，啟用設定卻寫在 sync 排除檔，consumer 拿到功能卻從未啟用 | 中 | v0.6.0 |
| PC-GPD-086 | 線的回報寫「接下來做 X」後就結束回合，主控把預告當成已開工，線停滯數小時無人察覺 | 中 | v0.6.0 |
| PC-LLM-001 | 以版本准入規則壓低修法深度：修法保留了造成缺陷的結構 | 中 | v3.0.2 |
| PC-LLM-002 | 修好恆放行的檢查，浮出被它掩蓋的規則衝突與倚賴它的例行流程 | 中 | v3.1.0 |
| PC-LLM-003 | 推薦寫法只以引發修正的那類用途驗證就全面替換，依賴舊語意的另一類用途隨之失效 | 中 | v3.1.0 |
| PC-LLM-004 | 補證據的寫入與受閘門管制的命令串在同一個 Bash 呼叫，閘門看到的是寫入前的狀態而擋下整條命令 | 低 | v3.1.0 |
| PC-LLM-005 | 等待迴圈以代理訊號判斷資源佔用，孤兒行程使條件恆真，迴圈與「真的有人佔用」不可區分 | 中 | v3.1.0 |
| PC-LLM-006 | compact 後的續接指示要求不再詢問用戶，蓋過了框架接續協議在找不到協調票時要求的用戶確認 | 中 | v3.2.0 |
| PC-LLM-007 | 長 session 中在票面與交接段落手寫時刻，數值取自 context 裡最後看到的時間或主觀推估，與實際時刻前後都會偏 | 低 | v3.3.1 |
| PC-LLM-008 | AUQ 派發類選項未先驗 blockedBy readiness（假選項） | 中 | v3.4.0 |
| PC-LLM-009 | 防護規則機械套用反噬（對有界列舉截斷致資訊遺失） | 中 | v3.4.0 |
| PC-LLM-010 | UI 功能測試綠但 runtime 不可達（按鈕落在孤兒 widget / callback 未被 production 接線） | 中 | v3.4.0 |
| PC-LLM-011 | 並行代理人建立重疊的後續 Ticket | 中 | v3.4.0 |
| PC-LLM-012 | 確認點從被呼叫端搬到呼叫端時，確認與預覽的先後被對調 | 中 | v3.4.0 |
| PC-LLM-052 | 守衛行為變更的回報只寫判定機制，沒有逐輸入列出放行與阻擋結果 | 高 | v3.5.0 |
| PC-LLM-053 | 以「連續 N 筆零違規」作為收緊條件時，同一批放寬新增的豁免通道讓計數膨脹 | 中 | v3.5.0 |
| PC-LLM-054 | 升級判準指定的資料來源不記錄計算所需欄位，前提永遠無法量測 | 中 | v3.5.0 |
| PC-LLM-055 | 交給用戶執行的長單行指令被終端機折行，複製後語法錯誤或靜默失敗 | 中 | v3.5.0 |
| PC-LLM-056 | 執行者另寫的步驟清單漏列驗收項，須在不可逆節點前完成者到 complete 才被擋 | 中 | v3.6.0 |
| PC-LLM-057 | 手寫固定格式行的錯處被解析器靜默吸收，只在下游以假狀態出現 | 中 | v3.6.0 |
| PC-SCLK-009 | 上游 ticket 完成使下游 Context Bundle 失效，派發前未重新校準 | 中 | v1.4.0 |
| PC-SCLK-010 | 代理人以非預期手段達成被拒的動作，結束回報未揭露該手段 | 高 | v1.4.0 |
| PC-V1-015 | 角色指定雙載體矛盾：CLAUDE.md 與 agent 定義檔職責記載相反 | 高 | 未記載 |
| PC-V1-016 | 代理人敘述聲稱已執行副作用型 CLI，實際未執行（spawn request 空章節） | 中 | 未記載 |
| PC-GTR-002 | 審查只讀被點名檔的 diff 就判定「未揭露」，揭露寫在同一變更的另一個檔案 | 中 | v0.0.1 |

---

## 查詢方法

**按分類查詢**:
```bash
ls .claude/error-patterns/test/
```

**全文搜尋**:
```bash
grep -r "關鍵字" .claude/error-patterns/
```

**按標籤查詢**:
```bash
grep -l "#測試" .claude/error-patterns/**/*.md
```

---

## 重要規範

1. **禁止使用 emoji**: 所有 error-patterns 文件禁止使用 emoji
2. **使用繁體中文**: 遵循專案語言規範
3. **完整填寫**: 不可省略任何必要章節
4. **及時更新**: 發現新模式應立即記錄

---

*建立日期: 2026-01-14*
*維護者: rosemary-project-manager*
