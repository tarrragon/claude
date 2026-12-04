# 專案測試目標與書庫類專案的 checklist 呼叫

> 何時讀：要跑 Workflow C（Verify completed feature），需要確認測試 URL、登入需求、站點特有觀察點放在哪裡；或專案屬書庫類 Extension、要套用既有書城 checklist 時讀本檔。只做 install、reload、console 或 network 檢查時不需要讀。
>
> 溯源：`chrome-extension-mcp-debug` SKILL.md 全檔量測超出 skill-design-guide 第 2 層 5000 tokens 門檻時外移（2026-12-04），原文為入口檔〈專案測試目標（書城 / 站點特定 URL）〉節正文與〈Workflow C: Verify completed feature〉下〈書庫類專案：套用既有 checklist 模板〉小節正文，內容逐字未改。原文的「本 SKILL」指 `chrome-extension-mcp-debug` 入口檔。

本檔章節：〈書庫類專案：套用既有 checklist 模板〉〈測試目標的存放分工〉。

## 書庫類專案：套用既有 checklist 模板

提取書目的 Extension 專案通常含多步驟流程（登入 → 觸發提取 → storage 寫入 → overview 顯示 → 匯出）。本 SKILL 不重複每書城具體步驟，改引用專案 reference：

| 書城 | Reference 路徑 | 狀態 |
|------|--------------|------|
| Readmoo | `docs/bookstores/readmoo.md` 含「MCP E2E 驗證 Checklist」7 步驟 | 已實作 |
| 博客來 / Kindle / Kobo | — | 未實作 |

**新書城擴充流程**：依 `docs/bookstores/README.md` 模板新增 `<bookstore>.md`，含基本資訊 / 測試 URL / 登入流程 / Content Script 注入點 / debug 觀察點五章節。

**Workflow C 在書庫類專案的標準呼叫**：書庫類專案不另發明步驟，固定按對應 reference 走 4 步驟：

1. 讀對應書城 reference 取得測試 URL、登入需求、SPA 觀察點
2. 依該 reference 的「MCP E2E Checklist」7 步驟跑（install → navigate → 登入 → 瀑布流 → popup → storage 驗證 → overview）
3. 失敗時對照 reference 的 Common pitfalls 表診斷
4. 結果寫入 ticket Solution 或 worklog

## 測試目標的存放分工

本 SKILL 提供**通用**工作流；具體要測哪些 URL、是否需登入、書城特有的 DOM / API 觀察點屬**專案特定知識**，分離存放：

| 內容 | 位置 |
|------|------|
| 通用 install / reload / verify / debug 流程（本 SKILL） | `.claude/skills/chrome-extension-mcp-debug/SKILL.md` |
| 專案測試 URL、書城登入流程、特定 debug 觀察點 | 各專案 `docs/bookstores/<bookstore>.md`（書庫類專案）或 `docs/test-targets/<site>.md`（其他擴充情境） |

**書庫類 Extension 專案的擴充模式**：一書城一檔（如 `docs/bookstores/readmoo.md` / `books-com-tw.md` / `kindle.md` / `kobo.md`），各檔遵循統一模板（基本資訊 / 測試 URL / 登入流程 / Content Script 注入點 / debug 觀察點）。本專案範例：`docs/bookstores/README.md`（含模板與擴充指引）。

**忽略書城 reference 的後果**：直接套用書城官方首頁 URL 啟動 Workflow C 時，content script 雖能注入但目標頁面不含書目 DOM，`chrome-devtools__evaluate_script` 取不到資料，會被誤判為 content script 注入失敗或 selector 過時，浪費 debug 時間。

**Workflow C 開始驗證前**：先讀對應書城 reference 確認測試 URL 正確。例：Readmoo 書目資料在 `https://read.readmoo.com/#/library` 而非首頁 `https://readmoo.com/`。
