"""
Test: presence-detection 通用引擎 + language profile 機制（Ticket: 1.2.0-W1-036）

驗證 dart-presence hook 泛化為 language-pluggable 後：
  1. profile 載入機制：依副檔名選 profile（get_profile_for_path）
  2. no-op 路徑：無對應副檔名 profile → main 回 0、引擎不誤觸（安全上游關鍵）
  3. dart 行為不變：既有 dart 測試另檔 test_dart_presence_detection_hook 全綠（此處再驗引擎層）
  4. 第 2 profile（python）可擴充：CJK 字串 / 魔術數字偵測、無顏色概念跳過 color

來源：1.2.0-W1-036 泛化需求；1.2.0-W1-012 sync 評估（裸推會洩漏 Flutter 假設）。
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = HOOKS_DIR.parent / "config"
sys.path.insert(0, str(HOOKS_DIR))
sys.path.insert(0, str(CONFIG_DIR))

# 通用引擎（檔名含連字號）
_spec = importlib.util.spec_from_file_location(
    "presence_detection_engine",
    HOOKS_DIR / "presence-detection-hook.py",
)
_engine = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_engine)

import presence_profiles as profiles

detect_violations = _engine.detect_violations
should_skip_file = _engine.should_skip_file
extract_changed_content = _engine.extract_changed_content
main = _engine.main

get_profile_for_path = profiles.get_profile_for_path
DART = profiles._DART
PYTHON = profiles._PYTHON


# ---------- 1. profile 載入機制 ----------

def test_profile_selected_by_dart_extension():
    p = get_profile_for_path("app/lib/login.dart")
    assert p is not None and p.name == "dart"


def test_profile_selected_by_py_extension():
    p = get_profile_for_path("scripts/foo.py")
    assert p is not None and p.name == "python"


def test_no_profile_for_unknown_extension():
    assert get_profile_for_path("src/index.js") is None
    assert get_profile_for_path("server/main.go") is None
    assert get_profile_for_path("README.md") is None


def test_registry_indexes_all_extensions():
    # 每個 profile 的副檔名都應可被選到（registry 完整性）
    for profile in profiles.PROFILES:
        for ext in profile.extensions:
            assert get_profile_for_path("x" + ext) is profile


# ---------- 2. no-op 路徑（安全上游關鍵） ----------

def _run_main(stdin_payload, env=None):
    old_stdin, old_argv, old_env = sys.stdin, sys.argv, dict(os.environ)
    sys.stdin = io.StringIO(json.dumps(stdin_payload))
    sys.argv = ["presence-detection-hook.py"]
    if env:
        os.environ.update(env)
    else:
        os.environ.pop("PRESENCE_HOOK_MODE", None)
    try:
        return main()
    finally:
        sys.stdin, sys.argv = old_stdin, old_argv
        os.environ.clear()
        os.environ.update(old_env)


def test_main_noop_on_js_file_even_with_violation_text():
    # .js 無對應 profile：即使內容像硬編碼字串也 no-op（非 Flutter 專案不誤觸）
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "src/app.js", "content": 'alert("登入失敗，請重試")'},
    }
    assert _run_main(payload) == 0


def test_main_noop_on_go_file():
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "server/main.go", "content": 'fmt.Println("登入失敗，請重試")'},
    }
    assert _run_main(payload) == 0


# ---------- 3. dart 行為（引擎層再驗，與 shim 測試互補） ----------

def test_engine_dart_detects_cjk_string():
    v = detect_violations('Text("登入失敗，請重試")', DART)
    assert any(x["category"] == "i18n" for x in v)


def test_engine_dart_skip_sink_file():
    assert should_skip_file("app/lib/theme/app_spacing.dart", DART)


# repo 相對路徑正規化（0.5.0-W1-457.1）
def test_skip_relative_root_dir_patterns_dart():
    # E2 正向對照：根目錄 integration_test/、test/ 的相對路徑應被跳過
    assert should_skip_file("integration_test/foo.dart", DART)
    assert should_skip_file("test/helpers/bar.dart", DART)


def test_skip_lib_path_not_skipped_relative_and_absolute():
    # E1 對照組：產品碼不論相對或絕對路徑都不跳過
    assert not should_skip_file("lib/foo.dart", DART)
    assert not should_skip_file("/x/lib/foo.dart", DART)


def test_skip_absolute_integration_test_path_unchanged():
    assert should_skip_file("/x/integration_test/foo.dart", DART)


def test_skip_python_framework_relative_path():
    # python profile：.py 會被選到 profile，框架來源相對路徑被跳過
    assert get_profile_for_path(".claude/hooks/x.py") is PYTHON
    assert should_skip_file(".claude/hooks/x.py", PYTHON)


def test_main_blocks_dart_violation():
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "app/lib/login.dart", "content": 'Text("登入失敗")'},
    }
    assert _run_main(payload) == 2


def test_main_warn_mode_dart():
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "app/lib/login.dart", "content": 'Text("登入失敗")'},
    }
    assert _run_main(payload, env={"PRESENCE_HOOK_MODE": "warn"}) == 0


# ---------- 4. 第 2 profile（python）可擴充 ----------

def test_python_profile_detects_cjk_string():
    v = detect_violations('message = "登入失敗，請重試"', PYTHON)
    assert any(x["category"] == "i18n" for x in v)


def test_python_profile_no_cross_literal_cjk_false_positive():
    # 0.2.1-W3-469：同行雙字面夾 CJK 文字不應被誤判為字面內容（0.2.1-W3-143 實證原文）
    content = (
        '    path.name 恆為 path.parts 的末元素（例外僅 Path(".") 與 Path("")，其 name 為\n'
        '    空字串且不在黑名單內），故規則 1 命中必然蘊含規則 4 命中。'
    )
    v = detect_violations(content, PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


def test_python_profile_excludes_comment():
    v = detect_violations('# 這是中文註解 "連線中"', PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


# ---------- docstring 排除（0.2.1-W3-472：string_exclude 原缺漏 docstring 樣式） ----------

def test_python_profile_excludes_single_line_docstring():
    content = '    """這是函式說明"""'
    v = detect_violations(content, PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


def test_python_profile_excludes_single_line_docstring_single_quote_form():
    content = "    '''這是函式說明'''"
    v = detect_violations(content, PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


def test_python_profile_excludes_multiline_docstring_boundary_lines():
    # 多行 docstring 的起始行（含三引號標記與內容）與結束行（僅三引號）皆排除。
    # 中間純內容行不在此涵蓋範圍內，見下一測試（已知涵蓋範圍限制）。
    content = (
        '    """依序枚舉一行內的字串字面，回傳去除頭尾引號後的內容。\n'
        '    """'
    )
    v = detect_violations(content, PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


def test_python_profile_multiline_docstring_plain_middle_line_not_flagged():
    # 多行 docstring 的純內容中間行（不含引號字元）不會被誤判——並非因為有
    # docstring 專屬排除規則，而是 token 化偵測只看「引號配對內的內容」，
    # 無引號字元的行本就不會產生任何 token（0.2.1-W3-469 tokenizer 設計的
    # 副作用，非本票新增能力）。
    content = (
        '    """開頭說明\n'
        '    這是中間內容行，純文字不含引號\n'
        '    """'
    )
    v = detect_violations(content, PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


def test_python_profile_multiline_docstring_middle_line_with_quotes_known_limitation():
    # 已知涵蓋範圍限制（presence_profiles.py 第 156 行說明已顯性標註）：多行
    # docstring 的中間行若本身含成對引號（如說明文字中引用 "某字串"），
    # token 化偵測會將其視為獨立字串字面而誤判，因為引擎逐行掃描無跨行狀態，
    # 無法得知這一行其實位於 docstring 內部。本測試是該限制的行為快照，
    # 非預期改善目標——若未來此測試轉綠，須同步檢視第 156 行說明是否仍準確。
    content = (
        '    """開頭說明\n'
        '    這是中間內容，程式碼片段 "範例文字" 的說明\n'
        '    """'
    )
    v = detect_violations(content, PYTHON)
    assert any(x["category"] == "i18n" for x in v)


def test_python_profile_does_not_over_exclude_real_message_near_docstring():
    # 防呆：docstring 排除不可連帶讓後續真實 user-facing 字面漏檢
    content = (
        '    """這是函式說明"""\n'
        '    msg = "登入失敗，請重試"'
    )
    v = detect_violations(content, PYTHON)
    assert any(x["category"] == "i18n" for x in v)


def test_python_profile_detects_triple_quote_assignment():
    # 0.2.1-W3-473：0.2.1-W3-472 的「整行含三引號即豁免」樣式過寬，把
    # 「三引號賦值給變數的 user-facing 長文案」（Python 撰寫多行提示文字的
    # 常見形態）也一併漏檢。docstring 排除須收斂為行首錨定（容前導空白後
    # 緊接三引號），賦值行的三引號前有 `msg = ` 等內容，不會命中行首錨定。
    content = 'msg = """請輸入帳號"""'
    v = detect_violations(content, PYTHON)
    assert any(x["category"] == "i18n" for x in v)


def test_python_profile_excludes_logger():
    v = detect_violations('logger.info("連線建立成功")', PYTHON)
    assert not any(x["category"] == "i18n" for x in v)


def test_python_profile_detects_magic_sleep():
    v = detect_violations("time.sleep(30)", PYTHON)
    assert any(x["category"] == "magic-number" for x in v)


def test_python_profile_skips_color_class():
    # Python profile color_detect 留空：dart 會命中的 Color 字面在 python 下不偵測
    v = detect_violations("Color(0xFF2196F3)", PYTHON)
    assert not any(x["category"] == "color" for x in v)


def test_python_profile_override_marker():
    v = detect_violations('message = "登入失敗"  # i18n-exempt', PYTHON)
    assert not v


def test_main_blocks_python_violation():
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "app/messages.py", "content": 'msg = "登入失敗，請重試"'},
    }
    assert _run_main(payload) == 2


def test_main_skips_python_test_file():
    payload = {
        "tool_name": "Write",
        "tool_input": {"file_path": "tests/test_foo.py", "content": 'msg = "登入失敗，請重試"'},
    }
    assert _run_main(payload) == 0


# ---------- dogfooding 回歸（1.2.0-W1-036）：framework 自身 .py 不誤觸 ----------

def test_python_profile_skips_framework_hooks():
    # framework hook 含開發者面 CJK 字串（block 訊息組裝），非 application user-facing
    assert should_skip_file(".claude/hooks/foo.py", PYTHON)
    assert should_skip_file("/abs/.claude/hooks/foo.py", PYTHON)


def test_python_profile_skips_framework_skills_and_config():
    assert should_skip_file(".claude/skills/x/bar.py", PYTHON)
    assert should_skip_file(".claude/config/baz.py", PYTHON)


def test_python_profile_skips_framework_lib_and_scripts():
    # 0.2.1-W3-468：_PYTHON skip_patterns 原漏 .claude/lib/ 與 .claude/scripts/，
    # 使兩目錄下 106 檔的開發者面 CJK 字串誤判為 application user-facing 文案
    assert should_skip_file(".claude/lib/foo.py", PYTHON)
    assert should_skip_file("/abs/.claude/lib/foo.py", PYTHON)
    assert should_skip_file(".claude/scripts/bar.py", PYTHON)
    assert should_skip_file("/abs/.claude/scripts/bar.py", PYTHON)


def test_python_profile_does_not_skip_application_py():
    # application 程式碼路徑不在 framework skip 範圍，仍會生效
    assert not should_skip_file("app/messages.py", PYTHON)


def test_main_skips_framework_hook_with_cjk_devstring():
    payload = {
        "tool_name": "Edit",
        "tool_input": {"file_path": ".claude/hooks/foo.py",
                       "new_string": 'lines.append("修復選項（擇一）：")'},
    }
    assert _run_main(payload) == 0


# ---------- 專案級覆寫層（.claude/project-integration/presence-overrides.yaml） ----------

merge_project_overrides = profiles.merge_project_overrides

_CONSUMER_SINK = "lib/app_constants.dart"
_CONSUMER_SINK_PAYLOAD = {
    "tool_name": "Edit",
    "tool_input": {"file_path": _CONSUMER_SINK, "new_string": 'const kTitle = "登入失敗，請重試";'},
}


def _write_overrides(root: Path, text: str) -> None:
    target = root / profiles.PRESENCE_OVERRIDES_RELATIVE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _project_env(root: Path) -> dict:
    # HOOK_TEST_ISOLATION 使 get_project_root 直接採用 CLAUDE_PROJECT_DIR（略過 worktree 偵測）
    return {"HOOK_TEST_ISOLATION": "1", "CLAUDE_PROJECT_DIR": str(root), "PRESENCE_HOOK_MODE": "block"}


def test_override_skips_consumer_path_and_absence_blocks(tmp_path):
    # 對照（E1）：同一輸入，無覆寫檔時阻擋，有覆寫檔時整檔跳過
    assert _run_main(_CONSUMER_SINK_PAYLOAD, env=_project_env(tmp_path)) == 2

    _write_overrides(tmp_path, "dart:\n  skip_patterns:\n    - 'app_constants\\.dart$'\n")
    assert _run_main(_CONSUMER_SINK_PAYLOAD, env=_project_env(tmp_path)) == 0


def test_override_absent_returns_base_profile(tmp_path):
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert merged is DART
    assert errors == []


def test_override_only_appends_framework_patterns_kept(tmp_path):
    _write_overrides(tmp_path, "dart:\n  skip_patterns:\n    - 'app_constants\\.dart$'\n")
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert errors == []
    base = [p.pattern for p in DART.skip_patterns]
    assert [p.pattern for p in merged.skip_patterns] == base + [r"app_constants\.dart$"]
    # 框架既有 pattern 照常生效，未命中任何 pattern 的路徑照常偵測
    assert should_skip_file("app/test/foo_test.dart", merged)
    assert not should_skip_file("lib/login_page.dart", merged)
    # 基礎 profile 本身不被修改（frozen + replace）
    assert [p.pattern for p in DART.skip_patterns] == base


def test_override_empty_list_cannot_remove_framework_patterns(tmp_path):
    _write_overrides(tmp_path, "dart:\n  skip_patterns: []\n")
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert errors == []
    assert [p.pattern for p in merged.skip_patterns] == [p.pattern for p in DART.skip_patterns]


def test_override_does_not_touch_other_profiles(tmp_path):
    _write_overrides(tmp_path, "dart:\n  skip_patterns:\n    - 'app_constants\\.dart$'\n")
    merged, errors = merge_project_overrides(PYTHON, tmp_path)
    assert merged is PYTHON
    assert errors == []


def test_override_invalid_yaml_falls_back_and_still_blocks(tmp_path, capsys):
    # 正向對照（E2）：覆寫檔壞掉時退回基礎 profile，原本該擋的輸入照樣被擋
    _write_overrides(tmp_path, "dart: [unclosed\n")
    assert _run_main(_CONSUMER_SINK_PAYLOAD, env=_project_env(tmp_path)) == 2
    err = capsys.readouterr().err
    assert "[presence-detection]" in err
    assert "讀取或解析失敗" in err


def test_override_unexpected_exception_still_blocks(tmp_path, monkeypatch, capsys):
    # 正向對照（E2）：merge 拋未預期例外時不得穿到 run_hook_safely 回 1 放行
    def _boom(profile, project_root):
        raise TypeError("unhashable type: 'list'")

    monkeypatch.setattr(_engine, "merge_project_overrides", _boom)
    assert _run_main(_CONSUMER_SINK_PAYLOAD, env=_project_env(tmp_path)) == 2
    err = capsys.readouterr().err
    assert "[presence-detection]" in err
    assert "未預期錯誤" in err


def test_override_list_key_yaml_still_blocks(tmp_path):
    # YAML 以清單作鍵時 `name not in known_names` 會拋 TypeError，仍須照常阻擋
    _write_overrides(tmp_path, "? [a, b]\n: x\n")
    assert _run_main(_CONSUMER_SINK_PAYLOAD, env=_project_env(tmp_path)) == 2


def test_override_bad_regex_falls_back(tmp_path):
    _write_overrides(tmp_path, "dart:\n  skip_patterns:\n    - 'app_constants\\.dart$'\n    - '('\n")
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert merged is DART
    assert len(errors) == 1 and "無法編譯的 regex" in errors[0]


def test_override_wrong_shape_falls_back(tmp_path):
    _write_overrides(tmp_path, "dart:\n  skip_patterns: 'app_constants\\.dart$'\n")
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert merged is DART
    assert len(errors) == 1 and "須為字串清單" in errors[0]


def test_override_top_level_not_mapping_falls_back(tmp_path):
    _write_overrides(tmp_path, "- dart\n")
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert merged is DART
    assert len(errors) == 1 and "mapping" in errors[0]


def test_override_unknown_profile_name_reported(tmp_path):
    _write_overrides(
        tmp_path,
        "kotlin:\n  skip_patterns: ['x']\ndart:\n  skip_patterns:\n    - 'app_constants\\.dart$'\n",
    )
    merged, errors = merge_project_overrides(DART, tmp_path)
    # 不存在的 profile 名回報錯誤，但不影響有效 profile 的合併
    assert len(errors) == 1 and "kotlin" in errors[0]
    assert should_skip_file(_CONSUMER_SINK, merged)


def test_override_without_pyyaml_falls_back(tmp_path, monkeypatch):
    _write_overrides(tmp_path, "dart:\n  skip_patterns:\n    - 'app_constants\\.dart$'\n")
    monkeypatch.setitem(sys.modules, "yaml", None)  # 使 import yaml 拋 ImportError
    merged, errors = merge_project_overrides(DART, tmp_path)
    assert merged is DART
    assert len(errors) == 1 and "pyyaml" in errors[0]


# ---------- 專案外且不屬任何 checkout 的檔不檢查（3.11.0-W1-811） ----------

_VIOLATING_PY = 'msg = "登入失敗，請重試"\ntime.sleep(30)\n'
_BLOCKED, _PASSED = 2, 0


def _git(*args) -> None:
    subprocess.run(["git", *args], check=True, capture_output=True)


def _init_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    _git("init", "-q", str(root))
    _git("-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
         "commit", "-q", "--allow-empty", "-m", "init")
    return root


def _write_exit(project: Path, file_path) -> int:
    payload = {"tool_name": "Write",
               "tool_input": {"file_path": str(file_path), "content": _VIOLATING_PY}}
    return _run_main(payload, env=_project_env(project))


@pytest.fixture
def layout(tmp_path_factory):
    """非 git 專案目錄與其外的暫存區。

    不用 tmp_path：其目錄名以 test_ 開頭，命中 python profile 的測試檔排除樣式。
    """
    base = tmp_path_factory.mktemp("w811")
    project, outside = base / "project", base / "scratch"
    (project / "app").mkdir(parents=True)
    outside.mkdir()
    (project / "app" / "real.py").write_text("x = None\n", encoding="utf-8")
    return project, outside


def test_outside_checkout_file_not_checked_and_logged(layout, monkeypatch):
    project, outside = layout
    logger = MagicMock()
    monkeypatch.setattr(_engine, "setup_hook_logging", lambda name: logger)
    target = outside / "analysis.py"
    assert _write_exit(project, target) == _PASSED
    logger.info.assert_any_call("outside_checkout file=%s", str(target))


def test_project_file_still_checked(layout):
    project, _ = layout
    assert _write_exit(project, project / "app" / "real.py") == _BLOCKED


def test_linked_worktree_file_still_checked(layout):
    project, outside = layout
    repo = _init_repo(outside / "repo")
    _git("-C", str(repo), "worktree", "add", "-q", str(outside / "linked"))
    assert _write_exit(project, outside / "linked" / "app.py") == _BLOCKED


def test_separate_repo_in_scratch_still_checked(layout):
    project, outside = layout
    assert _write_exit(project, _init_repo(outside / "other") / "app.py") == _BLOCKED


@pytest.mark.parametrize("link, target", [
    ("sym_file.py", "app/real.py"),
    ("sym_dangling.py", "app/absent.py"),
    ("sym_dir", "app"),
])
def test_symlink_into_project_still_checked(layout, link, target):
    project, outside = layout
    os.symlink(project / target, outside / link)
    path = outside / link / "new.py" if link == "sym_dir" else outside / link
    assert _write_exit(project, path) == _BLOCKED


def test_symlink_in_project_pointing_outside_still_checked(layout):
    project, outside = layout
    os.symlink(outside / "elsewhere.py", project / "app" / "sym_out.py")
    assert _write_exit(project, project / "app" / "sym_out.py") == _BLOCKED


def test_hardlink_to_project_file_still_checked(layout):
    project, outside = layout
    os.link(project / "app" / "real.py", outside / "hard.py")
    assert _write_exit(project, outside / "hard.py") == _BLOCKED


def test_case_variant_of_project_path_still_checked(layout):
    project, _ = layout
    variant = project.parent / project.name.upper() / "app" / "new.py"
    if not variant.parent.is_dir():
        pytest.skip("檔案系統區分大小寫，大小寫不同即為不同路徑")
    assert _write_exit(project, variant) == _BLOCKED


def test_judgement_failure_checks_as_before_and_warns(layout, monkeypatch):
    project, outside = layout
    logger = MagicMock()
    monkeypatch.setattr(_engine, "setup_hook_logging", lambda name: logger)

    def _boom(path, project_root):
        raise OSError("boom")

    monkeypatch.setattr(_engine, "is_outside_checkouts", _boom)
    assert _write_exit(project, outside / "analysis.py") == _BLOCKED
    assert any("outside_checkout" in str(c.args[0]) for c in logger.warning.call_args_list)
