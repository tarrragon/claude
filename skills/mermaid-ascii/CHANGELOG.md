# mermaid-ascii 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`pyproject.toml` 的 `[project].version`、`mermaid_ascii/__init__.py` 的 `__version__`，各處必須相等。規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.1.4（2026-12-26）— 本版變更：

- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。

**Version**: 1.1.3（2026-12-04）— 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。開頭句列出衍生住址。

**Version**: 1.1.2（2026-11-19）— 對齊版號住址：`pyproject.toml` 的 `version` 與 `mermaid_ascii/__init__.py` 的 `__version__` 由 1.0.0 改為與 `metadata.version` 相同。CLI 行為不變。

**Version**: 1.1.1（2026-11-11）— 文件：SKILL.md 的安裝段改述 shim 化後的做法（CLI 由 SessionStart 安裝為 cwd-resolving shim，改原始碼即時生效），移除 `uv tool install` 指示。CLI 行為不變。

**Version**: 1.1.0（2026-10-19）— 新增 dev 依賴群組，測試改由框架統一的測試入口執行。

**Version**: 1.0.0
**Last Updated**: 2026-03-02
