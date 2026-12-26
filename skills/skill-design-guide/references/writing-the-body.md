# 嚴禁清單 / Body 寫作 / 語言包目錄規範 / 版號規則 / Claude Code 特有功能 / 一則完整走查

> 何時讀：寫或修 SKILL.md 正文時——骨架、內容品質、什麼不該放進去、引用形式（skill 內用相對路徑、指向外部用指名身分）、字串替換與動態 context 注入。**亦由此進入**——`SKILL.md`〈發布前檢查清單〉的「結構」與「Body」兩組（尤其外部引用的 grep 檢查）；`creating-and-adopting-skills.md`〈Step 4：撰寫內容〉的 4c（寫 body）；`splitting-an-existing-skill.md` 的結構約定（拆完要照本檔的引用規則重寫指標）。
>
> 同目錄：frontmatter 與 description 在 `frontmatter-and-description.md`，新建流程與三類 bundled resource 的分工在 `creating-and-adopting-skills.md`，拆分程序在 `splitting-an-existing-skill.md`，工作流範本、自由度與預設值、問題排除在 `patterns-and-troubleshooting.md`，設計哲學在 `seeing-like-an-agent.md`；〈核心心法〉的前兩則與〈發布前檢查清單〉留在 `SKILL.md`。
>
> 溯源：自 SKILL.md 搬移（v1.6.0，因兩個官方門檻皆超標）。

本檔章節：〈嚴禁清單 — 什麼不該放進 Skill〉〈Body 寫作〉（內含〈外部引用：指名身分，不用檔案路徑〉）〈語言包目錄規範〉〈版號規則：發版時一次取號〉〈Claude Code 特有功能〉〈一則完整走查：兩個判斷標準只有一個附了可執行動作〉。

## 嚴禁清單 — 什麼不該放進 Skill

> **核心原則**：Skill 只放 AI agent 執行任務需要的東西，不放給人看的後設資訊。

### 禁止的檔案

| 禁止檔案 | 為何禁止 | 替代方案 |
|---------|---------|---------|
| `README.md`（任何層級，含 `references/` 子目錄） | 給人看的入口；AI 經 SKILL.md 進入，README 只是冗餘 | 資料夾用途透過檔名自說明，或在 SKILL.md「參考文件」段落索引 |
| `INSTALLATION_GUIDE.md` | 安裝是平台職責，非 skill 工作 | 放專案根目錄文件 |
| `QUICK_REFERENCE.md` | 與 SKILL.md 必有重複 | 直接寫進 SKILL.md 或 reference 檔 |
| `CHANGELOG.md` | **本專案不禁止**——見下方查證段 | 保留；版號住址與取號時點見本檔〈版號規則：發版時一次取號〉 |
| 設計過程紀錄 / 測試報告 | 開發 artifact，非 runtime 需要 | 放專案 worklog 系統 |

**Why**：SKILL.md 是 Claude 進入 skill 的唯一入口，與它平行的檔案若無路由訊號就不會被讀到，卻仍佔目錄的辨識成本；給人看而 AI 不會讀的文件屬此類。

**本表的官方依據到哪為止（2026-09-04 查證）**：官方 best-practices **未禁止**任何額外檔案，且明文相反——「Reference files, data, or documentation don't consume context tokens until actually read」「Bundle comprehensive resources: include complete API docs, extensive examples, large datasets; no context penalty until accessed」；其示範目錄即為 `SKILL.md` 與 `FORMS.md`／`reference.md`／`examples.md` 平鋪。故本表是**本地判斷**，理由是目錄辨識成本而非 context 成本，且僅對「AI 不會讀到的檔案」成立。

`CHANGELOG.md` 因此不在禁止之列：本專案的 skill 走 git 同步、有跨 consumer 版號協定（權威是 frontmatter 的 `metadata.version`，CHANGELOG 首條是必備的衍生住址，見本檔〈版號規則：發版時一次取號〉），它是該協定的載體而非給人看的附錄。本庫的 skill 一律帶著它，缺漏由 `skill-residue-check-hook.py` 在 SessionStart 掃出。

### 禁止的內容

| 禁止內容 | 為何禁止 |
|---------|---------|
| SKILL.md 內「When to Use This Skill」段落 | 觸發判斷靠 description（已在 system prompt），body 寫一次無效 |
| 時間敏感資訊（「2025 年 8 月前用舊 API」） | 改成「old patterns」段落。**禁的是效力有期限的內容，不是內容有時間戳**——標記查證時點的括號註（「（YYYY-MM-DD 查證）」）、檔尾 `Last Updated`、以及年份本身就是所指之一部分者（「2023-era kicker」）皆不在此列 |
| 同一資訊同時放 SKILL.md 與 reference | 重複會稀釋 grep 命中率；資訊只放一處 |

---

## Body 寫作

### SKILL.md 推薦骨架

```markdown
---
name: your-skill
description: [...]
---

# Your Skill Name

[一句話說明目的，不重述 description]

## Core Concepts / Workflow（必要）

[關鍵概念表 或 步驟清單。少用 prose、多用表格 / 列表]

## When to Read Which Reference（必要）

[路由表：什麼情境讀哪份 reference]

## Examples（建議）

[輸入 → 動作 → 輸出 的具體案例 1-3 則]

## Troubleshooting（建議）

[常見錯誤 → 原因 → 解法]
```

### 內容品質規則

| 規則 | 反例 → 正例 |
|------|------------|
| 具體可操作 | `Validate the data before proceeding.` → `Run python scripts/validate.py --input {filename}. If exit code != 0, see references/errors.md` |  <!-- skill-residue-exempt: 範例情境的示意路徑，非本專案實際檔案 -->
| 包含錯誤處理 | （只寫成功路徑） → 額外加 `## Common Issues` 段 |
| 重要指令前置 | 散落在中段 → 用 `## Important` / `## Critical` 標題 + 必要時重複 |
| 一致術語 | 混用「endpoint / URL / route」 → 全 skill 統一一個詞 |
| MCP 工具完整名稱 | `tool_name` → `ServerName:tool_name` |
| 避免模糊語言 | `Make sure to validate things properly` → `CRITICAL: Before X, verify A, B, C` |
| **不涵蓋的告示用固定前綴** | 五種寫法散落各處 → 一律以 `**不涵蓋**：` 起手 |
| 禁用詞（language-constraints.md 規則 2） | `文檔`、`數據`、`默認` 等 → 「文件」「資料」「預設」；`skill-banned-term-scan-hook.py` 對 `skill-sync` pull 後的用語回歸做掃描 |

**「不涵蓋」的告示要能被清點。** 一份檢查清單或一道腳本檢查有射程之外的東西時，必須明寫，否則讀者會把「走完全綠」讀成「已驗證」。而這類告示是修法過程中新增最多的一類內容——實測一份 skill 的四批修法共新增 5 處，**用了五種不同形式**（checkbox 內粗體、checkbox 內句尾、組層級獨立段、粗體標籤加表格新欄、表前單行），沒有共同字串，因此**既無法 grep 清點、讀者也建立不起辨識模式**，其中藏在八項清單第八項句尾的那則最容易漏讀。固定前綴讓 `grep -rn '不涵蓋'` 一次列出全部射程缺口。

### references/ 引用規則

| 規則 | 說明 |
|------|------|
| 一跳可達 | 每份 reference 在 SKILL.md 路由表都有自己的一列，讀者從入口一跳即到。**禁止的是「只能經由另一份 reference 才被發現的內容」，不是 reference 之間互相指路** |
| 路由訊號 | SKILL.md 必說明「什麼情境讀此檔」，否則 reference 形同孤兒 |
| 100+ 行且**被選段查閱**者加 TOC | 讓 Claude preview 時看到完整範圍。**被整份執行的 reference 不適用**——SKILL.md 明令「讀這一份再繼續」的那種，反正從頭讀到尾，目錄省不下東西。行數只是成本，決定要不要 TOC 的是讀取方式（實測同一條判斷標準在兩支 skill 上判出相反結果：一支 25 份誤報、一支 8 份真違規，差別只在這個維度） |
| 不重複 | 內容只放 SKILL.md 或 reference 之一，不兩處皆有 |

**為何是「一跳可達」而不是「禁止 A → B」。** 後者對本 skill 的六份 reference 全數判違規——每一份的檔頭都列了同目錄的其他五份，而那正是 `splitting-an-existing-skill.md`〈結構約定〉要求的產物。一條被自己的規範強制違反的規則不會被遵守，它只是讓真正的違規藏在六個偽陽性裡。

一跳可達把判斷標準移到**讀者的最短路徑**上，於是檔頭的「同目錄」與「亦由此進入」不再是違規：它們是橫向索引，指向的目標同樣在入口路由表裡，讀者要到那裡不必經過這一份。而某份 reference 若指到一個路由表沒有的檔案，那個檔案就只有經由它才會被發現，判違規——這才是原規則想擋的東西。列出候選的 `comm` 指令與判定方式見 `SKILL.md`〈發布前檢查清單〉的 Body 組。

> **skill 自身目錄內的 reference 用相對路徑**（`references/foo.md`），這是本表的適用範圍。**指向 skill 外部的東西見〈外部引用：指名身分，不用檔案路徑〉。**

### 外部引用：指名身分，不用檔案路徑

**要讀的資料一律以身分指名，不寫檔案路徑。**

| 引用對象 | 寫法 | 讀者如何取得 |
|---------|------|------------|
| 另一個 skill | `` `tdd` skill ``、`` `compositional-writing` skill 的字句層 keyword bank `` | Skill 工具以名字載入。指到某一節時，該節須在對方 SKILL.md 的路由中可被找到——否則讀者只能掃目錄，正是本節要取代的行為 |
| 方法論 | 元件庫雙向約束方法論 | 以標題檢索 |
| 規則 | 可觀測性規則、決策 trigger 綁定規則 | 以標題檢索 |

**Why**：路徑是「它現在放在哪」，名字是「它是什麼」。路徑會因框架改版而失效——實證：某次改版把 hook 自 `.claude/hooks/` 移入 `.claude/skills/<name>/hooks/`，所有以舊路徑註冊者全數失效。更根本的是機制錯配：skill 在本系統以名字載入，寫路徑等於叫讀者 cat 檔案，繞過既有載入機制。

**Consequence**：除了改版即斷，還會觸發 `skill-sync` 的可攜性閘門——宣告 `metadata.portable: true` 的 skill 若指名 `.claude/...` 路徑，push 會被中止並列出全部命中處（實證：兩份 skill 累計 25 處，被判為「指名他專案的檔案」）。

**Action**：寫外部引用前先做這一項檢查，**它是主判斷標準，底下的例外只是它的舉例**——

> **檢查項：這個路徑指向的是「它要操作的東西」，還是「讀者要去讀的東西」。** 前者合規，後者違規。

| 指向 | 形式 | 例 |
|------|------|-----|
| 它要操作的東西 | 保留檔名與欄位名（**介面規格**） | 「依賴回填至 `docs/proposals-tracking.yaml` 的 `depends_on`，下游檢查器讀該欄位」 |
| 讀者要去讀的東西 | 指名身分 | 「判斷標準見 `tdd` skill 的分層測試策略」 |

**先用這一項檢查判，判不了才查下列例外。** 實測一支 skill 的 24 個 `.claude/` 命中裡，**這一項檢查一次判定了 23 個**；而把例外清單放在這項檢查之前，會讓判定者先去比對四個類別、比對不上才回頭做這項檢查。

**以下例外，路徑是正當的**（同時命中多類時取義務較嚴者）：

1. **框架綁定工具講自己的主題**：`.claude/` 路徑就是該 skill 的操作對象而非閱讀材料時。判斷標準是**它對那個路徑做什麼**——讀寫該路徑下的檔案是它的功能本身，而不是叫讀者去讀那個檔。不列具名清單：成員資格會與成員自述脫節（實測有一份 skill 的 SKILL.md 自稱 `zero framework dependencies and works in any project`，而它同時是任何一份具名清單都會收的成員）。
2. **介面規格**：下游程式讀特定檔案的特定欄位時，泛稱會使契約不可驗證。此類須在鄰近處標明它是本框架的位置慣例、不是契約本身。
3. **路徑本身即被討論的對象**：如本節引述「hook 自 `.claude/hooks/` 移入⋯⋯」作為失效實證。此時路徑是舉例的內容，不是指向要讀的東西。
4. **hook 與 script 的溯源引用**：這類東西無法以名字載入（沒有 Skill 工具可用、也沒有標題可檢索），路徑是唯一可行的指名方式。寫路徑時給檔名即可，不必寫全路徑——`file-size-guardian-hook.py` 比 `.claude/hooks/file-size-guardian-hook.py` 更耐搬移。<!-- broken-link-exempt: 後者是本條規則的反例，刻意寫成全路徑 -->

5. **skill 內相對路徑補足前綴後的結果**：依下一段的規則把 `` `references/foo.md` `` 補成完整路徑時，產生的 `.claude/…` 寫法屬本類，不必再歸入前四類。**這一條是為了讓遵守下一段規則的產物不會在〈發布前檢查清單〉的 grep 檢查裡被判為「說不出屬於哪一類」。**

**skill 內相對路徑與外部路徑同形時，一律補足前綴。** `` `references/foo.md` `` 這種寫法在本 skill 目錄內指自己的 reference（合規），指到別的地方時則是斷掉的路徑——而**兩者字面完全相同**，讀者與 grep 檢查都分不出來（實測一份 skill 的 SKILL.md 寫 `` `references/agent-dispatch-template.md` ``，該檔實住 `.claude/references/`，而檢查清單的 grep 因為它不帶 `.claude/` 前綴也抓不到）。規則：**指自己目錄內的 reference 才可用裸相對路徑，其餘一律寫完整路徑或改指名**。

> 本節條文寫成後隨即套回本文件自身，抓到三處違規（Opinionated Defaults 的詳細版路由、延伸閱讀表兩列），已改為指名。**寫完條文與用條文掃過自己是兩個動作**，`SKILL.md`〈發布前檢查清單〉的 `comm` 與 grep 指令即為此而設。
>
> **但這一次的自我套用只跑了本節這一條規則。** 後續審查在同一份文件裡另抓到多處違反**其他**條文的地方（本節起手句原寫「三類例外」而底下實列四項、本檔 100+ 行卻無 TOC）。自我套用的單位不是「我剛寫的那一條」，是**這份文件的全部條文 × 這份文件的全部內容**；留下一句自我套用的宣告，會讓後續審查不再查這一節，其餘條文對它的違規因此拿到永久豁免。

## 語言包目錄規範

**原則：語言專屬的知識放在 skill 的語言包，不放在代理人定義，也不放在 `.claude/references/`。** 語言包是 skill 內依語言分開的 reference 檔，前例是 `asd-ste100`：`SKILL.md` 放不依附語言的通用核心，`references/` 放各語言的規則檔。

- **Why**：知識寫在代理人定義時，只有派到那個代理人才拿得到；派預設代理人，或由其他代理人執行時都送不到。放在 skill 時，任何能用 Skill 工具的執行者，都能依 description 載入。
- **Consequence**：同一份語言知識在代理人定義與 references 各留一份，就會各自修改，最後分歧。Go 的規範就發生過：代理人定義與 references 兩份之間，長度 15 字以上的行只有約五分之一逐字相同，兩份也互不指向。
- **Action**：新寫或搬移語言知識時，依下列各點決定位置與寫法。

**位置與命名**

| 項目 | 規範 |
|------|------|
| 語言包所在 | 承載該主題通用核心的 skill：`<主題 skill>/references/<語言>.md` |
| 語言名 | 小寫：`go`、`python`、`dart`、`flutter`。框架與語言分開成包（Flutter 專屬寫法放 `flutter.md`，Dart 語言本身的寫法放 `dart.md`） |
| 單一語言包超過第 2 層預算 | 依子題拆成 `references/<語言>-<子題>.md`（例：`flutter-state-management.md`），`<語言>.md` 留子題路由 |
| skill 名稱 | 不帶語言前綴。主題 skill 是語言中立的，語言前綴只會出現在語言包檔名上 |

**與通用核心的關係**

1. 通用核心（`SKILL.md`）只寫跨語言成立的判準，用 grep 查不到任何語言專屬的語法與 API 名稱。
2. 語言包只寫該語言怎麼落實核心的判準。每一節開頭指名它落實的是核心的哪一條，不把核心判準重寫一次。
3. `SKILL.md` 用一張〈語言包〉表列出現有的語言包：語言、檔名、何時讀。新增語言包時同一次變更補上這一列。
4. description 寫進各語言的名稱（例：Go、Python、Dart、Flutter），讓 description 比對時語言是可命中的觸發詞。

**送達條件（實測，Claude Code 2.1.335）**

子代理人能依 description 載入 skill，前提是 frontmatter 的 `tools` 包含 Skill（明列 Skill，或 tools 不設限）。`tools` 明列卻沒有 Skill 時，skill 清單不會送進子代理人的 context，子代理人也不會載入 skill。

| 子代理人 frontmatter | 依 description 載入 |
|---------------------|--------------------|
| `tools` 不設限，或明列 Skill | 會（7/7） |
| `tools` 明列，沒有 Skill | 不會（0/4），只會用 Read 翻找 |
| `tools` 沒有 Skill，但以 `skills:` 欄位指名 | 不需比對，啟動時即預載（2/2） |

所以用到語言包的代理人，定義中必須二選一：`tools` 加 Skill，或用 `skills:` 預載自己的主題 skill。定義正文只留一行路由，用身分指名 skill（「`code-quality` skill 的 Go 語言包」），不寫檔案路徑，理由見〈外部引用：指名身分，不用檔案路徑〉。

**現行語言包位置**

| 主題 skill | 語言包 | 來源 |
|-----------|-------|------|
| `code-quality`（程式碼品質的通用核心，與 `.claude/references/quality-common.md` 對應） | `go.md`、`python.md`、`dart.md`、`flutter.md`、`flutter-state-management.md` | Go 代理人的 Go 規範與 `quality-go.md`、`quality-python.md`、`quality-dart.md`、Flutter 代理人的技術知識庫、`dart-provider-architecture` |
| `domain-modeling`（不變式判準，由 `dart-domain-modeling` 拆出） | `dart.md` | `dart-domain-modeling` 的 copyWith、freezed 寫法 |
| `test-assertion-design` | `dart.md` | `dart-test-async-guardian` 的 tearDown 寫法 |

主題 skill 還不存在時，由第一個寫入語言包的變更建立它的 `SKILL.md` 骨架：通用核心與〈語言包〉表。

## 版號規則：發版時一次取號

**原則：版號的大小順序必須等於內容的包含順序。** 版號較大的版本，必須包含所有版號較小版本的變更。同步工具與讀者都依「版號較大即較新、較完整」判斷該取哪一份；這個前提一旦不成立，較大的版號會蓋掉較小版號才有的變更，而且外觀上看不出來。

**版號住址：一個權威，其餘是衍生。** 權威是 SKILL.md frontmatter 的 `metadata.version`；同步工具顯示的版號、sync-pull 解版號衝突時讀寫的版號都取這一處。衍生住址必須與權威相等：

| 衍生住址 | 何時存在 |
|---------|---------|
| `CHANGELOG.md` 最上方條目的行首 `**Version**:` | 每個 skill 都有，條目以行首 `**Version**: <版號>` 開頭 |
| `pyproject.toml` 的 `[project].version` | 帶 Python 套件的 skill |
| 套件 `__init__.py` 的 `__version__` | 套件有宣告時 |
| `.claude-plugin/plugin.json` 的 `version` | skills 目錄 plugin |

- **Why**：住址各自維護時，只改其中一處就會分歧，而且分歧讀起來都像合法版號。讀不同住址的工具會對同一個 skill 顯示不同版號，「內容變了、版號沒升」的推送警告也會讀到錯的那一份。
- **Consequence**：分歧或讀不出版號（缺 CHANGELOG、首條不是行首 `**Version**:`、檔案無法解析）都會讓框架測試 `lib/tests/test_skill_version_diff.py` 的真實目錄一致性檢查紅燈，合併閘門擋下。<!-- skill-residue-exempt: 路徑相對於 .claude/，檔案存在 -->
- **Action**：進版號時，權威與所有衍生住址在同一次變更中一起改。紅燈時以 `metadata.version` 為準補齊衍生住址。sync-pull 自動解版號衝突後只改 `metadata.version`，也會出現這種分歧，處置相同。

**外部格式：只有頂層 `version:` 的 skill。** 發佈庫裡由第三方維護的 skill（例如 impeccable）沿用來源專案的 frontmatter，版號寫在頂層 `version:`，沒有 `metadata.version`，也沒有 CHANGELOG。這種 skill 以頂層 `version:` 為權威，版號一致性檢查不比對衍生住址、不要求 CHANGELOG。

- **Why**：這些 skill 的內容以發佈庫為準。在本地補 `metadata.version` 或 CHANGELOG，本地就與發佈庫不同，同步報告會把它列為分歧；全新安裝與每次 pull 收到的又是沒有這兩處的原貌，檢查會一再紅燈。
- **Consequence**：判定只看「沒有 `metadata.version`、有頂層 `version:`」。兩者都沒有仍算缺權威而紅燈；有 `metadata.version` 就是本專案格式，缺 CHANGELOG 照樣紅燈。
- **Action**：不要為了消紅燈在外部格式的 skill 補 `metadata.version` 或 CHANGELOG。要在本地改這種 skill 時，改完照常推回發佈庫，版號只改頂層 `version:`。

**取號時點**：執行期不改任何版號檔，只在變更片段寫 `skill:` 行；發版時由 `changelog-assemble` 一次取號。

**適用範圍**：上述做法適用於框架主控方，即有 `docs/changelog.d/` 與發版組裝的 repo。沒有變更片段與發版組裝的專案（宣告為 skill 開發上游的 consumer，見 `.claude/skills/framework-issue/references/escalation-flow.md`〈例外：skill 開發上游〉），在 `skill-sync push` 之前進一號，權威與衍生住址一起改。這類專案不改版號就推送時，發佈庫會出現版號相同而內容不同的版本，主控方的組裝檢查攔不到這條路徑。

| 做法 | 後果 |
|------|------|
| 各票在執行期進號 | 版號檔重疊，不能併批，且先合併者的號可能較大 |
| 發版時一次取號 | 每個 skill 每版只進一號，內容包含順序等於版號順序 |

**Action**：

1. 執行期只寫片段。
2. 發版組裝時取號。
3. 組裝以 1 結束並列名時，補片段的 `skill:` 行後重跑。

**與批次合併的關係**：各票不改版號檔，改同一個 skill 的票不再因版號與 CHANGELOG 重疊。

## 版號規則：合併時才取號

已改為發版時一次取號，見上一節〈版號規則：發版時一次取號〉。

## Claude Code 特有功能

### 字串替換

| 變數 | 說明 | 範例 |
|------|------|------|
| `$ARGUMENTS` | 全部傳入參數 | `/fix-issue 123` → `$ARGUMENTS = "123"` |
| `$ARGUMENTS[N]` | 第 N 個（0-based） | `$ARGUMENTS[0]` 第一個 |
| `$N` | `$ARGUMENTS[N]` 簡寫 | `$0` 第一個 |

若 SKILL.md 沒寫 `$ARGUMENTS`，參數自動附加為 `ARGUMENTS: <value>`。

### 動態 context 注入（pre-process）

`` !`command` `` 在 skill 載入前執行 shell，Claude 只看到結果：

```markdown
## Pull request context

- PR diff: !`gh pr diff`
- Changed files: !`gh pr diff --name-only`
```

## 一則完整走查：兩個判斷標準只有一個附了可執行動作

本節與〈Claude Code 特有功能〉無關，示範的是把 `patterns-and-troubleshooting.md`〈Opinionated Defaults — 預設路徑引導正確做法〉那張判斷標準表套到一段既有條文上。對象是本 skill 自己的體量門檻。

| 階段 | 內容 |
|------|------|
| 原設計 | 表列兩個判斷標準「< 5k tokens（< 500 行）」，Action 寫「超過 500 行就外移」 |
| 套「有沒有多數情況下正確的路徑」這一項檢查 | 有——多數 skill 是繁中，行數對它失效 |
| 套「能不能改成自動檢查」這一項檢查 | 部分——`wc` 可量，但語言比例要人判 |
| 實際發生 | Action 只綁了行數，於是**只有行數生效**；一份 245 行、15,015 字元的 skill 全程通過 |
| 改後設計（第一次） | 兩個門檻都量、都給指令；字元門檻附語言換算表；並在條文中載明「本層無 hook 執法，依賴自查」 |
| 補完動作之後才暴露的問題 | 兩個門檻以「任一超標即外移」合併，於是**較嚴的那個永遠是實際生效的閘門**。對英文內容而言較嚴的是行數，而行數不量測任何體量——沉默的判斷標準補上動作後，反而變成主導的 |
| 改後設計（第二次） | 主判斷標準改為分段 token 估算直接比 5k，行數降為官方合規項；第 3 層補上單檔判斷標準 |

這一則的教訓可一般化：**當兩個判斷標準只有一個附了可執行動作，實際生效的永遠是有動作的那個**——而寫的人會以為兩個都在跑。

**而補上動作不是終點，還要回頭問合併規則。** 上表第一次修法只做了前半：兩個判斷標準都有動作之後，沒有人問過「兩個都在跑時，誰說了算」。合併規則若是 OR（任一超標即外移），生效的就永遠是較嚴的那個，另一個等於沒有；失效的判斷標準從沉默變成主導，而外觀上兩個都在跑。**修法清單裡凡是「補上缺的那一半」，都要接著問補完之後兩半怎麼合。**

> 完整論證、案例、反模式對照表見 Opinionated Default 設計原則的詳細版；通用設計原則見同名的速查規則。
