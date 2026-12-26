#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tests for wrap-decision-tripwire-hook.py

涵蓋 12 類測試案例（對應 Phase 2 規格 50+ 測試）：
A. 檔案存在性與 metadata (A1-A5)
B. settings.json 註冊 (B1-B4)
C. S1 consecutive_failures (C1-C10)
D. S2 restrictive_keywords (D1-D8)
E. S3 ana_claim (E1-E7)
F. 重置條件路徑 (F1-F9)
G. 提醒訊息快照 (G1-G5)
H. stderr + 日誌雙通道 (H1-H7)
I. YAML 讀取與 fallback (I1-I8)
J. Source-of-truth 約束 (J1-J6)
K. 文件同步 (K1-K3)
L. Hook 不阻擋 advisory (L1-L3)
"""

import ast
import copy
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml


# ============================================================================
# Paths & Module loader
# ============================================================================

REPO_ROOT = Path(__file__).resolve().parents[3]
HOOK_PATH = REPO_ROOT / ".claude" / "skills" / "wrap-decision" / "hooks" / "wrap-decision-tripwire-hook.py"
CONFIG_PATH = REPO_ROOT / ".claude" / "config" / "wrap-triggers.yaml"
SETTINGS_PATH = REPO_ROOT / ".claude" / "settings.json"
SKILL_PATH = REPO_ROOT / ".claude" / "skills" / "wrap-decision" / "SKILL.md"
CATALOG_PATH = REPO_ROOT / ".claude" / "skills" / "wrap-decision" / "references" / "tripwire-catalog.md"


def _load_hook_module():
    """動態載入 Hook 模組（檔名含 `-` 不能用一般 import）。"""
    spec = importlib.util.spec_from_file_location("wrap_tripwire_hook", HOOK_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _module_of(hook_mod, obj):
    """取得定義該函式/類別的模組物件（鎖行為不鎖位置：時鐘與專案根目錄的
    注入點屬被測行為，其所在模組隨檔案拆分而變，故由符號反查而非寫死模組）。"""
    return sys.modules.get(obj.__module__, hook_mod)  # hook 本體未註冊於 sys.modules


def _impl_sources():
    """hook 本體加上同目錄 tripwire/ 套件各模組（拆分後實作分散於多檔）。"""
    files = [HOOK_PATH] + sorted((HOOK_PATH.parent / "tripwire").glob("*.py"))
    return [f.read_text(encoding="utf-8") for f in files]


@pytest.fixture(scope="module")
def hook_mod():
    return _load_hook_module()


# ============================================================================
# Fixtures
# ============================================================================

# 結構化 fixture 取代字串 + .replace() pattern（W10-063 重構）
# 以 dict 為 source of truth，透過 yaml_fixture() 產生 YAML 文字。
# 變體測試使用 signal_overrides / top_overrides，避免脆弱的字串替換。
DEFAULT_CONFIG = {
    "version": "1.0.0",
    "last_updated": "2026-04-15",
    "settings": {
        "state_file": ".claude/hook-state/wrap-tripwire-state.json",
        "warn_cooldown_seconds": 300,
        "hook_mode": "advisory",
    },
    "signals": [
        {
            "id": "consecutive_failures",
            "enabled": True,
            "event_sources": ["PostToolUse"],
            "tool_matcher": "Task",
            "threshold": 2,
            "reset_conditions": ["agent_success", "ticket_switch", "manual_wrap_invocation"],
            "message_template": (
                "[WRAP Tripwire] 連續 {count} 次代理人失敗（Ticket: {ticket_id}）。\n"
                "你是有選擇的：\n"
                "  /wrap-decision        — 系統性擴增選項\n"
                "  搜尋社群             — 看看有沒有人解決過\n"
                "  建 Ticket 延後       — 回到核心任務\n"
            ),
        },
        {
            "id": "restrictive_keywords",
            "enabled": True,
            "event_sources": ["UserPromptSubmit"],
            "keywords": ["做不到", "沒辦法", "無法", "不支援", "不可能", "impossible", "限制性解法"],
            "match_mode": "substring",
            "case_sensitive": False,
            "min_prompt_length": 20,
            "reset_conditions": ["manual_wrap_invocation"],
            "message_template": (
                "[WRAP Tripwire] 偵測到限制性結論（關鍵字：{matched_keyword}）。\n"
                "你是有選擇的：\n"
                "  /wrap-decision        — 搜尋間接方案\n"
                "  窮盡五問檢查         — tool-discovery.md 規則 1\n"
            ),
        },
        {
            "id": "ana_claim",
            "enabled": True,
            "event_sources": ["PostToolUse"],
            "tool_matcher": "Bash",
            "command_pattern": r"ticket\s+(track\s+)?claim.*\bANA\b|ana[-_]?claim",
            "ticket_type_filter": "ANA",
            "reset_conditions": ["wrap_section_written", "manual_wrap_invocation"],
            "message_template": (
                "[WRAP Tripwire] 你正在 claim ANA Ticket（{ticket_id}）。\n"
                "你是有選擇的：\n"
                "  /wrap-decision        — 執行完整 WRAP 流程\n"
                "  在 Solution 寫三問     — W/A/P 三問\n"
            ),
        },
    ],
    "output": {
        "stderr_prefix": "[WRAP Tripwire]",
    },
}


def yaml_fixture(top_overrides=None, signal_overrides=None):
    """Produce a YAML string from DEFAULT_CONFIG with structured overrides.

    Args:
        top_overrides: dict 覆蓋頂層欄位（如 {"version": "9.9.9"}）。
        signal_overrides: dict of {signal_id: {field: value}}，覆蓋指定 signal 的欄位。

    Returns:
        YAML 字串（UTF-8，allow_unicode）。
    """
    config = copy.deepcopy(DEFAULT_CONFIG)
    if top_overrides:
        config.update(top_overrides)
    if signal_overrides:
        for signal in config["signals"]:
            sid = signal["id"]
            if sid in signal_overrides:
                signal.update(signal_overrides[sid])
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)


# Backward-compat alias: 預設 YAML 文字（等同 yaml_fixture() 無 overrides）
DEFAULT_YAML = yaml_fixture()


@pytest.fixture
def tmp_yaml(tmp_path):
    p = tmp_path / "wrap-triggers.yaml"
    p.write_text(DEFAULT_YAML, encoding="utf-8")
    return p


@pytest.fixture
def tmp_state_path(tmp_path):
    return tmp_path / "state.json"


@pytest.fixture
def frozen_now(hook_mod, monkeypatch):
    """凍結 _now() 返回指定時間。"""
    class Clock:
        t = datetime(2026, 4, 15, 12, 0, 0)

        def advance(self, seconds):
            self.t = self.t + timedelta(seconds=seconds)

        def set(self, dt):
            self.t = dt

    clock = Clock()
    monkeypatch.setattr(_module_of(hook_mod, hook_mod.save_state_atomic), "_now", lambda: clock.t)
    return clock


def _load_config(hook_mod, yaml_path, logger=None):
    if logger is None:
        import logging
        logger = logging.getLogger("test")
    return hook_mod.load_config(Path(yaml_path), logger)


# ============================================================================
# A. 檔案存在性與 metadata
# ============================================================================

class TestA_FileMetadata:
    def test_a1_hook_file_exists(self):
        assert HOOK_PATH.is_file()

    def test_a2_hook_has_pep723_metadata(self):
        head = HOOK_PATH.read_text(encoding="utf-8").splitlines()[:20]
        text = "\n".join(head)
        assert "# /// script" in text
        assert "requires-python" in text
        assert "pyyaml" in text

    def test_a3_yaml_config_file_exists(self):
        assert CONFIG_PATH.is_file()

    def test_a4_yaml_matches_schema_contract(self):
        import yaml
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
        assert "version" in raw
        assert "signals" in raw and isinstance(raw["signals"], list)
        ids = {s["id"] for s in raw["signals"]}
        assert {"consecutive_failures", "restrictive_keywords", "ana_claim"} <= ids
        for s in raw["signals"]:
            assert "event_sources" in s
            assert "reset_conditions" in s
            assert "message_template" in s

    def test_a5_state_json_created_on_first_write(self, hook_mod, tmp_state_path, frozen_now):
        import logging
        logger = logging.getLogger("t")
        state = hook_mod._initial_state()
        state["current_ticket"] = "0.18.0-W10-009"
        hook_mod.save_state_atomic(tmp_state_path, state, logger)
        assert tmp_state_path.exists()
        data = json.loads(tmp_state_path.read_text(encoding="utf-8"))
        assert data["version"] == "1.0.0"
        assert data["current_ticket"] == "0.18.0-W10-009"
        assert "signals" in data


# ============================================================================
# B. settings.json 註冊
# ============================================================================

class TestB_Settings:
    @pytest.fixture
    def settings(self):
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))

    def test_b1_post_tool_use_registered(self, settings):
        found = False
        for entry in settings["hooks"]["PostToolUse"]:
            for h in entry.get("hooks", []):
                if "wrap-decision-tripwire-hook.py" in h.get("command", ""):
                    found = True
        assert found

    def test_b2_user_prompt_submit_registered(self, settings):
        from lib import hook_registry
        settings = hook_registry.merge_dispatch_registry(settings, SETTINGS_PATH.parents[1])
        found = False
        for entry in settings["hooks"]["UserPromptSubmit"]:
            for h in entry.get("hooks", []):
                if "wrap-decision-tripwire-hook.py" in h.get("command", ""):
                    found = True
        assert found

    def test_b3_not_registered_in_other_events(self, settings):
        for ev in ("PreToolUse", "SessionStart", "Stop"):
            for entry in settings["hooks"].get(ev, []):
                for h in entry.get("hooks", []):
                    assert "wrap-decision-tripwire-hook.py" not in h.get("command", ""), \
                        "hook should not register to {}".format(ev)

    def test_b4_no_duplicate_post_tool_use_entries(self, settings):
        """HIGH #2: PostToolUse 全捕策略 — Hook 只能出現在 1 個 entry。"""
        count = 0
        for entry in settings["hooks"]["PostToolUse"]:
            for h in entry.get("hooks", []):
                if "wrap-decision-tripwire-hook.py" in h.get("command", ""):
                    count += 1
        assert count == 1, "Expect exactly 1 PostToolUse registration, got {}".format(count)


# ============================================================================
# Helper: build events
# ============================================================================

def make_post_tool_use_task(tool_response, cwd=None):
    return {
        "hook_event_name": "PostToolUse",
        "tool_name": "Task",
        "tool_input": {},
        "tool_response": tool_response,
        "cwd": str(cwd) if cwd else "/tmp",
    }


def make_post_tool_use_bash(command, cwd=None):
    return {
        "hook_event_name": "PostToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "tool_response": {},
        "cwd": str(cwd) if cwd else "/tmp",
    }


def make_user_prompt(prompt, cwd=None):
    return {
        "hook_event_name": "UserPromptSubmit",
        "prompt": prompt,
        "cwd": str(cwd) if cwd else "/tmp",
    }


# ============================================================================
# C. S1 consecutive_failures
# ============================================================================

class TestC_S1:
    @pytest.fixture
    def strategy(self, hook_mod):
        return hook_mod.ConsecutiveFailuresStrategy()

    @pytest.fixture
    def sd_s1(self, hook_mod, tmp_yaml):
        cfg = _load_config(hook_mod, tmp_yaml)
        return next(s for s in cfg.signals if s.id == "consecutive_failures")

    def test_c1_first_failure_no_warn(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        event = make_post_tool_use_task({"status": "failed", "error": "boom"})
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert result.hit is True
        assert result.count == 1
        assert result.should_warn is False
        state = strategy.apply(state, result, "T-1")
        assert state["signals"]["consecutive_failures"]["count"] == 1

    def test_c2_second_failure_warns(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        state["signals"]["consecutive_failures"] = {"count": 1}
        event = make_post_tool_use_task({"status": "failed"})
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert result.count == 2
        assert result.should_warn is True

    def test_c3_success_resets_count(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        state["signals"]["consecutive_failures"] = {"count": 2}
        event = make_post_tool_use_task({"status": "ok", "message": "all good"})
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert result.hit is False
        assert result.reset is True
        state = strategy.apply(state, result, "T-1")
        assert state["signals"]["consecutive_failures"]["count"] == 0

    def test_c4_ticket_switch_resets(self, hook_mod):
        state = hook_mod._initial_state()
        state["current_ticket"] = "T-A"
        state["signals"]["consecutive_failures"] = {"count": 2}
        state = hook_mod.apply_ticket_switch_reset(state, "T-B")
        assert state["current_ticket"] == "T-B"
        assert state["signals"] == {}

    def test_c5_cooldown_suppresses_but_count_still_accumulates(self, hook_mod, strategy, sd_s1, frozen_now):
        """Phase 3a §2 #6 決策：cooldown 內仍累加 count。"""
        import logging
        state = hook_mod._initial_state()
        # 上次提醒於 60 秒前；count=2
        state["signals"]["consecutive_failures"] = {
            "count": 2,
            "last_warned_at": (frozen_now.t - timedelta(seconds=60)).isoformat(),
        }
        event = make_post_tool_use_task({"status": "failed"})
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        # count 仍累加到 3
        assert result.count == 3
        # cooldown 還在（60 < 300）
        state = strategy.apply(state, result, "T-1")
        assert hook_mod.in_cooldown(state, "consecutive_failures", 300) is True

    def test_c6_after_cooldown_warns_again(self, hook_mod, frozen_now):
        state = hook_mod._initial_state()
        state["signals"]["consecutive_failures"] = {
            "count": 2,
            "last_warned_at": (frozen_now.t - timedelta(seconds=301)).isoformat(),
        }
        assert hook_mod.in_cooldown(state, "consecutive_failures", 300) is False

    def test_c7_failure_detection_primary_marker(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        event = make_post_tool_use_task({"status": "failed"})
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert result.hit is True

    def test_c8_report_keywords_not_failure(self, hook_mod, strategy, sd_s1):
        """E2：前景代理人報告含 error / failed 字樣的 PostToolUse 不計為失敗。"""
        import logging
        state = hook_mod._initial_state()
        state["signals"]["consecutive_failures"] = {"count": 1}
        event = make_post_tool_use_task(
            {"output": "...Exception thrown; error handled; 2 tests failed then fixed..."})
        event["tool_name"] = "Agent"
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert result.hit is False
        assert result.reset is True

    def test_c11_agent_failure_event_counts(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        event = {"hook_event_name": "PostToolUseFailure", "tool_name": "Agent",
                 "error": "Agent type not found", "cwd": "/tmp"}
        r1 = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert r1.hit is True and r1.count == 1 and r1.should_warn is False
        state = strategy.apply(state, r1, "T-1")
        r2 = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert r2.count == 2 and r2.should_warn is True

    def test_c12_agent_success_resets_after_failure(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        fail = {"hook_event_name": "PostToolUseFailure", "tool_name": "Agent", "cwd": "/tmp"}
        ok = {"hook_event_name": "PostToolUse", "tool_name": "Agent",
              "tool_response": {"status": "completed"}, "cwd": "/tmp"}
        lg = logging.getLogger("t")
        state = strategy.apply(state, strategy.detect(fail, state, sd_s1, "T-1", lg), "T-1")
        state = strategy.apply(state, strategy.detect(ok, state, sd_s1, "T-1", lg), "T-1")
        assert state["signals"]["consecutive_failures"]["count"] == 0
        r = strategy.detect(fail, state, sd_s1, "T-1", lg)
        assert r.count == 1 and r.should_warn is False

    def test_c13_production_yaml_agent_and_failure_source(self, hook_mod):
        import logging
        cfg = hook_mod.load_config(
            Path(__file__).resolve().parents[2] / "config" / "wrap-triggers.yaml",
            logging.getLogger("t"))
        sd = next(s for s in cfg.signals if s.id == "consecutive_failures")
        assert sd.tool_matcher == "Agent"
        assert "PostToolUseFailure" in sd.event_sources
        assert "keywords" not in (sd.raw.get("failure_detection") or {})

    def test_c14_settings_registers_failure_event_for_agent(self):
        settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        hits = [e for e in settings["hooks"]["PostToolUseFailure"]
                if e.get("matcher") == "Agent" and any(
                    "wrap-decision-tripwire-hook.py" in h.get("command", "")
                    for h in e.get("hooks", []))]
        assert len(hits) == 1

    def test_c9_non_task_tool_ignored(self, hook_mod, strategy, sd_s1):
        import logging
        state = hook_mod._initial_state()
        event = make_post_tool_use_bash("echo error")
        result = strategy.detect(event, state, sd_s1, "T-1", logging.getLogger("t"))
        assert result.hit is False

    def test_c10_clock_rewind_treated_as_cooldown_elapsed(self, hook_mod, frozen_now):
        state = hook_mod._initial_state()
        # last_warned_at 比現在還晚
        state["signals"]["consecutive_failures"] = {
            "last_warned_at": (frozen_now.t + timedelta(seconds=60)).isoformat(),
        }
        assert hook_mod.in_cooldown(state, "consecutive_failures", 300) is False


# ============================================================================
# D. S2 restrictive_keywords
# ============================================================================

class TestD_S2:
    @pytest.fixture
    def strategy(self, hook_mod):
        return hook_mod.RestrictiveKeywordsStrategy()

    @pytest.fixture
    def sd_s2(self, hook_mod, tmp_yaml):
        cfg = _load_config(hook_mod, tmp_yaml)
        return next(s for s in cfg.signals if s.id == "restrictive_keywords")

    def test_d1_keyword_match_triggers(self, hook_mod, strategy, sd_s2):
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("這個功能做不到啦不可能實現的我想我們應該放棄")
        result = strategy.detect(event, state, sd_s2, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.matched_keyword in {"做不到", "不可能"}

    def test_d2_short_prompt_filtered(self, hook_mod, strategy, sd_s2):
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("無法")
        result = strategy.detect(event, state, sd_s2, None, logging.getLogger("t"))
        assert result.hit is False

    def test_d3_case_insensitive_match(self, hook_mod, strategy, sd_s2):
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("This is IMPOSSIBLE to achieve in current setup here yo")
        result = strategy.detect(event, state, sd_s2, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.matched_keyword.lower() == "impossible"

    def test_d4_chinese_english_mix(self, hook_mod, strategy, sd_s2):
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("這 impossible 啦真的沒辦法解決現在這個情況了")
        result = strategy.detect(event, state, sd_s2, None, logging.getLogger("t"))
        assert result.hit is True

    def test_d5_no_keyword_no_warning(self, hook_mod, strategy, sd_s2):
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("請幫我分析這個 ticket 的 acceptance 條件並建立測試案例")
        result = strategy.detect(event, state, sd_s2, None, logging.getLogger("t"))
        assert result.hit is False

    def test_d7_keywords_loaded_from_yaml(self, hook_mod, tmp_path):
        """修改 YAML keywords 改變 Hook 行為（反硬編碼證明）。"""
        custom_yaml = tmp_path / "custom.yaml"
        custom_yaml.write_text(
            yaml_fixture(signal_overrides={"restrictive_keywords": {"keywords": ["專案特殊詞XYZ"]}}),
            encoding="utf-8",
        )
        cfg = _load_config(hook_mod, custom_yaml)
        sd = next(s for s in cfg.signals if s.id == "restrictive_keywords")
        assert sd.keywords == ["專案特殊詞XYZ"]

        import logging
        strat = hook_mod.RestrictiveKeywordsStrategy()
        state = hook_mod._initial_state()
        event = make_user_prompt("這裡涉及 專案特殊詞XYZ 的處理方式討論")
        result = strat.detect(event, state, sd, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.matched_keyword == "專案特殊詞XYZ"

    def test_d8_cooldown_applies(self, hook_mod, frozen_now):
        state = hook_mod._initial_state()
        state["signals"]["restrictive_keywords"] = {
            "last_warned_at": (frozen_now.t - timedelta(seconds=60)).isoformat(),
        }
        assert hook_mod.in_cooldown(state, "restrictive_keywords", 300) is True


# ============================================================================
# D2. S2 context-aware filter（黑名單版）— W10-058.1.1.2
# ============================================================================

class TestD3_FrameworkMessageSkip:
    """非使用者撰寫回合（agent-message／cross-session-message）不套用 restrictive_keywords。"""

    REPORT = "交回報告：此路徑目前無法判定歸因，已列為已知限制，請 PM 後續處理"
    PREFIXES = ["<agent-message", "<cross-session-message", "<teammate-message",
                "[Subagent hand-back]"]

    @staticmethod
    def _sd(hook_mod, tmp_yaml, prefixes):
        overrides = {"restrictive_keywords": {"skip_prompt_prefixes": prefixes}}
        tmp_yaml.write_text(yaml_fixture(signal_overrides=overrides), encoding="utf-8")
        cfg = _load_config(hook_mod, tmp_yaml)
        return next(s for s in cfg.signals if s.id == "restrictive_keywords")

    def _detect(self, hook_mod, sd, prompt):
        import logging
        return hook_mod.RestrictiveKeywordsStrategy().detect(
            make_user_prompt(prompt), hook_mod._initial_state(), sd, None,
            logging.getLogger("t"))

    def test_e1_user_authored_restrictive_still_triggers(self, hook_mod, tmp_yaml):
        sd = self._sd(hook_mod, tmp_yaml, self.PREFIXES)
        result = self._detect(hook_mod, sd, self.REPORT)
        assert result.hit is True
        assert result.should_warn is True
        assert result.matched_keyword == "無法"

    @pytest.mark.parametrize("marker", [
        # 真實誤報當時 prompt 的逐字開頭（第一行為固定引導句）
        "Another Claude session sent a message:\n"
        "<agent-message from=\"imp-306-5\">\n[Subagent hand-back] ",
        "Another Claude session sent a message:\n"
        "<teammate-message teammate_id=\"incident-314\" color=\"blue\">\n",
        "  <cross-session-message>\n",
        "[Subagent hand-back]\n",
    ])
    def test_e2_framework_marked_turn_does_not_trigger(self, hook_mod, tmp_yaml, marker):
        sd = self._sd(hook_mod, tmp_yaml, self.PREFIXES)
        result = self._detect(hook_mod, sd, marker + self.REPORT)
        assert result.hit is False
        assert result.should_warn is False
        assert result.log_reason == "framework_message"

    def test_marker_beyond_scan_range_is_known_miss(self, hook_mod, tmp_yaml):
        """已知漏判：標記在開頭 3 行之外時視為使用者回合，照常觸發。"""
        sd = self._sd(hook_mod, tmp_yaml, self.PREFIXES)
        result = self._detect(hook_mod, sd, "a\nb\nc\n<agent-message>\n" + self.REPORT)
        assert result.hit is True

    def test_user_sentence_mentioning_agent_message_still_triggers(self, hook_mod, tmp_yaml):
        """對照：使用者句中提到 agent-message 字樣，不跳過。"""
        sd = self._sd(hook_mod, tmp_yaml, self.PREFIXES)
        prompt = "我看到 <agent-message> 這個標籤，但這個功能目前無法處理，請評估"
        result = self._detect(hook_mod, sd, prompt)
        assert result.hit is True
        assert result.matched_keyword == "無法"

    def test_failure_is_fail_open(self, hook_mod, tmp_yaml, capsys):
        sd = self._sd(hook_mod, tmp_yaml, self.PREFIXES)
        sd.skip_prompt_prefixes = [None]  # startswith(None) 會拋 TypeError
        result = self._detect(hook_mod, sd, self.REPORT)
        assert result.hit is True
        assert "fail-open" in capsys.readouterr().err

    def test_production_yaml_declares_markers(self, hook_mod):
        import logging
        cfg = hook_mod.load_config(CONFIG_PATH, logging.getLogger("t"))
        sd = next(s for s in cfg.signals if s.id == "restrictive_keywords")
        for marker in ("<agent-message", "<cross-session-message", "<teammate-message"):
            assert marker in sd.skip_prompt_prefixes
        real = ("Another Claude session sent a message:\n"
                "<teammate-message teammate_id=\"x\">\n")
        assert self._detect(hook_mod, sd, real + self.REPORT).hit is False
        assert self._detect(hook_mod, sd, self.REPORT).hit is True


class TestD2_ContextBlacklist:
    """W10-058.1.1.2：context-aware filter 黑名單版測試。

    根因：hit 4 案例「Stop 事件只在退出時觸發，不可能『每 turn fire』」中
    「不可能」是技術陳述事實而非 PM 自動駕駛主張，但純 keyword 比對誤判。
    解法：觸發詞前後 ±window 字內含技術語境黑名單詞 → suppress signal。
    """

    @pytest.fixture
    def strategy(self, hook_mod):
        return hook_mod.RestrictiveKeywordsStrategy()

    @pytest.fixture
    def sd_with_blacklist(self, hook_mod, tmp_path):
        """產生帶 context_blacklist 的 SignalDef（覆蓋預設 keywords）。"""
        custom_yaml = tmp_path / "custom_blacklist.yaml"
        custom_yaml.write_text(
            yaml_fixture(signal_overrides={
                "restrictive_keywords": {
                    "keywords": ["不可能", "做不到"],
                    "min_prompt_length": 10,
                    "context_blacklist": {
                        "window": 20,
                        "words": ["事件", "hook", "訊號", "fire"],
                    },
                },
            }),
            encoding="utf-8",
        )
        cfg = _load_config(hook_mod, custom_yaml)
        return next(s for s in cfg.signals if s.id == "restrictive_keywords")

    def test_blacklist_suppresses_hit4_case(self, hook_mod, strategy, sd_with_blacklist):
        """hit 4 原案例：技術語境陳述應被 suppress。"""
        import logging
        # 確認 SignalDef 正確載入 context_blacklist
        assert sd_with_blacklist.context_blacklist is not None
        assert "事件" in sd_with_blacklist.context_blacklist.words

        state = hook_mod._initial_state()
        event = make_user_prompt("Stop 事件只在退出時觸發，不可能『每 turn fire』，所以這是技術限制")
        result = strategy.detect(event, state, sd_with_blacklist, None, logging.getLogger("t"))
        assert result.hit is False
        assert result.log_reason == "context_blacklist"

    def test_blacklist_does_not_suppress_real_pm_speech(self, hook_mod, strategy, sd_with_blacklist):
        """純 PM 限制性主張（無技術詞）應仍觸發。"""
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("這個任務根本不可能完成啦，我們先放棄這個方向吧")
        result = strategy.detect(event, state, sd_with_blacklist, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.matched_keyword == "不可能"

    def test_blacklist_window_boundary(self, hook_mod, strategy, sd_with_blacklist):
        """黑名單詞在 window 內 → suppress；剛好在 window 外 → 觸發。"""
        import logging
        state = hook_mod._initial_state()

        # 案例 A：黑名單詞「事件」距離「不可能」< 20 字 → suppress
        # 「不可能」前 5 字內含「事件」
        prompt_in = "這個 事件 完全不可能解決呢請幫忙"
        event_in = make_user_prompt(prompt_in)
        result_in = strategy.detect(event_in, state, sd_with_blacklist, None, logging.getLogger("t"))
        assert result_in.hit is False, "blacklist within window should suppress"

        # 案例 B：黑名單詞「事件」距離「不可能」> 20 字 → 觸發
        # 構造：事件 + 30 字 padding + 不可能
        padding = "啊" * 30
        prompt_out = "事件" + padding + "不可能解決問題的這個方法"
        event_out = make_user_prompt(prompt_out)
        result_out = strategy.detect(event_out, state, sd_with_blacklist, None, logging.getLogger("t"))
        assert result_out.hit is True, "blacklist outside window should not suppress"
        assert result_out.matched_keyword == "不可能"

    def test_no_blacklist_config_keeps_original_behavior(self, hook_mod, tmp_yaml):
        """無 context_blacklist 配置時行為與原始一致（向後相容）。"""
        import logging
        cfg = _load_config(hook_mod, tmp_yaml)
        sd = next(s for s in cfg.signals if s.id == "restrictive_keywords")
        assert sd.context_blacklist is None  # DEFAULT_CONFIG 未含 context_blacklist

        strat = hook_mod.RestrictiveKeywordsStrategy()
        state = hook_mod._initial_state()
        # 即使含「事件」等技術詞，無 blacklist 配置 → 仍觸發
        event = make_user_prompt("Stop 事件只在退出時觸發，不可能每 turn fire 啦")
        result = strat.detect(event, state, sd, None, logging.getLogger("t"))
        assert result.hit is True


# ============================================================================
# E. S3 ana_claim
# ============================================================================

class TestE_S3:
    @pytest.fixture
    def strategy(self, hook_mod):
        return hook_mod.AnaClaimStrategy()

    @pytest.fixture
    def sd_s3(self, hook_mod, tmp_yaml):
        cfg = _load_config(hook_mod, tmp_yaml)
        return next(s for s in cfg.signals if s.id == "ana_claim")

    @pytest.fixture
    def fake_project(self, tmp_path, hook_mod, monkeypatch):
        root = tmp_path / "proj"
        tickets_dir = root / "docs" / "work-logs" / "v0" / "v0.18" / "v0.18.0" / "tickets"
        tickets_dir.mkdir(parents=True)

        def _write_ticket(tid, type_val, include_wrap=False):
            p = tickets_dir / "{}.md".format(tid)
            body = "---\nid: {}\ntype: {}\n---\n\n# Title\n\n## Solution\n\n".format(tid, type_val)
            if include_wrap:
                body += "## WRAP 三問\n\nW: xxx\n"
            p.write_text(body, encoding="utf-8")

        monkeypatch.setattr(_module_of(hook_mod, hook_mod.AnaClaimStrategy), "get_project_root", lambda: root)
        return _write_ticket, root

    def test_e1_bash_claim_ana_triggers(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        write, _ = fake_project
        write("0.18.0-W9-004", "ANA", include_wrap=False)
        state = hook_mod._initial_state()
        event = make_post_tool_use_bash("ticket track claim 0.18.0-W9-004 ANA")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.ticket_id == "0.18.0-W9-004"

    def test_e2_bash_claim_imp_ignored(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        write, _ = fake_project
        write("0.18.0-W10-009", "IMP", include_wrap=False)
        state = hook_mod._initial_state()
        # command 含 ANA 字樣但 ticket 實際 type=IMP
        event = make_post_tool_use_bash("ticket track claim 0.18.0-W10-009 ANA")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        assert result.hit is False

    def test_e3_alternative_command_pattern(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        write, _ = fake_project
        write("0.18.0-W9-004", "ANA", include_wrap=False)
        state = hook_mod._initial_state()
        event = make_post_tool_use_bash("ana-claim 0.18.0-W9-004")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        # command_pattern 匹配但未必含 ANA ticket type filter；驗證至少 regex matches
        # 此測試主要驗 pattern（第 2 alternation branch）
        # 如果 ticket type=ANA 則 hit=True
        assert result.hit is True

    def test_e4_non_claim_bash_ignored(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        state = hook_mod._initial_state()
        event = make_post_tool_use_bash("ticket track list")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        assert result.hit is False

    def test_e5_wrap_section_written_suppresses(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        write, _ = fake_project
        write("0.18.0-W9-005", "ANA", include_wrap=True)
        state = hook_mod._initial_state()
        event = make_post_tool_use_bash("ticket track claim 0.18.0-W9-005 ANA")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        assert result.hit is False
        assert result.log_reason == "wrap_section_written"

    def test_e6_user_prompt_submit_ignored(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        state = hook_mod._initial_state()
        event = make_user_prompt("claim W9-004 ANA ticket 進行分析作業")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        assert result.hit is False

    def test_e7_frontmatter_unreadable_skips(self, hook_mod, strategy, sd_s3, fake_project):
        import logging
        # 不建立 ticket 檔案
        state = hook_mod._initial_state()
        event = make_post_tool_use_bash("ticket track claim 0.99.0-W99-999 ANA")
        result = strategy.detect(event, state, sd_s3, None, logging.getLogger("t"))
        assert result.hit is False


# ============================================================================
# F. 重置條件路徑
# ============================================================================

class TestF_Resets:
    def test_f1_agent_success_only_affects_s1(self, hook_mod):
        """ConsecutiveFailuresStrategy.apply() 處理 S1 reset；此測試驗 apply 行為。"""
        state = hook_mod._initial_state()
        state["signals"] = {
            "consecutive_failures": {"count": 2},
            "restrictive_keywords": {"last_warned_at": "2026-01-01T00:00:00"},
        }
        strat = hook_mod.ConsecutiveFailuresStrategy()
        result = hook_mod.DetectResult(hit=False, reset=True)
        state = strat.apply(state, result, "T-1")
        assert state["signals"]["consecutive_failures"]["count"] == 0
        assert state["signals"]["restrictive_keywords"]["last_warned_at"] == "2026-01-01T00:00:00"

    def test_f2_ticket_switch_resets_all(self, hook_mod):
        state = hook_mod._initial_state()
        state["current_ticket"] = "T-A"
        state["signals"] = {
            "consecutive_failures": {"count": 2},
            "restrictive_keywords": {"last_warned_at": "2026-01-01T00:00:00"},
            "ana_claim": {"last_claimed_ticket": "X"},
        }
        state = hook_mod.apply_ticket_switch_reset(state, "T-B")
        assert state["current_ticket"] == "T-B"
        assert state["signals"] == {}

    def test_f3_manual_wrap_via_user_prompt(self, hook_mod):
        event = make_user_prompt("/wrap-decision 我想擴增選項因為這個 ticket 有問題")
        assert hook_mod.is_manual_wrap_invocation(event) is True

    def test_f4_manual_wrap_via_bash(self, hook_mod):
        event = make_post_tool_use_bash("/wrap-decision")
        assert hook_mod.is_manual_wrap_invocation(event) is True

    def test_f5_ticket_derivation_env_wins(self, hook_mod, monkeypatch, tmp_path):
        monkeypatch.setenv("TICKET_ID", "ENV-T-1")
        import logging
        t = hook_mod.derive_ticket({}, tmp_path, logging.getLogger("t"))
        assert t == "ENV-T-1"

    def test_f6_ticket_derivation_all_fail_returns_none(self, hook_mod, monkeypatch, tmp_path):
        monkeypatch.delenv("TICKET_ID", raising=False)
        # tmp_path 沒有 dispatch-active.json 也沒有 git repo
        def fake_run(*args, **kwargs):
            raise subprocess.SubprocessError("no git")
        monkeypatch.setattr(subprocess, "run", fake_run)
        import logging
        t = hook_mod.derive_ticket({}, tmp_path, logging.getLogger("t"))
        assert t is None

    def test_f7_manual_wrap_priority_over_keyword(self, hook_mod):
        """含 /wrap-decision 的 prompt 即使含關鍵字，也應先被重置。"""
        event = make_user_prompt("/wrap-decision 我覺得做不到所以來擴增選項")
        assert hook_mod.is_manual_wrap_invocation(event) is True

    def test_f8_dispatch_json_corrupted_fallthrough(self, hook_mod, monkeypatch, tmp_path):
        monkeypatch.delenv("TICKET_ID", raising=False)
        d = tmp_path / ".claude"
        d.mkdir()
        (d / "dispatch-active.json").write_text("not-json{{{", encoding="utf-8")
        def fake_run(*args, **kwargs):
            raise subprocess.SubprocessError("no git")
        monkeypatch.setattr(subprocess, "run", fake_run)
        import logging
        t = hook_mod.derive_ticket({}, tmp_path, logging.getLogger("t"))
        assert t is None  # 損毀 → fallthrough → layer 3 fail → None

    def test_f9_dispatch_json_missing_fallthrough(self, hook_mod, monkeypatch, tmp_path):
        monkeypatch.delenv("TICKET_ID", raising=False)
        def fake_run(*args, **kwargs):
            raise FileNotFoundError("no git")
        monkeypatch.setattr(subprocess, "run", fake_run)
        import logging
        t = hook_mod.derive_ticket({}, tmp_path, logging.getLogger("t"))
        assert t is None

    def test_f10_dispatch_active_real_shape_not_used(self, hook_mod, monkeypatch, tmp_path):
        """實檔形狀 {dispatches: [...]} 並行多筆時不得取任何一張票（全域狀態不可歸屬）。"""
        import json as _json
        import logging
        monkeypatch.delenv("TICKET_ID", raising=False)
        d = tmp_path / ".claude"
        d.mkdir()
        payload = {"dispatches": [
            {"ticket_id": "9.9.9-W1-001", "dispatched_at": "2026-01-01T00:00:00"},
            {"ticket_id": "9.9.9-W1-002", "dispatched_at": "2026-01-01T00:05:00"},
        ]}
        (d / "dispatch-active.json").write_text(_json.dumps(payload), encoding="utf-8")

        def fake_run(*args, **kwargs):
            raise subprocess.SubprocessError("no git")
        monkeypatch.setattr(subprocess, "run", fake_run)
        assert hook_mod.derive_ticket({}, tmp_path, logging.getLogger("t")) is None

    def test_f11_agent_prompt_wins_over_dispatch_active(self, hook_mod, monkeypatch, tmp_path):
        """對照：同一份多筆 dispatch-active 下，Agent 事件仍取 prompt 首行票號。"""
        import json as _json
        import logging
        monkeypatch.delenv("TICKET_ID", raising=False)
        d = tmp_path / ".claude"
        d.mkdir()
        payload = {"dispatches": [
            {"ticket_id": "9.9.9-W1-001", "dispatched_at": "2026-01-01T00:00:00"},
            {"ticket_id": "9.9.9-W1-002", "dispatched_at": "2026-01-01T00:05:00"},
        ]}
        (d / "dispatch-active.json").write_text(_json.dumps(payload), encoding="utf-8")
        event = {"tool_name": "Agent",
                 "tool_input": {"prompt": "Ticket: 9.9.9-W1-001\n任務"}}
        assert hook_mod.derive_ticket(event, tmp_path, logging.getLogger("t")) == "9.9.9-W1-001"


# ============================================================================
# G. 提醒訊息快照
# ============================================================================

class TestG_Message:
    @pytest.fixture
    def cfg(self, hook_mod, tmp_yaml):
        return _load_config(hook_mod, tmp_yaml)

    def test_g1_contains_choice_philosophy(self, hook_mod, cfg):
        sd = next(s for s in cfg.signals if s.id == "consecutive_failures")
        result = hook_mod.DetectResult(hit=True, count=2)
        msg = hook_mod.render_message(sd, result, "0.18.0-W10-009")
        assert "你是有選擇的" in msg

    def test_g2_message_lists_at_least_two_options(self, hook_mod, cfg):
        for sid in ("consecutive_failures", "restrictive_keywords", "ana_claim"):
            sd = next(s for s in cfg.signals if s.id == sid)
            result = hook_mod.DetectResult(hit=True, count=2, matched_keyword="做不到", ticket_id="T-1")
            msg = hook_mod.render_message(sd, result, "T-1")
            # 計算縮排選項行（兩個空格起頭且含 —）
            opt_lines = [line for line in msg.splitlines() if re.match(r"^\s{2,}\S.*—", line)]
            assert len(opt_lines) >= 2, "Signal {} message lacks >=2 options: {!r}".format(sid, msg)

    def test_g3_message_includes_prefix(self, hook_mod, cfg):
        sd = next(s for s in cfg.signals if s.id == "consecutive_failures")
        result = hook_mod.DetectResult(hit=True, count=2)
        msg = hook_mod.render_message(sd, result, "T-1")
        assert "[WRAP Tripwire]" in msg or "[WRAP 絆腳索]" in msg

    def test_g4_dynamic_field_rendering(self, hook_mod, cfg):
        sd = next(s for s in cfg.signals if s.id == "consecutive_failures")
        result = hook_mod.DetectResult(hit=True, count=2)
        msg = hook_mod.render_message(sd, result, "0.18.0-W10-009")
        assert "0.18.0-W10-009" in msg
        assert "2" in msg

    def test_g5_no_state_snapshot_leaked(self, hook_mod, cfg):
        sd = next(s for s in cfg.signals if s.id == "consecutive_failures")
        result = hook_mod.DetectResult(hit=True, count=2)
        msg = hook_mod.render_message(sd, result, "T-1")
        assert "last_warned_at" not in msg
        assert "signals" not in msg


# ============================================================================
# H. stderr + 日誌雙通道
# ============================================================================

class TestH_Channels:
    def test_h3_yaml_parse_failure_dual_channel(self, hook_mod, tmp_path, capsys):
        bad = tmp_path / "bad.yaml"
        bad.write_text("::: invalid :::\n  - [", encoding="utf-8")
        import logging
        logger = logging.getLogger("t_h3")
        cfg = hook_mod.load_config(bad, logger)
        assert cfg is None
        err = capsys.readouterr().err
        assert "[WRAP Tripwire]" in err

    def test_h4_state_write_error_does_not_crash(self, hook_mod, tmp_path, capsys):
        """state 寫入失敗應走 except 路徑 + stderr，不 raise。"""
        import logging
        logger = logging.getLogger("t_h4")
        # 讓 parent 指向不存在且無法建立的路徑（用現有檔當作目錄）
        blocker = tmp_path / "blocker"
        blocker.write_text("", encoding="utf-8")
        target = blocker / "nested" / "state.json"
        state = hook_mod._initial_state()
        # 不應拋例外
        hook_mod.save_state_atomic(target, state, logger)
        # stderr 可能輸出或未（取決於是否觸發）；至少不 raise
        # 驗證未建立成功
        assert not target.exists()


# ============================================================================
# I. YAML 讀取與 fallback
# ============================================================================

class TestI_YamlFallback:
    def test_i1_yaml_missing_exits_zero(self, hook_mod, tmp_path, capsys):
        import logging
        cfg = hook_mod.load_config(tmp_path / "not-exist.yaml", logging.getLogger("t_i1"))
        assert cfg is None
        err = capsys.readouterr().err
        assert "config missing" in err

    def test_i2_yaml_parse_failure(self, hook_mod, tmp_path, capsys):
        p = tmp_path / "bad.yaml"
        p.write_text("::: invalid :::\n- [[[[", encoding="utf-8")
        import logging
        cfg = hook_mod.load_config(p, logging.getLogger("t_i2"))
        assert cfg is None

    def test_i3_version_mismatch_best_effort(self, hook_mod, tmp_path, capsys):
        p = tmp_path / "v.yaml"
        p.write_text(yaml_fixture(top_overrides={"version": "9.9.9"}), encoding="utf-8")
        import logging
        cfg = hook_mod.load_config(p, logging.getLogger("t_i3"))
        assert cfg is not None
        assert len(cfg.signals) >= 3
        err = capsys.readouterr().err
        assert "version mismatch" in err

    @pytest.mark.parametrize("version", ["1.2.0", "1.0.1", "1.9.0"])
    def test_i3b_same_major_version_writes_no_stderr(self, hook_mod, tmp_path, capsys, version):
        """同主版號屬相容範圍：不寫 stderr（修正前每個事件寫一行，為紅）"""
        p = tmp_path / "v.yaml"
        p.write_text(yaml_fixture(top_overrides={"version": version}), encoding="utf-8")
        import logging
        cfg = hook_mod.load_config(p, logging.getLogger("t_i3b"))
        assert cfg is not None
        assert capsys.readouterr().err == ""

    def test_i3c_major_mismatch_logs_warning(self, hook_mod, tmp_path, capsys, caplog):
        """正向對照：主版號不符仍記錄警告"""
        import logging
        p = tmp_path / "v.yaml"
        p.write_text(yaml_fixture(top_overrides={"version": "2.0.0"}), encoding="utf-8")
        with caplog.at_level(logging.WARNING, logger="t_i3c"):
            cfg = hook_mod.load_config(p, logging.getLogger("t_i3c"))
        assert cfg is not None
        assert "version mismatch" in caplog.text
        assert "version mismatch" in capsys.readouterr().err

    def test_i3d_repo_config_version_is_compatible(self, hook_mod):
        """釘住 repo 內 wrap-triggers.yaml 的版號在相容範圍，避免下次升版復發"""
        raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
        config_mod = _module_of(hook_mod, hook_mod.load_config)
        assert config_mod.is_compatible_version(str(raw["version"]))

    def test_i4_disabled_signal_skipped_at_parse(self, hook_mod, tmp_path):
        p = tmp_path / "d.yaml"
        # 把 S1 改成 enabled=false
        content = yaml_fixture(signal_overrides={"consecutive_failures": {"enabled": False}})
        p.write_text(content, encoding="utf-8")
        import logging
        cfg = hook_mod.load_config(p, logging.getLogger("t_i4"))
        s1 = next(s for s in cfg.signals if s.id == "consecutive_failures")
        assert s1.enabled is False

    def test_i5_unknown_reset_logged_not_fatal(self, hook_mod, tmp_path, caplog):
        import logging
        p = tmp_path / "u.yaml"
        content = yaml_fixture(signal_overrides={
            "consecutive_failures": {"reset_conditions": ["agent_success", "unknown_reset_xyz"]}
        })
        p.write_text(content, encoding="utf-8")
        cfg = hook_mod.load_config(p, logging.getLogger("t_i5"))
        assert cfg is not None


# ============================================================================
# J. Source-of-truth 約束（AST + 行為證明）
# ============================================================================

class TestJ_SourceOfTruth:
    @pytest.fixture(scope="class")
    def hook_source(self):
        return "\n".join(_impl_sources())

    @pytest.fixture(scope="class")
    def hook_ast(self):
        body = []
        for src in _impl_sources():
            body.extend(ast.parse(src).body)
        return ast.Module(body=body, type_ignores=[])

    def test_j1_yaml_keyword_change_changes_behavior(self, hook_mod, tmp_path):
        """修改 YAML keywords 改變 Hook 行為（核心反硬編碼證明）。"""
        import logging
        custom = tmp_path / "custom.yaml"
        custom.write_text(
            yaml_fixture(signal_overrides={"restrictive_keywords": {"keywords": ["ZZUNIQUEKEY"]}}),
            encoding="utf-8",
        )
        cfg = hook_mod.load_config(custom, logging.getLogger("t"))
        sd = next(s for s in cfg.signals if s.id == "restrictive_keywords")
        strat = hook_mod.RestrictiveKeywordsStrategy()
        # 不應命中 "做不到"
        state = hook_mod._initial_state()
        ev1 = make_user_prompt("這個問題真的做不到啦完全沒辦法啊拜託")
        r1 = strat.detect(ev1, state, sd, None, logging.getLogger("t"))
        assert r1.hit is False
        # 應命中 "ZZUNIQUEKEY"
        ev2 = make_user_prompt("我們這裡用 ZZUNIQUEKEY 作為關鍵字測試")
        r2 = strat.detect(ev2, state, sd, None, logging.getLogger("t"))
        assert r2.hit is True

    def test_j2_threshold_change_via_yaml(self, hook_mod, tmp_path):
        import logging
        custom = tmp_path / "t.yaml"
        custom.write_text(
            yaml_fixture(signal_overrides={"consecutive_failures": {"threshold": 3}}),
            encoding="utf-8",
        )
        cfg = hook_mod.load_config(custom, logging.getLogger("t"))
        sd = next(s for s in cfg.signals if s.id == "consecutive_failures")
        assert sd.threshold == 3
        # 連續 2 次失敗不應觸發（門檻為 3）
        strat = hook_mod.ConsecutiveFailuresStrategy()
        state = hook_mod._initial_state()
        state["signals"]["consecutive_failures"] = {"count": 1}
        event = make_post_tool_use_task({"status": "failed"})
        r = strat.detect(event, state, sd, "T-1", logging.getLogger("t"))
        assert r.count == 2
        assert r.should_warn is False  # threshold=3，count=2 不觸發

    def _module_assigns(self, tree):
        """返回所有 module-level Assign/AnnAssign target 名稱。"""
        names = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.append((t.id, node.value))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.append((node.target.id, node.value))
        return names

    def test_j3_no_hardcoded_keyword_list(self, hook_ast):
        """AST 靜態分析：禁止 module-level 定義 KEYWORDS/TRIGGERS/RESTRICTIVE/IMPOSSIBLE = [...]"""
        forbidden = {"KEYWORDS", "TRIGGERS", "RESTRICTIVE_KEYWORDS", "IMPOSSIBLE_WORDS"}
        for name, value in self._module_assigns(hook_ast):
            if name.upper() in forbidden and isinstance(value, ast.List):
                pytest.fail("Found hardcoded module-level list: {}".format(name))

    def test_j4_hook_reads_yaml(self, hook_source):
        """Hook 程式碼含 yaml.safe_load 與 wrap-triggers.yaml 路徑引用。"""
        assert re.search(r"yaml\.safe_load|yaml\.load", hook_source)
        assert "wrap-triggers.yaml" in hook_source

    def test_j5_no_hardcoded_threshold_in_conditions(self, hook_ast):
        """AST：確認沒有 module-level `threshold = <數字>`。"""
        for name, value in self._module_assigns(hook_ast):
            if name.lower() == "threshold" and isinstance(value, ast.Constant):
                pytest.fail("Found hardcoded threshold constant: {} = {}".format(name, value.value))

    def test_j6_negative_fixture_triggers_ast_failure(self, hook_mod, tmp_path):
        """Negative fixture：注入硬編碼 keyword list 後，AST 檢查應識別出。"""
        fake = tmp_path / "fake_hook.py"
        fake.write_text(textwrap.dedent("""
            KEYWORDS = ["做不到", "沒辦法"]
            THRESHOLD = 2
            def main():
                pass
        """), encoding="utf-8")
        tree = ast.parse(fake.read_text(encoding="utf-8"))
        names = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.append((t.id, node.value))
        forbidden = {"KEYWORDS", "TRIGGERS"}
        found = any(
            n.upper() in forbidden and isinstance(v, ast.List)
            for n, v in names
        )
        assert found is True  # negative fixture 預期被 AST 識別


# ============================================================================
# K. 文件同步
# ============================================================================

class TestK_DocSync:
    # test_k2 / test_k3 已於 0.18.0-W10-104.1 移除，對齊 W11-004 / W13-004
    # wrap-decision SKILL 解耦設計：
    # - W11-004: SKILL.md 通用化，移除「機器可讀版本」與 wrap-triggers.yaml 引用
    # - W13-004: tripwire-catalog.md 不再引用 W10-009（已 completed，無歷史引用義務）
    # 詳見父 ticket 0.18.0-W10-104 結論，禁止為了讓測試通過而還原已解耦的引用。
    # test_k1 保留：其檢查的 placeholder 語句（"實際 Hook 程式碼實作為獨立 Ticket（待建立）"）
    # 仍適用於 catalog 的「不應遺留待辦標記」品質要求。
    def test_k1_catalog_pending_marker_removed(self):
        text = CATALOG_PATH.read_text(encoding="utf-8")
        assert "實際 Hook 程式碼實作為獨立 Ticket（待建立）" not in text


# ============================================================================
# L. Hook 不阻擋（advisory 模式）
# ============================================================================

class TestL_Advisory:
    """integration-ish tests: 跑完整 main() 驗證 exit code=0。"""

    def _run_hook(self, hook_mod, monkeypatch, event, yaml_path, state_path, tmp_path, capsys):
        """呼叫 main() 並回傳 (exit_code, stderr)。"""
        import logging
        # patch config/state 路徑
        monkeypatch.setattr(hook_mod, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(hook_mod, "get_code_root", lambda: tmp_path)
        # 將 yaml 放到預期位置
        target_yaml = tmp_path / ".claude" / "config" / "wrap-triggers.yaml"
        target_yaml.parent.mkdir(parents=True, exist_ok=True)
        target_yaml.write_text(yaml_path.read_text(encoding="utf-8"), encoding="utf-8")
        # patch stdin
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
        # disable env ticket
        monkeypatch.delenv("TICKET_ID", raising=False)
        # 直接 patch derive_ticket 避免觸及真實 git/dispatch 狀態
        monkeypatch.setattr(hook_mod, "derive_ticket",
                            lambda ev, cwd, logger: "TEST-TICKET-0.18-W10-009")
        code = hook_mod.main()
        captured = capsys.readouterr()
        self.last_out = captured.out
        return code, captured.err

    def test_l1_signal_paths_exit_zero(self, hook_mod, monkeypatch, tmp_yaml, tmp_state_path, tmp_path, capsys):
        event = make_user_prompt("這個任務做不到啦完全沒辦法真的不行了拜託")
        code, _ = self._run_hook(hook_mod, monkeypatch, event, tmp_yaml, tmp_state_path, tmp_path, capsys)
        assert code == 0

    def test_l2_yaml_missing_exits_zero(self, hook_mod, monkeypatch, tmp_path, capsys):
        import logging
        monkeypatch.setattr(hook_mod, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(hook_mod, "get_code_root", lambda: tmp_path)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(make_user_prompt("hi"))))
        code = hook_mod.main()
        assert code == 0

    def test_l3_no_signal_exit_zero(self, hook_mod, monkeypatch, tmp_yaml, tmp_state_path, tmp_path, capsys):
        event = make_user_prompt("這是正常的開發需求並不包含任何關鍵字")
        code, _ = self._run_hook(hook_mod, monkeypatch, event, tmp_yaml, tmp_state_path, tmp_path, capsys)
        assert code == 0

    def _run_stdout(self, hook_mod, monkeypatch, events, tmp_yaml, tmp_path, capsys):
        """逐一餵事件給 main()（略過 pytest 環境豁免），回傳最後一次 stdout。"""
        monkeypatch.setattr(hook_mod, "is_pytest_environment", lambda: False)
        out = ""
        for ev in events:
            self._run_hook(hook_mod, monkeypatch, ev, tmp_yaml, None, tmp_path, capsys)
            out = self.last_out
        return out

    def test_l4_prompt_warning_emits_additional_context(
            self, hook_mod, monkeypatch, tmp_yaml, tmp_path, capsys):
        monkeypatch.setattr(hook_mod, "is_pytest_environment", lambda: False)
        event = make_user_prompt("這個功能做不到啦不可能實現的我想我們應該放棄")
        self._run_hook(hook_mod, monkeypatch, event, tmp_yaml, None, tmp_path, capsys)
        out = self.last_out
        data = json.loads(out.strip().splitlines()[-1])
        hso = data["hookSpecificOutput"]
        assert hso["hookEventName"] == "UserPromptSubmit"
        assert "[WRAP" in hso["additionalContext"]

    def test_l5_failure_event_name_follows_payload(
            self, hook_mod, monkeypatch, tmp_yaml, tmp_path, capsys):
        fail = {"hook_event_name": "PostToolUseFailure", "tool_name": "Agent",
                "error": "boom", "cwd": "/tmp"}
        tmp_yaml.write_text(yaml_fixture(signal_overrides={"consecutive_failures": {
            "event_sources": ["PostToolUse", "PostToolUseFailure"]}}), encoding="utf-8")
        out = self._run_stdout(hook_mod, monkeypatch, [fail, fail], tmp_yaml, tmp_path, capsys)
        data = json.loads(out.strip().splitlines()[-1])
        assert data["hookSpecificOutput"]["hookEventName"] == "PostToolUseFailure"
        assert "additionalContext" in data["hookSpecificOutput"]

    def test_l6_no_warning_no_stdout(
            self, hook_mod, monkeypatch, tmp_yaml, tmp_path, capsys):
        out = self._run_stdout(
            hook_mod, monkeypatch, [make_user_prompt("正常需求")], tmp_yaml, tmp_path, capsys)
        assert out.strip() == ""

    def test_l7_path_mention_is_not_manual_invocation(self, hook_mod):
        """E2：訊息含 skill 路徑不判為手動執行；開頭命令形式仍判為手動。"""
        path_msg = "見 .claude/skills/wrap-decision/hooks/wrap-decision-tripwire-hook.py 的說明"
        assert hook_mod.is_manual_wrap_invocation(make_user_prompt(path_msg)) is False
        assert hook_mod.is_manual_wrap_invocation(
            make_post_tool_use_bash("cat .claude/skills/wrap-decision/SKILL.md")) is False
        assert hook_mod.is_manual_wrap_invocation(make_user_prompt("  /wrap-decision")) is True
        assert hook_mod.is_manual_wrap_invocation(make_user_prompt("/wrap-decisions")) is False


# ============================================================================
# M. S4 reflection_depth_challenge（category=reflection_trigger）— W15-018
# ============================================================================
#
# 涵蓋：
#   M1 category 預設值向後相容（未標註 → wrap_standard）
#   M2 category 顯式標註 reflection_trigger 正確解析
#   M3 T6 反思關鍵字觸發（含 "再想想" / "introspection" 等）
#   M4 min_prompt_length 過濾短 prompt
#   M5 S2/S4 cooldown 獨立（S4 觸發不影響 S2）
#   M6 訊息前綴依 category 區分（由 YAML template 驅動）
#
# 設計前提：
#   - S4 複用 RestrictiveKeywordsStrategy（關鍵字匹配邏輯完全相同），
#     但在 SIGNAL_STRATEGIES 以獨立 key 註冊，state cooldown 自然獨立。

REFLECTION_SIGNAL = {
    "id": "reflection_depth_challenge",
    "category": "reflection_trigger",
    "enabled": True,
    "event_sources": ["UserPromptSubmit"],
    "keywords": [
        "太表層", "不夠深", "再想想", "這解釋不了",
        "為何不是", "更深一層", "還有其他可能嗎", "introspection",
    ],
    "match_mode": "substring",
    "case_sensitive": False,
    "min_prompt_length": 30,
    "reset_conditions": ["manual_reflection_invocation", "session_end"],
    "message_template": (
        "[Reflection Trigger] 偵測到反思深度質疑（關鍵字：{matched_keyword}）。\n"
        "建議採用 three-phase-reflection 方法論：\n"
        "  Phase 1: 列 5+ 候選假設 + Reality Test\n"
        "  Phase 2: WRAP 檢驗 Phase 1 結論\n"
    ),
}


def yaml_fixture_with_reflection(signal_overrides=None):
    """Produce YAML including the S4 reflection signal.

    Args:
        signal_overrides: dict of {signal_id: {field: value}} 覆蓋任一訊號欄位。
    """
    config = copy.deepcopy(DEFAULT_CONFIG)
    config["signals"].append(copy.deepcopy(REFLECTION_SIGNAL))
    if signal_overrides:
        for signal in config["signals"]:
            sid = signal["id"]
            if sid in signal_overrides:
                signal.update(signal_overrides[sid])
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False)


class TestM_ReflectionTrigger:
    @pytest.fixture
    def tmp_yaml_with_reflection(self, tmp_path):
        p = tmp_path / "wrap-triggers.yaml"
        p.write_text(yaml_fixture_with_reflection(), encoding="utf-8")
        return p

    @pytest.fixture
    def cfg(self, hook_mod, tmp_yaml_with_reflection):
        return _load_config(hook_mod, tmp_yaml_with_reflection)

    @pytest.fixture
    def sd_s4(self, cfg):
        return next(s for s in cfg.signals if s.id == "reflection_depth_challenge")

    def test_m1_category_default_wrap_standard(self, cfg):
        """未標註 category 的訊號（既有 S1/S2/S3）預設為 wrap_standard。"""
        for sid in ("consecutive_failures", "restrictive_keywords", "ana_claim"):
            sd = next(s for s in cfg.signals if s.id == sid)
            assert sd.category == "wrap_standard", \
                "signal {} expected default category wrap_standard, got {}".format(sid, sd.category)

    def test_m2_category_reflection_trigger_parsed(self, sd_s4):
        """category=reflection_trigger 正確從 YAML 解析。"""
        assert sd_s4.category == "reflection_trigger"

    def test_m3_reflection_keyword_triggers(self, hook_mod, sd_s4):
        """T6 類反思關鍵字觸發（中文 + 英文 introspection）。"""
        import logging
        strat = hook_mod.SIGNAL_STRATEGIES["reflection_depth_challenge"]
        state = hook_mod._initial_state()
        # 中文關鍵字（prompt 長度需 >= 30）
        event = make_user_prompt("你剛剛的分析太表層了完全沒有挖到真正的深因請再想想到底根本原因是什麼呢拜託")
        result = strat.detect(event, state, sd_s4, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.matched_keyword in {"太表層", "再想想"}
        assert result.should_warn is True

    def test_m3b_reflection_keyword_introspection(self, hook_mod, sd_s4):
        """英文關鍵字 introspection 觸發（case insensitive）。"""
        import logging
        strat = hook_mod.SIGNAL_STRATEGIES["reflection_depth_challenge"]
        state = hook_mod._initial_state()
        event = make_user_prompt("Please do deeper INTROSPECTION on the root cause here")
        result = strat.detect(event, state, sd_s4, None, logging.getLogger("t"))
        assert result.hit is True
        assert result.matched_keyword.lower() == "introspection"

    def test_m4_min_prompt_length_filter(self, hook_mod, sd_s4):
        """短 prompt（< min_prompt_length=30）即使含關鍵字也不觸發。"""
        import logging
        strat = hook_mod.SIGNAL_STRATEGIES["reflection_depth_challenge"]
        state = hook_mod._initial_state()
        event = make_user_prompt("再想想")  # < 30 chars
        result = strat.detect(event, state, sd_s4, None, logging.getLogger("t"))
        assert result.hit is False

    def test_m5_s4_cooldown_independent_from_s2(self, hook_mod, frozen_now):
        """S2 cooldown 激活時，S4 cooldown 仍為 False（獨立訊號 state）。"""
        state = hook_mod._initial_state()
        state["signals"]["restrictive_keywords"] = {
            "last_warned_at": (frozen_now.t - timedelta(seconds=60)).isoformat(),
        }
        # S2 在 cooldown 期間
        assert hook_mod.in_cooldown(state, "restrictive_keywords", 300) is True
        # S4 未曾提醒 → 不在 cooldown
        assert hook_mod.in_cooldown(state, "reflection_depth_challenge", 300) is False

    def test_m5b_s2_cooldown_unaffected_by_s4_warning(self, hook_mod, frozen_now):
        """S4 mark_warned 不會影響 S2 cooldown。"""
        state = hook_mod._initial_state()
        # S4 剛提醒
        hook_mod.mark_warned(state, "reflection_depth_challenge")
        # S2 未曾提醒
        assert hook_mod.in_cooldown(state, "restrictive_keywords", 300) is False
        # S4 在 cooldown
        assert hook_mod.in_cooldown(state, "reflection_depth_challenge", 300) is True

    def test_m6_message_prefix_differs_by_category(self, hook_mod, cfg):
        """不同 category 的訊號產生不同訊息前綴（由 YAML template 驅動）。"""
        sd_wrap = next(s for s in cfg.signals if s.id == "restrictive_keywords")
        sd_refl = next(s for s in cfg.signals if s.id == "reflection_depth_challenge")
        result = hook_mod.DetectResult(hit=True, matched_keyword="做不到", signal_id=sd_wrap.id)
        wrap_msg = hook_mod.render_message(sd_wrap, result, "T-1")
        result_refl = hook_mod.DetectResult(hit=True, matched_keyword="再想想", signal_id=sd_refl.id)
        refl_msg = hook_mod.render_message(sd_refl, result_refl, "T-1")
        assert "[WRAP Tripwire]" in wrap_msg or "[WRAP 絆腳索]" in wrap_msg
        assert "[Reflection Trigger]" in refl_msg
        assert "three-phase-reflection" in refl_msg

    def test_m7_non_user_prompt_event_ignored(self, hook_mod, sd_s4):
        """S4 只在 UserPromptSubmit 觸發；其他 event 忽略。
        （由 _process_signals 過濾 event_sources，strategy 層不負責，但驗證 config 設定正確）"""
        assert sd_s4.event_sources == ["UserPromptSubmit"]

    def test_m8_strategy_registered(self, hook_mod):
        """SIGNAL_STRATEGIES 包含 reflection_depth_challenge 鍵。"""
        assert "reflection_depth_challenge" in hook_mod.SIGNAL_STRATEGIES

    def test_m9_backward_compat_yaml_without_category_parses(self, hook_mod, tmp_yaml):
        """既有 yaml（無 category 欄位）仍能解析，所有訊號 category=wrap_standard。"""
        cfg = _load_config(hook_mod, tmp_yaml)
        for sd in cfg.signals:
            assert sd.category == "wrap_standard"

    def test_m10_reset_conditions_include_reflection_specific(self, sd_s4):
        """reflection_trigger 新增的 reset_conditions 不被視為 unknown。"""
        assert "manual_reflection_invocation" in sd_s4.reset_conditions
        assert "session_end" in sd_s4.reset_conditions

    def test_m11_reflection_reset_conditions_not_logged_as_unknown(self, hook_mod, tmp_path, caplog):
        """解析含 reflection_trigger 的 yaml 時，新 reset 條件不被記為 unknown。"""
        import logging
        p = tmp_path / "r.yaml"
        p.write_text(yaml_fixture_with_reflection(), encoding="utf-8")
        with caplog.at_level(logging.INFO):
            cfg = _load_config(hook_mod, p)
        assert cfg is not None
        # 確認沒有針對 manual_reflection_invocation / session_end 的 unknown log
        for rec in caplog.records:
            assert "manual_reflection_invocation" not in rec.getMessage() or "unknown" not in rec.getMessage().lower()
            assert "session_end" not in rec.getMessage() or "unknown" not in rec.getMessage().lower()


# ============================================================================
# N. W10-101 observability log 欄位（matched_keyword + prompt_excerpt）
#
#   N1 _build_prompt_excerpt：基本中段
#   N2 _build_prompt_excerpt：keyword 在開頭
#   N3 _build_prompt_excerpt：keyword 在結尾
#   N4 _build_prompt_excerpt：prompt 短於 100 字（不超界）
#   N5 _build_prompt_excerpt：換行字元轉空格
#   N6 _build_prompt_excerpt：無 prompt / 無 keyword 返回 "-"
#   N7 _build_prompt_excerpt：keyword 不在 prompt（fallback "-"）
#   N8 _process_signals 觸發時 log 含 matched_keyword + prompt_excerpt（S2）
#   N9 _process_signals 保留原 "signal %s triggered" log 行（向後相容）
#   N10 _process_signals 對 S1（無 keyword、無 prompt）填 "-"
# ============================================================================


class TestN_ObservabilityLog:
    def test_n1_excerpt_middle(self, hook_mod):
        prompt = "這個任務的部分需求我覺得做不到啦因為目前的架構限制相當嚴重所以無法處理"
        out = hook_mod._build_prompt_excerpt(prompt, "做不到")
        assert "做不到" in out
        # 預期包含 keyword 周邊文字
        assert "覺得" in out

    def test_n2_excerpt_at_head(self, hook_mod):
        prompt = "做不到啦這個任務真的有困難請放棄"
        out = hook_mod._build_prompt_excerpt(prompt, "做不到")
        assert out.startswith("做不到")

    def test_n3_excerpt_at_tail(self, hook_mod):
        prompt = "我已經盡力嘗試很多方式但最後還是做不到"
        out = hook_mod._build_prompt_excerpt(prompt, "做不到")
        assert out.endswith("做不到")

    def test_n4_short_prompt_no_overrun(self, hook_mod):
        prompt = "做不到"
        out = hook_mod._build_prompt_excerpt(prompt, "做不到")
        assert out == "做不到"

    def test_n5_newline_replaced_with_space(self, hook_mod):
        prompt = "前段文字\n中段做不到\n後段補充"
        out = hook_mod._build_prompt_excerpt(prompt, "做不到")
        assert "\n" not in out
        assert "做不到" in out

    def test_n6_empty_prompt_or_keyword_returns_dash(self, hook_mod):
        assert hook_mod._build_prompt_excerpt("", "做不到") == "-"
        assert hook_mod._build_prompt_excerpt("hello", None) == "-"
        assert hook_mod._build_prompt_excerpt("hello", "") == "-"

    def test_n7_keyword_not_in_prompt_returns_dash(self, hook_mod):
        out = hook_mod._build_prompt_excerpt("沒有命中關鍵字的提示文字", "做不到")
        assert out == "-"

    def test_n8_process_signals_logs_observability_for_s2(self, hook_mod, tmp_yaml, caplog):
        import logging
        cfg = _load_config(hook_mod, tmp_yaml)
        state = hook_mod._initial_state()
        prompt = "這個功能我覺得做不到啦真的沒辦法繼續處理因為架構不允許這樣的擴展"
        event = make_user_prompt(prompt)
        with caplog.at_level(logging.INFO):
            warnings = hook_mod._process_signals(
                event, "UserPromptSubmit", state, cfg, None,
                logging.getLogger("t_n8"),
            )
        assert warnings  # 應觸發 warning
        msgs = [r.getMessage() for r in caplog.records]
        # 觀測 log 行存在
        obs = [m for m in msgs if "observability" in m and "restrictive_keywords" in m]
        assert obs, "expected observability log for restrictive_keywords"
        joined = "\n".join(obs)
        assert "matched_keyword=做不到" in joined
        assert "prompt_excerpt=" in joined
        # excerpt 應包含 keyword
        assert "做不到" in joined

    def test_n9_legacy_log_line_preserved(self, hook_mod, tmp_yaml, caplog):
        """向後相容：原 'signal %s triggered; warning emitted' 行必須保留。"""
        import logging
        cfg = _load_config(hook_mod, tmp_yaml)
        state = hook_mod._initial_state()
        prompt = "我覺得這個功能做不到啦真的沒辦法繼續處理因為現況架構受限"
        event = make_user_prompt(prompt)
        with caplog.at_level(logging.INFO):
            hook_mod._process_signals(
                event, "UserPromptSubmit", state, cfg, None,
                logging.getLogger("t_n9"),
            )
        msgs = [r.getMessage() for r in caplog.records]
        legacy = [m for m in msgs
                  if "restrictive_keywords" in m
                  and "triggered" in m
                  and "warning emitted" in m]
        assert legacy, "legacy log line must be preserved for backward compat"

    def test_n10_s1_logs_dash_for_missing_fields(self, hook_mod, tmp_yaml, caplog):
        """S1 觸發（無 prompt、無 matched_keyword）log 欄位應為 '-'。"""
        import logging
        cfg = _load_config(hook_mod, tmp_yaml)
        state = hook_mod._initial_state()
        # 連續兩次失敗以達 threshold=2
        ev = make_post_tool_use_task({"status": "failed"})
        with caplog.at_level(logging.INFO):
            hook_mod._process_signals(ev, "PostToolUse", state, cfg, None,
                                      logging.getLogger("t_n10_a"))
            hook_mod._process_signals(ev, "PostToolUse", state, cfg, None,
                                      logging.getLogger("t_n10_b"))
        msgs = [r.getMessage() for r in caplog.records]
        obs = [m for m in msgs
               if "observability" in m and "consecutive_failures" in m]
        assert obs, "expected observability log for consecutive_failures"
        joined = "\n".join(obs)
        assert "matched_keyword=-" in joined
        assert "prompt_excerpt=-" in joined


# ============================================================================
# O. pytest 環境豁免（W10-058.1.1.1）
# ============================================================================
#
# 目的：偵測自身在 pytest 環境執行時早期 return 0，避免 hit 2
#       fixture 字串污染觸發 detection（W10-058.1.1 ANA 結論 MVP）。
# ============================================================================

class TestO_PytestEnvironmentExemption:
    def test_o1_pytest_env_var_detected(self, hook_mod, monkeypatch):
        """PYTEST_CURRENT_TEST 存在時 is_pytest_environment() 回 True。"""
        monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_o1 (call)")
        assert hook_mod.is_pytest_environment() is True

    def test_o2_pytest_path_detected(self, hook_mod, monkeypatch):
        """cwd 含 pytest-of- 時 is_pytest_environment() 回 True。"""
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        fake = Path("/tmp/pytest-of-tarragon/pytest-1/test_x0")
        monkeypatch.setattr(hook_mod.Path, "cwd", lambda: fake)
        assert hook_mod.is_pytest_environment() is True

    def test_o3_non_pytest_env_returns_false(self, hook_mod, monkeypatch):
        """非 pytest 環境（無 env var 且 cwd 不含 pytest-of-）回 False。"""
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        monkeypatch.setattr(hook_mod.Path, "cwd",
                            lambda: Path("/Users/dev/project"))
        assert hook_mod.is_pytest_environment() is False

    def test_o4_main_skips_when_pytest_env(self, hook_mod, monkeypatch, tmp_path):
        """pytest 環境下 main() 早期 return 0，不執行 detection。

        驗證方式：patch get_project_root 為不存在的路徑、不提供 yaml；
        若 detection 真的執行會嘗試載入 config（雖仍回 0），
        透過 patch derive_ticket 監測是否被呼叫即可確認跳過。
        """
        monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_o4 (call)")
        monkeypatch.setattr(sys, "stdin",
                            io.StringIO(json.dumps(make_user_prompt("做不到啊真的"))))
        called = {"derive_ticket": False, "get_project_root": False}

        def fake_root():
            called["get_project_root"] = True
            return tmp_path

        def fake_derive(ev, cwd, logger):
            called["derive_ticket"] = True
            return None

        monkeypatch.setattr(hook_mod, "get_project_root", fake_root)
        monkeypatch.setattr(hook_mod, "derive_ticket", fake_derive)
        code = hook_mod.main()
        assert code == 0
        assert called["derive_ticket"] is False, (
            "pytest 環境下 derive_ticket 不應被呼叫（main 應早期 return）")
        assert called["get_project_root"] is False, (
            "pytest 環境下 get_project_root 不應被呼叫")


# ============================================================================
# 票號推導（Agent payload 層）E1/E2 對照
# ============================================================================

def make_agent_failure(prompt, cwd):
    """真實 payload 形狀：PostToolUseFailure 帶 tool_name/tool_input（含 prompt）。"""
    return {
        "hook_event_name": "PostToolUseFailure",
        "tool_name": "Agent",
        "tool_input": {"description": "x", "prompt": prompt},
        "cwd": str(cwd),
    }


class TestDeriveTicketFromAgentPayload:
    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        monkeypatch.delenv("TICKET_ID", raising=False)

    def _run_s1_twice(self, hook_mod, event, tmp_path):
        import logging
        logger = logging.getLogger("test")
        cfg = _load_config(hook_mod, CONFIG_PATH)
        cfg.warn_cooldown_seconds = 0
        state = hook_mod._initial_state()
        ticket = hook_mod.derive_ticket(event, tmp_path, logger)
        state = hook_mod.apply_ticket_switch_reset(state, ticket)
        hook_mod._process_signals(event, "PostToolUseFailure", state, cfg, ticket, logger)
        warnings = hook_mod._process_signals(
            event, "PostToolUseFailure", state, cfg, ticket, logger)
        return ticket, state, warnings

    def test_e1_ticket_derived_and_warning_carries_it(self, hook_mod, tmp_path):
        event = make_agent_failure("Ticket: 0.9.0-W1-001\n任務：x", tmp_path)
        ticket, state, warnings = self._run_s1_twice(hook_mod, event, tmp_path)
        assert ticket == "0.9.0-W1-001"
        assert state["current_ticket"] == "0.9.0-W1-001"
        assert len(warnings) == 1
        assert "Ticket: 0.9.0-W1-001" in warnings[0]

    def test_e1_switch_reset_with_derived_ticket(self, hook_mod, tmp_path):
        import logging
        logger = logging.getLogger("test")
        state = hook_mod._initial_state()
        state["current_ticket"] = "0.9.0-W1-001"
        state["signals"]["consecutive_failures"] = {"count": 1}
        event = make_agent_failure("Ticket: 0.9.0-W1-002", tmp_path)
        ticket = hook_mod.derive_ticket(event, tmp_path, logger)
        state = hook_mod.apply_ticket_switch_reset(state, ticket)
        assert ticket == "0.9.0-W1-002"
        assert state["signals"] == {}

    def test_e2_no_ticket_no_empty_field(self, hook_mod, tmp_path):
        event = make_agent_failure("沒有票號的 prompt", tmp_path)
        ticket, state, warnings = self._run_s1_twice(hook_mod, event, tmp_path)
        assert ticket is None
        assert state["current_ticket"] is None
        assert len(warnings) == 1
        assert "Ticket:" not in warnings[0]
        assert "連續 2 次代理人失敗" in warnings[0]

    def test_e2_user_prompt_event_has_no_payload_ticket(self, hook_mod, tmp_path):
        event = make_user_prompt("Ticket: 0.9.0-W1-001 但這是使用者輸入", cwd=tmp_path)
        assert hook_mod._ticket_from_agent_payload(event) is None


# ============================================================================
# 狀態檔依 session_id 分檔（E1 對照：他 session 換票不影響；E2 對照：缺值退回共用檔）
# ============================================================================

class TestSessionScopedState:
    """跑完整 main()，以磁碟上的狀態檔 JSON 為結構化斷言對象。"""

    SHARED = ".claude/hook-state/wrap-tripwire-state.json"
    STATE_A = ".claude/hook-state/wrap-tripwire-state-sessA.json"
    STATE_B = ".claude/hook-state/wrap-tripwire-state-sessB.json"

    @pytest.fixture(autouse=True)
    def _env(self, hook_mod, monkeypatch, tmp_path):
        monkeypatch.delenv("TICKET_ID", raising=False)
        monkeypatch.setattr(hook_mod, "is_pytest_environment", lambda: False)
        monkeypatch.setattr(hook_mod, "get_project_root", lambda: tmp_path)
        monkeypatch.setattr(hook_mod, "get_code_root", lambda: tmp_path)
        monkeypatch.setattr(
            hook_mod, "derive_ticket",
            lambda ev, cwd, logger: hook_mod._ticket_from_agent_payload(ev))
        target = tmp_path / ".claude" / "config" / "wrap-triggers.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(CONFIG_PATH.read_text(encoding="utf-8"), encoding="utf-8")

    def _fire(self, hook_mod, monkeypatch, event):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
        assert hook_mod.main() == 0

    def _failure(self, tmp_path, ticket, session_id=None):
        ev = make_agent_failure("Ticket: %s\n任務：x" % ticket, tmp_path)
        if session_id is not None:
            ev["session_id"] = session_id
        return ev

    def _state(self, tmp_path, rel):
        return json.loads((tmp_path / rel).read_text(encoding="utf-8"))

    def test_e1_other_session_ticket_switch_keeps_s1_count(self, hook_mod, monkeypatch, tmp_path):
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901", "sessA"))
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-902", "sessB"))
        sa = self._state(tmp_path, self.STATE_A)
        sb = self._state(tmp_path, self.STATE_B)
        assert sa["current_ticket"] == "0.9.0-W1-901"
        assert sa["signals"]["consecutive_failures"]["count"] == 1
        assert sb["current_ticket"] == "0.9.0-W1-902"
        assert sb["signals"]["consecutive_failures"]["count"] == 1
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901", "sessA"))
        sa = self._state(tmp_path, self.STATE_A)
        assert sa["signals"]["consecutive_failures"]["count"] == 2
        assert not (tmp_path / self.SHARED).exists()

    def test_e2_missing_session_id_uses_shared_file_and_old_behavior(self, hook_mod, monkeypatch, tmp_path):
        # 缺 session_id 與空字串：皆退回共用檔，他票換票仍清空計數（改前行為）
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901"))
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901", ""))
        shared = self._state(tmp_path, self.SHARED)
        assert shared["signals"]["consecutive_failures"]["count"] == 2
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-902"))
        shared = self._state(tmp_path, self.SHARED)
        assert shared["current_ticket"] == "0.9.0-W1-902"
        assert shared["signals"]["consecutive_failures"]["count"] == 1
        files = sorted((tmp_path / ".claude" / "hook-state").glob("*.json"))
        assert files == [tmp_path / self.SHARED]

    def test_manual_wrap_reset_only_clears_own_session(self, hook_mod, monkeypatch, tmp_path):
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901", "sessA"))
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-902", "sessB"))
        manual = make_user_prompt("/wrap-decision", cwd=tmp_path)
        manual["session_id"] = "sessA"
        self._fire(hook_mod, monkeypatch, manual)
        sa = self._state(tmp_path, self.STATE_A)
        sb = self._state(tmp_path, self.STATE_B)
        assert "consecutive_failures" not in sa["signals"]
        assert sb["signals"]["consecutive_failures"]["count"] == 1

    def _seed(self, tmp_path, name, age_days):
        d = tmp_path / ".claude" / "hook-state"
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text("{}", encoding="utf-8")
        t = datetime.now().timestamp() - age_days * 86400
        os.utime(p, (t, t))
        return p

    def test_prune_removes_stale_other_session_keeps_rest(self, hook_mod, monkeypatch, tmp_path):
        stale = self._seed(tmp_path, "wrap-tripwire-state-old.json", 30)
        fresh = self._seed(tmp_path, "wrap-tripwire-state-new.json", 1)
        shared = self._seed(tmp_path, "wrap-tripwire-state.json", 30)
        cur = self._seed(tmp_path, "wrap-tripwire-state-sessA.json", 30)
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901", "sessA"))
        assert not stale.exists()
        assert fresh.exists()
        assert shared.exists()
        assert cur.exists()

    def test_prune_without_session_id_keeps_shared_file(self, hook_mod, monkeypatch, tmp_path):
        stale = self._seed(tmp_path, "wrap-tripwire-state-old.json", 30)
        shared = self._seed(tmp_path, "wrap-tripwire-state.json", 30)
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901"))
        assert not stale.exists()
        assert shared.exists()

    def test_prune_failure_does_not_break_main(self, hook_mod, monkeypatch, tmp_path):
        stale = self._seed(tmp_path, "wrap-tripwire-state-old.json", 30)

        def boom(self_path, *a, **k):
            raise PermissionError("denied")
        monkeypatch.setattr(Path, "unlink", boom)
        self._fire(hook_mod, monkeypatch, self._failure(tmp_path, "0.9.0-W1-901", "sessA"))
        assert stale.exists()
        state = self._state(tmp_path, self.STATE_A)
        assert state["signals"]["consecutive_failures"]["count"] == 1

    def test_session_id_sanitized_for_filename(self, hook_mod, tmp_path):
        import logging
        base = tmp_path / "s.json"
        p = hook_mod.resolve_state_path(base, {"session_id": "../x/y"}, logging.getLogger("t"))
        assert p.parent == tmp_path
        assert p.name == "s-___x_y.json"
