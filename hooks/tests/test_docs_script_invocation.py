"""框架文件呼叫框架腳本一律寫 `uv run --no-project <路徑>`。

Windows 沒有 python3，macOS 預設沒有 python，照文件執行即失敗。
本測試掃描受版控的框架文件，攔下以直譯器直接呼叫框架腳本的寫法。
"""

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]

OLD_INVOCATION = re.compile(r"python3? +(?:(?:\./|<[^>\s]+>/)?\.claude/|\$FI/)")

SCANNED_PATHSPECS = (".claude", "docs/roadmap.md")
EXCLUDED_PREFIXES = (".claude/migration-backups/", ".claude/project-integration/")
EXCLUDED_NAMES = ("CHANGELOG.md",)

_PAST_CASE = "案例敘述當時實際執行的命令，改寫會使紀錄失真"
_PAST_REPORT = "歷史實作紀錄與測試報告，敘述當時執行的命令"

ALLOWED = {
    ".claude/error-patterns/process-compliance/PC-148-hook-dual-registration-shebang-bypass.md": _PAST_CASE,
    ".claude/error-patterns/process-compliance/PC-V1-001-sync-push-unknown-arg-as-commit-msg-triggers-real-push.md": _PAST_CASE,
    ".claude/error-patterns/implementation/IMP-APP-001-get-project-root-dual-impl-type-divergence.md": _PAST_CASE,
    ".claude/hook-specs/handoff-reminder-hook-implementation.md": _PAST_REPORT,
    ".claude/hook-specs/parallel-suggestion-hook-test-report.md": _PAST_REPORT,
    ".claude/references/hooks/COMMAND_ENTRANCE_GATE_UPDATES.md": _PAST_REPORT,
    ".claude/skills/line-board/SKILL.md": "敘述看板程式實際以 python3 啟動解析腳本，程式未改前文件不可先改",
}


def scanned_documents(root: Path) -> list[str]:
    """受版控且納入檢查的 Markdown 相對路徑；不存在的檔不會列出。"""
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", *SCANNED_PATHSPECS],
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [
        path
        for path in listed.split("\0")
        if path.endswith(".md")
        and not path.startswith(EXCLUDED_PREFIXES)
        and Path(path).name not in EXCLUDED_NAMES
        and (root / path).is_file()
    ]


def old_invocation_lines(text: str) -> list[int]:
    return [
        number
        for number, line in enumerate(text.splitlines(), start=1)
        if OLD_INVOCATION.search(line)
    ]


def _lines_in(path: str) -> list[int]:
    return old_invocation_lines((REPO_ROOT / path).read_text(encoding="utf-8"))


def test_framework_docs_call_scripts_through_uv():
    documents = scanned_documents(REPO_ROOT)
    assert documents, "沒有掃到任何文件，檢查本身失效"

    violations = [
        f"{path}:{number}"
        for path in documents
        if path not in ALLOWED
        for number in _lines_in(path)
    ]

    assert not violations, (
        "下列位置以直譯器直接呼叫框架腳本，改寫為 `uv run --no-project <路徑>`：\n"
        + "\n".join(violations)
    )


def test_every_allowed_entry_has_reason_and_is_still_needed():
    documents = set(scanned_documents(REPO_ROOT))

    unexplained = [path for path, reason in ALLOWED.items() if not reason.strip()]
    stale = [path for path in ALLOWED if path in documents and not _lines_in(path)]

    assert not unexplained, f"允許清單缺理由：{unexplained}"
    assert not stale, f"允許清單已無舊寫法，應移除：{stale}"


@pytest.mark.parametrize(
    "command",
    [
        "python3 .claude/x.py",
        "python .claude/x.py",
        "python3 ./.claude/x.py",
        "python3 <checkout>/.claude/x.py",
        "python3 $FI/x.py",
        "uv run python .claude/x.py",
    ],
)
def test_old_invocation_is_detected(command):
    assert old_invocation_lines(f"前文\n{command}\n") == [2]


@pytest.mark.parametrize(
    "command",
    [
        "uv run --no-project .claude/x.py",
        "uv run --no-project --with pyyaml .claude/x.py",
        "uv run --no-project $FI/x.py",
        "python3 -c 'print(1)'",
    ],
)
def test_uv_run_invocation_is_accepted(command):
    assert old_invocation_lines(command) == []
