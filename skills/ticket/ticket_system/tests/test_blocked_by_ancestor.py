"""blockedBy 祖先拒絕、經父子關係的循環、移除與清空防護。

E2（正向對照）：祖先依賴、父子互等、清空、移除項數超出指定皆 rc 非 0 且票檔不變。
E1（對照）：非祖先依賴、子票終態、已移出父票、帶 --confirm-empty 皆寫入。
"""
from __future__ import annotations

import argparse

import pytest

from ticket_system.commands import create as create_cmd
from ticket_system.commands import track_relations
from ticket_system.lib.parser import load_ticket, save_ticket
from ticket_system.lib.ticket_loader import get_ticket_path, list_tickets
from ticket_system.lib.ticket_ops import resolve_ticket_path

from test_ana_coupling_hint import VERSION, _create_via, _make_args, _run


@pytest.fixture
def repo(seeded_repo_root):
    return seeded_repo_root


def _create(seq, **kw):
    """建票；本檔的多張依賴票標題相近，略過重複偵測。"""
    return _create_via(_make_args(seq=seq, allow_duplicate=True, **kw))


def _set(target, value, *, add=False, remove=False, confirm_empty=False):
    ns = argparse.Namespace(
        ticket_id=target, value=value, add=add, remove=remove, confirm_empty=confirm_empty
    )
    out, _, code = _run(track_relations.execute_set_blocked_by, ns, VERSION)
    return code, out


def _try_create(**kw):
    out, _, code = _run(create_cmd.execute, _make_args(allow_duplicate=True, **kw))
    return code, out


def _update(ticket_id, **fields):
    ticket = load_ticket(VERSION, ticket_id)
    ticket.update(fields)
    save_ticket(ticket, resolve_ticket_path(ticket, VERSION, ticket_id))


def _complete(ticket_id, **fields):
    """pending 無法直接轉 completed，先經 in_progress。"""
    _update(ticket_id, status="in_progress")
    _update(ticket_id, status="completed", **fields)


def _blocked_by(ticket_id):
    return load_ticket(VERSION, ticket_id).get("blockedBy") or []


def _bytes(ticket_id):
    return get_ticket_path(VERSION, ticket_id).read_bytes()


def _ids():
    return {t["id"] for t in list_tickets(VERSION)}


def _family():
    root = _create(1, target="祖父")
    child = _create(2, parent=root, target="父")
    grandchild = _create(3, parent=child, target="孫")
    return root, child, grandchild


# --- 祖先依賴 ----------------------------------------------------------------


@pytest.mark.parametrize("add", [False, True])
@pytest.mark.parametrize("ancestor_index", [0, 1])
def test_set_blocked_by_ancestor_rejected(repo, add, ancestor_index):
    family = _family()
    ancestor, grandchild = family[ancestor_index], family[2]
    before = _bytes(grandchild)
    code, out = _set(grandchild, ancestor, add=add)
    assert code == 1
    assert "BLOCKED_BY_ANCESTOR" in out
    assert ancestor in out
    assert f"{grandchild} 的 blockedBy 未修改" in out
    assert _bytes(grandchild) == before


@pytest.mark.parametrize("ancestor_index", [0, 1])
def test_create_blocked_by_ancestor_rejected(repo, ancestor_index):
    family = _family()
    ancestor = family[ancestor_index]
    before = _ids()
    code, out = _try_create(seq=4, parent=family[1], blocked_by=[ancestor], target="新孫")
    assert code == 1
    assert "BLOCKED_BY_ANCESTOR" in out
    assert "本票未建立" in out
    assert _ids() == before


def test_completed_ancestor_still_rejected(repo):
    root, child, _ = _family()
    _complete(root)
    code, out = _set(child, root)
    assert code == 1
    assert "BLOCKED_BY_ANCESTOR" in out


# --- 經父子關係成環 ----------------------------------------------------------


def _waiting_pair():
    """A 有一子票，B 依賴 A。"""
    a = _create(1, target="甲")
    child = _create(2, parent=a, target="甲子")
    b = _create(3, blocked_by=[a], target="乙")
    return a, child, b


def test_set_blocked_by_cycle_through_parent_rejected(repo):
    _, child, b = _waiting_pair()
    before = _bytes(child)
    code, out = _set(child, b)
    assert code == 1
    assert "BLOCKED_BY_CYCLE" in out
    assert "（等子票）" in out
    assert _bytes(child) == before


def test_create_cycle_through_parent_rejected(repo):
    a, _, b = _waiting_pair()
    before = _ids()
    code, out = _try_create(seq=4, parent=a, blocked_by=[b], target="甲新子")
    assert code == 1
    assert "BLOCKED_BY_CYCLE" in out
    assert "（等子票）" in out
    assert _ids() == before


@pytest.mark.parametrize("child_status, expected", [("completed", 0), ("pending", 1)])
def test_child_status_decides_cycle(repo, child_status, expected):
    p = _create(1, target="父")
    b = _create(2, target="乙")
    child = _create(3, parent=p, target="子")
    _update(child, blockedBy=[b])
    if child_status == "completed":
        _complete(child)
    code, _ = _set(b, p)
    assert code == expected


# --- 對照 --------------------------------------------------------------------


def test_non_ancestor_dependency_written(repo):
    _, child, _ = _family()
    other = _create(4, target="無關")
    code, _ = _set(child, other)
    assert code == 0
    assert _blocked_by(child) == [other]


def test_moved_out_ticket_with_prefix_id_written(repo):
    root, child, _ = _family()
    _update(child, parent_id=None)
    _update(root, children=[])
    code, _ = _set(child, root)
    assert code == 0
    assert _blocked_by(child) == [root]


# --- 移除與清空 --------------------------------------------------------------


def _with_dependencies(count):
    deps = [_create(i, target=f"依賴{i}") for i in range(1, count + 1)]
    target = _create(count + 1, blocked_by=deps, target="目標")
    return target, deps


@pytest.mark.parametrize("remove", [True, False])
def test_emptying_requires_confirm_flag(repo, remove):
    target, (dep,) = _with_dependencies(1)
    value = dep if remove else ""
    before = _bytes(target)

    code, out = _set(target, value, remove=remove)
    assert code == 1
    assert "BLOCKED_BY_EMPTY_UNCONFIRMED" in out
    assert dep in out
    assert _bytes(target) == before

    code, out = _set(target, value, remove=remove, confirm_empty=True)
    assert code == 0
    assert f"移除：{dep}" in out
    assert _blocked_by(target) == []


def test_empty_to_empty_needs_no_flag(repo):
    target = _create(1, target="無依賴")
    code, out = _set(target, "")
    assert code == 0
    assert "移除：" not in out


def test_remove_one_of_five_lists_removed(repo):
    target, deps = _with_dependencies(5)
    code, out = _set(target, deps[2], remove=True)
    assert code == 0
    assert f"  移除：{deps[2]}\n" in out
    assert _blocked_by(target) == deps[:2] + deps[3:]


def test_overwrite_lists_removed(repo):
    target, deps = _with_dependencies(3)
    code, out = _set(target, deps[0])
    assert code == 0
    assert f"  移除：{deps[1]}, {deps[2]}\n" in out


def test_add_prints_no_removed_line(repo):
    target, _ = _with_dependencies(1)
    other = _create(3, target="新依賴")
    code, out = _set(target, other, add=True)
    assert code == 0
    assert "移除：" not in out


def test_remove_more_than_requested_rejected(repo, monkeypatch):
    target, deps = _with_dependencies(3)
    before = _bytes(target)
    monkeypatch.setattr(
        track_relations, "_execute_set_relation_field_remove", lambda current, ids: []
    )
    code, out = _set(target, deps[0], remove=True)
    assert code == 1
    assert "BLOCKED_BY_REMOVE_MISMATCH" in out
    assert all(dep in out for dep in deps)
    assert _bytes(target) == before


# --- create --source-ticket 與 --blocked-by 指同一票 --------------------------


def test_create_source_and_blocked_by_same_ticket_keeps_source(repo):
    source = _create(1, target="原票")
    new = _create(2, source_ticket=source, blocked_by=[source], target="衍生")
    assert _blocked_by(source) == []
    assert _blocked_by(new) == [source]
