"""gh_common.py 的 Git Bash 參數改寫偵測測試。

environ 以參數或 monkeypatch 傳入，不需要 Windows；gh 一律以替身取代。
"""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import gh_common  # noqa: E402

GIT_BASH = {"MSYSTEM": "MINGW64"}
REWRITTEN = "C:/Program Files/Git/context 實測"


@pytest.mark.parametrize(
    "argv, environ, expected",
    [
        pytest.param(["--summary", REWRITTEN], GIT_BASH, [REWRITTEN], id="summary-value"),
        pytest.param(
            ["--title=C:/Program Files/Git/ticket"],
            GIT_BASH,
            ["--title=C:/Program Files/Git/ticket"],
            id="title-equals",
        ),
        pytest.param(["--content-file", "C:/work/git/x.md"], GIT_BASH, [], id="content-file"),
        pytest.param(
            ["--content-file=C:/work/git/x.md", "--todolist", "D:/work/git/t.yaml"],
            GIT_BASH,
            [],
            id="path-options",
        ),
        pytest.param(
            ["--summary", "文字中間提到 C:/Program Files/Git/x"], GIT_BASH, [], id="mid-text"
        ),
        pytest.param(
            ["--summary", REWRITTEN],
            {**GIT_BASH, "MSYS_NO_PATHCONV": "1"},
            [],
            id="no-pathconv",
        ),
        pytest.param(["--summary", REWRITTEN], {}, [], id="no-msystem"),
    ],
)
def test_find_msys_rewritten_args(argv, environ, expected):
    assert gh_common.find_msys_rewritten_args(argv, environ) == expected


@pytest.fixture
def gh_calls(monkeypatch):
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(gh_common.shutil, "which", lambda name: "/fake/gh")
    monkeypatch.setattr(gh_common.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["section_comment.py", "--summary", REWRITTEN])
    monkeypatch.delenv("MSYS_NO_PATHCONV", raising=False)
    monkeypatch.delenv("MSYSTEM", raising=False)
    return calls


def test_preflight_rejects_rewritten_args(gh_calls, monkeypatch, capsys):
    monkeypatch.setenv("MSYSTEM", "MINGW64")

    assert gh_common.preflight() == 1

    stderr = capsys.readouterr().err
    assert REWRITTEN in stderr
    assert "MSYS_NO_PATHCONV=1" in stderr
    assert gh_calls == []


def test_preflight_unchanged_without_msystem(gh_calls, capsys):
    assert gh_common.preflight() == 0

    assert capsys.readouterr().err == ""
    assert gh_calls == [["gh", "auth", "status"]]
