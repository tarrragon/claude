# track 子命令（dispatch、dispatch-validate、dispatch-readiness、mark-prepared、prepared-status、dispatch-check）

> **用途**：`track` 子命令詳解之一：dispatch、dispatch-validate、dispatch-readiness、mark-prepared、prepared-status、dispatch-check。
>
> **同族檔**：`track-command-commit.md`、`track-command-update.md`、`track-command-dispatch.md`、`track-command-session.md`、`track-command-query.md`、`track-command-health.md`。原檔 `track-command.md` 保留檔頭與保留段落，並為各被移走段標保留路由，被移走段標在原檔以同名標題加一行路由保留，既有〈段標〉引用不需改寫。

---

## track dispatch 子命令

派發即落票：輸出可直接貼進 Agent prompt 的骨架文字（`normal`／`review` 兩變體），並視旗標同步寫入票面的暫態記錄與冪等 Commit 規範子節；hook 類 IMP 票另寫入「結案前提」子節（見〈hook 類 IMP 票的結案前提〉）。

### 用法

```bash
ticket track dispatch <ticket_id> --as <agent_name> --task-summary "一句話動作描述（≤ 40 字）"
ticket track dispatch <ticket_id> --as <agent_name> --note "並行派發，commit policy = agent commit"
ticket track dispatch <ticket_id> --kind review \
  --review-perspective "架構一致性" --decision-question "是否符合單一權威決策？"
ticket track dispatch <ticket_id> --as <agent_name> --dry-run   # 只看骨架，不落票
```

### Flag 說明

| Flag | 預設 | 說明 |
|------|------|------|
| `--as` | 無 | 派發對象 agent 名稱，代入骨架 claim/complete 的 `--as` |
| `--note` | 無 | 派發瞬間的暫態約束/步驟，帶時間戳寫入票的「派發日誌」子章節（`## Problem Analysis` 下 `### 派發日誌`）；**不進 Context Bundle** |
| `--kind` | `normal` | `normal`（含 claim/收尾協議完整骨架）／`review`（審查派發，不含 claim/收尾） |
| `--task-summary` | 無 | 一句話動作描述（≤ 40 字），代入骨架任務段 |
| `--review-perspective` | 無 | `--kind review` 專用：審查視角 |
| `--decision-question` | 無 | `--kind review` 專用：裁決問題 |
| `--commit-policy` | `agent` | `agent`（骨架嵌入精準 staging 制式句權威版全文，冪等寫入**票面 body**的「Commit 規範」子章節，非本檔章節）／`pm`（PM 統一 commit，agent 不執行）／`none`（本次派發不涉及 commit） |
| `--isolation` | 無 | `worktree`（normal 骨架收尾句為 `ticket track commit <id> -m "..." --worktree <路徑> -- <檔案>`，只提交產品檔，收尾到 commit 為止並回報 PM；不含 complete 與 finish，complete 由 PM 於合併後在主 checkout 執行，權威為 `CLOSING_BY_ISOLATION`）／`none`（收尾 `complete`，與不帶逐字相同）。未帶且 where.files 寫入路徑含非豁免路徑（豁免清單同 `branch-verify-hook.py`：`.claude/`、`docs/`、`scripts/experiments/` 前綴與頂層檔）時 stderr 印 WARNING、照常輸出、exit 0；帶任一值視為 PM 已明示，不警告。判準見 `.claude/pm-rules/parallel-dispatch.md`〈派發位置判準（強制）〉 |
| `--closing` | 無 | 收尾模式。`complete`（代理人執行 `ticket track complete`）／`report`（normal 骨架收尾句止於 commit 並回報 PM，不含 `ticket track complete`，complete 由 PM 於合併後執行，權威為 `CLOSING_REPORT`）。未帶時照 `--isolation` 的既有收尾，骨架逐字不變；`complete` 與未帶相同；`report` 配 `--isolation worktree` 與只帶 worktree 逐字相同；`complete` 配 `--isolation worktree` 以結束碼 1 拒絕（stderr 說明「不能併用」，不寫票面、不輸出骨架）；`--kind review` 無作用 |
| `--dry-run` | 關閉 | 只輸出骨架，不寫入票面（不落 `--note`、不冪等寫入「Commit 規範」與「結案前提」子節、不呼叫派發前檢查）；輸出首行加浮水印 `[DRY-RUN 未落票]`；預設行為（非 dry-run）不變 |
| `--version` | 無 | 指定版本（預設自動偵測 active 版本） |

### 骨架去向

輸出的骨架文字**直接貼進 Agent prompt**，不需另行改寫。骨架文字的權威來源是 `ticket_system/lib/dispatch_skeleton.py` 的 `SKELETON_TEMPLATE_NORMAL` / `SKELETON_TEMPLATE_REVIEW`，`.claude/references/agent-dispatch-template.md`「骨架（3 段）」節引用其輸出，不手動同步逐字模板。

票面沒有 Context Bundle（章節不存在或全空白）時，normal 骨架的指示句改為 `INSTRUCTION_WITHOUT_CONTEXT_BUNDLE` 的字面「依票面 what、how.strategy 與 acceptance 執行流程；認領後票面若出現 Context Bundle，作為補充資料閱讀。」，其餘各行與行數不變；判準與 dispatch-validate 的 Context Bundle 存在性檢查相同。判定在派發時進行，而 `claim` 會替帶 `source_ticket`、`blockedBy` 或 `relatedTo` 的票自動抽取 Context Bundle，所以這句不斷言票面沒有。`--dry-run` 與正式派發判定相同。沒有額外的 stderr 或 stdout 提示，結束碼不變。

### 閘門逐檔檢查併入收尾句

normal 骨架會讀 checkout 根的 `.claude/project-integration/merge-gate.yaml`。宣告中帶 `changed_files` 的套件，若有 where.files 命中其範圍（`prefixes` 前綴或 `files` 精確路徑）且符合 `changed_files` 正規式，命令與命中檔就會併入收尾句的 commit 之前：`提交前跑閘門逐檔檢查（結束碼須為 0）：<命令> <檔案>`。

- Why：這類套件只對本次改動檔執行，結果完全由代理人自己的改動決定，提交前在本機即可重現；不轉成本機要求，紅燈要到合併閘門才出現，多佔一輪閘門名額
- 併入既有收尾句而不新增行：骨架最長組合已達 PM 填寫空間的上限（守衛見 `test_agent_prompt_length_guard_hook.py`）
- 不產生命令的情形：宣告不存在、無 `changed_files` 套件、where.files 無命中。此時骨架與未加此功能前逐字相同。全套件型套件（無 `changed_files`）刻意不產生命令，因為命令不帶路徑會跑全套件，與「代理人只跑相關測試檔」的分工衝突
- 宣告無法解析時，stderr 印 `[WARNING]`，骨架照常輸出（不含逐檔檢查），exit 0
- 權威：`GATE_CHECK_CLAUSE`、`gate_check_commands`；範圍判定以 worktree skill 的 `merge_gate.py` 為準

### hook 類 IMP 票的結案前提

票型為 IMP 且寫入集觸及 hook 防護範圍（判定與結案閘門同一個函式，`::read` 條目不計）時，`dispatch` 在 `## Problem Analysis` 下寫入 `### 結案前提`，不受 `--kind` 與 `--commit-policy` 影響。

- **為何寫**：代理人把盤點表寫成段落或自訂欄位，或以 pytest 輸出充當 hook 觸發的證據時，到 complete 才會被 `acceptance-gate-hook` 擋下，由 PM 補料。派發時先給出可照抄的格式。
- **內容**：盤點表三欄欄名與一列範例（正本仍寫在 `how.strategy`），以及 Test Results 要附的證據形式。文字的權威是 `dispatch_skeleton.HOOK_CLOSING_PREREQ_CONTENT`。
- **不算已附證據**：閘門只讀 `how.strategy`、`Solution` 與 `Test Results`，寫入這個子節不會使票通過檢查；執行者仍須在該處附上盤點表與證據。
- **重複派發**：冪等覆寫，只保留一份。子節屬 CLI 管理的內容，在其中手寫的文字會在下次派發時被覆寫；補寫分析用 `append-log`，會插在子節之前。
- **票面提交失敗**：骨架照常輸出，結束碼與派發日誌提交失敗時相同。

### 備妥狀態提示

對 pending 的 IMP 票，若 `scope_blocker` 非空或已有 `prepared_commit`，`dispatch` 會判定一次備妥狀態，並在 stderr 提示，每張票至多一行，排在其他警告之後、骨架之前。其他票不判定、不提示，派發日誌也沒有 `prepared=` 欄位。

| 狀態 | 提示 |
|------|------|
| `outdated` | `[WARNING] 備妥核對已過期（<原因>；基準 <commit 前 7 位>）；重新核對後以 ticket track mark-prepared 重標。不阻擋派發` |
| `none` | `[WARNING] 本票已選入但未標記備妥；核對後以 ticket track mark-prepared 標記。不阻擋派發` |
| `invalid` | `[WARNING] 備妥欄位格式錯誤（<原因>）；請以 ticket track mark-prepared 重標。不阻擋派發` |
| `unknown` | `[WARNING] 備妥狀態無法判定（<原因>）。不阻擋派發` |
| `ok`、`changed` | 不提示 |

- **只提示**：結束碼與 stdout 骨架不因備妥狀態改變；判定過程出錯時視為 `unknown`，派發照常。
- **為何不提示有變動**：寫入檔有變動很常見，而且不代表核對失效；每次都提示會讓過期的提示被忽略。要看有變動的票用 `prepared-status`。
- **目錄級寫入宣告被拒絕時**不判定備妥狀態：不輸出提示，不寫派發日誌與判定紀錄。
- **判定紀錄**：正常呼叫每次判定寫一筆到 hook 日誌目錄的 `cli-prepared-decisions.jsonl`，欄位為 `timestamp`、`ticket_id`、`command`（固定為 `dispatch`）、`code`、`reason`。寫入失敗只在 stderr 警告。

狀態代號的條件見〈track prepared-status 子命令〉。

### `--dry-run` 與正常呼叫的差異

| 項目 | 正常呼叫 | `--dry-run` |
|------|---------|-------------|
| 骨架輸出 | 骨架本體逐字相同（組裝不依賴票面寫入結果） | 首行加浮水印 `[DRY-RUN 未落票]`，其餘骨架本體逐字與正常呼叫相同——貼入 prompt 後可辨識是否曾落票 |
| 取 `dispatch-readiness`／`dispatch-validate` 的結構化結果，exit code 落「派發日誌」（`readiness=N validate=N`），FAIL、WARN 項以 `[派發前檢查]` 開頭轉述到 stderr | 執行 | 略過（不轉述） |
| `--note` 寫入「派發日誌」 | 執行（與上列 exit code 同一則 entry） | 略過 |
| `--kind normal` 且 `--commit-policy agent` 時冪等寫入「Commit 規範」子節 | 執行 | 略過 |
| hook 類 IMP 票冪等寫入「結案前提」子節 | 執行 | 略過 |
| 備妥狀態提示（stderr，見〈備妥狀態提示〉） | 執行 | 執行 |
| 備妥狀態代號寫入「派發日誌」與判定紀錄 | 執行 | 略過 |
| 票存在性檢查 | 執行（唯讀） | 執行（唯讀） |
| 適用情境 | 正式派發 | PM 量測骨架行數、預覽 prompt，可重複執行不需事後 checkout 還原票面 |

**派發日誌 entry 恆定寫入**：不論是否帶 `--note`，未被目錄級寫入宣告擋下的正常呼叫（非 dry-run）一律在「派發日誌」新增一則帶時間戳的 entry，格式為 `[時間戳] {--note 文字（若有）｜}{對象=<代理人>｜}readiness=N validate=N prepared=<代號>`（整筆為單行，`--note` 的換行寫入時壓成空白；`對象` 欄只在帶 `--as` 時寫入，`claim --as` 依最近一筆指名判定接手者；不判定備妥狀態的票沒有 `prepared` 欄，見〈備妥狀態提示〉）——使「認真跑過派發前檢查」與「完全沒做」在票面產生可辨識差異，取代原本兩者骨架逐字相同、無從辨識是否曾落票的狀態。

### 設計約束

`where.files` 含未帶 `::read` 的目錄級寫入宣告時，`dispatch` 拒絕輸出骨架（`[BLOCKED]` 訊息列出受影響的同目錄活躍票），判定在寫票面之前，被擋時票面不變、不執行前置檢查；`claim`／`batch-claim` 以同一函式拒絕認領。沒有旁路旗標：改列精確路徑，或加 `::read`。`--note` 的暫態內容不可進 Context Bundle——Context Bundle 承載跨派發可重用的穩定任務脈絡，`--note` 只承載派發瞬間才出現、不需沉澱的約束/步驟，兩者定位不同不可互相取代。目錄型宣告判定與各階段（建立僅 WARNING、claim 與 dispatch 硬擋、commit 展開）完整對照見 `field-semantics.md`〈where.files 宣告語意〉。

### 派發前檢查順序

六個派發前命令各自只回答單一問題，無單一命令涵蓋全部派發前檢查；建議順序：`dispatch-readiness`（單票認知負擔軟性拆分閾值是否過大）→ `dispatch-validate`（Context Bundle 自動填料是否可信）→ `parallel-check`（與其他候選票是否有 `where.files` 交集）→ `dispatch`（輸出骨架並落票）。`dispatch-check`（協調狀態檔案是否有其他活躍派發）與 `conflicts --among`（跨票交集的另一角度）為正交的輔助檢查，可在上述順序任一時點插入，不佔固定位置。外部 `.claude/pm-rules/parallel-dispatch.md`〈並行安全檢查〉的檢查項目僅 `conflicts` 有具名 CLI 對映，其餘多為判斷式描述；`.claude/pm-rules/task-splitting.md`〈3b 派發前檢查〉僅點名 `dispatch-readiness`。**Action**：兩份外部文件與本節六命令順序不一致時，以本節命令排序為準，外部文件視為對應子集的摘要。

**`dispatch` 已內部呼叫前兩項並落痕**：`dispatch`（非 `--dry-run`）執行時會內部取得 `dispatch-readiness`／`dispatch-validate` 的結構化檢查結果：兩者的 exit code 記入「派發日誌」（見上節），FAIL、WARN 項以 `[派發前檢查]` 開頭轉述到 stderr（首行列出票號、FAIL 與 WARN 的項數及完整輸出命令，其後每項一行），INFO 與通過項不轉述，`--dry-run` 不執行前置檢查也不轉述；轉述只走 stderr，stdout 骨架與結束碼不受影響。這使得就算 PM 跳過手動先跑這兩個命令、直接呼叫 `dispatch`，票面仍留下「派發前檢查曾經跑過、結果是什麼」的痕跡——取代原本兩者完全不跑也無法從骨架/票面辨識的狀態。**仍建議** PM 派發前手動先跑 `dispatch-readiness`／`dispatch-validate`，因為手動呼叫才有完整診斷文字（各項細目與建議）；`dispatch` 的日誌只留 exit code 數字、stderr 只轉述未過項，用於稽核「是否曾檢查」並讓 PM 在派發當下看到哪一項未過，而非取代診斷閱讀。

## track dispatch-validate 子命令


對 target ticket 的 Context Bundle 自動填料結果做合理性檢查，作為 C 方案
（`context_bundle_extractor` 自動抽取）的第二道防線。**與
`dispatch-check`（活躍派發狀態查詢）職責正交**，獨立子命令不互相干擾。

**Why**：C 方案自動抽取可能產出「填料成功但內容空殼」的 Context Bundle，票也可能帶著未填的 acceptance 樣板。前者只提示（缺少 Context Bundle 不代表不可派發），後者沒有可驗收的目標，所以列為硬性失敗。

### 用法

```bash
ticket track dispatch-validate <ticket_id>
```

### 合理性檢查規則

| 規則 | 內容 | 未過時的級別與後果 |
|------|------|---------|
| 1 | Context Bundle section 存在且 content 非全空白 | INFO，不計入結束碼 |
| 2 | Context Bundle content 長度 ≥ 50 字元（避免空殼填料）；section 不存在時視為通過，由規則 1 回報 | INFO，不計入結束碼 |
| 4a | acceptance ≥ 3 項（4V 原則） | INFO，不計入結束碼 |
| 4b | acceptance 沒有未填樣板：不含大括號佔位符（如 `{feature_name}`），也不與建票預設樣板逐字相同 | FAIL → exit 2 |
| 5 | acceptance 引用的 UC 存在，且指紋沒有漂移（呼叫 `doc uc acceptance-check`；doc CLI 不可用或執行失敗時略過並視為通過） | WARN → exit 1 |

> `where.files` 的路徑存在性不在本命令檢查，由 `dispatch-readiness` 的檢查 5 負責。編號不連續是移除該項後保留原編號。

> **規則 4a「≥ 3」非逐一對應 4V 各原則的推導**：`track_dispatch_validate.py` 原始碼註解僅載「4V 原則，少於 3 項視為規格不足」，未進一步說明為何門檻是 3 而非 4（4V 四原則的字面數）或其他值；此為經驗閾值（「至少 3 項通常代表跨面向覆蓋」的粗略啟發），非由 4V 定義逐條推導所得，讀者不應假設每項 acceptance 對應唯一一個 V。

### Exit code

| code | 意義 |
|------|------|
| 0 | 全部規則通過，或只有 INFO 項未過 |
| 1 | 軟性警告，只來自規則 5 |
| 2 | 硬性失敗，只來自規則 4b，或 ticket 不存在、無法讀取。規則 4b 未過時改寫 acceptance 後重跑 |

### 設計約束

- **不**修改 ticket，僅輸出診斷
- **不**取代 hook / scheduler 的執行控制
- **不**負責產生 dispatch-plan、也**不**實作 batch dispatch CLI（屬另一個功能的範圍）
- where.files 為空時另印一行 `[INFO]` 提示，不計入結束碼（DOC 類 ticket 常見情形）

### 範例

Context Bundle 不存在、其餘通過時，結束碼為 0：

```bash
$ ticket track dispatch-validate <ticket_id>
dispatch-validate <ticket_id>:
  [INFO] 規則 1 欄位非空: Context Bundle section 不存在（規則 1 違反）
  [PASS] 規則 2 內容長度: Context Bundle section 不存在，長度檢查略過（由規則 1 回報）
  [PASS] 規則 4a acceptance 項數: acceptance 5 項 >= 3
  [PASS] 規則 4b 樣板偵測: acceptance 無未填樣板
  [PASS] 規則 5 UC 對齊: acceptance 中無 UC 引用（略過對齊檢查）
[PASS] 全部規則通過
```

---

## track dispatch-readiness 子命令


派發前認知負擔閾值與綜合就緒度檢查。讀取 ticket frontmatter `where.files`
與 `acceptance` 及 Context Bundle section，計算閾值並執行一致性檢查，逐項輸出
PASS、INFO、WARN、FAIL 與修法。結束碼 2 代表照票執行會被下游拒絕，要先修正票面。**與 `dispatch-check`
（活躍派發狀態）和 `dispatch-validate`（CB 合理性）
職責正交**，獨立子命令不互相干擾。

**Why**：派發前缺乏統一 CLI 入口檢查 ticket 是否符合認知負擔閾值、以及
acceptance 與寫入集（`where.files`）是否宣告一致，PM 需手動對照
`.claude/rules/core/cognitive-load.md` 與 `cognitive-load-execution-details.md`
判斷拆分需求，違反摩擦力方法論執行階段減摩擦原則（linux 審查視角指出）；
acceptance 明文點名的檔案未列入 `where.files` 時，代理人依 acceptance 動了
該檔，commit 時會被 bare-commit-guard 攔下（見檢查 6）。

**Consequence**：缺少自動化檢查會讓 PM 偶爾遺漏拆分判斷，將過大任務派
給代理人；3b 派發後常見症狀包含代理人 commit 遺漏部分職責、回合耗盡前
只完成一半、跨檔不一致導致測試失敗，或 acceptance 與宣告範圍矛盾迫使代理人
在「守寫入集」與「滿足 acceptance」間二選一。

**Action**：派發 3b 實作 ticket 前以本命令自檢。exit 0 直接派發；exit 1 逐項
覆核 WARN，決定派發、修票或拆分；exit 2 依〈Exit code〉的處置表修正票面後
重跑，**不以拆票處置**。新增或調整檢查時，同批更新該處置表。

### 用法

```bash
ticket track dispatch-readiness <ticket_id>
```

### 級別的進入條件

`dispatch-readiness` 與 `dispatch-validate` 共用同一組級別：

| 級別 | 進入條件 | 結束碼 | dispatch 是否轉述 |
|------|---------|--------|------------------|
| FAIL | 判定是確定性的（不靠文字比對推測），而且照票執行必然被下游拒絕：`ticket track commit` 拒絕、`dispatch` 硬擋，或 acceptance 仍是未填樣板 | 2 | 是 |
| WARN | 啟發式或政策閾值，且在實際派發資料上的精確度明顯高於基本率；訊息要帶具體路徑或修法 | 1 | 是 |
| INFO | 工具自己的假設（例如「視為新建」），或沒有對照依據、精確度不足的計數 | 不影響 | 否 |

會不會被拒絕要看票的產出方式時，列為 INFO。例：ANA 票沒有 `::write` 宣告，只寫票面時不受影響，要提交檔案時才會被拒絕。

**精確度與基本率**：精確度是命中的票中確有問題的比率（為真數除以命中數）；基本率是全部受測票中確有問題的比率。兩者接近時，檢查命中與否沒有鑑別力，不列為 WARN。

**新增檢查的規則**：新檢查預設為 INFO。要列為 WARN 或 FAIL，須附上它在實際派發資料上的命中數與為真數；列為 WARN 時另附基本率。**Why**：結束碼 2 混進不準的檢查時，讀者會學到略過它，確定會被拒絕的票也跟著被略過。

### 閾值 1-3（認知負擔軟性拆分閾值）

超過軟上限時為 WARN，任何超標幅度都不產生 FAIL。

| 閾值 | 取得方式 | 軟上限 |
|------|---------|-------|
| 1. 功能職責數（以 acceptance 條目近似） | `acceptance` 條目計數，hook 驗收模板的條目不計 | > 4 |
| 2. 修改檔案數 | `where.files` 寫入集計數，`::read` 條目不計 | > 5 |
| 3. Context Bundle tokens（以 chars/4 近似） | Context Bundle section 字元數 | > 3000；> 5000 時訊息改為建議拆分，級別不變 |

> **與拆分條文的關係**：`.claude/references/cognitive-load-execution-details.md`「3b
> 派發前閾值」的功能職責數門檻是 `> 2`，那是 PM 判斷職責數時用的條文。CLI 只數得到
> acceptance 條目，一個職責常對應多條驗收，所以 CLI 的近似門檻另訂為 `> 4`。
> CLI 沒有警告不代表職責數符合條文，最終由 PM 判定。
>
> **近似性警告**：acceptance 若含「跑測試」「補文件」「執行驗證」
> 等驗證類條目，會讓 acceptance 條目數高於實際功能職責數（高估）；反之，若
> 多個職責被合併寫成單一 acceptance（低估），也會偏離真值。CLI 僅作近似訊號，
> 出現 WARN 時 PM 應手動覆核 acceptance 是否反映真實職責數，再決定是否拆分。

### 檢查 4-8（票面與寫入集的一致性）

| 檢查 | 命中條件 | 命中時的級別 |
|------|---------|------------|
| 4. acceptance 與寫入集一致性 | 下列任一成立：(a) 寫入集沒有測試型態路徑，且寫入集含非測試的程式檔，或 acceptance 含測試類關鍵詞（測試/test/覆蓋/回歸/regression/涵蓋）；(b) acceptance 提及含 `*` 的路徑樣式（如 `app_localizations*.dart`），寫入集沒有檔案符合該樣式 | WARN |
| 5. where.files 路徑存在性 | 路徑不存在：曾受版控而現已不在（可能寫錯或被搬移） | WARN |
| | 路徑不存在：版控歷史從未有過，視為新建 | INFO |
| 6. acceptance 提及路徑涵蓋性 | acceptance 提及的檔名可解析到既有的受版控檔，而該檔未列入 `where.files`；解析不到的字樣不列 | WARN |
| 7. where.files 寫入宣告 | IMP 票沒有寫入路徑（空、只有「待定義」，或全部帶 `::read`） | FAIL |
| | ANA 票沒有 `::write` 宣告。只寫票面時不受影響；要提交檔案時 `ticket track commit` 會拒絕 | INFO |
| 8. 目錄級寫入宣告 | 寫入集含目錄（結尾 `/` 或既有目錄），與 `dispatch` 的硬擋使用同一判準；帶 `::read` 者不算 | FAIL |

> **比對前先去佔位**：檢查 4、6 比對 acceptance 前，去掉 `<待填` 之後的文字，
> hook 驗收模板內的參考路徑與字樣不會被當成本票的產出需求。
>
> **啟發式的邊界**：檢查 4、5、6 未命中不代表沒有矛盾，關鍵詞也可能出現在
> 非測試語境，所以上限為 WARN，由 PM 覆核。
>
> **讀取範圍**：閾值 2 與檢查 4、8 只看寫入集；檢查 5、6 看 `where.files` 全部條目，
> 比對前剝除 `::read`／`::write` 後綴。檢查 7 只檢查 IMP 與 ANA，其他 type 一律通過。後綴語法與目錄型宣告見
> `field-semantics.md`〈where.files 宣告語意〉。

### Exit code

| code | 意義 |
|------|------|
| 0 | 沒有 FAIL 或 WARN（可能有 INFO） |
| 1 | 軟性警告：閾值 1-3 超過軟上限，或檢查 4、5、6 為 WARN |
| 2 | 照票執行會被下游拒絕（檢查 7 的 IMP 分支、檢查 8），或票不存在、無法解析 |

**重要**：本命令 exit code 語意**不與** `dispatch-check`（exit
1 = 有活躍派發）和 `dispatch-validate`（exit 1 = UC 引用未對齊）共享；
呼叫端必須以命令名稱判別語意，禁止以 exit code 跨命令解讀。

**exit 2 的處置：修正票面後重跑**。拆票不會改變宣告缺漏，對下列來源都無效：

| 來源 | 處置 |
|------|------|
| 檢查 7：IMP 票沒有寫入宣告 | 以 `ticket track set-where <id> --files "<路徑1>,<路徑2>"` 補上要寫入的檔案 |
| 檢查 8：寫入集含目錄級宣告 | 改列精確路徑；只讀不寫的目錄加 `::read` |
| 票不存在或無法解析 | 修正呼叫參數（ticket ID、`--version`），或檢查 ticket 檔案完整性 |

**exit 1 的處置：逐項覆核 WARN**。各項獨立判斷，覆核後可照常派發：

| 來源 | 可選的處置 |
|------|-----------|
| 閾值 1-3 | 覆核真實職責數與檔案的耦合程度，再決定派發或拆分 |
| 檢查 4 | 把要新增或修改的測試檔、樣式涵蓋的檔案列入 `where.files`；本票確實不動測試時照常派發 |
| 檢查 5 | 核對路徑是否寫錯或已搬移，修正 `where.files` |
| 檢查 6 | 本票要改該檔時列入 `where.files`；只是參考時加 `::read` 或改寫 acceptance |

### 設計約束

- **不**修改 ticket，僅輸出診斷
- **不**取代 hook / scheduler 的執行控制
- **不**觸碰既有 `dispatch-check` 與 `dispatch-validate`
- 閾值 1 為近似訊號（acceptance 條目 ≠ 功能職責數），最終拆分判斷由 PM 決定
- Context Bundle section 不存在時閾值 3 視為 0 tokens 通過
- 檢查 6 僅比對具備已知副檔名的路徑樣式 token，純數字版本號或 ticket ID 不會誤判為路徑
- git 不可用時檢查會降級並在訊息註明：檢查 5 把不存在的路徑全部視為新建，檢查 6 視為通過

### 跨進程同步修復豁免

若 ticket 符合「跨進程同步修復」全部 5 特徵（見 `cognitive-load-execution-details.md`
「跨進程同步修復豁免條款」），閾值 1 的 WARN 可豁免。此豁免僅適用閾值 1，
不適用其他檢查。

### 範例

結束碼 1，只有一項 WARN：

```bash
$ ticket track dispatch-readiness <ticket_id>
dispatch-readiness <ticket_id>:
  [WARN] 閾值 1 功能職責數（acceptance 近似）: acceptance 條目 5 > 4（軟警告；建議拆分為多個 ticket）
  [PASS] 閾值 2 修改檔案數（寫入集）: 寫入集 2 ≤ 5
  [PASS] 閾值 3 Context Bundle tokens: Context Bundle ~100 tokens ≤ 3000
  [PASS] 檢查 4 acceptance 與寫入集一致性（啟發式）: 寫入集有測試路徑或無程式檔，acceptance 無未涵蓋的測試類關鍵詞或 glob 路徑提及
  [PASS] 檢查 5 where.files 路徑存在性（啟發式）: where.files 路徑全數存在
  [PASS] 檢查 6 acceptance 提及路徑涵蓋性（啟發式）: acceptance 未偵測到路徑樣式 token
  [PASS] 檢查 7 where.files 寫入宣告（強制）: IMP 票已宣告 2 個寫入路徑
  [PASS] 檢查 8 目錄級寫入宣告（強制）: 寫入集無目錄級宣告
[WARN] 軟性警告：閾值 1 功能職責數（acceptance 近似）
```

訊息中的「建議拆分」是提示，實際處置以〈Exit code〉的 exit 1 處置表為準。

結束碼 2，寫入集含目錄（只列未過的項與總結行）：

```text
  [FAIL] 檢查 8 目錄級寫入宣告（強制）: 寫入集含 1 個目錄級宣告（結尾 '/' 或既有目錄），dispatch 會拒絕輸出骨架。改列精確路徑，或加 ::read
      - .claude/hooks/
[FAIL] 照票執行會被下游拒絕：檢查 8 目錄級寫入宣告（強制）
```

---

## track mark-prepared 子命令

驗證實作票的核對紀錄，再確認派發前置檢查的 fail 項都已逐項豁免，全部通過才把備妥狀態寫進票面。它是備妥狀態的唯一寫入者，不手改 `prepared_commit`、`prepared_fingerprint` 與〈備妥核對〉子節。

用語（備妥、有變動、過期、錨點、已選入）與各核對項的判準，以 `.claude/references/implementation-ticket-readiness.md`〈適用範圍與用語〉〈核對項〉為權威；本節只寫命令行為。

### 用法

```bash
ticket track mark-prepared <ticket_id> --as <核對者> --at-commit <sha> --record "$(cat <<'EOF'
<多行紀錄>
EOF
)"
ticket track mark-prepared <ticket_id> --as <核對者> --at-commit <sha> --record "" --dry-run
ticket track mark-prepared <ticket_id> --as <核對者> --clear
```

紀錄用帶引號的 heredoc 傳入：錨點常含反引號或 `$`，直接寫在雙引號內會被 shell 展開，字串因此改變。

| Flag | 說明 |
|------|------|
| `--as` | 必填，非空的單行文字。只記錄核對者，不與 `who.current` 比對 |
| `--at-commit` | 標記時必填，沒有預設值。填核對時讀的 commit，須是主 checkout HEAD 的祖先 |
| `--record` | 標記時必填，核對紀錄全文，文法見下節 |
| `--dry-run` | 只執行驗證，不寫票、不提交。紀錄留空時會列出全部未過的紀錄驗證，可當核對清單。另在 stdout 列出前置檢查的全部非 pass 項（級別、id、訊息），紀錄驗證未過時照樣列出；正式執行不印這份清單 |
| `--clear` | 移除兩個 frontmatter 鍵與〈備妥核對〉子節；與 `--at-commit`、`--record`、`--dry-run` 互斥。原本沒有狀態時不寫票，結束碼仍為 0 |
| `--version` | 指定版本（預設自動偵測） |

`--at-commit` 不預設為 HEAD：讀碼之後主線可能已前進，用當下的 HEAD 當基準，讀碼到標記之間的變動就不會顯示為有變動。

### 核對紀錄的文法

一行一筆，欄位以全形直線 `｜` 分隔，空行略過。只切到第二個分隔符，所以依據、理由與錨點字串可以含 `｜`。

| 行 | 格式 | 要求 |
|----|------|------|
| 核對項 | `<代號>｜通過｜<依據>` 或 `<代號>｜不適用｜<理由>` | 每個核對項代號各一行，依據與理由不可空白 |
| 錨點 | `錨點｜<寫入檔路徑>｜<檔內字串>` | 每個既有寫入檔至少一行，聚合檔除外；字串須存在於基準 commit 的該檔內容 |
| 新建 | `新建｜<路徑>` | 每個尚不存在的寫入檔各一行 |
| 聚合 | `聚合｜<理由>` | 只在既有寫入檔全為聚合檔時必填 |
| 豁免 | `豁免｜<檢查項 id>｜<理由>` | 確認為誤報的 fail 項各一行，理由不可空白；屬實的先修票面。用法見〈前置檢查與豁免〉 |
| 移除 | `移除｜<符號>` 或 `移除｜無` | 要刪除或改名的符號各一行；沒有則寫 `移除｜無`。引用檔須全部列入 `where.files`。不是必填，見〈移除或改名的符號〉 |

- **存在與否**以主 checkout 的 HEAD 判定；工作區已建立但未提交的檔視為不存在。
- **聚合檔**的權威是 `ticket_system/lib/file_contention.py` 的 `is_aggregate_file`，例如 `CHANGELOG.md`、`settings.json`、`todolist.yaml`、檔名含小寫 `index` 的 JSON、Markdown、YAML 檔。skill 的版號住址（`SKILL.md`、`pyproject.toml`、`__init__.py`、`uv.lock`）與 changelog 片段不是聚合檔，已存在時仍須寫錨點。

以下為節錄，實際須寫齊每個核對項代號：

```text
甲1｜通過｜規格與〈輸出格式〉節現行內容相同
甲5｜不適用｜驗收命令只需要 pytest
錨點｜lib/report.py｜def render_table
新建｜tests/test_report.py
移除｜render_rows
```

### 移除或改名的符號

每個 `移除｜<符號>` 行，命令在基準 commit 以 `git grep -lwF` 查引用該符號的檔。命中檔不在 `where.files` 時拒絕標記並列出檔名；只需讀不需改的檔加 `::read` 列入即可。

- **查詢範圍**：受版控的程式與設定檔。文件類（`.md`、`.markdown`、`.rst`、`.adoc`）與二進位檔不查；`.txt`、`.mdx` 照查。
- **查不到的檔**：`.gitattributes` 標為 `-diff` 或 `binary` 的檔按二進位處理，不查。這類檔的引用要自行確認。
- **只寫名稱**：符號含空白或括號時報格式錯誤，例如寫 `alpha`，不寫 `def alpha` 或 `alpha()`。
- **衍生寫法各寫一行**：同一名稱的不同寫法分別比對，例如 `dry_run` 與 `--dry-run` 寫兩行。
- **比對方式**：整詞的固定字串。建構處、讀取處，以及以字串寫出名稱的地方都算命中。符號可以是函式、常數、類別、欄位或以字串引用的名稱。
- **查無即拒絕**：基準中沒有任何程式或設定檔含該符號時視為拼寫錯誤。只出現在文件的名稱不寫移除行。
- **查詢失敗即拒絕**：`git grep` 結束碼非 0 且非 1、stderr 有輸出（例如讀不到物件），或無法執行時，列為未過，不當成沒有引用。
- **缺行只提示**：`how.strategy` 含刪除、移除、改名字樣而紀錄沒有任何移除行時，在 stderr 印一行 `[mark-prepared] 提示：…`，不影響結束碼。
- **寫法**：`移除｜無` 不可與符號行同時出現；符號不可空白或保留 `<…>` 佔位字。

### 驗證清單

分兩段：先驗證票與紀錄，全部通過後才核對前置檢查。`--dry-run` 一律執行前置檢查，但第一段未過時不核對豁免行，只列出非 pass 項；檢查拋出例外時照樣列為未過。同一段內一次列出全部未過項目，不在第一項停下。任何一項未過，票面不變。

| 對象 | 未過的情形 |
|------|-----------|
| 票 | 不是 pending 的 IMP 票；票面沒有 Problem Analysis 章節 |
| 執行位置 | 在 linked worktree 內執行。基準以主線為準，須在主 checkout 執行 |
| 基準 | commit 不存在，或不是主 checkout HEAD 的祖先。此時核對項、路徑、錨點、新建、聚合都不查，修正基準後要再跑一次 |
| 紀錄格式 | 不認得的行、核對項或豁免項重複、錨點缺路徑或字串、新建缺路徑、豁免缺 id 或理由、豁免理由整段仍是 `<…>` 佔位字、移除行缺符號或仍是佔位字、`移除｜無` 與符號行並存、符號含空白或括號 |
| 移除符號 | 引用檔未列入 `where.files`；符號在基準的程式與設定檔中查無；引用查詢失敗 |
| 核對項 | 缺代號、結果不是通過或不適用、依據空白 |
| 路徑寫法 | 目錄宣告、萬用字元、指向 repo 之外、不是正規寫法 |
| 錨點 | 指向的檔不是本票寫入檔；既有寫入檔缺錨點；字串不在基準內容中；寫入檔在基準之後才出現 |
| 新建 | 宣告新建的路徑已存在；寫入檔不存在且未宣告新建（repo 內有同名檔時一併列出） |
| 聚合 | 既有寫入檔全為聚合檔而沒有理由 |
| 前置檢查（第二段） | fail 項沒有豁免行；豁免行的 id 當次不是 fail；檢查本身拋出例外 |

### 前置檢查與豁免

第二段執行 `dispatch-validate` 與 `dispatch-readiness` 的全部檢查，只看 fail 項；warn、info 不影響標記。各項的判準與修法見本檔〈track dispatch-validate 子命令〉〈track dispatch-readiness 子命令〉，檢查項 id 由 `--dry-run` 列出。

遇到 fail 項時先判斷它說的是不是事實：

- **屬實**：修正票面後重跑，不寫豁免行。例如寫入集為空，補上 `where.files`。
- **誤報**：在紀錄加豁免行，理由寫明為什麼不成立。例如 acceptance 本來就要寫 `{version}` 這個字面，被樣板偵測當成未填：

```text
豁免｜validate.acceptance-placeholder｜{version} 是要驗證的輸出字面，不是未填的樣板
```

第一段通過而 fail 項缺豁免行時，stderr 會帶出該項 id 與整行格式，換上理由即可使用；第一段未過時，只有 `--dry-run` 會在 stdout 列出 id。

- **豁免只對當次的 fail 項有效**：票面改好後，該項不再是 fail，留著的豁免行會使標記被拒，須移除。
- **目錄級宣告不可豁免**：第一段已先拒絕，加上 `readiness.directory-declaration` 的豁免行也不會通過。改列精確路徑。
- **豁免行是紀錄的一部分**：寫進〈備妥核對〉子節，並計入 `prepared_fingerprint` 的紀錄段。

### 寫入內容

- frontmatter 的 `prepared_commit` 與 `prepared_fingerprint`，語意見 `field-semantics.md`〈prepared_commit 與 prepared_fingerprint 欄位語意〉。
- `## Problem Analysis` 下的 `### 備妥核對` 子節：基準、核對者、時間與紀錄全文。重標時整節覆寫，只保留一份；手寫在其中的文字會遺失。
- 寫入後自動提交票檔。

### Exit code

| Exit code | 意義 | 處置 |
|-----------|------|------|
| 0 | 已標記、已清除，或 `--dry-run` 驗證全部通過 | 無 |
| 1 | 驗證未過（`--dry-run` 相同）、`--as` 為空白或多行、標記時缺 `--at-commit` 或 `--record`、`--clear` 與互斥的旗標併用，或票無法載入 | 依 stderr 逐項處理後重跑；前置檢查的誤報寫豁免行，其餘修不了的不標記 |
| 2 | 命令列無法解析，例如缺 `--as` 或有不認得的旗標 | 對照用法改正 |
| 75 | 票面已寫入，但自動提交失敗 | 不重跑標記；依 stderr 的說明提交票檔 |

### 判定紀錄

票載入後的每次嘗試（含 `--dry-run`、`--clear`）都在 hook 日誌目錄的 `cli-prepared-decisions.jsonl` 追加一筆，欄位為 `timestamp`、`ticket_id`、`command`、`result`、`failed`、`as`、`base_commit`、`ticket_fingerprint_changed`、`exempted`。`result` 的值為 `written`、`rejected`、`dry-run`、`cleared`；`failed` 為未過訊息的清單；`exempted` 為驗證全部通過時被豁免的檢查項 id，沒有豁免或有未過項時為空清單。`dry-run` 不分通過與否，以 `failed` 是否為空區分。`dispatch` 的備妥判定也寫進同一個檔，以 `command` 區分。寫入失敗只在 stderr 警告，不影響結束碼。

---

## track prepared-status 子命令

列出 pending 實作票的備妥狀態。唯讀：狀態在讀取時計算，不回寫票面。

### 用法

```bash
ticket track prepared-status                              # 所有 active 版本，已選入或已標記的票
ticket track prepared-status --version <version> --all    # 該版本所有 pending 的 IMP 票
ticket track prepared-status --ids <ticket_id>,<ticket_id>
ticket track prepared-status --format ids
```

| Flag | 說明 |
|------|------|
| 不帶範圍旗標 | pending 的 IMP 票中，`scope_blocker` 非空或已有 `prepared_commit` 者 |
| `--all` | 版本內所有 pending 的 IMP 票 |
| `--ids` | 只列指定的票，不套用預設範圍，依輸入順序列出，重複的票號只列一次；可重複給或以逗號分隔，與 `--all` 互斥 |
| `--version` | 指定版本（預設為所有 active 版本；`--ids` 時不使用） |
| `--format` | `table`（預設，末列為各狀態張數）、`ids`（一行一個票號）、`yaml`（`id`、`code`、`reason`、`changed_files`、`base_commit`） |

找不到或無法解析的票在 stderr 警告，不列入，也不計入合計。

### 狀態代號

由上而下判定，先命中者為準。比較端固定為主 checkout 的 HEAD，在 linked worktree 內執行也一樣；工作區未提交的變更不計。

| 代號 | 名稱 | 條件 | 建議處置 |
|------|------|------|---------|
| `na` | 不適用 | 不是 pending 的 IMP 票 | 無 |
| `none` | 無狀態 | 沒有 `prepared_commit` | 逐項核對後標記 |
| `invalid` | 格式錯誤 | 有 `prepared_commit`，但它的值無效、缺 `prepared_fingerprint`，或〈備妥核對〉子節不存在、含無法解析的行 | 重新標記 |
| `unknown` | 無法判定 | 基準 commit 不存在、不是 HEAD 的祖先，或 git 執行失敗 | 先排除原因；基準已不在主線上時重新核對並標記 |
| `outdated` | 過期 | 見下表 | 重新核對後標記 |
| `changed` | 有變動 | 寫入檔在基準與 HEAD 之間有內容差異（聚合檔與本票票檔不計） | 不必重標；開工時留意變動的檔 |
| `ok` | 備妥 | 以上皆非 | 核對仍有效；`blockedBy` 是否已完成要另外確認，本命令不查 |

過期原因依下表順序判定，只回報第一個命中的；修好一項後重跑，可能再出現下一項。

| 過期原因（`reason`） | 說明 | 條件 |
|----------------------|------|------|
| `fingerprint` | 票面在核對後被修改 | `what`、`where.files`、`how.strategy`、`acceptance` 或核對紀錄與標記時不同；勾選驗收與調換 `where.files` 順序不算 |
| `anchor` | 錨點消失 | 任一錨點字串已不在 HEAD 的該檔內容中 |
| `new_path_exists` | 宣告新建的路徑已存在 | 該路徑在 HEAD 已是檔案 |
| `dependency` | 依賴在核對後完成 | `blockedBy` 的票，完成時間晚於基準 commit 的時間 |

`table` 顯示說明文字，`yaml` 的 `reason` 保留代號。

### Exit code

參數合法時恆為 0，與列出的狀態無關；要判斷個別票的狀態，讀 `--format yaml` 的 `code`。旗標用法錯誤（例如 `--ids` 與 `--all` 併用）為 2。

---

## track dispatch-check 子命令

檢查 `.claude/dispatch-active.json` 是否有活躍派發，取代人工手動讀檔判讀。

### 用法

```bash
ticket track dispatch-check
```

不帶參數時只做檢查（`--prune`、`--release`、`--release-idle` 見下方各節）；讀取當下（依「Ticket 狀態與程式碼提交的 root 分離」節同一套 root 解析規則，統一指向主倉庫）的 `.claude/dispatch-active.json`。

### 判定規則

| 情境 | 輸出 | Exit code |
|------|------|-----------|
| 檔案不存在，或存在但 `dispatches` 為空陣列 | `[PASS] 無活躍派發，可繼續` | 0 |
| `dispatches` 非空 | `[WARN] 有 N 個活躍派發：` + 逐筆列出 `agent_description` / `ticket_id` / `dispatched_at` + 新鮮度標註（見下） | 1 |
| 檔案讀取失敗、JSON 格式錯誤、或 root/`dispatches` 結構不符 | `[FAIL] ...`（stderr） | 2 |

**新鮮度標註**：逐筆條目末尾附年齡標記，沿用 `track_dashboard.DEFAULT_STALE_THRESHOLD_MIN`（60 分鐘）同一新鮮度慣例——距今未逾 60 分鐘標 `(Nmin)`，逾閾值標 `[STALE Nmin]`。`dispatched_at` 缺失、格式錯誤或為未來時間時不猜測、不標記（fail-safe，年齡欄留空）。`[STALE]` 筆數 > 0 時，`[WARN]` 清單後另加一行彙總：`[WARN] 其中 N 筆逾 60 分鐘未見更新（[STALE] 標記），可能為遺留記錄，建議對照 track sessions 或執行 dispatch-check --prune（僅清理 session 確認不存在的條目）`。

**WARN 後下一步**：收到 `[WARN]` 時對照每筆條目的新鮮度標註與 `ticket track sessions` 的存活 session：`(Nmin)` 未逾閾值（該 agent 尚有機會回報）則暫緩新派發；`[STALE Nmin]` 且對應 session 已不存在，屬正常應由 `subagent-stop-dispatch-cleanup-hook.py`（SubagentStop 觸發）清除的殘留條目未被清除，改執行 `ticket track dispatch-check --prune` 交叉比對 pm-registry 清理，不再逕自手動改 `.claude/dispatch-active.json`（見下節）；不逕自視為「有活躍派發」而延後派發。

### `--prune`：清理「[STALE] 且 session 不存在」的條目

```bash
ticket track dispatch-check --prune
```

取代原「見 `[STALE]` 手動清理 `.claude/dispatch-active.json`」的無痕跡做法。判定條件為 AND：(1) 條目已標 `[STALE]`（見上方新鮮度標註）；(2) 條目 `session_id` 非空、且不在 `pm-registry.json`（`ticket track sessions` 同一來源）的 session 集合內。

| `session_id` 狀態 | 處置 |
|------|------|
| 非空，且不在 registry 內 | 判定為「不存在」，清理 |
| 非空，且仍在 registry 內（即使 registry 內該 session 本身標 STALE） | 保留——heartbeat 慢但仍存活的 agent，不可誤判為不存在 |
| 空字串（無 session_id，舊格式條目） | 保留——無法歸戶，不可判定 |
| registry 讀取失敗（git 不可用 / 檔案缺失 / 解析失敗） | 保留全部條目——無法判定時保守不清理，輸出 `[INFO] --prune：pm-registry 不可用，無法判定 session 是否存在，本次不清理` |

清理結果雙通道輸出：stderr 逐筆列出 `agent`／`ticket`／`session_id`／`dispatched_at`，同時寫入 `.claude/hook-logs/dispatch-check-prune/dispatch-check-prune-{YYYYMMDD}.log`（`INFO` 級別，供事後稽核，符合可觀測性規則 4）。無符合條件的條目時輸出 `[INFO] --prune：無符合「[STALE] 且 session 不存在」條件的條目`，不誤報為已清理。清理後若 `dispatches` 歸零，回傳 `[PASS]`（exit 0）；仍有剩餘活躍派發則照常輸出 `[WARN]`（exit 1）。

### `--release <agent_handle|agent_id>`：明示放棄恢復本 session 的代理人

```bash
ticket track dispatch-check --release <agent_handle|agent_id>
ticket track dispatch-check --release-ticket <ticket_id>
ticket track dispatch-check --release-idle
```

代理人回合結束後仍可能被 SendMessage 恢復並寫檔，所以回合結束不會移除條目；本 session 的條目只能等 24 小時 TTL（綁票條目另可隨 `ticket track complete`、`batch-complete`、`close` 清除），期間守衛持續把它算成並行中。PM 確定不再恢復某個代理人時，用本旗標移除其條目，有無 `ticket_id` 條件相同。被移除的條目留下釋放紀錄（保留 24 小時）；之後若仍以 SendMessage 恢復該代理人，`active-dispatch-tracker-hook.py`（PostToolUse，matcher `SendMessage`）會把條目放回，恢復期間的寫檔仍在守衛視野內。

| 條目狀態 | 處置 | Exit code |
|------|------|-----------|
| 本 session、回合已結束、非 isolation=worktree | 移除並留下釋放紀錄，輸出 `[OK] 已釋放 ...` | 0 |
| 找不到符合的 `agent_handle`／`agent_id` | 保留，`[REFUSED] 找不到 ...` | 1 |
| 屬其他 session | 保留，`[REFUSED] ... 屬其他 session` | 1 |
| 本 session 有多筆符合 | 保留，`[REFUSED] ... 請改用 agent_id 指定` | 1 |
| isolation=worktree（`branch_name` 為 `worktree`） | 保留——`isolated-subagent-main-write-guard-hook.py` 依此條目判定隔離代理人身分 | 1 |
| 回合仍在進行（`turn_ended_at` 為空） | 保留——釋放會讓守衛立刻看不到執行中的代理人；卡住不結束的回合由 1 小時回合中 TTL 回收 | 1 |
| 取不到目前 session_id、狀態檔讀取失敗或結構不符 | 不改動狀態檔，`[FAIL] ...`（stderr） | 2 |

**`--release-ticket <ticket_id>`**：一次處理本 session 該票的所有條目（協調票常掛多筆），判準、釋放紀錄與恢復方式同上表。已釋放者逐筆輸出 `[OK]`；回合未結束、屬其他 session、isolation=worktree 者保留，逐筆輸出 `[KEPT]` 與原因。至少釋放一筆時 exit 0；沒有釋放任何一筆（找不到該票條目或全部保留）時 exit 1；exit 2 條件同上表。與 `--release` 互斥。

**`--release-idle`**：一次處理本 session 所有沒有 `ticket_id` 的條目（綁票條目隨票結案清除，不在範圍內）。回合已結束且非 isolation=worktree 者釋放，逐筆輸出 `[OK]`；回合未結束、isolation=worktree、沒有 `agent_id`、本 session 同一 `agent_id` 有多筆者保留，逐筆輸出 `[KEPT]` 與原因。他 session 的條目不列出、不改動。exit 0（含沒有可釋放者）；exit 2 條件同上表。釋放紀錄與恢復方式同上。與 `--release`、`--release-ticket` 互斥。

**未提交變更提醒**：`--release` 與 `--release-ticket`釋放綁票條目時，若條目宣告的檔案在主倉庫有未提交變更，另輸出一行 `[WARN]` 列出檔案；不影響釋放與 exit code。linked worktree 內的未提交變更不在查詢範圍。

**背景工作完成而恢復的代理人**：這條恢復路徑不經 SendMessage。條目改由 `released-dispatch-restore-hook` 放回：它排在 PreToolUse:Bash 分派群組第一位，在該代理人第一次呼叫 Bash 時，以 payload 的 agent_id（完全相等）比對釋放紀錄，早於 `bare-commit-guard` 與 `workspace-wipe-guard` 的判定。剩下的缺口：代理人在第一次呼叫 Bash 之前，只用 Edit／Write 寫檔的期間，不在派發清單上。`[OK]` 訊息後固定附一行 `[WARN]` 說明這段缺口。

參數與 SendMessage 的 `to` 都接受 `name [ref]` 形式，比對前剝除 `[ref]` 後綴。session_id 依 `CLAUDE_CODE_SESSION_ID` 環境變數、其次 registry 內唯一的 FRESH session 解析。釋放結果寫 stderr，並寫入 `.claude/hook-logs/dispatch-check-prune/`。帶 `--release`、`--release-ticket` 或 `--release-idle` 時不做活躍派發評估。

### 與 track dispatch-validate 的差異

`dispatch-check` 檢查的是**協調狀態檔案**（是否有其他派發正在進行，用於避免同時派發衝突）；`dispatch-validate`（見上節）檢查的是**單一 ticket 的派發合理性**（Context Bundle 自動填料是否可信）。兩者職責正交，可能同時需要在派發前執行。

### 設計約束

Exit code 2（IO 或 JSON 格式錯誤）刻意保守判定為 NO-GO，供 Hook 程式化判定；本命令只加格式化輸出與 exit code，不改變既有的「讀檔 + 判斷 dispatches 陣列空/非空」判定規則。

---
