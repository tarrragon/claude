# .claude 配置同步機制使用指引

本文件說明 `.claude/` 框架配置與中央獨立 repo 之間的雙向同步機制，涵蓋 pull/push 使用時機、base SHA 與三方合併的關係、full overlay fallback 風險與處理、以及 preserve 清單維護時機。

> **核心理念**：同步是「雙向有狀態」操作而非「單向覆蓋」。理解 base SHA 與三方合併的關係，才能在本地演化與上游更新之間安全收斂，避免靜默覆蓋、孤兒複製與誤刪。
>
> **適用對象**：任何需要 pull/push `.claude/` 框架配置的角色（PM 與代理人）。本指引為框架共用資產，內容不綁定特定專案類型。

---

## 1. 同步系統概觀

| 項目 | 說明 |
|------|------|
| 中央 repo | `https://github.com/tarrragon/claude.git`（所有採用此框架的專案共享的單一上游） |
| 同步範圍 | 本專案 `.claude/` 目錄全部檔案（hook、agent、規則、方法論、skill、project-templates） |
| 不覆蓋 | 倉庫根目錄 `CLAUDE.md`（保留各專案特定配置） |
| pull 指令 | `/sync-pull`（從中央 repo 拉取最新配置到本專案） |
| push 指令 | `/sync-push`（只由框架主控方在發版時執行，推送 `.claude/` 並打 `v<版號>` tag；角色判定見 `.claude/skills/framework-issue/references/escalation-flow.md`〈角色：主控方與 consumer〉） |
| 狀態檔 | `.claude/sync-base.json`（進 git：`last_synced_base_sha` 與 `pinned_version`）；`.claude/.sync-state.json`（本機：上次 push hash、版本、time，與衝突輪的 pending base） |
| preserve 清單 | `.claude/sync-preserve.yaml`（列入 sync-preserve 的本地特化，pull 時原地保留不被覆蓋或刪除；定義見〈本地特化的定義〉） |

**Why（為何是雙向有狀態）**：中央 repo 是多專案共享的框架來源。主控方在本地演化框架後發版推送；consumer 端則可能保有本地特化（見 preserve 清單），同時中央 repo 持續有新版發佈。雙向同步必須以「上次同步點」（base SHA）為基準做三方合併，才能區分「本地新增」與「上游新增」。

**Consequence（不理解的代價）**：把同步當成單向覆蓋會在兩個方向都出錯——pull 時用上游舊版蓋掉本地演化，push 時用本地版蓋掉上游其他專案的貢獻。

**Action**：執行任何 pull/push 前，先確認 `sync-base.json` 的 `last_synced_base_sha` 狀態（見 §3），再依 §2 判斷該 pull 還是 push。

### 本地特化的定義

本節是框架內「本地特化」一詞的權威定義，其他文件與腳本輸出引用本節，不另下定義。

**本地特化**：本專案在 `.claude/` 內、相對上次同步基準點（base SHA）所做的變更，分兩種形態：

| 形態 | 判定 | 例 |
|------|------|-----|
| 新增 | 檔案在本地存在，base 中不存在 | 專案自建的代理人、專案特有的 hook |
| 修改 | 檔案在 base 中存在，本專案的 commit 改過它（單一檔的判定：本地內容與 base 版本不同） | 本專案對上游 hook 的調整 |

**與 sync-preserve 的關係**：`sync-preserve.yaml` 是保護機制，不是定義。列進清單的部分稱「列入 sync-preserve 的本地特化」，pull 時原地保留；沒列進清單的本地特化，三方合併時仍會收到上游改動（雙方都改的部分以衝突呈現），全量 overlay 時會被覆蓋或轉存。

**本定義只描述狀態，不決定是否合法**：consumer 不修改 `.claude/` 的通用內容（規範見 `.claude/README.md`）。修改通用內容即使符合「修改」形態，仍屬違反規範；pull 後由 `framework-update-adaptation` skill 的第 1 類「本地特化被覆寫」處理。

### 框架外維護的 skill

部分 skill 的主要維護位置不在框架主控方的 repo，例如寫作類 skill（compositional-writing、multi-round-review）主要在作者另一個寫作用 repo 維護。框架主控方也可能為框架需要調整它們（例如為推送檢查補 marker）。

| 項目 | 說明 |
|------|------|
| 交換管道 | 兩邊都經 skill 發佈庫交換內容，不直接互相複製檔案 |
| 主要修改位置 | 內容修改以主要維護位置為準；框架端只做框架需要的調整 |
| 收入框架 | 發版前以 `skill-sync pull` 對照發佈庫，發佈庫領先的版本先收入 |
| 框架端改動 | 推送到發佈庫後，通知主要維護位置收入；兩邊都改過時先合併再推送 |

**Why**：這類 skill 在兩個位置都可能被修改。沒有單一交換管道時，任一邊直接覆蓋另一邊會靜默丟失對方的改動。

**Action**：依知識載體地圖判定某段內容屬「寫作方法 → skills/」時，先確認該 skill 是否屬框架外維護；若是，改動依上表流程進行，不只改框架端。

---

## 2. pull vs push 使用時機

**核心原則：本地演化超前於中央 repo 時不應 pull。主控方在發版時 push；consumer 不應出現演化超前，發現本地有框架修改時先回報 issue。**

| 情境 | 該執行 | 理由 |
|------|--------|------|
| 新 clone 專案、本地 `.claude/` 為空或過舊 | `/sync-pull` | 取得中央 repo 最新框架基線 |
| 中央 repo 有新發佈的版本，本地未改框架 | `/sync-pull` | 拉取上游新增，本地無演化可覆蓋 |
| 主控方剛修訂規則 / 新增 hook / 重組 skill（演化超前） | 發版時 `/sync-push` | 依版本規劃發版，避免下次 pull 被舊版回灌 |
| consumer 本地有框架修改 | 回報 framework issue，不 `/sync-push`；本專案宣告為開發上游的 skill 改以 `skill-sync push` 送進發佈庫（escalation-flow〈例外：skill 開發上游〉） | consumer 沒有推送通道；修改由主控方在下一版納入，之後以 `/sync-pull` 回到上游版本 |

**Why（演化超前不該 pull）**：若本地框架已超前但執行 pull，中央 repo 的舊版會被當成「上游狀態」帶入；在 full overlay fallback 下（見 §4）甚至直接覆蓋本地演化，使剛完成的框架改善消失。

**Consequence**：把「演化超前」誤判為「需要更新」而 pull，會讓本地辛苦累積的框架改善被上游舊版靜默回灌，且難以察覺（diff 反向，像是「退版」）。

**Action**：判斷方向前先問「我這次改過 `.claude/` 嗎？」改過 → 預設 push；沒改過且想取得他人更新 → pull。不確定時用 `git log --oneline` 對照本地 `.claude/` 最近 commit 與 `.sync-state.json` 的 `last_push_time`。

---

## 3. base SHA 與三方合併 vs full overlay

`sync-base.json` 的 `last_synced_base_sha` 是同步機制的關鍵狀態，決定 pull 走「安全的三方合併」還是「危險的 full overlay fallback」。它進 git、跟著 commit 走，所以新 clone 與 linked worktree 也讀得到。`sync-base.json` 沒有這個欄位時，腳本回退讀舊位置 `.sync-state.json`，下一次成功的 pull 或 push 把它移進 `sync-base.json`。

### 3.1 兩條路徑的判定

| `last_synced_base_sha` 狀態 | pull 走的路徑 | 安全性 |
|---------------------------|--------------|--------|
| 存在且該 commit 在上游 clone 可達 | 三方合併（base / local / remote 逐檔 merge） | 安全：保留本地與上游各自的新增 |
| 缺失（`None`）或不可達 | full overlay fallback（全量覆蓋 + stale 清理） | 危險：本地修改可能被靜默覆蓋（見 §4） |

判定邏輯（`sync-claude-pull.py` 的 `should_use_full_overlay`）：base SHA 為 `None` 或不可達時回傳 `True`，退化為全量 overlay。

### 3.2 base SHA 如何初始化

| 情境 | base SHA 狀態 | 說明 |
|------|-------------|------|
| 從未成功 pull 過（只 push 過） | 可能缺失 | 只有 push 記錄（`last_push_hash`）不會寫入 `last_synced_base_sha`；首次 pull 仍會退化 full overlay |
| 成功完成一次 pull | 寫入 | pull 成功後將本次同步點寫入 `last_synced_base_sha`，下次 pull 即可三方合併 |
| 上游 force-push 使原 base commit 不可達 | 變為不可達 | base SHA 雖在但 clone 取不到該 commit，退化 full overlay |

**Why（為何首次 pull 必退化）**：三方合併需要「上次同步點」作為共同祖先。本地只有 push 記錄而無 pull 記錄時，沒有可用的共同祖先，機制只能退化為全量 overlay。

**Consequence**：誤以為「機制有三方合併就一定安全」，在 base SHA 缺失時執行 pull，三方合併形同未啟用，full overlay 的三類風險（§4）全數暴露。

**Action**：pull 前先檢視 `sync-base.json`（或舊位置 `.sync-state.json`）是否含 `last_synced_base_sha`。缺失時，預期本次走 full overlay，務必先完成 §4 的前置確認（git status 乾淨 + 覆蓋預覽）再執行。

---

## 4. full overlay fallback 風險與處理

當 base SHA 缺失或不可達，pull 退化為 full overlay fallback。此路徑有三類風險，執行前必須知情。

### 4.1 三類風險

| 風險 | 成因 | 後果 |
|------|------|------|
| 本地修改靜默覆蓋 | 全量 `copy` 上游檔案到本地，無逐檔 merge | 本地未 push 的演化被上游版本蓋掉 |
| 孤兒複製 | 上游殘留「本地已遷移走的舊位置檔案」被複製進來 | 同一邏輯檔案在新舊兩處並存（例：扁平層與 skill 自包含層同名） |
| stale 誤刪 | stale 清理掃描「本地有 + 上游無 + 不在 preserve」的檔案 | 本專案特有防護若未登錄 preserve，可能被刪除 |

### 4.2 既有防護（已內建於機制）

| 防護 | 行為 |
|------|------|
| stale 清理 git 追蹤感知 | 本地獨有且受 git 追蹤的檔案**不靜默刪除**，改移至 `.sync-conflicts/`（需手動取回） |
| full overlay 覆蓋預覽 | full overlay 路徑提供 will-overwrite / will-delete 清單供確認 |
| pull 前覆蓋確認 | `/sync-pull` 流程強制以 AskUserQuestion 顯示即將覆蓋內容，知情同意後才執行 |

### 4.3 安全處理流程

1. **pull 前**：確認 `git status` 工作區乾淨（本地未提交變更先 commit 或 stash），避免覆蓋遺失。
2. **pull 前**：檢視 `sync-base.json` 的 `last_synced_base_sha`；缺失即預期 full overlay，提高警覺。
3. **執行時**：詳閱覆蓋預覽（will-overwrite / will-delete）與 AskUserQuestion 清單，逐項確認非預期覆蓋。
4. **pull 後**：執行 `git diff` 比對本次同步引入的變更；特別檢查是否有孤兒複製（新舊位置同名檔案並存）與非預期刪除。
5. **發現本地演化被覆蓋**：主控方以發版推送使本地成為新 base，而非反覆 pull；consumer 把被覆蓋的修改內容回報 framework issue，不推送。

**Why（為何 pull 後必比對）**：full overlay 的覆蓋與刪除即使有預覽，仍可能在大量檔案中夾帶非預期變更；`git diff` 是最後一道人工防線。

**Consequence**：略過 pull 後比對，孤兒複製與靜默覆蓋會進入工作區並可能被一起 commit，污染後續 diff 責任歸屬，回溯成本高。

**Action**：將「pull 後 `git diff` 比對」固化為流程步驟，發現異常立即處理（孤兒清理 / 從 `.sync-conflicts/` 取回 / 改 push）。

---

## 5. sync-preserve.yaml 維護時機

`.claude/sync-preserve.yaml` 的 `preserve` 清單列出要在 pull 時原地保留、不被覆蓋或刪除的本地特化（定義見 §1〈本地特化的定義〉）。

### 5.1 何時登錄

| 觸發時機 | 動作 |
|---------|------|
| 新增本專案特有防護（hook / 其 test） | 同步在 `preserve` 登錄該檔相對 `.claude/` 的路徑 |
| 新增待收錄的 error-pattern | 登錄該檔；去處判定與等待收錄期間的處置見 §5.3 |
| 新增本地特化的 runtime state 或 local-only 設定 | 登錄以免 full overlay 時被 stale 清理移除 |
| 移除某項本地特化 | 同步從 `preserve` 移除該項，保持清單與現實一致 |

### 5.2 哪些該登錄

| 類別 | 是否登錄 | 範例性質 |
|------|---------|---------|
| 本專案獨有、中央 repo 沒有的防護檔 | 登錄 | 專案特有 hook 及其 test、待收錄的 error-pattern（§5.3） |
| 中央 repo 共有的框架檔 | 不登錄 | 共用 hook、共用規則（由同步機制正常管理） |
| 本地 runtime state / local-only 設定 | 登錄 | 不應被上游覆蓋的本地狀態檔 |

**Why（為何需手動登錄）**：stale 清理無法自動判斷「本地獨有檔案」是「該保留的特化」還是「該清掉的殘留」。preserve 清單是人工提供的「保留意圖」。

**Consequence**：本專案持續新增特有防護卻忘記登錄 preserve，在 full overlay 的 stale 清理時這些防護會被移至 `.sync-conflicts/` 甚至刪除（git 追蹤感知防護是安全網，但 preserve 原地保留才是正解）。

**Action**：將「新增本專案特有防護時同步登錄 preserve」綁定為提交前檢查項。git 追蹤感知（§4.2）是兜底，不可取代主動登錄——依賴兜底會讓特化檔反覆進 `.sync-conflicts/` 需手動取回。

### 5.3 consumer 的 error-pattern：去處與等待收錄期間

框架不設 consumer 專屬的 error-pattern 區。consumer 寫下一則教訓時，先以捕獲時分流的判別問句決定去處（`.claude/pm-rules/pm-quality-baseline.md` 規則 7）：「另一個專案的 session 讀到這則 pattern，能用嗎」。

| 判定 | 去處 |
|------|------|
| 不可攜：只對本專案成立 | 本專案 `docs/`，不放進 `.claude/` |
| 可攜：替換專案名後仍成立 | 本地先以 `/error-pattern add` 建立，再開 framework issue 請主控方收錄進中央 repo |

可攜的 pattern 從本地建立到中央 repo 收錄之前，涉及三樣東西。preserve 是整檔粒度，只能保護第一樣：

| 對象 | 性質 | 等待收錄期間的處置 | 全量 overlay 吃掉後的恢復 |
|------|------|-----------------|----------------------|
| pattern 檔 | 一級資料 | 登錄 `preserve` | 不會被吃掉 |
| `error-patterns/README.md` 索引列 | 衍生值，由檔案推導（`/error-pattern add` 會自動補寫） | 照常由工具寫入 | 執行 `uv run .claude/skills/error-pattern/lib/readme_index.py sync --write` 重建 |
| `error-patterns/_project-registry.yaml` 本專案代號列 | 一級資料；配號工具以它辨識專案，未登錄即報錯 | 本地先寫入，同一列附在收錄請求中 | 依收錄請求中的原文重寫該列 |

**Why**：索引列與代號列都在中央 repo 共有的檔案裡。preserve 整檔保留這兩個檔，會擋住上游對它們的全部更新，所以等待收錄期間只能接受「被吃掉後恢復」。

**Consequence**：不知道恢復步驟時，全量 overlay 之後索引一致性檢查報缺索引，配號工具報專案未登錄，看起來像框架壞了。中央 repo 收錄前每次全量 overlay 都會再發生一次。

**Action**：收錄請求附上 pattern 全文、索引列、代號列三樣原文，請主控方原樣收錄；字面相同時，下次 sync-pull 的三方合併會乾淨帶回。代號列只有一行，又是本專案所有後續配號的前提，請主控方優先收錄。收錄後從 `preserve` 移除該 pattern 檔（§5.1 第 3 列）。

---

## 6. 全域覆蓋層（`~/.claude/`）的正規流程

**核心原則：全域 skills 目錄（`~/.claude/skills/`）維持空置，不放置任何有 project 版的 skill。**

Claude Code 的 skill 解析為同名覆蓋，且 `~/.claude/skills/`（personal）優先於 `<project>/.claude/skills/`（project）。personal 層不在本文件描述的任何同步邊上——它既不參與 §3 的三方合併，也不受 §5 的 preserve 清單管轄，其變更無版本控制、無審查、無痕跡。

### 6.1 禁止的路徑

**禁止從任一單一專案 `rsync` 或 `cp` 至 `~/.claude/skills/`。**

**Why**：personal 層對全部專案生效。把某個專案的 skill 複製上去，等於用該專案的版本無差別覆蓋所有專案的對應 skill。若各專案的版本是分支關係而非線性關係（實務上常見），其他專案的獨有內容會在覆蓋後失效。

**Consequence**：受害專案的檔案完好、內容無誤、git 歷史無任何變更紀錄，唯一的變化是它不再被載入。操作者所屬的專案一切正常（覆寫來源就是它），故無人回報異常，損害可長期潛伏。實證見 `.claude/error-patterns/architecture/ARCH-BAL-008-shared-override-layer-silently-deletes-peer-customization.md`。

**Action**：發現專案版 skill 未生效時，正確處置是**移除 personal 層的同名副本**讓 project 版自然載入，而非把 project 版複製到 personal。移除的成本近零且可逆（還原為一行 `cp -r`），複製則會擴散至全部專案。

### 6.2 確有跨專案共用需求時

唯一正規路徑為 canonical 中轉：

| 步驟 | 動作 | 理由 |
|------|------|------|
| 1 | 於主控方完成內容修改並 commit（consumer 改為回報 framework issue） | 變更進入版本控制，可追溯可回退 |
| 2 | 主控方發版時執行 `/sync-push` 推送至 `claude.git` | 內容入庫成為新的 base，其他專案可見 |
| 3 | 各專案各自執行 `/sync-pull` | 走 §3 的三方合併，保留各專案本地新增而非覆蓋 |

三方合併與直接複製的差別是決定性的：三方合併能同時保留上游新增與本地新增，直接複製只能保留單方。跨專案收斂必須走前者。

### 6.3 判別提問

寫入任何位置前先問：**「這個位置，有幾個東西會讀它？」**

答案大於 1 時，寫入行為的性質從「修改」變為「發佈」，須套用發佈的審查標準——確認全部下游消費者、比對內容是包含關係還是分支關係、走版本控制路徑——而非修改的隨手標準。

判斷包含或分支不可用版本號比大小。以內容特徵字串雙向交叉檢查：`grep -c <來源獨有特徵> <目標>` 與反向各一次，兩次都命中才是包含關係，否則為分支。

### 6.4 生效時機

Claude Code 於 session 啟動時載入 skill 註冊表並快取路徑與內容。對 `~/.claude/skills/` 或 `<project>/.claude/skills/` 的檔案系統變更，在當前 session 內不生效——同一 session 中呼叫 skill 仍會回報變更前的 Base directory 並送出變更前的內容，即使該目錄已被刪除。

**Consequence**：在同一 session 內驗證 skill 檔案變更的結果會得到假陰性，看起來像變更失敗。反向亦然——剛複製上去的內容不會立即生效，故覆蓋造成的損害從受害專案的下一個 session 才開始顯現，與操作時點分離，使歸因更加困難。

**Action**：skill 檔案變更後的驗證須在新 session 執行，以 Skill tool 回報的 Base directory 為判準。同 session 內只能用 `test -d` / `ls` 等檔案系統指令確認變更已落盤，不可用 Skill tool 的回報作為驗證依據。

---

## 檢查清單

執行 sync 前後對照：

- [ ] 方向判斷：本次改過 `.claude/` 嗎？改過預設 push，沒改且要更新才 pull（§2）
- [ ] pull 前：`git status` 工作區乾淨，未提交變更已 commit / stash（§4.3）
- [ ] pull 前：已檢視 `sync-base.json` 的 `last_synced_base_sha`，缺失即預期 full overlay（§3.2）
- [ ] pull 執行時：已詳閱覆蓋預覽與 AskUserQuestion 確認清單（§4.2）
- [ ] pull 後：已 `git diff` 比對，確認無孤兒複製與非預期刪除（§4.3）
- [ ] 新增本專案特有防護時，已同步登錄 `sync-preserve.yaml`（§5）
- [ ] 未以 `rsync` / `cp` 寫入 `~/.claude/skills/`；跨專案共用改走 canonical 中轉（§6.1、§6.2）
- [ ] skill 檔案變更後的驗證安排在新 session，未以同 session 的 Skill tool 回報作為判準（§6.4）

---

## 相關文件

- `.claude/scripts/sync-claude-pull.py` — pull 實作（三方合併、full overlay fallback、stale 清理）
- `.claude/scripts/sync-claude-push.py` — push 實作（結構感知遞迴覆蓋 hook 目錄）
- `.claude/sync-preserve.yaml` — preserve 清單
- `.claude/commands/sync-pull.md` / `.claude/commands/sync-push.md` — 指令入口
- `.claude/references/framework-asset-separation.md` — 框架資產 vs 專案產物分離原則（含 hook 雙層架構歸屬規則）
- `.claude/error-patterns/architecture/ARCH-BAL-008-shared-override-layer-silently-deletes-peer-customization.md` — §6 的實證案例

---

**Last Updated**: 2026-12-04
**Version**: 1.5.0 — §1 新增〈框架外維護的 skill〉：主要維護位置在框架外的 skill（如寫作類）經 skill 發佈庫交換、發版前 `skill-sync pull` 收入、框架端改動推送後通知主要維護位置；作為 knowledge-carrier-allocation 方法論〈相關文件〉寫作類 skill 上游位置的引用目標。
**Version**: 1.4.0 — §5 新增 5.3〈consumer 的 error-pattern：去處與等待收錄期間〉：不設 consumer 專屬區，依捕獲時分流決定去處；可攜者經 framework issue 收錄，等待期間 pattern 檔登錄 preserve，索引列與代號列在全量 overlay 後的恢復步驟。§5.1、§5.2 的「專案特有 error-pattern」改為「待收錄的 error-pattern」。
**Version**: 1.3.0 — §1 新增〈本地特化的定義〉，為框架內「本地特化」的權威定義：相對 base 的新增或修改兩種形態；sync-preserve 是保護機制，列入者稱「列入 sync-preserve 的本地特化」；定義只描述狀態，不使修改通用內容合法。§1 preserve 清單列與 §5 首句改為引用本定義。
**Version**: 1.2.0 — push 改為只由主控方在發版時執行：§1 push 指令列與 Why、§2 使用時機表（consumer 本地有框架修改改為回報 issue）、§4.3 第 5 步、§6.2 canonical 中轉兩步同步改寫。角色判定路由 escalation-flow〈角色：主控方與 consumer〉。
**Version**: 1.1.0 — 新增 §6 全域覆蓋層（`~/.claude/`）正規流程：禁止單一專案 rsync 至全域、canonical 中轉三步、消費者數判別提問、包含或分支的雙向 grep 判定、session 快取導致的生效時機落差；檢查清單補 2 項
**Version**: 1.0.0 — 初版：pull/push 時機、base SHA 與三方合併、full overlay fallback 風險與處理、preserve 維護時機
