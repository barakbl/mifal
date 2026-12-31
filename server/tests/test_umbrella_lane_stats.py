"""Issue #1585: the numbers for each lane, counted from the runs and verdicts mifal saved; the question about copies in the final
review; `lanes` in the result. Hand-saved verdicts, no model, no clock."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

from test_umbrella_gate import gate_ready, your_turn
from test_umbrella_tickets import GREEN

from mifal.runtime import lane_stats, umbrella_contract as uc, umbrella_result as result

LANES = [
    {"key": "posts", "title": "Posts lane", "owns": ["web/posts/**"], "steps": ["T1", "T2", "T3"], "blocked_by": [], "helpers": [], "line": 0},
    {"key": "media", "title": "Media lane", "owns": ["web/media/**", "api/media.py"], "steps": ["T4"], "blocked_by": [], "helpers": [], "line": 0},
]


def f(summary: str, severity: str = "should_fix", file: str | None = "web/posts/a.tsx") -> dict[str, Any]:
    return {"severity": severity, "summary": summary, "file": file, "line": 1, "fix": None}


def step(sid: str, role: str, status: str = "succeeded") -> Any:
    return SimpleNamespace(id=sid, role=role, status=status, node_name=sid)


def stub(tmp_path, runs: dict[tuple[int, int], dict[str, Any]]) -> tuple[Any, Any]:
    """An index and paths over `runs`: (ticket, seq) -> {kind, status, pr, duration_ms, steps, verdicts: step id -> findings}."""
    records = {}
    for (ticket, seq), r in runs.items():
        for sid, findings in r.get("verdicts", {}).items():
            d = tmp_path / str(ticket) / str(seq) / sid
            d.mkdir(parents=True, exist_ok=True)
            (d / "verdict.json").write_text(json.dumps({"findings": findings}), encoding="utf-8")
        records[(ticket, seq)] = SimpleNamespace(
            ticket=str(ticket), seq=seq, kind=r.get("kind", "issue"), status=r.get("status", "succeeded"), pr=r.get("pr"),
            duration_ms=r.get("duration_ms", 0), steps=r["steps"])

    def load(t: str, s: int) -> Any:
        try:
            return records[(int(t), s)]
        except KeyError:
            raise FileNotFoundError(t) from None

    index = SimpleNamespace(load=load, list=lambda ticket=None, limit=200: [r for (t, _), r in records.items() if str(t) == ticket])
    paths = SimpleNamespace(step_dir=lambda t, s, sid: tmp_path / str(t) / str(s) / sid,
                            list_seqs=lambda t: sorted(s for (tt, s) in records if str(tt) == t))
    return index, paths


async def with_lanes(tmp_path, monkeypatch):
    h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
    uc.update(h.engine, out.umbrella, lambda d: (d["lock"]["contract"].__setitem__("lanes", LANES), d.__setitem__("opened", {"posts": 82, "media": 83})))
    return h, out, t, merged


def rt_of(h: Any, index: Any, paths: Any) -> Any:
    return SimpleNamespace(engine=h.engine, index=index, paths=paths)


def test_counts_are_per_lane_deduplicated_over_rounds_and_final_findings_are_matched_by_owns(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await with_lanes(tmp_path, monkeypatch)
        from mifal.runtime import integration

        pr = integration.state(h.engine, out.umbrella)["pr"]
        runs = {
            (82, 1): {"duration_ms": 1000, "steps": [step("c1", "coder"), step("r1", "reviewer"), step("c2", "coder"), step("c3", "coder", "skipped")],
                      "verdicts": {"r1": [f("Leaks a handle", "blocking"), f("Typo"), f("Typo again")]}},
            (82, 2): {"duration_ms": 2500, "steps": [step("c1", "coder"), step("r1", "reviewer")],
                      "verdicts": {"r1": [f("Leaks a handle", "should_fix"), f("Typo")]}},  # the same two again, one less severe
            (83, 1): {"duration_ms": 10, "steps": [step("c1", "coder")]},  # a Coder but no reviewer
            (out.umbrella, 3): {"kind": "review", "pr": SimpleNamespace(number=pr), "steps": [step("a", "reviewer"), step("b", "reviewer")],
                                "verdicts": {"a": [f("Copy of the date helper", "blocking", "web/posts/b.tsx"), f("Copy of the date helper", "blocking", "web/media/b.tsx"),
                                                   f("Odd name", "nice_to_have", "api/media.py")], "b": [f("Copy of the date helper", "blocking", "web/media/b.tsx"), f("No file", "blocking", None)]}},
        }
        index, paths = stub(tmp_path / "runs", runs)
        rows = lane_stats.of(rt_of(h, index, paths), out.umbrella)
        posts, media = rows
        assert (posts["key"], posts["number"], posts["title"], posts["run_seq"], posts["steps"]) == ("posts", 82, "Posts lane", 2, 3)
        assert (posts["duration_ms"], posts["coder_rounds"]) == (3500, 3)  # c3 was skipped
        assert posts["review"] == {"blocking": 1, "smaller": 2}  # "Leaks a handle" and "Typo" once each over two rounds, "Typo again" is a second smaller one
        assert posts["final"] == {"blocking": 1, "smaller": 0}
        assert (media["number"], media["run_seq"], media["steps"], media["coder_rounds"], media["review"]) == (83, 1, 1, 1, None)
        assert media["final"] == {"blocking": 1, "smaller": 1}
        await h.rt.stop()

    asyncio.run(main())


def test_a_lane_has_null_for_a_review_that_did_not_finish_and_zero_for_a_review_with_no_finding(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await with_lanes(tmp_path, monkeypatch)
        runs = {(82, 1): {"steps": [step("c1", "coder"), step("r1", "reviewer")], "verdicts": {"r1": []}}}
        rows = lane_stats.of(rt_of(h, *stub(tmp_path / "runs", runs)), out.umbrella)
        assert rows[0]["review"] == {"blocking": 0, "smaller": 0} and rows[0]["final"] is None
        assert rows[1] == {"key": "media", "number": 83, "title": "Media lane", "run_seq": None, "steps": 1, "duration_ms": 0, "cost_usd": 0.0,
                           "coder_rounds": 0, "review": None, "final": None}
        await h.rt.stop()

    asyncio.run(main())


def test_a_lane_without_a_ticket_yet_is_left_out_and_no_lanes_is_an_empty_list(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await with_lanes(tmp_path, monkeypatch)
        uc.update(h.engine, out.umbrella, lambda d: d.__setitem__("opened", {"posts": 82}))
        assert [r["key"] for r in lane_stats.of(rt_of(h, *stub(tmp_path / "runs", {})), out.umbrella)] == ["posts"]
        uc.update(h.engine, out.umbrella, lambda d: d["lock"]["contract"].__setitem__("lanes", []))
        assert lane_stats.of(rt_of(h, *stub(tmp_path / "runs", {})), out.umbrella) == []
        await h.rt.stop()

    asyncio.run(main())


def test_the_result_has_lanes_only_when_the_contract_has_them(tmp_path, monkeypatch):
    async def main():
        h, out, t, merged = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        await your_turn(h, out, merged)
        assert result.result(h.rt, out.umbrella)["lanes"] == []
        uc.update(h.engine, out.umbrella, lambda d: (d["lock"]["contract"].__setitem__("lanes", LANES), d.__setitem__("opened", {"posts": 82})))
        [lane] = result.result(h.rt, out.umbrella)["lanes"]
        assert (lane["key"], lane["number"], lane["review"], lane["final"]) == ("posts", 82, None, None)
        await h.rt.stop()

    asyncio.run(main())


def test_the_final_reviewers_are_asked_about_copies_only_when_there_are_lanes_and_the_contract_ticket_gets_the_lane_questions(tmp_path, monkeypatch):
    async def main():
        h, out, t, _ = await gate_ready(tmp_path, monkeypatch, test=GREEN)
        assert uc.reviewer_section(h.engine, out.umbrella) == ""  # no lanes
        uc.update(h.engine, out.umbrella, lambda d: d["lock"]["contract"].__setitem__("lanes", LANES))
        text = uc.reviewer_section(h.engine, out.umbrella)
        assert "did two lanes build the same thing twice?" in text and "`blocking`" in text and "posts: Posts lane" in text and "`web/posts/**`" in text
        assert uc.reviewer_section(h.engine, t) == ""  # a work ticket
        contract_text = uc.reviewer_section(h.engine, out.contract_ticket)
        assert "What is missing?" in contract_text and "same files but are not in one lane" in contract_text and "listed in `built`" in contract_text
        await h.rt.stop()

    asyncio.run(main())
