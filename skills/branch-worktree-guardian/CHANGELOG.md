# branch-worktree-guardian 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`；衍生住址為本檔首條、`pyproject.toml` 的 `[project].version`，各處必須相等。規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.0.5（2026-12-26）— 本版變更：

- **框架文件呼叫腳本改用 uv run**（tarrragon/claude#172）：文件中以 `python3` 或 `python` 直接呼叫框架腳本的命令，改為 `uv run --no-project <路徑>`；Windows 沒有 `python3`，照舊寫法執行即失敗。`fix_status.py` 與 `merge_gate.py` 另加 `--with pyyaml`。README 的工具需求表移除需另裝 pyyaml 的一列。新增測試擋下新增的舊寫法。Windows 沒有實機驗證。
- **五個漏收的測試檔搬到所屬套件的 tests/ 目錄**：原位置不屬任何套件的收集範圍，測試不會被執行。branch-worktree-guardian 同時補上 dev 依賴群組，讓套件環境有 pytest。

**Version**: 1.0.4（2026-12-04）— 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。開頭句列出衍生住址。

**Version**: 1.0.3（2026-11-19）— 對齊版號住址：`pyproject.toml` 的 `version` 由 0.1.0 改為與 `metadata.version` 相同。功能不變。

**Version**: 1.0.2（2026-11-13）— 〈修改 source 後必須重新安裝〉改為〈修改 source 後不需安裝〉：本 skill 沒有 CLI 入口，不經 `uv tool` 安裝，`scripts/` 一律從原始碼直接執行。原段落要求修改後執行 `uv tool install . --force --reinstall`，照做只會在 uv tool 環境多一份用不到的副本。

**Version**: 1.0.0
**Last Updated**: 2026-03-18
