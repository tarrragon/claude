"""Test: global-pkill-guard-hook（0.5.0-W1-187.5）"""

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(HOOKS_DIR.parent))

_spec = importlib.util.spec_from_file_location(
    "global_pkill_guard_hook", HOOKS_DIR / "global-pkill-guard-hook.py"
)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def run(monkeypatch, capsys, command, tool="Bash"):
    payload = json.dumps({"tool_name": tool, "tool_input": {"command": command}})
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    rc = hook.main()
    return rc, capsys.readouterr().err


@pytest.mark.parametrize("cmd", [
    "pkill -f flutter_tester",
    "pkill flutter_tester",
    "killall flutter_tester",
    "sudo killall -9 dart",
    "echo hi && pkill -9 -f dart",
    "FOO=1 pkill dart",
    "/usr/bin/pkill dart",
    "bash -c 'pkill -f dart'",
    # B+view 正向對照：任意位置
    "timeout 5 pkill -f dart",
    "nice -n 5 killall dart",
    "ssh host pkill dart",
    "docker exec c pkill dart",
    "/usr/bin/killall -9 dart",
    "timeout 10 bash -c 'pkill -f dart'",
    "sh -c \"echo x; /usr/bin/pkill dart\"",
    "python3 .claude/scripts/orphan-test-procs.py --kill --root /tmp/x",
    "python3 .claude/scripts/orphan-test-procs.py --root=/x --kill",
    # 閱讀類命令的執行類選項（正向對照）
    "rg --pre pkill x .",
    "rg --pre=pkill x .",
    "man -P 'pkill dart' ls",
    "man --pager='pkill dart' ls",
    "less '+!pkill dart' f",
    "man -Hpkill ls",
    "man -Ppkill ls",
    "man --html=pkill ls",
    "timeout 5 rg --pre pkill x .",
    # command 之後的 -v/-V 屬被執行命令的參數，不得豁免
    "command pkill -v dart",
    "command killall -V dart",
    "command -p pkill -v dart",
])
def test_denied_with_alternative(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 2
    assert "orphan-test-procs.py" in err
    assert "kill -- -<PGID>" in err


@pytest.mark.parametrize("cmd", [
    "kill 1234",
    "kill -9 -- -4321",
    "echo pkill -f foo",
    "grep -rn 'pkill' .claude",
    "git commit -m 'document killall ban'",
    "rg pkill .claude",
    "timeout 5 grep -r pkill .",
    "nice -n 5 rg pkill .",
    "env FOO=1 grep pkill f",
    "man pkill",
    "which pkill",
    "command -v pkill",
    "command -V killall",
    "type killall",
    "cat x | grep -n killall",
    "python3 .claude/scripts/orphan-test-procs.py",
    "python3 .claude/scripts/orphan-test-procs.py --kill",
    "python3 .claude/scripts/orphan-test-procs.py --root /tmp/x",
    "echo 'unclosed",
    "ls",
    "rg -n pkill src",
    "man -k pkill",
    "less pkill.log",
    "man -H ls",
    "man --html ls",
])
def test_allowed(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 0
    assert err == ""


def test_non_bash_ignored(monkeypatch, capsys):
    rc, _ = run(monkeypatch, capsys, "pkill x", tool="Edit")
    assert rc == 0


# ---- 不執行引數的命令放行（3.10.0-W1-616） ----

@pytest.mark.parametrize("cmd", [
    'for k in pkill killall; do grep -c "$k" a.md; done',
    "for k in pkill; do echo ${k}; done",
    "for K in pkill; do echo $K; done",
    "for k in pkill\ndo\n  grep -c \"${k}\" a.md\ndone",
    "for a in pkill killall; do for b in $a; do echo $b; done; done",
    "for k in pkill; do git log --grep $k; done",
    "git log --grep pkill",
    "git -C /p log --grep pkill",
    "git log -c --grep pkill",
    'ticket track append-log 1 --section "Test Results" pkill',
    "doc query pkill",
    "gh issue list --search pkill",
    "git -C /p -C q show pkill",
    "git grep -n pkill",
    "git commit -m pkill",
    "gh api pkill",
    "gh label create pkill",
])
def test_non_executing_arguments_allowed(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 0
    assert err == ""


@pytest.mark.parametrize("cmd", [
    "pkill -f x",
    "xargs pkill",
    "find . -exec pkill x",
    "python3 s.py pkill",
    "for k in pkill; do $k -f x; done",
    "for k in pkill; do ${k} -f x; done",
    "for k in pkill; do ${k:-true} -f x; done",
    "for K in killall; do $K x; done",
    "for k in pkill; do sudo $k -f x; done",
    'for k in pkill; do bash -c "$k -f x"; done',
    "for k in pkill\ndo\n  $k -f x\ndone",
    "for k in pkill; do if true; then $k x; fi; done",
    "for a in pkill; do for b in $a; do $b -f x; done; done",
    "for a in 1 2; do for k in pkill; do $k x; done; done",
    "for k in $(pkill -f x) done; do echo $k; done",
    # zsh 大括號迴圈主體不會被切開，整段不得當成清單
    "for k in pkill { $k -f x }",
    "for k in pkill {$k -f x}",
    "for k in pkill; do git bisect run $k x; done",
    "git bisect run pkill x",
    "git -C /p bisect run pkill x",
    "git submodule foreach pkill x",
    "git rebase -x pkill main",
    "git difftool -x pkill",
    "git filter-branch --tree-filter pkill HEAD",
    "git -c alias.k=!f k pkill",
    "git -calias.k=!f k pkill",
    "git pkill",
    "git -C pkill",
    "git --exec-path=/x bisect run pkill x",
    "git log |& xargs pkill",
    "git log $(pkill x)",
    "git log; pkill x",
    "gh issue list | xargs pkill",
    "sudo -u doc pkill x",
])
def test_executing_forms_still_denied(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 2
    assert "orphan-test-procs.py" in err


def test_message_states_git_family_is_allowed(monkeypatch, capsys):
    _, err = run(monkeypatch, capsys, "pkill x")
    assert "p[k]ill" not in err
    assert "git、gh、ticket、doc" in err


# ---- 豁免收窄為正面條件（主控裁定四項） ----

@pytest.mark.parametrize("cmd", [
    # 原列於放行清單，收窄後回到改前的擋下
    "git -c core.quotepath=false --no-pager log --grep killall",
    "sudo git log --grep pkill",
    "/usr/bin/git log --grep pkill",
    # 包裝命令、環境變數前綴、帶路徑的命令字
    "sudo -R gh pkill x",
    "sudo -a ticket pkill x",
    "env -P doc pkill x",
    "xargs gh pkill",
    "command gh issue list --search pkill",
    "timeout 5 ticket query pkill",
    "GIT_PAGER=/usr/bin/pkill git log",
    "PAGER=/bin/pkill gh issue list",
    "./doc pkill x",
    "/tmp/gh issue list pkill",
    "bash -c 'git log --grep pkill'",
    "sudo sh -c 'doc pkill'",
    "sudo -a x \\\ngh issue pkill",
    # git 全域選項只認 -C <路徑>
    "git --no-pager log --grep pkill",
    "git -C/p log --grep pkill",
    "git --git-dir /p/.git log --grep pkill",
    # 子命令正面清單
    "git push --exec pkill origin",
    "git push --receive-pack=/bin/pkill origin",
    "git clone -u pkill a b",
    "git fetch --upload-pack pkill origin",
    "git for-each-repo --config=x pkill",
    "git hook run x -- pkill",
    "git grep -O pkill x",
    # 黏寫值本身比不到（改前亦同），以樣式參數觀測「不豁免」
    "git grep -Opkill pkill x",
    "git grep -nO pkill x",
    "git grep --open-files-in-pager=pkill pkill x",
    "git grep --open-files pkill x",
    "for k in pkill; do git grep -O $k x; done",
    "gh extension exec foo pkill",
    "gh codespace ssh -- pkill x",
    "gh repo clone a/b -- --upload-pack pkill",
    "gh -R a/b issue list --search pkill",
    "gh pkill",
])
def test_outside_positive_conditions_denied(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 2
    assert "orphan-test-procs.py" in err


# 引號或反斜線包住的分隔符不得改變切分結果（只當字串餵給守衛）
@pytest.mark.parametrize("cmd", [
    "sh -c '\"$3\" -f x' ';' gh issue pkill",
    "bash -c 'shift; \"$@\"' ';' doc pkill -f x",
    "sh -c '\"$2\" x' '&&' ticket pkill",
    "sh -c '\"$3\" -f x' '|' git log pkill",
    "sh -c '\"$3\" -f x' \\; gh issue pkill",
    "sudo -p ';' gh issue pkill",
    "find . -name x -exec echo {} ';' ; git log --grep pkill",
    "sh -c '\"$3\" -f x' '(' gh issue pkill",
    "sh -c '\"$3\" -f x' ')' gh issue pkill",
    "sh -c '\"$3\" -f x' '&''&' gh issue pkill",
    "sh -c '\"$3\" -f x' $';' gh issue pkill",
    "\\git log --grep pkill",
    '"git" log --grep pkill',
    "sh -c '\"$3\" -f x' ';' for k in pkill",
])
def test_quoted_separator_gets_no_exemption(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 2
    assert "orphan-test-procs.py" in err


@pytest.mark.parametrize("cmd", [
    "git log --grep '(pkill|killall)'",
    "git log --grep 'a\\(pkill\\)'",
    'git commit -m "a; b pkill"',
    "git log \\\n  --grep pkill",
    "git commit -m \"$(cat <<'EOF'\ndon't use pkill; see (note)\nEOF\n)\"",
])
def test_quoted_content_keeps_exemption(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 0
    assert err == ""


# 豁免命令的輸出被下游執行、遮蔽裸名稱兩類未覆蓋；以下兩形仍擋
@pytest.mark.parametrize("cmd", [
    "gh issue list --search $(pkill -f x) | sh",
    "doc query `pkill -f x`",
    "git() { pkill -f x; }; git log",
    "function gh { pkill -f x; }; gh issue list",
])
def test_inner_banned_command_still_denied(monkeypatch, capsys, cmd):
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 2
    assert "orphan-test-procs.py" in err


def test_split_check_failure_falls_back_to_scan(monkeypatch, capsys):
    def boom(*_args):
        raise RuntimeError("injected")

    monkeypatch.setattr(hook, "_quoting_keeps_split", boom)
    rc, err = run(monkeypatch, capsys, "git log --grep pkill")
    assert rc == 2
    assert "injected" in err


@pytest.mark.parametrize("name,cmd", [
    ("_is_non_exec_git", "git log --grep pkill"),
    ("_is_non_exec_statement", "doc query pkill"),
    ("_bind_loop", "for k in pkill; do echo $k; done"),
    ("_expand_loop_vars", "for k in pkill; do echo $k; done"),
])
def test_exemption_failure_falls_back_to_scan(monkeypatch, capsys, name, cmd):
    def boom(*_args):
        raise RuntimeError("injected")

    monkeypatch.setattr(hook, name, boom)
    rc, err = run(monkeypatch, capsys, cmd)
    assert rc == 2
    assert "injected" in err
