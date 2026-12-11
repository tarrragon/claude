"""
排隊中的分支已被他方寫入 target 時撤出佇列（3.9.0-W1-089）。

名額由測試自己持有（另一個開檔描述的 flock），合併閘門只能排隊。
正向對照：排隊期間另一執行緒把分支合入 main，閘門須印出撤出行並以 0 結束。
對照：分支未被合入，釋放名額後閘門照常取得名額並自行寫入，不印撤出行。
持有者以極小預估秒數登記，CLAUDE_SLOT_WAIT_LIMIT 讓未修正版本在數秒後以逾時路徑結束，不會卡住。
"""

import threading
import time

import pytest

from .test_merge_gate_batch import gate_for, git, make_branch, repo  # noqa: F401  (fixture；並設好 sys.path)

import merge_gate as mg  # noqa: E402
import worktree_manager as wm  # noqa: E402
from lib import slot_gate  # noqa: E402

LANDED_MARK = "排隊中偵測到分支已寫入"
# 選中 hooks 套件（交給 gate_for 的假執行器）；fixture 帶 pubspec，改 lib/ 會選中 flutter 而需生成產物
HOOK_FILE = ".claude/hooks/x.py"


@pytest.fixture
def held_slot(repo, monkeypatch):
    """測試持有唯一名額；回傳釋放函式。"""
    monkeypatch.setenv("CLAUDE_SLOT_WAIT_LIMIT", "4")
    hold, early = slot_gate.acquire_slot(["pytest", "holder"], lambda: None, estimate_seconds=0.1)
    assert hold is not None and early is None
    released = []

    def release():
        if not released:
            released.append(True)
            hold.release()

    yield release
    release()


def _after(seconds, action):
    timer = threading.Timer(seconds, action)
    timer.start()
    return timer


def test_exits_queue_when_branch_lands_while_waiting(repo, held_slot, capsys):
    """正向對照：排隊期間分支被他方合入，撤出佇列、以 0 結束、不重複寫入。"""
    make_branch(repo, "feat/q", [HOOK_FILE])
    timer = _after(0.5, lambda: git(repo, "merge", "--no-ff", "-m", "Merge feat/q (other)", "feat/q"))
    try:
        rc = wm._merge_through_gate(gate_for(repo), "feat/q", "feat/q", None)
    finally:
        timer.join()
    out = capsys.readouterr()
    assert rc == 0, out
    assert LANDED_MARK in out.out + out.err
    assert git(repo, "log", "--merges", "--format=%s", "main").splitlines() == ["Merge feat/q (other)"]


def test_keeps_waiting_when_branch_not_landed(repo, held_slot, capsys):
    """對照：分支未被合入，釋放名額後照常取得並自行寫入，不印撤出行。"""
    make_branch(repo, "feat/q", [HOOK_FILE])
    timer = _after(0.5, held_slot)
    try:
        rc = wm._merge_through_gate(gate_for(repo), "feat/q", "feat/q", None)
    finally:
        timer.join()
    out = capsys.readouterr()
    assert rc == 0, out
    assert LANDED_MARK not in out.out + out.err
    assert len(git(repo, "log", "--merges", "--format=%s", "main").splitlines()) == 1


def _watch_for(repo, branch):
    gate = gate_for(repo)
    gate.queue_extra(branch, "main", None)
    return gate._landed_watch("main")


def test_watch_disabled_for_branch_without_own_commits(repo):
    """邊界：進入排隊時分支 head 已是 main 祖先（ahead=0），偵測器不啟用，不會誤報已合入。"""
    git(repo, "branch", "feat/empty", "main")
    watch = _watch_for(repo, "feat/empty")
    assert watch() is None
    assert watch() is None


def test_watch_fires_for_branch_with_own_commits_after_landing(repo):
    """對照：有自有提交的分支在建立偵測器後被合入，偵測器拋 SlotWaitRefused。"""
    make_branch(repo, "feat/q", [HOOK_FILE])
    watch = _watch_for(repo, "feat/q")
    assert watch() is None
    git(repo, "merge", "--no-ff", "-m", "Merge feat/q (other)", "feat/q")
    with pytest.raises(mg.SlotWaitRefused):
        for _ in range(30):  # 每 LANDED_CHECK_SECONDS 檢查一次
            watch()
            time.sleep(0.1)


def test_landed_check_ignores_unknown_branch_sha(repo):
    """取不到分支 sha（_own 為 None）時不判定已寫入。"""
    gate = gate_for(repo)
    gate._own = None
    assert gate._queued_branch_landed("main") is None
