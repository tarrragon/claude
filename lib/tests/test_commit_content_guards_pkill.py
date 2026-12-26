"""提交層：腳本新增行含全機終止命令時提出 warn（3.10.0-W1-616）。"""

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from lib import commit_content_guards as ccg  # noqa: E402
from lib.commit_content_guards import StagedFile  # noqa: E402

LOGGER = logging.getLogger("pkill-content-test")
SOURCE = "global-pkill"


def _findings(tmp_path, rel_path, added):
    files = [StagedFile(rel_path, "", added, added)]
    found = ccg._run_all_checks(files, tmp_path, LOGGER)
    return [f for f in found if f.source == SOURCE]


@pytest.mark.parametrize("rel_path,added", [
    ("scripts/a.sh", "pkill -f x\n"),
    ("scripts/a.bash", "  sudo killall node\n"),
    ("scripts/a.zsh", "true;pkill -f x\n"),
    ("scripts/a.sh", "cat p | xargs pkill\n"),
    ("scripts/a.sh", "x=$(pkill -f x)\n"),
    ("scripts/a.py", 'subprocess.run(["pkill", "-f", name])\n'),
    ("scripts/a.py", 's = "no pkill here"\n'),
])
def test_added_line_warns_without_blocking(tmp_path, rel_path, added):
    found = _findings(tmp_path, rel_path, added)
    assert [f.severity for f in found] == ["warn"]
    assert rel_path in found[0].message
    assert "orphan-test-procs.py" in found[0].message
    assert "kill <PID>" in found[0].message


@pytest.mark.parametrize("rel_path,added", [
    ("scripts/a.sh", "# pkill -f x\n"),
    ("scripts/a.py", "    # pkill -f x\n"),
    ("scripts/tests/a.sh", "pkill -f x\n"),
    ("tests/a.py", "pkill -f x\n"),
    ("docs/a.md", "pkill -f x\n"),
    ("scripts/a.sh", "kill $(pgrep x)\n"),
    ("scripts/a.sh", "p[k]ill -f x\n"),
    ("scripts/a.sh", ""),
    (".claude/hooks/global-pkill-guard-hook.py", '"pkill" \n'),
])
def test_excluded_inputs_have_no_finding(tmp_path, rel_path, added):
    assert _findings(tmp_path, rel_path, added) == []
