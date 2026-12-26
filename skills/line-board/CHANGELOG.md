# line-board 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`.claude-plugin/plugin.json` 的 `version`，各處必須相等。規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 0.17.0（2026-12-26）— 本版變更：

- 票號不變而搬到後續版本目錄的票，看板與 `line_status` 原本讀不到狀態；現在找不到票號版號目錄的票檔時，再找協調票所在的版本目錄
- 看板每條線的標題改標結論狀態（待開線・請開 session、已收線・請關閉、已收線、等你、等主控、停擺、佇列做完・待收線、進行中），取代 session 的 busy、idle；已收線而 session 仍存活的線與已排定未開的線會顯示
- 看板頂端新增摘要行，列出要開、要關的 session 數、等你的線數與其他待辦件數；`line_status` 輸出同一份結論狀態與摘要行
- 用戶待辦鍵與線的對應寫入 `line-continuity.md`：`L<n>-開線`、`L<n>-關閉` 等；主控寫佇列行時保留本線已結案的票號

**Version**: 0.16.0（2026-12-04）— 新增「閒置無進度」訊號：線回合結束後既不續做也不寫標記時，原本 line_status 三種訊號都不成立，停擺看不出來。判定以 session 檔的 `statusUpdatedAt` 算閒置時長（實測 busy 與 idle 互轉時都會更新，busy 期間不更新，所以只判 idle）：session 為 idle 且超過門檻、佇列有未 completed 的票、沒有等用戶項（S1／S2／S3）、未完成的票都沒有等候標記時，看板線標題標［閒置無進度 <n> 分］，`line_status` 列過期項「閒置無進度」，兩處呼叫同一個函式 `laneIdleNoProgress`（`hooks/waiting.ts`）。
- 等候標記（`**等候**：<對象>｜<事項>`，解除行 `**等候解除**：`，格式權威 multi-session-orchestration `references/line-continuity.md` §2〈等候〉）在讀票檔的同一次解析，`TicketStatus` 加 `holding`；與等用戶標記各自判定、互不解除。
- 門檻預設 30 分鐘，可由 `.claude/project-integration/multi-session.json` 的 `idleNoProgressMinutes` 覆寫；與協調票同一輪讀取（`readLanes`，`LanesResult.idleThresholdMinutes`），看板與 `line_status` 取同一個值。值無效時用預設值並寫 debug log。
- `lineStatusReport` 新增選用輸入 `nowMs`（判定時間）與 `idleThresholdMinutes`；未提供 `nowMs` 時不判閒置無進度。
- 測試：正向（idle 超過門檻、未完成票、無標記）、反向（S1、等候、S3、S2、busy、未達門檻、佇列全 completed、無判定時間）、等候解除後恢復列出、門檻覆寫，以及看板與 `line_status` 對同一條線的端到端對照。`boardLaneContext.test.ts` 的 352 票加等候標記，讓該檔只測用量標記。

**Version**: 0.15.0（2026-11-13）— 恢復開工通知改以 sessionId 寄給本專案的主控，不再以裸名稱「主控」寄送。本機同時有多個專案時，每個專案的主控都叫「主控」，裸名稱可能送到別的專案。新增 `coordinatorAddress`（`hooks/resumeNotice.ts`）：從已依 checkout 路徑過濾的存活 session 中，取名稱為「主控」且帶 sessionId 的那一個；沒有時不送並記 `coordinator-not-found`，不只一個時不送並記 `coordinator-ambiguous`。送出紀錄檔的 skipped reason 型別同步擴充。測試：恰好一個、沒有、缺 sessionId、多個四種輸入，以及名稱不符的對照。multi-session-orchestration `references/line-continuity.md` §4 的 reason 欄同步。
- 移除框架檔內的專案層級票號（規則 8 存量清理）：一處註解的票號範例改為 `<版號>-W<波次>-<序號>` 佔位符；行為不變。
- 對齊版號住址：`.claude-plugin/plugin.json` 的 `version` 由 0.11.0 改為 0.15.0。skills 目錄 plugin 原地載入，版號不作快取鍵，下次 `/reload-plugins` 或新 session 才讀到新值。

**Version**: 0.14.1（2026-11-12）— compact 後不再以 compact 前的用量標［待 compact］。實測 compact 完成時用量檔在同一毫秒寫入 phase compacted，tokens 與百分比仍是 compact 前的值，下一次回應前不更新；原本 `contextMarkOf` 不看 phase，line_status 因此對剛 compact 過的線顯示「ctx 61%（29 分前）［待 compact］」。新增 `isPreCompactMeasure`（phase 為 compacted 且 measuredAt 不晚於 phase.at）：成立時不判待 compact／待 clear，用量字尾寫「ctx compact 前 <百分比>%」。看板線標題與 line_status 共用同一判定。`contextUsage.ts` 檔頭原寫「compact 後記為 null」與實測不符，改寫；`references/board-screens.md` 同步。測試：3.2.0 實測形狀的 E2 正向對照與量測晚於 compact 的 E1 對照。

**Version**: 0.14.0（2026-11-12）— 跨專案行為變更：佇列行分類兩處修正，看板與 `line_status` 對同一條線的歸類一致。
- 空票序（佇列行冒號後空白，或只有 `→`、`∥`）改判為「佇列無票號」：`line_status` 列過期項，看板線標題標［佇列無票號］。原本 `isQueueWithoutTicket` 要求至少一段非票號文字，空票序既不是無票號也不是全數完成，兩個畫面都沒有任何警示。
- 附說明的收線寫法（如 `（無）（全數終態）`、`無（…）`）在看板改標［收線寫法］，不再標［佇列無票號］；`line_status` 原本就列為過期項「收線寫法」。`parseLanes` 的 `Lane` 新增 `ended` 欄（with-note 或 null），看板以它判斷；hot reload 後舊 snapshot 沒有此欄時視同 null。
- `line_status` 兩種過期項的說明文字同步：收線寫法改寫「看板仍顯示該線並標［收線寫法］」，佇列無票號補「空白或只有文字」。
- 測試：空票序的 E2 正向對照（原測試斷言空票序不判，改為判定）、`parseLanes` 的 `ended` 欄對照、看板標題的［收線寫法］與［佇列無票號］互斥。

**Version**: 0.13.0（2026-11-11）— `line_status` 在沒有協調票時的補法改為先問用戶：先以 AskUserQuestion 問開工作線或單一線，用戶選開工作線後才建協調票；這套步驟與 multi-session-orchestration `references/line-continuity.md` §3〈協調票為 none 時〉一致。新常數 `LINE_STATUS_NONE_STEP` 定義在 `hooks/lineStatus.ts`。看板 /board 的成因用語與補法（`COORDINATION_NONE`、`COORDINATION_HOWTO`）不變。`tests/board.test.ts` 的 line_status none 案例 regex 改為要求先問用戶、再接補法的順序。

**Version**: 0.12.6（2026-11-04）— 純註解改動，程式碼、數值與測試數不變。`tests/paneHarness.ts` 的 `PANE_TEST_TIMEOUT_MS` 註解補上逾時餘裕的失效條件：非首測單測耗時有 72–77% 是每個 test 的 plugin 冷啟動，冷啟動隨看板原始碼量成長（2026-11-04 量測，多引入約 215 KB 原始碼時多 77%）；原始碼量明顯成長時需依同樣方法重新量測餘裕。

**Version**: 0.12.5（2026-11-04）— 純測試改動，看板畫面、`line_status` 輸出與產品碼不變。6 個 Pane 測試檔（`board*.test.ts`）的每個 test 改傳明確逾時 `{ timeoutMs: PANE_TEST_TIMEOUT_MS }`（15000 ms），取代 `claude plugin test` 預設的 5000 ms。起因：預設 5000 ms 是隱含的計時門檻，高負載時 Pane 測試誤紅（2026-11-04 加壓取樣，load1 約 119 時單測最大 5157 ms），屬機器負載類不可靠斷言。測試名稱與斷言不變。

- `tests/paneHarness.ts` 新增 `PANE_TEST_TIMEOUT_MS`，數值依據只寫在該常數的註解；6 個 Pane 測試檔檔頭各加一行指向它。

**Version**: 0.12.4（2026-11-04）— 內部重構，看板畫面與 `line_status` 輸出不變。佇列列與佇列細節的繪製從 `lanesView.tsx` 移到獨立模組，佇列細節的測試移到獨立測試檔；測試數不變。

- 新增 `hooks/queueView.tsx`：`queueRow`、`queueDetail`、`queueColorOf` 與型別 `TicketColorOf`、常數 `QUEUE_DETAIL_LABEL`、`MISSING_TITLE`、`laneDetailId` 自 `hooks/lanesView.tsx` 移入；`renderLaneGroup` 改為匯入。`queueView.tsx` 對 `lanesView.tsx` 只有 `import type`（`Elements`、`ToggleGroup`），沒有執行期循環匯入。
- 新增 `tests/boardQueue.test.ts`：〈佇列細節〉三則與〈對照：佇列票全部完成的線沒有佇列列，也沒有細節按鍵〉一則自 `tests/board.test.ts` 移入，測試名稱與內容不改。`COORDINATION_TICKET_FILE`、`TICKET_FOLDER` 由 `tests/board.test.ts` 移到 `tests/paneHarness.ts` 共用。

**Version**: 0.12.3（2026-11-04）— 內部重構，看板畫面與 `line_status` 輸出不變。群組標題列與佇列細節的切換文字只有單一標題，多段以「｜」相接的能力已無呼叫端。

- `hooks/layout.ts` 的 `formatGroupTitle(parts, isOpen)` 改為 `formatGroupToggle(title, isOpen)`，回傳 `▾`／`▸` 加標題；`hooks/lanesView.tsx` 兩個呼叫端同步。`formatQueueRow` 保留為佇列列整行文字的契約（產品碼改用 `queueRowSegments`），註解寫明用途。
- `tests/board.test.ts` 與 `tests/boardDispatch.test.ts` 各自的 `titleOf` 與抽文字輔助函式合併到 `tests/paneHarness.ts`（`titleOf`、`headerOf`、`textsOf`、`textOf`、`childrenOf`，以及 `Ui`、`Described` 型別）。

**Version**: 0.12.2（2026-11-03）— 佇列票上色與閘門票去重改以派發列的完整票號比對，沒有票號的派發不參與。原本以任務欄比對短票號：沒有票號的派發任務欄退回派發描述，描述剛好等於某張佇列票的短票號時會誤讓該票上色，或誤把該票的閘門票列當成已由派發列表達而不列。任務欄顯示文字不變。

- `types/index.d.ts` 的 `DispatchRow` 新增 `ticketId: string | null`；`hooks/dispatch.ts` 的 `dispatchRows` 填入派發紀錄的完整票號。
- `hooks/lanesView.tsx` 的 `queueColorOf` 與 `hooks/layout.ts` 的 `laneGateTickets` 改以 `ticketId` 比對佇列 token 的完整票號。
- `references/board-screens.md`〈五色狀態〉與閘門票列說明同步。

**Version**: 0.12.1（2026-11-03）— 線群組標題列新增 `［佇列無票號］` 標示：現行佇列行的票序不含任何票號、只有非票號文字（如 `（結束了）`、`等主控通知`）時，標在 `［狀態］` 之後。這類線沒有佇列列，原本看板上只剩標題列、沒有任何警示；`line_status` 已列為過期項「佇列無票號」。含票號的票序不標。

- `hooks/lanes.ts` 新增 `isQueueWithoutTicket`（輸入為 `parseQueue` 的 token），看板與 `line_status` 共用；`continuity.ts` 的 `liveLaneStale` 改呼叫它，no-ticket 過期項的說明文字改為「看板該線只剩標了［佇列無票號］的線標題」。
- `hooks/lanesView.tsx` 新增 `QUEUE_NO_TICKET_LABEL`，`groupTitle` 接上。`layout.ts` 不變。
- `references/board-screens.md`〈版面：以線分組的可折疊群組〉的線群組標題補標示格式與判定，〈協調票現行佇列行的格式〉同步。

**Version**: 0.12.0（2026-11-03）— 跨專案行為變更：協調票來源由專案設定檔 `.claude/project-integration/multi-session.json` 改為協調票解析 CLI（`multi-session-orchestration` 的 `scripts/coordination_ticket.py --json`，以 `$.process.run` 呼叫）。consumer 不再需要設定檔，換版不用手改；協調票以 `ticket create --coordination` 或 `ticket track set-coordination` 標記。0 張時不自動開 Pane，`/board` 與 `line_status` 顯示「active 版本沒有標記 `coordination: true` 的進行中票」與補法；多張時列候選不自行擇一；CLI 不可用（python3 缺、無法執行、輸出不可解析）或回報 error 時顯示原因。解析警告列在 `line_status` 輸出。`multi-session.json` 若仍存在，其 `coordinationTicket` 仍由 CLI 當覆寫讀取（已結案則警告後退回自動解析）。起因：同一事實（現行協調票）存在設定檔與票面兩份，換版需手改。

- `readers.ts` 的 `readProjectConfig` 改呼叫 CLI（移除 `PROJECT_CONFIG_PATH`，新增 `COORDINATION_CLI_PATH`）；`shared.ts` 的 `parseProjectConfig` 改解析 CLI 的 JSON；`ProjectConfigResult` 型別改為 ok／none／multiple／error，`BoardSnapshot` 的 unconfigured 不再帶設定檔路徑。
- `SKILL.md` 以〈協調票來源〉〈協調票不成立時的行為〉取代〈設定檔〉〈沒有設定時的行為〉。

**Version**: 0.11.0（2026-10-31）— 跨專案行為變更：`line_status` 每條未收線的線在依據之後接 context 段：`ctx <百分比>%（<距量測>）`、看板線標題同一份的 `［待 compact］`／`［待 clear］` 標記與恢復開工徽章，用量檔有 `phase` 時再接 `｜phase <compacted|resumed>（<來源>，HH:MM）`（不受徽章 10 分鐘限制）。沒有用量檔寫 `ctx 無用量檔`，用量檔存在但解析不成立寫 `ctx 用量檔解析失敗：<原因>`；持有者無從查起的線沒有 context 段。看板 Pane 不變。

- `hooks/contextJudge.ts` 新增 `laneContextStatus`（標記與徽章經 `laneContextLabel`）、`phaseText`、`parseContextUsageDetailed`（失敗附原因：JSON 無效、不是物件、缺必要欄位；`parseContextUsageFile` 改為經此函式）、型別 `ContextUsageParse`、`ContextUsageFailures`。
- `readers.ts` 新增 `readContextUsageStates`（另回傳解析失敗的 sessionId 與原因，含檔內 sessionId 與檔名不符）；`readContextUsages` 改為取其 `usages`。
- `continuity.ts` 的 `lineStatusReport` 新增選填輸入 `context`（用量、失敗原因、判定時間），`LaneContinuity` 新增選填 `context`；`formatLineStatus` 接在依據之後。`lineStatus.ts` 每次呼叫讀主 checkout 的用量檔並傳入。
- `references/board-screens.md`〈context 用量〉補 `line_status` 的 context 段。

**Version**: 0.10.0（2026-10-31）— 跨專案行為變更：恢復開工通知的主管道（跨 session 訊息給主控）預設關閉。實測 auto mode 下 plugin 在事件中主動送訊沒有對應的使用者請求，classifier 不給判定而拒送（紀錄檔 `step=sent isDelivered=false`），與 0.7.0 寫明的「暫扣就關」同類。關閉後紀錄檔改寫 `step=send-disabled`；輔管道（用量檔 `phase`）與線標題的恢復開工徽章不變，主控以這兩者與 `line_status` 為準。

- `register.tsx`：`IS_RESUME_NOTICE_SEND_ENABLED` 改為 `false`，註解寫明關閉理由。送出路徑與 `resume-notice.log` 保留。

**Version**: 0.9.1（2026-10-31）— 恢復開工通知新增送出紀錄檔：每次恢復開工在主 checkout 的 `.claude/hook-logs/line-board/resume-notice.log` 寫一行（時間、sessionId 前 8 碼、來源、走到的步驟、跨 session 傳送的回傳或例外），只保留最後 500 行。原本設定讀不到、session 或協調票讀不到、判定不送三處只 return 或只記 debug，送出被拒也只記 debug，主管道沒收到通知時無從定位原因。通知的判定與文字不變。

- 新增 `hooks/resumeNoticeLog.ts`（`resumeNoticeLogLine`、`appendCappedLog`、`RESUME_NOTICE_LOG_PATH`、`RESUME_NOTICE_LOG_MAX_LINES`、`ResumeNoticeOutcome`）。
- `hooks/resumeNotice.ts`：`resumeNoticeTarget` 改為 `resumeNoticeDecision`，不送時回傳原因（`no-session-name`、`coordinator`、`lane-not-found`、`lane-ended`）。
- `register.tsx`：`notifyResumed` 拆為 `sendResumeNotice`（回傳步驟與結果）與 `appendResumeNoticeLog`（寫不進去送 transcript）。

**Version**: 0.9.0（2026-10-31）— 跨專案行為變更：線群組標題列在 `［狀態］` 之後加 context 用量的標記與恢復開工徽章。達門檻的線標 `［待 compact］` 或 `［待 clear］`（判定同 0.8.0 的 `contextMarkOf`）；恢復開工後 10 分鐘內標 `［/compact 後已恢復 HH:MM］`（`/clear` 同理，本機時間）。沒有用量檔、未達門檻、超過 10 分鐘的線，標題列與 0.8.0 相同。

- `hooks/contextJudge.ts` 新增 `laneContextLabel`（依 session 名稱找存活 session 與用量檔；名稱為主控以主控門檻判定；持有 in_progress 票＝佇列中有票在主 checkout 為 in_progress）、`contextMarkLabel`、`recentResume`、`resumeBadgeText` 與常數 `RESUME_BADGE_MS`，供 `line_status` 共用（後續版本接上）。
- `hooks/lanesView.tsx` 的線群組標題列接上 `laneContextLabel`。
- `references/board-screens.md` 的線群組標題格式與〈context 用量〉補標記與徽章。

**Version**: 0.8.0（2026-10-31）— 跨專案行為變更：「各 session」區塊每列在有用量檔時，行尾加 `｜ctx <百分比>%（<距量測的時間>）`；compact 後沒有用量時寫 `ctx 未量測`。沒有用量檔的 session 不加字尾。用量檔開始有清理：session 結束時刪自己的檔，看板每小時刪 24 小時以上的孤兒檔。

- 新增 `hooks/contextJudge.ts`：`parseContextUsageFile`、`selectedPercent`（auto-compact 開啟用 `compactPercent`，關閉用 `percent`）、`contextMarkOf`（待 compact／待 clear，一般線 45／30、主控 60 且不判待 clear；收線或不屬於任何線不判定）、`contextUsageSuffix`、`isDeletableUsagePath`、`orphanUsageFiles`，門檻常數 `LANE_T_COMPACT`、`LANE_T_CLEAR`、`COORDINATOR_T_COMPACT`、`ORPHAN_AGE_MS`。判定函式供線標題標記與 `line_status` 共用（後續版本接上）。
- `readers.ts` 新增 `readContextUsages`（只讀存活 session 的 `<sessionId>.json`，不列目錄）、`sweepOrphanUsageFiles`、`removeUsageFile`（刪除前檢查路徑與檔名，以 `rm -f` 刪除）；`register.tsx` 把用量放進 snapshot、每小時掃孤兒檔、`session.end` 刪自己的檔；`types/index.d.ts` 的 ready snapshot 新增 `usages`。
- 量測時間只顯示不停判：用量檔只在用量變動時寫入，閒置 session 的最後一次值仍準確。
- `references/board-screens.md` 新增〈context 用量〉，結構表補三個用量相關模組。

**Version**: 0.7.0（2026-10-31）— 跨專案行為變更：一般的線在 `/compact` 或 `/clear` 之後重新開工時，line-board 以跨 session 訊息通知名為「主控」的 session，固定一行 `L<n>（<名稱>）已恢復開工：<時間>，來源 compact／clear`；用量檔新增 `phase` 欄位（`compacted`／`resumed`、來源、時間）。看板與 `line_status` 的畫面與輸出不變（`phase` 的讀取端在後續版本）。

- 判定以 plugin 事件為準：`session.compact` 完成且未被否決（含 auto compact，不含 precompute 與 subagent 自己的 compact）、`session.end` 的 reason 為 `clear`；之後第一個送出的 prompt（`/compact`、`/clear` 本身除外）視為恢復開工。
- 不通知：新開的 session、resume、主控自身、已收線的線、名稱比對不到協調票現行佇列行的 session。名稱以 `sessionId` 比對 `~/.claude/sessions` 的狀態檔取得。
- 主管道以 `register.tsx` 的 `IS_RESUME_NOTICE_SEND_ENABLED` 控制，預設開啟；接收端與傳送端權限模式不同時訊息會被暫扣，實測被暫扣時改為關閉。
- 待通知狀態放在模組層變數（`/clear` 換 session id 但行程繼續），plugin 熱重載時遺失，該次漏送不補救。
- 新增 `hooks/resumeNotice.ts`（`stepResume`、`resumeNoticeTarget`、`resumeNoticeText`、`resumePhaseOf`、`COORDINATOR_SESSION_NAME`）；`types/index.d.ts` 新增 `ResumeSource`、`ResumePhase`，`ContextUsageRecord` 加 `phase`；`register.tsx` 註冊 `session.compact`、`session.end`、`prompt.submit`。
- `references/board-screens.md` 新增〈plugin 事件與 settings hooks 同名不同義〉。

起因：多線協調時，線 session 做完 `/compact` 或 `/clear` 後，主控要主動詢問才知道它是否已經回到工作（2026-10-31）。

**Version**: 0.6.0（2026-10-31）— 跨專案行為變更：每個載入 line-board 的 session 以 `session.measure` 把自己的 context 用量寫到主 checkout 的 `.claude/hook-logs/line-board/context/<sessionId>.json`，每輪回應 context 用量變動時覆寫一次。看板與 `line_status` 的畫面與輸出不變（讀檔與「待 compact／待 clear」判定在後續版本）。

- 記錄欄位：`sessionId`、`tokens`、`window`、`percent`（以模型 window 為分母，同狀態列）、`compactWindow`、`compactPercent`（以 /context 的 compaction window 為分母）、`autoCompactThreshold`、`measuredAt`（毫秒）。缺席的量測寫 `null`，不寫 0：compact 剛完成到下一次回應前 `tokens`／`percent` 為 `null`。
- compaction window 以 `$.session.usage({ breakdown: 'summary' })` 本機估算量測（不送 API），依模型 window 快取。
- 不看專案設定：沒有協調票的專案也會寫用量檔（只在 `hook-logs/` 下，已被 `.gitignore` 涵蓋）。寫入失敗第一次送 transcript，之後只記 debug。
- 新增 `hooks/contextUsage.ts`（`isContextChanged`、`contextUsagePath`、`contextUsageRecord`、`serializeContextUsage`）；`types/index.d.ts` 新增 `ContextUsageRecord`；`register.tsx` 註冊 `session.measure`。

起因：多線協調時主控要知道哪條線該 `/compact`、哪條該 `/clear`，靠各線自報不可靠；改由每個 session 自己量測寫檔（2026-10-31）。

**Version**: 0.5.0（2026-10-31）— 跨專案行為變更：看板最上方新增「用戶待辦（N）」群組，集中列出要用戶處理的事項，預設展開；沒有任何一項時只顯示一行「用戶待辦：無」。

- 兩種來源，都從票面讀出：U1 協調票 Solution 段的待辦行 `**用戶待辦**（<鍵>）：<事項>`，以同鍵的完成行 `**用戶待辦完成**（<鍵>）：` 解除（不帶鍵的行以事項全文配對）；U2 各線等用戶，判定同 `line_status` 的等用戶段。格式權威是 multi-session-orchestration 的 `references/line-continuity.md` §2〈用戶待辦〉。
- 每項一行：U1 為 `<事項>｜<鍵>`（不帶鍵寫「主控」），U2 為 `<事項>｜L<n> <短票號>（S#）`；S2 洋紅粗體。
- 帶鍵與不帶鍵的項目分開配對；空括號的行略過；session 狀態讀不到且沒有任何一項時寫「用戶待辦：無（session 狀態讀不到，S2 未判）」。
- 新增 `hooks/userTodos.ts`（`parseUserTodos`、`userTodoRows`）與 `hooks/userTodosView.tsx`；`lanes.ts` 新增 `unfencedSolutionLines`，S1 標記與待辦行共用 fence 過濾；`continuity.ts` 匯出 `lanesWaiting`，`lineStatusReport` 的等用戶段改為直接呼叫它；`readers.ts` 的 `readLanes` 另帶出現行佇列行原文（`lines`）與待辦（`todos`）；`types/index.d.ts` 新增 `UserTodo`、`UserTodoRow`，`LanesResult` 加兩欄。
- `line_status` 的輸出不變。

起因：用戶回報主控要用戶處理的事項散在回覆裡，被 Stop hook 回應與各線訊息淹沒，找不到（2026-10-31）。

**Version**: 0.4.0（2026-10-31）— 跨專案行為變更：`line_status` 輸出多一段「等用戶（N）」，列出停在等用戶的線，每項一行 `L<n>（名稱）<票號>：<事項>（S1／S2／S3）`；沒有任何一項時寫「等用戶：無」。這一段與過期項分列。

- 三種訊號：S1 佇列中未 completed 的票，其 Solution 段最後一行等用戶標記（`**等用戶**：`，`**等用戶解除**：` 解除）；S2 該線 session 的 `status` 為 `waiting`；S3 現行佇列行的票註記或文字含「等用戶」。已收線的線不判。訊號定義的權威是 multi-session-orchestration 的 `references/line-continuity.md` §2〈等用戶〉。
- S1 標記只認嚴格行首、不在 fenced code block 內的行；冒號後沒寫事項照樣列出（`標記未附事項`），只有解除行能清除。
- `continuity.ts` 新增 `parseWaitingMark`、`ticketStatusOf`（票檔原文組成 status、title、waiting，`readers.ts` 的 `readTicketStatus` 讀到票檔後一律經此）與等用戶判定；`lanes.ts` 匯出 `solutionLines`；`types/index.d.ts` 新增 `WaitingSource`、`WaitingItem`，`LineStatusReport` 加 `waiting`，`TicketStatus` 加選填的 `waiting`。
- 看板畫面不變。

起因：一條線把待用戶實測的事項寫在票面卻沒有傳訊，主控沒讀到，直到用戶問起才發現；用戶裁定加入偵測（2026-10-31）。

**Version**: 0.3.1（2026-10-31）— 文件：`references/board-screens.md` 新增〈實機驗證時的載入時機〉，記錄 `/clear` 不重新觸發 plugin 的 `session.start`，以及 plugin 檔案變動時既有 session 可能熱重載（實測時間點不一）；`SKILL.md` 按需讀取表加路由。起因：`line_status` 合併後實測，有一個 session 晚數分鐘才看到工具（2026-10-31）。

**Version**: 0.3.0（2026-10-31）— 跨專案行為變更：plugin 載入的 session（含代理人 session）多一個模型可呼叫的唯讀工具 `mcp__line-board__line_status`，位於 ToolSearch 後面。

- 輸出每條未收線的線的接續狀態（/clear 後繼續、/compact 後繼續、新 session 接手、無人持有、來源不明）與判讀依據，已收線合併一行。
- 列出過期項：票序以收線記號開頭但後面還有文字、名稱不在存活 session 中但仍有佇列、佇列的票全部 completed 但還沒收線。
- 判讀規則只在新的 `hooks/continuity.ts` 實作一份；`lanes.ts` 新增 `parseLaneLines`（保留收線的線的原文），`parseLanes` 改由它濾出。
- 看板行為變更：收線判定改由 `lanes.ts` 的 `endedForm` 決定（看板與工具共用），票序整段為 `（結束）` 的線也不再顯示，原本只認 `（無）`，與 multi-session-orchestration 的收線定義不一致。
- `types/index.d.ts` 補 `McpToolInputs` 宣告，否則手動型別檢查擋下 `tool.call` 的過濾名稱。

起因：主控換 session 後要靠用戶提示接續，且附說明的收線寫法使收線的線一直顯示離線；用戶依 WRAP 裁定由看板提供判讀工具（2026-10-31）。

**Version**: 0.2.0（2026-10-28）— 跨專案行為變更：所有 consumer 專案 sync 後，session 啟動多一個看板 plugin（`defaultEnabled: true`，skills 目錄自動載入，須接受 workspace trust）。看板只在專案設定檔 `.claude/project-integration/multi-session.json` 的 `coordinationTicket` 成立時自動開 Pane 並定時讀取；沒有設定檔或設定不成立時不自動開 Pane、不定時讀取，輸入 `/board` 才顯示設定提示（原因、設定檔路徑、格式）。不要看板的專案在 `enabledPlugins` 設 `"line-board@skills-dir": false`。`SKILL.md` 補齊啟用與關閉、設定檔格式、無設定行為、合併閘門套件範例；原 `README.md` 的畫面規格移入 `references/board-screens.md`（skill 不帶 README）。起因：用戶裁定看板所有專案預設開啟（2026-10-21）。

**Version**: 0.1.0 — 從專案工具目錄搬入 `.claude/skills/line-board/`，成為 skill 形態的 plugin；`SKILL.md` 為佔位。
