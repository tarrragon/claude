#!/usr/bin/env python3
"""發版時把 docs/changelog.d/ 的片段檔組裝成 CHANGELOG 新版本段落。

片段格式：首行 `區段: <修正|收緊|新增|Known issues>`，空行後為條目文字。
任一片段格式錯誤時 exit 1 並列出檔名，不寫 CHANGELOG、不刪片段。
"""

import argparse
import sys
from pathlib import Path

SECTIONS = ("修正", "收緊", "新增", "Known issues")
HEADER_PREFIX = "區段:"
IGNORED_FILES = {"README.md"}
CONSUMER_HEADING = "### 對 consumer 的影響"


def parse_fragment(path: Path) -> tuple[str, str]:
    """回傳 (區段, 條目文字)；格式錯誤拋 ValueError。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].startswith(HEADER_PREFIX):
        raise ValueError(f"首行須為 `{HEADER_PREFIX} <區段>`")
    section = lines[0][len(HEADER_PREFIX):].strip()
    if section not in SECTIONS:
        raise ValueError(f"區段 {section!r} 不在 {'/'.join(SECTIONS)}")
    body = "\n".join(lines[1:]).strip()
    if not body:
        raise ValueError("條目文字為空")
    return section, body


def load_fragments(frag_dir: Path) -> tuple[dict[str, list[str]], list[Path], list[str]]:
    """回傳 (區段 -> 條目列表, 已解析片段路徑, 錯誤訊息列表)。"""
    by_section: dict[str, list[str]] = {s: [] for s in SECTIONS}
    paths: list[Path] = []
    errors: list[str] = []
    for path in sorted(frag_dir.glob("*.md")):
        if path.name in IGNORED_FILES:
            continue
        try:
            section, body = parse_fragment(path)
        except ValueError as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        by_section[section].append(body)
        paths.append(path)
    return by_section, paths, errors


def render_block(version: str, date: str, by_section: dict[str, list[str]]) -> str:
    """依區段順序產生版本段落。"""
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--date", required=True)
    ap.add_argument("--fragments-dir", default="docs/changelog.d")
    ap.add_argument("--changelog", default=".claude/CHANGELOG.md")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    by_section, paths, errors = load_fragments(Path(args.fragments_dir))
    if errors:
        sys.stderr.write("片段格式錯誤，未組裝：\n" + "\n".join(errors) + "\n")
        return 1
    if not paths:
        sys.stderr.write(f"{args.fragments_dir} 無片段可組裝\n")
        return 1

    block = render_block(args.version, args.date, by_section)
    if args.dry_run:
        sys.stdout.write(block)
        return 0
    changelog = Path(args.changelog)
    changelog.write_text(
        insert_block(changelog.read_text(encoding="utf-8"), block), encoding="utf-8"
    )
    for path in paths:
        path.unlink()
    sys.stdout.write(f"已組裝 {len(paths)} 個片段到 {changelog}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
