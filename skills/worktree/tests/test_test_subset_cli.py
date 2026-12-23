"""test_subset 本機命令入口：與閘門原有入口 merge_gate.select_test_files 選出相同的測試檔。"""
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import merge_gate as mg  # noqa: E402

LIB = ".claude/skills/demo/lib/util.py"
T_IMPORTS = ".claude/skills/demo/tests/test_imports_util.py"
T_PLAIN = ".claude/skills/demo/tests/test_plain.py"
FILES = {
    LIB: "def f():\n    return 1\n",
    T_IMPORTS: "from util import f\n\n\ndef test_a():\n    assert f()\n",
    T_PLAIN: "def test_b():\n    assert True\n",
}


@pytest.fixture
def root(tmp_path):
    for rel, text in FILES.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(tmp_path)


def run_cli(root, *args):
    proc = subprocess.run([sys.executable, str(SCRIPTS / "test_subset.py"), "--root", root, *args],
                          capture_output=True, text=True)
    return proc.returncode, [line for line in proc.stdout.splitlines() if line]


def test_cli_matches_gate_entry_and_discriminates(root):
    rc, out = run_cli(root, LIB)
    assert rc == 0
    assert out == mg.select_test_files([LIB], root)
    assert T_IMPORTS in out  # 匯入改動檔者選中
    assert T_PLAIN not in out  # E1 對照：未匯入者不選


def test_cli_depth_option_matches_gate_entry(root):
    rc, out = run_cli(root, "--depth", "1", LIB)
    assert rc == 0
    assert out == mg.select_test_files([LIB], root, depth=1)


def test_cli_no_match_outputs_nothing(root):
    assert run_cli(root, ".claude/skills/demo/README.md") == (0, [])


@pytest.mark.parametrize("path, explained", [(".claude/skills/demo/README.md", True), (LIB, False)])
def test_cli_explains_zero_selection_on_stderr(root, path, explained):
    """選中 0 檔時說明閘門會退回全套件，避免把空白讀成免跑；有選中時無此行。"""
    proc = subprocess.run([sys.executable, str(SCRIPTS / "test_subset.py"), "--root", root, path],
                          capture_output=True, text=True)
    assert proc.returncode == 0
    assert ("退回該套件的全套件" in proc.stderr) is explained
