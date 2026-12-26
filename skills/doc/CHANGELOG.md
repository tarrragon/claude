# doc 版本紀錄

新到舊。版號權威為 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`pyproject.toml` 的 `version`、`doc_system/__init__.py` 的 `__version__`，四處須相等。規則見 `.claude/skills/skill-design-guide/references/writing-the-body.md`〈版號規則：合併時才取號〉。

**Version**: 1.28.3（2026-12-26）— 本版變更：

- **`doc uc verify` 以 git 結構判定檔案所屬 checkout**：`.claude/worktrees/` 以外的同 repo linked worktree 改用自己的 `docs/app-use-cases.md`；以 worktree 為專案根時，主 checkout 的檔案改用主 checkout 的清單。worktree 的定義檔存在而沒有任何 UC 標題時以結束碼 2 中止（原本無聲改用主 checkout 的清單）；定義檔不存在時仍用主 checkout 的清單，並在 stderr 警告。
- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。

**Version**: 1.28.2（2026-12-22）— 測試：doc 測試不再讀宿主 docs（tarrragon/claude#181、#98）。`tests/test_tracking_schema_conformance.py` 的 UC flow 與 EVT 檢查改用測試內 fixture 語料，UC ID 依建立端規則由檔名取得（`UC-01.md` 與 `UC-01-<slug>.md` 皆可）；`tests/test_uc_registry.py` 移除三條讀宿主 `app-use-cases.md` 的回歸測試。沒有 `docs/` 或 UC 佈局不同的 consumer 不再因此紅燈。程式行為不變。

**Version**: 1.28.1（2026-12-21）— domain-map 範本 §2.5.3 到達類別與級別實例：註解寫明 FR 引用以 `SPEC-NNN FR-NN` 同列格式，事件流標定檢核（spec skill）只讀表格列，多 spec map 中列內無 SPEC id 的 FR 列為未驗證；範例列引用來源欄加 `SPEC-NNN FR-NN`。範本 2.5.2。CLI 行為不變。

**Version**: 1.28.0（2026-12-21）— `doc validate` 新增結束碼 3（未驗證）：UC／SPEC 的全部適用檢查皆因前提不成立而略過時（如語料無 DomainBundle 的非 data-contract SPEC），輸出「未驗證」並 exit 3，原為 0；部分通過部分略過維持 exit 0 並列略過項。常數 `EXIT_UNVERIFIED` 定義於 `commands/validate.py`。框架 commit 守衛的 `doc validate` 結果解析同步把 3 視同通過。

**Version**: 1.27.5（2026-12-05）— `references/external-workspace-spec.md` E2 列加 `skill-residue-exempt` 標記：`lib/command_lifecycle_messages.py` 相對於 ticket skill 的 ticket_system 目錄、檔案存在，推送前殘留檢查以專案根解析而誤判。內容不變。

**Version**: 1.27.4（2026-12-04）— 文件：SKILL.md 由約 5586 tokens 收斂到第 2 層 5000 tokens 預算內。saas-tech-selection 銜接（接手表、前置檢查、domain map 調和、Spec→ticket 三方比對、CLAUDE.md 瘦身）與設計決策備註、審查記錄逐字外移到 `references/command-reference.md`，SKILL.md 留路由。CLI 行為不變。

**Version**: 1.27.3（2026-12-04）— 修正 domain-map 範本原樣複製後 `doc validate` 找不到文件（exit 2）：範本開頭的說明註解移到 frontmatter 之後，frontmatter 回到檔首。`test_validate_wiring.py` 的 `test_domain_bundle_from_template` 移除 xfail。CLI 結束碼與報錯集合不變。

**Version**: 1.27.2（2026-12-04）— 修正 `doc create usecase` 產出立即被 `doc validate` 判紅：usecase 範本的佔位 flow 步驟 `next` 由指向自己改為 `[]`，新建 UC 立即通過；主線 next 順序檢查不一致且 next 含 `{...}` 佔位符時，訊息指名佔位符未填。`test_validate_wiring.py` 的 `test_usecase` 移除 xfail。

**Version**: 1.27.1（2026-11-20）— 文件：同一資產的稱呼統一為「範本」（SKILL.md、templates、references 與 `create` 的 help 字串；檔名 `*-template.md` 不變）；〈uc 子命令群組〉改為自足說明格式、SSOT 與豁免判定原則，不再引用 consumer 專案的規範檔；本檔開頭的版號住址敘述改為實際四處。CLI 結束碼與報錯集合不變。

**Version**: 1.27.0（2026-11-20）— `nav`、`query` 以 PROP 為起點時，由 SPEC／UC 的 `source_proposal`（純量視為單項清單）反查並列出 SPEC 與 UC（新增 `doc_system/core/provenance.py`）；`spec_refs` 照舊顯示但標示「非權威」。`references/tracking.md` 寫明權威欄位。結束碼與報錯集合不變，只增加輸出列。

**Version**: 1.26.3（2026-11-19）— 對齊版號住址：`pyproject.toml` 的 `version` 與 `doc_system/__init__.py` 的 `__version__` 由 1.0.0 改為與 `metadata.version` 相同。CLI 行為不變。

**Version**: 1.26.2（2026-11-14）— `doc_system/core/uc_registry.py` 的 UC 引用判定修正誤報與漏報：
- 豁免與違規都以正規化後的形式判定。原本以原始字面判豁免，`uc-unset` 這類小寫字詞不符豁免樣式，正規化後卻成為格式違規的 `UC-UNSET`。
- 子樹段恰為已知副檔名（`FILE_EXTENSION_SEGMENTS`：md、yaml、json 等）且其後無字母數字時視為檔名，不納入 token（`UC-02.md` 擷取為 `UC-02`）。字母偽子段（`UC-03.Login`）與數字偽子樹（`UC-01.4.20`）照舊擷取並判違規。
- `EXEMPT_PATH_PREFIXES` 加入框架資產目錄：hook、skill、規則提及 UC- 屬示例或工具說明，不是專案程式碼對用例的引用。
- `is_exempt_path` 的相對路徑改以專案根解析，不以行程 cwd 解析。原本 cwd 位於框架目錄之下時，產品程式碼的相對路徑會被解析進框架目錄而誤判豁免。

`tests/test_uc_registry.py` 補上述各項的對照案例。CLI 命令與參數不變。
- 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符。運行時字串：`ac` 命令的 `ticket_id` help 範例改為格式 `<version>-W<wave>-<seq>`；其餘為註解與文件。行為不變。

**Version**: 1.26.1（2026-11-11）— 文件：SKILL.md 的安裝段改述 shim 化後的做法（`skill-sync`、`doc` 等 CLI 由 SessionStart 安裝為 cwd-resolving shim，改原始碼即時生效），移除 `uv tool install` 指示。CLI 行為不變。

**Version**: 1.26.0（2026-11-10）— 四項修正與一項新設定：
- CLI 入口（tarrragon/claude#25）：`cli.py` 補 `if __name__ == "__main__"`，直接以路徑執行時把 skill 根目錄加進 `sys.path`；新增 `doc_system/__main__.py`，`python3 -m doc_system` 走同一個 `main`。測試 `tests/test_cli_entry.py` 以子行程執行三種入口。
- test-map 掃描目錄（tarrragon/claude#31）：`TEST_SCAN_DIRS` 預設加入 `tests/`；`docs/traceability.yaml` 新增選填頂層鍵 `test_scan_dirs`，整份取代預設，值不合法時 stderr 警告並退回預設；改走檔案掃描的 UC 全數零命中時 stderr 警告，列出各掃描目錄的實況。
- 配號位數（tarrragon/claude#98）：`create._next_id` 成為唯一配號實作，既有編號沿用最大號的位數（UC-06 之後配 UC-07）；目錄沒有編號時位數取自 `tracking_schema` 的 `id_pattern`（UC 兩位，PROP／SPEC／EVT 三位）。`batch_init` 刪除寫死位數的兩支配號函式，改呼叫 `create._next_id`。
- 驗證端改讀 `id_pattern`（tarrragon/claude#98）：`tracking_schema` 新增 `id_pattern_body()`；`uc_registry` 的 UC 格式與 SSOT 標題行改由 `id_pattern` 組成，三位數 UC 可被解析；`validate-filenames` 以各型別的 `id_pattern` 判定檔名開頭，`EVT-{DOMAIN}-NNN` 不再被拒。
- CLI 入口讀回 shim 設定的 `SKILL_CLI_CALLER_CWD`（tarrragon/claude#24），讀後移除，無效值寫 stderr 警告，與 ticket 2.49.5 同一修正。

**Version**: 1.25.1（2026-11-09）— 讀宿主專案需求文件的 10 項測試（`test_uc_registry.py` 讀 `docs/app-use-cases.md` 的 2 項、`test_tracking_schema_conformance.py` 讀 `docs/proposals-tracking.yaml` 與 `docs/usecases/UC-*.md` 的 8 項），宿主缺檔時 skip 並寫明缺哪個檔；檔案存在時照常執行，斷言不變。原本在沒有這些文件的專案會 failed 或 setup error。產品碼不變。測試變更隨框架 v3.0.1 發佈；本版號在 v3.0.1 之後補升，tarrragon/claude 自下一版起一致。

**Version**: 1.25.0（2026-11-03）— `GRAPH_EDGE_TYPES` 新增 `uc_ticket_refs`：UC 的 `ticket_refs` 欄位，指向 Ticket，class 為 `see-also`，layer 為 `established`。`tracking_schema.json` 匯出同步，`test_schema_export.py` 補新邊的匯出斷言，一致性測試的邊計數隨之調整。

**Version**: 1.24.12 — 三份 SPEC 模板（`spec-template.md`、`component-library-spec-template.md`、`design-system-spec-template.md`）frontmatter 新增 `has_functional_requirements: true` 與行內註解，說明預設 true、只認小寫 true/false、false 時 FR 覆蓋檢查略過且輸出為未執行比對、宣告 false 但內容有以 FR 開頭的標題行報錯（行為以 `.claude/skills/spec/scripts/check_domain_coverage.py` 為準）。兩份專用模板預設同為 true。僅改模板，無程式碼變更。

**Version**: 1.24.11 — `doc validate` 對 EVT 的 consumers 非空檢查依 category 分流（依 `tracking_schema.EVT_CATEGORIES` 定義）：`domain_event` 仍必須非空，`process_event` 允許為空或缺鍵；producers 對所有 category 仍必填。`validate.py` 的 category 值域改引用 `EVT_CATEGORIES`，不再自持。同步 SKILL.md、event-template.md、validate docstring、測試檔頭敘述。測試：E1 對照（同一 fixture 只換 category，結果相反）、producers 空仍紅。`doc schema export` 輸出與型別表 JSON 不變。

**Version**: 1.24.10 — `doc validate DOMAIN-MAP-*` 與 `doc validate-paths` 新增 domain 唯一性檢查：兩份以上 DomainBundle 宣告相同 `domain` 值時 exit 1，訊息列出 domain 值與每份 bundle 的載體路徑（`DOMAIN-MAP-*` 只在自身 domain 重複時失敗；`validate-paths` 報出全部重複群組）。`_declared_domains` 語意不變（UC／SPEC 的 domain 引用仍以「至少有一份宣告」為準），重複由上述兩個入口擋下。測試：E2（重複 domain 兩入口皆紅且訊息含兩份路徑、多群組全報）、E1 對照（改為不同 domain 後兩入口皆綠、他處重複不連累無關 bundle）。`doc schema export` 輸出不變。

**Version**: 1.24.9 — `doc validate` 對非 data-contract 文件通過時的輸出改為先列「已執行且通過的檢查」，再依文件型別說明不適用項：UC 列出 domain 引用、`branch_from` 結構、主線 `next` 順序三項並說明 data-contract 章節 schema 不適用，輸出不再出現 `/spec validate`；SPEC（非 data-contract）列出 domain 引用檢查，保留改用 `/spec validate` 的路由提示。列為「通過」的只含實際檢查過內容的項目：語料沒有 DomainBundle 時 domain 引用檢查、UC 沒有結構化 flow 區塊時 flow 兩項檢查改列「略過」並寫明原因；PROP 等其他型別不印 `/spec validate` 與 UC flow 字樣，只說明沒有適用的檢查。僅改輸出文字，檢查邏輯與 exit code 不變，`doc schema export` 輸出不變。測試：E1（同一 UC 改前只印路由、改後列檢查項且無 `/spec`）、E2（flow 順序錯誤的 UC 仍 exit 1）、SPEC 路由保留對照。

**Version**: 1.24.8 — `doc validate DOMAIN-MAP-*` 新增 `depends_on_bundles` 成環檢查（自該 bundle 可達的環，含自指；exit 1 並列出
`A -> B -> A` 路徑）。`doc validate UC-*` 新增 flow `branch_from` 結構檢查：指向不存在的步驟、自指、成環各自 exit 1 並列出檔案、
`flow[<id>].branch_from` 位置或環路徑。測試：E2（bundle 二環／自指／三環且入口不在環上、branch_from 懸空／自指／二環各一個該紅 fixture）、
E1 對照（無環依賴、合法分支鏈）。`test_schema_export.py` 的 E2 測試改對照 `TYPE_TABLE_COMPAT_VERSION`，不再寫死版本字面
（調高 VERSION 後產生版本仍為常數的鑑別力保留）。型別表 JSON 內容不變。

**Version**: 1.24.7 — 新增 `doc validate-paths` 子命令與非 domain 路徑清單載體 `docs/non-domain-paths.yaml`（路徑與鍵名
`non_domain_path_patterns` 宣告於 `tracking_schema.py`，值格式沿用 `check_path_pattern_format`）。一次檢查全部 DomainBundle
的 `path_patterns` 與本檔（exit 1 列出檔案、值與原因）：格式、同檔重複、與任一 `path_patterns` 同字串、路徑不存在。三態：檔案缺席
＝未宣告（`read_non_domain_paths` 回 None）、`[]` ＝宣告無非 domain 路徑、缺鍵或非清單＝格式錯誤（不當成缺席）。`doc schema export`
新增 `non_domain_paths_file`／`non_domain_paths_key` 兩鍵，`TYPE_TABLE_COMPAT_VERSION` 升為 2.77.1 並重產
`tracking_schema.json`。新增 `templates/non-domain-paths-template.yaml`。測試：E2（格式、同檔重複、與 path_patterns 同字串、路徑不存在、缺鍵各一個該紅 fixture）、
缺席／顯式 `[]`／缺鍵三者讀取對照。

**Version**: 1.24.6 — `doc validate UC-*` 新增 flow 區塊順序一致性檢查：主線步驟（`branch_from` 為空）的
`next` 須等於清單中下一個主線步驟（末步為空），分支步 `next` 不受限；不一致時 exit 1 並列出檔案與
`flow[<id>].next` 位置。修正 `doc validate DOMAIN-MAP-*` 的 `path_patterns` 錯誤位置：原固定組為
`docs/spec/{domain}/domain-map.md`，根層載體 `docs/domain-map.md` 會印錯路徑，改輸出 bundle 實際載體路徑。
測試：E2（主線 next 跳過／末步帶 next／根層載體各一個該紅 fixture）、E1 對照（順序一致、分支步任意 next、
主線跳過分支步合法）。

**Version**: 1.24.5 — DomainBundle 新增選填 frontmatter 欄位 `path_patterns`（專案根目錄相對的字面路徑前綴清單，
非 glob；`/` 結尾為目錄前綴）。三態：欄位缺席＝未宣告（`read_path_patterns` 回傳 None，不得正規化為 `[]`），
顯式 `[]` ＝宣告不擁有任何路徑，兩者對 validate 皆合法。`doc validate DOMAIN-MAP-*` 新增檢查（exit 1 並列出檔案、
值與原因）：型別非字串清單、格式（絕對路徑、`./` 開頭、含 `..`、glob 字元與反斜線）、同字串跨 bundle 或同 bundle
內重複、指向的目錄／檔案在專案根目錄不存在；不同 bundle 的巢狀前綴合法（比對語意為最長前綴命中，由消費端實作，
註解寫在 `tracking_schema.py`）。型別表 JSON 內容不變，`TYPE_TABLE_COMPAT_VERSION` 維持 2.77.0。測試：E2（每條
檢查各一個該紅 fixture）、E1 對照（缺席、空清單、巢狀前綴合法）、缺席與顯式 `[]` 讀取結果不同的對照。

**Version**: 1.24.4 — 修正相對路徑引數被解析到 skill 目錄的問題：shim 以 `uv run --directory <skill_dir>` 啟動，
行程 cwd 與 PWD 皆被改成 skill 目錄，`doc uc verify docs/usecases` 回報「指定路徑不存在」（rc=2），絕對路徑才通過。
shim（`install-skill-clis.py` 的 `shim_body`）改在切換目錄前把呼叫者 cwd 放入 `SKILL_CLI_CALLER_CWD`；
`doc_system/cli.py` 新增 `restore_caller_cwd()`，`main()` 起始時讀回並 chdir，未設定（非 shim 啟動）時不動 cwd。
既有 shim 需重跑 `install-skill-clis.py` 才生效。測試：E1（主倉庫與 worktree 情境各一，相對與絕對路徑結果一致）、
正向對照（不存在路徑仍 exit 2）、無環境變數時 cwd 不變。

**Version**: 1.24.3 — `doc validate` 對 `UC-*` 與 `SPEC-*` 新增 domain 引用檢查：UC 結構化 flow 區塊的 `traverses`
與 SPEC frontmatter 的 `depends_on_domains`，每個值須為某份 DomainBundle（`docs/spec/*/domain-map.md`）已宣告的
`domain`，精確字串比對；未宣告回 exit 1 並列出檔案、欄位位置與值。語料沒有任何 DomainBundle 時不檢查。
新增 `tracking_schema.find_undeclared_domain_names`。測試：E2（未宣告值 exit 1 並列出位置）、E1 對照（同批
fixture 換成已宣告名稱 exit 0）、無 DomainBundle 語料不報錯。

**Version**: 1.24.2 — `schema_generated_at_framework_version` 語意改為「型別表相容版本」（用戶裁決 A）：
值取自 `tracking_schema.py` 新增常數 `TYPE_TABLE_COMPAT_VERSION`（初值 2.77.0，即型別表最後一次變更時的
框架版本），`doc schema export` 不再讀重產當下的 `.claude/VERSION`；只在型別表變更時手動升版。
鍵名不改：改名會影響所有舊 consumer，舊 consumer 照舊寫入的框架版本與常數同屬一條遞增序列，App 閘門
無需修改。`tracking-schema-json-staleness-guard-hook.py` 移除 `VOLATILE_KEYS`，此鍵的值變動現在會被
內容比對偵測。重產 JSON 零差異。測試：E2（調高 VERSION 後重產，產生版本維持常數）、E1 對照（常數變更則
產生版本跟著變）、守衛正向對照（手改該鍵須被攔下）。

**Version**: 1.24.1 — DomainBundle 新增選填出邊 `depends_on_bundles`（bundle 層級依賴，目標為另一份
domain-map 的 id）與對應 B 層 proposed 邊型 `bundle_dependency`（class `ordering`、many、
`directed`、無反向欄位）；established 12 條與其他既有邊型不變，與 `domain_dependency`（domain 名稱層級）
並存不取代。`tracking_schema.py` 新增 `extract_bundle_dependencies()`（缺欄位／null 為無出邊、純量
正規化為清單）與 `find_dangling_bundle_dependencies()`；`doc validate DOMAIN-MAP-*` 檢查出邊
目標存在（懸空則 exit 1，找不到來源文件 exit 2）。`REF_FIELDS` 補列 `depends_on_bundles`。新增
`templates/system-layer-template.md`（跨 domain 的分層與依賴方向、通道、邊界決策、容錯策略、待決事項），
`domain-map-template.md` 升 2.4.0（frontmatter 補欄位並互連）。`tracking_schema.json` 已用正式指令重產，
`schema_generated_at_framework_version` 由 2.60.13 升為 2.77.0：新邊型使 `edge_types` 多一個鍵，
以產生版本作為相容閘門的消費端須同步內建副本（本專案由其內建副本票承接）。測試：新增
`test_bundle_dependency.py`（E1 帶與不帶出邊產物不同、E2 懸空出邊報錯含正向對照）；B 層邊期望由 4 條改為 5 條。

**Version**: 1.24.0 — `GRAPH_EDGE_TYPES` 每個邊型新增方向性欄位 `direction`
（值域 `directed`／`undirected`，常數 `EDGE_DIRECTION_VALUES`），`doc schema export` 匯出的
`edge_types` 全欄位帶出，`tracking_schema.json` 已用正式指令重產。欄位採字串列舉而非布林，
與 `class`／`layer`／`forward_cardinality` 同為具名值域。僅 `association`（`relatedTo`）為
`undirected`（上游明文宣告語意對稱、消費端做 1-hop symmetric closure）；其餘 15 個邊型為
`directed`。`spec_association`／`uc_association`／`proposal_association` 與 `association` 同為
`see-also`，但上游未宣告對稱，判準是明文宣告而非 `class`，故為 `directed`。新增
`find_edge_types_with_invalid_direction()` 檢核缺欄位或值域錯誤的邊型定義；
`test_schema_export.py` 新增 `TestEdgeDirection`（16 個邊型值逐一斷言 + 缺欄位／值域外的正向
對照輸入）。`references/tracking.md` 新增「方向性」段；範本未列 `edge_types` 欄位，無需同步。
`schema_generated_at_framework_version` 刻意維持 2.60.13：舊消費端解碼時忽略多出的欄位；
開始讀取方向性欄位的消費端，在已知版本範圍內對缺少的欄位以內建表補值，故同一版本號下
JSON 有無此欄位皆能正確處理（前提是該消費端的內建表已帶此欄位）。待消費端內建版本升版時，
產生版本與內建版本一起升。更正 1.23.0 條目的產生版本號維持理由：消費端並非不讀
`edge_types`；維持原值的依據是新欄位在舊消費端被忽略，且新消費端在已知版本範圍內，以內建表
補足缺少的欄位。

**Version**: 1.23.0 — `GRAPH_EDGE_TYPES` 每個邊型新增正向基數欄位 `forward_cardinality`
（值域 `one`／`many`，常數 `EDGE_CARDINALITY_VALUES`），宣告 `forward_field` 可有一個或多個終點；
`doc schema export` 匯出的 `edge_types` 全欄位帶出，`tracking_schema.json` 已用正式指令重產。
`provenance`（`source_proposal`）為 `many`（可寫清單；純量視為單項清單），`spawn`／`blood`／
`discovery`／`branching`／`returning` 為 `one`，其餘清單型欄位為 `many`。新增
`find_edge_types_with_invalid_cardinality()` 檢核缺欄位或值域錯誤的邊型定義。
`references/tracking.md` 與五份範本註解寫明 `source_proposal` 可為清單。
`test_schema_export.py` 新增 `TestEdgeForwardCardinality`（16 個邊型值逐一斷言 + 缺欄位／
值域外的正向對照輸入）。**消費端注意**：`source_proposal` 讀取須先正規化為清單。
`schema_generated_at_framework_version` 刻意維持 2.60.13：App 的「已知範圍」判準拿此值與內建值
比對，高於內建即判不相容；本次只在 `edge_types` 加欄位而 App 不讀 `edge_types`，實際仍相容。
待 App 開始讀此欄位時，產生版本與 App 內建版本一起升（處置同 1.22.7）。

**Version**: 1.22.7 — Ticket 型 `id_pattern` 由
`^[\w.]+-W\d+-\d+$` 改為 `^[\w.]+-W\d+-\d+(\.\d+)*$`，接受 ticket CLI 自產的子票 ID
（`NNN.M`、`NNN.M.K`）；`tracking_schema.json` 已重產，`schema_generated_at_framework_version`
刻意維持 2.60.13。`test_tracking_schema_conformance.py` 新增
`TestTicketIdPatternSubTicketDiscrimination`（子票匹配 + 殘缺 ID 被拒的正向對照）。canonical 修正追蹤
tarrragon/claude#99（已隨 canonical v2.62.0 同步）。

**Version**: 1.22.6 — 每個以檔案為 carrier 的節點型別（PROP／SPEC／UC／Ticket／DomainBundle／EVT）
新增機器可比對的 `carrier_path_patterns`（清單，每項為 `{pattern, specificity}`，pattern 與
`id_pattern` 同一 python-re 方言；specificity 為二元組 `[literal_segment_count,
cross_segment_wildcard_count]`，不設第三層）；FlowStep 因 carrier 非檔案路徑不適用，新增
`CARRIER_PATH_TYPES` 集合供查表。同一型別的多個替代路徑（DomainBundle 的 per-domain 巢狀
形態與根層形態）拆成清單中的獨立項，各自計算具體度。具體度比較僅在同一路徑可能同時命中
多個型別時才有意義（目錄不重疊的型別對打平不影響分類）；兩層皆同視為打平即為 schema 歧義，
交由消費端回報，不引入任何額外層次悄悄消歧。`doc schema export` 匯出新增
`carrier_path_types` 與 `carrier_path_specificity_semantics` 兩鍵。
`test_tracking_schema_conformance.py` 新增 `TestCarrierPathPatternConformance`：domain 目錄內
README.md 不命中 SPEC 模式、`docs/spec/{domain}/domain-map.md` 同時命中 SPEC 與 DomainBundle
且 DomainBundle 巢狀形態具體度較高、對「正向樣本會命中對方模式」的型別對斷言二層具體度不
平手、示範兩個重疊且二層相同的模式會被判為打平、DomainBundle 具體度回歸測試（改成 <= SPEC
即翻紅）。既有 `test_node_and_edge_tables_share_same_layer_field_name` 因新欄位值為 list
（unhashable）補 `isinstance` 防護。`tracking_schema.json` 已重產同步。

**Version**: 1.22.5 — 覆核修正 1.22.4 引入的行為退化：`validate.py` 的 EVT 完整性判定改讀
schema 的 `find_missing_completeness_fields`（只判斷欄位是否存在）後，id/name/canonical_name/
category 四個識別／顯示欄位原有的「值不能為空」規則遺失，`category: null` 或 `name: ""` 會誤
通過驗證。補回這四個欄位的值非空附加規則（EVT 型別專屬，不屬圖譜 schema 通用完整性語意），
錯誤訊息「必填欄位值不可為空」與「缺少必填欄位」區分；`test_validate_event.py` 新增 3 個正
向對照測試（`category: null` 拒絕、`name: ""` 拒絕、欄位完全缺漏走缺少欄位訊息不與空值訊息
混淆），已實測拿掉附加規則後前兩項翻紅。

**Version**: 1.22.4 — 依 #99 第三項裁決（2026-09-24）實作圖譜 schema 完整性集合語意：
`tracking_schema.py` 新增 `find_missing_completeness_fields()` 共用判斷（欄位必須存在，值可為
`None`／`[]`，用鍵存在而非真值判斷），並新增 PROP／SPEC／UC＝{id,title,status}、DomainBundle＝
{id,domain} 識別與顯示最小集，連同既有 EVT／FlowStep 完整性集合併入 `COMPLETENESS_FIELDS` 總表；
`doc schema export` 匯出新增 `completeness_fields` 與 `completeness_semantics` 兩鍵，明示空值合法
語意，`tracking_schema.json` 已重產同步；`validate.py` 的 EVT 完整性判定改讀 schema 集合，
producers/consumers 非空規則保留為 EVT 附加規則；`test_tracking_schema_conformance.py` 新增鑑別
對照測試（鍵缺漏應紅、null／[] 應綠，改回真值判斷時 12 項翻紅），`test_schema_export.py` 新增斷言
確認 JSON 含兩鍵且 FlowStep 集合含 traverses；`references/usecases.md` 的 next／branch_from／
return_to／emits／consumes 欄位表改寫為「欄位必須存在、值可為空」。Ticket 型別不在此設完整性集
合，欄位權威在 ticket skill。

**Version**: 1.22.3 — 修 doc 第 5 批出題判定發現的 8 則條文讀歪點（`component-library-spec-template.md`）：
〈1. 形態因素矩陣〉多形態契約結構句改列 (1)(2)(3) 三類並補容器與子節加欄的差異理由（避免誤讀為容器
亦可加欄、「其餘子節」指涉不明）；〈尺寸契約〉引言補一句說明視窗尺寸鍵不代表換版型的觸發來源（觸發
來源仍是使用者設定）；〈回饋通道子表〉補「游標變手形」僅為例示非窮舉，並給出通道具體到形式的一般
判準；〈內容角色〉引言補判定順序（先問是否描述同一件事、成立者不再逐部分歸類）與標籤／數值邊界
（分級圖示呈現的量仍屬數值）；〈回饋契約〉「對應狀態邊」句拆解「列」字兩種字義（格內並列 vs 表格
列）；〈回饋契約〉服務不可用定義補一句括號例示非窮舉，涵蓋發出前即失敗的情形；〈回饋契約〉三層
回饋模型補一句釐清「承載哪一層」僅判定等待階段，結果段不另計層。以上皆為既有文字的邏輯延伸或明示
既有對比結構，出處見對應 Ticket Solution 出處表，讀法未變（僅排除誤讀）。另有 1 則新判準（組合規則
「內距與鄰件間距的分界」）因無現存出處，未落檔，草稿留待對應追蹤票。

**Version**: 1.22.2 — 落檔前版轉草稿的 8 則新判準評估結論（獨立評估者逐則查證 + 用戶裁示）：
元件庫規格範本〈2. 狀態綁定模式〉樂觀更新政策補一句，明文伺服器拒絕不保證途中未發生外部效果，
還原完成當下仍存在的外部後果不分先後一律計入；`design-system-spec-template.md`〈10〉整節改寫——
視覺 token（含元件尺寸）一律集中，不看消費者數量，消費者範圍表與決策表僅約束視覺 token 以外的
純業務常數，強制規則末條同步改寫（純業務常數不受集中規則約束，位置依決策表第二題決定）；消費者
範圍表第二列「跨層使用」子句移除（與決策表第二題僅比對 domain 數量對齊，二擇一擇「兩處都不加」，
理由：視覺 token 已由首句無條件集中，「跨層使用」作為業務常數的獨立觸發條件已無實例場景，保留只
會製造與決策表不一致的第二種判準）；方法論〈降級不解除回饋義務〉Action 與範本〈回饋契約〉降級段
同步補一句，收斂後表現與正常狀態同形時須含降級標示，判準路由 `event-flow-load-arbitration-methodology`
〈8. 部分降級〉；播報替代改記於〈無障礙〉子節（回饋通道子表不再承載），定位提示「焦點移入 + 播報」
併入「焦點順序與操作路徑」列；範本開頭新增 `{…}` 記號約定（只放待替換內容，規則寫括號外），逐處
檢查後將 8 處埋在大括號內的規則移出（形態尺寸適應策略、按下確認掛載點提醒、對應狀態邊狀態名判準、
無障礙狀態變化播報判準、組合規則表格欄內距、測試點事件觸發檢查項、排列不變式最小間距、尺寸契約
最小命中區）；範例檔 E-16 契約表欄位改回單欄格式（「足夠／不足」併入「該形態輸入精度」欄）以符
契約表欄名須取自受管詞彙之判準，E-18 動作欄移除欄內夾帶的偽分欄改寫為描述句；範本〈7. 豁免清單〉
不新增第五類豁免，套件提供而由頁面直接使用之元件封裝失敗後改指定走元件票，E-24 範例第一列同步
改判。內距與鄰件間距的分界不在本版定義，留待對應追蹤票處理。

**Version**: 1.22.1 — 讀者探針閘門第 5 批出題附記盤點 15 條條文風險 + 2 項依據部分只在範例 +
1 項範例附註判定出處，共 18 項逐項處置：4 項為既有文字的邏輯延伸或路由補強（非新判準），已落檔——
元件庫規格範本〈回饋契約〉三層回饋模型段補一句，說明方法論〈掛載點〉「第二層（服務受理）」
「第三層（event 效果）」即 ux-design-evaluation 三層回饋模型的第 2、3 層，非另立編號；〈狀態矩陣〉
互動瞬態定義補一句，明文「只存在於輸入裝置事件期間」為典型例示非判準本身，判準以是否對外暴露為準；
`usecase-template.md`〈ID 設計注意事項〉新增一句明文 `branch_from` 依實際分岔點而非散文標題編號位置；
`design-system-spec-template.md`〈10. 常數配置策略〉補「跨層」定義，依 `domain-map-template.md`
依賴方向 DAG 判定，presentation／data 依賴 domain 不算跨層。範例附註判定（CLI 預填值為合法示範
答案）與框架容器括號是否窮舉的判定（另有追蹤票處理中）查證後皆有既有條文依據或已分派，未落檔
改動。其餘 9 項（含 design token 消費者範圍表與強制規則的直接衝突、純業務常數例外與決策表的直接
衝突等）需新判準，草稿留待 WRAP 評估，本版未落檔。

**Version**: 1.22.0 — 落檔讀者探針閘門盤點 doc skill 剩餘 6 項「條文查無」判定的階段 2 WRAP 評估結論
（獨立評估者建議全數採用，經用戶裁決）：元件庫規格範本〈4.{N}〉內容角色引言補標題／內文／標籤／
數值四類一般定義（不看媒介，文字或圖示同判）；〈狀態矩陣〉引言補路由句指向 `ux-design-evaluation`
skill `screen-state-matrix.md`〈四欄定義〉（四欄填法不重述），同步策略欄改以「值何時顯示、相對服務
回應的時點」定義三選項並明文與樂觀更新政策的合法性關係；〈回饋契約〉引言補「對應狀態邊」一事件多邊
須逐條列出的路由句（改引方法論既有句，非新判準）；
`component-library-bidirectional-constraint-methodology.md`〈元件文字歸屬〉「強語意預設文案」列補
一般判準（文案用字是否只由元件自身語意決定、跨呼叫情境不變）；範例檔〈框架容器「加一列安全區」的
適用範圍〉刪除缺乏依據的「對話框留白由尺寸契約承接」產出句與對應驗證題，改為「不屬範本列舉的框架
容器」。至此 doc skill 本輪盤點 10 項判定（階段 1 四項 + 階段 2 六項）全數落檔。

**Version**: 1.21.0 — 讀者探針閘門第一輪實證發現元件庫規格範本 4 處「範例靠的判定，條文查無或只部分覆蓋」
缺口，逐句補條文依據（皆為既有文字的邏輯延伸或路由補強，非新判準）：狀態矩陣「來源」欄補「推導結果只存於
元件內部、不對外暴露者依二分類歸互動瞬態」（互動瞬態／資料態二分類的邏輯完備性）；回饋契約補「三層回饋
模型」段，路由至 `ux-design-evaluation` skill `interaction-feedback.md`〈三層回饋模型〉與
`interaction-feedback-waiting-and-notification.md`〈時間門檻與回饋策略〉的時間帶門檻，並明文只填層名視為
未完整回答；「降級不解除回饋義務」補「前提條件」的定義（該表現實際依賴的機制或資源，如通道可用性，依方法
論定義逐案指認）；實作註記明文「契約值的數值本身改變一律屬契約值變更」。另有 6 項判定經查證條文與跨 skill
文件皆無依據，屬新增判準需求，草稿與影響範圍記於對應 ticket 的 Problem Analysis，本版未落檔（不改變既有
判定）。

**Version**: 1.20.0 — 補齊元件庫規格範本 DOC-1 稽核最後一項缺口（W13 測試點粒度，用戶裁決）：回饋契約
每個已定義事件各自一則測試，涵蓋其觸發與呈現，不併入「一支測試逐一渲染全部變體與狀態」的測試契約項；
範本〈測試點〉checklist 與範例對應【產出】【驗證】段的 `{待用戶裁定：...}` 佔位皆已換成此裁決文字。至此
DOC-1（doc CL 範本）稽核範圍 15 項（C7、W2-W8、W10-W16）全數落檔完成。

**Version**: 1.19.0 — 落檔獨立評估者對 DOC-1 稽核第 2 階段 12 項條文草稿的 WRAP 評估結論，11 項定稿（W2、
W3、W4、W5、W6、W7、W8、W10、W12、W15、W16）：形態因素矩陣補外接裝置不構成新形態的判準與多形態展開
七項清單、回饋通道子表補三選一格式與追蹤票要求、樂觀更新政策改以「回滾後是否留下外部後果」定義低風險、
元件清單層級欄改以「是否承載本專案領域語意」判定（不採複用次數，避免推翻既有規格歸類）、內容角色補「描述
動作／對象／值」判準並解除角色與 slot 一一對應、變體與狀態矩陣分界改錨定方法論狀態集列舉、回饋契約失敗
路徑補以「使用者下一步」定義的四結局、i18n 表補呼叫端傳入文字的標註列規則、第 6 章原生佈局原語依使用位置
（元件庫內部實作 vs 頁面層排列）分流判定、第 7 章豁免條件 1 補套件提供元件與套件內部生成元件樹的分類要求。
W6、W15 兩項原草稿經 WRAP 判定會推翻既有規格既定歸類，改採替代條文（上提既有規格的語意定義為範本條文，
規格零改動）。W13（測試點粒度）僅落檔「不可用 + 替代」用字修正與替代通道須渲染驗證兩點，測試組織粒度
（一事件一條 vs 併入既有測試）屬使用者風格偏好，範本與範例對應位置留佔位待裁定。全部 11 項的範例同步
改寫（三段鏈式範例的【輸入】【產出】【驗證】對應段落）與範本條文同批完成。

**Version**: 1.18.0 — 修補元件庫規格範本 slot 契約「文字來源」強語意預設判準的條文缺口（DOC-1 稽核 C7，
Critical）：範本明寫三條件 AND 完整條文（走 i18n 系統非字面、參數可覆蓋、key 列入元件 API 契約），並補一句
「key 本身由元件持有不開放替換，可覆蓋的是插值參數」消解「參數可覆蓋」與「key 是否可換」的混淆；同步修正
範例檔對應條目「取消」按鈕一列——原「參數不開放覆蓋」易被讀成違反條文的「參數可覆蓋」，改為「無插值參數」
並加一則檢驗問句釐清「無插值參數」與「參數存在但禁止覆蓋」的差異。另修正〈框架容器「加一列安全區」的適用
範圍〉範例的判準句：原「毗鄰系統 UI」為條文未寫的抽象標準，改回引用範本〈容器亦為元件〉條文明列的「頁面根
堆疊、殼層」枚舉類別，消除依據句無法回溯條文的缺口。本版只處理範本與既有條文一致、可直接補指向或改範例的
兩項；同批稽核發現的其餘缺條文項（W2-W8、W10、W12-W13、W15-W16）已列草稿於對應 ticket，待簽核後另行整合。

**Version**: 1.17.0 — FlowStep 新增必填欄位 `traverses`：本步驟直接觸及的 domain 公開面，domain 名字串清單
（0..n）。欄位必存在，純畫面步驟（畫面狀態屬 layer 而非 domain）填空清單；經依賴邊間接到達的 domain 不列；
語意對應 domain map 的「貫穿」，貫穿數由消費端聚合。取代「每步單一 domain」的設計——單值無法表達一步觸及
多個 domain，也迫使純畫面步驟硬塞 domain。`FLOWSTEP_REQUIRED_FIELDS` 納入本欄位並於 schema 註解寫明語意；
conformance 測試改為檢查 `docs/usecases/` 下全部已回填的 UC（原只檢查一份），新增欄位契約檢查（缺欄位、
非清單、元素非字串皆攔下，空清單合法）與對應的正向對照測試；`references/usecases.md` 欄位表與
`templates/usecase-template.md` 骨架及範例補上本欄位。`tracking_schema.json` 不含必填欄位常數，無需重新
export。doc CLI 尚無 FlowStep 欄位驗證入口，本版不新增。

**Version**: 1.16.0 — 補齊元件庫規格範本兩處「判準藏在範例、條文沒有」的缺口（複驗發現讀者只讀範本主文
時各自代入不同架構假設，範例雖已內含判準但未反映到條文本身）：
(1) 狀態矩陣「來源」欄條文明寫判準——以值的儲存位置與可讀取範圍判定，推導值（如表單驗證結果）依其推導結果
的儲存位置判定、不看最初觸發者；範例檔對應條目移除「通常」這類以慣例覆蓋架構假設的寫法，改在【輸入】明寫
前提並補一列前提相反時（驗證結果只存在元件本地）判為互動瞬態的對照，驗證段檢驗問句改為引用新條文。
(2) 第 4 章尺寸契約「{視窗尺寸 N} 下的行為」選項明寫「換版型」僅限第 1 章策略 (b) 使用者可選版型觸發，依
視窗寬度自動切換者不得選；範例檔〈尺寸適應策略與「換版型」是否違反禁自動切版〉判準句改為引用此條文。

**Version**: 1.15.0 — 新增 `examples/component-library-chained-examples.md`：依 chained-examples 規格為
`component-library-spec-template.md` 24 個缺範例位置補三段鏈式範例（外置範例檔，模板子節加路由句指向對應
條目，理由：範本供複製後填寫，逐點內嵌會使複製出的規格檔夾帶大量與專案元件無關的示範內容）；同步改寫兩處
既有內嵌示範——操作機制「該形態輸入精度」欄原只有結論值（足夠/不足）缺具體精度數值，改為「具體值 → 結論」
格式並補對照範例。容器判別粒度與空間不足策略公式粒度兩個決策點因與 `component-contract-design` skill 的
既有決策點合併，模板改為路由至該 skill 對應範例，不重複收錄。

**Version**: 1.14.0 — 元件庫規格模板〈回饋契約〉子節投影方法論新增的〈掛載點〉〈失敗路徑覆蓋〉〈降級不解除回饋義務〉三子節：子節說明段補三條款各一句（不得只在服務回應之後才成立／等待與結果須同格涵蓋成功／失敗／逾時／服務不可用四段／收斂狀態值須寫明可見表現），皆引用方法論子節不複製條文；回饋事件表按下確認、等待與結果兩列的「反應」欄佔位符補對應填寫提示；第 9 章驗收標準的回饋契約項同步補掛載點與失敗路徑覆蓋兩要求，與模板子節說明保持成對。同批落成的 `component-contract-design` skill 引導層見該 skill CHANGELOG 2.1.0。

**Version**: 1.13.0 — 元件庫規格模板投影上游方法論 1.14.0 的回饋契約升格：逐元件「互動反應」子節改名「回饋契約」（欄位改為事件／觸發者／反應／動畫 token／時間門檻／回饋通道每形態一欄／對應狀態邊／填寫者，六類事件預置列），狀態矩陣新增「來源」「同步策略」兩欄並補 hover（僅指標形態）／pressed 預置列，第 1 章形態因素矩陣的回饋通道展開為事件 × 形態子表，第 2 章狀態綁定模式新增「過渡提示觸發點」「樂觀更新政策」兩列，第 9 章驗收標準同步。模板表本列描述改為「依元件契約欄位表填寫（含回饋契約）」，不再寫死欄位數（DOC-GPD-003 計數處置——集合增減成員時描述不隨之失效）。

**Version**: 1.12.1 — 模板表的元件庫規格模板列由「逐元件九欄位契約」更正為十一欄位。上游方法論 1.11.0 已將契約擴為十一欄（新增操作機制與無障礙），本列的欄位數未同步；模板檔本身早已是十一欄，故此為描述落後於產物，非產物缺欄。

**Version**: 1.12.0 — 元件庫規格模板升為 first-class 文件類型：模板表新增「元件庫規格模板」列（逐元件契約、容器元件排列不變式、禁用對照、豁免清單），使用方式補其 cp 命令，Design System 規格模板列註明其涵蓋範圍為 token 層。模板本身擴為十一欄位契約（語意與內容角色、變體、狀態集、操作機制、尺寸契約、內容政策、slot 契約、組合規則、無障礙、測試契約、反例），形態因素矩陣改為操作方式驅動並補回饋通道、最小命中區、禁放區與安全區。

**Version**: 1.11.0 — 新增 `validate <SPEC-ID>` 子命令：依 frontmatter subdomain 分派章節 schema 驗證（data-contract 驗可攜性邊界原則/A.1-A.6/B.1-B.3/適用判準兩旗標非空；非 data-contract 明確路由 `/spec validate`，exit 0/1/2），對應 `doc_system/commands/validate.py`

**Version**: 1.10.0 — Domain 列表改為指引 `doc domain` 動態查詢，移除他專案（book_overview_app）的 extraction/platform/messaging 等固定清單（違反 framework-asset-separation）

**Version**: 1.9.0 — Domain Map 模板列補 §3 bundle 實作狀態驗證要求（`ls`/`grep` 驗證存在才標「已實作」，PC-APP-012 防護收編自 book_overview_app）

**Version**: 1.8.0 — data-contract 接線 doc create CLI（取代 cp 手動流程，取得自動編號/日期/tracking）+ 新增 `doc next-id` 唯讀查詢子命令

**Version**: 1.7.0 — data contract 升為 first-class 文件類型（五種→六種）：新增 DataContract 列 + data-contract-template 模板 + 使用方式 cp 命令

**Version**: 1.6.0 — domain map 升為 first-class 文件類型（四種→五種）：新增 DomainMap 列 + domain-map-template 模板 + 使用方式 cp 命令；saas 銜接節補「domain map 不因無 saas 而略過」調和說明——非 saas 起手由 version-bootstrap Step 2.5 從 domain-map-template 新建

**Version**: 1.5.0
**Last Updated**: 2026-07-26
