# 在實機上以 profile mode 量效能：資料保全與量測本身的陷阱

> **何時讀**：用 `integration_test` 寫量測、以 `flutter drive --profile` 在 Android 實機上跑時。截圖驗證畫面的流程在本 skill 的 SKILL.md；這一份管量測跑之前、跑之中、跑之後要守的事。使用者資料的備份與還原步驟在 `user-data-safety.md`，本檔寫量測要用到哪幾步、另外多做什麼。不適用：iOS 實機（沒有實測）、截圖驗證（見 SKILL.md）、資料不在 SQLite 的 APP（Hive、Isar 這類；備份的內容清單與清資料都依 SQLite，沒有實測其他格式）。

實測的配置是 Samsung SM-S9010（Android 16）、Flutter 3.41、drift（SQLite 在背景 isolate）；其他配置照同樣的檢查自己量。標了「推論」或「沒有實測」的句子，在這個配置上也沒有跑過。

## 開始之前：設備與變數

這條路不走 SKILL.md 的〈前置〉與 `env.sh`，照 `user-data-safety.md`〈開始之前：設備與變數〉建 `<暫存目錄>/measure/env.sh`，之後每一次 shell 呼叫都先 `source` 它。本檔的 `adb`、`<量測目錄>` 與 `adb shell` 的引號寫法，照那一節的定義。

## 跑之前：資料保全

`flutter drive` 跑完時會把 APP 解除安裝，APP 的資料跟著刪掉（實測）。測試失敗或中途停掉 `flutter drive` 時會不會解除安裝，沒有可依賴的實測（中途停掉的那一次 APP 還在，只觀察到一次），一律照會被解除安裝準備。`flutter drive --keep-app-running` 讓 flutter 工具在測試之後不呼叫 `stop`，APP 不停止也不解除安裝（Flutter 3.41.3 flutter_tools 的 `commands/drive.dart` 與 `drive/drive_service.dart`；看原始碼，沒有實測）。它只管測試正常結束的那一條路，flutter 工具中途出錯、被中斷時會不會解除安裝沒有查證，而且這個選項要每一次都記得帶，所以仍然先照〈跑之前：資料保全〉備份，不拿它代替備份。在 `build.gradle` 加 `applicationIdSuffix`、再跑 `flutter drive -P …` 也保不住：flutter 工具在建置前就決定要解除安裝的套件名稱，可能是使用者的 APP（實測，見 `user-data-safety.md`〈另外裝一個套件名稱的測試版，不動使用者的 APP〉）。

1. **判斷要不要備份，要的話備份**：照 `user-data-safety.md`〈判斷要不要備份〉判斷，要備份時照〈備份使用者的資料〉的各步做。那些步驟每個 session 只做一次：第二次以後的量測照本檔的〈第二次以後的量測〉做，不重跑（重跑時 `>` 會用已經被解除安裝的 APP 的空結果，蓋掉第一次記下的版本與清單）。
2. **清掉 APP 的資料**（量測會寫入資料時）：會寫入的量測（匯入）要從已知的起點開始，不在使用者的資料上跑，照 `user-data-safety.md`〈清掉 APP 的資料〉做。
3. **放入 APP 要讀的檔案**（合成資料庫、匯入檔）：先 `adb push` 到 `/data/local/tmp/"$APP_ID"-measure/`，再用 `adb shell "run-as $APP_ID cp /data/local/tmp/$APP_ID-measure/<檔名> <db-files.txt 裡的目錄>/"` 複製進去。這一步會覆寫同名的檔，只在 `user-data-safety.md`〈備份使用者的資料〉做完之後做（判成不必備份時，在判斷之後做）。APP 沒裝時 `run-as` 回 `unknown package`，先照本檔〈第二次以後的量測〉的第一項裝上一版能 `run-as` 的 APP 再放；沒有 `db-files.txt` 時，目的目錄從 APP 開資料庫的程式碼取，回報寫出 `<檔>:<行>`。

## 跑之前：手機與主機的狀態

- **螢幕要全程亮著**：螢幕關掉時 APP 進背景；做了「進背景就暫停」的 APP 會照設計停下來，量測就停住、等到逾時。先讀原本的設定 `adb shell settings get global stay_on_while_plugged_in`，把讀到的值寫進 `<量測目錄>/device-original.txt`（context 被壓縮之後，對話裡的值會讀不到）；量測期間 `adb shell svc power stayon usb`（接著 USB 時保持亮著），量完用 `adb shell settings put global stay_on_while_plugged_in <檔裡記下的原值>` 改回（實測的那支手機原本是 0，只是那支手機的值）。
- **量測期間不要碰手機**：系統手勢（下拉通知、回主畫面）會讓 APP 進背景，量測就停住。畫面上的點按會被測試框架攔下，log 印出 `Some possible finders for the widgets at Offset`（實測）；Flutter 的 `TestWidgetsFlutterBinding.shouldPropagateDevicePointerEvents` 預設是 false，API 文件寫明這時裝置上的觸控被丟掉、不送進 APP。開始前請使用者放著手機。
- **主機磁碟**：這個專案增量建置 profile 版約再用 1 GB；自己的專案在建置前後各看一次可用空間，就知道要留多少。不要清 Gradle 快取（`~/.gradle/caches`）或專案的 `build/` 來騰空間：它們是每次建置都要用的工作區，清掉之後下一次建置會整個建回來（實測清掉轉換快取騰出 4.2 GB，下一次建置用掉約 4 GB）。空間不夠時請使用者清專案以外佔用磁碟的檔案。刪檔之後可用空間要等一陣子才出現、同時跑幾套整套測試怎麼決定，見 `device-pitfalls.md`〈主機的磁碟〉。

## 跑量測

```bash
flutter drive --profile -d "$ANDROID_SERIAL" \
  --driver=test_driver/integration_test.dart \
  --target=integration_test/<量測檔>.dart \
  > <量測目錄>/drive.log 2>&1
```

`--driver` 與 `--target` 填專案裡的路徑；要錄 timeline 時另加 `--no-dds`（見下面的陷阱表）。建置加量測可能跑上十幾分鐘，下這條指令的 shell 工具要給夠長的逾時，或放在背景跑、等它結束。結束之後讀 `drive.log` 的最後幾行：`All tests passed` 是通過，其餘是失敗，原因在前面的輸出。log 裡出現 `Uninstalling old version` 時，`flutter drive` 在安裝前先解除安裝了手機上的版本（推論：簽章或 versionCode 不同時會這樣），「放入 APP 要讀的檔案」放進去的檔也一起刪掉，這一次量到的不算，照〈第二次以後的量測〉重跑。

## 第二次以後的量測

改了程式重量，是這類工作的主要迴圈。第一次量完 APP 多半已經被解除安裝，`run-as` 回 `unknown package`，〈跑之前：資料保全〉的「放入 APP 要讀的檔案」做不了。所以每一次重量之前：

1. 先裝上一版能 `run-as` 的 APP：`flutter build apk --profile -d "$ANDROID_SERIAL"` 再 `flutter install --profile -d "$ANDROID_SERIAL"`（profile 版是否允許 `run-as` 沒有實測；`run-as $APP_ID true` 回 `package not debuggable` 時改裝 debug 版）。
2. 重做〈跑之前：資料保全〉的「清掉 APP 的資料」（量測會寫入時）與「放入 APP 要讀的檔案」，再照〈跑量測〉跑。

`user-data-safety.md`〈備份使用者的資料〉的步驟不重做；`<量測目錄>` 裡的 `app-version.txt`、兩份清單、`backup/` 與雜湊，從第一次留到〈跑完之後：還原〉做完。

## 寫量測時：量測本身的陷阱

這幾個陷阱有兩種表現：量測照樣產出數字，量到的卻是別的事（文字輸入、無障礙樹、錄 timeline）；或量測卡住、逾時、連不上（`autoDispose`、背景期間 `pump`、DDS）。後一種要靠失敗訊息裡的狀態才分得出原因。

| 陷阱 | 後果 | 寫法 |
|------|------|------|
| `integration_test` 的 binding 預設不攔截文字輸入 | `tester.enterText` 的字送進手機的輸入法，沒有進 TextField；「打字時的效能」量到的只有其他動作 | 進要打字的頁面之後呼叫 `tester.testTextInput.register()` |
| `testWidgets` 的 `semanticsEnabled` 預設是 true | 每個 frame 多建一次無障礙樹；使用者沒開輔助功能時沒有這筆成本 | `testWidgets(..., semanticsEnabled: false, ...)`；要知道它的影響時，用 `tester.ensureSemantics()` 在同一次執行裡開著再量一次對照 |
| 直接讀一個 Riverpod 的 `autoDispose` provider，而畫面上沒有元件在監聽它 | 讀到的是剛建立就被丟掉的空值，等待它更新會逾時 | 讓監聽它的元件在畫面上（例如捲動之後把清單跳回頂端），或讓量測自己用 `ProviderContainer.listen` 持有它 |
| APP 在背景（模擬 `AppLifecycleState.paused`）時呼叫 `tester.pump()` | 背景時不產生 frame，`pump` 一直等；測試卡住，連「回到前景」那一步都到不了 | 背景期間只用 `Future.delayed` 等真實時間，回前景之後才恢復 `pump` |
| 用 `binding.traceAction` 錄 timeline | APP 連不回自己的 VM service（`Connection refused`，實測）；推論是 `flutter drive` 預設啟動的 DDS 接手了 VM service 的連線，沒有查證 | `flutter drive --no-dds` |
| 錄 timeline 的那一次 | 錄的本身讓程式變慢 | 錄 timeline 的那一次只拿來拆比例，驗收的數字用沒錄的那一次 |
| 用 `binding.watchPerformance` 算超過 frame 預算的比例 | 它的 `FrameTimingSummarizer` 固定用 `kBuildBudget`（預設 16 ms），不看手機的刷新率；120 Hz 的手機上報出來的仍是 16 ms 預算下的比例 | 刷新率從 `View.of(context).display.refreshRate` 讀，連同值寫進紀錄；先把 `kBuildBudget` 設成 `1 / 刷新率` 再量，或自己用 `FrameTiming` 算，寫明比的是 build 還是整段時間 |

**每一個動作後面接一條斷言，確認它改變了狀態**：打字之後斷言搜尋條件等於打的字，換頁之後斷言路由，寫入之後斷言筆數。斷言失敗就讓量測失敗。**等待逾時時，失敗訊息裡帶出當下的狀態**（條件、輸入框內容、清單長度、頁面資料有沒有讀到），一次就分得出是被量的程式慢還是量測沒做到。

## 寫量測時：量對成本模型

- **資料庫要用正式的資料庫執行器**（drift 的 `NativeDatabase.createInBackground`：背景 isolate、檔案資料庫）：單元測試常用同一個 isolate 的記憶體資料庫，每條 SQL 沒有跨 isolate 的往返；手機上的背景 isolate 每條 `await` 都是一次往返。Mac 上用同樣的背景 isolate 量，重現的是往返的次數，不是每一次往返的成本（實測一批 500 本：Mac 上 0.3 秒，手機上 28 秒）。所以 Mac 上的量測用來確認修法減少了往返，批次寫入的驗收數字在實機上量（實測實機 1 萬本約 9.5 分鐘，改成一次送出之後約 4 秒）。
- **主執行緒卡頓另外用計時器量**：長工作期間畫面不一定一直重畫，只收 `FrameTiming` 會漏掉沒有 frame 時的卡頓。加一個每 50 ms 觸發的計時器，量它最晚遲到多少；50 ms 約是 60 Hz 下 3 個 frame，要抓更短的卡頓時把間隔縮短，計時器本身的成本會跟著變多。
- **同一項數字的起伏先量出來**：實測（檔頭的配置）同一個樣式的文字排版時間在兩次執行之間差約 ±30%。比較兩種設定時不拿另一次執行的數字當對照，在同一次執行裡交錯量幾次，差別超出對照組自己的分布範圍才算數。

## 跑完之後：還原

1. **還原使用者的資料**：做過備份時，照 `user-data-safety.md`〈還原使用者的資料〉的每一步都做（裝回使用者原本的版本、把還原檔放回去、逐行比對內容、清掉手機上的副本）。量完之後一律裝回：APP 被解除安裝時要裝；APP 還在時，手機上留著的是 `flutter drive` 裝的量測版。沒做備份時分兩種：
   - **`pm path` 原本沒有輸出**（手機上原本沒有這個 APP）：做那一節的「清掉手機上的副本」，清掉「放入 APP 要讀的檔案」推上去的合成資料與匯入檔；再跑一次 `adb shell pm path "$APP_ID"`，有輸出時（測試失敗或中途停掉，量測版沒被解除安裝），把這件事列給使用者，問過再 `adb uninstall "$APP_ID"`。
   - **使用者明說資料可以丟而跳過備份**：同樣清掉手機上的副本；手機上沒有可裝回的原版資料，把「APP 已被解除安裝或留著量測版」寫進給使用者的總結，問使用者要不要自己重裝。

   三種情形都一樣：手機不在時的處置照那一節開頭；寫進總結的未還原項目另加螢幕常亮的設定。
2. **改回螢幕常亮的設定**：照 `device-original.txt` 的原值改回，回報裡寫出原值與改回之後讀到的值。檔裡沒有原值時停下來問使用者，不猜（跟 SKILL.md 的還原設備設定那一步相同）。
