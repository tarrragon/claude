# Error Patterns 錯誤模式歸檔系統

## 系統目的

Error Patterns 是五重文件系統的核心組件之一，用於：
- 記錄開發過程中發現的錯誤模式
- 傳承經驗，避免重複犯錯
- 建立可查詢的錯誤知識庫

## 與 Claude Code 原生 Memory 系統的關係（排除，非互補）

Claude Code 內建原生的 memory 系統（`~/.claude/projects/{project}/memory/`）。**本框架排除該系統作為知識記錄目的地**，改以 `.claude/error-patterns/` 承接其原本要處理的「值得跨 session 保存的判斷」。排除理由是以下結構性差異：

| 面向 | Claude Code 原生 Memory | Error Patterns 系統 |
|------|-----------------|-------------------|
| **儲存位置** | 使用者 home 目錄的專案層級儲存（`~/.claude/projects/<project>/memory/`） | 專案目錄（`.claude/error-patterns/`） |
| **版本控制** | 不納入 git，不隨 `.claude/` sync 到其他專案 | 納入 git，隨專案版本管理，可隨 `.claude/` sync 跨專案複用 |
| **共享範圍** | 單一專案本機，個人可見 | 團隊共享，所有協作者可見，可跨專案複用 |
| **查詢方式** | 系統自動載入相關記憶 | `/error-pattern query` 主動查詢 |

**排除說明**：memory 不納入 git、不隨 `.claude/` sync 到其他專案，與「經驗須跨專案複用」的框架目標根本衝突——寫在 memory 的跨專案原則會在其他專案消失，導致同樣的問題被重複踩雷。因此本框架的知識記錄一律遵循**捕獲時分流判準**：框架相關內容（替換專案名稱與檔案路徑後仍成立）進 `.claude/error-patterns/` 或 `.claude/rules/`、`.claude/methodologies/`、`.claude/references/`；專案相關內容（僅本專案成立）進 `docs/` 或 `CLAUDE.md`；兩者皆非則不記錄。**memory 不是任一分支的合法目的地**。完整判準見 `.claude/pm-rules/pm-quality-baseline.md` 規則 7（`.claude/skills/continuous-learning/SKILL.md` 為執行工具）。

---

## 目錄結構

```
.claude/error-patterns/
├── README.md              # 本文件
├── test/                  # 測試相關錯誤模式
├── documentation/         # 文件相關錯誤模式
├── architecture/          # 架構相關錯誤模式
├── implementation/        # 實作相關錯誤模式
├── code-quality/          # 程式碼品質相關錯誤模式
├── process-compliance/    # 流程合規相關錯誤模式
└── process/               # 流程相關錯誤模式（正向 idiom / 跨階段流程問題）
```

---

## 命名規範

**格式**: `{CATEGORY}-{NNN}-{short-description}.md`

| 分類 | 前綴 | 說明 |
|------|------|------|
| 測試 | TEST | 測試設計、執行相關 |
| 文件 | DOC | 文件格式、規範相關 |
| 架構 | ARCH | 架構設計相關 |
| 實作 | IMP | 程式碼實作相關 |
| 程式碼品質 | CQ | 程式碼品質、設計模式相關 |
| 流程合規 | PC | 流程合規相關 |
| 流程 | PROC | 跨階段流程問題（非流程合規類） |

**範例**:
- `TEST-001-wrong-wait-mechanism.md`
- `DOC-001-emoji-in-handover-docs.md`
- `ARCH-001-circular-dependency.md`

### 專案中綴（新增 pattern 一律使用）

**格式**: `{CATEGORY}-{PROJ}-{NNN}-{short-description}.md`，例如 `PC-BAL-064-…`、`IMP-V1-005-…`。

| 編號形式 | 何時使用 | 說明 |
|---------|---------|------|
| `{CATEGORY}-{NNN}`（flat 號） | 不再新增 | 既有 flat 號是凍結的共享知識，保留原號，不重編 |
| `{CATEGORY}-{PROJ}-{NNN}`（中綴號） | 所有新增的 pattern | `{PROJ}` 是發現該 pattern 的專案代號；各專案在自己的命名空間內遞增，不會互相撞號 |

- **怎麼知道自己的 `{PROJ}`**：取 repo 根目錄名稱，對照 `_project-registry.yaml` 的 `dir` 欄位，得到 `code`。新專案第一次新增 pattern 之前，要先在註冊表登記代號。
- **中綴表示來源，不表示適用範圍**：`PC-BAL-064` 是 BAL 專案發現的教訓，不代表只適用於 BAL。內容只在單一專案成立的話，不該寫進本目錄，請依捕獲時分流判準寫到該專案的 `docs/`。
- **實際配號**：用 `/error-pattern add`，由 allocator 依註冊表產生編號，不要手動挑號。

完整規則（凍結 flat base、legacy 重號、升格機制）見 `.claude/methodologies/error-pattern-numbering-methodology.md`；專案代號的唯一權威來源是 `.claude/error-patterns/_project-registry.yaml`。

---

## 文件格式

每個錯誤模式文件必須包含以下章節：

```markdown
# [Pattern ID]: [簡短標題]

## 基本資訊

- **Pattern ID**: {CATEGORY}-{NNN}
- **分類**: {分類名稱}
- **來源版本**: {發現時的版本}
- **發現日期**: YYYY-MM-DD
- **風險等級**: 高/中/低

## 問題描述

### 症狀
[描述問題的外在表現]

### 根本原因 (5 Why 分析)
1. Why 1: ...
2. Why 2: ...
3. Why 3: ...
4. Why 4: ...
5. Why 5: (根本原因)

## 解決方案

### 正確做法
[描述正確的實作方式]

### 錯誤做法 (避免)
[描述應該避免的做法]

## 抽象層級分析（必填）

> **目的**：防止讀者把實作層 / 工具層 / 協作層素材跨層誤推至認知層 / 架構層論述（PC-111 R5）。撰寫者必須顯性標記症狀與根因所在層級，跨層提升必須說明支撐文件來源。

| 欄位 | 內容 | 範例 |
|------|------|------|
| 症狀層級 | 外在表現所在抽象層 | 工具層（subagent transcript 局部視角） |
| 根因層級 | 5 Why 終點所在抽象層 | 協作層（teammate 之間 state 不共享） |
| 跨層路徑 | 症狀層 → 根因層的層級差，若同層填「N/A；症狀與根因同層」 | 工具層 → 協作層（向上 1 層） |
| 防護層級 | 防護措施作用的抽象層（含支撐文件路徑） | 協作層；落地至 `.claude/skills/agent-team/SKILL.md` |
| 跨層警示 | 本 PC 素材若被引用，禁止跨層提升至哪些層級；若無填「無」 | 禁止提升至認知層（讀者可能誤推為「working memory 競爭」，無支撐文件） |

**層級分類參考**（細節見 `.claude/methodologies/pm-judgment-interference-map.md` 因子 1.4）：

- **實作層**：具體程式碼、git index、檔案系統、單一函式行為
- **工具層**：CLI / Hook / subagent transcript / runtime API
- **協作層**：多代理人協調、Ticket / Task 介面、shared state 設計
- **認知層**：working memory、注意力分配、判斷品質、心智模型
- **架構層**：系統邊界、模組依賴、資料流、契約

## 相關資源

- [相關文件連結]
- [參考案例]

## 標籤

`#標籤1` `#標籤2`
```

---

## 新增錯誤模式流程

1. **識別錯誤模式**: 在開發過程中發現重複或重要的錯誤
2. **確定分類**: 根據錯誤類型選擇適當的目錄
3. **分配編號**: 查看該分類下最大編號，加 1
4. **撰寫文件**: 使用標準格式撰寫
5. **更新索引**: 在 [INDEX.md](INDEX.md) 的「現有模式」章節新增條目

**並行新增與合併**：本目錄的 `.gitattributes` 只對索引檔 `INDEX.md` 設 `merge=union`（本 README 的散文走一般合併，衝突可見），兩條分支同期在同一分類各新增一列時，合併會保留兩列，不產生衝突。union 不分辨「各自追加」與「同一列改成不同內容」，後者會靜默留下兩行；SessionStart 的 `error-patterns-index-consistency-check-hook.py` 會以「README 列重複」回報，看到時手動刪去錯的那一列。union 只在讀得到工作區 attribute 的合併路徑生效（`worktree merge` 屬此類），在 bare repo 合併時照常衝突。

---

## 現有模式

索引表（各分類的 ID、標題、風險、來源版本）見 [INDEX.md](INDEX.md)。

---

## 查詢方法

**按分類查詢**:
```bash
ls .claude/error-patterns/test/
```

**全文搜尋**:
```bash
grep -r "關鍵字" .claude/error-patterns/
```

**按標籤查詢**:
```bash
grep -l "#測試" .claude/error-patterns/**/*.md
```

---

## 重要規範

1. **禁止使用 emoji**: 所有 error-patterns 文件禁止使用 emoji
2. **使用繁體中文**: 遵循專案語言規範
3. **完整填寫**: 不可省略任何必要章節
4. **及時更新**: 發現新模式應立即記錄

---

*建立日期: 2026-01-14*
*維護者: rosemary-project-manager*
