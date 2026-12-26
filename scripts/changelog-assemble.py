#!/usr/bin/env python3
"""發版時把 docs/changelog.d/ 的片段檔組裝成 CHANGELOG 新版本段落，並為片段標明的 skill 取號。

片段格式：首行 `區段: <修正|收緊|新增|Known issues>`；其後可接 `skill: <名稱>[, <名稱>]`
與 `skill-level: patch|minor|major`（各一行、順序固定、可省略，有 skill 行時後面須空行）；
空行後為條目文字。條目文字須以 `- ` 開頭且不含專案票號
（`--allow-ticket-id <檔名>` 只略過指名片段的票號檢查）。
任一片段、任一 skill 失敗時 exit 1，什麼都不寫、不刪片段。
`--since <上一版發版 tag>` 之後改過而沒有片段標明的 skill 也以 exit 1 列名。
"""

import argparse
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.skill_version_bump import LEVELS, next_version, plan_bump, read_authority  # noqa: E402
from lib.skill_version_diff import (  # noqa: E402
    check_skill_versions,
    format_version_check_failure,
    read_skill_version_authority,
)
from lib.ticket_id_pattern import BARE_SUFFIX_RE, SEARCH_WITH_SUFFIX_RE  # noqa: E402

SECTIONS = ("修正", "收緊", "新增", "Known issues")
HEADER_PREFIX = "區段:"
SKILL_PREFIX = "skill:"
LEVEL_PREFIX = "skill-level:"
IGNORED_FILES = {"README.md"}
CONSUMER_HEADING = "### 對 consumer 的影響"


class Fragment(NamedTuple):
    path: Path
    section: str
    body: str
    skills: tuple[str, ...]
    level: str


def _parse_skill_header(lines: list[str]) -> tuple[tuple[str, ...], str, list[str]]:
    """解析首行之後的 skill 標頭，回傳 (skill 名稱, level, 剩餘行)。"""
    if lines and lines[0].startswith(LEVEL_PREFIX):
        raise ValueError(f"`{LEVEL_PREFIX}` 須接在 `{SKILL_PREFIX}` 行之後")
    if not lines or not lines[0].startswith(SKILL_PREFIX):
        return (), "patch", lines
    names = [n.strip() for n in lines[0][len(SKILL_PREFIX):].split(",")]
    if any(not n or "/" in n or n.startswith(".") for n in names):
        raise ValueError(f"`{SKILL_PREFIX}` 行的名稱不合法")
    rest, level = lines[1:], "patch"
    if rest and rest[0].startswith(LEVEL_PREFIX):
        level = rest[0][len(LEVEL_PREFIX):].strip()
        rest = rest[1:]
        if level not in LEVELS:
            raise ValueError(f"skill-level {level!r} 不在 {'/'.join(LEVELS)}")
    if rest and rest[0].strip():
        raise ValueError("skill 標頭之後須空一行")
    return tuple(dict.fromkeys(names)), level, rest


def _find_ticket_ids(text: str) -> list[str]:
    """回傳文字中的完整票號與短票號（去重）。先移除完整形，其尾段才不會重複命中。"""
    full = SEARCH_WITH_SUFFIX_RE.findall(text)
    short = BARE_SUFFIX_RE.findall(SEARCH_WITH_SUFFIX_RE.sub(" ", text))
    return list(dict.fromkeys(full + short))


def _check_body(body: str, check_ticket_id: bool) -> None:
    """正文會原樣寫進 CHANGELOG；不合格拋 ValueError（兩項併在同一則訊息）。"""
    problems = []
    if not body.startswith("- "):
        problems.append("正文首行須以 `- ` 開頭，例：`- **條目標題**：條目文字`")
    ticket_ids = _find_ticket_ids(body) if check_ticket_id else []
    if ticket_ids:
        problems.append(f"正文含專案票號：{', '.join(ticket_ids)}")
    if problems:
        raise ValueError("；".join(problems))


def parse_fragment(path: Path, check_ticket_id: bool = True) -> Fragment:
    """解析片段檔；格式錯誤拋 ValueError。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].startswith(HEADER_PREFIX):
        raise ValueError(f"首行須為 `{HEADER_PREFIX} <區段>`")
    section = lines[0][len(HEADER_PREFIX):].strip()
    if section not in SECTIONS:
        raise ValueError(f"區段 {section!r} 不在 {'/'.join(SECTIONS)}")
    skills, level, rest = _parse_skill_header(lines[1:])
    body = "\n".join(rest).strip()
    if not body:
        raise ValueError("條目文字為空")
    _check_body(body, check_ticket_id)
    return Fragment(path, section, body, skills, level)


def load_fragments(
    frag_dir: Path, allow_ticket_id: frozenset[str] = frozenset()
) -> tuple[list[Fragment], list[str]]:
    """依檔名順序回傳 (片段列表, 錯誤訊息列表)。"""
    fragments: list[Fragment] = []
    errors: list[str] = []
    for path in sorted(frag_dir.glob("*.md")):
        if path.name in IGNORED_FILES:
            continue
        allowed = path.name in allow_ticket_id
        if allowed:
            sys.stderr.write(f"已略過票號檢查：{path.name}\n")
        try:
            fragments.append(parse_fragment(path, check_ticket_id=not allowed))
        except ValueError as exc:
            errors.append(f"{path.name}: {exc}")
    return fragments, errors


def render_block(version: str, date: str, fragments: list[Fragment]) -> str:
    """依區段順序產生版本段落。"""
    by_section = {s: [f.body for f in fragments if f.section == s] for s in SECTIONS}
    parts = [f"## [{version}] - {date}", ""]
    consumer = [s for s in SECTIONS[:3] if by_section[s]]
    if consumer:
        parts += [CONSUMER_HEADING, ""]
        for section in consumer:
            parts += [f"#### {section}", *by_section[section], ""]
    if by_section["Known issues"]:
        parts += ["### Known issues", *by_section["Known issues"], ""]
    return "\n".join(parts) + "\n"


def insert_block(changelog_text: str, block: str) -> str:
    """把新段落插在第一個 `## [` 版本標題之前；無版本標題則接在檔尾。"""
    idx = changelog_text.find("## [")
    if idx < 0:
        return changelog_text.rstrip("\n") + "\n\n" + block
    return changelog_text[:idx] + block + changelog_text[idx:]


def _git(skills_dir: Path, *args: str) -> str:
    """在 skills_dir 執行 git；非零結束碼拋 ValueError（帶 git 的 stderr）。"""
    result = subprocess.run(
        ["git", "-C", str(skills_dir), *args], capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode != 0:
        raise ValueError(f"git {' '.join(args)} 失敗：{result.stderr.strip()}")
    return result.stdout


def _skill_md_at(skills_dir: Path, rev: str, skill: str) -> str | None:
    """rev 上的 SKILL.md 內容；該版本沒有此檔回傳 None。"""
    path = f"{skill}/SKILL.md"
    if not _git(skills_dir, "ls-tree", "--name-only", rev, "--", path):
        return None
    return _git(skills_dir, "show", f"{rev}:./{path}")


def _version_at(skills_dir: Path, rev: str, skill: str) -> str | None:
    text = _skill_md_at(skills_dir, rev, skill)
    return None if text is None else read_skill_version_authority(text)[0]


def _last_version_change(skills_dir: Path, since: str, skill: str) -> str:
    """區間內最後一個改動 metadata.version 的 first-parent commit；沒有則回傳 since。"""
    log = _git(
        skills_dir, "log", "--first-parent", "--format=%H", f"{since}..HEAD",
        "--", f"{skill}/SKILL.md",
    )
    for commit in log.split():
        before = _version_at(skills_dir, f"{commit}^1", skill)
        if _version_at(skills_dir, commit, skill) != before:
            return commit
    return since


def find_uncovered_skills(skills_dir: Path, since: str, declared: set[str]) -> list[str]:
    """since 之後改過、最後一次進號後仍有改動、且沒有片段標明的 skill。"""
    changed = _git(skills_dir, "diff", "--name-only", "-z", "--relative", since, "HEAD", "--", ".")
    names = sorted({p.split("/", 1)[0] for p in changed.split("\0") if "/" in p})
    uncovered = []
    for skill in names:
        if skill in declared:
            continue
        text = _skill_md_at(skills_dir, "HEAD", skill)
        if text is None or read_skill_version_authority(text)[1]:
            continue  # 已刪除，或外部格式（版號由來源決定）
        start = _last_version_change(skills_dir, since, skill)
        if _git(skills_dir, "diff", "--name-only", start, "HEAD", "--", skill):
            uncovered.append(skill)
    return uncovered


def plan_skill_bumps(
    skills_dir: Path, date: str, fragments: list[Fragment]
) -> tuple[dict[Path, str], list[str]]:
    """每個被標明的 skill 進一號（取最高 level），回傳 (寫入計畫, 版號變化摘要)。"""
    plan: dict[Path, str] = {}
    summary: list[str] = []
    for skill in sorted({s for f in fragments for s in f.skills}):
        tagged = [f for f in fragments if skill in f.skills]
        level = max((f.level for f in tagged), key=LEVELS.index)
        skill_dir = skills_dir / skill
        old = read_authority(skill_dir)
        plan.update(plan_bump(skill_dir, level, date, [f.body for f in tagged]))
        summary.append(f"skill {skill}: {old} -> {next_version(old, level)}")
    return plan, summary


def _fail(message: str) -> int:
    sys.stderr.write(message + "\n")
    return 1


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--since", required=True, help="上一版發版 tag")
    ap.add_argument("--fragments-dir", default="docs/changelog.d")
    ap.add_argument("--changelog", default=".claude/CHANGELOG.md")
    ap.add_argument("--skills-dir", default=".claude/skills")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument(
        "--allow-ticket-id", action="append", default=[], metavar="檔名",
        help="指名的片段略過專案票號檢查，可重複",
    )
    return ap.parse_args()


def _apply(plan: dict[Path, str], fragments: list[Fragment]) -> None:
    for path, content in plan.items():
        path.write_text(content, encoding="utf-8")
    for fragment in fragments:
        fragment.path.unlink()


def _build_plan(
    args: argparse.Namespace, fragments: list[Fragment], block: str
) -> tuple[dict[Path, str], list[str]]:
    """全部檢查與寫入內容在此算完；任一失敗拋 ValueError／OSError，不寫任何檔。"""
    skills_dir = Path(args.skills_dir)
    declared = {s for f in fragments for s in f.skills}
    uncovered = find_uncovered_skills(skills_dir, args.since, declared)
    if uncovered:
        raise ValueError(
            "下列 skill 改過而沒有片段標明：\n" + "\n".join(uncovered)
            + f"\n處置：在片段加 `{SKILL_PREFIX} <名稱>` 行後重跑。"
        )
    plan, summary = plan_skill_bumps(skills_dir, args.date, fragments)
    if not args.dry_run:
        changelog = Path(args.changelog)
        plan[changelog] = insert_block(changelog.read_text(encoding="utf-8"), block)
    return plan, summary


def main() -> int:
    args = _parse_args()
    fragments, errors = load_fragments(
        Path(args.fragments_dir), frozenset(args.allow_ticket_id)
    )
    if errors:
        return _fail("片段格式錯誤，未組裝：\n" + "\n".join(errors))
    if not fragments:
        return _fail(f"{args.fragments_dir} 無片段可組裝")

    block = render_block(args.version, args.date, fragments)
    try:
        plan, summary = _build_plan(args, fragments, block)
    except (OSError, ValueError) as exc:
        return _fail(f"未組裝：{exc}")

    report = "".join(f"{line}\n" for line in summary)
    if args.dry_run:
        sys.stdout.write(block + report)
        return 0
    _apply(plan, fragments)
    sys.stdout.write(report + f"已組裝 {len(fragments)} 個片段到 {args.changelog}\n")
    check = check_skill_versions(Path(args.skills_dir))
    if not check.ok:
        return _fail(format_version_check_failure(check))
    return 0


if __name__ == "__main__":
    sys.exit(main())
