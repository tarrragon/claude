# 為何需要單一入口：可發現性缺口的實例

> 何時讀：想知道為什麼即使本檔列出的四類載體（方法論／orchestration skill／執法工具／範本 skill）各自完整，仍需要本 skill 作為單一入口時讀本檔。執行 `foundation-design` 入口檔 `SKILL.md` 的正文流程時不需要先讀本檔。
>
> 同目錄：維度與產物欄位填法的延伸細則見 `dimension-product-notes.md`；接手他人專案的盤點流程見 `handoff-mode.md`；判斷標準的真實案例見 `examples.md`；流程層面的案例見 `examples-process.md`；症狀查表見 `troubleshooting.md`；相鄰資產的交界見 `adjacent-assets-boundary.md`。
>
> 溯源：`foundation-design` SKILL.md 全檔量測超出 skill-design-guide 第 2 層 5000 tokens 門檻時外移（2026-09-15），原文為入口檔〈本 skill 不做什麼〉節的一段敘事，內容逐字未改。四類載體表與其引導句於 2026-12-04 同由該節外移至本檔開頭，同為逐字搬移。
>
> 同目錄補列：盤點票、人工複核與降級模式的細則見 `inventory-ticket-review-and-degradation.md`；情境判定的依據見 `situation-judgment-notes.md`。

會需要這個入口，是因為那些權威散在四類載體：

| 載體 | 本框架的實例 | 它承擔什麼 |
|------|------------|-----------|
| 方法論 | 元件庫雙向約束方法論 | 定判斷標準 |
| orchestration skill | `version-bootstrap`（「建 Spec 骨架」與「地基波」兩步） | 在規劃流程的某一步編排 |
| 執法工具 | CI 的裸值檢查、專案的 PreToolUse guard | 掃描既成違規 |
| 範本 skill | `doc` 的 design-system spec 範本 | 提供產出物契約 |

各自完整，但沒有任何一處回答「地基這件事整體從哪開始」。主動查重的人讀過 orchestration skill 的章節標題、確認不重疊，仍會判定地基無人承接而重造一份。缺口在可發現性，不在能力。
