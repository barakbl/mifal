"""The brain map route: one repo's notes, links and saved box positions (docs/brain.md, Map)."""

from __future__ import annotations

from api_helpers import R, ctx_of
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)


def _seed(live: TestClient, count: int = 0) -> str:  # noqa: F811
    from mifal import brain, brain_index
    from mifal.schemas import BrainApproveRequest
    from mifal.api import brain_routes

    vault = brain.Vault(brain.brain_dir(None)).ensure()
    live.get(f"{R}/brain")
    name = brain_routes.repo_name(ctx_of(live)) or "acme/widgets"
    vault.ensure_pending()

    def put(rel: str, body: str, **meta: object) -> None:
        p = vault.worktree / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(brain.make_note({"repos": [name], "sources": [], **meta}, body))

    put(f"repos/{name}/_hub.md", "# Hub\n\nSee [[gotchas/a]] and [[conventions/c]].", type="hub")
    put(f"repos/{name}/gotchas/a.md", "# Gotcha A\n\nLinks [[topics/shared]] and [[nowhere]].", type="gotcha")
    put(f"repos/{name}/conventions/c.md", "# Convention C\n\nbody", type="convention")
    for i in range(count):
        put(f"repos/{name}/decisions/d{i}.md", f"# Decision {i}\n\nSee [[gotchas/a]].", type="decision")
    put("topics/shared.md", "# Shared topic\n\nbody", type="topic", repos=[])
    put("topics/unlinked.md", "# Unlinked topic\n\nbody", type="topic", repos=[])
    put("repos/other/repo/gotchas/z.md", "# Other repo\n\nbody", type="gotcha", repos=["other/repo"])
    vault.commit_pending("seed")
    vault.approve(BrainApproveRequest(accepted=[n.id for n in vault.pending().notes]))
    brain_index.rebuild(vault)
    return name


def test_map_has_the_repo_notes_links_and_linked_topics(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    body = live.get(f"{R}/brain/map").json()
    ids = {n["id"]: n for n in body["notes"]}
    assert body["repo"] == name
    assert ids[f"repos/{name}/_hub"]["cluster"] == "hub" and ids[f"repos/{name}/_hub"]["is_hub"]
    assert ids[f"repos/{name}/gotchas/a"]["cluster"] == "gotcha"
    assert ids["topics/shared"]["is_topic"]
    assert "topics/unlinked" not in ids and "repos/other/repo/gotchas/z" not in ids
    links = {(link["src"], link["dst"]): link["broken"] for link in body["links"]}
    assert links[(f"repos/{name}/_hub", f"repos/{name}/gotchas/a")] is False
    assert links[(f"repos/{name}/gotchas/a", "?nowhere")] is True
    assert body["positions"] == {}


def test_positions_round_trip_and_forget(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    res = live.put(f"{R}/brain/map/positions", json={"positions": {nid: {"x": 120, "y": -40}, "repos/gone/x": {"x": 1, "y": 2}}})
    assert res.status_code == 200 and res.json()[nid] == {"x": 120, "y": -40}
    got = live.get(f"{R}/brain/map").json()["positions"]
    assert got == {nid: {"x": 120, "y": -40}}  # the box that is not in the map is dropped on read
    live.put(f"{R}/brain/map/positions", json={"positions": {nid: None}})
    assert live.get(f"{R}/brain/map").json()["positions"] == {}


def test_invalid_positions_are_422(live: TestClient) -> None:  # noqa: F811
    _seed(live)
    for bad in ({"a": {"x": 1e12, "y": 0}}, {"a": {"x": "no", "y": 0}}, {"a": {"x": 1}}):
        assert live.put(f"{R}/brain/map/positions", json={"positions": bad}).status_code == 422
    too_many = {f"n{i}": {"x": i, "y": 0} for i in range(2001)}
    assert live.put(f"{R}/brain/map/positions", json={"positions": too_many}).status_code == 422


def test_an_empty_brain_gives_an_empty_map(live: TestClient) -> None:  # noqa: F811
    body = live.get(f"{R}/brain/map").json()
    assert body["notes"] == [] and body["links"] == [] and body["positions"] == {}


def test_300_notes(live: TestClient) -> None:  # noqa: F811
    _seed(live, count=300)
    body = live.get(f"{R}/brain/map").json()
    assert len(body["notes"]) >= 300


def test_health_flags_per_note(live: TestClient) -> None:  # noqa: F811
    from datetime import date, timedelta

    from mifal import brain, brain_index
    from mifal.brain_map import NEW_DAYS, _health
    from mifal.schemas import BrainNote

    name = _seed(live)
    body = live.get(f"{R}/brain/map").json()
    by_id = {n["id"]: n for n in body["notes"]}
    assert by_id[f"repos/{name}/_hub"]["health"] == []  # the hub never gets flags
    assert "broken" in by_id[f"repos/{name}/gotchas/a"]["health"]  # it links [[nowhere]]
    assert "broken" not in by_id[f"repos/{name}/conventions/c"]["health"]
    assert all(set(n["health"]) <= {"stale", "pending", "broken", "never", "new"} for n in body["notes"])

    # a change on the pending branch after the approval marks the note pending
    vault = brain.Vault(brain.brain_dir(None))
    vault.ensure_pending()
    (vault.worktree / f"repos/{name}/conventions/c.md").write_text(
        brain.make_note({"repos": [name], "sources": [], "type": "convention"}, "# Convention C\n\nchanged"))
    vault.commit_pending("edit")
    brain_index.rebuild(vault)
    body = live.get(f"{R}/brain/map").json()
    assert "pending" in {n["id"]: n for n in body["notes"]}[f"repos/{name}/conventions/c"]["health"]

    today = date(2026, 12, 15)
    base = BrainNote(id="x", path="x.md", title="X")
    assert _health(base, set(), set(), today) == []
    assert _health(base.model_copy(update={"stale": True}), set(), set(), today) == ["stale"]
    assert _health(base.model_copy(update={"recheck_pending": True}), set(), set(), today) == ["stale"]
    assert _health(base.model_copy(update={"shown": 3}), set(), set(), today) == ["never"]
    assert _health(base.model_copy(update={"shown": 3, "opened": 1}), set(), set(), today) == []
    assert _health(base, {"x"}, {"x"}, today) == ["pending", "broken"]
    edge = (today - timedelta(days=NEW_DAYS)).isoformat()
    assert _health(base.model_copy(update={"updated": edge}), set(), set(), today) == ["new"]
    assert _health(base.model_copy(update={"updated": (today - timedelta(days=NEW_DAYS + 1)).isoformat()}), set(), set(), today) == []
    assert _health(base.model_copy(update={"updated": "not-a-date"}), set(), set(), today) == []


def test_map_notes_carry_cited_code_paths_and_the_pending_flag(live: TestClient) -> None:  # noqa: F811
    from mifal import brain
    from mifal.api import brain_routes

    name = _seed(live)
    vault = brain.Vault(brain.brain_dir(None))
    vault.ensure_pending()
    rel = f"repos/{name}/gotchas/a.md"
    (vault.worktree / rel).write_text(brain.make_note(
        {"repos": [name], "sources": [], "type": "gotcha", "evidence": ["server/src/mifal/brain.py:12", "server/src/mifal/brain.py:99", "`uv run pytest`"]},
        "# Gotcha A\n\nbody changed",
    ))
    vault.commit_pending("edit")
    assert brain_routes.repo_name(ctx_of(live)) == name
    ids = {n["id"]: n for n in live.get(f"{R}/brain/map").json()["notes"]}
    a = ids[f"repos/{name}/gotchas/a"]
    assert a["pending"] is True and ids[f"repos/{name}/conventions/c"]["pending"] is False
    assert ids[f"repos/{name}/conventions/c"]["paths"] == []


def test_together_pairs_count_the_steps_that_opened_both_notes(tmp_path) -> None:  # noqa: ANN001
    import json

    from mifal import brain_map_edges

    def step(n: int, opened: list[str]) -> None:
        d = tmp_path / "wf" / "runs" / str(n) / "steps" / "01-coder"
        d.mkdir(parents=True)
        (d / "brain.json").write_text(json.dumps({"opened": opened}))

    step(1, ["a", "b", "outside"])
    step(2, ["b", "a", "c"])
    step(3, ["c"])
    (tmp_path / "wf" / "runs" / "4" / "steps" / "01-x").mkdir(parents=True)  # no brain.json
    got = [(t.a, t.b, t.weight) for t in brain_map_edges.together_pairs(tmp_path, {"a", "b", "c"})]
    assert got == [("a", "b", 2), ("a", "c", 1), ("b", "c", 1)]
    assert len(brain_map_edges.together_pairs(tmp_path, {"a", "b", "c"}, limit=1)) == 1


def test_map_route_lists_together_pairs(live: TestClient) -> None:  # noqa: F811
    import json

    from mifal.runtime.paths import RuntimePaths

    name = _seed(live)
    d = RuntimePaths(ctx_of(live).project).root / "wf" / "runs" / "1" / "steps" / "01-coder"
    d.mkdir(parents=True)
    a, c = f"repos/{name}/gotchas/a", f"repos/{name}/conventions/c"
    (d / "brain.json").write_text(json.dumps({"opened": [a, c, "repos/elsewhere/x"]}))
    got = live.get(f"{R}/brain/map").json()["together"]
    assert got == [{"a": c, "b": a, "weight": 1}]


def test_whole_scope_has_every_repo_and_no_positions(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    live.put(f"{R}/brain/map/positions", json={"positions": {f"repos/{name}/gotchas/a": {"x": 1, "y": 2}}})
    body = live.get(f"{R}/brain/map", params={"scope": "whole"}).json()
    ids = {n["id"] for n in body["notes"]}
    assert body["scope"] == "whole"
    assert body["positions"] == {}
    assert {f"repos/{name}/gotchas/a", "repos/other/repo/gotchas/z", "topics/shared", "topics/unlinked"} <= ids
    assert any(link["src"] == f"repos/{name}/gotchas/a" and link["dst"] == "topics/shared" for link in body["links"])
    one = live.get(f"{R}/brain/map").json()
    assert one["scope"] == "repo"
    assert "repos/other/repo/gotchas/z" not in {n["id"] for n in one["notes"]}


def test_a_bad_scope_is_refused(live: TestClient) -> None:  # noqa: F811
    assert live.get(f"{R}/brain/map", params={"scope": "nope"}).status_code == 422
