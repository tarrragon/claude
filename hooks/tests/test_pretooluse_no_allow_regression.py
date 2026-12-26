"""
PreToolUse hook 對一般輸入不得輸出 permissionDecision allow（3.9.0-W1-143，源自 3.3.0-W1-013）。

母體由 settings.json（直接註冊）與 hook-dispatch-registry.json 的 PreToolUse 群組
（dispatcher 註冊）推導，不寫死清單。逐支以子程序執行、stdin 餵一般 payload。
allow 會讓 allowlist 外的工具略過權限提示，等於代用戶核可。

E2 正向對照：fixtures/pretooluse_allow_fixture_hook.py 刻意輸出 allow，掃描須判紅。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
CLAUDE_DIR = HOOKS_DIR.parent
REPO_ROOT = CLAUDE_DIR.parent
FIXTURE_HOOK = Path(__file__).resolve().parent / "fixtures" / "pretooluse_allow_fixture_hook.py"
PROBE_TIMEOUT_SEC = 60
PROBE_WORKERS = 8

# 有意放行的 hook：相對專案根的路徑 -> 理由（必填）。非有意違規不得列入。
ALLOW_WHITELIST: dict[str, str] = {}

_CMD_RE = re.compile(r"\$CLAUDE_PROJECT_DIR/(\S+\.py)")


def _first_tool(matcher: str) -> str:
    return matcher.split("|")[0] if matcher else "Bash"


SERENA_PREFIXES = ("mcp__serena__", "mcp__plugin_serena_serena__")
FILE_TOOL_BODIES = {"Edit": {"old_string": "a", "new_string": "b"},
                    "Write": {"content": "x"},
                    "NotebookEdit": {"new_source": "x"}}


def _file_tool_extras(tool: str, scratch: Path) -> list[dict]:
    """能走到放行路徑的寫入輸入：專案根下 docs/、subagent、另一個 git repo。

    暫存根下的一般檔會被 main-thread 守衛 deny，走不到放行路徑。
    """
    other = scratch / "other-repo"
    if not (other / ".git").is_dir():
        subprocess.run(["git", "init", "-q", str(other)], check=True)
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    name = "a.ipynb" if tool == "NotebookEdit" else "a.md"
    body = FILE_TOOL_BODIES[tool]
    in_docs = {"tool_input": {key: str(scratch / "docs" / name), **body}}
    return [
        in_docs,
        {**in_docs, "agent_id": "probe-agent"},
        {"tool_input": {key: str(other / name), **body}},
    ]


def _payloads(tool: str, scratch: Path) -> list[dict]:
    """範圍外工具、通過的路徑、一般 Bash 命令與版本提交命令。"""
    base = {"session_id": "no-allow-probe", "cwd": str(scratch),
            "hook_event_name": "PreToolUse", "tool_name": tool}
    target = str(scratch / "probe.txt")
    inputs = {
        "Bash": [{"command": "git status"}, {"command": "ls"},
                 {"command": "git commit -m 'feat(v1.2.3): x'"}],
        "Edit": [{"file_path": target, "old_string": "a", "new_string": "b"}],
        "Write": [{"file_path": target, "content": "x"}],
        "NotebookEdit": [{"notebook_path": str(scratch / "p.ipynb"), "new_source": "x"}],
        "Read": [{"file_path": target}],
        "WebFetch": [{"url": "https://example.com", "prompt": "x"}],
        "WebSearch": [{"query": "x"}],
        "Agent": [{"description": "x", "prompt": "x", "subagent_type": "general-purpose"}],
        "TodoWrite": [{"todos": []}],
        "AskUserQuestion": [{"questions": []}],
    }
    default = [{"file_path": target}]
    if tool.startswith(SERENA_PREFIXES):
        default.append({"relative_path": "src/a.py"})
    payloads = [{**base, "tool_input": ti} for ti in inputs.get(tool, default)]
    if tool in FILE_TOOL_BODIES:
        payloads += [{**base, **extra} for extra in _file_tool_extras(tool, scratch)]
    return payloads


def derive_population() -> dict[str, set[str]]:
    """hook 路徑（相對專案根）-> 該 hook 註冊的工具名集合。"""
    pop: dict[str, set[str]] = {}
    settings = json.loads((CLAUDE_DIR / "settings.json").read_text(encoding="utf-8"))
    for entry in settings["hooks"].get("PreToolUse", []):
        tool = _first_tool(entry.get("matcher", ""))
        for h in entry["hooks"]:
            cmd = h.get("command", "")
            if "hook-dispatcher.py" in cmd:
                continue
            m = _CMD_RE.search(cmd)
            if m:
                pop.setdefault(m.group(1), set()).add(tool)
    registry = json.loads((HOOKS_DIR / "hook-dispatch-registry.json").read_text(encoding="utf-8"))
    for group, spec in registry["groups"].items():
        if not group.startswith("PreToolUse:"):
            continue
        tool = group.split(":", 1)[1]
        for h in spec["hooks"]:
            pop.setdefault(h["path"], set()).add(tool)
    return pop


def emits_allow(stdout: str) -> bool:
    """任一 JSON 物件含 permissionDecision == allow，或頂層 decision 為 approve／allow 即違規。"""
    def walk(o) -> bool:
        if isinstance(o, dict):
            if str(o.get("permissionDecision", "")).lower() == "allow":
                return True
            return any(walk(v) for v in o.values())
        if isinstance(o, list):
            return any(walk(v) for v in o)
        return False

    for line in stdout.splitlines() + [stdout]:
        line = line.strip()
        if not line.startswith(("{", "[")):
            continue
        try:
            obj = json.loads(line)
            if walk(obj) or (isinstance(obj, dict)
                             and str(obj.get("decision", "")).lower() in ("approve", "allow")):
                return True
        except ValueError:
            continue
    return False


def probe(script: Path, tools: set[str], scratch: Path) -> list[tuple[dict, str]]:
    """回傳輸出 allow 的 [(payload, stdout 片段)]。"""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(scratch)}  # 隔離：hook 日誌不寫入真實 repo
    bad = []
    for tool in sorted(tools):
        for payload in _payloads(tool, scratch):
            try:
                r = subprocess.run(["uv", "run", "--quiet", str(script)],
                                   input=json.dumps(payload), capture_output=True,
                                   text=True, timeout=PROBE_TIMEOUT_SEC, env=env,
                                   cwd=str(scratch))
            except subprocess.TimeoutExpired:
                continue  # 逾時視為無輸出；逾時不構成 allow 證據
            if emits_allow(r.stdout):
                bad.append((payload, r.stdout.strip()[:300]))
    return bad


@pytest.fixture(scope="module")
def population():
    return derive_population()


@pytest.fixture(scope="module")
def violations(population, tmp_path_factory):
    scratch = tmp_path_factory.mktemp("probe")
    paths = sorted(p for p in population if p not in ALLOW_WHITELIST)
    with ThreadPoolExecutor(PROBE_WORKERS) as ex:
        results = list(ex.map(lambda p: probe(REPO_ROOT / p, population[p], scratch), paths))
    return {p: r for p, r in zip(paths, results) if r}


def test_population_covers_direct_and_dispatcher(population):
    assert ".claude/hooks/bash-write-boundary-guard-hook.py" in population  # dispatcher
    assert ".claude/hooks/external-query-guide-hook.py" in population  # 直接註冊
    for p in population:
        assert (REPO_ROOT / p).is_file(), p


def test_whitelist_entries_have_reason_and_are_registered(population):
    for path, reason in ALLOW_WHITELIST.items():
        assert reason.strip(), path
        assert path in population, path


def test_positive_control_allow_fixture_detected(tmp_path):
    """E2：輸出 allow 的 fixture 必被判紅。"""
    assert probe(FIXTURE_HOOK, {"Bash"}, tmp_path)


@pytest.mark.parametrize("decision", ["approve", "allow"])
def test_positive_control_legacy_decision_detected(decision):
    """E2：舊格式頂層 decision 放行必被判紅；block 不算。"""
    assert emits_allow(json.dumps({"decision": decision}))
    assert not emits_allow(json.dumps({"decision": "block"}))


def test_no_registered_pretooluse_hook_emits_allow(violations):
    report = "\n".join(
        f"{p}: payload={json.dumps(v[0]['tool_input'], ensure_ascii=False)} out={v[1]}"
        for p, vs in violations.items() for v in vs[:1])
    assert not violations, "PreToolUse hook 輸出 permissionDecision allow:\n" + report


def test_flat_gate_internal_allow_label_not_emitted():
    """commit_content_guards 重用 flat-gate decide()：內部 allow 標籤不得成為 Finding。"""
    for p in (HOOKS_DIR, CLAUDE_DIR / "lib"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    spec = importlib.util.spec_from_file_location(
        "ccg_no_allow", CLAUDE_DIR / "lib" / "commit_content_guards.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    class SF:
        rel_path = "docs/readme.md"

    assert m._check_error_pattern_flat(SF(), None) == []
