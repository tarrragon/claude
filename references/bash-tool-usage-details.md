# Bash 工具使用詳細案例

本文件從 `.claude/rules/core/bash-tool-usage-rules.md` 拆出，為按需讀取的詳細案例集。遇到違規、debug 或需要理解「為什麼」時閱讀本文件。

> **使用時機**：
> - 被規則骨架提示但不理解原因
> - 違規後需診斷根因
> - 新進代理人需建立完整心智模型
> - 新增類似規則時參考既有深度說明

---

## 規則一詳細：禁止使用 cd 改變持久工作目錄

### 問題根源圖解

Claude Code 的 Bash 工具在同一 session 內共享一個持久 shell。

```
session 開始
    → shell 工作目錄：/project/root
    → cd .claude/skills/ticket
    → shell 工作目錄：/project/root/.claude/skills/ticket  ← 永久改變
    → 後續 ./scripts/sync-push.sh  ← 找不到！
```

### 三種安全做法的範例碼

**方法 1：子 shell（推薦，任何情況適用）**

```bash
# 括號建立子 shell，原工作目錄不受影響
(cd .claude/skills/ticket && uv run ticket track list)
```

子 shell 執行完畢後，父 shell 的工作目錄保持不變。這是最通用的方法，適用任何指令。

**方法 2：uv 的 `--project` 與 `--directory`（適用 uv 指令，依用途選）**

兩個旗標都不改變 shell 工作目錄，差別在子行程的 cwd：`--project` 只指定 uv 專案位置，子行程 cwd 仍是呼叫者所在目錄；`--directory` 把子行程 cwd 改為該目錄。選哪個，看命令的相對路徑要以誰為基準。

| 用途 | 寫法 | 理由 |
|------|------|------|
| skill CLI，或路徑引數相對於呼叫者的命令 | `uv run --project .claude/skills/ticket ticket track list` | 相對路徑與專案根目錄要以呼叫者解析；`--directory` 會把它們解析到 path 下，外觀同測試紅燈（tarrragon/claude#24） |
| 跑該目錄自己的測試套件（收集範圍相對該目錄） | `uv --directory .claude/hooks run pytest -q` | pytest 從 cwd 開始收集；`--project` 不改 cwd，收集起點落在呼叫者目錄，找不到測試 |

**實測**（uv 0.8.13）：

- cwd 差異（從 repo 根目錄）：`uv --directory .claude/skills/ticket run python -c "import os;print(os.getcwd())"` 印出 `<repo>/.claude/skills/ticket`；`uv run --project .claude/skills/ticket python -c ...` 印出 `<repo>`
- 測試收集（從 repo 根目錄）：`uv run --project .claude/hooks pytest --collect-only -q` 得 `no tests collected`（exit 5）；`uv --directory .claude/hooks run pytest --collect-only -q` 得 `8094/8130 tests collected`
- 相對路徑誤解析：`uv --directory .claude/scripts run python run-with-timeout.py 900 -- flutter test integration_test/x.dart` 使測試路徑被解析為 `.claude/scripts/integration_test/x.dart`，載入即失敗（tarrragon/claude#24 觀測區段）
- `uv -d` 無短旗標（報 `unexpected argument '-d' found`），寫長旗標

**方法 3：絕對路徑還原**

```bash
# 若已污染，每次命令前加作用根的絕對路徑 cd
cd /your/action/root && ./scripts/sync-push.sh
```

這是補救做法，不是預防做法。若工作目錄已被污染，每次命令都必須先 cd 回作用根。長期使用會累積技術債，應改用方法 1 或 2。

**還原目標是作用根，不一定是 CLAUDE_PROJECT_DIR**：作用根是 payload `cwd` 所屬 checkout 的根。bash-edit-guard 只把「cd 到作用根」視為還原放行，主線程的其他裸 cd 一律 deny；子代理人見下方〈子代理人的 cd〉。session 從主 checkout 啟動後在 linked worktree 內工作時（env=MAIN、cwd=WT），兩者不同：

| 情境 | `cd <worktree 根> && …` | `cd <主 checkout 根> && …` |
|------|------------------------|---------------------------|
| cwd 在主 checkout（env=MAIN、cwd=MAIN） | deny（不是作用根） | 放行（還原） |
| cwd 在 linked worktree（env=MAIN、cwd=WT） | 放行（還原） | deny（不是作用根） |

在 worktree 內照舊習慣 `cd <主 checkout 根>` 會被擋，而且會把後續命令帶離 worktree；應改為 `cd <worktree 根>`，或直接用方法 1、2 避免裸 cd。

### 子代理人的 cd

子代理人的工作目錄不跨 Bash 呼叫延續，cd 只在同一次呼叫內有效。bash-edit-guard 以 payload 的 agent_id 判定子代理人，結果如下；上方的作用根對照表是主線程的結果。

| 命令形態 | 結果 |
|---------|------|
| 單一、靜態目標的 cd 放在第一個語句，之後以 `&&` 接命令（`cd <dir> && <命令>`，其後可接管線） | 放行（受管路徑寫入另由寫入守衛判定） |
| 整個呼叫只有 cd、pushd、popd（引數含命令替換也算，例：`cd $(git rev-parse --show-toplevel)`；替換內層不算其他命令） | 擋下：下一次呼叫仍在原目錄 |
| cd 目標含變數、命令替換、萬用字元，或是 `-`、`~-`、`~+` 這類折返目標；引數不是恰好一個；cd 語句帶有寫到檔案的重導向 | 擋下 |
| 呼叫內出現 pushd 或 popd；任何巢狀深度（子殼、大括號群組、迴圈、命令替換）合計不只一個 cd 類語句（含 `builtin cd`、`eval`／`trap` 內的 cd） | 擋下 |
| cd 不是第一個語句；之後的最外層連接符出現 `;`、換行、`||`、`&`（含結尾的 `&`），或 cd 直接接管線 | 擋下：cd 沒有生效時後續命令仍會在原目錄執行 |
| 呼叫內有 `eval`、`source` 或以變數組出的命令字；引號內有 heredoc 標頭字樣 | 擋下 |
| cd 之後接 `git commit` | 擋下：保護分支守衛只解析 `git -C` 與子 shell 兩種寫法 |
| 命令無法切分語句 | 擋下 |
| 同一代理人的 cwd 與第一次不同 | 擋下：平台可能延續了 cd |
| 判定拋例外、寫入目標抽取失敗、cwd 狀態檔讀寫失敗、命令超過 100,000 字元 | 擋下：判定失敗 |
| payload 沒有 cwd 而命令有相對路徑的寫入 | 擋下：判定失敗 |

被擋下時改用絕對路徑、`git -C <abs>` 或子 shell `(cd <dir> && <命令>)`。

**為何只放行 `&&`**：以分號或換行相接時，cd 失敗後面的命令照樣在原目錄執行，守衛無從得知 cd 有沒有生效。放行形態下後續命令只在 cd 成功後執行，寫入目標以 cd 生效的位置判定。

已知的保守誤擋：引號內單獨的分號或 `cd` 詞當命令字、大括號群組、迴圈（其內的 `;` 算最外層）、`cd <dir>; <唯讀命令>`。改用 `&&` 相接、子 shell 或絕對路徑。

### chpwd Shell Hook 深度說明（IMP-056）

**此環境的 zsh 配置了 `chpwd` hook，切換目錄時會自動執行 `ls`。**

`chpwd` 是 zsh 的內建 hook 機制，每次工作目錄變更時都會觸發。本專案的 zsh 配置在 chpwd 時自動列出當前目錄內容（相當於自動執行 `ls`）。

**為什麼這會造成問題**：

1. 裸 `cd` 命令會觸發大量 `ls` 輸出
2. 輸出佔用工具結果空間（Claude 每次 Bash 呼叫的輸出有長度限制）
3. 後續命令的實際結果可能被 `ls` 輸出淹沒或截斷
4. 代理人收到的輸出可能被污染，導致判斷錯誤

**典型受害場景**：

```bash
# 錯誤示範：工具結果被 ls 輸出淹沒
cd /some/path && ls  # chpwd 先觸發一次 ls，再執行 ls，雙倍輸出
cd /deep/nested/dir && grep "x" file  # chpwd ls 可能大於 grep 結果
```

**安全替代**：

| 命令類型 | 錯誤做法 | 正確做法 |
|---------|---------|---------|
| 需要在其他目錄執行 | `cd /path && command` | `(cd /path && command)` — 子 shell 不觸發父 shell 的 chpwd |
| 讀取/編輯檔案 | `cd /path && cat file` | 使用 Read/Edit/Write 工具搭配絕對路徑 |
| uv 指令 | `cd /path && uv run ...` | skill CLI／路徑相對呼叫者：`uv run --project /path ...`；跑該目錄測試套件：`uv --directory /path run pytest ...`（見方法 2） |

**為什麼子 shell 不觸發 chpwd**：子 shell 是獨立 process，即使有 chpwd 設定，其輸出不會污染父 shell 的工具結果空間（透過 `()` 包裹的命令結束後，子 shell 整體退出，chpwd 的 ls 輸出通常會被 shell 直接丟棄或只影響子 shell 內部）。

### 違規頻率警示（PC-046）

規則一是 50+ 次違規的高頻問題（PC-046）。常見違規模式：

1. **「我只用一次 cd 應該沒差」**：持久 shell 的概念不直觀，第一次違規後常以為是偶發
2. **慣性手勢**：從一般 Linux shell 遷移過來，習慣用 `cd && command`
3. **多步驟指令忘記子 shell**：只對第一個 `cd` 套子 shell，後續的 `cd` 又改回裸寫

---

## 規則二詳細：正確區分 TaskOutput vs 暫存輸出檔案

### 判斷流程圖解

```
工具執行完成
    |
    v
是否使用 run_in_background: true 啟動？
    |
    +-- 是 → TaskOutput(taskId: "xxx")
    |
    +-- 否 → 輸出是否顯示 "Full output saved to: /path/xxx.txt"？
        |
        +-- 是 → Read(file_path: "/path/xxx.txt")  ← 使用完整路徑
        +-- 否 → 直接讀取對話中的輸出
```

### 典型混淆案例

```
Bash 工具輸出：
"Output too large (279.4KB). Full output saved to: .../tool-results/b8refllkc.txt"

錯誤：TaskOutput(taskId: "b8refllkc")
   → 回傳：No task found with ID: b8refllkc
   → 原因：b8refllkc 是暫存檔案名，不是任務 ID

正確：Read(file_path: ".../tool-results/b8refllkc.txt")
   → 回傳：完整的輸出內容
```

### 兩種機制的本質差異

| 項目 | 背景任務 | 暫存輸出檔案 |
|------|---------|------------|
| 觸發條件 | 工具呼叫時明確設定 `run_in_background: true` | 同步呼叫但輸出超過 2KB（單次） |
| 生命週期 | 背景 process 持續執行直到完成 | 同步執行結束，只是輸出被暫存到檔案 |
| 識別字 | taskId（字串標識 running process） | 檔案路徑（指向已完成命令的輸出檔案） |
| 後續處理工具 | `TaskOutput` 讀取 process 當前輸出 | `Read` 讀取檔案內容 |
| 可否續作 | 可以持續 poll 到 process 結束 | 不適用（命令已完成） |

**核心辨識**：**訊息中是否出現 "Full output saved to:"**，有 → 用 Read；沒有且是背景任務 → TaskOutput。

### 截斷方向：`head` 還是 `tail`（CLI 參數驗證錯誤場景）

**Why**：`tail -N` 假設「有用資訊在尾部」，對一般執行日誌（進度往下滾動、結論在最後）成立；但 argparse 等 CLI 參數驗證錯誤的訊息結構相反——`usage:` 與 `error:` 前綴固定印在最前面，若被拒的參數本身是多行內容（如 heredoc 傳入的 ticket 內文），argparse 會把該內容原文回吐在 error 訊息之後。此時「error 前綴」在頭、「回吐內容」在尾，`tail` 只取尾段等於只留下回吐內容，畫面與呼叫成功時的內容回音逐字相同。

**Consequence（最小重現，2026-09-02）**：以 argparse 模擬「unrecognized arguments」錯誤，被拒的 25 行 heredoc 內容隨錯誤訊息回吐：

```
$ python3 argp_test3.py ticket-1 --section Notes "$(cat <<'EOF'
line1
...
line25
EOF
)" 2>&1 | tail -20
line6
line7
...
line25
```

`tail -20` 的輸出完全看不到 `usage:` / `error: unrecognized arguments:` 這兩行判別依據，只剩內容本體——與呼叫成功時 stdout 回音內容的視覺形態相同。改用 `head -5` 則兩行前綴清楚可見：

```
$ ... | head -5
usage: argp_test3.py [-h] --section SECTION id
argp_test3.py: error: unrecognized arguments: line1
line2
line3
line4
```

實測後果（框架資產移交案例）：ticket CLI 的 append-log 兩次因參數誤用靜默失敗，PM 端僅看到 `tail` 截斷後的內容回音，誤判為成功；complete 閘門的 execution log 檢查同樣只掃字串存在與否，未能攔截。

**Action**：預防大輸出時，若命令屬於「CLI 參數/子命令呼叫」（非測試套件、非長 log），不確定其錯誤訊息的前綴位置時：
1. 優先改用 `head -40`（覆蓋 usage/error 前綴與多數短錯誤）；
2. 或兩段皆取：`2>&1 | head -20 && echo '...' && <same-cmd> 2>&1 | tail -20`（成本稍高，適合高風險呼叫如 ticket CLI 寫入）；
3. 已知該命令穩定產出「結論在尾部」的日誌（如 `pytest`、長編譯輸出）時，`tail` 仍是預設正確選擇，不需一律改 `head`。

**適用邊界**：本條款只影響「不確定輸出結構」時的截斷方向選擇，不改變規則二既有的 TaskOutput / Read 判斷流程圖。

#### 事實修正：不是「逐字相同」，是判別依據被翻轉（2026-09-09 實測）

上文「畫面與呼叫成功時的內容回音逐字相同」**不準確**，此處更正。

實測（`ticket track query` 帶兩個不存在的參數 + 12 行值，唯讀故不改動任何票）：argparse 把多行值原樣列入 `unrecognized arguments:`，總輸出 15 行，`tail -5` 只剩內容尾段、零診斷標記——這部分與上文一致。但 ticket CLI 的 `append-log` **成功**路徑最後一行是：

```
[verify] ticket md: N lines after write
```

該行是寫入後重讀檔案行數的 self-verify（opinionated-default 設計），在**尾部**，`tail` 保得住；失敗路徑沒有這一行。所以截斷並未摧毀判別依據，而是把它翻轉：

| | 判別依據 | 位置 | `tail -N` 之後 | 讀者要做什麼 |
|---|---|---|---|---|
| 不截斷 | `usage:` + `error:` | 頭 | 被截掉 | 看見即知 |
| 截斷後 | `[verify] ... lines after write` | 尾 | **保留** | 要先知道它該在，才會注意到它不在 |

**存在訊號會主動撞進視線，缺席訊號必須主動去找。**

這解釋了本節寫滿 Why／最小重現／Action 三項後，同一命令同一機制仍第三次發生：**本節教的是「頭部可能有 error」，截斷之後真正要察覺的卻是「尾部少了一行」——防護方向與失效方向不一致。** 讀者確實看到了完整的尾段，只是尾段裡少的那一行不會自己舉手。

#### Action 第 0 項（優先於上列三項）：寫入類 CLI 讀 exit code，不讀輸出

```bash
out=$(ticket track append-log <id> --section <S> "$(cat <<'EOF'
...
EOF
)" 2>&1); rc=$?
echo "rc=$rc"        # 0 才是成功；非 0 一律當失敗，不看 out 的內容
```

exit code 是整數固定值，**任何截斷、過濾、回吐都改不動它**。上述誤用實測回 `rc=2`。

不以 `[verify]` 行為主判據的理由：它包在 `try` / `except OSError: pass` 內，重讀檔案失敗時靜默不印，屬「幾乎總在」而非「保證總在」；exit code 無此例外。

**管線中讀結束碼：zsh 用 `pipestatus`，沒有 `PIPESTATUS`**。zsh 的管線結束碼陣列是小寫 `pipestatus`，索引從 1 起算；bash 的 `PIPESTATUS` 在 zsh 中未定義，展開為空字串且不報錯。2026-12-03 主控以 `git push -q origin main 2>&1 | tail -5; echo push rc=${PIPESTATUS[0]}` 讀推送結束碼，印出 `push rc=`（空值），推送成敗無從分辨，最後以 `git rev-parse HEAD` 與 `git ls-remote` 比對 hash 才確認。最小重現（zsh 5.9）：

```
$ false | cat; echo "PIPESTATUS=[${PIPESTATUS[0]}] pipestatus=[${pipestatus[1]}]"
PIPESTATUS=[] pipestatus=[1]
$ bash -c 'false | cat; echo "PIPESTATUS=[${PIPESTATUS[0]}]"'
PIPESTATUS=[1]
```

寫入類 CLI 優先用上方 `out=$(...); rc=$?` 的寫法，不經管線就不需要管線結束碼；必須經管線時，zsh 寫 `${pipestatus[1]}`，或在命令前加 `setopt pipefail`。此項不加列到自動載入層：Action 第 0 項的寫法已避開管線，加列只為少數必須經管線的情況付每回合成本。

**這一項同時補上 `tool-output-trust` 規則 3 的一個覆蓋缺口**，值得單獨記一句：該規則要求「關鍵事實用無法腦補的固定值交叉驗證」，但其四個例子（`git rev-parse`／`test -f`／`grep -c`／`git status --porcelain`）**全部是唯讀查證，寫入這一側是空的**。三次事故的共通形態是「以輸出外觀判定自己的寫入是否成功」，而三次的救援都是事後才補做固定值查證（`grep -c` 回 0）。`rc` 只是把同一件事從事後前移到當下。此缺口屬規則 3 的適用範圍問題，不是規則二的子項。

### 輸出過濾泛化：grep 白名單／`-v` 同樣選擇性移除警告行（第二、三實例）

**Why**：上一節的「截斷方向」條款以 `tail` 為對象，容易被讀成「只有 tail 危險、長輸出才危險」。但共同機制不是 `tail` 這個指令，是「選擇性過濾」本身——任何過濾規則（`tail` 取尾、grep 白名單只留符合詞的行、`grep -v` 濾掉符合詞的行）都是依「內容特徵」挑行，而警告／錯誤行的內容特徵（用詞、長度）通常與正常輸出不同且更短，因此被過濾規則命中並移除的機率系統性偏高，與輸出總長度無關。

**Consequence（第二實例，2026-09-03）**：`ticket create --acceptance` 的引數被 `|` 拆成多條分別呼叫時，CLI 對每條印出 `[WARNING]` 提示拆分行為異常。PM 端以 `grep -E "新增|Error"` 白名單過濾輸出以縮短畫面，`[WARNING]` 開頭的那行不含「新增」或「Error」字樣，被白名單濾掉；拆散的 acceptance 條目直到後續 `dispatch-readiness` 檢查才被發現，中間已間隔多個操作。

**Consequence（第三實例，2026-09-03，本條款擴充過程自身的產物）**：本條款所屬擴充案的 acceptance 清單建立時因同一機制受影響——原始 6 條中有 2 條被拆成 `[ ] Error` 與 `[ ] Traceback 白名單要求` 兩個殘缺片段（來自同一句「grep 白名單須含 WARNING/Error/Traceback」被截斷），PM 事後人工合併回 1 條完整項目。與第二實例的差異：第三實例的輸出並非被過濾工具濾掉，而是同一「內容依特徵被拆分」機制作用在 CLI 引數解析上，佐證「依內容特徵挑選/拆分」這個共同機制不限於過濾情境。

**最小重現（3 行輸出，與長度無關）**：

完整輸出實際為 3 行：

```
[Error] ... 無法執行 append-log：當前 status=pending
建議：claim
逃生閥：--force
```

```
$ <上述命令> 2>&1 | tail -2
建議：claim
逃生閥：--force
```

`tail -2` 正好切掉第 1 行的 `[Error]`，剩下兩行讀起來完全像正常操作提示，沒有任何跡象顯示命令失敗。輸出僅 3 行，`tail -2`／`-3` 是最常見的預設值，此重現不需要長輸出或大量雜訊即可成立。

**Action**：

| 過濾方式 | 風險 | 修正 |
|---------|------|------|
| `tail -N` | 錯誤前綴在頭部時被切掉 | 改 `head` 或 `head`+`tail` 兩段皆取 |
| grep 白名單（只留符合詞的行） | 警告用詞與白名單詞不同時被濾掉；大小寫不同時同樣被濾掉 | 不分大小寫：`grep -i 'warning\|error\|traceback'` |
| `grep -v`（濾掉符合詞的行） | 排除詞誤命中警告行的部分內容 | 排除規則收斂到已知的雜訊行樣式，不用寬鬆關鍵字 |

**白名單要不分大小寫（第四實例，2026-11-19）**：argparse 的參數錯誤以小寫 `error:` 開頭，區分大小寫的白名單 `WARNING\|Error\|Traceback` 比對不到。主控以 `grep -E 'WARNING|Error|Traceback|OK'` 過濾 `ticket create` 的輸出，usage 行與 `error:` 行全被濾掉，只剩 `rc=2`，看不到缺哪個必填參數。最小重現：

```
$ python3 -c 'import argparse;p=argparse.ArgumentParser(prog="x");p.add_argument("--a",required=True);p.parse_args([])' > out.txt 2>&1; echo rc=$?
rc=2
$ cat out.txt
usage: x [-h] --a A
x: error: the following arguments are required: --a
$ grep -c 'WARNING\|Error\|Traceback' out.txt
0
$ grep -i 'warning\|error\|traceback' out.txt
x: error: the following arguments are required: --a
```

**適用邊界**：本節與上一節「截斷方向」共用同一機制（依內容特徵選擇性移除），上一節聚焦 `tail` 單一過濾手段，本節泛化至任何過濾手段；兩節合併適用範圍見主文 `bash-tool-usage-rules.md` 規則二「輸出過濾方向」條款。

### 長時間、背景或有副作用的命令不接 `| head`（SIGPIPE 最小重現）

**Why**：`head -N` 讀滿 N 行即結束並關閉管線讀端；上游命令此後再寫 stdout 時收到 SIGPIPE，行程被終止（結束碼 141），其後尚未執行的步驟不會執行。管線結束碼預設取自最後一個命令（`head`，結束碼 0），失敗在結束碼上看不見。曾有排隊中的合併行程因此消失（3.3.0 事件，3.7.0 分析重現確認）。

**最小重現**（macOS bash 實測，2026-12-09；以 `PIPESTATUS` 觀察各段結束碼）：

```bash
# 上游持續輸出，head 讀 1 行後關閉管線
bash -c 'for i in 1 2 3; do echo l$i; sleep 0.3; done | head -1 >/dev/null; echo "rc=$? st=${PIPESTATUS[*]}"'
# 輸出：rc=0 st=141 0   （整條管線結束碼 0，上游實為 141）
```

**Consequence**：長時間或有副作用的上游（worktree merge、批次寫入、後續清理）在 head 滿足後被中途終止，後續動作未跑，而呼叫端讀到結束碼 0 判定成功。

**Action**：

| 情境 | 寫法 |
|------|------|
| 只需看開頭 | 先寫入檔案再 `head`：`cmd > "$f" 2>&1; rc=$?; head -100 "$f"` |
| 需判成敗 | `out=$(cmd 2>&1); rc=$?`，`rc` 非 0 一律當失敗，再 `printf '%s\n' "$out" \| head -100` |
| 唯讀、短命、無副作用且輸出很大 | 可接 `\| head`（上游被截斷無後果） |

**適用邊界**：只限「上游行程完成本身重要」的命令；`tail` 讀完全部輸入才輸出，不觸發 SIGPIPE，不在本條範圍。

### 背景命令收尾的 `; echo rc=$?` 掩蓋結束碼

**Why**：shell 以最後執行的命令決定結束碼，harness 的任務完成通知取整段命令的結束碼。`cmd > log 2>&1; echo rc=$?` 的最後一個命令是 `echo`，恆為 0；`cmd` 的失敗只存在於日誌的 `rc=` 文字（PC-LLM-058；與 SIGPIPE 段同為「結束碼取自最後一個命令」，上段是管線末端，本段是命令序列末端）。

**最小重現**（macOS bash 實測，2026-12-10）：

```bash
bash -c 'sh -c "exit 3" > "$f" 2>&1; echo rc=$?'; echo "outer=$?"
# 輸出：outer=0   （被包裝命令實為 3）
```

**Consequence**：背景合併、推送、遷移失敗時通知顯示 exit 0，被當成成功繼續推進。

**Action**：

| 情境 | 寫法 |
|------|------|
| 需把結束碼留在日誌且通知同步反映 | `cmd > log 2>&1; rc=$?; echo rc=$rc >> log; exit $rc` |
| 只需通知反映成敗 | `cmd > log 2>&1`，不接收尾命令 |
| 已用 `; echo` 送出的任務 | 通知的 exit code 不作判定；讀日誌末段結果行，並以固定值（如 `git merge-base --is-ancestor`）確認副作用 |

### 顯示與轉送擷取的輸出：用 `printf '%s'`，不用 `echo`

**原則**：在 zsh 下顯示擷取的字串（`out=$(cmd)` 之後），或把字串轉送給另一個程式（手動餵 hook payload），一律寫成 `printf '%s\n' "$out"` 或 `printf '%s' "$P" | <cmd>`，不寫 `echo`。

**Why**：zsh 內建 `echo` 預設解析 `\t`、`\n` 等跳脫序列，即使參數在雙引號內；bash 的 `echo` 預設不解析。顯示時，Windows 路徑 `D:\side\termchat` 會被印成 `D:\side<tab>ermchat`。轉送時，JSON 字串值的 `\n` 會變成真換行，payload 成為無效 JSON，hook 走空輸入的預設放行，輸出與真實放行相同。

**Consequence**：前者讓人誤判 CLI 寫壞了內容；後者讓人誤判守衛修正沒有生效，或把未驗證的守衛當成已驗證放行。兩者 rc 都是 0，看不出失敗。

**Action**：

| 用途 | 寫法 |
|------|------|
| 顯示擷取的輸出 | `printf '%s\n' "$out"` |
| 檢查原始位元組 | `printf '%s' "$out" \| od -c` |
| 手動餵 hook payload | `printf '%s' "$P" \| <hook>`；先以 `printf '%s' "$P" \| python3 -m json.tool >/dev/null` 確認 payload 合法 |

最小重現與 hook 層對照見 `IMP-LLM-019`。

### zsh 特殊變數不可作迴圈變數或一般變數名

**原則**：zsh 有一批與環境綁定的特殊參數，`for` 迴圈變數與一般變數不取這些名字：`path`（與 `PATH` 綁定的陣列）、`status`（唯讀，等同 `$?`）、`pipestatus`、`argv`、`cdpath`、`fpath`、`manpath`。命名改用帶語意的名字，例如 `file_path`、`rc`。

**Why**：zsh 的 `path` 陣列與 `PATH` 雙向綁定，`for path in ...` 會把 `PATH` 改成最後一個迴圈值，之後同一 shell 的外部命令全部找不到；bash 沒有這個綁定，同一段寫法在 bash 正常。`status` 是唯讀，賦值直接報錯。

**Consequence**：`PATH` 被覆寫後，`head`、`ticket` 等命令以 `command not found`（rc=127）失敗，錯誤出現在迴圈之後的命令，看起來像那個命令沒有安裝。

**最小重現（zsh 5.9）**：

```
$ zsh -c 'for path in /tmp/a /tmp/b; do :; done; head -1 /etc/hosts; echo rc=$?'
zsh:1: command not found: head
rc=127
$ zsh -c 'for status in 1; do :; done'
zsh:1: read-only variable: status
```

---

## 規則三詳細：禁止串接多個 git 寫入操作

**前提修正（issue-34）**：本節原表述隱含「唯讀 git 命令可安全併發，index.lock 只在寫入串接時才會發生」。此前提已被實驗推翻——見「情境二」。串接寫入操作仍應避免（機制見情境一），但 index.lock 本身不是「串接違規」的專屬訊號，遇到時的預設處置是短暫重試，見本節末「index.lock 錯誤的診斷」。

### 情境一：寫入串接觸發 Hook 競爭（根因圖解）

Claude Code 的 PostToolUse Hook 在每個 Bash 呼叫完成後觸發。Hook 內部會執行 git 命令（如 `git status`、`git log`）。

當多個 git 寫入操作用 `&&` 串接在同一個 Bash 呼叫中時：

```
git commit -m "msg" && git merge feat/xxx --no-edit
    |                      |
    v                      v
    commit 完成             merge 開始（同一 Bash 內，不等 Hook）
    |
    v
    Hook 觸發 → Hook 內的 git 命令
    |                      |
    v                      v
    git 競爭 index.lock ← git merge 也需要 index.lock
    → fatal: Unable to create index.lock
```

### 範例碼：正確分開呼叫

```bash
# 正確：分開呼叫
Bash: git add file.md && git commit -m "msg"     ← 第一個 Bash 呼叫
Bash: git merge feat/xxx --no-edit               ← 第二個 Bash 呼叫（等 Hook 完成後）
Bash: git push                                    ← 第三個 Bash 呼叫

# 允許：commit 接 push 以 && 相連
Bash: git commit -m "msg" && git push

# 錯誤：串接
Bash: git add file.md && git commit -m "msg" && git merge feat/xxx --no-edit && git push
Bash: git commit -m "msg"; git push               ← 守衛擋下
```

### commit 接 push：`&&` 可以，分號與換行不行

`&&` 只在前一個命令結束碼為 0 時執行後者，提交失敗就不推送；分號與換行不看結束碼，提交失敗後仍會推送。守衛 `.claude/hooks/bare-commit-guard-hook.py` 擋下 commit 以分號或換行接 push（commit 與 push 之間夾其他陳述亦同），主線程與代理人都適用；出口是改用 `&&`，或分成兩個 Bash 呼叫、讀過提交的結束碼再推送。

守衛不擋 `||`、管線與 `&`。`git commit -m "msg" 2>&1 | tail -3 && git push` 會放行，但管線的結束碼取自 `tail`，提交失敗仍會推送；commit 接 `&&` 推送時不要接管線。

### 情境二：唯讀 git 命令本身也會競爭 index.lock（issue-34 實證）

**Why**：git 唯讀子命令（`git status --porcelain`、`git diff-tree`、`git log -1` 等）在需要 refresh index stat cache 時，會透過標準 lockfile 機制短暫建立並釋放 `index.lock`——此行為與命令對使用者呈現的唯讀語意無關，純粹是 git 內部實作細節。

**實證**（框架 issue 34，consumer `screen_clock` 專案的一次背景併發實測）：背景併發執行 `git status --porcelain` / `git diff-tree` / `git log -1` 時，前景 30 次獨立 `git add` 命中 1 次 index.lock 失敗；依原規則採 `add && commit` 串接則連續三次失敗，拆開後 `git add` 仍間歇性失敗需重試。此結果與原表述「add 不觸發 Hook」矛盾——真正發生競爭的不是「add 是否觸發 Hook」，而是「任一 git 命令（含唯讀命令）refresh stat cache 時是否恰好撞上另一 git 命令持有 lock 的瞬間」，屬本質上的機率性競爭，不是串接才會出現的行為。

**Consequence**：把 index.lock 錯誤逕自解讀為「一定是串接違規」會誤導排查方向——並行環境（背景任務、其他 subagent、外部 GUI app）中即使每個 git 呼叫都獨立、未串接，仍可能間歇命中 lock。IMP-046 已記錄此類 Hook 內 `git status` 與主線程 git 操作競爭的案例，本次 issue-34 補上「純唯讀命令互相競爭、與 Hook 或串接皆無關」的變體。

**Action**：遇 index.lock 錯誤，先依「index.lock 錯誤的診斷」表短暫重試，不預設為串接違規；`git add && git commit` 的允許性維持不變，但理由改為「實務簡化」而非「add 不觸發 Hook 故安全」。

### `git add && git commit` 為何仍維持允許（因果修正）

| 操作 | 原表述（已修正） | 修正後 |
|------|----------------|--------|
| `git add` | 「不改變 HEAD，Hook 內的 git status/log 不衝突」 | add 與其他 git 命令一樣，在 refresh index 時仍可能間歇命中 lock（情境二），並非因「不觸發 Hook」而免疫 |
| `git commit` | 「commit 完成後 Hook 才跑」 | 維持——commit 寫入 HEAD 後才觸發 PostToolUse Hook，情境一風險仍成立 |

**關鍵**：commit 之後不可再串接 merge/push/rebase（情境一風險，寫入間的 Hook 競爭仍真實存在），例外是 push 以 `&&` 相連。add + commit 維持允許是實務簡化——兩者間本就無先後依賴的寫入衝突，即使間歇命中 lock 也屬情境二的一般性機率問題，非串接特有，短暫重試即可，不需因此禁止 add + commit 組合。

### index.lock 錯誤的診斷

看到 `fatal: Unable to create index.lock` 錯誤時，**預設處置是短暫等待後重試同一命令**（並行環境下屬預期現象，見情境二）。若重試後仍反覆失敗，再依序檢查：

1. 是否有 git 寫入操作串接（`&&` 連接 commit/merge/rebase/push；`git commit && git push` 除外）？→ 拆成獨立 Bash 呼叫（情境一）
2. 是否有殘留的 `.git/index.lock` 檔案（非本次操作造成）？→ `git-index-lock-cleanup-hook.py` 會自動清理超過 5 秒的殘留 lock，未清理時代理人不得刪除鎖檔，停手回報；主線程確認沒有 git 行程在用之後才清
3. 是否有其他 process 正在使用 git（含背景並行的唯讀命令、外部 GUI app）？→ 檢查 `ps aux | grep git`，另見 PC-139（外部 GUI app fork 誤判來源）

**與並行派發文件的口徑一致性**：`.claude/pm-rules/parallel-dispatch.md` 與 `PC-BAL-008`（同 repo 並行 agent 共用 git index）已採「lock 競爭屬預期現象、短暫等待重試為預設」的處置方向；本節修正後與其一致，皆不再要求把每次 index.lock 都當作違規追查。

---

## 規則五詳細：長文字傳遞預設使用 heredoc

### 心理障礙破除

PM 歷史上多次繞 `/tmp` 寫中介檔（PC-087），根因是**誤以為 heredoc 有容量限制**。實測：

- macOS ARG_MAX = 1,048,576 bytes（1 MB）
- Linux ARG_MAX 通常 ≥ 2 MB
- 單次 `ticket track append-log <id> "$(cat <<'EOF' ... EOF)" --section "..."` 可安全傳遞 800 KB+ 純文字
- 80 行密集中文 markdown 約 3-8 KB，完全在容量內

**為何 PM 仍繞 /tmp**：
1. LLM 訓練資料中 shell 「長字串用檔案」是常識模式，但那是針對傳統 shell 限制（512 KB 以下）
2. 沒有容量事實的錨定，直覺保守
3. `/tmp` 中介看似「更穩」，實際多兩次 IO + 遺留清理負擔

### 正確模式範例

```bash
ticket track append-log 0.18.0-W15-007 "$(cat <<'EOF'
## Solution

實作摘要：
1. 主檔規則五新增（<30 行）
2. 規則四交叉引用補充
3. details.md 補心理障礙破除段
4. auto-memory 雙通道建立
EOF
)" --section Solution
```

quoted delimiter (`'EOF'`) 禁用變數展開與 command substitution，內容原樣傳入，安全於 backtick 與 `$var`。

### 後退條件

若 3 個月內（2026-07-18 前）仍偵測到 PM 繞 `/tmp` 寫中介檔案的案例 ≥ 2 次，升級方案：

- 建立 pre-Write hook：Write 目標為 `/tmp/*.md` 且 content > 500 bytes 時警告「長文字應 heredoc 直傳，見 bash 規則五」（此即 WRAP 分析確認的 Hook 升級路徑）

### 觸發來源

- PC-087（PM 寫 /tmp 中介）直接觸發
- WRAP 分析確認方案 E（規則 + memory + 交叉引用）為最低成本最大覆蓋方案

---

## 規則一詳細：輸出可疑/被淹沒當下的即時協議（confabulation 防護）

工具輸出出現「無法定位本次命令真實 result」（chpwd ls 淹沒、輸出交錯、夾帶 markdown 旁白）時，依序執行四步協議：

| 步驟 | 動作 |
|------|------|
| 1 停手 | 不在同訊息續寫「預期輸出」（confabulation 點火動作，`tool-output-trust-rules` 規則 1） |
| 2 重發乾淨原子命令 | 用 `git -C`／子 shell 避免 chpwd，命令極簡單一目的 |
| 3 只信 raw stdout | 帶旁白／markdown 修飾的「輸出」視為自生雜訊（`tool-output-trust-rules` 規則 2） |
| 4 固定值驗證 | 關鍵事實用 hash／二元 grep／整數計數確認（`tool-output-trust-rules` 規則 3） |

**Why**：規則二教「事前」預防大輸出（加 head／tail），但 chpwd 淹沒是 shell hook 副作用，head／tail 無效（IMP-056 變體）。「淹沒已發生」的當下若無協議，預設行為退化成「用預期填補」（confabulation）。

**Consequence**：缺即時協議時，PM 在淹沒當下傾向把混入的 chpwd ls 當「正常但吵」接受並續寫，滑入 confabulation——把虛構輸出當事實推進，需外部介入才揭穿。

**Action**：核心是「停手重發」而非「帶疑推進」，依上表四步執行。

---

## 規則六詳細：長背景任務需即時可觀察時使用 PYTHONUNBUFFERED + tee

> **來源**：ANA spike 實證（buffered 全程 0 行 vs PYTHONUNBUFFERED 逐行成長）。

**Why（雙層緩衝根因）**：Bash 子行程的 stdout 在非 TTY（管道/檔案）環境下預設為 fully-buffered（4-8 KB 才 flush）。加上 `| tail` 額外等 EOF 才吐出，雙層緩衝導致長任務輸出檔全程空白，用戶與 PM 無法即時觀察進度或早期偵測卡死/失敗。

**Consequence**：長任務黑箱化——用戶無法判斷任務是否存活，失敗需等全程結束才發現，信任度下降且無法早期介入。

**Action 場景對照**：

| 場景 | 錯誤做法 | 正確做法 |
|------|---------|---------|
| 長時間 pytest / build 需即時觀察 | `pytest -q tests/ 2>&1 \| tail -5`（run_in_background） | `PYTHONUNBUFFERED=1 pytest -v tests/ 2>&1 \| tee /tmp/task.log`，並告知用戶 `tail -f /tmp/task.log` |
| 長時間 Python 腳本需即時觀察 | `python script.py 2>&1 \| tail -20` | `PYTHONUNBUFFERED=1 python script.py 2>&1 \| tee /tmp/task.log` |
| 只需最終結果（無即時需求） | — | 保留規則二的 `\| tail` / `\| head` 防淹沒，不需 tee |

**三個慣例**：

| 慣例 | 說明 |
|------|------|
| `PYTHONUNBUFFERED=1` | 單一環境變數強制 Python stdout 逐行 flush；不需 stdbuf（macOS LD_PRELOAD 可靠性存疑） |
| `pytest -v`（非 `-q`） | `-q` 在非 TTY 環境不即時 flush；`-v` 逐測試輸出並保持 flush 行為 |
| `2>&1 \| tee <logfile>` | tee 將 stdout+stderr 同時寫入 logfile 並透傳；用戶可在另一個終端 `tail -f <logfile>` 即時觀察 |

**「大輸出防護」vs「即時可觀測性」的取捨（與規則二的調和）**：

| 需求 | 使用工具 | 說明 |
|------|---------|------|
| 只看最終結果，不需即時追蹤 | `\| tail` / `\| head`（規則二） | 防止大輸出淹沒，最終結果截取後讀取 |
| 需即時觀察進度（長任務存活性 / 失敗早現） | `PYTHONUNBUFFERED=1 ... \| tee <logfile>`（規則六） | logfile 逐行成長，`tail -f` 可即時追蹤 |

兩者不互斥：若既需即時觀察又防終端淹沒，用 tee 寫 logfile（即時），讀取時再 `tail -n 50 <logfile>`（限制行數）。

**識別特徵**：若長背景任務輸出檔全程 0 行、只在結束後一次性出現內容，確認是否使用了 `-q` + `| tail` 雙層緩衝（規則六的觸發條件）。

---

## 規則七詳細：隔離索引提交（GIT_INDEX_FILE CAS）

### 為何規則七的三步驟仍不夠——TOCTOU 窗口

規則七的正確替代（`git add <exact-path>` → `git diff --cached --name-only` 核對 → 裸 `git commit`）三個步驟間仍共用同一個 git index 檔案（`.git/index`）。核對通過後、裸 commit 執行前的窗口中，另一個並行 process（背景代理人、其他 subagent）仍可能 `git add` 進同一個共用 index，使裸 commit 連帶提交進去——先核對再 commit 仍存在 TOCTOU 窗口，並行環境下已有實測命中案例（PC-BAL-008）。

低頻手動 commit（規則七主文情境）用「核對 + 裸 commit」已足夠安全，成本也最低。但高頻/高衝突路徑（例如同一 ticket md 檔案每次操作都觸發一次 auto-commit）需要完全不共用 index 的做法，才能杜絕 TOCTOU 窗口。

### 隔離索引 CAS 配方

**Why**：把「建 tree → 建 commit → 移動 HEAD」全程操作獨立於共用 index 之外，commit 內容只由呼叫者傳入的精確檔案清單決定，不受任何並行寫入影響；最後以帶舊值的 `update-ref` 做 compare-and-swap，若 HEAD 於期間被移動則失敗而非覆蓋，不會遺失他人 commit。

**Consequence**：不採此法，高頻路徑的「核對 + 裸 commit」在並行環境下仍可能吸入他人 staged 內容，且發生時難以歸因——commit 已完成，只能事後比對 diff 才能發現範圍不對，錯誤已寫入歷史。

**Action（步驟）**：

```bash
# 1. 記下目前 HEAD（CAS 的舊值，也是 commit-tree 的 parent）
OLD_HEAD=$(git rev-parse HEAD)

# 2. 建立獨立臨時 index 路徑，GIT_INDEX_FILE 指向它
#    （檔案不先建立，read-tree 會依需要建立獨立 index）
TEMP_INDEX=$(mktemp -u)
export GIT_INDEX_FILE="$TEMP_INDEX"

# 3. 在臨時 index 中重建 HEAD 當下的樹狀態
git read-tree "$OLD_HEAD"

# 4. 只 stage 目標檔案（working tree 內容）；臨時 index 與共用 index 完全隔離
git add -- <exact-file-1> <exact-file-2>

# 5. 由臨時 index 產生 tree
TREE_SHA=$(git write-tree)

# 6. 以 plumbing 建立 commit（不經 git commit，不觸發 pre-commit/commit-msg hook）
COMMIT_SHA=$(git commit-tree "$TREE_SHA" -p "$OLD_HEAD" -m "訊息")

# 7. 自我驗證：新 commit 相對舊 HEAD 的變更範圍恰為預期檔案清單，不符即放棄（不執行步驟 8）
git diff --name-only "$OLD_HEAD" "$COMMIT_SHA"

# 8. CAS 移動 HEAD：帶舊值，若 HEAD 於期間被並行移動則失敗，不覆蓋
git update-ref HEAD "$COMMIT_SHA" "$OLD_HEAD"

# 9. 清理臨時 index
rm -f "$TEMP_INDEX"
unset GIT_INDEX_FILE

# 10. 收尾：檢查共用 index 是否留下本次提交檔案的過期 entry
#     （GIT_INDEX_FILE 已於步驟 9 清除，此處讀寫的是共用 index；
#      判定準則見下方「隔離索引 CAS 的時間維度要件」要件 B）
#     本步驟只比對三平面：步驟 4 之前自己 stage 過的中途版本會落入 else 分支，
#     需自行判斷是否屬己；ticket track commit 另以提交前快照辨認（見要件 B「第四平面」）
for f in <exact-file-1> <exact-file-2>; do
  INDEX_SHA=$(git show ":$f" 2>/dev/null)
  OLD_SHA=$(git show "$OLD_HEAD:$f" 2>/dev/null)
  NEW_SHA=$(git show "HEAD:$f" 2>/dev/null)
  if [ "$INDEX_SHA" = "$NEW_SHA" ]; then
    continue                        # 共用 index 已與新 HEAD 一致，無需處理
  elif [ "$INDEX_SHA" = "$OLD_SHA" ]; then
    git restore --staged "$f"       # 恰為本次 CAS 取代前的內容，判定過期，重設回新 HEAD
  else
    echo "共用 index 中 $f 的內容既非取代前也非取代後，疑似他人在途工作，不清理，改為通知對方"
  fi
done
```

**適用條件**：

| 條件 | 說明 |
|------|------|
| 高頻自動化路徑 | 同一檔案集合被高頻率、多來源觸發 commit（如 ticket md 每次操作都 auto-commit） |
| 連續並行提交 | 短時間內連續對不同檔案做精確提交，人工核對速度跟不上並行寫入速度 |
| bare-commit-guard DENY 且確認範圍屬己 | 確認 staged 範圍屬於自己的派發範圍時，可用隔離索引 CAS 繞開共用 index 競爭本身，而非改用 pathspec（規則七禁止 pathspec 的理由不變，見規則七主文） |
| 代理人票務提交（有 ticket 可用） | 已改為預設路徑，非僅限高頻/高衝突才用；`ticket track commit`（`git_ops.commit_files_isolated`）為本配方的 CLI 化實作，見 ticket skill〈track commit 子命令〉 |
| PM 手動 / 無票務 CLI 之一般低頻 commit | 不需要，規則七「精確 add + 核對 + 裸 commit」仍為預設，不需引入 CAS 複雜度 |

**與規則七主文的關係**：代理人票務提交場景（`ticket track commit`）已改為預設路徑，規則七「精確 add + 核對 + 裸 commit」降為其 fallback（僅該命令失敗或不可用時使用，見規則七主文）；PM 手動 / 無票務 CLI 之一般低頻 commit，規則七三步仍為預設，不需引入 CAS 複雜度。兩者並列適用不同場景，非互斥選項。

**已驗證實作**：`.claude/skills/ticket/hooks/ticket-md-auto-commit-hook.py` 的 `auto_commit_ticket_md` 函式（現行實作，對應歷史 fix commit `bd849894a`）。因不經過 `git commit`，此路徑不會觸發 pre-commit/commit-msg hook（含 bare-commit-guard-hook）——這是 plumbing 命令的固有行為，不是刻意繞過；guard 存在的目的是攔截「範圍不明的裸 commit」，本配方以步驟 7 的自我驗證取代 guard 的把關角色，提交範圍由程式碼結構保證且提交後即時核驗，不削弱其防護意圖。

### 隔離索引提交的完整性要件

上文配方容易被誤讀為「用了 `GIT_INDEX_FILE` 就已隔離」。實際上完整的隔離提交需同時滿足三個要件，任一項缺失即整體失效：

| 要件 | 內容 | 對應步驟 |
|------|------|---------|
| 1. 清單來源獨立於共用 index | 決定要提交哪些檔案的清單，必須取自呼叫端已知的精確來源（如 ticket `where.files` 宣告、或函式呼叫者作為引數傳入的檔案清單），禁止用 `git diff --cached --name-only` 或任何讀取共用 index 目前 staged 狀態的命令產生清單。此要件有第二維：`git status --porcelain` 反映整個工作區，多 PM session 並行時必然摻入他 session 尚在撰寫的檔案，清單來源同時須具備 session 歸屬過濾（見下方「工作區維度」小節） | 步驟 4（`git add -- <exact-file-1> <exact-file-2>`）的引數來源 |
| 2. 寫入使用 GIT_INDEX_FILE | 全程操作（read-tree / add / write-tree）在獨立臨時 index 中進行，不觸及共用 index | 步驟 2-6 |
| 3. 提交前以 tree 層級自檢範圍 | 建立 commit 物件前後皆須核對變更範圍恰為預期清單。可在步驟 5 產生 `TREE_SHA` 後立即以 `git diff-tree --no-commit-id --name-only -r HEAD <TREE_SHA>` 自檢（早於建立 commit 物件，發現不符即可提前放棄，不需先耗費一次 commit-tree），或沿用步驟 7 既有的 `git diff --name-only <OLD_HEAD> <COMMIT_SHA>`（commit 建立後比對）；兩者比對邏輯等價，擇一即可但不可省略 | 步驟 5 之後（提前版）或步驟 7（既有版） |

**Why**：要件 1 與要件 2 保護的對象不同——要件 2（`GIT_INDEX_FILE`）只隔離「寫入端」，確保臨時 index 的內容不被其他並行程序寫入干擾；但若決定「寫入端該寫入什麼」的清單來源（要件 1）仍取自共用 index 的目前狀態，隔離在入口就已經漏掉——清單本身可能已摻入其他並行程序剛好也 staged 到共用 index 的檔案，後續全程獨立操作只是把「已經錯誤的清單」精確地提交進去。要件 3 是最後一道防線，防止清單變數被 shell 展開錯誤、路徑筆誤帶入非預期檔、或 read-tree 基底與 HEAD 不一致等清單以外的失誤流入最終 commit。

**Consequence**：不滿足要件 1 時，維護者複製本配方常會沿用規則七主文「先核對現有共用 index 內容」的核對習慣作清單來源——因為全程操作看似「隔離」，出錯時更難聯想到問題出在清單來源而非寫入端；且要件 1 失守時，要件 2、3 仍會「正確地」執行完畢（`GIT_INDEX_FILE` 隔離無誤、diff 自檢也會「通過」，因為自檢比對的正是同一份已經錯誤的清單），三個環節各自看起來都沒有問題，只有整體行為（提交範圍）是錯的。

**反例**（實證）：commit `a7caabf4f`（2026-08-21，目錄級 where.files 宣告攔截功能提交）示範要件 1 失守的具體樣態——清單來源改用 `git diff --cached --name-only` 讀取共用 index 目前 staged 狀態，即使後續仍以 `GIT_INDEX_FILE` 隔離寫入、產生 tree、建立 commit，仍把另一張並行進行中 ticket 的 metadata 檔案（未在本次任務清單內，當時恰好也 staged 在共用 index）一併提交進去。三個要件中只有第一項出錯，但因清單是整個配方的輸入起點，錯誤會沿全程配方精確複製到最終 commit——其餘兩項做得再確實，也無法補救清單本身已經錯誤。

**要件 1 的工作區維度**：清單來源即使不讀共用 index（例如改讀 `git status --porcelain`），仍可能摻入非本次提交對象的檔案——多 PM session 並行的環境下，`git status --porcelain` 反映的是整個工作區，必然包含他 session 尚在撰寫、未完成的檔案。`has_active_background_agents()` 這類「有無活躍背景代理人」的整批跳過判準只擋「本 session 自己派發、追蹤中的代理人」這一種情境，無法涵蓋「他 session 直接 CLI 操作、未經派發追蹤」或「他 session 已完成派發但尚未輪到自身 turn-end」的情形。完整清單來源獨立性因此需要同時滿足兩維：獨立於共用 index（防夾帶他人已 staged 內容）**且**獨立於工作區其他 session（防誤提交他 session 在途工作）。已驗證實作見 `ticket-md-auto-commit-hook.py` 的 `get_session_claimed_ticket_ids`（以 `.claude/lib/pm_registry.py` 的 session 認領清單為正歸屬判準，歸屬無法判定時保守排除）。

上述完整性要件涵蓋的是**空間維度**——決定「提交了哪些檔案」的環節（清單來源、寫入隔離、範圍自檢）。**基準有多新**是另一個獨立維度，上述要件對此無鑑別力，見下方「隔離索引 CAS 的時間維度要件」小節。

### 隔離索引 CAS 的時間維度要件：基準釘選與收尾清理

**與完整性要件的關係**：上方完整性要件回答「提交了哪些檔案」（空間維度），本節回答「基準有多新」（時間維度）。兩者互不重疊，任一項缺失都會使配方整體失效。本節與「規則七核對步驟的版本邊界：過期 index 快照」（見下方）同一根因——index 與 HEAD 是兩個獨立前進的平面——但發生在隔離索引 CAS 路徑本身，而該路徑正是被推薦用來取代共用 index、容易讓人誤以為已經免疫此類風險的做法。

#### 要件 A：基準必須釘選為變數，禁止在配方任一步驟寫 HEAD 符號

**失效機制**：配方步驟 3（`read-tree`）與步驟 6（`commit-tree -p`）分屬不同時刻。若兩處都用 `HEAD` 符號而非釘選的 `$OLD_HEAD` 變數，其間若有並行寫入推進了 HEAD，`read-tree` 讀到的樹狀態與 `commit-tree` 記錄的 parent 便分屬兩個不同基準——tree 內容停留在舊 HEAD，parent 卻指向新 HEAD，形成「未包含新內容、卻聲稱以新內容為 parent」的 commit，效果等同靜默回滾新 HEAD 帶入的變更。Bash 工具的 shell 變數不跨呼叫存活（見本檔開頭「持久狀態意識」），配方若拆成多個 Bash 呼叫執行，每次重新解析 `HEAD` 符號的視窗期尤其大。

**為何完整性要件擋不住**：要件 2（`GIT_INDEX_FILE`）保護的是寫入端不受外部並行寫入干擾，不保護「基準本身是否夠新」；要件 3（tree 層級自檢）若同樣以 `HEAD` 符號比對，比對的是「此刻已推進的新 HEAD」而非「commit 實際採用的基準」，只要自檢時機晚於基準漂移就會通過——新 HEAD 與新 commit 的差集看起來合理，真正遺失的是介於兩者之間、已被跳過的那次推進。

**CAS 舊值是唯一偵測點**：步驟 8 `git update-ref HEAD "$COMMIT_SHA" "$OLD_HEAD"` 帶入的舊值若寫成 `HEAD`，該符號在執行當下自我解析為目前 HEAD，與比較基準恆相等，CAS 檢查形同虛設；寫入釘選的 `$OLD_HEAD` 變數則會在 HEAD 於期間被推進時，因舊值與目前 HEAD 不符而**失敗**，而非覆蓋——這是配方全程唯一能偵測到本情形的環節，其餘步驟即使正確執行也偵測不到。

**實證**（commit `4bd0e2ac`，本專案 2026-09-08）：`read-tree` 與 `commit-tree -p` 分屬兩次 Bash 呼叫，其間並行 session 提交了 `eab601b2`（對某 ticket md 的 `blockedBy` 欄位變更）。`4bd0e2ac` 的 tree 取自舊 HEAD、parent 卻指向新 HEAD，靜默回滾了 `eab601b2` 的變更；由並行代理人以正向 commit `f7bd7fa0` 修復。

**最小重現**（可自行執行驗證，`$D` 為任一臨時 repo；已實測，輸出與註解一致。以 Bash 工具執行時，`$D` 要先代入字面絕對路徑：PreToolUse 守衛看不出 `git -C "$D" commit` 作用在哪個 repo，會擋下）：

```bash
printf 'v1\n' > "$D/a.txt"; git -C "$D" add a.txt; git -C "$D" commit -q -m base

# 呼叫 1：read-tree 用 HEAD 符號，此刻解析為 base commit
TEMP=$(mktemp -u)
GIT_INDEX_FILE=$TEMP git -C "$D" read-tree HEAD

# 期間，並行 session 推進 HEAD
printf 'peer\n' > "$D/b.txt"; git -C "$D" add b.txt
git -C "$D" commit -q -m "peer advances HEAD"

# 呼叫 2：本方繼續作業，parent 同樣用 HEAD 符號（此刻已解析為 peer 的新 HEAD）
printf 'v2\n' > "$D/a.txt"
GIT_INDEX_FILE=$TEMP git -C "$D" add a.txt
TREE=$(GIT_INDEX_FILE=$TEMP git -C "$D" write-tree)
COMMIT=$(git -C "$D" commit-tree "$TREE" -p HEAD -m "mine, parent=HEAD symbol")

# CAS 舊值同樣用 HEAD 符號，自我解析為新 HEAD，比較恆相等，必然成功
git -C "$D" update-ref HEAD "$COMMIT" HEAD

git -C "$D" log --oneline                 # peer 的 commit 仍留在歷史中，看似正常
git -C "$D" show HEAD:b.txt               # fatal: path 'b.txt' exists on disk, but not in 'HEAD' —— 靜默回滾證實
```

**Action**：配方步驟 1、3、6、8 全部使用 `$OLD_HEAD` 變數，不論配方是否跨多個 Bash 呼叫執行；跨呼叫執行時，`$OLD_HEAD` 須以檔案或明確重述傳遞（shell 變數不跨呼叫存活），不可省略釘選改用符號簡化。

#### 要件 B：CAS 成功後清理共用 index 的過期 entry

**Why**：隔離索引的設計目的是不觸碰共用 index，但這也意味著——CAS 推進 HEAD 之後，共用 index 中任何與本次 commit 重疊的既有 entry，都相對新 HEAD 變成過期快照。機制與「規則七核對步驟的版本邊界」章節相同（index 與 HEAD 是兩個獨立前進的平面），差別在於此處的成因是**自己剛才的 CAS**，而非他方並行提交或 pathspec 提交，因此容易被忽略——直覺上「全程沒碰共用 index」等同「共用 index 不受影響」，但 HEAD 移動本身就足以讓共用 index 中的既有 entry 過期。

**Consequence**：不清理時，下一次任何裸 commit（不論由誰、為何目的觸發）都會把這些過期 entry 寫回歷史，等同再次回滾 CAS 剛推進的內容——`git diff --cached --name-only` 的檔名核對對此無鑑別力，與「版本邊界」章節同一侷限。

**判定準則（三平面比對，非單一問句）**：不可只問「共用 index 是否有新 HEAD 沒有的內容」——CAS 剛推進 HEAD 後，index 中殘留的可能是（a）自己被取代的舊草稿（CAS 之前就已 staged、此後未再變動），也可能是（b）他人在途、尚未進入任何 commit 的獨立工作；兩者都會呈現「index 有新 HEAD 沒有的內容」，若只問這一句會把 (a) 誤判為 (b) 而放著不清，或把 (b) 誤判為 (a) 而清掉他人尚未提交的工作。正確判準改比對三個平面——CAS 自己記錄的舊基準（`$OLD_HEAD`，剛執行過 CAS 因此仍可直接取用，不需另行推斷）、共用 index、新 HEAD：index 內容與新 HEAD 相同 → 已一致，無需處理；index 內容恰與 `$OLD_HEAD` 相同 → 正是本次 CAS 取代前的內容，判定為過期快照；index 內容與兩者皆不同 → 找不到來源可以解釋為何是那個版本，判定為他人在途工作。可執行版本見上方配方步驟 10。

**第四平面：提交前快照（`ticket track commit` 的實作）**：三平面無法辨認一種己方來源——提交前自己 stage 過、之後又改了檔的中途版本（含 `git mv` 後改檔）。這個版本從未進入任何 commit，與 `$OLD_HEAD`、新 HEAD 都不同，會被判為他人在途而不清理，提交後留下 `MM`。`git_ops.commit_files_isolated` 因此在讀工作區（步驟 4）之前，先快照本次路徑的共用 index entry。收尾時，下列三條件同時成立的 entry 判為己方，並同步到新 HEAD（`git_ops._is_superseded_pre_commit_stage`）：

1. 路徑以整檔提交。append-only 路徑只提交「HEAD 加上本次行」，不算。
2. 本次 commit 確實改動該路徑。
3. entry 自快照後未變動，且不是衝突 stage。

成立的理由：整檔提交讀的是工作區全文，被取代的 stage 若保留，下一次裸 commit 會把該路徑回滾到 stage 版本，等於回滾本次提交。以下情形仍依三平面判為他人在途，不清理：快照後才出現的 stage、本次未改動的路徑、append-only 路徑。手動執行本配方時，步驟 10 未做快照，else 分支須自行確認是否為己方中途暫存。來源：tarrragon/claude#55。

**處置**：

| 判定結果 | 處置 |
|---------|------|
| 過期快照（恰與 `$OLD_HEAD` 相同） | `git restore --staged <path>` 重設回新 HEAD |
| 他人在途工作（與 `$OLD_HEAD`、新 HEAD 皆不同） | 不清理，改為通知對方；`git restore --staged` 會清掉對方尚未提交的暫存內容 |

**實證**：一次 CAS 提交後，共用 index 留下六個檔案的過期 entry（皆為該次提交剛推進的內容），在被裸 commit 觸發前偵測並清除。

### 規則七核對步驟的粒度邊界：檔案內夾帶

**現象**：規則七主文的正確替代（精確 `git add <exact-path>` → `git diff --cached --name-only` 核對 → 裸 `git commit`）以「核對 index 只含目標檔」為安全依據。此依據隱含一個未明示的前提——目標檔本身的內容是乾淨的。當目標檔本身就含有他人尚未 stage 的編輯時，前提不成立，核對步驟對此完全無鑑別力。

**Why**：`git diff --cached --name-only` 的輸出粒度是檔名，不是 hunk。`git add <path>` 的最小可定址單位是整個檔案的當下工作區內容——沒有「只 add 自己寫的那幾行」這種操作（`git add --patch` 除外，見下）。目標檔正是被夾帶的那個檔時，核對指令印出的檔名清單與「乾淨」情境完全相同，兩者在檔名層級無法區分。

**Consequence**：不理解此邊界時，容易誤以為規則七三步驟已提供完整防護，對「同檔案已有他人未 stage 編輯」的情境掉以輕心。實例（本專案 2026-08-24）：PM 於 `docs/work-logs/topic-assignments.txt` 追加一行後刻意不 stage，等在途代理人完成後再提交；代理人收尾時對同一檔案執行 `git add` 後裸 commit，核對步驟印出的檔名清單正確無誤，但 commit 內容同時含代理人自己的行與 PM 未 stage 的行。本例內容無害（兩行皆語意正確），但機制若發生在語意衝突或未完稿的編輯上，會直接把未完成的內容提交進歷史。

**Action**：

| 情境 | 處置 |
|------|------|
| 目標檔可能含他人未 stage 的獨立 hunk，且工具支援互動式 staging | `git add --patch <path>`，逐 hunk 確認後再 stage，取代整檔 `git add` |
| append-only 共用檔（如 `docs/work-logs/topic-assignments.txt`，每次 `ticket create` 皆追加一行，結構性熱點） | 約定由單一方（例如固定由 PM）負責提交該檔，其餘方只編輯不 commit；或改用 `git add --patch` |
| 無法確認目標檔是否乾淨 | commit 前先 `git diff <path>`（非 `--cached`）檢視工作區相對於 index 的差異，確認無非預期的既有未 stage 內容混入 working tree 版本 |

**與根因的關係**：本節與上方「變體：檔案級共用」章節（PC-BAL-008）同根因——`git add` 讀的是磁碟當下內容，無法區分「誰寫的哪一行」。PC-BAL-008 該章節處理的是兩張正式 ticket 的 `where.files` 重疊；本節額外指出**核對步驟本身**（而非僅 `git add` 動作）對此邊界無鑑別力，且將處置範圍擴及非 ticket 的 append-only 共用檔案。**邊界（不變）**：本節不改變規則七既有禁止事項——`git commit -- <path>` / `--only` / `-o` / `-i` 的禁令與其論證維持不變，本節是核對步驟侷限性的補充說明，非規則修訂。

### 規則七核對步驟的版本邊界：過期 index 快照

**現象**：核對步驟（`git diff --cached --name-only`）驗證的是 index 中有哪些檔案，不是這些檔案的內容有多新。index entry 是 `git add` 當下的內容快照，HEAD 之後若被其他路徑前進，該 entry 相對於新 HEAD 就成了舊版本，但在檔名層級與「剛 add 的最新內容」完全無從區分。核對通過、裸 commit 執行，檔案內容被回滾至舊版本，全程無警告。

**Why**：index 與 HEAD 是兩個獨立前進的平面。`git add` 只寫 index，不讀 HEAD；HEAD 前進（他方 commit、`merge`、`rebase`、`pull`）也不改寫既有 index entry。兩者失去同步時，index 相對新 HEAD 呈現為「staged 的舊內容」，而 `--name-only` 的輸出粒度是檔名，看不到版本維度。

**產生路徑**（兩條，後者不需任何一方違反規則七）：

| 路徑 | 機制 | 需違反規則七？ |
|------|------|--------------|
| A：pathspec 提交後 index 未寫回 | `git commit -- <path>` / `--only` / `-o` 以 HEAD 建臨時 index 提交，提交後不寫回共用 index，先前 `git add` 的 entry 原封留著，相對新 HEAD 已是舊內容 | 是（但非並行期間 `bare-commit-guard-hook.py` 僅 WARN 不阻擋，該路徑實際可被執行） |
| B：HEAD 由他方前進 | 己方 `git add <path>` 後，另一 session 以隔離索引 CAS 提交同一檔案的新版本（或發生 `merge` / `rebase` / `pull`），HEAD 前進而共用 index entry 未動 | 否——雙方各自都遵守規則，屬並行環境的結構性現象 |

路徑 B 是本節的主要理由。隔離索引 CAS 普及後（見上方「隔離索引提交」小節），HEAD 在他方 `git add` 與裸 commit 之間前進的機會隨之增加。

**Consequence**：檔案內容退回舊版本並寫入歷史。ticket md 的情形是狀態欄位被回滾（`in_progress` 變回 `pending`）；程式碼檔則是整份退版。歷史外觀完全正常——被覆寫的那個 commit 仍在 `git log` 中，只有比對檔案內容才看得出回滾，無任何異常訊號可供事後歸因。

**最小重現**（可自行執行驗證，`$D` 為任一臨時 repo。以 Bash 工具執行時，`$D` 要先代入字面絕對路徑：PreToolUse 守衛看不出 `git -C "$D" commit` 作用在哪個 repo，會擋下）：

```bash
printf 'v1\n' > "$D/a.txt"; git -C "$D" add a.txt; git -C "$D" commit -q -m base
printf 'v2\n' > "$D/a.txt"; git -C "$D" add a.txt     # 共用 index = v2
printf 'v3\n' > "$D/a.txt"                            # working tree = v3

# 他方以隔離索引 CAS 提交 v3（完全不碰共用 index），HEAD 前進
OLD=$(git -C "$D" rev-parse HEAD)
GIT_INDEX_FILE=$(mktemp -u) sh -c "
  git -C '$D' read-tree $OLD
  git -C '$D' update-index --add a.txt
  T=\$(git -C '$D' write-tree)
  N=\$(git -C '$D' commit-tree \$T -p $OLD -m 'peer commits v3')
  git -C '$D' update-ref \$(git -C '$D' symbolic-ref HEAD) \$N $OLD"

git -C "$D" diff --cached --name-only    # a.txt —— 核對通過，index 確實只含目標檔
git -C "$D" show HEAD:a.txt              # v3
git -C "$D" show :a.txt                  # v2 —— index entry 相對新 HEAD 已過期
git -C "$D" commit -q -m "bare commit after passing the name-only check"
git -C "$D" show HEAD:a.txt              # v2 —— 內容被回滾，git log 三個 commit 外觀正常
```

**Action**：

| 情境 | 處置 |
|------|------|
| 通過核對步驟後、裸 commit 之前（並行環境常態） | 加一道版本比對：`git show :<path>` 與 `git show HEAD:<path>` 內容不同時，確認差異是自己這次的編輯，而非 index 停留在舊版本 |
| 無法判斷 index entry 是過期快照還是刻意暫存的中間版本 | 三平面比對——`git show HEAD:<path>`（HEAD）、`git show :<path>`（index）、`cat <path>`（working tree）。index 內容既非 HEAD 亦非 working tree，且無從說明為何是那個版本時，視為過期 |
| 已判定為過期快照 | `git restore --staged <path>` 將 index 重設回 HEAD，再重新精確 `git add <path>` 取當下 working tree 內容 |
| 高頻/高衝突路徑 | 改用上方「隔離索引 CAS 配方」——以 `read-tree` 從當下 HEAD 重建臨時 index，內容不取自共用 index，本邊界自然不適用 |

**與既有兩則邊界的關係**：三則邊界的失效維度互不重疊——「隔離索引 CAS」處理三步驟間的**時序窗口**，「檔案內夾帶」處理同一檔案內的 **hunk 粒度**，本節處理 index entry 相對 HEAD 的**版本新舊**。**邊界（不變）**：本節同樣不改變規則七既有禁止事項，`git commit -- <path>` / `--only` / `-o` / `-i` 的禁令與其論證維持不變。

**與既有防護層的關係**：`.claude/hooks/bare-commit-guard-hook.py` 以「裸 commit 可用 staged 快照驗證安全性」為放行前提（見該檔 docstring）。過期快照使該前提在內容維度失效：檔名範圍驗證仍通過，內容卻是舊版。該 hook 的防護標的是**範圍過寬**（吸入他人檔案），本節的失效形態是**範圍正確而內容過舊**，兩者不互相涵蓋。

### 規則七的涵蓋擴充：衝突合併收尾的廣域 staging

**現象**：`git merge` 產生衝突後，以 `git add -A` / `git add .` / `git commit -a` 完成該合併，工作區內與本次合併無關的未暫存編輯一併寫進 merge commit。commit 成功、退出碼 0、內容正確、訊息正常——與規則七既有四項禁令一樣屬零訊號的靜默污染。

**Why**：`git add -A` 的定址範圍是整個工作區，不是「本次合併涉及的檔案」。衝突狀態特別容易誘導廣域 staging——`git status` 在衝突期間列出的 unmerged 檔案讓人以為 staging 範圍已被合併狀態限定，實際上 `-A` 照樣掃過工作區的每一個修改。merge commit 的多 parent 結構又使事後歸因困難：diff 相對於哪個 parent 計算會給出不同答案，「這個變更是合併帶進來的還是被捲進來的」不容易一眼判定。

**Consequence**：輕則 provenance 污染——merge commit 的 diff 含其標題所述範圍外的變更，後續考古把 A 的工作歸因到這次合併。重則提交半成品（捲入的編輯尚未完稿）或造成覆蓋（兩方同時編輯同檔）。與規則七既有禁令的差別在於，本路徑不需要任何 pathspec 形式，單純 `git add -A` 即觸發，故四項禁令對它全數無效。

**實證**（本專案 2026-08-26，merge commit `89c57a1c9`）：並行 session 合併 worktree 分支時產生衝突，收尾提交把本 session 代理人尚未提交的 `.claude/pm-rules/parallel-dispatch.md` 編輯捲入。判定「內容來自工作區」用三方行數比對：

| 觀測 | 值 |
|------|-----|
| parent 1 該檔行數 | 1020 |
| parent 2 該檔行數 | 1020 |
| merge 結果該檔行數 | 926 |
| 該檔是否在 incoming 變更範圍（`git diff --name-only <p1>...<p2>`） | 否 |

合併結果含有兩個 parent 皆不存在的內容，且該檔不在合併的變更範圍內，唯一來源即工作區。**本次是代理人 `ticket track commit` 的檔數自我驗證（預期兩檔實得一檔）才暴露**——一般提交流程沒有這道自我驗證，捲入不會產生任何訊號。

**Action**：

| 情境 | 處置 |
|------|------|
| 衝突解決完畢，準備收尾提交 | 精確 `git add <衝突檔>` → `git diff --cached --name-only` 核對 index 僅含衝突檔與本次合併應有的變更 → `GIT_EDITOR=true git merge --continue`。存在 MERGE_HEAD 時 `bare-commit-guard-hook.py` 拒絕裸 `git commit`；完成合併只有 `merge --continue` 一條路徑，放棄走 `git merge --abort` |
| 需自訂合併訊息 | 先把訊息寫入 `$(git rev-parse --git-path MERGE_MSG)` 所指的檔，再執行上列收尾指令。`git merge --continue` 不接受任何引數（`-m`、`--no-edit` 皆報錯） |
| 共用 checkout 需合併 | 合併一步完成；禁以 `git merge --no-commit` 開頭、把未收尾的合併留給另一個 session。合併報 `Unable to write index` 的檢查與處置見〈兩段式合併禁令（MERGE_HEAD 空窗）〉 |
| 合併前工作區已有未暫存的無關編輯 | 合併前先處置（提交或 `git stash`），不留在工作區等合併結束——`-A` 之外，衝突期間的多次 `git add` 也容易誤觸 |
| 已發生捲入 | 依規則七既有條文：**不得** `revert` / `reset --soft` / `commit --amend` / 反向套用。被捲入的內容與他方同窗口的合法寫入在 diff 上不可區分，任一還原動作都會連帶撤銷後者。記錄 commit SHA 與檔案清單於 ticket，上報 PM |

**與既有防護層的關係**：派發骨架（`agent-dispatch-template.md` / `dispatch_skeleton.py` 的 `SKELETON_TEMPLATE_NORMAL`）的 Forbidden 行已同時禁 `git add . / git add -A` 與 `git commit -a`，涵蓋本節兩種載體；缺口原本只在規則七主文——規則七列的是四種 pathspec 形式，未把廣域 staging 納入自身射程，本節補此涵蓋。`bare-commit-guard-hook.py` 於 MERGE_HEAD 存在時拒絕裸 commit，涵蓋「以裸 commit 收尾」這條路徑；廣域 staging（`git add -A` 後走 `merge --continue`）仍無強制層。`dispatch-staging-phrase-guard-hook.py` 檢查派發 prompt 的片語完整性，不涵蓋 merge 收尾。強制層是否加碼屬另一議題，不在本節範圍。

**與 PC-BAL-008 的歸屬判定**：本機制**應併入 `PC-BAL-008` 作為新變體**，不另立 error-pattern。判定依據三項——(1) 該 PC 的根因抽象層是「commit 範圍大於意圖且無訊號」，本節是同一抽象下的另一載體，該 PC 已用「變體：檔案級共用」章節容納過一次相同性質的擴充；(2) 讀者遇到「commit 含非預期檔案」時只需查一份文件，另立新 PC 會迫使讀者在兩份相似文件間先判定載體差異，而該判定正是事發當下最難做的；(3) 該 PC 的預防措施（隔離索引、commit 後驗證錨定 SHA 而非 `HEAD`）對本節同樣適用，另立會整段重複。**併入的代價**：該 PC 標題含 `parallel-agent`，而本機制在單 session 自行合併時亦會發生，併入時需於變體章節明示此差異。

### 兩段式合併禁令（MERGE_HEAD 空窗）

**Why**：`git merge --no-commit` 開頭、另一個 Bash 呼叫才收尾時，兩次呼叫之間 MERGE_HEAD 與半合併的 index 留在共用 working tree，長度不受控，他方的 `git add`／`git commit` 作用在這個狀態上。

**Consequence**：他方的裸 commit 實際完成該合併（多 parent，內容含半合併 index），provenance 污染且零訊號；`bare-commit-guard-hook.py` 於 MERGE_HEAD 存在時拒絕裸 commit，空窗期間並行 session 的提交表現為無來由的失敗。

**Action**：共用 checkout 內的合併在單一 Bash 呼叫內完成。同一 session 解完衝突並以 `GIT_EDITOR=true git merge --continue` 收尾屬合法，不得把未收尾的合併留給另一個 session。合併報 `Unable to write index` 視為狀態不一致的警報（`PC-169`、`IMP-V1-005`），不直接 commit 完成，也不直接再執行一次合併，先查：

| 檢查 | 判讀與處置 |
|------|-----------|
| `git log --oneline -1` 對照 HEAD 是否已前移 | HEAD 已前移而 index 過時（fast-forward 的非原子性）：依 `IMP-V1-005`，先 `git reset` 重建 index 對齊 HEAD，再繼續任何 commit |
| MERGE_HEAD 是否殘留（`git rev-parse -q --verify MERGE_HEAD`） | 殘留：先 `git merge --abort`，再重新合併（`PC-169`） |

#### 變體：合併途中 HEAD 被他方推進（update_ref 失敗）

**Why**：`git merge` 先寫 index 與工作區，最後才更新 HEAD 參照（git 內部的 update_ref 步驟，會比對 HEAD 舊值），兩步之間不是原子操作。共用 checkout 中有其他 session 以隔離索引 CAS 高頻推進 HEAD 時，這段空窗內只要 HEAD 前進，舊值比對就會失敗。

**Consequence**：git 先印出 `fatal: update_ref failed for ref 'HEAD': … is at <X> but expected <Y>`，接著仍印出 `Merge made by the 'ort' strategy.`。輸出看似成功，實際上 HEAD 沒有前進，MERGE_HEAD 卻留了下來，合併結果的檔案也已 staged、工作區已改寫。這就是上文的 MERGE_HEAD 空窗，只是並非刻意分兩段造成：他方的裸 commit 會被守衛擋下，若繞過守衛，則會把這批 staged 檔夾帶進去。

**Action**：

| 步驟 | 動作 |
|------|------|
| 辨識 | 三個訊號同時成立：輸出含 `update_ref failed`、`git rev-parse -q --verify MERGE_HEAD` 有值、`git rev-parse HEAD` 不是新合併提交 |
| 禁止 | 不以裸 `git commit` 收尾（守衛拒絕，且會把當下的 index 原樣提交）；不直接重跑 `git merge` |
| 處置一（保留合併結果） | 以隔離索引 CAS 補提交，步驟見下方清單 |
| 處置二（放棄重來） | `git merge --abort` 還原後，改走下一列的預設路徑 |
| 預設路徑 | 共用 checkout 合併 worktree 分支時，直接使用 worktree skill 的 `merge` 子命令（隔離索引 CAS 合併，內建空合併守衛、三方合併、衝突中止與 index 同步重試），不手動 `git merge` |

**處置的選擇**：合併結果包含已手動解完的衝突、重來的成本高時，選處置一；其餘情況選處置二，再走預設路徑。處置二不需要手寫 git 底層指令，出錯的面較小。

**處置一的步驟**：

1. 以臨時 `GIT_INDEX_FILE` 從當前 HEAD `git read-tree`，記下這個 HEAD 作為舊值。
2. 逐檔把合併結果的 blob 以 `git update-index --cacheinfo` 套入臨時 index。
3. `git write-tree` 取得 tree。若 tree 等於第一親代的 tree，代表沒有套入任何變更：停手，改走處置二，不要建提交。
4. `git commit-tree` 以「舊值、分支」為雙親代建立提交，再以 `git update-ref HEAD <新提交> <舊值>` 推進。舊值比對失敗代表 HEAD 又被推進，回到步驟 1 重做。
5. 推進成功後執行 `git merge --quit` 清除合併狀態，再逐檔比對 HEAD、index、工作區三平面是否一致。

**手寫 CAS 腳本的陷阱**：在 zsh 中把多行檔案清單放進未加引號的變數再 `for f in $FILES` 迴圈，zsh 不會做字詞切分，整串會被當成單一路徑；`update-index` 因此沒有套入任何變更，產生 tree 與第一親代相同的空合併（`PC-169` 同形）。檔案清單一律以 `git diff -z` 輸出、交給陣列或程式語言處理；或直接使用預設路徑的子命令。

### 進行中操作的裸 commit 收尾（cherry-pick、revert、rebase）

**Why**：MERGE_HEAD 空窗的機制同樣存在於其他會在中途停下的操作。cherry-pick 或 revert 停下時留下 CHERRY_PICK_HEAD 或 REVERT_HEAD，rebase 停下時留下 rebase-merge（或 rebase-apply）目錄；git 對裸 `git commit` 的處理不檢查是誰發起了這個操作。

**Consequence**：以暫存 repo 實測，由旁觀者對無關檔案 add 後裸 commit：

| 發起者的狀態 | 旁觀者裸 commit 的結果 |
|------|------|
| cherry-pick 或 rebase 遇衝突，尚未解決 | git 自身以 unmerged 路徑拒絕，不成立 |
| cherry-pick 遇衝突，發起者已解決並 stage | 旁觀者的 commit 帶走發起者的內容，訊息被取代，CHERRY_PICK_HEAD 被清除，發起者的 `cherry-pick --continue` 失敗 |
| `revert --no-commit`，或 revert 衝突已解決並 stage | 同上，REVERT_HEAD 被清除，發起者的 `revert --continue` 失敗 |
| rebase 遇衝突，發起者已解決並 stage | 旁觀者的 commit 落在 detached HEAD，吸收發起者正在重放的那個 commit 並蓋掉其訊息；發起者的 `rebase --continue` 仍回 rc=0，最終歷史少了那個 commit |
| `rebase -i` 在 edit 停下 | 不夾帶內容，但旁觀者的 commit 進入發起者的 rebase 歷史，旁觀者以為提交在原分支 |
| `cherry-pick --no-commit` 無衝突 | 沒有進行中狀態，屬一般的 staged 內容夾帶，由並行期 staged 範圍判定處理 |

這些結果都只有一個 parent，沒有合併收尾那種兩個 parent 的外觀證據，事後更難察覺。

**Action**：

| 情境 | 處置 |
|------|------|
| 自己發起的 cherry-pick 或 revert，衝突已解決 | 精確 `git add <衝突檔>` → 核對 index → `GIT_EDITOR=true git cherry-pick --continue`（或 `revert --continue`）。自訂訊息先寫入 `$(git rev-parse --git-path MERGE_MSG)` 所指的檔 |
| 自己發起的 rebase，衝突已解決 | 同上，收尾用 `GIT_EDITOR=true git rebase --continue`。自訂訊息先寫入 `$(git rev-parse --git-path rebase-merge/message)` 所指的檔 |
| 自己發起的 `rebase -i`，在 edit 停下要分拆 commit | 裸 `git commit` 照常可用，守衛只提醒；`--amend` 不受影響 |
| 裸 commit 被拒，而操作不是自己發起的 | 停手回報，不代為收尾，也不 `--abort`——放棄會毀掉他方進行中的操作 |

**強制層**：`bare-commit-guard-hook.py` 在 CHERRY_PICK_HEAD 或 REVERT_HEAD 存在，或 rebase-merge、rebase-apply 存在且沒有 `rebase-merge/amend`（衝突停下）時，拒絕裸 commit；有 `amend`（edit 停下）時只提醒。偵測目錄依序取命令的 `-C`、payload 的 cwd、專案根，狀態檔路徑以 `git rev-parse --git-path` 取得，所以 worktree 內的操作也能正確判讀。命令無法解析、但存在上述任一狀態時，不論是否有其他 session 正在派發都拒絕。偵測本身失敗（逾時、目錄不存在）時放行，並同時寫 stderr 與日誌。未實測：rebase-apply（am 型）路徑，以及 edit 步驟本身發生衝突時是否仍留有 `amend` 檔。

### 守衛如何辨識 commit：位置判定、任意位置掃描與殘留範圍

**Why**：守衛只看得到 Bash 工具收到的命令字串，看不到執行時展開的內容。「這個字串裡有沒有一次 git commit」只能靠解析推定，推定必有不準之處。辨識模型決定守衛的失效方向，所以須明寫它漏判什麼、誤判什麼，讀者才不會把「守衛沒擋」當成「命令安全」。

**Consequence**：把守衛當作完備防線的讀者，會在殘留類別上放心使用規則七禁止的寫法；把誤判當作守衛故障的讀者，會繞過守衛而非改寫命令。兩種誤讀都使守衛的保護失效。

**Action**：先讀下面三張表，再決定命令寫法。

#### 兩種辨識模型

| 模型 | 判定方式 | 使用者 |
|------|---------|--------|
| 位置判定（預設） | 只在命令位置找 git，並逐一剝除白名單內的前綴命令（env、time、xargs 等）與遞迴解析 shell -c、eval | 提示型 hook：漏判的後果只是少一則提醒 |
| 任意位置掃描（scan） | 位置判定之外，另掃每個語句中的每個 git token，echo、printf 之後的參數與 `command -v` 除外 | 阻擋型守衛：漏判的方向是放行，所以寧可多找 |

位置判定的漏判集合沒有上界，因為凡接受命令作為參數的程式（setsid、ionice、strace 等）都須逐一收錄。掃描模式不依賴白名單，漏判集合縮為下一節的封閉類別。解析結果帶 `via_scan` 標記：位置判定命中為假，只有掃描命中才為真。

守衛端的處置：只有掃描命中、沒有任何位置命中時，辨識不確定，比照「命令無法解析」處理。分級守衛在並行派發期阻擋、非並行期只提醒；以狀態為判決條件的守衛，仍須遇上風險狀態才阻擋。有位置命中時，丟棄掃描命中，處置不變。

#### scan 模式仍漏判的封閉類別

| 類別 | 為何漏判 | 偵測承擔者或不承擔的理由 |
|------|---------|-------------------------|
| shell 別名與函式 | 命令字串只含別名名稱，展開內容在 shell 內，不在字串中 | 文字層無法承擔。別名展開後仍是 git，故由 git 層的 ref 事件承擔；目前沒有已實作的 ref 事件後盾，等同不承擔 |
| 變數或命令替換組出的命令 | 命令名稱要執行時才決定，靜態不可判定 | 不承擔：任何文字解析模型都無法處理。同上，ref 事件層若實作可承擔 |
| 字串形式的腳本載體（su -c、script -c、sg -c） | 腳本內容是單一字串，掃描不展開這幾個載體 | 不承擔：載體是有限集合，且合作中的 session 極少使用；收錄成本高於漏判後果 |
| echo 引號內的命令替換 | echo 之後的參數是掃描的刻意例外，否則 echo 內文字會大量誤判 | 不承擔：例外是誤判與漏判的取捨，取誤判較小的一側 |
| 遠端或容器內執行（ssh、docker exec、kubectl exec） | 掃描會命中，但命令作用在另一個 repo，不是守衛保護的 repo | 有意的保守誤判，見下節；判定目標與實際作用目標不一致，不另行承擔 |

提示型 hook 仍用位置判定，白名單未收錄的前綴命令對它們依舊漏判，後果只是少一則提醒，不另行處理。

**判讀**：守衛沒有反應，不等於命令通過了規則七。上表五類不論守衛如何設定都不會被文字層攔下，須由執行者自律。

#### 並行期工作位置的放行殘留

**判定基準**：commit 目標取同一條命令內全部 commit 呼叫的聯集（例如以 `&&` 串接的多個 commit），條目的工作位置等於聯集內任一目標即計入並行期，不以第一個 commit 為準。任一 commit 帶 `GIT_DIR=`、`GIT_WORK_TREE=` 前綴（含 `env` 包裝），或帶 `--git-dir`、`--work-tree` 選項時，覆寫使目標無法從 cwd 與 `-C` 推定，此時不套用工作位置過濾，全數條目計入（多擋方向）。

**Why**：並行期判定只計入「工作位置等於 commit 目標 checkout」的派發登記條目，目的是避免在 checkout A 的派發擋下 checkout B 的 commit。工作位置在派發登記當下寫入，commit 目標在命令解析時取得；兩者之間的差距，就是下表三條殘留的來源。

**Consequence**：這三條殘留的失敗方向是放行：條目被過濾掉，並行期判定為否，裸 commit 與 pathspec commit 通過守衛，可能吸入他方已 staged 的檔案。守衛沒有反應，不代表目標 checkout 內沒有並行的代理人。

| 殘留 | 觸發條件 | 條目為何被濾掉 |
|------|---------|---------------|
| 非隔離代理人跨 checkout stage | 非隔離代理人登記時的工作位置是派發者的 checkout；代理人之後以 `cd` 或 `git -C` 在另一個 checkout 進行 stage | 對該另一個 checkout 的 commit，條目的工作位置不等於 commit 目標，不計入 |
| 登記後切換 cwd | 非隔離派發登記後，PM 把 cwd 切換到另一個 checkout 工作 | 條目仍指原 checkout；對原 checkout 的判定正確，對新 checkout 不計入 |
| 事先 export 的 `GIT_DIR`、`GIT_WORK_TREE` | 在先前的命令或 shell 中已 `export GIT_DIR=...` 或 `export GIT_WORK_TREE=...`，之後的 commit 命令本身不帶這些變數 | 命令文字沒有覆寫的痕跡，目標被推定為 cwd 所在的 checkout；實際作用的是環境變數指向的 checkout，推定與實際不符時，條目不計入 |

**判定端無解的理由**：工作位置只能取自登記端的資訊。登記發生在派發當下，無從預知代理人日後 `cd` 到哪、PM 日後切換到哪；判定端只看得到 commit 目標，看不到代理人其他的寫入位置。改以 commit 目標為基準已是判定端的上限，把基準換回 cwd 會讓 `git -C` 指向他處的 commit 被誤濾。事先 export 的變數則因為值不在命令文字中，判定端只解析命令字串，無從得知環境變數的內容；這與前述「變數或命令替換組出的命令」同屬文字層無解。

**承擔者**：由執行者自律承擔（用戶裁定接受）。Action：非隔離代理人需在另一個 checkout stage 時，改以隔離派發；PM 切換 cwd 前，先確認原 checkout 已無未收尾的非隔離派發；需要指定 git 目錄時，把 `GIT_DIR`、`GIT_WORK_TREE` 寫在 commit 命令本身（前綴或 `--git-dir`、`--work-tree`），不事先 export，commit 前以 `env | grep '^GIT_'` 確認環境內沒有殘留值。

**與多擋方向的對照**：工作位置無法判定時，條目一律計入並行期（多擋、不放行）：舊格式條目沒有位置欄位、欄位為空、路徑解析失敗、commit 目標目錄未知或不存在、目標不是 git repo。隔離派發若 runtime 未提供 worktree 路徑，位置欄位留空，該條目對所有 checkout 全數計入，屬多擋方向，只是失去過濾收益。

#### scan 的誤判情境與改寫方式

**誤判的形狀**：git 字樣原樣出現在其他命令的參數位置，且不是 echo、printf 或 `command -v`。掃描無法判斷那個命令會不會把參數當命令執行，所以保守視為呼叫。已知的封閉集合：

| 情境 | 例 |
|------|---|
| 查詢或顯示文字的命令 | grep、rg、man、tldr、apropos、cat、head、diff、sed、wc、ls、less |
| 把字串交給其他程式的命令 | open、say、pip、npm、`python3 tool.py` |
| 腳本的參數 | `bash script.sh` 後接 git 字樣 |
| 遠端或容器內執行 | ssh、docker run、kubectl exec |

**Consequence**：並行派發期，這類命令被視為無法解析而阻擋；非並行期只多一則提醒。在真實命令語料中此類誤判很少見，主要出現在刻意構造的壓力輸入，所以不以擴充例外清單處理——把 grep、rg、man 類加入例外只減少一小部分誤判，例外清單會變成另一份開放的白名單。

**Action**：改寫命令，不繞過守衛。

| 改寫方式 | 效果 |
|---------|------|
| 把 git 字樣加上引號，例如 `grep 'git commit' file` | 引號內文字交由既有的引號處理，不被當作 token |
| 把 git 放在命令位置 | 屬真實呼叫，照一般 git 命令的規則處理 |
| 遠端或容器內的 git 呼叫 | 無法改寫成不命中；並行期請先確認為必要，再依守衛訊息處置 |

---

## 規則七速查：邊界與收尾

本節收 `bash-tool-usage-rules.md` 規則七的邊界與收尾情境，2026-12-04 自該檔逐字移入（自動載入預算收斂）。主檔只留禁令、正確替代與路由；各情境的機制與最小重現在本檔前面的〈規則七詳細〉各小節。

### 收尾情境（原規則七速查列後半）

**衝突合併的收尾提交同受本規則管轄**：`git merge` 產生衝突後以 `git add -A` / `git add .` / `git commit -a` 完成該合併，會把工作區內與本次合併無關的未暫存編輯一併寫進 merge commit；正確收尾：精確 `git add <衝突檔>` → `git diff --cached --name-only` 核對 index → `GIT_EDITOR=true git merge --continue`（存在 MERGE_HEAD 時 `bare-commit-guard-hook.py` 拒絕裸 `git commit`；`merge --continue` 不接受 `-m`／`--no-edit`，自訂訊息先寫入 `$(git rev-parse --git-path MERGE_MSG)`）。

**cherry-pick、revert、rebase 進行中同理**：存在 CHERRY_PICK_HEAD、REVERT_HEAD，或 rebase 在衝突處停下時，守衛同樣拒絕裸 `git commit`，收尾分別用 `GIT_EDITOR=true git cherry-pick --continue`、`revert --continue`、`rebase --continue`；`rebase -i` 在 edit 停下時新增 commit 屬正常用法，守衛只提醒。非自己發起的進行中操作，停手回報，不代為收尾或放棄（機制見〈進行中操作的裸 commit 收尾〉）。

**禁兩段式合併**：共用 checkout 的合併一步完成，不以 `git merge --no-commit` 開頭後把未收尾的合併留給另一個 session；合併報 `Unable to write index` 視為狀態不一致警報，不直接 commit 完成、不直接重跑合併，處置見 `PC-169`、`IMP-V1-005`。機制與檢查步驟見〈兩段式合併禁令（MERGE_HEAD 空窗）〉。

### 邊界（原主檔三段引言）

> **規則七與代理人票務提交的預設關係**：手動／無票務 CLI 之高衝突路徑仍用規則七三步或隔離索引 CAS（並列加強選項，`GIT_INDEX_FILE` 全程不觸碰共用 index，已驗證實作見 `ticket-md-auto-commit-hook.py`）；**代理人票務提交改以 `ticket track commit`（隔離索引）為預設**，規則七三步降為其 fallback（僅該命令環境性失敗且重跑仍失敗，或不可用時用；範圍判準拒絕不得走 fallback，見 `ticket` skill 的 track-command.md〈Fallback 條件〉）。配方、適用條件與分工見〈規則七詳細〉。

> **規則七核對步驟的粒度邊界（檔案內夾帶）**：`git diff --cached --name-only` 只列檔名，核對粒度為檔案層級——`git add` 的最小單位即整個檔案，目標檔本身已含他人未 stage 的編輯時，該編輯隨精確 add 一併進入 index，核對必然通過，對此無鑑別力（機制與 PC-BAL-008「變體：檔案級共用」同源）。**不改變規則七既有禁止事項**，pathspec / `--only` / `-o` / `-i` 仍全數禁用。append-only 共用檔（如 `docs/work-logs/topic-assignments.txt`，每次 `ticket create` 皆追加一行，屬結構性熱點）建議：`git add --patch` 逐 hunk 挑選，或約定由單一方負責提交該檔。完整機制見〈規則七核對步驟的粒度邊界：檔案內夾帶〉。

> **規則七核對步驟的版本邊界（過期 index 快照）**：核對步驟驗證 index 含哪些檔案，不驗證這些 entry 有多新。`git add` 後 HEAD 若由其他路徑前進（他方以隔離索引 CAS 提交同一檔案、`merge` / `rebase` / `pull`），既有 index entry 相對新 HEAD 即成舊版本，檔名層級與最新內容無從區分——核對通過、裸 commit 回滾檔案內容、`git log` 外觀正常，全程無訊號。此路徑不需任何一方違反規則七（另一條路徑是 pathspec 提交後不寫回共用 index，殘留過期 entry）。**偵測**：`git show :<path>` 與 `git show HEAD:<path>` 比對，難判斷時加 `cat <path>` 構成三平面。**處置**：`git restore --staged <path>` 重設回 HEAD 後重新精確 add。**不改變規則七既有禁止事項**。完整機制與最小重現見〈規則七核對步驟的版本邊界：過期 index 快照〉。**隔離索引 CAS 路徑不僅有同型風險、且會主動製造它**：CAS 推進 HEAD 後，共用 index 中與該次提交重疊的既有 entry 全部相對新 HEAD 過期，成因是自己剛完成的 CAS，非他方並行寫入；防線分別在配方步驟內（基準一律釘選 `$OLD_HEAD` 變數，不寫 `HEAD` 符號）與配方收尾（CAS 成功後清理過期 entry）。完整條文見〈隔離索引 CAS 的時間維度要件：基準釘選與收尾清理〉。

### 檢查清單（原主檔統一檢查清單的規則七情境項）

- [ ] 目標檔是 append-only 共用檔（如 `topic-assignments.txt`）且他人可能有未 stage 的行？→ 核對只驗檔名無法鑑別檔內夾帶，改用 `git add --patch` 挑 hunk 或約定單一方提交（規則七邊界）
- [ ] `git merge` 產生衝突，準備以 `git add -A` / `git add .` / `git commit -a` 收尾？→ 廣域 staging 會把工作區內與本次合併無關的未暫存編輯寫進 merge commit，改精確 `git add <衝突檔>` + 核對 index + `GIT_EDITOR=true git merge --continue`（規則七）
- [ ] 裸 `git commit` 被拒，訊息指出 cherry-pick、revert 或 rebase 進行中？→ 自己發起的改用對應的 `GIT_EDITOR=true git <操作> --continue`；非自己發起的停手回報，不收尾也不 `--abort`（規則七）
- [ ] 準備 `git merge --no-commit`，或把未收尾的合併留給另一個 session？→ 合併一步完成；同一 session 解完衝突並以 `git merge --continue` 收尾屬合法，不用裸 `git commit`；合併報 `Unable to write index` 不直接 commit 或重跑，依 `PC-169`、`IMP-V1-005` 處置（規則七）
- [ ] `git add` 與裸 commit 之間 HEAD 可能已被他方前進（並行環境常態）？→ 核對只驗檔名無法鑑別 index entry 過期，commit 前比對 `git show :<path>` 與 `git show HEAD:<path>`，判定過期則 `git restore --staged <path>` 後重新 add（規則七邊界）

---

## 規則八詳細：CJK 資料聚合統計加 LC_ALL=C（locale collation 陷阱）

### 問題根源

`sort` 的排序鍵與 `uniq -c` 的相等判斷都依目前 shell 的 locale collation 規則，不是位元組序。系統預設 locale（僅設 `LANG=xx_XX.UTF-8`，`LC_ALL`/`LC_COLLATE` 皆未設，多數互動式 shell 的常態）下，collation 對多位元組字元的排序權重可能把兩個**位元組序列相異**的字串判為相等，`uniq -c` 因而合併計數，且顯示名稱只取被合併中的其中一方。

### 最小重現（可自行執行驗證）

```bash
printf 'hook 可靠性與失敗語意\nhook 測試覆蓋\nhook 可靠性與失敗語意\n' > /tmp/t.txt

sort /tmp/t.txt | uniq -c
#   3 hook 測試覆蓋

LC_ALL=C sort /tmp/t.txt | LC_ALL=C uniq -c
#   2 hook 可靠性與失敗語意
#   1 hook 測試覆蓋
```

驗證環境：`LANG=en_US.UTF-8`，`LC_ALL` 與 `LC_COLLATE` 皆未設（`echo "LANG=$LANG LC_ALL=$LC_ALL LC_COLLATE=$LC_COLLATE"` 可確認）。第一次輸出把兩個不同字串合併為一行，並以實際只出現 1 次的字串標示總數 3；改用 `LC_ALL=C` 才拆出正確的「2」與「1」。

### 失效的形狀

- 輸出格式正常，無警告、無錯誤碼
- 總數守恆（3 = 2 + 1），加總對得起來，唯一常見的交叉檢查通不過異常偵測
- 唯獨分組錯誤，且顯示的類別名稱取自被合併的其中一方，另一方從輸出中完全消失

不比對其他來源（改變 locale 重跑、或逐一 byte-exact 計數）不會發現此問題——這不是「用錯工具」，是「正確用法在特定資料下靜默給錯答案」。

### 實際誤導案例（2026-08-24）

統計 ticket 主題分佈檔案時，以預設 locale 執行 `sort | uniq -c` 聚合中文主題字串，得出「某主題在存量範圍內有 64 張票」的結論；改用 `grep -cF` 逐一 byte-exact 比對後，實際筆數為 3 張，相差超過 20 倍。此數字若未被察覺即沿用，會作為前提寫入另一張票的交接內容，成為下游執行者未經查證即採信的錯誤起點。完整案例與防護表見 `.claude/error-patterns/implementation/IMP-BAL-013-locale-sort-uniq-merges-distinct-cjk-strings.md`。

### 影響面與替代寫法

本框架強制繁體中文輸出（`.claude/rules/core/language-constraints.md` 規則 1），ticket 主題、error-pattern 分類、worklog 標題皆為中文字串。凡以 shell 管線做聚合統計（`sort` / `uniq` / `comm` / `join`，皆依 collation 比較）者皆在射程內。

| 情境 | 替代寫法 |
|------|---------|
| 用 `sort \| uniq -c` 聚合中文字串統計次數 | 管線各命令前加 `LC_ALL=C`：`LC_ALL=C sort file \| LC_ALL=C uniq -c` |
| 只需驗證某一類別的精確筆數 | 改用 `grep -cF '<精確字串>' <來源檔>` 做 byte-exact 計數，不經排序/相等判斷 |
| 聚合結果將寫入 ticket 或交接文件成為他人前提 | 對關鍵類別另跑 `grep -cF` 交叉驗證，兩者不一致以 `grep -cF` 為準 |
| 撰寫涉及 CJK 聚合的腳本或 Hook | 預設即加 `LC_ALL=C`，不依賴呼叫端的 shell locale 環境 |

---

## 相關文件

- `.claude/rules/core/bash-tool-usage-rules.md` — 規則骨架（auto-load）
- `.claude/rules/core/tool-output-trust-rules.md` — confabulation 防護（規則一即時協議交叉引用）
- `.claude/references/quality-python.md` — Python 執行規則（類似規範）
- `.claude/error-patterns/implementation/IMP-008-bash-working-directory-pollution.md`
- `.claude/error-patterns/implementation/IMP-009-taskoutput-confusion.md`
- `.claude/error-patterns/implementation/IMP-046-git-index-lock-race-condition.md`（規則三情境一 + 情境二共同來源）
- `.claude/error-patterns/implementation/IMP-056-chpwd-shell-hook-floods-agent-output.md`
- `.claude/error-patterns/process-compliance/PC-046-unnecessary-cd-for-global-cli.md`
- `.claude/error-patterns/process-compliance/PC-079-bash-backtick-command-substitution-in-cli-args.md`
- `.claude/error-patterns/process-compliance/PC-087-pm-tmp-detour-for-ticket-content.md`
- `.claude/error-patterns/process-compliance/PC-BAL-008-shared-git-index-sweeps-parallel-agent-staged-files.md`（並行 commit 掃入他人檔案；口徑與規則三情境二一致：lock/index 競爭屬並行環境預期現象；規則七詳細「隔離索引 CAS」即此問題的加強解法；「變體：檔案級共用」與規則七詳細「核對步驟的粒度邊界」同根因）
- `.claude/skills/ticket/hooks/ticket-md-auto-commit-hook.py`（規則七詳細「隔離索引 CAS」的已驗證實作）
- `.claude/hooks/bare-commit-guard-hook.py`（規則七的 hook 強制層；其放行裸 commit 的前提「staged 快照可驗證安全性」在過期快照下於內容維度失效，見規則七詳細「版本邊界」）
- `.claude/error-patterns/process-compliance/PC-139-git-index-lock-source-misattribution-gui-app-fork.md`
- `.claude/pm-rules/parallel-dispatch.md` — 並行派發 git staging / commit 紀律
- 框架 issue 34（`tarrragon/claude`）— 規則三情境二實驗來源，consumer `screen_clock` 專案的實測
- `.claude/error-patterns/implementation/IMP-BAL-013-locale-sort-uniq-merges-distinct-cjk-strings.md`（規則八詳細的完整案例來源，含最小重現與防護表）
- `.claude/rules/core/language-constraints.md` 規則 1（規則八影響面：本框架強制繁體中文輸出，CJK 字串聚合統計皆在射程內）

---

**Last Updated**: 2026-12-09
**Version**: 1.26.0 — 規則二新增〈長時間、背景或有副作用的命令不接 `| head`（SIGPIPE 最小重現）〉
**Version**: 1.25.0 — 新增〈規則七速查：邊界與收尾〉：自 `bash-tool-usage-rules.md` 逐字移入規則七速查列的收尾情境、三段邊界引言與 5 條規則七情境檢查項（主檔自動載入預算收斂）；引言內原指向「details.md 某節」的引用改為本檔小節名
**Version**: 1.24.0 — 規則二補三段：〈輸出過濾泛化〉的白名單改為不分大小寫並附 argparse 小寫 `error:` 的最小重現（第四實例）；〈Action 第 0 項〉補 zsh 管線結束碼用 `pipestatus`、沒有 `PIPESTATUS`；新增〈zsh 特殊變數不可作迴圈變數或一般變數名〉（`path` 覆寫 `PATH`、`status` 唯讀），各附最小重現。
**Last Updated**: 2026-11-20
**Version**: 1.23.0 — 規則二新增小節〈顯示與轉送擷取的輸出：用 `printf '%s'`，不用 `echo`〉：zsh 內建 `echo` 預設展開反斜線跳脫，顯示時反斜線路徑失真，轉送 JSON payload 時成為無效 JSON 而使 hook 輸出與放行同形；附三種用途的替代寫法，最小重現路由 `IMP-LLM-019`。
**Last Updated**: 2026-10-30
**Version**: 1.22.0 — 要件 B 新增〈第四平面：提交前快照〉：說明 `ticket track commit` 以提交前快照辨認己方中途暫存（含 `git mv` 後改檔），列出三條件與成立理由，並列出仍判為他人在途的情形；配方步驟 10 加註，指出手動配方未做快照、else 分支須自行確認。手動配方的命令與三平面判準不變。來源 tarrragon/claude#55。
**Last Updated**: 2026-10-15
**Version**: 1.21.0 — 〈並行期工作位置的放行殘留〉同步修正後的判定：新增「判定基準」（commit 目標取命令內全部 commit 的聯集；帶 `GIT_DIR`、`GIT_WORK_TREE`、`--git-dir`、`--work-tree` 時不過濾、全數計入），殘留由兩條增為三條（新增事先 export 的 `GIT_DIR`、`GIT_WORK_TREE`：觸發條件、放行方向、判定端無解理由、自律承擔），承擔者 Action 補不事先 export 與 commit 前檢查環境。
**Version**: 1.20.0 — 〈守衛如何辨識 commit〉新增子節「並行期工作位置的放行殘留」：依工作位置過濾後的兩條放行殘留（非隔離代理人跨 checkout stage、登記後切換 cwd）的觸發條件、失敗方向、判定端無解的理由、自律承擔，以及位置不明與 runtime 未提供 worktree 路徑時的多擋方向；僅新增小節。
**Last Updated**: 2026-10-14
**Version**: 1.19.0 — 規則七詳細新增〈守衛如何辨識 commit：位置判定、任意位置掃描與殘留範圍〉：兩種辨識模型與 via_scan 處置、scan 仍漏判的封閉類別及各自承擔者、scan 的誤判情境與改寫方式；僅新增小節，不改既有條文。
**Last Updated**: 2026-10-14
**Version**: 1.18.0 — 新增〈進行中操作的裸 commit 收尾（cherry-pick、revert、rebase）〉：以暫存 repo 實測各停下狀態下旁觀者裸 commit 的後果（內容夾帶、訊息取代、狀態清除、rebase 歷史遺失一個 commit 且 `--continue` 仍回 rc=0），收尾處置表（各操作的 `--continue` 與自訂訊息檔），以及 `bare-commit-guard-hook.py` 的對應強制層與未實測項。

**Last Updated**: 2026-10-12
**Version**: 1.17.0 — 〈兩段式合併禁令（MERGE_HEAD 空窗）〉新增變體「合併途中 HEAD 被他方推進（update_ref 失敗）」：辨識訊號三項、禁止事項、兩種處置（隔離索引 CAS 補提交後 `git merge --quit`／`git merge --abort` 重來），預設路徑改指 worktree skill 的 `merge` 子命令；補手寫 CAS 腳本在 zsh 未切字詞產生空合併的陷阱。
**Version**: 1.16.0 — 規則七詳細「衝突合併收尾」處置表改為 `GIT_EDITOR=true git merge --continue`（對齊 MERGE_HEAD 存在時守衛拒絕裸 commit），補自訂合併訊息做法（寫入 MERGE_MSG；`merge --continue` 不接受引數）；新增「兩段式合併禁令（MERGE_HEAD 空窗）」Why／Consequence／Action 三級小節（置於 PC-BAL-008 歸屬判定之後）；`Unable to write index` 處置對齊 `PC-169`／`IMP-V1-005`（視為警報，先查 HEAD 與 MERGE_HEAD，不重試），守衛具名並更正「與既有防護層的關係」（MERGE_HEAD 存在時拒絕裸 commit）。
**Last Updated**: 2026-10-07
**Version**: 1.15.0 — 規則一詳細 uv 方法由不存在的 `-d` 短旗標改為 `--directory`，附 uv 0.8.13 實測錯誤訊息。
**Last Updated**: 2026-09-08
**Version**: 1.14.0 — 隔離索引 CAS 配方補步驟 10（CAS 成功後檢查共用 index 過期 entry，附三平面比對可執行版本）；完整性要件章節後新增平行小節「隔離索引 CAS 的時間維度要件：基準釘選與收尾清理」，含要件 A（基準必須釘選 `$OLD_HEAD` 變數，禁用 `HEAD` 符號，附失效機制、為何完整性要件擋不住、CAS 舊值為唯一偵測點、已實測最小重現）與要件 B（CAS 後清理過期 entry，附三平面判定準則與處置表）；既有完整性要件表格與內容未變動。實證：commit `4bd0e2ac`（tree 取舊基準、parent 指新基準，靜默回滾 `eab601b2`）、`f7bd7fa0`（正向修復），三者皆已以 `git cat-file -t` 驗證存在。
**Version**: 1.13.0 — 規則七詳細「隔離索引 CAS」適用條件表與「與規則七主文的關係」段改寫：代理人票務提交（`ticket track commit`）已改為預設路徑，規則七三步降為其 fallback；PM 手動／無票務 CLI 之一般低頻 commit，規則七三步仍為預設不變。與 `bash-tool-usage-rules.md` 規則七、`parallel-dispatch.md`、`agent-dispatch-template.md`、ticket skill〈track commit 子命令〉措辭同步。
**Last Updated**: 2026-09-04
**Version**: 1.12.0 — 規則二詳細新增「輸出過濾泛化：grep 白名單／`-v` 同樣選擇性移除警告行（第二、三實例）」小節：泛化上一節「截斷方向」的機制——共同根因非 `tail` 本身而是「選擇性過濾依內容特徵挑行，警告行通常較短且措辭不同」，與輸出長度無關；附第二實例（`ticket create --acceptance` 被 `\|` 拆分、grep 白名單濾掉 `[WARNING]` 行）、第三實例（本條款擴充案自身 acceptance 清單被同機制拆散）與 3 行最小重現（`tail -2` 切掉唯一的 `[Error]` 行）；Action 表補齊 `tail`／grep 白名單／`grep -v` 三種過濾方式的風險與修正。主文速查條目與統一檢查清單同步改寫見 `bash-tool-usage-rules.md` 規則二「輸出過濾方向」。
**Version**: 1.11.0 — 規則二詳細新增「截斷方向：`head` 還是 `tail`（CLI 參數驗證錯誤場景）」小節：argparse 等 CLI 驗證錯誤的 `usage:`/`error:` 前綴固定在頭、被拒的多行參數內容回吐在尾，單取 `tail` 會截掉唯一判別依據使失敗與成功回音同形；附可執行最小重現（`tail -20` 完全看不到前綴 vs `head -5` 前綴清楚可見）、實測後果（ticket CLI append-log 靜默失敗案例）與 Action（不確定輸出結構時改 `head` 或 `head`+`tail` 兩段皆取，穩定尾部結論日誌維持 `tail`）；主文速查條目與統一檢查清單見 `bash-tool-usage-rules.md` 規則二
**Version**: 1.10.0 — 規則七詳細新增「涵蓋擴充：衝突合併收尾的廣域 staging」小節：`git merge` 衝突後以 `git add -A` / `git add .` / `git commit -a` 收尾會把工作區無關的未暫存編輯寫進 merge commit，四項既有禁令對此路徑全數無效；附實證（merge commit `89c57a1c9`，兩 parent 皆 1020 行 / merge 926 行 / 該檔不在 incoming 變更範圍，三方比對判定內容源自工作區）、正確替代與已發生時的處置表；並記錄與派發骨架 Forbidden 行的涵蓋落差（骨架已擋、規則主文未擋），以及本機制應併入 `PC-BAL-008` 作為新變體的判定與三項依據
**Version**: 1.9.0 — 規則七詳細新增「核對步驟的版本邊界：過期 index 快照」小節：核對步驟驗證 index 含哪些檔案、不驗證 entry 相對 HEAD 有多新；列兩條產生路徑（A pathspec 提交後不寫回共用 index；B 他方以隔離索引 CAS 提交 / merge / rebase / pull 使 HEAD 前進，雙方皆未違規），附可執行最小重現（核對通過 → 裸 commit → 內容回滾至舊版本，`git log` 外觀正常）、三平面比對偵測法與 `git restore --staged` 處置表；並明示三則邊界失效維度互不重疊（時序窗口 / hunk 粒度 / 版本新舊）、與 `bare-commit-guard-hook.py` 防護標的的差異（範圍過寬 vs 範圍正確而內容過舊）；不改變規則七既有禁止事項
**Version**: 1.8.0 — 「隔離索引提交的完整性要件」要件 1 補工作區維度：`git status --porcelain` 反映整個工作區，多 PM session 並行時必然摻入他 session 在途工作，清單來源需同時獨立於共用 index 與其他 session；已驗證實作見 `ticket-md-auto-commit-hook.py` 的 `get_session_claimed_ticket_ids`（以 pm-registry 認領清單為正歸屬判準，歸屬無法判定時保守排除）
**Version**: 1.7.0 — 新增「規則八詳細：CJK 資料聚合統計加 LC_ALL=C（locale collation 陷阱）」：`sort`/`uniq` 依 locale collation 而非位元組序比較，系統預設 locale 下會把相異 CJK 字串合併計數且無任何錯誤訊號；附最小重現、失效形狀、實際誤導案例（統計誤差 20 倍以上）、替代寫法對照表；主文速查條目見 `bash-tool-usage-rules.md` 規則八
**Version**: 1.6.0 — 規則七詳細新增「核對步驟的粒度邊界：檔案內夾帶」小節：`git diff --cached --name-only` 核對粒度為檔案層級，`git add` 最小單位即整個檔案，對同檔案內他人未 stage 的 hunk 無鑑別力；附 append-only 共用檔（`topic-assignments.txt`）處置建議表（`git add --patch` / 單一方提交 / commit 前 `git diff` 自查）；不改變規則七既有禁止事項，與 PC-BAL-008「變體：檔案級共用」同根因但聚焦核對步驟本身的侷限
**Version**: 1.5.0 — 新增「隔離索引提交的完整性要件」小節：清單來源獨立於共用 index / GIT_INDEX_FILE 寫入隔離 / tree 層級提交前自檢，缺一不可；補反例（commit `a7caabf4f`，清單改用 `git diff --cached --name-only` 掃入並行 ticket metadata，即使其餘兩要件正確執行仍整體失效）
**Version**: 1.4.0 — 新增「規則七詳細：隔離索引提交（GIT_INDEX_FILE CAS）」：TOCTOU 窗口說明 + read-tree/write-tree/commit-tree/update-ref 完整配方 + 適用條件表 + 與規則七主文關係；已驗證實作標註 `ticket-md-auto-commit-hook.py`（對應歷史 fix commit `bd849894a`）
**Version**: 1.3.0 — 規則三新增「情境二：唯讀 git 命令本身也會競爭 index.lock」（issue-34 實證：30 次併發 add 命中 1 次），修正「add 不觸發 Hook」的失準因果表述；index.lock 診斷改為「預設短暫重試」優先於「排查串接違規」；補與 PC-BAL-008 / parallel-dispatch.md 的口徑一致性說明
**Version**: 1.2.0 — 新增規則一即時協議（confabulation 防護四步）+ 規則六詳細（PYTHONUNBUFFERED + tee + 雙層緩衝根因 + 與規則二調和），自 bash-tool-usage-rules.md 主檔外移（token 收斂）
**Version**: 1.1.0 — 新增規則五詳細（心理障礙破除 + 後退條件 + 觸發來源）
**Source**: IMP-008（cd 污染）、IMP-009（TaskOutput 混淆）、IMP-046（index.lock 競爭根因，含唯讀命令變體）、IMP-056（chpwd）、PC-046（高頻違規）、PC-087（PM /tmp 中介）、PC-139、PC-166（confabulation）、PC-BAL-008、PYTHONUNBUFFERED spike、issue-34
