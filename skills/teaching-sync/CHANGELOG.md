# teaching-sync 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 3.2.1（2026-12-26）— 本版變更：

- **送件拒收同標題**：`tarrragon/blog` 已有同標題的 issue（含已 close）時不送出，結束碼 1，訊息附 issue 號與回寫來源票的命令；確實要另開一則時改標題。
- **結束碼區分建立失敗**：清單讀不到、建標籤或建 issue 失敗改回 5；3 只代表 gh 不可用（未安裝、未登入、無網路）。
- **既有公開標籤不再改寫**：只建立不存在的標籤。
- **先回寫再查詢**：issue 建立後先回寫來源票，再查待回覆更正，查詢期間被中斷也留有紀錄。
- **送出前關卡補漏檢**：材料含 `@claude`（不分大小寫）、frontmatter 欄位仍是範本佔位字、或任一條主張缺身分欄位時拒送；frontmatter 未閉合改為指出原因，值外層成對引號不再進標籤。`node@20.1.0` 這類套件版本不再被當成 email 擋下；IPv4 主機改歸 user@host 類。
- **更正回覆的送出前關卡補漏檢**：回覆內容為空、核對來源解析後在 repo 外、`.md`／`.markdown`（不分大小寫）未附段名、段名不是標題全文時拒回覆；專案名判定改與送件相同，單一詞名稱或不在 git repo 時須指定 `--project-name`，指定後不再套用自動偵測到的單一詞。非 UTF-8 的來源檔改為印出原因；送出留言沒拿到結果時提示先查 issue 留言再重送。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **直接寫入公開 blog issue 的守衛**：不經 teaching-sync 腳本而對 `tarrragon/blog` 開 issue（`gh issue create`、`gh api` POST、GitHub MCP）時 deny 並指向 `submit`；留言、編輯、label 與 graphql mutation 回 ask。ask 在 auto 模式 headless 下命令不執行；互動模式是否顯示提示未實測。session 自己的專案為 `tarrragon/blog` 時不介入（deny 與 ask 都不輸出）。射程外路徑見 teaching-sync SKILL.md〈直接寫入守衛與射程〉。
- **待回覆清單不再計入 Action 往返**：觸發 Action 的留言（`@claude` 開頭）與 Action 回覆另列則數，不算待回覆。
- **引述的回覆標記不再被當成自己的回覆**：最後一個非空行就是標記才算。
- **讀取失敗不再印成沒有待回覆**：任一 issue 讀不到時結束碼 3、stderr 列出 issue 號，其他 issue 照常列出；留言、作者、內容為 null 時不再以 traceback 結束。
- **重複的送件紀錄會提示**：同一 issue 號出現在不同票時列出兩張票號；stderr 前綴改為 `[teaching-sync]`。

**Version**: 3.2.0（2026-12-23）— `submit` 送件成功後附帶列出本專案既有送件的待回覆更正（issue 號與則數），指向 `/teaching-sync correct`。判定沿用 `scripts/correction.py`；0 則時不輸出，留言讀取失敗時 stderr 印「待回覆更正：未查」。此段不改變 `submit` 的結束碼，也不擋住回寫來源票；`--dry-run`、拒送與 gh 不可用時不查。

**Version**: 3.1.0（2026-12-23）— 修正 `correct list` 在兩端共用同一個 gh 帳號時回報 0 則：待回覆改以回覆標記判定，不再比對作者帳號，也不再讀取 gh 登入帳號。`correct reply` 在機械掃描通過後，於留言結尾附一行 `<!-- teaching-sync:reply -->`；`list` 列出最後一則帶標記的留言之後、不帶標記的全部留言。相容行為：改版前發出的回覆不帶標記，改版後會被列為待回覆，再以 `reply` 回覆一次即帶標記。

**Version**: 3.0.3（2026-12-23）— 〈`/teaching-sync submit`〉的觸發段標明讀者問句「讀者照文章重做，學得到嗎」以本節為正本，其他文件只引用。問句字面與送件流程不變。

**Version**: 3.0.2 — 修正來源專案名的漏收與誤擋：掃描前對全文做 NFKC 正規化並移除零寬字元，改為全文比對（跨行可命中，行號取命中起點）；多詞專案名依分隔符與駝峰拆詞，詞間允許任意分隔或不分隔（`acme_shop`、`acme shop`、`AcmeShop`、`AcmeShopApp`、跨行、全形、零寬字元皆擋），單一詞以詞界比對。新增來源專案名判定：材料位於 cwd 以外的 repo 時須 `--project-name`，並把該 repo 的名稱一併收進掃描；自動偵測到單一詞名稱（`app`、`claude` 等）時須 `--project-name`，指定後不再自動套用單一詞。主 checkout 名改以 `rev-parse --git-common-dir` 相對輸出解析，不再依賴 git 2.31 才有的 `--path-format`，取不到時寫 stderr；實際收集到的名稱印在 stderr。`correct` 共用同一套名稱比對；其來源專案名判定（cwd 與單一詞）尚未接入，已另建票追蹤。

**Version**: 3.0.1 — 修正送件機械掃描漏擋七類：邊界改用 ASCII 字元類別（Python `\b` 與 `\w` 在中文緊鄰時落空，ticket ID 與 `tarrragon/<repo>` 緊鄰中文即漏擋）；blog 豁免改為 blog 之後不得再接名稱字元（`tarrragon/blog-private` 原被當成 blog 放行）；本機路徑補 `/private/`、`/opt/`、`/Volumes/`、`/mnt/`、`~/` 與 Windows 磁碟路徑，並排除 URL 路徑段（`example.com/home/...`）；repo 名補 gitlab、bitbucket、codeberg 等託管主機與 `git.`／`gitlab.` 開頭的自架主機，以及帶 `.git` 或 `#N` 的裸 owner/repo；新增 user@host（排除 `foo@latest`、`checkout@v4` 等版本標記）與 SSH URL 規則。不帶 `.git`／`#N` 的裸 owner/repo 不判定：與散文的「A/B」寫法同形。`correct` 共用同一套掃描，一併收緊。

**Version**: 3.0.0 — 破壞性變更：本 skill 不再修改 blog repo，改為只做實作端送件與更正。刪除 `backfill`、`schema-change`、`status` 三個指令，以及〈前置條件：`BLOG_REPO`〉〈模組 mapping 表〉〈跨 Repo 操作〉〈同步紀律〉四段；刪除 `examples/challenge-record-walkthrough.md`（示範已刪的 backfill 流程）。`challenge`、`design-gap`、`need-impl` 改為產出材料（`templates/blog-material.md`）後交 `submit` 送件；`design-gap` 的 blog 查詢改由 `dill-blog-researcher` 執行。原因：blog 的寫作規則只在 cwd 為 blog repo 的 session 載入，實作端直接改 blog 並推送會繞過這些規則；寫作改由 blog session 依 issue 處理。原本寫死的對照表、`docs/challenges/`、`docs/sync-pending.md`、commit 前綴與 branch 命名只有 monitor 一個 consumer 使用。

**monitor 的遷移方式**：

| 2.x 的資產 | 3.0.0 的處置 |
|-----------|-------------|
| `docs/challenges/*.md` 中尚未回補的項目 | 每個項目以 `templates/blog-material.md` 改寫成一份材料，以 `submit_material.py <材料檔> --dry-run` 過關卡、取得用戶同意後以 `--source-ticket <票 ID>` 送出 issue |
| `docs/sync-pending.md` | 本 skill 不再讀寫；已送出的項目以來源票上的 `blog 送件：tarrragon/blog#N` 行追蹤，`correction.py list` 列出待回覆留言 |
| 模組 mapping 表 | 若專案仍需要，寫在專案自己的 CLAUDE.md；送件時以材料的 `topic`／`category` 欄位帶到 issue |
| `.claude/settings.local.json` 的 `BLOG_REPO` | 本 skill 不再讀取，可移除 |
| 未合併的 `feat/monitor-teaching-backfill-*` 分支 | 本 skill 不再建立此類分支；既有分支的內容改寫成材料送件 |

**Version**: 2.2.0 — 新增 `/teaching-sync correct`：`scripts/correction.py` 的 `list` 以票面的 `blog 送件：tarrragon/blog#N` 行找回自己送出的 issue，列出最後一則自己的留言之後他人寫的留言；`reply` 須附核對來源（`<檔案>#<段名>` 或量測檔），來源不存在或段名找不到即拒回覆，回覆內容做 submit 的機械掃描，核對來源只回寫本地來源票。無送件紀錄（結束碼 0）與 gh 不可用（結束碼 3）輸出不同。新增 `tests/test_correction.py`。

**Version**: 2.1.0 — 新增 `/teaching-sync submit`：經驗材料去專案細節後以 gh 發到公開的 `tarrragon/blog` issue。新增 `scripts/submit_material.py`（送出前三道關卡：機械掃描來源專案名／本機路徑／ticket ID／非 blog repo 名／email、換名測試自檢句、每條主張的身分欄位；標籤 `form:`／`topic:`／`category:`；gh 不可用時結束碼 3；`--source-ticket` 回寫 issue 號）、`templates/blog-material.md`、`tests/`。既有指令與 monitor 對照表不變。

**Version**: 2.0.2 — 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 2.0.1 — 第 8 步的 git 命令與 walkthrough 範例改用 `<blog repo 絕對路徑>` 佔位符，並註明執行前先展開成字面路徑。原因：PreToolUse 守衛無法判定 `git -C "$BLOG_REPO"`、`cd "$BLOG_REPO"` 這類變數路徑作用在哪個 repo，commit 等寫入類命令會被擋下。walkthrough 原本的裸 `cd` 加 `checkout -b`，改為另建 worktree。

**Version**: 2.0.0 — 與下方 1.0.0 於同一次初始匯入寫入，frontmatter 與檔尾（現已外移至本檔）各自標記版號，無先後之分。frontmatter 的 `metadata.version` 為 sync 工具實際讀取來源，本次外移採其為準；本版無獨立變更說明可考證。

**Version**: 1.0.0 — 初版，原檔尾光禿版號行，無變更說明。
