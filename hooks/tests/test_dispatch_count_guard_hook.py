#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dispatch-count-guard-hook 測試套件

測試覆蓋（W17-141 stdin field naming bug fix 驗證重點）：
- stdin 欄位 snake_case 解析（hook_event_name）
- PostToolUse 與 UserPromptSubmit 路由命中
- 完整 main() 流程非 fall-through

修復背景：原實作從 stdin 讀取 camelCase（hookEventName），
導致 hook 始終 fall-through 到「未知的 Hook 事件」分支失效。
本測試確保使用官方 spec 的 snake_case 後路由正確命中。
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# 動態載入（檔名含 dash）
hooks_path = Path(__file__).parent.parent
hook_file = hooks_path / "dispatch-count-guard-hook.py"
spec = importlib.util.spec_from_file_location("dispatch_count_guard_hook", hook_file)
dispatch_count_guard_hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dispatch_count_guard_hook)

main = dispatch_count_guard_hook.main
EXIT_SUCCESS = dispatch_count_guard_hook.EXIT_SUCCESS


class TestStdinFieldNaming:
    """W17-141 stdin field naming bug 直接驗證"""

    def test_post_tool_use_routes_to_handler_with_snake_case(self):
        """PostToolUse + snake_case 應路由至 handle_post_tool_use（非 fall-through）"""
        with patch.object(dispatch_count_guard_hook, "setup_hook_logging") as mock_log, \
             patch.object(dispatch_count_guard_hook, "read_json_from_stdin") as mock_stdin, \
             patch.object(dispatch_count_guard_hook, "handle_post_tool_use") as mock_handler:
            mock_log.return_value = MagicMock()
            mock_stdin.return_value = {"hook_event_name": "PostToolUse"}
            mock_handler.return_value = EXIT_SUCCESS

            result = main()

            assert result == EXIT_SUCCESS
            mock_handler.assert_called_once()

    def test_user_prompt_submit_routes_to_handler_with_snake_case(self):
        """UserPromptSubmit + snake_case 應路由至 handle_user_prompt_submit"""
        with patch.object(dispatch_count_guard_hook, "setup_hook_logging") as mock_log, \
             patch.object(dispatch_count_guard_hook, "read_json_from_stdin") as mock_stdin, \
             patch.object(dispatch_count_guard_hook, "handle_user_prompt_submit") as mock_handler:
            mock_log.return_value = MagicMock()
            mock_stdin.return_value = {"hook_event_name": "UserPromptSubmit"}
            mock_handler.return_value = EXIT_SUCCESS

            result = main()

            assert result == EXIT_SUCCESS
            mock_handler.assert_called_once()

    def test_camel_case_does_not_route_regression_guard(self):
        """回歸防護：camelCase（hookEventName）不應命中任何 handler"""
        with patch.object(dispatch_count_guard_hook, "setup_hook_logging") as mock_log, \
             patch.object(dispatch_count_guard_hook, "read_json_from_stdin") as mock_stdin, \
             patch.object(dispatch_count_guard_hook, "handle_post_tool_use") as mock_post, \
             patch.object(dispatch_count_guard_hook, "handle_user_prompt_submit") as mock_submit:
            mock_log.return_value = MagicMock()
            # 模擬 bug 重現：若實作回退用 camelCase，這個 stdin 不會命中任何 handler
            mock_stdin.return_value = {"hookEventName": "PostToolUse"}

            result = main()

            assert result == EXIT_SUCCESS
            mock_post.assert_not_called()
            mock_submit.assert_not_called()

    def test_empty_stdin_exits_success(self):
        """空 stdin 應安全退出"""
        with patch.object(dispatch_count_guard_hook, "setup_hook_logging") as mock_log, \
             patch.object(dispatch_count_guard_hook, "read_json_from_stdin") as mock_stdin:
            mock_log.return_value = MagicMock()
            mock_stdin.return_value = None

            result = main()

            assert result == EXIT_SUCCESS

    def test_unknown_event_exits_success_no_handler(self):
        """未知 event 安全退出，不呼叫 handler"""
        with patch.object(dispatch_count_guard_hook, "setup_hook_logging") as mock_log, \
             patch.object(dispatch_count_guard_hook, "read_json_from_stdin") as mock_stdin, \
             patch.object(dispatch_count_guard_hook, "handle_post_tool_use") as mock_post, \
             patch.object(dispatch_count_guard_hook, "handle_user_prompt_submit") as mock_submit:
            mock_log.return_value = MagicMock()
            mock_stdin.return_value = {"hook_event_name": "SessionStart"}

            result = main()

            assert result == EXIT_SUCCESS
            mock_post.assert_not_called()
            mock_submit.assert_not_called()


class TestFileOwnershipStdinFieldNaming:
    """順帶驗證 file-ownership-guard-hook 的 is_valid_trigger 也用 snake_case"""

    def test_is_valid_trigger_uses_snake_case(self):
        fo_hook_file = hooks_path / "file-ownership-guard-hook.py"
        fo_spec = importlib.util.spec_from_file_location("file_ownership_guard_hook_w17141", fo_hook_file)
        fo_mod = importlib.util.module_from_spec(fo_spec)
        fo_spec.loader.exec_module(fo_mod)

        # snake_case 命中
        assert fo_mod.is_valid_trigger({
            "hook_event_name": "PreToolUse",
            "tool_name": "Agent",
        }) is True

        # camelCase 不命中（回歸防護）
        assert fo_mod.is_valid_trigger({
            "hookEventName": "PreToolUse",
            "toolName": "Agent",
        }) is False


# --- 批次計數：任一 Agent 都計入，讀改寫加鎖（3.9.4-W1-002） ---

KEYWORD_PROMPT = "派三人組審查"
PLAIN_PROMPT = "實作本票"
PARALLEL_ROUNDS = 5
PARALLEL_AGENTS = 6


@pytest.fixture
def sid():
    """獨立 session_id，結束後清理自己的狀態檔。"""
    value = "pytest-dcg-%s" % uuid.uuid4().hex
    yield value
    _state_path(value).unlink(missing_ok=True)


def _state_path(session_id):
    return Path("/tmp/claude-dispatch-batch-%s.json" % session_id)


def _agent_payload(session_id, prompt):
    return {
        "hook_event_name": "PostToolUse", "session_id": session_id,
        "tool_name": "Agent", "tool_input": {"prompt": prompt, "description": "d"},
    }


def _spawn(tmp_path):
    env = dict(os.environ, HOOK_TEST_ISOLATION="1", CLAUDE_PROJECT_DIR=str(tmp_path))
    return subprocess.Popen(
        [sys.executable, str(hook_file)], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )


def _send(process, payload):
    out, err = process.communicate(json.dumps(payload), timeout=60)
    assert process.returncode == 0, err
    return out, err


def _dispatch(tmp_path, session_id, *prompts):
    for prompt in prompts:
        _send(_spawn(tmp_path), _agent_payload(session_id, prompt))


def _submit(tmp_path, session_id):
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": session_id, "prompt": "next"}
    return _send(_spawn(tmp_path), payload)


def _read_state(session_id):
    return json.loads(_state_path(session_id).read_text(encoding="utf-8"))


@pytest.mark.parametrize("position", [0, 1, 2], ids=["first", "middle", "last"])
def test_every_agent_counted_regardless_of_keyword_position(tmp_path, sid, position):
    prompts = [PLAIN_PROMPT] * 3
    prompts[position] = KEYWORD_PROMPT
    _dispatch(tmp_path, sid, *prompts)
    state = _read_state(sid)
    assert (state["actual"], state["expected"]) == (3, 3)
    _, err = _submit(tmp_path, sid)
    assert "派發計數警告" not in err
    assert not _state_path(sid).exists()


def test_under_dispatch_still_warns(tmp_path, sid):
    """正向對照：宣稱 3、實派 2（關鍵字在後）仍警告，且印出正確的實際數。"""
    _dispatch(tmp_path, sid, PLAIN_PROMPT, KEYWORD_PROMPT)
    out, err = _submit(tmp_path, sid)
    assert "實際派發數量: 2" in err
    assert "Dispatch Count Guard" in out


def test_batch_without_keyword_is_silent(tmp_path, sid):
    _dispatch(tmp_path, sid, PLAIN_PROMPT, PLAIN_PROMPT)
    assert _read_state(sid)["expected"] == 0
    out, err = _submit(tmp_path, sid)
    assert "派發計數警告" not in err
    assert "Dispatch Count Guard" not in out
    assert not _state_path(sid).exists()


def test_later_keyword_raises_expected_and_merges(tmp_path, sid):
    _dispatch(tmp_path, sid, "double-track 進行", KEYWORD_PROMPT, "double-track 進行")
    state = _read_state(sid)
    assert state["expected"] == 3
    assert state["keywords"] == ["double-track", "三人組"]
    assert state["matched_clauses"] == ["double-track 進行", KEYWORD_PROMPT]


def test_concurrent_agents_lose_no_count(tmp_path):
    distribution = []
    for _ in range(PARALLEL_ROUNDS):
        session_id = "pytest-dcg-%s" % uuid.uuid4().hex
        processes = [_spawn(tmp_path) for _ in range(PARALLEL_AGENTS)]
        time.sleep(0.5)  # 等行程完成啟動後同時送入 payload，製造重疊
        payload = json.dumps(_agent_payload(session_id, KEYWORD_PROMPT))
        for process in processes:
            process.stdin.write(payload)
            process.stdin.close()
            process.stdin = None
        for process in processes:
            process.communicate(timeout=60)
        try:
            distribution.append(_read_state(session_id)["actual"])
        except (OSError, ValueError):
            distribution.append(None)
        _state_path(session_id).unlink(missing_ok=True)
    assert distribution == [PARALLEL_AGENTS] * PARALLEL_ROUNDS


def _run_in_process(monkeypatch, state_file, payload):
    monkeypatch.setattr(
        dispatch_count_guard_hook, "get_batch_state_file", lambda *a, **kw: state_file
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    return main()


@pytest.mark.parametrize("content", [None, b"", b"{broken", b"[1]", b"{}", b"\xff\xfe"],
                         ids=["absent", "empty", "broken", "non-dict", "empty-dict",
                              "undecodable"])
def test_unusable_state_starts_new_batch(monkeypatch, tmp_path, content):
    state_file = tmp_path / "batch.json"
    if content is not None:
        state_file.write_bytes(content)
    _run_in_process(monkeypatch, state_file, _agent_payload("s1", PLAIN_PROMPT))
    assert json.loads(state_file.read_text(encoding="utf-8"))["actual"] == 1


def test_expired_state_starts_new_batch(monkeypatch, tmp_path):
    state_file = tmp_path / "batch.json"
    state_file.write_text(json.dumps({"expected": 3, "actual": 7}), encoding="utf-8")
    past = time.time() - dispatch_count_guard_hook.DISPATCH_BATCH_STATE_TIMEOUT_SECS - 1
    os.utime(state_file, (past, past))
    _run_in_process(monkeypatch, state_file, _agent_payload("s1", PLAIN_PROMPT))
    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert (state["actual"], state["expected"]) == (1, 0)


def test_lock_unavailable_does_not_block(monkeypatch, tmp_path, capsys):
    """鎖被他方持有超過重試上限：寫 stderr、照常計數、exit 0。"""
    from lib.slot_gate import close_locked, try_lock

    state_file = tmp_path / "batch.json"
    lock_path = tmp_path / dispatch_count_guard_hook.LOCK_FILE_NAME
    monkeypatch.setattr(dispatch_count_guard_hook, "LOCK_WAIT_LIMIT_SECONDS", 0.05)
    holder = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert try_lock(holder)
        code = _run_in_process(monkeypatch, state_file, _agent_payload("s1", PLAIN_PROMPT))
    finally:
        close_locked(holder)
    assert code == EXIT_SUCCESS
    assert "取鎖失敗" in capsys.readouterr().err
    assert json.loads(state_file.read_text(encoding="utf-8"))["actual"] == 1


def test_lock_open_error_does_not_block(monkeypatch, tmp_path, capsys):
    state_file = tmp_path / "batch.json"
    (tmp_path / dispatch_count_guard_hook.LOCK_FILE_NAME).mkdir()
    code = _run_in_process(monkeypatch, state_file, _agent_payload("s1", PLAIN_PROMPT))
    assert code == EXIT_SUCCESS
    assert "取鎖失敗" in capsys.readouterr().err
    assert json.loads(state_file.read_text(encoding="utf-8"))["actual"] == 1
