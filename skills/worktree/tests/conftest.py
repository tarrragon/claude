"""
pytest fixtures for worktree SKILL tests

提供共用的 mock 和測試資料。
"""

import os
import pytest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import liveness_session_isolation as _liveness_iso  # noqa: E402
from process_state_restore import process_state_guard  # noqa: E402,F401  逐測試還原 cwd/environ

_SENTINEL = {}


def pytest_configure(config):
    """洩漏哨兵：測試前拍真實 hook-logs 快照（本套件有 hook 測試，無 hooks conftest 隔離）。"""
    real_root = Path(__file__).resolve().parents[4]
    _SENTINEL["root"] = real_root
    _SENTINEL["real_session_id"] = os.environ.get(_liveness_iso.ENV_SESSION_ID)
    _SENTINEL["snapshot"] = _liveness_iso.take_snapshot(real_root)
    # 拍完快照才換 id：漏網的 _liveness 寫入落在 pytest- 前綴檔，不併入呼叫者 session 檔
    mp = pytest.MonkeyPatch()
    mp.setenv(_liveness_iso.ENV_SESSION_ID, _liveness_iso.new_test_session_id())
    _SENTINEL["patch"] = mp


def pytest_unconfigure(config):
    mp = _SENTINEL.pop("patch", None)
    if mp is not None:
        mp.undo()


def pytest_sessionfinish(session, exitstatus):
    """洩漏哨兵：真實 _liveness 出現 pytest- 前綴檔即令套件失敗（fail-closed）。"""
    if _SENTINEL.get("root") is not None:
        _liveness_iso.apply_leak_sentinel(session, _SENTINEL["root"])
    if _SENTINEL.get("snapshot") is not None:
        _liveness_iso.apply_snapshot_sentinel(
            session, _SENTINEL["root"], _SENTINEL["snapshot"], _SENTINEL["real_session_id"]
        )


# ===== 套件層級 cwd 隔離 =====

@pytest.fixture(autouse=True)
def _isolate_git_cwd(tmp_path, monkeypatch):
    """mock 縫失效時 git 也找不到任何 repo，避免對執行者 cwd 執行真實寫入。

    GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE 會繞過 GIT_CEILING_DIRECTORIES，
    須一併清除。
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def _disable_periodic_suite(monkeypatch):
    """合併閘門預設啟用 main 定期全套件：離開名額區段時可能以子程序啟動真實全套件。

    測試一律停用預設；需要時以 MergeGate(periodic=...) 注入。
    """
    monkeypatch.setenv("MERGE_GATE_PERIODIC", "0")


@pytest.fixture(autouse=True)
def _clear_gate_only_env(monkeypatch):
    """呼叫端殘留的閘門專用設定（merge_gate.GATE_ONLY_ENV）會改變批次與卡住判定行為。

    自行設定的測試照舊覆寫。
    """
    for var in ("MERGE_GATE_BATCH_MAX", "MERGE_GATE_SILENCE_SECONDS"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def _isolate_slot_dir(tmp_path_factory, monkeypatch):
    """含豁免清單外路徑的合併會取用 heavy 名額：指向暫存目錄，避免排到本機真實名額。

    自行設定 CLAUDE_SLOT_LOCK_DIR 的測試照舊覆寫。
    """
    monkeypatch.setenv("CLAUDE_SLOT_LOCK_DIR", str(tmp_path_factory.mktemp("slot-dir")))


@pytest.fixture(autouse=True)
def _isolate_derived_data(tmp_path, monkeypatch):
    """cleanup 的 DerivedData 清理指向 tmp 下不存在的目錄，避免測試掃描或刪除真實的 ~/Library。

    scripts 以頂層模組與 scripts 套件兩種名稱被匯入，兩個模組物件都要替換。
    """
    import importlib

    scripts_dir = str(Path(__file__).resolve().parent.parent / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    for name in ("xcode_derived_data", "scripts.xcode_derived_data"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue  # scripts 套件名稱不在 sys.path 時只有頂層名稱，略過即可
        monkeypatch.setattr(module, "DERIVED_DATA_ROOT", tmp_path / "no-derived-data")


_AMPLE_DISK_BYTES = 100 * 1024 ** 3


@pytest.fixture(autouse=True)
def _ample_disk(monkeypatch):
    """可用磁碟讀數固定為充足：無摘要紅燈的環境判定不得依賴測試機磁碟。

    只替換讀數的注入點，判定函式照跑；要測低磁碟的案例自行覆寫。兩種模組名稱都要替換。
    """
    import importlib

    scripts_dir = str(Path(__file__).resolve().parent.parent / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    for name in ("gate_result", "scripts.gate_result"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue  # scripts 套件名稱不在 sys.path 時只有頂層名稱，略過即可
        monkeypatch.setattr(module, "_free_disk_bytes", lambda _path: _AMPLE_DISK_BYTES)


# ===== 樣本資料 =====

@pytest.fixture
def sample_ticket_ids():
    """各類 Ticket ID 範例"""
    return {
        "valid_root": "0.1.1-W9-002",
        "valid_subtask": "0.1.1-W9-002.1",
        "valid_nested": "0.1.1-W9-002.1.2.3",
        "invalid_format": "my-feature",
        "invalid_no_w": "0.1.1-001",
    }


@pytest.fixture
def mock_worktree_list_output():
    """Mock git worktree list --porcelain 的輸出"""
    return """/Users/mac-eric/project/ccsession (branch refs/heads/main)
/Users/mac-eric/project/ccsession-0.1.1-W9-002.1 (branch refs/heads/feat/0.1.1-W9-002.1)
/Users/mac-eric/project/ccsession-0.1.1-W9-002.2 (branch refs/heads/feat/0.1.1-W9-002.2)"""


# ===== Mock 工具函式（#14 修復：修正未使用和格式錯誤的 fixture） =====

@pytest.fixture
def mock_run_git_command(monkeypatch):
    """
    Mock run_git_command，支援自訂返回值

    此 fixture 為主要測試提供模擬 git 命令執行功能。
    """
    def _mock_run_git_command(args, cwd=None, timeout=10):
        """模擬 git 命令執行"""
        # 預設行為：根據命令類型返回適當結果
        if len(args) >= 2 and args[0] == "worktree" and args[1] == "list":
            return (True, "/Users/mac-eric/project/ccsession (branch refs/heads/main)\n")
        elif len(args) >= 2 and args[0] == "rev-parse" and args[1] == "--verify":
            # 預設分支存在
            return (True, "")
        elif len(args) >= 1 and args[0] == "rev-list":
            # 預設返回 0 commit
            return (True, "0")
        else:
            return (True, "")

    # 在主程式中進行 mock（worktree_manager 模組內）
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    sys.path.insert(0, str(project_root / ".claude"))

    # Mock worktree_manager 中的 run_git_command
    import worktree_manager
    monkeypatch.setattr("worktree_manager.run_git_command", _mock_run_git_command)

    return _mock_run_git_command


@pytest.fixture
def mock_get_project_root(monkeypatch, tmp_path):
    """
    Mock get_project_root，返回臨時路徑

    此 fixture 為測試 derive_worktree_path 時提供模擬專案根目錄。
    """
    def _mock_get_project_root():
        return str(tmp_path / "ccsession")

    # 在主程式中進行 mock
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    sys.path.insert(0, str(project_root / ".claude"))

    import worktree_manager
    monkeypatch.setattr("worktree_manager.get_project_root", _mock_get_project_root)

    return _mock_get_project_root
