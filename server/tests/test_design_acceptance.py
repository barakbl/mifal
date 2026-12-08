"""Design acceptance (#533): a design umbrella closes only after its flows were walked and its screens compared.

The app, the browser walk, the shots and the vision reviewer are module hooks: no Chromium, server or Claude here."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_umbrellas import checklist_umbrella, comments, make

from mifal import design_acceptance as da
from mifal.design_flows import flow_title, write_flows
from mifal.design_shots import TINY_PNG, write_index
from mifal.runtime import design_state as ds
from mifal.runtime.status_comment import UMBRELLA_ACCEPTANCE_MARKER, UMBRELLA_SUMMARY_MARKER
from mifal.schemas import Flow

OPTION, VERSION = "a", "v1"


def flow(fid: str, src: str, label: str, dst: str, kind: str = "navigate") -> Flow:
    return Flow.model_validate({
        "id": fid, "from": {"screen": src, "element": {"label": label}}, "to": {"screen": dst}, "kind": kind,
    })


#: the #499 flows (a literal copy: the test does not read the repo's own files)
FLOWS_499 = [
    flow("f1", "Triage list", "Queue all", "Triage list", "queue"),
    flow("f2", "Triage list", "Queue selected", "Triage list", "queue"),
    flow("f3", "Triage list", "row", "Ticket detail"),
    flow("f4", "Ticket detail", "Back", "Triage list", "back"),
]


def make_design(h, umbrella: int, flows: list[Flow], ticket: str = "900") -> Path:
    """What Finish leaves: `finish.json` (with the option and version), the flow map and the design's shots."""
    design = h.rt.paths.design_dir(ticket, 1)
    design.mkdir(parents=True)
    ds.write_json(design / "finish.json", {"umbrella": umbrella, "option": OPTION, "version": VERSION})
    write_flows(design, OPTION, VERSION, {"flows": [f.model_dump(by_alias=True) for f in flows]})
    shots = []
    base = ds.shots_dir(design, OPTION, VERSION)
    for viewport in ds.SHOT_VIEWPORTS:
        for theme in ds.SHOT_THEMES:
            (base / f"{viewport}-{theme}").mkdir(parents=True, exist_ok=True)
            for screen, file in (("Triage list", "triage-list--default.png"), ("Ticket detail", "ticket-detail--default.png")):
                (base / f"{viewport}-{theme}" / file).write_bytes(TINY_PNG)
                shots.append({"screen": screen, "state": "", "viewport": viewport, "theme": theme, "file": file, "reached": True})
    write_index(design, OPTION, VERSION, {"status": "ok", "error": "", "shots": shots})
    return design


class FakeApp:
    """Hooks for the app: `missing` flow ids do nothing, `findings` is what the vision reviewer says."""

    def __init__(self, monkeypatch, missing=(), findings=()):
        self.missing, self.findings = set(missing), list(findings)
        self.walks = 0
        self.gate: asyncio.Event | None = None
        self.unavailable: str | None = None
        monkeypatch.setattr(da, "APP_RUNNER", self.runner)
        monkeypatch.setattr(da, "APP_WALKER", self.walker)
        monkeypatch.setattr(da, "APP_SHOOTER", self.shooter)
        monkeypatch.setattr(da, "VISION_REVIEWER", self.reviewer)

    @asynccontextmanager
    async def runner(self, rt):
        if self.unavailable:
            raise da.AcceptanceUnavailable(self.unavailable)
        yield "http://app.test"

    async def walker(self, base, flows):
        self.walks += 1
        if self.gate is not None:
            await self.gate.wait()
        return [
            {"id": f.id, "title": flow_title(f), "ok": f.id not in self.missing,
             "why": "" if f.id not in self.missing else "the screen Ticket detail was not reached after the click"}
            for f in flows
        ]

    async def shooter(self, base, wanted, out):
        for s in wanted:
            folder = out / f"{s['viewport']}-{s['theme']}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / s["file"]).write_bytes(TINY_PNG)
        return [dict(s) for s in wanted]

    async def reviewer(self, rt, pairs, broken):
        assert pairs and all(p.app.is_file() and p.design.is_file() for p in pairs)
        return list(self.findings)


def fix_tickets(h) -> list[int]:
    with h.gh._mutate() as s:
        return [i.number for i in s.issues if i.title.startswith("Fix design acceptance")]


async def finish_last_child(h, u: int, children: list[int]) -> None:
    for n in children:
        h.gh.close_issue(n)
    await h.rt.sync_now()


async def settle(h) -> None:
    """The acceptance job ends, then one more sync pass acts on its result."""
    await da.wait_idle(h.rt)
    await h.rt.sync_now()


def acceptance_state(h, ticket: str = "900") -> dict:
    return ds.read_json(h.rt.paths.design_dir(ticket, 1) / da.ACCEPTANCE_JSON, {})


def test_the_last_child_starts_the_acceptance_and_does_not_close(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = checklist_umbrella(h, [a, b])
        make_design(h, u, FLOWS_499)
        app = FakeApp(monkeypatch)
        app.gate = asyncio.Event()
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a, b])
        assert da.is_running(h.rt, u) and acceptance_state(h)["status"] == da.RUNNING
        assert h.gh.get_issue(u).state == "open" and comments(h, u) == []
        await h.rt.sync_now()  # a second pass does not start a second job
        app.gate.set()
        await da.wait_idle(h.rt)
        assert app.walks == 1
        await h.rt.stop()

    asyncio.run(main())


def test_an_umbrella_without_a_design_closes_as_before(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        app = FakeApp(monkeypatch)
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a])
        assert h.gh.get_issue(u).state == "closed" and app.walks == 0
        assert not any(UMBRELLA_ACCEPTANCE_MARKER in c for c in comments(h, u))
        await h.rt.stop()

    asyncio.run(main())


def test_a_missing_transition_makes_one_fix_ticket_and_the_umbrella_stays_open(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = checklist_umbrella(h, [a, b])
        make_design(h, u, FLOWS_499)
        FakeApp(monkeypatch, missing={"f3", "f1", "f2"})
        await h.rt.start()
        await h.rt.sync_now()
        with h.gh._mutate() as s:  # the umbrella is on the default board
            next(i for i in s.issues if i.number == u).labels.append("mifal:wf:default")
        await h.rt.sync_now()
        await finish_last_child(h, u, [a, b])
        await settle(h)
        await h.rt.sync_now()
        state = acceptance_state(h)
        assert state["status"] == da.FAIL
        broken = [r["title"] for r in state["flows"] if not r["ok"]]
        assert broken == ["Triage list · Queue all → Triage list (queue)", "Triage list · Queue selected → Triage list (queue)",
                          "Triage list · row → Ticket detail"]
        assert len(fix_tickets(h)) == 1
        fix = h.gh.get_issue(fix_tickets(h)[0])
        assert all(t in fix.body for t in broken) and "Back" not in fix.body
        assert "mifal:wf:default" in fix.labels
        assert fix.number in [s.number for s in h.gh.list_sub_issues(u)]
        assert h.gh.get_issue(u).state == "open" and not comments(h, u)
        for _ in range(2):  # more passes: no second ticket, no new run
            await settle(h)
        assert len(fix_tickets(h)) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_all_flows_reached_closes_with_the_comment(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a, b = h.issue("a", labels=()), h.issue("b", labels=())
        u = checklist_umbrella(h, [a, b])
        make_design(h, u, FLOWS_499)
        FakeApp(monkeypatch, findings=[
            {"severity": "should_fix", "screen": "Triage list", "state": "", "text": "spacing is tighter"},
            {"severity": "nice_to_have", "screen": "Ticket detail", "state": "", "text": "icon weight"},
        ])
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a, b])
        await settle(h)
        await h.rt.sync_now()
        assert acceptance_state(h)["status"] == da.PASS
        issue = h.gh.get_issue(u)
        assert issue.state == "closed" and issue.state_reason == "completed"
        texts = comments(h, u)
        accept = [c for c in texts if UMBRELLA_ACCEPTANCE_MARKER in c]
        assert len(accept) == 1 and "4 of 4 flows" in accept[0] and "screenshots" in accept[0]
        assert "should_fix" in accept[0] and any(UMBRELLA_SUMMARY_MARKER in c for c in texts)
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocking_visual_finding_fails_even_when_every_flow_is_reached(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        make_design(h, u, FLOWS_499)
        FakeApp(monkeypatch, findings=[{"severity": "blocking", "screen": "Ticket detail", "state": "", "text": "the Close button is missing"}])
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a])
        await settle(h)
        state = acceptance_state(h)
        assert state["status"] == da.FAIL and all(r["ok"] for r in state["flows"])
        body = h.gh.get_issue(fix_tickets(h)[0]).body
        assert "the Close button is missing" in body and "ticket-detail--default.png" in body and "design:" in body
        assert h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_when_the_fix_ticket_closes_the_check_runs_again_and_the_umbrella_closes(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        make_design(h, u, FLOWS_499)
        app = FakeApp(monkeypatch, missing={"f3"})
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a])
        await settle(h)
        await h.rt.sync_now()
        fix = fix_tickets(h)[0]
        assert app.walks == 1 and h.gh.get_issue(u).state == "open"
        app.missing = set()  # the fix merged
        app.gate = asyncio.Event()
        h.gh.close_issue(fix)
        await h.rt.sync_now()
        assert da.is_running(h.rt, u) and h.gh.get_issue(u).state == "open"
        app.gate.set()
        await settle(h)
        assert app.walks == 2 and acceptance_state(h)["status"] == da.PASS
        assert h.gh.get_issue(u).state == "closed"
        assert len(fix_tickets(h)) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_accept_as_is_closes_with_the_reason(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        make_design(h, u, FLOWS_499)
        FakeApp(monkeypatch, missing={"f3"})
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a])
        await settle(h)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"
        assert da.accept_as_is(h.rt, u, "the wizard is out of scope") is True
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        assert any("Accepted as is" in c and "the wizard is out of scope" in c for c in comments(h, u))
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("why", ["no app to check", "Chromium is not installed"])
def test_an_unavailable_check_is_an_error_and_the_umbrella_stays_open(tmp_path, monkeypatch, why):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        make_design(h, u, FLOWS_499)
        app = FakeApp(monkeypatch)
        app.unavailable = why
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a])
        await settle(h)
        await settle(h)
        state = acceptance_state(h)
        assert state["status"] == da.ERROR and why in state["error"]
        assert h.gh.get_issue(u).state == "open" and app.walks == 0
        assert not fix_tickets(h)
        app.unavailable = None  # the owner fixed the setup and retries
        assert await da.retry(h.rt, u)
        await settle(h)
        assert h.gh.get_issue(u).state == "closed"
        await h.rt.stop()

    asyncio.run(main())


def test_a_check_that_takes_too_long_is_an_error(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        a = h.issue("a", labels=())
        u = checklist_umbrella(h, [a])
        make_design(h, u, FLOWS_499)
        app = FakeApp(monkeypatch)
        app.gate = asyncio.Event()  # never set
        monkeypatch.setattr(da, "ACCEPT_TIMEOUT_S", 0.05)
        await h.rt.start()
        await h.rt.sync_now()
        await finish_last_child(h, u, [a])
        await da.wait_idle(h.rt)
        state = acceptance_state(h)
        assert state["status"] == da.ERROR and "took longer" in state["error"]
        assert h.gh.get_issue(u).state == "open"
        await h.rt.stop()

    asyncio.run(main())


def test_the_default_app_runner_needs_a_config(tmp_path, monkeypatch):
    async def main():
        h = make(tmp_path)
        with pytest.raises(da.AcceptanceUnavailable, match="design-acceptance.yaml"):
            async with da._default_runner(h.rt):
                pass

    asyncio.run(main())


def test_the_routes_need_a_reason_and_a_design_umbrella(live):  # noqa: F811
    runtime = ctx_of(live).runtime
    assert live.post(f"{R}/umbrellas/7/acceptance/accept", json={"reason": "ok"}).status_code == 404
    design = runtime.paths.design_dir("901", 1)
    design.mkdir(parents=True)
    ds.write_json(design / "finish.json", {"umbrella": 7, "option": OPTION, "version": VERSION})
    write_flows(design, OPTION, VERSION, {"flows": [f.model_dump(by_alias=True) for f in FLOWS_499]})
    assert live.post(f"{R}/umbrellas/7/acceptance/accept", json={"reason": "  "}).status_code == 422
    assert live.post(f"{R}/umbrellas/7/acceptance/accept", json={}).status_code == 422
    assert live.get(f"{R}/umbrellas/7/acceptance").json()["status"] == "none"
    done = live.post(f"{R}/umbrellas/7/acceptance/accept", json={"reason": "out of scope"})
    assert done.status_code == 200 and done.json()["status"] == "accepted"
    assert done.json()["accepted_reason"] == "out of scope"
