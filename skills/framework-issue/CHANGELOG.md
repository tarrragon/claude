# framework-issue 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 2.14.3（2026-12-26）— 本版變更：

- SessionStart 的 sync 排除檢查與 todo 待處理通報，讀取或掃描失敗時改以 stderr 與 additionalContext 說明「這次沒有完成檢查」，不再與「沒有問題」同樣沉默；結束碼維持 0。
- `section_comment.py todo` 新增 `--rebuild-pending`：由擁有 issue 的待辦區段重建本機待處理登記檔，損毀檔保留為 `.corrupt`。
- **framework-issue 拒絕空內容寫入、不再把已註冊旗標當關鍵字**：`update` 的內容檔、`init` 任一區段內容為空或只有空白時以 3 結束，不呼叫 GitHub（`init` 一則都不建立）。`--keywords`／`--dedup-keywords` 後接本 CLI 任一已註冊旗標時不再當成關鍵字搜尋，由 argparse 判定（`dedup` 後接 `todo` 的旗標以 2 結束）。
- 修正：同一 owner 的第二個區段寫入後，第一個區段的待裁列不再從本機登記檔消失；登記檔項目新增 `comment_id`，`schema_version` 不變。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **framework-issue 在 Git Bash 下拒絕被改寫的參數（Windows 未驗證）**：參數以含 `git` 目錄的 Windows 路徑開頭（以 `/` 開頭的文字被 Git Bash 改寫後的形狀）時，CLI 以 1 結束、不呼叫 `gh`。`--content-file`、`--sections-file`、`--todolist`、`--state` 的值不比對；沒有 `MSYSTEM` 的環境不受影響。文字本身就以這類路徑開頭時，在命令前加 `MSYS_NO_PATHCONV=1` 重跑。成因與缺口見 `.claude/scripts/WINDOWS-NOTES.md`（tarrragon/claude#184）。

**Version**: 2.14.2（2026-12-23）— `references/escalation-flow.md`〈角色：主控方與 consumer〉的判定改為 `CLAUDE.md` 第一行的機器標記（常數 `MASTER_ROLE_MARKER`，定義在 `.claude/lib/framework_role.py`），散文宣告不再決定角色。

**Version**: 2.14.1（2026-12-22）— `scripts/owned_issues_registry.py` 與 `scripts/todo_pending_registry.py` 寫入登記檔前，先把檔名與寫入前後雜湊記到 `.claude/logs/state-writes.jsonl`，供合併閘門判定變動來源（tarrragon/claude#54）。登記失敗只寫 stderr，不影響原寫入；命令與輸出不變。需要同版框架 lib（`state_write_ledger`），只同步本 skill 而 lib 較舊時匯入會失敗。

**Version**: 2.14.0（2026-12-04）— `feedback` 界線補上一次回饋檢查的時間：每次成功執行把執行時間寫入狀態檔（預設 `docs/framework-feedback-check.json`，新旗標 `--state` 覆寫、`--no-record` 不寫）；以 tag 決定界線時，上一次檢查的時間若早於該 tag，界線改取上一次檢查的時間，輸出的界線來源標為「上一次回饋檢查（早於…）」。原本上一次檢查之後、上一版發版之前抵達的回報，兩次檢查都不涵蓋。狀態檔讀不到或內容壞掉時警告並退回只看 tag；寫入失敗時警告，不改變本次輸出。consumer 影響：第一次執行後 `docs/` 多一個狀態檔，進版控。測試：`tests/test_feedback.py` 新增時間窗正向對照（同一 fixture 有無狀態檔的對照）、`--no-record` 對照、壞檔與兩次檢查串接。

**Version**: 2.13.1（2026-11-26）— 修正：`scripts/section_comment.py` 的 `git rev-parse` 不再依賴 `--path-format=absolute`（git 2.31+），相對輸出以 `-C` 目錄為基準 resolve，補相對、絕對與舊版輸出測試（`tests/test_section_comment.py`）；`references/content-intake-request.md` 分流判準引用改指 sync-mechanism-guide 5.3 節。

**Version**: 2.13.0（2026-11-25）— 新增 `references/content-intake-request.md`，定義 consumer 內容收錄請求格式：固定區塊序號與標題（請求資訊、pattern 全文、索引列、registry 列、可攜性判定、原樣收錄聲明），內容放 fenced block 供程式直接填寫；可攜性判定的 `carrier` 列暫填「待支援」；含收錄方處置與編號衝突處置（收錄方改配下一個空號，issue 留言寫舊號與新號）。`SKILL.md` 按需讀取表新增一列。只改文件，不改 CLI 與 hook。

**Version**: 2.12.2（2026-11-19）— 測試輔助：`tests/conftest.py` 新增逐測試還原 cwd 與環境變數的 fixture（載入框架 lib 的 `process_state_restore`）；`scripts/feedback.py` 與 `scripts/rebuild_owned.py` 補上可執行位（100644 改 100755，內容不變）。skill 指令內容不變。

**Version**: 2.12.1 — 命令總表 `rebuild-owned` 列補寫登記檔位置（主 repo 的 `.claude/state/framework-issue-owned.json`，worktree 內執行也寫到主 repo），並寫明 SessionStart 檢查只查登記檔內的 issue 編號、不送專案名，`rebuild-owned` 是唯一會把專案目錄名送到 GitHub 的命令。框架 README〈導入後會多出什麼〉的對外連線列同步改寫。只改文件。
- 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符；僅註解與文件，行為不變。

**Version**: 2.12.0 — SessionStart 的 issue 檢查不再以專案目錄名搜尋 GitHub。`session-start-issue-check-hook.py` 只讀 owned-issues 登記檔，缺檔或損毀時略過，不發任何 gh 命令，只寫 hook-logs；原本缺檔時每次 startup／resume 都以目錄名作 `gh search issues`，等於每個 session 都把專案名送出。前綴搜尋移到新命令 `rebuild-owned`（`scripts/rebuild_owned.py`），由使用者明示執行：送出前列出將送出的資料，`--dry-run` 只列不送；驗證區段 owner 後以 `owned_issues_registry.write_registry` 整份覆寫登記檔，查無時寫入空清單。新 clone 的專案與本機制上線前已擁有區段的 issue，執行一次 `rebuild-owned` 後 SessionStart 檢查才會啟用。`todo` 的前綴退路不變（屬使用者明示執行的命令）。`comment-as-section-protocol.md`、`ticket-intake.md` 的缺檔描述同步。

**Version**: 2.11.1 — owned-issues 登記檔改落共用狀態根：`owned_issues_registry.registry_path` 經 `lib.hook_base.get_shared_state_root` 解析，linked worktree 內的寫入與讀取都落在主倉庫的 `.claude/state/framework-issue-owned.json`，同專案各 worktree 共用一份；移除模組自寫的根目錄解析。原本登記檔跟著 worktree 走，新 worktree 沒有登記檔，SessionStart 檢查因此常態退回以專案目錄名搜尋 GitHub。呼叫端與命令行為不變，`comment-as-section-protocol.md` 的落點描述同步。

**Version**: 2.11.0 — 新增唯讀命令 `feedback`（`scripts/feedback.py`），支援發版後回饋檢查（version-progression〈版本生命週期〉「發版後回饋檢查」）。界線是上一版的 tag 時間。上一版預設取 todolist 版號最高的 completed 版本，`--since-version` 可覆寫。先查本地 tag，再查框架 repo 的遠端 tag。兩處都查不到時 exit 2，要求 `--since`，不自行推測界線。界線之後的 issue 分三類：建立時間在界線之後為「新開」；有帶 observation 標記的留言為「新觀測」；只有不帶標記的留言為「未標記留言」，另列，不計入回饋數。區段留言是 owner 的整理內容，三類都不計。分類不看 updatedAt，因為主控方的分診留言也會更新它（v3.2.1 實測 4 筆全是誤報）。框架版本取自 env-info 區段或最後一則觀測的 framework-version 標記，都沒有時填 unknown。可加 `--json`。

**Version**: 2.10.0 — `escalation-flow.md`〈規劃期的輸入清單〉加 patch 分診欄：填發版後回饋檢查的分類（version-progression〈版本生命週期〉「發版後回饋檢查」），只有上一版發版之後才出現或有新觀測的 issue 才填；分類為「仍重現，且承諾未達成」者排進最新 minor 的 patch，不交用戶挑選。

**Version**: 2.9.0 — `escalation-flow.md`〈修復時點：派修或累積到清理線〉改為〈修復時點：版本分診〉：清理線移除，主控方的修復時點只用版本分診，路由至 version-progression〈兩期〉〈收斂〉與主控方的版本規劃文件；P0／P1 阻擋與用戶要求兩列保留為本版處理的例外，對齊〈兩期〉的 `--scope-blocker`。「拖慢專案」標記保留，同一 issue 達 2 則即為之後第一個版本規劃期的必審項（選入或寫明不選的理由）；原「版本收尾摘要」改為規劃期的輸入清單。〈兩條路徑〉A／B 列與〈角色〉Action 的派修用語同步，SKILL.md 路由表同步。來源：用戶裁定（2026-11-09）。
  同版補記三項 CLI 變更（發生在 2.8.x 期間，當時未升版號）：
  - `close --reason "not planned"` 不再要求修復版本表，改為 `--comment` 必填（判定理由），工具自動在關閉留言附上本地 `.claude/VERSION`；理由空白或讀不到 VERSION 時 exit 3，不關閉。`completed`（或省略 `--reason`）沿用修復版本表閘門。前置條件對照見 `fix-matrix-commands.md`〈close〉。
  - `todo` 解析（tarrragon/claude#77、#89）：改讀區段內全部表頭合法的待辦表，表頭不合法的表單獨警告略過，不再整段丟棄；寫入端的待辦登記同步。
  - `add`、`observe` 送出前拒絕空內容或只有空白的內容（exit 3）；`dedup` 有略過的查詢 token 時逐一列出並以 exit 3 宣告涵蓋不完整（tarrragon/claude#95）。`init` 依「查重不阻擋」原則不受影響。

**Version**: 2.8.2 — `ticket-intake.md`〈派發 curator〉的「提交」段與 `framework-issue-curator.md` 改正：原本寫「`close` 不會 auto-commit，只由 Stop 兜底 hook 提交」，與現行 ticket CLI 相反。實測確認 `close` 與 `append-log` 一樣逐命令 auto-commit：每次只提交該票檔，共用 index 裡他人暫存的檔案留在原處。配方改為不另外提交，只有命令以結束碼 75 退出時才用 `ticket track commit` 或手動隔離索引 CAS 補提交。原本照文件多做一次手動 commit，會撞上 bare-commit 守衛或產生空 commit。不改 CLI 與 hook。

**Version**: 2.8.1 — `ticket-intake.md`〈步驟五：ticket 處置〉的關票配方改用 `--reason transferred_to_issue --resolved-by tarrragon/claude#<N>`（ticket skill 2.49.0 新增的 reason，resolved_by 收 issue 參照），不再借用 `not_executable_knowledge_captured` 加 `none`；約束表改寫 resolved-by 列並補存量票列（舊配方關閉的票仍屬合法值）。`worked-example.md` 範例同步。不改 CLI 與 hook。

**Version**: 2.8.0 — 框架問題處置依「主控方／consumer」角色分流。`escalation-flow.md` 新增〈角色：主控方與 consumer〉：專案 `CLAUDE.md` 宣告為框架主控方者為主控方，其餘使用本框架的專案皆為 consumer，同一時間只有一個主控方；主控方修改 `.claude/`、依版本規劃排入 patch 或 minor、發版時才 `sync-push` 並打 `v<版號>` tag，consumer 只回報（建 issue 或以 `observe` 附加既有 issue，附上 `.claude/VERSION`），不修改 `.claude/` 通用資產，以 `sync-pull` 取得已發版的 tag。理由：`sync-push` 只在主控方發版時執行，consumer 沒有把修改送上 canonical 的通道，本地修改會在下一次 `sync-pull` 被覆蓋且 canonical 無紀錄。〈兩條路徑〉改寫：路徑 A 涵蓋 consumer 的所有框架問題，路徑 B（當下接手）只限主控方，修復隨下一次發版推送後才走關閉協定；〈修復時點〉補適用角色段，派修判準只適用主控方，consumer 仍照規則標「拖慢專案」供主控方分診排序。環節清單前置「角色判定」。`SKILL.md` 工作流四階段改為實作與同步由主控方承擔、consumer 只走前兩階段，路由表兩列補角色判定入口。不改 CLI 與 hook。起因：用戶裁定本 repo 為框架主控方（2026-11-09）。

**Version**: 2.7.0 — `escalation-flow.md` 新增〈修復時點：派修或累積到清理線〉。發現照常建票，建票不等於派修：只有三種情況派修——P0／P1 bug（PM 查證正在阻擋專案工作）、用戶要求、已排入清理線的固定範圍；其餘走路徑 A，觀測進 issue 後關閉本地票。清理線的觸發條件有兩種：同一 issue 第二次被標「拖慢專案」，或 minor 收尾時由用戶從 open issue 摘要中挑選。護欄三條：範圍固定、有推進專案工作的線在跑、修框架的線不超過兩條。不設數量門檻：修補會自我繁殖，數量門檻恆常成立。ANA 結論要求的後續工作若不派修，以觀測加關票落地，不以 `--force` 收尾。〈兩條路徑〉的路徑 A 改為「本地票一律關閉，issue 為唯一權威」，路徑 B 的適用情境改指向新節。`SKILL.md` 路由表同步。不改 CLI 與 hook。起因：用戶裁定（2026-10-20），經 WRAP 評估累積門檻。

**Version**: 2.6.0 — 三組獨立測試對〈修法時點分離〉與引導層收斂出的缺口落地（不重新設計，形狀取自統整分析）：(1) 三問表第一列「消費端已觀測」拆為「執行條件已觀測」與「使用者群已觀測」兩列並補合成規則（原詞在條文自身案例中可讀成兩種互不相容的粒度，同一輸入得出相反判定），第二問「反例已試」加強為「若修法或其前提為錯就會產生不同輸出」，第三問加註「本問只管數字來源，鑑別力由第二問管」（不在第三問下加分母子問——該方向會使前提驗證遞迴、三問恆答否）；(2) 擴散面判準由未操作化的「限本 consumer 且可逆」改為 `should_exclude()` 機械事實 + 本 consumer 內機械訊號兩軸組合（全樹實測：規則／references／agents／methodologies／pm-rules／error-patterns 六目錄排除比例皆 0.000，單靠排除規則會使這些目錄的第一檔恆空）；(3) 第二檔處置改為「待辦與來源」表待裁列 + 「問題與方案」區段回填，不再要求發現票降為分析票（ANA 票 `where.files` 預設唯讀、提交路徑比實作票更差），並依 `comment-as-section-protocol.md` 新補的「重複，射程不重疊／重疊」判準決定 `add` 或 `observe`；(4) 條文第 86 行原以 issue ref（`#81`）作延後 trigger，改寫為明確結論「候選方案 B 現不採用」+ 條件式操作規範（日後採用須先建 ticket）。`ticket-intake.md`〈步驟三〉補修法閘門段（未過三問的修法不得原樣寫進「當前結論」）與 owner 識別行的填寫紀律（範例格式、漏填後果）；`comment-as-section-protocol.md`〈init 前查重：三種關係處置〉的「重複」格拆為射程重疊／不重疊兩列並補覆寫條款、修正指向 `ticket-intake.md` 的跨檔斷裂錨點；`SKILL.md` 路由表觸發條件擴充涵蓋收束時點；`framework-issue-curator.md` 收束允許產出補一句路由指向修法時點分離判準（原路由 0 命中）。不改 CLI 與 hook。

**Version**: 2.5.0 — `escalation-flow.md` 新增〈修法時點分離：發現票何時能寫定修法〉：時點分離的單位是欄位不是票、豁免軸是證據狀態不是問題規模（消費端已觀測／反例已試／範圍已量三問）、擴散面分兩檔處置（限本 consumer 可逆＝同票寫待驗證形態；跨 consumer 或多呼叫點＝修法移至 issue 決定）、三個檢驗案例、與品質基線規則 5 的銜接邊界（規則 5 管是否建票，本節管欄位承載什麼；規則 5 優先級對應表「高」應讀作「本版處理」而非「直接寫定修法」）。候選方案 A（純條文層）落地，B（建票期 CLI 提示）待 `tarrragon/claude#81` 區段討論、C（票型閘門）已否決。`SKILL.md` 路由表同步補一列；不動 CLI 與 hook。

**Version**: 2.4.0 — `add`／`init` 改為整塊處理手寫索引。原本只搬表格列：手寫索引寫成「標題＋導言＋表格」三件一組時，標題移除的條件是「表格正上方最多隔一個空行」，導言卡在中間即使表格被搬走標題仍留原處，於是 body 出現兩個「## 區段索引」而第一個底下沒有表格——`tarrragon/claude#82` 的手寫標題底下寫的正是「入口從此處進，不從 comment 列表找」，讀者照那句承諾進來看不到索引，而 `show` 與 `check` 全部通過（兩者只驗工具索引與區段的一致性）。修法三處：標題往上尋找不再要求緊貼表格（遇另一個 `## ` 標題才中止）、導言由新增的 `extract_index_preamble` 取出並遷至標記區塊的標題與表頭之間、`render_index_table` 接受 `preamble` 參數且每次重渲染時回讀寫回（不回讀的話 `upsert_section` 的整段替換會在下一次 `add` 靜默抹除導言，屬同族缺陷）。配方 `ticket-intake.md` 步驟二第三列的「不再產生第二張索引表」射程只到表格列，改寫為涵蓋標題與導言；`comment-as-section-protocol.md` 的索引表格式補導言的存放位置與回讀約定。139 測試（新增 3 則，其一為跑兩次 `add` 的往返對照）。**存量未處理**：其他曾以 `add`／`init` 併入手寫索引的 issue 可能留有同型孤兒標題，需一次掃描確認範圍，不在本次。

**Version**: 2.3.0 — 「待條件」加進入門檻。原本的自由文字轉列舉規則以「依語意就近歸入」收容無法分類的階段文字，把「待 <票號>」寫成待條件的示例而非門檻，使該值成為收容站。實測 193 列中 53 列標待條件，逐列讀後 50 列指不出等待對象，`todo --stage 可立即執行` 因此少報 46%（59 列 vs 實際 102 列）。配方改為：待條件的「做什麼」欄必須指名等待對象（票號／issue ref／明示前置項／可觀測觸發事件），指不出即依內容改標「可立即執行」或「本版」；附 Why/Consequence/Action 與「改寫舊資料時對每一列都要問」的明示。已依此判準校正 14 個區段共 52 列，留下的 4 列各自具名了指涉對象。CLI 與測試未變更。

**Version**: 2.2.0 — 收束完成後的第二輪實測回寫。CLI：新增 `todo` 子命令（跨 open issue 聚合「待辦與來源*」表格列，`--all`／`--issue`／`--status`／`--stage`／`--priority`／`--consumer`／`--json`，表頭不符只警告不中止），`init`／`add`／`update` 對該類區段驗證必要欄位與兩組列舉（狀態、階段），136 測試。配方：「待辦與來源」表定義必要欄位與列舉值並附自由文字對應規則（既有 28 區段 193 列已正規化）；提交改以 `ticket track commit` 為優先、手動隔離索引 CAS 降為 fallback，並補 `update-ref` rc 128 的兩種語意（HEAD 被移動／hook 阻擋，重試全滅先讀 stderr）；`init` 自動補協定標記後移除手動補標記步驟；步驟五補「範圍票含 handoff 來源或目標時其 handoff 於 close 當下轉 stale、歸檔由他方 dashboard 觸發、以來源票 ID 為查找鍵」。curator 2.1.0 同步。**已知缺口**：`todo` 只聚合每個 comment 的首張表格，多表格區段的非首表列被靜默排除（實測 193 列中 23 列不可見）。

**Version**: 2.1.0 — 收束 234 張票的實測回寫。CLI：`init` 對已有區段的 issue 預設拒絕（exit 3 提示 `add`，`--force` 合併既有索引列）；`init`／`add` 索引合併以 comment id 去重並併入無標記的手寫索引表；`check` 主警訊改前綴比對逐則涵蓋「當前結論*」並標 owner；`init`／`add` 同一次 PATCH 自動補 `fw-issue-schema` 標記；`dedup` 每筆命中附命中詞與位置並按命中數排序；`show` 區段列輸出 owner；`add` 成功訊息印 issue／區段／owner；owner 格式驗證 `^[a-z0-9]+(-[a-z0-9]+)*-[0-9]+$` 於 init／add／transfer-owner 共用；128 測試。配方：IMP 一律 close（runqueue 視 closed 為解除）、依賴方 `set-why` 補 issue ref；來源票對照寫 Solution（acceptance gate 已排除含「處置」欄表格）；`close` 不逐命令 auto-commit，範圍票 close 後隔離索引 CAS 提交並 `restore --staged` 清共用 index；`add` 到他方 issue 區段加「（<consumer>：<主題>）」後綴；scratchpad 檔名帶票 ID；收尾前重讀規範；owner 值取 `ListAgents` 首行 session 名稱，序號段記錄「哪次 session 寫的」。curator 2.0.0 同步。

**Version**: 2.0.0 — 依 skill-design-guide 重整：入口檔由 407 行／5756 tokens 收斂為定位（ticket 記執行、issue 記問題）、決策入口（一問判框架問題 + 動作路由 + 三種查重關係）、命令總表、收束流程速覽、owner 與派發、按需讀取路由表；細節外移五份 reference——`comment-as-section-protocol.md`（六操作／CLI／標記格式／查重處置／check 警訊／close 語意／新增〈已知限制〉：init 單次、無 add 區段命令、舊 issue 不補標記、關鍵字過期）、`fix-matrix-commands.md`、`escalation-flow.md`（補「已修事實對下游不可達」實例）、`ticket-intake.md`（新增：分群、查重落點四選一、時序改狀態判準表、五區段模板與 sections.json 骨架、ticket close 命令與 reason-note 禁詞、驗證交接、curator 派發 prompt 骨架）、`worked-example.md`（新增：從 dedup 到 check 的完整走查）。owner 識別格式定為 `<專案 kebab>-<session 序號>`。description 由 330 字元縮至 250 內。配套 `framework-issue-curator` 代理人升 2.0.0（收束職責、opus／medium、Write 限 scratchpad）

**Version**: 1.5.0 — 補記 1.4.0 之後累積但未 bump 版號的變更（版號未動使發佈庫與本庫的內容分歧無法由版號察覺）。三項：(1) 新增 `scripts/owned_issues_registry.py`——`init` / `update` 成功寫入 GitHub 後，把 `(issue number, owner, updated_at)` 落地到 `.claude/state/framework-issue-owned.json`（per-worktree、不入版控），供 SessionStart 端跳過「目錄名 heuristic 推 owner 前綴 → `gh search issues` 粗篩 → 逐張讀 comments 驗證」的固定往返成本；讀取失敗回傳 None（無法判定，呼叫端 fail-open 退回舊路徑），空清單則代表已確認無擁有區段，兩者語意不可合併。(2) `search_issues_by_keyword` 把關鍵字移到全部旗標之後、以 `--` 分隔——查重 token 可能以 `-` 開頭（`-a`、`--force`），排在旗標前會被 `gh` 的 flag parser 判為未知旗標。(3) `search_duplicates` 改回傳 `(results, skipped_count)`，`render_dedup_report` 末行固定重述查詢失敗略過的 token 數，使查重涵蓋範圍縮小成為報告本身可見的宣告，不只依賴 stderr 單行警告

**Version**: 1.4.0 — `section_comment.py` 六個子命令（init/update/observe/show/check/dedup）落地，取代 1.3.0 記載的介面規格。init 前查重必填 `--dedup-keywords`（跨 comment 分佈詞彙以 token 聯集查詢後回顯命中清單，人工標註重複／切分／引用關係，不自動判定不阻擋）；`--sections-file` 為 JSON 陣列 `[{"name": "區段名", "content": "內容"}, ...]`；update 以 comment id 精準 PATCH 單一區段；observe 附加觀測 comment 不需 owner；show 依區段標記區分「當前結論區段」與「觀測流」；check 唯讀輸出當前結論時效（主警訊）、comment 數閾值（輔助）、body 區段索引一致性三項警訊，exit 0 不阻擋；dedup 唯讀，共用 init 查重邏輯供獨立核對關鍵字涵蓋範圍

**Version**: 1.3.0 — 新增「Comment-as-Section 協作協定」章節：五操作（init/update/observe/show/check）用法、區段與觀測標記格式、init 前查重三種關係處置（併入／建新張互標分工／單向指向）、check 三項警訊、增長與 close 語意。與既有 fix-matrix 命令集（軸 C/D）並存，不取代。命令實作另行進行中，本章節為介面規格

**Version**: 1.2.0 — 新增「框架問題升級流程」章節：介入判斷、兩條路徑（延後接手 / 當下接手）、issue 關閉協議（sync-push → fix-version → close）、回報前查重 SOP（承接既有命令實作）

**Version**: 1.1.0 — 新增 fix-version（軸 D：修復版本號註記）與 close（包裝 `gh issue close`，前置檢查版本號註記存在）命令
