# 測試斷言設計規則（完整論證與實證）

> **定位**：本檔為 `.claude/rules/core/test-assertion-design-rules.md`（速查 stub）的完整論證與案例考古版本，按需讀取。stub 提供四規則速查與檢查清單，本檔提供各規則 Why/Consequence 全文、計時斷言修復與盤點的實證數字、`tests/perf/` 檔頭範本、適用範圍表、兩個延伸路由章全文與 quality-baseline 交叉引用。
>
> **概念框架路由**：跨專案通用概念框架（9 類型斷言問題、斷言品質三問、判斷決策表）位於 `.claude/skills/test-assertion-design/SKILL.md`。本檔為**本專案（Chrome Extension / JS / Jest）專屬規則**，規範具體精度數字（`numDigits <= 2`）、測試目錄規定（`tests/perf/`）與實證案例引用。兩者分層互補：skill 提供判斷概念，本檔提供專案落地約束。

本文件定義所有 JavaScript 測試（Jest / Puppeteer）中斷言設計的品質底線，防止計時依賴與高精度浮點斷言在 CI 或全套件負載下造成 flaky。

> **設計前提**：效能差是設計問題，不是功能問題。測試的職責是驗證功能正確性，不是量測執行速度。
> **與 quality-baseline 的邊界**：`quality-baseline.md` 規則 1 要求「測試通過率 100%」。本規則是實現規則 1 的前置條件——若斷言設計依賴環境計時，100% 通過率在 CI 負載下無法保證。兩者互補：規則 1 是通過率目標，本規則是斷言設計約束。
> **觸發案例**：event-system 與 UC07 計時硬門檻修復、全專案計時斷言盤點。

---

## 規則 1：npm test 主套件禁止絕對計時門檻當 pass-fail 斷言

> 本規則處理**絕對計時門檻**（`toBeLessThan(N)`，直接比較單次計時值）。**相對計時比較**（`timeA < timeB * N`，比較兩次執行差距）屬快取驗證反模式，見規則 4。

**禁止在 `tests/unit/` 和 `tests/integration/`（即 `npm test` 掃描範圍）使用 `toBeLessThan(Nms)` 等計時硬門檻作為 pass-fail 驗收條件。**

**Why**：Jest 在 jsdom 環境下大量使用 mock，計時值受全套件機器負載、GC 觸發、JIT 暖機影響，是非確定性數值。在開發機單獨執行時通過，在 CI 或完整 `npm test`（195 suites 並行）下容易超過門檻失敗。計時斷言修復案例實證：`avgSuggestionTime < 2ms` 單獨執行連續 23/23 通過，完整 `npm test` 下實測 2.48ms 失敗。

**Consequence**：計時斷言在完整套件下 intermittent flaky，違反 `quality-baseline.md` 規則 1（測試通過率 100%）。每次失敗需人工判斷是真實回歸還是環境噪音，增加診斷成本；積累多個計時斷言後 npm test 變成不可信指標。

**Action**：

| 既有計時斷言類型 | 對應處理 |
|----------------|---------|
| `expect(time).toBeLessThan(N)` 純計時 | 移除計時斷言，保留功能正確性驗證 |
| 含計時且無其他功能驗證的 test case | 整個 test case 移至 `tests/perf/`（見規則 2） |
| 計時門檻混在功能測試檔 | 只移除計時行，該檔其他功能斷言保留原位 |

**允許的例外**：
- **mock 固定回傳的計時值**：斷言對象是 mock 回傳的固定數字（例如 `expect(mockDuration).toBeLessThan(1000)`），而非由 `performance.now()` / `Date.now()` 差值計算的真實計時——mock 控制值不受環境影響。可保留，但應加註解標明非效能 SLA（例如 `// mock 固定回傳值，非真實計時量測`）
- `tests/perf/` 目錄下的計時斷言（經 `npm run test:perf` 獨立執行，已明確定位為大幅退化防護）

**識別非豁免情境**：看到 `Date.now()` 差值、`performance.now()` 差值、`getTimestamp()` 差值作為斷言對象，即為真實計時，不適用 mock 豁免。

---

## 規則 2：效能測試放 tests/perf/，透過 npm run test:perf 獨立執行

**計時斷言必須集中在 `tests/perf/` 目錄，透過 `npm run test:perf` 獨立執行，禁止殘留於 npm test 主套件。**

**Why**：效能量測需要隔離環境（低負載、預熱後）才有意義。Jest jsdom 非有效效能量測環境，與功能測試混跑時 JIT 暖機狀態、記憶體壓力都不一致，量測結果無可重現性基準。該修復採方案 A 物理拆檔，將兩個純效能 describe 移至 `tests/perf/` 後，`npm test` 達穩定 100%，`npm run test:perf` 提供獨立可控的效能基準。

**Consequence**：效能測試殘留 `tests/integration/` 或 `tests/unit/` 會導致：（a）環境依賴使 npm test 不穩定；（b）效能基準資料在全套件負載下失真，無法作為有效回歸偵測依據。

**Action**：

| 測試類型 | 放置位置 | 執行方式 |
|---------|---------|---------|
| 功能正確性（輸出值、狀態、結構） | `tests/unit/` 或 `tests/integration/` | `npm test` |
| 穩定性（零崩潰、零記憶體洩漏） | `tests/integration/` | `npm test` |
| 計時門檻（大幅退化防護） | `tests/perf/` | `npm run test:perf` |
| 效能基準報告（benchmark output） | `tests/perf/` | `npm run test:perf` |

`npm test` 解析為 `jest tests/unit tests/integration`，路徑正則不覆蓋 `tests/perf/`，自動排除，無需額外 exclusion 配置。

**tests/perf/ 檔頭標準**：每個效能測試檔開頭應有以下標注（修復案例的實作範本）：

```javascript
/**
 * 效能測試：[模組名稱]
 *
 * 注意：此測試在 Jest jsdom 環境下執行，使用 mock 模擬，非有效效能量測環境。
 * 計時斷言定位為「大幅退化防護」而非效能 SLA，門檻寬鬆（如 <10000ms）。
 * 執行方式：npm run test:perf（獨立於 npm test 主套件）
 */
```

---

## 規則 3：toBeCloseTo 精度不超過 2 位（除非驗證確定性整數計算）

**`toBeCloseTo(value, numDigits)` 的 `numDigits` 參數不得超過 2，例外情況需附加說明。**

**Why**：`toBeCloseTo(v, 5)` 表示精度到小數點後 5 位（±0.000005）。浮點平均值、信賴度計算等結果在 IEEE 754 下因 JIT 編譯路徑、運算順序不同，5 位精度可能因環境差異產生不同的末位數字。計時斷言修復案例實證：`expect(avgProgress).toBeCloseTo(scenario.averageProgress, 5)` 在完整 `npm test` 首次執行失敗（intermittent），單獨執行 13/13 通過，確認為高精度 × 跨 suite 負載的共振問題。

**Consequence**：高精度浮點斷言 intermittent flaky，在 CI 中零星失敗，難以與真實回歸區分。全專案盤點發現三處 `numDigits=5` 斷言分布於兩個檔案，屬系統性問題而非個案。

**Action**：

| 場景 | 建議精度 | 理由 |
|------|---------|------|
| 浮點平均值 | 1-2 位 | 四捨五入到小數點後 2 位的差異已足以偵測業務邏輯回歸 |
| 信賴度、比率計算（0 到 1 之間） | 1-2 位 | 同上 |
| 確定性整數計算轉浮點（如 `5/5 = 1.0`） | 允許更高 | 結果確定性高，需附加說明 `// 確定性整數計算，精度 N 位合理` |
| 物理量測值 | 1-2 位 | 感測器精度通常不超過 2 位有效數字 |

**例外豁免**：驗證確定性整數計算（如除法結果整除、固定比率）可使用高精度，但必須在同行附加說明：

```javascript
// 正確：確定性整數計算，精度 5 位合理
expect(result).toBeCloseTo(1.0, 5); // 5/5 = 1.0，非浮點累積誤差

// 錯誤：浮點平均值高精度（intermittent flaky）
expect(avgProgress).toBeCloseTo(scenario.averageProgress, 5);
```

---

## 規則 4：快取加速驗證用命中率而非計時比較

**驗證快取加速效果時，禁止用 `secondRunTime < firstRunTime * N` 的計時比較斷言；改用快取命中率 `getCacheHitRate()` 或等效的快取狀態查詢。**

**Why**：`secondRunTime < firstRunTime * 0.8`（「第二次快 20%」）是相對計時比較，同樣受 GC、JIT 暖機影響。在 mock 環境下兩次呼叫的時間差可能在雜訊範圍內（sub-millisecond），使相對比較失去意義。全專案盤點發現 `readmoo-data-validator.test.js:641` 使用此模式，屬設計不良需重新設計。

**Consequence**：相對計時比較無法區分「快取確實有效」與「第二次 JIT 已暖機」，測試既不能正確驗證快取功能，又因環境依賴有 flaky 風險。此斷言同時具備「功能驗證失效」和「環境依賴 flaky」兩個問題，是最不值得保留的計時斷言類型。

**Action**：

```javascript
// 錯誤：計時比較，受 GC/JIT 影響 flaky，且在 mock 環境下無效能量測意義
expect(secondRunTime).toBeLessThan(firstRunTime * 0.8);

// 正確選項 A：驗證快取命中率大於 0（有使用快取）
expect(cache.getHitRate()).toBeGreaterThan(0);

// 正確選項 B：驗證快取已有項目（快取確實被填充）
expect(cache.size).toBeGreaterThan(0);

// 正確選項 C：驗證第二次呼叫返回相同物件參考（toBe，非 toEqual）
const firstResult = service.getMapping();
const secondResult = service.getMapping();
expect(secondResult).toBe(firstResult); // Object.freeze 單例，快取不重建
```

選項 C（`toBe` 參考比較）是最強的快取驗證：若快取失效重建物件，`toBe` 必然失敗，與計時完全無關。性能驗證案例中採用此原則。

---

## 適用範圍

| 規則 | 適用 | 不適用 |
|------|------|--------|
| 規則 1（禁止計時硬門檻） | `tests/unit/`、`tests/integration/` | `tests/perf/`（已隔離，允許計時斷言） |
| 規則 2（效能測試放 perf） | 所有計時為主要驗收的 describe | 功能測試、穩定性測試（零崩潰類） |
| 規則 3（toBeCloseTo 精度 ≤2） | 所有 Jest 測試檔 | 確定性整數計算（需附加說明豁免） |
| 規則 4（快取命中率取代計時比較） | 所有驗證快取效能的 test case | 非快取相關的計時測試 |

---

## 延伸路由：測試綠燈不等於 Runtime 正確

本規則處理「斷言設計品質」（計時 / 精度 / 快取驗證方式），但測試綠燈本身不保證 runtime 行為正確。修復「訊息系統 / 日誌系統 / 跨模組整合」類 bug 時，unit test pass 是必要條件不是充分條件，acceptance 必須含 runtime 層級驗證（chrome-devtools-mcp 實機 / integration 斷言訊息文字）。

**Why**：mock 取代真實依賴 + 斷言只檢查結構 + 動態語言靜默忽略多餘參數 → 三層共振可讓修復鏈中每步綠燈但端到端 runtime 失效。

**Consequence**：false positive 修復被視為「修復已生效」，後續 ticket 基於此假設推進，將表層補救移除後暴露根本未生效的修復；連鎖回溯成本高。

**Action**：修復類 + 訊息 / 日誌 / 跨模組整合三標籤聯集的 IMP ticket，acceptance 必含至少 1 項 runtime 驗證項。詳見 `.claude/error-patterns/process-compliance/PC-165-false-positive-fix-chain.md`（含事件鏈、三層共振機制、三層防護設計）。

---

## 延伸路由：src 字串輸出變更 acceptance 設計

本規則處理「斷言品質」（計時 / 精度 / 快取），但斷言期待值與 src 字串的同步問題是 acceptance 設計責任，見 `ticket-body-schema.md`「src 字串輸出變更額外 acceptance」章節。

**Why**：`src/` 字串字面（log 前綴、錯誤訊息、UI 文案）修改後，`tests/` 斷言期待值（`toHaveBeenCalledWith` / `toContain`）若未同步更新，兩者靜默不一致。`npm run build:dev` 只驗編譯，不驗斷言期待值，build 綠燈不能代表 test 綠燈。

**Consequence**：修改 src 字面只驗 build 的 IMP 一旦 complete，後續 `npm test` 執行時爆發跨 ticket 隱性回歸，回溯根因和補修成本均遠高於同步驗證（一次實測：12 檔 48+ 處斷言補修）。

**Action**：IMP ticket 修改 `src/` 字串字面時，acceptance 必須包含「complete 時驗收：`npm test` exit 0」，不可只驗 `npm run build:dev`。

**參考**：`.claude/pm-rules/ticket-body-schema.md`「IMP > src 字串輸出變更額外 acceptance」章節

---

## 規則 E2 的必測輸入

規則 E2 要求守衛的測試含一個已知該紅的輸入。下列兩類守衛，只有「一個該紅輸入」不夠，另須補對應的輸入；一個守衛同屬兩類時兩類都要。

### 甲、阻擋閘門的「讀不到」與「查詢失敗」

**適用**：阻擋閘門，以及由「只報告」改成「阻擋」的檢查。

**原則**：測試須含兩個該紅的輸入，各斷言閘門阻擋。

| 輸入 | 構造方式 |
|------|---------|
| 資料讀不到 | 整體掃描成功、某一項讀取失敗（權限不足、編碼錯誤） |
| 查詢失敗 | 閘門判定所依賴的查詢失敗（子程序回傳碼非 0） |

兩個輸入都從閘門入口跑到被沿用的函式，不在閘門層 mock 掉掃描或查詢結果。

**Why**：報告用的函式遇到單項失敗時繼續執行，把失敗放進回傳值而不拋例外。閘門只接例外、只讀命中欄位時，這一項就被當成通過。

**Consequence**：閘門宣稱失敗即阻擋，實際對沒檢查到的項目放行；「有命中」「整體失敗」「無命中」三種測試全綠，看不出缺口。

**Action**：改造時先讀被沿用的函式，逐一列出它的非例外失敗出口，每一個寫明阻擋、放行（附理由）或明示，再寫閘門判定與測試。

| 出口類型 | 要找的東西 |
|---------|-----------|
| 回傳結構的旁路欄位 | `unreadable`、`skipped`、`errors`、`warnings` 這類收納「沒處理成功」的欄位 |
| except 落點 | `continue`、加入某清單、回傳預設值、歸入某個正常分類 |
| 子程序非 0 回傳碼 | 回傳空集合、`False`、「未知」的處理分支 |

案例與閘門端的收斂寫法見 `.claude/error-patterns/implementation/IMP-LLM-018.md`。

### 乙、樣式比對守衛的變體輸入

**適用**：以正規表達式、字串比對或清單比對下判定的守衛。

**原則**：測試須含下列四類變體，每一筆寫明期望結果（擋或放行）並斷言；清單型判準的每一項至少有一筆輸入。

| 變體 | 輸入寫法 |
|------|---------|
| 中文緊鄰 | 目標字串前後直接接中文字，沒有空格 |
| 前後綴 | 目標字串或豁免名稱前後加上其他字元（`<豁免名>-x`） |
| 大小寫 | 目標字串改用不同的大小寫 |
| 分隔符 | 目標字串內的分隔符換寫法（`-`、`_`、`.`、空格） |

**Why**：測試作者寫出的樣例常沿用實作者心中的同一種寫法（英文排版、前後有空格、固定大小寫），真實輸入的寫法不只一種。

**Consequence**：守衛放行應擋的字串而測試全綠，放行與「輸入本來就乾淨」在輸出上同形。

**Action**：依表逐類各寫至少一筆輸入；清單型判準以參數化測試走訪清單全部項目，不只抽測一項。`\b` 詞界在中文緊鄰時失效的實例與寫法見 `.claude/error-patterns/implementation/IMP-LLM-022.md`。

---

## 延伸路由：測試晚於實作時，以突變確認補鑑別力的證據

**原則**：測試寫在實作之後、沒有先看到 RED 時，鑑別力（E 系列）要用一次突變確認來取得觀察證據：暫時拿掉測試要驗的那一個行為，確認該測試轉紅，再還原。不能只靠「期望字串只有實作才產生得出來」這類推論。

**Why**：E1／E2 的鑑別力是「目標功能失效時會翻紅」。先寫測試時，第一次 RED 就是這個觀察；晚寫的測試少了這一步，「它會翻紅」就只剩推論。推論和觀察在記錄上同形，讀者分不出差別。

**Consequence**：只憑推論宣稱有鑑別力的測試，可能其實沒有：fixture 沒走到目標路徑，或斷言比對到別處也會產生的字串。它照樣全綠，日後目標功能退化也不會有人發現。

**Action**：

| 步驟 | 做法 |
|------|------|
| 1. 一個突變只打一個行為 | 正向案與反向案各用一個突變：正向案關掉該功能，反向案拿掉守衛或過濾條件。一個突變同時打兩案時，看不出是哪一案在發揮作用 |
| 2. 確認只有目標案轉紅 | 預期之外的案也轉紅，代表突變打得太寬，或測試之間互相依賴 |
| 3. 還原並驗證乾淨 | 以 `git restore <檔>` 還原，`git status --porcelain` 無輸出，全套重跑轉綠。突變只在本機做，不提交 |
| 4. 寫進票面 | Test Results 列出每個突變的位置、對應的案與結果 |

反向案斷言的是「不應出現的東西沒出現」，關掉正向功能時它不會轉紅；這不代表它沒有鑑別力。要另做一個突變去拿掉它守護的條件。

**對照環境要求**：以舊版程式碼做正向對照（E2，或上表的突變確認）時，被測程式碼與測試檔必須同屬一棵目錄樹，並以被測模組的 `__file__` 確認實際 import 的是舊版。在舊版目錄下以絕對路徑跑另一棵樹的測試檔不算對照：pytest 依測試檔位置決定 rootdir 與 `pythonpath`，import 的仍是新版，對照會誤報全綠。正確做法是複製套件後只換回被測檔，或把測試檔放進舊版的 worktree 內執行。症狀、根因與 `__file__` 驗證步驟見 `.claude/error-patterns/test/TEST-LLM-004.md`。

**換回舊版與還原的步驟**：在同一棵工作樹內把被測檔換回舊版做對照前，新改動必須先提交；還原時以提交點的 hash 為來源，不寫 `HEAD` 符號。

**Why**：常見寫法是以 `git checkout main -- <檔>` 換回舊版，再以 `git checkout HEAD -- <檔>` 還原。修改尚未提交時，`HEAD` 與 `main` 指向同一個 commit，「還原」取回的仍是舊版。

**Consequence**：新改動被舊版覆蓋，指令以 0 結束、沒有任何警告。之後的全套測試跑的是舊版，結果是綠燈，讀者會以為新改動已通過驗證。

**Action**：

| 步驟 | 做法 |
|------|------|
| 1. 先提交 | 把新改動提交（或以 `git stash` 暫存），記下 commit hash：`NEW=$(git rev-parse HEAD)` |
| 2. 換回舊版 | `git checkout <舊版 commit> -- <檔>`，跑對照，確認目標案轉紅 |
| 3. 以提交點還原 | `git checkout "$NEW" -- <檔>`（用 stash 時改 `git stash pop`）；不寫 `git checkout HEAD -- <檔>` |
| 4. 確認改動仍在 | `git diff "$NEW" -- <檔>` 無輸出，且 `git status --porcelain` 不含對照期間的殘留；再重跑全套轉綠 |

不想動到工作樹時，改用上段的做法：把測試檔放進舊版的 worktree 內執行，新改動所在的工作樹全程不換檔。

---

## 與 quality-baseline 的交叉引用

| quality-baseline 規則 | 本規則的對應關係 |
|----------------------|----------------|
| 規則 1（測試通過率 100%） | 本規則是達成規則 1 的設計前提；計時斷言 flaky 是規則 1 最常見的違反路徑之一 |
| 規則 3（設計問題立即修正） | 發現計時斷言違規時，不可延後處理（盤點已完整、修復另票跟進） |
| 規則 5（所有發現必須追蹤） | 盤點中發現的每個違規斷言必須有對應 ticket（盤點票 → 修復票） |

---

## 相關文件

- `.claude/rules/core/test-assertion-design-rules.md` — 速查 stub（四規則速查 + 檢查清單 + 路由）
- `.claude/skills/test-assertion-design/SKILL.md` — 跨專案通用概念框架（9 類型斷言問題、斷言品質三問）
- `.claude/rules/core/quality-baseline.md` — 規則 1（測試通過率 100%）、規則 3（設計問題立即修正）
- `.claude/error-patterns/process-compliance/PC-165-false-positive-fix-chain.md` — 測試綠燈不等於 runtime 正確（修復鏈 acceptance 含 runtime 驗證）
- `.claude/error-patterns/test/TEST-LLM-004.md` — 在舊版目錄跑另一棵樹的測試檔做正向對照，rootdir 取自測試檔位置，對照誤報全綠
- `.claude/pm-rules/ticket-body-schema.md` — IMP 「src 字串輸出變更額外 acceptance」章節（src 字面修改必含 npm test）
- 計時斷言修復案例（event-system + UC07，見來源專案 v0.19.0 工作日誌）
- 全專案計時斷言盤點分析（7 檔 21 個斷言的分類判斷，見來源專案 v0.19.0 工作日誌）
- `tests/perf/` — 效能測試目錄（`npm run test:perf`）

---

**Last Updated**: 2026-12-25
**Version**: 1.4.0 — 新增〈規則 E2 的必測輸入〉：阻擋閘門須含「資料讀不到」與「查詢失敗」兩個該紅輸入並盤點非例外失敗出口；樣式比對守衛須含中文緊鄰、前後綴、大小寫、分隔符四類變體，清單型判準每項至少一筆。
**Version**: 1.3.0 — 〈延伸路由：測試晚於實作時，以突變確認補鑑別力的證據〉補「換回舊版與還原的步驟」：換回舊版前須先提交或 stash，還原以提交點 hash 為來源而非 `HEAD` 符號（未提交時 `HEAD` 等於 `main`，還原後新改動無訊號遺失），還原後以 `git diff` 確認改動仍在。
**Version**: 1.2.0 — 〈延伸路由：測試晚於實作時，以突變確認補鑑別力的證據〉補「對照環境要求」一段：正向對照須讓被測程式碼與測試檔同屬一棵目錄樹，並以 `__file__` 確認 import 來源；路由至 TEST-LLM-004。相關文件同步增列。
**Version**: 1.1.0 — 新增〈延伸路由：測試晚於實作時，以突變確認補鑑別力的證據〉：晚寫的測試沒有 RED 觀察，鑑別力以「一個突變打一個行為、確認只有目標案轉紅、還原驗證乾淨、寫進票面」四步取得；反向案需另做突變。
**Version**: 1.0.0 — 從 `.claude/rules/core/test-assertion-design-rules.md` v1.3.0 主文外移（auto-load token 收斂試水溫首檔），substance 零刪失。歷史版本演進見原 stub 檔 footer 與 git log。
