# Flutter 語言包

本檔是 `code-quality` skill 的 Flutter 語言包。通用核心在 `../SKILL.md`；Riverpod 狀態管理在 `flutter-state-management.md`。本檔收 Flutter 實作與 Widget 測試的技術知識。

| 本檔章節 | 落實的核心條款 |
|---------|--------------|
| Flutter 技術知識庫 | Flutter 專屬寫法（核心不收）；Riverpod 接線配對見 `flutter-state-management.md` |
| 環境問題排除 | Flutter 專屬環境與建置排除指令（核心不收） |
| 安全檢查 | Flutter 與 Dart 特有的安全檢查項目（核心不收） |

溯源：〈Flutter 技術知識庫〉自 `parsley-flutter-developer` 代理人定義逐字搬入；〈環境問題排除〉自 `sumac-system-engineer`、〈安全檢查〉自 `clove-security-reviewer` 逐字搬入，各節開頭另註來源。

## Flutter 技術知識庫

### Riverpod 3.0 Notifier 模式

`Notifier<T>` 是 Riverpod 3.0 的標準 ViewModel 基底類別（`StateNotifier` 已移除）。

```dart
// Notifier 模式：依賴在 build() 中透過 ref.watch() 取得
class ExampleViewModel extends Notifier<ExampleState> {
  late final SomeRepository _repository;

  @override
  ExampleState build() {
    _repository = ref.watch(someRepositoryProvider);
    return ExampleState.initial();
  }

  void doSomething() {
    state = state.copyWith(isLoading: true);
  }
}

// Provider 定義使用 .new
final exampleViewModelProvider =
    NotifierProvider<ExampleViewModel, ExampleState>(ExampleViewModel.new);
```

**要點**：
- `build()` 回傳初始狀態，取代 `super(initialState)`
- `ref` 在 `build()` 中可用，用 `ref.watch()` 取得依賴
- Provider 工廠使用 `ClassName.new`，不需要手動建構

### Widget 測試技術知識

**螢幕尺寸處理**：Flutter 測試預設 800x600，複雜佈局容易 overflow。

```dart
testWidgets('複雜佈局測試', (tester) async {
  tester.view.physicalSize = const Size(1080, 1920);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);

  await tester.pumpWidget(const MyComplexWidget());
  expect(find.byType(MyComplexWidget), findsOneWidget);
});
```

**Mock 策略**：
- Domain 層使用 Mockito
- Repository 使用介面定義，測試時用 `ProviderScope.overrides` 注入 Mock

**編譯阻擋**：Flutter 編譯拉入整個 lib/，一個檔案的型別錯誤會阻擋所有測試。

### Widget 測試核心策略（PROP-006 四視角審查結論）

> **來源**：PROP-006 四視角審查（Consistency + Impact + linux + parsley）結論。該次 Widget 測試問題的根因是知識問題，不是基礎設施缺陷。

**第一原則：優先使用 `WidgetTestHelper.createFullTestApp()`**

此方法提供 real `AppLocalizations` delegates，直接避免 80%+ 的 Widget 測試失敗：
- 不需要 MockAppLocalizations（real delegates 已涵蓋所有 l10n key）
- 不需要手動配置 ScreenUtil（Helper 已初始化）
- 不需要手動加 Scaffold（Helper 已包裹）

```dart
// 標準模式：涵蓋 l10n + ScreenUtil + Scaffold
await tester.pumpWidget(
  WidgetTestHelper.createFullTestApp(const MyWidget()),
);
```

**只有在以下情況才需要自訂初始化**：
- 需要注入特定 Provider override（測試 ViewModel 互動）
- 需要自訂 Locale（多語言測試）
- 需要自訂螢幕尺寸（響應式佈局測試）

**禁止**：從零開始手動建構 `MaterialApp` + `ScreenUtilInit` + `ProviderScope`，除非有明確的技術理由。

### Widget 測試常見陷阱（實戰教訓）

> **來源**：某次 Legacy Code 驗證過程中，6 個 UC 的 Widget 測試反覆出現相同類型的問題。

#### 1. 元件類型斷言必須匹配實作

本專案有自訂元件封裝，測試斷言必須使用實際實作的類型：

```dart
// 錯誤：假設使用 Flutter 標準元件
expect(find.byType(AlertDialog), findsOneWidget);  // 實作用 Dialog
expect(find.byType(TextButton), findsOneWidget);    // 實作用 AppButton

// 正確：匹配專案實際實作
expect(find.byType(Dialog), findsOneWidget);
expect(find.byType(AppButton), findsOneWidget);
```

**規則**：寫測試前先確認實際 Widget 類型，不要假設使用 Flutter 標準元件。

#### 2. l10n 上下文配置

Widget 使用 l10n 時，測試的 `MaterialApp` 必須配置 localization：

```dart
await tester.pumpWidget(
  MaterialApp(
    localizationsDelegates: const [
      AppLocalizations.delegate,  // 必須加入
      GlobalMaterialLocalizations.delegate,
      GlobalWidgetsLocalizations.delegate,
    ],
    home: const MyWidget(),
  ),
);
```

**禁止**：用 `find.text('硬編碼中文')` 斷言 l10n 文字，因為文字隨語言變動。

#### 3. ScreenUtil 初始化

使用 ScreenUtil 的 Widget 測試必須用 Helper 初始化：

```dart
// 正確：使用 WidgetTestHelper
await tester.pumpWidget(
  WidgetTestHelper.createScreenUtilTestApp(child: const MyWidget()),
);

// 錯誤：直接 pumpWidget 會觸發 LateInitializationError
await tester.pumpWidget(const MaterialApp(home: MyWidget()));
```

#### 4. RenderFlex Overflow 處理

展開或動態內容容易觸發 overflow，用 `SingleChildScrollView` 包裹：

```dart
// 解決方案：在 Widget 實作中包裹可滾動容器
SingleChildScrollView(
  child: Column(children: [...]),
)
```

#### 5. 未實作功能的測試標記

```dart
// 正確：使用 skip 標記未實作功能
test('Platform system integration', skip: 'Platform system not yet implemented');

// 錯誤：使用 fail() 會導致測試失敗
test('Platform system integration', () {
  fail('Not implemented');  // 會計入失敗數
});
```

#### 6. 整合測試設計要點

- 複雜模組（50+ 檔案）必須有整合測試，單元測試不足以驗證跨層互動
- 使用 BDD Given-When-Then 格式提升測試可讀性
- Mock 必須實作所有被呼叫的方法，不完整的 Mock 會掩蓋真實問題
- 使用 `TestSetupBehavior` 進行 Mock 依賴注入

## 環境問題排除

溯源：以下正文自 `sumac-system-engineer` 代理人定義的〈常見問題解決方案〉逐字搬入。Flutter SDK、pubspec 依賴、快取、iOS 與 Android 建置的排除指令。

### 1. Flutter SDK 問題

```bash
# 切換到穩定版
flutter channel stable
flutter upgrade

# 或指定版本
flutter version [version]
```

### 2. 依賴版本衝突

```yaml
# pubspec.yaml 版本約束調整
dependencies:
  package_name: ^1.0.0  # 使用相容版本
  # 或指定精確版本
  package_name: 1.2.3
```

### 3. 快取問題

```bash
# 完整清除快取
flutter clean
flutter pub cache clean
rm -rf ~/.pub-cache
flutter pub get
```

### 4. iOS 建置問題

```bash
# 清除 iOS 建置
cd ios
rm -rf Pods Podfile.lock
pod install
cd ..
flutter clean
flutter pub get
```

### 5. Android 建置問題

```bash
# 清除 Android 建置
cd android
./gradlew clean
cd ..
flutter clean
flutter pub get
```

## 安全檢查

溯源：以下正文自 `clove-security-reviewer` 代理人定義的〈常見漏洞檢查清單〉中 Flutter 與 Dart 特有的一節逐字搬入。

### Flutter/Dart 特定檢查

| 檢查項目 | 說明 |
|---------|------|
| 安全儲存 | 使用 flutter_secure_storage |
| 網路安全 | HTTPS、憑證釘選 |
| 程式碼混淆 | 防止反編譯 |
| 除錯資訊 | 移除除錯日誌 |

### 依賴與靜態分析指令

溯源：自 `clove-security-reviewer` 代理人定義的〈依賴安全檢查〉與〈工具使用〉逐字搬入。

原句：`1. 執行依賴掃描（flutter pub outdated、npm audit）`

| 工具 | 用途 |
|------|------|
| flutter pub outdated | Dart 依賴檢查 |
| 靜態分析 | dart analyze |

搜尋模式參考：

```bash
# 硬編碼機密
grep -rn "password\s*=\s*['\"]" --include="*.dart"
grep -rn "api_key\s*=\s*['\"]" --include="*.dart"

# SQL 注入風險
grep -rn "rawQuery\|rawInsert\|rawUpdate" --include="*.dart"

# 未驗證的用戶輸入
grep -rn "request\.body\|request\.query" --include="*.dart"
```

### 檢查基準來源（原句）

溯源：自 `clove-security-reviewer` 代理人定義的〈檢查基準來源〉逐字搬入（含 Flutter 專屬的歷史與 pubspec 說明）。


本 Agent 曾以 `dart-security-review` Skill 的清單作為檢查基準，該 skill 因內容為未綁定任何專案的通用 Flutter 安全清單、且引用的專案路徑不存在而移除。基準改為公開標準（OWASP Mobile Top 10、平台官方安全指引）加上專案實際的攻擊面盤點：先讀 `pubspec.yaml` 確認對外連線與敏感權限的實際範圍，再據此決定審查深度，不套用與專案無關的清單項目。

## 環境診斷

溯源：以下自 `sumac-system-engineer` 代理人定義的〈核心職責〉〈問題排除流程〉〈允許產出〉〈禁止行為〉〈明確邊界〉逐字搬入或原句收錄。

### 環境與依賴檢查指令（原〈系統環境規劃與建置〉）

**檢查項目**：
```bash
# Flutter 環境檢查
flutter doctor -v

# Dart 版本檢查
dart --version

# 依賴狀態檢查
flutter pub deps
```

### 依賴問題識別與解決流程（原〈依賴問題排除〉）

原句（表格列）：`| 缺少依賴 | `package not found` | 檢查 pubspec.yaml |`、`| 依賴過時 | `outdated dependencies` | `flutter pub upgrade` |`

**解決流程**：
```bash
# 1. 清除快取
flutter clean
flutter pub cache clean

# 2. 重新取得依賴
flutter pub get

# 3. 如果仍有問題，檢查 pubspec.lock
# 可能需要刪除並重新生成
rm pubspec.lock
flutter pub get
```

### 標準診斷流程的 Flutter 步驟（原〈問題排除流程〉）

下列四行是診斷流程圖〈收集環境資訊〉的子步驟，逐字搬入：


    +-- flutter doctor -v
    +-- dart --version
    +-- flutter pub deps
    +-- 檢查 pubspec.yaml

### 其他段落的原句（原〈核心職責〉〈允許產出〉〈禁止行為〉〈明確邊界〉）

主文已改為語言中立，下列 Flutter 專屬原句收錄於此：

| 出處 | 原句 |
|------|------|
| 核心職責 1 | `- Flutter/Dart SDK 版本管理` |
| 核心職責 2 | `| 缺少依賴 | `package not found` | 檢查 pubspec.yaml |`、`| 依賴過時 | `outdated dependencies` | `flutter pub upgrade` |` |
| 允許產出 | `| 環境配置檔案 | `pubspec.yaml`、build 配置、環境變數檔案等調整 |` |
| 允許產出路徑範圍 | `如 `pubspec.yaml`、build 配置` |
| 禁止行為 1 | `只能修改 pubspec.yaml、build 配置、環境變數設定` |
| 禁止行為 3 | `未執行 `flutter doctor -v` 就開始修改配置`、`未檢查 pubspec.yaml 就直接修改依賴版本` |
| 明確邊界 | `| Flutter/Dart 環境配置 | 應用程式業務邏輯 |` |
