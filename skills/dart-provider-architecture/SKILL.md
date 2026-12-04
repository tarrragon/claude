---
name: dart-provider-architecture
description: "[DEPRECATED] 已合併至 code-quality skill 的 Flutter 狀態管理語言包。"
metadata:
  version: 2.1.0
---

# dart-provider-architecture（已廢棄）

| 項目 | 內容 |
|------|------|
| 狀態 | 已廢棄 |
| 合併日期 | 2026-12-04 |
| 合併目標 | `code-quality` skill：通用核心（必接線依賴與接線測試配對）與 Flutter 狀態管理語言包（Riverpod 專屬寫法） |
| 合併原因 | 必接線依賴要配 wiring test 的規則跨語言成立，Riverpod 寫法專屬 Flutter；語言包目錄規範要求兩者分開（見 `skill-design-guide` skill 的〈語言包目錄規範〉） |

原正文已逐字搬入 `code-quality` skill 的 Flutter 狀態管理語言包。本檔保留，原因是既有機制以檔案存在為前提，且刪除會讓仍引用舊名的文件變成死連結；引用者改指向新 skill 後，確認遷移目標穩定運作至少一個版本週期，再移除本目錄。

版本紀錄在同目錄的 `CHANGELOG.md`。
