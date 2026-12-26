# 自動載入層版本歷史

本檔收存 `.claude/rules/core/*.md` 與 `.claude/rules/README.md` 的檔尾版本歷史，含已移出 rules/core 的 5 檔（pm-role、agent-definition-standard、structured-content-generation、opinionated-default-design、skill-cli-sync-check，現位於 `.claude/pm-rules/`）。這些檔每回合注入 PM 與所有代理人的 context，版本歷史不是每回合需要的內容，依 `.claude/rules/README.md`〈自動載入預算原則〉移到按需讀取層；原檔檔尾只留一行 Last Updated 與目前版號。

**更新方式**：修改上述任一檔時，原檔檔尾只更新那一行的日期與版號，變更說明寫在本檔對應章節的最上方（新的在上）。

---

## .claude/pm-rules/agent-definition-standard.md

2026-12-04 自 `.claude/rules/core/` 移至 `.claude/pm-rules/`，不再自動載入。

**Last Updated**: 2026-10-14 | **Version**: 1.8.0 — 補一行收尾界線速查：worktree 隔離派發時 complete 由 PM 於合併後執行，路由 details〈隔離派發的收尾界線〉（用戶裁決，2026-10-14）。
**Last Updated**: 2026-08-23 | **Version**: 1.7.0 — 跨 ticket 物件操作禁令一行速查補邊界：建立自身衍生票不在禁止範圍，撰寫禁令時須明寫（否則「包括 ... 等」會被讀成禁止建票）。完整論證與三明示在 references 詳細版同名小節。
**Version**: 1.6.0 — 觸發表補內容規範路由（結構權威與內容權威互通，W8 multi-round-review R3）。**Version**: 1.5.0 — 主文 substance 外移至 `.claude/references/agent-definition-standard-details.md`，本檔保留速查 stub。**Source**: 派發越界根因 A + PC-110。

---

## .claude/rules/core/ai-communication-rules.md

**Last Updated**: 2026-06-12 | **Version**: 2.0.0 — token 收斂：五原則保留；規則 1-4 濃縮為速查表（完整對照表見 writing-prompts.md）；規則 5 主文已在 power-asymmetry-rules.md，stub 刪重複僅留摘要 + 觸發指引 + 不可覆蓋授權邊界；規則 6 Why/Consequence/hotpath 外移新建 `references/estimation-driven-decision-rules.md`。歷史 1.0–1.5.x 版見 git log。

---

## .claude/rules/core/bash-tool-usage-rules.md

**Last Updated**: 2026-12-26 | **Version**: 3.21.0 — 規則一速查列補子代理人的適用方式：cd 只在同一次 Bash 呼叫內有效，`cd X && 命令` 不擋，整個呼叫只有 cd 時仍擋下。仍擋下的其餘情形見 details 規則一〈子代理人的 cd〉。
**Last Updated**: 2026-12-25 | **Version**: 3.20.0 — 規則三速查列與統一檢查清單改為允許 `git commit && git push`；commit 接 push 不得用分號或換行，由 `bare-commit-guard-hook.py` 擋下；其餘 commit、merge、rebase、push 之間仍禁串接。理由與殘留範圍見 details.md〈commit 接 push：`&&` 可以，分號與換行不行〉（用戶裁定，2026-12-24）。
**Last Updated**: 2026-12-04 | **Version**: 3.18.0 — 自動載入預算收斂：規則七速查列的收尾細節（衝突合併、cherry-pick／revert／rebase 進行中、兩段式合併）、三段規則七邊界引言、統一檢查清單的 5 條規則七情境項，逐字移到 `bash-tool-usage-details.md`〈規則七速查：邊界與收尾〉；本檔改留禁令、正確替代、一段摘要引言與一條合併檢查項。自動載入集合 46.9k → 44.9k。

**Last Updated**: 2026-12-04 | **Version**: 3.17.0 — 規則二速查與統一檢查清單的 grep 白名單改為不分大小寫 `grep -i 'warning\|error\|traceback'`：原白名單 `WARNING\|Error\|Traceback` 比對不到 argparse 的小寫 `error:` 前綴。details 規則二另補兩段 zsh 差異（`pipestatus` 取代 `PIPESTATUS`；`path`、`status` 等特殊變數不可作迴圈變數），兩段只放 details，不加列到本檔。
**Last Updated**: 2026-11-20 | **Version**: 3.16.0 — 規則三速查列補「同一 worktree 的 git 寫入依序發出，不在同一回應並行」：獨立 Bash 呼叫在同一回應並行發出時同時執行，仍競爭同一 index（批次合併實測 4 個並行 merge 中 1 個 `Unable to write index`）。統一檢查清單新增一列，含撞上後的三項檢查。變體與處置見 IMP-046〈變體：同一回應並行發出多個 git 寫入〉。
**Last Updated**: 2026-11-19 | **Version**: 3.15.1 — 規則一速查與統一檢查清單的 cd 還原目標由「專案根」改為「作用根」（目前所在 checkout 的根；在 worktree 內是該 worktree 的根，`cd <主 checkout 根>` 會被 bash-edit-guard 擋下），對齊守衛自 2026-11 起以作用根判定還原的行為。對照表見 details.md 規則一〈方法 3〉。
**Last Updated**: 2026-11-10 | **Version**: 3.15.0 — 規則一的 uv 寫法依用途分兩條：skill CLI 與路徑引數相對呼叫者的命令用 `uv run --project`（不改子行程 cwd；`--directory` 會讓相對路徑與專案根目錄以 path 解析，外觀同測試紅燈，tarrragon/claude#24）；跑該目錄自己的測試套件用 `uv --directory`（pytest 從 cwd 收集，`--project` 收集到 0 個）。統一檢查清單同步。實測見 details.md 規則一〈方法 2〉。
**Last Updated**: 2026-10-14 | **Version**: 3.14.0 — 規則七把「進行中操作的裸 commit」擴及 cherry-pick、revert、rebase：存在 CHERRY_PICK_HEAD、REVERT_HEAD 或 rebase 衝突停下時守衛拒絕裸 commit，收尾改用對應的 `--continue`；`rebase -i` 的 edit 停下只提醒。統一檢查清單新增一列，相關文件的守衛描述同步。機制與實測見 details.md「進行中操作的裸 commit 收尾」。
**Last Updated**: 2026-10-12 | **Version**: 3.13.0 — 規則七衝突合併收尾改為 `GIT_EDITOR=true git merge --continue`（對齊守衛：MERGE_HEAD 存在時拒絕裸 commit），新增兩段式合併禁令（共用 checkout 合併一步完成、不留跨呼叫 MERGE_HEAD）；統一檢查清單同步改列並新增一列；`Unable to write index` 處置路由 `PC-169`／`IMP-V1-005`，守衛具名 `bare-commit-guard-hook.py`。機制見 details.md。
**Last Updated**: 2026-10-07 | **Version**: 3.12.1 — 規則一速查表與統一檢查清單的 uv 旗標由不存在的 `-d` 短旗標改為 `--directory`（uv 0.8.13 實測 `unexpected argument '-d' found`，詳 details.md 規則一）。
**Last Updated**: 2026-09-09 | **Version**: 3.12.0 — 統一檢查清單的過濾方向條目**拆為唯讀與寫入兩列**（淨增一列）：既有條目射程收窄為「唯讀查驗」，另立一列給寫入類 CLI——判成敗讀 exit code（`out=$(...); rc=$?`），不讀輸出外觀。拆分而非併排的理由：既有條目開的藥是輸出形狀（改截法），要求讀者在當下判斷「這次輸出是什麼結構」，判斷留在迴路內就會偶爾失敗；同一命令同一機制已四次發生，其中一次在該條目已位於執行者自動載入 context 的情況下仍失敗，第四條「記得換個方式看輸出」擋不住第五次。`rc` 是整數固定值，把讀者的判斷整個移出迴路。完整論證、實測重現與 `tool-output-trust` 規則 3 寫入側缺口見 details.md「事實修正」與「Action 第 0 項」兩節。速查表未動。
**Last Updated**: 2026-09-08 | **Version**: 3.11.0 — 規則七「版本邊界（過期 index 快照）」邊界段補一句交叉引用：隔離索引 CAS 路徑不僅有同型風險、且會主動製造它（CAS 推進 HEAD 後，共用 index 中重疊的既有 entry 全部過期）；防線分別是配方步驟內的基準釘選（`$OLD_HEAD` 變數，禁用 `HEAD` 符號）與配方收尾的過期 entry 清理，完整條文見 details.md「隔離索引 CAS 的時間維度要件」。
**Last Updated**: 2026-09-08 | **Version**: 3.10.0 — 規則七高衝突路徑加強做法段改寫為「規則七與代理人票務提交的預設關係」：代理人票務提交場景改以 `ticket track commit`（隔離索引）為預設，規則七三步降為其 fallback；手動／無票務 CLI 之高衝突路徑仍以規則七三步或隔離索引 CAS 為並列加強選項，不受影響。呼應副本漂移收斂評估後的裁決，與 `parallel-dispatch.md`／`agent-dispatch-template.md`／ticket skill〈track commit 子命令〉措辭一致；字數同步減少。
**Last Updated**: 2026-09-04 | **Version**: 3.9.0 — 規則二「截斷方向」條款泛化為「輸出過濾方向」：`tail` 截斷只是選擇性過濾的一種，grep 白名單／`grep -v` 同樣更容易濾掉警告行，與輸出長度無關（實測第二、三實例：3 行輸出中 `tail -2` 正好切掉第 1 行 `[Error]`）；速查表與統一檢查清單同步改寫，grep 白名單須含 `WARNING\|Error\|Traceback`。完整第二、三實例最小重現見 details.md「規則二詳細」新增小節。
**Last Updated**: 2026-09-02 | **Version**: 3.8.0 — 規則二新增「截斷方向」條款：CLI 參數驗證錯誤（argparse 等）error 前綴在頭、回吐內容在尾，單取 `tail` 會截掉唯一判別依據使失敗與成功回音同形（最小重現：argparse `unrecognized arguments` 錯誤在 `tail -20` 下完全不可見）；不確定輸出屬性時改用 `head` 或 `head`+`tail` 兩段皆取。速查表與統一檢查清單同步新增。完整重現數據見 details.md「規則二詳細」新增小節。
**Last Updated**: 2026-08-28 | **Version**: 3.7.0 — 規則七涵蓋範圍擴充至衝突合併的收尾提交：`git merge` 衝突後以 `git add -A` / `git add .` / `git commit -a` 收尾會把工作區內與本次合併無關的未暫存編輯寫進 merge commit，既有四項 pathspec 禁令對此路徑全數無效（實測命中 merge commit `89c57a1c9`）。速查表第七列標題與條文同步擴充，統一檢查清單新增一列；正確替代與既有條文一致（精確 add + 核對 + 裸 commit）。完整實證、處置表與 `PC-BAL-008` 歸屬判定見 details.md「規則七詳細」新增小節。**不改變既有四項禁令**。
**Version**: 3.6.0 — 規則七後新增第三則邊界說明「版本邊界（過期 index 快照）」：核對步驟驗證 index 含哪些檔案、不驗證 entry 有多新，`git add` 後 HEAD 由他方前進（隔離索引 CAS 提交 / merge / rebase / pull）即使雙方皆未違反規則七也會產生過期 entry，裸 commit 回滾檔案內容且 `git log` 外觀正常；條文含偵測法（`git show :<path>` vs `git show HEAD:<path>`，難判斷時加 working tree 構成三平面）與處置（`git restore --staged` 後重新 add）。統一檢查清單同步新增一列，相關文件補 `bare-commit-guard-hook.py` 涵蓋邊界。完整機制與最小重現外移 details.md「規則七詳細」新增小節。
**Version**: 3.5.0 — 新增規則八「CJK 聚合統計加 LC_ALL=C」：`sort`/`uniq` 依 locale collation 比較，系統預設 locale 下會把位元組相異的中文字串靜默合併計數（無警告、總數守恆、唯分組錯誤），管線加 `LC_ALL=C` 或改用 `grep -cF` byte-exact 計數；完整最小重現與案例外移 `references/bash-tool-usage-details.md` 規則八詳細，並新增 `IMP-BAL-013` error-pattern。速查表更名為「八規則一行速查」，統一檢查清單同步新增一列。
**Version**: 3.4.0 — 規則七後新增一則邊界說明：核對步驟（`git diff --cached --name-only`）粒度為檔案層級，對同檔案內他人未 stage 的 hunk 無鑑別力（`git add` 最小單位即檔案），並給 append-only 共用檔（如 `topic-assignments.txt`）處置建議（`git add --patch` 或單一方提交）；不改變規則七既有禁止事項。統一檢查清單同步新增一列。完整機制路由至 details.md「規則七詳細」新增小節。
**Version**: 3.3.0 — 規則七後補一則「隔離索引 CAS」加強做法（GIT_INDEX_FILE + read-tree/write-tree/commit-tree/update-ref，並列選項非取代），供高頻/高衝突路徑使用；完整配方外移 details.md
**Version**: 3.2.0 — 新增規則七「禁 pathspec / `--only` / `-o` 提交丟棄 index」：`git commit -- <path>` 與 `--only`/`-o` 語意相同，皆以 working tree 全文取代既有 index 建 commit，並行環境下會吸入他人未 stage 的編輯；`--include`/`-i` 不丟棄 index 但會連同他人已 staged 內容一併送出。條文含正確替代（精確 `git add` + `git diff --cached --name-only` 核對 + 裸 `git commit`）；六規則速查表與檢查清單同步擴充為七規則。**Version**: 3.1.0 — 規則三因果修正：index.lock 競爭不限寫入串接，唯讀 git 命令 refresh index stat cache 時亦會短暫觸發（issue-34 實證：30 次併發 add 命中 1 次），移除「add 不觸發 Hook」的失準表述；checklist 遇 index.lock 改為預設短暫重試而非逕判串接違規。**Version**: 3.0.0 — token 收斂：六規則濃縮為一行速查表 + 統一檢查清單，各規則速查表 / Why / Consequence / 論證外移 `references/bash-tool-usage-details.md`。歷史 2.0–2.3 版見 git log。**Source**: IMP-008、IMP-009、IMP-046、index.lock 競爭、PC-087、PC-166、issue-34

---

## .claude/rules/core/cognitive-load.md

**Last Updated**: 2026-05-14 | **Version**: 2.0.0 — 半化：§3b 派發前閾值 + §監測校準框架移至 `.claude/references/cognitive-load-execution-details.md`，本檔保留量化標準 + 速查 stub + 自我檢查清單 + 五原則

---

## .claude/rules/core/decision-trigger-binding.md

**Last Updated**: 2026-09-16 | **Version**: 1.7.0 — 規則 2 加射程一行 + 路由至新增的規則 2.6（協作射程：被操作 repo 無本框架 ticket 系統時，通過閘門 G1–G5 的盤點工作項表編號為合法 trigger，閘門任一道不通過即回到原條文）。自動載入層只加此一行，閘門全文、指涉穩定與狀態權威切換表、`quality-baseline.md` 規則 5 終態對應皆在 details。**Version**: 1.6.0 — 規則 2 加邊界一行 + 路由至新增的規則 2.5（`.claude/` 框架檔案內的條件式操作規範不綁 ticket ID；自指維護閾值另須指名偵測承擔者且粒度相符），解消與 `reference-stability-rules.md` 規則 8 的衝突；速查表與檢查清單各增一列。**Version**: 1.5.0 — 主文 substance 外移至 `.claude/references/decision-trigger-binding-details.md`，本檔保留速查 stub。**Source**: PC-093 / PC-146。

---

## .claude/rules/core/document-format-rules.md

**Last Updated**: 2026-10-31
**Version**: 1.9.0 - 「引用穩定性規則（按需讀取）」的規則 7 路由句補一句速查：規格內文允許出處型票號括號，判準為拿掉括號後條文是否完整，不完整屬依賴型仍禁止
**Version**: 1.8.0 - 「引用穩定性規則（按需讀取）」補一段路由至規則 11（行號不作為引用定位符），檢查清單新增對應一列；路由段含唯一性與穩定性兩個獨立判準與三類例外的速查
**Version**: 1.7.0 - 「引用穩定性規則（按需讀取）」補一段路由至規則 10（可變計數不實例化），檢查清單新增對應一列
**Version**: 1.6.1 - 三視角審查後修正：佔位符統一為角括號（與權威層一致）、路由句補「（強制）」後綴（逐字對應慣例）、定義句術語對齊權威層（偵測→觀測）、範例欄加註規則 8 不實例化
**Version**: 1.6.0 - 規則 5 新增實驗器材命名列 + 完整條款路由（自動載入層維持速查形態，條款主文在 pm-rules/parallel-dispatch.md）
**Version**: 1.5.0 - 規則 7-8 移至 `.claude/references/reference-stability-rules.md` 按需讀取

---

## .claude/rules/core/document-writing-style.md

**Last Updated**: 2026-09-08 | **Version**: 1.6.0 — 讓號並補記本地變更：撰寫前檢查清單補「集合大小是否寫成數字」一問，路由至 `reference-stability-rules.md` 規則 10（可變計數不實例化）。該項原標 1.5.0，與上游同日獨立標記的 1.5.0 撞號；兩項條款皆在檢查清單中並存，本地這一項讓號至本版。
**Last Updated**: 2026-09-08 | **Version**: 1.5.0 — 撰寫前檢查清單隱含詞條款補邊界子句：誠實標示機制的機率性或作為術語成分時合規，違規限作者以隱含詞迴避判斷（源自一次跨 session 異源交換掃描寫明的約定）。
**Version**: 1.4.0 — 新增「載入層邊界」：三明示僅適用按需層，自動載入層形態為禁令 + 路由（防止自動載入層因逐條三明示化而 token 膨脹復發）。**Source**: PC-066。

---

## .claude/rules/core/language-constraints.md

**Last Updated**: 2026-09-08
**Version**: 1.5.0 - 規則 2「優化」豁免範圍收斂為 TDD phase 名／關鍵字枚舉表等帶 exempt marker 之處，散文設計權衡句不豁免；新增規則 2 邊界一行：zhtw cross_strait／confusable 命中若與框架既有用語一致，判定專案 canonical、不列違規（含 strict error 級）（源自一次跨 session 異源交換掃描寫明的約定）。
**Version**: 1.4.0 - 規則 5 改寫：移除 OpenCC 動態過濾要求（查證發現規則與 hook 實作脫節，PC-131 實證 30% 偏差否定其作為驗證手段），改為描述實際運作機制（frozenset 靜態清單 + CONFUSABLE_PAIRS 對照表 + 啟動時 self-check 交叉驗證）；核心主張「禁止僅依人工判斷維護字元集子集清單」不變
**Version**: 1.3.0 - 新增規則 5「字元集子集清單必須動態驗證」（PC-074 升級至自動載入層級）

---

## .claude/rules/core/observability-rules.md

**Last Updated**: 2026-09-08
**Version**: 1.2.0 - 規則 1 補一行路由至〈Port 回饋契約〉：日誌能記到什麼取決於回饋點是否已在設計期定義，回饋點不是日誌事後補得回來的（`DOC-GPD-002` 單向累積形態的反向路由補完之一）
**Version**: 1.1.0 - 新增規則 5「平台互動程式碼必須自帶日誌」（三輪盲飛教訓）

---

## .claude/pm-rules/opinionated-default-design.md

2026-12-04 自 `.claude/rules/core/` 移至 `.claude/pm-rules/`，不再自動載入。

**Last Updated**: 2026-06-25 | **Version**: 1.0.0 — 初始建立。**Source**: 版本錯置事件復盤；blog repo: `content/work-log/tool_default_behavior_shapes_user_habit.md`

---

## .claude/pm-rules/pm-role.md

2026-12-04 自 `.claude/rules/core/` 移至 `.claude/pm-rules/`，不再自動載入。

**Last Updated**: 2026-12-24 | **Version**: 5.2.0 — PM 可寫路徑加入專案外的 session 暫存區（scratchpad）並自禁止清單移除；禁止清單限定為專案內的 `test/`、`lib/`、`*.dart`。

**Last Updated**: 2026-12-04 | **Version**: 5.1.0 — 情境觸發路由加一列：收到主控派工、本 session 是一條線 → `pm-rules/parallel-dispatch.md`〈分線時線的義務（強制）〉

**Last Updated**: 2026-08-17 | **Version**: 5.0.0 — 主文 substance 外移至 `.claude/references/pm-role-details.md`，本檔收斂為速查 stub（角色辨識 + 核心禁令表 + 行為循環速查 + 情境路由 + 檢查清單）。外移依 `references/auto-load-stub-conventions.md` SOP，hook 錨點已驗證無章節級依賴。**Version**: 4.6.0 — 新增「實機驗證屬 PM 職責」條款（用戶裁示）。歷史 4.0–4.5.x 版見 git log。**Source**: PC-045 / PC-064 / PC-076 / PC-162。

---

## .claude/rules/core/quality-baseline.md

**Last Updated**: 2026-11-20 | **Version**: 4.3.0 — 規則 1 合併時點由「合併 main 前全套件全綠」改為「受影響的測試子集全綠，選擇失敗、套件暫停中或定期全套件停用時改跑全套件」，全套件移到 main 上定期執行（紅燈二分定位並暫停受影響套件的合併，直到修正或 revert 後重跑全綠）。理由：全套件閘門服務率低於多線到達率，佇列無法收斂；子集的漏抓由定期全套件兜底。來源：用戶裁定（2026-11-18 方案 3；2026-11-20 觸發條件、紅燈處置、計數基準）。
**Last Updated**: 2026-11-13 | **Version**: 4.2.0 — 規則 4 補「進程級失敗不吞成 exit 0」一段：import 期、直譯器啟動的失敗由 runtime 記錄、框架讀取端轉告模型，hook 不得攔截成 exit 0；各層負責者路由 hook-system-operations〈輸出規範〉（該節同版改寫，兩處對 hook 異常輸出管道的要求改為一致）。依據：2026-11 runtime 實測。
**Last Updated**: 2026-11-12 | **Version**: 4.1.1 — 規則 5 強制層註記對齊 checker 現行判定：適用 ANA 與 DOC；規劃數不計落地確認區段；落地數另計回指本票的票；部分落地亦阻擋 complete。
**Last Updated**: 2026-11-11 | **Version**: 4.1.0 — 規則 5 ANA spawn 情境表第一列加版本維度：本版範圍的落地用 `--parent`，依〈兩期〉排入後續版本的落地在目標版本以 `--source-ticket` 建根票；complete 時點、先登記與放棄回寫路由 ticket-lifecycle〈ANA Ticket 落地下游血緣選擇〉。來源：用戶裁定（2026-11-09）。
**Last Updated**: 2026-11-09 | **Version**: 4.0.0 — 版本兩期與驗收三項固定檢查：規則 2 補「Phase 4 的發現不退件」；規則 3 由「不可延後處理」改為規劃期當期修、執行期立即建票排後續維護版本（讓本版跑不起來者除外）；規則 5 補「建票不等於本版處理」，優先級對應限規劃期；底線總結表同步。主文路由 version-progression〈兩期〉與 verification-framework〈驗收三項固定檢查〉。來源：用戶裁定（2026-11-09）。
**Last Updated**: 2026-10-15 | **Version**: 3.10.0 — 規則 1 禁令句拆為兩時點：本機提交前該票相關測試檔全綠、合併 main 前全套件全綠（合併閘門執行並讀結束碼），路由 worktree SKILL〈合併前全套件〉；不展開論證，細節在 verification-framework〈合併前全綠與實機驗證票〉。
**Last Updated**: 2026-10-15 | **Version**: 3.9.0 — 規則 4 補「提醒類輸出須宣告受眾」一段：受眾含模型時走 additionalContext 或 exit 2，exit 0 加 stderr 對模型不可見（實測 2026-10）；可見性對照表放 hook-architect-technical-reference，案例見 IMP-GPD-004。
**Last Updated**: 2026-09-30 | **Version**: 3.8.0 — 規則 5 ANA spawn 情境表第一列對齊 PC-091：ANA 結論要求的落地改 `--parent`（children），`--source-ticket` 限分析中發現、結論未要求的獨立工作；後果與 `--force` 條件路由 ticket-lifecycle。
**Version**: 3.7.0 — 規則 5 補一行射程註記（不展開三明示，僅路由）：「建立 Ticket」以發現的收件方裝有本框架 ticket 系統為前提，協作或接手他人專案時合法載體改為通過閘門的盤點工作項表，三種終態對應與強制層零改動接法見 `.claude/references/decision-trigger-binding-details.md` 規則 2.6。
**Version**: 3.6.0 — 規則 5 補一行接縫註記（不展開三明示，僅路由）：優先級對應表「高→當前版本（IMP Ticket）」應讀作「高＝本版處理」，票型由證據狀態決定而非優先級，判準主文見 `.claude/skills/framework-issue/references/escalation-flow.md`〈修法時點分離：發現票何時能寫定修法〉（發現時點與修法定案時點分離，來源用戶裁示）。
**Version**: 3.5.0 — 規則 5「ANA Solution 內 spawn 規劃」情境表對齊強制層：原第 3 列「由無 create 權限代理人執行 → complete 後 PM 補建」與同節引言句（complete 前）時點相反，且該類別經全量盤點無實例（無任何 agent 定義禁止建票），刪除後改列「工具清單不含 Bash」此一實際受限條件。新增 spawn request 通道列（先登記、complete 前 resolve 為終態，pending 不算落地）；豁免列改為逐項宣告。強制層註記補「保證方為執行者」與新的落地數計算式，PM 事後驗收降為冗餘檢查。
**Version**: 3.4.0 — 新增「第一原則：誤差預算」章節於核心價值之前：生成式產出逼近正確、品質機制為已定價成本、禁道歉自責敘事、檢討唯二目標（降低復核成本／提高逼近精度）。規則 1、2、4、6 定位為其直接實例化（3、5 屬時序／完整性，經 Layer 2 審查收窄）。用戶裁示定為框架基本原則，隨 .claude/ sync 擴散至所有 consumer 專案。
**Version**: 3.3.0 — 規則 5 補一行框架問題分流路由，指向 `framework-issue/SKILL.md`「框架問題升級流程」章節（僅路由不展開，自動載入預算原則）。
**Version**: 3.2.0 — 規則 6 落地通道由「memory feedback 雙通道」改為捕獲時分流（框架相關進 error-patterns／規則／方法論／references；專案相關進 docs／CLAUDE.md；兩者皆非不記錄）；教訓落地載體由「ANA + memory」改為「ANA + error-pattern」。memory 不再列為合法目的地，判準權威來源見 `pm-quality-baseline.md` 規則 7。
**Version**: 3.1.0 — 品質檢查清單鏡像項「寫 feedback memory 四問升級檢查」更新為「捕獲時分流判準」（pm-quality-baseline 規則 7 語意前移的鏡像同步，該規則明文要求）。
**Version**: 3.0.0 — token 收斂：規則 1 兩個邊界段保留主張句 + PC 路由（事件鏈敘事移至 PC-165/168）；規則 4 IMP-013 except 要求濃縮保留；規則 5 ANA spawn 章濃縮為情境動作表 + 路由 ticket-body-schema/acceptance-gate-hook。規則編號與名稱不變（hooks 引用錨點）。歷史 2.0–2.5.x 版見 git log。

---

## .claude/rules/core/quality-common.md

**Last Updated**: 2026-04-19 | **Version**: 2.1.0 - 1.6 註解標準索引補列「業務情境聚焦」與「抽象層級貼合」兩條款（substance 在 references/quality-common.md §1.6 與 methodologies/comment-writing-methodology.md）

**Version**: 2.0.0 - 完全外移至 references/

---

## .claude/pm-rules/skill-cli-sync-check.md

2026-12-04 自 `.claude/rules/core/` 移至 `.claude/pm-rules/`，不再自動載入。

**Last Updated**: 2026-12-04 | **Version**: 3.1.0 — 「何時讀完整規則」加一列：規則或 SKILL 條文的行為改動須回查 hook（完整規則〈規則 5〉）

**Last Updated**: 2026-08-04 | **Version**: 3.0.0 — 泛化涵蓋範圍由 ticket 單一 skill 擴至 7 個具 CLI 入口點的 skill（改名 + hook 搬遷至 `.claude/hooks/`）
**Version**: 2.0.0 — 主文外移至 references/，本檔保留路由 stub

---

## .claude/pm-rules/structured-content-generation.md

2026-12-04 自 `.claude/rules/core/` 移至 `.claude/pm-rules/`，不再自動載入。

**Last Updated**: 2026-07-05 | **Version**: 1.0.0 — 初始建立。**Source**: multi_view_status 格式錯誤案例 + opinionated-default-design 原則。

---

## .claude/rules/core/test-assertion-design-rules.md

**Last Updated**: 2026-12-25
**Version**: 3.3.0 — 規則 E2 的 Action 之後加一行、檢查清單 E2 項補半句：阻擋閘門另須含讀不到與查詢失敗的輸入，樣式比對的守衛另須含變體輸入；論證與失敗出口盤點在 details 檔〈規則 E2 的必測輸入〉。
**Last Updated**: 2026-09-10
**Version**: 3.2.1 — Layer 2 審查追修：E1 實例與延伸路由列原記測試函式名與 consumer 分域 error-pattern 編號，本檔隨 sync 擴散而該類識別符在他 consumer 不可解析（規則 8「尚未到達共用通道」列），已改為自足敘述；範圍指涉「D1～D5」改「D 系列」（規則 10，增列即失效）。
**Version**: 3.2.0 — 新增「鑑別力規則（跨語言，E 系列）」：E1 明示旗標必須有對照測試（同批各跑傳與不傳、斷言產物不同）、E2 守衛的測試必須含正向對照輸入（已知該紅的輸入 + 斷言其為紅），各附一個已發生實例；章首明寫與 D 系列的軸差異（前者治斷言受程式以外因素干擾，後者治斷言對目標功能無鑑別力，兩軸各自檢查）。延伸路由與檢查清單同步各增列。**Source**: 同型實例的歸納——明示的意圖與明示的失敗，在可觀測面與預設或成功不可區分；該批實例無一靠自身測試被發現。
**Version**: 3.1.0 — 新增規則 D5：外部 API 測資禁止虛構預期值（PC-APP-008 實證，ISBN 標籤虛構致錯誤結論）。歷史 3.0 版見 git log。

---

## .claude/rules/core/tool-discovery.md

**Last Updated**: 2026-04-16
**Version**: 1.1.0 — 瘦身執行層到 search-tools-guide skill

---

## .claude/rules/core/tool-output-trust-rules.md

**Last Updated**: 2026-09-01 | **Version**: 1.9.0 — 規則 5 新增「延伸：世界平面本身有瞬時與持久之分」小節（git 歷史為持久、工作區狀態為瞬時，補交叉驗證 Action），完整論證與三次實例外移至新建 `references/tool-output-trust-details.md`；新增「檢查清單」章節（本檔原無此章節，依 sibling rules/core 檔案慣例新增）。**Version**: 1.8.0 — 衍生情境補一句：harness 層行為指令與框架正本衝突時以正本為準，記錄於 ticket NeedsContext，唯讀不受限。**Version**: 1.7.0 — 依 Layer 2 審查（basil-writing-critic）修正：「衍生情境（第三例）」標題改語意標題「衍生情境：prompt 與正本衝突」（原位置編號命名於規則重排時語意 silent 錯位）；邊界段補一句對應來源（原逐一列規則 1-4/5/6 出處獨缺此條）。**Version**: 1.6.0 — 規則 6 後補一行「衍生情境（第三例）」：prompt 與 ticket/框架正本衝突比照規則 5-6 不自行選邊，停手上報 NeedsContext；論證主文置於 `agent-dispatch-template.md`「骨架（權威版）」，本檔僅速查路由，不展開三明示。**Version**: 1.5.0 — 邊界段補一行路由指向 `PC-076`（前 session 遺留）與 `PC-078`（並行 session 活躍），兩者與規則 5 觸發訊號同形但處理路徑不重疊；不展開論證，維持自動載入層速查形態。歷史 1.0–1.4 版見 git log。**Source**: confabulation 根因 ANA（四視角整合）；PC-166；PC-BAL-001；用戶裁示（2026-08-18 經平行 session 轉達，本次 ANA 複核落地）。

---

## .claude/rules/core/tool-selection.md

**Last Updated**: 2026-12-25
**Version**: 1.5.0 — 規則 1〈受管路徑維持 Edit / Write〉補一句：以 Bash 寫 `docs/**` 等受管文件，代理人由守衛擋下，主線程只警告（用戶同意，2026-12-24）。
**Version**: 1.4.0 — 規則 1 依實驗結果放寬：subagent 寫 checkout 外與非受管路徑可用 Bash，附三項寫法條件；受管路徑維持 Edit／Write，理由為守衛覆蓋。規則 2 維持非專案來源拒絕禁 Bash，補 PM 接到拒絕回報後交用戶裁定、不自行補 where.files 代改（來源：用戶裁定 2026-11-24、25；實驗依據在 details）
**Version**: 1.3.0 — 規則 2 新增例外列：複合 Bash 命令被平台以「too complex to verify」拒絕時，可拆成原命令中的單一命令分次執行，禁改用 `python -c`／腳本檔隱藏實際操作，拆後仍拒即停手回報；判別準則補一句例外射程並路由新建的 `references/tool-selection-details.md`（來源：用戶裁決，2026-10-14）
**Version**: 1.2.0 — 規則 2 新增第三列：Edit/Write 被非專案來源（auto mode classifier、permissionMode、OS 權限）拒絕時停手回報，禁改用 Bash 內嵌腳本繞過；判別準則補一句「非專案來源拒絕的語意是不該做這件事，非選錯工具」（源自實測案例：代理人的 Edit 被 harness auto mode classifier 拒絕後誤以 Bash 內嵌腳本繞過完成修改）
**Version**: 1.1.0 — 規則 1 表格下補邊界一行：本規則優先於 harness 層改檔類指令，唯讀 Bash 不受限
**Version**: 1.0.0 — PC-112 三層防護的 framework rule 層落地（PM + subagent 通用），配合 hook 強制層形成雙層閉環

---

## .claude/rules/README.md

**Last Updated**: 2026-12-04
**Version**: 10.6.0 — 5 檔（pm-role、agent-definition-standard、structured-content-generation、opinionated-default-design、skill-cli-sync-check）自 core/ 移至 pm-rules/：`core/` 檔數 19 改 14，補 pm-rules 列與 5 檔讀取時機表。
**Last Updated**: 2026-06-12
**Version**: 10.5.0 — 職責分離導航補知識載體地圖路由（入口讀者原僅得二分法拿不到十載體地圖）；agents 列補內容邊界路由（W8 multi-round-review R3）
**Version**: 10.4.1 — references/ 列受眾修正為「PM 與代理人按需讀取」（PM 亦按需讀 references，原描述過窄）
**Version**: 10.4.0 — 預算原則補 stub 規範路由（`references/auto-load-stub-conventions.md`）
**Version**: 10.3.0 — 新增「自動載入預算原則」（core/ 僅放每回合行為禁令，情境性內容放 references/）；確認 `core/` 檔數 17 與實際一致
**Version**: 10.2.0 — 更正 `core/` 檔數（原「7 檔」stale，現 17 檔）（文件交叉引用稽核）
**Version**: 10.1.0 — 新增「環境管理原則」導航，指向 `references/plugin-management.md`（避免 plugin 誤裝膨脹 context）

---

**Last Updated**: 2026-12-04
**Version**: 1.0.0 — 初始建立：自 rules/core 與 rules/README.md 檔尾移入版本歷史
