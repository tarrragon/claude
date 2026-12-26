---
name: worktree
description: "Use this skill for managing git worktrees for Ticket-based development. Triggers include: creating a worktree for a new ticket, checking worktree status, viewing all worktrees, or any mention of /worktree, worktree management, feature branches, or setting up development environment."
argument-hint: "<subcommand> [args]"
allowed-tools: Bash, Read, Write, Edit
metadata:
  version: 1.13.3
---

# Worktree Management SKILL

統一 Git Worktree 管理工具 — 簡化並行開發流程。

## 核心功能

管理 git worktree，自動從 Ticket ID 推導分支名和路徑。支援多 Ticket 並行開發時的環境隔離。

---

## Agent isolation worktree（cc 自動建 worktree-agent-*）

> 完整行為說明（機制、base ref 陷阱、dart MCP 洩漏、ticket 狀態 root 分離、殭屍清理、EnterWorktree mid-session 切換）：`references/agent-isolation-worktree.md`（按需讀取）。本節僅速查表，逐項路由。

cc runtime 派發 `isolation: "worktree"` 的 subagent 時自動建立隔離 worktree（`.claude/worktrees/agent-XXXXXXXX`，分支 `worktree-agent-XXXXXXXX`，附 PID lock），與本 SKILL 的人工 `/worktree create` 為不同來源。目的是讓 subagent 檔案改動與主 repo 解耦，避免並行派發互相覆蓋。

| 議題 | 一行結論 | 詳見 references 節 |
|---|---|---|
| worktree base 落點 | base 取自 `origin/main`（非 local main HEAD），落後時建在 stale 基底；派發前先 push | 〈Base ref 與隔離邊界〉 |
| dart MCP 寫入洩漏 | daemon root 綁主 repo，worktree 內禁用 dart MCP 寫入工具，改 Bash `dart fix`/`dart format` 或 Edit | 〈Base ref 與隔離邊界〉 |
| ticket 狀態該寫哪 | ticket md 讀寫恆落主倉庫（刻意設計，非洩漏）；程式碼提交才走 worktree 分支，`ticket track commit` 需帶 `--worktree` | 〈ticket 狀態統一寫入主倉庫〉 |
| 殭屍累積 | cc 結束不自動 remove，累積佔磁碟；本專案有 SessionStart hook 自動 GC | 〈殭屍問題〉〈手動清理指令〉 |
| 與人工 /worktree create 的區別 | 路徑/分支/生命週期/清理機制皆不同，判別看路徑前綴（`.claude/worktrees/agent-` vs `../ccsession-`） | 〈與人工 /worktree create 的區別〉 |
| EnterWorktree mid-session 切換 | v2.1.157 起可中途切換 worktree；切換後須 `git branch --show-current` + `pwd` 查核再 commit/merge | 〈EnterWorktree mid-session 切換〉 |

**Action**：遇上述議題任一者，先查 references 對應節再處置，不要憑印象操作。

---

## worktree 不含的狀態（框架 issue 46）

> **核心概念**：git worktree 是**版本控制層**的隔離機制，只複製 git 追蹤的內容（已 commit 或已 staged 的檔案）。任何 `.gitignore` 排除、或執行期才產生的狀態，都不會隨 worktree 建立而出現在新的工作目錄中。適用於本 SKILL 的人工 `/worktree create` 與 cc runtime 自動建立的 agent isolation worktree 兩者。

### 三類典型非 git 狀態

| 類別 | 說明 | 典型症狀（未補齊時） |
|---|---|---|
| gitignore 排除的產物 | 建置或套件管理工具產生但被 `.gitignore` 排除的檔案或目錄 | 測試/建置找不到對應資源，錯誤訊息通常不直接指向「worktree 缺此目錄」這個根因 |
| 建置快取 | 編譯器/工具鏈的中介快取（非追蹤內容，重建耗時但非必要進 git） | 首次建置變慢，或依賴快取的步驟失敗 |
| 依賴目錄 | 套件管理器安裝的第三方依賴（通常 `.gitignore` 排除，體積大不適合進 git） | 依賴解析/引用失敗 |

**Why**：worktree 共享 git object store，但各自的 working directory 是獨立生成的——`.gitignore` 排除的內容從未進入 git object store，自然不會出現在任何新建立的 worktree 中，與 base 落後 main 幾個 commit 是完全不同的機制（見 `references/agent-isolation-worktree.md`〈Base ref 與隔離邊界〉：該節處理「git 追蹤內容落後多少」，本節處理「git 完全不追蹤的內容從未存在」）。

反方向同樣要注意：worktree 內的 gitignored 檔不會帶回主倉庫，且隨 worktree 一起刪除，見 `references/agent-isolation-worktree.md`〈gitignored 檔在合併與移除時的去留〉。

**Consequence**：未載明補齊方式時，代理人各自在 worktree 內摸索，成功與否取決於個別代理人是否碰巧試出正確命令，同一問題在不同代理人間重複發生而無人留下可複用記錄（框架 issue 46 症狀一實證：四個代理人三個撞牆且回報各異，有解法但不在任何文件或 prompt 中）。

**Action**：具體前置命令屬於 consumer 專案知識（依語言/框架/套件管理器而異），**本 SKILL 不列舉任何專案專屬命令字面**。consumer 專案應：

1. 在專案層文件（`CLAUDE.md` 對應章節或 `scripts/` 下的腳本）記錄本專案 worktree 建立後所需的前置命令
2. 派發需在 worktree 內執行測試/建置的 agent 時，在派發 prompt 引用該文件——見 `.claude/references/agent-dispatch-template.md`「環境前置欄位」

**例外：可自動補齊的 gitignore 排除產物**——當缺漏檔案內容為固定樣板（無機器相依內容，可用固定字串重建，非真正的本機產物）時，`worktree_manager.py` 的 `create` 子命令會直接寫入補齊，不需 agent 手動介入。目前涵蓋：macOS 平台的 `macos/Flutter/Flutter-Debug.xcconfig`、`Flutter-Release.xcconfig`（僅 `#include` 相對路徑，Flutter 官方樣板固定內容）。此類補齊僅在 worktree 內偵測到對應平台目錄（如 `macos/Flutter/`）時才動作，對不含該平台的專案為無操作（no-op），不違反上述「不列舉專案專屬命令」原則——此為程式碼層的 opinionated default，非文件字面列舉。CocoaPods（`Pods/` 目錄）因需網路且耗時，不自動執行 `pod install`，`create` 完成時僅輸出提示指令。

---

## 快速開始

### 建立 Worktree

```bash
/worktree create 1.0.0-W9-002.1
```

自動建立：
- 分支：`feat/<ticket-id>`
- Worktree：`../<project>-<ticket-id>`

建立完成後輸出 `cd` 指令，一鍵切換工作環境。

### 查看 Worktree 狀態

```bash
# 查看所有 worktree
/worktree status

# 查看特定 Ticket 的 worktree
/worktree status 1.0.0-W9-002.1
```

顯示：
- 路徑和分支
- 相對於 main 的 commit 領先/落後情況
- 未 commit 的變更數

---

## 子命令詳細說明

> 完整參數表、推導規則、成功範例與錯誤情境：`references/subcommands.md`（按需讀取）。本節保留於〈快速開始〉的最小指令示範已足夠日常使用；需要查特定參數或錯誤訊息時才讀該檔。

- `create`：建立 worktree，見 `references/subcommands.md`〈create — 建立 Worktree〉
- `status`：查看 worktree 狀態，見 `references/subcommands.md`〈status — 查看 Worktree 狀態〉
- `merge`：前置驗證後以隔離索引 CAS 直接完成合併（支援 `--branch <分支名>`、`--pre-acceptance <理由>`、`--message <合併訊息>`、`--ticket <票號>`；落後 base 僅提示）（不再輸出 `git merge` 指令）；含 `pre_merge_check` 合併前檢查掛點（簽名、時機、失敗語意、重試成本），見 `references/subcommands.md`〈merge — 以隔離索引 CAS 合併分支〉
- `cleanup`：三閘門安全清理。無參數為掃描模式；`<ticket-id>` 或 `--branch <分支名>`（擇一，後者用於 `worktree-agent-<id>`）為精確模式；`--force` 略過 Level 2／3 警告，Level 1 未 commit 不可繞過；`--merged` 批次清除全部可清的 worktree 與分支（先印將清除與略過理由、將清除者列出 `scratch/` 內檔名；全部成功或沒有可清者結束碼 0，任一移除失敗結束碼 1；與 `<ticket-id>`、`--branch`、`--force`、`--unlock`、`--if-removable` 互斥，違反時結束碼 2）；`<ticket-id> --if-removable` 可清就清，不可清印 `略過：<理由>` 且結束碼 0，沒有對應 worktree 時不輸出且結束碼 0，缺 `<ticket-id>` 結束碼 2；可清條件（掃描的「建議清理」、`--merged`、`--if-removable` 共用）為票 completed 或 closed、工作區乾淨、分支有自己的提交且已併入 main、無他人的鎖、無派發指向它、同票沒有回合未結束的派發、呼叫者不在其中、不是主 checkout，通過三閘門但不可清者在掃描中列於「需注意」且不給清理指令；刪分支撞到鎖檔時重試 3 次，已併入 main 的分支刪除失敗不建議 `-D`；git status 失敗（非零、逾時、找不到 git）時同樣擋下並印出原因；Level 2 在分支 tip 已在遠端 ref 上、或已併入本機 base 時通過，兩者皆否才警告；merge 前置的 working tree 檢查共用同一判定，status 失敗時同樣阻擋；移除逾時上限 300 秒（`WORKTREE_REMOVE_TIMEOUT_SECONDS`），實際耗時寫入 `worktree-merge.log`；移除失敗時僅在「status 全為 tracked 刪除且 HEAD 為 main 祖先」兩條件皆成立才以 `remove --force` 收尾並 prune，否則非 0 並列出不成立項；worktree 被鎖時停手回報鎖原因與 pid 存活，`--unlock` 明示才解鎖；例外是鎖的 pid 為呼叫者的祖先行程（派發方 session 自己持有），且分支已交回（有自己的提交並已併入 main），此時自動解鎖並印出判定；祖先持有但分支尚未交回時照舊停手，並註明代理人可能仍在執行；半刪 worktree（status 全為 tracked 刪除且 HEAD 為 main 祖先）重跑 cleanup 時 Level 1 放行並走收尾，有 untracked 或 modified 仍擋下；語意變更：`git branch -d` 失敗時 rc 由原本的 0 改為 1；worktree 移除後，macOS 上一併刪除 Xcode DerivedData 中 `info.plist` 的 `WorkspacePath` 位於該 worktree 內的目錄，並逐一印出路徑，其他 DerivedData 不動，刪除失敗只警告、不改 rc（`scripts/xcode_derived_data.py`）；實作在 `scripts/cleanup_command.py`，模組位置與測試替換規則見 `references/subcommands.md`〈cleanup — 模組位置〉

### 合併前全套件（merge 預設行為）

`merge` 預設先取得 heavy 名額（只改豁免清單內路徑者不取；免跑測試但含清單外路徑者照常排隊，取得名額後仍不跑套件），再於名額內執行 commit-tree、於合併 commit 的 detached worktree 快照內跑全套件、update-ref，update-ref 完成或中止後才釋放，檢查窗口不含排隊時間；快照內套件經 `run-with-timeout.py` 但以環境標記 `CLAUDE_SLOT_HELD_BY` 免重複取得名額；紅燈即不合併、列出失敗項、exit 1，快照無論成敗皆移除；移除用的 git 逾時或無法啟動時，寫 stderr 與 `worktree-merge.log`（`[合併閘門] WARNING：快照清理…`），閘門仍回報原本的結果，目錄最後仍在時另印「快照未移除：<路徑>」。實作在 `scripts/merge_gate.py`。

**快照內跑的是受影響子集，全套件改在 main 上定期跑**（標題沿用「全套件」以保留既有引用錨點）：

- **子集**：hooks、scripts、`skill:<名稱>` 三類 pytest 套件，只跑 `select_test_files` 選出的測試檔。選法是直接參照（匯入或字面提及改動檔，檔名不唯一時接受引號包住的父目錄名與檔名分別出現）加上沿匯入邊往上 2 層；遞移觸及的 conftest 不展開整個目錄。Flutter 與專案宣告套件照舊跑全套件。
- **退回全套件**：選擇函式拋例外、依賴缺席、逾時（120 秒）、回傳 None、子集為 0 檔（下一項的耦合測試檔除外），該套件在定期全套件的暫停名單內（含暫停狀態讀不到）、定期全套件中未判定或未執行，或定期全套件已停用，該套件改跑全套件。`worktree-merge.log` 每個套件記一行 `[合併前測試] 測試子集：套件 <名> 選中 N 檔` 或 `…退回全套件（<理由>）`。
- **耦合測試檔**：skill 套件與 scripts 只因匯入關係（`.claude/lib/` 改動、他 skill 的頂層模組改動）被加選而子集為 0 檔時，只跑該套件中直接匯入該模組（或 `lib`）的測試檔，日誌記 `選中 N 檔（子集 0 檔，改跑耦合測試檔）`。仍跑全套件的情形：套件自身有改動、hooks 套件、任一加選來源沒有耦合測試檔、`conftest.py` 或 tests 目錄的共用 helper 匯入該模組、掃描時有檔讀不到，以及上一項的其他條件。漏抓由定期全套件補償。
- **main 定期全套件**：從上次定期全套件完成時的 head 起算，累計 4 筆合併且 heavy 名額空閒時，在 main 上跑全套件；累計 8 筆時不論是否空閒都強制排入。以脫離 session 的子程序執行，合併不等它。狀態在 `.claude/logs/merge-gate-periodic.json`；標記為執行中但 pid 已死、已是別的程序、標記無法解析，或無法比對程序且超過 4 小時時，判為殘留並重跑。手動執行：`uv run --no-project --with pyyaml .claude/skills/worktree/scripts/merge_gate.py periodic-run|periodic-status --repo <主 checkout>`。
- **定期全套件的沿用**：每個套件比對綠燈紀錄的 commit 與本輪 head，差異不觸及該套件（與合併重試相同的判準，lib 不收窄）時不實跑，日誌記 `[定期全套件] 套件 <名>：沿用`。紀錄來源是定期全套件實跑的綠燈與合併閘門跑全套件的綠燈（子集、只檢查改動檔不算）。暫停中、未判定、未執行、不穩定的套件一律實跑。每 2 輪（`PERIODIC_FULL_RUN_EVERY`）強制全部實跑一次，狀態檔沒有輪次計數時當輪即強制。環境變動、間歇失敗、套件讀取了選擇規則看不到的檔案，要到強制輪才會被抓到。
- **定期全套件的分段與讓位**：hooks、scripts、`skill:ticket`、`skill:worktree` 依測試檔切成 4 段（`PERIODIC_SEGMENT_COUNTS`），每段各取一次名額，持有者命令為 `periodic-segment`；日誌記 `[定期全套件] 分段｜套件 <名>｜i/4｜N 檔`。每段啟動前有合併在排隊或持有名額時等待（日誌記「讓位給合併」），單段最多等 900 秒（`PERIODIC_YIELD_LIMIT_SECONDS`）即排入佇列，依先到先得必定輪到。排隊狀態讀不到時不讓位。段紅燈即停止後續段並整套重跑：整套紅才暫停與二分，整套綠記「不穩定」。整套執行（不分段）的情形：暫停中的套件、專案宣告取代的套件、pytest 收集規則有客製（`collect_ignore` 類 conftest、`norecursedirs`、`--ignore`）、目錄含符號連結。跨段的行程內狀態汙染抓不到；只含 `../lib/tests` 的段，失敗行的 node id 不含檔名（整套重跑的輸出有）。
- **紅燈處置**：在上次全綠以來的合併中二分定位，暫停受影響套件，寫 `worktree-merge.log` 與 stderr，通知所屬線與主控，不自動 revert。名額等待逾時（125，測試未執行）不算紅燈，不二分、不暫停；下一輪有結果前，觸及該套件的合併改跑全套件並印 WARNING（見 `references/subcommands.md`〈無輸出卡住與未判定〉）。暫停期間，觸及暫停套件的合併一律實跑該套件全套件，綠燈才放行（修正或 revert 由此合入），之後重跑全套件綠燈即解除。
- **停用開關**：`MERGE_GATE_PERIODIC=0` 停用定期全套件，只用於排除故障。停用期間合併閘門不跑子集，一律全套件，日誌理由寫「定期全套件停用」；補償控制不在時，閘門回到全套件，不留沒有全套件守著的區間。

**Why**：全套件閘門的服務率（每小時約 4 筆）低於多線並行的到達率（每小時約 8 筆），佇列無法收斂；子集在關鍵路徑上只剩約一至三成秒數。子集會漏抓行程內狀態汙染與 main 既有失敗，所以必須由定期全套件兜底，延遲上限由 8 筆決定（沿用造成的漏抓另以每 2 輪一次的強制全部實跑為上限）。**Action**：合併以子集綠燈為放行條件；main 被暫停的套件由所屬線修正或 revert，不以 `--skip-gate` 繞過。

`worktree merge` 不可再以 `run-with-timeout.py` 包裝。外層計時器從啟動就開始計，會把閘門內的排隊時間算進逾時，排得久就會被外層中止；merge 內部套件的逾時從取得名額後才起算。pre-test-hook 會擋下這種包裝，並附上不包裝的寫法。需要長時間等待時，依下列做法送閘。

**送閘做法（預期超過 600 秒的 merge）**：

- **用 Bash 工具的 `run_in_background: true`**，命令內把輸出寫檔並在末尾印出 rc，例如 `worktree merge <ticket-id> > <輸出檔> 2>&1; rc=$?; echo "rc=$rc" >> <輸出檔>; exit $rc`；任務通知的結束碼與輸出檔末行的 rc 相同，任一非 0 就是沒有合入；不從輸出外觀判斷。
- **禁止用 shell `&` 送閘**：Bash 呼叫結束後，shell `&` 的子行程被 reparent 至 pid 1 繼續跑，其 stdout 接到已關閉的工具管道，結果不可讀，呼叫方無從得知閘門是否仍在跑、是否通過。
- **禁止用 `TaskStop` 或 `kill -9` 中止閘門**：SIGKILL 不給閘門清理機會，detached 快照 worktree 與持有的 heavy 名額殘留。需要中止時送 SIGTERM（`kill <pid>`），讓閘門走既有清理路徑移除快照並釋放名額。
- **Why**：閘門的狀態（名額、快照）由閘門行程自己收尾；繞過 Bash 工具的背景機制或強殺行程，都會讓結果或殘留物脫離呼叫方可觀察的範圍。

| 改動範圍（相對當下 main） | 跑的套件 |
|---|---|
| `lib/`、`test/`、`integration_test/`、`macos/`、`docs/`、`assets/`（票檔與版本日誌除外）、`pubspec.*` 等，且合併快照根目錄有 `pubspec.yaml`（無則這些路徑視為範圍外，只印 WARNING） | Flutter：`flutter test`（快照有 `.fvmrc` 或 `.fvm/fvm_config.json` 時為 `fvm flutter test`） |
| `.claude/skills/<名稱>/`（該 skill 帶 `tests/`） | `skill:<名稱>`：有 `pyproject.toml` 跑 `uv --directory .claude/skills/<名稱> run pytest`；無則借 hooks 環境 `uv --directory .claude/hooks run pytest -p no:cacheprovider ../skills/<名稱>/tests` |
| `.claude/scripts/` | scripts pytest：`uv --directory .claude/scripts run pytest` |
| `.claude/lib/` | hooks pytest（其 testpaths 已含 `../lib/tests`）＋ scripts pytest ＋ 「帶 `tests/`、有 .py 匯入 `lib`，且提到被改模組、（遞移）匯入它、或提到其匯入者檔名」的 skill（掃描快照得出，不寫死清單）。改到子目錄內的檔、非 .py、`__init__.py`、已刪除的模組，或被其他 lib 檔提到的模組，或掃描時有檔讀不到、或定期全套件停用、有套件暫停中、暫停狀態讀不到時，匯入 `lib` 者全選；定期全套件的二分與解除暫停判定一律全選 |
| `.claude/hooks/`、無 `tests/` 的 skill、rules、settings.json 等其他 `.claude/` 路徑 | hooks pytest：`uv --directory .claude/hooks run pytest`（hook 測試會讀這些檔） |
| 新增或修改的 `.claude/` 測試檔（`test_*.py`，含 `def test_`）不屬任何套件的收集範圍 | 判紅並列出檔名，不跑套件；`.claude/hooks/archived/` 與專案宣告套件範圍內的檔除外 |
| 只改票檔、版本日誌或其他範圍外路徑 | 免跑；範圍外路徑（豁免清單除外）以 `WARNING` 列出，超過 10 個截斷並附總數，部分免跑時同樣列出；只提醒，不改變放行與否 |

**專案宣告（取代內建 Flutter 對應）**：專案可在 `.claude/project-integration/merge-gate.yaml`（根層 `project-integration/`，sync 雙向排除）宣告套件對應；閘門從合併快照（合併 commit）讀取，分支自身新增或修改的宣告對該分支即時生效。欄位格式、取代與加選規則、格式錯誤判紅，見 `references/subcommands.md`〈專案宣告（merge-gate.yaml）〉。

改動的 skill 被 hooks、scripts 或其他 skill 匯入時，閘門會加跑匯入者的套件，判定規則見 `references/subcommands.md`〈跨套件加選〉。

多個套件依 flutter、hooks、scripts、skill（名稱排序）的固定順序執行，任一紅燈即停。

- 產物補齊（`flutter pub get`）、CAS 重試沿用、紅燈回放 ref、每套件結果行、`[合併閘門]` 開始／預檢／結束行與結果字樣、持有者疑似卡住時的結束碼 125：見 `references/subcommands.md`〈閘門執行細節〉。
- `--skip-gate <理由>`：略過閘門，理由必填並寫入 `.claude/logs/worktree-merge.log`。
- 閘門不執行的合併前檢查：分支改到 `.claude/skills/line-board/` 時，PM 在執行 `merge` 前依 `.claude/skills/line-board/SKILL.md`〈合併前型別檢查（手動）〉跑 `tsc` 並讀 rc，未通過不合併。閘門不跑是因為平台型別只在互動式 `--plugin-dir` 啟動時產生，快照內沒有；這一步掛在合併收尾，不依賴派發 prompt 提醒。
- **接行偵測（預設只警告，不改變閘門結果）**：輸出出現 `[合併前掃描] WARNING：疑似接行…` 時，合併前依 `references/subcommands.md`〈接行偵測（IMP-LLM-013）〉判讀並處置；`LINE_JOIN_SCAN=off` 關閉。

---

## 使用場景

### 場景 1：新 Ticket 開發

```bash
# 1. 收到 Ticket 1.0.0-W9-002.1
# 2. 建立 worktree（自動推導名稱）
/worktree create 1.0.0-W9-002.1

# 3. 一鍵切換環境
cd /path/to/project-1.0.0-W9-002.1

# 4. 開始開發...
```

### 場景 2：多 Ticket 並行開發

```bash
# 建立多個 worktree（隔離環境）
/worktree create 1.0.0-W9-002.1
/worktree create 1.0.0-W9-002.2
/worktree create 1.0.0-W9-002.3

# 查看整體狀態
/worktree status

# 查看特定 Ticket 進度
/worktree status 1.0.0-W9-002.1
```

### 場景 3：檢查進度

```bash
# 在任何 worktree 中執行，檢查全局狀態
/worktree status

# 確認該 Ticket 有多少未提交變更
/worktree status 1.0.0-W9-002.1
```

---

## 與 Hook 系統的整合

### branch-verify-hook

在保護分支（main）上編輯時：
- **允許**：`.claude/`、`docs/` 路徑的編輯（規則更新、文件維護）
- **阻止**：程式碼路徑編輯（如 `ui/lib/main.dart`）
- **建議**：使用 `/worktree create <ticket-id>` 建立隔離環境

### branch-status-reminder

Session 啟動時：
- **正確環境**（在 worktree + allowed 分支）→ 靜默
- **異常環境**（主倉庫保護分支）→ 警告 + 建議使用 `/worktree create`

---

## 常見問題

### Q: Worktree 與分支的對應關係是什麼？

**A**: 一個 worktree = 一個獨立的分支 + 隔離的檔案系統。

- 建立 worktree 時同時建立分支
- 多個 worktree 間檔案變更隔離
- 每個 worktree 有獨立的 git working directory

### Q: 能否指定 base 分支？

**A**: 支援。使用 `--base` 參數：

```bash
/worktree create 1.0.0-W9-002.1 --base develop
```

### Q: Dry-run 模式有什麼用？

**A**: 檢查將要執行的 git 命令，不實際建立分支和 worktree。適合驗證操作是否正確。

```bash
/worktree create 1.0.0-W9-002.1 --dry-run
```

### Q: 如何刪除 Worktree？

**A**: 使用 `/worktree cleanup <ticket-id>`（worktree-agent-<id> 用 `/worktree cleanup --branch <分支名>`），經三閘門檢查後移除 worktree 與分支。fallback 為手動 git 命令：

```bash
# 刪除 worktree（保留分支）
git worktree remove ../ccsession-1.0.0-W9-002.1

# 刪除分支
git branch -d feat/1.0.0-W9-002.1
```

---

## 參考資料

- Git Worktree 官方文件：https://git-scm.com/docs/git-worktree

---

## 修改 source 後無需重新安裝（shim 化）

> **重要**：本 skill 已改用 cwd-resolving shim（ARCH-APP-002 / framework issue #12），不再走 `uv tool install`。shim 每次執行都 `uv run --directory .claude/skills/worktree` 當前專案源碼，修改 source 後改動即時生效，無 stale installed 問題（取代舊 `uv-tool-staleness-check-hook` 機制）。

**檢查 / 安裝指令**：

```bash
# 安裝 / 更新 shim（一次安裝 ticket / doc / worktree）
uv run --no-project .claude/scripts/install-skill-clis.py

# 檢查是否已 shim 化（exit 0/1）
uv run --no-project .claude/scripts/install-skill-clis.py --check
```

---

版本紀錄在同目錄的 `CHANGELOG.md`。
