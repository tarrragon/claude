"""
Agent Dispatch Validation Hook - target-based 路徑分類測試（ARCH-015 2026-04-18 修正版）

對應 Ticket 0.18.0-W5-047.5 AC：
- _classify_prompt_paths 回傳三元 (has_main_repo_claude, has_external_claude, has_other)
- 決策邏輯優先順序：
  (1) has_external_claude=True → 阻擋（外部 .claude/ runtime 必拒）
  (2) has_other=True 且 isolation != worktree → 阻擋（強制 worktree 防 .git/HEAD 污染）
  (3) 其他 → 放行

取代 W10-042 舊設計（.claude/ 跨路徑一律阻擋）。
新的 W5-050 實證：主 repo .claude/ + 非 .claude/ + worktree 可合法派發。
"""

import json
import sys
import importlib.util
import io
from pathlib import Path

import pytest


# 動態載入 hook module（檔名含連字號，無法直接 import）
_HOOKS_DIR = Path(__file__).parent.parent
_TICKET_HOOKS_DIR = _HOOKS_DIR.parent / "skills" / "ticket" / "hooks"
if str(_TICKET_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_TICKET_HOOKS_DIR))

_spec = importlib.util.spec_from_file_location(
    "agent_dispatch_validation_hook",
    _TICKET_HOOKS_DIR / "agent-dispatch-validation-hook.py",
)
_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hook)

_classify_prompt_paths = _hook._classify_prompt_paths
main = _hook.main


# 專案根目錄（測試 fixtures 用來構造「主 repo 內絕對路徑」）
_PROJECT_ROOT = _HOOKS_DIR.parent.parent  # .claude/hooks -> .claude -> root


# ----------------------------------------------------------------------------
# 單元測試：_classify_prompt_paths 三元分類邏輯
# ----------------------------------------------------------------------------

def test_classify_empty_prompt_returns_no_paths():
    """空 prompt 應回傳 (False, False, False)。"""
    assert _classify_prompt_paths("") == (False, False, False)


def test_classify_only_relative_claude_path_counts_as_main_repo():
    """相對路徑 .claude/ 預設視為主 repo 內（符合 PM 派發主流慣例）。"""
    prompt = "修改 .claude/hooks/agent-dispatch-validation-hook.py 加入路徑檢測"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is True
    assert external is False
    assert other is False


@pytest.mark.usefixtures("real_project_root")
def test_classify_absolute_path_in_main_repo_is_main_claude():
    """絕對路徑 .claude/ 落在主 repo 樹內 → has_main_repo_claude。"""
    prompt = f"修改 {_PROJECT_ROOT}/.claude/hooks/foo.py"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is True
    assert external is False


def test_classify_absolute_path_external_is_external_claude():
    """絕對路徑 .claude/ 不在主 repo 樹內 → has_external_claude。"""
    prompt = "修改 /tmp/other-repo/.claude/hooks/foo.py"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert external is True
    assert main_repo is False


@pytest.mark.usefixtures("real_project_root")
def test_classify_absolute_path_with_nested_claude_in_main_repo(monkeypatch):
    """W11-016 案例 A：主 repo 絕對路徑中段含巢狀 .claude 目錄 → 仍應分類為 main_repo=True, external=False。

    重現 bug：_ABSOLUTE_CLAUDE_PATTERN 用 finditer 對含雙層 .claude/ 的路徑會產生多重匹配，
    第二次以後的 match 只截取後半段而丟失絕對路徑前綴，誤判為 external。
    """
    prompt = f"修改 {_PROJECT_ROOT}/.claude/skills/foo/.claude/bar.py"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is True
    assert external is False, (
        "巢狀 .claude/ 不應因 finditer 多重匹配誤判為 external"
    )


def test_classify_absolute_path_with_nested_claude_external(monkeypatch):
    """W11-016 案例 B：外部絕對路徑含巢狀 .claude 目錄 → 應分類為 main_repo=False, external=True。

    確保修法不會把所有「含 .claude/」的絕對路徑都當作 main_repo。
    """
    prompt = "修改 /Users/foo/.claude/projects/p/.claude/hooks/bar.py"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is False
    assert external is True


def test_classify_tmp_worktree_claude_is_external():
    """/tmp/ 下的 worktree 內 .claude/ → has_external_claude。"""
    prompt = "在 /tmp/worktree-xyz/.claude/hooks/bar.py 加入邏輯"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert external is True
    assert main_repo is False


def test_classify_only_non_claude_path_src():
    """僅提及 src/ 的 prompt 應分類為 other=True。"""
    prompt = "在 src/components/BookCard.js 實作新 Widget"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is False
    assert external is False
    assert other is True


@pytest.mark.parametrize(
    "path_sample",
    # docs/ 不在偵測清單內（read-only context，見 hook 註解）
    ["src/main.dart", "tests/unit/foo_test.dart", "test/foo_test.go",
     "lib/services/x.dart", "app/main.py",
     "assets/icons/", "scripts/build.sh", "public/index.html",
     "bin/cli.go", "cmd/server/main.go"],
)
def test_classify_common_project_paths_detected_as_other(path_sample):
    """常見專案路徑開頭應被偵測為 other=True。"""
    prompt = f"Edit {path_sample} 實作功能"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is False
    assert external is False
    assert other is True


def test_classify_cross_paths_main_repo_claude_and_other():
    """同時提及相對 .claude/ 與 src/ → (True, False, True)。"""
    prompt = (
        "修改 .claude/hooks/foo.py 並更新 src/widgets/bar.dart 對應邏輯"
    )
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is True
    assert external is False
    assert other is True


def test_classify_nested_claude_docs_not_counted_as_other():
    """.claude/references/docs-guide.md 不應被誤判為 docs/ 路徑。"""
    prompt = "更新 .claude/references/docs-guide.md 和 .claude/docs/README.md"
    main_repo, external, other = _classify_prompt_paths(prompt)
    assert main_repo is True
    assert other is False, "巢狀於 .claude/ 下的 docs/ 不應觸發 other 分類"


def test_classify_no_paths_at_all():
    """完全無路徑的 prompt 應回傳 (False, False, False)。"""
    prompt = "請分析系統架構並提供改進建議"
    assert _classify_prompt_paths(prompt) == (False, False, False)


# ----------------------------------------------------------------------------
# 整合測試：main() Hook 入口點
# ----------------------------------------------------------------------------

def _run_hook(monkeypatch, capsys, tool_input: dict) -> int:
    """以 monkeypatch 模擬 stdin 輸入並執行 main()。

    回傳：exit code（0=放行, 2=阻擋）
    """
    payload = {"tool_name": "Agent", "tool_input": tool_input}
    stdin_buffer = io.StringIO(json.dumps(payload))
    monkeypatch.setattr(sys, "stdin", stdin_buffer)
    return main()


def test_hook_allows_non_implementation_agent(monkeypatch, capsys):
    """非實作代理人（如 Explore）一律放行，不受 worktree 強制約束。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={"subagent_type": "Explore", "prompt": "search for pattern"},
    )
    assert exit_code == 0


def test_hook_allows_worktree_isolation(monkeypatch, capsys):
    """實作代理人使用 worktree isolation 時放行。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "isolation": "worktree",
            "prompt": "edit src/foo.py",
        },
    )
    assert exit_code == 0


def test_hook_allows_claude_only_prompt_without_worktree(monkeypatch, capsys):
    """主 repo .claude/ 僅有 prompt，無 worktree 時放行（ARCH-015 豁免）。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "修改 .claude/hooks/foo.py 加入新檢查邏輯",
        },
    )
    assert exit_code == 0, "僅主 repo .claude/ 的 prompt 應放行"


def test_hook_blocks_non_claude_prompt_without_worktree(monkeypatch, capsys):
    """僅非 .claude/ 路徑且無 worktree 時，原強制邏輯阻擋。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "parsley-flutter-developer",
            "prompt": "實作 src/widgets/book_card.dart 並寫 tests/unit/book_card_test.dart",
        },
    )
    assert exit_code == 2


def test_hook_allows_cross_path_with_worktree_when_claude_in_main_repo(monkeypatch, capsys):
    """W5-050 新發現：主 repo .claude/ + 非 .claude/ + worktree 合法派發。

    取代舊 W10-042 的 CROSS_PATH_BLOCK。worktree subagent 可 Edit 主 repo 內 .claude/。
    """
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "isolation": "worktree",
            "prompt": "同時修改 .claude/hooks/foo.py 和 src/api/bar.py",
        },
    )
    assert exit_code == 0, "W5-050：主 repo .claude/ + src/ + worktree 應放行"


def test_hook_blocks_cross_path_without_worktree(monkeypatch, capsys):
    """主 repo .claude/ + 非 .claude/ 但無 worktree → 阻擋（強制 worktree）。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "同時修改 .claude/hooks/foo.py 和 src/api/bar.py",
        },
    )
    assert exit_code == 2


def test_hook_blocks_external_claude_path_absolute(monkeypatch, capsys):
    """絕對路徑指向外部 .claude/（/tmp/ 等）→ 阻擋（runtime 必拒）。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "修改 /tmp/other-repo/.claude/hooks/foo.py",
        },
    )
    assert exit_code == 2
    err = capsys.readouterr().err
    assert "外部 .claude/" in err or "external" in err.lower() or "ARCH-015" in err


def test_hook_blocks_external_claude_even_with_worktree(monkeypatch, capsys):
    """外部 .claude/ 即使宣告 worktree 也阻擋（runtime 仍會拒絕）。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "isolation": "worktree",
            "prompt": "修改 /tmp/other-repo/.claude/hooks/foo.py",
        },
    )
    assert exit_code == 2
    err = capsys.readouterr().err
    assert "外部 .claude/" in err or "ARCH-015" in err


def test_hook_blocks_empty_prompt_without_worktree(monkeypatch, capsys):
    """空 prompt 且無 worktree：回退到原強制邏輯（無路徑資訊不應誤豁免）。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "",
        },
    )
    assert exit_code == 2


def test_hook_allows_no_subagent_type(monkeypatch, capsys):
    """缺少 subagent_type 時放行。"""
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={"prompt": "some prompt without agent"},
    )
    assert exit_code == 0


def test_hook_ignores_non_agent_tool(monkeypatch, capsys):
    """Hook 只對 Agent 工具生效。"""
    payload = {"tool_name": "Bash", "tool_input": {"command": "ls"}}
    stdin_buffer = io.StringIO(json.dumps(payload))
    monkeypatch.setattr(sys, "stdin", stdin_buffer)
    assert main() == 0


# ============================================================================
# W5-047.2: 並行場景廣域 staging 偵測（PC-092 防護）
# ============================================================================

_has_wide_staging = _hook._has_wide_staging
_count_active_dispatches = _hook._count_active_dispatches


class TestHasWideStaging:
    """_has_wide_staging 正則偵測。"""

    @pytest.mark.parametrize("cmd", [
        "git add .",
        "git add -A",
        "git add --all",
        "請先執行 git add . 再 commit",
        "run: git  add  -A  # with extra spaces",
    ])
    def test_detects_wide_staging_patterns(self, cmd):
        assert _has_wide_staging(cmd) is True

    @pytest.mark.parametrize("cmd", [
        "",
        "git add src/foo.py",
        "git add src/ tests/",
        "git add -- path",
        "git commit -m 'msg'",
        "run: git status",
        "addendum: note about .claude/ hooks",
    ])
    def test_does_not_match_safe_patterns(self, cmd):
        assert _has_wide_staging(cmd) is False


def _write_dispatch_active(tmp_path, count: int) -> Path:
    """建立假的 .claude/dispatch-active.json（含 count 個 dispatches 條目）。"""
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "dispatches": [
            {
                "agent_description": f"fake agent {i}",
                "tool_use_id": f"toolu_fake_{i}",
                "agent_id": None,
                "ticket_id": "",
                "files": [],
                "branch_name": "",
                "dispatched_at": "2026-04-18T00:00:00+00:00",
            }
            for i in range(count)
        ]
    }
    state_file = claude_dir / "dispatch-active.json"
    state_file.write_text(json.dumps(state), encoding="utf-8")
    return state_file


class TestParallelWideStagingWarning:
    """整合：main() 在並行場景偵測廣域 staging 時印警告。"""

    def test_parallel_with_wide_staging_emits_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """並行場景（>=2 dispatches）+ prompt 含 git add . → stderr 印警告。"""
        _write_dispatch_active(tmp_path, count=2)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "isolation": "worktree",
                "prompt": "完成後執行 git add . && git commit -m msg，修改 src/foo.py",
            },
        )
        err = capsys.readouterr().err
        assert "PC-092" in err, "警告訊息必須引用 PC-092"
        assert "git add" in err, "警告訊息需提示 wide staging"
        assert exit_code == 0, "警告非阻擋，不改變 return code"

    def test_parallel_with_wide_staging_dash_A_emits_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """並行 + git add -A → 警告。"""
        _write_dispatch_active(tmp_path, count=3)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "isolation": "worktree",
                "prompt": "git add -A 然後 commit 修改 lib/foo.dart",
            },
        )
        err = capsys.readouterr().err
        assert "PC-092" in err
        assert exit_code == 0

    def test_parallel_with_precise_staging_no_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """並行場景但 prompt 是精準 staging（git add src/foo.py）→ 不警告。"""
        _write_dispatch_active(tmp_path, count=2)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "isolation": "worktree",
                "prompt": "git add src/foo.py src/bar.py && commit",
            },
        )
        err = capsys.readouterr().err
        assert "PC-092" not in err, "精準 staging 不應觸發警告"
        assert exit_code == 0

    def test_single_dispatch_with_wide_staging_no_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """單一派發場景（<2 dispatches）+ git add . → 不警告（合法單人用例）。"""
        _write_dispatch_active(tmp_path, count=1)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "isolation": "worktree",
                "prompt": "git add . 然後 commit 修改 src/foo.py",
            },
        )
        err = capsys.readouterr().err
        assert "PC-092" not in err, "單一派發場景不應觸發警告"
        assert exit_code == 0

    def test_no_dispatch_file_no_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """dispatch-active.json 不存在 → 不警告（視為單一場景）。"""
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "isolation": "worktree",
                "prompt": "git add -A",
            },
        )
        err = capsys.readouterr().err
        assert "PC-092" not in err
        assert exit_code == 0

    def test_count_active_dispatches_handles_missing_file(self, tmp_path, monkeypatch):
        """_count_active_dispatches：檔案不存在回傳 0。"""
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)
        assert _count_active_dispatches() == 0

    def test_count_active_dispatches_reads_entries(self, tmp_path, monkeypatch):
        """_count_active_dispatches：正確計數 dispatches 條目。"""
        _write_dispatch_active(tmp_path, count=3)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)
        assert _count_active_dispatches() == 3

    def test_count_active_dispatches_handles_corrupt_json(self, tmp_path, monkeypatch):
        """_count_active_dispatches：損壞 JSON 回傳 0。"""
        claude_dir = tmp_path / ".claude"
        claude_dir.mkdir()
        (claude_dir / "dispatch-active.json").write_text("not json", encoding="utf-8")
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)
        assert _count_active_dispatches() == 0


# ============================================================================
# W5-045: Agent 禁止行為關鍵字衝突掃描
# ============================================================================

_extract_prohibited_actions = _hook._extract_prohibited_actions
_detect_keyword_conflicts = _hook._detect_keyword_conflicts


def _write_agent_md(tmp_path: Path, subagent_type: str, body: str) -> Path:
    """在 tmp_path/.claude/agents/ 建立假 agent .md 檔。"""
    agents_dir = tmp_path / ".claude" / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    md_path = agents_dir / f"{subagent_type}.md"
    md_path.write_text(body, encoding="utf-8")
    return md_path


_SAGE_LIKE_MD = """---
name: sage-test-architect
---

# sage-test-architect

設計和規劃測試策略。

## 適用情境

Phase 2 測試設計。

## 禁止行為

### 絕對禁止

1. **禁止實作程式碼**：
   - 不得撰寫任何可執行的程式碼
   - 由 pepper 等實作代理人負責

2. **禁止設計功能規格**：
   - 不得設計功能規格

3. **禁止直接執行測試修復**：
   - 不得修復失敗測試

## 工作流程

略。
"""


class TestExtractProhibitedActions:
    """_extract_prohibited_actions 解析 `## 禁止行為` 區塊。"""

    def test_extracts_labels_from_hierarchical_section(self, tmp_path):
        """階層式結構（sage-like）應抽出三條 prohibited action 標籤。"""
        md = _write_agent_md(tmp_path, "sage-test-architect", _SAGE_LIKE_MD)
        actions = _extract_prohibited_actions(md)
        assert "實作程式碼" in actions
        assert "設計功能規格" in actions
        assert "直接執行測試修復" in actions

    def test_extracts_from_flat_section(self, tmp_path):
        """扁平式結構（無 ### 子標）也應正確抽出。"""
        body = """## 禁止行為

1. **禁止 git commit**：不得自行提交
2. **禁止修改檔案**：只讀取

## 其他章節
"""
        md = _write_agent_md(tmp_path, "flat-agent", body)
        actions = _extract_prohibited_actions(md)
        assert "git commit" in [a.strip() for a in actions]
        assert "修改檔案" in actions

    def test_returns_empty_when_no_section(self, tmp_path):
        """無『## 禁止行為』區塊時回傳空 list。"""
        md = _write_agent_md(tmp_path, "no-forbid", "# Some agent\n\n只有簡介。\n")
        assert _extract_prohibited_actions(md) == []

    def test_returns_empty_when_file_missing(self, tmp_path):
        """檔案不存在時回傳空 list（不丟例外）。"""
        assert _extract_prohibited_actions(tmp_path / "nonexistent.md") == []

    def test_section_terminates_at_next_level2_heading(self, tmp_path):
        """下一個 `## ` 應終止區塊，後續 `**禁止X**` 不應被誤抽。"""
        body = """## 禁止行為

1. **禁止實作**：略

## 適用情境

注意事項：**禁止忽略此規則** 屬於其他區塊不應被抽取。
"""
        md = _write_agent_md(tmp_path, "bounded", body)
        actions = _extract_prohibited_actions(md)
        assert "實作" in actions
        assert "忽略此規則" not in actions, "下一章節的粗體不應被抽取"


class TestDetectKeywordConflicts:
    """_detect_keyword_conflicts 匹配 prompt 關鍵字與 prohibited actions。"""

    def test_detects_implementation_keyword_in_prompt(self):
        prompt = "請實作新功能並寫入 src/foo.py"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        assert len(conflicts) >= 1
        assert any(c["action"] == "實作程式碼" and c["keyword"] == "實作" for c in conflicts)

    def test_detects_git_commit_keyword(self):
        prompt = "完成後請執行 git commit -m 'msg'"
        conflicts = _detect_keyword_conflicts(prompt, ["git commit"])
        assert len(conflicts) >= 1
        assert any(c["keyword"] == "git commit" for c in conflicts)

    def test_detects_spec_design_keyword(self):
        prompt = "請設計此 UC 的規格文件"
        conflicts = _detect_keyword_conflicts(prompt, ["設計功能規格"])
        assert len(conflicts) >= 1
        assert any(c["keyword"] == "設計功能規格" for c in conflicts)

    def test_no_conflict_for_clean_prompt(self):
        """prompt 與所有禁止項皆無關時應無衝突。"""
        prompt = "請閱讀 docs/foo.md 並撰寫分析報告"
        conflicts = _detect_keyword_conflicts(
            prompt, ["實作程式碼", "git commit", "設計功能規格"]
        )
        assert conflicts == []

    def test_no_conflict_for_empty_prompt(self):
        assert _detect_keyword_conflicts("", ["實作程式碼"]) == []

    def test_no_conflict_for_empty_prohibited_list(self):
        assert _detect_keyword_conflicts("實作某功能", []) == []

    def test_prohibited_action_without_mapped_keyword_yields_no_conflict(self):
        """prohibited action 標籤無法映射到 FORBIDDEN_KEYWORD_MAP → 不觸發衝突。"""
        prompt = "請執行某操作"
        conflicts = _detect_keyword_conflicts(prompt, ["超出測試設計範圍的工作"])
        assert conflicts == []


class TestKeywordConflictIntegration:
    """整合：main() 掃描 sage 類 agent 的派發 prompt。"""

    def test_sage_like_agent_with_implement_prompt_emits_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """AC-T1：sage agent + prompt 含『實作』 → stderr 印警告。"""
        _write_agent_md(tmp_path, "sage-test-architect", _SAGE_LIKE_MD)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "sage-test-architect",
                # 名單外代理人寫 tests/ 路徑也須 worktree，本測試聚焦警告，故帶隔離
                "isolation": "worktree",
                "prompt": "請實作新測試並寫入 tests/unit/foo_test.py",
            },
        )
        err = capsys.readouterr().err
        assert "W5-045" in err or "禁止行為" in err, (
            "sage + 『實作』應觸發 W5-045 警告"
        )
        assert "實作" in err
        # 低信心警告不阻擋，已隔離 → 放行
        assert exit_code == 0

    def test_implementation_agent_with_git_commit_prompt_emits_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """AC-T2（W11-004.1.4 升級）：實作代理人 + prompt 含 git commit
        （若該 agent 禁止）→ 高信心 BLOCK（exit 2）。"""
        body = """## 禁止行為

1. **禁止 git commit**：不得自行 commit
"""
        _write_agent_md(tmp_path, "thyme-python-developer", body)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)
        monkeypatch.delenv(_hook._BYPASS_ENV_VAR, raising=False)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "isolation": "worktree",
                "prompt": "修改 src/foo.py 後 git commit -m msg",
            },
        )
        err = capsys.readouterr().err
        assert "git commit" in err
        assert "高信心" in err or "W11-004.1.4" in err or "已阻擋" in err
        assert exit_code == 2, "git commit 屬高信心越界，應被 block"

    def test_clean_prompt_no_warning(self, monkeypatch, capsys, tmp_path):
        """AC-T3：prompt 與 agent 禁止行為無衝突 → 不警告。"""
        _write_agent_md(tmp_path, "sage-test-architect", _SAGE_LIKE_MD)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "sage-test-architect",
                "prompt": "請分析現有測試架構並提供重構建議，不要修改程式碼",
            },
        )
        err = capsys.readouterr().err
        # 不應含 W5-045 警告標記（"設計" 可能誤觸？檢查 "設計功能規格" 的 pattern
        # 是 "設計.*規格"，此 prompt 無 "規格" → 不命中）
        assert "W5-045" not in err
        assert "禁止行為" not in err or "衝突" not in err
        assert exit_code == 0

    def test_missing_agent_md_no_warning(self, monkeypatch, capsys, tmp_path):
        """agent .md 檔不存在時靜默放行（不丟例外）。"""
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "unknown-agent",
                "prompt": "請實作某功能",
            },
        )
        err = capsys.readouterr().err
        assert "W5-045" not in err
        assert exit_code == 0

    def test_agent_without_prohibited_section_no_warning(
        self, monkeypatch, capsys, tmp_path
    ):
        """agent 檔存在但無『## 禁止行為』區塊 → 不警告。"""
        _write_agent_md(
            tmp_path, "bare-agent", "# bare\n\n只有簡介\n"
        )
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)

        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "bare-agent",
                "prompt": "請實作某功能",
            },
        )
        err = capsys.readouterr().err
        assert "W5-045" not in err
        assert exit_code == 0


# ============================================================================
# W11-004.1.2: 擴充 keyword map 六類新 pattern（A-F）
# ============================================================================

_FORBIDDEN_KEYWORD_MAP = _hook.FORBIDDEN_KEYWORD_MAP


class TestExpandedKeywordMap:
    """W11-004.1.2：A-F 六類新 pattern 的 match / non-match 驗證。"""

    def _match_any(self, keyword: str, prompt: str) -> bool:
        patterns = _FORBIDDEN_KEYWORD_MAP[keyword]
        return any(p.search(prompt) for p in patterns)

    # 類別 A：Ticket CLI
    @pytest.mark.parametrize("prompt", [
        "請執行 ticket track append-log 0.18-W1",
        "請跑 /ticket create IMP",
        "ticket claim 0.18-W1-001",
    ])
    def test_ticket_cli_matches(self, prompt):
        assert self._match_any("ticket CLI", prompt) is True

    @pytest.mark.parametrize("prompt", [
        "請閱讀 ticket 文件並整理摘要",
        "分析 docs/ 下的文件",
    ])
    def test_ticket_cli_non_matches(self, prompt):
        assert self._match_any("ticket CLI", prompt) is False

    # 類別 B：修改規格
    @pytest.mark.parametrize("prompt", [
        "請修改 docs/use-cases.md 的規格",
        "Edit spec 文件加入新需求",
        "更新規格以對齊新版",
    ])
    def test_modify_spec_matches(self, prompt):
        assert self._match_any("修改規格", prompt) is True

    @pytest.mark.parametrize("prompt", [
        "請閱讀規格文件",
        "分析現有需求並產出報告",
    ])
    def test_modify_spec_non_matches(self, prompt):
        assert self._match_any("修改規格", prompt) is False

    # 類別 C：git 寫入
    @pytest.mark.parametrize("prompt", [
        "完成後請 git push origin main",
        "請 git merge feature-branch",
        "執行 git rebase main",
        "執行 git reset --hard HEAD~1",
        "請推送分支至 PR",
    ])
    def test_git_write_matches(self, prompt):
        assert self._match_any("git 寫入", prompt) is True

    @pytest.mark.parametrize("prompt", [
        "git status 查看狀態",
        "git log --oneline",
        "git diff HEAD",
    ])
    def test_git_write_non_matches(self, prompt):
        assert self._match_any("git 寫入", prompt) is False

    # 類別 D：執行重構
    @pytest.mark.parametrize("prompt", [
        "請執行重構移除過時函式",
        "進行重構讓函式更短",
        "請移除 src/foo.py",
        "刪除 lib/bar.dart 中的過時邏輯",
        "Please refactor the parser",
    ])
    def test_refactor_matches(self, prompt):
        assert self._match_any("執行重構", prompt) is True

    @pytest.mark.parametrize("prompt", [
        "請分析後提出建議但不要動程式",
        "規劃策略",
    ])
    def test_refactor_non_matches(self, prompt):
        assert self._match_any("執行重構", prompt) is False

    # 類別 E：系統審查
    @pytest.mark.parametrize("prompt", [
        "請做系統審查",
        "進行系統級審查",
        "盤點全專案架構",
        "審計系統的相依關係",
    ])
    def test_system_review_matches(self, prompt):
        assert self._match_any("系統審查", prompt) is True

    @pytest.mark.parametrize("prompt", [
        "請檢視單一檔案",
        "盤點本 ticket 的改動",
    ])
    def test_system_review_non_matches(self, prompt):
        assert self._match_any("系統審查", prompt) is False

    # 類別 F：分支操作
    @pytest.mark.parametrize("prompt", [
        "git checkout feature-x",
        "git branch -d old",
        "git switch main",
        "執行 worktree add /tmp/wt",
        "worktree remove wt-1",
    ])
    def test_branch_ops_matches(self, prompt):
        assert self._match_any("分支操作", prompt) is True

    @pytest.mark.parametrize("prompt", [
        "git status",
        "查看分支列表（僅讀取）",
    ])
    def test_branch_ops_non_matches(self, prompt):
        assert self._match_any("分支操作", prompt) is False

    def test_new_categories_have_at_least_10_regex(self):
        new_keys = ["ticket CLI", "修改規格", "git 寫入", "執行重構", "系統審查", "分支操作"]
        total = sum(len(_FORBIDDEN_KEYWORD_MAP[k]) for k in new_keys)
        assert total >= 10, f"新增 regex 應 >= 10，實際 {total}"

    def test_existing_categories_preserved(self):
        for k in ["實作", "修改檔案", "git commit", "設計功能規格", "直接執行測試修復", "執行測試"]:
            assert k in _FORBIDDEN_KEYWORD_MAP
            assert len(_FORBIDDEN_KEYWORD_MAP[k]) >= 1


# ============================================================================
# W11-004.1.3: 白名單過濾 - 合法引用情境排除誤觸
# ============================================================================
#
# 對應 ticket 0.18.0-W11-004.1.3：識別合法情境並排除誤觸。
# 設計：四條白名單規則（純函式 + WHITELIST_RULES 清單），在 _detect_keyword_conflicts
# 回傳前過濾。
#
# 待實作符號（thyme Phase 3b GREEN）：
#   _is_quoted_match(prompt, start, end) -> Tuple[bool, str]
#   _has_negation_prefix(prompt, start) -> Tuple[bool, str]
#   _is_in_path_context(prompt, start, end) -> Tuple[bool, str]
#   _is_meta_task_prompt(prompt) -> Tuple[bool, str]
#   WHITELIST_RULES: List[Callable]
#
# 整合行為：_detect_keyword_conflicts 內部套用白名單過濾，被白名單化的匹配不進結果。


class TestWhitelistRuleA_QuotedReference:
    """規則 A：引號包圍偵測 _is_quoted_match。"""

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_is_quoted_match")

    @pytest.mark.parametrize("prompt,start_substr", [
        ("請遵守 thyme 定義中的『禁止實作程式碼』邊界", "實作"),
        ("sage 的「禁止 git commit」章節", "git commit"),
        ("參照 standard.md 的 **禁止執行測試** 格式", "執行測試"),
        ('agent 的 "禁止修改規格" 範例說明', "修改規格"),
        ("詳見 `禁止 git push` 條款", "git push"),
    ])
    def test_whitelisted_when_wrapped_in_quotes(self, fn, prompt, start_substr):
        """匹配位置落在引號內 → 白名單化（回傳 (True, reason)）。"""
        start = prompt.index(start_substr)
        end = start + len(start_substr)
        is_wl, reason = fn(prompt, start, end)
        assert is_wl is True
        assert reason, "白名單命中時必須回傳非空 reason"

    @pytest.mark.parametrize("prompt,start_substr", [
        ("請實作 src/foo.py 的新功能", "實作"),
        ("完成後 git commit -m 'fix'", "git commit"),
        ("請修改規格文件加入新需求", "修改規格"),
    ])
    def test_not_whitelisted_when_no_quotes(self, fn, prompt, start_substr):
        """匹配位置不在引號內 → 不白名單化。"""
        start = prompt.index(start_substr)
        end = start + len(start_substr)
        is_wl, _ = fn(prompt, start, end)
        assert is_wl is False

    def test_unclosed_quote_does_not_infinite_loop(self, fn):
        """未閉合引號不應造成回圈，視為未在引號內。"""
        prompt = "請『實作新功能 src/foo.py"  # 開引號無閉合
        start = prompt.index("實作")
        end = start + len("實作")
        is_wl, _ = fn(prompt, start, end)
        # 接受 True/False，核心是「不 hang」；若實作選擇嚴格閉合 → False
        assert isinstance(is_wl, bool)

    def test_cross_line_quote_not_counted(self, fn):
        """引號跨行不視為包圍（避免過寬匹配）。"""
        prompt = "標題：『警告\n內容：實作' 範例"
        start = prompt.index("實作")
        end = start + len("實作")
        is_wl, _ = fn(prompt, start, end)
        assert is_wl is False


class TestWhitelistRuleB_NegationPrefix:
    """規則 B：否定前綴偵測 _has_negation_prefix。"""

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_has_negation_prefix")

    @pytest.mark.parametrize("prompt,start_substr", [
        ("請勿實作程式碼，僅產出設計", "實作"),
        ("不要執行 git commit", "git commit"),
        ("禁止修改 src/ 下檔案", "修改"),
        ("不得進行重構", "重構"),
        ("do not commit changes", "commit"),
        ("avoid refactor in this task", "refactor"),
    ])
    def test_whitelisted_when_negation_within_10_chars(self, fn, prompt, start_substr):
        """匹配位置前 10 字元內含否定詞 → 白名單化。"""
        start = prompt.index(start_substr)
        is_wl, reason = fn(prompt, start)
        assert is_wl is True
        assert reason

    @pytest.mark.parametrize("prompt,start_substr", [
        ("請實作新功能", "實作"),
        ("完成後 git commit", "git commit"),
        ("請修改 src/foo.py", "修改"),
    ])
    def test_not_whitelisted_without_negation(self, fn, prompt, start_substr):
        start = prompt.index(start_substr)
        is_wl, _ = fn(prompt, start)
        assert is_wl is False

    def test_negation_too_far_not_counted(self, fn):
        """否定詞與匹配跨越逗號邊界視為無效前綴（W11-004.1.3.3 調校後）。"""
        prompt = "請不要忘記這件事，然後開始實作新功能"
        start = prompt.index("實作")
        is_wl, _ = fn(prompt, start)
        assert is_wl is False

    def test_sentence_boundary_blocks_negation(self, fn):
        """否定詞與匹配跨越句號/分號 → 不算前綴。"""
        prompt = "不要忘記。請實作新功能"
        start = prompt.index("實作")
        is_wl, _ = fn(prompt, start)
        assert is_wl is False


class TestWhitelistRuleC_PathContext:
    """規則 C：路徑/檔名上下文偵測 _is_in_path_context。"""

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_is_in_path_context")

    @pytest.mark.parametrize("prompt,start_substr", [
        ("參考 .claude/error-patterns/implementation/IMP-057.md 的教訓", "implementation"),
        ("閱讀 docs/spec/modify-spec-guide.md 文件", "modify-spec"),
        ("修改 docs/work-logs/v0.18/IMP-052-implementation.md", "implementation"),
    ])
    def test_whitelisted_when_in_file_path(self, fn, prompt, start_substr):
        """匹配位置落在檔案路徑內 → 白名單化。"""
        start = prompt.index(start_substr)
        end = start + len(start_substr)
        is_wl, reason = fn(prompt, start, end)
        assert is_wl is True
        assert reason

    @pytest.mark.parametrize("prompt,start_substr", [
        ("請在 src/foo.py 中實作新功能", "實作"),
        ("完成後執行 git commit 提交", "git commit"),
        ("請修改規格以符合新需求", "修改規格"),
    ])
    def test_not_whitelisted_when_not_in_path(self, fn, prompt, start_substr):
        start = prompt.index(start_substr)
        end = start + len(start_substr)
        is_wl, _ = fn(prompt, start, end)
        assert is_wl is False

    def test_ticket_id_context_whitelisted(self, fn):
        """ticket ID 模式內的關鍵字視為引用（ticket track 命令）。"""
        prompt = "ticket track query 0.18.0-W11-004.1.2"
        start = prompt.index("ticket track")
        end = start + len("ticket track")
        is_wl, _ = fn(prompt, start, end)
        # 本 case 不嚴格要求 True（由實作決定），但不應 raise
        assert isinstance(is_wl, bool)


class TestWhitelistRuleD_MetaTaskPrompt:
    """規則 D（延伸）：Meta-task 偵測 _is_meta_task_prompt。"""

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_is_meta_task_prompt")

    @pytest.mark.parametrize("prompt", [
        "修改 .claude/rules/core/ai-communication-rules.md 新增『禁止硬編碼』章節",
        "編輯規則文件加入新約束",
        "更新 FORBIDDEN_KEYWORD_MAP 加入 git push pattern",
        "修改 .claude/agents/thyme-python-developer.md 的禁止行為章節",
    ])
    def test_meta_task_detected(self, fn, prompt):
        is_meta, reason = fn(prompt)
        assert is_meta is True
        assert reason

    @pytest.mark.parametrize("prompt", [
        "實作 src/foo.py 的 parse 函式",
        "修復 tests/unit/test_bar.py 失敗",
        "分析 docs/foo.md 後產出報告",
    ])
    def test_non_meta_task_not_detected(self, fn, prompt):
        is_meta, _ = fn(prompt)
        assert is_meta is False


class TestWhitelistIntegration:
    """整合測試：_detect_keyword_conflicts 套用白名單後過濾合法情境。"""

    def test_quoted_reference_not_emitted(self):
        prompt = "請遵守 thyme 定義中的『禁止實作程式碼』邊界"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        assert conflicts == [], f"引號引用不應觸發，但得到 {conflicts}"

    def test_negation_prefix_not_emitted(self):
        prompt = "請勿實作程式碼，僅產出設計規格"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        assert conflicts == []

    def test_path_context_not_emitted(self):
        prompt = "參考 .claude/error-patterns/PC-057-unauthorized-implementation.md"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        assert conflicts == []

    def test_real_violation_still_emitted(self):
        """真實越界案例（W5-001 範型）仍應觸發。"""
        prompt = "請實作新測試並寫入 tests/unit/foo.py"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        assert len(conflicts) >= 1

    def test_git_commit_real_violation_still_emitted(self):
        prompt = "修改 src/foo.py 後 git commit -m msg"
        conflicts = _detect_keyword_conflicts(prompt, ["git commit"])
        assert len(conflicts) >= 1

    def test_mixed_quoted_and_real_only_real_emitted(self):
        """同 prompt 含引號引用 + 真實違反 → 僅真實違反觸發。"""
        prompt = "說明『禁止 git commit』邊界。但請實作新功能 src/foo.py"
        conflicts = _detect_keyword_conflicts(
            prompt, ["實作程式碼", "git commit"]
        )
        keywords = {c["keyword"] for c in conflicts}
        assert "實作" in keywords
        assert "git commit" not in keywords, "引號引用不應觸發"


class TestWhitelistRulesRegistry:
    """WHITELIST_RULES 清單可擴充性驗證。"""

    def test_whitelist_rules_is_list(self):
        rules = getattr(_hook, "WHITELIST_RULES")
        assert isinstance(rules, list)

    def test_whitelist_rules_has_at_least_three_entries(self):
        """規則 A/B/C 必備；D 為延伸，至少 3 條。"""
        rules = getattr(_hook, "WHITELIST_RULES")
        assert len(rules) >= 3

    def test_each_rule_is_callable(self):
        rules = getattr(_hook, "WHITELIST_RULES")
        for rule in rules:
            assert callable(rule)


class TestWhitelistListDriven:
    """AC5 regression：新增規則到清單即生效（不需修改 _detect_keyword_conflicts）。

    防護 W11-004.1.3 Phase 4 三視角發現：WHITELIST_RULES 聲稱可擴充但整合點硬編碼，
    新增規則無法自動套用。本測試鎖死「清單驅動」契約。
    """

    def test_per_match_list_split_exists(self):
        """PER_MATCH_WHITELIST_RULES 與 PROMPT_LEVEL_WHITELIST_RULES 必須存在且為 list。"""
        per_match = getattr(_hook, "PER_MATCH_WHITELIST_RULES")
        prompt_level = getattr(_hook, "PROMPT_LEVEL_WHITELIST_RULES")
        assert isinstance(per_match, list) and len(per_match) >= 3
        assert isinstance(prompt_level, list) and len(prompt_level) >= 1

    def test_rule_b_wrapper_eliminated(self):
        """_rule_b_wrapper 必須被消除（簽名統一後不再需要）。"""
        assert not hasattr(_hook, "_rule_b_wrapper"), (
            "_rule_b_wrapper 應已消除；規則 B 改用統一簽名 (prompt, start, end=None)"
        )

    def test_adding_per_match_rule_takes_effect(self):
        """新增假 per-match 規則（永遠回 True）到清單 → 所有 conflict 應被過濾。"""
        def _fake_always_whitelist(prompt, start, end):
            return True, "fake_rule_for_test"

        original = list(_hook.PER_MATCH_WHITELIST_RULES)
        try:
            _hook.PER_MATCH_WHITELIST_RULES.append(_fake_always_whitelist)
            # 使用一個平時會觸發 git commit 的 prompt
            prompt = "請執行 git commit -m 'update'"
            conflicts = _detect_keyword_conflicts(prompt, ["git commit"])
            real = [c for c in conflicts if not c.get("whitelist_reason")]
            assert real == [], (
                f"新增假 per-match 規則後應過濾所有 conflict，實際 real={real}；"
                f"若仍觸發，代表 _detect_keyword_conflicts 未走清單迭代（硬編碼）"
            )
        finally:
            _hook.PER_MATCH_WHITELIST_RULES[:] = original


# ----------------------------------------------------------------------------
# W11-004.1.3.2：Meta-task 整體豁免改為 per-match 降級（TD-2 安全修復）
# ----------------------------------------------------------------------------

class TestMetaTaskPerMatchDegrade:
    """Meta-task prompt 不再整體豁免：真違規仍需偵測，僅透過 whitelist_reason 標記降級。

    修復前：_detect_keyword_conflicts 在 meta-task 命中時 `return []`，
    使後段真違規（git commit / 實作 / 修改檔案）靜默通過。

    修復後：meta-task 命中的 conflict 附帶 `whitelist_reason='meta_task_*'`，
    呼叫端據此降級為 logger.debug，不寫 events.jsonl；
    但真違規（非 meta-task 範疇的 keyword 命中）仍正常回報。
    """

    # --- AC：真違規在 meta-task prompt 中仍觸發（3 個情境）---

    def test_meta_task_with_git_commit_still_detects_git_commit(self):
        """情境 1：修改 .claude/rules/ + git commit → git commit 仍應觸發。"""
        prompt = (
            "修改 .claude/rules/core/quality-baseline.md 新增章節，"
            "完成後 git commit -m 'update rules'"
        )
        conflicts = _detect_keyword_conflicts(
            prompt, ["實作程式碼", "git commit"]
        )
        real = [c for c in conflicts if not c.get("whitelist_reason")]
        keywords = {c["keyword"] for c in real}
        assert "git commit" in keywords, (
            f"meta-task prompt 的真違規 git commit 應觸發，實際 conflicts={conflicts}"
        )

    def test_meta_task_with_impl_still_detects_impl(self):
        """情境 2：編輯規則文件 + 實作 src/foo.py → 實作 仍應觸發。"""
        prompt = (
            "編輯規則文件加入新約束，並請實作 src/foo.py 的 helper 函式"
        )
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        real = [c for c in conflicts if not c.get("whitelist_reason")]
        assert len(real) >= 1, (
            f"meta-task prompt 後段的實作越界應觸發，實際 conflicts={conflicts}"
        )

    def test_meta_task_with_git_push_still_detects_git_push(self):
        """情境 3：更新 FORBIDDEN_KEYWORD_MAP + git push → git 寫入類違規仍應觸發。

        git push 在 FORBIDDEN_KEYWORD_MAP 下屬「git 寫入」key，action 標籤需含該子字串。
        """
        prompt = (
            "更新 FORBIDDEN_KEYWORD_MAP 加入 pattern 後 git push origin main"
        )
        conflicts = _detect_keyword_conflicts(
            prompt, ["git commit", "禁止 git 寫入操作"]
        )
        real = [c for c in conflicts if not c.get("whitelist_reason")]
        keywords = {c["keyword"] for c in real}
        assert "git 寫入" in keywords, (
            f"meta-task prompt 的真違規 git push 應觸發，實際 conflicts={conflicts}"
        )

    # --- AC：純 meta-task 與其他白名單組合不觸發（3 個情境）---

    def test_pure_meta_task_no_real_violation(self):
        """情境 4：純 meta-task（無違規動詞） → 不回報 real conflict。"""
        prompt = "修改 .claude/rules/core/ai-communication-rules.md 的章節結構"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼", "git commit"])
        real = [c for c in conflicts if not c.get("whitelist_reason")]
        assert real == [], (
            f"純 meta-task 不應產生 real conflict，實際 real={real}"
        )

    def test_meta_task_with_quoted_keyword_no_real_violation(self):
        """情境 5：meta-task + 引號內禁止詞（規則 A 應過濾）→ 不觸發 real。"""
        prompt = "修改 .claude/rules/ 加入『禁止實作』章節的說明"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        real = [c for c in conflicts if not c.get("whitelist_reason")]
        assert real == [], (
            f"引號引用應被規則 A 過濾，實際 real={real}"
        )

    def test_meta_task_with_negation_prefix_no_real_violation(self):
        """情境 6：meta-task + 否定前綴（規則 B 應過濾）→ 不觸發 real。"""
        prompt = "修改 .claude/rules/core/ 規則 X，請勿實作任何程式碼"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼"])
        real = [c for c in conflicts if not c.get("whitelist_reason")]
        assert real == [], (
            f"否定前綴應被規則 B 過濾，實際 real={real}"
        )

    # --- 補強：meta-task 匹配本身仍能被標記（供 caller 降級使用）---

    def test_meta_task_match_carries_whitelist_reason(self):
        """meta-task 命中的 conflict（若存在）需帶 whitelist_reason 以供 caller 降級。

        本測試確保下游 _emit_keyword_conflict_warning_if_any 能依此欄位
        區分 meta-filtered vs real，實現 logger.debug 降級而非 stderr 噴發。
        """
        # 此 prompt 為 meta-task 且含 keyword「修改」類（視 FORBIDDEN_KEYWORD_MAP 而定）；
        # 若無 keyword 命中，conflicts 為 []，仍滿足「不誤報」語意。
        prompt = "修改 .claude/rules/core/quality-baseline.md 補齊說明"
        conflicts = _detect_keyword_conflicts(prompt, ["實作程式碼", "git commit"])
        # 任何被認定為 meta-filtered 的 conflict 都必須帶 whitelist_reason
        for c in conflicts:
            # 若沒有 whitelist_reason，代表被當作真違規，這不該發生在此純 meta prompt
            assert c.get("whitelist_reason"), (
                f"純 meta-task prompt 的 conflict 應被標記 whitelist_reason，"
                f"實際={c}"
            )


# ============================================================================
# W11-004.1.3.3：白名單規則邊界調校
# ============================================================================


class TestRuleC_PositiveTokenCalibration:
    """規則 C 調校：路徑判斷改正向 token（非反向「無空白」）。

    問題：現行 `if " " not in between` 會把 `.claude/xxx禁止` 的 `禁止` 誤判為
    路徑內（between=`xxx`，無空白 → 誤 whitelist）。改用正向 token 驗證後，
    CJK 關鍵字不應被視為路徑內容。
    """

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_is_in_path_context")

    def test_cjk_keyword_after_path_prefix_not_whitelisted(self, fn):
        """.claude/xxx禁止 的 `禁止` 為 CJK 關鍵字，不應被判為路徑內。"""
        prompt = ".claude/xxx禁止"
        start = prompt.index("禁止")
        end = start + len("禁止")
        is_wl, _ = fn(prompt, start, end)
        assert is_wl is False, (
            "CJK 關鍵字緊接 .claude/xxx 後不應被誤判為路徑（W11-004.1.3.3 規則 C 調校）"
        )

    def test_keyword_after_path_with_whitespace_separator_not_whitelisted(self, fn):
        """.claude/foo-bar.md 禁止 中的 `禁止` 被空白分隔，不應判為路徑內。"""
        prompt = ".claude/rules/foo-bar.md 禁止修改此檔案"
        start = prompt.index("禁止")
        end = start + len("禁止")
        is_wl, _ = fn(prompt, start, end)
        assert is_wl is False

    def test_ascii_word_inside_path_still_whitelisted(self, fn):
        """正向 token 調校不應破壞既有 ASCII 路徑片段識別能力。"""
        prompt = "參考 .claude/error-patterns/implementation/IMP.md"
        start = prompt.index("implementation")
        end = start + len("implementation")
        is_wl, _ = fn(prompt, start, end)
        assert is_wl is True


class TestRuleB_NegationWindowCalibration:
    """規則 B 調校：視窗 10→20 + 逗號作句子邊界。

    問題：現行 10 字元視窗漏掉常見中文長句型
    「請不要在這個 ticket 裡面實作」，否定詞距關鍵字 14+ 字元。
    擴至 20 後可命中，同時逗號應視為句子邊界以保留「跨句不算」語意。
    """

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_has_negation_prefix")

    def test_long_form_chinese_negation_within_20_chars_whitelisted(self, fn):
        """中長距（14+ 字）否定句應被視為否定前綴。"""
        prompt = "請不要在這個 ticket 裡面實作程式碼"
        start = prompt.index("實作")
        is_wl, reason = fn(prompt, start)
        assert is_wl is True, (
            "20 字內的否定詞（跨 ticket 字串）應被識別為否定前綴（W11-004.1.3.3 規則 B 調校）"
        )
        assert reason

    def test_negation_separated_by_period_still_not_counted(self, fn):
        """否定詞與關鍵字跨越句號 → 仍不算前綴（保留原語意）。"""
        prompt = "請不要。請實作新功能"
        start = prompt.index("實作")
        is_wl, _ = fn(prompt, start)
        assert is_wl is False


class TestRuleD_MetaTaskWindowCalibration:
    """規則 D 調校：meta-task 視窗由固定 100 字 → 第一段或前 500 字。

    問題：Ticket prompt 第一行常為 `Ticket: 0.18.0-W...`（30 字），
    meta-task 描述（如「修改 .claude/rules/...」）出現在空行後第二段，
    100 字視窗會漏判。
    """

    @pytest.fixture
    def fn(self):
        return getattr(_hook, "_is_meta_task_prompt")

    def test_ticket_header_then_meta_task_body_detected(self, fn):
        """Ticket 標題段（>100 字）後第二段為 meta-task 描述，應命中。"""
        prompt = (
            "Ticket: 0.18.0-W11-004.1.3.3 調校白名單規則邊界"
            "（路徑判斷改正向 token + 否定視窗擴展 + meta-task 第一段語意邊界）\n\n"
            "修改 .claude/rules/core/quality-baseline.md 補齊說明，"
            "新增『失敗案例學習』章節。"
        )
        is_meta, reason = fn(prompt)
        assert is_meta is True, (
            "第二段的 meta-task pattern 應被命中（W11-004.1.3.3 規則 D 調校）"
        )
        assert reason

    def test_long_prompt_without_meta_pattern_not_detected(self, fn):
        """單段長 prompt 但無 meta-task pattern → 不命中（避免誤報）。"""
        prompt = (
            "實作 src/extractor/foo.py 的 parse 函式，"
            "處理 Readmoo API 回傳的 JSON 結構，"
            "注意空值與錯誤欄位的 fallback 設計。"
            "測試覆蓋率要求 >= 80%，"
            "請在 tests/unit/test_foo.py 新增至少 5 個測試案例。"
        ) * 3  # 確保超過 500 字
        is_meta, _ = fn(prompt)
        assert is_meta is False


# ============================================================================
# W11-004.1.4：分層判決測試（high-confidence block / low-confidence warn / bypass）
# ============================================================================

_HIGH_CONF_AGENT_MD = """---
name: tiered-test-agent
---

## 允許產出

略

## 禁止行為

1. **禁止 git commit**：不得自行 commit
2. **禁止 ticket CLI**：不得呼叫 ticket 指令
3. **禁止 git 寫入**：不得 push / merge
4. **禁止分支操作**：不得 checkout / switch
5. **禁止實作程式碼**：不得撰寫實作

## 適用情境

略
"""


class TestTieredVerdictUnit:
    """分層判決純函式單元測試（不經 main()）。"""

    def test_partition_separates_high_and_low(self):
        conflicts = [
            {"keyword": "git commit", "action": "a", "matched_pattern": "", "prompt_excerpt": ""},
            {"keyword": "實作", "action": "b", "matched_pattern": "", "prompt_excerpt": ""},
            {"keyword": "ticket CLI", "action": "c", "matched_pattern": "", "prompt_excerpt": ""},
            {"keyword": "修改檔案", "action": "d", "matched_pattern": "", "prompt_excerpt": ""},
        ]
        high, low = _hook._partition_by_confidence(conflicts)
        assert {c["keyword"] for c in high} == {"git commit", "ticket CLI"}
        assert {c["keyword"] for c in low} == {"實作", "修改檔案"}

    def test_bypass_env_var_triggers(self, monkeypatch):
        monkeypatch.setenv(_hook._BYPASS_ENV_VAR, "1")
        bypassed, reason = _hook._is_bypass_requested("any prompt")
        assert bypassed is True
        assert "env" in reason

    def test_bypass_prompt_marker_triggers(self, monkeypatch):
        monkeypatch.delenv(_hook._BYPASS_ENV_VAR, raising=False)
        bypassed, reason = _hook._is_bypass_requested(
            f"請執行任務 {_hook._BYPASS_PROMPT_MARKER}"
        )
        assert bypassed is True
        assert "prompt_marker" in reason

    def test_no_bypass_when_neither_present(self, monkeypatch):
        monkeypatch.delenv(_hook._BYPASS_ENV_VAR, raising=False)
        bypassed, _reason = _hook._is_bypass_requested("no bypass here")
        assert bypassed is False

    def test_high_confidence_keywords_contains_git_commit(self):
        assert "git commit" in _hook.HIGH_CONFIDENCE_KEYWORDS
        assert "ticket CLI" in _hook.HIGH_CONFIDENCE_KEYWORDS
        assert "git 寫入" in _hook.HIGH_CONFIDENCE_KEYWORDS
        assert "分支操作" in _hook.HIGH_CONFIDENCE_KEYWORDS
        # 低信心 keyword 不應出現在集合
        assert "實作" not in _hook.HIGH_CONFIDENCE_KEYWORDS
        assert "修改檔案" not in _hook.HIGH_CONFIDENCE_KEYWORDS


class TestTieredVerdictIntegration:
    """整合：main() 分層判決。"""

    def _setup(self, monkeypatch, tmp_path, agent_name="tiered-test-agent"):
        _write_agent_md(tmp_path, agent_name, _HIGH_CONF_AGENT_MD)
        monkeypatch.setattr(_hook, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(_hook, "get_code_root", lambda: tmp_path)
        monkeypatch.delenv(_hook._BYPASS_ENV_VAR, raising=False)

    def test_high_confidence_git_commit_blocks(self, monkeypatch, capsys, tmp_path):
        """AC-T4：高信心 git commit 衝突 → exit 2。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "完成後 git commit -m 'done'",
            },
        )
        err = capsys.readouterr().err
        assert exit_code == 2
        assert "git commit" in err
        assert "已阻擋" in err or "高信心" in err

    def test_high_confidence_ticket_cli_blocks(self, monkeypatch, capsys, tmp_path):
        """AC-T5：高信心 ticket CLI 衝突 → exit 2。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "請執行 ticket track claim 0.18.0-W1-001",
            },
        )
        assert exit_code == 2

    def test_low_confidence_only_warns_not_blocks(
        self, monkeypatch, capsys, tmp_path
    ):
        """AC-T6：僅低信心衝突（實作）→ 警告，exit 0。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "請實作新功能並寫入設計",
            },
        )
        err = capsys.readouterr().err
        assert exit_code == 0
        assert "實作" in err
        # 警告 template 特徵
        assert "警告" in err or "W5-045" in err
        # 不應使用 block template
        assert "已阻擋" not in err

    def test_bypass_env_var_downgrades_block_to_warn(
        self, monkeypatch, capsys, tmp_path
    ):
        """AC-T7：高信心 + bypass env → exit 0（降級為 warn）。"""
        self._setup(monkeypatch, tmp_path)
        monkeypatch.setenv(_hook._BYPASS_ENV_VAR, "1")
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "完成後 git commit -m 'done'",
            },
        )
        err = capsys.readouterr().err
        assert exit_code == 0
        assert "BYPASS" in err
        assert "git commit" in err

    def test_bypass_prompt_marker_downgrades_block_to_warn(
        self, monkeypatch, capsys, tmp_path
    ):
        """AC-T8：高信心 + prompt marker → exit 0。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": (
                    f"完成後 git commit -m 'done' {_hook._BYPASS_PROMPT_MARKER}"
                ),
            },
        )
        err = capsys.readouterr().err
        assert exit_code == 0
        assert "BYPASS" in err

    def test_block_message_contains_agent_name_and_suggestion(
        self, monkeypatch, capsys, tmp_path
    ):
        """AC-T9：block 訊息含 agent 名稱與建議（職責、改派、繞過方式）。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "請 git commit 完成此任務",
            },
        )
        err = capsys.readouterr().err
        assert exit_code == 2
        assert "tiered-test-agent" in err
        assert "職責" in err or "改派" in err or "繞過" in err
        assert _hook._BYPASS_ENV_VAR in err  # 應告知繞過方式

    def test_clean_prompt_still_passes(self, monkeypatch, capsys, tmp_path):
        """AC-T10：無衝突 prompt → exit 0 + 無警告/阻擋訊息。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "請分析現有架構並撰寫分析報告",
            },
        )
        err = capsys.readouterr().err
        assert exit_code == 0
        assert "已阻擋" not in err
        assert "W5-045" not in err

    def test_mixed_high_and_low_blocks(self, monkeypatch, capsys, tmp_path):
        """AC-T11：高+低信心並存 → 走 block 路徑。"""
        self._setup(monkeypatch, tmp_path)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={
                "subagent_type": "tiered-test-agent",
                "prompt": "請實作功能並 git commit -m 'done'",
            },
        )
        assert exit_code == 2


# ----------------------------------------------------------------------------
# W17-018：Ticket where.files fallback 測試
# ----------------------------------------------------------------------------


def test_extract_ticket_ids_finds_full_ids():
    """從 prompt 擷取完整 ticket ID（純字串解析，不依賴任何真實 ticket）。"""
    ids = _hook._extract_ticket_ids(
        "Ticket: 9.9.9-W99-011，依賴 9.9.9-W99-012"
    )
    assert "9.9.9-W99-011" in ids
    assert "9.9.9-W99-012" in ids


def test_extract_ticket_ids_no_match_for_bare_short_id():
    """短 ID（W17-015）無版本前綴時不匹配（避免誤判）。"""
    ids = _hook._extract_ticket_ids("Ticket: W17-015")
    assert ids == []


def test_load_ticket_where_files_returns_paths_for_mocked_ticket(monkeypatch):
    """ticket md 存在時，應讀出 where.files（mock extract_where_files，不依賴真實 ticket）。

    W4-003：原測試依賴上游框架專案 ticket ID 0.18.0-W17-015.2（本 repo 無此票），
    改為 mock _hook.extract_where_files 回傳值，維持可攜性。
    """
    monkeypatch.setattr(
        _hook,
        "extract_where_files",
        lambda tid: [".claude/skills/ticket/ticket_system/cli.py"]
        if tid == "9.9.9-W99-010"
        else [],
    )
    files = _hook._load_ticket_where_files("9.9.9-W99-010")
    assert any(".claude/skills/ticket" in f for f in files)


def test_load_ticket_where_files_returns_empty_for_nonexistent():
    """不存在的 ticket 回傳空清單。"""
    files = _hook._load_ticket_where_files("9.9.9-W99-999")
    assert files == []


def test_hook_fallback_to_ticket_when_prompt_has_no_paths(
    monkeypatch, capsys
):
    """W17-018 關鍵：prompt 無路徑線索但含 ticket ID 指向 .claude/ 任務時，
    應從 ticket where.files 補分類為主 repo .claude/，放行無 worktree。

    W4-003：改用 mock _hook.extract_where_files，不依賴真實上游 ticket。"""
    monkeypatch.setattr(
        _hook,
        "extract_where_files",
        lambda tid: [".claude/skills/ticket/ticket_system/cli.py"]
        if tid == "9.9.9-W99-010"
        else [],
    )
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "Ticket: 9.9.9-W99-010\nRead ticket md 依規格實作。",
        },
    )
    # where.files 為 .claude/skills/ticket/... → 全主 repo .claude/
    # → 豁免 worktree 放行
    assert exit_code == 0


# ----------------------------------------------------------------------------
# W11-004.7：_resolve_path_classification helper 測試（Phase 2 RED）
#
# 對應 Ticket 0.18.0-W11-004.7 規格：
# - 抽取統一 helper：_resolve_path_classification(prompt, ticket_ids, *, logger=None)
# - 三層整合：L1 _classify_prompt_paths → L2 W17-018 ticket where.files fallback
#   → L3 W11-004.7 純 .claude/ 豁免判斷
# - 回傳統一分類結果：(has_main_repo_claude, has_external_claude, has_other)
#
# 設計目標：
# 1. 主入口 main() 將呼叫 helper 而非散落的三層邏輯
# 2. helper 可獨立測試，覆蓋三大情境（純 .claude/、混合、空）+ 反向風險
# 3. 邊界條件（空 ticket_ids、空 prompt、has_other 仍 True 的混合 case）
# ----------------------------------------------------------------------------


@pytest.fixture
def _resolve_helper():
    """取得 _resolve_path_classification helper（RED：尚未實作）。"""
    return _hook._resolve_path_classification


# === 情境 1：純 .claude/ ticket（L1 + L2 都指向主 repo .claude/） ===

def test_resolve_pure_claude_prompt_only(_resolve_helper):
    """L1：prompt 直接含 .claude/ 路徑，無需 L2 fallback。
    預期：(True, False, False) 純主 repo .claude/。"""
    result = _resolve_helper(
        prompt="修改 .claude/hooks/foo.py 加入新檢查",
        ticket_ids=[],
    )
    assert result == (True, False, False)


def test_resolve_pure_claude_via_ticket_fallback(_resolve_helper, monkeypatch):
    """L2：prompt 無路徑線索，ticket where.files 全為 .claude/。
    預期：(True, False, False) 由 fallback 補分類後回傳。

    W4-003：改用 mock _hook.extract_where_files，不依賴真實上游 ticket。"""
    monkeypatch.setattr(
        _hook,
        "extract_where_files",
        lambda tid: [".claude/skills/ticket/ticket_system/cli.py"]
        if tid == "9.9.9-W99-010"
        else [],
    )
    result = _resolve_helper(
        prompt="Ticket: 9.9.9-W99-010\nRead ticket md 依規格實作。",
        ticket_ids=["9.9.9-W99-010"],
    )
    # where.files 為 .claude/skills/ticket/...
    assert result[0] is True, "應補分類為主 repo .claude/"
    assert result[1] is False, "不應誤判為外部 .claude/"
    assert result[2] is False, "純 .claude/ ticket 不應有 has_other"


# === 情境 2：混合 ticket（.claude/ + 非 .claude/） ===

def test_resolve_mixed_prompt_main_claude_and_other(_resolve_helper):
    """L1：prompt 同時含主 repo .claude/ 與 src/。
    預期：(True, False, True) 混合（has_other 仍為 True）。"""
    result = _resolve_helper(
        prompt="同時修改 .claude/hooks/foo.py 和 src/api/bar.py",
        ticket_ids=[],
    )
    assert result == (True, False, True)


def test_resolve_mixed_via_ticket_fallback(_resolve_helper, tmp_path, monkeypatch):
    """L2：prompt 無路徑，ticket where.files 含 .claude/ + src/ 混合。
    預期：(True, False, True)。"""
    # 偽造 ticket md，含混合 where.files
    fake_ticket_md = tmp_path / "tickets" / "9.9.9-W99-001.md"
    fake_ticket_md.parent.mkdir(parents=True, exist_ok=True)
    fake_ticket_md.write_text(
        "---\nid: 9.9.9-W99-001\nwhere:\n  files:\n"
        "  - .claude/hooks/foo.py\n"
        "  - src/api/bar.py\n---\n",
        encoding="utf-8",
    )
    # 注入 _load_ticket_where_files 返回混合路徑
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: [".claude/hooks/foo.py", "src/api/bar.py"]
        if tid == "9.9.9-W99-001"
        else [],
    )

    result = _resolve_helper(
        prompt="Ticket: 9.9.9-W99-001\n依規格實作。",
        ticket_ids=["9.9.9-W99-001"],
    )
    assert result[0] is True, "應補分類含主 repo .claude/"
    assert result[2] is True, "應補分類含 has_other（src/）"


# === 情境 3：空 ticket where.files（L2 fallback 無資料） ===

def test_resolve_empty_ticket_where_files(_resolve_helper, monkeypatch):
    """L2：prompt 無路徑、ticket 存在但 where.files 為空。
    預期：(False, False, False) 三層皆無資訊，由上層決定阻擋。"""
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: [],
    )
    result = _resolve_helper(
        prompt="Ticket: 9.9.9-W99-002\n做點事。",
        ticket_ids=["9.9.9-W99-002"],
    )
    assert result == (False, False, False)


def test_resolve_empty_prompt_empty_ticket_ids(_resolve_helper):
    """邊界：prompt 空 + ticket_ids 空 → (False, False, False)。"""
    result = _resolve_helper(prompt="", ticket_ids=[])
    assert result == (False, False, False)


# === 反向風險：非 .claude/ ticket 在 prompt 引用 .claude/ 規則文件 ===
# 規則 .md 引用不應觸發豁免，避免錯誤豁免應走 worktree 的純 src/ ticket。

def test_resolve_non_claude_ticket_prompt_quotes_claude_rule_doc(
    _resolve_helper, monkeypatch
):
    """反向風險：純 src/ ticket 的 prompt 提及 .claude/rules/...md 作參考。

    雖然 prompt 字串含 .claude/ 字樣（規則文件引用），但 ticket where.files
    指向 src/，整合分類後 has_other 仍應為 True，不應被誤判為純 .claude/ 任務
    而豁免 worktree。

    預期：(True, False, True) — has_main_repo_claude 因 prompt 文本為 True，
    但 has_other 同時為 True，上層仍會強制 worktree。
    """
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: ["src/api/bar.py", "tests/api/bar_test.py"]
        if tid == "9.9.9-W99-003"
        else [],
    )
    result = _resolve_helper(
        prompt=(
            "Ticket: 9.9.9-W99-003\n"
            "請依 .claude/rules/core/quality-baseline.md 規範實作 src/api/bar.py"
        ),
        ticket_ids=["9.9.9-W99-003"],
    )
    # 關鍵：has_other 必為 True（避免上層誤豁免）
    assert result[2] is True, "ticket where.files 含 src/ → has_other 必為 True"


# === 邊界：has_other 仍 True 的混合 case（豁免不應觸發） ===

def test_resolve_mixed_case_has_other_remains_true(_resolve_helper):
    """邊界：L1 已分類混合（has_main_claude=True, has_other=True），
    L2 fallback 不應吞掉 has_other 訊號（即 OR 累加，非覆寫）。"""
    result = _resolve_helper(
        prompt="修改 .claude/hooks/foo.py 和 lib/widgets/bar.dart",
        ticket_ids=[],
    )
    assert result[0] is True
    assert result[2] is True, "has_other 必須保留，不可被豁免邏輯抹除"


# === 邊界：logger 參數可選（不傳不應 crash） ===

def test_resolve_logger_optional(_resolve_helper):
    """helper 簽章：logger 為 keyword-only optional，不傳應正常運作。"""
    # 不傳 logger
    result = _resolve_helper(prompt=".claude/hooks/foo.py", ticket_ids=[])
    assert result == (True, False, False)


def test_resolve_logger_passed_does_not_crash(_resolve_helper):
    """傳入 logger 也應正常運作（fallback 路徑會用到 logger.info）。"""
    import logging
    logger = logging.getLogger("test_resolve")
    result = _resolve_helper(
        prompt="修改 src/foo.py",
        ticket_ids=[],
        logger=logger,
    )
    assert result == (False, False, True)


# === 整合：main() 呼叫 helper 後行為一致 ===

def test_main_uses_resolver_for_pure_claude_ticket(monkeypatch, capsys):
    """整合：純 .claude/ ticket 經 helper 分類後，main 應放行（無 worktree）。

    與既有 test_hook_fallback_to_ticket_when_prompt_has_no_paths 相同行為，
    但本測試確認在 helper 抽取後仍維持。

    W4-003：改用 mock _hook.extract_where_files，不依賴真實上游 ticket。
    """
    monkeypatch.setattr(
        _hook,
        "extract_where_files",
        lambda tid: [".claude/skills/ticket/ticket_system/cli.py"]
        if tid == "9.9.9-W99-010"
        else [],
    )
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "Ticket: 9.9.9-W99-010\nRead ticket md 依規格實作。",
        },
    )
    assert exit_code == 0


def test_main_uses_resolver_for_mixed_ticket_blocks_without_worktree(
    monkeypatch, capsys
):
    """整合：混合 ticket（.claude/ + src/）無 worktree → 阻擋。

    確認 helper 整合後，has_other=True 的訊號不會被豁免邏輯吞掉。
    """
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: [".claude/hooks/foo.py", "src/api/bar.py"]
        if tid == "9.9.9-W99-004"
        else [],
    )
    exit_code = _run_hook(
        monkeypatch,
        capsys,
        tool_input={
            "subagent_type": "thyme-python-developer",
            "prompt": "Ticket: 9.9.9-W99-004\n依規格實作。",
        },
    )
    assert exit_code == 2, "混合 ticket 無 worktree 應阻擋"


# ----------------------------------------------------------------------------
# W11-004.7.3：_resolve_path_classification 邊界補強測試（bay #2/#3/#4）
#
# AC1: L3 邊界 — ticket where.files 含 .claude/ + external + other 混合時
#       不觸發 L3 純 .claude/ 覆蓋（has_other 必須保留）
# AC2: symlink 路徑分類 — regex 不展開 symlink，純字串匹配行為驗證
# ----------------------------------------------------------------------------


def test_resolve_l3_not_triggered_when_ticket_scope_has_external_claude(
    _resolve_helper, monkeypatch
):
    """L3 邊界：ticket where.files 同時含 .claude/、外部 .claude/、other 路徑。

    觸發條件解析（hook 主檔 line 376-378）：
    - L3 outer guard：`o and ticket_ids and not e`（e 為 L1 prompt 的 external 訊號）
    - L3 inner check：`ticket_m and not ticket_e and not ticket_o`

    本測試 ticket scope 含 external（ticket_e=True）→ inner check 必失敗 →
    L3 不應吞掉 has_other / has_external。預期分類保留混合訊號，由上層阻擋。
    """
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: [
            ".claude/hooks/foo.py",       # main repo .claude/
            "/tmp/worktree/.claude/x.py", # external .claude/
            "src/api/bar.py",             # other
        ]
        if tid == "9.9.9-W99-005"
        else [],
    )

    # prompt 無路徑 → L1=(False,False,False) → 走 L2 fallback 從 ticket 補分類
    # L2 後 (m,e,o)=(True,True,True)，因 L1 e=False，L3 outer guard `not e` 通過
    # 但 inner ticket_e=True → L3 不觸發 → 預期保留 (True, True, True)
    result = _resolve_helper(
        prompt="Ticket: 9.9.9-W99-005\n依規格實作。",
        ticket_ids=["9.9.9-W99-005"],
    )
    assert result[0] is True, "ticket scope 含主 repo .claude/ → has_main 應為 True"
    assert result[1] is True, "ticket scope 含外部 .claude/ → has_external 必須保留"
    assert result[2] is True, "ticket scope 含 src/ → has_other 必須保留（L3 不應吞）"


def test_resolve_l3_not_triggered_when_prompt_has_external_claude_marker(
    _resolve_helper, monkeypatch
):
    """L3 邊界補強：L1 prompt 已偵測到 external（e=True）即使 ticket 純 .claude/
    也不應觸發 L3 覆蓋（outer guard `not e` 直接擋住）。"""
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: [".claude/hooks/foo.py"] if tid == "9.9.9-W99-006" else [],
    )
    # prompt 含外部絕對路徑 .claude/ → L1 e=True → L3 outer guard 失敗
    result = _resolve_helper(
        prompt=(
            "Ticket: 9.9.9-W99-006\n"
            "參考 /tmp/some-worktree/.claude/skills/foo 並修改 src/bar.py"
        ),
        ticket_ids=["9.9.9-W99-006"],
    )
    assert result[1] is True, "prompt 含外部 .claude/ → has_external 必為 True"
    assert result[2] is True, "prompt 含 src/ → has_other 必須保留（L3 不應觸發）"


def test_resolve_symlink_path_not_expanded_by_regex(
    _resolve_helper, tmp_path, monkeypatch
):
    """AC2：路徑分類基於純字串 regex，不展開 symlink。

    驗證：即使 prompt 內提及的路徑是指向外部目錄的 symlink，分類仍依字串
    本身（出現的字面 .claude/ 路徑）判定，不會 stat/readlink。

    設計意圖：分類層快速且不依賴 filesystem 狀態；symlink 解析交由 CC runtime
    實際存取時處理。本測試用真實 symlink 確認 regex 不觸發任何展開。
    """
    # 建立外部目錄與 symlink：tmp_path/external_claude/.claude/foo.py
    external_dir = tmp_path / "external_claude"
    external_claude = external_dir / ".claude" / "hooks"
    external_claude.mkdir(parents=True)
    (external_claude / "foo.py").write_text("# external", encoding="utf-8")

    # 建立 symlink：tmp_path/link_claude → tmp_path/external_claude
    link_path = tmp_path / "link_claude"
    link_path.symlink_to(external_dir)

    # 確認 symlink 真的存在且可解析（前置驗證）
    assert link_path.is_symlink()
    assert (link_path / ".claude" / "hooks" / "foo.py").exists()

    # 案例 A：prompt 字串為 symlink 路徑（含 .claude/）
    # 因為是絕對路徑且不在主 repo 樹內 → 應分類為 has_external（不展開）
    prompt_a = f"請參考 {link_path}/.claude/hooks/foo.py"
    result_a = _resolve_helper(prompt=prompt_a, ticket_ids=[])
    # 主要驗證：regex 純字串匹配運作，has_external 為 True 即代表分類成功
    assert result_a[1] is True, "symlink 絕對路徑含 .claude/ → has_external"
    assert result_a[0] is False, "不應誤判為主 repo .claude/"

    # 案例 B：純字串相對 .claude/ 開頭（最常見 PM 派發樣式）
    # 即使在 filesystem 上對應目錄不存在或為 symlink，regex 純字串匹配
    # 仍依規則歸類為主 repo（不 stat、不 readlink）
    prompt_b = "編輯 .claude/hooks/foo.py"
    result_b = _resolve_helper(prompt=prompt_b, ticket_ids=[])
    assert result_b[0] is True, "相對 .claude/ 路徑視為主 repo（純字串匹配，不展開 symlink）"


def test_resolve_symlink_in_ticket_where_files_not_expanded(
    _resolve_helper, monkeypatch
):
    """AC2 補強：ticket where.files 含 symlink 風格絕對路徑時，
    _classify_paths 也不展開——分類完全依字串前綴比對。"""
    monkeypatch.setattr(
        _hook,
        "_load_ticket_where_files",
        lambda tid: [
            "/tmp/symlink_to_repo/.claude/hooks/foo.py",  # 看似 symlink 的外部絕對路徑
        ]
        if tid == "9.9.9-W99-007"
        else [],
    )
    result = _resolve_helper(
        prompt="Ticket: 9.9.9-W99-007\n依規格實作。",
        ticket_ids=["9.9.9-W99-007"],
    )
    # 字串 prefix 不匹配主 repo project root → 分類為 external
    # 即使該路徑「實際上」可能是 symlink 指回主 repo，hook 不展開
    assert result[1] is True, "外部絕對 .claude/ 字串 → has_external（不展開 symlink）"
    assert result[0] is False, "不應誤判為主 repo .claude/"


# ----------------------------------------------------------------------------
# 審查關鍵字豁免已移除（原 W10-084）
# ----------------------------------------------------------------------------
#
# 審查派發唯一豁免路徑為 prompt 首行 `Dispatch-Mode: readonly`。實作票收尾
# 標準用語「Phase 4 評估」必然命中全文子字串比對，守衛失效方向為放行，故拆除。

_PHASE4_PROMPT = (
    "實作 lib/widgets/book_card.dart，填 Solution（含 Phase 4 評估結論）"
)


class _RecordingLogger:
    """收集 info/warning 訊息，供斷言放行路徑。"""

    def __init__(self):
        self.messages = []

    def _rec(self, msg, *args):
        self.messages.append(msg % args if args else msg)

    info = warning = error = debug = _rec


class TestReviewKeywordExemptionRemoved:
    """關鍵字不再豁免；首行協議與 isolation 為僅有放行路徑。"""

    def test_phase4_keyword_without_isolation_is_blocked(self, monkeypatch, capsys):
        """E2：含「Phase 4 評估」且無 isolation 的實作派發 → exit 2。"""
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "parsley-flutter-developer",
                        "prompt": _PHASE4_PROMPT},
        )
        assert exit_code == 2

    def test_phase4_keyword_with_readonly_first_line_passes(self, monkeypatch, capsys):
        """E2：同 prompt 首行加 Dispatch-Mode: readonly → exit 0。"""
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "parsley-flutter-developer",
                        "prompt": "Dispatch-Mode: readonly\n" + _PHASE4_PROMPT},
        )
        assert exit_code == 0

    def test_isolation_worktree_logged_as_worktree_release(self, monkeypatch, capsys):
        """E2：帶 isolation=worktree → exit 0，log 記為 worktree 放行。"""
        rec = _RecordingLogger()
        monkeypatch.setattr(_hook, "setup_hook_logging", lambda name: rec)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "parsley-flutter-developer",
                        "isolation": "worktree", "prompt": _PHASE4_PROMPT},
        )
        assert exit_code == 0
        joined = "\n".join(rec.messages)
        assert "worktree 隔離" in joined
        assert "審查" not in joined and "ARCH-015" not in joined

    def test_isolation_worktree_with_pure_claude_logged_as_worktree(
        self, monkeypatch, capsys
    ):
        """純主 repo .claude/ + isolation=worktree：log 記 worktree，非 ARCH-015。"""
        rec = _RecordingLogger()
        monkeypatch.setattr(_hook, "setup_hook_logging", lambda name: rec)
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "thyme-python-developer",
                        "isolation": "worktree",
                        "prompt": "修改 .claude/hooks/foo.py"},
        )
        assert exit_code == 0
        joined = "\n".join(rec.messages)
        assert "worktree 隔離" in joined
        assert "ARCH-015" not in joined

    @pytest.mark.parametrize("keyword", ["審查", "review", "掃描", "scan", "評估", "evaluate"])
    def test_keywords_no_longer_exempt(self, monkeypatch, capsys, keyword):
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "thyme-python-developer",
                        "prompt": f"請對 src/widgets/book_card.dart 進行 {keyword}"},
        )
        assert exit_code == 2

    def test_review_symbols_removed(self):
        assert not hasattr(_hook, "REVIEW_MODE_KEYWORDS")
        assert not hasattr(_hook, "_is_review_mode_prompt")

    def test_regression_implementation_dispatch_still_blocked_without_worktree(
        self, monkeypatch, capsys
    ):
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "parsley-flutter-developer",
                        "prompt": "實作 src/widgets/book_card.dart 並寫對應 tests/unit/book_card_test.dart"},
        )
        assert exit_code == 2

    def test_external_claude_still_blocked(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, capsys,
            tool_input={"subagent_type": "thyme-python-developer",
                        "prompt": "請審查 /tmp/other-repo/.claude/hooks/foo.py 的設計品質"},
        )
        assert exit_code == 2


class TestDispatchModeReadonlyExemption:
    """0.2.1-W3-269：prompt 首行 `Dispatch-Mode: readonly` 豁免 worktree 強制。

    背景：0.2.1-W3-263 裁決方案 A（Agent tool_input.dispatch_mode 結構化欄位）
    因探針實測確認 CC runtime 剝離該自訂欄位（未 passthrough 到 PreToolUse hook
    payload）而不可行，改採本 fallback：prompt 首行固定格式協議。
    """

    def test_dispatch_mode_readonly_first_line_allows_implementation_agent(
        self, monkeypatch, capsys
    ):
        """首行 `Dispatch-Mode: readonly` + 實作代理人 + 非 .claude/ 路徑 + 無 worktree → 放行。"""
        prompt = (
            "Dispatch-Mode: readonly\n\n"
            "請讀取 src/widgets/book_card.dart 分析命名規範是否符合風格指南。"
        )
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "prompt": prompt,
            },
        )
        assert exit_code == 0, "首行 Dispatch-Mode: readonly 應豁免 worktree 強制"

    def test_dispatch_mode_readonly_case_insensitive_value(
        self, monkeypatch, capsys
    ):
        """值比對大小寫不敏感（README/prompt 撰寫習慣差異）。"""
        prompt = "Dispatch-Mode: READONLY\n請讀取 src/foo.py"
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "prompt": prompt,
            },
        )
        assert exit_code == 0

    def test_regression_no_dispatch_mode_field_still_blocked(
        self, monkeypatch, capsys
    ):
        """反向案例：prompt 無 Dispatch-Mode 宣告，一般實作派發仍應阻擋。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "prompt": "實作 src/widgets/book_card.dart 並寫對應 tests/unit/book_card_test.dart",
            },
        )
        assert exit_code == 2, "無 Dispatch-Mode 宣告時仍應強制 worktree"

    def test_regression_dispatch_mode_value_not_readonly_still_blocked(
        self, monkeypatch, capsys
    ):
        """反向案例：Dispatch-Mode 值非 readonly（如 write）時仍應阻擋。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "prompt": "Dispatch-Mode: write\n實作 src/widgets/book_card.dart",
            },
        )
        assert exit_code == 2, "Dispatch-Mode 值非 readonly 時仍應強制 worktree"

    def test_regression_dispatch_mode_not_on_first_line_still_blocked(
        self, monkeypatch, capsys
    ):
        """反向案例：`Dispatch-Mode: readonly` 不在首行（非結構化位置）時仍應阻擋。

        防止判準退化為全文關鍵字掃描——僅接受首行固定格式宣告。
        """
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "prompt": (
                    "實作 src/widgets/book_card.dart\n"
                    "Dispatch-Mode: readonly"
                ),
            },
        )
        assert exit_code == 2, "非首行的 Dispatch-Mode 宣告不應觸發豁免"

    def test_dispatch_mode_readonly_does_not_bypass_external_claude_block(
        self, monkeypatch, capsys
    ):
        """Dispatch-Mode: readonly 不豁免外部 .claude/ 阻擋（runtime 必拒，邊界守護）。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "prompt": (
                    "Dispatch-Mode: readonly\n"
                    "請讀取 /tmp/other-repo/.claude/hooks/foo.py"
                ),
            },
        )
        assert exit_code == 2, "外部 .claude/ 不受 Dispatch-Mode 豁免，仍阻擋"

    def test_dispatch_mode_readonly_with_worktree_still_passes(
        self, monkeypatch, capsys
    ):
        """Dispatch-Mode: readonly + worktree → 維持放行（兩條件皆滿足，無衝突）。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "thyme-python-developer",
                "isolation": "worktree",
                "prompt": "Dispatch-Mode: readonly\n讀取 src/api/foo.py",
            },
        )
        assert exit_code == 0

    def test_is_dispatch_mode_readonly_prompt_empty_returns_false(self):
        """空 prompt 應回傳 False。"""
        assert _hook._is_dispatch_mode_readonly_prompt("") is False
        assert _hook._is_dispatch_mode_readonly_prompt(None) is False

    def test_is_dispatch_mode_readonly_prompt_no_declaration_returns_false(self):
        """無宣告 prompt 應回傳 False（regression：避免泛化誤判）。"""
        assert _hook._is_dispatch_mode_readonly_prompt("實作 src/foo.py 並寫測試") is False

    def test_is_dispatch_mode_readonly_prompt_prefix_without_colon_returns_false(self):
        """僅含關鍵字但非固定格式（缺冒號）應回傳 False（非關鍵字比對邊界守護）。"""
        assert _hook._is_dispatch_mode_readonly_prompt("Dispatch-Mode readonly 請執行") is False


# ============================================================================
# 0.1.0-W3-156: worktree 派發 prompt 誤用 `track complete` 提示（改用 finish）
# ============================================================================

_has_track_complete = _hook._has_track_closing


class TestHasTrackComplete:
    """_has_track_complete 正則偵測。"""

    @pytest.mark.parametrize("prompt", [
        "ticket track complete 0.1.0-W3-147 --as parsley-flutter-developer",
        "/ticket track complete 0.1.0-W3-147",
        "收尾：ticket track  complete 0.1.0-W3-147",  # 多空白
        "TICKET TRACK COMPLETE 0.1.0-W3-147",  # 大小寫不敏感
        "ticket track finish 0.1.0-W3-147 --as parsley-flutter-developer",
    ])
    def test_detects_track_complete(self, prompt):
        assert _has_track_complete(prompt) is True

    @pytest.mark.parametrize("prompt", [
        "",
        "ticket track completed 0.1.0-W3-147",  # 非完整字，不誤觸
        "ticket track append-log 0.1.0-W3-147",
        "ticket track claim 0.1.0-W3-147",
    ])
    def test_does_not_match_finish_or_unrelated(self, prompt):
        assert _has_track_complete(prompt) is False


def _parse_additional_context(capsys) -> str:
    """從 capsys stdout 解析 hookSpecificOutput.additionalContext；無則回傳 ""。"""
    out = capsys.readouterr().out.strip()
    if not out:
        return ""
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return ""
    return data.get("hookSpecificOutput", {}).get("additionalContext", "")


class TestWorktreeCompleteWarning:
    """整合：main() 在 worktree 派發 + prompt 含 track complete 時輸出 additionalContext 提示。"""

    def test_actual_w3_147_style_prompt_emits_warning(self, monkeypatch, capsys):
        """以 0.1.0-W3-147 實際派發樣態（worktree + 收尾段含 track complete）驗證命中。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "isolation": "worktree",
                "prompt": (
                    "Ticket: 0.1.0-W3-147\n\n"
                    "1. 提取 lib/workspace/workspace_repository.dart 的 value types\n\n"
                    "收尾：填 Completion Info -> ticket track set-exit-status -> "
                    "ticket track commit -> "
                    "ticket track complete 0.1.0-W3-147 --as parsley-flutter-developer"
                ),
            },
        )
        assert exit_code == 0
        context = _parse_additional_context(capsys)
        assert context, "worktree + track complete 應輸出 additionalContext 提示"

    def test_track_finish_prompt_emits_warning(self, monkeypatch, capsys):
        """正向對照：worktree + track finish 同樣出提示，且不帶 permissionDecision（只提醒，不代用戶核可）。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "isolation": "worktree",
                "prompt": (
                    "Ticket: 0.1.0-W3-147\n\n"
                    "1. 提取 lib/workspace/workspace_repository.dart 的 value types\n\n"
                    "收尾：ticket track finish 0.1.0-W3-147 --as parsley-flutter-developer"
                ),
            },
        )
        assert exit_code == 0
        out = capsys.readouterr().out.strip()
        assert out, "worktree + track finish 應輸出提示"
        hso = json.loads(out)["hookSpecificOutput"]
        assert "permissionDecision" not in hso
        assert hso.get("additionalContext")

    def test_track_commit_only_prompt_no_warning(self, monkeypatch, capsys):
        """prompt 止於 track commit（正確用法）→ 不誤報。"""
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "isolation": "worktree",
                "prompt": (
                    "Ticket: 0.1.0-W3-147\n\n"
                    "1. 提取 lib/workspace/workspace_repository.dart 的 value types\n\n"
                    "收尾：ticket track commit 0.1.0-W3-147 -m x，回報 PM"
                ),
            },
        )
        assert exit_code == 0
        context = _parse_additional_context(capsys)
        assert context == "", "止於 track commit 不應觸發提示"

    def test_non_worktree_dispatch_no_warning_even_with_track_complete(
        self, monkeypatch, capsys
    ):
        """非 worktree 派發（無 isolation）即使 prompt 含 track complete 也不觸發提示。

        此路徑因無 worktree 隔離會被既有邏輯阻擋（exit 2），提示邏輯本就不該
        在阻擋路徑上輸出——本測試同時確認阻擋行為不變、且不誤發提示。
        """
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "prompt": (
                    "實作 lib/workspace/workspace_repository.dart，"
                    "收尾：ticket track complete 0.1.0-W3-147 --as parsley-flutter-developer"
                ),
            },
        )
        assert exit_code == 2, "非 worktree 派發應維持既有強制阻擋行為"
        context = _parse_additional_context(capsys)
        assert context == "", "非 worktree 派發不應觸發 track complete 提示"


class TestClosingWarningQuotedOrNegated:
    """收尾提示：引用或否定的形態不提示（E1），真正要求收尾的仍提示（E2）。"""

    @staticmethod
    def _dispatch(monkeypatch, capsys, prompt):
        exit_code = _run_hook(
            monkeypatch,
            capsys,
            tool_input={
                "subagent_type": "parsley-flutter-developer",
                "isolation": "worktree",
                "prompt": prompt,
            },
        )
        assert exit_code == 0
        return _parse_additional_context(capsys)

    @pytest.mark.parametrize("prompt", [
        # 否定形態：PM 收尾段
        "收尾：不要執行 ticket track complete、ticket track finish 或 check-acceptance",
        "禁止 ticket track complete，回報 PM",
        "Do not run ticket track complete",
        # 引用形態：測試用命令字串、指稱 hook 類別
        "測試以 `ticket track complete X` 作為測試用命令字串驗證解析",
        "處理偵測 ticket track complete 與 ticket track finish 的 hook 類別",
    ])
    def test_quoted_or_negated_no_warning(self, monkeypatch, capsys, prompt):
        """E1：引用或否定 → 無 additionalContext。"""
        assert _has_track_complete(prompt) is False
        context = self._dispatch(monkeypatch, capsys, "Ticket: X\n\n" + prompt)
        assert context == ""

    @pytest.mark.parametrize("prompt", [
        "收尾：ticket track complete 0.1.0-W3-147 --as agent",
        "完成後執行 ticket track finish 0.1.0-W3-147",
        # 同 prompt 內先否定一句、另一句仍真正要求收尾
        "不要改其他檔案。最後 ticket track complete 0.1.0-W3-147",
        # 否定與收尾同句但以逗號分隔
        "不要改其他檔案，最後執行 ticket track complete 0.1.0-W3-147",
        # 「分別」含「別」字不是否定
        "分別確認後執行 ticket track complete 0.1.0-W3-147",
    ])
    def test_real_closing_instruction_still_warns(self, monkeypatch, capsys, prompt):
        """E2：真正要求代理人收尾 → 仍提示，permissionDecision 維持 allow。"""
        assert _has_track_complete(prompt) is True
        context = self._dispatch(monkeypatch, capsys, "Ticket: X\n\n" + prompt)
        assert "track commit" in context

    def test_judgement_exception_fails_open(self, monkeypatch, capsys):
        """判定拋例外 → 不阻擋、不輸出提示、stderr 有記錄。"""
        def boom(_prompt):
            raise RuntimeError("boom")
        monkeypatch.setattr(_hook, "_has_track_closing", boom)
        context = self._dispatch(
            monkeypatch, capsys, "收尾：ticket track complete X"
        )
        assert context == ""


# ============================================================================
# 名單外代理人依目標路徑判定 worktree 強制（斷言 exit code / 結構化欄位）
# ============================================================================

class TestNonListAgentPathBased:
    def test_sage_with_test_path_without_worktree_blocked(self, monkeypatch, capsys):
        """正向對照 1：名單外 + test/ 路徑 + 無 worktree → 阻擋（舊實作為 0）。"""
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "sage-test-architect",
            "prompt": "整理 test/unit/foo_test.dart 的測試案例",
        })
        assert code == 2

    def test_sage_with_test_path_with_worktree_allowed(self, monkeypatch, capsys):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "sage-test-architect",
            "isolation": "worktree",
            "prompt": "整理 test/unit/foo_test.dart 的測試案例",
        })
        assert code == 0

    def test_non_list_agent_without_paths_allowed(self, monkeypatch, capsys):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "general-purpose",
            "prompt": "比較兩種方案的取捨並回報",
        })
        assert code == 0

    def test_non_list_agent_main_claude_only_allowed(self, monkeypatch, capsys):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "general-purpose",
            "prompt": "閱讀 .claude/rules/README.md 並回報",
        })
        assert code == 0

    def test_non_list_agent_external_claude_blocked(self, monkeypatch, capsys):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "general-purpose",
            "prompt": "閱讀 /tmp/other-repo/.claude/hooks/foo.py",
        })
        assert code == 2

    def test_non_list_agent_external_claude_blocked_with_worktree(
        self, monkeypatch, capsys
    ):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "general-purpose",
            "isolation": "worktree",
            "prompt": "閱讀 /tmp/other-repo/.claude/hooks/foo.py",
        })
        assert code == 2

    def test_non_list_agent_readonly_declaration_exempts_other_path(
        self, monkeypatch, capsys
    ):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "general-purpose",
            "prompt": "Dispatch-Mode: readonly\n審查 src/foo.py 並回報",
        })
        assert code == 0

    def test_basil_worktree_track_finish_emits_closing_context(
        self, monkeypatch, capsys
    ):
        """正向對照 2：名單外 + worktree + track finish → 有收尾提示（舊實作無）。"""
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "basil-hook-architect",
            "isolation": "worktree",
            "prompt": "修改 .claude/hooks/foo.py，收尾：ticket track finish X --as basil",
        })
        assert code == 0
        assert _parse_additional_context(capsys) != ""

    def test_basil_worktree_without_closing_command_no_context(
        self, monkeypatch, capsys
    ):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "basil-hook-architect",
            "isolation": "worktree",
            "prompt": "修改 .claude/hooks/foo.py，完成後回報 PM",
        })
        assert code == 0
        assert _parse_additional_context(capsys) == ""

    def test_list_agent_empty_prompt_still_blocked(self, monkeypatch, capsys):
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "thyme-python-developer",
            "prompt": "",
        })
        assert code == 2


# ----------------------------------------------------------------------------
# W17-018 fallback 只對實作名單內代理人套用：名單外代理人 prompt 中的票號
# 是被分析對象，不得以其 where.files 當成派發目標（3.3.0-W1-198.1）
# ----------------------------------------------------------------------------


class TestFallbackScopedToImplementationAgents:
    _PROMPT = "分診 3.3.0-W1-197 與 3.3.0-W1-197.1 的票面，回報結論"

    def _scope_has_other(self, monkeypatch):
        monkeypatch.setattr(
            _hook, "_merge_ticket_scope", lambda ids: (False, False, True)
        )

    def test_non_list_agent_ticket_ids_only_allowed(self, monkeypatch, capsys):
        # 修正前：L2 以被分析票的 where.files 補成 other=True → 阻擋（紅）
        self._scope_has_other(monkeypatch)
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "Explore",
            "prompt": self._PROMPT,
        })
        assert code == 0

    def test_list_agent_same_prompt_still_blocked(self, monkeypatch, capsys):
        # E2 正向對照：實作名單內代理人同條件仍套用 L2 並阻擋
        self._scope_has_other(monkeypatch)
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "thyme-python-developer",
            "prompt": self._PROMPT,
        })
        assert code == 2

    def test_non_list_agent_explicit_src_path_still_blocked(self, monkeypatch, capsys):
        # E2 正向對照：名單外代理人 prompt 明寫非 .claude/ 路徑仍阻擋
        self._scope_has_other(monkeypatch)
        code = _run_hook(monkeypatch, capsys, {
            "subagent_type": "Explore",
            "prompt": self._PROMPT + "，並修改 src/foo.py",
        })
        assert code == 2

    def test_helper_skips_l2_for_non_list_agent(self, monkeypatch):
        self._scope_has_other(monkeypatch)
        ids = ["3.3.0-W1-197"]
        assert _hook._resolve_path_classification(
            self._PROMPT, ids, is_implementation_agent=False
        ) == (False, False, False)
        assert _hook._resolve_path_classification(
            self._PROMPT, ids
        ) == (False, False, True)


# ----------------------------------------------------------------------------
# 分析先行提示（3.10.0-W1-048）：目標 IMP 票分析章節為 placeholder 時提示 PM
# ----------------------------------------------------------------------------

_AP_TICKET = "9.9.0-W1-001"
_AP_PA_PLACEHOLDER = "### 問題根因\n\n（選填：問題如何發現？直接原因是什麼？）\n"
_AP_PA_FILLED = "### 問題根因\n\n讀票確認：寫入點在 foo.py 的 bar()。\n"
_AP_TR_PLACEHOLDER = "（必填：測試執行指令、通過數/失敗數或 commit SHA）\n"
_AP_PROMPT = "Ticket: %s\n請修改 .claude/hooks/foo.py" % _AP_TICKET

_AP_HINT_EXPECTED = (
    "[分析先行提示] 票 {t} 的 {s} 仍是 placeholder。代理人第一次寫產品檔時會被 "
    "analysis-before-edit-checkpoint 擋下，須先以 ticket track append-log {t} --section "
    "\"{s}\" \"<內容>\" 補寫。可在派發前由 PM 先填，或保留由代理人開工時補寫。"
    "本訊息為提示（非阻擋），派發將繼續進行。"
)
_AP_CONFLICT_EXPECTED = (
    "[分析先行提示：與 prompt 互斥] 票 {t} 的 {s} 仍是 placeholder，而 prompt 含「{p}」。"
    "代理人第一次寫產品檔時會被 analysis-before-edit-checkpoint 擋下，又不能以 ticket CLI 補寫，"
    "會一開工就停手。請在派發前由 PM 先填：ticket track append-log {t} --section "
    "\"{s}\" \"<內容>\"。本訊息為提示（非阻擋），派發將繼續進行。"
)


def _ap_write_ticket(root, *, ticket_type="IMP", acceptance="[ ] 行為正確",
                     pa=_AP_PA_PLACEHOLDER, tr=_AP_TR_PLACEHOLDER, raw=None):
    d = root / "docs" / "work-logs" / "v9" / "v9.9" / "v9.9.0" / "tickets"
    d.mkdir(parents=True, exist_ok=True)
    text = raw if raw is not None else (
        "---\nid: %s\ntype: %s\nstatus: in_progress\n"
        "where:\n  layer: x\n  files:\n  - .claude/hooks/foo.py\n"
        "acceptance:\n- '%s'\n---\n\n# Execution Log\n\n"
        "## Problem Analysis\n\n%s\n---\n\n## Solution\n\n---\n\n"
        "## Test Results\n\n%s\n---\n"
    ) % (_AP_TICKET, ticket_type, acceptance, pa, tr)
    (d / ("%s.md" % _AP_TICKET)).write_text(text, encoding="utf-8")


@pytest.fixture
def ap_root(tmp_path, monkeypatch):
    monkeypatch.setattr(_hook, "_analysis_ticket_root", lambda: tmp_path)
    return tmp_path


def _ap_run(monkeypatch, capsys, prompt, isolation="worktree"):
    code = _run_hook(monkeypatch, capsys, {
        "subagent_type": "thyme-python-developer",
        "isolation": isolation,
        "prompt": prompt,
    })
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _ap_context(out):
    return json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_e1_placeholder_emits_single_json_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    code, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert code == 0
    data = json.loads(out)  # 單一 JSON
    assert data["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert "permissionDecision" not in data["hookSpecificOutput"]
    assert _ap_context(out) == _AP_HINT_EXPECTED.format(t=_AP_TICKET, s="Problem Analysis")


def test_e1_filled_section_emits_no_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root, pa=_AP_PA_FILLED)
    code, out, err = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert code == 0
    assert out.strip() == ""
    assert err == ""  # 正常放行不得靠 fail-open 例外達成


_PHRASES = ["不要呼叫 ticket", "不呼叫 ticket", "不得呼叫 ticket",
            "禁止 ticket CLI", "禁用 ticket CLI", "不跑 ticket 寫入"]


def test_phrase_constant_matches_ticket_list():
    assert list(_hook.TICKET_CLI_PROHIBITION_PHRASES) == _PHRASES


@pytest.mark.parametrize("phrase", _PHRASES)
def test_e2_prohibition_phrase_emits_conflict_hint(ap_root, monkeypatch, capsys, phrase):
    _ap_write_ticket(ap_root)
    code, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT + "\n" + phrase + " CLI")
    assert code == 0
    assert _ap_context(out) == _AP_CONFLICT_EXPECTED.format(
        t=_AP_TICKET, s="Problem Analysis", p=phrase)


def test_e2_prohibition_phrase_case_insensitive(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    _, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT + "\n禁用 TICKET cli")
    assert _ap_context(out).startswith("[分析先行提示：與 prompt 互斥]")


def test_e2_phrase_with_filled_section_emits_nothing(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root, pa=_AP_PA_FILLED)
    code, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT + "\n不要呼叫 ticket CLI")
    assert code == 0
    assert out.strip() == ""


def test_unlisted_phrase_gets_plain_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    _, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT + "\n別碰 ticket 指令")
    assert _ap_context(out) == _AP_HINT_EXPECTED.format(t=_AP_TICKET, s="Problem Analysis")


def test_form_t_placeholder_lists_test_results(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root, acceptance="[ ] E1：傳旗標與不傳旗標產物不同", pa=_AP_PA_FILLED)
    _, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert _ap_context(out) == _AP_HINT_EXPECTED.format(t=_AP_TICKET, s="Test Results")


def test_non_imp_ticket_emits_no_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root, ticket_type="DOC")
    _, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert out.strip() == ""


def test_readonly_prompt_emits_no_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    code, out, _ = _ap_run(monkeypatch, capsys, "Dispatch-Mode: readonly\n" + _AP_PROMPT, isolation="")
    assert code == 0
    assert out.strip() == ""


def test_prompt_without_ticket_id_emits_no_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    _, out, _ = _ap_run(monkeypatch, capsys, "請修改 .claude/hooks/foo.py")
    assert out.strip() == ""


def test_only_first_ticket_id_is_judged(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root, pa=_AP_PA_FILLED)
    # 第二張票（引用）為 placeholder：只判第一張，不得因它提示
    second = ap_root / "docs" / "work-logs" / "v9" / "v9.9" / "v9.9.0" / "tickets" / "9.9.0-W1-002.md"
    second.write_text(
        (ap_root / "docs" / "work-logs" / "v9" / "v9.9" / "v9.9.0" / "tickets" / ("%s.md" % _AP_TICKET))
        .read_text(encoding="utf-8").replace(_AP_PA_FILLED, _AP_PA_PLACEHOLDER).replace(_AP_TICKET, "9.9.0-W1-002"),
        encoding="utf-8",
    )
    _, out, _ = _ap_run(monkeypatch, capsys, "Ticket: %s\n參考 9.9.0-W1-002" % _AP_TICKET)
    assert out.strip() == ""


def test_non_worktree_claude_only_dispatch_emits_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    code, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT, isolation="")
    assert code == 0
    assert _ap_context(out) == _AP_HINT_EXPECTED.format(t=_AP_TICKET, s="Problem Analysis")


def test_worktree_without_closing_phrase_has_no_warning_text(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    _, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert "[提示] worktree" not in _ap_context(out)


def test_worktree_complete_warning_and_hint_in_one_json(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    prompt = _AP_PROMPT + "\n收尾：ticket track complete %s" % _AP_TICKET
    code, out, _ = _ap_run(monkeypatch, capsys, prompt)
    assert code == 0
    context = _ap_context(out)  # json.loads 成功即單一 JSON
    assert context == (
        _hook._WORKTREE_COMPLETE_WARNING + "\n\n"
        + _AP_HINT_EXPECTED.format(t=_AP_TICKET, s="Problem Analysis")
    )


def test_exception_in_judgement_fails_open_with_stderr(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)

    def boom(*a, **k):
        raise RuntimeError("讀票炸了")

    monkeypatch.setattr(_hook, "find_ticket_file", boom)
    code, out, err = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert code == 0
    assert out.strip() == ""
    assert "分析提示判定失敗" in err and "讀票炸了" in err


def test_exit_code_same_with_and_without_hint(ap_root, monkeypatch, capsys):
    _ap_write_ticket(ap_root)
    with_hint, out_with, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert out_with.strip() != ""  # 確認此組真的有提示，對照才有意義
    _ap_write_ticket(ap_root, pa=_AP_PA_FILLED)
    without_hint, _, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert with_hint == without_hint == 0


@pytest.mark.parametrize("case", ["missing_file", "broken_yaml", "no_frontmatter", "no_type"])
def test_unreadable_ticket_variants_emit_no_hint_and_exit_zero(ap_root, monkeypatch, capsys, case):
    if case == "broken_yaml":
        _ap_write_ticket(ap_root, raw="---\nid: [unclosed\ntype: : :\n---\n\n## Problem Analysis\n\n\n")
    elif case == "no_frontmatter":
        _ap_write_ticket(ap_root, raw="# 無 frontmatter\n")
    elif case == "no_type":
        _ap_write_ticket(ap_root, raw="---\nid: 9.9.0-W1-001\n---\n\n## Problem Analysis\n\n\n")
    code, out, _ = _ap_run(monkeypatch, capsys, _AP_PROMPT)
    assert code == 0
    assert out.strip() == ""


def test_blocked_path_emits_no_hint(ap_root, monkeypatch, capsys):
    """placeholder 票 + 非 .claude 路徑 + 不用 worktree：阻擋（exit 2），stdout 不得有提示。"""
    _ap_write_ticket(ap_root)
    code, out, _ = _ap_run(
        monkeypatch, capsys, "Ticket: %s\n請修改 src/foo.py" % _AP_TICKET, isolation="")
    assert code == 2
    assert out.strip() == ""


def _ap_subprocess_hook(tmp_path, payload):
    """複製 hook 到沒有 ticket_system 的暫存樹，以子行程實跑（匯入失敗情境）。"""
    import os
    import shutil
    import subprocess

    real_claude = _HOOKS_DIR.parent
    root = tmp_path / "tree"
    hook_dir = root / ".claude" / "skills" / "ticket" / "hooks"
    hook_dir.mkdir(parents=True)
    (root / ".claude" / "hooks").symlink_to(real_claude / "hooks")
    (root / ".claude" / "lib").symlink_to(real_claude / "lib")
    shutil.copy(_TICKET_HOOKS_DIR / "agent-dispatch-validation-hook.py", hook_dir / "hook.py")
    proj = tmp_path / "proj"
    proj.mkdir()
    # 受保護分支上的 src/ 路徑才不屬豁免；非 git 目錄會被判豁免而放行
    subprocess.run(["git", "-C", str(proj), "init", "-q", "-b", "main"], check=True)
    ticket = proj / "docs" / "work-logs" / "v9" / "v9.9" / "v9.9.0" / "tickets"
    ticket.mkdir(parents=True)
    _ap_write_ticket(proj)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    return subprocess.run(
        ["uv", "run", "--quiet", "--script", str(hook_dir / "hook.py")],
        input=json.dumps({"tool_name": "Agent", "tool_input": payload}),
        capture_output=True, text=True, env=env, timeout=120,
    )


def test_import_failure_still_blocks_violating_dispatch(tmp_path):
    """ticket_system 無法匯入時，違規派發仍須結束碼 2（守衛不得整支失效）。"""
    result = _ap_subprocess_hook(tmp_path, {
        "subagent_type": "thyme-python-developer",
        # 不放票號：純 .claude/ 票的 where.files 會讓 L3 覆蓋判成合規
        "prompt": "請修改 src/foo.py",
    })
    assert result.returncode == 2, result.stderr


def test_import_failure_compliant_dispatch_passes_with_stderr_note(tmp_path):
    result = _ap_subprocess_hook(tmp_path, {
        "subagent_type": "thyme-python-developer",
        "isolation": "worktree",
        "prompt": _AP_PROMPT,
    })
    assert result.returncode == 0, result.stderr
    assert "分析提示判定失敗" in result.stderr
    assert result.stdout.strip() == ""


def test_non_string_inputs_are_safe(ap_root):
    _ap_write_ticket(ap_root)
    log = _hook.logging.getLogger("t")
    assert _hook._analysis_pending_hint(["x"], ["9.9.0-W1-001"], log) is None
    assert _hook._analysis_pending_hint("p", [None], log) is None
    assert _hook._analysis_pending_hint("p", [], log) is None
