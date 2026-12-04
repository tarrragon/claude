# cognitive-load-assessment 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 2.1.4（2026-12-04）— 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 2.1.3（2026-11-10）— `references/file-split-by-contention.md` §3.3 補拆分收尾三項（各附做法與檢查方式）：〈清理殘留匯入〉（`ruff --select F401`，刻意轉出寫成冗餘別名或列入 `__all__`）、〈以 PEP 562 延遲轉出維持舊匯入路徑〉（模組層 `__getattr__` 最小範例，與 re-export 同樣保不住 patch）、〈以多重集合比對拆分前後的符號〉（AST 列頂層符號、排序不去重後 diff，抓得到「複製而非搬移」）。

**Version**: 2.1.2（2026-11-03）— `references/file-split-by-contention.md` 新增 §1.1〈計票樹前先看 commit 主旨〉：同一功能經多輪審查時，追修常另開新根票，計數前先依 commit 主旨把同一功能的票樹合併為一個主題，避免把「一個功能被反覆修」計成「多個主題搶改」。

**Version**: 2.1.1（2026-10-19）— `references/file-split-by-contention.md` §3.3 新增一列：拆分 portable skill 時，新模組的 docstring 不寫搬移來源的路徑與票號，來源改記在 commit 訊息（本地守衛的搬移豁免標記，不被推發佈庫時的可攜性檢查接受）。

**Version**: 2.1.0（2026-10-19）— 新增 `references/file-split-by-contention.md`：以「不同票樹反覆改同一檔」判斷何時拆分（門檻、同票樹與聚合檔的反例），附文字規則與 Python 的拆分流程（先鎖行為、分辨鎖位置的測試、patch 看呼叫端在哪裡查名稱、拆後比對兄弟模組）與驗收；SKILL.md 相關文件補路由。

**Version**: 2.0.0 - 合併 cognitive-load-review，新增 Code Review 模式和 references/
**Last Updated**: 2026-03-02
