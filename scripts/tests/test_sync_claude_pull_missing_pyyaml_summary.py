"""缺 pyyaml 時 hook 自動登記降級，須列入結尾未驗證摘要（issue #97）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "sync-claude-pull.py"
_spec = importlib.util.spec_from_file_location("sync_claude_pull_missing_pyyaml", _SCRIPT)
assert _spec and _spec.loader
pull = importlib.util.module_from_spec(_spec)
sys.modules["sync_claude_pull_missing_pyyaml"] = pull
_spec.loader.exec_module(pull)  # type: ignore[union-attr]


def test_missing_pyyaml_listed_in_unverified_summary(monkeypatch, capsys):
    pull._UNVERIFIED_CHECKS.clear()
    monkeypatch.setattr(pull, "yaml", None)
    pull.record_missing_pyyaml_unverified()
    pull.report_unverified_summary()
    assert "pyyaml" in capsys.readouterr().err
    pull._UNVERIFIED_CHECKS.clear()


def test_pyyaml_present_not_listed(monkeypatch, capsys):
    pull._UNVERIFIED_CHECKS.clear()
    monkeypatch.setattr(pull, "yaml", object())
    pull.record_missing_pyyaml_unverified()
    pull.report_unverified_summary()
    assert "pyyaml" not in capsys.readouterr().err
