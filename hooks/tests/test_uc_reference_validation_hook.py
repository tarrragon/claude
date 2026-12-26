"""
UC Reference Validation Hook 測試

驗證 PreToolUse UC 引用驗證 hook 的核心行為：
- 對程式碼檔新增內容偵測未定義 UC-XX token，輸出 WARNING（含合法清單提示），exit 0（WARNING-only）
- 五類路徑豁免規則生效（UC-Pattern / 歷史文件 / spec 自身 / fixtures / 規範文件；規範第 6 類「.claude 框架程式碼」
  僅 CLI 全量掃描以目錄排除方式豁免，本 hook 的 is_exempt_path 不涵蓋，見 uc-numbering-convention.md 第 5 節）
- 白名單動態解析 spec 標題行，無硬編碼清單
- 非程式碼檔跳過；uc_registry 不可用時 fail-open 並輸出可見日誌

TEST-BAL-010 覆蓋落差說明：本檔多數測試以 importlib 在 pytest 進程內載入 hook
module，繼承 pytest 進程既有的 sys.path（含 doc skill pyproject.toml 宣告的
pyyaml）。生產環境以 `uv run --quiet` 在 PEP 723 `dependencies = []` 的隔離
venv 下啟動，只有 stdlib 可用。兩套依賴宇宙在 importlib 測試中從未被同一條
路徑覆蓋——`test_uc_registry_import_failure_fails_open` 雖驗證 import 失敗時的
降級行為，但用 monkeypatch 偽造 ImportError，驗的是例外處理機制本身，不是
隔離 venv 下真實 import 是否成功（見該測試 docstring）。
`test_production_uv_isolation_does_not_fail_open` 補上此落差：以 subprocess
呼叫與生產完全相同的啟動方式，斷言 stdout/stderr 不含 fail-open 訊息。
"""

import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# 動態載入 hook module（檔名含連字號，無法直接 import）
_HOOKS_DIR = Path(__file__).parent.parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

_spec = importlib.util.spec_from_file_location(
    "uc_reference_validation_hook",
    _HOOKS_DIR / "uc-reference-validation-hook.py",
)
_hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hook)

main = _hook.main


# ----------------------------------------------------------------------------
# Fixture：建立一個含 2 個合法 UC 的假專案根目錄
# ----------------------------------------------------------------------------

def _make_fake_project(tmp_path: Path) -> Path:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True)
    spec_content = (
        "# 用例\n\n"
        "## UC-01: 匯入書庫資料\n\n說明。\n\n"
        "## UC-05: 雙模式書庫展示系統\n\n說明。\n"
    )
    (docs_dir / "app-use-cases.md").write_text(spec_content, encoding="utf-8")
    return tmp_path


def _run_hook(
    monkeypatch,
    tmp_path: Path,
    tool_input: dict,
    tool_name: str = "Edit",
) -> int:
    """以 monkeypatch 模擬 stdin 輸入 + CLAUDE_PROJECT_DIR 並執行 main()。"""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    payload = {"tool_name": tool_name, "tool_input": tool_input}
    stdin_buffer = io.StringIO(json.dumps(payload))
    monkeypatch.setattr(sys, "stdin", stdin_buffer)
    return main()


def _context(captured) -> str:
    """取出觸發分支輸出的 PreToolUse additionalContext；提醒不得再走 stderr。"""
    assert captured.err == ""
    hso = json.loads(captured.out)["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse"
    return hso["additionalContext"]


def _is_silent(captured) -> bool:
    """非觸發分支：stdout 與 stderr 皆無輸出（E2 對照）。"""
    return captured.out == "" and captured.err == ""


# ----------------------------------------------------------------------------
# 案例 1：合法 token 靜默通過
# ----------------------------------------------------------------------------

def test_valid_uc_token_passes_silently(monkeypatch, capsys, tmp_path):
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 實作 UC-01 匯入邏輯",
        },
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


# ----------------------------------------------------------------------------
# 案例 2：未定義 token 觸發 WARNING（exit 0，不阻擋）
# ----------------------------------------------------------------------------

def test_undefined_uc_token_emits_warning_but_passes(monkeypatch, capsys, tmp_path):
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 對應 UC-99 尚未定義的用例",
        },
    )
    assert exit_code == 0
    ctx = _context(capsys.readouterr())
    assert "UC-99" in ctx
    assert "uc-reference-validation" in ctx
    # 合法清單提示必須出現
    assert "UC-01" in ctx
    assert "UC-05" in ctx


def test_warning_rule_source_points_to_framework_doc(monkeypatch, capsys, tmp_path):
    """規則來源須指向框架內存在的文件，不寫死 consumer 專案的規格路徑"""
    project_root = _make_fake_project(tmp_path)
    _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 對應 UC-99 尚未定義的用例",
        },
    )
    ctx = _context(capsys.readouterr())
    assert "docs/spec/uc-numbering-convention.md" not in ctx
    assert ".claude/skills/doc/SKILL.md" in ctx
    framework_root = Path(__file__).resolve().parents[2]
    assert (framework_root / "skills" / "doc" / "SKILL.md").exists()


def test_extension_and_lowercase_words_no_warning(monkeypatch, capsys, tmp_path):
    """子樹段不吞副檔名、小寫字詞經正規化後豁免：合法引用的檔名與 uc-unset 不報"""
    project_root = _make_fake_project(tmp_path)
    _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 見 UC-01.md；state = 'uc-unset'",
        },
    )
    assert _is_silent(capsys.readouterr())


# ----------------------------------------------------------------------------
# 案例 3：五類豁免規則
# ----------------------------------------------------------------------------

def test_exempt_uc_pattern_token_no_warning(monkeypatch, capsys, tmp_path):
    """UC-Pattern 設計模式標註（大寫字母開頭）豁免。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "widget.dart"),
            "content": "// 採用 UC-Singleton 模式",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


def test_exempt_worklog_path_no_warning(monkeypatch, capsys, tmp_path):
    """歷史 ticket / 工作日誌文件路徑豁免（不受 SCANNABLE_EXTENSIONS 限制時仍先過 exempt path 檢查）。

    此案例路徑本身非程式碼副檔名，驗證真正的路徑豁免用 .py 檔案模擬工作日誌內嵌腳本情境。
    """
    project_root = _make_fake_project(tmp_path)
    worklog_dir = project_root / "docs" / "work-logs" / "v0" / "v0.1" / "v0.1.0"
    worklog_dir.mkdir(parents=True)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(worklog_dir / "notes.py"),
            "content": "# 引用 UC-99 但屬歷史工作日誌\n",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


def test_exempt_spec_self_path_no_warning(monkeypatch, capsys, tmp_path):
    """SSOT 自身（docs/app-use-cases.md）豁免。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "docs" / "app-use-cases.md"),
            "content": "## UC-42: 新用例（尚未加入其他 SSOT 引用）\n",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())
    # docs/app-use-cases.md 非 SCANNABLE_EXTENSIONS（.md），本案例同時驗證副檔名跳過路徑


def test_exempt_test_fixtures_path_no_warning(monkeypatch, capsys, tmp_path):
    """測試 fixture 路徑豁免。"""
    project_root = _make_fake_project(tmp_path)
    fixtures_dir = project_root / "test" / "fixtures"
    fixtures_dir.mkdir(parents=True)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(fixtures_dir / "sample.dart"),
            "content": "// UC-99 測試假資料",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


def test_exempt_docs_spec_path_no_warning(monkeypatch, capsys, tmp_path):
    """規範文件（docs/spec/）路徑豁免。"""
    project_root = _make_fake_project(tmp_path)
    spec_dir = project_root / "docs" / "spec"
    spec_dir.mkdir(parents=True)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(spec_dir / "example.py"),
            "content": "# 範例引用 UC-99（規範說明用，不代表宣告新用例）\n",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


# ----------------------------------------------------------------------------
# 案例 4：非程式碼檔跳過
# ----------------------------------------------------------------------------

def test_non_code_file_skipped(monkeypatch, capsys, tmp_path):
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "README.md"),
            "content": "# 引用 UC-99\n",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


def test_non_write_edit_tool_skipped(monkeypatch, capsys, tmp_path):
    project_root = _make_fake_project(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project_root))
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": "echo UC-99"},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    assert main() == 0
    assert _is_silent(capsys.readouterr())


# ----------------------------------------------------------------------------
# 案例 4b：MultiEdit 提取分支（聚合 edits[] 補強驗證）
# ----------------------------------------------------------------------------

def test_multiedit_with_violation_in_any_edit_emits_warning(monkeypatch, capsys, tmp_path):
    """MultiEdit 多段 edits 中，任一段 new_string 含未定義 UC token 即觸發 WARNING。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "edits": [
                {"old_string": "a", "new_string": "// 對應 UC-01 匯入流程"},
                {"old_string": "b", "new_string": "// 對應 UC-99 尚未定義的用例"},
            ],
        },
        tool_name="MultiEdit",
    )
    assert exit_code == 0
    ctx = _context(capsys.readouterr())
    assert "UC-99" in ctx
    assert "uc-reference-validation" in ctx


def test_multiedit_all_valid_tokens_passes_silently(monkeypatch, capsys, tmp_path):
    """MultiEdit 所有 edits 皆為合法 UC token，靜默通過。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "edits": [
                {"old_string": "a", "new_string": "// 對應 UC-01"},
                {"old_string": "b", "new_string": "// 對應 UC-05"},
            ],
        },
        tool_name="MultiEdit",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


def test_multiedit_empty_edits_no_error(monkeypatch, capsys, tmp_path):
    """MultiEdit edits 為空陣列時不誤報、不拋例外。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "edits": [],
        },
        tool_name="MultiEdit",
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


# ----------------------------------------------------------------------------
# 案例 5：uc_registry 不可用時 fail-open（附日誌）
# ----------------------------------------------------------------------------

# ----------------------------------------------------------------------------
# 案例 6：token 變體（小寫/全形）與豁免路徑/負向案例
# ----------------------------------------------------------------------------

def test_lowercase_uc_token_variant_emits_warning(monkeypatch, capsys, tmp_path):
    """小寫 uc-99 變體須被偵測並以正規形式 UC-99 顯示於 WARNING。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 對應 uc-99 尚未定義的用例",
        },
    )
    assert exit_code == 0
    assert "UC-99" in _context(capsys.readouterr())


def test_fullwidth_uc_token_variant_emits_warning(monkeypatch, capsys, tmp_path):
    """全形 ＵＣ－９９ 變體須被偵測並以正規形式 UC-99 顯示於 WARNING。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 對應 ＵＣ－９９ 尚未定義的用例",
        },
    )
    assert exit_code == 0
    assert "UC-99" in _context(capsys.readouterr())


def test_plain_text_mentioning_uc_command_not_misdetected(monkeypatch, capsys, tmp_path):
    """負向案例：合法描述文字「uc verify 命令」不應被誤判為 token 觸發 WARNING。"""
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 執行 uc verify 命令確認",
        },
    )
    assert exit_code == 0
    assert _is_silent(capsys.readouterr())


def test_worktree_style_path_outside_project_root_still_exempted(monkeypatch, capsys, tmp_path):
    """worktree 情境：project_root（CLAUDE_PROJECT_DIR）指向主 repo，但實際檔案位於
    另一個鏡射目錄（worktree）下的豁免路徑，仍應正確判定為豁免（不誤報 WARNING）。
    """
    main_root = _make_fake_project(tmp_path / "main-repo")
    worktree_worklog_dir = tmp_path / "worktree-a" / "docs" / "work-logs" / "v1"
    worktree_worklog_dir.mkdir(parents=True)
    # 須屬某個 checkout，否則在豁免判定前就以專案外略過，本測試失去鑑別力
    (tmp_path / "worktree-a" / ".git").mkdir()

    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main_root))
    payload = {
        "tool_name": "Write",
        "tool_input": {
            "file_path": str(worktree_worklog_dir / "notes.py"),
            "content": "# 引用 UC-99 但屬歷史工作日誌\n",
        },
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))

    assert main() == 0
    assert _is_silent(capsys.readouterr())


def test_explicit_project_root_override_wins_over_worktree_autodetection(monkeypatch, capsys, tmp_path):
    """非預設 project_root 隔離迴歸測試：pytest 進程本身可能就在一個 git
    linked worktree 內執行（本檔即為一例），此時 get_project_root() 的
    worktree 自動偵測優先序高於 CLAUDE_PROJECT_DIR，若 hook 直接採用
    get_project_root() 回傳值，會忽略呼叫端明確指定的 tmp_path fixture、
    改讀真實 worktree 的 docs/app-use-cases.md，使斷言結果依賴執行環境
    （test-assertion-design-rules 的不可靠斷言家族）。

    本測試斷言合法清單提示中出現 fixture 專屬標題「匯入書庫資料」，且不含
    真實專案標題關鍵字「盤點資產負債」——後者若出現即代表隔離失效、
    project_root 仍被真實 worktree 覆蓋。
    """
    project_root = _make_fake_project(tmp_path)
    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "old_string": "x",
            "new_string": "// 對應 UC-99 尚未定義的用例",
        },
    )
    assert exit_code == 0
    ctx = _context(capsys.readouterr())
    assert "匯入書庫資料" in ctx
    assert "盤點資產負債" not in ctx


def test_uc_registry_import_failure_fails_open(monkeypatch, capsys, tmp_path):
    """驗證範圍：僅驗證 ImportError 發生後的降級行為（fail-open + 可見日誌），
    不驗證隔離 venv 下真實 import 是否成功——本測試以 monkeypatch 偽造
    ImportError，import 從未真正在隔離環境中執行過。「隔離 venv 下 import
    是否成功」由 `test_production_uv_isolation_does_not_fail_open`
    （TEST-BAL-010）以 subprocess 驗證。
    """
    project_root = _make_fake_project(tmp_path)

    import builtins

    real_import = builtins.__import__

    def _fake_import(name, *args, **kwargs):
        if name == "doc_system.core.uc_registry" or name.startswith("doc_system"):
            raise ImportError("模擬 doc_system 不可用")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)

    exit_code = _run_hook(
        monkeypatch,
        project_root,
        {
            "file_path": str(project_root / "lib" / "book_service.dart"),
            "content": "// UC-99",
        },
        tool_name="Write",
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "uc_registry" in captured.err
    assert "跳過驗證" in captured.err


# ----------------------------------------------------------------------------
# 專案外且不屬任何 checkout 的檔不檢查（3.11.0-W1-811）
# ----------------------------------------------------------------------------

def _plain_git(*args) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True)


def _init_empty_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    _plain_git("init", "-q", str(root))
    _plain_git("-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
               "commit", "-q", "--allow-empty", "-m", "init")
    return root


def _write_undefined_uc(monkeypatch, project: Path, file_path: Path) -> int:
    return _run_hook(
        monkeypatch, project,
        {"file_path": str(file_path), "content": "# UC-999\n"}, tool_name="Write",
    )


def test_outside_checkout_file_is_silent_and_logged(monkeypatch, capsys, tmp_path):
    project = _make_fake_project(tmp_path / "project")
    target = tmp_path / "scratch" / "analysis.py"
    logger = MagicMock()
    monkeypatch.setattr(_hook, "setup_hook_logging", lambda name: logger)
    assert _write_undefined_uc(monkeypatch, project, target) == 0
    assert _is_silent(capsys.readouterr())
    logger.info.assert_any_call("outside_checkout file=%s", str(target))


@pytest.mark.parametrize("kind", ["project", "linked_worktree", "separate_repo"])
def test_checkout_or_project_file_still_reminded(monkeypatch, capsys, tmp_path, kind):
    project = _make_fake_project(tmp_path / "project")
    if kind == "project":
        target = project / "lib" / "a.py"
    elif kind == "linked_worktree":
        repo = _init_empty_repo(tmp_path / "repo")
        _plain_git("-C", str(repo), "worktree", "add", "-q", str(tmp_path / "linked"))
        target = tmp_path / "linked" / "a.py"
    else:
        target = _init_empty_repo(tmp_path / "scratch" / "other") / "a.py"
    assert _write_undefined_uc(monkeypatch, project, target) == 0
    assert "UC-999" in _context(capsys.readouterr())


def test_judgement_failure_still_reminds_and_warns(monkeypatch, capsys, tmp_path):
    project = _make_fake_project(tmp_path / "project")
    logger = MagicMock()
    monkeypatch.setattr(_hook, "setup_hook_logging", lambda name: logger)

    def _boom(path, project_root):
        raise OSError("boom")

    monkeypatch.setattr(_hook, "is_outside_checkouts", _boom)
    target = tmp_path / "scratch" / "analysis.py"
    assert _write_undefined_uc(monkeypatch, project, target) == 0
    assert "UC-999" in _context(capsys.readouterr())
    assert any("outside_checkout" in str(c.args[0]) for c in logger.warning.call_args_list)


# ----------------------------------------------------------------------------
# 案例 7：生產隔離 venv 下真實執行（TEST-BAL-010 覆蓋落差防護）
# ----------------------------------------------------------------------------

def test_production_uv_isolation_does_not_fail_open():
    """以與生產完全相同的啟動方式（`uv run --quiet`，PEP 723 隔離 venv，
    只有 stdlib）執行本 hook，斷言正常完成驗證（未走 fail-open 分支）。

    鑑別力已於本票（TEST-BAL-010 防護）人工反證：暫時在
    doc_system/core/uc_registry.py 頂層加入 `import yaml`，本測試會因
    stderr 出現「uc_registry 模組載入失敗」而紅燈；還原後綠燈。此反證
    步驟不納入自動化（會真的污染 uc_registry.py），僅記錄於 ticket
    Solution 供覆核。
    """
    hook_path = Path(__file__).parent.parent / "uc-reference-validation-hook.py"
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "lib/book_service.dart", "content": "// UC-01"},
    }

    result = subprocess.run(
        ["uv", "run", "--quiet", str(hook_path)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(hook_path.parent.parent.parent),  # 專案根目錄，供 get_project_root 定位
        timeout=30,
    )

    assert result.returncode == 0
    assert "模組載入失敗" not in result.stderr
    assert "跳過驗證" not in result.stderr


# ----------------------------------------------------------------------------
# get_target_root：白名單讀 file_path 所屬 checkout（真實 git worktree）
# ----------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True, capture_output=True,
    )


def _make_main_and_worktree(tmp_path: Path):
    """主 checkout（只有 UC-01）+ linked worktree（另定義 UC-99）。"""
    main_root, wt = tmp_path / "main", tmp_path / "wt"
    _make_fake_project(main_root)
    (main_root / "CLAUDE.md").write_text("x\n", encoding="utf-8")
    _git(main_root, "init", "-q")
    _git(main_root, "add", "-A")
    _git(main_root, "commit", "-qm", "init")
    _git(main_root, "worktree", "add", "-q", "-b", "wtb", str(wt))
    with (wt / "docs" / "app-use-cases.md").open("a", encoding="utf-8") as f:
        f.write("\n## UC-99: 僅 worktree 定義\n\n說明。\n")
    return main_root, wt


def _run_session_in_main(monkeypatch, main_root: Path, file_path: Path) -> int:
    monkeypatch.delenv("HOOK_TEST_ISOLATION", raising=False)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main_root))
    monkeypatch.chdir(main_root)
    payload = {
        "tool_name": "Write",
        "cwd": str(main_root),
        "tool_input": {"file_path": str(file_path), "content": "# UC-99\n"},
    }
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    return main()


def test_worktree_file_reads_worktree_whitelist(monkeypatch, capsys, tmp_path):
    """正向對照（E2）：session 與 payload.cwd 都在主 checkout、file_path 在 worktree，
    UC-99 以 worktree 白名單判定為合法，不警告。改前讀主 checkout 白名單，同輸入會警告。"""
    main_root, wt = _make_main_and_worktree(tmp_path)
    assert _run_session_in_main(monkeypatch, main_root, wt / "lib" / "a.py") == 0
    assert _is_silent(capsys.readouterr())


def test_main_checkout_file_still_uses_main_whitelist(monkeypatch, capsys, tmp_path):
    """反向對照：file_path 在主 checkout 時行為不變，UC-99 不在主 checkout 白名單，照常警告。"""
    main_root, _wt = _make_main_and_worktree(tmp_path)
    assert _run_session_in_main(monkeypatch, main_root, main_root / "lib" / "a.py") == 0
    assert "UC-99" in _context(capsys.readouterr())


def test_other_repo_file_falls_back_to_session_root(monkeypatch, capsys, tmp_path):
    """跨 repo：file_path 在他 repo（其白名單含 UC-99）時回退 session 根，不讀他 repo，照常警告。"""
    main_root, _wt = _make_main_and_worktree(tmp_path)
    other = _make_fake_project(tmp_path / "other")
    with (other / "docs" / "app-use-cases.md").open("a", encoding="utf-8") as f:
        f.write("\n## UC-99: 他 repo\n\n說明。\n")
    _git(other, "init", "-q")
    assert _run_session_in_main(monkeypatch, main_root, other / "lib" / "a.py") == 0
    assert "UC-99" in _context(capsys.readouterr())
