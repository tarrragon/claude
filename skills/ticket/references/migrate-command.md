# migrate 子命令

把 Ticket（含待辦子孫）搬到另一個版本：票 ID 不變，只改 frontmatter `version` 欄位並搬檔到目標版本目錄。支援單一和批量遷移。

> **何時讀**：遷移票到另一版本時——單一或批量遷移前的前置檢查、遷移語意、目標檔衝突、備份機制或選項說明。**亦由此進入**：無（`grep -rn` 排除 `SKILL.md` 路由表本檔自身列後零命中，目前無其他檔案的步驟把讀者送到本檔）。
>
> **同目錄**：`workflow-migrate.md`（版本遷移的決策樹，與本檔互補：決策樹在那份、CLI 用法與備份細節在本檔）。
>
> **溯源**：本檔於本專案匯入 commit `f375ae675` 時即已存在；本機 git log 僅見後續章節 TOC 補齊，未見原始拆分點（可用 `git log --oneline -- references/migrate-command.md` 查證）。

本檔章節：〈基本用法〉〈前置檢查（強制）〉〈搬入、搬出 backlog〉〈單一遷移範例〉〈批量遷移配置檔案格式〉〈遷移邏輯〉〈目標檔衝突〉〈備份機制〉〈Flag 說明〉。

## 基本用法

```bash
# 單一 Ticket 遷移（含待辦子孫）；第 2 個參數是目標版本（X.Y.Z，須已在 todolist.yaml 註冊）
/ticket migrate <source_id> <target_version>

# 批量遷移（配置檔案驅動）
/ticket migrate --config migration.yaml

# 預覽模式（不實際執行）
/ticket migrate <source_id> <target_version> --dry-run

# 停用備份
/ticket migrate <source_id> <target_version> --no-backup
```

傳入完整票號作為第 2 個參數（舊介面）會以 error 結束並提示新用法，不猜測意圖。

## 前置檢查（強制）

執行 migrate 前先確認目標版本目錄沒有同 ID 的票檔。

**Why**：migrate 以「票 ID + .md」決定目標檔名；目標版本目錄已有同 ID 檔時，覆寫會讓既有票內容無法還原。
**Consequence**：preflight 會偵測並整體拒絕（零寫入、exit 非 0，訊息列出衝突路徑）；仍須在批量前自行確認，避免批次中途因個別衝突而部分成功。
**Action**：

1. 列出目標版本既有 tickets：`ls docs/work-logs/v<主>/v<主.次>/v<目標版本>/tickets/`（例：目標 `0.19.0` 看 `docs/work-logs/v0/v0.19/v0.19.0/tickets/`）。
2. 先跑 `ticket migrate ... --dry-run`，確認列出的成員與版本變更符合預期。
3. 實際執行後看 migrate 產生的 commit：`git show --stat --name-status HEAD`。來源路徑應為 `D`、目標路徑應為 `A`；沒有目標路徑 `M`。
4. exit 75 代表檔案已寫入工作區但提交失敗，stderr 的 `[WARNING]` 列出全部路徑。

還原：migrate 已自動提交時，以 `git revert --no-edit <migrate 產生的 commit>` 撤回整筆搬移。revert 不可用時，從 `.claude/migration-backups/<timestamp>/` 複製備份回原版本目錄。

---

## 搬入、搬出 backlog

`backlog` 表示未排定版本，是合法的目標版本（不需在 `todolist.yaml` 登記）：票的 `version` 欄位寫成 `backlog`，檔案放 `docs/work-logs/backlog/tickets/`，票號不變。

```bash
# 把票（含待辦子孫）移入 backlog
/ticket migrate <source_id> backlog

# 從 backlog 排入版本（目標版本須已登記）
/ticket migrate <source_id> 3.10.0
```

來源票可在 backlog 或任一版本目錄；來源目錄不必指定。其餘規則（終態子孫留在原處、目標檔衝突整體拒絕、已在目標時不搬移）與一般版本相同。除 `backlog` 外，格式不是 `X.Y.Z` 的目標一律拒絕。

## 單一遷移範例

```bash
# 把根任務（含待辦子孫）搬到 1.1.0
/ticket migrate 1.0.0-W4-001 1.1.0

# 預覽
/ticket migrate 1.0.0-W4-001 1.1.0 --dry-run
```

## 批量遷移配置檔案格式

```yaml
# migration.yaml
migrations:
  - source: "1.0.0-W4-001"
    target_version: "1.1.0"
  - source: "1.0.0-W4-002"
    target_version: "1.1.0"
```

或 JSON 格式：

```json
{
  "migrations": [
    { "source": "1.0.0-W4-001", "target_version": "1.1.0" },
    { "source": "1.0.0-W4-002", "target_version": "1.1.0" }
  ]
}
```

來源鍵 `from` 仍接受。舊格式（`to` 或 `target` 為票號、無 `target_version`）該筆報錯並計為失敗。

## 遷移邏輯

| 項目 | 語意 |
| --- | --- |
| `version` | 改為目標版本 |
| `status` | 僅在解鎖時由 `blocked` 改為 `pending`（見下方〈搬移時重算解鎖〉） |
| 檔案位置 | 搬到目標版本的 `tickets/` 目錄 |
| `id`、`wave`、`chain`、`parent_id`、`children` | 不變 |
| `previous_ids` | 不追加；既有值保留 |
| 他票與 body 內的引用、handoff pending、topic-assignments | 不改寫（ID 不變，引用仍有效） |

**子孫**：有子孫的票連帶遷移整個子樹（以 ID 前綴 `<來源 ID>.` 收集）。

| 子孫狀態 | 處置 |
| --- | --- |
| pending／in_progress 等非終態 | 一併改 `version` 並搬檔 |
| completed／closed | 留在原版本、不動（歷史紀錄穩定） |
| 祖先鏈上有被留下者的子孫 | 跟著留下（搬走會失去父票） |

| 子樹遷移項目 | 語意 |
| --- | --- |
| preflight | 目標版本須為已註冊的 `X.Y.Z`，或 `backlog`；任一成員的目標檔已存在即整體拒絕、零寫入、exit 非 0，訊息列出全部衝突路徑 |
| `--dry-run` | 列出每個成員的 `version` 變更，不寫入 |
| 提交 | 整個子樹的新檔與舊檔刪除為單一隔離提交 |
| 中途寫入失敗 | exit 1，輸出已寫入的檔案集合（不自動回滾） |
| 已在目標版本 | 印 `[INFO]`，exit 0，不寫入 |

不取配號鎖：migrate 不發新 ID，唯一的寫入衝突是同 ID 檔已存在，由 preflight 擋下。

## 搬移時重算解鎖

每個搬移成員若 `status` 為 `blocked` 且 `blockedBy` 非空，搬移時重新判定前驅（前驅搬到其他版本目錄也查得到）。

| 前驅狀態 | 結果 |
| --- | --- |
| 全部 `completed`／`closed` | 改為 `pending`，印 `[解鎖] <票號>：前驅皆已結案，blocked → pending` |
| 任一未結案 | 維持 `blocked` |
| 任一查不到 | 維持 `blocked`，印出查不到的票號 |

`blockedBy` 為空的 `blocked` 票不處理。`--dry-run` 在成員清單之後，對將解鎖的票各印一行 `<票號>: blocked → pending`。

## 目標檔衝突

目標版本目錄已有同 ID 票檔時整體拒絕，不改號、不覆寫。`--force-overwrite` 與 `--reserve-id` 已無作用（使用時 stderr 提示，不中斷，既有腳本照常執行）。

## 備份機制

預設情況下，遷移前會自動備份每個成員票檔：

- 備份位置：`.claude/migration-backups/{timestamp}/`
- 支援 `--no-backup` 停用備份

## Flag 說明

| Flag            | 說明                               |
| --------------- | ---------------------------------- |
| `--config FILE` | 批量遷移配置檔案（.yaml 或 .json） |
| `--version VER` | 指定版本（預設自動偵測）           |
| `--dry-run`     | 預覽遷移結果，不實際執行           |
| `--backup`      | 遷移前備份（預設啟用）             |
| `--no-backup`   | 停用備份                           |
| `--reserve-id ID` | 已無作用（保留相容），使用時 stderr 提示 |
| `--force-overwrite` | 已無作用（保留相容），使用時 stderr 提示 |
| `--allow-scope-blocker` | 明示放行帶 `scope_blocker` 的票搬移；預設拒絕 |

### scope_blocker 拒絕

來源票 frontmatter 的 `scope_blocker` 有值（凍結範圍內的必要票）時，單張與批次模式預設拒絕搬移：印票號與 scope_blocker 理由，exit 1。`--dry-run` 同樣列出被擋的票。批次中被擋的票計為失敗，其餘票照常搬移。有子孫的票只檢查根票。確認要搬出凍結範圍時加 `--allow-scope-blocker`。
