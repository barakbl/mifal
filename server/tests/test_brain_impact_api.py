"""Issue #1192: `GET /brain/impact`, `POST /brain/notes/{id}/filler` and the new counters on the notes list."""

from __future__ import annotations

from api_helpers import R, ctx_of
from brain_impact_helpers import ALPHA_FAIL, UNWARNED_FAIL, seed_run
from fastapi.testclient import TestClient
from sqlmodel import Session
from test_api_integration import live  # noqa: F401  (fixture)
from test_brain_map import _seed

from mifal import brain, brain_index
from mifal.db import BrainNoteUse
from mifal.runtime.paths import RuntimePaths
from mifal.util import iso
from mifal.db import utcnow


def _warns_note(live: TestClient) -> str:  # noqa: F811
    name = _seed(live)
    vault = brain.Vault(brain.brain_dir(None))
    p = vault.path / f"repos/{name}/gotchas/warns.md"
    p.write_text(brain.make_note({"type": "gotcha", "repos": [name], "sources": []}, "# Alpha\n\n`test_alpha` fails with the clock."))
    vault._commit_all("warns")
    brain_index.rebuild(vault)
    return f"repos/{name}/gotchas/warns"


def test_impact_has_the_rows_the_summary_and_the_baseline(live: TestClient) -> None:  # noqa: F811
    nid = _warns_note(live)
    root = RuntimePaths(ctx_of(live).project).root
    now = iso(utcnow())
    seed_run(root, "10", at=now, coder_had=[nid], fix_had=[nid], fail_text=ALPHA_FAIL, retry_passes=True, reasons={nid: "failure"})
    seed_run(root, "11", at=now, coder_had=[], fix_had=None, fail_text=ALPHA_FAIL, retry_passes=None)
    seed_run(root, "12", at=now, coder_had=[], fix_had=[], fail_text=UNWARNED_FAIL, retry_passes=True)
    with Session(ctx_of(live).engine) as s:
        s.add(BrainNoteUse(note_id=nid, delivered=4, relevant=0, last_delivered=utcnow()))
        s.commit()
    body = live.get(f"{R}/brain/impact").json()
    row = next(n for n in body["notes"] if n["id"] == nid)
    assert row["delivered"] == 4 and row["with_note"] == 1 and row["missed"] == 1
    assert row["fixed_after"] == {"n": 1, "m": 1} and row["title"]
    assert {"only_filler", "failure_with_it", "missed"} <= set(row["flags"])
    assert row["last_delivered"] and row["filler_off_since"] is None
    assert body["summary"]["warned"] == 2 and body["summary"]["with_note"] == 1 and body["summary"]["missed"] == 1
    assert body["summary"]["steps"] == 5 and body["summary"]["avg_brain_bytes"] == 1000
    assert body["baseline"] == {"fixed": 1, "total": 1}


def test_impact_of_a_repo_without_runs_is_empty(live: TestClient) -> None:  # noqa: F811
    _warns_note(live)
    body = live.get(f"{R}/brain/impact").json()
    assert body["summary"]["steps"] == 0 and body["baseline"] == {"fixed": 0, "total": 0}
    assert all(n["delivered"] == 0 and n["flags"] == [] for n in body["notes"])


def test_notes_list_has_delivered_relevant_and_the_filler_day(live: TestClient) -> None:  # noqa: F811
    nid = _warns_note(live)
    with Session(ctx_of(live).engine) as s:
        s.add(BrainNoteUse(note_id=nid, delivered=7, relevant=2, last_delivered=utcnow()))
        s.commit()
    note = next(n for n in live.get(f"{R}/brain/notes").json() if n["id"] == nid)
    assert (note["delivered"], note["relevant"]) == (7, 2) and note["last_delivered"] and note["filler_off_since"] is None


def test_turning_filler_back_on_and_unknown_notes(live: TestClient) -> None:  # noqa: F811
    nid = _warns_note(live)
    r = live.post(f"{R}/brain/notes/{nid}/filler", json={"on": True})
    assert r.status_code == 200 and r.json() == {"filler_off_since": None}
    assert live.post(f"{R}/brain/notes/{nid}-nope/filler", json={"on": True}).status_code == 404
    assert live.post(f"{R}/brain/notes/repos/x/../../y/filler", json={"on": True}).status_code == 404
