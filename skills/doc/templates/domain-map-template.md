---
id: DOMAIN-MAP-{domain}
domain: "{domain 名稱}"          # 須等於 id 後綴（id 為 DOMAIN-MAP-foo 則 domain 為 foo），doc validate 檢查
source_specs: [SPEC-NNN]         # §7 表列出的 spec 集合（每個 ### SPEC-NNN 子標題一份），與 §7 子標題一致；填寫時 SPEC-NNN 換成實際編號，如 [SPEC-001]
related_usecases: []             # 相關 UC，如 [UC-01]
depends_on_bundles: []           # 選填：本 bundle 依賴的其他 domain-map id，如 [DOMAIN-MAP-{domain}]；彙整見系統層範本
created: "YYYY-MM-DD"
updated: "YYYY-MM-DD"
---

<!--
Domain Map 範本 — 複製到對應 domain 目錄並重新命名。frontmatter 必須在檔首，註解置於其後。
  多 domain 專案：docs/spec/{domain}/domain-map.md（與該 domain 的 spec 同層）
  單 domain 專案：docs/domain-map.md（根層退化形式）

用途：界定 DDD domain bundle 邊界（水平視角），作為切層、派發、測試策略的權威依據。
正交於 UC（使用者行為，垂直視角）與 spec 目錄分組（feature grouping）。

跨 domain 的決策（bundle 間依賴方向、共用通道、跨 domain 邊界、容錯、待決）不寫在本檔，
寫在系統層文件（`system-layer-template.md` -> `docs/system-layer.md`）；本檔 frontmatter 的
`depends_on_bundles` 是兩者的連結點。

填寫來源：spec FR 列表 + 現有/規劃程式碼結構。domain 派生自 FR（系統計算什麼），
與 UC 場景（誰怎麼用）正交。切分判準見 .claude/methodologies/domain-bundle-mapping-methodology.md。
-->

# Domain Map — {domain 名稱}

> 產出來源：{規劃波 ticket ID}。本文件界定 DDD domain bundle 邊界，作為切層、派發與測試策略的權威依據。
> 與 traceability.yaml（UC↔測試）、{對應 spec}（FR 清單）交叉引用。

## 1. 目的與 UC / DDD 正交關係

本文件補上 domain 的**水平視角**：按業務知識把 domain 切成 bundle。UC 是**垂直視角**（一條使用者劇本貫穿 UI → 邏輯 → 持久化），一個 UC 橫切多個 bundle。

**核心準則**：domain 層保持純——無 I/O、無 UI 形狀、對顯示偏好（如語系、格式化、單位換算）與框架一無所知。違反則 domain 被 I/O 與顯示偏好污染，測試被迫拖真實依賴、無法純函式驗證。

## 2. 分層與依賴方向

<!-- 畫出本 domain 的分層 DAG。依賴方向必須單向，不成環。 -->

<!-- 依專案形態選擇適用的 DAG 圖：單 aggregate（read-heavy）或多 aggregate（command-side） -->

**單 aggregate 形態**（衍生計算為主）：
```
presentation (UI 層 + 狀態管理)
        │ 依賴（單向）
        ▼
domain read-model（衍生計算，按概念分）
        │ 依賴（單向）
        ▼
domain kernel（共享估值/核心計算，若有）
        │ 依賴（單向）
        ▼
domain aggregate + VO（聚合根 + 值物件）
        ▲ 單向
        │ 依賴
data（repository + 持久化 + 外部服務）
```

**多 aggregate 形態**（含 command-side 協調）：
```
presentation (UI 層 + 狀態管理)
        │
read-model（可跨 aggregate 聚合資料）
        │
kernel（若有共享計算）    domain service / policy / saga
        │                        │
   +---------+           +------+------+
   │         │           │             │
aggregate A  aggregate B（by-id 參照，非直接依賴）
   ▲              ▲
   │              │
 data A         data B（各自 repository）
```

**依賴方向底線（不可違反）**：

<!-- 每條底線寫「規則 + 違反後果」。底線必須用實際 import 鏈驗證，不可憑心智模型宣告（依賴宣告易與現況漂移）。 -->

- domain 不得 import data / presentation / UI 框架 / 外部服務。違反則喪失純函式可測性。
- read-model bundle 依賴 kernel 與 aggregate，**彼此不互相依賴**（允許共同依賴 kernel，不允許 read-model→read-model 成環——DAG，非禁止共享）。違反則單一概念改動沿耦合鏈擴散。
- aggregate 間禁直接 import / 嵌入；僅允許 by-id 參照（VO 持有 ID）。違反則破壞交易一致性邊界。
- domain service 透過 DI 依賴 repository 介面，不持有狀態。policy / event handler 透過 event bus 間接依賴。saga 自身持久化，透過 repository 協調。
- {其他分層依賴底線}

## 2.5. 通道與協調圖

<!-- 節號為 2.5（小數點插入），不佔用既有 §3-§7 編號，理由見範本版本記錄。
本節與 §2 依賴圖正交：兩個 domain 在此節相鄰，不代表彼此有資料依賴。
判準（通道/仲裁器落層、到達類別三分、級別鍵、協調圖與依賴圖正交）已在
`.claude/methodologies/event-flow-load-arbitration-methodology.md` 定案，
本節只留填寫欄位與提示，不重述判準本身。 -->

> 判準見《事件流負載仲裁方法論》〈通道與仲裁器〉〈到達類別〉〈級別〉。多個 domain 若競爭同一稀缺通道（連線池、單一 isolate 事件迴圈、畫面提示載體等），即使彼此在 §2 依賴圖無資料依賴，仍需被本節捕捉。

### 2.5.1 通道清單

<!-- 找出本 domain 涉及的每一個「一次只能服務有限請求」的資源。真持有者與仲裁器落層判準見〈通道與仲裁器〉；仲裁器落層禁填任何 domain 名稱。 -->

| 通道 | 真持有者 | 持有層 | 仲裁器落層 | 是否分片 | 分片依據 | 靜態配額代價 | 涉及 domain |
|---|---|---|---|:---:|---|---|---|
| {通道名稱} | {真持有者，如資料庫實例；多個池連向同一資料庫時真持有者是資料庫} | {該通道所屬的層} | {落層，禁填 domain 名稱} | {是／否} | {若分片，依什麼分} | {若分片，哪一份閒置時配額不流回誰} | {對此通道發出請求的 domain 清單} |

<!-- 前七欄與 event-flow-arbitration-design skill 的通道清單表逐欄對應，可直接搬入；末欄「涉及 domain」是本範本特有，來源是 2.5.2 協調圖。 -->

### 2.5.2 協調圖

<!-- 畫出哪些 domain 對同一通道發出請求。本圖與 §2 依賴圖正交，判準見〈通道與仲裁器〉「協調圖與依賴圖正交」一列。 -->

```
{通道 X}
   ├── {Domain A}
   └── {Domain B}

{通道 Y}
   ├── {Domain B}
   └── {Domain C}
```

### 2.5.3 到達類別與級別實例

<!-- 逐通道列出實際到達的事件／請求，標到達類別與級別。判準見〈到達類別〉〈級別〉；引用來源為 event catalog（EVT-xxx）或 UC 場景，本節不重新推導判準本身。 -->
<!-- 引用 FR 時在同一列寫 `SPEC-NNN FR-NN`（多個 FR 寫 `SPEC-NNN FR-01、FR-02`）。事件流標定檢核只讀本表的表格列：表後散文與上層標題的 SPEC id 不算標定；本 map 服務多個 spec（source_specs 多值，或檔內已有任一 SPEC 歸屬）時，列內沒有 SPEC id 的 FR 列為「未驗證」。 -->

| 通道 | 事件/請求 | 到達類別 | 級別 | 引用來源 |
|---|---|---|---|---|
| {通道名稱} | {事件/請求名稱} | {等待型/自發型/推送型} | {不可棄/須留痕/可棄} | {EVT-xxx、UC-xxx 或 SPEC-NNN FR-NN} |

## 3. Bundle 界定表

<!-- 分類軸：真 domain（aggregate/kernel/VO/read-model）vs 非 domain（cross-cutting/infrastructure，列此僅為覆蓋完整性）。 -->

<!-- 實作狀態欄填法：對 bundle 目標路徑跑 `ls lib/domains/{domain}/{bundle_dir}/` 或 grep 對應類別名，存在即「已實作」，不存在即「規劃中」。禁止憑印象填寫（PC-APP-012：曾把未接線的 PassthroughMerge 誤標已實作，導致下游產出不可執行 ticket）。 -->

<!-- 資料契約文件引用連結欄填法：僅 data/infrastructure 列（承載持久化細節的 bundle）需填，連結到 doc skill data-contract-template 產出的文件（如 SPEC-010）。其餘列（domain 純函式 bundle）標「N/A」——資料層設計意圖屬 data 層 bundle 職責，不下沉 domain。判準與範本見 .claude/methodologies/data-layer-contract-methodology.md。 -->

<!-- 實查約束（PC-BAL-007）：本欄陳述的持久化型態（實表/內嵌 VO/無持久化）必須以 schema 實查（讀 DDL、grep `CREATE TABLE`、ls migration 目錄）為準，禁止轉述既有 domain-map 描述或憑推論下斷言——並行文件票各自陳述同一事實時，未實查的一方曾寫入與實查結果相反的斷言（實證：某文件票誤述 loan domain 為「無獨立持久化」，同時段另一票實查確認 `book_loans` 為實表）。無法實查時，本欄標註「待 {來源票 ticket-id} 定案」，不得留空白斷言。 -->

| Bundle | 分類 | 納入概念 | 排除 | 目標路徑 | 測試層/方法 | 實作狀態 | 資料契約文件引用連結 |
|---|---|---|---|---|---|---|---|
| {Aggregate} | aggregate root | {實體/聚合根/核心不變式} | {衍生計算、持久化細節} | `{domain/xxx}` | unit：{斷言重點} | {已實作/規劃中} | N/A |
| {Kernel} | domain kernel（共享） | {共享估值/核心計算} | {各 read-model 衍生視圖} | `{domain/xxx}` | unit：{斷言重點} | {已實作/規劃中} | N/A |
| {Read-model A} | read-model | {衍生計算函式}（{FR}） | {其他 read-model 職責} | `{domain/xxx}` | unit：{斷言重點} | {已實作/規劃中} | N/A |
| {Supporting VO} | supporting VO | {值物件 + 純函式}（{FR}） | {其他屬性} | `{domain/xxx}` | unit：{邊界值} | {已實作/規劃中} | N/A |
| {Domain Service} | domain service | {跨 aggregate 協調邏輯}（{FR}） | aggregate 內部不變式 | `{domain/xxx}` | unit + integration | {已實作/規劃中} | N/A |
| {Policy} | policy / event handler | {事件驅動反應}（{FR}） | 命令協調 | `{domain/xxx}` | unit：餵 event 斷言命令 | {已實作/規劃中} | N/A |
| {Saga} | saga / process manager | {長期協調 + 補償}（{FR}） | 衍生計算 | `{domain/xxx}` | unit（狀態機）+ integration | {已實作/規劃中} | N/A |
| {Cross-cutting} | 非 domain（顯示層）| {i18n/主題/格式化}（{FR}） | 任何 domain 計算 | `{presentation/xxx}` | widget test | {已實作/規劃中} | N/A |
| {Infrastructure} | 非 domain（infra）| {外部服務/持久化/匯入匯出}（{FR}） | domain 計算 | `{data/xxx}` | repository test | {已實作/規劃中} | {資料契約文件連結，如 docs/spec/{domain}/{name}-data-contract.md；旗標皆否則標「不適用（見方法論第 2 節）」} |

### Bundle 不變式清單（per-bundle）

<!-- 逐 bundle 列出 domain 行為不變式（業務規則、邊界、狀態轉換）。供 version-bootstrap
Step 5 測試設計逐條列舉為 domain unit test，不靠「剛好出現於 UC 場景」被動覆蓋。
判準見 domain-bundle-mapping-methodology §4。 -->

| Bundle | 不變式（每條可轉一個 unit test） |
|---|---|
| {Aggregate} | {如：缺漏項沿用前次值不歸零；狀態轉換前置條件} |
| {Kernel} | {如：估值套用折舊現值；總額 = Σ 資產 − Σ 負債} |
| {Read-model A} | {如：占比加總 = 1；比率分母為 0 時的定義值} |
| {Supporting VO} | {如：折舊不低於 salvage；purchased 之前回傳原值} |

## 4. 邊界決策

<!-- 記錄有真實取捨的 bundle 邊界決策（拍板結論 + 依據）。每個決策一小節。 -->

### 4.1 {決策標題}

{定案結論 + 依據}。若描述的是目標邊界而非現況，明文標註「此為目標邊界，非現況；接線見 §6」（避免依賴宣告與現況漂移）。

## 5. 對實作票的切分指引

<!-- 每張消費本 map 的實作票，說明其層與對齊指引。 -->

| 票 | 層 | domain map 對齊指引 |
|---|---|---|
| {domain 票} | domain | 按 §3 拆 bundle；依賴方向底線見 §2 |
| {data 票} | data | 持久化細節屬 data 層，不混入 domain |
| {presentation 票} | presentation | 衍生值在 presentation 層組合 domain 純函式，畫面聚合在此、不下沉 domain |

## 6. 觀察到的技術債（待追蹤）

<!-- 依賴方向違規、未接線函式等。每項建票或標記追蹤（quality-baseline 規則 5）。 -->

- {技術債項目 + 追蹤票/處理指引}

## 7. 驗收條文 → Bundle 覆蓋對照

<!-- 本節列出哪些 spec 的哪些驗收條文由本 bundle 承接；frontmatter source_specs 即本節子標題的 spec 集合。
子標題：每份 spec 一組 `### SPEC-NNN（{spec 標題}）` 加表格，source_specs 每多一份 spec 就重複一組。
相等要求：子標題集合必須等於 source_specs。source_specs 決定圖上 domain_coverage 邊，兩者不一致時圖上的覆蓋與本節宣告不符；doc validate 比對兩者並報錯。
列型三選一：
- FR：須涵蓋該 spec FR-01 至最後一個 FR，不得遺漏；非 domain 的 FR 標 presentation/data/cross-cutting。
- 具名判定式：spec 中無 FR 編號、但逐值可驗收的條文，以節號加條款名稱指名，例如 SPEC-001 §1〈泳道布局規則〉。
- 整份 spec：spec 全文以本 domain 為主體時只寫一列，驗收條文欄填 `SPEC-NNN 全文`，不逐條列舉。 -->

### SPEC-NNN（{spec 標題}）

| 驗收條文（FR、具名判定式或全文） | 覆蓋 | 備註 |
|---|---|---|
| {FR-NN} | {Bundle} | {備註} |
| {FR-NN} | presentation（非 domain）| {畫面/i18n/主題} |
| {FR-NN} | data（非 domain）| {持久化} |
| SPEC-NNN §N〈{條款名稱}〉 | {Bundle} | 具名判定式，無 FR 編號 |
| SPEC-NNN 全文 | {Bundle} | 整份 spec 以本 domain 為主體 |

---

**Last Updated**: YYYY-MM-DD | **Source**: {規劃波 ticket ID}
**Template Updated**: 2026-12-21 | **Version**: 2.5.2 — §2.5.3 到達類別與級別實例：註解寫明 FR 引用以 `SPEC-NNN FR-NN` 同列格式，事件流標定檢核只讀表格列，多 spec map 中列內無 SPEC id 的 FR 列為未驗證；範例列引用來源欄加 `SPEC-NNN FR-NN`
**Template Updated**: 2026-11-05 | **Version**: 2.5.1 — §7 註解依三種列型分流（FR 須涵蓋全部、具名判定式、整份 spec 一列），補子標題與 source_specs 必須相等的理由與後果，範例表補具名判定式與全文兩列
**Template Updated**: 2026-11-05 | **Version**: 2.5.0 — source_specs 註解改「§7 表列出的 spec」、§7 標題改「驗收條文 → Bundle 覆蓋對照」並要求 `### SPEC-NNN` 子標題
**Template Updated**: 2026-10-07 | **Version**: 2.4.0 — frontmatter 新增選填欄位 `depends_on_bundles`（DomainBundle 出邊，B 層 proposed 邊型 `bundle_dependency`）；檔頭補指向 `system-layer-template.md`，跨 domain 決策改寫在系統層文件
**Template Updated**: 2026-09-09 | **Version**: 2.3.0 — §2 依賴方向節之後新增「§2.5 通道與協調圖」（三個子項：通道清單、協調圖、到達類別與級別實例），節號用小數點插入不佔用既有 §3-§7 編號；判準以標題文字引用《事件流負載仲裁方法論》，範本內只留欄位與填寫提示
**Template Updated**: 2026-07-25 | **Version**: 2.2.0 — §3 Bundle 界定表新增「資料契約文件引用連結」欄，僅 data/infrastructure 列需填，連結至 doc skill data-contract-template 產出文件（PROP-002 In Scope 3）
**Template Updated**: 2026-07-24 | **Version**: 2.1.0 — §3 Bundle 界定表新增「實作狀態」欄，防止未接線概念被誤標已實作（PC-APP-012）
**Template Updated**: 2026-07-23 | **Version**: 2.0.0 — 追加多 aggregate DAG 變體 + command-side bundle 行 + DAG 底線
