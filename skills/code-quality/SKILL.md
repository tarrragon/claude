---
name: code-quality
description: "程式碼品質的通用核心：必接線依賴與接線測試配對；語言包涵蓋 Go、Python、Dart、Flutter。Use when 宣告未接線即拋錯的依賴注入點、審查接線測試。"
metadata:
  version: 1.3.0
---

# Code Quality

程式碼品質的通用核心：只寫跨語言成立的判準。語言專屬的落實寫法放在 `references/` 的語言包。通用規則清單見 `.claude/references/quality-common.md`，本 skill 不重複它。

## 必接線依賴與接線測試配對

**判準**：宣告一個「未接線即拋錯」的依賴注入點時，同一次變更必須同時存在兩個測試。

- **Why**：這類契約（未接線就失敗）只在有人執行該路徑時才會失敗。測試若全部自備替身，真實接線路徑零覆蓋，契約永不被演練，漏接要到實機啟動才暴露，而且所有依賴它的畫面一起失效。
- **Consequence**：全綠的測試套件不證明接線存在。替身教學寫得愈完整，真實接線路徑愈沒有測試的理由。
- **Action**：依下表補兩個測試。

| 測試 | 驗證的命題 | 做法 |
|------|-----------|------|
| 真實接線測試 | 契約可被真實實作滿足 | 用與應用程式進入點相同的實作型別接線，啟動真實的根元件，斷言啟動不拋錯。不得以替身頂替真實實作型別 |
| 未接線迴歸鎖 | 契約的失敗行為仍在 | 不接線直接取用該依賴，斷言它拋錯，防止契約被靜默改成回傳假實作 |

**觸發形態**：判準看語意，不看字面。任何「未接線即拋錯的注入點」都算，不論用拋出未實作例外、狀態例外、未初始化欄位或強制轉型失敗表達。

**邊界**：替身適用功能行為測試，不能取代真實接線測試。兩者驗證不同命題（行為正確與接線存在）。

**補強**：接線測試屬綠燈後補的防護型測試，須做一次故意破壞實測，確認拿掉接線時它會翻紅。做法見 `/tdd` skill 的 phase2 規則。

## 語言包

| 語言 | 檔名 | 何時讀 |
|------|------|--------|
| Go（命名、常數與字串集中管理、slog、錯誤處理、資源管理、可觀測性） | `references/go.md` | 寫或審查 Go 程式碼：命名、`constants.go` 與 `messages/`、slog 日誌、錯誤處理、goroutine 與 map 資源管理、可觀測性、Go 品質檢查清單 |
| Flutter（Notifier 模式、Widget 測試策略與常見陷阱、環境問題排除、安全檢查） | `references/flutter.md` | 寫或審查 Flutter 的 Notifier、Widget 測試（螢幕尺寸、l10n、ScreenUtil、overflow、Mock 策略）；排除 Flutter SDK、依賴、快取、iOS 與 Android 建置問題；審查 Flutter 與 Dart 特有的安全項目（安全儲存、憑證釘選、混淆、除錯資訊） |
| Flutter（Riverpod 狀態管理） | `references/flutter-state-management.md` | 寫或審查 Riverpod 的 Provider、Notifier、ViewModel、依賴注入接線與其測試 |
