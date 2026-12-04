# Common Violations and Fixes

> 何時讀：掃描器已回報違規、要查某一類違規的改法時（`SKILL.md`〈全程〉步 3）。本檔的 `UIColors`／`UISpacing`／`UIFontSizes`／`UIBorderRadius` 一律是示意類別名，實際類別名以 `.claude/project-integration/dart-style-guardian.json` 的 `tokens` 欄位為準（見 `SKILL.md`〈Project Calibration〉）。
>
> 同目錄：速查表在 `quick-reference-card.md`，顏色、間距、字級、i18n 的完整規範依序在 `color-system.md`、`spacing-system.md`、`typography-system.md`、`i18n-guidelines.md`。
>
> 溯源：自 `SKILL.md`〈Common Violations and Fixes〉搬移（v1.15.0，SKILL.md 超出 5k token 預算），六則違規內容逐字保留；原 `###` 標題各升一層為 `##`；Violation 5 中的「上方 Internationalization 節」改為指名 `SKILL.md`〈Internationalization (i18n)〉。

## Violation 1: Hardcoded Colors

```dart
// Violation
Container(color: Colors.blue)
Container(color: Color(0xFF2196F3))

// Fix
Container(color: UIColors.primary)
// 有亮暗主題時，從掛在主題上的語意 token 取（存取子名稱依專案而定）
Container(color: Theme.of(context).extension<UIColors>()!.primary)
```

## Violation 2: Hardcoded Spacing

```dart
// Violation
SizedBox(height: 16)
Padding(padding: EdgeInsets.all(8))

// Fix
SizedBox(height: UISpacing.md)
Padding(padding: EdgeInsets.all(UISpacing.xs))
```

## Violation 3: Hardcoded Font Size

```dart
// Violation
TextStyle(fontSize: 14)

// Fix
TextStyle(fontSize: UIFontSizes.bodyMedium)
```

## Violation 4: Hardcoded Border Radius

```dart
// Violation
BorderRadius.circular(8)

// Fix
BorderRadius.circular(UIBorderRadius.sm)
BorderRadius.zero // 直角設計
```

## Violation 5: Hardcoded Text

使用者可見文字直接寫在 widget 內，未取自 ARB。`style_checker.py scan` 以 `[i18n]` 標記回報這類違規；修正方式是把字串移入 ARB 檔並改以 localization 類別存取（存取語法見 `SKILL.md`〈Internationalization (i18n)〉）。

## Violation 6: ViewModel Hardcoded User Messages

**Scope**: `lib/presentation/**/viewmodel.dart`, `lib/presentation/**_viewmodel.dart`

**Detection Pattern**: String literals assigned to error/message state properties

ViewModel 不持有 `BuildContext`，不可呼叫 `context.l10n!`。錯誤狀態只存錯誤碼或例外物件，翻譯留給持有 context 的呈現層以 `ErrorHandler` 轉譯（分層規則呼應 `references/i18n-guidelines.md`〈Violation 2〉）。

```dart
// Violation - Hardcoded user messages in ViewModel
state = state.copyWith(errorMessage: 'Invalid file format');
state = state.copyWith(errorMessage: '網路連線失敗');
_errorMessage = 'Something went wrong';

// Fix - ViewModel 只存錯誤碼，不在此處翻譯
state = state.copyWith(errorCode: AppErrorCode.invalidFileFormat);

// Fix - 呈現層持有 context，在此處轉譯後才顯示
Text(ErrorHandler.getUserMessage(context, state.errorCode))
```

**Allowed Exceptions**:
- `e.toString()` for unknown system exceptions（僅供記錄，不對使用者顯示）

**Related**（Flutter 專案適用）: ViewModel 層使用者訊息規範見專案根目錄 `FLUTTER.md`（僅 Flutter 專案存在；非 Flutter 專案略過 Violation 6）
