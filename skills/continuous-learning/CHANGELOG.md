# continuous-learning 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 4.4.1（2026-12-23）— 〈2. Knowledge Capture（按需）〉步驟 2 之後加一行讀者問句的路由，指向 teaching-sync 的正本（若已安裝）；走 `/error-pattern add` 者由其步驟 6c 問。三分流不變。

**Version**: 4.4.0（2026-12-21）— `evaluate-session.py` 的 Stop 提示（additionalContext）加一行糾正問句：「本 session 是否被用戶糾正流程或判斷」，附 pm-quality-baseline 規則 7〈糾正條款〉路徑；未達訊息門檻時照舊不輸出。測試在 `hooks/tests/test_stop_reminder_hooks.py` 新增正向對照與未達門檻對照。

**Version**: 4.3.0（2026-12-21）— Knowledge Capture 步驟 1 加引用：結論來自用戶糾正時先依 pm-quality-baseline 規則 7〈糾正條款〉判定是否回報框架，條款內容不在本 skill 重寫。

**Version**: 4.2.2（2026-12-04）— 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 4.2.1（2026-11-15）— 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符；行為不變

**Version**: 4.2.0（2026-10-19）— Stop 與 UserPromptSubmit 對模型的提醒改走 `additionalContext`（exit 0 加 stderr 對模型不可見）；language-guard 與 evaluate-session 改讀 payload 的 `transcript_path`。

**Version**: 4.1.0 - `references/memory-capture-guide.md` 已刪除（該檔 7 章中原子性已由 compositional-writing 覆蓋，結論式標題經驗證未被覆蓋、判定綁定「原子記憶檔案」已排除形態不需跨載體抽取）；修正「知識記錄撰寫指引」章節內對 compositional-writing 覆蓋範圍的錯誤宣稱（原稱結論式標題已跨載體通用化，實測不成立）（承接用戶裁示）
**Last Updated**: 2026-07-27

**Version**: 4.0.0 - 「Memory Capture」全面改稱「Knowledge Capture」，memory 不再列為任何分流的合法目的地：description、Step 2-6、根因型記錄小節、詳細指引小節皆改寫為框架相關／專案相關／兩者皆非三分流；deferred frontmatter 標註與「升級後處理」步驟隨之廢除。撰寫指引改指向 `compositional-writing`，`references/memory-capture-guide.md` 不再被本 skill 引用（該檔移除由後續 ticket 承接）（承接用戶裁示）

**Version**: 3.0.0 - Memory Capture 由「寫入後升級評估」改為「捕獲時分流」：新增步驟 2 分流判準（成熟錯誤學習直寫 error-pattern + deferred 顯式標註），原 Step 5 升級評估改為「分流落地與 deferred 收割」；依據 130 檔標註率 4% 實證事後閉環失效

**Version**: 2.1.0 - 新增 Step 5 升級評估，將 memory 寫入串接到 framework 升級流程（防範 PC-061）
