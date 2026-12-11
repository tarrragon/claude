# 版本遷移流程決策樹

票要換到另一個版本時，用本樹判斷該用單一遷移還是批量設定檔。migrate 只改 `version` 欄位並搬檔，票 ID 不變。

> **何時讀**：需要決定用單一遷移還是批量設定檔、是否先用預覽模式驗證時查閱。**亦由此進入**：無（grep 零命中）。
>
> **同目錄**：`migrate-command.md`（CLI 用法、前置檢查、遷移語意與備份機制）。
>
> **溯源**：匯入時已存在，無拆分點。

## 版本遷移決策樹

```
[票換版本]
    |
    v
┌─ 批量遷移? ─┐
│             │
否            是
│             │
v             v
/ticket       /ticket
migrate       migrate
<id> <ver>    --config file.yaml
    │              │
    v              v
┌─ 預覽模式? ─┐    [批量處理]
│             │
是            否
│             │
v             v
--dry-run     [執行遷移]
```

**本樹涵蓋的命令**：

- `/ticket migrate <id> <target_version>` - 單一遷移（第 2 個參數是版本如 `3.10.0`，不是票號）
- `/ticket migrate --config file` - 批量遷移（每筆 `{source, target_version}`）
- `/ticket migrate ... --dry-run` - 預覽模式
- `/ticket migrate ... --no-backup` - 停用備份

**不屬本樹**：要改票 ID 的需求不再由 migrate 處理（migrate 不發新 ID）。傳入票號作為第 2 個參數會報錯並提示新用法。
