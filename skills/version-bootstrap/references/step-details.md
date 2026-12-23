# 各步驟的操作細節

> **什麼時候讀本檔**：正在執行某一步，需要該步的命令、填寫項目、下游消費者或依賴編排時，只讀該步那一節。要判斷某一步能不能跳過，讀 `step-rationale.md`。
>
> 同目錄另有 `step-rationale.md`（各步驟為什麼存在）、`version-shift-sop.md`（移版硬耦合盤點 SOP）、`reactive-work.md`（不納入 bootstrap 的反應式工作）、`adjacent-assets-boundary.md`（與相鄰資產的交界）、`set-level-checks.md`（規格與票的集合層核對）。
>
> 溯源：各節自 `SKILL.md`〈各步驟細節〉的同名 Step 逐字外移（1.10.1）。

各節只收外移的段落；動作摘要、判定表與 Checkpoint 在 `SKILL.md` 的同名 Step。沒有列在本檔的 Step，內容全在 `SKILL.md`。

## Step 1：列出提案清單

依賴檢查腳本的輸入欄位：

腳本讀 `docs/proposals-tracking.yaml` 各提案的 `depends_on` 欄位（選填，list of str，元素為本提案依賴的前置提案 id）比對 `target_version` 排序。欄位格式權威來源（含專案未採用 doc skill 時的腳本行為）與此檢查為何在 Step 1 就位的動機案例，見 `references/step-rationale.md`〈Step 1：跨提案依賴檢查腳本〉。

## Step 2.5：Domain 規劃

**動作**：用 doc skill 的 domain-map-template 為每個 domain 產出 domain map（多 domain 專案放 domain 子目錄，單 domain 專案放 `docs/` 根層）：

```bash
# 多 domain 專案：放對應 domain 子目錄
cp .claude/skills/doc/templates/domain-map-template.md docs/spec/{domain}/domain-map.md
# 單 domain 專案：放 docs/ 根層
cp .claude/skills/doc/templates/domain-map-template.md docs/domain-map.md
```

**PM 工作**：依模板從 spec FR 反推 bundle 邊界（切分判準見 `.claude/methodologies/domain-bundle-mapping-methodology.md`）——界定 aggregate / kernel / read-model 分類、依賴方向 DAG（**用實際 import 鏈驗證，不憑心智模型宣告**——如 `grep -rn "import.*<lower_layer>" lib/<domain_dir>/` 或 codegraph callers，確認 import 集合不含被禁層）、每 bundle 的目標路徑與測試層、FR→bundle 全覆蓋表。

**產出或更新語意**：saas 起手的版本，saas Stage 1/2 的 DDD 切分已餵入 domain map 的產出端，本步驟將其精修為層/依賴/測試 map；非 saas 起手（提案 / handoff 起手）則從模板新建。

**被誰消費**：Step 5 測試設計依 domain map 逐 bundle 決定測試層（domain unit / data repository / presentation widget）；Step 6 建票依 domain / data / presentation 分層切分。

重驗 doc validate 的命令與通過判準：

```bash
doc validate SPEC-{NNN}   # 本版每份 spec 各跑一次
doc validate UC-{NN}      # 本版已存在的 UC 各跑一次
```

通過判準：結束碼為 0；非 data-contract 的 spec 與 UC 另須在輸出列有「通過: domain 引用宣告」（不是「略過」或「未驗證」）。data-contract spec 的通過輸出只印章節 schema 結果，以結束碼為準。結束碼 3 代表全部適用檢查仍被略過，通常是 domain map 未被語料讀到，修正後重跑；結束碼 1 依輸出列出的檔案與欄位修正 spec 或 domain map。

## Step 2.6：資料契約產出

任一旗標為要時，cp 模板產出：

```bash
# 沿用 SPEC-NNN 編號體系，subdomain 固定為 data-contract
cp .claude/skills/doc/templates/data-contract-template.md docs/spec/{domain}/{name}-data-contract.md
```

**消費來源**：spec FR 列表（欄位語意/值域）+ domain map data 層（§3 Bundle 界定表 Infrastructure/data 列的「資料契約文件引用連結」欄）。

**PM 工作**：依模板填寫 A 區（邏輯契約，DB-agnostic）與 B 區（實作綁定，DB-specific），完成後執行 `doc query <SPEC-ID>` 做 doc CLI 驗證——確認 frontmatter 有效、文件可被查詢發現。

**被誰消費（feed Step 5）**：每條契約條目（不變式/欄位語意/邊界行為）登錄至 `docs/traceability.yaml` 第三軸 `data_contract_tests`；Step 5 派發 sage 時一併帶入此軸，供測試設計逐條盤點覆蓋缺口，避免資料層規則只靠「剛好被某測試涵蓋」被動覆蓋。

## Step 3：教學比對

CLAUDE.md 沒有「教學模組對應表」章節時，維度 4 照下列處理；blog 查詢與查不到清單的送件不受影響，仍照 `SKILL.md` Step 3 執行：

- 無此表（專案未採用教學對應慣例，或本版無 blog 教學內容）→ `/spec validate` 依其既有降級條款（`spec` skill〈維度 4 教學一致性掃描說明〉）自動跳過維度 4，輸出「維度 4 skipped：無教學模組對應表」，不計入失敗；本步驟以該輸出作為 Checkpoint 通過依據，不需額外處理

## Step 4.5：地基波

下段的「順序表」指 `SKILL.md` Step 4.5 的地基塊順序表，「四塊」是 i18n、design-system、UX 審查、元件庫。

**PM 工作**：為四塊各建實作票，另為元件契約銜接步驟建 DOC 票——唯 i18n 與 design-system 可並行，其餘依順序表預設相依（UX 審查因此以兩者為 `blockedBy`）；元件契約依賴 UX 審查，經此鏈已含 i18n／design-system（見 `references/step-rationale.md`〈元件契約遞移依賴〉）；元件庫依賴前三塊與元件契約為 `blockedBy`。順序與依賴依方法論〈地基波 build 順序〉，本 skill 不重複判準只做 orchestration。

方法論指 `.claude/methodologies/component-library-bidirectional-constraint-methodology.md`。

## Step 6：匯總建票

**建票來源**：
- spec FR 列表 → IMP ticket
- Phase 2 紅燈規格 → 確認 ticket 粒度（每張 ticket 的紅燈數）
- UC 場景 → 整合測試 ticket
- domain map bundle 分層 → 按 domain / data / presentation 切分實作票，並依 domain map §5「對實作票切分指引」對齊各票的層歸屬與依賴方向底線
