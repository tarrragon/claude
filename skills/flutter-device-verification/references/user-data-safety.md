# 使用者資料的備份、還原，以及在真實資料上的驗證

> **何時讀**：Android 實機上已經裝著這個 APP（裡面可能是使用者的資料），而這次的工作可能刪掉或改掉那些資料時。適用的情境包括：以 profile mode 跑 `flutter drive` 量效能（跑完會解除安裝 APP，見 `profile-measurement.md`）；驗相機掃描（使用者可能按寫入鍵，見 `camera-scanning.md`）；這次的建置會遷移資料庫、或要在設備上跑大量寫入的測試（〈會遷移資料庫或大量寫入的建置與測試之前〉）；改版會重建或遷移資料庫、而 APP 有匯出與匯入功能（〈改版會重建或遷移資料庫時，用使用者的真實資料做往返驗證〉）；使用者要求在他自己的資料上測會寫入的功能，或 agent 要按提示列上的「復原」（〈在使用者的真實資料上測會寫入的功能〉）；要在裝著使用者 APP 的手機上跑測試，另外裝一個套件名稱的測試版（〈另外裝一個套件名稱的測試版，不動使用者的 APP〉）。
>
> 〈開始之前：設備與變數〉〈判斷要不要備份〉〈備份使用者的資料〉〈清掉 APP 的資料〉〈還原使用者的資料〉是每一種情境共用的步驟；用到它們的那一節寫出要做哪幾步、另外多做什麼。
>
> **不適用**：iOS（沒有實測；本檔的指令用 adb 與 `run-as`）；資料不在 SQLite 的 APP（Hive、Isar 這類：內容清單、清資料與比對都依 SQLite，沒有實測其他格式）。使用者裝的是 release 或商店版時，`run-as` 讀不到資料，處置在〈備份使用者的資料〉的「記下使用者原本裝的版本」。

實測的配置是 Samsung SM-S9010（Android 16）、Flutter 3.41、drift（SQLite 在背景 isolate）；其他配置照同樣的檢查自己量。標了「推論」或「沒有實測」的句子，在這個配置上也沒有跑過。

## 開始之前：設備與變數

備份、還原與比對的指令用 `<暫存目錄>/measure/env.sh` 這一份變數檔，跟截圖流程的 `<暫存目錄>/env.sh`（SKILL.md「啟動 APP」那一步）分開：同一個 session 既截圖又備份或量效能時，兩份不會互相蓋掉。之後每一次 shell 呼叫都先 `source` 它（每次呼叫是新的 shell，前一次的 `export` 留不下來）：

```bash
"${ADB:-adb}" devices                     # 讀出手機的序號，狀態要是 device
mkdir -p <暫存目錄>/measure
cat > <暫存目錄>/measure/env.sh <<'EOF'
export ANDROID_SERIAL=<序號>               # 上一行讀到的序號
export APP_ID=<applicationId>              # android/app/build.gradle（或 .kts）的 applicationId，含 flavor 的 applicationIdSuffix
export APP_DIR=/data/user/0/<applicationId> # APP 的資料目錄，run-as 底下用絕對路徑
# export ADB=<adb 的完整路徑>               # adb 不在 PATH 時才寫，找法照 SKILL.md〈前置〉
EOF
```

本檔的 `adb` 指 `"${ADB:-adb}" -s "$ANDROID_SERIAL"`。`flutter drive`、`flutter build`、`flutter install` 都另外帶 `-d "$ANDROID_SERIAL"`。`<量測目錄>` 指 `<暫存目錄>/measure`；`<暫存目錄>` 是這次工作專屬、APP 專案以外的目錄。

**還原集**指〈還原使用者的資料〉放回與比對時用的那一組檔：電腦上的目錄、它的雜湊檔、權限檔、內容清單，以及手機上的還原檔目錄。預設是 `backup/`、`backup.sha256`、`backup-perms.txt`、`content-list.txt` 與 `/data/local/tmp/<applicationId>-measure/`；改用 `backup-2/`、`baseline-<n>/` 或 `before-reinstall/` 時，事件紀錄寫一行「還原集：」加上這五項，〈還原使用者的資料〉照最後一行還原集做，沒有這一行時用預設的那一組。

**手機的事件紀錄**：`<量測目錄>/device-events.txt` 在做完〈備份使用者的資料〉時建立，第一行寫備份完成的時間，以及備份之前這個 session 有沒有在這支手機上裝過建置。之後這個 session 對這支手機做下列任何一件事，當場追加一行（時間與動作）：裝上任何建置（裝回使用者原本的版本記成「裝回原版」；裝的是〈另外裝一個套件名稱的測試版，不動使用者的 APP〉的測試版時，寫出它的套件名稱）（`flutter run`、`flutter install`、`flutter drive`、`flutter test integration_test`、`adb install`）、log 印出 `Uninstalling old version` 或發現 APP 被解除安裝、做〈清掉 APP 的資料〉的第二次執行、做〈還原使用者的資料〉的「把還原檔放回去」、改用另一份還原集。〈清掉 APP 的資料〉的第一次執行與〈還原使用者的資料〉的「裝回使用者原本的版本」讀這份檔判斷，不靠對話裡的記憶：context 被壓縮之後對話裡的動作讀不到，判錯的那一邊是刪掉使用者的資料或把這次裝的版本留在手機上。檔案不存在、是空的、或讀不出判斷要的事件時，照那兩處寫的保守的一邊做（第一次執行照樣比對雜湊，「裝回」照樣裝回）。

`adb shell` 把後面的引數用空白串起來交給手機的 sh 再解析一次，本機 shell 先吃掉的引號與跳脫到了手機上就不見了。所以含引號、括號或萬用字元的遠端指令，整串用雙引號包起來交給 `adb shell`，裡面的引號與跳脫照手機端要看到的樣子寫（本檔的指令都這樣寫）。

## 判斷要不要備份

先 `source` 〈開始之前：設備與變數〉建的 `measure/env.sh`：變數是空的時候 `pm path` 也沒有輸出，會被誤判成沒裝。再查 APP 有沒有裝，並拿一個一定裝著的套件當正對照：

```bash
source <暫存目錄>/measure/env.sh
"${ADB:-adb}" -s "$ANDROID_SERIAL" shell pm path "$APP_ID" > <暫存目錄>/measure/pm-path.txt; echo "exit=$?" >> <暫存目錄>/measure/pm-path.txt
"${ADB:-adb}" -s "$ANDROID_SERIAL" shell pm path android > <暫存目錄>/measure/pm-path-android.txt   # 正對照，一定有輸出
```

- **正對照有輸出、`pm-path.txt` 沒有 `package:` 開頭的路徑**：設備上沒裝這個 APP，沒有資料可保，跳過〈備份使用者的資料〉，交付紀錄寫出 `pm-path.txt` 的內容。
- **`pm-path.txt` 有路徑**：裡面可能是使用者的資料，照〈備份使用者的資料〉做。使用者在這次對話裡明說這支手機上的資料可以丟時才跳過，交付紀錄附那句原話。執行者自認「這是測試機、沒有真實資料」，不改變本款結果。
- **正對照沒有輸出**：指令、變數或連線錯了，修好再跑一次，不拿這一次的結果判斷。

做錯的代價是使用者的資料沒了。

## 備份使用者的資料

下面這幾步每個 session 只做一次。之後要用備份的步驟（量效能的第二次以後、往返驗證、在真實資料上測寫入）沿用這一份，不重跑：重跑時 `>` 會用當下手機上的內容蓋掉第一次記下的版本、清單與 `backup/`，而那時 APP 可能已經被解除安裝（量測之後），或資料已經遷移（跑過新版）。手機上的資料在備份之後被改過（使用者打開過 APP、舊版為了匯出被打開過）時怎麼處置，照用到備份的那一節：往返驗證的「確認備份仍是最新的」、在真實資料上測寫入的「先拉基準」、〈清掉 APP 的資料〉的第一次執行。這幾處判成備份過期時都不覆寫 `backup/`，另拉到新目錄。凡是照「停掉 APP，逐檔拉回並和手機上的原檔比對」的拉法拉到 `backup/` 以外的目錄（`backup-2/`、`baseline-<n>/`、`before-reinstall/`），區塊寫的附屬檔（`backup.sha256`、`device.sha256`、`backup-perms.txt`）與內容清單一律改成帶那個目錄名的檔名（`backup-2/` 寫成 `backup-2.sha256`、`device-backup-2.sha256`、`backup-2-perms.txt`、`content-list-backup-2.txt`），不覆寫第一次那一份：覆寫之後，用第一次的備份還原時比對的是錯的雜湊，還原有問題也照樣判成相同。

1. **記下使用者原本裝的版本**：`adb shell "dumpsys package $APP_ID | grep -E 'versionName|versionCode'" > <量測目錄>/app-version.txt`，再問使用者這一版是怎麼建的（哪個 commit、debug 或 release、有沒有帶 `--dart-define-from-file` 這類參數），寫進同一個檔；使用者答不出時停下來，不往下做，因為還原時要裝回這一版。接著跑 `adb shell "run-as $APP_ID true"`：回 `package not debuggable` 時，使用者裝的是 release 或商店版，`run-as` 讀不到資料，本檔的備份做不下去。停下來，給使用者兩個選項：用 APP 自己的匯出功能備份、做完之後請使用者從原來的來源（商店）重裝並匯入；或改用一支沒有真實資料的手機。

2. **列出 APP 的全部檔案並存成清單**：資料庫放在哪個目錄由套件決定（sqflite 慣例是 `databases/`，drift 與其他套件常放在 `app_flutter/`、`files/`），不照預設路徑猜。

   ```bash
   adb shell "run-as $APP_ID find $APP_DIR -type f" > <量測目錄>/app-files.txt
   adb shell "run-as $APP_ID find $APP_DIR \\( -name '*.db*' -o -name '*.sqlite*' \\)" > <量測目錄>/db-files.txt
   ```

   `app-files.txt` 去掉 `cache/`、`code_cache/` 底下的檔，就是要備份的檔案集（資料庫、`shared_prefs/`、封面圖、使用者匯入的檔都在裡面，解除安裝時一起刪掉）。`db-files.txt` 是其中的 SQLite 資料庫檔（含 `-wal`、`-shm`：WAL 模式時最近的寫入可能還在 `-wal` 裡），用在內容清單、清資料與還原後的比對。之後每一步要用的目錄與檔名都從這兩份取，不靠對話裡的記憶。另外查 APP 專屬的外部儲存目錄：主要儲存空間的 `/sdcard/Android/data/<applicationId>/`（Flutter 的 `getExternalStorageDirectory()` 回傳的位置）、SD 卡上的 `/storage/<磁碟區>/Android/data/<applicationId>/`（`getExternalStorageDirectories()` 會回傳它），以及 `/sdcard/Android/obb/<applicationId>/`。這幾個目錄在解除安裝時一起刪除，而 `$APP_DIR` 的清單不含它們。`/sdcard/Android/media/<applicationId>/` 解除安裝時刪不刪，本檔沒有查證，所以一起查，有檔時同樣停下來問。

   ```bash
   source <暫存目錄>/measure/env.sh
   adb shell "ls /sdcard/Android/data/" > <量測目錄>/ext-parent.txt 2>&1; echo "exit=$?"            # 正對照：shell 讀得到這一層
   adb shell "find /sdcard/Android/data/${APP_ID:?}/ -type f" > <量測目錄>/ext-files.txt 2>&1; echo "exit=$?"   # APP_ID 是空的時中止，不會改列整個 data/
   adb shell "ls -d /storage/*/Android/data/${APP_ID:?} /sdcard/Android/obb/${APP_ID:?} /sdcard/Android/media/${APP_ID:?}" > <量測目錄>/ext-other.txt 2>&1; echo "exit=$?"   # SD 卡上的 APP 目錄、obb 與 media；* 在手機上展開
   ```

   三支 adb 指令各印一次 `exit=`，數 `exit=` 印了幾次，不看檔案存不存在（上一次留下的同名檔會讓「不存在」判錯）。少於三次時，`APP_ID` 沒有設定，整次呼叫在展開時就中止了：確認 `env.sh` 的路徑再跑一次。內容是 adb 自己的錯誤（`error:` 開頭，例如 `no devices/emulators found`、`device offline`、`unauthorized`）時，先修好連線再重跑，不判成做不了。

   先看 `ls /sdcard/Android/data/` 那一支（輸出在 `ext-parent.txt`）：它印的 exit 是 0、而且 `ext-parent.txt` 列出了套件名稱的目錄（`com.` 這類開頭的行），代表這支手機的 shell 讀得到外部儲存的 APP 目錄，另外兩支的結果才能採用。其餘情形（exit 不是 0、內容是 `Permission denied`、一個目錄都沒有，任一項；設備不支援 adb 的 shell protocol 時（`adb features` 沒有 `shell_v2`），遠端的 exit 一律印 0，所以內容也要看）代表這項檢查在這支手機上做不了（各版 Android 的 shell 是否讀得到這一層，本檔沒有實測），停下來把 `ext-parent.txt`、`ext-files.txt`、`ext-other.txt` 的內容給使用者，問那幾個目錄裡有沒有資料。再讀 `ext-files.txt`：內容是空的，代表那個目錄底下沒有任何檔，往下做；內容是這個路徑的 `No such file or directory`，代表 APP 沒有建這個目錄，往下做；印出其他錯誤時，照做不了的情形停下來問；列出的檔全部在 `cache/` 底下時，跟內部的 `cache/` 一樣不備份，交付紀錄寫出清單，往下做。最後讀 `ext-other.txt`：每一行都是那個路徑的 `No such file or directory`，代表 SD 卡、obb 與 media 都沒有這個 APP 的目錄，往下做；有一行只是路徑本身（不是錯誤訊息）時，對那個路徑跑 `adb shell "find <那個路徑> -type f" > <量測目錄>/ext-other-files.txt 2>&1; echo "exit=$?"`，照 `ext-files.txt` 的判法判；有 `No such file or directory` 以外的錯誤（`Permission denied` 這類：正對照只證明讀得到主要儲存空間，SD 卡讀不讀得到沒有證明）時，照做不了的情形停下來問。列出任何一行檔案路徑（`cache/` 以外）時停下來，把清單給使用者：本檔的備份與還原沒有涵蓋這個目錄（沒有實測），問使用者要另外備份還是改用不會解除安裝 APP 的做法；不問就往下做的話，`flutter drive` 跑完時那些檔（例如封面圖）跟著刪掉，還原之後的雜湊比對照樣通過。`db-files.txt` 是空的時，停下來問使用者資料存在哪裡；資料不在 SQLite 時本檔不適用（見檔頭）。

3. **停掉 APP，逐檔拉回並和手機上的原檔比對**：先停 APP，複製期間檔案才不會再被寫入。拉回時保留檔案在 `$APP_DIR` 底下的相對路徑，不同目錄裡的同名檔才不會互相蓋掉。

   ```bash
   adb shell am force-stop "$APP_ID"
   mkdir -p <量測目錄>/backup/<相對路徑的目錄>                                          # 每個目錄各建一次
   adb exec-out run-as "$APP_ID" cat "$APP_DIR/<相對路徑>" > <量測目錄>/backup/<相對路徑>  # 備份集的每個檔各跑一次
   (cd <量測目錄>/backup && find . -type f -exec shasum -a 256 {} +) > <量測目錄>/backup.sha256
   adb shell "run-as $APP_ID sh -c 'cd $APP_DIR && sha256sum <./相對路徑...>'" > <量測目錄>/device.sha256   # shell 的身分進不了 APP 目錄，cd 要在 run-as 裡做；路徑寫成跟 backup.sha256 一樣的 ./ 開頭
   adb shell "run-as $APP_ID ls -ld <每個資料目錄>; run-as $APP_ID ls -l <每個資料目錄>" > <量測目錄>/backup-perms.txt
   ```

   `backup.sha256` 與 `device.sha256` 的雜湊欄逐檔要相同，列數也要等於備份集的檔數。不同時那個檔重拉一次：`exec-out` 不分開 stderr，`run-as` 失敗時錯誤訊息會寫進備份檔（推論），雜湊對不上就是訊號。`backup-perms.txt` 記下目錄本身與檔案的權限，還原時照它改回。

4. **從副本產生一份內容清單**：把 `backup/` 整個複製成另一個目錄，用 `sqlite3 -readonly <副本>` 對 `db-files.txt` 的每個主檔跑一組固定的查詢（主要資料表的主鍵與關鍵欄位、關聯表，每條都 `ORDER BY` 主鍵，排序固定才比對得了），查詢存成 `<量測目錄>/content-queries.sql`，輸出存成 `<量測目錄>/content-list.txt`。不開備份本身：一般模式的 `sqlite3` 關檔時會做 checkpoint，把 WAL 併回主檔，備份的雜湊從此對不上；唯讀模式會不會寫入 `-shm`，SQLite 的文件沒有說明，所以也開副本。

5. **在手機上也放一份還原檔**：放在這次專屬的子目錄，跟別人放在 `/data/local/tmp/` 的檔分開，同名的既有檔也不會被蓋掉：

   ```bash
   adb push <量測目錄>/backup /data/local/tmp/"$APP_ID"-measure       # 目的地還不存在時，backup/ 的內容直接放進去（沒有實測）
   adb shell "cd /data/local/tmp/$APP_ID-measure && find . -type f -exec sha256sum {} +"
   adb shell "run-as $APP_ID ls /data/local/tmp/$APP_ID-measure/"
   ```

   第二行印出的路徑要跟 `backup.sha256` 的相對路徑一樣（多了一層 `backup/` 代表目的地原本就存在：列出那一層的路徑，下一次執行用列出的字面路徑刪掉再推），雜湊也逐檔相同。第三行確認 APP 的身分讀得到這個目錄（子目錄的權限沒有實測；列不出檔時先 `adb shell chmod 755 /data/local/tmp/"$APP_ID"-measure` 再查一次，仍然列不出就把還原檔直接放在 `/data/local/tmp/` 底下、檔名加上 `$APP_ID-` 前綴，這是實測過的放法）。之後還原時不必再從電腦傳，電腦上的暫存目錄被清掉時也還有一份。

## 清掉 APP 的資料

要在設備上從空的資料開始時（會寫入的量測，例如匯入；往返驗證的新版匯入空的資料庫），不在使用者的資料上跑。〈判斷要不要備份〉判成要備份時，先做完〈備份使用者的資料〉；判成跳過時（設備上沒裝這個 APP，或使用者明說資料可以丟），不做下面的第一次執行：沒裝 APP 時沒有檔可刪，這一節整個跳過；使用者明說可以丟時，照〈備份使用者的資料〉的「列出 APP 的全部檔案並存成清單」產生 `db-files.txt`，再直接做第二次執行。往返驗證只用第二次執行（見那一節的「確認資料是空的」）。不論做不做第一次執行，刪檔之前都先 `adb shell am force-stop "$APP_ID"`：APP 開著時刪檔，它會重建資料庫或寫回 WAL。檢查與刪除分兩次執行：

- 第一次：force-stop 之後，讀 `device-events.txt`（〈開始之前：設備與變數〉的「手機的事件紀錄」）判斷手機上的資料庫是誰寫的。紀錄顯示這個 session 在備份之後讓 APP 的資料從空的開始過（APP 被解除安裝過，例如 `flutter drive` 跑完、`flutter install` 先解除安裝；或這一節的第二次執行做過一次），而之後沒有照〈還原使用者的資料〉放回使用者的資料時，手機上的資料庫是這次的建置寫的，雜湊本來就不同，不比對，直接做第二次。其餘情形手機上應該仍是使用者的資料（含只用 `flutter run` 覆蓋安裝、沒有解除安裝，放回過資料之後，以及紀錄不存在或讀不出時），跑 `adb shell "run-as $APP_ID sha256sum <db-files.txt 的路徑...>"` 跟 `device.sha256` 比對。比對不同代表備份之後又有寫入（例如使用者打開過 APP）：不刪，也不覆寫 `backup/`；照〈備份使用者的資料〉「停掉 APP，逐檔拉回並和手機上的原檔比對」的拉法拉到 `<量測目錄>/backup-2/`，對它的副本跑 `content-queries.sql`，跟 `content-list.txt` 比對。內容相同就照 `backup/` 繼續、做第二次；內容不同時停下來，把兩份內容清單的 diff 給使用者，`backup/` 繼續當還原檔；使用者要保留備份之後寫進去的資料時，照〈在使用者的真實資料上測會寫入的功能〉「先拉基準」另拉 `baseline-<n>/`，之後的還原改用那一份。覆寫 `backup/` 的話，被覆寫的可能是這次的建置寫的資料，使用者的資料只剩手機上那份副本。
- 第二次：用 `db-files.txt` 的絕對路徑逐一刪：`adb shell "run-as $APP_ID rm <絕對路徑>"`。

這裡是 APP 停止時整檔刪除與替換，跟 `device-pitfalls.md`〈會寫入資料的點按〉禁止的「直接改 APP 的資料庫檔」（APP 執行中逐筆改內容）不同。

## 還原使用者的資料

要做下面哪幾步，由用到這一節的那一節指定。各步寫的 `backup/`、`backup.sha256`、`backup-perms.txt`、`content-list.txt` 與 `/data/local/tmp/"$APP_ID"-measure/`，指的是目前的還原集（〈開始之前：設備與變數〉）：事件紀錄最後一行還原集換成別的目錄時，照那一組做，否則放回的是第一份備份，抹掉使用者選擇保留的資料。開始之前先跑 `"${ADB:-adb}" devices`，確認 `$ANDROID_SERIAL` 的狀態仍是 `device`。手機不在時（被拔掉、沒電），下面每一條都會回 `device not found`，`exec-out … >` 還會把錯誤訊息寫進檔案：等使用者接回再做；接不回來時，把還沒還原的項目（資料、`/data/local/tmp/` 裡的副本、手機上這次裝的版本；量效能時另有螢幕常亮的設定）與要跑的指令寫進給使用者的最後一則總結。

1. **裝回使用者原本的版本**：這個 session 在這支手機上對 `$APP_ID` 裝過任何建置（`flutter run`、`flutter install`、`flutter drive`、`flutter test integration_test`、`adb install`；另一個套件名稱的測試版不算），或 APP 已經被解除安裝時，一律裝回；兩者都沒有時跳過，回報寫出跳過的依據。判斷讀 `device-events.txt`：最後一筆裝建置的事件是「裝回原版」、之後沒有再裝其他建置時跳過；紀錄不存在或讀不出時照裝回做。裝回可能先解除安裝 APP，手機上的資料跟著刪掉：照本節依序做下一步「把還原檔放回去」時不必另外處理；只裝回、不放回備份時（使用者選了不還原資料，或要保留備份之後寫進去的資料），裝回之前先重跑 `run-as … find` 列出手機上現在的全部檔案，存成 `before-reinstall/app-files.txt` 與 `db-files.txt`（驗證期間新建的檔，例如新書的封面圖，只在這份清單裡；照舊清單拉會漏掉它，裝回時被刪，比對照樣相同），再照〈備份使用者的資料〉「停掉 APP，逐檔拉回並和手機上的原檔比對」的拉法把這些檔拉到 `<量測目錄>/before-reinstall/`（附屬檔照〈備份使用者的資料〉開頭的改名規則寫成 `before-reinstall.sha256`、`device-before-reinstall.sha256`、`before-reinstall-perms.txt`，內容清單寫成 `content-list-before-reinstall.txt`），事件紀錄寫一行還原集，推到手機上的 `/data/local/tmp/"$APP_ID"-measure/before-reinstall/`（放在還原檔目錄底下，「清掉手機上的副本」列出時一起列到），裝回之後照「把還原檔放回去」從那裡放回、權限照 `before-reinstall-perms.txt` 改回，再照「逐行比對內容」跟這一份的雜湊與內容清單比；舊版 APP 讀不讀得了這份資料（資料庫被遷移過時），先問使用者。不拿 `dumpsys package` 的版本號判斷：debug 版、量測版與使用者原本的版本可能是同一組 `versionName` 與 `versionCode`，判成相同而跳過時，使用者手機上留著這次裝的版本。APP 被解除安裝時要裝；APP 還在時，手機上留著的是這次裝的版本：`flutter drive` 裝的量測版（Dart 入口是量測檔、profile 版，使用者打開它跑的是量測本身（推論）），或 `flutter run`、`flutter install` 裝的 debug 版。照 `app-version.txt` 建出同一版：用 `git worktree add <暫存目錄>/orig <commit>` 另建一份工作樹再建置，不在使用者的工作樹裡切 commit（切過去會帶著使用者沒提交的改動，或被擋下）。debug 版是在那份工作樹裡 `flutter build apk --debug` 再 `flutter install --debug -d "$ANDROID_SERIAL"`（只安裝、不啟動；這兩條沒有在本檔的配置實測，`flutter install` 可能先解除安裝舊版，所以重裝排在放回資料之前）。用 `adb shell pm path "$APP_ID"` 確認裝上了（`pm list packages | grep` 是部分比對，會命中名字相近的其他套件）。重裝之後先不要開 APP，做完下一步再開：APP 一開就會建一個新的空資料庫。回報裡寫出實際裝回的是哪一版。
2. **把還原檔放回去**：先 `adb shell am force-stop "$APP_ID"`。一次執行列出 `$APP_DIR` 底下現有的全部檔案，跟 `app-files.txt` 比對；下一次執行，用列出的絕對路徑刪掉兩種檔：資料庫目錄裡檔名以主檔名開頭、卻不在 `db-files.txt` 裡的檔（量測或測試留下的 `-wal`、`-shm`、`-journal`，SQLite 會把它們當成這個資料庫的 WAL 或待回滾的 journal 讀進去），以及這次新建、不在 `app-files.txt` 裡的檔（列給使用者看過再刪）。目錄不存在時沒有檔案要刪，跳過。再用 `adb shell "run-as $APP_ID mkdir -p <資料目錄>"`，把 `/data/local/tmp/"$APP_ID"-measure/` 的還原檔照相對路徑 `cp` 回 `$APP_DIR`，權限照 `backup-perms.txt` 改回（實測的 APP 是目錄 `771`、資料庫檔 `600`，只是那支 APP 的值）。
3. **逐行比對內容**：把還原後的資料拉回電腦，存到 `backup/` 以外的目錄（`adb exec-out run-as "$APP_ID" cat "$APP_DIR/<相對路徑>" > <量測目錄>/restored/<相對路徑>`，備份集的每個檔各跑一次；寫進 `backup/` 會用可能有問題的還原結果蓋掉唯一一份好的備份）。APP 還沒開過，所以 `restored/` 的雜湊要逐檔等於 `backup.sha256`；再複製一份，用 `sqlite3 -readonly` 對副本跑 `content-queries.sql`，跟 `content-list.txt` 逐行比對。兩項都相同才算還原完成，在給使用者的回報裡寫出比對結果。不同時，先確認 `backup/` 的雜湊仍然等於 `backup.sha256`，從 `backup/` 重新 `adb push` 到 `/data/local/tmp/"$APP_ID"-measure/`，重做「把還原檔放回去」，再比對一次；仍然不同就停下來，請使用者先不要打開 APP，把不同的檔與兩份清單的 diff 給使用者。
4. **清掉手機上的副本**：一次執行列出 `/data/local/tmp/"$APP_ID"-measure/` 裡的檔（使用者資料的還原檔、合成資料、匯入檔），問過使用者之後，下一次執行用列出的字面路徑刪。這些檔留在手機上，任何能用 adb 的人都讀得到使用者的資料。

## 會遷移資料庫或大量寫入的建置與測試之前

這次的建置第一次在設備上執行就會遷移資料庫（改了 schema 版本、加了 migration），或要在設備上跑會大量寫入的測試（大量匯入、清空重建）時，改到的是設備上 APP 的資料，改了之後回不去。改動含 schema 版本或 migration 時，熱重啟也會重跑 main、當場遷移，送訊號之前同樣照這一節；判成不會遷移時，在 `states.md` 下方寫出 schema 版本的 `<檔>:<行>` 與它跟使用者原本裝的那一版相不相同（不知道那一版就照會遷移處理）。第一次執行這種建置或測試之前：

1. **判斷要不要備份**：照〈開始之前：設備與變數〉建 `measure/env.sh`，再照〈判斷要不要備份〉判斷。跳過備份時，把依據寫進交付紀錄。
2. **備份**：照〈備份使用者的資料〉的各步做，備份集照那一節的 `app-files.txt`（不只資料庫檔）；其中「從副本產生一份內容清單」寫 `content-queries.sql` 時，另加每張主要資料表的 `SELECT COUNT(*)`。這個 session 稍早已經備份過、`content-queries.sql` 沒有這幾條時，加上之後對 `backup/` 的副本重跑一次，重新產生 `content-list.txt`。
3. **記下筆數**：啟動之後跑 `grep -c 'Uninstalling old version' <這次執行的 log>`（`flutter run` 的是 `flutter.log`，測試指令用它自己的 log），把印出的數字記進交付紀錄；不是 0 代表舊版與資料已經被刪，照「要還原時」那一項做。跑完遷移或測試之後，先結束 `flutter run` 並 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell am force-stop <applicationId>`，把資料庫檔（含 `-wal`、`-shm`）拉到 `<量測目錄>/after/`，對它的副本再跑一次，前後的筆數寫進交付紀錄。沒做備份時這一步也跳過，寫明。遷移不該增減資料的表，筆數要相同；遷移改了欄位名，舊查詢失敗時，新 schema 的查詢另存 `content-queries-after.sql`，不改原檔（還原時要用原檔比對）。`flutter drive` 與 `flutter test integration_test`（在設備上跑，依 flutter_tools 原始碼，沒有實測）結束時都會解除安裝 APP，跑完之後 `pm path "$APP_ID"` 沒有輸出時拉不到副本，筆數改由測試自己斷言，寫明。
4. **要還原時**（做過備份，而且遷移或測試失敗、使用者要回到原本的狀態、「記下筆數」那一項的 `Uninstalling old version` 不是 0，或測試以 `flutter drive`、`flutter test integration_test` 跑、跑完之後 `pm path` 沒有輸出：APP 與資料被解除安裝，一律還原）：先結束 `flutter run`，再照〈還原使用者的資料〉的「裝回使用者原本的版本」「把還原檔放回去」「逐行比對內容」依序做，步驟不在這裡另寫一份。順序不能換：安裝可能先解除安裝，資料要在裝完之後才放回；`-wal`、`-shm` 的取捨照那一節。
5. **收尾**：做過備份時，照〈還原使用者的資料〉的「清掉手機上的副本」列出、問過再刪；不還原時另問使用者要不要裝回原本的版本（舊版 APP 是否讀得了遷移過的資料庫，由 APP 的程式決定，先問）。
6. **匯入檔**：測試或使用者要從系統的檔案選擇器挑匯入檔時，放進 `/sdcard/Download/`（沒有在本檔的配置實測）。檔名取這次專屬、不含空白的名字；推之前先 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell "ls -l '/sdcard/Download/<檔名>'"`，印出 `No such file` 才 `"${ADB:-adb}" -s "$ANDROID_SERIAL" push <主機上的檔> '/sdcard/Download/<檔名>'`，否則會蓋掉使用者的同名檔。用完在另一次執行裡用字面路徑刪：`"${ADB:-adb}" -s "$ANDROID_SERIAL" shell "rm '/sdcard/Download/<檔名>'"`。agent 在選擇器裡點選這個檔的做法，見 `device-pitfalls.md`〈症狀與處置〉的系統檔案選擇器那一列。

## 改版會重建或遷移資料庫時，用使用者的真實資料做往返驗證

這次的改版會重建資料庫（換 schema、換資料庫套件、改匯入規則）或遷移資料，而 APP 有匯出與匯入功能時，交付之前用使用者的真實資料走一次往返：舊版匯出，新版匯入空的資料庫，再逐表比對兩邊的資料庫。先判斷使用者升級時資料走哪一條路，依據寫進交付紀錄（APP 的 migration 程式碼的 `<檔>:<行>`，或升級說明要使用者先匯出再匯入的那一段）。升級時要使用者匯出再匯入，或改的是匯入規則時，走本節。升級是覆蓋安裝、就地跑 migration 時，本節的「裝上新版」會先解除安裝，migration 從頭到尾沒有執行，驗到的只有匯入：這時另外用不解除安裝的方式（`"${ADB:-adb}" -s "$ANDROID_SERIAL" install -r <apk>`，或在新版的工作樹裡 `flutter run`）裝上新版讓它遷移，停掉之後照「新版匯入空的資料庫」的拉法把資料庫拉到 `<量測目錄>/roundtrip/migrated/`（清單檔寫成 `migrate-files.txt`、`migrate-db-files.txt`，不覆寫匯入那一輪的 `new-files.txt`），再比對備份與它的副本。這份比對的表清單不取 `format-scope.txt`（就地遷移不經過匯出，格式本來不含的表也可能在遷移時掉），取備份副本 `sqlite3 -readonly <副本> .tables` 列出的全部的表，查詢照本節「寫兩邊的查詢」的寫法另存 `migrate-old.sql`、`migrate-new.sql`，比對照「比對」的區塊，副本目錄與輸出檔一律加 `migrate-` 前綴（`migrate-old-copy/`、`migrate-diff.txt`），不跟匯入那一輪的 `new/`、`new.txt` 混用。〈會遷移資料庫或大量寫入的建置與測試之前〉「記下筆數」那一項要拉的 `after/` 就是這一份，拉一次就好。比對有差異時，照同一節的「要還原時」處置，差異與遷移的 `<檔>:<行>` 回報給使用者。只走就地遷移時，做本節的「備份」、「確認備份仍是最新的」、上面這份遷移比對，以及〈會遷移資料庫或大量寫入的建置與測試之前〉的「收尾」，其餘幾步不做。兩條路都有時兩邊都做，就地遷移排在「確認備份仍是最新的」之後、「裝上新版」之前：排在前面的話，遷移過的資料會讓雜湊比對判成備份過期、另拉的 `backup-2/` 是遷移過的資料；排在後面的話，「裝上新版」已經解除安裝、刪掉了使用者原本的資料。單元測試的期望值是寫測試的人照他理解的規則寫的，規則理解錯時，實作與測試一起錯，測試照樣全過；使用者的真實資料裡有測試資料沒有的情形（名稱相同而不是同一筆、同一個識別碼的兩筆、使用者標過「不是同一筆」的例外）。實例：把一個書庫 APP 的備份匯入空的書庫，4 本被當成「已存在」略過，它們跟留下的那本是書名作者相同、使用者標過不是同一本的套書不同冊，同名而內容不同的電子書，以及同一個 ISBN 的兩本實體書。單元測試全過，因為寫測試的人照錯的重複判定規則寫了期望值：規格寫的是同一個檔裡的書只比 id，實作與測試另外比了 ISBN 與書名作者。

1. **備份**：照〈判斷要不要備份〉與〈備份使用者的資料〉做；升級時走就地遷移的，「從副本產生一份內容清單」照〈會遷移資料庫或大量寫入的建置與測試之前〉的「備份」那一項另加每張主要資料表的 `SELECT COUNT(*)`，「記下筆數」要用。往返要在手機上清掉資料再匯入，使用者原本的資料只剩這份備份；`<量測目錄>/backup/` 也是比對時舊版那一邊的資料庫，不另外拉。這個 session 稍早已經備份過時，沿用那一份，不重做：之後手機上若跑過新版，資料已經遷移，重做會用遷移過的資料覆寫 `backup/`。
   使用者裝的是 release 或商店版（`run-as` 回 `package not debuggable`）時，舊版那一邊的資料庫拉不到，停下來問使用者：往返改成只比對新舊兩份匯出檔，或在可除錯的同版建置上做。
2. **舊版匯出**：在使用者原本裝的那一版（`app-version.txt` 記的）上，用 APP 的匯出功能匯出（有範圍選項時選涵蓋最多的那一項）。先跟使用者確認 `app-version.txt` 那一版是改版之前的版本；這個 session 在這支手機上裝過任何建置時（判法同〈還原使用者的資料〉的「裝回使用者原本的版本」），先照〈會遷移資料庫或大量寫入的建置與測試之前〉的「要還原時」裝回那一版並放回資料，再匯出。agent 要點舊版的畫面時，在裝回那一版用的工作樹裡用 `flutter run` 啟動（SKILL.md「啟動 APP」那一步）取得 `env.sh`，啟動之後 `grep -c 'Uninstalling old version'` 這次的 log 要是 0（不是 0 時資料已被刪，照「要還原時」重做再匯出），點按前照 `device-pitfalls.md`〈會寫入資料的點按〉先截圖確認座標；系統的檔案選擇器或分享面板不是 Flutter 畫面，`drive.sh tap` 點不到，用 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell input tap <實體像素 x> <y>` 點（座標的讀法見 `device-pitfalls.md`〈症狀與處置〉的系統檔案選擇器那一列），或請使用者操作。匯出檔存在手機的哪裡由 APP 決定（下載目錄、分享面板選的位置；走分享面板時選存到裝置），路徑從 APP 匯出程式碼的 `<檔>:<行>` 或 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell ls -lt /sdcard/Download/` 取。`mkdir -p <量測目錄>/roundtrip` 之後用 `"${ADB:-adb}" -s "$ANDROID_SERIAL" pull '<手機上的路徑>' <量測目錄>/roundtrip/export.<副檔名>` 拉回，記下大小、`shasum -a 256` 的雜湊與它在手機上的路徑（收尾要用）。
3. **新版匯入空的資料庫**：
   - **確認備份仍是最新的**：結束舊版（`am force-stop`），取〈清掉 APP 的資料〉第一次執行那一項的指令，把手機上的資料庫檔雜湊跟 `device.sha256` 比對；那一項的「不比對，直接做第二次」分支與「不同時」的處置都不照做：比對一律跑，不同時照本項處置。這時手機上仍是使用者原本的資料。相同就往下。不同時（舊版為了匯出被打開過，`-wal`、`-shm` 多半會變），不覆寫 `backup/`：照〈備份使用者的資料〉「停掉 APP，逐檔拉回並和手機上的原檔比對」的拉法拉到新目錄 `<量測目錄>/backup-2/`，對它的副本跑 `content-queries.sql`，跟 `content-list.txt` 比對。內容相同就沿用 `backup/`；內容不同時，先把兩份內容清單的 diff 存檔並讀過：新增或改動的列只出現在舊版開啟時本來就會寫的表（附寫它的 `<檔>:<行>`）時，才以 `backup-2/` 為之後各步的備份與舊版那一邊，重新產生它的雜湊與內容清單，照〈備份使用者的資料〉「在手機上也放一份還原檔」推到手機上的子目錄 `backup-2/`；其他情形（資料變少、別的表變了）停下來，把 diff 給使用者，`backup/` 繼續當還原檔。採用 `backup-2/` 時，之後各步與它們引用的〈還原使用者的資料〉「把還原檔放回去」「逐行比對內容」裡的 `backup/`、`content-list.txt`、`device.sha256`（或 `backup.sha256`）與手機上的還原檔目錄，一律換成 `backup-2/` 那一套，包括「列出匯出格式含哪些資料」那一步格式外資料清單的舊版筆數、「比對」那一步程式碼區塊的 `cp` 來源，以及「逐行比對內容」比對不同時重新推送的來源；不換時，還原會把舊的備份蓋回去。
   - **裝上新版**：在 APP 專案的根目錄（使用者的工作樹，不是「裝回使用者原本的版本」建的那一份工作樹）先 `source <暫存目錄>/measure/env.sh`，再 `flutter build apk --debug`（APP 平常帶建置設定檔或 flavor 時照帶）、`flutter install --debug -d "$ANDROID_SERIAL"`；在舊版的工作樹裡跑會裝回舊版，往返就變成舊版比舊版，比對照樣通過。APP 已經裝著時，`flutter install` 先解除安裝舊版，資料庫跟著刪掉（flutter_tools `commands/install.dart` 的 `installApp` 預設 `uninstall = true`），輸出印 `Uninstalling old version`，記下。從這裡起手機上已經不是使用者原本的資料：之後任何一步（含「分辨實際遺失」之後的重做）都不回到備份那幾步，也不跑〈清掉 APP 的資料〉第一次執行的雜湊比對，那幾步會用手機上的內容覆寫 `backup/`、`device.sha256`。
   - **確認資料是空的**：`source <暫存目錄>/measure/env.sh`（`$APP_ID`、`$APP_DIR` 在這一份裡），跑 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell "run-as $APP_ID find $APP_DIR -type f"`，確認沒有 `db-files.txt` 裡的資料庫檔；還在時（解除安裝失敗），照〈清掉 APP 的資料〉第二次執行那一項用絕對路徑刪。再照 SKILL.md「啟動 APP」那一步，在同一個工作樹裡 `flutter run`，確認畫面上的資料是空的。把匯出檔照〈會遷移資料庫或大量寫入的建置與測試之前〉的「匯入檔」那一項放進 `/sdcard/Download/`，用 APP 的匯入功能匯入，匯入結果的筆數（匯入幾筆、略過幾筆與原因，畫面或 log 上的）記進交付紀錄。結束 `flutter run`、`am force-stop` 之後，先跑 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell "run-as $APP_ID find $APP_DIR -type f" > <量測目錄>/roundtrip/new-files.txt`，從中取出新版的資料庫檔（主檔、`-wal`、`-shm`），寫進 `<量測目錄>/roundtrip/new-db-files.txt`；再照〈備份使用者的資料〉「停掉 APP，逐檔拉回並和手機上的原檔比對」的拉法，把這些檔照相對路徑拉到 `<量測目錄>/roundtrip/new/`。
4. **列出匯出格式含哪些資料**：讀 `app-version.txt` 那一版（舊版）的匯出程式碼或格式規格，把匯出檔含哪些表與欄位寫進 `<量測目錄>/roundtrip/format-scope.txt`，每一項附 `<檔>:<行>` 與那一版的 commit；新版的匯出程式在這次改版裡可能改過，不能拿來判斷舊版寫出的檔含什麼。不在裡面的表與欄（借閱紀錄、使用者加的標記這類）是**格式本來不含**的資料：新版那一邊沒有，或由新版從其他欄位重建（重建出來的值在「分辨實際遺失」那一步的新版內部一致性檢查另外查），不放進比對查詢，另外列成 `<量測目錄>/roundtrip/format-excluded.txt`（**格式外資料清單**：每一列寫表或欄的名字、舊版的筆數與 `format-scope.txt` 的依據；舊版的筆數複製 `backup/` 的資料庫成副本，用 `sqlite3 -readonly <副本> 'SELECT COUNT(*) FROM <表>;'` 查），交付紀錄寫明往返之後這些資料不會留下。判成格式本來不含，依據只能是匯出格式的 `<檔>:<行>`；執行者自認「這張表不重要」不算。
5. **寫兩邊的查詢**：`<量測目錄>/roundtrip/old.sql` 與 `new.sql`，`format-scope.txt` 裡的每張表一組，兩邊輸出相同的欄、相同的順序，每一列開頭放表名，`ORDER BY` 輸出的每一欄（`ORDER BY 1, 2, …`：只排業務鍵時，識別碼與名稱相同的兩列順序不固定，diff 會印出假差異）；新版重新編號時，id 與外鍵不輸出，關聯表 join 回業務鍵（識別碼、名稱）再輸出；每張表另加一列 `SELECT '<表名>', COUNT(*) FROM <表>;`。排除時間戳（建立、修改、匯入時間）與衍生欄位（正規化過的搜尋欄、計數快取、排序用的鍵），排除了哪幾欄、各自的理由寫在查詢檔的註解，這就是比對欄位的紀錄。兩邊的 schema 不同（欄位改名、拆表）時，在查詢裡改寫成同一組輸出欄。
6. **比對**：用 `sqlite3 -readonly` 開副本，不開拉回來的檔（理由見〈備份使用者的資料〉的「從副本產生一份內容清單」）：

   ```bash
   R=<量測目錄>/roundtrip
   if mkdir "$R/old-copy" "$R/new-copy" &&                                       # 目錄已經存在時 mkdir 失敗，後面都不執行
      cp <量測目錄>/backup/<舊版資料庫的相對路徑>* "$R/old-copy/" &&              # 主檔與 -wal、-shm 一起複製
      cp "$R/new/<新版資料庫的相對路徑>"* "$R/new-copy/"; then
     sqlite3 -readonly "$R/old-copy/<舊版資料庫檔名>" < "$R/old.sql" > "$R/old.txt"
     sqlite3 -readonly "$R/new-copy/<新版資料庫檔名>" < "$R/new.sql" > "$R/new.txt"
     wc -l "$R/old.txt" "$R/new.txt"
     diff "$R/old.txt" "$R/new.txt" > "$R/diff.txt"; echo "diff exit=$?"
   else
     echo "副本目錄已經存在或複製失敗：換一個目錄名重跑，不覆寫"
   fi
   ```

   兩個資料庫的相對路徑與檔名在換資料庫套件時可能不同：舊版從 `db-files.txt` 取，新版從 `roundtrip/new-db-files.txt` 取；相對路徑是資料庫檔相對於 `$APP_DIR` 的路徑，`backup/` 與 `roundtrip/new/` 都照這個相對路徑存放。`diff exit=0`、而且兩個檔的行數都不是 0，才算相同；採用之前做一次正對照：把 `new.txt` 複製一份、刪掉其中一行，跟 `old.txt` diff，要印出那一行。
7. **分辨實際遺失**：比對查詢裡的表筆數不同、或 `diff.txt` 有行時，那幾行對應的資料是**實際遺失或被改寫**的資料。逐行對照匯入的 log 與匯入結果的略過原因，找出是哪幾筆、哪一條規則造成的。欄位值不同而匯入的程式刻意轉換的（附 `<檔>:<行>`），先對照改版之前的規格判斷這條規則對不對：判成對，才在兩邊的查詢裡把那一欄改成同一種寫法再比，不從比對拿掉；判成不對，照匯入的缺陷處理；判不了時，把差異與規則交給使用者。比對之外另跑兩項檢查，結果記進交付紀錄：
   - **新版內部的一致性**：同一件事記在兩張表時（書的借閱欄位與借閱紀錄表），對新版資料庫的副本寫一條查詢，列出兩邊對不上的列；格式外資料清單裡的表，新版應該從其他欄位重建或補寫的，也照這條查。新版只寫了其中一張表時，只跟舊版逐表比對的結果跟「格式本來不含」看起來一樣，所以要靠這條查詢分出來。
   - **新舊兩份匯出檔**：新版也匯出一份，拉回成 `<量測目錄>/roundtrip/export-new.<副檔名>`（重做時加 `-<n>`），記下它在手機上的路徑，跟 `export.<副檔名>` 逐筆比對；匯出檔帶著資料庫比對以外的欄位（原樣保存的欄位、時間的寫法）。時間時區、空欄位這類寫法不同而值相同的差異，先正規化成同一種寫法再比。其餘的是匯入的缺陷：把那幾筆與規則回報給使用者，修好之後從「新版匯入空的資料庫」的「裝上新版」那一項重做，之後的「確認資料是空的」與匯入、拉檔照做（「確認備份仍是最新的」不重做：手機上已經是匯入的結果）。重做時拉到 `roundtrip/new-<第幾次>/`，清單寫成 `new-files-<n>.txt`、`new-db-files-<n>.txt`，比對區塊的 `new-copy`、`old-copy`、`new.txt`、`diff.txt` 也加上 `-<n>`：沿用上一次的 `new/` 時，這次手機上沒有的 `-wal`、`-shm` 會留在目錄裡，被複製進副本，比對結果混進上一次的資料（推論，沒有實測）。`/sdcard/Download/` 裡這次推過的匯入檔沿用，`ls -l` 印出的大小要等於 `export.<副檔名>`。
8. **收尾**：手機上現在是新版與匯入的結果，不是使用者原本的資料：格式本來不含的那些表已經不在。有實際遺失時，照〈會遷移資料庫或大量寫入的建置與測試之前〉的「要還原時」還原。沒有遺失時，把格式外資料清單給使用者，問要留新版匯入的結果，還是還原成原本的資料與版本，回答記進交付紀錄；之後照同一節的「收尾」做（使用者選留新版時，跳過那一步「要不要裝回原本的版本」那一問）。舊版在手機上寫出的匯出檔（「舊版匯出」那一步記的路徑）、「匯入檔」那一項推進 `/sdcard/Download/` 的檔、新版匯出在手機上的檔（重做過時每一份都列）都含使用者的全部資料，跟 `/data/local/tmp/<applicationId>-measure/` 一起列給使用者，問過再用字面路徑刪；這一輪沒得到回答時，把這些路徑與刪除指令寫進給使用者的最後一則總結。

## 在使用者的真實資料上測會寫入的功能

`device-pitfalls.md`〈會寫入資料的點按〉要求用測試資料拍。使用者在這次對話裡要求在他自己的資料上測會寫入的功能（合併、拆分、歸還這類），或測試資料重現不出要驗的情形而使用者同意用真實資料時，照這一節做：每一項寫入做完都要證明資料回到原狀，回不去時從基準還原。這一節與上一節〈改版會重建或遷移資料庫時…〉用的是 adb、`run-as` 與 `sqlite3`，適用 Android 實機、資料存在 SQLite、可除錯的建置；iOS 模擬器沒有寫在這兩節。

1. **先拉基準**：照〈判斷要不要備份〉與〈備份使用者的資料〉做。`<量測目錄>/backup/`、`content-list.txt` 與手機上的 `/data/local/tmp/<applicationId>-measure/` 就是基準與還原檔。這個 session 稍早已經備份過時，先照往返那一節「確認備份仍是最新的」的比對確認手機上的資料仍等於備份；不同時（備份之後使用者自己寫過資料），不覆寫 `backup/`，基準另拉到 `<量測目錄>/baseline-<n>/`：重跑 `run-as … find` 列出現在的全部檔案，存成 `baseline-<n>/app-files.txt` 與 `db-files.txt`，照〈備份使用者的資料〉「停掉 APP，逐檔拉回並和手機上的原檔比對」的拉法拉檔，產生它自己的雜湊與內容清單（使用者在備份之後新建的檔，例如封面圖，要在這份檔案清單裡，從基準還原時才不會被當成新建的檔刪掉），推到手機上的新子目錄，從基準還原時用這一份：拿舊的備份還原，會抹掉使用者在備份之後寫的資料。之後各步用四個名字指基準：**基準目錄**、**基準清單**、**基準雜湊**與**手機上的還原檔目錄**。沒有另拉時，它們是 `backup/`、`content-list.txt`、`device.sha256` 與 `/data/local/tmp/<applicationId>-measure/`；另拉時，是 `baseline-<n>/`、它的內容清單、它的雜湊檔與推上去的新子目錄。用到的是哪一套，記進交付紀錄。比對查詢涵蓋的表二選一，選了哪一種記進交付紀錄：(a) 從受測函式的寫入路徑取，每張表附寫它的 `<檔>:<行>`（合併會改到項目本身與關聯表、歸還會改到借閱紀錄）；(b) 比對全部的表（受測的建置會遷移資料庫時，表清單與兩種查詢都對下面 `migrated/` 的副本取，遷移新增的表才在範圍裡；全文搜尋的影子表、快取表這類衍生表照往返那一節「寫兩邊的查詢」排除並寫出理由）：對基準目錄裡資料庫的副本跑 `sqlite3 -readonly <副本> .tables` 列出全部的表，每張表一條 `SELECT * FROM <表> ORDER BY 1, 2, …`（排序寫到輸出的每一欄）。兩種都不選時間戳欄。執行者沒查寫入路徑就沿用原本的 `content-queries.sql`，合併留下的關聯列這類殘留留在沒被查的表裡，比對照樣相同。查詢改過時，對基準目錄的副本重跑一次，重新產生基準清單。受測的建置會遷移資料庫時，遷移之後的內容跟 `content-list.txt` 本來就不同，每一項都會被判成復原不完整：先用受測的建置開一次、停掉，照「每項做完拉一份跟基準比對」的拉法拉一份到 `<量測目錄>/migrated/`，對它的副本跑同一份查詢（遷移改了欄位名時用 `content-queries-after.sql`）存成 `<量測目錄>/content-list-migrated.txt`，「每項做完拉一份跟基準比對」改跟這一份比；從基準還原時放回的仍是遷移前的備份，放回之後再開一次會重新遷移。
2. **每項做完拉一份跟基準比對**：一項寫入做完（含按「復原」或在 APP 裡做反向操作）、畫面停住之後，照〈還原使用者的資料〉「逐行比對內容」的拉法把資料庫檔（主檔、`-wal`、`-shm`）拉到 `<量測目錄>/after-<項目名>/`（`backup/` 以外的目錄），複製一份，用 `sqlite3 -readonly` 對副本跑「先拉基準」那一項定下的比對查詢，跟基準清單（受測的建置會遷移資料庫時，跟「先拉基準」那一項產生的 `content-list-migrated.txt`）逐行比對。相同才算這一項復原完整，比對結果與檔名記進交付紀錄。APP 開著時拉，三個檔不是同一刻拉的，可能多出或少了最後一次寫入（推論，沒有實測）：比對不同時，先結束 `flutter run` 並 `am force-stop` 再拉一次；仍然不同就照「復原失敗或要撤銷時從基準還原」還原。
3. **復原失敗或要撤銷時從基準還原**：結束 `flutter run`，再 `"${ADB:-adb}" -s "$ANDROID_SERIAL" shell am force-stop <applicationId>`。照〈還原使用者的資料〉「把還原檔放回去」把手機上的還原檔目錄（「先拉基準」那一項定的）裡的檔 `run-as cp` 回 APP 的資料目錄，不重裝（手機上是這次 `flutter run` 裝的版本，放回的是它讀的那幾個檔；殘留的 `-wal`、`-shm` 與新建的檔照那一步刪）。放回之後跑下面這一條，跟基準雜湊逐檔比對（`$APP_ID`、`$APP_DIR` 在 `<暫存目錄>/measure/env.sh`，先 `source` 它）：

   ```bash
   source <暫存目錄>/measure/env.sh
   "${ADB:-adb}" -s "$ANDROID_SERIAL" shell "run-as $APP_ID sh -c 'cd $APP_DIR && sha256sum <./相對路徑...>'"
   ```

   `<./相對路徑...>` 填基準雜湊檔裡列的每一個路徑。相同之後才重新 `flutter run`（SKILL.md「啟動 APP」那一步，改寫 `<暫存目錄>/env.sh`），啟動之後 `grep -c 'Uninstalling old version'` 這次的 log 要是 0；不是 0 時資料又被刪了，重做「復原失敗或要撤銷時從基準還原」；重做之後仍不是 0 時停下來，把 log 那一行給使用者。
4. **按提示列（SnackBar）上的動作（「復原」）**：先讀 APP 那支 SnackBar 的 `persist` 與 `duration`，記下 `<檔>:<行>`。較新的 Flutter 裡，帶動作的 SnackBar 沒有設 `persist` 時預設不逾時（3.41.3 的 `material/snack_bar.dart` 寫 `persist = persist ?? action != null`；從哪一版開始沒有核對，看 APP 用的 SDK 裡這一行），開著 TalkBack 時也不逾時；這時沒有時間壓力，照一般流程截圖確認再按。`persist` 是 false 時，提示列只停留 `duration` 那幾秒（實測的 APP 把帶動作的提示列設成 9 秒），agent 截一張圖、讀圖、決定下一步的一輪常比這段時間長：實測兩次都在讀圖時錯過了「復原」，兩次都只能從基準還原。所以觸發寫入與按動作鍵寫在同一次 shell 呼叫，中間不截圖、不讀圖；寫入鍵的座標在這次呼叫之前照 `device-pitfalls.md`〈會寫入資料的點按〉先截圖確認。動作鍵的位置不從截圖量，用 `uiautomator dump` 讀：Flutter 的語意節點會出現在 dump 裡，提示列的鍵以 `text` 或 `content-desc` 出現，`bounds` 是那顆鍵在實體像素上的左上角與右下角。

   ```bash
   source <暫存目錄>/env.sh
   $D tap <寫入鍵的 x> <寫入鍵的 y>        # 觸發寫入（邏輯座標）；不帶 SHOT：截圖前等的 1.2 秒算在提示列的停留時間裡
   "${ADB:-adb}" -s "$ANDROID_SERIAL" shell uiautomator dump /data/local/tmp/<applicationId>-ui.xml
   "${ADB:-adb}" -s "$ANDROID_SERIAL" exec-out cat /data/local/tmp/<applicationId>-ui.xml > <暫存目錄>/ui.xml
   c=$(grep -oE '<node [^>]*(text|content-desc)="<動作鍵的字>"[^>]*' <暫存目錄>/ui.xml | head -1 | sed -E 's/.*bounds="\[([0-9]+),([0-9]+)\]\[([0-9]+),([0-9]+)\]".*/\1 \2 \3 \4/' | awk 'NF==4{print int(($1+$3)/2), int(($2+$4)/2)}')
   if [ -n "$c" ]; then read x y <<< "$c"; "${ADB:-adb}" -s "$ANDROID_SERIAL" shell input tap "$x" "$y"; echo "tap $x $y"; else echo "dump 裡沒有<動作鍵的字>"; fi
   ```

   `<動作鍵的字>` 從 APP 的字串資源取目前語系的那一個（「復原」）。`drive.sh tap` 接受邏輯座標，`adb shell input tap` 接受實體像素，`bounds` 已經是實體像素，不再乘裝置像素比；`read x y <<<` 在 bash 與 zsh 都會把兩個數字分開（zsh 不切變數，見 `device-pitfalls.md`〈症狀與處置〉）。時間成本：`drive.sh tap` 先送喚醒鍵、啟動一次 `dart` 求值，再等 `$WAIT`（預設 0.8 秒）；`uiautomator dump` 本身要幾秒（沒有逐次計時）。這幾段加總要小於提示列的停留時間，所以中間不加任何等待或截圖；加總是否來得及，先拿一次不寫入的點按，對同一段指令用 `time { …; }` 計時一次再用；計時超過停留時間時，這一項不由 agent 按「復原」，請使用者在手機上按，或改測 APP 裡的反向操作。印出 `tap` 那一行之後截一張圖，確認提示列消失、畫面回到寫入前，再照「每項做完拉一份跟基準比對」比對；印出「dump 裡沒有」或沒有印出 `tap` 時（提示列已經消失、字不對、dump 失敗），不再補按，照「復原失敗或要撤銷時從基準還原」還原。`/data/local/tmp/<applicationId>-ui.xml` 含畫面上的文字（使用者的資料），在「收尾」那一步列出。
5. **收尾**：最後一項比對相同之後，照〈會遷移資料庫或大量寫入的建置與測試之前〉的「收尾」做：列出 `/data/local/tmp/<applicationId>-measure/`（含另拉的基準子目錄）與 `/data/local/tmp/<applicationId>-ui.xml`，問過再用字面路徑刪（沒得到回答時，路徑與刪除指令寫進給使用者的最後一則總結）；問使用者要不要裝回 `app-version.txt` 那一版；受測的建置遷移過資料庫時，另問要不要從基準還原成遷移前的資料。

## 另外裝一個套件名稱的測試版，不動使用者的 APP

要在裝著使用者 APP 的手機上跑會寫入資料、或結束時會解除安裝 APP 的測試（`integration_test`），又不想動到使用者的資料時，把測試建成另一個套件名稱（applicationId）的 APP，這一節叫它**測試版**。兩個 APP 各有自己的私有資料目錄（`/data/user/0/<套件名稱>/`）；公開儲存空間（例如 `Download/`）裡的檔，以及 APP 連到的雲端後端，兩個 APP 都讀寫得到，這一節不涵蓋。

本節用兩個名稱：`$APP_ID` 是使用者 APP 的套件名稱（〈開始之前：設備與變數〉的 `env.sh`）；**測試版的套件名稱**是「建置並確認套件名稱」那一步 `aapt2` 印出的字面值，之後每一步都照抄那個字面值，不自己拼。

**測試版只用 `flutter build apk` 建置，安裝、啟動、停止與解除安裝都用 adb 指令、寫測試版的套件名稱。** flutter 工具的其他指令可能停止、覆蓋或解除安裝使用者的 APP（依 Flutter 3.41.3 的 flutter_tools 原始碼，路徑相對於 `packages/flutter_tools/lib/src/`）：

- `flutter drive`：沒有帶 `--use-application-binary` 時，在建置之前就決定套件名稱。`build/app/outputs/flutter-apk/app-<模式>.apk`（有 flavor 時是 `app-<flavor>-<模式>.apk`）已經存在時讀這個舊 APK 的套件名稱，不存在時讀 `AndroidManifest.xml` 的 `package` 或 `build.gradle` 的 `namespace`（`android/application_package.dart`）；測試結束時，flutter 工具用這個名稱停止並解除安裝 APP（`drive/drive_service.dart` 的 `stop`；帶 `--keep-app-running` 時不呼叫 `stop`）。實測（Samsung SM-S9010、Android 16）：`build/` 裡留著上一次不帶 `-P` 建的 APK 時，跑 `flutter drive -P e2e=true`，裝上並跑完的是測試版，結束時手機的 log 記下 `cmd package 'uninstall' '<$APP_ID 的值>'`，使用者的 APP 連同資料被解除安裝。帶 `--use-application-binary <APK>` 時名稱取自那個 APK、不建置（`flutter_application_package.dart`），交給它測試版的 APK 時結束時解除安裝的是測試版；這條沒有實測，本節不用。
- `flutter test integration_test`：不接受 `-P`，只建得出 `$APP_ID` 的建置；在設備上跑時用同一套方式決定套件名稱，結束時同樣停止並解除安裝（`test/integration_test_device.dart`；看原始碼，沒有實測）。`build/` 裡是 `$APP_ID` 的 APK 或沒有 APK 時，被解除安裝的是使用者的 APP。
- `flutter run`：結束時不解除安裝。安裝與安裝失敗時的解除安裝重裝，對準建置之後從新 APK 重讀的名稱（`android/android_device.dart` 的 `startApp`），所以帶 `-P e2e=true` 時動到的是測試版；結束時停止 APP 用的是建置前決定的名稱（`resident_runner.dart`），`build/` 裡是 `$APP_ID` 的 APK、或沒有 APK 而名稱取自 manifest 時，被 force-stop 的是使用者的 APP（資料還在）。看原始碼，沒有實測。
- `flutter install`：不建置，不讀 `-P`，依模式（預設 release，`--debug` 時 debug）取 `build/` 裡對應的 APK，沒有這個檔時取 manifest 或 `namespace` 的名稱；手機上已經有這個名稱的 APP 時先解除安裝它再安裝，APK 不存在時解除安裝之後安裝失敗（`commands/install.dart`、`runner/flutter_command.dart` 的 `addBuildModeFlags`、`android/android_device.dart` 的 `_installApp`）。對應模式的 APK 是 `$APP_ID` 的建置或不存在時（跑完本節的流程之後通常沒有 `app-release.apk`），使用者的 APP 連同資料被解除安裝。看原始碼，沒有實測。
- 不帶 `-P` 的 `flutter run`：覆蓋安裝失敗時不看原因，接著解除安裝使用者的 APP 再重裝（`android/android_device.dart` 的 `installApp`；看原始碼，沒有實測）。手機上那一份是另一把金鑰簽的（商店版、設定了正式簽章的 release 版、別台主機建的 debug 版），或它的 versionCode 比這次建的高（安裝沒有帶允許降版的選項），覆蓋安裝都會失敗。

1. **改建置設定（先問使用者）**：在使用者專案的 `android/app/build.gradle`（或 `build.gradle.kts`）的 `defaultConfig` 裡加下面這一段，帶 gradle 屬性時才加後綴，平常的建置不受影響。改之前先問使用者，收尾時再問要不要還原。屬性名 `e2e` 與後綴 `.e2e` 是自取的，改名時後面指令裡的 `-P e2e=true` 一起改。專案用了依套件名稱註冊的設定（例如 `google-services.json`）時，加了後綴的建置可能失敗，停下來問使用者。

   ```groovy
   if (project.hasProperty("e2e")) {
       applicationIdSuffix = ".e2e"   // build.gradle.kts 的寫法相同
   }
   ```

2. **備份並記下使用者 APP 的安裝狀態（必做）**：照〈開始之前：設備與變數〉建好 `env.sh`，照〈判斷要不要備份〉與〈備份使用者的資料〉備份，再記下安裝狀態：

   ```bash
   source <暫存目錄>/measure/env.sh
   adb shell "dumpsys package ${APP_ID:?} | grep -E 'firstInstallTime|lastUpdateTime|versionCode'" > <量測目錄>/user-app-before.txt
   grep -c firstInstallTime= <量測目錄>/user-app-before.txt
   ```

   最後一行印出 0 時，使用者的 APP 沒裝或 `$APP_ID` 錯了，修好再跑。備份不能省：上面列的 `flutter drive`、`flutter test integration_test`、`flutter install` 只要有一條在這支手機上被執行，使用者的 APP 就可能被解除安裝，那時備份是唯一的退路。`run-as` 讀不到使用者的資料時（裝的是商店版或 release 版），照〈備份使用者的資料〉的「記下使用者原本裝的版本」停下來問使用者，不往下做。

3. **建置並確認套件名稱**：

   ```bash
   cd <APP 專案根目錄> && flutter build apk --debug -P e2e=true --target=integration_test/<測試檔>.dart
   <Android SDK>/build-tools/<版本>/aapt2 dump packagename build/app/outputs/flutter-apk/app-debug.apk
   <Android SDK>/build-tools/<版本>/aapt2 dump badging build/app/outputs/flutter-apk/app-debug.apk | grep launchable-activity
   ```

   `<測試檔>` 是要跑的 integration test，`<Android SDK>` 是 SDK 的目錄（macOS 預設 `~/Library/Android/sdk`），`<版本>` 取 `build-tools/` 底下任一個有 `aapt2` 的版本。`flutter build` 只在主機上建置、不連設備，不帶 `-d`。第二行印出的套件名稱跟 `$APP_ID` 不同、而且含 `.e2e`，才往下做；跟 `$APP_ID` 相同代表 `-P` 沒有套用，不安裝這個 APK。buildType 或 flavor 也帶後綴時，印出來的名稱會多一段（例如 `.e2e.debug`），之後照印出的字面值用；專案有 flavor 時建置另外帶 `--flavor <名稱>`，APK 的檔名是 `app-<名稱>-debug.apk`。第三行的 `name='…'` 是啟動用的 activity。

4. **安裝與啟動只對測試版下指令**：

   ```bash
   adb install -r -t <APK 的絕對路徑>                        # 上一步用 aapt2 查過的那一個檔
   adb reverse tcp:<port> tcp:<port>                          # 測試要把結果送回主機時
   adb shell am start -n <測試版的套件名稱>/<launchable-activity 的 name>
   ```

   這一次安裝照〈開始之前：設備與變數〉的事件紀錄記一行，寫出測試版的套件名稱；〈還原使用者的資料〉判斷「裝過建置」時，只算對 `$APP_ID` 的安裝。`am start` 之後，integration test 的 `main` 直接開始跑測試（實測），不需要 `flutter drive`；`flutter drive` 收結果用的 `reportData` 這時沒有人收，測試的結果由測試自己送出。實測的做法：主機上開一個 HTTP 服務，`<port>` 取主機上沒被佔用的埠，建置時用 `--dart-define=<變數名>=<port>` 傳給測試，`adb reverse` 之後測試連 `127.0.0.1:<port>` 送結果。主機收到測試的最後一筆結果才算跑完；主機在自己設定的時限內沒收到下一筆（時限依測試每一步要花的時間定，寫在腳本裡），或 `adb shell pidof <測試版的套件名稱>` 沒有輸出（測試的程序已經結束），算失敗，讀 `adb logcat -d` 找原因。

5. **收尾與核對**：

   ```bash
   adb uninstall <測試版的套件名稱>
   adb reverse --remove tcp:<port>
   adb shell "dumpsys package ${APP_ID:?} | grep -E 'firstInstallTime|lastUpdateTime|versionCode'" > <量測目錄>/user-app-after.txt
   diff <量測目錄>/user-app-before.txt <量測目錄>/user-app-after.txt && adb shell pm path "${APP_ID:?}"
   ```

   `diff` 沒有輸出、`pm path` 印出路徑，才算使用者的 APP 沒被動到。`diff` 有輸出或 `pm path` 沒有輸出時，使用者的 APP 被重裝或解除安裝了，照〈還原使用者的資料〉還原，並寫進給使用者的總結。「建置並確認套件名稱」那一步的 APK 這時是測試版，它改變的是下一次讀它的 flutter 指令對準哪個套件：`flutter install --debug` 裝上的是測試版；不帶 `-P` 的 `flutter drive` 與 `flutter test integration_test` 把 `$APP_ID` 的建置覆蓋安裝在使用者的 APP 上（覆蓋成功時資料還在；簽章或版本不合時先解除安裝再重裝），結束時解除安裝的是測試版。刪掉這個 APK 或重建成 `$APP_ID` 的建置之後，這兩個指令結束時解除安裝的就是使用者的 APP；帶 `-P` 時只有 `build/` 裡剛好是測試版 APK 才對準測試版，而指令不檢查那一份是誰留下的。所以處理這個 APK 保不住使用者的 APP，保住它的是這支手機上不跑沒有帶 `--use-application-binary` 的 `flutter drive`、`flutter test integration_test`（它沒有這個選項）與 `flutter install`（給使用者的總結寫出這一條）。收尾時跑一次不帶 `-P` 的 `flutter build apk --debug`（APP 平常帶 flavor 或建置設定檔時照帶），讓 `build/` 裡回到這個專案平常的建置；不刪檔：有 flavor 時 flutter 工具讀的檔名不同，照固定檔名刪會刪錯檔。「改建置設定」那一步的改動，問使用者要不要還原。

寫成腳本時，會改變設備上的套件或畫面的 adb 指令（`install`、`uninstall`、`am start`、`am force-stop`、`pm clear`，以及依座標的點按）集中在同一個函式。函式自己持有 `$APP_ID` 與預期的後綴，只接受以 `$APP_ID.e2e` 開頭、而且不等於 `$APP_ID` 的名稱，其他名稱一律中止腳本（例如 `case "$1" in "${APP_ID:?}") echo "拒絕：$1"; return 1;; "${APP_ID:?}".e2e|"${APP_ID:?}".e2e.*) ;; *) echo "拒絕：$1"; return 1;; esac`）；判斷的依據不取自 `aapt2` 印出的名稱，因為 `-P` 沒套用時那個名稱就是 `$APP_ID`。依座標點按之前，先確認前景是測試版：測試版閃退回到桌面之後，座標點按會落在使用者的 APP 或其他 APP 上。`adb shell dumpsys window | grep mCurrentFocus` 印出 `mCurrentFocus=Window{<雜湊> u0 <套件名稱>/<activity 類別名>}`。activity 類別名帶著 `$APP_ID` 的前綴，拿 `$APP_ID` 做子字串比對時兩個 APP 在前景都會命中；拿測試版名稱做子字串比對時，以它開頭的其他套件（另一個 `.e2e.debug` 建置）也會通過。所以用 `sed -n 's/.*Window{[^ ]* [^ ]* \([^/]*\)\/.*/\1/p'` 取出 `/` 前面那一段，跟測試版的套件名稱完整比對。多螢幕的手機可能印出好幾組（沒有實測），取出的不是剛好一行時中止，不點按。腳本裡的 `flutter` 指令只有 `build`。分散寫的話，改腳本的人可能在別處加一條 `flutter drive`，或對 `$APP_ID` 下指令，審查的人要逐行找才看得到。
