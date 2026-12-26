"""merge_gate.py `suites` 子命令：自 stdin 讀路徑、印出會選中的套件，只讀。"""

import io
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import gate_periodic as gp  # noqa: E402
import merge_gate as mg  # noqa: E402

SCRIPT = Path(__file__).parent.parent / "scripts" / "merge_gate.py"
DECLARATION = 'suites:\n  spec-check:\n    prefixes: ["docs/spec/"]\n    command: ["true"]\n'


def write(repo, name, text):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run_suites(repo, paths):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "suites", "--repo", str(repo)],
        input="".join(f"{p}\n" for p in paths), capture_output=True, text=True,
    )


def tree(repo):
    return {str(p.relative_to(repo)): p.read_bytes() if p.is_file() else None for p in repo.rglob("*")}


@pytest.mark.parametrize("paths, expected", [
    ([".claude/rules/core/a.md"], ["hooks"]),
    (["docs/spec/a.md"], ["spec-check"]),
    (["CLAUDE.md"], []),
    ([], []),
], ids=["rule", "declared", "outside", "empty"])
def test_suites_lists_selected(tmp_path, paths, expected):
    write(tmp_path, ".claude/project-integration/merge-gate.yaml", DECLARATION)
    proc = run_suites(tmp_path, paths)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == expected


def test_suites_leaves_no_trace(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("suites 子命令必須只讀")

    monkeypatch.setattr(mg, "merge_snapshot", forbidden)
    monkeypatch.setattr(mg, "_run_suites", forbidden)
    monkeypatch.setattr(gp, "PeriodicSuite", forbidden)
    write(tmp_path, "a.txt", "x")
    before = tree(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO(".claude/rules/core/a.md\n"))
    assert mg.main(["suites", "--repo", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "hooks\n"
    assert tree(tmp_path) == before


def test_broken_declaration_exits_2(tmp_path):
    write(tmp_path, ".claude/project-integration/merge-gate.yaml", "suites: [\n")
    proc = run_suites(tmp_path, [".claude/rules/core/a.md"])
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert "merge-gate.yaml" in proc.stderr
