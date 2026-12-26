# ticket 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`pyproject.toml` 的 `[project].version`、`ticket_system/__init__.py` 的 `__version__`，各處必須相等。規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 2.59.1（2026-12-26）— 本版變更：

- **並行期票務提交不再輕易放棄**：HEAD 被並行推進（CAS 拒絕）時與鎖競爭分開計次，短暫等待後以新 HEAD 重建，前 3 次必做，其後在 60 秒內至多重試到第 20 次；`track commit` 也在命令內重試。無關分支的過期 ref 鎖不再使 CAS 拒絕第一次就失敗。
- **重試沿用守衛預驗證**：同一行程內變更內容與提交訊息相同、路徑全屬票務檔（`docs/work-logs/` 下的票檔、版本工作日誌、topic-assignments.txt）且前次結果乾淨時，不重跑內容守衛；其他情形照常重跑，守衛的拒絕條件不變。
- **鎖競爭退避加隨機量**：等待秒數乘上 0.5 至 1.5 的隨機係數，避免並行者同步重撞。
- **重試日誌加失敗類別**：`reason=` 之前多一欄 `class=cas|lock|other`。
- **worktree 文件**：`HEAD 被並行推進` 一列不再宣稱重試預算與 ticket skill 相同，預算本身不變。
- `complete` 與票面寫入命令的自動提交最終失敗時留下接手標記，由 Stop hook 依標記提交票檔與工作日誌行；`complete` 在此情況加印「尚未入庫」。
- Stop hook 排除的票檔中，status 為 completed 者改寫 stderr。
- **complete 檢查同名分支是否已合入 main**：本機分支 `feat/<票號>` 尚未合入 `main` 時，`ticket track complete`／`finish` 以結束碼 1 阻擋，`--force` 不旁路。要在合入前完成時加 `--unmerged-ok <理由>`，理由記入 hook-logs。沒有同名分支或已合入時行為不變；git 查詢失敗時印警告並放行。
- **completed 票可退回 in_progress**：`ticket track restore <id> --reason <理由>` 除 closed 票外也接受 completed 票，用於 complete 之後合併失敗或誤結案。清除 `completed_at`，body 的 Completion Time 與 Review Status 改回待填值，工作日誌追加還原行並與票檔同一個提交；`blockedBy` 含本票且仍可執行的票會列出提示。
- `ticket track dispatch-check --release` 不再拒絕綁票條目：本 session、非 isolation=worktree、回合已結束即可釋放。新增 `--release-ticket <ticket_id>` 一次釋放該票的條目；宣告檔案有未提交變更時列出 `[WARN]`。
- 主線程編輯守衛的「檔案正在被代理人處理」提醒，不再計入回合已結束的派發條目。
- `claim --as`：進行中的票由最近一筆派發指名的代理人接手 `who.current`；派發日誌新增 `對象=<代理人>` 欄。
- **hook 逾時與代理人內的 hook 失敗會轉告模型**：轉告 hook 增收逾時紀錄（`hook_cancelled` 且 `timedOut`），主 session 另讀代理人 transcript；`ticket track hook-liveness` 以 uuid 去重並分列逾時筆數。
- **`multi_view_status` 接受清單項寫法**：`- multi_view_status: skipped` 不再被判為缺標註；gate、`complete` 警告與 `fix-multi-view-status` 共用同一定位，多行並存時以最後一行為準，code fence 與 HTML 註解內的行不計。
- **`fix-multi-view-status` 遇多行改寫最後一行**：不再要求 `--match`，其餘行印出「未改寫」。
- **非法值警告列出命中原文與修正命令**：仍不阻擋。
- **搬移 blocked 票時重算解鎖**：`ticket migrate` 搬移時，前驅皆已結案的 `blocked` 票改為 `pending`（`--dry-run` 一併列出），查不到前驅時維持 `blocked` 並印出票號。`ticket track audit-version` 新增檢查，列出前驅皆已結案仍為 `blocked` 的票，有命中時結束碼 1，`--fix` 不處理。
- **IMP 票結案時提示審查者身份**：Solution 沒有 `審查者：<名稱>` 行，或名稱只有執行者本人時，`complete`／`finish`／`batch-complete` 與 acceptance-gate 清單第 9 項輸出警告，不阻擋、結束碼不變。
- **`batch-complete` 補上執行期警告**：通過阻擋檢查的票與單張 `complete` 輸出同一組警告（含 ANA `multi_view_status`）。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **where 的錯誤輸入改為拒絕**：`set-where` 的位置參數含 `/` 或副檔名而無法判定為路徑清單、或是路徑清單又另給 `--files` 而沒有 `--layer` 時，結束碼 1 且票檔不寫，提示改用 `--files` 或 `--layer`。`set-where` 與 `create --where-files` 以直線分隔時拒絕，並附改用逗號的命令。原本以位置參數寫入含 `/` 的層級描述（例如 `Presentation/UI`）改用 `--layer`。`Node.js`、`.claude` 這類以副檔名樣式結尾的層級名稱以位置參數給時同樣會被擋，改用 `--layer`（tarrragon/claude#55）。
- **根票自動選版沿用來源票版本**：帶 `--source-ticket` 時取來源票的現行版本；該版本已凍結或完成時取其溢出目標。
- **新功能歸最近的未凍結 minor**：不再跳過規劃中的 minor；新功能的凍結溢出與發版前移只取 patch 為 0 的後繼。只登記了 patch 後繼時目標改為 minor+1，須先登記該版本。
- **根票輸出選定版本與依據**：`[版本] 選定 <版本>（<依據>）`，取代原「建議版本」一行。
- **協調票免版本凍結檢查，未凍結版本帶 `--scope-blocker` 有警告**：`ticket create --coordination` 建到已凍結版本不再被擋（協調票不計入版本範圍）。版本未凍結而帶 `--scope-blocker` 時照常建票並提示這個阻擋只在發該版本時檢查（tarrragon/claude#55）。
- `batch-complete` 與 `close` 執行與單張 `complete` 相同的結案後處理：解鎖 blocked children 與 blockedBy 引用者（併入同一筆提交）、清除該票的派發紀錄。
- `dispatch-check` 新增 `--release-idle`：批次釋放本 session 沒有票號、回合已結束、非隔離派發的條目。
- `ticket track append-log` 的位置參數內容為空或僅空白時拒絕寫入（結束碼 1，原為 0）。
- `ticket track commit` 的 `-m` 任一段為空或僅空白時拒絕提交（結束碼 1）；給多個 `-m` 時各段以一個空行相接，不再只留最後一段。
- 票務命令與 Stop hook 自動提交成功時，轉印 reference-transaction 守衛寫到 stderr 的提醒與「內部錯誤已放行」訊息（原本只有 `ticket track commit` 轉印）。
- 票務提交失敗的補救指令依成因區分：形似字檢查擋下時附核對說明與 `[skip homoglyph]`，其他內容守衛要求先修正內容；守衛與 CAS 失敗的多票寫入改為每票一條 `ticket track commit`；指令不再列出工作區與 HEAD 皆不存在的路徑。
- `migrate` 未入庫的來源票時只提交新檔，不再以結束碼 75 結束。
- CAS 失敗訊息不再引導手動完成；派發寫入票面的 Commit 規範新增鎖檔與 `update-ref` 禁令。
- `index.lock` 診斷條文與 system-misjudgment GW-1 判讀標準改為：代理人不刪鎖檔、停手回報，殘留由主線程清除。
- **結案後自動清理已交付的 worktree**：`ticket track complete`／`finish`／`batch-complete` 在票面提交成功後，移除該票可清的 `feat/<票號>` worktree 與分支（判定沿用 `worktree cleanup --if-removable`）；不可清時印理由。票面提交失敗、`--no-stage` 與 `close` 只印出仍存在的 worktree 路徑。清理失敗不改變結案結果與結束碼。派發紀錄改在清理判定之後清除。票已 completed 而重跑 `complete` 時會清掉該票殘留的派發紀錄。`.gitignore` 排除的檔案（例如 `.env`、`scratch/`）不擋清理，會隨 worktree 一起刪除且不列出；不想自動清理時，結案前以 `git worktree lock <路徑>` 鎖住該 worktree，或把要留的檔案移到 worktree 以外。
- `ticket create` 的 issue 查重移到取得配號鎖之前執行，各 session 建票只在配號與寫檔時互相等待；撞號換號共用同一次查重結果。
- **`ticket track conflicts --for`／`--among` 對未比對的票不再印無衝突**：指名的票不受版本範圍限制，依票檔載入。查無此票、票檔讀取失敗或狀態不是 pending／in_progress 時，stderr 指名並以結束碼 2 結束（原為 0），json 帶 `unresolved`。全量模式不變。〈開線與分線〉改以 `ticket track runqueue --format=dag` 與 `ticket track conflicts --among` 產生前驅與同檔關係。
- `ticket create` 的重複偵測不再把 `--source-ticket` 指定的來源票列為重複。衍生票標題為來源票標題加編號時可直接建立，不需 `--allow-duplicate`。同一來源的其他衍生票、無關聯的相似票、`--discovered-during` 指定的票仍照常比對。
- **`ticket track hook-liveness` 查得到 skill 內的 hook**：以檔名查詢時會找各 skill 的 hooks 目錄（多個同名時不擇一，列出候選），`HOOK_NAME` 由其他模組匯入時也能解析。
- **`--since` 接受時區**：`Z` 與 `+08:00` 等寫法換算為本地時間；晚於現在時在 stderr 警告，不再判定 hook 未觸發。
- **python-environment-guard 的未預期例外不再以結束碼 0 結束**：改為結束碼 1，stderr 與日誌留紀錄。
- **uv-tool-staleness-check 只產生一個日誌目錄**：日誌名稱與執行紀錄名稱一致。
- 防護類 hook 票的觸發驗證範本、閘門缺證據訊息與 `.claude/references/hook-system-operations.md` 增列行為不變重構的證據寫法：同一組輸入（至少含一個會觸發判定的輸入）跑修改前後版本、輸出相同，並附修改後版本的檔案路徑與 `git hash-object` 值。hook-logs 日誌行仍為必要，閘門判定不變。
- 結案檢查（必填章節、自檢結果、Phase 4 審查、spawn 一致性、multi_view_status、防護類 hook 證據）的章節擷取認得 code fence：fence 內的 `## ` 行不再截斷章節。共用定義在 `.claude/lib/markdown_sections.py`。
- **五個漏收的測試檔搬到所屬套件的 tests/ 目錄**：原位置不屬任何套件的收集範圍，測試不會被執行。branch-worktree-guardian 同時補上 dev 依賴群組，讓套件環境有 pytest。
- **complete 在 CLI 內執行全部阻擋檢查並一次列出**：`ticket track complete`／`finish`／`batch-complete` 原本只由 PreToolUse hook 執行的檢查（防護類 hook 票必含項、協調票用戶待辦、ANA／DOC spawn 落地、Phase 4 審查證據、實驗器材殘留、技術債務未附票號）改由 CLI 也執行。任一未滿足即結束碼 1、票不變，並連同同名分支合入、驗收、必填章節與自檢、未完成 children 一次列出。腳本呼叫、同鏈串接與批次不再略過。
- **close --reason goal_achieved 的曾開工 IMP 票須有 Phase 4 審查證據**：`started_at` 非空且缺證據時結束碼 1；未開工的票與其他 reason 不變。
- **判定行記錄旁路旗標與未執行**：`ticket-complete-gate` 判定行末尾加 `bypass=`；收集器整體沒有執行（套件匯入失敗或票檔讀不到，放行）時加 `collector=not_run`，無其他未滿足項時 `result=not_run`。
- **ANA spawned 確認移到全部檢查通過之後**。
- **誤擋量測**：受檢 457 張（v3.9 至 v3.11 已完成票），命中 14 張，現行 hook 單獨執行時也全部擋下，誤擋 0 張。
- 票務提交成功但共用 index 同步失敗時留下待補標記，由下一次成功的票務提交或 Stop hook 重做同步。
- **認領拒絕目錄級寫入宣告**：`ticket track claim` 與 `batch-claim` 對 `where.files` 的目錄級寫入宣告拒絕認領，判定與 `dispatch` 相同；`dispatch` 被擋時不再寫派發日誌。處置：改列精確檔案，或在目錄後加 `::read`。
- `ticket track append-log --replace` 會移除有內容的人寫 H3 子節時，結束碼 1、列出子節且不寫入；加 `--confirm-drop <理由>` 才寫入。
- `ticket track set-how`（位置參數與 `--strategy`）會刪除進行中票的既有句子時，同樣要求 `--confirm-drop <理由>`。
- 確認刪除時，理由與被刪項目記入票面 Problem Analysis〈契約變更紀錄〉，並寫一行到 `hook-logs/ticket-overwrite/ticket-overwrite.jsonl`。
- `ticket track complete` 與 `batch-complete` 結案時，於 stderr 列出仍有未提交修改（含未追蹤）的寫入宣告檔；只警告，結束碼與票的寫入不變。
- hook 票的驗收範本不再對已有同義條目的類別重複追加（觸發驗證、載入確認、載入與執行確認、異常時放行、異常時阻擋）；第四條只看 how.strategy 是否有盤點表。
- `set-where` 移除 hook 路徑（或票型不適用）時撤回仍未填寫的範本條目並印出條數；已改寫的條目保留。
- `create`、`set-where` 與結案閘門共用 `requires_hook_evidence` 判定「要不要四項證據」，非 IMP 票經 `set-where` 不再被追加範本。
- `set-how` 以位置參數寫入格式不符的盤點表時，輸出與 `--strategy` 相同的警告。
- `create --blocked-by` 與 `track set-blocked-by` 拒絕依賴自己的祖先票（`BLOCKED_BY_ANCESTOR`）；循環檢查把父票等未完成子票的關係一併納入。
- `set-blocked-by` 覆寫與 `--remove` 列出被移除的項目；寫入後會清空既有依賴時須加 `--confirm-empty`，否則拒絕寫入。
- **巢狀子 repo 的實作票可以派發**：prompt 的絕對路徑全部位於同一個子 repo（在根 repo 目錄下、有自己的 `.git`）的非保護分支 linked worktree 時，不帶 isolation 的派發改為放行，票號先查子 repo 票庫。帶 isolation 時照舊放行並提示改為不帶 isolation。子 repo 主工作樹、保護分支、與根 repo 產品碼混合的目標仍擋下。子 repo 派發的目標須全部寫成該 worktree 內的絕對路徑：prompt 另含相對路徑、`~`、環境變數、`file://` 等寫法時擋下。
- 同一命令先寫票面再 `complete`：CLI 所在 checkout 含結案檢查時，acceptance-gate 與 phase4-decision 兩支 hook 改由 CLI 於執行當下判定，不再以寫入前的票面阻擋。結案命令帶 `--project`／`--directory` 或以路徑呼叫 `ticket` 時不交接。
- acceptance-gate 匯入收集器失敗時以非 0 結束，不再視為檢查通過。
- 單獨執行 `complete`：acceptance-gate 一次列出全部未滿足的阻擋項。
- **建票提交失敗時的補救指令逐行列出**：新票、被回填的來源票或父票各一行 `ticket track commit`，本次追加的主題對照併入新票那一行，新增的主題名另列一行；修正前只列新票，照抄執行後其餘檔案留在工作區未提交。
- **Windows 上逾時終止改為結束行程樹並回報逾時**（tarrragon/claude#223）：沒有 `os.killpg` 的平台，逾時原本拋 `AttributeError` 且子程序未終止；現在以 `taskkill /T /F` 結束行程樹（失敗時退回只終止直接子行程）後回報逾時。該路徑沒有寬限期，git 可能留下 `index.lock`。有 `os.killpg` 的平台行為不變。
- `ticket create` 在寫檔前輸出一份最相近既有票清單（最多 5 張，跨未完成版本），取代原本的同版本相似度警告與建票後的 where.files 重疊提示；`--dry-run` 輸出相同清單。
- 查重紀錄的 issue 命中行改以「- 僅列出：#N」開頭。

**Version**: 2.59.0（2026-12-24）— 收緊：`ticket track mark-prepared` 核對移除或改名符號的引用檔。
- 紀錄文法新增 `移除｜<符號>`（可多行）與 `移除｜無`，`--record` 的 help 同步列出。
- 每個符號在基準 commit 的程式與設定檔查引用；有引用檔未列入 `where.files`（含 `::read`）、符號查無、或查詢失敗時拒絕標記。
- 移除行只收名稱，含空白或括號即格式錯誤；`.txt`、`.mdx` 照查；`git grep` 有 stderr 輸出視為查詢失敗。
- 缺移除行不拒絕；`how.strategy` 提到刪除、移除、改名時在 stderr 提示。已標記的票不受影響。

測試：`tests/test_track_mark_prepared.py`、`tests/test_prepared_record.py`。

**Version**: 2.58.4（2026-12-24）— 文件：縮減 `SKILL.md`，命令行為不變。
- 子命令路由表不再重列 `track-command.md` 的章節名，改指向該檔檔頭的「本檔章節」；路由表前言寫明這個例外。
- `track mark-prepared`／`track prepared-status` 列補上用途與範例，沒有值的欄位一律寫「—」。
- `track rename`、`track dispatch-validate`、`track dispatch-readiness`、`migrate`、`batch-create` 各列與命令層級慣例段，刪去 references 已有的細節。

**Version**: 2.58.3（2026-12-23）— 收緊：`ticket track mark-prepared` 在核對紀錄通過後另執行派發前置檢查，fail 項沒有逐項豁免時拒絕標記，結束碼 1。
- 紀錄文法新增 `豁免｜<檢查項 id>｜<理由>`；理由空白或仍是 `<…>` 佔位字、id 重複、id 當次不是 fail 都會被拒，目錄級宣告不可豁免。拒絕訊息帶出 id 與整行格式。
- 檢查拋出例外時拒絕標記。warn、info 項不影響標記；派發、認領、提交與已標記的票不受影響。
- `--dry-run` 另在 stdout 列出全部非 pass 項；`cli-prepared-decisions.jsonl` 的 mark-prepared 紀錄多 `exempted` 欄位。

測試：`tests/test_track_mark_prepared.py`、`tests/test_prepared_record.py`、`tests/test_prepared_state.py`。

**Version**: 2.58.2（2026-12-23）— 收緊（tarrragon/claude#77）：`ticket track commit` 提交 hook 檔或 `tracking_schema.py` 前，執行與 `git commit` 路徑相同的檢查。
- 清單含 `.claude/hooks/` 直接子層的 `*.py` 時跑對應測試，紅燈或逾時即拒絕提交；判定無法執行時同樣拒絕。
- 清單含 `tracking_schema.py` 而磁碟上的 JSON 過期時拒絕提交；預期內容無法計算時放行並印原因。JSON 重產後漏列入提交清單時不會被擋。
- 擋下時結束碼 1，指引為修正後重新提交，不引導改走裸 `git commit`。清單不含這兩類檔時行為不變。

測試：新增 `tests/test_track_commit_hook_file_gates.py`。

**Version**: 2.58.1（2026-12-23）— 文件：補寫備妥機制的說明，命令行為不變。
- `track-command-dispatch.md` 新增 `mark-prepared`、`prepared-status` 兩個子命令的章節與〈備妥狀態提示〉，派發日誌格式補上 `prepared=<代號>`。
- `field-semantics.md` 新增〈prepared_commit 與 prepared_fingerprint 欄位語意〉；`track-command.md` 的子命令總覽與 `SKILL.md` 路由表加上兩個子命令。

**Version**: 2.58.0（2026-12-23）— 新增：`ticket track rename <舊號> <新號>`，只換序號的改號（版本前綴、波次、層級不變）。
- 連帶改子孫票號，改寫 `children`、`parent_id`、`blockedBy`、`spawned_tickets`、`source_ticket`、`relatedTo`、`closed_by`，舊號記入 `previous_ids`，以單一 commit 入庫。
- 內文、`discovered_during`、`chain`、附屬文件的舊號只列位置；`dispatch-active.json` 與 pending handoff 只警告。
- 下列情況拒絕，結束碼 1、不改任何檔：in_progress、已有 `feat/<票號>` 分支、新號已用過、同號有多個票檔、將被改寫的票檔有未提交內容、票檔壞掉或讀不到。`--dry-run` 只列預計改動。
- 寫入途中失敗或按 Ctrl-C 會回復；提交失敗為結束碼 75，改動留在工作區。

測試：`tests/test_track_rename.py`。

**Version**: 2.57.5（2026-12-23）— 新增：`ticket track dispatch` 對已選入（`scope_blocker` 非空）或已標記備妥的 pending 實作票，在 stderr 提示未備妥、過期、格式錯誤或無法判定。只提示，不阻擋派發。
- 每張票至多一行，`--dry-run` 也會提示；備妥與有變動不提示，有變動只在 `prepared-status` 看得到。
- 派發日誌的 entry 對這些票改為 `readiness=N validate=N prepared=<代號>`；每次判定另寫一筆到 hook 日誌目錄的 `cli-prepared-decisions.jsonl`。`--dry-run` 兩者都不寫。
- 其他票的輸出與派發日誌不變；骨架與結束碼對所有票不變。

測試：`ticket_system/tests/test_track_dispatch.py`。

**Version**: 2.57.4（2026-12-23）— 修正：`ticket track close --resolved-by` 與 `set-closed-by --value` 接受搬到其他版本目錄、保留原 ID 的票。
- 先查 ID 前綴的版本，查無再全域找票檔，並核對檔案能解析、檔內 id 相符。
- 指向不存在的票仍拒絕；找到同名檔但讀不出內容或 id 不符、全域查找的模組載不進來時也拒絕，並在 stderr 說明原因。

測試：`ticket_system/tests/test_close_resolution_domain.py`、`ticket_system/tests/test_set_closed_by.py`。

**Version**: 2.57.3（2026-12-23）— 修正：`ticket track runqueue` 的 list、`--groups`、`--format=dag` 依選票判準排序，次序見 `.claude/pm-rules/work-selection-priority.md`〈選票：只讀欄位排序〉。
- 帶 `scope_blocker` 的票與擋住較多票的前置排在前面；type 不再影響次序。列出的票與結束碼不變。
- 以 `--wave`、`--topic` 篩選時，擋住的票數只計入篩選範圍內的票。
- 共用排序模組載入不到時，改依 priority 與票號排序，並在 stderr 提示。

測試：`tests/test_track_runqueue.py`、`ticket_system/tests/test_type_rank_sorting.py`。

**Version**: 2.57.2（2026-12-23）— 新增：`ticket track dispatch` 對 hook 類 IMP 票，在票面 Problem Analysis 下冪等寫入「結案前提」子節。
- 內容為盤點表三欄欄名與一列範例、Test Results 要附的證據形式（`dispatch_skeleton.HOOK_CLOSING_PREREQ_CONTENT`）。適用條件與骨架的 hook 提醒行相同；`--dry-run` 不寫入。
- 子節登記進 `CLI_MANAGED_H3_HEADINGS`，不計入分析先行檢查，`append-log` 補寫會插在它之前。
- 派發骨架逐字不變，結案閘門的判定不變。

測試：`ticket_system/tests/test_track_dispatch.py`。

**Version**: 2.57.1（2026-12-23）— 新增：`complete`／`finish` 以 `--as rosemary-project-manager` 執行，而 `who.current` 是其他具名執行者時，自動把 `who.current` 交接給 PM。
- 票面與先手動 `set-who` 再 complete 相同：原執行者與交接時間記入 `who.history`，Executing Agent 仍是實作者。手動 `set-who` 後再 complete 照舊可用。
- 不傳 `--as`、`--as` 為執行者自己、`who.current` 已是 PM 或為佔位值時不變。非 PM 的 `--as` 與 `who.current` 不符仍拒絕。complete 被驗證擋下時不改 who。
- 測試：`ticket_system/tests/test_complete_metadata_sync.py`。

**Version**: 2.57.0（2026-12-23）— 新增：`ticket track prepared-status` 子命令，列出 pending 實作票的備妥狀態、原因、變動檔數與基準。唯讀，參數合法時結束碼恆為 0。
- 預設只列已選入（`scope_blocker` 非空）或已標記的票；`--all` 列出版本內所有 pending 的 IMP 票；`--ids` 只列指定的票，可重複給或以逗號分隔，與 `--all` 互斥。
- `--format table|ids|yaml`，預設 table，末列為各狀態張數。找不到或無法解析的票在 stderr 警告，不列入。

測試：新檔 `tests/test_track_prepared_status.py`。

**Version**: 2.56.2（2026-12-23）— 新增：派發驗證 hook 在目標 IMP 票的分析章節仍為 placeholder 時提示 PM，只提示、不阻擋。
- 對象是 prompt 的第一個票號；acceptance 含測試字樣的票看 Test Results，其餘看 Problem Analysis。唯讀派發不提示。
- prompt 含「不要呼叫 ticket」「禁用 ticket CLI」等字樣時，改為明示兩者互斥的提示。
- 判定搬到新檔 `ticket_system/lib/analysis_section.py`，與 `analysis-before-edit-checkpoint` 共用；`ticket_system` 匯入失敗時只少這則提示，派發驗證的其他檢查照常。

測試：新檔 `tests/test_analysis_section.py`，以及 `.claude/hooks/tests/test_agent_dispatch_validation_hook.py`。

**Version**: 2.56.1（2026-12-23）— 文件：派發前檢查的說明對齊現行行為，命令行為不變。
- `track-command-dispatch.md` 新增〈級別的進入條件〉；補上 `dispatch-readiness` 的檢查 7、8，閾值與檢查 4、5、6 改述為不產生結束碼 2，並為結束碼 1、2 各列處置表。
- `dispatch-validate` 的規則表改為：1、2、4a 不計入結束碼，4b 為硬性失敗，5 為軟性警告；移除已不存在的規則 3。
- `SKILL.md` 路由表與 `field-semantics.md` 的消費端表同步。

**Version**: 2.56.0（2026-12-23）— 新增：`ticket track mark-prepared` 子命令，驗證實作票的核對紀錄，通過後標記備妥。
- 用法：`mark-prepared <id> --as <核對者> --at-commit <sha> --record "<多行紀錄>" [--dry-run]`；移除狀態用 `--clear`。只接受 pending 的 IMP 票，須在主 checkout 執行。
- 全部通過才寫入 `prepared_commit`、`prepared_fingerprint` 與 Problem Analysis 下的〈備妥核對〉子節，並自動提交一次；任一項未過即結束碼 1、票檔不變，stderr 一次列出全部未過的項目。
- 每次嘗試寫一筆到 hook 日誌目錄的 `cli-prepared-decisions.jsonl`；參數用法錯誤與找不到票時不寫。
- 〈備妥核對〉登記為 CLI 管理的 H3 子節：分析先行檢查點不把它當成執行者的分析，`append-log --replace` 會保留它。

測試：新檔 `tests/test_track_mark_prepared.py`；`test_analysis_before_edit_checkpoint_hook.py` 加一組標題對照。

**Version**: 2.55.19（2026-12-23）— 新增：`ticket track dispatch` 在 stderr 轉述前置檢查的 FAIL、WARN 項。
- 首行為 `[派發前檢查] <票號>：FAIL <n>、WARN <m>（完整輸出：<命令>）`，其後每項一行，FAIL 在前；INFO 與通過項不轉述。
- 派發日誌的 `readiness=N validate=N` 改由同一份結構化結果計算；stdout 骨架與派發結束碼不變。
- 行為變化：檢查 4 的 `[WARNING] …無測試路徑…` 改由轉述輸出；`--dry-run` 不執行前置檢查，stderr 不再有該警告。

測試：`ticket_system/tests/test_track_dispatch.py`。

**Version**: 2.55.18（2026-12-23）— 修正：票面沒有 Context Bundle（章節不存在或全空白）時，`ticket track dispatch` 的 normal 骨架改用不依賴它的指示句。
- 指示句改為「依票面 what、how.strategy 與 acceptance 執行流程；認領後票面若出現 Context Bundle，作為補充資料閱讀。」
- 判定與 `dispatch-validate` 的 Context Bundle 存在性檢查共用同一個函式，`--dry-run` 與正式派發一致。
- 骨架行數、結束碼、stderr 不變；有 Context Bundle 的票與 review 骨架逐字不變。

測試：`ticket_system/tests/test_track_dispatch.py`。

**Version**: 2.55.17（2026-12-23）— 新增：`ticket track dispatch` 的收尾模式旗標 `--closing {complete,report}`。
- `report` 讓 normal 骨架的收尾止於 commit 並回報 PM，供須合併後才 complete 的票使用。
- 不帶旗標時骨架與行為逐字不變。
- `--closing complete` 與 `--isolation worktree` 併用時以結束碼 1 拒絕，不寫入票面。

測試：`ticket_system/tests/test_track_dispatch.py`。

**Version**: 2.55.16（2026-12-23）— 新增：備妥狀態的判定函式 `lib/prepared_state.py`。尚無呼叫端，不改變任何命令的行為。
- `evaluate_prepared_state` 由票面與主線 HEAD 算出狀態代號：`na`、`none`、`invalid`、`unknown`、`outdated`、`changed`、`ok`。讀取時計算，不回寫票面。
- 寫入檔在核對後有內容差異為 `changed`；票面被修改、錨點消失、宣告新建的路徑已存在、依賴在核對後完成為 `outdated`，原因的說明文字在 `OUTDATED_REASON_TEXT`。
- git 執行失敗時回報 `unknown`，不當成沒有變動。

測試：新檔 `tests/test_prepared_state.py`。

**Version**: 2.55.15（2026-12-23）— 修正（放寬）：`dispatch-validate` 的規則 1、2、4a 改為資訊項，不計入結束碼；規則 3 移除，路徑存在性由 `dispatch-readiness` 檢查 5 單獨負責。派發、提交、complete 的放行結果不變。
- 結束碼改為 0 的輸入：Context Bundle 章節不存在或為空（原 2）、內容少於 50 字元（原 1）、where.files 含不存在的路徑（原 1）、acceptance 少於 3 條（原 1）。章節不存在時規則 2 為通過，不與規則 1 重複回報。
- 規則 4b（未填樣板，結束碼 2）與規則 5（UC 對齊，結束碼 1）不變。每項前綴依級別為 `[PASS]`、`[INFO]`、`[WARN]`、`[FAIL]`，總結行只列造成該結束碼的規則。
- `ticket track dispatch` 寫入派發日誌的 `validate=N` 數值隨之改變。

測試：`tests/test_track_dispatch_validate.py` 移除規則 3 的測試，新增多級別並存與門檻邊界的測試；`tests/test_dispatch_precheck.py`、`ticket_system/tests/test_track_dispatch.py` 改寫受影響的斷言。

**Version**: 2.55.14（2026-12-23）— 行為變更：`dispatch-readiness` 的結束碼 2 只留確定性項目（IMP 沒有寫入宣告、寫入集含目錄級宣告、票不存在或無法解析）。派發、提交、complete 的放行結果不變。
- 修正：閾值 1 軟上限改為大於 4 且只產生 warn；閾值 2 改計寫入集（`::read` 不計）且大於 5 為 warn；閾值 3 大於 5000 tokens 改 warn；檢查 7 的 ANA 沒有 `::write` 改 info，提示需要提交檔案時 `ticket track commit` 會拒絕。
- 收緊：新增檢查 8「目錄級寫入宣告」（`readiness.directory-declaration`）。寫入集含結尾 `/` 的路徑或既有目錄時 fail、結束碼 2；同一路徑加 `::read` 為 pass。判準與 `ticket track dispatch` 的硬擋同源。
- 總結行改由 fail／warn 項目清單產生（`_summary_line`），不再輸出「建議拆 ticket 後重新派發」。

測試：`tests/test_track_dispatch_readiness.py` 新增結束碼語意、檢查 8 與總結行的測試，並改寫受影響的既有測試；`tests/test_dispatch_precheck.py` 的 id 清單加入檢查 8。

**Version**: 2.55.13（2026-12-23）— 修正：
- `dispatch-readiness` 檢查 4、5、6 的判準修正，比對 acceptance 前先去掉 hook 驗收模板的 `<待填` 之後文字（`_strip_placeholder`）。
- 檢查 4（`readiness.test-path`）改看寫入集（`::read` 條目不計）：寫入集無測試路徑，且含程式檔（`.py`/`.dart`/`.sh`/`.js`/`.ts`/`.go`）或 acceptance 含測試類關鍵詞即 warn；details 先列命中的程式檔（最多 3 個）。測試路徑只以 `::read` 列出時由 pass 改 warn；寫入集全為文件、只有模板佔位命中關鍵詞時由 warn 改 pass。
- 檢查 5（`readiness.where-path-exists`）改依版控歷史分級：曾受版控而現已不在為 warn（details 含最後變更短雜湊），從未存在為 info（視為新建，不影響結束碼）；移除新建關鍵詞豁免。`_STATUS_TAG` 新增 `[INFO]`。
- 檢查 6（`readiness.acceptance-path-coverage`）只列解析得到既有受版控檔且未列入 where.files 者，status 由 fail 改 warn（結束碼 2 改 1），label 改「（啟發式）」；解析不到既有檔與只在模板佔位內的字樣不再列出。`check_acceptance_path_coverage` 新增選填參數 `project_root`。
- `dispatch` 的「無測試路徑」WARNING 沿用檢查 4，對寫入集含程式檔而無測試路徑的票會多出該 WARNING（派發放行結果不變）。

測試：`tests/test_track_dispatch_readiness.py` 新增檢查 4/5/6 對照與去佔位測試，並改寫 19 個受影響的既有測試；`ticket_system/tests/test_track_dispatch.py` 改寫 2 個。

**Version**: 2.55.12（2026-12-23）— 新增：備妥核對紀錄模組 `lib/prepared_record.py`。尚無呼叫端，不改變任何命令的行為。
- `parse_record` 解析核對紀錄；`validate_record` 驗證核對項齊備、錨點存在於基準 commit、新建與聚合檔宣告，並拒絕目錄宣告與非正規路徑寫法；未宣告的缺檔附 repo 內的同名檔。
- `compute_fingerprint` 計算票面段與紀錄段的指紋，不受驗收勾選與 where.files 順序影響。

測試：新增 `tests/test_prepared_record.py`，含核對項代號與 `implementation-ticket-readiness.md` 相等的檢查。

**Version**: 2.55.11（2026-12-23）— 新增（tarrragon/claude#55）：`ticket create --type ANA` 建票後，Problem Analysis 仍是佔位內容時輸出 `[提醒]` 與帶票號的 `append-log` 命令。只提示，不改結束碼、不寫票。
- 判定先移除 CLI 寫入的子節（如〈查重紀錄〉），再以 `ticket_validator._is_placeholder` 判斷（`lib/create_reporter.py`）；提示文字在 `CreateMessages`。IMP、DOC 與 `bulk-create` 不提示。

測試：`tests/test_create_integration.py` 補案例，票內容取自 `create_ticket_body`。

**Version**: 2.55.10（2026-12-23）— 新增：`ticket track set-how --strategy` 檢查產生路徑盤點表格式。只寫 stderr 警告，結束碼與放行結果不變。
- hook 類 IMP 票寫入的盤點表不被 acceptance-gate 接受時，輸出 `[WARNING] 產生路徑盤點表` 與正確格式。適用條件與建票端相同；只以位置參數寫入的形式不檢查（`commands/fields.py`）。
- 建票自動附加的第四條驗收佔位帶出三欄表頭與一列範例（`commands/create.py`）。表頭字面與 gate 訊息共用 checker 的 `_INVENTORY_TABLE_HEADER`，由測試鎖定相等。

測試：`tests/test_fields_subfield_write.py`、`tests/test_create_hook_acceptance_template.py` 補案例，含合格表、非 hook 票、唯讀宣告與 checker 無法匯入的對照。

**Version**: 2.55.9（2026-12-23）— 修正（tarrragon/claude#180）：`ticket track commit` 對 reference-transaction 輸出的處理。放行結果與結束碼不變。
- 守衛中止提交時，不再歸為環境性失敗。原本輸出「請先重跑本命令」與「可據此手動完成 CAS」，照做等於繞過守衛；改為輸出守衛訊息原文與專用指引（`lib/git_ops.py` 新增 `FAILURE_HOOK_REJECTED`，`commands/track_commit.py` 新增 `HOOK_REJECTION_GUIDANCE`）。CAS 被拒與鎖競爭的分類不變。
- 守衛訊息列出 `*.lock` 檔（如 `uv.lock`）時，不再被當成鎖競爭。原本會重試，或附上把該檔說成鎖殘骸的診斷（`_is_lock_contention`）。
- 提交成功而守衛寫了 stderr 時，全文轉印到 CLI 的 stderr。原本這段輸出被丟棄，提醒與守衛內部錯誤都看不到（`commit_files_isolated` 成功時的回傳新增 `guard_stderr`）。

測試：新增 `tests/test_track_commit_guard_warn_relay.py`（真實 git hook，含 CAS 失敗與 hook 無輸出的對照）；`tests/test_track_commit_rejection_guidance.py`、`ticket_system/tests/test_git_ops.py` 補斷言。

**Version**: 2.55.8（2026-12-23）— 重構（零行為變更）：
- `dispatch-readiness`、`dispatch-validate` 的檢查結果收斂為帶穩定字串 id 的 `PrecheckItem` 清單（`lib/dispatch_common.py`，status 含 `info`），並新增 `exit_code_for`。新增純函式 `collect_readiness_items`（7 項）、`collect_validate_items`（6 項）與彙整入口 `commands/dispatch_precheck.py` 的 `collect_precheck_items`。兩個命令的 stdout、stderr、結束碼逐字不變。

測試：新增 `tests/test_dispatch_precheck.py`（13 個 id 的值與順序、各 id 的 status、collect 不印出、`exit_code_for`）。

**Version**: 2.55.7（2026-12-22）— 行為變更（tarrragon/claude#192）：
- complete 前後的下一張票建議改依 `.claude/pm-rules/work-selection-priority.md`〈選票：只讀欄位排序〉：先排除仍有未完成前置的票，再依 P0、`scope_blocker`、priority、擋住的未完成票數、票號排序。acceptance-gate 場景 #9 與 CLI 同 Wave 建議共用 `.claude/lib/work_selection_order.py`（`hooks/acceptance-gate-hook.py`、`ticket_system/commands/lifecycle.py`）。
- 場景 #9 提示只列前幾張並附 pending 總數；complete 相關提示不再要求用 AskUserQuestion 讓用戶選票。complete 的放行與阻擋結果不變；排序失敗時略過該建議並寫 stderr 與日誌。
- CLI 印「任務鏈全部完成」時，仍有建議即一併印出。原本提早返回，沒有 `chain` 欄位的票看不到建議。
- 自動 handoff 取同 Wave 建議時，對象改為排序第一張；同 Wave 票全部被擋時不建 handoff。
- 文件：`SKILL.md` 無參數啟動流程改由 PM 依同一判準選票，不列選項問用戶；`references/track-command-query.md` 註明 runqueue 的輸出順序不等於選票順序，並移除衍生票優先的說法。

測試：新增 `tests/test_complete_next_step_order.py`（含 P0、`scope_blocker`、被擋票與跨版本前置的對照）。

**Version**: 2.55.6（2026-12-22）— 修正（tarrragon/claude#55）：
- `ticket show` 以完整 ID 內的版本查票。原本一律用活躍版本，非活躍版本的票回報找不到；版本來源改為依序取 `--version`、ID 內版本、活躍版本，與 `ticket track` 一致（`ticket_system/commands/show.py`）。
- 提交後的共用 index 同步改用 NUL 分隔輸入。原本以換行分隔，Windows 將換行寫成 CRLF，git 略過該路徑卻回報成功；`update-index` 印出 `Ignoring path` 而結束碼為 0 時改視為同步失敗並輸出既有警告（`ticket_system/lib/git_ops.py`）。Windows 行為只在 macOS 以替身模擬驗證。

測試：補完整 ID 版本解析與 NUL 分隔、`Ignoring path` 判定的案例。

**Version**: 2.55.5（2026-12-09）— 修正：`docs/todolist.yaml` 為空檔或只有註解時，`ticket create` 等讀取 todolist 的路徑不再因 `yaml.safe_load` 回傳 None 拋 AttributeError（`lib/version.py` 讀檔處一律以空 dict 續行，沒有版本時走既有的版本未偵測提示；tarrragon/claude#55 的觀測）。`lib/git_ops.py` 只更新註解：送給 reference-transaction 守衛的預驗證值仍為單行，git 2.39 在 update-ref 時多送的 HEAD 行由守衛 shim 略過（tarrragon/claude#135）。測試：新增 `tests/test_create_empty_todolist.py`（0 byte、只有註解兩種 fixture，加有版本的對照）；`tests/test_git_ops.py` 補 shim 兩行 stdin 的案例。

**Version**: 2.55.4（2026-12-04）— 修正：acceptance-gate 多票 complete 命令（如 `complete 子 ; complete 父 --force`）皆放行時，任一張的 `--force` 旁路清單併入輸出（行首標票號），不再被首張結果遮蔽；有擋取擋的行為不變。測試：新增 `tests/test_acceptance_gate_hook_multi_ticket_force_bypass.py`（含單張父 --force 與無 --force 多票的正向對照）。

**Version**: 2.55.3（2026-12-04）— 修正：`needs-context-listener-hook` 改依 argparse 語意解析 `append-log` 參數，補認 `--section=NeedsContext` 與 `--section` 旗標在 ticket ID 之前的寫法（原固定六 token 視窗漏認，PM 收不到通知）；既有寫法、其他 section、寫入失敗、佔位符 ID 判定不變。測試：`tests/test_needs_context_listener_hook.py` 新增 `TestSectionFlagForms`（含新寫法必須被認出的正向對照與既有寫法不變對照）。

**Version**: 2.55.2（2026-12-04）— 文件：`SKILL.md` 體量由約 6088 收斂至4958 tokens（skill-body-size-check-hook 估算式，門檻 5000）。外移並逐字搬入 `references/skill-body-reference.md`：batch-create 與 show 補充、PM 先 claim 再派發時的身份死結（已修復）、整版改號提示、worktree 票務寫入提醒；`SKILL.md` 留路由，子命令路由表新增該檔一列。程式行為不變。

**Version**: 2.55.1（2026-12-04）— 行為變更：`batch-complete` 補上未完成 children 檢查（比照單張 `complete` 的 Step 3.7）。父票有非 terminal children 時該張失敗、其餘照常處理；批次清單中排在父票之前且成功的子票已存檔，計入判定；批次無 `--force`，不提供旁路。測試：新增 `tests/test_batch_complete_children.py`（含子票在批次中失敗時父票被擋，與子票成功時父票通過的正向對照）。`references/track-command-update.md` 的批量操作說明已同步。

**Version**: 2.55.0（2026-12-04）— 新增 `ticket track set-lineage <id>`：事後設定或清除 `source_ticket`、`discovered_during`、`dispatch_reason`（旗標 `--source-ticket`／`--discovered-during`／`--dispatch-reason` 與各自的 `--clear-*`，設定與清除互斥，至少給一個，可同次併用）。`source_ticket`、`discovered_during` 的值須指向存在的票，不存在即拒絕且不寫入；`dispatch_reason` 為非空自由文字，清除寫回空字串。動機：ticket-file-access-guard 依位置判定後 Edit 改不到 frontmatter，三欄填錯只能 close 重建。實作 `commands/track_set_lineage.py`，`track.py` 註冊。文件：`references/track-command-update.md` 欄位對照表與命令區塊同步，dispatch_reason 列不再寫「無 CLI 命令」。測試：`tests/test_track_set_lineage.py`（含指向不存在票被拒、同形輸入指向存在票通過的正向對照）。

**Version**: 2.54.6（2026-12-04）— 行為變更：`migrate` 單張與批次模式遇到 `scope_blocker` 有值的票拒絕搬移，印票號與 scope_blocker 理由，rc 1；新增 `--allow-scope-blocker` 明示放行；`--dry-run` 同樣列出被擋的票。批次中被擋的票計為失敗，其餘照常搬移。有子孫的票只檢查根票。測試：新增 `tests/test_migrate_scope_blocker.py`（含帶標記的正向對照票與無標記對照票）。`references/migrate-command.md` 已同步新旗標與拒絕行為。

**Version**: 2.54.5（2026-12-04）— 文件：`references/field-semantics.md` 的 `parent_id` 一節新增〈跨版本遷移後與 chain.parent 不同源〉：跨版本遷移成根票形式時 `parent_id` 保留原父票、`chain.parent` 為 `null`，血緣判定以 `parent_id` 為準；附三種遷移情境的對照表。`references/migrate-command.md` 遷移邏輯表的 `parent_id` 列同步。程式行為不變（2.54.4 已實作）。

**Version**: 2.54.4（2026-11-26）— 修正：`migrate` 跨版本遷移子票時保留 `parent_id` 與父票 `children` 血緣；`track_hook_liveness` 的 `git rev-parse` 不再依賴 `--path-format=absolute`（git 2.31+），相對輸出以 `-C` 目錄為基準 resolve；dispatch skeleton 前景執行句明寫 timeout 指 Bash 工具參數。測試：`test_migrate_cross_version_lineage.py`、`test_track_hook_liveness.py` 新增，`test_create_*` 兩檔 mock 自動提交隔離 git。

**Version**: 2.54.3（2026-11-20）— 文件：`references/field-semantics.md` 新增〈where.layer 的可信度〉一節，〈適用範圍〉的不涵蓋表補一列。`where.layer` 是自由文字選填欄位：CLI 不驗證值域，填入值與 `where.files` 不保證一致，`parallel-suggestion-hook` 的讀取分支讀的是不存在的扁平鍵而不會執行；hook、checker 與 PM 不得依其值判定，架構層資訊改由 `where.files` 判讀。CLI 行為不變。

**Version**: 2.54.2（2026-11-18）— append-log 補寫不再落進 CLI 寫入的子節：
- `append-log`（非 `--replace`）在章節已有實質內容時，原本把新內容附加在章節尾端。章節尾端是 dispatch 寫入的〈派發日誌〉〈Commit 規範〉或 create 寫入的〈查重紀錄〉時，沒有自己標題的補寫落進該子節：分析先行檢查點判定前剝除整個子節，補寫不被計入，照 deny 訊息的指引補寫後仍持續被擋；dispatch 冪等覆寫〈Commit 規範〉時，落在其中的補寫也會被刪除。改為插在第一個這類子節之前，與 `--replace` 的排列一致；章節沒有這類子節時仍附加在尾端。只對 Problem Analysis 生效（CLI 只在此章節寫入這三個子節），其他章節即使有人寫的同名標題也照舊附加在尾端。既有票中已落進子節的補寫不會遷移，仍會被檢查點剝除；要救回須以 `append-log --replace` 重寫該章節。
- 插入邏輯放在 `ticket_system/lib/managed_subsections.py` 的 `insert_before_generated`，與子節清單同處，hook 環境可匯入。`references/track-command-update.md` 的 append-log 說明同步。
- 測試：新增 `tests/test_append_log_inserts_before_generated.py`（dispatch 形態、查重紀錄形態、無子節的 E1 對照、連續兩次補寫的順序）；hooks 的檢查點測試補「補寫後放行、舊落點仍 deny」對照。
- 對齊版號住址：`SKILL.md` frontmatter 的 `metadata.version` 由 2.54.1 補到 2.54.2，`pyproject.toml` 的 `version` 與 `ticket_system/__init__.py` 的 `__version__` 由 1.0.0 改為 2.54.2。本檔開頭「frontmatter 版號由後續收尾票統一處理」的說明移除：版號住址須同時相等，見 skill-design-guide〈版號規則〉。

**Version**: 2.54.1（2026-11-17）— 修正與測試加速：
- 寫入章節不再刪掉章節尾的 `---` 分隔線（tarrragon/claude#33）：`ticket_system/lib/section_locator.py` 的章節範圍排除尾端分隔線，`append-log`、`add-spawn-request` 等經此定位寫入的命令保留分隔線；`track acceptance` 的寫入同樣在分隔線之前截止。
- `hooks/agent-dispatch-validation-hook.py`（tarrragon/claude#101）：派發目標全為豁免路徑時放行、不要求 worktree，豁免判定改用 branch-verify 的保護分支豁免集合。原本只放行純 `.claude/`，`docs/` 等豁免路徑被歸為非豁免，與派發位置判準表不一致。專案外的絕對路徑先去掉專案根前綴再判定；判定本身失敗（載入或例外）時落在阻擋側。
- 測試：9 個測試檔以 monkeypatch 停用 git 提交重試的實際等待，skill:ticket 套件時間縮短約兩成，測試數與斷言不變；新增分隔線保留與豁免路徑的測試。

**Version**: 2.54.0（2026-11-14）— 新增與行為變更，補記 2.50.0 之後未列入本檔的改動（2.51.0 至 2.53.0 已記者不重複）：
- 父子關係：父票已是 completed／closed 時，`create --parent`、`track add-child`、`track set-parent` 拒絕寫入（errno `PARENT_TERMINAL`，不提供 `--force` 旁路），訊息指向 `--source-ticket` 或重開父票。原本可把未完成子票掛到已結案父票下。
- `track claim`：成功後以 complete 閘門同一比對函式列出前 10 筆相關 error-pattern 與總數，知識在動手前送達；where.files 為空或 DOC／ANA／REF 豁免型別時不輸出，比對失敗不影響 claim（寫 stderr 與 hook-logs）。
- `track dispatch`：實際寫入派發日誌 commit 且 `--isolation worktree` 時，stderr 提示派發前先推送 main（stdout 仍只有骨架）。CLI 寫入的子節（查重紀錄、派發日誌、Commit 規範）定義集中到 `ticket_system/lib/managed_subsections.py`，`track dispatch` 與 `track acceptance` 改從該處匯入。
- `track hook-liveness`：新增 runtime 非阻擋錯誤筆數。`track hook-health` 的 flagged 建議改為實際存在的 `ticket create`。
- 建票：hook 防護類 acceptance 模板補寫兩種合格證據（只有修改後分支才會產生的日誌行或輸出；同一輸入跑修改前後版本、輸出不同的對照），入口與提前回傳的判定行不算證據。放行與阻擋結果不變。
- acceptance-gate：
  - spawn 一致性：有規劃區段時落地確認區段不計入規劃數；部分落地由警告改為阻擋；範圍由 ANA 擴及 DOC；落地不足時另計回指本票的票。
  - `multi_view_status` 值非法由阻擋降為警告，附修正途徑。
  - 驗收記錄只認 frontmatter acceptance 全勾選，不再以 body 關鍵字判定（`references/ticket-lifecycle-details.md` 判準表同步）。
  - 提前回傳時，清單不再以預設值把未執行的檢查標為已勾選，改標未評估。
  - 同一命令鏈先 complete 全部未完成後代、再 complete 父票時，不以鏈前票面擋父票；父票走 batch-complete 或帶 `--force` 時不套用。
  - error-pattern 衝突檢查收斂關鍵詞（排除通用目錄名）、依相關度排序，只列前 10 筆並附總數。
  - 以子 shell 切到其他 repo 執行 ticket 命令時，依命令實際作用的 repo 判定；作用於其他 repo 即放行並寫日誌，目錄無法靜態解析時擋下並要求字面路徑。
- 守衛：
  - 放行時不再輸出 `permissionDecision`，只在阻擋時輸出 deny：`ticket-path-guard`、`ticket-file-access-guard`、`agent-ticket-validation`、`agent-dispatch-validation`、acceptance-gate。allow 會略過平台的權限提示，等於代使用者核可。
  - `ticket-path-guard`：Edit／Write 傳絕對路徑時先剝除專案根再比對（原本恆放行）；Edit 禁用路徑 `.claude/tickets/` 下的既有檔由放行改為阻擋。
  - `ticket-file-access-guard`：依 old_string 的實際位置判定是否編輯 frontmatter，任一出現位置落在 frontmatter 即 deny；deny 理由補 Edit body 章節、`append-log --replace`、`set-where`、`ticket migrate` 等合法途徑。根前綴剝除收斂為共用函式，補磁碟機代號與目錄邊界。
  - `agent-dispatch-validation`：where.files 分類加目錄邊界與磁碟機路徑辨識；以 prompt 中票號的 where.files 補成派發目標的 fallback 只對實作類代理人名單內者套用（名單外代理人 prompt 中的票號是被分析對象）。
- handoff：Stop hook 與 reminder hook 排除孤兒 handoff（目標或來源查無），Stop hook 歸檔不阻擋，reminder 不列入提醒；判準與 handoff GC 共用。
- 全域 CLI 重裝：`ticket-reinstall-hook` 只在主 checkout 自動重裝全域 uv tool；linked worktree 內或判定失敗時改為提醒，不以未合併的源碼覆蓋全域 CLI。
- linked worktree：CLI 讀框架設定改取程式碼所在的 checkout；`version`、`audit_version`、`blocker_resolution`、`handoff_utils` 讀 todolist、work-logs 與票面改用票務狀態根；handoff 系列 hook 與 stop-worklog-handoff-sync-check 的共用狀態改讀主 checkout；hook 日誌、liveness、identity_guard 讀寫與 events.jsonl／annotations.json 改經 `get_hook_log_dir`，落在主 checkout。
- SKILL.md 命令層級慣例補一句：PC-093 延後語句守衛擋下且 ticket md 無法以 Edit 修改時，改用 `ticket track add-exempt-marker`，不改用 sed 或腳本寫檔。
- 測試：hook-logs 洩漏哨兵改為前後快照比對；上述各項補對照測試。文件：`references/create-command.md`、`field-semantics.md`、`track-command-update.md` 同步。
- 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符。運行時字串：claim 的簡化 WRAP 標題（`ClaimWrapMessages.WRAP_SECTION_TITLE`）不再帶來源票號，部分 CLI help 與錯誤訊息的票號範例改為 `<version>-W<wave>-<seq>`；`tests/` 的對應斷言改為斷言不含票號。其餘為註解與文件。命令與參數行為不變。

**Version**: 2.53.0（2026-11-13）— `ticket track dispatch-check` 新增 `--release <agent_handle|agent_id>`：PM 明示放棄恢復某個本 session 的無票代理人時，移除其派發條目並留下釋放紀錄（`state["released"]`，保留 24 小時）。之後以 SendMessage 恢復該代理人時，`active-dispatch-tracker-hook.py`（新增 PostToolUse matcher `SendMessage`）把條目放回，`dispatched_at` 重設、原值存 `first_dispatched_at`。原本代理人回合結束後仍可被恢復寫檔，條目不能自動移除，本 session 的無票條目只能等 24 小時 TTL。拒絕且不改動條目：他 session、有 `ticket_id`（改用 complete）、isolation=worktree（isolated-subagent-main-write-guard 依此判定身分）、回合進行中（`turn_ended_at` 為空）、多筆符合、找不到；參數與 SendMessage 的 `to` 剝除 `[ref]` 後綴後比對。已知缺口：背景工作完成而恢復不經 SendMessage，條目不放回，`[OK]` 後附 `[WARN]` 提醒不要在代理人仍有背景工作時釋放；取不到 session_id 或狀態檔損毀時 exit 2 不寫入。`.claude/lib/dispatch_tracker.py` 新增 `release_dispatch`、`restore_released`。`references/track-command-dispatch.md`、`SKILL.md` 同步。測試：`ticket_system/tests/test_track_dispatch_check.py` 的 `TestReleaseFlag`、`.claude/hooks/tests/test_dispatch_release.py`。

**Version**: 2.52.0（2026-11-13）— 寫入點檢查兄弟前驅數（ARCH-017，tarrragon/claude#54 第 11 項）。`create --parent --blocked-by`、`set-blocked-by`（覆寫與 `--add`）、`set-parent`、`add-child` 寫入前，以寫入後的 parent_id 與 blockedBy 判定：目標票，以及同父下依賴目標票的兄弟票，若同時依賴 2 個以上兄弟票且並非全為終態，就拒絕寫入（errno `BLOCKED_BY_MULTI_SIBLING`，exit 1，票檔不變）。`--remove`、`--clear` 不檢查。判定在新模組 `lib/sibling_predecessor_guard.py`；載入票檔發生例外時寫 stderr 並放行，claim／complete 仍有 sibling-blockedby-validator 後備檢查。原本這條規則只在 claim／complete 執行，寫入點只檢查成環。`references/track-command-update.md`、`field-semantics.md` 同步。測試：`tests/test_sibling_predecessor_guard.py`。

**Version**: 2.51.1（2026-11-13）— 安裝提示對齊 shim 化：模組被直接執行、套件未安裝、不在 ticket 目錄時的提示，原本指示 `cd .claude/skills/ticket && uv tool install .`，改為在專案根目錄執行 `python3 .claude/scripts/install-skill-clis.py`。照舊指示安裝會在 uv tool 環境建立一份不隨原始碼更新的副本。涵蓋 `scripts/ticket.py`、`lib/messages.py`（含 `ModuleMessages.INSTALL_COMMAND`）與 `commands/` 下 7 個模組。命令行為不變。

**Version**: 2.51.0（2026-11-12）— handoff Stop hook 只對建立交接檔的 Claude 行程阻擋（tarrragon/claude#45）。交接檔新增 `creator_process`（`{pid, lstart}`，`handoff_utils.current_claude_process` 沿父行程鏈找 claude 祖先）；`handoff-auto-resume-stop-hook.py` 的阻擋分支先以 `is_other_claude_process` 比對，確定是其他行程才改列建議性任務、不阻擋。原本 hook 不分接手方，長駐的協調 session 也被要求 /clear 後 resume。以行程而非 session_id 比對：/clear 會換 session_id，而 /clear 後的新 context 正是預期接手方。pid 重用以 lstart 區分。舊格式（無欄位）、欄位損毀、ps 失敗或逾時、找不到 claude 祖先時一律照擋；hook 的 lib 載入失敗時退化實作同樣照擋。`references/resume-command.md` 補欄位說明。

**Version**: 2.50.0（2026-11-11）— 新增與行為變更，彙整自 2.49.5 發佈之後的改動：
- 新子命令 `ticket track resolve`：以舊票號查出現行票號；`migrate` 結束時列出票檔以外的舊號殘留。
- `ticket track dispatch-readiness` 新增檢查 7（where.files 寫入宣告）；建票時對盤點表格式問題輸出警告；版本偵測失敗的 hint 改述偵測規則，不再要求 `current_version`。
- 版本維度：ANA 落地訊息、`track query` 的 Spawned 進度改跨版本讀取；`complete` 對後續版本落地的 spawned 只印資訊，不要求 `--yes-spawned`；凍結版本 ANA 建子票的提示改用 `--source-ticket`，ANA 耦合提示改走 stdout。
- 守衛與寫入：`set-blocked-by` 寫入前做循環偵測；`append-log --replace` 保留自動產生的子節，寫入已有內容的章節時逐行剝除舊形態可見佔位符；章節定位、H2 降級與 dedupe 切段共用 code fence 判定；`ticket_builder` 佔位符改為 HTML 註解；隔離提交納入「停止追蹤並補 .gitignore」的刪除；`get_next_seq` 取號納入 remote-tracking 主分支。
- acceptance-gate：同命令鏈 `append-log` 後 `complete` 不再誤報缺 Phase 4；擋下串接命令時說明評估時點；防護類 hook 的 acceptance 模板與驗證端同源；handoff 孤兒判準涵蓋來源仍在、目標查無。讀檔守衛放行 Read。
- 文件：`references/create-command.md`、`field-semantics.md`、`track-command*.md` 同步。

**Version**: 2.49.6（2026-11-11）— 文件：`references/create-command.md`〈--parent vs --source-ticket 對比表〉與 `references/field-semantics.md` 加版本維度。對比表新增「版本歸屬」列（子票必與父票同版本；`--source-ticket` 由 `--version` 決定），使用時機與判別問題分出「ANA 落地屬本版範圍 → `--parent`」與「依〈兩期〉排入後續版本 → `--version <目標版本> --source-ticket <ANA-ID>`」；field-semantics 的 parent_id 屬性表、用戶情境對照表、欄位選擇決策樹（Q1a）與反模式速查同步。規則正本為 `.claude/pm-rules/ticket-lifecycle.md`〈ANA Ticket 落地下游血緣選擇〉。CLI 行為不變。

**Version**: 2.49.5（2026-11-10）— CLI 入口讀回 shim 設定的 `SKILL_CLI_CALLER_CWD`，以呼叫者的工作目錄解析相對路徑與專案根目錄（tarrragon/claude#24）。`ticket_system/scripts/ticket.py` 在 import 時讀取並移除該環境變數（子行程不繼承），值為有效目錄時 chdir，無效值寫 stderr 警告並維持原 cwd。原本經 `uv --directory <skill>` 執行時 cwd 落在 skill 目錄，相對路徑解析到錯誤位置，外觀同測試紅燈。子命令與旗標語意不變。測試：`tests/test_caller_cwd_consistency.py`；skill 根目錄 `conftest.py` 新增 autouse fixture，移除該環境變數並還原 cwd，避免測試之間互相污染。同一修正也套用在 doc、worktree 的 CLI 入口。

**Version**: 2.49.4（2026-11-10）— 派發守衛的 handoff 恢復模式只算有效 handoff（tarrragon/claude#45 殘留 handoff 讓派發守衛放行的部分）。`lib/handoff_utils.py` 新增 `is_handoff_active`（未過期且非孤兒）與 `orphan_reason`（由 `commands/handoff_gc.py` 的 `_orphan_reason` 移入，GC 改為委派，判準不變）。`.claude/lib/hook_io.py` 的 `_scan_handoff_pending` 延遲載入 `is_handoff_active`，只收有效 handoff，`get_handoff_recovery_ticket_ids`、`find_handoff_recovery_hits`、`prompt_references_handoff_ticket`、`is_handoff_recovery_mode` 一併只看有效 handoff。原本 pending 目錄裡目標已完成、或來源與目標都查無的殘留檔，只要 prompt 引用其指向的票，兩支派發守衛（`agent-ticket-validation-hook`、`task-dispatch-readiness-check`）與 `ticket-file-access-guard-hook` 就放行。行為變更方向：收緊；有效 handoff 的放行不變。判準模組載入失敗時 fail-closed（不算恢復模式、守衛照常檢查），寫 stderr 與日誌。子命令與旗標語意不變，無文件同步需求。測試：`.claude/hooks/tests/test_handoff_recovery_scope.py` 新增 `TestOnlyActiveHandoffCounts`、`TestRecoveryModeFlag`（目標已完成、孤兒、損壞檔各有守衛不放行的正向對照；來源查無但目標仍在者仍有效；判準載不到時不放行），既有 fixture 改為建出 pending 票。

**Version**: 2.49.3（2026-11-10）— 派發骨架的紅燈實跑行（`dispatch_skeleton.RED_RUN_LINE`）改為步驟句：先實跑新增測試並把紅燈輸出摘要貼入 Test Results，再修改產品碼；推論出口限於環境無法執行（如缺裝置、缺外部服務），須寫明原因與所用命令，先改產品碼不屬此例外（tarrragon/claude#125）。原本寫「未實跑者須標為推論」，出口無條件，代理人可先改產品碼再把紅燈標為推論而不違規。仍為單行，骨架行數不變；只改輸出文字，子命令與旗標語意不變。文件同步：`.claude/references/agent-dispatch-template.md`〈紅燈實跑行由 CLI 條件式加入〉。測試：`test_track_dispatch.py::test_red_run_line_inference_exit_is_conditional`（改前紅、改後綠）。

**Version**: 2.49.2（2026-11-10）— hooks 防護票的盤點表提示（`dispatch_skeleton.HOOK_TICKET_REMINDER`，ticket create 輸出與派發骨架共用）改為與 `.claude/pm-rules/ticket-body-schema.md`〈防護類 ticket〉一致：建票時寫入 how.strategy（先於 acceptance），派發前確認存在，執行中只在發現新路徑時補列。原本寫「執行中填寫」，與 schema 正本的時點相反。只改輸出文字，子命令與旗標語意不變。測試：`test_track_dispatch.py::test_hook_reminder_inventory_timing_matches_schema`。

**Version**: 2.49.1（2026-11-09）— acceptance-gate 的 close 協調票待辦檢查改為只取 close 的位置參數 ticket_id：`--resolved-by`、`--reason`、`--reason-note`、`--version` 的值，以及 `--x=v` 形式，都不再當成關閉對象（新增 `_close_positional_args`）。原本 `extract_close_ticket_ids` 收集動詞後全部票號，以「有未配對待辦的協調票」作 `--resolved-by` 關閉一般票時會被誤擋。行為變更方向：放寬（修誤擋）；位置參數本身是有未配對待辦的協調票時照舊阻擋。命令無法解析時 fail-open，與原本相同。子命令與旗標語意不變，無文件同步需求。測試：`.claude/hooks/tests/test_acceptance_gate_close_coordination.py` 新增 6 項（本例放行、`--reason-note` 為票號時放行、位置參數為協調票時仍阻擋、`--x=v` 形式、串接多個 close）。

**Version**: 2.49.0（2026-11-09）— 關票的 reason 與 resolved_by 值域統一（tarrragon/claude#60、#106）。（1）`CLOSE_REASONS` 新增 `transferred_to_issue`（工作移交 framework issue 承接）。（2）`closed_by` 值域依 close_reason 限定：`superseded_by`、`duplicate` 收 Ticket ID；`transferred_to_issue` 收 issue 參照 `owner/repo#N`；其餘收 `none` 或 Ticket ID。權威為 `.claude/lib/close_resolution.py`，`ticket track close`、`ticket track set-closed-by` 與 `version-tracking-consistency-guard-hook` 呼叫同一個函式；CLI 端另驗 Ticket ID 指向的票存在（`lib/close_resolution_check.py`），共用模組載入失敗時拒絕操作。行為變更：close 原本對四種 reason 不驗 resolved_by，現在值域外的值被拒（收緊）；set-closed-by 原本只收 Ticket ID，現在依該票 close_reason 也收 `none` 與 issue 參照（放寬，存量票可改正）。文件同步：`references/track-command-update.md`〈closed 票欄位修正〉、`.claude/pm-rules/ticket-lifecycle.md`〈C1〉、framework-issue 的關票配方。測試：`test_close_resolution_domain.py`、`test_set_closed_by.py::TestSetClosedByReasonDomain`、hooks 的 `test_close_resolution.py`（各 reason 配值域外的值皆有被拒的對照）。

**Version**: 2.48.1（2026-11-09）— 測試 `TestWhereFilesRealTicketSample`（`ticket_system/tests/test_file_conflict.py`）改用自帶 fixture，不再讀宿主專案 `docs/work-logs` 的真實票；新增有標記與無標記票的對照測試。原本宿主專案的票帶 `::read`／`::write` 標記時會紅燈。產品碼與命令語意不變。測試變更隨框架 v3.0.1 發佈；本版號在 v3.0.1 之後補升，tarrragon/claude 自下一版起一致。

**Version**: 2.48.0（本地變更）— acceptance-gate 的協調票待辦檢查補上 `ticket track batch-complete --parent <P>` 路徑：展開 P 的子票中標記 `coordination: true` 者，Solution 內仍有未配對完成行的用戶待辦時阻擋該次 batch-complete，並列出未配對的鍵。原本此檢查只覆蓋 `complete`、`track close`、`batch-complete --wave`，協調票可經 `--parent` 繞過。命令掃描無法解析（未閉合引號、管線餵 stdin 的 shell 等）或票檔讀取失敗時 fail-open 並寫日誌。子命令與旗標語意不變，無文件同步需求。

**Version**: 2.47.0（2026-11-03）— frontmatter 由 2.45.0 同步至本版，並記錄協調票的建立與收尾檢查。（1）`ticket create --coordination` 與 `ticket track set-coordination` 標記協調票（`coordination: true`），協調票解析依此標記找出 active 版本內的 in_progress 協調票。（2）acceptance-gate 對協調票的 `complete`、`ticket track close`、`batch-complete --wave` 三條路徑，檢查 Solution 中沒有配對完成行的用戶待辦，有則阻擋，並列出未配對的鍵。（3）阻擋時的 WARNING 行依來源寫原因（協調票待辦、子任務等），不再共用同一句。測試隨各項變更新增，含該紅與對照輸入。

**Version**: 2.46.0（本地變更）— `ticket track dispatch` 的 normal 骨架讀合併閘門宣告（`.claude/project-integration/merge-gate.yaml`），把帶 `changed_files` 的套件（如格式檢查）依 where.files 推出的命令併入收尾句的 commit 之前（`GATE_CHECK_CLAUSE`、`gate_check_commands`）。理由：這類套件的結果只由本次改動決定，提交前在本機就能重現；骨架原本不讀宣告，代理人只跑測試與 analyze，格式紅燈要到閘門才出現，每次多一輪往返。不新增行，因為骨架最長組合已達 PM 填寫空間上限。宣告不存在、無命中時骨架逐字不變；宣告解析失敗時 stderr WARNING、骨架照常輸出。範圍判定以 worktree `merge_gate.py` 為權威，本處複製最小子集。文件同步：`references/track-command-dispatch.md`〈閘門逐檔檢查併入收尾句〉。測試：`test_track_dispatch.py`（純函式、E1 傳與不傳、CLI 三情境：有宣告／無宣告／宣告損壞），`test_agent_prompt_length_guard_hook.py` 新增含 gate_checks 的全組合行數守衛。

**Version**: 2.45.2（本地變更，指向 tarrragon/claude#55）— 隔離提交的收尾同步不再把己方提交前暫存的中途版本判為他方 stage。原本先 `git add`（或 `git mv`）再改檔，以 `commit_files_isolated` 提交後，共用 index 會停在中途版本，留下 `MM`，worktree 合併的未 commit 閘門因此擋下合併。`commit_files_isolated` 改在讀工作區之前，快照整檔路徑的共用 index entry；`_sync_shared_index_after_commit` 新增選用參數 `pre_commit_entries`，三條件同時成立時，把該 entry 視為己方並同步（`_is_superseded_pre_commit_stage`）：該路徑以整檔提交、本次 commit 確實改動該路徑、entry 自快照後未變動。理由是整檔提交讀的是工作區全文，被取代的 stage 若保留，日後裸 commit 會回滾本次提交。他方保護不變的三種情形：快照後才出現的 stage、本次未改動的路徑、append-only 路徑。E2 對照測試 `test_git_ops.py::TestPreCommitOwnStagedEntry`：add 後改檔、mv 後改檔，修前紅（`MM`）、修後綠；他方三種情形，修前修後皆保留並印 WARNING。`test_history_lookback_is_bounded` 改為不帶快照呼叫，只驗回溯上限本身；兩個 add 失敗的 mock 允許唯讀的快照 `ls-files`。

**Version**: 2.45.1（本地變更）— `track commit` 與 `track move-lines` 的寫入範圍判定抽到 `lib/write_scope.py`（公開函式，move-lines 不再 import track_commit 的底線私有函式），並收緊：目標是 symlink 或解 symlink 後落在 repo 之外一律拒絕；`--worktree` 須出現在本 repo 的 `git worktree list --porcelain`，git 查詢失敗時拒絕。一般檔案與本 repo worktree 行為不變。文件同步：`references/track-command-commit.md` Exit code 表。測試：`tests/test_write_scope.py`、`test_track_commit.py::TestWriteScopeHardening`、`test_track_move_lines.py::TestSymlinkAndForeignWorktree`（改前 8 紅，改後綠）。

**Version**: 2.45.0（2026-10-19）— frontmatter 由 2.44.47 同步至本版，並彙整上次發佈以來未逐筆記錄的主要變更：`track conflicts` 新增同檔票樹競爭統計與 `--since-days`（達門檻且非聚合檔附拆分建議）；hook 票在 create／set-where 帶入 acceptance 模板，且重複執行不再重複帶入；acceptance-gate 對 hook 票改查 Test Results／Solution 的實測證據與 how.strategy 的產生路徑盤點表；complete 同步 tdd_phase 等欄位；`track commit` 缺 Co-Authored-By 時自動補上、拒絕訊息區分判準性與環境性、版本工作日誌與 topic-assignments 視為隱含可寫；完成類 hook 處理 PostToolUseFailure 與結束碼 75 並改用分層成功判定；提醒類 hook 改走 `additionalContext`；`track-command.md` 與派發範本依職責分檔。

**Version**: 2.44.48（本地變更）— 身份綁定與守衛：`dispatch-identity-bind-hook` 的 `UNBOUND_WHO_VALUES` 移除 PM 身份，PM 持有的票派發唯讀審查者不再被覆寫 who，綁定改用 `set-who --current`（保留 who.history）；PM 持有票的讓出（`reassign_who_from_pm_if_takeover`）由 complete／finish 前置延伸到 `identity_guard.check_identity`，涵蓋所有帶 `--as` 的守衛命令；守衛 deny 訊息移除 `--as <who.current>` 可複製範例，改為回報 PM `set-who` 改派。

**Version**: 2.44.47（本地變更）— `references/architecture.md` 在 named agent 三態表後補一行路由：經 SendMessage 進入 running 前，先確認 worktree 仍在，判準見 `.claude/references/agent-dispatch-template.md`〈阻塞回報後：重派新 agent 優先於 SendMessage 恢復〉。純文件路由，CLI 行為不變。此變更原本隨派發範本的恢復判準一起修改時漏升版號，導致本地與發佈庫出現版號相同但內容不同，本版補升。

**Version**: 2.44.46（本地變更）— `ticket track depth` 輸出補一行 `[用途]` 說明：`can_descend` 供持有該票的呼叫者判斷能否再往下派發，不用於判斷該票能否被派發（被派發票僅在 depth > MAX_TICKET_DEPTH 時被擋）。can_descend 判準與守衛邏輯不變，僅輸出文案與文件。文件同步：`references/track-command.md` depth 段、`.claude/agents/AGENT_PRELOAD.md` D3 單一判準段。測試 `tests/test_depth_command_and_warning.py::TestTrackDepthPurposeNote`：E1 改前 can_descend true／false 兩案輸出皆不含用途說明（2 紅），改後含（綠）。

**Version**: 2.44.45（本地變更）— 派發深度守衛改為被派發票 depth > MAX_TICKET_DEPTH 才 deny（原 depth >= MAX 即擋，使深度 3 的票不論誰派都被擋，「3 層可用」實際只有 2 層）；`create --parent` 建立端警告門檻同改為 new_depth > MAX。兩端訊息改述同一判準（超過上限），不再寫「已達上限即不可派發」。深度模組不可用或計算異常的 fail-open 分支補 stderr 警告與 warning 日誌（原僅 logger.info）。依用戶裁決 E（2026-10-08），不以 agent_id 判別呼叫者。文件同步：`references/track-command.md` create --parent 警告門檻段。測試：`tests/test_agent_ticket_validation_depth.py`（E1 深度 3 改前 deny 改後 allow、E2 深度 4 仍 deny、fail-open 可見）、`tests/test_depth_command_and_warning.py`（深度 3 不 warn、深度 4 warn）。

**Version**: 2.44.44（本地變更）— `create --blocked-by` 的循環偵測改以跨版本取票建圖：`validate_blocked_by_references` 原只以 `list_tickets(單一版本)` 建圖，環經過其他版本的票時在版本邊界斷開而被漏判（實測：新版本票與舊版本票互為 blockedBy 時驗證通過）。現行：從 blockedBy 沿依賴遍歷，缺席於版本內集合的票以 `resolve_blocker` 跨版本載入後併入圖。純 bug fix，CLI 子命令與旗標語意不變，無文件同步需求。測試 `tests/test_blocked_by_cross_version_cycle.py`：E1 兩節點與三節點跨版本環修前驗證通過、修後回 BLOCKED_BY_CYCLE；E2 跨版本無環仍通過、同版本環仍被擋。

**Version**: 2.44.43（本地變更）— `ticket track tree`／`chain` 補上 `children` 欄位指向的跨版本子票（遞迴），載入不到者以 `(not_found)` 節點標示而非靜默省略；`track full` 的 spawned 遞迴改為先依 ID 前綴推導版本載入、退回目前版本（沿用 `extract_version_from_ticket_id`，與 acceptance 審計同一套推導）。原因：前移規則讓已完成子孫留在舊版本，單一版本解析使舊版本子票從樹中消失、舊版本 spawned 顯示 not_found。同版本樹輸出不變，循環引用防護不變；文件同步檢查：SKILL.md 與 pm-rules 無此輸出細節描述。測試 `tests/test_track_query_cross_version_tree.py`：修前 5 紅 1 綠（E1 舊版本子票與 spawned 缺漏、E2 對照 not_found 標示），修後全綠。

**Version**: 2.44.42（本地變更）— acceptance 審計的 `_has_impl_or_adj_child` 改為跨版本載入 children：先以子票 ID 前綴推導版本，載入不到退回父票版本（比照 `lifecycle._find_non_terminal_by_id`，重用 `extract_version_from_ticket_id`）。原因：前移規則讓已完成子孫留在舊版本，只用父票版本載入會把跨版本 IMP/ADJ 子票誤判為不存在。純 bug fix，CLI 子命令與旗標語意不變，無文件同步需求。測試 `tests/test_acceptance_auditor_cross_version_children.py`：E1 同批 fixture 舊版本 IMP／ADJ 子票修前回 False、修後回 True，且與不存在 ID 的結果不同；E2 舊版本 ANA 子票與不存在 ID 仍回 False；同版本子票行為不變。

**Version**: 2.44.41（本地變更）— `ticket migrate --dry-run` 遇目標撞號改為 rc=0 預覽改號目標（單票與子樹路徑皆然），輸出 `[WARNING]` 改號預覽與機器可讀的 `[MIGRATE-MAP] <原目標> -> <實際目標>` 行，預告正式執行結果而不再中止 finish 的 dry-run。批次內以 `reserved` 保留集合避免兩票預覽到同一目標（批次模式程序內共用；跨程序以新旗標 `--reserve-id <ID>`（可重複）帶入）；正式執行改號時同樣輸出 `[MIGRATE-MAP]` 行。`--force-overwrite` 的 dry-run 語意不變（可放行 `[WARNING]`）。原因：同一撞號輸入 dry-run rc=1 中止、正式執行卻自動改號續行，dry-run 無法預告正式結果。測試：`tests/test_migrate_collision.py::TestDryRunCollisionPreview`——E1 同批 fixture 撞號與不撞號 dry-run 輸出不同（修前撞號案 rc=1）、E2 兩票目標相同的連環撞號預覽目標彼此不同且與正式執行落地 ID 一致（修前預覽目標相同或無標記）；既有斷言 dry-run 撞號 rc=1 的兩個測試依新語意改為 rc=0。

**Version**: 2.44.40（本地變更）— `ticket migrate` 有子孫票的子樹遷移遇目標根票撞號時，與單票路徑對等自動改號：改取下一可用序號（沿用單票路徑的 `_resolve_available_target_id`），成員以新根為前綴改寫 ID／previous_ids／parent_id／外部引用，根票寫入 `migrated_from`；`--dry-run` 對撞號判 FAIL 並印改號預覽；成員撞號仍由 preflight 整體拒絕；`--force-overwrite` 語意不變（不改號）。原因：子樹路徑的 preflight 對根票撞號一律失敗，finish 前移父票遇撞號只能人工 migrate。測試 `tests/test_migrate_subtree_cascade.py::TestRootCollisionAutoRenumber`：修前撞號案三案紅（preflight 失敗），不撞號與 force-overwrite 對照兩案綠；修後全綠。

**Version**: 2.44.39（本地變更）— `ticket track claim` 新增 `--acknowledge REASON`：理由以 `[claim acknowledge] <理由>` 追加到票面，claim 語意不變（`--verify` 路徑同樣傳遞）。原因是 sibling-blockedby-validator hook 對條件 3/4 WARN 建議「加 --acknowledge」，CLI 未定義該旗標而以 rc=2 拒絕，守衛建議的命令被另一端拒絕。測試 `tests/test_claim_acknowledge.py`：修前解析 `--acknowledge` 為 unrecognized arguments（rc=2），修後解析成功並留下理由紀錄；不帶旗標時票面無紀錄。

**Version**: 2.44.38（本地變更）— 票務 CLI 從 linked worktree 導回主倉庫時，stderr 輸出一行 `[INFO]` 標明實際作用的主倉庫路徑（`get_ticket_state_root()` 的回推處，每程序一次，stdout 不受影響；主 checkout 與獨立 clone 不輸出）。原因是 worktree 對票務寫入不構成隔離，導向無輸出會讓呼叫者把 worktree 當實驗沙盒而改到主倉庫真票。`reset_ticket_state_root_cache()` 同時重置一次性旗標。SKILL.md 與派發範本各補一句提醒並路由至 PC-GPD-030。測試 `tests/test_worktree_redirect_notice.py`：修前 worktree 兩案紅、主 checkout 與獨立 clone 兩案綠；修後全綠。

**Version**: 2.44.37（本地變更）— `test_guard_logs_stay_inside_tmp_repo` 不再以真實 guard 日誌目錄的前後快照判定。原斷言讀取真實 `hook-logs/git-ref-transaction-content-guard` 的檔名與大小，其他 session 的並行寫入會使它翻紅（結果依賴程式以外的因素）。現行為只讀測試自己的 tmp 樹的正向斷言：測試倉庫 `hook-logs` 下的日誌全部 `resolve()` 後落在 tmp 內（日誌若穿過連結寫進真實根，實體位置在 tmp 外即失敗），且其中有本次「被阻擋」的紀錄。產品碼與 guard 不變。測試：E1 把 `link_claude` 改回整目錄 symlink 時新斷言翻紅；E2 以背景執行緒持續寫入真實 guard 日誌目錄時新斷言維持綠燈，同條件下舊快照斷言翻紅。

**Version**: 2.44.36（本地變更）— 測試 session 的 liveness 不再併入呼叫者 session 的索引檔。原因是 `mark_hook_entry` 以 `CLAUDE_CODE_SESSION_ID` 決定 `_liveness` 索引檔名，測試沿用呼叫者的 id 時，測試寫入的紀錄會併入真實 session 的索引，使已失效的 hook 看起來仍存活。修改如下：
- skill 根 `conftest.py` 在 `pytest_configure` 把該環境變數設為 `pytest-` 前綴值，`pytest_unconfigure` 時還原。
- 新增 `pytest_sessionfinish` 洩漏哨兵：若真實 `.claude/hook-logs/_liveness` 出現 `pytest-` 前綴檔，套件即失敗（fail-closed）。哨兵只判斷前綴檔是否存在，不比對整個目錄，因為並行的真實 session 也會寫入同一目錄。
- 輔助模組 `liveness_session_isolation.py` 與 `.claude/lib/` 下的同名檔逐字相同，沿用 `testpaths_coverage_warning.py` 的複本慣例，理由是 skill 自成一個測試根。
- 測試：新增 `tests/test_liveness_session_isolation.py`，以 E2 驗證繞過重導的寫入會被哨兵判定為失敗、移除後則通過。

**Version**: 2.44.35（本地變更）— 測試套件不再經由 reference-transaction guard 把日誌寫進真實 `.claude/hook-logs`：`guard_world` fixture 把測試倉庫的 `.claude` 整個 symlink 到真實 `.claude`，guard 被阻擋時（日誌根由 `CLAUDE_PROJECT_DIR` 解析，該測試刻意設為測試倉庫）穿過連結寫入真實 `hook-logs/git-ref-transaction-content-guard/`。歸屬：`test_git_ops.py::TestPrevalidateEndToEnd` 的 worktree 受保護分支違規案例（其餘兩案不寫入）。現行：`link_claude` 改為建立真實 `.claude` 目錄並逐項連結資產、排除 `hook-logs`，日誌落在測試倉庫內；採 fixture 自行隔離而非 conftest 設環境變數，因 conftest 的 `CLAUDE_PROJECT_DIR` 隔離早已存在，是該測試刻意覆寫。產品碼與 guard 不變。測試 `test_guard_logs_stay_inside_tmp_repo`：修前紅（真實 guard 目錄新增 `.cleanup_trigger` 與 `.log`）、修後綠且日誌出現在測試倉庫。

**Version**: 2.44.34（本地變更）— 測試套件不再把 hook 日誌寫進真實 `.claude/hook-logs`：`identity_guard` 未設 `HOOK_LOGS_DIR` 時以 `git rev-parse` 回退，`tests/` 樹的測試因此把 identity-guard usage.log 寫進真實 repo；linked worktree 內 in-process hook 因未設 `HOOK_TEST_ISOLATION` 而被 worktree 偵測蓋過 tmp 根，另有四個日誌目錄落到 worktree 根。現行：skill 根 `conftest.py` 的 autouse `_isolate_hook_logs_dir` 同時設 `HOOK_LOGS_DIR`（tmp）與 `HOOK_TEST_ISOLATION=1`，涵蓋兩棵 testpath；原 `ticket_system/tests/conftest.py` 的同名 autouse 移除（整合為單一處）。產品碼不變。測試 `tests/test_hook_logs_isolation.py`：修前紅、修後綠；乾淨 clone 與 clone 內 linked worktree 跑全套件前後 hook-logs 清單相同，E1 移除 autouse 後兩處皆重現洩漏。

**Version**: 2.44.33（本地變更）— 修復 `test_lease.py` 種子時間戳取自 import 時刻：`NOW` 為模組層常數，套件執行超過 `STALE_THRESHOLD_MINUTES`（30 分鐘）後依賴 FRESH 前提的 4 項測試誤判 STALE 而失敗（單檔執行全綠，紅燈不反映產品缺陷）。現行：新增測試檔時鐘接縫 `_utcnow()`，`_fresh_ts`／`_stale_ts` 每次呼叫取當下時間，autouse fixture 在每個測試開始時重設 `NOW`；STALE 種子仍以門檻常數推導，未放寬門檻。測試 `TestSeedSurvivesLongSuite`：E1 把 `pm_registry` 與本檔 `datetime.now` 撥快 31 分鐘，FRESH 種子修前為 STALE（紅）、修後通過，STALE 對照種子兩版皆維持 STALE。

**Version**: 2.44.32（本地變更）— 修復 `ticket complete` 的 children 與 spawned_tickets 終態檢查只載入父票所在版本：前移規則讓已完成子孫留在舊版本，這些子票被判為 not_found 而擋住 complete。現行：`_collect_pending_children` 與 `_collect_non_terminal_spawned` 共用 `_find_non_terminal_by_id`，依票 ID 前綴推導所屬版本並以 `load_ticket` 載入，載入不到再退回父票版本，兩處皆無才記 not_found。舊版本中非終態的票仍阻擋。測試 `tests/test_complete_cross_version_children.py`：E1 同一 fixture（父在新版本、已完成子票在舊版本）修前 not_found、修後通過；E2 舊版本 pending 仍阻擋、不存在 ID 仍 not_found；children 與 spawned 兩條路徑皆覆蓋。

**Version**: 2.44.31（本地變更）— 修復 `ticket migrate` 子樹連帶遷移把已完成的子孫一併改號搬離原版本：子樹收集只納入非終態（pending、in_progress 等）子孫；completed／closed 的子孫留在原版本、ID 不變，其 `parent_id` 與 `chain.parent`／`chain.root` 中指向被搬移票者改寫為新 ID（經子樹外引用單趟改寫）。祖先鏈上有被留下者的子孫跟著留下（搬走會失去父票）。取捨：已完成歷史票的 ID 前綴與新父不一致，換取歷史紀錄穩定。新父 `children` 同時列搬移者新 ID 與留下者原 ID；dry-run 只列搬移成員；全部子孫皆終態時走單票路徑並同樣改寫 parent 參照。測試 `tests/test_migrate_subtree_cascade.py`：E1 對照同一棵樹 pending 者搬移、completed 者留下（修正前 7 項紅）。

**Version**: 2.44.30（本地變更）— `ticket migrate` 遷移有子孫的票時連帶遷移整個子樹。子孫以 ID 前綴收集，建 old 到 new 映射，引用改寫單趟完成（重疊映射不二次改寫）；每個成員（含 completed）更新 id、追加 `previous_ids`、重算 chain 與 parent_id，topic 各追加一行（舊行保留）。preflight（碰撞、深度不超過 MAX_TICKET_DEPTH 且訊息列出超限票 ID 與遷移後深度、目標版本註冊）任一失敗整體拒絕、零寫入；dry-run 列出完整映射表；整個子樹與子樹外引用者走單一隔離提交；寫入中途失敗輸出已寫入集合。子樹遷移碰撞不自動改號。無子孫的票行為不變。測試 `tests/test_migrate_subtree_cascade.py`：E1 對照有子孫與無子孫兩路徑產物不同。

**Version**: 2.44.29（本地變更）— 修復 `test_commit_cas_retry.py` 假時鐘不穩定：測試改寫全域 `time.sleep`，`subprocess` 在子程序未退出時以 `time.sleep` 輪詢，該呼叫也推進假時鐘，推進量取決於 git 實際耗時，wall_cap 測試的 relaxed 次數隨機器負載漂移。現行：`git_utils` 新增模組層接縫 `_sleep = time.sleep`，提交重試迴圈改呼叫 `_sleep`；測試只替換 `git_utils._sleep`，不再改寫全域 `time.sleep`。產品重試判定不變。測試：wall_cap 測試改斷言精確次數（capped==3、relaxed==5）並保留 capped<relaxed 對照；新增 E2 正向對照（全域 patch 會被 subprocess 輪詢推進假時鐘，接縫則推進量為 0）。

**Version**: 2.44.28（本地變更）— 提交重試預算改為「最少重試次數 + 只計 sleep 的等待預算 + 牆鐘上限」：此前 deadline 在首次 git 呼叫前起算且含 git 耗時，高負載下單次嘗試即可吃完 5 秒預算，CAS 被拒後零重試。現行：前 3 次重試必做（`_COMMIT_MIN_RETRIES`，不受牆鐘限制）；其後額外重試須累計 sleep 不超過 5 秒（`_COMMIT_RETRY_BUDGET_SECONDS`，不含 git 嘗試耗時）且自首次嘗試起牆鐘不超過 20 秒（`_COMMIT_RETRY_WALL_CAP_SECONDS`，須小於呼叫端 hook timeout 30 秒）。新增時鐘接縫 `git_utils._clock`，測試以假時鐘隔離機器負載。測試（`tests/test_commit_cas_retry.py`）：慢首次嘗試仍重試、最少重試次數後依牆鐘停止、預算只計 sleep、額外重試受牆鐘約束；對照為快嘗試同一競爭。

**Version**: 2.44.27（本地變更）— `requires-python` 由 `>=3.9` 提高為 `>=3.10`，`uv.lock` 重新鎖定（移除 3.9 專屬分支條目）。原宣告與實際不符：`ticket_system/lib/paths.py` 等模組層 `Path | None` 標註在執行期求值，3.9 下 import 即拋 TypeError，uv 可能選到系統 3.9 使 CLI 啟動即崩潰。採提高宣告而非全面相容 3.9：未見 consumer 依賴 3.9，框架其餘 Python 包皆 `>=3.10` 以上。新增 `tests/test_python_floor_declaration.py`：以 `uv run --python` 實際 import 全部模組，斷言宣告下限成功、下限減一版失敗（宣告不偏高）；無對應直譯器時 skip。

**Version**: 2.44.26（本地變更）— 單一路徑隔離提交的 CAS 重試與檔案日誌：update-ref 因 HEAD 前進被拒（`but expected`）列為可重試，整個提交流程以新 HEAD 重做（原本僅依「含 cannot lock ref」的巧合被外層重試，內層同 old_head 重試必敗卻白等 1 秒，現已略過）；每次重試與最終失敗各寫一筆 `.claude/hook-logs/ticket-commit-retry/retry-YYYYMMDD.log`（欄位 attempt、waited_s、reason=cas_rejected 或 lock:鎖名）；日誌寫入失敗只寫 stderr，不改變提交結果；重試用盡的補救指令加列 `ticket track commit`。總等待上限不變（5 秒）。修正：票檔不存在或解析不到 repo root 時不再退回 process cwd 寫日誌（只寫 stderr），測試由 skill-root conftest 的 autouse fixture 把日誌導向 tmp，避免 mock 值污染真實日誌。測試 `ticket_system/tests/test_commit_cas_retry.py`：E1 對照無競爭不重試且無日誌。

**Version**: 2.44.25（本地變更）— 修復 `ticket migrate` 的 `_sync_parent_children` 回歸：新父 `children` 已列新 ID（字串或 dict 的 `id`）時保留原項、原形式、原順序且不寫父票檔；未列才以字串追加尾端。此前以「剔除後追加」去重，dict 形式與原位置皆遺失（舊父為 None、新父由新 ID 推導時觸發）。

**Version**: 2.44.24（本地變更）— `ticket migrate` 在新 ID 的階層對應到不同父票時，同步舊父與新父的 `children`：舊父移除該票（字串與 dict 形式皆處理）、新父加入新 ID（已存在不重複）；新 ID 為根票時 `parent_id` 清為 null（此前殘留舊父）。新父票缺檔只輸出 `[WARNING]` 不中斷遷移；父票不變（同層改號）維持原行為，dry-run 不寫入。異動的父票檔併入同一個 `_MigrationRecord.referrers`，與遷移走單一隔離提交。測試（`tests/test_migrate_parent_children_sync.py`）：改父、dict children、不重複、根票清 parent_id、同層不回歸、缺檔 warning、dry-run、commit 內容（`git show` 驗證兩父票同 commit）；E1 對照同批 fixture 下父票改變與不變兩路徑產物不同。

**Version**: 2.44.23（本地變更）— `git_ops.commit_files_isolated` 的提交範圍自我驗證由嚴格相等改為子集比對：列出但淨變更為零的路徑合法，僅清單外的變更判 failed（錯誤訊息附範圍外路徑，不 update-ref）；全部列出路徑皆無淨變更仍由空 tree 短路回報 no-op（exit 0、不建 commit）。此前多路徑寫入（如 `add-child` 子票的 parent 本已相同、`set-parent` 往返三檔只有一檔有變更）因嚴格相等誤報 exit 75，真實變更留在工作區。測試（`tests/test_commit_isolated_subset_scope.py`）：兩路徑其一無變更提交只含有變更者（修正前紅）、真實 CLI `add-child` 子票已連結 exit 0 且 commit 只含父票（修正前紅）；E2 對照：清單外路徑有變更時 failed 且 HEAD 不動，真實 CLI 構造同一情境 exit 75；全部無變更為 no-op。

**Version**: 2.44.22（本地變更）— `add-spawn-request` 的 SR 編號改為只取 Spawn Requests 章節內結構化條目（行首 `- **SR-N**`）的最大號加一，不再以全文 regex 掃整份票面。此前 Solution 等正文只要提到 `SR-N`（如草稿寫 SR-9）就被計入，首個 spawn request 會被編為 SR-10，出現空號。`resolve-spawn-request` 定位條目本就限章節內且錨定行首，正文提及不會誤命中，行為不變。E1 對照測試（`tests/test_spawn_request_numbering.py`）：正文含 SR-9 且章節為空時編為 SR-1；章節已有 SR-1、SR-2（條目內另提 SR-40）時編為 SR-3；resolve 定位不命中正文提及。

**Version**: 2.44.21（本地變更）— 破壞性變更：移除 `ticket version-shift` 命令。原因：三層目錄結構下 dry-run 即 exit 1（七處寫死扁平路徑）；扁平結構下也會整檔重寫 todolist、漏改他版本引用、遺失 topic 與舊 ID，且沒有任何流程依賴它。刪除 `commands/version_shift.py`、CLI 註冊、`VersionShiftMessages` 與對應測試。替代流程：`version-release start --version <目標版本>` 登記目標版本，`ticket migrate --config` 搬票，再手動完成 todolist 版本條目、worklog 主檔、舊目錄三步，每步驗證方式見 `references/migrate-command.md`〈整版改號流程〉。

**Version**: 2.44.20（本地變更）— `git_ops.commit_files_isolated` 在 `update-ref` 取 ref 鎖之前先以同一份 reference-transaction guard 預驗證新 commit，通過時於該次 `update-ref` 的環境帶 `GUARD_PREVALIDATED=<new>:<old>:<ref>`，hook shim（v4）命中即放行，持鎖期間不再啟動 python。此前 hook 內啟動 uv 與 python 掃描佔持鎖時間一半以上。（1）預驗證 `_prevalidate_guard_env(repo_root, commit_sha, old_head)`：分支以呼叫端已解析 repo_root 的 `symbolic-ref HEAD` 取得，不讀 CLAUDE_PROJECT_DIR（worktree 情境會指錯 checkout）；以預驗證模式（`GIT_REF_GUARD_PREVALIDATE_ONLY=1`）執行 guard，僅「無任何發現（含 WARN）、非合併、載入成功」才輸出乾淨標記並設 env；deny、WARN、MERGE_HEAD、detached HEAD、guard 缺席一律不設 env；guard 載入或執行失敗不設 env，且 stderr 與 `.claude/hook-logs/git-ops-prevalidate/` 日誌皆可見。（2）env 只隨該次 `update-ref` 傳遞，不寫入行程環境、其餘 git 呼叫不帶。（3）shim v4 先存整段 stdin，命中條件為整段 stdin 與 `<old> <new> <ref>` 單行逐字全等（單行、ref、old、new 一次綁定，且 old/new 須為十六進位、ref 須為 `refs/heads/` 開頭）；未命中把 stdin 原樣管線給 python，多 ref 交易含違規者照常以 rc=87 阻擋。（4）guard 本體新增預驗證模式輸出，一般 hook 行為不變。E1／E2 對照測試：shim 命中與 ref／new／old 不符、格式錯誤 env、多 ref 交易各一（不符者假 uv 皆回 87 且必須被呼叫並阻擋）；預驗證各條件不符即回 None；env 傳遞範圍；真實 git 倉庫端到端（乾淨提交鎖內零次 python、保護分支違規與 worktree 內違規皆被 hook 攔下）。

**Version**: 2.44.19（本地變更）— `complete` 與 `batch-complete` 的主 worklog 進度行改以行層級提交，不再整檔提交 worklog。（1）`worklog_appender.append_worklog_progress` 回傳值由 bool 改為實際插入的進度行（含結尾換行），未寫入（檔案不存在、冪等跳過、無日期區段、寫後驗證失敗、例外）回 None；新增 `worklog_append_spec(行)`，包成 `AppendSpec`，其 `replay` 以最後日期區段末尾為插入點在 HEAD 版本上重放。（2）`complete` 以 `append_lines={worklog: AppendSpec}` 併入同一筆 post-completion commit，`_auto_commit_completion_files` 新增選用參數 `append_lines`；worklog 不再列入整檔 `paths`，工作區 worklog 內他人未提交的修改不再被吸入。（3）`batch-complete` 此前只提交票檔，進度行留在工作區為已修改；現收集各票插入的行，以單一 `append_lines` 值併入批次提交，寫入後工作區乾淨。（4）他人修改了 worklog 既有行（工作區不是超集）時，進度行仍落在最後日期區段末尾，不落到檔尾。此前 2.44.11 對 `batch-complete` worklog 進度行「維持原行為」的註記由本版取代。測試：真實 repo 與真實 CLI 入口下，`batch-complete` 進度行與票檔同一 commit 且工作區乾淨（修正前 worklog 留為已修改）；工作區 worklog 含他人未提交行時 `complete` 與 `batch-complete` 的 HEAD 不含該行（修正前 `complete` 整檔吸入）；他人改了既有行時進度行落在日期區段內。`append_worklog_progress` 回傳契約測試同步改為斷言插入行與 None。

**Version**: 2.44.17（本地變更）— `git_ops.commit_files_isolated` 的 `append_lines` 值型別擴充：除純文字外可傳 `AppendSpec(text, replay)`，`replay(base, text)` 收 HEAD 版本全文與追加文字、回傳插入後全文。工作區缺檔或不是「HEAD + 本次行」超集時，有 `replay` 則在 HEAD 版本上重放插入，行落在呼叫端指定位置；此前一律接在 HEAD 末尾，中段插入型檔案（如 worklog 進度行）會落到檔尾。無 `replay` 的純文字值行為不變（超集依工作區行序投影，非超集接在 HEAD 末尾），`topic-assignments.txt` 等既有呼叫端不受影響。他人未提交內容在超集與非超集兩種情境下都不進入提交。測試（`tests/test_git_ops.py` 的 `TestAppendReplayFallback`）：非超集重放落點、無 replay 維持檔尾、超集忽略 replay 並排除他人行、非超集他人修改不被吸入。

**Version**: 2.44.16（本地變更）— `ticket migrate` 改為自動提交並補齊結構欄位改寫。（1）單票與批次 `--config` 的全部寫入（新檔、刪除的舊檔、各引用者、topic-assignments 追加行）以 `commit_ticket_mds_reporting` 單一隔離 commit 入庫，主路徑取仍存在的新檔；批次只提交成功項；提交最終失敗輸出 `[WARNING]`（列出全部路徑與未入庫的追加行）並回 exit 75，檔案保留在工作區。此前 migrate 寫完不提交且 exit 0，HEAD 會出現指向不存在 ID 的引用。（2）引用改寫補上 `discovered_during`、`closed_by`（字串或清單）與子孫的 `chain.root`／`chain.parent`。（3）`topic_assignments` 新增 `inherit_assignment`／`assignments_file_path`：新 ID 追加一行承接舊 ID 的主題，舊行保留（append-only），以 `append_lines` 只提交該行；此前新 ID 的 `list_assignments()` 回傳 None。（4）被遷移票新增 `previous_ids` 欄位（有序清單，每次遷移追加舊 ID，長度即遷移次數）；語意不同於撞號改號的 `migrated_from`（撞號前的原目標）。票面 body 與 Context Bundle 內的舊 ID 屬歷史事實，不改寫。E1 對照測試（`tests/test_migrate_autocommit.py`）：無鎖時 exit 0、工作區乾淨、恰增一個 commit 且含舊檔 D／新檔 A／引用者 M／topic 僅追加一行；殘留 ref 鎖時 exit 75、WARNING 列全部路徑；另含結構欄位改寫、previous_ids 與 body 保留、topic 承接、批次只提交成功項。

**Version**: 2.44.15（本地變更）— `complete` 的自動提交範圍加入本次被解鎖的票。範圍由「本票 md + 工作日誌」擴為再加上 cascade 解鎖的 children 與反向 blockedBy 解鎖的引用者（後者可跨版本），僅 save 成功者列入，save 失敗者不列入且原 WARNING 照常；同一筆 post-completion commit 的 body 列出被解鎖的票 ID，提交失敗時 exit 75 的補救指令 `git add` 列出全部路徑。變更理由：解鎖寫入是 complete 的連帶副作用，此前只提交本票與工作日誌，被解鎖的票留在工作區為已修改，可能被他人的提交吸入，或被還原回 blocked 而使解鎖靜默失效；跨版本不構成技術障礙，隔離索引提交本就以絕對路徑跨目錄。無解鎖對象時範圍不變（本票加工作日誌）。`_post_complete_cascade`、`_cascade_unblock_children`、`_reverse_unblock_blockedby` 新增選用參數 `saved_paths`（回傳值形狀不變），`_auto_commit_completion_files` 新增選用參數 `unblocked_paths`；移除程式內「不含 children 與 siblings」的過期註解。此前 2.44.11 對 complete 解鎖路徑「維持原行為」的註記由本版取代。測試（`tests/test_complete_auto_stage.py`）：真實 git repo 與真實 CLI 入口下，父票 complete 同時解鎖同版本 child 與跨版本引用者，三張票加工作日誌在同一 commit 且已追蹤檔案無未提交變更（修正前兩張被解鎖票留為已修改）；E1 對照無解鎖對象時範圍為本票加工作日誌；save 失敗的被解鎖票不列入；殘留 ref 鎖時 exit 75 且補救指令列出全部路徑。原先斷言 children／siblings 不進入提交清單的兩個 mock 測試改為斷言進入。

**Version**: 2.44.14（本地變更）— `git_ops.commit_files_isolated` 的提交範圍自我驗證改用 `git diff --no-renames`，不再受 `diff.renames` 設定影響。此前舊路徑刪除加新路徑新增（改名）時，diff 只回報新路徑，與預期的新舊兩路徑不符而誤判失敗並放棄提交。同時明確拒絕目錄路徑（回 failed 並說明須逐檔列出），docstring 寫明刪除與改名須列新舊路徑、主路徑須為存在的檔案。測試（`tests/test_git_ops.py`）：舊刪新增、改名並改內容加另一檔修改、跨目錄逐檔列舉三案（修正前紅），範圍外變更仍 failed 且不 update-ref，目錄路徑拒絕。

**Version**: 2.44.13（本地變更）— `git_ops._stage_appended_blob` 改依工作區行序投影 append-only 檔：提交內容為「HEAD 各行 + 本次各行」（multiset 配對，重複行按次數計，保留工作區順序，不含他人未提交的行）。兩個寫入者都在任一方提交前完成追加、且提交順序與追加順序相反時，提交後 HEAD 與工作區行序一致，檔案不再持續顯示已修改。工作區缺檔、不可讀或不是該 multiset 的超集時，退回原做法「HEAD 版本 + 本次行」。`commit_files_isolated` 的 `append_lines` 參數介面不變；docstring 契約由「提交內容只多出本次 text」改為「行集合恆為 HEAD + 本次，行序依工作區」。測試（`tests/test_git_ops.py`）：兩寫入者 6 種交錯順序（修正前 2 種持續為已修改）、他人未提交行夾在中間不被吸入、重複行 multiset 配對、缺檔與非超集退回。

**Version**: 2.44.12（本地變更，指向 tarrragon/claude#102）— `ticket track add-spawned` 寫入 spawned_tickets 時一併寫目標票的反向 `source_ticket`，與 `remove-spawned` 對稱。此前只寫單向，目標票 source_ticket 維持 null，`remove-spawned` 的反向清理對它無事可做、血緣視圖單向殘缺。規則：目標票 source_ticket 為空才寫入；已有值（無論是否為本票）保留原值不覆寫，已有不同值時沿用既有 WARNING；目標票不存在或版本無法解析時略過。跨版本成立（目標票各自依自身 ID 解析版本與路徑）。本票與被寫入的目標票改以 `commit_ticket_mds_reporting` 單一 commit 提交；反向寫入發生在本票 file_lock 釋放後，各目標票獨立上鎖不巢狀。新增 `_set_reverse_source_if_unset`（fields.py），無簽名變更。E1／E2 對照測試（`tests/test_add_spawned_reverse_source.py`）：寫入後 B.source_ticket 為 A（修前為 null）、已有不同 source 保留加 WARNING、add 後 remove 雙方欄位還原、跨版本、重複 add 冪等。

**Version**: 2.44.11（本地變更）— 一次寫多張票的命令納入 auto-commit 與失敗可見性：多張票以單一 commit 提交，最終失敗輸出 `[WARNING]` 並回 exit 75，非 git repo 仍只印 skipped 且 exit 0。（1）`git_utils` 新增 `commit_ticket_mds_reporting(label, ticket_paths, ticket_id, section, operation)`：路徑去重、第一個為主票、其餘走 `extra_paths` 併入同一提交，空清單不提交；`format_write_command_commit_failure` 新增選用參數 `extra_paths`，補救指令的 `git add` 列出全部路徑（既有呼叫形態不變，`commit_ticket_md_reporting` 亦會轉傳 `extra_paths`）。（2）改為單一 commit 並回 75：`add-child`（父加子兩張）、`set-parent`（子、舊父、新父，至多三張）、`batch-claim`／`batch-complete`（全部寫入成功的票，迴圈結束後一次提交；全失敗無檔可提交，維持 exit 2；提交失敗的 75 優先於 0）、`batch-create`（新建的全部票檔，75 優先於部分失敗的 1）、`generate`（新生成的全部票檔）。（3）單票但此前從未提交：`dispatch`（有落票才提交，骨架 prompt 照常輸出後回 75）、`claim`（提交置於 Context Bundle 抽取之後，使 claim 的全部寫入一次入庫）、`release`、`close`。（4）不改並註明理由：`version-shift`（搬移票檔與版本目錄、改寫 todolist 與跨版本引用、備份，含刪除與改名，不是「票檔集合寫入」）、`migrate`（改票號＝改名加全庫引用改寫，同理）、`complete` 的 cascade／反向 blockedBy 解鎖（先前定案 complete 的提交範圍為本票加 worklog，被解鎖的票可跨版本）、`batch-complete` 追加的 worklog 進度行（非票檔），四項維持原行為，另案追蹤。（5）讀 exit code 的消費者同步：`track.py` 的 `claim`／`release` 包裝原本只在 rc 為 0 時寫入或移除 lease，現與 `complete` 對稱，0 與 75 皆處理；`parallel-claim-audit-hook.is_claim_successful` 原以 stderr 子字串（含 `failed`）判斷失敗，claim 回 75 時原因文字可能含 `failed` 而漏記審計，現以 `exit_code == 75` 為權威、WARNING 固定片語為後備。其餘 hook 與 python 呼叫端全域盤點（`.claude/hooks`、`.claude/skills/*/hooks`、`.claude/skills` 內 python）無其他讀取這些命令 exit code 者。`tests/test_track_batch.py` 以 mock 取代 `save_ticket`（票檔不存在），加 autouse 樁停用批次尾端提交；提交行為改由 E1 測試覆蓋。E1 對照測試（`tests/test_multi_ticket_autocommit_scope.py`，fixture 沿用單票版並在 fixture repo 的 `.gitignore` 忽略 `.claude/hook-logs/`，使結果不依是否在 Claude session 內執行）：同一真實 git repo，無鎖時 exit 0、無 WARNING、工作區乾淨且恰增加一個 commit、涵蓋全部被寫的票檔；殘留 ref 鎖時 exit 75、輸出 `[WARNING]`、票檔仍在工作區；另含 `commit_ticket_mds_reporting` 單元測試（單一 commit、去重與空清單、補救指令列出每個路徑）。

**Version**: 2.44.10（本地變更）— 寫入票面的 `ticket track` 子命令統一走 `git_utils.commit_ticket_md_reporting`：預設自動提交，最終失敗輸出 `[WARNING]` 並回 exit 75（`EXIT_AUTO_COMMIT_FAILED`），非 git repo 仍只印 skipped 且 exit 0。（1）此前從未提交的 `execute_set_field` 家族（`set-who`／`set-title`／`set-what`／`set-when`／`set-why`／`set-how`／`set-priority`，以及 `set-where` 的整體覆寫路徑）改為在 file_lock 內寫入後立即提交，寫入後工作區不再留未提交的票檔；`set-where`／`set-how` 的子欄位路徑（`_execute_set_dict_subfields`）同樣納入。（2）此前失敗只印 skipped、rc 為 0 的命令改回 75：`set-scope-blocker`、`add-acceptance`、`set-acceptance`、`add-spawned`、`remove-spawned`（含反向 `source_ticket` 欄位的提交；`_clear_reverse_source_if_matches` 新增選用的 `commit_failures` 收集參數，回傳值語意不變）、`add-spawn-request`、`resolve-spawn-request`、`register-artifact`、`resolve-artifact`、`add-exempt-marker`、`fix-multi-view-status`、`set-closed-by`、`restore`。（3）新增提交：`remove-acceptance`、`set-decision-tree`、`phase`、`set-blocked-by`／`set-related-to`。（4）不改：`set-parent`／`add-child`（一次寫多張票，`commit_ticket_md_reporting` 目前只收單一路徑）、`batch-claim`／`batch-complete`、`dispatch`、`version-shift`、`migrate` 等多票或非欄位寫入命令，維持原行為，另案追蹤。（5）讀這些命令 exit code 的 hook 同步：`dispatch-identity-bind-hook` 對 `set-who` 的判讀由「非 0 即失敗」改為 0 與 75 皆視為已綁定；其餘 hook 在前一版已是 75 感知或只讀 stderr。E1 對照測試（`tests/test_write_command_autocommit_scope.py`）：同一真實 git repo、真實票檔、真實 CLI 入口下，無鎖時每個命令 exit 0、無 WARNING、`git status --porcelain` 為空；殘留 ref 鎖時每個命令 exit 75 並輸出 `[WARNING]`。hook 端對照見 `tests/test_hooks_exit_code_75.py`。

**Version**: 2.44.9（本地變更）— `ticket create --parent <ANA>`、`--blocked-by <ANA>` 與 `ticket track set-blocked-by`（replace／`--add`）新增耦合後果提示，只寫 stderr，exit code 不變。ANA 掛非終態 children 時不能 complete，被 blockedBy 的 ANA 不 complete 則依賴它的票一直等；提示把這條後果在建票或設依賴當下說出來。兩種觸發：`--parent` 指向的 ANA 已被其他非終態票 blockedBy（列出受影響的票）；blockedBy 目標為有非終態 children 的 ANA（列出 children）。判斷改讀票庫：依賴者以 `list_tickets` 反查 blockedBy，children 讀 ANA 的 `children` 欄位；終態判定用 `TERMINAL_STATUSES`。新增 `lib/ana_coupling_hint.py`。E1 對照測試（`test_ana_coupling_hint.py`）：同 fixture 下提示案與不提示案成對，不提示案為父票非 ANA、ANA 無依賴者、依賴者已終態、children 已終態、blockedBy 目標非 ANA、`--remove`；每案斷言 exit code 為 0。 參考文件已同步：`field-semantics.md` 阻擋語意表補 children 對 blockedBy 下游的傳遞效果列，`track-command.md` 的 `--force` 描述對齊 hook 實際旁路範圍，`create-command.md` 的 `--source-ticket` 兩處不再導向 ANA 落地；只改文件與註解，版號不升。

**Version**: 2.44.8（本地變更）— `ticket track set-parent`、`add-child`、`batch-claim`、`batch-complete` 未給 `--version` 時，版本改從 ID 位置參數解析，不再退回只看 active 版本的自動偵測。根因：`track.execute` 只讀 `args.ticket_id` 取版本，這四個子命令的位置參數名為 `child_id`／`parent_id`／`ticket_ids`，取不到而落到自動偵測，planned 版本的票回報「找不到 Ticket」。新增 `_ticket_id_arg_version`，依序取 `ticket_id`／`child_id`／`parent_id`／`ticket_ids`（逗號分隔取第一個）；ID 解析不出版本才退回自動偵測，`--version` 顯式值仍最優先。其餘 track 子命令位置參數皆為 `ticket_id`，本就共用同一段解析，無同型缺口。`batch-*` 一次只解析一個版本（取第一個 ID），跨版本混合清單須自行給 `--version`。E1 對照測試：planned 版本的票同 fixture 下 `set-parent --clear` 給 `--version` 成功、不給修前回報找不到而修後成功；`add-child` 同；顯式 `--version` 指向別版時仍尊重顯式值。

**Version**: 2.44.7（本地變更）— 修復 ticket CLI 提交後共用 index 留下過期 entry，並讓寫入命令的 auto-commit 最終失敗可見。（1）`git_ops._sync_shared_index_after_commit` 改讀「呼叫當下 HEAD」的 blob 寫回共用 index，不再寫本次 tree 的 blob：兩次 CAS 提交同一檔案且同步順序顛倒（路徑 B）時，晚到的舊同步不再把 entry 寫成比 HEAD 舊。他方保護：共用 index 該 entry 既不等於本次 commit 的 parent 版本、也不等於本次 tree 版本或當下 HEAD 版本時視為他方另外 stage，不覆寫並印 WARNING（含 `git restore --staged` 指令）。同步最終失敗（路徑 A，鎖重試用盡）的 WARNING 改為列出受影響路徑與補救指令。不刪鎖、不做全量 read-tree。函式簽名新增選用參數 `old_head`（既有三參數呼叫形態不變）。（2）`append-log`、`check-acceptance`（單筆與 `--all`）、`complete` 的 auto-commit 最終失敗比照 create：輸出 `[WARNING]`（原因、鎖檔路徑、補救指令），退出碼 75（`EXIT_AUTO_COMMIT_FAILED`）；非 git repo 仍只印 skipped 且 exit 0。共用收尾 `git_utils.commit_ticket_md_reporting`。`complete` 回 75 時票已完成，`track complete` 仍釋放 lease、`handoff` 的 complete 步驟視為完成。E1 對照測試：同 fixture 下無鎖成功（無 WARNING、exit 0）與殘鎖失敗（WARNING、exit 75）；同步順序正常 vs 顛倒；他方 stage vs 無他方 stage。未涵蓋：`set-how`／`set-who`／`set-priority` 等 `execute_set_field` 家族原本就不 auto-commit（非失敗被吞，是從未提交），以及 `set-where`、`add-acceptance`、`add-spawned`、spawn request、artifact 等其餘寫入命令仍為非致命 skipped，另案追蹤。（3）讀取 ticket 寫入命令 exit code 的 hook 同步調整：`parallel-dispatch-verification-hook`、`handoff-cleanup-hook`、`needs-context-listener-hook` 將 0 與 75 都視為「動作已完成」照常執行；`cli-error-feedback-hook` 把 75 當 0 處理，不補錯誤引導。原因是 75 的 stderr 是 WARNING，不是 CLI 錯誤。reclaim 遇 append-log 回 75 時，改印「日誌已寫入，自動提交失敗」。E1 對照：每個 hook 以 0、75、1 各跑一次。（4）合併後實測補修兩點。其一，他方保護規則會把過期 entry 永久卡住：第一次同步失敗後 entry 停在舊版，其後每次同步都因「不等於 parent／tree／HEAD」判為他方 stage 而不覆寫。判定「己方歷史版本」的依據加上「entry 的 blob 出現在該路徑 HEAD 可達的最近 50 次提交中」（`_OWN_HISTORY_LOOKBACK`；同步失敗罕見、其後累積的提交數遠低於 50，且只在前三項比對未命中時才進入，正常路徑零額外成本）。從未提交過的 blob 仍視為他方 stage，不覆寫。其二，共用 index 同步中持有 index.lock 的 `update-index`（`--index-info`、`--force-remove`）比照 update-ref 不設 timeout：被 `_GIT_TIMEOUT` 殺掉會殘留鎖。update-index 無 hook 可掛，測試以 `subprocess.run` 包裝模擬持鎖耗時超過 timeout。E1／E2 對照測試：三次提交且第一次同步失敗後第二次同步 entry 寫成 HEAD、從未提交的 blob 不覆寫、回溯上限為 1 時超出範圍不覆寫、update-index 遇模擬超時不殘留 index.lock。

**Version**: 2.44.6（本地變更）— `ticket create` 的 auto-commit 失敗不再靜默，並修正殘骸鎖的成因。實測根因：`commit_files_isolated` 的 `update-ref` 持有 HEAD.lock／分支 ref 鎖期間會執行 reference-transaction hook，高負載下 hook 超過 `_GIT_TIMEOUT`（10 秒），`subprocess.run` 逾時殺掉 git，鎖殘留，其後每次提交撞鎖失敗。修法：（1）`update-ref` 不設 timeout（`git_ops._run_git` 的 timeout 預設改為呼叫當下讀取模組層 `_GIT_TIMEOUT` 的哨兵，`None` 代表不設）；其餘持鎖步驟作用於私有臨時 index 或為毫秒級，維持預設。（2）`git_utils.auto_commit_ticket_md_with_retry`：git_failed 且屬暫時性鎖競爭（非過期殘骸診斷）時退避重試，等待總和上限約 5 秒；`_auto_commit_ticket_md` 新增 `result_out` 帶回失敗原因，非 git repo 回 `not_git_repo`。（3）最終失敗時 create 輸出 `[WARNING]`（原因、鎖檔路徑、補救指令），票檔保留，退出碼 75（`EXIT_AUTO_COMMIT_FAILED`，sysexits EX_TEMPFAIL），記於 `references/create-command.md`；工具絕不自動刪除鎖檔。E1／E2 對照測試：過期鎖警告加退出碼、新鮮鎖不判過期、鎖於重試期間釋放則靜默成功、慢 reference-transaction hook 不殘留鎖。

**Version**: 2.44.5（本地變更，2.44.4 的回歸修正）— 2.44.4 把 `create --where` 改為 `action="append"` 後，`args.where_files` 由字串變為字串清單，但主題推導 S2 的 `topic_inference.infer_topic_from_files` 仍對其呼叫 `.split(",")`：給 `--where` 且未給 `--topic`／`--new-topic`／`--no-topic` 時，`ticket create` 以 `AttributeError: 'list' object has no attribute 'split'` 崩潰。改用 `lib/list_args.py` 的 `expand_list_arg` 正規化，同時接受清單與逗號字串。2.44.4 的測試只覆蓋 create 解析函式內的消費點，未覆蓋繞過該函式直接讀 `args.where_files` 的主題推導路徑。E1 對照測試：清單與逗號字串兩種輸入推導結果相同；端到端以真實 argv `--where x --where y` 且不給主題旗標建票，rc=0 且 S2 照常推導。

**Version**: 2.44.4（本地變更）— `ticket create` 的 `--blocked-by`、`--related-to`、`--where` 改 `action="append"`，同批 `track set-where --files`、`track add-spawn-request --files` 一併處理（重複給同樣靜默丟值；set-where 整次呼叫仍整體覆寫 where.files），可重複給且相容逗號分隔（共用 `ticket_system/lib/list_args.py` 的 `expand_list_arg`：去空白、去空項、保序去重）。此前重複給只保留最後一個值且無警告，blockedBy 缺漏會讓 runqueue 誤判票可執行。E1 對照測試：重複旗標與逗號寫法結果相同、混合寫法保序去重。

**Version**: 2.44.3（本地變更，指向 tarrragon/claude#55）— `ticket create` 的可攜問題分流閘門（`PORTABLE_ISSUE_UNDEDUPED`）改以「路徑是否會被 sync-push 推到 canonical」判定，不再只看 `.claude/` 前綴：`field_validators.is_portable_where_files` 對每條 `.claude/` 路徑經 `claude_lib_loader.load_claude_lib` 載入 `sync_exclude_manifest`，重用 `load_sync_skills_config`／`should_exclude_skill(direction="push")`／`should_exclude`，sync-skills.yaml 宣告 private（或 mode=select 下不在 include、mode=none）的 skill 路徑與同步排除清單內路徑不算可攜；全數 `.claude/` 路徑皆不推送時不觸發閘門，含任一會推送的路徑仍觸發。manifest 不可用或設定檔解析失敗時退回原行為（視為會推送，stderr 留訊息）。E1／E2 對照測試：全在 private skill 下不觸發、同路徑無 private 宣告觸發、混入非 private `.claude/` 路徑仍觸發、mode=select 下 include 內外 skill 各異。版號取 2.44.3 而非 2.44.2：2.44.2 尚待推送，不論其是否已推送皆不撞號。

**Version**: 2.44.2（本地變更，指向 tarrragon/claude#55）— `ticket create` 的 auto-commit 連同建票旁路寫入進同一個隔離索引提交：`topic-assignments.txt` 的主題行、`--source-ticket` 來源票的 `spawned_tickets` 回填。此前只提交新票 md，兩者殘留工作區，被下一個不相干提交吸入或被誤認為他人遺留。`git_ops.commit_files_isolated` 新增 `append_lines`（路徑 -> 追加文字）：該檔提交內容為「HEAD 版本 + 追加文字」而非整檔，多寫入者 append-only 檔不會帶入他人未提交的行；提交範圍自我驗證與共用 index 同步一併涵蓋。`git_utils._auto_commit_ticket_md` 新增 `extra_paths`／`append_lines`（預設 None，既有呼叫端形態不變）。來源票僅在其內容含新票 ID 時才納入（回填失敗則無變更，納入會使自我驗證失敗）。同批涵蓋 `--new-topic` 的 `topics-registry.txt` 註冊（同樣走 `append_lines`，只帶本次追加的一行；先呼叫 `append_topic` 以得知本次是否真的追加）與 `--parent` 的母票 `children` 回填（與來源票同一判準：母票內容含新票 ID 才納入）。E1／E2 對照測試：有主題 vs `--no-topic`、來源票回填、母票回填、registry 行（新主題 vs 既有主題）、他人未提交的 assignments／registry 行不被吸入。 追加（同批發版）：worktree 派發骨架收尾句明示「只提交產品檔、票面由主 repo CLI 寫入並自動提交」，`ticket track commit --worktree` 輸入含票自身 md 時拒絕（票面依 root 分離設計不在 worktree 提交，副本為舊版本，合回 main 會使票面狀態倒退）；不帶 `--worktree` 的既有行為（ANA 票提交自身 md）不變。`agent-dispatch-template.md` 對應段同步。E1 對照測試：worktree 提交帶票面 vs 不帶，前者拒絕且 HEAD 不動、後者分支僅含產品檔；worktree 變體收尾句含「票面／產品檔／主 repo」而 none 變體不含。

**Version**: 2.44.1（本地變更，指向 tarrragon/claude#111）— 讀取 git 路徑清單改 `-z` 以 NUL 切分，不再受 `core.quotepath` 影響：`git_ops.commit_files_isolated` 的 `diff --name-only` 自我驗證與 `_sync_shared_index_after_commit` 的 `ls-tree` 解析同批修正（只修前者時 CJK 路徑會被判缺席，`update-index --force-remove` 誤刪共用 index 項目）；`track_commit` 目錄展開的 `status --porcelain`、`ticket_builder.list_ticket_files_from_main` 的 `ls-tree` 同改；`ticket-md-auto-commit-hook` 移除部分處理用的 `.strip('"')`（源頭已由共用層 `get_uncommitted_files` 改 `-z`）。E2 對照測試：tmp git repo 以 CJK／ASCII 檔名 fixture 跑隔離索引提交、目錄展開、ls-tree 列舉，CJK 案修前紅、修後綠，ASCII 兩態皆綠。

**Version**: 2.44.0（本地變更，指向 tarrragon/claude#101）— `agent-dispatch-validation-hook` 拆除審查模式關鍵字豁免（`REVIEW_MODE_KEYWORDS`、`_is_review_mode_prompt`、全文子字串放行分支）：實作票收尾標準用語「Phase 4 評估」必然命中子字串，實作派發被放行至共用主工作樹，守衛失效方向為放行。審查豁免唯一路徑為 prompt 首行 `Dispatch-Mode: readonly`。外部 `.claude/` 阻擋後放行順序改為 readonly 首行、`isolation=worktree`、純主 repo `.claude/`（ARCH-015）、阻擋；帶 isolation 的派發 log 記為 worktree 放行。E2 對照測試：含「Phase 4 評估」無 isolation 者阻擋、加首行宣告者放行、帶 isolation 者 log 為 worktree 放行。

**Version**: 2.43.0（本地變更，指向 tarrragon/claude#101）— `ticket track dispatch` 骨架感知派發位置：新增 `--isolation {worktree,none}`（預設不帶＝none），worktree 變體 normal 骨架收尾句改 `ticket track commit` → `ticket track finish` 並註明 finish 被隔離守衛拒絕時交還 PM 代跑（收尾句以 `CLOSING_BY_ISOLATION` 對表選用）；未帶旗標且 where.files 含非豁免路徑時 stderr WARNING（不阻擋，豁免清單同 branch-verify-hook）。`--kind review` 骨架首行加 `Dispatch-Mode: readonly`（normal 不帶）。E1 對照測試：帶與不帶 isolation 收尾句不同、review 與 normal 首行不同、警告三情境（非豁免／全豁免／明示旗標）各異。

**Version**: 2.42.5（本地變更，指向 tarrragon/claude#55）— 讀取端支援跨版本 blocker：`blocker_resolution` 新增 `resolve_blocker`（版本內 map 查無時以 blocker ID 自身的版本前綴載入，取不到版本或載入失敗維持「未解除」），`is_fully_unblocked` 與 `track_runqueue._unresolved_blockers` 共用，消除第二份判定實作的漂移空間。`complete` 的反向解鎖除本版本外，加掃 todolist 中尚未 completed 的其他版本（新增 `list_open_versions`；候選以 ID 去重、以候選自身版本落盤），被其他版本 blocker 擋住的票 complete 後可由 blocked 轉 pending 並列出。不變：`validate_blocked_by_references` 的循環偵測仍只看單一版本。E1／E2 對照測試：跨版本 completed／pending／真不存在三案判定各異，反向解鎖含無關票對照。

**Version**: 2.42.4（本地變更，指向 tarrragon/claude#55）— `set-related-to`、`set-blocked-by`、`create --blocked-by` 改以被引用 ID 自身的版本前綴驗證存在性（新增 `field_validators.resolve_reference_version`，取不到版本前綴才退回目標票版本），修復引用建在其他版本的 ticket 時一律回報找不到的問題。載入仍經 `track_relations` 與 `field_validators` 模組層的 `load_ticket`。不變：`validate_blocked_by_references` 的循環偵測仍只看單一版本。E1／E2 對照測試：替身以 `(version, id)` 為鍵，兩個方向的跨版本引用成功，真不存在的 ID 仍報找不到。讀取端（blocker 解除判定、runqueue、complete 反向解鎖）由後續子票處理。

**Version**: 2.42.3（本地變更，指向 tarrragon/claude#77）— `complete` 內建 auto-commit 只在工作日誌本次確實寫入時才把它列入提交範圍：`append_worklog_progress` 回傳 bool（True＝本次寫入；檔案不存在、冪等跳過、無日期標題區段、寫後驗證失敗、例外皆 False），`complete()` 據此決定 `modified_paths`。此前無條件列入，工作日誌未變更時 `commit_files_isolated` 自我驗證（實際變更須等於預期）失敗，整批提交放棄，連票面 md 也未提交。`commit_files_isolated` 的自我驗證不放寬（影響所有呼叫端）。`track_batch` 忽略回傳值，不受影響。E1 對照測試：同批 fixture 下追加回傳 True／False 兩案，提交範圍的工作日誌成員不同。

**Version**: 2.42.2（本地變更，指向 tarrragon/claude#55）— `ticket track commit` 將票自身 md 視為隱含可寫範圍：ANA 票 where.files 預設唯讀，導致無法提交自己的票面（誤報「未宣告任何寫入路徑」）。輸入僅票自身 md 時放行；輸入含其他路徑時判定不變（宣告為空仍沿用原錯誤與 ANA `::write` 說明，非票面路徑仍整批拒絕）。E2 對照測試：票自身 md 放行、票自身 md 搭配非票面路徑拒絕。

**Version**: 2.42.1（本地變更，指向 tarrragon/claude#102）— `acceptance_auditor._check_spawned_recursive` 改以衍生票自身 ID 的版本前綴載入 spawned（`extract_version_from_ticket_id`，取不到才退回父票版本），修復建在其他版本的合法衍生票在 complete ANA 票時一律被判 `not_found` 的問題（此前只能整批 `--yes-spawned` 放行）。`_check_children_recursive` 不受影響（children ID 恆以父票 ID 為前綴）。E1 對照測試：同批 fixture 下跨版本存在與真不存在兩案結果不同。

**Version**: 2.42.0 — `migrate` 碰撞行為改為改號而非拒絕：實際執行階段（無 `--force-overwrite`）目標 ID 已存在時，改取目標版本同 Wave 下一可用序號完成遷移，並於改號後票面寫入 `migrated_from: <原目標 ID>`；dry-run 對碰撞改判 FAIL（原為可放行的 WARNING）並印改號預覽，供 `version-release finish --dry-run` 對前移撞號提早止血。`--force-overwrite` 覆寫語意不變（仍記錄 audit log 後覆寫）。批量遷移移除碰撞 pre-scan fail-fast——碰撞不再是需要整批擋下的失敗，改由每筆遷移各自對當下檔案系統狀態判斷並改號，天然支援批次內連環碰撞（前一筆改號後的新目標仍會被下一筆的碰撞檢查看見）。動機：多 PM 或跨版本並行建票時，`finish` 只換版本前綴保留原序號，撞號必然發生；過渡期僅能人工遷到空號。

**Version**: 2.41.0 — 版本溢出目標規則改為優先路由至最近的「開放後繼版本」（todolist.yaml 中版本號較大、狀態 planned/active 且未 `scope: frozen` 者），未命中才依動詞算 patch+1／minor+1；`_suggest_next_patch` 對未凍結的 active 版本同步改為直接建議該 active，不再誤算未在 todolist.yaml 註冊的 patch+1（新增 `find_open_successor`，`references/create-command.md`〈版本範圍凍結硬閘門〉溢出目標表同步更新，WRAP canonical #55，2026-09-23）。

**Version**: 2.40.1 — `references/create-command.md`〈版本範圍凍結硬閘門〉三個範例的 `--where` 值由具體檔名改為 `<path>` 佔位符：具體檔名在 consumer 專案不存在，sync 守衛判為失效引用而中止推送；佔位符同時避免讀者把示意值當可複製的實值（2026-09-23）。

**Version**: 2.40.0 — 新增 `set-scope-blocker <id> --reason <text>|--clear` 子命令：事後設定或清除 frontmatter `scope_blocker` 欄位，`--reason`/`--clear` 互斥、空字串理由視同未給同樣拒絕。動機：`scope_blocker` 原僅在 `create` 建票當下可寫入（`--scope-blocker`），凍結前已存在的必要 pending 票沒有建立時機補這個欄位，發版檢查（依 `scope_blocker` 區分阻擋與前移）會把它們誤判為可前移，必要工作因此被搬到下一版本。配套 `.claude/pm-rules/version-progression.md`〈版本生命週期〉凍結步驟補「回溯標記既有必要票」動作。詳見 `references/track-command.md`〈UPDATE 操作〉、〈CLI 可修改欄位 vs 手動編輯欄位〉。

**Version**: 2.39.0 — `create` 版本註冊檢查放寬收 `planned` 版本（原僅收 `active`），修補 2.38.0 版本範圍凍結閘門提示的出路「先登記下一版本再建票」成為死路的問題——剛登記的版本狀態必為 `planned`，原判準仍會拒絕。動機：執行早已與版本解耦（生命週期模組對版本狀態零檢查），「planned = 要等啟用才能執行」的前提不成立。`VERSION_NOT_ACTIVE` 訊息改寫為「只有 planned 或 active 版本可建票」；`completed` 版本仍拒。同時退役 `_suggest_next_patch` 相對「最新已完成版本」計算版本歸屬引導的舊基準——版本推進後對非功能動詞根票恆建議未註冊版本，且與凍結閘門印出的溢出目標互相矛盾（基準不同源），改為相對 active 版本 patch+1，與 `suggest_overflow_version` 同一基準。`--scope-blocker` 放行理由新增持久化為 frontmatter 選填欄位 `scope_blocker`，供發版側查詢哪些票被明確放行進已凍結版本。詳見 `references/create-command.md`〈版本範圍凍結硬閘門〉、`references/field-semantics.md`〈scope_blocker 欄位語意〉。

**Version**: 2.38.0 — 新增 `create` 的版本範圍凍結硬閘門：`docs/todolist.yaml` 版本條目新增選填欄位 `scope`（值 `frozen`；缺席即開放，向後相容），目標版本凍結時，無 `--parent` 的根票被阻擋，訊息含相對凍結版本計算的溢出目標（IMP 且新功能動詞 → minor+1.0，其餘 → patch+1）與二擇一處置；`--scope-blocker` 須帶非空理由才放行，僅給旗標或空字串仍阻擋；`--parent` 子票繼承父票版本不經此閘門。動機：0.1.0 pending 池 83 張無法分辨必要與非必要，現有版本歸屬引導只有「功能 vs 修復」一個軸，缺「目標版本現在還收不收票」的軸。形態比照 2.36.0 可攜問題分流閘門（正交，同在 create 驗證層）。新增 `is_version_scope_frozen` / `suggest_overflow_version`（`lib/version.py`）、`validate_version_scope_gate`（`lib/field_validators.py`）。詳見 `references/create-command.md`〈版本範圍凍結硬閘門〉。

**Version**: 2.37.0 — 新增 `restore` 子命令：`closed` 票唯一合法出邊（closed -> pending），修補三條路同時封死的死局（`release`/`claim` 被 enum-gate 擋下、ticket md 直接 Edit 被 `ticket-file-access-guard-hook` 阻擋）。`--reason` 必填，落地清除 `close_reason`/`close_reason_note`/`closed_by`/`closed_at`/`completed_at` 五個 close 相關欄位，並寫入 `restored_at`/`restored_by`/`restore_reason` 還原記錄，走 auto-commit。`STATUS_TRANSITIONS` 新增 `closed -> pending` 唯一出邊，僅供本命令觸發：`release` 另補 app-level guard 明確拒絕 closed 票，`claim` 恆將 closed 導向 `in_progress`（不在新開放出邊內）——兩者對 closed 票仍被擋下，測試各附一個該紅輸入驗證。動機：一次誤判判準的關票掃蕩誤關 11 張執行票，而 closed 原無任何還原路徑，不可逆操作配上會誤判的判準等於把誤差率轉成永久損失。

**Version**: 2.36.0 — 新增 `create` 的可攜問題分流硬閘門：`--where` 全數落在 `.claude/` 之下時視為可攜問題（根源在框架通用資產，合法收件方是 canonical framework issue 非本地 ticket），未帶 `--dedup-checked` 查重結論即 `[ERROR]` + `exit 1` 阻擋。動機：單一 session 內新建多張票，其中半數以上的問題在 canonical 已有 open issue 卻全程未查重；既有的 where.files 撞檔熱度提示（僅警告）已證實對此類失效無效。`--dedup-checked` 的值即查重結論本身（issue 號或 `none`），純旗標存在不放行。新增 `is_portable_where_files` / `validate_portable_issue_gate`（`field_validators.py`），僅做路徑層級機械判準，不判斷 why 欄語意。**阻擋訊息明寫「命中 issue 不等於不該建票」**：`framework-issue` 的模型是「ticket 記執行，issue 記問題」，命中既有 issue 後仍須判斷本票是記錄/分析問題（observe 附加、不建票）還是執行該 issue 解法的程式碼變更（issue 號即查重結論，仍應建票）——此區分本身無法自動判準，發生在本票初次落地時：路徑判準字面上會擋下這張票自己（`where.files` 是純 `.claude/` 的 `create.py`），原始訊息文字誤導成「命中即不建票」，經一次誤關閉票的實例修正。詳見 `references/create-command.md`〈可攜問題分流硬閘門〉。

**Version**: 2.35.0 — 累積四項先前已落地但版號未遞增的修法，本次補記。(1) `create --no-topic` 改以哨兵短路 S1／S2 自動推導：原本旗標只在報告層生效，上游繼承路徑仍會指派主題，旗標對該路徑等同空操作。(2) ref 鎖重試條件與鎖齡判讀（`lib/git_ops.py`）：區分並行活鎖與崩潰殘骸，殘骸不自行移除而是回報鎖檔內容與鎖齡供溯源，並在 HEAD 於提交期間被並行移動時給出明確訊息。(3) `add-acceptance` 剝除誤帶入的核取方塊前綴並補 help 說明，附迴歸測試。(4) `create` 一律回報本次存入的驗收條數與逐條內容，使「存進去的與打算存的是否相同」不需另外查詢即可核對。另含 `track_dispatch_validate` 合理性檢查的判準調整與 `topic_inference` 的對應更新，測試同步新增。

**Version**: 2.34.0
**Last Updated**: 2026-09-08
**Status**: Completed

**Change Log**:

- v2.34.0 (2026-09-08): `hook-liveness` 以檔名查詢不再回 0 筆，且查無時的訊息不再與「hook 未觸發」同形
  - **成因**：`resolve_hook_name` 只認 `HOOK_NAME` 常數，但 82/122 個 `.claude/hooks/*.py` 是把字面字串直接傳給 `run_hook_safely(main, "...")`（與常數寫法互斥不重疊）；輸入為不含 `.py` 的檔名 stem 時完全不觸發檔案解析。實測 82 個有內部名稱的 hook：30 個檔名與內部名稱一致、51 個僅差 `-hook` 後綴、1 個結構性不同（`task-dispatch-readiness-check` 對 `agent-dispatch-check`）
  - **修法**：改以掃描 `run_hook_safely` 呼叫的字面參數為第一優先權威來源（那正是 liveness `hook` 欄位的實際寫入值），並新增「輸入不含副檔名時嘗試 `.claude/hooks/<輸入>.py`」的解析層。兩類不一致收斂到同一條「找到真實檔案、讀真實原始碼」路徑，**未採去後綴啟發式或硬編碼對照表**——啟發式涵蓋 51 個但會在第 52 個身上靜默回 0，複製本次要消除的失效
  - **訊息**：0 筆結果依解析來源是否「已由原始碼確認」分流。未確認時列出已嘗試的全部解析形式並明寫「0 筆不代表 hook 未觸發」，不再把 hook 未觸發列為候選解釋。查詢工具的失敗形態不得與它要偵測的失敗形態同形——否則驗證者可能去修一個沒壞的 hook，或撤掉一個正在運作的防護
  - TDD：還原舊實作驗證 11 個新測試 RED，修復後 21/21 GREEN

- v2.33.1 (2026-09-08): `--prune` 的寫入路徑改走框架 lib 的共用協定，修掉兩個獨立缺陷。前一版新增票終態判準提高了 `--prune` 的使用頻率，使既有缺口的暴露面隨之放大
  - **lost update**：原本 `_prune_stale_orphan_entries` 是無鎖純函式，其輸出直接餵進 `dispatch_file.write_text(...)`，讀取到寫入之間他方 `record_dispatch` 新增的記錄被整批覆蓋。紅燈測試先重現此競態（謂詞在鎖內卡住、另一執行緒同時寫入，修法前 `descriptions` 被清空）
  - **非原子寫入**：`write_text` 直寫在同一檔案系統內非原子，無鎖讀端（`is_file_under_dispatch` 等查詢路徑）可能讀到截斷內容。此問題在框架 lib 的 `_write_state` 早已改為暫存檔 + `os.replace` 修掉，本路徑仍停在修掉之前的形態
  - **修法**：刪除 `_prune_stale_orphan_entries`，改以 `_make_prune_predicate`（同一 A/B 判準，改為逐條 closure）傳入框架 lib 新增的 `prune_dispatches`，由後者在既有 `_state_lock` 內完成整個 read-modify-write 並沿用 `_write_state`。**不在本 skill 重新實作鎖與原子寫**——同一份狀態檔已有兩個寫入者，再加一份實作只會讓下一個寫入者重蹈覆轍
  - 模組不可用時 fail-open（跳過清理並寫 stderr），不回退到舊的不安全寫入
  - 已知取捨：謂詞 `_is_ticket_terminal` 會讀票檔，該 I/O 現在在鎖內執行，鎖持有時間變長。對 `--prune` 這類手動低頻命令方向正確；若日後搬到高頻路徑需重新評估

- v2.33.0 (2026-09-08): 派發記錄的清除改由事件觸發，不再只靠逾時。既有的 `cleanup_expired`（`turn_ended_at` 已設者 TTL 24 小時、未設者以 `dispatched_at` 起算 1 小時）會把記錄清光，但清光之前的窗口內，共用 git index 的並行守衛把已完成票的宣告當現行範圍，落在該範圍內的提交被誤擋且訊息指向早已結束的票（實測一次提交被迫拆成三次）
  - `complete()` 成功路徑呼叫 `_clear_dispatch_for_completed_ticket(ticket_id)`，fail-open（模組不可用或例外皆寫 stderr，不阻擋 complete）
  - `dispatch-check --prune` 新增獨立的票終態判準（`_is_ticket_terminal`），與既有「`[STALE]` 且 session 確認不存在」判準為 OR、互不依賴，且不受 registry 可用性影響
  - 驗收採反事實形式而非「全量記錄清空」：後者在不修任何東西的情況下等滿 TTL 也會成立，分不出修法生效與時間到了。落地的兩則測試各自構造距 TTL 邊界甚遠的記錄（`turn_ended_at` 設為呼叫當下；空 `ticket_id` + `dispatched_at` 65 分鐘前），斷言事件觸發後立即消失，全程不呼叫 `cleanup_expired`
  - 新增 `tests/test_complete_dispatch_cleanup.py`；`test_track_dispatch_check.py` 增 `TestIsTicketTerminal`／`TestPruneTerminalTicket`
  - 配套的 `clear_dispatch_by_ticket_id` 在框架 lib（非本 skill），空字串一律無操作以保護無票派發記錄那一類

- v2.32.1 (2026-09-08): `fields.py`／`test_fields_set_where.py`／`test_identity_guard.py` 隨框架 canonical 更新（由另一 consumer 撰寫並經 canonical 傳入）；本專案取回後補號，前一版兩側同號而內容不同

- v2.32.0 (2026-09-08): PM 先 claim 再派發時的身份死結補上自動出口。**本批由另一個 consumer 專案撰寫並經框架 canonical 傳入**，本專案取回後補號——兩側先前同標 2.31.1 而內容不同，依版號無從察覺
  - `complete`／`finish` 在身份對照之前，若 `who.current` 仍是 PM 且 `--as` 申報為具名非 PM 執行者，自動把 `who.current` 讓給該執行者再走既有比對（`reassign_who_from_pm_if_takeover`）。原本兩條路都不通：帶 `--as` 被判身份不符，不帶 `--as` 被要求必須提供，而 `who` 是權責歸屬欄位不該由執行者自行 `set-who` 繞過
  - 派發時另有一道事前防線（`dispatch-identity-bind-hook`），把 `who.current` 由 PM 改綁為實際派發的 subagent；本批的 complete 前置讓出是 worktree 隔離派發等前者未觸發時的保底
  - deny 訊息改為直接印出 `who.current` 當前值而非占位符——該值因票而異，派發者無法預知，沿用經驗寫死 `--as rosemary-project-manager` 反而會撞上身份不符
  - 新增 `tests/test_pm_takeover_reassignment.py`

- v2.31.1 (2026-09-08): `track-command.md` 兩處跨檔指涉隨 worktree skill 的內容外移同步更新——原指 `worktree/SKILL.md` 的節與行號，改指其 `references/agent-isolation-worktree.md` 的具名章節。內容變更本身發生於 2.31.0 推送之後而版號未動，兩側同號異容，本版補號使分歧可由版號察覺

- v2.31.0 (2026-09-08): 異源交換掃描的修法群——由另一個並行 session 拿同一份判準重掃本 skill，回報漏抓 8 則、誤判 6 則、已報未修 10 則，本版落地其可執行部分
  - **CLI**：`dispatch --dry-run` 輸出首行加 `[DRY-RUN 未落票]` 浮水印（正式骨架逐字不變），使貼進 prompt 的骨架可辨識是否曾落票；`dispatch` 不論有無 `--note` 一律把 `dispatch-readiness`／`dispatch-validate` 的 exit code 寫入派發日誌，取代原本無痕跡的分支；`dispatch-check` 新增 `--prune`，僅清理「`[STALE]` 且 `session_id` 確認不在 registry 內」的條目，`session_id` 為空或 registry 不可用一律保守保留，結果雙通道寫 stderr 與 hook 日誌。三者的共同形態是「認真做過與完全沒做，產物無差別」
  - **文件與實作對齊**：`architecture.md`〈術語〉鑑識三查改為第 3 查（缺 Exit Status）為 soft warning 不計入拒絕（對齊 `lease.py` 的 `GhostReport.clean`）；`complete` 對 pending／blocked 的 exit code 三檔統一為 2（對齊 `lifecycle.py`）；子任務未全完成為阻擋（exit 1、`--force` 可旁路），非原文的「交接流程」
  - **接手身份規則**：原文「接手時不改寫 `who.current`」與 `complete` 強制 `--as` 合成後，把非原持有者逼向冒用他人身份這條唯一省力路徑。改為明訂兩條路——PM 接手走既有豁免；代理人接手先 `set-who --current <self>` 再 `--as <self>`，並註明 `set-who` 不寫 `who.history`，接手事實須自行留痕
  - **同檔邊界**：〈track commit 子命令〉新增一節說明隔離索引只隔離共用 index、不隔離同一檔案的工作區內容——兩票宣告同一檔案時仍整檔取用，會吸入他票未提交的編輯（本批實測命中一次）；含偵測法與處置，並與框架的檔案內夾帶邊界互指
  - **指涉閉合**：`resume-command.md` 兩處不存在的 `ticket track handoff` 改頂層 `ticket handoff`；`--as` 支援清單訂正為六命令；`depth` 兩套基數（frontmatter `chain.depth` 根為 0、`track depth` 根為 1）各補互指與誤用後果；`create` 的 `--when` 必填補進文件；`migrate` 訊號表主詞、`handoff` 歷史值具名、`create`／`workflow-create` 的數量縮略等九處修正

- v2.30.1 (2026-09-08): `batch-create` 的版本自動偵測改與 `create` 同源——原先只讀 `--version` 未給即報「無法偵測版本」，現改呼叫 `lib/version.py` 的 `resolve_version()`，同一專案結構下兩命令行為一致；明確指定 `--version` 時仍以指定值為準
- v2.30.0 (2026-09-08): 拆分後續兩批修法（冷讀審查與 CLI 缺陷群）；SKILL.md 全檔 4,992 tokens、167 行，路由表雙向零命中
  - **CLI**：`set-blocked-by`／`set-related-to` 多值位置參數 help 明示引號包裹並附 epilog 範例；`track dashboard` 的 `[Handoff Target]` 改走 `resolve_target` 與 `resume --list` 一致，`is_handoff_stale` 補 closed 判定（`--gc`／`--from-worklog`／`resume --list` 共用），`create` 新增 `--dry-run`；`track list` 對 in_progress 列渲染與 dashboard 同源的 lease 標記（`lease.format_lease_tag`），`complete`／`finish` 的 `--as` help 改為強制 deny 語意；`AuditReport` 新增 `artifact_who`／`artifact_updated` 並於 `track audit` 輸出「執行者｜最後更新」行；dashboard auto-GC 歸檔寫持久日誌（`hook-logs/handoff-gc/`），Stop hook 的 stale handoff 由刪除改為歸檔並處理同名碰撞
  - **文件**：入口檔補五詞術語路由、路由表 field-semantics 用途欄與 root 分離節條件語意修正、裸 `complete` 範例補 `--as`；`architecture.md`〈術語〉鑑識三查第 3 查改為 soft warning（對齊 `lease.py`）並補三詞；三檔 `complete` 對 pending／blocked 的 exit code 統一為 2（對齊 `lifecycle.py`）；`track-command.md` 新增〈子命令總覽（全量對照 --help）〉涵蓋 89 個子命令，1-E 斷言支撐 F4–F17 補來源，`--as` 支援清單訂正為六命令；`resume-command.md` 兩處 `ticket track handoff` 改頂層 `ticket handoff`；`migrate`／`handoff`／`create`／`workflow-create` 指涉閉合與計數縮略修正；`create-command.md` 量測值補方法與環境
- **拆分總結**（依 skill-design-guide 重整，issue tarrragon/claude#94；來源：拆分系列，跨 v2.22.0–v2.29.0；before 取自重構前快照 `8f634fa43`，after 為本輪收尾實測）：入口檔 `SKILL.md` 全檔（含 frontmatter）14,347 → 4,971 tokens、body 14,133 → 4,875 tokens（框架分段估算公式：非 ASCII 1.3 字元/token、ASCII 4 字元/token；Progressive Disclosure 第 2 層門檻對象為全檔，< 5,000）、593 → 167 行、frontmatter `description` 596 → 224 字元、`##` 節數 12 → 5、`references/` 檔數 15 → 14；子命令路由表〈涵蓋章節〉欄與各 `references/*.md` 的 `##` 標題逐字雙向比對零命中（fenced block 排除）。逐版異動見下列各條目。
- v2.29.0 (2026-09-08): 同步 Round 3 CLI 缺陷修復群六項行為變更至文件（skill-cli-sync-check）
  - **track commit 目錄展開排除他票宣告檔案**（3-B B1）：〈track commit 子命令〉「files 子集規則」補「目錄展開的並行過濾」段，說明展開時讀取 `.claude/dispatch-active.json` 排除其他活躍派發宣告路徑的變更檔（並行防護加強層，非安全邊界本身；registry 讀取失敗 fail-open）
  - **track commit 空 tree 短路提示 --worktree**（3-H 案 3）：同節「Exit code」表的 exit 0 說明句更新為與實際 stdout 字面對齊，含「若變更實際發生在 linked worktree 但未帶 --worktree……」提示句
  - **track set-exit-status 加 --as／who.current 身份檢查**（3-F F3）：〈track set-exit-status 子命令〉Flag 說明表補 `--as` 列，並新增「`--as` 身份檢查與 `--force` 的邊界」段，說明未帶 `--as` 維持 warn-only、`--force` 不可旁路身份不符的 deny
  - **track reclaim --confirm 落地鑑識報告**（3-F 共用原則項目 5）：〈track reclaim 子命令〉「Exit code」後新增〈`--confirm` 落地：鑑識報告寫入 Solution〉子節，說明三查全過且 `--confirm` 落地後 append-log 進票面 Solution，落票失敗不影響 reclaim 本身狀態轉換
  - **track dispatch-check 新鮮度維度**（3-H 個案 1／2）：〈track dispatch-check 子命令〉「判定規則」表補新鮮度標註欄位，新增「新鮮度標註」段（沿用 `DEFAULT_STALE_THRESHOLD_MIN` 60 分鐘慣例，`(Nmin)`／`[STALE Nmin]` 兩態，逾時彙總行），「WARN 後下一步」段同步改寫（原「本命令不判斷條目是否逾時」已被新行為取代）
  - 逐項以 `ticket track <子命令> --help` 實跑核對旗標與字面；SKILL.md 路由表對應列摘要層級未含受影響細節，未發現需同步的不一致，本次不變更
- v2.28.0 (2026-09-08): 零住址前提承接章節（3-G G1／G4／G5、3-D P4）
  - **G1 where.files 宣告語意**：`field-semantics.md`〈適用範圍〉新增〈where.files 宣告語意〉子節作唯一住址（`::read`／`::write` 後綴、type 預設意圖、目錄型宣告展開／WARNING／dispatch 硬擋，來源 `ticket_system/lib/file_conflict.py`）；`track-command.md` 六處（`track commit`／`track dispatch`／`track runqueue --groups`／`track conflicts` 判定規則 4／`track onboard` 髒檔歸屬／`track dispatch-readiness` 閾值 2 檢查 5-6）與 `create-command.md`〈多值參數格式〉各追加一句指回新住址，各自角度不變
  - **G4 registry 契約住址**：`track-command.md`〈track sessions 子命令〉〈Registry 位置與 Schema〉補「契約住址」條目，明指 `.claude/lib/pm_registry.py` 檔頭 docstring 自稱「Registry Schema 契約 v2（單一來源）」為 schema 唯一權威
  - **G5 Exit Status→handoff JSON 橋**：`resume-command.md`〈handoff JSON 格式〉新增〈`exit_status` 欄位〉子節，說明 `ticket track handoff` 建立 JSON 當下讀來源 ticket body `## Exit Status` 章節（`handoff.py:_extract_exit_status_for_handoff`）並抽取寫入，列出寫入端／橋接端／兩個讀取端（`runqueue --context=resume` 讀 JSON；`reclaim` 第 3 查直接讀票面，不經橋接）四角色分工表
  - **P4 並行協調入口**：`SKILL.md`〈子命令路由表〉「（跨子命令）」列補一句指名 `.claude/pm-rules/parallel-dispatch.md`〈並行安全檢查〉與 `.claude/references/cross-session-coordination-details.md`
  - 反證方法：四項各先 `rg` 全站（pm-rules／references／methodologies／rules／hooks docstring）確認無既有住址後再建章／改路由

- v2.27.0 (2026-09-08): multi-round-review Round 3 修法（群 D-3：resume/generate 槽位名、三檔 footer 清理、acceptance-gate 表改實作分支、handoff 狀態表統一載體、workflow-query/execute 亦由此進入、4V/建立範本欄名對齊；併吞範圍重疊的驗收表覆核票，已標記 superseded 並 close）
  - **槽位名統一**（R-8）：`resume-command.md`／`generate-command.md`〈參數說明〉→〈Flag 說明〉，與其餘檔案一致；`SKILL.md` 路由表 `resume`／`generate` 兩列涵蓋章節欄同步
  - **Footer 清理**（3-A R5）：`field-semantics.md`／`handoff-command.md`／`ticket-lifecycle-details.md` 三檔尾 Last Updated／Version footer 整段刪除（歷史已在本檔 v2.22-2.25 條目載明）；`field-semantics.md` 初版 Source（ANA 多視角審查衍生的 SSOT 建立票，見該檔〈溯源〉段）移入該檔檔頭〈溯源〉段保留
  - **acceptance-gate-hook 技術細節改為實作分支**（3-H 必修 2）：`ticket-lifecycle-details.md`〈acceptance-gate-hook 技術細節〉檢查邏輯表改依 `check_acceptance_status()` 實際 5 個阻止情境（children 未完成、防護類 hook 票缺必含項、ANA spawn 規劃不一致、`multi_view_status` 值非法、實驗器材殘留）與 2 個警告情境（驗收記錄缺失、ANA 缺後續 ticket）改寫；舊「根任務／子任務分列」「所有子任務是否驗收」判準與程式碼無對應函式，已移除；阻止／警告場景固定文字範例（與實際訊息不符）改為指向對應 checker 模組；補「驗收方式判準」段說明僅 priority P0 且非 DOC/ANA 才提醒派 acceptance-auditor、subagent 呼叫一律略過提醒改由 PM 於 complete 後補派；〈驗證結果對應表〉更正為 `lifecycle.py complete()` CLI 層級（非 hook 層）之驗證結果，`pending`／`blocked` 狀態 Exit Code 由誤植的 1 修正為 2（`precondition.require_in_progress()` 實際回傳值）；〈驗收提示訊息模板〉三段固定文字模板（暗示驗收為前置關卡）改為條件分支表（對齊 `AskUserQuestionReminders.COMPLETE_REMINDER`／`COMPLETE_NEXT_STEP_REMINDER` 實際觸發條件）
  - **handoff 狀態→旗標兩表統一載體**（3-G D）：`handoff-command.md`〈按 Ticket 狀態選擇命令〉6 列表為載體，補回原缺的「`in_progress` 使用 `--to-sibling`／`--to-parent` CLI 拒絕」禁止行為列；`workflow-handoff.md`〈狀態-命令映射規則〉節內容改為一行指回 `handoff-command.md`，決策樹本身不動
  - **workflow-query／workflow-execute「亦由此進入：無」改寫**（3-A）：grep 反證顯示 `workflow-create.md` 首段引言句實際把讀者送到兩檔（任務已存在時改讀），兩檔檔頭改列此指標
  - **4V 節與建立範本欄名對齊**（3-G 小型）：〈驗收條件 4V 格式要求〉「標準格式」改為 frontmatter `acceptance` 清單示例（`set-acceptance --add`／`check-acceptance`，全 skill CLI 實際操作對象），原 body 表格式改標「報告格式（僅供人工呈現，CLI 不讀取）」；〈Ticket 建立格式範本〉frontmatter `assignee: pending` 改為 `who: {current: pending, history: {}}`，對齊 `track-command.md`〈CLI 可修改欄位〉與實際 ticket frontmatter 結構
- v2.26.0 (2026-09-08): multi-round-review Round 3 修法（群 D-1：SKILL.md 空殼節、reclaim 拒絕處置句、SessionStart hook 入口對齊、architecture.md 類比與術語指標）
  - **空殼節降級**（PM 通讀 R-1）：`## 系統模型（設計自我描述）`、`## Ticket Body Schema（type-aware）` 兩個僅剩一行路由的空殼節整節刪除，內容已分別由〈子命令路由表〉「（跨子命令）」列與表後既有一句涵蓋，不重複維護；入口檔 `##` 節數由 7 降為 5
  - **執行方式節首**（R-2）：去除與標題同名的粗體標籤「**執行方式**：」
  - **孤立來源句改寫**（R-3；3-D P1）：`> 來源：v2.7.0` 改為說明句，明寫 `track onboard`／`track runqueue` 為輔助／除錯入口、裸 `/ticket` 一律先走本節 dashboard-first 流程，版本沿革改指本檔 v2.7.0 條目
  - **他專案殘留措辭**（R-4）：`batch-create`〈使用情境〉的「W28 場景」改為通用措辭
  - **reclaim 拒絕處置句**（R-5；3-F F3；用戶裁決 D2）：刪除「補 `set-exit-status`」SOP（該動作等同接手者為他人票製造第 3 查通過條件，與實作第 3 查為 soft warning 不符），改為「拒絕：即停手回報 PM」
  - **身份句可執行化**（R-6）：「身份仍為 who.current」改為「接手時不改寫 `who.current`，依票面既有身份繼續操作」
  - **SessionStart hook 入口對齊**（3-B B3）：`:79` 除錯查詢句改寫為「兩支 SessionStart hook 會在用戶輸入前先印出此類提示作為歷史入口，PM 實際接手流程仍以 dashboard-first 為主」，不再宣稱「不再呼叫」（與 hook 實際輸出相符）
  - **track 子族選列判準**（3-B (1)）：路由表引言補一句宣告子族獨立成列的判準（具獨立 exit code 語意或需額外理解流程分支者才獨立成列，其餘於 track-command.md 以 `##` 子節呈現）
  - **選樹閘門**（3-G G3）：路由表後補一行「依處境選樹」對照（新任務／已認領／查現況／交接恢復／改 ID 各自對應的 workflow-*.md）
  - **路由表用途欄補齊**（重組後遺症可改）：create-command／workflow-query／track-command／handoff-command／migrate-command 5 列的第二列用途欄補回差異化「何時讀」句
  - **術語節指標前移**（3-A R4）：檔頭引言句補系統模型與術語指標，確保 `票面`／`接手`／`鑑識三查`／`落票`／`隔離索引` 等詞在 SKILL.md 內首見前已有 `references/architecture.md`〈術語〉指標（原指標隨系統模型節刪除而移除，改置於檔頭引言）
  - `references/architecture.md`〈系統模型〉補「類比邊界」說明（3-B (4)）：CI runner 類比僅在「身份晚綁定」「type/instance 一對多」成立，「共享工作區」為本系統相對 CI runner 隔離慣例的反向自身選擇，不在類比射程內；同節「named agent 生命週期三態」下「idle 態」段原「工作區仍隔離」與此矛盾，同步修正為「工作區仍為預設 2 的共享語意」
  - `references/architecture.md` `### named agent 生命週期三態` 標題後綴 `（v2.9.0 擴展）` 移除，溯源改節首「> 來源：」句（3-A R5 種子後綴殘留第 3 處）；檔頭「亦由此進入」對 SKILL.md 系統模型節末的指涉同步改為「SKILL.md 檔頭引言」（原節已刪除）
- v2.25.0 (2026-09-07): multi-round-review Round 2 修法（群 C2b：`track-command.md` 九個子命令節設計敘事後置、共用旗標節、槽位名統一、五檔 H2/H3 段標溯源後綴刪除、`messages.py` 落地 `architecture.md`）
  - **段標溯源後綴刪除**（17 處，決策：後綴對讀者零價值，溯源移各節首行「> 來源：……」）：`track-command.md` 11 個子命令 H2；`resume-command.md`〈恢復機制〉；`handoff-command.md`〈指向語意：source vs target〉+ `--from-worklog` 子命令 + `--next` 子旗標；`migrate-command.md`〈Collision Detection〉；`SKILL.md`〈無子命令時的預設行為（dashboard-first）〉。三面同步（各檔本檔章節行、`SKILL.md` 路由表涵蓋章節欄、`SKILL.md` 正文逐字引用）已以 fenced 外雙向 awk 比對驗證零命中
  - **九子命令節設計敘事後置**（`track-command.md`，2-D finding F8-F17）：`runqueue`（第二層加權改寫為 PM 手動判斷規則、`--groups` 演算法段後置為〈判定機制〉子節、實作沿革行移本檔）；`UPDATE 操作補充`（complete 副作用自辯句刪、title/what 量測移本檔、claim 半成功歷史背景移本檔）；`board`（`--group-by topic` 選型論證改選用對映表）；`dashboard`（tool call 量測移本檔，節首壓一句）；`reclaim`（判準句提前粗體、差異溯源句壓縮）；`activity`（父子票邊界演算法敘事壓成判準句，機制指向 `track_activity.py` 註解）；`conflicts`（lead 動作先行、Python 測試路徑推導演算法壓成規則句）；`onboard`（lead 動作先行、髒檔歸屬設計改輸出判讀對映表）；`hook-liveness`（〈動機〉子節名改〈0 筆結果的判讀〉）
  - **共用旗標語意（track 系列命令通用）**：新增章節統一定義 `--all`（無作用旗標）與 version-agnostic 註冊機制，六個掃描全部 active 版本的命令原逐段重複說明改為指標；「復用 X，不重 Y」7 處僅首例保留完整句，其餘只留「復用 X」
  - **槽位名統一**：`track-command.md`〈track board〉`選項說明`→`Flag 說明`、兩處`設計邊界`→`設計約束`（與本檔其餘 9 處一致）；`migrate-command.md`〈選項說明〉→〈Flag 說明〉；`handoff-command.md`〈基本用法〉（僅一句）併入〈用法〉首句。`resume-command.md`／`generate-command.md` 的〈參數說明〉槽位維持原名——後者不在本批修改範圍，單改前者會製造新的不一致，留待涵蓋該檔的後續修法一併處理
  - **`messages.py` 落地**：`track-command.md`〈統一錯誤訊息格式〉〈CLI 錯誤分類〉112 行全文併入 `architecture.md`〈共用模組設計〉### messages.py，新增「統一錯誤訊息格式」「CLI 錯誤分類」兩子節（CLI 錯誤分類新增「訊息形態→處置對映」句，設計理由三條 bullet 標為「依據，非動作」）；`track-command.md` 原位改一句路由
  - **Footer 清理**：`workflow-handoff.md` 檔尾 Last Updated／Version／Source 三行整段刪除（`SKILL.md` 已宣告版本紀錄在本檔，內容與下方保留摘要重複）；`handoff-command.md` 檔尾歷史版本壓縮為單行 Version 摘要，歷史保留於下方
  - `handoff-command.md` 原檔尾歷史版本（供查閱）：

    > **Version**: 1.4.0 — multi-round-review Round 2 修法：〈Session 結束時的使用方式〉步驟 0 命令改 `--gc --dry-run`（`--status` 不列 pending handoff 檔，命令與宣稱目的不符）並補「殘留」判準；〈任務鏈結束時的替代流程〉重述〈設計意圖〉首句的粗體段改一句指標；〈同目錄〉移除跨檔重複公式，只留角色標籤
    > **Version**: 1.3.0 — 檔頭「亦由此進入」改指實際節內段落（〈交接流程決策樹〉節內「讀取端」段）；〈任務鏈結束時的替代流程〉粗體段標問句改直述；〈五種情境〉表補 `--next`（絕對指向）歸屬說明
    > **Version**: 1.2.0 — 設計意圖段補「設計原則」引用指向 `handoff-design-principle-methodology.md`
    > **Version**: 1.1.0 — 同步落地：新增「指向語意：source vs target」章節（含 target_ticket_id 欄位 + resolve_target 優先序）、`--next` 子旗標說明、`--next` vs `--auto` 對比表

  - `workflow-handoff.md` 原檔尾（供查閱）：

    > **Last Updated**: 2026-05-08
    > **Version**: 1.1.0 — 同步落地：交接決策樹新增「絕對指向（target_ticket_id）」分支，加入 `--next` 模式對比表與覆蓋指令

  - `track dashboard`〈設計目的〉原量測（供查閱）：

    > ANA 量測：原 `/ticket` 裸命令流程從入口到顯示待辦需 **7 個 tool call**（含 1 次 `--format` 試錯與 5 次可消除的重複呼叫）。Dashboard 將此降至 **3 個 tool call**（dashboard + claim by number + 後續動作），符合 `/ticket` 與 resume 系統「加速 PM 接手」的原始設計目的。

  - `track runqueue`〈實作現況〉原「典範」行（供查閱）：

    > 基礎 runqueue 實作；三視角審查（Evidence/Alternatives/linux）收斂結論；軸 C 補強 spawned 加權規則。

  - `track UPDATE 操作補充`〈title 與 what 是兩個獨立欄位〉原量測（供查閱）：

    > 2026-08-18 量測 741 張票，124 張（17%）兩者刻意不同。

  - `track UPDATE 操作補充`〈claim 推薦用法〉原「半成功歷史背景」（供查閱）：

    > 早期 `claim --yes` 在 subagent 無 TTY 環境曾因互動受限出現 metadata 部分寫入、需 `--skip-verify` 二次嘗試確認的半成功狀態。此 root cause 已由「claim 預設不驗證」+「移除 `--skip-verify`」兩階段修正消除；現行裸 `claim` 路徑無此問題。
- v2.24.0 (2026-09-07): multi-round-review Round 2 修法（群 C3：`create-command.md`／`field-semantics.md`／`handoff-command.md`／`resume-command.md`）。
  - `create-command.md`〈基本用法〉五則範例原皆缺必填的 `--acceptance`，四則另缺 `--where-files`——`ticket_builder.py` 的 `validate_create_checklist` 要求至少一項兩者皆備，缺任一項於持久化前 `exit 1`；五則範例已全部補齊。〈重複偵測（兩層防護）〉的 Tier 2 設計用途與 birth time 判定兩段教材，原置於 `--allow-duplicate` 旁路命令之前，改為被擋時判準句（先問「是同 turn 重複 spawn 嗎」）置於旁路子節首，教材壓成依據句。〈必填條件〉「必須提供」兩條列表項原分列，實為 AND 關係（讀者易誤讀成各自獨立充分條件），改為單句「建立根任務且 type 不是 DOC 時」；「可省略」（OR 關係）維持清單並註明任一成立即可省略
  - `field-semantics.md`〈阻擋語意對照表〉:145 `spawned_tickets`（ANA 類型 source）表格格原寫「過渡狀態，IMP 收斂後將移除」，與同檔 :150 現況分層說明（hook 層舊機制已退場為 warn-only，但 `lifecycle.py`／`acceptance_auditor.py` 兩獨立機制仍實際阻擋）矛盾——前次修法只改了說明段、表格格殘留舊字。表格格改為「是（`lifecycle.py` 確認關卡＋`acceptance_auditor.py` 稽核，已定案）」。blockedBy 節內 Action 三條原置於量測論證段之後，資訊優先序倒置，改為 Action 在前、量測壓成一句「依據：既有量測（2285 票語料，精準度上限 25%），見本檔」。relatedTo 節兩則「裁決（2026-08 定案）」決策紀錄原為完整論證段，壓成一句保留裁決本身，論證移入本則
    - blockedBy 量測完整論證（原文保留供查閱）：2285 票語料、913 筆「When 含 ID 且 blockedBy 空」母體、61 筆系統抽樣；43% 的提及屬出處／並行標記／反向依賴而非依賴；依賴語意組中 32/35 於建立當日前置已完成（follow-up 慣例，warn 無效益）；即使限定「提及票尚未 terminal 才警」，精準度仍僅 25%（3 真漏標對 9 誤警——母票 umbrella in_progress、並行標記、反向依賴為結構性誤警源，散文層無法可靠排除）。真實漏標率約 5%，已有接手端補償 SOP
    - relatedTo 裁決一（儲存方向）完整論證：維持儲存單向 + 消費端 1-hop symmetric union，避免下游工具漏失多數未回填關聯（實測 1246 票語料，僅 13.3% 對稱率，改無向儲存需回填既有邊成本），同時不承擔改為無向儲存所需的既有邊回填成本；反向索引工具實作為獨立追蹤項目
    - relatedTo 裁決二（context bundle 消費）完整論證：relatedTo 是 context bundle 的合法消費來源，非規範外行為。本裁決取代先前「relatedTo 不作為任何流程訊號」中隱含的「不被任何工具消費」推論——流程訊號（排程、阻擋、血緣）與 context 供給是兩件事，前者維持無，後者已由既有實作（`context_bundle_extractor.py` 的 `SourceKind` 含 `related_to`）承擔
  - `handoff-command.md`〈Session 結束時的使用方式〉步驟 0 原命令 `ticket handoff --status`，但 `--status` 顯示的是任務鏈與建議下一步，不列 pending handoff 檔，命令與宣稱目的（確認無殘留 pending handoff）不符；改為 `ticket handoff --gc --dry-run`（實測輸出「無 stale handoff，pending 目錄已清潔」正是此目的），並補「殘留」判準：僅指已完成票的 stale JSON，不含待接手者的合法 pending。〈任務鏈結束時的替代流程〉原有一段粗體「理由」重述〈設計意圖〉首句，改為一句指標「理由見〈設計意圖〉」
  - 四檔〈同目錄〉欄原用跨檔重複公式「與本檔互補：決策樹在那份、細節在本檔」，改為僅留檔名＋簡短角色標籤；`resume-command.md`〈溯源〉原長句「本機 git log 對本檔僅見這一筆……」（14 檔中 7 檔逐字重複的模具句，本檔無實質拆分點內容）改短記號「匯入時已存在（`f375ae675`），無拆分點」；`resume-command.md`〈恢復流程〉與〈用法〉內三處逐字相同的 dashboard-first 路由句，保留〈三個入口的分工〉（原〈設計原則〉，改名以符實際內容為三入口→行為對映而非教材框架）節內一處完整路由，另兩處改短指「走 dashboard-first」
- v2.23.0 (2026-09-07): `resume-command.md` 的〈歷史變更〉章節（v1.0→v2.0 顯式觸發變更敘事）遷入本檔，該檔內同段刪除；同批修正 `resume-command.md` 三處誤稱裸 `/ticket` 為「自動偵測 pending handoff」，改指 `SKILL.md`〈無子命令時的預設行為（dashboard-first）〉；`track-command.md` 修正片假名中點 `IO・YAML`（2 處）為 `IO／YAML`、〈runqueue 排序規則〉第二層 `spawned_from_completed_ana` 加權標明僅為規則面設計、CLI 尚未實作（`track_runqueue.py` 零命中）、Priority tier 表補上缺漏的 `P0` 層級、`dashboard` 子命令節補齊 `[LIVE]`／`[RECLAIMABLE]` 標記語意與輸出範例、統一「三章節」與實際「四區塊（含 Handoff Target）」的描述落差、`reclaim`〈設計取捨〉與 `onboard` 首段的否定起手定義句改寫為正面先立、口語「真的」3 處刪除（含 `field-semantics.md` 1 處）、`list` 子命令排序規則的括號並列形態統一；`field-semantics.md` 檔頭「亦由此進入」兩條指涉修正為實際節名（`create-command.md`〈--source-ticket 參數（衍生關係）〉、`track-command.md`〈UPDATE 操作補充：commit 副作用與欄位語意〉### 六欄位語意 SSOT）、〈相關文件〉的 `SKILL.md` 死指涉改指 `track-command.md`〈READ 操作〉〈track deps / depth 子命令〉；`field-semantics.md` 與 `create-command.md` 對稱兩處「阻擋為過渡狀態、後續 hook 收斂後將回到不阻擋」改寫為現況分層說明——hook 層舊版 spawned 檢查已退場為 warn-only，但 `lifecycle.py` 的完成前確認關卡與 `acceptance_auditor.py` 的 spawned 全完成稽核 FAIL 判定仍實際阻擋，此為已定案現行設計，非等待收斂的過渡態
  - `resume-command.md` 原〈歷史變更〉內容（供查閱）：v1.0 使用 `handoff-prompt-reminder-hook.py`（UserPromptSubmit）自動注入 Ticket 完整內容；v2.0 改為顯式觸發，理由是 Hook 自動注入會劫持用戶意圖（任何第一條訊息都被覆蓋），因此停用
- v2.22.0 (2026-09-07): `ticket-lifecycle-details.md` 的〈變更日誌〉章節（一次性歷史敘事，v2.0.0-v4.0.0）遷入本檔，該檔內僅留指標句；同批修正該檔 P0 節否定起手定義句、檔頭重複舊引言、驗收提示訊息模板的死名節引用、驗收條件來源範例改節名形式、建立範本 `type` 欄位對齊正典 4 型（IMP/ADJ/ANA/DOC，原列 RES/INV 兩型已移出正典）、與 `field-semantics.md` 同目錄互引不對稱；`handoff-command.md` 檔頭「亦由此進入」指涉段落改實際節內段落、任務鏈結束替代流程的粗體段標問句改直述、〈五種情境〉表補充 `--next`（絕對指向）不列入該表的歸屬說明
  - `ticket-lifecycle-details.md` 原 v2.0.0-v4.0.0 版本歷史（供查閱）：v4.0.0 瘦身重構移出至 details 參考文件（從 ticket-lifecycle.md 移出格式規範、訊息模板、Hook 技術細節，精簡版保留核心決策規則）；v3.1.0 統一驗收派發規則移除 PM 直接驗收；v3.0.0 將驗收流程從 complete 之後改為 complete 之前；v2.9.0 新增執行日誌驗證機制；v2.8.0 取消驗收豁免機制改為契約式驗收；v2.7.0 強化驗收代理人派發要求；v2.6.0 新增任務層級判斷規則；v2.5.0 新增階段-標準流程對照表和任務鏈後續步驟建議；v2.4.0 新增建議追蹤流程整合章節；v2.3.0 新增驗收條件格式要求章節；v2.2.0 新增任務鏈 ID 格式章節；v2.1.0 新增 Ticket 有效性驗證章節；v2.0.0 重構為 TDD 含 SA 前置審查流程版本
- v2.21.0 (2026-09-07): 補記 2.20.0 之後累積但未 bump 版號的變更。版號未動使發佈庫與本庫的內容分歧無法由版號察覺——版號相同時它主動宣稱兩邊一致，分歧因此不會被例行同步檢查發現，故補此一版號涵蓋下列各項
  - `track commit` 新增 `--worktree <path>`：把 read-tree / add / diff 等 git 操作綁定到檔案實際變更所在的 linked worktree。未指定時行為不變（沿用 `resolve_project_cwd()`）；指定但非合法 git 目錄時拒絕提交
  - `paths.py` 新增 `get_ticket_state_root()`：linked worktree 內執行的 ticket 狀態操作（`claim` / `append-log` / `check-acceptance` / `set-*` 等 md 讀寫與其 auto-commit）反向回推主倉庫根目錄，統一寫入主倉庫。`track commit`（程式碼提交）維持 worktree 感知不變，兩者是不同的 root 解析路徑。SKILL.md 新增「Ticket 狀態與程式碼提交的 root 分離」章節說明此差異，避免被誤判為 cwd 解析缺陷
  - `track dispatch-readiness` 由三項認知負擔閾值擴為六項檢查：新增檢查 4（acceptance 與寫入集一致性）、檢查 5（`where.files` 路徑存在性）為 warn-only 啟發式，檢查 6（acceptance 提及路徑須被 `where.files` 涵蓋）為強制 fail。exit 2 的處置依 fail 來源分流（閾值 1-3 超標為拆票，檢查 6 為補 `where.files` 或改寫 acceptance），不依 CLI 統一提示行字面行事
  - `track conflicts` 新增 `--for <id>` 與 `--among <id1,id2,...>` 針對性查詢（`file_conflict.compute_targeted_conflicts`），並行派發前不必人工 grep 全量輸出。同時提供時 `--among` 優先
  - `fields set-where` 的範圍宣告變更改為獨立 auto-commit（與 `set-acceptance` / `append-log` 同保護等級）；`where.files` 路徑不存在時只警告不阻擋（新檔案的 where 宣告合法）
  - `parser.py` 新增 frontmatter 磁碟快取：以 `(mtime, size)` 為失效鍵，`save_ticket` 寫入時同步失效。僅生產路徑啟用，`TICKET_SYSTEM_TEST_ISOLATION` 存在時完全略過，避免 tmp_path 快速覆寫下 mtime 精度不足的假命中
  - `track dispatch` 的骨架組裝抽出至 `lib/dispatch_skeleton.py`；ANA ticket metadata 品質警告（who 代理人分工 / acceptance 長度分號 / tdd_phase 合理性）由 hook 遷入 CLI 的 `lib/ana_ticket_metadata_validator.py` 與 `lib/command_lifecycle_messages.py`
- v2.20.0 (2026-08-24): 新增子命令 `set-parent`：修正 `parent_id`（改寫或清除），並同步維護上游票 `children` 的雙向一致性；補上 `add-child` 一直缺少的反向修正路徑（誤用 `--parent` 建錯關係後的合法修正途徑）
- v2.19.0 (2026-08-24): `runqueue` callout 補一則語意提醒：輸出的 `blockedBy=[...]` 為未解除阻擋清單，與 ticket frontmatter 同名欄位的原值可能不同（後者保留宣告時完整清單，不隨 blocker 解除而改寫）；血緣或狀態對帳應以 frontmatter 為準
- v2.18.0 (2026-08-24): `create` 新增 `--discovered-during` 旗標，區分規劃衍生與發現衍生的建票語意
  - 與 `--source-ticket` 互斥：發現衍生（執行中撞到跨主題問題）的上游主題與新票內容無關，S1 判準在此情境下短路不觸發主題繼承
  - frontmatter 新增 `discovered_during` 欄位記錄血緣，但不驅動任何主題指派；S2 檔案叢集判準不受影響，仍依新票自身 `--where` 運作
  - create 章節新增「`--discovered-during` vs `--source-ticket`」對比表，體例比照既有 S1/S2/S3 判準表
- v2.17.0 (2026-08-21): `complete` 章節補兩則說明：(1) ticket metadata 自動提交時機改為呼叫當下的隔離索引提交後，metadata 與對應程式碼變更恆分屬兩個 commit，追溯下游流程（含 sync 本框架的其他 consumer 專案）須知情此語意；(2) 確認 `--no-stage` 已足夠覆蓋「想連同程式碼一起提交」的情境，並記錄選用該旗標放棄的保護與對應風險
- v2.16.0 (2026-08-21): 新增「覆核測試指令（skill 自身測試套件）」章節：明訂裸 `pytest`（不帶路徑參數）為唯一標準覆核指令，`pyproject.toml` 的 `testpaths` 已統一收斂 `tests/` 與 `ticket_system/tests/`；禁止以顯式路徑指令作為覆核依據（顯式路徑會覆蓋 testpaths，使另一目錄測試被靜默漏跑）
- v2.15.0 (2026-08-21): 彙整上次 canonical 同步後累積、未隨個別 commit 遞增版本號的多筆行為變更（分歧判定時發現，共 28 個 commit，僅列使用者可感知的介面差異）
  - 新增子命令 `set-closed-by`：修正已 closed 票的 `closed_by` 欄位
  - `append-log` 新增 `--replace` 旗標：整段覆寫指定章節內容，取代累積式 append
  - `create` 的 auto-commit 時點移至 Context Bundle 寫入之後（原本先 commit 後寫入 Context Bundle，導致該次寫入未隨 commit 一併留存）
  - `check-acceptance` 補上 auto-commit，對齊 `set-acceptance` 既有的保護等級
  - `create` 新增 when-blockedBy 一致性 WARNING：`--when` 語意與 `--blockedBy` 指定的前置票狀態衝突時提示
  - `create` 版本未註冊時，錯誤訊息新增 `--version` 繞過指令的 fallback hint
  - 修正 `set-blocked-by` / `set-related-to` 誤用逗號分隔時的提示文字：改回兩個子命令各自專屬的提示，不再共用易混淆的通用訊息
  - 修正 precondition 對已 completed 票的建議文案：原指向不存在的 `reopen` 命令，已修正為實際可用的操作
  - `audit_version` 新增 `detect_orphan_references` 雙向一致性檢查
  - `onboard` 新增「無主髒檔」小節
  - 修正 Context Bundle 讀取端 `blockedBy`/`relatedTo` 欄位雙態鍵名不相容導致的恆失效
- v2.14.0 (2026-08-20): `create` 新增 `--no-topic` 與過渡期 WARNING
  - 主題 callout 補 warn-only 語意：三判準未命中印 WARNING 但不改 rc，理由為避免代理人誤判建票失敗
  - 補 `--no-topic` 說明：明示不指派、與 `--topic` / `--new-topic` 互斥、衝突時於持久化前 exit 1

- v2.13.0 (2026-08-20): `create` 主題自動推導上線
  - create 章節新增「主題歸屬（自動推導）」callout：S1 上游繼承 / S2 檔案叢集 / S3 ANA 標記三判準與各自成本
  - 明示顯式 `--topic` / `--new-topic` 優先，推導僅在兩者皆未給時啟動（既有呼叫端行為不變）
  - 記錄 S2 的 3 段特異性門檻依據（淺層路徑會使單一主題成為所有新票的推導結果）

- v2.12.0 (2026-08-20): `board` 新增 `--group-by {wave,topic}` 分組軸
  - 新增「Board 分組軸 — `board --group-by`」callout：預設 `wave` 輸出逐字不變、`topic` 依主題分組
  - 主題節標題格式、排序雙鍵（最高優先級 → 票數降冪）、未歸屬節置底規則
  - 主題歸屬來源明示為 `lib/topic_assignments` 中央清單（非 frontmatter 欄位）
  - `references/track-command.md`「track board 子命令」同步補選項表與分組軸章節

- v2.11.0 (2026-08-18): dashboard-first 流程接手選項加入 lease 存活過濾（framework issue tarrragon/claude#78）
  - [In Progress] 條目帶 `[LIVE]` / `[RECLAIMABLE]` lease 狀態標記說明（CLI 同日落地，判準同 registry heartbeat）
  - `[LIVE]`（FRESH session 持有）票禁止列入 AUQ 接手選項，僅資訊性提及——防止跨 session 重複處理
  - `[RECLAIMABLE]` 票列入選項但路由至 `ticket track reclaim`（鑑識三查），非直接 resume

- v2.10.0 (2026-08-04): 系統模型章節新增第三條「type 與 instance 一對多」反直覺預設（列表由二條擴為三條，標題同步改「三個」）：明示 agent 類型與執行體非一對一、同類型可同時 spawn 多個獨立執行體；緊接帶出反向風險——並行上限來自共享 git index 寫入競爭、主線程序列化的驗收與建票工作、執行體 context 累積三項約束，而非類型數
- v2.9.0 (2026-07-08): 系統模型章節新增「named agent 生命週期三態」——擴展 agent=CI runner 類比從二態（running/stopped）為三態（新增 idle=warm runner），路由 PM 回收 SOP 到 parallel-dispatch.md
- v2.8.0 (2026-07-04): 新增「系統模型（設計自我描述）」章節——issue tracker + CI runner 為主類比、batch job queue 為輔，明示身份晚綁定與共享工作區兩個與 process 直覺相反的預設（設計回顧落地）；修正 stale 描述「priority 等欄位無 CLI 命令」（`set-priority` 已存在且完整接線，描述與 code 對齊）
- v2.7.0 (2026-05-27): `/ticket` 裸指令預設行為改為 dashboard-first 流程（源於 ANA 結論方向 a）
  - 步驟 1 從 `ticket track runqueue --context=resume --top 3` 改為 `ticket track dashboard --top 5`
  - AskUserQuestion 選項對齊 dashboard `[1] [2] [N]` 編號 + priority 標籤（用戶可直接說編號選擇）
  - in_progress 任務優先列出（label 加 `[ip]` 前綴），用戶選擇後走 `resume` 而非 `claim`
  - dashboard 無結果時 fallback 到原 `list --status pending in_progress` 路徑（向後相容）
  - `ticket resume --list` 與 `ticket track runqueue --context=resume` 子命令保留作除錯/腳本用途
  - 量測收益：baseline 7 tool call → dashboard-first 2-3 tool call（改善 57-71%）
- v2.6.0 (2026-05-13): 補 dashboard 命令與 list 預設行為文件
  - 子命令總覽表新增 `track dashboard` 與 `track list` 兩列
  - track 章節 READ 操作清單補 `dashboard` / `stale-list` / `td-status`，並註明 list `--top`/`--all` 預設行為
  - 新增 `Dashboard — dashboard` callout 說明聚合視圖、編號 claim、降低 7→3 tool call
  - 新增 `List 預設行為 — list --top / --all` callout 說明預設 top 10 排序與 `--format` 三選值
- v2.5.2 (2026-05-12): 子命令總覽表新增 `track td-status`；track 章節新增 td-status callout（PC-094 落地）
- v2.5.1 (2026-05-10): handoff 章節新增「設計原則」引用指向 `handoff-design-principle-methodology.md`
- v2.5.0 (2026-05-08): handoff 章節同步新增的 `--next` CLI 與 `target_ticket_id` 欄位
  - 新增 `--next <target-ticket-id>` 用法說明（絕對指向語意）
  - 註明與 `--auto` 互斥、direction 預設 `context-refresh`
  - 註明讀取端優先序：target_ticket_id > direction fallback（向後相容）
- v2.4.0 (2026-04-21): `/ticket` 裸指令入口切換為 scheduler 接手建議
  - 流程步驟 1 從 `ticket resume --list` 改為 `ticket track runqueue --context=resume --top 3`
  - AskUserQuestion 選項順序改反映 runqueue scheduler 排序
  - `ticket resume --list` 子命令保留，作為完整待恢復清單與除錯入口
- v2.3.0 (2026-03-11): `/ticket` 裸指令新增待辦任務檢查步驟
  - 流程調整為三層：(1) 檢查 handoff → (2) 檢查 pending/in_progress 待辦 → (3) 顯示子命令
  - 待辦任務以 AskUserQuestion 列出，含「建立新 Ticket」選項
- v2.2.0 (2026-03-02): `/ticket` 裸指令自動檢查 handoff 待恢復任務
  - 新增「無子命令時的預設行為」章節
  - `/ticket` → 檢查 pending handoff → AskUserQuestion 選擇 → resume
  - 搭配 handoff-prompt-reminder-hook v2.0.0 停用自動接手
- v2.1.0 (2026-03-02): 決策樹拆分為 5 個 workflow 檔案（Progressive Disclosure）
  - `decision-trees.md`（327 行）拆分為 5 個按工作流分組的檔案
  - 各子命令說明新增對應決策樹引用
  - 參考資料表更新為 5 個 workflow 檔案
- v2.0.0 (2026-02-10): SKILL.md 拆分為入口 + references
  - 從 1273 行精簡為 ~170 行入口文件
  - 9 個子命令/架構/決策樹/完整性驗證移至 references/ 目錄
  - 遵循官方 Supporting Files 模式（SKILL.md < 500 行）
  - 保留執行方式和命令總覽作為入口必讀資訊
- v1.9.0 (2026-02-06): 語意化重命名 commands_messages_a/b
- v1.8.0 (2026-02-06): 變更後文件一致性同步
- v1.7.0 (2026-02-06): 文件同步更新 - 新增 generate/board/audit 文件
