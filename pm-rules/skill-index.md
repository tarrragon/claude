# Skill 指令索引

> 完整 Skill 定義位於 `.claude/skills/` 目錄。

---

## 常用指令

| 指令 | 用途 |
|------|------|
| `/manager` | 主線程管理哲學（並行優先、非同步心態） |
| `/5w1h-decision` | 5W1H 決策格式 |
| `/pre-fix-eval` | 修復前評估（強制於錯誤發生時） |
| `/ticket` | 統一 Ticket 系統（create/track/handoff/resume/migrate/generate） |
| `/version-release` | 版本發布（check/update-docs/release） |
| `/tech-debt-capture` | 技術債務捕獲 |

## 開發輔助

| 指令 | 用途 |
|------|------|
| `/lsp-first` | LSP 優先開發策略 |
| `/cognitive-load` | 認知負擔評估 |
| `/decision-helper` | 決策樹助手 |
| `/tdd-phase1-split` | Phase 1 SOLID 拆分 |
| `/parallel-evaluation` | 並行評估決策（多視角掃描） |
| `/bulk-evaluate` | 子任務拆分與 Context 卸載 |
| `/design-decision-framework` | 多方案評估決策框架 |

## 品質與審查

| 指令 | 用途 |
|------|------|
| `/error-pattern` | 錯誤模式知識庫（query/add） |
| `/scope-confirmation` | 功能範圍確認 |
| `/dispatch-strategy-review` | 派發策略檢討 |
| `/multi-session-orchestration` | 多 session 分線協調（主控 PM 統籌同儕工作線） |
| `/dart-style-guardian` | Design System 規範執行 |
| `/test-effectiveness` | 測試有效性驗證（覆蓋是否真實、變異測試） |
| `/test-assertion-design` | 斷言設計判斷（flaky 與確定性）、非同步資源清理（含 Dart 語言包；原 dart-test-async-guardian 已併入） |
| `/system-misjudgment` | 依系統查 AI 常見誤判與檢查方法（除錯、實機驗證、否定結果當證據前） |

## 文件與流程

| 指令 | 用途 |
|------|------|
| `/doc-flow` | 五重文件系統管理 |
| `/project-analysis` | 接手或協作他人專案的分析工序（非本框架專案模式、外接資料夾、工作項表交付） |
| `/methodology-writing` | 方法論撰寫指南 |
| `/strategic-compact` | 策略性 Context 壓縮 |
| `/agent-team` | Agent Teams 協作派發 |
| `/continuous-learning` | 持續學習模式提取 |

## 架構與工具

| 指令 | 用途 |
|------|------|
| `/search-tools-guide` | 搜尋工具使用指南 |
| `/branch-worktree-guardian` | Git 分支和 Worktree 管理 |
| `/mermaid-ascii` | Mermaid 圖表 ASCII 渲染 |
| `/skill-design-guide` | Skill 建立指南 |

## 自動化指令

| 指令 | 用途 |
|------|------|
| `/sync-push` | 推送 .claude 配置到獨立 repo |
| `/sync-pull` | 從獨立 repo 拉取配置 |
| `/framework-update-adaptation` | sync-pull 之後的語意對齊（逐項分類 delta、各類建票、記錄上次適應版本） |
| `skill-sync push <name>` | 推送單一 skill 到 skill 發佈庫 |
| `skill-sync pull <name>` | 從 skill 發佈庫拉取單一 skill |

**兩支 push 工具的分別**（兩者都叫 push，目的地與前置條件不同，選錯會誤判為並行協調問題）：

| 工具 | 目的地 repo | 推送範圍 | 前置條件 |
|------|------------|---------|---------|
| `/sync-push`（`sync-claude-push.py`） | 框架 canonical（`claude.git`） | 整個 `.claude` 資料夾 | 全樹 commit-first：`.claude` 下所有變更（含 untracked 框架檔）必須先 commit，否則 abort |
| `skill-sync push <name>` | skill 發佈庫（`claude-skills.git`） | 單一 skill 目錄 | 無全樹前置；只檢查該 skill 自身內容 |

只需推送單一 skill 時用 `skill-sync push <name>`；需要同步整份 `.claude` 框架（規則、方法論、hook 等非 skill 內容）時才用 `/sync-push`。

---

## 完整 Skill 目錄

所有 Skill 定義位於 `.claude/skills/` 下的獨立子目錄，每個包含 `SKILL.md` 入口文件。

---

**Last Updated**: 2026-09-16
**Version**: 1.2.0 — 「文件與流程」新增 `/project-analysis`（接手或協作他人專案的分析工序）
**Version**: 1.1.0 — 新增「兩支 push 工具的分別」對照表（`/sync-push` 推框架 canonical、全樹 commit-first；`skill-sync push <name>` 推單一 skill 至發佈庫、無全樹前置），修正代理人誤選工具後誤判為並行協調問題
**Version**: 1.0.0
