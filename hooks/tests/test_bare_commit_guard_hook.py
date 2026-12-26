"""
Test: bare-commit-guard-hook（0.2.1-W3-277，源自 0.2.1-W3-276 ANA 裁決；
0.2.1-W3-725 修正 pathspec/--only/-o 不再無條件豁免；0.2.1-W3-702 /
0.2.1-W3-381 修正 payload（heredoc 本體 / 引號字串）內文被誤判為真實
命令與旗標；0.2.1-W3-708 命令解析改採 `.claude/lib/git_command_parse.py`
的 argv 結構解析，取代自維護的字串前處理；0.2.1-W3-1176 修正單筆空
files 派發記錄使不相交放行路徑對所有人失效；0.2.1-W4-040 將 -a／--all
豁免並行期收窄為與裸 commit 相同的內容驗證，DENY 訊息新增派發範圍映射
與分次提交指令）

驗證項目：
1. _contains_git_word：便宜前置判斷（含獨立 'git' 字樣即進入完整解析）
2. _has_amend_exemption：--amend 無條件豁免（改吃 token 清單，非原始
   命令字串）
3. _has_all_exemption：-a｜--all 旗標偵測（改吃 token 清單；並行期不再
   無條件豁免，由 main() 另套內容安全性驗證，見第 6 項）
4. _is_index_discarding_form：-- pathspec / --only / -o 三種寫法偵測
   （改吃 token 清單，非原始命令字串）
5. _staged_scope_is_safe_for_bare_commit：staged 範圍是否落在單一活躍
   派發宣告的 files 範圍內
6. main() 整合行為：
   - 並行期（dispatch_count > 0）裸 commit，staged 範圍不落在任一派發
     宣告內 → DENY（exit 2），訊息含 staged 檔案-派發 ticket_id 映射表
     與分次 commit 指令
   - 並行期裸 commit，staged 範圍落在單一派發宣告內 → 放行（exit 0）
   - 非並行期（dispatch_count == 0）裸 commit → WARN（exit 0 + stderr）
   - --amend 在並行期仍無條件放行（exit 0，無輸出）
   - -a｜--all 並行期改套用 staged∪unstaged-tracked 內容安全性驗證：
     安全放行、不安全 DENY（訊息同含映射表與分次指令）；非並行期維持
     無條件豁免
   - pathspec / --only / -o 在並行期一律 DENY（不再是無條件豁免）
   - pathspec / --only / -o 在非並行期 WARN（不阻擋，但不再靜默）
   - 非 Bash 工具 / 非 git commit 命令不受影響
   - 非 git 命令的 heredoc 本體 / 引號參數提及 git commit 字面不再誤判
   - 真實 git commit 的訊息內文（heredoc 帶入）提及 --only/-o 字面不再
     誤判為 index-discarding form
   - 命令含 git 字樣但無法安全 tokenize（未閉合引號）：並行期 DENY、
     非並行期 WARN（明確失敗語意，見共用 lib「失敗語意」段）
7. 0.2.1-W3-276 回測樣本重放（acceptance #4）：3 筆真實事故案例（並行期裸
   commit，staged 範圍無派發宣告可比對）+ 3 筆代表性無害案例（非並行期
   PM 統一收尾裸 commit）重放，驗證判定方向正確
8. 空 files 派發記錄（0.2.1-W3-1176）：單筆或多筆派發 files 為空時不再
   使整條不相交放行路徑失效（計算聯集時排除空宣告）；全數派發皆空時
   聯集為空集合仍視為安全；存在空宣告時經 logger 發出 warning（可觀測性）

Source: ticket 0.2.1-W3-277（來源 ANA 0.2.1-W3-276）、0.2.1-W3-725、
0.2.1-W3-702、0.2.1-W3-381、0.2.1-W3-708、0.2.1-W3-1176、0.2.1-W4-040
（來源 ANA 0.2.1-W3-1222）
"""

import io
import json
import sys
import importlib.util
from pathlib import Path

import subprocess

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(HOOKS_DIR.parent))

_spec = importlib.util.spec_from_file_location(
    "bare_commit_guard_hook",
    HOOKS_DIR / "bare-commit-guard-hook.py",
)
hook_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook_module)

_contains_git_word = hook_module.contains_git_word
_has_amend_exemption = hook_module._has_amend_exemption
_has_all_exemption = hook_module._has_all_exemption
_is_index_discarding_form = hook_module._is_index_discarding_form
_staged_scope_is_safe_for_bare_commit = hook_module._staged_scope_is_safe_for_bare_commit
main = hook_module.main

# 偵測函式與其 subprocess 呼叫位於 lib.git_operation_state；patch 必須作用在
# 函式實際查名稱的模組，只換 hook_module 的 re-export 不會影響 _pending_operation。
from lib import git_operation_state as ops_module  # noqa: E402


def _dispatch(ticket_id: str, files) -> dict:
    """建構最小化的活躍派發記錄（供 `_get_active_dispatches_safe` 回傳）。"""
    return {"ticket_id": ticket_id, "files": list(files)}


def _run_hook(
    monkeypatch,
    command: str,
    dispatches=None,
    staged_files=None,
    unstaged_files=None,
    tool_name: str = "Bash",
    project_root: Path = Path("/fake/project"),
    merge_head: bool = False,
) -> int:
    """以 monkeypatch 模擬 stdin + 依賴（活躍派發清單 / staged 檔案 /
    unstaged tracked 檔案），執行 main()。"""
    payload = {"tool_name": tool_name, "tool_input": {"command": command}}
    stdin_buffer = io.StringIO(json.dumps(payload))
    monkeypatch.setattr(sys, "stdin", stdin_buffer)
    monkeypatch.setattr(hook_module, "get_project_root", lambda: project_root)
    monkeypatch.setattr(ops_module, "_merge_in_progress", lambda *a, **k: merge_head)
    monkeypatch.setattr(ops_module, "_other_operation_state", lambda *a, **k: None)
    monkeypatch.setattr(
        hook_module, "_get_active_dispatches_safe", lambda root: dispatches or []
    )
    monkeypatch.setattr(
        hook_module, "_get_staged_files", lambda root: staged_files or []
    )
    monkeypatch.setattr(
        hook_module, "_get_unstaged_tracked_files", lambda root: unstaged_files or []
    )
    return main()


# ============================================================================
# _contains_git_word：便宜前置判斷
# ============================================================================


class TestContainsGitWord:
    def test_cwd_implicit_form(self):
        assert _contains_git_word('git commit -m "x"') is True

    def test_dash_c_form(self):
        assert _contains_git_word('git -C /repo commit -m "x"') is True

    def test_subshell_form(self):
        assert _contains_git_word('(cd /repo && git commit -m "x")') is True

    def test_git_add_also_matches(self):
        """本函式只是便宜前置判斷（含 'git' 字樣即可），子命令篩選交由
        `find_git_invocations` 負責，故 `git add` 亦回傳 True。"""
        assert _contains_git_word("git add src/foo.py") is True

    def test_empty_command(self):
        assert _contains_git_word("") is False

    def test_no_git_word(self):
        assert _contains_git_word("pytest tests/") is False

    def test_word_boundary_not_substring(self):
        """'legit commit' 中 'git' 前有字元黏著，不應誤判為 git 指令。"""
        assert _contains_git_word("echo legit commit message") is False


# ============================================================================
# _has_amend_exemption：--amend 無條件豁免（吃 token 清單）
# ============================================================================


class TestHasAmendExemption:
    def test_amend_exemption(self):
        assert _has_amend_exemption(["--amend"]) is True

    def test_no_exemption(self):
        assert _has_amend_exemption(["-m", "x"]) is False

    def test_all_flag_is_not_amend(self):
        """`-a`／`--all` 不屬於本函式的偵測範圍（改由 `_has_all_exemption` 判斷）。"""
        assert _has_amend_exemption(["-a", "-m", "x"]) is False

    def test_pathspec_is_not_exempted_here(self):
        assert (
            _has_amend_exemption(["-m", "x", "--", "file1.py", "file2.py"]) is False
        )


# ============================================================================
# _has_all_exemption：-a／--all 旗標偵測（並行期不再無條件豁免，見 main()）
# ============================================================================


class TestHasAllExemption:
    def test_all_long_flag_exemption(self):
        assert _has_all_exemption(["--all", "-m", "x"]) is True

    def test_a_short_flag_exemption(self):
        assert _has_all_exemption(["-a", "-m", "x"]) is True

    def test_am_combo_flag_exemption(self):
        assert _has_all_exemption(["-am", "x"]) is True

    def test_no_exemption(self):
        assert _has_all_exemption(["-m", "x"]) is False

    def test_amend_is_not_all(self):
        assert _has_all_exemption(["--amend"]) is False

    def test_pathspec_is_not_exempted_here(self):
        """pathspec 不再屬於本函式的豁免範圍（改由 `_is_index_discarding_form` 判斷）。"""
        assert (
            _has_all_exemption(["-m", "x", "--", "file1.py", "file2.py"]) is False
        )

    def test_message_content_token_not_misdetected(self):
        """訊息內容經 shlex tokenize 後為單一完整 token，不含獨立 `-a` 子
        token，不應誤判為豁免（token 化天生解決舊版子字串比對的誤判）。"""
        assert _has_all_exemption(["-m", "描述 -a 這個字面"]) is False


# ============================================================================
# _is_index_discarding_form：pathspec / --only / -o 三種寫法（吃 token 清單）
# ============================================================================


class TestIsIndexDiscardingForm:
    def test_pathspec_detected(self):
        assert _is_index_discarding_form(["-m", "x", "--", "file1.py", "file2.py"]) is True

    def test_only_long_flag_detected(self):
        assert _is_index_discarding_form(["--only", "-m", "x"]) is True

    def test_o_short_flag_detected(self):
        assert _is_index_discarding_form(["-o", "-m", "x"]) is True

    def test_bare_commit_not_detected(self):
        assert _is_index_discarding_form(["-m", "x"]) is False

    def test_amend_not_detected(self):
        assert _is_index_discarding_form(["--amend"]) is False

    def test_message_content_token_not_misdetected(self):
        """訊息內容（單一完整 token）提及 --only/-o 字面時不應誤判。"""
        assert (
            _is_index_discarding_form(["-m", "描述本次修正提及 --only 與 -o 兩個 flag"])
            is False
        )


# ============================================================================
# _staged_scope_is_safe_for_bare_commit：staged 範圍安全性驗證
# ============================================================================


class TestStagedScopeIsSafeForBareCommit:
    def test_empty_staged_is_safe(self):
        assert _staged_scope_is_safe_for_bare_commit([], []) is True

    def test_subset_of_single_dispatch_is_safe(self):
        dispatches = [_dispatch("T-1", ["a.py", "b.py", "c.py"])]
        assert _staged_scope_is_safe_for_bare_commit(["a.py", "b.py"], dispatches) is True

    def test_exact_match_is_safe(self):
        dispatches = [_dispatch("T-1", ["a.py"])]
        assert _staged_scope_is_safe_for_bare_commit(["a.py"], dispatches) is True

    def test_disjoint_from_single_dispatch_is_safe(self):
        """staged 與唯一活躍派發宣告完全不相交（如 PM 提交 ticket metadata）
        時，經由不相交路徑放行（0.2.1-W3-738）。"""
        dispatches = [_dispatch("T-1", ["a.py"])]
        assert _staged_scope_is_safe_for_bare_commit(["z.py"], dispatches) is True

    def test_mixed_across_two_dispatches_is_unsafe(self):
        """staged 內容橫跨兩個派發各自宣告的檔案，非任一單一派發的子集，
        也非與所有派發不相交（與聯集相交）。"""
        dispatches = [_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])]
        assert _staged_scope_is_safe_for_bare_commit(["a.py", "b.py"], dispatches) is False

    def test_no_dispatches_with_staged_files_is_unsafe(self):
        assert _staged_scope_is_safe_for_bare_commit(["a.py"], []) is False

    def test_dispatch_with_empty_files_declares_no_territory(self):
        """派發 files 欄位為空（ticket_id 無法解析）時不構成任何領地，計算
        不相交聯集時排除，不再使整條不相交路徑失效（修正舊版判定：舊版把
        單筆空宣告等同於「必須阻擋」，但空宣告本身與 staged 內容無關）。"""
        dispatches = [_dispatch("T-1", [])]
        assert _staged_scope_is_safe_for_bare_commit(["a.py"], dispatches) is True

    def test_all_dispatches_with_empty_files_is_safe(self):
        """所有活躍派發的 files 皆為空時，已宣告範圍聯集為空集合，staged
        內容對空集合恆為不相交，視為安全（同一原則的自然延伸）。"""
        dispatches = [_dispatch("T-1", []), _dispatch("T-2", [])]
        assert _staged_scope_is_safe_for_bare_commit(["a.py"], dispatches) is True

    def test_empty_files_dispatch_warns_via_logger(self):
        """存在空 files 派發記錄時，若傳入 logger，應發出 warning（可觀測
        性；記錄本身不因此從 dispatch-active.json 移除，僅範圍判定排除）。"""

        class _RecordingLogger:
            def __init__(self):
                self.warnings = []

            def warning(self, msg, *args):
                self.warnings.append(msg % args if args else msg)

        logger = _RecordingLogger()
        dispatches = [_dispatch("T-1", ["a.py"]), _dispatch("T-2", [])]
        assert (
            _staged_scope_is_safe_for_bare_commit(["z.py"], dispatches, logger=logger)
            is True
        )
        assert len(logger.warnings) == 1
        assert "1" in logger.warnings[0]

    def test_partial_overlap_with_single_dispatch_is_unsafe(self):
        """staged 部分與派發宣告重疊、部分不在其中：非子集，也非不相交。"""
        dispatches = [_dispatch("T-1", ["a.py"])]
        assert _staged_scope_is_safe_for_bare_commit(["a.py", "z.py"], dispatches) is False

    def test_disjoint_from_multiple_dispatches_is_safe(self):
        """staged 與多個活躍派發宣告的聯集皆不相交時放行。"""
        dispatches = [_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])]
        assert _staged_scope_is_safe_for_bare_commit(["z.py"], dispatches) is True

    def test_one_dispatch_with_empty_files_does_not_block_disjoint_path(self):
        """多個派發中有一個 files 為空時，不相交路徑僅用有宣告範圍的派發
        驗證（排除空宣告），staged 與有效宣告仍不相交則放行（修正舊版：
        單筆空宣告不應使整條不相交路徑對其他有效宣告的比對全面失效——
        對應真實事故：code-review 型派發 ticket_id 無法解析、files 為
        空，導致與其他有效宣告完全不相交的正常提交被誤擋）。"""
        dispatches = [_dispatch("T-1", ["a.py"]), _dispatch("T-2", [])]
        assert _staged_scope_is_safe_for_bare_commit(["z.py"], dispatches) is True


# ============================================================================
# main() 整合：並行期裸 commit
# ============================================================================


class TestParallelPeriodBareCommit:
    def test_denied_when_staged_scope_unsafe(self, monkeypatch, capsys):
        """staged 部分與派發宣告重疊（a.py）、部分不在其中（b.py）：非子集
        也非不相交，維持 DENY（0.2.1-W3-738 後不能改用完全不相交的檔案，
        那會改走放行路徑）。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["a.py"])],
            staged_files=["a.py", "b.py"],
        )
        assert exit_code == 2

    def test_deny_message_contains_staged_files(self, monkeypatch, capsys):
        """staged 部分與派發宣告重疊（docs/work-logs/foo.md）、部分不在其中
        （src/bar.py）：非子集也非不相交，維持 DENY（0.2.1-W3-738 後不能用
        與宣告完全不相交的檔案，那會改走放行路徑）。"""
        _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["docs/work-logs/foo.md"])],
            staged_files=["docs/work-logs/foo.md", "src/bar.py"],
        )
        err = capsys.readouterr().err
        assert "docs/work-logs/foo.md" in err
        assert "src/bar.py" in err

    def test_deny_message_no_longer_recommends_pathspec(self, monkeypatch, capsys):
        """DENY 訊息不得以 `-- <pathspec>` 作為推薦寫法（0.2.1-W3-725）。
        staged 部分與派發宣告重疊（a.py）、部分不在其中（z.py），維持 DENY。"""
        _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["a.py"])],
            staged_files=["a.py", "z.py"],
        )
        err = capsys.readouterr().err
        recommend_lines = [
            line
            for line in err.splitlines()
            if "git commit -m" in line and "你的訊息" in line
        ]
        assert recommend_lines, err
        assert all(" -- " not in line for line in recommend_lines), recommend_lines
        # 訊息須含核對與清理步驟
        assert "git diff --cached --name-only" in err
        assert "git restore --staged" in err

    def test_deny_message_contains_dispatch_count(self, monkeypatch, capsys):
        """staged 橫跨兩派發宣告（x.py, y.py），既非子集也非與聯集不相交
        （因命中 z.py 以外的兩檔），維持 DENY（0.2.1-W3-738 後仍需覆蓋
        混合情境，不能改用與所有派發不相交的檔案）。"""
        _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[
                _dispatch("T-1", ["x.py"]),
                _dispatch("T-2", ["y.py"]),
                _dispatch("T-3", ["z.py"]),
            ],
            staged_files=["x.py", "y.py"],
        )
        err = capsys.readouterr().err
        assert "3" in err

    def test_deny_message_dispatch_count_excludes_unknown_scope(self, monkeypatch, capsys):
        """0.2.1-W3-1376：訊息宣稱的代理人數須與判定依據的 known_scope_sets
        口徑一致（濾掉 files 為空者），不可直接印 len(dispatches)。files 為
        空的派發記錄不構成已知範圍，不應計入訊息數字。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", [])],
            staged_files=["a.py", "z.py"],
        )
        assert exit_code == 2
        err = capsys.readouterr().err
        assert "1 個實作代理人" in err
        assert "2 個實作代理人" not in err

    def test_deny_message_states_sequential_execution_required(self, monkeypatch, capsys):
        """0.2.1-W3-1376：補救指令區塊須明示須逐條分開送出執行，不可整段
        複製串接——本 hook 為 PreToolUse，串接執行時前段動作看不到彼此的
        中間效果，被擋下時會誤以為前面步驟已經做過。"""
        _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])],
            staged_files=["a.py", "b.py"],
        )
        err = capsys.readouterr().err
        assert "逐條" in err
        assert "分開" in err

    def test_deny_message_with_no_staged_files_still_gives_placeholder(
        self, monkeypatch, capsys
    ):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["only-a.py"])],
            staged_files=[],
        )
        # staged_files 為空時 _staged_scope_is_safe_for_bare_commit 回 True，
        # 應放行而非 DENY（見 TestStagedScopeIsSafeForBareCommit.test_empty_staged_is_safe）
        assert exit_code == 0

    def test_allowed_when_staged_scope_within_single_dispatch(self, monkeypatch, capsys):
        """staged 範圍完整落在單一派發宣告內時，裸 commit 放行（新增放行邏輯，0.2.1-W3-725）。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["a.py", "b.py", "c.py"])],
            staged_files=["a.py", "b.py"],
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_denied_when_staged_scope_mixes_two_dispatches(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])],
            staged_files=["a.py", "b.py"],
        )
        assert exit_code == 2


class TestTurnEndedButAliveEntryStillTriggersDeny:
    """0.2.1-W3-1205：SubagentStop 只標記回合結束（turn_ended_at），不再刪除
    entry——代理人回合結束後仍可能存活。本 hook 的 dispatch_count 純以陣列
    長度計算，不檢視 turn_ended_at 欄位，故已標記回合結束但仍保留的 entry
    須與尚在執行回合中的 entry 同等觸發並行期 DENY（否則等同回到 SubagentStop
    提早刪除記錄的舊行為，使並行防護在代理人轉 idle 期間降級為 WARN）。
    """

    def test_turn_ended_entry_still_denies_bare_commit(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug"',
            dispatches=[
                {
                    "ticket_id": "T-1",
                    "files": ["a.py"],
                    "agent_id": "agent-idle",
                    "turn_ended_at": "2026-09-03T00:00:00+00:00",
                },
            ],
            staged_files=["a.py", "b.py"],
        )
        assert exit_code == 2, (
            "回合已結束但未確認終止（turn_ended_at 非 None）的 entry 仍須"
            "視為並行風險，不得降級為 WARN"
        )


# ============================================================================
# main() 整合：非並行期裸 commit WARN
# ============================================================================


class TestNonParallelPeriodBareCommitWarn:
    def test_bare_commit_warned_when_no_parallel(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, 'git commit -m "chore bookkeeping"', dispatches=[]
        )
        assert exit_code == 0
        err = capsys.readouterr().err
        assert "提醒" in err

    def test_warn_does_not_block(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, 'git commit -m "x"', dispatches=[], staged_files=["x.py"]
        )
        assert exit_code == 0

    def test_warn_no_longer_recommends_pathspec(self, monkeypatch, capsys):
        _run_hook(monkeypatch, 'git commit -m "x"', dispatches=[])
        err = capsys.readouterr().err
        assert "git diff --cached --name-only" in err


# ============================================================================
# main() 整合：--amend 在並行期仍無條件放行
# ============================================================================


class TestAmendExemptionPassesThroughEvenWhenParallel:
    def test_amend_commit_allowed_even_when_parallel(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            "git commit --amend",
            dispatches=[_dispatch("T-1", ["a.py"]) for _ in range(5)],
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""


# ============================================================================
# main() 整合：-a／--all 並行期收窄為 staged∪unstaged-tracked 內容驗證
# ============================================================================


class TestAllFlagContentValidationWhenParallel:
    def test_allowed_when_content_within_single_dispatch(self, monkeypatch, capsys):
        """staged∪unstaged-tracked 範圍完整落在單一派發宣告內時放行。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[_dispatch("T-1", ["a.py", "b.py"])],
            staged_files=["a.py"],
            unstaged_files=["b.py"],
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_allowed_when_content_empty(self, monkeypatch, capsys):
        """staged／unstaged 皆為空（例如僅提交 mock 情境）時放行，無輸出。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]) for _ in range(5)],
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_denied_when_content_mixes_two_dispatches(self, monkeypatch, capsys):
        """staged∪unstaged-tracked 橫跨兩個派發宣告範圍時 DENY（0.2.1-W3-1222
        繞道事件重現：staged 落在自己範圍，unstaged 落在另一派發範圍）。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])],
            staged_files=["a.py"],
            unstaged_files=["b.py"],
        )
        assert exit_code == 2

    def test_deny_message_contains_dispatch_ticket_mapping(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])],
            staged_files=["a.py"],
            unstaged_files=["b.py"],
        )
        assert exit_code == 2
        err = capsys.readouterr().err
        assert "T-1" in err
        assert "T-2" in err
        assert "a.py" in err
        assert "b.py" in err
        assert "git add a.py" in err or "git restore --staged a.py" in err
        assert "git add b.py" in err

    def test_deny_message_dispatch_count_excludes_unknown_scope(self, monkeypatch, capsys):
        """0.2.1-W3-1376：-a／--all DENY 訊息的代理人數同樣須排除 files 為
        空的派發記錄（與裸 commit DENY 訊息同族，須比照修正）。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", [])],
            staged_files=["a.py"],
            unstaged_files=["z.py"],
        )
        assert exit_code == 2
        err = capsys.readouterr().err
        assert "1 個實作代理人" in err
        assert "2 個實作代理人" not in err

    def test_deny_message_states_sequential_execution_required(self, monkeypatch, capsys):
        """0.2.1-W3-1376：-a／--all DENY 訊息的補救指令區塊同樣須明示須
        逐條分開送出執行。"""
        _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])],
            staged_files=["a.py"],
            unstaged_files=["b.py"],
        )
        err = capsys.readouterr().err
        assert "逐條" in err
        assert "分開" in err

    def test_unconditional_exemption_when_not_parallel_even_with_unsafe_content(
        self, monkeypatch, capsys
    ):
        """非並行期 -a 維持無條件豁免：即使 staged∪unstaged 內容形態上會
        在並行期被判定不安全，非並行期仍應直接放行、不查詢內容。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -a -m "x"',
            dispatches=[],
            staged_files=["a.py"],
            unstaged_files=["b.py"],
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""


# ============================================================================
# main() 整合：pathspec / --only / -o 不再是無條件豁免（0.2.1-W3-725）
# ============================================================================


class TestIndexDiscardingFormNoLongerBypassed:
    def test_pathspec_commit_denied_when_parallel(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "x" -- src/foo.py',
            dispatches=[_dispatch("T-1", ["src/foo.py"])],
        )
        assert exit_code == 2
        err = capsys.readouterr().err
        assert "pathspec" in err or "index" in err

    def test_deny_message_states_sequential_execution_required(self, monkeypatch, capsys):
        """0.2.1-W3-1376：pathspec/--only/-o DENY 訊息的補救指令區塊
        （add / diff / commit 三行）同樣可能被整段複製串接執行，須明示
        須逐條分開送出（與裸 commit、-a／--all 兩則同族訊息比照修正）。"""
        _run_hook(
            monkeypatch,
            'git commit -m "x" -- src/foo.py',
            dispatches=[_dispatch("T-1", ["src/foo.py"])],
        )
        err = capsys.readouterr().err
        assert "逐條" in err
        assert "分開" in err

    def test_only_flag_commit_denied_when_parallel(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit --only -m "x"',
            dispatches=[_dispatch("T-1", ["src/foo.py"])],
        )
        assert exit_code == 2

    def test_o_flag_commit_denied_when_parallel(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -o -m "x"',
            dispatches=[_dispatch("T-1", ["src/foo.py"])],
        )
        assert exit_code == 2

    def test_pathspec_commit_warned_not_denied_when_not_parallel(self, monkeypatch, capsys):
        """非並行期不阻擋，但不再靜默（原始行為是無條件放行、無任何輸出）。"""
        exit_code = _run_hook(
            monkeypatch, 'git commit -m "x" -- src/foo.py', dispatches=[]
        )
        assert exit_code == 0
        err = capsys.readouterr().err
        assert "提醒" in err


# ============================================================================
# main() 整合：非 Bash / 非 git commit 不受影響
# ============================================================================


class TestUnaffectedCommands:
    def test_non_bash_tool_allowed(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]) for _ in range(5)],
            tool_name="Edit",
        )
        assert exit_code == 0

    def test_non_git_command_allowed(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, "pytest tests/ -q", dispatches=[_dispatch("T-1", ["a.py"])]
        )
        assert exit_code == 0

    def test_git_add_only_allowed(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, "git add src/foo.py", dispatches=[_dispatch("T-1", ["a.py"])]
        )
        assert exit_code == 0

    def test_empty_command_allowed(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, "", dispatches=[_dispatch("T-1", ["a.py"])]
        )
        assert exit_code == 0


# ============================================================================
# main() 整合：無法安全 tokenize（未閉合引號）的明確失敗語意（0.2.1-W3-708）
# ============================================================================


class TestUnparsableCommandExplicitFailureSemantics:
    def test_denied_when_parallel_and_unparsable(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "unterminated',
            dispatches=[_dispatch("T-1", ["a.py"])],
        )
        assert exit_code == 2
        err = capsys.readouterr().err
        assert "無法安全解析" in err

    def test_warned_when_not_parallel_and_unparsable(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, 'git commit -m "unterminated', dispatches=[]
        )
        assert exit_code == 0
        err = capsys.readouterr().err
        assert "無法安全解析" in err

    def test_non_git_unparsable_command_allowed(self, monkeypatch, capsys):
        """不含 'git' 字樣的無法解析命令在便宜前置判斷即短路，不進入解析。"""
        exit_code = _run_hook(
            monkeypatch,
            'echo "unterminated',
            dispatches=[_dispatch("T-1", ["a.py"])],
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""


# ============================================================================
# main() 整合：payload 內文誤判修正重現（0.2.1-W3-702 / 0.2.1-W3-381 /
# 0.2.1-W3-725 自身觸發現場）
# ============================================================================


class TestPayloadFalsePositivesFixed:
    def test_heredoc_content_mentioning_git_commit_in_non_git_command_allowed(
        self, monkeypatch, capsys
    ):
        """0.2.1-W3-702 重現：append-log 的 heredoc 內文描述本 hook 攔截對象
        （提及『git commit』字面），該命令本身不執行任何 git 操作，並行期間
        不應被 DENY。"""
        command = (
            'ticket track append-log W3-691 --section "Context Bundle" '
            '"$(cat <<\'EOF\'\n'
            "此 hook 會偵測裸 git commit 並在並行期間阻擋\n"
            "EOF\n"
            ')")'
        )
        exit_code = _run_hook(
            monkeypatch, command, dispatches=[_dispatch("T-1", ["a.py"]) for _ in range(3)]
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_quoted_parameter_mentioning_git_commit_in_non_git_command_allowed(
        self, monkeypatch, capsys
    ):
        """0.2.1-W3-381 重現：非 heredoc 的引號參數內文含『git』『commit』
        相鄰字樣（版控政策說明文字），該命令不執行任何 git 操作。"""
        command = 'some-cli --why "版控政策說明：不要用 git commit 繞過審查"'
        exit_code = _run_hook(
            monkeypatch, command, dispatches=[_dispatch("T-1", ["a.py"]) for _ in range(2)]
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_real_commit_with_heredoc_message_mentioning_only_flag_not_denied(
        self, monkeypatch, capsys
    ):
        """0.2.1-W3-725 自身觸發現場重現：真實 git commit，訊息透過 heredoc
        帶入且內文提及 --only/-o 字面（描述本次修正內容），修正前會被誤判
        為 index-discarding form；修正後應正常走裸 commit 判斷路徑。"""
        command = (
            'git commit -m "$(cat <<\'EOF\'\n'
            "fix: --only 與 -o 不再無條件豁免\n"
            "EOF\n"
            ')")'
        )
        exit_code = _run_hook(
            monkeypatch,
            command,
            dispatches=[_dispatch("T-1", ["a.py", "b.py"])],
            staged_files=["a.py"],
        )
        # 應走裸 commit 分支（staged 範圍落在單一派發宣告內），非
        # index-discarding form 的 DENY 分支
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_real_pathspec_commit_still_denied_when_message_is_clean(
        self, monkeypatch, capsys
    ):
        """回歸防護：真實 pathspec commit（旗標在引號外）修正後仍應被偵測。"""
        exit_code = _run_hook(
            monkeypatch,
            'git commit -m "fix bug" -- src/foo.py',
            dispatches=[_dispatch("T-1", ["src/foo.py"])],
        )
        assert exit_code == 2


# ============================================================================
# 0.2.1-W3-276 回測樣本重放（acceptance #4）
#
# 事故案例取自 ANA 0.2.1-W3-276 實際回測辨識出的 5 筆確認汙染 commit 中的
# 3 筆（真實 commit message，代表「並行期裸 commit，staged 範圍橫跨派發
# 宣告與非宣告內容」情境）。回測樣本本身未附派發 files 宣告；0.2.1-W3-738
# 新增不相交放行路徑後，「staged 與任一派發宣告皆無交集」的資料會改判
# 放行（不再代表無從驗證安全性），故 fixture 改以「staged 含自身宣告
# 檔案（a.py）與非宣告檔案（b.py）的混合」建模——對應歷史事故的真實
# 形態（某票的裸 commit 掃入其他票的檔案），使其仍落在 DENY 分支。
# 無害案例為代表性重放（ANA 未逐筆列出 27.3% PM 刻意多 ticket 案例的
# hash，故以相同語意特徵——PM chore(): 統一收尾、非並行期——建構代表性
# 樣本，非虛構為特定歷史 hash 的逐字重現）。
# ============================================================================


class TestBacktestReplaySample:
    """3 事故 + 3 代表性無害案例重放，驗證判定方向正確。"""

    @pytest.mark.parametrize(
        "commit_message",
        [
            # b74abeb4：0.2.1-W3-236 fix commit，裸 commit 掃入 W3-079/136/152
            "fix(0.2.1-W3-236): 修正 skill-shadowing-check-hook docstring 優先序方向與過時數量",
            # 82e7c571：0.2.1-W3-228 docs commit，裸 commit 掃入 W3-222/229
            "docs(0.2.1-W3-228): 處置 PM 先寫後建的順序問題，主防線放工具層",
            # ed79c8bc：0.2.1-W3-205 fix commit，裸 commit 掃入 W3-206/207/208
            "fix(0.2.1-W3-205): 依 shell 語意分流處理跳脫引號，消除配對錯位繞過",
        ],
    )
    def test_incident_replay_denied_in_parallel_period(
        self, monkeypatch, capsys, commit_message
    ):
        """3 筆真實事故 commit（並行期裸 commit，staged 範圍橫跨派發宣告
        與非宣告內容，混合情境）重放應判定 DENY。staged 需與至少一個派發
        宣告重疊（否則命中 0.2.1-W3-738 新增的不相交放行路徑，不再代表
        「無法確認安全」的歷史事故情境）。"""
        command = f'git commit -m "{commit_message}"'
        exit_code = _run_hook(
            monkeypatch,
            command,
            dispatches=[
                _dispatch("T-1", ["a.py"]),
                _dispatch("T-2", ["unrelated-2.py"]),
            ],
            staged_files=["a.py", "b.py"],
        )
        assert exit_code == 2, f"事故案例應被 DENY：{commit_message}"

    @pytest.mark.parametrize(
        "commit_message",
        [
            "chore(W3): append-log Context Bundle 批次同步",
            "chore(W3): metadata sync post-completion 批次收尾",
            "chore(W3): ticket 狀態批次更新（PM 統一收尾）",
        ],
    )
    def test_harmless_replay_warned_in_non_parallel_period(
        self, monkeypatch, capsys, commit_message
    ):
        """3 筆代表性無害案例（PM 非並行期統一收尾裸 commit）重放應僅 WARN。"""
        command = f'git commit -m "{commit_message}"'
        exit_code = _run_hook(monkeypatch, command, dispatches=[])
        assert exit_code == 0, f"無害案例不應被 DENY：{commit_message}"


# ============================================================================
# 宣告範圍改讀票面現行 where.files（派發快照過期問題）
# ============================================================================

_LIVE_TICKET_ID = "9.9.9-W1-001"
_COMMIT_CMD = 'git commit -m "msg"'


class _RecordingLogger:
    def __init__(self):
        self.warnings = []

    def warning(self, msg, *args):
        self.warnings.append(msg % args if args else msg)


def _write_ticket(root: Path, ticket_id: str, files, raw: str = None) -> None:
    """在 root 下依 find_ticket_file 的慣例路徑寫入票檔。"""
    version = ticket_id.split("-W")[0]
    tickets_dir = root / "docs" / "work-logs" / f"v{version}" / "tickets"
    tickets_dir.mkdir(parents=True, exist_ok=True)
    if raw is None:
        listed = "".join(f"  - {f}\n" for f in files)
        raw = f"---\nid: {ticket_id}\nwhere:\n  files:\n{listed}---\n\n# body\n"
    (tickets_dir / f"{ticket_id}.md").write_text(raw, encoding="utf-8")


class TestDeclaredScopeReadsLiveTicket:
    """E1／E2 對照：派發快照含舊路徑、票面 where.files 已改為新路徑。"""

    def _dispatches(self):
        return [
            _dispatch(_LIVE_TICKET_ID, ["old.py", "x.py"]),
            _dispatch("T-2", ["b.py"]),
        ]

    def test_e1_renamed_path_on_ticket_is_declared(self, monkeypatch, capsys, tmp_path):
        _write_ticket(tmp_path, _LIVE_TICKET_ID, ["new.py", "x.py"])
        exit_code = _run_hook(
            monkeypatch,
            _COMMIT_CMD,
            dispatches=self._dispatches(),
            staged_files=["new.py", "x.py"],
            project_root=tmp_path,
        )
        assert exit_code == 0
        assert capsys.readouterr().err == ""

    def test_e1_control_snapshot_only_would_deny(self, monkeypatch, capsys, tmp_path):
        """對照：票不存在（退回快照）時同一 staged 判為未宣告而 DENY，
        證明上一案例的放行來自讀票面而非其他路徑。"""
        exit_code = _run_hook(
            monkeypatch,
            _COMMIT_CMD,
            dispatches=self._dispatches(),
            staged_files=["new.py", "x.py"],
            project_root=tmp_path,
        )
        assert exit_code == 2

    def test_e2_path_in_neither_ticket_nor_snapshot_still_denied(
        self, monkeypatch, capsys, tmp_path
    ):
        _write_ticket(tmp_path, _LIVE_TICKET_ID, ["new.py", "x.py"])
        exit_code = _run_hook(
            monkeypatch,
            _COMMIT_CMD,
            dispatches=self._dispatches(),
            staged_files=["z.py", "x.py"],
            project_root=tmp_path,
        )
        assert exit_code == 2
        assert "未宣告範圍" in capsys.readouterr().err

    def test_deny_mapping_uses_ticket_files(self, monkeypatch, capsys, tmp_path):
        _write_ticket(tmp_path, _LIVE_TICKET_ID, ["new.py", "x.py"])
        exit_code = _run_hook(
            monkeypatch,
            _COMMIT_CMD,
            dispatches=self._dispatches(),
            staged_files=["new.py", "b.py"],
            project_root=tmp_path,
        )
        assert exit_code == 2
        assert f"{_LIVE_TICKET_ID}: new.py" in capsys.readouterr().err


class TestLiveScopeFallbackToSnapshot:
    """讀不到票面現行 where.files 時退回快照並寫 warning。"""

    def _resolve(self, dispatch, root):
        logger = _RecordingLogger()
        result = hook_module._with_live_declared_files([dispatch], root, logger)
        return result[0]["files"], logger.warnings

    def test_empty_ticket_id_falls_back(self, tmp_path):
        files, warnings = self._resolve(_dispatch("", ["snap.py"]), tmp_path)
        assert files == ["snap.py"]
        assert len(warnings) == 1

    def test_missing_ticket_falls_back(self, tmp_path):
        files, warnings = self._resolve(_dispatch(_LIVE_TICKET_ID, ["snap.py"]), tmp_path)
        assert files == ["snap.py"]
        assert len(warnings) == 1
        assert _LIVE_TICKET_ID in warnings[0]

    def test_unparsable_frontmatter_falls_back(self, tmp_path):
        _write_ticket(tmp_path, _LIVE_TICKET_ID, [], raw="no frontmatter here\n")
        files, warnings = self._resolve(_dispatch(_LIVE_TICKET_ID, ["snap.py"]), tmp_path)
        assert files == ["snap.py"]
        assert len(warnings) == 1

    def test_readable_ticket_replaces_snapshot_without_warning(self, tmp_path):
        _write_ticket(tmp_path, _LIVE_TICKET_ID, ["live.py"])
        files, warnings = self._resolve(_dispatch(_LIVE_TICKET_ID, ["snap.py"]), tmp_path)
        assert files == ["live.py"]
        assert warnings == []

    def test_does_not_mutate_input_dispatch(self, tmp_path):
        _write_ticket(tmp_path, _LIVE_TICKET_ID, ["live.py"])
        original = _dispatch(_LIVE_TICKET_ID, ["snap.py"])
        hook_module._with_live_declared_files([original], tmp_path, _RecordingLogger())
        assert original["files"] == ["snap.py"]


# ============================================================================
# MERGE_HEAD 存在時拒絕裸 commit（E2 正向對照：存在 vs 不存在）
# ============================================================================


class TestMergeHeadPresent:
    def test_denied_with_merge_head_no_dispatch(self, monkeypatch, capsys):
        rc = _run_hook(monkeypatch, 'git commit -m "x"', merge_head=True)
        assert rc == 2
        err = capsys.readouterr().err
        assert "git merge --continue" in err
        assert "GIT_EDITOR=true git merge --continue" in err
        assert "MERGE_MSG" in err
        assert "--abort" not in err

    def test_denied_with_merge_head_in_parallel_period(self, monkeypatch, capsys):
        rc = _run_hook(
            monkeypatch,
            'git commit -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"])],
            staged_files=["a.py"],
            merge_head=True,
        )
        assert rc == 2

    def test_not_denied_without_merge_head(self, monkeypatch, capsys):
        rc = _run_hook(monkeypatch, 'git commit -m "x"', merge_head=False)
        assert rc == 0
        assert "git merge --continue" not in capsys.readouterr().err

    def test_amend_still_allowed_with_merge_head(self, monkeypatch, capsys):
        rc = _run_hook(monkeypatch, "git commit --amend --no-edit", merge_head=True)
        assert rc == 0

    def test_all_flag_commit_denied_with_merge_head(self, monkeypatch):
        assert _run_hook(monkeypatch, 'git commit -am "x"', merge_head=True) == 2

    def test_pathspec_commit_denied_with_merge_head(self, monkeypatch):
        assert _run_hook(monkeypatch, 'git commit -m x -- f.py', merge_head=True) == 2


def _real_git(repo: Path, *args: str) -> None:
    import subprocess

    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
    )


class TestMergeInProgressRealRepo:
    """不 mock 偵測函式：真實 repo 中 merge --no-commit 前後各斷言一次。"""

    def test_false_before_and_true_after_merge_no_commit(self, tmp_path):
        _real_git(tmp_path, "init", "-q", "-b", "main")
        (tmp_path / "a.txt").write_text("a\n")
        _real_git(tmp_path, "add", "a.txt")
        _real_git(tmp_path, "commit", "-q", "-m", "base")
        _real_git(tmp_path, "checkout", "-q", "-b", "side")
        (tmp_path / "b.txt").write_text("b\n")
        _real_git(tmp_path, "add", "b.txt")
        _real_git(tmp_path, "commit", "-q", "-m", "side")
        _real_git(tmp_path, "checkout", "-q", "main")
        assert hook_module._merge_in_progress(tmp_path) is False
        _real_git(tmp_path, "merge", "--no-ff", "--no-commit", "side")
        assert hook_module._merge_in_progress(tmp_path) is True


# ============================================================================
# 0.5.0-W1-120.4：偵測目錄（-C > payload cwd > root）與失敗語意
# ============================================================================


def _git_out(repo: Path, *args: str) -> None:
    _real_git(repo, *args)


@pytest.fixture
def main_and_wt(tmp_path):
    main_repo = tmp_path / "main"
    main_repo.mkdir()
    _real_git(main_repo, "init", "-q", "-b", "main")
    (main_repo / "a.txt").write_text("a\n")
    _real_git(main_repo, "add", "a.txt")
    _real_git(main_repo, "commit", "-q", "-m", "base")
    for br in ("side1", "side2"):
        _real_git(main_repo, "checkout", "-q", "-b", br)
        (main_repo / f"{br}.txt").write_text(br)
        _real_git(main_repo, "add", f"{br}.txt")
        _real_git(main_repo, "commit", "-q", "-m", br)
        _real_git(main_repo, "checkout", "-q", "main")
    wt = tmp_path / "wt"
    _real_git(main_repo, "worktree", "add", "-q", "-b", "wtbr", str(wt), "main")
    return main_repo, wt


def _run_real(monkeypatch, command, root, cwd=None, logger_sink=None):
    """不 mock 偵測函式；只固定 root、派發為空。"""
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setattr(hook_module, "get_project_root", lambda: root)
    monkeypatch.setattr(hook_module, "_get_active_dispatches_safe", lambda r: [])
    return main()


class TestMergeDetectDirFourCells:
    """合併位置 x 提交位置。root 固定為主工作樹。"""

    def test_main_merging(self, monkeypatch, main_and_wt):
        main_repo, wt = main_and_wt
        _real_git(main_repo, "merge", "--no-ff", "--no-commit", "side1")
        # 主工作樹提交：擋
        assert _run_real(monkeypatch, 'git commit -m x', main_repo, cwd=main_repo) == 2
        # cwd 在 worktree：不擋（原誤擋）
        assert _run_real(monkeypatch, 'git commit -m x', main_repo, cwd=wt) == 0
        # -C worktree：不擋（原誤擋）
        assert _run_real(monkeypatch, f'git -C {wt} commit -m x', main_repo, cwd=main_repo) == 0
        # -C 主工作樹、cwd 在 worktree：擋（-C 優先於 cwd）
        assert _run_real(monkeypatch, f'git -C {main_repo} commit -m x', main_repo, cwd=wt) == 2

    def test_worktree_merging(self, monkeypatch, main_and_wt):
        main_repo, wt = main_and_wt
        _real_git(wt, "merge", "--no-ff", "--no-commit", "side2")
        # 主工作樹提交：不擋
        assert _run_real(monkeypatch, 'git commit -m x', main_repo, cwd=main_repo) == 0
        # cwd 在 worktree：擋
        assert _run_real(monkeypatch, 'git commit -m x', main_repo, cwd=wt) == 2
        # -C worktree：擋（原漏擋）
        assert _run_real(monkeypatch, f'git -C {wt} commit -m x', main_repo, cwd=main_repo) == 2
        # 無 payload cwd 時退回 root（主工作樹）：不擋
        assert _run_real(monkeypatch, 'git commit -m x', main_repo) == 0

    def test_relative_dash_c_uses_payload_cwd(self, monkeypatch, main_and_wt):
        main_repo, wt = main_and_wt
        _real_git(wt, "merge", "--no-ff", "--no-commit", "side2")
        assert _run_real(monkeypatch, 'git -C ../wt commit -m x', main_repo, cwd=main_repo) == 2


class _Sink:
    def __init__(self):
        self.warnings = []

    def warning(self, msg, *args):
        self.warnings.append(msg % args if args else msg)


class TestMergeDetectFailureSemantics:
    def test_failure_fail_open_with_warning(self, monkeypatch, tmp_path):
        sink = _Sink()

        def boom(*a, **k):
            return subprocess.CompletedProcess(a, 128, "", "fatal: not a git repository")

        monkeypatch.setattr(ops_module.subprocess, "run", boom)
        assert hook_module._merge_in_progress(tmp_path, sink) is False
        assert len(sink.warnings) == 1
        assert "rc=128" in sink.warnings[0] and str(tmp_path) in sink.warnings[0]

    def test_timeout_fail_open_with_warning(self, monkeypatch, tmp_path):
        sink = _Sink()

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("git", 10)

        monkeypatch.setattr(ops_module.subprocess, "run", slow)
        assert hook_module._merge_in_progress(tmp_path, sink) is False
        assert len(sink.warnings) == 1 and "TimeoutExpired" in sink.warnings[0]

    def test_no_merge_writes_no_warning(self, main_and_wt):
        main_repo, _ = main_and_wt
        sink = _Sink()
        assert hook_module._merge_in_progress(main_repo, sink) is False
        assert sink.warnings == []

    def test_real_nonexistent_dir_warns(self, tmp_path):
        sink = _Sink()
        assert hook_module._merge_in_progress(tmp_path / "nope", sink) is False
        assert len(sink.warnings) == 1


class TestMergeDetectFailureStderr:
    _MARK = "MERGE_HEAD 偵測失敗，本次未檢查合併狀態"

    def test_rc_failure_writes_stderr(self, monkeypatch, tmp_path, capsys):
        monkeypatch.setattr(
            ops_module.subprocess, "run",
            lambda *a, **k: subprocess.CompletedProcess(a, 128, "", "fatal"),
        )
        assert hook_module._merge_in_progress(tmp_path, _Sink()) is False
        err = capsys.readouterr().err
        assert self._MARK in err and str(tmp_path) in err and "rc=128" in err

    def test_exception_writes_stderr(self, monkeypatch, tmp_path, capsys):
        def slow(*a, **k):
            raise subprocess.TimeoutExpired("git", 10)

        monkeypatch.setattr(ops_module.subprocess, "run", slow)
        assert hook_module._merge_in_progress(tmp_path, _Sink()) is False
        assert self._MARK in capsys.readouterr().err

    def test_no_merge_no_stderr(self, main_and_wt, capsys):
        main_repo, _ = main_and_wt
        assert hook_module._merge_in_progress(main_repo, _Sink()) is False
        assert self._MARK not in capsys.readouterr().err


# ============================================================================
# 0.5.0-W1-120.5.1：CHERRY_PICK_HEAD／REVERT_HEAD／rebase 進行中（真實 git，不 mock 偵測）
# ============================================================================

import os


def _g(repo: Path, *args: str, env_extra=None, check=True):
    env = dict(os.environ, GIT_EDITOR="true", **(env_extra or {}))
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=check, capture_output=True, text=True, env=env,
    )


def _conflict_repo(tmp_path: Path) -> Path:
    """main 與 side 對 a.txt 衝突；feat 兩個 commit，第一個與 main 衝突。"""
    r = tmp_path / "r"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("base\n")
    _g(r, "add", "a.txt")
    _g(r, "commit", "-q", "-m", "base")
    for br, txt in (("side", "side\n"), ("feat", "feat\n")):
        _g(r, "checkout", "-q", "-b", br, "main")
        (r / "a.txt").write_text(txt)
        _g(r, "commit", "-q", "-am", br)
        if br == "feat":
            (r / "f2.txt").write_text("f2\n")
            _g(r, "add", "f2.txt")
            _g(r, "commit", "-q", "-m", "feat2")
    _g(r, "checkout", "-q", "main")
    (r / "a.txt").write_text("main\n")
    _g(r, "commit", "-q", "-am", "main2")
    return r


def _resolve(r: Path):
    (r / "a.txt").write_text("resolved\n")
    _g(r, "add", "a.txt")


class TestPendingOperationRealGit:
    def test_clean_is_none(self, tmp_path):
        r = _conflict_repo(tmp_path)
        assert hook_module._other_operation_state(r) is None
        assert _run_real(pytest.MonkeyPatch(), 'git commit -m x', r, cwd=r) == 0

    def test_cherry_pick_denied(self, monkeypatch, tmp_path, capsys):
        r = _conflict_repo(tmp_path)
        _g(r, "cherry-pick", "side", check=False)
        _resolve(r)
        assert hook_module._other_operation_state(r) == "cherry-pick"
        assert _run_real(monkeypatch, 'git commit -m x', r, cwd=r) == 2
        err = capsys.readouterr().err
        assert "git cherry-pick --continue" in err and "GIT_EDITOR=true" in err
        assert "--abort" not in err
        assert _run_real(monkeypatch, 'git commit --amend --no-edit', r, cwd=r) == 0

    def test_revert_denied(self, monkeypatch, tmp_path, capsys):
        r = _conflict_repo(tmp_path)
        _g(r, "revert", "--no-commit", "HEAD")
        assert hook_module._other_operation_state(r) == "revert"
        assert _run_real(monkeypatch, 'git commit -m x', r, cwd=r) == 2
        assert "git revert --continue" in capsys.readouterr().err

    def test_rebase_conflict_denied(self, monkeypatch, tmp_path, capsys):
        r = _conflict_repo(tmp_path)
        _g(r, "checkout", "-q", "feat")
        _g(r, "rebase", "main", check=False)
        _resolve(r)
        assert hook_module._other_operation_state(r) == "rebase"
        assert _run_real(monkeypatch, 'git commit -m x', r, cwd=r) == 2
        assert "git rebase --continue" in capsys.readouterr().err

    def test_rebase_edit_warns_and_allows(self, monkeypatch, tmp_path, capsys):
        r = _conflict_repo(tmp_path)
        _g(r, "checkout", "-q", "side")
        _g(r, "rebase", "-i", "main~1", check=False,
           env_extra={"GIT_SEQUENCE_EDITOR": "sed -i.bak 's/^pick/edit/'"})
        assert (r / ".git" / "rebase-merge" / "amend").exists()
        assert hook_module._other_operation_state(r) == "rebase-edit"
        assert _run_real(monkeypatch, 'git commit -m x', r, cwd=r) == 0
        assert "rebase 在 edit 停下" in capsys.readouterr().err
        assert _run_real(monkeypatch, 'git commit --amend --no-edit', r, cwd=r) == 0

    def test_unparsable_denied_when_not_parallel(self, monkeypatch, tmp_path, capsys):
        r = _conflict_repo(tmp_path)
        _g(r, "cherry-pick", "side", check=False)
        assert _run_real(monkeypatch, 'git commit -m "unterminated', r, cwd=r) == 2
        assert "cherry-pick" in capsys.readouterr().err

    def test_unparsable_warns_when_clean(self, monkeypatch, tmp_path):
        r = _conflict_repo(tmp_path)
        assert _run_real(monkeypatch, 'git commit -m "unterminated', r, cwd=r) == 0

    def test_dash_c_and_cwd_order(self, monkeypatch, main_and_wt, tmp_path):
        main_repo, wt = main_and_wt
        _g(wt, "cherry-pick", "side2", check=False)  # 乾淨 pick 會直接提交
        _g(wt, "cherry-pick", "--abort", check=False)
        # worktree 內製造 revert 進行中；主工作樹不受影響
        _g(wt, "revert", "--no-commit", "HEAD", check=False)
        assert _run_real(monkeypatch, 'git commit -m x', main_repo, cwd=main_repo) == 0
        assert _run_real(monkeypatch, 'git commit -m x', main_repo, cwd=wt) == 2
        assert _run_real(monkeypatch, f'git -C {wt} commit -m x', main_repo, cwd=main_repo) == 2

    def test_detect_failure_fail_open_dual_channel(self, tmp_path, capsys):
        sink = _Sink()
        assert hook_module._other_operation_state(tmp_path / "nope", sink) is None
        assert len(sink.warnings) == 1
        assert "偵測失敗" in capsys.readouterr().err


class TestPendingOperationMutation:
    """變異確認：偵測函式失效（恆回 None）時正向對照必須翻紅。"""

    def test_blind_detector_lets_cherry_pick_through(self, monkeypatch, tmp_path):
        r = _conflict_repo(tmp_path)
        _g(r, "cherry-pick", "side", check=False)
        monkeypatch.setattr(ops_module, "_other_operation_state", lambda *a, **k: None)
        assert _run_real(monkeypatch, 'git commit -m x', r, cwd=r) == 0


# ============================================================================
# scan 模式：僅掃描命中的呼叫比照無法解析（0.5.0-W1-120.7.9.2）
# ============================================================================

_SCAN_ONLY_COMMANDS = [
    "find . -exec git commit -m x \\;",
    "taskset 0x1 git commit -m x",
    "strace git commit -m x",
]


class TestScanOnlyTreatedAsUnparsable:
    @pytest.mark.parametrize("command", _SCAN_ONLY_COMMANDS)
    def test_parallel_blocks(self, monkeypatch, capsys, command):
        exit_code = _run_hook(
            monkeypatch, command, dispatches=[_dispatch("T-1", ["a.py"])]
        )
        assert exit_code == 2
        assert "無法安全解析" in capsys.readouterr().err

    @pytest.mark.parametrize("command", _SCAN_ONLY_COMMANDS)
    def test_non_parallel_warns(self, monkeypatch, capsys, command):
        exit_code = _run_hook(monkeypatch, command, dispatches=[])
        assert exit_code == 0
        assert "無法安全解析" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "command", ["grep git commit notes.txt", "grep 'git commit' notes.txt", "man git-commit"]
    )
    def test_text_lookup_not_blocked_when_non_parallel(self, monkeypatch, capsys, command):
        assert _run_hook(monkeypatch, command, dispatches=[]) == 0

    def test_position_hit_parallel_unchanged(self, monkeypatch, capsys):
        exit_code = _run_hook(
            monkeypatch, 'git commit -m "x"',
            dispatches=[_dispatch("T-1", ["a.py"]), _dispatch("T-2", ["b.py"])],
            staged_files=["a.py", "b.py"],
        )
        assert exit_code == 2
        assert "無法安全解析" not in capsys.readouterr().err

    def test_position_hit_non_parallel_unchanged(self, monkeypatch, capsys):
        assert _run_hook(monkeypatch, 'git commit -m "x"', dispatches=[]) == 0
        assert "無法安全解析" not in capsys.readouterr().err

    def test_mutation_without_scan_parallel_scan_only_slips_through(self, monkeypatch):
        """變異確認：移除 scan=True 後，僅掃描命中輸入在並行期放行（證明測試有鑑別力）。"""
        orig = hook_module.find_git_invocations
        monkeypatch.setattr(
            hook_module, "find_git_invocations",
            lambda c, s, *a, **k: orig(c, s),
        )
        exit_code = _run_hook(
            monkeypatch, "find . -exec git commit -m x \\;",
            dispatches=[_dispatch("T-1", ["a.py"])],
        )
        assert exit_code == 0


# ============================================================================
# 無法解析成因區分：tokenize 失敗 vs 僅掃描命中（0.5.0-W1-120.7.10）
# ============================================================================


class TestParseCauseMessages:
    @pytest.mark.parametrize("parallel", [True, False])
    def test_tokenize_failure_message(self, monkeypatch, capsys, parallel):
        dispatches = [_dispatch("T-1", ["a.py"])] if parallel else []
        _run_hook(monkeypatch, 'git commit -m "unterminated', dispatches=dispatches)
        err = capsys.readouterr().err
        assert "未閉合引號" in err
        assert "非命令位置" not in err

    @pytest.mark.parametrize("parallel", [True, False])
    def test_scan_only_message(self, monkeypatch, capsys, parallel):
        dispatches = [_dispatch("T-1", ["a.py"])] if parallel else []
        _run_hook(monkeypatch, "find . -exec git commit -m x \\;", dispatches=dispatches)
        err = capsys.readouterr().err
        assert "非命令位置" in err
        assert "未閉合引號" not in err


# ============================================================================
# 進行中操作偵測涵蓋全部 commit 目標與 GIT_DIR／--git-dir 覆寫目標
# 不 mock 偵測函式；E2：應擋寫法配乾淨倉庫／單一目標的放行對照
# ============================================================================


@pytest.fixture
def merging_and_clean(tmp_path):
    merging = tmp_path / "merging"
    merging.mkdir()
    _real_git(merging, "init", "-q", "-b", "main")
    (merging / "a.txt").write_text("a\n")
    _real_git(merging, "add", "a.txt")
    _real_git(merging, "commit", "-q", "-m", "base")
    _real_git(merging, "checkout", "-q", "-b", "side")
    (merging / "b.txt").write_text("b\n")
    _real_git(merging, "add", "b.txt")
    _real_git(merging, "commit", "-q", "-m", "side")
    _real_git(merging, "checkout", "-q", "main")
    _real_git(merging, "merge", "--no-ff", "--no-commit", "side")
    clean = tmp_path / "clean"
    clean.mkdir()
    _real_git(clean, "init", "-q", "-b", "main")
    return merging, clean


def _run_all_targets(monkeypatch, command, cwd, root):
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setattr(hook_module, "get_project_root", lambda: root)
    monkeypatch.setattr(hook_module, "_get_active_dispatches_safe", lambda r: [])
    monkeypatch.setattr(hook_module, "_get_staged_files", lambda r: [])
    monkeypatch.setattr(hook_module, "_get_unstaged_tracked_files", lambda r: [])
    return main()


class TestPendingOperationAllTargets:
    def test_chained_second_dash_c_targets_merging_checkout_blocks(
        self, monkeypatch, merging_and_clean
    ):
        merging, clean = merging_and_clean
        cmd = f'git -C {clean} commit -m a && git -C {merging} commit -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 2

    def test_git_dir_env_prefix_blocks(self, monkeypatch, merging_and_clean):
        merging, clean = merging_and_clean
        cmd = f'GIT_DIR={merging}/.git GIT_WORK_TREE={merging} git commit -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 2

    def test_git_dir_option_blocks(self, monkeypatch, merging_and_clean):
        merging, clean = merging_and_clean
        cmd = f'git --git-dir={merging}/.git --work-tree={merging} commit -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 2

    def test_git_dir_option_separate_token_blocks(self, monkeypatch, merging_and_clean):
        merging, clean = merging_and_clean
        cmd = f'git --git-dir {merging}/.git commit -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 2

    def test_clean_repo_single_target_passes(self, monkeypatch, merging_and_clean):
        _, clean = merging_and_clean
        cmd = f'git -C {clean} commit -m a'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 0

    def test_chained_both_clean_passes(self, monkeypatch, merging_and_clean, tmp_path):
        _, clean = merging_and_clean
        other = tmp_path / "other"
        other.mkdir()
        _real_git(other, "init", "-q", "-b", "main")
        cmd = f'git -C {clean} commit -m a && git -C {other} commit -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 0

    def test_git_dir_override_to_clean_repo_passes(self, monkeypatch, merging_and_clean):
        _, clean = merging_and_clean
        cmd = f'git --git-dir={clean}/.git commit -m a'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 0


class TestUnresolvableOverrideTargetBlocks:
    """覆寫值含變數或 ~ 而無法靜態解析：保守阻擋（E2：應擋 + 字面路徑放行對照）。"""

    def test_variable_git_dir_blocks(self, monkeypatch, merging_and_clean):
        merging, clean = merging_and_clean
        cmd = f'V={merging}; GIT_DIR=$V/.git GIT_WORK_TREE=$V git commit --allow-empty -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 2

    def test_tilde_git_dir_option_blocks(self, monkeypatch, merging_and_clean):
        _, clean = merging_and_clean
        cmd = 'git --git-dir=~/somewhere/.git commit --allow-empty -m b'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 2

    def test_literal_git_dir_to_clean_repo_still_passes(self, monkeypatch, merging_and_clean):
        _, clean = merging_and_clean
        cmd = f'GIT_DIR={clean}/.git GIT_WORK_TREE={clean} git commit --allow-empty -m a'
        assert _run_all_targets(monkeypatch, cmd, clean, clean) == 0


class _AllLevelsSink:
    """記錄所有級別日誌行（setup_hook_logging 替身；沿用本檔 _Sink 的字串格式化寫法）。"""

    def __init__(self):
        self.lines = []

    def _rec(self, msg, *args, **kwargs):
        self.lines.append(msg % args if args else msg)

    debug = info = warning = error = critical = exception = _rec


class TestBlockLogWording:
    """阻擋日誌措辭依種類分流：無法解析覆寫不得沿用「進行中」樣板（E1 對照：merge 原文不變）。"""

    def _logged(self, monkeypatch, cmd, cwd, root):
        sink = _AllLevelsSink()
        monkeypatch.setattr(hook_module, "setup_hook_logging", lambda name: sink)
        assert _run_all_targets(monkeypatch, cmd, cwd, root) == 2
        return "\n".join(sink.lines)

    def test_unresolvable_override_log_wording(self, monkeypatch, merging_and_clean):
        _, clean = merging_and_clean
        log = self._logged(monkeypatch, "GIT_DIR=$X git commit -m x", clean, clean)
        assert "無法靜態解析" in log
        assert "進行中" not in log
        assert "收尾他方操作" not in log

    def test_merge_in_progress_log_unchanged(self, monkeypatch, merging_and_clean):
        merging, clean = merging_and_clean
        log = self._logged(monkeypatch, f"git -C {merging} commit -m b", clean, clean)
        assert "進行中，裸 commit 會收尾他方操作，阻擋" in log


def test_every_blocking_op_has_deny_message():
    from bare_commit_guard.messages import _build_pending_operation_deny_message

    for op in ops_module._BLOCKING_OPS:
        assert _build_pending_operation_deny_message(op).strip()


# ============================================================================
# 串接多筆 commit 逐筆判定（0.5.0-W1-341.2.1；實測表 A2/B/C/D/E/F）
# ============================================================================

_P2_DISPATCHES = [_dispatch("T-1", ["a.txt"]), _dispatch("T-2", ["b.txt"])]


class TestChainedCommitsJudgedPerInvocation:
    def test_A2_amend_then_bare_denied_with_merge_head(self, monkeypatch):
        """amend ; 裸 commit，MERGE_HEAD：第二筆會收尾他方合併，須擋。"""
        cmd = 'git commit --amend --no-edit ; git commit -m "x"'
        assert _run_hook(monkeypatch, cmd, merge_head=True) == 2

    def test_F_amend_then_all_denied_with_merge_head(self, monkeypatch):
        cmd = 'git commit --amend --no-edit ; git commit -a -m "x"'
        assert _run_hook(monkeypatch, cmd, merge_head=True) == 2

    def test_E_bare_then_all_denied_when_all_absorbs_other_dispatch(self, monkeypatch):
        """P2：staged 僅 a.txt（裸 commit 安全），第二筆 -a 掃入 b.txt。"""
        cmd = 'git commit -m "x" ; git commit -a -m "y"'
        assert _run_hook(
            monkeypatch, cmd,
            dispatches=_P2_DISPATCHES, staged_files=["a.txt"],
            unstaged_files=["b.txt"],
        ) == 2

    def test_B_bare_then_amend_denied_with_merge_head(self, monkeypatch):
        cmd = 'git commit -m "x" && git commit --amend --no-edit'
        assert _run_hook(monkeypatch, cmd, merge_head=True) == 2

    def test_C_amend_then_amend_allowed_with_merge_head(self, monkeypatch):
        cmd = "git commit --amend --no-edit && git commit --amend --no-edit"
        assert _run_hook(monkeypatch, cmd, merge_head=True) == 0

    def test_D_bare_then_bare_denied_with_merge_head(self, monkeypatch):
        cmd = 'git commit -m "x" && git commit -m "y"'
        assert _run_hook(monkeypatch, cmd, merge_head=True) == 2

    def test_bare_then_bare_allowed_in_p2(self, monkeypatch):
        """E1 對照：P2 下兩筆裸 commit 範圍皆安全，維持放行。"""
        cmd = 'git commit -m "x" && git commit -m "y"'
        assert _run_hook(
            monkeypatch, cmd,
            dispatches=_P2_DISPATCHES, staged_files=["a.txt"],
            unstaged_files=["b.txt"],
        ) == 0

    def test_single_all_denied_in_p2_control(self, monkeypatch):
        """G 單筆對照：單筆 -a 在 P2 被擋。"""
        assert _run_hook(
            monkeypatch, 'git commit -a -m "y"',
            dispatches=_P2_DISPATCHES, staged_files=["a.txt"],
            unstaged_files=["b.txt"],
        ) == 2


class TestLiveScopeReadsSharedStateRoot:
    """真實 linked worktree：宣告範圍讀主倉庫現行票，非 WT 舊票（204.1.2.8）。"""

    @pytest.fixture
    def real_wt(self, tmp_path, monkeypatch):
        main_repo = tmp_path / "main"
        main_repo.mkdir()
        _real_git(main_repo, "init", "-q", "-b", "main")
        (main_repo / "a.txt").write_text("a\n")
        _real_git(main_repo, "add", "a.txt")
        _real_git(main_repo, "commit", "-q", "-m", "base")
        wt = tmp_path / "wt"
        _real_git(main_repo, "worktree", "add", "-q", "-b", "wtbr", str(wt), "main")
        _write_ticket(main_repo, _LIVE_TICKET_ID, ["x.py", "y.py"])
        _write_ticket(wt, _LIVE_TICKET_ID, ["old.py"])
        monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
        monkeypatch.chdir(wt)
        from lib import hook_base
        hook_base._MAIN_REPO_ROOT_CACHE.clear()
        return main_repo, wt

    def _run(self, monkeypatch, wt, staged):
        return _run_hook(
            monkeypatch,
            _COMMIT_CMD,
            dispatches=[_dispatch(_LIVE_TICKET_ID, ["old.py"]), _dispatch("T-2", ["y.py"])],
            staged_files=staged,
            project_root=wt,
        )

    def test_reads_main_repo_ticket_not_wt_stale(self, monkeypatch, real_wt):
        """主倉庫票宣告 x、y：staged {x,y} 落在該派發內放行（WT 舊票只宣告 old.py）。"""
        _, wt = real_wt
        assert self._run(monkeypatch, wt, ["x.py", "y.py"]) == 0

    def test_undeclared_staged_still_denied(self, monkeypatch, real_wt):
        """正向對照：z.py 不在任何宣告內，跨派發夾帶仍 DENY。"""
        _, wt = real_wt
        assert self._run(monkeypatch, wt, ["x.py", "y.py", "z.py"]) == 2

    def test_e1_identity_state_root_reverts_to_old_behavior(self, monkeypatch, real_wt):
        """E1 對照：state root 換成恆等函式，讀 WT 舊票，同輸入翻為 DENY。"""
        _, wt = real_wt
        monkeypatch.setattr(hook_module, "get_shared_state_root", lambda root=None: root, raising=False)
        assert self._run(monkeypatch, wt, ["x.py", "y.py"]) == 2


# ============================================================================
# commit 以分號或換行接 push（與並行期無關）
# ============================================================================


class TestCommitPushBreakBlocked:
    @pytest.mark.parametrize("command", [
        "git commit -m x; git push",
        "git commit -m x\ngit push",
        "git commit -m x; echo rc=$?; git push",
        "(git -C /repo commit -m x; git push)",
    ])
    @pytest.mark.parametrize("dispatches", [[], [_dispatch("T-1", ["a.py"])]])
    def test_blocked_with_both_exits(self, monkeypatch, capsys, command, dispatches):
        assert _run_hook(monkeypatch, command, dispatches=dispatches) == 2
        err = capsys.readouterr().err
        assert "提交失敗後仍會推送" in err
        assert "&&" in err
        assert "兩個 Bash 呼叫" in err

    @pytest.mark.parametrize("command", [
        "git commit -m x && git push",
        "git commit -m x && echo ok && git push",
        "git commit -m x && git push; echo done",
        "git add a && git commit -m x",
        "git push",
        "git commit -m \"$(cat <<'EOF'\nnote; git push\nEOF\n)\"",
    ])
    def test_allowed(self, monkeypatch, command):
        assert _run_hook(monkeypatch, command) == 0
