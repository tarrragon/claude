# 文件格式規則

本文件定義專案中所有交接文件的格式規範。

---

## 適用範圍

**交接文件定義**：用於團隊協作和知識傳遞的文件——計畫文件（`.claude/plans/`）、工作日誌（`docs/work-logs/`）、Ticket（`docs/work-logs/v{version}/tickets/`）、錯誤模式記錄（`.claude/error-patterns/`）、各目錄 `README.md`。

---

## 強制規則

### 規則 1：禁止使用 Emoji

**所有交接文件禁止使用 emoji 符號**

| 禁止 | 替代方案 | 範例 |
|------|---------|------|
| :white_check_mark: / :heavy_check_mark: | `[x]` | `[x] 任務已完成` |
| :x: / :negative_squared_cross_mark: | `[ ]` | `[ ] 待處理項目` |
| :warning: | `[WARNING]` 或 `警告：` | `[WARNING] 注意事項` |
| :bulb: | `提示：` 或 `建議：` | `建議：考慮使用 LSP` |
| :fire: / :rocket: | 純文字描述 | `高優先級` |

**理由**：確保跨平台相容性與專業性，避免渲染問題。

### 規則 2：狀態標記

使用純文字標記狀態：

| 狀態 | 標記方式 | 範例 |
|------|---------|------|
| 完成 | `[x]` 或 `completed` | `- [x] 完成規格設計` |
| 未完成 | `[ ]` 或 `pending` | `- [ ] 待實作功能` |
| 進行中 | `in_progress` | `status: in_progress` |
| 阻塞 | `blocked` | `status: blocked` |

### 規則 3：優先級標記

使用文字而非符號標記優先級：

| 優先級 | 標記方式 | 說明 |
|-------|---------|------|
| P0 | `高` 或 `P0` | 緊急，立即處理 |
| P1 | `中` 或 `P1` | 重要，本版本處理 |
| P2 | `低` 或 `P2` | 一般，排入後續 |

### 規則 4：Markdown 格式規範

| 規範 | 說明 |
|------|------|
| 標題層級 | 使用 `#` 到 `####`，避免超過 4 層 |
| 清單縮排 | 使用 2 或 4 個空格 |
| 程式碼區塊 | 使用三個反引號並標明語言 |
| 表格對齊 | 使用 `|` 分隔，`:---` 控制對齊 |
| 連結格式 | `@path/to/file.md` 引用格式 |

### 規則 5：檔案命名規範

| 類型 | 格式 | 範例 |
|------|------|------|
| 工作日誌 | `v{版本}-{描述}.md` | `v0.29.0-ticket-system-refactor.md` |
| Ticket | `{版本}-W{波次}-{序號}.md` | `0.29.0-W1-001.md` <!-- rule8-exempt: illustration:檔案命名規範的格式範例 --> |
| 規則檔案 | `{描述}-{類型}.md` | `language-constraints.md` |
| 方法論 | `{主題}-methodology.md` | `atomic-ticket-methodology.md` |
| 實驗器材 | `experiment-<ticket-id>-<用途>.<副檔名>` | `experiment-<ticket-id>-commit-sweep-sentinel.md`（ticket ID 依規則 8 不實例化） |

> **實驗器材**（為觀測而放置於工作區、其存在本身即為觀測手段的檔案）另有首行 header、維持 untracked、票面登記存活期、收尾時強制處置四項要求；盲測型器材的免標示例外與讀者側處置亦在該節。完整條款見 `.claude/pm-rules/parallel-dispatch.md`「跨 session 實驗器材的自我標示與存活期治理（強制）」。

---

## YAML Frontmatter 規範

Ticket 和工作日誌應包含 YAML frontmatter：

```yaml
---
id: {文件 ID}
title: {標題}
type: {類型}
status: {狀態}
created: {建立日期}
updated: {更新日期}
---
```

---

## 跨檔案引用格式規範

### 規則 6：引用路徑格式

| 引用場景 | 格式 | 範例 |
|---------|------|------|
| Skill 內部引用（同 Skill 目錄） | 相對路徑 | `references/workflow-create.md` |
| 跨 Skill 引用 | 完整路徑（從 .claude/ 開始） | `.claude/skills/doc-flow/SKILL.md` |
| 引用 rules/references | 完整路徑 | `.claude/rules/core/quality-baseline.md` |
| 引用專案根目錄檔案 | 從根目錄開始 | `docs/work-logs/v{VERSION}/` |
| CLAUDE.md 中的引用 | `@` 前綴 | `@.claude/rules/core/quality-baseline.md` |

**理由**：內部引用用相對路徑，搬移 Skill 目錄時只需改外部引用；跨 Skill 引用用完整路徑，避免閱讀者不知道從哪個目錄起算。

---

## 引用穩定性規則（按需讀取）

編輯規格文件（`docs/spec/`、`docs/use-cases.md`、`docs/proposals/`）或 `.claude/` 框架檔案時，必須讀取 `.claude/references/reference-stability-rules.md`，內含**規則 7**（規格引用穩定性）與**規則 8**（框架禁引用專案層級識別符）。規則 7 允許規格內文以括號附出處型票號，判準是拿掉括號後條文是否仍完整；不完整即屬依賴型，仍禁止。

記錄環境實測結果（路徑、HOME、目錄結構）於任何文件或 ticket 時，同樣讀取該檔的**規則 9**（環境事實的記錄形式）：操作指引改 `~` 或專案相對路徑，實測記錄保留原值但標註量測環境。兩者處置相反，一律改寫會讓實測記錄宣稱量到從未量到的值。

文件敘述引用一個會演進的集合大小（欄位數、檔案數、條文數、步驟數）時，讀取該檔的**規則 10**（可變計數不實例化）：不寫死數字，改引用集合的權威名稱，數字只在權威表定義一次；集合增減成員後敘述才不會全量靜默失效。

要指向另一份文件或 code 的某一段時，讀取該檔的**規則 11**（行號不作為引用定位符）：不寫 `<檔名>:<行號>`，改用標題錨點、條款名稱或符號名，且錨點須分別通過唯一性（grep 驗證）與穩定性（不含狀態／階段／版本成分）兩個判準。行號是衍生值，被引段落一字未改也會因其上方的無關增補而失效，且指錯與指對在讀者端同形。版本釘住的歷史引用、機器產生的定位（traceback／`grep -n`）、append-only 決策記錄中標明為當時觀測的行號，三者為例外。

---

## 檢查清單

建立交接文件時，確認：

- [ ] 無 emoji 符號
- [ ] 使用純文字狀態標記
- [ ] 優先級使用「高/中/低」或「P0/P1/P2」
- [ ] Markdown 格式正確
- [ ] 檔案命名符合規範
- [ ] 檔案為實驗器材時：檔名帶 `experiment-<ticket-id>-` 前綴、首行標明用途與禁止動作、已於所屬 ticket 的 Solution 登記存活期
- [ ] 有適當的 frontmatter（如適用）
- [ ] 跨 Skill 引用使用完整路徑
- [ ] 引用穩定性：編輯規格文件或 `.claude/` 框架檔案時，已讀取 `.claude/references/reference-stability-rules.md` 並遵循規則 7、規則 8
- [ ] 環境事實：內容含 `/Users/<name>/` 或 `/home/<name>/` 路徑時，已依規則 9 判定屬操作指引（改環境無關形式）或實測記錄（保留原值 + 標註量測環境）
- [ ] 可變計數：內容以數字描述一個會演進的集合大小（欄位數/檔案數/條文數/步驟數）時，已依規則 10 改引用權威名稱而非寫死數字，或已確認屬凍結承諾數字／規則 9 實測記錄兩類例外
- [ ] 行號定位：內容以 `<檔名>:<行號>` 指向另一份文件或 code 的某一段時，已依規則 11 改用標題錨點／條款名稱／符號名（錨點須經 grep 驗證唯一且不含狀態成分），或已確認屬版本釘住的歷史引用、機器產生的定位、標明為當時觀測的歷史記錄三類例外

---

**Last Updated**: 2026-10-31 | **Version**: 1.9.0（版本歷史：`.claude/references/auto-load-version-history.md`）
