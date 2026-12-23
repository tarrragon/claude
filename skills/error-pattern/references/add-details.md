# add 步驟 6c、7、8 的細節

> 何時讀：執行步驟 6c、要處理讀者問句的答案時（〈讀者問句〉）；要確認佔位檔的 severity 值怎麼判讀時（〈佔位檔的 severity 兩面〉）；配號時 stderr 出現無鎖模式警告時（〈非 POSIX 降級〉）；在自己的 worktree 執行 `/error-pattern add`、與其他 session 並行配號時（〈多線並行〉）；README 索引已寫入佔位符、要用 `--refresh` 補值時（〈既有列的刷新路徑〉）；要從 `.py` 程式呼叫 README 索引 sync 時（〈步驟 8 的 Python API〉）；要確認步驟 7 產出的檔名與步驟 8 的執行順序時（〈輸出與步驟 8 的相容性〉）。
>
> 同目錄：`severity-inventory.md`（severity 存量現況與補值口徑）、`upstream-status.md`（sync-pull 結束摘要的上游狀態比對）、`synonym-map.md`（`query` 的同義詞家族）。
>
> 溯源：自 `SKILL.md`〈`/error-pattern add`〉逐字搬移（2026-12-04；〈佔位檔的 severity 兩面〉〈非 POSIX 降級〉為 2026-12-23）；縮排沿用原本在步驟清單內的層級。〈讀者問句〉為 2026-12-23 新寫。步驟編號指 `SKILL.md`〈`/error-pattern add`〉的執行流程。

## 讀者問句

問句的正本與判準在 `.claude/skills/teaching-sync/SKILL.md`〈`/teaching-sync submit` — 送經驗材料到 blog issue〉，本節只寫答案的處理。teaching-sync skill（若已安裝）才執行本步驟；未安裝時略過，直接進步驟 7。

| 答案 | 動作 |
|------|------|
| 是 | 依正本該節寫材料並執行 `submit --dry-run`；取得用戶同意後才正式送件，不直接發 issue |
| 否 | 不動作 |

**問句獨立於可攜性判定與三分流**：答「是」是多一個產出，不改變 pattern 的去向。步驟 6b 判為可攜就照常配號，判為不可攜就照常寫進專案的 `docs/`。

**Why**：問句原本只寫在 teaching-sync，記錄經驗的人走的是 `/error-pattern add`，兩條路徑沒有交會。**Consequence**：不在這裡問，值得寫成文章的經驗只留在框架內；把答案當成分流條件，則會讓該收進 error-pattern 的內容漏記。**Action**：問完即處理答案，再進步驟 7。

## 佔位檔的 severity 兩面

   - **佔位檔的 severity 兩面**：佔位檔已寫入 frontmatter `severity: unassessed` 與
     內文「基本資訊」的 `- **風險等級**: 未評估`，兩面一致，`severity_audit` 判為
     `unassessed`，不算單邊缺值。填入內容時兩面要一起改成實際等級；只改一面會被
     判為 `both_differ`。「未評估」不是等級，INDEX.md sync 照舊視為缺值並阻擋寫入。

## 非 POSIX 降級

   - **非 POSIX 降級**：`fcntl`（POSIX 標準庫）不可用時，鎖機制輸出 stderr 警告
     並以無鎖模式續行配號（佔位檔仍會建立，僅失去並行防護）；此環境下應改為
     序列執行 `/error-pattern add`，避免並行呼叫撞號。

## 多線並行

   - **多線並行（多個 session 各在自己的 worktree 工作）**：
     - **寫入位置**：在自己的 worktree 執行上方命令，佔位檔、內容與步驟 8 的 README
       sync 都留在 worktree，經 `worktree merge` 合入。不在主 checkout 建檔或提交：
       主 checkout 的非票面提交會讓正在閘門驗證中的合併 CAS 失敗、套件全部重跑
       （`multi-session-orchestration` 的 `references/shared-resources.md`〈4. 主 checkout 的本地 main〉）。
     - **配號後立刻登記**：拿到編號後，下一個動作就是把 pattern ID 寫進自己的票
       （`ticket track append-log <票號> --section "Solution" "配號 <ID>"`）。allocator 的鎖放在
       git common dir（各 worktree 共用），pattern 檔掃描涵蓋 `git worktree list` 列出的
       所有 worktree，其他 worktree 的佔位檔可見。ticket 文字引用仍只看呼叫端 checkout，
       其他線已登記但尚未合入的編號靠票檔文字引用得知。票檔會自動提交到 main，屬閘門
       重試的豁免路徑，不會讓他線的合併重跑套件。
     - **票要等 pattern 合入後才 complete**：allocator 只把非終態票的引用算作預留
       （終態為 completed／closed／abandoned／cancelled；沒有 status 的票保守計入）。
       票先結束、pattern 檔還沒合入 main 的空窗內，這個編號會被別人再配一次。
     - **預留號不可超前**：票面引用的號碼大於「目錄最大號 + 50」時，allocator 視為
       異常大號，不計入並在 stderr 警告。登記的必須是 allocator 實際配給的號碼，
       不要手寫預估號。
     - **殘留風險**：跨 worktree 的並行配號已由共用鎖與全 worktree 掃描序列化；剩餘
       空窗是 git 不可用（退回單 checkout 掃描與目錄鎖）、非 POSIX 無鎖降級，以及編號
       被手動指定或在別處產生。這些情況下撞號會由
       SessionStart 的 `error-patterns-index-consistency-check-hook.py`（同一 ID 對應多個檔案）報出；
       看到時，後合入的一方改用新編號。
     - **索引（INDEX.md）**：新列在 worktree 內 sync 即可。INDEX.md 設有 `merge=union`，
       兩線同期各新增列不會衝突（見 `.claude/error-patterns/README.md`〈新增錯誤模式流程〉）。

「上方命令」指 `SKILL.md` 步驟 7 的配號命令（`allocate_and_reserve_pattern_id`）。

## 既有列的刷新路徑

   - **既有列的刷新路徑**（`SKILL.md` 步驟 8 的 `sync --write --refresh`）：
     `--refresh` 只改兩類格，其餘逐字保留：
     - 等於佔位符的格，以檔案內文的值補上（已有實值的格不動）
     - 來源版本格正規化為 `v` 前綴（`0.2.1` → `v0.2.1`）
     一個 ID 對應多個檔案、且該列沒有 slug 可區分時，不刷新該列。先 `--dry-run --refresh`
     看 diff 再寫入。

## 步驟 8 的 Python API

   - 需在程式中呼叫時，等效的 Python API 如下。**此片段只能放進 `.py` 檔執行，
     不能以 heredoc 或 `python -c` 執行**：`bash-write-boundary-guard` 會解析
     命令文字中的 python 程式碼，`open(readme_path, "w")` 的目標落在 `.claude/`
     下，會被擋下。
     ```python
     import sys; sys.path.insert(0, ".claude/skills/error-pattern/lib")
     from readme_index import find_incomplete_new_rows, format_incomplete_warning, sync

     incomplete = find_incomplete_new_rows(".claude")
     if incomplete:
         sys.stderr.write(format_incomplete_warning(incomplete) + "\n")
         raise SystemExit("先補齊「基本資訊」風險等級／來源版本再執行 sync")

     _original, _updated, diff = sync(".claude")
     if diff:
         readme_path = ".claude/error-patterns/INDEX.md"
         with open(readme_path, "w", encoding="utf-8") as f:
             f.write(_updated)
     ```

## 輸出與步驟 8 的相容性

**輸出**：
- 步驟 7 已建立分類檔案（檔名 `<CATEGORY>-<PROJ>-NNN.md`，即最終檔名），步驟 7 接續動作
  以 Edit 填入實際內容
- INDEX.md 索引由步驟 8 的 `readme_index.sync` 自動同步，不需人工步驟。**與步驟
  8 的相容性**：`readme_index.scan_category_rows` 依檔名前綴掃描分類目錄下所有
  `.md` 檔，**不檢查 `status` frontmatter**——若佔位檔仍處於 reserved（內容未填）
  狀態時執行步驟 8，`(reserved - 內容待補)` 的佔位標題會被同步進 README 產生
  空殼列。正確順序：先完成步驟 7 接續動作（Edit 填入實際內容）再執行步驟 8，
  確保 sync 讀到的是完整內容而非佔位符
