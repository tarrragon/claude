"""test-hook-imports.sh 測試（3.3.0-W1-051）。

背景：舊版以 `timeout 5 python3 <hook>` 執行每支 hook。macOS 預設沒有 timeout 指令，
每支 hook 都以 command not found 結束，stderr 不含 import 錯誤，腳本因此全數回報通過。

本檔以只含必要工具、不含 timeout／gtimeout 的 PATH 執行腳本：
  - 正向對照：缺 import 的 hook 必須被判為失敗（結束碼非 0）
  - 對照：可正常 import 的 hook 判為通過
  - 直譯器不存在時，hook 不可被判為通過
  - 只載入模組、不跑 __main__（主流程的副作用不發生）
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "test-hook-imports.sh"
_TOOLS = ["bash", "env", "dirname", "basename", "grep", "find", "sort", "head", "cat", "mktemp", "rm", "xargs"]


def _make_project(tmp_path: Path, hooks: dict[str, str]) -> Path:
    root = tmp_path / "proj"
    scripts = root / ".claude" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(_SCRIPT, scripts / "test-hook-imports.sh")
    hooks_dir = root / ".claude" / "hooks"
    hooks_dir.mkdir(parents=True)
    for name, body in hooks.items():
        (hooks_dir / name).write_text(body, encoding="utf-8")
    (root / ".claude" / "skills").mkdir()
    return root


def _make_bin(tmp_path: Path, with_python: bool) -> Path:
    """建立只含必要工具的 bin 目錄；刻意不放 timeout 與 gtimeout。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tools = list(_TOOLS) + (["python3"] if with_python else [])
    for tool in tools:
        src = shutil.which(tool)
        assert src, f"測試環境缺 {tool}"
        (bin_dir / tool).symlink_to(src)
    return bin_dir


def _run(root: Path, bin_dir: Path, locale: str | None = None,
         extra_env: dict | None = None) -> subprocess.CompletedProcess:
    env = {"PATH": str(bin_dir), "HOME": os.environ.get("HOME", "/tmp")}
    if locale:
        env["LC_ALL"] = locale
    env.update(extra_env or {})
    bash = shutil.which("bash")
    return subprocess.run(
        [bash, str(root / ".claude" / "scripts" / "test-hook-imports.sh"), "--verbose"],
        capture_output=True, text=True, env=env, timeout=60,
    )


def test_bin_has_no_timeout_command(tmp_path):
    """前提：測試用 PATH 確實找不到 timeout／gtimeout。"""
    bin_dir = _make_bin(tmp_path, with_python=True)
    assert not (bin_dir / "timeout").exists()
    assert not (bin_dir / "gtimeout").exists()


def test_missing_import_hook_fails_without_timeout(tmp_path):
    """正向對照：缺 import 的 hook 在無 timeout 的 PATH 下被判為失敗。"""
    root = _make_project(tmp_path, {
        "broken-hook.py": "import module_that_does_not_exist_051\n",
        "good-hook.py": "import json\n",
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "[FAIL] .claude/hooks/broken-hook.py" in result.stdout
    assert "[PASS] .claude/hooks/good-hook.py" in result.stdout


def test_all_importable_hooks_pass_without_timeout(tmp_path):
    """對照：全部可 import 時結束碼為 0。"""
    root = _make_project(tmp_path, {"good-hook.py": "import json\n"})
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Pass: 1 | Fail: 0" in result.stdout


def test_unexecuted_hook_is_not_reported_as_pass(tmp_path):
    """python3 不存在時 hook 沒被載入，不可回報通過。"""
    root = _make_project(tmp_path, {"good-hook.py": "import json\n"})
    result = _run(root, _make_bin(tmp_path, with_python=False))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "[PASS]" not in result.stdout
    assert "未執行" in result.stdout


def test_unexecuted_hook_fails_under_utf8_locale(tmp_path):
    """UTF-8 locale 下輸出含全形字元的失敗行時，腳本不中途出錯，結束碼仍非 0。

    曾發生：`$rel_path（` 在 UTF-8 locale 被讀成變數名而觸發 unbound variable，
    且 EXIT trap 把結束碼改成 0，整體回報為通過。
    """
    root = _make_project(tmp_path, {"good-hook.py": "import json\n"})
    result = _run(root, _make_bin(tmp_path, with_python=False), locale="en_US.UTF-8")
    assert "unbound variable" not in result.stdout + result.stderr
    assert result.returncode != 0, result.stdout + result.stderr
    assert "Total: 1" in result.stdout


def test_main_block_is_not_executed(tmp_path):
    """只載入模組：__main__ 區塊的副作用不發生。"""
    marker = tmp_path / "main-ran"
    root = _make_project(tmp_path, {
        "side-effect-hook.py": (
            "from pathlib import Path\n"
            "if __name__ == '__main__':\n"
            f"    Path({str(marker)!r}).write_text('x')\n"
        ),
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    assert not marker.exists()


_PEP723_HOOK = (
    "#!/usr/bin/env -S uv run --quiet --script\n"
    "# /// script\n"
    "# requires-python = \">=3.11\"\n"
    "# dependencies = [\"pyyaml\"]\n"
    "# ///\n"
    "import yaml\n"
)


def test_pep723_dependency_is_loaded_via_uv(tmp_path):
    """宣告 PEP 723 依賴的 hook 依宣告帶依賴載入，不誤報缺 import。

    對照：同一份 import 拿掉宣告時，以系統直譯器載入（是否有 yaml 視環境而定，不斷言）。
    """
    if not shutil.which("uv"):
        import pytest
        pytest.skip("環境無 uv")
    bin_dir = _make_bin(tmp_path, with_python=True)
    (bin_dir / "uv").symlink_to(shutil.which("uv"))
    root = _make_project(tmp_path, {"yaml-hook.py": _PEP723_HOOK})
    result = _run(root, bin_dir)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] .claude/hooks/yaml-hook.py" in result.stdout


def test_pep723_dependency_with_environment_marker(tmp_path):
    """依賴字串含環境標記（巢狀引號）時仍能解析並載入。"""
    if not shutil.which("uv"):
        import pytest
        pytest.skip("環境無 uv")
    bin_dir = _make_bin(tmp_path, with_python=True)
    (bin_dir / "uv").symlink_to(shutil.which("uv"))
    hook = _PEP723_HOOK.replace(
        '# dependencies = ["pyyaml"]\n',
        "# dependencies = [\"pyyaml\",\n#     \"tomli>=1.2.0;python_version<'3.11'\",\n# ]\n",
    )
    root = _make_project(tmp_path, {"marker-hook.py": hook})
    result = _run(root, bin_dir)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[PASS] .claude/hooks/marker-hook.py" in result.stdout


def test_pep723_hook_without_uv_is_undetermined(tmp_path):
    """宣告依賴但找不到 uv：歸為無法判定，不回報通過、也不判為 import 斷裂（結束碼 0 但有示警）。"""
    root = _make_project(tmp_path, {
        "yaml-hook.py": _PEP723_HOOK,
        "good-hook.py": "import json\n",
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[SKIP] .claude/hooks/yaml-hook.py" in result.stdout
    assert "[PASS] .claude/hooks/yaml-hook.py" not in result.stdout
    assert "Hook import check incomplete: 1" in result.stdout
    assert "All hooks passed" not in result.stdout
    assert "[WARNING]" in result.stderr


def test_unresolvable_dependency_offline_is_undetermined(tmp_path):
    """離線且依賴無法解析：歸為無法判定，不與 import 斷裂混同。"""
    if not shutil.which("uv"):
        import pytest
        pytest.skip("環境無 uv")
    bin_dir = _make_bin(tmp_path, with_python=True)
    (bin_dir / "uv").symlink_to(shutil.which("uv"))
    hook = _PEP723_HOOK.replace('"pyyaml"', '"package-that-does-not-exist-051xyz"')
    root = _make_project(tmp_path, {"offline-hook.py": hook})
    env_extra = {"UV_OFFLINE": "1"}
    result = _run(root, bin_dir, extra_env=env_extra)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "[SKIP] .claude/hooks/offline-hook.py" in result.stdout
    assert "Undetermined: 1" in result.stdout


def test_import_breakage_still_fails_alongside_undetermined(tmp_path):
    """正向對照：同時有無法判定與真的 import 斷裂時，仍以斷裂為準回非零。"""
    root = _make_project(tmp_path, {
        "yaml-hook.py": _PEP723_HOOK,
        "broken-hook.py": "import module_that_does_not_exist_051\n",
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "[FAIL] .claude/hooks/broken-hook.py" in result.stdout


def test_pytest_support_files_are_skipped(tmp_path):
    """conftest.py 等 pytest 支援檔不列入 hook 載入檢查。"""
    root = _make_project(tmp_path, {
        "conftest.py": "import module_that_does_not_exist_051\n",
        "good-hook.py": "import json\n",
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "conftest.py" not in result.stdout


def _add_skill_hook(root: Path, rel: str, body: str) -> None:
    path = root / ".claude" / "skills" / "demo" / "hooks" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_skill_hook_tests_dir_is_not_collected(tmp_path):
    """hooks/tests 下含缺失 import 的測試檔不列入、不判 FAIL（issue #169）。"""
    root = _make_project(tmp_path, {"good-hook.py": "import json\n"})
    _add_skill_hook(root, "tests/test_demo_hook.py", "import pytest_missing_169\n")
    _add_skill_hook(root, "test_other_hook.py", "import pytest_missing_169\n")
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "test_demo_hook" not in result.stdout
    assert "test_other_hook" not in result.stdout
    assert "Total: 1 " in result.stdout


def test_real_skill_hook_import_failure_still_fails(tmp_path):
    """正向對照：skill 真正 hook 匯入失敗仍判 FAIL，測試檔仍被排除。"""
    root = _make_project(tmp_path, {"good-hook.py": "import json\n"})
    _add_skill_hook(root, "demo-hook.py", "import module_that_does_not_exist_169\n")
    _add_skill_hook(root, "tests/test_demo_hook.py", "import pytest_missing_169\n")
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "[FAIL] .claude/skills/demo/hooks/demo-hook.py" in result.stdout
    assert "test_demo_hook" not in result.stdout


def test_import_timeout_does_not_hang(tmp_path):
    """module-level 阻塞時由 python 端逾時結束，腳本不卡住。"""
    root = _make_project(tmp_path, {"slow-hook.py": "import time\ntime.sleep(30)\n"})
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert "Total: 1" in result.stdout


# ---- 並行載入（3.11.0-W1-816） ----

_SLOW_HOOK_SECONDS = 1
_CONCURRENCY_HOOK_COUNT = 12
_MAX_IMPORT_JOBS = 4


def test_results_keep_list_order_when_first_hook_is_slowest(tmp_path):
    """較慢的 hook 排在前面時，結果仍依清單順序，失敗仍反映在結束碼。"""
    root = _make_project(tmp_path, {
        "a-slow-hook.py": f"import time\ntime.sleep({_SLOW_HOOK_SECONDS})\n",
        "b-broken-hook.py": "import module_that_does_not_exist_816\n",
        "c-good-hook.py": "import json\n",
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 1, result.stdout + result.stderr
    lines = [line for line in result.stdout.splitlines() if line.startswith("[")]
    assert lines == [
        "[PASS] .claude/hooks/a-slow-hook.py",
        "[FAIL] .claude/hooks/b-broken-hook.py",
        "[PASS] .claude/hooks/c-good-hook.py",
    ]


def test_missing_result_files_are_reported_as_unexecuted(tmp_path):
    """xargs 沒有執行任何載入（沒有結果檔）時，全部列為失敗，不可當成通過。"""
    root = _make_project(tmp_path, {
        "a-good-hook.py": "import json\n",
        "b-good-hook.py": "import json\n",
    })
    bin_dir = _make_bin(tmp_path, with_python=True)
    fake_xargs = bin_dir / "xargs"
    fake_xargs.unlink()
    fake_xargs.write_text("#!/bin/sh\ncat >/dev/null\nexit 0\n", encoding="utf-8")
    fake_xargs.chmod(0o755)
    result = _run(root, bin_dir)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "[PASS]" not in result.stdout
    for name in ("a-good-hook.py", "b-good-hook.py"):
        assert f"[FAIL] .claude/hooks/{name} (未執行，rc=127)" in result.stdout


def _max_overlap(intervals: list[tuple[float, float]]) -> int:
    events = sorted([(start, 1) for start, _ in intervals] + [(end, -1) for _, end in intervals])
    running = peak = 0
    for _, delta in events:
        running += delta
        peak = max(peak, running)
    return peak


def test_hooks_are_loaded_concurrently_within_job_limit(tmp_path):
    """同時執行數大於 1 且不超過並行上限。"""
    record_dir = tmp_path / "records"
    record_dir.mkdir()
    body = (
        "import os, time\n"
        "start = time.time()\n"
        f"time.sleep({_SLOW_HOOK_SECONDS})\n"
        f"with open(os.path.join({str(record_dir)!r}, str(os.getpid())), 'w') as fh:\n"
        "    fh.write(f'{start} {time.time()}')\n"
    )
    hooks = {f"slow-{i:02d}-hook.py": body for i in range(_CONCURRENCY_HOOK_COUNT)}
    root = _make_project(tmp_path, hooks)
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    intervals = [tuple(map(float, p.read_text().split())) for p in record_dir.iterdir()]
    assert len(intervals) == _CONCURRENCY_HOOK_COUNT
    assert 1 < _max_overlap(intervals) <= _MAX_IMPORT_JOBS


def test_hook_names_with_space_and_quotes_are_passed_intact(tmp_path):
    """檔名含空白與引號時，經 xargs 傳遞後路徑不被切開或改寫。"""
    root = _make_project(tmp_path, {
        "a b'c-hook.py": "import json\n",
        "d \"e-hook.py": "import module_that_does_not_exist_816\n",
    })
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "[PASS] .claude/hooks/a b'c-hook.py" in result.stdout
    assert "[FAIL] .claude/hooks/d \"e-hook.py" in result.stdout


def test_absent_xargs_is_not_reported_as_pass(tmp_path):
    """PATH 找不到 xargs 時，全部列為未執行。"""
    root = _make_project(tmp_path, {"good-hook.py": "import json\n"})
    bin_dir = _make_bin(tmp_path, with_python=True)
    (bin_dir / "xargs").unlink()
    result = _run(root, bin_dir)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "[FAIL] .claude/hooks/good-hook.py (未執行，rc=127)" in result.stdout
    assert "[PASS]" not in result.stdout


def test_no_hooks_exits_zero(tmp_path):
    """清單為空時不呼叫載入，結束碼 0。"""
    root = _make_project(tmp_path, {})
    result = _run(root, _make_bin(tmp_path, with_python=True))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Total: 0 " in result.stdout
