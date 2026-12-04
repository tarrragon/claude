---
name: dart-test-async-guardian
description: "[DEPRECATED] 已合併至 test-assertion-design skill（核心判準 + Dart 語言包）。請改用 test-assertion-design。"
metadata:
  version: 1.1.0
---

# Test Async Guardian（已廢止）

| 項目 | 內容 |
|------|------|
| 狀態 | 已廢棄 |
| 合併日期 | 2026-12-04 |
| 合併目標 | `test-assertion-design` skill：核心判準 `references/async-resource-cleanup.md`、Dart 語言包 `references/dart.md`、掃描腳本 `scripts/async_resource_scanner.py`、PreToolUse hook `hooks/pre-test-scan.py` |
| 合併原因 | 非同步資源要清理是跨語言原則，tearDown 等寫法是 Dart 專屬；依 skill-design-guide〈語言包目錄規範〉拆為通用核心與語言包 |

保留此檔是因為既有機制以檔案存在為前提，且仍引用舊名的文件不會變成死連結。版本紀錄在同目錄的 `CHANGELOG.md`。
