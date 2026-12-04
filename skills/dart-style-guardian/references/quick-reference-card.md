# Quick Reference Card

> 何時讀：已知違規類別，只要查「寫死的值對應哪個 token」或響應式尾綴時。本檔的 `UIColors`／`UISpacing`／`UIFontSizes`／`UIBorderRadius` 一律是示意類別名，實際類別名以 `.claude/project-integration/dart-style-guardian.json` 的 `tokens` 欄位為準（見 `SKILL.md`〈Project Calibration〉）。
>
> 同目錄：各類違規的改法在 `common-violations.md`，顏色、間距、字級、i18n 的完整規範依序在 `color-system.md`、`spacing-system.md`、`typography-system.md`、`i18n-guidelines.md`。
>
> 溯源：自 `SKILL.md`〈Quick Reference Card〉搬移（v1.15.0，SKILL.md 超出 5k token 預算），表格內容逐字保留；原 `###` 標題各升一層為 `##`。

## Common Replacements

| Type | Hardcoded | Configuration |
|------|-----------|---------------|
| **Color** | `Colors.blue` | `UIColors.primary` |
| **Success** | `Colors.green` | `UIColors.success` |
| **Error** | `Colors.red` | `UIColors.error` |
| **Warning** | `Colors.orange` | `UIColors.warning` |
| **Spacing** | `16` | `UISpacing.md` |
| **Font** | `14` | `UIFontSizes.bodyMedium` |
| **Radius** | `8` | `UIBorderRadius.sm` |
| **Text** | `'My Library'` | `context.l10n!.libraryTitle` |

## Responsive Suffixes

| Suffix | Purpose | Example |
|--------|---------|---------|
| `.w` | Width scaling | `16.w` |
| `.h` | Height scaling | `16.h` |
| `.rsp` | Font scaling | `14.rsp` |
| `.r` | Radius scaling | `8.r` |
