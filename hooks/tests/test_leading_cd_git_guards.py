"""
開頭 cd 之後的 git 命令經三支 git 守衛的判定對照。

bash-edit-guard 對子代理人放行 `cd <dir> && <cmd>`，git 守衛須自行跟著開頭的 cd
判定作用的 repo。廣域 add、裸 commit、主 checkout 切換分支三項成立；保護分支守衛
的跨 repo commit 檢查不解析開頭的 cd，bash-edit-guard 因此仍擋 cd 後接 git commit。
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
_AGENT_ID = "a1b2c3d4e5f60718"


def _load(file_name: str):
    for path in (str(HOOKS_DIR), str(HOOKS_DIR.parent)):
        if path not in sys.path:
            sys.path.insert(0, path)
    name = "leading_cd_" + file_name.replace("-", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, HOOKS_DIR / file_name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _commit_file(repo: Path, name: str, content: str) -> None:
    (repo / name).write_text(content)
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", name + content)


def _init_repo(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@example.com")
    _git(path, "config", "user.name", "t")
    _commit_file(path, "a.txt", "base\n")
    return path.resolve()


def _run(module, command: str, cwd: Path, monkeypatch, capsys):
    """回傳 (結束碼, stdout 的 hookSpecificOutput)。"""
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "cwd": str(cwd), "agent_id": _AGENT_ID}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    capsys.readouterr()
    code = module.main()
    out = capsys.readouterr().out.strip()
    return code, json.loads(out).get("hookSpecificOutput", {}) if out else {}


# ---------- 廣域 git add ----------

@pytest.mark.parametrize("session,target,expected", [
    ("clean", "dirty", 2),
    ("dirty", "clean", 0),
])
def test_broad_add_guard_follows_leading_cd(
        session, target, expected, tmp_path, monkeypatch, capsys):
    repos = {name: _init_repo(tmp_path / name) for name in ("clean", "dirty")}
    (repos["dirty"] / "a.txt").write_text("changed\n")
    module = _load("bash-git-add-broad-guard-hook.py")
    command = "cd %s && git add -A" % repos[target]
    code, _ = _run(module, command, repos[session], monkeypatch, capsys)
    assert code == expected


# ---------- 裸 commit ----------

@pytest.fixture
def merging_main(tmp_path):
    """主工作樹合併進行中，另有一棵乾淨的 linked worktree。"""
    main = _init_repo(tmp_path / "main")
    worktree = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "wt", str(worktree))
    _git(main, "branch", "side")
    _git(main, "switch", "-q", "side")
    _commit_file(main, "b.txt", "side\n")
    _git(main, "switch", "-q", "main")
    _git(main, "merge", "--no-ff", "--no-commit", "side")
    return main, worktree.resolve()


@pytest.mark.parametrize("session,target,expected", [
    (1, 0, 2),
    (0, 1, 0),
])
def test_bare_commit_guard_follows_leading_cd(
        session, target, expected, merging_main, monkeypatch, capsys):
    module = _load("bare-commit-guard-hook.py")
    monkeypatch.setattr(module, "get_project_root", lambda: merging_main[0])
    monkeypatch.setattr(module, "_get_active_dispatches_safe", lambda _root: [])
    command = "cd %s && git commit -m x" % merging_main[target]
    code, _ = _run(module, command, merging_main[session], monkeypatch, capsys)
    assert code == expected


# ---------- 保護分支：主 checkout 切換分支 ----------

@pytest.mark.parametrize("template", [
    "git -C {main} checkout -b y",
    "(cd {main} && git checkout -b y)",
    "cd {main} && git checkout -b y",
    "cd {main}; git switch -c y",
    "pushd {main} && git checkout -b y",
])
def test_protected_branch_guard_denies_main_checkout_head_change(
        template, tmp_path, monkeypatch, capsys):
    main = _init_repo(tmp_path / "main")
    worktree = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "wt", str(worktree))
    module = _load("bash-git-protected-branch-guard-hook.py")
    monkeypatch.setattr(module, "get_project_root", lambda: main)
    _, output = _run(module, template.format(main=main), worktree, monkeypatch, capsys)
    assert output.get("permissionDecision") == "deny"


# ---------- 保護分支：跨 repo commit（開頭 cd 未解析的現況） ----------

@pytest.fixture
def host_and_external(tmp_path):
    host = _init_repo(tmp_path / "host")
    external = _init_repo(tmp_path / "external")
    (external / "a.txt").write_text("staged\n")
    _git(external, "add", "a.txt")
    return host, external


def test_protected_branch_guard_does_not_parse_leading_cd_commit(
        host_and_external, monkeypatch, capsys):
    """本測試轉紅代表保護分支守衛已能解析開頭的 cd，屆時可檢討
    bash-edit-guard 的 RULE_GIT_COMMIT。"""
    host, external = host_and_external
    module = _load("bash-git-protected-branch-guard-hook.py")
    monkeypatch.setattr(module, "get_project_root", lambda: host)
    command = "cd %s && git commit -m msg" % external
    code, output = _run(module, command, host, monkeypatch, capsys)
    assert code == 0
    assert output == {}
    _, control = _run(module, "git -C %s commit -m msg" % external, host, monkeypatch, capsys)
    assert control.get("permissionDecision") == "deny"


def test_bash_edit_guard_denies_leading_cd_commit_for_subagent(
        host_and_external, tmp_path, monkeypatch, capsys):
    host, external = host_and_external
    module = _load("bash-edit-guard-hook.py")
    monkeypatch.setattr(module, "get_agent_cwd_state_dir",
                        lambda: tmp_path / "state", raising=False)
    command = "cd %s && git commit -m msg" % external
    _, output = _run(module, command, host, monkeypatch, capsys)
    assert output.get("permissionDecision") == "deny"
