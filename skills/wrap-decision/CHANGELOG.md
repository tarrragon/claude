# wrap-decision 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 2.26.1（2026-12-26）— 本版變更：

- **選項空間閘門補四項觸發特徵**：時程與納入與否的選項、轉述他方的選項、票面或規格寫死的選項集、含數字門檻的選項（附量測來源，沒有就寫「無量測依據」），列出前先跑 WRAP W 階段；`askuserquestion-rules` 同步。多線協作中交主控裁定的選項要標明是否已跑 W 階段，沒有標明的由主控提問前先跑（`parallel-dispatch`〈分線時線的義務（強制）〉第 13 條）。
- **版本回退警告改送模型**：`wrap-skill-yaml-consistency-hook` 偵測到版本低於 HEAD 時，警告改以 PreToolUse 的 `additionalContext` 輸出（原為 exit 0 加 stderr，模型看不到），仍不阻擋。同時移除未使用的匯入與 `pyyaml` 相依宣告。

**Version**: 2.26.0 — 觸發表新增「被閘門或權限擋下」「可行性提問」兩列（兩次事件中本 skill 存在而未被叫用，觸發表無對應情境）；Step 0 的「環境」一項補使用環境數（機器、repo、session）與同步需求；W 階段新增〈先窮舉，再查決策者的紀錄〉：先以窮舉式問法列舉（推薦式問法的回答收斂到推薦項），再查決策者的 blog、事後檢討與實測補取捨，查詢工具不可用時照常進行，附專案落地指標（portability-allow）。為守 5,000 tokens 門檻：A 階段〈10/10/10 規則、核心優先事項對齊、提案系統對接〉逐字移入 `references/detailed-techniques.md`，SKILL.md 留一行路由；〈清單類答案的來源核對〉〈R.2 事實宣稱驗證〉〈悖論識別檢查清單〉三段壓縮，細節原已在 `references/source-verification.md`、`references/pm-checklist.md`、`references/anti-paternalism.md`。

**Version**: 2.25.1 — 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 2.25.0 — `source-verification.md`〈案例：程式內建分類樹的名稱錯誤與核對〉的事實改正：來源之間寫法不同的 6 處，比對的是新樹與維基百科，不是綱目表與維基百科（757–759 在綱目表與維基百科都合列成一條，差異來自新樹取了詳表的逐號類名）。

**Version**: 2.24.0 — `source-verification.md` 檔尾的版本紀錄補 2.4.0 一行，記 2.23.0 在〈核對的最低要求〉第 6 項「改正既有資料之前，查使用者資料的引用」補的種子資料與資料遷移；2.23.0 改了這份檔，檔尾的紀錄沒有跟上。同一檔〈歸哪一類〉：找不到任何定義者、改照第二列時，第二列的名稱斷言沒有產品規格可取預期值，改取專案負責人確認過的清單；觸發時機的第一項（新增或改動）寫明判成第一列就照本節核對，第三項改成清單內容沒有改動、只改到或引用所在的檔案時才看訊號（原本跟第一項重疊，改動既有清單時讀不出要一律核對還是看訊號）；第一個訊號「寫不出哪一頁」補上沒有頁碼的來源改看取用日期與版本標記（原本照第 1 項記了取用日期的清單也會命中）。找不到定義者時的預期值寫明要取負責人逐筆確認、跟資料檔分開存放的清單；負責人只確認資料檔本身時，名稱斷言只抓得到偏離現狀的改動，紀錄要寫明。第三項觸發的「所在的檔案」改寫成「改到清單所在檔案的其他部分，或在別的程式碼裡引用這份清單」（探針讀出兩種意思）。SKILL.md 路由表 source-verification 那一列的授權觸發從「內建進公開散布的程式之前」改成「放在公開散布的程式裡或程式改變散布方式時」，跟 2.22.0 改過的正文一致。觸發時機另補：改動既有清單時，已有第 5 項「紀錄可重做」的紀錄、而重新取得的定義者文件跟紀錄裡的雜湊相同時，改動的幾筆逐筆核對、其餘用第 2 項留下的比對腳本重跑，沒有紀錄、雜湊不同或沒有留下腳本時整份核對；每次發版前比一次定義者的版本（定義者出新版而專案不知道時，跟進那一項永遠不會觸發），沒有版本可比的清單照「沒有第 5 項紀錄」整份核對，〈執行時機〉同步補這一項；第三項看訊號時提交紀錄寫出查了哪幾個訊號與結果；訊號最前面加「資料檔旁邊沒有第 5 項的紀錄」（LLM 產生的清單常附看似正確的出處）。找不到定義者時，紀錄寫出負責人那份清單的產生方式，從資料檔複製的照只確認資料檔處理；審查段的「讓逐項核對可以不做的判定」補上找不到定義者。〈執行時機〉那一條照觸發時機改成三種情形分開寫。授權一節的段標改成〈公開散布含內建代碼表的程式：發布者的授權〉，跟路由列、公開頁一致。只寫項次的引用（第 1、2、3、5 項）補上項名。

**Version**: 2.23.0 — `source-verification.md`〈核對的最低要求〉第 6 項補一句：種子資料只在建立資料庫時寫入，已經建好資料庫的安裝不因資料檔改了而更新，只改資料檔而名稱斷言全過時已安裝的使用者仍是舊名稱，改正出貨給已安裝的使用者要經過資料遷移，第 6 項的清單是它的輸入（drift 只在新建資料庫時呼叫 `onCreate`，sqflite 只在舊版本為 0 時呼叫）。

**Version**: 2.22.0 — 審查 2.21.0 之後的修訂。`source-verification.md`：案例改正事實（第一次比對是解析還不完整時的比對而非抽樣，76 是正規化之後的相符數；來源之間寫法不同的處數與疑似錯字的歸屬；取捨規則補「類名以發布者為準、維基只找解析錯誤」與「合列時取詳表」；檔頭寫的是另一個版次）；「結構測試」改名「形狀測試」並在案例裡定義；〈哪些內建資料要逐項核對〉產品自訂那一列改成名稱的預期值取自產品規格，並補判斷的痕跡、混合欄位與判斷不出來時照外部標準核對；觸發時機加發布者出新版或交換對象改用新版；〈核對的最低要求〉補版次選擇（對照交換對象實際使用的那一版）、部分比對的結果不決定要不要做完整核對、產品刻意偏離的位置逐處記下、紀錄放在資料旁邊且只放定位資訊；名稱斷言的預期值取自產生資料時沒用到的來源；新增〈內建進公開散布的程式時，查發布者的授權〉（留意項，判斷不出來時交給負責人）；引用 Step 時寫出步驟名；空號與交替類目附定義；Source 列出兩則案例。「參考資料」換成「內建代碼表」（術語探針三份第一個想到的都是文末的參考來源清單），節名〈內建代碼表的核對〉〈內建代碼表的測試：精確筆數與名稱斷言〉跟著改；授權一節補找不到條款時紀錄寫什麼。之後審查追加：授權改成強制執行並寫成護欄（只有授權明文涵蓋且引條款原句時照做、照做時履行授權義務，其餘判定含不受保護一律列給負責人）、觸發補程式改變散布方式、依據要指出這個發布者的條款；第一列擴成「產品以外的一方定義」（含同組織其他系統）；全集合稱內建清單、外部定義的部分稱內建代碼表；判斷不出來時找不到定義者的出口；審查查判成產品自訂的依據；版次無人決定或多個交換對象時列給負責人；機器可讀檔原樣轉入時以逐筆比對原檔取代第二份轉錄；改名與同碼改指涉的定義；新增第 6 項改正既有資料之前查使用者資料的引用（含只存在裝置上的情形）；〈可略過〉排除內建代碼表；案例補版次未確認、名稱不同的筆數未分改名與改指涉；`pm-checklist.md` 加一項、`project-integration/source-verification.md` 指回正規層；description 加內建代碼表相關觸發詞。SKILL.md 的那一句改寫成不帶術語的描述，路由表補內建代碼表與授權。

**Version**: 2.21.0 — `source-verification.md` 新增案例「程式內建分類樹的名稱錯誤與核對」（AI agent 產生的三層圖書分類樹名稱錯了約半年，測試只驗節點數範圍與上層存在）與〈內建參考資料的核對〉：哪些內建資料要逐項對權威來源核對（判斷依據是正確性由外部發布者還是產品自己決定）、沒對過來源的訊號、核對的最低要求（發布者原始文件、逐項而非抽樣宣稱、第二份獨立轉錄、不一致時先定規則再套用、疑似錯字不自己改正）、測試加抽樣名稱斷言與精確筆數。〈核心原則〉補適用範圍，〈執行時機〉〈反模式〉各補對應項；〈與 SKILL 的關係〉刪掉跟現行 SKILL.md 不一致的引文。SKILL.md〈清單類答案的來源核對〉補一句內建參考資料也算清單。

**Version**: 2.20.0 — principle 卡 `evaluation-unit-before-severity` 照本體同步：「先問兩邊評的是不是同一個對象，再問誰對」改成「先確認兩邊評的是不是同一個對象，再判斷哪一邊對」，`detailed-techniques.md` 轉述同一條規則的那一句跟著改成「先確認」。判斷標準與處置沒有改。

**Version**: 2.19.0 — `premortem-workflow.md` 的「不逐項機械提問」改成「不照清單逐項提問」：原句講的是呆板地照清單問，改寫成實際的做法。流程沒有改。

**Version**: 2.18.0 — 內文的優化、在線、補丁依所指換成台灣用語（最佳化、強化、改善；線上、在線上、同時執行；修補、修補檔、更新檔）。

**Version**: 2.17.1 — `hooks/wrap-skill-yaml-consistency-hook.py` 只保留 AC3（Version 非回退，警告放行）：刪除 AC1 signal orphan、AC2 keyword orphan、AC4 映射檔存在性與解析，以及 `load_alignment`、`ALIGNMENT_REL_PATH`。映射檔位於 project-integration、不隨同步發佈，原 AC1/AC2 在 consumer 從未執行，缺檔分支反而對編輯 SKILL.md 與 wrap-triggers.yaml 輸出無關提示。AC3 檢查呼叫例外時改為 stderr 與 logger.error 後放行

**Version**: 2.17.0 — SKILL.md 從約 5,088 tokens 收斂到 5k 以內：「與 requirement-protocol 的分工邊界」與「與其他決策類 Skill 的關係」兩節逐字移到 `references/detailed-techniques.md`，主文各留一行路由（前者在 Step 0 節末，後者在參考文件表的 detailed-techniques 一列）。兩節都只在分不清該用哪個 skill 時才需要。二元處置取捨一節不動，因為它是判斷標準的權威來源

**Version**: 2.16.1 — premortem-workflow 的否定起手句（「不是 X、是 Y」）改成重點先行，核心概念移到句首、被否定的一半留作句尾對照，語意不變

**Version**: 2.16.0（2026-10-19）— tripwire hook 依職責拆為 `hooks/tripwire/` 套件（config、state、signals、render），hook 檔只留流程組裝；狀態檔依 payload 的 session_id 分檔，並清理過期的他 session 狀態檔；警示改走 `additionalContext`；S1 訊號改認 Agent，以 PostToolUseFailure 為失敗來源；票號改從 Agent payload 推導，推不出時不顯示空的 Ticket 欄位；框架標記改為在開頭數行內比對行首，非使用者回合不計入限制性關鍵詞；清掉套件內的專案層路徑與票號，符合 portable 宣告。

**Version**: 2.15.1 — 〈與其他決策類 Skill 的關係〉補 system-design 一列：它決定範圍與時機，WRAP 處理個別決定；延後項目的觸發指標是絆腳索的輸入

**Version**: 2.15.0 — 錨點確認補第三錨點「評估單位」（實例還是模式；嚴重性在單位固定並量過普及度之後才給），推導在 detailed-techniques.md 新子節，principle 卡 evaluation-unit-before-severity（case：同一個發現當句子評是校對、當形態評是 33 篇的規範問題）；pm-checklist 1.3.0 同步；iterative-research 首次標號 1.0.0；hooks 硬路徑加 portability-allow 註記

**Version**: 2.14.1 — 反轉 2.14.0 對 reference 檔尾的處理：本 skill 九份 reference 有七份帶自己的 Last Updated / Version 註記，逐條對照後 13 條裡 11 條不在本 CHANGELOG（本檔只回溯到 2.1.0），那是各 reference 的歷史不是重複。「版本住 CHANGELOG」管的是 SKILL.md，套到 reference 層會掉歷史。還原 claim-quick-wrap 的 2.0.0 註記，pm-checklist 補 1.2.0 對齊註記

**Version**: 2.14.0 — pm-checklist.md 對齊 SKILL.md：五個月未動（內嵌版號停在 1.1.0 / 2026-04-16），缺 Step 0 整道閘門、W 的假設層級／三類涵蓋／方案關聯性、R 的搜尋範圍校準／清單逐項核對／事實宣稱驗證、A 前置的工具選擇四問、A 的 10/10/10 與悖論識別五條、P 的早期警訊與自我暴露；快速模式補 Step 0；自測表 6 項擴為 10 項（門檻 7/10）。claim-quick-wrap.md 與 pm-checklist.md 移除內嵌 Last Updated / Version 檔尾，版本住 CHANGELOG

**Version**: 2.13.2 — 2.13.1 接回的三張卡改用反引號路徑（`references/principles/x.md`）而非超連結，與 premortem-workflow 指 premortem-klein 的既有慣例一致：這三張是外部理論摘要、沒有也不該有 report 對應，超連結進鏡像會成斷鏈

**Version**: 2.13.1 — principles/ 三張卡（benevolent-paternalism、four-villains、voss-influence-transparency）自 8/18 建立以來零入連，各接回檔頭指名的宿主段：前兩張接 anti-paternalism.md 的檢查 2 與自我暴露段（含學術依據列），four-villains 接 detailed-techniques.md 開頭

**Version**: 2.13.0 — 體量收斂：SKILL.md 全檔 10,507 tokens（門檻 5,000 的 2.10 倍）收斂至 4,954 tokens。做法：(1) 移除全站 markdown 表格的對齊留白（純格式，不影響渲染），單此項省約 1,145 tokens；(2)「二元處置取捨」節的完整 Why/Consequence 論證與兩則實證、Step 0「為什麼必須在 W 之前」與「反模式偵測」完整版移至 `references/detailed-techniques.md` 新增章節，SKILL.md 保留核心定義 + Action + 路由；(3) 觸發條件表、W/R/A/P 各階段表格與段落逐句壓縮為核心問句 + 速查表，移除與 references 重複的展開說明。全部 references 交叉引用逐條驗證可達（無斷鏈），H2 章節數與結構不變（10 節）。Portable skill，收斂後需 skill-sync push。
**Version**: 2.12.0 — 補記 2.11.0 之後累積但未 bump 版號的變更（版號未動使發佈庫與本庫的內容分歧無法由版號察覺）。`hooks/wrap-skill-yaml-consistency-hook.py` 的「映射檔不存在」錯誤訊息改為內嵌最小可用範例（兩個頂層必要欄位 + 佔位符），原訊息叫讀者「見 SKILL.md」，但映射檔的 schema 只寫在映射檔自身的檔頭註解裡——也就是缺失的那個檔案內，指向外部文件無法自救。另 `hooks/wrap-decision-tripwire-hook.py` 移除註解與 docstring 內的專案 ticket ID，訊號判定行為未變

**Version**: 2.11.0 — `pseudo-widen-guard.md`、`source-verification.md` 因內容通用（實讀後判定不含專案特定耦合）由 `references/project-integration/` 提升至正規 references 層；「假設層級多元性」「清單類答案的來源核對」兩節補上直接引用；「參考文件」通用表新增兩檔條目；合併發佈庫的 lint 基線清理（v2.10.1）：4 個純文字 code fence 補上 `text` 語言標示（MD040）、「假設層級多元性」的粗體命題併入下一段（MD036）

**Version**: 2.10.3 — 版本紀錄搬到同目錄的 `CHANGELOG.md`。skill 是 runtime 整份載入的檔案，而沒有任何規則要求任何人讀版本紀錄，留在 SKILL.md 等於每次叫用都付一次無效讀取。SKILL.md 末尾留一行指過去，版號的兩個住址改成「CHANGELOG.md 最上面那一條 + frontmatter 的 metadata.version」。skill 的指令內容一個字都沒改。

**Version**: 2.10.2 — 術語校正：判準全數改為判斷標準（動作修飾語縮為「X 標準」、狀態義改為「X 條件」）。判準的語域在哲學與教育評量、工程讀者解析不了——五份低階模型探針一致回報非通用

**Version**: 2.10.1 — lint 基線清理：7 個純文字 code fence（決策樹、檢查清單、反向搜尋表模板）補上 text 語言標示（MD040）；「假設層級多元性」的粗體命題併入下一段，不再是獨立的粗體段落（MD036）；爬梯子法的「教訓」改用表格自己的語意層名（身邊 / 同領域）取代「第 N 層」編號（REF1）。

**Version**: 2.10.0 — 「二元處置取捨」項識別特徵擴充至涵蓋設計選型類的副作用取捨（候選方案在不同維度上代價方向相反，如強度高者風險亦高），未新增第二列判斷標準；新增「適用對象不限處置類」子節說明處置類與設計選型類共享同一失效機制；Why/Consequence/Action 三明示同步擴寫；新增設計選型類實證段（案例敘事改描述性標籤，不引用專案層級 ticket ID，依規則 8 全禁原則）

**Version**: 2.9.0 — 「二元處置取捨」節補一則權威標註：本節為該判斷標準的 substance 權威來源，專案端提問規則的「選項空間檢查」節為對應落地版本，消除兩節間逐字重複的 Why/Consequence/實證段

**Version**: 2.8.0 — 移植 blog 分支獨有演化（來源：blog 分支 2.4.0 + 2.5.0 合併）：觸發條件表新增「不可逆 / 時間壓力」「利害關係人衝突」兩項；新增「快速+模式」定義（原僅見於觸發條件表值，未定義語意）；參考文件表補 `claim-quick-wrap.md`（原 canonical 已有該檔但未被引用，至今 orphan）；絆腳索類型表新增「基礎設施累積型」（escalation 連續 2+ 次、每次加一層工具 / 檔案 / 流程而 anchor 未曾明說時，亮 anchor 一次按其重定 apparatus 份量）。
**Version**: 2.7.0 — 觸發條件表新增「二元處置取捨」項（入場閘門：處置類選項未經 W 階段產出即不得呈現），並補與既有結論錨定（3.2）的邊界說明——3.2 是 WRAP 內部自我檢查，本項是 WRAP 之前的入場閘門。
**Version**: 2.6.0 — Step 0 資料充足度閘門新增「與 requirement-protocol 的分工邊界」子節：三機制（WRAP Step 0 / premortem context 閘門 / requirement-protocol）受眾與問題對照表 + 共用原則（一次一問、互為前置不重複），requirement-protocol 反向交叉引用同步（源自外部 premortem skill context 充足度閘門）。
**Version**: 2.5.0 — P 階段「行前預想」新增「每個預想失敗原因配早期警訊」條款：可觀測訊號（非模糊感覺）+ 需跨 session 監測時包裝為監測 ticket 綁 trigger（決策 trigger 綁定規則：合法 trigger 限 ticket ID）（源自外部 premortem skill early warning signals）。
**Version**: 2.4.0 — 新增完整 premortem 流程（`references/premortem-workflow.md`）：failure-reason 並行深挖 + 三分綜合報告，銜接 P 階段簡化三問與理論依據 `principles/premortem-klein.md`；description 補觸發詞（premortem/事前驗屍/壓力測試計畫等）。
**Version**: 2.3.0 — 觸發條件新增 4 項決策路徑層干擾（CLI 自動駕駛（autopilot） / 既有結論錨定（Anchor） / 草率改規則 / 多步驟成功率盲點）；既有觸發條件不變動（向後相容）。
**Version**: 2.2.0 — 觸發條件新增反思深度質疑（reflection_depth_challenge）說明，含與被困住語意的差異。
**Version**: 2.1.0 — 新增多輪迭代查詢方法論（W）+ 反向驗證範本（R）+ 悖論識別檢查清單（A）+ 自我暴露偏好實踐（P）+ 2 個新 references（iterative-research / anti-paternalism）。
**Source**: 《零偏見決斷法》(Decisive) — Chip Heath & Dan Heath
