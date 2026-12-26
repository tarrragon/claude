"""Skill 版本摘要與漂移報告 — sync-claude-push.py / sync-claude-pull.py 共用。

沿革：extract_skill_versions 與 format_skill_version_diff 原在 push、pull 兩腳本
各自定義一份逐字重複的實作（建立時各自複製）。report_skill_repo_drift 原
只存在於 push（後改為呼叫 skill-sync 的 public
`sync_status_report`），pull 端從未對稱呼叫——但 pull 才是本地 skills 被遠端覆寫
的時刻，漂移在 pull 之後產生的機率高於 push 之後。本模組將三者提升至 .claude/lib/
供兩端 import，消除重複並讓 pull 收尾也能輸出同格式的漂移報告（ARCH-BAL-016：
避免恢復對稱呼叫時又各自重寫一份）。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Iterator, NamedTuple

from lib.skill_case_guard import warn_skill_md_case_mismatch
from lib.sync_exclude_manifest import load_sync_skills_config

# 分歧清單的顯示上限。超出者以「另有 N 個」帶過，完整清單由 skill-sync 取得。
SKILL_DRIFT_PREVIEW_LIMIT = 10

# 全格式一致的 **Version**: X 行（CHANGELOG.md 頂端條目與舊格式 SKILL.md
# body 皆用此字面）。只認行首的條目、只擷取 semver 本體：條目常寫成
# 「**Version**: 1.3.5（日期）— 說明」，取到第一個空白會把全形日期尾綴帶進
# 版號；CHANGELOG 開頭說明句也會以行內字面提到 `**Version**:`，不錨定行首
# 會先命中說明句。可選的前綴 v 不計入擷取值。
_VERSION_LINE_RE = re.compile(
    r"^\*\*Version\*\*:[ \t]*v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)",
    re.MULTILINE,
)
# SKILL.md frontmatter 內巢狀於 `metadata:` 區塊的 `version:` 欄位（新格式）。
_METADATA_BLOCK_RE = re.compile(r"^metadata:[ \t]*\n((?:[ \t]+\S.*\n?)*)", re.MULTILINE)
_METADATA_VERSION_RE = re.compile(r"^[ \t]+version:\s*(\S+)", re.MULTILINE)
# SKILL.md frontmatter 頂層（非巢狀於 metadata: 之下）的 `version:` 欄位——
# 部分第三方 skill 的 frontmatter schema 與本專案慣例不同，仍以此欄位表示
# 版本（如 `impeccable` skill）。
_TOPLEVEL_VERSION_RE = re.compile(r"^version:\s*(\S+)", re.MULTILINE)
# frontmatter 頂層的 metadata 鍵（不論寫法能否讀出 version），外部格式判定用。
_METADATA_KEY_RE = re.compile(r"^metadata[ \t]*:", re.MULTILINE)


def _extract_changelog_version(skill_dir: Path) -> str | None:
    """讀取同目錄 CHANGELOG.md 最上方（新到舊排序，見各檔頂部說明）的
    **Version** 條目。這是衍生住址，權威來源是 frontmatter 的
    `metadata.version`（見 extract_skill_versions）。
    """
    changelog = skill_dir / "CHANGELOG.md"
    if not changelog.is_file():
        return None
    try:
        text = changelog.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    m = _VERSION_LINE_RE.search(text)
    return m.group(1) if m else None


def extract_frontmatter_metadata_version(text: str) -> str | None:
    """從 SKILL.md YAML frontmatter 巢狀的 `metadata.version` 欄位擷取版本號。

    不引入 YAML 解析依賴（本模組其餘部分皆為輕量 regex 掃描，維持一致），
    改以區塊邊界定位——先框出 `metadata:` 區塊（延續其後每一行縮排內容），
    再於區塊內尋找 `version:` 欄位，避免誤認 frontmatter 中其他非 metadata
    區塊裡巧合出現的 `version:` 字樣。

    公開：sync-claude-pull.py 的三方合併需在合併前分別對 base/local/upstream
    三份原始內容擷取版號，供 SKILL.md metadata.version 衝突專屬解決邏輯判斷
    「差異是否僅限版號欄位」，故由本模組原本的內部輔助函式提升為公開 API，
    與 replace_frontmatter_metadata_version 成對。
    """
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    front = text[3:end]
    block_match = _METADATA_BLOCK_RE.search(front)
    if not block_match:
        return None
    ver_match = _METADATA_VERSION_RE.search(block_match.group(1))
    return ver_match.group(1) if ver_match else None


# 巢狀於 `metadata:` 區塊下的 `version:` 欄位——含捕獲群組供替換時保留縮排
# 與 `version:` 前綴，只置換版號值本身（replace_frontmatter_metadata_version 用）。
_METADATA_VERSION_FIELD_RE = re.compile(r"(^[ \t]+version:[ \t]*)(\S+)", re.MULTILINE)


def replace_frontmatter_metadata_version(text: str, new_version: str) -> str:
    """將 SKILL.md YAML frontmatter 巢狀的 `metadata.version` 欄位值替換為
    `new_version`，其餘 frontmatter 欄位與 body 內容全數保留不動。

    找不到 `metadata.version` 欄位時原樣回傳（防禦性 fallback）——呼叫端
    （sync-claude-pull.py 的版號衝突解決邏輯）應先以
    extract_frontmatter_metadata_version 確認欄位存在，此函式不重複該檢查
    以避免兩處判斷邏輯漂移。

    參數:
        text: 完整檔案內容（含 frontmatter）
        new_version: 欲寫入的新版本字串

    傳回:
        str: 替換後的完整內容；找不到欄位時回傳原文
    """
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end == -1:
        return text
    front = text[3:end]
    block_match = _METADATA_BLOCK_RE.search(front)
    if not block_match:
        return text
    block_start, block_end = block_match.span(1)
    block = block_match.group(1)
    new_block, count = _METADATA_VERSION_FIELD_RE.subn(
        rf"\g<1>{new_version}", block, count=1
    )
    if count == 0:
        return text
    new_front = front[:block_start] + new_block + front[block_end:]
    return "---" + new_front + text[end:]


def read_skill_version_authority(text: str) -> tuple[str | None, bool]:
    """讀 SKILL.md 的權威版號，回傳 (版號, 是否為外部格式)。

    - 有 frontmatter `metadata.version`：本專案格式，權威即此欄位
    - 無 `metadata.version`、有 frontmatter 頂層 `version:`：外部格式（發佈庫中
      第三方來源的 skill，如 impeccable），頂層欄位即權威；衍生住址不屬該格式
      的契約，檢查端不比對、也不要求 CHANGELOG
    - 兩者皆無：(None, False)，由檢查端列為缺權威

    extract_skill_versions 與 check_skill_versions 共用本函式，兩者對同一份
    SKILL.md 讀到的權威一致。
    """
    version = extract_frontmatter_metadata_version(text)
    if version:
        return version, False
    if not text.startswith("---"):
        return None, False
    end = text.find("\n---", 3)
    if end == -1:
        return None, False
    front = text[3:end]
    # 外部格式須有正面訊號：frontmatter 完全沒有 metadata 鍵。有 metadata 鍵卻
    # 讀不出 version（CRLF、行內寫法、註解、區塊內空行）屬本專案格式的讀取失敗，
    # 回報缺權威（紅燈），不得當成外部格式而整個跳過檢查。
    if _METADATA_KEY_RE.search(front):
        return None, False
    m = _TOPLEVEL_VERSION_RE.search(front)
    return (m.group(1), True) if m else (None, False)


def extract_skill_versions(skills_dir: Path) -> dict[str, str]:
    """掃描 skills/*/ 提取各 skill 的版本號。

    `glob("*/SKILL.md")` 判準對大小寫是否敏感依 Python 版本而異（3.13 起
    在省略 `case_sensitive` 時改為探測實際檔案系統），故本函式在掃描前先以
    版本無關的 `os.scandir` 判準告警大小寫不符項——即使該版本的 glob 折疊
    命中，仍讓維護者知道檔名不精確、日後換掃描實作可能再度漏收。

    三層優先序：
      1. 權威版號（read_skill_version_authority，與 check_skill_versions 共用）：
         frontmatter 巢狀的 `metadata.version`；缺漏時為外部格式的 frontmatter
         頂層 `version:`。skill-sync 的版號讀取與 sync-claude-pull 的版號衝突
         解決都以 `metadata.version` 為準；此處若改讀其他住址，住址之間一旦
         分歧，同一個 skill 在兩邊會顯示不同版號
      2. 同目錄 CHANGELOG.md 最上方 **Version** 條目（衍生住址；只在權威
         欄位缺漏時退回，值應與權威相等，見 find_version_mismatches）
      3. SKILL.md body 內的 **Version**: 行（舊格式，向後相容尚未遷移者）

    參數:
        skills_dir: skills 目錄路徑（如 .claude/skills/ 或 temp_dir/skills/）

    傳回:
        dict[str, str]: {skill 名稱: 版本號}，無版本號者不列入
    """
    versions: dict[str, str] = {}
    if not skills_dir.is_dir():
        return versions
    for warning in warn_skill_md_case_mismatch(skills_dir):
        print(f"[skill-version-diff] {warning}", file=sys.stderr)  # i18n-exempt
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        skill_name = skill_md.parent.name
        try:
            text = skill_md.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        version, _ = read_skill_version_authority(text)
        if not version:
            version = _extract_changelog_version(skill_md.parent)
        if not version:
            m = _VERSION_LINE_RE.search(text)
            version = m.group(1) if m else None

        if version:
            versions[skill_name] = version
    return versions


class VersionMismatch(NamedTuple):
    """一筆版號住址分歧：`location` 的值 `found` 不等於權威值 `expected`。

    `expected` 為 None 代表該 skill 缺權威欄位 `metadata.version`，
    但有衍生住址帶著版號（無從判斷誰對，一律回報）。
    """

    skill: str
    location: str
    found: str
    expected: str | None


# 衍生住址的顯示名稱（回報給維護者看，指出該改哪一處）
LOC_CHANGELOG = "CHANGELOG.md 首條 **Version**"
LOC_BODY = "SKILL.md 正文 **Version**"
LOC_PYPROJECT = "pyproject.toml [project].version"
LOC_DUNDER = "__version__"
LOC_PLUGIN = ".claude-plugin/plugin.json version"

# 掃描 `__version__` 時略過的目錄：測試與第三方安裝產物不屬於 skill 本體
_DUNDER_SKIP_DIRS = frozenset({"tests", ".venv", "node_modules", "__pycache__", ".git"})
_CODE_FENCE_RE = re.compile(r"^[ \t]*```.*?^[ \t]*```[ \t]*$", re.DOTALL | re.MULTILINE)
_DUNDER_RE = re.compile(r"^__version__\s*=\s*[\"']([^\"']+)[\"']", re.MULTILINE)


class SkippedLocation(NamedTuple):
    """一個存在但讀不出版號的住址。讀不出不等於一致：擋閘門的呼叫端必須把它當失敗。"""

    skill: str
    location: str
    reason: str


class VersionCheck(NamedTuple):
    """skills 目錄的版號住址檢查結果；三個清單皆空才代表全部一致。"""

    mismatches: list[VersionMismatch]
    skipped: list[SkippedLocation]
    missing_authority: list[str]  # 缺 metadata.version 的 skill 名稱

    @property
    def ok(self) -> bool:
        return not (self.mismatches or self.skipped or self.missing_authority)


# 擷取結果：(版號, 略過原因)。版號與原因至多一個非 None；兩者皆 None 代表住址不存在。
_Probe = tuple[str | None, str | None]


def _read_text(path: Path) -> tuple[str | None, str | None]:
    """讀檔，回傳 (內容, 失敗原因)。"""
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        # 不寫 stderr：原因隨回傳值進入 VersionCheck.skipped，由呼叫端列出（閘門測試即紅燈）
        return None, f"無法讀取：{exc}"


def _probe_changelog(skill_dir: Path) -> _Probe:
    """CHANGELOG.md 是每個 skill 的必備住址（skill-residue-check 的慣例），缺檔也算略過。"""
    path = skill_dir / "CHANGELOG.md"
    if not path.is_file():
        return None, "缺 CHANGELOG.md"
    text, err = _read_text(path)
    if err:
        return None, err
    m = _VERSION_LINE_RE.search(text)
    return (m.group(1), None) if m else (None, "首條取不到行首 **Version**: 版號")


def _probe_pyproject(skill_dir: Path) -> _Probe:
    path = skill_dir / "pyproject.toml"
    if not path.is_file():
        return None, None
    text, err = _read_text(path)
    if err:
        return None, err
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        return None, f"無法解析：{exc}"
    version = data.get("project", {}).get("version")
    return (version, None) if isinstance(version, str) else (None, "[project].version 不是字串（含 dynamic）")


def _probe_plugin_json(skill_dir: Path) -> _Probe:
    path = skill_dir / ".claude-plugin" / "plugin.json"
    if not path.is_file():
        return None, None
    text, err = _read_text(path)
    if err:
        return None, err
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"不是合法 JSON：{exc}"
    version = data.get("version") if isinstance(data, dict) else None
    return (version, None) if isinstance(version, str) else (None, "version 欄位缺漏或不是字串")


def iter_package_inits(skill_dir: Path) -> Iterator[Path]:
    """skill 目錄內（略過測試與安裝產物）每個 `__init__.py`，依路徑順序。"""
    for root, dirs, files in os.walk(skill_dir):
        dirs[:] = sorted(d for d in dirs if d not in _DUNDER_SKIP_DIRS)
        if "__init__.py" in files:
            yield Path(root) / "__init__.py"


def _probe_dunders(skill_dir: Path) -> list[tuple[str, _Probe]]:
    """skill 目錄內（略過測試與安裝產物）每個 `__init__.py` 的 (住址名, 擷取結果)。

    沒有 `__version__` 的 `__init__.py` 不是版號住址，不列入。
    """
    probes: list[tuple[str, _Probe]] = []
    for init in iter_package_inits(skill_dir):
        location = f"{LOC_DUNDER}（{init.relative_to(skill_dir).as_posix()}）"
        text, err = _read_text(init)
        if err:
            probes.append((location, (None, err)))
            continue
        m = _DUNDER_RE.search(text)
        if m:
            probes.append((location, (m.group(1), None)))
    return probes


def _probe_body(skill_md_text: str) -> _Probe:
    front_end = skill_md_text.find("\n---", 3) if skill_md_text.startswith("---") else -1
    body = skill_md_text[front_end + 4:] if front_end != -1 else skill_md_text
    # 正文常以 code fence 示範 CHANGELOG 條目格式，fence 內的版號行不是本 skill 的版號
    m = _VERSION_LINE_RE.search(_CODE_FENCE_RE.sub("", body))
    return (m.group(1), None) if m else (None, None)


def _probe_all(skill_dir: Path, skill_md_text: str) -> list[tuple[str, _Probe]]:
    return [
        (LOC_CHANGELOG, _probe_changelog(skill_dir)),
        (LOC_BODY, _probe_body(skill_md_text)),
        (LOC_PYPROJECT, _probe_pyproject(skill_dir)),
        *_probe_dunders(skill_dir),
        (LOC_PLUGIN, _probe_plugin_json(skill_dir)),
    ]


def check_skill_versions(skills_dir: Path) -> VersionCheck:
    """檢查 skills/*/ 每個衍生住址是否等於權威 `metadata.version`。

    權威來源是 SKILL.md frontmatter 的 `metadata.version`；衍生住址為
    CHANGELOG 首條、SKILL.md 正文 **Version** 行、pyproject.toml、
    `__version__`、`.claude-plugin/plugin.json`。住址存在卻讀不出版號時列入
    skipped，不當成一致——擋閘門的呼叫端以 `VersionCheck.ok` 判定。
    """
    result = VersionCheck([], [], [])
    if not skills_dir.is_dir():
        return result
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        skill_dir = skill_md.parent
        skill = skill_dir.name
        text, err = _read_text(skill_md)
        if err:
            result.skipped.append(SkippedLocation(skill, "SKILL.md", err))
            continue
        authority, external = read_skill_version_authority(text)
        if external:
            continue  # 外部格式：頂層 version 即權威，衍生住址不屬其契約
        if authority is None:
            result.missing_authority.append(skill)
        for location, (value, reason) in _probe_all(skill_dir, text):
            if reason:
                result.skipped.append(SkippedLocation(skill, location, reason))
            elif value is not None and value != authority:
                result.mismatches.append(VersionMismatch(skill, location, value, authority))
    return result


def find_version_mismatches(skills_dir: Path) -> list[VersionMismatch]:
    """只回報分歧（略過與缺權威另見 check_skill_versions）。保留給只需分歧清單的呼叫端。"""
    return check_skill_versions(skills_dir).mismatches


def format_version_check_failure(check: VersionCheck) -> str:
    """閘門紅燈時的訊息：列出每筆問題，並寫明處置。"""
    lines = ["skill 版號住址不一致（權威：SKILL.md frontmatter 的 metadata.version）："]  # i18n-exempt
    for skill in check.missing_authority:
        lines.append(f"  - {skill}: 缺 metadata.version")  # i18n-exempt
    for m in check.mismatches:
        lines.append(f"  - {m.skill}: {m.location} 為 {m.found}，應為 {m.expected}")  # i18n-exempt
    for s in check.skipped:
        lines.append(f"  - {s.skill}: {s.location} 讀不出版號（{s.reason}）")  # i18n-exempt
    lines += [
        "處置：以 metadata.version 為準，補齊衍生住址——CHANGELOG 首條 **Version**、"  # i18n-exempt
        "pyproject.toml [project].version、__version__、.claude-plugin/plugin.json version。",  # i18n-exempt
        "sync-pull 自動解版號衝突後只改 metadata.version，也會出現這種分歧，處置相同。",  # i18n-exempt
        "規則見 .claude/skills/skill-design-guide/references/writing-the-body.md〈版號規則：發版時一次取號〉。",  # i18n-exempt
    ]
    return "\n".join(lines)


def format_skill_version_diff(
    before: dict[str, str], after: dict[str, str]
) -> str | None:
    """比對前後 skill 版本，產生摘要文字。無變更時回傳 None。

    參數:
        before: 同步前的 {skill: version}
        after: 同步後的 {skill: version}

    傳回:
        str | None: 摘要文字（含換行），無變更時 None
    """
    all_names = sorted(set(before) | set(after))
    new_skills: list[str] = []
    updated_skills: list[str] = []
    removed_skills: list[str] = []
    for name in all_names:
        old_ver = before.get(name)
        new_ver = after.get(name)
        if old_ver is None and new_ver is not None:
            new_skills.append(f"{name} ({new_ver})")
        elif old_ver is not None and new_ver is None:
            removed_skills.append(f"{name} (was {old_ver})")
        elif old_ver != new_ver:
            updated_skills.append(f"{name} {old_ver} -> {new_ver}")
    if not new_skills and not updated_skills and not removed_skills:
        return None
    lines = ["[Skill 變更摘要]"]  # i18n-exempt
    if new_skills:
        lines.append(f"  新增: {', '.join(new_skills)}")  # i18n-exempt
    if updated_skills:
        lines.append(f"  更新: {', '.join(updated_skills)}")  # i18n-exempt
    if removed_skills:
        lines.append(f"  移除: {', '.join(removed_skills)}")  # i18n-exempt
    return "\n".join(lines)


def report_skill_repo_drift(claude_dir: Path) -> str:
    """比對本地 skill 與 skill 庫的內容雜湊，回傳給使用者閱讀的報告。

    整段流程（repo 解析、取遠端 manifest、分類）交給 skill-sync 的
    `sync_status_report`，本函式只負責呈現。曾被移除的舊實作與
    其第一版恢復都只重用了中段分類器、自行重寫取檔與來源設定，
    後者因此硬編了 repo URL 而繞過 `SKILL_SYNC_REPO` 覆寫，與 skill-sync 本體
    比對不同的遠端（ARCH-BAL-016）。

    排除政策（`excluded_skills`）由本函式從 `sync-skills.yaml` 的 `private` 清單
    讀取並注入：skill-sync 是零框架依賴套件，對「private」這個概念零知識，只接收
    呼叫端提供的一份現成清單。此清單原本只在推送過濾生效（overlay 複製與
    `--clean` 傳播），本檢查段從未套用，導致 private skill 每次都被誤列為「遠端
    無記錄，需人工確認後 push」——排除政策只在寫入路徑生效，報告路徑對其無知。

    永不拋出：本函式在 push/pull 成功之後執行，檢查失敗只代表少了一份資訊，
    不該讓已完成的同步看起來像失敗。故 try 涵蓋到最後一次消費外部資料為止，
    而非只包住取檔——僅包取檔會讓分類與解包的例外從保護外逃逸（IMP-BAL-008）。

    參數:
        claude_dir: .claude 目錄路徑（push 側為本地 project_root/.claude，
        pull 側同為本地 project_root/.claude；兩端讀的都是同步後的本地狀態）

    傳回:
        str: 給使用者閱讀的報告文字（永不含例外堆疊，降級為單行說明）
    """
    try:
        from skill_sync.cli import sync_status_report

        private_skills = load_sync_skills_config(claude_dir)["private"]
        status = sync_status_report(
            claude_dir / "skills", excluded_skills=private_skills
        )
        remote_line = f"[skill 庫檢查] 比對遠端：{status.repo_url}"  # i18n-exempt

        if not status.local_count:
            return f"{remote_line}\n本地無已安裝 skill，略過"  # i18n-exempt
        if not status.remote_count:
            # 遠端可達但 manifest 為空時，全部項目會落入「無遠端雜湊」，讀起來
            # 像檢查通過；明說沒有比對對象，避免空結果被當成一致。
            return f"{remote_line}\n遠端 versions.json 無任何項目，未進行比對"  # i18n-exempt

        counts = (  # i18n-exempt
            f"一致 {len(status.up_to_date)}、分歧 {len(status.diverged)}、"  # i18n-exempt
            f"本地客製 {len(status.overridden)}、"  # i18n-exempt
            f"排除（private）{len(status.excluded_by_policy)}、"  # i18n-exempt
            f"遠端有記錄無雜湊 {len(status.skipped_no_hash)}、"  # i18n-exempt
            f"遠端無記錄 {len(status.skipped_remote_missing)}"  # i18n-exempt
        )
        lines = [remote_line, f"[skill 庫檢查] {counts}"]  # i18n-exempt
        # 專案特化 skill 設計上就不該有遠端記錄，不是待處理的缺口，故不附
        # push 指引——與下方 skipped_remote_missing 的「需確認後 push」語氣相反。
        if status.excluded_by_policy:
            lines.append(  # i18n-exempt
                "   專案特化，設計上不推送（sync-skills.yaml private）："  # i18n-exempt
                f"{', '.join(status.excluded_by_policy)}"
            )
        # 兩種盲區成因不同（前者等下次 push 自動補；後者需人工確認遠端該不該
        # 有這個 skill），單一計數無法分辨該做什麼，故列出成因與名單。
        if status.skipped_no_hash:
            lines.append(  # i18n-exempt
                "   遠端有記錄無雜湊（舊格式 manifest，下次 push 會自動補）："  # i18n-exempt
                f"{', '.join(status.skipped_no_hash)}"
            )
        if status.skipped_remote_missing:
            lines.append(  # i18n-exempt
                "   遠端無記錄（從未被 push 記錄過，需確認遠端是否該有此 skill 後 push 或標註不推送理由）："  # i18n-exempt
                f"{', '.join(status.skipped_remote_missing)}"
            )
        # 免責句須先於分歧清單出現：讀者掃清單即形成「本地 X / 遠端 Y」的判讀，
        # 免責句排在清單之後抵達時判讀已成立，形同事後才能援引而非預防誤讀
        # （ARCH-BAL-022 根因 2，同一 session 內兩度誤讀實證）。
        if status.diverged:
            lines.append(  # i18n-exempt
                "   此為 skill 發佈庫，與 sync-push 目標 repo 不同；"  # i18n-exempt
                "上方[Skill 變更摘要]是 push 前後本地快照差異，本段是本地與此發佈庫的雜湊比對，兩者指涉對象不同"  # i18n-exempt
            )
        # 逐項列出但設上限，與 sync 腳本 uncleaned_deletions 的呈現慣例一致：
        # 分歧數可達數十筆，全列會把收尾訊息淹沒，反而讓人學會略過整段。
        for entry in status.diverged[:SKILL_DRIFT_PREVIEW_LIMIT]:
            # 版本號相同而內容不同是最常見的分歧形態；不註明成因，讀者會把它
            # 當誤報而略過整段。
            suffix = "（版本相同，內容不同）" if entry.local == entry.remote else ""  # i18n-exempt
            lines.append(  # i18n-exempt
                f"   - {entry.name}: 本地 {entry.local} / 遠端 {entry.remote}{suffix}"  # i18n-exempt
            )
        hidden = len(status.diverged) - SKILL_DRIFT_PREVIEW_LIMIT
        if hidden > 0:
            lines.append(f"   ...（另有 {hidden} 個）")  # i18n-exempt
        if status.diverged:
            first = status.diverged[0]
            lines.append(  # i18n-exempt
                "   方向需人工判斷（內容雜湊只證明不同，不證明誰較新），逐一處理："  # i18n-exempt
                f"{first.pull_command} 或 {first.push_command}"  # i18n-exempt
            )
        return "\n".join(lines)
    except Exception as e:  # noqa: BLE001 - 降級為警告，見 docstring
        # 帶上例外型別：契約破損（ImportError / AttributeError）與網路不可達
        # 若呈現為同一行文字，讀者無從判斷該重試還是該修安裝。
        return f"[skill 庫檢查] 略過：{type(e).__name__}: {e}"  # i18n-exempt
