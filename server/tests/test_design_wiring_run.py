"""#531 through the engine with fake agents: a plan without an e2e test per owned transition gets a Plan gaps section,
and a reviewer that finds an owned transition unwired reports it as blocking."""

from __future__ import annotations

import json
import subprocess

from engine_stubs import Harness
from test_design_flows import two_flows
from test_phase6_runtime import PAD, run, steps

from mifal import design_flows as flows
from mifal.runtime.paths import VERDICT_JSON

REF = "7-settings"


def prepare(h: Harness, row, esc, extra: str = "") -> int:
    """Commit the design's flows.json to main and open a ticket that owns both transitions."""
    d = h.root / "docs" / "design" / REF
    d.mkdir(parents=True)
    (d / "flows.json").write_bytes(flows.dump_flows([row, esc]))
    for args in (
        ["add", "."], ["-c", "user.email=a@example.com", "-c", "user.name=T", "commit", "-qm", "design"],
        ["push", "-q", "origin", "HEAD"],
    ):
        subprocess.run(["git", *args], cwd=h.root, check=True, capture_output=True)
    body = f"<!-- mifal:design {REF} -->\n" + flows.apply_flows("## Goal\n\nBuild it.\n", [row, esc]) + extra
    return h.gh.add_issue("Build settings", body=body, labels=("mifal:ready",)).number


def plan(*titles: str) -> dict:
    tests = "".join(f"- e2e: {t}\n" for t in titles)
    return {"match": {"role": "planner"}, "structured": {
        "plan_md": "## Goal\n\nWire it." + PAD + f"\n## Tests\n\n{tests}", "risk": {"level": "low", "note": ""}, "next": "code"}}


def test_a_plan_lacking_a_test_for_an_owned_transition_gets_a_plan_gap(tmp_path):
    async def main():
        row, esc = two_flows()
        h = Harness(tmp_path, responses=[plan(flows.flow_title(row))])
        await h.rt.start()
        n = prepare(h, row, esc)
        await h.run_to_idle()
        rec = h.record(n)
        out = (h.paths.step_dir(str(n), 1, steps(rec, "Planner")[0].id) / "output.md").read_text()
        gap = out.split("## Plan gaps")[1]
        assert flows.flow_title(esc) in gap and flows.flow_title(row) not in gap
        assert any("no e2e test planned" in str(e) for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_plan_with_a_test_per_owned_transition_has_no_gap(tmp_path):
    async def main():
        row, esc = two_flows()
        h = Harness(tmp_path, responses=[plan(flows.flow_title(row), flows.flow_title(esc))])
        await h.rt.start()
        n = prepare(h, row, esc)
        await h.run_to_idle()
        rec = h.record(n)
        assert "## Plan gaps" not in (h.paths.step_dir(str(n), 1, steps(rec, "Planner")[0].id) / "output.md").read_text()
        await h.rt.stop()

    run(main())


def test_an_unwired_owned_transition_is_a_blocking_finding(tmp_path):
    async def main():
        row, esc = two_flows()
        h = Harness(tmp_path, responses=[plan(flows.flow_title(row), flows.flow_title(esc))])
        await h.rt.start()
        n = prepare(h, row, esc, extra="\n[fake:unwired]\n")
        await h.run_to_idle()
        rec = h.record(n)
        found = []
        for s in rec.steps:
            v = h.paths.step_dir(str(n), 1, s.id) / VERDICT_JSON
            if s.role == "reviewer" and v.is_file():
                found += [f for f in json.loads(v.read_text())["findings"] if f["severity"] == "blocking"]
        assert found and flows.flow_title(row) in found[0]["summary"] and "no navigation" in found[0]["summary"]
        await h.rt.stop()

    run(main())
