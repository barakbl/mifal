"""Issue #624: the Contract tests step in a run: the plan's fragments, the app started, requests checked against them."""

from __future__ import annotations

import asyncio
import os
import contextlib
import json
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from engine_stubs import Harness
from test_contract_check import make_app
from test_issue_changes import PAD, Spy

from mifal import api_inventory, contract_diff
from mifal.runtime import contract_node
from mifal.runtime.agent_fake import fake_contracts
from mifal.schemas import ContractFragment

SERVER = Path(__file__).resolve().parents[1]


def run(coro):
    return asyncio.run(coro)


def planner(marker: str, **extra) -> dict:
    out = {"plan_md": "## Brief" + PAD, "risk": {"level": "low", "note": ""}, "next": "code",
           "contracts": fake_contracts(marker), **extra}
    return {"match": {"role": "planner"}, "structured": out}


def serve(app):
    """Replace the app start with an ASGI client on `app`."""
    @contextlib.asynccontextmanager
    async def open_client(config, worktree):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://app") as c:
            yield c

    return open_client


def contract_step(rec):
    return next(s for s in rec.steps if s.check_kind == "contract")


def result(h, n, step) -> dict:
    return json.loads((h.paths.step_dir(str(n), 1, step.id) / "result.json").read_text())


def test_a_matching_app_passes_and_the_fragments_are_committed_and_shown(tmp_path, monkeypatch):
    monkeypatch.setattr(contract_node, "open_client", serve(make_app()))

    async def main():
        h = Harness(tmp_path, responses=[planner("[fake:contract] [fake:contract-sse]")])
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        names = [x.split("-", 1)[1] for x in h.step_names(rec)]
        assert names.index("Run tests") < names.index("Contract tests") < names.index("Code review")
        step = contract_step(rec)
        assert step.status == "succeeded" and step.summary == "Contract matches (2 check(s))"
        pstep = next(s for s in rec.steps if s.role == "planner")
        folder = h.paths.step_dir(str(n), 1, pstep.id) / "contract"
        assert {p.name for p in folder.iterdir()} == {"openapi.yaml", "asyncapi.yaml"}
        assert "## API contract" in spy.prompts("coder")[0] and f"docs/api/{n}-fake-items/openapi.yaml" in spy.prompts("coder")[0]
        reviews = spy.prompts("reviewer")
        assert reviews and all("## API contract" in p and "Flag every difference between the code and the fragment" in p for p in reviews)
        tree = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", f"mifal/issue-{n}"], cwd=h.root, capture_output=True, text=True, check=True,
        ).stdout.split()
        assert {f"docs/api/{n}-fake-items/openapi.yaml", f"docs/api/{n}-fake-stream/asyncapi.yaml"} <= set(tree)
        await h.rt.stop()

    run(main())


def test_a_mismatch_fails_the_step_and_the_coder_is_told_what_differs(tmp_path, monkeypatch):
    monkeypatch.setattr(contract_node, "open_client", serve(make_app(items={"items": [{"id": "one", "name": "one"}]})))

    async def main():
        h = Harness(tmp_path, responses=[planner("[fake:contract]")])
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        step = contract_step(rec)
        assert step.status == "failed" and "The app differs from the API contract" in step.summary
        got = result(h, n, step)
        assert got["status"] == "fail" and got["details"]["mismatches"][0].startswith("GET /fake/items: the 200 response does not match")
        coders = spy.prompts("coder")
        assert len(coders) >= 2 and "GET /fake/items: the 200 response does not match" in coders[1]
        await h.rt.stop()

    run(main())


def test_a_planned_contract_that_is_not_committed_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(contract_node, "open_client", serve(make_app()))

    async def main():
        h = Harness(tmp_path, responses=[
            planner("[fake:contract]"),
            {"match": {"role": "coder"}, "text": "Done.", "edits": [{"path": "src/a.py", "content": "a\n"}]},
        ])
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        step = contract_step(h.record(n))
        assert step.status == "failed" and step.summary == "The plan has an API contract that is not committed"
        assert result(h, n, step)["details"]["missing"] == [f"docs/api/{n}-fake-items/openapi.yaml"]
        await h.rt.stop()

    run(main())


def test_no_contract_skips_the_step_with_a_note(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[planner("")])
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        step = contract_step(rec)
        assert step.status == "skipped" and step.summary == "Skipped: this ticket has no API contract"
        await h.rt.stop()

    run(main())


def test_an_app_that_cannot_be_started_skips_the_step(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[planner("[fake:contract]")])  # no `contract:` block in the repo's config
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        step = contract_step(rec)
        assert step.status == "skipped" and "the app cannot be started (no run instructions" in step.summary
        await h.rt.stop()

    run(main())


def test_a_breaking_contract_makes_the_plan_high_risk_with_a_decision_that_lists_the_callers(tmp_path, monkeypatch):
    monkeypatch.setattr(contract_node, "open_client", serve(make_app()))
    inv = api_inventory.scan(SERVER)
    monkeypatch.setattr(api_inventory, "build_inventory", lambda root, sha="", cache_root=None: inv)
    monkeypatch.setattr(contract_diff, "find_callers", lambda root, target, skip=None: ["web/src/lib/api/repos.ts"])

    async def main():
        h = Harness(tmp_path, responses=[planner("[fake:contract-breaking]")])
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        n = h.issue("Change the API in server/src/mifal/api")
        await h.rt.start()
        await h.run_to_idle(timeout=20)
        rec = h.record(n)
        brief = spy.prompts("planner")[0]  # the Planner sees the current API, its conventions and the rule
        assert "## Current API and conventions" in brief and "`GET /api/repos`" in brief and "Errors: JSON" in brief
        assert "set `contracts` to one fragment per format" in brief
        pstep = next(s for s in rec.steps if s.role == "planner")
        assert pstep.risk is not None and pstep.risk.level == "high" and rec.risk.level == "high"
        saved = json.loads((h.paths.step_dir(str(n), 1, pstep.id) / "decisions.json").read_text())
        breaking = [d for d in saved if d["title"].startswith("Breaking API change:")]
        assert len(breaking) == 1 and breaking[0]["risk"] == "high" and breaking[0]["reversible"] is False
        assert "DELETE /api/repos/{repo} is removed" in breaking[0]["choice"] and breaking[0]["reason"] == "Callers in the repo: web/src/lib/api/repos.ts"
        await h.rt.stop()

    run(main())


def test_a_re_plan_without_contracts_keeps_the_earlier_ones(tmp_path):
    from mifal.runtime.executor import RunExecutor

    kept = [ContractFragment.model_validate(f) for f in fake_contracts("[fake:contract]")]
    ex = RunExecutor.__new__(RunExecutor)
    earlier = type("P", (), {"contracts": kept})()
    ex._latest_plan = lambda: earlier  # type: ignore[method-assign]
    from mifal.schemas import PlannerOutput, Risk

    plan = PlannerOutput(risk=Risk(level="low", note=""))
    assert ex._keep_earlier_contracts(plan).contracts == kept
    own = plan.model_copy(update={"contracts": kept[:1]})
    assert ex._keep_earlier_contracts(own) is own


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_open_client_starts_a_real_process_waits_for_it_and_stops_it(tmp_path):
    (tmp_path / "index.html").write_text("ok")
    pidfile = tmp_path / "app.pid"
    cfg = {
        "command": f"echo $$ > {pidfile}; exec {sys.executable} -m http.server $APP_PORT --bind 127.0.0.1",
        "port_env": "APP_PORT",
        "ready_path": "/index.html",
    }

    async def main():
        async with contract_node.open_client(cfg, tmp_path) as client:
            assert (await client.get("/index.html")).text == "ok"
        # the process group is gone (checked by pid, not by port: another test may reuse the port)
        pid = int(pidfile.read_text())
        with pytest.raises(ProcessLookupError):
            os.killpg(pid, 0)

    run(main())


def test_open_client_says_why_the_app_cannot_be_started(tmp_path):
    async def attempt(cfg):
        with pytest.raises(contract_node.AppNotStarted) as err:
            async with contract_node.open_client(cfg, tmp_path):
                pass
        return str(err.value)

    async def main():
        assert "no run instructions" in await attempt(None)
        assert "no run instructions" in await attempt({"command": "  "})
        assert "exited with code 3 before it was ready" in await attempt({"command": f"{sys.executable} -c 'raise SystemExit(3)'"})

    run(main())


def test_open_client_gives_up_at_the_deadline_without_real_waiting(tmp_path, monkeypatch):
    ticks = iter(range(0, 1000, 20))
    monkeypatch.setattr(contract_node, "_clock", lambda: next(ticks))
    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)
        await asyncio.sleep(0)

    monkeypatch.setattr(contract_node, "_sleep", fake_sleep)
    cfg = {"command": f"{sys.executable} -c 'import time; time.sleep(60)'", "ready_timeout_s": 50}

    async def main():
        with pytest.raises(contract_node.AppNotStarted, match="did not answer on / within 50s"):
            async with contract_node.open_client(cfg, tmp_path):
                pass

    run(main())
    assert slept
