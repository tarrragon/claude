"""送閘預檢：分支改動檔與票 where.files 比對，漏列時提示（3.9.0-W1-041）。"""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import worktree_manager as wm  # noqa: E402

TID = "3.9.0-W1-041"
TICKET_MD = f"docs/work-logs/v3/v3.9/v3.9.0/tickets/{TID}.md"

TICKET_TEXT = """---
id: 3.9.0-W1-041
status: in_progress
where:
  layer: 待定義
  files:
  - src/a.py::write
  - docs/spec/
  - "src/b.py::read"
why: x
---
body
"""


def patch_inputs(monkeypatch, text, changed):
    monkeypatch.setattr(wm, "_query_ticket_raw", lambda _tid: text)
    monkeypatch.setattr(wm, "_branch_changed_files", lambda _branch: changed)


def test_parse_where_files_keeps_raw_suffix_strips_quotes():
    assert wm._parse_frontmatter_where_files(TICKET_TEXT) == [
        "src/a.py::write", "docs/spec/", "src/b.py::read"]


def test_set_where_command_single_comma_arg_keeps_suffix_and_appends(monkeypatch, capsys):
    patch_inputs(monkeypatch, TICKET_TEXT, ["src/c.py", "tests/t.py"])
    wm._merge_hint_missing_where_files(TID, "feat/x")
    out = capsys.readouterr().out
    cmd = [ln for ln in out.splitlines() if "set-where" in ln][0].strip()
    import shlex
    argv = shlex.split(cmd)
    assert argv.count("--files") == 1
    assert argv[argv.index("--files") + 1:] == [
        "src/a.py::write,docs/spec/,src/b.py::read,src/c.py,tests/t.py"]


def test_missing_files_listed_with_command(monkeypatch, capsys):
    patch_inputs(monkeypatch, TICKET_TEXT, ["src/a.py", "tests/new_test.py", "src/c.py"])
    missing = wm._merge_hint_missing_where_files(TID, "feat/x")
    out = capsys.readouterr().out
    assert missing == ["tests/new_test.py", "src/c.py"]
    assert "tests/new_test.py" in out and "src/c.py" in out
    assert f"ticket track set-where {TID} --files" in out


def test_directory_entry_covers_children_and_ticket_md_exempt(monkeypatch, capsys):
    patch_inputs(monkeypatch, TICKET_TEXT, ["docs/spec/x/y.md", "src/a.py", TICKET_MD])
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == []
    assert capsys.readouterr().out == ""


def test_directory_entry_without_trailing_slash_covers(monkeypatch):
    text = TICKET_TEXT.replace("docs/spec/\n", "docs/spec\n")
    patch_inputs(monkeypatch, text, ["docs/spec/x.md", "docs/specs/other.md"])
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == ["docs/specs/other.md"]


def test_no_missing_prints_nothing(monkeypatch, capsys):
    patch_inputs(monkeypatch, TICKET_TEXT, ["src/a.py"])
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == []
    assert capsys.readouterr().out == ""


def test_unreadable_ticket_skips_and_logs(monkeypatch, capsys):
    def boom(_tid):
        raise wm.TicketStatusUnavailable("ticket CLI 失敗")
    monkeypatch.setattr(wm, "_query_ticket_raw", boom)
    monkeypatch.setattr(wm, "_branch_changed_files", lambda _b: ["x.py"])
    logged = []
    monkeypatch.setattr(wm, "_merge_log_line", lambda line: logged.append(line))
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == []
    out = capsys.readouterr().out
    assert "x.py" not in out
    # 與其他提示同在 stdout：範圍比對沒有執行，須由合併者自行核對
    assert "未比對" in out and TID in out and "ticket CLI 失敗" in out
    assert logged and "略過" in logged[0]


def test_ticket_without_where_files_skips(monkeypatch):
    patch_inputs(monkeypatch, "---\nid: a\nstatus: pending\n---\n", ["x.py"])
    logged = []
    monkeypatch.setattr(wm, "_merge_log_line", lambda line: logged.append(line))
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == []
    assert logged


def _files_arg(out):
    import shlex
    cmd = [ln for ln in out.splitlines() if "set-where" in ln][0].strip()
    argv = shlex.split(cmd)
    assert argv.count("--files") == 1
    return argv[argv.index("--files") + 1:]


def _text_with(*items):
    body = "".join(f"  - {i}\n" for i in items)
    return f"---\nid: x\nwhere:\n  files:\n{body}why: y\n---\n"


def test_readonly_file_modified_hinted_and_rewritten_to_write(monkeypatch, capsys):
    patch_inputs(monkeypatch, _text_with("a.py::read", "b.py::write"), ["a.py"])
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == []
    out = capsys.readouterr().out
    assert "宣告為唯讀（::read）但分支有修改" in out and "a.py" in out
    assert _files_arg(out) == ["a.py::write,b.py::write"]


def test_readonly_directory_kept_and_write_entry_appended(monkeypatch, capsys):
    patch_inputs(monkeypatch, _text_with("docs/::read", "n.py"), ["docs/x.md", "new.py"])
    wm._merge_hint_missing_where_files(TID, "feat/x")
    assert _files_arg(capsys.readouterr().out) == ["docs/::read,n.py,docs/x.md::write,new.py"]


def test_write_declared_modified_no_hint(monkeypatch, capsys):
    patch_inputs(monkeypatch, _text_with("a.py::write", "d/", "e.py"), ["a.py", "d/f.py", "e.py"])
    assert wm._merge_hint_missing_where_files(TID, "feat/x") == []
    assert capsys.readouterr().out == ""


class TestBranchEntryComparesWhereFiles:
    """`merge --branch` 帶 --ticket 時比對 where.files；只提示，結束碼不變。

    改動檔由真實 git diff 取得，只替換查票。
    """

    BRANCH = "worktree-agent-abc123"

    @pytest.fixture
    def merge(self, tmp_path, monkeypatch, capsys):
        """同一條分支（改動 src/a.py、extra.py）合併一次，回傳 (結束碼, 輸出, 合併日誌)。"""
        repo = tmp_path / "repo"
        repo.mkdir()

        def git(*args):
            subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)

        def commit(msg, *names):
            for name in names:
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"{msg}\n")
                git("add", name)
            git("commit", "-m", msg)

        git("init", "-b", "main")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        commit("base", "readme.txt")
        git("tag", "base")
        git("checkout", "-b", self.BRANCH)
        commit("work", "src/a.py", "extra.py")
        git("checkout", "main")
        monkeypatch.chdir(repo)
        monkeypatch.setattr(wm, "get_project_root", lambda: str(repo))
        monkeypatch.setattr(wm, "get_worktree_list", lambda: [])
        logged = []
        monkeypatch.setattr(wm, "_merge_log_line", logged.append)

        def run(raw=None, **kwargs):
            def query(_tid):
                if raw is None:
                    raise wm.TicketStatusUnavailable("ticket CLI 失敗")
                return raw
            monkeypatch.setattr(wm, "_query_ticket_raw", query)
            git("reset", "--hard", "base")
            logged.clear()
            capsys.readouterr()
            code = wm.cmd_merge(None, branch=self.BRANCH, **kwargs)
            return code, capsys.readouterr().out, "\n".join(logged)
        return run

    def test_ticket_flag_changes_hint_not_exit_code(self, merge):
        text = _text_with("src/a.py")
        code_with, out_with, _ = merge(text, ticket=TID)
        code_without, out_without, _ = merge(text)

        assert "不在 Ticket" in out_with and "  - extra.py" in out_with
        assert _files_arg(out_with) == ["src/a.py,extra.py"]
        assert "不在 Ticket" not in out_without and "set-where" not in out_without
        assert (code_with, code_without) == (0, 0)

    def test_all_files_declared_prints_no_hint(self, merge):
        code, out, _ = merge(_text_with("src/a.py", "extra.py"), ticket=TID)
        assert code == 0
        assert "where.files" not in out

    def test_query_failure_warns_and_still_merges(self, merge):
        code, out, log = merge(None, ticket=TID)
        assert code == 0
        assert "[警告] 未比對" in out and TID in out and "ticket CLI 失敗" in out
        assert "略過" in log

    def test_ticket_without_where_files_only_logs(self, merge):
        code, out, log = merge("---\nid: a\n---\n", ticket=TID)
        assert code == 0
        assert "where.files" not in out
        assert "票檔沒有 where.files" in log
