"""commit-exec-bit-consistency-hook 單元測試（E2 正向對照 + 一致時不提示的對照）。

以真實暫存 git repo 驗證，不 mock index。
"""

from __future__ import annotations

import importlib.util
import logging
import subprocess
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


def test_git_subprocess_count_independent_of_staged_files(hook, tmp_path, monkeypatch):
    """50 個 staged 檔與 1 個檔的 git 子程序數相同（tarrragon/claude#216）。"""
    real_git = hook._git
    counts = []
    for total in (1, 50):
        repo = tmp_path / f"r{total}"
        repo.mkdir()
        _git(repo, "init", "-q")
        for i in range(total):
            (repo / f"f{i}.md").write_text(f"text {i}\n")
        _git(repo, "add", "-A")
        calls = []

        def counting(*args, **kwargs):
            calls.append(args)
            return real_git(*args, **kwargs)

        monkeypatch.setattr(hook, "_git", counting)
        assert hook.evaluate_staged(str(repo), LOG) is None
        counts.append(len(calls))
    assert counts[0] == counts[1], counts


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


@pytest.mark.parametrize("failure", ["nonzero", "short_output", "timeout"])
def test_cat_file_failure_is_logged_and_fails_open(hook, repo, monkeypatch, capsys, caplog, failure):
    """cat-file 結束碼非 0、輸出筆數不符或逾時：日誌 + stderr，回 0 放行。"""
    _stage(repo, "a.py", "#!/bin/sh\n", "-x")
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if "cat-file" not in cmd:
            return real_run(cmd, *args, **kwargs)
        if failure == "timeout":
            raise subprocess.TimeoutExpired(cmd, 10)
        rc = 128 if failure == "nonzero" else 0
        return subprocess.CompletedProcess(cmd, rc, b"", b"boom")

    monkeypatch.setattr(hook.subprocess, "run", fake_run)
    monkeypatch.setattr(hook, "setup_hook_logging", lambda name: LOG)
    monkeypatch.setattr(hook, "read_json_from_stdin", lambda logger: {
        "tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git commit -m x"},
    })
    assert hook.main() == 0
    captured = capsys.readouterr()
    assert "檢查失敗（不阻擋）" in captured.err
    assert captured.out == ""
    assert "權限位一致性檢查失敗" in caplog.text
