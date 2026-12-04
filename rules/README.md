# 規則系統

> **平台機制**：Claude Code 啟動時自動載入 `CLAUDE.md` + `.claude/rules/**/*.md`。其他 `.claude/` 子目錄不會自動載入，必須主動 Read。

本目錄只放**所有角色通用**的品質規則（集中於 `core/`，現為 14 檔）。PM 流程規則在 `pm-rules/`，技術參考在 `references/`。

**自動載入預算原則**：`core/` 每回合注入 PM 與所有代理人的 context，故只放「每回合都需遵守的行為禁令」；情境性內容（特定流程細節、語言品質規範、按需查表資料）放 `references/` 按需讀取。新增 `core/` 規則前先自問「這是否每回合都需要？」否則放 `references/`。stub 構成標準與外移 SOP（六步收斂不變量，逐項驗證）→ `.claude/references/auto-load-stub-conventions.md`。

**決策閘門預算原則**：routing 檔複雜度由 incident 防禦增生驅動（非樹深），須有退場機制——inline PC 防禦引用設上限、已 Hook 執法者降級 `references/`、熱路徑前移。三條文 / 退場判準 / 程序 → `.claude/references/decision-gate-budget-details.md`。

| 目錄 | 載入方式 | 內容 |
|------|---------|------|
| `rules/core/` | 自動載入 | 通用品質基線、Bash 規則、認知負擔、文件格式、語言約束、AI 對話品質 |
| `pm-rules/` | PM 按需讀取 | 決策樹、TDD、Ticket、事件回應、Skip-gate；另含 5 檔自 `core/` 移入（2026-12-04，不再自動載入），讀取時機見下表 |
| `references/` | PM 與代理人按需讀取 | 語言品質（dart/go/python）、Ticket ID 規範、職責分離原則 |
| `agents/` | 派發時讀取 | 代理人定義（身份、三區塊、偏好、多方案技術知識庫；內容邊界見 knowledge-carrier-allocation） |

**自 `core/` 移入 `pm-rules/` 的 5 檔與讀取時機**：

| 檔案 | 讀取時機 |
|------|---------|
| `.claude/pm-rules/pm-role.md` | 主線程 PM 在 session 啟動與決策時讀 |
| `.claude/pm-rules/agent-definition-standard.md` | 撰寫或審查 `.claude/agents/*.md` 時讀 |
| `.claude/pm-rules/structured-content-generation.md` | 設計 CLI、hook、規則、流程時讀 |
| `.claude/pm-rules/opinionated-default-design.md` | 設計 CLI、hook、規則、流程時讀 |
| `.claude/pm-rules/skill-cli-sync-check.md` | 修改具 CLI 入口點的 skill 時讀 |

**職責分離原則**（設計新規則 / Skill / 文件系統前請讀）：

- 知識該寫進哪個載體（受眾 x 形態地圖、代理人定義內容邊界）→ `.claude/methodologies/knowledge-carrier-allocation-methodology.md`
- 專案設定 vs 代理人知識分離、框架資產 vs 專案產物分離 → `.claude/references/framework-asset-separation.md`

**環境管理原則**（安裝 / 審查 / 卸載 Claude Code plugin 前請讀）：

- Plugin 注入成本、安裝前評估清單、審查週期、卸載流程 → `.claude/references/plugin-management.md`

---

**Last Updated**: 2026-12-04 | **Version**: 10.6.0（版本歷史：`.claude/references/auto-load-version-history.md`）
