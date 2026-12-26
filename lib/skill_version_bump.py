"""Skill 進號計畫 — 發版組裝時（changelog-assemble.py）一次取號用。

版號住址的定義以 lib.skill_version_diff 的檢查端為準；本模組是寫入端。
只計算新內容不寫檔，讓呼叫端能在全部 skill 都算得出來之後才落地。
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from lib.skill_version_diff import (
    _CODE_FENCE_RE,  # 與檢查端共用同一份「fence 內不算版號」判準
    iter_package_inits,
    read_skill_version_authority,
    replace_frontmatter_metadata_version,
)

LEVELS = ("patch", "minor", "major")

_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_BODY_VERSION_RE = re.compile(
    r"^(\*\*Version\*\*:[ \t]*v?)\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", re.MULTILINE
)
_CHANGELOG_ENTRY_RE = re.compile(r"^\*\*Version\*\*:", re.MULTILINE)
_PROJECT_VERSION_RE = re.compile(
    r"(^\[project\][ \t]*\n(?:(?!\[).*\n)*?version[ \t]*=[ \t]*[\"'])[^\"']+", re.MULTILINE
)
_DUNDER_RE = re.compile(r"^(__version__\s*=\s*[\"'])[^\"']+", re.MULTILINE)
_PLUGIN_VERSION_RE = re.compile(r"(\"version\"\s*:\s*\")[^\"]*")


def next_version(version: str, level: str) -> str:
    """依 level 進一號；版號不是 X.Y.Z 或 level 不合法時拋 ValueError。"""
    match = _SEMVER_RE.fullmatch(version)
    if not match:
        raise ValueError(f"版號 {version!r} 不是 X.Y.Z")
    if level not in LEVELS:
        raise ValueError(f"skill-level {level!r} 不在 {'/'.join(LEVELS)}")
    major, minor, patch = (int(part) for part in match.groups())
    bumped = {
        "patch": (major, minor, patch + 1),
        "minor": (major, minor + 1, 0),
        "major": (major + 1, 0, 0),
    }[level]
    return ".".join(str(part) for part in bumped)


def read_authority(skill_dir: Path) -> str:
    """讀 skill 的權威版號；無 SKILL.md、外部格式、讀不到時拋 ValueError。"""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        raise ValueError(f"{skill_dir.name}: 找不到 {skill_md}")
    version, external = read_skill_version_authority(skill_md.read_text(encoding="utf-8"))
    if external:
        raise ValueError(f"{skill_dir.name}: 外部格式 skill 不在此取號，版號由來源決定")
    if not version:
        raise ValueError(f"{skill_dir.name}: 讀不到 metadata.version")
    return version


def _replace_once(pattern: re.Pattern[str], text: str, new: str, path: Path) -> str:
    """把 pattern 群組 1 之後的版號換成 new；命中次數不是 1 拋 ValueError。"""
    replaced, count = pattern.subn(lambda m: m.group(1) + new, text)
    if count != 1:
        raise ValueError(f"{path}: 版號住址命中 {count} 次，應為 1 次")
    return replaced


def _bump_body(text: str, new: str) -> str:
    """換掉正文第一個 code fence 外的 **Version** 行（檢查端讀的就是這一行）。"""
    front_end = text.find("\n---", 3) + 4
    fences = [m.span() for m in _CODE_FENCE_RE.finditer(text, front_end)]
    for match in _BODY_VERSION_RE.finditer(text, front_end):
        if not any(start <= match.start() < end for start, end in fences):
            return text[:match.start()] + match.group(1) + new + text[match.end():]
    return text


def _bump_changelog(path: Path, new: str, date: str, bodies: list[str]) -> str:
    if not path.is_file():
        raise ValueError(f"{path}: 缺 CHANGELOG.md")
    text = path.read_text(encoding="utf-8")
    first = _CHANGELOG_ENTRY_RE.search(text)
    if not first:
        raise ValueError(f"{path}: 找不到行首 **Version**: 條目")
    entry = f"**Version**: {new}（{date}）— 本版變更：\n\n" + "\n".join(bodies) + "\n\n"
    return text[:first.start()] + entry + text[first.start():]


def _uv_lock_pattern(pyproject_text: str, path: Path) -> re.Pattern[str]:
    name = tomllib.loads(pyproject_text).get("project", {}).get("name")
    if not isinstance(name, str):
        raise ValueError(f"{path}: pyproject.toml 缺 [project].name")
    return re.compile(rf'(^name = "{re.escape(name)}"\nversion = ")[^"]+', re.MULTILINE)


def _plan_package(skill_dir: Path, new: str) -> dict[Path, str]:
    """套件類衍生住址（pyproject、uv.lock、__version__、plugin.json），不存在者略過。"""
    plan: dict[Path, str] = {}
    pyproject = skill_dir / "pyproject.toml"
    if pyproject.is_file():
        text = pyproject.read_text(encoding="utf-8")
        plan[pyproject] = _replace_once(_PROJECT_VERSION_RE, text, new, pyproject)
        lock = skill_dir / "uv.lock"
        if lock.is_file():
            pattern = _uv_lock_pattern(text, pyproject)
            plan[lock] = _replace_once(pattern, lock.read_text(encoding="utf-8"), new, lock)
    for init in iter_package_inits(skill_dir):
        text = init.read_text(encoding="utf-8")
        if _DUNDER_RE.search(text):
            plan[init] = _replace_once(_DUNDER_RE, text, new, init)
    plugin = skill_dir / ".claude-plugin" / "plugin.json"
    if plugin.is_file():
        text = plugin.read_text(encoding="utf-8")
        plan[plugin] = _replace_once(_PLUGIN_VERSION_RE, text, new, plugin)
    return plan


def plan_bump(skill_dir: Path, level: str, date: str, bodies: list[str]) -> dict[Path, str]:
    """回傳 {路徑: 新內容}：skill 進一號並寫 CHANGELOG 首條。不寫檔。"""
    new = next_version(read_authority(skill_dir), level)
    skill_md = skill_dir / "SKILL.md"
    text = skill_md.read_text(encoding="utf-8")
    changelog = skill_dir / "CHANGELOG.md"
    return {
        skill_md: _bump_body(replace_frontmatter_metadata_version(text, new), new),
        changelog: _bump_changelog(changelog, new, date, bodies),
        **_plan_package(skill_dir, new),
    }
