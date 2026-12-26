# 子命令詳細說明

> 何時讀：需要 `/worktree create` 或 `/worktree status` 的完整參數表、推導規則、成功範例或錯誤情境時。`SKILL.md`〈快速開始〉只給最小指令示範，本檔補齊 CLI 參考細節。**亦由此進入**：`SKILL.md`〈合併前全套件〉把專案宣告格式、跨套件加選、閘門執行細節（結果行、日誌行、重試、回放 ref、結束碼 125）與接行偵測警告的處置送到本檔〈合併前全套件閘門〉下的四個小節。
>
> 同目錄：cc 自動建立 agent worktree 的行為說明在 `agent-isolation-worktree.md`；核心功能、快速開始、使用場景、Hook 整合、常見問題留在 `SKILL.md`。
>
> 溯源：自 `SKILL.md` 的〈子命令詳細說明〉節搬移（v1.4.0）。移出理由是本節屬 CLI 參考手冊性質，只有需要查特定參數或錯誤訊息的讀者才需要，一般讀者用〈快速開始〉的最小範例即可上手。

## create — 建立 Worktree

```bash
/worktree create <ticket-id> [--base <branch>] [--dry-run]
```

### 參數

| 參數 | 類型 | 必填 | 說明 | 範例 |
|------|------|------|------|------|
| `ticket-id` | positional | 是 | Ticket ID | `1.0.0-W9-002.1` <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |
| `--base` | option | 否 | 基礎分支（預設 main） | `--base develop` |
| `--dry-run` | flag | 否 | 只顯示操作，不執行 | `--dry-run` |

### 推導規則

Ticket ID 自動推導為：

| 組件 | 規則 | 範例 |
|------|------|------|
| 分支名稱 | `feat/{ticket-id}` | `feat/1.0.0-W9-002.1` <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |
| Worktree 路徑 | `{parent-dir}/{project-name}-{ticket-id}` | `../ccsession-1.0.0-W9-002.1` <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |

### 成功範例

```bash
$ /worktree create 1.0.0-W9-002.1

正在同步最新 main...
main 無新變更，worktree 已是最新。
正在建立 worktree...
  Ticket: 1.0.0-W9-002.1
  分支:   feat/1.0.0-W9-002.1
  基礎:   main
  路徑:   /path/to/project-1.0.0-W9-002.1

建立成功。

下一步：
  cd /path/to/project-1.0.0-W9-002.1
```

> 建立完成後會確定性執行一次 `git merge main`（issue #77 決議 A）：共享
> `.git` 下 local main 為全機單一事實來源，此步驟消除 base 解析與 worktree
> 可用之間、其他 worktree 併行推進 main 的競態視窗。無新變更時為 no-op；
> 有衝突時會停下並輸出後果與下一步（不自動解），見下方〈錯誤情境〉表最後一列。

### 錯誤情境

| 情境 | 錯誤訊息 | 建議操作 |
|------|---------|---------|
| Ticket ID 格式無效 | `無效的 Ticket ID 格式："my-feature"` | 格式應為 X.X.X-WN-NNN（如：1.0.0-W9-002.1） <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |
| 分支已存在 | `分支已存在：feat/1.0.0-W9-002.1` | `git branch -d feat/1.0.0-W9-002.1` <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |
| Worktree 路徑已存在 | `目錄已存在：../ccsession-1.0.0-W9-002.1` | 使用其他 ticket-id 或刪除目錄 <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |
| base 分支不存在 | `基礎分支不存在：develop` | 確認分支名稱，或省略 --base 使用預設 |
| merge main 衝突（worktree 已建立） | `[阻擋] 合併 main 發生衝突，worktree 需要人工處理才能安全使用。` | `cd` 進 worktree 手動解衝突後精確 `git add <衝突檔>`，再 `GIT_EDITOR=true git merge --continue`（合併進行中 `bare-commit-guard-hook.py` 於 linked worktree 內同樣拒絕裸 `git commit`），或 `git merge --abort` 放棄本次合併 |
| 依賴分支合併衝突（結束碼 1，worktree 已建立） | `[警告] 合併依賴分支失敗：feat/...，請手動處理`，其下列出衝突檔 | 處置同上列；其後的依賴分支不再合併 |
| 合併逾時後殘留鎖檔 | `殘留鎖檔：<路徑>（<n> 位元組）` | 確認沒有 git 程序在執行後再刪除列出的路徑；`refs/heads` 的鎖會擋住其他票的自動提交 |

## status — 查看 Worktree 狀態

```bash
/worktree status [<ticket-id>]
```

### 參數

| 參數 | 類型 | 必填 | 說明 | 範例 |
|------|------|------|------|------|
| `ticket-id` | positional | 否 | 指定查詢特定 Ticket | `1.0.0-W9-002.1` <!-- rule8-exempt: illustration:CLI 參數、分支名與錯誤訊息的 Ticket ID 格式範例 --> |

### 成功範例（無參數，顯示全部）

```bash
$ /worktree status

Worktree 狀態（共 3 個）
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

[主倉庫]
  路徑：   /path/to/project
  分支：   main
  變更：   0 個未 commit

[1.0.0-W9-002.1]
  路徑：   /path/to/project-1.0.0-W9-002.1
  分支：   feat/1.0.0-W9-002.1
  領先：   +3 commits ahead of main
  落後：   -0 commits behind main
  變更：   2 個未 commit

[1.0.0-W9-002.2]
  路徑：   /path/to/project-1.0.0-W9-002.2
  分支：   feat/1.0.0-W9-002.2
  領先：   +1 commits ahead of main
  落後：   -1 commits behind main
  變更：   0 個未 commit
```

### 成功範例（指定 ticket-id）

```bash
$ /worktree status 1.0.0-W9-002.1

[1.0.0-W9-002.1]
  路徑：   /path/to/project-1.0.0-W9-002.1
  分支：   feat/1.0.0-W9-002.1
  領先：   +3 commits ahead of main
  落後：   -0 commits behind main
  變更：   2 個未 commit
```

### 無 Worktree 範例

```bash
$ /worktree status

目前沒有任何 worktree（除主倉庫外）。

建立新的 worktree：
  /worktree create <ticket-id>
```

## merge — 以隔離索引 CAS 合併分支

```bash
/worktree merge <ticket-id>
/worktree merge --branch <分支名>                  # 如 worktree-agent-<id>，不查票狀態
/worktree merge <ticket-id> --pre-acceptance "<理由>"  # 合併前驗收：票未 completed 也合併
/worktree merge --branch <分支名> --ticket <票號>   # 預設訊息附 (<票號>)
/worktree merge --branch <分支名> --message "<訊息>" # 自訂完整合併訊息
```

| 入口 | 行為 |
|------|------|
| `--message` / `-m` | 合併 commit 訊息原文使用（含換行與 Co-Authored-By trailer）；優先於 `--ticket`；省略則用預設訊息 |
| `--ticket` | 預設訊息變為 `Merge branch '<分支>' (<票號>)`；以 `<ticket-id>` 合併時自動帶入該 ID；兩者皆無則維持 `Merge branch '<分支>'`。與 `--branch` 並用時，以該票的 where.files 比對分支改動檔：有漏列時列出檔案與補登命令，查票失敗時印「未比對」警告；兩者都只提示，不阻擋合併、不改變結束碼 |
| `--branch` | 以分支名指定對象，用於萃取不到 ticket ID 的代理人隔離 worktree；有 worktree 則檢查乾淨，不查票狀態（驗證結果印 `Ticket 狀態：未查（--branch 不查票狀態）`）；不帶 `--ticket` 時不比對 where.files，範圍外的改動不會被提示；`<ticket-id>` 與 `--branch` 需擇一 |
| `--pre-acceptance` | 略過「票須 completed」；working tree 仍須乾淨；旗標與理由輸出並追加至 `.claude/logs/worktree-merge.log`；不加旗標維持原要求 |
| 落後 base | 僅提示落後 commit 數，不阻擋；無衝突由三方合併處理，有衝突由 `merge_branch_cas` 中止且 ref 不變 |

所有入口最終都經 `merge_branch_cas`，`pre_merge_check` 掛點語意不變。

前置驗證（Ticket completed、working tree 乾淨）通過後，**直接完成合併**，不再輸出 `git merge` 指令。

票狀態取自 `ticket show <ticket-id> -r` 輸出的 frontmatter `status` 鍵（只認第 0 欄起首的鍵，what／why 等欄位內的 status 字樣不算）。讀不到狀態時不放行：查無票、ticket CLI 不存在／逾時／失敗、frontmatter 無 `status`，都以 `[阻擋] 無法讀取 Ticket <id> 的狀態：<原因>` 結束，exit 1。要在票完成前合併，改用 `--pre-acceptance <理由>`。

| 步驟 | 行為 |
|------|------|
| 計算 | `git merge-tree --write-tree` 對「當下 main 與分支」做三方合併，只寫物件庫，不碰任何 index |
| 空合併守衛 | 合併 tree 等於第一親代 tree 即中止，不寫任何 ref |
| 預檢 | 閘門進場排隊前先呼叫 `precheck_merge_conflict`（同一份試算），有文字衝突即回報並結束，不排隊；取得名額後仍重算，應對排隊期間的新衝突 |
| 衝突 | 有文字衝突即中止，列出衝突檔，HEAD 不變，不留 MERGE_HEAD |
| 提交 | `commit-tree`（親代：舊 main、分支）後，`update-ref refs/heads/main <新> <舊>` CAS |
| HEAD 被並行推進 | CAS 失敗即以新 HEAD 整段重做（重試預算：前 3 次必做，其後累計等待 5 秒內） |
| 同步共用 checkout | 僅對「index 與工作區皆等於舊 HEAD」的檔寫入 index 與工作區；其餘列為「未同步」不動；撞 index.lock 同預算重試；最後輸出三平面核對：只有本批分支自己的檔計入「不一致」，批次中他方的檔不一致時標「他線暫態」另列、不計數（判讀見 multi-session-orchestration shared-resources §1） |

檔案清單全程使用 git 的 NUL 分隔輸出，不經 shell 字詞切分。

### 合併前全套件閘門

`cmd_merge(..., skip_gate_reason=None, gate_runner=None)`：未注入 `pre_merge_check` 時預設掛上 `merge_gate.MergeGate`（範圍判準見 SKILL.md〈合併前全套件〉，重試規則見本檔〈閘門執行細節〉）；`--skip-gate <理由>` 略過並寫日誌。`merge_branch_cas(..., max_retries=N)` 在 CAS 重試超過 N 次時中止並回報最後一次失敗原因。注意：`_run_with_retry` 第 4 次起的牆鐘預算（20 秒）對耗時數分鐘的全套件必然用盡，實際重試次數可能先被牆鐘預算截斷，兩者皆為中止且 ref 不變。

以下四節自 `SKILL.md`〈合併前全套件〉逐字搬移（2026-12-04）。套件對應表、子集與定期全套件、`--skip-gate`、line-board 手動檢查仍在 `SKILL.md`。

#### 專案宣告（merge-gate.yaml）

何時讀：專案要在 `.claude/project-integration/merge-gate.yaml` 宣告自己的套件，或宣告檔被閘門判紅時。

```yaml
suites:
  <套件名>:                     # 不可為 hooks、scripts 或 skill: 開頭（框架保留）
    prefixes: [<路徑前綴>, ...]  # 與 files 至少一項
    files: [<精確檔名>, ...]
    command: [<argv>, ...]      # 相對快照根目錄執行
    artifacts:                  # 選填；缺產物時先以 generate 生成
      - path: <gitignored 產物路徑>
        generate: [<argv>, ...]
    summary: <正規式>           # 選填；摘要行（取輸出尾端最後一個命中行的命中片段）
    failure: <正規式>           # 選填；失敗行（紅燈時列出所有命中行）
    changed_files: <正規式>     # 選填；只檢查改動檔的套件（如格式檢查）
    silence_seconds: <秒>       # 選填；無輸出卡住門檻，0 為停用（見〈無輸出卡住與未判定〉）
```

- 宣告檔存在：宣告的套件**取代**上表第一列的 Flutter 對應（不疊加）；`.claude/` 下的對應固定保留、不可宣告。宣告的前綴與檔名同時視為「已對應」，不列入未對應路徑警告。套件順序為宣告順序，排在 hooks、scripts、skill 之前。
- `summary`／`failure` 有填時優先使用；未填沿用 pytest／flutter 規則，再退回輸出尾段（失敗項）或「無摘要」。宣告命令的輸出格式由專案決定（如 bun：`summary: '^\s*\d+ (pass|fail)'`、`failure: '\(fail\)'`）。
- `changed_files`（選填正規式）：套件只在「本次改動中有路徑落在 `prefixes`／`files` 內且符合此正規式」時入選；執行時閘門把這些路徑中仍存在於快照者附加到 `command` 尾端。符合檔全數已刪除時該套件免跑，輸出一行 `套件 <名>：免跑｜...`（狀態字樣為「免跑」，與「綠燈」區分）。未宣告者 argv 不變。例：`command: [fvm, dart, format, --output=none, --set-exit-if-changed]` 搭配 `changed_files: '\.dart$'`。
- 宣告檔本身被改動：閘門比對合併基準與合併 commit 的宣告，`prefixes`、`files`、`command`、`artifacts`、`changed_files` 任一不同（含新增）的套件加選，並印一行 `宣告檔改動了命令或範圍，加選套件：...`；只改註解或 `summary`／`failure` 不加選。基準宣告無法解析時加選宣告內全部套件，並印 WARNING 寫明原因。宣告了 `changed_files` 的套件，本次若無符合的改動檔，仍依上一條免跑。
- 宣告檔不存在：沿用內建 Flutter 對應（僅合併快照根目錄有 `pubspec.yaml` 時生效），並印一行 `[合併前測試] INFO：未找到專案宣告 ...`。
- 格式錯誤（YAML 無法解析、缺 `command`、`prefixes` 與 `files` 皆空、使用保留名、`artifacts` 缺 `generate`、`summary`／`failure`／`changed_files` 非字串或無法編譯為正規式）：閘門判紅（fail-closed），訊息指名檔案與欄位，不退回內建對應。

「上表第一列」指 `SKILL.md`〈合併前全套件〉套件對應表的 Flutter 列。

#### 無輸出卡住與未判定

- **判定**：套件執行期間超過門檻沒有任何新輸出（stdout 或 stderr）即判無輸出卡住：先以 ps 記錄程序快照（pid、ppid、pgid、狀態、CPU 時間、已執行時間、命令；ps 失敗時寫明原因，仍照樣終止），再對包裝程序送 SIGTERM，由它終止套件的整個程序群組（忽略 SIGTERM 的子程序也被終止）。持續有輸出者不受影響，名額等待提示每 30 秒一行也會重置計時。不自動重跑，也沒有重跑設定。
- **門檻**：`scripts/merge_gate.py` 的 `SILENCE_THRESHOLDS` 資料表（套件、樣本數、最大靜默、門檻）；判定邏輯只查表，新增套件只加一列，不在表內者不啟用、維持總時長逾時。優先序：環境變數 `MERGE_GATE_SILENCE_SECONDS`（0 為停用；正數只覆寫已有門檻的套件，不替沒有門檻的套件啟用；不是 0 以上的有限數字時印警告並忽略，不會因此停用）> 宣告檔該套件的 `silence_seconds`（可替任何宣告套件啟用，0 為停用）> 內建資料 > 不啟用。較慢的機器調高環境變數即可；停用後不判卡住，等同改回總時長逾時。門檻不可低於名額等待提示的間隔（30 秒）：排隊期間只有每 30 秒一行提示，門檻設得比它短，排隊中就會被判成卡住。主程序已結束（結束碼為真）時不判卡住，即使逃出程序群組的孫程序仍握著管線。
- **未判定**：無輸出卡住與總時長逾時（結束碼 124）都不是紅燈，結果字樣為「未判定」，日誌的套件結果行分開記「無輸出卡住」與「逾時」並附最後一行；紅燈的行為不變；名額閘門放棄等待不屬未判定，處置見下一項。批次合併遇未判定不對半、不寫入後續成員（已寫入的綠燈前綴保留），成員各收到未判定裁決；單票與 CAS 重試直接結束；定期全套件不二分、不新增暫停、不推進 `suite_green` 與 `last_green`，既有暫停維持。
- **未執行（名額閘門放棄等待，125）**：套件或其生成產物命令等不到本機名額，測試沒有開始跑，結果不歸給任何提交，不是紅燈。判定依據是名額閘門放棄等待時在 stderr 單獨印出的 `run-with-timeout: [slot-refused]` 一行；命令自己以 125 結束（如 `docker run` 失敗）沒有這一行，套件命令算紅燈，生成產物命令算缺生成產物（中止）。批次合併不對半、不寫入後續成員（已寫入的綠燈前綴保留），成員的裁決結果記「逾時」；定期全套件不二分、不新增暫停、不解除既有暫停、不推進 `suite_green` 與 `last_green`、不累計未判定次數，結束行寫「未執行 <套件>」，回傳與 `last_run` 的 `result` 為 `undetermined`；二分途中遇到時停止二分、不指名提交（套件在 head 已實測紅燈，仍照紅燈暫停）。同一次合併另有狀態污染時以污染判定（中止，照常對半）。未執行不更動同一分支的連續未判定次數。
- **未執行的補償**：定期全套件未執行的套件記在 `merge-gate-periodic.json` 的 `not_executed`（套件、最近 head、時間），當下寫 `worktree-merge.log` 與 stderr；每輪重寫，該套件跑出紅、綠或未判定即清除。記錄存在時，合併閘門選中它會印 WARNING，不收窄 lib 加選，該套件不跑子集也不沿用重試結果（日誌理由「套件未執行中」）。不累計次數、不暫停、不二分。
- **環境錯誤**：套件本來會判紅（結束碼非 0，且非 124、卡住、名額放棄等待）、沒有測試摘要，且輸出含 `No space left on device`、`[Errno 28]`、`Cannot allocate memory`、`[Errno 12]` 之一，或快照所在磁碟可用空間低於 1 GiB（`ENV_FREE_DISK_MIN_BYTES`）時，改判環境錯誤；有摘要就是測試跑完了，維持紅燈。合併前檢查拋出 errno 為 ENOSPC 或 ENOMEM 的 `OSError` 同樣判定。與狀態污染同時發生時為中止（`state_pollution`）。處置同未判定：不寫入、批次不對半、定期全套件不二分、不新增暫停、不推進基準、既有暫停維持、`last_run.result` 為 `undetermined`，不累計連續未判定次數；訊息寫「先處理環境再重送，不是程式問題」。定期全套件記在 `merge-gate-periodic.json` 的 `env_errors`（套件 -> `head`、`at`、`detail`），每輪重寫；記錄存在時，合併閘門選中該套件會印 WARNING、跑全套件且不沿用重試結果（日誌理由「套件環境錯誤中」）。
- **資源行**：紅燈與環境錯誤的理由含一行 `資源：負載 <1>/<5>/<15>｜可用磁碟 <n> GiB｜swap <已用>`，取不到的欄寫「未知」（swap 取自 `sysctl vm.swapusage`，其他平台為「未知」）。
- **紅燈的對半次數上界**：批次 N 張遇單一紅燈，最壞 `ceil(log2 N)+2` 次檢查（鏈尾 1 次、對半最多 `ceil(log2 N)` 次、拒絕後以其餘成員重建鏈的鏈尾複測 1 次）。
- **處置**：訊息附單獨重送的指令 `MERGE_GATE_BATCH_MAX=1 worktree merge <原參數>`（沿用原本的參數，不改用 `--branch`：它會略過票狀態檢查並丟掉 `--pre-acceptance` 與 `--message`；設 1 者排隊時不登錄批次欄位，不被別人的批次收入），以及最後開始而未結束的測試（內建 pytest 套件以 `-v` 執行取得，只看 stdout；宣告套件只印最後一行，stdout 無內容才取 stderr）。同一分支（分支名與分支 sha 相同）連續兩次未判定時，訊息改為建議查該分支；分支有新提交即重新計算，得到紅或綠即清除。記錄在 `.claude/logs/merge-gate-undetermined.json`。
- **連續次數與補償**：定期全套件的未判定記在 `merge-gate-periodic.json` 的 `undetermined`（套件、連續次數、起始時間、最近 head、最後一行），每次寫 `worktree-merge.log` 與 stderr；該套件跑出紅或綠即清除。有套件未判定時，合併閘門選中它會印 WARNING 附連續次數，不收窄 lib 加選，該套件不跑子集也不沿用重試結果。
- **紀錄格式不符**：`merge-gate-periodic.json` 的 `blocked`、`undetermined`、`not_executed`、`env_errors` 內某套件的紀錄不是物件時，閘門印一行指名該檔、欄位與套件的 WARNING 並視為沒有紀錄；`blocked` 的這種紀錄另外強制該套件跑全套件（暫停狀態不明）。
- **不穩定**：定期全套件的套件新轉紅（不在暫停名單內）時，先在同一提交重跑一次。轉綠即記在 `merge-gate-periodic.json` 的 `unstable`（套件、head、時間）並寫 `[定期全套件] 不穩定` 一行，不暫停、不二分、不推進 `suite_green`；仍紅才二分並暫停。`unstable` 每輪重寫；有不穩定而沒有紅燈的一輪記為 `undetermined`，`last_green` 不推進。
- **暫停提醒**：session 啟動時 merge-gate-paused-reminder-hook 讀 merge-gate-periodic.json 的 blocked，列出暫停中的套件、天數、定位與票號；沒有暫停時不輸出。
- **旁置檔**：輸出邊跑邊寫 `.claude/logs/merge-gate-failures/<commit 前 12 碼>-<套件>.log.partial`；卡住、逾時、紅燈改為正式檔名（含程序快照與記憶體快照），綠燈刪除，中斷時保留 `.partial`。

#### 跨套件加選

何時讀：合併改到某個 skill，閘門加跑了 hooks、scripts 或其他 skill 的套件，要知道為什麼時。

skill 被 hooks 或 scripts 使用時加跑對應套件：改動涉及某 skill，且快照內 `.claude/hooks`、`.claude/scripts` 的 .py（1）行首 `from X`／`import X` 匯入該 skill 的頂層模組（skill 根與其 `scripts/` 下的 .py 模組名、帶 `__init__.py` 的套件名；`sys.path.insert` 之後的匯入同樣涵蓋），或（2）非測試檔含 `skills/<名稱>/` 路徑引用（讀 skill 檔案），就加跑 hooks／scripts 套件。未被使用的 skill 只跑自己的套件。通用模組名（如 `constants`）可能多報，只會多跑套件。

skill 被其他 skill 匯入時加跑匯入者的套件：改動落在某 skill 的頂層目錄內（skill 根或其 `scripts/` 下的子目錄，如 `.claude/skills/ticket/ticket_system/`；依路徑判定，套件被刪除或改名時同樣涵蓋），且快照內其他帶 `tests/` 的 skill 有 .py 以行首（含縮排）`from X`／`import X` 匯入該目錄名，就加選該 skill 套件，並印一行 `[合併前測試] 跨 skill 匯入加選套件：skill:<名稱>（匯入 <套件名>）`；該套件沿用上次驗證結果而未實跑時，括號內加註「沿用」。單檔模組（skill 根或其 `scripts/` 下的 `.py`，如 `merge_gate.py`）只在模組名於快照各 skill 頂層唯一時比對，因此其他 skill 以 `sys.path.insert` 匯入的 `from merge_gate import ...` 會加選；各 skill 同名的 `constants.py`、`cli.py` 不會互相加選；已刪除的單檔照樣比對。改動不在頂層模組內（如 `SKILL.md`、`references/` 下的檔）時選擇結果不變。

#### 閘門執行細節

何時讀：要判讀 `worktree-merge.log` 或閘門輸出的結果行、CAS 重試沿用、紅燈回放 ref、結束碼 125，或閘門久候時。

- 快照內缺 `.dart_tool/package_config.json` 時先 `flutter pub get`（使用 FVM 的快照為 `fvm flutter pub get`，判定同上）；失敗則明確指出缺哪個產物。宣告檔中的 `command`、`generate` 由專案寫定，閘門不補 fvm 前綴。
- CAS 重試：驗證狀態以套件為單位記錄。依「該套件上次驗過的 commit 到新 commit」的差異，套用上表的套件選擇規則：差異不觸及該套件就沿用其驗證結果，觸及就只重跑該套件；沒有驗證紀錄的套件（例如匯入掃描使套件集合變大）加跑。`RETRY_REUSE_EXEMPT_GLOBS`（`docs/work-logs/**/tickets/*.md`、`docs/work-logs/**/v*-main.md`、`docs/work-logs/topic-assignments.txt`）內的檔案仍不計入差異，語意不變。沿用的套件輸出 `[合併前測試] 套件 <名稱>：沿用｜沿用 <commit 前 12 碼> 的驗證結果｜耗時 0.0s`，重跑者為原本的綠燈／紅燈結果行；重試超過 `GATE_MAX_RETRIES`（預設 3）中止，ref 不變、分支保留。
- 紅燈保留 ref：套件紅燈（非卡住、逾時或名額閘門放棄等待；含命令自己的 125）時，理由寫實際範圍（`全套件紅燈`，只跑子集或改動檔時為 `測試子集紅燈（N 檔，exit <rc>）`），閘門在主 repo 建 `refs/merge-gate-failures/<完整合併 commit sha>`，讓 `.claude/logs/merge-gate-failures/` 旁置檔對應的 commit 在 `git gc` 後仍可回放；失敗理由多印一行 `合併 commit 回放 ref：<ref 名>`。保留期 30 天（以 commit 的 committer date 判定），每次建立新 ref 時順手清理過期者，免手動；手動清理用 `git update-ref -d refs/merge-gate-failures/<sha>`。建立或清理失敗只寫 stderr 與 `worktree-merge.log`，不改變閘門結果。
- 每個套件結束輸出一行結果（套件名、狀態、pytest `N passed` 或 flutter `All tests passed` 等摘要、耗時；紅燈、逾時、中斷也記錄），同時寫入 stdout 與 `.claude/logs/worktree-merge.log`。
- 每個實跑完畢的套件另寫一行靜默紀錄，只進 `worktree-merge.log`：`[套件靜默] 套件 <名稱>｜<全套件|子集>｜最長靜默 <秒>s｜耗時 <秒>s｜負載 <起>/<訖>｜<狀態>`。最長靜默是 stdout 與 stderr 都沒有新輸出的最長時間，含啟動到第一塊輸出、最後一塊輸出到結束。這行只供日後訂定無輸出門檻，不影響放行，也不終止任何程序。只檢查改動檔的套件記為「子集」；執行器沒有量測時記「未量測」；平台沒有負載資訊時記「無」。定期全套件的套件自行排隊等名額，等待期間的提示行也算輸出。
- 閘門中斷（SIGTERM、SIGHUP、Ctrl+C）時先對套件的包裝程序送 SIGTERM，由它終止自己啟動的行程群組；10 秒後仍未結束才 SIGKILL，並在 stderr 提醒可能有殘留程序。
- 每次閘門開始與結束各記一行，預檢無衝突時中間多記一行 `[合併閘門] 預檢｜target <分支>｜分支 <來源分支>｜commit <base HEAD 前 12 碼>｜結果 無衝突`（有衝突則無此行，直接記結束行「預檢衝突」；前綴 `[合併閘門]`，與套件結果行 `[合併前測試]` 刻意不同，名額預估的中位數取樣只認後者）：`[合併閘門] 開始｜target <分支>｜分支 <來源分支>｜commit <base HEAD 前 12 碼>`、`[合併閘門] 結束｜target <分支>｜分支 <來源分支>｜commit <前 12 碼>｜結果 <寫入|拒絕|紅燈|逾時|未判定|環境錯誤|中止|預檢衝突>`。結果為「中止」時行末另加一欄 `｜原因 <值>`（放在批次欄之後；其他結果沒有這欄）。結束行的 commit 在結果為「寫入」時是合併 commit，其餘仍是 base HEAD。「拒絕」為排隊中持有者超出自身預估過久而放棄等待（結束碼 125）；「逾時」為持有期間套件或其生成產物命令遇名額閘門放棄等待（125）；「未判定」為套件無輸出卡住或總時長逾時（124）；「預檢衝突」為進場排隊前以 `merge-tree` 試算當下 main 與分支即有文字衝突（不排隊、不占名額，結束碼 1；已合併、空合併、ref 解析失敗放行，由取得名額後的既有路徑判定）；「環境錯誤」為磁碟寫滿、記憶體不足等環境失敗（見〈無輸出卡住與未判定〉的環境錯誤項）；「中止」為取得名額後的 CAS 衝突（含排隊期間 main 前進產生的新衝突）、重試上限、狀態污染、缺生成產物、宣告格式錯誤、分支已被包含、非預期例外或中斷。原因欄的值：`conflict`（文字衝突）、`cas_exhausted`（重試上限）、`state_pollution`（狀態污染）、`missing_artifact`（缺生成產物）、`declaration`（宣告格式錯誤）、`already_merged`（分支已被包含）、`other`（其餘，含非預期例外與中斷）。
- 持有者超出自身預估過久（疑似卡住）而放棄等待是預期內結果：輸出名額閘門的說明與一行 `[slot-refused]` 標記，不印 traceback，`merge` 以 125 結束，ref 不變；非預期例外仍保留 traceback。佇列總等待不設上限，不再因前方預估過長而提早拒絕；進場與等待提示寫出「順位 N（持有者之後第 N 位，順位不含持有者），前方 M 筆，前方第一筆：<命令或分支>」與預估等待，呼叫端自行決定是否中止。持有者換人是先到者取得名額後後方遞補，不是插隊。

「判定同上」「上表的套件選擇規則」指 `SKILL.md`〈合併前全套件〉套件對應表。

#### 接行偵測（IMP-LLM-013）

何時讀：合併輸出出現 `[合併前掃描] WARNING：疑似接行…` 時。

- **接行偵測（IMP-LLM-013，預設只警告）**：`MergeGate.__call__` 在算出改動範圍後、判定免跑與否之前，對 `base..合併 commit` 掃描（`scripts/line_join_scan.py`，改動不在全套件範圍內也掃）：(a) 同一 hunk 內被刪的相鄰兩行 a、b，新增行等於「a 的非空前綴 + b」即報 `join`；(b) 改過的 .py 做字串正規化後的 AST 比對，結構有變且被刪的程式行文字出現在新版註解報 `py-comment`，新版無法解析而舊版可解析報 `py-syntax`，只改字串或註解不報。輸出 `[合併前掃描] WARNING：疑似接行…｜<路徑>:<行>｜…` 到 stdout 與 stderr，**不改變閘門結果**。環境變數 `LINE_JOIN_SCAN=off` 關閉。掃描自身失敗寫 stderr 後放行。
  - 看到警告時：PM 在合併前以 `git diff <base>..<分支> -- <路徑>` 看該行。真接行就回分支補回換行再合併；確屬刻意（合併兩行、把程式碼改成註解）則直接合併，不需豁免標記，警告僅供核對。
  - 誤報來源：刻意把兩行合成一行的重排、刻意把程式行註解掉。
  - 阻擋語意（警告改為擋合併）屬收緊，須先向主控申報、取得放行後才實作；目前未實作。
  - 未涵蓋：Edit 插入時切斷一行、後半段錯置他處的反向變體。

### 查詢改動會選中哪些套件

```bash
uv run --no-project --with pyyaml .claude/skills/worktree/scripts/merge_gate.py suites --repo <checkout 根>
```

- 輸入：stdin 逐行的 repo 相對路徑。
- 輸出：逐行印出會選中的套件；沒有套件時不輸出。
- 結束碼：0 成功；2 宣告檔無法解析，原因寫 stderr。
- 只讀：不建快照、不取名額、不寫日誌。
- `commit-stage-guard-gate-hook` 以它產生保護分支直接提交的提示。

### 合併前檢查掛點（pre_merge_check）

程式入口 `merge_cas.merge_branch_cas(branch, repo=None, base="main", pre_merge_check=None, message=None)`，`cmd_merge(ticket_id, pre_merge_check=None, *, branch=None, pre_acceptance_reason=None)` 透傳。

| 項目 | 規格 |
|------|------|
| 簽名 | `(merge_commit_sha: str, target_ref: str, expected_old_sha: str, attempt: int) -> CheckResult`；`CheckResult(passed: bool, reason: str = "")` |
| 呼叫時機 | `commit-tree` 之後、`update-ref` 之前；`attempt` 從 1 起算 |
| 失敗語意 | 回傳 `passed=False` 或拋例外：不執行 `update-ref`，ref 不變，不留任何狀態，`reason`（或例外訊息）經 `[錯誤] 合併失敗：…` 印出，exit 1 |
| 預設 | `None`：不檢查，直接 `update-ref` |
| 重現待合併內容 | `merge_commit_sha` 已在物件庫但無 ref 指向，`git worktree add --detach <path> <merge_commit_sha>` 即可在隔離環境檢出（`worktree add` 需要 commit-ish，故傳 commit 而非 tree） |
| 重試成本 | CAS 重試時每次嘗試依新 HEAD 產生不同的合併 commit，**每次嘗試都以該次 commit 重新呼叫檢查**。檢查若很貴，總成本隨重試次數倍增；是否在檢查內快取、縮短或只重跑差異，由掛載檢查的一方（如全套件綠燈閘門）決定 |

## cleanup — 模組位置

行為與參數見 `SKILL.md`〈子命令詳細說明〉的 cleanup 列；本節只說明程式位置與測試替換規則。

| 項目 | 規格 |
|------|------|
| 實作 | `scripts/cleanup_command.py`：`cmd_cleanup`、`cmd_cleanup_merged`、`cmd_cleanup_if_removable`、可清判定 `not_removable_reasons`、三層閘門（`_cleanup_check_level1`～`3`、`_is_branch_pushed`、`_is_branch_merged_to_base`）、鎖處理、逾時移除與半刪收尾 |
| 入口分派 | `worktree_manager.main()` 的 cleanup 分支經 `_dispatch_cleanup` 做旗標互斥檢查後呼叫 `cleanup_command` 的三個 `cmd_cleanup*` 之一 |
| 共用函式 | worktree 查找與 git 包裝（`_validate_and_find_worktree`、`_check_working_tree_clean`、`run_git_command` 等）留在 `worktree_manager`，`cleanup_command` 匯入使用 |
| 舊名稱取用 | `worktree_manager` 以模組層 `__getattr__` 延遲轉出 cleanup 的函式（清單 `_CLEANUP_REEXPORTS`），`from worktree_manager import <名稱>` 仍可用；不以頂層匯入轉出，避免與 `cleanup_command` 互相匯入 |
| 測試替換 | 要替換 cleanup 的函式，或 cleanup 函式查找的共用名稱，patch `cleanup_command`；patch `worktree_manager` 上的轉出名稱不影響 cleanup 行為。共用名稱同時被留在 `worktree_manager` 的函式查找時（例如 `get_worktree_list` 也被 `_validate_and_find_worktree` 使用），兩個模組都要 patch |
| 測試注入點 | `WORKTREE_REMOVE_TIMEOUT_SECONDS` 只在 `cleanup_command`，不轉出 |
| DerivedData 附帶清理 | `scripts/xcode_derived_data.py`：`remove_derived_data_for` 由 `_cleanup_execute` 在 worktree 移除後呼叫；注入點 `DERIVED_DATA_ROOT`、`PLATFORM`，替換這個模組本身的屬性。`tests/conftest.py` 的 autouse fixture 把 `DERIVED_DATA_ROOT` 指向 tmp，測試不會碰到真實的 `~/Library` |
