## [3.11.1] - 2026-12-27

3.11.0 發版後回饋的修補。主要是 sync-pull 把 `.claude/worktrees/` 一起備份到系統暫存目錄，worktree 多時可寫滿系統磁碟；另修正 Rust 的 `tests.rs` 被當成產品檔，以及 3.11.0 帶出的一個 skill-sync 測試紅燈（只影響測試，不影響同步功能）。都在 macOS 驗證，Windows 實機尚未驗證。

### 對 consumer 的影響

#### 修正
- **sync-pull 的備份不再寫滿系統磁碟**（tarrragon/claude#225）：原本每次執行（含預覽）都把整個 `.claude/`（連同 `.claude/worktrees/` 下的 linked worktree）備份到系統暫存目錄，中止也不清理，worktree 多時可寫滿系統磁碟。
  - 備份排除 `.claude/` 根層的 `worktrees/`；其他層的同名目錄照常備份。`/sync-pull` 的穩定備份指令同樣排除。
  - 全量 overlay 中止時刪除備份，只留 dry-run 清單檔。
  - 備份建立失敗時刪除不完整的備份，印出原因、`.claude/` 未改動與處置，結束碼為 1。
  - 從 3.11.0 以前的版本升級時，第一次拉取仍先由舊腳本備份一次；換用新腳本後該備份即刪除。
- **分析先行檢查點把 Rust 的 tests.rs 當成測試檔**（tarrragon/claude#54）：檔名恰為 `tests.rs` 的檔案不再因票面章節未填而被擋下。寫在產品檔內的 `#[cfg(test)]` 模組無法由檔名判斷，寫入該產品檔仍會擋下。
- **版號一致性測試讀取帶日期的 CHANGELOG 條目**：`**Version**: X.Y.Z（YYYY-MM-DD）` 格式只取版號本體比對，日期不再被當成版號的一部分。

### 遷移步驟

- **`.claude/worktrees/` 較大的專案**：升級到本版的這一次拉取，仍由舊腳本先備份一次，換用新腳本後才刪除該備份。系統磁碟放不下時，先移除不用的 worktree，或把 `TMPDIR`、`TEMP`、`TMP` 指到空間足夠的磁碟再拉取。之後的拉取不再需要。
- **本地改過同步腳本，或把它列入 sync-preserve 的專案**：不會換用新腳本，每次拉取仍會備份 worktree。先收回本地修改，或自行合併本版的 `.claude/scripts/sync-claude-pull.py` 與 `.claude/lib/sync_pull_overlay.py`。
- **從 3.10.x 以前升級**：另照 3.11.0〈遷移步驟〉調整。Windows 且從 3.10.0 以前升級時，拉取命令見 3.10.1〈遷移步驟〉。

### Known issues

- **sync-pull 在系統暫存目錄仍有兩種殘留**：三方合併後留下 `claude-rb` 開頭的回滾暫存檔；指定的版本不存在或無法 checkout 時，留下一份不含 worktree 的備份（由程式碼判讀，尚未重現）。都可手動刪除。已建票，列入下一個 minor 的候選池。
- **寫在 Rust 產品檔內的 `#[cfg(test)]` 模組仍會被分析先行檢查點擋下**：無法由檔名判斷。先填好票的 Problem Analysis 再寫入。
- **測試命令可能被說成寫入 `lib/_bash_guard_combination_overflow` 而擋下**（tarrragon/claude#180）：同一個變數有多個可能值，又在經 python 啟動的命令中出現多次時發生，不是越界。把路徑寫完整、逐條下命令即可通過。已建票，列入下一個 minor 的候選池。
- 3.11.0 的其餘已知問題不變。

## [3.11.0] - 2026-12-26

主題四個：合併閘門與 worktree、hook 執行基礎設施與輸出可見性、寫入守衛與命令守衛、ticket CLI。完整套件在 main 上分段定期執行並沿用綠燈結果；`complete` 一次列出全部未滿足的條件，結案後自動清理已交付的 worktree。本版有多項收緊，升級前先看〈遷移步驟〉。三項 Windows 首次安裝的問題（tarrragon/claude#222、#223、#224）一併修正，Windows 實機尚未驗證。

### 對 consumer 的影響

#### 修正
- **並行期票務提交不再輕易放棄**：HEAD 被並行推進（CAS 拒絕）時與鎖競爭分開計次，短暫等待後以新 HEAD 重建，前 3 次必做，其後在 60 秒內至多重試到第 20 次；`track commit` 也在命令內重試。無關分支的過期 ref 鎖不再使 CAS 拒絕第一次就失敗。
- **重試沿用守衛預驗證**：同一行程內變更內容與提交訊息相同、路徑全屬票務檔（`docs/work-logs/` 下的票檔、版本工作日誌、topic-assignments.txt）且前次結果乾淨時，不重跑內容守衛；其他情形照常重跑，守衛的拒絕條件不變。
- **鎖競爭退避加隨機量**：等待秒數乘上 0.5 至 1.5 的隨機係數，避免並行者同步重撞。
- **重試日誌加失敗類別**：`reason=` 之前多一欄 `class=cas|lock|other`。
- **worktree 文件**：`HEAD 被並行推進` 一列不再宣稱重試預算與 ticket skill 相同，預算本身不變。
- `complete` 與票面寫入命令的自動提交最終失敗時留下接手標記，由 Stop hook 依標記提交票檔與工作日誌行；`complete` 在此情況加印「尚未入庫」。
- Stop hook 排除的票檔中，status 為 completed 者改寫 stderr。
- **未完成票的合併阻擋訊息改指合併前驗收**：`worktree merge <票號>` 因票未完成而擋下時，訊息先列 `--pre-acceptance` 的寫法，再列 `ticket track complete` 並標明只適用非 worktree 派發且票已做完的情形。放行判定與結束碼不變。
- **adopt 不再遺失既有 sync-preserve.yaml 的項目**：改用與 sync-pull 相同的解析，inline flow 清單（`preserve: [a, b]`）可讀到；需要引號的項目寫回時加引號。檔案解析不了（`preserve` 不是清單、含非字串項目、YAML 語法錯誤、缺 `preserve` 鍵、非 UTF-8、讀取失敗）時，在安裝框架檔之前中止，結束碼 1，不改任何檔。改寫後項目後的行尾註解不保留。
- **error-pattern 配號在 git 失敗時輸出警告**：非 git 環境、git 逾時（10 秒）或執行失敗時，stderr 與日誌各記一則「鎖不跨 worktree」警告；取 common dir 不再依賴 git 2.31 的 `--path-format`，舊版 git 也能共用鎖。git 正常時配號結果不變。
- `ticket track dispatch-check --release` 不再拒絕綁票條目：本 session、非 isolation=worktree、回合已結束即可釋放。新增 `--release-ticket <ticket_id>` 一次釋放該票的條目；宣告檔案有未提交變更時列出 `[WARN]`。
- 主線程編輯守衛的「檔案正在被代理人處理」提醒，不再計入回合已結束的派發條目。
- `claim --as`：進行中的票由最近一筆派發指名的代理人接手 `who.current`；派發日誌新增 `對象=<代理人>` 欄。
- **hook 逾時與代理人內的 hook 失敗會轉告模型**：轉告 hook 增收逾時紀錄（`hook_cancelled` 且 `timedOut`），主 session 另讀代理人 transcript；`ticket track hook-liveness` 以 uuid 去重並分列逾時筆數。
- 〈送閘做法〉的示範命令改為保留並轉出 merge 的結束碼，背景任務通知的結束碼與輸出檔末行的 `rc=` 相同；舊寫法的任務通知結束碼恆為 0。
- **寫入守衛不再把只讀命令中的受限路徑當成寫入目標**：python 寫入目標不明時，路徑線索只取該陳述、同一管線與它用到的變數值，並排除只用於比較、比對、列印的字串。`ticket`、`doc`、`echo`、`printf`、`grep`、`rg` 與列舉的唯讀 `git`、`gh` 子命令，引數含 python 字樣不再被當成執行 python。子殼內的賦值在同一子殼內有效。
- **`multi_view_status` 接受清單項寫法**：`- multi_view_status: skipped` 不再被判為缺標註；gate、`complete` 警告與 `fix-multi-view-status` 共用同一定位，多行並存時以最後一行為準，code fence 與 HTML 註解內的行不計。
- **`fix-multi-view-status` 遇多行改寫最後一行**：不再要求 `--match`，其餘行印出「未改寫」。
- **非法值警告列出命中原文與修正命令**：仍不阻擋。
- **搬移 blocked 票時重算解鎖**：`ticket migrate` 搬移時，前驅皆已結案的 `blocked` 票改為 `pending`（`--dry-run` 一併列出），查不到前驅時維持 `blocked` 並印出票號。`ticket track audit-version` 新增檢查，列出前驅皆已結案仍為 `blocked` 的票，有命中時結束碼 1，`--fix` 不處理。
- **同一 ID 的多個檔逐檔比對**：上游狀態比對原本同一 pattern ID 只看第一個檔，其餘本地檔不會出現在摘要；現在逐檔分類，摘要會列出原本漏掉的檔。子目錄讀不到時 stderr 印一行，不再無聲略過。
- SessionStart 的 sync 排除檢查與 todo 待處理通報，讀取或掃描失敗時改以 stderr 與 additionalContext 說明「這次沒有完成檢查」，不再與「沒有問題」同樣沉默；結束碼維持 0。
- `section_comment.py todo` 新增 `--rebuild-pending`：由擁有 issue 的待辦區段重建本機待處理登記檔，損毀檔保留為 `.corrupt`。
- **殘留檢查不再於 Windows 送出 Ctrl+C**：`start` 的殘留檢查查詢合併閘門快照的建立程序是否存活時，改用 `lib/slot_gate.py` 的查詢，不再呼叫 `os.kill(pid, 0)`（Windows 上等於 `CTRL_C_EVENT`）。POSIX 結果不變。`slot_gate` 載入不了時建立程序一律視為存活，快照不列為可清理，stderr 印一行原因。Windows 效果只以模擬驗證，實機未驗證。
- **凍結前核對表寫明落地於本版的 ANA 維持 open**：`version-progression.md` 5.24.0 在「寫明本版落地的 ANA」一列補上，這類 ANA 在凍結時不列為凍結條件。它要等落地子票全部終態才能 complete，要求它先完成會使凍結與 ANA 互相等待。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **全機 pkill 守衛放行不執行引數的命令**：語句以裸名稱 `git`、`gh`、`ticket`、`doc` 開頭時引數不再被擋（git 限唯讀與記錄類子命令清單、全域選項只認 `-C <路徑>`、`grep` 不帶 `-O`；gh 限 `issue`、`pr`、`search`、`api`、`release`、`run`、`label`）；包裝命令、環境變數賦值、帶路徑與 `sh -c` 內仍掃描；引號或反斜線改變語句切分（如引號內的 `;`）時整段仍掃描。`for` 迴圈字串清單中的字樣也放行，迴圈內以該變數為命令執行仍擋。
- **提交時提醒腳本內的全機終止命令**：`.sh`、`.bash`、`.zsh`、`.py` 的新增行含 `pkill` 或 `killall` 時提出警告，不阻擋；註解行與 `tests` 目錄除外。
- **根票自動選版沿用來源票版本**：帶 `--source-ticket` 時取來源票的現行版本；該版本已凍結或完成時取其溢出目標。
- **新功能歸最近的未凍結 minor**：不再跳過規劃中的 minor；新功能的凍結溢出與發版前移只取 patch 為 0 的後繼。只登記了 patch 後繼時目標改為 minor+1，須先登記該版本。
- **根票輸出選定版本與依據**：`[版本] 選定 <版本>（<依據>）`，取代原「建議版本」一行。
- **協調票免版本凍結檢查，未凍結版本帶 `--scope-blocker` 有警告**：`ticket create --coordination` 建到已凍結版本不再被擋（協調票不計入版本範圍）。版本未凍結而帶 `--scope-blocker` 時照常建票並提示這個阻擋只在發該版本時檢查（tarrragon/claude#55）。
- 合併閘門：磁碟寫滿、記憶體不足等環境失敗（沒有測試摘要，輸出含對應字樣或可用磁碟低於 1 GiB）改記「環境錯誤」，不再當成紅燈，定期全套件也不暫停該套件；中止的結束行加原因欄；紅燈與環境錯誤的理由加一行負載、可用磁碟與 swap。
- `batch-complete` 與 `close` 執行與單張 `complete` 相同的結案後處理：解鎖 blocked children 與 blockedBy 引用者（併入同一筆提交）、清除該票的派發紀錄。
- `dispatch-check` 新增 `--release-idle`：批次釋放本 session 沒有票號、回合已結束、非隔離派發的條目。
- 票務命令與 Stop hook 自動提交成功時，轉印 reference-transaction 守衛寫到 stderr 的提醒與「內部錯誤已放行」訊息（原本只有 `ticket track commit` 轉印）。
- **`worktree create` 以 git 狀態判定合併衝突**：併 main 衝突時列出衝突檔與 `git merge --abort`，不再印出空白的失敗訊息；併依賴分支失敗時改為停止並回傳結束碼 1（原為警告後回報成功）。「建立成功」改在兩種合併都成功後才印。合併逾時放寬為 120 秒，失敗後列出殘留的 HEAD、index 與分支鎖檔。
- 票務提交失敗的補救指令依成因區分：形似字檢查擋下時附核對說明與 `[skip homoglyph]`，其他內容守衛要求先修正內容；守衛與 CAS 失敗的多票寫入改為每票一條 `ticket track commit`；指令不再列出工作區與 HEAD 皆不存在的路徑。
- `migrate` 未入庫的來源票時只提交新檔，不再以結束碼 75 結束。
- CAS 失敗訊息不再引導手動完成；派發寫入票面的 Commit 規範新增鎖檔與 `update-ref` 禁令。
- `index.lock` 診斷條文與 system-misjudgment GW-1 判讀標準改為：代理人不刪鎖檔、停手回報，殘留由主線程清除。
- `worktree merge` 免跑測試但改到豁免清單外路徑時，改為排隊取得名額後寫入（仍不跑套件）。原本直接推進 main，合併閘門有持有者時被 reference-transaction 守衛中止。名額由其他重型命令或他 repo 的閘門持有時，這類合併也會等待。
- 定期全套件的執行中判定改以程序身分比對（pid 加程序開始時刻），同一程序仍存活時不再因超過 4 小時而另起一輪；無法取得開始時刻的環境沿用 4 小時上限。
- 一輪結束時只移除自己的執行中標記並寫回本輪結果；已有較新的一輪寫入時不寫回。
- 新出現的紅燈先在同一提交重跑一次，轉綠記為不穩定，不暫停合併。
- 定期全套件的套件結果行改用 `[定期全套件]` 前綴，含排隊時間的耗時不再影響名額預估。
- **ticket skill 的入口檔縮短**（ticket skill 2.58.4）：`SKILL.md` 的子命令路由表不再重列 `track-command.md` 的章節名，刪去 references 已有的細節，並補齊備妥命令一列的欄位。命令行為不變。
- `ticket create` 的 issue 查重移到取得配號鎖之前執行，各 session 建票只在配號與寫檔時互相等待；撞號換號共用同一次查重結果。
- commit 之後的同步提醒、可變計數提醒與 CHANGELOG 提醒，以及派發驗證的變更檔比對，改用同一個函式取得變更檔清單。合併 commit 不再取到空清單；派發驗證在 git 2.28 至 2.30 也取得到已提交的變更。
  已知限制：commit 含非 UTF-8 檔名時取檔失敗，上述提醒對該 commit 不判定（派發驗證略過該 commit 的檔）。
- `ticket create` 的重複偵測不再把 `--source-ticket` 指定的來源票列為重複。衍生票標題為來源票標題加編號時可直接建立，不需 `--allow-duplicate`。同一來源的其他衍生票、無關聯的相似票、`--discovered-during` 指定的票仍照常比對。
- **權限位提示不再把 staged 路徑放進命令列**：`commit-exec-bit-consistency-hook` 改由 `git diff --cached --raw` 取模式與物件 ID。路徑總長超過命令列上限、在子目錄提交、檔名以 `:(` 開頭時，原本沒有提示，現在有。staged 內容改為串流讀取、每筆只保留開頭，大檔不再整份留在記憶體。
- **全量 overlay 不再把只差換行的檔列為將覆蓋**：本地以 `core.autocrlf=true` 檢出（全部換行為 CRLF）、內容與上游相同的檔，不再列入將覆蓋清單，也不再因此要求確認；sync-preserve 列入的檔只差換行時不再提示有遠端更新。換行混用、含 NUL 的二進位檔、上游本身含 CR、大小不同且任一檔超過 1 MB 的檔仍視為不同。不在清單的檔仍由套用階段寫成上游內容，因此套用後工作區的該檔會變成 LF（autocrlf 下 git 不視為改動）；與該檔共用 hardlink 的其他路徑也會一併變成 LF。Windows 行為以位元組內容模擬驗證，實機未驗證。
- **閘門摘要只取總結行**：pytest 與 flutter 的摘要改為整行符合的總結行，名稱含 failed 的通過測試不再被當成失敗摘要。
- **紅燈結果行附失敗測試名稱**：最多列 3 個並寫總數。
- **不完整的總結行**：紅燈而沒有完整總結行時，結果行寫「無完整總結行」。環境錯誤判定沿用原有寬鬆樣式，結果類別與放行結果不變。
- **待回覆清單不再計入 Action 往返**：觸發 Action 的留言（`@claude` 開頭）與 Action 回覆另列則數，不算待回覆。
- **引述的回覆標記不再被當成自己的回覆**：最後一個非空行就是標記才算。
- **讀取失敗不再印成沒有待回覆**：任一 issue 讀不到時結束碼 3、stderr 列出 issue 號，其他 issue 照常列出；留言、作者、內容為 null 時不再以 traceback 結束。
- **重複的送件紀錄會提示**：同一 issue 號出現在不同票時列出兩張票號；stderr 前綴改為 `[teaching-sync]`。
- **主線程可寫專案外的 session 暫存區**：Write／Edit／NotebookEdit 與以絕對路徑的 Bash 寫入，目標位於系統暫存根下、父目錄含 `scratchpad` 目錄段且不屬任何 git repo 時放行（含 `.dart`）。pm-role、pm-role-details、skip-gate 條文同步。專案內的 `test/`、`lib/`、`*.dart` 限制不變。Windows 的暫存區位置未實測，不在所列暫存根時維持拒絕。以相對路徑（例如先 `cd` 進暫存區）寫 `.dart` 仍會被 Bash 守衛擋下。
- **presence 與 UC 編號守衛不再檢查專案外且不屬任何 checkout 的檔**：代理人在暫存區寫分析腳本不再被要求改用 i18n 設施，也不再收到 UC 編號提醒。專案內的檔、linked worktree 與其他 git repo 內的檔、連到專案內的 symlink 與多名稱（hardlink）的檔照常檢查；判定失敗時照常檢查並寫 warning 日誌。
- 保護分支守衛：`git -C` 或子殼 `cd` 的目標是變數，而該變數在同一命令內以字面值賦值一次且早於使用處時，改以賦值結果判定目標 repo，不再一律以「無法靜態解析」阻擋。展開值須是指向既有 git repo 的絕對路徑，其餘含變數的目標維持阻擋。
- **version-release-guard 只對實際執行的 git commit 判定版本推進**：版本字樣只在該次提交的引數（含提交訊息的 heredoc 正文）中比對，heredoc 腳本與 ticket CLI 引數內的文字不再觸發提醒；`git -C <路徑> commit` 改為會提醒。專案根沒有 `pubspec.yaml` 時不再警告該檔。
- **沒有 SIGALRM 的平台（Windows）上，只提示的 hook 逾時不再擋下操作**（tarrragon/claude#216）：分派器改依逾時那支的宣告計分（`fail_closed` 為 exit 2，其餘為 exit 1），尚未執行的 hook 改以子程序跑完再合併，守衛的理由照常回報。合併碼為 1 但有守衛以 JSON deny、block 或 ask 擋下時維持 exit 2。限制不變：逾時那支的 `finally` 不執行，它已印出的內容遺失。**Windows 實機未驗證**，僅在 macOS 以刪除 `signal.SIGALRM` 模擬。
- **hook import 煙霧測試改為 4 支並行載入**（tarrragon/claude#216）：`.claude/scripts/test-hook-imports.sh` 以固定 4 個並行載入 hook，結果依原清單順序印出，輸出文字與結束碼不變；沒有取得載入結果的 hook 列為「未執行，rc=127」。腳本需要 `xargs`。全部載入完才印結果，超過呼叫端時限時不會有部分輸出。單支超過 5 秒仍算通過，並行使單支變慢，Windows 上落入此類的 hook 可能增加。只在 macOS 量測過，Windows 實機未驗證。
- **送出訊息時的 12 支 hook 改由分派器以單一行程執行**：`UserPromptSubmit` 只剩一筆註冊（逾時 140 秒），原本的 12 支移到分派清單的同名分組，順序不變，每支上限 30 秒；分派器新增 `filelock` 依賴。針對的是 Windows 上 12 個行程同時啟動而全部逾時、提醒沒有送達的情況；**Windows 上的效果未實測**，耗時只在 macOS 量測。分派器本身啟動逾時仍可能發生。
- **`ticket track hook-liveness` 查得到 skill 內的 hook**：以檔名查詢時會找各 skill 的 hooks 目錄（多個同名時不擇一，列出候選），`HOOK_NAME` 由其他模組匯入時也能解析。
- **`--since` 接受時區**：`Z` 與 `+08:00` 等寫法換算為本地時間；晚於現在時在 stderr 警告，不再判定 hook 未觸發。
- **python-environment-guard 的未預期例外不再以結束碼 0 結束**：改為結束碼 1，stderr 與日誌留紀錄。
- **uv-tool-staleness-check 只產生一個日誌目錄**：日誌名稱與執行紀錄名稱一致。
- 防護類 hook 票的觸發驗證範本、閘門缺證據訊息與 `.claude/references/hook-system-operations.md` 增列行為不變重構的證據寫法：同一組輸入（至少含一個會觸發判定的輸入）跑修改前後版本、輸出相同，並附修改後版本的檔案路徑與 `git hash-object` 值。hook-logs 日誌行仍為必要，閘門判定不變。
- **hooks 測試在 linked worktree 內不再把日誌寫進主 checkout**：`isolate_hook_logs` 一併改寫共用狀態根的解析，移除 `HOOK_TEST_ISOLATION` 的測試在 linked worktree 內也寫到暫存目錄。合併閘門選中保護分支守衛測試時不再因洩漏哨兵紅燈。
- 結案檢查（必填章節、自檢結果、Phase 4 審查、spawn 一致性、multi_view_status、防護類 hook 證據）的章節擷取認得 code fence：fence 內的 `## ` 行不再截斷章節。共用定義在 `.claude/lib/markdown_sections.py`。
- **五個漏收的測試檔搬到所屬套件的 tests/ 目錄**：原位置不屬任何套件的收集範圍，測試不會被執行。branch-worktree-guardian 同時補上 dev 依賴群組，讓套件環境有 pytest。
- 票務提交成功但共用 index 同步失敗時留下待補標記，由下一次成功的票務提交或 Stop hook 重做同步。
- `ticket track complete` 與 `batch-complete` 結案時，於 stderr 列出仍有未提交修改（含未追蹤）的寫入宣告檔；只警告，結束碼與票的寫入不變。
- **合併提醒不再列出還原與清除命令**：已合併但有未提交內容的 worktree，提醒改為請非建立者停手回報。提醒掃描全部 worktree、不分持有者，照原本列出的命令操作會遺失其他 session 未提交的工作。遺失警告、保留變更的步驟與驗證段不變。
- hook 票的驗收範本不再對已有同義條目的類別重複追加（觸發驗證、載入確認、載入與執行確認、異常時放行、異常時阻擋）；第四條只看 how.strategy 是否有盤點表。
- `set-where` 移除 hook 路徑（或票型不適用）時撤回仍未填寫的範本條目並印出條數；已改寫的條目保留。
- `create`、`set-where` 與結案閘門共用 `requires_hook_evidence` 判定「要不要四項證據」，非 IMP 票經 `set-where` 不再被追加範本。
- `set-how` 以位置參數寫入格式不符的盤點表時，輸出與 `--strategy` 相同的警告。
- **巢狀子 repo 的實作票可以派發**：prompt 的絕對路徑全部位於同一個子 repo（在根 repo 目錄下、有自己的 `.git`）的非保護分支 linked worktree 時，不帶 isolation 的派發改為放行，票號先查子 repo 票庫。帶 isolation 時照舊放行並提示改為不帶 isolation。子 repo 主工作樹、保護分支、與根 repo 產品碼混合的目標仍擋下。子 repo 派發的目標須全部寫成該 worktree 內的絕對路徑：prompt 另含相對路徑、`~`、環境變數、`file://` 等寫法時擋下。
- 同一命令先寫票面再 `complete`：CLI 所在 checkout 含結案檢查時，acceptance-gate 與 phase4-decision 兩支 hook 改由 CLI 於執行當下判定，不再以寫入前的票面阻擋。結案命令帶 `--project`／`--directory` 或以路徑呼叫 `ticket` 時不交接。
- acceptance-gate 匯入收集器失敗時以非 0 結束，不再視為檢查通過。
- 單獨執行 `complete`：acceptance-gate 一次列出全部未滿足的阻擋項。
- **建票提交失敗時的補救指令逐行列出**：新票、被回填的來源票或父票各一行 `ticket track commit`，本次追加的主題對照併入新票那一行，新增的主題名另列一行；修正前只列新票，照抄執行後其餘檔案留在工作區未提交。
- **卡住判定測試不隨機器負載改變結果**：`test_merge_gate_hang.py` 的卡住判定測試改為從子程序第一塊輸出起算靜默；「主程序已結束」的測試改以活得比門檻久的孫程序加長門檻驗證。產品行為不變。
- **bash-edit-guard 的裸 cd 守衛對子代理人放寬**：子代理人（payload 帶 agent_id）以 `cd <dir> && <命令>`（單一、靜態目標的 cd 放第一個語句，之後只用 && 與管線）執行時不再被擋，也不再附提醒，因為子代理人的工作目錄不跨 Bash 呼叫延續。其餘形態維持擋下：整個呼叫只有 cd、以分號或換行等接後續命令、cd 目標含變數或命令替換或屬折返目標、出現 pushd 或 popd、任何巢狀深度有第二個 cd、eval 或 source、cd 之後接 git commit、命令無法切分語句、同一代理人的 cwd 與第一次不同、判定失敗。主線程照舊擋下；擋下理由與提醒改為說明主線程的 cd 會延續，不再提 chpwd。Bash 規則一同步寫明子代理人的適用方式。
- **presence 檢查不再攔框架 skill 內的 Dart 工具腳本**：Dart profile 略過 `.claude/skills/` 下的檔案（Python profile 原已略過）；其他位置的 `.dart` 判定不變。
- **Windows 可安裝 CLI**：`install-skill-clis.py` 在沒有 `os.O_NOFOLLOW` 的平台不再以 `AttributeError` 中止，ticket、worktree 等 CLI 的 shim 照常寫出（tarrragon/claude#222）。這類平台沒有「判定後目標被換成 symlink」的保護。
- **Windows 上逾時終止改為結束行程樹並回報逾時**（tarrragon/claude#223）：沒有 `os.killpg` 的平台，逾時原本拋 `AttributeError` 且子程序未終止；現在以 `taskkill /T /F` 結束行程樹（失敗時退回只終止直接子行程）後回報逾時。該路徑沒有寬限期，git 可能留下 `index.lock`。有 `os.killpg` 的平台行為不變。
- **Windows 首次啟動兩支 SessionStart hook 不再以結束碼 49 失敗**（tarrragon/claude#224）：agent-definition-standard-check-hook 與 hook-liveness-summary-hook 改以 `uv run --quiet` 啟動，輸出與判定不變。python-environment-guard 改以 `uv python find --system` 找解譯器，新建的 shim 不再指向 uv 快取內的暫時環境；既有指向快取的 shim 在快取清除後會自動重建。
- 合併閘門對只因匯入關係加選的 skill 套件與 scripts，子集為 0 檔時改跑直接匯入被改模組的測試檔；找不到耦合測試檔、套件自身有改動、hooks 套件或定期全套件補償缺席時仍跑全套件
- 票號不變而搬到後續版本目錄的票，看板與 `line_status` 原本讀不到狀態；現在找不到票號版號目錄的票檔時，再找協調票所在的版本目錄
- **sync-pull 失敗訊息**：關閉暫存 clone 的 auto gc 失敗時寫 stderr（原本沒有任何輸出）；pending base 讀取失敗且錯誤訊息含物件庫損壞特徵時，改判定為暫存 clone 損壞並附關閉 gc 的重跑方式（原本只建議確認網路）。其餘訊息、結束碼與中止行為不變。
- **版本回退警告改送模型**：`wrap-skill-yaml-consistency-hook` 偵測到版本低於 HEAD 時，警告改以 PreToolUse 的 `additionalContext` 輸出（原為 exit 0 加 stderr，模型看不到），仍不阻擋。同時移除未使用的匯入與 `pyyaml` 相依宣告。
- `ticket create` 在寫檔前輸出一份最相近既有票清單（最多 5 張，跨未完成版本），取代原本的同版本相似度警告與建票後的 where.files 重疊提示；`--dry-run` 輸出相同清單。
- 查重紀錄的 issue 命中行改以「- 僅列出：#N」開頭。
- bash-edit-guard：代理人以 `sed -i`、`perl -pi` 原地編輯 checkout 外或非受管路徑時不再提示改用 Edit；受管路徑、目標推不出來與主線程的提示、ticket md 的阻擋不變。

#### 收緊
- **守衛組訊息失敗時維持阻擋**：`pre-test-hook`、`bash-edit-guard`、`bash-git-add-broad-guard`、`global-pkill-guard` 判定為阻擋後，組訊息函式拋例外不再變成放行，改附固定理由，stderr 與 hook 日誌記「訊息組裝失敗」。新增 `lib.hook_io.build_text_or_fallback`；測試追蹤其餘尚未套用的阻擋型 hook，新增阻擋型 hook 須直接套用。
- 推送殘留守衛的 skill-sync push 判定改為合併比對與命令解析：名稱加引號的推送會照常檢查、多個推送各自檢查，`--force` 只認推送所在的敘述；唯一不檢查的情形是整條命令為單一且不含殼語法的 ticket 命令。
- **complete 檢查同名分支是否已合入 main**：本機分支 `feat/<票號>` 尚未合入 `main` 時，`ticket track complete`／`finish` 以結束碼 1 阻擋，`--force` 不旁路。要在合入前完成時加 `--unmerged-ok <理由>`，理由記入 hook-logs。沒有同名分支或已合入時行為不變；git 查詢失敗時印警告並放行。
- **`doc uc verify` 以 git 結構判定檔案所屬 checkout**：`.claude/worktrees/` 以外的同 repo linked worktree 改用自己的 `docs/app-use-cases.md`；以 worktree 為專案根時，主 checkout 的檔案改用主 checkout 的清單。worktree 的定義檔存在而沒有任何 UC 標題時以結束碼 2 中止（原本無聲改用主 checkout 的清單）；定義檔不存在時仍用主 checkout 的清單，並在 stderr 警告。
- **CHANGELOG 組裝檢查片段正文**：正文首個非空行不是 `- ` 開頭，或正文含專案票號的片段，`changelog-assemble` 以 1 結束並列出檔名，不寫任何檔。確需保留票號時以 `--allow-ticket-id <檔名>` 指名略過票號檢查。
- **送件拒收同標題**：`tarrragon/blog` 已有同標題的 issue（含已 close）時不送出，結束碼 1，訊息附 issue 號與回寫來源票的命令；確實要另開一則時改標題。
- **結束碼區分建立失敗**：清單讀不到、建標籤或建 issue 失敗改回 5；3 只代表 gh 不可用（未安裝、未登入、無網路）。
- **既有公開標籤不再改寫**：只建立不存在的標籤。
- **先回寫再查詢**：issue 建立後先回寫來源票，再查待回覆更正，查詢期間被中斷也留有紀錄。
- **送出前關卡補漏檢**：材料含 `@claude`（不分大小寫）、frontmatter 欄位仍是範本佔位字、或任一條主張缺身分欄位時拒送；frontmatter 未閉合改為指出原因，值外層成對引號不再進標籤。`node@20.1.0` 這類套件版本不再被當成 email 擋下；IPv4 主機改歸 user@host 類。
- **更正回覆的送出前關卡補漏檢**：回覆內容為空、核對來源解析後在 repo 外、`.md`／`.markdown`（不分大小寫）未附段名、段名不是標題全文時拒回覆；專案名判定改與送件相同，單一詞名稱或不在 git repo 時須指定 `--project-name`，指定後不再套用自動偵測到的單一詞。非 UTF-8 的來源檔改為印出原因；送出留言沒拿到結果時提示先查 issue 留言再重送。
- **校準檔欄位型別錯誤不再放行違規或拋例外**：`style_checker` 逐欄驗證型別，不合的欄位用預設值並在 stderr 指名；`exempt_markers` 寫成空清單 `[]` 代表停用豁免。校準檔已寫 `"exempt_markers": []` 的專案，升級後帶標記的行會開始被報；要維持原行為就刪掉該欄位。
- **寫入守衛以已知目錄判定組合出的寫入目標**：python 的 stdin、`-c`、同命令建立的腳本與 checkout 外的既有腳本，寫入目標只推得出目錄時（`os.path.join`、`Path` 分段、字串相加、f-string、`Path.cwd()`、迴圈常數、`glob`），以該目錄下的 `__unknown__.md` 判定；落在受限範圍者擋下，ticket 目錄由編輯守衛擋下。目標在 `tempfile` 目錄者不再因字串含受限路徑而被擋。正文巢狀過深時視同無法解析，不再拋例外。
- **framework-issue 拒絕空內容寫入、不再把已註冊旗標當關鍵字**：`update` 的內容檔、`init` 任一區段內容為空或只有空白時以 3 結束，不呼叫 GitHub（`init` 一則都不建立）。`--keywords`／`--dedup-keywords` 後接本 CLI 任一已註冊旗標時不再當成關鍵字搜尋，由 argparse 判定（`dedup` 後接 `todo` 的旗標以 2 結束）。
- 修正：同一 owner 的第二個區段寫入後，第一個區段的待裁列不再從本機登記檔消失；登記檔項目新增 `comment_id`，`schema_version` 不變。
- **framework-issue 在 Git Bash 下拒絕被改寫的參數（Windows 未驗證）**：參數以含 `git` 目錄的 Windows 路徑開頭（以 `/` 開頭的文字被 Git Bash 改寫後的形狀）時，CLI 以 1 結束、不呼叫 `gh`。`--content-file`、`--sections-file`、`--todolist`、`--state` 的值不比對；沒有 `MSYSTEM` 的環境不受影響。文字本身就以這類路徑開頭時，在命令前加 `MSYS_NO_PATHCONV=1` 重跑。成因與缺口見 `.claude/scripts/WINDOWS-NOTES.md`（tarrragon/claude#184）。
- **where 的錯誤輸入改為拒絕**：`set-where` 的位置參數含 `/` 或副檔名而無法判定為路徑清單、或是路徑清單又另給 `--files` 而沒有 `--layer` 時，結束碼 1 且票檔不寫，提示改用 `--files` 或 `--layer`。`set-where` 與 `create --where-files` 以直線分隔時拒絕，並附改用逗號的命令。原本以位置參數寫入含 `/` 的層級描述（例如 `Presentation/UI`）改用 `--layer`。`Node.js`、`.claude` 這類以副檔名樣式結尾的層級名稱以位置參數給時同樣會被擋，改用 `--layer`（tarrragon/claude#55）。
- `ticket track append-log` 的位置參數內容為空或僅空白時拒絕寫入（結束碼 1，原為 0）。
- `ticket track commit` 的 `-m` 任一段為空或僅空白時拒絕提交（結束碼 1）；給多個 `-m` 時各段以一個空行相接，不再只留最後一段。
- **domain import 檢查改用專案自己的套件名**：套件名取自 `pubspec.yaml` 的 `name:`。套件名不是原寫死值的專案，`lib/domain/` 新增 import 自家 data、presentation、core/ui 的行會在提交時被擋。
- **已在版本庫內的存量行不擋**：改為每次提交輸出一行提醒（命中行數與第一筆位置）；取不到新增行的那一次提交（非 git 目錄、git 失敗）則全部擋下。
- **讀不到套件名時這三條不檢查**：輸出一行提醒說明。
- **套件名等於原寫死值的專案**：這三條由全量掃描改為只看新增行。
- 定期全套件對宣告 `changed_files` 的套件，改以該套件自己的綠燈基準計算改動範圍；沒有綠燈基準或基準算不出差異時檢查範圍內全部檔案。上一輪紅燈、未判定或未執行後，下一輪不再因沒有新改動而免跑並解除暫停。未宣告 `changed_files` 的套件與合併閘門不受影響。
- **`mark-prepared` 核對移除或改名符號的引用檔**：核對紀錄新增 `移除｜<符號>`（可多行）與 `移除｜無`。每個符號在基準 commit 的程式與設定檔查引用，有檔案未列入 `where.files`（含 `::read`）、符號查無、或 git 查詢失敗時拒絕標記。符號只寫名稱，含空白或括號即拒絕。缺移除行不拒絕，`how.strategy` 提到刪除、移除、改名時印提示。已標記的票不受影響。
- **`ticket track conflicts --for`／`--among` 對未比對的票不再印無衝突**：指名的票不受版本範圍限制，依票檔載入。查無此票、票檔讀取失敗或狀態不是 pending／in_progress 時，stderr 指名並以結束碼 2 結束（原為 0），json 帶 `unresolved`。全量模式不變。〈開線與分線〉改以 `ticket track runqueue --format=dag` 與 `ticket track conflicts --among` 產生前驅與同檔關係。
- 合併閘門與定期全套件改以類別欄位傳遞套件結果，不再由理由文字反推。結束碼 125 只有在名額閘門放棄等待時算未執行；套件命令自己以 125 結束改判紅燈（定期全套件會暫停該套件並留輸出旁置檔），生成產物命令自己以 125 結束改判中止（缺生成產物）。紅燈理由寫實際範圍（子集紅燈寫「測試子集紅燈（N 檔）」）。未執行不再清除同一分支的連續未判定次數。定期全套件狀態檔內某套件紀錄不是物件時，合併印 WARNING 後照常執行。
- 六支 PreToolUse 守衛放行時不再輸出決定（permissionDecision allow、decision approve／allow），改由平台權限流程判定：main-thread-edit-restriction、mcp-write-tool-on-text-file-guard、version-release-guard、worktree-base-distance-check、5w1h-compliance-check、git-index-lock-cleanup。守衛的執行錯誤同樣不輸出決定。deny 行為不變。
- 升級後可能新出現權限提示：settings 的 allow 規則未涵蓋的 Edit／Write／NotebookEdit、serena 寫入工具，以及命中版本字樣的 git commit。需要免提示的操作，請在自己的 settings 加 allow 規則。
- **寫入守衛擋下目標含 shell 變數的受限目錄寫入**：重導向、`cp`、`mv` 等的目標含未展開變數時，變數之前的已知目錄在受限範圍內即擋；目標以未知變數開頭再接 `.claude/` 時放行並警告。
- **迴圈、條件式、大括號內的 `git mv` 改為放行**：判定與寫在外面時相同；同位置的 `cp` 與重導向寫受限路徑仍擋。
- **代理人以 Bash 寫受管文件改為擋下**：代理人（hook 輸入帶 `agent_id`）以重導向、`sed -i`、`cp`、`mv`、`rm`、python 等寫 `docs/**`、`CLAUDE.md`、`CHANGELOG.md` 時，`bash-edit-guard` 由警告改為 deny；改用 Edit／Write，搬移用 `git mv`，刪除用 `git rm`。主線程維持只警告。
- **complete 在 CLI 內執行全部阻擋檢查並一次列出**：`ticket track complete`／`finish`／`batch-complete` 原本只由 PreToolUse hook 執行的檢查（防護類 hook 票必含項、協調票用戶待辦、ANA／DOC spawn 落地、Phase 4 審查證據、實驗器材殘留、技術債務未附票號）改由 CLI 也執行。任一未滿足即結束碼 1、票不變，並連同同名分支合入、驗收、必填章節與自檢、未完成 children 一次列出。腳本呼叫、同鏈串接與批次不再略過。
- **close --reason goal_achieved 的曾開工 IMP 票須有 Phase 4 審查證據**：`started_at` 非空且缺證據時結束碼 1；未開工的票與其他 reason 不變。
- **判定行記錄旁路旗標與未執行**：`ticket-complete-gate` 判定行末尾加 `bypass=`；收集器整體沒有執行（套件匯入失敗或票檔讀不到，放行）時加 `collector=not_run`，無其他未滿足項時 `result=not_run`。
- **ANA spawned 確認移到全部檢查通過之後**。
- **誤擋量測**：受檢 457 張（v3.9 至 v3.11 已完成票），命中 14 張，現行 hook 單獨執行時也全部擋下，誤擋 0 張。
- **主 checkout 禁止直接編輯與提交的範圍擴及 skills 的 `.py`**：原本只涵蓋 `.claude/lib`、`.claude/hooks`，現在 `.claude/skills` 的 `.py` 也要在 linked worktree 內修改並經合併閘門合入；合併 commit 與只改版號欄位（含 `.claude/skills/` 下的 `__init__.py` 的 `__version__`）的 commit 照舊放行，`SKILL.md` 等非 `.py` 檔不受影響。
- **consumer 的 sync-pull 收尾**：delta 只含 skills 的 `.py` 時，在 main 提交要用 `sync-claude-pull.py --commit-delta`。
- **認領拒絕目錄級寫入宣告**：`ticket track claim` 與 `batch-claim` 對 `where.files` 的目錄級寫入宣告拒絕認領，判定與 `dispatch` 相同；`dispatch` 被擋時不再寫派發日誌。處置：改列精確檔案，或在目錄後加 `::read`。
- `ticket track append-log --replace` 會移除有內容的人寫 H3 子節時，結束碼 1、列出子節且不寫入；加 `--confirm-drop <理由>` 才寫入。
- `ticket track set-how`（位置參數與 `--strategy`）會刪除進行中票的既有句子時，同樣要求 `--confirm-drop <理由>`。
- 確認刪除時，理由與被刪項目記入票面 Problem Analysis〈契約變更紀錄〉，並寫一行到 `hook-logs/ticket-overwrite/ticket-overwrite.jsonl`。
- `create --blocked-by` 與 `track set-blocked-by` 拒絕依賴自己的祖先票（`BLOCKED_BY_ANCESTOR`）；循環檢查把父票等未完成子票的關係一併納入。
- `set-blocked-by` 覆寫與 `--remove` 列出被移除的項目；寫入後會清空既有依賴時須加 `--confirm-empty`，否則拒絕寫入。
- 合併閘門擋下新增或修改而不屬任何套件收集範圍的 `.claude/` 測試檔：判紅並列出檔名，不跑套件。`.claude/hooks/archived/` 與專案宣告套件範圍內的檔除外。
- **commit 以分號或換行接 push 會被擋下**：`bare-commit-guard-hook.py` 對同一個 Bash 呼叫內 `git commit` 之後以分號或換行接 `git push` 回結束碼 2，主線程與代理人都適用。改用 `&&`，或分成兩個 Bash 呼叫、讀過提交的結束碼再推送。Bash 規則三同步改為允許 `git commit && git push`。
- **已知殘留**：提交接管線再以 `&&` 接推送（`git commit -m x | tail -3 && git push`）不會擋；管線的結束碼取自最後一個命令，提交失敗仍會推送。
- **選項空間閘門補四項觸發特徵**：時程與納入與否的選項、轉述他方的選項、票面或規格寫死的選項集、含數字門檻的選項（附量測來源，沒有就寫「無量測依據」），列出前先跑 WRAP W 階段；`askuserquestion-rules` 同步。多線協作中交主控裁定的選項要標明是否已跑 W 階段，沒有標明的由主控提問前先跑（`parallel-dispatch`〈分線時線的義務（強制）〉第 13 條）。

#### 新增
- **暫存檔與交付產物的存放位置**：派發範本新增約束句（自用排查檔放 session 暫存區或 `scratch/`、交付產物存到 worktree 以外、數值與結論寫進票面）；worktree 的參考文件寫明 gitignored 檔在合併、cleanup 與自動移除時的去留；`.gitignore` 必要條目新增 `/scratch/`，尚未補上的專案在 SessionStart 檢查與 `project-init onboard` 會多一則缺漏提示；Bash 寫入守衛的拒絕訊息補上排查檔的放置位置，放行與阻擋判定不變。
- **completed 票可退回 in_progress**：`ticket track restore <id> --reason <理由>` 除 closed 票外也接受 completed 票，用於 complete 之後合併失敗或誤結案。清除 `completed_at`，body 的 Completion Time 與 Review Status 改回待填值，工作日誌追加還原行並與票檔同一個提交；`blockedBy` 含本票且仍可執行的票會列出提示。
- **hook 設計參考補命令意圖、開工前探針與搜尋工具平台前提**：`hook-architect-technical-reference.md` 新增〈命令意圖以 token 判定〉與〈開工前探針〉，可見性對照表補 PermissionDenied 一列與 PreToolUse 結束碼搭配 deny JSON 的實測；`hook-governance.md`、`agent-authoring-guide.md`、`agent-template.md` 寫明 macOS、Linux、WSL 預設沒有 Grep、Glob。
- **IMP 票結案時提示審查者身份**：Solution 沒有 `審查者：<名稱>` 行，或名稱只有執行者本人時，`complete`／`finish`／`batch-complete` 與 acceptance-gate 清單第 9 項輸出警告，不阻擋、結束碼不變。
- **`batch-complete` 補上執行期警告**：通過阻擋檢查的票與單張 `complete` 輸出同一組警告（含 ANA `multi_view_status`）。
- **實作票備妥標準加入實跑與使用端盤點**：`.claude/references/implementation-ticket-readiness.md` 1.4.0 要求，票面指定的判定函式、命令與重現手法都要以真實輸入實跑過，重現手法要連同修法確認修正前紅、修正後綠；刪除或改變符號、共用輸出、沿用的訊息時，列出全部使用端與產生處。核對項代號不變。`task-splitting.md` 補一項：讀取端與寫入端拆成兩張票時，有先後依賴的以 `blockedBy` 排序並寫明中間狀態不會壞的理由，沒有的同時派發或併為一張。
- **交給用戶決定的事項要單獨讀得懂**：`multi-session-orchestration` 1.32.0 在 `references/line-continuity.md` §2〈用戶待辦〉規定，要用戶決定的內容交出前先查證現況。待辦行、沒有待辦行的回覆與發版總結、當場提問，都要寫齊問的是什麼、選項、主控建議、不處理的後果；已有待辦行時，回覆寫一句看得懂的問句加上鍵。重述未結清的待辦前，先依表列的來源查它是否已經完成。
- **直接寫入公開 blog issue 的守衛**：不經 teaching-sync 腳本而對 `tarrragon/blog` 開 issue（`gh issue create`、`gh api` POST、GitHub MCP）時 deny 並指向 `submit`；留言、編輯、label 與 graphql mutation 回 ask。ask 在 auto 模式 headless 下命令不執行；互動模式是否顯示提示未實測。session 自己的專案為 `tarrragon/blog` 時不介入（deny 與 ask 都不輸出）。射程外路徑見 teaching-sync SKILL.md〈直接寫入守衛與射程〉。
- `worktree cleanup` 新增 `--merged`（批次清除可清的 worktree 與分支）與 `<票號> --if-removable`（可清就清，否則印理由並以 0 結束）。可清條件：票 completed 或 closed、工作區乾淨、分支有自己的提交且已併入 main、沒有他人的鎖與指向它的派發、同票沒有回合未結束的派發、呼叫者不在其中、不是主 checkout。
- 行為收緊：無參數掃描的「建議清理」改用上述條件，通過三層閘門但不可清者列於「需注意」且不給清理指令。
- 刪分支撞到鎖檔時重試並指出鎖；已併入 main 的分支刪除失敗不再建議 `git branch -D`。
- **結案後自動清理已交付的 worktree**：`ticket track complete`／`finish`／`batch-complete` 在票面提交成功後，移除該票可清的 `feat/<票號>` worktree 與分支（判定沿用 `worktree cleanup --if-removable`）；不可清時印理由。票面提交失敗、`--no-stage` 與 `close` 只印出仍存在的 worktree 路徑。清理失敗不改變結案結果與結束碼。派發紀錄改在清理判定之後清除。票已 completed 而重跑 `complete` 時會清掉該票殘留的派發紀錄。`.gitignore` 排除的檔案（例如 `.env`、`scratch/`）不擋清理，會隨 worktree 一起刪除且不列出；不想自動清理時，結案前以 `git worktree lock <路徑>` 鎖住該 worktree，或把要留的檔案移到 worktree 以外。
- **輸入類別盤點表的填表順序與新類別**：`multi-session-orchestration` 1.32.0 的 `references/behavior-change-checkpoints.md` §6 重寫。盤點表改為先實測票面情境、再列程式分支；情境在本地 main 與分支各執行一次，情境列寫預期、改前觀測與觀測到的狀態，輸入類別列的結果只填固定值；最低輸入類別加入依賴匯入失敗、初始或退化狀態；拒絕條件會掃描專案檔案時，要以下游專案資料核對；結果有改變的列要寫出原結果觸發的後續控制；審查者須自備至少一組表外輸入並實跑。
- **阻擋型守衛的匯入規則**：`.claude/references/hook-system-operations.md` 寫明 import 期失敗時守衛不會阻擋。提示、統計等輔助功能的依賴改在該功能的 try 內匯入，主判定的依賴維持檔頭匯入。
- **error-pattern IMP-LLM-023**：守衛 hook 在模組層匯入附加功能的依賴，匯入失敗時整支守衛以非阻擋的結束碼結束，原有阻擋一起失效。
- **備妥波的派發方式**：`.claude/references/implementation-ticket-readiness.md` 1.5.0 寫明，備妥波的讀者代理人不帶 isolation、首行不需宣告，在主 checkout 只經 ticket CLI 改票面。每批掛在一張只列 `docs/` 的紀錄票下，prompt 只引用紀錄票，受核的票號與產品程式路徑寫在紀錄票，並派實作名單以外的代理人；否則受核票含產品程式路徑時，派發可能被守衛擋下。
- **版本檢討核對前次問題是否再發生**：`version-retrospective.md` 新增〈Step 2 補充：前次問題的再發核對〉。新實例寫進既有票的 Problem Analysis；原票已完成而仍再發生者寫明原修法為何沒擋住並建後續票。改善項不設數量上限、不保留名額，連續兩次再發生而未執行者交用戶裁定。Step 4 改為先併入既有票，沒有既有票才建票。
- **發版時一次取號**：變更片段可用 `skill:`／`skill-level:` 行標明影響的 skill，`changelog-assemble` 在發版時為每個被標明的 skill 進一號、寫 CHANGELOG 首條、同步全部版號住址；執行期不再改版號檔。組裝命令新增必填參數 `--since <上一版發版 tag>`，改過而未標明的 skill 會讓組裝以 1 結束並列名。
- **合併閘門拆出五個模組**：`merge_gate.py` 的共用底層、合併快照、套件結果、狀態檔比對、定期全套件分別搬到 `gate_common.py`、`gate_snapshot.py`、`gate_result.py`、`gate_state.py`、`gate_periodic.py`。行為不變，原名稱仍可經 `merge_gate` 取用，CLI 入口仍是 `merge_gate.py`。
- 在保護分支直接提交（不含合併 commit）且內容落在某些測試套件範圍時，commit 前提示會影響哪些套件；放行結果不變。
- `merge_gate.py` 新增只讀子命令 `suites`：自 stdin 讀改動路徑，印出會選中的套件。
- **收入 flutter-device-verification skill**：自發佈庫 `tarrragon/claude-skills` 收入（上游版本 2.3.0）。在 Android 實機與 iOS 模擬器上操作 Flutter APP 並截圖驗證畫面，另含 profile mode 效能量測與相機掃描的實機驗證，附 `drive.dart`、`drive.sh`、`montage.sh` 三支腳本。
- 定期全套件對改動未觸及的套件沿用先前的綠燈結果（含合併閘門跑全套件的綠燈），每 2 輪強制全部實跑一次；暫停中、未判定、未執行、不穩定的套件一律實跑
- 定期全套件把 hooks、scripts、skill:ticket、skill:worktree 依測試檔分成 4 段，每段各取一次名額；有合併排隊時下一段讓位，單段最多 900 秒後排入佇列。段紅燈以整套重跑確認。
- 看板每條線的標題改標結論狀態（待開線・請開 session、已收線・請關閉、已收線、等你、等主控、停擺、佇列做完・待收線、進行中），取代 session 的 busy、idle；已收線而 session 仍存活的線與已排定未開的線會顯示
- 看板頂端新增摘要行，列出要開、要關的 session 數、等你的線數與其他待辦件數；`line_status` 輸出同一份結論狀態與摘要行
- 用戶待辦鍵與線的對應寫入 `line-continuity.md`：`L<n>-開線`、`L<n>-關閉` 等；主控寫佇列行時保留本線已結案的票號
- **暫停中的套件在 session 啟動時提醒**：定期全套件紅燈而暫停合併的套件，在啟動時列出天數、定位、票號與原因，不必等合併被擋才發現；沒有暫停時不輸出。
- **測試規則 E2 補阻擋閘門與守衛的必測輸入**：阻擋閘門的測試須含「資料讀不到」與「查詢失敗」兩個該紅輸入，改造時盤點非例外的失敗出口；樣式比對守衛的測試須含中文緊鄰、前後綴、大小寫、分隔符變體，清單型判準每項至少一筆。
- **守衛擋下操作時附上同一則提醒**：PreToolUse 守衛以 deny JSON 或結束碼 2 擋下時，共用輸出層在理由或 stderr 之後附一則提醒（讀依據與替代做法、不換工具或寫法繞過、誤擋時先重現再以 `/wrap-decision` 比較修法）。判定與結束碼不變；放行、詢問、只提示、其他事件與 hook 自身故障的輸出不變。自組 deny JSON 或自行讀 stdin 的少數守衛未覆蓋。

### 遷移步驟

- **Windows，且從 3.10.0 以前的版本升級**：拉取仍執行舊腳本，系統層 `core.autocrlf=true` 時要用 3.10.1〈遷移步驟〉的命令，否則會出現大量假衝突。
- **Windows，且之前 `ticket`、`worktree` 等命令裝不起來**：拉取後重新啟動 Claude Code，SessionStart 會重新安裝。
- **`.gitignore` 補 `/scratch/`**：執行 `uv run --project .claude/skills/project-init project-init gitignore-entries`，把缺的條目加進專案根目錄的 `.gitignore`。
- **可能新出現權限提示**：守衛放行時不再代為核可 Edit、Write 等操作，改由平台的權限設定判定。需要免提示的操作，在自己的 settings 加 allow 規則。
- **結案前移出 worktree 內要保留的檔案**：`ticket track complete` 成功後會刪除該票已合併的 `feat/<票號>` worktree 與分支，含 `.env` 等被忽略的檔。要保留時先執行 `git worktree lock <路徑>`。
- **進行中的票**：
  - `where.files` 是目錄而沒有 `::read` 標記的票無法認領，改列精確檔案，或在目錄後加 `::read`。
  - 結案檢查改由 CLI 執行，腳本與批次結案不再略過。已開工的實作票要有 Phase 4 審查證據。分支還沒合入就要結案時，加 `--unmerged-ok <理由>`。
  - 依賴自己祖先票的 `blockedBy` 在下次寫入時會被拒絕，改掛到實際的前驅。
- **命令寫法**：`git commit` 之後以分號或換行接 `git push` 會被擋，改用 `&&`。代理人以 Bash 寫 `docs/**`、`CLAUDE.md`、`CHANGELOG.md` 會被擋，改用 Edit 或 Write。
- **改過框架 skill 的 `.py`**：改在 linked worktree 內修改並經合併閘門合入。sync-pull 帶來的這類變更以 `sync-claude-pull.py --commit-delta` 提交。
- **`.claude/` 內不屬任何套件的測試檔**：下次修改時合併閘門會判紅，搬到所屬套件的 `tests/` 目錄。
- **Flutter 專案**：`lib/domain/` 新增匯入自家 data、presentation、core/ui 的行，提交時會被擋；既有的行只提醒。
- **自訂寫作檢查校準檔含 `"exempt_markers": []`**：現在代表停用豁免，要維持原行為就刪掉該欄位。

### Known issues
- **守衛依賴的框架模組無法匯入時，守衛不擋**：五支阻擋型守衛在檔頭匯入 `lib` 以外的框架模組，該模組缺檔或損壞時，守衛以結束碼 1 結束，操作照常執行。畫面會出現 hook 錯誤，看到時先修好檔案再繼續。完整拉取本版不會發生。已建票，列入下一個 minor 的候選池。
- **票務提交新增檔案後，共用 index 可能缺該檔**：index 同步失敗又補同步時，`git status` 會把該檔同時列為已刪除與未追蹤，這時直接 `git commit` 會把它刪掉。看到這個狀態時，先 `git add <該檔>` 再提交。3.10.1 就有同樣行為。已建票，列入下一個 minor 的候選池。
- **結案後的自動清理會一併刪除 worktree 內被 `.gitignore` 排除的檔案**：`.env`、`scratch/` 等不會列出，刪除後無法還原。結案前先移出需要的檔案，或以 `git worktree lock <路徑>` 保留該 worktree。提示方式已建票，列入下一個 minor 的候選池。
- **Windows 項目尚未在實機驗證**：本版的 Windows 修正以移除平台介面或模擬方式在 macOS 驗證。遇到問題請在對應 issue 回報。
- **`.claude/` 未納入版控時，合併閘門不跑專案宣告的測試仍放行**（tarrragon/claude#220）：套件宣告 `.claude/project-integration/merge-gate.yaml` 從合併提交讀取，整個 `.claude/` 寫進 `.gitignore` 時讀不到。畫面只印「未找到專案宣告」，並警告改動路徑不對應任何全套件，沒有說明原因。3.10.1 就有同樣行為。避開方式：依 README〈首次安裝〉把 `.claude/` 納入版控；以 `git ls-files .claude/project-integration/merge-gate.yaml` 確認有輸出。已建票，列入下一個 minor 的候選池。
- **3.10.1 列出的五項，本版處理四項**：全量 overlay 列出只差換行的檔、權限位提示的兩個上限、測試命令自己以 125 結束的誤判、`test-hook-imports.sh` 在 Windows 逾時（待實測）。未處理的是 `--commit-delta` 會把已暫存的 `.claude/.sync-conflicts` 一起提交，請不要把該目錄加入暫存；已建票，列入下一個 minor 的候選池。3.10.0 的其餘已知問題不變。

## [3.10.1] - 2026-12-24

3.10.0 發版後回饋中承諾未達成的六項修補，主要是 Windows 上的 sync-pull 與提交檢查，另含合併閘門把「等不到測試名額」當成紅燈的誤判。五項在 macOS 以測試重現後修正，一項（主控台視窗）只能驗證旗標值；Windows 實機都還沒驗證，驗證步驟附在各 issue。

### 對 consumer 的影響

#### 修正
- **Windows 且系統層 `core.autocrlf=true` 時 sync-pull 不再產生假衝突**（tarrragon/claude#158）：暫存 clone 以 `core.autocrlf=false` 檢出。升級到本版的那一次拉取仍執行舊版腳本，要用 3.10.0〈Known issues〉的命令：`GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=false uv run ./.claude/scripts/sync-claude-pull.py`（寫法適用 Git Bash）。
- **`sync-claude-pull.py --commit-delta` 在 delta 已暫存時照常提交**（tarrragon/claude#168）：delta 全部 `git add` 後原本回報沒有 delta、結束碼 0 而未提交。
- **全量 overlay 確認讀到 EOF 時改回結束碼 10**：stdin 的 isatty() 為真但讀到 EOF（例如 Windows 將 /dev/null 對應到 NUL）時，原本當成回答 N 並以 1 結束，現在視為無法詢問，以 10 結束並指出 `--confirm-overlay`。在終端機按 Ctrl+D 也會得到 10；回答 N、直接 Enter 與 Ctrl+C 不變。（tarrragon/claude#131）
- **定期全套件在 Windows 啟動時的主控台視窗（已調整，待 Windows 實測）**：worktree skill 1.13.2 將背景啟動 `periodic-run` 的建立旗標由 `DETACHED_PROCESS` 改為 `CREATE_NO_WINDOW`，保留 `CREATE_NEW_PROCESS_GROUP`；POSIX 行為不變。尚未在 Windows 觀測效果。（tarrragon/claude#137）
- **權限位一致性提示不再逐檔啟動 git**：`commit-exec-bit-consistency-hook` 原本對每個 staged 檔各執行一次 `git show`，檔案多時在 Windows 超過 hook 逾時而擋下 `git commit`（tarrragon/claude#216）。改以一次 `git cat-file --batch` 讀取全部內容，git 子程序數不隨檔數增加；提示內容與判準不變，讀取失敗時寫日誌與 stderr 後放行。
- **合併閘門的名額等待逾時不再當成套件紅燈**（tarrragon/claude#212，worktree skill 1.13.1）：套件等不到本機名額（125，測試未執行）時，批次合併不對半、不拒絕任何成員；定期全套件不二分、不暫停、不推進綠燈基準、不解除既有暫停；沒跑到的套件在下一輪有結果前，觸及它的合併改跑全套件並提出警告。

#### 收緊
- **`--commit-delta` 遇到 `.claude/` 以外的暫存變更時一律先停手**：在任何改動前以結束碼 1 結束並列出路徑，先提交或取消暫存再重跑。原本有 delta 時會在合併階段失敗，並留下分支、worktree 與 stash；沒有 delta 時原本回 0，現在也回 1。

### 遷移步驟

- **Windows 且系統層 `core.autocrlf=true`**：升級到本版的這一次拉取仍執行舊腳本，要用下列命令，否則會出現大量假衝突（寫法適用 Git Bash）。之後的拉取不再需要。

  ```bash
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=false uv run ./.claude/scripts/sync-claude-pull.py
  ```

- 其他專案照常拉取，不需額外動作。

### Known issues

- **全量 overlay 的「將覆蓋」清單會列出只差換行的檔**：本地為 CRLF（`core.autocrlf=true`），且沒有基準點或基準點不可達時發生。不遺失資料，但真正的本地修改可能埋在清單裡，確認前後以 `git diff` 核對；非互動執行時可能以結束碼 10 停下等候確認。本版修正換行後才出現。已建票，列入下一個 minor 的候選池。
- **權限位一致性提示仍有兩個上限**：三次 git 呼叫各有 10 秒上限，合計可達 hook 的 30 秒，碰到時在 Windows 仍可能擋下提交；staged 檔很多時路徑清單會超過 Windows 的命令列長度，屆時沒有提示，但不擋提交。一次提交很大的檔案時，記憶體用量比前版高（實測 4 個 150MB 檔由約 556MB 增為約 1.5GB）。已建票，列入下一個 minor 的候選池。
- **宣告的測試命令自己以 125 結束時，會被當成等不到名額**：例如 `docker run` 失敗。定期全套件不判紅、不暫停；合併閘門仍不放行，之後觸及該套件的合併會跑全套件並警告。已建票，列入下一個 minor 的候選池。
- **`--commit-delta` 會把已暫存的 `.claude/.sync-conflicts` 一起提交**：發生在另有 delta 時，請不要把該目錄加入暫存。已建票，列入下一個 minor 的候選池。
- **3.10.0 列出的 Windows 項目**：sync-pull 假衝突、`/dev/null` 的結束碼、`--commit-delta` 誤報三項已修，主控台視窗已調整待實測。`test-hook-imports.sh` 在 Windows 逾時而顯示未驗證，尚未處理，已建票，列入下一個 minor 的候選池。3.10.0 的其餘已知問題不變。

## [3.10.0] - 2026-12-24

主題「教學回饋」與「票的完整度」：記錄經驗時一併判斷是否值得寫成教學材料；實作票有「備妥」狀態，派發前可用命令逐項核對；提交時的內容檢查擴到所有提交路徑，不再只看 `git commit` 命令；合併閘門能辨識測試卡住，並與紅燈分開處理。

### 對 consumer 的影響

#### 修正
- 讀內容的 git 呼叫改以 bytes 讀取：commit-stage-guard 與 git-ref-transaction-content-guard 遇到二進位或非 UTF-8 的檔案時，明確略過該檔內容檢查並寫 stderr `[Info] 略過內容檢查：二進位檔 <path>`，不再誤報 `[Error] git command failed`（tarrragon/claude#154）。
- git 子程序逾時或泛用例外的 stderr 訊息帶子命令與路徑。
- **Bash 寫入守衛會分析同一命令內建立的 python 腳本**：先以 `cat` 或 `tee` 的 heredoc 寫出腳本、再以 `python3` 執行時，`bash-write-boundary-guard` 與 `bash-edit-guard` 依腳本正文判定。腳本寫入受限路徑或 ticket md 會被擋（原本放行）；正文可證明不寫入引數路徑時，引數帶受限路徑不再誤擋。正文含刪除、外部命令、動態執行、未列入只讀清單的模組或目標不明的寫入，或建立與執行之間有其他可能改寫檔案的命令時，仍依引數判定。
- **python 腳本內容取不到時會警告**：腳本不存在、`cd` 位置不明或路徑含未賦值變數時，引數帶受限路徑仍會擋；不帶時 `bash-write-boundary-guard` 放行並提示無法確認寫入對象（原本沒有提示），`bash-edit-guard` 的判定不變。
- **`uv --directory <目錄> run python <相對腳本>` 以該目錄解析腳本**：兩支守衛依腳本內容判定，不再當成腳本不存在。
- 隔離派發收尾條文改為 PM 只執行 `ticket track complete <id> --as rosemary-project-manager`：who 交接由 complete 自動記錄，原執行者與交接時間記入 who.history，Executing Agent 保留實作者（parallel-dispatch、agent-dispatch-worktree、agent-definition-standard-details、parallel-dispatch-worktree-details、version-scope-convergence-methodology）。
- **合併閘門改 `.claude/lib/` 時只加選受影響的 skill 套件**：原本凡匯入任一 lib 模組的 skill 都進場，子集找不到對應測試時又退回全套件。現在只選提到被改模組名、經匯入用到它，或提到其匯入者檔名的 skill。影響範圍判斷不了時（子目錄內的檔、非 .py、`__init__.py`、已刪除的模組、被其他 lib 檔提到的模組、掃描時有檔讀不到）仍全選；定期全套件停用、有套件暫停中或暫停狀態讀不到時，以及定期全套件自身的二分定位與解除暫停判定，也一律全選。以動態組出的檔名載入、以 console script 執行他 skill 的 CLI、以 `-m <模組>` 執行腳本者判不到，由 main 定期全套件補償。`test_subset.py` 選中 0 檔時在 stderr 說明閘門會退回全套件（worktree skill 1.12.7）。
- **version-bootstrap 入口檔收回 5000 tokens 門檻內**：`SKILL.md` 由 5578 收斂到 4769 tokens（skill-body-size-check-hook 估算式）。Step 1、2.5、2.6、3、4.5、6 的命令、填寫項目與依賴編排逐字外移到新檔 `references/step-details.md`，原處留摘要與路由；Checkpoint 與判定表不動，行為無變更。version-bootstrap 1.10.1。
- **`ticket track runqueue` 依選票判準排序**：list、`--groups`、`--format=dag` 三種輸出改用 `.claude/pm-rules/work-selection-priority.md`〈選票：只讀欄位排序〉的次序，帶 `scope_blocker` 的票與擋住較多票的前置會排在前面。原本只依 priority、type、票號排序；type 不再影響次序，同 priority 的 ANA 不會固定排在 IMP 之前。以 `--wave`、`--topic` 篩選時，擋住的票數只計入篩選範圍內的票。
- **SessionStart 的 spawned 推進清單**：建議文字改為指向同一份選票判準。
- **合併閘門判紅後不再沿用同一輪的套件結果**：套件執行期間 `.claude/state` 有變動而判紅時，同一輪綠燈的套件不再記為已驗證，下一次檢查會重跑。原本批次合併對半定位時會沿用該紀錄，使污染狀態檔的票合入、無辜的票被退。沒有狀態變動時，沿用行為不變（worktree skill 1.12.4）。
- **`/compact` 後重申回應語言**：`session-context-guard-hook` 在 SessionStart 來源為 compact 時，注入一行語言約束，避免英文的壓縮摘要或外掛指示把回應帶成英文。其他啟動來源不注入，放行與阻擋結果不變。
- **`ticket track commit` 如實呈現事件層守衛的結果**：提交被 `reference-transaction` 守衛中止時，輸出守衛訊息原文與對應指引，不再歸為環境性失敗並引導重跑或手動 CAS；提交成功而守衛有提醒時，全文轉印到 stderr。放行結果與結束碼不變（ticket skill 2.55.9）。
- **`worktree merge` 印出事件層守衛的提醒**：合併成功而 `reference-transaction` 守衛有輸出時，全文印在合併結果內；原本被丟棄，執行者看不到。放行結果與結束碼不變（worktree skill 1.12.5）。
- **`worktree merge` 如實印出是否查過票，`--branch` 帶 `--ticket` 時比對 where.files**：以 `--pre-acceptance` 或 `--branch` 合併時沒有查票狀態，輸出原本仍寫「Ticket 狀態：checked」，現在寫「未查」與原因。`--branch` 帶 `--ticket` 時會多查一次該票，列出 where.files 以外的改動檔、宣告為唯讀卻被改動的檔，以及補登命令；查票失敗時印「未比對」警告。放行結果與結束碼不變（worktree skill 1.12.6）。
- **ticket track dispatch 的 normal 骨架依票面有無 Context Bundle 改寫指示句**：票面沒有 Context Bundle（章節不存在或全空白）時，「依 Context Bundle 執行流程。」改為「依票面 what、how.strategy 與 acceptance 執行流程；認領後票面若出現 Context Bundle，作為補充資料閱讀。」。判定與 dispatch-validate 的 Context Bundle 存在性檢查共用同一個函式，`--dry-run` 與正式派發一致。骨架行數、結束碼、stderr 不變；有 Context Bundle 的票與 review 骨架逐字不變。
- **dispatch-readiness 檢查 4、5、6 判準修正**（ticket 2.55.13）：比對前先去掉 hook 驗收模板的佔位文字。結束碼會改變的輸入類別：
  - 檢查 4：寫入集含程式檔而無測試路徑（0 改 1）；測試路徑只以 `::read` 列出（0 改 1）；寫入集全為文件而只有模板佔位命中測試關鍵詞（1 改 0）。
  - 檢查 5：從未存在的路徑一律為 info，不再依 acceptance 新建關鍵詞判定（無關鍵詞者 1 改 0）；曾受版控而現已不在的路徑一律 warn（有新建關鍵詞者 0 改 1）。
  - 檢查 6：提及既有受版控檔而未列入 where.files 由 fail 改 warn（2 改 1）；解析不到既有檔、或只出現在模板佔位內的字樣不再列出（2 改 0）。
  - 派發、提交、complete 的放行結果不變：dispatch 只記錄結束碼，不依其分支。
- **ticket dispatch-readiness 的閾值與檢查 7 的 ANA 分支不再產生結束碼 2**：閾值 1 軟上限改為大於 4 且只產生 warn；閾值 2 改計寫入集（`::read` 不計）且大於 5 為 warn；閾值 3 大於 5000 tokens 改 warn；檢查 7 的 ANA 沒有 `::write` 改 info，提示需要提交檔案時 `ticket track commit` 會拒絕。總結行改由 fail／warn 項目清單產生，不再輸出「建議拆 ticket 後重新派發」。結束碼 2 只留 IMP 沒有寫入宣告、寫入集含目錄級宣告、票不存在或無法解析三種輸入。
- `ticket track dispatch-validate` 調整規則級別，下列輸入的結束碼由非 0 改為 0：Context Bundle 章節不存在或為空（原 2）、Context Bundle 內容少於 50 字元（原 1）、where.files 含不存在的路徑（原 1，規則 3 移除，路徑存在性由 dispatch-readiness 檢查 5 單獨負責）、acceptance 少於 3 條（原 1）。規則 1、2、4a 改為資訊項，不計入結束碼。
- acceptance 含未填樣板（規則 4b，結束碼 2）與 UC 對齊問題（規則 5，結束碼 1）不變。缺 Context Bundle 且含未填樣板時，總結行只列規則 4b。
- `ticket track dispatch` 寫入派發日誌的 `validate=N` 數值會隨上述結束碼改變而改變。
- **派發前檢查的說明文件對齊現行行為**：`ticket track dispatch-readiness` 的結束碼 2 只代表照票執行會被下游拒絕（IMP 票沒有寫入宣告、寫入集含目錄）或票無法讀取，處置是修正 `where.files` 後重跑，不是拆票；閾值超標與其他檢查只會是結束碼 1，逐項覆核後可照常派發。`ticket track dispatch-validate` 的結束碼 2 只來自未填的 acceptance 樣板或票無法讀取，Context Bundle 不存在不再計入結束碼。
- **新增〈級別的進入條件〉**（`track-command-dispatch.md`）：寫明 FAIL、WARN、INFO 各自的條件；新增檢查預設為 INFO，要升級須附實際派發資料上的命中數與為真數。
- **`task-splitting.md` 派發前檢查清單**：原本要求結束碼為 0，改為結束碼不為 2，且結束碼 1 的各 WARN 項已覆核。
- **`/teaching-sync correct list` 漏列同帳號的更正留言**：實作端與 blog 端共用同一個 gh 帳號時，blog 端的新留言被當成自己的留言，回報 0 則。改以回覆標記判定：`correct reply` 發出的留言結尾附固定標記，`list` 列出最後一則帶標記的留言之後的全部留言。改版前發出的回覆不帶標記，會被列為待回覆，再以 `reply` 回覆一次即可。teaching-sync 3.1.0。
- **關票對象可以是搬到其他版本目錄的票**：`ticket track close --resolved-by` 與 `set-closed-by --value` 指向搬移後保留原 ID 的票時，原本回「closed_by 指向的 Ticket 不存在」。現在先查 ID 前綴的版本，查無再全域找票檔，並核對檔案能解析、檔內 id 相符。指向不存在的票仍拒絕；找到同名檔但讀不出內容或 id 不符、全域查找的模組載不進來時也拒絕，並在 stderr 說明原因。
- **run-with-timeout 的測試在機器忙碌時不再誤紅**：取得名額的操作超過 0.1 秒時，閘門會多印一行「取得名額，已等待」，使以 stderr 行數或全文比對的五個案例變紅，並讓 main 定期全套件紅燈。這些案例改為略過該提示行再比對，錯誤訊息跨多行或含 Traceback 時仍為紅。只改測試，產品行為不變。

#### 收緊
- **推送者角色只認 `CLAUDE.md` 第一行的標記**：`sync-push` 與 `/error-pattern add` 步驟 6b 改以第一行是否為 `<!-- claude-framework-role: master -->` 判定主控方，散文宣告不再決定角色（引述與條件句原本會讓 consumer 被判為主控方而放行推送）。主控方須在 `CLAUDE.md` 第一行加上標記，否則推送被拒並提示缺標記；consumer 不需動作。判定函式移到 `.claude/lib/framework_role.py`，可單獨執行查詢角色。
- **`sync-push` 被拒時的輸出**：拒絕說明改寫到 stderr，缺標記、讀不到 `CLAUDE.md`、一般 consumer 各有自己的處置指引；`--dry-run` 在非主控方改以結束碼 1 結束（原為 0）。
- **語法錯誤的 `settings.json` 在所有提交路徑都會被擋下**：原本只有 `git commit` 會檢查，`ticket track commit`、`worktree merge`、直接合併、rebase、cherry-pick 都能把壞檔寫進分支，之後全部 hook 不載入且沒有訊號。現在事件層守衛一併檢查，命中時中止寫入並列出錯誤的行列。刪除這個檔照常放行，0 位元組的空檔會被擋。檢查函式出錯或載入失敗時放行並印警告；git 讀不到檔案內容，或內容不是 UTF-8 時，會當成空檔而擋下。一次寫入多個新 commit（如 rebase）時逐一檢查，中間的 commit 帶壞檔也會被擋，即使後面已修好。沒有設定可以略過；被擋時修正內容再提交。專案設了 `core.hooksPath` 或沒有安裝事件層守衛時，這項檢查不執行。
- **把「汙／污」誤改成「汲」的提交，在所有單親提交路徑都會被擋下**：原本只有 `git commit` 會檢查，`ticket track commit` 與票務 CLI 的自動提交、rebase、cherry-pick、`git revert`、`git commit --amend` 都不判定，誤替換可以直接寫進分支。現在事件層守衛一併檢查，命中時中止寫入並列出檔名與該行。合併 commit 不判定，分支內已放行的替換不會在合併時再被擋。確屬有意的替換（含還原）時，在該 commit 的訊息加 `[skip homoglyph]`；revert 先執行 `git revert --no-commit`，再以 `git commit -m` 提交，amend 用 `git commit --amend -m`。標記須寫在提交訊息裡，只寫在命令其他位置不再足夠；在 Claude Code 內執行 `git commit` 時，標記也須出現在命令字面，因此用 `-m` 而不用 `-F`。同一行原本就同時有「汙」或「污」與「汲」時，改動該行也會命中，處理方式相同；票務 CLI 自動提交的訊息無法加標記，改用 `ticket track commit <票> -m "… [skip homoglyph]" <檔案>`。檢查函式出錯或載入失敗、讀不到提交訊息時放行並印警告。專案設了 `core.hooksPath` 或沒有安裝事件層守衛時，這項檢查不執行。
- **`ticket track commit` 提交 hook 檔或 `tracking_schema.py` 前，會做與 `git commit` 相同的檢查**：原本只有 `git commit` 命令會觸發，經 `ticket track commit` 可以把測試紅燈的 hook，或與程式不一致的 `tracking_schema.json` 提交進去。現在清單含 `.claude/hooks/` 直接子層的 `*.py` 時會跑對應的測試檔，紅燈或逾時就拒絕提交；清單含 `tracking_schema.py` 而磁碟上的 JSON 過期時也拒絕，並列出重產命令。這項比對的是磁碟內容：JSON 重產後須一併列入提交清單，漏列時不會被擋。擋下時結束碼 1，修正後重新提交，沒有略過用的旗標。沒有對應測試的 hook 檔照常提交並印提醒。hook 測試的判定無法執行時拒絕提交，schema 的預期內容無法計算時放行並印原因。跑測試最長 100 秒，呼叫端的逾時須大於此值。清單不含這兩類檔時行為不變；`worktree merge`、rebase、cherry-pick 不經這兩項檢查。
- **標記備妥前先過派發前置檢查**：`ticket track mark-prepared` 在核對紀錄通過後，另執行 `dispatch-validate` 與 `dispatch-readiness` 的檢查；有 fail 項而紀錄沒有對應的豁免行時拒絕標記，結束碼 1。先前這類票可以標記，例如 `where.files` 為空、只有 `::read`，或 acceptance 還是未填樣板。
  - 屬實的 fail 項改票面；確認為誤報時在紀錄加一行 `豁免｜<檢查項 id>｜<理由>`，被拒時的訊息會帶出整行格式。理由空白或仍是 `<…>` 佔位字、id 當次不是 fail 都會被拒；目錄級宣告不可豁免。warn、info 項不影響標記。
  - `--dry-run` 另列出全部非 pass 的檢查項；判定紀錄 `cli-prepared-decisions.jsonl` 多一個 `exempted` 欄位。
  - 只影響能否標記。派發、認領、提交與已標記的票不受影響。
- 合併前全套件閘門新增無輸出卡住判定：套件執行期間超過門檻沒有任何新輸出，即記錄程序快照並終止整個程序群組，名額立刻釋放，不再等滿 3600 秒總時長逾時（tarrragon/claude#205）。門檻預設只對已有足夠全套件樣本的套件啟用（300 秒），可用環境變數 `MERGE_GATE_SILENCE_SECONDS`（0 停用）或 `merge-gate.yaml` 的 `silence_seconds` 調整。
- 新增第三種結果「未判定」：無輸出卡住與總時長逾時都不是紅燈，不歸咎任何一張票。批次合併不對半、定期全套件不二分也不暫停、不推進綠燈基準；訊息附單獨重送指令（`MERGE_GATE_BATCH_MAX=1`，設 1 者不被別人的批次收入），同一分支連續兩次未判定時建議查該分支。定期全套件有套件連續未判定時，合併閘門印 WARNING、不收窄 lib 加選、該套件不跑子集。
- 套件輸出邊跑邊寫旁置檔，卡住、逾時與紅燈都保留（逾時過去沒有旁置檔，tarrragon/claude#141）；內建 pytest 套件加 `-v`，卡住時印出最後開始而未結束的測試。
- **ticket dispatch-readiness 新增檢查 8「目錄級寫入宣告」**：寫入集含結尾 `/` 的路徑或既有目錄時為 fail、結束碼 2，訊息提示改列精確路徑或加 `::read`；同一路徑加 `::read` 為 pass。判準與 `ticket track dispatch` 的硬擋同源，原本這類票 readiness 結束碼為 0 卻在派發時被擋。

#### 新增
- **`ticket track dispatch` 在 stderr 轉述前置檢查的 FAIL、WARN 項**：非 `--dry-run` 派發時，取 dispatch-readiness、dispatch-validate 的結構化檢查結果，未過的項目以 `[派發前檢查] <票號>：FAIL <n>、WARN <m>（完整輸出：<命令>）` 開頭，其後每項一行（FAIL 在前、WARN 在後），INFO 與通過項不轉述。stdout 骨架與派發結束碼不變，派發日誌的 `readiness=N validate=N` 改由同一份結果計算。行為變化：原本只針對檢查 4 的 `[WARNING] ...無測試路徑...` 警告改由轉述輸出（同一項只出現一次），`--dry-run` 不執行前置檢查，其 stderr 不再有該警告（ticket skill 2.55.19）。
- **派發驗證在目標票分析章節為 placeholder 時提示 PM**：`agent-dispatch-validation-hook` 對 prompt 第一個票號的 IMP 票，在分析章節（形態 T 讀 Test Results、其餘讀 Problem Analysis）仍為 placeholder 時，以 `additionalContext` 提示 PM 可在派發前先填；prompt 同時含「不要呼叫 ticket」「禁用 ticket CLI」等禁止代理人使用 ticket CLI 的字樣時，提示改為明示互斥，因為代理人第一次寫產品檔會被 `analysis-before-edit-checkpoint` 擋下，又無法以 ticket CLI 補寫。僅提示不阻擋，兩支 hook 的結束碼不變；判定失敗時放行並於 stderr 說明。placeholder 判定搬到 `ticket_system/lib/analysis_section.py`，與 checkpoint hook 共用。
- **`complete --as` PM 自動交接 who**：PM 以 `ticket track complete <id> --as rosemary-project-manager` 完成代理人持有的票時，`who.current` 自動改為 PM，原執行者與時間記入 `who.history`，Executing Agent 仍是實作者。收尾前不必再手動 `set-who`；手動做過也照舊可用。非 PM 的 `--as` 不符仍拒絕（ticket 2.57.1）。
- **派發 hook 類 IMP 票時，票面會寫入「結案前提」子節**：代理人多次把盤點表寫成段落或自訂欄位，或以 pytest 結果充當 hook 觸發的證據，到結案時才被擋下。現在 `ticket track dispatch` 對寫入集觸及 hooks 目錄的 IMP 票，在 Problem Analysis 下寫入盤點表的三欄欄名與一列範例，以及 Test Results 要附的證據形式。範例表照抄即符合結案閘門的格式。重複派發只保留一份，`--dry-run` 不寫入；派發骨架的文字與行數不變，結案閘門的判定也不變。
- **ticket track dispatch 新增 `--closing {complete,report}` 收尾模式旗標**：`report` 讓 normal 骨架的收尾句止於 commit 並回報 PM、不含 `ticket track complete`，供須合併後才 complete 的票使用，免去派發時手改骨架。未帶旗標時骨架、stdout、stderr、結束碼與票面寫入逐字不變；`--closing complete --isolation worktree` 以結束碼 1 拒絕，且在寫票面之前判定；`--kind review` 不受影響。
- **error-pattern PC-LLM-060**：合併閘門的執行環境與執行者的本地測試環境，在路徑解析、環境變數、機器共用狀態三個維度不同，本地全綠不能預測閘門結果。附閘門紅燈而本地綠燈時的對齊步驟與四項預防措施。
- 新增 `ticket track rename <舊號> <新號>`：只換序號的改號。連帶改子孫票號，改寫 children、parent_id、blockedBy、spawned_tickets、source_ticket、relatedTo、closed_by 的引用，舊號記入 previous_ids；in_progress 或已有 feat 分支的票拒絕；內文、discovered_during、chain 的舊號只報告不改寫；`--dry-run` 只列出預計改動。
- **派發收尾的紅燈對照義務**：修正既有行為錯誤，或新增、修改守衛類的 IMP 票，自檢結果須附一則實跑紀錄：只還原產品檔時正向對照轉紅，恢復後全綠。條文在 `agent-dispatch-closeout.md`〈4. Solution 自檢結果子章節義務〉。
- **落地票引用 ANA 結論原文**：`.claude/pm-rules/ticket-lifecycle.md`〈ANA Ticket 落地下游血緣選擇（強制）〉新增子節。同一張 ANA 建出多張落地票時，各票的 `how.strategy` 與 `acceptance` 引用 ANA 結論或規則檔的原文並附節名，不各自轉述；結論要修訂時只改 ANA 那一處。
- **三個生效層的對照條文**：`.claude/references/rule-enforcement-binding-points.md` 新增〈本框架的三個生效層〉，列出工具事件層、入口命令層、事件層各自的觸發條件、生效對象與載體，並寫明新增內容檢查的預設落點、前移到事件層的條件、事件層的成本，以及兩項限制：專案設了 `core.hooksPath` 時事件層不生效，以 `git merge` 直接寫入保護分支時不經過入口檢查。
- **派發範本新增兩句收尾約束**：formatter 只處理本票修改的檔、不重排既有行；提交後確認該 worktree 沒有未提交的修改。formatter 改到範圍外的檔會使提交或合併被擋下，範圍內的整檔重排則沒有檢查，因此在派發時先寫明。只改文件，CLI 與 hook 的判定不變。
- **`lib/domain/` 新增違反方向的 import 時，不經 `git commit` 命令的提交路徑也會印警告**：原本只有 `git commit` 與 `git merge` 命令會檢查，`ticket track commit`、`worktree merge`、rebase、cherry-pick、非快轉的 pull 帶入違規時沒有任何提示。現在事件層守衛會列出檔名與新增的 import 行，只提醒、不阻擋；既有的違規行沒有被這次提交新增時不輸出，把含違規的檔改名或搬進 `lib/domain/` 而該行未變時也不輸出。同一次提交另有檢查擋下時，只印阻擋訊息，警告在修正後重新提交時才會出現。`git commit` 與 `git merge` 命令維持原本的阻擋。檢查函式出錯或載入失敗時放行並印警告；讀不到提交訊息時不執行這項檢查。專案設了 `core.hooksPath` 或沒有安裝事件層守衛時，這項檢查不執行。
- **備妥核對紀錄模組**：ticket skill 新增 `lib/prepared_record.py`，解析實作票的核對紀錄、驗證前置條件（核對項齊備、既有寫入檔的錨點存在於基準 commit、新建與聚合檔宣告、拒絕目錄宣告），並計算票面指紋。不存在且未宣告新建的路徑會附上 repo 內的同名檔。模組尚無呼叫端，不改變任何命令的行為。
- **備妥狀態的判定函式**：ticket skill 新增 `lib/prepared_state.py`，由票面與主線的 HEAD 算出實作票的備妥狀態。寫入檔在核對後有內容差異時為「有變動」；票面被修改、錨點消失、宣告新建的路徑已存在、依賴在核對後完成時為「過期」。git 執行失敗時回報「無法判定」，不當成備妥。模組尚無呼叫端，不改變任何命令的行為。
- **標記備妥的命令**：新增 `ticket track mark-prepared <id> --as <核對者> --at-commit <sha> --record "<多行紀錄>"`。逐項驗證 pending 實作票的核對紀錄，全部通過才寫入基準 commit、票面指紋與〈備妥核對〉子節，並自動提交一次；任一項未過即不寫票、結束碼 1，一次列出全部未過的項目。`--dry-run` 只驗證不寫入，`--clear` 移除狀態。每次嘗試都寫一筆到 hook 日誌目錄的 `cli-prepared-decisions.jsonl`。既有命令的結束碼與輸出不變。
- **〈備妥核對〉視為 CLI 產生的內容**：分析先行檢查點不把它當成執行者的分析，`append-log --replace` 會保留它。
- **列出備妥狀態的命令**：新增 `ticket track prepared-status [--version <版本>] [--ids <票號>[,<票號>...] | --all] [--format table|ids|yaml]`，列出 pending 實作票的備妥狀態、原因、變動檔數與基準。預設只列已選入（`scope_blocker` 非空）或已標記的票，`--all` 列出版本內所有 pending 實作票，`--ids` 只列指定的票。命令只讀，參數合法時結束碼恆為 0。
- **派發時提示備妥狀態**：`ticket track dispatch` 對已選入（`scope_blocker` 非空）或已標記備妥的 pending 實作票，在 stderr 提示未備妥、過期、格式錯誤或無法判定，每張票至多一行，`--dry-run` 也會提示。只提示，不阻擋派發；骨架與結束碼不變。派發日誌的 entry 對這些票多一個 `prepared=<代號>` 欄位。
- **備妥機制的說明文件**：`ticket` skill 的 `track-command-dispatch.md` 新增 `mark-prepared`、`prepared-status` 兩個子命令的章節與派發時的〈備妥狀態提示〉，派發日誌格式補上 `prepared=<代號>`；`field-semantics.md` 新增 `prepared_commit`、`prepared_fingerprint` 兩個 frontmatter 鍵的語意。命令行為不變。
- **實作票備妥標準**：新檔 `.claude/references/implementation-ticket-readiness.md`，定義實作票在凍結或派發前要逐項核對的項目（輸入無待決、where.files 對得到現行碼、票內無決策、驗收有鑑別力、驗收命令的環境前提、既有斷言反查、票面描述的現況仍成立）、套用時點與核對紀錄的權威位置。建票時不要求票面完整。`version-retrospective.md` 新增〈Step 2 補充：已備妥票的抽樣複核〉與對應檢查項。只新增條文，CLI 與守衛的放行結果不變。
- **三處條文指向實作票備妥標準**：`ticket-lifecycle.md`〈Ticket 建立強制規則〉、`task-splitting.md`〈3b 派發前檢查〉、version-bootstrap Step 6 各加一句，指明實作票在選入之後、凍結或派發之前依〈實作票備妥標準〉逐項核對。只加指向，CLI 與守衛的放行結果不變。version-bootstrap 1.10.2。
- **合併閘門與定期全套件記錄套件的最長靜默時間**：每個實跑完畢的套件在 `worktree-merge.log` 多一行 `[套件靜默]`，記錄全套件或子集、最長靜默、耗時、前後負載與狀態，供日後訂定無輸出門檻。只記錄，不終止程序，放行結果不變。閘門中斷時改為先讓包裝程序終止自己啟動的測試，不再留下孤兒程序（worktree skill 1.12.8）。
- **規劃波加上集合層核對**：`version-bootstrap` Step 6 的 Checkpoint 要求填「條文對承接票對照表」，規格的每一條（含非功能需求、錯誤處理、設計約束、元件變體）都要有承接票、不需票的理由或排入的版本；Step 4.5 與 Step 6 建票前，規格條目須通過「規格條目完成判準」，不過的回規格補齊，不寫成票面補件。version-bootstrap 1.11.0。
- **跨票組合盤點**：`.claude/pm-rules/task-splitting.md`〈拆分後檢查清單〉新增 E 小節。派發同一批票之前，把組合依賴、共同前置步驟、共用規則或常數逐列寫出，每一列要有擁有者票或依賴紀錄，空格即缺口。`parallel-dispatch.md`〈並行安全檢查（強制）〉與 `version-bootstrap` 的 Step 6 Checkpoint 各加一項核對，指向這一節。
- **規格對實作票集合的冷讀**：`blank-slate-review` 新增〈預設四：規格對實作票集合〉。由一個沒讀過票的讀者只讀規格、UC、domain map，推導應有的實作單位、跨單位項目與實作時須自行決定的事項，再對照這批票。有規格的版本在凍結前的備妥波執行，必修項記進 `.claude/references/implementation-ticket-readiness.md`〈備妥波：程序與產出格式〉的集合層表；`version-bootstrap` 的集合層核對加一句指向。
- **`ticket create --type ANA` 提示補寫 Problem Analysis**：建票後該章節仍是佔位內容時，輸出 `[提醒]` 與帶票號的 `ticket track append-log` 命令，請建票者當下寫入查證結果；只提示，不改結束碼（tarrragon/claude#55）。
- **派發前檢查的結果改為結構化清單**：dispatch-readiness 與 dispatch-validate 的檢查結果改為帶穩定 id 的結構化清單，供後續轉述與機械檢查使用；兩個命令的輸出不變。
- **收錄 error-pattern PC-GTR-004**（tarrragon/claude#188）：平行實作票逐元件規劃時，跨元件的前置步驟沒有擁有者、共用邏輯被各票重複實作。依收錄請求原樣收錄，保留來源編號。
- **記錄經驗時一併問讀者問句**：`/error-pattern add` 新增步驟 6c，問「讀者照文章重做，學得到嗎」；答是則以 teaching-sync 的 `submit --dry-run` 起草，取得用戶同意後才送 blog issue。問句獨立於可攜性判定與三分流，不改變 pattern 去向；teaching-sync 未安裝時略過。規則 7 與 continuous-learning 捕獲流程各加一行路由，問句正本集中在 teaching-sync。error-pattern 1.14.0、continuous-learning 4.4.1、teaching-sync 3.0.3。
- **版本檢討加讀者問句批次回顧**：版本檢討時對本版新增的每個 error-pattern 補問「讀者照文章重做，學得到嗎」，把通過但沒有送成 blog 材料的筆數與處置寫進版本檢討。teaching-sync 未安裝的專案略過。新增模式的清單改用 `git log --diff-filter=A` 列舉。
- **待回覆的 blog 更正有兩個偵測點**：`/teaching-sync submit` 送件成功後，附帶列出本專案既有送件的待回覆更正；發版流程第 8 步執行 `correction.py list`，把待回覆的 issue 號與則數列進發版總結。查不到時寫「未查」，不當作 0 則。送件一次後不再送件也不發版的專案偵測不到。teaching-sync 3.2.0。
- **凍結前核對選入的實作票**：`version-progression.md`〈版本生命週期〉「凍結前核對」表新增一列，凍結前以選入的票號清單執行 `ticket track prepared-status --ids`，逐張依〈實作票備妥標準〉對照現行碼並標記備妥。本列不阻擋凍結。
- **備妥波的程序與產出格式**：`implementation-ticket-readiness.md` 新增一節，說明如何依模組分批派給讀者代理人、每張票的步驟、回報表的欄位與結果值，以及已標記清單以命令產生、不從表格轉抄。
- **`ticket track set-how --strategy` 檢查產生路徑盤點表格式**：hook 類 IMP 票寫入的盤點表不被 acceptance-gate 接受時，當場在 stderr 輸出 `[WARNING] 產生路徑盤點表` 與正確格式；不阻擋，結束碼不變。建票自動附加的第四條驗收佔位同時帶出三欄表頭與一列範例。只以位置參數寫入的形式不檢查。

### 遷移步驟

- **Windows 且系統層 `core.autocrlf=true`**：先看下方〈Known issues〉第一項，用其中的命令拉取本版，避免大量假衝突。
- **提交被新的檢查擋下時**：`settings.json` 語法錯誤或為空檔，修正內容後再提交；「汙／污」確實要改成「汲」時，在提交訊息加 `[skip homoglyph]`。已安裝事件層守衛的 clone 拉取本版後即生效，不需重裝；專案設了 `core.hooksPath` 者不執行這些檢查。
- **以 `ticket track commit` 提交 `.claude/hooks/*.py` 的腳本或工具**：提交前會先跑對應測試，最長 100 秒，呼叫端的逾時要大於此值。
- **讀 `dispatch-readiness`、`dispatch-validate` 結束碼的腳本**：兩者結束碼 2 的意義已收窄，閾值超標與缺 Context Bundle 不再是 2；目錄級寫入宣告新增為 2。逐項變化見〈修正〉與〈收緊〉。
- **讀合併閘門結果的腳本或人**：多了「未判定」（無輸出卡住或總時長逾時），它不是紅燈。照訊息附的命令單獨重送；測試本來就會長時間沒有輸出的專案，以 `merge-gate.yaml` 的 `silence_seconds` 調整門檻，0 為停用。
- **曾用 `/teaching-sync correct reply` 回覆更正的專案**：改版前的回覆沒有標記，會被列為待回覆，再回覆一次即可。
- **自行 fork 並推送框架的主控方**：在 `CLAUDE.md` 第一行加上 `<!-- claude-framework-role: master -->`，否則 `sync-push` 會被拒。一般 consumer 不需動作。

### Known issues
- **Windows 上 sync-pull 可能把大量檔案誤判為衝突**：系統層 gitconfig 設 `core.autocrlf=true`（Git for Windows 的常見預設）時，暫存 clone 也被換成 CRLF，換行正規化因此不生效；一次實測 157 個檔中有 128 個假衝突，`settings.json` 被寫入衝突標記。3.9.4 之前即存在。升級到本版前，以環境變數讓這次拉取不轉換換行（回報者實測有效，衝突降為 1 個；寫法適用 Git Bash）：

  ```bash
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=false uv run ./.claude/scripts/sync-claude-pull.py
  ```

- **Windows 上的其他三項**：定期全套件啟動時會跳出主控台視窗；stdin 導向 `/dev/null` 執行全量 overlay 時，結束碼為 1 而不是 10，`.claude/` 不會被改動；delta 已全部 `git add` 時，`--commit-delta` 會回報沒有 delta 並以 0 結束，先執行 `git reset -q` 再重跑即可。
- **標記備妥不代表票面沒有缺漏**：`ticket track mark-prepared` 不核對「移除或改名的符號還有誰在用」。本版抽樣複核 8 張已核對的實作票，4 張仍有這類或其他缺漏。派發前仍要自行搜尋被移除符號的使用端。已建票，列入下一個 minor 的候選池。
- **3.9.4 列出的三項，本版處理一項**：閘門判紅後沿用套件結果已修正；狀態檔寫入登記的競態、`blockedBy` 為空值或整數時 `ticket track complete` 以 1 結束，兩項未處理，已建票，列入下一個 minor 的候選池。

## [3.9.4] - 2026-12-22

3.9.3 發版後回饋中承諾未達成的兩項修補（合併閘門 `.claude/state` 比對誤紅、派發數守衛漏計），另收入 tarrragon/claude#192 的艾森豪矩陣實驗經驗，新增選票判準供下一版規劃使用。選票判準屬新能力，放在 patch 是刻意偏離 SemVer。

### 對 consumer 的影響

#### 新增
- **選票判準 `.claude/pm-rules/work-selection-priority.md`**（tarrragon/claude#192）：PM 決定下一張票時依此檔排序（P0、`scope_blocker`、priority、擋住的未完成票數），自行選票，不再以 AskUserQuestion 請用戶選先做哪一張。各選票入口改為引用此檔。框架票不再一律視為 P1；`pm-quality-baseline` 規則 6 收窄為只管「發現當下建票」，處理先後改依此判準。

#### 修正
- **合併閘門不再把並行 session 的狀態檔寫入當成測試污染**（tarrragon/claude#54）：framework-issue 的兩個登記檔模組在寫入 `.claude/state` 前，先把檔名、寫入前後雜湊與是否在閘門套件內記到 `.claude/logs/state-writes.jsonl`。閘門發現狀態檔有變動時依登記判定：能證明全由並行 session 寫入才放行並印出檔名；測試寫入、沒有登記、雜湊接不上、檔案被刪除或登記檔不可用一律判紅。無法判定來源時，訊息寫「來源未定」並提示先檢查檔案內容再重跑，不再斷言是測試寫入。已知殘留：測試若清掉環境變數 `CLAUDE_MERGE_GATE_SUITE` 再呼叫寫入函式，會被當成並行 session 放行。
- **派發數守衛漏計**：`dispatch-count-guard` 原本只計入 prompt 含派發關鍵字的 Agent，且並行派發會遺失計數。改為每次 Agent 呼叫都計入、期望數取批次內最大值，狀態檔讀改寫加檔案鎖（取鎖失敗時寫日誌後繼續，不阻擋）。代價是可能少警告：同一使用者回合內，在含關鍵字的 Agent 之前或之後派出的無關 Agent 都會計入同批；批次在最後一次派發後 5 分鐘才過期，間隔不到 5 分鐘的連續派發會一直屬於同一批。
- **complete 提示依選票判準排序**：下一張票建議改依 P0、`scope_blocker`、priority、擋住的未完成票數、票號排序，排除仍有未完成前置的票；acceptance-gate 場景 #9 與 CLI 同 Wave 建議共用 `.claude/lib/work_selection_order.py`。提示只列前幾張並附 pending 總數，不再要求用 AskUserQuestion 讓用戶選票。CLI 任務鏈顯示「全部完成」時，仍有建議即一併印出。自動 handoff 取同 Wave 建議時，對象改為排序第一張；同 Wave 票全部被擋時不建 handoff（tarrragon/claude#192）。

### 遷移步驟

- 合併閘門改依 `.claude/logs/state-writes.jsonl` 的寫入登記判定狀態檔變動來源。從 3.9.4 之前開出的分支或 session 寫入 `.claude/state` 的程序不會登記，期間遇閘門會判「來源未定」：檢查訊息列出的檔案內容，確認不是測試寫入後重跑。舊分支合入 main 或 session 重開後即不再發生。

### Known issues

- 合併閘門寫入登記仍有競態殘留：測試直寫後在登記前還原、測試備份還原蓋掉 session 較晚的寫入、檔案不存在時直寫與最後一筆登記相同的內容，三種情況會被放行。已建票，列入下一個 minor 的候選池。
- 合併閘門狀態比對判紅後，該套件仍記為已驗證，批次對半時可能沿用。3.9.4 之前即存在。已建票，列入下一個 minor 的候選池。
- 同版本任一票的 `blockedBy` 為空值或整數時，`ticket track complete` 已把票存為 completed 後才拋 TypeError 並以 rc=1 結束。3.9.4 之前即存在。已建票，列入下一個 minor 的候選池。

## [3.9.3] - 2026-12-22

3.9.2 發版後回饋中承諾未達成的修補：consumer 端 sync-pull 誤報與 consumer 必紅測試、Windows 上的合併閘門與 index 同步、兩則 hook 小修。Windows 相關修正（#137、#55 的 index 同步）只在 macOS 以替身模擬驗證，實測結果請回報到對應 issue。

### 對 consumer 的影響

#### 修正
- **sync-pull error-pattern 上游狀態比對指向正確的上游樹（#171）**：上游樹改讀 clone 根下的 `error-patterns/`，已收錄的 pattern 不再列為待回報；上游樹不存在時印「比對略過」與缺少的路徑，不再當成空索引。
- **sync-pull 的 dispatch 重複判定改比對事件與 matcher（#186）**：原本只比對腳本路徑，同一腳本掛在不同事件或 matcher 也被列為重複，並建議刪除仍在生效的註冊。現在事件、matcher、腳本三者相同才警告；自動登記紀錄的收回採同一判定。同一 command 掛在兩處而只收回一處時，另一處的紀錄保留。
- **hook 錯誤轉告在並行呼叫時不再自己失敗**（#191）：`hook-nonblocking-error-relay` 的 `save_state` 原以每個 session 固定的暫存檔名寫入，主線程與 subagent 同時觸發時 `os.replace` 拋 `FileNotFoundError`，該次狀態沒有寫入。改為每次呼叫使用唯一的暫存檔名，改名失敗時清除暫存檔。
- **推送角色測試在 consumer 必紅（#181）**：`test_sync_claude_push_pusher_role.py` 移除讀取實際 repo 根的斷言，改以完整形狀的 `CLAUDE.md` fixture 對照主控方與 consumer 兩種判定；consumer 專案的 scripts 套件不再因本測試紅燈。
- **doc 測試不再讀宿主 docs（#181、#98）**：UC flow 與 EVT 檢查改用測試內 fixture 語料，UC ID 依建立端規則由檔名取得（`UC-01.md` 與 `UC-01-<slug>.md` 皆可）；移除三條讀宿主 `app-use-cases.md` 的回歸測試。沒有 `docs/` 或 UC 佈局不同的 consumer 不再因此紅燈。
- **`ticket show` 以完整 ID 內的版本查票（#55）**：原本一律用活躍版本，非活躍版本的票回報找不到。`worktree merge` 經此命令讀票，因此讀不到票的狀態與 where.files。版本來源改為依序取 `--version`、ID 內版本、活躍版本，與 `ticket track` 一致。
- **`worktree merge` 無法比對 where.files 時印警告**：讀不到票或 git diff 失敗時，在提示輸出中寫明未比對與原因，不再只留一行日誌。
- **提交後的共用 index 同步在 Windows 靜默失效（#55）**：ticket CLI 提交後以換行分隔的輸入更新共用 index，Windows 將換行寫成 CRLF，git 略過該路徑卻回報成功，index 停在舊版本。改用 NUL 分隔輸入，不受平台換行影響。
- **git 略過路徑時改為警告**：`update-index` 印出 `Ignoring path` 而結束碼為 0 時視為同步失敗，輸出既有的警告與補救指令。
- **worktree merge／cleanup 在 Windows 啟動即失敗（#137）**：名額閘門與合併閘門的檔案鎖在 Windows 改用 msvcrt，程序存活查詢改用 OpenProcess（原本的 `os.kill(pid, 0)` 在 Windows 會送出 Ctrl+C），POSIX 專屬的訊號、開檔旗標與 load 查詢依平台取用。Windows 上略過鎖目錄的擁有者與權限位檢查，由使用者家目錄的 ACL 承擔。git-ref-transaction-content-guard 不再於每次 commit 印「閘門持有檢查失敗」。
- **run-with-timeout 明示不支援 Windows**：在 Windows 印一行不支援後直接執行命令並回傳其結束碼，不逾時、不排隊；原本整支腳本在載入時失敗，命令不會執行。
- 以上兩項（#137）與 index 同步一項（#55）在 macOS 以替身模擬驗證，尚未在 Windows 實測。
- **sync-exclusion-check 不再誤報 per-project 排除檔（#50）**：SessionStart 檢查的已知排除清單併入 `PER_PROJECT_PATTERNS`，`.version-release.yaml`、`sync-base.json` 等不再被提示「未在 sync 排除清單」。不在任何清單的 `.json`／`.yaml` 檔仍會提醒。
- **兩支 Dart 守衛承認同一組豁免標記**（#177）：`presence-detection-hook` 建議加 `// color-exempt`，但 `dart-style-guardian` 只認 `magic-exempt`、`i18n-exempt`，照建議標記的行仍被報違規。`dart-style-guardian` 的預設標記集合改為與前者相同，並承認寫在緊鄰上方整行註解的標記。寫在程式碼行尾的標記只豁免該行，不及於下一行。校準檔已自訂 `exempt_markers` 的專案不受預設值影響，需要時自行補上新標記。

## [3.9.2] - 2026-12-21

3.9.1 修正的殘留（#107 上層標題歸屬、#99 結束碼），加上各專案經驗回饋 blog、可控且資訊完整的用戶問答、先釐清再動手的前置階段與糾正回報判準。後四項屬新能力，依用戶裁定放在 patch（SemVer 的刻意偏離）。

### 對 consumer 的影響

#### 修正
- **事件流標定檢核以表格列為歸屬載體（#107）**：`check_domain_coverage.py --check-event-flow-labeling` 原本把到達級別子表章節內的任何 FR 字樣都算成標定（含表後散文），列內沒寫 SPEC id 的 FR 一律計給受檢 spec，取不到 spec 識別時默默改為不分 spec 比對。改為只讀子表的表格列：列內有 SPEC id 依列內歸屬，上層標題的 SPEC id 不繼承；列內無 SPEC id 時，map 只服務單一 spec（frontmatter `source_specs` 單值，或未宣告且整檔無任何 SPEC 歸屬）計給該 spec，否則另段輸出「未驗證」並附補法（在「引用來源」欄同列寫 `SPEC-NNN FR-NN`），只有未驗證項時同樣 exit 1；取不到 spec 識別時 stderr 印 WARNING。服務多個 spec、列內未寫 SPEC id 的 map 會新增一批未驗證提醒，原本這些列被計為受檢 spec 的標定。domain-map 範本 §2.5.3 註解寫明同列格式，spec skill `references/layer1-scripts.md` 寫明判定規則與未驗證輸出。spec 1.12.0。
- **doc validate 全部適用檢查皆略過時改為 exit 3（#99）**：UC／SPEC 的所有適用檢查都因前提不成立而略過時（例如語料沒有 DomainBundle 的非 data-contract SPEC，或語料無 DomainBundle 且沒有結構化 flow 區塊的 UC），輸出「未驗證」並以新結束碼 3 結束，原本為 0。部分通過部分略過（例如有 DomainBundle、無 flow 區塊的 UC）維持 exit 0 並列出略過項，比照 pytest 有 skip 仍為 0、一個測試都沒收集到才回獨立值。以 `rc == 0` 判通過的呼叫端，在建 domain map 之前的階段會看到 3：這是「沒有驗證任何東西」，不是失敗；建好 domain map 後重跑即回到 0。commit 守衛（`.claude/lib/commit_doc_validate.py`）把 3 視同通過、無驗證錯誤，行為不變。doc SKILL.md 的 validate 結束碼約定已補 3 的語意。
- **規劃波 Step 2.5 Checkpoint 要求重跑 doc validate（#99）**：version-bootstrap Step 2 在 domain map 之前，`doc validate` 的 domain 引用宣告檢查必為略過；Step 2.5 建好 domain map 後原本沒有任何一步回頭驗證，引用未宣告 domain 的 spec 要到偶然重跑才報錯。Step 2.5 Checkpoint 新增：對本版每份 spec 與已存在的 UC 重跑 `doc validate`，結束碼須為 0，非 data-contract 的 spec 與 UC 另須列「通過: domain 引用宣告」；結束碼 3（全部適用檢查皆略過）不算通過。version-bootstrap 1.8.0。

#### 收緊
- **teaching-sync 移除直接修改 blog repo 的指令（3.0.0，不相容）**：刪除 `backfill`、`schema-change`、`status` 三個子命令，以及 `BLOG_REPO` 設定、mapping 表、跨 Repo 與同步紀律段，刪除 `examples/challenge-record-walkthrough.md`。實作端不再直接寫 blog，只做送件與更正；blog 端的寫作由 blog session 依 issue 處理。依賴舊子命令的流程改用 `submit`。llm-dev 的 `docs/teaching-queue/` 同步停用，發版流程第 8 步改以 `gh issue list -R tarrragon/blog --state open` 偵測未處理材料，gh 不可用時印「未偵測：gh 不可用」。

#### 新增
- **事件流標定檢核讀取 spec 內的到達類別與級別指派表（#107）**：《事件流負載仲裁方法論》〈執行步驟〉規定標定寫進規格與 domain map 兩處，`check_domain_coverage.py --check-event-flow-labeling` 原本只讀 map，把逐事件指派表寫在 spec 內的專案會被誤報未標定。現在受檢 spec 內標題含「到達類別與級別」的章節也會被讀取（標題字面比對，比對式與 map 子表相同），以同一套表格列規則取標定並與 map 聯集；spec 內的列未寫 SPEC id 時歸受檢 spec，寫他 spec id 的列不計入，表後散文不計。spec 內沒有此表時行為不變。spec 1.13.0。
- **AskUserQuestion 選項說明最低結構與送出前檢查**：`askuserquestion-rules` 新增〈選項說明最低結構〉：question 含背景與具體名稱，每個選項寫做什麼、結果、代價或差別，推薦項寫理由。新 PreToolUse hook `askuserquestion-option-form-check-hook.py` 在送出前檢查三類形式缺漏（description 空白、與 label 相同、question 以指示詞代替具體名稱），命中時以 additionalContext 提示，不阻擋，解析失敗時放行。
- **輸出風格插件的 Insight 標題覆寫**：新 SessionStart hook `output-style-plugin-override-hook.py` 偵測 explanatory-output-style 或 learning-output-style 啟用時，注入不含符號的 Insight 標題格式，避免與 language-constraints 規則 3（禁止 emoji）衝突；兩個插件都未啟用時不輸出。實測 5 則含 Insight 的回應，U+2605 出現 0 次。
- **經驗材料改走公開 blog issue 送件（teaching-sync 3.0.0）**：`/teaching-sync submit` 把去除專案細節的經驗材料發到 `tarrragon/blog` 的 issue（`python3 .claude/skills/teaching-sync/scripts/submit_material.py <材料檔> --dry-run` 先預覽）。送出前有三道關卡：機械掃描（票號、本機路徑、私有 repo 名、主機名、email，含中文緊鄰與後綴變形）、來源專案名偵測（含底線、空白、駝峰、全形與零寬字元變形）、每條主張的身分欄位（實測／讀碼推論／未驗證）與換名測試自檢句。issue 號寫回來源票，多台機器開發時各機的 blog session 都看得到同一份待寫清單。`/teaching-sync correct` 讀自己送出的 issue 下的更正留言，更正一手文件或建票後回覆。`challenge`、`design-gap`、`need-impl` 改為只產材料、一律經 `submit` 送出。
- **blog 唯讀查詢代理人 dill-blog-researcher**：以 blogmcp 查用戶 blog 的取捨、事後檢討、實測紀錄與自訂定義，回報命中段落、出處 URL、查不到清單三欄；blog 工具不可用時回報「未查 blog：工具不可用」，不當作查無結果。接入三處：version-bootstrap Step 3 教學比對（查不到的列為缺口並走 `submit`）、saas-tech-selection 技術維度確認前、saffron 前置審查在串接外部 API 時。
- **修 bug 與可行性評估共用的前置階段方法論**：`.claude/methodologies/pre-stage-understand-before-fix-methodology.md`，八個元素：理解擋下者的設計意圖、釐清真實需求與使用環境數、最小觀測先行並把指令與原始輸出存進受版控位置、區分推導形狀與已觀測形狀、列多個根因假設、先窮舉再查 blog、被糾正時重審全計畫。evidence-driven-bugfix、requirement-protocol、incident-response 以第 0 步引用；wrap-decision 觸發表加「被閘門或權限擋下」「可行性提問」，Step 0 加使用環境數；version-bootstrap 提案步驟與 tdd Phase 0／1 對可行性提問先做能力探針並寫進規格。
- **捕獲時分流加糾正條款**：`pm-quality-baseline` 規則 7：規則存在但強制層沒攔下、由用戶糾正才發現時，「已有規則涵蓋」不是不回報的理由，改問哪一步失效並回報框架。continuous-learning 的 Stop 提示同步加問「本 session 是否被用戶糾正流程或判斷」。
- **版本檢討與發版後回饋檢查加證據來源欄**：判定承諾未達成前標明「已觀測」或「只有推導」（定義以前置階段方法論為準）。只有推導者不進 patch，改進下一個 minor 的候選池，並在該版規劃期先以真實使用資料查基本率。

### 遷移步驟

- 使用 teaching-sync 舊子命令（`backfill`、`schema-change`、`status`）或 `BLOG_REPO` 設定的 consumer：改以 `/teaching-sync challenge`／`design-gap`／`need-impl` 產出材料，再以 `/teaching-sync submit` 送出。原本直接寫進 blog repo 的流程不再支援。
- 新增兩支 hook（`askuserquestion-option-form-check-hook.py`、`output-style-plugin-override-hook.py`）由 sync-pull 帶入的 settings.json 註冊，無需手動設定。

### Known issues
- **blog 送件守衛只在 submit 腳本內**：直接以 `gh issue create -R tarrragon/blog` 或 GitHub MCP 發 issue 不經掃描；對公開 repo 的寫入不能重跑也不能還原（`--force` 改寫既有標籤、回寫失敗後重跑會重開 issue）。送件一律經 `/teaching-sync submit`。已建票，列入下一個 minor 的候選池。
- **SessionStart 未送 stdin 時注入型 hook 靜默不輸出**：`read_json_from_stdin` 把空 stdin 視為正常並回傳 None，Insight 覆寫 hook 此時不注入也不寫日誌。實測時 runtime 有送 stdin。已建票，列入下一個 minor 的候選池。

## [3.9.1] - 2026-12-11

3.9.0 發版後回饋中承諾未達成的修補：sync-pull 在 consumer 端的提交、自我升級與 hook 自動登記，ticket CLI 在 Git Bash 的非互動完成，以及 doc、spec 檢核工具的三處誤判。

### 對 consumer 的影響

#### 修正
- **sync-pull 收尾提交不再被主 checkout 守衛擋下**：新增 `sync-claude-pull.py --commit-delta`，delta 含 `.claude/hooks`、`lib` 的 .py 時，自動以暫時 worktree 提交並用合併提交帶入 main，核對三方 tree 一致後清理（issue #168）。
- **hook import 驗證排除測試檔**：`test-hook-imports.sh` 收集 skill hook 時略過 `tests/` 目錄、`test_*.py` 與 `conftest.py`，sync-pull 收尾不再因測試檔 `import pytest` 誤報 FAIL；真正 hook 匯入失敗仍判 FAIL。
- **sync-pull 腳本自我升級判定忽略換行差異**：autocrlf 檢出的本地腳本只差 CRLF 時，不再被誤判為本地特化，會切換為上游腳本執行；內容實際不同時仍維持本地特化判定（issue #166）。
- **complete --yes-spawned 優先於 isatty 判斷**：isatty 誤判為真（如 Git Bash）時，明示傳入 --yes-spawned 不再進入 input() 而 EOFError，直接旁路 spawned 非 terminal 確認（issue #167）。
- **事件流標定改以（spec 識別, FR 編號）成對比對**：`check_domain_coverage --check-event-flow-labeling` 原本只比對 FR 編號，任一 spec 的 FR 標定會消去其他 spec 同編號 FR 的命中而漏判；現在明示歸屬他 spec 的標定不再計入受檢 spec。未標示歸屬的標定仍計給受檢 spec（相容語意不變）。
- **doc create usecase 與 batch-init 登記 UC 白名單**：建立 UC 時同步在 `docs/app-use-cases.md` 追加 `## UC-XX: 標題`，新專案建 UC 後 `doc uc verify` 不再因白名單為空而中止；未登記的偽 UC 仍判違規。
- **sync-pull 缺 pyyaml 時不再靜默跳過 hook 自動登記**：`/sync-pull` 文件與 README 的腳本呼叫改為 `uv run`（腳本已宣告 pyyaml 依賴）；仍缺 pyyaml 而降級時，結尾「未驗證項目」摘要會列出（issue #97）。
- **doc validate 無 domain map 時改報未驗證**：專案沒有任何 DomainBundle 時，depends_on_domains 與 traverses 的 domain 引用檢查無來源可比對，輸出改為「未驗證：無 domain map」，不再讓使用者誤以為已通過；有 domain map 且引用未宣告時仍判失敗。

### 遷移步驟

- **sync-pull 的 delta 含 `.claude/hooks`、`.claude/lib` 的 .py 時**：衝突處理完後執行 `uv run ./.claude/scripts/sync-claude-pull.py --commit-delta` 提交，不再手動 add／commit（見 `commands/sync-pull.md`〈Commit 規範〉）。從 3.8.1 或更早版本升上來的 pull 屬於這種情形。
- **以 `python3` 呼叫 `sync-claude-pull.py` 的自建腳本或文件**：改為 `uv run`，pyyaml 由腳本的依賴宣告提供。
- **Windows、`core.autocrlf=true` 的 consumer**：自我升級的換行修正由上游腳本提供，本次 pull 仍由本地舊腳本判定，可能沿用本地腳本並出現只差換行的假衝突；衝突內容去掉 CR 後相同者以上游版本為準，下一次 pull 起不再發生。

### Known issues
- **事件流標定的歸屬只讀子表內的文字**：domain map 把 SPEC 識別寫在到達級別子表上層的標題、子表內只寫 FR 編號時，他 spec 的標定仍會消去受檢 spec 同編號 FR 的命中；表格列內寫明 SPEC 識別者不受影響。已建票，列入下一個 patch。
- **`doc validate` 無 domain map 時結束碼仍為 0**：輸出已標示「未驗證」，以結束碼判斷成敗的 CI 或腳本仍會視為通過。已建票，列入下一個 patch。

## [3.9.0] - 2026-12-11

主題「並行與派發」：票號不再隨版本改變（tarrragon/claude#110 方案第一階段）、主 checkout 的框架程式碼只能在 linked worktree 修改（tarrragon/claude#56）、多個 worktree 並行時 hook 改讀編輯目標所屬 checkout 的設定，以及合併閘門的多項修正與新增檢查。

### 對 consumer 的影響

#### 修正
- **`ticket create` 不再配到已被搬走的票號**：票號不隨 migrate 改變後，出生版本目錄裡可能已沒有該票檔。取號改為掃描所有版本目錄（含 backlog）與各票的 `previous_ids`，以同一前綴的最大序號加 1。寫入時仍撞號（例如並行 create），輸出 `TICKET_ID_COLLISION` 訊息並自動改配下一號重試一次；重試仍撞號，或以 `--seq` 顯式指定的序號已被占用時，exit 1，不自動換號。
- **主線程編輯 repo 外路徑被預設拒絕時，訊息附上 `!` 前綴的指引**：路徑不屬任何 git repo（如個人設定檔）時，拒絕訊息附上「用戶可用 ! 前綴自行執行」。放行與阻擋判定不變；repo 內路徑被拒的訊息維持原樣。
- **批次合併回報的 commit 定位與外部前進時的同步範圍**：合併閘門回報的 merge commit 改以 `rev-list --ancestry-path --merges` 取本票分支到 target tip 之間最早一筆，找不到時回報「未定位」而非 target tip；批次前綴分次寫入時各段 old..new 分別同步共用 checkout，段間的外部 commit 不再被併入同步範圍。
- **合併閘門排隊期間偵測分支已被寫入 main**：排隊等名額時，若本票分支已被其他批次或他方寫入 main（分支 head 已是 main 祖先），每秒檢查一次，偵測到即印出「排隊中偵測到分支已寫入」並撤出佇列，以已合入的結果結束（exit 0），不再佔著佇列等到取得名額或逾時。
- **合併閘門批次跟隨者不再錯報合併失敗**：跟隨者撤回時，領導者寫入失敗後歸還認領並重搶；跟隨者原本誤判為已結束而回報失敗（分支實際已合入）。
- **skill-description-length-check 與 framework-rule-edit-skill-trigger 讀設定改看編輯目標所屬 checkout**：兩支 hook 原本以 session 專案根讀設定，session 在主 checkout、編輯 worktree 內檔案時讀到主 checkout 的設定，worktree 內改的設定須先合入 main 才生效。
  - `skill-description-length-check`：baseline 改讀 `get_target_root(file_path)`。
  - `framework-rule-edit-skill-trigger`：`skill-trigger-strict.yaml` 改讀 `get_target_root(file_path)`。
  - file_path 在主 checkout、他 repo、相對路徑時行為與修正前相同（回退 session 專案根）。
- **wrap-skill-yaml-consistency 與 uc-reference-validation 同樣改讀編輯目標所屬 checkout**：session 在主 checkout、編輯 linked worktree 內檔案時，改讀該 worktree 的 `wrap-triggers.yaml`／`docs/app-use-cases.md`，不必先合入 main 才生效。他 repo、相對路徑、不在 repo 時回退原判定。
- **ticket-path-guard 在主 checkout 的 session 寫入 linked worktree 內的 `.claude/tickets/` 時不再放行**：守衛原以 session 專案根剝除絕對路徑前綴，file_path 屬於同 repo 的另一個 checkout 時前綴不符，`.claude/tickets/*.md` 比對不到而放行。改以 file_path 所屬 checkout 的根剝除（`hook_base.get_target_root`）；file_path 在主 checkout、在他 repo、為相對路徑時判定不變。
- **bash-git-protected-branch-guard 在 git 2.31 以前的版本不再失效放行**：判定主 checkout 時不再使用 `--path-format=absolute`。舊版 git 會把該選項原樣印成第一行，造成 git-dir 與 common-dir 欄位錯位；改以相對輸出對 git 執行目錄 resolve。
- **共用 index 同步失敗時，補上警告與還原方法**：
  - `ticket track commit` 以隔離索引提交後，同步共用 index 失敗時除了 stderr 的 `[WARNING]`，也寫入 hook 日誌（`git-ops-index-sync/index-sync-<日期>.log`）。
  - `worktree merge` 寫入 main 後，同步共用 index／工作區重試仍失敗時，輸出 `[merge-cas] [警告]`：受影響檔的 index 與工作區停在合併前版本，`git status` 會顯示成 staged 的反向變更，此時裸 commit 會把合併回退。訊息附處置：先 `git diff --cached --name-only` 確認受影響檔，確認 `.git/index.lock` 不存在且沒有 git 行程後，對這些檔執行 `git restore --staged --worktree --source=HEAD -- <檔案>`。原本只列「未同步」。
- **`ticket track commit` 提示共用日誌裡改寫或刪除的本票行**：共用檔（如版本工作日誌）只會提交本票新增的行；本票改寫或刪除既有行時，舊行仍留在 HEAD，新行接在檔尾。現在會列出這些「未提交的刪除」（`[WARNING] 共用檔 <檔> 有 N 行本票行的未提交的刪除`），原本不提示。
- **where.files 重疊判定認得 `::read`／`::write` 後綴**：建票、`set-where` 與 complete 的重疊提示，比對前先剝除後綴，同一檔帶不同後綴不再被當成不同檔；雙方都標 `::read` 的檔不判重疊，至少一方寫入才算。ticket SKILL 與 `references/agent-dispatch-template.md` 補〈where.files 的 `::read` 後綴〉：只讀或只跑回歸的檔加 `::read`，complete 時的並行派發驗證不會把未改動的條目報為缺失。
- **file-ownership-guard 降噪**：派發前的 where.files 重疊警告分兩層。同一檔且至少一方寫入，照舊列完整衝突區塊；目錄條目對其下的檔、或聚合檔（`settings.json`、`settings.local.json`、hooks 測試的 `conftest.py`、`lib/__init__.py`，以及任何目錄下的 `README.md`、`INDEX.md`、`CHANGELOG.md`）重疊，降為警告末尾一行，最多列 5 張票。仍只警告、不阻擋派發。
- **唯讀派發首行為 `Dispatch-Mode: readonly` 時，派發 hook 讀得到票號**：active-dispatch-tracker、dispatch-identity-bind、file-ownership-guard 原本只讀 prompt 首行，唯讀派發的票號在第二行而讀不到。現在首行為 `Dispatch-Mode:` 宣告時改讀第二行。
- **dispatch-staging-phrase-guard 認得中文改寫的制式句**：派發 prompt 以「精確 git add」「精確 staging」「裸 commit」「不帶 pathspec」等中文寫法交代 staging 紀律時，不再被判為缺少該類句子；`git -C <路徑> diff --cached --name-only` 也計入。否定詞判定不再跨行。
- **worktree-zombie-cleanup 在 worktree 內啟動的 session 也能清理**：原本以 session 的專案根尋找 `.claude/worktrees` 與 `.git/worktrees`，在 linked worktree 內兩者都不存在，清理整個失效。改用主 checkout 的根；解析失敗時退回原根。
- **worktree 清理提醒不再把 `worktree remove` 途中的狀態報成大量未提交變更**：另一個 session 正在移除 worktree 時，目錄或登記項消失的 worktree 歸「進行中」；變更全為刪除且達 50 筆時，提示「疑似移除中」與 `git worktree list` 重查，不再建議 restore／clean。
- **合併輸出的三平面核對區分本批檔與他線暫態**：「三平面核對不一致：N 檔」只計本批分支自己的檔；批次中他方的檔不一致時另列為「他線暫態」，不計數（判讀見 multi-session-orchestration `references/shared-resources.md` §1）。
- **`doc uc verify` 對 `.claude/worktrees/<name>/` 下的檔案改用該 worktree 的合法 UC 清單**：原本一律讀主 checkout，worktree 內新增的 UC 會被判為不合法。worktree 的清單缺失或為空時退回主 checkout。
- **error-pattern 配號在多個 worktree 間不再撞號**：配號掃描所有 worktree 的同分類目錄取最大號，鎖檔改放 git common dir（`error-pattern-allocator.lock`，各 worktree 共用）；非 git 環境退回原位置。
- **error-patterns 的索引表移到 `.claude/error-patterns/INDEX.md`**：`.gitattributes` 的 `merge=union` 改為只掛 `INDEX.md`；`README.md` 只留散文，兩條分支同改散文時衝突照常出現，不再被 union 靜默合併成兩份。`readme_index.py sync`、索引一致性檢查 hook、intake draft 與 error-pattern SKILL 改讀寫 `INDEX.md`。
- **memory-dir-audit 從主 checkout 啟動、再 cd 進 worktree 時不再比對到不存在的目錄**（tarrragon/claude#97）：比對鍵改取 `CLAUDE_PROJECT_DIR`（session 啟動根），缺值才退回專案根並寫 warning 日誌。`.claude/lib/common_functions.py` 移除 `setup_project_environment`（框架內已無呼叫端，且會改寫 `CLAUDE_PROJECT_DIR`）。
- **complete 時的「技術債務=發現卻沒有票號」檢查只看結論行**（phase4-decision-enforcement-hook）：只認行首為 `Phase 4 評估：`、`重構需要=`、`技術債務=` 的結論行（可帶清單符號或粗體），章節內的證據行與引文不再命中。
- **派發紀錄輪替不再刪除舊檔**（agent-dispatch-logger-hook）：`.claude/logs/agent-dispatch.jsonl` 超過大小上限時，改為依序封存成 `agent-dispatch.<N>.jsonl.old`，不覆蓋、不刪除；舊版的單檔 `agent-dispatch.jsonl.old` 保留不動。版本檢討的零派發盤點改讀 `agent-dispatch*.jsonl*`。
- **sync-pull 兩處靜默退化改為可見**：hook import 驗證腳本不存在時，stderr 寫明「未驗證」並列入結尾的未驗證摘要；自動登記 hook 時讀不到 `.claude/hooks/hook-exclude-list.json`，改為寫 stderr 並略過本輪登記（原本當作空排除清單，會登記應排除的 hook）。
- **sync-pull 三方合併的換行處理只套用於整檔皆為 CRLF 的文字檔**（tarrragon/claude#158）：本地檔混用 CRLF 與 LF，或含 NUL 位元組時，不再當作 autocrlf 檢出而整檔轉為 CRLF。
- **parallel-claim-audit 不再把 claim 的提醒行誤判為失敗**：以 stdout 後備判定 claim 成敗時，先移除 `[提醒]` 開頭的行。
- **Windows 與 Git Bash 的路徑處理**：
  - hook 命令解析改為先切分再逐 token 展開 `CLAUDE_PROJECT_DIR`，展開後的 Windows 路徑（如 `D:\side\x`）的反斜線不再被當跳脫字元剝除（tarrragon/claude#54 的觀測）。
  - 守衛解析 `git -C <目錄>` 時，Windows 上把 Git Bash 的 MSYS 形式 `/d/x` 轉為 `D:/x`；原本以原字串當工作目錄，subprocess 拋 WinError 267（tarrragon/claude#159）。
  - skill 殘留偵測器在根目錄有 `lib/`、`test/` 的專案不再誤報 MISSING_PATH（tarrragon/claude#155）。
- **`ticket track set-parent` 支援跨版本的父票**：改指新父票時，以新父票自己的版本驗證存在並寫入其 children；改指或 `--clear` 時，原父票在其他版本也會移除 children。
- **代理人定義**：`oregano-data-miner` 改為純諮詢型，並列入 agent-ticket-validation-hook 的免票代理人清單；`sassafras-data-administrator` 的 `tools` 補上 `Edit`、`Write`，並寫明可寫路徑。

#### 收緊
- **票號不再隨版本改變：ID 前綴是出生版本，不等於現行版本**（tarrragon/claude#110 方案第一階段）：票號格式不變，但「票號前綴 = 票目前所屬版本」不再成立。票的現行版本以 frontmatter `version` 欄位為準。

  | 項目 | 改動前 | 改動後 |
  |---|---|---|
  | `ticket migrate` 介面 | `ticket migrate <舊票號> <新票號>`，搬票時發新票號 | `ticket migrate <票號> <目標版本>`，票號不變，只改 `version` 欄位並把票檔（含待辦子孫）搬到目標版本目錄；第 2 個參數傳完整票號會以 error 結束並提示新用法 |
  | `--reserve-id`、`--force-overwrite` | 預留目標票號、覆寫目標票 | 不再有作用，只在 stderr 提示；目標版本目錄已有同 ID 票檔時整體拒絕 |
  | `version-release finish` 前移未完成的票 | 逐張改號，結束時輸出 Overflow Ticket Mapping（新舊票號對照表） | 逐張以新介面 migrate，票號不變，不再輸出對照表 |
  | 票號到檔案路徑 | 由票號前綴推得版本目錄 | 由全域掃描找到票檔；票可能在出生版本以外的目錄 |

  **consumer 要做的事**：自建腳本或工具若由票號前綴推導版本或票檔路徑，改讀 frontmatter `version` 欄位，或掃描 `docs/work-logs/` 下所有 `tickets/` 目錄找票檔；若解析 finish 的對照表，移除該步驟。已改號的舊票號仍記在 `previous_ids`，`ticket track resolve <舊票號>` 照常查得現行票號。
- **主 checkout 上修改框架程式碼一律拒絕，改在 linked worktree 修改**（tarrragon/claude#56）：
  - 主 checkout（非 linked worktree）上，Edit／Write／NotebookEdit 修改 `.claude/lib/**/*.py` 與 `.claude/hooks/**/*.py` 一律 deny（主線程與 subagent 皆是）；linked worktree 內同路徑放行。branch-verify 的 `.claude/` 保護分支豁免同步排除這兩類 .py。deny 訊息附用戶 `!` 前綴逃生口與 `/worktree create` 指引。`.claude/rules`、`.claude/skills` 與 hooks 下非 .py 檔維持放行。
  - serena 寫入工具（replace_content、replace_symbol_body、insert_after_symbol、insert_before_symbol、safe_delete_symbol、create_text_file、rename_symbol，含 plugin 前綴）套用同一判定；判定載入失敗時 fail-open 並寫 stderr 與日誌。
  - 同 repo 的另一個 checkout（例如 cwd 在 linked worktree、目標在主 checkout）不再當跨專案放行，改套路徑權限判定；他 repo 或 common dir 無法解析時維持跨專案放行。
- **pre-test-hook 擋下測試目標為 shell 變數、且未經 run-with-timeout 包裝的測試命令**：

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | `t=tests/x.py` 之後 `pytest $t`（或 flutter／dart test），未包 `run-with-timeout.py` | 放行，stderr 記一行 | deny；變數為空時 runner 會跑全套件且不經名額閘門 |
  | 同上，已包 `run-with-timeout.py` | 放行 | 放行（不變） |

  deny 訊息附可直接複製的包裝寫法。
- **bash-git-add-broad-guard 補上 3.8.1 Known issues 中的三項**（tarrragon/claude#54 的觀測）：

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | `git add .claude`（既有目錄、不帶尾斜線） | 放行 | 視為廣域；工作區有未提交變更時阻擋 |
  | 同一條命令先改寫清單檔、再 `git add --pathspec-from-file=<清單>`（清單檔名在命令中出現超過一次） | 讀到舊內容而放行 | 不信任清單內容，視為廣域 |
  | 不帶 `--pathspec-file-nul`、以 CRLF 換行的清單，含目錄條目 | 條目尾端的 CR 使目錄被當成檔案而放行 | 先剝除 CR 再判定 |
  | 清單檔讀不到（不存在、權限、非 UTF-8） | 視為廣域，不留紀錄 | 視為廣域，並寫 stderr 與日誌 |
  | `git add .claude/VERSION` 等具體檔案；照 `commands/sync-pull.md` 的兩個呼叫寫法 | 放行 | 放行（不變） |

  兩個 `git add` 共用同一個清單檔名時也會被擋，拆成各自一個 Bash 呼叫即可。
- **acceptance-gate：complete 命令的票號接 shell 展開時阻擋**（tarrragon/claude#54 的觀測）：`for i in 1 2; do ticket track complete <父票號>.$i; done` 這類寫法，hook 只看得到命令字面，原本把票號截成父票號比對而誤判子票。現在票號後緊接 `$`、`${`、`$(` 或反引號時 deny，訊息要求改寫為逐張的字面票號。單引號內的文字不判定。
- **IMP 票缺 Phase 4 審查證據時，complete 改為阻擋**（acceptance-gate-hook）：

  | 輸入（IMP 票 `ticket track complete <id>`） | 改動前 | 改動後 |
  |---|---|---|
  | Solution 沒有 Phase 4 審查證據（並行評估、多視角、重構評估等字樣） | 警告，放行 | 阻擋 |
  | 同上，但 Solution 有豁免行 `Phase 4 審查豁免：<類別>：<理由>` | — | 放行 |
  | 有審查證據；或票型不是 IMP | 放行 | 放行（不變） |

  豁免類別三選一：「純文件或設定」「單行修正且無邏輯分支」「審查已於父票或同批審查票完成」（理由須引用票號）；理由空白不算豁免。
- **規則條文新增的要求**（沒有執行機制，由 PM 自律）：
  - 改動檔要量測後才知道的 IMP 票，拆兩段派發：唯讀量測段產出精確檔案清單，PM `set-where` 後再以 worktree 派實作段（`references/agent-dispatch-template.md`〈改動檔需量測後才知道的 IMP 票：兩段派發〉）。
  - 派發 prompt 骨架以 `references/agent-dispatch-template.md`〈骨架（權威版）〉為唯一正本；唯讀派發首行為 `Dispatch-Mode: readonly`、第二行 `Ticket: <id>`。同檔新增〈結案前提清單〉；`set-acceptance` 與 `complete` 分開執行，不串在同一條命令。
  - 候選池分診派發時附兩份輸入：既有用戶裁定、他線已設 `scope_blocker` 的票；分診結果與任一份衝突時列為邊界候選交主控（`pm-rules/version-progression.md`〈候選池分診的派發輸入〉）。同檔的凍結前核對表新增「觸發票的未勾 acceptance」，〈收斂〉規則 5 的分母 R 定義計數口徑與計數時點。
  - bash 規則二：長時間、背景或有副作用的命令（如 `worktree merge`）不以管線接 `| head`：head 關閉管線會讓上游收到 SIGPIPE 中止，且結束碼取自 head（`rules/core/bash-tool-usage-rules.md`）。
  - 「合併閘門跑全套件」的敘述在 README、tdd-flow、agile-refactor 方法論等處改為「閘門跑受影響子集，main 定期跑全套件」。

#### 新增
- **backlog：未排定版本的票**：`backlog` 是合法的版本值，不需在 `todolist.yaml` 登記。
  - `ticket create --version backlog ...` 建票：frontmatter `version: backlog`，票檔放 `docs/work-logs/backlog/tickets/`；票號前綴取目前 active 版本（例：active 為 3.9.0 時配到 `3.9.0-W1-<序號>`）。沒有 active 版本時拒絕建票。
  - `ticket migrate <票號> backlog` 把票（含待辦子孫）移入 backlog；`ticket migrate <票號> <版本>` 從 backlog 排入已登記的版本。票號都不變。
  - 查詢、稽核與 hook 的讀票點會一併掃描 `backlog/tickets/`；`version-release` 的 runqueue 與 finish 不計入 backlog 票。
- **合併閘門比對跑套件前後的主 checkout `.claude/state`**：閘門在持有名額期間於跑套件前後各取一次狀態目錄快照（路徑、大小、mtime、sha256），有新增、刪除或變動的檔即判本次合併失敗，輸出「測試寫入了主 checkout 的狀態檔」與檔名，ref 不推進。他線 SessionStart hook 隨時改寫的 `last-session-start.marker` 列入排除清單，不造成誤紅。
- **worktree merge 送閘前比對 where.files**：`worktree merge <票號>` 預檢時以 `git diff --name-only main...分支` 對照票的 where.files（目錄條目涵蓋其下檔案，票自身 md 不計），有漏列時印出漏列檔案與 `ticket track set-where` 補登命令。只提示，不改結束碼；`--pre-acceptance` 同樣執行。讀不到票或以 `--branch` 合併時略過並寫 worktree-merge.log。
- **`hook_base.get_target_root(file_path)`**：同 repo 的絕對路徑回其所屬 checkout 根；他 repo、相對路徑、解析失敗回 `get_project_root()`。檔案不在任何 repo 時只寫 debug，解析例外時回退並寫 warning 與 stderr；含 `..` 的路徑先正規化。自建 hook 要依編輯目標所屬 checkout 讀設定時使用。
- **合併閘門持有名額期間，reference-transaction 守衛阻擋非豁免檔推進閘門的目標分支**：持有者判定限同 repo（持有者的工作目錄與本次交易的 git common dir 相同）；解析持有者目錄時清除 git 本地環境變數（`GIT_DIR` 等），不繼承交易 repo 的設定；無法解析時放行並寫 stderr 與日誌。逃生閥 `MERGE_GATE_HOLDER_BYPASS_REASON=<理由>`。`parallel-dispatch.md` 規則 7a 改由本守衛強制。
- **合併閘門 CAS 重試：main 只被豁免路徑推進時不耗重試預算**：寫入 main 前 main 已前進、且前進的改動全在豁免路徑（票面等）時，這次重試不計入一般次數與牆鐘預算、不退避，改受獨立上限：200 次或牆鐘 600 秒（自第一次豁免重試起算）。豁免重試沿用前一次的合併前檢查結果，不重跑；每次嘗試的耗時與視窗內推進次數寫 stderr 與 `.claude/logs/worktree-merge.log`。
- **合併閘門清除自己的快照殘留**（tarrragon/claude#156）：閘門收到 SIGHUP 時改走中斷清理；啟動時清掃 `merge-gate-*` 快照中建立行程 pid 已不存在者，並寫警告。worktree SKILL〈合併前全套件〉補長時間送閘做法：預期超過 600 秒的 `worktree merge` 用 Bash 工具的 `run_in_background: true`，以輸出檔末行的 rc 判成敗；需要中止時送 SIGTERM，不用 `kill -9`。
- **`worktree/scripts/test_subset.py` 本機命令入口**：`python3 <checkout>/.claude/skills/worktree/scripts/test_subset.py --root <checkout> <改動檔...>` 印出合併閘門會選的測試檔（與閘門同一個選法）。
- **合併前的接行偵測加入反向變體：一行被切成兩行**：Edit 插入時把原本一行切成相鄰兩行、使程式或表格列斷裂時，輸出 `py-split` 警告。括號內的合法拆行不報。仍只警告，`LINE_JOIN_SCAN=off` 可關閉。
- **`ticket track complete` 執行時重判 Phase 4 審查證據與 ANA 的 `multi_view_status`**：同一條命令先寫票面再 complete 時，hook 讀到的是寫入前的票面；CLI 改在執行期讀寫入後的票面再判一次，有缺項時輸出警告。`--force` 時不判。
- **`ticket track dispatch` 預檢 where.files 是否涵蓋測試路徑**：acceptance 要求測試，而 where.files 沒有任何測試路徑時，stderr 印 `[WARNING]`，不阻擋。
- **結案前提在派發與認領時就顯示**：`ticket track dispatch` 產出的骨架，IMP 加一行 Phase 4 多視角審查要求，ANA 加一行結案閘門必填項；認領觸及 hooks 的 IMP 票時，`claim` 列出 hook 票的結案前提。原本這些要到 complete 才被擋下。
- **where.files 沒有任何寫入條目時提示**（tarrragon/claude#55 的觀測）：`ticket create` 與 `ticket track set-where` 寫入後，where.files 非空但全為 `::read` 時印出提示：`ticket track commit` 會以「未宣告任何寫入路徑」拒絕提交，要提交產出就在路徑後加 `::write`。
- **`project-init adopt <框架來源>`：導入框架前先偵測既有檔案**：把框架 clone 到暫存區，比對專案的 `.claude/` 與根目錄 `CLAUDE.md`。

  | 比對結果 | 處置 |
  |---|---|
  | 同名、內容不同 | 印出差異，中止且不寫入任何檔（exit 2） |
  | 同名的 `settings.json`／`settings.local.json` | 列為需手動合併，中止（exit 2） |
  | 專案自訂、框架沒有 | 留在原位，登記到 `.claude/sync-preserve.yaml` |
  | 同名同內容 | 不動 |

  沒有衝突才複製框架內容；clone 失敗 exit 1。
- **multi-session-orchestration 1.29.0〈行為變更的判準與分級〉補七項檢查點**：完整檢查點在新檔 `references/behavior-change-checkpoints.md`；放寬類變更拆成多張票時，補償控制先行合入，且規則改文與放寬同批（`pm-rules/task-splitting.md` 同步）。
- **parallel-evaluation 1.4.0 派發前兩項檢查**：`references/lens-prompts.md` 新增跨情境必填欄「受影響平台」，改動觸及路徑、檔案系統、shell、換行時逐項回答 Windows Git Bash 的行為；SKILL.md 新增「審查者能力核對」，要讀 commit diff 的視角只派有 Bash 的代理人。
- **兩則 error-pattern**：
  - `.claude/error-patterns/test/TEST-LLM-006.md`：修改驗證機制自身的行為時，以該機制驗證這次修改會有盲點（例：守衛在閘門內攔下閘門自己的測試）。
  - `.claude/error-patterns/process-compliance/PC-LLM-058.md`：背景任務以 `; echo rc=$?` 收尾時，任務通知的結束碼是 echo 的，掩蓋被包裝命令的失敗；`references/bash-tool-usage-details.md` 同步補寫法。

### 遷移步驟

- **自建腳本或工具若由票號前綴推導版本或票檔路徑**：改讀 frontmatter `version`，或掃描 `docs/work-logs/` 下所有 `tickets/` 目錄（見〈收緊〉第 1 項）。
- **進行中的 IMP 票**：complete 前確認 Solution 有 Phase 4 審查證據；沒有做多視角審查的票，加一行 `Phase 4 審查豁免：<類別>：<理由>`，否則 complete 會被擋。
- **專案自建的 error-pattern**：升級後索引表在 `.claude/error-patterns/INDEX.md`。曾在 `README.md`「現有模式」表加過自建 pattern 列的專案，pull 後執行 `uv run .claude/skills/error-pattern/lib/readme_index.py sync --write`，把目錄裡有、`INDEX.md` 沒有的列補進去；三方合併若在 `README.md` 留下舊索引表或衝突，以上游版本為準。專案自己的 `.gitattributes` 若對 `error-patterns/README.md` 設了 `merge=union`，改掛 `INDEX.md`。
- **自建 hook 或腳本**：匯入 `lib.common_functions.setup_project_environment` 者改為自行取路徑（函式已移除）；命令或文件寫 `git add .claude`（不帶尾斜線）者改為列舉具體檔案，或照 `commands/sync-pull.md` 的清單寫法；測試命令以 shell 變數指定目標者改包 `run-with-timeout.py`。
- **讀派發紀錄的自建工具**：輪替封存改為 `agent-dispatch.<N>.jsonl.old`，改讀 `agent-dispatch*.jsonl*`。
- **在主 checkout 修改 `.claude/lib`、`.claude/hooks` 的 .py**：改以 `/worktree create` 建 linked worktree 後修改。

### Known issues
- **跨 clone 撞號後沒有改號命令**：`ticket migrate` 不再發新票號，兩個 clone 各自建出同號票時，沒有改號路徑。遇到時不要手動改號，兩張票都保留並回報 tarrragon/claude#110（處置見 `.claude/README.md`〈多個 clone 同時建票〉）。不需協調即不撞號的票號格式與改號命令已建票，列入下一個 minor 的候選池。
- **`ticket migrate --help` 仍列出 `--reserve-id`、`--force-overwrite`**：兩者已不再有作用，傳入只在 stderr 提示。已建票，列入下一個 minor 的候選池。
- **`ticket migrate` 搬入的票會推高目標版本的新票序號**：搬入的票保留原前綴，但 `ticket create` 取號時仍計入其序號，目標版本的新票序號因此跳號（不會撞號）。已建票，列入下一個 minor 的候選池。
- **bash-git-add-broad-guard 仍不檢查 `--pathspec-from-file` 清單的範圍**：清單條目全為具體檔案即放行，全量列舉的清單效果等同 `git add -A`。照 `commands/sync-pull.md` 的寫法不受影響。已建票，列入下一個 minor 的候選池。
- **守衛收到 MSYS 形式的絕對清單路徑時仍讀不到**：本版只正規化 `git -C` 的目錄；Windows Git Bash 上 `--pathspec-from-file=/tmp/...` 仍會被判為廣域，清單請用 repo 根目錄的相對路徑。已建票，列入下一個 minor 的候選池。
- **3.8.1 列出的其他三項本版未處理**：hook-dispatcher 逾時不執行 finally、推送者角色以 `CLAUDE.md` 文字判定、空 `todolist.yaml` 的提示。

## [3.8.1] - 2026-12-09

3.7.0 與 3.8.0 發版後回饋中承諾未達成的修補，加上推送前的推送者角色檢查。3.8.0 由一個 consumer 專案推上發佈庫，主控方事後承認為已發布版本並收入；本版起推送腳本拒絕非主控方推送。

### 對 consumer 的影響

#### 修正
- **sync-pull 收尾的整批提交不再被守衛擋下**（tarrragon/claude#54）：`commands/sync-pull.md`〈pull 後檢查清單〉第 4 步改為兩個獨立的 Bash 呼叫，先以 `git ls-files -z -m -d -o --exclude-standard -- .claude ':(exclude).claude/.sync-conflicts' > sync-pull-paths.lst` 產出清單，再以 `git add --pathspec-from-file=sync-pull-paths.lst --pathspec-file-nul` 提交；兩個呼叫都在 repo 根目錄執行，commit 後刪除清單檔。bash-git-add-broad-guard 讀取清單檔內容，全為具體檔案才放行。清單用 repo 根目錄的相對路徑：Windows Git Bash 上守衛讀不到 `/tmp/...` 這類 MSYS 路徑，會判為廣域而阻擋。
- **sync-pull 的三方合併處理換行轉換**（tarrragon/claude#158）：Windows 以 CRLF 檢出時，上游刪除不再被靜默保留，上游修改不再變成假衝突。本地檔為 CRLF、base 與上游都沒有 CR 時，先正規化再合併，保留本地時回傳原始位元組。
- **`todolist.yaml` 為空檔或只有註解時，`ticket create` 不再崩潰**（ticket 2.55.5，tarrragon/claude#55 的觀測）：原本拋 AttributeError，現在走既有的「版本未偵測」提示。
- **reference-transaction shim 在 git 2.39 等版本不再讓測試紅燈**（tarrragon/claude#135）：這些版本在 update-ref 時多送一行 HEAD，快速路徑因此永不命中。shim 現在略過 old/new 與預驗證值相同的 HEAD 行，其餘行仍須與預驗證值全等。shim 版本升為 5，下次 SessionStart 自動重產。
- **沒有 SIGALRM 的平台（Windows）上，hook-dispatcher 不再全數退回子程序**（tarrragon/claude#161）：改由看門狗執行緒限時，在行程內執行 hook，每次 Bash 不再多出 20～60 秒。任一 hook 逾時時，分派器以 exit 2 結束並阻擋這次工具呼叫，同批其他 hook 一併結束。
- **error-pattern 的兩個鎖檔列入 sync 排除清單**（tarrragon/claude#151）：`.allocator.lock`、`.readme-index.lock` 不再隨 sync 傳播，gitignore 檢查的必要條目也含這兩檔。
- **doc 的版號住址一致**：3.8.0 的 doc 只把 SKILL.md 升到 1.27.5，`pyproject.toml`、`doc_system/__init__.py`、`uv.lock` 仍為 1.27.4，拉取 3.8.0 後跑 hooks 套件會在 `test_skill_version_diff` 紅燈。本版三處補到 1.27.5。

#### 收緊
- **sync-claude-push 推送前檢查推送者是否為框架主控方**（`commands/sync-push.md`〈推送者角色檢查〉）：

  | 專案根目錄的 `CLAUDE.md` | 改動前 | 改動後 |
  |---|---|---|
  | 含主控方宣告，如「本 repo 是框架的主控方」「本專案為框架主控方」（「框架」兩字必填，「的」可省） | 推送 | 推送（不變）；`--dry-run` 印出角色判定 |
  | 沒有這類宣告，或為否定句 | 推送，版號取自本地 `.claude/VERSION` | exit 1，不 clone、不建 commit、不打 tag |
  | 缺檔或不是 UTF-8 | 推送 | exit 1（fail-closed） |

  consumer 回報框架問題改走 framework issue；宣告為某 skill 開發上游的 consumer 改用 `skill-sync push`。

### 遷移步驟

- sync-pull 第 4 步的整批提交改用上述兩個呼叫的寫法。
- 曾因 #135 暫停 hooks 或 ticket 套件的專案：下次 SessionStart 重產 shim 後（`.git/hooks/reference-transaction` 內為 `shim-version: 5`），重跑兩個受影響的測試，綠燈即可解除暫停。
- 曾在 Windows 上 pull、上游刪除被靜默保留的專案：以 `sync-claude-pull.py --audit` 列出本地有、上游沒有的檔（唯讀，不自動刪除），再依 `commands/sync-pull.md`〈孤兒稽核（--audit）〉逐項判別；確認是上游已刪除的殘留就手動移除。

### Known issues

- **bash-git-add-broad-guard 對 `--pathspec-from-file` 清單只檢查條目是否為具體檔案，不檢查範圍**：全量列舉的清單效果等同 `git add -A`；同一命令內改寫已存在的舊清單時，守衛讀到的是舊內容；不帶 `--pathspec-file-nul` 且以 CRLF 換行的清單，條目尾端的 CR 會讓目錄條目被當成檔案。命令列 `git add .claude`（不加尾斜線）也不會被擋。照 sync-pull.md 的寫法（NUL 分隔、兩個呼叫、commit 後刪清單）不受影響。已建票，列入下一個 minor 的候選池。
- **守衛收到 MSYS 形式的絕對清單路徑時讀不到**：Windows Git Bash 上 `--pathspec-from-file=/tmp/...` 仍會被判為廣域；清單請用 repo 根目錄的相對路徑。已建票，列入下一個 minor 的候選池。
- **hook-dispatcher 在沒有 SIGALRM 的平台逾時時直接結束行程**：不執行 finally、不 flush，hook 寫到一半的檔與暫存檔可能留下。已建票，列入下一個 minor 的候選池。
- **sync-pull 的換行處理以整檔判定**：本地檔混用 CRLF 與 LF 時，合併結果會整檔轉成 CRLF。已建票，列入下一個 minor 的候選池。
- **推送者角色以 `CLAUDE.md` 的文字判定**：consumer 的 `CLAUDE.md` 若引述主控方宣告句（例如範例或說明），會被判為主控方。已建票，列入下一個 minor 的候選池。
- **空 `todolist.yaml` 的提示只說「把目標版本標為 status: active」**：空檔沒有版本可標，先在 `todolist.yaml` 登記第一個版本。已建票，列入下一個 minor 的候選池。

## [3.8.0] - 2026-12-05

本版主題「UI 先行開發流程」：新增編排 skill，把「已有原型、先定畫面再推 spec」的新專案流程串起來，並補上規格完成後與草圖的對照檢查。

### 對 consumer 的影響

#### 新增
- **`ui-first-development` skill 1.2.0**：新專案已有原型、產品主體是畫面時，依序走產品背景、頁面清單與形態因素提案、WRAP 決策、視覺世界、逐頁版型、各頁狀態草圖、回饋回寫、token、UX 審查、元件契約、規格對照檢查、其餘技術選型、設計定稿，再以 `doc` 建提案交回 `version-bootstrap`。內含〈規格完成後的對照檢查〉（數值出處、估值不當定值、形態差異、世界規則對草圖、決策記錄對草圖、草圖沒畫到）與〈下游發現問題時的回退〉表。附實證案例 `references/case-study.md`。
- **error-pattern PC-GTR-002**：缺席型審查 finding 只查被點名的檔案就判定，揭露其實在同一變更的另一個檔案。`_project-registry.yaml` 登錄代號 GTR。

#### 調整
- **`version-bootstrap` 1.7.12**：開頭新增〈入口分流〉一句，新專案已有原型、產品主體是畫面者先走 `ui-first-development`。
- **`saas-tech-selection` 1.15.2**：Stage 0 交付形態 gate 段末加反向分流句。
- **`component-contract-design` 3.36.1**：路徑 B〈輸入形態〉新增 HTML 草圖加 surface brief 一列，並補 flex／grid 版面與 brief 未涵蓋草圖的處置。
- **`multi-round-review` 2.63.0**：產出契約新增「缺席型 finding 附查過的範圍」。
- **`doc` 1.27.5、`skill-design-guide` 1.30.1、`tdd` 2.17.3**：各一行加 `skill-residue-exempt` 標記。推送前殘留檢查以專案根解析 skill 內的相對路徑，把兩處存在的檔案與一處示意路徑誤判為不存在；內容不變。

## [3.7.0] - 2026-12-04

本版主題「規則條文與 skill 體系」：自動載入的規則量收斂到 45k tokens 預算內、規則條文與 hook 的雙向同步檢查、dart-* skill 重組為通用判準加語言包、15 支 SKILL.md 收斂到 5k tokens 以內，以及多 session 分線時線的義務與停擺訊號。

### 對 consumer 的影響

#### 收緊
- **complete 時，Phase 4 結論寫「技術債務=發現」卻沒有票號即阻擋**（phase4-decision-enforcement-hook；`pm-rules/verification-framework.md` 2.4.0〈complete 前置條件〉新增「Phase 4 發現未追蹤」列）：

  | 輸入（`ticket track complete <id>`） | 改動前 | 改動後 |
  |---|---|---|
  | Phase 4 結論範圍內有「技術債務=發現」（`=`、`：` 等寫法皆算），同行沒有票號，frontmatter `spawned_tickets` 也是空的 | 放行 | exit 2，stderr 列出命中行，提示以 `ticket create --version <後續版本> --source-ticket <id>` 建票、把票號寫進該行後再 complete |
  | 同上，但同行有票號，或 `spawned_tickets` 有值 | 放行 | 放行（不變） |
  | 只出現在 Phase 4 結論範圍外（引述、hook 日誌引文、討論段落），或該行帶有效的 `PC-093-exempt` 標記 | 放行 | 放行 |

  Phase 4 結論範圍：標題含「自檢結果」或「Phase 4」的章節（到下一個標題或 `---` 為止），以及形如 `Phase 4 評估：`、`重構需要=` 的行；frontmatter、code fence、註解、Context Bundle、`[ref]` 行不掃。延後詞表另新增「留後續」「留待後續」：`ticket track phase <id> phase4` 命中即 exit 2，同行有票號不命中；complete 前與其他延後詞一樣只警告。
- **bash 寫入守衛先展開同一命令內的變數賦值再判定**（`lib/bash_write_targets.py`，影響 bash-write-boundary-guard）：

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | 不加引號的 heredoc 本體，以同一命令賦值的變數組成受限路徑（例：`W=<路徑>` 之後，heredoc 內的 python 寫入 `$W/.claude/lib/x.py`） | 放行 | 展開後判定，寫入受限路徑即阻擋 |
  | 雙引號的 `python -c "..."`，原始碼以同一命令賦值的變數組成受限路徑 | 放行 | 展開後判定，阻擋 |
  | 加引號的 heredoc（`<<'EOF'`）、單引號的 `python -c '...'` | 依字面判定 | 不變 |
  | 變數不是在同一命令賦值 | 放行 | 不變 |

  展開出的可能值超過上限時，走阻擋側。
- **bash-edit-guard 擋下目標不可常數化、寫入 ticket md 的 `Path.open`**：

  | 輸入（`python -c` 或 heredoc 內的 `.open()`） | 改動前 | 改動後 |
  |---|---|---|
  | 寫入模式 `a`／`w`／`x`／`r+`，目標不可常數化，命令含 ticket md 目錄字面（`docs/work-logs/**/tickets/`） | 放行 | 阻擋 |
  | 模式 `r`／`rb`，或命令不含 ticket md 目錄字面 | 放行 | 不變 |
  | 目錄以多段字串拼接、命令中沒有完整字面 | 放行 | 仍放行 |

- **`ticket migrate` 拒絕搬移帶 `scope_blocker` 的票**（ticket 2.54.6）：單張與批次模式遇到 `scope_blocker` 有值的票，印出票號與理由，rc 1；新增 `--allow-scope-blocker` 明示放行，`--dry-run` 同樣列出被擋的票。批次中被擋的票計為失敗，其餘照常搬移；有子孫的票只檢查根票。
- **`ticket track batch-complete` 補上未完成 children 檢查**（ticket 2.55.1）：比照單張 `complete`，父票有非終態 children 時該張失敗，其餘照常處理；同一批中排在父票之前且已成功的子票計入判定。批次沒有 `--force`，需要旁路時改用單張 `complete --force`。
- **規則條文新增的要求**（沒有執行機制，由 PM 自律）：
  - 擔任「線」的 session 依 `pm-rules/parallel-dispatch.md`〈分線時線的義務（強制）〉的 12 條執行；新增第 12 條：回合結束時佇列還有可做的票就續做，不能續做時在所持票寫等用戶或等候標記並傳訊主控。multi-session-orchestration 1.28.0 改為引用該節條號，並新增等候標記 `**等候**：<對象>｜<事項>` 與解除行 `**等候解除**：<結果>`，與等用戶標記分開判定。
  - minor 規劃的候選池分診要寫影響分級（第一至第三級）；第一級的 priority 不低於 P2，以 `ticket track set-priority` 校正後，才做〈收斂〉規則 5 的比例截斷（`version-progression.md`〈候選池分診的影響分級〉）。
  - 分診與範圍建議的分區輸出附加總核對列，合計與輸入張數不符時不交件（同檔〈分診與範圍建議的加總核對〉）。
  - 凍結時搬出的張數，一律在遷移設定檔定稿後以計數命令產生，不手寫（同檔〈搬出張數由遷移設定檔計數產生〉）。
  - 凍結前票面已寫明本版實作的 ANA，落地票以 `--parent <ANA-ID>` 建在本版；其他 ANA 照舊建在後續版本（同檔〈規劃票與 ANA 落地的版本歸屬〉，`ticket-lifecycle.md` 與 `rules/core/quality-baseline.md` 規則 5 同步）。凍結前核對表新增「寫明本版落地的 ANA」一列。
  - patch 的發版來源判定改為以 `git log` 逐筆歸屬 commit（本 patch 的修正／上一版的發版後續／其他），有「其他」類才從維護 worktree 發（同檔〈patch 的發版來源〉）。
  - 開版前，主控以 `ListAgents` 確認沒有待回收的 named agent（同檔「開版前的殘留確認」）。
  - 規則或 SKILL 條文的行為變更（放寬、改判準、改步驟），commit 前回查 `.claude/hooks/` 的訊息與判定是否跟著改（`pm-rules/skill-cli-sync-check.md`、`references/skill-cli-sync-check-rules.md`）；hook 的提醒與阻擋訊息標明所依據的規則路徑（`references/hook-architect-technical-reference.md`）。
  - version-release〈三步驟發布流程〉在 Pre-flight 之前列出版本檢討（人工確認項，CLI 不檢查；version-release 3.1.1）。

#### 放寬
- **skip-gate 新增豁免「設定或靜態盤點檢查紅燈」**（`pm-rules/skip-gate.md` 2.8.0；multi-session-orchestration 1.28.1 §3〈閘門紅燈〉同步）：

  | 閘門紅燈 | 改動前 | 改動後 |
  |---|---|---|
  | 測試只掃設定檔、註冊表或清單（不執行被測行為），錯誤訊息逐字指出違反的常數或欄位、要求的值與所在檔案（例：hook 註冊 timeout 低於下限）；修正只改本分支新增或修改的那個值或補一列，不改檢查的門檻或判準；重跑同一閘門轉綠；票面記錄紅燈原文與修正 | 派 incident-responder | 不派，直接修正並記錄 |
  | 上列任一條件不成立 | 派 incident-responder | 不變 |

- **bash-write-boundary-guard 讀得到以變數組成路徑的腳本**：

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | 同一命令先賦值 `W=<路徑>`，再執行 `$W/<腳本>`（例：經 `run-with-timeout.py` 包裝），argv 含 `.claude` 路徑 | 讀不到腳本，依 argv 線索阻擋 | 展開後讀取腳本內容判定，腳本沒有寫入受限路徑即放行 |
  | 展開後讀不到腳本，或展開值超過上限 | 阻擋 | 阻擋（不變） |
  | 命令替換（`W=$(pwd)`）、未定義的變數、字面路徑 | 依現行判定 | 不變 |

- **hooks-test-gate：總預算在執行途中耗盡造成的單檔逾時，改判 unverified**：commit 觸及 `.claude/hooks/*.py` 時跑對應測試，單檔上限 60 秒、總預算 100 秒。

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | 單檔逾時，且該檔時限已被剩餘預算截短（不足 60 秒） | 判逾時紅燈，阻擋 commit | 判 unverified（「總預算耗盡於執行途中」），不阻擋 |
  | 單檔在完整 60 秒時限內逾時 | 紅燈 | 不變 |

#### 新增
- **語言包：code-quality、domain-modeling 兩個新 skill，test-assertion-design 加 Dart 語言包**（skill-design-guide 1.29.0〈語言包目錄規範〉）：語言專屬知識放 `<主題 skill>/references/<語言>.md`，`SKILL.md` 只放跨語言的通用核心並列〈語言包〉表。
  - code-quality 1.3.0：通用核心是「必接線依賴與接線測試配對」。語言包：Go（`references/go.md`，由 fennel-go-developer 的 Go 規範與 `references/quality-go.md` 合併，後者刪除）、Flutter（`references/flutter.md`，收 parsley〈Flutter 技術知識庫〉、sumac〈常見問題解決方案〉、clove 的 Flutter／Dart 安全檢查）、Flutter 狀態管理（`references/flutter-state-management.md`，自 dart-provider-architecture 搬入）。
  - domain-modeling 1.0.0：自 dart-domain-modeling 拆出，`SKILL.md` 收跨語言判準，`references/dart.md` 收 `copyWith`、freezed 寫法。
  - test-assertion-design 1.10.0：併入 dart-test-async-guardian，新增核心判準 `references/async-resource-cleanup.md`、Dart 語言包 `references/dart.md` 與 `references/dart-async-cleanup-patterns.md`；`scripts/async_resource_scanner.py` 與 `hooks/pre-test-scan.py` 移入，`hook-dispatch-registry.json` 的註冊路徑同步。
  - 代理人：fennel、parsley、sumac、clove 的語言知識改為一行路由，`tools` 加 `Skill`；cinnamon 的交接對象改為「Phase 3b 語言代理人」。子代理人要讀語言包，`tools` 須含 `Skill` 或以 `skills:` 預載。
- **data-analysis-reporting skill**（1.1.0）：報表數字一律由驗證過的固定工具計算，AI 負責釐清需求、寫工具、查核與敘述；附數字出處檢查腳本 `scripts/check_number_provenance.py`。與 business-analysis（1.5.1）互相路由：從原始資料重算數字用 data-analysis-reporting，判讀公司財報用 business-analysis。
- **`ticket track set-lineage <id>`**（ticket 2.55.0）：事後設定或清除 `source_ticket`、`discovered_during`、`dispatch_reason`（`--source-ticket`／`--discovered-during`／`--dispatch-reason` 與各自的 `--clear-*`）。前兩欄的值須指向存在的票，不存在即拒絕且不寫入。原本這三欄填錯只能 close 重建。
- **`version-release start` 開頭加殘留檢查**（version-release 3.2.0）：盤點上一版留下的三類殘留，每項印出判讀依據；任一項失敗只回報，不中止開版。`--dry-run` 只列不清。

  | 類別 | 清理條件（全部成立才清） | 清理方式 |
  |---|---|---|
  | `feat/<票號>` worktree | 領先 main 0 個 commit、無未提交變更、所屬票為 completed 或 closed | `git worktree remove` 後 `git branch -d` |
  | 沒有 worktree 的本地分支（main 以外，不限 `feat/`） | 領先 main 0 個 commit | `git branch -d`，git 拒刪時回報 |
  | 合併閘門快照（`merge-gate-<commit>-<pid>`） | 建立程序的 pid 已不在才列為可清 | 只列出，不清 |

- **commit-exec-bit-consistency-hook**：`git commit` 前比對 staged 新增或修改檔的 shebang 與 index mode，有 shebang 卻是 100644 時提示 +x，沒有 shebang 卻是 100755 時提示 -x。以 additionalContext 提示，不阻擋；判準共用 `lib/executable_bits.has_shebang`。經 `hook-dispatch-registry.json` 的 PreToolUse:Bash 群組註冊，不需改 `settings.json`。
- **skill-cli-sync-check-hook 反向對照**：commit 改到 `.claude/rules/`、`.claude/pm-rules/` 或任一 `SKILL.md` 時，列出原始碼引用該檔路徑的 hook（additionalContext 的 INFO，不受 commit type 限制，不阻擋）。
- **line-board「閒置無進度」訊號**（line-board 0.16.0）：線的 session 為 idle 超過門檻、佇列有未完成的票、沒有等用戶項、未完成的票也都沒有等候標記時，看板線標題標 `［閒置無進度 <n> 分］`，`line_status` 列過期項「閒置無進度」。門檻預設 30 分鐘，可在主 checkout 的 `.claude/project-integration/multi-session.json` 以 `idleNoProgressMinutes` 覆寫。
- **sync-pull 的框架通道略過帶 `.skill-sync-override` 的 skill**（tarrragon/claude#50）：full overlay、三方合併、過時檔清理、overlay 預覽四條路徑都整個 skill 略過，與 `skill-sync pull <name>` 拒絕帶標記的 skill 一致。結尾列出 `[OVERRIDE]` 清單（skill 名、標記路徑）與逃生指令 `skill-sync pull <name> --discard-local`；結束碼不變。
- **framework-issue `feedback` 的界線納入上一次回饋檢查的時間**（framework-issue 2.14.0，主控方發版後用）：每次成功執行把執行時間寫入狀態檔（預設 `docs/framework-feedback-check.json`，`--state` 覆寫，`--no-record` 不寫）；上一次檢查早於上一版 tag 時，界線改取上一次檢查的時間。原本上一次檢查之後、上一版發版之前抵達的回報，兩次檢查都不涵蓋。狀態檔讀不到或內容壞掉時警告並退回只看 tag。
- **`lib/scan_count.py`**：`python scan_count.py PATTERN FILE...`，全部讀到時印命中行數、exit 0；任一檔不存在或讀不到時 exit 3，stderr 列出該檔，不印計數，用來區分「零命中」與「沒掃到」。`references/agent-self-check-template.md` 與 IMP-GPD-023 改指向它。
- **agent-self-check-template 新增類別 D「主張前查證」**：D1 引用的對象存在且相符、D2 掃描與計數、D3 改檔後檢查實際變更、D4 否定性主張、D5 主張強度不超過證據、D6 收尾宣告完整。
- **references 新增的內容**：
  - `hook-system-operations.md`〈執行期驗證的 fixture 建置要件〉：cwd 在 linked worktree 內時須設 `HOOK_TEST_ISOLATION=1`，否則 fixture 被忽略；部分 hook 對 `/tmp`、scratchpad 下的路徑直接放行，fixture 不要放在那裡。`ticket create` 的 hook 類驗收範本改指向該節。
  - `agent-authoring-guide.md`：Bash allow 規則的撰寫判準（不用中段萬用字元、不放行發佈類子命令）。
  - `test-assertion-design-details.md`：鑑別力對照換回舊版前先提交，以提交點還原。
  - `tool-output-trust-details.md`：規則 1 的時間戳實例，與 `date` 寫在同一命令裡的時間是預測值，要先單獨執行 `date`。
  - `bash-tool-usage-details.md`：zsh 的管線結束碼是 `pipestatus`（索引從 1 起），沒有 `PIPESTATUS`；`path`、`status`、`pipestatus`、`argv` 等 zsh 特殊參數不可作迴圈變數或一般變數名（`for path in ...` 會覆寫 `PATH`）。
- **新增的 error-pattern**：ARCH-LLM-002（多個 checkout 共用同步紀錄後，「在紀錄內」不再代表相對本 checkout 未變）、IMP-LLM-021（以「讀不出 A 的特徵」推論為 B 類別，解析失敗落入豁免分支）。PC-142（案例 6、7）、PC-LLM-007（第三次實例）、PC-BAL-008（實證十）、TEST-BAL-001（交付物自己規定的輸入格式造成誤報）補了實例。索引見 `.claude/error-patterns/README.md`。

#### 修正
- **needs-context-listener-hook 認得 `--section=NeedsContext` 與旗標寫在票號之前的寫法**（ticket 2.55.3，tarrragon/claude#80）：原本以固定六個 token 的視窗比對，這兩種寫法寫入成功卻不通知 PM；改依 argparse 語意解析 `append-log` 參數。既有寫法、其他 section、寫入失敗、佔位符 ID 的判定不變。
- **acceptance-gate 的多票命令併入各張的 `--force` 旁路清單**（ticket 2.55.4）：`complete 子 ; complete 父 --force` 都放行時，父票旁路的 children 清單原本被首張結果遮蔽，模型看不到；現在併入輸出，行首標票號。有擋取擋的行為不變。
- **skill-sync pull 刪除遠端已刪、本地未改的檔**（skill-sync 1.29.0）：

  | 本地多出的檔 | 改動前 | 改動後 |
  |---|---|---|
  | 發佈庫歷史出現過該路徑，本地內容等於其中任一版 | 保留，報告持續列 `[SHOULD PULL]` | 刪除，預覽列 `[DEL]` |
  | 發佈庫歷史出現過該路徑，本地改過 | 保留 | 保留，預覽列 `[KEEP]` |
  | 發佈庫歷史從未出現 | 保留 | 保留（不變） |
  | 歷史查詢失敗 | 保留 | 全數保留並寫 stderr |

  只有刪除、沒有新增與修改時，不再回報 up to date。帶 `--force` 時先看 `[DEL]` 清單。
- **在 worktree 內 skill-sync pull 之後，main 不再把已收入的 skill 判為 CONFLICT**（skill-sync 1.30.0）：同步歷史改存 git common dir 的 `skill-sync/sync-history.json`（每個 skill 一串已同步的雜湊，新在後，上限 50），所有 worktree 與主 checkout 讀寫同一份；各 checkout 仍寫自己的 `.skill-sync-base`。local 在共用清單內時依清單判方向；不在清單內時只看本 checkout 的 `.skill-sync-base`，因為共用清單不能證明遠端相對本 checkout 沒動過（ARCH-LLM-002）。既有的 `.skill-sync-base` 視為清單最舊的一筆；非 git 環境維持舊行為。
- **版號一致性檢查接受只有頂層 `version:` 的外部格式**（`lib/skill_version_diff.py`，sync-pull、sync-push、skill-sync 共用；skill-design-guide 1.30.0）：

  | SKILL.md frontmatter | 改動前 | 改動後 |
  |---|---|---|
  | 只有頂層 `version:`，沒有 `metadata` 鍵（第三方維護的 skill，例：impeccable） | 判缺權威、缺 CHANGELOG，紅燈 | 以頂層 `version` 為權威，不比對衍生住址、不要求 CHANGELOG |
  | 有 `metadata` 鍵，但讀不出 `metadata.version` | 紅燈 | 紅燈（不視為外部格式） |
  | 兩者皆無 | 紅燈 | 紅燈 |
  | 有 `metadata.version`、缺 CHANGELOG | 紅燈 | 紅燈 |

  impeccable 撤除 3.6.0 為消紅燈在本地補的 `metadata.version` 與 `CHANGELOG.md`，回到與發佈庫相同的內容；頂層 `version` 仍是 4.10.0。
- **sync-pull 不再改 git 記為 100644 的檔的權限，也不刪受 git 追蹤的 `.claude/.github` 檔**：

  | 步驟 | 改動前 | 改動後 |
  |---|---|---|
  | 還原 shebang 執行權限 | 帶 shebang 的檔一律 +x，git 記為 100644 的檔因此產生只有權限的 diff | git index 記為 100644 的檔略過，其餘照舊 +x；非 git 環境維持舊行為 |
  | 清理舊位置 `.claude/.github` 的殘留 | 與 canonical 範本相同就刪除 | 受 git 追蹤的檔一律保留並印出（在上游 repo，它是 canonical issue 範本的來源） |

- **doc 範本產出的文件立即通過 `doc validate`**：`doc create usecase` 的佔位 flow 步驟 `next` 改為 `[]`，新建 UC 不再被判紅（`doc validate` 跑在 commit 守衛內，原本新建 UC 會被擋 commit），next 含 `{...}` 佔位符時訊息指名佔位符未填（doc 1.27.2）；domain-map 範本開頭的說明註解移到 frontmatter 之後，照範本複製後 `doc validate` 不再找不到文件（原 exit 2；doc 1.27.3）。
- **hook-registration-coverage-check 的缺可執行位判定改用 `lib/executable_bits.has_shebang`**：沒有 shebang 的檔（如 `conftest.py`）不再被報缺 +x。
- **acceptance_checkers 的路徑正規化只去字面的 `./` 前綴**：`acceptance_checker`、`experiment_artifact_checker` 原本以 `lstrip("./")` 正規化，會把 `.claude/` 開頭的點一併剝掉。
- **post-test-hook 寫 `test-duration-history.jsonl` 前先建立目錄**：目錄不存在時原本 `open` 拋出的 OSError 被吞，只留 WARNING，紀錄靜默遺失。
- **AskUserQuestion 場景 #17（complete 時有新增 error-pattern）的選項**：選項 1「建立改進 Ticket」拿掉 Recommended，只在帶有待落地的教訓時才選；新增選項 4「機械式改寫，無教訓，不建票」；標題句註明依票面判斷、不預設推薦。`pm-rules/askuserquestion-rules.md` 3.18.0、`references/askuserquestion-scene-details.md`、`references/ticket-askuserquestion-templates.md` 同步。
- **代理人定義與驗收文件不再寫死 Dart／Flutter 與 fvm 命令**（tarrragon/claude#119）：parsley、acceptance-auditor 的 flutter 命令範例改為中性寫法，並宣告專案根有 `.fvmrc` 時經 fvm 呼叫；`references/acceptance-auditor-details.md` 改引用 acceptance-auditor〈測試與分析命令的來源〉；`references/agent-dispatch-testing.md` 同步。
- **bash 規則二的 grep 白名單改為不分大小寫**（`rules/core/bash-tool-usage-rules.md` 3.17.0）：建議寫法改為 `grep -i 'warning\|error\|traceback'`。argparse 的錯誤前綴是小寫 `error:`，原本的白名單 `WARNING\|Error\|Traceback` 會把它濾掉。
- **可攜性**：tdd 2.17.1 把 `references/phase3/flutter-phase3b-flow.md` 與 `references/phase3-implementation.md` 的 19 處框架路徑改以名稱指名；business-analysis 1.5.1 改以名稱指名 data-analysis-reporting。兩者都宣告 portable，原本會被 skill-sync 推送前的可攜性閘門擋下。tdd 2.17.2 另見 Known issues。
- **失效與懸空的引用**：
  - `pm-rules/decision-tree.md` 移除指向 consumer 自建 `wrap-decision/references/project-integration/` 對應表的引用。
  - 兩處斷裂的〈〉錨點改指現行標題。
  - knowledge-carrier-allocation 方法論改指 `references/sync-mechanism-guide.md` 的新節。
  - 刪除 `references/hooks/ANALYTICS_QUICK_REF.md`、`references/hooks/README-ticket-quality-gate.md`（示例指向已不存在的 hook）；`agent-authoring-guide.md` 的 Stop hook 範例改為佔位路徑並以 `uv run --quiet` 呼叫；hook-specs 兩處以 `python3` 呼叫含 PEP 723 依賴的 hook，改為 `uv run --quiet` 或加註。
  - 在主 checkout 執行 `checkout -b`、`checkout <分支或 commit>` 的例行步驟改為 `git worktree add` 寫法（`references/code-smell-checklist.md`，以及 branch-worktree-guardian、frontend-with-playwright、requirement-protocol、version-release 的 references）。
  - 各 skill CHANGELOG 開頭的版號規則句改指 skill-design-guide〈版號規則：合併時才取號〉，原本指向不存在的「專案的 skill 同步規範」；有 CLI 套件的 skill 另列出衍生住址。

#### 其他
- **自動載入的規則量收斂到 45k tokens 預算內**：本 repo 量測，自動載入集合（`CLAUDE.md` 加 `.claude/rules/**/*.md`）由約 63.2k 降到約 44.9k tokens，主線程與子代理人每回合都少載入這些內容。做法有三項：
  - `rules/core/` 各檔與 `rules/README.md` 檔尾的版本歷史移到 `references/auto-load-version-history.md`，每檔只留一行 Last Updated。
  - 5 檔移出 `rules/core/`、改放 `pm-rules/`，不再自動載入：`pm-role.md`、`agent-definition-standard.md`、`structured-content-generation.md`、`opinionated-default-design.md`、`skill-cli-sync-check.md`。各檔的讀取時機見 `rules/README.md` 的對照表（pm-role 由主線程 PM 在 session 啟動時讀）。框架內的引用已全部改指新路徑。
  - `bash-tool-usage-rules.md` 規則七的收尾細節、邊界引言與 5 條檢查項，逐字移到 `references/bash-tool-usage-details.md`〈規則七速查：邊界與收尾〉。
- **15 支 SKILL.md 收斂到 5000 tokens 以內**（skill-body-size-check-hook 的估算式）：內容逐字外移到各 skill 的 references 並留路由，判斷標準與行為不變：skill-sync、spec、worktree、error-pattern、multi-round-review、ticket、foundation-design、saas-tech-selection、compositional-writing、test-assertion-design、version-release、doc、component-contract-design、chrome-extension-mcp-debug、version-bootstrap。dart-style-guardian 1.15.0 同樣外移兩節。
- 本版改動的 skill 版號（以 `SKILL.md` frontmatter `metadata.version` 與 v3.6.0 比對）：
  - 行為或內容變更：ticket 2.55.4、skill-sync 1.30.1、version-release 3.2.1、framework-issue 2.14.0、doc 1.27.4、line-board 0.16.0、multi-session-orchestration 1.28.1、skill-design-guide 1.30.0、test-assertion-design 1.10.1、tdd 2.17.2、business-analysis 1.5.1。
  - 新增：code-quality 1.3.0、domain-modeling 1.0.0、data-analysis-reporting 1.1.0。
  - 廢止（只留 DEPRECATED 指標）：dart-domain-modeling 1.1.0、dart-provider-architecture 2.1.0、dart-test-async-guardian 1.1.0。
  - 只收斂 SKILL.md 體量：error-pattern 1.13.1、worktree 1.12.1、spec 1.11.1、foundation-design 6.13.1、compositional-writing 1.83.1、saas-tech-selection 1.15.1、chrome-extension-mcp-debug 1.1.2、version-bootstrap 1.7.10、dart-style-guardian 1.15.0。
  - 自發佈庫收入：component-contract-design 3.35.0、multi-round-review 2.62.0、ux-design-evaluation 1.24.0、wrap-decision 2.25.0；收入後本地再進 patch（體量收斂或 CHANGELOG 開頭句），現為 3.35.1、2.62.1、1.24.1、2.25.1。
  - 只改 CHANGELOG 開頭句（內容不變）：5w1h-decision 1.3.6、agent-team 1.2.1、blank-slate-review 1.0.1、branch-worktree-guardian 1.0.4、broken-link-check 2.5.3、bulk-evaluate 1.0.1、cc-release-impact-review 1.0.2、cognitive-load-assessment 2.1.4、continuous-learning 4.2.2、dart-comment-traceability 1.0.3、data-extraction 1.0.1、decision-tree-helper 2.0.1、design-decision-framework 1.3.4、dispatch-strategy-review 1.1.1、doc-flow 1.1.2、event-flow-arbitration-design 1.2.1、evidence-driven-bugfix 2.2.2、framework-update-adaptation 1.1.1、frontend-with-playwright 0.7.1、lsp-first 1.0.2、mermaid-ascii 1.1.3、methodology-writing 1.0.2、neurodivergent-output 1.10.1、parallel-evaluation 1.3.3、pre-fix-eval 1.0.3、project-init 1.7.1、requirement-protocol 0.9.1、scope-confirmation 1.1.1、search-tools-guide 5.2.2、startup-check 1.0.1、strategic-compact 1.1.3、system-misjudgment 1.9.2、teaching-sync 2.0.2、tech-debt-capture 1.1.1、test-effectiveness 2.1.1、version-sequencing 4.0.1、zellij 1.0.1。
  - impeccable：移除 `metadata.version`（見〈修正〉），頂層 `version` 4.10.0 不變。

### 遷移步驟

1. 本地改過 `rules/core/` 的專案：檔尾的版本歷史已移到 `references/auto-load-version-history.md`，三方合併會在檔尾衝突。保留上游的單行 `Last Updated`，本地的版本紀錄移到專案自己的文件。
2. `rules/core/` 有 5 檔移到 `pm-rules/`（見〈其他〉）：
   - 專案 `CLAUDE.md`、專案規則、自訂代理人或腳本引用 `.claude/rules/core/<這 5 檔>` 的，改為 `.claude/pm-rules/<同名檔>`。
   - 專案 `CLAUDE.md` 沒有以 `@.claude/rules/README.md` 載入規則索引的，加一句：主線程 PM 在 session 啟動時讀 `.claude/pm-rules/pm-role.md`。
   - 本地改過這 5 檔的：sync-pull 後確認 `rules/core/` 下沒有留下舊檔（留下的檔會繼續被自動載入），本地修改移到 `pm-rules/` 的新路徑。
3. dart-domain-modeling、dart-provider-architecture、dart-test-async-guardian 已廢止，分別轉到 domain-modeling、code-quality（Flutter 狀態管理語言包 `references/flutter-state-management.md`）、test-assertion-design（Dart 語言包 `references/dart.md`）。專案文件、`CLAUDE.md`、自訂代理人，以及 `settings.local.json` 的 `Skill(...)` 權限提到這三個 skill 的，改為新名稱。三個目錄本版仍保留 DEPRECATED 指標。自行註冊 `.claude/skills/dart-test-async-guardian/hooks/pre-test-scan.py`（不經 `hook-dispatch-registry.json`），或直接呼叫其 `scripts/async_resource_scanner.py` 的，改指 `.claude/skills/test-assertion-design/` 下的同名檔。新建 `settings.local.json` 時，範本仍授權 `Skill(dart-test-async-guardian)`，自行改為 `Skill(test-assertion-design)`（見 Known issues）。
4. `.claude/references/quality-go.md` 已刪除：引用它的改指 code-quality skill 的 `references/go.md`。
5. 本地改過 `.claude/agents/` 或 SKILL.md 的專案：
   - fennel、parsley、sumac、clove、cinnamon、acceptance-auditor 的內文有變動，三方合併可能衝突。保留本地分叉的，仍要在 fennel、parsley、sumac、clove 的 `tools` 加 `Skill`，否則讀不到語言包；自訂代理人要讀語言包的，同樣在 `tools` 加 `Skill` 或以 `skills:` 預載。
   - 〈其他〉列的 15 支 SKILL.md 有內容外移到 references，合併時確認本地修改落在新位置。
6. 進行中的票：Phase 4 結論寫「技術債務=發現」、同行沒有票號、`spawned_tickets` 也是空的，complete 前先建後續票並把票號寫進該行。自檢結果或 Phase 4 章節裡引述了阻擋訊息等證據行的，移到獨立章節（如 `### 驗證證據`），或在該行加有效的 `PC-093-exempt` 標記（見 Known issues）。
7. 腳本或流程以 `ticket migrate` 搬移帶 `scope_blocker` 的票：加 `--allow-scope-blocker`。
8. 第一次以 3.7.0 執行 `version-release start` 前，先加 `--dry-run` 看殘留檢查的清單：領先 main 0 個 commit、沒有 worktree 的本地分支（不限 `feat/`）會被 `git branch -d` 刪除。
9. 使用 `framework-issue feedback` 的主控方：第一次執行後會產生 `docs/framework-feedback-check.json`，提交進版控；不想記錄時加 `--no-record`。
10. sync-pull 不再對 git 記為 100644 的檔補執行權限，只影響直接執行的腳本：`settings.json` 註冊的 hook 都經 `uv run` 或 `python3` 呼叫，hook-dispatcher 也以直譯器執行各支 hook，權限不影響 hook 執行。以路徑直接執行 `.claude/` 下腳本的專案，以 `git ls-files -s .claude | grep '^100644'` 列出 100644 的檔，其中帶 shebang、需要直接執行的，以 `git update-index --chmod=+x <檔>` 改為 100755 後提交；新增的 commit-exec-bit-consistency-hook 會在 commit 時提示同類不一致。

### Known issues

- **tdd 的 Flutter Phase 3b 流程命令使用框架自帶的 `run-with-timeout.py`**：`references/phase3/flutter-phase3b-flow.md` 有四行命令以 `python3 run-with-timeout.py ...` 呼叫，只寫檔名。只用 skill-sync 取用 tdd 的專案沒有這支腳本，照抄會找不到檔案；經 sync-pull 取得框架的專案，腳本在 `.claude/scripts/run-with-timeout.py`。這四行目前以殘留引用豁免標記通過推送閘門，可攜性閘門與殘留引用閘門對同一行的要求相反，尚未解決。已建票，列入下一個 minor 的候選池。
- **settings 範本仍授權已廢止的 `Skill(dart-test-async-guardian)`**：`templates/settings-local-template.json` 沒有隨廢止改為 test-assertion-design。廢止的指標檔還在，權限照樣有效；新建 `settings.local.json` 時自行改名。另有少數現行檔仍以舊名指向這三個廢止的 skill，讀到的是指標檔。已建票，列入下一個 minor 的候選池。
- **Phase 4「技術債務=發現」檢查以章節為範圍**：「自檢結果」或「Phase 4」章節裡的引述、日誌引文同樣會被當成結論而擋下 complete（PC-142 案例 7）。處置：證據行移到獨立章節，或加有效的 `PC-093-exempt` 標記。已建票，列入下一個 minor 的候選池。
- **worktree merge 在閘門紅燈、或寫入 main 中止時仍以 exit 0 結束**：只看結束碼就 complete，成果可能沒有進 main。complete 前以 `git merge-base --is-ancestor <分支的 commit> main` 確認已合入。已建票，列入下一個 minor 的候選池。
- **ticket CLI 的寫入可能沒有落成 commit**：`complete`、`set-acceptance`、`append-log` 寫入時與並行的提交互搶 HEAD，重試約 3.5 秒後放棄，Stop hook 的安全網也不接手，票面留在工作區。並行環境中寫入後以 `git status` 確認。已建票，列入下一個 minor 的候選池。
- **skill-body-size-check-hook 的估算式把表格對齊空白計入**：compositional-writing、saas-tech-selection 的 SKILL.md 是靠去掉表格對齊空白才低於 5000 tokens，以 Prettier 一類工具重新對齊表格後會回到超標。已建票，列入下一個 minor 的候選池。
- **部分 hook 以主 checkout 解析根目錄，看不到 worktree 內的變更**：以 `git -C <worktree> commit` 提交時，skill-cli-sync-check-hook 的正反向對照都不檢查；skill-description-length-check 只讀主 checkout 的 baseline。已建票，列入下一個 minor 的候選池。
- **版號一致性檢查以正則解析 frontmatter**：`metadata` 區塊以行內寫法、帶行尾註解或區塊內有空行時讀不出 `metadata.version`，誤報缺權威；sync-pull 寫回版號的一側同樣受影響。已建票，列入下一個 minor 的候選池。
- **合併閘門快照的殘留只列出、不清理**：`version-release start` 只列出建立程序已不在的快照；推送前守衛與合併提醒會把快照殘留、或建立與移除途中的 worktree 列成上千個未提交變更，提醒附「強制移除將遺失修改」，對快照照做會誤刪。已建票，列入下一個 minor 的候選池。

## [3.6.1] - 2026-12-03

3.6.0 發版後回饋的修補。

### 對 consumer 的影響

#### 修正
- **settings 範本不再產生 Claude Code 判為無效的 hooks 鍵**（tarrragon/claude#146）：`templates/settings-local-template.json` 原本把說明文字寫成 `hooks` 底下的 `_COMMENT_HOOKS` 鍵，依 README〈首次安裝〉第 4 步建立的 `settings.local.json` 會保留它，Claude Code 回報 `hooks._COMMENT_HOOKS: Unknown hook event`。範本刪除整個 `hooks` 區塊，說明併入 `_INSTRUCTIONS` 第 5 條。README 第 4 步的刪除範圍原本只列 `_README`、`_INSTRUCTIONS` 與 `permissions.allow` 內的 `_COMMENT` 字串，比範本自己的說明窄，改為「所有以 `_` 開頭的鍵，以及 `permissions.allow` 內以 `_COMMENT` 開頭的字串」。

### 遷移步驟

已依舊範本建立 `settings.local.json` 的專案：刪除其中的 `hooks._COMMENT_HOOKS`；`hooks` 區塊因此變成空物件時，連同 `hooks` 一起刪除。最上層若還留著 `_COMMENT_MCP_SERVERS` 也一併刪除。

## [3.6.0] - 2026-11-27

本版主題「代理人設計」：代理人知識的歸屬（定義檔、skill、error-pattern 的 carrier）、代理人工具（tools 欄位、Bash 改檔範圍）、名冊索引，以及 consumer 的 error-pattern 回到上游的通道。

### 對 consumer 的影響

#### 收緊
- **路徑的 `..` 段先收斂，再比對白名單**（error-pattern IMP-LLM-020）：`lib/path_permission.py` 的 `normalize_path` 先收斂 `.` 與 `..`，再剝除根前綴、比對白名單。影響 `main-thread-edit-restriction` 與 `bash-write-boundary-guard` 兩支 hook。

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | 白名單前綴後接 `../` 跳到受限路徑（例：`.claude/hooks/../../lib/a.dart`） | 前綴比對通過，放行 | 收斂為 `lib/a.dart` 後依受限路徑判定，拒絕 |
  | 收斂後跳出專案根（`../README.md`、`docs/../../x`） | 放行，或落在白名單外而未判定 | 一律拒絕，不進入白名單比對 |
  | 不含 `..` 的路徑 | 依白名單判定 | 不變 |

- **bash 寫入守衛認得 `Path(...).open(寫入模式)`**（tarrragon/claude#103）：`bash-write-boundary-guard` 處理 `python -c` 或 heredoc 內的 `.open()` 寫入時，原本只認接收者是 `Path(...)` 建構呼叫、且目標可常數化的寫法。

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | `(Path(...) / rel).open('a')`，或 `w = Path(...)` 之後 `w.open('w')`，且目標不可常數化 | 不計入寫入目標，放行 | 視為寫入且目標不明，依既有線索判定（argv、腳本內容證據），有 `.claude` 證據即阻擋 |
  | 寫入模式為 `a`／`w`／`x`／`r+`／`mode=` | 同上 | 同上 |
  | 無參數的 `.open()`、模式 `r`／`rb` | 放行 | 放行（不變） |
  | 接收者不是路徑（`f = sys.stdin; f.open('a')`）、函式參數傳入的 Path | 放行 | 放行（不變，沒有型別資訊不判定） |

- **commit 內容檢查的單支例外，不再讓其他檢查的 deny 失效**：`lib/commit_content_guards.py` 逐支隔離每個 check 的例外。

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | 同一批 check 中，一支拋例外、另一支判 deny | 例外往上拋：`commit-stage-guard-gate` 回 exit 1，`git-ref-transaction-content-guard` 由頂層 except 放行，deny 失效 | deny 保留（阻擋）；例外轉為 warn，附 check 名稱，寫 stderr 與日誌 |
  | 只有例外、沒有 deny | 放行，沒有訊號 | 放行，多一則可見的 warn |
  | `doc validate` 檢查 | 自帶 fail-open | 不變 |

- **acceptance-auditor 不再套用寫死的 Dart／Flutter 命令**（`.claude/agents/acceptance-auditor.md` 1.7.0）：Step 5 的測試與分析命令改依序取自 `.claude/` 測試入口對照表、`.claude/project-integration/merge-gate.yaml`、專案 `CLAUDE.md`。三處都讀不到命令時，該項判 SKIP 並在報告寫 NeedsContext，不再猜測命令；禁止行為新增「禁止自行猜測測試或分析命令」。非 Dart 專案原本會被套上 `dart analyze`／`flutter test`，現在改為 SKIP 加 NeedsContext。
- **規則條文新增的要求**（沒有執行機制，由 PM 自律）：
  - 派發時收到 `Agent type ... not found` 就停手回報，不改派其他代理人；session 執行中途清單變少也適用（`agent-failure-sop.md`、`agent-dispatch-template.md`；system-misjudgment 新增系統檔 AGT-1）。
  - session 啟動時，比對可派代理人清單與 `.claude/agents/*.md` 的 `name`；不完整時重開，最多 3 次，用盡後不派自訂代理人、也不改派（`pm-role-details.md`、`session-switching-sop.md`）。
  - 凍結版本前，核對票面寫明「規劃期定稿」的承諾；還沒定稿的，先交用戶裁定或改為先做 ANA（`version-progression.md`）。
  - 版本回顧時，對連續兩個 minor 零派發的代理人判定 active、reserve 或退役（`version-retrospective.md`）。
  - 大量清理類派發的刪除片段，`new_string` 不得為空，須帶保留文字並核對 hunk 的增刪行數（`agent-dispatch-template.md`）。

#### 放寬
- **subagent 可用 Bash 改檔，限 checkout 外與非受管路徑**（`rules/core/tool-selection.md` 1.4.0、`references/tool-selection-details.md`）：

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | subagent 寫 scratchpad、暫存目錄等不受守衛管的檔 | 規則要求一律用 Edit／Write | 可用 Bash，須同時遵守三項：字面替換、寫入前斷言出現次數、單檔或全部斷言後才寫入 |
  | 受管路徑（`.claude/**`、`docs/**`、ticket md、`lib/`、`test/`、`src/`） | Edit／Write | 不變 |
  | Edit／Write 被非專案來源拒絕（auto mode 等） | 停手回報 | 不變；另規定 PM 接到這類回報時，不自行補 `where.files` 代改，交用戶裁定 |

  主線程不適用此放寬。
- **sync-pull 的 `--clean` 不再過刪**：`--clean` 判定「本地刪過」原本只看 HEAD 最近一次的 A／D；pull 帶入檔案但還沒 commit 時，HEAD 最近一次仍是舊的 D，`sync-claude-push` 會把該檔當成本地刪除。現在 `sync-base.json` 記下 `base_acquired_local_head`（pull 取得 base 當下的本地 HEAD），刪除 commit 是它的祖先者不算本地刪過。欄位缺值或 SHA 無法解析時，維持舊行為。
- **git 2.31 以下不再因 `rev-parse --path-format=absolute` 輸出錯位**：`workspace-wipe-guard`、`hook_base`、`dispatch_tracker`、framework-issue 的 `section_comment.py`、`track_hook_liveness` 等呼叫點，改以相對輸出自行解析成絕對路徑。最低 git 版本仍為 2.28；git 2.30.2 已實測通過，2.28 與 2.29 未實測。
- **sync-pull 的備用解析器去除 preserve 清單項的行尾註解**：沒有 PyYAML 時，`sync-preserve.yaml` 的清單項 `- path  # 註解` 原本會把註解併入路徑，導致該路徑沒被保護；現在空白後接 `#` 才算註解，`- a#b` 仍視為路徑。

#### 新增
- **error-pattern frontmatter 新增 `carrier` 欄位**（error-pattern）：值為 `rule`／`skill:<名稱>`／`lang-pack:<skill>/<語言>`／`agent:<名稱>`／`none`。`add` 流程新增步驟 5b（三問）。新增 `lib/carrier_audit.py`，列出 carrier 已填、但目標載體不含該 pattern ID 的條目，有缺口時 exit 1。存量不回填，未填與 `none` 略過。
- **error-pattern add 加入可攜性判定與收錄請求草稿**（error-pattern、framework-issue，tarrragon/claude#145）：`add` 新增步驟 6b（在步驟 7 配號前判定可攜性；不可攜者導向 `docs/`，不配號、不寫入 `.claude/`）與步驟 10（可攜且不是主控方時，產生收錄請求草稿）。新增 `lib/intake_draft.py`，把草稿印到 stdout，缺項時 exit 1；開 issue 後在 frontmatter 加 `upstream_issue`。framework-issue 新增 `references/content-intake-request.md`，定義收錄請求的區塊序號與標題、填寫規則、編號衝突的處置。既有步驟的編號不變。
- **sync-pull 結束摘要列出 error-pattern 的上游狀態**（error-pattern）：新增 `lib/upstream_status.py`，`sync-claude-pull.py` 結束時輸出到 stderr，不影響結束碼。內容分三類：待回報（逐則附 `intake_draft.py` 指令）、同號不同內容（逐則）、已回報（總數與 issue 號）；已收錄的不列。
- **agents registry 改以（語言, 領域）索引**（tarrragon/claude#71、#72、#73；`registry.yaml`、`agents/README.md`）：頂層新增 `index`；每名代理人新增 `language`、`domain`、`tier`（active／reserve）。移除 `john-carmack`、`memory-network-builder`（定義檔保留作 DEPRECATED 重定向）；登記 `framework-issue-curator`、`impeccable-manual-edit-applier`。零派發的 clove、oregano、sassafras、project-compliance-agent、coriander、basil-event-architect、fennel-go-developer 與 mint 標為 `tier: reserve`（mint 改寫成 hook 或 script 不在本版）。`agents` 的結構不變。
- **合併閘門加入接行偵測，預設只警告**（worktree，IMP-LLM-013）：新增 `scripts/line_join_scan.py`，掃描相鄰行接合，以及 `.py` 程式行併入註解。輸出 `[合併前掃描] WARNING：疑似接行（IMP-LLM-013）<kind>｜<路徑>:<行>｜<說明>`，不改變閘門結果；環境變數 `LINE_JOIN_SCAN=off` 可關閉。偵測本身發生任何例外都放行，並寫 stderr。
- **跨版本 `ticket migrate` 保留血緣**：新 ID 為根票形式時，保留原本的 `parent_id`，並把原父票 `children` 裡的舊號改寫為新號；同版本內改號仍清為 null。
- **tdd skill 新增 `references/phase3/flutter-phase3b-flow.md`**：`parsley-flutter-developer` 定義中的五個流程章節（核心職責、Phase 3b 執行流程、與其他代理人協作、最佳實踐、成功指標）逐字移到此檔，定義原位置留一行路由。
- **新增的 error-pattern**：IMP-LLM-020、PC-LLM-056、PC-LLM-057，以及收錄 consumer 回報的 DOC-BAL-004、IMP-BAL-022、IMP-GPD-028、IMP-GPD-029、IMP-V1-007、PC-SCLK-009、PC-SCLK-010、PC-V1-015、PC-V1-016、TEST-BAL-011（tarrragon/claude#145）。IMP-LLM-008、IMP-GPD-023、PC-GPD-031 補了變體或實例。索引見 `.claude/error-patterns/README.md`。

#### 修正
- **代理人 frontmatter 的無效欄位**：basil-event-architect、bay-quality-auditor、clove-security-reviewer、coriander-integration-tester、ginger-performance-tuner、thyme-extension-engineer 的 `allowed-tools` 改為 `tools`，並移除不存在的 `LS`／`MultiEdit`；oregano-data-miner 的 `tools` 移除 `LS`；basil-event-architect、bay、clove 的 `metadata.color` 移到頂層 `color`。Claude Code `--debug` 對 frontmatter key 的 WARN 由 6 則降為 0。
- **clove-security-reviewer 的觸發情境由「強制」改為「建議」**（tarrragon/claude#71）：框架沒有任何 hook 執行該強制，條文改寫為由 PM 判斷是否派發。
- **error-pattern add 步驟 7 移除「可改名加 slug」**：佔位檔沒有被 git 追蹤，`git mv` 用不了，Bash 的 `mv` 又會被 `bash-write-boundary-guard` 擋下；改為佔位檔名就是最終檔名。
- **sync-pull 解 SKILL.md 版號衝突時，一併對齊衍生的版號住址**：三方皆不同、且只有版號衝突的 SKILL.md，原本只寫回 `metadata.version`；現在一併對齊該 skill 的 CHANGELOG 首條、pyproject、`__version__`、plugin.json（`sync-pull.md` 的版號列同步更新）。正文中的版號行、讀不出版號、缺權威欄位的情況，列入衝突清單交用戶，不自動改寫。
- **version-consistency-guard 讀得到清單項形態的 todolist**：登記版本的 regex 原本不認 `- version:` 清單項，檢查因此靜默略過；現在接受清單項前綴，current version 取 `versions[]` 中 `status: active` 的條目（舊的頂層 `current_version` 保留作後備）。解析不出版本條目、或 active 超過 1 個時，輸出可見的警告；0 個 active 時只記 info，並略過依賴 current version 的檢查。
- **acceptance-gate 的 spawn 落地修復建議依落地版本分兩條路**：阻擋訊息改為本版範圍用 `ticket create --parent <ANA>`，依〈兩期〉排入後續版本用 `ticket create --version <目標版本> --source-ticket <ANA>`。阻擋條件與結束碼不變。
- **派發骨架的前景執行句寫明 timeout 指的是 Bash 工具的參數**：原句讓代理人在命令前加 `timeout` 指令，結果 `command not found`；現在寫「設 Bash 工具的 timeout 參數，不加 timeout 指令前綴」。
- **bash 守衛共用的寫入目標抽取搬到 `lib/bash_write_targets.py`**（tarrragon/claude#97）：`bash-edit-guard` 與 `bash-write-boundary-guard` 改以一般 import 載入該模組，判定、輸出字面、結束碼不變。`lib/bash_write_targets.py` 缺失時（例如部分同步），兩支 hook 在 import 期以 exit 1 結束（非阻擋錯誤、可見），不吞成 exit 0。
- **sync-push `--clean` 不再漏掉 pull 之前的本地刪除**：本地先刪檔並 commit，之後才以 sync-pull 推進 base 時，判讀原本把這次刪除當成未刪，檔案判為「可能為他方貢獻」而保留，`--clean` 不會傳播這次刪除。現在只在 pull 確實把檔帶回工作樹時，才排除取得 base 之前的刪除紀錄；檔案不在工作樹時，這次刪除照常傳播。pull 帶回檔、尚未 commit 的情境（原本要防的誤刪）仍然保留；判定失敗時同樣保留。

#### 其他
- 本版改動的 skill 版號：tdd 2.17.0、worktree 1.12.0、ticket 2.54.4、framework-issue 2.13.1、error-pattern 1.13.0、system-misjudgment 1.9.1。tdd 2.17.0 以發佈庫的 2.16.0 為底，再加上本版對 Phase 3 實作文件的新增；發佈庫與本地曾各自取號 2.15.0，合併時順延到下一個空號。
- 自發佈庫收入的 skill 新版：component-contract-design 3.25.0、compositional-writing 1.83.0、foundation-design 6.13.0、frontend-with-playwright 0.7.0、impeccable 4.10.0、multi-round-review 2.58.0、requirement-protocol 0.9.0、saas-tech-selection 1.15.0、skill-design-guide 1.28.0、spec 1.11.0、ux-design-evaluation 1.16.0、wrap-decision 2.20.0。
- dart-style-guardian 1.14.0：收入 tarrragon/claude 在 v3.5.1 之後直接推送的版本。顏色規則改為語意 token、跟著亮暗主題，錯誤與警告分開，並移除綁定單一專案的色票。
- impeccable 從 3.5.1 升到 4.10.0，移除上游 4.10.0 已刪除的 54 個檔，包括 live 流程腳本。另外補上 `metadata.version` 與 CHANGELOG 的 4.10.0 條目，版號住址一致性檢查才會通過。3.5.1 對 `scripts/context-signals.mjs` 的本地修正（tarrragon/claude#111）隨該檔一併移除，4.10.0 已沒有同一條程式路徑。

### 遷移步驟

1. 本地改過 `.claude/agents/` 的專案：上述 7 個代理人，以及 `acceptance-auditor.md`、`parsley-flutter-developer.md`、`clove-security-reviewer.md` 的 frontmatter 與內文都有變動，三方合併可能出現衝突。保留本地分叉的，仍要把 `allowed-tools` 改為 `tools`、`metadata.color` 改為頂層 `color`。
2. 本地改過 `agents/registry.yaml` 的專案：合併後確認每名代理人都有 `language`、`domain`、`tier`，頂層 `index` 涵蓋所有非 DEPRECATED 的代理人；本地新增的代理人自行補上三欄與 `index` 列。
3. 非 Dart 專案：在 `.claude/project-integration/merge-gate.yaml` 或專案 `CLAUDE.md` 寫明測試與分析命令，否則 `acceptance-auditor` 的 Step 5 該項會判 SKIP 並寫 NeedsContext。
4. error-pattern：
   - 本地有 TEST-BAL-003（計時邏輯讀牆鐘時間、假時鐘只推進計時器）的專案：上游的 TEST-BAL-003 是另一則，牆鐘那則在上游收為 TEST-BAL-011。sync-pull 帶回 TEST-BAL-011 後，刪除本地的舊號檔，並以 grep 更新本地對舊號的引用（見 tarrragon/claude#145）。
   - 本地已有上游新收錄的同源 pattern 的專案：其中 IMP-V1-007、PC-SCLK-009、PC-SCLK-010 在收錄時改寫了 consumer 的 ticket 編號，另有幾則補了基本資訊表，與本地檔不再逐字相同，以上游版為準。sync-pull 結束摘要的「同號不同內容」會逐則列出。
   - 新增的 pattern 可以填 `carrier` 欄位，存量不需回填。要檢查已填者的目標載體是否含該 pattern ID：`uv --directory .claude/skills/error-pattern run python lib/carrier_audit.py`（有缺口時 exit 1）。
5. `.claude/sync-base.json` 會新增 `base_acquired_local_head` 欄位，由 pull 自動寫入，與 delta 放在同一個 commit。
6. 不想看到合併閘門的接行警告：設環境變數 `LINE_JOIN_SCAN=off`。
7. 專案規則或代理人定義引用了 `tool-selection` 規則 1 的：確認沒有與新的 Bash 改檔放寬範圍（subagent、checkout 外與非受管路徑）矛盾。
8. 自訂 hook 或腳本 import 了 `bash-write-boundary-guard-hook.py` 的 `iter_checkout_write_targets`、`_extract_candidate_paths`、`_scope_hit`：改為 `from lib.bash_write_targets import ...`。

## [3.5.1] - 2026-11-21

3.5.0 承諾未達成的修補，來源是 graph_project_docs_manager 的 3.5.0 影響量測回報。

### 對 consumer 的影響

#### 修正
- **sync-pull 的暫存 clone 關閉 git auto gc**（tarrragon/claude#143）：暫存 clone 以 partial clone 逐檔讀取 base blob，每讀一次多一個 pack，累積約 50 個 pack 會觸發 auto gc 使 clone 損壞，要讀的 base blob 超過約 48 個的升級必定整批回滾。現在暫存 clone 一律關閉 `gc.auto` 與 `maintenance.auto`。base blob 讀取失敗的訊息也改為區分網路錯誤與 clone 損壞，損壞時不再只建議重跑。結束碼不變。
- **sync-pull 帶 `--bump` 遇上游腳本自我升級時不再中止**（tarrragon/claude#144）：原本本地腳本先寫入 `sync-base.json` 的 pin，才判定要交棒給較新的上游腳本，交棒後的上游腳本把這筆 pin 當成 `.claude` 的未提交變更而中止。現在先判定是否交棒，確定由本地腳本執行時才寫 pin；交棒時由上游腳本自己寫。
- **spec 事件流標定檢核的輸出不再標示「非阻擋」**（spec 1.10.2，tarrragon/claude#107）：`check_domain_coverage.py --check-event-flow-labeling` 有缺口時一直是 exit 1，但輸出與說明寫「提醒，非阻擋」。現在輸出、說明與 SKILL.md 都改寫為「有缺口時 exit 1」。結束碼不變。

#### 放寬（附兩項收緊）
- **spec 的 `check_api_surface.py` 讀 `has_functional_requirements` 宣告**（spec 1.10.1，tarrragon/claude#107）：原本的失敗訊息建議宣告 `has_functional_requirements: false`，但腳本不讀這個宣告，照做仍 exit 1。現在與 `check_domain_coverage.py` 一致：

  | 輸入 | 改動前 | 改動後 |
  |---|---|---|
  | 宣告 false，且沒有 FR 標題 | exit 1 | exit 0，輸出明示「未執行 API surface 比對」，不印通過 |
  | 宣告 false，但有 FR 標題 | 照常比對 | exit 1，列出矛盾的行 |
  | 宣告值不是布林，或重複宣告 | 照常比對（不讀宣告） | exit 1 |
  | 未宣告且沒有 FR 標題 | exit 1 | 不變 |

  第 2、3 列屬收緊：原本照常比對，全部覆蓋時 exit 0，現在 exit 1。遷移：宣告 false 的 SPEC 若仍有 FR 標題，擇一修正：拿掉宣告，或把標題改成不是 FR 的寫法。宣告值須為小寫的 `true` 或 `false`，且只能宣告一次。

#### 其他
- worktree 1.11.0、spec 1.10.0 的版號補升：3.5.0 已含兩者的行為變更，但 v3.5.0 tag 內仍是舊版號，本版起一致。spec SKILL.md 另拿掉兩處專案專屬的引用。

### 遷移步驟

由 3.5.0 升級時，本地的 3.5.0 腳本發現上游的 `sync-claude-pull.py` 較新，會交棒給 3.5.1 的腳本，由它重新 clone 並執行整輪合併（stdout 印「上游 sync-claude-pull.py 已更新」）。所以 #143 的修正在這次升級就生效。#144 不同：3.5.0 的腳本在交棒前就寫入 pin，這次升級帶 `--bump` 仍會中止。本地版本看 `.claude/VERSION`。

1. `.claude/VERSION` 是 3.5.0，而且帶 `--bump` 拉取：拉取會在交棒後中止，中止後工作區只剩 `.claude/sync-base.json` 的 pin 變更。處置：先單獨 commit `.claude/sync-base.json`，再跑一次不帶旗標的 `/sync-pull`。這一步與 sync-pull.md〈pull 後檢查清單〉第 4 步「sync-base.json 與 delta 在同一個 commit」衝突，屬本次升級的例外。升到 3.5.1 之後，下一次升級不需要這一步。
2. 本地 `sync-claude-pull.py` 有本地修改，或列在 `.claude/sync-preserve.yaml`：腳本不交棒（stderr 印一行原因），由本地 3.5.0 腳本執行整輪，#143 的修正這次不生效。拉取中途出現「無法讀取 base」並整批回滾時，在同一行命令前加上環境變數重跑（只對這一行生效），原本帶的旗標照帶：`GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=gc.auto GIT_CONFIG_VALUE_0=0 GIT_CONFIG_KEY_1=maintenance.auto GIT_CONFIG_VALUE_1=false python3 ./.claude/scripts/sync-claude-pull.py`。兩種情況同時成立時，先依本步驟帶環境變數拉取，中止後再依第 1 步處置。

## [3.5.0] - 2026-11-21

### 對 consumer 的影響

2.89.0 起，`doc validate DOMAIN-MAP-*` 會比對 domain-map §7 的子標題與 `source_specs`。當時的 CHANGELOG 沒有列出 consumer 影響與遷移方式，現已補在下方 [2.89.0] 條目的〈對 consumer 的影響（事後補記）〉（tarrragon/claude#130）。本版調整 §7 判定的部分見本條〈遷移步驟〉。

#### 輸出新增
- **`doc nav`／`doc query` 以 PROP 為起點時新增反查列**：由 SPEC／UC frontmatter 的 `source_proposal` 反查導出的文件並列出；PROP 的 `spec_refs` 標示「非權威」，保留相容、不刪值。結束碼與報錯集合不變。

#### 預設改變
- **commit 守衛的 `doc validate` 對未觸及的 docs 檔改取提交內容（HEAD 版本）**：同批未觸及、但工作區另有未提交修改（含 untracked）的 docs 檔，跨檔檢查不再讀工作區。遷移：原本靠工作區未提交的被引用檔（例如尚未提交的 DomainBundle 宣告）讓提交通過者，現改 deny，須先提交被引用檔；原本被他線未提交修改誤擋者不再擋。git 列髒檔或取 HEAD 內容失敗時，退回以工作區內容判定（與改動前相同），並寫 stderr 與日誌。
- **`doc validate` 開始檢查 frontmatter 完整性欄位**：欄位必須存在，值為 `null` 或 `[]` 仍算存在。缺欄位的文件由 exit 0 變成 exit 1：
  - PROP、SPEC、UC：缺 `id`、`title`、`status` 任一項。
  - DomainBundle（`doc validate DOMAIN-MAP-*`）：缺 `id`、`domain` 任一項。
- **UC 的結構化 flow 區塊開始檢查 FlowStep 必填欄位**：每個步驟須有 `id`、`name`、`next`、`branch_from`、`return_to`、`emits`、`consumes`、`traverses`，缺一項即 exit 1，訊息指出 `flow[<步驟 id>]` 與欄位名。不觸及 domain 的步驟 `traverses` 填 `[]`，不可省略。
- **`doc validate-filenames` 只掃 carrier 目錄內的檔案**：範圍取自各型別 `carrier_path_patterns` 的目錄部分（例如 SPEC 為 `docs/spec/{domain}/`）。carrier 目錄外的 md（如 `docs/spec/` 根層、domain 目錄下更深的子目錄）不再被判違規，也不再列為「已豁免」。型別沒有 carrier 路徑樣板時退回全部檢查。
- **文件 status 值域依型別拆分**（`tracking_schema.DOC_STATUSES_BY_TYPE`，`doc create`、`doc update`、`doc validate` 都引用它）：
  - PROP：`draft`／`discussing`／`confirmed`／`implemented`／`withdrawn`（不變）。
  - SPEC、UC、EVT：`draft`／`review`／`approved`／`deprecated`。
  - `doc update <SPEC|UC|EVT-ID> --status` 只接受該型別值域（原本一律用 PROP 五值）；無法由 ID 前綴判定型別時沿用 PROP 值域。
  - `doc validate` 開始檢查 status 是否在該型別值域內，越域時 exit 1。

  | 輸入類別 | 改動前 | 改動後 |
  |---|---|---|
  | 各型別用自己值域內的值（PROP `confirmed`、SPEC／UC／EVT `approved`） | validate 通過；update 對 SPEC／UC／EVT 的 `approved` 拒絕 | validate 通過；update 通過 |
  | 跨型別的值（SPEC／UC／EVT 用 `discussing`、`confirmed`；PROP 用 `approved`） | validate 通過；update 對 SPEC／UC／EVT 的 `confirmed` 放行 | validate exit 1；update 拒絕（exit 1，檔案不變） |
  | 拼錯或大小寫不符（`aproved`、`Approved`） | validate 通過 | validate exit 1 |
  | status 整段缺席 | PROP／SPEC／UC：exit 1（完整性檢查，「缺少必填欄位: status」）；EVT：通過 | 不變（落在既有完整性檢查，不另報值域錯誤；EVT 仍通過） |
  | status 設為 `null` 或留空（`status:`） | 通過（鍵存在，完整性語意） | 通過（值域檢查略過 null，維持完整性語意） |
  | status 設為空字串（`status: ""`）或其他非 null 的格式不符值（空白、數字） | 通過 | validate exit 1（不在值域內） |
- **ID 正則的 `\d`、`\w`、`\s` 只比對 ASCII**（`re.ASCII`；`\s` 只比對 ASCII 空白）：`tracking_schema.ID_PATTERN_FLAGS`；匯出 JSON 新增 `id_pattern_flags: "ASCII"`，`id_pattern_dialect` 仍為 `"python-re"`。doc skill 內自行編譯 ID 正則的位置（UC 標題行與 UC 編號格式、SPEC 子標題、`validate-filenames` 的檔名 ID 與 carrier 目錄）一律帶此旗標。收緊結果：

  | 輸入類別 | 改動前 | 改動後 |
  |---|---|---|
  | ASCII 合法 ID（`UC-01`、`PROP-001`、ASCII 的 Ticket ID） | 命中 | 命中 |
  | 全形數字（`UC-０１`、`PROP-００１`、Ticket ID 的波次段用全形數字） | 命中 | 不命中 |
  | 阿拉伯－印度數字（`UC-٠١`、`PROP-٠٠١`） | 命中 | 不命中 |
  | 非 ASCII 字母（Ticket ID 的版本前綴含中文字） | 命中 | 不命中 |
  | `###` 後接全形空白或 NBSP（SPEC 子標題） | 命中 | 不命中 |
  | 整段缺席（標題行無 ID、檔名無 ID 前綴、欄位不存在） | 不命中 | 不命中 |
  | 設定為空或格式不符（`UC-`、`UC-1`、空字串、Ticket ID 缺序號段） | 不命中 | 不命中 |

  影響：domain-map 的 §7 若全部用「`###` 後接全形空白或 NBSP」寫 SPEC 子標題，會被視為舊結構，略過 source_specs 比對。這種行在 CommonMark 本來就不算標題。

- **`parse_frontmatter` 遇非 UTF-8 檔回傳 `None`**（原拋 `UnicodeDecodeError`）；呼叫端把該檔視為無 frontmatter。
- **模板標註對齊 schema**：`usecase-template.md` 的 `emits`、`consumes` 改標必填（欄位必存在，無則 `[]`）；`system-layer-template.md` 第 3 節標題改為「通道與協調圖」並新增「FR 覆蓋」節。
- **`doc batch-init` 完成報告的 domain-map 路徑依 `--domain` 切換**：指定時為 `docs/spec/{domain}/domain-map.md`，不指定維持 `docs/domain-map.md`。不新增建檔行為。

- **六個圖譜型別升為正式（established）**：`doc schema export` 匯出 JSON 中，節點型別 `FlowStep`、`EVT` 與邊型 `emission`、`consumption`、`branching`、`returning` 的 `layer` 值由 `proposed` 改為 `established`；`bundle_dependency`、`closed_by` 維持 `proposed`。`doc validate`、`doc create` 結果不變，只影響讀取 `layer` 的 consumer；匯出 JSON 的 `schema_generated_at_framework_version`（型別表相容版本）隨之升為 `3.5.0`。升級判準補上「互相獨立」的定義（兩個專案的語料由不同的人、在不同的領域假設下各自產出；同一組人或同一套領域假設產出的多個專案算同一來源）。`usecase-template.md` 的 FlowStep 狀態標示同步改為正式，「本區塊選填」不變。
- **spec 檢核腳本（`check_api_surface.py`、`check_domain_coverage.py`）輸出改為如實，三處收緊**：

  | 項 | 輸入類別 | 改動前 | 改動後 |
  |---|---|---|---|
  | `check_api_surface` 抽到 0 段 | 整段缺席（spec 沒有任何 FR 標題） | exit 0，印「檢核通過」 | exit 1，印「未抽到任何 FR 段落」與預期標題樣式 |
  | `check_api_surface` 抽到 0 段 | 設定為空或格式不符（`## FR-01 名稱`、無冒號等不被抽出的標題） | exit 0，印「檢核通過」 | exit 1，同上，另列形似 FR 標題的行 |
  | NFR 不計入 FR（`FR_TOKEN_RE` 左邊界） | 整段缺席（map 通道表內沒有任何 FR 引用） | 不涵蓋 | 不涵蓋 |
  | NFR 不計入 FR | 設定為空或格式不符（map 以 `NFR-01` 引用，spec 有 `FR-01`） | `NFR-01` 被計成 `FR-01`，FR-01 被判已覆蓋或已標定 | `NFR-01` 不計，FR-01 判為未覆蓋或未標定 |
  | map 端 `domain` 欄檢查 | 整段缺席（無 frontmatter 或無 `domain` 鍵），且專案內另有 map 已宣告 domain | 該 map 不入已宣告集合，SPEC 可能被誤判為層級 SPEC 而走系統層 | exit 1，列出該 map 路徑與「缺席」 |
  | map 端 `domain` 欄檢查 | 設定為空（`~`、`null`、空字串）或格式不符（單邊引號、含空白、清單、井號） | 空值被讀成名稱 `~` 或去引號的字串，納入已宣告集合 | exit 1，列出該 map 路徑與「為空」或「格式不符」 |

  FR 切段規則改為與 FR 抽取同一份（止於下一個 FR 或同階以上的標題；標題接受 H3 以上與全形冒號；圍欄與 HTML 註解內的標題不切段）。`check_api_surface` 與事件流標定共用這份規則，下列變化兩者都受影響，其中 a、b、c 可能使 exit code 改變：

  | 項 | 輸入 | 改動前 | 改動後 |
  |---|---|---|---|
  | a（放寬） | FR 之後的非 FR 章節（如 `### 設計約束`）內的 API 訊號行 | 算進最後一個 FR 段，列為缺口，exit 1 | 不算進 FR 段，不列，可能 exit 0；事件流訊號詞同理不再歸給該 FR |
  | b（收緊） | 同一個非 FR 章節內的 `/v1/...` 路徑 | 計入前一個 FR 的已定義路徑 | 不計入，該 FR 可能由通過轉為缺口 |
  | c（收緊） | H4 以上或全形冒號的 FR 標題（`#### FR-01：…`） | 切出 0 段，印「檢核通過」 | 切段並檢查，可能列缺口 exit 1 |
  | d | 圍欄或 HTML 註解內的 FR 標題 | 切成一段 | 不切段 |

  不改 exit code 的只有一項：事件流標定在 map 找不到「通道與協調圖」節時，改印「無法判定：找不到節」，與節內缺標定的訊息分開（exit 1 不變）。
  map 端 `domain` 欄檢查只在被消費處進行：SPEC 有 `domain` 欄、定位鏈找不到任何 map、未帶 `--domain-map`。缺席只在另有 map 已宣告 domain 時算錯；專案內所有 map 都不寫 `domain`（單 domain 專案）維持原行為。

#### 遷移步驟
1. 對既有文件補齊缺漏欄位：直接在 frontmatter 加上欄位（沒有值時寫 `null` 或 `[]`），不需改正文。
2. flow 區塊的每個步驟補齊上列八個欄位。
3. commit 時的 doc 驗證守衛（commit-stage-guard-gate）只擋「新增的錯誤」，不因文件既有的錯誤阻擋 commit。
4. 原本放在 carrier 目錄外、靠 validate-filenames 提示的檔案，不再有提示；需要檢查就移入 carrier 目錄。
5. 文件或檔名若用了全形／阿拉伯－印度數字或非 ASCII 字母組成 ID（例如 `UC-０１-x.md`、`## UC-٠١: 標題`），改為 ASCII；這類 ID 原本被接受，現在被視為格式不符。自行消費匯出 JSON 的 consumer，讀 `id_pattern_flags` 並在自己的正則引擎以等價方式限制為 ASCII。
6. 現有 `usecase` 範本衍生的 UC 若 flow 步驟缺 `emits`／`consumes`，照第 2 步補 `[]`（範本標註改變不影響既有檔案的驗證結果）。
7. 既有 SPEC、UC、EVT 若 frontmatter 的 status 是 PROP 值域的值（`discussing`、`confirmed`、`implemented`、`withdrawn`），改為 `draft`／`review`／`approved`／`deprecated` 之一（常見對應：`confirmed` → `approved`、`withdrawn` → `deprecated`）；空字串的 status 改填值域內的值或 `null`。更新程序若寫死 `doc update <SPEC|UC-ID> confirmed`，改用 `approved`。
8. spec 檢核腳本：`check_api_surface.py` 對沒有 FR 標題的 spec 改為 exit 1，標題改成 `### FR-NN: 標題` 形式，或不對該 spec 跑此檢核；各 `docs/spec/*/domain-map.md` 的 frontmatter `domain` 補成單一名稱（不寫 `~`、`null`、空字串，不含引號殘留、空白或清單）；map 內以 `NFR-NN` 做的 FR 引用不再計入，需要標定或歸屬的 FR 改寫成 `FR-NN`。
9. 層級 SPEC 改由專案正向宣告，且 DomainBundle 的 `domain` 須等於 id 後綴：
   - 在 `docs/system-layer.md` frontmatter 加 `layer_names: [層級名稱, ...]`（系統層範本有註解示範），列出層級 SPEC 的 `domain` 欄值。宣告後，`check_domain_coverage.py` 對「`domain` 既不在已宣告 domain、也不在 `layer_names`」的 SPEC 改為 exit 1（原本放行為層級）；`layer_names: []` 視為已宣告、無保留名稱，既有層級 SPEC 會因此轉紅；值不是字串清單報格式錯誤 exit 1。
   - 尚未宣告的專案（系統層檔不存在、無 frontmatter 或無 `layer_names` 鍵）遷移期行為不變，橫幅多一行提示補宣告。
   - 各 `docs/spec/*/domain-map.md`（及 `docs/domain-map.md`）的 `domain` 須等於 `id` 去掉 `DOMAIN-MAP-` 的後綴；`doc validate DOMAIN-MAP-<後綴>` 與 `doc validate-paths` 對缺席、為空、不相等皆報錯（exit 1）。不相等時改 `domain` 或 `id` 之一使其一致。同 domain 的兩份 bundle 仍須放在不同資料夾，重複偵測改為逐檔掃描（同 id 的兩份不再被合併成一份）。
   - `doc validate-paths` 另檢查 `layer_names` 的格式。
10. `check_domain_coverage.py` 的 FR 歸屬放行改為依 `source_specs`，並收緊「取不到 spec 識別」的相容比對：
    - 整份無任何 SPEC 歸屬（非系統層）的 domain map，其 FR 原一律計給受檢 SPEC；現依該 map 的 `source_specs`：單值計給該值，多值又無明示歸屬時 exit 1（訊息指名檔案與各 SPEC id）。
    - 取不到 spec 識別（frontmatter id 與檔名皆無 SPEC-NNN）且帶 `--domain-map` 時 exit 1，不再走相容比對；未帶旗標的相容比對不變。
    - 遷移：多值 `source_specs` 的 map，在 FR 所在章節標題含 `SPEC-NNN`，或同一行、該 FR 之前寫出 `SPEC-NNN`；單值 `source_specs` 的 map 若其值不是你期待的歸屬對象，改 `source_specs`；帶 `--domain-map` 檢核的 spec，修正 id 為 `SPEC-NNN` 形式或省略旗標。

    | 輸入類別 | 改動前 | 改動後 |
    |---|---|---|
    | 無歸屬 map，`source_specs` 單值且等於受檢 SPEC | 通過（計給受檢 SPEC） | 不變 |
    | 無歸屬 map，`source_specs` 單值為他 SPEC | 通過（計給受檢 SPEC） | FR 計給該他 SPEC，受檢 SPEC 的 FR 報未覆蓋（exit 1） |
    | 無歸屬 map，`source_specs` 多值，檔內無明示歸屬 | 通過（計給受檢 SPEC） | exit 1（無從判定歸屬） |
    | 無歸屬 map，`source_specs` 多值，檔內有明示歸屬 | 依明示歸屬 | 不變 |
    | `source_specs` 整段缺席 | 通過（計給受檢 SPEC） | 不變 |
    | `source_specs: []` | 通過（計給受檢 SPEC） | 不變 |
    | `source_specs` 格式無法解析 | 通過（計給受檢 SPEC），另有格式提示 | 不變 |
    | 取不到 spec 識別，帶 `--domain-map` | 相容比對，通過或列未覆蓋 | exit 1，訊息指出取不到 spec 識別 |
    | 取不到 spec 識別，未帶旗標 | 相容比對 | 不變 |
    | 合併後無任何歸屬（有 spec 識別） | 相容比對 | 不變 |
11. doc CLI 的 `test-map`、`uc trace`、`uc verify` 改由 `resolve_code_root()` 決定程式碼端根目錄（文件端仍是 doc root），外接模式有三項行為改變：
    - 外接模式（`CLAUDE_PROJECT_DIR` 指向的目錄不屬於 cwd 所在 repo，也不是同一 repo 的 worktree）下，三個命令須能解析出 code root，否則 exit 2 並指出設定方式。在 `docs/traceability.yaml` 加頂層鍵 `code_root: <被操作 repo 路徑>`（相對路徑以 doc root 解析），或每次帶 `--code-root <路徑>`。原本在外接模式下靜默掃 doc root 的 `uc verify`（不帶路徑）、`test-map`、`uc trace`，現在會失敗而不是回報空結果。
    - 外接模式的輸出路徑改為 `repo:<相對 code root 的路徑>`（doc root 內的檔案為 `ws:`），不再輸出 `../repo/...`。解析 `uc verify` 輸出的腳本改認前綴。單根專案輸出不變。
    - `uc verify` 不帶路徑時，外接模式掃 code root 與 doc root；通過訊息改為「UC 編號驗證通過，無違規 token（掃描 N 個檔案）。」（比對訊息全文的腳本改比對前綴「UC 編號驗證通過」）；掃描目標內沒有任何可掃檔案時 exit 2，不再印通過。
    - 新增頂層鍵 `test_file_extensions`（以點開頭的副檔名清單，整份取代預設 `.dart/.js/.ts/.py/.test.js/.spec.js`）；`code_root`、`test_file_extensions` 皆為選填，不影響既有 traceability.yaml 的 conformance。`code_root` 設了但不是非空字串或指向不存在的目錄時，三個命令 exit 2（單根亦然）；`test_file_extensions` 格式不符時比照 `test_scan_dirs`，stderr 警告並改用預設。

    | 輸入類別 | 改動前 | 改動後 |
    |---|---|---|
    | 單根，traceability.yaml 無 `code_root`（或值為 null） | code root = doc root | 不變（分支：回退 doc root） |
    | 單根，`code_root: ""` 或純空白、非字串 | 鍵被忽略 | exit 2，訊息指出格式（分支：格式驗證） |
    | 單根，`code_root` 指向不存在的路徑 | 鍵被忽略 | exit 2（分支：路徑存在性） |
    | 外接，無 `code_root`、無旗標 | 掃 doc root，回報空結果或「通過」 | exit 2，訊息指出 traceability.yaml 與 `--code-root`（分支：外接未設定） |
    | 外接，`code_root` 有效 | 不使用，掃 doc root | 掃 code root，輸出 `repo:` 前綴 |
    | 帶 `--code-root`，有設定 | 無此旗標（argparse 拒絕） | 旗標優先於設定 |
    | 帶 `--code-root`，無設定 | 無此旗標 | 外接下使用旗標值；單根下改掃旗標目錄 |
    | `uc verify` 不帶路徑，單根 | 掃 doc root，通過只印固定句 | 掃 code root；通過句含檔案數；零檔案 exit 2 |
    | `uc verify <path>` 帶明示路徑，外接，無 `code_root` 無旗標 | 只掃指定路徑，不需 code root，輸出為相對 doc root 的跨界路徑 | exit 2，訊息指出 traceability.yaml 與 `--code-root`（分支：外接未設定，於掃描前解析 code root）；帶 `--code-root` 則照常掃描 |
    | `uc verify` 不帶路徑，外接 | 只掃 doc root，印通過（假陰性） | 掃 code root 與 doc root，違規為 `repo:`／`ws:` 前綴 |
    | `test_file_extensions` 缺席 | 預設副檔名 | 不變 |
    | `test_file_extensions: []` 或非清單 | 鍵被忽略 | stderr 警告，用預設 |
    | `test_file_extensions: [.kt]` | 鍵被忽略（.kt 不計） | 整份取代，只計 `.kt` |
    | worktree 內執行（`CLAUDE_PROJECT_DIR` 為主 checkout 或 worktree 自身） | 單根 | 不變，判單根（以 git common dir 比對，不比對 toplevel） |
12. spec 腳本（`check_domain_coverage.py`）的 docs/ 解析根改為 `CLAUDE_PROJECT_DIR`（未設、空字串或指向不存在的目錄時為 cwd），涵蓋 domain-map 定位鏈、系統層（`docs/system-layer.md`）與 legacy `docs/domain-map.md`；明示 `--domain-map` 不受影響。consumer 若在 cwd 不等於 `CLAUDE_PROJECT_DIR` 的環境跑 spec 檢核（外接資料夾、hook 環境），會改讀 `CLAUDE_PROJECT_DIR` 下的 docs/：
    - 原本靠 cwd 恰好有 docs/ 而通過的呼叫，在 `CLAUDE_PROJECT_DIR` 指向無 docs/ 的目錄時改為找不到而失敗（exit 0 -> 1，收緊）；`CLAUDE_PROJECT_DIR` 指向外接資料夾且該處有 docs/ 時，原本找不到而失敗的呼叫改為通過（exit 1 -> 0，放寬）。修法：確認 `CLAUDE_PROJECT_DIR` 指向放 docs/ 的資料夾，或改帶 `--domain-map`。
    - spec `SKILL.md` 加入 external-workspace-spec 引用句，規格第 7 節引用表同步。

    | 輸入類別 | 改動前 | 改動後 |
    |---|---|---|
    | `CLAUDE_PROJECT_DIR` 未設 | cwd 的 docs/ | 不變 |
    | `CLAUDE_PROJECT_DIR` 等於 cwd | cwd 的 docs/ | 不變（同一目錄） |
    | 不等於 cwd，該處有 docs/spec | 讀 cwd 的 docs/，找不到，exit 1 | 讀該處的 docs/，找得到，exit 0（放寬） |
    | 不等於 cwd，該處沒有 docs/ | 讀 cwd 的 docs/，可能命中，exit 0 | 讀該處，找不到，不退回 cwd，exit 1（收緊） |
    | 空字串或指向不存在的目錄 | cwd 的 docs/ | 不變，退回 cwd |
    | 明示 `--domain-map` | 用明示路徑 | 不變，不讀 `CLAUDE_PROJECT_DIR` |
    | hook 環境（`CLAUDE_PROJECT_DIR` 為主 checkout），在 worktree 內執行 | 讀 worktree 的 docs/ | 讀主 checkout 的 docs/（worktree 內未合併的 domain-map 讀不到）；只記錄，不改行為，doc 端 `get_project_root` 同優先順序。Bash 工具環境不設此變數，依 cwd 解析，同第 1 列 |

13. `doc uc verify` 的路徑豁免判定修正三處（`is_exempt_path` 新增選填參數 `code_root`；`EXEMPT_PATH_PREFIXES` 保留為相容別名，內容由 `DOC_ROOT_EXEMPT_PREFIXES` 與 `CODE_ROOT_EXEMPT_PREFIXES` 串接）：
    - 136：`.claude/worktrees/<name>/` 下的檔案剝除該前綴後再判定。worktree 內的產品檔改為受檢（收緊：exit 0 -> 1），其下的 `.claude/`、`docs/spec/` 等仍豁免。
    - 137：`uc verify` 對相對路徑引數以 cwd 為基準轉絕對路徑後判定，與實際讀取的檔案一致。cwd 不是專案根時，原本多報或少報的檔案改為正確判定（兩方向皆可能改變 exit code）。
    - C2（外接模式）：`test/fixtures/`、`tests/fixtures/` 只對 code root 內的檔案豁免；`docs/spec/`、`docs/work-logs/`、`.claude/`、SSOT 只對 doc root 內的檔案豁免。交叉位置（doc root 的 fixtures、code root 的 docs/spec 等）原本豁免，現在受檢（收緊：exit 0 -> 1）。修法：在該位置的未定義編號改為合法編號，或移到所屬根的豁免位置。非外接模式不變。

    | 輸入類別 | 改動前 | 改動後 |
    |---|---|---|
    | `code_root` 未傳（整段缺席，hook 呼叫） | 兩類前綴皆比 | 不變（分支：`code_root` 為 falsy，兩份清單皆比） |
    | `code_root` 為空字串 | 兩類前綴皆比 | 不變（分支：`code_root` 為 falsy，兩份清單皆比；落點同上，分列） |
    | 外接，code root 下 `.claude/` 內的檔案，不帶路徑掃描時 | 不受檢（隱藏目錄被排除，掃不到） | 不變，仍掃不到；只有明示檔案路徑時才受檢（分支：`_iter_scannable_files` 排除隱藏目錄） |
    | 非外接，doc 端前綴（`docs/spec/` 等）與 code 端前綴（`test/fixtures/`） | 豁免 | 不變 |
    | 外接，doc root 的 `test/fixtures/`、`tests/fixtures/` | 豁免 | 受檢（分支：doc 清單不含 fixtures） |
    | 外接，code root 的 `test/fixtures/`、`tests/fixtures/` | 豁免 | 豁免 |
    | 外接，code root 的 `docs/spec/`、`docs/work-logs/`、`.claude/`、SSOT 路徑 | 豁免 | 受檢（分支：code 清單不含 doc 前綴） |
    | 外接，doc root 的 `docs/spec/`、`.claude/`、SSOT | 豁免 | 豁免 |
    | `.claude/worktrees/<name>/lib/a.dart` | 豁免 | 受檢（分支：剝前綴後不在清單） |
    | `.claude/worktrees/<name>/.claude/x`、`.../docs/spec/x` | 豁免 | 豁免（分支：剝前綴後在清單） |
    | cwd=專案根，相對路徑引數 | 正確 | 不變 |
    | cwd=`app/`，引數 `test/fixtures` | 誤判豁免（以專案根解析） | 受檢（分支：abspath） |
    | cwd=`docs/`，引數 `spec` | 誤判受檢 | 豁免 |
    | cwd 在主 checkout，目標是 `.claude/worktrees/<name>/` 下的產品檔 | 豁免 | 受檢；合法集合取自主 checkout 的 SSOT，worktree 分支新增、尚未進 main 的 UC 會判違規（hook 的 payload.cwd 落在 worktree 時以 worktree 為作用根，常見路徑不受影響；程式不改，3.6.0 另行處理） |
    | 外接，doc root 位在 code root 之內，檔案在 doc root | 依 doc 清單豁免 | 只比對 code 清單，`docs/spec/`、`.claude/`、SSOT 等改為受檢（只列出，不改程式） |

14. `doc uc verify` 新增行內豁免標記並放行無數字 token（tarrragon/claude#98；放寬，exit 1 -> 0）：
    - 標記：同一行寫 `uc-verify-exempt: <理由>`（HTML 註解、`//`、`/* */` 皆可，關鍵字小寫），該行所有 UC token 不判違規。理由必填，理由取標記到第一個收尾符號（`-->`、`*/`）之間的文字，空白就不豁免。只作用於標記所在行。
    - 無數字 token：正規化後符合 `^UC-[A-Z]+$`（`UC-A`、`UC-X`、`uc-a`、全形 `ＵＣ－Ａ`）不判違規。
    - 判定函式 `is_violation_token` 簽章不變，無數字放行同時適用於 PreToolUse 寫入驗證 hook；行內標記只由 `uc verify` 套用（`find_uc_tokens_in_text` 新增選填參數 `skip_exempt_lines`，預設不變），hook 暫不讀標記，後續版本處理。
    - 遷移：因 `UC-A`、`UC-X` 一類占位字樣被擋者，不需改檔；其餘示例編號可在該行加標記取代搬檔或改字。

    | 輸入類別 | 改動前 | 改動後 |
    |---|---|---|
    | 標記整段缺席，行內有 `UC-99` | 違規 | 不變（分支：`has_inline_exempt_marker` 為 False） |
    | `UC-99 uc-verify-exempt: 示例` | 違規 | 放行（分支：標記理由非空） |
    | 理由空白（`uc-verify-exempt:`、後接空格或 tab） | 違規 | 不變，仍違規（分支：理由去空白後為空） |
    | 理由只剩註解收尾（`<!-- UC-99 uc-verify-exempt: -->`、`/* ... uc-verify-exempt: */`），含收尾符號後仍有內容者（`\| UC-99 \| <!-- uc-verify-exempt: --> \|`、`x <!-- uc-verify-exempt: --> trailing`、`/* uc-verify-exempt: */ foo(UC-99)`） | 違規 | 不變，仍違規（分支：理由取到第一個收尾符號前，為空） |
| 理由在收尾符號前、其後仍有內容（`\| UC-99 \| <!-- uc-verify-exempt: 負向輸入 --> \|`） | 違規 | 放行（分支：收尾符號前理由非空） |
    | 標記在別行，`UC-99` 在另一行 | 違規 | 不變，仍違規（分支：逐行判定） |
    | 同一行有多個 token（`UC-98 UC-99` 加有效標記） | 皆違規 | 皆放行（分支：整行略過） |
    | 關鍵字大寫（`UC-VERIFY-EXEMPT: 理由`） | 違規 | 不變，仍違規（分支：正則只認小寫） |
    | `UC-A`、`UC-X`、`uc-a`、全形 `ＵＣ－Ａ` | 違規 | 放行（分支：`UC_NO_DIGIT_TOKEN_RE`） |
    | `UC-09`（不在合法集）、`UC-1`、`UC-01a`、`UC-A1`、全形 `ＵＣ－０９`、`UC-01.4.20` | 違規 | 不變，仍違規（分支：含數字不符放行式） |
    | `UC-0x.MD`（副檔名段） | 擷取為 `UC-0x`，違規 | 不變（副檔名段不併入 token，`UC-0x` 含數字仍違規） |
    | 標記解析失敗 | 無失敗路徑 | 無失敗路徑：只做字串比對，無法確認理由非空者一律回 False（不豁免） |

### Added
- **合併閘門新增 main 定期全套件**（worktree skill，`scripts/merge_gate.py`）：自上次定期全套件起 main 累計 4 筆合併且全機名額空閒時，在 main head 的快照跑全部套件；累計 8 筆時不論空閒強制排入名額佇列。觸發在合併離開閘門時評估，以脫離 session 的子程序執行，合併本身不等它；手動執行用 `python3 .claude/skills/worktree/scripts/merge_gate.py periodic-run --repo <主 checkout>`，查狀態用 `periodic-status`。
  - 紅燈：對每個紅燈套件，在它上次綠燈之後的 main 合併中前綴對半定位到一筆合併，暫停該套件的新合併，並在 `.claude/logs/worktree-merge.log` 與 stderr 寫一行 `[定期全套件] 紅燈｜套件 <名>｜定位 <commit>｜分支 <名>｜票 <號>`。不自動 revert。
  - 暫停期間：觸及暫停中套件的合併一律實跑該套件（不沿用重試結果），紅燈即拒絕並說明暫停原因；綠燈表示這筆是修正或 revert，放行。無關套件的合併不受影響。
  - 解除：修正或 revert 合入後，定期全套件會強制重跑，該套件綠燈才解除，日誌寫 `[定期全套件] 解除｜套件 <名>`。
  - 狀態在 `.claude/logs/merge-gate-periodic.json`。狀態檔讀不到時一律多跑、多擋：強制觸發，閘門對選中套件全部實跑。環境變數 `MERGE_GATE_PERIODIC=0` 停用。
  - 執行中的子程序若中途消失，下一次評估會強制重跑，判定依據為 pid 已死或執行超過 4 小時，執行中標記讀不懂時也一樣。
- **合併閘門改跑受影響的測試子集**（worktree skill，`scripts/merge_gate.py`）：hooks、scripts、skill:<名稱> 三類 pytest 套件，改為只跑 `select_test_files` 選出的測試檔（S2b 加兩層匯入遞移）；選中的檔依各套件的收集範圍分配（命令列測試路徑，或 pyproject 的 testpaths）。flutter 與專案宣告套件不變。
  - 下列情況該套件退回全套件：選擇函式拋例外、依賴缺席、逾時（120 秒）、回傳 None、子集為 0 檔，以及該套件因 main 定期全套件暫停中或暫停狀態讀不到。
  - 定期全套件停用（`MERGE_GATE_PERIODIC=0`）時閘門完全不跑子集，所有套件一律全套件，日誌理由為「定期全套件停用」：子集的漏抓靠定期全套件補上，停用後沒有任何地方會跑全套件。
  - `.claude/logs/worktree-merge.log` 每個套件多一行 `[合併前測試] 測試子集：套件 <名> 選中 N 檔`，或 `…退回全套件（<理由>）`。進度訊息「快照內跑全套件」改為「快照內跑套件」。
- **`error-pattern` 的 README 索引可以刷新既有列**：`readme_index.py sync --write --refresh` 以檔案內文補上索引中的佔位符格，並把來源版本正規化為 `v` 前綴；已有實值的格不動。預設的 `sync` 行為不變，仍只新增缺漏列、移除死連結列。本框架的 README 存量已用它校正。
- **`error-pattern add` 新增〈多線並行〉說明**：配號命令改由 git common dir 取得主 checkout 根目錄，在 worktree 內執行也看得到其他線登記在票上的編號；配號後要立刻把 ID 寫進票，票等 pattern 合入後才 complete。
- **error-pattern `related` 條目可標 `kind`**：寫成 `- id: <ID>` 加 `kind: sibling` 或 `kind: citation`。`error-patterns-index-consistency-check-hook` 依 kind 判定雙向性：`sibling` 對方未回指即報單向 WARNING，不看建立日期；`citation` 單向合法，不報；舊格式純 ID 與不合法的 kind 值視為 `unknown`，沿用「建立日期相差 7 天內才報」的舊規則，所以既有語料的報告結果不變。判別準則見 `error-pattern` SKILL。
- **zsh 的誤判收錄**：新增 error-pattern `IMP-LLM-019`（zsh 內建 `echo` 預設展開反斜線：擷取的輸出顯示失真，手動餵給 hook 的 JSON payload 損壞，輸出與放行同形）；`IMP-GPD-025` 補第二個實例（`$var:` 修飾詞截斷環境變數值，全程無錯誤）與預防措施；`system-misjudgment` 新增 zsh 系統檔 `references/zsh-shell.md`（ZSH-1、ZSH-2）；`bash-tool-usage-details` 規則二新增〈顯示與轉送擷取的輸出：用 `printf '%s'`，不用 `echo`〉。
- **error-pattern 知識庫補收錄（E1）**：新增 error-pattern `PC-LLM-052`、`PC-LLM-053`、`PC-LLM-054`、`PC-LLM-055`（交給用戶執行的長單行指令被終端機折行：單行不超過終端機寬度，不知道寬度時以 80 字元為上限，交付後以固定值確認結果）、`TEST-LLM-004`、`TEST-LLM-005`、`IMP-LLM-014`、`IMP-LLM-016`、`IMP-LLM-017`、`IMP-LLM-018`、`PROC-LLM-001`；`PC-BAL-061` 補兩個變體（路徑來源遷移、替身簽名被 `except` 吞掉）；`IMP-GPD-005` 補 sibling 回指；`test-assertion-design-details` 補正向對照的對照環境要求；`system-misjudgment` 新增 PYT-1、SUB-1（1.4.0）、SBIN-1（1.6.0）、MG-5（1.7.0）、MG-6（1.8.0）。

### Fixed
- **sync-pull 不再把凍結重號組的 error-pattern 重編成本地號**：本地 PC 索引原本一個號只記一個 slug，canonical 的兩個 PC-105 其中一檔會被判為撞號、重編成 consumer 本地號，原檔之後也收不到上游更新。現在一個號可記多個 slug，且凍結重號組（PC-010、019、020、030、105）一律不重編，即使本地只有其中一檔。讀 error-pattern 檔失敗時改寫 stderr `[WARNING]`。先前已被重編出的副本（如某 consumer 的 PC-186）需自行刪除。
- **`ticket track list` 以 ids、yaml 格式輸出且被 `--top` 截斷時，stderr 印出顯示筆數與總數**：`[List] <版本> 顯示 <顯示筆數>/<總數> 筆（已截斷）…`；stdout 不變。原本 ids 截斷時 stdout、stderr 都沒有提示，盤點會把顯示筆數誤讀為總數（tarrragon/claude#93）。未截斷或傳 `--all` 時不印。

### Changed
- **合併閘門的跨 skill 加選涵蓋單檔模組**（worktree skill）：其他 skill 以 `sys.path.insert` 匯入的單檔模組（skill 根或 `scripts/` 下的 `.py`，如 `merge_gate.py`）被改動時，匯入者的套件也會加選；模組名在快照各 skill 頂層重名時不加選。三處匯入掃描收斂成同一個函式，單次閘門內每個 skill 的 `.py` 只讀一次。
- **ticket 的 `where.layer` 寫明為不可信的自由文字選填欄位**（ticket skill，`references/field-semantics.md`〈where.layer 的可信度〉）：CLI 不驗證值域，填入值與 `where.files` 不保證一致，hook、checker 與 PM 不得依其值判定；架構層資訊改由 `where.files` 的路徑判讀。CLI 行為不變。
- **doc skill 同一資產的稱呼統一為「範本」**（doc 1.27.1）：SKILL.md、templates、references 與 `create` 的 help 字串原有「模板」「規格模板」「範本」並用，統一為「範本」（檔名 `*-template.md` 不變，description 觸發詞保留「模板」）。SKILL〈uc 子命令群組〉改為自足說明格式、SSOT 與豁免判定原則，不再引用 consumer 專案的規範檔；doc CHANGELOG 開頭的版號住址敘述改為實際四處。CLI 行為不變。

## [3.4.0] - 2026-11-19

### Summary
本版主題是同步管道與 hook 前提：兌現 3.3.0、3.3.1 Known issues 的全部承諾，並收斂 sync-pull／sync-push 的確認、基準點與孤兒處理。主要變更有六組：同步基準點與固定版本改存入版控的 `sync-base.json`，新 clone 與 linked worktree 讀得到基準點；sync-pull 的全量 overlay 確認可綁定上游 commit、完整清單寫檔、等待確認改用專屬結束碼，三方合併補上三處誤判；sync-push 推送前 rule8 檢查改為阻擋，並新增 `--expect-head`、`--no-clean`、base 落後與未推送 commit 提示；十餘支讀錯 payload 欄位、regex 失效或以 exit 0 吞掉 import 失敗的 hook 改為判定正確，讓原本從未執行的檢查開始運作；skill 版號以 SKILL.md frontmatter 的 `metadata.version` 為唯一權威，一致性測試隨 `lib/tests` 送達 consumer；各測試套件逐測試還原 cwd 與環境變數。

### 對 consumer 的影響

#### 預設改變
- **同步基準點與固定版本改存入版控的 `.claude/sync-base.json`**：`last_synced_base_sha` 與 `pinned_version` 從 gitignore 的 `.claude/.sync-state.json` 移到這個新檔。
  - 新檔跟著 commit 走，新 clone 與 linked worktree 讀得到基準點，`sync-pull` 走三方合併，不再退回全量 overlay。
  - 新檔屬類型 E：進版控，`sync-pull` 和 `sync-push` 都不同步它，也不需要加進 `.gitignore`。
  - `.sync-state.json` 只保留本機狀態：上次推送紀錄、衝突輪的待確認基準點、hook 自動登記紀錄。
- **第一次成功的 pull 自動遷移**：`sync-base.json` 沒有值時，腳本讀舊位置 `.sync-state.json`。第一次成功的 `sync-pull`、`sync-push` 或 `--bump`，會把基準點與固定版本一起搬進 `sync-base.json`，並從舊檔移除。
  - 遷移時 stderr 印出「[sync-base] 已將 … 從 .sync-state.json 遷移到 sync-base.json（此檔進版控，請一併 commit）」。
  - 新檔要和該次 pull 的變更一起 commit。
  - 只讀不寫的情況（`sync-status`、中止的 pull）不遷移，也不改任何檔。
- **`sync-preserve.yaml`、`sync-skills.yaml` 改為進專案版控**（manifest 類型 E）：`sync-push`／`sync-pull` 仍不同步它們；新 clone 與 linked worktree 從此讀得到 preserve 保護與 private 排除。`.gitignore` 必要清單少兩條，SessionStart 的 `.gitignore` 檢查與 `project-init onboard` 不再要求忽略這兩個檔。`.gitignore` 仍忽略它們時，檢查會列出「可移除的 `.gitignore` 條目」，onboard 報告與待辦各列一則，只提示不阻擋；移除條目後把宣告檔 `git add`。project-init 為 1.5.0。
- **sync-pull 的全量 overlay 確認改為三處**：
  - `--confirm-overlay` 可帶 dry-run 印出的 target SHA；上游在兩次執行之間移動時，以結束碼 10 中止並重印清單與新 SHA。裸旗標維持相容。
  - dry-run 的四段清單原本各截斷 50 條；現在完整清單寫入備份目錄的 `overlay-dry-run-list.txt`（含 target SHA），stdout 多一行 `[dry-run] 完整清單檔: <路徑>`，`/sync-pull` 步驟 3 引用該行。
  - 全量 overlay 等待確認（stdin 非互動且未帶 `--confirm-overlay`）改以結束碼 10 中止，其他中止仍為 1；`/sync-pull` 判斷表改依結束碼，不再比對 stdout 文字。以結束碼判斷「是否等待確認」的腳本，要把 10 納入。
- **sync-pull 輸出中 preserve 相關訊息改稱「sync-preserve 列入的檔案」**（原稱「本地特化檔案」）：分類與結束碼不變。「本地特化」的定義統一放在 `references/sync-mechanism-guide.md`〈本地特化的定義〉：相對同步基準點的新增或修改；`sync-preserve.yaml` 是保護機制，README 不再自下定義。framework-update-adaptation 為 1.1.0，第 4 類問句涵蓋依舊流程寫成的待辦票（tarrragon/claude#140）。
- **skill 版號以 SKILL.md frontmatter 的 `metadata.version` 為唯一權威**：CHANGELOG 首條、pyproject、`__version__`、plugin.json 為衍生住址，必須相等。框架測試新增真實 skills 目錄的一致性檢查：分歧、讀不出版號、缺權威欄位都會紅燈，失敗訊息附處置。`.claude/lib/tests` 隨同步送達 consumer，consumer 自己的 skill 若有住址分歧，套件也會紅燈；處置為以 `metadata.version` 補齊衍生住址。
- **version-tracking-consistency-guard 的「closed 票延後承諾稽核」豁免名單改讀檔案**：不再寫死在 hook 內，改讀 `.claude/project-integration/version-tracking-legacy-closed-tickets.txt`（每行一個 ticket ID；檔案不存在時視為空名單）。原本靠內建名單豁免的專案，升級後該稽核會多出警告；要維持豁免，把原本的票號寫進上述檔案。這個目錄不參與同步，各專案自行維護。
- **原本從未執行的檢查開始運作**：下列 hook 讀錯 payload 欄位、或以失效的 regex 判定前提，原本每次都提前退出，現在改為正確判定（皆不阻擋、結束碼 0）。
  - comment-qa-hook：編輯 Dart（`lib/domains`、`lib/presentation`、`lib/use_cases` 下）或 JS／TS 原始檔時，PM 開始收到「註解品質檢查報告」additionalContext，`hook-logs/comment-qa-reports/` 開始產生報告檔。原本以 Write／Edit 回應中不存在的 `success` 欄位判定成敗，判定恆為失敗。dart-comment-traceability 為 1.0.2。
  - file-ownership-guard：派發目標與 in_progress 票的 `where.files` 重疊時，PM 收到 `[檔案所有權衝突警告]`（subagent 不收），有票號的派發每次多約 0.5 秒。Ticket ID 改從 Agent `tool_input.prompt` 首行解析，衝突來源只計 in_progress 的票。
  - stop-worklog-handoff-sync-check：session 起點改取 `transcript_path` 指向檔案的首筆 timestamp（原讀不存在的 `session_start_timestamp`，恆為 0）。mtime 過濾與增量掃描因此生效，跨 session 歷史交接段造成的「缺失／孤立」警告減少；worklog 與 pending 都沒有交接、但本 session 有票活動且有交接語意 commit 時，Stop 出現新的 systemMessage 建議。
  - stop-worklog-handoff-sync-check 與 session-start-scheduler-hint：active 版本改用 lib 的 `get_current_version_from_todolist` 解析（原正則要求 status 緊接 version 且不帶引號，現行 todolist 永不命中）。Stop 交接同步檢查開始執行；SessionStart 的 additionalContext 多一段 Spawned 推進清單，啟動多約 1 秒。todolist 的 `versions:` 採零縮排時偵測不到，見 Known issues。
- **session-context-guard 對名為「主控」的 session 改用 60% 的 /compact 門檻**，且不再提示 /clear，與 line-board 看板的判定一致；原本主控在 30%～59% 會收到看板沒有的提醒。名稱解析拋例外時判為一般線，記 warning。
- **session-context-guard 在 /compact 後把完成票計數歸零重新起算**：原本沒有 context 用量檔的 session，compact 後每完成一張票都會收到整理提醒。`settings.json` 新增 SessionStart（`compact`）註冊。
- **skill-sync 的確認被取消時結束碼由 0 改為 1**：`pull <name>` 與 `push` 的 `[y/N]` 確認被取消（回答非 y、EOF、Ctrl-C）時以 1 結束，`Aborted. No changes applied.` 改寫到 stderr。結束碼 0 只代表已套用，或沒有需要套用的變更。腳本若寫成 `echo n | skill-sync … && 下一步`，下一步將不再執行；`echo n` 預覽以 1 結束屬預期結果，預覽與套用請拆成兩個獨立命令。
- **`.skill-sync-override` 讓 `skill-sync pull <name>` 以結束碼 1 拒絕**（skill-sync 1.27.0）：逃生閥為 `--discard-local`。`/sync-pull` 的整樹 overlay 尚未尊重這個標記，見 Known issues。

#### 收緊
- **sync-push 推送前 rule8 檢查改為阻擋**：待推送內容含未豁免的專案 ticket ID、有檔案無法讀取（非 UTF-8 或讀取失敗，未經掃描），或掃描失敗時，推送以 1 結束；確需推送時帶 `--rule8-override "<理由>"`，理由寫進推送 commit 訊息。dry-run 顯示正式推送會被擋。專案路徑軌（見 Changed）仍只提示（tarrragon/claude#84）。
- **sync-push 偵測到真孤兒且未明示 `--clean`／`--no-clean` 時，在推送前以 1 結束**：真孤兒指本地已刪除、遠端仍有的 tracked `.claude/` 檔。原本只在推送後提醒。沒有真孤兒時行為不變；腳本或例行步驟裡不帶旗標的推送，有孤兒時會被擋下，請明示 `--clean`（一併刪除）或 `--no-clean`（只推送）。兩者同時給時以 2 結束。
- **bash-git-protected-branch-guard 新增阻擋**：在專案主 checkout 內以 checkout／switch 建立分支、切到 main／master 以外的分支或 commit、detach、orphan，改提示使用 `git worktree add`。linked worktree、還原檔案與切回 main 不受影響。
- **settings.local.json 範本不再預先放行 `Bash(git checkout:*)`**：改為四條窄允許項：`Bash(git checkout -- *)`（前綴比對）、`Bash(git checkout .)`、`Bash(git checkout main)`、`Bash(git switch main)`（後三條完全相等）。照範本新建設定的專案，還原檔案與切回 main 不詢問；取檔（`<ref> -- <paths>`）、切到其他分支會出現權限詢問。既有的 `settings.local.json` 不受影響。
- **bash-write-boundary-guard 補兩種繞過形態**：`cd $變數` 後以相對路徑寫 `.claude/`、`lib/`、`test/`、`integration_test/` 的命令，原本因 cd 位移無法判定而放行，現在字面以這些目錄開頭的寫入目標視為命中而阻擋；命令前綴賦值（`W=<路徑>`）連同前綴被當成路徑而判為範圍外的情形，改為取賦值的值並展開變數，先賦值再以 python heredoc 經 argv 寫受限路徑的命令由放行改為阻擋（exit 2）。共用路徑抽取的 bash-edit-guard 同步生效。

#### 放寬
- **版本凍結閘在 `todolist.yaml` 不存在或無法解析時仍放行**，但改為寫 stderr 與日誌檔（`.claude/hook-logs/version-scope-gate.log`），不再無聲放行。
- **合併提醒類 hook 對刻意保留到後續版本的分支改列資訊**：分支 `feat/<票號>` 只有經 `previous_ids` 命中、且現行票 status 為 pending 時才算保留，列為資訊並附「保留給票 <ID>」，不再出現「[強制] 合併後才能進行 ticket complete」字樣；直接命中票檔者不論 status 一律強制；查無票、解析失敗或查票例外時退回強制並寫 stderr 與日誌。共用判定在 `lib/reserved_branch.py`。

### Fixed
- **sync-pull 三方合併三處誤判**：
  - 上游已修改、本地從未取得的檔不再被誤判為本地刪除而永久略過，改為自上游帶入並提示；無法判定（非 git 專案）時略過並於結尾列出檔名（tarrragon/claude#88）。`--resolve-done` 推進基準點前，列出上一輪衝突中本地仍缺的上游新增或修改檔（只警示，不阻擋）；`.sync-state.json` 衝突輪新增欄位 `pending_delta_files`，`--resolve-done` 時清除，舊狀態檔無此欄位視為空。
  - 讀取 base 版本檔案失敗（如 partial clone 的 promisor 不可達）時，不再誤判為 base 無此檔而使 local 與 base 相同的檔案被判整檔衝突；改為 fail-loud 回滾並提示處置。
  - 衝突輪由上游新增、本地再增補的檔案，未 `--resolve-done` 重跑 pull 時不再被判整檔衝突（以 pending base 作合併基準）；base 推進語意與 exit code 不變。pending base 讀不到時中止並 exit 1，訊息標明 pending base 與恢復方式（`.claude/` 同步內容不變；同一輪先處理的衝突檔，其 `.sync-conflicts/` 對照副本可能殘留）：網路暫時不可達時重跑；pending base 已不存在於上游時，先確認無衝突標記，再從 `.sync-state.json` 刪除 `pending_base_sha` 與 `pending_delta_files` 後重跑（以舊 base 合併），不要執行 `--resolve-done`。
- **sync-pull 本輪改由較新的上游腳本執行**：上游 `sync-claude-pull.py` 較本地新時，本輪改由上游腳本執行；本地特化或 preserve 時沿用本地並說明。
- **sync-pull 的 hook import 煙霧測試逾時時不再與通過同形**：逾時常數由 120 秒改 300 秒；逾時或 OSError 寫 stderr「未驗證」加原因與處置，pull 在 post-sync 檢查全跑完後印末行摘要（INCOMPLETE 分支亦列入）。回傳碼仍為 0。
- **sync-push `--clean` 的刪除判定改為只看目前分支（HEAD）上該路徑最近一次的新增或刪除**（tarrragon/claude#63）：刪除只出現在其他分支、stash 或遠端追蹤 ref 上，或刪除後又加回、之後才從 tracked 樹移出，不再刪除 canonical 的檔。改名照舊不算刪除。查詢失敗或沒有 HEAD 時，一律保留檔案。已知未涵蓋：pull 拿到 canonical 復原的檔但尚未 commit 時，帶 `--clean` 推送仍會再刪一次。
- **復原被未宣告的 sync-push `--clean` 刪除的四份 error-pattern**（tarrragon/claude#63）：flat 號屬凍結核心，改用前綴號：PC-171 → PC-LLM-008（AUQ 派發選項未先驗 blockedBy）、PC-181 → PC-LLM-009（防護規則機械套用反噬，上游原號 PC-177）、PC-182 → PC-LLM-010（UI 測試綠但 runtime 不可達，上游原號 PC-178）、PC-183 → PC-LLM-011（並行代理人建立重疊後續票）。舊條目「新增 PC-171」與「新增 PC-178 UI 功能測試綠但 runtime 不可達」所指的檔已不存在，內容分別由 PC-LLM-008 與 PC-LLM-010 承接。仍保有 PC-171、181、182、183 同名副本的專案，可以刪除副本，改用新號。
- **skill 版號擷取只取行首 `**Version**:` 行的 semver 本體**：sync-push／sync-pull 的 skill 版本對照、skill-sync 的版號顯示，原本會把全形日期尾綴（如 `1.3.5（2026-11-19）—`）或 CHANGELOG 說明句中的字面當成版號。skill-sync 改為先取 frontmatter 版號，SKILL.md 正文引用 changelog 範例時不再蓋過 frontmatter。
- **sync push 的 commit 摘要不再把框架自身版本號（如 `v3.3.1`）剝成「某版本」**：保留範圍是推送方 `.claude/VERSION` 與 CHANGELOG 標題中，主版號與 VERSION 相同的版本；consumer 版本號與 ticket ID 照常剝除。
- **skill-sync 在 linked worktree 內產生的 force-log 改寫到主倉庫的 `.claude/hook-logs/`**，不再隨 worktree 清理而遺失（skill-sync 1.27.1）。
- **重裝 skill CLI 前判定主 checkout 時不再依賴 git 2.31 才有的 `--path-format=absolute`**：舊版 git 上主 checkout 不再被誤報為 linked worktree。
- **hook 自身失敗的可見性**：
  - 框架內 14 支以 `except ImportError` 加 `sys.exit(0)` 吞掉 import 期失敗的 hook，改寫為讓例外照常拋出（exit 1），runtime 會記錄、relay 會轉告模型；放行與阻擋結果不變。IMP-053 的舊判斷已補更正註記，PC-135 的舊建議（ImportError 時退回 stub、以 exit 0 繼續）已改寫為必要依賴不攔截。
  - hook-nonblocking-error-relay 自身發生執行期例外時，改以 exit 1 結束，由 runtime 記為 non-blocking error，下一次 relay 執行時轉告模型（同一筆不重複）；relay 持續失敗時仍無法自我轉告。
- **已釋放的代理人恢復後第一次呼叫 Bash 即放回派發條目**：`ticket track dispatch-check --release` 之後，背景工作完成而自行恢復的代理人，原本不經 SendMessage 就不會放回派發條目。新增 PreToolUse:Bash 分派群組第一位的 `released-dispatch-restore-hook.py`，以 payload 的 `agent_id` 完全比對釋放紀錄，bare-commit-guard 與 workspace-wipe-guard 判定時看得到它。剩餘範圍：恢復後只用 Edit／Write、尚未呼叫 Bash 的期間，守衛看不到它，`--release` 的警告已改為寫明這一點。放回失敗時 fail-open，寫 stderr 與日誌。
- **hook-registration-coverage-check 不再把專案清冊已註冊的 hook 報為未註冊**：已註冊集合併入清冊（`hook-registry.yaml`）解析出的主層 hook 與 skill hook；清冊無法判定時列為未註冊並輸出警告；報告新增清冊計數行。
- **file-size-guardian 的 auto-load 預算差值依掃描根分開記錄**：從 worktree 啟動的 session 不再與主 checkout 的上次量測比較。
- **worktree merge 與 cleanup 的主 checkout 根改取同一個根**：merge 路徑的 CAS repo、MergeGate 根、閘門日誌與 cleanup 的閘門日誌根，一起改取主 checkout 根（lib 載入來源仍取呼叫端所在 checkout）。sibling worktree 內執行 merge 與 cleanup 時，`worktree-merge.log` 落在同一份。
- **合併閘門批次寫入與跟隨者逾時撤離之間的競態已修正**：不再出現「已寫入卻回報失敗」；新增兩個子行程實跑 `worktree merge` 的併發測試。
- **合併閘門紅燈時保留合併 commit**：套件紅燈（exit 非 124／125）時，閘門在主 repo 建 `refs/merge-gate-failures/<完整合併 commit sha>`，讓 `.claude/logs/merge-gate-failures/` 旁置檔對應的 commit 在 `git gc` 後仍可回放；失敗理由多印一行「合併 commit 回放 ref」。保留期 30 天（以 committer date 判定），每次建立新 ref 時順手清理過期者；手動清理用 `git update-ref -d`。建立或清理失敗只寫 stderr 與 `worktree-merge.log`，不改變閘門結果。
- **各測試套件逐測試還原 cwd 與環境變數**：各套件（含帶 tests 的 skill）使用共用的 `process_state_guard` fixture（框架 lib 的 `process_state_restore`），一個測試造成的行程內汙染不再讓之後的無關測試紅燈。
- **5w1h-decision 的 `generate_token.py --save` 在框架 lib 無法匯入時改退回 cwd 下的 hook-logs 目錄**（只以 skill-sync 安裝該 skill 的專案），並在 stderr 說明，不再 ImportError；有 lib 時行為不變。腳本用法說明不再寫死 consumer 專案路徑，使 skill-sync push 的可攜性閘門通過。
- **wrap-decision 映射檔相關阻擋解除**：`wrap-triggers.yaml` 註解移除 2 個專案票號與指向 project-integration 的路徑，rule8 守衛不再擋此檔；wrap-decision 映射檔（triggers-alignment）撤除後，`skill-marketplace-standard.md` 不再將其列為標準落地檔，commit-stage-guard-gate-hook.py 檔頭盤點表第 12 列同步為現行重用函式。
- **`settings.json` 移除 7 筆已失效的 MultiEdit matcher**：MultiEdit 工具自 Claude Code 2.0.0 起不存在，這些註冊從未觸發，放行與阻擋結果不變。框架以當前 Claude Code 版本為準，不保證對舊版相容（README 已寫明）。

### Added
- **`.skill-sync-ignore` 子目錄排除標記**（skill-sync 1.26.0）：放在 skill 子目錄內的標記檔，該子目錄不納入同步（只增加排除）。
- **sync-push 的 base 落後提示**：`--dry-run` 與正式推送在 clone 後比對 `sync-base.json` 的 base 與 canonical HEAD，不阻擋推送。canonical 在上次同步後前進時，印 `[WARNING]`，列出前進的 commit 數並建議先 sync-pull（推送會以本地內容整樹覆蓋同路徑檔案，他方的修改會被蓋回）；base 不在 canonical 歷史中時印 `[WARNING]`；讀不到 base 時印 `[INFO]` 說明原因。
- **未推送 commit 提示**：`sync-push --dry-run` 與 `/version-release check` 會列出本地尚未推送到 framework canonical 的 `.claude/` commit 數，錨點是最後一次寫入 `sync-base.json` 的 commit；只列出，不阻擋；無法計算時說明原因。
- **sync-push `--expect-head <sha>`**：要推送的 commit 與給定值不一致時，在 clone 前以 1 結束並列出差異 commit；dry-run 會印出預覽 commit 供這個旗標使用。另新增 `--no-clean`（見收緊）。
- **sync-push `--clean` 實際刪檔時，推送 commit 訊息 body 列出刪除清單**：首行維持 `v<版號>: <摘要>` 不變，body 為「--clean 刪除 N 個檔案:」加逐行 `- <路徑>`；未帶 `--clean` 或無刪除時訊息不變。
- **`lib/skill_version_diff.find_version_mismatches`**：列出 CHANGELOG 首條、SKILL.md 正文版號行、pyproject、`__version__`、plugin.json 與 `metadata.version` 不相等的住址（只回報）。
- **`project-init gitignore-entries`**：把專案 `.gitignore` 的必要條目逐行印到 stdout，取代 README 以 `python3 -c` 匯入內部模組的寫法；條目與 SessionStart 的 `.gitignore` 檢查同源，含票庫 lock 必要項。README〈首次安裝〉第 5 步改用此命令（project-init 1.7.0）。
- **`project-init onboard` 檢查票庫 lock 條目**：`<票庫>/**/*.md.lock` 為必要項，`.gitignore` 有 `.claude/**/*.lock` 等祖先前綴規則時判為涵蓋；推導移到 `lib/ticket_lock_gitignore.py`，SessionStart 檢查與 onboard 共用。受檢專案的框架太舊、沒有該模組時，onboard 寫 stderr 並於報告印「無法判定以下規則」加待辦，不影響必要項是否齊全的判定。
- **rule8 存量報告**（`.claude/scripts/rule8-stock-report.py`）：摘要固定列出經 rule8-exempt marker 豁免的命中數，依 category 分列；逐檔明細每個 ID 附行號；新增 `--show-exempt` 列出豁免明細（檔案、行號、category）。仍只報告、不阻擋。
- **error-pattern**：PC-LLM-007（長 session 中手寫時刻取自 context 裡的推估而非工具輸出）；IMP-LLM-013（Edit 以空字串刪除行尾片段時連同換行一起刪除，下一行接到上一行）；PC-LLM-012（確認點從被呼叫端搬到呼叫端時，確認與預覽的先後被對調，以 sync-pull 全量 overlay 確認為案例）；ARCH-PM-001（邊緣觸發的衍生資料在多裝置合併下逐輪補規則，審查不收斂，由 consumer 回報收錄）及其索引列；`_project-registry.yaml` 收錄 consumer 專案代號 `PM`。
- **skill-design-guide 1.25.0 在 `references/writing-the-body.md` 新增〈版號規則：合併時才取號〉**：說明 skill 版號的權威（frontmatter 的 `metadata.version`）、衍生住址與取號時點；parallel-dispatch 加一行路由，並新增〈同一 skill 的版號行重疊〉。

### Changed
- **sync-push／sync-pull 的 skill 版本對照改以 SKILL.md frontmatter 的 `metadata.version` 為準**（原本先讀 CHANGELOG 首條）：兩處分歧時，顯示的版號與 skill-sync 一致。12 個 skill 的版號住址對齊（含 7 個套件的 pyproject、`__version__`、uv.lock；line-board 的 plugin.json；asd-ste100、dart-domain-modeling、project-analysis 的 CHANGELOG 改為慣例格式或補建）。
- **sync-push 推送前 rule8 報告與 rule8 存量報告加專案路徑軌**：`docs/`、`lib/` 等專案目錄開頭的路徑，與 ticket ID 軌分開列出，只提示不阻擋；只有路徑命中時不再報成「無未豁免命中」（tarrragon/claude#84）。
- **規則 8 新增「consumer 專案名」一列**，框架檔改用分域前綴；reference-stability-rules 規則 8 補三點判準：relocation marker 屬過渡豁免，存量清理時依五類分類處置；不帶序號的專案波次編號同屬禁引；清理改標題時同步〈〉指向。守衛與存量報告的行為不變。
- **`.claude/` 檔案權限位依 `lib/executable_bits.py` 的 shebang 判準對齊**：240 個無 shebang 的 `.py`（hooks 下的模組與測試）由 100755 改為 100644，14 個有 shebang 的腳本由 100644 改為 100755；與發佈庫一致，只改模式、不改內容。settings 一律以直譯器明確呼叫，沒有執行路徑受影響。SessionStart HookCheck 仍以可執行位判定，對無 shebang 的模組會報缺可執行位，依 shebang 判準的調整尚未進本版。
- **bash 規則一的 cd 還原目標改寫為「作用根」**，與 bash-edit-guard 的實際判定一致：在 linked worktree 內還原到該 worktree 的根，`cd <主 checkout 根>` 會被擋。
- **文件**：
  - `sync-pull.md` 補〈從 3.1.0 以前升級的第一輪〉：`--resolve-done` 回報沒有 pending base 時，再跑一次一般 `/sync-pull` 收斂 base；`sync-claude-pull.py` 本身衝突時先解為上游版本。
  - `sync-pull.md`〈注意事項〉不再寫「完全替換本地 .claude」，改為三方合併與全量 overlay 兩種情況；步驟 8 先導向〈pull 後檢查清單〉與 framework-update-adaptation，onboard 描述改為現行輸出。
  - `.claude/README-subtree-sync.md` 改正兩處過時內容：〈其他專案如何使用〉改指 README〈安裝〉與〈更新到新版本〉；移除已不存在的 `project-templates/`。
  - `sync-mechanism-guide.md` 新增 §5.3，說明 consumer error-pattern 的去處（不可攜進 `docs/`、可攜經 framework issue 收錄）與等待收錄期間索引列、代號列在全量 overlay 後的恢復步驟；`_project-registry.yaml` 新專案規則 3 改為經 issue 登錄。
- **合併閘門**：worktree 1.10.0 起，改動落在某 skill 的頂層套件時，加選匯入該套件的其他 skill 的測試套件（原本只掃 hooks 與 scripts）；閘門輸出新增一行 `[合併前測試] 跨 skill 匯入加選套件：…`。
- **skill 版號**：本版另有 broken-link-check 2.5.2、dart-comment-traceability 1.0.2、framework-issue 2.12.2、multi-session-orchestration 1.27.1、spec 1.9.12、strategic-compact 1.1.2、version-bootstrap 1.7.9。

### 發版後補列（2026-11-20）
以下變更已在 tag v3.4.0 內，發版時漏列，依發版第 6 步的 issue 留言補上。

- **Added：SessionStart 新增 `sync-exclusion-channel-parity-check-hook.py`**：逐類比對框架同步與 skill-sync 兩個通道的工具產物排除。有差異時以 additionalContext 列出差異項，一致時不輸出；runtime state 類（`dispatch-active.json`、根層的 logs、state、worktrees）屬於預期的分歧，不告警（tarrragon/claude#50）。
- **Fixed：`sync-preserve.yaml` 的目錄項改為生效**：目錄項（含或不含結尾 `/`）以前綴比對，pull 不覆寫、不刪除其下的檔案，push 不推送其下的檔案，也不再印目錄項警告。原本目錄項靜默無效。結束碼與參數不變（tarrragon/claude#50）。
- **Fixed：工具產物排除類別在兩個通道對齊**：框架同步的排除補上 `.ruff_cache`、`.mypy_cache`、`htmlcov` 與 `*.egg-info`（後綴比對），pull 不再把本機的這些快取當成孤兒清理；`build` 不補，因為它是通用目錄名，會誤排除 skill 內的正常目錄。skill-sync 的 `EXCLUDE_DIRS` 拆成工具產物與政策（`project-integration`）兩個具名集合，排除結果不變。pull 備份的 `BACKUP_IGNORE_PATTERNS` 改由工具產物集合推導，備份與同步排除同一組產物（tarrragon/claude#50）。
- **Fixed：`update_sync_manifest` 不再靜默跳過無法雜湊的 skill**：跳過時在 stderr 列出 skill 名與原因；寫入後條目數與掃描到的 SKILL.md 數不符時告警並列出兩側數字（tarrragon/claude#50）。
- **Changed：skill-sync SKILL.md 的排除說明與通道說明**：排除說明改為引用權威集合，並寫明 `project-integration` 是保留字與改名的兩個後果（該目錄脫離同步；下次 pull 時上游的同名目錄回來，與改名後的目錄並存）（tarrragon/claude#50）。另寫明兩個 repo 都承載 skill，差別在粒度與更新頻率；只存在於發佈庫的 skill 目錄屬於預期形態，不是殘留（tarrragon/claude#85）。
- **Changed：線 session 合併後收尾的申報身份**（multi-session-orchestration 1.27.1）：協調表新增一列，線 session 在主 checkout 收尾時先 `ticket track set-who <id> --current rosemary-project-manager`，再 `ticket track complete <id> --as rosemary-project-manager`，不以本線標籤申報；完整條文在 `.claude/pm-rules/parallel-dispatch.md`〈PM 側 worktree 合入與驗收三軸（強制）〉（tarrragon/claude#92）。

### Known issues
- git 2.31 以下，workspace-wipe-guard 會把 linked worktree 或其他 repo 當成主 repo 判定，可能擋下原本應放行的清除（應擋的不會漏放）。
- `/sync-pull` 的整樹 overlay 不讀 `.skill-sync-override` 標記：被標記的 skill 仍會被 overlay 覆蓋。
- `docs/todolist.yaml` 的 `versions:` 清單若寫成零縮排（`versions:` 的下一行直接是「- version:」），active 版本偵測不到。受影響的是 stop-worklog-handoff-sync-check、session-start-scheduler-hint，以及使用同一共用解析的其他 hook（commit-handoff、command-entrance-gate、post-git-commit、tech-debt-reminder）。原本採零縮排、且 status 緊接 version、不帶引號的專案，前兩支 hook 會從偵測得到變成偵測不到；改用 todolist 範本的縮排形式（`versions` 下的清單項目縮排兩格）即可避開。
- 框架檔內仍有 consumer 專案名存量，尚未清理。
- 沒有對應 checkout 的安裝形態（例如 uv tool 全域安裝）讀框架設定時退回 cwd 的 git 頂層，在 worktree 內載入該 worktree 的 lib。wrap-decision tripwire 缺 session_id 時的退路檔所有 checkout 共用一份。
- plugin 版 serena 的 matcher 列的是精確工具名，plugin 名稱不是 `serena` 時（`mcp__plugin_<plugin-name>_serena__` 形式）仍不會觸發寫入守衛。
- `mcp__dart__run_tests` 的 PostToolUseFailure payload 形狀未經實機確認，也未確認 dart MCP 測試失敗時走 PostToolUseFailure 還是 PostToolUse；形狀不符時 hook 只記日誌、不輸出。請 dart consumer 回報實際形狀（tarrragon/claude#35）。

---

## [3.3.1] - 2026-11-17

### Summary
本版處理合併閘門的吞吐：多條線並行時，全機一個名額、每次合併都跑整個所選套件，吞吐約每小時 4 筆且與線數無關。本版讓閘門自動把可共存的分支併成一批只測一次，並縮短 skill:ticket 套件的執行時間。另修兩則承諾未達成的回報：派發位置判定與判準表不一致（tarrragon/claude#101），寫入票的章節時刪掉章節尾的分隔線（tarrragon/claude#33）。合併 main 前跑全套件的規則不變：量測顯示只跑受影響的測試可省約九成閘門時間，但測試之間的行程內汙染只有 ticket、worktree 兩個套件有部分防護，只跑子集會漏抓，因此不採用。

### 對 consumer 的影響

#### 預設改變
- **合併閘門預設自動批次**（worktree 1.9.0）：輪到名額的一筆把佇列中可共存的分支併成一個候選，全批只跑一次所選套件，每批最多 4 張。紅燈時閘門以前綴對半找出造成紅燈的分支並只拒絕它，其餘照寫入。每票仍各有自己的 merge commit 與合併訊息。要恢復逐筆送閘，設環境變數 `MERGE_GATE_BATCH_MAX=1`。多條線並行時，PM 不再手動開整合 worktree 組批，一律逐票 `worktree merge`（multi-session-orchestration 1.27.0）。
- **被併入的票回報成功的條件**：等待名額時逾時、被取消或中斷，只要分支已是 target 的祖先就回報成功，並標明寫入來源（批次識別字串，或「未經本閘門」）。原本這些情況一律回報失敗。
- **閘門日誌行多一個欄位**：屬於批次的開始行與結束行，在結果欄之後多 `｜批次 <識別字串>`。自行解析 `.claude/logs/worktree-merge.log` 的工具要容許這個欄位。

#### 放寬
- **派發目標全為豁免路徑時免 worktree**（tarrragon/claude#101）：agent-dispatch-validation-hook 原本只放行純 `.claude/` 的派發目標，`docs/` 等在保護分支上豁免的路徑被歸為非豁免而要求 worktree。現在豁免判定與 branch-verify 共用同一集合，與 `.claude/pm-rules/parallel-dispatch.md`〈派發位置判準〉第 2 列一致。判定本身失敗時仍落在要求 worktree 的一側。

### Fixed
- `ticket_system/lib/section_locator.py`：章節範圍排除章節尾的 `---` 分隔線，`append-log`、`add-spawn-request` 等寫入章節時不再刪掉它；`track acceptance` 的寫入同樣在分隔線之前截止（tarrragon/claude#33）。ticket skill 為 2.54.1。
- `agent-dispatch-validation-hook.py`：豁免路徑判定改載入 branch-verify 的 `is_exempt_path_on_protected_branch`，專案外的絕對路徑先去掉專案根前綴（tarrragon/claude#101）。

### Changed
- 合併閘門：`merge_gate.py`、`merge_cas.py`、`worktree_manager.py` 實作自動批次；框架 lib 的 `slot_gate.py` 新增列出存活排隊者、排隊檔額外欄位與 claim／verdict 旁置檔，供領導者與被併入的票交換入選與裁決。
- skill:ticket 測試套件：9 個測試檔停用 git 提交重試的實際等待，套件時間縮短約兩成，測試數與斷言不變。
- `.claude/pm-rules/parallel-dispatch.md` 4.37.1：派發位置判準表第 2 列改為「放行豁免路徑目標」，對齊 hook。
- 框架外開發 skill 回流：compositional-writing 1.65.0、multi-round-review 2.46.0。

### Known issues
- 批次的領導者寫入與被併入者等待逾時之間的競態，目前只有單行程測試涵蓋，尚無雙行程測試。排入 3.4.0。
- 紅燈的候選 merge commit 沒有 ref 指向，`git gc` 之後無法回放當次紅燈。排入 3.4.0。
- 測試之間的行程內汙染：只有 ticket、worktree 兩個套件在每個測試後還原 cwd，所有套件都不還原未點名的環境變數、模組屬性與 `sys.path`。全套件閘門下，汙染會以「與改動無關的測試紅燈」出現。排入 3.4.0。
- 合併提醒類 hook 會把刻意保留到後續版本的分支，列為當次代理人須先合併的進度。排入 3.4.0。

---

## [3.3.0] - 2026-11-14

### Summary
本版主題是 hook 正確性與執行前提：hook 在前提不成立時（在 linked worktree 內執行、匯入失敗、路徑或命令形態不同），結果與正常執行同形的情形，改為判定正確，或讓失敗可見。主要變更有六組：在 linked worktree 內執行的 hook 與 ticket CLI，依用途改取共用狀態根、作用根、程式碼根或主 checkout 根；阻擋型 hook 逐支對照現行工作流後放寬、收緊或移除，PreToolUse hook 放行時不再輸出 permissionDecision allow；Bash 寫入守衛補上腳本檔、`node -e`、mv 來源、rm 與 ed／ex 等寫入形態；hook 的進程級失敗不再吞成 exit 0，非阻擋錯誤轉告模型；consumer 專案自有 hook 有了清冊與自動接線；版本生命週期新增版本空窗與發版後回饋檢查。另有 Windows 路徑判定、Flutter 專案的 FVM 判定，以及多支 hook 的誤判修正。

### 對 consumer 的影響

#### 預設改變
- **version-release 的 `release`／`finish` 不再自動推進下一版**：標 completed 後，下一個 planned 版本維持 planned，命令印出以 `version-release start --version <下一版>` 轉 active 的提示，第二次收尾提交的訊息改為「標記完成」。要沿用舊行為，帶 `--activate-next`。發版後到下一版轉 active 之間沒有 active 版本屬於預期（版本空窗，見 Changed），期間建根票一律帶 `--version`。version-release skill 為 3.0.0。
- **SessionStart 依專案 hook 清冊重建 `settings.local.json` 的 hooks 區段**：新增 `project-hook-registry-sync-hook.py`，讀 `.claude/project-integration/hook-registry.yaml` 重建 hooks 區段，其他鍵不動，內容有變才寫檔。清冊外的條目中，指向不存在檔案的幽靈註冊、腳本已在 `settings.json` 或 dispatch registry 註冊的框架重複，移除並列出；由清冊產生、而該列已從清冊刪除的條目，同樣移除並列出；其他條目保留並示警。在 `settings.local.json` 手寫專案自有 hook 的 consumer，把它們寫進清冊（格式見 `.claude/references/project-hook-registry-format.md`）。清冊格式錯誤、版本不支援、timeout 非整數或讀寫設定檔失敗時，不寫入並報錯。
- **sync-pull 收回自己寫入的 hook 註冊**（tarrragon/claude#68）：`auto_register_hooks` 把寫入 `settings.json` 的 command 記在 `.claude/.sync-state.json`；腳本已不在清冊（上游改名或移除），或已由 dispatch registry 或其他項目註冊時，收回並在 stdout 列出。沒有紀錄的項目（上游原有、手寫、紀錄建立前寫入的）不移除；其中腳本已由 dispatch registry 執行者，只警告並列出位置與刪除方法（見 `.claude/commands/sync-pull.md`〈6. 幽靈註冊處置〉）。`.sync-state.json` 讀不到或損毀時不收回任何項目。
- **SessionStart 的 framework issue 檢查沒有登記檔就不連線**：檢查只查 owned-issues 登記檔列出的 issue 編號，不送專案名；沒有登記檔時不發任何 gh 命令。登記檔在主 repo 的 `.claude/state/framework-issue-owned.json`，在 worktree 內執行也寫到主 repo。把專案目錄名送到 GitHub 的前綴搜尋，只剩用戶明示執行 `framework-issue rebuild-owned` 一條路；該命令送出前列出將送出的資料，`--dry-run` 只列不送。原本靠 SessionStart 前綴搜尋找到自有區段的 consumer，執行一次 `rebuild-owned` 建立登記檔。
- **PreToolUse hook 放行時不再輸出 permissionDecision allow**：acceptance-gate、bash-write-boundary-guard、test-timeout-pre、bash-edit-guard、external-query-guide、ticket-file-access-guard、ticket-path-guard、agent-ticket-validation、agent-dispatch-validation、file-type-permission、error-pattern-flat-gate、branch-verify、presence-detection 放行時不帶 decision，交回平台的權限流程；deny 與 additionalContext 提醒不變，presence-detection 的 warn 模式訊息改走 additionalContext。影響：非 auto mode 下，allow 規則以外的 Bash 命令會重新出現權限提示（與下一條新增的 allow 規則一起看）；WebFetch 到 allow 規則以外的網域會重新出現權限提示；工作目錄外的首次 Read 改由平台規則決定；settings 沒有放行 Edit／Write 或 Agent 的環境，這些工具的權限也交回平台判定。
- **框架 `settings.json` 新增例行框架命令的 Bash allow 規則**：ticket、worktree、doc、mermaid-ascii 的全部子命令，以及 project-init check／--version、skill-sync list、version-release check。升級後這些命令不再逐次核可；會推送、發佈或安裝的子命令仍會提示。
- **SessionStart 的 `.gitignore` 缺項檢查**：比對改用巢狀寫法 `.claude/**/<名稱>`，用根層寫法的 consumer 升級後會多列缺項（只提醒，不阻擋），依 `.claude/README.md`〈首次安裝〉第 5 步改寫條目。缺項除了提醒模型，也以 systemMessage 列給使用者。必要清單改由 manifest 推導，新增 `coverage/` 與 `.claude/tool-results/`。
- **設了 `core.hooksPath` 時不安裝 git hook shim**：`core.hooksPath` 不指向預設 hooks 目錄時，不再安裝 reference-transaction 與 pre-commit 兩支 shim，改在 stderr、日誌與 SessionStart 提醒中警告。stderr 前綴改為 `[git-ref-transaction-guard-install]`。

#### 收緊
- **Bash 寫入守衛補上未檢查的寫入形態**（tarrragon/claude#103）：bash-write-boundary-guard 與共用其路徑抽取的 bash-edit-guard 一起生效。
  - python3 腳本檔形態與 `node -e` 寫入受限路徑會被擋。腳本讀得到時解析其中的寫入目標，讀不到時以參數中受限頂層目錄的字面路徑判定。
  - mv 的來源，以及 rm／unlink 的引數，落在 `lib/`、`test/`、`.claude/**` 會被擋。`git mv` 不受影響；路徑含 `.venv`、`__pycache__` 等快取目錄、`hook-logs`、`.git`、`.github` 者略過。刪除已追蹤檔案改用 `git rm`；未追蹤檔需要刪除或移出時，停手回報。
  - ed／ex 的位置參數視為寫入目標，寫 `lib/`、`test/`、`.claude/**` 會被擋。
  - python 內嵌腳本有寫入呼叫但目標無法常數化，而原始碼或同一命令含受限頂層目錄的路徑時，改為 deny。會誤擋的情形：腳本讀受限路徑，再寫到動態組出的範圍外路徑；輸出目錄以字面 `/tmp` 給出或用 tempfile 時不擋。被擋時改用 Edit，或停手回報。
  - 以 Bash 寫入 ticket md（含腳本檔與 `node -e`）會被 deny，訊息指向 ticket track 與 Edit，Edit 不可用時停手回報；寫 `docs/**`、`CLAUDE.md`、`CHANGELOG.md` 只提醒。
- **以 Edit 改票檔 frontmatter 的判定**：
  - ticket-file-access-guard 改依 old_string 在檔案中的位置判定：任一出現位置落在 frontmatter 就 deny，包括 `where.files` 底下帶 `::read`／`::write` 的巢狀行。`where.files` 後綴改用 `ticket track set-where`，version 與 wave 用 `ticket migrate`。判定不了時（讀檔失敗、沒有 frontmatter、找不到 old_string 等）退回原本的字面判定。
  - 從主 session 改同 repo 相鄰 worktree 票檔的 frontmatter 會被擋。
  - ticket-path-guard 補絕對路徑正規化：以絕對路徑 Edit 既有 `.claude/tickets/` 下的檔案，由放行改為阻擋。
- **新增 analysis-before-edit-checkpoint**：子代理人執行 IMP 時，Problem Analysis（形態 T 為 Test Results）仍是範本，就以 Edit／Write 寫產品檔會被 deny，訊息附章節與 append-log 命令；CLI 自動寫入的查重紀錄、派發日誌、Commit 規範不算已填；DOC／ANA 不受影響。PM 與線 session 改 in_progress 票 `where.files` 內的檔案時只收到提醒。
- **NotebookEdit 納入保護分支與主線程寫入守衛**：`settings.json` 的 NotebookEdit matcher 註冊 main-thread-edit-restriction 與 branch-verify，NotebookEdit 寫入保護分支或主線程受限路徑，由不受檢查改為 deny，與 Edit／Write 一致。MultiEdit matcher 仍未註冊這兩支守衛，去留排入 3.4.0。
- **main-thread-edit-restriction 不再因開發分支放行**：主 checkout 切到 feat／fix 分支後，主線程以 Edit／Write 改產品路徑不再因開發分支放行，改由路徑權限判定；在主 checkout 開分支、由主線程編輯的做法會被擋。開發分支放行只對 linked worktree 內的檔案成立，請改在 worktree 內修改。
- **plugin 版 serena 的寫入工具寫文字檔會被 deny**：`mcp__plugin_serena_serena__` 前綴的五個寫入工具納入 mcp-write-tool-on-text-file-guard 的 matcher，對 `.md`、`.yaml` 等文字檔的寫入改用 Edit／Write。
- **派發驗證的 `.claude/` 路徑歸屬依目錄邊界判定**（tarrragon/claude#132）：agent-dispatch-validation 判定派發目標 `.claude/` 路徑的歸屬時，改為依目錄邊界比對。與專案根同字首的其他 repo，例如專案根 `/a/proj`、目標 `/a/proj2/.claude/…`，原本當成本 repo，不用 worktree 也放行；現在判為外部 `.claude/`，派發被擋。
- **ANA 與 DOC 的 spawn 規劃部分落地時擋下 complete**（tarrragon/claude#70）：原本只擋落地為 0 的 ANA，現在 ANA 與 DOC 只部分落地也會被擋，訊息列出未落地數；以 `--source-ticket` 指向本票的反向血緣計入落地數，Solution 中的落地確認區段不計入規劃數。依 quality-baseline 規則 5，逐項建票、登記並處理 spawn request，或逐項標註豁免理由。
- **ticket CLI 寫入前檢查多兄弟前驅**（tarrragon/claude#54）：`ticket create`、`set-blocked-by`、`set-parent`、`add-child` 在寫入前檢查，一張票同時依賴 2 張以上未完成的兄弟票時拒絕寫入；原本要到 claim 或 complete 時才由 hook 擋下。
- **ticket CLI 拒絕把子票掛到已結案的父票**（tarrragon/claude#70）：`ticket create`（子票）、`add-child`、`set-parent` 在父票為 completed 或 closed 時以 `PARENT_TERMINAL` 拒絕，沒有 `--force`。追加工作改用 `--source-ticket <父票>` 建衍生票，或先重開父票。
- **sibling-blockedby-validator 匯入失敗時阻擋**（tarrragon/claude#58）：ticket_system 無法匯入時，擋下 `ticket track claim`／`complete`；其他命令不受影響。
- **`git worktree remove` 查不到 worktree 狀態時阻擋**（tarrragon/claude#97）：worktree-remove-deliverable-check 查不到 worktree 狀態時改為阻擋，原本當成乾淨放行；hook 例外時也改為阻擋。常見觸發是 hook 行程的 cwd 與命令預期的目錄不同，相對路徑指到不存在的位置；以絕對路徑或在主 repo 根目錄執行的寫法不受影響。
- **兩支守衛在判定例外時阻擋**（tarrragon/claude#97）：skill-sync-push-residue-gate 只在 `skill-sync push` 命令、且殘留檢查本身拋例外時由放行改為阻擋，其他 Bash 命令不受影響；isolated-subagent-main-write-guard 只在能確認是隔離代理人的檔案寫入、且判定拋例外時 deny，訊息要求代理人停手、寫 NeedsContext、交回 PM，PM 與一般代理人維持放行。兩支都寫 stderr 與日誌。
- **git 相關守衛依命令實際作用的目錄判定**（tarrragon/claude#97）：
  - 廣域 git add 守衛與 commit-stage-guard-gate 改以命令實際作用的目錄判定，子 shell 或同層的 `cd`、`git -C` 指到哪個 repo 就讀哪個 repo。`cd` 或 `-C` 的目標含變數、命令替換、`cd -`、`popd`，無法靜態解析時，兩支 hook 都會阻擋，並要求改寫成字面絕對路徑。commit 內容守衛只對 session 所屬的 repo 生效，對其他 repo 的 commit 維持不擋。teaching-sync SKILL 第 8 步已改成字面路徑佔位符（2.0.1）。
  - acceptance-gate、phase4、sibling 三支讀票 hook 改依 ticket 命令實際作用的 repo 判定：作用在其他 repo 的 ticket 命令一律放行，交給該 repo 自己的 hook；目錄含變數、命令替換等無法靜態解析時，acceptance-gate 阻擋並要求改寫成字面路徑，phase4 與 sibling 維持修改前的判定。
- **commit 內容守衛新增 doc validate 檢查**：PreToolUse 與 reference-transaction 兩條路徑共用。commit 觸及 doc skill 的 spec／usecases／events／domain-map 下帶 frontmatter id 的 `.md` 時，本次變更新增的 doc validate 錯誤會被 deny；提交前已有的錯誤放行，新檔的錯誤全部算新增。工作區內容與 index 或 commit tree 不一致時降為 warn。合併 commit、proposals、對其他 repo 的 commit 不檢查。doc CLI 逾時、失敗或輸出無法辨識時放行，並寫 stderr 與日誌。每個觸及節點跑兩次 doc validate，單次逾時 30 秒，一次提交大量節點時 commit 會變慢。reference-transaction 路徑也適用於用戶在終端自己執行的 commit。
- **Flutter 專案有 `.fvmrc` 時要求經 fvm**（tarrragon/claude#119）：新增 Bash 守衛 fvm-launcher-guard，專案有 `.fvmrc` 時，未經 fvm 直接執行的 flutter、dart 命令會被 deny，訊息附 `fvm …` 改寫。l10n-sync-verification-hook 自動執行 gen-l10n 時改用共用判定，有 `.fvmrc` 時經 fvm 執行；有 `.fvmrc` 但沒有安裝 fvm 時，回報失敗並阻擋。
- **pre-test-hook 擋下以 run-with-timeout 包裝 `worktree merge` 的命令**：外層逾時會把排隊時間算進去，訊息附不包裝的改寫（重導向保留在外）。
- **sync-pull 的 hook import 煙霧測試在 macOS 上改為實測**：`test-hook-imports.sh` 不再依賴 `timeout` 指令，只載入模組、不跑 hook 主流程，依 PEP 723 宣告經 uv 帶入依賴。真的有 import 斷裂時，sync-pull 會以非零結束；uv 不存在或依賴無法解析（離線等）時，歸為無法判定，示警並跳過，不回非零。
- **只擴大提醒範圍，放行與阻擋結果不變**：
  - acceptance 記錄檢查只看 frontmatter 的 acceptance 是否全勾選，body 的關鍵字不再算通過，未全勾選時輸出警告（tarrragon/claude#70）。
  - complete 時，`where.files` 的產出只在未提交變更、沒有進入含該票號的 commit，輸出「產出未 commit」警告（tarrragon/claude#70）。
  - style_checker 的 i18n 樣式只放行整串為全大寫常數形態的字串，大寫開頭的 UI 文字會被報出；`'OK'` 這類全大寫短字串仍放行（tarrragon/claude#105）。
  - post-test-hook 新增報出 Mocha 的 `N failing` 與 pytest 的 `ERROR collecting`；與測試命令同列的完成類 ticket 命令，回顯 body 中的 FAILED 不再報（tarrragon/claude#58）。
  - process-skip 守衛：只剩擁有者 session 已結束的派發條目時，原本把省略提醒靜音，改為照常提醒；存活 session 的條目與 registry 讀不到時的判定不變（tarrragon/claude#89）。

#### 放寬
- **防護類 hook 票的證據判定能認更多寫法**（tarrragon/claude#70）：complete 時，acceptance-gate 的證據判定認得帶 hook 名或區塊標頭含 hook 名的 `[YYYY-MM-DD HH:MM:SS] LEVEL - ` 日誌行，以及同一行寫「放行」或「阻擋」並附「觸發條件：」。新增兩種標記：`證據不適用（<類別>）：<理由>`、`延後取證（<類別>）：<ticket-id>`，各抵扣一個證據類別；失敗語意不接受標記。寫法見 ticket-body-schema〈證據寫法與三種標記〉。原本靠過渡期放行通過的票，改由新判定直接認定。
- **UserPromptSubmit 不再丟棄 prompt**（tarrragon/claude#77）：command-entrance-gate 對「pending 且與 prompt 相關」的票，由 exit 2 改為放行並以 additionalContext 給認領引導（含代理人與主線程兩種 `claim --as` 寫法）；prompt 引用或最新的 in_progress 票缺決策樹時，也改為放行並提醒。在目前的呼叫路徑下，這支 hook 不再回 exit 2。
- **acceptance-gate**：ANA 票 multi_view_status 值非法時，complete 由阻擋改為放行並警告，與缺標註同級。同一命令中先 complete 全部未完成子票、再 complete 父票時，不再因讀到鏈前的票面而擋下父票；子票排在父票之後、部分子票不在鏈內或無法解析時維持阻擋（tarrragon/claude#54）。
- **phase4-decision-enforcement**：complete 前命中延後語句，由阻擋改為警告（訊息含原阻擋全文），phase4 閘門本身仍阻擋。ticket-tracked 與 history 錨點接受 `#123`、`owner/repo#123` 形式的 issue 引用。豁免標記的理由含 `>` 時原本剝不掉、marker 內的延後語句被當正文掃描，現在放行。
- **sibling-blockedby-validator**：前驅之間成環、而目標票不在環上時，不再阻擋（tarrragon/claude#54）。
- **5w1h-compliance-check 的代理人清單改由 `.claude/agents/` 推導**：現役但原寫死清單未列的代理人由 deny 改為放行；已廢的 memory-network-builder 由放行改為 deny。目錄讀不到時跳過執行者檢查並示警，任務類型檢查照常。
- **wrap-skill-yaml-consistency**：以 Edit／Write 修改 `wrap-decision/SKILL.md` 或 `.claude/config/wrap-triggers.yaml` 時，映射檔不存在改為放行，並以 stderr 與 additionalContext 說明比對未執行、附最小範例；映射檔存在但無法解析時仍阻擋。提交階段的 commit-stage-guard-gate 沒有同步放寬，見 Known issues。
- **domain-import-lint**：沒有 `lib/domain` 的專案直接放行，連同並行期「無法解析」的阻擋一起略過；有 `lib/domain` 的專案行為不變。
- **bash-edit-guard 的裸 cd 判定**：`cd <專案根>;cmd`、`cd <專案根>&&cmd` 這類專案根還原改為放行；引號內有括號、子 shell 內 cd 的命令不再誤擋。另有一處收緊：引號內的左括號原本會把其後真正的裸 cd 藏起來，現在照常擋下。
- **skill 殘留檢查**：shell 程式碼區塊內以 `\` 續行的命令，在最後一個實體行加豁免標記即整條豁免，sync-push 的殘留閘門由阻擋改為放行。
- **workspace-wipe-guard**（tarrragon/claude#120）：對主 repo 的 linked worktree 執行清空類命令時，若沒有派發綁定、且該 worktree 只有刪除（或沒有變更），不再套用主 repo 的並行期與未提交條件；帶 `-x`／`-X` 的 `git clean` 不在放寬範圍。擁有者 session 已結束（例如 /clear 之後）的派發條目仍計入佔用，並行期判定不變：/clear 後子代理與背景命令仍可能寫檔。
- **保護分支上的豁免**：branch-verify 在同 repo 任意子目錄的 `README.md` 改為放行，與 pm-role 的可寫宣稱一致。branch-verify 與 main-thread-edit-restriction 的路徑判定加上目錄邊界與磁碟機路徑辨識，同字首的兄弟目錄與 Windows 上 worktree 內檔案的誤擋解除（tarrragon/claude#132）。
- **agent-dispatch-validation**：實作名單外的代理人（例如 Explore）的 prompt 沒寫任何路徑、只帶票號時，不再依票面 `where.files` 判成需要 worktree。
- **bash-git-protected-branch-guard 在 dispatcher 下的失敗**（tarrragon/claude#97）：單支逾時、載入期例外、registry 不可讀時由回 2（擋下全部 Bash 命令）改為回 1；保護分支 commit 的檔案集合無法列舉或 staged 清單讀取失敗時，仍在 hook 內阻擋。
- **uc-reference-validation 與 `doc uc verify`**（tarrragon/claude#54）：`.claude/` 下的檔案不再檢查；子樹段只截掉副檔名段，字母子段仍判為違規。兩者共用判定，接進 CI 的 `doc uc verify` 會少報這兩類，原本失敗的驗證可能改為通過。
- **handoff Stop hook 只對建立交接檔的 Claude 行程阻擋**（tarrragon/claude#45）：交接檔寫入建立者行程，同一 repo 的其他 Claude 行程改列建議性任務，不再被阻擋；查不到行程資訊時照擋。
- **path_permission 放行 `.claude/lib/`**（tarrragon/claude#56）：主線程以 Edit／Write，以及主 checkout 的 Bash 寫入，可修改 `.claude/lib/` 下的檔案，與 `hooks/`、`skills/` 一致；`lib/`、`test/` 等產品路徑仍拒絕。
- **reference-stability-rule8-guard 的專案路徑軌**（tarrragon/claude#56）：引用 `docs/todolist.yaml`、`docs/work-logs/` 不再提示；其他命中的提示改以 additionalContext 送達模型，原本只寫 stderr。

#### linked worktree 內的根判定（tarrragon/claude#97）
以下各條的受影響條件相同：session 在 linked worktree 內工作，或從主 checkout 啟動後 cd 進 worktree，而環境的專案根仍指主 checkout。只在主 checkout 工作的 consumer 不受影響。
- **票務與共用狀態改讀主 checkout**：在 linked worktree 內執行的 hook 與 ticket CLI，改讀主 checkout 的票面、todolist、handoff pending、worklog，不再讀 worktree 內的舊副本。涵蓋 lib 層 hook_ticket、hook_io、todo_pending_registry、handoff_utils，讀票面與 SessionStart 類 hook，ticket CLI 的 version、audit_version、blocker_resolution。lib 層未傳根時改用共用狀態根：以未傳根方式呼叫 validate_ticket_unified、find_active_in_progress_ticket、is_handoff_recovery_mode 的 hook，看不到只存在 worktree 的票或 handoff。判定改變的守衛：sibling-blockedby-validator、ticket create／migrate 的版本凍結閘與版本註冊檢查、bare-commit-guard 的宣告範圍、stop-worklog-handoff-sync-check、handoff-auto-resume-stop、worktree-commit-before-dispatch；它們在 worktree 內的判定改為與主 checkout 一致，只有 worktree 副本與主 checkout 不一致時結果才和修改前不同。git 呼叫維持原根，但對某檔自身歷史的 rev-list／diff 跟著該檔所在的 checkout；以被擋 session 所在根為鍵的靜音 flag（`.stop-blocked`、`.stop-sync-check-blocked`）仍每個 checkout 一份。新增副作用：worktree 內的 session 也會把主 checkout 上 stale 或孤兒的 handoff pending 歸檔到主 checkout 的 archive。已知限制：stop-worklog-handoff-sync-check 與 session-start-scheduler-hint 的 active 版本 regex 只認 status 緊接 version 且不帶引號的寫法，todolist 不符時兩支 hook 靜默退出；todolist 讀不到時版本凍結閘放行且無訊號；兩者排入 3.4.0。
- **守衛的作用面判定改依命令實際作用的 checkout**：新增 `get_action_root(payload)`，依 payload 的 cwd 求作用根；路徑相對化、host 比對與作用面判定改以 worktree 為準。收緊：bash-git-protected-branch-guard 的 host 根改跟作用根，cwd 位於 linked worktree 時以 `git -C <主 checkout> commit` 寫入保護分支，原本放行，現在 deny；git 原生 reference-transaction guard 只做內容檢查、不守保護分支，這條路徑原本沒有任何防護。在主 checkout 操作、經合併閘門與 ticket track commit 的提交不受影響；缺 cwd 時沿用修改前的判定。
- **bash-edit-guard 的裸 cd 還原改以 worktree 根判定**：`cd <主 checkout 根> &&` 改為被擋，`cd <worktree 根> &&` 改為放行。規則一的文字對齊排入 3.4.0。
- **讀框架設定改讀載入中的 `.claude`**：新增 `get_code_root`（hooks）與 `get_cli_code_root`（ticket CLI）。讀框架設定的 hook（rules、agents 定義、各 hook 設定檔）改讀載入中的 `.claude`；ticket CLI 讀 lib 與 sync-skills.yaml 等設定改取 CLI 程式碼所在的 checkout，不再依 `CLAUDE_PROJECT_DIR` 或 cwd。收緊與放寬並存：agent-dispatch-validation 改依載入中 `.claude` 的 agents 定義判定；在 worktree 內，ticket create 的可攜問題 dedup 閘改依該 worktree 的 sync-skills.yaml 判定 private skill；兩者都只在 worktree 改了對應檔、尚未合入時，結果才和修改前不同。project-hook-registry-sync 在上述情境改寫主 checkout 的 `settings.local.json`，產生紀錄改依 code root 雜湊分檔。升級注意：舊的 generated.json 不再讀取，升級前已從清冊移除的列會判為 kept_unlisted，只回報、不刪除，需手動清理。已知限制：沒有對應 checkout 的安裝形態（例如 uv tool 全域安裝）會退回 cwd 的 git 頂層，在 worktree 內載入該 worktree 的 lib。
- **需要主 checkout 根的判定**：新增 `hook_base.get_main_checkout_root`，依 checkout 結構求出主 checkout 根，不呼叫 git，解析失敗回 None。收緊：isolated-subagent-main-write-guard 改依主 checkout 根判定，isolation 代理人位於主 repo 樹外的 sibling worktree 時寫入主 checkout 的檔，原本漏擋，現在 deny；寫入自己 worktree 內的檔不受影響；解析失敗時沿用修改前的判定。放寬：agent-dispatch-validation 在 hook 根位於主 repo 內的 agent worktree（`.claude/worktrees/<name>`）時，prompt 中指向主 checkout `.claude` 的路徑原本誤判為外部 repo 而阻擋，現在依 ARCH-015 判為主 repo 樹內；其他 repo 與主 repo 樹外的 worktree 仍判為外部；解析失敗時沿用修改前的判定。worktree 合併與清理腳本的主 checkout 取根不在本版，排入 3.4.0。
- **全域 CLI 的自動重裝只在主 checkout 執行**：uv-tool-ownership-guard 與 ticket-reinstall-hook 遇到 symlink 形態的全域 CLI 版本不符時，只有在主 checkout 才自動執行 `uv tool install --reinstall`；在 linked worktree 內改為提醒，避免以未合併的 worktree 源碼覆蓋全域 CLI。判定以 `git rev-parse --git-dir --git-common-dir` 比對，git 失敗、逾時或輸出不完整時視為無法判定，不重裝、只提醒。提醒走 additionalContext 與 SessionStart stdout。shim 形態不受影響。已知限制：判定用的 `--path-format=absolute` 需要 git 2.31 以上，較舊的 git 在主 checkout 也只會提醒，排入 3.4.0。

#### 規則反轉
- **quality-baseline 規則 4 新增「進程級失敗不吞成 exit 0」**（tarrragon/claude#97）：import 期、直譯器啟動等 hook 尚未進入自身錯誤處理的失敗，不得攔成 exit 0，要以非 0 結束，由 runtime 記錄、框架讀取端轉告模型；exit 1 只用來表示 hook 本身失敗。hook-system-operations〈輸出規範〉與 hook-architect-technical-reference 同步改寫，移除「CLI 已知 bug，禁止 exit 1、ImportError 以 exit 0 加 stderr 處理」的舊指引。方向與舊指引相反：consumer 照舊指引寫的 hook，在改寫前仍會把 import 期失敗吞掉；error-pattern PC-135 的舊建議同屬此類。框架內的盤點改寫排入 3.4.0；consumer 自有 hook 請依新條文檢查 ImportError 的處理。

#### 安裝、首次安裝與升級
- **`.claude/README.md`〈首次安裝〉的 `.gitignore` 條目**：plans、analyses、migration-backups、`.version-release.yaml` 不再要求進 `.gitignore`，改列為不同步但可入版控。第 5 步的必要條目改為巢狀寫法 `.claude/**/<名稱>`，logs、state、worktrees 維持根層錨定。
- **skill CLI 的安裝指令改為 `python3 .claude/scripts/install-skill-clis.py`**：ticket CLI 與 branch-worktree-guardian 的 skill CLI 安裝提示、uv-tool-staleness 的 OUTDATED／MISSING 修復指令都改用此命令。README 保留 3 處 `uv tool install`：沒有框架專案時單獨使用 skill-sync，以及 symlink 形態的說明與復原指令。
- **v3.2.1 的 install-skill-clis 寫穿 symlink 的復原**：v3.2.1 的 install-skill-clis 在 SessionStart 寫 shim 時，會跟著 uv tool 建立的 symlink，把 shim 寫進 uv tool 環境的入口檔。以 `uv tool install` 安裝 skill CLI 的 consumer，若該 CLI 執行異常而 `uv tool list` 仍顯示已安裝，一般重裝修不好，以 `uv tool install --force --from <skill 目錄> <套件名>` 復原。本版不再覆寫非 shim 的既有執行檔，也不寫穿 symlink。
- **抽樣計數檔的舊目錄可以刪除**（tarrragon/claude#97）：language-guard、utf8-integrity-check、worklog-format-check 的抽樣計數檔改寫到 `.claude/hook-logs/_sampling/`。升級後，專案根的 `hook-logs/` 與 `.claude/skills/doc-flow/hook-logs/` 可以直接刪除，裡面只有計數檔。
- **專案自有 hook 的註冊位置**：3.2.0 列為已知問題的「consumer 專案自有 hook 沒有合法註冊位置」，本版以專案 hook 清冊處理，見〈預設改變〉的清冊一條與 Added。

### Fixed
- Windows 路徑（tarrragon/claude#132）：
  - path_permission 與 ticket-file-access-guard 的路徑正規化統一分隔符、折疊磁碟機代號大小寫，並以目錄邊界剝除專案根。代號大小寫不一的 `.claude/`、`docs/` 主線程 Edit 原本預設拒絕，現在放行；代號大小寫不一的 Bash 寫入 `lib/`、`test/` 原本漏判，現在攔下。
  - 派發驗證認得 Windows 磁碟機路徑。反斜線形式的 `.claude\` 路徑原本歸類為非 `.claude` 路徑，派發時沒用 worktree 就被擋；改為統一分隔符後依歸屬判定，本 repo 的 `.claude` 路徑依 ARCH-015 免 worktree，其他 repo 的 `.claude` 路徑判為外部並阻擋。
  - branch-verify 與 main-thread-edit-restriction 以共用的 `is_absolute_path` 辨識磁碟機絕對路徑。
- 合併閘門內建的 Flutter 測試與生成命令不再寫死 `fvm`，改依快照是否有 `.fvmrc` 或 `.fvm/fvm_config.json` 決定：沒用 FVM 的 Flutter 專案原本在閘門內因找不到 fvm 而失敗，改為直接執行 `flutter test`；有 FVM 設定的專案不變。`.claude/project-integration/merge-gate.yaml` 宣告的命令原樣執行，不補前綴。pre-test-hook 的改寫建議同樣依 cwd 是否使用 FVM 決定前綴，放行與阻擋判定不變（tarrragon/claude#119）。
- pre-test-hook 在 pubspec 只改版本號時，不再誤報依賴過期（tarrragon/claude#54）。
- path_permission、branch-verify、main-thread-edit-restriction 改以目標檔所屬的 checkout 為根做路徑相對化。在 worktree 內工作、但環境的專案根指向主 checkout 時，編輯 worktree 內的文件（Edit、NotebookEdit）原本會被誤擋，現在放行。取得目標根時若發生例外，沿用原本的根，判定與修改前相同，並寫 stderr 與日誌（tarrragon/claude#97）。
- 在 linked worktree 內執行的 hook，日誌與讀回狀態改經共用狀態根寫入主 checkout，不再各自留在 worktree；worktree 內的 session 也讀得到主 checkout 的去重紀錄，同一提醒不會在不同 checkout 重複出現。file-size-guardian、parallel-claim-audit 等日誌改放各 hook 的子目錄。已知限制：從 worktree 啟動的 session，file-size-guardian 的 auto-load 預算差值會與主 checkout 的上次量測比較，修正排入 3.4.0（tarrragon/claude#97）。
- session 範圍的狀態檔改經共用狀態根讀寫，包括 test-timeout-pre 與 post-test 的測試監控檔、session-experience 提醒狀態、wrap-decision tripwire 狀態、suggest-compact 計數。session 從主 checkout 啟動後 cd 進 worktree 時，同一 session 不再分裂成兩份狀態：測試監控檔能正常收尾，不在主 checkout 留下殘檔，提醒也不再重複。handoff stop flag 與 framework-rule-edit cache 不變。已知限制：tripwire 在缺 session_id 時使用的退路檔改為所有 checkout 共用一份，沒有 session_id 的事件會跨 checkout 共用 cooldown 與訊號累計（tarrragon/claude#97）。
- language-guard、utf8-integrity-check、worklog-format-check 的抽樣計數檔不再留在專案根的 `hook-logs/` 或 `.claude/skills/doc-flow/hook-logs/`；三支 hook 的 hook-logs 路徑補上漏寫的 `.claude`（tarrragon/claude#97）。
- owned-issues 登記檔改落在共用狀態根，worktree 內執行的檢查與主 repo 讀同一份。
- handoff-auto-resume-stop 與 handoff-reminder：指向查無票的孤兒 handoff 與 stale 同樣歸檔，不再阻擋退出、不列入提醒；票查詢模組載不到時保留 handoff，照常阻擋。
- sync-pull 的 `auto_register_hooks` 判斷已登記時併入 dispatch registry 的成員，已由 dispatcher 執行的 hook 不再被另外登記進 `settings.json`（字串不同時 Claude Code 會各執行一次）；補登的 command 改用 `uv run --quiet $CLAUDE_PROJECT_DIR/<path>` 模板，不再退化為裸路徑（tarrragon/claude#97）。
- project-init onboard 的 Hook 註冊涵蓋率判定併入 hook-dispatch-registry 的成員，與 SessionStart 的 coverage check 同一來源，dispatch 成員不再被列為未登記；受檢專案沒有 `.claude/lib/hook_registry.py` 時寫 stderr，退回只比對 `settings.json`。
- SessionStart 的合併稽核不再把剛建立、沒有自有提交或有未提交變更的 worktree 列為已完全合併。
- uncommitted-ticket-md-reminder 依同一條命令的 add 與 commit 判斷每個 ticket md 會不會進入這次 commit，已完整暫存的檔不再被列為未納入。
- pre-test-hook 不再因引號參數、heredoc 內文或註解中的 runner 字樣誤發「辨識不出測試呼叫」提醒。
- hook 訊息與 docstring 不再出現不存在的 `ticket track create`，改為頂層 `ticket create` 與兩條落地路線（3.2.0 已知問題）。
- `lib/hook_io.run_git`：未傳 logger 時，失敗、逾時、找不到 git 都記 warning；`git` 命令改帶 `--no-optional-locks` 與 `diff.autoRefreshIndex=false`，與 `lib/git_utils` 一致，唯讀查詢不刷新 index（tarrragon/claude#97）。
- `run_with_graceful_timeout` 在啟動子程序前就安裝 SIGTERM 轉送；子程序建立前收到的 TERM 改為建立後補送給子程序群組，不再遺失。
- line-board：compact 當下寫入的用量是 compact 前的值，不再據此標待 compact，改顯示「ctx compact 前 <百分比>%」；恢復開工通知改以 sessionId 寄給本專案名為「主控」的 session，找不到或不只一個時不送並記錄原因。
- hook-dependency-isolation-check 不再把 lib 遞移匯入的本地套件（ticket_system 等）判為未隔離（tarrragon/claude#54）。
- parallel-dispatch-verification 對目錄條目與未追蹤檔不再誤報缺失，缺失訊息提到 `::read`（tarrragon/claude#54）。
- workspace-wipe-guard 在命令無法切詞時，訊息改標「無法判定子命令的 git 命令」，不再標成 git stash 並附無關的安全形式（tarrragon/claude#54）。
- parallel-suggestion-hook 改讀 frontmatter 的 `parent_id`，不再讀不存在的 chain 欄位而零產出；使用者說「繼續」時，最近完成的票有 pending 的兄弟票或子票會輸出並行執行建議（tarrragon/claude#54）。
- agent-dispatch-logger 與 command-entrance-gate 不再把多層子票號截成父票號；command-entrance-gate 對票號緊接中文字的寫法也能擷取（tarrragon/claude#54、tarrragon/claude#77）。
- dispatch-count-guard 不再把否定句算成派發數；coordination-queue-line-check 收每一步任一位置的票號，他票命令內文提到協調票號、或以選項值寫進協調票時不再檢查（tarrragon/claude#54）。
- worktree-branch-check 的計數單位改為「個未提交變更」，已修改檔不再被稱為未追蹤（tarrragon/claude#54）。
- wrap-decision tripwire 的設定檔與程式只差次版號時不再每個事件寫 stderr；主版號不同時寫 stderr 與 warning 日誌（tarrragon/claude#77）。
- `.claude/references` 內以 `python3` 直接執行帶 PEP 723 依賴宣告之 hook 的示例，改為 `uv run --quiet`（tarrragon/claude#97）。

### Added
- 專案 hook 清冊：`.claude/project-integration/hook-registry.yaml`（格式見 `.claude/references/project-hook-registry-format.md`，timeout 以秒計，command 由產生器組出）、SessionStart 的 `project-hook-registry-sync-hook.py`、共用模組 `.claude/lib/project_hook_registry.py`。hook-registration-coverage-check 與 sync-pull 對 `settings.local.json` 的檢查，把清冊產生的條目視為合法註冊。
- presence-detection 新增專案級 skip_patterns 覆寫層：consumer 在 `.claude/project-integration/presence-overrides.yaml` 宣告要略過的樣式，不必改框架檔（tarrragon/claude#39）。
- hook-nonblocking-error-relay-hook，註冊在 UserPromptSubmit 與 PostToolUse。它從 transcript 增量讀出 runtime 記錄的 hook_non_blocking_error，以 additionalContext 告訴模型是哪支 hook、哪個事件，以及 stderr 的第一行，所以 hook 在 import 期崩潰之類非阻擋的錯誤，模型也看得到。每一筆另寫入 `hook-logs/_nonblocking_errors/<session>.jsonl`。`ticket track hook-liveness` 也會列出同名 hook 的這類錯誤筆數。relay 自身失敗時 fail-open，只寫 stderr 與日誌檔。已知缺口：hook 逾時與 subagent 路徑未實測，relay 自身失敗的結束碼取捨未定，兩者排入 3.4.0（tarrragon/claude#97）。
- `ticket track dispatch-check --release <agent_handle|agent_id>`：PM 明示放棄恢復某個本 session 代理人時，刪除它的派發條目；之後以 SendMessage 恢復該代理人時，`settings.json` 新增的 PostToolUse `SendMessage` matcher 會讓 active-dispatch-tracker 重新登記條目。已知缺口：背景工作完成而恢復的代理人不經 SendMessage，條目不會放回，目前只以 `[WARN]` 與文件約束，排入 3.4.0。ticket skill 2.53.0 起（tarrragon/claude#89）。
- analysis-before-edit-checkpoint-hook（PreToolUse Edit／Write），判定見〈收緊〉。
- fvm-launcher-guard-hook（PreToolUse:Bash，經 dispatcher），判定見〈收緊〉（tarrragon/claude#119）。
- dispatch-stall-reminder-hook（UserPromptSubmit）：本 session 帶票號、回合已結束的派發條目，三項停滯條件都成立時，以 additionalContext 提醒 PM；只提醒，不清理、不阻擋，失敗時放行並寫 stderr 與日誌。
- framework-issue `feedback`（`scripts/feedback.py`，唯讀）：以上一版發版 tag 的時間為界線，列出之後新開的 issue 與新觀測，未標記留言另列且不計入回饋數；可加 `--json`。查不到界線時以結束碼 2 要求 `--since`。
- framework-issue `rebuild-owned`：明示重建 owned-issues 登記檔，送出前列出將送出的資料，`--dry-run` 只列不送，gh 失敗時以結束碼 3 結束且登記檔不變。
- `.claude/scripts/rule8-stock-report.py`：以 rule8 守衛自身的判定掃描 tracked `.claude` 全樹，報告未豁免的專案層級識別符，依第一層目錄分組並逐檔列出，不阻擋任何操作（tarrragon/claude#84）。
- `sync-claude-push.py` 推送前，對本次會改變遠端的檔案輸出 rule8 掃描報告；只報告、不阻擋，掃描失敗時寫 stderr 並照常推送（tarrragon/claude#84）。
- hook-architect-technical-reference〈Hook payload 欄位對照表〉：common、各事件、各工具的 tool_input／tool_response 欄位，每列標明來源（官方 hooks 文件、工具定義、實機樣本）（tarrragon/claude#35）。
- `mcp__dart__run_tests` 的 PostToolUseFailure 註冊：post-test-hook 讀頂層 `error` 字串作為評估輸入；`error` 缺少、非字串或為空時只記日誌，不輸出（tarrragon/claude#35）。
- hook-liveness-summary 在 SessionStart 掃描 `settings.json` 中指向 `.claude/` 的裸路徑註冊，有命中時以 additionalContext 示警（tarrragon/claude#97）。
- `ticket track claim` 在檢查清單之後列出 error-pattern 衝突候選（上限 10 筆），比對與 complete 閘門一致；比對失敗時寫 stderr 與日誌，claim 結果不變（tarrragon/claude#91）。
- hook 撰寫用的根解析函式：`get_action_root(payload)`、`get_code_root`、`get_cli_code_root`、`hook_base.get_main_checkout_root`，各自的用途見〈linked worktree 內的根判定〉。
- skill-cli-sync-check 的提示為每個 skill 附上子程序呼叫點的 grep 範例，規則〈強制動作〉新增「結束碼或輸出語意有變時確認各呼叫端的非 0 分支」一步。

### Changed
- version-progression〈版本生命週期〉新增「版本空窗」與「發版後回饋檢查」：完整套件全綠後才把版本改為 completed，紅燈時維持 active；空窗期間建根票一律 `--version`，子票與 claim 不受影響，讀當前版本的工具走後備屬預期；回饋檢查完成、決定下一版是 patch 還是 minor 後才轉 active，有承諾未達成的回報就先發 patch。framework-issue escalation-flow〈規劃期的輸入清單〉加 patch 分診。
- multi-session-orchestration 的主控接續提示：找不到協調票時，第 3 步改為依用戶的答案寫進新建的協調票或當前處理的票；沒有 active 版本時附上 `framework-issue` 的 feedback 命令與回饋檢查提醒。
- verification-framework 新增〈complete 前置條件〉（後代未完成、協調票未配對用戶待辦、實驗器材殘留），寫明它們不屬退件理由但維持阻擋；檢查 3 補防護類 hook 票四項必含 acceptance 的例外。spawn 落地強制層的描述在 quality-baseline、ticket-body-schema、ticket-lifecycle 同步為「ANA 與 DOC 適用、部分落地亦阻擋」。
- acceptance-gate 在提前擋下時，complete 清單把未執行的項目標為未評估，不再顯示已通過或不適用（tarrragon/claude#70）。
- 防護類 hook 的 acceptance 模板，觸發驗證一條寫明兩種合格證據與不算證據的日誌行（tarrragon/claude#70）。
- version-tracking-consistency-guard 的八類漂移警告各自附「補法：」，寫出要改的檔與欄位。
- hook 註冊類建議句改為指向專案 hook 清冊；幽靈註冊一句改為說明三方合併與 sync-pull 收回兩種來源。project-init onboard 的「Hook 完整性」改名為「Hook 註冊涵蓋率」並寫明只量登記；onboard 與 hook 語言分類不再建議停用語言專屬 hook，改為說明 hook 會自行略過不適用的輸入（tarrragon/claude#53）。
- `.claude/config/hook-registry.yaml` 移除檔案已不存在的 6 筆項目（tarrragon/claude#53）。
- commit 內容守衛的 skill-trigger 提醒，同一 skill 目錄 2 檔以上合為一則並附檔數；skill-sync pull 收入的檔案不豁免。
- session-context-guard 改讀 line-board 的用量檔（45% 建議 /compact、30% 提示沒有進行中的票時可 /clear），讀不到才用票數門檻；建議文字改為在本 session /compact。
- rule8 守衛的 marker 位置敘述統一為「放在命中行本身，或命中行的上一行」，放在下一行不生效（tarrragon/claude#84）。PC-093 延後語句守衛擋下時，指出 add-exempt-marker 的合法出口（tarrragon/claude#103）。
- sync-pull「上游已刪除但本地已修改而保留」的提示標明上游改名的後繼路徑與相似度；舊路徑仍在 `settings.json` 註冊時，提示新舊兩支會同時執行並列出處置（tarrragon/claude#68）。
- `ticket track dispatch --isolation worktree` 寫入派發日誌 commit 後，以 stderr 提示推送；worktree-commit-before-dispatch 的拒絕訊息補上這個常見來源（tarrragon/claude#101）。
- line-board 0.14.0 與 statusline：空票序列為「佇列無票號」，附說明的收線標為收線寫法；statusline 與佇列行檢查 hook 共用單一 Python 佇列行解析，並與 lanes.ts 以共用案例表驗一致（tarrragon/claude#124）。
- 主線程預設拒絕訊息補上持票 session 的處置：執行 `worktree create <ticket-id>`，在 worktree 內修改後走 `worktree merge`（tarrragon/claude#77）。
- skill-body-size-check 與 uv-tool-ownership-guard 的提醒改以模型可見管道送出；confabulation-audit 與 python-environment-guard 在檔頭寫明受眾（tarrragon/claude#54）。
- error-pattern 衝突檢查的關鍵詞改為檔名權重 2、目錄權重 1，排除 README，清單上限 10（tarrragon/claude#91）。
- 移除：settings-registration-exec-guard-hook 的 3 筆註冊與檔案（移到 `hooks/archived/`，tarrragon/claude#97）；mcp-run-tests-validator 併入 pre-test-hook 並移除重複註冊；task-dispatch-readiness-check 移除走不到的分派對應檢查、HOOK_MODE 設定與 `agent-dispatch-warnings.jsonl` 記錄，缺 prompt 時 deny 不變。
- 框架檔移除專案層級票號（rule8 存量清理）：約 670 個檔（hook、skill、規則、references、methodologies、error-patterns 等）內的專案層級票號改為自足敘述或佔位符；行為不變。唯一涉及運行時字串的是 ticket claim 的簡化 WRAP 標題與少數 CLI help／錯誤訊息，改為不含票號，相關測試改為斷言不含票號；其餘皆為註解與文件。

### Known issues
- 專案 hook 清冊落地後，hook-registration-coverage-check 計算已註冊集合時仍不讀清冊，寫進清冊的專案 hook 仍會被列為「未註冊」。修正排入 3.4.0。
- `ticket track dispatch-check --release` 之後，背景工作完成而恢復的代理人不經 SendMessage，派發條目不會放回。排入 3.4.0。
- hook-nonblocking-error-relay：hook 逾時與 subagent 路徑未實測，relay 自身失敗的結束碼取捨未定。排入 3.4.0。
- 照舊指引（ImportError 以 exit 0 加 stderr）寫的 hook 仍會吞掉 import 期失敗，框架內的盤點改寫與 PC-135 的舊建議排入 3.4.0。
- 全域 CLI 自動重裝的主 checkout 判定需要 git 2.31 以上，較舊的 git 在主 checkout 也只提醒。排入 3.4.0。
- stop-worklog-handoff-sync-check 與 session-start-scheduler-hint 的 active 版本 regex 只認 status 緊接 version 且不帶引號的寫法，todolist 不符時兩支 hook 靜默退出；todolist 讀不到時版本凍結閘放行且無訊號。排入 3.4.0。
- 從 worktree 啟動的 session，file-size-guardian 的 auto-load 預算差值會與主 checkout 的上次量測比較。排入 3.4.0。
- 沒有對應 checkout 的安裝形態（例如 uv tool 全域安裝）讀框架設定時退回 cwd 的 git 頂層，在 worktree 內載入該 worktree 的 lib。wrap-decision tripwire 缺 session_id 時的退路檔所有 checkout 共用一份。
- MultiEdit matcher 未註冊 main-thread-edit-restriction 與 branch-verify，去留排入 3.4.0。worktree 合併與清理腳本的主 checkout 取根、bash-tool-usage 規則一對 worktree 根裸 cd 還原的文字對齊，排入 3.4.0。
- plugin 版 serena 的 matcher 列的是精確工具名，plugin 名稱不是 `serena` 時（`mcp__plugin_<plugin-name>_serena__` 形式）仍不會觸發寫入守衛。
- `mcp__dart__run_tests` 的 PostToolUseFailure payload 形狀未經實機確認，也未確認 dart MCP 測試失敗時走 PostToolUseFailure 還是 PostToolUse；形狀不符時 hook 只記日誌、不輸出。請 dart consumer 回報實際形狀（tarrragon/claude#35）。
- 已知讀錯 payload 欄位的 hook：comment-qa 讀 Write 的 `tool_response.success`，每次都判成失敗而跳過檢查；file-ownership-guard 從 Agent 的 tool_input 讀不存在的欄位，永遠解析不到票號；stop-worklog-handoff-sync-check 讀到的 `session_start_timestamp` 恆為 0。排入 3.4.0（tarrragon/claude#35）。
- sync-pull 的 hook import 煙霧測試逾時時印黃字跳過並回 0；高負載下整體可能超過 sync-pull 的 120 秒逾時。排入 3.4.0。
- 在共用主 checkout 建立或切換分支仍只有 SessionStart 提醒，`.claude/templates/settings-local-template.json` 仍預先放行 `git checkout`；阻擋與範本調整排入 3.4.0。
- session-context-guard 對主控也套一般線的門檻；退回票數路徑時計數不隨 /compact 歸零。排入 3.4.0。
- commit-stage-guard-gate 在 wrap-decision 映射檔（`.claude/skills/wrap-decision/references/project-integration/triggers-alignment.yaml`，不隨框架發佈）不存在時，仍阻擋提交 `wrap-decision/SKILL.md` 與 `.claude/config/wrap-triggers.yaml`；PreToolUse 的 wrap-skill-yaml-consistency 已降為警告，兩者不一致。本版未改這兩個檔，拉取 3.3.0 的提交不受影響；自行修改這兩個檔的 consumer 提交時會被擋。wrap-decision 在 skill 發佈庫維持 2.17.0。排入 3.4.0。（3.4.0 已解除：映射檔撤除，commit-stage-guard-gate 不再因此阻擋。）
- `/sync-pull` 的兩段式確認（3.2.1 已知問題）：兩次執行之間上游若有新提交，套用的清單可能多於確認時看到的。排入 3.4.0。
- `.claude/config/wrap-triggers.yaml` 仍有 2 個專案層級票號：commit-stage-guard-gate 因 `triggers-alignment.yaml` 不存在而擋下對該檔的修改，rule8 存量清理未能處理。（3.4.0 已解除：票號已移除，映射檔相關阻擋已不存在。）
- version-tracking-consistency-guard 內判定歷史票號的資料保留原值，未納入 rule8 存量清理。

---

## [3.2.1] - 2026-11-11

### Summary
3.2.0 承諾未達成的修補：Windows 上兩支 PreToolUse hook 失效（tarrragon/claude#132），以及 `/sync-pull` 在非互動環境的首次拉取必定中止（tarrragon/claude#131 在 3.2.0 未修的一半）。

### 對 consumer 的影響
- **Windows 上的 bash-write-boundary-guard 與 branch-verify**：專案路徑含反斜線時，bash-write-boundary-guard 不再拋 `re.PatternError` 而擋下所有含寫入目標的 Bash 命令；判定鏈改以正斜線比對、磁碟機代號統一大寫，範圍內（`lib/`、`test/`、`integration_test/`、`.claude/`）的 Bash 寫入在 Windows 上照常被擋。branch-verify 在保護分支上對 `.claude/`、`docs/` 等路徑的豁免，在 Windows 上恢復成立。POSIX 上兩支 hook 的行為不變。曾在本地自行修補這兩支 hook 的 Windows consumer，拉取時以上游版本為準。
- **`/sync-pull` 的全量 overlay 改為兩段式確認**：command 先不帶旗標執行腳本；需要確認時，腳本印出 dry-run 清單（將覆蓋、轉存、刪除）後以結束碼 1 中止，command 以 AskUserQuestion 附清單詢問，同意後帶 `--confirm-overlay` 重跑。三方合併路徑一次跑完，不詢問。
- **`sync-claude-pull.py` 新增 `--confirm-overlay`**：stdin 不是互動終端機且未帶此旗標時，全量 overlay 不再呼叫 `input()`，直接以結束碼 1 中止，訊息以「拉取已中止：全量 overlay 需要確認，但 stdin 不是互動終端機」開頭並指出旗標。在 CI 或包裝腳本執行首次拉取時，核對清單後加 `--confirm-overlay` 重跑；以 3.2.0 中止訊息字面比對的呼叫端需改用新字面。互動終端機未帶旗標時，維持 `Apply full overlay? [y/N]`。

### Fixed
- `bash-write-boundary-guard-hook.py`：`_resolve_candidate` 以函式作 `re.sub` 的替換值；判定鏈的三個路徑來源（checkout 根、候選路徑、所屬 checkout）統一為正斜線，磁碟機代號改大寫（tarrragon/claude#132）。
- `branch-verify-hook.py`：`is_exempt_path_on_protected_branch` 比對前統一路徑分隔符，磁碟機路徑折疊代號大小寫並視為絕對路徑（tarrragon/claude#132）。
- `sync-claude-pull.py` 與 `/sync-pull`：全量 overlay 的確認可由 `--confirm-overlay` 傳給腳本，確認發生在用戶看到 dry-run 清單之後；`.claude/README.md` 對 `/sync-pull` 行為的描述同步改為兩段式（tarrragon/claude#131）。

### Added
- error-pattern `TEST-LLM-003`：在 POSIX 主機上以反斜線字串模擬 Windows 路徑，只驗證到字串層；要以 `ntpath` 取代被測模組的 `os.path`，才會重現 Windows 上的判定鏈。
- system-misjudgment 1.3.0：新增系統檔 `references/python-os-path-platform.md`，系統索引表同步加列。

### Known issues
- `/sync-pull` 的兩段式確認：兩次執行之間上游若有新提交（發佈庫只在發版時推送），套用的清單可能多於確認時看到的；dry-run 清單每段只列 50 條，超過時註明未列出的數量。排入 3.3.0 評估。
- 其他 hook 的 Windows 路徑同型寫法尚未修正：`path_permission` 與 `ticket-file-access-guard-hook.py` 未折疊磁碟機代號大小寫；`agent-dispatch-validation-hook.py` 以未正規化的路徑比對；branch-verify 的前綴比對沒有目錄邊界（POSIX 亦然，本版維持原行為）。排入 3.3.0 評估。

---

## [3.2.0] - 2026-11-11

### Summary
sync-pull 的升級與首次安裝路徑、ticket 的版本維度，以及 consumer 文件對照實跑的修正。本版的主題有四個：sync-pull 首次安裝與中止時的結束碼、`.gitignore` 必要條目補上巢狀 `__pycache__`、ticket 落地與關票流程加上版本維度（後續版本落地票、凍結版本建子票）、ticket 範本的佔位符改為 HTML 註解。另有合併閘門、handoff 判定、README 與 sync-pull 說明對照實跑後的修正，以及 impeccable 的授權標示。

### 對 consumer 的影響
- **`.gitignore` 新增必要條目 `.claude/**/__pycache__`**：原本只忽略根層 `.claude/__pycache__`，巢狀目錄（skills、hooks 等）下的 `.pyc` 被 `git add .claude` 提交後，執行 Hook 與腳本會重寫它們，sync-pull 以「.claude 有未提交的變更」拒絕拉取。SessionStart 的 gitignore 檢查會列出缺少的條目，`.claude/README.md`〈首次安裝〉第 5 步的命令也會印出新條目，請補進 `.gitignore`。已提交過 `.pyc` 的專案，清除方式見 `.claude/README.md`〈更新到新版本〉的「拉取被拒，而未提交的變更只有 `.pyc`」：`git rm -r --cached --quiet -- '.claude/*__pycache__*'`、補 `.gitignore` 條目、提交一次。
- **shim 化 skill 不再用 `uv tool install`**：doc、project-init、version-release、mermaid-ascii、skill-sync 的 SKILL.md 與 project-init 的提示訊息，原本的安裝與重裝指示改為說明 shim 由 SessionStart 的 `install-skill-clis.py` 安裝，改 source 即時生效，不需重新安裝。CLI 顯示 not installed 或 outdated 時，執行 `python3 .claude/scripts/install-skill-clis.py`。以 `uv tool install` 裝過這些 CLI 的環境不需處理。`install-skill-clis.py` 另支援 `--help`，未知引數會報錯並以結束碼 2 結束，不再直接安裝 shim。
- **sync-pull 首次安裝**：`/sync-pull` 與腳本結尾的「新專案初始化」提示由多行改為一行，指向 `.claude/README.md`〈首次安裝〉，初始化步驟只留 README 一份。`sync-pull.md` 的決策表新增「轉 `.sync-conflicts` 的本地檔」一列，§5 清理 `.sync-conflicts` 前須先對照拉取輸出的清單與 `git status`，確認檔案已放回或確定不要才刪。
- **`sync-preserve.yaml` 寫 `preserve: []`**：沒有安裝 PyYAML 時，備用解析器原本拒收空清單並以 traceback 中止。現在視為空清單；tab 縮排與非空的 inline 寫法仍會被拒，但改為 stderr 說明原因、位置與處置，結束碼 1，沒有 traceback。
- **sync-pull 全量 overlay 確認中止**：在確認提示答 N 或 stdin 為 EOF 時，腳本以結束碼 1 結束，並印出未更新、未寫基準點與重跑處置，不再印「成功拉取」後以結束碼 0 結束。呼叫端若以結束碼判斷成敗（CI、包裝腳本），中止現在會被視為失敗。在可互動的終端機重跑，或先建立基準點。
- **hook 註冊的處置改為回報 framework issue**：`sync-pull.md`〈Hook 完整性驗證〉與〈幽靈註冊處置〉不再要求 consumer 把 hook 補進或搬到 `settings.json`（該檔由上游提供，sync-pull 會覆寫）。依註冊對象分三列處置：框架 hook 上游已註冊，從 `settings.local.json` 刪除重複；框架 hook 上游未註冊，回報 framework issue，local 的註冊暫時保留；專案自有 hook，回報 framework issue 並說明框架尚未提供合法註冊位置。`hook-registration-coverage-check.py`、project-init 與 sync-pull 腳本輸出的建議句同步改為這三種處置，偵測與攔截條件不變。
- **impeccable 的授權例外**：`.claude/skills/impeccable/` 採 Apache 2.0，其餘為 MIT。新增 `.claude/THIRD-PARTY-NOTICES.md` 列出第三方元件的授權（impeccable 為 Apache 2.0；asd-ste100 為 MIT，改寫自三個社群 skill），並隨 sync 出現在發佈庫根目錄。再發佈 `skills/impeccable/` 時須保留其 `LICENSE` 與 `NOTICE.md`。`LICENSE` 保持 MIT 標準全文，例外不寫進該檔。
- **ticket 範本的佔位符改為 HTML 註解**：`ticket create` 產生的選填與必填章節，原本以可見文字寫「（選填：…）」，與作者寫的內容同形，漏填時殘留在票面（tarrragon/claude#33）。現在寫成 `<!-- 必填：… -->` 形態，渲染時不可見。存量票的可見舊形態不會被改寫，讀取端（驗證與執行日誌檢查）仍認舊形態。`append-log` 寫入時會逐行剝除舊形態的可見佔位符。
- **`ticket track complete --yes-spawned`**：spawned 票的版本嚴格大於 ANA 版本時（落地在後續版本），complete 只印資訊，不要求確認；同版本、較早版本、查無票與版本無法解析者維持原本的確認。依「後續版本落地」流程建票的 ANA，不必再帶 `--yes-spawned`。
- **從 3.1.0 以前升級的第一輪 sync-pull**：解完衝突後 `--resolve-done` 會回報沒有 pending base，這是預期行為。改跑一次一般 `sync-pull`；有衝突就解完再 `--resolve-done`，沒有衝突時 base 會直接推進。不要手改 `.sync-state.json`。從 3.0.x 升級到 3.2.0 同樣適用。

### Fixed
- ticket 版本維度：
  - `ticket track query` 的 Spawned 進度改為跨版本讀取，後續版本的落地票不再顯示 not_found。
  - `ticket create` 在凍結版本的 ANA 下建子票時提示子票會繼承父票版本，給出 `--version <目標版本> --source-ticket <ANA-ID>` 的可複製命令；提示改走 stdout，模型看得到。
  - acceptance-gate 的 ANA 落地訊息改為依落地票版本給 `--parent` 或 `--version … --source-ticket`。
  - 防護類 hook 的 acceptance 模板依票型套用，驗證端同步。
  - `set-blocked-by` 寫入前偵測循環，成環時以 `BLOCKED_BY_CYCLE` 拒絕，環路含跨版本。
- acceptance-gate：同命令鏈時 Phase 4 與自檢項不再誤報；擋下串接命令時，訊息說明評估時點與前段寫入未執行。
- handoff 孤兒判定：有 target 時，目標查無即判為孤兒，來源仍在也一樣。
- `ticket track commit` 可提交已被 ignore 的路徑被停止追蹤（刪除）。
- 票面編輯：
  - `ticket-file-access-guard-hook` 放行 Read ticket md，並以 additionalContext 給查詢建議；放行的章節清單補齊現行章節。
  - `append-log --replace` 只覆寫人寫部分，保留 Context Bundle 自動區塊與 CLI 產生的子節。
  - `find_section` 與 append-log 的 H2 降級認得 code fence，fence 內的 `## ` 範例不再被當成章節。
- 建票端對 `how.strategy` 盤點表的判定與 complete 端一致：格式不符或表頭缺產生路徑時，建票即警告。
- `where.files` 宣告檢查前移到派發前：ANA 缺 `::write`、IMP 漏宣告時，dispatch-readiness 擋下。
- 合併閘門未宣告時，快照根目錄沒有 `pubspec.yaml` 就不選 Flutter 套件，非 Flutter 專案只改 `docs/` 不再執行 `fvm flutter test`（worktree SKILL 與 README 同步）。
- `askuserquestion-reminder-hook` 對 Agent 呼叫不再輸出 `permissionDecision: allow`；stdin 非 JSON 或例外時 fail-open，不輸出，權限確認交回平台與用戶，錯誤同時寫 stderr 與 hook-logs。
- `settings-local-template.json` 的 `_INSTRUCTIONS` 刪除要求替換 `{PROJECT_PATH}` 的指示（該佔位符不存在，hook 以 `$CLAUDE_PROJECT_DIR` 解析）。
- project-init onboard 對 `settings.local.json` 的待辦提示改指向 `.claude/templates/settings-local-template.json`，不再要求依 `settings.json` 建立。
- `ticket create` 在偵測不到版本時，提示改為偵測規則（`docs/todolist.yaml` 第一個 `status: active`，取不到改取 `docs/work-logs/` 最高版本）與兩種處置，不再要求設定 `current_version`。
- version-tracking-consistency-guard 的建議句補主工作日誌的完整路徑與格式出處。
- 文件與實跑不一致的修正：`create-command.md` 必填清單與範例補列 `--who`、`--why`、`--how-strategy`；multi-session-orchestration §6 自我接續的步驟與實際流程對齊；version-progression〈兩期〉的執行期建票描述與〈版本生命週期〉的凍結閘門不再衝突，〈收斂〉規則 2 補 patch 發版的來源與切換條件，「凍結兩步」補凍結時登記下一個 minor。

### Added
- `ticket track resolve <舊票號>`：依 `previous_ids` 解析回現行票號，涵蓋連續改號。
- `ticket migrate` 結束時列出票檔以外路徑的舊號殘留，每個舊號最多列 20 行。
- `ticket create` 建根票時的取號納入 `refs/remotes/*/main` 與 `master`，`.claude/README.md`〈Ticket 系統〉新增〈多個 clone 同時建票〉，說明撞號時的處置步驟（tarrragon/claude#110）。
- `sync-claude-push.py --ref REF`：推送指定 ref 的內容（預設 HEAD，行為不變）；指定非 HEAD 時略過未提交檢查，skill 殘留檢查、版本與 base SHA 仍取目前 checkout，須在對應的維護 worktree 執行。
- version-release 的 `check` 與 `finish` 在版本已凍結、卻沒有任何票帶 `scope_blocker` 時印警告，不改結束碼。
- `.claude/THIRD-PARTY-NOTICES.md`。

### Changed
- ANA 落地的版本維度：PC-091 落地路線、規劃票結案時點與 parent／source-ticket 的語意、ANA 落地一律 `--parent` 的副本，全部加上版本維度（本版範圍用 `--parent`，後續版本落地用 `--version <目標版本> --source-ticket`）。

### Known issues
- consumer 專案自有的 hook 目前沒有不觸發警告也不被 sync-pull 覆寫的註冊位置：`settings.json` 由上游提供，`settings.local.json` 有 hook 註冊就會被 `hook-registration-coverage-check.py` 示警。暫時的處置是回報 framework issue，歸屬設計排入 3.3.0。
- sync-pull 的備用解析器（沒有 PyYAML 時）只認字面的 `preserve: []`；`[ ]` 與帶行尾註解的空清單仍會以結束碼 1 中止，安裝 PyYAML 或改寫成字面 `preserve: []` 即可。
- 合併閘門不執行非 pytest 的測試。skill 自帶 TypeScript 測試（例如 line-board）時，改動不會被閘門跑到，tsc 型別檢查也不在閘門內；合併前請在 worktree 自行執行，或在 `.claude/project-integration/merge-gate.yaml` 宣告該套件。
- 全量 overlay 刪除自建 skill 目錄內唯一的未追蹤檔時，變空的目錄會被算進刪除清單，對帳訊息印「宣稱刪除 N 個，實際刪除 N+1 個，數量不符」。多出的一個是空目錄，不是超刪。
- sync-pull 結尾的 hook import 煙霧測試在 macOS 上依賴系統沒有的 `timeout` 命令，每個 hook 都以 command not found 結束，卻仍印「hook import 煙霧測試全數通過」；在 macOS 上這一行不代表 hook 已測過。
- `append-log --replace` 在人寫內容的 code fence 內出現 `### 查重紀錄` 這類 CLI 產生子節的標題時，會把該行起到章節尾的內容當成產生子節保留並搬到新內容之後，留下沒有開頭的 fence。
- 子票取號仍只看本地工作樹與本地 main；兩個 clone 對同一父票建子票時，fetch 後仍可能配到同號，撞號處置見 README〈多個 clone 同時建票〉。
- 部分 hook 訊息與 docstring 仍寫不存在的 `ticket track create` 命令（正確為頂層 `ticket create`）；SKILLS 範圍外仍有少數 `uv tool install` 的安裝指示（branch-worktree-guardian、ticket 的部分訊息、`uv-tool-staleness-check-hook.py`），照字面執行不會成功，shim 已取代。

---

## [3.1.0] - 2026-11-10

### Summary
open framework issue 分診後的第一批修正。tarrragon/claude 的 96 個 open issue 逐一實查，關閉 22 個已修或不再成立者；本版修掉 25 個 issue 中修法已定、規模小的項目，主題是靜默失效與阻擋，涵蓋合併閘門與 cleanup 誤判、sync-pull 權限與衝突殘留、關票值域、framework-issue 與 doc CLI 漏檢查，以及版本兩期相關條文。

### 對 consumer 的影響
- **settings.json**：新增兩個 hook 註冊（SessionStart 的 `session-start-sync-conflict-residue-hook.py`、PreToolUse Agent 的 `named-agent-delivery-channel-hint-hook.py`），移除已停用的 `ana-ticket-metadata-validation-hook.py` 註冊。有本地修改 settings.json 的 consumer，sync-pull 後請對照。
- **git pre-commit**：`git-ref-transaction-guard-install-hook.py` 會在 SessionStart 安裝 pre-commit shim，只在 `.claude/settings.json` 被 stage 時檢查 JSON 語法，錯誤即擋下 commit（tarrragon/claude#97）。既有的 pre-commit 改名為 `pre-commit.local` 並串接執行，不會被覆蓋；設定了 `core.hooksPath` 的 repo 會跳過安裝並警告。
- **關票**：`ticket track close` 新增 reason `transferred_to_issue`（問題已移交 framework issue，`--resolved-by` 收 `tarrragon/claude#<N>`）；`closed_by` 的值域改依 reason 限定，四個寫入與驗證端點共用 `lib/close_resolution.py`（tarrragon/claude#60、#106）。以舊寫法自由填 `closed_by` 的腳本可能被拒。已關閉的存量票若 `closed_by` 寫的是 issue 參照、reason 卻不是 `transferred_to_issue`，SessionStart 的 version-tracking-consistency-guard 會在〈closed 票延後承諾稽核〉列出；要消除時，先 `ticket track restore <id> --reason "<理由>"`，再以 `--reason transferred_to_issue --resolved-by tarrragon/claude#<N>` 重新 close。
- **framework-issue**：`add`、`observe` 拒絕空內容，`dedup` 有略過的查詢時回 exit 3；`close --reason "not planned"` 改為必填 `--comment`，不再要求修復版本表。
- **doc**：自動配號沿用目錄內既有編號的位數，不再一律三位數（UC 預設兩位）；`docs/traceability.yaml` 可用 `test_scan_dirs` 設定 test-map 的掃描目錄。
- **sync-pull**：衝突輪結束後以 `--resolve-done` 收斂 base；SessionStart 會列出未處理的 `.sync-conflicts/` 殘留與工作區的合併標記。
- **移除**：`.claude/agent-collaboration.md`、`.claude/tdd-collaboration-flow.md` 兩個根層遺留檔，已無引用（tarrragon/claude#48）。sync-pull 不再把它們列為 consumer 缺漏。
- **Bash 規則一**：uv 的推薦寫法依用途分兩條。skill CLI 與路徑相對呼叫者的命令用 `uv run --project <path>`；跑該目錄自己的測試套件用 `uv --directory <path> run pytest`（用 `--project` 會收集到 0 個）。

### Fixed
- 合併閘門與 worktree（tarrragon/claude#117、#118、#120、#121、#122；worktree 1.7.0）：
  - 宣告檔改動時，加選命令或範圍有變的套件。
  - `merge --branch` 成功後建議的 cleanup 命令改用 `--branch`。
  - 合併前的 completed 檢查改讀 frontmatter，讀不到就阻擋，原本恆為放行。
  - cleanup 的三項修正：Level 1 在 `git status` 失敗時阻擋；Level 2 認得已併入 base 的分支；遇到呼叫者自身 session 持有、且分支已交回的鎖時自動解鎖。
  - 快照移除逾時不再蓋掉閘門結果；cleanup 會刪除對應的 Xcode DerivedData。
  - 紅燈摘要以失敗項為準，不會是空的；`xfailed` 不判為失敗。
- 本機測試名額閘門：判不出 runner 的命令一律當 heavy，命令裡有 runner 字樣卻辨識不出測試呼叫時提醒；以 shell 函式包住的測試命令不再繞過名額。
- skill CLI 讀回 shim 傳入的呼叫者工作目錄（tarrragon/claude#24；ticket 2.49.5、doc 1.26.0、worktree 1.7.0），相對路徑不再以 skill 目錄解析。
- sync-pull（tarrragon/claude#21、#88）：執行權限還原改以 shebang 判定，涵蓋 hooks 以外的腳本，pull 與 push 共用同一判定；衝突標記殘留掃描只涵蓋同步範圍。
- 派發守衛的 handoff 恢復模式只算未過期、非孤兒的 handoff，殘留 handoff 不再讓兩支派發守衛整體放行（tarrragon/claude#45）。
- close 守衛只取位置參數，`--resolved-by` 的票號不再被當成要關閉的票。
- doc（tarrragon/claude#25、#31、#98；doc 1.26.0）：CLI 補 `__main__` 入口；test-map 掃描目錄含 `tests/`，零命中時警告；配號與驗證端改讀 `id_pattern`，`EVT-{DOMAIN}-NNN` 檔名不再被拒。
- framework-issue `todo` 改讀區段內全部待辦表（tarrragon/claude#77、#89）。
- project-init onboard 在 `settings.json` 缺席時判為不完整（tarrragon/claude#53；project-init 1.2.1）。
- 條文與實作不一致的修正（tarrragon/claude#53、#73、#104、#125）：
  - 派發骨架的紅燈條文，推論出口只限環境無法執行的情況。
  - 自檢範本與 complete 閘門對齊。
  - 代理人定義、方法論與 references 中不分時點的「測試 100% 通過」，改為 quality-baseline 規則 1 的兩個時點。
  - saffron、sumac 代理人定義補齊寫檔工具。
  - askuserquestion-rules 的觸發 hook 改為實際註冊的 hook。

### Added
- `named-agent-delivery-channel-hint-hook.py`：帶 name 的背景派發，prompt 裡缺交付通道句時提醒（tarrragon/claude#54）。
- `session-start-sync-conflict-residue-hook.py`、`lib/sync_conflict_residue.py`：sync-pull 衝突殘留提示（tarrragon/claude#54）。
- `settings-json-syntax-precommit.py`：commit 前的 settings.json 語法閘門（tarrragon/claude#97）。
- `lib/close_resolution.py`、`lib/executable_bits.py`：關票值域與執行權限判定的共用實作。
- error-pattern：ARCH-LLM-001、IMP-LLM-001、IMP-LLM-002、IMP-LLM-003、PC-LLM-002、PC-LLM-003、PC-LLM-004、PC-LLM-005、TEST-LLM-001、TEST-LLM-002。

### Changed
- 版本兩期相關條文（tarrragon/claude#114）：
  - version-progression〈收斂〉補兩條：規則 5 的拆票邊界與超過比例時的處置；准入規則不限制修法深度。
  - version-retrospective 的觸發時機對齊版本兩期。
- framework-issue 2.9.0：主控方的修復時點只用版本分診，清理線移除；multi-session-orchestration 1.23.0 同步。
- multi-session-orchestration：跨專案同名的主控改以 ref 定址，傳訊前先核對 cwd。
- cognitive-load-assessment：file-split-by-contention §3.3 補拆分收尾步驟（tarrragon/claude#116）。
- system-misjudgment：新增 worktree 鎖 pid 的誤判條目（tarrragon/claude#121）與 Flutter 測試 binding 參考（tarrragon/claude#126，對應 TEST-LLM-001）。
- 產生路徑盤點表提示的填寫時點與 ticket-body-schema 對齊。

### Known issues
- 合併閘門的 CAS 重試預算沿用毫秒級操作的參數。多個 session 頻繁提交時，數分鐘的套件跑完後寫入 ref 會落空，重試 4 次後中止。main 一段時間沒有前進時重送即可成功（IMP-LLM-001）。
- 閘門套件迴圈遇到第一個紅燈就停止，沒跑到的套件沒有標示。
- 閘門快照內的 flutter_tester 可能成為孤兒行程，命令列殘留已刪除的快照路徑（tarrragon/claude#115）。等待閘門時，不要以行程名稱比對來判斷是否有人佔用（PC-LLM-005）。
- error-pattern 改名（加 slug）的 Bash mv 會被 bash-write-boundary-guard 擋下，新 pattern 先保留不帶 slug 的檔名。

---

## [3.0.2] - 2026-11-09

### Summary
修補 3.0.1 承諾未達成的部分：`.skill-sync-base` 的 gitignore 判定原本在 gitignore-check 與 sync-exclusion-check 兩個 SessionStart hook 各寫一份，兩份各錯在不同寫法，一個誤報、一個漏認。本版把判定收到 `lib/sync_exclude_manifest.py` 一處，判定結果以 `git check-ignore` 實測為準。

### 對 consumer 的影響
- **照 3.0.1 補了 `.claude/**/.skill-sync-base` 的 consumer**：sync-exclusion-check 不再於每次啟動回報 gitignore-drift。3.0.1 的這則警告建議把該行換成 `.claude/.skill-sync-base`，不要照做。已經照做的，請改回 `.claude/**/.skill-sync-base`，否則 skill 目錄下的標記會回到 untracked，sync-push 的 clean-check 會中止。
- **`.gitignore` 寫不帶斜線的 `.skill-sync-base` 的 consumer**：gitignore-check 不再判為缺項。git 對不帶斜線的樣式比對任何深度，這個寫法本來就涵蓋。

### Fixed
- 巢狀名稱（目前只有 `.skill-sync-base`）的必要條目與涵蓋判定集中在 `lib/sync_exclude_manifest.py` 的 `required_gitignore_entry`、`is_nested_name_covered`，兩個 hook 都呼叫它，不再各寫一份。判定與 `git check-ignore` 一致：
  - 涵蓋：`.skill-sync-base`、`**/.skill-sync-base`、`/**/.skill-sync-base`、`.claude/**/.skill-sync-base`、`/.claude/**/.skill-sync-base`
  - 不涵蓋：`/.skill-sync-base`（只比對 repo 根層）、`.claude/.skill-sync-base`（只比對 `.claude/` 根層）、`.claude/skills/*/.skill-sync-base`（只比對固定一層）、結尾帶斜線的寫法（只比對目錄，標記是檔案）
- sync-exclusion-check 不再把 `.claude/**/.skill-sync-base` 判為 gitignore-drift。原本的正規化先剝 `**/` 再剝 `.claude/`，剩下的 `**/.skill-sync-base` 比對不到清單裡的名稱。缺項時的建議文字改為 `.claude/**/.skill-sync-base`。
- gitignore-check 不再把不帶斜線的 `.skill-sync-base` 判為缺項。

### Added
- PC-LLM-001（process-compliance）：以版本准入規則壓低修法深度。准入規則決定哪些問題進這一版，不決定進來的問題修多深；修法深度由兩個問題決定：這個修法會不會重現缺陷的成因，消除根因需不需要一個還沒做的設計決策。
- error-pattern 專案代號登記 `LLM`（框架上游）。

### Changed
- component-contract-design 3.14.0：元件契約欄位表在回饋契約之前新增「套用時點」欄，只適用選擇類元件，判準在 `step-3-fill-contract.md`〈套用時點的四問〉。
- ticket 2.48.1、doc 1.25.1：版號補升。對應的測試變更已隨 3.0.1 發佈，版號在 3.0.1 發版後才升，本版起 tarrragon/claude 與發佈庫一致。

### Known issues
- 方法論〈元件契約判準〉（`methodologies/component-library-bidirectional-constraint-methodology.md`）與 doc 的元件庫規格範本（`skills/doc/templates/component-library-spec-template.md`）的欄位表還沒有套用時點欄，與 component-contract-design 3.14.0 不一致。填欄位表時以 skill 為準；補齊已列入 3.1.0 的候選範圍。
- 巢狀名稱的涵蓋判定不處理否定行：`.gitignore` 先以涵蓋的寫法忽略、再以 `!` 取消時，hook 仍判為涵蓋。
- 3.0.1 列出的 hook-logs 等其他巢狀名稱問題仍在，處置同 3.0.1。

---

## [3.0.1] - 2026-11-09

### Summary
修補 3.0.0 承諾未達成的部分：tarrragon/claude 上已追蹤的 local-only 檔案由本版推送清除，`.skill-sync-base` 列為 local-only，主線程可寫入流程指定的紀錄檔，從 2.x 升級的 consumer 會清掉舊版帶入的 `.claude/.github/`。

### 對 consumer 的影響
- **tarrragon/claude 不再含 local-only 檔案**：`analyses/`、`migration-backups/`、`plans/`、`.version-release.yaml`、`settings.local.json` 已從發佈通道移除。以 git clone 安裝時，因 `settings.local.json` 的舊路徑 hooks 鍵造成的派發失敗（#11）不再發生；初次安裝不再帶入其他專案的分析產出（#49）。用 sync-pull 更新的 consumer 本地不受影響。
- **已從 2.x 升級、`.claude/.github/` 仍在的 consumer**：第一次 pull 由本地 2.x 腳本執行，會把 `.claude/.github/` 帶入。升級到 3.0.1 後再執行一次 sync-pull，內容與 canonical 範本相同的 `.claude/.github/` 檔案會自動清除；內容被自己改過的檔案保留並提示，請自行決定去留。
- **`.gitignore` 要補一條**：SessionStart 的 gitignore-check 會要求 `.claude/**/.skill-sync-base`。`.claude/.skill-sync-base` 只比對 `.claude/` 根層，忽略不了 `skills/<name>/` 底下的標記，不算涵蓋。

### Fixed
- `sync-push --clean`：遠端已追蹤、推送方不追蹤的 local-only 名稱會被刪除。preserve 清單、lineage、skill 排除的保護不變；copy 階段不變，推送方本地的 local-only 檔不會被複製到遠端。
- `.skill-sync-base` 列入 local-only 清單（`lib/sync_exclude_manifest.py`），gitignore-check 對它要求 `.claude/**/.skill-sync-base` 形式的條目。
- 主線程寫入守衛放行 `.claude/VERSION`（主控方發版時更新版號）與 `.claude/project-integration/`（framework-update-adaptation 的狀態檔）。
- sync-pull 清除舊版帶入、與 canonical 範本相同的 `.claude/.github/`。
- 以宿主專案檔案為輸入的框架測試，在沒有這些檔案的 consumer 上不再紅燈：ticket 的 `TestWhereFilesRealTicketSample` 改用自帶 fixture，不再讀宿主專案的真實票；doc 測試讀 `docs/app-use-cases.md`、`docs/proposals-tracking.yaml`、`docs/usecases/` 的 10 項，宿主缺檔時 skip 並寫明缺哪個檔，檔案存在時照常執行。

### Known issues
- gitignore-check 對其他可能出現在巢狀位置的名稱（如 `hook-logs`），仍把 `.claude/<名稱>` 判為涵蓋，巢狀的 hook-logs 目錄可能仍顯示為 untracked。可在專案 `.gitignore` 加一條不帶前導斜線的 `hook-logs/`。

---

## [3.0.0] - 2026-11-09

### Summary
框架改由上游 repo（主控方）規劃與發版。從本版起，tarrragon/claude 的每次推送都對應一個 `v<版號>` tag，版號依 SemVer 由主控方決定，不再每推一次就自動 +0.1。

### 對 consumer 的影響（major）
- **不再從 consumer 推送框架**：consumer 只開 framework issue，修改與發版只在主控方（`skills/framework-issue/references/escalation-flow.md`〈角色：主控方與 consumer〉）。宣告為某個 skill 開發上游的 consumer，以 `skill-sync push` 把該 skill 送到 tarrragon/claude-skills。
- **回報要附版本**：`framework-issue create` 的環境資訊與 `observe` 的觀測 comment 會自動附上 `.claude/VERSION`；新的 issue 範本把框架版本設為必填。
- **sync-pull 不帶入 `.github/`**：issue 範本只放在發佈通道，不會進到 consumer 的 `.claude/`。

### Changed
- sync-push 改為發版推送：版號取自本地 `.claude/VERSION`，本地版號不高於遠端或 tag 已存在時拒絕推送；推送後打 annotated tag，tag 失敗時 exit 非 0；CHANGELOG 由人撰寫，腳本不再自動產生條目，也不再回寫本地 VERSION。
- 每個版本分規劃期與執行期，規劃結束即凍結，執行期的發現排進後續版本（`pm-rules/version-progression.md`〈兩期〉、〈收斂：patch 線與 minor 推進〉）。
- 驗收只審三項：能跑、範圍內、格式對；where 以外的同概念命中由 PM 擴充 where 並記理由（`pm-rules/verification-framework.md`〈驗收三項固定檢查〉〈檢查 2 的 where 擴充程序〉）。
- 品質基線規則 2、3、5 對齊兩期（`rules/core/quality-baseline.md` 4.0.0）。
- 可攜問題分流閘門的提示區分主控方與 consumer。

### Added
- `.github/ISSUE_TEMPLATE/framework-issue.yml`（框架版本必填）。
- DOC-008 變體「驗收條件以位置界定範圍」。
- PC-GPD-081、PC-SCLK-008 的 error-pattern 更新。

### Removed
- llm-dev 停止追蹤 `analyses/`、`migration-backups/`、`plans/`、`.version-release.yaml`、`settings.local.json`。

### Known issues
- tarrragon/claude 上仍留有上述 local-only 檔案：`sync-push --clean` 以 should_exclude 過濾刪除傳播，清不掉這些名稱，3.0.1 修正。其中 `settings.local.json` 含舊路徑的 hooks 鍵，以 git clone 安裝時所有 Agent 派發都會失敗（#11）；用 sync-pull 更新的 consumer 不受影響。
- `skill-sync pull`（不帶名稱）產生的 `.skill-sync-base` 尚未列入 local-only 清單，consumer 會看到 untracked 標記檔，3.0.1 修正。

---

## [2.90.0] - 2026-11-06

### Summary
feat: 合併閘門宣告 tool/ 參照實作的 selftest 與 compute 套件; docs: PC-GPD-003 觸發判準改為多行內容加串接的組合; docs: 新增 IMP-GPD-027 衍生欄位解析規則比產生端窄致聚合失真 (+1 more)

Changes: 1 feat, 2 docs, 1 chore

- feat: 合併閘門宣告 tool/ 參照實作的 selftest 與 compute 套件
- docs: PC-GPD-003 觸發判準改為多行內容加串接的組合
- docs: 新增 IMP-GPD-027 衍生欄位解析規則比產生端窄致聚合失真
- chore: .claude/VERSION 回寫 2.89.0（sync-push 後）

---

## [2.89.0] - 2026-11-05

### Summary
feat: doc validate 比對 domain-map §7 子標題集合與 source_specs; docs: domain-map 範本 §7 註解依三種列型分流並補範例; docs: 新增 IMP-GPD-026 寫入端正規化補償讀取端缺陷 (+2 more)

Changes: 1 feat, 3 docs, 1 chore

### 對 consumer 的影響（事後補記，tarrragon/claude#130）

#### 預設改變
- `doc validate DOMAIN-MAP-*` 新增 §7 子標題集合與 frontmatter `source_specs` 的比對；範本 2.4.0 以前的舊單表結構（§7 沒有任何 `### SPEC-xxx` 子標題）原本會因此報錯，後續版本改為只印提示、exit 0。
- 新結構（§7 至少有一個 SPEC 子標題）漏列 spec、或多列 spec，仍報錯；判定本身失敗（讀檔、解析例外）也報錯。

#### 遷移步驟
1. 把 §7 單表拆成每個 spec 一組 `### SPEC-xxx（標題）` 子標題加表格。
2. FR 列依各 spec 原文歸屬到對應子標題，不憑編號猜測。
3. `source_specs` 與子標題的 spec 集合必須相等，之後 `doc validate` 才不再印舊結構提示。

- feat: doc validate 比對 domain-map §7 子標題集合與 source_specs
- docs: domain-map 範本 §7 註解依三種列型分流並補範例
- docs: 新增 IMP-GPD-026 寫入端正規化補償讀取端缺陷
- docs: domain-map §7 擴充為驗收條文對照，layout 補 SPEC-001、workspace 補 SPEC-005，同步範本
- chore: .claude/VERSION 回寫 2.88.0（sync-push 後）

---

## [2.88.0] - 2026-11-05

### Summary
feat: 新增 framework-update-adaptation skill; docs: PC-SCLK-008 補實例（裁定選項文字被逐字寫進規格）; docs: PC-GPD-086 線回報的預告句被當成已派發，線停滯無人察覺 (+1 more)

Changes: 1 feat, 2 docs, 1 chore

- feat: 新增 framework-update-adaptation skill
- docs: PC-SCLK-008 補實例（裁定選項文字被逐字寫進規格）
- docs: PC-GPD-086 線回報的預告句被當成已派發，線停滯無人察覺
- chore: .claude/VERSION 回寫 2.87.0（sync-push 後）

---

## [2.87.0] - 2026-11-05

### Summary
feat: 狀態列 statusline_lane 改為框架預設啟用; feat: GRAPH_EDGE_TYPES 新增 proposed 層 closed_by 邊; docs: PC-GPD-085 功能隨 sync 擴散但啟用設定在 sync 排除檔 (+6 more)

Changes: 2 feat, 6 docs, 1 chore

- feat: 狀態列 statusline_lane 改為框架預設啟用
- feat: GRAPH_EDGE_TYPES 新增 proposed 層 closed_by 邊
- docs: PC-GPD-085 功能隨 sync 擴散但啟用設定在 sync 排除檔
- docs: IMP-GPD-025 zsh 未加大括號變數後接冒號被當修飾詞
- docs: PC-GPD-083 補第四例（方案代價依據的權限未查證而被高估）
- docs: PC-GPD-083 補第三例（維持現狀方案未查現況輸出）
- docs: README 索引補 PC-GPD-084
- docs: ticket skill 升 2.48.0 並補 CHANGELOG
- chore: sync-push 回寫框架版本 2.86.0

---

## [2.86.0] - 2026-11-04

### Summary
feat: 新增 system-misjudgment skill（依系統查 AI 誤判與檢查方法）; feat: 檔案監看實機驗證配方（fseventsd 閘門、金絲雀、seq 連續判讀、trap 收尾); feat: 看板標示佇列行只含非票號文字的線 (+28 more)

Changes: 5 feat, 2 refactor, 4 fix, 17 docs, 2 chore, 1 test

- feat: 新增 system-misjudgment skill（依系統查 AI 誤判與檢查方法）
- feat: 檔案監看實機驗證配方（fseventsd 閘門、金絲雀、seq 連續判讀、trap 收尾)
- feat: 看板標示佇列行只含非票號文字的線
- feat: line_status 將無票號且非收線記號的佇列行列為過期項
- feat: acceptance-gate 補 batch-complete --parent 子票協調票待辦檢查
- refactor: 拆分 line-board 佇列列與細節的 view 模組及測試檔
- refactor: line-board formatGroupToggle 收斂單一標題並合併測試輔助函式
- fix: vm_log 截斷字串以 getObject 取全文
- fix: system-misjudgment 讀者探針修正 (1.0.1)
- fix: 監看目錄取 App workspace.path；PASS 須有 experiment 檔 add/remove 事件
- fix: line-board 佇列票上色與閘門票去重改以完整票號比對
- docs: PC-GPD-083 補實例：選項假設了不存在的執行工具
- docs: system-misjudgment 1.0.3 移除對專案層 verify skill 的引用
- docs: system-misjudgment 可攜性修正與 MG-3/WV_CPU_LIMIT/FS-3 三項
- docs: PC-GPD-084 where.files 盤點漏列窮舉 switch 消費端
- docs: sync-exclusion-guide 補專案專用 skill 以 private 排除的用法與限制
- docs: 新增 PC-GPD-083 方案比較假設了不存在的承載處
- docs: 新增 PC-GPD-082 專案專用 skill 未排除推送
- docs: PANE_TEST_TIMEOUT_MS 註解補冷啟動占比與重新量測條件
- docs: 新增 PC-GPD-081 裁定只落規格未建實作票
- docs: IMP-016 變體補 analyze 綠而 test 編譯失敗的實例
- docs: 新增 TEST-GPD-1010 語法層守衛以字面子字串偵測語法構造
- docs: PC-GPD-080 實例補重啟 fseventsd 後恢復的因果確認
- docs: PC-GPD-075 補預防：被測試讀取的文件票不跳過合併閘門
- docs: 新增 PC-GPD-080 實機否定觀測需環境與觀測工具正向對照
- docs: TEST-GPD-1000 新增變體——預設值改成另一靜態狀態，依賴預設的測試綠燈但檢查對象已換
- docs: IMP-016 變體補新建 worktree 未先 pub get 的實例
- docs: IMP-016 補變體：依賴變更合併進共用 checkout 後本機解析結果未更新
- chore: line-board 版號升 某版本（依每條 CHANGELOG 升版慣例）
- chore: sync-push 回寫框架版本 2.85.0
- test: Pane 測試設明確逾時 PANE_TEST_TIMEOUT_MS=15000

---

## [2.85.0] - 2026-11-03

### Summary
feat: acceptance-gate 補 batch-complete --wave 協調票待辦檢查; feat: acceptance-gate 對 ticket track close 檢查協調票未配對用戶待辦; feat: acceptance-gate 擋下帶未配對用戶待辦的協調票 complete (+43 more)

Changes: 11 feat, 4 refactor, 5 fix, 22 docs, 1 chore, 1 style, 2 test

- feat: acceptance-gate 補 batch-complete --wave 協調票待辦檢查
- feat: acceptance-gate 對 ticket track close 檢查協調票未配對用戶待辦
- feat: acceptance-gate 擋下帶未配對用戶待辦的協調票 complete
- feat: Python U1 配對函式、契約 fixture 與佇列行 hook 未配對提示
- feat: line_status 新增用戶待辦（U1）段
- feat: line-board 協調票來源改接解析 CLI，刪除 multi-session.json
- feat: 三個協調票消費者改用自動解析
- feat: ticket create --coordination 與 track set-coordination
- feat: 協調票解析模組 coordination_ticket.py 與測試
- feat: merge-gate add dart-analyze suite
- feat: add UC to Ticket edge uc_ticket_refs
- refactor: 移除 readers.ts 無呼叫方的 readLaneLines
- refactor: continuity.ts 拆出等用戶偵測至 waiting.ts
- refactor: readers.ts 拆出用量檔讀取與清理至 usageReaders.ts
- refactor: register.tsx 拆出用量檔寫入、恢復開工流程與 Pane 組裝
- fix: 測試替身改用 AcceptanceCheckResult 建構
- fix: acceptance-gate 阻擋 WARNING 行依來源寫原因
- fix: context-depth-warning 換 session 提示依主軸分流
- fix: todolist 解析出 0 版本時回 error 並補測試
- fix: completeness_semantics EVT example split by category, sync embedded copy
- docs: import 守衛變體補兩句（某票 第二次閘門紅燈）
- docs: PC-GPD-079 推論出口讓跳過紅燈成為合規路徑
- docs: 四個 skill 補升版號與 CHANGELOG
- docs: PC-BAL-061 補變體：改動 import 時架構守衛測試不在相關測試內
- docs: 新增 PC-GPD-078 「沒有指示就照做」後結束回合致線閒置
- docs: 新增 PC-GPD-077 改 skill 內容未同步升版號（某票）
- docs: 新增 error-pattern PC-GPD-076 分類判準派發前要先用已知正例試跑
- docs: 新增 error-pattern PC-GPD-075 被契約測試綁住的規格與實作要同批進 main
- docs: 換 session 依主軸分流，主軸不變時原 session /clear 後重新派發
- docs: 依 Layer 2 審查修正（某票 同線待辦）
- docs: 新增 TEST-GPD-1009 依行為名稱判定自動化測不到（某票）
- docs: 新增 PC-GPD-074 授權須在執行動作的 session 取得
- docs: PC-GPD-072 補首例實際成因（對方工具輸出失效）
- docs: 新增 PC-GPD-073 派發 prompt 範圍限制與驗收衝突
- docs: 新增 PC-GPD-072 指派訊息送出成功未確認對方開工
- docs: 新增 PC-GPD-071 了結寫成敘事未寫配對行（某票）
- docs: README 補登 PC-GPD-070
- docs: 新增 PC-GPD-070 同回合並行發出動作與已成功紀錄
- docs: 新增 error-pattern PC-GPD-069 腳本與 harness 共用 API key 變數名
- docs: 三種記錄錯誤形態入 error-pattern（ARCH-BAL-005 補案例、新增 PC-GPD-067／068）
- docs: 新增 error-pattern PC-GPD-066 沿用隔離樹測試結果的論證缺項
- docs: 用戶待辦補列入時機：只列現在就能做的事項
- chore: sync-push 回寫框架版本 2.84.0
- style: 佇列行 hook 常數歸位並補空格
- test: 值域測試改為注入新值驗證跟隨 tracking_schema
- test: 補 EVT consumers 分流與 category 值域兩個回歸測試

---

## [2.84.0] - 2026-11-01

### Summary
feat: line_status 各線補 context 用量、標記、徽章與 phase; feat: 恢復開工通知主管道預設關閉; feat: line-board 恢復開工通知新增送出紀錄檔 resume-notice.log (+150 more)

Changes: 23 feat, 3 refactor, 17 fix, 100 docs, 4 chore, 1 style, 2 test, 3 other

- feat: line_status 各線補 context 用量、標記、徽章與 phase
- feat: 恢復開工通知主管道預設關閉
- feat: line-board 恢復開工通知新增送出紀錄檔 resume-notice.log
- feat: 線標題加待 compact／待 clear 標記與恢復開工徽章
- feat: line-board 讀 context 用量檔、判定函式與各 session 列用量
- feat: line-board 線 session 在 compact／clear 後恢復開工時通知主控
- feat: line-board 各 session 以 session.measure 寫 context 用量檔
- feat: line-board 新增「用戶待辦」群組
- feat: 派發骨架依閘門宣告併入逐檔檢查命令
- feat: line_status 偵測線停在等用戶
- feat: 主控 clear／compact 後的 SessionStart 接續提示 hook
- feat: line_status 實作各線接續狀態判讀與過期偵測
- feat: line-board 註冊 line_status 試水溫工具（回傳固定字串）
- feat: 協調票佇列行 PostToolUse 檢查 hook 與註冊
- feat: merge gate changed_files for dart-format
- feat: statusline 未給 --coord-ticket 時讀 multi-session.json
- feat: integration 包裝腳本 900 秒總逾時並同步 failure 正規式
- feat: guard exempts sync PER_PROJECT_PATTERNS path segments with E2 control
- feat: 合併閘門新增 research-python 套件
- feat: flutter-integration 閘門改逐檔啟動並宣告 failure 正規式
- feat: 合併閘門新增 flutter-integration 套件
- feat: line-board summary/failure regex in merge-gate.yaml
- feat: 移除 parallel-suggestion-hook 步驟 6.5 Wave 收尾提醒並同步 askuserquestion-rules
- refactor: cleanup 子命令自 worktree_manager.py 純搬移到 scripts/cleanup_command.py
- refactor: 搬移看板到 .claude/skills/line-board 並改指閘門套件
- refactor: 移除 python profile 已失效的 ^ 錨定 skip 樣式
- fix: 依 linux 審查修正用戶待辦
- fix: 依 linux 審查修正等用戶偵測的邊界
- fix: master_resume_hint 的 SessionStart timeout 改為 30
- fix: research-python 閘門納入 weak-observer-ux 測試
- fix: 佇列行 hook 報出格式不符的行並附正確格式
- fix: 收尾同步把己方提交前暫存的中途版本視為己方
- fix: presence 比對鍵改為命中字面，處理多行合併
- fix: commit 階段 presence-detection 只回報 pre->post 淨增量
- fix: Level 1 放行可收尾的半刪 worktree，SKILL.md 標明 branch -d rc 語意變更
- fix: worktree cleanup 移除逾時 300 秒、半刪條件式收尾、遇鎖停手
- fix: 看板啟動先讀 session root 設定即開 Pane，啟動檢查失敗送 transcript
- fix: 看板 plugin.json version 同步為 某版本
- fix: 防護類 hook 範圍判定改以 skill hooks/ 內容為準
- fix: 僅含 pytest 測試檔的 skill 才產生合併閘門套件
- fix: line-board SKILL.md 補 metadata.version
- fix: commit 層 rule8 補 per-project 區段豁免
- fix: should_skip_file 對 repo 相對路徑補前導斜線
- docs: 新增 IMP-GPD-024 plugin 事件中主動跨 session 傳訊於 auto mode 被拒
- docs: 新增 PC-GPD-065 /clear 後以 repo 最近活動推定自身身份
- docs: TEST-GPD-1008 補消除根源的實測做法與不可行方案
- docs: 測試晚於實作時以突變確認補鑑別力的證據
- docs: 新增 error-pattern TEST-GPD-1008（hidden lifecycle 使 pumpAndSettle 假綠與等幀卡住）
- docs: IMP-GPD-023 zsh 不拆分變數中的檔案清單，掃描零命中與沒掃到同形
- docs: 規則 7 補出處型票號例外與拿掉括號的判準
- docs: parsley 提交前必跑格式化，testing reference 補閘門逐檔檢查分工
- docs: 派發範本同步閘門逐檔檢查的骨架行為
- docs: board-screens 記錄測試端 $ 與 plugin $ 的差異
- docs: multi-session-orchestration 補主控 session 長駐定位與 Stop hook 提醒判讀
- docs: line-board 補實機驗證時的 plugin 載入時機
- docs: 新增 IMP-GPD-022 父容器縮放高度壓扁固定高子件
- docs: worktree 1.6.7 文件同步 cleanup_command 模組位置
- docs: 同檔競爭計數前先依 commit 主旨合併同一功能的票樹
- docs: 新增 PC-GPD-063／064 兩條錯誤模式
- docs: 「繼續工作」先列開線計畫表，表格欄位標準化
- docs: multi-session-orchestration 補各線接續狀態判讀與主控自我接續
- docs: 新增 PC-GPD-062 字面 grep 驗收機密會命中檢查描述本身
- docs: PC-GPD-061 補反方向誤報變體
- docs: PC-GPD-061 修改閘門套件命令的那次合併不執行該套件
- docs: PC-GPD-060 凍結閘門的查核輸入來自被閘門擋住的票
- docs: PC-GPD-059 搬檔重構未更正未結案票面的舊路徑
- docs: wrap-decision 2.17.0 外移兩節情境性內容，主文 4,825 tokens
- docs: 要件 B 補記隔離提交的第四平面（提交前快照）
- docs: IMP-GPD-021 完整路徑搜尋漏列同目錄相對 import
- docs: 新增 TEST-GPD-1007 以固定行號抽取實驗素材漏掉段落邊界
- docs: CW 1.51.1 路由列改用 skill 名稱以通過可攜性閘門
- docs: asd-ste100 1.1.0 語言邊界寫入實測結論，不採英文中轉
- docs: CW 1.51.0 路由句子與用詞層受控寫作到 asd-ste100
- docs: 依入口檔讀者探針第五輪修正粒度用詞
- docs: 依入口檔讀者探針第四輪修正
- docs: 依入口檔讀者探針第三輪修正 SKILL.md
- docs: 依入口檔讀者探針第二輪修正 SKILL.md
- docs: 依入口檔讀者探針第一輪修正 SKILL.md
- docs: 修正推測改寫成事實的範例、補句長門檻、詞庫分立主控 PM
- docs: 建立 asd-ste100 skill（語言無關核心＋en/zh-TW pack）
- docs: compositional-writing 1.50.1 入口檔補審查首步與三個詞的就地定義
- docs: 新增 PC-GPD-058 閘門範圍只讀專案宣告檔
- docs: compositional-writing 主文分拆至 5k tokens 以內 1.50.0
- docs: 新增 TEST-GPD-1006 補測對照測試把缺陷釘成預期值
- docs: 新增 PC-GPD-057 隔離派發代理人無變更停手後 worktree 被自動移除，續用失效
- docs: 新增 IMP-GPD-020 假資料期延後註解未綁票，接真資料後路徑慣例靜默失效
- docs: PC-GPD-056 關聯 PC-GPD-031（平台指令與框架規則衝突的同一類）
- docs: 新增 PC-GPD-056 平台指令與框架禁令衝突使主線程寫入 scratchpad
- docs: session-naming 補上名稱被截斷的成因
- docs: session-naming 補實測：口述名稱與實際記錄不符
- docs: 新增 TEST-GPD-1005 async override 首幀仍為 loading
- docs: read_ticket_status 靜默略過補註解
- docs: TEST-GPD-1003 補截斷證據的可採用例外
- docs: TEST-GPD-1003 補紅燈原文截斷不可採用的預防
- docs: 新增 error-pattern TEST-GPD-1004、PC-GPD-055
- docs: 新增 PC-GPD-054 口頭時段與機械名額脫節使負載實驗與閘門重疊
- docs: 新增 TEST-GPD-1003 對照測試多斷言同案例使紅燈被誤讀為逐條鑑別力
- docs: 新增 PC-GPD-053 使用處盤點只搜畫面目錄漏掉入口使用處
- docs: IMP-GPD-019 補 scopesRoute 強制 explicitChildNodes 使 E2 無法隔離
- docs: 更正 IMP-GPD-019 的偶然符合判讀（實為 explicitChildNodes 保證）
- docs: IMP-GPD-019 補 531 盤點結果與偶然符合的預防
- docs: 新增 PC-GPD-052 跨 session 預告申請被雙方各自解讀而互等
- docs: 530.1 放行送閘門；TEST-GPD-1002 補反方向與對照輸入案例
- docs: 新增 IMP-GPD-019 liveRegion 未設 container 併入外層；TEST-GPD-1002 補後續查證
- docs: 新增 TEST-GPD-1002 依實測形狀斷言比規格嚴且鎖住疑似缺陷
- docs: 新增 PC-GPD-051 字面計數驗收被說明文件自我污染
- docs: 新增 IMP-GPD-018 抽共用 helper 時抹掉呼叫點識別
- docs: PC-GPD-043、PC-GPD-050 的 severity 改為英文值 medium
- docs: 新增 PC-GPD-050 連續 seed 打亂選項順序使位置偏差同方向累積
- docs: 新增 IMP-GPD-017 世代守衛誤丟推進世代操作自帶的結果
- docs: 新增 PC-GPD-049 票面約束以 session 代號指名對口
- docs: IMP-GPD-016 提交階段守衛只掃新增行，純排版改動被判新違規
- docs: PC-GPD-048 以識別符 grep 判零覆蓋漏掉斷言渲染字面的測試
- docs: PC-GPD-047 收尾票 blockedBy 未隨追加兄弟票同步
- docs: IMP-GPD-015 自動收尾只接在失敗當下、入口閘門擋下既有殘留
- docs: IMP-GPD-014 重量級操作繼承包裝函式短預設逾時
- docs: PC-GPD-046 閘門與 CI 環境差異致 CI 恆紅且無接收方
- docs: 看板合併前型別檢查手動配方入 SKILL，worktree 合併收尾加一列
- docs: 新增 PC-GPD-045 修法成本以缺陷盤點數呈現而非影響面
- docs: 新增 PC-GPD-044 子票改寫 acceptance 無聲收窄父票覆蓋
- docs: 新增 PC-GPD-043 不變性驗收條件派進 worktree 未備妥基準
- docs: 新增 IMP-GPD-013 過渡路徑執行期行為未凍結
- docs: PC-GPD-042 補搬移時生成物與 ignore 規則的處置
- docs: line-board 使用說明、畫面規格與 CHANGELOG，multi-session 路由
- docs: lanes.ts 註解以描述性標籤取代 337 短號
- docs: 看板非測試檔註解的 349 改為協調票
- docs: PC-GPD-042 預防措施改以目錄內容判定，移除過寬的 plugin.json 旁證範例
- docs: PC-GPD-041 補變體：各 worktree 的守衛副本版本不同
- docs: PC-GPD-042 補第四種目錄慣例（閘門依 tests/ 產生 pytest 套件）
- docs: 新增 PC-GPD-042 元件搬入慣例目錄後慣例檢查到閘門才暴露
- docs: 新增 PC-GPD-041 同一守衛多執行點判定漂移
- docs: rule8 per-project 豁免註明隨 PER_PROJECT_PATTERNS 擴張
- docs: multi-session-orchestration 工作流補佇列變動時寫現行佇列行
- docs: 新增 TEST-GPD-1001 以累計計數器位置推定單一測試結果會歸錯
- docs: PC-GPD-040 原則型裁定落為票面時以兄弟項結果類推寫死具體值
- docs: 新增 TEST-GPD-1000 預設值改為動畫狀態使全 App 測試 pumpAndSettle 逾時
- docs: 新增 IMP-GPD-012 函式型別加選填參數對實作端不相容
- docs: IMP-GPD-011 補 WidgetRef 於 await 後使用的變體
- docs: 新增 IMP-GPD-011 回饋排在會讓觸發者卸載的 await 之後被 mounted 守衛吞掉
- docs: 框架注意事項：工具鏈釘選專案事先確認執行方式並寫入 CLAUDE.md
- docs: IMP-GPD-009 zsh 變數冒號修飾符吃掉路徑首字母
- docs: 新增 PC-GPD-039 臨時解析票面欄位的空值與真空同形
- docs: 框架修補節奏：非 P0/P1 不派修、清理線觸發條件與護欄
- chore: skill-sync pull 發佈庫較新的 8 個 skill
- chore: 移除 dart-format 套件宣告，待一次性格式化同 commit 加入
- chore: 修正 flutter-integration 註解措辭
- chore: sync-push --clean 回寫框架版本 某版本
- style: fvm dart format 一次性格式化並啟用閘門 dart-format 套件
- test: 佇列行共用案例 JSON 與 lanes.test.ts 逐筆斷言
- test: _suite_of 只依 -- 後的套件命令判套件
- other: merge-gate 宣告檔本身加入 flutter 套件 files 補守衛觸發缺口
- other: 縮窄 flutter 套件前綴為 docs-spec 並加漂移守衛測試
- other: run_integration_tests 加參數解析 help 與未知參數不啟動測試 結束碼 64

---

## [2.83.0] - 2026-10-20

### Summary
feat: dart-style-guardian 校準檔遷至 project-integration 並加舊位置 fallback; feat: 以專案宣告接上 line-board 測試套件於合併閘門; feat: 合併閘門讀取專案宣告的套件對應 (某票.3.1) (+196 more)

Changes: 29 feat, 12 refactor, 69 fix, 67 docs, 6 chore, 1 style, 15 test

- feat: dart-style-guardian 校準檔遷至 project-integration 並加舊位置 fallback
- feat: 以專案宣告接上 line-board 測試套件於合併閘門
- feat: 合併閘門讀取專案宣告的套件對應 (某票.3.1)
- feat: 合併閘門免跑時列出未對應路徑並警告
- feat: context-depth hook 改合計口徑 400K additionalContext
- feat: 多線協調狀態列 wrapper
- feat: worktree 骨架多行內容句改 --content-file 並同步三份文件
- feat: create dedup execution
- feat: 壓縮 dispatch 骨架並以參數化守衛涵蓋全部變體
- feat: hook 證據模板佔位符指引 set-acceptance --edit
- feat: dispatch 骨架依 where.files 附測試入口命令
- feat: --dedup-checked 值限定 none 或 issue 參照
- feat: bash-write-boundary-guard 補 python argv 三種慣用形態
- feat: set- 範圍欄位變更後提示同步其餘範圍欄位
- feat: bash-write-boundary-guard deny 訊息補禁止換 Bash 寫法重試與 move-lines 通道
- feat: append-log 新增 --content-file
- feat: bash-write-boundary-guard 偵測 python sys.argv[n] 寫入目標
- feat: --dedup-checked none 須附 --dedup-keywords 並寫入查重紀錄
- feat: bash-write-boundary-guard 補十種命令的寫入目標抽取
- feat: ticket track move-lines 依行範圍搬移並驗證行數守恆
- feat: bash-write-boundary-guard 補 shell 層解析與逐候選跳過日誌
- feat: bash-write-boundary-guard 以 ast 追蹤 python 內嵌腳本的變數路徑寫入
- feat: bash-write-boundary-guard 放行與阻擋分支記判定日誌，修正 deny 訊息 ! 句
- feat: worktree cleanup 新增 --branch，掃描報告對非 ticket 分支印可執行指令
- feat: 合併閘門預檢無衝突時記一行 gate 日誌
- feat: bash-write-boundary-guard 對主線程與代理人改為路徑範圍阻擋
- feat: 合併閘門排隊前以 merge-tree 預檢文字衝突
- feat: track conflicts table 只列票樹數 >= 2 的檔
- feat: conflicts 輸出同檔票樹競爭數與拆分建議
- refactor: needs_gate 與未對應警告共用範圍判準
- refactor: tier_of/should_warn/_warning_text 形參改名 total_context
- refactor: rename 7 ticket_system tests to facet-based names
- refactor: 模板與條目共用同一去框函式
- refactor: merge_gate 改用 merge_cas.CheckResult，刪除 GateVerdict
- refactor: 隔離索引 CAS 引擎自 worktree_manager.py 純搬移到 scripts/merge_cas.py
- refactor: 依職責拆分 bare-commit-guard（純搬移，行為不變）
- refactor: wrap-decision-tripwire-hook 依職責拆為 tripwire/ 套件（config/state/signals/render），hook 保留 main 並 re-export
- refactor: 拆分 check_domain_coverage 為 domain_coverage 套件四模組（純搬移）
- refactor: parallel-dispatch-verification 改呼叫 extract_where_files(intent=write)
- refactor: bare-commit-guard 與 ticket_parser 改呼叫 hook_ticket 單一實作
- refactor: hook_ticket 增設 where.files 單一實作（intent/canonical/raise_on_missing）與行為測試
- fix: yaml 延遲匯入並補無 yaml 測試 (某票.3.1)
- fix: context-depth-warning 日誌欄位 cache_read 改 total
- fix: rule8 守衛不掃描 gitignore 命中且未受版控的本機檔
- fix: 合併閘門 flutter 範圍納入 assets/
- fix: append-log content-file 空內容拒收
- fix: 多行內容句補檔名含票號並加字面斷言
- fix: dedup 失敗寫日誌並區分部分未完成
- fix: 守衛測試在無 tomllib 的 3.10 改用最小解析
- fix: 審查修正 搜尋句不列目錄、守衛涵蓋 commit_policy 與 review、hook 提醒補 liveness
- fix: 判定收純路徑並補 ::write 對照測試
- fix: 建票模板判定濾掉 ::read 唯讀宣告，還原 checker
- fix: hook 範圍判定不將 ::read 唯讀宣告視為改動 hook
- fix: track commit 目錄展開後再檢查 symlink 與逸出
- fix: move-lines 其餘兩條拒絕路徑改 stderr 加 logger
- fix: move-lines 錯誤路徑補日誌並保留 _stage_temp 原例外
- fix: lease 鑑識放寬 prunable 與無關未追蹤檔，worktree list 失敗落 unknown
- fix: 測試入口改以檔案系統推導並與 md 表比對
- fix: dedup 值 fullmatch 與 ASCII 限定
- fix: move-lines 補測試鑑別力與未攔截例外訊息
- fix: dispatch hook 外部 .claude 判定排除佔位字樣與同層同 repo worktree
- fix: argv 下標 bool 依 Python 語意視為 int
- fix: bash-write-boundary-guard 變數展開改為可能值集合
- fix: worktree 骨架補票面 CLI 被拒處置與 heredoc 句
- fix: worktree-remove-deliverable-check 空目標日誌分三種情況
- fix: 寫入範圍判定抽共用模組，解 symlink 並要求 --worktree 屬本 repo
- fix: lease 鑑識以 dispatch-active 與 commit 主旨對回票號
- fix: dispatch 骨架對含測試 acceptance 的 IMP 加紅燈實跑要求
- fix: 同鏈略過 multi_view_status 警告僅限 append-log 確實寫入該欄位
- fix: worktree remove Guard A 以 -C 指向的 repo 為基準查詢
- fix: 查重紀錄關鍵字中和、錨點定位、僅 none 寫入
- fix: dispatch-readiness 閾值 1 排除 hook 證據模板條目
- fix: move-lines 保留權限、行界只認 LF、還原失敗訊息、CRLF 補行
- fix: 票號前邊界僅排除數字與點，字母緊接仍命中
- fix: dirty 區塊的 remove 驗證行改印 /worktree cleanup
- fix: 已合併 worktree 清理建議改印 /worktree cleanup
- fix: hook 匯入 fallback 補寫檔案日誌 ERROR 行
- fix: lease 殘留鑑識以票號邊界比對並去除 worktree 前綴
- fix: 同鏈偵測失敗日誌升為 warning
- fix: acceptance gate 防護類判定排除 hooks 下 pytest 基礎設施檔
- fix: 同命令鏈偵測命中時略過 multi_view_status 未標註警告
- fix: 命令無法解析時退回正則擷取 remove 路徑，不再直接 fail-open
- fix: hook acceptance 模板去重先去除核取框前綴
- fix: 非必然執行的賦值不入 env，HOME／CLAUDE_PROJECT_DIR 賦值不得成為放行依據
- fix: worktree-remove-deliverable-check 改用 git_command_parse 辨識 remove 呼叫，git -C 形式受 Guard A/C 檢查
- fix: create 失敗清理每步寫入 worktree-merge.log
- fix: hook 改 lazy import worktree_manager，失敗退回通用字面
- fix: worktree hook 落地建議改走 /worktree merge 合併閘門
- fix: worktree-branch-check 未合併分支改用 for-each-ref 取名
- fix: worktree create add 逾時或失敗時清理自建 worktree 與分支
- fix: 0> 與 0>> 的檔案目標亦為寫入
- fix: fd 重導向檔案目標納入寫入候選
- fix: bash-write-boundary-guard 涵蓋同 repo 同層 worktree 的絕對路徑寫入
- fix: 收窄 bash-write-boundary-guard 豁免（狀態檔、建置快取、git mv 命令字）
- fix: _is_branch_pushed 改判分支 tip 是否在任一遠端 ref 上
- fix: worktree-branch-check 改用共用 git 命令解析，git -C 形式觸發、引號內字樣不觸發
- fix: worktree 兩支 hook 建議指令改為規則七合規提交形式
- fix: cleanup Level 3 合併判定改用 merge-base --is-ancestor
- fix: fail_closed 守衛清單同步加入 bash-write-boundary-guard
- fix: 合併前審查修正（open 模式、fd 1/3+、perl/-t/exec、子殼 cd、pushd、脫困指引）
- fix: hooks conftest 缺 yaml 時單一明確訊息結束並指出正確指令
- fix: bare-commit-guard 串接多筆 commit 逐筆判定，--amend 只豁免該筆
- fix: 預檢納入 try，例外記中止結束行
- fix: content guard 合併豁免改逐 commit 依 parent 數判定
- fix: bare-commit-guard 無法解析覆寫的阻擋日誌措辭分流
- fix: bare-commit-guard 追隨 gitlink 檔指向偵測進行中操作
- fix: skill-sync status report suggests push --prune for locally deleted files
- fix: bare-commit-guard 對無法解析的 GIT_DIR 覆寫目標保守阻擋
- fix: bare-commit-guard 進行中操作偵測涵蓋全部 commit 目標與目錄覆寫
- fix: hook acceptance 模板帶入具冪等性
- docs: 改寫 hook docstring 為現行行為
- docs: session-naming 名稱字元處理段改為實測結論
- docs: session-naming §1 依用戶裁定改為命名底線
- docs: 新增 PC-GPD-038 並行代理人共用 scratchpad 通用檔名互相覆蓋
- docs: session-naming 依主控審閱修正四項
- docs: multi-session-orchestration 新增 session 命名與換 session 時機規則
- docs: 派發要明示的句子改為 --content-file 寫法
- docs: 新增 PC-GPD-037 閘門行為判斷前未讀現行判定碼
- docs: 新增 PC-GPD-036 收尾段未開票發現無人接手
- docs: 新增 TEST-GPD-006 相容性 fallback 在閘門環境從未被執行
- docs: multi-session-orchestration 收尾程序補未開票發現須建票
- docs: 同步 agent-dispatch-template 骨架節至壓縮後字面
- docs: 新增 TEST-GPD-005 上限守衛測試只量產生器的單一組合
- docs: 註明 porcelain 解析依賴 --no-renames
- docs: PC-BAL-061 變體補模組名為常見字時改以 import 語句 grep
- docs: PC-BAL-040 補 2026-10-20 續案：以字面格式消費的跨套件讀取端
- docs: 更正守衛測試 docstring 的同名檔成因敘述
- docs: PC-GPD-035 守衛收斂後推送後審查反覆重報已登記殘留風險
- docs: multi-session-orchestration 補已知回歸暫留 main、移票挑選判準、收斂後審查標記查表三條規則
- docs: IMP-GPD-006 執行者位置變體補派發驗證守衛第二例
- docs: 處置判準的回歸判別法補基準輸入要求
- docs: 處置判準補回歸分兩輪處理的三條件
- docs: 處置判準第 3 步區分既有差異與修改自身引入的回歸
- docs: create-command 補 --acceptance 雙分隔符（shell 或）會被拆的例子與跳脫寫法
- docs: 處置判準第 2 步納入常見慣用寫法，無實例紀錄不構成殘留風險理由
- docs: 處置判準第 3 步要求登記殘留風險時指明並核對稽核欄位
- docs: 處置判準的判定日誌列補稽核欄位區分（跳過原因 vs 命令文字）
- docs: hook 參考新增靜態解析守衛的 parser differential 處置判準
- docs: PC-GPD-031 補「被守衛擋下後換寫法重試」變體，強制層列改為已實作
- docs: dispatch_tracker 68% 缺席註記改為帶日期與樣本的實測記錄
- docs: 派發範本補相關測試檔的找法（以改動物字面 grep 所有測試目錄）
- docs: move-lines 範圍段補 symlink 與 worktree 歸屬
- docs: 同步 track commit 拒絕情形與 CHANGELOG
- docs: PC-BAL-061 補變體：改 hook 輸出字面時同名測試跨套件分散
- docs: L10N 驗證說明測試 3 的 touch lib/ 步驟註明執行限制
- docs: 派發範本測試入口佔位符改 <checkout> 並補單檔指令，與 conftest 提示字面一致
- docs: IMP-GPD-008 補汰換正則時保留退路
- docs: IMP-GPD-007、008 依 Layer 2 審查修正
- docs: IMP-GPD-007、008 檔名補描述後綴
- docs: hook 參考的必載表補 fail_closed 宣告時同步 fallback 清單一列
- docs: multi-session-orchestration 收緊分級列補合併前查框架文件例行範例
- docs: error-pattern SKILL 步驟 8 改以 CLI 為主要路徑，python 片段限 .py 檔執行
- docs: IMP-GPD-006 補「以執行者位置推導判定範圍」變體，交叉引用 IMP-GPD-008
- docs: 新增 IMP-GPD-008 守衛以正則或子字串比對 git 命令，全域選項使比對落空
- docs: multi-session-orchestration 1.3.0 — 行為變更判準與放行方向分級、程式讀者的介面約定、驗收證據時序、交接中轉知
- docs: 新增 IMP-GPD-007 解析 git branch 輸出漏掉 worktree 前綴
- docs: multi-session-orchestration 1.2.1 — shared-resources §1 閘門期間提交列指向 §4 提交位置
- docs: multi-session-orchestration 1.2.0 — shared-resources 補讀取各線 session 狀態的方法
- docs: multi-session-orchestration 1.1.0 — 補可預見裁決提前問、驗收需他線分支時由 owner 自行合併
- docs: worktree SKILL/CHANGELOG 同步 cleanup --branch (1.6.4)
- docs: 新增 IMP-GPD-006 守衛以實作路徑副產物判定操作類型
- docs: PC-GPD-034 文字修正——歸因語氣、定語堆疊、口語結論句、不可解析的票引用
- docs: add PC-GPD-034 suggested command not validated by own parser
- docs: multi-session-orchestration 1.0.1 — 收尾流程補 PM 換 session 時的 CLI handoff 寫法
- docs: file-split-by-contention 補 portable skill 拆分時搬移來源記在 commit 訊息；cognitive-load-assessment 2.1.1
- docs: 新增 IMP-GPD-005 fail-open 守衛新增阻擋種類漏補資源
- docs: 回寫拆分與閘門協調教訓、補 track conflicts --since-days 文件
- docs: 文字拆分補「用拆分前後的差值驗證」
- docs: 分檔後本檔自引改跨檔引用、hook 註解指向新檔、原檔頭補分檔索引
- docs: 純搬移 track-command 與 agent-dispatch-template 依職責分檔，原檔留路由
- docs: 文字拆分補引用盤點、權威文字不搬、圍欄內標題
- docs: 拆分流程補注入點不 re-export 與盤點單檔前提工具
- docs: 萃取模組補「re-export 保不住 patch」
- docs: 拆分前置補「派發前把新模組與相關測試列入 where.files」
- docs: 拆分流程補「分辨鎖行為與鎖位置的測試」
- docs: 拆分流程補「新模組不與標準庫同名」
- docs: 同檔競爭作為拆分訊號：rule 觸發列與 skill 拆分流程
- chore: sync skill-sync version to 1.25.0 in pyproject and uv.lock
- chore: wrap-decision 升版 2.16.0，供 skill-sync push
- chore: 移除 spec 與 wrap-decision 的專案層路徑與票號
- chore: 8 個 skill 升版並補 CHANGELOG，供 skill-sync push
- chore: skill-sync pull 4 個 skill 至發佈庫最新版
- chore: sync-push --clean 回寫框架版本 某版本
- style: fields.py 補 working = 等號後空格
- test: content-file 讀檔失敗兩案例斷言 stderr 與票面不變
- test: 補 3.10 後備解析直接測試並限定 pytest 區段
- test: 補兩個受測呼叫的回傳碼斷言
- test: 種子票建立補回傳碼斷言
- test: 改名 hook 模板去重測試為面向化檔名，加測試根同名守衛
- test: reclaim 落地測試隔離 dispatch-active 路徑
- test: append-log 測試輸入補 content_file=None
- test: 建票測試 helper 隨收緊補 dedup_keywords
- test: linked worktree 與 symlink 路徑混用的放行測試
- test: hooks 套件同名測試改斷言 /worktree cleanup 形式
- test: 注入失敗重現 locked initializing；正向對照斷言不經 add
- test: 測試名與 docstring 的 path-limited 改為精確 add 加裸 commit
- test: 補 lib.dispatch_scope／git_operation_state 單元測試
- test: 時鐘與專案根注入點改由符號反查模組，J 系列掃描涵蓋 tripwire 套件
- test: 後綴剝除測試改 patch lib 層，不再釘住 hook 內剝除接縫

---

## [2.82.1] - 2026-10-16

### Summary
chore: sync-push 回寫框架版本 某版本

Changes: 1 chore

- chore: sync-push 回寫框架版本 某版本

---

## [2.82.0] - 2026-10-16

### Summary
revert: fix(某票.1): SubagentStop FIFO 後援限定非同步派發記錄 (原 commit); feat: persistence-reminder 加入 session 節流與增量提醒; feat: 清理過期的他 session 狀態分檔 (+359 more)

Changes: 1 revert, 83 feat, 13 refactor, 180 fix, 44 docs, 5 chore, 1 style, 35 test

- revert: fix(某票.1): SubagentStop FIFO 後援限定非同步派發記錄 (原 commit)
- feat: persistence-reminder 加入 session 節流與增量提醒
- feat: 清理過期的他 session 狀態分檔
- feat: wrap-decision-tripwire 狀態檔依 payload session_id 分檔
- feat: PostToolUse/SessionStart 提醒類 hook 改走 additionalContext
- feat: 5 支提醒類 hook 改走 additionalContext
- feat: Stop/UserPromptSubmit 模型可見提醒改走 additionalContext
- feat: PreToolUse 5 支提醒 hook 改走 additionalContext
- feat: commit_files_isolated 回傳結構化 failure_kind，classify_failure 改讀欄位
- feat: worktree merge 可指定合併訊息與票號
- feat: 新增 emit_model_reminder 薄包裝與六事件輸出形狀測試
- feat: merge_gate 紅燈時保留失敗細節與記憶體快照
- feat: parallel-dispatch-verification 與 worktree-merge-reminder 補處理結束碼 75
- feat: track commit 拒絕訊息區分判準性與環境性，三份文件同步
- feat: acceptance-gate hook 票前三項改為 Test Results/Solution 證據檢查，過渡期 WARN 放行
- feat: cli-error-feedback 遮蔽路徑偵測 stdout 行首 [Error]
- feat: complete 與 finish 類 hook 改用分層成功判定與 completed 狀態驗證器
- feat: 合併閘門 CAS 重試依套件範圍沿用驗證結果
- feat: 名額排隊依前方預估耗時提早拒絕
- feat: slot_gate 名額依到達順序排隊
- feat: 並行期判定依派發條目工作位置過濾
- feat: hook 票判定排除 hooks/tests 並阻擋殘留 <待填>
- feat: Bash 成功判定分層（遮蔽判斷、票面狀態驗證器、標記退路）
- feat: hook 票 create/set-where 帶入 acceptance 模板與提醒
- feat: phase4 守衛改用 lib 共用任意位置掃描
- feat: 完成類 hook 對 PostToolUseFailure 結束碼 75 補處理 (某票.5)
- feat: agent-dispatch-validation 名單外代理人依目標路徑判定 worktree 強制
- feat: post-test-hook 與 cli-error-feedback 處理 PostToolUseFailure:Bash
- feat: acceptance-gate 完成類辨識改用共用任意位置掃描
- feat: global-pkill-guard 改任意位置掃描加閱讀類例外
- feat: 統一測試入口，補 doc 與 mermaid-ascii 的 dev group，派發範本新增測試入口小節
- feat: 收斂 git -C 目標目錄解析至 lib 單一函式
- feat: agent-commit-verification 判定日誌補 agent_id、查詢命中與狀態根路徑
- feat: 共用狀態讀取改走 get_shared_state_root，並行期判定收斂為 hook_base.has_parallel_dispatch
- feat: 分級守衛區分 tokenize 失敗與僅掃描命中的提示文案，lib 無法解析不寫 stderr
- feat: 分派器與 settings 支援 PostToolUseFailure:Bash 群組
- feat: 五支狀態型守衛改傳 scan=True
- feat: 四支分級守衛改用 scan 模式，僅掃描命中比照無法解析
- feat: git_command_parse 新增 scan 任意位置掃描模式與 via_scan 欄位
- feat: worktree 收尾句止於 ticket track commit
- feat: git_command_parse 涵蓋控制結構、背景符號、前綴命令與行內別名
- feat: domain-import-lint-hook 改用共用 git 命令解析
- feat: 五支提示型 hook 的 commit 判定改用 match_git_commit
- feat: 五支 hook 的 commit 判定改用 find_git_invocations
- feat: 豁免清單加 topic-assignments.txt，每個套件輸出一行結果並寫日誌
- feat: hook_base 新增 get_shared_state_root 並改接 acceptance-gate 讀票面
- feat: 分派器經 lib.hook_registry 讀 registry，補 linked worktree 專案根一致性測試
- feat: 註冊表消費端改經 lib.hook_registry 讀取分派 registry
- feat: Bash 的 PreToolUse/PostToolUse hook 合併為單一分派程序
- feat: skill 被 hooks 或 scripts 使用時加跑對應套件
- feat: worktree 合併前於快照內經名額閘門跑全套件，紅燈不合併
- feat: bare-commit-guard 擋 cherry-pick、revert、rebase 進行中裸 commit
- feat: 擴充 git 命令解析器涵蓋包裝寫法與有效目錄
- feat: worktree merge 新增 --branch 與 --pre-acceptance 入口，落後 base 改提示
- feat: 工作提交歸屬 trailer 提交後提示 hook
- feat: phase4_review_checker 公開證據判定函式，lifecycle 改用公開介面
- feat: pre-test-hook 封堵未包裝 heavy 命令與不帶 paths 的 mcp__dart__run_tests
- feat: heavy 命令啟動前提示本專案孤兒程序
- feat: zombie-cleanup 以整體期限扣減各 git 呼叫逾時
- feat: track commit 缺 Co-Authored-By 時自動補上
- feat: 測試與編譯的本機名額閘門
- feat: hook_base 專案根解析加行程內快取
- feat: worktree merge 以隔離索引 CAS 直接完成合併，含 pre_merge_check 掛點
- feat: post-test-hook 評估紀錄加 matched_excerpt 與 tool_response 形態欄位
- feat: lib 啟動器收到 SIGTERM 時轉送子群組
- feat: complete 同步 tdd_phase／Executing Agent／Review Status，改派追加 who.history
- feat: 測試命令判定補強漏判形態並公開 skip_prefix_wrapper_count
- feat: lib 溫和終止改為行程群組終止
- feat: 新增全機 pkill/killall 守衛 hook
- feat: 共用測試命令判定，三個 hook 改用同一份
- feat: 補強 index-lock 線索行命令機密遮罩
- feat: handoff gc 判查無來源票為 stale；migrate 同步改寫 handoff pending 舊 ID
- feat: index-lock hook 每次 Bash 檢查，目標含 cwd/-C/--worktree，先記線索後刪
- feat: lib 溫和終止函式，zombie-cleanup 寫入類改用並補靜默逾時日誌
- feat: 逾時包裝腳本登記程序群組，清理指令依登記終止孤立群組
- feat: 孤兒清理指令列出被收養且子孫含執行器的程序樹
- feat: FR 抽取完整性：部分漏抓警告、略過圍欄區塊、全形冒號端到端測試
- feat: 新增限本專案範圍的孤兒測試程序清理指令
- feat: add process-group timeout wrapper
- feat: check_domain_coverage 層級 SPEC 依 domain 欄以系統層判定
- feat: index-lock-cleanup 涵蓋 linked worktree 並以三項條件限定刪除
- feat: validate consumers 檢查依 EVT category 分流
- feat: bare-commit-guard MERGE_HEAD deny
- feat: locate_domain_map 多 domain 解析鏈與 fixture 測試
- refactor: classify_failure 移除字串 fallback，未知類型 fail-closed
- refactor: 移除重複的 cli-failure-help-reminder hook
- refactor: 移除 pre-test-hook 的 HOOK_METADATA 區塊
- refactor: 移除 10 支 hook 的 HOOK_METADATA 區塊
- refactor: acceptance-gate 完成命令判定改用 lib/ticket_command_parse
- refactor: 移除四支 hook 無引用的 EXCLUDED_COMMAND_PATTERNS
- refactor: 新增 match_git_commit 三態判定並遷移四支提示型 hook
- refactor: 刪除 merge 重構後無呼叫者的三處死碼
- refactor: 名額閘門抽成 lib/slot_gate，修補 light 判定繞過與鎖目錄
- refactor: 失敗摘要樣式單一來源，各樣式自帶比對旗標
- refactor: 全機 pkill 守衛改由公開名稱匯入前綴略過函式
- refactor: 逾時終止函式收斂至 lib 單一實作
- refactor: 刪除 check_domain_coverage 單文字版重複實作並收斂歸屬判定
- fix: 同步 additionalContext 遷移測試的計數檔位置
- fix: 主套件線性驗證改計數斷言，計時測試標 wallclock
- fix: wallclock 比值測試依形態放大 n，改 CPU 時間並停用 GC
- fix: 比值測試改 wallclock，主套件留粗門檻
- fix: ticket-creation-validation 票檔路徑容許任意層數，日誌改寫專案 hook-logs
- fix: dart-style-guardian 改讀 stdin tool_input.file_path
- fix: suggest-compact 計數鍵改 session_id，計數檔移至 hook-state
- fix: language-guard 與 evaluate-session 改讀 payload transcript_path
- fix: 名額等待訊息負載欄位標為目前負載並以分隔符區隔
- fix: boundary-guard 命令解析改為線性 token 走訪
- fix: SessionStart 提醒改走模型可見的 additionalContext
- fix: cli-error-feedback 已處理判定改依命令開頭比對
- fix: 明確指定的既存 .py/.dart 檔不論命名判 light
- fix: 程序群組登記目錄驗證與機器可讀孤兒摘要
- fix: 移除 sed -e 前瞻消除平方級回溯
- fix: 移除 wrap-decision-tripwire 恆落空的 dispatch-active 第二層票號推導
- fix: version-release-guard 警告路徑保留核准決策
- fix: sed -i 路徑抽取支援 GNU/BSD/-e 寫法
- fix: pre-test-hook 測試目標含 shell 變數時 fail-open 放行
- fix: wrap-decision-tripwire 從 Agent payload 推導票號，推不出時不顯示空 Ticket 欄位
- fix: 並行派發驗證比對前剝除 where.files 的 ::write/::read 後綴
- fix: sync STAGING_PHRASE_AGENT fallback conditions
- fix: 框架標記改為開頭數行內行首比對，補 teammate-message
- fix: restrictive_keywords 跳過框架標記的非使用者回合
- fix: 否定詞只看最近逗號後分句，移除單字「別」
- fix: 收尾提示改子句級判定，引用或否定不再誤報
- fix: general-cli 分支不再依賴恆空的 PostToolUse stderr
- fix: 排頭排隊者停住時後方略過並輸出訊號
- fix: log_root 為空時旁置檔與結果行日誌改警告，不拋 TypeError
- fix: 名額佇列不再因預估過長提早拒絕，等待上限只偵測持有者卡住
- fix: hook 票 tests 排除判定先 normpath 並以 realpath 判 symlink
- fix: test_track_dispatch 提醒測試改比對 HOOK_TICKET_REMINDER 常數
- fix: claim、handoff、append-log、CLI 回饋類 hook 改用分層成功判定
- fix: 合併閘門預估拒絕不印 traceback，閘門開始與結束各記一行
- fix: is_invocation_masked 對子 shell 內層遞迴判斷遮蔽
- fix: complete 類 hook 不論遮蔽與否皆以 completed 驗證器確認完成轉換
- fix: set-where 路徑讀票面 how.strategy 判定盤點模板
- fix: create 第四條盤點模板改讀 how.strategy 與 gate 一致
- fix: tripwire 警示改走 additionalContext，手動執行判定改為命令形式
- fix: 待填阻擋只比對結尾為冒號加待填的模板條目
- fix: bare-commit-guard 工作位置過濾改用全部 commit 目標聯集並排除 git-dir 類覆寫
- fix: parallel-dispatch-verification 略過 ANA 並併入子孫票提交
- fix: ticket_command_parse 排除只查說明的 -h/--help
- fix: wrap-decision-tripwire S1 改認 Agent、以 PostToolUseFailure 為失敗來源
- fix: 過濾基準改用 commit 實際作用的 checkout
- fix: 持有標記只到直接子層，run-with-timeout 啟動命令時去除並還原等待上限
- fix: 套件包裝取同樹 run-with-timeout，持有期間子程序等待上限降為 30 秒
- fix: 合併閘門先取得 heavy 名額再產生合併 commit，持有至 update-ref
- fix: 非純賦值陳述含命令替換判為遮蔽
- fix: header event_type 測試改斷言 settings.json 註冊
- fix: phase4 守衛以 TICKET_ID_PATTERN 取 ID，帶值選項的值不再被當成 ticket ID
- fix: 深度警告措辭對齊 258.1 派發深度行為
- fix: 探針 hook 的 HOOK_METADATA.dependencies 對齊 PEP 723 的 pyyaml
- fix: 有鍵時 post 不退回舊單檔，pre 清理逾時殘留鍵檔
- fix: 分派器同程序執行 hook 時隔離 fd 1/2，子程序輸出併入該 hook stderr
- fix: acceptance-gate 收集並逐一檢查命令內全部 ticket ID
- fix: global-pkill-guard 的 command -v 例外只看 command 自身選項
- fix: pre-test-scan 改用 run_hook_safely 寫入 liveness
- fix: BLOCK_MESSAGE_TEMPLATE 不限實作代理人並補 readonly 豁免說明
- fix: 閘門 ID 抽取改取掃描結果，無法解析時以原文 fail-closed
- fix: 完成類掃描對 stdin shell fail-closed，改用公開別名
- fix: global-pkill-guard 補 man -H/--html 與黏寫短選項，改寫指引補例外
- fix: global-pkill-guard 閱讀類例外排除執行類選項
- fix: 閱讀類判定用 extended 前綴跳過
- fix: merge-reminder 排除進行中派發，不建議清理 locked 或零提交 worktree
- fix: relax self-check heading regex to accept yu connector
- fix: dispatch_tracker _state_cache 改以檔案路徑為鍵、st_mtime_ns、命中回 deepcopy
- fix: dispatch_tracker 在 linked worktree 內讀寫主倉庫登記檔
- fix: diff-tree 改 --diff-merges=first-parent，補合併情境測試
- fix: worktree 收尾提示改為止於 ticket track commit
- fix: strip_line_comments 處理 bash 行接續，防註解剝除繞過
- fix: session 狀態鍵改用 hook 輸入的 session_id
- fix: 註解行不再吞掉其後語句使 git 呼叫漏判
- fix: 三支 hook 成功判定改接 bash_tool_response，helper docstring 依平台事件重寫
- fix: parallel-dispatch-verification 票號保留子任務後綴並改以票相關 commit 範圍比對
- fix: 追修反引號、取反、coproc、function、time 選項與字串命令包裹
- fix: handoff-cleanup 與 parallel-dispatch-verification 改用不依賴 exit_code 的成功判定
- fix: hook-dispatcher 預算用盡或分派層故障時不再整批放行守衛
- fix: 兩支 hook 完成命令辨識改用 ticket_command_parse，涵蓋 finish
- fix: post-ticket-lifecycle 與 handoff-cleanup 改用共用解析器辨識完成命令（涵蓋 finish）
- fix: 兩支 hook 改走共用解析器辨識 finish 別名
- fix: acceptance-gate 辨識 finish 別名並走共用解析器
- fix: registry 讀取失敗改記 warning 並寫 stderr
- fix: check-acceptance --all 輸出分開本次變更數與目前已勾選數
- fix: 合併前套件範圍涵蓋 skill、scripts、lib 的測試
- fix: worktree 模式不借票面副本作共用檔提交的主路徑
- fix: track commit 對 append-only 共用檔只提交本票的行
- fix: 巢狀與別名無法解析一律回 None，別名查詢加快取與上限
- fix: trailer 提示文字由「最新提交」改「本次提交」
- fix: trailer 提示 hook 以 git commit 輸出的提交 SHA 定位，不讀 HEAD
- fix: heavy 判定剝除重導向，單檔加 2>&1 不再被錯擋
- fix: 替身簽名對齊 validate_task_dispatch 三參數
- fix: 測試監控檔依 tool_use_id 分檔，背景命令不寫監控檔
- fix: 查詢類命令判 light、建議寫法剝除控制運算子、封堵端全程 fail-open
- fix: MERGE_HEAD 偵測失敗同時寫 stderr（規則 4）
- fix: is_ticket_missing 吞例外時寫 warning 日誌
- fix: orphan 測試的 _merge_in_progress 替身改接受新簽名
- fix: patch_paths_to_repo 讓專案根指向自建 git repo，補非 git 根降級警告對照
- fix: 孤兒提示分開可清理與疑似殘留兩個數字
- fix: bare-commit-guard MERGE_HEAD 偵測目錄改 -C > payload cwd > root，偵測失敗 fail-open 並寫 warning
- fix: 派發綁定不再以唯讀審查者覆寫 PM 持有的票，身份守衛不再引導他人名義申報
- fix: 覆審追修（開關吞參數、路徑型選項值判 heavy、當下 load、過期暫存檔）
- fix: append-log --replace 保留 CLI 管理 H3 並於摘要列出被取代標題
- fix: 名額鎖目錄安全化（~/.cache/claude-slot、lstat 驗證、O_NOFOLLOW）
- fix: 派發深度守衛改以實際巢狀層數判定 (某票.1)
- fix: 補 git 逾時分支 warning 日誌 (某票.6.16)
- fix: 以 cwd 判定子代理人，model id 改通則推導
- fix: track commit 將版本工作日誌與 topic-assignments 視為隱含可寫
- fix: 建票鎖 common dir 改檔案系統解析，降級可見並補 gitignore
- fix: post-test-hook 背景命令跳過計時與失敗評估
- fix: 派發骨架收尾句補自檢結果與 Phase 4 評估
- fix: branch-check hook 只比對 tool_input.command 並停止記錄 payload
- fix: pytest -q 綠燈摘要不要求行首
- fix: 移除 dispatch_recommender PEP 723 未使用的 click 依賴
- fix: post-test-hook 裸 FAILED 改區分大小寫並補小寫摘要樣式
- fix: git 呼叫逾時與失敗補日誌
- fix: SIGTERM 轉送在原 handler 為 None 時略過安裝
- fix: post-test-hook 任一行摘要含 failed/error 即不走綠燈捷徑
- fix: worktree skill 宣告 pyyaml 相依，使 orphan audit 測試可收集
- fix: 移除 creation-acceptance-gate 註冊，建票通過硬閘門後直接寫 creation_accepted: true
- fix: post-test-hook Bash dict 只評估 stdout/stderr 並認得 pytest -q 綠燈摘要
- fix: post-git-commit-hook 背景 fetch 逾時改用 lib 溫和終止 (某票.6.5)
- fix: 隔離索引提交後共用 index 同步沿用提交退避預算並回報失敗路徑
- fix: git_ops 延遲匯入 claude_lib_loader 使降級備援可達
- fix: 縮減派發骨架 hook 提醒第 4 項為路由，骨架回到 30 行
- fix: 補 nohup 後接 sudo/env、合併短選項與帶值集合漏判
- fix: bare-commit-guard 排除擁有者 session 已結束的派發條目
- fix: 移除 SubagentStop FIFO 後援，無精準匹配走墓碑（案 D）
- fix: 線索行遮罩不再誤遮 SHA、長檔名與 --author
- fix: 盤點表表頭後無分隔列時的閘門提示訊息
- fix: 補套 3d66c1b 空合併遺漏的分支內容
- fix: fix-multi-view-status 同步寫入 reason 並於缺欄位行時新增平鋪行
- fix: run-with-timeout 訊號處理器先於啟動安裝並於 finally 清理群組
- fix: pre-test-hook 只認敘述開頭的測試指令
- fix: 工作日誌無日期標題時於開發日誌章節建立當日標題再追加
- fix: 群組終止忽略殭屍群組的 PermissionError
- fix: post-test-hook 零終止斷言改語法樹檢查、門檻邊界測試、15 分鐘一級指向列出指令
- fix: 線索檔改名避開日誌清理、持有者靜默、測試補強
- fix: 非 repo 目錄靜默略過、遮罩網址帳密
- fix: 更正相容分支可達條件敘述並補端到端測試
- fix: 依登記終止群組時修正 KILL 升級、登記驗證與查詢失敗處理
- fix: 審查必修：整份無歸屬檔的尾行說明、文件限定條件與三則存活變異測試
- fix: spec 未覆蓋尾行改說明可行補法並補部分歸屬檔的未歸屬提示
- fix: 層級路徑 id 訊息不建議 --domain-map，移除不可達分支
- fix: 無法解析的 map 列名限於未被選入判定者並單點輸出
- fix: 層級 SPEC 的 id 無法辨識時共用成因訊息
- fix: source_specs 格式無法解析的 map 於各路徑皆列出檔名
- fix: domain map 端的 domain 欄維持舊讀法
- fix: domain 欄格式檢查限於消費處、引號井號殘留、系統層目錄報錯
- fix: domain 欄格式健全性、系統層目錄守衛、spec 1.9.6 文件同步
- fix: spec 層級判定的目錄守衛與已宣告集合/判定優先序測試守護
- fix: 審查必修 註解遮蔽行內程式碼邊界與略過區段提醒
- fix: spec check_domain_coverage 宣告讀取與矛盾比對補強
- fix: 未閉合圍欄非 0、圍欄判定補強、測試鑑別力與文件同步
- fix: session 增量 diff 加 -c diff.autoRefreshIndex=false 並補 index 位元組效果層測試
- fix: unstaged diff 加 -c diff.autoRefreshIndex=false 並補 index 位元組效果層測試
- fix: 孤兒清理指令首詞為絕對路徑時須為存在的一般檔案
- fix: 差集三檔唯讀 git 呼叫補 --no-optional-locks
- fix: 孤兒清理指令改只看首詞認定、補終止結果回報與 KILL 後存活判定
- fix: 唯讀 git 呼叫補 --no-optional-locks
- fix: 修正測試監控上限警告文字、常數改名與零終止斷言涵蓋範圍
- fix: 修正孤兒清理指令的認定清單、終止結果回報與失敗可見性
- fix: source_specs 解析修正 R1-R4、補變異守衛測試 R5、更正 CHANGELOG R6
- fix: 層級模式覆蓋失敗標題與事件流提醒尾行改稱系統層
- fix: 測試監控 hook 移除全機 pkill，達上限改輸出警告
- fix: report every start failure as 126 or 127
- fix: tolerate EPERM on zombie-only process groups
- fix: 定位失敗訊息依成因輸出、source_specs 支援區塊清單、刪除無呼叫端入口
- fix: auto-commit hook 逾時改先 SIGTERM，並加契約測試與測試隔離
- fix: git 逾時改先 SIGTERM、寬限後才 SIGKILL，逾時後不等輸出管線 EOF
- fix: 層級模式不走相容後備、空字串旗標報錯、補鑑別力測試
- fix: 層級判定僅在原定位鏈無 map 時成立，走系統層時印 domain 欄與已宣告集合
- fix: index-lock-cleanup 改用 payload cwd、刪除前複核、lsof 判定收緊
- fix: 系統層不適用整份無歸屬規則並補 stderr 訊號與說明
- fix: 未帶 SPEC 標題的 map 歸屬改回相容語意並移除多檔特例
- fix: read has_functional_requirements declaration before map location
- fix: FR title fullwidth colon and empty-set split
- fix: spec domain coverage 多 map 聯集改在集合層
- fix: MERGE_HEAD deny message and discriminating tests
- fix: sibling-blockedby 條件 1 前驅皆終態時放行並補對照測試
- docs: 新增 PC-GPD-033 放寬守衛判定未驗證應擋者仍被擋
- docs: 依寫作審查修正 multi-session-orchestration
- docs: 新增 multi-session-orchestration skill
- docs: 寫作審查修正（CI 落地前提、套件選擇路由、Step 5 路由、批次界定）
- docs: 測試要求改為提交前相關測試檔、合併前全套件，新增實機驗證票小節
- docs: TEST-BAL-003 補移除端實例與依特徵 grep 全部測試檔的防護
- docs: skip-gate 處置對齊派發範本例外
- docs: 寫作審查修正
- docs: 驗收細節與模板同步合併閘門語意
- docs: 代理人只跑相關測試檔，全套件交合併閘門
- docs: IMP-GPD-004 補 frontmatter 與 slug 檔名
- docs: quality-baseline 規則 4 補提醒類輸出受眾宣告
- docs: 並行期工作位置殘留同步聯集判定與事先 export 的 GIT_DIR 殘留
- docs: SKILL.md CAS 重試描述同步為依套件範圍沿用
- docs: 新增並行期工作位置的放行殘留小節
- docs: 新增 IMP-GPD-003 可重入鎖標記遇版本不一致而等待祖先
- docs: needs-context-listener 檔頭與函式說明對齊實作
- docs: PC-165 新增守衛辨識層擴大變體小節
- docs: 新增 PC-GPD-032 hook 實地觸發落在提早返回分支
- docs: hook 狀態類別與根解析對照表，ARCH-BAL-020 補實例
- docs: 補記 scan 模式殘留類別與誤判情境
- docs: dispatch_skeleton 收尾註解對齊 CLOSING_BY_ISOLATION
- docs: 隔離代理人收尾條文改為止於 commit、PM 合併後 complete
- docs: 更正 finish 繞過 acceptance-gate 的過期敘述
- docs: worktree 隔離派發收尾改為 PM 合併後 complete
- docs: 新增 PC-GPD-031 代理人依 harness 許可以 Bash 寫檔
- docs: 新增 TEST-GPD-004 守衛測試以自由文字子字串斷言決策
- docs: 依寫作審查修正拆分例外條文
- docs: tool-selection 規則 2 補 too complex to verify 拆分例外
- docs: 規則七擴及 cherry-pick、revert、rebase 進行中的裸 commit 收尾
- docs: 同步 worktree merge 新入口至 SKILL 與 subcommands
- docs: 規則七詳細補 git merge 的 update_ref 失敗變體與處置
- docs: 新增 IMP-GPD-002 Bash tool_response 整包字串化誤把 bashEditDiff 當命令輸出
- docs: 建立後審核改為依觸發條件必審
- docs: 逾時與清理寫法改用包裝腳本與孤兒清理指令
- docs: SKILL.md 列名敘述與實際行為相符
- docs: spec skill 說明與版本紀錄同步 FR 抽取的兩項行為（略過圍欄區塊、部分漏抓於 stderr 警告），版號 1.9.4
- docs: SKILL.md 對齊 check_domain_coverage 層級 SPEC 行為並升版 1.9.2
- docs: SKILL.md metadata.version 同步為 1.24.12
- docs: 三份 SPEC 模板補 has_functional_requirements 欄位與註解
- docs: SKILL.md FR title and empty-set semantics
- docs: 規則七追修 Unable to write index 對齊 PC-169/IMP-V1-005 並改寫他檔殘留
- docs: 規則七衝突合併收尾改 merge --continue 並補兩段式合併禁令
- docs: PC-BAL-004 新增案例四「選項只列直接後果，漏列與既有規則組合後的連鎖」
- chore: doc 與 mermaid-ascii 的 uv.lock 同步新增的 dev group
- chore: merge_gate except 區塊補靜默原因註解
- chore: 註冊 scripts 測試的 wallclock marker
- chore: 同步 worktree skill 的 uv.lock（新增 pyyaml 6.0.3）
- chore: VERSION 回寫 某版本（sync-push）
- style: COMMIT_SHA_PATTERN 賦值補空格
- test: CLI_FAILURE_PAYLOAD 改為真實 PostToolUseFailure 格式
- test: staleness-guard 生產啟動測試標 wallclock，斷言附 hook 日誌
- test: run-with-timeout 等待上限測試改為持有者超出預估語意
- test: 補閘門重試新增套件加跑的測試
- test: 對齊流程 B worktree 收尾斷言
- test: 補 create 命令入口端到端 E1 對照測試
- test: merge-reminder 測試同步 locked／零提交判準並補正向對照
- test: 同程序測試改用足額預算並補 pid 斷言
- test: 失敗事件群組斷言改為不阻擋，容許 DEFAULT_OUTPUT 空殼
- test: 分派程序同程序下專案根與共用狀態根快取互不汙染回歸測試
- test: 補送達探針 hook 的測試
- test: E2 -z 測試改依 279.3 新簽名並分別覆蓋 diff-tree 與 diff HEAD 兩條路徑
- test: exit_code_75 測試的 cli-error-feedback 案依新判定語意改寫
- test: E2 與組合情境改用 children 阻擋並斷言 deny
- test: 補 set-acceptance 全部模式輸出測試
- test: pre-test-hook 封堵端到端測試（subprocess + stdin）
- test: 補 git 逾時 warning 日誌測試 (某票.6.18)
- test: 閘門 fail-open 回歸測試（cwd 已刪除、判定例外）
- test: 契約測試 ticket 組走 lib 版並加未降級斷言
- test: 唯讀 status 三處補效果層測試與 branch-check 替身未知引數拋錯
- test: 補強 zombie-cleanup 替身、returncode 非 0 日誌與訊號測試就緒判定
- test: 冒煙判定三態改 monkeypatch 驗證，真實 uv 子程序測試標記 wallclock
- test: 修正 stderr 失敗測資使其命中既有樣式
- test: CAS 耗盡補救斷言改為 ticket track commit 新訊息
- test: 殭屍群組終止測試與 killpg 對照
- test: 補 repo 無鎖常態路徑不起子程序測試
- test: 修 branch -d 替身失效並更名逾時常數
- test: source_specs 解析五個邊界補測試，移除 _diagnose_missing 的 explicit 參數
- test: 既有孫程序案例補 pid_log 清理，消除殘留 sleep
- test: 補強逾時契約測試的未覆蓋路徑與孤兒程序
- test: 三個 hook 唯讀 git 旗標 argv 斷言
- test: 移除 test_worktree_auto_commit_hook 重複的 _no_real_repo fixture，改由 conftest 提供
- test: worktree 測試套件層級 cwd 隔離 autouse fixture
- test: close pre-merge test gaps and SKILL.md leftovers
- test: 分段計時測試改全注入時鐘並補取樣空隙對照

---

## [2.81.1] - 2026-10-09

### Summary
docs: PC-BAL-004 補「決策選項的後果說明內嵌未查證前提」形態; chore: 回寫 .claude/VERSION 為 2.81.0（canonical sync-push）

Changes: 1 docs, 1 chore

- docs: PC-BAL-004 補「決策選項的後果說明內嵌未查證前提」形態
- chore: 回寫 .claude/VERSION 為 2.81.0（canonical sync-push）

---

## [2.81.0] - 2026-10-08

### Summary
revert: 撤回 e074dcce5 誤夾帶的 doc skill 四檔 (原 commit: e074dcce5); feat: 某票.1 doc validate 擋下重複宣告的 domain (1.24.10); docs: ticket skill 補升 2.44.47（architecture.md 路由行漏升版號） (+1 more)

Changes: 1 revert, 1 feat, 1 docs, 1 chore

- revert: 撤回 e074dcce5 誤夾帶的 doc skill 四檔 (原 commit: e074dcce5)
- feat: 某票.1 doc validate 擋下重複宣告的 domain (1.24.10)
- docs: ticket skill 補升 2.44.47（architecture.md 路由行漏升版號）
- chore: 回寫 .claude/VERSION 為 2.80.0（canonical sync-push）

---

## [2.80.0] - 2026-10-08

### Summary
feat: isolated-subagent guard denies Edit/Write/NotebookEdit on main repo hit; feat: isolated subagent main-repo write guard hook (warn mode); fix: 守衛 hook 日誌依實際決策標示 deny 或 warn (+3 more)

Changes: 2 feat, 1 fix, 2 docs, 1 chore

- feat: isolated-subagent guard denies Edit/Write/NotebookEdit on main repo hit
- feat: isolated subagent main-repo write guard hook (warn mode)
- fix: 守衛 hook 日誌依實際決策標示 deny 或 warn
- docs: 二次審查修正——統一「兩訊號都取不到」處置、補不一致判準、路由行去除重述
- docs: widen resume-or-reuse worktree check and route from resume sections
- chore: 回寫 .claude/VERSION 為 2.79.0（canonical sync-push）

---

## [2.79.0] - 2026-10-08

### Summary
feat: doc validate 通過時先列已執行檢查再說明不適用項; feat: track depth 輸出補 can_descend 用途說明; fix: validate 通過輸出只列實際執行的檢查，略過與型別分流 (+1 more)

Changes: 2 feat, 1 fix, 1 chore

- feat: doc validate 通過時先列已執行檢查再說明不適用項
- feat: track depth 輸出補 can_descend 用途說明
- fix: validate 通過輸出只列實際執行的檢查，略過與型別分流
- chore: 回寫 .claude/VERSION 為 2.78.0（canonical sync-push）

---

## [2.78.0] - 2026-10-08

### Summary
feat: doc validate 擋下 bundle 依賴成環與 branch_from 懸空/自指/成環; feat: doc validate-paths 與非 domain 路徑清單載體; feat: doc validate 檢查 UC 主線 next 與 flow 順序一致，修正 path_patterns 錯誤位置 (+12 more)

Changes: 6 feat, 5 fix, 3 docs, 1 chore

- feat: doc validate 擋下 bundle 依賴成環與 branch_from 懸空/自指/成環
- feat: doc validate-paths 與非 domain 路徑清單載體
- feat: doc validate 檢查 UC 主線 next 與 flow 順序一致，修正 path_patterns 錯誤位置
- feat: DomainBundle 新增選填 path_patterns 與 doc validate 檢查
- feat: validate 檢查 traverses 與 depends_on_domains 須為已宣告的 domain (1.24.3)
- feat: handoff 恢復模式放行時輸出可見訊號
- fix: 派發深度守衛改為被派發票深度超過 MAX_TICKET_DEPTH 才擋（裁決 E）
- fix: 5w1h-compliance-check 讀 todos[] 並以 permissionDecision deny 阻擋
- fix: 相對路徑引數以呼叫者 cwd 解析（shim 傳遞 SKILL_CLI_CALLER_CWD）(1.24.4)
- fix: 產生版本改由型別表相容版本常數決定，守衛不再排除該鍵
- fix: handoff 恢復模式放行限縮至 handoff 指向的票
- docs: 修正版本號撞號並重整 PC-GPD-003 條文
- docs: append-log 指引落地 PC-GPD-003 預防條文
- docs: uv -d 改為 uv --directory
- chore: 回寫 .claude/VERSION 為 2.77.1（canonical sync-push）

---

## [2.77.1] - 2026-10-07

### Summary
chore: 自 skill 發佈庫拉取 spec 1.9.1（用戶授權）; chore: 自 skill 發佈庫拉取 6 個 skill 的較新版本; chore: 回寫 .claude/VERSION 為 2.77.0（canonical sync-push）

Changes: 3 chore

- chore: 自 skill 發佈庫拉取 spec 1.9.1（用戶授權）
- chore: 自 skill 發佈庫拉取 6 個 skill 的較新版本
- chore: 回寫 .claude/VERSION 為 2.77.0（canonical sync-push）

---

## [2.77.0] - 2026-10-07

### Summary
feat: migrate dry-run 撞號 rc=0 預覽改號，finish 結尾列對照表; feat: migrate 子樹遷移遇根票撞號時自動改號（與單票路徑對等）; feat: hooks-test-gate 為 wallclock 標記測試接上固定執行點 (+20 more)

Changes: 5 feat, 9 fix, 7 docs, 1 chore, 1 test

- feat: migrate dry-run 撞號 rc=0 預覽改號，finish 結尾列對照表
- feat: migrate 子樹遷移遇根票撞號時自動改號（與單票路徑對等）
- feat: hooks-test-gate 為 wallclock 標記測試接上固定執行點
- feat: linked worktree 導回主倉庫時於 stderr 輸出 [INFO] 提示
- feat: phase4 decision enforcement 補 Solution 寫法的無 trigger 延後句型 (M4/W4)
- fix: 已附 --acknowledge 時條件 3 純 IMP→IMP 不再重複 WARN
- fix: blockedBy 循環偵測改以跨版本取票建圖
- fix: merge-staged-index-guard diff 非零時留下可見訊號並常數化逾時
- fix: track tree/chain/spawned 跨版本載入 children 與 spawned
- fix: acceptance 審計跨版本載入 children
- fix: deny 輸出失敗兜底 exit 2，直接 print 的 PreToolUse 守衛遷移或自行兜底
- fix: 同步派發 SubagentStop 先於記錄寫入時以墓碑補標回合結束
- fix: emit_hook_output deny 輸出失敗改 exit 2 並寫 reason 到 stderr
- fix: claim 新增 --acknowledge，與 sibling-blockedby-validator 建議一致
- docs: deny 輸出失敗語意段三處修飾（事件限定、後果句、用詞統一）
- docs: 更正 deny 輸出失敗語意開頭段事實（例外回 exit 1 放行）
- docs: 補 deny 輸出失敗語意規範段與新守衛檢查項
- docs: SPEC-004 1.65 裁決 某票 兩項 NeedsContext；更正代理人定義載入時機
- docs: 全套件回報示例的 exit code 於 tail 前取得（複審建議 1）
- docs: 全套件指令改 -rfE 並重寫 Why 段（審查修正）
- docs: 全套件回報規格加 -rf 並禁止過濾 FAILED 行
- chore: 回寫 .claude/VERSION 為 2.76.0（canonical sync-push）
- test: conftest autouse 統一清除 CLAUDE_EFFORT

---

## [2.76.0] - 2026-10-05

### Summary
feat: 代理人 model 分層——實作 sonnet[1m]、規劃與審查 opus[1m]; docs: agent model 權威檔改為兩層分工並移除 registry 重複來源; chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）

Changes: 1 feat, 1 docs, 1 chore

- feat: 代理人 model 分層——實作 sonnet[1m]、規劃與審查 opus[1m]
- docs: agent model 權威檔改為兩層分工並移除 registry 重複來源
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）

---

## [2.75.0] - 2026-10-02

### Summary
feat: 測試專屬 liveness session id、洩漏哨兵、摘要略過測試索引檔; fix: guard 日誌隔離測試改為只讀 tmp 樹的正向斷言 (2.44.37); fix: 偵測階段非預期輸入記日誌後 exit 0 放行，不再 crash (+20 more)

Changes: 1 feat, 13 fix, 6 docs, 1 chore, 2 test

- feat: 測試專屬 liveness session id、洩漏哨兵、摘要略過測試索引檔
- fix: guard 日誌隔離測試改為只讀 tmp 樹的正向斷言 (2.44.37)
- fix: 偵測階段非預期輸入記日誌後 exit 0 放行，不再 crash
- fix: 真實 pytest 子程序測試移出主套件，改掛 wallclock 標記
- fix: 防護類 hook 驗收閘門認得合寫的實地觸發條目，並於缺項訊息說明字面比對
- fix: hooks-test-gate git diff 失敗時輸出可見提醒
- fix: 隔離 guard_world 測試倉庫的 hook-logs，不再寫入真實目錄
- fix: 驗證階段例外改 fail-closed deny
- fix: 某票.2 測試套件 hook 日誌根目錄隔離
- fix: test_lease 種子時間改每次取當下，長套件不再誤判 STALE
- fix: complete 的 children 與 spawned 終態檢查改依票 ID 跨版本解析
- fix: 網路命令保留逾時並報出殘留鎖，pull 拆 fetch+merge
- fix: git 寫入命令不設逾時，避免殺掉 git 殘留鎖
- fix: finish 推送啟用下一版本的提交，摘要依實際推送結果
- docs: checker 註解移除專案版本字樣（框架檔不引用專案版本）
- docs: 補 2.44.36 CHANGELOG 條目（某票.3 測試 liveness 隔離）
- docs: 移除測試 docstring 的專案 ticket ID（規則 8）
- docs: 移除框架檔 docstring 內的專案 ticket ID
- docs: 依文字審查修正全套件回報規格與 TEST-BAL-006 措辭
- docs: add full-suite report spec to dispatch template, tool-layer note to TEST-BAL-006
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）
- test: 專案根重導提前到 pytest_configure，涵蓋 collection 期的模組層路徑常數
- test: hooks 測試套件 session 級專案根重導，停止洩漏至真實 hook-logs

---

## [2.74.3] - 2026-10-02

### Summary
chore: skill-sync 升 1.24.4，涵蓋已加入的 python 下限測試; chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）

Changes: 2 chore

- chore: skill-sync 升 1.24.4，涵蓋已加入的 python 下限測試
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）

---

## [2.74.2] - 2026-10-02

### Summary
fix: finish 前移改父票先移，略過已隨子樹搬走的票並對終態祖先警告; fix: migrate 子樹遷移只搬非終態子孫，completed/closed 留原版本; docs: PC-GPD-030 依 Layer 2 審查修正 (+2 more)

Changes: 2 fix, 2 docs, 1 chore

- fix: finish 前移改父票先移，略過已隨子樹搬走的票並對終態祖先警告
- fix: migrate 子樹遷移只搬非終態子孫，completed/closed 留原版本
- docs: PC-GPD-030 依 Layer 2 審查修正
- docs: 新增 PC-GPD-030 linked worktree 不隔離票務 CLI 寫入
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push --clean）

---

## [2.74.1] - 2026-10-02

### Summary
chore: 傳播 version-shift 實作與測試的刪除（某票.7 已於本地移除，某版本 推送時未帶 --clean）

---

## [2.74.0] - 2026-10-02

### Summary
feat: migrate 有子孫的票連帶遷移整個子樹; feat: hooks-test-gate 細化分段計時（四段 + 兩次 load1）; fix: 假時鐘改用 git_utils._sleep 接縫，不再改寫全域 time.sleep (+8 more)

Changes: 2 feat, 4 fix, 3 docs, 1 chore, 1 test

- feat: migrate 有子孫的票連帶遷移整個子樹
- feat: hooks-test-gate 細化分段計時（四段 + 兩次 load1）
- fix: 假時鐘改用 git_utils._sleep 接縫，不再改寫全域 time.sleep
- fix: 提交重試預算改為最少重試次數加只計 sleep 的預算
- fix: ticket requires-python 提高為 >=3.10 並加 3.9 直譯器驗證測試
- fix: 重試日誌不退回 process cwd，測試導向 tmp
- docs: TEST-GPD-003 替換全域 time.sleep 作假時鐘被 subprocess 等待輪詢呼叫
- docs: PC-GPD-029 送訊號前加比對 cwd 與啟動時間
- docs: PC-GPD-029 補 TaskStop 停止背景任務後程序樹仍存活的再現
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）
- test: 更新 migrate 既有斷言為子樹連帶遷移語意

---

## [2.73.0] - 2026-10-01

### Summary
feat: 副本一致性測試與全量收集失敗的 stderr 輸出; feat: testpaths 覆蓋警告 conftest 外掛（hooks 與 ticket 兩包）; feat: hooks-test-gate 每檔分段計時日誌 (+5 more)

Changes: 3 feat, 3 fix, 2 chore

- feat: 副本一致性測試與全量收集失敗的 stderr 輸出
- feat: testpaths 覆蓋警告 conftest 外掛（hooks 與 ticket 兩包）
- feat: hooks-test-gate 每檔分段計時日誌
- fix: migrate 新父已列新 ID 時保留 children 原項形式與順序
- fix: migrate 父票改變時同步舊父/新父 children 並清除根票 parent_id
- fix: hooks-test-gate uv 啟動失敗改判 red 並 deny
- chore: hook-exclude-list 排除 conftest 與 testpaths 覆蓋警告模組
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）

---

## [2.72.0] - 2026-10-01

### Summary
feat: remove ticket version-shift command; feat: reference-transaction 預驗證命中時鎖內不啟動 python; fix: commit_files_isolated 範圍自檢改子集比對 (+4 more)

Changes: 2 feat, 3 fix, 1 chore, 1 test

- feat: remove ticket version-shift command
- feat: reference-transaction 預驗證命中時鎖內不啟動 python
- fix: commit_files_isolated 範圍自檢改子集比對
- fix: add-spawn-request SR 編號只取 Spawn Requests 章節結構化條目
- fix: worklog 進度行改以行層級提交 (ticket 2.44.19)
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）
- test: shim 不命中對照案例移至 e2e 檔，gate 對象檔降至 20 秒內

---

## [2.71.0] - 2026-10-01

### Summary
feat: append_lines 非超集回退支援呼叫端提供的 HEAD 重放插入; feat: migrate 自動提交並補齊結構欄位改寫與曾用 ID 記錄 (某票.2); fix: content guard 分支判定改用提交發生處的根與本次寫入的 ref (+7 more)

Changes: 2 feat, 3 fix, 3 docs, 1 chore, 1 test

- feat: append_lines 非超集回退支援呼叫端提供的 HEAD 重放插入
- feat: migrate 自動提交並補齊結構欄位改寫與曾用 ID 記錄 (某票.2)
- fix: content guard 分支判定改用提交發生處的根與本次寫入的 ref
- fix: complete 的 cascade 與反向 blockedBy 解鎖併入 post-completion commit
- fix: commit_files_isolated 範圍自檢關閉 rename 偵測並拒絕目錄路徑
- docs: agent-dispatch-template 終止後驗證約束句補 ps 確認與等已知 PID
- docs: PC-GPD-029 補 pgrep -f 互相比對的等待迴圈陷阱
- docs: PC-GPD-029 補同日再現五例與孤兒程序
- chore: 回寫 .claude/VERSION 為 某版本（canonical sync-push）
- test: split heavy batched tests out of gate-run content guard test

---

## [2.70.1] - 2026-10-01

### Summary
fix: append-only 檔提交依工作區行序投影 HEAD 各行加本次各行; fix: add-spawned 一併寫反向 source_ticket，與 remove-spawned 對稱; fix: 提交步驟 git 寫入失敗時中止，不再打 tag (+7 more)

Changes: 3 fix, 4 docs, 1 chore, 2 test

- fix: append-only 檔提交依工作區行序投影 HEAD 各行加本次各行
- fix: add-spawned 一併寫反向 source_ticket，與 remove-spawned 對稱
- fix: 提交步驟 git 寫入失敗時中止，不再打 tag
- docs: agent-dispatch-template 新增終止長時間測試後驗證子程序已退出約束句
- docs: PC-GPD-029 代理人終止背景測試後憑記憶回報，子程序仍在執行
- docs: 絆腳索指名偵測承擔者，移除 consumer 實測數字
- docs: 版本生命週期規則落地 canonical #114 方案 1-5
- chore: .claude/VERSION 2.70.0（sync-push：ticket 2.44.11、ref-transaction 守衛 fail-open 與批次化、票庫 lock 的 gitignore 檢查）
- test: git-ref-transaction 兩支 hook 測試以模板 repo 複製取代逐測試建 repo
- test: 暫時鎖測試改以呼叫邊界釋放鎖，消除計時器造成的修正前偽綠

---

## [2.70.0] - 2026-10-01

### Summary
feat: 多票寫入命令 auto-commit 單一提交與失敗可見性（ticket 2.44.11）; feat: gitignore 檢查 hook 推導票庫 lock sentinel 必要項; fix: shim 警告訊息 rc 改 ${rc}（C locale 下全形標點併入變數名），shim-version 3 (+4 more)

Changes: 2 feat, 3 fix, 1 chore, 1 perf

- feat: 多票寫入命令 auto-commit 單一提交與失敗可見性（ticket 2.44.11）
- feat: gitignore 檢查 hook 推導票庫 lock sentinel 必要項
- fix: shim 警告訊息 rc 改 ${rc}（C locale 下全形標點併入變數名），shim-version 3
- fix: reference-transaction shim 僅在 guard 判定阻擋時中止 ref 寫入
- fix: 票庫 lock 涵蓋判定不再把 .claude/ 範圍規則誤判為全域
- chore: .claude/VERSION 2.69.0（sync-push：ticket 2.44.10、doc 1.24.0、ANA children 閘門與規則對齊）
- perf: reference-transaction content guard 批次化 git 子程序

---

## [2.69.0] - 2026-09-30

### Summary
feat: 統一寫入票面 track 子命令的 auto-commit 範圍與失敗可見性; feat: 指向 ANA 的 --parent／blockedBy 提示耦合後果（ticket 2.44.9）; feat: acceptance-gate-hook 辨識 complete --force 旁路 children 並寫稽核紀錄 (+9 more)

Changes: 4 feat, 6 docs, 1 chore, 1 test

- feat: 統一寫入票面 track 子命令的 auto-commit 範圍與失敗可見性
- feat: 指向 ANA 的 --parent／blockedBy 提示耦合後果（ticket 2.44.9）
- feat: acceptance-gate-hook 辨識 complete --force 旁路 children 並寫稽核紀錄
- feat: GRAPH_EDGE_TYPES 新增方向性欄位 direction（doc 1.24.0）
- docs: 兄弟票同檔排序以派發排程處理、不寫 blockedBy（parallel-dispatch 4.35.0、ARCH-017 1.2.0）
- docs: TEST-GPD-002 契約守衛斷言常數等於其值，而非驗證使用該常數的行為
- docs: 對齊 ticket 參考文件、PC-091 與代理人指引的 ANA 落地與 --force 行為
- docs: 審查建議項：--source-ticket 限定語、術語統一、版本行格式
- docs: execution-discovery-rules 5 step 閉環對齊 PC-091（驗證子任務用 --parent）
- docs: 規則文字對齊 PC-091，ANA 落地用 --parent，補 blockedBy 耦合與 --force 條件
- chore: .claude/VERSION 2.68.0（sync-push：ticket 2.44.8、merge／wipe 守衛與共用解析器括號修正）
- test: fixture repo 比照真實 consumer gitignore hook-logs（修 session 環境依存的工作區乾淨斷言）

---

## [2.68.0] - 2026-09-30

### Summary
feat: merge-staged-index-guard PreToolUse(Bash) 守衛; fix: track 子命令未給 --version 時從 ID 位置參數解析版本; fix: 共用 index 同步認得己方歷史版本，update-index 不設 timeout (+12 more)

Changes: 1 feat, 12 fix, 1 docs, 1 chore

- feat: merge-staged-index-guard PreToolUse(Bash) 守衛
- fix: track 子命令未給 --version 時從 ID 位置參數解析版本
- fix: 共用 index 同步認得己方歷史版本，update-index 不設 timeout
- fix: hook 端消費點視 exit 75 為動作已完成、僅提交失敗
- fix: 共用 index 同步讀當下 HEAD + 寫入命令 auto-commit 失敗可見
- fix: git_command_parse 子 shell 括號盲點
- fix: 主題推導 S2 接受清單形態的 where_files（ticket 2.44.5）
- fix: ticket create 自動提交失敗不再靜默（ticket 2.44.6）
- fix: set-where/add-spawn-request --files 可重複給；expand_list_arg 移至 lib/list_args
- fix: workspace-wipe-guard cd 作用域洩漏與括號黏著偵測盲點
- fix: merge-staged-index-guard 放行可快轉的 merge
- fix: ticket create 的 --blocked-by/--related-to/--where 可重複給且相容逗號分隔
- fix: workspace-wipe-guard 先解析 git 命令目標 repo，非主 repo 放行
- docs: CHANGELOG 2.44.7 補 hook 端 exit 75 消費點
- chore: .claude/VERSION 2.67.0（sync-push：component-contract-design 3.13.1 空節點分流）

---

## [2.67.0] - 2026-09-30

### Summary
feat: component-contract-design 3.13.1 空節點依位置分流; chore: .claude/VERSION 2.66.1（sync-push：schema 邊型正向基數 doc 1.23.0、建票可攜閘門 ticket 2.44.3）

Changes: 1 feat, 1 chore

- feat: component-contract-design 3.13.1 空節點依位置分流
- chore: .claude/VERSION 2.66.1（sync-push：schema 邊型正向基數 doc 1.23.0、建票可攜閘門 ticket 2.44.3）

---

## [2.66.1] - 2026-09-30

### Summary
fix: 可攜問題閘門改以 sync-push 推送範圍判定，private skill 不再誤判; fix: tracking_schema.json 產生版本維持 2.60.13（用戶裁決）; chore: .claude/VERSION 2.66.0（sync-push：session-start-issue-check 並行、ticket 2.44.2、派發骨架票面規則）

Changes: 2 fix, 1 chore

- fix: 可攜問題閘門改以 sync-push 推送範圍判定，private skill 不再誤判
- fix: tracking_schema.json 產生版本維持 2.60.13（用戶裁決）
- chore: .claude/VERSION 2.66.0（sync-push：session-start-issue-check 並行、ticket 2.44.2、派發骨架票面規則）

---

## [2.66.0] - 2026-09-30

### Summary
fix: worktree 派發骨架收尾只提交產品檔，track commit 拒絕 worktree 內提交票面; fix: create 的 auto-commit 併入 --parent children 回填與 --new-topic registry 行; fix: ticket create 的 auto-commit 連同主題行與來源票回填進同一隔離索引提交 (+3 more)

Changes: 3 fix, 1 docs, 1 chore, 1 perf

- fix: worktree 派發骨架收尾只提交產品檔，track commit 拒絕 worktree 內提交票面
- fix: create 的 auto-commit 併入 --parent children 回填與 --new-topic registry 行
- fix: ticket create 的 auto-commit 連同主題行與來源票回填進同一隔離索引提交
- docs: 更新 _collect_registry_hits docstring 為並行與略過已關閉
- chore: .claude/VERSION 2.65.0（sync-push：hooks-test-gate 未驗證檔放行、hook timeout 秒數校正、component-contract-design 3.13.0）
- perf: session-start-issue-check 並行 check 並略過已關閉 issue

---

## [2.65.0] - 2026-09-30

### Summary
feat: component-contract-design 3.13.0 原生佈局掃描判準改寫; fix: hook timeout 下限由 10 秒改為 30 秒; fix: hook timeout 毫秒誤用校正為秒並加回歸守衛 (+3 more)

Changes: 1 feat, 4 fix, 1 chore

- feat: component-contract-design 3.13.0 原生佈局掃描判準改寫
- fix: hook timeout 下限由 10 秒改為 30 秒
- fix: hook timeout 毫秒誤用校正為秒並加回歸守衛
- fix: 依 Layer 2 審查修正原生佈局判準兩項阻擋
- fix: hooks-test-gate 預算耗盡時未執行檔改為放行並附可見提醒
- chore: .claude/VERSION 2.64.2（sync-push：hooks-test-gate 逐檔計時，某票）

---

## [2.64.2] - 2026-09-30

### Summary
fix: hooks-test-gate 改逐檔執行 + 總預算 + 明示平台 timeout; chore: .claude/VERSION 2.64.1；某版本 notes 記發版時待驗證項與 version-release 推送條件

Changes: 1 fix, 1 chore

- fix: hooks-test-gate 改逐檔執行 + 總預算 + 明示平台 timeout
- chore: .claude/VERSION 2.64.1；某版本 notes 記發版時待驗證項與 version-release 推送條件

---

## [2.64.1] - 2026-09-30

### Summary
fix: commit_content_guards 放行純版本號變動，finish 整合測試裝 reference-transaction hook; chore: worktree 1.5.1（Guard A 內容取代出口、quotepath 收斂；補版號供發佈庫推送）; chore: .claude/VERSION 2.64.0（sync-push：某版本 框架修正）

Changes: 1 fix, 2 chore

- fix: commit_content_guards 放行純版本號變動，finish 整合測試裝 reference-transaction hook
- chore: worktree 1.5.1（Guard A 內容取代出口、quotepath 收斂；補版號供發佈庫推送）
- chore: .claude/VERSION 2.64.0（sync-push：某版本 框架修正）

---

## [2.64.0] - 2026-09-30

### Summary
refactor: 抽出 parse_name_status_z 至 lib/git_utils，三支守衛共用; fix: Guard A 放行 patch 等價分支，阻擋訊息補顯式丟棄出口; fix: staleness 測試主 repo 狀態守衛只比對 doc skill 目錄 (+16 more)

Changes: 1 refactor, 15 fix, 1 docs, 1 chore, 1 test

- refactor: 抽出 parse_name_status_z 至 lib/git_utils，三支守衛共用
- fix: Guard A 放行 patch 等價分支，阻擋訊息補顯式丟棄出口
- fix: staleness 測試主 repo 狀態守衛只比對 doc skill 目錄
- fix: lib 測試 mock 改 NUL 分隔，測試入口涵蓋 lib/tests
- fix: finish 啟用提交納入 bump 的版本檔
- fix: protected-branch-guard 訊息改 worktree add，解析合併短旗標與 2>&1 切分
- fix: check 依前移清單切換建議，release 遇前移清單拒絕
- fix: 五支 hook 讀取 git 路徑清單改 -z 並補 E2
- fix: git 路徑清單讀取改 -z，修復 CJK 檔名 quotepath 跳脫 (某票.2)
- fix: 提交守衛的 staged 路徑清單讀取改 -z
- fix: skill-sync uv.lock 自身版號對齊 1.24.3
- fix: 共用讀取層加 core.quotepath=false 與 -z 解析 CJK 路徑
- fix: scripts 與其他 skill 讀取 git 路徑清單改 -z
- fix: bare-commit-guard 宣告範圍改讀票面現行 where.files
- fix: spec 識別只讀 frontmatter 區塊並限 SPEC-NNN 形式
- fix: check_domain_coverage FR 比對鍵改為 spec 識別加 FR 編號
- docs: PC-BAL-004 補「驗收條文內嵌未查證環境前提」形態
- chore: .claude/VERSION 2.63.3（sync-push：component-contract-design 3.12.0）
- test: staleness guard 整合測試改在 tmp repo 執行

---

## [2.63.3] - 2026-09-29

### Summary
docs: component-contract-design 最小尺寸須含元件自身內距（3.12.0）; chore: .claude/VERSION 2.63.2（sync-push：doc 1.22.7）

Changes: 1 docs, 1 chore

- docs: component-contract-design 最小尺寸須含元件自身內距（3.12.0）
- chore: .claude/VERSION 2.63.2（sync-push：doc 1.22.7）

---

## [2.63.2] - 2026-09-29

### Summary
chore: doc 1.22.7（子票 id_pattern 本地變更轉為正式版號，供發佈庫推送）; chore: .claude/VERSION 2.63.1（sync-push：component-contract-design 3.11.0）

Changes: 2 chore

- chore: doc 1.22.7（子票 id_pattern 本地變更轉為正式版號，供發佈庫推送）
- chore: .claude/VERSION 2.63.1（sync-push：component-contract-design 3.11.0）

---

## [2.63.1] - 2026-09-29

### Summary
docs: component-contract-design 值對映四形與上色判準（3.11.0）; docs: component-contract-design 新增既有變體欄的差異判別（3.10.0）; chore: .claude/VERSION 2.63.0（sync-push：派發位置判準與 worktree 強制修正）

Changes: 2 docs, 1 chore

- docs: component-contract-design 值對映四形與上色判準（3.11.0）
- docs: component-contract-design 新增既有變體欄的差異判別（3.10.0）
- chore: .claude/VERSION 2.63.0（sync-push：派發位置判準與 worktree 強制修正）

---

## [2.63.0] - 2026-09-29

### Summary
feat: dispatch 骨架依 isolation 分流收尾句，review 首行宣告 readonly; fix: 拆除審查關鍵字豁免，審查派發只認 Dispatch-Mode: readonly 首行; fix: 清除 branch-status-reminder 與 guardian SKILL 的主工作樹切分支指引 (+4 more)

Changes: 1 feat, 3 fix, 1 docs, 1 chore, 1 other

- feat: dispatch 骨架依 isolation 分流收尾句，review 首行宣告 readonly
- fix: 拆除審查關鍵字豁免，審查派發只認 Dispatch-Mode: readonly 首行
- fix: 清除 branch-status-reminder 與 guardian SKILL 的主工作樹切分支指引
- fix: branch-verify-hook deny 訊息角色分流，移除 checkout -b
- docs: 新增派發位置判準表與禁止共用主工作樹切分支條款
- chore: .claude/VERSION 2.62.1（sync-push：compositional-writing 1.38.1、multi-round-review 2.24.0）
- other: x

---

## [2.62.1] - 2026-09-29

### Summary
chore: skill-sync pull compositional-writing 1.38.1、multi-round-review 2.24.0; chore: .claude/VERSION 2.62.0（sync-push：ticket 跨版本關聯與 auto-commit 修正、doc 子票 id_pattern、TEST-GPD-001）

Changes: 2 chore

- chore: skill-sync pull compositional-writing 1.38.1、multi-round-review 2.24.0
- chore: .claude/VERSION 2.62.0（sync-push：ticket 跨版本關聯與 auto-commit 修正、doc 子票 id_pattern、TEST-GPD-001）

---

## [2.62.0] - 2026-09-29

### Summary
feat: blocker 解除判定與 complete 反向解鎖支援跨版本 blocker; fix: 跨版本 blocker 解析失敗時輸出 warning; fix: 關聯寫入端以被引用 ID 自身版本驗證存在性 (+6 more)

Changes: 1 feat, 4 fix, 1 docs, 1 chore, 2 other

- feat: blocker 解除判定與 complete 反向解鎖支援跨版本 blocker
- fix: 跨版本 blocker 解析失敗時輸出 warning
- fix: 關聯寫入端以被引用 ID 自身版本驗證存在性
- fix: complete auto-commit 僅在工作日誌本次寫入時列入提交範圍
- fix: Ticket id_pattern 接受子票 ID，重產內嵌型別表與 IT-2 凍結測資
- docs: TEST-GPD-001 同 bundle id 多份 .app 污染實機觀測
- chore: .claude/VERSION 2.61.1（sync-push：compositional-writing 1.34.1、multi-round-review 2.23.1）
- other: fix 某票 track commit 允許提交票自身 md
- other: fix 某票 acceptance_auditor 以衍生票自身版本載入 spawned

---

## [2.61.1] - 2026-09-25

### Summary
chore: skill-sync pull compositional-writing 1.34.1、multi-round-review 2.23.1; chore: .claude/VERSION 2.61.0（sync-push：tracking_schema 完整性集合與 carrier 路徑模式、PC-BAL-040）

Changes: 2 chore

- chore: skill-sync pull compositional-writing 1.34.1、multi-round-review 2.23.1
- chore: .claude/VERSION 2.61.0（sync-push：tracking_schema 完整性集合與 carrier 路徑模式、PC-BAL-040）

---

## [2.61.0] - 2026-09-25

### Summary
feat: 節點型別新增機器可比對的 carrier 路徑模式與具體度; feat: 圖譜 schema 完整性集合 JSON 匯出（補齊 schema.py）; feat: 圖譜 schema 完整性集合改為欄位必存在值可空語意 (+5 more)

Changes: 3 feat, 2 fix, 1 docs, 1 chore, 1 test

- feat: 節點型別新增機器可比對的 carrier 路徑模式與具體度
- feat: 圖譜 schema 完整性集合 JSON 匯出（補齊 schema.py）
- feat: 圖譜 schema 完整性集合改為欄位必存在值可空語意
- fix: carrier 具體度改回二層，打平回報歧義而非悄悄消解
- fix: EVT 值非空附加規則覆核修正（行為退化）
- docs: PC-BAL-040 補定義檔消費端變體與 worktree 派發邊界
- chore: VERSION 2.60.13（sync-push 技能庫 pull 九個 skill）
- test: EVT 值非空附加規則正向對照測試 + CHANGELOG 記錄

---

## [2.60.13] - 2026-09-24

### Summary
技能庫 pull 九個 skill：compositional-writing 1.33.0、multi-round-review 2.21.0、skill-sync 1.24.2、tdd 2.12.1 等

---

## [2.60.12] - 2026-09-24

### Summary
ticket 2.42.0 migrate 碰撞改號；version-release 2.7.0 finish dry-run 碰撞 FAIL

---

## [2.60.11] - 2026-09-24

### Summary
方法論：零交付容器結案路徑（不打 tag）、入口判定表加列

---

## [2.60.10] - 2026-09-24

### Summary
方法論：落差清單查核範圍、待形式化條款不計入已發布條款

---

## [2.60.9] - 2026-09-24

### Summary
方法論：patch 發版前移目標分有／無開放後繼兩種情況；runbook 入口 B 第 3 步同步

---

## [2.60.8] - 2026-09-24

### Summary
version-release 2.6.0 溢出目標補開放後繼分支；方法論 patch 收斂承諾雙向與落差清單五欄

---

## [2.60.7] - 2026-09-24

### Summary
runbook 入口 B 第 1 步：唯讀 ANA 產出 patch 契約三成分；第 2 步 patch 的第一問

---

## [2.60.6] - 2026-09-24

### Summary
方法論：patch 契約形態（不變式＋收斂承諾＋缺陷修復）、三問對 patch 的第一問、runbook 契約審查產出、登記規則 notes

---

## [2.60.5] - 2026-09-24

### Summary
runbook 修正：入口 A 契約來源涵蓋 patch 的版本條目 notes；patch 收件窗口為自身凍結前，minor 發布不關閉

---

## [2.60.4] - 2026-09-23

### Summary
版本弧線固化：方法論〈執行 runbook〉、version-progression 4.3.0 版本登記規則、parallel-dispatch 4.33.0 PM 側合入與驗收三軸

---

## [2.60.3] - 2026-09-23

### Summary
某版本 發版後守衛補強與版本結構：溢出優先開放後繼（ticket 2.41）、finish 收尾差集提交／check 凍結前置／啟用冪等化（version-release 2.3–2.5）、版本範圍收斂方法論、version-progression 三層判準、PC-121 superseded

---

## [2.60.2] - 2026-09-23

### Summary
scope 凍結模型：版本歸屬／收件資格／執行資格三軸解耦——version-progression 衍生問題歸屬改為 scope 分流並新增版本生命週期段、PC-121 superseded、七處回聲同步；ticket CLI 2.40.1（凍結閘門、planned 收票、scope_blocker、set-scope-blocker）與 version-release 2.2（check 以 blocker 阻擋、finish 前移）

---

## [2.60.1] - 2026-09-18

### Summary
清理十個本地已刪除的孤兒檔（hook-completeness 四份、component-contract-design references 六份）

---

## [2.60.0] - 2026-09-18

### Summary
feat: FlowStep 新增必填欄位 traverses（某票）; feat: ack-based todo delta 推送，SessionStart 零 gh 呼叫; feat: init/add 自行推導 owner，消滅漏填模式 (+298 more)

Changes: 7 feat, 1 refactor, 25 fix, 257 docs, 8 chore, 2 test, 1 other

- feat: FlowStep 新增必填欄位 traverses（某票）
- feat: ack-based todo delta 推送，SessionStart 零 gh 呼叫
- feat: init/add 自行推導 owner，消滅漏填模式
- feat: 錨定 owner 驗證器前綴並收窄尾碼，同步三處範例文字
- feat: spec validate Layer 1 新增事件流標定機械檢核
- feat: rule8 守衛新增專案檔案路徑偵測軌（WARNING-only）
- feat: worktree 派發 prompt 含 track complete 時提示改用 finish
- refactor: 外移 SKILL.md 使全檔低於 5000 tokens 門檻
- fix: 2.11 拉出獨立為第 7 項「同一圖形只承載一個語意」
- fix: 修正六項判準第 2 項渲染、2.8(2) 讀歪、2.11 部分處置
- fix: 修 b3 判定 9 處條文讀歪點，升 patch 版 6.6.15
- fix: 移除 dart-style-guardian-hook 原生元件建議的他專案殘留
- fix: 修正過度刪除，逐字還原/外移兩處被誤刪內容
- fix: 校準 dart-style-guardian 的 token 類別名與實際程式碼一致
- fix: 補齊 7 處範例藏判準的條文缺口（C12/W1/W39-W41/W43/W44）
- fix: 落檔 W13 測試點粒度用戶裁決，DOC-1 稽核全數完成
- fix: 落檔 WRAP 評估結論——元件庫範本 11 項條文缺口修補
- fix: 補齊元件庫範本 slot 契約 C7 條文缺口 + 修正 W14 範例判準
- fix: test_uc_registry uc05/06/08_09 改用 tmp_path 自建測資
- fix: CHANGELOG 兩處禁用詞「數據」改為「量測結果」
- fix: 對齊 hook-logs 日誌根目錄與 ticket 狀態根目錄
- fix: add／init 整塊處理手寫索引，不再遺留孤兒標題
- fix: --no-topic 以哨兵短路 S1/S2 自動推導
- fix: ref 鎖重試條件與鎖齡判讀
- fix: add-acceptance 補 help 說明並剝除誤帶入的核取方塊前綴
- fix: 還原 event catalog 到達類別與級別欄（被過期 index 快照回滾）
- fix: create 一律回報本次存入的驗收條數與逐條內容（part 2/2）
- fix: create 一律回報本次存入的驗收條數與逐條內容（part 1/2）
- fix: set-acceptance --add/--edit 剝除誤帶的核取方塊前綴
- fix: hook 完整性檢查改為陳述量測結果而非結論（2/2：移除舊檔）
- fix: hook 完整性檢查改為陳述量測結果而非結論（1/2：新增與修改）
- fix: dispatch-validate 規則 4 補樣板佔位符偵測
- fix: branch-verify 豁免合併 commit，消解與框架建議指令的互斥並補殘局提醒
- docs: doc 前置閘門四項條文缺陷修正（tdd 2.10.9）
- docs: 修正〈判定不拆分 Module〉五項條文缺陷
- docs: foundation-design 6.7.0 — 待定列改為前半不可獨立取用
- docs: 新增 PC-GPD-028 壓縮後接手在飛代理人並污染共用器材
- docs: Step 1 規格層兩項與條文層一項
- docs: Step 1 刪除 7.2(3-2)② 的二分推理禁令句
- docs: Step 1 改 7.2(3-2)② 乙寫法的比對與合成規則
- docs: 射程判定表第二列管轄欄與依據欄補指涉與拆分註記
- docs: 批次改文 十五張來源票的條文缺陷一次落地
- docs: 新增 DOC-GPD-010 與 README 索引同步
- docs: 8.2(3)⑤ 指名句改「哪一語句」，切斷題庫通用結尾的字面通路
- docs: 8.2(3)⑤ 第一句改為指名條文句，堵住項名列入即算支持
- docs: 8.2(2) 段首增列前置關、刪 8.2(3) 排除句
- docs: 8.2(3) 引言增列符合 8.2(4) 文字的排除句
- docs: 7.2 圖形同一性換軸為兩步判定
- docs: 界定句補射程限制，不外溢至第 7 項
- docs: 8.2(3) 增列四款內涵界定與預設值款
- docs: 射程判定表第五列管轄欄改為條件—值兩分支
- docs: 7.2 語意判定改判定步驟並併入射程句
- docs: 2.2 比較對象結論下推為欄位，刪 2.2(3)
- docs: 8.2(2)(3)(4)/8.5(1)(2) 改寫為兩側封閉描述
- docs: 建立 project-analysis skill，宣告非本框架專案模式一次
- docs: 建立協作專案外接資料夾規格與盤點工作項表範本
- docs: 7.2 補語意同一一般性判準與不傳遞句
- docs: 新增規則 2.6 協作射程條文
- docs: 8.2(2) 換色正面定義＋2.8(1) 動作列來源＋版面齊平
- docs: 補 tdd 條件 2 正向出口排他句
- docs: 補驗證句受詞＋辨識法反向指引＋計數單位句射程＋第五列誰不得管
- docs: tdd 條件 2 補回程指標＋分支 (1) 內嵌門檻重比
- docs: 兜底句升格射程判定表第五列 + 內容角色計數單位與判定順序
- docs: 落地 ux 第 2/7 項射程補寫（乙-3 B 窄版、乙-4 含解除）
- docs: 條件 2 三分支前提內嵌＋正向出口＋射程句效力邊界
- docs: 8.2(2) 換色主問法 + 8.2(3) 明度排除與回指 8.1(1)
- docs: 落地 ux 八項判準甲類 7 處補句
- docs: 補 tdd 條件 2 射程限定與判定順序，doc-handoff 前置閘門射程綁回產物
- docs: 修 doc b6 重測讀歪點三處（DOC-02b/DOC-04b/方法論第四列）
- docs: foundation-design 補路由——照預設列的權威預設產物出處指向維度與產物表欄名
- docs: 落檔顏色不作為唯一區分依據判準（第 8 項）
- docs: 落檔內距與鄰件間距的分界條文（DOC-19a）
- docs: 修 doc 第 5 批 b5 讀歪點（7/8 題落檔，DOC-19a 轉草稿）
- docs: FD-17a 補正向句，待建部分權威預設成立時填照預設；待定射程限定為未能判定
- docs: 落檔八則新判準草稿（風險3/5/6/8/10/11/13/14）
- docs: 依 某票.1 建議改文與用戶裁示落檔 04a/06a/08b
- docs: 修 FD-17a／FD-10b 條文讀歪點，升版 6.6.22
- docs: 落檔剩餘四則讀歪點（用戶裁示定案）
- docs: UX-09a 判準第 2 項改編號結構落檔
- docs: 修條文 某票 tdd-1 六題讀歪點（01b/05a/05b/07a/11a/14b）
- docs: doc skill 補依據 18 項出題附記（4 落檔+3 已有依據+9 草稿轉 NeedsContext）
- docs: 修 foundation-design FD-05b/FD-10c 條文讀歪點
- docs: 修 tdd Q8/Q10 讀歪點，餘四題轉草稿
- docs: 落檔 某票.1 WRAP 裁定改文（TDD-21b/29b）
- docs: 落檔判準2(a)明顯非按鈕形態最終定義
- docs: 補依據 tdd 第 4 批出題標記 7 項
- docs: foundation-design 增列句引文改為所指節原句（6.6.20）
- docs: 修 FD-21b/FD-22a 兩處條文讀歪點
- docs: FD-10b 正向定義該版票範圍、FD-14b 拆兩分支括注為順序句
- docs: 補齊類型 8 與確定性斷言基礎形態兩軸關係
- docs: FD-05b/FD-13a 最小處置 + 事件流無理由句改指條文
- docs: 修六項判準第2項讀歪點（UX-09a）
- docs: WRAP 複核落檔 FD-20a/FD-20b（事件流仲裁判準線改為請求來源競爭）
- docs: 修 IME 安全清單非 secret 規則表前段無結果的讀歪點
- docs: 補 foundation-design/test-assertion-design 三則依據
- docs: 修 ux-design-evaluation b2x 重跑 9 題讀歪點
- docs: i18n 錯誤碼交界指涉改為指名節段（dart-style-guardian 1.12.1）
- docs: 補 ux-design-evaluation 依據只在範例內與條文風險
- docs: ux-design-evaluation 升版 1.11.2 -> 1.11.3
- docs: step-1 情況二補「提及實作檔不據以判 C」（component-contract-design 3.9.10）
- docs: 補 version-bootstrap 去重原則射程說明
- docs: 修正 step-2-path-a 路由錨點（component-contract-design 3.9.9）
- docs: 落檔階段二三則新判準（F-02/F-05/F-18）與移除 appendix 正例一無依據子句
- docs: 落檔 F-16/F-18 條文與範例衝突改文
- docs: 落檔 F-28 何時可選靜默判準（PM 裁定）
- docs: 補寫 version-bootstrap 第 1 批探針條文問題 P1~P3
- docs: 補齊 component-contract-design F-01/F-06/F-05半/F-08 部分依據與 某票 P4
- docs: 補齊 skill-design-guide F-40、F-41 部分依據
- docs: tdd 補漏列範例部分依據 F-25/26/31/34/36/37
- docs: 補錯誤碼與使用者可見錯誤訊息交界（某票）
- docs: 縮減範例至條文可支撐範圍（A-21，階段 2）
- docs: 範例五改以 where.files 交集判定合併
- docs: 收斂 GREEN 票粒度「共用狀態→合併」判準（階段 2）
- docs: 落檔 ux-design-evaluation 階段 2 剩餘 11 則 + E-09 退出路徑格式
- docs: 落檔階段 2 WRAP 評估五則（C-01b/C-09b/C-13c/C-15/C-11a）
- docs: tdd 補 D-12a/D-12b 條文依據並修正 SR-1（某票 盤點）
- docs: 落檔 component-contract-design 巢狀容器/遷移票拆票判準並同步 E-07 內容角色定義
- docs: test-assertion-design 補 D-24b 條文依據（某票 盤點）
- docs: 落檔 doc skill 階段 2 六項判定（某票 階段 2 裁決）
- docs: 補範例查無/部分覆蓋判定的條文依據（13 項落檔）
- docs: 補 GREEN 粒度/並行安全/地基波依賴/存在判準的條文依據
- docs: 補階段 1 條文路由（B-03a/B-07/B-22）
- docs: 補齊元件庫規格範本 4 處範例依據只在範例內的缺口
- docs: 補 tdd skill 範例依據只在範例內的判定條文
- docs: CHANGELOG 記錄 1.21.0 兩項處置
- docs: 補退出路徑判準的跨 skill 路由（A-17b）
- docs: skill-design-guide 版號同步至 1.21.0
- docs: O3 修法——判定詞分裁決詞／判準詞，解規則自相衝突
- docs: 依 PM WRAP 裁決補判準，消除三處推導無條文依據句
- docs: 發布前檢查清單改用新表欄名（SR-1）
- docs: 改寫 chained-examples 驗證段機械檢查表頭與規則
- docs: 查證三處推導無條文依據句標註，皆判定需新判準
- docs: 依 PM 收尾裁決刪除不合格問句並標註缺引導
- docs: 第二輪修正 foundation-design 範例驗證段（非撰寫者複核 4/7）
- docs: 依修補輪數上限刪除兩則複核仍不合格的驗證問句
- docs: 修補 dart-style-guardian i18n Q2 框架格式名並確認 color Q1 依據句已補齊
- docs: 修補 foundation-design 範例驗證段依據句可溯性不合格列
- docs: 補寫 UI 一詞與 version-bootstrap 的分工銜接點
- docs: CHANGELOG 1.18.0
- docs: 驗證段依據句可溯性改逐問句逐字引文表
- docs: 補條文各維度要防的失效（權威出處）
- docs: 純搬移降低 version-bootstrap SKILL.md 體量至 5000 tokens 以下
- docs: 統一 foundation-design「無可用判準」與「無可用部分」用詞
- docs: step-rationale 同步 UI 類判別改為通道判定
- docs: Step 2 UI 類判別改採呈現通道三分
- docs: 修正兩則三段鏈式範例的驗證段依據句缺口
- docs: typography 取整表比照 spacing 方案 D 按值來源分流
- docs: CHANGELOG 同步 6.6.1（某票 F8 缺引導補文字）
- docs: 補盤點票驗收條件與完成定義（缺引導 F8）
- docs: 依 G26 裁決改寫 spacing Non-Standard Values 為按值來源分流
- docs: 修正 component-contract-design addresses.md 執法工具地址列失實歸屬
- docs: 補 version-shift-sop.md 契約檔案界定（B9，鎖定點三問）
- docs: 修補 dart-style-guardian 缺範例、範例改寫與刪除他專案殘留
- docs: 補齊 foundation-design 缺範例並改寫 examples（某票.7 範圍）
- docs: 修正 component-contract-design SKILL.md 交界表原生元件直用失實歸屬
- docs: 外移 version-bootstrap SKILL.md 超標節解消 L2 門檻
- docs: 修補缺引導 G21-G25/G27 與交界失實歸屬
- docs: v02-walkthrough 全篇重寫 + 六則缺範例補全（某票.6）
- docs: 補六處缺引導並解除循環互指（G34-G39）
- docs: 落檔 G42/B10 WRAP 定稿——契約鎖定點確認
- docs: 落地 C04/C07 裁決，完成四項原文矛盾統一
- docs: 落地 C08/C09 矛盾修法（獨立評估者 WRAP 定稿，修改後採用）
- docs: 補 Step 2.6/Step 3/version-shift-sop 缺引導（G40-G41 + B11）
- docs: 修補原文矛盾 C05/C06，C04/C07 轉交裁決
- docs: CHANGELOG 1.6.1 版本紀錄
- docs: 修補 C10/X3/X4 原文矛盾與計數過期
- docs: 修正 X1/X2 文字不一致，補齊 C08/C09 矛盾裁決草稿
- docs: 補未提及控制項不渲染、讀不到程式碼起點待決、不經服務四結局三項缺引導
- docs: 補畫面票格位編號/覆蓋層/疊加態/非狀態進入情境寫法
- docs: 依 WRAP 評估與用戶裁決落檔 C10/W37/W38
- docs: 落檔 某票.33 第 2 階段 12 則缺條文（WRAP 定稿）
- docs: 補三處缺引導判準（總是/有時集合定義、歸併代表值禁止形式、第2問可見狀態轉換範圍）
- docs: 修補 C2/C6 範例藏判準，草稿 12 項缺條文待簽核
- docs: 修補 C11 範例自身矛盾；C10/W37/W38 草稿待簽核
- docs: 新增 PC-GPD-027 範例驗證段藏判準案例
- docs: chained-examples 補驗證段依據句可溯性機械檢查
- docs: 補齊識別信號欄為判準與同時命中並行處置規則
- docs: 移除三處路由描述中寫死的「五層」
- docs: 修正三張重切票造成的四處跨檔過期引用
- docs: 重切 tdd doc-handoff/test-object-catalogue 依讀者任務拆檔並外移版本紀錄
- docs: 依讀者任務重切 interaction-feedback 與 screen-state-matrix
- docs: 依讀者任務重切 step-2/step-3
- docs: 補充拆分指引——補範例後超標依讀者任務重切，不壓縮範例
- docs: 補齊 component-contract-design 剩餘缺口並對帳位置表
- docs: 補齊 component-contract-design step-2/3 缺範例位置
- docs: 補齊 ux-design-evaluation 缺範例與既有範例改寫
- docs: 新增派發裁示不留未定義行為規則與 error-pattern
- docs: ux-design-evaluation 補 UC 步驟對應檢查與選取類前置呈現規則
- docs: 補齊 tdd 的 spec/UC 轉測試缺範例與既有範例改寫
- docs: 補齊 G01-G09/路徑A組合優先/互動反應表未分組/框架層結構缺引導
- docs: 補齊六則缺引導 G28-G33
- docs: 補齊缺範例與元件執行期行為驗證範例
- docs: 元件庫規格範本補 24 個缺範例位置的三段鏈式範例
- docs: 補齊 G14/G15 缺引導（類型 3 二選一判準、功能正確性預期值出處）
- docs: 修補 ux-design-evaluation 四則原文矛盾（C01/C02/C03/C12）
- docs: 修補三問/分族矛盾與 rules 層過期描述
- docs: 補齊 tdd 的 spec/UC 轉測試四處缺引導（G10-G13）
- docs: 元件庫規格範本補齊 G16-G20 缺引導並技術中立化佔位文字
- docs: chained-examples 補語言專屬 skill 程式碼對照例外條款
- docs: PC-GPD-025 以參考答案對照量測文件時猜中被計為非缺口
- docs: ASCII 線框形態補組合樹記法
- docs: 檢驗問句範例的退出路徑改以層級表述
- docs: PM 驗收追修 chained-examples 兩處殘留
- docs: 修正 chained-examples 規格的五項 PM 審查發現
- docs: 定義三段鏈式範例規格與何處需要範例判準
- docs: 補全地基波權威的路徑，與同檔其他引用一致
- docs: 三份新 reference、四份 CHANGELOG、baseline 同步與票面記錄
- docs: 依探針判定重整相鄰四 skill 的正文路由與交界
- docs: skill-design-guide 第五輪複驗與處置（1.12.4）
- docs: README 索引補 PC-GPD-024 一列
- docs: 新增 PC-GPD-024 變更記錄照計畫寫而非照 diff 寫
- docs: skill-design-guide 第四輪複驗與處置（1.12.3）
- docs: skill-design-guide 第三輪複驗與處置（1.12.2）
- docs: skill-design-guide 1.12.0 複驗與處置（1.12.1）
- docs: skill-design-guide 補正文與 references 分工、超標診斷、探針審查（1.12.0）
- docs: 落地 某票 改進設計至條文與引導層
- docs: 第三輪探針的三項門檻判定與處置（3.0.2）
- docs: 新增 DOC-GPD-009 對歧義加警告而非改結構
- docs: README 索引補 DOC-GPD-009 一列
- docs: 依複驗批次修正 component-contract-design（3.0.1）
- docs: 重切 component-contract-design 為依步驟有序的結構並重寫內文
- docs: 落地 framework-issue 修法時點分離條文 + 規則5接縫
- docs: PC-134 補變體——診斷已在 context 裡仍複製該形態
- docs: 新增 PC-GPD-023 共用計數器識別符的前向引用競態
- docs: Layer 2 審查追修，五項皆為規則正本違反自身條文
- docs: 追溯矩陣與測試對象目錄補互指路由與界線說明
- docs: 新增 reference-stability-rules 規則 11（行號不作為引用定位符）
- docs: 新增測試鑑別力規則 E1/E2（明示旗標對照測試、守衛正向對照輸入）
- docs: PC-GPD-022 由待驗證假說升為 git worktree 形態已確立
- docs: 新增 PC-GPD-021 與 PC-GPD-022
- docs: 新增 PC-GPD-020 明示與預設不可區分
- docs: 併入並行 session 的三點 delta 與第四個實例
- docs: 撤回，與並行 session 的 PC-GPD-019 為同一教訓且後者較完整
- docs: 新增 PC-GPD-019 形狀相符終止查證
- docs: 新增「鄰近性被當成已查證的關係」
- docs: 檢查清單過濾方向條目拆為唯讀與寫入兩列
- docs: 修正「與成功回音逐字相同」並補 Action 第 0 項讀 exit code
- docs: 補第四例——截斷點與他方宣稱吻合時子集升級為偽佐證
- docs: 新增 PC-GPD-016 與 PC-GPD-017，來自多輪審查本身的兩則形態
- docs: methodology-index 的方法論列同步七個版本的新增內容
- docs: 收尾通讀修正——相鄰兩節起首同骨、執行步驟補旁路確認
- docs: Round 3 outbound 與個案實跑第二批——站內撞義與兩則危險
- docs: Round 3 個案實跑修正——四個停頓點指向同一形態
- docs: Round 3 steelman 修正——七項替代結構有五項被反證
- docs: Round 3 誤用梯度修正——抽出登記與判斷性驗收兩條共用原則
- docs: skill CHANGELOG 補 1.2.0 條目，與 frontmatter 版本對齊
- docs: Round 2 cadence 與題目範圍修正——錯引通道列、節範圍、覆蓋缺口
- docs: Round 2 冷讀修正——反向路由、批次內類別、推回與卸載的區別
- docs: Round 2 修正的落點目的地——補齊缺格
- docs: 多輪審查 Round 2 修正——語域對齊、執行者歸屬、三則自造漂移
- docs: Round 1 修正的周邊檔——反向路由補位與版本雙住址對齊
- docs: 多輪審查 Round 1 修正——數字閾值補推導、搶佔形態涵蓋五種通道
- docs: 補 spec CHANGELOG 1.8.0 條目（與 SKILL.md frontmatter 版本對齊）
- docs: 驗收補正——async-queue 路由句補 skill 名、SKILL.md 範本數與表列對齊
- docs: 補 CHANGELOG 並更新四個路由句指向新 skill
- docs: 新建 event-flow-arbitration-design skill
- docs: spec validate Layer 2 新增維度 5 資源競爭掃描
- docs: 位置編號引用改語意標題
- docs: saas-tech-selection event catalog 加到達類別與級別欄
- docs: domain-map 範本新增「通道與協調圖」節
- docs: 補 saas-tech-selection 兩維度對事件流負載仲裁方法論的承接位
- docs: foundation-design 新增事件流仲裁維度
- docs: Port 回饋契約加反向路由；事件流負載仲裁方法論補測試義務節
- docs: 新增 DOC-GPD-008 外推通則時例示未回代判準鍵
- docs: 建立事件流負載仲裁方法論並接線四個消費方
- docs: 補寫終端回饋訊息的三類測試驗收形態
- docs: 把驗證器軸錯位模式升級為 framework issue，並收斂本地票範圍
- docs: 歸屬判準補前提，否則會吞掉全部正確的工作
- docs: PC-GPD-009 與 015 互指共用骨架，雙向落地
- docs: 新增 PC-GPD-015 引用了對的權威來源但它回答的不是被問的問題
- docs: 新增 DOC-GPD-007 範例被讀為契約全集
- docs: component-contract-design 版號連動 2.2.0
- docs: 補提示元件通道選擇/類型分化/日誌承接三問
- docs: 新增 PC-GPD-014 正確結論配錯誤理由當下無症狀
- docs: 修正根因末段被證偽的斷言，補守衛部分覆蓋機制
- docs: 修正框架方法論引用專案絕對路徑，升格 INV-FEEDBACK-001 定義
- docs: 固化元件層回饋日誌為元件庫通用契約條款
- docs: PC-GPD-009 補換軸邊界宣告與結構性脫鉤
- docs: PC-GPD-013 判定表補第四欄與 PC-GPD-009 交叉引用
- docs: PC-GPD-013 補「有內容的鎖處置與空鎖相反」
- docs: 新增 PC-GPD-013 繞道路徑使共用資源故障失去診斷訊號
- docs: 新增 DOC-GPD-006 帶條件的決策被壓進表格欄位
- docs: DOC-GPD-003 補「計數與其列舉同時寫下卻不一致」變體
- docs: 新增 PC-GPD-012 共識不構成查證
- docs: 補「載體決定」節，記錄不上移 rules/core 與不開 issue 的理由
- docs: 新增 PC-GPD-011 過濾產物活得比它的問題久
- docs: PC-GPD-009 1.2.0 補兩則來源二變體
- docs: PC-GPD-009 依來源拆兩節，補殘留分佈論證
- docs: layered-test-strategy 補實機驗證收尾契約三則
- docs: base SHA 前進後回補三項本地內容
- chore: sync-pull multi-round-review 2.11.0 與 compositional-writing 1.20.0
- chore: sync-pull compositional-writing 1.19.0 與 multi-round-review 2.10.0
- chore: 補齊 component-contract-design 缺範例與既有範例改寫
- chore: 解決 7 個 skill 的同步衝突，三個補 bump 版號
- chore: spawn IMP-GPD-001 error-pattern + set blockedBy on 某票
- chore: complete - Port 回饋契約反向路由 + 事件流仲裁測試義務節
- chore: 三處重複衝突暫採上游，使 base SHA 得以前進
- chore: sync-pull 至 canonical 某版本，解三處衝突
- test: UC 編號擷取改以檔名分段取得，避免字面 UC-00（某票）
- test: add-acceptance 剝除誤帶核取方塊前綴的迴歸測試
- other: 某票: 射程判定表第一列收窄為同一容器內的兩個子件

---

## [2.59.9] - 2026-09-08

### Summary
fix: hook-liveness 以檔名 stem 查詢時解析到內部名稱; chore: 補號 2.34.0（hook-liveness 以檔名查詢可解析）; chore: 回寫 .claude/VERSION -> 某版本

Changes: 1 fix, 2 chore

- fix: hook-liveness 以檔名 stem 查詢時解析到內部名稱
- chore: 補號 2.34.0（hook-liveness 以檔名查詢可解析）
- chore: 回寫 .claude/VERSION -> 某版本

---

## [2.59.8] - 2026-09-08

### Summary
fix: --prune 寫入改用共用鎖與原子替換; chore: 補號 2.33.1（--prune 寫入改走共用鎖與原子替換）; chore: 回寫 .claude/VERSION -> 某版本

Changes: 1 fix, 2 chore

- fix: --prune 寫入改用共用鎖與原子替換
- chore: 補號 2.33.1（--prune 寫入改走共用鎖與原子替換）
- chore: 回寫 .claude/VERSION -> 某版本

---

## [2.59.7] - 2026-09-08

### Summary
chore: 回寫 .claude/VERSION -> 某版本; chore: framework-issue 2.3.0、ticket 2.33.0 補號並記錄變更

Changes: 2 chore

- chore: 回寫 .claude/VERSION -> 某版本
- chore: framework-issue 2.3.0、ticket 2.33.0 補號並記錄變更

---

## [2.59.6] - 2026-09-08

### Summary
fix: ticket complete 時清除對應 dispatch-active 條目; fix: 修正 bare-commit-guard 阻擋訊息代理人數失真與補救指令整段複製誤導; docs: PC-BAL-069 修正自查有效範圍——時機而非有無外部指涉物 (+3 more)

Changes: 2 fix, 3 docs, 1 chore

- fix: ticket complete 時清除對應 dispatch-active 條目
- fix: 修正 bare-commit-guard 阻擋訊息代理人數失真與補救指令整段複製誤導
- docs: PC-BAL-069 修正自查有效範圍——時機而非有無外部指涉物
- docs: PC-BAL-069 補「明確知道該失效模式也擋不住它落在自己產出裡」
- docs: 待條件加進入門檻，禁止作為無法歸類時的收容值
- chore: 回寫 .claude/VERSION -> 某版本

---

## [2.59.5] - 2026-09-08

### Summary
docs: PC-BAL-069 補同號異容的第二種成因（無行為者）與該查的時機; chore: 回寫 .claude/VERSION -> 某版本; chore: 補號 2.2.10（canonical 帶入他方對兩份 reference 的變更後同號異容） (+2 more)

Changes: 1 docs, 4 chore

- docs: PC-BAL-069 補同號異容的第二種成因（無行為者）與該查的時機
- chore: 回寫 .claude/VERSION -> 某版本
- chore: 補號 2.2.10（canonical 帶入他方對兩份 reference 的變更後同號異容）
- chore: SKILL.md frontmatter 補號 2.32.1
- chore: CHANGELOG 補號 2.32.1（canonical 帶入他方變更後同號異容）

---

## [2.59.4] - 2026-09-08

### Summary
docs: PC-BAL-069 補交叉核對的糾正方向與實驗設計判準; chore: pull canonical 某版本（規則 8 判準改送達與否、新增 DOC-GPD-005）

Changes: 1 docs, 1 chore

- docs: PC-BAL-069 補交叉核對的糾正方向與實驗設計判準
- chore: pull canonical 某版本（規則 8 判準改送達與否、新增 DOC-GPD-005）

---

## [2.59.3] - 2026-09-08

### Summary
fix: 規則 8 識別符類型表判準由類別改為送達與否；新增 DOC-GPD-005

引用穩定性規則 8 的識別符類型表原列「框架 error-pattern ID -> 是（框架
內部分類）」，判準綁在識別符的類別上。該寫法早於 consumer 分域編號且未
隨之更新，照其字面會把一個本地剛建、尚未推上共用通道的分域編號判為可
引；寫進會擴散的框架檔案後，落到其他 consumer 手上即為懸空引用。

規則 8 改動：
- error-pattern ID 拆為兩列（已到達共用通道／尚未到達），後者含分域形式
 的佔位範例，並明示共用層已建但未推同樣不可引
- 補三段說明：判準是送達與否不是歸屬哪一層；「我確認過它真的存在」是最
 容易讓人放行的理由而存在性恰好不是判準；自查問句改為「這個檔案會傳到
 哪些地方，那些地方有沒有這個編號」
- 與 PC-GPD-006〈反方向：把引用寫出去〉建立雙向綁定並註明分工

新增 DOC-GPD-005（判準以類別名為鍵，類別後來獲得性質不同的新成員，新成
員繼承舊裁決而被誤放行）。與 DOC-GPD-003 同源於集合演進但失效對象相反：
計數過期會自我暴露，判準脫鉤不會。兩檔已雙向交叉引用。

缺口由跨 consumer 協作中的另一方在寫入引用時察覺，非守衛、測試或審查發
現——判準脫鉤期間零訊號。

---

## [2.59.2] - 2026-09-08

### Summary
fix: 還原被 某版本/2.59.1 全樹 overlay 覆蓋的 12 處內容

某版本 推上的下列內容在後續兩次推送中遺失，本次還原。遺失形態一致：
新增檔存活，對既有檔的修改被回滾。成因經推送方確認為：其樹是上次拉取時
的快照，從未含本次遺失的內容，全樹 overlay 因而將其自 canonical 移除。
不需任何一方解過衝突（原記為衝突解決所致，該敘述已更正）。

- 身分死結修復的 hook 側（來自另一 consumer 的修復票）：dispatch-identity-bind-hook 的 PM
 暫代管重新綁定（PM_AGENT_NAME 常數與相鄰邏輯）、其測試、以及
 ticket skill 的 test_identity_guard 中 --as 建議訊息測試
- 引用穩定性規則 10（可變計數不實例化）全節，與 document-format-rules
 的對應路由與檢查清單列
- PC-GPD-006 的「反方向：把引用寫出去」小節（跨 consumer 引用的合法性
 取決於被引物是否已到達共用通道）
- DOC-V1-001 的「與相關模式的關係」章節
- settings.json 中 variable-count-literal-guard-hook 的註冊
- component-library 方法論的欄位表去數字化與回饋契約欄
- document-writing-style 1.6.0、agent-dispatch-template 1.34.0 讓號條目

本次推送保留 某版本 的全部內容（PC-BAL-068/069/074、ticket 2.32.0、
foundation-design 6.3.1、multi-round-review 2.3.0），error-patterns
索引為兩側合併結果。

---

## [2.59.1] - 2026-09-08

### Summary
docs: PC-BAL-069/074 補互指 multi-round-review 2.3.0 的「事實型判斷」上位描述; chore: 拉取 2.3.0（第三格事實型判斷、射程外第四類）; chore: 回寫 .claude/VERSION -> 某版本

Changes: 1 docs, 2 chore

- docs: PC-BAL-069/074 補互指 multi-round-review 2.3.0 的「事實型判斷」上位描述
- chore: 拉取 2.3.0（第三格事實型判斷、射程外第四類）
- chore: 回寫 .claude/VERSION -> 某版本

---

## [2.59.0] - 2026-09-08

### Summary
feat: 取回 canonical 的 PM 暫代管票自動讓出 who.current，補號 2.32.0; docs: 新增 PC-BAL-074 通道不承載作者身分；PC-BAL-069 補版號的順序語意風險; docs: 6.3.1 UI 列括注去除內嵌欄位數（取回 canonical 改寫） (+2 more)

Changes: 1 feat, 3 docs, 1 chore

- feat: 取回 canonical 的 PM 暫代管票自動讓出 who.current，補號 2.32.0
- docs: 新增 PC-BAL-074 通道不承載作者身分；PC-BAL-069 補版號的順序語意風險
- docs: 6.3.1 UI 列括注去除內嵌欄位數（取回 canonical 改寫）
- docs: PC-BAL-069 補共同結構節（低維表徵代理高維事實）
- chore: 自發佈庫拉取五支（另一 consumer 推進）

---

## [2.58.1] - 2026-09-08

### Summary
docs: 新增 PC-GPD-007、PC-GPD-006 補反方向判準、三處撞號讓號條目

新增 PC-GPD-007（樣本中一致的部分被讀成機制，對不上的那一格被歸類為
補充證據而非機制的邊界），盲區指向既有的計數投影 pattern，不重複造判準。

PC-GPD-006 補「反方向：把引用寫出去」小節：跨 consumer 引用的合法性取
決於被引物是否已到達共用通道，不取決於它是否真實存在；三態表第二列以
送達與否而非歸屬哪一層判定，涵蓋共用層已建未推的時間窗。

三處撞號讓號（內容早已在檔內，條目在同步中被覆蓋後回補）：
agent-dispatch-template 1.34.0、document-writing-style 1.6.0、
ux-design-evaluation 1.4.5。

另含本次 sync-pull 至 2.58.0 的 11 處三方合併衝突處置結果。

---

## [2.58.0] - 2026-09-08

### Summary
feat: skill description length check 升級為 baseline 加硬擋; feat: 新增 skill body 體量執法層 hook; feat: acceptance_auditor 補齊 artifact 寫入者/時間欄位（3-F 共用原則） (+103 more)

Changes: 9 feat, 1 refactor, 13 fix, 61 docs, 18 chore, 2 test, 1 perf, 2 other

- feat: skill description length check 升級為 baseline 加硬擋
- feat: 新增 skill body 體量執法層 hook
- feat: acceptance_auditor 補齊 artifact 寫入者/時間欄位（3-F 共用原則）
- feat: reclaim --confirm 落地把鑑識報告 append-log 落票
- feat: dispatch-check 加新鮮度維度
- feat: push 端在無合法 marker 時偵測回退並警告
- feat: 新增 section todo 子命令並驗證待辦表欄位與列舉
- feat: push 端新增增量禁用詞閘門（report-only）
- feat: 報告端新增 SUSPECT REVERT 分類偵測遠端回退
- refactor: 移除 canonical 別名，測試檔用語統一收尾
- fix: 1-A 指向句改指名身分不用路徑（portable skill 不得指名他專案檔案）
- fix: 復原被 --force 覆蓋的發佈庫 1.9.0，讓號重推 1.9.1
- fix: batch-create 共用 create 版本偵測路徑
- fix: track list 補渲染 lease 標記、complete --help 反映強制身份申報
- fix: 修正 dry-run-guide.md 對 portability-check.sh 的相對路徑斷鏈
- fix: Stop hook stale handoff GC 改歸檔取代刪除
- fix: 補齊 dashboard auto-GC 歸檔動作的持久化日誌
- fix: 修復四項 CLI 行為與文件分岔
- fix: 修正 hooks 測試對已搬移 hook 的過期路徑
- fix: rule8 guard hook 的 code fence 正則錨定行首
- fix: set-exit-status 加 --as/who.current 身份檢查
- fix: track commit 空 tree 短路提示 --worktree
- fix: track commit 目錄展開排除他票宣告檔案
- docs: 新增 PC-BAL-073 以專案名索引行為併合並行 session
- docs: wrap-decision SKILL.md 收斂至 5k tokens 門檻下
- docs: PC-BAL-069 補兩節（交叉核對須比對成員、副本分歧使超標失去共同指稱）
- docs: 收斂 SKILL.md 至 4,795 tokens（門檻 5,000）
- docs: 收束配方三處實測回寫——提交改用 ticket track commit、init 自動補標記、handoff 歸檔屬預期
- docs: 外移四節至 references/ 收斂 SKILL.md 至 5k tokens 門檻下
- docs: 某票 定義「待辦與來源」階段/狀態列舉並修 worked-example
- docs: 檢查清單補幽靈註冊處置，明示當前 session 註冊不回溯
- docs: PC-BAL-069 補第二條路徑（量尺在別處被汰換，票面不留痕）
- docs: 修對外訊息類懸空引用兩處（原 某票，superseded_by 某票）
- docs: 補 push 前方向判讀流程，修 sync-push 三處懸空引用
- docs: 新增 PC-BAL-072 單一 --force 收掉多道獨立閘門
- docs: 以發佈庫取代 canonical 指稱 claude-skills
- docs: 補正 track commit 隔離索引的同檔邊界
- docs: depth 兩套基數互指 + create when 必填補文件
- docs: 三條 1-A 判準邊界落地至正本
- docs: 明訂接手 in_progress 票的收尾身份規則（PM/代理人二擇一），解 SKILL.md 與 identity guard 合成衝突
- docs: 合入發佈庫獨有的 1.7.2 條目與其改寫過的 某版本 條目
- docs: 寫入異源交換掃描的 19 條判準邊界約定
- docs: 修正 1-A/2-D 異源掃描殘留 9 項（M-1~M-4/M-10, F5/F6-a/F6-b/F16）
- docs: PC-BAL-071 分離時序與來源兩個變因
- docs: 新增 PC-BAL-071 修法批次自身無人審查
- docs: IMP-BAL-021 症狀段補觸發條件（self-redirect 協調檔在來源票關閉當下全批轉為可清理）
- docs: 移除路由提示「兩支」計數詞收尾第四項冷讀修正
- docs: 修正 ticket SKILL.md 三項冷讀誤導（field-semantics 用途欄、root 分離條件語意、track complete 範例補 --as），維持全檔 < 5,000 tokens
- docs: 修正 ticket skill 六份 references 命令名與指涉不閉合
- docs: track-command.md 術語計數同步 13→15（某票 單點連動）
- docs: 對齊鑑識三查第3查語意、complete pending/blocked exit code
- docs: 新增 IMP-BAL-021 查詢型命令暗含歸檔副作用無日誌且檔名鍵與查找鍵不一致
- docs: 補齊 track-command.md 全部 track 子命令一覽表
- docs: 補 create-command.md 32ms 量測環境說明
- docs: 補 ticket skill reference 1-E 可改群 F4-F17 判斷標準來源
- docs: set-blocked-by/set-related-to help 文字補引號用法
- docs: SKILL.md 檔頭引言補五詞術語路由（落票/派發骨架/鑑識三查/隔離索引）
- docs: 新增 IMP-BAL-020 未錨定行首的 code fence 正則翻轉守衛判定
- docs: track-command.md board 範例去除溯源用專案 ticket ID（rule8，push 前外洩防護）
- docs: SKILL.md batch-create 參數說明去除專案 ticket ID 引用（rule8，push 前外洩防護）
- docs: SKILL.md 全檔 tokens 收至 5,000 門檻內
- docs: 收尾 SKILL.md 版號對齊、CHANGELOG 拆分總結、field-semantics/resume-command 收斂
- docs: 同步 Round 3 CLI 缺陷修復群六項行為變更至 track-command.md
- docs: 建 ticket skill 零住址共同前提承接章節
- docs: 框架七處改為代理人票務提交預設 ticket track commit
- docs: 新增 PC-BAL-069 換量尺得相反結論、PC-BAL-070 探針受自動載入規則汙染
- docs: 修正 ticket skill Round 3 群 D-3 finding
- docs: 精簡路由表新增文字使 body 回到 5k 門檻內
- docs: 修正 cli-error-feedback-hook 訊息字串指向新址
- docs: 修正 track-command.md Round 3 群 D-2
- docs: 修正 ticket skill Round 3 群 D-1
- docs: 修正框架文件對 ticket skill 的過期引用與失效清點腳本
- docs: 修正 ticket skill Round 2 群 C2b
- docs: 補反引號解決術語對照表誤判為禁用詞違規
- docs: 清理 14 處禁用詞基線債務（數據/默認）
- docs: 清理 2 處禁用詞基線債務（代碼->程式碼）
- docs: 清理 1 處禁用詞基線債務（數據->資料，段落標題）
- docs: 清理 1 處禁用詞基線債務（低代碼->低程式碼）
- docs: 清理 6 處禁用詞基線債務（代碼->程式碼）
- docs: 清理 5 處禁用詞基線債務（代碼->程式碼）
- docs: SKILL.md 入口檔結構與 architecture.md 術語節
- docs: track-command.md 補四個用法節、移出三節、修過期註解
- docs: Round 2 C4 修法 — ticket-lifecycle-details 與六份 workflow/generate 檔
- docs: 修正 ticket skill Round 2 群 C3
- chore: 拉取 compositional-writing 1.11.0；ticket bump 2.31.0 -> 2.31.1（同號異容補號）
- chore: worktree SKILL.md 收斂至 5k tokens 以下
- chore: 2.2.0 版號與 CHANGELOG（todo 子命令、待辦表列舉、提交規則、handoff 歸檔）
- chore: pull compositional-writing 1.10.2（發佈方併入本方回報的 rule8 marker）
- chore: bump 2.30.1 -> 2.31.0（異源交換掃描修法群）
- chore: pull compositional-writing 1.10.1 並補 rule8 豁免 marker
- chore: bump 2.30.0 -> 2.30.1（batch-create 版本偵測與 create 同源）
- chore: bump 2.29.0 -> 2.30.0（冷讀審查與 CLI 缺陷群兩批修法收尾）
- chore: pull 1.11.1 並 bump 1.11.2（補回反引號修正）
- chore: 對齊 metadata.version 與 pyproject.toml 至 CHANGELOG 1.21.0
- chore: bump 1.9.0 -> 1.9.1（禁用詞誤判修正）
- chore: bump 2.2.1 -> 2.2.2（禁用詞清理）
- chore: bump 1.4.2 -> 1.4.3（禁用詞清理）
- chore: bump 2.2.8 -> 2.2.9（禁用詞清理）
- chore: bump 1.2.2 -> 1.2.3（禁用詞清理）
- chore: bump 某版本 -> 某版本（禁用詞清理）
- chore: 2.1.0 版號與 CHANGELOG（收束實測回寫）；回寫 .claude/VERSION -> 某版本
- test: 三個版號住址一致性測試
- test: 修復 reclaim landing report hook 引入的回歸
- perf: push 路徑對發佈庫的重複淺 clone 收斂為一次
- other: 封堵 ticket CLI 3-F 新梯度三則（M-5/M-6/M-7）：dispatch --dry-run 骨架浮水印、dispatch-check --prune 落痕清理、dispatch 派發前檢查 exit code 落派發日誌
- other: 接線 track_audit.py 呈現 artifact_who/artifact_updated

---

## [2.57.1] - 2026-09-07

### Summary
fix: push --force 忽略方向/版本警告時於結尾重述並記錄; fix: 修正 Round 1 finding 群 A1（SKILL.md／architecture.md／刪除 completeness-check.md）; fix: sync-pull SKILL.md metadata.version 三方衝突自動解決 + 標記殘留掃描 (+22 more)

Changes: 8 fix, 15 docs, 1 chore, 1 test

- fix: push --force 忽略方向/版本警告時於結尾重述並記錄
- fix: 修正 Round 1 finding 群 A1（SKILL.md／architecture.md／刪除 completeness-check.md）
- fix: sync-pull SKILL.md metadata.version 三方衝突自動解決 + 標記殘留掃描
- fix: section init 對已有區段拒絕重複建立並與既有索引合併
- fix: 排除來源票對照表誤判為 spawn 規劃
- fix: pull --help 不再宣稱無名稱形式會更新全部 skill
- fix: workspace-wipe-guard 補 contains_git_word 前置短路
- fix: fetch_remote_manifest 改走 git clone 避免 CDN 快取誤判
- docs: 修正 ticket skill R1-fix-B1 群 CLI 引用錯誤
- docs: 修正 Round 1 finding 群 B2（track/handoff/resume/ticket-lifecycle-details）
- docs: pyproject.toml 版號對齊 CHANGELOG 最新版 1.18.0
- docs: 補齊 resume-command.md 檔頭三段式
- docs: 補齊 3 個 SKILL.md 缺失的 metadata.version
- docs: 修正 Round 1 finding 群 A2（track/resume/field-semantics/create-command）
- docs: SKILL.md 命令總表同步 init 已有區段時拒絕的行為
- docs: 同步 curator 派發 prompt 範例的對照表落點
- docs: 補齊 ticket skill 6 份 reference 檔頭三段式與 2 檔 TOC
- docs: 修正 Round 1 finding 群 A3（ticket-lifecycle-details / handoff-command）
- docs: 恢復來源票對照表寫入 Solution
- docs: 同步 pm-rules/references 對拆分後 ticket SKILL.md 章節引用
- docs: 收斂 ticket SKILL.md 執行方式節
- docs: 補齊 ticket skill 7 份 reference 檔頭三段式
- docs: 外移 ticket SKILL.md 三節至 references，全檔降至 5,281 tokens
- chore: 回寫 .claude/VERSION -> 某版本
- test: workspace-wipe-guard 補固化測試（誤報修復 + 對照組）

---

## [2.57.0] - 2026-09-07

### Summary
feat: show 標示區段 owner，add 成功訊息印出建立結果; feat: init/add 自動補協定標記、dedup 標示命中詞與命中位置; fix: 無名稱 pull 報告對已同步 skill 自動重記過期 sync base (+20 more)

Changes: 2 feat, 3 fix, 13 docs, 5 chore

- feat: show 標示區段 owner，add 成功訊息印出建立結果
- feat: init/add 自動補協定標記、dedup 標示命中詞與命中位置
- fix: 無名稱 pull 報告對已同步 skill 自動重記過期 sync base
- fix: 版本抽取限定 frontmatter 區塊並支援縮排 metadata.version
- fix: check 警訊 B 改前綴比對涵蓋多 owner 當前結論區段
- docs: 合併 SKILL.md 三路由節為單一子命令路由表
- docs: PC-BAL-068 派發期間更新規範，執行者以開場讀入版本收尾且雙方無訊號
- docs: CAS 提交後清除共用 index 過期 entry；收尾前重讀規範
- docs: 補齊 ticket skill 7 份 100+ 行 reference 的本檔章節 TOC
- docs: 更正提交規則——close 不逐命令 auto-commit，範圍票 close 後以隔離索引 CAS 提交，禁裸 commit
- docs: ticket SKILL.md 參考資料表三欄化並補齊六份缺列
- docs: ticket-intake 同步 init 自動補標記與 check 前綴比對修正
- docs: 來源票對照改寫 Test Results，迴避 acceptance gate spawn 檢查誤判（修正票另建）
- docs: 依三個 curator 實測修正配方——IMP 一律 close（runqueue 視 closed 為解除）、依賴方 set-why 補 issue ref、不手動 commit ticket md、scratchpad 檔名帶票 ID
- docs: 變體節補第二實例——測試 fixture 與真實輸入形狀不同使死閘門存活
- docs: 收束配方補 add 到他方 issue 的區段命名規則；owner 序號段壽命邊界
- docs: 外移 ticket SKILL.md 子命令詳細說明六段增量至 references
- docs: owner 格式節補值的來源（ListAgents 顯示的本 session 名稱）
- chore: 撤回 dashboard-first 節外移，還原至 HEAD 版本
- chore: 整併 ticket SKILL.md 其餘節（系統模型/root分離/執行方式合併/相關文件併入）
- chore: append-log Exit Status
- chore: pull component-contract-design 1.5.3 → 1.8.0（發佈庫 15bbfaae3）
- chore: 回寫 .claude/VERSION -> 某版本

---

## [2.56.0] - 2026-09-07

### Summary
feat: 新增 section_comment add/transfer-owner 子命令並驗證 owner 格式; refactor: framework-issue skill 2.0.0 依 skill-design-guide 拆分入口檔並新增 ticket 收束配方; fix: update_changelog 對 old_content 套用 strip_project_specific_info (+11 more)

Changes: 1 feat, 1 refactor, 1 fix, 9 docs, 2 chore

- feat: 新增 section_comment add/transfer-owner 子命令並驗證 owner 格式
- refactor: framework-issue skill 2.0.0 依 skill-design-guide 拆分入口檔並新增 ticket 收束配方
- fix: update_changelog 對 old_content 套用 strip_project_specific_info
- docs: ARCH-BAL-023 補來源版本並同步 README 索引
- docs: ARCH-BAL-023 識別欄位缺寫入端與消費端共同格式約定且缺席無訊號
- docs: framework-issue 2.0.0 依 linux/basil 審查修正文件與 curator 定義
- docs: 補充 SKILL.md dispatch --dry-run 旗標說明
- docs: 同步 track-command.md 檢查 4 glob 訊號描述
- docs: SKILL.md 命令總表補 add/transfer-owner 兩列
- docs: 刪除根目錄四份零引用實作總結 md
- docs: 收斂 ticket skill description 至 224 字元
- docs: PC-BAL-056 補變體「目標集合為空，永不失敗與沒有缺陷同形」
- chore: 拉取 multi-round-review 2.2.1（2.0.1 → 2.2.1，新增 round-2-probes.md）
- chore: pull .claude 更新（上游 866b490b）

---

## [2.55.1] - 2026-09-07

### Summary
chore: .claude/VERSION 回寫 某版本

Changes: 1 chore

- chore: .claude/VERSION 回寫 某版本

---

## [2.55.0] - 2026-09-07

### Summary
refactor: 遷入 worklog-format-check hook 並使作用域可設定; fix: 孤兒偵測改三格分類，區分真孤兒/他方貢獻/未追蹤本地檔; fix: .claude/**/*.lock 加 uv.lock 白名單，使依賴鎖定檔納版控 (+6 more)

Changes: 1 refactor, 2 fix, 1 docs, 3 chore, 2 other

- refactor: 遷入 worklog-format-check hook 並使作用域可設定
- fix: 孤兒偵測改三格分類，區分真孤兒/他方貢獻/未追蹤本地檔
- fix: .claude/**/*.lock 加 uv.lock 白名單，使依賴鎖定檔納版控
- docs: 補齊六項本庫實務落差
- chore: 拉取 multi-round-review 2.0.1
- chore: 補回 worklog-format-check.py 執行位元
- chore: pull .claude 更新至 某版本
- other: 刪除 compositional-writing 側原 comment-qa-hook.py（已遷至 dart-comment-traceability）
- other: 新建 dart-comment-traceability skill 承接 comment-qa-hook.py，架構文件引用改為可省略

---

## [2.54.1] - 2026-09-07

### Summary
docs: 修復 .claude/CHANGELOG.md L5535 的 3 個 U+FFFD 替換字元; chore: pull .claude 更新（上游 fa305e8aa，某版本）

Changes: 1 docs, 1 chore

- docs: 修復 .claude/CHANGELOG.md L5535 的 3 個 U+FFFD 替換字元
- chore: pull .claude 更新（上游 fa305e8aa，某版本）

---

## [2.54.0] - 2026-09-07

### Summary
feat: push 加版號未變閘門，偵測內容變更但版號未 bump; fix: 修復 Windows 上 skill-sync 內容雜湊的分隔符與 autocrlf 缺陷; fix: 明示 push --force 旁路 portability 閘門的效果 (+15 more)

Changes: 1 feat, 4 fix, 9 docs, 4 chore

- feat: push 加版號未變閘門，偵測內容變更但版號未 bump
- fix: 修復 Windows 上 skill-sync 內容雜湊的分隔符與 autocrlf 缺陷
- fix: 明示 push --force 旁路 portability 閘門的效果
- fix: 修正 commit-first 警告的風險方向並列出受阻檔案
- fix: gitignore 斷言改驗 git check-ignore 行為而非字面 pattern
- docs: CHANGELOG 補 某版本 條目
- docs: 修三節外移造成的三處跨檔指涉失效
- docs: 依 (a) 判準外移三節，SKILL.md 降至 5k 預算的 72%
- docs: 重設 skill-design-guide 的 (a)(g) 兩組判準
- docs: 說明兩支 push 工具的分別（框架 canonical vs skill 發佈庫）
- docs: 同步一跳可達判準與分段估算表名稱至三處範圍外位置
- docs: 刪除 SKILL.md「Base ref 與隔離邊界」表重複列
- docs: 重新設計 skill-design-guide 五組判準
- docs: addresses.md 兩列地址改指 project-integration
- chore: 補記 1.14.0 版本紀錄（--force 雙重語意可見性修正）
- chore: 六支 skill 補上未 bump 的版號並推送至發佈庫
- chore: bump 1.5.3, add project-integration README
- chore: .claude/VERSION 回寫 某版本

---

## [2.53.2] - 2026-09-07

### Summary
chore: 拉取 multi-round-review 1.75.1 與 compositional-writing 1.7.1; chore: .claude/VERSION 回寫 某版本

Changes: 2 chore

- chore: 拉取 multi-round-review 1.75.1 與 compositional-writing 1.7.1
- chore: .claude/VERSION 回寫 某版本

---

## [2.53.1] - 2026-09-07

### Summary
chore: .claude/VERSION 回寫 某版本

Changes: 1 chore

- chore: .claude/VERSION 回寫 某版本

---

## [2.53.0] - 2026-09-07

### Summary
refactor: 拆分為 SKILL.md + references 六份（某版本）; refactor: 拆分為 SKILL.md + references/ 五份（某版本）; fix: 500 的四處硬值副本改路由，三層載入節名統一 (+21 more)

Changes: 2 refactor, 16 fix, 5 docs, 1 chore

- refactor: 拆分為 SKILL.md + references 六份（某版本）
- refactor: 拆分為 SKILL.md + references/ 五份（某版本）
- fix: 500 的四處硬值副本改路由，三層載入節名統一
- fix: 走查段的「上一節」改具名
- fix: 來源併入溯源段，消掉兩份的來源重複與檔尾三形式
- fix: 修重組後遺症方向 3 的五則（某版本 續）
- fix: 修 Round 4 三個 frame 的 finding（某版本）
- fix: 修 Round 3 嚴重必修中可機械執行的五項（某版本）
- fix: 修 Round 3 抓到的四項，含前一批的不實驗收宣稱
- fix: 補雙向路由驗證，修修法自身造出的孤兒節
- fix: Round 2 修可機械驗證的三類（某版本）
- fix: 多輪審查 Round 1 修法（某版本）
- fix: 地址表宣稱改為與實際相符（某版本）
- fix: 整體通讀抓到的三處合成缺陷（某版本）
- fix: 多輪審查 Round 4 修法（某版本）
- fix: 多輪審查 Round 3 修法（某版本）
- fix: 多輪審查 Round 2 修法（某版本）
- fix: 多輪審查 Round 1 的 20 項修法（某版本）
- docs: 某版本 修 Round 4 第四 frame 復跑後的三則殘留
- docs: CHANGELOG 內一條被推翻的判定補上時效與方法標註
- docs: 新增拆分既有 skill 的程序（某版本）
- docs: 新增 DOC-GPD-001 並修正契約齊全定義的計數殘留
- docs: 第 2 層體量判準由行數改為字元數（某版本）
- chore: pull .claude 更新（上游 dbbf8c2f5036）

---

## [2.52.2] - 2026-09-04

### Summary
docs: 時序變體 Action 改為可數觸發判準; docs: 補時序變體「被否證的猜測為取代它的猜測背書」; chore: VERSION 回寫，P0 執法型 hook 測試補齊推送至 canonical

Changes: 2 docs, 1 chore

- docs: 時序變體 Action 改為可數觸發判準
- docs: 補時序變體「被否證的猜測為取代它的猜測背書」
- chore: VERSION 回寫，P0 執法型 hook 測試補齊推送至 canonical

---

## [2.52.1] - 2026-09-04

### Summary
chore: VERSION 回寫，本波九票修復推送至 canonical; test: 補齊三支零測試執法型 hook 的功能性測試，遷移 domain-import-lint-hook.py 至 hook_utils 統一日誌

Changes: 1 chore, 1 test

- chore: VERSION 回寫，本波九票修復推送至 canonical
- test: 補齊三支零測試執法型 hook 的功能性測試，遷移 domain-import-lint-hook.py 至 hook_utils 統一日誌

---

## [2.52.0] - 2026-09-04

### Summary
feat: 擴充 dispatch-readiness 檢查 4 涵蓋 glob 路徑提及; feat: owned-issues 本地登記檔取代 SessionStart hook gh search 粗篩; fix: 錯誤信封尾部摘要行防 tail -N 截斷（某票） (+10 more)

Changes: 2 feat, 3 fix, 7 docs, 1 chore

- feat: 擴充 dispatch-readiness 檢查 4 涵蓋 glob 路徑提及
- feat: owned-issues 本地登記檔取代 SessionStart hook gh search 粗篩
- fix: 錯誤信封尾部摘要行防 tail -N 截斷（某票）
- fix: sync-push skill 雜湊分歧清單免責句前置
- fix: sync-push 訊息產生器移除留可見佔位，消除句中剝除斷句
- docs: 補自指檢查節，明示本筆處置與其所修缺陷同構
- docs: 沉默有多種成因而其中一種被預設
- docs: 補「借來的嚴謹性本身未經驗證，兩端一致是它製造的」
- docs: 剝除 CHANGELOG.md 既有歷史區塊殘留的 12 處 consumer 專屬 ticket ID
- docs: 補 A/B 型邊界與 Action 前提
- docs: 補延伸節「正確的計數掩蓋脆弱的方法」
- docs: 同一產出中查證與猜測並列，查證的部分使猜測看似也經查證
- chore: VERSION 回寫 某版本，本波七票修復推送至 canonical

---

## [2.51.0] - 2026-09-04

### Summary
feat: SessionStart hook 對本專案擁有區段的 framework issue 執行 check; feat: dispatch-readiness 新增檢查 6，acceptance 提及路徑未落在 where.files 內即 FAIL; fix: 收窄 bare-commit-guard -a／--all 並行期豁免並改寫 DENY 訊息 (+6 more)

Changes: 2 feat, 3 fix, 3 docs, 1 chore

- feat: SessionStart hook 對本專案擁有區段的 framework issue 執行 check
- feat: dispatch-readiness 新增檢查 6，acceptance 提及路徑未落在 where.files 內即 FAIL
- fix: 收窄 bare-commit-guard -a／--all 並行期豁免並改寫 DENY 訊息
- fix: section_comment dedup 關鍵字含 - 開頭 token 不再誤判為旗標
- fix: sync-push CHANGELOG 產生器不再把 revert 原 commit 的 ticket ID 寫入條目
- docs: 同步 dispatch-readiness 文件至檢查 4/5/6 與 exit code 分流語意
- docs: 泛化規則二截斷方向為輸出過濾方向，涵蓋 grep 白名單/-v
- docs: 同一名稱跨兩個同步狀態，讀者把分歧歸因至錯誤的一邊
- chore: sync-pull （6 delta，0 衝突）

---

## [2.50.9] - 2026-09-04

### Summary
chore: 合併結果回推，驗證 consumer 側手動補齊內容與上游一致

前次 push（某版本）之後本地無實質內容變更，本次為合併結果的確認性
回推。若判定 no-change 則屬預期——第一次 pull 的手動補齊（七檔採
upstream、README 合併保留 PC-GPD、PC-BAL-024 去重）已隨 某版本 推送，
之後的 pull 為 0 delta。

---

## [2.50.8] - 2026-09-04

### Summary
chore: PC-GPD-005/006 進 canonical，收斂 consumer 側 sync 落差

本次推送的實質內容是兩份 error-pattern（檔案 + README 索引兩行），
建立於上次 push（2.43.1）之後，故 canonical 只有 PC-GPD-001~004：

- PC-GPD-005 版號是單調計數器不表達分叉，兩個 consumer 各自前進一步
 即撞號，內容雜湊只證明不同不證明誰新
- PC-GPD-006 「各專案自建」目錄跨 consumer 整包複製，夾帶他方 ticket
 編號與指向不存在檔案的索引

未推送使該 consumer 的 README 與上游在同一表格區塊持續分歧，每次 pull
重現同一衝突且 base SHA 無法推進（腳本以「本輪有衝突」為不推進條件，
而人工解衝突發生在腳本結束之後）。推送後兩側一致，下次 pull 即收斂。

settings.json 另含一項本地多出的 hook 註冊
（skills/ticket/hooks/ana-ticket-metadata-validation-hook.py，該檔
canonical 已有、僅未註冊）。

---

## [2.50.7] - 2026-09-03

### Summary
feat: framework-issue comment-as-section 協作 CLI（section_comment 六命令）與 framework-issue-curator 代理人；fix: needs-context-listener 與 workspace-wipe-guard 改為命令位置 token 比對（共用 parse_command_statements）；docs: PC-BAL-064/065、ARCH-BAL-013、PC-BAL-024 案例補充（跨 consumer 協作實證，tarrragon/claude#81 #82 #61）

---

## [2.50.6] - 2026-09-03

### Summary
feat: idle agent 回收 SOP 觸發層（SessionStart 唯讀掃描、歸屬三分、孤兒兩級判定）與 agent_handle 識別碼修復（取代對命名派發不可靠的 agentId，解平行情境候選恆空）；另含 PC-163 部分過期評估、狀態列語意判定為框架不可介入、PC-BAL-064 判準取樣維度

---

## [2.50.5] - 2026-09-03

### Summary
fix: 三張衍生修復票——hook_base 新增預設關閉的測試隔離逃生艙解 worktree 內假失敗、error-patterns 索引重複列偵測改比對實際檔案數、baseline 測試改邏輯不變式消除並行寫入假紅燈；另修正 worktree/ticket SKILL.md 對 ticket 狀態隔離的過期文件承諾

---

## [2.50.4] - 2026-09-03

### Summary
fix: 四張修復票——SubagentStop 改標記回合結束使 dispatch 記錄不再於代理人存活期間消失（並行安全防護恢復）、sync-pull 衝突檔改寫回合併結果不再靜默丟棄 upstream 變更、wrap-decision guard 訊息內嵌自足 yaml 範例、error-patterns 索引新增 README 重複列偵測；另含 PC-BAL-062/063 與 PC-BAL-045 更正

---

## [2.50.3] - 2026-09-03

### Summary
fix: 更正 PC-BAL-045 的 ListAgents 覆蓋缺口軸判斷、新增 ARCH-BAL-021 撞號分叉模式、收下方法論 1.12.1 與 doc 1.12.1 欄位數修正、還原 neurodivergent-output 被繞過的 1.9.0（合併為 1.10.0）

---

## [2.50.2] - 2026-09-03

### Summary
feat: canonical skill 四項更新（component-contract-design 新增、doc 1.12.0、version-bootstrap 1.5.0、foundation-design 6.2.0 合併撞號）與 component-library 方法論 1.12.0、PC-GPD-003/004

---

## [2.50.1] - 2026-09-03

### Summary
fix: 統一五處掃描搬移命令的根目錄解析為 ticket 狀態 root; fix: 修復 checkpoint_state handoff pending 目錄路徑錯字; fix: topic_registry 改用 ticket 狀態 root 解析 (+1 more)

Changes: 3 fix, 1 chore

- fix: 統一五處掃描搬移命令的根目錄解析為 ticket 狀態 root
- fix: 修復 checkpoint_state handoff pending 目錄路徑錯字
- fix: topic_registry 改用 ticket 狀態 root 解析
- chore: VERSION 回寫 （ 骨架固定句 + runqueue root 修復傳播至 canonical）

---

## [2.50.0] - 2026-09-03

### Summary
feat: 骨架加前景執行固定句 + parallel-dispatch 補 in_progress idle 逾時判準; fix: track_runqueue handoff pending root 解析改用 get_ticket_state_root; chore: VERSION 回寫 、兩票派發骨架、 關閉為 重複

Changes: 1 feat, 1 fix, 1 chore

- feat: 骨架加前景執行固定句 + parallel-dispatch 補 in_progress idle 逾時判準
- fix: track_runqueue handoff pending root 解析改用 get_ticket_state_root
- chore: VERSION 回寫 、兩票派發骨架、 關閉為 重複

---

## [2.49.2] - 2026-09-03

### Summary
fix: 統一 handoff/dispatch-active 協調狀態根目錄解析為 ticket 狀態 root; fix: sync commit_files_isolated fake signature with cwd param; fix: 統一 list_ticket_files_from_main 的 project_root 解析根目錄 (+2 more)

Changes: 3 fix, 1 docs, 1 chore

- fix: 統一 handoff/dispatch-active 協調狀態根目錄解析為 ticket 狀態 root
- fix: sync commit_files_isolated fake signature with cwd param
- fix: 統一 list_ticket_files_from_main 的 project_root 解析根目錄
- docs: 新增 PC-BAL-061 驗收範圍以 where.files 為界漏檢同函式 mock 簽名漂移（ 回歸復盤，修復票 ）
- chore: VERSION 回寫 （/026/027 worktree 根目錄修復傳播至 canonical）

---

## [2.49.1] - 2026-09-03

### Summary
fix: 修復 _resolve_ticket_state_root 測試隔離分支消除 worktree 假失敗; fix: 修正 complete 自動提交在 linked worktree 內以呼叫端 cwd 為 repo; fix: 統一 topic-assignments 與工作日誌 appender 的根目錄解析 (+1 more)

Changes: 3 fix, 1 chore

- fix: 修復 _resolve_ticket_state_root 測試隔離分支消除 worktree 假失敗
- fix: 修正 complete 自動提交在 linked worktree 內以呼叫端 cwd 為 repo
- fix: 統一 topic-assignments 與工作日誌 appender 的根目錄解析
- chore: VERSION 回寫 （dispatch --dry-run 傳播至 canonical）

---

## [2.49.0] - 2026-09-02

### Summary
feat: ticket track dispatch 新增 --dry-run 只輸出骨架不落票; chore: 回寫 .claude/VERSION 至

Changes: 1 feat, 1 chore

- feat: ticket track dispatch 新增 --dry-run 只輸出骨架不落票
- chore: 回寫 .claude/VERSION 至

---

## [2.48.1] - 2026-09-02

### Summary
chore: 回寫 .claude/VERSION 至 ；建立 快取測試票並登記主題; test: 補齊 ticket frontmatter 磁碟快取與 ticket_state_root 行程快取的專屬測試

Changes: 1 chore, 1 test

- chore: 回寫 .claude/VERSION 至 ；建立 快取測試票並登記主題
- test: 補齊 ticket frontmatter 磁碟快取與 ticket_state_root 行程快取的專屬測試

---

## [2.48.0] - 2026-09-02

### Summary
refactor: 抽離 dispatch 骨架純組裝函式使行數測試量測 CLI 本體; fix: rule8 guard 補新建巢狀目錄下新檔的 repo root 解析回退; docs: tool-selection 規則二增列非專案來源拒絕處置 (+4 more)

Changes: 1 refactor, 1 fix, 3 docs, 1 chore, 1 perf

- refactor: 抽離 dispatch 骨架純組裝函式使行數測試量測 CLI 本體
- fix: rule8 guard 補新建巢狀目錄下新檔的 repo root 解析回退
- docs: tool-selection 規則二增列非專案來源拒絕處置
- docs: 收窄 foundation-design 三維度路由 saas-tech-selection 適用條件
- docs: 補與 wrap-decision 的分工與路由
- chore: 回寫 .claude/VERSION 至
- perf: frontmatter 快取解 conflicts --for/--among 票面讀取瓶頸

---

## [2.47.0] - 2026-09-02

### Summary
revert: manual verify fix (will be reverted); feat: set-where --files/value 路徑補 auto-commit 留痕; fix: set-where 同時帶路徑與 --layer 時 files 靜默未同步 (+3 more)

Changes: 1 revert, 1 feat, 2 fix, 1 chore, 1 perf

- revert: manual verify fix (will be reverted)
- feat: set-where --files/value 路徑補 auto-commit 留痕
- fix: set-where 同時帶路徑與 --layer 時 files 靜默未同步
- fix: resolve track commit against linked worktree repo root
- chore: 回寫 .claude/VERSION 至 並登記 主題歸屬
- perf: conflicts --for/--among 改走 O(k·n) 針對性比對，取代全量 O(n^2)

---

## [2.46.0] - 2026-09-02

### Summary
feat: where.files 快照路徑存在性檢查與失效標示; feat: where.files 路徑存在性檢查納入建票與派發前防線; feat: 新增 track conflicts --for/--among 針對性查詢 (+1 more)

Changes: 3 feat, 1 chore

- feat: where.files 快照路徑存在性檢查與失效標示
- feat: where.files 路徑存在性檢查納入建票與派發前防線
- feat: 新增 track conflicts --for/--among 針對性查詢
- chore: 回寫 .claude/VERSION 至

---

## [2.45.2] - 2026-09-02

### Summary
fix: star-anise-system-designer 補上 Write/Edit/Bash 使工具清單與職責相符; fix: 修正 rule8 guard 對 worktree 路徑的誤判; docs: 補強 multi-round-review reviewer 回報指引 (+2 more)

Changes: 2 fix, 2 docs, 1 chore

- fix: star-anise-system-designer 補上 Write/Edit/Bash 使工具清單與職責相符
- fix: 修正 rule8 guard 對 worktree 路徑的誤判
- docs: 補強 multi-round-review reviewer 回報指引
- docs: bash 規則二補截斷方向條款
- chore: 回寫 .claude/VERSION 至

---

## [2.45.1] - 2026-09-02

### Summary
fix: P0 修復 skill 版本擷取未涵蓋 CHANGELOG 外移格式; chore: 回寫 VERSION 至 並登記主題歸屬

Changes: 1 fix, 1 chore

- fix: P0 修復 skill 版本擷取未涵蓋 CHANGELOG 外移格式
- chore: 回寫 VERSION 至 並登記主題歸屬

---

## [2.45.0] - 2026-09-02

### Summary
feat: 遷移 ANA ticket metadata 驗證邏輯至 ticket create CLI; fix: 升級兩個 hook 的 CLAUDE_PROJECT_DIR fallback 為 get_project_root; fix: comment-qa-hook.py 的 PROJECT_ROOT 改用 get_project_root (+39 more)

Changes: 1 feat, 8 fix, 31 docs, 2 chore

- feat: 遷移 ANA ticket metadata 驗證邏輯至 ticket create CLI
- fix: 升級兩個 hook 的 CLAUDE_PROJECT_DIR fallback 為 get_project_root
- fix: comment-qa-hook.py 的 PROJECT_ROOT 改用 get_project_root
- fix: spec skill test_spec_014_v1_4_passes 改用自足 fixture
- fix: 擴充 portability gate 至裸格式 ticket ID，清理四個 skill 違規
- fix: 錨定 skill-sync/ticket 的 hook-logs 路徑至專案根目錄
- fix: 合併 spec skill 1.6.2 內容改進並清理雙向專案 ticket ID
- fix: 移除 broken-link-check CHANGELOG.md 的專案 ticket ID 並合併重複 Source
- fix: 修復 broken-link-check 與 wrap-decision 推送造成的格式回退
- docs: 清除 ticket skill SKILL.md 全部 80 處識別符（fence 內外皆處理）
- docs: 清除 broken-link-check scan_links.py 與 SKILL.md 殘留識別符
- docs: 外移 error-pattern 與 doc 版本紀錄（D6 批次，D 類最後一批）
- docs: 外移 continuous-learning 與 parallel-evaluation 版本紀錄（D5 批次）
- docs: 外移 version-bootstrap 與 chrome-extension-mcp-debug 版本紀錄（D4 批次）
- docs: 外移 version-release 與 framework-issue 版本紀錄（D3 批次）
- docs: 外移 worktree 與 design-decision-framework 版本紀錄（D2 批次）
- docs: 外移 search-tools-guide 與 test-assertion-design 版本紀錄（D1 批次）
- docs: 回補 C 類批次 15-17 遺漏的 Last Updated（判準 2 反轉）
- docs: 外移 ticket 版本紀錄，保留 bullet 結構並清除 14 處識別符
- docs: 外移 skill-design-guide 與 version-sequencing 版本紀錄（C 類批次 17）
- docs: 外移 foundation-design 與 test-effectiveness 版本紀錄（C 類批次 16）
- docs: 外移 dart-provider-architecture 版本紀錄（C 類批次 15，framework-issue 排除）
- docs: 補做 teaching-sync 版本紀錄外移（PM 裁決：兩版號並存）
- docs: 外移 zellij 版本紀錄（批次 14，ticket 排除）
- docs: 外移 tech-debt-capture 版本紀錄（批次 13，teaching-sync 排除）
- docs: 外移 startup-check 與 strategic-compact 版本紀錄（批次 12）
- docs: 外移 project-init 與 scope-confirmation 版本紀錄（批次 11）
- docs: 外移 mermaid-ascii 與 pre-fix-eval 版本紀錄（批次 10）
- docs: 外移 lsp-first 與 methodology-writing 版本紀錄（批次 9）
- docs: 外移 doc-flow 與 evidence-driven-bugfix 版本紀錄（批次 8）
- docs: 外移 decision-tree-helper 與 dispatch-strategy-review 版本紀錄（批次 7）
- docs: 外移 dart-test-async-guardian 與 data-extraction 版本紀錄（批次 6）
- docs: 外移 cognitive-load-assessment 與 dart-style-guardian 版本紀錄（批次 5）
- docs: 外移 bulk-evaluate 與 cc-release-impact-review 版本紀錄（批次 4）
- docs: 外移 agent-team 與 branch-worktree-guardian 版本紀錄（批次 3）
- docs: 外移 impeccable 版本紀錄（批次 2）
- docs: 外移 dart-domain-modeling 與 verify 版本紀錄（批次 1）
- docs: 記錄 hook-logs cwd 路徑解析疊加 shim 造成稽核錯置的 error-pattern
- docs: 移除 broken-link-check 測試檔內的專案 ticket ID
- docs: 新增 PC-BAL-060 逃生閥授權範圍僅及發放它的閘門
- chore: 同步 11 個 skill 至發佈庫版本並帶入 CHANGELOG 格式
- chore: 回寫 .claude/VERSION 至

---

## [2.44.0] - 2026-09-01

### Summary
feat: reference-stability-rule8-guard 新增 relocation 逃生閥類別; feat: 新增 get_ticket_state_root 使 worktree 內 ticket 狀態寫入主倉庫; fix: acceptance-gate-hook 步驟 8 self_check_warning 套用 chained-write 抑制 (+9 more)

Changes: 2 feat, 5 fix, 3 docs, 2 chore

- feat: reference-stability-rule8-guard 新增 relocation 逃生閥類別
- feat: 新增 get_ticket_state_root 使 worktree 內 ticket 狀態寫入主倉庫
- fix: acceptance-gate-hook 步驟 8 self_check_warning 套用 chained-write 抑制
- fix: 收斂自檢 warning 層 type 範圍為 IMP/ANA，對齊 gate 層 DOC 豁免
- fix: 依 Layer 2 審查修正 ARCH-BAL-013 第四例的事實錯誤與文字品質
- fix: 修復 bare-commit-guard 空 files 派發記錄使不相交放行路徑失效
- fix: 骨架瘦身修復 dispatch prompt 超出 length guard 30 行硬上限
- docs: 外移叢集 B/C（Worktree 隔離、派發機制選用+idle 回收 SOP）至 references/
- docs: 外移叢集 D 實驗器材治理至 references/，主文件 stub 化
- docs: 補充 tool-output-trust 規則 5 的瞬時狀態維度
- chore: 熱點取向定案後的票面補齊與 error-pattern 沉澱
- chore: 推送 並回寫 VERSION

---

## [2.43.6] - 2026-08-28

### Summary
chore: 推送 並回寫 VERSION

Changes: 1 chore

- chore: 推送 並回寫 VERSION

---

## [2.43.5] - 2026-08-28

### Summary
fix: 標題式 handoff 段落終點補進度追蹤條列判準; fix: turn-end auto-commit 補 session 歸屬過濾; fix: auto_commit 改用隔離索引 CAS，取代 pathspec commit (+9 more)

Changes: 5 fix, 6 docs, 1 chore

- fix: 標題式 handoff 段落終點補進度追蹤條列判準
- fix: turn-end auto-commit 補 session 歸屬過濾
- fix: auto_commit 改用隔離索引 CAS，取代 pathspec commit
- fix: 對齊 liveness 索引與業務日誌的 root 解析
- fix: FIFO fallback 停用於候選數>1 + 日誌/狀態 root 對齊
- docs: PC-BAL-008 新增衝突合併收尾廣域 staging 變體
- docs: 新增反向變體——守衛較嚴而規則層滯後
- docs: 規則七涵蓋擴充至衝突合併收尾的廣域 staging
- docs: 補規則七第三則邊界說明（過期 index 快照）
- docs: 新增 IMP-BAL-018 module 層級路徑常數繞過測試隔離
- docs: 新增 PC-BAL-059 驗收子項移交未同步上游
- chore: 推送 並回寫 VERSION

---

## [2.43.4] - 2026-08-28

### Summary
fix: auto_register_hooks 於 yaml 不可用時補雙通道警訊; chore: 推送 並回寫 VERSION

Changes: 1 fix, 1 chore

- fix: auto_register_hooks 於 yaml 不可用時補雙通道警訊
- chore: 推送 並回寫 VERSION

---

## [2.43.3] - 2026-08-28

### Summary
fix: 正向孤兒稽核命中大小寫變體時不再建議手動移除; chore: 推送 並回寫 VERSION

Changes: 1 fix, 1 chore

- fix: 正向孤兒稽核命中大小寫變體時不再建議手動移除
- chore: 推送 並回寫 VERSION

---

## [2.43.2] - 2026-08-28

### Summary
fix: correct diagnosis - dedup logic sound, real gap is missing pyyaml dependency causing silent no-op; fix: 反向孤兒提醒對大小寫變體改述，不建議誤導性補齊; fix: bind commit-stage-guard-gate scan to ref-write event via reference-transaction (+3 more)

Changes: 4 fix, 1 docs, 1 chore

- fix: correct diagnosis - dedup logic sound, real gap is missing pyyaml dependency causing silent no-op
- fix: 反向孤兒提醒對大小寫變體改述，不建議誤導性補齊
- fix: bind commit-stage-guard-gate scan to ref-write event via reference-transaction
- fix: 修復 sync-pull 三方合併純大小寫改名誤刪本地檔
- docs: PC-BAL-058 補列舉有效性的觀察者獨立性限定
- chore: pull .claude 更新（上游 6d969410）並還原跨專案引用

---

## [2.43.1] - 2026-08-28

### Summary
fix: 修三條——第 7 步反向會合法化 bug、走訪漏符號 ref、數量誤述; docs: 修翻譯探針的三條，第四條判為誤報; docs: 依 63 條審查 finding 完整重寫並拆出衛星檔 (+11 more)

Changes: 1 fix, 11 docs, 2 chore

- fix: 修三條——第 7 步反向會合法化 bug、走訪漏符號 ref、數量誤述
- docs: 修翻譯探針的三條，第四條判為誤報
- docs: 依 63 條審查 finding 完整重寫並拆出衛星檔
- docs: 補 rev-parse 的狀態相依語意
- docs: 補 rev-parse 消歧義法，示範升級為三段
- docs: old-oid 全零的實測全貌，並新增操作面章節
- docs: 收窄閘門宣稱並更正「不宜作內容檢查」的理由
- docs: 落點推論修正為 reference-transaction 與伺服器端
- docs: 更正限定節，補上遺漏的 commit 層補網
- docs: 新增 naming-verifies-taxonomy 方法論並註冊索引
- docs: 移除死引用並限定案例二的證據範圍
- docs: 補 PC-BAL-057 雙向引用與「意圖抑制追問」一節
- chore: base SHA 推進至 15d14be8，README 索引重生
- chore: 框架同步至 2.43.0 並解三個 sync 衝突

---

## [2.43.0] - 2026-08-27

### Summary
feat: 擴充 install-skill-clis shim 涵蓋全部 7 個 uv-tool CLI; fix: 修復 sync-pull 案例級大小寫刪除 skill 入口檔且強化刪除訊號顯著性; docs: IMP-BAL-017 補轉述方向變體 + 建 shim 覆蓋票 (+2 more)

Changes: 1 feat, 1 fix, 2 docs, 1 chore

- feat: 擴充 install-skill-clis shim 涵蓋全部 7 個 uv-tool CLI
- fix: 修復 sync-pull 案例級大小寫刪除 skill 入口檔且強化刪除訊號顯著性
- docs: IMP-BAL-017 補轉述方向變體 + 建 shim 覆蓋票
- docs: 補三個 pattern 缺漏的基本資訊區塊；建 追蹤 pull 刪檔
- chore: 回寫 .claude VERSION ->

---

## [2.42.11] - 2026-08-27

### Summary
fix: sync-pull hook 自動登記去重 key 改為腳本身分; fix: skill.md 大小寫檢查機制擴充與訊息改寫; fix: sync-push 推送前檢查遠端 skill.md 大小寫 (+3 more)

Changes: 4 fix, 2 docs

- fix: sync-pull hook 自動登記去重 key 改為腳本身分
- fix: skill.md 大小寫檢查機制擴充與訊息改寫
- fix: sync-push 推送前檢查遠端 skill.md 大小寫
- fix: 還原 settings.json 至 pull 前狀態，消除 105 組重複 hook 登記
- docs: IMP-BAL-017 交叉引用 PC-GPD-001；建 追蹤 gitignore 缺口
- docs: PC-BAL-056 補必要細分（執行本身也分維度）

---

## [2.42.10] - 2026-08-27

### Summary
收尾同步：skill-design-guide 1.2.0 外部引用規則、兩份 skill 引用改指名身分、component-library 1.8.0 Web 端元件庫產物定義

---

## [2.42.9] - 2026-08-27

### Summary
skill-design-guide 1.2.0：外部引用規則

---

## [2.42.8] - 2026-08-27

### Summary
skill 引用形式改為指名身分

---

## [2.42.7] - 2026-08-27

### Summary
component-library 方法論 1.8.0：補 Web 端元件庫產物定義

---

## [2.42.6] - 2026-08-27

### Summary
skill Version footer 補正

---

## [2.42.5] - 2026-08-27

### Summary
foundation-design 5.0.0：判準通則化，六 repo 實跑驗證

---

## [2.42.4] - 2026-08-27

### Summary
foundation-design 4.2.0：實跑驗證後修正，含一處已推送的事實錯誤更正

---

## [2.42.3] - 2026-08-27

### Summary
多輪審查（Round 1-3）修正：foundation-design 判定對象改為產物、version-sequencing 補不變量 4 散文落地形態、方法論四塊表述一致化、PC-BAL-010 補空集合子群

---

## [2.42.2] - 2026-08-27

### Summary
feat: 新增 foundation-design 與 version-sequencing 兩個跨專案 skill（規格與實作之間的基礎設施設計區塊；規格完備後的版本序列規劃）

---

## [2.42.1] - 2026-08-27

### Summary
fix: 落地 PC-BAL-022 baseline 對照要求至派發鏈; fix: doc update 冪等呼叫誤判為失敗導致 tracking.yaml 永不同步; docs: 新增 IMP-BAL-016（兩因壓成一回傳值，訊息指名錯誤方向）並建 1118 (+1 more)

Changes: 2 fix, 1 docs, 1 chore

- fix: 落地 PC-BAL-022 baseline 對照要求至派發鏈
- fix: doc update 冪等呼叫誤判為失敗導致 tracking.yaml 永不同步
- docs: 新增 IMP-BAL-016（兩因壓成一回傳值，訊息指名錯誤方向）並建 1118
- chore: 回寫 .claude VERSION ->

---

## [2.42.0] - 2026-08-26

### Summary
feat: commit 層阻擋 tracking_schema.json 相對 .py 過期; chore: 回寫 .claude VERSION ->

Changes: 1 feat, 1 chore

- feat: commit 層阻擋 tracking_schema.json 相對 .py 過期
- chore: 回寫 .claude VERSION ->

---

## [2.41.0] - 2026-08-26

### Summary
feat: doc schema export --json 圖譜型別表 JSON 匯出; fix: 雙向一致性測試改比對磁碟 JSON，非即時產生的同源 dict; chore: 回寫 .claude VERSION ->

Changes: 1 feat, 1 fix, 1 chore

- feat: doc schema export --json 圖譜型別表 JSON 匯出
- fix: 雙向一致性測試改比對磁碟 JSON，非即時產生的同源 dict
- chore: 回寫 .claude VERSION ->

---

## [2.40.3] - 2026-08-26

### Summary
fix: dispatch-record-hook 補入 hook exclude 清單; chore: 回寫 .claude VERSION ->

Changes: 1 fix, 1 chore

- fix: dispatch-record-hook 補入 hook exclude 清單
- chore: 回寫 .claude VERSION ->

---

## [2.40.2] - 2026-08-26

### Summary
fix: 圖譜型別層級改為可查證判準，EVT 載體定案 per-file; fix: 統一圖譜型別表節點與邊的 layer 欄位命名; fix: 刪除 test_uc_registry UC-01 回填後的過期斷言 (+2 more)

Changes: 3 fix, 2 chore

- fix: 圖譜型別層級改為可查證判準，EVT 載體定案 per-file
- fix: 統一圖譜型別表節點與邊的 layer 欄位命名
- fix: 刪除 test_uc_registry UC-01 回填後的過期斷言
- chore: 拉取 saas-tech-selection 1.2.1 並修用詞
- chore: 回寫 .claude VERSION -> 並登記 1106 主題

---

## [2.40.1] - 2026-08-26

### Summary
chore: 拉取 compositional-writing 與 multi-round-review 1.52.1 並重修用詞; chore: 回寫 .claude VERSION ->

Changes: 2 chore

- chore: 拉取 compositional-writing 與 multi-round-review 1.52.1 並重修用詞
- chore: 回寫 .claude VERSION ->

---

## [2.40.0] - 2026-08-26

### Summary
feat: 落成文件圖譜型別表 Python 常數 SSOT; feat: uses_uv 判準優先讀 settings.json 登記方式; feat: 註冊 skill 禁用詞掃描 hook 至 SessionStart (+34 more)

Changes: 10 feat, 1 refactor, 7 fix, 13 docs, 3 chore, 2 test, 1 other

- feat: 落成文件圖譜型別表 Python 常數 SSOT
- feat: uses_uv 判準優先讀 settings.json 登記方式
- feat: 註冊 skill 禁用詞掃描 hook 至 SessionStart
- feat: 新增 skill 禁用詞掃描 hook（use vs mention 判別）
- feat: EMOJI_RANGES 三份副本改由程式交叉驗證
- feat: 擴充 hook 依賴檢查器解析 lib 遞移依賴
- feat: worktree create 自動補齊 macOS gitignored xcconfig
- feat: ticket 寫入端新增 emoji 與代理碼位字元閘
- feat: 接線 cli.py 的 event choices，補真實 argv 解析路徑測試
- feat: 新增 EVT 領域事件文件型別（模板/配號/producer-consumer 交叉驗證）
- refactor: 合併 validate.py._find_event_file 與 FileLocator 重複邏輯
- fix: 統一四個 dispatch-active.json 呼叫端使用 git_utils.get_project_root
- fix: 修復 ticket track commit 無法處理目錄型 where.files 宣告
- fix: uc-reference-validation-hook 尊重明確 CLAUDE_PROJECT_DIR 覆寫
- fix: 對齊 uv 隔離判準並修正 CLAUDE_PROJECT_DIR 環境變數繼承缺陷
- fix: 補齊 traceability schema 第四軸 runtime_tests 並改頂層鍵驗證為必要/選補語意
- fix: 修正 BUILD_SUMMARY.md ANSI 禁用詞用法
- fix: active-dispatch-tracker-hook 補 pyyaml PEP 723 依賴
- docs: 新建跨 session 協調區完整規則檔
- docs: 跨 session 協調區外移閾值改指名偵測承擔者
- docs: 記錄 ARCH-BAL-020 並升級 1093 為 P1
- docs: 新增 IMP-BAL-015 環境變數繼承使 cwd 隔離失效
- docs: 落地 relatedTo 方向性裁決——語意對稱、儲存單向、消費端 1-hop symmetric union
- docs: 新增 IMP-BAL-014 讀取端 sanitizer 不寫回
- docs: 記錄 TEST-BAL-010 並建隔離環境測試票
- docs: usecase 模板新增結構化 flow 區塊，uc_registry 雙軌解析
- docs: 合併 compositional-writing 與發佈庫雙向分歧，收入 5 個新 principle 卡並攔截禁用詞回歸
- docs: 改寫 wrap-decision 兩份機制文件的框架路徑引用為通用敘述
- docs: 合併 wrap-decision 與發佈庫雙向分歧（4 檔）
- docs: 移除已搬移至 references/ 的舊路徑檔案
- docs: 提升 pseudo-widen-guard 與 source-verification 至 wrap-decision 正規 references 層
- chore: dispatch 記錄
- chore: 同步 canonical 審查與寫作 skill 並重修禁用詞
- chore: --clean 傳播 6 個孤兒檔刪除後回寫版本 2.39.1
- test: 補 UC hook 隔離 venv 生產啟動方式測試（TEST-BAL-010）
- test: uc_registry 結構化 flow 雙軌解析測試
- other: 實作 relatedTo 反向索引，整合 context bundle extractor 的 1-hop symmetric union

---

## [2.39.1] - 2026-08-24

### Summary
chore: 框架資產推送後回寫版本 2.38.1 -> 2.39.0

Changes: 1 chore

- chore: 框架資產推送後回寫版本 2.38.1 -> 2.39.0

---

## [2.39.0] - 2026-08-24

### Summary
revert: chore: metadata sync post-completion (原 commit); revert: 還原 readme_index 欄位級 upsert 至基線，契約歸屬轉 決策 (原 commit); feat: 新增 set-parent 命令修正 parent_id 並同步上游 children (+165 more)

Changes: 2 revert, 21 feat, 5 refactor, 49 fix, 82 docs, 4 chore, 3 test, 2 other

- revert: chore: metadata sync post-completion (原 commit)
- revert: 還原 readme_index 欄位級 upsert 至基線，契約歸屬轉 決策 (原 commit)
- feat: 新增 set-parent 命令修正 parent_id 並同步上游 children
- feat: 新增 --discovered-during 旗標區分規劃衍生與發現衍生的建票語意
- feat: portability-check 排除誤報並依 §2.4 分類輸出
- feat: scan_links.py 新增 opt-in fence 稽核模式
- feat: 建立 compositional-writing Phase 1 portability-check.sh
- feat: ticket create 新增缺席斷言未查證軟提示
- feat: 擴充 broken-link 掃描器射程至 .py/.sh 並接上合併宣告索引
- feat: 共用 index 裸操作可觀測性 tripwire
- feat: add ticket track hook-liveness subcommand
- feat: add ticket track commit subcommand, repoint STAGING_PHRASE_AGENT
- feat: migrate_settings_hooks.py 不變式改正規形式並加對帳模式
- feat: complete auto-commit 改為隔離索引提交，不留 staged 殘留
- feat: release 對無 lease 記錄的票輸出 INFO 提示
- feat: commit 階段補網 hook 統一轉呼 12 支既有 guard 判斷函式
- feat: Bash matcher hook 補網 main-thread-edit-restriction 職責邊界
- feat: 遷移 settings.json hook 註冊為顯式解譯器形式
- feat: 攔截目錄級 where.files 近似宣告（dispatch 硬擋、create/set-where WARNING）
- feat: dispatch 骨架補 --commit-policy 與 hook 票四項提醒
- feat: length-guard 訊息指向 ticket track dispatch，模板骨架改引用 CLI 單一權威
- feat: 新增 ticket track dispatch 子命令（派發即落票）
- feat: add dispatch prompt baseline reproduction script
- refactor: multi-round-review 與 parallel-evaluation 的 8 筆跨 skill 硬連結轉條件語
- refactor: 降級 hook 可執行位防護（889 遷移後不再必要）
- refactor: 消除意圖標記正規表示式就地複本，改 import ticket_system
- refactor: 收斂 lease 三項機械債務並修正失真註解
- refactor: lease 可回收性判定收斂為單一實作，status 判定收回函式內
- fix: 修正 Context Bundle 抽取失敗時票面被截斷為 0 byte 且謊報無影響
- fix: 落地數改用集合語意，消除 processed SR 重複計數
- fix: Step 2.5.2 認 resolved spawn request 並收窄豁免判定
- fix: 放寬佔位符 hook 判定錨點涵蓋巢狀 archived/ 子目錄
- fix: 修正 scan_links.py 兩類路徑解析誤報
- fix: 更正六檔散落的 6 筆 fence 內真實 drift
- fix: pre-test-hook pubspec mtime 比較加容差
- fix: 清除範本與功能檢查設定中的失效腳本引用
- fix: workspace-wipe-guard 剝離 heredoc 資料引用避免誤判
- fix: commit_files_isolated 於 update-ref 成功後同步共用 index
- fix: 五支 hook 補接線 run_hook_safely 存活驗證
- fix: 四支 hook 補接線 run_hook_safely（943）
- fix: 補接線防護類三支 hook _liveness 存活驗證
- fix: hook_health 觸發次數改讀 _liveness 索引取代日檔行數
- fix: track_hook_health CLI 傳真實 settings.json 給 classify_hook
- fix: bootstrap 期絕對閾值依 hook_type 分級，消除高頻 hook 假 WARNING
- fix: dispatch --note 改寫入 Problem Analysis 下 H3，消除 噪音
- fix: bootstrap baseline when log coverage < 7 days
- fix: track_commit base_dir 固定用 repo_root 避免 shim cwd 誤判越界
- fix: scan_logs 適配每日輪替日誌，觸發次數改由內容行數推導
- fix: compute_content_hash 改 os.walk 剪枝取代 rglob 後過濾
- fix: _is_placeholder 逐行判定避免列表 N/A 行誤判整段
- fix: setup_hook_logging 改每日輪替 append
- fix: release INFO 提示改依結構化列舉判定，不再比對 reason 文字
- fix: scan_logs 改檔名時間戳解析取代全樹逐檔 stat
- fix: normalize commit_files_isolated paths to repo-relative before scope self-check
- fix: 正規化提交範圍自我驗證的路徑比較，修復絕對/相對路徑誤判
- fix: P0 續接——_newest_file_mtime 改非遞迴 scandir 避免逾時
- fix: guard find_nearest_tests_dir against absolute-path infinite loop
- fix: hook-health-monitor 修正 mtime 判準與 HOOK_NAME 解析
- fix: identity_guard_adoption log 路徑絕對化並禁止靜默無檔
- fix: 修正 identity_guard 測試對 complete 未帶 --as 的過期斷言
- fix: hook-health-monitor 支援顯式解譯器 command 形式解析
- fix: acceptance 兩個修改入口的 precondition 對齊
- fix: ghost 鑑識 Exit Status 缺失降為 soft warning
- fix: identity_guard 對 complete/finish 未帶 --as 由 warn 轉 deny
- fix: DENY 訊息措辭修正（不建議 pathspec fallback）
- fix: STAGING_PHRASE_AGENT 禁還原段明列動作清單
- fix: parallel-suggestion-hook 讀取巢狀 where.files schema
- fix: parallel-suggestion-hook 納入在飛票衝突邊並消除意圖解析複本
- fix: 衝突圖納入 live in_progress 票為佔用節點，消除多輪 runqueue --groups 撞擊
- fix: 移除 _warn_fresh_conflicts 自身 session 跳過
- fix: 孤兒分支稽核 undetermined 訊息依實際失敗因輸出
- fix: dispatch_prompt_baseline ticket ID 抽取加 fallback
- fix: ticket-md-auto-commit-hook 改用獨立臨時 index + plumbing 提交，杜絕 TOCTOU
- fix: 降級旗標不落盤，並自癒既有被污染的 registry 檔
- fix: 對齊 is_lease_reclaimable 與 check_reclaimable 的 owner=None 語意
- fix: compute_parallel_groups 對重複 ticket id 保序去重
- fix: where.files 意圖標記剝離下沉至共用 parser
- docs: 記錄 sort/uniq 預設 locale 合併相異 CJK 字串的統計陷阱
- docs: 修正 focus topic 宣告段可執行 grep 在巢狀 worklog 下無法解析
- docs: 更正 topic_inference.py docstring S1 覆蓋率數字與優先序論述
- docs: 移除 parallel-dispatch.md 競態窗口維度小節（前提經查證為假）
- docs: session-switching-sop 補 focus topic 宣告與收尾主題審視
- docs: idle agent 回收 SOP 補競態窗口維度（assigned 欄位）
- docs: idle agent 回收判準加入主題聚焦維度
- docs: 規則七補檔案內夾帶邊界說明
- docs: 補 runqueue callout 的 blockedBy= 輸出語意標註
- docs: 裁決 6 筆待確認用語替換
- docs: 替換 compositional-writing 與 multi-round-review 用語違規 27 筆
- docs: 替換其餘 13 skill 共 23 檔 33 筆臺灣用語違規
- docs: 替換 version-release 批次的用語違規
- docs: 記錄派發真空期未落票使 pending 被誤讀為無人處理
- docs: 轉條件語 4 個 skill 的 7 筆跨 skill 硬連結
- docs: 轉條件語 5 個單檔 skill 的 6 筆跨 skill 硬連結
- docs: 新增 ANA Solution 逐筆清單落地要求子節
- docs: 轉條件語 requirement-protocol/search-tools-guide 2 筆跨 skill 硬連結
- docs: 轉條件語 version-release/bootstrap 4 筆跨 skill 硬連結
- docs: 補明跨 ticket 禁令不涵蓋建立自身衍生票
- docs: 規則 5 spawn 情境表與 schema 對齊強制層
- docs: 轉條件語 doc skill 4 筆跨 skill 硬連結
- docs: 新增 PC-BAL-054 分析票逐筆清單未落地錯誤模式
- docs: 新增 skill-marketplace-standard §2.4 框架共用層引用條文
- docs: PC-137 與 parallel-dispatch 同步 none 模式已驗證範圍
- docs: 同步 AUQ hook 規格與測試設計的實作落差
- docs: 改指 hook_messages.py hint 至 tool-selection.md
- docs: 移除已失效的 broken-link-exempt marker
- docs: 刪除 .claude 根目錄殘留的 format-fix-examples.md 重複副本
- docs: 還原依錯誤分類誤處置的三處引用
- docs: 改寫 genuine_mixed 豁免行使 marker 只覆蓋死引用
- docs: 更正 pre-fix-eval 範本中硬編碼的已合併 hook 名稱
- docs: 更正高流量文件 10 筆 fence 內真實 drift
- docs: 新增防護「移除某物前按每一種被引用形態各搜一次」
- docs: 記錄合併標記語彙的正則抹除來源致清理任務靜默破壞另一機制
- docs: 刪除 commands/ 四檔模板遺留並清理入向引用
- docs: 移除 superfluous 豁免行的多餘 broken-link-exempt marker
- docs: 更正 commands 四檔 fence 內的 42 筆失效引用
- docs: 移除 output style 的 Session Token 欄位
- docs: 更正 references 與 hook-specs 的 45 筆失效引用
- docs: 更正 error-patterns 下 37 筆失效引用
- docs: 更正自動載入層與可執行指引層的 10 筆失效引用
- docs: 更正 pre-fix-eval 文件的舊 hook 名稱引用
- docs: 標註五處更正說明行為 broken-link 豁免
- docs: 修正兩份 error-pattern 的模態漂移與跨文件編號錨點
- docs: 更正 PC-BAL-053 立論並補 IMP-BAL-011 第四層查證
- docs: 新增 PC-BAL-053 文件宣稱的強制層從未部署
- docs: 更正 agents 與 skills 中 8 處 hook 路徑漂移引用
- docs: 新增 IMP-BAL-011 刪除工具後殘留引用的載體分級與職責交接
- docs: 修復 agent 定義與 skill 指向已刪除 test-summary.sh 的失效引用
- docs: 記錄判準在並行期間誕生未回頭同步的流程缺口
- docs: 更正 LSP 環境檢查改用 uv run --quiet --script
- docs: PC-148 佔位符範例補雙分支選用判準（PM 驗收回饋）
- docs: 修復文件中指向已刪除 hook 腳本的失效引用
- docs: 改寫依賴 shebang 直接執行的驗證慣例為顯式解譯器前綴
- docs: PC-BAL-033 補「結構性消除範圍限定」段
- docs: 依 Layer 2 審查修正新增段的四項阻塞問題
- docs: 追加實作檔與測試檔配對遺漏案例並補預防措施 4、5
- docs: 新增 ARCH-BAL-019 共享狀態變更使隱式下游靜默失效
- docs: hook-system-reference 追加撰寫紀律六
- docs: 標註 PC-BAL-033/PC-132 因 hook 日誌每日輪替而失效的診斷步驟
- docs: hook-system-reference 紀律四/五 + 紀律二升規格條文
- docs: 落地 922 收斂結論——掃描上限/路徑正規化/禁以檔案系統狀態推執行事實三紀律
- docs: 文件化 complete 的 metadata/程式碼恆分兩個 commit 語意與 --no-stage 覆蓋範圍
- docs: PC-BAL-051 補來源版本並同步 README 索引
- docs: PC-BAL-051 AUQ 選項未附量化後果致不可逆操作在資訊不完整下被授權
- docs: identity_guard 註解首句改列目前不阻擋的命令
- docs: PC-BAL-008 補實證八（過期 index 項進入 HEAD）
- docs: parallel-dispatch.md commit 紀律段移除 path-limited 主防護，改兩層制（規則七 / 隔離索引三要件）
- docs: PC-BAL-008 追加實證七（PM 前台在途 vs 派發代理人跨執行體型）
- docs: parallel-dispatch where.files 交集檢查改強制 CLI 並擴大範圍
- docs: 補述隔離索引提交完整性三要素 + hook docstring 清單來源條件
- docs: 修正 pathspec commit 首選建議與 bash 規則七的矛盾
- docs: 補 runqueue --groups 多輪重跑安全性條件並校正舊前提
- docs: harness 指令與框架正本衝突以正本為準
- docs: bash-tool-usage-rules 規則七補隔離索引 CAS 加強做法
- docs: PC-BAL-004 補「既有行為被斷言為缺陷」形態與案例二
- docs: PC-BAL-008 補實證六（反向套用還原撤銷他人合法寫入）與兩條預防措施
- docs: 補齊 11 個實作類 agent 定義與範本的讀票指令
- docs: PC-BAL-008 補實證五（核對與提交之間的殘留競態）
- docs: 依 Layer 2 審查修正 PC-BAL-050 並補 PC-168 反向連結
- docs: 新增 PC-BAL-050 單點量測升級為分佈宣稱
- chore: move AUQ hook specs into version control
- chore: 補提交 version-release 檢查項（identity-guard 採用率監測）
- chore: STAGING_PHRASE_AGENT 追加禁止還原掃入內容條款
- chore: sync-push --clean 回寫版本 2.38.1 並補 CHANGELOG
- test: 補 pre-test-hook pubspec mtime 容差回歸測試
- test: 補 heredoc 內操作名稱誤判的回歸測試
- test: 補齊四支 hook 對應測試檔（gate 命名慣例）
- other: 新增 S2 主題涵蓋度門檻，排除 hub 檔案匹配
- other: Reapply "chore: metadata sync post-completion"

---

## [2.38.1] - 2026-08-21

### Summary
sync .claude configuration

---

## [2.38.0] - 2026-08-21

### Summary
feat: 新增 audit_version 的 detect_orphan_references 雙向一致性檢查; feat: 新增 set-closed-by 修正 closed 票 closed_by 欄位; feat: check-acceptance 補上 auto-commit 對齊 set-acceptance 保護等級 (+33 more)

Changes: 7 feat, 1 refactor, 14 fix, 10 docs, 3 chore, 1 test

- feat: 新增 audit_version 的 detect_orphan_references 雙向一致性檢查
- feat: 新增 set-closed-by 修正 closed 票 closed_by 欄位
- feat: check-acceptance 補上 auto-commit 對齊 set-acceptance 保護等級
- feat: append-log 新增 --replace 旗標支援整段覆寫章節
- feat: 補強主 repo turn 結束時的 ticket md 收尾提交
- feat: 實作 onboard 無主髒檔小節
- feat: 新增 ticket create 的 when-blockedBy 一致性 WARNING
- refactor: 清空 ticket_system/lib/__init__.py 的 re-export
- fix: 補齊 skill-sync EXCLUDE_DIRS 的工具產物排除
- fix: create 命令 auto-commit 移至 Context Bundle 寫入之後
- fix: 修正 precondition completed 建議文案指向不存在的 reopen 命令
- fix: ticket create 版本未註冊時提供 --version 繞過指令
- fix: 修正 test_context_bundle_extractor fixture 以 snake_case 建 frontmatter 致三項回歸
- fix: Context Bundle 讀取端補雙態相容修復 blockedBy/relatedTo 恆失效
- fix: set-blocked-by/set-related-to 逗號分隔誤用改回專屬提示
- fix: test_pm_only_prefix 排除 worktree 副本消除跨環境擺盪
- fix: WARNING 指令範例改空格分隔，敘述位置維持頓號
- fix: 補齊 execution_log_checker 免填/選填佔位符 strip 並同步 DOC 豁免
- fix: 收斂 parser.py 至 file_lock 的模組層級匯入邊
- fix: 主套件計時斷言違反規則 D1 標記 @pytest.mark.perf
- fix: 統一全部 yaml dump 寫入點加 width 參數
- fix: 補齊 _is_placeholder 的免填佔位符變體
- docs: 校準 CLI 形態分化並補寫入端後果的案例
- docs: SKILL.md 遞增 2.15.0 並彙整本輪介面變更
- docs: 依 Layer 2 審查補上位根因、改寫歸因並收窄標題失準
- docs: 校準 ticket-lifecycle.md 的 auto-stage 範圍過時描述
- docs: 補第三形態並更正 票面與實際不符的標題
- docs: 修正 ticket SKILL.md 的 auto-stage 範圍過時描述
- docs: 補 YAML block style 延伸形態，並代建 修復票
- docs: 依 Layer 2 審查補判準與防護，修正隱喻與計數
- docs: 補 2026-08-20 續案六例與範圍平移變體
- docs: 更新 ticket-quality-gate-hook 文件引用為已刪除機制
- chore: 遞增框架版本至 2.38.0 並補 CHANGELOG
- chore: 清理 ticket-quality-gate 退場殘留
- chore: 建票追蹤 skill 發佈庫同版號異內容分歧
- test: 補回歸測試守護 create auto-commit 涵蓋 Context Bundle

---

## [2.37.1] - 2026-08-20

### Summary
chore: 拉取 compositional-writing 並回寫框架 VERSION; test: 收斂四個 ticket 測試檔的硬編碼時間播種為 conftest 共用語意化 helper

Changes: 1 chore, 1 test

- chore: 拉取 compositional-writing 並回寫框架 VERSION
- test: 收斂四個 ticket 測試檔的硬編碼時間播種為 conftest 共用語意化 helper

---

## [2.37.0] - 2026-08-20

### Summary
feat: create.py 原生票主題三選一要求（warn-only 過渡期）; feat: create.py 主題自動推導（判準 S1/S2/S3）; feat: 實作 complete 前實驗器材殘留掃描 checker (+164 more)

Changes: 32 feat, 10 refactor, 55 fix, 59 docs, 8 chore, 3 test

- feat: create.py 原生票主題三選一要求（warn-only 過渡期）
- feat: create.py 主題自動推導（判準 S1/S2/S3）
- feat: 實作 complete 前實驗器材殘留掃描 checker
- feat: board 新增依主題分組排列的模式
- feat: 新增派發前檢查目標票 md 是否已同步至 origin/main
- feat: 升級 acceptance-gate 對非法 multi_view_status 由警告改為阻擋
- feat: 新增 ticket track fix-multi-view-status CLI
- feat: 主題指派改派途徑（reassign_assignment + 歷史查詢）
- feat: 新增 ticket track topics/topic 主題視圖命令
- feat: runqueue 新增 --topic 過濾與 list 前綴標記
- feat: 派發規則新增主題層前置條款
- feat: 建票時可從主題中央清單選取，新增主題須經顯式旗標
- feat: 新增既有 pending 票的主題分批回填入口
- feat: 實作主題中央清單的 append-only 讀寫層
- feat: where.files 讀寫意圖解析（type 推導 + 逐檔標記覆寫）
- feat: add ticket track add-exempt-marker CLI
- feat: 實驗器材登記子命令 CLI 化
- feat: dispatch-staging-phrase-guard 新增獨立 Category C
- feat: 移除 append-log 對 Execution Log 的支援
- feat: hook shebang 與 PEP 723 依賴一致性檢查
- feat: frontmatter YAML 語法源頭驗證 hook
- feat: 新增 set-title 子命令，補上 title 欄位的合法更新途徑
- feat: Bash PreToolUse 廣域 git add 守衛（PC-092 執行期防線）
- feat: 補強可攜性閘門四條旁路
- feat: add Layer 2 soft hint for dispatch prompts missing precise-staging phrases
- feat: push/pull preview 補行數與方向警示
- feat: Context Bundle 抽取器 status 感知（render 標籤 + acceptance 過濾）
- feat: 補同步基準，diverged 細分三態方向判定
- feat: 限縮 related 雙向性檢查為同批次（7 天窗口）+ WARNING 行數上限
- feat: 擴充 error-pattern index hook 檢查 related 雙向性
- feat: create 對 in_progress source ticket 發出警告並收斂上行對稱條款
- feat: skill-sync push 新增可攜性閘門
- refactor: 欄位驗證抽出至 lib/field_validators.py
- refactor: ID 與序號配置抽出至 lib/ticket_id_allocator.py
- refactor: acceptance 解析抽出至 lib/acceptance_parser.py
- refactor: 主題推導抽出為 lib/topic_inference.py
- refactor: 移除 track_board.py 生產不可達的死碼
- refactor: 收斂六個繞過 where_files 的獨立讀取實作
- refactor: 抽出 _consume_global_options 降低認知負擔
- refactor: 三個 Bash git 守衛的命令解析抽為共用 lib
- refactor: 退役經判定為 parser 缺陷補償的字串型別分支
- refactor: parse_ticket_frontmatter 改用 yaml.safe_load
- fix: worktree-branch-check is_main 改為 worktree list 順序判定
- fix: stuck-anas 納入 children 落地路徑
- fix: close remaining fail-open gaps in merged worktree audit hook
- fix: 修復 get_current_branch 判定失敗時當前分支排除被跳過的 fail-open
- fix: list_worktree_branches 判定失敗時不再誤判孤兒分支
- fix: topic-backfill-assign 預設拒絕未知主題名防呆
- fix: 補上主題回填模組 CLI 入口
- fix: runqueue 空清單訊息依實際排空階段歸因
- fix: create 選定主題後接線寫入 ticket_id -> topic 映射
- fix: --new-topic 延後至建票成功後才寫入 registry
- fix: 修復 append_assignment 對無尾換行 log 的條目黏合
- fix: 修復 append_topic 對無尾換行清單檔的條目黏合
- fix: 修正 改造後未同步的文件與訊息（）
- fix: batch-claim/batch-complete 補呼叫 registry lease
- fix: 孤兒分支稽核區分判定失敗與 ahead=0，避免 fail-open 誤標可刪除
- fix: 擴充 session-start Section 3 孤兒分支掃描至人工命名分支
- fix: 降級主 repo 髒污判定由 DENY 為 WARN
- fix: workspace-wipe-guard DENY 條件擴充涵蓋主 repo 未提交變更
- fix: 修正絕對路徑 main_repo 分類在 worktree 環境的截斷誤判
- fix: PC-093 DENY 訊息補強 code fence 豁免路徑說明
- fix: 配號鎖為目錄級致跨 worktree 並行 create 撞號
- fix: 修復 M1 pattern 收逗號導致含逗號的真延後話術漏攔
- fix: 修正被阻擋的派發在 dispatch-active.json 留下幽靈記錄
- fix: 修正 PC-093 M1 規則將已完成決定的過去式敘述誤判為延後語彙
- fix: 修正 extract_ticket_id_from_command 誤判 payload 內文為真實呼叫
- fix: 擴充 bare-commit-guard 加入不相交放行條件
- fix: 修正 phase4-decision-enforcement 誤掃已 resolved spawn request 欄位
- fix: 修正 bare-commit-guard 對 payload 文字的字面誤攔
- fix: 修正 bare-commit-guard 指引訊息推人走向丟棄 index 的 pathspec 語法
- fix: dispatch-staging-phrase-guard 範本 A 對齊規則七
- fix: set-acceptance 多值旗標重複形式靜默丟棄
- fix: 修復 test_lease 的時鐘基準失配
- fix: 移除權限修復回報的 stale「未經驗證」宣稱
- fix: 回退誤入前次 commit 的 docstring 變更
- fix: 修正 children/spawned_tickets 純量寫法被靜默解析為空清單
- fix: phase_complete.py 改用 ticket CLI 寫入驗證結果，移除自維護解析
- fix: _write_validation_log 補 exact-match-first，避免寫入父子票誤配
- fix: phase_complete.py 路徑修正，Phase Contract 驗證正式上線
- fix: 重寫 contracts.yaml 對應現行單一 ticket.md 慣例，補 phase 4
- fix: 移除 DENY 訊息「可直接複製」的誤導性承諾
- fix: 修正廣域 git add 守衛判準、補三類漏放（多視角審查）
- fix: 7 個 .py 缺 .claude/lib/ 時改優雅降級（不再崩潰）
- fix: restrict phrase negation window to preceding context only
- fix: 補齊 79 個 uv-run 登記 hook 的 PEP 723 pyyaml 依賴宣告
- fix: address 14 multi-view review findings on staging phrase guard
- fix: 補五個 portable skill 的 .py 消費端引用存量
- fix: 撤回誤判，PC-BAL-033 根因 1 改判版本相依
- fix: 缺口二判準修正——存在於 canonical 不等於已跨 consumer
- fix: stop Category A phrase match crediting forbidden wording as compliance
- fix: 消除 non-uv hook 對 ambient pyyaml 的隱性依賴
- fix: wrap-decision 與 tdd 分層，blog 斷鏈歸零
- fix: 修復 .claude/hooks 測試套件內違反 D1 的絕對計時斷言
- fix: 四個 skill 的消費端引用改可攜表述，blog 斷鏈 59 → 35
- fix: 收斂 install-guide-edit-reminder-hook 硬編 hook-logs 路徑
- fix: broken-link-check 格式示範表補齊並調整豁免 marker 位置
- docs: architecture.md 模組清單校準完成
- docs: architecture.md 補本次重構新增的 4 個 lib 模組
- docs: TEST-BAL-009 同秒 pyc mtime 保留變異位元碼
- docs: TEST-BAL-008 fixture 資料形狀與真實分佈不同
- docs: SKILL.md 同步 create 主題自動推導行為
- docs: 依 Layer 2 審查修正 TEST-BAL-007 與 PC-BAL-004 第五例
- docs: 補缺陷類未驗證前提形態與第五例
- docs: 新增 TEST-BAL-007 繞道旗標綠燈誤歸因為環境問題
- docs: track_board.py 可達性盤點結論與 TEST-008
- docs: 同步 board --group-by 至 SKILL.md 與 track-command.md
- docs: 消解版本記錄兩筆並存的 1.7.0
- docs: 補防護類 hook 必含項改名的兩處散文漏網
- docs: 收尾 PC-BAL-033 機制更正的下游同步
- docs: 定案 PC-BAL-033 主文結構與檔名 slug 兩項待決問題
- docs: PC-154 補順序陷阱與靜默失效形態
- docs: 新增 PC-BAL-049 全稱結論類驗收措辭失誤
- docs: 主題層條款補回 handoff --next 的具體用法
- docs: 記錄顯式測試路徑覆蓋 testpaths 的收集母體縮小
- docs: 新增 patch 覆蓋不全的變體
- docs: 追加跨專案復發實證與同批對照組
- docs: 同步 PC-019 髒污措辭為 WARN（ 後）
- docs: 改寫回測重放測試區塊註解使其與現行 fixture 一致
- docs: 補記 --only/-o 誤判邊界延伸自既有 -a 設計限制
- docs: 修正 neurodivergent-output skill 的自我指涉敘事與計數錯誤
- docs: 新增「免費的變異：修復前的紅綠分佈」
- docs: 補強 git commit pathspec 語法丟棄 index 的並行風險條文
- docs: 新增 TEST-BAL-005 合法值收窄致測試巧合綠燈
- docs: 同步 PC-BAL-033 機制收窄至三處真命中下游
- docs: 改寫 extract_where_files docstring 的失真 rationale
- docs: 更正兩支 hook 註解層已失效的快照模型 rationale
- docs: 改寫五份測試對 str 分支存在理由的失真敘述
- docs: 更正 PC-BAL-033 可執行位檢查條目的攔截點描述
- docs: 補強 metadata.portable 的語意邊界
- docs: 記錄守衛禁止範圍大於受控介面提供範圍的錯誤模式
- docs: 記錄上游結論修訂未回溯衍生票扇出面的錯誤模式
- docs: 依兩份 Layer 2 審查報告改寫 PC-BAL-045
- docs: 實測否證 hook session 快照模型，PC-BAL-033 收窄至缺可執行位
- docs: 新增 PC-BAL-045 產出未落地被記載為 process 已結束
- docs: DOC-V1-001 補被命名端同型失效實例
- docs: 新增 PC-BAL-044 連號推定衍生票 ID
- docs: Layer 2 修正仲裁行為條文（可執行 Action+資訊優先序+去新造詞）
- docs: 新增 decision-trigger-binding 規則 2.5 條件式操作規範
- docs: 落地仲裁行為條文（agent停手上報+PM裁決回票面）
- docs: 依三視角審查改寫實驗器材規範
- docs: 精準 staging 制式句收斂為單一權威版
- docs: 新增 ARCH-BAL-018 快照正確性隨來源終態反轉
- docs: 依 zhtw 檢查修正用語與長句
- docs: 新增實驗器材自我標示與存活期治理規範
- docs: 收斂 agent-dispatch-template.md 為單一權威骨架
- docs: 修正外移閾值的性質判定並建三張 follow-up
- docs: 記錄 DOC-BAL-003 表格行尾豁免標記被下游工具刪除
- docs: 補 PC-BAL-038 對 TEST-BAL-003 的回指（該檔已解封）
- docs: 定位背景 agent 文字輸出未送達的區辨因子
- docs: 建立 TEST-BAL-004 error-pattern
- docs: 修正三則 error-pattern 的主張句位置與 related 掛錯
- docs: 協調區外移閾值自票面移入條文
- docs: 補 PC-BAL-038 觀測證據引用到 named-agent 代價段
- docs: 重寫 PC-BAL-038 根因為載體送達失效，併回 agent-dispatch-template
- docs: 刪除層級升級註記並移除其外溢引用
- chore: 修復 list_worktree_branches fail-open，記錄 IMP-BAL-010
- chore: 文件與訊息失同步修正完成，並補多輪重跑的已知缺口警語
- chore: Phase 4 審查落地與 判定降格
- chore: 安全與歸屬拆層，撤回跨群連邊移除，衍生票重規劃
- chore: 多視角審查更正 — E3 為量測假象，開修訂 ANA 並擋住五張衍生票
- chore: PC-MON-001 補記 + 關閉重複票 （duplicate of ）
- chore: 補齊 hook 入口點 PEP 723 pyyaml 依賴宣告
- chore: 完成收尾——canonical 推送、issue #78 關閉、VERSION 回寫
- test: 補齊四項前提回歸測試（無尾換行/有尾換行/空檔/缺檔）
- test: 判定 B1-B16 補償邏輯存廢並固定 str 分支行為
- test: 補齊 utf8-integrity-check-hook 測試覆蓋

---

## [2.36.0] - 2026-08-18

### Summary
refactor: lease 三態判定移至公開 API（CQ-001 防護）; fix: 計數器路徑改由 get_project_root 動態解析，解除測試對 production 抽樣計數器依賴; fix: dashboard In Progress 接線 registry lease 三態標記 (+21 more)

Changes: 1 refactor, 4 fix, 16 docs, 3 chore

- refactor: lease 三態判定移至公開 API（CQ-001 防護）
- fix: 計數器路徑改由 get_project_root 動態解析，解除測試對 production 抽樣計數器依賴
- fix: dashboard In Progress 接線 registry lease 三態標記
- fix: frontend-with-playwright 可攜性修復 + 收斂 blog 側改進
- fix: requirement-protocol 移除內嵌的本專案 ticket ID
- docs: 建立 PC-BAL-043 並修正 PC-123 被證偽的歸因
- docs: SKILL.md 接手流程排除 [LIVE] 票並路由 [RECLAIMABLE] 至 reclaim
- docs: 補齊兩則 error-pattern 的家族交叉引用
- docs: 退場條件自票面移入條文
- docs: 補齊並行 session 四載體的兩條低頻交叉引用
- docs: Layer 2 修正——並發歧義、雙向互引、原則句前移
- docs: 新增 PM 對執行中 ticket 的上行對稱條款
- docs: 落地跨 session 訊息脈絡存續判讀規則
- docs: 落地不明變更查證順位條款於 tool-output-trust-rules 規則5
- docs: 明文化 subagent 執行中建票的衍生血緣回填義務
- docs: 區分防護類 hook acceptance 前三項與第四項查核對象
- docs: PC-BAL-042 案例段補可定位錨點
- docs: 完成跨 session thread 生命週期缺漏分析，新增 PC-BAL-042
- docs: 接管判準章節 v2 整體改寫
- docs: 補發射方留痕義務與 PC-078 處方區辨
- docs: 新增跨 session 同儕沉默時的接管判準
- chore: 補齊缺卡與 business-analysis skill，恢復兩處連結
- chore: 同步 canonical 審查與寫作 skill 並合併本地客製
- chore: sync-push 回寫框架版本號 + 599 CB 殘留入庫

---

## [2.35.0] - 2026-08-18

### Summary
feat: set-acceptance 新增 --add/--edit/--remove 建票後修訂子操作; feat: ticket CLI auto-commit 附 Session trailer 歸屬; feat: worktree create 後確定性 merge main（issue #77 決議 A） (+49 more)

Changes: 8 feat, 6 refactor, 17 fix, 19 docs, 1 chore, 1 perf

- feat: set-acceptance 新增 --add/--edit/--remove 建票後修訂子操作
- feat: ticket CLI auto-commit 附 Session trailer 歸屬
- feat: worktree create 後確定性 merge main（issue #77 決議 A）
- feat: 防護 release 命令對非自身 FRESH lease 的繞過閘門路徑
- feat: AC1/2 — runqueue --groups CLI 旗標接線
- feat: 抽取共用交集判定實作 + 並行群組切分演算法
- feat: AC3 — sessions/runqueue 輸出標記 reclaimable
- feat: 實作 lease claim/reclaim 生命週期（registry 寫入端 + reclaim ghost 鑑識）
- refactor: 收斂 ticket_system 測試 fixture 複本與別名退場
- refactor: 收斂 lease 周邊 helper 複本清理批次
- refactor: pm_registry 整備批次（R3/R6/R1 部分 + recompute_lease 量化門檻文件化）
- refactor: 收斂 runqueue --groups 與 parallel-check 為共用衝突圖核心
- refactor: 收斂 resolve_session_id 五份逐字副本至 lib 單一定義
- refactor: 收斂全 hooks 的 ticket ID regex 至 lib 單一 SSOT
- fix: 放寬 FILENAME_ID_PATTERN 接受無 slug 佔位檔名
- fix: acceptance-gate 補明產生路徑盤點表讀取優先序訊息
- fix: 校準 acceptance-gate 的 Spawn Request status 解析格式
- fix: dispatch_tracker.py fsync 靜默 catch 補 stderr 提示
- fix: worklog 主檔編輯段包 flock 防 lost update + 寫後重讀驗證
- fix: pm_registry.py 的 git_utils 匯入改防禦式相對/絕對匯入
- fix: 修正三命令 docstring 自相矛盾與術語漂移批次
- fix: 對齊 track_dashboard.py 四處空狀態字面為中文樣式
- fix: pm_registry 靜默 catch 補日誌 + hook stderr 補後果說明
- fix: 步驟三 — 抽出 ARG_ALL_COMPAT 常數並收斂 5 處引用
- fix: 步驟二 — 去除 --all hedge 措辭並修正 --version 虛構互斥宣稱
- fix: 步驟一 — 刪除 5 個 track 命令的 all_versions 死參數與死分支
- fix: sessions FRESH/STALE 判定改委派 pm_registry.is_fresh（判準統一組 4）
- fix: lease.py 鑑識 fail-open 修正 + 複用收斂 + 文字修正（安全語意組 1-3、6-7、9-10、12-13）
- fix: 修正 dispatch-record-hook 回歸測試的過時存在性斷言
- fix: hooks-test-gate 過濾已刪除/改名 hook 檔避免誤報
- fix: registry files 欄位改為 tickets 推導物化值（整組重算覆蓋取代 append）
- docs: 校正 ticket-body-schema.md 第四項強制層過時宣稱
- docs: PC-BAL-041 檔名補 slug（git mv 對 untracked 檔靜默失敗的補正）
- docs: 新增即時生效工具源碼共享樹編輯紀律 + PC-BAL-041
- docs: 對齊 onboard 空狀態字面「（無活同事）」與源碼一致
- docs: 校正 --all 措辭為 576 已修正的無作用旗標字面
- docs: 校正 track_runqueue.py --groups 與 --format 關係的過期內部註解
- docs: 補齊 SKILL.md track stuck-anas 子命令總覽列
- docs: 同步 553 系列 CLI 行為變更至 ticket skill 文件
- docs: 修正 pm_registry docstring 過時延後語意 + 補測試可達性註記
- docs: 修正 track-command.md 空狀態規範範圍與 Flag 表未同步
- docs: --groups help 文字修正（文字組修正 11）
- docs: PC-BAL-040 依 basil Layer 2 審查修正四項
- docs: PC-BAL-040 檔名補 slug 使 index 一致性檢查可識別
- docs: 新增 PC-BAL-040 where.files 入口檔近似宣告缺口
- docs: 落地 PC-BAL-037 預防面規範
- docs: 校正 Stop hook 計數過期記載
- docs: 記錄 PC-BAL-039 與 CQ-BAL-001 兩則清查與修正模式
- docs: 記錄 PC-BAL-038 背景 agent 純文字產出不送達
- docs: 記錄 TEST-BAL-003 消費端先於生產端落地
- chore: sync-push 回寫框架版本號
- perf: files_intersect 改 tuple 前綴比對 + lru_cache（效能組修正 5）

---

## [2.34.0] - 2026-08-18

### Summary
feat: scan_links.py 新增可疊加掃描根，納入 docs/ 規劃文件; feat: 新增 ticket track onboard 命令（PM 入場四節彙整）; feat: 新增 ticket track conflicts 命令（where.files 交集 + impl-test 擴張啟發式） (+14 more)

Changes: 4 feat, 4 fix, 7 docs, 1 chore, 1 test

- feat: scan_links.py 新增可疊加掃描根，納入 docs/ 規劃文件
- feat: 新增 ticket track onboard 命令（PM 入場四節彙整）
- feat: 新增 ticket track conflicts 命令（where.files 交集 + impl-test 擴張啟發式）
- feat: 新增 ticket track activity 命令（multi-PM 協調層 Phase 2 L1 新鮮度）
- fix: 修正三命令文字批次與 --all 死 flag 全域清查
- fix: 修正 conflicts 的 Python impl→test 啟發式與 registry 新鮮度過濾
- fix: 修正 onboard 髒檔歸屬節的 status 過濾與呈現方向
- fix: 修正 activity 的 git --grep 父子票訊號污染
- docs: 標註 track-command.md 三處示意路徑 skill-residue-exempt
- docs: 更正 Stop event pm_only 條款過度宣稱措辭
- docs: 補三項 Layer 2 遺留發現，含新專案會復活的 template
- docs: 依 Layer 2 修正 SOP 三項 Critical 與回測誠實性
- docs: 外移 SOP 四步擴為六步，補三個實證缺口
- docs: 依 Layer 2 修正檔頭 stale 與 relocated 檔死路由
- docs: 建立載體 registry 並將已重分配條款替換為指標
- chore: sync-push 回寫框架版本號
- test: 補齊 onboard 空狀態測試四節斷言

---

## [2.33.1] - 2026-08-18

### Summary
chore: sync-push 回寫框架版本號

Changes: 1 chore

- chore: sync-push 回寫框架版本號

---

## [2.33.0] - 2026-08-18

### Summary
feat: land registry contract v2 (SessionEnd release + merge upsert); refactor: pm-role 外移與兩個 index 改按需，auto-load 降至預算內; fix: 修復 ticket 檔案存取守衛的絕對路徑與 handoff 模式兩破口 (+5 more)

Changes: 1 feat, 1 refactor, 1 fix, 4 docs, 1 chore

- feat: land registry contract v2 (SessionEnd release + merge upsert)
- refactor: pm-role 外移與兩個 index 改按需，auto-load 降至預算內
- fix: 修復 ticket 檔案存取守衛的絕對路徑與 handoff 模式兩破口
- docs: 寫入三段受眾限定條款至 11 個實作類 agent 定義檔
- docs: 補修 decision-tree 分支對舉並完成收尾
- docs: 全庫掃描修正 AGENT_PRELOAD 失效宣告與失效建議
- docs: 依 Layer 2 審查修正兩處執行期誤導並收斂自動載入層字數
- chore: sync-push 回寫框架版本號

---

## [2.32.0] - 2026-08-17

### Summary
feat: pm-registry session lifecycle hooks + dispatch-active session/ticket/files fields; feat: 新增 ticket track sessions 子命令（multi-PM 協調層 Phase 1 CLI 職責）; feat: hook protection checker 第四項改讀 how.strategy 盤點表正本 (+55 more)

Changes: 13 feat, 2 refactor, 16 fix, 22 docs, 5 chore, 1 test

- feat: pm-registry session lifecycle hooks + dispatch-active session/ticket/files fields
- feat: 新增 ticket track sessions 子命令（multi-PM 協調層 Phase 1 CLI 職責）
- feat: hook protection checker 第四項改讀 how.strategy 盤點表正本
- feat: hook_protection_acceptance_checker 新增產生路徑盤點宣告的第四項必含檢查
- feat: 強制防護類 hook ticket 三項 acceptance 並加硬擋
- feat: 改以 hook 檔案落地為監控對象，修正可執行位防護的攔截面
- feat: 改用 branch-verify-hook 的 fail-closed 語意
- feat: 改用 workspace-wipe-guard 的 fail-closed 語意
- feat: 新增 run_hook_safely 的 fail_closed 參數
- feat: 完成 AC3 跨 session 探針驗證與 Phase 4 多視角審查
- feat: 前移 hook 可執行位檢查至 settings.json 註冊當下
- feat: hook liveness 訊號使未載入與未命中可區分
- feat: 並行守衛擴充涵蓋 git stash 等全工作區破壞性操作
- refactor: 收斂 hook 註冊命令字串解析的重複實作
- refactor: 正名方向語意為假的集合名稱
- fix: dispatch-record-hook ticket_id extraction limited to prompt first line
- fix: pm-registry/dispatch-active writes use tempfile + os.replace atomic swap
- fix: frontmatter 邊界改用逐行錨定比對，修復三連減號誤判
- fix: 修正 HANDOFF_DIRECTION_REMINDER.format 缺 next_ticket_id 參數的 KeyError
- fix: 修正 _parse_yaml_lines 對頂層列表項目 YAML 折行延續行的靜默截斷
- fix: 收斂 acceptance-gate-hook subagent 早退範圍至僅抑制 AskUserQuestion 提醒
- fix: 補強 settings-registration-exec-guard 的例外可觀測性與邊界測試
- fix: 清除 append-log 寫入章節時殘留的佔位符文字
- fix: 補齊 workspace-wipe-guard 未涵蓋的等同風險變體
- fix: 修復 .skill-sync-override 被 push 推上遠端的傳染性缺陷
- fix: 補 framework 通道對無副檔名私鑰檔的排除
- fix: 補上 skill-sync push 的憑證檔排除
- fix: 收斂 docstring 排除樣式為行首錨定，消除三引號賦值型字串漏檢
- fix: 補 python profile string_exclude 缺漏的 docstring 排除
- fix: 修正 presence 字串偵測跨引號配對造成的 CJK false positive
- fix: 補齊 presence python profile 遺漏的 .claude/lib/ 與 .claude/scripts/ 框架自身豁免
- docs: 修正框架文件中已被證偽的 @-import 生效宣告
- docs: 新增 PC-BAL-037 實驗證據範圍誤擴 error-pattern
- docs: 完整 WRAP 後改採方案 F，機器讀正本取消副本宣告
- docs: 新增 PC-BAL-036 規格宣稱與實作機制脫節錯誤模式
- docs: 修正 schema 合格填法範例不通過自身 regex
- docs: 換掉被推翻的判準軸，降級 cargo cult 結論為未知
- docs: 修正 5c0fbd6b 的強制層失準宣稱與四項不一致
- docs: 重評硬擋可行性，採維度型硬擋（用戶裁示）
- docs: 依三視角審查修訂 PC-BAL-035 落地條文
- docs: 落地 PC-BAL-035 三項預防措施（全採自律層）
- docs: 修正 exec-guard docstring 自我矛盾與超前結論用語
- docs: 補對照實證章節，prompt 禁令改變衝突處理路徑
- docs: 補變體章節，新建 ticket 未讀兄弟票 acceptance 為同根因異載體
- docs: 修正鑑別方法與根因 3 的自相矛盾，補 Why 與操作型判準
- docs: 記錄注入 context 取代既有 acceptance 的靜默範圍遺失模式
- docs: PC-BAL-033 補實測條件式陳述與第二獨立成因
- docs: 記錄 PC-BAL-033 新註冊 hook 對既有 session 零效力
- docs: 補充 acceptance 的框架資產交付物相容性條款
- docs: 補 IMP-BAL-006 框架層可追溯錨點
- docs: 記錄 IMP-BAL-006 同一排除集合的多條消費路徑處置相反
- docs: 修正 sync_exclude_manifest 組合集合的註解宣稱
- docs: 補充 should_exclude 規則 1 為規則 4 效能快速路徑的說明
- chore: 測試檔更名以符合 hooks-test-gate 命名慣例
- chore: auto-fix executable permissions for hook files (IMP-054)
- chore: 補回 PC-BAL-033 缺可執行位成因與鑑別兩步
- chore: sync-push 回寫框架版本號
- test: add unit tests for session-registry-{start,heartbeat,stop} hooks

---

## [2.31.1] - 2026-08-12

### Summary
docs: 統一外部 repo 變數命名並重述五張票的環境模型; chore: sync-push 回寫框架版本號 與 worklog 進度

Changes: 1 docs, 1 chore

- docs: 統一外部 repo 變數命名並重述五張票的環境模型
- chore: sync-push 回寫框架版本號 與 worklog 進度

---

## [2.31.0] - 2026-08-12

### Summary
feat: 24 處跨 repo 引用遷移至環境無關形式; chore: sync-push 回寫框架版本號

Changes: 1 feat, 1 chore

- feat: 24 處跨 repo 引用遷移至環境無關形式
- chore: sync-push 回寫框架版本號

---

## [2.30.0] - 2026-08-12

### Summary
feat: 跨 repo 引用定出兩種環境無關形式; chore: sync-push 回寫框架版本號

Changes: 1 feat, 1 chore

- feat: 跨 repo 引用定出兩種環境無關形式
- chore: sync-push 回寫框架版本號

---

## [2.29.2] - 2026-08-12

### Summary
fix: 撤回虛構判定，定性為並行 working copy 的路徑不相容; chore: sync-push 回寫框架版本號 與 worklog 進度

Changes: 1 fix, 1 chore

- fix: 撤回虛構判定，定性為並行 working copy 的路徑不相容
- chore: sync-push 回寫框架版本號 與 worklog 進度

---

## [2.29.1] - 2026-08-12

### Summary
fix: 校正反向的 blog 路徑結論並凍結虛構立案前提; chore: sync-push 回寫框架版本號

Changes: 1 fix, 1 chore

- fix: 校正反向的 blog 路徑結論並凍結虛構立案前提
- chore: sync-push 回寫框架版本號

---

## [2.29.0] - 2026-08-12

### Summary
feat: skill 庫檢查套用 private 排除清單; feat: 阻擋 private skill 經 skill-sync push 推上公開發佈庫; chore: sync-push 回寫框架版本號

Changes: 2 feat, 1 chore

- feat: skill 庫檢查套用 private 排除清單
- feat: 阻擋 private skill 經 skill-sync push 推上公開發佈庫
- chore: sync-push 回寫框架版本號

---

## [2.28.0] - 2026-08-12

### Summary
feat: 建立 session init 實機驗證環境確認 hook; feat: saas-tech-selection 新增 verification-surface 維度; feat: 新增 acceptance 編號列表摺疊偵測警告 (+37 more)

Changes: 11 feat, 1 refactor, 12 fix, 14 docs, 2 chore

- feat: 建立 session init 實機驗證環境確認 hook
- feat: saas-tech-selection 新增 verification-surface 維度
- feat: 新增 acceptance 編號列表摺疊偵測警告
- feat: 建立 dart-provider-architecture skill 2.0.0
- feat: verify 首跑產出 build-and-drive 配方 + 首個實機驗證發現
- feat: 建立 sync-skills.yaml 專案特化 skill push 排除設定
- feat: 重疊提示改依交集特異性排序並標註熱度
- feat: complete 時提示 where.files 重疊的 pending 票
- feat: Summary 留空提示與自檢表掃描手段欄
- feat: ticket 建立與認領時掃描機器專屬絕對路徑
- feat: skill-shadowing-check-hook 增加 personal 目錄非空政策警告
- refactor: skill-shadowing-check-hook 命名漂移與論證重複清理
- fix: -t <tag> 觀察指令補 --run-skipped（skip 對命中 tag 無條件生效）
- fix: 平行審查 PM 側修正——hook UDID 穩健化 + 文件四項
- fix: set-where 路徑判定收緊，不再吞含斜線的層級描述
- fix: 依第二輪多視角審查修正偵測缺陷與結論錯誤
- fix: 機器專屬路徑偵測補上散文裸家目錄形態
- fix: set-where 路徑型輸入不再覆寫 where.layer
- fix: 依多視角審查修正假陳述、健壯性缺口與欄位損壞
- fix: 修正 Context Bundle auto 區塊邊界誤判致尾端內容重複
- fix: 修正 SKILL.md 機械鏡射段的先例引用倒置與未度量量化聲明
- fix: 修正 pm-quality-baseline 規則 7 的空 checklist 落點與涵蓋邊界
- fix: 抽出共用判準函式對齊 preview 與執行路徑 should_exclude 判定
- fix: sync-preserve.yaml 目錄項靜默無效補 stderr 警告
- docs: 多輪審查 Round 3 修正——steelman 五論點 + self-app/outbound
- docs: 多輪審查 Round 2 修正——冷讀與路由承接
- docs: wip tag 觀察指令補 --run-skipped + SR-1 落票 447
- docs: gate 連動三落點——traceability 第四軸 + 發版 on-device 項 + 實機 AC 規則
- docs: 紅燈層級順序落地三 skill（outside-in 雙迴圈）
- docs: pm-role 新增實機驗證屬 PM 職責條款
- docs: 新增 PC-BAL-031 未驗證 why 前提經自動抽取傳播至衍生票
- docs: 規則 8 補記守衛的實際執法邊界
- docs: 新增規則 9 環境事實的記錄形式
- docs: 校正 tickets 目錄以外的機器專屬絕對路徑殘留
- docs: 新增 PC-BAL-029 機器專屬絕對路徑記錄環境事實
- docs: 新增 IMP-BAL-009 非 UTF-8 檔案 grep 假陰性
- docs: skill.md severity 不變式加註適用範圍與存量遷移狀態
- docs: 修正 pm-quality-baseline 規則 7 驗證方式段落宣稱不存在的稽核能力
- chore: 測試檔改名對齊 hooks-test-gate 命名慣例
- chore: sync-push 回寫框架版本號

---

## [2.27.8] - 2026-08-10

### Summary
fix: 截斷 sync-push VERSION 回寫自反饋迴路（tarrragon/claude#66）; chore: sync-push 回寫框架版本號 （零實質變更鑄版問題見 tarrragon/claude#66）

Changes: 1 fix, 1 chore

- fix: 截斷 sync-push VERSION 回寫自反饋迴路（tarrragon/claude#66）
- chore: sync-push 回寫框架版本號 （零實質變更鑄版問題見 tarrragon/claude#66）

---

## [2.27.7] - 2026-08-10

### Summary
chore: sync-push 回寫框架版本號

Changes: 1 chore

- chore: sync-push 回寫框架版本號

---

## [2.27.6] - 2026-08-10

### Summary
fix: framework-issue scripts 統一接受三種 issue ref 形態; fix: skill-sync get_skills_dir 改以 git toplevel 解析消除 cwd 依賴; chore: sync-push 回寫框架版本號

Changes: 2 fix, 1 chore

- fix: framework-issue scripts 統一接受三種 issue ref 形態
- fix: skill-sync get_skills_dir 改以 git toplevel 解析消除 cwd 依賴
- chore: sync-push 回寫框架版本號

---

## [2.27.5] - 2026-08-10

### Summary
fix: skill 庫檢查輸出標示比對遠端 repo; chore: sync-push 回寫框架版本號

Changes: 1 fix, 1 chore

- fix: skill 庫檢查輸出標示比對遠端 repo
- chore: sync-push 回寫框架版本號

---

## [2.27.4] - 2026-08-10

### Summary
fix: canonical-schema hook WARNING 改走 additionalContext 注入 session context; docs: 新增 PC-BAL-028 差集稽核對無宣稱變更的結構性盲區; docs: 有副作用取捨的選擇題強制觸發 WRAP 規則條文 (+2 more)

Changes: 1 fix, 3 docs, 1 chore

- fix: canonical-schema hook WARNING 改走 additionalContext 注入 session context
- docs: 新增 PC-BAL-028 差集稽核對無宣稱變更的結構性盲區
- docs: 有副作用取捨的選擇題強制觸發 WRAP 規則條文
- docs: 新增驗收條件爭議兩條裁決判準
- chore: 回寫框架版本號 （sync-push 產出）

---

## [2.27.3] - 2026-08-10

### Summary
docs: 校準 language-constraints.md 非 MoE 標準字; chore: 回寫框架版本號 （sync-push 產出）

Changes: 1 docs, 1 chore

- docs: 校準 language-constraints.md 非 MoE 標準字
- chore: 回寫框架版本號 （sync-push 產出）

---

## [2.27.2] - 2026-08-10

### Summary
docs: 清理 rules 目錄 38 處 ticket ID 引用（規則 8 全禁原則階段 2 試點）; docs: 補記 error-pattern 與 skill-sync 的版本註腳; chore: .claude 同步至 （--clean 傳播兩筆刪除）

Changes: 2 docs, 1 chore

- docs: 清理 rules 目錄 38 處 ticket ID 引用（規則 8 全禁原則階段 2 試點）
- docs: 補記 error-pattern 與 skill-sync 的版本註腳
- chore: .claude 同步至 （--clean 傳播兩筆刪除）

---

## [2.27.1] - 2026-08-10

### Summary
chore: .claude 同步至

Changes: 1 chore

- chore: .claude 同步至

---

## [2.27.0] - 2026-08-10

### Summary
feat: 新增 error-patterns README 索引與目錄一致性檢查 Hook; feat: 抽取共用 skill.md 大小寫告警 helper 並接線四處; feat: skill-sync 對大小寫不符的 SKILL.md 輸出告警 (+12 more)

Changes: 3 feat, 4 fix, 4 docs, 3 chore, 1 test

- feat: 新增 error-patterns README 索引與目錄一致性檢查 Hook
- feat: 抽取共用 skill.md 大小寫告警 helper 並接線四處
- feat: skill-sync 對大小寫不符的 SKILL.md 輸出告警
- fix: 索引一致性 Hook 依凍結登記表分流 ID 碰撞誤報
- fix: skill-registration-check-hook 小寫偵測在 case-insensitive fs 上永不觸發
- fix: 更正 IMP-V1-006 對 pathlib.glob 大小寫行為的錯誤敘述
- fix: 本地重命名三個 skill 為大寫 SKILL.md 並同步活引用
- docs: 整併 IMP-026 至 IMP-054，PC-086 補姊妹模式交叉引用
- docs: ARCH-BAL-007 案例補後續更正，七組碰撞中 ARCH-010 實為孤兒重複
- docs: 新增 PC-BAL-027 稽核器缺政策輸入把已裁定設計報為缺陷
- docs: IMP-V1-006 補二次觸發擴充，涵蓋 case-sensitive 掃描器靜默漏樣本
- chore: 完成全庫孤兒重複稽核，spawn 清理 IMP-026/054/PC-086
- chore: 刪除 ARCH-010 孤兒重複檔並修正索引與凍結表
- chore: 框架同步至 ，驗收判定 acceptance 1 未達成轉 承接
- test: 兩份 skill.md 大小寫判準實作對照測試 + 文案更正

---

## [2.26.3] - 2026-08-09

### Summary
fix: skill 庫檢查拆分兩類盲區並補齊 5 個缺漏的 manifest 記錄; fix: 移除 layer-boundary-validator 的 effort=low 短路; chore: 框架 repo 同步至 （ticket 掃描修復與 hook 註冊清理）

Changes: 2 fix, 1 chore

- fix: skill 庫檢查拆分兩類盲區並補齊 5 個缺漏的 manifest 記錄
- fix: 移除 layer-boundary-validator 的 effort=low 短路
- chore: 框架 repo 同步至 （ticket 掃描修復與 hook 註冊清理）

---

## [2.26.2] - 2026-08-09

### Summary
fix: 移除 hook 重複註冊與被合併版並存; fix: ticket 掃描改依實際結果分派，修復九個 hook 恆掃到空; chore: 框架 repo 同步至 （本 session hook 變更）

Changes: 2 fix, 1 chore

- fix: 移除 hook 重複註冊與被合併版並存
- fix: ticket 掃描改依實際結果分派，修復九個 hook 恆掃到空
- chore: 框架 repo 同步至 （本 session hook 變更）

---

## [2.26.1] - 2026-08-09

### Summary
chore: 框架 repo 同步至 （傳播三個 dart skill 移除）

Changes: 1 chore

- chore: 框架 repo 同步至 （傳播三個 dart skill 移除）

---

## [2.26.0] - 2026-08-09

### Summary
refactor: 規則 8 守衛的兩份掃描邏輯統一為單一實作; fix: layer-boundary-validator 改用 lib 套件修復測試套件收集中斷; chore: 框架 repo 同步至 ，回填 至 spawned_tickets

Changes: 1 refactor, 1 fix, 1 chore

- refactor: 規則 8 守衛的兩份掃描邏輯統一為單一實作
- fix: layer-boundary-validator 改用 lib 套件修復測試套件收集中斷
- chore: 框架 repo 同步至 ，回填 至 spawned_tickets

---

## [2.25.0] - 2026-08-09

### Summary
feat: 規則 8 守衛升級為 exit 2 阻擋並加行內 marker 逃生閥; feat: skill 殘留偵測器與 session 警告加 push 硬擋雙層防護; feat: style_checker 專案校準設定化並讓 hook 共用同一份規則 (+15 more)

Changes: 4 feat, 2 refactor, 5 fix, 3 docs, 2 chore, 2 test

- feat: 規則 8 守衛升級為 exit 2 阻擋並加行內 marker 逃生閥
- feat: skill 殘留偵測器與 session 警告加 push 硬擋雙層防護
- feat: style_checker 專案校準設定化並讓 hook 共用同一份規則
- feat: skill-sync push 新增 --prune 刪除傳播
- refactor: 移除三個無工具且綁定他專案路徑的 dart skill
- refactor: skill 庫漂移檢查收斂為 skill-sync 的 public API
- fix: test-assertion-design 交叉引用改回 dart 前綴命名
- fix: 收斂本地與 canonical skill 庫的 16 項內容分歧
- fix: prune 排除範圍、cmd_push 測試覆蓋、pull/push 對稱化
- fix: 恢復 sync-push 的 skill 庫漂移自動檢查
- fix: 修復 3 個 skill 的 5 處失效連結並回推 canonical 庫
- docs: 記錄 PC-BAL-026 驗證管道經快取層讀取的滯後模式
- docs: 修正 skill-sync 文件與實際行為的四處脫節
- docs: 記錄多視角審查產出的兩個結構性錯誤模式
- chore: 從 canonical 庫同步 5 個過期 skill
- chore: 本地 VERSION 回寫至 2.24.15（sync-push 收尾）
- test: 補雙層防護 hook 的測試納入 hooks 測試 gate
- test: 補 dart-style-guardian-hook 測試納入 hooks 測試 gate

---

## [2.24.15] - 2026-08-07

### Summary
fix: 修復 broken-link-check 既存失效連結，broken 23 處歸零; chore: 本地 VERSION 回寫至 2.24.14（issue #62 群聚收尾）

Changes: 1 fix, 1 chore

- fix: 修復 broken-link-check 既存失效連結，broken 23 處歸零
- chore: 本地 VERSION 回寫至 2.24.14（issue #62 群聚收尾）

---

## [2.24.14] - 2026-08-07

### Summary
fix: write_local_version 回傳 OSError 細節供呼叫端警告; chore: 本地 VERSION 回寫至 2.24.13（write_local_version 首次 runtime 產物）

Changes: 1 fix, 1 chore

- fix: write_local_version 回傳 OSError 細節供呼叫端警告
- chore: 本地 VERSION 回寫至 2.24.13（write_local_version 首次 runtime 產物）

---

## [2.24.13] - 2026-08-07

### Summary
fix: sync-push 成功後回寫本地 .claude/VERSION

Changes: 1 fix

- fix: sync-push 成功後回寫本地 .claude/VERSION

---

## [2.24.12] - 2026-08-07

### Summary
docs: 記錄 PC-BAL-025 框架自我修改的授權鏈自我背書

Changes: 1 docs

- docs: 記錄 PC-BAL-025 框架自我修改的授權鏈自我背書

---

## [2.24.11] - 2026-08-07

### Summary
fix: 移除 ticket_quality 產出內容中的 emoji 字面

Changes: 1 fix

- fix: 移除 ticket_quality 產出內容中的 emoji 字面

---

## [2.24.10] - 2026-08-06

### Summary
fix: 修復 why 欄位跨行冒號誤判巢狀 dict 的資料遺失; fix: 修復 where.files 型別假設死碼（error-pattern/doc-only）

Changes: 2 fix

- fix: 修復 why 欄位跨行冒號誤判巢狀 dict 的資料遺失
- fix: 修復 where.files 型別假設死碼（error-pattern/doc-only）

---

## [2.24.9] - 2026-08-06

### Summary
fix: 移除 ticket-quality-gate 註冊並刪除已無效 hook; fix: 移植 C1/C3 判準至 acceptance_checkers 並實測誤判率

Changes: 2 fix

- fix: 移除 ticket-quality-gate 註冊並刪除已無效 hook
- fix: 移植 C1/C3 判準至 acceptance_checkers 並實測誤判率

---

## [2.24.8] - 2026-08-06

### Summary
fix: PM 補修 .1 漏抓的 skills 深層路徑 11 處 dependency_ref; fix: 補正 30 處第 1 類論證依據型 ticket ID 引用; fix: 複核 error-patterns/pm-rules/methodologies/rules/scripts/lib 36 行引用，修正 6 行 (+4 more)

Changes: 7 fix

- fix: PM 補修 .1 漏抓的 skills 深層路徑 11 處 dependency_ref
- fix: 補正 30 處第 1 類論證依據型 ticket ID 引用
- fix: 複核 error-patterns/pm-rules/methodologies/rules/scripts/lib 36 行引用，修正 6 行
- fix: 複核 references/hooks 44 行引用，移除 19 行 ticket ID
- fix: 複核 skills 目錄 ticket ID 引用並按五類分類修正
- fix: 規則 8 守衛改全禁偵測 + 逐檔淨增量存量凍結
- fix: agent-ticket-validation-hook 補 filelock 依賴並改 noisy fallback

---

## [2.24.7] - 2026-08-06

### Summary
fix: 修復 hook 權限自動修正的掃描軸過寬與 auto-commit 永不觸發; fix: 第三輪 Phase 4 品質修復（規則 8/Action 句/不變式/事實）; fix: 三個 handoff hook PEP 723 補 filelock，修復 PC-135 復發 (+11 more)

Changes: 8 fix, 4 docs, 2 chore

- fix: 修復 hook 權限自動修正的掃描軸過寬與 auto-commit 永不觸發
- fix: 第三輪 Phase 4 品質修復（規則 8/Action 句/不變式/事實）
- fix: 三個 handoff hook PEP 723 補 filelock，修復 PC-135 復發
- fix: 三個 handoff hook 顯示/排序/判定路徑改以 target 為對象
- fix: 第三輪修復 Phase 4 審查發現（SSOT 合併/靜默 fallback/註解）
- fix: resume.py 三處消費者改用 resolve_target 統一對象解析
- fix: 統一 handoff JSON 消費者對象解析為 target/source 判準
- fix: 修復 handoff 同步檢查的段落界定失效與交接語意錯置
- docs: 誤差預算原則上移至框架規則層 quality-baseline
- docs: 記錄 PC-BAL-024 規則收緊而守衛判準過期
- docs: 記錄 ARCH-BAL-014 上游過濾修復擴大下游暴露面
- docs: 依 Layer 2 審查修正 PC-BAL-023 兩處實質缺陷
- chore: test_dispatch_record_hook.py 補上執行權限
- chore: 完成框架 issue 歸屬盤點並補 PC-BAL-023

---

## [2.24.6] - 2026-08-05

### Summary
sync .claude configuration

---

## [2.24.5] - 2026-08-05

### Summary
fix: sync-push --clean 不再被 no-change early-exit 攔下

Changes: 1 fix

- fix: sync-push --clean 不再被 no-change early-exit 攔下

---

## [2.24.4] - 2026-08-05

### Summary
sync .claude configuration

---

## [2.24.3] - 2026-08-05

### Summary
fix: 遷移派發身份綁定至 PostToolUse 修復混合批次自我阻塞; test: 補 dispatch-record-hook.py 依命名慣例對應測試檔

Changes: 1 fix, 1 test

- fix: 遷移派發身份綁定至 PostToolUse 修復混合批次自我阻塞
- test: 補 dispatch-record-hook.py 依命名慣例對應測試檔

---

## [2.24.2] - 2026-08-05

### Summary
docs: 互鏈 PC-BAL-008 與 PC-SCLK-005 跨 consumer 姊妹模式; chore: pull .claude 更新（上游 2c488f543ddf，）

Changes: 1 docs, 1 chore

- docs: 互鏈 PC-BAL-008 與 PC-SCLK-005 跨 consumer 姊妹模式
- chore: pull .claude 更新（上游 2c488f543ddf，）

---

## [2.24.1] - 2026-08-05

### Summary
feat(screen_clock): 回推 11 個 SCLK error-pattern 與三項框架層修復

error-pattern（consumer screen_clock 於 某版本 捕獲，上游先前無 SCLK 條目）：
- PC-SCLK-001~008：並行 agent amend 改寫他人 commit／編碼混淆繞過 sandbox／
 task context 指定解法形態／推測性歸因污染後續票／共享 index commit 夾帶
 他人 staged 檔／規格散文與形式定義相反／hook 讀錯 payload 欄位靜默失效／
 PM 分析措辭被照抄成事實
- IMP-SCLK-001：macOS bash 3.2 在 UTF-8 locale 下裸 $VAR 緊鄰全形標點
- CQ-SCLK-001：宣稱的保證無測試訊號
- TEST-SCLK-001：快取建置使不存在斷言空洞

程式碼修復：
- hooks/hook-completeness-check.py：新增 extract_merge_declarations，解析
 hook docstring 的合併宣告，偵測已合併卻仍與合併版共同註冊的 hook
 （screen_clock 消費端實證：三個 hook 每次 commit 重複執行）
- skills/doc/doc_system/commands/validate.py + tests：修 _fixed_name_exemptions
 對無對應模板之固定命名文件的推導盲區（screen_clock 消費端案例）

框架知識：
- references/agent-dispatch-decision.md：新增 isolation:worktree 派發的
 complete 收尾限制專節，含逐字阻擋原文與探針證據（screen_clock 消費端案例）

---

## [2.24.0] - 2026-08-05

### Summary
feat: framework-issue fix-version 註記與 close 命令; feat: framework-issue create 環境資訊自動收集; docs: PC-BAL-008 增補檔案級共用跨票吸收變體 (+1 more)

Changes: 2 feat, 2 docs

- feat: framework-issue fix-version 註記與 close 命令
- feat: framework-issue create 環境資訊自動收集
- docs: PC-BAL-008 增補檔案級共用跨票吸收變體
- docs: 建立框架問題升級與 issue 生命週期正規化流程文件

---

## [2.23.1] - 2026-08-05

### Summary
chore: 傳播 9 個已刪除檔案的刪除，清理遠端孤兒

包含 ticket-skill-sync-check 系列（已改名為 skill-cli-sync-check，繼任者
已在位）、memory upgrade 相關腳本與測試、hook-registry.json、
phase-contract-validator-hook。避免 full overlay sync 將死檔複製回下游。

---

## [2.23.0] - 2026-08-05

### Summary
feat: agent-commit-verification-hook 逐 worktree 檢查未落地產品碼; feat: 實作 bare-commit-guard 並行期裸 commit 防線; feat: 保障 worktree 內 ticket create 產出的追蹤與清理防護 (+96 more)

Changes: 14 feat, 8 refactor, 34 fix, 38 docs, 4 chore, 1 perf

- feat: agent-commit-verification-hook 逐 worktree 檢查未落地產品碼
- feat: 實作 bare-commit-guard 並行期裸 commit 防線
- feat: 保障 worktree 內 ticket create 產出的追蹤與清理防護
- feat: dispatch_mode readonly 豁免路徑（fallback 版）
- feat: 增設 complete 別名 finish 避開 CC worktree guard 誤判
- feat: 實作 spawn request 狀態標記 CLI 子命令
- feat: dispatch-readiness 新增 acceptance 與寫入集一致性檢查
- feat: 泛化 skill CLI 文件同步防護 hook 至七個 skill
- feat: WAVE_WRAP_UP_REMINDER 觸發端實查 Wave pending 數
- feat: 新增雙軌皆空但 session 有交接訊號的 Stop hook 偵測第 7 格
- feat: 封閉 NotebookEdit memory 寫入路徑並誠實化 Bash 缺口
- feat: 新增 hooks 變更目標式測試 gate
- feat: SKILLS 清單漂移偵測落在 SessionStart
- feat: agent-dispatch-template 交付通道補派發形態維度
- refactor: 收斂 4 份 worktree/porcelain 重複實作至 lib.git_utils
- refactor: Guard 表驅動 + worktree 回傳型別具名化
- refactor: 收斂 git worktree/porcelain 重複解析至 git_utils 共用層
- refactor: 刪除 phase-contract-validator-hook 死碼及其測試與豁免條目
- refactor: 抽取 memory 路徑與分流訊息的單一真相來源
- refactor: memory 稽核改 SessionStart 加 Stop 事件式偵測
- refactor: memory 稽核 layout 表格化與 docstring 敘事收斂
- refactor: 移除 memory 升級工作流的程式碼層殘留
- fix: 修正 worktree hook 訊息的互斥指示與 Guard 代號撞號
- fix: 共用 git runner 改為只 rstrip 換行，保留 porcelain 首行前導空白
- fix: 修正 worktree hook 阻擋訊息的裸 cd 與無 pathspec commit 建議
- fix: 補上 worktree 清理路徑對已追蹤檔未提交修改的遺失防護
- fix: readme_index 略過原子配號的 reserved 佔位檔
- fix: 修復 worktree skill 測試套件 collection error 與 patch target 漂移
- fix: 封閉 error-pattern allocator 兩面配號競爭
- fix: dashboard Ready 判定加入 children 未完成過濾
- fix: worktree-commit-before-dispatch 阻擋訊息改用「主 repo」取代歧義的 main
- fix: set-acceptance 補上 auto-commit 消除 worktree 靜默遺失風險
- fix: _auto_commit_ticket_md commit 訊息不再誤標 append-log
- fix: Context Bundle 冪等判定改為 content-aware 使 claim 時重抽生效
- fix: worktree 派發跳過主 repo 端搶先身份綁定，消除雙寫洩漏
- fix: runqueue list 視圖不再硬編 blockedBy=[] 後綴
- fix: 收斂 complete auto-stage 排除 siblings 與 children 路徑
- fix: 補 hook 與測試檔的執行權限
- fix: 移除 hook-completeness-check.py 對已刪除 hook-registry.json 的 docstring 引用
- fix: 修正 skill-shadowing-check-hook docstring 優先序方向與過時數量
- fix: 校準 path_permission 白名單與拒絕訊息清單，改為機制綁定
- fix: WAVE_WRAP_UP_REMINDER 移除偽裝偵測結果的靜態文案
- fix: handoff --from-worklog 掃描範圍限縮至交接段落
- fix: worktree 內測試 fixture 隔離逃生艙，消除假紅燈污染
- fix: 修復 dashboard 的 handoff target 呈現與 key 語意錯位
- fix: 修復 worklog 交接段偵測與本專案書寫慣例失配
- fix: get_current_version_from_todolist 改解析 status=active
- fix: AUDIT_MESSAGE 首句改陳述能力事實、Action 改可執行指令
- fix: 依 shell 語意分流處理跳脫引號，消除配對錯位繞過
- fix: 重寫字面區段掃描為單趟狀態機，消除 DENY 繞過
- fix: 消除 bash-edit-guard 模式 A 對字面命中的誤報
- fix: 修復 memory 稽核目錄定位失效並補可攜測試
- fix: 收斂 hooks-test-gate 的字面提及誤觸發路徑
- fix: 修復 uv-tool-ownership-guard 測試過期成員清單
- fix: 場景 16 提醒改為捕獲時分流，移除 memory 雙通道殘留
- fix: 校準 uv-tool-ownership-guard 的 SKILLS 清單
- docs: 修正 EXCLUDED_PATH_PREFIXES 排除理由表述
- docs: 對齊 AGENT_PRELOAD 規則 12 Version footer 表述至規則 8 現行判準
- docs: 補 writing-code-comments 原則二框架檔案路由註
- docs: 載明唯讀派發豁免 worktree 強制的聲明方式與適用判準
- docs: 載明 worktree 派發的非 git 狀態前置需求機制
- docs: error-pattern SKILL 步驟 7 改接原子配號入口
- docs: 修訂 bash-tool-usage 規則三，index.lock 競爭因果改為 lock 本身而非串接
- docs: 規則 8 新增實證錨點型類別，commit hash 條件允許
- docs: 收斂 SHA 擷取為 commit 同一次呼叫內完成
- docs: PC-BAL-008 預防措施改 SHA 錨定驗證
- docs: 補寫系統模型章節的 type 與 instance 一對多條款
- docs: path-limited commit 補新增檔案的 git add 前置條款
- docs: PC-BAL-008 補實證二與工具層修法
- docs: 補強並行 commit 防護條款納入 path-limited commit
- docs: 修正 ARCH-001-config-code-mixing 內文風險等級由高改為中
- docs: 修訂 language-constraints 規則 5 對齊實際防護機制
- docs: 補齊規則 8 適用範圍表與守衛掃描範圍的落差
- docs: 消除二元處置取捨條款在四份框架文件間的 substance 重複
- docs: 規則 8 改寫為全禁原則加五類分類
- docs: 校正 parallel-dispatch.md 檔尾三個 Last Updated 並存
- docs: idle agent 回收 SOP 補檔案佔用前提與通知語意
- docs: 關閉 並擴充 PC-BAL-022（同一 pattern 發生在派發者身上）
- docs: 記 PC-BAL-022（因果核對取代 baseline 對照）
- docs: PC-BAL-020 併入例四並補 PC-BAL-004 邊界
- docs: 記 PC-BAL-021 並建兩張後續追蹤票
- docs: Round 3 三項承重論點修正，skill 升 2.0.0
- docs: Round 2 兩項嚴重與摘要行一組
- docs: Round 1 兩項嚴重必修
- docs: DOC-BAL-002 補入否定式保證的加重形態
- docs: 新增 DOC-BAL-002 契約漂移錯誤模式
- docs: 判定三例回報偏差並落地為兩份 error-pattern
- docs: 記 ARCH-BAL-011 主題式命名造成的覆蓋假象
- docs: 記 DOC-BAL-001 規則缺 Consequence 層退化為偏好
- docs: 套用第二位審查員的獨立 finding
- docs: 套用 Layer 2 審查的 1 Critical 與 12 Warning
- docs: 記 ARCH-BAL-010 並補既有兩則模式的實證與症狀變體
- docs: 記 PC-BAL-019 並追蹤場景 16 提醒的 memory 殘留
- docs: 判定經審查推翻後重寫，記 PC-BAL-018
- chore: Phase 4 審查落地——2 個 error-pattern + 6 張衍生票 bookkeeping
- chore: 補 test_bare_commit_guard_hook.py 執行權限
- chore: metadata sync post-completion
- chore: 補提交測試檔的執行權限位
- perf: get_project_root 加程序內快取消除重複 git subprocess

---

## [2.22.2] - 2026-07-30

### Summary
feat: sync 守衛與工具修復三輪 + wrap-decision 2.8.0

守衛（跨專案保護分支）三個獨立繞道封閉：
- 完全未掛 Bash matcher，Bash git commit 可直接寫外部 repo 保護分支
- 讀當下 staged 而非推導本次命令會 stage 什麼，add && commit 串接可繞過
- -C 目標含 shell 展開語法時解析失敗即 fail-open

同步工具兩項 fail-open 修復：
- sync-pull --audit 增讀 base sha，正向孤兒分為將被刪除與將保留兩組
- sync-push 無 base 帶 --clean 時中止（三方保護依賴 base_files 非空）

wrap-decision 2.8.0：移植 blog 分支獨有演化（觸發條件兩項、快速+模式
定義、claim-quick-wrap orphan 修復、基礎設施累積型絆腳索）。

新增 error-pattern PC-BAL-015 / PC-BAL-016。

---

## [2.22.1] - 2026-07-29

### Summary
fix: clean 豁免清單依比對維度拆集合; docs: 收尾 並記錄 clean 豁免比對維度錯置

Changes: 1 fix, 1 docs

- fix: clean 豁免清單依比對維度拆集合
- docs: 收尾 並記錄 clean 豁免比對維度錯置

---

## [2.22.0] - 2026-07-29

### Summary
feat: 移除 personal 遮蔽副本並訂定全域覆蓋層正規流程; refactor: 刪除 wrap-decision 孤兒目錄 integration-patterns; fix: 移除 sync-claude-push 已隨 schema 變更失效的漂移檢查 (+9 more)

Changes: 1 feat, 1 refactor, 5 fix, 4 docs, 1 chore

- feat: 移除 personal 遮蔽副本並訂定全域覆蓋層正規流程
- refactor: 刪除 wrap-decision 孤兒目錄 integration-patterns
- fix: 移除 sync-claude-push 已隨 schema 變更失效的漂移檢查
- fix: 改用內容雜湊取代 skill-sync 的版本字串比對
- fix: 修正 error-pattern severity frontmatter/內文分歧
- fix: 遷移 README 7 筆模糊碰撞列一級資料至精確列後移除
- fix: readme_index 支援一 ID 對多檔複合鍵，補列 7 個隱形 pattern
- docs: 記錄 PC-BAL-014 skill 註冊表 session 快取遮蔽檔案系統變更
- docs: personal 覆蓋層的收斂方向與已發生損害
- docs: 校正三項幽靈重編陳述與碰撞登記表脫節
- docs: 記錄 ARCH-BAL-007 非唯一識別符被當主鍵
- chore: 補上 test_error_pattern_severity_audit.py 執行權限

---

## [2.21.1] - 2026-07-27

### Summary
sync .claude configuration

---

## [2.21.0] - 2026-07-27

### Summary
feat: error-pattern README 索引改保守 upsert 並接線; feat: error-pattern README 索引全量 sync 純函式層 + CLI; feat: memory 寫入攔截改為 PreToolUse deny 加改道指引 (+49 more)

Changes: 9 feat, 11 fix, 28 docs, 2 chore, 2 test

- feat: error-pattern README 索引改保守 upsert 並接線
- feat: error-pattern README 索引全量 sync 純函式層 + CLI
- feat: memory 寫入攔截改為 PreToolUse deny 加改道指引
- feat: 刪除 test-timeout-post.py 死碼 + config 白名單納入
- feat: 規則 8 守衛實作依賴型 vs 歷史錨點型判別
- feat: WRAP 觸發綁定至二元處置取捨
- feat: version-tracking-consistency-guard-hook 新增 todolist.yaml 解析失敗偵測
- feat: 新增 doc validate-filenames 檔名慣例驗證
- feat: 擴充 TICKET_EXEMPT_AGENT_TYPES 收錄唯讀常駐審查委員
- fix: skill-shadowing hook 修復 N1 context 送達與 H1/N5 目錄層級靜默失效
- fix: skill-shadowing hook 修正 L1 大小寫偵測與 L3 版本正則
- fix: skill-shadowing hook 改遞迴比對整個目錄
- fix: 修復 wrap-decision/zellij 全域 skill 遮蔽專案版
- fix: 修正 ask_user_question_reminders.py 六處失效路徑引用
- fix: 降級 ticket-quality-gate 失敗出口為 advisory
- fix: 移除 8 個事實判斷型 hook 的 effort=low 短路 + 同步固化測試
- fix: acceptance-gate 誤判 create 命令引號文字為 complete 呼叫致死鎖
- fix: acceptance-gate-hook effort=low 短路不再豁免 complete 命令
- fix: PEP 723 依賴宣告取代 version-tracking hook 的 python3 探測
- fix: validate-filenames 豁免框架約定固定命名文件
- docs: PC-BAL-013 更正 team 訊息路由的事實陳述
- docs: PC-BAL-013 context 中斷誤判為代理人終止
- docs: error-patterns README 的 memory 定位改為排除論述
- docs: 補齊 error-patterns README 索引 148 筆缺漏
- docs: 修正規則 12 依賴型判準的字面矛盾
- docs: AGENT_PRELOAD 規則 12 自我稽核，發現規則本身的字面矛盾
- docs: 多階段分支流落地，memory 目錄清空
- docs: PC-061 / PC-160 防護章改寫指向現行攔截機制
- docs: 清理 error-patterns 內指向不存在 memory 檔的引用
- docs: memory 五檔處置 4/5，餘一檔阻塞於落地位置設計
- docs: 框架檔案禁依賴型 ticket 引用禁令上移至預設載入層
- docs: 移除 memory-capture-guide 與死指標，記錄 PC-BAL-012
- docs: 改寫四處剩餘 memory 目的地表述
- docs: 改寫規則層分流表述為 memory 排除 policy
- docs: PC-160 補 v3 案例——框架落地已在飛行仍寫 memory
- docs: 新增 ARCH-BAL-006 宣告層窄於執行層
- docs: PC-BAL-002 補案例二與比對維度分流
- docs: 新增 PC-BAL-011 + 修正 Layer 2 發現 1
- docs: Recommended 標記適用邊界對稱補述
- docs: IMP-BAL-001 適用範圍擴充至 PostToolUse
- docs: 新增 ARCH-BAL-005 自證式豁免 error-pattern
- docs: 新增 PC-BAL-010 驗證管道對待驗現象不敏感（家族層）
- docs: 新增 PC-BAL-009 測試套件顏色隨 cwd 翻轉
- docs: 新增 ARCH-BAL-004 + spawn
- docs: 修文件範例源頭 + 記錄 診斷修正
- docs: 修正 AGENT_PRELOAD claim 前提衝突 + PC-V1-002 第三變體固化
- docs: 新增 ARCH-BAL-003 白名單判準與成員脫節
- docs: 新增 IMP-BAL-003 稽核器與消費端解析器嚴格度落差
- chore: test_version_tracking_consistency_guard_hook_yaml_parse.py 權限 644 -> 755
- chore: 清除 hook-exclude-list 五個殭屍條目與失效 archived 模式
- test: hook 測試 cwd 無關化 + 防 fixture 殘留污染 repo
- test: 修復 hook 測試三紅燈 + 一無鑑別力測試（測試側）

---

## [2.20.16] - 2026-07-26

### Summary
fix: set-exit-status 冪等取代語意; docs: 完成收尾 + PC-BAL-008 並行 index 危害 + spawn; docs: 記錄 ARCH-BAL-002 識別符雙載體工具只讀一側（book 實證）

Changes: 1 fix, 2 docs

- fix: set-exit-status 冪等取代語意
- docs: 完成收尾 + PC-BAL-008 並行 index 危害 + spawn
- docs: 記錄 ARCH-BAL-002 識別符雙載體工具只讀一側（book 實證）

---

## [2.20.15] - 2026-07-26

### Summary
fix: 框架簡體字清理

Changes: 1 fix

- fix: 框架簡體字清理

---

## [2.20.14] - 2026-07-26

### Summary
docs: 記錄 TEST-BAL-002 測試替身建構路徑分歧（monitor 實證）

Changes: 1 docs

- docs: 記錄 TEST-BAL-002 測試替身建構路徑分歧（monitor 實證）

---

## [2.20.13] - 2026-07-26

### Summary
fix: doc validate 子命令; fix: doc skill 既有測試紅燈修復; docs: 分冊判準 + domain 清單去專案化

Changes: 2 fix, 1 docs

- fix: doc validate 子命令
- fix: doc skill 既有測試紅燈修復
- docs: 分冊判準 + domain 清單去專案化

---

## [2.20.12] - 2026-07-26

### Summary
fix: TRACEABILITY_SCHEMA 三軸補齊; docs: methodology dormant 豁免 + traceability 判準成文; docs: PC-APP-012 防護收編 canonical

Changes: 1 fix, 2 docs

- fix: TRACEABILITY_SCHEMA 三軸補齊
- docs: methodology dormant 豁免 + traceability 判準成文
- docs: PC-APP-012 防護收編 canonical

---

## [2.20.11] - 2026-07-26

### Summary
fix: doc CLI data-contract 接線 + next-id; docs: spec data-contract 防誤用 + 維度 4 降級; docs: PC-BAL-007 實查約束落地

Changes: 1 fix, 2 docs

- fix: doc CLI data-contract 接線 + next-id
- docs: spec data-contract 防誤用 + 維度 4 降級
- docs: PC-BAL-007 實查約束落地

---

## [2.20.10] - 2026-07-25

### Summary
docs: 記錄 PC-BAL-007 並行文件票未交叉驗證的事實漂移（/006 實證）

Changes: 1 docs

- docs: 記錄 PC-BAL-007 並行文件票未交叉驗證的事實漂移（/006 實證）

---

## [2.20.9] - 2026-07-25

### Summary
docs: 記錄 PC-BAL-006 chpwd ls 淹沒被誤診為 CLI 故障（ 驗收重現實證）

Changes: 1 docs

- docs: 記錄 PC-BAL-006 chpwd ls 淹沒被誤診為 CLI 故障（ 驗收重現實證）

---

## [2.20.8] - 2026-07-25

### Summary
docs: 記錄 IMP-BAL-002 sync-pull 未知參數推進 base SHA 缺陷（framework issue #18）

Changes: 1 docs

- docs: 記錄 IMP-BAL-002 sync-pull 未知參數推進 base SHA 缺陷（framework issue #18）

---

## [2.20.7] - 2026-07-25

### Summary
docs: 記錄 IMP-BAL-001 PreToolUse 提前 emit stdout 被 exit 2 丟棄模式

Changes: 1 docs

- docs: 記錄 IMP-BAL-001 PreToolUse 提前 emit stdout 被 exit 2 丟棄模式

---

## [2.20.6] - 2026-07-25

### Summary
fix: lag 警告延後 emit 至 PC-019 判定後，四路徑零丟失

Changes: 1 fix

- fix: lag 警告延後 emit 至 PC-019 判定後，四路徑零丟失

---

## [2.20.5] - 2026-07-25

### Summary
sync .claude configuration

---

## [2.20.4] - 2026-07-25

### Summary
fix: 警告升 additionalContext + lag 超閾值 deny; docs: version-bootstrap Step 2.6 資料契約產出 + domain-map §3 契約引用連結欄; docs: 建立 data-contract-template 模板 + doc SKILL.md 註冊 (+2 more)

Changes: 1 fix, 4 docs

- fix: 警告升 additionalContext + lag 超閾值 deny
- docs: version-bootstrap Step 2.6 資料契約產出 + domain-map §3 契約引用連結欄
- docs: 建立 data-contract-template 模板 + doc SKILL.md 註冊
- docs: 建立 data-layer-contract-methodology 方法論 + 索引註冊
- docs: domain-map 補標實作狀態欄 + 修正目標路徑

---

## [2.20.3] - 2026-07-24

### Summary
fix: doc skill + saffron agent 加 domain-map bundle 存在性驗證（PC-APP-012 防護）

Changes: 1 fix

- fix: doc skill + saffron agent 加 domain-map bundle 存在性驗證（PC-APP-012 防護）

---

## [2.20.2] - 2026-07-24

### Summary
docs: domain-map 模板和 9 個既有 map 補標 bundle 實作狀態欄; docs: PC-APP-012 domain-map 未實作 bundle 衍生不可執行 ticket; chore: pull .claude 更新（上游 e41fd80）

Changes: 2 docs, 1 chore

- docs: domain-map 模板和 9 個既有 map 補標 bundle 實作狀態欄
- docs: PC-APP-012 domain-map 未實作 bundle 衍生不可執行 ticket
- chore: pull .claude 更新（上游 e41fd80）

---

## [2.20.1] - 2026-07-23

### Summary
chore: skill 庫雙向同步 + 新增 neurodivergent-output skill

Changes: 1 chore

- chore: skill 庫雙向同步 + 新增 neurodivergent-output skill

---

## [2.20.0] - 2026-07-23

### Summary
feat: domain-layer import 方向 lint hook; feat: /spec validate domain 覆蓋閘門 + 收掛; feat: 測試規劃消費 domain-map 不變式（兩軸測試設計） (+15 more)

Changes: 5 feat, 2 refactor, 4 fix, 4 docs, 3 chore

- feat: domain-layer import 方向 lint hook
- feat: /spec validate domain 覆蓋閘門 + 收掛
- feat: 測試規劃消費 domain-map 不變式（兩軸測試設計）
- feat: version-bootstrap Step 2.5 Domain 規劃 + doc saas 調和
- feat: domain-map-template.md + doc skill 五種文件類型註冊
- refactor: 中立化 framework 判準本體的專屬 domain 不變式
- refactor: domain-map-template 去除專案專屬細節提升可重用性
- fix: 校準 observability-rules AppLogger → developer.log
- fix: phase4-hook M1 regex 不再誤傷標準章節名
- fix: multi-round Round 3 修正 + spawn 延伸票
- fix: multi-round Round 2 修正（含 gate 假通過致命 bug）
- docs: 接線 domain map outbound 反向引用
- docs: TEST-BAL-001 理想化 fixture 遮蔽 validator 假通過
- docs: domain-bundle-mapping 方法論
- docs: PC-BAL-005 phase4-hook 觸發詞誤傷標準章節名
- chore: extend domain-bundle-mapping for multi-aggregate + command-side
- chore: ARCH-BAL-001 Layer 2 潤飾（定語堆疊拆句）
- chore: domain map 定案 + 四視角審查 + ARCH-BAL-001 + 防護票

---

## [2.19.4] - 2026-07-21

### Summary
chore: pull .claude 更新（上游 5ec670b）

Changes: 1 chore

- chore: pull .claude 更新（上游 5ec670b）

---

## [2.19.3] - 2026-07-21

### Summary
chore: pull .claude 更新（上游 680073cf）

Changes: 1 chore

- chore: pull .claude 更新（上游 680073cf）

---

## [2.19.2] - 2026-07-20

### Summary
feat: depends_on schema 宣告與 version-bootstrap 權威來源修正

---

## [2.19.1] - 2026-07-20

### Summary
feat: doc CLI 模板打包修復、CLI 子欄位寫入路徑、schema 一致性檢查與派發 context 品質規範

---

## [2.19.0] - 2026-07-20

### Summary
feat: 建立 schema 清單一致性檢查與驗證器過期判斷規則; feat: 移植 envelope 抑制邏輯至 cli-error-feedback-hook; feat: 註冊 pre-test-scan hook，刪除 superseded checkpoint hook (+5 more)

Changes: 3 feat, 2 fix, 2 docs, 1 chore

- feat: 建立 schema 清單一致性檢查與驗證器過期判斷規則
- feat: 移植 envelope 抑制邏輯至 cli-error-feedback-hook
- feat: 註冊 pre-test-scan hook，刪除 superseded checkpoint hook
- fix: 補列三份 _SCHEMA_SECTION_NAMES 的 Spawn Requests 成員
- fix: 改用真實檔案取代失效 mock，4 項紅燈轉綠
- docs: 記錄越層建票模式並新增載體選擇閘門
- docs: 記錄合併遺漏子功能但檔頭宣稱完整的錯誤模式
- chore: 從 skill 庫拉取 compositional-writing →

---

## [2.18.3] - 2026-07-20

### Summary
docs: 新增 error-pattern 專案代號 BAL 與 PC-BAL-001（驗證端清單過期誤判 canonical 結構）

---

## [2.18.2] - 2026-07-20

### Summary
sync .claude configuration

---

## [2.18.1] - 2026-07-20

### Summary
fix: 新增靜默佔位偵測到 version-release 佔位掃描器; fix: 修復 version-release 下一版本候選掃描窗口越界誤傷 tech_debt; fix: 修復 version-release 安裝版 CLI 跨 skill import 斷裂 (+3 more)

Changes: 4 fix, 2 chore

- fix: 新增靜默佔位偵測到 version-release 佔位掃描器
- fix: 修復 version-release 下一版本候選掃描窗口越界誤傷 tech_debt
- fix: 修復 version-release 安裝版 CLI 跨 skill import 斷裂
- fix: skill-sync push 排除清單補 hook-logs 目錄
- chore: ux-interaction-feedback 升級替換為 ux-design-evaluation（skill-sync pull）
- chore: skill-sync pull compositional-writing + multi-round-review 1.10.1

---

## [2.18.0] - 2026-07-17

### Summary
feat: complete 阻擋訊息加入 type-aware 內容引導 note; feat: create placeholder 依 ticket type 差異化引導文字; fix: spec_reference_checker 改讀兩份 SPEC 登錄簿聯集

Changes: 2 feat, 1 fix

- feat: complete 阻擋訊息加入 type-aware 內容引導 note
- feat: create placeholder 依 ticket type 差異化引導文字
- fix: spec_reference_checker 改讀兩份 SPEC 登錄簿聯集

---

## [2.17.0] - 2026-07-15

### Summary
feat: complete cascade 新增 blockedBy 反向掃描解鎖機制; feat: Phase 4 審查證據 WARNING hook + 規則 2 覆蓋修正; feat: 實作 doc uc acceptance-check CLI + dispatch-validate 規則 5 (+18 more)

Changes: 8 feat, 5 fix, 5 docs, 3 chore

- feat: complete cascade 新增 blockedBy 反向掃描解鎖機制
- feat: Phase 4 審查證據 WARNING hook + 規則 2 覆蓋修正
- feat: 實作 doc uc acceptance-check CLI + dispatch-validate 規則 5
- feat: 實作 UC fingerprint 漂移偵測 CLI + PostToolUse hook
- feat: context_bundle_extractor UC 自動注入
- feat: uc CLI trace 截斷分組 + 錯誤訊息 actionable + except 觀測性
- feat: 實作 uc-reference-validation-hook.py（PreToolUse UC 引用驗證，WARNING-only）
- feat: 實作 doc skill uc list/verify/trace/context 子命令群組
- fix: get_uc_summary 非標準 UC 結構容錯
- fix: test_stop_hook 5 測試 project_root 隔離修復
- fix: UC 掃描 token 變體/豁免路徑/常數治理 hardening
- fix: uc hook 補 MultiEdit 提取分支 + settings 註冊
- fix: uc verify 壞路徑/空白名單 fail-fast exit 2
- docs: quality-baseline 規則 2 補充非 TDD 流程覆蓋
- docs: UC 規範實作對齊 + 框架碼 ticket ID 抽象化
- docs: 平行審查 UC 治理交付——建 ~072 + IMP-APP-005
- docs: 補完 doc SKILL.md frontmatter uc 能力宣告
- docs: 新增 PC-APP-011 驗收 pattern 盲區 + IMP-APP-004 pipeline exit 假守衛
- chore: pre-dispatch — ticket 分析 + hook 權限修正
- chore: redirect 派發反模式禁令文件化
- chore: 為 install-skill-clis.py 補執行位元

---

## [2.16.0] - 2026-07-14

### Summary
feat: ux-interaction-feedback Skill 補畫面級回饋 + spinner/skeleton 判準 + 去專案化; feat: 新增 ux-interaction-feedback Skill（三層回饋模型 + 按鈕狀態 + 時間門檻）; feat: version-release check 新增佔位掃描（WARNING only） (+5 more)

Changes: 3 feat, 1 fix, 3 docs, 1 chore

- feat: ux-interaction-feedback Skill 補畫面級回饋 + spinner/skeleton 判準 + 去專案化
- feat: 新增 ux-interaction-feedback Skill（三層回饋模型 + 按鈕狀態 + 時間門檻）
- feat: version-release check 新增佔位掃描（WARNING only）
- fix: ux-interaction-feedback Skill 三輪審查修法（9 finding）
- docs: 新增 PC-APP-010 code 杜撰 UC- 前綴偽需求 ID
- docs: DI 架構規格化 + 可觀測性規則 5 落地
- docs: 發版前實機冒煙驗證清單三層結構
- chore: manifest APP 對照對帳完成 + PC-APP-009 錯誤模式記錄

---

## [2.15.1] - 2026-07-11

### Summary
chore: 傳播 5 個 dart-prefixed skill 遷移的刪除（清理 17 個遠端孤兒）

---

## [2.15.0] - 2026-07-11

### Summary
feat: spawn_request_checker 區分三種未處理成因的診斷訊息; feat: 遷移 security-review 為 dart-security-review; feat: 遷移 style-guardian 為 dart-style-guardian（含 hook 配置同步） (+32 more)

Changes: 5 feat, 4 refactor, 6 fix, 15 docs, 5 chore

- feat: spawn_request_checker 區分三種未處理成因的診斷訊息
- feat: 遷移 security-review 為 dart-security-review
- feat: 遷移 style-guardian 為 dart-style-guardian（含 hook 配置同步）
- feat: style-guardian 新增原生元件直用偵測規則（WARNING 模式）
- feat: 掃描器新增範例佔位偵測與歷史封存排除
- refactor: 遷移 i18n-checker 為 dart-i18n-checker
- refactor: 遷移 test-async-guardian 為 dart-test-async-guardian
- refactor: 補上 provider-architecture 遷移遺漏的引用更新
- refactor: 遷移 provider-architecture 為 dart-provider-architecture
- fix: 補回 dart-style-guardian 內容變更（並行 commit race 遺漏）
- fix: 修正規則檔憑空引用不存在的 IMP-APP-004
- fix: 移除框架檔案中的專案 ticket ID（reference-stability 規則 8）
- fix: 落地 worktree gen-l10n 防護，納 lib/l10n/generated/ 入版控
- fix: 對照實驗定案 worktree 全套件不可信 + 建 3 票 + IMP-APP-003
- fix: 修復 .claude/ 活文件 25 筆真失效引用
- docs: 新增 PC-APP-008 外部 API 測資虛構防護 + 規則 D5
- docs: 建立 dart-domain-modeling skill + parsley 觸發引用
- docs: 定義不可靠斷言判準 + Dart/Flutter 落地規則 D1-D4
- docs: 新增 PC-APP-007 spawn request 合併缺陷
- docs: parallel-dispatch 增補 named agent vs 一般 subagent 選用準則
- docs: IMP-APP-002 補記第六起同族案例（spec 層格式假設無實證， 修正）
- docs: 30 秒/1 頁 stale 定位引用全量 sweep（21 檔 29 處）
- docs: 方法論 元件文字歸屬判準 + README 定位反轉同步
- docs: 方法論 多輪審查 R3 修正 + outbound 接線收官
- docs: 方法論 多輪審查 R2 修正 17 項
- docs: 方法論 多輪審查 R1 修正 15 項
- docs: 元件庫雙向約束框架執法三落地
- docs: 方法論 補命名判準與形態因素先決 + saas skill 缺口票
- docs: 元件庫雙向約束框架執法評估 + 方法論用語修正
- docs: 元件庫雙向約束方法論 （L1 通用原則）
- chore: complete ANA — openBD + NDL Search 日本書目 API 整合設計
- chore: handoff → （openBD + NDL Search 日本書目 API 整合）
- chore: Worktree 隔離從「強制」改為「風險分級」（ 方案 C 分段採納）
- chore: 清理 parallel-dispatch.md 2 處依賴型 ticket ID 引用（ 結論落地）
- chore: 建票修 live 測試 not-found 斷言的 429 鑑別缺陷

---

## [2.14.0] - 2026-07-09

### Summary
feat: 建立 reference-stability 規則 8 強制 hook; feat: 建立 doc skill tracking_schema.py SSOT + conformance test; fix: test_update.py fixture 改從 SSOT 生成（list 格式） (+7 more)

Changes: 2 feat, 6 fix, 2 chore

- feat: 建立 reference-stability 規則 8 強制 hook
- feat: 建立 doc skill tracking_schema.py SSOT + conformance test
- fix: test_update.py fixture 改從 SSOT 生成（list 格式）
- fix: hook 範例改合成 ID 避免規則8自我違反
- fix: status.py 改 list iterate 修復對真實檔 crash
- fix: create.py proposals dict→list + confirmed→confirmed_at + 引用 SSOT
- fix: create.py 頂層 last_updated 鍵與真實 schema 對齊
- fix: 移除 _sync_tracking_yaml 頂層 last_updated 鍵
- chore: doc skill 框架碼 ticket ID 最終 sweep（reference-stability 規則 8）
- chore: batch_init.py traceability 頂層鍵引用 TRACEABILITY_SCHEMA

---

## [2.13.0] - 2026-07-08

### Summary
feat: 實作提案 confirmed 時 target_version 註冊 todolist 的源頭引導; feat: guard 增補版本目錄缺 main worklog 偵測; feat: guard 增補 confirmed 提案 target_version 與 todolist 註冊對賬 (+14 more)

Changes: 4 feat, 6 fix, 3 docs, 4 chore

- feat: 實作提案 confirmed 時 target_version 註冊 todolist 的源頭引導
- feat: guard 增補版本目錄缺 main worklog 偵測
- feat: guard 增補 confirmed 提案 target_version 與 todolist 註冊對賬
- feat: ticket migrate 新增版本合法性守衛
- fix: confirmed 欄位名對齊真實 schema confirmed_at
- fix: _sync_tracking_yaml 相容 proposals-tracking.yaml list 結構
- fix: list 統計與截斷顯示分離（total_stats 全量統計）
- fix: 修復 activate_next_planned_version 版本推進選擇防護
- fix: 阻斷框架 v2.x tags 混入 APP repo
- fix: 修復 version-tracking-consistency-guard 幽靈版本誤報
- docs: shutdown_request 驗證狀態升級為單層已驗證（實機 8/8）
- docs: 落地 idle agent 三態模型與回收 SOP（ ANA 三處落地）
- docs: 新增 IMP-APP-002 regex 解析多條目檔案未以條目邊界為先
- chore: shutdown 8/8 直接驗證 + SR-1 轉 （IMP-APP-002 第五起）
- chore: 驗收收尾——SR-2 轉 + IMP-APP-002 補第四起案例
- chore: / 驗收收尾——SR-1 轉 + IMP-APP-002 補第三起案例
- chore: pull .claude 更新（上游 6b4450666ed6）

---

## [2.12.0] - 2026-07-05

### Summary
feat: ticket CLI mutation self-verify 輸出; feat: Stop hook confabulation 事後審計; feat: batch annotate 130 memory backlog (+42 more)

Changes: 16 feat, 1 refactor, 5 fix, 18 docs, 5 chore

- feat: ticket CLI mutation self-verify 輸出
- feat: Stop hook confabulation 事後審計
- feat: batch annotate 130 memory backlog
- feat: version-release memory 升級稽核 check
- feat: dashboard 自動歸檔 stale pending handoff
- feat: emit protocol_version 至新建票 frontmatter
- feat: 新增 create --parent 時 children 數 warning
- feat: 實作 runqueue/list type 權重排序與 type 標籤顯示
- feat: rename Exit Status body key status → exit_status
- feat: enum-gate 切換 deny 模式
- feat: memory promote/scan 升級工具核心
- feat: stale-list 追加 stale in-progress 章節與 release 提示
- feat: 派發身份前移——dispatch hook 條件式綁定 + 模板 claim --as 強制
- feat: lifecycle 狀態轉移矩陣接入驗證閘
- feat: save_ticket 落盤前枚舉驗證閘
- feat: 枚舉 SSOT 收斂 + argparse choices 封口
- refactor: import _CATEGORY_DIRS from allocator (T1 SSOT)
- fix: frontmatter YAML 解析 graceful 處理 malformed 資料
- fix: main-thread-edit-restriction-hook 改用 lib import 取代已刪除的 hook_utils
- fix: 測試套件 todolist 環境依賴隔離
- fix: create --parent 無條件繼承父票版本
- fix: 移除 Write matcher 內 style-guardian-hook 重複註冊
- docs: 規則 6 補 error-pattern 記錄授權——判斷值得即做，不需請求用戶確認
- docs: 補 .3 confabulation 案例 + 防護 F + 建 enforcement 升級評估票
- docs: basil 審查修正——hook docstring/路徑表副本化 + 載體地圖版本行/受眾欄
- docs: 分流語意引用點同步——載體地圖（含補 user-level 條目）+ pm-role 路由 + reminder hook 文案
- docs: IMP-V1-006 大小寫不敏感 fs Edit 成功 vs git pathspec 失敗（捕獲時分流直寫 canonical）+ 檔名慣例追蹤票
- docs: basil 審查修正——升級後處理對齊規則 7 升級即搬家 + 情境 B 消除延後語意
- docs: 錯誤學習知識捕獲時分流——規則 7 語意前移 + 鏡像/skill/決策樹四檔同步
- docs: PC-092 補 v3 案例（PM 裸 commit 掃入 subagent 暫存檔）
- docs: 套用 Layer 2 審查修正（2 Warning）
- docs: context 充足度閘門三機制分工邊界
- docs: P 階段新增早期警訊條款
- docs: 新增關鍵禁令附最小正反例手法條款
- docs: 新增過度設計四反模式條目
- docs: 新增依賴引入紀律
- docs: 新增最小變更紀律（Surgical Changes）
- docs: When 提及 vs blockedBy 誤判率量測定案——零機制慣例落 field-semantics
- docs: SKILL.md 有效區段值對齊 10 章正典 + spawn
- docs: ticket 系統自我描述模型修正
- chore: 記錄 gate bypass 語意載體替換錯誤模式
- chore: HookCheck 自動修正 test_dispatch_record_identity_binding.py 執行權限 (IMP-054)
- chore: metadata sync post-completion
- chore: pull .claude 更新（上游 f6b5d50bcc2d）
- chore: 測試檔加執行權限（HookCheck 自動修正 IMP-054）

---

## [2.11.1] - 2026-07-03

### Summary
chore: multi-round-review 1.3.0 -> 1.4.1（skill 庫拉取，新增 minimum-three-rounds 原則文件）

Changes: 1 chore

- chore: multi-round-review 1.3.0 -> 1.4.1（skill 庫拉取，新增 minimum-three-rounds 原則文件）

---

## [2.11.0] - 2026-07-03

### Summary
feat: claim --as 自動推導 tdd_phase + phase 手動覆蓋保護（F4 接線）; feat: 自檢結果子章節升 CLI 層 gate 阻擋（IMP/ANA，判定邏輯與 warning 共用單一來源，F7 執法升級）; feat: version-bootstrap 跨提案依賴檢查 + 移版硬耦合盤點 SOP（ 模式固化） (+20 more)

Changes: 10 feat, 4 fix, 6 docs, 3 test

- feat: claim --as 自動推導 tdd_phase + phase 手動覆蓋保護（F4 接線）
- feat: 自檢結果子章節升 CLI 層 gate 阻擋（IMP/ANA，判定邏輯與 warning 共用單一來源，F7 執法升級）
- feat: version-bootstrap 跨提案依賴檢查 + 移版硬耦合盤點 SOP（ 模式固化）
- feat: spec API surface 完整性檢核（啟發式提醒，SPEC-014 v1.1 缺口回歸驗證，F5 防護）
- feat: spec 版本一致性 SessionStart hook — 抓 8 個既有漂移，spawn （F2 防護）
- feat: 建票 SPEC 引用驗證 — traceability.yaml 對照警告（F1 防護）
- feat: version-release check 可觀測性強化 — 配置載入揭露 + 跳過標籤名實對齊
- feat: version-tracking guard hook 擴充第五、六類偵測
- feat: close CLI resolved_by 驗證強化 — 依 reason 分歧驗證 + 延後語意攔截
- feat: 新增版本追蹤一致性守衛 session-start hook
- fix: dispatch_recommender 死路徑修復 + registry tdd_phases 補齊（fennel/thyme phase3b）+ cinnamon phase4b→phase4 對齊
- fix: acceptance gate 同命令鏈滯後誤報 — 偵測降級標記 [--]（F6 修復，24 測綠）
- fix: check_technical_debt_status 依 worklog_path_pattern 解析 nested 票目錄
- fix: 修復 version-release 版本生命週期推進斷鏈
- docs: dispatch template 收尾義務標準段（set-acceptance + 自檢子章節，F3/F7 供給側）
- docs: IMP-V1-005 依 Layer 2 審查修正 — 偵測判據獨立成章 + IMP-046 定位措辭對齊 + 標點
- docs: PROP-010 移 節點決策 + 建 _flags schema 定形票 + IMP-V1-005 error-pattern
- docs: agent-dispatch-template 補 worktree 快照過舊防護 SOP
- docs: PC-MON-002 必填不等於有效 — CLI 欄位缺格式/存在性驗證
- docs: PC-MON-001 防護落地於可繞過執行點導致復發 + 建 守衛 hook 票
- test: hooks 測試機械性缺陷修復 — LIB_DIR/patch target 8 檔 + CLAUDE_PROJECT_DIR fixture 補遮蔽紅燈；15f/59e → 0f/0e（3047 passed）
- test: dispatch validation 測試 fixture mock 化 — 移除上游 ticket ID 依賴（殘留 1 處為說明註解）
- test: stale 斷言同步現行設計 — 邊界測試改 config.json + staleness 清單移除已遷移 shim（ticket/worktree）

---

## [2.10.1] - 2026-07-02

### Summary
fix: exec-bit 還原網補 scripts/ 缺口（install-skill-clis Permission denied）; chore: pull .claude 更新（上游 51b471b）

Changes: 1 fix, 1 chore

- fix: exec-bit 還原網補 scripts/ 缺口（install-skill-clis Permission denied）
- chore: pull .claude 更新（上游 51b471b）

---

## [2.10.0] - 2026-07-02

### Summary
feat: 完成 CC release 全量評估主票 — .7 採用 respondToBashCommands: false; fix: settings.json Task/Agent matcher 收斂; fix: 修復 2 hook 內部 tool_name 字面守衛失效（Task→Agent 改名） (+4 more)

Changes: 1 feat, 2 fix, 4 docs

- feat: 完成 CC release 全量評估主票 — .7 採用 respondToBashCommands: false
- fix: settings.json Task/Agent matcher 收斂
- fix: 修復 2 hook 內部 tool_name 字面守衛失效（Task→Agent 改名）
- docs: 升級 IMP-V1-004 error-pattern — hook 字面守衛 vs matcher 別名漂移
- docs: 修正 chrome-extension-mcp-debug skill 工具名漂移
- docs: WRAP 分析落地 — Tool(param:value) 改知識註記、.7 結論待授權
- docs: CC release 2.1.173-2.1.198 全量影響評估與落地

---

## [2.9.1] - 2026-07-02

### Summary
chore: untrack skills/*/uv.lock（已被 *.lock gitignore 涵蓋）

Changes: 1 chore

- chore: untrack skills/*/uv.lock（已被 *.lock gitignore 涵蓋）

---

## [2.9.0] - 2026-07-02

### Summary
feat: 新增同義詞擴展去重機制（issue #14 選項 A）; docs: 整合 Workflow vs Agent 決策路由到 decision-tree.md; chore: 執行類代理人模型降級 inherit → sonnet (+1 more)

Changes: 1 feat, 1 docs, 2 chore

- feat: 新增同義詞擴展去重機制（issue #14 選項 A）
- docs: 整合 Workflow vs Agent 決策路由到 decision-tree.md
- chore: 執行類代理人模型降級 inherit → sonnet
- chore: pull .claude 更新（上游 4535e3b）

---

## [2.8.5] - 2026-07-01

### Summary
fix: 移除 .gitignore 對 sample_events.jsonl 的錯誤排除; chore: 新增 PC-APP-006 錯誤模式（.gitignore 排除測試 fixture）

Changes: 1 fix, 1 chore

- fix: 移除 .gitignore 對 sample_events.jsonl 的錯誤排除
- chore: 新增 PC-APP-006 錯誤模式（.gitignore 排除測試 fixture）

---

## [2.8.4] - 2026-07-01

### Summary
fix: 同步孤兒檔 sample_events.jsonl 測試 fixture

---

## [2.8.3] - 2026-07-01

### Summary
feat: 新增 design-system-spec-template.md 範本

---

## [2.8.2] - 2026-06-29

### Summary
sync .claude configuration

---

## [2.8.1] - 2026-06-26

### Summary
fix: skill-sync push 排除 __pycache__ 目錄; chore: skill-sync pull 自動版本比對 + 批量拉取 3 個更新 skill; chore: pull .claude 更新（上游 543ce90d）

Changes: 1 fix, 2 chore

- fix: skill-sync push 排除 __pycache__ 目錄
- chore: skill-sync pull 自動版本比對 + 批量拉取 3 個更新 skill
- chore: pull .claude 更新（上游 543ce90d）

---

## [2.8.0] - 2026-06-26

### Summary
feat: project-init 對 ticket/doc/worktree 改走 shim installer

Changes: 1 feat

- feat: project-init 對 ticket/doc/worktree 改走 shim installer

---

## [2.7.2] - 2026-06-25

### Summary
docs: WINDOWS-NOTES 補 CLI shim Windows 相容章節

Changes: 1 docs

- docs: WINDOWS-NOTES 補 CLI shim Windows 相容章節

---

## [2.7.1] - 2026-06-25

### Summary
docs: 落地流程教訓 PC-APP-004/005 + ARCH-007 觸發時機

Changes: 1 docs

- docs: 落地流程教訓 PC-APP-004/005 + ARCH-007 觸發時機

---

## [2.7.0] - 2026-06-25

### Summary
feat: guard hook 偵測 cwd-resolving shim 即略過; feat: 新增 cwd-resolving CLI shim installer（取代 uv tool install）; docs: 新增 ARCH-APP-002 uv tool install 全域 namespace 碰撞 (+1 more)

Changes: 2 feat, 1 docs, 1 chore

- feat: guard hook 偵測 cwd-resolving shim 即略過
- feat: 新增 cwd-resolving CLI shim installer（取代 uv tool install）
- docs: 新增 ARCH-APP-002 uv tool install 全域 namespace 碰撞
- chore: pull .claude 更新（上游 62c2ee388051）

---

## [2.6.0] - 2026-06-25

### Summary
feat: push 版本比對提示 + IMP-MON-003 error-pattern; feat: pull 不帶名稱時批次更新已安裝 skill（）; fix: SKILL.md 引導更新為前綴號格式和通用類別

Changes: 2 feat, 1 fix

- feat: push 版本比對提示 + IMP-MON-003 error-pattern
- feat: pull 不帶名稱時批次更新已安裝 skill（）
- fix: SKILL.md 引導更新為前綴號格式和通用類別

---

## [2.5.0] - 2026-06-25

### Summary
feat: sync-push 自動檢查 skill 庫版本 drift（）; feat: basil 升級為 universal_lens 全情境常駐; feat: create 加自動 ID 分配 + domain 推導（） (+19 more)

Changes: 7 feat, 5 refactor, 8 fix, 2 chore

- feat: sync-push 自動檢查 skill 庫版本 drift（）
- feat: basil 升級為 universal_lens 全情境常駐
- feat: create 加自動 ID 分配 + domain 推導（）
- feat: checklist enforcement 加建議值引導（）
- feat: full overlay 加 confirm 阻擋機制（）
- feat: clean_stale_files 加三方比對防護（）
- feat: rmtree 全量替換改為 overlay + diff preview（）
- refactor: public API 去除 _ prefix（）
- refactor: 提取 create_reporter.py 從 create.py（）
- refactor: 提取 duplicate_detector.py 從 create.py（）
- refactor: ana_spawn_consistency_checker typing 統一為內建泛型（）
- refactor: 提取 _should_skip_clean_file 共用 helper（）
- fix: 移除常駐委員加入情境的冗餘列舉（A-G）
- fix: 移除 basil opt-out 機制（）
- fix: 並行審查修正 — dead import 清除 + 用字修正（W4 Phase 3）
- fix: 情境表 Agent 數更新為 3+2（含常駐 linux + basil）
- fix: 禁止自創不行動/排除類別（）
- fix: 並行審查修復 — 安全 bug + dead code + 簡化
- fix: acceptance-gate spawn 計數加行級豁免（）
- fix: 恢復被 sync-pull 誤刪的 compositional-writing hooks（1037 行）
- chore: bump SKILL.md to
- chore: W3 批量完成 — known-limitation 標記 + 語意差異文件化

---

## [2.4.3] - 2026-06-25

### Summary
chore: basil-writing-critic 對齊 compositional-writing

Changes: 1 chore

- chore: basil-writing-critic 對齊 compositional-writing

---

## [2.4.2] - 2026-06-25

### Summary
sync .claude configuration

---

## [2.4.1] - 2026-06-25

### Summary
chore: pull multi-round-review 版本號更新（1.0.0）; chore: pull 寫作 skill 更新（compositional-writing + multi-round-review）; chore: pull .claude 更新（上游 cb11e8a3）

Changes: 3 chore

- chore: pull multi-round-review 版本號更新（1.0.0）
- chore: pull 寫作 skill 更新（compositional-writing + multi-round-review）
- chore: pull .claude 更新（上游 cb11e8a3）

---

## [2.4.0] - 2026-06-25

### Summary
feat: sync-pull post-sync 自動登記 Hook（hook-registry.yaml）; fix: project-init onboard 三項 false positive 修正; docs: 新增 error-pattern PC-V1-013（lenient build 驗證遮蔽 prod gate） (+3 more)

Changes: 1 feat, 1 fix, 2 docs, 2 chore

- feat: sync-pull post-sync 自動登記 Hook（hook-registry.yaml）
- fix: project-init onboard 三項 false positive 修正
- docs: 新增 error-pattern PC-V1-013（lenient build 驗證遮蔽 prod gate）
- docs: agent-dispatch-template 補 append-log 收尾持久化驗證準則
- chore: 登記 7 個通用 Hook + 排除 3 個語言專屬 Hook
- chore: pull .claude 更新（upstream ）

---

## [2.3.0] - 2026-06-25

### Summary
feat: lib/ 吸收 hook_utils 獨有函式成為單一 SSOT; refactor: 全 consumer import hook_utils→lib 並移除 hook_utils/; fix: 清理 bare git_utils import 殘留 + lib script-mode sys.path (+2 more)

Changes: 1 feat, 1 refactor, 2 fix, 1 docs

- feat: lib/ 吸收 hook_utils 獨有函式成為單一 SSOT
- refactor: 全 consumer import hook_utils→lib 並移除 hook_utils/
- fix: 清理 bare git_utils import 殘留 + lib script-mode sys.path
- fix: 修復 hook-health-monitor.py SessionStart str/Path 型別錯誤
- docs: 新增 IMP-APP-001 get_project_root 雙實作型別分歧

---

## [2.2.0] - 2026-06-24

### Summary
feat: 新增 skill-sync 至 uv tool staleness 監控; chore: pull .claude 更新（上游 7df1b31）

Changes: 1 feat, 1 chore

- feat: 新增 skill-sync 至 uv tool staleness 監控
- chore: pull .claude 更新（上游 7df1b31）

---

## [2.1.4] - 2026-06-24

### Summary
fix(tests): 追蹤 dispatch stats 測試 fixture sample_events.jsonl（修正 *.jsonl 規則誤殺）

---

## [2.1.3] - 2026-06-24

### Summary
fix(hooks): main hook sys.path 對齊 W2010 正規化範本 + 落地 Phase 2 條件式判斷/FR↔Ticket 覆蓋矩陣/spec 維度 3a3b 框架增強

---

## [2.1.2] - 2026-06-24

### Summary
fix: 修復 version.py 衝突解決遺漏的 docstring 和 import; chore: pull .claude 更新（上游 3c0445ab77b4）

Changes: 1 fix, 1 chore

- fix: 修復 version.py 衝突解決遺漏的 docstring 和 import
- chore: pull .claude 更新（上游 3c0445ab77b4）

---

## [2.1.1] - 2026-06-24

### Summary
sync .claude configuration

---

## [2.1.0] - 2026-06-24

### Summary
feat: sync-pull post-sync 告警 settings.local.json 含 hook; feat: hook-completeness --fix opt-in prune 幽靈 local hook; feat: sync-pull post-sync hook import 驗證 (+15 more)

Changes: 4 feat, 2 refactor, 7 fix, 5 docs

- feat: sync-pull post-sync 告警 settings.local.json 含 hook
- feat: hook-completeness --fix opt-in prune 幽靈 local hook
- feat: sync-pull post-sync hook import 驗證
- feat: test-hook-imports.sh 一鍵 hook import 煙霧測試
- refactor: lib/ 內 from hook_utils import 正規化
- refactor: 清理 hooks/lib 文字殘留 + 刪殘留目錄
- fix: dashboard 重用已載入 tickets 消除冗餘 subprocess
- fix: staleness 警告排除 trigger_bound ticket
- fix: 修 lib/tests 16 個 stale patch 目標
- fix: 修 scripts/tests 2 個 stale 測試
- fix: 修 test_dispatch_stats.py 38 errors（雙根因）
- fix: .gitignore 補齊 sync-skills.yaml + git rm --cached untrack
- fix: skill-sync SKILL.md 補齊 YAML frontmatter + 建立 issue #10 追蹤 tickets
- docs: cbm MCP namespace 已曝光於 ToolSearch，更新工具參考
- docs: 固化框架 hook 單一註冊來源原則於 PC-148
- docs: 新增 PC-V1-012 防護置於便利攔截介面而非變異源頭
- docs: hook sys.path 標準模板文件
- docs: sync-pull breaking change consumer checklist

---

## [2.0.1] - 2026-06-23

### Summary
chore: VERSION bump to 2.0.0 (align with framework breaking change)

Changes: 1 chore

- chore: VERSION bump to 2.0.0 (align with framework breaking change)

---

## [1.62.0] - 2026-06-23

### Summary
feat: sync-push/pull 新增 skill 版本 diff 摘要

Changes: 1 feat

- feat: sync-push/pull 新增 skill 版本 diff 摘要

---

## [1.61.2] - 2026-06-23

### Summary
chore: 補齊 8 個 skill 版本號

Changes: 1 chore

- chore: 補齊 8 個 skill 版本號

---

## [1.61.1] - 2026-06-23

### Summary
docs: IMP-V1-003 補充 復發案例——scripts/ 遺漏 + 擴充預防措施

Changes: 1 docs

- docs: IMP-V1-003 補充 復發案例——scripts/ 遺漏 + 擴充預防措施

---

## [1.61.0] - 2026-06-23

### Summary
feat: ticket CLI 全完成版本偵測 warning; feat: TDD 紅綠燈計數改用結構化 JSON 輸出; feat: identity-guard telemetry 新增 caller_type 欄位 (+11 more)

Changes: 3 feat, 2 refactor, 5 fix, 3 docs, 1 chore

- feat: ticket CLI 全完成版本偵測 warning
- feat: TDD 紅綠燈計數改用結構化 JSON 輸出
- feat: identity-guard telemetry 新增 caller_type 欄位
- refactor: merge hooks/lib/ into lib/
- refactor: migrate 8 hooks to skill directories
- fix: sync scripts import 路徑對齊 lib 合併（ 遺漏）
- fix: update_todolist 支援不帶引號的 YAML status 格式
- fix: 修正搬移回歸——test import 路徑 sync_exclude_manifest → lib.sync_exclude_manifest
- fix: 修正 version-release-guard-hook sys.path（搬移後 hook_io import 失敗）
- fix: update sys.path and test imports for migrated hooks
- docs: --as 轉強制重評裁決——維持 warn-only（使用率 49.3% 未達 80%）
- docs: IMP-V1-003 hook 搬移後 sys.path 指向錯誤 lib 目錄
- docs: 更新 sync-exclusion-guide — 新增類型 E + sync-skills.yaml 說明
- chore: pull .claude 更新（上游 36b86cc）

---

## [1.60.2] - 2026-06-23

### Summary
fix: 恢復 sync-pull 覆蓋的 TDD/Doc/Ticket Skill 更新; chore: pull .claude 更新（上游框架 skill 庫分離）

Changes: 1 fix, 1 chore

- fix: 恢復 sync-pull 覆蓋的 TDD/Doc/Ticket Skill 更新
- chore: pull .claude 更新（上游框架 skill 庫分離）

---

## [1.60.1] - 2026-06-23

### Summary
sync .claude configuration

---

## [1.60.0] - 2026-06-23

### Summary
feat: 建立 UC↔測試追溯矩陣 + 邊界回補流程; refactor: TDD Skill Round 2 冷讀審查修正; refactor: TDD Skill 跨專案適用性審查（移除專案特定引用） (+6 more)

Changes: 1 feat, 2 refactor, 1 fix, 5 docs

- feat: 建立 UC↔測試追溯矩陣 + 邊界回補流程
- refactor: TDD Skill Round 2 冷讀審查修正
- refactor: TDD Skill 跨專案適用性審查（移除專案特定引用）
- fix: sync-push --clean 日誌措辭修正（檔案→項目）
- docs: 更新 TDD/Ticket/Doc Skill 觸發關鍵字
- docs: TDD Skill 新增拆分邊界判讀規則（測試變綠驗收點）
- docs: TDD Skill 實證回饋（5 項調整）
- docs: 補充防護驗證結果（ 單一 worktree 驗證通過）
- docs: 記錄並行 worktree commit 交叉混入錯誤模式

---

## [1.59.1] - 2026-06-23

### Summary
sync .claude configuration

---

## [1.59.0] - 2026-06-23

### Summary
feat: 整合 blog 測試知識至 TDD skill（4 新 reference + 路由更新）; feat: 建立 doc→TDD 銜接機制（WRAP 評估：銜接放 TDD 端）; refactor: doc→TDD 銜接文件多輪審查修正（3 輪 33 項） (+3 more)

Changes: 2 feat, 1 refactor, 1 fix, 2 chore

- feat: 整合 blog 測試知識至 TDD skill（4 新 reference + 路由更新）
- feat: 建立 doc→TDD 銜接機制（WRAP 評估：銜接放 TDD 端）
- refactor: doc→TDD 銜接文件多輪審查修正（3 輪 33 項）
- fix: app_tunnel 測試教訓回饋至 TDD skill（畫面狀態機 + 操作覆蓋深度）
- chore: 移除已 DEPRECATED 的 tdd-phase1-split skill
- chore: pull .claude 更新（上游 36ab0f7）

---

## [1.58.1] - 2026-06-22

### Summary
chore: add PC-V1-011 error pattern + complete ANA; chore: pull .claude 更新（上游 b3aadb8ff140）

Changes: 2 chore

- chore: add PC-V1-011 error pattern + complete ANA
- chore: pull .claude 更新（上游 b3aadb8ff140）

---

## [1.58.0] - 2026-06-22

### Summary
feat: SaaS skill state-storage 維度補 ID/主鍵選型訪談; chore: pull .claude 更新（上游 4012a25）

Changes: 1 feat, 1 chore

- feat: SaaS skill state-storage 維度補 ID/主鍵選型訪談
- chore: pull .claude 更新（上游 4012a25）

---

## [1.57.1] - 2026-06-22

### Summary
fix: detect_version reads todolist active + decouple activate from git (/004); chore: add ARCH-APP-001 version detection desync error pattern; chore: pull .claude 更新（上游 627ed412d54b）

Changes: 1 fix, 2 chore

- fix: detect_version reads todolist active + decouple activate from git (/004)
- chore: add ARCH-APP-001 version detection desync error pattern
- chore: pull .claude 更新（上游 627ed412d54b）

---

## [1.57.0] - 2026-06-22

### Summary
feat: teaching-sync skill v2.0 + CLAUDE.md 教學互補流程; docs: Spec/UC review — 對齊教學設計 + SaaS skill 推導標記機制; chore: pull .claude 更新（上游 7f24696）

Changes: 1 feat, 1 docs, 1 chore

- feat: teaching-sync skill v2.0 + CLAUDE.md 教學互補流程
- docs: Spec/UC review — 對齊教學設計 + SaaS skill 推導標記機制
- chore: pull .claude 更新（上游 7f24696）

---

## [1.56.7] - 2026-06-20

### Summary
fix: 新增反向孤兒偵測（上游有本地無）; chore: pull 補齊上游 IMP-V1-002 error-pattern + 清理本地 build artifacts

Changes: 1 fix, 1 chore

- fix: 新增反向孤兒偵測（上游有本地無）
- chore: pull 補齊上游 IMP-V1-002 error-pattern + 清理本地 build artifacts

---

## [1.56.6] - 2026-06-20

### Summary
fix: release 後自動推進下一個 planned 版本為 active

Changes: 1 fix

- fix: release 後自動推進下一個 planned 版本為 active

---

## [1.56.5] - 2026-06-19

### Summary
sync .claude configuration

---

## [1.56.4] - 2026-06-19

### Summary
chore: CC 2.1.173-2.1.183 release impact review; chore: pull .claude 更新（上游 ac320f3501e3）

Changes: 2 chore

- chore: CC 2.1.173-2.1.183 release impact review
- chore: pull .claude 更新（上游 ac320f3501e3）

---

## [1.56.3] - 2026-06-19

### Summary
sync .claude configuration

---

## [1.56.2] - 2026-06-19

### Summary
chore: pull .claude 更新（上游 73a76fb4866a）

Changes: 1 chore

- chore: pull .claude 更新（上游 73a76fb4866a）

---

## [1.56.1] - 2026-06-19

### Summary
sync .claude configuration

---

## [1.56.0] - 2026-06-19

### Summary
feat: renumber native intruder PC-177/178→184/185 + lineage-aware 孤兒守衛; feat: sync-push 補撞號對稱（鏡像 pull）+ 首跑對帳辨識上游 mess; fix: 修正 +build 後綴崩潰與 monorepo in-dev 版本偵測 (+1 more)

Changes: 2 feat, 2 fix

- feat: renumber native intruder PC-177/178→184/185 + lineage-aware 孤兒守衛
- feat: sync-push 補撞號對稱（鏡像 pull）+ 首跑對帳辨識上游 mess
- fix: 修正 +build 後綴崩潰與 monorepo in-dev 版本偵測
- fix: PC-183 lineage typo PC-18→PC-018 + H1 對齊 183（修 038 parser 誤判隱因）

---

## [1.55.0] - 2026-06-18

### Summary
feat: 泛化 presence-detection hook 為 language-pluggable; feat: worktree 守護 hook + 規則（固化兩起事故）; feat: presence-detection hook（偵測應有設施缺席） (+7 more)

Changes: 5 feat, 1 fix, 4 docs

- feat: 泛化 presence-detection hook 為 language-pluggable
- feat: worktree 守護 hook + 規則（固化兩起事故）
- feat: presence-detection hook（偵測應有設施缺席）
- feat: 落地集中化 acceptance 維度（prevention gate）
- feat: 落地決策閘門預算+退場 meta 規則 + 並行層搬遷 pilot
- fix: presence hook skip 對齊 sink 命名 + 排除 dev 訊息
- docs: 補 see-also（linux 審查 should-fix）— 釐清 D 軸對帳與並行 session 層職責分工
- docs: 落地 F+D 認知接地雙層 + 軸登錄協議（）
- docs: 方法論修 basil 兩 Warning（G 軸語意化 + F 子軸可重跑邊界）
- docs: 實證決策軸發現方法論

---

## [1.54.9] - 2026-06-18

### Summary
docs: 回饋 report #169 — 新增「原子筆記要有議題入口」principle（）; docs: 補「冷讀/零脈絡單卡落地」frame（）

Changes: 2 docs

- docs: 回饋 report #169 — 新增「原子筆記要有議題入口」principle（）
- docs: 補「冷讀/零脈絡單卡落地」frame（）

---

## [1.54.8] - 2026-06-18

### Summary
chore: pull .claude 更新（上游 c389f9a，含 PR #7 merge）

Changes: 1 chore

- chore: pull .claude 更新（上游 c389f9a，含 PR #7 merge）

---

## [1.54.7] - 2026-06-18

### Summary
docs: 固化 SA 前置審查提醒的假陽性邊界（）

Changes: 1 docs

- docs: 固化 SA 前置審查提醒的假陽性邊界（）

---

## [1.54.6] - 2026-06-18

### Summary
chore: pull .claude 更新（上游 9e734b9，含 PR #5/#6 merge）

Changes: 1 chore

- chore: pull .claude 更新（上游 9e734b9，含 PR #5/#6 merge）

---

## [1.54.5] - 2026-06-18

### Summary
docs: 補 push 側孤兒過刪變體

Changes: 1 docs

- docs: 補 push 側孤兒過刪變體

---

## [1.54.4] - 2026-06-18

### Summary
docs: 持久化 monorepo 版本取捨判斷 + 開 version-release 設計缺口 issue; docs: 固化「monorepo 子端未進 CI 守門」流程缺口; chore: version-release CLI 在地適配 monorepo (+1 more)

Changes: 2 docs, 2 chore

- docs: 持久化 monorepo 版本取捨判斷 + 開 version-release 設計缺口 issue
- docs: 固化「monorepo 子端未進 CI 守門」流程缺口
- chore: version-release CLI 在地適配 monorepo
- chore: pull .claude 更新（上游 70c4576）

---

## [1.54.3] - 2026-06-18

### Summary
fix: dashboard 漏報 NO-CB pending ticket + list --status 逗號語法錯誤

Changes: 1 fix

- fix: dashboard 漏報 NO-CB pending ticket + list --status 逗號語法錯誤

---

## [1.54.2] - 2026-06-17

### Summary
docs: 新增變體 B（PM append-log 觸發）及預防方案; docs: 新增 ARCH-TUNL-001 local settings hook 註冊幽靈模式; chore: pull .claude 更新（上游 beaca2e2ec36）

Changes: 2 docs, 1 chore

- docs: 新增變體 B（PM append-log 觸發）及預防方案
- docs: 新增 ARCH-TUNL-001 local settings hook 註冊幽靈模式
- chore: pull .claude 更新（上游 beaca2e2ec36）

---

## [1.54.1] - 2026-06-17

### Summary
chore: 傳播刪除 test_monorepo_version_sync.py 孤兒

---

## [1.54.0] - 2026-06-17

### Summary
feat: cmd_start_version 多專案類型整合（）; feat: schema 擴展 + 專案偵測 + yaml/toml bump（/100/101）; feat: 擴展版本源候選 + resolve_version_source（） (+1 more)

Changes: 3 feat, 1 docs

- feat: cmd_start_version 多專案類型整合（）
- feat: schema 擴展 + 專案偵測 + yaml/toml bump（/100/101）
- feat: 擴展版本源候選 + resolve_version_source（）
- docs: SKILL.md 多專案類型文件更新（）

---

## [1.53.2] - 2026-06-17

### Summary
fix: 移除 repo 常數 .git 後綴致 gh --repo 解析失敗

Changes: 1 fix

- fix: 移除 repo 常數 .git 後綴致 gh --repo 解析失敗

---

## [1.53.1] - 2026-06-17

### Summary
docs: 新增 Behavioral Core Principle 行為核心準則; chore: pull .claude 更新（上游 aa4f0038）

Changes: 1 docs, 1 chore

- docs: 新增 Behavioral Core Principle 行為核心準則
- chore: pull .claude 更新（上游 aa4f0038）

---

## [1.53.0] - 2026-06-17

### Summary
refactor: REQUIRED 清單 derive 自 manifest GITIGNORE_EXPECTED

Changes: 1 refactor

- refactor: REQUIRED 清單 derive 自 manifest GITIGNORE_EXPECTED

---

## [1.52.6] - 2026-06-17

### Summary
fix: 補 TASK_AVOIDANCE_FIX_MODE 入 sync 排除清單

Changes: 1 fix

- fix: 補 TASK_AVOIDANCE_FIX_MODE 入 sync 排除清單

---

## [1.52.5] - 2026-06-17

### Summary
docs: 新增 ARCH-TUNL-001 local settings hook 註冊幽靈 + 登錄 TUNL 專案代號

Changes: 1 docs

- docs: 新增 ARCH-TUNL-001 local settings hook 註冊幽靈 + 登錄 TUNL 專案代號

---

## [1.52.4] - 2026-06-17

### Summary
fix: 固化 hook 註冊單一來源原則 + 偵測 local 層 latent ghost; chore: pull .claude 更新（上游 d2424984）

Changes: 1 fix, 1 chore

- fix: 固化 hook 註冊單一來源原則 + 偵測 local 層 latent ghost
- chore: pull .claude 更新（上游 d2424984）

---

## [1.52.3] - 2026-06-17

### Summary
chore: pull .claude 更新（上游 d2424984）

Changes: 1 chore

- chore: pull .claude 更新（上游 d2424984）

---

## [1.52.2] - 2026-06-17

### Summary
fix: 允許 PM 編輯任意層級 README.md

Changes: 1 fix

- fix: 允許 PM 編輯任意層級 README.md

---

## [1.52.1] - 2026-06-17

### Summary
sync .claude configuration

---

## [1.52.0] - 2026-06-17

### Summary
feat: saas↔doc 雙向銜接 + CLAUDE.md 瘦身（決策記錄移交為代謝機制）

Changes: 1 feat

- feat: saas↔doc 雙向銜接 + CLAUDE.md 瘦身（決策記錄移交為代謝機制）

---

## [1.51.3] - 2026-06-16

### Summary
sync .claude configuration

---

## [1.51.2] - 2026-06-16

### Summary
fix: _is_placeholder 補行尾空殼偵測修 行首語意回歸; chore: pull .claude 更新（上游 2c3d77f7）; chore: .claude 框架同步 + 還原至 docs/analyses

Changes: 1 fix, 2 chore

- fix: _is_placeholder 補行尾空殼偵測修 行首語意回歸
- chore: pull .claude 更新（上游 2c3d77f7）
- chore: .claude 框架同步 + 還原至 docs/analyses

---

## [1.51.1] - 2026-06-16

### Summary
chore: 整理 settings.json 共用層權限; chore: 移除原作者專案產物殘留並補齊 sync/gitignore 排除

Changes: 2 chore

- chore: 整理 settings.json 共用層權限
- chore: 移除原作者專案產物殘留並補齊 sync/gitignore 排除

---

## [1.51.0] - 2026-06-16

### Summary
feat: 導入 saas-tech-selection 選型訪談 skill（上游來源 blog repo）

Changes: 1 feat

- feat: 導入 saas-tech-selection 選型訪談 skill（上游來源 blog repo）

---

## [1.50.0] - 2026-06-16

### Summary
feat: ticket create --where 驗證並拒絕非路徑 token 防 where.files 髒值

Changes: 1 feat

- feat: ticket create --where 驗證並拒絕非路徑 token 防 where.files 髒值

---

## [1.49.1] - 2026-06-16

### Summary
docs: 修正 README stale PC-018 引用為 PC-183

Changes: 1 docs

- docs: 修正 README stale PC-018 引用為 PC-183

---

## [1.49.0] - 2026-06-16

### Summary
feat: sync-push 前框架 import smoke test 閘門（C1 生產閘）; feat: sync tagged-release + pin-aware pull; feat: framework-issue fix-status 跨 consumer 修復矩陣（軸 C） (+8 more)

Changes: 5 feat, 2 fix, 3 docs, 1 chore

- feat: sync-push 前框架 import smoke test 閘門（C1 生產閘）
- feat: sync tagged-release + pin-aware pull
- feat: framework-issue fix-status 跨 consumer 修復矩陣（軸 C）
- feat: framework-issue link 命令 + canonical_issue stamp
- feat: 建立 /framework-issue SKILL（create/list + scaffold）
- fix: sync-pull preserve fallback parser fail-loud on malformed YAML
- fix: 去重 file_lock.py 重複函式定義（死碼 shadow 活碼）
- docs: 新增 PC-V1-010 + 補 PC-V1-009/ARCH-V1-002 索引缺漏
- docs: 規則 8 補框架 code 註解識別符衛生 + frontmatter/trailer 溯源慣例
- docs: 框架治理 ANA 評估產物 — 2 error-pattern + 4 spawn ticket
- chore: pull .claude 更新（上游 a883d6e321b9）

---

## [1.48.8] - 2026-06-16

### Summary
sync .claude configuration

---

## [1.48.7] - 2026-06-16

### Summary
fix: 移除 某版本 誤推的專案特化檔（PC-177/178 + wrap-decision project-integration 7 檔）

某版本 由 consumer 專案 sync-push 全樹 overlay 誤推上來的 project-specific 內容。
push 端 preserve-aware 排除已落地（防未來復發），本次外科手術移除已推副本。
保留 PC-APP-001/002（staging error-pattern，跨專案適用）。

Changes: 1 fix

- fix: 移除 9 個誤推的專案特化檔（preserve-listed），framework 回歸通用內容

---

## [1.48.6] - 2026-06-16

### Summary
--help

---

## [1.48.5] - 2026-06-16

### Summary
fix: check_gitignore_completeness 改 git check-ignore 混合語意消除 false positive; fix: dispatch-active missing 建議字面改 .claude/dispatch-active*; fix: 同步 project-init gitignore/check 測試斷言並修 _create_missing_gitignore_result 漏列 dispatch-active (+1 more)

Changes: 3 fix, 1 chore

- fix: check_gitignore_completeness 改 git check-ignore 混合語意消除 false positive
- fix: dispatch-active missing 建議字面改 .claude/dispatch-active*
- fix: 同步 project-init gitignore/check 測試斷言並修 _create_missing_gitignore_result 漏列 dispatch-active
- chore: test_hook_completeness_reverse_check.py 執行權限對齊 100755

---

## [1.48.4] - 2026-06-16

### Summary
fix: get_tickets_dir 加既有 flat 結構讀取相容（issue #1 問題4）; fix: save_ticket 保留檔尾換行 + race 測試 win32 skip（跨平台收尾）; fix: hook-completeness 新增反向檢查（幽靈註冊+跨檔重複偵測） (+3 more)

Changes: 6 fix

- fix: get_tickets_dir 加既有 flat 結構讀取相容（issue #1 問題4）
- fix: save_ticket 保留檔尾換行 + race 測試 win32 skip（跨平台收尾）
- fix: hook-completeness 新增反向檢查（幽靈註冊+跨檔重複偵測）
- fix: uv-tool-staleness install 指令改絕對路徑免 cd（PowerShell 相容）
- fix: project-init Python 偵測多候選+uv fallback、安裝指引 OS 感知（Windows 跨平台）
- fix: file_lock 改用 filelock 取代 fcntl（Windows 跨平台 P0）

---

## [1.48.3] - 2026-06-15

### Summary
清理遠端孤兒：傳播過時 legacy 文件與 dead 範本之刪除

移除 agent 協作規範舊副本、tdd 協作流程 legacy 副本、ticket-system 範本
（本地已刪除，--clean 傳播至遠端避免 full overlay 復發孤兒）

---

## [1.48.2] - 2026-06-15

### Summary
--help

---

## [1.48.1] - 2026-06-14

### Summary
fix: 非阻塞 reap 收割殘留 stale .md.lock

Changes: 1 fix

- fix: 非阻塞 reap 收割殘留 stale .md.lock

---

## [1.48.0] - 2026-06-14

### Summary
feat: SessionStart agent 定義標準執法掃描 hook; docs: campaign 收尾 gate broken-link 修復 + methodology-index 補齊; docs: 瘦身 five-document-system-methodology 336→202 (+34 more)

Changes: 1 feat, 36 docs

- feat: SessionStart agent 定義標準執法掃描 hook
- docs: campaign 收尾 gate broken-link 修復 + methodology-index 補齊
- docs: 瘦身 five-document-system-methodology 336→202
- docs: 瘦身 business-layer-i18n 方法論 354->145 行 + 衛星檔
- docs: 瘦身 personalized-consultation-methodology 431->275 + 衛星檔
- docs: 瘦身 cognitive-load-design-methodology 419->139 + 衛星檔外移 + rule 去重
- docs: 合併 multi-perspective(419) → parallel-evaluation 方案 A
- docs: 整併 hook 家族 3 檔為 1 主檔 + 2 衛星檔
- docs: 瘦身 frontmatter-ticket-tracking-methodology 561→232 行
- docs: 瘦身 5w1h-self-awareness-methodology 605->265 行
- docs: 瘦身 problem-awareness-evaluation-methodology 698->227
- docs: 瘦身 acceptance-criteria-methodology 701→297 行 + 外移衛星檔
- docs: 校準審查 B2 修正 — 衛星檔回指補 intent 情境句
- docs: 瘦身 package-import-methodology 736→86 行 + 衛星檔外移
- docs: 移除 thyme 品質檢查清單冗餘標題，路由併入品質標準章節
- docs: 批 C TRIM 通用4階段骨架（thyme-ext/ginger/basil-event）
- docs: 批 B 外移 SD/SE/DBA 輸出範本至 references/
- docs: 批A ROUTE 三檔流程外移（thyme-doc/pepper/basil-hook）
- docs: 外移 parsley Phase3b+Phase4 交接通用骨架至 tdd skill
- docs: 外移 fennel Phase3b 通用骨架至 tdd/phase3-implementation skill
- docs: 外移 cinnamon Phase4 重構流程到 tdd/phase4-refactor
- docs: 外移 oregano 資料提取流程到 data-extraction skill
- docs: 外移 lavender Phase1 通用六階段流程至 tdd/phase1
- docs: 外移 sage Phase2 流程到 tdd/phase2/rules
- docs: 建立 data-extraction skill（oregano 流程外移目標）
- docs: 補強 malformed-tool-call-detector docstring 架構邊界說明
- docs: 整併瘦身 group-ticket-design(156→83)+ticket-lifecycle-management(178→144)
- docs: 整併瘦身 atomic-ticket(884→366)+ticket-design-dispatch(1168→180)
- docs: 整併瘦身 layered-ticket 家族 4 檔 → 30 秒核心
- docs: 去重整併 TDD/testing 家族其餘 5 檔
- docs: 整併瘦身 tdd-collaboration-flow 完整流程外移 tdd skill
- docs: thyme-python C3 品質清單 + C4 IMP-003 路由化
- docs: 清理 C1 輕量 5 檔搜尋工具路由化 + DEPRECATED 2 檔確認
- docs: 清理 oregano/sage/star-anise/sumac C1+C6
- docs: 清理中檔 linux/saffron/mint/project-compliance/clove 的 C1/C5（linux 含 C6）
- docs: 清理 parsley/cinnamon/lavender 重檔 C1/C5/C6 錯置
- docs: 統一 ANA 衍生票血緣模型為 children（Option A）+ 修跨檔矛盾

---

## [1.47.0] - 2026-06-12

### Summary
feat: 回流 blog 實戰改良版寫作 skill（compositional-writing + 新增 multi-round-review）; docs: multi-round-review R4 收斂 + ANA 收口（方法論 ）; docs: multi-round-review Round 3 修正（框架側 8 檔） (+4 more)

Changes: 1 feat, 6 docs

- feat: 回流 blog 實戰改良版寫作 skill（compositional-writing + 新增 multi-round-review）
- docs: multi-round-review R4 收斂 + ANA 收口（方法論 ）
- docs: multi-round-review Round 3 修正（框架側 8 檔）
- docs: multi-round-review Round 2 修正（框架側）
- docs: multi-round-review Round 1 修正（框架側）
- docs: README 註記寫作 skill 訓練上游（blog repo git URL）
- docs: 新增 DOC-V1-001 位置編號引用靜默失效 error-pattern + 審查票

---

## [1.46.2] - 2026-06-12

### Summary
docs: 知識載體責任分配方法論落地 + 盤點 ticket spawn

Changes: 1 docs

- docs: 知識載體責任分配方法論落地 + 盤點 ticket spawn

---

## [1.46.1] - 2026-06-12

### Summary
docs: 新增 PC-V1-006 規則變更未盤點既有規則矛盾即上線; docs: 防膨脹機制正規化三缺口收口

Changes: 2 docs

- docs: 新增 PC-V1-006 規則變更未盤點既有規則矛盾即上線
- docs: 防膨脹機制正規化三缺口收口

---

## [1.46.0] - 2026-06-12

### Summary
feat: file-size-guardian 擴充 auto-load 集合 token 預算量測; feat: sync-pull 衝突處理標準化; fix: 校準 file-size-guardian CHARS_PER_TOKEN 係數 3 → 1.3 (+9 more)

Changes: 2 feat, 1 fix, 2 docs, 7 chore

- feat: file-size-guardian 擴充 auto-load 集合 token 預算量測
- feat: sync-pull 衝突處理標準化
- fix: 校準 file-size-guardian CHARS_PER_TOKEN 係數 3 → 1.3
- docs: 新增 IMP-V1-001 估算係數未經實測校準即上線 error-pattern
- docs: 新增 PC-V1-005 acceptance 量化目標未考慮 substance 密度上限
- chore: 測試檔執行權限修正（HookCheck IMP-054 自動 chmod +x）
- chore: 三檔 token 收斂瘦身
- chore: 六檔 auto-load 文件輕量修剪（減量 20.8%）
- chore: 三檔主文外移 references/，core/ 降速查 stub
- chore: CLAUDE.md 收斂至 149 行 + project-conventions @ 改純路徑
- chore: test-assertion-design-rules 主文外移 references/ 降 stub
- chore: sync-pull — .version-release.yaml 納入 local-only 排除 + VERSION/CHANGELOG 採上游解衝突

---

## [1.45.1] - 2026-06-12

### Summary
fix: .version-release.yaml 納入 local-only 排除 + gitignore 補顯式條目; chore: 保留本地框架變更（sync-pull 前快照）

Changes: 1 fix, 1 chore

- fix: .version-release.yaml 納入 local-only 排除 + gitignore 補顯式條目
- chore: 保留本地框架變更（sync-pull 前快照）

---

## [1.45.0] - 2026-06-12

### Summary
feat: identity-guard 呼叫端傳遞 command 參數（telemetry per-command 歸因）; feat: identity-guard telemetry pass/exempt 路徑落盤; feat: dispatch hook 嵌套深度感知強制層 (+76 more)

Changes: 15 feat, 1 refactor, 30 fix, 21 docs, 11 chore, 1 test

- feat: identity-guard 呼叫端傳遞 command 參數（telemetry per-command 歸因）
- feat: identity-guard telemetry pass/exempt 路徑落盤
- feat: dispatch hook 嵌套深度感知強制層
- feat: ticket CLI 嵌套深度防護（depth 命令 + create --parent warning）
- feat: identity-guard warn/deny telemetry 落盤
- feat: ticket CLI 寫入命令 --as 身份申報與 who.current 對照（warn-only 過渡）
- feat: create Tier 2 高相似度阻擋層 + bulk-create 警告層補齊
- feat: argparse 縮寫歧義模式化治理
- feat: create 必填欄位一次列全 + --how 縮寫歧義友善提示
- feat: create UX — 必填欄位一次列全 + --how 友善提示
- feat: bash-edit-guard 加裸 cd warn 偵測
- feat: bash-rules git -C 首選 + 輸出可疑協議 + IMP-056 受眾修補
- feat: PC-166 升級唯讀 stdout 虛構 + 反污染協議規則固化
- feat: error-pattern flat 號 negative gate hook
- feat: 整合 blocker_resolution 共用 predicate 至 lifecycle/runqueue
- refactor: collision guard 內聚 get_next_seq 並覆蓋 bulk_create
- fix: basil model 行清理（移除行內註解）+ ANA 結論與驗證票
- fix: set-where 同步更新 where.files
- fix: SubagentStop 自激迴圈斷路器 + WAIT 廣播 dedup
- fix: 效能測試 pytest -m perf 標記隔離
- fix: agent-commit-verification porcelain 首行截斷與豁免繞過
- fix: append-log 派發前章節允許 pending 直寫，消除 PM bookkeeping --force 常態化
- fix: 移除 handoff-auto-resume-stop-hook Stop 事件雙重註冊（PC-148）
- fix: append-log 自動補建缺失 Schema 章節 + 前置檢核聚合
- fix: ticket create ID 分配 fcntl file lock
- fix: worktree skill dev deps 改用 PEP 735 dependency-groups 宣告
- fix: ticket-quality-gate hook tool-aware 輸入驗證分流
- fix: AGENT_PRELOAD 加 [PM-ONLY] 前綴忽略規則 + Stop 類 hook 注入訊息加前綴
- fix: emit_hook_output 加 audience 受眾過濾 + 10 gap hook 遷移統一出口
- fix: 4 個 PostToolUse hook 加入 subagent 偵測早期跳過
- fix: 修復 uv-tool-staleness hook 的 registry 佈局假設
- fix: worktree-auto-commit hook 防 race 代捕 + 訊息富化
- fix: ticket_generator 配號改經 resolve_available_seq 補 collision guard
- fix: conftest autouse 隔離 project root 防 ticket 測試 lock 污染真實 work-logs
- fix: 修復 ticket create auto-seq 衝突（三層缺陷鏈）
- fix: identity guard 僅對 str as_value 生效，修復 Mock-args 測試回歸
- fix: Stop hook 加 subagent context 偵測消除最終訊息劫持
- fix: 強健化 ana_spawn_consistency_checker 表格變體偵測
- fix: error-pattern flat-gate 數字開頭描述段繞過修復
- fix: 修復 bash-edit-guard 裸 cd 偵測五項盲區
- fix: conftest autouse fixture 隔離 hook 測試日誌至 tmp_path
- fix: decision-tree 全缺併入 checklist 一次列全（A2 同手法）
- fix: checklist 驗證補空字串 why/how_strategy 漏判
- fix: 建票路徑 checklist 執法一致性（batch-create/generate 補 warning）
- fix: 收窄裸 cd guard 絕對路徑排除為僅 repo-root 還原
- fix: basil Layer 2 修正（規則3補Consequence + PC-166移除inline ticket ID）
- docs: footer 同號條目歸位標註 + PRELOAD 禁用詞摘要顯性說明（basil P2 殘項）
- docs: 收尾 --as 全覆蓋與建票 who 對齊 SOP（PRELOAD + dispatch-template ）
- docs: PC-V1-002 補入執行 agent 違抗決策權保留約束案例變體
- docs: hook 開發受眾評估 checklist 規則（PC-V1-004 防護 B）
- docs: PC-143 追加案例 3 — ANA 規劃 dated model ID 拼接錯誤
- docs: 卸載零使用 bundled plugins + 防復裝清單
- docs: agent-dispatch-template 新增嵌套派發派發端指引章節
- docs: parallel-dispatch.md 新增嵌套派發整合條款
- docs: 新增 PC-V1-003 聯想式參照個案修補消音 error-pattern
- docs: 升級 PC-069 批量腳本衛生規範
- docs: AGENT_PRELOAD 新增規則 9 嵌套派發資訊協議
- docs: Phase 4 兩視角回填 + 兩處註解一致性立即修正
- docs: PRELOAD 2.4 雙判準 — who.current 機械對照為主判準
- docs: 探針派發防護落地 — 唯讀探針 SOP + 引用非指派邊界 + PC-V1-002
- docs: ghost branch 宿主機制補證收斂 — 同進程同 turn 雙執行流
- docs: confabulation 規則檔群交叉引用與版本標記稽核
- docs: SKILL.md 標註頂層命令 vs track 子命令層級慣例
- docs: 固化「單點執法、多入口繞過」反模式（/043/029 學習）
- docs: tool-output-trust 新增規則 5 記錄/世界平面二相性
- docs: PC-166 跨境用語修正（並發→並行/導出→匯出/批量→批次）
- docs: PC-166 整合 ghost branch 鑑識判據（防護 D 延伸）
- chore: 收編前 session 遺留的測試檔 exec bit 變更（644→755）
- chore: 清理 23 個 agent 檔 model 行行內註解
- chore: spawn 3 IMP children + worktree egg-info 隨 pyproject 再生成
- chore: ticket bookkeeping — metadata sync + /070 結案 + .1 spawn + set-where 補欄
- chore: 補上 2 個 hook 測試檔執行權限（HookCheck 自動 chmod +x, IMP-054）
- chore: 補 commit hook 測試檔執行權限修正（HookCheck IMP-054 自動 chmod）
- chore: ANA 完成 — PC-V1-004 落地 + 三張防護 spawn ticket
- chore: fallbackModel 設定 + 16 agent opus 改 inherit 統一
- chore: 跨 session 同日二度撞號案例追加 + 防護排程
- chore: CC 2.1.164-2.1.172 release impact review 評估落地
- chore: 測試檔執行權限修正（HookCheck IMP-054 自動 chmod +x）
- test: 清理 create 驗證測試債（--force why 豁免覆蓋 + 死 errno 收斂）

---

## [1.44.6] - 2026-06-09

### Summary
docs(PC-V1-001): sync-push 無 --help 未知參數觸發真實推送 near-miss（首個來源前綴格式 error-pattern，編號體系上線）

---

## [1.44.5] - 2026-06-09

### Summary
error-pattern 來源前綴編號體系：新規方法論 + 專案代號註冊表 + PC-ID regex 拓寬 + allocator/negative-gate + V1 flat base A+B+D remediation + 跨專案 detect 腳本（補正 某版本 commit 訊息）

---

## [1.44.4] - 2026-06-09

### Summary
--help

---

## [1.44.3] - 2026-06-09

### Summary
fix: .gitignore generic **/hook-logs/ 根治巢狀涵蓋缺口

Changes: 1 fix

- fix: .gitignore generic **/hook-logs/ 根治巢狀涵蓋缺口

---

## [1.44.2] - 2026-06-09

### Summary
fix: 修復 ticket skill 4 個既有測試失敗; fix: conftest autouse fixture 隔離 HOOK_LOGS_DIR 杜絕巢狀 hook-logs 污染; fix: sync exec-bit 還原涵蓋 settings.json 註冊的 skill 根目錄執行檔 (+2 more)

Changes: 4 fix, 1 chore

- fix: 修復 ticket skill 4 個既有測試失敗
- fix: conftest autouse fixture 隔離 HOOK_LOGS_DIR 杜絕巢狀 hook-logs 污染
- fix: sync exec-bit 還原涵蓋 settings.json 註冊的 skill 根目錄執行檔
- fix: 修復 evaluate-session.py exec bit + 建 ticket 追蹤 sync 邊界遺漏
- chore: pull .claude 框架改進（PC-180 + sync-push SOP + PC-162 延伸）

---

## [1.44.1] - 2026-06-08

### Summary
chore: round-trip 驗證收尾 + SOP/PC-162 DOC + spawn; other: 新增 PC-180：雙專案 sync 混淆共享納入與本地保留範圍; other: 採納跨專案 ticket 系統共用 predicate 與 worklog 冪等測試

Changes: 1 chore, 2 other

- chore: round-trip 驗證收尾 + SOP/PC-162 DOC + spawn
- other: 新增 PC-180：雙專案 sync 混淆共享納入與本地保留範圍
- other: 採納跨專案 ticket 系統共用 predicate 與 worklog 冪等測試

---

## [1.44.0] - 2026-06-08

### Summary
feat: 新增未 commit ticket md 偵測 hook（ 方案 4）; feat: auto-commit index.lock retry（sleep 1s 重試一次）; fix: execution_log_checker 偵測 ANA 重現實驗結果空殼 (+1 more)

Changes: 2 feat, 1 fix, 1 test

- feat: 新增未 commit ticket md 偵測 hook（ 方案 4）
- feat: auto-commit index.lock retry（sleep 1s 重試一次）
- fix: execution_log_checker 偵測 ANA 重現實驗結果空殼
- test: 添加 uncommitted-ticket-md-reminder-hook 測試套件

---

## [1.43.0] - 2026-06-08

### Summary
feat: dispatch hook 新增 stale-origin 警示（非阻擋）; fix: 修復 test_scenario_1_invalid_section fixture 設計缺陷; fix: 修復 ticket-skill 測試基礎設施 G1+G2+G3 (+10 more)

Changes: 1 feat, 5 fix, 5 docs, 2 chore

- feat: dispatch hook 新增 stale-origin 警示（非阻擋）
- fix: 修復 test_scenario_1_invalid_section fixture 設計缺陷
- fix: 修復 ticket-skill 測試基礎設施 G1+G2+G3
- fix: cascade 解鎖擴展至 blocker→dependents
- fix: runqueue 動態解析 blocker 完成狀態（修正 B）
- fix: 解耦 dispatch-validation hook 測試對已移除 ticket md 的依賴
- docs: 新增 PC-179 worktree agent 完成後 cwd 污染致 merge 誤判
- docs: 補強 bash 規則二有界列舉禁截斷 carve-out + 新建 PC-177
- docs: 派發 SOP 加入 push-before-dispatch + agent-writes-to-ticket
- docs: PC-148 擴充變體 B（hook 搬移後 settings.local.json 殘留舊路徑）
- docs: 新增 PC-178 UI 功能測試綠但 runtime 不可達
- chore: 移除 632 MagicMock 測試污染 + scoped gitignore（G3 repo-hygiene）
- chore: 授予 suggest-compact.py 執行權限（用戶請求）

---

## [1.42.0] - 2026-06-05

### Summary
feat: 7 過載代理人 model sonnet→inherit（sonnet 1m 訂閱停用）; chore: sync-pull 同步框架配置（base 138bf04e，27 delta 無衝突）

Changes: 1 feat, 1 chore

- feat: 7 過載代理人 model sonnet→inherit（sonnet 1m 訂閱停用）
- chore: sync-pull 同步框架配置（base 138bf04e，27 delta 無衝突）

---

## [1.41.0] - 2026-06-05

### Summary
feat: SubagentStop hook 改用 additionalContext + 版本相容 fallback; feat: command-entrance-gate-hook 引導式互動 + 描述性前綴/merge 誤判修補; fix: 移除過時 Flutter-monorepo 測試解除 collection error (+11 more)

Changes: 2 feat, 2 fix, 8 docs, 2 chore

- feat: SubagentStop hook 改用 additionalContext + 版本相容 fallback
- feat: command-entrance-gate-hook 引導式互動 + 描述性前綴/merge 誤判修補
- fix: 移除過時 Flutter-monorepo 測試解除 collection error
- fix: version-release release 收尾完整性（CHANGELOG finalize + todolist 自動 completed）
- docs: 新增 PC-176 + 補強 PC-172（codegraph 跨電腦乒乓兩個錯誤學習）
- docs: src 字串輸出變更 acceptance 必含測試套件規則
- docs: ANA 全量 grep/regex 範圍驗證完整性規範
- docs: 新增 IMP-079 批次替換工具誤傷偵測目標字面 error-pattern
- docs: 新增 PC-175 框架跨 sync 攜帶來源專案類型專屬資產
- docs: search-tools-guide 速查表版本無關化，杜絕 MCP 工具名漂移
- docs: PC-174 根因段補顯式 Consequence
- docs: 新增 PC-174 命令閘門誤判描述性陳述 + 硬阻擋應改引導式
- chore: #9 PC-157 $TMPDIR workaround 驗證 + 版本註記
- chore: CC 2.1.162/2.1.163 release 影響評估 ANA

---

## [1.40.1] - 2026-06-04

### Summary
fix: 統一 settings template serena MCP 權限前綴; docs: 新增 PC-173 框架 MCP 工具名與實機暴露漂移; docs: 修正 project-init/search-tools-guide MCP 工具名漂移 (+3 more)

Changes: 1 fix, 3 docs, 2 chore

- fix: 統一 settings template serena MCP 權限前綴
- docs: 新增 PC-173 框架 MCP 工具名與實機暴露漂移
- docs: 修正 project-init/search-tools-guide MCP 工具名漂移
- docs: 新增 PC-172 wrapper command 參數推斷未經 runtime 驗證
- chore: 對齊 .gitignore handoff 規則與 sync manifest GITIGNORE_EXPECTED
- chore: 修正 sync_exclude_manifest.py + test 檔執行權限為 755

---

## [1.40.0] - 2026-06-03

### Summary
feat: session-start hook gitignore↔manifest 交叉驗證; feat: sync-pull import-time PC 編號撞號偵測與自動重編號; feat: push git-archive 改造（C1+K）取代磁碟 copy_filtered (+11 more)

Changes: 5 feat, 1 refactor, 5 fix, 3 docs

- feat: session-start hook gitignore↔manifest 交叉驗證
- feat: sync-pull import-time PC 編號撞號偵測與自動重編號
- feat: push git-archive 改造（C1+K）取代磁碟 copy_filtered
- feat: pull 三方合併改造（A3+L+M）取代全量 overlay
- feat: sync-state 加單一 last_synced_base_sha + status 顯示
- refactor: 建 sync 排除分類 SSOT manifest，根治 push/status 漂移
- fix: pull robustness — preserve fail-loud (H) + 備份排除工具產物 (Q)
- fix: exec-bit 還原遞迴覆蓋 skills/*/hooks/（缺陷 G）
- fix: push clean-check 改 should_exclude 過濾 porcelain + .gitignore 補齊漂移項
- fix: push 機密洩漏防護 abort gitignored/untracked .claude 檔
- fix: 修復 track list priority 排序 datetime.date vs str 混型 TypeError
- docs: D2 PC 編號區段 policy + sync README base snapshot 更新
- docs: 修正 README-subtree-sync.md 與程式碼對齊三處矛盾
- docs: 新增 PC-171（上游 PC-165 重編號避免本地撞號）

---

## [1.39.2] - 2026-06-03

### Summary
chore: 更新 sync-state（sync-push bookkeeping）

Changes: 1 chore

- chore: 更新 sync-state（sync-push bookkeeping）

---

## [1.39.1] - 2026-06-03

### Summary
fix: app shell 新增資料管理導航入口; chore: sync-pull .claude framework 更新（claude.git）; chore: 移除誤入的 worktree gitlink

Changes: 1 fix, 2 chore

- fix: app shell 新增資料管理導航入口
- chore: sync-pull .claude framework 更新（claude.git）
- chore: 移除誤入的 worktree gitlink

---

## [1.39.0] - 2026-06-03

### Summary
feat: vendoring impeccable 設計 skill 至框架（納入 sync）; feat: config 化 version-release CLI 硬編碼假設支援 all-on-main; feat: 新增 parallel-claim-audit-hook 記錄 claim 時同 wave 快照（非阻擋） (+16 more)

Changes: 4 feat, 13 docs, 2 chore

- feat: vendoring impeccable 設計 skill 至框架（納入 sync）
- feat: config 化 version-release CLI 硬編碼假設支援 all-on-main
- feat: 新增 parallel-claim-audit-hook 記錄 claim 時同 wave 快照（非阻擋）
- feat: 新增 cc-release-impact-review skill
- docs: ARCH-015 整合四測矩陣 + 選項 3 決策落地
- docs: ARCH-015 實測回填 — CC 2.1.161 #15 解鎖 worktree 內 .claude/ 編輯
- docs: CC 2.1.161 框架影響評估 + 三衍生落地
- docs: 標註 CC 2.1.161 #18 修復（subagent 卡 running 已消解）
- docs: 更新 ARCH-015 標註 CC 2.1.161 #15 修復資訊（worktree 背景編輯解鎖）
- docs: 第三方 CC skill vendoring 四陷阱（process-compliance）
- docs: 文件化 subagent claim 推薦用法（半成功 root cause 已治本，不需 code fix）
- docs: Layer 2 修正 — 三明示補全與正向錨點前置
- docs: SOP 化 cc runtime worktree base 過舊處理流程
- docs: 釐清 frontmatter exempt marker 不一致（ 已消解）
- docs: 收尾 workflow 評估（不引入）+ MCP env 補記
- docs: AUQ 規則新增維度 A 前置關卡（對齊 CC ）
- docs: 落地 框架調整（worktree 清理 SOP + PC-059 釐清 + OTEL 補記）
- chore: 提交遺留 mode 變更 test_parallel_claim_audit_hook.py (644->755)
- chore: 推進 last-reviewed 至 2.1.160

---

## [1.38.1] - 2026-06-01

### Summary
fix: 修復 command-entrance-gate-hook 三層誤判（組合 F）; fix: migrate 反向引用更新保留被引用 ticket body

Changes: 2 fix

- fix: 修復 command-entrance-gate-hook 三層誤判（組合 F）
- fix: migrate 反向引用更新保留被引用 ticket body

---

## [1.38.0] - 2026-06-01

### Summary
feat: 移除 --skip-verify flag + 拆 ticket track verify 子命令; feat: 擴 VALID_SECTIONS 加 Task Summary + Completion Info; feat: Phase 3 GREEN hook 訊息中性化 + Phase 4 評估 (+23 more)

Changes: 6 feat, 2 refactor, 2 fix, 14 docs, 2 test

- feat: 移除 --skip-verify flag + 拆 ticket track verify 子命令
- feat: 擴 VALID_SECTIONS 加 Task Summary + Completion Info
- feat: Phase 3 GREEN hook 訊息中性化 + Phase 4 評估
- feat: dashboard 醒目標記 trigger-bound ticket
- feat: saffron + agent-definition-standard 跨 ticket 物件操作禁令
- feat: standalone --skip-verify 加 deprecation warning + AC2/AC3/AC4 評估
- refactor: 移除 light evaluation_level enum ( 結論落地)
- refactor: IMP-078 認知負擔重構（363→251 行 / 10→7 H2 / API SSOT 整併）
- fix: post-test-hook 綠燈字面誤判修復
- fix: worktree skill project_root 推導改用雙策略 fallback
- docs: PC-166 補「情境因子 vs 根因」區分章節
- docs: record merge interruption + --no-verify empty merge commit pattern (.3 incident)
- docs: 建立 PC-168 flaky baseline lucky streak + quality-baseline 規則 1 邊界並列引用
- docs: 建立 W4 session SOP 驗證 case study 並固化 8 case source data
- docs: 新增「分析代理人 worktree 內無 commit ticket body」error pattern
- docs: 補追 stale ticket cleanup 案例 + SOP
- docs: Phase 4 評估結論 + load_top_ready docstring 小修
- docs: 升級 PC-077 為 behavior-loop-details 派發決策矩陣
- docs: Layer 2 審查修正 proposal-evaluation-gate.md
- docs: IMP-075/076/077 補抽象層級分析章節
- docs: IMP-078 + PC-165 並列關係雙向修訂（3 項）
- docs: IMP-078 hot-fix（Rule 8 marker + bundle crypto + global.gc + no-restricted-imports）
- docs: 新建 IMP-078 CE-Node 環境前提誤判 error-pattern
- docs: PC-166 新增防護 D 區分 confabulation vs 異地真實執行
- test: Phase 2 RED 新增 hook 訊息中性化測試
- test: Phase 2 RED + spawn

---

## [1.37.0] - 2026-05-29

### Summary
feat: 新增 uv-tool ownership-guard hook 防跨專案全域工具污染; fix: phase4-hook 跳過 Context Bundle auto-extracted 區塊; fix: --acceptance 分隔符支援反斜線跳脫 + 拆條警告 (+10 more)

Changes: 1 feat, 5 fix, 6 docs, 1 chore

- feat: 新增 uv-tool ownership-guard hook 防跨專案全域工具污染
- fix: phase4-hook 跳過 Context Bundle auto-extracted 區塊
- fix: --acceptance 分隔符支援反斜線跳脫 + 拆條警告
- fix: 修復 no_bare_status allowlist 行號漂移並去耦合
- fix: 修復 error_channel + hook_health 兩 pre-existing 測試失敗
- fix: release 依 blockedBy 決定目標狀態（空回 pending 非一律 blocked）
- docs: 套用 basil Layer 2 審查修正 PC-166
- docs: 記錄 PM confabulation 事件並建立 PC-166 防護
- docs: 套用 basil Layer 2 審查 Warning 修正
- docs: PC-142 新增 case 5 frontmatter 引用 + 防護同步 修復
- docs: 新增規則六「長背景任務可觀測性」至 bash-tool-usage-rules
- docs: 移除 basil-hook-architect.md 殘留 ticket ID 引用（規則 8 清理）
- chore: 固化 uv-tool ownership-guard hook 執行權限位

---

## [1.36.1] - 2026-05-29

### Summary
chore: chmod +x test_session_start_gitignore_check_hook.py

Changes: 1 chore

- chore: chmod +x test_session_start_gitignore_check_hook.py

---

## [1.36.0] - 2026-05-28

### Summary
feat: session-start gitignore 必要 entry 檢查 hook; feat: sync-pull 自動清理超期 backup_dir; chore: untrack PM_INTERVENTION_REQUIRED runtime state

Changes: 2 feat, 1 chore

- feat: session-start gitignore 必要 entry 檢查 hook
- feat: sync-pull 自動清理超期 backup_dir
- chore: untrack PM_INTERVENTION_REQUIRED runtime state

---

## [1.35.3] - 2026-05-28

### Summary
fix: sync-push 無變更時 early-exit 避免空 commit

Changes: 1 fix

- fix: sync-push 無變更時 early-exit 避免空 commit

---

## [1.35.2] - 2026-05-28

### Summary
sync .claude configuration

---

## [1.35.1] - 2026-05-28

### Summary
fix: phase4-hook frontmatter YAML 區塊跳過 (PC-142 case 5); fix: 強化 project-init OUTDATED 警示顯眼度; fix: 修正 mcp_detector.py codegraph binary 名稱 (+5 more)

Changes: 3 fix, 5 docs

- fix: phase4-hook frontmatter YAML 區塊跳過 (PC-142 case 5)
- fix: 強化 project-init OUTDATED 警示顯眼度
- fix: 修正 mcp_detector.py codegraph binary 名稱
- docs: ticket-lifecycle.md 三明示文字微調
- docs: SKILL.md dashboard-first 落地（補前 session 遺留 commit）
- docs: 新建 PC-164 MCP binary 名稱同源誤判 anti-pattern
- docs: PC-163 Layer 2 補強 — 表格後橋接 + 防護三層適用條件
- docs: 新建 PC-163 PM-worktree ticket md 偏離 error-pattern

---

## [1.35.0] - 2026-05-27

### Summary
feat: 升級 skill-cli-error-feedback-hook 加入系統功能缺失分類; feat: 並行受控實驗 + PC-137/ARCH-015 規則升級; feat: 建立 pm-rules/ticket-handoff-archaeology.md（接手考古 SOP） (+78 more)

Changes: 19 feat, 4 refactor, 6 fix, 37 docs, 10 chore, 5 test

- feat: 升級 skill-cli-error-feedback-hook 加入系統功能缺失分類
- feat: 並行受控實驗 + PC-137/ARCH-015 規則升級
- feat: 建立 pm-rules/ticket-handoff-archaeology.md（接手考古 SOP）
- feat: 新增 install-guide-edit-reminder-hook (PC-159 Hook 層)
- feat: 升級至 hook-system-methodology § 6 觀察類工具雙重身份設計
- feat: SessionStart source diagnostic hook 用於 bg session resume 觀察
- feat: 為 3 hook 啟用 continueOnBlock（4 處註冊）
- feat: handoff gc 新增 --force 清理 task-chain handoff
- feat: resume 擴充 target_ticket_id 反向查找
- feat: inline pyproject_scanner API 消除 CLI sys.path hack
- feat: claim 預設不執行 AC verification + complete 並行安全分析
- feat: cbm + codegraph MCP detector 整合 project-init check
- feat: S6 wire complete status precondition (B11/B13/B15 green)
- feat: S5 wire set-acceptance status precondition (B6-B10 + E2 green)
- feat: S3 wire append-log status precondition (B1-B5 + E1 green)
- feat: S1 add require_in_progress helper (status precondition)
- feat: append-log CLI 自動降級 H2 → H3（ 方案 B 落地）
- feat: ticket create ID 掃描改用 main ref 聯集（B3 GREEN）
- feat: 建立 test-assertion-design skill
- refactor: charset guard find_violations 重構為 CATEGORY_MAP 統一 lookup
- refactor: 刪除 handoff hook dead code get_active_version
- refactor: 部分拆分 handoff-auto-resume-stop-hook 抽出 session 管理模組
- refactor: has_background_agents 提升出 scan 迴圈為一次性 bool
- fix: 清理 衍生：substring 比對 + cache 殘留 + sync-preserve 過時 + schema PC 引用
- fix: post-test-hook 加 ticket body 寫入豁免
- fix: 移除 SKILL.md 3 個 ✓ emoji 違反規則 3
- fix: 修復 install + runtime path 兩個 framework bug
- fix: 修正 .mcp.json --load-extension 路徑（採方案 B）
- fix: 縮窄 post-test-hook ANALYZER_WARNING_PATTERNS 避免誤報 jest console.warn
- docs: basil Layer 2 補審查回應 - 補三明示 Consequence/Action + 表格 OR 說明
- docs: ticket-body-schema.md IMP 安裝指令 acceptance 條件補強 (PC-159 三層防護收尾)
- docs: Layer 2 補修 basil 審查 2W+2I 回饋
- docs: 升級 worktree-operations 與 parallel-dispatch 為策略 C
- docs: parallel-dispatch.md 新增 bgIsolation:none 並行安全警告
- docs: worktree-operations.md 新增 bgIsolation 策略選擇章節
- docs: 錯誤學習雙通道 + 衍生 追蹤建立
- docs: 對齊 CC plugin 管理機制
- docs: 新增 /goal × acceptance 邊界章節
- docs: PC-092 v2 案例補強（/ 並行 commit）+ PM 自評
- docs: 鏡像 memory 升級四問檢查至 auto-load + pm-role 路由補強
- docs: ANA 驗收修正 + PC-161 固化 + .1 closed
- docs: PC-160 PM 跳過升級評估閘門直接寫 memory 處理 session 浮現洞察
- docs: .2 實機驗證落地 + SessionStart source 對照表
- docs: footer 描述移除具體 ticket ID 純粹符合 PC-083
- docs: session-switching-sop 補充 /resume bg session 場景
- docs: 新增 claude agents --json 速查附錄段落
- docs: 整併 acceptance 反模式表 DRY + Why 欄 + Action 步驟
- docs: Layer 2 修正反模式範例英文混入
- docs: 遷移既有 acceptance 「npm test 100%」為 complete-time 語義 + 文件規範完善
- docs: Layer 2 微調收尾責任段落
- docs: 補強 mint-format-specialist 收尾責任段落
- docs: PC-074 補升級備註指向 language-constraints 規則 5
- docs: language-constraints 新增規則 5 字元集子集動態驗證
- docs: 文件落地三 MCP 路由與 cbm 限制（方案 B 改良）
- docs: 建立 PC-159 安裝指令未在 fresh shell 驗證
- docs: 新增 PC-158 — mint-format-specialist 視覺標記場景 emoji 違規
- docs: 新增三 MCP 設計對照表與三刀流工作流決策樹至 search-tools-guide skill
- docs: 新增 IMP-077 測試 helper 設計反模式
- docs: 新增 IMP-076 skill packaging install/runtime 二態盲點（ 衍生）
- docs: 新增 PC-157 + IMP-075（.2 衍生）
- docs: language-constraints 規則 3 補規格文件 emoji 豁免條款
- docs: 修正 PC-115 既有 6 處「數據」→「資料」 + Session 總結 worklog
- docs: Layer 2 basil 審查修補 + PC-115 deadlock 變體章節 + spawn
- docs: PM cwd auto-switch 到 agent worktree 錯誤模式記錄
- docs: 新增 PC-155 auto-stage × worktree 並行編輯同檔造成 merge conflict
- docs: 落地 worktree 派發防護方案 A1+B1
- chore: gitignore 擴大 hook-logs 覆蓋嵌套 skill 目錄 + 接受 IMP-054 auto exec bit
- chore: allow ZIP install verification commands (.2 leftover)
- chore: 補 test_post_test_hook.py exec bit
- chore: spawn ticket 落地 + dispatch plan 註記
- chore: 正規化版本發布時的權限需求變更檢查
- chore: 固化 worktree 派發失敗為 PC-154 error-pattern
- chore: 補提交 .2 第二次中斷紀錄 + 修正 handoff gitignore
- chore: 收斂 test-assertion 設計檔為 skill stub
- chore: compositional-writing 多輪審查第 2 輪修正 + complete
- chore: 套用第 1 輪審查 F1-F7 修正到 test-assertion-design skill
- test: test_mcp_detector 9 情境覆蓋 success/missing/index
- test: S7 add precondition × file_lock safety tests (D1-D2)
- test: S4 add force-usage logging tests (C1-C4 complete)
- test: S2 add conftest precondition fixtures
- test: TDD Phase 1-2 — B3 ID 掃描 main ref 功能設計 + RED 測試

---

## [1.34.0] - 2026-05-21

### Summary
feat: stop-worklog-handoff-sync-check-hook 整合 background_tasks 降級誤報; feat: handoff-auto-resume hook 整合 background_tasks 取代 started_at 推斷; feat: pm-role.md caveat 區塊信號判讀規則 + PC-153 新建 (+88 more)

Changes: 29 feat, 3 refactor, 16 fix, 29 docs, 8 chore, 6 test

- feat: stop-worklog-handoff-sync-check-hook 整合 background_tasks 降級誤報
- feat: handoff-auto-resume hook 整合 background_tasks 取代 started_at 推斷
- feat: pm-role.md caveat 區塊信號判讀規則 + PC-153 新建
- feat: 遷移 worktree skill 專用 hook (7 個) 至 .claude/skills/worktree/hooks/
- feat: 遷移 wrap-decision-tripwire-hook 至 .claude/skills/wrap-decision/hooks/
- feat: 遷移 ticket skill 專用 hook (20 個) 至 .claude/skills/ticket/hooks/
- feat: uv-tool-staleness-check-hook 偵測 7 skill source vs installed 漂移
- feat: branch-status-reminder 列全量 + PC-076 防護落地
- feat: 實作 ticket track hook-health CLI 子命令
- feat: 擴充 hook-health-monitor 加觸發頻率掃描與 session marker
- feat: hook_health 核心引擎（scan/classify/evaluate/marker）
- feat: ticket migrate collision detection (dry-run warn + default reject + --force-overwrite)
- feat: ticket complete 自動 git add metadata + 提示 commit 指令（方案 D）
- feat: PC-093 exempt 白名單納入 history 類別
- feat: commands/ 下 4 檔批量加 file_lock 保護
- feat: lifecycle.py 4 處 load→save 加 file_lock
- feat: file_lock 包圍 extract_and_write_context_bundle load→modify→save
- feat: fcntl Windows conditional import + explicit NotImplementedError fallback
- feat: Phase 3 GREEN — 注入 _file_lock 於 update_* 消除 logical race
- feat: worktree merge reminder cleanup + SessionStart audit (PC-149)
- feat: enhance git-index-lock-cleanup hook with GUI app detection hint
- feat: add ticket track dispatch-readiness CLI (pending review)
- feat: complete dispatch-validate CLI (linux+basil reviewed)
- feat: add ticket track dispatch-validate CLI (Context Bundle sanity check)
- feat: add CLI append-log H2 content warning
- feat: add PreCommit homoglyph guard hook (PC-150 protection)
- feat: phase4-decision-enforcement-hook fenced code block 豁免
- feat: ticket track parallel-check 子命令偵測子任務衝突
- feat: sync-claude-push 改善 revert commit 分類與淨效應摘要
- refactor: 抽 lib/file_lock.py + _append_unique_to_list_field helper
- refactor: improve dispatch-readiness code quality
- refactor: improve dispatch-validate code quality
- fix: ticket track append-log 替換 Schema 章節 placeholder
- fix: 修正 pm-role.md + PC-153 共 13 處「信號→訊號」跨海峽用語
- fix: get_tickets_dir 移除存在性檢查，v1+ 主版本三層化
- fix: _ABSOLUTE_CLAUDE_PATTERN 加 lookbehind 防雙層 .claude/ 多重匹配誤判
- fix: 修 test_track_batch 3 個 stale exit code 期望（1→2）+ PC-151 basil 修訂
- fix: 修 test_track_acceptance 4 個 stale exit code 期望（1→2）
- fix: 擴充 phase-completion-gate-hook 主檔 regex 涵蓋 -main/-work-log suffix
- fix: dedupe ticket frontmatter I/O in handoff stop hook
- fix: align ticket CLI exit codes to three-value contract
- fix: correct dispatch-active.json path in checkpoint_state
- fix: worktree skill path/import mismatch
- fix: runqueue --context=resume 優先讀 target_ticket_id
- fix: 移除 settings.local.json PreToolUse:Agent 重複註冊
- fix: 修復 mint 形似字混淆「汲染」→「汙染」3 處
- fix: validator _is_placeholder 對非表格描述性 N/A 字面豁免（PC-138/PC-144 家族延伸）
- fix: agent-dispatch-validation-hook 補 pyyaml dep 修 ModuleNotFoundError
- docs: hook-architect-technical-reference 補 + -143 缺口
- docs: 追加 案例（acceptance 列表中文描述 inline N/A）
- docs: PC-068 擴充 ANA 階段案例
- docs: migrate-command.md 加入「前置檢查（強制）」章節
- docs: sync migrate-command.md with --force-overwrite flag and collision detection behavior
- docs: 落地 PC-152 ticket migrate 撞既有目標 ID 靜默覆寫
- docs: 同步 ticket complete --no-stage flag 至 SKILL.md / ticket-lifecycle.md
- docs: 新增 stale test exit code 期望飄移錯誤模式
- docs: Phase 4 評估完成 — 三視角共識無阻擋性重構，4 項延後追蹤建 spawned tickets
- docs: 啟用 Claude Code worktree.bgIsolation:none 設定
- docs: neutralize ticket ID references in single-source-io rules
- docs: add single-source I/O collection rules SSOT
- docs: neutralize ticket ID references in cli-exit-code-rules
- docs: add CLI exit code layering spec + complete parent ticket
- docs: add 3b dispatch-readiness check section to task-splitting.md
- docs: fix language-constraints violation in track-command.md
- docs: 修正 basil Layer 2 審查發現（H3 層級說明 + 場景辨識訊號）
- docs: 新增 PM 預寫策略放 Context Bundle 三條款規範
- docs: add normalize whitelist and grep verification to mint agent
- docs: merged worktree no post-complete cleanup + fix
- docs: IMP-074 + ticket H2→H3 schema fix
- docs: askuserquestion-rules 新增規則 7 多子任務必含平行派發選項
- docs: 新增 IMP-073 Logger 方法解構導致 this 遺失 + promise hang error-pattern
- docs: PC-148 Layer 2 修正 + complete
- docs: 建立 PC-148 hook 雙重註冊 error-pattern
- docs: 修正 compositional-writing Layer 2 C 段 5 類風格建議
- docs: 補 fixture ImportError 靜默 fallback 註解
- docs: 新增 2 原則卡 + 3-reviewer 33 issue 修正
- docs: 追加案例 #2 agent-dispatch-validation-hook 漏 sync
- chore: chmod +x 6 個 hook lib/tests 檔案
- chore: 修正 hook tests 執行權限（IMP-054 自動套用）
- chore: sync pre-existing W17 ticket metadata and worklog updates
- chore: commit orphaned complete metadata + settings allow Skill(error-pattern)
- chore: 完成 ticket（status=completed）
- chore: complete ANA ticket pair + spawn 4 children
- chore: 收尾 /041 ticket md 與 effort test 檔 exec mode 修正
- chore: l10n-sync-verification-hook 加 continueOnBlock:true
- test: handoff-auto-resume hook main stdin 整合測試 4 路徑
- test: 補實作檔案（fork mode assert）
- test: Phase 2 RED v2 — 模擬 update_* race 確認真紅
- test: Phase 2 RED 7 測試實作 全紅 baseline
- test: Phase 2 RED 測試 — worktree merge reminder + SessionStart audit
- test: 新增 conftest autouse fixture mock track_snapshot 檔案系統掃描

---

## [1.33.0] - 2026-05-14

### Summary
feat: 6 個中頻 strict-validator hook 加 effort 感知; feat: 類別 A 剩餘 6 hook 加 effort 感知; feat: hook 系統 effort 感知（類別 A 高頻 4 hook） (+9 more)

Changes: 4 feat, 4 refactor, 2 fix, 1 docs, 1 chore

- feat: 6 個中頻 strict-validator hook 加 effort 感知
- feat: 類別 A 剩餘 6 hook 加 effort 感知
- feat: hook 系統 effort 感知（類別 A 高頻 4 hook）
- feat: dispatch-active GC + TTL 降為 1h
- refactor: 補齊 _update_ticket_id_references 六欄位 + 收斂 monkeypatch + 降低 local import
- refactor: test_migrate_reverse_refs.py Phase 4 三項共識重構
- refactor: process-skip-guard-hook 三項細節改善
- refactor: 統一 hook active ticket 解析機制
- fix: 修復 create.py child_info/new_ticket where 字串格式防護
- fix: ticket create 對 parent ticket 字串格式 where/who 防護
- docs: 固化「事實判斷必擋 + effort 解耦」設計鐵則為 hook 設計指引
- chore: 遷移 settings.json hook command 至 args 陣列形式

---

## [1.32.0] - 2026-05-14

### Summary
feat: 派發前假設驗證機制 Phase A 落地; feat: cognitive-load.md 新增監測校準框架章節 + 結案; feat: proposal-evaluation-gate hook 新增 status=draft 豁免 + 規則 light 收斂純語意 (+48 more)

Changes: 9 feat, 5 refactor, 11 fix, 23 docs, 3 chore

- feat: 派發前假設驗證機制 Phase A 落地
- feat: cognitive-load.md 新增監測校準框架章節 + 結案
- feat: proposal-evaluation-gate hook 新增 status=draft 豁免 + 規則 light 收斂純語意
- feat: ticket complete 加入 pending children blocking + --force 豁免
- feat: Phase 3b 實作完成 — ticket track list --top 10 + --all
- feat: 新增 ticket track dashboard 聚合視圖（Phase 3b）
- feat: 新增 ticket track td-status 子命令（PC-094 TD 清單校準）
- feat: 審查模式關鍵字豁免 worktree 強制
- feat: build staleness check SessionStart hook
- refactor: process-skip-guard main emit 點收斂
- refactor: Phase A 精準裁剪，總 token 減 ~5.5K
- refactor: is_stale_in_progress 改為 compute_stale_minutes 薄包裝（DRY）
- refactor: 遷移泛化 3 個 .claude/ 違反規則 8 檔案
- refactor: error_pattern_attribution 6 項低優整理
- fix: phase-completion-gate 三層 guard 過濾 ticket md 文本引用誤判
- fix: sync ALLOWED_FILTER_SITES resume.py 193 to 195
- fix: 對齊 VALID_SECTIONS 與 ticket-body-schema.md 補入「重現實驗結果」
- fix: phase4-hook 跳過 Schema placeholder 區塊內 PC-093-exempt 範例字串
- fix: phase4-hook 拒絕訊息加白名單清單 + inline 提示
- fix: self_check_visibility_checker 改前綴匹配支援 H3 補充說明
- fix: ticket-quality-gate-hook type-aware 觸發 + 移除 Flutter 硬編碼
- fix: _is_placeholder 表格情境豁免 + acceptance_auditor consolidate (PC-138 / PC-144 治本)
- fix: 泛化 thyme-extension-engineer 與 oregano-data-miner 移除產品名稱與書城列舉
- fix: phase4-hook 新增 [ref] 行豁免修復 Context Bundle 誤判
- fix: phase4-hook 新增 rule-quote 豁免類別（PC-093 治本）
- docs: 規則文件收斂 //PC-146 修復對應
- docs: 新增 PC-146 PC-093 exempt marker 位置誤用
- docs: 新增 PC-145 Stale CLI install 偽裝 validator bug
- docs: priority normalization 介面評估結論採方案 C（維持 + cross-ref）
- docs: 新增 PC-144 validator TODO/TBD 字面誤判 placeholder
- docs: 跨模組 _ private import 評估結論採方案 B（rule of three 未達）
- docs: cognitive-load.md 補三明示缺口（Layer 2 follow-up）
- docs: Layer 2 修正 claude-code-tools-reference.md
- docs: 補 initialPrompt/memory 節三明示（二次審查修正）
- docs: 補充代理人 frontmatter 撰寫指南（8 新欄位 + 升級建議清單）
- docs: 新增 Claude Code 進階工具參考索引
- docs: 補 reference-stability-rules.md 規則 8 豁免機制章節
- docs: ANA 評估 7 個 .claude/ 規則 8 違反 + B 類 5 檔加豁免註解 + spawn /
- docs: 補 ticket SKILL.md dashboard + list 預設行為文件
- docs: 補入案例 4 ( complete) + 跨 session 重現警示
- docs: 補 /080 遷移成果記錄與路徑修正
- docs: 新增 PC-143 lavender Phase 1 spec 對既有 CLI 行為假設未驗證
- docs: 新增 PC-142 phase4-hook 字面抓觸發詞誤判規則引用
- docs: 新增 PC-141 監測類 ANA acceptance 未預先區分訊號類型
- docs: 新增 PC-140 + IMP-072 記錄本 session 兩個 framework bug
- docs: 補 SKILL.md td-status 同步 + ticket completed 收尾
- docs: Layer 2 修正（P2 違規）
- docs: 同步 td-status 子命令到決策層文件
- chore: test_ticket_quality_gate_type_aware.py +x 權限修正
- chore: 補 漏帶的 chmod +x
- chore: 補齊 test_build_staleness_check_hook 測試檔執行權限

---

## [1.31.0] - 2026-05-12

### Summary
feat: 新增 chrome-extension-mcp-debug SKILL; feat: 新增 ticket track stale-list 子命令列舉 stale ticket 明細; feat: framework-rule-edit hook 補 edit metrics log (+134 more)

Changes: 35 feat, 5 refactor, 25 fix, 59 docs, 13 chore

- feat: 新增 chrome-extension-mcp-debug SKILL
- feat: 新增 ticket track stale-list 子命令列舉 stale ticket 明細
- feat: framework-rule-edit hook 補 edit metrics log
- feat: humanize PC-093 hook invalid exempt marker output
- feat: hook-completeness-check 支援雙層 hook 架構掃描
- feat: wrap-tripwire context-aware blacklist filter (.1.1.2)
- feat: wrap-tripwire pytest 環境豁免 (.1.1.1)
- feat: 建立 .claude/hooks/pyproject.toml + CLAUDE.md §5
- feat: PC-115 重啟調查收斂 + 並行派發 ≤ 2 防護落地
- feat: PC-115 trigger 計數機制設計落地
- feat: 擴充 ana_spawn_consistency_checker 支援 heading-based spawn 偵測
- feat: auq-option-pattern-detector 新增 §3.4-bis 表格選項偵測 + E6 豁免
- feat: handoff --next CLI 與 target_ticket_id 欄位（L2-A）
- feat: SessionStart 提示語改寫 + Stop hook terminal 過濾
- feat: 實作 ana_spawn_consistency_checker + acceptance-gate-hook Step 2.5.2 整合
- feat: basil-writing-critic Layer 3 升級加入 zhtw-mcp 機械層審查
- feat: 新增 acceptance-gate-hook Layer 1 自檢可觀測性 checker
- feat: hook 註冊 + SOP/SKILL.md 引用 + follow-up
- feat: 實作 handoff --from-worklog CLI + Stop hook 雙軌同步偵測
- feat: S1 lib/worklog_parser.py + 12 RED tests 全綠
- feat: branch-verify-hook 跨專案豁免清單退化 + deny 切換指令
- feat: main-thread hook 跨專案編輯放行
- feat: wrap-tripwire hook S2 log 補 matched_keyword/prompt_excerpt
- feat: 建立 Hook 降級觀察期方法論與快速恢復機制
- feat: ANA 5/5 + Method 6 落地（hook log 反推 12 簡體字）
- feat: ANA 5/5 完成 + detector self-test 第五層落地
- feat: codepoint-aware 污染偵測工具落地，實證 推論
- feat: acceptance-gate 純文件 IMP 訊息差異化
- feat: 新增 wrap-skill-yaml-consistency-hook + 雙向映射檔
- feat: 整合 zhtw-mcp 跨專案可用性檢查（hook + sync 排除）
- feat: proposal-evaluation-gate PreToolUse Hook 落地
- feat: PROP 模板新增 Reality Test 必填章節
- feat: 實作兄弟 blockedBy 4 條件違規偵測 Hook
- feat: 新增 cognitive-load.md 3b 派發前閾值章節
- feat: hook-completeness-check 自動 commit chmod 修正
- refactor: hook is_ticket_completed delegate 至 lib SSOT
- refactor: branch-verify-hook 改用 git_utils.find_target_repo
- refactor: 降級 Phase 3b P3 五 Hook（worklog-format / utf8-integrity / language-guard / comment-qa / file-type-permission）
- refactor: 降級 Phase 3b P1 三 Hook（parallel-dispatch / bash-edit-guard / acceptance-gate）
- refactor: zhtw-mcp hook 探測機制改為 file-based 三層 scope
- fix: commit-msg-layer2-marker-check-hook 補 uv-run shebang + pep723 pyyaml dep
- fix: 移除 TestK_DocSync test_k2/k3 對齊 / 解耦
- fix: 4 檔測試 assert 對齊（Group 4+5+6+7 共 11 failures）
- fix: stop hook 測試對齊現行 API（Group 2+3 共 18 failures）
- fix: test_ticket_tracker.py 廢棄 CSV tracker 整檔 skip
- fix: test_analytics.py stale module reference 整檔 skip
- fix: tech-debt-reminder 改用 hook_utils.parse_ticket_frontmatter
- fix: 5 hook 改用 hook_utils helper 支援 ticket 雙結構
- fix: 三 handoff hook silent fallback 改 noisy（PC-135 防護落地）
- fix: 補 pyyaml dep 修 .1 regression
- fix: lib handoff_utils SSOT delegate find_ticket_file 修子進程環境 stale GC
- fix: handoff-prompt-reminder 路徑解析改用 find_ticket_file 支援三層階層
- fix: 修復 stop-worklog-handoff-sync-check-hook 三根因
- fix: handoff 機制 L1 三項同步修復（GC delegate + 移除 to-source + terminal 防護）
- fix: stop-worklog-handoff-sync-check-hook 加 _extract_handoff_section helper（SOT-mirror）修 false positive
- fix: 修復 agent-commit-verification-hook SubagentStop schema 違反
- fix: 修復 subagent-stop-dispatch-cleanup-hook SubagentStop event schema 違反
- fix: stop-worklog-handoff-sync-check-hook 改用 top-level systemMessage
- fix: runqueue --context=resume 解析 direction 取出 target
- fix: handoff stop hook 計數前 stale 過濾 + 剛建豁免窗口
- fix: phase-completion-gate-hook 排除 ticket md 與 worklog 主檔
- fix: ticket-quality-gate keyword 縮緊 + 路徑黑名單
- fix: hook stdin field naming camelCase → snake_case
- fix: layer-boundary-validator + doc-sync-check 補 pyyaml uv script 依賴
- fix: 縮窄 detect_task_type explicit phase 掃描至第一行
- docs: 補修整檔 emoji 違規（language-constraints 規則 3）
- docs: 套用 Layer 2 審查修正——SKILL Workflow C 三明示與分類完整性
- docs: MCP E2E 驗證 checklist 落地 readmoo.md + SKILL 書庫類範例
- docs: 建立 docs/bookstores/ 書城測試目標 reference 架構
- docs: 套用 Layer 2 P2 修正——SKILL 三明示與結構一致性
- docs: Layer 2 補修 §3 三明示 (Why/Consequence/Action)
- docs: framework-asset-separation §3 Skill Hook 雙層架構規範
- docs: 執行 方案 D 混合策略遷移
- docs: 建立 PC-139 index.lock GUI app fork 為衝突來源 error-pattern
- docs: ARCH-020 Layer 2 P1 修正
- docs: ARCH-020 補測試檔 script header 反模式變體條款
- docs: 修正 PC-138/IMP-071 Layer 2 P1 違規
- docs: 新增 TEST-007 archived 模組測試處理 idiom
- docs: 新增 PC-138 + IMP-071 ( 雙通道記錄)
- docs: ANA complete + spawn / (yaml deps gap)
- docs: 清理 hook-downgrade-observation.md 22 處 W10-* 引用
- docs: 清理 hook-downgrade-observation.md 8 處 / ticket ID 引用
- docs: cognitive-load.md §3b 章節 ticket ID 引用抽象化
- docs: hook-downgrade-observation 加入兩類機制定義與 Extended 觀察數據
- docs: 新增 PC-137 並行派發 .claude/ Edit deny 反模式
- docs: ANA retrospective complete + PC-136 落地 + W17 ticket 鏈收尾
- docs: 落地 PC-136 規則層三層升級（quality-common §1.2.6 + ANA 方法論 callees + 派發模板）
- docs: PC-135 子代理人 pytest 通過 vs hook 子進程環境失準
- docs: 升級 handoff 純指針設計原則至框架方法論層
- docs: 落地 AUQ S1-S6 訊號 + 三明示自檢 checklist
- docs: sync handoff --next / target_ticket_id to SKILL references
- docs: 改寫 ticket_system 4 處「待恢復任務」對齊 L2-B 設計
- docs: 建立 PC-134 ANA-self-reference-irony error-pattern
- docs: 三份規則文件同步修訂——ANA Solution spawn 規劃落地強制條款
- docs: 新增 PM ANA 驗收 checklist 三明示問題（Solution spawn 一致性）
- docs: bay-quality-auditor 審計 Phase 3b Hook 削減比 57.8% vs 預估 85% 差距 27.2 ppt + spawn
- docs: PC-133 代理人對同性質任務接受/拒絕不一致
- docs: Layer 2 P1+P2 修正 + trigger 計數機制 spawn
- docs: PC-115 真根因收斂為候選 1 transient runtime（4 子實驗閉環）
- docs: cognitive-load.md 跨進程同步修復豁免條款落地（ ANA 收斂）
- docs: 整合 hindsight + multi-pass 顆粒度
- docs: 案例 2 三明示形式對稱化（Layer 2 P2 建議落地）
- docs: 擴充案例 2 — PM append-log 違反
- docs: 外部佐證落地 + Anthropic Issue 監測 tracker
- docs: 新增 — Hook self-check 警示是被忽視的反推資料源
- docs: 新增 — 外部工具權威性預設質疑
- docs: 新增「動態驗證取代靜態維護」根本性解法章節
- docs: 撰寫 PC-130 規範性文字 dogfooding 違規 error-pattern
- docs: 新增 ARCH-022 hook 用 CLI 探測產生跨界隱性副作用
- docs: 釐清 ANA 路線方法論補強
- docs: 新建 IMP-070 error-pattern hook stdin 欄位命名混淆
- docs: 新增 uv script transitive 依賴未宣告 — `lib/` 共用模組引入 yaml 不自動安裝
- docs: 新增 規則存在但 agent 行為層未遵守 — agent-definition-standard 規範與實際輸出落差
- docs: P2 雙 hook 改善 — checklist 補強 + deny 訊息現況驗證
- docs: WRAP_SKILL_TRIGGER 訊息 Layer 2 殘留違規精緻化
- docs: agent-dispatch-template Layer 2 剩餘違規批次修正
- docs: AGENT_PRELOAD 規則 7 新增程式碼大檔讀取子節
- docs: 解決 ARCH-010 編號衝突，重編號 module-assembly-omission 為 ARCH-021
- docs: SKILL 外部依賴追蹤規則降級執行
- docs: 補 #11 前置條件三明示完整化
- docs: 新增 /clear 前 main 未提交變更強制檢查規則
- docs: sync compositional-writing and wrap-decision
- docs: 套用 compositional-writing 改寫 parallel-evaluation 5 檔
- docs: 擴充 decision-trigger-binding 涵蓋將來/以後 + worklog 排程原則
- chore: 建立父+5子 ticket 收斂 Chrome Extension MCP 實機驗證後續
- chore: 補齊 6 個 hook 檔案執行權限（IMP-054）
- chore: 累積 handoff archive 清理權限（.4 stale handoff JSON）
- chore: 累積本機 Bash 權限（worklog/handoff/git lock cleanup）
- chore: 補上測試檔執行權限 (IMP-054)
- chore: session 2+3 base rate 完成 — 6/6 Edit success, deny 0%
- chore: session 1 base rate 數據點 — 2/2 Edit success
- chore: ticket complete + tests exec bit 補齊
- chore: 同步 hook 自動產出 — .4 結案 ticket md + main worklog 條目 + pyyaml 評估報告刷新
- chore: 拆分 11 PROP 子 ticket — 5 standard + 6 heavy
- chore: ticket complete + hook 設可執行
- chore: hook-completeness-check 自動修正 exec bit (IMP-054)
- chore: auto-fix executable permissions for hook files (IMP-054)

---

## [1.30.0] - 2026-05-04

### Summary
feat: commit-msg Layer 2 marker check hook 補事後維度防護; feat: framework-rule-edit-skill-trigger-hook + lifecycle.py 改用 framework_paths SSOT; feat: 擴增 claim WRAP 三問新增 S 問（framework 路徑提示） (+8 more)

Changes: 3 feat, 2 refactor, 4 docs, 2 chore

- feat: commit-msg Layer 2 marker check hook 補事後維度防護
- feat: framework-rule-edit-skill-trigger-hook + lifecycle.py 改用 framework_paths SSOT
- feat: 擴增 claim WRAP 三問新增 S 問（framework 路徑提示）
- refactor: framework-paths SSOT 拆 strict/broad + lifecycle.py S 問改用 broad
- refactor: 抽出 framework-paths.yaml SSOT + lib/framework_paths.py 共用模組
- docs: 設計 Layer 1 自檢 prompt 模板
- docs: agent-dispatch-template 新增 PM 自做 framework 規則編輯流程章節
- docs: Layer 2 審查後微調規則 6 為機會成本語氣
- docs: 新增 ai-communication-rules 規則 6 估時禁令條款
- chore: 補正 hook 檔案執行權限為 755
- chore: Layer 2 by basil-writing-critic — 吸納 3 P2 修正

---

## [1.29.0] - 2026-05-03

### Summary
feat: 規則 6.1 框架 ticket 版本歸屬補強 + PC-121; feat: runqueue stale in_progress 標註; feat: runqueue readiness 標註 (+52 more)

Changes: 24 feat, 3 refactor, 8 fix, 15 docs, 2 chore, 3 test

- feat: 規則 6.1 框架 ticket 版本歸屬補強 + PC-121
- feat: runqueue stale in_progress 標註
- feat: runqueue readiness 標註
- feat: handoff 寫入 exit_status 欄位
- feat: runqueue --context=resume 讀 handoff exit_status 並標 tag
- feat: handoff --auto 整合 Context Bundle 抽取器
- feat: session-start NeedsContext 警示摘要（盲區 E）
- feat: worktree-zombie-cleanup-hook (SessionStart PID 死活檢測 + 自動 GC)
- feat: skill-cli-error-feedback-hook 補充模式（偵測 ErrorEnvelope 標記跳過引導）
- feat: create.py 業務錯誤改走 ErrorEnvelope 結構化通道
- feat: argparse 業務錯誤改走 format_error 結構化路徑
- feat: format_error 升級為雙路徑（legacy str + ErrorEnvelope）
- feat: ticket track log 新增 --section 過濾參數
- feat: append-log section 標題容錯（A+B 合併方案）
- feat: ticket track show 作為 full 的 alias
- feat: add-spawned 支援 nargs='+' 多 ID 對齊 Unix 慣例
- feat: ticket skill sync-check hook（C 路徑落地）
- feat: 套用 multi-view review 修正規則檔 （AC-5 待 PM 二次 review）
- feat: 補強 ticket skill 行為變更同步檢查規則（AC-4 待 PM multi-view）
- feat: 決策樹閉環流程（無法立刻決策時的合法 5 step）
- feat: 落地禁用無 ticket trigger 延後決策原則
- feat: multi_view_checker 加 nested YAML 結構誤用提示
- feat: Stop hook should_preserve_pending_json 對齊 CLI stale 規則
- feat: 抽 handoff_utils.is_handoff_stale 共用函式 + 4 情境單元測試
- refactor: acceptance-gate hook ana_spawned_checker 退場
- refactor: process-skip-guard get_active_in_progress_ticket short-circuit
- refactor: 抽取 section_locator helper 移除 4 處 section pattern 重複
- fix: test_create_source_ticket 5 斷言對齊 ErrorEnvelope 新格式
- fix: 修復 complete schema 錯誤訊息使用不存在的 append-log --content
- fix: handoff-reminder-hook 套用 stale 過濾並提示已過濾數
- fix: track_relations closed/superseded 分組 + grep lint 防護
- fix: handoff/auditor/checkpoint 6 處 terminal 對齊
- fix: view 層 board+stuck_anas+query 3 處 terminal 對齊
- fix: chain_analyzer.py 8 處 terminal 語意對齊
- fix: lifecycle 內部 terminal 語意一致性對齊
- docs: 升級 提煉 memory 為 framework 規則
- docs: 統一 ANA 落地語意 + 建立 field-semantics.md SSOT
- docs: track-command.md 同步 runqueue exit_status tag 說明
- docs: worktree SKILL 新增 Agent isolation worktree GC 機制章節
- docs: 新增 PC-120 + 修正 multi-view 整合無 trigger 延後違規
- docs: 新增 PC-119 parallel-evaluation 用法誤解 — 單派 linux 視角
- docs: 補強 .5 group 引導文件 PC-105 防護（ErrorEnvelope / hook envelope 偵測說明）
- docs: 撰寫 PC-118 ticket skill 行為變更未同步決策層反模式
- docs: ana-solution-schema 加 forbidden_format 段落明示禁 nested
- docs: 新增 PC error pattern — ANA multi_view_status nested YAML hook 誤判
- docs: 落地 4 反模式防護三件式
- docs: PC-115 真因調查計畫 + 4 spawned 子實驗 ticket
- docs: Hypothesis K 強形式被否證
- docs: PC-115 五輪實驗 + Hypothesis K + tickets 紀錄
- docs: 更新 subagent .claude/ Edit deny 根因為 runtime hardcoded（）
- chore: hook-completeness-check 自動加上 test file 執行權限 (IMP-054)
- chore: 補齊 4 hook test 檔案執行權限
- test: 新增 5+ 錯誤通道整合測試（驗證 .5 group 端到端行為）
- test: 補多行 nested YAML invalid 分支測試 case
- test: 三方 handoff stale 一致性整合測試（9 case 矩陣）

---

## [1.28.0] - 2026-04-30

### Summary
feat: resume --list 改採 runqueue 排序; feat: 落地 agent 自律 complete 收尾責任; feat: ANA ticket metadata validation hook (+19 more)

Changes: 4 feat, 8 refactor, 2 fix, 4 docs, 2 chore, 2 test

- feat: resume --list 改採 runqueue 排序
- feat: 落地 agent 自律 complete 收尾責任
- feat: ANA ticket metadata validation hook
- feat: active-dispatch guard for process-skip-guard-hook
- refactor: 解耦 wrap-decision 外部引用 + 移除違規 README
- refactor: extract _is_fully_unblocked predicate
- refactor: extract cascade messages to command_lifecycle_messages
- refactor: introduce ChildOutcome + classify/dispatch in cascade
- refactor: inject ticket_map into _cascade_unblock_children + extract _post_complete_cascade
- refactor: AUQ hook keyword dedup + DRY
- refactor: extract where.files parsing to hook_utils
- refactor: Phase 4b polish _resolve_path_classification
- fix: _is_placeholder regex 加字邊界避免 substring 誤判
- fix: process-skip-guard PEP 723 缺 pyyaml + IMP-069 錯誤學習
- docs: 整合官方 skill-creator 規範並以 compositional-writing 重寫
- docs: add UTF-8 enforcement template to hook-architect-technical-reference
- docs: record PC-113 + PC-114 error patterns + memory
- docs: 補完 track-command.md 常見錯誤實測症狀
- chore: restore exec bit on transcript_tail_reader and related test files
- chore: complete ticket body + YAML quote fix
- test: add cascade save-order contract tests + docstring
- test: add boundary tests for _resolve_path_classification

---

## [1.27.1] - 2026-04-29

### Summary
sync .claude configuration

---

## [1.27.0] - 2026-04-29

### Summary
feat: phase3b 完成 16 整合測試 GREEN（migrate 反向引用 W11 重組情境）; feat: phase3b 完成 type/phase guard + 關鍵字精確化 GREEN; feat: GREEN — _resolve_path_classification helper L1+L2+L3 整合 (+12 more)

Changes: 9 feat, 2 docs, 4 chore, 1 test

- feat: phase3b 完成 16 整合測試 GREEN（migrate 反向引用 W11 重組情境）
- feat: phase3b 完成 type/phase guard + 關鍵字精確化 GREEN
- feat: GREEN — _resolve_path_classification helper L1+L2+L3 整合
- feat: 新增 Schema H2 idempotent dedupe 防止重複 placeholder
- feat: upgrade PROP-009 checklist validation from WARNING to blocking
- feat: mcp-write-tool guard hook + tool-selection rule
- feat: WRAP 研究 serena MCP 必要性 + 修正 search-tools-guide 過時紀錄
- feat: AGENT_PRELOAD + thyme 加入工具選擇規則防止 serena MCP 誤選與 early stop
- feat: basil v4 改用 progressive disclosure 載入策略
- docs: 新增 PC-112 — subagent 對非程式碼檔案誤選 MCP 寫入工具
- docs: PC-059 retry6 補強 — 主 repo cwd .claude/ subagent Edit 失效
- chore: phase2 sage 測試設計 RED 骨架
- chore: 寫入 Context Bundle + claim ticket
- chore: worklog + settings.local.json 同步
- test: Phase 2 RED — _resolve_path_classification helper 測試

---

## [1.26.0] - 2026-04-28

### Summary
feat: 情境 C/D/F/G 加入 basil-writing-critic 視角; feat: 新增 basil-writing-critic 至 registry.yaml 和 decision-tree.md; feat: stuck-anas CLI + source ANA / group 提示行（.13/.14 方案 D） (+6 more)

Changes: 3 feat, 1 refactor, 2 docs, 3 chore

- feat: 情境 C/D/F/G 加入 basil-writing-critic 視角
- feat: 新增 basil-writing-critic 至 registry.yaml 和 decision-tree.md
- feat: stuck-anas CLI + source ANA / group 提示行（.13/.14 方案 D）
- refactor: track.py 雙 dict 消除 5 命令 if-elif 雙軌
- docs: agents README 新增 basil 前綴群組命名說明
- docs: 補強 multi-pass review 層次意識（writing-articles.md ）
- chore: complete IMP — basil agent 手抄改 @-import 重構
- chore: complete IMP — wrap-decision SKILL 納入決策路徑層因子 5-8
- chore: complete IMP — PM session 結束自檢 checklist

---

## [1.25.0] - 2026-04-27

### Summary
feat: error-pattern README 新增「抽象層級分析」必填章節 + PC-111 backfill; feat: compositional-writing SKILL 原則 3 升級為「意圖顯性與層級貼合」

Changes: 2 feat

- feat: error-pattern README 新增「抽象層級分析」必填章節 + PC-111 backfill
- feat: compositional-writing SKILL 原則 3 升級為「意圖顯性與層級貼合」

---

## [1.24.0] - 2026-04-27

### Summary
feat: IMP-B/C/D 落地（PC-111 升級 + 2 張新 IMP ticket）; feat: pm-judgment-interference-map （ IMP-A 直接落地）; feat: 強化 agent 自定義 H2 防護（PC-110 根因 B 落地） (+26 more)

Changes: 7 feat, 3 fix, 16 docs, 3 chore

- feat: IMP-B/C/D 落地（PC-111 升級 + 2 張新 IMP ticket）
- feat: pm-judgment-interference-map （ IMP-A 直接落地）
- feat: 強化 agent 自定義 H2 防護（PC-110 根因 B 落地）
- feat: ANA 雙根因分析落地 + IMP-1/2 + PC-110
- feat: 擴充 charset hook 涵蓋 emoji + PC-085 + 隱含表達 6 句型
- feat: agent-prompt-length-guard 新增軟提示層偵測缺模板關鍵字
- feat: 擴充 agent-ticket-validation 白名單支援情報蒐集類 agent
- fix: validate_execution_log_by_type 章節定位改用 line-anchored regex 避免 backtick 誤判
- fix: validator + hook body-check false negative 症狀修復
- fix: 修復 body-check h3 子標題誤判章節結束 bug
- docs: frontend-with-playwright 更新主文與 references + 新增 principles 卡片
- docs: compositional-writing 更新主文與 references + 新增 principles 卡片
- docs: 新增 requirement-protocol skill — 從需求確認到實作的對話協議
- docs: 新增 frontend-with-playwright skill — 框架無關前端開發協議 + Playwright 驗證
- docs: compositional-writing 五大原則 → 六大原則 + 情境 5b 文集管理
- docs: session-switching-sop — worklog/CLI handoff 雙軌同步
- docs: PC-111 新增 R5 素材跨層誤推 + 素材溯源鏈 + R1 改寫
- docs: .2 pm-judgment-interference-map
- docs: PC-111 PM 論述編造 + 根因淺層歸因雙層錯誤
- docs: ARCH-020 驗證邏輯跨進程重複實作架構教訓
- docs: 新增 parallel-evaluation --skip-basil opt-out + 重寫 thyme-doc-integrator description
- docs: basil-writing-critic v2（3 職責 + Hook 層化 + 6 句型偵測）
- docs: 建立 basil-writing-critic agent definition 檔案
- docs: .1 + .3 派發流程範本化前台產出
- docs: 更新 hook 技術參考文件補充 / 新功能
- docs: 新增二次審查強制執行原則至 document-writing-style 與 compositional-writing
- chore: 修正 新建 hook 檔案執行權限 (IMP-054 auto-fix)
- chore: auto-fix exec bit for test_language_guard.py (IMP-054)
- chore: HookCheck 自動加上 test 檔執行權限 (IMP-054)

---

## [1.23.1] - 2026-04-22

### Summary
docs: add rule 6 — positive framing in anti-pattern sections

Changes: 1 docs

- docs: add rule 6 — positive framing in anti-pattern sections

---

## [1.23.0] - 2026-04-22

### Summary
feat: 新增 SessionStart Hook 偵測 .claude/ 未排除檔案 (.3); docs: 補充 sync 腳本排除清單分類規範與開發 checklist; docs: add PC-109 runtime state missing sync exclusion (.2)

Changes: 1 feat, 2 docs

- feat: 新增 SessionStart Hook 偵測 .claude/ 未排除檔案 (.3)
- docs: 補充 sync 腳本排除清單分類規範與開發 checklist
- docs: add PC-109 runtime state missing sync exclusion (.2)

---

## [1.22.2] - 2026-04-22

### Summary
fix: 修復 sync 腳本遺漏 runtime state 排除清單

Changes: 1 fix

- fix: 修復 sync 腳本遺漏 runtime state 排除清單

---

## [1.22.1] - 2026-04-22

### Summary
docs: 新增「最重要的話優先說」資訊優先序原則

Changes: 1 docs

- docs: 新增「最重要的話優先說」資訊優先序原則

---

## [1.22.0] - 2026-04-22

### Summary
feat: show runqueue after auto handoff; fix: remove dead version flag from ticket track; docs: complete dispatch plan templates (+6 more)

Changes: 1 feat, 1 fix, 7 docs

- feat: show runqueue after auto handoff
- fix: remove dead version flag from ticket track
- docs: complete dispatch plan templates
- docs: update hook system guidance
- docs: expand worktree operation guidance
- docs: clarify hook test execution with uv
- docs: record subagent completion lifecycle pattern
- docs: point handoff prompt to runqueue
- docs: switch ticket resume entry to runqueue

---

## [1.21.1] - 2026-04-21

### Summary
docs: 補完 check/set-acceptance 語法組合表 + 決策樹 + 5 常見錯誤警示; docs: 補列 set-blocked-by / set-related-to / set-acceptance CLI 範例

Changes: 2 docs

- docs: 補完 check/set-acceptance 語法組合表 + 決策樹 + 5 常見錯誤警示
- docs: 補列 set-blocked-by / set-related-to / set-acceptance CLI 範例

---

## [1.21.0] - 2026-04-21

### Summary
feat: 落地 軸 C 規則面（runqueue spawned 加權）; feat: session-start hook 新增 spawned pending 提醒; feat: 落地 軸 D 規則面（session-switching-sop Spawned 推進清單） (+4 more)

Changes: 5 feat, 1 fix, 1 docs

- feat: 落地 軸 C 規則面（runqueue spawned 加權）
- feat: session-start hook 新增 spawned pending 提醒
- feat: 落地 軸 D 規則面（session-switching-sop Spawned 推進清單）
- feat: 落地 軸 B priority 繼承 + PC-105 CLI autopilot
- feat: 落地 軸 A+C 規則擴充 + PC-075 擴充（/042 complete）
- fix: _is_placeholder 剝除 HTML 註解後再判斷實質內容
- docs: 核心文件路徑示範改三層結構（v{major}/v{minor}/v{patch}/tickets）

---

## [1.20.0] - 2026-04-21

### Summary
feat: 優化 Context Bundle extractor P2 風格與增強項; feat: Context Bundle CLI wire-in (create + claim); feat: 實作 Context Bundle 自動抽取機制 (+25 more)

Changes: 12 feat, 1 fix, 11 docs, 4 chore

- feat: 優化 Context Bundle extractor P2 風格與增強項
- feat: Context Bundle CLI wire-in (create + claim)
- feat: 實作 Context Bundle 自動抽取機制
- feat: NeedsContext + Exit Status protocol + hook listener
- feat: sync completed_at to body Completion Info on ticket complete
- feat: type-aware ticket body schema
- feat: append-log VALID_SECTIONS 加入 Context Bundle
- feat: dispatch hook fallback 讀 ticket where.files
- feat: 新建 session-start-scheduler-hint-hook（排程上下文恢復）
- feat: 實作 ticket track runqueue 統一 scheduler CLI
- feat: ticket handoff --auto 自動生成模式
- feat: group ticket + 11 children 清理 遺漏項
- fix: patch validate_execution_log_by_type mock + close ticket
- docs: 新增 PC-107 Phase 3b 派發前未走拆分檢查
- docs: agent body 填寫責任標準化
- docs: 文件化 create --source-ticket 副作用 + parent vs source 對比表
- docs: PC-106 規則失效跳過讀 code + .2 claim
- docs: PC-105 新功能實作後缺乏文件引導整合（雙通道）
- docs: 補 runqueue scheduler CLI 引導文件（4 檔）
- docs: SKILL.md 補 ticket show 子命令使用範例與短 flag 對照
- docs: PC-104 Agent 執行邊界誤判導致結果未落地（雙通道）
- docs: 新增 PC-103 大型類比框架維度漏排（雙通道）
- docs: 補 group + 11 children Context Bundle + group methodology
- docs: 新增 PC-100 / PC-101 錯誤學習（雙通道記錄）
- chore: 並行 session 未提交變更收整（scheduler hint hook 測試 + + worklog）
- chore: complete .4 hook + group 收尾
- chore: show enhancement commit（他人並行產出收整）
- chore: .1 ticket show 實作登錄 + worklog 更新（pre-dispatch）

---

## [1.19.0] - 2026-04-20

### Summary
feat: 新增 ticket track dispatch-check CLI (PC-050 CLI 化); docs: worklog 進度追加 + PC-077 累積 Meta 循環案例; docs: 建立 plugin 管理準則文件 (+1 more)

Changes: 1 feat, 2 docs, 1 chore

- feat: 新增 ticket track dispatch-check CLI (PC-050 CLI 化)
- docs: worklog 進度追加 + PC-077 累積 Meta 循環案例
- docs: 建立 plugin 管理準則文件
- chore: 版號基底修正 + complete

---

## [1.18.0] - 2026-04-20

### Summary
feat: add TestDictFieldFlattenRegression tests; feat: Phase 4 添加檔級 self-reference 豁免機制; feat: implement PC-093 phase4 decision enforcement hook (+542 more)

Changes: 126 feat, 43 refactor, 103 fix, 228 docs, 39 chore, 5 test, 1 perf

- feat: add TestDictFieldFlattenRegression tests
- feat: Phase 4 添加檔級 self-reference 豁免機制
- feat: implement PC-093 phase4 decision enforcement hook
- feat: 新增文件撰寫明示性原則規則
- feat: tiered verdict for agent-dispatch-validation hook
- feat: Phase 3b GREEN 落地三命令決策建議型輸出
- feat: implement whitelist filter rules A-D
- feat: 擴充 FORBIDDEN_KEYWORD_MAP A-F 六類新 pattern
- feat: Phase 3b GREEN - dispatch_stats.py + hook JSONL event 寫入
- feat: Phase 3b 派發 3 - Group D+E + 主函式整合
- feat: Phase 3b 派發 2 Group B+F 5 層 fail-open 資料來源 + 模組邊界
- feat: Phase 3b 派發 1 (Group A+C) CheckpointState dataclass + _derive_checkpoint
- feat: agent-dispatch-validation Hook 新增禁止行為關鍵字衝突掃描
- feat: agent-dispatch-validation hook 偵測並行場景廣域 staging
- feat: 新建 agent-definition-standard 規則 + 補 2 agent 三區塊
- feat: 固化 PM prompt 職責邊界聲明模板
- feat: 刪除被取代的方法論檔 + 清理殘留引用
- feat: 實作 portability-check.sh 可攜性自動掃描腳本（Phase 1）
- feat: 擴充 ticket CLI close --reason 枚舉驗證
- feat: 建立 PC-090 推延性 close 反模式 error-pattern
- feat: 擴充 ticket-lifecycle.md close 條件規則（C1-C4）
- feat: 執行 PC-088 v2 find_files 子類因果驗證（Path A）
- feat: 依 E3 實驗結果更新 PC-088 v2 分類防護策略
- feat: wrap-tripwire-hook category 分流 + reflection_trigger
- feat: 更新 wrap-decision SKILL 觸發條件 + tdd-flow Phase 4 引用
- feat: 擴充 ticket deps 指令反思鏈深度警示（Layer 2）
- feat: 新增 pm-rules 反思終止閘門規則（Layer 3）
- feat: 擴充 wrap-triggers.yaml 新增 S4 反思訊號 + category 欄位
- feat: 新增 three-phase-reflection-methodology 終止條件章節
- feat: 新增 scripts/experiments/ 到 branch-verify-hook 豁免
- feat: 新增 ticket track deps 命令顯示衍生關係
- feat: 擴展 acceptance-auditor 與 gate-hook 檢查 spawned_tickets
- feat: WRAP skill A 階段擴充 tool-selection layer
- feat: 新增 bash 規則五 heredoc 長文字傳遞預設
- feat: 新增 set-acceptance 和 validate 子命令（）
- feat: 新建 ticket-frontmatter-validator Hook 事後警告 frontmatter YAML 違規
- feat: §5.4 Layer 4 新增訊號偵測/觸發閾值/PM 降權三表（）
- feat: §5.11 監測機制具體化（019.5 Phase A 落地）
- feat: 新增規則 5 權力不對等下的對話品質（.2）
- feat: 新增 writing-articles 完整文章情境 reference
- feat: 擴充 charset guard hook 偵測日文漢字污染
- feat: 升級 writing-prompts 為 ai-communication-rules 框架規範
- feat: wrap-decision skill A 階段補框架檢查（PC-080 防護升級）
- feat: 新增規則四 PC-079 防護到 bash-tool-usage-rules.md
- feat: skills/ + templates/ emoji 全清 + .4.{1,2,3} complete
- feat: templates emoji 全清 + 拆 .4 為 3 子任務
- feat: Hook stdout emoji 替換為 ASCII 標記（PM 輸出污染源清理）
- feat: Phase 3b Commit 2 - CLI 整合 source-ticket 參數
- feat: Phase 3b Commit 1 - builder 層新增 source_ticket 支援
- feat: ANA spawned 非 terminal CLI 閘門（PC-075 Phase 2 遺留）
- feat: PC-072 charset guard 補強「隶/遗」攔截清單
- feat: ana_spawned_checker Phase 1 警告層 + dedicated field
- feat: tripwire-catalog.md L27/L96 清洗（ 5 子任務全完成）
- feat: SKILL.md 6 處正文前向引用清除（依 F 案指向尾部索引）+
- feat: AUQ payload 字元集攔截 Hook
- feat: source-verification.md L38 死連結修復
- feat: wrap-decision SKILL.md 專案術語清洗 + PC-073
- feat: wrap-decision SKILL.md description 從 423 字瘦身至 238 字
- feat: Ticket 建立年齡 stale 警告機制（PROP-010 方案 4）
- feat: 完成 + compositional-writing Skill 建立（11 代理人並行產出）
- feat: 實作互動層 + lifecycle 整合 + Group F/G/H/K 測試
- feat: commit 新建檔案（3 SOP + quality-common references）
- feat: 實作 AC 驗證執行層 5 函式 + Group D/E/I/J 測試
- feat: 實作 AC 驗證資料層 + Group A-C 測試
- feat: 升級 agent-commit-verification-hook 為 SubagentStop-driven + 文件更新
- feat: 升級 dispatch-tracker 為 SubagentStop-driven
- feat: 強化 PM 代理人狀態查詢防護（pm-role Step 0.5-A + 決策樹 + agent-status CLI）
- feat: 建立 Hook 完成訊號誤觸 ANA ticket + PC-070
- feat: 批次修復 37 處 subprocess 呼叫補齊 UTF-8 encoding
- feat: Windows 平台 Hook 跨平台支援三項核心改善
- feat: wrap-decision-tripwire-hook 實作完成（basil）
- feat: SKILL 簡化三問與 claim 觸發條件完成（thyme）
- feat: 規則 8 違規清理完成（thyme）
- feat: 執行 .claude/ 根目錄清理 — REMOVE 16 + ARCHIVE 2 + MIGRATE 2
- feat: Phase 1 功能規格設計完成（lavender）
- feat: acceptance-gate-hook 強制 ANA Solution multi_view_status 標註
- feat: PC-066 決策品質防護單點強制 + fallback 結構
- feat: 完成 Meta ANA — 開發流程摩擦力配置倒置結構性分析
- feat: 強化 saffron Phase 0 系統衝突檢查 checklist
- feat: 產出 proposal-evaluation-gate 規則 + 完成 M-1 ANA
- feat: 實作 agent-dispatch Hook 路徑分類與 .claude/ 豁免
- feat: 實作 acceptance-gate-hook 父 complete 前置 block 檢查
- feat: Phase 3b AUQ Option Pattern Detector Hook 實作（16 測試全綠）
- feat: ticket claim ANA 簡化 WRAP 新增 Reality Test 第四問（PC-063 防護 4）
- feat: 新增 ANA Ticket 模板「重現實驗結果」必填章節（PC-063 防護 1）
- feat: 修復 測試範本 版本字面值污染根治（F+D 方案）
- feat: 放寬 Hook 允許主線程直接編輯 .gitignore
- feat: 擴充 ticket claim 附加簡化 WRAP 三問提示
- feat: 10 個代理人加入 permissionMode: bypassPermissions + 新增 authoring guide
- feat: 父 complete 自動解鎖子 Ticket + children 警告
- feat: 全域授權 Edit/Write/Grep + 新增 + PC-058
- feat: 實作 ac_parser ( Phase 3b-B)
- feat: 實作 validation_templates ( Phase 3b-A)
- feat: Phase 1-2 產出（AC 解析器設計 + RED 測試）
- feat: 新增 Hook output JSON schema 驗證腳本
- feat: 新增 UTF-8 完整性檢查 Hook（）
- feat: version-consistency-guard 新增版本註冊狀態檢查（）
- feat: ticket create 版本存在性檢查（）
- feat: WRAP — 新增 Consider the Opposite + Zoom Out 搜尋範圍確認（）
- feat: 統一 emit_hook_output helper + 3 Hook 遷移（）
- feat: bash-tool-usage 新增 chpwd Shell Hook 環境警告（IMP-056）
- feat: acceptance-gate 新增 Complete 清單式驗證（PROP-009 面向 C）
- feat: PROP-009 面向 A — 新增 5 個 CLI 欄位命令
- feat: PROP-009 面向 B — create 清單式欄位驗證
- feat: agent-commit-verification-hook 新增 Hook error 自動摘要（）
- feat: acceptance-gate-hook 新增 error-pattern 衝突檢查（Step 2.7, ）
- feat: 新增 dispatch-record-hook 記錄代理人派發到 dispatch-active.json
- feat: .2 新增 Checkpoint 0.5 PM 進度更新時機
- feat: 新增 ticket track close 指令 + ~006 改用 close 結案
- feat: PM-代理人解耦自動化（snapshot 命令 + 查詢範圍限制）
- feat: 合併 PostToolUse:Bash hooks 從 12 個精簡為 7 個
- feat: 實作 ticket track search 和 list --version all
- feat: agent-dispatch-logger-hook 自動記錄 Agent 派發
- feat: 修正派工規則 — 從行數閾值改為 tool call 預算模型
- feat: 派工改善方案落地 — 規則更新三件組
- feat: 擴充 Worktree 狀態檢查流程（PC-039）
- feat: agent-commit-verification-hook 新增 worktree 合併檢查（）
- feat: 完成 — worktree-merge-reminder-hook 實作 + 註冊
- feat: + 實作完成 — ticket create why 必填 + commit-before-dispatch Hook
- feat: W2 規劃 — resume next-wave 修正 + 7 個實作 Ticket 建立
- feat: 新增 /version-release start 子命令 + 修復 handoff stop hook 誤觸發
- feat: 完成 — worktree 基底距離驗證 Hook 新增
- feat: /bugfix 新增測試完整性保護規則（）
- feat: 新增 evidence-driven-bugfix Skill（證據驅動除錯流程 ）
- feat: Wave 收尾流程加入多視角審查建議（）
- feat: 新增 session 經驗持久化提醒 Stop hook（）
- refactor: Phase 4b P2 追蹤集合清理
- refactor: lift blockers to lib + PRIORITIES NamedTuple + reuse render_ready_check
- refactor: Phase 4b P0 caller Literal 一致性 + degraded snapshot DRY
- refactor: whitelist rules driven by list iteration (eliminate _rule_b_wrapper)
- refactor: 扁平化 annotate_event 移除 overwrote_different 旗標
- refactor: 收斂 dispatch_stats path helper 為 _resolve_path
- refactor: Phase 4 三視角共識重構 dispatch_stats.py
- refactor: __all__ 收斂私有符號 (C1)
- refactor: metrics log rotate 擴充多份保留 (TD3)
- refactor: phase_label/next_action 抽 view function (L10)
- refactor: DATA_SOURCES table 提煉 5 SAFE_CALL (R1)
- refactor: _run_subprocess helper 統一 subprocess 呼叫 (R3)
- refactor: _read_json_dict helper 統一 JSON 讀取 (R4)
- refactor: caller 欄位 Literal 型別 (TD6)
- refactor: 移除防禦性 list/dict copy 冗餘 (linux L8)
- refactor: Phase 4 immediate (TD1+TD5+L7+L11)
- refactor: target-based agent-dispatch-validation hook (ARCH-015 修正落地)
- refactor: 消除 AUQ 象限標註 DRY 違反（單一來源重構）
- refactor: PC-088 框架重寫 + 方法論升級 Phase 3
- refactor: track_validate 改 import 共用 frontmatter_validator
- refactor: 整併 TERMINAL_STATUSES 為單一來源 (hook+skill 共用)
- refactor: 消除 commands/ 模組 local re-import 反模式
- refactor: 抽取 checkbox 前綴解析為共用模組
- refactor: test_wrap_decision_tripwire_hook DEFAULT_YAML 改結構化 fixture
- refactor: wrap-decision-tripwire 群組 B + CE-3 品質重構
- refactor: wrap-decision-tripwire 群組 A 結構重構
- refactor: Phase 4 — 2 件下游風險項 + 8 件風格精修
- refactor: 完成 — 摩擦力方法論分層拆分
- refactor: task-splitting 核心目標重定位為 SRP 品質（.3）
- refactor: WRAP 重分析後移除 task-splitting 重複三階表格（.3）
- refactor: acceptance-gate-hook God Hook 拆分（）
- refactor: completion-checkpoint 複雜度拆分（157→101 行）
- refactor: 決策樹二元化拆分 — 主檔案精簡為路由索引 + 5 個路由子檔案
- refactor: /009 Hook 輸出機制統一 variant B + 低優先級清理
- refactor: 消除 EXCEPTION 層，path_permission 改為 ALLOWED 優先檢查
- refactor: 路徑權限邏輯提取至 lib/path_permission.py，Hook 從 444 行降至 172 行
- refactor: dart_parser 泛型 regex 改為通用 PascalCase<...> 模式
- refactor: 統一 27 個 Hook stdin JSON 解析到 read_json_from_stdin (IMP-048 根治)
- refactor: 拆分檔案語義化重新命名（用戶反饋）
- refactor: decision-tree DDD domain 拆分為 4 檔案 (.1)
- refactor: 多視角審查修正 — Context Bundle 精簡 + 不一致修復
- refactor: 多視角審查修正 — DRY 精簡 + phase3b-dispatch-guide 更新
- refactor: TDD SKILL 全面重整 + worktree 自動 commit hook
- fix: 新增 git_update_index_chmod 治本 Windows mode loss
- fix: sanity check + BOM strip 防護版號異常跳躍
- fix: restore hook executable bits in sync-pull/push
- fix: acceptance-gate-hook #17 meta-ticket attribution filter
- fix: support top-level YAML lists in hook_utils parser
- fix: scan_hook_errors regex-based log level matching
- fix: align acceptance_checker data source to frontmatter
- fix: calibrate whitelist rule windows (path/negation/meta)
- fix: meta-task whitelist per-match degrade (TD-2 security)
- fix: 限縮 thyme-extension-engineer allowed-tools
- fix: 修正 ANA 落地 Ticket 血緣關係 + 升級規則防護
- fix: ticket resume 兼容 legacy v{id}-handoff.json 命名
- fix: 補 ticket-frontmatter-validator-hook 執行權限
- fix: 修復 acceptance-gate-hook yaml import regression
- fix: 修正 test_project_root_symmetry.py 日文漢字「両」污染
- fix: 新增 pytest-mock 依賴修復 26 個 fixture setup 失敗
- fix: 刪除測試中的 emoji 而非還原（規則 3 絕對禁 emoji）
- fix: 移除 execute_claim local re-import 恢復測試 mock 攔截
- fix: version_shift 直接讀檔避開 load_ticket project_root 隱式依賴
- fix: 新增 PC-078 + 還原 誤 release（PC-076 交叉引用）
- fix: 修正 AUQ charset guard Hook 繁簡共用字「出」false positive + PC-074
- fix: 解除 dispatch-validation-hook .claude/+docs/ 雙向阻塞
- fix: 清理 .claude/ 框架文件中的簡體字和禁用詞（48 處 / 33 檔案）
- fix: PostToolUse(Agent) 背景派發時機套用 模板至剩餘 3 Hook
- fix: active-dispatch-tracker-hook 時機與訊息三態修正
- fix: main-thread 白名單加入 .claude/output-styles/
- fix: thyme-documentation-integrator 補 permissionMode: acceptEdits
- fix: 修復 ticket migrate parent_id typo 與 cross_references 誤跳過
- fix: thyme permissionMode 改為 bypassPermissions
- fix: thyme-python-developer 加入 permissionMode: acceptEdits
- fix: GREEN — 跨版本 blockedBy 支援
- fix: 修復 agent-ticket-validation-hook JSON 輸出格式（IMP-055）
- fix: 修正 PostToolUse:Agent hook JSON 輸出格式（IMP-055 再發）
- fix: 修復 handoff-auto-resume-stop-hook 路徑查找支援三層階層結構
- fix: 修復 3 個文件的 UTF-8 截斷亂碼（auto-compaction 邊界問題）
- fix: 修復 children/spawned checker YAML list 型別處理（）
- fix: 修復雙 JSON stdout 問題 — bash-edit-guard + pre-test（）
- fix: 8 個 Pre/PostToolUse Hook stdout JSON 合規修復（IMP-055）
- fix: Ticket 遷移至階層結構 + 防止跨專案版本目錄污染
- fix: 4 個 PostToolUse:Bash Hook 新增 subagent 跳過（ WRAP 結論）
- fix: 修正 3 個 PostToolUse Hook stdout 輸出為 JSON 格式（）
- fix: Hook 權限修正 + completeness-check 權限自動防護 + dataclass 欄位順序 bug 修復
- fix: WRAP 修正 — 選擇性回退 + exit code 規範統一
- fix: Hook exit code 統一為 0 — 避免 CLI 顯示 hook error
- fix: project-init gitignore 檢查新增 .claude/dispatch-active 規則
- fix: 補強 — 代理人完成時自動報告剩餘活躍派發數量
- fix: 確保 Hook stdout 一定有 JSON 輸出（防止空輸出觸發 hook error）
- fix: 修復 Hook exit code 問題 — 異常時改為 exit 0 + JSON additionalContext
- fix: 改善代理人完成後的分支偵測和 PM 提示流程
- fix: registry 範圍釐清 + dispatch 觸發優先級整合
- fix: 決策路由完整性 + 術語一致性 + 命名更新
- fix: .3 流程圖拆分明確性/類型判斷 + 閘門職責純化
- fix: .1 路徑表新增 thyme-extension-engineer + 查詢規則分工修正
- fix: snapshot 統計修正 closed Ticket 從分母排除並獨立顯示
- fix: PC-046 ticket CLI 改為全域直接呼叫，移除多餘 cd+uv run
- fix: PC-045 追加修正 — PM 背景派發後立刻切換，禁止空等（pm-role ）
- fix: PC-045 PM 禁止寫產品程式碼 + 代理人失敗 SOP（pm-role ）
- fix: 修復 PM 派發流程引導缺失（PC-040 防護）
- fix: 修復 test_track_query 10 個測試 mock 路徑和方式錯誤
- fix: /004 Hook 寫入保護 + 廢棄常數清理 + where 三元式重構
- fix: /002 track_query 跨版本標題修正 + flag fallback 死碼清理
- fix: ~007 W9 審查發現批次修復
- fix: parallel-evaluation 強制延後項目必須建 Ticket — SKILL + 方法論同步更新
- fix: W10 修復 check_changelog_update tool_result 欄位名錯誤 + 補建 4 個審查追蹤 Ticket
- fix: W9 審查清理 — 刪除原始 hooks + 修復 6 項發現 + 建立 4 個追蹤 Ticket
- fix: ANA Ticket 驗收流程新增衍生 Ticket 強制檢查
- fix: dispatch_tracker 並行寫入加入 fcntl.flock 檔案鎖防護
- fix: dispatch_tracker 3 個 except 區塊補充 stderr 可觀測性日誌
- fix: detect_orphan_branches 改為精確 branch name 比對
- fix: 註冊 3 個未登記 Hook + 排除 2 個非 Hook 腳本
- fix: 補齊其餘 12 個 Hook 的 read_json_from_stdin None guard
- fix: 修復 4 個 Hook read_json_from_stdin None guard
- fix: 註冊 active-dispatch-tracker-hook 到 settings.json
- fix: 整合 dispatch 警告到 edit restriction + worktree SOP 更新
- fix: 建立 active dispatch tracker 共用模組和 Hook
- fix: 修復 test_manual_verification 測試 pyproject.toml 缺少 scripts 段落
- fix: 修復 javascript_parser TS arrow function 型別註解匹配
- fix: 修復 dart_parser 巢狀泛型匹配支援多行函式簽名
- fix: 修復散布的 38 個 FAILED 測試（35 修復 + 3 待追蹤）
- fix: 修復 5w1h-compliance-check-hook 26 個 FAILED 測試
- fix: 修復 test_agent_dispatch_check 56 個 FAILED 測試
- fix: 修復 4 個 Hook 測試 collection errors
- fix: Hook stdin JSON 解析統一防護分析 + P0 修復
- fix: StreamHandler level WARNING→CRITICAL 防止 hook error 顯示
- fix: 5 個 Hook json.load(sys.stdin) 加 JSONDecodeError 保護
- fix: PM 角色規則 v2.0 — 前台分析+背景實作分工
- fix: phase3b-dispatch-guide L27 明確指向 Ticket Context Bundle (PC-040)
- fix: 移除「嵌入 prompt」後門，強制 context 存 Ticket
- fix: Context Bundle CLI section 修正 + 品質基線新增文件即知識原則
- fix: 修復方向修正 — ticket create 強制 why 必填（非 resume 檢查）
- fix: handoff stop hook reason 從複述改為引導檢查
- fix: 修正 todolist.yaml 活躍版本 — 補上 ，對齊 CLAUDE.md 里程碑
- fix: /006 完成 — worktree 污染緩解 + 過時分支根因分析
- fix: 規格文件引用穩定性 — 移除 ticket 引用，建立規則 7
- fix: Hook 允許清單加入 CHANGELOG.md（主線程編輯 + 保護分支豁免）
- fix: resume.py INVALID_OPERATION 語義修正 + _execute_resume routing 抽離（, ）
- fix: 多視角審查修復 — resume 審計記錄、direction 分支、DRY 違規（）
- fix: ticket resume 已完成 Ticket 時自動導向 handoff 目標（）
- fix: preflight Phase emoji 檢查改為 Ticket 完成率驗證（）
- fix: 修復 ticket list --wave 跨版本搜尋失敗（）
- fix: 修正 version-release Skill 路徑/專案類型/CLI 不一致（）
- fix: 修正 ticket CLI 版本解析優先從 ID 提取（）+ 建立
- fix: 修正 index.lock 殘留 + hook 權限問題（, ）
- docs: IMP-067 + IMP-068 雙通道記錄
- docs: Windows 使用者 sync-push 注意事項文件
- docs: basil completion docs + PC-099 + main log
- docs: add PC-099 meta-ticket self-reference hook false positive
- docs: rewrite PC-066 with three-explicit principle (Why/Consequence/Action)
- docs: expand comment writing principles (business context + abstraction layer)
- docs: 新增 PC-098 PM 寫規則本能引用 ticket ID
- docs: Phase 4 follow-up tickets + error-patterns
- docs: Phase 3a 4 視角審查修正（priority table + except whitelist + Optional）
- docs: 補 6 agent description 三區塊（batch 5）
- docs: parallel-dispatch.md 新增「並行場景路徑區分（.claude/ vs src/）」
- docs: parallel-dispatch.md 加入 PC-092 精準 staging 規則
- docs: 新增 IMP-066 記錄 subagent-worktree ticket 不可見模式
- docs: ARCH-015 重驗完成，修正為「target 是否在主 repo 樹內」為分界線
- docs: 記錄並行代理人 git index 競爭錯誤模式
- docs: 補 7 agent description 三區塊內容（batch 2 實體變更）
- docs: 補 6 agent description 三區塊（batch 4）
- docs: 新增 TDD Phase 代理人職責清單表格
- docs: 新增 AUQ 選項前提檢查規則，封閉假選項漏洞
- docs: 移除 SKILL.md Version 歷史殘留 標註
- docs: 補齊 dry-run-guide.md 於 SKILL.md 路由
- docs: 聚合 designing-fields.md §6 十二欄位結構
- docs: 重構 writing-logs.md 章節聚合 + 自包含修復
- docs: 拆分 writing-prompts.md 雙職責
- docs: 新增 Phase 2 dry-run 流程文件（可攜性語意層驗收）
- docs: 遷移框架引用從既有方法論指向新 Skill
- docs: 新增 PC-089 hook 豁免路徑與 ticket 範圍不一致
- docs: IMP-065 CLI 單檔查詢檔名約定 vs 批量欄位比對不一致
- docs: 新增 PC-088 LLM 預設 tool selection 架構層偏誤
- docs: 新增 PC-087 PM 寫 /tmp 中介檔繞路
- docs: 新增 PC-086 subagent 建 Hook 缺 exec bit
- docs: 新增題型判別輔助與 PC-064 適用邊界章節（019.4 Phase A）
- docs: 規則 6 新增 Recommended 標籤分級（Phase A / 019.3 方案 G）
- docs: 擴充 wrap-decision skill 以四輪查詢方法論
- docs: 新建 PC-085 記錄 CJK codepoint 相鄰肉眼混淆錯誤模式
- docs: 追加 session 案例實證
- docs: 新建 PC-084 繁日共用字誤判 error-pattern
- docs: PC-083 framework footer Wave ID 污染 + 完成
- docs: 決策樹新增「並行 Session/Terminal 判斷層」(PC-078)
- docs: TEST-006 pytest plugin fixture 依賴未宣告導致全類 setup error
- docs: 新增 PC-082 regression 修復方向偏見（還原 vs 移除）
- docs: 新增 PC-081 PM 保守偏見（自我檢查比用戶規則更嚴格）
- docs: IMP-064 函式體 local re-import 遮蔽 unittest.mock.patch
- docs: language-constraints emoji 範例改寫 + complete
- docs: 新增 PC-080 WRAP A 階段框架檢查未做
- docs: 新增 PC-079 Bash CLI 參數 backtick substitution
- docs: 新增 PC-076/077 + 小幅清理
- docs: PC-075 spawned-children 狀態檢查語義不對稱
- docs: 建立污染再現追查 ANA + PC-072 再現紀錄
- docs: wrap-decision 通用 4 檔版本尾註轉換歷史清理
- docs: 新增品質基線規則 6 失敗案例學習原則
- docs: PC-072 AUQ payload 字元集污染 + ANA Ticket 調查系統性污染源
- docs: wrap-decision 多視角審查報告 + W12 修復 Ticket 結構建立
- docs: 合併 W5 同根 Hook 任務為子任務 — 4 個 ticket 遷入 (.8~.11)
- docs: 代理人 model 重新評估 — 26 個代理人按 4 維度分類
- docs: mark complete + 同步其他 session 變更
- docs: mark complete + worklog 更新
- docs: 文件化 AC 漂移偵測機制（PC-055 / PROP-010 防護）
- docs: 父 Ticket 完成 + 同步其他 session 變更
- docs: mark .1.3 complete + 同步其他 session 變更
- docs: 新增 Hook 路徑分類混淆 context vs target 錯誤模式
- docs: 撰寫 personalized-consultation-methodology
- docs: WRAP skill 新增 Step 0 資料充足度檢查章節
- docs: 建立 personalized-advice-rules PM rule
- docs: 建立 PC-071 advice-without-personal-context error-pattern
- docs: Hook event 選擇指引三檔交叉引用網
- docs: wrap-decision R 階段新增「來源核對」章節防 LLM 清單幻覺
- docs: 建立 ARCH-019 Hook event 時機錯位錯誤模式
- docs: 完成 CC runtime Hook events 調研並 spawn /067
- docs: 收編 PC-070 為模式 E，建立代理人狀態誤判家族全景
- docs: PC-069 Subagent 被擋時多檔機械性修改的批次腳本策略
- docs: 新增 PC-068 Phase 3a 規劃新建既有 utility 而未先掃描重用
- docs: 修正 subagent .claude/ Edit 限制範圍 — 主 repo 也被擋
- docs: 新增 PC-067 執行 ANA 規劃時未質疑規劃本身設計品質
- docs: 擴充 friction-management-methodology v3.0 新增流程階段摩擦力曲線
- docs: 完成實作並新建 ARCH-018 + 系統性審查
- docs: 引入串行兄弟合法模式，解決 ARCH-017 自身矛盾
- docs: 標註 Hook 形式驗證 vs acceptance-auditor 實質驗收邊界
- docs: 修復 atomic-ticket-methodology.md 規則 8 違反
- docs: 修復 ticket-lifecycle-details.md 規則 8 違反
- docs: 補強 Ticket 任務設計、拆分、銜接實務指南
- docs: 更新 skills/ticket references 呼應任務鏈哲學與父子規則
- docs: 擴展 ticket-lifecycle 規則強制父 complete 需子全部 completed
- docs: 新增 IMP-061 migrate bug + ARCH-017 兄弟無依賴原則
- docs: 新增 atomic-ticket 任務鏈核心哲學章節
- docs: 新增 PC-065 並行派發 prompt 缺 Ticket ID 格式錯誤模式
- docs: Phase 2 測試設計完成（16 個 RED 測試案例）
- docs: Phase 1 功能規格完成 + PM 誤判澄清
- docs: 增補 pm-role.md 列選項時必用 AskUserQuestion 強制條款
- docs: 升級 PM 列選項必用 AUQ 教訓為 PC-064 error-pattern
- docs: 建立 IMP-060 error-pattern + / Ticket
- docs: WRAP SKILL Widen 章節新增「偽 vs 真 Widen」對照與質疑假設步驟引導（PC-063 防護 3）
- docs: 新增 incident-response Reality Test 閘門章節（PC-063 防護 2）
- docs: 建立 PC-063 ANA 階段過早收斂於假設方案錯誤模式
- docs: 建立 ARCH-016 Hook 允許清單過度限制錯誤模式
- docs: ticket-lifecycle 認領階段新增強制簡化 WRAP 規則
- docs: 建立 PC-062 派發後焦慮性檢查錯誤模式
- docs: async-mindset 新增「派發後注意力出口」章節
- docs: Memory 升級鏈歷史債務清理（5 個 memory 升級至框架）
- docs: Memory 升級鏈 skill 與 hook 落地
- docs: 新增 quality-baseline 規則 7 + PC-061 memory 升級盲點
- docs: 清理 references + methodologies 專案 ticket ID 引用
- docs: 勾選 acceptance + 補 references 遺漏檔案
- docs: 清理 skills/ 與 best-practices/ 專案 ticket ID 引用
- docs: 清理 hooks/ Python docstring/註解 ticket ID 引用
- docs: 清理 error-patterns/ 專案 ticket ID 引用
- docs: 清理 references/ 與 methodologies/ 專案 ticket ID 引用
- docs: 清理 pm-rules 8 檔案專案 ticket ID 引用（Group C+D+B 補漏）
- docs: 清理 pm-rules 8 檔案專案 ticket ID 引用
- docs: 部分清理 rules/core/ 和 pm-rules/ 專案 ticket ID 引用
- docs: 落地 Option E 框架規則 .claude/ 變更不在 worktree 進行
- docs: ARCH-015 subagent .claude/ 寫入保護 + 整併後續 ticket
- docs: 釐清 subagent .claude/ 寫入限制 + 框架規則 ticket
- docs: 新增 PC-060 meta-tool-discovery-blindness error pattern
- docs: 抽象 ToolSearch 為通用 tool-discovery 規則
- docs: search-tools-guide 新增 CC Meta-Tools 章節
- docs: 新增規則 8 + DOC-010 — 框架文件禁引用專案識別符
- docs: 新增代理人派發決策表（解決 worktree 隔離阻塞）
- docs: 移除今日 3 commit 新增的專案 ticket ID 引用
- docs: 新增 pm-agent-observability.md 整合四工具分工
- docs: pm-role.md 加入 TaskOutput Step 0.5 + PC-050 修訂
- docs: retry5 — permissionMode 受 subagent cwd 限制教訓
- docs: retry4 修訂 — acceptEdits 範圍限制 + bypassPermissions 為 worktree 場景標準值
- docs: PC-059 根因修訂 + 批次修復 Ticket
- docs: 建立 /010 與 PC-057，擴充 PC-050 模式 D
- docs: 完成 — 象限分類整合到 AskUserQuestion 場景
- docs: PC-056 parallel-evaluation 強勢視角結論需 WRAP 驗證
- docs: 結案 — 建立摩擦力管理方法論
- docs: 新增驗證類任務自動派發規則（）
- docs: 新增 Hook 開發 JSON schema 檢查清單（IMP-055 防護）
- docs: IMP-055 新增半結構化 JSON 失敗變體（bac38ac4 再發）
- docs: 記錄 PC-055 Ticket AC 與實況漂移未被系統偵測
- docs: IMP-059 auto-compaction UTF-8 截斷導致文件亂碼
- docs: PC-054 分析視角錨定防禦性而非品質目標
- docs: tool call 預算閾值校準：15 次為安全預算非硬斷（.3）
- docs: 補充子任務 vs 獨立 Ticket 決策流程圖和案例（.2）
- docs: 新增 task-splitting 策略 8 — 按依賴鏈序列拆分（.1）
- docs: IMP-058 YAML 欄位型別假設錯誤（）
- docs: 新增規則 6 — 框架修改優先於專案進度（）
- docs: IMP-057 grep 多行 print 語句誤報模式
- docs: 完成 + IMP-056 chpwd shell hook 錯誤模式
- docs: PC-053 錯誤模式 + 補建 Ticket + 品質清單新增 Ticket 追蹤檢查
- docs: 新增影響範圍驗證機制 — 防止修改不完整/判斷不全面
- docs: 決策樹系統整合 WRAP 強制觸發路由（ANA/Debug/提案/事件回應）
- docs: WRAP 觸發條件擴大 — ANA/Debug/提案類 Ticket 強制使用 WRAP 分析
- docs: pm-role.md 失敗判斷前置步驟新增 Step -1 hook-logs 檢查（）
- docs: 新增 IMP-055 錯誤模式 + / Ticket 完成記錄
- docs: WRAP 決策落地 — AC 凍結機制 + complete 前 error-pattern 檢查
- docs: 新增「完成後發現」決策路由（3.5-B 層）— WRAP 教訓
- docs: 新增 IMP-053 + PC-052 錯誤模式 — WRAP 修正教訓
- docs: 認領時 Context 驗證檢查清單 — 新增 3 項前提驗證機制
- docs: 方案 D 收尾 — 遷移 到 -（測試重寫版本）
- docs: WRAP Skill 三項改善 — 快速模式重設計/雙錨點/Hook 設計（~007）
- docs: 建立 WRAP 決策框架 Skill — 認知偏誤防護和選項擴增工具（）
- docs: PC-051 過早宣稱做不到 + 完成記錄
- docs: 代理人狀態追蹤 SOP 整合到決策樹系統
- docs: PC-050 PM 代理人完成誤判錯誤模式 + Ticket + W11 完成狀態
- docs: IMP-049 記錄 hook error 是 Claude Code CLI 已知 bug（非 Hook 問題）
- docs: 新增 ARCH-013/014 錯誤模式 + parallel-evaluation 流程加入錯誤模式記錄步驟
- docs: 補充規則 + 版本日期 + 引用驗證通過
- docs: .4 文件微調 — 空章節移除、跨專案引用清理、優先級表分離
- docs: ~006 批量完成（已在 修復）+ 遷移至
- docs: AGENT_PRELOAD 新增 Ticket 進度更新規範
- docs: pm-role 新增工作階段切換 SOP
- docs: Controller 拆分從 遷移至
- docs: IMP-051/052 錯誤模式 — Hook 未註冊 + 批量遷移 None guard 遺漏
- docs: IMP-050 錯誤模式 — hook_utils 是 Package 路徑資訊不準確
- docs: IMP-049 錯誤模式 — Hook 常數未定義靜默失敗
- docs: DOC-009 錯誤模式 — 「靜默處理」用語誤用
- docs: 修正「靜默退出」用語為「正常退出（已記錄到日誌）」
- docs: 修正 Hook 錯誤處理決策樹用語 — 消除「靜默處理」誤導
- docs: Hook 開發規範更新 — 禁止直接 json.load(sys.stdin)
- docs: IMP-048 Hook stderr 觸發 hook error 顯示錯誤模式
- docs: Agent 失敗標準除錯 SOP
- docs: PC-043 PM 跳過階段轉換 + PC-044 拆分命名結構化
- docs: 認領階段 5W1H 補全 + 執行階段即時日誌要求 (.1)
- docs: 認知負擔評估框架重構 — DDD domain 邊界 + 檔案體量維度 (, PC-042)
- docs: ANA 結論轉化從存在性升級為完整性檢查 (, PC-041)
- docs: PC-042 規則文件過長 + 分析 Ticket
- docs: PC-041 錯誤模式 + 改善 Ticket
- docs: PC-040 錯誤模式 + 流程改善 Ticket
- docs: 文件即知識原則用 OCP 重新定義
- docs: PROC-001 — 擴展為「所有角色依照文件做事」通用原則
- docs: PROC-001 錯誤模式 — 錯誤假設 PM 具備人類學習能力
- docs: 建立 Context Bundle Phase Guide — 各 Phase 特定欄位指引
- docs: Context Bundle 產出契約定義
- docs: 派發指南統一指向 Context Bundle
- docs: tdd-flow + decision-tree 整合 Context Bundle
- docs: 建立 Context Bundle 規範
- docs: 建立 Claude Code 平台限制參考文件
- docs: PC-039 錯誤模式 — Worktree 未合併導致代理人產出不可見
- docs: PC-020 錯誤模式 — 修復方向應在生產端而非消費端
- docs: ~010 流程修復完成 — Worktree SOP + Resume 5W1H + Phase 3b 派發指南
- docs: 記錄 3 個錯誤模式 + 建立 3 個修復/分析 Ticket
- docs: W1 — 4 Ticket 完成（26 failed → 2 failed）
- docs: handoff — 發布完成，規劃下一版本
- docs: TDD 案例「來源」改為「背景」故事格式，自包含來龍去脈
- docs: 案例「發現位置」改為自包含描述，移除 Ticket 引用依賴
- docs: TDD 粒度規則 P2 修復 — SOLID/行為單元關係、案例格式、Phase 4 粒度提醒
- docs: TDD 任務粒度規則 — Use Case 驅動拆分 + 多視角審查修復
- docs: 新增 PC-037 error pattern — 背景代理人完成前過早驗證產出物
- docs: /003/004 完成 — 4 個 DQ 案例新增 + 流程追蹤修正 + 測試驗證
- docs: 完成 — 三視角遺漏掃描，建立 4 個 W5 修復 Ticket
- docs: TDD SKILL 案例體系完善 — 新增 6 個案例覆蓋 DQ 缺口
- docs: W4 收尾 — TDD SKILL 案例索引補充 + worktree 調查結論
- docs: worktree 調查 + TDD 結構清理完成
- docs: .2 完成 — Phase 2 rules.md 新增案例索引 + Ticket 狀態更新
- docs: TDD Phase 1/2 references 目錄重構（.1 + .2）
- docs: TDD Phase 3/4 references 目錄重構（.3）
- docs: 新增 TDD Phase 1.5 規格多視角審查 + 3 個修正 Ticket
- docs: roadmap 重整 — PROP-007 tag-based model 提前至 v0.17，建立水平式 TDD Ticket 結構
- docs: 整合 Chrome Extension 實戰知識庫到 thyme-extension-engineer（）
- docs: 修正 thyme-extension-engineer 描述移除錯誤的 Flutter 限制說明（）
- docs: 合併 project-init 和 ticket SKILL.md 重複的執行方式章節（）
- docs: 統一所有 Skill SKILL.md 加入 Version + Last Updated 尾部標記（）
- docs: legacy-code-workflow 步驟 3/6 加入明確的 /ticket create 和 /doc-flow 引用（）
- docs: project-init 加入後續流程銜接說明（）
- docs: ticket complete 流程加入 proposals-tracking.yaml 同步提示（）
- docs: 重構 version-release SKILL.md 偽程式碼移至 references/（）
- docs: 建立跨 Skill 引用格式規範（）
- docs: 統一主工作日誌命名為 v{VERSION}-main.md（）
- docs: 修正 legacy-code-workflow 步驟數描述矛盾（）
- docs: 提取三系統同步原則為共用 reference（）
- docs: 新增 doc-flow 三方分工速查表（）
- docs: 記錄 PC-035 版本 status 與 ticket 狀態不一致錯誤模式
- docs: 消除 legacy-code-workflow worklog 初始化重複描述（）
- docs: 完成 W3 流程更新 — worklog 前置步驟 + Roadmap 步驟 6 + 變更流程
- docs: 補建 ~ 主工作日誌 + 更新 Hook 路徑
- chore: sync-pull after round-trip verification
- chore: pull .claude framework updates
- chore: add executable bit to acceptance checker hook (auto-fix)
- chore: summarize file-size-guardian SessionStart output
- chore: externalize power asymmetry rules to lazy-load
- chore: complete as obsolete - premise voided by PC-066 multi-perspective review
- chore: 修復 set-* dict 欄位壓扁 bug + regression fixture 8/8
- chore: 補充 ticket-lifecycle 雙向檢查規則 + acceptance-auditor 檢查職責
- chore: 擴充 atomic-ticket-methodology 拆分檔案配對章節
- chore: add exec bit to 3 test files (IMP-054 auto-fix)
- chore: 新建 TD-F Ticket + 附帶他人 hook/.1.3.1 變更 (Session 收尾)
- chore: 附帶他人 dispatch_stats permission + .1.3 hook 自動更新 (PC-019 派發前置)
- chore: Phase 3a 完成 + v2.3 Q5/Q6 + 52 RED 測試 + 附帶他人變更
- chore: 落地 charset-guard-hook 雙通道輸出（方案 C）
- chore: v2.2 Q1-Q4 規格補充 + Phase 3a 派發前置 + 附帶他人 ticket 索引
- chore: Phase 1 v2 設計 + Phase 2 RED 測試（45 cases）
- chore: Phase 1 v1 + 多視角審查衍生 /PC-096/097
- chore: complete DOC - PC-095 WRAP-W 選項池結構性偏見 error-pattern
- chore: ticket completion metadata + session 權限累積
- chore: 清理 meta-metrics 殘留 + 擴充 portability-check 覆蓋
- chore: 多視角評估後快修 + 追蹤 3 ticket
- chore: 固化 ticket frontmatter YAML 格式規則到集中參考文件 + 代理人引用
- chore: test_ana_spawned_checker.py 權限 0644→0755
- chore: pre-dispatch commit — 同步其他 session 的框架與 ticket 變更
- chore: pre-dispatch commit — 同步其他 session 框架改善變更
- chore: test_wrap_decision_tripwire_hook.py 加執行權限
- chore: 前 session housekeeping — chmod 修正 + 補 案例 + ANA 建立
- chore: 強化 加 source-of-truth 約束（Hook 不可硬編碼觸發條件）
- chore: 修正 test_agent_dispatch_validation_hook.py 執行權限
- chore: Hook 檔案補齊執行權限
- chore: 修正 test_gitignore_main_thread_edit.py 檔案執行權限
- chore: memory-upgrade-reminder-hook 加上執行權限
- chore: 加入 context7 MCP 工具至 allow 清單
- chore: 設定 hook_output_validator.py 為可執行
- chore: 註冊 commit-before-dispatch Hook + worklog 更新
- chore: sync .claude 配置更新（ — CHANGELOG/Hook/決策樹/提案流程）
- chore: 遷移審查延後 Ticket 到 （, ）
- chore: 遷移 ticket resume 流程修復從 v0.19 到 （ → ）
- chore: sync-pull .claude 配置更新（58 檔案，+1293/-419）
- test: RED tests for whitelist filter rules A-D
- test: align TestDetectKeywordConflicts with Dict contract
- test: AC 漂移回歸測試（PROP-010 / PC-055 防護驗證）
- test: 擴充 acceptance_gate_hook 測試覆蓋至 15 項
- test: RED — 跨版本 blockedBy 依賴檢查
- perf: dispatch_tracker _read_state 加入 mtime 驅動記憶體快取

---

## [1.17.0] - 2026-04-01

### Summary
feat: ticket complete 自動追加 worklog 進度行（）; feat: 整合 Legacy Code 評估到 TDD 流程和決策樹（）; feat: 修復 UC-01 整合測試 Mock 配置，確認核心功能正常 (+23 more)

Changes: 3 feat, 3 refactor, 6 fix, 14 docs

- feat: ticket complete 自動追加 worklog 進度行（）
- feat: 整合 Legacy Code 評估到 TDD 流程和決策樹（）
- feat: 修復 UC-01 整合測試 Mock 配置，確認核心功能正常
- refactor: 更新 ticket 系統和文件支援階層式 work-logs 結構
- refactor: 移除 project-init FLUTTER.md 引用改用 CLAUDE.md 技術選型
- refactor: 消除 FLUTTER.md，統一專案設定與代理人知識分離
- fix: 移除 sage-test-architect 中 parsley 硬編碼引用（/ARCH-012）
- fix: 撤回 sage 硬編碼 parsley 引用，改為通用 CLAUDE.md 引導
- fix: 修復 ticket-id-validator 版本誤報 + parallel-eval 加入語言代理人（, , ）
- fix: 修復 hook_ticket.py 不支援三層 work-logs 目錄結構
- fix: 遷移 22 個 Hook + 2 個 Skill + 3 個同步腳本的 Python shebang 至 uv script 模式
- fix: 修復 UC-04 Widget 層前 3 個測試檔案 (data_diff_preview, search_candidate_list, search_dialog)
- docs: 擴充 legacy-code-workflow 步驟 5 可觀測性設計指引（）
- docs: 新增 rules/core/observability-rules.md 可觀測性通用規則（）
- docs: 新增 Legacy Code 測試重建方法論（）
- docs: 新增 ARCH-012 錯誤模式 - 通用代理人禁止專案特定引用
- docs: sage 代理人新增引用 parsley Widget 測試知識的規則（）
- docs: 更新 CLAUDE.md 和 parsley 知識庫反映四視角審查結論（）
- docs: 從 教訓新增 Widget 測試常見陷阱指引
- docs: 修正 legacy-code-workflow 步驟 4 策略 — UC 整合測試優先於全量測試
- docs: 補強 legacy-code-workflow 流程記錄機制 — 新增回溯盤點和逐 UC 即時記錄要求
- docs: 重寫 worklog 為敘事性事件日誌風格
- docs: 修正 worklog/ticket 追蹤機制缺失
- docs: 更新 rules/README/agent-collaboration 反映專案設定與代理人知識分離
- docs: 建立版本發布前標準化檢討流程
- docs: 實作 Worklog 即時進度同步規範 (.1)

---

## [1.16.0] - 2026-03-31

### Summary
feat: 新增 Legacy Code 評估報告機制 — 解決跨 session 進度遺失問題; docs: 修正評估報告模板和實際報告的審查發現; docs: 記錄 PC-034 錯誤模式 — 流程產出物無持久化導致跨 session 進度遺失 (+3 more)

Changes: 1 feat, 4 docs, 1 chore

- feat: 新增 Legacy Code 評估報告機制 — 解決跨 session 進度遺失問題
- docs: 修正評估報告模板和實際報告的審查發現
- docs: 記錄 PC-034 錯誤模式 — 流程產出物無持久化導致跨 session 進度遺失
- docs: 完成 workflow 平台遷移 — 步驟 0/4/5 改為語言無關
- docs: 重寫 legacy-code-workflow 步驟 2 並完成三視角審查修正
- chore: sync-pull 從 tarrragon/claude.git 拉取最新 .claude 配置

---

## [1.15.0] - 2026-03-30

### Summary
refactor: 精簡 legacy code 接手流程（多視角審查修復 4 項）; docs: 新增 Legacy Code 接手處理標準化七步驟流程（）

Changes: 1 refactor, 1 docs

- refactor: 精簡 legacy code 接手流程（多視角審查修復 4 項）
- docs: 新增 Legacy Code 接手處理標準化七步驟流程（）

---

## [1.14.0] - 2026-03-30

### Summary
feat: doc CLI 新增 create/update 子命令（建立文件+狀態更新+tracking 同步）; fix: 新增 Bash 規則三 — 禁止串接多個 git 寫入操作（index.lock 競爭防護）; docs: 更新 /doc SKILL.md — 觸發詞+CLI 狀態+關係圖+評估路徑

Changes: 1 feat, 1 fix, 1 docs

- feat: doc CLI 新增 create/update 子命令（建立文件+狀態更新+tracking 同步）
- fix: 新增 Bash 規則三 — 禁止串接多個 git 寫入操作（index.lock 競爭防護）
- docs: 更新 /doc SKILL.md — 觸發詞+CLI 狀態+關係圖+評估路徑

---

## [1.13.0] - 2026-03-30

### Summary
feat: worktree create 自動合併 blockedBy 依賴分支; feat: 實作 doc CLI 全部 6 個子命令（query/list/status/nav/domain/test-map）; feat: 建立 doc_system Python 套件骨架（CLI 入口 + frontmatter 解析 + 檔案定位） (+5 more)

Changes: 3 feat, 2 fix, 3 docs

- feat: worktree create 自動合併 blockedBy 依賴分支
- feat: 實作 doc CLI 全部 6 個子命令（query/list/status/nav/domain/test-map）
- feat: 建立 doc_system Python 套件骨架（CLI 入口 + frontmatter 解析 + 檔案定位）
- fix: /doc CLI 10 項品質修復（精確匹配+project_root+模組解耦+BOM+常數）
- fix: Hook 允許 .claude/skills/ 在 feat 分支上編輯（解決代理人 4 次被攔截問題）
- docs: 補充 SKILL.md/references 設計決策理由（防審查重複覆議）
- docs: 修正 PROP-000 frontmatter + tracking.md 欄位名稱 + 引用格式慣例
- docs: 記錄 三視角審查結果 — 4 個簡化建議均被否決（含歷史理由）

---

## [1.12.0] - 2026-03-30

### Summary
feat: 建立 /doc Skill — 需求追蹤文件系統管理; refactor: 模板移至 Skill，docs/ 只放產物; fix: 記錄 PC-010 錯誤模式 + 更新 UC 完整性探問需求 (+7 more)

Changes: 1 feat, 1 refactor, 4 fix, 4 docs

- feat: 建立 /doc Skill — 需求追蹤文件系統管理
- refactor: 模板移至 Skill，docs/ 只放產物
- fix: 記錄 PC-010 錯誤模式 + 更新 UC 完整性探問需求
- fix: 修復全部 7 個延後項目 — 無延後項目殘留
- fix: 第二輪審查修復 — PROP-000 命名、PROP-005 引用鏈、tracking verified_by
- fix: 修復多視角審查發現的 4 個高嚴重程度問題
- docs: 提案評估指南新增資安維度探問（認證/加密/稽核/機密管理）
- docs: 建立提案評估指南 — 三關式審查架構（必要性/完整性/流程）
- docs: 補充審查延後項目到文件，避免交接資訊遺失
- docs: 記錄 ARCH-011 框架資產與專案產物混放錯誤模式

---

## [1.11.0] - 2026-03-30

### Summary
feat: 新增 git index.lock 自動清理 PreToolUse hook（）; feat: 啟用跨設備同步 45/45 + 效能基準 9/9 測試通過（.7, .8）; fix: Hook git 呼叫加上 --no-optional-locks 消除 index.lock 競爭根因（） (+1 more)

Changes: 2 feat, 1 fix, 1 chore

- feat: 新增 git index.lock 自動清理 PreToolUse hook（）
- feat: 啟用跨設備同步 45/45 + 效能基準 9/9 測試通過（.7, .8）
- fix: Hook git 呼叫加上 --no-optional-locks 消除 index.lock 競爭根因（）
- chore: 同步 .claude 配置變更

---

## [1.10.0] - 2026-03-29

### Summary
feat: SessionStart Hook 自動檢查 Skill description 長度（）; feat: PreToolUse Hook 強制實作代理人使用 worktree 隔離（）; refactor: parallel-dispatch 精簡至核心決策 （） (+11 more)

Changes: 2 feat, 2 refactor, 7 fix, 2 docs, 1 chore

- feat: SessionStart Hook 自動檢查 Skill description 長度（）
- feat: PreToolUse Hook 強制實作代理人使用 worktree 隔離（）
- refactor: parallel-dispatch 精簡至核心決策 （）
- refactor: ticket_builder 提取 _normalize_children 消除 DRY 違反（）
- fix: 框架清理 /015/016
- fix: worktree 表格同步 Hook 清單 + git commit 規則語義修正（/005）
- fix: parallel-evaluation description 縮短至 70 字 + /018 完成（/018）
- fix: ticket CLI update_parent_children 根因修復（）
- fix: 代理人 worktree 隔離規則（）
- fix: parallel-evaluation 觸發詞新增多視角審核/code review（）
- fix: ticket CLI --parent 子 Ticket 序號不遞增（）
- docs: decision-tree worktree 提醒 + Skill 創建流程文件（/020/021）
- docs: skill-design-guide 加入 description 長度限制為最重要規則（）
- chore: sync-pull .claude 框架 → 1.9.2

---

## [1.9.2] - 2026-03-29

### Summary
sync .claude configuration

---

## [1.9.1] - 2026-03-29

### Summary
fix: W4 審查修復 — symlink 防護 + clean 排除補充 + 空目錄清理

Changes: 1 fix

- fix: W4 審查修復 — symlink 防護 + clean 排除補充 + 空目錄清理

---

## [1.9.0] - 2026-03-29

### Summary
feat: sync W4 完整改善 — 6 個審查技術債全部清零

Changes: 1 feat

- feat: sync W4 完整改善 — 6 個審查技術債全部清零

---

## [1.8.1] - 2026-03-29

### Summary
fix: sync 審查最終修復 — 路徑格式/大小寫/hash 長度/.gitignore; chore: 完成 + sync-state hash 基線建立

Changes: 1 fix, 1 chore

- fix: sync 審查最終修復 — 路徑格式/大小寫/hash 長度/.gitignore
- chore: 完成 + sync-state hash 基線建立

---

## [1.8.0] - 2026-03-29

### Summary
feat: 新增 sync-claude-status 版本+內容 hash 快速比對工具

Changes: 1 feat

- feat: 新增 sync-claude-status 版本+內容 hash 快速比對工具

---

## [1.7.1] - 2026-03-29

### Summary
sync .claude configuration

---

## [1.7.0] - 2026-03-29

### Summary
refactor: sync-push VERSION 魯棒性 + 模式匹配改善

Changes: 1 refactor

- refactor: sync-push VERSION 魯棒性 + 模式匹配改善

---

## [1.6.1] - 2026-03-29

### Summary
fix: W3 審查修復 — filecmp 例外保護 + .env.* 通配符 + 密鑰格式補充

Changes: 1 fix

- fix: W3 審查修復 — filecmp 例外保護 + .env.* 通配符 + 密鑰格式補充

---

## [1.6.0] - 2026-03-29

### Summary
feat: sync 腳本 W3 改善 — 版本衝突檢測 + preserve 更新提示 + 敏感檔案保護

Changes: 1 feat

- feat: sync 腳本 W3 改善 — 版本衝突檢測 + preserve 更新提示 + 敏感檔案保護

---

## [1.5.1] - 2026-03-29

### Summary
sync .claude configuration

---

## [1.5.0] - 2026-03-29

### Summary
feat: sync 腳本改為 merge 機制，新增 sync-preserve.yaml; fix: sync-pull 審查修復 — P0 preserve 保護 + P1 解析/路徑修正

Changes: 1 feat, 1 fix

- feat: sync 腳本改為 merge 機制，新增 sync-preserve.yaml
- fix: sync-pull 審查修復 — P0 preserve 保護 + P1 解析/路徑修正

---

## [1.4.11] - 2026-03-29

### Summary
chore: sync-pull + 還原本地特化

Changes: 1 chore

- chore: sync-pull + 還原本地特化

---

## [1.4.10] - 2026-03-29

### Summary
docs: 決策樹新增效能問題發現後代理人更新規則; docs: 代理人新增效能與資源管理章節 (parsley + fennel); docs: parsley agent 新增 Widget 重建效能意識章節 (+2 more)

Changes: 4 docs, 1 chore

- docs: 決策樹新增效能問題發現後代理人更新規則
- docs: 代理人新增效能與資源管理章節 (parsley + fennel)
- docs: parsley agent 新增 Widget 重建效能意識章節
- docs: Phase 1 加入 ARCH-010 框架內建機制驗證步驟
- chore: sync-pull .claude 框架 1.4.0 → 1.4.9 + 還原本地新增檔案

---

## [1.4.9] - 2026-03-29

### Summary
fix: 重新啟用 44 個 skip 測試（191→147）; fix: 重構 parseBookElement 採用容錯策略（必要/可選欄位分離）; fix: 移除 overview-page-controller 雙環境偵測，統一使用 CJS require (+4 more)

Changes: 3 fix, 2 docs, 2 chore

- fix: 重新啟用 44 個 skip 測試（191→147）
- fix: 重構 parseBookElement 採用容錯策略（必要/可選欄位分離）
- fix: 移除 overview-page-controller 雙環境偵測，統一使用 CJS require
- docs: 建立資料流架構與已知陷阱參考文件，擴展 docs/ 白名單
- docs: 記錄 ARCH-010 模組組裝遺漏模式，建立 W4 文件和整合測試 Ticket
- chore: sync-pull + 還原本地特化（hooks 白名單/block 行為、ARCH-010）
- chore: 遷移 skip 測試任務到

---

## [1.4.8] - 2026-03-28

### Summary
docs: 規則系統架構優化 — observability 歸類 + hook-governance 合併

Changes: 1 docs

- docs: 規則系統架構優化 — observability 歸類 + hook-governance 合併

---

## [1.4.7] - 2026-03-28

### Summary
fix: 多視角審查 P1/P2 修復 7 項; docs: 新增可觀測性設計規則和品質基線要求; docs: 補充 PM 規則 7 個決策空白覆蓋方案

Changes: 1 fix, 2 docs

- fix: 多視角審查 P1/P2 修復 7 項
- docs: 新增可觀測性設計規則和品質基線要求
- docs: 補充 PM 規則 7 個決策空白覆蓋方案

---

## [1.4.6] - 2026-03-28

### Summary
docs: 新增 PC-030 錯誤模式 — Phase 4 未使用程式碼需全專案 grep 驗證; chore: 完成 小型技術債批量清理 (/006/007)

Changes: 1 docs, 1 chore

- docs: 新增 PC-030 錯誤模式 — Phase 4 未使用程式碼需全專案 grep 驗證
- chore: 完成 小型技術債批量清理 (/006/007)

---

## [1.4.5] - 2026-03-27

### Summary
docs: 記錄 PC-032 跳過版本發布流程 + PC-033 工作日誌過時阻塞發布

Changes: 1 docs

- docs: 記錄 PC-032 跳過版本發布流程 + PC-033 工作日誌過時阻塞發布

---

## [1.4.4] - 2026-03-27

### Summary
fix: 遷移 Manager Skill 到 rules/core/pm-role.md（自動載入）

Changes: 1 fix

- fix: 遷移 Manager Skill 到 rules/core/pm-role.md（自動載入）

---

## [1.4.3] - 2026-03-27

### Summary
fix: 遷移 CQ-001~006 到 .claude/error-patterns/ 並刪除 docs/error-patterns/ 舊目錄; fix: 代理人定義 slash command 引用改為 Read SKILL.md; fix: Manager Skill 精簡為角色行為準則 + PM 規則路由表 (+3 more)

Changes: 4 fix, 2 docs

- fix: 遷移 CQ-001~006 到 .claude/error-patterns/ 並刪除 docs/error-patterns/ 舊目錄
- fix: 代理人定義 slash command 引用改為 Read SKILL.md
- fix: Manager Skill 精簡為角色行為準則 + PM 規則路由表
- fix: worktree merge 子命令 — behind>0 時阻擋合併並列出 main 新 commit，通過時自動執行 git merge
- docs: 新增 PC-030/PC-031 錯誤模式 + 修正 Ticket
- docs: W7 tickets、IMP-045 錯誤學習、FileWatcher 技術選型、CLAUDE.md 重啟觀測流程

---

## [1.4.2] - 2026-03-27

### Summary
fix: pyproject_scanner 排除無 CLI entrypoint 的套件

Changes: 1 fix

- fix: pyproject_scanner 排除無 CLI entrypoint 的套件

---

## [1.4.1] - 2026-03-27

### Summary
新增 IMP-043/044 錯誤模式和 zellij skill

---

## [1.4.0] - 2026-03-27

### Summary
refactor: 統一 Logger 靜態呼叫第二參數為物件格式; fix: 時間敏感測試、 ESLint toThrow 修復、 版本同步; docs: 新增 PC-029 並行代理人共用檔案衝突

Changes: 1 refactor, 1 fix, 1 docs

- refactor: 統一 Logger 靜態呼叫第二參數為物件格式
- fix: 時間敏感測試、 ESLint toThrow 修復、 版本同步
- docs: 新增 PC-029 並行代理人共用檔案衝突

---

## [1.3.0] - 2026-03-27

### Summary
feat: 新增 __pycache__ 到 .gitignore 必須規則檢查

Changes: 1 feat

- feat: 新增 __pycache__ 到 .gitignore 必須規則檢查

---

## [1.2.2] - 2026-03-27

### Summary
fix: 將 __pycache__ 加入 .gitignore 並從 git 追蹤移除; fix: 移除 FLUTTER.md pathspec 避免非 Flutter 專案執行失敗; chore: 同步遠端更新 — sync-push 增強與版本遞增至 1.2.1 (+1 more)

Changes: 2 fix, 2 chore

- fix: 將 __pycache__ 加入 .gitignore 並從 git 追蹤移除
- fix: 移除 FLUTTER.md pathspec 避免非 Flutter 專案執行失敗
- chore: 同步遠端更新 — sync-push 增強與版本遞增至 1.2.1
- chore: 同步更新 .claude 配置至 並更新專案文件

---

## [1.2.1] - 2026-03-27

### Summary
fix: sync-push commit 訊息改用實際變更描述取代純計數統計

Changes: 1 fix

- fix: sync-push commit 訊息改用實際變更描述取代純計數統計

---

## [1.2.0] - 2026-03-27

### Summary
1 feat [minor bump suggested]

---

## [1.1.53] - 2026-03-27

### Summary
fix: 排除 handoff 暫時性交接資料夾

---

## [1.1.52] - 2026-03-27

### Summary
feat: 某 Wave 重構完成 — Hook 配置更新、Ticket 文件同步

---

## [1.1.51] - 2026-03-26

### Summary
feat: 新增 Agent commit 驗證 Hook + Go build artifact 清理指引

---

## [1.1.50] - 2026-03-25

### Summary
feat: Phase Contract 驗證 + Agent Registry + 檔案所有權 Hook + 82 Ticket 品質改善

---

## [1.1.49] - 2026-03-13

### Summary
release: 同步 某版本 版本發布配置 — 語言感知版本檢查、monorepo 警告降級

---

## [1.1.48] - 2026-03-13

### Summary
docs: 標準化 complete 前主動勾選驗收條件流程

---

## [1.1.47] - 2026-03-12

### Summary
sync: 上游 ticket 完成後同步 .claude 配置

---

## [1.1.46] - 2026-03-11

### Summary
sync: W34-W37 變更同步 — hook 重構、quality-common 分離、test_track_board 測試、error-pattern IMP-030

---

## [1.1.45] - 2026-03-10

### Summary
refactor: W28~W31 Hook DRY 重構 — hook_utils 共用函式、sentinel 統一、error-pattern 偵測修復

---

## [1.1.44] - 2026-03-09

### Summary
流程更新

---

## [1.1.43] - 2026-03-06

### Summary
docs: 新增 IMP-021 手動文字解析結構化格式錯誤模式

---

## [1.1.42] - 2026-03-06

### Summary
fix: 移除 handoff/archive/ 並加入 .gitignore

---

## [1.1.41] - 2026-03-06

### Summary
feat: 新增 CLI 失敗提醒 Hook (PC-005) + IMP-020 Hook 共存觸發碰撞模式

---

## [1.1.40] - 2026-03-06

### Summary
feat: prompt-submit-hook 否定詞過濾完整修復

---


## [1.1.39] - 2026-03-06

### Summary
fix: merge fix/prompt-submit-hook-negation - hook 否定語境誤觸發修正

---


## [1.1.38] - 2026-03-06

### Summary
fix: merge fix/prompt-submit-hook-status-syntax - 修正 hook 中的 --status 語法

---


## [1.1.37] - 2026-03-06

### Summary
fix: merge fix/ticket-list-multi-status - ticket --status 多值篩選

---


## [1.1.36] - 2026-03-06

### Summary
fix: merge fix/ticket-cross-version-warning - 跨版本任務遺漏防護

---


## [1.1.35] - 2026-03-05

### Summary
fix: sync-pull 補齊 symlink 檢查 + git 返回碼驗證

---

## [1.1.34] - 2026-03-05

### Summary
feat: sync-pull 新增遠端已刪除檔案清理機制

---

## [1.1.33] - 2026-03-05

### Summary
fix: escape sequence warning + 移除舊 .sh 腳本

---

## [1.1.32] - 2026-03-05

### Summary
refactor: 移除舊 sync .sh 腳本，統一使用 .py 版本

---

## [1.1.31] - 2026-03-05

### Summary
chore: sync 腳本修正、project-init Python 3.14、IMP-016 error-pattern

---

## [1.1.30] - 2026-03-05

### Summary
docs: 新增 PC-003 錯誤模式 + CLI 失敗調查流程改進（decision-tree, incident-response）

---


## [1.1.29] - 2026-03-05

### Summary
docs: 新增 IMP-015 腳本自我刪除錯誤模式

---


## [1.1.28] - 2026-03-05

### Summary
fix: sync-push 移除 rsync verbose，防止 31KB 輸出溢出

---


## [1.1.27] - 2026-03-05

### Summary
fix: sync-claude-pull.sh 修復自我刪除風險、untracked 誤判、clone timeout + 同步 某版本 更新

---


## [1.1.26] - 2026-03-05

### Summary
feat: 新增 incident-response 修復三階段規則 + 測試金字塔驗證順序 + PC-004 error-pattern

---


## [1.1.25] - 2026-03-05

### Summary
fix: 跨版本任務遺漏防護

---


## [1.1.24] - 2026-03-05

### Summary
fix: 修正 Stop hook reason 欄位被 Claude 解讀為命令導致自動執行 resume (IMP-014)

---


## [1.1.23] - 2026-03-05

### Summary
fix: 修正框架路徑偵測 - get_project_root 支援 Go/混合型專案（CLAUDE.md/go.mod 搜尋），version.py 加入 fallback WARNING log，sync-push 排除 Python 暫存目錄

---


## [1.1.22] - 2026-03-05

### Summary
feat: 新增 Go 代理人 + i18n/常數規範 + 移除 emoji

---


## [1.1.21] - 2026-03-05

### Summary
feat: handoff 驗收前置檢查 + resume --list stale 過濾修復

---


## [1.1.20] - 2026-03-04

### Summary
fix: 修復 handoff GC 誤刪 bug + 新增 IMP-010 錯誤模式

---


## [1.1.19] - 2026-03-04

### Summary
feat: sync-pull 後自動重新安裝全域 CLI 套件

---


## [1.1.18] - 2026-03-04

### Summary
feat: 某版本 onboarding framework - onboard 子指令 + Hook 分類 + settings 模板 + 文件泛化

---


## [1.1.17] - 2026-03-03

### Summary
refactor: 簡化 sync 機制，移除 FLUTTER.md 獨立處理邏輯

---


## [1.1.16] - 2026-03-03

### Summary
fix: agent-ticket-validation-hook stderr 輸出優化 + IMP-006 案例 D

---


## [1.1.15] - 2026-03-03

### Summary
feat: 建立 Bash 工具使用規範和錯誤模式防護（IMP-008/IMP-009）

---


## [1.1.14] - 2026-03-03

### Summary
feat: sync-pull 加入 AskUserQuestion 覆蓋確認保護機制

---


## [1.1.13] - 2026-01-28

### Summary
feat(decision-tree): 某版本 新增規則變更同步檢查機制

---


## [1.1.12] - 2026-01-28

### Summary
feat(decision-tree): 決策樹二元化重構 某版本 + Mermaid 圖表

---


## [1.1.11] - 2026-01-19

### Summary
feat(lib): 新增 Markdown 連結檢查工具並修復 27 個失效連結

---


## [1.1.10] - 2026-01-19

### Summary
feat(hooks): ticket-track complete 自動同步 todolist + wave 欄位改為可選

---


## [1.1.9] - 2026-01-14

### Summary
fix(DOC-003): 移除 CLAUDE.md 中的 Flutter 特定規範

---


## [1.1.8] - 2026-01-14

### Summary
docs(DOC-003): 新增 ViewModel 層硬編碼規範和 i18n 管理方法論

---


## [1.1.7] - 2026-01-14

### Summary
refactor(CLAUDE.md): 精簡重構 1299→388 行（-70%）

---


## [1.1.6] - 2026-01-14

### Summary
docs: 新增 PC-001 未照規格實作錯誤模式 + TM-008 dynamic 繞過

---


## [1.1.5] - 2026-01-13

### Summary
feat: output-style + sync-push 修復

---


## [1.1.4] - 2026-01-13

### Summary
sync: 加強 5W1H 格式要求，移除 TodoWrite Hook 檢查

---

## [1.1.3] - 2025-12-24

### Summary
fix: 版本號改為遠端自動遞增

---

## [1.1.2] - 2025-12-24

### Summary
feat(sync): 改進同步機制 - 保留 commit 歷史

### Added
CHANGED:- .claude/README-subtree-sync.md
---


## [1.1.1] - 2025-10-27

### Summary
fix: 修正 CHANGELOG 產生邏輯與 commit 訊息傳遞

### Added
CHANGED:- .claude/hooks/changelog-update.sh
### Removed
- .claude/work-logs/某版本-pdf-cleanup-task.md
---


## [1.1.0] - 2025-10-27

### Summary
refactor: 改進 Hook 代理人分派機制與 Ticket 方法論設計

### Changed
- `.claude/methodologies/ticket-design-dispatch-methodology.md` - 新增「必要檔案」核心欄位，解決 agent 檔案定位問題
- `.claude/hooks/task-dispatch-readiness-check.py` - 改進代理人分派檢查機制，新增代理人名稱優先判定
- `.claude/hooks/agent_dispatch_analytics.py` - 增強分派檢查的準確性
- `.claude/methodologies/agile-refactor-methodology.md` - 明確 Phase 3a 簡化版格式，避免輸出超限

---


## [1.0.4] - 2025-10-19

### Summary
fix(Hook): 修正 task-dispatch-readiness-check 增加 Phase 明確標記優先判斷

### Added
CHANGED:- .claude/hooks/task-dispatch-readiness-check.py
---


## [1.0.3] - 2025-10-18

### Summary
fix(hooks): 修復 changelog-update.sh 在臨時 repo 中無法檢測變更

### Added
CHANGED:- .claude/hooks/changelog-update.sh
---


## [1.0.2] - 2025-10-18

### Summary
fix(hooks): 修復 Hook 任務分派誤判問題 - v0.12.O

### Changed
- `.claude/hooks/task-dispatch-readiness-check.py`：修復 Phase 2 任務誤判為 Phase 1
 - 新增 EXCLUDE_KEYWORDS 排除負面語境機制
 - 移除提前退出，評估所有任務類型後選最高權重
 - 測試驗證 4/4 通過，向後相容性完整保留

### Added
- `.claude/test-hook-all.py`：完整測試套件（4 個測試案例）
- `.claude/test-hook-tc001.py`：測試案例範例
- `docs/work-logs/v0.12.O-hook-improvement-task-dispatch.md`：Hook 改善設計文件

---

## [1.0.1] - 2025-10-18

### Summary
refactor(.claude): 調整 CHANGELOG 更新時機為 sync-push

### Changed
- `.claude/hooks/changelog-update.sh`：調整 CHANGELOG 更新時機

---

## [1.0.0] - 2025-10-18

### Added
- 建立版本管理系統（VERSION 檔案）
- 建立 CHANGELOG 自動化機制
- 新增 `hooks/changelog-update.sh`：自動更新 CHANGELOG 的 Pre-commit Hook
- 代理人分派檢查 Hook 系統（來自 v0.12.N）
 - `hooks/task-dispatch-readiness-check.py`：任務分派準備度檢查
 - `hooks/agent_dispatch_recovery.py`：錯誤恢復機制
 - `hooks/agent_dispatch_analytics.py`：智慧分析工具
- 完整的測試套件（93 個測試，100% 通過率）
- Hook 模式切換功能（Strict/Warning 雙模式）
- 主線程錯誤恢復使用指南和快速參考

### Changed
- 更新 `hooks/pre-commit-hook.sh`：整合 CHANGELOG 自動更新
- 更新 `scripts/sync-claude-push.sh`：同步推送 VERSION 和 CHANGELOG
- 修正 Python Hook 腳本執行權限

### Documentation
- 新增 `docs/agent-dispatch-auto-retry-guide.md`：完整使用指南
- 新增 `docs/agent-dispatch-analytics-guide.md`：分析工具指南
- 新增快速參考卡片和 CLI 工具文件

---

## 未來規劃

### [2.0.0] - 待定
- CLAUDE.md 重大架構調整（如有需要）

### [1.1.0] - 待定
- 新增更多 Hook 功能
- 新增更多方法論文件

---

**說明**：
- 本 CHANGELOG 從 某版本 開始記錄
- 版本號獨立管理，不與專案版本同步
- 每次 commit .claude 相關變更時自動更新
