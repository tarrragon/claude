---
name: project-init
description: "Use this skill whenever the user needs to check or set up development environment, initialize project dependencies, install required tools, or verify system compatibility. Triggers include: environment initialization, setup environment, check environment, install tools, verify dependencies, environment status, platform setup, or any mention of /project-init."
argument-hint: "<subcommand>"
allowed-tools: Bash(project-init *), Read, Write, Edit
metadata:
  version: 1.7.2
---

# Project Init Tool v1.0

環境初始化工具 — 檢查和設定開發環境

---

## 執行方式

> **禁止直接執行 Python 檔案！** `project_init` 是 Python 套件，必須透過 `pyproject.toml` 定義的入口點執行。

### 全局安裝（推薦）

```bash
# 安裝 shim（SessionStart 會自動執行）
uv run --no-project .claude/scripts/install-skill-clis.py

# 之後在任何目錄執行
project-init check
project-init setup
```

### 本地執行

```bash
(cd .claude/skills/project-init && uv run project-init check)
```

---

## 子指令說明

### project-init --version

輸出版本號。

```bash
project-init --version
# 輸出: project-init 1.0.0
```

### project-init check

掃描環境狀態（唯讀檢查，不修改任何東西）。

檢查項目：
- **OS** — 作業系統和版本
- **Python** — Python 版本（需 3.14+）
- **UV** — UV 套件管理工具
- **ripgrep** — 文字搜尋工具（可選）
- **Hook 系統** — Hook 編譯狀態和 PEP 723 支援
- **自製套件** — 掃描 `.claude/skills/*/pyproject.toml` 並檢查安裝狀態

```bash
project-init check
```

**輸出範例**：

```
============================================================
project-init check — 環境狀態報告
============================================================

[OS]
  macOS 14.6

[Python]
  版本: 3.14.13
  路徑: /opt/homebrew/bin/python3

[UV]
  版本: 0.4.5
  路徑: /opt/homebrew/bin/uv

[ripgrep]
  版本: 14.1.0
  路徑: /opt/homebrew/bin/rg

[Hook 系統]
  Hook 數量: 15
  編譯狀態: 全部通過
  PEP 723: [OK]

[自製套件]
  ticket (1.0.0) [OK]
  project-init (1.0.0) [OK]

============================================================
總結: 6/6 項目正常
============================================================
```

### project-init gitignore-entries

逐行印出專案 `.gitignore` 的必要條目（唯讀）。條目與 SessionStart gitignore 檢查同源：manifest 的必要條目（含 `coverage/`）加上票庫 lock 項。

```bash
project-init gitignore-entries
```

結束碼：0 = 條目完整；非 0 = 無法取得完整清單，stderr 說明原因。manifest 載入失敗（舊版框架）時不印清單；只缺 lock 模組時印出 manifest 條目，stderr 註明 lock 項無法判定。

### project-init setup

完整安裝/更新環境（檢查並執行必要的操作）。

步驟：
1. 執行 check（掃描環境狀態）
2. 處理缺失的必要工具（Python、UV）並輸出安裝指令
3. 更新自製套件（如有新版本）

```bash
project-init setup
```

**輸出範例**：

```
============================================================
project-init setup — 環境設定
============================================================

[1/3] 檢查環境狀態...
[環境檢查輸出...]

[2/3] 處理缺失和過時工具...
  [無需處理]

[3/3] 更新自製套件...
  ticket (1.0.0) [OK]
  project-init (1.0.0) [OK]

============================================================
設定完成: 0 項已自動修復，0 項需手動處理
============================================================
```

---

## 安裝和更新

### 首次安裝

```bash
uv run --no-project .claude/scripts/install-skill-clis.py
```

### 更新（程式碼修改後）

不需重裝：shim 每次執行都以當前專案原始碼運行，修改即時生效。

### 驗證安裝

```bash
project-init --version
# 輸出: project-init 1.0.0
```

---

## 常見使用情境

### 建立或接手專案：確認執行方式

專案若以工具管理語言或工具鏈版本（例：`.fvmrc`、`uv.lock`、`.nvmrc`、`.tool-versions`、`composer.lock`），先確認實際的執行寫法，再寫進 CLAUDE.md §1 的「執行方式」列。

- **怎麼確認**：用該寫法跑一次版本查詢，例如 `fvm flutter --version`、`uv run python --version`，版本與釘選值一致才算確認。
- **為什麼**：直接呼叫 PATH 上的指令，會落在本機的全域版本。代理人跑出的測試、分析結果與生成檔，就不是釘選版的結果。差異會被提交進主幹，各線合併前都得手動還原。合併閘門若有經過工具執行，閘門本身仍然有效，但代理人在本機的結果不可信。
- **寫進 CLAUDE.md 的理由**：代理人會載入 CLAUDE.md，寫在那裡的規定才會送達每一個執行者。
- **識別檔與寫法對照**：見 `.claude/templates/CLAUDE-template.md` §1 的提示。

### 新開發者加入

```bash
# 檢查環境
project-init check

# 如有缺失工具，執行設定
project-init setup
```

### 更新依賴或 Hook

```bash
# project-init 為 shim，改原始碼即時生效；shim 損壞時重裝
uv run --no-project .claude/scripts/install-skill-clis.py

# 重新檢查環境
project-init check
```

### 驗證 Hook 系統

```bash
# check 包含 Hook 編譯狀態驗證
project-init check

# 查看 Hook 系統部分的結果
```

---

## 依賴項

project-init 僅依賴 Python 標準函式庫：

- `argparse` — CLI 參數解析
- `dataclasses` — 資料結構
- `pathlib` — 路徑操作
- `subprocess` — 執行外部命令
- `json` — JSON 序列化

無額外的第三方依賴。

---

## 參考文件

- `references/platform-install-guide.md` - 各平台詳細安裝指南
- `references/remediation-guides.md` - 各種例外情境的預建修復引導

---

## 故障排除

### 執行出現 ModuleNotFoundError

確認使用正確的執行方式：

```bash
# 正確 — 使用全局 CLI
project-init check

# 正確 — 在目錄下使用 uv run
cd .claude/skills/project-init && uv run project-init check

# 錯誤 — 直接執行 Python 檔案
uv run --no-project .claude/skills/project-init/project_init/scripts/main.py
```

### project-init 找不到

確認已安裝：

```bash
# 檢查是否已安裝
which project-init

# 如未安裝，執行 shim 安裝
uv run --no-project .claude/scripts/install-skill-clis.py
```

### 環境檢查失敗

查看 check 指令的完整輸出，識別 `[MISSING]` 或 `[ERROR]` 的項目，依指示操作。

---

## 後續流程銜接

環境初始化完成後，依專案狀態選擇下一步：

| 場景 | 下一步 | 說明 |
|------|--------|------|
| 全新專案 | `/doc-flow init` | 初始化文件系統（worklog、todolist、CHANGELOG） |
| 既有專案重啟 | doc skill 的 legacy-code-workflow（若已安裝） | 六步驟既有專案評估流程（健康檢查 → Ticket 建立）；未安裝 doc skill 時，仍可依「健康檢查 → 逐步建 Ticket」的概念自行執行，只是不會有現成的六步驟流程可依循 |
| 已有文件系統 | `/ticket` | 直接查看待辦任務或建立新 Ticket |

---

## 修改 source 後無需重新安裝（shim 化）

> **重要**：本 skill 已改用 cwd-resolving shim，不走 `uv tool install`。shim 每次執行都 `uv run --directory .claude/skills/project-init` 當前專案源碼，修改 source 後改動即時生效，無 stale installed 問題。

**檢查 / 安裝指令**（SessionStart 會自動執行安裝）：

```bash
uv run --no-project .claude/scripts/install-skill-clis.py          # 安裝 / 更新 shim
uv run --no-project .claude/scripts/install-skill-clis.py --check  # 檢查是否已 shim 化（exit 0/1）
```

---

版本紀錄在同目錄的 `CHANGELOG.md`。
