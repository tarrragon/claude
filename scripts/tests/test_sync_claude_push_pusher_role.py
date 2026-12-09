"""sync-claude-push.py 推送者角色檢查測試（3.8.1-W1-008）。

涵蓋：consumer 被拒且不進入 commit/tag 流程（正向對照）、主控方通過、
CLAUDE.md 缺檔／非 UTF-8 fail-closed、dry-run 輸出角色判定、本 repo 判為主控方。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-push.py"
_spec = importlib.util.spec_from_file_location("sync_claude_push_role", _SCRIPT)
assert _spec and _spec.loader
mod = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_push_role"] = mod
_spec.loader.exec_module(mod)  # type: ignore[union-attr]

_REPO_ROOT = Path(__file__).resolve().parents[3]


def _project(tmp_path: Path, claude_md: str | bytes | None) -> Path:
    (tmp_path / ".claude").mkdir()
    if isinstance(claude_md, str):
        (tmp_path / "CLAUDE.md").write_text(claude_md, encoding="utf-8")
    elif isinstance(claude_md, bytes):
        (tmp_path / "CLAUDE.md").write_bytes(claude_md)
    return tmp_path


@pytest.mark.parametrize(
    "text",
    ["**角色**：本 repo 是框架的主控方（說明）", "本專案為框架主控方"],
)
def test_master_declaration_detected(tmp_path: Path, text: str) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, text))[0] == "master"


@pytest.mark.parametrize(
    "text",
    ["# 某專案\n本專案是 consumer，框架主控方是 llm-dev", "本專案不是框架主控方"],
)
def test_consumer_without_declaration(tmp_path: Path, text: str) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, text))[0] == "consumer"


def test_missing_claude_md_is_unknown(tmp_path: Path) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, None))[0] == "unknown"


def test_non_utf8_claude_md_is_unknown(tmp_path: Path) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, b"\xff\xfe\x00bad"))[0] == "unknown"


def test_main_consumer_rejected_before_push_flow(tmp_path, monkeypatch, capsys) -> None:
    root = _project(tmp_path, "本專案是 consumer")
    monkeypatch.setattr(sys, "argv", ["sync-claude-push.py"])
    monkeypatch.setattr(mod, "find_project_root", lambda: root)

    def _forbidden(*a, **k):
        raise AssertionError("consumer 不應進入 commit-first／clone／tag 流程")

    monkeypatch.setattr(mod, "ensure_committed", _forbidden)
    monkeypatch.setattr(mod, "run_git", _forbidden)
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 1
    assert "consumer" in capsys.readouterr().out


def test_main_unknown_rejected(tmp_path, monkeypatch, capsys) -> None:
    root = _project(tmp_path, None)
    monkeypatch.setattr(sys, "argv", ["sync-claude-push.py"])
    monkeypatch.setattr(mod, "find_project_root", lambda: root)
    monkeypatch.setattr(mod, "ensure_committed", lambda *_: pytest.fail("不應進入推送流程"))
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 1
    assert "判讀不了角色" in capsys.readouterr().out


def test_main_master_passes_role_gate(tmp_path, monkeypatch, capsys) -> None:
    """主控方通過角色閘門：下一步 ensure_committed 被呼叫（以哨兵中斷）。"""
    root = _project(tmp_path, "本 repo 是框架的主控方")
    monkeypatch.setattr(sys, "argv", ["sync-claude-push.py"])
    monkeypatch.setattr(mod, "find_project_root", lambda: root)

    class _Reached(Exception):
        pass

    def _sentinel(*a, **k):
        raise _Reached

    monkeypatch.setattr(mod, "ensure_committed", _sentinel)
    with pytest.raises(_Reached):
        mod.main()
    assert "master" in capsys.readouterr().out


def test_dry_run_consumer_prints_role_and_skips_clone(tmp_path, monkeypatch, capsys) -> None:
    root = _project(tmp_path, "本專案是 consumer")
    monkeypatch.setattr(mod, "find_project_root", lambda: root)
    monkeypatch.setattr(mod, "run_git", lambda *a, **k: pytest.fail("dry-run 不應連線"))
    mod.run_dry_run("HEAD")
    out = capsys.readouterr().out
    assert "推送者角色判定: consumer" in out
    assert "正式推送會被擋" in out


def test_dry_run_master_prints_role(tmp_path, monkeypatch, capsys) -> None:
    root = _project(tmp_path, "本 repo 是框架的主控方")
    monkeypatch.setattr(mod, "find_project_root", lambda: root)

    class _Reached(Exception):
        pass

    def _sentinel(*a, **k):
        raise _Reached

    monkeypatch.setattr(mod, "run_git", _sentinel)
    with pytest.raises(_Reached):
        mod.run_dry_run("HEAD")
    assert "推送者角色判定: master" in capsys.readouterr().out


def test_this_repo_is_master() -> None:
    role, _ = mod.detect_pusher_role(_REPO_ROOT)
    assert role == "master"
