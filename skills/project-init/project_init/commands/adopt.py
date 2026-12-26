"""adopt 指令 — 把框架 clone 到暫存區，導入前偵測專案既有 .claude/ 與 CLAUDE.md.

流程：clone 到暫存區 -> 分類比對 -> 有同名衝突則中止並印差異，
無衝突才把框架內容複製進專案 .claude/。衝突一律不自動處理。
"""

import difflib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

import yaml

# 與 sync-pull 共用的 sync-preserve.yaml 解析（.claude/lib/，非本套件，以檔案路徑載入）
PRESERVE_MODULE_PATH = Path(__file__).resolve().parents[4] / "lib" / "sync_pull_preserve.py"

EXIT_OK = 0
EXIT_CONFLICT = 2
EXIT_ERROR = 1

CLAUDE_DIR = ".claude"
ROOT_CLAUDE_MD = "CLAUDE.md"
PRESERVE_FILE_NAME = "sync-preserve.yaml"
SETTINGS_NAMES =("settings.json", "settings.local.json")


@dataclass
class AdoptReport:
    """導入前分類報告（路徑皆為相對專案根的 posix 字串）."""

    conflicts: list[str] = field(default_factory=list)  # 同名且內容不同
    settings: list[str] = field(default_factory=list)  # 同名 settings 類檔
    custom: list[str] = field(default_factory=list)  # 專案自訂、框架沒有
    identical: list[str] = field(default_factory=list)  # 同名同內容


def _relative_files(base: Path) -> set[str]:
    """列出 base 下 .claude/ 內所有檔與根目錄 CLAUDE.md（相對路徑）."""
    files: set[str] = set()
    claude_dir = base / CLAUDE_DIR
    if claude_dir.is_dir():
        files = {p.relative_to(base).as_posix() for p in claude_dir.rglob("*") if p.is_file()}
    if (base / ROOT_CLAUDE_MD).is_file():
        files.add(ROOT_CLAUDE_MD)
    return files


def _classify_pair(rel: str, project_root: Path, framework_root: Path, report: AdoptReport) -> None:
    if (project_root / rel).read_bytes() == (framework_root / rel).read_bytes():
        report.identical.append(rel)
    elif Path(rel).name in SETTINGS_NAMES:
        report.settings.append(rel)
    else:
        report.conflicts.append(rel)


def classify(project_root: Path, framework_root: Path) -> AdoptReport:
    """比對專案與框架（暫存區）的 .claude/ 及根目錄 CLAUDE.md."""
    report = AdoptReport()
    project_files = _relative_files(project_root)
    framework_files = _relative_files(framework_root)
    for rel in sorted(project_files & framework_files):
        _classify_pair(rel, project_root, framework_root, report)
    report.custom = sorted(project_files - framework_files)
    return report


def _print_diff(rel: str, project_root: Path, framework_root: Path) -> None:
    old = (project_root / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    new = (framework_root / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    for line in difflib.unified_diff(old, new, f"project/{rel}", f"framework/{rel}", lineterm=""):
        print(line)


def _print_report(report: AdoptReport, project_root: Path, framework_root: Path) -> None:
    print("[adopt] 導入前偵測報告")
    for title, items in (
        ("同名衝突（內容不同）", report.conflicts),
        ("同名 settings 類檔（需手動合併）", report.settings),
        ("專案自訂檔（框架沒有，導入時保留）", report.custom),
    ):
        print(f"{title}: {len(items)}")
        for rel in items:
            print(f"  {rel}")
    for rel in report.conflicts:
        _print_diff(rel, project_root, framework_root)
    if report.conflicts or report.settings:
        print("[adopt] 有同名衝突，已中止，未寫入任何檔。請手動處理上列檔案後重跑。")


def _clone(source: str, dest: Path) -> bool:
    result = subprocess.run(
        ["git", "clone", "--depth", "1", "--quiet", source, str(dest)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.stderr.write(f"[adopt] clone 失敗: {result.stderr.strip()}\n")
        return False
    return True


def _install(project_root: Path, framework_root: Path) -> None:
    """複製框架 .claude/ 與 CLAUDE.md；專案已有的同名檔（此時皆為同內容）不覆寫."""
    for rel in sorted(_relative_files(framework_root)):
        target = project_root / rel
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(framework_root / rel, target)


def _load_preserve_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_adopt_sync_pull_preserve", PRESERVE_MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_existing_preserve(preserve_file: Path) -> set[str]:
    """讀既有 sync-preserve.yaml 的 preserve 清單（解析與 sync-pull 共用）.

    Raises:
        OSError / ValueError / TypeError / yaml.YAMLError: 讀不到或解析不了。
    """
    entries = _load_preserve_module().load_preserve_list(preserve_file.parent)
    if not all(isinstance(entry, str) for entry in entries):
        raise ValueError(f"preserve 含非字串項目: {sorted(entries, key=repr)}")
    return entries


def _format_entry(entry: str) -> str:
    """原樣寫入後讀得回同一字串就不加引號，否則以雙引號字串寫入."""
    try:
        if yaml.safe_load(f"- {entry}") == [entry]:
            return entry
    except (yaml.YAMLError, ValueError):
        pass  # 不加引號就讀不了（含形似日期但數值不合法），落到下方加引號
    return json.dumps(entry, ensure_ascii=False)


def _register_preserve(project_root: Path, custom: list[str], existing: set[str]) -> list[str]:
    """把專案自訂檔（相對 .claude/）併入 sync-preserve.yaml，回傳本次登記的清單."""
    prefix = f"{CLAUDE_DIR}/"
    preserve_file = project_root / CLAUDE_DIR / PRESERVE_FILE_NAME
    new_entries = {
        rel[len(prefix):]
        for rel in custom
        if rel.startswith(prefix) and rel[len(prefix):] != PRESERVE_FILE_NAME
    }
    if not new_entries:
        return []
    merged = sorted(existing | new_entries)
    body = "preserve:\n" + "".join(f"  - {_format_entry(entry)}\n" for entry in merged)
    preserve_file.write_text(body, encoding="utf-8")
    return sorted(new_entries)


def run_adopt(project_root: Path, source: str) -> int:
    """導入框架。

    Returns:
        0 = 完成導入；2 = 有同名衝突或 settings 類同名檔而中止；
        1 = clone 失敗，或既有 sync-preserve.yaml 無法解析。
    """
    with tempfile.TemporaryDirectory(prefix="project-init-adopt-") as tmp:
        framework_root = Path(tmp) / "framework"
        if not _clone(source, framework_root):
            return EXIT_ERROR
        report = classify(project_root, framework_root)
        _print_report(report, project_root, framework_root)
        if report.conflicts or report.settings:
            return EXIT_CONFLICT
        try:
            # 安裝前先讀：解析不了時不得寫入任何檔
            existing = _read_existing_preserve(project_root / CLAUDE_DIR / PRESERVE_FILE_NAME)
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            sys.stderr.write(
                f"[adopt] 無法解析 {CLAUDE_DIR}/{PRESERVE_FILE_NAME}：{exc}；未做任何變更\n"
            )
            return EXIT_ERROR
        _install(project_root, framework_root)
        registered = _register_preserve(project_root, report.custom, existing)
        print(f"[adopt] 自訂檔留在原位並登記到 sync-preserve.yaml: {len(registered)}")
        for entry in registered:
            print(f"  {entry}")
        print("[adopt] 導入完成")
        return EXIT_OK
