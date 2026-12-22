"""run-with-timeout.py 在 Windows 的行為（在 POSIX 上模擬）：明示不支援後直接執行命令。"""
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "run-with-timeout.py"

# subprocess 須先於平台改寫載入：它在 import 時依 msvcrt 是否存在決定實作
LAUNCHER = """
import os, runpy, shutil, signal, subprocess, sys
if "FAKE_WHICH" in os.environ:
    shutil.which = lambda name: os.environ["FAKE_WHICH"]
sys.modules["fcntl"] = None
for name in ("SIGHUP", "SIGQUIT"):
    delattr(signal, name)
for name in ("killpg", "getuid", "getloadavg", "O_NOFOLLOW"):
    delattr(os, name)
sys.platform = "win32"
script = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
"""


def _run(tmp_path, *args, windows=True, env=None):
    argv = [sys.executable, "-c", LAUNCHER, str(SCRIPT)] if windows else [sys.executable, str(SCRIPT)]
    stub = tmp_path / "orphan-none.py"
    stub.write_text("print('ORPHAN_SUMMARY matched=0 skipped=0 suspects=0 registered=0')")
    full_env = {**os.environ, "CLAUDE_SLOT_LOCK_DIR": str(tmp_path / "slots"),
                "CLAUDE_PROC_REGISTRY_DIR": str(tmp_path / "registry"),
                "CLAUDE_ORPHAN_SCRIPT": str(stub), **(env or {})}
    return subprocess.run([*argv, *args], capture_output=True, text=True, timeout=60, env=full_env)


def test_runs_command_and_prints_one_unsupported_line(tmp_path):
    command = [sys.executable, "-c", "print('ran'); raise SystemExit(7)"]
    result = _run(tmp_path, "30", "--", *command)
    assert result.returncode == 7, result.stderr
    assert result.stdout.strip() == "ran"
    assert len(result.stderr.splitlines()) == 1
    assert result.stderr.startswith("run-with-timeout:") and "Windows" in result.stderr
    # 對照：非 Windows 時同一命令不印這一行
    assert "Windows" not in _run(tmp_path, "30", "--", *command, windows=False).stderr


def test_held_marker_not_passed_to_command(tmp_path):
    code = "import os; print(os.environ.get('CLAUDE_SLOT_HELD_BY'))"
    result = _run(tmp_path, "30", "--", sys.executable, "-c", code, env={"CLAUDE_SLOT_HELD_BY": "1"})
    assert result.stdout.strip() == "None", result.stderr


def test_launches_path_resolved_by_which(tmp_path):
    """flutter、npm 在 Windows 是 .bat／.cmd：CreateProcess 不查 PATHEXT，須先解析出完整路徑。"""
    result = _run(tmp_path, "30", "--", "only-found-by-which", "-c", "print('ran')",
                  env={"FAKE_WHICH": sys.executable})
    assert (result.returncode, result.stdout.strip()) == (0, "ran"), result.stderr


def test_missing_command_and_usage_exit_codes(tmp_path):
    assert _run(tmp_path, "30", "--", str(tmp_path / "no-such-command")).returncode == 127
    assert _run(tmp_path, "30").returncode == 2
