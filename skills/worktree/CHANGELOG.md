# worktree 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`pyproject.toml` 的 `[project].version`，各處必須相等。規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.13.3（2026-12-26）— 本版變更：

- **並行期票務提交不再輕易放棄**：HEAD 被並行推進（CAS 拒絕）時與鎖競爭分開計次，短暫等待後以新 HEAD 重建，前 3 次必做，其後在 60 秒內至多重試到第 20 次；`track commit` 也在命令內重試。無關分支的過期 ref 鎖不再使 CAS 拒絕第一次就失敗。
- **重試沿用守衛預驗證**：同一行程內變更內容與提交訊息相同、路徑全屬票務檔（`docs/work-logs/` 下的票檔、版本工作日誌、topic-assignments.txt）且前次結果乾淨時，不重跑內容守衛；其他情形照常重跑，守衛的拒絕條件不變。
- **鎖競爭退避加隨機量**：等待秒數乘上 0.5 至 1.5 的隨機係數，避免並行者同步重撞。
- **重試日誌加失敗類別**：`reason=` 之前多一欄 `class=cas|lock|other`。
- **worktree 文件**：`HEAD 被並行推進` 一列不再宣稱重試預算與 ticket skill 相同，預算本身不變。
- **暫存檔與交付產物的存放位置**：派發範本新增約束句（自用排查檔放 session 暫存區或 `scratch/`、交付產物存到 worktree 以外、數值與結論寫進票面）；worktree 的參考文件寫明 gitignored 檔在合併、cleanup 與自動移除時的去留；`.gitignore` 必要條目新增 `/scratch/`，尚未補上的專案在 SessionStart 檢查與 `project-init onboard` 會多一則缺漏提示；Bash 寫入守衛的拒絕訊息補上排查檔的放置位置，放行與阻擋判定不變。
- **未完成票的合併阻擋訊息改指合併前驗收**：`worktree merge <票號>` 因票未完成而擋下時，訊息先列 `--pre-acceptance` 的寫法，再列 `ticket track complete` 並標明只適用非 worktree 派發且票已做完的情形。放行判定與結束碼不變。
- 〈送閘做法〉的示範命令改為保留並轉出 merge 的結束碼，背景任務通知的結束碼與輸出檔末行的 `rc=` 相同；舊寫法的任務通知結束碼恆為 0。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- 合併閘門：磁碟寫滿、記憶體不足等環境失敗（沒有測試摘要，輸出含對應字樣或可用磁碟低於 1 GiB）改記「環境錯誤」，不再當成紅燈，定期全套件也不暫停該套件；中止的結束行加原因欄；紅燈與環境錯誤的理由加一行負載、可用磁碟與 swap。
- **`worktree create` 以 git 狀態判定合併衝突**：併 main 衝突時列出衝突檔與 `git merge --abort`，不再印出空白的失敗訊息；併依賴分支失敗時改為停止並回傳結束碼 1（原為警告後回報成功）。「建立成功」改在兩種合併都成功後才印。合併逾時放寬為 120 秒，失敗後列出殘留的 HEAD、index 與分支鎖檔。
- `worktree merge` 免跑測試但改到豁免清單外路徑時，改為排隊取得名額後寫入（仍不跑套件）。原本直接推進 main，合併閘門有持有者時被 reference-transaction 守衛中止。名額由其他重型命令或他 repo 的閘門持有時，這類合併也會等待。
- `worktree cleanup` 新增 `--merged`（批次清除可清的 worktree 與分支）與 `<票號> --if-removable`（可清就清，否則印理由並以 0 結束）。可清條件：票 completed 或 closed、工作區乾淨、分支有自己的提交且已併入 main、沒有他人的鎖與指向它的派發、同票沒有回合未結束的派發、呼叫者不在其中、不是主 checkout。
- 行為收緊：無參數掃描的「建議清理」改用上述條件，通過三層閘門但不可清者列於「需注意」且不給清理指令。
- 刪分支撞到鎖檔時重試並指出鎖；已併入 main 的分支刪除失敗不再建議 `git branch -D`。
- 定期全套件的執行中判定改以程序身分比對（pid 加程序開始時刻），同一程序仍存活時不再因超過 4 小時而另起一輪；無法取得開始時刻的環境沿用 4 小時上限。
- 一輪結束時只移除自己的執行中標記並寫回本輪結果；已有較新的一輪寫入時不寫回。
- 新出現的紅燈先在同一提交重跑一次，轉綠記為不穩定，不暫停合併。
- 定期全套件的套件結果行改用 `[定期全套件]` 前綴，含排隊時間的耗時不再影響名額預估。
- 定期全套件對宣告 `changed_files` 的套件，改以該套件自己的綠燈基準計算改動範圍；沒有綠燈基準或基準算不出差異時檢查範圍內全部檔案。上一輪紅燈、未判定或未執行後，下一輪不再因沒有新改動而免跑並解除暫停。未宣告 `changed_files` 的套件與合併閘門不受影響。
- 合併閘門與定期全套件改以類別欄位傳遞套件結果，不再由理由文字反推。結束碼 125 只有在名額閘門放棄等待時算未執行；套件命令自己以 125 結束改判紅燈（定期全套件會暫停該套件並留輸出旁置檔），生成產物命令自己以 125 結束改判中止（缺生成產物）。紅燈理由寫實際範圍（子集紅燈寫「測試子集紅燈（N 檔）」）。未執行不再清除同一分支的連續未判定次數。定期全套件狀態檔內某套件紀錄不是物件時，合併印 WARNING 後照常執行。
- **閘門摘要只取總結行**：pytest 與 flutter 的摘要改為整行符合的總結行，名稱含 failed 的通過測試不再被當成失敗摘要。
- **紅燈結果行附失敗測試名稱**：最多列 3 個並寫總數。
- **不完整的總結行**：紅燈而沒有完整總結行時，結果行寫「無完整總結行」。環境錯誤判定沿用原有寬鬆樣式，結果類別與放行結果不變。
- 六支 PreToolUse 守衛放行時不再輸出決定（permissionDecision allow、decision approve／allow），改由平台權限流程判定：main-thread-edit-restriction、mcp-write-tool-on-text-file-guard、version-release-guard、worktree-base-distance-check、5w1h-compliance-check、git-index-lock-cleanup。守衛的執行錯誤同樣不輸出決定。deny 行為不變。
- 升級後可能新出現權限提示：settings 的 allow 規則未涵蓋的 Edit／Write／NotebookEdit、serena 寫入工具，以及命中版本字樣的 git commit。需要免提示的操作，請在自己的 settings 加 allow 規則。
- **合併閘門拆出五個模組**：`merge_gate.py` 的共用底層、合併快照、套件結果、狀態檔比對、定期全套件分別搬到 `gate_common.py`、`gate_snapshot.py`、`gate_result.py`、`gate_state.py`、`gate_periodic.py`。行為不變，原名稱仍可經 `merge_gate` 取用，CLI 入口仍是 `merge_gate.py`。
- 在保護分支直接提交（不含合併 commit）且內容落在某些測試套件範圍時，commit 前提示會影響哪些套件；放行結果不變。
- `merge_gate.py` 新增只讀子命令 `suites`：自 stdin 讀改動路徑，印出會選中的套件。
- **合併提醒不再列出還原與清除命令**：已合併但有未提交內容的 worktree，提醒改為請非建立者停手回報。提醒掃描全部 worktree、不分持有者，照原本列出的命令操作會遺失其他 session 未提交的工作。遺失警告、保留變更的步驟與驗證段不變。
- 合併閘門擋下新增或修改而不屬任何套件收集範圍的 `.claude/` 測試檔：判紅並列出檔名，不跑套件。`.claude/hooks/archived/` 與專案宣告套件範圍內的檔除外。
- **卡住判定測試不隨機器負載改變結果**：`test_merge_gate_hang.py` 的卡住判定測試改為從子程序第一塊輸出起算靜默；「主程序已結束」的測試改以活得比門檻久的孫程序加長門檻驗證。產品行為不變。
- 合併閘門對只因匯入關係加選的 skill 套件與 scripts，子集為 0 檔時改跑直接匯入被改模組的測試檔；找不到耦合測試檔、套件自身有改動、hooks 套件或定期全套件補償缺席時仍跑全套件
- 定期全套件對改動未觸及的套件沿用先前的綠燈結果（含合併閘門跑全套件的綠燈），每 2 輪強制全部實跑一次；暫停中、未判定、未執行、不穩定的套件一律實跑
- 定期全套件把 hooks、scripts、skill:ticket、skill:worktree 依測試檔分成 4 段，每段各取一次名額；有合併排隊時下一段讓位，單段最多 900 秒後排入佇列。段紅燈以整套重跑確認。
- **暫停中的套件在 session 啟動時提醒**：定期全套件紅燈而暫停合併的套件，在啟動時列出天數、定位、票號與原因，不必等合併被擋才發現；沒有暫停時不輸出。

**Version**: 1.13.2（2026-12-24）— 已調整，待 Windows 實測：定期全套件在 Windows 背景啟動時跳出主控台視窗（tarrragon/claude#137）：
- `scripts/merge_gate.py` 的 `launch_detached` 建立旗標由 `DETACHED_PROCESS` 改為 `CREATE_NO_WINDOW`，保留 `CREATE_NEW_PROCESS_GROUP`。POSIX 上旗標仍為 0。
- 效果只在 macOS 以替身驗證旗標值，尚未在 Windows 觀測。

**Version**: 1.13.1（2026-12-24）— 放寬：名額等待逾時（125，測試未執行）不再當成紅燈：
- 批次合併不對半、不拒絕任何成員，跟隨者裁決結果記「逾時」。定期全套件不二分、不暫停、不推進綠燈基準、不解除既有暫停，結束行寫「未執行 <套件>」。生成產物命令的 125 同此處置。
- 定期全套件未執行的套件記在 `not_executed`，下一輪有結果前，觸及它的合併跑全套件、不收窄 lib 加選、印 WARNING。
- 紅燈、卡住、總時長逾時的行為不變；狀態污染與等不到名額同時發生仍判紅（結果字樣由「逾時」改為「中止」）。
- 說明見 `references/subcommands.md`〈無輸出卡住與未判定〉，同節寫明單一紅燈的對半次數上界。

**Version**: 1.13.0（2026-12-23）— 收緊：合併閘門與定期全套件新增無輸出卡住判定與「未判定」結果：
- 套件超過門檻沒有新輸出時，記錄程序快照並終止整個程序群組，立刻釋放名額，不再等滿 3600 秒。只對 `SILENCE_THRESHOLDS` 內樣本足夠的套件啟用，門檻 300 秒；其餘維持總時長逾時。以 `MERGE_GATE_SILENCE_SECONDS`（0 停用）或 `merge-gate.yaml` 的 `silence_seconds` 調整。
- 無輸出卡住與總時長逾時（124）記為「未判定」，不寫入，也不歸咎任何一張票：批次不對半、不重跑；定期全套件不二分、不新增暫停、不推進綠燈基準，既有暫停維持。名額等待逾時（125）與紅燈不變。
- 定期全套件有套件未判定時，合併選中它會印 WARNING 附連續次數，該套件不跑子集，lib 加選不收窄。
- 未判定訊息附重送指令，並指出最後開始而未結束的測試；同一分支連續兩次未判定時建議查該分支。設 `MERGE_GATE_BATCH_MAX=1` 者不再被別人的批次收入，該變數也不再傳進測試。
- 輸出邊跑邊寫旁置檔，卡住、逾時、紅燈皆保留；內建 pytest 套件加 `-v`。
- 套件主程序已結束而殘留程序仍握著輸出時，以真實結束碼收尾，不再一直等待。
- 說明見 `references/subcommands.md`〈無輸出卡住與未判定〉。測試：`tests/test_merge_gate_hang.py`、`tests/test_merge_gate_batch.py`、`tests/test_merge_gate_periodic.py`。

**Version**: 1.12.8（2026-12-23）— 合併閘門與定期全套件記錄套件的最長靜默時間（只記錄，不終止程序，放行結果不變）：
- 每個實跑完畢的套件在 `worktree-merge.log` 多一行 `[套件靜默]`，內容為全套件或子集、最長靜默、耗時、前後負載與狀態。名額預估不讀這一行。格式見 `references/subcommands.md`〈閘門執行細節〉。
- `scripts/merge_gate.py` 的 `default_runner` 改以兩條執行緒逐塊讀取輸出，回傳 `SuiteOutcome`：仍是（結束碼, 輸出）兩個元素，另帶 `max_silence`。自訂執行器照舊可回傳一般二元組，靜默記為「未量測」。
- 閘門中斷時不再留下孤兒測試程序：先以 SIGTERM 讓包裝程序終止自己的行程群組，10 秒後仍在才 SIGKILL。原本直接 SIGKILL 包裝程序，它啟動的測試會繼續跑。
- 測試：`tests/test_merge_gate_hang.py`。

**Version**: 1.12.7（2026-12-23）— 修正：
- 合併閘門改 `.claude/lib/` 時只加選受影響的 skill 套件：提到被改模組名、有檔案直接或遞移匯入它，或提到其匯入者檔名（測試以檔名載入 hook 或腳本）。原本凡匯入任一 lib 模組的 skill 都進場，子集 0 檔時又退回全套件。
- 影響範圍判斷不了時仍全選：子目錄內的檔、非 .py、`__init__.py`、已刪除的模組、被其他 lib 檔提到的模組、掃描時有檔讀不到。以動態組出的檔名載入、以 console script 執行他 skill 的 CLI、以 `-m <模組>` 執行腳本者判不到，由 main 定期全套件補償。
- 收窄由呼叫端以 `select_suites(..., narrow_lib=True)` 開啟，預設全選。定期全套件停用（`MERGE_GATE_PERIODIC=0`）、有套件暫停中或暫停狀態讀不到時不收窄；定期全套件自身的二分定位與解除暫停判定也不收窄。
- 匯入解析（`scripts/test_subset.py`）認得多行括號與反斜線續行的 `from X import`。測試子集選擇共用同一份解析，只會多選。
- `scripts/test_subset.py` 選中 0 檔時在 stderr 印一行，說明閘門會退回該套件的全套件；stdout 與結束碼不變。
- 測試：`tests/test_merge_gate_import_scan.py`、`tests/test_merge_gate_subset_gate.py`、`tests/test_merge_gate_periodic.py`、`tests/test_test_subset_cli.py`。

**Version**: 1.12.6（2026-12-23）— 修正（tarrragon/claude#180）：`worktree merge` 的驗證結果如實印出是否查過票。以 `--pre-acceptance`、`--branch` 合併時沒有查票狀態，原本仍印固定字串 `Ticket 狀態：checked`，改印「未查」與原因；以票號合併且已查票時不變（`scripts/messages.py`、`scripts/worktree_manager.py` 的 `_merge_ticket_status_line`）。`--branch` 帶 `--ticket` 時比對該票 where.files，有漏列或查票失敗時提示，不阻擋；不帶 `--ticket` 時維持不比對。放行結果與結束碼不變。測試：`tests/test_worktree_merge_entry.py`、`tests/test_worktree_merge_where_files.py`。

**Version**: 1.12.5（2026-12-23）— 修正（tarrragon/claude#180）：`worktree merge` 合併成功時印出 reference-transaction hook 的輸出，前置標頭 `[worktree merge] reference-transaction 輸出：`。原本 update-ref 成功時的 stderr 被丟棄，提醒與守衛內部錯誤都看不到（`scripts/merge_cas.py` 的 `MergeOutcome.guard_stderr`、`scripts/worktree_manager.py`）。批次合併由領導者行程印出，各次寫入依序列出；跟隨者行程不印。放行結果與結束碼不變。測試：`tests/test_worktree_merge_cas.py`。

**Version**: 1.12.4（2026-12-23）— 修正：合併閘門因 `.claude/state` 變動判紅時，同一輪綠燈的套件不再記為已驗證，下一次檢查會重跑。原本套件一綠就記錄，判紅後不撤銷；批次對半時會沿用該紀錄，使污染狀態檔的票合入、無辜的票被退。沒有狀態變動時沿用行為不變，後面的套件紅燈時前面已綠者仍可沿用。測試：`tests/test_merge_gate_state_guard.py`、`tests/test_merge_gate_batch.py`。

**Version**: 1.12.3（2026-12-22）— 修正：合併閘門發現主 checkout 的 `.claude/state` 有變動時，依寫入登記（框架 lib 的 `state_write_ledger`）判定來源（tarrragon/claude#54）。能證明全由並行 session 寫入才放行並印出檔名；測試寫入、沒有登記、雜湊接不上、檔案被刪除或登記檔不可用一律判紅，無法判定時訊息寫「來源未定」。套件子行程帶環境變數 `CLAUDE_MERGE_GATE_SUITE`。需要同版框架 lib。測試：`tests/test_merge_gate_state_guard.py`。

**Version**: 1.12.2（2026-12-22）— 修正：
- `worktree merge`、`worktree cleanup` 在 Windows 啟動即失敗（tarrragon/claude#137）。合併閘門的檔案鎖在 Windows 改用 msvcrt，程序存活查詢改用 OpenProcess（原本的 `os.kill(pid, 0)` 在 Windows 會送出 Ctrl+C），定期全套件在背景啟動時帶 `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`（`scripts/merge_gate.py`、`scripts/cleanup_command.py`、`scripts/worktree_manager.py`）。Windows 行為只在 macOS 以替身模擬驗證。
- `worktree merge` 讀不到票或 git diff 失敗而無法比對 where.files 時，在提示輸出寫明未比對與原因，不再只留一行日誌（tarrragon/claude#55；`scripts/messages.py`）。

**Version**: 1.12.1（2026-12-04）— token 收斂：`SKILL.md` 7005 -> 4794 tokens（去表格對齊空白 7005 -> 6986；內容外移 6986 -> 4794）。〈合併前全套件〉的專案宣告格式與規則、跨套件加選、閘門執行細節（產物補齊、CAS 重試沿用、紅燈回放 ref、結果行與日誌行、結束碼 125）、接行偵測四段逐字搬到 `references/subcommands.md`〈合併前全套件閘門〉下的四個小節，正文留路由；套件對應表、子集與定期全套件、`--skip-gate`、line-board 手動檢查留在正文。行為無變更。

**Version**: 1.12.0（2026-11-26）— 合併閘門加接行偵測（預設只警告，不阻擋）：新增 `scripts/line_join_scan.py`，`MergeGate.__call__` 掃描相鄰行接合與 .py 程式行併入註解（IMP-LLM-013）；`LINE_JOIN_SCAN=off` 關閉；掃描遇任何例外都放行並寫 stderr，不使閘門中止。測試：`tests/test_line_join_scan.py`。

**Version**: 1.11.0（2026-11-21）— 合併閘門改跑受影響的測試子集，另加 main 定期全套件：
- 子集選擇：hooks、scripts、skill:<名稱> 三類 pytest 套件，只跑 `select_test_files` 選出的測試檔（依改動檔路徑比對，再加兩層匯入遞移）。下列情況該套件退回全套件：選擇拋例外、依賴缺席、逾時、回傳 None、選中 0 檔，或該套件的定期全套件暫停中、暫停狀態讀不到。定期全套件停用（`MERGE_GATE_PERIODIC=0`）時，閘門完全不跑子集。`worktree-merge.log` 每個套件多一行 `[合併前測試] 測試子集：…`。
- main 定期全套件：main 累計一定筆數的合併後，在 main head 的快照跑全部套件，狀態寫在 `.claude/logs/merge-gate-periodic.json`。紅燈時以前綴對半定位到一筆合併，並暫停該套件的新合併；修正或 revert 合入後重跑，綠燈才解除。執行中的殘留以 pid 存活與逾時判定。
- 匯入掃描：三處匯入掃描收斂為 `scan_sources`，同一次閘門只掃一次；名稱唯一的單檔模組也會加選。
- 這版行為變更的時點是 2026-11-20，當時沒有升版號。發版推送發佈庫時補升為 1.11.0。
- 測試：新增 `tests/test_merge_gate_import_scan.py`、`test_merge_gate_periodic.py`、`test_merge_gate_subset_gate.py`、`test_merge_gate_test_subset.py`。

**Version**: 1.10.0（2026-11-18）— 合併閘門加選匯入改動套件的其他 skill：
- 改動落在某 skill 的頂層套件（skill 根或 `scripts/` 下帶 `__init__.py` 的目錄，如 `ticket_system`）時，掃描合併快照內其他帶 `tests/` 的 skill，有 .py 以行首（含縮排）`from`／`import` 匯入該套件者加選其套件。原本只掃 hooks／scripts，3.3.0 一次 `ticket_system/lib/version.py` 改動讓 version-release 的交叉核對測試紅燈，閘門沒跑到。
- 閘門輸出新增一行 `[合併前測試] 跨 skill 匯入加選套件：skill:<名稱>（匯入 <套件名>）`。只比對套件不比對單檔模組；改動不在套件內時選擇結果不變。
- 測試：`tests/test_merge_gate.py` 補 E1 對照（同一改動，有／無匯入者選出的套件不同）、閘門實跑印出理由，以及單檔同名、前綴相似名、無 pytest 測試的匯入者三個不加選的對照。
- 對齊版號住址：`pyproject.toml` 的 `version` 由 1.0.0 改為 1.10.0。

**Version**: 1.9.0（2026-11-17）— 合併閘門自動批次：
- 取得名額的一筆（領導者）把佇列中可共存的分支併成一個候選，全批只跑一次所選套件（各成員套件的聯集）。每批最多 4 張，環境變數 `MERGE_GATE_BATCH_MAX` 可覆寫，設 1 即停用批次、恢復逐筆。可共存條件：同專案、同 target；改動檔（merge-base 到分支）與已入選者互不重疊，票面與 topic-assignments 不計；不含專案宣告檔；分支 head 與排隊時記錄的一致，且排隊者仍存活。
- 候選以 commit-tree 依序組成鏈，每票各有自己的 merge commit 與合併訊息，整批以單次 CAS 寫入。鏈尾紅燈時對前綴對半測試：綠燈前綴先寫入，單一分支仍紅者拒絕並附失敗輸出，其餘照寫，整批不退回。
- 被併入的票讀領導者的裁決：已寫入就回報成功並標明來源，不重跑套件、不重複同步共用 checkout。等待逾時、被取消或中斷時，分支已是 target 的祖先也回報成功，來源標為批次識別字串，或標為「未經本閘門」（由閘門外的合併寫入）。
- 閘門日誌的開始行與結束行，屬於批次時在結果欄之後多一個 `｜批次 <識別字串>` 欄位，領導者與被併入的票共用同一字串。自行解析 `worktree-merge.log` 的工具要容許這個欄位。
- 名額排隊檔可帶額外欄位，名額目錄新增 claim 與 verdict 旁置檔，供領導者與被併入的票交換入選與裁決；排隊者行程不存在時清除。
- 測試：新增 `tests/test_merge_gate_batch.py`（組批條件、前綴對半、被併入者的回報與逾時），框架 lib 的名額測試同步補上旁置檔案例。

**Version**: 1.8.0（2026-11-14）— 合併閘門支援不使用 FVM 的 Flutter 專案，另有守衛與 SessionStart 稽核的修正：
- 合併閘門的 Flutter 呼叫方式改由框架 lib 的 `flutter_launcher.launch_argv` 依快照判定：快照有 `.fvmrc` 或 `.fvm/fvm_config.json` 時為 `fvm flutter test`／`fvm flutter pub get`，否則為 `flutter test`／`flutter pub get`。原本寫死 `fvm`，未使用 FVM 的專案無法通過閘門。宣告檔中的 `command`、`generate` 由專案寫定，閘門不補 `fvm` 前綴。SKILL.md 套件表與產物生成段同步。
- SKILL.md 補一段：`worktree merge` 不可再以 `run-with-timeout.py` 包裝（外層計時會把閘門內的排隊時間算進逾時），需長時間等待時改用背景執行並把輸出寫檔。
- `worktree-remove-deliverable-check-hook.py` 的 Guard C 在 `git status` 查詢失敗或路徑不存在時改為阻擋 remove，並列出改用絕對路徑、先查狀態、改用 `git worktree prune` 三種處置；hook 以 `fail_closed` 執行。原本共用層把查詢失敗與無變更都回傳空清單，Guard C 因此放行，而 `remove --force` 會刪除未提交的修改且不可逆。
- `session-start-merged-worktree-audit-hook.py`：ahead=0 的 worktree 若分支沒有自己的提交（剛自 main 建立）、工作區有未提交變更或未追蹤檔，或無法判定，改列為進行中，不給清理建議；孤兒票稽核改讀共用狀態根。
- `worktree-commit-before-dispatch-hook.py`：找票、比對目標票是否已同步、訊息中的相對路徑改用共用狀態根（linked worktree 內為主 checkout）；未同步訊息補「常見來源是 `ticket track dispatch` 寫入的派發日誌 commit，需在 dispatch 之後再推送一次」。
- `worktree-branch-check-hook.py`：未提交變更的計數單位由「個未追蹤檔案」改為「個未提交變更」（計數本來就含已修改、已暫存與未追蹤）。
- 測試：`tests/conftest.py` 接上 hook-logs 洩漏哨兵；上述各項補對照測試。
- 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符；僅註解與 docstring，行為不變。

**Version**: 1.7.1（2026-11-11）— 合併閘門內建的 Flutter 對應（`fvm flutter test`）只在合併快照根目錄有 `pubspec.yaml` 時生效；沒有時，`lib/`、`docs/` 等慣例目錄的改動視為範圍外、只印 WARNING，非 Flutter 專案不再被誤選 Flutter 套件。專案宣告檔指定的套件不受影響。git 查詢失敗時保守視為有 `pubspec.yaml`。

**Version**: 1.7.0（2026-11-10）— cleanup 與合併閘門的五項修正：
- cleanup Level 1（tarrragon/claude#120、#118）：`git status` 失敗時改拋 `WorkingTreeStatusUnavailable`，Level 1 與 merge 前置檢查接住後阻擋並印原因（`--force` 對 Level 1 仍無效）；原本失敗時計數回 0 而放行。Level 2 認得已併入 base 的分支，不推遠端的流程不再恆警告。
- 快照清理（tarrragon/claude#120）：`merge_gate._remove_snapshot` 在 worktree remove／prune 逾時或無法啟動時寫 stderr 與 `worktree-merge.log`，不再往外拋而蓋掉閘門結果；目錄仍在時另印「快照未移除」。新增 `scripts/xcode_derived_data.py`：worktree 移除後刪除 WorkspacePath 位於該 worktree 內的 Xcode DerivedData，非 macOS 或根目錄不存在時不動，刪除失敗只警告。
- cleanup 遇鎖（tarrragon/claude#121）：鎖的 pid 是呼叫者的祖先行程，且分支已交回（tip 不等於 reflog 建立點並已併入 main）時，自動解鎖並印出判定；其他情況照舊停手。
- 閘門失敗摘要（tarrragon/claude#122）：摘要以失敗項為準且不為空；比對加字邊界，`xfailed` 不再判為失敗。
- CLI 入口讀回 shim 設定的 `SKILL_CLI_CALLER_CWD`（tarrragon/claude#24），讀後移除，無效值寫 stderr 警告，與 ticket 2.49.5 同一修正。

**Version**: 1.6.7（2026-10-31）— cleanup 子命令（`cmd_cleanup`、`_cleanup_*`、Level 2／3 判定 `_is_branch_pushed`／`_is_branch_merged_to_base`、鎖處理、`_timed_git_remove`、`_recovery_unmet_conditions`、`WORKTREE_REMOVE_TIMEOUT_SECONDS`）移到 `scripts/cleanup_command.py`，行為不變；`worktree_manager.main()` 改呼叫 `cleanup_command.cmd_cleanup`，舊名稱經模組層 `__getattr__` 延遲轉出（`WORKTREE_REMOVE_TIMEOUT_SECONDS` 不轉出）。測試替換 cleanup 函式或其查找的名稱須 patch `cleanup_command`，見 `references/subcommands.md`〈cleanup — 模組位置〉。
**Version**: 1.6.6（2026-10-19）— `_is_branch_pushed` 改問「分支 tip 是否在任一遠端 ref 上」（`git for-each-ref --contains --format=%(refname) refs/remotes`，只看結束碼與是否有輸出），不再比對 origin 同名分支；feat／agent 分支從不推送，原判定恆為未推送，使 cleanup Level 2 恆報警。含遠端沒有的 commit、worktree checkout 中、分支不存在三種情況仍判為未推送。
**Version**: 1.6.5（2026-10-19）— `_is_branch_merged_to_base` 改用 `git merge-base --is-ancestor <branch> <base>` 判定，不再解析 `git branch --merged` 輸出；修正 worktree 已 checkout 的分支（輸出帶「+ 」前綴）恆判為未合併，使 cleanup Level 3 對已合併分支不再恆報警。未合併分支（含 worktree checkout 中者、分支不存在）仍判為未合併。
**Version**: 1.6.4（2026-10-19）— `cleanup` 新增 `--branch <分支名>`（與 ticket_id 擇一），用於萃取不到 ticket ID 的 `worktree-agent-<id>`，仍經三閘門；掃描報告對非 ticket 分支改印 `/worktree cleanup --branch <分支名>`（含 `--force` 版），ticket 分支印法不變。
**Version**: 1.6.3（2026-10-19）— 預檢無衝突時 gate 日誌於開始行與結束行之間多記一行 `[合併閘門] 預檢｜…｜結果 無衝突`，使無衝突的合併也能觀測預檢已執行；格式沿用 `gate_line`，`[合併前測試]` 行不變。
**Version**: 1.6.2（2026-10-19）— 合併閘門進場排隊前以 `merge_cas.precheck_merge_conflict` 預檢文字衝突，有衝突即不排隊、結束碼 1，結束行結果為「預檢衝突」；`_prepare_candidate` 與預檢共用 `_trial_merge`。取得名額後的衝突判定保留。

**Version**: 1.6.1（2026-10-19）— 隔離索引 CAS 合併引擎（CheckResult、PreMergeCheck、MergeOutcome、merge_branch_cas 及其輔助函式與 _sleep／_clock 測試接縫）移到 `scripts/merge_cas.py`，行為不變；`worktree_manager.py` 改為匯入。程式入口改為 `merge_cas.merge_branch_cas`，測試接縫只在 `merge_cas` 替換。`merge_branch_cas` 的 repo 為 None 時才延後匯入 get_project_root，worktree_manager 的呼叫端一律明確傳 repo。

**Version**: 1.6.0（2026-10-19）— 合併閘門：`worktree merge` 在快照內先取得 heavy 名額再跑全套件，持有至 update-ref，紅燈不合併並保留失敗細節；以隔離索引 CAS 完成合併，CAS 重試時若期間只改了豁免檔（ticket md、版本工作日誌、topic-assignments）就沿用前次驗證結果；新增 `--branch`、`--pre-acceptance`、`--message`、`--ticket`；名額佇列依先來後到並帶心跳，等待上限只用來偵測持有者卡住。其他：PreToolUse 提醒改走 `additionalContext`；唯讀 git 呼叫補 `--no-optional-locks`；zombie-cleanup 改溫和終止並以整體期限扣減逾時；merge-reminder 排除進行中的派發。

**Version**: 1.5.1 — `worktree-remove-deliverable-check-hook.py` 的 Guard A 對內容已由 main 取代的分支加出口：`git cherry main <branch>` 全為 `-` 時放行並記 info；含 `+` 時照擋，訊息附三步顯式丟棄出口（先以 `git diff main <branch>` 核對取代關係，再 `checkout --detach`、`branch -D`、`worktree remove`），不再建議 `merge -s ours`。另隨框架統一以 `-c core.quotepath=false`／`-z` 讀取 git 路徑清單。

**Version**: 1.5.0 — `worktree-remove-deliverable-check-hook.py` 的修復指引補合併被擋下時的處置：`git merge` 若回 `fatal: ref updates aborted by hook`，先 `git merge --abort` 清掉 MERGE_HEAD 殘局，再依 stderr 訊息修正重試；並註明合併本身已對 branch-verify 豁免，此時仍被擋通常來自其他內容 guard（如 reference-stability-rule8）。原指引只給「先 merge」而未涵蓋 merge 被擋的分支，讀者停在一個半完成的合併狀態上沒有下一步。豁免本體位於框架 `.claude/hooks/`，不在本 skill 範圍。

**Version**: 1.4.0（2026-09-08）— token 收斂：`SKILL.md` 5,690 -> 2,487 tokens。〈Agent isolation worktree〉節（原佔 50.6%）外移至 `references/agent-isolation-worktree.md`，入口留速查表逐項路由；〈子命令詳細說明〉節外移至 `references/subcommands.md`，入口留最小範例指標。同時修正一處既有 dangling 引用（「worktree 不含的狀態」節指向不存在的「worktree 快照過舊防護」節，改指向 `references/agent-isolation-worktree.md`〈Base ref 與隔離邊界〉），並同步外部檔案（`pm-rules/parallel-dispatch.md`、`agents/AGENT_PRELOAD.md`、`skills/ticket/references/track-command.md`、`error-patterns/process-compliance` 的相關 PC 檔）對已搬移章節的跨檔引用

**Version**: 1.3.0（2026-09-08）— 「與程式碼提交的分離」段補「`--worktree` 旗標為必帶」句：`resolve_project_cwd()` 依呼叫當下 process cwd 判斷 repo root，agent Bash 呼叫依 harness 慣例每次重設回主倉庫 cwd，未帶旗標會誤綁主 repo；原文「維持原 worktree 感知行為不變」易誤讀為自動跟隨，改「維持原 worktree 感知邏輯不變」並補旗標要求，與 ticket skill〈track commit 子命令〉〈`--worktree` 條件〉、`AGENT_PRELOAD.md` 措辭同步

**Version**: 1.2.1（2026-09-07）— 刪除「Base ref 與隔離邊界」表第 5 列：與第 2 列（daemon-rooted 寫入工具洩漏）議題欄與對策欄逐字重複，事實欄僅寫「同上一列」，退化為指回自身，讀者無從判斷是筆誤或另一路徑

**Version**: 1.2.0 — 補記 1.1.0 之後累積但未 bump 版號的變更（版號未動使發佈庫與本庫的內容分歧無法由版號察覺）。SKILL.md 新增「ticket 狀態統一寫入主倉庫」章節：`get_ticket_state_root()` 使 linked worktree 內的 ticket 狀態寫入反向回推主倉庫，與「Base ref 與隔離邊界」表原本記載的「ticket CLI auto-commit 洩漏」對策方向相反——該列因此改標為當時對策並註明已被取代，避免讀者照舊列行事。同章節說明程式碼提交（`ticket track commit`）維持 worktree 感知不變，兩者是不同的 root 解析路徑

**Version**: 1.1.0 — 新增「worktree 不含的狀態」章節（框架 issue 46 症狀一框架層部分）：worktree 是 git 層隔離，gitignore 產物/建置快取/依賴目錄三類非 git 狀態不隨之而來；不列舉任何專案專屬命令，指引 consumer 於專案層文件記錄並在派發時引用 agent-dispatch-template「環境前置欄位」

**Version**: 1.0.0
**Last Updated**: 2026-08-04
**Status**: MVP (create + status 子命令)
