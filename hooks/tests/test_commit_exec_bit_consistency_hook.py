"""commit-exec-bit-consistency-hook 單元測試（E2 正向對照 + 一致時不提示的對照）。

以真實暫存 git repo 驗證，不 mock index。
"""

from __future__ import annotations

import importlib.util
import logging
import subprocess
import sys
import tracemalloc
from pathlib import Path

import pytest

HOOK_PATH = Path(__file__).resolve().parent.parent / "commit-exec-bit-consistency-hook.py"
LOG = logging.getLogger("test-exec-bit")


@pytest.fixture(scope="module")
def hook():
    spec = importlib.util.spec_from_file_location("exec_bit_hook", HOOK_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@t")
    _git(tmp_path, "config", "user.name", "t")
    return tmp_path


def _stage(repo: Path, name: str, content: str, mode: str) -> None:
    path = repo / name
    path.write_text(content)
    _git(repo, "add", name)
    _git(repo, "update-index", f"--chmod={mode}", name)


def test_shebang_with_100644_prompts(hook, repo):
    """正向對照：有 shebang 卻 100644 必提示。"""
    _stage(repo, "a.py", "#!/usr/bin/env python3\nprint(1)\n", "-x")
    msg = hook.evaluate_staged(str(repo), LOG)
    assert msg is not None and "a.py" in msg and "+x" in msg


def test_no_shebang_with_100755_prompts(hook, repo):
    """正向對照：無 shebang 卻 100755 必提示。"""
    _stage(repo, "b.md", "# doc\n", "+x")
    msg = hook.evaluate_staged(str(repo), LOG)
    assert msg is not None and "b.md" in msg and "-x" in msg


def test_consistent_shebang_100755_silent(hook, repo):
    _stage(repo, "c.sh", "#!/bin/sh\necho\n", "+x")
    assert hook.evaluate_staged(str(repo), LOG) is None


def test_consistent_plain_100644_silent(hook, repo):
    _stage(repo, "d.md", "text\n", "-x")
    assert hook.evaluate_staged(str(repo), LOG) is None


def test_only_staged_content_judged(hook, repo):
    """index 內容無 shebang，工作樹後來加了 shebang：以 staged 內容為準，不提示。"""
    _stage(repo, "e.py", "print(1)\n", "-x")
    (repo / "e.py").write_text("#!/usr/bin/env python3\nprint(1)\n")
    assert hook.evaluate_staged(str(repo), LOG) is None


def test_commit_command_detection(hook):
    assert hook.is_git_commit_command("git commit -m x")
    assert hook.is_git_commit_command("git -C /tmp/w commit -m x")
    assert not hook.is_git_commit_command("git log --oneline")
    assert not hook.is_git_commit_command("echo git commit")


def test_exception_is_logged_and_fails_open(hook, monkeypatch, capsys):
    """例外：寫日誌 + stderr 一行，回 0 放行。"""
    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(hook, "check_commit", boom)
    monkeypatch.setattr(hook, "read_json_from_stdin",
                        lambda logger: {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
    assert hook.main() == 0
    assert "boom" in capsys.readouterr().err


def _record_git_argv(hook, monkeypatch, repo: Path) -> list:
    """執行一次 evaluate_staged，回傳期間所有子程序的引數串列。

    subprocess.run 內部也走 Popen，替換 Popen 即涵蓋兩種啟動方式。
    """
    real_popen = subprocess.Popen
    calls = []

    class Recording(real_popen):
        def __init__(self, cmd, *args, **kwargs):
            calls.append(list(cmd))
            super().__init__(cmd, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(hook.subprocess, "Popen", Recording)
        assert hook.evaluate_staged(str(repo), LOG) is None
    return calls


def _repo_with_plain_files(path: Path, total: int) -> Path:
    path.mkdir()
    _git(path, "init", "-q")
    for i in range(total):
        (path / f"f{i}.md").write_text(f"text {i}\n")
    _git(path, "add", "-A")
    return path


def test_git_subprocess_count_independent_of_staged_files(hook, tmp_path, monkeypatch):
    """50 個 staged 檔與 1 個檔的 git 子程序數相同（tarrragon/claude#216）。"""
    counts = [
        len(_record_git_argv(hook, monkeypatch, _repo_with_plain_files(tmp_path / f"r{n}", n)))
        for n in (1, 50)
    ]
    assert counts == [2, 2], counts


def test_git_argument_length_independent_of_staged_files(hook, tmp_path, monkeypatch):
    """10 檔與 1000 檔的引數總長相同（兩個 repo 路徑等長）。"""
    lengths = []
    for name, total in (("ra", 10), ("rb", 1000)):
        repo = _repo_with_plain_files(tmp_path / name, total)
        calls = _record_git_argv(hook, monkeypatch, repo)
        lengths.append(sum(len(arg) for cmd in calls for arg in cmd))
    assert lengths[0] == lengths[1], lengths


def _cache_entry(repo: Path, name: bytes, content: bytes, mode: str) -> None:
    """直接寫 index：可建立檔案系統不接受的檔名與符號連結。"""
    oid = subprocess.run(
        ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
        input=content, check=True, capture_output=True,
    ).stdout.strip()
    subprocess.run(
        ["git", "-C", str(repo), "update-index", "-z", "--index-info"],
        input=mode.encode() + b" " + oid + b"\t" + name + b"\0",
        check=True, capture_output=True,
    )


def test_mixed_staged_inputs_message_unchanged(hook, repo):
    """對照：缺 +x、多 +x、一致、符號連結、非 UTF-8 檔名、空檔的提示逐字固定。"""
    _cache_entry(repo, b"need_exec.py", b"#!/bin/sh\n", "100644")
    _cache_entry(repo, b"need_plain.md", b"# doc\n", "100755")
    _cache_entry(repo, b"ok.sh", b"#!/bin/sh\n", "100755")
    _cache_entry(repo, b"link", b"#!target", "120000")
    _cache_entry(repo, b"bad\xff.py", b"#!/bin/sh\n", "100644")
    _cache_entry(repo, b"empty_exec", b"", "100755")
    _cache_entry(repo, b"empty_plain", b"", "100644")
    assert hook.evaluate_staged(str(repo), LOG) == "\n".join([
        "[權限位與 shebang 不一致提示]（判準：lib/executable_bits.has_shebang，staged 內容）",
        "  有 shebang 但 index mode 100644，應 +x: need_exec.py",
        "  無 shebang 但 index mode 100755，應 -x: empty_exec",
        "  無 shebang 但 index mode 100755，應 -x: need_plain.md",
        "修正：git update-index --chmod=+x|-x <path>（於提交前執行）。本提示不阻擋提交。",
    ])


def _replace_cat_file(hook, monkeypatch, script: str) -> None:
    """把 `git cat-file` 換成執行 script 的 Python 子程序；其他命令照常。"""
    real_popen = subprocess.Popen

    class Replaced(real_popen):
        def __init__(self, cmd, *args, **kwargs):
            if "cat-file" in cmd:
                cmd = [sys.executable, "-c", script]
            super().__init__(cmd, *args, **kwargs)

    monkeypatch.setattr(hook.subprocess, "Popen", Replaced)
    monkeypatch.setattr(hook, "CAT_FILE_TIMEOUT_SECONDS", 2, raising=False)


_FAILURE_SCRIPTS = {
    "nonzero": "import sys; sys.exit(128)",
    "short_output": "import sys; sys.stdin.buffer.read(); sys.stdout.write('boom')",
    "timeout": "import time; time.sleep(30)",
}


def _run_main_on_commit(hook, monkeypatch, repo: Path) -> int:
    monkeypatch.setattr(hook, "setup_hook_logging", lambda name: LOG)
    monkeypatch.setattr(hook, "read_json_from_stdin", lambda logger: {
        "tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git commit -m x"},
    })
    return hook.main()


@pytest.mark.parametrize("failure", ["nonzero", "short_output", "timeout"])
def test_cat_file_failure_is_logged_and_fails_open(hook, repo, monkeypatch, capsys, caplog, failure):
    """cat-file 結束碼非 0、輸出筆數不符或逾時：日誌 + stderr，回 0 放行。"""
    _stage(repo, "secret_name.py", "#!/bin/sh\n", "-x")
    _replace_cat_file(hook, monkeypatch, _FAILURE_SCRIPTS[failure])
    assert _run_main_on_commit(hook, monkeypatch, repo) == 0
    captured = capsys.readouterr()
    assert "檢查失敗（不阻擋）" in captured.err
    assert "secret_name" not in captured.err
    assert captured.out == ""
    assert "權限位一致性檢查失敗" in caplog.text
    if failure == "timeout":
        assert "timed out after 2 seconds" in captured.err


def _bulk_cache_entries(repo: Path, entries: list) -> None:
    """entries 為 (name, content, mode)；一次寫入 index，不建立檔案。"""
    oids = {}
    for _, content, _ in entries:
        if content not in oids:
            oids[content] = subprocess.run(
                ["git", "-C", str(repo), "hash-object", "-w", "--stdin"],
                input=content, check=True, capture_output=True,
            ).stdout.strip().decode()
    subprocess.run(
        ["git", "-C", str(repo), "update-index", "-z", "--index-info"],
        input="".join(f"{mode} {oids[c]}\t{name}\0" for name, c, mode in entries).encode(),
        check=True, capture_output=True,
    )


def test_paths_beyond_command_line_limit_still_prompt(hook, repo):
    """路徑總長超過 1M 字元（3000 筆、每筆約 500 字元）仍有提示。"""
    entries = [(f"{i:04d}_" + "p" * 495, b"text\n", "100644") for i in range(3000)]
    entries.append(("zz_need.py", b"#!/bin/sh\n", "100644"))
    _bulk_cache_entries(repo, entries)
    assert sum(len(name) for name, _, _ in entries) > 1_000_000
    msg = hook.evaluate_staged(str(repo), LOG)
    assert msg is not None and "+x: zz_need.py" in msg


def test_cwd_in_subdirectory_still_prompts(hook, repo):
    """cwd 在子目錄：有提示，路徑相對 repo 根。"""
    (repo / "sub").mkdir()
    _stage(repo, "sub/a.py", "#!/bin/sh\n", "-x")
    _stage(repo, "top.py", "#!/bin/sh\n", "-x")
    msg = hook.evaluate_staged(str(repo / "sub"), LOG)
    assert msg is not None and "+x: sub/a.py" in msg and "+x: top.py" in msg


def test_pathspec_magic_filename_still_prompts(hook, repo):
    """檔名以 :( 開頭不被當成 pathspec magic。"""
    _cache_entry(repo, b":(weird", b"#!/bin/sh\n", "100644")
    msg = hook.evaluate_staged(str(repo), LOG)
    assert msg is not None and "+x: :(weird" in msg


def test_large_blobs_are_not_held_in_memory(hook, repo):
    """4 個 50MB 的 staged 檔，Python 配置峰值增加低於 20MB。"""
    size = 50 * 1024 * 1024
    for i in range(4):
        with (repo / f"big{i}.bin").open("wb") as handle:
            handle.write(b"#!")
            handle.write(bytes([48 + i]) * size)
    _git(repo, "add", "-A")
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        msg = hook.evaluate_staged(str(repo), LOG)
        increase = tracemalloc.get_traced_memory()[1] - before
    finally:
        tracemalloc.stop()
    assert msg is not None and "+x: big3.bin" in msg
    assert increase < 20 * 1024 * 1024, increase
