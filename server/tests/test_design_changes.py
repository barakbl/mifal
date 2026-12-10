"""#610: the changes list: the migration of `pins.json`, the way back, and that Apply sends the approved changes only."""

from __future__ import annotations

import pytest
from test_design_build import built, design_of
from test_design_run import run

from mifal import design_build as db
from mifal import design_changes as dc
from mifal import design_review as dr
from mifal.runtime import design_state as ds
from mifal.schemas import AddPinRequest, ApplyRequest, DecisionRequest

OLD = {"a": {
    "v1": [
        {"id": "p1", "selector": "#main", "text": "Bigger", "status": "open", "source": "user", "created_at": "t"},
        {"id": "p2", "selector": "#x", "text": "Held", "status": "resolved", "source": "user"},
        {"id": "p3", "selector": "body", "text": "Spacing", "status": "proposed", "source": "ui", "severity": "should_fix", "review": "r1",
         "repeat_of": "r0/v1/p9"},
        {"id": "p4", "selector": "body", "text": "Colour", "status": "dismissed", "reason": "On purpose", "source": "ux", "review": "r1"},
        {"id": "p5", "selector": "body", "text": "Later", "status": "deferred", "source": "ux", "review": "r1"},
        {"id": "p6", "selector": "#main", "text": "Done", "status": "applied", "reason": "done", "source": "user"},
        {"id": "p7", "selector": "#gone", "text": "Gone", "status": "lost", "reason": "the target no longer exists in v2", "source": "user"},
    ],
    "v2": [
        {"id": "p8", "selector": "#main", "text": "Bigger", "status": "open", "source": "user", "carried_from": "v1/p1"},
    ],
}}


def test_a_parked_design_converts_its_pins_to_changes():
    out = dc.migrate(OLD)["a"]
    by_id = {c["id"]: c for c in out}
    assert "p1" not in by_id and by_id["p8"]["version"] == "v1" and "carried_from" not in by_id["p8"]  # the copy is the live one
    assert [(c["id"], c["status"], c["source"]) for c in out] == [
        ("p2", "rejected", "you"), ("p3", "proposed", "ui"), ("p4", "rejected", "ux"), ("p5", "carried", "ux"),
        ("p6", "applied", "you"), ("p7", "rejected", "you"), ("p8", "approved", "you"),
    ]
    assert "repeat_of" not in by_id["p3"] and by_id["p4"]["reason"] == "On purpose"


def test_the_way_back_gives_the_old_shape_and_a_round_trip_keeps_the_data():
    changes = dc.migrate(OLD)
    back = dc.to_pins(changes)
    assert set(back["a"]) == {"v1"}  # p8 was raised on v1
    statuses = {p["id"]: (p["status"], p["source"]) for p in back["a"]["v1"]}
    assert statuses["p8"] == ("open", "user") and statuses["p4"] == ("dismissed", "ux") and statuses["p5"] == ("deferred", "ux")
    assert statuses["p3"] == ("proposed", "ui") and statuses["p6"] == ("applied", "user")
    assert dc.migrate(back) == changes  # upgrade, downgrade, upgrade


def test_read_converts_in_memory_and_write_makes_changes_json_leaving_pins_json_alone(tmp_path):
    ds.write_json(tmp_path / ds.PINS_JSON, OLD)
    before = (tmp_path / ds.PINS_JSON).read_text()
    assert len(dc.items(tmp_path, "a")) == 7
    assert not (tmp_path / ds.CHANGES_JSON).exists()  # a finished design is only read: nothing is written
    dc.write(tmp_path, dc.read(tmp_path))
    assert (tmp_path / ds.CHANGES_JSON).is_file() and (tmp_path / ds.PINS_JSON).read_text() == before
    assert dc.read(tmp_path) == dc.migrate(OLD)


def test_a_new_design_starts_with_an_empty_changes_list_and_an_old_one_keeps_its_pins(tmp_path):
    ds.ensure_design_dirs(tmp_path / "new")
    assert (tmp_path / "new" / ds.CHANGES_JSON).is_file() and not (tmp_path / "new" / ds.PINS_JSON).exists()
    (tmp_path / "old").mkdir()
    ds.write_json(tmp_path / "old" / ds.PINS_JSON, OLD)
    ds.ensure_design_dirs(tmp_path / "old")
    assert not (tmp_path / "old" / ds.CHANGES_JSON).exists()


def test_a_parked_design_with_only_pins_json_is_applied_on_the_changes_list(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        design = design_of(h, n)
        (design / ds.CHANGES_JSON).unlink()
        ds.write_json(design / ds.PINS_JSON, {"a": {"v1": [
            {"id": "p1", "selector": "#main", "text": "Make it wider", "status": "open", "source": "user"},
            {"id": "p2", "selector": "#main", "text": "Maybe", "status": "proposed", "source": "ux", "severity": "nice_to_have"},
        ]}})
        assert [p.status for p in b.list_pins(n, "a", "v1")] == ["approved", "proposed"]
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        prompt = (design / job.prompt_file).read_text()
        assert "Make it wider" in prompt and "Maybe" not in prompt
        await db.drain()
        assert {p.id: p.status for p in b.list_pins(n, "a", "v2")} == {"p1": "applied", "p2": "proposed"}
        assert (design / ds.CHANGES_JSON).is_file()
        await h.rt.stop()

    run(main())


def test_apply_with_nothing_approved_is_refused_even_with_a_proposed_finding_and_a_chat_message(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        await b.send_chat(n, "a", "v1", "Make the header calmer")
        design = design_of(h, n)
        data = dc.read(design)
        data.setdefault("a", []).append({"id": "p9", "selector": "body", "text": "A finding", "status": "proposed", "source": "ui"})
        dc.write(design, data)
        with pytest.raises(db.NothingToApply) as err:
            b.apply(n, "a", ApplyRequest(version="v1"))
        assert err.value.reason == "nothing_to_apply"
        mine = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Mine"))  # your own request starts approved
        job = b.apply(n, "a", ApplyRequest(version="v1"))
        prompt = (design / job.prompt_file).read_text()
        assert mine.text in prompt and "calmer" not in prompt and "A finding" not in prompt
        await db.drain()
        await h.rt.stop()

    run(main())


def test_any_change_can_be_carried_and_rejecting_needs_a_reason(tmp_path):
    async def main():
        h, studio, b, n = await built(tmp_path)
        rv = dr.DesignReview(b)
        mine = b.add_pin(n, "a", "v1", AddPinRequest(selector="#main", text="Mine"))
        with pytest.raises(db.BadPin):
            rv.decide(n, "a", "v1", mine.id, DecisionRequest(action="reject"))
        assert rv.decide(n, "a", "v1", mine.id, DecisionRequest(action="carry")).status == "carried"
        await h.rt.stop()

    run(main())
