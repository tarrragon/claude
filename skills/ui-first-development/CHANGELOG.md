# ui-first-development 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.2.0（2026-12-05）— 依異源冷讀修正，並補規格後檢查。新增〈規格完成後的對照檢查〉（數值出處、估值不當定值、形態差異、世界規則對草圖、決策記錄對草圖、草圖沒畫到），token 與元件規格完成時各跑一次、定稿前總檢；新增〈下游發現問題時的回退〉表。〈全程〉加步驟 11 對照總檢、13 設計定稿（整套簽核與定稿紀錄）；交接改為先以 `doc` 建提案再進 `version-bootstrap`。步驟 4 寫明 impeccable 的停點（只到記錄方向）、FINISH 行加註、`DESIGN.md` 改在首次建置完成時寫；新增沿用原型分支（`foundation-design` 接手模式萃取）。步驟 6 改為逐頁；步驟 7 回寫來源加「畫草圖時偏離已寫決策」；步驟 9 產物落點 `design/ux-review/`；技術選型寫明輸入替代與產物落點；設計中途新增需求補三個分支；步驟 0 加 README 需求清單。案例檔加現行步號欄。

**Version**: 1.1.0（2026-12-05）— 依多輪審查修正。順序改依 `version-bootstrap` 地基波：token → UX 審查 → 元件契約（UX 審查原寫為並行）；i18n 在步驟 1 問語言範圍、實作留給地基波。新增步驟 12 交接：設計定稿後從 `version-bootstrap` 第一步產提案、spec、UC、紅燈測試與票，取代原本直接進 `tdd`。技術選型改走 `saas-tech-selection` 技術維度；平台與框架改在步驟 1 由 impeccable init 確定。入口判定加「交付形態未定」與「既有專案後續版本」兩列，適用起點限新專案或新產品面。步驟 4 產物加 `DESIGN.md`，並寫明 token SPEC 是數值單一來源。步驟 5 的多裝置並列加上條件（多裝置、code-led）；合併回合寫明 target。步驟 6 的狀態清單改由畫面狀態矩陣挑選，並改指向 new-work〈Extend an existing surface〉（原寫成不存在的 extend 指令）。移除步驟 0 兩條框架工具的繞道。標明 `design/decisions/` 落點、補記格式與頁面清單位置是本 skill 的約定。案例檔改名為 `references/case-study.md`，不含專案名。

**Version**: 1.0.0（2026-12-05）— 新建：UI 先行開發流程編排。入口判定（與 `saas-tech-selection`、`version-bootstrap` 分流）、全程 12 步與各步使用者檢查點、使用情境三問、形態因素矩陣於頁面清單階段提案、版型回合區分版面與輸入機制、選定草圖自暫存區複製保存、回饋回寫三處同步、設計中途新增需求分流。附實證案例檔（1.1.0 改名為 `references/case-study.md`）。
