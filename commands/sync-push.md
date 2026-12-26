---
description: 推送 .claude 配置到獨立 repo (https://github.com/tarrragon/claude.git)
---

# 同步推送 .claude 配置到獨立 Repo

請執行以下流程，將本地 .claude 配置推送到獨立 repo 供其他專案使用。

## 推送內容

- `.claude/` 目錄所有檔案（Hook、Agent、方法論、規則、project-templates）

## 不推送內容

- 根目錄 `CLAUDE.md`（專案特定，不同步）

## 推送者角色檢查

腳本在推送前（含 `--dry-run`）讀專案根目錄 `CLAUDE.md`，判定推送者角色並印出（角色定義見 `.claude/skills/framework-issue/references/escalation-flow.md`〈角色：主控方與 consumer〉）：

- `master`：`CLAUDE.md` 第一行是 `<!-- claude-framework-role: master -->`（常數 `MASTER_ROLE_MARKER`，定義在 `.claude/lib/framework_role.py`），照常進行。這行標記供工具判定角色；內文的散文宣告不決定角色。
- `consumer`：第一行不是該標記。exit 1，不 clone、不建 commit、不打 tag。
- `unknown`：`CLAUDE.md` 缺檔或不是 UTF-8。fail-closed，同樣 exit 1。

被拒時的處置（拒絕說明印在 stderr）：

- 確為主控方但第一行缺標記：判定行會提示缺標記，加上標記後重跑。
- `unknown`：確認 `CLAUDE.md` 存在且為 UTF-8 後重跑。
- consumer：回報框架問題走 framework-issue（建 issue 或 observe 附加既有 issue，附 `.claude/VERSION`）；宣告為某 skill 開發上游的 consumer 改用 `skill-sync push`。

dry-run 在非主控方只印判定與「正式推送會被擋」，exit 1，不連線發佈庫。

## 檢查清單

1. **發版前置：更新版號與變更紀錄**
   - 更新 `.claude/CHANGELOG.md`（腳本不產生條目，遠端內容即本地檔）
   - 更新 `.claude/VERSION` 為新版號，須數值上高於遠端 VERSION，且遠端不得已有 `v<版號>` tag；否則腳本 exit 1 拒絕推送
   - 例外：帶 `--clean` 且版號等於遠端時，視為同版號清理推送，只接受僅含刪除的內容，完成後把同名 tag 移到新 commit；遠端 tag 不指向遠端 main HEAD、或內容含新增或修改時 exit 1。移動 tag 以 force-with-lease 推送，屬 force push，依 CLAUDE.md〈常駐操作授權〉執行前須逐次取得用戶確認
   - 推送前先跑 `uv run --no-project ./.claude/scripts/sync-claude-push.py --dry-run`，看〈--clean 刪除預覽〉段決定首次推送是否帶 `--clean`
   - dry-run 與正式推送在 clone 後都會比對 `.claude/sync-base.json` 的 base 與 canonical HEAD，不阻擋推送：
     - canonical 在上次同步後前進：印 `[WARNING]` 與前進的 commit 數。推送會以本地內容覆蓋同路徑檔案，把他方的修改蓋回，先 `/sync-pull` 收入再推送。
     - base 不在 canonical 歷史中：印 `[WARNING]`。
     - 讀不到 base：印 `[INFO]` 說明原因，照常推送。
   - dry-run 另列出本地尚未推送的 `.claude/` commit 數（錨點為最後一次寫入 `.claude/sync-base.json` 的 commit）。不為 0 代表 consumer 尚未取得這些變更；只列出，不阻擋。`/version-release check` 也會列出同一個數字。
   - 推送前 rule8 檢查：待推送內容含未豁免的專案 ticket ID，或掃描失敗、有檔案無法讀取（非 UTF-8）時，正式推送 exit 1，遠端不寫入；dry-run 會印「正式推送會被擋」。處置是移除、改寫該 ID，或依規則 8 加 marker。確認需照常推送時帶 `--rule8-override "<理由>"`，理由寫進推送 commit 訊息的 body；例行推送不帶此旗標。專案路徑軌只提示，不擋。

2. **確認變更已提交到主專案**
   - 檢查 `.claude` 是否已提交（含上一步的 VERSION 與 CHANGELOG）
   - 確保提交訊息清楚描述變更內容

3. **執行推送腳本**（推送版號 = 本地 `.claude/VERSION`，腳本不遞增、不回寫）
   - 自動分析模式（推薦）：腳本自動分析 .claude/ 相關 commit 生成 commit 訊息（僅作訊息，與版號無關）
     ```bash
     uv run --no-project ./.claude/scripts/sync-claude-push.py --expect-head <dry-run 印出的預覽 commit> --clean   # 或 --no-clean
     ```
   - 手動訊息模式：用戶指定 commit 訊息（覆蓋自動生成）
     ```bash
     uv run --no-project ./.claude/scripts/sync-claude-push.py "提交訊息" --expect-head <預覽 commit> --clean   # 或 --no-clean
     ```
   - `--expect-head`（選用，建議帶）：要推送的 commit 與 dry-run 預覽的 commit 不一致時，在 clone 前以 1 結束並列出差異 commit，避免查證後他方合入的內容一併推出
   - `--clean`／`--no-clean`：偵測到真孤兒（本地已刪除、遠端仍有）而兩者都沒帶時，推送前以 1 結束；要一併刪除遠端孤兒帶 `--clean`，只推送不刪除帶 `--no-clean`。沒有真孤兒時兩者都可省略

4. **驗證推送結果**
   - 確認腳本輸出最後出現「成功推送 .claude 到獨立 repo！」訊息
   - 確認輸出含「已打並推送版本 tag v<版號>」（tag 失敗時腳本 exit 非 0，須補推 tag）
   - 確認腳本輸出包含 `To https://github.com/tarrragon/claude.git` 推送記錄
   - 注意：腳本使用臨時目錄操作，主專案沒有 `claude-shared` remote，**禁止**執行 `git fetch claude-shared`

5. **commit 同步基準點**
   - 推送成功後腳本把遠端 HEAD 寫進 `.claude/sync-base.json`（進版控），以 `git add .claude/sync-base.json` 後 commit
   - 不 commit 時，下一次 `/sync-pull` 的未提交變更檢查會擋下（exit 1），新 clone 與其他 worktree 也讀不到新基準點

## 自動 commit 訊息生成

腳本在無參數時會自動：
1. 取得遠端 repo 上次推送的時間戳
2. 收集主專案中該時間之後所有涉及 `.claude/` 的 commit
3. 按 conventional commit 類型分類（feat/fix/refactor/docs 等）
4. 過濾專案特定資訊（Ticket ID、版本號、Wave 編號）
5. 生成結構化摘要作為 commit 訊息（版號不由此推算）

## commit 訊息規範

獨立 repo 是跨專案通用框架，commit 訊息必須聚焦框架功能性變化：

| 正確 | 錯誤 |
|------|------|
| 新增 Hook 完整性檢查 | 完成 <ticket-id> Hook 重構 |
| 修正規則檔案路徑偵測 | v0.2.0 修復 |
| 重構規則系統為分層架構 | Wave 5 重構成果 |

## skill / hook 遷移後須跑 --clean 傳播刪除（防復發）

**Why**：`clean_stale_files`（刪除傳播）是 `--clean` opt-in 模式（預設不啟用）。將扁平 `hooks/*.py` 重組為 skill 自包含 `skills/*/hooks/`、或刪除任何 tracked 檔後，若後續 push 未帶 `--clean`，遠端會殘留舊路徑的孤兒，與新結構分叉，每次 full overlay sync 都複製孤兒。

**Consequence**：孤兒長期累積（一次實測遠端殘留 755 孤兒，含 632 MagicMock 測試垃圾 + 28 遷移 hooks），且 full overlay 路徑的下游專案會反覆收到應已刪除的檔。

**Action**：

| 觸發情境 | 必要動作 |
|---------|---------|
| skill 遷移（扁平 hooks → skills/*/hooks/） | 遷移 commit 後跑一次 `sync-push --clean` 傳播刪除 |
| 刪除任何 tracked `.claude/` 檔 | 該批刪除 push 時帶 `--clean` |
| runtime state / worktree gitlink 殘留（should_exclude 保護範圍外） | `--clean` 不涵蓋，需手動 clone + `git rm` + push |

## 無實質變更時自動跳過推送

腳本在無 `--force`／`--clean`／手動 commit 訊息時，會先比對「當前 `.claude/` 內容指紋」與「上次推送時的內容指紋」，並檢查上次推送後是否有新的 `.claude/` commit：

- 兩者皆無變化（含僅有 `VERSION` 記帳 commit）→ 印出「無實質變更可推送」並 `exit 0`，不推送、不打 tag。
- 有其他實質變更 → 進入發版閘門（版號遞增、tag 不存在檢查），通過後推送並打 tag。
- 帶 `--force`、`--clean` 或手動指定 commit 訊息時，一律跳過此檢查直接進入推送流程。

## 注意事項

- 確保變更已在本專案充分測試
- 根目錄 CLAUDE.md 不會被推送（專案特定配置）
- 版號由本地 `.claude/VERSION` 決定，腳本不推算也不回寫；發版流程見 `docs/roadmap.md` §5
