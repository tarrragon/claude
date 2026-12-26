"""blog-issue-write-guard-hook 測試。

只把命令文字／tool_input 餵給 hook 的 stdin，不執行任何 gh 命令，不對外送出請求。
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

CLAUDE_DIR = Path(__file__).resolve().parents[3]
HOOK = CLAUDE_DIR / "skills" / "teaching-sync" / "hooks" / "blog-issue-write-guard-hook.py"
HOOK_REL = ".claude/skills/teaching-sync/hooks/blog-issue-write-guard-hook.py"


def _git_repo(path: Path, remote: str) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", remote], check=True)
    return path


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    base = tmp_path_factory.mktemp("repos")
    return {
        "blog": _git_repo(base / "blog", "git@github.com:tarrragon/blog.git"),
        "other": _git_repo(base / "other", "https://github.com/acme/widget.git"),
        "logs": base,
    }


def _run(repos, tool_name, tool_input, cwd="other", env_extra=None):
    env = {k: v for k, v in os.environ.items() if k != "GH_REPO"}
    env["CLAUDE_PROJECT_DIR"] = str(repos["logs"])
    env.update(env_extra or {})
    env = {k: v for k, v in env.items() if v is not None}  # None = 移除該變數
    payload = {"hook_event_name": "PreToolUse", "tool_name": tool_name,
               "tool_input": tool_input, "cwd": str(repos[cwd])}
    result = subprocess.run(["uv", "run", "--quiet", str(HOOK)], input=json.dumps(payload),
                            capture_output=True, text=True, timeout=60, env=env,
                            cwd=str(repos[cwd]))
    assert result.returncode == 0, result.stderr
    if not result.stdout.strip():
        return None, ""
    out = json.loads(result.stdout)["hookSpecificOutput"]
    return out["permissionDecision"], out["permissionDecisionReason"]


def _bash(repos, command, **kwargs):
    return _run(repos, "Bash", {"command": command}, **kwargs)


DENY_COMMANDS = [
    "gh issue create -R tarrragon/blog --title t --body b",
    "gh issue new --repo tarrragon/blog",
    "gh issue -R tarrragon/blog create",
    "gh issue create --repo=Tarrragon/Blog",
    "gh issue create -Rtarrragon/blog",
    "gh issue create -R https://github.com/tarrragon/blog.git",
    "GH_REPO=tarrragon/blog gh issue create -t t",
    "env GH_REPO=tarrragon/blog gh issue create -t t",
    "echo \"$(gh issue create -R tarrragon/blog)\"",
    "true && sudo gh issue create -R tarrragon/blog",
    "for i in 1; do gh issue create -R tarrragon/blog; done",
    "bash -c 'gh issue create -R tarrragon/blog'",
    "gh issue create -R tarrragon/blog --body \"line1\nline2\"",
    "gh api repos/tarrragon/blog/issues -f title=x",
    "gh api /repos/tarrragon/blog/issues --input body.json",
    "gh api https://api.github.com/repos/tarrragon/blog/issues -XPOST",
    "gh api -X POST repos/tarrragon/blog/issues",
    "GH_REPO=tarrragon/blog gh api repos/{owner}/{repo}/issues -F title=x",
    "url=\"$(gh issue create -R tarrragon/blog -t t)\"",
    # 多個命中取最嚴
    "gh issue comment 1 -R tarrragon/blog -b x; gh issue create -R tarrragon/blog",
]

ASK_COMMANDS = [
    "gh issue comment 1 -R tarrragon/blog --body b",
    "gh issue edit 1 --repo tarrragon/blog",
    "gh issue close 1 -R tarrragon/blog",
    "gh issue comment https://github.com/tarrragon/blog/issues/3 --body b",
    "gh issue comment --body b https://github.com/tarrragon/blog/issues/3",
    "gh label create form:x -R tarrragon/blog",
    "gh issue transfer 5 tarrragon/blog -R acme/widget",
    "gh api repos/tarrragon/blog/issues/3 -X PATCH -f state=closed",
    "gh api repos/tarrragon/blog/issues/3/comments -f body=x",
    "gh api repos/tarrragon/blog/issues/comments/9 --method=DELETE",
    "gh api graphql -f query='mutation { createIssue(input: {}) { issue { id } } }'",
    "gh issue create -R tarrragon/blog --title 'unclosed",
]

PASS_COMMANDS = [
    "gh issue list -R tarrragon/blog",
    "gh issue view 1 -R tarrragon/blog",
    "gh api repos/tarrragon/blog/issues",
    "gh api repos/tarrragon/blog/issues -X GET -f state=open",
    "gh api graphql -f query='query { viewer { login } }'",
    "gh pr create -R tarrragon/blog",
    "gh issue create -R tarrragon/claude --body 'see tarrragon/blog'",
    "gh issue create -R acme/widget --body https://github.com/tarrragon/blog/issues/1",
    "gh issue create -t t",
    "ticket track append-log X 'gh issue create -R tarrragon/blog'",
    "ticket track append-log X 'run `gh issue create -R tarrragon/blog` later'",
    "git commit -m \"doc: gh issue create -R tarrragon/blog\"",
    "command -v gh",
    "echo '$(gh issue create -R tarrragon/blog)'",
    "echo \"\\$(gh issue create -R tarrragon/blog)\"",
    "git commit -F - <<'EOF'\ngh issue create -R tarrragon/blog\nEOF",
]


@pytest.mark.parametrize("command", DENY_COMMANDS)
def test_create_is_denied_with_submit_pointer(repos, command):
    decision, reason = _bash(repos, command)
    assert decision == "deny"
    assert "submit_material.py" in reason


@pytest.mark.parametrize("command", ASK_COMMANDS)
def test_other_writes_ask(repos, command):
    decision, reason = _bash(repos, command)
    assert decision == "ask"
    assert "公開" in reason


@pytest.mark.parametrize("command", PASS_COMMANDS)
def test_reads_quotes_and_other_repos_pass(repos, command):
    assert _bash(repos, command) == (None, "")


def test_cwd_remote_is_blog(repos):
    assert _bash(repos, "gh issue create -t t", cwd="blog")[0] == "deny"
    assert _bash(repos, "gh api repos/{owner}/{repo}/issues -f title=x", cwd="blog")[0] == "deny"


def test_cd_changes_repo_per_statement(repos):
    assert _bash(repos, f"(cd {repos['blog']} && gh issue create -t t)")[0] == "deny"
    assert _bash(repos, f"(cd {repos['other']} && gh issue create -t t)", cwd="blog")[0] is None


def test_gh_repo_environment_variable(repos):
    env = {"GH_REPO": "tarrragon/blog"}
    assert _bash(repos, "gh issue create -t t", env_extra=env)[0] == "deny"


def test_repo_flag_overrides_cwd_remote(repos):
    assert _bash(repos, "gh issue create -R acme/widget", cwd="blog")[0] is None


BLOG = {"owner": "tarrragon", "repo": "blog"}
OTHER = {"owner": "acme", "repo": "widget"}


@pytest.mark.parametrize("tool,extra,expected", [
    ("issue_write", {"method": "create"}, "deny"),
    ("issue_write", {"method": "update"}, "ask"),
    ("add_issue_comment", {}, "ask"),
    ("update_issue_comment", {}, "ask"),
    ("sub_issue_write", {}, "ask"),
    ("update_issue_status", {}, "ask"),
    ("assign_copilot_to_issue", {}, "ask"),
])
def test_mcp_writes(repos, tool, extra, expected):
    name = f"mcp__github__{tool}"
    assert _run(repos, name, {**BLOG, **extra})[0] == expected
    assert _run(repos, name, {**OTHER, **extra}) == (None, "")


def test_mcp_read_tool_passes(repos):
    assert _run(repos, "mcp__github__issue_read", BLOG) == (None, "")


def test_registered_in_dispatcher_and_mcp_matcher():
    registry = json.loads((CLAUDE_DIR / "hooks" / "hook-dispatch-registry.json").read_text())
    assert HOOK_REL in [h["path"] for h in registry["groups"]["PreToolUse:Bash"]["hooks"]]
    settings = json.loads((CLAUDE_DIR / "settings.json").read_text())
    matchers = [e["matcher"] for e in settings["hooks"]["PreToolUse"]
                if any(HOOK.name in h["command"] for h in e["hooks"])]
    assert len(matchers) == 1
    for tool in ("issue_write", "add_issue_comment", "update_issue_comment",
                 "sub_issue_write", "update_issue_status", "assign_copilot_to_issue"):
        assert re.fullmatch(matchers[0], f"mcp__github__{tool}")
    assert not re.fullmatch(matchers[0], "mcp__github__issue_read")


# --- session 自己的專案豁免（CLAUDE_PROJECT_DIR 的 origin） ---

@pytest.fixture(scope="module")
def projects(tmp_path_factory):
    base = tmp_path_factory.mktemp("projects")
    nogit = base / "nogit"
    nogit.mkdir()
    noorigin = base / "noorigin"
    subprocess.run(["git", "init", "-q", str(noorigin)], check=True)
    # 假 git：模擬逾時與執行失敗，不連線
    fakes = {}
    for name, body in (("timeout", "exec sleep 10"), ("failure", "exit 1")):
        directory = base / ("fake-git-" + name)
        directory.mkdir()
        (directory / "git").write_text("#!/bin/sh\n" + body + "\n")
        (directory / "git").chmod(0o755)
        fakes[name] = "{}{}{}".format(directory, os.pathsep, os.environ["PATH"])
    return {
        "blog_https": _git_repo(base / "https", "https://github.com/Tarrragon/Blog.git"),
        "blog_ssh": _git_repo(base / "ssh", "ssh://git@github.com/tarrragon/blog"),
        "fork": _git_repo(base / "fork", "git@github.com:someone/blog.git"),
        "nogit": nogit,
        "noorigin": noorigin,
        "missing": base / "missing",
        "fakes": fakes,
    }


def _project(path):
    return {"CLAUDE_PROJECT_DIR": str(path)}


def _log_text(project_dir: Path) -> str:
    logs = project_dir / ".claude" / "hook-logs" / "blog-issue-write-guard"
    return "".join(p.read_text() for p in sorted(logs.glob("*.log")))


@pytest.mark.parametrize("command", DENY_COMMANDS + ASK_COMMANDS)
def test_blog_project_is_exempt_bash(repos, command):
    """同一輸入在兩種專案各跑一次，結果必須不同。"""
    other = _bash(repos, command)[0]
    exempt = _bash(repos, command, env_extra=_project(repos["blog"]))
    assert other in ("deny", "ask")
    assert exempt == (None, "")


@pytest.mark.parametrize("command", ["gh issue create -t t", "gh issue close 1"])
def test_blog_project_in_its_own_directory(repos, command):
    assert _bash(repos, command, cwd="blog", env_extra=_project(repos["blog"])) == (None, "")


@pytest.mark.parametrize("tool,extra", [("issue_write", {"method": "create"}),
                                        ("add_issue_comment", {})])
def test_blog_project_is_exempt_mcp(repos, tool, extra):
    name = f"mcp__github__{tool}"
    assert _run(repos, name, {**BLOG, **extra})[0] in ("deny", "ask")
    assert _run(repos, name, {**BLOG, **extra},
                env_extra=_project(repos["blog"])) == (None, "")


@pytest.mark.parametrize("key", ["blog_https", "blog_ssh"])
def test_blog_origin_url_forms_are_exempt(repos, projects, key):
    command = "gh issue create -R tarrragon/blog"
    assert _bash(repos, command, env_extra=_project(projects[key])) == (None, "")


def test_exemption_writes_log_line(repos):
    _bash(repos, "gh issue create -R tarrragon/blog", env_extra=_project(repos["blog"]))
    assert "reason=blog-project-exempt decision=deny tool=Bash" in _log_text(repos["blog"])


@pytest.mark.parametrize("command,expected", [("gh issue create -t t", "deny"),
                                              ("gh issue close 1", "ask")])
def test_other_project_entering_blog_directory_is_still_judged(repos, command, expected):
    assert _bash(repos, command, cwd="blog", env_extra=_project(repos["other"]))[0] == expected


@pytest.mark.parametrize("key", [None, "missing", "nogit", "noorigin", "fork"])
def test_undetermined_or_fork_project_is_still_judged(repos, projects, key):
    env = {"CLAUDE_PROJECT_DIR": None if key is None else str(projects[key])}
    command = "gh issue create -R tarrragon/blog"
    assert _bash(repos, command, env_extra=env)[0] == "deny"


@pytest.mark.parametrize("fake", ["timeout", "failure"])
def test_git_timeout_or_failure_is_still_judged(repos, projects, fake):
    env = {**_project(repos["blog"]), "PATH": projects["fakes"][fake]}
    command = "gh issue create -R tarrragon/blog"
    assert _bash(repos, command, env_extra=env)[0] == "deny"
    assert "reason=project-repo-unknown" in _log_text(repos["blog"])


def test_undetermined_project_writes_log_line(repos, projects):
    _bash(repos, "gh issue create -R tarrragon/blog", env_extra=_project(projects["nogit"]))
    assert "reason=project-repo-unknown" in _log_text(projects["nogit"])


def test_pass_command_does_not_query_project(repos):
    """原本就不輸出決定的命令不查專案：沒有任何判定日誌。"""
    env = _project(repos["logs"] / "unqueried")
    assert _bash(repos, "gh issue list -R tarrragon/blog", env_extra=env) == (None, "")
    assert "reason=" not in _log_text(repos["logs"] / "unqueried")


@pytest.mark.parametrize("project,git_dir,expected", [("other", "blog", "deny"),
                                                      ("blog", "other", None)])
def test_git_env_does_not_override_project_origin(repos, project, git_dir, expected):
    """hook 環境帶 GIT_DIR 時，專案判定仍讀 CLAUDE_PROJECT_DIR 的 origin。"""
    env = {**_project(repos[project]), "GIT_DIR": str(repos[git_dir] / ".git")}
    command = "gh issue create -R tarrragon/blog"
    assert _bash(repos, command, env_extra=env)[0] == expected
