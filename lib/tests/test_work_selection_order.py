"""work_selection_order：選票排序與前置排除。"""

from lib.work_selection_order import order_all, order_candidates


def _t(status="pending", priority="P2", scope=None, blocked=None):
    return {"status": status, "priority": priority, "scope_blocker": scope,
            "blockedBy": blocked or []}


def test_order_all_keeps_blocked_and_matches_order_candidates_on_startable():
    a, b, c, d = (f"1.0.0-W1-00{i}" for i in range(1, 5))
    tickets = {
        a: _t(),
        b: _t(blocked=[a], scope="擋發版"),
        c: _t(priority="P1"),
        d: _t(blocked=[b]),
    }
    assert order_all(tickets, tickets) == [b, c, a, d]
    assert order_candidates(tickets, tickets) == [c, a]
    assert order_all([a, c], tickets) == order_candidates([a, c], tickets)


def test_order_all_treat_done_drops_finished_dependents_from_count():
    a, b, c = (f"1.0.0-W1-00{i}" for i in range(1, 4))
    tickets = {a: _t(), b: _t(), c: _t(blocked=[b])}
    assert order_all([a, b], tickets) == [b, a]
    assert order_all([a, b], tickets, treat_done=[c]) == [a, b]


def test_scope_blocker_first_and_removing_it_changes_order():
    tickets = {"1.0.0-W1-001": _t(), "1.0.0-W1-009": _t(scope="擋發版")}
    assert order_candidates(tickets, tickets) == ["1.0.0-W1-009", "1.0.0-W1-001"]
    tickets["1.0.0-W1-009"]["scope_blocker"] = None
    assert order_candidates(tickets, tickets) == ["1.0.0-W1-001", "1.0.0-W1-009"]


def test_p0_before_scope_blocker_and_demoting_it_flips_order():
    tickets = {
        "1.0.0-W1-001": _t(priority="P1", scope="擋發版"),
        "1.0.0-W1-009": _t(priority="P0"),
    }
    assert order_candidates(tickets, tickets) == ["1.0.0-W1-009", "1.0.0-W1-001"]
    tickets["1.0.0-W1-009"]["priority"] = "P2"
    assert order_candidates(tickets, tickets) == ["1.0.0-W1-001", "1.0.0-W1-009"]


def test_blocked_p0_is_not_a_candidate():
    tickets = {
        "1.0.0-W1-001": _t(),
        "1.0.0-W1-002": _t(priority="P0", blocked=["1.0.0-W1-001"]),
    }
    assert order_candidates(tickets, tickets) == ["1.0.0-W1-001"]


def test_priority_order_and_unknown_priority_last():
    tickets = {
        "1.0.0-W1-001": _t(priority="??"),
        "1.0.0-W1-002": _t(priority="P2"),
        "1.0.0-W1-003": _t(priority="P1"),
        "1.0.0-W1-004": _t(blocked=["1.0.0-W1-002"]),
    }
    ranked = order_candidates(list(tickets)[:3], tickets)
    assert ranked == ["1.0.0-W1-003", "1.0.0-W1-002", "1.0.0-W1-001"]


def test_blocked_count_counts_indirect_once_and_survives_cycle():
    a, b, c, d, e = (f"1.0.0-W1-00{i}" for i in range(1, 6))
    tickets = {
        a: _t(),
        b: _t(),
        c: _t(blocked=[b, d]),
        d: _t(blocked=[b, c]),  # c 與 d 成環
        e: _t(blocked=[a]),
    }
    # b 擋 c、d（2 張），a 擋 e（1 張）
    assert order_candidates([a, b], tickets) == [b, a]


def test_id_tiebreak_is_numeric():
    ids = ["1.0.0-W1-003.10", "1.0.0-W1-003.2"]
    tickets = {i: _t() for i in ids}
    assert order_candidates(ids, tickets) == ["1.0.0-W1-003.2", "1.0.0-W1-003.10"]


def test_unfinished_blocker_excluded_even_with_scope_blocker():
    tickets = {
        "1.0.0-W1-001": _t(),
        "1.0.0-W1-002": _t(scope="x", blocked=["1.0.0-W1-003"]),
        "1.0.0-W1-003": _t(status="in_progress"),
    }
    candidates = ["1.0.0-W1-001", "1.0.0-W1-002"]
    assert order_candidates(candidates, tickets) == ["1.0.0-W1-001"]
    tickets["1.0.0-W1-003"]["status"] = "closed"
    assert order_candidates(candidates, tickets)[0] == "1.0.0-W1-002"


def test_treat_done_and_cross_version_and_missing_blocker():
    tickets = {
        "1.0.0-W1-001": _t(blocked=["1.0.0-W1-009"]),
        "1.0.0-W1-002": _t(blocked=["0.9.0-W1-001"]),
        "1.0.0-W1-003": _t(blocked=["0.9.0-W9-999"]),
        "1.0.0-W1-009": _t(status="in_progress"),
    }
    outside = {"0.9.0-W1-001": _t(status="completed")}
    ranked = order_candidates(
        ["1.0.0-W1-001", "1.0.0-W1-002", "1.0.0-W1-003"],
        tickets, resolve=outside.get, treat_done=["1.0.0-W1-009"],
    )
    assert ranked == ["1.0.0-W1-001", "1.0.0-W1-002"]
