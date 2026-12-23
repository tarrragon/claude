"""推送者角色檢查測試：lib/framework_role.py 的判定與 sync-claude-push.py 的閘門。

涵蓋：第一行標記判 master、引述／條件句／非第一行標記判 consumer（E2）、只差第一行
標記的對照（E1）、CLAUDE.md 缺檔／非 UTF-8 fail-closed、拒絕說明寫 stderr 且各成因
指引不同、dry-run 角色不符時非 0 結束、文件字面與常數一致。
判定輸入一律為 fixture，不讀測試所在 repo 的 CLAUDE.md。
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_CLAUDE_DIR = Path(__file__).resolve().parents[2]
_SCRIPT = _CLAUDE_DIR / "scripts" / "sync-claude-push.py"
_ROLE_CLI = _CLAUDE_DIR / "lib" / "framework_role.py"
_spec = importlib.util.spec_from_file_location("sync_claude_push_role", _SCRIPT)
assert _spec and _spec.loader
mod = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_push_role"] = mod
_spec.loader.exec_module(mod)  # type: ignore[union-attr]

MARKER = mod.MASTER_ROLE_MARKER
DECLARATION = "本 repo 是框架的主控方"
MISSING_MARKER = "第一行缺標記"


def _project(tmp_path: Path, claude_md: str | bytes | None) -> Path:
    (tmp_path / ".claude").mkdir(parents=True)
    if isinstance(claude_md, str):
        claude_md = claude_md.encode("utf-8")
    if claude_md is not None:
        (tmp_path / "CLAUDE.md").write_bytes(claude_md)
    return tmp_path


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(f"{MARKER}\n# 專案\n", id="marker-only"),
        pytest.param(f"{MARKER}\n{DECLARATION}\n", id="marker-and-declaration"),
        pytest.param(f"{MARKER}\r\n# 專案\r\n", id="crlf"),
        pytest.param(f"\ufeff{MARKER}\n# 專案\n", id="bom"),
        pytest.param(f"\ufeff{MARKER}  \r\n# 專案\r\n", id="bom-trailing-space-crlf"),
        pytest.param(MARKER, id="no-newline"),
    ],
)
def test_first_line_marker_is_master(tmp_path: Path, content: str) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, content))[0] == "master"


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(f"上游寫著「{DECLARATION}」\n", id="quoted"),
        pytest.param(f"上游的句式是 `{DECLARATION}`\n", id="declaration-inline-code"),
        pytest.param(f"> {DECLARATION}\n", id="blockquote"),
        pytest.param(f"```\n{DECLARATION}\n```\n", id="declaration-fence"),
        pytest.param(f"如果{DECLARATION}，才執行 sync-push\n", id="conditional"),
        pytest.param(f"```\n{MARKER}\n```\n", id="marker-fence"),
        pytest.param(f"`{MARKER}`\n", id="marker-inline-code"),
        pytest.param(f"# 專案\n{MARKER}\n", id="marker-second-line"),
        pytest.param(f"\n{MARKER}\n", id="marker-after-blank-line"),
        pytest.param(f"{MARKER} 說明\n", id="marker-with-suffix"),
        pytest.param("<!-- claude-framework-role: consumer -->\n", id="other-role"),
        pytest.param("本專案不是框架主控方\n", id="negated"),
        pytest.param("", id="empty"),
    ],
)
def test_anything_else_is_consumer(tmp_path: Path, content: str) -> None:
    """E2：引述、條件句、不在第一行或不逐字相等的標記都不得判為主控方。"""
    assert mod.detect_pusher_role(_project(tmp_path, content))[0] == "consumer"


@pytest.mark.parametrize("text", [f"**角色**：{DECLARATION}（說明）", "本專案為框架主控方"])
def test_declaration_without_marker_is_consumer_with_hint(tmp_path: Path, text: str) -> None:
    role, reason = mod.detect_pusher_role(_project(tmp_path, text))
    assert role == "consumer"
    assert MISSING_MARKER in reason


def test_plain_consumer_has_no_marker_hint(tmp_path: Path) -> None:
    role, reason = mod.detect_pusher_role(
        _project(tmp_path, "# 某專案\n本專案是 consumer，框架主控方是 llm-dev")
    )
    assert role == "consumer"
    assert MISSING_MARKER not in reason


def test_missing_claude_md_is_unknown(tmp_path: Path) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, None))[0] == "unknown"


def test_non_utf8_claude_md_is_unknown(tmp_path: Path) -> None:
    assert mod.detect_pusher_role(_project(tmp_path, b"\xff\xfe\x00bad"))[0] == "unknown"


def _forbid_push_flow(monkeypatch) -> None:
    def _forbidden(*a, **k):
        raise AssertionError("非主控方不應進入 commit-first／clone／tag 流程")

    monkeypatch.setattr(mod, "ensure_committed", _forbidden)
    monkeypatch.setattr(mod, "run_git", _forbidden)


@pytest.mark.parametrize(
    "content, role, guidance",
    [
        pytest.param("本專案是 consumer", "consumer", "framework-issue（建 issue", id="consumer"),
        pytest.param(DECLARATION, "consumer", f"第一行加上 {MARKER}", id="missing-marker"),
        pytest.param(None, "unknown", "存在且為 UTF-8", id="unknown"),
    ],
)
def test_main_rejects_non_master_on_stderr(
    tmp_path, monkeypatch, capsys, content, role, guidance
) -> None:
    """非主控方不進入推送流程；拒絕說明在 stderr，且只含自己成因的指引。"""
    root = _project(tmp_path, content)
    monkeypatch.setattr(sys, "argv", ["sync-claude-push.py"])
    monkeypatch.setattr(mod, "find_project_root", lambda: root)
    _forbid_push_flow(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert f"推送者角色判定: {role}" in captured.out
    assert "拒絕推送" in captured.err and "拒絕推送" not in captured.out
    all_guidance = {"framework-issue（建 issue", f"第一行加上 {MARKER}", "存在且為 UTF-8"}
    assert {g for g in all_guidance if g in captured.err} == {guidance}


class _Reached(Exception):
    pass


def _sentinel(*a, **k):
    raise _Reached


def test_main_master_passes_role_gate(tmp_path, monkeypatch, capsys) -> None:
    """主控方通過角色閘門：下一步 ensure_committed 被呼叫（以哨兵中斷）。"""
    root = _project(tmp_path, f"{MARKER}\n# 專案\n")
    monkeypatch.setattr(sys, "argv", ["sync-claude-push.py"])
    monkeypatch.setattr(mod, "find_project_root", lambda: root)
    monkeypatch.setattr(mod, "ensure_committed", _sentinel)
    with pytest.raises(_Reached):
        mod.main()
    assert "推送者角色判定: master" in capsys.readouterr().out


def test_dry_run_consumer_exits_nonzero_and_skips_clone(tmp_path, monkeypatch, capsys) -> None:
    root = _project(tmp_path, "本專案是 consumer")
    monkeypatch.setattr(mod, "find_project_root", lambda: root)
    monkeypatch.setattr(mod, "run_git", lambda *a, **k: pytest.fail("dry-run 不應連線"))
    with pytest.raises(SystemExit) as exc:
        mod.run_dry_run("HEAD")
    assert exc.value.code == 1
    captured = capsys.readouterr()
    assert "推送者角色判定: consumer" in captured.out
    assert "正式推送會被擋" in captured.err


def test_dry_run_master_prints_role(tmp_path, monkeypatch, capsys) -> None:
    root = _project(tmp_path, f"{MARKER}\n# 專案\n")
    monkeypatch.setattr(mod, "find_project_root", lambda: root)
    monkeypatch.setattr(mod, "run_git", _sentinel)
    with pytest.raises(_Reached):
        mod.run_dry_run("HEAD")
    assert "推送者角色判定: master" in capsys.readouterr().out


# 完整形狀的 CLAUDE.md（標題、表格、多段文字，含上游實際的散文宣告句）
_CLAUDE_MD = f"""# CLAUDE.md

本文件為 Claude Code 在此專案中的開發指導規範。

## 1. 專案身份

| 項目 | 值 |
|------|------|
| **版本規則** | SemVer |

**角色**：{DECLARATION}（用戶裁定）。
"""


def _role_cli(root: Path) -> str:
    result = subprocess.run(
        [sys.executable, str(_ROLE_CLI), str(root)], capture_output=True, text=True, encoding="utf-8"
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_role_depends_only_on_first_line_marker(tmp_path: Path) -> None:
    """E1：同一份 CLAUDE.md 只差第一行有無標記，函式與命令列入口的角色都不同。"""
    marked = _project(tmp_path / "marked", f"{MARKER}\n{_CLAUDE_MD}")
    plain = _project(tmp_path / "plain", _CLAUDE_MD)
    assert mod.detect_pusher_role(marked)[0] == "master"
    assert mod.detect_pusher_role(plain)[0] == "consumer"
    assert "推送者角色判定: master" in _role_cli(marked)
    assert "推送者角色判定: consumer" in _role_cli(plain)


@pytest.mark.parametrize(
    "doc",
    ["skills/framework-issue/references/escalation-flow.md", "commands/sync-push.md"],
)
def test_docs_quote_marker_literal(doc: str) -> None:
    """文件寫的標記字面與常數一致。"""
    assert MARKER in (_CLAUDE_DIR / doc).read_text(encoding="utf-8")
