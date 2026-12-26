# error-pattern 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.14.2（2026-12-26）— 本版變更：

- **error-pattern 配號在 git 失敗時輸出警告**：非 git 環境、git 逾時（10 秒）或執行失敗時，stderr 與日誌各記一則「鎖不跨 worktree」警告；取 common dir 不再依賴 git 2.31 的 `--path-format`，舊版 git 也能共用鎖。git 正常時配號結果不變。
- **同一 ID 的多個檔逐檔比對**：上游狀態比對原本同一 pattern ID 只看第一個檔，其餘本地檔不會出現在摘要；現在逐檔分類，摘要會列出原本漏掉的檔。子目錄讀不到時 stderr 印一行，不再無聲略過。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。

**Version**: 1.14.1（2026-12-23）— `/error-pattern add` 步驟 6b 的角色判定改為執行 `python3 .claude/lib/framework_role.py`，不再人工判讀 `CLAUDE.md` 的散文宣告；`unknown` 仍寫 NeedsContext 上報。需要同版框架 lib（`framework_role`）。

**Version**: 1.14.0（2026-12-23）— `/error-pattern add` 新增步驟 6c〈讀者問句〉：記錄經驗時另問「讀者照文章重做，學得到嗎」，答是則以 teaching-sync 的 `submit --dry-run` 起草、取得用戶同意後送件；問句獨立於可攜性判定，不改變 pattern 去向；teaching-sync 未安裝時略過。細節在 `references/add-details.md`〈讀者問句〉。為留在 5000 tokens 內，步驟 7 的〈佔位檔的 severity 兩面〉〈非 POSIX 降級〉兩段逐字外移到同檔，正文留指向句。

**Version**: 1.13.3（2026-12-22）— `lib/upstream_status.py` 的 `classify` 在上游樹不是目錄時拋 `FileNotFoundError`（原本回空索引，本地 pattern 全數誤列待回報）；`references/upstream-status.md` 補該行為。

**Version**: 1.13.2（2026-12-09）— 索引讀取端改指 `INDEX.md`（README 分檔後索引表已搬至 INDEX.md）：`lib/intake_draft.py` 讀 INDEX.md 的索引列；`SKILL.md` 步驟 8 與 `references/add-details.md`〈多線並行〉等敘述改以 INDEX.md 描述索引與 `merge=union`。行為無其他變更。

**Version**: 1.13.1（2026-12-04）— token 收斂：`SKILL.md` 6766 -> 4976 tokens（去表格對齊空白 6766 -> 6747；內容外移 6747 -> 4976）。逐字搬到三份新 reference，正文留路由：`references/severity-inventory.md`（severity 存量現況、三類補值方向、機械鏡射口徑）、`references/add-details.md`（步驟 7〈多線並行〉、步驟 8〈既有列的刷新路徑〉的 `--refresh` 改動範圍、〈步驟 8 的 Python API〉、〈輸出與步驟 8 的相容性〉）、`references/upstream-status.md`（sync-pull 結束摘要的四類判準）。行為無變更。

**Version**: 1.13.0 — 新增 `lib/upstream_status.py`：比對本地與 sync-pull 已 clone 的上游 error-patterns 樹，分已收錄／同號不同內容／已回報／待回報四類；`sync-claude-pull.py` 結束摘要印出待回報（逐則附 `intake_draft.py` 指令）、同號不同內容（逐則）、已回報（總數與 issue 號），已收錄不列。新增〈上游狀態比對〉一節。

**Version**: 1.12.0 — `add` 新增步驟 6b 可攜性判定（步驟 7 配號前；不可攜者導向 `docs/`，不配號、不寫 `.claude/`）與步驟 10 收錄請求草稿（可攜且非主控方）；新增 `lib/intake_draft.py`，依收錄請求格式組草稿印到 stdout，缺項 exit 1。開 issue 後於 frontmatter 加 `upstream_issue`。既有步驟編號不變。

**Version**: 1.11.1 — `add` 步驟 7 接續動作與〈輸出〉移除「填妥後可改名加 slug」：佔位檔尚未被 git 追蹤，不能用 `git mv`，Bash 的 `mv` 會被 `bash-write-boundary-guard` 擋下，照做的執行者都撞到守衛。改為佔位檔名（無 slug）即最終檔名。

**Version**: 1.11.0 — frontmatter 新增 `carrier` 欄位（`rule`／`skill:<名稱>`／`lang-pack:<skill>/<語言>`／`agent:<名稱>`／`none`），`add` 新增步驟 5b 附三問；新增 `lib/carrier_audit.py` 列出 carrier 已填但目標載體不含該 pattern ID 的條目（有缺口 exit 1）。存量 pattern 不回填。

**Version**: 1.10.0 — 新增〈frontmatter `related` 的 kind 標記〉：條目可寫成 `- id: <ID>` 加 `kind: sibling|citation`，舊格式純 ID 視為 `unknown`。附判別準則表與一個判斷問題：對方的讀者沒看到本則時，會不會漏掉同一問題的另一半。index 一致性 hook 依 kind 判定雙向性：`sibling` 未回指即報、不看日期；`citation` 不報；`unknown` 沿用 7 天窗口。新增或修改條目時一律寫 `kind`，舊條目不強制改寫。

**Version**: 1.9.1 — `add` 步驟 8 新增〈既有列的刷新路徑〉：佔位符已寫進索引時，補齊內文後以 `readme_index.py sync --write --refresh` 補值，並把來源版本正規化為 `v` 前綴。原本說「該列無法由工具更正」，已改寫。〈多線並行〉補兩點 allocator 現行判定：終態集合為 completed／closed／abandoned／cancelled，沒有 status 的票保守計入；票面引用號碼大於「目錄最大號 + 50」時不計入，並在 stderr 警告。

**Version**: 1.9.0 — `add` 步驟 7 的配號命令改由 git common dir 取得主 checkout 根目錄，專案代號與 `tickets_root` 都以它為準，所以在 worktree 內執行時，目錄名不必登錄，也看得到其他線登記在票上的編號。新增〈多線並行〉一節，說明四件事：
- 寫入位置與提交都在 worktree，經 `worktree merge` 合入
- 配號後立刻把 ID 寫進自己的票
- 票等 pattern 合入後才 complete
- 配號到登記之間仍有撞號殘留風險，以及如何偵測與處置

流程變更：多線並行時新增「配號後登記」一步
**Last Updated**: 2026-11-20

**Version**: 1.8.1 — `add` 步驟 1 改為目錄／前綴／用途對照表（補上 process／`PROC`）。步驟 7 的配號範例改為可照抄的 `uv run --with pyyaml python -c` 命令，前綴當引數，並寫明兩件事：傳目錄名會拋 `ValueError`；系統 python 缺 pyyaml 會在 import 時失敗。無流程或命令變更
**Last Updated**: 2026-11-20

**Version**: 1.8.0 — 原子配號佔位檔改為寫入 severity 兩面：frontmatter `severity: unassessed`，以及內文「基本資訊」的 `- **風險等級**: 未評估`。`severity_audit` 新增 `unassessed` 分類與 `is_unassessed()`；一面未評估、另一面有等級時判為 `both_differ`。`query` 的排序規則補上一條：未評估不參與等級排序，排在有等級的結果之後。「未評估」不放進 `_SEVERITY_MAP`，README sync 照舊視為缺值並阻擋寫入
**Last Updated**: 2026-11-20

**Version**: 1.7.2 — `SKILL.md` 明寫 error-pattern frontmatter 不放 `source_ticket`／`source_tickets`／`related_tickets` 等專案票號欄位（規則 8；歸屬改由 ticket md 引用 PC ID 表達）；刪除 IMP-029、IMP-030、PC-APP-006 三檔空的 `related_tickets` 欄位。無流程或命令變更
**Last Updated**: 2026-11-19

**Version**: 1.7.1 — `hooks/error-pattern-flat-gate-hook.py` 放行時不再輸出 `permissionDecision: allow`，只在擋下新建 flat 號 error-pattern 時輸出 deny。原本輸入為空或判定放行時都輸出 allow，會略過平台的權限提示，等於代使用者核可。擋下的判定與訊息不變。
- 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符。運行時字串：擋下新建 flat 號時的訊息移除括號內的專案票號參照；其餘為註解與文件。判定行為不變。
**Last Updated**: 2026-11-14

**Version**: 1.7.0 — `add` 流程新增步驟 9「對應系統條目」：新 pattern 涉及系統行為誤判時，更新 `system-misjudgment` skill 對應系統檔（有則補、無則新增，來源欄放 pattern ID）。流程新增一步，既有步驟與命令不變
**Last Updated**: 2026-11-04

**Version**: 1.6.1 — 步驟 8 改以 CLI `readme_index.py sync --write` 為主要路徑；Python API 片段降為次要，並註明只能放進 `.py` 檔執行、不能以 heredoc 或 `python -c` 執行（Bash 寫入邊界守衛會解析命令文字中的 python 程式碼，`open(readme_path, "w")` 落在 `.claude/` 下會被擋）。無流程或命令變更
**Last Updated**: 2026-10-20

**Version**: 1.6.0 — 步驟 8 補「順序要求（強制）」：欄位補齊須早於 sync（保守 upsert 使佔位符列無法事後更正）；建議程式碼片段改為先呼叫 `find_incomplete_new_rows` 把關；CLI `sync --write` 預設阻擋含缺漏欄位的新增列，逃生閥 `--allow-placeholder`，`--dry-run` 僅預警不阻擋
**Last Updated**: 2026-08-21

**Version**: 1.5.1 — 修正 1.5.0 新增段落的兩項失準：ARCH-001 錨點方向倒置（改引 15 檔分歧中 14 檔判定內文較準確的多數例，結論不變）；「不變式建立後新建檔案仍 100% 違規」改為實測值（現況違規率 40%、回溯建立時點 70%，兩種讀法皆非全數違規）。連帶調整資訊優先序：機械鏡射段由單一區塊拆為三個可掃讀單位並將限制提前至段首偽段標；增量問題移出三類分類清單改為清單後的範圍排除說明；適用範圍段首句補與前次覆核 381 檔的銜接。無流程或命令變更

**Version**: 1.5.0 — `severity` 不變式段落補「適用範圍」與「機械鏡射口徑」兩則加註：明示不變式為新建/修訂時的應然目標而非存量現況（全量掃描 420 檔僅 15.0% 合規），依 only_frontmatter/only_body/neither 三類記錄補值方向；就 only_frontmatter/only_body 兩類明訂機械鏡射可作第一手評估替代（neither 類不適用），並註明鏡射值仍屬待驗證資訊、不因已鏡射而排除後續人工覆核修正。無流程或命令變更

**Version**: 1.4.1 — 本 skill 的入口檔由 `skill.md` 更名為 `SKILL.md`（原小寫檔名使各消費端以 `*/SKILL.md` 掃描的產生器與稽核器永久漏掉本 skill）；`lib/severity_audit.py` 內指向該入口檔的路徑引用同步更正。無流程或命令變更

**Version**: 1.4.0 — 步驟 7 改接原子版入口 `allocate_and_reserve_pattern_id`（取代舊版 `allocate_pattern_id`），補佔位檔語意、接續 Edit 動作、非 POSIX 降級說明；步驟「輸出」補與步驟 8 `readme_index.sync` 的相容性提示（reserved 狀態下同步會產生空殼列，需先完成內容填寫再同步）（接續 allocator 原子化）

**Version**: 1.3.0 — 明訂 `severity` 權威來源與更新時機：內文「風險等級」為第一手來源，frontmatter 為同步鏡射；全量覆核修正 15 檔分歧中的 14 檔

**Version**: 1.2.0 — add 流程新增步驟 8：README 索引同步改由 `readme_index.sync` 保守 upsert CLI 化，取代「更新 README.md 統計資訊」文字指示（接線方式經更正）

**Version**: 1.1.0 — query 增強：--category 篩選、同義詞家族 5→11、frontmatter 摘要排序、命中數計數
