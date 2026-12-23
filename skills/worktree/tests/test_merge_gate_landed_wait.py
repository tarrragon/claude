"""
排隊中的分支已被他方寫入 target 時撤出佇列（3.9.0-W1-089）。

名額由測試自己持有（另一個開檔描述的 flock），合併閘門只能排隊。
正向對照：排隊期間分支被合入 main，閘門須印出撤出行並以 0 結束。
對照：分支未被合入，釋放名額後閘門照常取得名額並自行寫入，不印撤出行。
他方的動作接在閘門第一次輪詢之後執行，不靠計時器：此時已在排隊，偵測器也已建立；
先於偵測器合入的分支依設計不啟用偵測，計時器在負載高時會落在那之前。
CLAUDE_SLOT_WAIT_LIMIT 只讓未修正版本最後以逾時路徑結束，不會卡住；正常執行不會等到它。
"""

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
    monkeypatch.setenv("CLAUDE_SLOT_WAIT_LIMIT", "60")
    hold, early = slot_gate.acquire_slot(["pytest", "holder"], lambda: None, estimate_seconds=0.1)
    assert hold is not None and early is None
    released = []

    def release():
        if not released:
            released.append(True)
            hold.release()

    yield release
    release()


def _gate_acting_after_first_poll(repo, action):
    """回傳閘門與動作紀錄；action 在排隊的第一次輪詢之後執行一次。"""
    gate = gate_for(repo)
    create_watch, acted = gate._landed_watch, []

    def landed_watch(base):
        watch = create_watch(base)

        def poll():
            result = watch()
            if not acted:
                acted.append(True)
                action()
            return result

        return poll

    gate._landed_watch = landed_watch
    return gate, acted


def test_exits_queue_when_branch_lands_while_waiting(repo, held_slot, capsys):
    """正向對照：排隊期間分支被他方合入，撤出佇列、以 0 結束、不重複寫入。"""
    make_branch(repo, "feat/q", [HOOK_FILE])
    gate, acted = _gate_acting_after_first_poll(
        repo, lambda: git(repo, "merge", "--no-ff", "-m", "Merge feat/q (other)", "feat/q"))
    rc = wm._merge_through_gate(gate, "feat/q", "feat/q", None)
    out = capsys.readouterr()
    assert acted  # 確實排過隊
    assert rc == 0, out
    assert LANDED_MARK in out.out + out.err
    assert git(repo, "log", "--merges", "--format=%s", "main").splitlines() == ["Merge feat/q (other)"]


def test_keeps_waiting_when_branch_not_landed(repo, held_slot, capsys):
    """對照：分支未被合入，釋放名額後照常取得並自行寫入，不印撤出行。"""
    make_branch(repo, "feat/q", [HOOK_FILE])
    gate, acted = _gate_acting_after_first_poll(repo, held_slot)
    rc = wm._merge_through_gate(gate, "feat/q", "feat/q", None)
    out = capsys.readouterr()
    assert acted  # 確實排過隊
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
