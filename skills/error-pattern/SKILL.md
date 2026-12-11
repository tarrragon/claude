---
name: error-pattern
description: "錯誤模式知識庫管理工具。Use for: (1) 查詢既有錯誤經驗和防護措施 (query), (2) 記錄新發現的錯誤模式和教訓 (add), (3) Ticket 開始前查詢歷史問題避免再犯, (4) 系統化管理錯誤學習經驗。Use when: user mentions error pattern, 錯誤模式, 教訓, 經驗記錄, 學習經驗, 防護措施, 錯誤紀錄, or needs to avoid recurring issues."
metadata:
  version: 1.13.2
---

# error-pattern SKILL

錯誤模式知識庫管理工具。查詢既有錯誤經驗，記錄新發現的錯誤模式。

## 指令

### `/error-pattern query <關鍵字> [--category <CAT>]`

查詢既有錯誤模式經驗。

**使用時機**：每個 Ticket 開始前

**參數**：
- `<關鍵字>`：搜尋詞（必填）
- `--category <CAT>`：依 category 目錄篩選結果（選填）。有效值：`PC`、`IMP`、`ARCH`、`CQ`、`DOC`、`TEST`、`PROC`。對應 `.claude/error-patterns/` 子目錄（`PC` → `process-compliance/`、`IMP` → `implementation/`、`ARCH` → `architecture/`、`CQ` → `code-quality/`、`DOC` → `documentation/`、`TEST` → `test/`、`PROC` → `process/`）。

**執行流程**：
1. **同義詞擴展**：比對 `references/synonym-map.md` 家族表（11 家族），若用戶關鍵字命中任一家族的同義詞，展開為該家族全部變體的 multi-term OR grep（如 `grep -rli "confabul\|fabricat\|幻覺\|虛構\|腦補"`）。未命中任何家族時使用原始關鍵字。
2. **搜尋範圍**：
   - 未指定 `--category`：搜尋 `.claude/error-patterns/` 全部子目錄
   - 指定 `--category PC`：僅搜尋 `.claude/error-patterns/process-compliance/`
3. 使用展開後的關鍵字匹配錯誤症狀、根因、解決方案
4. **結果排序**：有 YAML frontmatter（`id:`/`title:`/`severity:`）的檔案優先顯示摘要；無 frontmatter 的檔案依標題行顯示。`severity` 為 `unassessed`（或內文「風險等級」為「未評估」）的檔案不參與等級排序，排在有等級的結果之後，顯示為 `[severity: 未評估]`，不當成 low
5. 返回匹配的錯誤模式清單

**輸出格式**：
```
找到 N 個相關錯誤模式（共搜尋 M 檔）：
（命中率 > 30% 時追加提示：命中率 X%，建議加 --category 篩選縮小範圍）

--- 有 frontmatter 的結果（優先顯示）---

1. [PC-166] confabulation 觸發鏈與防護 [severity: high]
   - 症狀：簡短描述
   - 路徑：process-compliance/PC-166-...

--- 其餘結果 ---

2. [PC-147] ...（從標題行提取）
   - 路徑：process-compliance/PC-147-...

（無匹配時）
未找到相關錯誤模式。這可能是新發現的問題，請使用 /error-pattern add 記錄。
```

**`severity` 權威來源與更新時機**：內文「基本資訊」區塊的「風險等級」／「嚴重度」欄位是第一手判斷來源（撰寫當下對症狀實際後果的人工評估）；frontmatter `severity` 是供 `query` 排序/顯示讀取的同步鏡射欄位，兩者必須一致。更新時機：

- **新建立時**：撰寫「基本資訊」區塊的內文「風險等級」時，frontmatter `severity` 必須同時填入相同值，禁止 frontmatter 留預設 placeholder 或憑感覺快速填寫後不比對內文。
- **事後修訂內文風險等級時**：必須同步更新 frontmatter `severity`，否則 `query` 排序/顯示會呈現與內文判斷不一致的等級（PC-BAL 類漂移）。
- **禁止**片面只改 frontmatter `severity` 而不核對內文——frontmatter 是否正確以「是否忠實反映內文判斷」為準，不是獨立來源。

**frontmatter 不放專案票號欄位**：error-pattern 的 frontmatter 禁止寫 `source_ticket`、`source_tickets`、`related_tickets` 等記錄專案票號的欄位。理由：error-pattern 屬框架資產，會隨同步擴散到所有 consumer 專案，專案票號在他處無法解析（規則 8，見 `.claude/references/reference-stability-rules.md`）；現行歸屬判定也不讀這些欄位。違反的後果是票號隨同步外洩並成為永久失效引用。需要表達「某票與某 pattern 有關」時，改在該票的 ticket md 內引用 PC ID（如 `PC-166`）或 pattern 檔名，由票單向指向 pattern。

**frontmatter `related` 的 kind 標記**：`related` 同時用來記兩種關係，兩者對「對方要不要回指」的要求相反，所以每個條目用 `kind` 標明：

```yaml
related:
  - id: PC-BAL-012
    kind: sibling    # 同一問題的姊妹 pattern，必須雙向
  - id: IMP-046
    kind: citation   # 引用作為依據或背景，單向合法
  - PC-166           # 舊格式（純 ID），視為 unknown
```

| kind | 判別準則 | index 一致性 hook 的判定 |
|---|---|---|
| `sibling` | 兩則描述同一問題的不同面向或變體，讀者讀其中一則時也該讀另一則 | 對方未回指即報單向 WARNING，不看建立日期 |
| `citation` | 只是引用對方作為依據、背景或案例；對方不需要知道本則存在 | 單向合法，不報 |
| `unknown` | 舊格式純 ID、沒寫 `kind`、或 `kind` 的值不在上兩者中 | 沿用舊規則：兩則 `created` 相差 7 天內才報單向 |

判斷不了時問：「對方的讀者如果沒看到本則，會不會漏掉同一問題的另一半？」會就是 `sibling`，不會就是 `citation`。新增或修改 `related` 條目時一律寫 `kind`；舊條目不強制改寫，`unknown` 的行為與改版前相同。標成 `sibling` 時，同一次修改要在對方的 `related` 補上回指。

**存量現況**：上述不變式是新建與修訂時的目標，語料庫多數檔案尚未達標。遇到兩側不一致或缺值的既有檔案，先讀 `references/severity-inventory.md` 判定所屬類別（only_frontmatter／only_body／neither）與補值方向，不需重新論證。

### `/error-pattern add`

互動式記錄新發現的錯誤模式。

**使用時機**：發現新問題時

**執行流程**：

1. **選擇錯誤類別**（對應 `.claude/error-patterns/` 子目錄；步驟 7 配號傳的是前綴，不是目錄名）

   | 目錄 | 前綴 | 用途 |
   |---|---|---|
   | architecture | `ARCH` | 架構設計相關 |
   | code-quality | `CQ` | 程式碼品質相關 |
   | documentation | `DOC` | 文件相關 |
   | implementation | `IMP` | 實作 bug 相關 |
   | process | `PROC` | 跨階段流程問題（非流程合規類） |
   | process-compliance | `PC` | 流程合規相關 |
   | test | `TEST` | 測試相關 |

2. **輸入症狀描述**
   - 錯誤訊息特徵
   - 發生位置類型

3. **分析根因**
   - 為什麼會發生
   - 行為模式分析

4. **記錄解決方案**
   - 具體修復步驟
   - 程式碼範例（如適用）

5. **提出預防措施**
   - 如何避免再次發生
   - 相關 Hook 或檢查機制建議

5b. **標示 carrier**（不佔用後續步驟編號）：frontmatter 填 `carrier`，標示這條改進該落在哪個載體。依序問三問：
   - 規則：換任何執行者、任何語言，這條都要守嗎 -> `rule`
   - SKILL：由預設代理人執行這件事時，也需要這份知識嗎 -> `skill:<名稱>`；語言專屬寫法 -> `lang-pack:<skill>/<語言>`
   - 代理人：這段知識只在派這個代理人時才該生效嗎 -> `agent:<名稱>`
   - 三問都不成立 -> `none`（只當案例）

   值域：`rule`、`skill:<名稱>`、`lang-pack:<skill>/<語言>`、`agent:<名稱>`、`none`。存量 pattern 不回填。檢查：`uv run --script .claude/skills/error-pattern/lib/carrier_audit.py` 列出 carrier 已填、但目標載體文字不含該 pattern ID 的條目（有缺口 exit 1）。

6. **關聯 Ticket**
   - 輸入相關 Ticket 編號

6b. **可攜性判定**（不佔用後續步驟編號，須在步驟 7 配號之前）：判準沿用 `quality-baseline` 規則 6，替換專案名稱與檔案路徑後仍有意義才可攜。
   - **不可攜**：改寫到本專案的 `docs/`（分流依據見 `.claude/references/sync-mechanism-guide.md`〈5.3〉），不配號、不寫入 `.claude/`，步驟 7 以後全部不執行。
   - **可攜**：繼續步驟 7；步驟 10 產生收錄請求草稿。
   - 本專案的 `CLAUDE.md` 宣告為框架主控方時（角色判定見 `.claude/skills/framework-issue/references/escalation-flow.md`〈角色：主控方與 consumer〉），pattern 直接進 canonical，不執行步驟 10。判斷不了角色時寫 NeedsContext 上報，不自訂偵測方式。

7. **原子分配並保留來源前綴 ID**（跨專案共享框架必用，走原子版入口）
   - 呼叫 allocator 的 `allocate_and_reserve_pattern_id`：在鎖保護下把「決定編號」與
     「建立佔位檔」合併為單一原子操作。**取代**舊版 `allocate_pattern_id`（僅回傳
     預覽字串、不建檔、不持鎖，並行呼叫下有 TOCTOU 撞號風險）。在專案根目錄執行，
     第一個引數填步驟 1 表格的**前綴**（如 `PC`），填目錄名（如 `process-compliance`）
     會拋 `ValueError`；第二個引數填自己的代理人名稱：
     ```bash
     uv run --with pyyaml python -c '
     import subprocess, sys
     sys.path.insert(0, ".claude/skills/error-pattern/lib")
     from allocator import identify_project_code, allocate_and_reserve_pattern_id
     from pathlib import Path
     git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True,
                                     check=True).stdout.strip()
     main_root = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).parent
     proj = identify_project_code(".claude/error-patterns/_project-registry.yaml", str(main_root))
     print(allocate_and_reserve_pattern_id(sys.argv[1], ".claude", proj, reserved_by=sys.argv[2],
                                           tickets_root=main_root / "docs" / "work-logs"))
     ' PC <agent-name>
     ```
     `main_root` 是主 checkout 的根目錄：在主 checkout 執行時就是自己，在 worktree 執行時
     指回主 checkout。專案代號與票檔掃描都以它為準，所以 worktree 的目錄名不必登錄，
     其他線已登記在票上的編號也看得到（見下方〈多線並行〉）。
     輸出即佔位檔路徑；檔名（無 slug）即 pattern_id。必須經 `uv run --with pyyaml`
     執行：allocator 依賴 pyyaml，系統 python 通常沒有裝，會在 import 時失敗
     （`ModuleNotFoundError: No module named 'yaml'`）。
   - **佔位檔語意**：函式回傳時，`stub_path` 指向的檔案已實際建立於磁碟（`status:
     reserved` frontmatter + 標題 `(reserved - 內容待補)`）——編號在配號當下即被
     佔用，非僅回傳字串。任何後續並行呼叫的掃描必然看到此佔位檔，不會配出相同編號。
   - **佔位檔的 severity 兩面**：佔位檔已寫入 frontmatter `severity: unassessed` 與
     內文「基本資訊」的 `- **風險等級**: 未評估`，兩面一致，`severity_audit` 判為
     `unassessed`，不算單邊缺值。填入內容時兩面要一起改成實際等級；只改一面會被
     判為 `both_differ`。「未評估」不是等級，INDEX.md sync 照舊視為缺值並阻擋寫入。
   - **多線並行（多個 session 各在自己的 worktree 工作）**：在自己的 worktree 配號、填內容、
     sync，不在主 checkout 建檔或提交；配號後立刻把 ID 寫進自己的票，票等 pattern 合入後才
     complete。寫入位置、登記、預留號、撞號與 INDEX.md 索引的完整規則見
     `references/add-details.md`〈多線並行〉。
   - **接續動作**：拿到 `stub_path` 後，立即以 **Edit**（非 Write 新檔）把步驟
     2-6 蒐集的症狀/根因/解決方案/預防措施/關聯 Ticket 內容填入該檔案，取代佔位
     內容。佔位檔名（無 slug）即最終檔名，填妥後不改名：佔位檔尚未被 git 追蹤，
     不能用 `git mv`，Bash 的 `mv` 會被 `bash-write-boundary-guard` 擋下。
     **禁止**另外 Write 建立第二個新檔——編號已綁定 `stub_path`
     這個實體檔案，另建新檔會留下未清理的 reserved 空殼。
   - **非 POSIX 降級**：`fcntl`（POSIX 標準庫）不可用時，鎖機制輸出 stderr 警告
     並以無鎖模式續行配號（佔位檔仍會建立，僅失去並行防護）；此環境下應改為
     序列執行 `/error-pattern add`，避免並行呼叫撞號。
   - allocator 自動：以 git toplevel basename 自我識別專案代號 → 掃該專案前綴空間
     取最大號 +1（含既有檔案掃描與 pending ticket 文字引用掃描，flat 凍結 base
     不參與遞增）。
   - **禁止**手動指定 flat `<CATEGORY>-NNN`（凍結 base 不再新增，見編號章節）。

8. **同步 INDEX.md 索引**（取代舊版「手動更新 README.md 統計資訊」）
   - **順序要求（強制）：欄位補齊須早於 sync**。保守 upsert 只做「新增缺漏列」
     與「移除死連結列」，既有列逐字保留、不重新生成（見模組 docstring 保守
     upsert 核心約束）——一旦某檔案以佔位符（風險等級／來源版本缺漏）首次被
     sync 寫入索引列，預設的 sync 不會覆寫既有列，且會回報「已與現況一致，無需
     更新」，看似正常卻讓佔位符留在索引裡。故步驟 7 接續動作（Edit 填入實際內容）
     **必須先完成**，再執行本步驟。
   - **既有列的刷新路徑**：佔位符已寫進索引時，補齊檔案內文後執行
     `uv run .claude/skills/error-pattern/lib/readme_index.py sync --write --refresh`。
     先 `--dry-run --refresh` 看 diff 再寫入；改哪些格見 `references/add-details.md`〈既有列的刷新路徑〉。
   - 寫入新錯誤記錄檔案並確認「基本資訊」表已填妥後，執行 CLI 做保守 upsert
     （只新增本次新建 pattern 的索引列與清掉死連結列，既有列一律不動）：
     `uv run .claude/skills/error-pattern/lib/readme_index.py sync --write`
     ——`--write` 模式預設會先執行缺漏欄位檢查，偵測到即阻擋寫入（回傳
     非 0）並印出缺漏檔案清單；確有正當理由需以佔位符建立時，加
     `--allow-placeholder` 逃生閥略過此檢查。`--dry-run`（預設）僅印警告不阻擋。
   - 需在程式中呼叫時，等效的 Python API 見 `references/add-details.md`〈步驟 8 的 Python API〉；
     該片段只能放進 `.py` 檔執行，不能以 heredoc 或 `python -c` 執行。
   - **禁止**手動編輯 INDEX.md 的「現有模式」表格資料列（結構化內容由工具生成，
     見 structured-content-generation 原則）；新增列的風險等級一律取自檔案內文
     「基本資訊」區塊，**不取自 frontmatter `severity`**（曾診斷出兩者分歧，
     全量覆核並同步兩者後，`readme_index.extract_row` 維持讀內文
     的既有設計不變——內文是第一手來源，frontmatter 是同步鏡射，讀哪一份理論
     上結果相同，維持讀內文可省一次「若未來又漂移」的防呆成本）。

9. **對應系統條目（`system-misjudgment` skill）**
   - 新 pattern 的症狀若涉及「判讀者對某個系統的行為想錯」（例：把環境故障讀成程式缺陷、把觀測工具漏行讀成事件不存在），查 `system-misjudgment` skill 的系統索引表：該系統檔已有對應條目就補充或修正，沒有就新增七欄條目，來源欄放本 pattern 的 ID；不屬任何現有系統則新增系統檔。
   - 與步驟 8 無順序依賴，但須在回報完成前執行。與系統行為判讀無關的 pattern（純流程、文件、命名類）略過本步驟。
   - incident-responder 結論與實機驗證出現的誤判同樣適用，見 `system-misjudgment` skill 的〈持續更新〉。

10. **產生收錄請求草稿**（僅 consumer 的可攜 pattern；步驟 8 完成、索引列已寫入後執行）
   - 執行：`uv run --script .claude/skills/error-pattern/lib/intake_draft.py .claude/error-patterns/<目錄>/<檔名>.md`。草稿印到 stdout，格式唯一定義處是 `.claude/skills/framework-issue/references/content-intake-request.md`。
   - 區塊 4 的替換測試保留 `<...>` 佔位，由執行者填一句理由。INDEX.md 無該列或 carrier 未填時工具 exit 1 並在 stderr 報缺項，補齊後重跑。
   - 經 framework-issue skill 把草稿開成 issue；開出後以 Edit 在該 pattern 的 frontmatter 寫入 `upstream_issue: <issue 號>`。存量 pattern 不回填。

**輸出**：步驟 7 的分類檔案（`<CATEGORY>-<PROJ>-NNN.md`，即最終檔名）與步驟 8 同步的 INDEX.md 索引列。步驟 8 不檢查 `status`，佔位檔未填就 sync 會產生空殼列，見 `references/add-details.md`〈輸出與步驟 8 的相容性〉。

### `/error-pattern list`

列出所有已記錄的錯誤模式。

**輸出格式**：
```
錯誤模式知識庫統計：

implementation (5)
├─ [IMP-008] Bash 工作目錄污染
├─ [IMP-MON-003] 貪婪字串替換誤中 URL 子字串
└─ ...

process-compliance (12)
├─ [PC-040] 派發前未寫 Context Bundle
├─ [PC-V1-001] sync-push 未知參數被當 commit message
└─ ...
```

---

## 錯誤編號規則

### Category 前綴（依目錄）

| 類別目錄 | 前綴 | 凍結 base 範例 |
|---|---|---|
| architecture | ARCH | ARCH-001 |
| code-quality | CQ | CQ-001 |
| documentation | DOC | DOC-001 |
| implementation | IMP | IMP-001 |
| process | PROC | PROC-001 |
| process-compliance | PC | PC-001 |
| test | TEST | TEST-001 |

### 來源前綴（跨專案共享框架必用）

本框架透過共享 repo 同步至多個專案。為防多專案併發分配同號碰撞，**新增任何
category 的 error-pattern 一律使用來源前綴格式**：

```
<CATEGORY>-<PROJ>-NNN     例：PC-V1-001、IMP-APP-003、ARCH-SCLK-002
```

- 既有 flat `<CATEGORY>-NNN` 為**凍結 canonical base**，原樣保留、不再新增 flat 號。
- `<PROJ>` 取自 `.claude/error-patterns/_project-registry.yaml`（tooling 以 git
  toplevel basename 對應 `dir` 欄自動取得）。
- 完整規則（凍結語意、協議字串豁免、canonical 升格、dedup、rejected options）見
  `.claude/methodologies/error-pattern-numbering-methodology.md`。

> **單一專案使用本框架時**：無碰撞風險，可沿用 flat `<CATEGORY>-NNN`。來源前綴僅在
> 多專案共享同步情境強制。

---

## 整合到工作流程

### Ticket 模板整合

在 Ticket 中加入：
```markdown
## 參考既有錯誤模式
<!-- 執行 /error-pattern query 後填寫 -->
- [ ] 已查詢既有模式
- 匹配模式：[編號] 或「無匹配 - 新發現模式」
```

### Worklog 整合

在工作日誌中記錄：
```markdown
## 錯誤模式學習
- 發現新模式：[編號] 錯誤名稱
- 參考既有模式：[編號] 錯誤名稱
```

---

## 上游狀態比對（sync-pull 結束摘要）

consumer 的 sync-pull 結束摘要會列出本地與上游 error-patterns 的比對（`lib/upstream_status.py`，分已收錄／同號不同內容／已回報／待回報四類）。各類判準與後續動作見 `references/upstream-status.md`。框架主控方不執行 sync-pull 取得框架，不經過本比對。

---

## 檔案位置

| 檔案 | 用途 |
|---|---|
| `.claude/error-patterns/INDEX.md` | 知識庫索引（README.md 為散文說明） |
| `.claude/error-patterns/{category}/*.md` | 各分類錯誤模式檔案 |

---

版本紀錄在同目錄的 `CHANGELOG.md`。
