"""append-log --replace 旗標 —— 整段覆寫指定章節，header 與章節位置不變。

背景：ticket md 的 Read/Edit 被 ticket-file-access-guard-hook 阻擋，章節內容
寫錯（如 shell 逃逸字元污染、內容需修訂）時 append-log 只能累加，無合法修正
路徑。覆寫邏輯（_replace_or_append_section_content 之外的專用分支）已存在，
供 set-exit-status / set-completion-info 使用，缺的只是 append-log 自身的
argparse 旗標註冊。

覆蓋 cases：
1. --replace 對含實質內容的章節整段覆寫（不同於預設 append 行為）
2. 覆寫後 header 與章節在 body 中的位置不變（僅內容被取代）
3. 未帶 --replace 時維持既有 append 語意（回歸防護）
4. --replace 覆寫前於 stdout 印出將被取代的內容摘要（防呆）
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import pytest

from ticket_system.lib import parser, ticket_loader
from ticket_system.lib.parser import parse_frontmatter


# ============================================================
# Fixtures
# ============================================================


@pytest.fixture
def tmp_ticket_dir(tmp_path: Path) -> Path:
    d = tmp_path / "tickets"
    d.mkdir()
    return d


@pytest.fixture
def patch_paths(tmp_ticket_dir: Path, monkeypatch):
    def _fake_get_ticket_path(version: str, ticket_id: str) -> Path:
        return tmp_ticket_dir / f"{ticket_id}.md"

    def _fake_load_ticket(version: str, ticket_id: str):
        path = tmp_ticket_dir / f"{ticket_id}.md"
        if not path.exists():
            return None
        try:
            fm, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not fm:
            return None
        fm["_body"] = body
        fm["_path"] = str(path)
        return fm

    monkeypatch.setattr(ticket_loader, "get_ticket_path", _fake_get_ticket_path)
    monkeypatch.setattr(ticket_loader, "load_ticket", _fake_load_ticket)

    from ticket_system.commands import track_acceptance as ta_mod

    monkeypatch.setattr(ta_mod, "get_ticket_path", _fake_get_ticket_path)
    monkeypatch.setattr(ta_mod, "load_ticket", _fake_load_ticket)


def _write_ticket_with_body(path: Path, tid: str, body_sections: str) -> None:
    fm = (
        "---\n"
        f"id: {tid}\n"
        "title: test\n"
        "type: IMP\n"
        "status: in_progress\n"
        "assigned: true\n"
        "tdd_phase: phase3b\n"
        "children: []\n"
        "blockedBy: []\n"
        "acceptance: []\n"
        "spawned_tickets: []\n"
        "---\n\n"
    )
    path.write_text(fm + body_sections, encoding="utf-8")


def _call_append_log(
    ticket_id: str,
    section: str,
    content: str,
    replace: bool = False,
    confirm_drop: str | None = None,
) -> int:
    from ticket_system.commands.track_acceptance import execute_append_log

    ns = argparse.Namespace(
        ticket_id=ticket_id, section=section, content=content, replace=replace,
        confirm_drop=confirm_drop,
    )
    return execute_append_log(ns, "0.0.0")


# ============================================================
# Tests
# ============================================================


class TestAppendLogReplaceFlag:
    def test_replace_overwrites_substantial_content(
        self, tmp_ticket_dir, patch_paths
    ):
        """Case 1: --replace 對含實質內容的章節整段覆寫，不同於預設 append。"""
        tid = "0.0.0-W0-REPL1"
        path = tmp_ticket_dir / f"{tid}.md"
        body = (
            "## Solution\n"
            "<!-- Schema[IMP/Solution]: 選填 -->\n\n"
            "污染前內容：`rm -rf /`\n\n"
            "---\n\n"
            "## Test Results\n"
        )
        _write_ticket_with_body(path, tid, body)

        rc = _call_append_log(tid, "Solution", "已修訂內容", replace=True)
        assert rc == 0

        new_body = path.read_text(encoding="utf-8")
        # 舊內容整段被取代，不殘留
        assert "污染前內容" not in new_body
        assert "rm -rf /" not in new_body
        # 新內容存在
        assert "已修訂內容" in new_body

    def test_replace_preserves_header_and_position(self, tmp_ticket_dir, patch_paths):
        """Case 2: 覆寫後 section header 與其在 body 中的位置不變。"""
        tid = "0.0.0-W0-REPL2"
        path = tmp_ticket_dir / f"{tid}.md"
        body = (
            "## Problem Analysis\n"
            "既有分析內容 A\n\n"
            "---\n\n"
            "## Solution\n"
            "既有方案內容 B\n\n"
            "---\n\n"
            "## Test Results\n"
            "既有測試內容 C\n"
        )
        _write_ticket_with_body(path, tid, body)

        rc = _call_append_log(tid, "Solution", "覆寫後的方案內容", replace=True)
        assert rc == 0

        new_body = path.read_text(encoding="utf-8")
        lines = new_body.splitlines()

        # header 仍存在且順序不變（Problem Analysis 在 Solution 之前，
        # Solution 在 Test Results 之前）
        idx_pa = next(i for i, l in enumerate(lines) if l == "## Problem Analysis")
        idx_sol = next(i for i, l in enumerate(lines) if l == "## Solution")
        idx_tr = next(i for i, l in enumerate(lines) if l == "## Test Results")
        assert idx_pa < idx_sol < idx_tr

        # 未被覆寫的章節內容維持原樣
        assert "既有分析內容 A" in new_body
        assert "既有測試內容 C" in new_body

        # 被覆寫章節：舊內容消失、新內容存在
        assert "既有方案內容 B" not in new_body
        assert "覆寫後的方案內容" in new_body

    def test_default_append_semantics_unchanged_without_replace(
        self, tmp_ticket_dir, patch_paths
    ):
        """Case 3（回歸防護）：未帶 --replace 時維持既有 append 語意。"""
        tid = "0.0.0-W0-REPL3"
        path = tmp_ticket_dir / f"{tid}.md"
        body = (
            "## Solution\n"
            "<!-- Schema[IMP/Solution]: 選填 -->\n\n"
            "既有內容 X\n\n"
            "---\n\n"
            "## Test Results\n"
        )
        _write_ticket_with_body(path, tid, body)

        rc = _call_append_log(tid, "Solution", "追加內容 Y", replace=False)
        assert rc == 0

        new_body = path.read_text(encoding="utf-8")
        # append 語意：舊內容保留、新內容追加
        assert "既有內容 X" in new_body
        assert "追加內容 Y" in new_body

    def test_replace_prints_old_content_summary_before_overwrite(
        self, tmp_ticket_dir, patch_paths, capsys
    ):
        """Case 4（防呆）：--replace 覆寫前於 stdout 印出將被取代的內容摘要。"""
        tid = "0.0.0-W0-REPL4"
        path = tmp_ticket_dir / f"{tid}.md"
        body = (
            "## Solution\n"
            "<!-- Schema[IMP/Solution]: 選填 -->\n\n"
            "即將被取代的舊內容標記\n\n"
            "---\n\n"
            "## Test Results\n"
        )
        _write_ticket_with_body(path, tid, body)

        rc = _call_append_log(tid, "Solution", "新內容", replace=True)
        assert rc == 0

        captured = capsys.readouterr()
        assert "即將被取代的舊內容標記" in captured.out


class TestReplacePreservesManagedH3:
    """150.1：--replace 保留 CLI 管理的 H3 子節，摘要列出被取代的人寫 H3。"""

    def _body(self, with_human_h3: bool = True) -> str:
        human = "### 人寫子節甲\n\n舊人寫內容\n\n" if with_human_h3 else "舊平文內容\n\n"
        return (
            "## Problem Analysis\n"
            + human
            + "### 派發日誌\n\n派發條目一\n\n---\n\n"
            + "### Commit 規範\n\n規範文字\n\n---\n\n"
            + "## Solution\n既有方案\n"
        )

    def test_managed_subsections_survive_replace(
        self, tmp_ticket_dir, patch_paths
    ):
        tid = "0.0.0-W0-REPL5"
        path = tmp_ticket_dir / f"{tid}.md"
        _write_ticket_with_body(path, tid, self._body())

        assert _call_append_log(
            tid, "Problem Analysis", "新分析", replace=True, confirm_drop="過時"
        ) == 0

        new_body = path.read_text(encoding="utf-8")
        assert "舊人寫內容" not in new_body
        assert "### 人寫子節甲" not in new_body
        assert "派發條目一" in new_body and "規範文字" in new_body
        order = [
            new_body.index(m)
            for m in ("新分析", "### 派發日誌", "### Commit 規範", "## Solution")
        ]
        assert order == sorted(order)

    def test_summary_lists_human_h3_titles(
        self, tmp_ticket_dir, patch_paths, capsys
    ):
        tid = "0.0.0-W0-REPL6"
        path = tmp_ticket_dir / f"{tid}.md"
        _write_ticket_with_body(path, tid, self._body())

        _call_append_log(
            tid, "Problem Analysis", "新分析", replace=True, confirm_drop="過時"
        )

        out = capsys.readouterr().out
        assert "### 人寫子節甲" in out
        assert "### 派發日誌" not in out

    def test_no_managed_subsection_result_unchanged(
        self, tmp_ticket_dir, patch_paths
    ):
        """E1：無管理子節時：header + 新內容 + 保留章節尾分隔線。"""
        tid = "0.0.0-W0-REPL7"
        path = tmp_ticket_dir / f"{tid}.md"
        body = "## Problem Analysis\n舊平文\n\n---\n\n## Solution\n既有方案\n"
        _write_ticket_with_body(path, tid, body)

        _call_append_log(tid, "Problem Analysis", "新分析", replace=True)

        assert "## Problem Analysis\n新分析\n\n---\n\n## Solution\n既有方案\n" in path.read_text(
            encoding="utf-8"
        )


class TestReplaceRequiresConfirmDrop:
    """--replace 會移除有內容的人寫 H3 時須帶 --confirm-drop <理由>。"""

    BODY = (
        "## Problem Analysis\n\n"
        "### 人寫子節甲\n\n舊人寫內容\n\n"
        "### 人寫子節乙\n\n另一段內容\n\n---\n\n"
        "## Solution\n既有方案\n"
    )

    def _setup(self, tmp_ticket_dir, body=None, tid="0.0.0-W0-DROP1"):
        path = tmp_ticket_dir / f"{tid}.md"
        _write_ticket_with_body(path, tid, body or self.BODY)
        return tid, path

    def _replace(self, tid, content, confirm_drop=None, section="Problem Analysis"):
        return _call_append_log(
            tid, section, content, replace=True, confirm_drop=confirm_drop
        )

    def test_refuses_and_leaves_file_untouched(self, tmp_ticket_dir, patch_paths, capsys):
        tid, path = self._setup(tmp_ticket_dir)
        before = path.read_bytes()

        assert self._replace(tid, "### 人寫子節甲\n\n新內容") == 1

        assert path.read_bytes() == before
        err = capsys.readouterr().err
        assert "子節「人寫子節乙」" in err and "子節「人寫子節甲」" not in err
        assert "（1 項），未寫入" in err and "--confirm-drop" in err

    def test_confirm_drop_writes_and_records(self, tmp_ticket_dir, patch_paths):
        tid, path = self._setup(tmp_ticket_dir)

        assert self._replace(tid, "新分析", confirm_drop="   ") == 1
        assert self._replace(tid, "新分析", confirm_drop="內容已過時") == 0

        body = path.read_text(encoding="utf-8")
        assert "舊人寫內容" not in body
        record = body[body.index("### 契約變更紀錄"):body.index("## Solution")]
        assert "append-log --replace（Problem Analysis）；理由：內容已過時" in record
        assert "  - 移除：子節「人寫子節甲」" in record
        assert "  - 移除：子節「人寫子節乙」" in record

    def test_record_for_other_section_lands_in_problem_analysis(
        self, tmp_ticket_dir, patch_paths
    ):
        body = (
            "## Problem Analysis\n\n分析\n\n---\n\n"
            "## Solution\n\n### 舊方案\n\n內容\n\n---\n\n## Test Results\n"
        )
        tid, path = self._setup(tmp_ticket_dir, body)

        assert self._replace(tid, "新方案", confirm_drop="改版", section="Solution") == 0

        text = path.read_text(encoding="utf-8")
        assert text.index("### 契約變更紀錄") < text.index("## Solution")
        assert "append-log --replace（Solution）" in text

    def test_record_survives_later_replace_and_accumulates(
        self, tmp_ticket_dir, patch_paths
    ):
        tid, path = self._setup(tmp_ticket_dir)
        assert self._replace(tid, "### 丙\n\n丙內容", confirm_drop="第一次") == 0

        assert self._replace(tid, "新分析二", confirm_drop="第二次") == 0

        text = path.read_text(encoding="utf-8")
        assert text.count("### 契約變更紀錄") == 1
        assert "理由：第一次" in text and "理由：第二次" in text

    def test_record_alone_is_not_analysis(self, tmp_path):
        from ticket_system.lib import analysis_section

        path = tmp_path / "t.md"
        path.write_text(
            "## Problem Analysis\n\n### 契約變更紀錄\n\n- set-how；理由：y\n\n## Solution\nx\n",
            encoding="utf-8",
        )

        pending = analysis_section.pending_section(
            path, {"type": "IMP", "acceptance": []}, logging.getLogger("t")
        )

        assert pending is not None and pending[0] == "Problem Analysis"

    @pytest.mark.parametrize(
        "content",
        [
            "### 人寫子節甲\n\n改寫\n\n### 人寫子節乙\n\n改寫",
            "## 人寫子節甲\n\na\n\n## 人寫子節乙\n\nb",
        ],
    )
    def test_keeping_all_titles_is_allowed(self, tmp_ticket_dir, patch_paths, content):
        tid, _ = self._setup(tmp_ticket_dir)
        assert self._replace(tid, content) == 0

    def test_title_only_in_code_fence_does_not_count(self, tmp_ticket_dir, patch_paths):
        body = "## Problem Analysis\n\n```\n### 範例標題\n```\n\n---\n\n## Solution\nx\n"
        tid, _ = self._setup(tmp_ticket_dir, body)
        assert self._replace(tid, "新分析") == 0

    def test_title_kept_only_inside_fence_is_refused(self, tmp_ticket_dir, patch_paths):
        tid, _ = self._setup(tmp_ticket_dir)
        content = "### 人寫子節甲\n\na\n\n```\n### 人寫子節乙\n```"
        assert self._replace(tid, content) == 1

    @pytest.mark.parametrize("ticket_type", ["IMP", "ANA", "DOC"])
    def test_template_placeholder_subsections_allowed(
        self, tmp_ticket_dir, patch_paths, ticket_type
    ):
        from ticket_system.lib.ticket_builder import create_ticket_body

        body = create_ticket_body("做某事", "agent", ticket_type)
        tid, _ = self._setup(tmp_ticket_dir, body)
        assert self._replace(tid, "新分析") == 0

    def test_plain_paragraph_allowed(self, tmp_ticket_dir, patch_paths):
        tid, _ = self._setup(
            tmp_ticket_dir, "## Problem Analysis\n舊平文\n\n## Solution\nx\n"
        )
        assert self._replace(tid, "新分析") == 0

    @pytest.mark.parametrize("reason, confirmed, rc", [(None, False, 1), ("理由", True, 0)])
    def test_overwrite_log(
        self, tmp_ticket_dir, patch_paths, tmp_path, monkeypatch, reason, confirmed, rc
    ):
        logs = tmp_path / "logs"
        monkeypatch.setenv("HOOK_LOGS_DIR", str(logs))
        tid, _ = self._setup(tmp_ticket_dir)

        assert self._replace(tid, "新分析", confirm_drop=reason) == rc

        log = logs / "ticket-overwrite" / "ticket-overwrite.jsonl"
        lines = log.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        entry = json.loads(lines[0])
        assert (entry["ticket_id"], entry["dropped"], entry["confirmed"]) == (tid, 2, confirmed)
        assert entry["timestamp"] and entry["command"]

    def test_log_write_failure_does_not_change_result(
        self, tmp_ticket_dir, patch_paths, tmp_path, monkeypatch, capsys
    ):
        blocker = tmp_path / "not-a-dir"
        blocker.write_text("x", encoding="utf-8")
        monkeypatch.setenv("HOOK_LOGS_DIR", str(blocker))
        tid, _ = self._setup(tmp_ticket_dir)

        assert self._replace(tid, "新分析", confirm_drop="理由") == 0
        assert "ticket-overwrite" in capsys.readouterr().err
