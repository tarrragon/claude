# 上游狀態比對（sync-pull 結束摘要）

> 何時讀：consumer 執行 sync-pull 後，結束摘要列出 error-pattern 的「同號不同內容」「已回報」「待回報」，要知道各類的判準與後續動作時。
>
> 同目錄：`add-details.md`（`add` 步驟 7、8 的細節）、`severity-inventory.md`（severity 存量現況與補值口徑）、`synonym-map.md`（`query` 的同義詞家族）。
>
> 溯源：自 `SKILL.md`〈上游狀態比對（sync-pull 結束摘要）〉逐字搬移（2026-12-04）。

`lib/upstream_status.py`（純函式 `classify`、`format_summary_lines`）比對本地 `.claude/error-patterns/` 與 sync-pull 已 clone 的上游樹，只讀這兩棵樹，不讀網路。比對鍵是檔名中的 pattern ID。`sync-claude-pull.py` 於刪除 clone 目錄前呼叫一次，結果在結束摘要印到 stderr，不影響結束碼。上游樹（clone 根下的 `error-patterns/`）不存在時，`classify` 拋 `FileNotFoundError`，sync-pull 於 stderr 印「error-pattern 上游狀態比對略過」與缺少的路徑，不列任何分類。

分類以檔為單位。同一 ID 有多個檔時逐檔分類：先配內容相同的上游檔，再配檔名相同的，其餘依路徑順序逐一配剩下的上游檔；上游檔配完後多出的本地檔算本地獨有。

| 狀態 | 判準 | 摘要 |
|---|---|---|
| 已收錄 | 內容與同 ID 的任一上游檔相同 | 不列 |
| 同號不同內容 | 內容與同 ID 的上游檔都不同，且檔名與其中一個相同，或還有未配對的上游檔 | 另列一類，逐檔列 ID（同一 ID 有兩檔就出現兩行） |
| 已回報 | 本地獨有（沒有同 ID 上游檔，或上游檔已配完），frontmatter 有 `upstream_issue` | 只列總數與 issue 號 |
| 待回報 | 本地獨有且無 `upstream_issue` | 逐則列出，附 `intake_draft.py` 指令 |

子目錄讀不到時，stderr 印一行 `[upstream-status] 無法讀取 <路徑>：<原因>`，其餘照常分類。

框架主控方不執行 sync-pull 取得框架，不經過本比對。
