# chrome-extension-mcp-debug 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.1.2（2026-12-04）— SKILL.md 收斂到第 2 層 5000 tokens 以內（skill-body-size-check-hook 估算式），工作流與判斷未改。去空白：無（5327 → 5327）；內容外移：5327 → 4895。〈專案測試目標（書城 / 站點特定 URL）〉節正文與 Workflow C 下〈書庫類專案：套用既有 checklist 模板〉小節正文逐字移到新檔 `references/project-test-targets.md`；入口檔兩處各留一段主張加路由，「Workflow C 開始驗證前先讀對應檔確認測試 URL」留在入口檔。

**Version**: 1.1.1（2026-11-15）— 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符；行為不變

**Version**: 1.1.0 — 修正 chrome-devtools MCP 工具名漂移（getExtensions → list_extensions、getConsoleMessages → list_console_messages、getNetworkRequests → list_network_requests、takeScreenshot → take_screenshot、snapshot → take_snapshot）；Workflow D-sw 的 SW log 取得流程改寫為 list_pages + select_page + list_console_messages（原 getExtensionLogs 已不存在於現行工具集）
**Last Updated**: 2026-07-02
**Source**: chrome-devtools-mcp POC + 專案設定落地 + SKILL 化使用流程 + 工具名漂移修正
