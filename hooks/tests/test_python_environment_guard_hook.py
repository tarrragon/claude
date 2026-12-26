"""python-environment-guard-hook 入口行為：未預期例外不得以結束碼 0 吞掉。"""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

HOOK_FILE = Path(__file__).parent.parent / "python-environment-guard-hook.py"


def _run_entry(project: Path, setup: str) -> subprocess.CompletedProcess:
    """以 __main__ 執行 hook；setup 用來在子程序內替換 platform.system。"""
    code = "import platform, runpy\n{}\nrunpy.run_path({!r}, run_name='__main__')\n".format(
        setup, str(HOOK_FILE)
    )
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project), HOOK_TEST_ISOLATION="1")
    return subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )


def _log_text(project: Path) -> str:
    log_dir = project / ".claude" / "hook-logs" / "python-environment-guard"
    return "".join(f.read_text(encoding="utf-8") for f in log_dir.glob("*.log"))


def test_unexpected_error_exits_1_with_stderr_and_log(tmp_path):
    setup = (
        "def boom():\n"
        "    raise RuntimeError('guard-boom')\n"
        "platform.system = boom"
    )

    result = _run_entry(tmp_path, setup)

    assert result.returncode == 1
    assert "guard-boom" in result.stderr
    assert "guard-boom" in _log_text(tmp_path)


def test_normal_run_exits_0_silently_and_records_liveness(tmp_path):
    result = _run_entry(tmp_path, "platform.system = lambda: 'Darwin'")

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    liveness = tmp_path / ".claude" / "hook-logs" / "_liveness"
    records = [
        json.loads(line)
        for f in liveness.glob("*.jsonl")
        for line in f.read_text(encoding="utf-8").splitlines()
    ]
    assert [r["hook"] for r in records] == ["python-environment-guard"]


def test_find_real_python_asks_uv_for_system_interpreter(monkeypatch):
    """不帶 --system 時，uv run 環境內的 uv python find 會回傳 hook 自己的快取環境。"""
    hook = runpy.run_path(str(HOOK_FILE))
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="")

    monkeypatch.setattr(hook["shutil"], "which", lambda name: "/fake/uv")
    monkeypatch.setattr(hook["subprocess"], "run", fake_run)

    assert hook["_find_real_python_via_uv"]() is None
    assert calls == [
        ["uv", "python", "find", "--system", version]
        for version in hook["UV_VERSION_CANDIDATES"]
    ]
