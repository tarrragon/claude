# version-release 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`pyproject.toml` 的 `[project].version`，各處必須相等。規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 3.2.2（2026-12-26）— 本版變更：

- **殘留檢查不再於 Windows 送出 Ctrl+C**：`start` 的殘留檢查查詢合併閘門快照的建立程序是否存活時，改用 `lib/slot_gate.py` 的查詢，不再呼叫 `os.kill(pid, 0)`（Windows 上等於 `CTRL_C_EVENT`）。POSIX 結果不變。`slot_gate` 載入不了時建立程序一律視為存活，快照不列為可清理，stderr 印一行原因。Windows 效果只以模擬驗證，實機未驗證。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **根票自動選版沿用來源票版本**：帶 `--source-ticket` 時取來源票的現行版本；該版本已凍結或完成時取其溢出目標。
- **新功能歸最近的未凍結 minor**：不再跳過規劃中的 minor；新功能的凍結溢出與發版前移只取 patch 為 0 的後繼。只登記了 patch 後繼時目標改為 minor+1，須先登記該版本。
- **根票輸出選定版本與依據**：`[版本] 選定 <版本>（<依據>）`，取代原「建議版本」一行。
- 六支 PreToolUse 守衛放行時不再輸出決定（permissionDecision allow、decision approve／allow），改由平台權限流程判定：main-thread-edit-restriction、mcp-write-tool-on-text-file-guard、version-release-guard、worktree-base-distance-check、5w1h-compliance-check、git-index-lock-cleanup。守衛的執行錯誤同樣不輸出決定。deny 行為不變。
- 升級後可能新出現權限提示：settings 的 allow 規則未涵蓋的 Edit／Write／NotebookEdit、serena 寫入工具，以及命中版本字樣的 git commit。需要免提示的操作，請在自己的 settings 加 allow 規則。
- **version-release-guard 只對實際執行的 git commit 判定版本推進**：版本字樣只在該次提交的引數（含提交訊息的 heredoc 正文）中比對，heredoc 腳本與 ticket CLI 引數內的文字不再觸發提醒；`git -C <路徑> commit` 改為會提醒。專案根沒有 `pubspec.yaml` 時不再警告該檔。

**Version**: 3.2.1（2026-12-04）— 文件：SKILL.md 收斂到 5000 tokens 預算內（約 5947 → 4992，skill-body-size-check-hook 估算式）。四段情境性內容逐字外移到 references 並留路由：`references/config-examples.md`（各專案類型 `.version-release.yaml` 範例）、`references/permission-change-check.md`（權限需求變更檢查）、`references/on-device-smoke-check.md`（實機冒煙驗證與 on-device 驗收套件）、`references/shim-install.md`（shim 化安裝說明）。〈參考資料〉表補對應列。行為不變。

**Version**: 3.2.0（2026-12-04）— `start` 開頭新增殘留檢查（Step 0）：盤點 `feat/<票號>` worktree、沒有 worktree 的本地分支、合併閘門快照三類殘留，每項印出判讀依據（領先 main 數、未提交變更數、所屬票狀態、建立程序 pid 是否存活）。worktree 須領先 0、無未提交變更、所屬票為終態三者同時成立才移除；分支領先 0 才以 `git branch -d` 刪除，git 拒刪時回報不中止；快照只列出（回收路徑未定案），pid 存活者不列為可清。`--dry-run` 只列不清。原本只有 SessionStart 提醒，殘留在開版時仍累積。測試：`tests/test_start_residue_check.py`（pending 票的新 worktree 與存活快照兩個正向對照、`--dry-run` 對照、git 拒刪不中止）。

**Version**: 3.1.1（2026-12-04）— 文件：SKILL.md〈三步驟發布流程〉在 Pre-flight 之前列出版本檢討（人工確認項，路由 `.claude/pm-rules/version-retrospective.md`，CLI 不檢查）；原本檢討只寫在 version-retrospective 的觸發時機，發版執行者的清單上看不到。

**Version**: 3.1.0 — `check` 的 Pre-flight 新增步驟 1.8：列出本地尚未推送到 framework canonical 的 `.claude/` commit 數（錨點為 git 歷史中最後一次寫入 `.claude/sync-base.json` 的 commit，計數為其後動到 `.claude/` 的非 merge commit）。只輸出資訊，不計入通過判定；無法計算時說明原因。
- 對齊版號住址：`pyproject.toml` 的 `version` 由 1.0.0 改為 3.1.0。

**Version**: 3.0.0（2026-11-12）— `release`／`finish` 標 completed 後預設不再推進下一個 planned 版本：下一版維持 planned，todolist 進入版本空窗，回饋檢查完成後以 `start --version <下一版>` 轉 active。新增 `--activate-next` 保留舊行為。預設行為改變，故升 major；第二次收尾提交在未推進時訊息改為「標記完成」。空窗定義見 `.claude/pm-rules/version-progression.md`〈版本生命週期〉。
- 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符；僅註解與 docstring，行為不變。

**Version**: 2.12.0（2026-11-11）— `check`／`finish` 新增警告：版本已凍結、tickets 目錄內沒有任何一張票帶非空 `scope_blocker`、且至少一張 pending 票時，輸出警告並指出凍結程序第二步 `ticket track set-scope-blocker <id> --reason <契約項>`。只警告，不改結束碼與流程。SKILL.md 的安裝段同步改述 shim 化後的做法（改原始碼即時生效，不需重新安裝）。

**Version**: 2.11.0（2026-10-19）— PreToolUse 提醒類 hook 改走 `additionalContext`；version-release-guard 的警告路徑保留核准決策。

**Version**: 2.10.5 - `finish` 前移對撞號的 dry-run 改為續行並在結尾列對照表：`ticket migrate --dry-run` 撞號現回 rc=0 與改號預覽（配套 ticket skill 2.44.41），`migrate_overflow_tickets` 不再把撞號預覽當失敗中止，後續 preflight 與文件更新步驟在 dry-run 下可見。每張票的 dry-run 呼叫經 `--reserve-id` 帶入前面各張的預覽目標，使連環撞號的預覽與正式執行一致；新增 `print_overflow_mapping`，finish 在殘留守衛前列出「來源 ID：原目標 -> 實際目標」對照表（取自 `[MIGRATE-MAP]` 標記行，未改號者原目標等於實際目標）。`tests/test_finish_migrate_collision.py` 的 dry-run 撞號案依新語意由 rc=1 失敗改為 rc=0 續行，新增保留目標傳遞與對照表測試。

**Version**: 2.10.4 - 修復 `finish`／`release` 的 git 寫入命令以固定 10 秒逾時殺掉 git、可能殘留 index.lock 或 HEAD.lock：commit 與 tag 會建立 ref 並觸發 reference-transaction hook，hook 耗時（如 uv 內容掃描）在負載高時可超過 10 秒，被殺的 git 留下的鎖會擋住所有 session 的 git 寫入。命令分兩類。本地寫入（add、commit、tag、merge、checkout、branch -d）新增 `GIT_WRITE_TIMEOUT = None`，`run_git_with_lock_retry` 預設改用它，不設逾時（與 ticket 側 update-ref／update-index 同機制）。網路命令（push main、push tag、push --delete、`publish_activation_commit` 的 push，以及取代 `git pull` 的 `git fetch`）改走 `run_git_network`：逾時 `GIT_NETWORK_TIMEOUT = 300` 秒、帶 `GIT_TERMINAL_PROMPT=0`；逾時回傳 rc 124 與可見 stderr，並掃描 `.git` 下的 `*.lock`（index.lock、HEAD.lock、refs 底下）逐一列出路徑與「確認沒有其他 git 程序後再手動刪除」的補救說明，不自動刪鎖，finish 以非 0 結束。`pull origin main` 拆成 `fetch origin main`（網路逾時）加 `merge --no-edit FETCH_HEAD`（本地寫入，不設逾時），語意與 pull 的預設合併一致。唯讀命令（status、log、rev-parse、branch --show-current、describe）維持原逾時。`tests/test_release_git_write_failure.py` 新增慢速 reference-transaction hook 的 tmp repo E1 對照（逾時壓縮 seam：修正前 commit 被殺，修正後完成且無殘留 `*.lock`）、無 hook 對照，以及網路逾時三個測試（push 卡住 rc 非 0 且 stderr 可見、預置鎖檔被列出且仍存在、正常推送不報鎖）。

**Version**: 2.10.3 - 修復 `finish` 啟用下一版本的提交未推送：Step 3 推送 main 與 tag 之後，Activate Next Version 另建的提交（todolist 轉 active、版本檔 bump、CHANGELOG 骨架）原本留在本地，rc=0 且摘要宣稱「版本已推送到 main 分支」。新增 `publish_activation_commit`，啟用提交成功後比照 Step 3 推送 main；推送失敗時 stderr 列出未推送的提交 hash 與補救指令，`finish` 以 rc=1 結束。`print_summary` 新增 `activation_pushed` 參數，摘要結尾依實際推送結果產生。`tests/test_finish_activation_commit.py` 新增以真實 tmp repo 加 bare remote 為 fixture 的 E1 對照（推送成功與 remote 拒絕）。

**Version**: 2.10.2 - 修復 `finish` 前移順序：`migrate_overflow_tickets` 依 ID 階層深度排序，父票先於子票遷移（修正前沿用 glob 字典序，`.3` 排在父票之前，子票單獨遷移時新父尚不存在，新父 `children` 漏列前移子票）。改順序後父票的子樹遷移會帶走仍為 pending 的子孫，逐張遷移前檢查來源是否仍存在：已不存在且目標版本有票的 `previous_ids` 含該來源 ID 者輸出 `[INFO]` 略過；已不存在且無任何新票指向者仍判失敗並中止（不把真實缺檔誤判為已搬移）。前移清單中的票若有 completed／closed 祖先（依 ticket skill 的子樹遷移規則留在原版本），輸出 `[WARNING]` 列出該票與留下的祖先。新增 `tests/test_finish_forward_migration_order.py`。
**Last Updated**: 2026-10-02

**Version**: 2.10.1 - 修復發版提交步驟的 git 寫入失敗只 WARN 就繼續、仍打 tag 並推送：Step 3 的 `git add` 撞並行 session 留下的 index.lock 時，定版內容未進 commit 卻被 tag 指向。`commit_changes` 的 `git add`／`git commit` 與 tag 建立改走 `run_git_with_lock_retry`（鎖競爭以固定間隔退避重試，預設 5 次 x 2 秒，絕不刪鎖），任一步用盡或其他失敗即回傳 False；`git_merge_and_push` 在打 tag 之前中止並以非 0 退出，stderr 列出失敗命令、路徑、git 原始錯誤、已完成步驟與補救指令。盤點同函式其他寫入點：`git checkout main` 失敗原本被完全忽略，現在中止；`pull`／`merge`／`tag`／`push main`／`push tag` 原本已 return False，補上 git stderr 與統一中止訊息；`branch -d`／遠端分支刪除屬 tag 與推送完成後的清理，維持僅警告。rename 舊路徑側 `git add` 的 pathspec 不匹配（路徑已不存在）視為正常，不當失敗。新增 tmp repo 測試涵蓋持續鎖、暫時鎖、無鎖對照、add 失敗而 commit 成功、checkout 失敗。
**Last Updated**: 2026-10-01

**Version**: 2.10.0 - 本地變更，指向 tarrragon/claude#55：`finish` 的 Commit Version Activation 在裝有 git 層 reference-transaction 守衛的 repo 內不再被擋。`.claude/lib/commit_content_guards.py` 的 `_check_branch_verify` 新增純版本號變動放行：版本檔（`pubspec.yaml`、`package.json`、`pyproject.toml`，含 monorepo 子目錄）且前後差異只有版本欄位那一行時放行並寫 info 日誌（含前後版本值），依賴或其他行的變動（含版本行與依賴行同改）維持 deny，不使用環境變數旁路。新增整合測試，fixture repo 安裝真實 reference-transaction hook 後在 main 上跑啟用與提交。修復根因：守衛對保護分支上的非豁免檔案一律 deny，未區分版本欄位變動與其他變動，而前一版把版本檔併入啟用提交時的測試 fixture 未安裝該 hook，沒測到此路徑。
**Last Updated**: 2026-09-30

**Version**: 2.9.0 - 本地變更，指向 tarrragon/claude#55：`finish` 的 Commit Version Activation 提交納入本次啟用步驟 bump 的版本檔（Flutter 為 `pubspec.yaml`，含 config 指定的 monorepo 子目錄版本檔）。`commit_changes` 新增 `extra_paths` 參數，路徑須同時在 baseline 差集內才 stage，非版本檔的非 docs 變更仍不納入；新增 `resolve_activation_version_paths` 取得版本檔集合（與 `ensure_version_activated` 同源）。修復根因：stage 範圍只收 `CHANGELOG.md` 與 `docs/`，版本檔殘留於工作區使 exit 前殘留守衛 rc=1。
**Last Updated**: 2026-09-30

**Version**: 2.8.0 - 本地變更，指向 tarrragon/claude#55：`check` 通過後的結尾建議依前移清單切換（非空建議 `finish` 並說明前移張數，空則維持 `release`）；`release` 遇前移清單非空拒絕執行（exit 1、列清單、提示改用 `finish`），`--force` 不覆蓋此判定（前移是資料正確性，非可略過的警告）。修復根因：`release` 不做前移，照 `check` 舊建議發版會把 pending 票留在已 completed 的版本下成為懸空票。新增 `collect_overflow_tickets`
**Last Updated**: 2026-09-30

**Version**: 2.7.1 - 本地變更，指向 tarrragon/claude#111：`snapshot_git_status_paths` 改讀 `git status --porcelain -z`（NUL 分隔、不做 quotepath 跳脫，rename 兩側皆納入），修復 CJK 檔名被 git 加引號並八進位跳脫後，差集比對與 `docs/` 前綴判斷失效、CJK 文件被靜默排除在 `finish` 收尾提交之外；`commit_changes` 逐檔 `git add` 補檢查回傳值，失敗時輸出 warning 含路徑與 stderr（原本忽略回傳值，漏檔無任何訊號）
**Last Updated**: 2026-09-30

**Version**: 2.7.0 - `migrate_overflow_tickets`（`finish` Step 0）改為原樣轉印 `ticket migrate` child process 的 stdout，不再自行以固定字串組「已前移」訊息——上游 `migrate` 對碰撞行為改為 dry-run 判 FAIL 並印改號預覽、正式執行自動改號完成，改號後的實際目標 ID 只存在於 child process 輸出中，沿用固定字串會誤報一個未實際使用的目標 ID。配套 ticket skill 2.42.0（碰撞改號機制）。
**Last Updated**: 2026-09-24

**Version**: 2.6.0 - `compute_overflow_target_version` 補「開放後繼」分支：凍結版本有已在 `docs/todolist.yaml` 登記且未凍結（`status` 為 `planned`/`active`、`scope` 非 `frozen`）的最近後繼版本時，前移目標一律為該後繼版本，不再套動詞分類（IMP 新功能動詞 → minor+1／其餘 → patch+1 僅在無開放後繼時回退）。新增 `find_open_successor`（鏡射 ticket skill 內部 lib 的同名函式語意，不跨 skill import）與對照測試（同 fixture 下與 ticket lib `suggest_overflow_version` 逐案結果相等）。修復根因：本函式為 ticket lib 的鏡射複本，缺此分支導致 0.2.1 凍結後 6 張溢出票被算成未登記的 v0.2.2 而非已登記的 v0.3.0
**Last Updated**: 2026-09-24

**Version**: 2.5.0 - 新增 `ensure_version_activated`：版本啟用的三項副作用（todolist status active、worklog 主檔存在、版本檔版號一致）加 CHANGELOG In Development 骨架，抽成單一冪等常式，逐項檢查只補缺項並印 `[OK]`／`[補]`。`start` 對已 active／planned／pending 版本改呼叫此常式補齊，不再對 active 版本 FAIL；`finish` 的 `activate_next_planned_version` 改呼叫同一常式（取代原本只翻 todolist status 的 `_apply_version_activation`），避免副作用集合與執行路徑不對齊（與 `finish` 收尾 add 清單缺陷同型）
**Last Updated**: 2026-09-23

**Version**: 2.4.0 - `check`／`finish` 新增發版前置關卡：目標版本須於 `docs/todolist.yaml` 標 `scope: frozen`，否則 exit 非 0 並印「版本未凍結，契約 blocker 在凍結前恆為 0，本判定無鑑別力」；`finish` 的此關卡在 Step 0（migrate overflow tickets）之前，未凍結不產生 migrate 副作用。修復 0.2.0 剛啟用即實測 `check` 恆判可發布（scope_blocker 只在凍結後才存在，未凍結時 blocker 恆 0 對判定無鑑別力）
**Last Updated**: 2026-09-23

**Version**: 2.3.0 - finish 收尾提交改以「執行前後 git status 差集」定 staged 範圍（過濾 docs/ 與 CHANGELOG.md），取代舊版寫死清單 `git add docs/todolist.yaml CHANGELOG.md`——寫死清單在 Step 0 前移產生 ticket rename 等副作用時必然落後；Mark Version Completed / Activate Next Version 之後新增第二次收尾提交涵蓋其變更；finish 流程結尾加入 exit 前殘留守衛，工作區有非本次產生的殘留即列清單並以非 0 退出（不自動 add）
**Last Updated**: 2026-09-23

**Version**: 2.2.0 - 改寫發版判準：pending Ticket 不再以「池清空」為門檻，改為帶 scope_blocker（依賴 ticket skill 的版本範圍凍結硬閘門欄位）者阻擋、其餘列為前移清單不阻擋；新增 `finish` 子命令，成功前移全部清單後接續既有 `release` 流程；目標版本未在 todolist.yaml 登記時整批阻擋且不自動登記
**Last Updated**: 2026-09-23

**Version**: 2.1.0 - 使用流程檢查清單新增「三分流語意分類人工抽查」勾選項，銜接 `pm-quality-baseline.md` 規則 7 Action 層的落地要求（原 Action 指向此清單但清單無對應項，屬空落點；本次為同一次變更中補齊）
**Last Updated**: 2026-08-10

**Version**: 2.0.0 - 新增多專案類型支援文件（chrome-ext/flutter/go/php/python/npm/monorepo）、.version-release.yaml schema 文件化、自動偵測 fallback 說明
