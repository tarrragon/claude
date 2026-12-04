# 與相鄰資產的交界

不確定某件事該由本 skill 還是相鄰資產處理時查本表。執行時不需要先讀。

| 相鄰資產 | 它管什麼 | 交界落在哪 |
|---|---|---|
| `foundation-design` skill | 地基入口與路由：接手模式的 token 盤點→命名→固化順序、特徵測試閘門、測試基座 | 建 token 層的人要交付什麼（齊不齊的判定、分層、加主題與拿掉陰影之前要留意什麼、來源格式、檢查）寫在本 skill 的 `references/design-system-token-layer.md`，`foundation-design` 的 UI 維度路由到它；從既有程式碼萃取 token 的順序仍照 `foundation-design`。元件契約只引用 token 名，不在契約裡歸納 token 階；step 2 的路徑 C 沿用其接手順序 |
| `impeccable` skill（或其他產生 DESIGN.md 的設計 skill） | 視覺方向：字型、色彩、整體風格與 DESIGN.md | token 的值由視覺方向決定；token 怎麼取名、分層、存在哪一份來源檔、怎麼檢查照本 skill 的 `references/design-system-token-layer.md`。DESIGN.md 帶 token 時算多一個讀取端，照該檔〈來源格式：平台原生寫法或 DTCG 檔〉選一份當來源；兩邊的取名建議衝突時照本 skill，選擇寫進專案的 L2 |
| `frontend-with-playwright` skill | 前端開發協議：DOM 結構先量再寫 CSS、CSS 與 JS 的分工、Playwright 驗證、重構 CSS 而不改外觀的比對流程 | 本 skill 的 Web 端驗收（`references/web-platform-notes.md`）要求量計算後樣式；快照比對的差異怎麼歸類、什麼時候退回，照它的 `references/refactor-without-visual-change.md` |
| `flutter-device-verification` skill | 在 Android 實機與 iOS 模擬器上操作 Flutter APP 並截圖：腳本換頁與點按、截圖當下記版本、要拍的狀態清單與交付紀錄、設備設定的還原 | 本 skill 的手機 APP 驗收（`references/mobile-platform-notes.md`〈驗收的證據〉）要求截圖帶版本、寫出沒拍到的狀態；拍攝與紀錄格式照它的流程。清單列的實機效能量測照它的 `references/profile-measurement.md` |
| `ux-design-evaluation` skill | 畫面級：狀態矩陣、gate、輸入、錯誤恢復、導航；回饋的時間門檻與通知形式由它判斷 | 本 skill 只管元件級契約。同一類失效在這裡寫成契約欄位（內容政策、空間不足策略）而非審查項；回饋契約的通道與狀態集來源由規格撰寫者查形態因素矩陣填寫，不重新判斷時間門檻。供使用者挑選的候選清單，列上要顯示哪些區分候選的屬性、候選跟既有對象的關係怎麼標，由審查畫面的人照它的 `references/candidate-selection-rows.md` 判斷；本 skill 填候選列的 slot 契約、內容政策與測試契約時，照那一份〈交給元件契約的值〉表引用它列出的值（區分屬性的 slot、關係標示或各屬性的比對標示、空間不足與字級放大時的處置、測試資料與斷言），不重新判斷哪些屬性要顯示 |
| 執法工具（Dart 專案為 `dart-style-guardian` skill；Web 專案為 Stylelint 或專案自寫的檢查，擋的寫法與正對照見 `references/design-system-token-layer.md`〈檢查：擋什麼、在哪裡擋、用什麼工具、例外怎麼寫、怎麼確認它在讀〉） | 抓裸值與寫死文字 | 原生元件直用的定義與判定權威在本 skill，不在執法工具——PostEdit hook 含八個 pattern 攔下新增的原生元件直用，但批次掃描腳本不偵測；判定與清點仍寫在本 skill 的 step-3〈原生元件禁用對照表〉。執法工具掃元件層、不掃組合層，所以它全綠仍可能重疊——容器缺件要靠本 skill 的判別問句抓 |
| `version-bootstrap` skill 地基波 | 編排 i18n → design-system → UX 審查 → 元件庫四塊的順序 | 本 skill 落在第三塊之後、第四塊之前；第四塊的前置 checkpoint 是〈契約齊全的定義〉 |

回到 `../SKILL.md`〈與相鄰資產的交界〉。
