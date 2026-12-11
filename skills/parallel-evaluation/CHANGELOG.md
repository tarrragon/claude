# parallel-evaluation 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 1.4.0（2026-12-09）— 新增派發前提檢查兩項：`references/lens-prompts.md` 加「跨情境必填：受影響平台」欄（改動觸及路徑、檔案系統、shell、換行時須逐項回答 Windows Git Bash 行為）；SKILL.md 加「審查者能力核對」節（讀 commit diff 的視角只派有 Bash 的代理人，或 PM 先把 diff 放進 prompt）。

**Version**: 1.3.3（2026-12-04）— 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 1.3.2（2026-11-15）— 移除框架檔內的專案層級票號（規則 8 存量清理），改為自足敘述或佔位符；行為不變
**Last Updated**: 2026-11-15

**Version**: 1.3.1 — `references/integration-guide.md` 版本歸屬措辭同步 scope 凍結模型（2026-09-23）：「衍生問題進當前版本」改為依 `version-progression.md`〈版本生命週期〉分流
**Last Updated**: 2026-09-23

**Version**: 1.3.0 — 移除 basil opt-out 機制（universal_lens 統一不可跳過）+ 常駐委員加入情境移除冗餘列舉「（A-G）」改用「所有情境」
**Last Updated**: 2026-06-25

**Version**: 1.2.0 — 套用 compositional-writing 改寫：Worth-It Filter 段「核心原則 / 強制規則」改寫為三明示 Why / Consequence / Action，明示連結至 `.claude/rules/core/decision-trigger-binding.md` 規則 1 / 1.5；負向「禁止行為」保留並加正向錨點

**Version**: 1.1.0 - 新增 basil-writing-critic 常駐委員機制（情境 C/D/F/G 預設加入）+ `--skip-basil` opt-out 機制 + 常駐委員概念拆分（universal_lens / default_lens_per_scenario）
