# version-sequencing 版本紀錄

新到舊。版號權威是 `SKILL.md` frontmatter 的 `metadata.version`，本檔首條必須與它相等；規則見 `skill-design-guide` skill 的〈版號規則：合併時才取號〉。

**Version**: 4.0.1 — 文件：CHANGELOG 開頭句的版號規則改指 `skill-design-guide` skill 的〈版號規則：合併時才取號〉（原指向的「專案的 skill 同步規範」不存在）。skill 內容不變。

**Version**: 4.0.0 — 引用形式由檔案路徑改為指名身分（skill 用名字、規則用標題）。步驟 1 的輸入集合改以功能判準界定，不再列慣例路徑。交接契約表的「本框架的位置」欄保留檔名與欄位名——該處是介面規格（下游檢查器讀哪個欄位），不是閱讀指引。

**Version**: 3.1.0 — 更正 portable 分類為框架綁定；新增〈不變量 4 對散文型產物的落地形態〉（外部固定值對散文的形態是可重跑的命令與其固定輸出）；斷言票改為版本啟動閘門；交接契約補「誰在何時檢查」欄與 `depends_on: []` 顯式寫入要求。
