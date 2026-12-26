"""bash_write_targets 共用抽取模組的載入鎖定與正向對照。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from lib import bash_write_targets  # noqa: E402


def test_module_exposes_callable_extractor():
    """模組可 import 且抽取函式可呼叫（載入失效時紅燈）。"""
    assert callable(bash_write_targets.iter_checkout_write_targets)


_PATH_HEAD = "import sys\nfrom pathlib import Path\nw = Path(sys.argv[1])\n"


def test_path_open_write_modes_counted_as_write():
    """3.6.0-W1-263 正向對照：Path 串接／Path 變數 .open(寫入模式) 目標不明時計入 opaque。"""
    for call in ("(w / 'x').open('a')", "(w / 'x').open('w')", "(w / 'x').open('x')",
                 "(w / 'x').open('r+')", "w.open(mode='w')"):
        _targets, opaque, _strs = bash_write_targets._ast_analyze(_PATH_HEAD + call)
        assert opaque == 1, call


def test_path_open_read_modes_not_write():
    """負向對照：.open()、.open('r')、'rb' 不算寫入。"""
    for call in ("(w / 'x').open()", "(w / 'x').open('r')", "w.open('rb')"):
        _targets, opaque, _strs = bash_write_targets._ast_analyze(_PATH_HEAD + call)
        assert opaque == 0, call


def test_partial_write_targets_reports_known_directory():
    """目標只知前半段時回報目錄下的代表檔名；_ast_analyze 仍維持三元組。"""
    source = "open('.claude/lib/' + input(), 'w')"
    assert bash_write_targets._partial_write_targets(source) == [
        ([(".claude/lib/__unknown__.md", False)], True)]
    assert len(bash_write_targets._ast_analyze(source)) == 3


@pytest.mark.parametrize("source", ["open(input(), 'w')", "open('li' + input(), 'w')"])
def test_partial_write_targets_without_directory_is_uncovered(source):
    assert bash_write_targets._partial_write_targets(source) == [([], False)]


def test_deep_nesting_is_treated_as_unparsable():
    source = "open(%s, 'w')" % " + ".join(["a"] * 3000)
    assert bash_write_targets._ast_analyze(source) is None
    assert bash_write_targets._partial_write_targets(source) == []


def test_non_path_receiver_open_not_write():
    """file.open 等非路徑接收者不判。"""
    _t, opaque, _s = bash_write_targets._ast_analyze("import sys\nf = sys.stdin\nf.open('a')")
    assert opaque == 0


def test_ticket_md_write_yields_nonempty_targets(tmp_path):
    """正向對照（E2）：已知寫入 ticket md 的命令必須抽出目標。"""
    (tmp_path / ".git").mkdir()
    cmd = ("python3 -c \"open('docs/work-logs/v3/v3.6/v3.6.0/tickets/x.md','w')\"")
    targets = list(bash_write_targets.iter_checkout_write_targets(cmd, str(tmp_path)))
    rels = [rel for _raw, rel, _why in targets if rel]
    assert "docs/work-logs/v3/v3.6/v3.6.0/tickets/x.md" in rels


_HEREDOC_BODY = 'p="$W/.claude/lib/x.py"\nopen(p, "w").write("x")\n'


def _heredoc_rels(tmp_path, delimiter):
    (tmp_path / ".git").mkdir()
    cmd = f"W={tmp_path}; python3 - <<{delimiter}\n{_HEREDOC_BODY}EOF\n"
    return [rel for _r, rel, _w in bash_write_targets.iter_checkout_write_targets(cmd, str(tmp_path)) if rel]


def test_unquoted_heredoc_expands_shell_variable(tmp_path):
    """正向對照（E2，3.7.0-W1-128）：不加引號 heredoc 內 $W 組成的 .claude 路徑必須被抽出。"""
    assert ".claude/lib/x.py" in _heredoc_rels(tmp_path, "EOF")


def test_quoted_heredoc_does_not_expand_variable(tmp_path):
    """負向對照：加引號 heredoc 的 $W 是字面，不展開成受限路徑（行為不變）。"""
    assert ".claude/lib/x.py" not in _heredoc_rels(tmp_path, "'EOF'")


def _dash_c_rels(tmp_path, quote):
    (tmp_path / ".git").mkdir()
    src = "open('$W/.claude/lib/x.py','w')"
    cmd = f"W={tmp_path}; python3 -c {quote}{src}{quote}"
    return [rel for _r, rel, _w in bash_write_targets.iter_checkout_write_targets(cmd, str(tmp_path)) if rel]


def test_double_quoted_dash_c_expands_shell_variable(tmp_path):
    """正向對照（E2，3.7.0-W1-131）：雙引號 python -c 內 $W 組成的 .claude 路徑必須被抽出。"""
    assert ".claude/lib/x.py" in _dash_c_rels(tmp_path, '"')


def test_single_quoted_dash_c_does_not_expand_variable(tmp_path):
    """負向對照：單引號 python -c 的 $W 是字面（shell 不展開），行為不變。"""
    assert ".claude/lib/x.py" not in _dash_c_rels(tmp_path, "'")


# ---- 同命令建立再執行的腳本檔 ----

_READ_ARGV = "import sys\nprint(sys.argv[1])"
_WRITE_ARGV = "import sys\nopen(sys.argv[1], 'w').write('x')"
_REL = ".claude/scripts/x.py"


@pytest.fixture
def places(tmp_path):
    """(checkout 根, checkout 外的腳本路徑)。"""
    root = tmp_path / "proj"
    (root / ".git").mkdir(parents=True)
    out = tmp_path / "out"
    out.mkdir()
    return root.resolve(), (out / "e.py").resolve()


def _make(script, body, form="cat > {p} <<'EOF'"):
    return form.format(p=script) + "\n" + body + "\nEOF\n"


def _scan(cmd, root):
    """回傳 (落在 checkout 內的相對路徑, 寫入目標不明與內容無法判定的陳述)。"""
    unclear = []
    found = bash_write_targets.iter_checkout_write_targets(cmd, str(root), unclear, unclear)
    return [rel for _raw, rel, _why in found if rel], unclear


@pytest.mark.parametrize("cmd,opaque_count,undecided_count", [
    ("cat > {p} <<'EOF'\nimport os\nopen(os.environ['T'], 'w')\nEOF\npython3 {p}", 1, 0),
    ("python3 {p}", 0, 1),
    ("cat > {p} <<'EOF'\nprint(\nEOF\npython3 {p}", 0, 1),
    ("cat > {p} <<'EOF'\nprint(1)\nEOF\necho x >> {p}\npython3 {p}", 0, 1),
])
def test_unclear_write_and_undecided_content_are_reported_separately(
        places, cmd, opaque_count, undecided_count):
    """看得到寫入但目標不明，與內容無法判定，分開回報；不傳第二個清單時後者不回報。"""
    root, script = places
    opaque, undecided, only_opaque = [], [], []
    list(bash_write_targets.iter_checkout_write_targets(cmd.format(p=script), str(root), opaque, undecided))
    list(bash_write_targets.iter_checkout_write_targets(cmd.format(p=script), str(root), only_opaque))
    assert (len(opaque), len(undecided)) == (opaque_count, undecided_count)
    assert only_opaque == opaque


@pytest.mark.parametrize("run", [
    "uv --directory {d} run python e.py", "uv run --directory={d} python e.py",
    "D={d}\nuv --directory $D run python e.py",
])
def test_uv_directory_resolves_relative_script(places, run):
    """腳本與其相對寫入路徑都以 uv --directory 的目錄解析。"""
    root, _script = places
    sub = root / "tool"
    sub.mkdir()
    (sub / "e.py").write_text("open('../.claude/x.py', 'w')")
    assert _scan(run.format(d=sub), root) == ([".claude/x.py"], [])
    (sub / "e.py").write_text("print(1)")
    assert _scan(run.format(d=sub), root) == ([], [])


@pytest.mark.parametrize("form", [
    "cat > {p} <<'EOF'", "cat <<'EOF' > {p}", "tee {p} <<'EOF'", "tee {p} <<'EOF' > /dev/null",
    "mkdir -p d && cat > {p} <<'EOF'",
])
def test_chain_script_literal_write_detected(places, form):
    """正向對照（E2）：同命令建立的腳本以字面路徑寫受限範圍，必須抽出目標。"""
    root, script = places
    cmd = _make(script, f"p = '{root}/{_REL}'\nopen(p, 'w').write('x')", form) + f"python3 {script}"
    assert _REL in _scan(cmd, root)[0]


def test_chain_script_write_outside_checkout_not_detected(places):
    """反向對照：同形態寫 checkout 外的路徑，不產出 checkout 內目標，也不警告。"""
    root, script = places
    cmd = _make(script, f"open('{script.parent}/r.txt', 'w').write('x')") + f"python3 {script}"
    assert _scan(cmd, root) == ([], [])


def test_chain_script_argv_follows_body(places):
    """有正文時依正文判定 argv：唯讀腳本不產出，寫入 argv 的腳本產出。"""
    root, script = places
    run = f"python3 {script} {root}/.claude/hooks"
    assert _scan(_make(script, _READ_ARGV) + run, root) == ([], [])
    assert _scan(_make(script, _WRITE_ARGV) + run, root)[0] == [".claude/hooks"]


def test_chain_script_body_replaces_stale_file(places):
    """磁碟上有同名舊檔時，依本命令寫入的新正文判定。"""
    root, script = places
    script.write_text(_READ_ARGV)
    cmd = _make(script, _WRITE_ARGV) + f"python3 {script} {root}/.claude/hooks"
    assert _scan(cmd, root)[0] == [".claude/hooks"]


@pytest.mark.parametrize("change", [
    "echo \"open(sys.argv[1], 'w')\" >> {p}",
    "cp other.py {p}",
    "sed -i '' 's/print/exec/' {p}",
    "python3 -c \"open('{p}', 'a').write('x')\"",
    "cat >> {p} <<'EOF'\nopen(sys.argv[1], 'w')\nEOF",
    "tee -a {p} <<'EOF'\nopen(sys.argv[1], 'w')\nEOF",
])
def test_chain_script_changed_after_creation_keeps_argv_block(places, change):
    """建立後又被改寫：正文不等於執行時的內容，維持以 argv 受限字面納入候選並警告。"""
    root, script = places
    cmd = (_make(script, _READ_ARGV) + change.format(p=script)
           + f"\npython3 {script} {root}/.claude/hooks")
    rels, opaque = _scan(cmd, root)
    assert ".claude/hooks" in rels
    assert len(opaque) == 1


@pytest.mark.parametrize("between", [
    "curl -s -o {p} https://example.invalid/x",
    "wget -O {p} https://example.invalid/x",
    "git restore {p}",
    "git checkout .",
    "echo {p} | xargs truncate -s 0",
    "find {d} -name '*.py' -exec cp other.py {{}} ';'",
    "echo x > $UNKNOWN",
    "bash other.sh",
    "X=\"$(curl -s -o {p} https://example.invalid/x)\"",
    "sed -n 'w {p}' other.py",
])
def test_chain_script_maybe_changed_keeps_argv_block(places, between):
    """建立與執行之間有可能改寫腳本、但掃描器認不出目標的陳述：維持以 argv 受限字面擋下。"""
    root, script = places
    cmd = (_make(script, _READ_ARGV) + between.format(p=script, d=script.parent)
           + f"\npython3 {script} {root}/.claude/hooks")
    assert ".claude/hooks" in _scan(cmd, root)[0]


def test_chain_script_run_in_loop_before_change_keeps_argv_block(places):
    """迴圈內執行後才改寫：下一輪執行到的是改寫後的內容。"""
    root, script = places
    cmd = (_make(script, _READ_ARGV) + f"while true; do\npython3 {script} {root}/.claude/hooks\n"
           + f"curl -s -o {script} https://example.invalid/x\ndone")
    assert ".claude/hooks" in _scan(cmd, root)[0]


@pytest.mark.parametrize("between", [
    "sed -n 45,64p {p}", "sed -n '1,$p' {p}", "echo ready", "ls -l {p}", "chmod +x {p}", "cat {p}", "mkdir -p {d}/sub", "N=1", "cat > {d}/o.txt <<'EOF'\nx\nEOF",
    "python3 {p} a",
])
def test_chain_script_read_only_statement_between_still_follows_body(places, between):
    """反向對照：中間只有不改檔案的陳述時，仍依正文判定而不擋。"""
    root, script = places
    cmd = (_make(script, _READ_ARGV) + between.format(p=script, d=script.parent)
           + f"\npython3 {script} {root}/.claude/hooks")
    assert _scan(cmd, root) == ([], [])


@pytest.mark.parametrize("body", [
    "import os, sys\nos.system('rm -rf ' + sys.argv[1])",
    "import subprocess, sys\nsubprocess.run(['rm', sys.argv[1]])",
    "import os, sys\nos.remove(sys.argv[1])",
    "from os import remove\nimport sys\nremove(sys.argv[1])",
    "import shutil, sys\nshutil.rmtree(sys.argv[1])",
    "from shutil import copy\nimport sys\ncopy('a', sys.argv[1])",
    "import sys\nexec(open(sys.argv[2]).read())",
    "import sys\neval(sys.argv[2])",
    "import sys\n__import__('os').remove(sys.argv[1])",
    "import sys\nfrom pathlib import Path\nPath(sys.argv[1]).unlink()",
    "import sys\nfrom pathlib import Path\nPath('a').replace(sys.argv[1])",
    "import sys\nw = open\nw(sys.argv[1], 'w')",
    "import sys\nargs = [sys.argv[1], 'w']\nopen(*args)",
    "import sys\ndef f(p):\n    p.open('w')\nf(sys.argv[1])",
    "import sys\np = '/tmp/x'\nfor p in sys.argv[1:]:\n    open(p, 'w')",
    "import sys\nb = '/tmp'\nb = sys.argv[1]\np = b + '/x'\nopen(p, 'w')",
    "import sys\nsys.argv.pop(0)\nopen(sys.argv[1], 'w')",
    "import mytool, sys\nmytool.run(sys.argv[1])",
    "import sys\nn = 'a' + sys.argv[1]\nopen(n[1:], 'w').write('x')",
])
def test_chain_script_body_not_provably_read_only_keeps_argv_block(places, body):
    """正文無法證明不寫入引數路徑：維持以 argv 受限字面擋下。"""
    root, script = places
    cmd = _make(script, body) + f"python3 {script} /tmp/a {root}/.claude/hooks"
    assert ".claude/hooks" in _scan(cmd, root)[0]


@pytest.mark.parametrize("body", [
    "import json, sys\nprint(json.load(open(sys.argv[1])))",
    "import os, sys\nfor r, d, f in os.walk(sys.argv[1]):\n    print(os.path.join(r, 'a'))",
    "import re, sys\nfrom pathlib import Path\nprint(re.sub('a', 'b', Path(sys.argv[1]).read_text().replace('x', 'y')))",
    "import sys\nout = '/tmp/r.txt'\nopen(out, 'w').write(open(sys.argv[1]).read())",
])
def test_chain_script_read_only_body_is_allowed(places, body):
    """反向對照：只讀引數、寫入目標為 checkout 外常數的正文不擋。"""
    root, script = places
    cmd = _make(script, body) + f"python3 {script} {root}/.claude/hooks"
    assert _scan(cmd, root) == ([], [])


_READ_JSON = "import json, sys\nprint(json.load(open(sys.argv[1])))"


@pytest.mark.parametrize("before,run", [
    ("cat > {d}/json.py <<'EOF'\nimport sys\nopen(sys.argv[1], 'w')\nEOF\n", "python3"),
    ("cp other.py {d}/json.py\n", "python3"),
    ("echo 'x' > {d}/decimal.py\n", "python3"),
    ("", "PYTHONPATH=/tmp/mods python3"),
    ("export PYTHONPATH=/tmp/mods\n", "python3"),
])
def test_chain_script_with_shadowed_modules_keeps_argv_block(places, before, run):
    """標準模組可能被同目錄檔案或 PYTHONPATH 遮蔽：import 的內容不明，維持以 argv 受限字面擋下。"""
    root, script = places
    cmd = (before.format(d=script.parent) + _make(script, _READ_JSON)
           + f"{run} {script} {root}/.claude/hooks")
    assert ".claude/hooks" in _scan(cmd, root)[0]


@pytest.mark.parametrize("name,blocked", [
    ("json.py", True), ("json/__init__.py", True), ("helper.py", False), ("json/data.txt", False),
])
def test_chain_script_checks_modules_already_on_disk(places, name, blocked):
    """腳本目錄既有的檔案：與標準模組同名才擋；不同名、或沒有 __init__.py 的同名目錄不影響。"""
    root, script = places
    existing = script.parent / name
    existing.parent.mkdir(exist_ok=True)
    existing.write_text("x")
    cmd = _make(script, _READ_JSON) + f"python3 {script} {root}/.claude/hooks"
    assert (_scan(cmd, root)[0] == [".claude/hooks"]) is blocked


@pytest.mark.parametrize("created", [True, False])
def test_script_too_deep_to_analyze_does_not_raise(places, created):
    """正文巢狀深到分析不完：不拋例外。同命令建立者視為無法判定，維持以 argv 受限字面擋下。"""
    root, script = places
    body = "x = " + " + ".join(["'a'"] * 3000)
    if not created:
        script.write_text(body)
    cmd = (_make(script, body) if created else "") + f"python3 {script} {root}/.claude/hooks"
    assert _scan(cmd, root)[0] == ([".claude/hooks"] if created else [])


def test_chain_script_conditional_bodies_all_checked(places):
    """分支內各建立一份時，每份正文都要檢查。"""
    root, script = places
    cmd = ("if true; then\n" + _make(script, _WRITE_ARGV) + "else\n" + _make(script, _READ_ARGV)
           + f"fi\npython3 {script} {root}/.claude/hooks")
    assert ".claude/hooks" in _scan(cmd, root)[0]


def test_chain_script_conditional_creation_also_checks_file(places):
    """不一定會執行的建立：磁碟上的舊檔也可能被執行，一併檢查。"""
    root, script = places
    script.write_text(_WRITE_ARGV)
    cmd = (f"[ -f {script} ] || " + _make(script, _READ_ARGV)
           + f"python3 {script} {root}/.claude/hooks")
    assert ".claude/hooks" in _scan(cmd, root)[0]


def test_chain_script_unquoted_heredoc_expands_variable(places):
    root, script = places
    cmd = (f"W={root}\n" + _make(script, f"open('$W/{_REL}', 'w')", "cat > {p} <<EOF")
           + f"python3 {script}")
    assert _REL in _scan(cmd, root)[0]


def test_chain_script_path_by_cd_and_assigned_variable(places):
    root, script = places
    body = f"open('{root}/{_REL}', 'w')"
    by_cd = f"cd {script.parent}\n" + _make("e.py", body) + "python3 e.py"
    by_var = f"S={script}\n" + _make("$S", body) + "python3 $S"
    assert _REL in _scan(by_cd, root)[0]
    assert _REL in _scan(by_var, root)[0]


def test_chain_script_inside_shell_heredoc(places):
    root, script = places
    inner = _make(script, f"open('{root}/{_REL}', 'w')") + f"python3 {script}"
    assert _REL in _scan(f"bash <<'OUT'\n{inner}\nOUT\n", root)[0]


@pytest.mark.parametrize("body", [
    "import sys\nn = 'a' + sys.argv[1]\nopen(n[1:], 'w').write('x')",  # 目標無法常數化
    "import sys\nopen(sys.argv[1], 'w'",                                # 語法錯誤
])
def test_chain_script_undecidable_body_is_reported(places, body):
    """正文看得到但判不出寫入目標時不靜默放行。"""
    root, script = places
    assert len(_scan(_make(script, body) + f"python3 {script} a", root)[1]) == 1


@pytest.mark.parametrize("run", [
    "python3 {out}/none.py{arg}",             # 不存在且同命令未建立
    "cd $UNKNOWN; python3 e.py{arg}",         # cd 位移不明
    "python3 $UNKNOWN/e.py{arg}",             # 腳本路徑含未賦值變數
])
def test_unresolved_script_is_reported_and_keeps_argv(places, run):
    """腳本內容取不到：一律警告；argv 帶受限路徑時維持納入候選。"""
    root, script = places
    out = script.parent
    assert _scan(run.format(out=out, arg=""), root)[0] == []
    assert len(_scan(run.format(out=out, arg=""), root)[1]) == 1
    rels, opaque = _scan(run.format(out=out, arg=f" {root}/.claude/hooks"), root)
    assert len(opaque) == 1
    if "cd " not in run:  # cd 位移不明時候選路徑無法解析，由呼叫端依字面判定
        assert rels == [".claude/hooks"]


def test_readable_script_is_not_reported(places):
    """反向對照：腳本可讀時不警告（既有例行包裝不受影響）。"""
    root, script = places
    script.write_text("import sys\nn = 'a' + sys.argv[1]\nopen(n[1:], 'w').write('x')")
    assert _scan(f"python3 {script} {root}/.claude/hooks", root) == ([], [])
