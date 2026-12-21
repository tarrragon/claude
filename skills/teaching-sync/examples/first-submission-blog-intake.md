---
title: blog session 收件規則：啟動時提示未處理 issue 數，寫成文章後 close
form: 需求
topic: claude-code
category: inbox
---

## 背景

各開發專案會把值得寫成文章的經驗，去掉專案細節後送到本 repo 的 issue（送件端在送出前做機械掃描與換名測試）。本 issue 是第一筆送件，內容是請 blog 端建立收件規則，讓之後的材料不會沉在 issue 清單裡。

送件端的材料格式：frontmatter 的 form／topic／category 會變成 `form:<值>`、`topic:<值>`、`category:<值>` 標籤；內文每條主張附身分（實測／讀碼推論／未驗證）、條件與重現位置；結尾有一行換名測試自檢句。

## 主張

### 主張 1：blog session 啟動時應提示未處理的材料數

- 身分：未驗證
- 條件：blog repo 的 SessionStart hook，以 gh issue list 查 open 且帶 form 標籤的 issue
- 重現：無（blog 端尚未實作，請 blog session 實作後回覆本 issue）

多台機器開發時，只有 issue 能讓每台機器的 blog session 看到同一份待寫清單；啟動時不提示，材料會被遺忘。

### 主張 2：材料寫成文章或記進模組 Backlog 後 close，並在 issue 留下落點

- 身分：未驗證
- 條件：blog 端既有規則「使用者沒要求寫文章時，材料記進承接主題資料夾的 Backlog」
- 重現：無（同上）

close 時留言寫明文章 URL 或 Backlog 位置，送件端才找得回材料的去向；與材料有出入時在 issue 留言回報差異，送件端會以自己記錄的 issue 號找回並更正。

## 換名測試

換名測試：本文只描述送件端與 blog 端之間的收件規則，不依賴任何來源專案，換掉專案名後內容不變。
