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
