# data-analysis-reporting 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.1.1（2026-12-26）— 本版變更：

- **五個漏收的測試檔搬到所屬套件的 tests/ 目錄**：原位置不屬任何套件的收集範圍，測試不會被執行。branch-worktree-guardian 同時補上 dev 依賴群組，讓套件環境有 pytest。

**Version**: 1.1.0 — description 加負面觸發，判讀公司財報改用 business-analysis；與 business-analysis 的反向路由同批加入。

**Version**: 1.0.0 — 初版。報表數字一律由驗證過的固定工具計算，AI 負責釐清需求、寫工具、查核與敘述。內容：四條禁令（不由模型生成數字、不用一次性腳本、敘述不重新手打數字、個資不進入 AI）、探勘邊界（AI 只讀結構、值域摘要與少量脫敏樣本）、入口判斷、六步流程（定義指標、資料契約、建工具、驗證、執行、敘述與審閱）、數字出處檢查腳本 `scripts/check_number_provenance.py`（比對規則：差距不超過顯示精度半個單位、百分比同時對百分點與比例、倍率先換算、不帶負號只比大小）、物件報酬率範例；references 三份：指標定義與資料契約、建工具與驗證、設計期報表接口評估。來源：用戶彙整的社群討論（AI 分析資料的幻覺累加、脫敏、公式驗證、預先計算再交給模型敘述）。
