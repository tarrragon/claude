"""Skill-root 共用 pytest fixtures。

收斂背景：`tests/conftest.py` 與 `ticket_system/tests/conftest.py` 原各自
逐字維護 `_isolate_project_root` + `real_repo_root` 兩份副本。
Phase 4 兩視角發現此重複（linux 判 DRY 違規，docstring 已漂移為徵兆）。

收斂可行性（已實證）：
- pyproject.toml 的 `[tool.pytest.ini_options]` 位於 skill root，故 pytest
  rootdir = skill root，且 `testpaths = ["tests", "ticket_system/tests"]`
  使兩樹共用單一 pytest session。
- skill-root `conftest.py` 對「在 rootdir 下任一 testpath 收集到的測試」皆生效，
  兩樹自然共享，無需 cross-rootdir 技巧。
- 故將共用 fixture 上提至此，兩子 conftest 移除副本（DRY 收斂成立）。

仍保留於各子 conftest 的 fixture（職責分裂合理，不上提）：
- `tests/conftest.py`：`_assert_no_repo_pollution`（依賴 `parents[4]` 相對路徑，
  與該檔位置耦合）、ticket data fixtures（`valid_ticket_data` 等）。
- `ticket_system/tests/conftest.py`：`_mock_track_snapshot_filesystem_scan`、precondition fixtures（僅該樹消費）。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import liveness_session_isolation as _liveness_iso
import sys as _sys

# 共用 helper 位於 .claude/lib（ticket skill 內的 liveness 為自有副本，lib 不在 sys.path）
_sys.path.append(str(Path(__file__).resolve().parents[2] / "lib"))
from process_state_restore import process_state_guard  # noqa: E402,F401  逐測試還原 cwd/environ

# testpaths 覆蓋警告外掛：命令列路徑未涵蓋全部 testpaths 時於終端摘要警告
from testpaths_coverage_warning import (  # noqa: F401
    pytest_collection_modifyitems,
    pytest_terminal_summary,
)
from ticket_system.lib.paths import (
    reset_project_root_cache,
    reset_ticket_state_root_cache,
)


_SESSION_PATCH = {"mp": None}


def pytest_configure(config):
    """測試 session 專屬 CLAUDE_CODE_SESSION_ID（pytest- 前綴），結束時還原。

    Why：測試觸發的 hook 沿用呼叫者 session id 時，liveness 記錄會併入真實
    session 的索引檔（見 liveness_session_isolation.py）。
    """
    import os

    real_root = Path(__file__).resolve().parents[3]
    _SESSION_PATCH["real_session_id"] = os.environ.get(_liveness_iso.ENV_SESSION_ID)
    _SESSION_PATCH["snapshot"] = _liveness_iso.take_snapshot(real_root)
    mp = pytest.MonkeyPatch()
    mp.setenv(_liveness_iso.ENV_SESSION_ID, _liveness_iso.new_test_session_id())
    _SESSION_PATCH["mp"] = mp


def pytest_sessionfinish(session, exitstatus):
    """洩漏哨兵：真實 _liveness 出現 pytest- 前綴檔即令套件失敗（fail-closed）。"""
    real_root = Path(__file__).resolve().parents[3]
    _liveness_iso.apply_leak_sentinel(session, real_root)
    if _SESSION_PATCH.get("snapshot") is not None:
        _liveness_iso.apply_snapshot_sentinel(
            session, real_root, _SESSION_PATCH["snapshot"], _SESSION_PATCH.get("real_session_id")
        )


def pytest_unconfigure(config):
    if _SESSION_PATCH["mp"] is not None:
        _SESSION_PATCH["mp"].undo()
        _SESSION_PATCH["mp"] = None


@pytest.fixture(autouse=True)
def _isolate_project_root(tmp_path_factory, monkeypatch):
    """Autouse fixture: 將 CLAUDE_PROJECT_DIR 預設導向 tmp，避免 lock 污染真實 repo。

    Why：`paths.get_project_root()` 第一優先讀 CLAUDE_PROJECT_DIR，
    未設時 fallback 至 `git rev-parse --show-toplevel`，解析到真實 repo root。
    測試若呼叫 `file_lock(get_ticket_path(...))` 但未 patch 路徑解析，lock 檔
    會落在真實 `docs/work-logs/v0/.../tickets/`（lock 檔設計上不刪除，
    產生殘留如 dummy.md.lock / <ticket-id>.md.lock）。

    Why：`get_project_root()` 的
    「worktree 感知」判斷（`_linked_worktree_root()`）優先序高於
    `CLAUDE_PROJECT_DIR`——當 pytest 本身在 git linked worktree（如
    `.claude/worktrees/agent-*`）內執行時，本 fixture 注入的 tmp
    `CLAUDE_PROJECT_DIR` 會被該 worktree 的真實根目錄整個蓋過，隔離失效。
    後果：測試 fixture（如 `test_enum_gate.py` 寫入的 `v9.9.9-*.md` ticket 檔）
    寫入 worktree 真實的 `docs/work-logs/v9/v9.9/v9.9.9/tickets/`，殘留污染
    後續讀取 ticket 檔案 / todolist.yaml 的測試（PC-BAL-022 案例，
    兩次假紅燈）。修復：同步注入逃生艙旗標
    `TICKET_SYSTEM_TEST_ISOLATION=1`，使 `get_project_root()` 在此旗標存在
    時優先直接採用 `CLAUDE_PROJECT_DIR`、略過 worktree 偵測——不透過
    monkeypatch 覆寫 `_linked_worktree_root` 本身（該函式與 `get_project_root`
    的既有優先序皆有獨立單元測試直接驗證其邏輯，全域覆寫會破壞這些測試契約），
    改在 `get_project_root()` 內新增最高優先序的旗標檢查分支。`real_repo_root`
    / `seeded_repo_root` 兩個 opt-out fixture 不需額外處理：它們設定的
    `CLAUDE_PROJECT_DIR` 在 worktree 環境下本就等於 worktree 自身根目錄
    （`git rev-parse --show-toplevel` 的結果），改走旗標分支後行為等價。

    Why：`get_project_root()` 加上程序內快取後，pytest
    同一 process 內執行的後續 test 若不清快取，會沿用第一個呼叫過
    `get_project_root()` 的 test 所快取的（舊）CLAUDE_PROJECT_DIR，使本
    fixture 每個 test 各自注入獨立 tmp 目錄的隔離設計失效——第二個 test 起
    的檔案操作實際落在第一個 test 的 tmp 目錄。故 fixture 進入時先呼叫
    `reset_project_root_cache()`，確保快取狀態不跨 test 洩漏。

    Why（2026-09-02 新增）：`get_ticket_state_root()` 同步加上程序內快取
    （解決 conflicts --for/--among 票面讀取瓶頸，見 paths.get_ticket_state_root
    docstring），同一風險——同一 process 內後續 test 若不清此快取，會沿用
    第一個呼叫過的 test 所快取的舊根目錄。故一併呼叫
    `reset_ticket_state_root_cache()`。

    設計（提供 default，個別測試可 override，opt-out 機制）：
    - autouse 在每個 test 前先清除 get_project_root() 快取與
      get_ticket_state_root() 快取，再注入 CLAUDE_PROJECT_DIR 指向獨立 tmp 目錄
    - 同步注入 `TICKET_SYSTEM_TEST_ISOLATION=1`，避免 worktree 環境下的
      優先序覆蓋使上述隔離失效
    - 需要真實 repo 或測試 fallback 行為的測試（如 test_paths_get_project_root）
      已用 `patch.dict("os.environ", {}, clear=True)` 或顯式 setenv 覆蓋；
      後注入者勝出，不影響其既有斷言（自然 opt-out）
    - 預先建立 docs/work-logs 階層，使 lock 路徑解析有合法落點
    """
    reset_project_root_cache()
    reset_ticket_state_root_cache()
    root = tmp_path_factory.mktemp("project-root-default")
    (root / "docs" / "work-logs").mkdir(parents=True, exist_ok=True)
    (root / "CLAUDE.md").write_text("# CLAUDE.md\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setenv("TICKET_SYSTEM_TEST_ISOLATION", "1")


@pytest.fixture(autouse=True)
def _isolate_caller_cwd(monkeypatch):
    """測試不得依賴環境中碰巧存在的 SKILL_CLI_CALLER_CWD，且 cwd 變更不外洩。

    Why：直接呼叫 `ticket.main()` 的測試會觸發 restore_caller_cwd() 並 chdir；
    先移除該變數並記下原 cwd，拆除時還原，避免汙染後續測試檔。
    """
    monkeypatch.delenv("SKILL_CLI_CALLER_CWD", raising=False)
    monkeypatch.chdir(os.getcwd())


@pytest.fixture(autouse=True)
def _isolate_hook_logs_dir(tmp_path_factory, monkeypatch):
    """Autouse fixture: hook 日誌根目錄導向 tmp，兩棵 testpath 共用。

    Why（巢狀污染）：`precondition._resolve_hook_logs_dir()` 預設用 cwd-relative
    `.claude/hook-logs`；從 skill cwd 執行且未設 HOOK_LOGS_DIR 時，日誌落到
    `.claude/skills/ticket/.claude/hook-logs/`，造成 untracked 巢狀污染。

    Why（真實 repo 洩漏）：`identity_guard` 未設 HOOK_LOGS_DIR 時以
    `git rev-parse --show-toplevel` 回退，不讀 CLAUDE_PROJECT_DIR，usage.log
    落到真實 repo；原 autouse 僅在 `ticket_system/tests/`，`tests/` 樹無覆蓋。
    linked worktree 內 in-process hook 的根目錄解析另受 worktree 偵測蓋過 tmp
    根，故同步設 `HOOK_TEST_ISOLATION=1`（hook_base 的逃生艙旗標）。

    設計：個別測試／fixture 可 monkeypatch.setenv 覆蓋；後注入者勝出。
    """
    logs_dir = tmp_path_factory.mktemp("hook-logs-default")
    monkeypatch.setenv("HOOK_LOGS_DIR", str(logs_dir))
    monkeypatch.setenv("HOOK_TEST_ISOLATION", "1")


@pytest.fixture
def real_repo_root(monkeypatch):
    """Opt-out fixture：將 CLAUDE_PROJECT_DIR 還原為真實 repo root。

    Why：少數測試刻意驗證真實 repo 下的版本自動偵測（version=None
    → 讀 docs/todolist.yaml / 掃 work-logs），autouse `_isolate_project_root`
    將 root 導向空 tmp 會使版本偵測先觸發 VERSION_NOT_DETECTED，遮蔽待測的
    後續錯誤路徑。這類測試走 early-exit 錯誤路徑（exit 1），不會抵達 file_lock，
    故在真實 repo root 執行無 lock 污染風險。

    使用（統一為簽名注入）：在依賴真實版本偵測的測試函式簽名直接加入
    `real_repo_root` 參數即可（無需 `_use_real_repo_root` 中介 autouse fixture）。

    邊界：僅供「必須讀真實 repo 資產」的測試（如 dispatch registry
    實檔載入）。create 版本偵測類測試改用 `seeded_repo_root`——綁定真實
    todolist 會隨專案版本推進而漂移失敗（環境依賴，違反測試隔離）。
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", result.stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


@pytest.fixture
def seeded_repo_root(tmp_path_factory, monkeypatch):
    """Hermetic 版本偵測 fixture：受控 todolist.yaml 取代真實 repo 依賴。

    Why：create 的版本歸屬引導（suggest_version_for_ticket）與註冊
    驗證（validate_version_registered）讀 `<root>/docs/todolist.yaml`。原
    `real_repo_root` 使 create 流程測試綁定專案 todolist 的即時註冊狀態——
    專案版本推進後（patch 建議版本未註冊）create 在待測錯誤路徑之前先觸發
    VERSION_NOT_REGISTERED hard-fail，測試連鎖失敗。本 fixture 種入受控
    todolist，版本偵測三函式全走確定性資料，與專案狀態解耦。

    種子設計（覆蓋 patch 與 major 兩條建議路徑）：
    - 1.0.0 completed：不再作 _suggest_next_patch 錨點（基準已改為 active
      版本，與版本範圍凍結閘門的 suggest_overflow_version 同一基準；
      completed 保留僅供「completed 仍拒」類測試取用）
    - 1.0.1 active：_suggest_next_patch 錨點（首個 active）→ 建議 1.0.2
    - 1.0.2 planned：patch 建議即已註冊版本 → 註冊驗證通過（放寬
      validate_version_registered 後 planned 亦合法，故無需佔用第二個
      active 名額）
    - 1.1.0 active + proposals：_suggest_next_major 首選 → feat 路徑亦確定
    """
    root = tmp_path_factory.mktemp("seeded-repo-root")
    (root / "docs" / "work-logs").mkdir(parents=True, exist_ok=True)
    (root / "CLAUDE.md").write_text("# CLAUDE.md\n", encoding="utf-8")
    (root / "docs" / "todolist.yaml").write_text(
        "versions:\n"
        "  - version: 1.0.0\n"
        "    status: completed\n"
        "  - version: 1.0.1\n"
        "    status: active\n"
        "  - version: 1.0.2\n"
        "    status: planned\n"
        "  - version: 1.1.0\n"
        "    status: active\n"
        "    proposals:\n"
        "      - PROP-SEED\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    return root


@pytest.fixture(autouse=True)
def _mock_create_dedup_runner(monkeypatch):
    """建票測試不得打外部服務：create 的 dedup 執行端預設換成空命中。

    Why：create 附 --dedup-keywords 時會實際執行 dedup（gh 查詢）。個別測試
    需驗證執行行為時自行 monkeypatch `dedup_runner.run_dedup` 覆蓋（後注入者勝）。
    """
    from ticket_system.lib import dedup_runner

    monkeypatch.setattr(
        dedup_runner, "run_dedup", lambda keywords, **_kw: dedup_runner.DedupOutcome()
    )


@pytest.fixture(autouse=True)
def _isolate_commit_retry_log(tmp_path_factory, monkeypatch):
    """提交重試日誌導向 tmp，避免測試的 mock 值污染真實並行失敗率日誌。"""
    from ticket_system.lib import git_utils

    monkeypatch.setattr(
        git_utils, "_RETRY_LOG_DIR", str(tmp_path_factory.mktemp("retry-log"))
    )


@pytest.fixture(autouse=True)
def _isolate_pending_commit_dir(tmp_path_factory, monkeypatch):
    """接手標記導向 tmp：否則測試裡的提交失敗會寫進真實 git common dir，
    之後被真實 session 的 Stop hook 拿去提交。"""
    from ticket_system.lib import pending_commit

    monkeypatch.setattr(
        pending_commit, "_PENDING_DIR", str(tmp_path_factory.mktemp("ticket-pending"))
    )
