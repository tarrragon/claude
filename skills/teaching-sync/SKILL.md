---
name: teaching-sync
description: "實作端 → blog 的經驗送件：撞牆、設計時的教學缺口、blog 端要求的實作驗證，一律去專案細節寫成材料，送到公開 blog issue，並回覆 blog 端的更正留言；不直接修改 blog repo。觸發詞：teaching-sync、教學同步、撞牆記錄、challenge、教學缺口、blog sync、blog 送件、經驗回饋 blog、blog 更正。Use when: 實作撞牆、教學覆蓋不足、經驗值得寫成 blog 材料、blog 端要求實作驗證、blog 端回報材料有誤。"
license: MIT
metadata:
  version: 3.2.1
  category: knowledge-management
---

# Teaching Sync — 實作端送件與更正

任何專案（實作端）把值得寫成 blog 文章的經驗送到公開的 `tarrragon/blog` issue，並回覆 blog 端對材料的更正留言。文章由 blog session 依 issue 撰寫，寫完後 close。

**本 skill 不修改 blog repo**：不對 blog repo 做 checkout、commit、merge、push。

- **Why**：blog 的寫作規則只在 cwd 為 blog repo 的 session 載入。實作端 session 直接改 blog 並推送，等於繞過這些規則。
- **Consequence**：文章品質與 blog 端規範脫鉤，blog 端看不到改動來源，也無從回報差異。
- **Action**：實作端只產出材料、發 issue、回覆留言；寫作交給 blog session。

## 指令總覽

| 情境 | 指令 | 產出 |
|------|------|------|
| 經驗值得寫成文章 | `submit` | 公開 blog issue |
| 實作撞牆（bug、效能、設計困難） | `challenge` | 材料 → `submit` |
| UC／spec 設計時發現 blog 未涵蓋 | `design-gap` | 每個缺口一份材料 → `submit` |
| blog 端要求實作驗證 | `need-impl` | 本專案建票驗證 → 結果寫成材料 → `submit` 或 `correct` |
| blog 端回報材料有誤 | `correct` | 附核對來源的回覆留言 |

`challenge`、`design-gap`、`need-impl` 只決定材料怎麼產出，送出一律走 `submit` 的關卡。

## 指令

### `/teaching-sync submit` — 送經驗材料到 blog issue

把值得寫成 blog 文章的經驗，去掉專案細節後送到公開的 `tarrragon/blog` issue。blog session 以 `gh issue list` 查待寫題目，寫成文章後 close。本指令只發 issue，不寫 blog repo。

**觸發**：用戶下指令要記錄，或記錄經驗時判斷「讀者照文章重做，學得到嗎」答是。這句問句以本節為正本，其他文件引用本節，不另寫判準。

**為何關卡放在送出前**：blog 是公開 repo，issue 公開後刪除收不回（可能已被索引）。材料由送件端去細節，送件命令在發出前檢查，命中即拒送。

**流程**：

1. 複製 `templates/blog-material.md` 寫材料：每條主張附身分（實測／讀碼推論／未驗證）、條件（平台、版本、N、量測點）與重現指令位置，並寫一行「換名測試：」說明把專案名換掉後本文為何仍成立
2. 先跑 `--dry-run` 看關卡結果，取得用戶同意後再正式送件（公開 issue 收不回）：

   ```bash
   uv run --no-project .claude/skills/teaching-sync/scripts/submit_material.py <材料檔> --dry-run
   uv run --no-project .claude/skills/teaching-sync/scripts/submit_material.py <材料檔> --source-ticket <來源票 ID>
   ```

3. 送件成功後，命令把 `blog 送件：tarrragon/blog#N` 回寫到來源票的 Solution；公開 issue 不帶來源票與專案識別。之後 blog 端在 issue 留言回報差異時，以來源票記錄的 issue 號找回

回寫之後，命令會附帶列出本專案既有送件的待回覆更正（issue 號與則數），依 `/teaching-sync correct` 處理；0 則時不列，留言讀取失敗時在 stderr 印「待回覆更正：未查」，兩者都不影響結束碼。回寫失敗時同樣查詢。

「本專案」指執行命令時 cwd 所在的 repo：回寫由 ticket CLI 在 cwd 執行，送件紀錄就在該 repo，材料檔放在別的 repo 不影響查詢對象。

**同標題拒送**：送出前比對 `tarrragon/blog` 的 issue 標題（含已 close，去頭尾空白後逐字比對，最近 1000 筆，超過時 stderr 註明），已有同標題時不送出，結束碼 1，stderr 印 issue 號與回寫來源票的命令；確實要另開一則時改標題。`--dry-run` 不呼叫 gh，不做這項。

**送出前關卡**（任一道不通過即拒送，列出行號與類別，結束碼 1）：

| 關卡 | 檢查內容 |
|------|---------|
| 來源專案名判定 | 材料位於 cwd 以外的 repo，或自動偵測到的名稱是單一詞（如 `app`、`claude`，無法與一般用字區分）時，須以 `--project-name` 指定來源專案名；實際收集到的名稱印在 stderr |
| 機械掃描 | 全文經 NFKC 正規化（全形轉半形）並移除零寬字元後比對，跨行亦可命中。來源專案名（git toplevel 目錄名、主 checkout 目錄名、origin remote 的 repo 名，另可用 `--project-name` 追加；多詞名稱依分隔符與駝峰拆詞，`acme_shop`、`acme shop`、`AcmeShop` 皆擋；單一詞以詞界比對）、本機路徑（`/Users/`、`/home/`、`/private/`、`/opt/`、`/Volumes/`、`/mnt/`、`~/`、`C:\`）、ticket ID、非 blog 的 repo 名（`tarrragon/` 下非 blog 的 repo、github／gitlab 等程式碼託管主機上的 owner/repo、帶 `.git` 或 `#N` 的裸 owner/repo）、email（網域最後一段以字母開頭，`node@20.1.0` 這類套件版本不算）、user@host（含 IPv4 主機）、SSH URL、會觸發 blog Action 的字樣（`@claude`，不分大小寫）。中文緊鄰時同樣判定 |
| 換名測試自檢句 | 內文須有 `換名測試：<說明>` 一行 |
| 身分欄位 | 每條主張的 `- 身分：` 須為 實測／讀碼推論／未驗證 之一；`##` 至 `####` 的 `主張 N` 標題到下一個主張標題之間沒有身分行即拒送；範本原樣送出會被擋 |
| frontmatter | 須以 `---` 結尾；`title`、`form`、`topic`、`category` 皆非空且不是範本佔位字（`<…>`），值外層成對引號會去除；後三者轉為 `form:<值>` 等標籤，送出前只建立 blog repo 不存在的標籤（不分大小寫比對），既有標籤不改寫 |

**降級**：gh 未安裝、未登入或無網路時不送出，stderr 印原因，結束碼 3。gh 可用但標籤清單或 issue 清單讀不到、建標籤或建 issue 失敗時結束碼 5；建 issue 時沒拿到 gh 的結果（例如逾時）同為 5，訊息註明結果不明，先到 issue 清單確認再重跑。issue 已建立但回寫來源票失敗時結束碼 4，stderr 印手動回寫的命令。

### `/teaching-sync correct` — 回覆 blog 端的更正留言

blog 端寫文章時發現材料與事實不符，會在 issue 留言回報差異。本指令找回自己送出的 issue、列出還沒回覆的留言，核對後回覆。

**為何要附核對來源**：送件端的一手資料可能就是錯的，回覆「已更正」之前要回到原始碼或量測檔重新核對；沒有來源的回覆只是重複材料裡的說法。

**流程**：

1. 列出待回覆的留言。命令會掃票面上 `submit` 回寫的 `blog 送件：tarrragon/blog#N` 行來找 issue；「待回覆」指最後一則自己的回覆之後的留言，更正以外的留言（例：已發佈通知）也算。自己的回覆指最後一個非空行就是回覆標記的留言，引述（`> ` 開頭）或行內夾帶的標記不算。標記由第 3 步的 `reply` 自動附在留言結尾。不經 `reply` 發出的回覆沒有標記，會被列為待回覆。兩類留言不計入待回覆，只在該 issue 之下列則數：觸發 Action 的留言（去開頭空白後以 `@claude` 開頭，不分大小寫）與 Action 回覆（作者為 `claude` 或 `claude[bot]`）；不計入的內容仍要看過，Action 可能指出材料有誤。兩端可能共用同一個 gh 登入，所以帳號只用來認 Action，不用來分辨兩端的人：

   ```bash
   uv run --no-project .claude/skills/teaching-sync/scripts/correction.py list
   ```

2. 逐則回到原始碼或量測檔核對。材料錯了就更正一手文件，或建票交後續處理
3. 附核對來源回覆：

   ```bash
   uv run --no-project .claude/skills/teaching-sync/scripts/correction.py reply <issue 號> --source <檔案>#<段名> --body "<回覆內容>"
   ```

**回覆前關卡**（結束碼 1）：

| 關卡 | 檢查內容 |
|------|---------|
| 送件紀錄 | issue 號要在本專案票面的送件紀錄裡 |
| 回覆內容 | `--body` 去空白後不可為空 |
| 核對來源 | `--source` 指向的檔案要存在（路徑相對 repo 根），且解析符號連結後仍在 repo 內；`.md`、`.markdown` 檔（副檔名不分大小寫）要附 `#<段名>`，段名須為某個 `#` 標題行的全文（程式碼區塊內的行不算），檔案須為 UTF-8；量測檔只需存在 |
| 來源專案名判定 | 與 `submit` 相同：自動偵測到的名稱是單一詞、或不在 git repo 內時，須以 `--project-name` 指定 |
| 機械掃描 | 回覆會公開，內容做 `submit` 的同一套機械掃描。commit hash 可以寫，來源票號與核對來源路徑不要寫 |

回覆發出後，核對來源與 issue 號回寫到來源票的 Solution，公開留言不帶來源路徑。

**輸出**：票面沒有任何送件紀錄時印「無已送出的 issue」，結束碼 0；gh 不可用時印「未查」與原因，結束碼 3。兩者輸出不同，「沒送過」和「查不到」不會混在一起。`list` 有任一則 issue 的留言讀取失敗時，其他 issue 照常列出，不印「無待回覆的更正」，stderr 印「未查：#N」，結束碼 3。同一 issue 號出現在不同票時，stderr 列出兩張票號，採用後者。`reply` 送出留言時沒拿到 gh 的結果（例如逾時），結束碼同為 3，訊息註明結果不明，先查 issue 的留言再重送。留言已發出但回寫來源票失敗時結束碼 4，stderr 印手動回寫的命令。

### `/teaching-sync challenge` — 實作撞牆寫成材料

實作遇到 bug、效能或設計困難，且解法對其他專案的讀者也成立時執行。

**流程**：

1. 詢問撞牆場景：輸入規模、症狀、嘗試過的方案、最後採用的解法
2. 本專案的修法照常建票追蹤（`/ticket create`），材料不取代票
3. 以 `templates/blog-material.md` 寫材料：`form` 選「實作紀錄」或「事後檢討」；症狀與解法各寫成主張，附身分、條件與重現位置
4. 依 `submit` 流程送件，`--source-ticket` 帶第 2 步的票

### `/teaching-sync design-gap` — 設計時的教學缺口寫成材料

UC／spec／proposal 設計時，比對 blog 發現覆蓋不足時執行。和 `challenge` 的差異：缺口在設計階段發現（尚未實作），不是撞牆後的回顧。

**流程**：

1. 讀取待分析的 UC／spec 檔案
2. 以 `dill-blog-researcher` 代理人用 UC／spec 的領域名詞查 blog，取得命中段落、出處 URL 與查不到清單。blog 工具不可用時記錄「未查 blog：工具不可用」，不當作查不到
3. 逐項比對，找出：
   - UC 中的行為或場景，blog 無對應設計指引
   - UC 的例外場景，blog 未討論
   - UC 中自行推導的設計決策（非直接引用 blog）
4. **只列真正的缺口**。blog 已充分涵蓋的部分不列入，避免噪音
5. 每個缺口寫成一份材料（blog 端一個 issue 寫一個題目）：`form` 依內容選「取捨」或「定義」；尚未實作的主張身分填「讀碼推論」或「未驗證」
6. 依 `submit` 流程送件，`--source-ticket` 帶本次設計的票

### `/teaching-sync need-impl` — 回應 blog 端的實作驗證需求

blog 端撰寫時需要實作量測結果（例如「某查詢在 1 萬筆時是否變慢」），在 issue 或留言提出時執行。

**流程**：

1. 在本專案建票追蹤驗證（`/ticket create`），票面寫明 blog 端的問題與 issue 號
2. 完成驗證後，把結果寫成主張：身分填「實測」，條件寫平台、版本、N、量測點，重現寫指令或腳本位置
3. 回覆方式依 issue 歸屬決定：
   - 問題出現在本專案送出的 issue（票面有該 issue 的送件紀錄）→ 以 `correct reply` 附量測檔為核對來源回覆
   - 其他情況 → 以 `templates/blog-material.md` 寫成新材料，依 `submit` 流程送件

## 直接寫入守衛與射程

`hooks/blog-issue-write-guard-hook.py`（PreToolUse）攔下不經 `submit`／`correct` 腳本、直接寫入 `tarrragon/blog` issue 的工具呼叫。repo 依 `-R`／`--repo`、issue URL、`GH_REPO`、cwd 的 origin remote 判定，不看內文。

| 操作 | 決定 |
|------|------|
| `gh issue create`／`new`、`gh api` 對 issues 集合的寫入、MCP `issue_write`（create） | deny，改用 `submit` |
| 留言、編輯、關閉等其他 issue 寫入、label 寫入、其他 `gh api` 寫入、MCP 其他 issue 寫入工具 | ask |
| `gh api graphql` 含 mutation（不分 repo）、無法解析且含 `gh` 與 `tarrragon/blog` 的命令 | ask |
| 讀取、其他 repo 的寫入 | 不攔截 |

blog 專案自身不管：session 自己的專案（`CLAUDE_PROJECT_DIR` 的 origin remote）為 `tarrragon/blog` 時，上表的 deny 與 ask 都改為不輸出決定。判定對象是專案而非命令的 cwd，其他專案的 session 進到 blog 目錄操作仍照上表判定。`CLAUDE_PROJECT_DIR` 未設、該目錄不是 git repo、沒有 origin、git 失敗或逾時，以及 origin 是別人的 fork，都不算 blog 專案。

ask 的行為：auto 模式 headless 下實測（Claude Code 2.1.358，一次）命令不執行，工具結果為理由文字；互動模式是否顯示提示未實測。

守衛防的是誤用，下列路徑在射程外：

- `curl` 直接呼叫 GitHub API、自寫腳本內呼叫 `gh` 或 API、瀏覽器操作、沒有安裝本框架的 session
- 以其他工具前綴掛載的 GitHub MCP（matcher 只列 `mcp__github__`，外掛安裝時前綴不同）
- 先 `export GH_REPO=…` 再於另一個陳述執行 gh
- repo 以 shell 變數帶入（`-R "$R"`）、`cd "$DIR"` 之後省略 `-R`
- `gh api graphql` 的查詢內容放在檔案（`-F query=@檔案`、`--input`）
- `gh alias` 別名

## 相關文件

- `templates/blog-material.md` — 材料範本，`submit`、`challenge`、`design-gap`、`need-impl` 共用
- `scripts/submit_material.py` — `submit` 的送件命令；測試在 `tests/test_submit_material.py`，以 `uv run --project .claude/hooks pytest .claude/skills/teaching-sync/tests/` 執行
- `scripts/correction.py` — `correct` 的命令，共用 `submit_material.py` 的 gh 呼叫與機械掃描；測試在 `tests/test_correction.py`
- `examples/first-submission-blog-intake.md` — 第一筆送件的材料實例
- `.claude/agents/dill-blog-researcher.md` — `design-gap` 第 2 步的 blog 查詢代理人

---

版本紀錄在同目錄的 `CHANGELOG.md`。
