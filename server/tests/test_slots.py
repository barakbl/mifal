from __future__ import annotations

from mifal.runtime.slots import RunSlots


def test_grants_up_to_total():
    total = [2]
    s = RunSlots(lambda: total[0])
    assert s.acquire("a", 5) == 2
    assert s.running() == 2 and s.free() == 0
    assert s.acquire("b", 1) == 0
    assert s.waiting() == ["a", "b"]


def test_fewest_held_first_and_wake_on_release():
    s = RunSlots(lambda: 2)
    woke: list[int] = []
    s.subscribe(lambda: woke.append(1))
    assert s.acquire("a", 2) == 2
    assert s.acquire("b", 1) == 0
    s.release("a")
    assert woke == [1]
    # a holds 1 and asks again, but b (holds 0, waiting) ranks first
    assert s.acquire("a", 1) == 0
    assert s.acquire("b", 1) == 1
    assert s.waiting() == ["a"]


def test_ties_broken_by_waiting_age():
    s = RunSlots(lambda: 1)
    assert s.acquire("x", 1) == 1
    assert s.acquire("b", 1) == 0
    assert s.acquire("c", 1) == 0
    assert s.waiting() == ["b", "c"]
    s.release("x")
    assert s.acquire("c", 1) == 0  # b waited longer
    assert s.acquire("b", 1) == 1


def test_total_is_read_live_and_unsubscribe():
    total = [1]
    s = RunSlots(lambda: total[0])
    calls: list[int] = []
    off = s.subscribe(lambda: calls.append(1))
    assert s.acquire("a", 3) == 1
    total[0] = 3
    assert s.acquire("a", 3) == 2
    off()
    s.release("a")
    assert calls == []
    assert s.held("a") == 2


def test_zero_ask_clears_waiting_and_forget():
    s = RunSlots(lambda: 1)
    s.acquire("a", 1)
    s.acquire("b", 1)
    assert s.waiting() == ["b"]
    s.acquire("b", 0)
    assert s.waiting() == []
    s.acquire("b", 1)
    s.forget("b")
    assert s.waiting() == []


def test_dropping_a_wait_wakes_the_others():
    s = RunSlots(lambda: 1)
    woke: list[int] = []
    s.subscribe(lambda: woke.append(1))
    s.acquire("a", 1)
    s.acquire("b", 1)  # waiting
    s.acquire("b", 0)  # paused / nothing to run: no longer ahead of anyone
    assert woke == [1] and s.waiting() == []
    s.acquire("c", 1)
    s.forget("c")
    assert woke == [1, 1]
    s.forget("c")  # nothing to drop: no wake
    assert woke == [1, 1]
