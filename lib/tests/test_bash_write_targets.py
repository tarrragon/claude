"""bash_write_targets 共用抽取模組的載入鎖定與正向對照。"""

import sys
from pathlib import Path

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
