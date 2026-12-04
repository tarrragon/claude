# strategic-compact 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.1.3（2026-12-04）— 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 1.1.2（2026-11-19）— 測試輔助：`tests/conftest.py` 新增逐測試還原 cwd 與環境變數的 fixture（載入框架 lib 的 `process_state_restore`）。腳本與 skill 指令內容不變。

**Version**: 1.1.1（2026-11-14）— `suggest-compact.py` 在 linked worktree 內改用主 checkout 的位置：計數檔的根改由框架 lib 的 `get_shared_state_root` 取得，worktree 內不再另建 hook-state；fail-open 日誌目錄改經 `get_hook_log_dir("suggest-compact")` 解析。提醒門檻、計數鍵與輸出管道不變。`tests/test_suggest_compact.py` 補 linked worktree 下日誌落在主 repo 的對照測試。

**Version**: 1.1.0（2026-10-19）— 提醒改走 `additionalContext`；suggest-compact 計數鍵改用 session_id、計數檔移至 hook-state（原以 pid 命名，計數恆為 1 且暫存檔無限累積）。

**Version**: 1.0.0
**Last Updated**: 2026-03-02
