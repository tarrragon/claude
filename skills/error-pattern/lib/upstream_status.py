"""比對本地與上游 error-patterns 樹，分類待回報狀態（純函式，不讀網路）。

狀態定義唯一處：.claude/skills/framework-issue/references/content-intake-request.md
〈收錄方處置〉。比對鍵是檔名中的 pattern ID。
"""

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_ID_RE = re.compile(r"^([A-Z]+(?:-[A-Z][A-Z0-9]*)*-\d+)")
_ISSUE_RE = re.compile(r"^upstream_issue:\s*#?(\d+)\s*$", re.MULTILINE)
_INTAKE_SCRIPT = ".claude/skills/error-pattern/lib/intake_draft.py"
_PATTERN_ROOT = ".claude/error-patterns"


@dataclass
class UpstreamStatus:
    installed: int = 0
    reported: list = field(default_factory=list)  # (id, issue 號)
    pending: list = field(default_factory=list)  # (id, 本地路徑)
    differing: list = field(default_factory=list)  # (id, 本地路徑)


def _report_unreadable(error: OSError) -> None:
    sys.stderr.write(f"[upstream-status] 無法讀取 {error.filename}：{error.strerror}\n")


def _index(root: Path) -> dict:
    """ID -> 依路徑排序的檔案清單；非 pattern 檔（README、registry）無 ID，略過。"""
    found = {}
    if not root.is_dir():
        return found
    paths = [
        Path(directory) / name
        for directory, _, names in os.walk(root, onerror=_report_unreadable)
        for name in names
        if name.endswith(".md")
    ]
    for path in sorted(paths):
        match = _ID_RE.match(path.name)
        if match:
            found.setdefault(match.group(1), []).append(path)
    return found


def _upstream_issue(path: Path):
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    match = _ISSUE_RE.search(parts[1])
    return match.group(1) if match else None


def _discard_first(entries: list, index: int, value) -> None:
    """移除第一個 entries[i][index] == value 的上游項目；沒有就不動。"""
    for entry in entries:
        if entry[index] == value:
            entries.remove(entry)
            return


def _split_same_id(local_paths: list, upstream_paths: list) -> tuple:
    """同一 ID 的本地檔與上游檔配對，回傳 (installed 數, differing 路徑, 本地獨有路徑)。

    依序配對：內容相同、檔名相同、其餘按路徑順序。
    """
    if not upstream_paths:
        return 0, [], local_paths
    unpaired = [(path.name, path.read_bytes()) for path in upstream_paths]
    upstream_contents = {content for _, content in unpaired}
    installed, remaining = 0, []
    for path in local_paths:
        content = path.read_bytes()
        if content in upstream_contents:
            installed += 1
            _discard_first(unpaired, 1, content)
        else:
            remaining.append(path)

    upstream_names = {path.name for path in upstream_paths}
    differing = [path for path in remaining if path.name in upstream_names]
    for path in differing:
        _discard_first(unpaired, 0, path.name)
    unnamed = [path for path in remaining if path.name not in upstream_names]
    by_order = unnamed[: len(unpaired)]
    return installed, sorted(differing + by_order), unnamed[len(by_order) :]


def classify(local_root: Path, upstream_root: Path) -> UpstreamStatus:
    """上游樹不是目錄時拋 FileNotFoundError；本地樹不存在視為沒有 pattern。"""
    if not upstream_root.is_dir():
        raise FileNotFoundError(f"上游 error-patterns 樹不存在：{upstream_root}")
    status = UpstreamStatus()
    upstream = _index(upstream_root)
    for pattern_id, paths in _index(local_root).items():
        installed, differing, local_only = _split_same_id(paths, upstream.get(pattern_id, []))
        status.installed += installed
        status.differing.extend((pattern_id, path) for path in differing)
        for path in local_only:
            issue = _upstream_issue(path)
            if issue:
                status.reported.append((pattern_id, issue))
            else:
                status.pending.append((pattern_id, path))
    return status


def format_summary_lines(status: UpstreamStatus) -> list:
    """摘要行；待回報、同號不同內容、已回報皆空（已收錄不列）回傳空清單。"""
    lines = []
    if status.pending:
        lines.append(f"待回報 error-pattern（{len(status.pending)} 則，本地獨有且無 upstream_issue）：")
        for pattern_id, path in status.pending:
            rel = f"{_PATTERN_ROOT}/{path.parent.name}/{path.name}"
            lines.append(f"  - {pattern_id}：uv run --script {_INTAKE_SCRIPT} {rel}")
    if status.differing:
        lines.append(f"同號不同內容 error-pattern（{len(status.differing)} 則，需人工判斷以哪邊為準）：")
        lines.extend(f"  - {pattern_id}（同號不同內容）" for pattern_id, _ in status.differing)
    if status.reported:
        issues = "、".join(f"#{issue}" for _, issue in status.reported)
        lines.append(f"已回報 error-pattern：{len(status.reported)} 則（issue {issues}）")
    return lines
