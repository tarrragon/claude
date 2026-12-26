# Hook 系統 Operations 詳解

> **用途**：本檔為 `.claude/methodologies/hook-system-methodology.md` 的衛星參考檔，存放 per-hook 程式碼詳解、模組化開發規範、跨平台部署規範、Hook 設計完整決策樹與反模式清單。需要實作或修改 Hook 腳本、查跨平台防護措施、研讀完整設計決策樹時按需讀取。
>
> **核心方法論（系統架構 + Hook catalog + 六大設計原則 + 階段平衡 4 原則 + 生命週期與降級機制）**：`.claude/methodologies/hook-system-methodology.md`（需回顧系統概念、設計原則或階段平衡守則時讀）。
> **降級觀察追蹤（追蹤表 + Rollback SOP）**：`.claude/references/hook-system-downgrade-tracking.md`。

---

## Hook 清單 per-hook 詳解

> 本節描述的是 hook 家族整併外移時繼承的早期整併式 bash 架構（每個 event 對應約 1-2 個複合腳本）。現行 `.claude/hooks/` 已改為每個關注點各自獨立的 Python hook（見 `.claude/hooks/README.md` 與 `settings.json` 的實際註冊清單），下列 `.sh` 檔名均不存在，本節僅保留其決策邏輯與演算法策略供設計參考，2026-08-22 文件複查更正。

### SessionStart Hook

**檔案**: `.claude/hooks/startup-check-hook.sh`<!-- broken-link-exempt: 本節已於上方加註歷史架構說明，此為早期整併式 bash 腳本命名，現行已拆分為多個獨立 Python hook -->

**方法論**：確保每個開發 session 都在已知良好的狀態下開始。檢查範圍涵蓋 Git 狀態、專案檔案、開發環境、版本一致性、LSP 環境。失敗時提供明確修復指引，但不阻止 session 啟動。

**關鍵決策邏輯**：
1. Git 同步狀態 -> 遠端領先時提示同步
2. 檔案載入確認 -> 缺失檔案時警告
3. 開發環境檢查 -> 依賴問題時建議重新安裝
4. 工作日誌狀態 -> 提供下一步開發建議
5. LSP 環境檢查 -> 缺失時顯示安裝指令

### UserPromptSubmit Hook

**檔案**: `.claude/hooks/prompt-submit-hook.sh` + `.claude/hooks/task-avoidance-detection-hook.sh`<!-- broken-link-exempt: 早期整併式 bash 腳本命名，現行已拆分為多個獨立 Python hook，見本節開頭說明 -->

**方法論**：在問題發生前攔截，而非事後修復。檢查 ESLint 錯誤、技術債務累積、任務逃避行為；發現關鍵問題時記錄追蹤，逃避行為時完全阻止。

**任務逃避偵測算法**：
```bash
# 1. 禁用詞彙掃描
for 詞彙 in 工作日誌, Git提交, TodoList:
    if 包含("太複雜", "暫時", "跳過", ...):
        標記逃避行為

# 2. 行為模式檢查
if 跳過測試數量 > 0 OR ESLint忽略 > 5 OR 技術債務 > 15:
    標記逃避行為

# 3. 完整性檢查
if 程式碼變更 > 0 AND 測試變更 == 0:
    標記逃避行為
```

**阻止機制**：建立 `$CLAUDE_PROJECT_DIR/.claude/TASK_AVOIDANCE_BLOCK` 檔案，觸發所有後續操作阻止。

### PreToolUse Hook

**檔案**: `.claude/hooks/task-avoidance-block-check.sh` + 工具特定檢查<!-- broken-link-exempt: 早期整併式 bash 腳本命名，現行已拆分為多個獨立 Python hook，見本節開頭說明 -->

**方法論**：防禦性檢查，確保操作在安全狀態下執行。檢查順序為阻止狀態 -> 工具特定安全檢查 -> 允許執行；任何阻止狀態都完全禁止操作。

**阻止狀態檢查流程**：
1. 檢查 `$CLAUDE_PROJECT_DIR/.claude/TASK_AVOIDANCE_BLOCK` 檔案存在性
2. 如果存在 -> 顯示詳細修復指引並退出（exit 1）
3. 如果不存在 -> 繼續執行

### PostToolUse Hook

**檔案**: 複合 hook 執行鏈

**方法論**：即時品質檢查和問題追蹤，確保變更不降低程式碼品質。執行順序為效能監控開始 -> 基礎檢查 -> 程式異味偵測 -> 文件更新提醒 -> 效能監控結束；非阻塞，檢查發現問題時記錄追蹤但不阻止開發流程。

**程式異味偵測演算法策略**：
```bash
# 複雜度偵測
函數長度 > 30行 -> 長函數異味
巢狀層級 > 4層 -> 深層巢狀異味
參數數量 > 5個 -> 過長參數列表異味

# 維護性偵測
重複程式碼塊 > 5處 -> 程式碼重複異味
魔術數字 > 3處 -> 魔術數字異味
類別行數 > 200行 -> 大型類別異味

# 架構偵測
依賴數量 > 10個 -> 高耦合異味
方法數量 > 10個 -> 神秘類別異味
```

**Agent 整合策略**：偵測到異味 -> 生成結構化報告 -> 建立 Agent 任務檔案（JSON 格式）-> 啟動背景 Agent 處理 TodoList 更新 -> 主流程繼續不中斷開發。

### Stop Hook

**檔案**: `.claude/hooks/stop-hook.sh`<!-- broken-link-exempt: 早期整併式 bash 腳本命名，現行已拆分為多個獨立 Python hook，見本節開頭說明 -->

**方法論**：自動化版本推進建議，基於工作完成狀態和目標達成情況。分析檔案變更量、工作日誌狀態、TodoList 完成度；提供明確的下一步行動建議，不強制執行。

**版本推進決策邏輯**：
```bash
if 檔案變更 > 0:
    if 工作日誌標記完成:
        if TodoList系列完成:
            建議中版本推進
        else:
            建議小版本推進
    else:
        建議繼續開發
```

### SubagentStop Hook

**觸發時機**：代理人（subagent）真正完成時，涵蓋前台與 `run_in_background: true` 派發兩種模式。

**input 關鍵欄位**：

| 欄位 | 用途 |
|------|------|
| `agent_id` | 代理人精準識別碼，狀態檔案匹配的 source of truth |
| `agent_type` | 代理人類型（如 thyme-extension-engineer） |
| `agent_transcript_path` | 代理人對話記錄路徑 |
| `last_assistant_message` (optional) | 代理人最後一則訊息 |

**典型責任**：清理派發追蹤記錄（如 `dispatch-active.json`，依 `agent_id` 精準匹配）、驗證代理人 commit（避開啟動誤觸發）、廣播代理人完成狀態、handoff 提醒、累積執行統計（duration、tool_use_count）。

**禁止用於**：啟動時邏輯（註冊派發、驗證 prompt）-> 應使用 PreToolUse(Agent)；主線程結束邏輯 -> 應使用 Stop。

### Performance Monitor Hook

**檔案**: `.claude/hooks/performance-monitor-hook.sh`<!-- broken-link-exempt: 早期整併式 bash 腳本命名，現行已拆分為多個獨立 Python hook，見本節開頭說明 -->

**方法論**：持續效能監控，預防 hook 系統本身成為開發瓶頸。監控執行時間、記憶體使用、執行頻率。

**效能閾值設計**：理想 < 1 秒（正常運作）、警告 2-5 秒（建議優化）、錯誤 > 5 秒（需要立即優化）。

**優化策略自動建議**：檔案掃描優化（限制搜尋深度範圍）、快取機制（避免重複計算）、平行處理（獨立檢查項目並行）、條件執行（大量變更才執行完整檢查）。

### Auto-Documentation Update Hook

**檔案**: `.claude/hooks/auto-documentation-update-hook.sh`<!-- broken-link-exempt: 早期整併式 bash 腳本命名，現行已拆分為多個獨立 Python hook，見本節開頭說明 -->

**方法論**：主動文件同步提醒，確保文件與程式碼同步更新。根據變更檔案類型自動判斷需要更新的文件，依 High/Medium/Low 優先級指導更新順序。

**變更類型對應**：API 變更 -> `docs/api/`（High）；架構變更 -> `docs/domains/architecture/`（Medium）；配置變更 -> `README.md`（High）；新功能 -> `CHANGELOG.md`（Medium）；測試變更 -> `docs/testing/`（Low）。

---

## Event 選擇決策流程

### 選 event 的決策流程

```
新增 Hook 前：
1. 此 Hook 服務「啟動時」「完成時」還是「兩者」？
2. 若兩者 -> 拆成兩個 Hook 分掛兩個 event
3. 若完成時且涉及代理人 -> 必用 SubagentStop
4. 若是 task 狀態變更 -> TaskCreated / TaskCompleted
5. 若是 session / compact / config / cwd / file / worktree 生命週期 -> 查事件總覽選擇對應 event
6. 查 hook-spec 確認選用 event 在 background 模式的觸發時機
7. 確認狀態匹配使用 source of truth 識別碼（agent_id）
```

### Hook handler 選擇

| 需求 | Handler | 原因 |
|------|---------|------|
| 可用 deterministic script 判斷 | `command` | 可測、可重現、成本低 |
| 需呼叫本機或受控服務 | `http` | 將驗證集中到服務端，仍保留 JSON 決策 |
| 需模型做語意分類 | `prompt` | 單輪判斷即可，不需工具 |
| 需讀多檔或 grep 後再判斷 | `agent` | 可使用工具查證，但需限制 scope |

預設順序 `command` -> `http` -> `prompt` -> `agent`。越往右成本與不確定性越高，必須在設計中說明理由。

### `if` 條件使用

`if` 用來避免 hook handler 在不相關工具呼叫上啟動。

| 情境 | 做法 |
|------|------|
| 只關心某種 Bash 子命令 | `if: "Bash(git *)"` |
| 只關心特定副檔名 edit | `if: "Edit(*.ts)"` |
| 多條件 | 拆多個 handler，不把邏輯塞進一條 `if` |
| 非 tool event | 不使用 `if` |

若條件需要讀專案狀態或跨檔判斷，不要硬塞進 `if`；用 `if` 做粗篩，詳細判斷交給 handler。

### 啟動 vs 完成職責分掛兩 event

| 職責 | 對應 event |
|------|----------|
| 啟動時邏輯（註冊派發、驗證 prompt、檢查 ticket reference） | `PreToolUse(Agent)` |
| 完成時邏輯（清理記錄、驗證 commit、廣播完成、handoff 提醒） | `SubagentStop` |
| 主線程結束邏輯 | `Stop` |
| 工具執行後處理（一般工具 Read/Write/Bash 等） | `PostToolUse(<tool_name>)` |

**反模式**：將啟動與完成邏輯混掛同一 event（如全部掛 `PostToolUse(Agent)`），導致 background 模式時機錯位，必須加 `if background_mode: skip` guard 繞道。

---

## 模組化開發規範

### 共用模組架構（v0.28.0+）

v0.28.0 重構引入了共用模組系統，所有 Hook 腳本應優先使用這些模組：

```text
.claude/lib/
- config_loader.py    # 配置載入（含快取）
- git_utils.py        # Git 操作工具
- hook_io.py          # I/O 標準化
- hook_logging.py     # 日誌系統
- tests/              # 單元測試
```

### 標準 Hook 腳本結構

```python
#!/usr/bin/env python3
"""
Hook 名稱說明

觸發時機: PreToolUse/PostToolUse/...
主要功能: 簡要說明
"""

import sys
from pathlib import Path

# 標準化導入共用模組
sys.path.insert(0, str(Path(__file__).parent))
from hook_utils import setup_hook_logging, run_hook_safely, read_json_from_stdin

def main():
    logger = setup_hook_logging("hook-name")
    input_data = read_json_from_stdin(logger)
    if input_data is None:
        return 0

    # ... 處理邏輯 ...

    output = create_pretooluse_output("allow", "檢查通過")
    write_hook_output(output)

if __name__ == "__main__":
    main()
```

### 模組使用規範

| 需求 | 使用模組 | 函式 |
|------|---------|------|
| 讀取 Hook 輸入 | hook_utils (hook_io) | `read_json_from_stdin(logger)` |
| 輸出決策結果 | hook_io | `write_hook_output()` |
| PreToolUse 輸出 | hook_io | `create_pretooluse_output()` |
| PostToolUse 輸出 | hook_io | `create_posttooluse_output()` |
| 日誌記錄 | hook_logging | `setup_hook_logging()` |
| 載入配置 | config_loader | `load_config()` |
| 代理人配置 | config_loader | `load_agents_config()` |
| Git 操作 | git_utils | `run_git_command()` |
| 分支檢查 | git_utils | `is_protected_branch()` |

### 輸出規範（stderr 與 exit code）

> **runtime 實際行為（2026-11 實測，SessionStart、UserPromptSubmit、PreToolUse、PostToolUse 四個事件一致）**：hook 以 exit 1 結束時，runtime 記為 non-blocking error，把 stderr 原文寫進 transcript 的 `hook_non_blocking_error` attachment，不送模型，工具照常執行。exit 0 是成功，runtime 不記錄任何錯誤。早期把 exit 1 的「hook error」顯示當成 CLI bug 而要求避開 stderr 與 exit 1（IMP-048、IMP-049）；實測顯示它是 runtime 保存的錯誤紀錄，是可用的訊號，本節據此改寫。

**原則：exit 1 只表示「hook 本身失敗」**。業務結果不用 exit 1 表達：提醒走 `additionalContext`，阻擋走 exit 2（品質基線規則 4）。這樣 runtime 的錯誤紀錄才只含真正的失敗，讀取端轉告給模型時不會混入誤報。

**失敗的三個層次與負責層**：

| 層次 | 發生位置 | 負責層 | 輸出管道 |
|------|---------|--------|---------|
| 執行期例外 | `run_hook_safely` 呼叫的 `main` 內 | `run_hook_safely` | 完整 traceback 寫日誌檔（`.claude/hook-logs/`），stderr 寫一行摘要，回傳 exit 1；`fail_closed=True` 的守衛回傳 exit 2。hook 本身不另外處理 |
| 進程級失敗 | import 期、直譯器啟動，`run_hook_safely` 尚未執行（實測對象為 import 期崩潰） | runtime 記錄、框架讀取端轉告 | hook 不攔截成 exit 0，讓進程以非 0 結束（未捕捉例外的直譯器預設 exit 1）；runtime 把 stderr 寫進 transcript，框架讀取端在後續事件以 `additionalContext` 轉給模型 |
| 業務提醒 | hook 正常執行完畢 | hook 本身 | 受眾含模型時走 `additionalContext` 或 exit 2；exit 0 加 stderr 對模型不可見（品質基線規則 4） |

**Hook 執行路徑規則**（由 `run_hook_safely` 呼叫的程式碼）：

| 規則 | 說明 |
|------|------|
| 不以 `sys.exit(1)` 表達業務結果 | 正常結束 `return 0`；失敗時拋出 Exception，由 `run_hook_safely` 寫日誌、寫 stderr 摘要並回傳 exit 1 |
| 日誌不寫 stdout | stdout 是 runtime 解析的輸出管道（JSON 或注入 context 的文字），日誌寫進去會破壞輸出；用 `setup_hook_logging()`，檔案日誌加 stderr |
| import 期失敗不吞成 exit 0 | 以 `try/except ImportError: sys.exit(0)` 包住 import，會讓 runtime 判為成功、不留任何紀錄，讀取端也看不到；讓例外照常拋出，或印出原因後以 exit 1 結束 |
| 阻擋型守衛：輔助功能的依賴在該功能的 try 內匯入 | 提示、統計這類輔助功能新增的匯入與 `sys.path` 設定，放進該功能自己的 try 內；匯入失敗時只少這項功能，並寫 stderr 與檔案日誌。主判定的依賴維持檔頭匯入：缺了它本來就無法判定，要讓失敗留下 runtime 紀錄 |

**import 期失敗時，阻擋型守衛不會阻擋**。只有 exit 2 會擋下操作，import 期崩潰的 exit 1 是 non-blocking error，操作照常執行；`fail_closed=True` 也無效，因為 `run_hook_safely` 還沒開始執行。**Why**：檔頭的每一個匯入，都是整支守衛失效的一個來源。**Consequence**：實例：一支會擋派發的守衛為了多印一則提示，在檔頭匯入另一個套件的模組；該模組損壞時，違規派發的結束碼由 2 變成 1，原有的阻擋全部失效，而提示函式自己的例外處理管不到檔頭。**Action**：替阻擋型守衛新增匯入時，先分辨它服務輔助功能還是主判定，再以子程序執行 hook，讓該依賴真的無法匯入，餵入一個應被擋的輸入：

- 輔助功能的依賴：確認結束碼仍為 2，阻擋沒有受影響。
- 主判定的依賴：此時無法判定，結束碼不會是 2。確認結束碼非 0，且 stderr 有錯誤紀錄；再依 `multi-session-orchestration` skill 的 `references/behavior-change-checkpoints.md` §7 分級。

**`__main__` CLI 工具規則**（不經過 Hook 系統的 CLI 測試入口）：

| 規則 | 說明 |
|------|------|
| `sys.exit(1)` 是正確的 | CLI 用法錯誤或處理失敗應返回非零 exit code |
| stderr 輸出是正確的 | CLI 工具的標準錯誤輸出行為 |

**日誌配置標準模板**：

```python
# 正確：經 run_hook_safely 執行，日誌由 setup_hook_logging 建立（檔案 + stderr）
from lib import run_hook_safely

def main() -> int:
    ...  # 失敗時直接拋出例外
    return 0

if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "my-hook"))
```

```python
# 錯誤：StreamHandler 指向 stdout，日誌混進 runtime 解析的輸出
logging.basicConfig(handlers=[logging.StreamHandler(sys.stdout)])
```

**與 quality-baseline 規則 4 的關係**：兩者要求一致。規則 4 要求 hook 異常寫 stderr 並同時寫檔案日誌，對應上表「執行期例外」一列，由 `run_hook_safely` 完成；進程級失敗發生在 hook 的錯誤處理之前，hook 自己做不到，改由 runtime 記錄、框架讀取端轉告。

### 測試要求

每個 Hook 腳本必須有對應的單元測試：

```text
.claude/hooks/my-hook.py  ->  .claude/lib/tests/test_my_hook.py
```

測試執行：
```bash
uv run --with pytest python -m pytest .claude/lib/tests/ -v
```

`.claude/hooks/tests/` 下的測試一律指向 `.claude/hooks` 這個 uv 專案執行，依賴由該處 `pyproject.toml` 與 `uv.lock` 提供，不需 `--with` 旗標：

- 全量：`uv run --directory .claude/hooks pytest`
- 單檔或單一測項：`uv run --directory .claude/hooks pytest tests/<test-file>.py`

不要從 repo 根目錄以 `uv run --with pytest python -m pytest .claude/hooks/tests/` 執行——repo 根目錄無 `pyproject.toml`，uv 會改用僅含 `--with` 套件的臨時環境，導致 9 個模組出現 `ModuleNotFoundError: No module named 'yaml'` 並中斷收集。完整說明與 PEP 723 檔案的處理見 `.claude/hooks/tests/README.md`。

### 執行期驗證的 fixture 建置要件

以「同一輸入跑修改前與修改後版本、比對兩者輸出」驗證 hook 時，fixture 必須同時滿足下表兩項要件，並在比對修改後版本之前先做正向對照。

**Why**：下列兩種失效的輸出都是「hook 無輸出」，與「修改後放行」同形。驗證者看到修改後版本沒有輸出，會當成修改有效的證據，實際上 hook 根本沒有讀到 fixture。

**Consequence**：修改前後兩次都沒讀到 fixture 時，兩次輸出同為空，對照沒有鑑別力；若只跑修改後版本，空輸出會被記成「已放行」，證據不成立而票照樣收尾。

**Action**：

| 要件 | 做法 | 不滿足時的症狀 |
|------|------|--------------|
| 1. 專案根指向 fixture | 執行 hook 時設 `CLAUDE_PROJECT_DIR=<fixture 根>` 且 `HOOK_TEST_ISOLATION=1`。`hook_base` 的專案根解析在 cwd 位於 git linked worktree 時，以 worktree 判定優先於 `CLAUDE_PROJECT_DIR`；只有設了 `HOOK_TEST_ISOLATION=1` 才會直接採用 `CLAUDE_PROJECT_DIR` | 在 ticket worktree 內執行時，hook 讀到 worktree 的真實檔案，fixture 被忽略 |
| 2. fixture 不放在 hook 的放行路徑 | fixture 放在 hook 不排除的路徑；先讀目標 hook 的排除清單。例：`analysis-before-edit-checkpoint-hook.py` 對 `/tmp/`、`/private/tmp/`、含 `scratchpad` 或 `docs` 的路徑一律放行 | fixture 放在 scratchpad 時，修改前後輸出同為空 |

**正向對照步驟**：

1. 以修改前版本跑 fixture，確認它產生預期的輸出（阻擋訊息、提醒或日誌行）。沒有產生時，fixture 不成立，回頭檢查上表兩項，不進下一步。
2. 以同一 fixture、同一環境變數跑修改後版本。
3. 兩次輸出不同，才可記為執行期證據；把兩次輸出的差異寫進票面 Test Results。票面宣告行為不變時，依〈行為不變的重構〉。

本節的「修改前後輸出不同」與 ticket CLI 建票時產生的防護類 hook 驗收模板（「本 session 實地觸發確認」條目）所要求的證據相同；票面宣告行為不變時例外，依下方〈行為不變的重構〉。

#### 行為不變的重構

**適用條件**：票面 what 寫明行為不變。沒有寫明時，兩次輸出相同不算證據。

**Why**：行為不變的重構沒有「只有修改後分支才會產生的輸出」，修改前後的輸出本來就該相同。相同本身無法分辨「行為沒變」與「跑到的是舊版」或「兩次都沒讀到輸入」，需要另外兩項佐證。

**Action**：

| 項目 | 做法 |
|------|------|
| 輸入含正向對照 | 同一組輸入至少含一個會觸發判定的輸入。兩次輸出都是空白時，「相同」沒有意義，不算證據 |
| 版本證明 | 對修改後版本跑的那個檔案執行 `git hash-object <檔案路徑>`，票面附路徑與雜湊值 |
| 日誌行 | hook-logs/ 日誌行仍要貼。閘門只認日誌行，只寫輸出相同與雜湊值會被擋下 |

填寫範例：

```
[x] 當次執行環境下的觸發驗證結果：what 宣告行為不變；以三組輸入（應擋一、應放行二）跑修改前後版本，輸出與結束碼逐字相同，日誌行見 Test Results；修改後版本 .claude/hooks/<檔名>，git hash-object 為 <40 碼>
```

### 配置外部化

可配置參數應放入 `.claude/config/` 目錄：

- `agents.yaml` - 代理人分派規則
- `quality_rules.yaml` - 品質檢測規則

詳細 API 參考請見：[共用模組 README](../lib/README.md)

### Hook 註冊單一來源原則（settings.json 唯一，settings.local.json 禁註冊 hook）

**原則**：所有 hook 註冊一律寫入 `settings.json`（追蹤檔、被 sync 同步）。`settings.local.json` 僅放 `permissions` / `env` / `enabledMcpjsonServers` / `outputStyle` 等專案私有、不該散佈的配置，**禁止註冊任何 hook**。

**Why**：hook 的「實際位置」（檔案系統）與「註冊路徑」（settings.json 內的字串）是同一事實的兩份副本，搬檔不會自動更新註冊。一旦 hook relocate（如 `.claude/hooks/` → `.claude/skills/*/hooks/`），舊註冊即成幽靈，每次對應 event 觸發 runtime `No such file or directory`。

**Consequence（為何 local 層特別危險）**：`settings.local.json` 是 sync 排除檔，上游 relocate hook 並更新 canonical `settings.json` 後，**無任何機制能清理下游 local 層的舊註冊**——sync 碰不到 local 檔，孤兒 `--audit` 也掃不到 local 內部的孤兒註冊。故 local 層的 hook 註冊即使當下合法，relocate 後必成無法自癒的幽靈。同一 hook 跨 `settings.json` + `settings.local.json` 重複註冊則因 additive 合併語意而重複執行（auto-resume 類有副作用風險）。

**Action**：

| 場景 | 正確做法 |
|------|---------|
| 新增 hook | 註冊到 `settings.json`（非 `settings.local.json`） |
| 發現 local 層已有 hook 註冊 | 移至 `settings.json`，從 local 移除 |
| hook relocate | 更新 `settings.json` 的路徑；掃所有 settings 檔清理舊註冊 |

**強制層**：`hook-registration-coverage-check.py`（SessionStart）偵測三類問題並發出 WARNING——(1) 幽靈註冊（檔不存在）、(2) 跨檔重複註冊、(3) `settings.local.json` 內含任何 hook 註冊（latent ghost 預防，即使當下合法）。

### Hook 維護與擴充流程

**Hook 新增流程**：識別新的品質控制需求 -> 設計檢查邏輯和閾值 -> 實作 hook 腳本 -> 註冊到 `$CLAUDE_PROJECT_DIR/.claude/settings.json`（依上方單一註冊來源原則，禁用 settings.local.json）-> 建立說明文件 -> 測試和驗證。

**效能優化流程**：Performance Monitor Hook 自動偵測 -> 分析效能瓶頸根因 -> 實施優化策略 -> 驗證改善效果 -> 更新效能基準。

---

## 跨平台部署規範

> **核心理念**：Hook 系統必須在 macOS、Linux、Windows 三平台行為一致。任何「我的機器可以跑」的假設在跨平台都是陷阱。

Hook 在 macOS/Linux 上行為正常不代表 Windows 上可用。Windows 平台有三個獨立的斷層點會讓 Hook 完全無法啟動或輸出亂碼。

### 斷層點總覽

| 斷層 | 症狀 | 根因 |
|------|------|------|
| Python 環境 | Hook 完全不執行，顯示「Failed with non-blocking status code: No stderr output」 | Windows 11 預裝 Microsoft Store Python Stub（exit 9009，不寫任何輸出） |
| Shebang 污染 | env 找不到命令，exit 127，無 stderr | `core.autocrlf=true` 把 `#!/usr/bin/env -S uv run` 尾端加上 `\r` |
| Console 編碼 | 中文輸出亂碼、JSON 解析失敗、異常寫 stderr 二次失敗 | Windows console 預設 cp950（Big5）/cp936（GBK），非 UTF-8 |

### 規範 1：Windows Python 環境要求

| 要求 | 說明 |
|------|------|
| 安裝真實 Python 3.12+ | 從 python.org 下載安裝，或使用 uv 管理（`uv python install 3.12`） |
| 關閉 Microsoft Store 別名 | 設定 -> 應用程式 -> 進階應用程式設定 -> App 執行別名 -> 關閉 python.exe 與 python3.exe |
| 驗證 | `python --version` 必須回傳版本號且 `$LASTEXITCODE=0`（若 exit 9009 表示 stub 仍生效） |

**偵測 stub 的標準命令**（可納入 session-start 檢查）：

```powershell
$result = & python --version 2>&1
if ($LASTEXITCODE -eq 9009 -or -not $result) {
    Write-Warning "Python 是 Microsoft Store stub，請安裝真實 Python 或關閉 App 執行別名"
}
```

### 規範 2：Shebang 與換行符防護

所有 Python Hook 的 shebang 為 `#!/usr/bin/env -S uv run --quiet --script`。此 shebang 在 Windows 下必須配合以下兩項措施：

| 措施 | 實施位置 |
|------|---------|
| 專案根目錄 `.gitattributes` 強制 `*.py text eol=lf` | 防止 `core.autocrlf=true` 污染 shebang |
| `.claude/.gitattributes` 同步設定 | 隨框架 sync 傳播到其他專案 |
| Windows 使用者 clone 後執行 `git config core.autocrlf false` | 防止後續 commit 被污染 |

**驗證方式**：

```bash
git check-attr eol .claude/hooks/<任一>.py
# 預期輸出：eol: lf（非 unspecified）
```

### 規範 3：UTF-8 I/O 強制

Hook 執行時不可依賴 locale codepage，必須在入口強制 UTF-8。三種機制擇一（建議三者並用）：

**機制 A：Hook 入口呼叫 `ensure_utf8_io()`**

```python
def ensure_utf8_io() -> None:
    """強制 stdin/stdout/stderr 使用 UTF-8。Python 3.11+ 可用 reconfigure。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

def main() -> int:
    ensure_utf8_io()  # 必須在 read_json_from_stdin 之前
    ...
```

**機制 B：PEP 723 inline metadata 指定環境變數**

受限於 PEP 723 無法設定 env，此機制改由 hook launcher（CC runtime）提供 `PYTHONUTF8=1`。使用者環境需確保此變數存在。

**機制 C：subprocess 呼叫強制 encoding**

```python
# 錯誤：Windows 會用 cp950 解碼子程序輸出
subprocess.run(["git", "log"], capture_output=True, text=True)

# 正確：顯式指定 UTF-8 並處理非法字元
subprocess.run(
    ["git", "log"],
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
)
```

### 規範 4：路徑分隔符

`settings.json` 中的 hook command 路徑必須使用 forward slash（`/`），Windows 可正確解析。禁止使用 Windows 原生 backslash 或 escape 後 backslash，這會在 macOS/Linux 失效。

```json
{
  "command": ".claude/hooks/my-hook.py"
}
```

### 規範 5：Windows 測試要求

每個新建或修改的 Hook 必須通過以下兩項跨平台驗證：

| 驗證項 | 方法 |
|-------|------|
| shebang LF | `git check-attr eol <hook.py>` 顯示 `eol: lf` |
| UTF-8 I/O | 中文字串通過 `ensure_utf8_io()` 後輸出無亂碼 |
| subprocess encoding | grep `subprocess\.(run|Popen|check_output)` 結果均含 `encoding="utf-8"` |

### Hook 作者檢查清單

開發新 Hook 時，必做以下項目：

- [ ] Hook 入口呼叫 `ensure_utf8_io()`
- [ ] 所有 `subprocess.run/Popen/check_output` 加 `encoding="utf-8", errors="replace"`
- [ ] `settings.json` 的 command 路徑使用 forward slash
- [ ] 測試在 cp950/cp936 locale 下輸出不亂碼（至少理論驗證）
- [ ] 使用者文件提醒：Windows 需安裝真實 Python 並關閉 Store 別名
- [ ] Hook 檔案無 CRLF 污染（`git check-attr eol` 驗證）

---

## Hook 設計決策樹與反模式

### Hook 設計完整決策樹

新增 Hook 或修改既有 Hook 前，依下列決策樹判斷：

```
新 Hook 設計需求
    |
    v
[階段判斷] 攔截的動作屬哪個階段？
    |
    +-- 前期（Proposal/Phase 0/Phase 1） -> 進主動設計分支
    +-- 後期（Phase 3b/Phase 4） -> 進被動防禦分支
    |
    v
[主動設計分支]
    |
    v
問 1：錯誤延遲顯現嗎？
    +-- 是 -> Hook 必須前置，不可等錯誤發生
    +-- 否 -> 依原則 1 判斷
    |
    v
問 2：決策點還是執行點？
    +-- 決策點 -> 阻擋力建議 block
    +-- 執行點 -> 阻擋力建議 warn
    |
    v
問 3：觸發頻率預估？
    +-- 高頻 -> 考慮抽樣或條件化 matcher
    +-- 低頻 -> 全量觸發
    |
    v
[輸出] 前期 Hook 設計規格（matcher + 阻擋力 + 頻率）

[被動防禦分支]
    |
    v
問 1：既有 Hook 能覆蓋嗎？
    +-- 是 -> 不加新 Hook，調整既有
    +-- 否 -> 進入設計
    |
    v
問 2：預設降級條件？
    +-- 連續 N 次無錯自動降級
    +-- 2 Wave 觀察期後評估移除
    |
    v
[輸出] 後期 Hook 設計規格（含降級條件）
```

### 反模式清單

| 反模式 | 問題 | 替代 |
|-------|------|------|
| 1. Hook 疊加 Hook | 偵測到 Hook 誤報，用另一個 Hook 去攔截誤報，這是無限遞迴 | 修正原 Hook 的 matcher 條件或降級 |
| 2. 前期 Hook 不設計，等錯誤發生再補 | 「先上線，錯誤出現再補 Hook」只對「錯誤立即可見」有效；前期階段錯誤延遲顯現，補 Hook 時 sunk cost 已支付 | 前期階段設計時同步規劃 Hook |
| 3. 後期 Hook 無降級條件 | Hook 設計時沒設降級條件，導致永久高頻觸發 | 所有 Hook 設計時明示降級條件 + 生命週期階段 |
| 4. Hook 密度與摩擦力曲線相反 | 後期執行階段 Hook 密度高過前期決策階段，造成摩擦力倒置 | Hook 密度設計參照摩擦力曲線（前期高、後期低） |
| 5. Hook 存在但無統計 | Hook 長期運行但無觸發統計，無法評估 ROI | 所有 Hook 必須有觸發日誌，定期統計 action 比例 |

### Hook 落地檢查清單

**新增 Hook 時**：
- [ ] 明示 Hook 屬哪個階段（前期 / 後期）
- [ ] 若前期：已依階段特性主動設計
- [ ] 若後期：已設降級條件與觀察期
- [ ] 已規劃觸發日誌與統計機制
- [ ] Hook 本身符合摩擦力原則（不造成新倒置）

**既有 Hook 盤點時**：
- [ ] 近 N 個 Wave 觸發次數與 action 比例
- [ ] 是否符合降級條件
- [ ] 是否與既有 Hook 功能重疊
- [ ] 是否有疊加 Hook 的反模式

**Hook 降級執行時**：
- [ ] 降級前記錄 action 歷史供回滾
- [ ] 設定觀察期（至少 2 Wave）
- [ ] 設定快速恢復機制
- [ ] 通知 basil-hook-architect 彙整統計

---

## 相關文件

- `.claude/methodologies/hook-system-methodology.md` — Hook 系統核心方法論（系統架構 + 設計原則 + 階段平衡 + 生命週期）
- `.claude/references/hook-system-downgrade-tracking.md` — 降級觀察追蹤表 + Rollback SOP
- `.claude/references/hook-architect-technical-reference.md` — Event input/output 規範、技術參考
- `.claude/error-patterns/architecture/ARCH-019-hook-event-timing-mismatch.md` — Event 時機錯位完整錯誤模式
- `.claude/lib/README.md` — 共用模組 API 參考

---

**Last Updated**: 2026-12-24
**Version**: 1.3.1 — 〈輸出規範〉的匯入失敗確認分兩類：輔助功能的依賴確認仍為 exit 2，主判定的依賴確認非 0 且 stderr 有紀錄並分級
**Version**: 1.3.0 — 〈輸出規範〉補阻擋型守衛的匯入規則：import 期失敗時守衛不會阻擋；輔助功能的依賴在該功能的 try 內匯入，主判定的依賴維持檔頭匯入
**Version**: 1.2.0 — 〈模組化開發規範〉新增〈執行期驗證的 fixture 建置要件〉：專案根須以 `CLAUDE_PROJECT_DIR` 加 `HOOK_TEST_ISOLATION=1` 指向 fixture（linked worktree 內 worktree 判定優先）、fixture 不放在 hook 的放行路徑（如 scratchpad）；比對修改後版本前先以修改前版本做正向對照
**Version**: 1.1.0 — 〈輸出規範〉依 2026-11 runtime 實測改寫：exit 1 是 runtime 保存的錯誤紀錄而非需避開的 bug；新增失敗三層次與負責層表（執行期例外由 run_hook_safely、進程級失敗由 runtime 記錄加框架讀取端轉告、業務提醒由 hook 本身）；import 期失敗不吞成 exit 0；日誌不寫 stdout；與品質基線規則 4 的關係改為一致
**Version**: 1.0.0 — 從 hook-system-methodology.md 外移（hook 家族整併）：per-hook 程式碼詳解、Event 選擇決策流程、模組化開發規範、跨平台部署規範、Hook 設計完整決策樹與反模式清單；emoji 全數清理為純文字
