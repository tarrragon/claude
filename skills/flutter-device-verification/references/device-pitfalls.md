# 實機與模擬器上的陷阱與處置

> **何時讀**：`SKILL.md` 的流程在某一步出現跟預期不同的結果時（截圖全黑、操作沒反應、對話框不見、模擬器拍不到某個狀態），依症狀查下表；開始一批截圖之前，先讀〈會寫入資料的點按〉與〈設備設定的還原〉；跑建置、整套測試或截圖迴圈之前讀〈主機的磁碟〉。這次的建置會遷移資料庫、要在設備上跑大量寫入的測試、改版要用使用者的真實資料做匯出匯入的往返、或要在使用者自己的資料上測會寫入的功能（含按提示列上的「復原」）時，讀 `user-data-safety.md`。

## 症狀與處置

| 症狀 | 成因 | 處置 |
|------|------|------|
| 截圖整張是黑的 | Android 螢幕關了或鎖上了。`drive.dart` 的點按是 APP 內部的事件，系統不把它算成使用者操作，螢幕逾時照樣計時 | `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell dumpsys power \| grep mWakefulness` 是 `Dozing` 或 `Asleep` 時，請使用者解鎖。每一步之前送 `KEYCODE_WAKEUP`（`drive.sh` 已經做）只能延後螢幕關閉；螢幕已經鎖上時，喚醒鍵只點亮螢幕，解不開鎖 |
| `flutter run` 結束，log 最後是 `Lost connection to device` | debug 連線中斷，APP 本身通常還在跑。實測（Samsung SM-S9010、Android 16）出現在螢幕鎖上之後，另一次是使用者用臉部解鎖、系統佔用了相機 | 使用者解鎖後，先確認 APP 還在跑：`"${ADB:-adb}" -s "$ANDROID_SERIAL" shell pidof <applicationId>` 有印出 pid。還在跑時重新接上，不重新安裝：在 APP 專案根目錄背景執行 `flutter attach -d <設備 ID> --pid-file <暫存目錄>/flutter.pid > <暫存目錄>/flutter-attach-<第幾次>.log 2>&1`（APP 帶 `--dart-define-from-file` 啟動時照加；`attach` 沒有 `--flavor`），寫進新的 log 檔而不改名舊的：之後的指令把 `flutter.log` 換成它，`log-mark.txt`、`event-mark.txt` 重記，`write-ops.txt` 另起一段寫明對應哪一個 log 檔，交付紀錄附行號時也寫出（行號跨檔就對不上，寫入會歸錯人）。斷線到接回之間的 log 兩個檔都沒有，用 `"${ADB:-adb}" -s "$ANDROID_SERIAL" logcat -d --pid=<pid> > <暫存目錄>/logcat-gap.txt` 補讀存檔。等新 log 出現 VM service 那一行，取新的位址改寫 `<暫存目錄>/env.sh` 的 `FLUTTER_VM_WS`。整次驗證收尾時 `kill` 只結束 `flutter attach`，APP 另外用 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell am force-stop <applicationId>` 結束（依 Flutter 3.41 的原始碼，沒有在實機上驗）。沒有印出 pid 時，APP 已經結束，重新 `flutter run`，同樣改寫 `FLUTTER_VM_WS` |
| 修好的行為在重開 APP 之後又回到舊的 | 熱重啟只改了這個 `flutter run` 程序正在跑的那一份 APP；force-stop 之後、或使用者從主畫面重新開啟時，跑的是手機上安裝的 APK 裡的程式，也就是最後一次 `flutter run` 建置的版本，不含之後熱重啟進去的修改 | 要驗的步驟需要重開 APP（force-stop、冷啟動、驗生命週期）時，先結束 `flutter run` 再重新 `flutter run`（SKILL.md「啟動 APP」那一步，改寫 `env.sh`），讓安裝的 APK 含這次的修改，再做那一步。重開 APP 之後（`flutter run` 的連線會斷）照上一列接回；交付紀錄寫出那幾張截圖是在哪一次 `flutter run` 之後拍的 |
| 版面溢出（overflow）在截圖上看不到 | 溢出的那一塊被鍵盤或疊加層蓋住，或只差幾個像素；debug 版的黃黑斜紋畫在溢出的位置，被蓋住時截圖上看不到 | 操作之前與之後各數一次 log 裡的 `overflowed`：`grep -c 'overflowed' <暫存目錄>/flutter.log`（先熱重啟並確認 `Restarted application` 的行數增加，log 才算有在寫；第一次數到 0 時，再確認同一個檔裡有這個 APP 的 `flutter:` 輸出，且跑的是 debug 版）。數字變大就是這次操作造成的溢出，log 那一行寫出是哪一種 widget、往哪個方向溢出多少像素。數字沒變不一定是沒溢出：同一個 render object 的溢出只印一次，直到熱重載、熱重啟或它被重建。所以數之前先熱重啟，再第一次操作到那個狀態；已經到過的話，熱重啟之後重做，或改查這次熱重啟之後整段 log。只有 debug 版會印 |
| 把指令存進變數再執行，回報 `command not found: adb -s …`，冒號後面是整串指令（指令寫成含 `/` 的路徑時是 `no such file or directory: …`）。例如 `K="adb -s <序號> shell input keyevent"` 之後 `$K KEYCODE_BACK` | agent 的 shell 是 zsh 時，zsh 預設不把變數的值依空白切開（bash 會切），整串被當成一個指令的名字 | 改寫成 shell 函式：`k() { "${ADB:-adb}" -s "$ANDROID_SERIAL" shell input keyevent "$@"; }`，再 `k KEYCODE_BACK`。函式跟變數一樣留不到下一次 shell 呼叫，寫進 `env.sh`，或每次呼叫都重新定義 |
| 想把一串用空白分開的路徑或引數，在迴圈裡逐一交給指令（`L="a.png b.png"; for f in $L; do …`，或 `set -- $X` 之後用 `$1`、`$2`），指令卻只執行一次、拿到整串：`No such file or directory: a.png b.png`，或 `$2` 是空的 | 成因跟「把指令存進變數再執行」那一列相同：zsh 不切 `$L`、`$X`，整串是一個引數。`$(…)` 的輸出 zsh 會依空白切開（`for i in $(seq 18)` 照常跑），所以同一段指令裡有的地方切、有的地方不切 | 用陣列：`L=(a.png b.png); for f in "${L[@]}"; do …`（bash 與 zsh 都照元素逐一交出）；只在 zsh 跑的一行可以寫 `${=L}` 要求切開（bash 不認得這個寫法，回報 bad substitution）；步驟多時寫成 shell 函式，每個路徑當一個引數傳進去。本 skill 的 `drive.sh`、`montage.sh` 以 `#!/bin/bash` 執行，腳本內部不受影響；要檢查的是自己在 agent 的 shell 裡打的迴圈 |
| 匯入檔案時 APP 叫出 Android 系統的檔案選擇器，`drive.sh tap` 點選擇器裡的檔案沒有反應；截圖（`drive.sh shot`）看得到選擇器 | 檔案選擇器是 Android 的 Storage Access Framework 叫出的系統畫面，不在 APP 的 widget 樹裡。`drive.dart` 的 `tap` 把觸控事件直接交給 APP 的 `GestureBinding`，不經過系統，所以碰不到選擇器；`screencap` 截的是整個螢幕，選擇器也在圖上。依 `drive.dart` 的實作推論（沒有實測）：那一下觸控照樣送進選擇器底下的 APP 畫面，同一個座標上是寫入鍵時，那顆鍵會被按下 | 選擇器開著時改用 `uiautomator dump` 讀選擇器的畫面元素，取檔名那一個節點的 `bounds`（實體像素），算出中心點，用 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell input tap <x> <y>` 點，不用 `drive.sh tap`；dump 與換算中心點的指令取 `user-data-safety.md`〈在使用者的真實資料上測會寫入的功能〉「按提示列（SnackBar）上的動作」那一項區塊的 `source` 那一行，以及 `uiautomator dump` 那一行起到結尾，把 `<動作鍵的字>` 換成檔名；區塊第二行的 `$D tap` 是觸發寫入的點按，不抄（選擇器開著時，那一下會送進選擇器底下的 APP 畫面）。手機上的 `/data/local/tmp/<applicationId>-ui.xml` 含畫面上的文字（使用者的資料），用完列給使用者，問過再用字面路徑刪（選擇器顯示的檔名可能被截短，先讀 dump 裡那個節點的 `text`）。選擇器打開時停在哪個資料夾，由系統依上一次的選擇決定，先 `drive.sh shot` 看一次，要換資料夾時同樣 dump 再點。檔案先 `adb push` 到選擇器看得到的位置（`/sdcard/Download/`），推之前確認不會蓋掉使用者的同名檔，做法在 `user-data-safety.md`〈會遷移資料庫或大量寫入的建置與測試之前〉的「匯入檔」。選擇器關掉、回到 APP 之後，再改回 `drive.sh` 操作。只顯示幾秒、要搶時間按的提示列「復原」鍵用同一招，做法與時間的估法在同一個區塊 |
| `drive.sh type` 在標籤（chip）輸入欄（逐值輸入、每個值變成一個 chip 或 token 的欄位）上印出 `typed`，畫面上卻沒有多出 chip；或文字留在輸入框裡、沒有變成 chip | 未查明（實測一次：Samsung、Android 16，照 SKILL.md 先 tap 欄位再 `type`）。依 `drive.dart` 的實作推論：`type` 找到有焦點的那個 `EditableText`，用 `userUpdateTextEditingValue` 把整個內容換成新文字，這會觸發欄位的 `onChanged`，不會觸發 `onSubmitted` 與 `onEditingComplete`，也不送確認鍵。標籤（chip）輸入欄多半在按確認鍵或打出分隔字元時才把文字變成 chip，換掉內容不構成這兩種觸發；欄位用自訂的 controller、把已經加入的 chip 編在文字裡時，整個換掉還可能清掉既有的 chip | 先讀那個欄位的程式碼，找出新增 chip 的觸發（`onSubmitted`、`onFieldSubmitted`、`onChanged` 裡比對分隔字元、`Autocomplete` 的 `onSelected`），`<檔>:<行>` 記進交付紀錄，再依觸發選做法：觸發是確認鍵時，先 `drive.sh tap` 欄位取得焦點，再 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell input text '<文字>'` 與 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell input keyevent KEYCODE_ENTER`，系統把字與確認鍵當成按鍵事件送進有焦點的輸入框，欄位收到的回呼跟使用者打字時相同（推論，沒有實測）（`input text` 只送得出 ASCII，空白要寫成 `%s`；要輸入的 chip 值含中文時用不了這一條）；觸發是分隔字元時，`drive.sh type '<文字><分隔字元>'` 可能就會觸發（推論），截圖確認。這兩條都不行時，用 `drive.sh eval` 呼叫欄位對外的新增方法（名稱從程式碼取）；那個方法會寫入資料時（不只改表單的狀態，而是直接存檔），照〈會寫入資料的點按〉做，或請使用者在手機上輸入。成因查清楚之後，把觸發與 `<檔>:<行>` 寫進交付紀錄 |
| 操作沒反應、畫面停在換頁中途，或之後的 push 與 back 都不再換頁 | 實測（Android 16 實機、iPhone 16 模擬器，Flutter 3.41）是動作送得太密：上一個換頁動畫（Flutter 3.41 預設 Material 450ms、Cupertino 500ms）還沒跑完就送下一個。實測當時的工作紀錄推測，機制是 Navigator 的除錯鎖（`_debugLocked`）在一次 assertion 之後沒有解開（沒有驗證）；`push` 或 `back` 印出的求值失敗訊息含 `_debugLocked` 時就是這個情形 | 每個動作之後等 0.8 秒（`drive.sh` 已經做），自己寫迴圈時不要省掉等待；已經不再換頁時熱重啟（`kill -USR2 <pid>`），從首頁重新操作 |
| 剛打開的面板或對話框不見了 | 拿「點一下畫面角落」當截圖觸發，那一下點按落在暗幕（modal barrier）上，APP 把面板關掉 | 截圖用 `drive.sh shot <path>`，不靠點按觸發 |
| 對話框裡的輸入框開著鍵盤，按返回鍵之後對話框也不見了 | Android 上（實測：Samsung SM-S9010、Android 16，APP 以 Flutter 3.41 建置、targetSdk 36）系統返回鍵會連對話框一起關掉，不是只收起鍵盤；換了 targetSdk 或預測式返回（predictive back）的設定要重測 | 要拍「鍵盤收起的對話框」時不用返回鍵。Flutter 在 Android 與 iOS 上預設不因為觸控點到輸入框外面而取消焦點（`drive.sh tap` 送的是觸控事件），只有 APP 自己實作了點外面失焦（`TextField` 的 `onTapOutside`，或外層呼叫 `unfocus()`）時，點對話框裡輸入框以外的位置才收得起鍵盤；APP 沒有實作時，只拍鍵盤開著的那一張，`states.md` 那一行寫「未拍（APP 沒有收起鍵盤的方式）」 |
| `type` 印出「求值失敗」，訊息含 Null check；或 `type` 把文字寫進了另一個輸入框 | 求值失敗是沒有任何輸入框有焦點（對話框還沒開完）；文字寫進別的輸入框是焦點在那一個輸入框 | 打開對話框之後先 `drive.sh shot` 截一張，確認對話框已經開完、游標在輸入框裡，再 `type` |
| iOS 模擬器的輸入畫面沒有鍵盤 | 模擬器把電腦的實體鍵盤當成輸入，螢幕鍵盤不出現 | 在 Simulator 的 I/O › Keyboard 關掉 Connect Hardware Keyboard（agent 沒有權限送按鍵時請使用者操作）；做不到時，鍵盤開著的狀態寫「未驗（模擬器：接著實體鍵盤）」 |
| iOS 模擬器的掃描或相機畫面只有權限說明 | 模擬器沒有相機 | 相機以外的路徑（手動輸入）照常驗；相機掃描本身留給實機，寫「未驗（模擬器：沒有相機）」 |
| 截圖右緣有一個圓角的半透明把手 | Samsung 的 Edge Panel，系統元件 | 不是 APP 的畫面；交給審查時寫明 |
| 改了程式碼、熱重啟之後畫面沒變 | 程式有編譯錯誤（`flutter.log` 有 `<檔案>:<行>:<欄>: Error:`，修好再送），`flutter run` 已經結束，或改到的是熱重啟不會重新載入的部分（原生碼、原生設定檔如 AndroidManifest、Info.plist、Gradle 設定，以及拿掉了的系統列樣式欄位；系統列欄位改值會反映） | 確認 `flutter run` 的程序還在（`--pid-file` 的 pid）；送 `kill -USR2 <pid>`（熱重啟）之後在 log 找 `Restarted application`，次數有增加才算成功。改到的是原生碼或原生設定檔時，熱重啟怎麼送都不會生效：結束 `flutter run`，重新執行（會重新建置與安裝，VM service 位址也會變，改寫 `env.sh`）；系統列的設定見下一列 |
| 系統列（狀態列、導覽列）的設定改了，熱重啟之後沒有回到預設 | 視窗保留上一次設定的系統列樣式；熱重啟不會重設 | 程式裡每個欄位寫明確的值；要確認預設行為時，結束 `flutter run`，照 SKILL.md「改程式碼之後熱重啟」那一步重新執行並改寫 `env.sh` |
| Gradle 建置失敗，錯誤指向快取裡的 journal 檔損壞 | 快取檔被寫壞（實測那一次是 macOS 主機的磁碟滿），背景的 Gradle daemon 還拿著壞掉的檔 | 先 `./gradlew --stop`（在 `android/` 底下），再刪錯誤訊息指出的那個 journal 檔，重新建置 |

## 會寫入資料的點按

同一個座標，在不同狀態下是不同的鍵。實例：條碼查詢的結果面板，查到的項目已經在 APP 的資料裡時，第一顆鍵是「繼續掃下一個」；不在資料裡時，第一顆鍵是「加入」，第二顆才是「繼續掃下一個」。照前一個狀態量的座標去關面板，會把測試資料寫進 APP。

- 點任何會寫入資料的鍵（加入、儲存、刪除、送出）之前，先截圖確認那個座標是哪一顆鍵；座標依狀態分開記，寫進腳本時在旁邊註明是哪一個狀態的哪一顆鍵。要關掉的面板上每一顆鍵都會寫入資料時（找不到關閉或取消鍵），用 `drive.sh back`，或點面板外的暗幕（點之前同樣先截圖確認那個位置是暗幕）。
- 用測試資料拍。開拍之前截一張顯示資料筆數的畫面（例如清單頁頂欄的總數），記下計數。誤寫之後，在 APP 裡把那筆資料刪掉，確認計數回到記下的原值，並把誤寫之後拍的截圖全部重拍：那些截圖裡的資料跟其他截圖不一致。
- 刪除這類動作在 APP 裡做，不直接改 APP 的資料庫檔：直接改檔會繞過 APP 的同步與快取，畫面跟資料庫可能對不上。

## 主機的磁碟

主機的磁碟寫滿時，建置會把 Gradle 的快取寫壞（〈症狀與處置〉的 Gradle 那一列），同一時間在跑的測試與截圖可能作廢（實測一次 6 套整套測試同時跑，其中 2 套的結果作廢），磁碟滿之後的結果要重跑才採用。所以：

- **每圈都截圖的迴圈寫上限**：連拍用 `for i in $(seq <N>)`，N 乘上每張截圖的大小要小於可用空間的一半，不寫沒有結束條件的迴圈。條件成立才截一張的輪詢只受次數上限管，不受這個限制。
- **同時跑幾套整套測試由可用空間決定**：每一套各自編譯一份建置產物。沒有量過一套的增量時，同時只跑一套。
- **建置之前看一次可用空間**：`df -h <APP 專案根目錄>`，跟這個專案一次建置用掉的量比（profile 版增量建置約 1 GB，見 `profile-measurement.md`〈跑之前：手機與主機的狀態〉的主機磁碟那一項；整套測試的增量另外量）。
- **要清出空間時，列出可以重建的大項與各自的檢查，給使用者選**：`~/.gradle/caches/` 與 `<APP 專案根目錄>/build/` 清掉之後要整個重建，先問使用者能不能刪。其他可以重建或重新下載的大項（實測 macOS 主機）各有一項刪之前的檢查，檢查不通過的那一項不列為可刪，寫出原因：
  - `~/.dartServer/.analysis-driver`（Dart 分析伺服器的快取，刪掉之後編輯器開專案時重新分析）：跑 `pgrep -fl '[d]art.*language-server|[a]nalysis_server'`，有輸出代表編輯器的 Dart 分析程序正在用它，請使用者關掉編輯器、再跑一次沒有輸出才列為可刪。這條 pattern 的正對照：編輯器開著 Dart 專案時跑一次，要列得出那個程序。
  - Android SDK 的 `ndk/<版本>/` 裡沒用到的版本：`ls <Android SDK>/ndk/` 列出裝了哪些版本；對主機上每一份 Flutter SDK（PATH 上的 `flutter` 所在的 SDK，以及 `~/fvm/versions/` 這類版本管理工具底下的每一份）跑 `grep -n 'val ndkVersion' <Flutter SDK>/packages/flutter_tools/gradle/src/main/kotlin/FlutterExtension.kt` 讀出它預設的版本（檔案不存在的舊版 SDK，這一項判不出來，不刪）；再對這台主機上的 Android 專案跑 `grep -rn ndkVersion <專案>/android --include='build.gradle*'`，確認沒有專案寫死別的版本（同一條指令先對一個已知寫了 `ndkVersion` 的檔跑一次當正對照）。兩邊都沒用到的版本才列為可刪；判錯的代價是之後建置時重新下載那一版。
  - `~/.gradle/.tmp/`（下載到一半留下的暫存檔）：Gradle daemon 可能正在寫，只列一天以前的檔：`find ~/.gradle/.tmp -mindepth 1 -maxdepth 1 -mmin +1440 > <暫存目錄>/gradle-tmp-old.txt`（`-mmin +1440` 是超過 24 小時；`-mtime +1` 在 macOS 是超過 24 小時、在 Linux 是至少 48 小時，所以不用它）。清單給使用者看過，刪的時候用清單上的字面路徑，不重跑 `find` 的條件：兩次執行之間剛滿一天的檔，使用者沒看過。

  各項的大小用 `du -sh` 量給使用者看，使用者選定的才刪。
- **刪檔之後等一下再看**：刪掉的檔佔的空間不一定立刻出現在可用空間裡（macOS 主機上遇過一次約 1 GB 過了約 20 秒才出現；有本機快照時可能一直不回來）。等 60 秒之後連續兩次（隔 20 秒）相同才採用，不要因為第一次的值不夠就再刪別的檔。

## 設備設定的還原

拍亮暗兩組、驗大字級或換 Android 導覽方式時，要改使用者設備的設定。改之前記下要改的那幾項的原值，拍完把改過的每一項還原並確認（沒改的不動）。先 `source` `env.sh`（SKILL.md 的啟動那一步）。表裡的 `adb` 指 `"${ADB:-adb}" -s "$ANDROID_SERIAL"`，`$IOS_UDID` 也取自 `env.sh`：adb 不在 PATH 時照 `SKILL.md`〈前置〉的順序找到路徑後設成 `ADB`；接了不只一台設備時要帶 `-s`，否則 adb 回報 more than one device。兩台設備各用一個子目錄時，`source` 的是那台的 `env.sh`，原值寫進那台的 `device-original.txt`。

| 設定 | 讀原值 | 改與還原 |
|------|--------|---------|
| Android 深色模式 | `adb shell cmd uimode night`（印 `Night mode: yes`、`no`、`auto` 或 `custom`） | `adb shell cmd uimode night <值>`，`<值>` 填 `yes`、`no` 或 `auto` 其中一個，還原時填讀到的原值。讀到的值不是 `yes`、`no`、`auto` 其中之一時（例如依排程或就寢時間切換的設定），這一批不切換深色模式，請使用者在手機上切換，拍完再請使用者切回 |
| Android 導覽方式 | `adb shell settings get secure navigation_mode`（`0` 三鍵導覽、`1` 兩鍵導覽（舊版 Android）、`2` 手勢導覽） | 請使用者在手機的設定裡切換，拍完再請使用者切回。`adb shell cmd overlay enable com.android.internal.systemui.navbar.threebutton`（切三鍵）與 `adb shell cmd overlay enable com.android.internal.systemui.navbar.gestural`（切手勢）在部分機型可以切換，在 Samsung 上沒有實測；用了之後照樣讀一次 `navigation_mode` 確認 |
| Android 字級 | `adb shell settings get system font_scale` | `adb shell settings put system font_scale <值>`（最大值依機型而定：請使用者在設定裡把字級拉到最大，讀一次 `font_scale` 記成這台的上限）；原值讀到 `null`（沒設過）時用 `adb shell settings delete system font_scale` 還原 |
| iOS 模擬器外觀 | `xcrun simctl ui "$IOS_UDID" appearance` | `xcrun simctl ui "$IOS_UDID" appearance <值>`，`<值>` 填 `light` 或 `dark`，還原時填讀到的原值 |
| iOS 模擬器字級 | `xcrun simctl ui "$IOS_UDID" content_size`（預設印 `large`） | `xcrun simctl ui "$IOS_UDID" content_size <值>`，值見 `xcrun simctl ui` 的說明，還原時填讀到的原值 |

原值寫進暫存檔，不只記在對話裡：context 被壓縮之後，對話裡的原值可能就讀不到了。使用者沒有要求驗的設定（例如字級）不改。
