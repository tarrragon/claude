"""sync-preserve.yaml 載入與解析（自 sync-claude-pull.py 純搬移）。"""

import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None



# 同步後還原 executable bit 的判準（首行 shebang 即 +x，非 shebang 不動）在
# lib/executable_bits.py，與 sync-claude-push.py 共用（tarrragon/claude#21）。
# 舊判準以目錄名 hooks/ 加 settings.json 反查為邊界，hooks/ 外的 shebang 腳本
# 在上游以 100644 追蹤時，pull 後失去執行權限。


# extract_skill_versions / format_skill_version_diff / report_skill_repo_drift /
# SKILL_DRIFT_PREVIEW_LIMIT 已提升至 .claude/lib/skill_version_diff.py，由本檔
# 頂部 import（消除與 sync-claude-push.py 的逐字重複）。


class PreserveParseError(ValueError):
    """備用解析器無法可靠解析 sync-preserve.yaml（訊息含原因、位置、處置）。"""


def load_preserve_list(claude_dir: Path) -> set[str]:
    """讀取 sync-preserve.yaml 中的本地特化檔案清單。

    若檔案不存在，回傳空集合（合法情境：專案未定義 preserve 清單）。
    若檔案存在但解析失敗，fail-loud（stderr 警告 + raise），不靜默回空集合。

    H：靜默回空集合會關閉全部 preserve 保護，導致本地
    特化檔案（settings.local.json 等）被遠端覆蓋。違反 quality-baseline
    規則 4（禁止靜默失敗），故 malformed preserve 改為 fail-loud。

    參數:
        claude_dir: .claude 目錄路徑

    傳回:
        set[str]: 需要保留的相對路徑集合（相對於 .claude/）

    例外:
        Exception: sync-preserve.yaml 存在但無法解析時拋出（fail-loud）。
    """
    preserve_file = claude_dir / "sync-preserve.yaml"
    if not preserve_file.exists():
        return set()

    content = preserve_file.read_text(encoding="utf-8")

    # 嘗試使用 PyYAML，若未安裝則用簡易解析
    if yaml is not None:
        try:
            data = yaml.safe_load(content)
        except Exception as exc:
            # fail-loud：雙通道可觀測性（stderr + raise），禁止靜默回空集合
            sys.stderr.write(
                f"[sync-pull] preserve 清單解析失敗，sync 中止以避免關閉全部 "
                f"preserve 保護: {preserve_file}: {exc}\n"
            )
            raise
        if isinstance(data, dict) and isinstance(data.get("preserve"), list):
            return set(data["preserve"])
        # 結構不符（非 dict 或 preserve 非 list）：可能 YAML 合法但格式錯誤
        if data is None:
            return set()
        sys.stderr.write(
            f"[sync-pull] preserve 清單格式錯誤（預期 dict 含 preserve list）"
            f"，sync 中止以避免關閉全部 preserve 保護: {preserve_file}\n"
        )
        raise ValueError(
            f"sync-preserve.yaml 格式錯誤：預期 'preserve:' 為 list，"
            f"實際得到 {type(data).__name__}"
        )

    # 簡易 fallback 解析：讀取 "- path" 格式的行
    #
    # fail-loud：簡易解析器只支援「preserve: 後接 '- path' 區塊清單」這一種
    # 格式。遇到無法可靠解析的結構（tab 縮排、inline flow 清單 'preserve: [...'）
    # 時，必須 fail-loud（stderr 警告 + raise），不可靜默回空集合——靜默回空
    # 會關閉全部 preserve 保護，導致本地特化檔案被遠端覆蓋（違反 quality-baseline
    # 規則 4，禁止靜默失敗）。
    paths: set[str] = set()
    in_preserve = False
    for line in content.splitlines():
        if "\t" in line:
            # tab 縮排是 YAML 語法錯誤，簡易解析器無法可靠處理
            raise PreserveParseError(
                f"sync-preserve.yaml 含 tab 縮排，無 PyYAML 時無法可靠解析"
                f"（位置：{preserve_file}）。處置：改用空白縮排，或安裝 PyYAML 後重跑。"
            )
        stripped = line.strip()
        if stripped.startswith("#") or not stripped:
            continue
        # 鍵行值：去除 YAML 行尾註解（'#' 前須有空白才算註解）與所有空白
        key_value = re.split(r"\s#", stripped[len("preserve:"):], maxsplit=1)[0]
        key_value = "".join(key_value.split())
        is_preserve_key = stripped.startswith("preserve:")
        if is_preserve_key and key_value == "":
            in_preserve = True
            continue
        if is_preserve_key and key_value == "[]":
            # 合法 YAML、語意為空清單（有 PyYAML 時同樣解析為空）
            in_preserve = False
            continue
        if is_preserve_key:
            # 非空 inline flow 清單，簡易解析器無法處理
            raise PreserveParseError(
                f"sync-preserve.yaml 使用非空 inline flow 清單，無 PyYAML 時無法"
                f"可靠解析（位置：{preserve_file}）。處置：改寫成區塊清單"
                f"（preserve: 後每行 '- path'），或安裝 PyYAML 後重跑。"
            )
        if in_preserve and stripped.startswith("- "):
            # 去除行尾註解（'#' 前須有空白才算註解），與鍵行規則一致
            paths.add(re.split(r"\s#", stripped[2:], maxsplit=1)[0].strip())
        elif stripped and not stripped.startswith("#"):
            # 只有非空、非註解的行才關閉 preserve 區塊
            in_preserve = False
        # 空行和註解行不影響 in_preserve 狀態
    return paths
