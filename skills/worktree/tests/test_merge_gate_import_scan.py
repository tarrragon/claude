"""
合併閘門的匯入掃描收斂（3.5.0-W1-005）

- 三處匯入掃描（lib 匯入者、hooks／scripts 消費者、跨 skill 匯入者）共用 scan_sources
- 單次閘門內以快照路徑為鍵快取掃描結果，每個 .py 只讀一次
- 名稱唯一的單檔模組被其他 skill 匯入時加選；重名者不加選
"""

import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / ".claude"))

import merge_gate as mg  # noqa: E402
import worktree_manager as wm  # noqa: E402
import merge_cas as mc  # noqa: E402


def _touch(root, rel, text=""):
    f = Path(root) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


@pytest.fixture
def snap(tmp_path):
    r = tmp_path / "snap"
    _touch(r, ".claude/skills/lone/tests/test_a.py")
    _touch(r, ".claude/skills/lone/lone_mod.py", "x = 1\n")
    _touch(r, ".claude/skills/user/tests/test_u.py", "import os\n")
    _touch(r, ".claude/skills/libuser/tests/test_l.py", "from lib import y\n")
    _touch(r, ".claude/hooks/h.py", "import os\n")
    _touch(r, ".claude/scripts/s.py", "import os\n")
    return str(r)


def _count_scans(monkeypatch):
    calls = []
    real = mg.scan_sources

    def counting(root):
        calls.append(root)
        return real(root)

    monkeypatch.setattr(mg, "scan_sources", counting)
    return calls


def _count_reads(monkeypatch):
    reads = Counter()
    real = mg._read_text

    def counting(path):
        reads[str(path)] += 1
        return real(path)

    monkeypatch.setattr(mg, "_read_text", counting)
    return reads


class TestSharedScan:
    def test_three_scans_go_through_scan_sources(self, snap, monkeypatch):
        """三處掃描各自觸發一次 scan_sources（未在快取範圍內時），不另走 os.walk。"""
        calls = _count_scans(monkeypatch)
        assert mg._skills_importing_lib(snap) == ["libuser"]
        assert len(calls) == 1
        mg._consumer_suites(snap, {"lone"})
        assert len(calls) == 2
        mg.cross_skill_importers([".claude/skills/lone/lone_mod.py"], snap)
        assert len(calls) == 3

    def test_scan_sources_result_drives_all_three(self, snap, monkeypatch):
        """E2：scan_sources 回報的文字是三處掃描唯一的資料來源（換掉它，三處結果都跟著變）。"""
        fake = {
            ".claude/skills/user/tests/test_u.py": "from lib import z\nimport lone_mod\n",
            ".claude/hooks/h.py": "import lone_mod\n",
        }
        monkeypatch.setattr(mg, "scan_sources", lambda root: (sorted(fake), dict(fake)))
        assert mg._skills_importing_lib(snap) == ["user"]
        assert mg._consumer_suites(snap, {"lone"}) == {mg.SUITE_HOOKS}
        assert mg.cross_skill_importers([".claude/skills/lone/lone_mod.py"], snap) == {"skill:user": ["lone_mod"]}


class TestCache:
    def test_e1_cache_scope_reads_each_file_once(self, snap, monkeypatch):
        """E1 對照：同兩次選擇，快取範圍外每檔讀兩次，範圍內每檔只讀一次。"""
        change = [".claude/lib/x.py", ".claude/skills/lone/lone_mod.py"]
        reads = _count_reads(monkeypatch)
        mg.select_suites(change, snap)
        mg.select_suites(change, snap)
        assert reads and max(reads.values()) == 2
        reads.clear()
        with mg.source_scan_cache():
            mg.select_suites(change, snap)
            mg.select_suites(change, snap)
            mg.cross_skill_importers(change, snap)
        assert reads and max(reads.values()) == 1

    def test_cache_keyed_by_root(self, snap, tmp_path, monkeypatch):
        other = tmp_path / "other"
        _touch(other, ".claude/skills/libuser/tests/test_l.py", "import os\n")
        calls = _count_scans(monkeypatch)
        with mg.source_scan_cache():
            assert mg._skills_importing_lib(snap) == ["libuser"]
            assert mg._skills_importing_lib(str(other)) == []
            assert mg._skills_importing_lib(snap) == ["libuser"]
        assert len(calls) == 2

    def test_cache_cleared_after_scope(self, snap, monkeypatch):
        with mg.source_scan_cache():
            assert mg._skills_importing_lib(snap) == ["libuser"]
        _touch(snap, ".claude/skills/user/tests/test_u.py", "from lib import y\n")
        assert mg._skills_importing_lib(snap) == ["libuser", "user"]


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def commit_file(repo, name, text, msg):
    _touch(repo, name, text)
    git(repo, "add", name)
    git(repo, "commit", "-m", msg)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "_sleep", lambda _s: None)
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    commit_file(r, ".claude/skills/foo/tests/test_a.py", "", "foo tests")
    commit_file(r, ".claude/skills/foo/foo_system/__init__.py", "", "foo pkg")
    commit_file(r, ".claude/skills/bar/tests/test_b.py", "from foo_system import x\n", "bar importer")
    commit_file(r, ".claude/hooks/h.py", "import os\n", "hook")
    git(r, "checkout", "-q", "-b", "feat")
    commit_file(r, ".claude/skills/foo/foo_system/x.py", "x = 1\n", "foo change")
    git(r, "checkout", "-q", "main")
    slots = tmp_path / "slots"
    slots.mkdir(mode=0o700)
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(slots))
    return r


def test_gate_reads_each_snapshot_py_once(repo, monkeypatch):
    """單次閘門（含 _reusable 對每套件的選擇與跨 skill 理由列印）內，快照每個 .py 只讀一次。"""
    reads = _count_reads(monkeypatch)
    gate = mg.MergeGate(str(repo), lambda argv, cwd: (0, "ok"))
    base = git(repo, "rev-parse", "main")
    gate.verified_suites = {"skill:foo": base, "skill:bar": base, mg.SUITE_HOOKS: base}  # 逼 _reusable 逐套件選擇
    out = wm.merge_branch_cas("feat", repo=str(repo), pre_merge_check=gate)
    assert out.ok
    snap_reads = {p: n for p, n in reads.items() if mg.SNAPSHOT_PREFIX in p}
    assert snap_reads and max(snap_reads.values()) == 1, snap_reads


class TestSingleFileModule:
    def test_e1_unique_single_module_adds_importer(self, snap):
        """E1 對照：同一改動（skill 根的單檔），他 skill 有無匯入，選出的套件不同。"""
        change = [".claude/skills/lone/lone_mod.py"]
        assert mg.select_suites(change, snap) == ["skill:lone"]
        _touch(snap, ".claude/skills/user/tests/test_u.py", "import sys\nsys.path.insert(0, 'x')\nimport lone_mod\n")
        assert mg.select_suites(change, snap) == ["skill:lone", "skill:user"]
        assert mg.cross_skill_importers(change, snap) == {"skill:user": ["lone_mod"]}

    def test_e1_duplicate_single_module_not_added(self, snap):
        """E1 對照：同一匯入，模組名在另一 skill 重名時不加選。"""
        change = [".claude/skills/lone/lone_mod.py"]
        _touch(snap, ".claude/skills/user/tests/test_u.py", "from lone_mod import x\n")
        assert "skill:user" in mg.select_suites(change, snap)
        _touch(snap, ".claude/skills/libuser/scripts/lone_mod.py", "x = 2\n")
        assert mg.select_suites(change, snap) == ["skill:lone"]
        assert mg.cross_skill_importers(change, snap) == {}

    def test_single_module_under_scripts_counts(self, snap):
        _touch(snap, ".claude/skills/lone/scripts/lone_gate.py", "y = 1\n")
        _touch(snap, ".claude/skills/user/tests/test_u.py", "from lone_gate import y\n")
        assert mg.select_suites([".claude/skills/lone/scripts/lone_gate.py"], snap) == ["skill:lone", "skill:user"]

    def test_deleted_single_module_still_adds_importer(self, snap):
        """E2：單檔被刪除後快照已無該檔，匯入它的 skill 仍須加選。"""
        _touch(snap, ".claude/skills/user/tests/test_u.py", "import gone_mod\n")
        assert "skill:user" in mg.select_suites([".claude/skills/lone/gone_mod.py"], snap)

    def test_test_files_and_nested_files_not_treated_as_modules(self, snap):
        _touch(snap, ".claude/skills/user/tests/test_u.py", "import test_a\nimport helper\n")
        assert mg.select_suites([".claude/skills/lone/tests/test_a.py"], snap) == ["skill:lone"]
        assert mg.select_suites([".claude/skills/lone/references/helper.py"], snap) == ["skill:lone"]


@pytest.fixture
def lib_snap(tmp_path):
    """兩個 skill 各匯入一個 lib 模組；lib/c.py 匯入 b，沒有其他 lib 檔提到 a。"""
    r = tmp_path / "lib_snap"
    _touch(r, ".claude/skills/jia/tests/test_j.py", "from lib.a import x\n")
    _touch(r, ".claude/skills/yi/tests/test_y.py", "from lib.b import y\n")
    _touch(r, ".claude/lib/__init__.py")
    _touch(r, ".claude/lib/a.py", "x = 1\n")
    _touch(r, ".claude/lib/b.py", "y = 1\n")
    _touch(r, ".claude/lib/c.py", "from lib.b import y\n")
    _touch(r, ".claude/lib/tests/test_a.py", "from lib.a import x\n")
    return str(r)


def _skill_suites(paths, root, narrow_lib=True):
    return [s for s in mg.select_suites(paths, root, narrow_lib=narrow_lib) if s.startswith(mg.SUITE_SKILL_PREFIX)]


class TestLibModuleNarrowing:
    """lib 改動只加選提到被改模組的 skill；判斷不了影響範圍時全選。"""

    BOTH = ["skill:jia", "skill:yi"]

    def test_lib_change_selects_only_importing_skills(self, lib_snap):
        assert _skill_suites([".claude/lib/a.py"], lib_snap) == ["skill:jia"]

    def test_narrowing_is_opt_in(self, lib_snap):
        """E1 對照：同一改動，未開啟收窄時全選（新呼叫端忘了指定時只會多跑）。"""
        assert _skill_suites([".claude/lib/a.py"], lib_snap, narrow_lib=False) == self.BOTH
        default = mg.select_suites([".claude/lib/a.py"], lib_snap)
        assert set(self.BOTH) <= set(default)

    def test_lib_module_imported_by_other_lib_selects_all(self, lib_snap):
        """正向對照：b 被 c 匯入，受影響者可能只匯入 c，故全選。"""
        assert _skill_suites([".claude/lib/b.py"], lib_snap) == self.BOTH

    def test_importer_named_like_test_outside_tests_dir_counts(self, lib_snap):
        """lib 根目錄下 test_ 開頭的產品模組（如 test_command_parse.py）匯入 a，不得當測試檔略過。"""
        _touch(lib_snap, ".claude/lib/test_parse.py", "from lib.a import x\n")
        assert _skill_suites([".claude/lib/a.py"], lib_snap) == self.BOTH

    def test_load_claude_lib_string_counts_as_import(self, lib_snap):
        _touch(lib_snap, ".claude/skills/yi/mod.py", 'from lib.z import w\nm = load_claude_lib("a")\n')
        assert _skill_suites([".claude/lib/a.py"], lib_snap) == self.BOTH

    @pytest.mark.parametrize("path", [".claude/lib/tests/test_a.py", ".claude/lib/__init__.py",
                                      ".claude/lib/parsers/a.py", ".claude/lib/README.md"])
    def test_non_module_lib_path_selects_all(self, lib_snap, path):
        assert _skill_suites([path], lib_snap) == self.BOTH

    def test_any_undecidable_path_selects_all(self, lib_snap):
        """多個路徑中有一個判斷不了就整體全選；都可判斷時取聯集。"""
        assert _skill_suites([".claude/lib/a.py", ".claude/lib/__init__.py"], lib_snap) == self.BOTH
        _touch(lib_snap, ".claude/lib/c.py", "z = 1\n")  # b 不再被其他 lib 匯入
        assert _skill_suites([".claude/lib/b.py"], lib_snap) == ["skill:yi"]
        assert _skill_suites([".claude/lib/a.py", ".claude/lib/b.py"], lib_snap) == self.BOTH

    def test_deleted_lib_module_selects_all(self, lib_snap):
        """快照已無該檔，匯入者無從往上追，全選。"""
        (Path(lib_snap) / ".claude/lib/a.py").unlink()
        assert _skill_suites([".claude/lib/a.py"], lib_snap) == self.BOTH


class TestLibIndirectConsumers:
    """skill 沒提到被改模組，但用到匯入它的檔：以匯入者的檔名辨識。"""

    A = [".claude/lib/a.py"]

    def _yi_loads(self, root, text):
        _touch(root, ".claude/skills/yi/mod.py", text)

    def test_skill_loading_importing_hook_by_filename_is_selected(self, lib_snap):
        """正向對照：hook 匯入 a，乙的程式以檔名載入該 hook；沒有 hook 匯入 a 時不選乙。"""
        self._yi_loads(lib_snap, 'load(HOOKS / "claim-audit-hook.py")\n')
        assert _skill_suites(self.A, lib_snap) == ["skill:jia"]
        _touch(lib_snap, ".claude/hooks/claim-audit-hook.py", "from lib.a import x\n")
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH

    def test_hook_loaded_by_stem_only_is_selected(self, lib_snap):
        """連字號檔名只寫主檔名（不帶 .py）的載入寫法同樣算提到。"""
        _touch(lib_snap, ".claude/hooks/claim-audit-hook.py", "from lib.a import x\n")
        self._yi_loads(lib_snap, 'load_hook("claim-audit-hook")\n')
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH

    def test_skill_importing_an_importer_is_selected(self, lib_snap):
        """乙只匯入中介模組，文字裡沒有模組名也沒有檔名。"""
        _touch(lib_snap, ".claude/scripts/m_one.py", "from lib.a import x\n")
        self._yi_loads(lib_snap, "import m_one\n")
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH

    @pytest.mark.parametrize("unreadable", [".claude/lib/c.py", ".claude/hooks/claim-audit-hook.py"])
    def test_unread_file_selects_all(self, lib_snap, monkeypatch, capsys, unreadable):
        """掃描時有檔讀不到：無從判斷它是否為中介，全選並警告；空檔不算讀不到。"""
        _touch(lib_snap, ".claude/hooks/claim-audit-hook.py", "z = 1\n")
        _touch(lib_snap, ".claude/hooks/empty.py", "")
        assert _skill_suites(self.A, lib_snap) == ["skill:jia"]
        real = mg._read_text
        monkeypatch.setattr(mg, "_read_text", lambda p: "" if str(p).endswith(unreadable) else real(p))
        capsys.readouterr()
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH
        assert unreadable in capsys.readouterr().err

    def test_importers_are_followed_until_exhausted(self, lib_snap):
        """載入的是匯入鏈第三層的檔，仍選中。"""
        _touch(lib_snap, ".claude/scripts/m_one.py", "from lib.a import x\n")
        _touch(lib_snap, ".claude/scripts/m_two.py", "import m_one\n")
        _touch(lib_snap, ".claude/scripts/m_three.py", "import m_two\n")
        self._yi_loads(lib_snap, 'run("m_three.py")\n')
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH

    def test_string_loaded_importer_is_followed(self, lib_snap):
        """匯入者以 load_claude_lib("a") 載入 a，匯入圖上沒有這條邊，仍須往上追。"""
        _touch(lib_snap, ".claude/scripts/m_one.py", 'a = load_claude_lib("a")\n')
        self._yi_loads(lib_snap, 'run("m_one.py")\n')
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH

    @pytest.mark.parametrize("text", [
        "from lib import (\n    z,\n    a,  # 說明\n)\n",
        "from lib import (z,\n                 a as m)\n",
        'import importlib\nm = importlib.import_module("lib.a")\n',
    ], ids=["paren-comment", "paren-alias", "import-module"])
    def test_import_spellings_of_importer_are_followed(self, lib_snap, text):
        """匯入者用多行括號或 import_module 載入 a，仍須往上追。"""
        _touch(lib_snap, ".claude/hooks/claim-audit-hook.py", text)
        self._yi_loads(lib_snap, 'load(HOOKS / "claim-audit-hook.py")\n')
        assert _skill_suites(self.A, lib_snap) == TestLibModuleNarrowing.BOTH

    def test_same_named_conftest_does_not_spread(self, lib_snap):
        """各套件的 conftest.py 同名，不得經它把影響傳給無關 skill。"""
        _touch(lib_snap, ".claude/skills/jia/tests/conftest.py", "from lib.a import x\n")
        _touch(lib_snap, ".claude/skills/yi/tests/conftest.py", "z = 1\n")
        _touch(lib_snap, ".claude/skills/yi/tests/test_c.py", "from conftest import z\n")
        assert _skill_suites(self.A, lib_snap) == ["skill:jia"]


@pytest.mark.parametrize("module, suite", [("ticket_claim_verifier", "skill:ticket"),
                                           ("state_write_ledger", "skill:ticket")])
def test_real_tree_indirect_ticket_dependency_is_selected(module, suite):
    """真實目錄的正向對照：ticket 只經 hook 或他 skill 的程式用到這兩個模組。"""
    assert suite in mg.select_suites([f".claude/lib/{module}.py"], str(ROOT), narrow_lib=True)
