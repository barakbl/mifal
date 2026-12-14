"""The brain map's side-panel data: `GET /brain/notes/{id}` and `POST …/recheck` (docs/brain.md, Map side panel)."""

from __future__ import annotations

import json

from api_helpers import R, ctx_of
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)
from test_brain_map import _seed

from mifal.runtime.paths import RuntimePaths


def _step(live: TestClient, ticket: str, step: str, **lists: list[str]) -> None:  # noqa: F811
    root = RuntimePaths(ctx_of(live).project).root
    d = root / ticket / "runs" / "1" / "steps" / step
    d.mkdir(parents=True, exist_ok=True)
    (d / "brain.json").write_text(json.dumps(lists))


def test_detail_has_the_text_links_history_and_usage(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    other = f"repos/{name}/conventions/c"
    _step(live, "12", "03-coder", opened=[nid, other], shown=[nid])
    _step(live, "13", "04-reviewer", cited=[nid, other])
    body = live.get(f"{R}/brain/notes/{nid}").json()
    assert body["note"]["id"] == nid and body["note"]["cluster"] == "gotcha"
    assert body["body_md"].startswith("# Gotcha A")
    assert {u["how"] for u in body["uses"]} == {"opened", "shown", "cited"}
    assert {(u["ticket"], u["role"]) for u in body["uses"]} == {("12", "coder"), ("13", "reviewer")}
    assert [t["id"] for t in body["together"]] == [other] and body["together"][0]["weight"] == 2
    assert "?nowhere" in body["broken"] and any(lk["dst"] == "topics/shared" for lk in body["links_out"])
    assert f"repos/{name}/_hub" in {lk["src"] for lk in body["links_in"]}
    assert len({lk["src"] for lk in body["links_in"]}) == len(body["links_in"])  # one row per linking note
    assert body["history"] and body["history"][0]["diff"].startswith("diff --git")
    assert body["pending"] is None and body["rechecks"] == []


def test_unknown_and_escaping_ids_are_404(live: TestClient) -> None:  # noqa: F811
    name = _seed(live)
    for bad in (f"repos/{name}/gotchas/nope", "repos/other/repo/gotchas/z", f"repos/{name}/../../x", "topics/../x"):
        assert live.get(f"{R}/brain/notes/{bad}").status_code == 404
        assert live.post(f"{R}/brain/notes/{bad}/recheck").status_code == 404


def test_recheck_queues_once_and_get_writes_nothing(live: TestClient) -> None:  # noqa: F811
    from sqlmodel import Session, select

    from mifal.db import BrainRecheck

    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    live.get(f"{R}/brain/notes/{nid}")

    def rows() -> list[BrainRecheck]:
        with Session(ctx_of(live).engine) as s:
            return list(s.exec(select(BrainRecheck)).all())

    assert rows() == []
    first = live.post(f"{R}/brain/notes/{nid}/recheck")
    assert first.status_code == 202 and first.json() == {"queued": True, "position": 1}
    second = live.post(f"{R}/brain/notes/{nid}/recheck").json()
    assert second["queued"] is False
    assert [r.reason for r in rows()] == ["manual"]
    assert live.get(f"{R}/brain/notes/{nid}").json()["note"]["recheck_pending"] is True


def test_related_and_links_in_stay_in_this_repo(live: TestClient) -> None:  # noqa: F811
    from mifal import brain, brain_index
    from mifal.schemas import BrainApproveRequest

    name = _seed(live)
    nid = f"repos/{name}/gotchas/a"
    vault = brain.Vault(brain.brain_dir(None)).ensure()
    vault.ensure_pending()
    for rel, body, repos in (
        (f"{nid}.md", "# Gotcha A\n\nLinks [[topics/shared]].", [name]),
        ("repos/other/repo/gotchas/z.md", "# Other repo\n\nSee [[gotchas/a]].", ["other/repo"]),
    ):
        p = vault.worktree / rel
        p.write_text(brain.make_note({"repos": repos, "sources": ["run-1"], "paths": ["src/x.py"]}, body))
    vault.commit_pending("share")
    vault.approve(BrainApproveRequest(accepted=[n.id for n in vault.pending().notes]))
    brain_index.rebuild(vault)
    body = live.get(f"{R}/brain/notes/{nid}").json()
    foreign = "repos/other/repo/gotchas/z"
    assert foreign not in {r["id"] for r in body["same_source"] + body["same_paths"] + body["together"]}
    assert foreign not in {lk["src"] for lk in body["links_in"]}
