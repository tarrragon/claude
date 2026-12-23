---
name: teaching-sync
description: "實作端 → blog 的經驗送件：撞牆、設計時的教學缺口、blog 端要求的實作驗證，一律去專案細節寫成材料，送到公開 blog issue，並回覆 blog 端的更正留言；不直接修改 blog repo。觸發詞：teaching-sync、教學同步、撞牆記錄、challenge、教學缺口、blog sync、blog 送件、經驗回饋 blog、blog 更正。Use when: 實作撞牆、教學覆蓋不足、經驗值得寫成 blog 材料、blog 端要求實作驗證、blog 端回報材料有誤。"
license: MIT
metadata:
  version: 3.2.0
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
   python3 .claude/skills/teaching-sync/scripts/submit_material.py <材料檔> --dry-run
   python3 .claude/skills/teaching-sync/scripts/submit_material.py <材料檔> --source-ticket <來源票 ID>
   ```

3. 送件成功後，命令把 `blog 送件：tarrragon/blog#N` 回寫到來源票的 Solution；公開 issue 不帶來源票與專案識別。之後 blog 端在 issue 留言回報差異時，以來源票記錄的 issue 號找回

送件成功後，命令會附帶列出本專案既有送件的待回覆更正（issue 號與則數），依 `/teaching-sync correct` 處理；0 則時不列，留言讀取失敗時在 stderr 印「待回覆更正：未查」，兩者都不影響結束碼。

**送出前關卡**（任一道不通過即拒送，列出行號與類別，結束碼 1）：

| 關卡 | 檢查內容 |
|------|---------|
| 來源專案名判定 | 材料位於 cwd 以外的 repo，或自動偵測到的名稱是單一詞（如 `app`、`claude`，無法與一般用字區分）時，須以 `--project-name` 指定來源專案名；實際收集到的名稱印在 stderr |
| 機械掃描 | 全文經 NFKC 正規化（全形轉半形）並移除零寬字元後比對，跨行亦可命中。來源專案名（git toplevel 目錄名、主 checkout 目錄名、origin remote 的 repo 名，另可用 `--project-name` 追加；多詞名稱依分隔符與駝峰拆詞，`acme_shop`、`acme shop`、`AcmeShop` 皆擋；單一詞以詞界比對）、本機路徑（`/Users/`、`/home/`、`/private/`、`/opt/`、`/Volumes/`、`/mnt/`、`~/`、`C:\`）、ticket ID、非 blog 的 repo 名（`tarrragon/` 下非 blog 的 repo、github／gitlab 等程式碼託管主機上的 owner/repo、帶 `.git` 或 `#N` 的裸 owner/repo）、email、user@host、SSH URL。中文緊鄰時同樣判定 |
| 換名測試自檢句 | 內文須有 `換名測試：<說明>` 一行 |
| 身分欄位 | 每條主張的 `- 身分：` 須為 實測／讀碼推論／未驗證 之一；範本原樣送出會被擋 |
| frontmatter | `title`、`form`、`topic`、`category` 皆非空；後三者轉為 `form:<值>` 等標籤，送出前以 `gh label create --force` 建立 |

**降級**：gh 未安裝、未登入或無網路時不送出，stderr 印原因，結束碼 3。issue 已建立但回寫來源票失敗時結束碼 4，stderr 印手動回寫的命令。

### `/teaching-sync correct` — 回覆 blog 端的更正留言

blog 端寫文章時發現材料與事實不符，會在 issue 留言回報差異。本指令找回自己送出的 issue、列出還沒回覆的留言，核對後回覆。

**為何要附核對來源**：送件端的一手資料可能就是錯的，回覆「已更正」之前要回到原始碼或量測檔重新核對；沒有來源的回覆只是重複材料裡的說法。

**流程**：

1. 列出待回覆的留言。命令會掃票面上 `submit` 回寫的 `blog 送件：tarrragon/blog#N` 行來找 issue；「待回覆」指最後一則帶回覆標記的留言之後，不帶標記的全部留言，更正以外的留言（例：已發佈通知）也算。標記由第 3 步的 `reply` 自動附在留言結尾，判定不看作者帳號，因為兩端可能共用同一個 gh 登入。不經 `reply` 發出的回覆沒有標記，會被列為待回覆：

   ```bash
   python3 .claude/skills/teaching-sync/scripts/correction.py list
   ```

2. 逐則回到原始碼或量測檔核對。材料錯了就更正一手文件，或建票交後續處理
3. 附核對來源回覆：

   ```bash
   python3 .claude/skills/teaching-sync/scripts/correction.py reply <issue 號> --source <檔案>#<段名> --body "<回覆內容>"
   ```

**回覆前關卡**（結束碼 1）：

| 關卡 | 檢查內容 |
|------|---------|
| 送件紀錄 | issue 號要在本專案票面的送件紀錄裡 |
| 核對來源 | `--source` 指向的檔案要存在（路徑相對 repo 根）；`.md` 檔要附 `#<段名>`，且段名在檔案內找得到；量測檔只需存在 |
| 機械掃描 | 回覆會公開，內容做 `submit` 的同一套機械掃描。commit hash 可以寫，來源票號與核對來源路徑不要寫 |

回覆發出後，核對來源與 issue 號回寫到來源票的 Solution，公開留言不帶來源路徑。

**輸出**：票面沒有任何送件紀錄時印「無已送出的 issue」，結束碼 0；gh 不可用時印「未查」與原因，結束碼 3。兩者輸出不同，「沒送過」和「查不到」不會混在一起。留言已發出但回寫來源票失敗時結束碼 4，stderr 印手動回寫的命令。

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

## 相關文件

- `templates/blog-material.md` — 材料範本，`submit`、`challenge`、`design-gap`、`need-impl` 共用
- `scripts/submit_material.py` — `submit` 的送件命令；測試在 `tests/test_submit_material.py`，以 `uv run --project .claude/hooks pytest .claude/skills/teaching-sync/tests/` 執行
- `scripts/correction.py` — `correct` 的命令，共用 `submit_material.py` 的 gh 呼叫與機械掃描；測試在 `tests/test_correction.py`
- `examples/first-submission-blog-intake.md` — 第一筆送件的材料實例
- `.claude/agents/dill-blog-researcher.md` — `design-gap` 第 2 步的 blog 查詢代理人

---

版本紀錄在同目錄的 `CHANGELOG.md`。
