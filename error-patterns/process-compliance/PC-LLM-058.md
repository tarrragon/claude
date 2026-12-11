---
id: PC-LLM-058
title: 背景任務以 `; echo rc=$?` 收尾時，任務通知的結束碼是 echo 的，掩蓋被包裝命令的失敗
category: process-compliance
severity: medium
status: active
related: [IMP-APP-004, IMP-009]
created: 2026-12-10
---

# PC-LLM-058: 背景任務以 `; echo rc=$?` 收尾時，任務通知的結束碼是 echo 的，掩蓋被包裝命令的失敗

## 基本資訊

| 項目 | 值 |
|------|-----|
| 分類 | process-compliance |
| 來源版本 | 3.9.0 |
| 風險等級 | 中 |
| 首次觀察 | 3.5.0 執行期（背景合併閘門） |

## 症狀

`run_in_background` 的命令寫成 `cmd > log 2>&1; echo rc=$?`，意圖是把結束碼留在日誌。被包裝的 `cmd` 失敗，任務完成通知卻寫 `completed (exit code 0)`。只看通知會把失敗讀成成功，接著照「已完成」的前提結案或推進下一步。

**識別特徵**：

- 背景命令以 `; echo ...` 或 `; echo rc=$?` 收尾，通知顯示 exit code 0，但日誌內有「中止」「失敗」「衝突」字樣
- 同一寫法在多條線的背景合併、推送、遷移中重複使用，沒有一次通知會顯示失敗

**實證**：3.5.0 執行期一條線把合併閘門送背景，第一次因 CHANGELOG 衝突中止，通知顯示 exit 0，靠讀日誌的「中止」行才發現。

## 根因

harness 的任務通知取整段命令的結束碼，而 shell 以最後執行的命令決定結束碼。`;` 把 `echo` 接在 `cmd` 之後，`echo` 成功就是 0，`cmd` 的失敗只存在於 `echo` 印出的 `rc=` 文字裡。通知的結束碼欄位與日誌內容各自說了一個版本，且通知是先被讀到的那一個。

與 IMP-APP-004〈變體：背景任務的完成通知〉同族：該節是 `| tail` 管線末端取代命令序列結束碼，本例是 `; echo` 命令序列末端取代。症狀相同，機制不同；兩者共同點是通知的結束碼取自最後一個命令。

## 最小重現

macOS bash 實測，2026-12-10（`bash -c` 的外層結束碼即通知所見的結束碼）：

```bash
# 包裝寫法：被包裝命令失敗（結束碼 3），echo 印出 rc=3，外層結束碼 0
bash -c 'sh -c "exit 3" > "$f" 2>&1; echo rc=$?'; echo "outer=$?"
# 輸出：outer=0

# 正確寫法：保留結束碼並轉出
bash -c 'sh -c "exit 3" > "$f" 2>&1; rc=$?; echo rc=$rc >> "$f"; exit $rc'; echo "outer=$?"
# 輸出：outer=3，且日誌末行為 rc=3
```

（`f` 為任一日誌路徑。）

## 正確寫法對照

| 目的 | 錯誤寫法 | 正確寫法 |
|------|---------|---------|
| 結束碼留在日誌且通知同步失敗 | `cmd > log 2>&1; echo rc=$?` | `cmd > log 2>&1; rc=$?; echo rc=$rc >> log; exit $rc` |
| 只需通知反映成敗 | `cmd > log 2>&1; echo done` | `cmd > log 2>&1`（不接任何收尾命令，結束碼即 cmd 的） |

## 防護

- 背景命令以 `; echo` 收尾時，保存 `rc=$?` 後以 `exit $rc` 結束，使通知與日誌同值。
- 已用錯誤寫法送出的任務，通知的 exit code 不作判定依據：讀日誌末段的結果行，並以世界平面的固定值確認副作用（例如 `git merge-base --is-ancestor <分支 commit> main` 的二元結果），與 IMP-APP-004 同一處置。
- 判斷成敗的規則在 `.claude/references/bash-tool-usage-details.md` 規則二詳細〈背景命令收尾的 `; echo rc=$?` 掩蓋結束碼〉。

## Hook 與規則二速查評估結論

- 規則二速查（`rules/core/bash-tool-usage-rules.md`）：不加句。理由：auto-load 預算原則只收每回合都需遵守的行為禁令，本條屬背景命令專用情境；規則二既有「判成敗讀 exit code」條款（統一檢查清單寫入類 CLI 項）已覆蓋判讀原則，細節放 details 即可。
- hook 提示：可行但屬新增偵測面（PreToolUse 偵測 `run_in_background:true` 且命令含 `; echo` 收尾），超出本票 where.files，另建 3.10.0 票評估。

## 相關

- IMP-APP-004（`| tail` 管線末端變體）、IMP-009（背景任務輸出機制）
- `.claude/references/bash-tool-usage-details.md` 規則二詳細〈長時間、背景或有副作用的命令不接 `| head`（SIGPIPE 最小重現）〉
