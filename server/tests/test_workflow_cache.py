"""Parsed workflow meta and versions are cached by file mtime and size: no re-parse when unchanged, no stale read."""

from __future__ import annotations

import pytest
from test_workflow_store import graph, meta, store  # noqa: F401  (fixtures and builders)

from mifal import workflows


@pytest.fixture(autouse=True)
def _fresh_parse_cache():
    """`_PARSED` is process-global and clears itself at `_PARSED_MAX` entries, so entries left by other tests could
    evict this test's files mid-warm-up and force a re-parse. Start each test with an empty cache."""
    workflows._PARSED.clear()
    yield
    workflows._PARSED.clear()


@pytest.fixture
def parses(monkeypatch):
    calls: list[str] = []
    real = workflows._load_yaml
    monkeypatch.setattr(workflows, "_load_yaml", lambda path: (calls.append(path.name), real(path))[1])
    return calls


def test_repeat_reads_do_not_parse_again(store, parses):  # noqa: F811
    store.create(meta("w", active_version=None), graph())
    store.publish("w", graph(2), "two")
    store.list(), store.active("w"), store.versions("w")
    parses.clear()
    for _ in range(3):
        store.list(), store.meta("w"), store.versions("w"), store.latest("w")
    assert parses == []


def test_publish_and_activation_show_at_once(store, parses):  # noqa: F811
    store.create(meta("w", active_version=None), graph())
    assert store.active("w") is None
    store.set_active("w", 1)
    assert store.active("w").version == 1 and store.meta("w").active_version == 1
    v2 = store.publish("w", graph(2), "two")
    assert [v.version for v in store.versions("w")] == [1, v2.version]
    store.set_active("w", v2.version)
    assert store.active("w").version == v2.version


def test_an_outside_edit_is_picked_up(store):  # noqa: F811
    store.create(meta("w", active_version=None), graph())
    assert store.meta("w").description == "A workflow"
    path = store._meta_path("w")
    path.write_text(path.read_text().replace("A workflow", "Something longer than before"), encoding="utf-8")
    assert store.meta("w").description == "Something longer than before"


def test_callers_may_mutate_what_they_get(store):  # noqa: F811
    store.create(meta("w", active_version=None), graph())
    store.meta("w").description = "changed"
    store.version("w", 1).graph.nodes.clear()
    assert store.meta("w").description == "A workflow"
    assert store.version("w", 1).graph.nodes


def test_repeat_reads_do_not_parse_again_with_a_nearly_full_cache(store, parses, monkeypatch):  # noqa: F811
    store.create(meta("w", active_version=None), graph())
    store.publish("w", graph(2), "two")
    # leave room for this workflow's few files only: the cache is as full as it can be without evicting them
    filler = {f"filler-{i}": (0, 0, None) for i in range(workflows._PARSED_MAX - 8)}
    workflows._PARSED.update(filler)
    store.list(), store.active("w"), store.versions("w")
    parses.clear()
    for _ in range(3):
        store.list(), store.meta("w"), store.versions("w"), store.latest("w")
    assert parses == []
