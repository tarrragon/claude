# Sync 排除清單分類規範

本文件定義 `.claude/scripts/sync-claude-push.py` 與 `.claude/scripts/sync-claude-pull.py` 排除清單的四類分類規範，以及框架新增機制時的評估流程。

> **Why**：dispatch-active.json 和 hook-state/ 曾被同步到其他專案，暴露「框架新增機制時無 sync 評估強制點」的結構性缺口。
> **Consequence**：不對稱的排除（push 排但 pull 不排，或反之）會導致 runtime state 被誤推到公開 repo、settings.local.json 被遠端覆蓋。
> **Action**：新增任何 runtime state / local settings / session log 機制時，必須依本文件 checklist 對兩端腳本同步更新。

---

## 適用範圍

| 對象 | 是否需套用本規範 |
|------|----------------|
| 新增 Hook 產生的 runtime state 檔案 | 是 |
| 新增 Skill 產生的本地設定檔 | 是 |
| 新增 PM 追蹤用的 session-bound log | 是 |
| 修改既有機制的檔案輸出路徑 | 是（檢查是否跨類別） |
| `.claude/` 下的靜態規則/方法論檔案 | 否（預設應跨專案同步） |

---

## 五類分類定義

### 類型 A - Runtime state

本 session 執行期狀態，專案特定且會隨時間變動。

| 特徵 | 說明 |
|------|------|
| 生命週期 | 本 session 或本次執行 |
| 跨專案共用 | 不可，會造成狀態污染 |
| 範例 | `dispatch-active.json`、`hook-state/`、`pm-status.json` |

**辨識問題**：這個檔案若同步到另一個專案，會不會被誤認為該專案的狀態？若會，屬類型 A。

### 類型 B - Local-only settings

各專案個別設定，不應跨專案同步。

| 特徵 | 說明 |
|------|------|
| 生命週期 | 跨 session 保留，但專案獨立 |
| 跨專案共用 | 不可，每個專案獨立管理 |
| 範例 | `settings.local.json`、`.sync-state.json` |

**辨識問題**：這個檔案的內容對不同專案是否有不同取值？若是，屬類型 B。

### 類型 C - Session-bound log

本地產生的日誌/交接檔案。

| 特徵 | 說明 |
|------|------|
| 生命週期 | 本 session 或本機歷史 |
| 跨專案共用 | 不可，無跨專案共用價值 |
| 範例 | `hook-logs/`、`handoff/`、`PM_INTERVENTION_REQUIRED`、`ARCHITECTURE_REVIEW_REQUIRED` |

**辨識問題**：這個檔案是 Hook / PM 執行過程中寫出的嗎？若是，屬類型 C。

### 類型 D - 敏感憑證

嚴禁推送至公開 repo 的憑證/密鑰/環境變數。

| 特徵 | 說明 |
|------|------|
| 生命週期 | 不限 |
| 跨專案共用 | 不可，且推送會造成安全事故 |
| 範例 | `.env*`、`credentials.json`、`secrets.*`、`.keys`、私鑰副檔名（`.pem`、`.key` 等） |

**辨識問題**：這個檔案被外人看到會不會造成安全風險？若會，屬類型 D。

### 類型 E - Per-project tracked layer（git tracked 但不跨專案同步）

在專案 git 中 track，但 sync-push/pull 時排除。與 A/B/C 差異：A/B/C 不 git track（在 .gitignore 中）；類型 E 要 git track。

| 特徵 | 說明 |
|------|------|
| 生命週期 | 跨 session 保留，專案 git 正常 track |
| 跨專案共用 | 不可，但檔案留在專案 git history 中 |
| .gitignore | 不加入（與 A/B/C 不同） |
| 範例 | `skills/*/references/project-integration/`（per-project 落地層）；根層 `project-integration/` 同樣受排除，作為專案宣告的放置處（如合併閘門的 `merge-gate.yaml`）與 skill 的每專案狀態（如 `framework-update-adaptation/last-adapted.md`，記錄本專案上次適應到的框架版本） |

類型 E 在 `sync_exclude_manifest.py` 有兩個集合，比對方式不同：

| 集合 | 比對方式 | 成員 |
|------|------|------|
| `PER_PROJECT_PATTERNS` | 路徑任一段同名即排除 | `project-integration`、`.version-release.yaml`（各專案的發版設定）、`sync-preserve.yaml`、`sync-skills.yaml`（consumer 的同步宣告） |
| `PER_PROJECT_ROOT_DIRS` | 只在 `.claude/` 根層排除，`skills/*/plans/` 等巢狀同名目錄照常同步 | `plans`、`analyses`、`migration-backups`（專案的計畫、分析與 ticket 備份） |

兩個集合都不在 `GITIGNORE_EXPECTED`，SessionStart 的 `.gitignore` 檢查不要求忽略它們。防止專案產物被推進框架 repo 靠的是同步排除（push 複製到遠端前以 `should_exclude` 過濾），與 `.gitignore` 無關；專案也可以自行選擇忽略它們。

同步宣告檔是例外，不應忽略：`sync-preserve.yaml`、`sync-skills.yaml` 是人寫的設定，被忽略時只存在建立它的 checkout，新 clone 或 linked worktree 讀不到，pull 的 preserve 保護與 push 的 private 排除都會失效。兩者前版歸類型 B 並要求忽略；`.gitignore` 仍有這兩條時，SessionStart 檢查與 project-init onboard 會列為可移除（判定在 `RETIRED_GITIGNORE_NAMES`、`retired_gitignore_lines()`），移除後把宣告檔 git add。

**skill 的每專案狀態放根層 `project-integration/<skill 名>/`，不放 skill 目錄內**：skill 目錄內的檔案隨 sync 擴散，狀態放那裡會讓各 consumer 共用同一份進度。放根層 `project-integration/` 時沿用既有的雙向排除，不需在 `sync_exclude_manifest.py` 新增名稱。對照：`cc-release-impact-review` 的 `state/last-reviewed.md` 刻意放在 skill 目錄內、隨 sync 共用，因為 Claude Code 版本評估的結論跨專案通用。

**辨識問題**：這個檔案需要留在專案 git 中（便於團隊協作），但不應隨 sync 推到框架 repo？若是，屬類型 E。

---

## sync-skills.yaml — 選擇性 Skill 同步

Consumer 專案可建立 `.claude/sync-skills.yaml` 控制哪些 skills 隨 sync-pull/push 同步。

```yaml
mode: select       # all (default) | select | none
include:           # mode: select 時生效
  - wrap-decision
  - tdd
  - ticket
private:           # 任何 mode 下排除推送
  - my-company-tool
```

| mode | Pull | Push |
|------|------|------|
| `all`（預設，無檔案時） | 拉全部 skills | 推全部（排除 private） |
| `select` | 只拉 `include` 清單 | 只推 `include`（排除 private） |
| `none` | 不拉任何 skill | 不推任何 skill |

`sync-skills.yaml` 本身屬類型 E（PER_PROJECT_PATTERNS）：進專案版控、不跨專案同步。

**專案專用 skill 不推 canonical**：skill 內容寫死本專案的 App、路徑或流程時，維持 `mode: all`，
把該 skill 目錄名列入 `private:`。push 端在複製與 `--clean` 兩條路徑都跳過它；pull 端在 `mode: all`
下不受影響，canonical 沒有該 skill 時本地檔案也不會被動到。驗證方式：以 `copy_filtered_from_staging`
對 `git archive HEAD .claude` 的暫存樹跑一次，確認輸出樹缺該 skill 目錄（`--dry-run` 只列 `--clean`
會刪除的遠端檔，不列複製到遠端的檔案清單，不能用來驗證）。

**限制**：本檔 gitignored，只存在於執行 sync-push 的那份 checkout。新 clone、另一台機器、或在其他
worktree 執行 sync-push 時沒有本檔，`private` 清單不生效，該 skill 會被推出且無警告。

---

## sync-preserve.yaml — 檔案項精確比對、目錄項前綴比對

`sync-preserve.yaml` 的 `preserve:` 清單接受**相對於 `.claude/` 的檔案路徑或目錄路徑**。push、pull
所有比對點共用 `.claude/lib/sync_exclude_manifest.py` 的 `is_preserved`：

- 檔案項：與待處理檔案的相對路徑完全相同才命中。
- 目錄項（含或不含結尾 `/`）：檔案位於該目錄之下即命中，比對以 `<項目>/` 為前綴，`skills/foo` 不會誤命中
  `skills/foobar/`。

```yaml
preserve:
  - skills/my-private-skill/README.md      # 檔案項：只保護這個檔
  - skills/my-private-skill/               # 目錄項：保護整個目錄
```

**Why**：pull 不覆寫、push 不推送的必須是同一組檔案。兩端共用同一判定，目錄項對兩端效果一致：pull 保留
本地內容，push 不把它推上共享框架 repo。

**Consequence**：3.4.0 以前兩端都以精確字串比對，目錄項靜默無效（tarrragon/claude#50）。舊版框架的
consumer 若寫了目錄項，升級後該目錄才開始受保護，pull 不再以上游內容覆寫它。

**Action**：要保護整個目錄時寫目錄項；只想保護個別檔案時逐檔列出，避免目錄內日後新增的檔也被一併保留。

---

## 新增機制時的 4 項 Checklist

新增產生上述任一類型檔案的 Hook / Skill / Script 時，提交前依序完成：

### Checklist 1：分類確認

- [ ] 新檔案屬於五類（A/B/C/D/E）中的哪一類？
- [ ] 若都不符合，該檔案是否真的需要放在 `.claude/`？（考慮改放 `docs/` 或外部路徑）

### Checklist 2：push 端排除

- [ ] `.claude/scripts/sync-claude-push.py` 的 `EXCLUDE_PATTERNS` 已加入新檔案/目錄名稱
- [ ] 注解標註所屬類別（類型 A/B/C/D）
- [ ] 若為目錄層級排除（如 `hook-state`），確認 `should_exclude` 的 `path.parts` 檢查能正確攔截

### Checklist 3：pull 端對稱

- [ ] `.claude/scripts/sync-claude-pull.py` 的 `LOCAL_ONLY` 已加入同名項目
- [ ] 注解標註所屬類別（類型 A/B/C）
- [ ] 確認兩端對稱：push 排除的，pull 也必須排除（避免遠端反向覆蓋）

### Checklist 4：驗證與文件

- [ ] 本地實際產生該檔案後，執行 `sync-claude-push.py` dry-run（或檢查 `copy_filtered` 行為）確認未被包含
- [ ] 若屬類型 B（local-only settings），確認 `sync-preserve.yaml` 機制是否適用
- [ ] 在新增機制的 Hook/Skill 文件中註記該檔案的排除分類

---

## 決策流程

```
新機制產生 .claude/ 下的檔案
         |
         v
Q1: 內容是否隨 session/執行變動？
  +-- 是 --> 類型 A (Runtime state)
  +-- 否 --> Q2

Q2: 內容是否每個專案不同？
  +-- 是 --> 類型 B (Local-only settings)
  +-- 否 --> Q3

Q3: 是 Hook/執行期寫出的 log 嗎？
  +-- 是 --> 類型 C (Session-bound log)
  +-- 否 --> Q4

Q4: 含密鑰/token/憑證嗎？
  +-- 是 --> 類型 D (敏感憑證)
  +-- 否 --> Q5

Q5: 需要留在專案 git 但不跨專案同步嗎？
  +-- 是 --> 類型 E (Per-project tracked layer，不加 .gitignore)
  +-- 否 --> 該檔案可能屬跨專案共用的規則/方法論，不需排除
             （若不確定，回 Q1 重新評估或向 PM 諮詢）
```

---

## 反模式

| 反模式 | 為何違反 | 修正方向 |
|-------|---------|---------|
| 只改 push 端不改 pull 端 | pull 時遠端會覆蓋本地 local-only 檔案 | 兩端必須對稱同步 |
| 新增時不分類僅用 `# 排除 xxx` 注解 | 後人無法判斷歸屬與同步影響 | 明示類型 A/B/C/D 並附理由 |
| 類型 D（憑證）排除用檔名精確匹配 | 變體（`.env.staging`、`secrets_prod.json`）會漏網 | 使用 `EXCLUDE_NAME_PREFIXES` 前綴或副檔名規則 |
| runtime state 放進 `sync-preserve.yaml` | preserve 是 local-only 但可接收遠端更新，與 runtime state 生命週期不符 | runtime state 走 `EXCLUDE_PATTERNS` / `LOCAL_ONLY`，不走 preserve |

---

## 與既有機制的關係

| 機制 | 用途 | 與本規範關係 |
|------|------|------------|
| `EXCLUDE_PATTERNS` (push) | 推送時排除 | 本規範的直接應用目標 |
| `LOCAL_ONLY` (pull) | 拉取時跳過同步 | 本規範的直接應用目標 |
| `sync-preserve.yaml` | 保留本地特化檔案，但接收遠端更新通知 | 類型 B 的子集，用於「可接收更新提示但不自動覆蓋」的檔案 |
| `EXCLUDE_NAME_PREFIXES` (push) | 前綴匹配變體檔名 | 類型 D 的安全網，避免漏排變體 |
| `EXCLUDE_SUFFIXES` (push) | 副檔名匹配 | 類型 D 的安全網（`.pem`、`.key` 等） |
| `required_gitignore_entries()` | `.gitignore` 必要條目：`GITIGNORE_EXPECTED` 推導的條目，加上不屬同步範圍的 `GITIGNORE_EXTRA_ENTRIES`（`coverage/`、`.claude/tool-results/`、`/scratch/`） | SessionStart 的 gitignore 檢查與 `project-init onboard` 都讀這個函式，兩邊不各留清單；類型 A/B/C 新增名稱後兩邊同時要求 |

---

## 相關文件

- `.claude/scripts/sync-claude-push.py` — push 端排除清單實作
- `.claude/scripts/sync-claude-pull.py` — pull 端排除清單實作
- `.claude/references/framework-asset-separation.md` — 框架資產與專案產物分離原則（上位文件）
- `.claude/references/plugin-management.md` — Plugin 安裝前的評估清單（類似評估框架）

---

**Last Updated**: 2026-04-22
**Version**: 1.0.0 — 初版建立，補齊 sync 排除清單的分類規範與新增機制 checklist
**Source**: dispatch-active.json + hook-state 被誤同步事件）
