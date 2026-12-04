"""scan_count：零命中（exit 0）與沒掃到（exit 3）必須可區分（E2 正向對照）。"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from lib import scan_count  # noqa: E402

SCRIPT = Path(scan_count.__file__)


def _run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
    )


def test_zero_hits_prints_zero_exit_zero(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hello\n")
    r = _run("nomatch", str(f))
    assert r.stdout.strip() == "0"
    assert r.returncode == scan_count.EXIT_OK == 0


def test_counts_hits_across_files(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("x\nx\n")
    b.write_text("x\ny\n")
    r = _run("x", str(a), str(b))
    assert r.stdout.strip() == "3"
    assert r.returncode == 0


def test_missing_file_nonzero_and_listed(tmp_path):
    """正向對照：路徑不存在必須非零，stderr 列出該檔。"""
    ghost = tmp_path / "ghost.txt"
    r = _run("x", str(ghost))
    assert r.returncode == scan_count.EXIT_NOT_SCANNED != 0
    assert str(ghost) in r.stderr


def test_two_names_joined_as_one_arg_nonzero(tmp_path):
    """正向對照：兩檔名串成單一參數（zsh 未拆分變數）必須非零。"""
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("x\n")
    b.write_text("x\n")
    r = _run("x", f"{a} {b}")
    assert r.returncode == scan_count.EXIT_NOT_SCANNED
    assert r.stdout.strip() != "0"


def test_unreadable_file_nonzero(tmp_path):
    """正向對照：讀取失敗（目錄、非 UTF-8 以外的 OSError）回非零並列出。"""
    d = tmp_path / "adir"
    d.mkdir()
    r = _run("x", str(d))
    assert r.returncode == scan_count.EXIT_NOT_SCANNED
    assert str(d) in r.stderr


def test_missing_among_readable_still_nonzero(tmp_path):
    a = tmp_path / "a.txt"
    a.write_text("x\n")
    r = _run("x", str(a), str(tmp_path / "ghost"))
    assert r.returncode == scan_count.EXIT_NOT_SCANNED
