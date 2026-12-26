# Hook Architect 技術參考

本文件包含 basil-hook-architect 的詳細技術參考資料，從主代理人定義外移。
代理人需要查閱時讀取此檔案。

> 主文件：.claude/agents/basil-hook-architect.md

---

## v2.1.139-145 變更總覽

以下表格彙整 Claude Code v2.1.139-2.1.145 與 hook 系統相關的變更，供後續開發者快速定位各章節說明。已覆蓋的變更標示引用位置；未覆蓋的新增說明章節。

| 變更 | 引入版本 | 性質 | 影響 hook 數 | 說明章節 |
|------|---------|------|------------|---------|
| args exec form 不需引號 | v2.1.139 | API 簡化 | 0（現有寫法已兼容） | Hook 設定 Schema → Command handler → Exec form |
| PostToolUse continueOnBlock | v2.1.139 | 新能力 | 0（純機會，無須強制） | Hook 類型深度理解 → PostToolUse |
| hooks 無 terminal access | v2.1.139 | 行為限制 | 0（stderr 仍有效） | 環境變數與 effort 感知 → v2.1.139+ 終端存取限制 |
| MCP stdio 收到 CLAUDE_PROJECT_DIR | v2.1.139 | 配置擴充 | 0（hooks 不受影響） | 環境變數與 effort 感知（欄位表格） |
| terminalSequence 通知 | v2.1.141 | 新 API | 0（可整合機會） | JSON 處理 → terminalSequence 通知 |
| Stop 8-block cap | v2.1.143 | 行為限制 | 10 註冊 / 2 具 block 能力（評估通過） | Hook 類型深度理解 → Stop → v2.1.143 Stop 8-block cap |
| Stop/SubagentStop background_tasks | v2.1.145 | 新欄位 | 2（Stop + SubagentStop） | Hook 類型深度理解 → v2.1.145 Stop/SubagentStop input 新欄位 |
| Stop/SubagentStop session_crons | v2.1.145 | 新欄位 | 0（本專案未啟用） | 同上 |

---

## Hook 類型深度理解

### Event 快速索引

| 節奏 | Events |
|------|--------|
| Session lifecycle | `SessionStart`, `InstructionsLoaded`, `SessionEnd` |
| Turn lifecycle | `UserPromptSubmit`, `Stop`, `StopFailure`, `PreCompact`, `PostCompact` |
| Tool lifecycle | `PreToolUse`, `PermissionRequest`, `PermissionDenied`, `PostToolUse`, `PostToolUseFailure` |
| Agent / task lifecycle | `SubagentStart`, `SubagentStop`, `TaskCreated`, `TaskCompleted`, `TeammateIdle` |
| Environment async | `Notification`, `ConfigChange`, `CwdChanged`, `FileChanged`, `WorktreeCreate`, `WorktreeRemove` |
| MCP elicitation | `Elicitation`, `ElicitationResult` |

### SessionStart / SessionEnd
- **用途**: Session 生命週期管理
- **輸入**: session_id, transcript_path, source
- **輸出**: additionalContext (載入初始 context)
- **特點**: 無 Matcher，每次啟動/結束都執行

### InstructionsLoaded
- **用途**: 偵測 CLAUDE.md 或 `.claude/rules/*.md` 載入 context
- **輸入**: session_id, transcript_path, cwd, hook_event_name, load reason
- **輸出**: additionalContext
- **特點**: 可用於規則載入審計、上下文補充，不應阻擋一般流程

### UserPromptSubmit
- **用途**: Prompt 提交前的檢查和 Context 注入
- **輸入**: prompt, session_id, transcript_path
- **輸出**: decision (block/允許), additionalContext
- **特點**: 可阻止 Prompt 處理，stdout 加入 context

### PreToolUse
- **用途**: 工具執行前的權限控制和參數驗證
- **輸入**: tool_name, tool_input
- **輸出**: permissionDecision (allow/deny/ask)
- **特點**: 可阻止工具呼叫，Exit code 2 阻塊

### PermissionRequest / PermissionDenied
- **用途**:
  - `PermissionRequest`: 權限對話出現時記錄、補充審核或提示
  - `PermissionDenied`: auto mode classifier 拒絕工具時處理 retry 或提示
- **輸入**: tool_name, tool_input, permission context
- **輸出**: permission decision 或 retry decision
- **特點**: 適合權限審計；不得與一般 PreToolUse 安全檢查混淆

### PostToolUse
- **用途**: 工具執行後的日誌記錄和後處理
- **輸入**: tool_name, tool_input, tool_response, **duration_ms**（工具執行毫秒數，v2.1.119 引入；v2.1.141 強化覆蓋失敗路徑）
- **輸出**: decision (block), additionalContext
- **特點**: 工具已執行，只能回饋訊息；`duration_ms` 可用於效能監控（如偵測執行時間超過閾值）
- **`continueOnBlock` 設定**（v2.1.139+）：在 settings.json 的 PostToolUse hook 條目可加 `"continueOnBlock": true`，hook 回傳 block 決策時不會中斷回合，而是把 `permissionDecisionReason` 回饋給 Claude 繼續推進。適合「補正後繼續」而非「阻擋退場」的場景

### PostToolUseFailure
- **用途**: 工具執行失敗後記錄錯誤、分類失敗、提供修復指引
- **輸入**: tool_name, tool_input, failure response, **duration_ms**（v2.1.119 引入；v2.1.141 確認 PostToolUseFailure 一併接收）
- **輸出**: decision 或 additionalContext
- **特點**: 適合失敗觀測，不適合阻止已發生的工具呼叫；`duration_ms` 可用於記錄失敗前的等待時間

### Stop
- **用途**: 主線程停止時的後處理（檢查未完成工作、強制完成檢查清單等）
- **輸入**: session_id, transcript_path, stop_hook_active, **background_tasks**（v2.1.145+）, **session_crons**（v2.1.145+）
- **輸出**: decision (block), reason
- **特點**: 觸發於主線程結束，**非代理人**結束。可阻擋停止以要求完成特定工作。

**v2.1.143 Stop 8-block cap**：Stop 後 Claude 最多連續處理 **8 個 blocks**（tool use rounds）。若多個 Stop hook 均阻擋（block）並要求繼續工作，Claude 處理這些 block 的輪次受此上限約束。本專案 `settings.json` 目前註冊 **10 個 Stop hook**（evaluate-session、handoff-auto-resume-stop-hook、session-experience-persistence-reminder-hook、worktree-auto-commit-hook、stop-worklog-handoff-sync-check-hook、malformed-tool-call-detector-hook、context-depth-warning-hook、confabulation-audit-hook、memory-dir-audit-hook、session-registry-stop-heartbeat-hook）。逐檔確認實際輸出後，僅 **2 個具 block 能力**——handoff-auto-resume-stop-hook（輸出 `"decision": "block"`）與 malformed-tool-call-detector-hook（`return 2`，exit code 2）；其餘 8 個皆不含 block 決策（僅 `systemMessage` / 靜默 `exit 0`，含 stop-worklog-handoff-sync-check-hook 雖有 `_mark_blocked_this_session` 之類的內部旗標命名，實際仍 `sys.exit(0)` 不阻擋）。最壞情況同時觸發合計僅 2 blocks < 8，**在安全範圍內**。

**Why**：多 Stop hook 並行阻擋可能導致 Claude 進入無窮 block-continue 循環；v2.1.143 以 8-block 上限截斷，保護 session 不無止境延後退出。

**Consequence**：若未來新增 Stop hook 且啟用 block 決策，需重新評估各 hook 輸出量（8 blocks 非行數限制，而是 tool use block 計數），避免達到上限後 Claude 強制中斷尚未完成的收尾邏輯。

**Action**：新增 Stop hook 前，先清點現有 Stop hook 中**具 block 能力者**（非僅計註冊總數，見上段 2/10 之區分），確認合計不超過 7（保留 1 個緩衝）。輸出量大的 hook（如 evaluate-session）應實測確認在 1 block 內完成。

### SubagentStop
- **用途**: **代理人（subagent）真正完成時觸發**，提供代理人完成訊號源（清理派發記錄、驗證 commit、廣播完成、handoff 提醒等）
- **輸入**: session_id, transcript_path, stop_hook_active, **agent_id**, **agent_type**, **agent_transcript_path**, last_assistant_message (optional), **background_tasks**（v2.1.145+）, **session_crons**（v2.1.145+）
- **輸出**: decision (block), reason
- **特點**:
  - 涵蓋前台與 `run_in_background: true` 派發兩種模式
  - `agent_id` 為代理人精準識別碼，可用於匹配 `dispatch-active.json` 等狀態檔案
  - **與 PostToolUse(Agent) 區別**：PostToolUse(Agent) 在 background 派發時於**啟動時**觸發（非完成），SubagentStop 才是真完成訊號

> **重要**：「代理人完成」相關 Hook（清理派發、驗證 commit、廣播狀態、handoff 提醒等）一律使用 SubagentStop，**禁止使用 PostToolUse(Agent)**（時機錯位，詳見 ARCH-019）。

### v2.1.145 Stop/SubagentStop input 新欄位：background_tasks / session_crons

v2.1.145 起，Stop 與 SubagentStop 的 stdin JSON 新增兩個頂層欄位：

| 欄位 | 型別 | 觸發 event | 用途 |
|------|------|-----------|------|
| `background_tasks` | `list[dict]` | Stop, SubagentStop | 目前仍在執行的背景任務清單（每項為一個 task dict） |
| `session_crons` | `list[dict]` | Stop, SubagentStop | session 內排程的 cron 任務清單（本專案目前未啟用 CC session cron） |

**background_tasks 弱依賴策略**：

`background_tasks` 的 task dict 內部 schema 尚未正式文件化，且可能隨版本演進。本專案採**弱依賴策略**——只判斷 list 是否非空（代表有背景代理人執行中），不依賴 task dict 的內部欄位：

```python
def has_background_agents(input_data: dict, logger) -> bool:
    """只判斷 background_tasks list 非空，不讀 task dict 內部欄位。"""
    bg_tasks = input_data.get("background_tasks")
    if not isinstance(bg_tasks, list):
        return False
    return len(bg_tasks) > 0
```

**Why**：`background_tasks` 可直接取代過去依賴 `started_at` 時間戳推斷「30 分鐘內有無背景代理人」的魔術數字邏輯，提供更可靠的訊號。

**Consequence**：若 hook 不讀 `background_tasks` 而僅依賴 `started_at` 推斷，在背景代理人執行中時仍可能觸發誤報（如 stop-worklog-handoff-sync-check-hook 過去的誤報）。

**Action**：在 Stop / SubagentStop hook 需要判斷「是否有背景代理人執行中」時，優先讀 `background_tasks`；欄位不存在（舊版 CC）或空 list 時 fallback 到既有本地推斷邏輯。參考實作：`.claude/skills/ticket/hooks/handoff-auto-resume-stop-hook.py` 的 `has_background_agents()` 方法。

**session_crons**：

本專案目前**未啟用** Claude Code session cron 功能，`session_crons` 預計為空 list。列為已知能力，未來若啟用 session cron 需評估是否讀取此欄位做排程感知。

### SubagentStart
- **用途**: subagent spawn 時記錄派發、驗證 prompt、建立觀測狀態
- **輸入**: session_id, transcript_path, cwd, hook_event_name, agent metadata
- **輸出**: decision 或 additionalContext
- **特點**: 啟動時邏輯放這裡或 PreToolUse(Agent)；完成時邏輯仍放 SubagentStop

### TaskCreated / TaskCompleted
- **用途**: task 建立與完成狀態觀測
- **輸入**: task metadata
- **輸出**: `TaskCompleted` 可做完成後提醒或狀態同步
- **特點**: 無 matcher；每次 task 狀態事件都觸發

### StopFailure
- **用途**: turn 因 API error 結束時做觀測或紀錄
- **輸入**: error type（如 rate_limit、authentication_failed、billing_error、server_error）
- **輸出**: output 和 exit code 被忽略
- **特點**: 僅用於記錄，不可設計成流程阻擋

### TeammateIdle
- **用途**: agent team teammate 即將 idle 時補充工作或紀錄狀態
- **輸入**: teammate context
- **輸出**: decision
- **特點**: 無 matcher；只在 agent team 情境有意義

### ConfigChange / CwdChanged / FileChanged
- **用途**:
  - `ConfigChange`: 設定來源變更後重載或審計
  - `CwdChanged`: cwd 改變後做環境管理
  - `FileChanged`: watched file 在磁碟上變更時觸發
- **輸出**:
  - `CwdChanged` / `FileChanged` 可輸出環境或檔案變更後的補充 context
- **特點**: `FileChanged` matcher 是 literal filenames；`CwdChanged` 無 matcher

### WorktreeCreate / WorktreeRemove
- **用途**: worktree 建立/移除生命週期觀測與自訂行為
- **輸入**: worktree path、branch、建立或移除 context
- **輸出**:
  - `WorktreeCreate` 可取代預設 git 行為
  - `WorktreeRemove` 用於清理與記錄
- **特點**: 無 matcher；不可把未審查產出自動丟棄

### PreCompact / PostCompact
- **用途**: compact 前保存恢復提示、compact 後驗證上下文
- **輸入**: trigger (`manual` / `auto`)
- **輸出**: context 或記錄
- **特點**: compact 前後分離；不要把恢復提示生成放在 PostCompact 才做

### Elicitation / ElicitationResult
- **用途**: MCP server 要求使用者輸入與收到回覆的前後處理
- **輸入**: MCP server name、elicitation request 或 result
- **輸出**: elicitation decision 或 result handling
- **特點**: 僅適用 MCP elicitation 流程

---

## Hook 設定 Schema

### Handler 共通欄位

| 欄位 | 必填 | 說明 |
|------|------|------|
| `type` | 是 | `command` / `http` / `prompt` / `agent` / `mcp_tool` |
| `if` | 否 | permission rule syntax；只用於 tool events |
| `timeout` | 否 | handler timeout 秒數 |
| `statusMessage` | 否 | 執行時 spinner 訊息 |
| `once` | 否 | skill frontmatter 中可讓 hook 每 session 只跑一次 |

### Command handler

```json
{
  "type": "command",
  "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/check-style.py",
  "timeout": 30
}
```

| 欄位 | 說明 |
|------|------|
| `command` | **必填 string**。無 `args` 時為完整 shell 字串（shell form）；有 `args` 時為執行檔路徑（exec form） |
| `args` | 選填 `string[]`。出現時觸發 exec form，與 `command` 一起 spawn，不經 shell |
| `async` | true 時背景執行，不阻塞流程 |
| `asyncRewake` | true 時背景執行，exit code 2 會喚醒 Claude |
| `shell` | `bash` 或 `powershell` |

**Shell form（`args` 省略）**：

```json
{
  "type": "command",
  "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/check-style.py --strict",
  "timeout": 30
}
```

`command` 完整字串走 shell 解析，可用 pipe / redirect / `&&`，但含空白路徑或 backtick 需自行 quote。

**Exec form（`args` 出現，v2.1.139+，無 shell 解析）**：

```json
{
  "type": "command",
  "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/check-style.py",
  "args": ["--strict", "--report-dir=$CLAUDE_PROJECT_DIR/.claude/hook-logs"],
  "timeout": 30
}
```

**注意**：`command` 永遠是必填 string，**不能省略**。`args` 僅作為「執行檔的 argv」，不是 `command` 的替代品。本檔先前曾錯誤示範「args 取代 command」並導致 settings.json schema 驗證失敗（`/doctor` 報 `command: Expected string, but received undefined`）；範例已更正為官方 schema。

> **官方來源**：https://code.claude.com/docs/en/hooks（Command hook fields 章節）。修改本段前必須 WebFetch 官方文件驗證 schema，禁止靠 release notes 推測。

### HTTP handler

```json
{
  "type": "http",
  "url": "http://localhost:8080/hooks/pre-tool-use",
  "timeout": 30,
  "headers": {
    "Authorization": "Bearer $HOOK_TOKEN"
  },
  "allowedEnvVars": ["HOOK_TOKEN"]
}
```

HTTP handler 將事件 JSON 以 POST body 送出，response body 使用與 command hook 相同的 JSON output 格式。非 2xx、連線失敗與 timeout 都是 non-blocking error；需要 block/deny 時，endpoint 必須回 2xx 且 body 含對應 JSON 決策。

### Prompt / agent handler

```json
{
  "type": "prompt",
  "prompt": "Return JSON decision for this hook input: $ARGUMENTS",
  "model": "fast"
}
```

```json
{
  "type": "agent",
  "prompt": "Inspect the changed files and return a JSON decision: $ARGUMENTS",
  "timeout": 60
}
```

Prompt hook 適合語意判斷。Agent hook 適合需要 Read/Grep/Glob 的複合檢查，屬實驗性能力，必須限制 scope。

### MCP tool handler（v2.1.118+）

```json
{
  "type": "mcp_tool",
  "server": "serena",
  "tool": "search_for_pattern",
  "arguments": {
    "pattern": "$HOOK_INPUT_TOOL_NAME"
  }
}
```

| 欄位 | 說明 |
|------|------|
| `server` | MCP server 名稱（必須已在 session 中連線） |
| `tool` | 要呼叫的 MCP tool 名稱 |
| `arguments` | 傳給 MCP tool 的參數（可引用 `$ARGUMENTS` 等 hook 環境變數） |

Hook 可直接呼叫 MCP tool，無需透過 command 腳本再橋接。適合需要 serena 語意操作（如符號查詢）或其他 MCP server 能力的 hook。**限制**：server 必須已在 session 中連線，否則 handler 失敗為 non-blocking error。

### 環境變數與 effort 感知（v2.1.132-2.1.141）

Hook 進程可從以下環境變數和 JSON payload 欄位取得 session/runtime 上下文：

| 來源 | 欄位 | 引入版本 | 用途 |
|------|------|---------|------|
| env | `$CLAUDE_PROJECT_DIR` | 早期 | 專案根目錄絕對路徑（hook command 路徑展開首選） |
| env | `$CLAUDE_CODE_SESSION_ID` | v2.1.132+ | 與 hook stdin payload 的 `session_id` 一致；Bash 子進程也可取得 |
| env | `$CLAUDE_EFFORT` | v2.1.133+ | 當前 effort level（如 `low` / `medium` / `high`），與 stdin `effort.level` 同步 |
| env | `$CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN` | v2.1.132+ | `=1` 時 opt-out 全螢幕渲染（影響終端型 hook 行為） |
| stdin payload | `effort.level` | v2.1.133+ | hook JSON 輸入新增頂層欄位 |
| MCP stdio server env | `CLAUDE_PROJECT_DIR` | v2.1.139+ | MCP stdio server 子進程現可取得 |
| MCP stdio server env | `CLAUDE_CODE_SESSION_ID` / `CLAUDECODE` | v2.1.154+ | MCP stdio server 子進程現可取得 session id 與 `CLAUDECODE=1` 標記，可用於將工具呼叫遙測關聯到特定 session（如 dispatch_stats / 日誌） |

> **可選增強（非強制）**：上述 MCP session 關聯能力為可選用途。hook / MCP 不必使用 session id；僅在需要把工具呼叫遙測關聯到特定 session 時採用。預設不依賴此能力即可正常運作。

**effort 感知範例**：

> **交叉引用（先讀這裡）**：下方範例僅示範 effort 允許的用法——控制 audit log 詳細度，**不得**用 effort 短路核心 block 邏輯。完整判準見下方「設計鐵則：事實判斷型 hook 必擋 + effort 解耦」章節；範例形態直接對應該章節案例表的 `phase4-decision-enforcement-hook`。

```python
import os

def main() -> int:
    logger = setup_hook_logging("my-hook")
    payload = read_json_from_stdin(logger)
    if payload is None:
        return 0

    effort = (payload.get("effort") or {}).get("level") or os.environ.get("CLAUDE_EFFORT", "medium")

    violation = check_violation(payload)  # 事實判斷：核心 block 邏輯，永不依 effort 短路

    if effort == "high":
        log_audit_detail(logger, payload)  # effort 只控制 audit log 詳細度，非放行與否

    if violation:
        return 2  # block 邏輯不因 effort=low 而放行
    return 0
```

`effort` 只允許調整 audit log 的詳細度或次要 annotation 輸出量；事實判斷型 hook 的核心 block 邏輯必須不受 effort 影響，禁止以 `if effort == "low": return 0` 形式短路放行（見下方設計鐵則）。

### v2.1.139+ 終端存取限制

v2.1.139 起，hook process **無法直接存取宿主終端**（raw terminal file descriptor，如 `/dev/tty`）。此限制影響試圖繞過 stdout/stderr 直接操控終端的場景，但**不影響 stderr pipe**。

**Why**：理解此限制對正確詮釋規則 4（Hook 失敗必須可見）至關重要。若誤解為「stderr 被丟棄」，可能錯誤地認為規則 4 的 stderr 雙通道要求已失效。

**精確語意區分**：

| 場景 | 是否受限 | 說明 |
|------|---------|------|
| `sys.stderr.write(...)` / `print(..., file=sys.stderr)` | **不受限** | stderr pipe 由 Claude Code 讀取，仍呈現為 hook error 訊息（UI 可見，IMP-048 確認） |
| `/dev/tty` 直接寫入 | **受限** | hook process 無此 fd 存取權，無法直接操控宿主終端 |
| `terminalSequence` JSON 欄位 | **可用** | 透過 hookSpecificOutput 欄位傳遞終端通知，不依賴 terminal fd（v2.1.141+，詳見下方 terminalSequence 章節） |

**Consequence**：本專案所有 hook 均透過 `sys.stderr` 寫入（不直接操控終端 fd），規則 4 的「stderr 可見性機制」在 v2.1.139+ 下**仍然有效**，不需修訂規則 4 本體。

**Action**：hook 開發中若需要讓用戶在「非錯誤但需注意」情境下看到提示（而非僅 error-level 的 stderr），可使用 `terminalSequence` 欄位（v2.1.141+）作為第二可見通道，與 stderr 錯誤通道明確分工。禁止試圖直接寫入 `/dev/tty`，在 v2.1.139+ 下會靜默失敗。

### 設計鐵則：事實判斷型 hook 必擋 + effort 解耦

**Why**：hook 訊息可分為兩類：「事實判斷」（字元集違規、結構缺鍵、格式錯誤等客觀狀態）與「決策話術」（推薦、建議、評估等主觀語意）。前者違規是客觀事實，與使用者主觀意願無關；effort 只代表使用者投入深度，不代表對客觀事實的豁免。若事實判斷型 hook 允許 effort=low 放行，等同「省力模式下字元集可亂用」，強制力與設計意圖相互矛盾。

**Consequence**：事實判斷型 hook 若依 effort 短路放行，會在使用者切換 low effort 時靜默失去防護；違規在 low effort session 下累積，切回 high effort 才觸發大量阻擋，修復成本反而更高。

**Action**：設計新 hook 前先完成分類判斷（見下方判別表）。事實判斷型 hook 的核心 block 邏輯**永不依 effort 短路**；effort 只允許控制 audit log 詳細度或次要 annotation 的輸出量。

#### 事實判斷 vs 決策話術分類標準

| 類型 | 定義 | 典型訊號 | effort 可短路？ |
|------|------|---------|--------------|
| 事實判斷 | 客觀可驗證的狀態違規（缺鍵值、字元集錯誤、結構不符） | 缺鍵值 / 字元集錯誤 / 必填欄位缺失 / 格式結構違規 | 否（核心 block 永不短路） |
| 決策話術 | 主觀語意評估（推薦、建議、風格偏好） | 「建議」「推薦」「可考慮」「評估後」 | 是（適度依 effort 調整深度） |

#### 4 hook 落地案例對照

| Hook | 訊息類型 | effort 處置 | 設計依據 |
|------|---------|------------|---------|
| `phase4-decision-enforcement-hook` | 事實判斷（PC-093：延後話術偵測） | `low` 抑制 audit log；**block 邏輯永不放行** | 延後話術是事實，與 effort 無關 |
| `wrap-decision-tripwire-hook` | 事實訊號（PC-066/PC-093：缺必要欄位） | **不短路**，僅 logger 留痕 | 缺欄位是事實，low effort 不豁免 |
| `askuserquestion-charset-guard-hook` | 事實判斷（PC-074/PC-131：字元集違規） | **不短路**，僅 logger 留痕 | 字元集錯誤是事實，與努力程度無關 |
| `auq-option-pattern-detector-hook` | 事實判斷（PC-064：純文字選項結構違規） | **不短路**，僅 logger 留痕 | 結構違規是事實，不隨 effort 變動 |

#### 未來 hook 設計自問句

設計新 hook 時，在實作前回答以下兩問：

1. **「我的訊號是事實還是決策？」** — 若可用客觀條件判別（正規表達式、鍵值存在、字元集）即為事實；若需主觀評估（風格、推薦、評估質量）即為決策話術。
2. **「核心訊號 vs 詳細 audit 是否可分離？」** — 若可分離，核心 block 邏輯走事實路徑（永不短路），詳細 audit 可依 effort 調整輸出量（low 抑制、high 展開）；若不可分離，整體視為事實判斷處理。

### `if` 條件範例

```json
{
  "type": "command",
  "if": "Bash(git push *)",
  "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/pre-push-check.py"
}
```

```json
{
  "type": "command",
  "if": "Edit(*.md)",
  "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/markdown-policy-check.py"
}
```

```json
{
  "type": "command",
  "if": "Bash(uv run *)",
  "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/test-command-check.py"
}
```

---

## UV 單檔模式

### PEP 723 Inline Script Metadata

```python
#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "jsonschema>=4.0",
# ]
# ///

import json
import sys
```

**優點**: 依賴隔離、可移植性、零配置、UV 快取機制

**注意**: Claude Code 執行 `.py` Hook 時直接使用系統 `python3`，完全忽略 shebang。
shebang 保留供終端機直接執行時使用。

---

## 標準 Hook 結構（完整骨架）

新建 Python Hook 時可複製以下骨架。涵蓋 shebang、`sys.path` 注入、helper 透過參數接收 logger、`run_hook_safely` 包裝 `__main__` 入口。強制要求（導入 hook_utils、named logger、main 返回 int、logger 於 `main()` 內初始化）見 `.claude/agents/basil-hook-architect.md`「hook_utils 統一日誌規範」章節。

```python
#!/usr/bin/env python3
"""Hook 描述。"""

import sys
from pathlib import Path

# 加入 hook_utils 路徑（相同目錄）
sys.path.insert(0, str(Path(__file__).parent))

from hook_utils import setup_hook_logging, run_hook_safely, read_json_from_stdin


def helper_function(logger):
    """Helper 函式必須透過參數接收 logger。"""
    logger.info("處理細節")


def main() -> int:
    """Hook 主邏輯。"""
    logger = setup_hook_logging("my-hook-name")

    # stdin 解析：必須使用統一入口
    input_data = read_json_from_stdin(logger)
    if input_data is None:
        return 0  # 空輸入或解析失敗，正常退出（已記錄到日誌）

    # ... 業務邏輯 ...
    helper_function(logger)
    return 0  # 成功


if __name__ == "__main__":
    sys.exit(run_hook_safely(main, "my-hook-name"))
```

---

## JSON 處理

### stdin 輸入讀取

**強制規範**：所有 Hook 必須使用 `hook_utils.read_json_from_stdin(logger)` 讀取 stdin，禁止直接 `json.load(sys.stdin)`。

```python
from hook_utils import setup_hook_logging, read_json_from_stdin

def main():
    logger = setup_hook_logging("hook-name")
    input_data = read_json_from_stdin(logger)
    if input_data is None:
        return 0  # 空輸入或解析失敗，正常退出（已記錄到日誌）
    # ... 處理邏輯 ...
```

**禁止的模式**：
```python
# 錯誤：直接 json.load — 已全面遷移移除
input_data = json.load(sys.stdin)
```

### Hook payload 欄位對照表

hook 讀錯 payload 欄位時不會報錯：帶預設值的取值把缺失轉成空值，接著走「條件不滿足」分支，退出碼與日誌都正常。本表列出各事件 payload 可讀的欄位，依據只限官方文件與實機樣本，不從既有 hook 的寫法反推。`.claude/hooks/tests/test_hook_payload_field_inventory.py` 會逐支掃描已註冊 hook 從 payload、`tool_input`、`tool_response` 讀取的欄位，讀到本表以外的欄位時測試轉紅。

**新增欄位列的條件**：要寫明來源。官方文件寫「官方 hooks 文件」；實機樣本要寫出擷取方式與日期。範圍 `common` 適用所有事件；`tool_input:<工具>`、`tool_response:<工具>` 依 hook 註冊的 matcher 套用，matcher 為 `*` 時套用全部工具。

**讀取方式不在本表範圍**：本表只列 Claude Code 送進 hook 的欄位。hook 自己的狀態檔、設定檔不經過這張表。

| 範圍 | 欄位 | 來源 |
|------|------|------|
| common | `session_id` `prompt_id` `transcript_path` `cwd` `scratchpad_dir` `permission_mode` `effort` `hook_event_name` `agent_id` `agent_type` | 官方 hooks 文件〈Common input fields〉 |
| SessionStart | `source` `model` `session_title` `seconds_since_last_response` `context_tokens` `prompt_cache_likely_expired` `estimated_cache_write_usd` | 官方 hooks 文件〈SessionStart〉 |
| UserPromptSubmit | `prompt` `session_title` | 官方 hooks 文件〈UserPromptSubmit〉 |
| PreToolUse | `tool_name` `tool_input` `tool_use_id` `mcp_server` | 官方 hooks 文件〈PreToolUse〉 |
| PermissionRequest | `tool_name` `tool_input` `permission_suggestions` `mcp_server` | 官方 hooks 文件〈PermissionRequest〉 |
| PermissionDenied | `tool_name` `tool_input` `tool_use_id` `reason` `mcp_server` | 官方 hooks 文件〈PermissionDenied〉 |
| PostToolUse | `tool_name` `tool_input` `tool_response` `tool_use_id` `duration_ms` `mcp_server` | 官方 hooks 文件〈PostToolUse〉 |
| PostToolUseFailure | `tool_name` `tool_input` `tool_use_id` `error` `is_interrupt` `duration_ms` `mcp_server` | 官方 hooks 文件〈PostToolUseFailure〉 |
| Stop | `stop_hook_active` `last_assistant_message` `background_tasks` `session_crons` | 官方 hooks 文件〈Stop〉 |
| SubagentStop | `stop_hook_active` `last_assistant_message` `background_tasks` `session_crons` `agent_transcript_path` | 官方 hooks 文件〈SubagentStop〉 |
| SubagentStart | `agent_id` `agent_type` | 官方 hooks 文件〈SubagentStart〉 |
| Notification | `message` `title` `notification_type` | 官方 hooks 文件〈Notification〉 |
| SessionEnd | `reason` | 官方 hooks 文件〈SessionEnd〉 |
| PreCompact | `trigger` `custom_instructions` | 官方 hooks 文件〈PreCompact〉 |
| PostCompact | `trigger` `compact_summary` | 官方 hooks 文件〈PostCompact〉 |
| tool_input:Bash | `command` `description` `timeout` `run_in_background` | 官方 hooks 文件〈PreToolUse〉Bash |
| tool_input:Write | `file_path` `content` | 官方 hooks 文件〈PreToolUse〉Write |
| tool_input:Edit | `file_path` `old_string` `new_string` `replace_all` | 官方 hooks 文件〈PreToolUse〉Edit |
| tool_input:Read | `file_path` `offset` `limit` | 官方 hooks 文件〈PreToolUse〉Read |
| tool_input:Glob | `pattern` `path` | 官方 hooks 文件〈PreToolUse〉Glob |
| tool_input:Grep | `pattern` `path` `glob` `output_mode` `-i` `multiline` | 官方 hooks 文件〈PreToolUse〉Grep |
| tool_input:WebFetch | `url` `prompt` `offset` | 官方 hooks 文件〈PreToolUse〉WebFetch |
| tool_input:WebSearch | `query` `allowed_domains` `blocked_domains` `mode` | 官方 hooks 文件〈PreToolUse〉WebSearch |
| tool_input:Agent | `prompt` `description` `subagent_type` `model` | 官方 hooks 文件〈PreToolUse〉Agent |
| tool_input:Agent | `name` `isolation` `run_in_background` | Agent 工具定義（模型可見的參數 schema，2026-11-13 擷取） |
| tool_input:SendMessage | `to` | SendMessage 工具定義（模型可見的參數 schema，`to` 為必填，2026-11-13 擷取） |
| tool_input:NotebookEdit | `notebook_path` `cell_id` `cell_type` `edit_mode` `new_source` | NotebookEdit 工具定義（模型可見的參數 schema，2026-11-13 擷取） |
| tool_input:TodoWrite | `todos` | 實機樣本：tarrragon/claude#35 留言，TodoWrite payload 為 `tool_input.todos[]`，頂層沒有 content |
| tool_input:AskUserQuestion | `questions` `answers` | 官方 hooks 文件〈PreToolUse〉AskUserQuestion |
| tool_input:ExitPlanMode | `plan` `planFilePath` | 官方 hooks 文件〈PreToolUse〉ExitPlanMode |
| tool_input:mcp__github__issue_write | `owner` `repo` `method` | 工具定義（模型可見的參數 schema，2026-12-25 以 ToolSearch 擷取） |
| tool_input:mcp__github__add_issue_comment | `owner` `repo` | 工具定義（模型可見的參數 schema，2026-12-25 以 ToolSearch 擷取） |
| tool_input:mcp__github__update_issue_comment | `owner` `repo` | 工具定義（模型可見的參數 schema，2026-12-25 以 ToolSearch 擷取） |
| tool_input:mcp__github__sub_issue_write | `owner` `repo` | 工具定義（模型可見的參數 schema，2026-12-25 以 ToolSearch 擷取） |
| tool_input:mcp__github__update_issue_status | `owner` `repo` | 工具定義（模型可見的參數 schema，2026-12-25 以 ToolSearch 擷取） |
| tool_input:mcp__github__assign_copilot_to_issue | `owner` `repo` | 工具定義（模型可見的參數 schema，2026-12-25 以 ToolSearch 擷取） |
| tool_response:Bash | `stdout` `stderr` `interrupted` `isImage` `bashEditDiff` | 官方 hooks 文件〈PostToolUse〉 |
| tool_response:Write | `filePath` `type` | 官方 hooks 文件〈PostToolUse〉 |
| tool_response:Agent | `status` `agentId` `content` `resolvedModel` `modelsUsed` `totalTokens` `totalDurationMs` `totalToolUseCount` `usage` | 官方 hooks 文件〈PostToolUse〉 |
| tool_response:ExitPlanMode | `plan` `filePath` | 官方 hooks 文件〈PostToolUse〉 |

上表的 `tool_input:Glob`、`tool_input:Grep` 兩列只在工具存在時適用。搜尋類攔截掛 Bash matcher：macOS、Linux、WSL 的預設工具集沒有 Grep、Glob，工具不在時以它們為 matcher 的 hook 不會觸發，也沒有訊號。工具被取回的情境見 `.claude/references/agent-authoring-guide.md`〈tools — 搜尋工具的平台前提〉。

### hookSpecificOutput 格式

```json
{
  "hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "permissionDecision": "allow",
    "permissionDecisionReason": "説明原因"
  },
  "suppressOutput": true
}
```

### permissionDecision 控制
- **allow**: 繞過權限檢查，直接允許
- **deny**: 阻止執行
- **ask**: 要求使用者確認

### terminalSequence 通知（v2.1.141+）

Hook JSON output 新增 `terminalSequence` 欄位，讓 hook 在無 controlling terminal（如背景 / SSH / `run_in_background`）情境下仍能發出桌面通知、視窗標題、bell：

```json
{
  "hookSpecificOutput": {
    "hookEventName": "Notification",
    "terminalSequence": {
      "title": "TDD Phase 4 完成",
      "notification": "驗收通過，可 commit",
      "bell": true
    }
  }
}
```

| 子欄位 | 用途 |
|-------|------|
| `title` | 終端視窗標題（OSC 2） |
| `notification` | 桌面通知（macOS / Linux notify-osd / Windows toast） |
| `bell` | true 時發出終端 bell（`\x07`） |

適合長時 hook（pre-push、test runner、agent 完成廣播）通知用戶切回 Claude Code。取代過去自行送 OSC escape 的脆弱做法。

### 受眾評估 checklist（additionalContext / systemMessage 強制項）

任何輸出 `additionalContext` / `systemMessage` 的 hook，設計時必須評估 subagent 受眾適切性。

**Why**：hook 開發的隱含假設是「觸發者 = PM 主線程」，但 PostToolUse / Stop event 對 subagent 同樣觸發，且 CC runtime 無受眾標記機制——所有注入訊息對觸發方的 LLM 一視同仁（PC-V1-004 根因）。

**Consequence**：PM-only 訊息注入 subagent context 造成雙向污染——入口方向：指令性訊息（「建議 git merge」等）誘導唯讀 subagent 越界執行寫入操作；出口方向：subagent final-message 被 Stop hook 訊息擠壓，PM 驗收依據遺失。

**Action**：

| 步驟 | 檢查項 |
|------|--------|
| 1 | hook 是否輸出 `additionalContext` / `systemMessage`？否 → 免檢 |
| 2 | 訊息受眾是誰？對 subagent 同樣有意義（如格式錯誤回饋）→ 可保留；PM-only（commit 提醒、派發建議、checkpoint 提示）→ 進步驟 3 |
| 3 | PM-only 訊息必加 `is_subagent_environment()`（`.claude/lib/hook_io.py`，原路徑見表後附註）早期跳過 |
| 4 | 跳過位置遵循既有修復慣例：輸入解析後、業務邏輯前早期 return（先 parse input 取得 `agent_id` 欄位，命中即輸出 DEFAULT_OUTPUT 並 return） |

附註：上表步驟 3 的原路徑為 `.claude/hooks/hook_utils/hook_io.py`，2026-08-22 文件複查更正，原路徑已不存在是預期的。<!-- broken-link-exempt: 本行為更正說明，其內容正是在陳述原路徑已不存在，路徑不存在是預期的 -->

**識別訊號**：hook 原始碼有 `additionalContext` / `systemMessage` 輸出但 grep 不到 `is_subagent_environment`，即為待評估對象。完整症狀與案例見 `.claude/error-patterns/process-compliance/PC-V1-004-hook-injection-audience-mismatch.md`。

### 開工前探針

新 hook 寫判定邏輯之前，先以探針 hook 觀測三件事：

| 確認項 | 觀測方式 |
|--------|---------|
| 觸發條件：目標情境是否觸發所選事件 | 探針每次被呼叫寫一筆日誌，再實際製造該情境 |
| payload 欄位：判定要讀的欄位是否存在、內容為何 | 探針把 stdin 原文寫檔 |
| 輸出是否送達：受眾是否看得到，何時看得到 | 探針輸出唯一標記，再請模型複述；時點一併記錄 |

探針腳本、payload 樣本與量測環境（版本、模式、次數）存版控。SessionStart 類 hook 只能在合併後的新 session 驗證，開發中的 session 不會再跑一次啟動事件。

略過探針的三個情境：

| 假設 | 實際情況 |
|------|---------|
| 守衛擋下的操作可由 PostToolUseFailure 偵測 | PreToolUse 以 exit 2 擋下的呼叫不觸發該事件，偵測 hook 收不到任何輸入 |
| AskUserQuestion 的 PreToolUse 提示能影響當次提問 | 對話框在放行後立即呈現給用戶，`additionalContext` 何時進入模型 context 未先觀測 |
| SessionStart 一定帶 stdin 內容 | stdin 為空時讀取函式回傳 `None`，hook 直接返回，不注入也不寫日誌 |

### 事件類型與輸出管道的可見性對照表

**Why**：品質基線規則 4 只要求失敗對用戶可見（stderr）。提醒類輸出若受眾是模型，exit 0 的 stderr 不進模型 context，提醒靜默失效（IMP-GPD-004）。

**Consequence**：作者照字面寫 stderr 加 exit 0，hook 日誌顯示正常執行，模型行為卻不受提醒影響，且無任何錯誤訊號。

**Action**：先宣告受眾，再依下表選管道。

實測（2026-10，`claude -p` 探針 hook）：各事件註冊多支探針，每支以不同管道輸出唯一標記，再請模型列出 context 中的標記；探針另寫日誌確認分支實際執行。「是」為標記出現在模型 context；「否」為探針已執行但模型回報未見；「未測」未實測。

| 事件 | exit 0 stderr | exit 0 純文字 stdout | additionalContext | systemMessage | exit 2 stderr | decision block reason |
|------|---------------|----------------------|-------------------|---------------|---------------|-----------------------|
| UserPromptSubmit | 否 | 是 | 是 | 否 | 否（提示被擋下，訊息顯示於用戶端，模型不執行） | 否（同左） |
| SessionStart | 否 | 是 | 是 | 否 | 否 | 未測 |
| PreToolUse | 否 | 否 | 是 | 否 | 是（自然觀測） | 未測 |
| PostToolUse | 否 | 否 | 是 | 否 | 是 | 是 |
| PostToolUseFailure | 否 | 否 | 是 | 未測 | 是 | 未測 |
| Stop | 否 | 否 | 是（模型續跑） | 否 | 是（模型續跑） | 是（模型續跑） |
| SubagentStop | 未測 | 未測 | 未測 | 未測 | 未測 | 未測 |
| PermissionDenied | 未測 | 未測 | 否 | 未測 | 未測 | 未測 |

用戶欄位：`-p` 模式無 UI，未實測。專案紀錄（IMP-048）稱非零結束碼的 stderr 顯示為 hook error。

附帶事實：

- 非標準欄位（`message`、無 decision 的 `reason`、`suppressOutput`）對模型不可見。
- Bash PostToolUse 的 `tool_response.stderr` 恆為空字串，stderr 併入 stdout；失敗命令走 PostToolUseFailure，payload 改帶 `error` 欄位（內容為結束碼加交錯的 stdout 與 stderr）。
- Pre／Post 類事件的純文字 stdout 不僅模型不可見，另有 JSON validation 風險（IMP-055）。
- Stop 上可見管道會使模型續跑，選用前確認是否要讓模型繼續。
- auto 模式拒絕工具呼叫會觸發 PermissionDenied，settings 的 deny 規則不觸發（實測：Claude Code 2.1.358、auto 模式、opus、拋棄式專案，2026-12-24，每項一次）。官方 hooks 文件〈PermissionDenied decision control〉列出的輸出只有 `hookSpecificOutput.retry`，沒有 `additionalContext`（2026-12-24 核對原文）。
- PreToolUse 結束碼 1 而 stdout 為合法的 deny JSON 時也會擋下（實測兩次；官方 hooks 文件原文相同。Claude Code 2.1.358、`claude -p`、haiku、拋棄式專案，2026-12-24）。
- PreToolUse 結束碼 2 又有 deny JSON 時擋下，模型只看到 JSON 的理由，看不到 stderr（實測三次。Claude Code 2.1.358、`claude -p`、haiku、拋棄式專案，2026-12-24）。

**選管道速查**：

| 受眾 | 管道 |
|------|------|
| 模型，提醒即可 | `emit_hook_output` 輸出 `additionalContext`（`.claude/lib/hook_io.py`，PM-only 訊息用 `audience="pm_only"`） |
| 模型，須使其停手 | exit 2 加 stderr，或 decision block |
| 用戶 | 非零結束碼加 stderr；SessionStart 可用純文字 stdout |
| 營運日誌 | `setup_hook_logging` 日誌，不輸出 |

案例與 IMP-055 的對照見 IMP-GPD-004（`.claude/error-patterns/implementation/` 下）。

---

## git 原生 hook 的安裝與移除

CC hook 守不住自身的載入來源：`settings.json` 語法錯誤時全部 hook 不載入，也不會有任何訊號。這類檢查改放在 git 原生 hook，由已註冊的 SessionStart hook `git-ref-transaction-guard-install-hook.py` 在每次 session 啟動時冪等安裝。`.git/` 不受版本控制，新 clone 或新 worktree 都要重裝。

| git hook | 掛載的檢查 | 阻擋條件 | 判定以外的失敗 |
|----------|-----------|---------|---------------|
| `reference-transaction` | `git-ref-transaction-content-guard.py`（ref 寫入前的內容掃描） | guard 結束碼 87 | 放行並寫 stderr |
| `pre-commit` | `settings-json-syntax-precommit.py`（staged 的 `.claude/settings.json` 能否以 JSON 載入） | 腳本結束碼 87（錯誤訊息含行列） | 放行並寫 stderr |

**安裝位置**：`git rev-parse --git-common-dir` 下的 `hooks/`。所有 worktree 共用同一份，裝一次就涵蓋全部 worktree。

**pre-commit 的安裝規則**：

| 現況 | 安裝器行為 |
|------|-----------|
| 沒有 `pre-commit` | 寫入 shim |
| 已是本 shim（含 `# settings-json-syntax-precommit shim`） | 內容相同略過，不同則更新 |
| 使用者自訂的 `pre-commit` | 改名為 `pre-commit.local`，shim 檢查完 settings.json 後串接呼叫它，內容不變 |
| 自訂 `pre-commit` 與 `pre-commit.local` 同時存在 | 無法串接，跳過安裝，寫 stderr 警告 |
| `core.hooksPath` 有設定 | git 不讀 `.git/hooks`，跳過安裝，寫 stderr 警告；需要時在該目錄的 pre-commit 自行呼叫閘門腳本 |

**涵蓋範圍**：pre-commit 只在 `git commit` 時執行，包括解完衝突後以 `git merge --continue` 完成的合併提交。下列路徑不觸發 pre-commit，不在涵蓋範圍內：無衝突自動完成的 `git merge`、`cherry-pick`、`commit-tree` 加 `update-ref`（如 worktree 合併閘門、隔離索引提交）、sync-pull 寫入的 settings.json、編輯後未 commit 就開新 session。

**確認已安裝**：

```bash
head -3 "$(git rev-parse --git-common-dir)/hooks/pre-commit"   # 第 2 行應含 settings-json-syntax-precommit shim
tail -3 .claude/hook-logs/settings-json-syntax-precommit/precommit.log   # 每次判定一行：allow / block
```

**移除**：

1. 先從 `.claude/settings.json` 移除 `git-ref-transaction-guard-install-hook.py` 的 SessionStart 註冊。不先移除的話，下一次 session 啟動會重裝。
2. 刪除 shim：`rm "$(git rev-parse --git-common-dir)/hooks/pre-commit"`
3. 若安裝時有串接使用者自訂的 hook，把它還原：`mv "$(git rev-parse --git-common-dir)/hooks/pre-commit.local" "$(git rev-parse --git-common-dir)/hooks/pre-commit"`

只想暫時略過單次 commit 時，用 `git commit --no-verify`。這會略過所有 pre-commit 檢查，包括串接的使用者 hook。

---

## 可觀察性模式

### Bash 日誌記錄

```bash
LOG_DIR="$CLAUDE_PROJECT_DIR/.claude/hook-logs"
LOG_FILE="$LOG_DIR/my-hook-$(date +%Y%m%d-%H%M%S).log"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Hook 執行開始" >> "$LOG_FILE"
echo "  Tool: $TOOL_NAME" >> "$LOG_FILE"
```

### 追蹤檔案管理

```bash
mkdir -p "$CLAUDE_PROJECT_DIR/.claude/hook-logs/my-hook-reports"
REPORT_FILE="$CLAUDE_PROJECT_DIR/.claude/hook-logs/my-hook-reports/report-$(date +%Y%m%d-%H%M%S).md"
```

---

## 錯誤處理

### 友善錯誤訊息範例

```bash
if [ ! -f "$FILE_PATH" ]; then
    cat >&2 << EOF
錯誤: 檔案不存在
檔案路徑: $FILE_PATH

修復建議:
1. 確認檔案路徑是否正確
2. 檢查檔案是否已刪除

詳細日誌: .claude/hook-logs/
EOF
    exit 2  # 阻塊錯誤
fi
```

### Exit Code 控制

```bash
exit 0  # 成功（stdout JSON 作為 additionalContext）
exit 2  # 阻止操作（Hook 要求 CLI 不執行該動作）
# exit 1 — 只表示「hook 本身失敗」：stdout 沒有合法的決策 JSON 時，runtime 記為
#           non-blocking error，stderr 寫進 transcript、不送模型（2026-11 實測）。
#           stdout 有合法的 deny JSON 時仍會擋下（見可見性對照表的附帶事實）
```

**Hook 錯誤處理原則**（失敗層次與負責層的完整表見 `.claude/references/hook-system-operations.md`〈輸出規範（stderr 與 exit code）〉）：

| 情境 | 正確做法 | 錯誤做法 |
|------|---------|---------|
| Hook 內部異常 | 拋出例外，由 `run_hook_safely` 寫日誌檔、stderr 摘要並回傳 exit 1 | 自行 `sys.exit(1)` 而不寫日誌 |
| ImportError（import 期失敗） | 不攔截，讓進程以非 0 結束，由 runtime 記錄、框架讀取端轉告模型 | `except ImportError: sys.exit(0)`（runtime 判為成功，不留任何紀錄） |
| 輸入解析失敗 | `return 0`（靜默跳過） | `sys.exit(1)` |
| `__main__` CLI 工具 | `sys.exit(1)` 是正確的 | 不適用 |

> **注意**：`__main__` 區塊是 CLI 測試入口，不經過 Hook 系統，exit 1 是正確的 CLI 語義。
> Hook 執行路徑中不以 `sys.exit(1)` 表達業務結果（提醒走 `additionalContext`，阻擋走 exit 2），exit 1 保留給 hook 本身失敗。

### 提醒與阻擋訊息標明依據的規則路徑

**慣例**：hook 的提醒訊息與阻擋訊息，凡是在執行某條規則，就在訊息內寫出該規則檔的完整路徑（從 `.claude/` 起算）與條款名稱。寫法：`依據：.claude/rules/core/tool-selection.md 規則 1`。同一路徑另寫進模組 docstring 的「對應規則」一行。

**Why**：規則條文改動後，執行它的 hook 訊息與判定可能隨之過期。hook 原始碼含規則檔路徑時，以該路徑字串搜尋 hook 原始碼即可找出受影響的 hook；不含路徑時，這個對照只能靠人記得。

**Consequence**：訊息不標路徑的 hook，規則改了也找不到它。讀者（模型或用戶）看到阻擋時也無法回到條文確認判定是否仍然成立。

**Action**：

| 情況 | 寫法 |
|------|------|
| 執行 `rules/`、`pm-rules/` 或某個 SKILL.md 的條文 | 訊息與 docstring 都寫完整路徑加條款名稱 |
| 依據只在 references、methodologies 或 error-pattern | 寫那份檔的完整路徑；error-pattern 編號可並列，但不取代路徑 |
| 沒有成文規則（純技術防護，例如環境檢查） | docstring 寫「無規則依據」與防護理由，訊息不必標路徑 |
| 一支 hook 執行多條規則 | 每種訊息各自標它依據的那一條，不在檔頭一次列全部 |

新寫的 hook 照此撰寫；既有 hook 的補標另以盤點表排序處理，不在修改無關功能時順手補。

---

## 輸出模板

### Hook 設計文件模板

```markdown
# Hook 名稱: [Hook 名稱]

## 基本資訊
- **Hook 類型**: PreToolUse / PostToolUse / Stop / 等
- **實作語言**: Python / Bash
- **版本**: v1.0

## 目的
[Hook 的業務目的和需求說明]

## 觸發時機
- **Hook 事件**: [事件類型]
- **Matcher**: [Matcher 模式]
- **觸發條件**: [觸發條件說明]

## 輸入格式
[JSON 輸入範例]

## 輸出格式
[JSON 輸出範例和決策說明]

## 實作方式
- **語言選擇原因**: [說明]
- **核心邏輯**: [邏輯說明]

## 測試方法
1. [測試步驟]

## 可觀察性
- **日誌位置**: `.claude/hook-logs/[hook-name]/`
```

### Incident Report 模板

```markdown
# Hook 問題報告

## 問題摘要
- **Hook 名稱**: [Hook 名稱]
- **問題類型**: [故障類型]
- **影響範圍**: [受影響的功能]

## 問題詳情
- **症狀**: [觀察到的問題]
- **錯誤訊息**: [完整錯誤訊息]

## 根本原因分析
- **根本原因**: [根源]

## 修復方案
- **修復方式**: [具體步驟]
- **測試方法**: [驗證修復]

## 預防建議
[如何避免再次發生]
```

---

## 最佳實踐原則

### 1. 單一職責原則
每個 Hook 專注一個明確目標，避免功能重疊。

### 2. 可觀察性優先
詳細記錄所有操作，提供完整的追蹤資訊。Python Hook 使用 hook_utils。

### 3. 單檔隔離原則
使用 UV 確保依賴獨立，提升可移植性。

### 4. 語意化命名原則
命名模式: `[action]-[object]-hook.py`

### 5. 修復模式原則
失敗時提供具體指引（修復步驟 + 日誌位置）。

### 6. 效能考量原則

| 複雜度 | Timeout |
|--------|---------|
| 簡單檢查 | 5-10 秒 |
| 中等複雜度 | 30-60 秒 |
| 複雜處理 | 2-5 分鐘 |

### 7. 向下相容原則

```bash
PROJECT_ROOT="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel 2>/dev/null)}"
```

### 8. 測試驅動原則
先設計測試案例，再實作 Hook 邏輯。

### 9. 跨平台編碼原則（UTF-8 強制）

Hook 不可依賴 locale codepage。Windows console 預設 cp950（Big5）/cp936（GBK），中文輸出與 subprocess 解碼會在該環境亂碼。每個 Hook 入口必須強制 UTF-8 I/O，subprocess 呼叫必須顯式指定 encoding。

UV 單檔範本（PEP 723 + UTF-8 強制）：

```python
#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Hook 描述。"""
import sys
import json
import subprocess


def ensure_utf8_io() -> None:
    """強制 stdin/stdout/stderr 使用 UTF-8（Python 3.11+ reconfigure）。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    ensure_utf8_io()  # 必須在 read_json_from_stdin 之前

    payload = json.load(sys.stdin)

    # subprocess 呼叫強制 utf-8 + errors='replace'
    result = subprocess.run(
        ["git", "log", "-1"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
```

關鍵點：

| 項目 | 必要做法 |
|------|---------|
| stdin/stdout/stderr | 入口呼叫 `ensure_utf8_io()`（reconfigure 三 stream） |
| subprocess.run / Popen | 顯式 `encoding="utf-8", errors="replace"` |
| 檔案讀寫 | `open(..., encoding="utf-8")` 或 `Path.read_text(encoding="utf-8")` |
| 路徑分隔符 | settings.json 中的 hook command 用 forward slash（`/`） |

完整跨平台部署規範（含 shebang / CRLF / Windows 安裝）見 `.claude/methodologies/hook-system-methodology.md`「跨平台部署規範」章節。

---

## deny 輸出失敗語意

守衛的失效方向必須在設計期決定：「決定擋下、但輸出 deny 的動作失敗」不得退化為放行。以 PreToolUse 為例，擋下的條件是 stdout 含合法的 deny JSON（結束碼 1 時同樣生效），或 exit 2。輸出失敗（stdout 關閉、BrokenPipe、編碼錯誤）時 stdout 沒有合法 JSON，例外由 `run_hook_safely`（預設 `fail_closed=False`）接住並回 exit 1；沒有合法 JSON 的 exit 1 屬非阻擋錯誤，結果仍是放行。

### 必載項目

| 項目 | 要求 | Why / Consequence |
|------|------|------------------|
| fail_closed 只用於不可逆守衛 | `run_hook_safely(..., fail_closed=True)` 僅限放行後無法復原的守衛（如破壞性操作、不可逆寫入）；其餘維持預設 `fail_closed=False`。「能用 git 回復、只是移動成本高」不算不可逆。例外：放行的變更會落在多個 session 共用的主 checkout，寫錯分支的修改可能被其他 session 的提交吸入，回復要跨 session 追查，視同不可逆（例：保護分支上的直接編輯）。經 hook-dispatcher 分派、或對每個命令／每次寫檔都執行的 hook，新增或變更失敗語意時不整支宣告 fail_closed：先確認高風險情境成立（例如確定是 push 命令、確定是隔離代理人的檔案寫入），只在該分支內判定失敗時 exit 2；既有整支宣告者另行逐支評估 | fail_closed 讓 hook 自身 crash 也擋下操作；整支宣告時模組層故障會擋下全部命令或寫入，而不只高風險情境；濫用會使任何 hook bug 變成全域卡死，用戶學會繞過守衛。只看「搬移麻煩」就宣告不可逆，會讓 fail_closed 的範圍隨各守衛作者的主觀判斷擴大 |
| 宣告 fail_closed 時同步 fallback 清單 | 經 `hook-dispatcher.py` 分派的 hook 新增或移除 `fail_closed=True` 時，同一個 commit 同步 `FALLBACK_FAIL_CLOSED_GUARDS` 對應群組，並在本機提交前執行 `tests/test_hook_dispatcher_fail_closed.py` | 該清單刻意不依賴 registry（registry 讀不到時才用），只能手動維護；漏同步由漂移測試擋下，但若只跑 hook 自己的測試檔，要到合併閘門跑全套件才發現，多耗一輪閘門 |
| deny 輸出失敗由 `emit_hook_output` 兜底 | 輸出 deny 一律走 `lib` 的 `emit_hook_output`：deny 輸出失敗時寫 stderr 後 `SystemExit(2)`；allow 輸出失敗原樣 re-raise。無法改用它的守衛（直接 print、自組輸出）須自行兜底：包住輸出動作，失敗時寫 stderr 並 `sys.exit(2)` | 直接 `print(json.dumps(deny))` 輸出失敗時，例外被 fail-open 路徑吞掉，守衛無聲放行 |
| 自帶 except-all 的守衛不得吞 SystemExit | `except Exception` 不攔 SystemExit，但 `except BaseException` / 裸 `except:` 會；必須攔時先 `except SystemExit: raise` | 吞掉兜底拋出的 SystemExit(2) 使兜底失效，回到放行 |

測試範例：`.claude/hooks/tests/test_deny_output_failure_exit2.py`。

### 新守衛撰寫檢查項：deny 輸出失敗測試

- [ ] **E1 對照**：同一組 fixture 下各模擬一次「deny 輸出失敗」與「allow 輸出失敗」，斷言結果不同（deny 失敗為 exit 2 且 stderr 有訊息；allow 失敗為原例外 re-raise，不得 exit 2）。只測 deny 單邊時，兜底退化為對所有輸出失敗一律 exit 2 仍全綠
- [ ] **E2 正向對照輸入**：測試必含一個已知該被擋下的輸入，注入輸出失敗（如 stdout 換成 write 時拋 `BrokenPipeError` 的物件），斷言 exit code 為 2。只餵正常輸入的測試分辨不出兜底在工作還是已死
- [ ] 自帶 except-all 的守衛：含一個讓兜底拋 SystemExit 的輸入，斷言 SystemExit 穿出 except-all。否則 except-all 吞掉 SystemExit 時，測試照樣全綠

---

## 靜態解析命令的守衛：parser differential 的處置判準

以靜態解析 Bash 命令文字做判定的守衛（例如寫入邊界守衛），與 shell 的實際語意之間必然存在差異（parser differential）：變數、展開、子殼、複合命令、直譯器內嵌程式碼，每補一層解析，就會出現下一層可構造的繞過。審查若逐一回報這類差異，守衛的修補沒有終點。判準如下，依序套用。

### 處置順序

1. **先確認守衛的定位**：防誤用層（攔下代理人或主線程在一般工作中誤用寫法，例如被規則禁止但順手用 Bash 改檔）或對抗層（防止有意規避的一方）。靜態解析命令文字的守衛只能是防誤用層；對抗層需要在執行層（檔案系統權限、沙箱）實作，不在本判準範圍。
2. **防誤用層，且繞過寫法是代理人或主線程實際用過的**（判定日誌、票面或審查回報有實例），**或是該語言的常見慣用寫法**（不需堆疊不自然結構即可自然寫出，例如 python 的 `from sys import argv`、負索引）：補偵測。被擋後換寫法重試的實例優先處理。「尚無實例紀錄」本身不構成記為殘留風險的理由。
3. **只有刻意構造才會觸發的繞過**（無實際使用紀錄，需要在同一命令中堆疊不自然的結構才能成立）：記為殘留風險，寫入守衛的殘留風險分類，以判定日誌事後稽核，不另開修正票。登記時逐項寫明該失效會出現在判定日誌的哪一欄，並核對該欄確實會記到：守衛自知無法判定的情況（值無法展開、路徑在範圍外）記在跳過原因欄；守衛誤判後靜默得出結論的情況（解析錯判，例如把不必然執行的賦值當成必然執行）不會出現在跳過原因欄，只能從命令文字欄回查。只寫「以判定日誌稽核」而不指明欄位，稽核者會到錯的欄位找而找不到案例。本步驟只適用守衛原本就擋不到的既有差異；某次修改使守衛原本擋得到的寫法改為放行（本次修改自己引入的回歸），不論是否需刻意構造，一律在同一張票修回，不記為殘留風險。判別方式：以修改前的版本執行同一輸入，若修改前擋、修改後放，即屬回歸。比對時必須附一筆兩版都應擋下的基準輸入（例如以字面路徑直接重導向寫入受限目錄）；基準輸入在任一版被放行，代表該版未正確載入（例如舊版副本放在別處而找不到相依模組，例外路徑一律放行），整輪比對作廢。比對工具失效時的輸出（全部放行）與「舊版確實放行」同形，沒有基準輸入就無從區分。回歸在合併閘門進行中才被發現時，可分兩輪處理：第一輪照常合併，同票補修後走第二輪；條件為第二輪合併前不 complete、票面先寫明「main 上有已知回歸、尚未補修」（中斷時接手者據此回報）、第二輪做不成就 revert 第一輪合併提交。

### 配套要求

| 項目 | 要求 | Why / Consequence |
|------|------|------------------|
| 判定日誌 | 放行與阻擋都記一行判定，含截斷命令、抽出目標、逐候選的跳過原因（範圍外、無法靜態解析） | 殘留風險的處置依賴事後稽核；放行時不記命令，無法分辨「沒偵測到目標」與「偵測到但無法解析」。跳過原因只涵蓋守衛自知無法判定的情況；守衛誤判後靜默得出結論的殘留（例如把不必然執行的賦值當成必然執行），只能從命令文字欄比對，登記殘留風險時要寫明以哪一欄稽核 |
| 擴大解析範圍時模擬生效條件 | 新增變數展開、賦值追蹤等解析能力時，同時處理賦值是否必然執行（子殼、管線、條件分支、複合命令）與綁定時點 | 只加展開不模擬生效條件，原本以固定值處理的變數會被不生效的賦值覆寫，產生修前沒有的繞過（回歸） |
| deny 訊息 | 寫明「不得改用其他 Bash 寫法重試同一寫入；Edit／Write 不可用時停手回報」 | 代理人被擋當下讀到的是 deny 訊息而非規則檔；只寫替代工具時，deny 會被讀成「換寫法」的訊號 |
| 收緊前反查 | 守衛判準收緊前，在框架文件（SKILL、references、pm-rules）grep 會被新判準擋下的例行範例，同票改為等效 CLI 或註明執行限制 | 守衛收緊後，依賴舊漏洞的文件範例會讓照文件操作的讀者撞上 deny |

### 命令意圖以 token 判定

判定「這個命令要做什麼」時，先切出命令 token，再比對子命令與參數位置。引號內與 heredoc 內文不參與意圖判定。使用下列既有函式，不自行寫 regex：

| 模組 | 函式 | 用途 |
|------|------|------|
| `.claude/lib/git_command_parse.py` | `parse_command_statements` | 把任意命令切成語句與 token |
| `.claude/lib/git_command_parse.py` | `find_git_invocations` | 找出指定子命令的 git 呼叫 |
| `.claude/lib/ticket_command_parse.py` | `has_complete_command` | 判定是否含完成類 ticket 命令 |

三者在命令無法解析時回傳 `None`。呼叫端自行決定放行或阻擋，不與「沒有找到」混為一談，也不退回對原文做 regex 比對。

以命令字串比對判定意圖的三個反例：

| 輸入 | 字串比對的誤判 |
|------|---------------|
| 引號內的說明文字提到 push 命令 | 守衛把參數值當成要執行的推送，誤擋 |
| `append-log` 的內文含 `complete` | 被當成完成命令，誤擋 |
| 迴圈中的票號後接 `.$i`（子票序號由變數展開） | 票號 regex 在 `.$` 前結束，比對到父票，判錯對象 |

---

## 常見陷阱

| 陷阱 | 問題 | 解決 |
|------|------|------|
| 直接 json.load(sys.stdin) | 無統一錯誤處理，重複 IMP-048 | `read_json_from_stdin(logger)` |
| 忽略 stdin JSON | 直接用環境變數 | `read_json_from_stdin(logger)` |
| 錯誤的決策欄位 | PreToolUse 用 `decision` | 用 `permissionDecision` |
| 不用官方環境變數 | 手動定位根目錄 | 用 `$CLAUDE_PROJECT_DIR` |
| 缺少可觀察性 | 無日誌 | hook_utils 或手動 log |
| Timeout 設定不當 | 預設不足/過長 | 依複雜度設定 |
| Windows console 中文亂碼 | 未呼叫 `ensure_utf8_io()`；subprocess 未指定 `encoding` | 入口強制 UTF-8；subprocess 帶 `encoding="utf-8", errors="replace"`（詳見原則 9） |

---

## 配置範例

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit",
        "hooks": [
          {
            "type": "command",
            "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/my-hook.py",
            "timeout": 60000
          }
        ]
      }
    ]
  }
}
```

---

**Last Updated**: 2026-12-25
**Version**: 〈Hook payload 欄位對照表〉補 GitHub MCP issue 寫入工具的 `tool_input` 欄位列，供 blog issue 寫入守衛讀取。
**Version**: 「錯誤處理」新增「提醒與阻擋訊息標明依據的規則路徑」小節：hook 執行某條規則時，訊息與 docstring 寫出規則檔完整路徑與條款名稱，使規則改動後能以路徑字串反查受影響的 hook；無成文規則者在 docstring 寫「無規則依據」；既有 hook 依盤點表排序補標，不在無關修改時順手補。
**Version**: 「deny 輸出失敗語意」的「fail_closed 只用於不可逆守衛」一列補判準邊界：能用 git 回復、只是移動成本高的不算不可逆；放行的變更落在多 session 共用主 checkout、可能被他 session 提交吸入而需跨 session 追查者，視同不可逆；經 dispatcher 分派或每次都執行的 hook 不整支宣告 fail_closed，改為確認高風險情境後只在該分支內判定失敗時阻擋（來源：具 DENY 能力 hook 的 fail-open 可逆性逐支盤點，主控裁定 2026-11-12）。
**Version**: 新增「靜態解析命令的守衛：parser differential 的處置判準」章節：先確認守衛定位（防誤用層或對抗層），防誤用層對實際用過的繞過補偵測、僅刻意構造才觸發者記為殘留風險並以判定日誌稽核；配套要求判定日誌、擴大解析時模擬賦值生效條件、deny 訊息禁止換寫法重試、收緊前反查文件範例（來源：用戶裁定，2026-10-20）。
**Version**: 「deny 輸出失敗語意」必載表補一列：經 hook-dispatcher 分派的 hook 增刪 `fail_closed=True` 時，同一 commit 同步 `FALLBACK_FAIL_CLOSED_GUARDS`，並於本機提交前執行 `tests/test_hook_dispatcher_fail_closed.py`（漏同步原本要到合併閘門才發現）；小節標題改為不寫死數量的「必載項目」。
**Version**: 新增「deny 輸出失敗語意」章節：fail_closed 僅限不可逆守衛、deny 輸出失敗由 emit_hook_output 兜底（無法改用者自行 exit 2）、自帶 except-all 不得吞 SystemExit；新守衛檢查項「deny 輸出失敗測試」含 E1 對照與 E2 正向對照輸入要求。
**Version**: 校正 Stop 8-block cap 段落的過期計數（Hook 改造附帶發現：文件記載 5 個 Stop hook，settings.json 實際已達 10 個）。以 settings.json 為準逐檔確認實際輸出後改寫：本專案註冊 10 個 Stop hook，其中僅 2 個（handoff-auto-resume-stop-hook、malformed-tool-call-detector-hook）具 block 能力，其餘 8 個皆不含 block 決策；最壞情況合計 2 blocks < 8，結論仍在安全範圍內。同步校正變更總覽表（14-23 行）與版本異動表（846-851 行）的對應計數，並調整 Action 段落區分「註冊總數」與「具 block 能力數」
**Version**: 修正「effort 感知範例」（327-352 行）與同檔設計鐵則（369-391 行）矛盾：舊範例示範 `if effort == "low": return 0` 無條件短路，與鐵則「事實判斷型 hook 核心 block 邏輯永不依 effort 短路」相悖，為三批次 12 個 hook 複製此缺陷之散播源；改寫範例為 effort 僅控制 audit log 詳細度，並前置交叉引用指向鐵則章節。
**Source**: basil-hook-architect.md v2.1.0 精簡外移；2026-05-14 同步 Claude Code v2.1.130-2.1.141 hook 系統能力（`args` exec 形式、`continueOnBlock`、`effort.level` payload、`$CLAUDE_EFFORT` / `$CLAUDE_CODE_SESSION_ID` env、`terminalSequence` 通知、MCP stdio `CLAUDE_PROJECT_DIR` 注入）；2026-05-21 同步 v2.1.142-2.1.145 新增能力（ANA 結論落地）：

| 版本範圍 | 新增章節 | 內容 |
|---------|---------|------|
| v2.1.139-145 | v2.1.139-145 變更總覽 | 8 項變更彙整索引表，快速定位各章節說明 |
| v2.1.139 | v2.1.139+ 終端存取限制 | stderr vs raw terminal fd 區別；規則 4 仍有效釋疑 |
| v2.1.143 | Stop → v2.1.143 Stop 8-block cap | Stop hook 最多 8 blocks；本專案 10 個註冊 Stop hook 中 2 個具 block 能力，安全評估 |
| v2.1.145 | v2.1.145 Stop/SubagentStop input 新欄位 | background_tasks / session_crons schema；弱依賴策略；參考實作 |

2026-06-11 新增「受眾評估 checklist（additionalContext / systemMessage 強制項）」章節：PC-V1-004 防護 B，輸出注入訊息的 hook 必評估 subagent 受眾適切性，PM-only 訊息加 `is_subagent_environment()` 早期跳過。
