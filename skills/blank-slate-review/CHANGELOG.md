# blank-slate-review 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.1.0 — 新增：`references/subject-presets.md` 加〈預設四：規格對實作票集合〉，被審對象是依規格建出的一批實作票。階段 1 三張表為應有的實作單位、跨單位項目、實作時須自行決定的事項，並比對規格值與草圖值、domain 值域、「（未量）」的值。檔頭與〈自訂一組預設〉不再寫死組數；`SKILL.md` 的預設列舉同步。

**Version**: 1.0.1 — 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 1.0.0 — 初始建立。來源：一次個人 ERP 第一版用例的異源冷讀（獨立 session 只讀三份上游文件、推導 144 項、存檔後對照 14 份用例與 7 份資料契約，找出 16 項同源 reviewer 看不到的必修缺口），使用者裁示固化。內容：兩個角色（委託方／冷讀方）各四步、冷讀方形態判準與一次性條款、白名單自檢三問關卡、存檔關卡；`references/brief-template.md`（委託書每欄的理由、範本、一份填好的）、`references/subject-presets.md`（用例與資料契約、API 與同步協定、測試計畫三組預設加自訂法）、`templates/review-skeleton.md`（產出骨架，對照表在前、附加發現與範圍外獨立）、`examples/usecase-walkthrough.md`（該次實測的數字與前三項）。
