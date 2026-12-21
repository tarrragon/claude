# 方法論索引

> 完整方法論位於 `.claude/methodologies/` 目錄。

---

## 核心方法論

| 方法論 | 用途 |
|-------|------|
| 5w1h-self-awareness-methodology.md | 決策框架（六維度判斷標準 + 強制檢查 + 逃避識別，核心判準） |
| .claude/references/5w1h-self-awareness-examples.md | 5W1H 六維度完整正反判斷範例 + Hook 系統整合程式碼（衛星檔） |
| atomic-ticket-methodology.md | Ticket 設計 |
| component-library-bidirectional-constraint-methodology.md | 元件庫雙向約束（SPEC 階段元件庫先行、設計端/工程端雙判準、L1/L2/L3 分層、豁免三條件、形態因素先決） |
| behavior-first-tdd-methodology.md | 測試設計 |
| agile-refactor-methodology.md | 開發流程 |
| cognitive-load-design-methodology.md | 程式碼設計（WHY + 三種類型 + 來源機制 + SOLID 視角，核心判準） |
| .claude/references/cognitive-load-design-examples.md | 五大來源完整程式碼範例 + SOLID 五原則認知負擔視角詳解（衛星檔） |
| five-document-system-methodology.md | 文件管理（五重文件職責定義 + 三大設計原則 + 文件關係圖 + 工作流程概念，核心判準） |
| .claude/references/five-document-system-examples.md | worklog 自給自足範本 + 技術債務評估表格與處理流程 + error-patterns 核心理念框 + 工作流程三階段逐字命令（衛星檔） |

## 程式碼品質

| 方法論 | 用途 |
|-------|------|
| natural-language-programming-methodology.md | 命名方法論 |
| naming-verifies-taxonomy-methodology.md | 命名作為分類的驗證程序（**限從既有 artifact 萃取分類**：design token / DB 欄位群 / 目錄結構 / 標籤體系；三條件為個別化、名字要能被成品否證、真值條件在規格之外解決；七步程序每步帶產物與失敗態；三層結構的可回溯不等於已驗證） |
| .claude/references/rule-enforcement-binding-points.md | 規則執行點該綁命令還是綁事件（工具層 matcher / commit 層 / git 原生 hook / reference-transaction 的實測覆蓋範圍；管道是開放集合，覆蓋檔案的落點在推送之後）（衛星檔，自方法論拆出） |
| .claude/skills/compositional-writing/references/writing-code-comments.md | 註解方法論 |
| package-import-methodology.md | 導入路徑方法論（5 原則 + 開發階段檢查清單，核心判準） |
| .claude/references/package-import-language-mechanisms.md | 各語言語意化導入機制 + 跨語言程式碼範例 + Linter/自動化工具配置（衛星檔） |
| code-smell-quality-gate-methodology.md | 程式碼壞味道檢測 |
| clean-architecture-implementation-methodology.md | Clean Architecture 實作 |
| layered-architecture-quality-checking.md | 分層架構品質檢查 |
| domain-bundle-mapping-methodology.md | 從 spec FR 反推 DDD domain bundle 邊界（bundle 分類 aggregate/kernel/read-model、依賴方向 DAG、層→測試對應；配合 doc domain-map-template + version-bootstrap Step 2.5） |
| data-layer-contract-methodology.md | 資料層規格化（三層保護模型：schema 約束即規格 → 契約文件 → 契約對應測試；兩正交二元旗標判準取代 L1/L2/L3；CLI 化升級判準；sqflite migration 技術提示；migration 治理流程判準；契約↔測試對應 traceability 第三軸） |
| event-flow-load-arbitration-methodology.md | 事件流負載仲裁（多事件流競爭同一稀缺通道時的取捨判準，稀缺資源為參數：到達三分（時機由誰決定、逐跳套用）、級別鍵為丟棄後果由誰承擔、競爭為未消費請求、佔用量為三個不相加的量、卸載依佔用量不依到達率、九格卸載順序表、deadline 傳播、部分降級、跨執行緒與 isolate、離開通道事件的可觀測性、測試義務、旁路的存在與可靠性、登記類條款的消費要件；每條判準附「它回答的問題」；使用者注意力通道為其一個實例化。訪談問句、套用案例與產出物範本在 `event-flow-arbitration-design` skill） |

## 測試相關

| 方法論 | 用途 |
|-------|------|
| bdd-testing-methodology.md | BDD 測試 |
| hybrid-testing-strategy-methodology.md | 混合測試策略 |
| acceptance-criteria-methodology.md | 驗收標準設計（4V 原則 + 情境分類 + 檢查清單，核心判準） |
| .claude/references/acceptance-criteria-templates.md | 驗收條件格式模板三式 + 好/壞範例 + 各系統整合模板（衛星檔） |

## 流程管理

| 方法論 | 用途 |
|-------|------|
| ticket-lifecycle-management-methodology.md | Ticket 生命週期 |
| ticket-design-dispatch-methodology.md | Ticket 設計與派發 |
| tdd-ticket-integration-methodology.md | TDD 與 Ticket 整合 |
| version-scope-convergence-methodology.md | 版本範圍收斂（五步程序：版本契約→範圍歸屬三問→依賴分批→溢出分流→凍結；執行 runbook：收件側開工／發版側收尾兩入口、PM 驗收清單、常見失效；三層推進判準；patch 生命週期；發版判準；反模式） |
| .claude/skills/compositional-writing/references/writing-documents.md | 工作日誌撰寫 |
| .claude/skills/version-release/references/monorepo-versioning-strategy.md | monorepo 單一版本 vs 子專案獨立版本取捨判準（交叉指標） |
| suggestion-tracking-methodology.md | 建議追蹤 |

## 分析與決策

| 方法論 | 用途 |
|-------|------|
| parallel-evaluation-methodology.md | 並行評估 + 多視角分析（含視角分工、衝突處理策略、分析任務並行差異） |
| .claude/references/multi-perspective-report-templates.md | 多視角分析完整報告模板（單一視角報告 + 彙整報告，衛星檔） |
| problem-awareness-evaluation-methodology.md | 問題意識評估（三大原則 + 決策樹 + 檢查清單，核心判準） |
| .claude/references/problem-awareness-evaluation-examples.md | 三大原則完整正反範例 + Hook 系統整合程式碼 + 實戰案例分析（衛星檔） |
| personalized-consultation-methodology.md | 個人化諮詢（核心理念 + 三層機制 + 決策流程 + 陷阱概念 + 檢查清單，核心判準） |
| .claude/references/personalized-consultation-examples.md | 羽球選拍實證案例 + 五個跨領域案例完整回應 + 五種陷阱完整範例（衛星檔） |
| design-driven-refactoring-methodology.md | 設計驅動重構 |
| systematic-debugging-methodology.md | 系統性除錯（程式碼層次 unused 警告） |
| error-fix-refactor-methodology.md | 錯誤修復重構 |
| operational-error-root-cause-methodology.md | 操作錯誤三層根因分析（操作行為失誤） |
| pre-stage-understand-before-fix-methodology.md | 修 bug 與可行性評估共用的前置階段（理解擋下者設計意圖、釐清答案形狀與使用環境、最小觀測先行並寫進持久載體、推導形狀與已觀測形狀、多根因假設、先窮舉再查 blog、被糾正時重審全計畫；推導／已觀測形狀定義供版本檢討與發版後回饋檢查引用，核心判準） |
| empirical-decision-axis-discovery-methodology.md | 實證決策軸發現（從累積錯誤語料七軸分類推導主導軸、F判斷協議/D機械閘門分流、定期重新校準，核心判準） |

## 工具與系統

| 方法論 | 用途 |
|-------|------|
| hook-system-methodology.md | Hook 設計（系統架構 + 六大設計原則 + 階段平衡 + 生命週期與降級，核心判準） |
| .claude/references/hook-system-operations.md | Hook per-hook 程式碼詳解 + 模組化開發規範 + 跨平台部署 + 完整決策樹 + 反模式（衛星檔） |
| .claude/references/hook-system-downgrade-tracking.md | 8 Hook 降級觀察追蹤表 + Rollback 觸發條件 + 快速恢復 SOP + 觀察期評估結果（衛星檔） |
| lsp-first-development-methodology.md | LSP 優先開發 |
| migration-methodology.md | 遷移策略 |
| instant-review-mechanism-methodology.md | 即時審查機制 |
| framework-meta-methodology.md | 框架元層管理（SKILL vs 方法論分工、撰寫檢查清單、經驗分享敘事） |
| methodology-rewriting-methodology.md | 方法論改寫指南 |

## i18n 與業務

| 方法論 | 用途 |
|-------|------|
| business-layer-i18n-management-methodology.md | 業務層 i18n 管理（分層責任 + 錯誤訊息流程 + 反模式概念 + 檢查清單，核心判準） |
| .claude/references/business-layer-i18n-examples.md | 三層責任完整程式碼範例 + 參數化訊息完整範例 + 四反模式正反程式碼對照（衛星檔） |
| claude-self-check-methodology.md | 自我檢查 |

## Ticket 格式（參考）

| 文件 | 用途 |
|------|------|
| layered-ticket-methodology.md | 分層 Ticket 方法論（五層架構、單層修改、粒度標準，核心判準） |
| frontmatter-ticket-tracking-methodology.md | Frontmatter 追蹤（單一文件架構 + 欄位 schema + 操作流程概念，核心判準） |
| .claude/references/frontmatter-ticket-tracking-operations.md | 逐字 bash 命令 + frontmatter 完整範例 + 執行日誌範本 + 工具速查 + 舊版 CSV 相容（衛星檔） |
| csv-ticket-tracking-methodology.md | CSV 追蹤（已棄用） |

---

**Last Updated**: 2026-12-21
**Version**: 1.12.0 - 新增 pre-stage-understand-before-fix-methodology.md 索引項（分析與決策節）
**Version**: 1.11.0 - version-scope-convergence-methodology.md 索引項補「執行 runbook」（收件側開工／發版側收尾兩入口、PM 驗收清單、常見失效）
**Version**: 1.10.0 - 新增 version-scope-convergence-methodology.md 索引項（流程管理節）
**Version**: 1.9.0 - 新增 data-layer-contract-methodology.md 索引項（程式碼品質節，source: PROP-002 In Scope 2）
**Version**: 1.8.0 - 標籤同步：11 處用途欄「30 秒核心」標籤改為「核心判準」，對齊方法論新定位（框架判斷標準，非 30 秒壓縮）。版本註腳歷史保留原「30 秒核心」字樣
**Version**: 1.7.0 - 補列 package-import-language-mechanisms.md 衛星檔索引項 + 主檔用途補「30 秒核心」（程式碼品質節，衛星檔原未入索引，campaign 收尾 gate 補齊）
**Version**: 1.6.0 - 新增 five-document-system-examples.md 衛星檔索引項 + 主檔用途補「30 秒核心」（核心方法論節，方法論瘦身校準）
**Version**: 1.5.0 - 新增 business-layer-i18n-examples.md 衛星檔索引項 + 主檔用途補「30 秒核心」（i18n 與業務節，方法論瘦身校準）
**Version**: 1.4.0 - 新增 personalized-consultation-methodology.md 主檔 + personalized-consultation-examples.md 衛星檔索引項（分析與決策節，原未列入索引）（方法論瘦身校準）
**Version**: 1.3.0 - 新增 frontmatter-ticket-tracking-operations.md 衛星檔索引項 + 主檔用途補「30 秒核心」（方法論瘦身校準）
**Version**: 1.2.0 - 新增 problem-awareness-evaluation-examples.md 衛星檔索引項 + 主檔用途補「30 秒核心」（方法論瘦身校準）
**Version**: 1.1.0 - 新增 acceptance-criteria-templates.md 衛星檔索引項（方法論瘦身校準）
