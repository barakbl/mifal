"""The repo list never rebuilds the attention list on the request (#1118)."""

from __future__ import annotations

import pytest
from api_helpers import ctx_of

from mifal import attention as attention_mod
from mifal.hub import ATTENTION_MIN_S, ATTENTION_POLL_S


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def hub(client):
    h = client.app.state.hub
    h.background = True  # the served counts are the background loop's; the fixture hub runs none
    h._clock = Clock()
    h.bus.listen(h._on_bus_event)
    yield h
    h.bus.unlisten(h._on_bus_event)
    h.background = False


@pytest.fixture
def builds(monkeypatch):
    calls: list[int] = []
    real = attention_mod.build

    def spy(*a, **kw):
        calls.append(1)
        return real(*a, **kw)

    monkeypatch.setattr(attention_mod, "build", spy)
    return calls


def test_the_request_builds_the_counts_only_the_first_time(client, hub, builds):
    assert client.get("/api/repos").status_code == 200
    assert len(builds) == 1
    hub.bus.board()  # an event right before the request
    hub.bus.runtime()
    for _ in range(3):
        assert client.get("/api/repos").status_code == 200
    assert len(builds) == 1


def test_a_burst_of_events_is_one_rebuild_per_window(client, hub, builds):
    client.portal.call(hub.refresh_attention, True)
    builds.clear()
    hub._attention_last = hub._clock()
    for _ in range(20):
        hub.bus.board()
    clock = hub._clock

    async def poll() -> int:
        n = 0
        for _ in range(int(ATTENTION_MIN_S / ATTENTION_POLL_S) + 3):
            clock.now += ATTENTION_POLL_S
            n += await hub._attention_tick(ATTENTION_POLL_S)
        return n

    assert client.portal.call(poll) == 1  # held back until the window ends, then once
    assert len(builds) == 1


def test_repos_is_published_only_when_the_counts_changed(client, hub):
    ctx_of(client)
    q = hub.bus.subscribe()

    def repos_events() -> int:
        n = 0
        while not q.empty():
            n += q.get_nowait()["type"] == "repos"
        return n

    client.portal.call(hub.refresh_attention, True)  # the baseline
    repos_events()
    client.portal.call(hub.refresh_attention)
    assert repos_events() == 0  # nothing changed
    hub._repos_shown = "{}"  # the list announced last is not the real one any more
    client.portal.call(hub.refresh_attention)
    assert repos_events() == 1
    assert hub._attention_dirty is False  # its own event does not call for another rebuild


def test_repos_is_published_when_a_run_starts(client, hub, monkeypatch):
    ctx_of(client)
    q = hub.bus.subscribe()
    client.portal.call(hub.refresh_attention, True)  # the baseline
    while not q.empty():
        q.get_nowait()
    monkeypatch.setattr(hub.slots, "running", lambda: 1)  # a run starts: no attention count moves
    client.portal.call(hub.refresh_attention)
    kinds = []
    while not q.empty():
        kinds.append(q.get_nowait()["type"])
    assert kinds.count("repos") == 1
