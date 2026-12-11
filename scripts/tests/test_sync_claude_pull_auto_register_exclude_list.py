"""auto_register_hooks 讀 hook-exclude-list.json 失敗時須寫 stderr 並保守略過（3.9.0-W1-357）。"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_ar_exclude_list", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_ar_exclude_list"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]

if pull.yaml is None:
    pytest.skip("pyyaml 未安裝", allow_module_level=True)

SKIP_LITERAL = "auto_register 已略過"
REGISTRY = (
    "hooks:\n"
    "  excluded-hook.py:\n    event: PreToolUse\n    matcher: Bash\n"
    "  normal-hook.py:\n    event: PreToolUse\n    matcher: Bash\n"
)


def _setup(root: Path, exclude_text: str) -> Path:
    claude = root / ".claude"
    (claude / "config").mkdir(parents=True)
    (claude / "hooks").mkdir(parents=True)
    (claude / "config" / "hook-registry.yaml").write_text(REGISTRY, encoding="utf-8")
    (claude / "settings.json").write_text(json.dumps({}), encoding="utf-8")
    for name in ("excluded-hook.py", "normal-hook.py"):
        (claude / "hooks" / name).write_text("# hook\n", encoding="utf-8")
    (claude / "hooks" / "hook-exclude-list.json").write_text(exclude_text, encoding="utf-8")
    return claude / "settings.json"


def test_exclude_list_malformed_warns_and_registers_nothing(tmp_path, capsys):
    settings = _setup(tmp_path, "{not json")
    assert pull.auto_register_hooks(tmp_path) == 0
    err = capsys.readouterr().err
    assert "hook-exclude-list.json" in err and SKIP_LITERAL in err
    assert "hooks" not in json.loads(settings.read_text(encoding="utf-8"))


def test_exclude_list_valid_excludes_listed_hook(tmp_path, capsys):
    settings = _setup(tmp_path, json.dumps({"exclude": ["excluded-hook.py"]}))
    assert pull.auto_register_hooks(tmp_path) == 1
    assert SKIP_LITERAL not in capsys.readouterr().err
    text = settings.read_text(encoding="utf-8")
    assert "normal-hook.py" in text and "excluded-hook.py" not in text
