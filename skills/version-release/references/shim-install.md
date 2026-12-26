# 修改 source 後無需重新安裝（shim 化）

> 由 `SKILL.md`〈修改 source 後無需重新安裝（shim 化）〉外移（內容逐字保留）。

> **重要**：本 skill 已改用 cwd-resolving shim，不走 `uv tool install`。shim 每次執行都 `uv run --directory .claude/skills/version-release` 當前專案源碼，修改 source 後改動即時生效，無 stale installed 問題。

**檢查 / 安裝指令**（SessionStart 會自動執行安裝）：

```bash
uv run --no-project .claude/scripts/install-skill-clis.py          # 安裝 / 更新 shim
uv run --no-project .claude/scripts/install-skill-clis.py --check  # 檢查是否已 shim 化（exit 0/1）
```
