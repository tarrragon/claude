# Go 語言包

本檔是 `code-quality` skill 的 Go 語言包，Go 品質規則的單一來源。通用核心在 `../SKILL.md`；跨語言通用規則清單見 `.claude/references/quality-common.md`。適用版本：Go 1.21+（使用 `log/slog` 標準庫）。

| 本檔章節 | 落實的核心條款 |
|---------|--------------|
| 全部章節 | Go 專屬寫法（核心不收，核心目前只收必接線依賴與接線測試配對）；跨語言通用規則見 `quality-common.md` |

溯源：以下正文由 Go 代理人定義的〈Go 1.21+ 語言規範〉與原 `quality-go.md` 逐節比對後合併，兩份分歧的取捨記在該次合併的票面 Solution。

## 1. 版本與標準庫

本專案使用 Go 1.21+，以下功能可直接使用：

| 功能 | 套件 | 說明 |
|------|------|------|
| 結構化日誌 | `log/slog` | 取代第三方 log 套件 |
| 泛型 | Go 1.18+ | 允許使用 |
| 聯合類型約束 | Go 1.18+ | 泛型約束 |

## 2. 命名慣例（Effective Go）

| 類型 | 規則 | 正確 | 錯誤 |
|------|------|------|------|
| 套件名稱 | 小寫單詞，不用下劃線 | `parser`, `watcher` | `jsonlParser`, `file_watcher` |
| 導出名稱 | MixedCaps，首字母大寫 | `SessionEvent`, `ParseLine` | `session_event`, `parse_line` |
| 未導出名稱 | mixedCaps，首字母小寫 | `sessionID`, `parseRawLine` | `session_id`, `parse_raw_line` |
| 方法 | 不加 Get 前綴 | `Owner()` | `GetOwner()` |
| 介面（單方法） | 方法名 + `-er` | `Reader`, `Parser` | `IReader`, `ParserInterface` |
| 接收者 | 1-2 字母縮寫 | `(p *Parser)` | `(this *Parser)`, `(self *Parser)` |
| 布林 | 以 Is/Has/Can 開頭 | `IsActive`, `HasSession` | `Active`, `SessionExists` |
| 錯誤變數 | `err` 或 `ErrXxx` | `ErrSessionNotFound` | `sessionNotFoundError` |

**禁止命名模式**：

- 下劃線分隔（除 `_test.go` 和常數塊中的 `_` 跳過）
- 冗餘包名重複（`bufio.BufioReader` → `bufio.Reader`）
- 縮寫（`usrMgr` → `userManager`）
- 模糊詞（`data`, `info`, `temp`）

## 3. 常數集中管理（強制）

程式碼中禁止硬編碼數值或字串。每個 package 必須有 `constants.go` 集中定義所有常數；跨 package 共用的放全域 `constants.go`。

```
server/
├── constants.go          # 全域常數（跨 package 共用）
├── parser/
│   ├── constants.go      # parser package 專用常數
│   └── parser.go
├── watcher/
│   ├── constants.go
│   └── watcher.go
└── messages/
    └── ...               # 見 §4
```

```go
// constants.go - 狀態枚舉（iota 模式）
type SessionStatus int

const (
    SessionStatusActive SessionStatus = iota
    SessionStatusIdle
    SessionStatusCompleted
)

func (s SessionStatus) String() string {
    switch s {
    case SessionStatusActive:
        return "active"
    case SessionStatusIdle:
        return "idle"
    case SessionStatusCompleted:
        return "completed"
    default:
        return "unknown"
    }
}

// 數值常數（具名，有說明）
const (
    DefaultPort            = 8765
    ActiveThresholdSeconds = 120   // 2 分鐘內有事件 = active
    MaxHistoryLines        = 1000  // 首次載入最大行數
    HeartbeatIntervalSecs  = 30    // WebSocket ping/pong 間隔
)

// 已知值集合（用於格式變動偵測）
var KnownEventTypes = map[string]bool{
    "user":      true,
    "assistant": true,
}
```

**禁止行為**：

| 禁止 | 正確做法 |
|------|---------|
| `port := 8765` | `port := DefaultPort` |
| `time.Sleep(30 * time.Second)` | `time.Sleep(HeartbeatIntervalSecs * time.Second)` |
| `if count > 1000` | `if count > MaxHistoryLines` |
| 直接比較字串 `"active"` | 使用 `SessionStatusActive.String()` |

## 4. 字串集中管理與多語系（強制）

程式碼中禁止硬編碼任何字串。所有字串統一在 `messages/` 目錄管理。

| 類型 | 放置位置 | 範例 |
|------|---------|------|
| log 訊息（開發者用，英文常數） | `messages/log_messages.go` | `LogNewSessionFile` |
| API 錯誤回應（Client 可見） | `messages/api_messages.go` + i18n | `ErrCodeSessionNotFound` |
| 設定提示訊息 | `messages/cli_messages.go` | `MsgUsagePort` |

```
server/messages/
├── log_messages.go    # 開發者 log 訊息常數（英文）
├── api_messages.go    # API 錯誤碼定義（多語系 key）
├── cli_messages.go    # CLI 提示訊息常數
└── i18n/              # 使用者可見文字（多語系）
    ├── en.json
    └── zh-TW.json
```

```go
// messages/log_messages.go
const (
    LogNewSessionFile  = "new session file detected"
    LogUnknownField    = "unknown JSONL field detected"
    LogParseError      = "JSON parse failed"
    LogClientConnected = "WebSocket client connected"
)

// messages/api_messages.go：傳給 Client 的錯誤碼，由 Client 側 i18n 本地化
const (
    ErrCodeSessionNotFound = "SESSION_NOT_FOUND"
    ErrCodeInternalError   = "INTERNAL_ERROR"
)
```

使用方式：

```go
// 正確：使用常數；錯誤回應使用 error code
logger.Info(messages.LogNewSessionFile, "filePath", filePath, "sessionID", sessionID)
return WSResponse{Error: messages.ErrCodeSessionNotFound}

// 錯誤：硬編碼字串
logger.Info("new session file detected", "path", filePath)
return WSResponse{Error: "session not found"}
```

Client 可見的錯誤使用錯誤碼，由 Client 側負責本地化顯示。

## 5. 結構化日誌（log/slog，強制）

```go
// 初始化（main.go）
logger := slog.New(slog.NewJSONHandler(os.Stderr, &slog.HandlerOptions{
    Level: slog.LevelDebug, // 從 config 讀取
}))

logger.Warn(messages.LogUnknownField,
    "layer", "jsonl_parser",
    "field", unknownKey,
    "sessionID", sessionID,
    "hint", messages.LogFormatChangeHint)

logger.Error(messages.LogParseError,
    "layer", "jsonl_parser",
    "sessionID", sessionID,
    "error", err)
```

必填欄位：每條 log 必須包含 `"layer"` 欄位，用於格式變動快速定位（UC-011）。

## 6. 錯誤處理（強制）

```go
// Sentinel error（可比較）
var ErrSessionNotFound = errors.New("session not found")

// 自訂錯誤類型（含上下文）
type ParseError struct {
    SessionID string
    Line      string
    Cause     error
}

func (e *ParseError) Error() string {
    return fmt.Sprintf("parse error in session %s: %v", e.SessionID, e.Cause)
}

func (e *ParseError) Unwrap() error { return e.Cause }

// 保留上下文
return fmt.Errorf("read session file %s: %w", filePath, err)

// 錯誤：丟棄上下文
return errors.New("read failed")
```

禁止 `_ = err` 丟棄錯誤：必須處理，或在註解說明忽略理由。

## 7. 函式設計規範

| 指標 | 理想值 | 上限 |
|------|-------|------|
| 函式行數 | 10-20 行 | 40 行 |
| 參數數量 | 1-3 個 | 4 個（超過考慮 option struct） |
| 回傳值 | 1-2 個 | 3 個（通常含 error） |
| 巢狀深度 | 1-2 層 | 3 層 |

Guard Clause 優先，提前回傳：

```go
func processLine(line string, sessionID string) (*SessionEvent, error) {
    if len(line) == 0 {
        return nil, nil
    }
    if !json.Valid([]byte(line)) {
        logger.Debug(messages.LogIncompleteJSON, "sessionID", sessionID)
        return nil, nil
    }
    // 主要邏輯
}
```

## 8. 執行方式與測試

所有 Go 指令必須在 `server/` 子目錄下執行，使用子 shell 避免 cd 污染；禁止直接 `cd server`。詳細規則見 `.claude/rules/core/bash-tool-usage-rules.md`。

```bash
(cd server && go build ./...)
(cd server && go vet ./...)
(cd server && go test ./...)          # 全量
(cd server && go test ./parser/...)   # 單一 package（推薦）
(cd server && go test -cover ./...)   # 覆蓋率
```

測試檔案命名：`xxx_test.go`，與被測試檔案同 package，或用 `xxx_test` package（黑盒測試）。

`go build` 產生的二進位檔必須在測試後清理（`rm -f` 或 `go build -o /dev/null`），不可提交到版本控制。

## 9. 實作步驟（Phase 3b 的 Go 特定部分）

通用 Phase 3b 流程見 `.claude/skills/tdd/references/phase3-implementation.md`〈Phase 3b：實作執行〉；本節只收 Go 特定步驟。

1. 開始實作前確認：需要的常數已在 `constants.go`；log 訊息已在 `messages/log_messages.go`；錯誤碼已在 `messages/api_messages.go`（缺的先補）。
2. 實作：從 `constants.go` 與 `messages/` 引用常數；所有 log 用 slog + 訊息常數 + `"layer"` 欄位；未知欄位或類型觸發 WARN（UC-011）；Guard Clause 優先。
3. 以搜尋驗證無硬編碼字串：

```bash
grep -rn '"[A-Z]' server/ --include="*.go" | grep -v "_test.go" | grep -v "constants.go" | grep -v "messages/"
```

## 10. 資源管理與狀態保護（長時間運行的即時服務）

即時監控類 Go 後端持續接收事件，實作時必須考慮資源生命週期。（來源：某次 70GB 記憶體洩漏事件；某次已完成 session 被新事件復活為 active 的事件。）

| 原則 | 說明 | 反面教材 |
|------|------|---------|
| Map/Slice 必須有上限或清理 | 持續增長的資料結構需設 maxSize 或定期 GC | session 事件無限累積 → 70GB |
| File Watcher 必須可關閉 | watcher goroutine 需有 context cancel 或 done channel | watcher 殘留無法回收 |
| 狀態機終態不可逆 | completed/closed 等終態不可被外部事件改回 active | 新 JSONL 事件復活已完成的 session |
| goroutine 必須可退出 | 所有 goroutine 必須監聽 context 或 done channel | goroutine 洩漏 |
| 大物件按需載入 | 對話內容等大物件不常駐記憶體，按需從磁碟讀取 | 全量載入所有 session 對話 |

實作時自問：這個 Map 會無限增長嗎？需要 eviction 策略嗎？這個 goroutine 什麼時候退出？這個狀態轉換是否合法，終態能被改回嗎？

## 11. 可觀測性要求（Go 後端）

通用可觀測性規則見 `.claude/references/observability-rules.md`；以下是 Go 特化要求。

| 項目 | 等級 | 要求 |
|------|------|------|
| 啟動日誌 | 強制 | 服務啟動時以 slog 輸出版本和監聽位址，便於確認服務正常運行 |
| 運行心跳 | 建議 | 長時間運行的服務每 `HeartbeatIntervalSecs` 輸出一次統計 |
| 異常告警 | 強制 | 錯誤處理經 slog 輸出（stderr），含 layer、操作、錯誤上下文 |

```go
// 啟動日誌
slog.Info(messages.LogServerStarting, "layer", "server", "version", Version, "port", DefaultPort)

// 心跳
slog.Info(messages.LogHeartbeat,
    "layer", "server",
    "active_sessions", len(sessions),
    "ws_connections", connCount,
)

// 異常告警：正確（含 layer、操作、錯誤上下文）
slog.Error(messages.LogParseError, "layer", "jsonl_parser", "sessionID", id, "error", err)

// 錯誤：只記錄錯誤訊息，缺少上下文
log.Println(err)
```

## 12. Go 品質檢查清單

通用清單見 `quality-common.md`〈檢查清單〉；以下為追加項。

- [ ] `go build ./...` 成功、`go vet ./...` 0 issues、`go test ./...` 100% 通過
- [ ] 命名符合 Effective Go（無蛇形、無 Get 前綴、接收者縮寫）
- [ ] 每個 package 有 `constants.go`，無硬編碼數值
- [ ] 所有字串集中在 `messages/` 目錄，無硬編碼字串
- [ ] 每條 log 使用 slog + 訊息常數 + `"layer"` 欄位
- [ ] 錯誤處理保留上下文，使用 sentinel error 或自訂類型，無 `_ = err`
- [ ] 函式長度 <= 40 行、巢狀深度 <= 3 層
- [ ] 所有 Go 指令透過子 shell 執行
- [ ] 長時間運行的資源有清理機制（§10）
- [ ] `main()` 啟動時輸出版本和監聽位址
- [ ] 每個 `if err != nil` 區塊有含 layer 的結構化 log
- [ ] WebSocket 連線建立/斷開有日誌；檔案監控事件（新增/變更/刪除）有 Debug log
