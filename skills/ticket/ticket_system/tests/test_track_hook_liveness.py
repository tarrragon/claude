"""測試 ticket track hook-liveness 命令。

覆蓋 acceptance：以檔路徑與名稱兩種輸入皆正確回報 hook 筆數，輸出含解析到
的名稱；並涵蓋名稱解析三層、0 筆的兩種區分訊息、--since/--session 篩選。
"""

from __future__ import annotations

import argparse
import io
import json
import time
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from ticket_system.commands.track_hook_liveness import (
    execute_hook_liveness,
    resolve_hook_name,
    scan_liveness,
)


def _args(**overrides) -> argparse.Namespace:
    defaults = dict(
        operation="hook-liveness",
        hook=None,
        since=None,
        session=None,
        format="table",
    )
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def _write_liveness(tmp_path: Path, session_id: str, records: list) -> Path:
    liveness_dir = tmp_path / ".claude" / "hook-logs" / "_liveness"
    liveness_dir.mkdir(parents=True, exist_ok=True)
    path = liveness_dir / f"{session_id}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record) + "\n")
    return path


# ---------------------------------------------------------------------------
# resolve_hook_name（三層解析）
# ---------------------------------------------------------------------------


def test_resolve_hook_name_from_source_const(tmp_path):
    hook_file = tmp_path / "foo-guard-hook.py"
    hook_file.write_text('HOOK_NAME = "foo-guard"\n', encoding="utf-8")

    result = resolve_hook_name(str(hook_file))

    assert result["name"] == "foo-guard"
    assert result["source"] == "hook_name_const"
    assert result["resolved_from_path"] == str(hook_file)


def test_resolve_hook_name_from_source_run_hook_safely_literal(tmp_path):
    """實測涵蓋 82/122 個 .claude/hooks/*.py 的主要寫法：無 HOOK_NAME 常數，
    字面名稱直接傳給 run_hook_safely。此為 liveness "hook" 欄位的真正權威
    來源（見 .claude/lib/hook_logging.py:run_hook_safely）。"""
    hook_file = tmp_path / "bare-commit-guard-hook.py"
    hook_file.write_text(
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "bare-commit-guard"))\n',
        encoding="utf-8",
    )

    result = resolve_hook_name(str(hook_file))

    assert result["name"] == "bare-commit-guard"
    assert result["source"] == "run_hook_safely_literal"
    assert result["resolved_from_path"] == str(hook_file)


def test_resolve_hook_name_run_hook_safely_literal_takes_priority_over_const(tmp_path):
    """兩種寫法同時出現時（罕見），以實際傳給 run_hook_safely 的字面值為準
    ——那才是 liveness 記錄真正寫入的值，HOOK_NAME 常數若未被使用則是
    誤導。"""
    hook_file = tmp_path / "mixed-hook.py"
    hook_file.write_text(
        'HOOK_NAME = "unused-const"\n'
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "actually-used-name"))\n',
        encoding="utf-8",
    )

    result = resolve_hook_name(str(hook_file))

    assert result["name"] == "actually-used-name"
    assert result["source"] == "run_hook_safely_literal"


def test_resolve_hook_name_fallback_to_filename_stem(tmp_path):
    hook_file = tmp_path / "bar-check-hook.py"
    hook_file.write_text("# no HOOK_NAME const here\n", encoding="utf-8")

    result = resolve_hook_name(str(hook_file))

    assert result["name"] == "bar-check-hook"
    assert result["source"] == "filename_stem"


def test_resolve_hook_name_literal_for_nonexistent_path():
    result = resolve_hook_name("some-hook-name")

    assert result["name"] == "some-hook-name"
    assert result["source"] == "literal"
    assert result["resolved_from_path"] is None
    assert result["attempted"]  # 已嘗試過的解析形式須非空，供查無記錄時展示


def test_resolve_hook_name_appends_py_for_bare_stem_with_hook_suffix(tmp_path):
    """acceptance 案例一：檔名 stem 僅差 -hook 後綴（如 bare-commit-guard-hook
    -> bare-commit-guard）。使用者以檔名 stem（不含 .py）查詢時，須能解析
    到 .claude/hooks/<stem>.py 並讀出實際內部名稱。"""
    hooks_dir = tmp_path / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "bare-commit-guard-hook.py"
    hook_file.write_text(
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "bare-commit-guard"))\n',
        encoding="utf-8",
    )

    result = resolve_hook_name("bare-commit-guard-hook", search_root=tmp_path)

    assert result["name"] == "bare-commit-guard"
    assert result["source"] == "run_hook_safely_literal"
    assert result["resolved_from_path"] == str(hook_file)


def test_resolve_hook_name_appends_py_for_structurally_different_name(tmp_path):
    """acceptance 案例二：結構性不同，非單純去後綴（
    task-dispatch-readiness-check -> agent-dispatch-check）。"""
    hooks_dir = tmp_path / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "task-dispatch-readiness-check.py"
    hook_file.write_text(
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "agent-dispatch-check"))\n',
        encoding="utf-8",
    )

    result = resolve_hook_name("task-dispatch-readiness-check", search_root=tmp_path)

    assert result["name"] == "agent-dispatch-check"
    assert result["source"] == "run_hook_safely_literal"
    assert result["resolved_from_path"] == str(hook_file)


def test_resolve_hook_name_literal_records_attempted_forms(tmp_path):
    """完全找不到對應檔案時，attempted 須含「補 .py 於 .claude/hooks/」
    這個解析形式，供 0 筆訊息明示已嘗試過哪些方式（不得靜默回 0）。"""
    result = resolve_hook_name("never-heard-of-this-hook", search_root=tmp_path)

    assert result["source"] == "literal"
    assert any(
        a.endswith(str(Path(".claude") / "hooks" / "never-heard-of-this-hook.py"))
        for a in result["attempted"]
    )


# ---------------------------------------------------------------------------
# scan_liveness
# ---------------------------------------------------------------------------


def test_scan_liveness_aggregates_by_session(tmp_path):
    _write_liveness(
        tmp_path,
        "session-a",
        [
            {"hook": "foo-guard", "session_id": "session-a", "pid": 1, "ts": "2026-08-21T10:00:00"},
            {"hook": "foo-guard", "session_id": "session-a", "pid": 2, "ts": "2026-08-21T11:00:00"},
            {"hook": "other-hook", "session_id": "session-a", "pid": 3, "ts": "2026-08-21T12:00:00"},
        ],
    )
    _write_liveness(
        tmp_path,
        "session-b",
        [
            {"hook": "foo-guard", "session_id": "session-b", "pid": 4, "ts": "2026-08-20T09:00:00"},
        ],
    )
    liveness_dir = tmp_path / ".claude" / "hook-logs" / "_liveness"

    result = scan_liveness("foo-guard", liveness_dir)

    assert result["total"] == 3
    assert result["by_session"] == {"session-a": 2, "session-b": 1}
    assert result["latest_ts"] == "2026-08-21T11:00:00"


def test_scan_liveness_session_filter(tmp_path):
    _write_liveness(
        tmp_path,
        "session-a",
        [{"hook": "foo-guard", "session_id": "session-a", "pid": 1, "ts": "2026-08-21T10:00:00"}],
    )
    _write_liveness(
        tmp_path,
        "session-b",
        [{"hook": "foo-guard", "session_id": "session-b", "pid": 2, "ts": "2026-08-21T10:00:00"}],
    )
    liveness_dir = tmp_path / ".claude" / "hook-logs" / "_liveness"

    result = scan_liveness("foo-guard", liveness_dir, session_filter="session-a")

    assert result["total"] == 1
    assert result["by_session"] == {"session-a": 1}


def test_scan_liveness_no_match_returns_zero(tmp_path):
    _write_liveness(
        tmp_path,
        "session-a",
        [{"hook": "other-hook", "session_id": "session-a", "pid": 1, "ts": "2026-08-21T10:00:00"}],
    )
    liveness_dir = tmp_path / ".claude" / "hook-logs" / "_liveness"

    result = scan_liveness("foo-guard", liveness_dir)

    assert result["total"] == 0
    assert result["by_session"] == {}
    assert result["latest_ts"] is None


# ---------------------------------------------------------------------------
# execute_hook_liveness（CLI 層，含檔路徑與名稱兩種輸入）
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_project_root(tmp_path, monkeypatch):
    _write_liveness(
        tmp_path,
        "session-a",
        [{"hook": "foo-guard", "session_id": "session-a", "pid": 1, "ts": "2026-08-21T10:00:00"}],
    )
    monkeypatch.setattr(
        "ticket_system.commands.track_hook_liveness.current_project_root",
        lambda: str(tmp_path),
    )
    return tmp_path


def test_execute_with_literal_name_reports_resolved_name_and_count(fake_project_root):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="foo-guard"))

    output = buf.getvalue()
    assert rc == 0
    assert "解析名稱: foo-guard" in output
    assert "來源: literal" in output
    assert "總筆數: 1" in output


def test_execute_with_file_path_resolves_hook_name_const(fake_project_root):
    hook_file = fake_project_root / "foo-guard-hook.py"
    hook_file.write_text('HOOK_NAME = "foo-guard"\n', encoding="utf-8")

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook=str(hook_file)))

    output = buf.getvalue()
    assert rc == 0
    assert "解析名稱: foo-guard" in output
    assert "來源: hook_name_const" in output
    assert "總筆數: 1" in output


def test_execute_zero_records_unresolved_name_does_not_claim_untriggered(fake_project_root):
    """未經確認的名稱（literal）0 筆時，訊息不得把「hook 未觸發」列為候選
    解釋，須明示已嘗試過哪些解析形式——查詢工具的失敗形態不可與它要偵測
    的失敗形態同形。"""
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="never-seen-hook"))

    output = buf.getvalue()
    assert rc == 0
    assert "名稱未經確認" in output
    assert "已嘗試以下解析形式" in output
    assert "0 筆不代表 hook 未觸發" in output
    assert "名稱輸入錯誤或 hook 確實未觸發" not in output  # 舊版並列候選的措辭不得再出現


def test_execute_zero_records_filename_stem_source_is_also_unconfirmed(fake_project_root):
    """找到檔案但無法從原始碼解析出宣告名稱（無 run_hook_safely 字面呼叫、
    無 HOOK_NAME 常數）時，檔名 stem 仍只是猜測，須與 literal 同等謹慎，
    不可宣稱「hook 確實未觸發」。"""
    hook_file = fake_project_root / "never-triggered-hook.py"
    hook_file.write_text("# no HOOK_NAME const, no run_hook_safely call\n", encoding="utf-8")

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook=str(hook_file)))

    output = buf.getvalue()
    assert rc == 0
    assert "名稱未經確認" in output
    assert "已找到檔案" in output
    assert "hook 確實未觸發" not in output


def test_execute_zero_records_confirmed_source_says_no_record(fake_project_root):
    """名稱已由原始碼確認（run_hook_safely 字面呼叫）時，0 筆才可合理陳述
    為「hook 可能確實未觸發」——此時名稱本身已無疑義。"""
    hook_file = fake_project_root / "never-triggered-hook.py"
    hook_file.write_text(
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "never-triggered"))\n',
        encoding="utf-8",
    )

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook=str(hook_file)))

    output = buf.getvalue()
    assert rc == 0
    assert "名稱已由原始碼確認" in output
    assert "無任何記錄" in output
    assert "可能代表 hook 確實未觸發" in output


def test_execute_bare_stem_resolves_hook_suffix_difference(fake_project_root):
    """acceptance 案例一端到端：以檔名 stem（bare-commit-guard-hook，不含
    .py）查詢，須解析到內部名稱 bare-commit-guard 並回傳其記錄。"""
    hooks_dir = fake_project_root / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    (hooks_dir / "bare-commit-guard-hook.py").write_text(
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "bare-commit-guard"))\n',
        encoding="utf-8",
    )
    _write_liveness(
        fake_project_root,
        "session-b",
        [{"hook": "bare-commit-guard", "session_id": "session-b", "pid": 9, "ts": "2026-08-21T09:00:00"}],
    )

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="bare-commit-guard-hook"))

    output = buf.getvalue()
    assert rc == 0
    assert "解析名稱: bare-commit-guard" in output
    assert "來源: run_hook_safely_literal" in output
    assert "總筆數: 1" in output


def test_execute_bare_stem_resolves_structural_name_difference(fake_project_root):
    """acceptance 案例二端到端：以檔名 stem（task-dispatch-readiness-check）
    查詢，須解析到結構性不同的內部名稱 agent-dispatch-check 並回傳其記錄。"""
    hooks_dir = fake_project_root / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    (hooks_dir / "task-dispatch-readiness-check.py").write_text(
        "import sys\n"
        "from lib import run_hook_safely\n\n"
        "def main():\n"
        "    return 0\n\n"
        'sys.exit(run_hook_safely(main, "agent-dispatch-check"))\n',
        encoding="utf-8",
    )
    _write_liveness(
        fake_project_root,
        "session-c",
        [{"hook": "agent-dispatch-check", "session_id": "session-c", "pid": 10, "ts": "2026-08-21T09:30:00"}],
    )

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="task-dispatch-readiness-check"))

    output = buf.getvalue()
    assert rc == 0
    assert "解析名稱: agent-dispatch-check" in output
    assert "來源: run_hook_safely_literal" in output
    assert "總筆數: 1" in output


def test_execute_json_format(fake_project_root):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="foo-guard", format="json"))

    payload = json.loads(buf.getvalue())
    assert rc == 0
    assert payload["resolution"]["name"] == "foo-guard"
    assert payload["total"] == 1


def test_execute_missing_hook_input_returns_error():
    rc = execute_hook_liveness(_args(hook=""))
    assert rc == 2


def test_execute_invalid_since_format_returns_error(fake_project_root):
    rc = execute_hook_liveness(_args(hook="foo-guard", since="not-a-date"))
    assert rc == 2


# ---------------------------------------------------------------------------
# runtime 非阻擋錯誤（3.3.0-W1-204.2.1）：relay hook 寫入的
# hook-logs/_nonblocking_errors/<session>.jsonl，依 hook 檔名統計
# ---------------------------------------------------------------------------


def _write_nonblocking(root: Path, session_id: str, records: list) -> Path:
    d = root / ".claude" / "hook-logs" / "_nonblocking_errors"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{session_id}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def _nb(hook_file: str, event: str, ts: str, summary: str = "ModuleNotFoundError: x") -> dict:
    return {
        "hook_file": hook_file,
        "hook_name": event + ":Bash",
        "hook_event": event,
        "exit_code": 1,
        "summary": summary,
        "uuid": hook_file + ts,
        "session_id": "s1",
        "ts": ts,
    }


def test_scan_nonblocking_errors_counts_by_hook_file(tmp_path):
    from ticket_system.commands.track_hook_liveness import scan_nonblocking_errors

    _write_nonblocking(
        tmp_path,
        "s1",
        [
            _nb("crash-hook.py", "PreToolUse", "2026-11-13T10:00:00"),
            _nb("crash-hook.py", "SessionStart", "2026-11-13T11:00:00", "ImportError: y"),
            _nb("other-hook.py", "PreToolUse", "2026-11-13T12:00:00"),
        ],
    )
    d = tmp_path / ".claude" / "hook-logs" / "_nonblocking_errors"
    result = scan_nonblocking_errors("crash-hook.py", d)
    assert result["total"] == 2
    assert result["by_event"] == {"PreToolUse": 1, "SessionStart": 1}
    assert result["latest_ts"] == "2026-11-13T11:00:00"
    assert result["latest_summary"] == "ImportError: y"


def test_scan_nonblocking_errors_respects_since(tmp_path):
    from datetime import datetime

    from ticket_system.commands.track_hook_liveness import scan_nonblocking_errors

    _write_nonblocking(
        tmp_path,
        "s1",
        [
            _nb("crash-hook.py", "PreToolUse", "2026-11-12T10:00:00"),
            _nb("crash-hook.py", "PreToolUse", "2026-11-13T10:00:00"),
        ],
    )
    d = tmp_path / ".claude" / "hook-logs" / "_nonblocking_errors"
    result = scan_nonblocking_errors("crash-hook.py", d, since=datetime(2026, 11, 13))
    assert result["total"] == 1


def test_execute_lists_import_crash_errors_when_liveness_empty(fake_project_root):
    """import 期崩潰的 hook 到不了 run_hook_safely，liveness 0 筆；
    此時不得說「可能代表 hook 確實未觸發」，須列出 runtime 錯誤筆數。"""
    hook_file = fake_project_root / "crash-hook.py"
    hook_file.write_text(
        'import does_not_exist\nrun_hook_safely(main, "crash")\n', encoding="utf-8"
    )
    _write_nonblocking(
        fake_project_root,
        "s1",
        [
            _nb("crash-hook.py", "PreToolUse", "2026-11-13T10:00:00"),
            _nb("crash-hook.py", "PostToolUse", "2026-11-13T10:05:00"),
        ],
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook=str(hook_file)))
    output = buf.getvalue()
    assert rc == 0
    assert "runtime 非阻擋錯誤: 2 筆" in output
    assert "ModuleNotFoundError: x" in output
    assert "可能代表 hook 確實未觸發" not in output


def test_execute_reports_zero_nonblocking_errors(fake_project_root):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="foo-guard"))
    assert rc == 0
    assert "runtime 非阻擋錯誤: 0 筆" in buf.getvalue()


def test_execute_json_includes_nonblocking_errors(fake_project_root):
    _write_nonblocking(
        fake_project_root, "s1", [_nb("foo-guard.py", "PreToolUse", "2026-11-13T10:00:00")]
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="foo-guard", format="json"))
    payload = json.loads(buf.getvalue())
    assert rc == 0
    assert payload["nonblocking_errors"]["total"] == 1


# --- _shared_state_root：不依賴 --path-format=absolute（git 2.31+）-----------


def _fake_old_git(common_dir_output: str):
    """模擬 git 2.30：不認得的 --xxx 選項原樣印成一行（rc=0），其餘照常輸出。"""
    import subprocess

    def fake_run(cmd, *a, **kw):
        lines = []
        for arg in cmd[cmd.index("rev-parse") + 1:]:
            lines.append(common_dir_output if arg == "--git-common-dir" else arg)
        return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(lines) + "\n", stderr="")

    return fake_run


@pytest.mark.parametrize("git_output", [".git", "/abs/main/.git"])
def test_shared_state_root_relative_and_absolute_output(monkeypatch, tmp_path, git_output):
    import subprocess

    from ticket_system.commands import track_hook_liveness as mod

    monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
    seen = []
    fake = _fake_old_git(git_output)
    monkeypatch.setattr(subprocess, "run", lambda cmd, *a, **kw: (seen.append(cmd), fake(cmd))[1])
    root = mod._shared_state_root(tmp_path)
    assert all("--path-format=absolute" not in c for c in seen)
    expected = tmp_path if git_output == ".git" else Path("/abs/main")
    assert root == expected


def test_shared_state_root_real_main_and_linked_worktree(monkeypatch, tmp_path):
    import subprocess

    from ticket_system.commands import track_hook_liveness as mod

    monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
    main = (tmp_path / "main").resolve()
    wt = (tmp_path / "wt").resolve()
    main.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                 ["commit", "-q", "--allow-empty", "-m", "i"],
                 ["worktree", "add", "-q", "-b", "b", str(wt)]):
        subprocess.run(["git", "-C", str(main), *args], check=True, capture_output=True)
    assert mod._shared_state_root(main) == main
    assert mod._shared_state_root(wt) == main


# ---------------------------------------------------------------------------
# uuid 去重與逾時紀錄
# ---------------------------------------------------------------------------


def _timeout(hook_file: str, uuid: str) -> dict:
    record = _nb(hook_file, "SessionStart", "2026-11-14T10:00:00", "逾時（40000 毫秒）")
    return dict(record, kind="timeout", uuid=uuid)


def test_scan_nonblocking_errors_dedupes_and_separates_timeouts(tmp_path):
    from ticket_system.commands.track_hook_liveness import scan_nonblocking_errors

    first = dict(_nb("crash-hook.py", "PreToolUse", "2026-11-13T10:00:00"), uuid="u1")
    second = dict(first, uuid="u2", kind="error")
    no_uuid = _nb("crash-hook.py", "PreToolUse", "2026-11-13T11:00:00")
    del no_uuid["uuid"]
    _write_nonblocking(
        tmp_path,
        "s1",
        [first, first, second, second, no_uuid, no_uuid,
         _timeout("crash-hook.py", "t1"), _timeout("crash-hook.py", "t1"),
         _timeout("command hook 12", "t2"), _timeout("other-hook.py", "t3")],
    )
    result = scan_nonblocking_errors(
        "crash-hook.py", tmp_path / ".claude" / "hook-logs" / "_nonblocking_errors"
    )
    assert result["total"] == 4
    assert result["timeouts"] == 1
    assert result["unattributed_timeouts"] == 1


def test_execute_table_shows_timeout_lines(fake_project_root):
    _write_nonblocking(
        fake_project_root,
        "s1",
        [_timeout("crash-hook.py", "t1"), _timeout("command hook 12", "t2")],
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        execute_hook_liveness(_args(hook="crash-hook"))
    out = buf.getvalue()
    assert "runtime 非阻擋錯誤: 0 筆" in out
    assert "runtime 逾時: 1 筆" in out
    assert "另有 1 筆逾時紀錄沒有 hook 檔名，無法歸屬到特定 hook" in out


def test_execute_table_without_timeouts_is_unchanged(fake_project_root):
    buf = io.StringIO()
    with redirect_stdout(buf):
        execute_hook_liveness(_args(hook="crash-hook"))
    assert buf.getvalue().rstrip("\n").endswith("不計入上方筆數）")
    assert "逾時" not in buf.getvalue()


# ---------------------------------------------------------------------------
# skill 內 hook 的名稱解析
# ---------------------------------------------------------------------------


def _write_hook(path: Path, source: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def test_resolve_hook_name_finds_skill_hook_by_stem(tmp_path):
    hook_file = _write_hook(
        tmp_path / ".claude" / "skills" / "s1" / "hooks" / "only-hook.py",
        'run_hook_safely(main, "only")\n',
    )

    result = resolve_hook_name("only-hook", search_root=tmp_path)

    assert result["name"] == "only"
    assert result["source"] == "run_hook_safely_literal"
    assert result["resolved_from_path"] == str(hook_file)


def test_execute_same_name_in_two_skills_lists_both_paths(fake_project_root):
    paths = [
        _write_hook(
            fake_project_root / ".claude" / "skills" / skill / "hooks" / "dup-hook.py",
            'run_hook_safely(main, "%s")\n' % skill,
        )
        for skill in ("s1", "s2")
    ]

    result = resolve_hook_name("dup-hook", search_root=fake_project_root)
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="dup-hook"))

    assert result["name"] == "dup-hook"
    assert result["source"] == "literal"
    assert result["resolved_from_path"] is None
    assert rc == 0
    assert all(str(p) in buf.getvalue() for p in paths)


@pytest.mark.parametrize(
    "module_path, import_line",
    [
        (".claude/lib/shared_const.py", "from lib.shared_const import HOOK_NAME\n"),
        (".claude/lib/shared_const.py", "from shared_const import (\n    HOOK_NAME,\n)\n"),
        (".claude/skills/s1/hooks/pkg/config.py", "from pkg.config import HOOK_NAME\n"),
    ],
)
def test_resolve_hook_name_follows_imported_hook_name(tmp_path, module_path, import_line):
    _write_hook(tmp_path / module_path, 'HOOK_NAME ="imported-name"\n')
    hook_file = _write_hook(
        tmp_path / ".claude" / "skills" / "s1" / "hooks" / "x-hook.py",
        import_line + "run_hook_safely(main, HOOK_NAME)\n",
    )

    result = resolve_hook_name(str(hook_file))

    assert result["name"] == "imported-name"
    assert result["source"] == "hook_name_const"


def test_resolve_hook_name_unfindable_import_stays_unconfirmed(tmp_path):
    hook_file = _write_hook(
        tmp_path / ".claude" / "hooks" / "x-hook.py",
        "from nowhere import HOOK_NAME\nrun_hook_safely(main, HOOK_NAME)\n",
    )

    result = resolve_hook_name(str(hook_file))

    assert result["name"] == "x-hook"
    assert result["source"] == "filename_stem"


# ---------------------------------------------------------------------------
# --since：時區與未來時間
# ---------------------------------------------------------------------------


@pytest.fixture
def taipei_tz(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Taipei")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(
    "since",
    ["2026-08-21T10:00:00+08:00", "2026-08-21T02:00:00Z", "2026-08-21T10:00:00"],
)
def test_execute_since_timezone_forms_filter_identically(fake_project_root, taipei_tz, since):
    _write_liveness(
        fake_project_root,
        "session-b",
        [{"hook": "foo-guard", "session_id": "session-b", "pid": 2, "ts": "2026-08-21T09:59:59"}],
    )
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = execute_hook_liveness(_args(hook="foo-guard", since=since))

    assert rc == 0
    assert "總筆數: 1" in buf.getvalue()


def test_execute_future_since_warns_without_untriggered_claim(fake_project_root, capsys):
    hook_file = _write_hook(
        fake_project_root / "f-hook.py", 'run_hook_safely(main, "foo-guard")\n'
    )

    rc = execute_hook_liveness(_args(hook=str(hook_file), since="2099-01-01"))

    captured = capsys.readouterr()
    assert rc == 0
    assert "[hook-liveness] 警告：--since 晚於現在，沒有可比對的時段" in captured.err
    assert "[無記錄] --since 晚於現在，沒有可比對的時段。" in captured.out
    assert "可能代表 hook 確實未觸發" not in captured.out


def test_execute_past_since_has_no_warning(fake_project_root, capsys):
    rc = execute_hook_liveness(_args(hook="foo-guard", since="2026-08-22"))

    captured = capsys.readouterr()
    assert rc == 0
    assert captured.err == ""
    assert "晚於現在" not in captured.out
