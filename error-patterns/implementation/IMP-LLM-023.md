---
id: IMP-LLM-023
title: 守衛 hook 在模組層匯入附加功能的依賴，匯入失敗時連原有阻擋一起失效
category: implementation
status: active
created: 2026-12-24
severity: high
carrier: skill:multi-session-orchestration
related:
  - id: TEST-BAL-010
    kind: citation
  - id: PC-124
    kind: citation
  - id: IMP-069
    kind: citation
  - id: IMP-064
    kind: citation
  - id: IMP-LLM-008
    kind: citation
---

# IMP-LLM-023: 守衛 hook 在模組層匯入附加功能的依賴，匯入失敗時連原有阻擋一起失效

## 基本資訊

- **風險等級**: 高
- **來源版本**: 3.10.1

## 症狀

具阻擋能力的 PreToolUse hook 加入一項只供提示用的功能之後，原本該擋的操作在某些環境變成放行，畫面只多一段 traceback（`ModuleNotFoundError` 或 `ImportError`）。

正常環境下看不出異常：依賴完好時，改動前後的阻擋結果完全相同。

## 根因

新功能的套件在模組層匯入。匯入失敗時直譯器以結束碼 1 結束，而 PreToolUse 只有結束碼 2（或 stdout 的 deny 決定）會阻擋操作，所以整支守衛失效，不只是新功能失效。兩種阻擋寫法同樣中招：以 deny JSON 配結束碼 0 表達阻擋的守衛，匯入失敗時 JSON 根本不會輸出。

三層既有保護都管不到這一點：

| 保護 | 管不到的原因 |
|------|-------------|
| 新功能函式內的 fail-open 例外處理 | 匯入期失敗時函式還沒開始執行 |
| 入口包裝（如 `run_hook_safely` 的 `fail_closed=True`，hook 直接執行時） | 同上，入口函式尚未被呼叫 |
| 以替換函式模擬例外的單元測試 | 測試進程內匯入已經成功，模擬的是執行期例外，不是匯入失敗 |

## 實例

一支會擋派發的守衛為了多印一則提示，在檔頭匯入另一個套件的新模組。讓該套件以 5 種方式損壞後，同一個違規派發的結束碼全部由 2 變成 1。主要作者之外的兩份審查與一次獨立覆核分別發現此問題；同一變更以 324 組正常輸入做改前改後對照，完全看不出差異。

## 修法

附加功能的匯入與 `sys.path` 設定移進該功能自己的 try 內；匯入失敗時只少這項功能，寫 stderr 與檔案日誌，主判定照常執行。

主判定本身需要的依賴維持檔頭匯入：缺了它本來就無法判定，要讓失敗以非 0 結束並留下 runtime 紀錄。條文見 `.claude/references/hook-system-operations.md`〈輸出規範（stderr 與 exit code）〉。

## 防護

| 防護 | 做法 |
|------|------|
| 新增匯入時先問一句 | 具阻擋能力的 hook 新增模組層匯入時，問「它匯入失敗時，原有的阻擋還在嗎」 |
| 對照測試讓依賴真的無法匯入 | 以子行程實跑 hook，讓依賴實際匯入失敗（如在拋棄式副本把模組改名），斷言違規輸入仍被擋下（結束碼 2 或 deny 決定） |
| 改前改後對照含依賴損壞 | 對照組除正常輸入外，包含依賴損壞的情形；只比正常輸入分辨不出守衛是否還活著 |

盤點時的輸入類別見 `.claude/skills/multi-session-orchestration/references/behavior-change-checkpoints.md`〈6. 輸入類別盤點表〉的「依賴匯入失敗」列。

## 關聯

| 模式 | 差異 |
|------|------|
| PC-124、IMP-069 | 談依賴宣告缺漏（匯入為何失敗）；本則談匯入失敗後守衛的阻擋去向 |
| TEST-BAL-010 | 測試進程的依賴集合遮蔽隔離環境的缺失；本則的遮蔽來自以替換函式模擬例外 |
| IMP-064 | 函式內匯入遮蔽測試替換；把匯入移進函式時須一併檢查 |
| IMP-LLM-008 | 執行期的 fail-open 範圍過大翻成放行；本則發生在匯入期 |
