#!/usr/bin/env python3
"""skill 殘留雙層防護的 hook 測試。

涵蓋兩個 hook：SessionStart 的可見性層與 PreToolUse 的阻擋層。兩者共用
`skill_residue_detector` 的判準，測試各自釘住的是「接線與決策」而非偵測邏輯
本身——偵測邏輯的測試在 `.claude/scripts/tests/test_skill_residue_detector.py`。

阻擋層特別驗放行路徑：一個永遠阻擋的 gate 會逼使用者一律加 --force，效果
等同沒有 gate。
"""

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

hook_dir = Path(__file__).parent.parent
sys.path.insert(0, str(hook_dir))
sys.path.insert(0, str(hook_dir.parent))
sys.path.insert(0, str(hook_dir.parent / "scripts"))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, hook_dir / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_hook = _load("skill_residue_check_hook", "skill-residue-check-hook.py")
gate_hook = _load("skill_sync_push_residue_gate_hook", "skill-sync-push-residue-gate-hook.py")


@pytest.fixture
def fake_project(tmp_path, monkeypatch):
    """Build a project tree and point both hooks at it."""
    root = tmp_path / "proj"
    (root / "lib").mkdir(parents=True)
    (root / ".claude" / "skills" / "probe").mkdir(parents=True)

    monkeypatch.setattr(check_hook, "project_root", lambda: root)
    monkeypatch.setattr(gate_hook, "project_root", lambda: root)

    def _write(body: str) -> Path:
        (root / ".claude" / "skills" / "probe" / "SKILL.md").write_text(
            body, encoding="utf-8"
        )
        return root

    return _write


class TestCheckHookVisibility:
    def test_clean_project_reports_pass(self, fake_project, capsys, monkeypatch):
        fake_project("內容乾淨\n")
        monkeypatch.setattr(sys, "argv", ["hook"])
        assert check_hook.main() == 0
        assert "無 blocking 級殘留" in capsys.readouterr().out

    def test_residue_is_listed(self, fake_project, capsys, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        monkeypatch.setattr(sys, "argv", ["hook"])
        out = (check_hook.main(), capsys.readouterr().out)[1]
        assert "lib/ghost.dart" in out
        assert "MISSING_PATH" in out

    def test_never_blocks(self, fake_project, capsys, monkeypatch):
        """可見性層永不阻擋——阻擋屬 push gate 的職責。"""
        fake_project("見 `lib/ghost.dart`\n")
        monkeypatch.setattr(sys, "argv", ["hook"])
        assert check_hook.main() == 0
        capsys.readouterr()

    def test_all_flag_includes_advisory(self, fake_project, capsys, monkeypatch):
        fake_project("出自 9.9.9-W1-001\n")
        monkeypatch.setattr(sys, "argv", ["hook", "--all"])
        check_hook.main()
        assert "FOREIGN_TICKET_ID" in capsys.readouterr().out

    def test_advisory_alone_is_not_listed_by_default(self, fake_project, capsys, monkeypatch):
        fake_project("出自 9.9.9-W1-001\n")
        monkeypatch.setattr(sys, "argv", ["hook"])
        check_hook.main()
        out = capsys.readouterr().out
        assert "無 blocking 級殘留" in out
        assert "FOREIGN_TICKET_ID" not in out


class TestGateTargetParsing:
    @pytest.mark.parametrize(
        "command,expected",
        [
            ("skill-sync push my-skill", "my-skill"),
            ("uv run --project x skill-sync push my-skill", "my-skill"),
            ("skill-sync push my-skill --force", "my-skill"),
            ("skill-sync list", None),
            ("skill-sync pull my-skill", None),
            ("echo skill-sync", None),
        ],
    )
    def test_extract_target(self, command, expected):
        assert gate_hook.extract_target(command) == expected


class TestGateCommandParsing:
    """推送與 --force 的判定：唯一豁免是單一 ticket 命令；旗標只認同一推送陳述。"""

    def _run(self, command: str, monkeypatch) -> int:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
            "tool_input": {"command": command}
        })))
        return gate_hook.main()

    @pytest.mark.parametrize(
        "command",
        [
            'ticket create --why "skill-sync push probe x"',
            "ticket create --what 'skill-sync push probe' --why \"skill-sync push probe\"",
            "ticket create --why 'skill-sync push probe; $(x) `y` \\ | > # *'",
            'ticket create --why "skill-sync push probe\n第二行; | > # *"',
            '  ticket\tcreate --why "skill-sync push probe"\n',
        ],
    )
    def test_single_ticket_command_is_exempt(self, command, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert gate_hook.extract_target(command) is None
        assert self._run(command, monkeypatch) == 0

    @pytest.mark.parametrize(
        "command",
        [
            "out=$(skill-sync push probe 2>&1); rc=$?",
            "(cd /x && skill-sync push probe)",
            'bash -c "skill-sync push probe"',
            'skill-sync push "probe"',
            "skill-sync push 'probe'",
            'skill-sync push "probe" 2>/tmp/e',
            'skill-sync push "probe',
        ],
    )
    def test_real_push_is_detected_and_checked(self, command, fake_project, monkeypatch, capsys):
        fake_project("見 `lib/ghost.dart`\n")
        assert gate_hook.extract_target(command) == "probe"
        assert self._run(command, monkeypatch) == 2
        assert "lib/ghost.dart" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "command",
        [
            'skill-sync push probe; echo "--force"',
            "skill-sync push probe && git push --force",
            'ticket x --why "--force"; skill-sync push probe',
        ],
    )
    def test_force_in_other_statement_does_not_bypass(self, command, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run(command, monkeypatch) == 2

    @pytest.mark.parametrize(
        "command",
        [
            'skill-sync push "probe" --force',
            "skill-sync push --force 'probe'",
            "out=$(skill-sync push probe --force 2>&1); rc=$?",
            'bash -c "skill-sync push probe --force"',
        ],
    )
    def test_force_in_same_statement_bypasses(self, command, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run(command, monkeypatch) == 0

    def test_quoted_private_name_with_force_is_blocked(self, fake_project, monkeypatch):
        root = fake_project("內容乾淨\n")
        _write_sync_skills_yaml(root, private=["probe"])
        assert self._run("skill-sync push 'probe' --force", monkeypatch) == 2

    def test_parse_failure_still_guards_private(self, fake_project, monkeypatch):
        """切分拋例外時退回 regex 判定，private 守衛不因解析失敗而放行。"""
        root = fake_project("內容乾淨\n")
        _write_sync_skills_yaml(root, private=["probe"])

        def boom(*_args, **_kwargs):
            raise RuntimeError("parser crashed")

        monkeypatch.setattr(gate_hook, "parse_command_statements", boom)
        assert self._run('skill-sync push "probe"', monkeypatch) == 2

    # 引號或 heredoc 內文會被另一個程式執行的寫法：陳述判定取不到，regex 來源須照擋
    EXECUTED_STRINGS = [
        '/bin/bash -c "skill-sync push probe"',
        '/bin/sh -c "skill-sync push probe"',
        'dash -c "skill-sync push probe"',
        'ksh -c "skill-sync push probe"',
        "bash <<'EOF'\nskill-sync push probe\nEOF",
        "bash <<EOF\nskill-sync push probe\nEOF",
        'bash <<< "skill-sync push probe"',
        'echo "skill-sync push probe" | bash',
        "printf 'skill-sync push probe\\n' | sh",
        'ssh host "skill-sync push probe"',
        'flock /tmp/l -c "skill-sync push probe"',
        'watch -n 5 "skill-sync push probe"',
        "python3 -c \"import os; os.system('skill-sync push probe')\"",
    ]

    @pytest.mark.parametrize("command", EXECUTED_STRINGS)
    def test_executed_string_is_checked_for_residue(self, command, fake_project, monkeypatch, capsys):
        fake_project("見 `lib/ghost.dart`\n")
        assert gate_hook.extract_target(command) == "probe"
        assert self._run(command, monkeypatch) == 2
        assert "lib/ghost.dart" in capsys.readouterr().err

    @pytest.mark.parametrize("command", EXECUTED_STRINGS)
    def test_executed_string_is_checked_for_private(self, command, fake_project, monkeypatch, capsys):
        root = fake_project("內容乾淨\n")
        _write_sync_skills_yaml(root, private=["probe"])
        assert self._run(command, monkeypatch) == 2
        assert "專案特化" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "command",
        [
            # 單一 ticket 命令以外的文字一律照常檢查
            'echo "skill-sync push probe"',
            "cat <<'EOF'\nskill-sync push probe\nEOF",
            "ticket track append-log x \"$(cat <<'EOF'\nskill-sync push probe\nEOF\n)\"",
            "git commit -m 'skill-sync push probe'",
            "grep -rn 'skill-sync push probe' . | head -5",
            "cd /x && ticket create --why 'skill-sync push probe'",
            'if true; then echo "skill-sync push probe"; fi',
            'uv run --project p ticket create --why "skill-sync push probe"',
            # 管線含 stderr、git 會執行引數的長選項與其縮寫
            'echo "skill-sync push probe" |& bash',
            'echo "skill-sync push probe" |&sh',
            "git push --receive-pack='skill-sync push probe' origin",
            'git fetch --upload-pack "skill-sync push probe" origin',
            'git pull --upload-pack "skill-sync push probe" origin',
            "git push --exe='skill-sync push probe' origin",
            "git fetch --upload-pa='skill-sync push probe' origin",
            # ticket 命令之後接會執行字串的內容
            'ticket list "$(/bin/bash -c \'skill-sync push probe\')"',
            'echo "$(/bin/bash -c \'skill-sync push probe\')"',
            'ticket show "skill-sync push probe" | bash',
            'ticket list && /bin/bash -c "skill-sync push probe"',
            'ticket list\n/bin/bash -c "skill-sync push probe"',
            "git -c alias.x='!skill-sync push probe' x",
            'git submodule foreach "skill-sync push probe"',
            'git rebase --exec "skill-sync push probe" HEAD~1',
            "cat <<EOF\n$(skill-sync push probe)\nEOF",
            "cat <<EOF\n`skill-sync push probe`\nEOF",
            'echo "skill-sync push probe" | sudo -s',
            'env -S "skill-sync push probe"',
            '/bin/bash -c "skill-sync push probe"; skill-sync push clean',
            'echo "skill-sync push probe" | xargs -I{} sh -c "{}"',
            "rg --pre 'skill-sync push probe' x",
        ],
    )
    def test_commands_that_may_execute_text_are_checked(self, command, fake_project, monkeypatch, capsys):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run(command, monkeypatch) == 2
        assert "lib/ghost.dart" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "command,private",
        [
            ('/bin/bash -c "skill-sync push probe"; skill-sync push clean', "probe"),
            ('/bin/bash -c "skill-sync push probe"; skill-sync push clean', "clean"),
            ("skill-sync push one; skill-sync push two", "one"),
            ("skill-sync push one; skill-sync push two", "two"),
            ('skill-sync push "one"; skill-sync push "two"', "two"),
            ('skill-sync push one --force; skill-sync push "two" --force', "two"),
        ],
    )
    def test_every_push_target_is_checked(self, command, private, fake_project, monkeypatch, capsys):
        root = fake_project("內容乾淨\n")
        _write_sync_skills_yaml(root, private=[private])
        assert self._run(command, monkeypatch) == 2
        assert f"阻擋 push '{private}'" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "command",
        [
            "skill-sync push probe --force; skill-sync push probe",
            "skill-sync push clean --force; skill-sync push probe",
        ],
    )
    def test_force_applies_only_to_its_own_statement(self, command, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run(command, monkeypatch) == 2

    # 豁免條件逐項的反例：任一項不成立即照常檢查
    @pytest.mark.parametrize(
        "suffix",
        [
            "; true", "| cat", "& true", "(x)", ")", "> /tmp/f", "< /tmp/f", "`x`", "$HOME",
            "\\x", "\ntrue", "\rtrue", "{a", "a}", "!", "*", "?", "~", "#x",
            '"$x"', '"`x`"', '"a\\b"', '"unclosed', "'unclosed",
        ],
    )
    def test_ticket_command_with_shell_syntax_is_not_exempt(self, suffix, fake_project):
        fake_project("內容乾淨\n")
        command = f'ticket create --why "skill-sync push probe" {suffix}'
        assert "probe" in gate_hook.parse_push_targets(command)

    @pytest.mark.parametrize(
        "prefix",
        ["X=1 ticket", "/usr/bin/ticket", "uv run ticket", "ticket-x", "tickets", "env ticket"],
    )
    def test_only_bare_ticket_is_exempt(self, prefix, fake_project):
        fake_project("內容乾淨\n")
        command = f'{prefix} create --why "skill-sync push probe"'
        assert "probe" in gate_hook.parse_push_targets(command)

    def test_text_mentioned_and_real_names_are_both_checked(self, fake_project):
        fake_project("內容乾淨\n")
        command = 'ticket x --why "skill-sync push foo"; skill-sync push "abc"'
        assert gate_hook.parse_push_targets(command) == {"abc": False, "foo": False}


class TestGateDecision:
    def _run(self, command: str, monkeypatch) -> int:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
            "tool_input": {"command": command}
        })))
        return gate_hook.main()

    def test_blocks_when_residue_present(self, fake_project, monkeypatch, capsys):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run("skill-sync push probe", monkeypatch) == 2
        assert "lib/ghost.dart" in capsys.readouterr().err

    def test_passes_clean_skill(self, fake_project, monkeypatch):
        fake_project("內容乾淨\n")
        assert self._run("skill-sync push probe", monkeypatch) == 0

    def test_force_bypasses(self, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run("skill-sync push probe --force", monkeypatch) == 0

    def test_non_push_command_ignored(self, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run("skill-sync list", monkeypatch) == 0

    def test_unrelated_command_ignored(self, fake_project, monkeypatch):
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run("git status", monkeypatch) == 0

    def test_unknown_skill_name_ignored(self, fake_project, monkeypatch):
        """目標目錄不存在時不擋——那是 skill-sync 自己該回報的錯誤。"""
        fake_project("見 `lib/ghost.dart`\n")
        assert self._run("skill-sync push no-such-skill", monkeypatch) == 0

    def test_advisory_alone_does_not_block(self, fake_project, monkeypatch):
        fake_project("出自 9.9.9-W1-001\n")
        assert self._run("skill-sync push probe", monkeypatch) == 0

    def test_scan_failure_on_push_blocks(self, fake_project, monkeypatch, capsys):
        """push 已確認時判定本身失敗：落在阻擋側（對外發佈無法收回）。"""
        fake_project("內容乾淨\n")

        def boom(*_args, **_kwargs):
            raise RuntimeError("scanner crashed")

        monkeypatch.setattr(gate_hook, "scan_skill", boom)
        assert self._run("skill-sync push probe", monkeypatch) == 2
        assert "殘留檢查本身失敗" in capsys.readouterr().err

    def test_scan_failure_does_not_touch_unrelated_commands(
        self, fake_project, monkeypatch
    ):
        """對照：同一故障下非 push 命令照常放行，收緊只限 push。"""
        fake_project("內容乾淨\n")

        def boom(*_args, **_kwargs):
            raise RuntimeError("scanner crashed")

        monkeypatch.setattr(gate_hook, "scan_skill", boom)
        assert self._run("git status", monkeypatch) == 0
        assert self._run("skill-sync list", monkeypatch) == 0

    def test_malformed_stdin_passes_through(self, monkeypatch):
        """解析不了輸入就放行：gate 自身故障不該擋住使用者的工作。"""
        monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
        assert gate_hook.main() == 0


def _write_sync_skills_yaml(root: Path, private: list) -> None:
    """在 fake_project 的 root 寫入真實 sync-skills.yaml，供 private 守衛整合測試用。"""
    lines = ["mode: all", "include: []", "private:"]
    lines += [f"  - {name}" for name in private]
    (root / ".claude" / "sync-skills.yaml").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


class TestPrivateSkillGuard:
    """private 守衛：sync-skills.yaml 的 private 清單命中即無條件 deny。

    以 monkeypatch 隔離 `is_private_skill`（不觸碰真實 git push），只驗證
    gate 對其回傳值的判斷分支；`test_is_private_skill_reads_real_config`
    另外驗證該函式本身對真實 sync-skills.yaml 檔案的讀取行為。
    """

    def _run(self, command: str, monkeypatch) -> int:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
            "tool_input": {"command": command}
        })))
        return gate_hook.main()

    def test_blocks_when_target_is_private(self, fake_project, monkeypatch, capsys):
        fake_project("內容乾淨\n")
        monkeypatch.setattr(gate_hook, "is_private_skill", lambda target, root: True)
        assert self._run("skill-sync push probe", monkeypatch) == 2
        err = capsys.readouterr().err
        assert "private" in err
        assert "專案特化" in err

    def test_force_does_not_bypass_private_guard(self, fake_project, monkeypatch):
        """裁示：private 守衛不接受 --force 旁路，與殘留檢查的旁路行為不同。"""
        fake_project("內容乾淨\n")
        monkeypatch.setattr(gate_hook, "is_private_skill", lambda target, root: True)
        assert self._run("skill-sync push probe --force", monkeypatch) == 2

    def test_non_private_skill_unaffected(self, fake_project, monkeypatch):
        """非 private skill 的推送行為不受本次變更影響，維持既有殘留檢查邏輯。"""
        fake_project("內容乾淨\n")
        monkeypatch.setattr(gate_hook, "is_private_skill", lambda target, root: False)
        assert self._run("skill-sync push probe", monkeypatch) == 0

    def test_non_private_skill_with_residue_still_blocked_by_residue_gate(
        self, fake_project, monkeypatch, capsys
    ):
        """private 守衛不吃掉既有殘留檢查——未命中 private 時原邏輯照常運作。"""
        fake_project("見 `lib/ghost.dart`\n")
        monkeypatch.setattr(gate_hook, "is_private_skill", lambda target, root: False)
        assert self._run("skill-sync push probe", monkeypatch) == 2
        assert "lib/ghost.dart" in capsys.readouterr().err

    def test_is_private_skill_reads_real_config(self, fake_project, monkeypatch):
        """未 monkeypatch is_private_skill 本身，驗證其對真實 sync-skills.yaml 的解析。"""
        root = fake_project("內容乾淨\n")
        _write_sync_skills_yaml(root, private=["probe"])
        assert gate_hook.is_private_skill("probe", root) is True
        assert gate_hook.is_private_skill("other-skill", root) is False

    def test_is_private_skill_false_when_no_config_file(self, fake_project):
        """無 sync-skills.yaml 時 load_sync_skills_config 回預設值（private 空清單）。"""
        root = fake_project("內容乾淨\n")
        assert gate_hook.is_private_skill("probe", root) is False

    def test_private_guard_end_to_end_with_real_config(self, fake_project, monkeypatch, capsys):
        """端到端：真實 sync-skills.yaml + 真實 main()，不 monkeypatch is_private_skill。"""
        root = fake_project("內容乾淨\n")
        _write_sync_skills_yaml(root, private=["probe"])
        assert self._run("skill-sync push probe --force", monkeypatch) == 2
        assert "專案特化" in capsys.readouterr().err


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
