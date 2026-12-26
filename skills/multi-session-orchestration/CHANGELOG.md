# multi-session-orchestration 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.33.0（2026-12-26）— 本版變更：

- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **`ticket track conflicts --for`／`--among` 對未比對的票不再印無衝突**：指名的票不受版本範圍限制，依票檔載入。查無此票、票檔讀取失敗或狀態不是 pending／in_progress 時，stderr 指名並以結束碼 2 結束（原為 0），json 帶 `unresolved`。全量模式不變。〈開線與分線〉改以 `ticket track runqueue --format=dag` 與 `ticket track conflicts --among` 產生前驅與同檔關係。
- **發版時一次取號**：變更片段可用 `skill:`／`skill-level:` 行標明影響的 skill，`changelog-assemble` 在發版時為每個被標明的 skill 進一號、寫 CHANGELOG 首條、同步全部版號住址；執行期不再改版號檔。組裝命令新增必填參數 `--since <上一版發版 tag>`，改過而未標明的 skill 會讓組裝以 1 結束並列名。
- **主 checkout 禁止直接編輯與提交的範圍擴及 skills 的 `.py`**：原本只涵蓋 `.claude/lib`、`.claude/hooks`，現在 `.claude/skills` 的 `.py` 也要在 linked worktree 內修改並經合併閘門合入；合併 commit 與只改版號欄位（含 `.claude/skills/` 下的 `__init__.py` 的 `__version__`）的 commit 照舊放行，`SKILL.md` 等非 `.py` 檔不受影響。
- **consumer 的 sync-pull 收尾**：delta 只含 skills 的 `.py` 時，在 main 提交要用 `sync-claude-pull.py --commit-delta`。
- 看板每條線的標題改標結論狀態（待開線・請開 session、已收線・請關閉、已收線、等你、等主控、停擺、佇列做完・待收線、進行中），取代 session 的 busy、idle；已收線而 session 仍存活的線與已排定未開的線會顯示
- 看板頂端新增摘要行，列出要開、要關的 session 數、等你的線數與其他待辦件數；`line_status` 輸出同一份結論狀態與摘要行
- 用戶待辦鍵與線的對應寫入 `line-continuity.md`：`L<n>-開線`、`L<n>-關閉` 等；主控寫佇列行時保留本線已結案的票號
- **選項空間閘門補四項觸發特徵**：時程與納入與否的選項、轉述他方的選項、票面或規格寫死的選項集、含數字門檻的選項（附量測來源，沒有就寫「無量測依據」），列出前先跑 WRAP W 階段；`askuserquestion-rules` 同步。多線協作中交主控裁定的選項要標明是否已跑 W 階段，沒有標明的由主控提問前先跑（`parallel-dispatch`〈分線時線的義務（強制）〉第 13 條）。

**Version**: 1.32.0（2026-12-24）— 依獨立審查修正。`references/line-continuity.md`〈交給用戶決定的事項〉寫明分界：已有待辦行時回覆寫一句問句加鍵，沒有待辦行或要當場回答時寫齊四項；正例點名對象；〈重述未結清的待辦之前〉改以 `sessionId` 前 8 碼查 log。`references/behavior-change-checkpoints.md` §6 的表分情境列與輸入類別列，情境在本地 main 與分支各執行一次，情境列寫預期、改前觀測與觀測到的狀態，放行、阻擋或結束碼不同時另加一列輸入類別列；固定值限制只適用輸入類別列；副作用不同也填後續控制。SKILL.md 三處同步

**Version**: 1.31.1（2026-12-24）— SKILL.md〈行為變更的判準與分級〉的盤點表一句不再列舉最低輸入類別，改為指向 `references/behavior-change-checkpoints.md` §6，與 1.30.0 的類別一致

**Version**: 1.31.0（2026-12-24）— `references/line-continuity.md` §2〈用戶待辦〉新增〈交給用戶決定的事項〉：待辦行、回覆與發版總結中要用戶決定的內容，先查證現況，再寫齊問題、選項、建議、不處理的後果，附自檢問句與正反例，並寫明看板與 `line_status` 不截斷但只讀單行；新增〈重述未結清的待辦之前〉，列出各類待辦的完成查證來源。SKILL.md 核心原則與檢查清單同步

**Version**: 1.30.0（2026-12-24）— `references/behavior-change-checkpoints.md` §6〈輸入類別盤點表〉重寫：先以票面情境實測再列程式分支；最低輸入類別補「依賴匯入失敗」「初始或退化狀態」；掃描專案檔案的拒絕條件以下游專案資料核對；表增加「後續控制」欄，寫出原結果觸發的控制與改判後的承擔者；審查者自備至少一組表外輸入並實跑

**Version**: 1.29.0（2026-12-09）— 〈行為變更的判準與分級〉補七項：收緊與放寬須等主控回覆放行才送閘、比較基準為本地 main、條文票反轉既有指引時 grep 規範層舊結論、共用判定列全部使用端與使用者類型（路由 PC-LLM-005）、代理值與補償機制列全路徑、輸入類別盤點表（四類最低輸入與 any／all 空集合）、只改失效落點新增一列，另補放行改為權限提示與新增判準後回掃。分級表各列只寫主張，完整檢查點新增 `references/behavior-change-checkpoints.md`；檢查清單補對應項

**Version**: 1.28.1（2026-12-04）— SKILL.md §3〈閘門紅燈〉列補一句：本分支造成且符合 skip-gate〈豁免情況〉「設定或靜態盤點檢查紅燈」列者，線直接修並在票面記錄紅燈訊息，其餘派 incident-responder

**Version**: 1.28.0（2026-12-04）— 線要遵守的規則改由 `.claude/pm-rules/parallel-dispatch.md`〈分線時線的義務（強制）〉承載（線讀得到的固定載體），新增第 12 條「回合結束時佇列有可做的票就續做，否則寫標記並傳訊」。SKILL.md 各對應段落改為引用該節條號，不重抄線側條文；檢查清單「線停下等用戶」項改為核對派工訊息引用該節。`references/line-continuity.md` §2 新增〈等候〉：等主控或他線結果的標記 `**等候**：<對象>｜<事項>` 與解除行 `**等候解除**：<結果>`，與等用戶標記分開判定；〈漏報邊界〉的規則出處改指向該節

**Version**: 1.27.2（2026-11-20）— `references/shared-resources.md`〈4. 主 checkout 的本地 main〉補一條：新增 error-pattern 時，配號、填內容、sync 都在 worktree 完成，配號後立刻把 ID 寫進自己的票。理由是在主 checkout 提交 pattern 檔，會讓驗證中的合併 CAS 失敗、套件重跑。完整流程指向 `error-pattern` skill 步驟 7〈多線並行〉

**Version**: 1.27.1（2026-11-19）— SKILL.md 協調表新增一列：線在合併後於主 checkout 收尾 complete 時，先 `ticket track set-who <id> --current rosemary-project-manager`，再以 `--as rosemary-project-manager` 申報，不以本線標籤申報（完整條文在 parallel-dispatch〈PM 側 worktree 合入與驗收三軸（強制）〉）；另有測試輔助：`tests/conftest.py` 新增逐測試還原 cwd 與環境變數的 fixture（載入框架 lib 的 `process_state_restore`）。

**Version**: 1.27.0（2026-11-17）— `references/shared-resources.md` §3 由〈批次合併〉改為〈閘門自動批次〉，對應 worktree 1.9.0：PM 一律逐票各自 `worktree merge`，不再開整合 worktree、不手動列票號、不自行歸因紅燈。新內容列出閘門自動判斷的可共存條件、每票的紀錄方式（各自的 merge commit、合併訊息與帶同一批次識別字串的日誌行）、紅燈由閘門以前綴對半定位，以及被併入的票如何回報。

**Version**: 1.26.1（2026-11-13）— `references/line-continuity.md` §4 送出紀錄檔的 skipped reason 補兩個值：`coordinator-not-found`（本專案 checkout 下沒有帶 sessionId 的存活主控）與 `coordinator-ambiguous`（不只一個主控），並註明收件主控以 sessionId 定址；`references/session-naming.md`〈主控的定址〉的「程式的同型路徑」改寫為現行做法。對應 line-board 0.15.0 恢復開工通知改以 sessionId 寄送；1.22.0 記為「開啟送出前的前提」的裸名稱定址問題由此解除。

**Version**: 1.26.0（2026-11-13）— 佇列行解析收斂為單一 Python 模組：新增 `scripts/queue_line.py`（`parse_lanes`、`ended_form`、`is_current_lane`、`ticket_prefix_of` 等），`statusline_lane.py` 與 `.claude/hooks/coordination-queue-line-check-hook.py` 改用它，兩者不再各自持有佇列行 regex。狀態列的線號只顯示現行線：附說明的收線寫法（以（無）、（結束）或「無（」開頭）與拆不出票號的行（空白、只有分隔符、只有文字）不再照常顯示為現行線，與看板同一判定；前綴由協調票檔名推導，供 `W<波次>-<序號>` 寫法辨識。`line-board/tests/queue-line-cases.json` 的 expect 加 `ended` 欄並新增五筆案例，`tests/test_queue_line.py` 與 lanes.test.ts 讀同一份案例斷言分類相同。`references/session-naming.md` §〈狀態列〉同步。

**Version**: 1.25.0（2026-11-12）— 版本空窗時的主控接續提醒發版後回饋檢查：`scripts/master_resume_hint.py` 的 none 提示在沒有 active 版本時，於問開線或單一線之前加一句，執行 `framework-issue` 的 `feedback.py` 列出上一版發版後的回饋，依 version-progression〈版本生命週期〉「發版後回饋檢查」分診，有承諾未達成的回報先發 patch，沒有才以 `version-release start --version <下一版>` 轉 active；有 active 版本時提示逐字不變。`references/line-continuity.md` §3〈協調票為 none 時〉步驟 1 同步。

**Version**: 1.24.1（2026-11-12）— `scripts/master_resume_hint.py` 的第 3 步依協調票解析結果輸出：找不到協調票時，〈主控接續〉段的寫入位置跟著第 2 步問到的答案走（開工作線寫進新建的協調票，單一線寫進當前處理的票），不再無條件寫「在協調票追加」；有協調票時輸出逐字不變。與 `references/line-continuity.md` §4 步驟 1 既有條文一致，文件不需改。測試補 none 分支兩種成因的正向對照與有協調票的不變對照。

**Version**: 1.24.0（2026-11-11）— 找不到協調票時先問用戶：`references/line-continuity.md` §3 新增〈協調票為 none 時〉，先分辨兩種成因（沒有 active 版本，或 active 版本沒有協調票），再以 AskUserQuestion 問開工作線或單一線，並寫明兩種裁定各自的記錄位置（開線寫協調票，單一線寫當前處理的票）；§4 步驟 1 同步。`scripts/master_resume_hint.py` 的 none 提示依成因輸出同一套步驟，測試涵蓋兩種成因。起因：主控在 compact 後沒有 active 版本，跳過詢問，自行判定單一線。

**Version**: 1.23.1（2026-11-11）— §6 自我接續第 1 步改為以 `scripts/coordination_ticket.py --json` 自動解析協調票（`coordination: true` 且 in_progress），`multi-session.json` 的 `coordinationTicket` 降為選用覆寫；解析結果為 `multiple`／`none` 時停手問用戶。原文「讀設定檔，找出協調票」是 #124 修法未同步到本節的殘留。

**Version**: 1.23.0（2026-11-10）— 清理線移除（用戶裁定，2026-11-09）：〈核心原則〉「專案進度優先於框架修補」刪除「同時修框架或工具的線不超過兩條」與清理線路由，主控方新發現的框架問題排入哪一版改依 `framework-issue` 的 escalation-flow〈修復時點：版本分診〉，只有本版處理的例外（P0／P1 阻擋、用戶要求）排進本版佇列。〈開線與分線〉刪除「開框架清理線」一列，「新發現的票」一列同步；檢查清單對應項改寫。

**Version**: 1.22.0（2026-11-09）— 跨專案同名主控的定址：每個專案的主控都叫「主控」（程式以此字面判定），本機同時有多個「主控」是常態。`references/session-naming.md` 命名底線〈本機唯一〉把「主控」列為例外；新增〈主控的定址〉，規定傳訊給主控一律寫 `主控 [<ref>]`，ref 由主控寫進派工訊息與協調票，並附 2026-11-09 的實測（兩個 `nameSource` 為 `user` 的主控並存、`from` 形如 `uds:/tmp/cc-socks/<pid>.sock` 可作為 `to`）。line-board 恢復開工通知以裸名稱寄送的同型路徑，記為開啟送出前的前提。`references/line-continuity.md` §4〈判斷自己是不是主控〉加入先核對 `~/.claude/sessions/<pid>.json` 的 `cwd`，附查詢命令與兩則已發生的誤判。SKILL.md §1 新增「派工訊息附上主控定址」一列，檢查清單同步。

**Version**: 1.21.0（2026-11-05）— 狀態列改為框架預設啟用（用戶要求）：`statusLine` 由各專案的 `settings.local.json`（sync 排除檔）移到框架 `.claude/settings.json`，隨 sync 進入每個 consumer。命令以 `CLAUDE_PROJECT_DIR`（缺席時讀 stdin 的 `workspace.project_dir`）定位腳本，不依賴啟動目錄，也不寫死本機路徑；腳本缺席、專案目錄解析不出或腳本失敗時，退回全域 `statusLine.command`。新增 `tests/test_statusline_settings.py`，直接以 `/bin/sh` 執行設定中的命令字串，含三個該退回的對照輸入。`references/session-naming.md` §6 改寫為預設啟用，並寫明以 `settings.local.json` 關閉或覆寫的方法。

**Version**: 1.20.0（2026-11-03）— 換 session 依主軸分流（用戶裁定）：主軸不變（續做同一條線、轉階段、context 達門檻要交接）時，收尾後在原 session `/clear`，由主控重新派發，不關閉重開；主軸改變才 `/rename` 或另開 `claude -n`；線完結就收線並關閉 session。改動在 SKILL.md 核心原則表與 `references/session-naming.md` §1、§4，§4 末尾另寫明主控給用戶的指令要對應情況。

**Version**: 1.19.1（2026-11-01）— `references/line-continuity.md` §2〈用戶待辦〉補〈列入時機〉：只列用戶現在就能做的事項，需要等待條件的項目，等條件發生後才列入（附反例）；條件由他線回報達成時，主控在同一輪寫完成行；列早時以完成行註明撤回，之後用新的鍵重新列入。

**Version**: 1.19.0（2026-10-31）— `references/line-continuity.md` §3：`line_status` 每條未收線的線多一段 context，新增〈context 段的判讀〉表，逐一列出各寫法（用量、待 compact、待 clear、恢復開工徽章、phase compacted／resumed、未量測、無用量檔、解析失敗）的意義與主控接續動作。

**Version**: 1.18.2（2026-10-31）— `references/line-continuity.md` §4〈線 session 的恢復開工通知〉：主管道標為預設關閉；〈已知限制〉補一條「auto mode 下主管道不可用，以用量檔 phase、看板徽章、`line_status` 為準」，附實測紀錄（classifier 不給判定）與不自動重送、不設法讓 classifier 放行的理由。

**Version**: 1.18.1（2026-10-31）— `references/line-continuity.md` §4〈線 session 的恢復開工通知〉補〈送出紀錄檔〉：主管道沒收到通知時讀 `.claude/hook-logs/line-board/resume-notice.log`，列出每行欄位、各步驟（sent、skipped、config-unavailable、state-unavailable、error、send-disabled）的意義與結果欄位，並寫明沒有對應行代表恢復開工未被判定到。

**Version**: 1.18.0（2026-10-31）— `references/line-continuity.md` §4 新增〈線 session 的恢復開工通知〉：一般的線在 `/compact` 或 `/clear` 後重新開工時，line-board 自動通知主控（主管道為一行跨 session 訊息，輔管道為用量檔的 `phase`）。寫明判定時點、不通知的情況、主控收到後只核對不回覆，以及三項已知限制：熱重載遺失待通知狀態（不補救）、`/clear` 後狀態檔尚未更新時比對不到名稱、權限模式不同時訊息被暫扣。

**Version**: 1.17.0（2026-10-31）— 主控寫給用戶的待辦：

- SKILL.md 核心原則表新增「要用戶處理的事項寫成待辦行，回覆只引用」：主控在協調票 Solution 寫帶鍵的待辦行 `**用戶待辦**（<鍵>）：<事項>`，處理完寫完成行 `**用戶待辦完成**（<鍵>）：<結果>`；回覆中只引用不重列。
- `references/line-continuity.md` §2 新增〈用戶待辦〉：格式、鍵的選法、配對規則（同鍵以最後一行為準、配不到不影響其他項、不帶鍵的舊行以全文配對）、看板「用戶待辦」群組的顯示（U1 待辦行在前、U2 各線等用戶在後）。
- SKILL.md〈按需讀取〉與〈檢查清單〉同步。

起因：用戶回報主控要用戶處理的事項散在回覆裡，被 Stop hook 回應與各線訊息淹沒，找不到（2026-10-31）。

**Version**: 1.16.0（2026-10-31）— 線停在等用戶的偵測與規則：

- SKILL.md 核心原則表新增「停下等用戶時同一步寫標記並傳訊」：線停下來等用戶時，同一步於所持票的 Solution 寫等用戶標記並傳訊主控，用戶回應後寫解除行。
- `references/line-continuity.md` §2 新增〈等用戶〉：三種訊號（S1 票面標記 `**等用戶**：`／`**等用戶解除**：`、S2 session `status=waiting`、S3 現行佇列行含「等用戶」）、不算訊號的寫法、漏報邊界、`line_status` 的「等用戶（N）」輸出、主控依訊號的接續動作；§3 工具輸出補「等用戶」一項。
- SKILL.md〈按需讀取〉與〈檢查清單〉同步。

起因：一條線把待用戶實測的事項寫在票面卻沒有傳訊，主控沒讀到，直到用戶問起才發現；用戶裁定 `line_status` 加入等用戶偵測（2026-10-31）。

**Version**: 1.15.0（2026-10-31）— 主控 session 長駐的定位：

- SKILL.md 工作流 §6 與 `references/line-continuity.md` §4 寫明主控不例行 `/clear` 或 `/compact`，§4 的自我接續改定位為例外時的程序。
- `line-continuity.md` §4 新增〈Stop hook 保護提醒的判讀〉：主控的判讀問題是「本輪協調事項是否已寫進協調票」，不以「可否清除」作結論，也不向用戶建議清除主控。
- `references/session-naming.md` 主控命名列補「長駐」，並註明「線完結就換 session」不適用於主控。
- SKILL.md〈檢查清單〉與〈按需讀取〉同步。

起因：用戶裁定主控是框架通用設計、主控 session 長駐（2026-10-31）；主控曾把 Stop hook 提醒讀成「隨時可以清除主控」。

**Version**: 1.14.0（2026-10-31）— 新增 SessionStart hook `scripts/master_resume_hint.py`：名為「主控」的 session 以 `source=clear` 或 `compact` 啟動時，以 additionalContext 提示先呼叫 `line_status`、讀協調票、依 `references/line-continuity.md` §4 完成自我接續。其他名稱或 `startup`／`resume` 不輸出。consumer 專案需在自己的 `settings.json` 的 SessionStart 註冊：`uv run --quiet $CLAUDE_PROJECT_DIR/.claude/skills/multi-session-orchestration/scripts/master_resume_hint.py`。`line-continuity.md` §4 補〈自動提示〉段。

起因：主控 `/clear` 後要等第一則訊息才想起要接續；plugin 的 `session.start` 拿不到 source、不能回傳 additionalContext，所以用 shell hook 實作（2026-10-31）。

**Version**: 1.13.0（2026-10-31）— `references/line-continuity.md` §3 改以 line-board 的 `line_status` 工具為判讀主路徑：

- 工具一次完成 §3 步驟 1、3、4、5，並列出過期項；時間比對與 `ListAgents` 名稱核對仍由主控做。
- 原步驟改為工具不可用時的備援；python 查詢註明只讀主 checkout 的 log。
- §4 自我接續步驟 2 改為先呼叫工具。

起因：判讀手動步驟改由工具提供，判讀規則只在 line-board 實作一份（2026-10-31）。

**Version**: 1.12.0（2026-10-31）— `references/line-continuity.md` 新增 §5〈用戶說「繼續工作」時：開線計畫表〉：

- 順序：自我接續 → 整理工作內容 → 列開線計畫表 → 用戶確認後才開線。
- 表格固定八欄：線、動作、session 名稱、用戶要做的事、目標、佇列、名額、注意。
- 動作分五種：新開、/clear 後接續、/compact 後接續、沿用、改名接續。
- 表格下方另列「未分派的票」與「待用戶裁定」。

原 §5 改為 §6。SKILL.md 工作流 §6 與〈檢查清單〉同步更新。

起因：用戶裁定，「繼續工作」的意思是先確認工作內容與要開哪些線，開線計畫的表達格式要標準化（2026-10-31）。

**Version**: 1.11.0（2026-10-31）— 新增 `references/line-continuity.md`，涵蓋：

- 判讀四種接續狀態：已收線、`/clear` 後繼續、`/compact` 後繼續、新 session 接手。判讀依據是現行佇列行、session 檔的 `sessionId`，以及 `hook-logs/session-source-diagnostic/diagnostic.log` 中 SessionStart 的 `source`。實測：`/clear` 會換新 `sessionId`，名稱不變；`/compact` 沿用原本的 `sessionId`。
- 主控在 `/clear` 或 `/compact` 後的自我接續：收到第一則訊息時先完成接續，不等用戶提示。
- 主控線的認定：名稱為「主控」的 session 就是主控。沒有這樣的 session 時，請用戶指定一個並改名。
- 名稱與線不一致時，主控要提醒用戶改名或告知新 session 的名稱。

其他檔案的連動修改：

- SKILL.md 新增工作流 §6，〈按需讀取〉與〈檢查清單〉同步更新。
- `session-naming.md` 的規則表新增兩列，§2 補上 `/clear` 保留 user 名稱的實測。
- `wrap-up-and-handoff.md` §5 新增第 0 步。

起因：主控換 session 後要靠用戶提示接續點，並把剛 `/clear` 過的線誤判為未換手的舊 session（用戶裁定，2026-10-31）。

**Version**: 1.10.0（2026-10-28）— 〈按需讀取〉加一列路由到 `line-board` skill（啟用或關閉看板、設定協調票、看板顯示異常）；`references/session-naming.md` §6 狀態列補：`--coord-ticket` 未給時預設讀專案設定檔 `.claude/project-integration/multi-session.json` 的 `coordinationTicket`，與看板同源。起因：看板改為所有專案預設開啟，使用說明住在 `line-board` skill（用戶裁定，2026-10-21）。

**Version**: 1.9.0（2026-10-21）— 〈開線與分線〉新增「佇列變動時同一步寫現行佇列行」一列：排定、改派、開新線、結線時，主控在同一步於協調票 `## Solution` 段追加現行佇列行（獨立成段、行首即 `**L`），新線另寫目標行，結線票序寫 `（無）`。〈檢查清單〉加一項。格式原本只定義在 `references/session-naming.md`〈用語〉，工作流沒有要求何時寫。起因：主控在 context 壓縮後改用條列文字記錄佇列，看板與狀態列對不到線，用戶在看板上看到某線的派發落入「其他」群組（用戶裁定，2026-10-21）。

**Version**: 1.8.0（2026-10-20）— 〈核心原則〉新增「專案進度優先於框架修補」：分線先排推進專案工作的線，修框架或工具的線不超過兩條；新發現的框架問題只有 P0／P1 bug 或用戶要求才排進佇列，其餘觀測進 issue 後關票。〈開線與分線〉「新發現的票」一列改為先判斷要不要排，並新增「開框架清理線」一列（產品線先行、未達兩條、範圍固定）。〈檢查清單〉加一項。清理線的觸發條件與護欄住在 `framework-issue` 的 `escalation-flow.md`，本檔只路由。起因：多條協調線同時運作時，絕大多數票在修框架與工具，修補每次都衍生新票，沒有線推進產品（用戶裁定，2026-10-20）。

**Version**: 1.7.1（2026-10-20）— `references/session-naming.md` §1〈平台對字元的處理〉的中文與空白名稱段，從「尚未實測」改為實測結論：中文名稱可以設定，`ListAgents` 以原字面顯示；含中文與空白的名稱可以用原字面 SendMessage；舊名失效另得一例。依 binary 字串、未實測的部分另列，與實測分開。

**Version**: 1.7.0（2026-10-20）— 新增 `scripts/statusline_lane.py`（狀態列 wrapper，在內層狀態列前加一行 `L<n> │ <名稱>`，線號依協調票現行佇列行解析，解析失敗只省略前綴）與 `tests/test_statusline_lane.py`；`references/session-naming.md` 新增〈6. 狀態列〉寫明啟用方式。起因：用戶切換終端機時需辨認 session 所屬的線。

**Version**: 1.6.0（2026-10-20）— 新增 `references/session-naming.md`：一個 session 一條線、以線主題命名、線完結或轉階段就換 session（開新行程用 `claude -n`）；命名格式只規定三條底線（以線主題命名、本機唯一、不含全形右括號與換行），線號與語言由命名者自定（用戶經 WRAP 裁定）；兩個改名入口（`claude -n` 與只能由用戶輸入的 `/rename`）；改名後舊名立即無法定址、錯誤訊息也不提示新名，所以改名的 session 要告知主控，主控同一步追加現行佇列行；換 session 的步驟與升版後的確認方式。SKILL.md〈開線與分線〉、〈按需讀取〉、〈檢查清單〉各加一列。起因：各線以衍生名稱互稱，終端機不顯示該名稱，用戶切換終端機時分不清哪個 session 是哪條線（用戶裁定，2026-10-20）。

**Version**: 1.5.1（2026-10-20）— `references/wrap-up-and-handoff.md` §1 收尾指示新增第 5 步：收尾時記下的技術債或其他發現，結束前先建票，回報摘要列出新建的票號；另補「PM 查證線的收尾」一段：讀該線的收尾段，看到尚未開票的發現就由 PM 代建。起因：某條線結束時在收尾段寫下一筆技術債，註明「未開票」，直到主控查證才補建。線結束後，記下這筆發現的 session 已經不在，這類發現只剩票面上的一行字。

**Version**: 1.5.0（2026-10-20）— 補三條協調規則，皆出自主控 PM 當日實際做過的判斷。(1) `references/review-flags-and-verification.md` §1 新增「已知回歸暫留 main（分兩輪合併）」：PM 接受的三條件（補修入 acceptance 且第二輪前不 complete、票面預寫〈已知回歸狀態〉、做不成即 revert 第一輪），以及閘門剛開始時改為單輪修正的較佳做法；兩例佐證。(2) 同檔 §1 步驟 2 補「守衛收斂後，轉送審查標記前先比對殘留風險分類表，並附觸發審查的 commit」。(3) SKILL.md〈開線與分線〉「線空出時移票」列補挑票判準：只挑沒有依賴、改動檔案不與原線剩餘票重疊的票。

**Version**: 1.4.0（2026-10-20）— 〈行為變更的判準與分級〉收緊列補一步：合併前在框架文件 grep 會被新判準擋下的例行步驟範例，同票改為等效 CLI 或註明執行限制。來源：守衛收緊後會擋下某 SKILL 步驟記載的 python 片段，由執行者自行 grep 發現；原條文的轉知只送達現有各線，不涵蓋日後照 SKILL 操作的讀者。

**Version**: 1.3.0（2026-10-19）— 補六條協調規則，皆出自主控 PM 當日實際做過的判斷。〈每則來訊的處理迴圈〉第 3 步改為「行為變更依下表分級」，並新增「行為變更的判準與分級」：判準為改動共用資源的對外可觀測面（結束碼、日誌結果字面、參數、建議指令、放行或阻擋結果）；依放行方向分三級——不改放行結果由 PM 直接放行、收緊則放行後轉知、放寬須附正向對照並追到共用函式確認判定失敗時落在保守一側。原第 3 步把所有行為變更都交用戶，與分級後「不改放行結果由 PM 放行」衝突，一併改寫；〈核心原則〉「可預見的裁決提前問」的觸發條件同步收窄為「依分級須交用戶的變更」，否則收緊一級在該原則下交用戶、在分級表下由 PM 放行，兩處判準不一。〈核心原則〉新增「有程式讀者的段落與日誌是介面」：須約定格式、各情況下的欄位語意、記錄間時序。〈開線與分線〉新增兩列：以他線操作作實地驗收證據時比對啟動時刻與 base HEAD；線正在交接時，轉知寫入接手票面。

**Version**: 1.2.1（2026-10-19）— `references/shared-resources.md` §1「閘門驗證期間在主 checkout 提交」一列的處置欄補指向 §4：閘門空出後同樣不在主 checkout 提交，非票面修改一律在 worktree 提交、經閘門合併。原列只講提交時機，讀者照該列處置時看不到 §4 的提交位置，曾在閘門空出後直接於主 checkout 提交並推送 `.claude/` 修改。

**Version**: 1.2.0（2026-10-19）— `references/shared-resources.md` 新增 §6「讀取各線 session 的狀態」：`~/.claude/sessions/<pid>.json` 的位置、欄位、四個狀態值（busy／shell／idle／waiting，waiting 附 waitingFor）、只讀 `*.json` 不讀 `*.key`、以 `TZ=UTC ps -o lstart=` 對 `procStart` 的存活判定（pid 可能被重複使用），以及升版後的三步確認方式；標明量測版本為 Claude Code 2.1.303、屬內部格式無相容承諾。SKILL.md〈按需讀取〉加一列路由。主控原本只能逐一傳訊詢問，而停在等用戶的線要到下一輪工具呼叫才讀得到訊息。

**Version**: 1.1.0（2026-10-19）— 補兩條協調規則。〈核心原則〉新增「可預見的裁決提前問」：某線預告影響全線的行為變更、或其結果會定案一項待裁議題時，PM 在該線回報可合併前先取得用戶裁定，否則該線要多等一輪用戶回覆才能合併。〈開線與分線〉新增「驗收需要他線的分支先合併」：由分支所屬的線自行合併、結果直傳驗收方，驗收方與 PM 不代合，因為代合者不清楚該分支的狀態，合併後出問題無人能接手。兩條皆出自主控 PM 實際做過的判斷，原條文無對應，下一個主控 session 會重新判斷一次。

**Version**: 1.0.1（2026-10-19）— `references/wrap-up-and-handoff.md` §3 補「PM 本身換 session 時，總表要能被 handoff 機制讀到」：交接段標題以「下個 Session 接手 Context」開頭、段內列完整票號、以最後完成的票 `--next` 指向第一張接手票、手動跑排程提示 hook 驗證。原流程只要求寫進工作日誌，交接段標題不符解析器時，CLI handoff 與 Stop hook 的同步檢查都看不到。另補建本檔。

**Version**: 1.0.0（2026-10-15）— 初始建立：主控 PM 統籌多條 session 線的操作手冊（分線、每則來訊的處理迴圈、共用資源協調、只送達標題的審查標記查證、階段收尾與交接），三份 reference 分管共用資源、審查標記與驗證、收尾與交接。
