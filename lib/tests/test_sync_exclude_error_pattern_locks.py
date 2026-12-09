"""error-pattern 鎖檔（.allocator.lock / .readme-index.lock）排除測試（#151）。

E1/E2 對照：同一批輸入下含該排除（鎖檔）與不該排除（同目錄的 error-pattern 內容檔）。
Ticket：3.8.1-W1-007
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

import pytest  # noqa: E402

from lib.sync_exclude_manifest import (  # noqa: E402
    LOCAL_ONLY_PATTERNS,
    required_gitignore_entries,
    should_exclude,
)

LOCK_NAMES = (".allocator.lock", ".readme-index.lock")
KEPT_PATHS = (
    "error-patterns/README.md",
    "error-patterns/process-compliance/PC-001-example.md",
)


@pytest.mark.parametrize("name", LOCK_NAMES)
def test_lock_in_local_only_patterns(name):
    assert name in LOCAL_ONLY_PATTERNS


@pytest.mark.parametrize("name", LOCK_NAMES)
def test_should_exclude_lock(name):
    assert should_exclude(Path("error-patterns") / name) is True


@pytest.mark.parametrize("name", LOCK_NAMES)
def test_required_gitignore_entries_include_lock(name):
    assert f".claude/**/{name}" in required_gitignore_entries()


@pytest.mark.parametrize("rel", KEPT_PATHS)
def test_content_files_not_excluded(rel):
    assert should_exclude(Path(rel)) is False
