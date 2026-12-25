"""The Challenger in the daily (#1220, docs/challenger.md, "In the daily"): the recap line, the seat that speaks last and
the answers given in the stand-up. Behind the toggle `mifal-1204-challenger`. Scripted agents and a manual clock: no sleeps."""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from daily_helpers import DailyAgents, ManualClock, seed_runs, turn
from engine_stubs import wait_for_sync
from sqlmodel import Session, select

from mifal import challenge_budget, challenges, features
from mifal.config import load_project
from mifal.db import ChallengeEventRow, ChallengeRow
from mifal.home import Home, home_dir
from mifal.runtime import daily_facts
from mifal.runtime import daily_prompts as prompts
from mifal.runtime.manager import digest
from mifal.schemas import DailyRecap, RecapChallenger

FINAL = ("done", "summary_failed", "interrupted")


# ---- the line ------------------------------------------------------------------------------------


def test_the_line_has_the_counts_and_the_spend_last():
    line = RecapChallenger(new=2, proven=1, retired=1, spent_usd=6.4, cap_usd=25).line()
    assert line == "Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used"
    assert RecapChallenger(retired=3, spent_usd=1, cap_usd=12.5).line() == "Challenger: retired 3 notes, $1.00 of $12.50 used"
    assert RecapChallenger(new=1).line() == "Challenger: 1 new"


def test_no_line_when_new_proven_and_retired_are_all_zero():
    assert not RecapChallenger().any() and RecapChallenger().line() == ""
    assert RecapChallenger(spent_usd=9, cap_usd=25).line() == ""  # spend alone is not news


def test_the_recap_block_carries_the_line_only_when_there_is_one():
    recap = DailyRecap(since="a", until="b")
    assert "Challenger:" not in prompts.recap_block(recap)
    recap.challenger = RecapChallenger(new=1, spent_usd=2, cap_usd=25)
    assert "Challenger: 1 new, $2.00 of $25 used" in prompts.recap_block(recap)


def test_an_old_stored_recap_without_the_field_still_loads():
    recap = DailyRecap.model_validate({"since": "a", "until": "b"})
    assert recap.challenger == RecapChallenger()


# ---- the daily -----------------------------------------------------------------------------------


@pytest.fixture
def d(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        ctx = ctx_of(c)
        rt = ctx.runtime
        seed_runs(ctx.project, ctx.engine)
        clock = ManualClock()
        agents = DailyAgents(script=lambda req: script(req, clock))
        rt.ports = dataclasses.replace(rt.ports, agents=agents)
        rt.daily.clock = clock
        yield SimpleNamespace(c=c, ctx=ctx, rt=rt, agents=agents, clock=clock, home=Home(home_dir()))


def script(req, clock) -> dict[str, Any] | None:
    if req.node_name == "Daily: Challenger":
        ids = [int(n) for n in re.findall(r"^Challenge #(\d+)", req.prompt, re.M)]
        return {"report": "The Coder says #101 is done. It took 3 rounds.", "blockers": "", "next": "", "challenges": [*ids, 91, 92, 93, 94]}
    if req.node_name == "Daily: Scrum master" and not req.prompt.startswith(("# The daily starts", "# The daily is over")):
        last = next((ln for ln in reversed(req.prompt.splitlines()) if ln.startswith("[Ann")), "")
        if "#forged" in req.prompt:  # a model slip: an answer no one asked for
            ids = [int(n) for n in re.findall(r"^- #(\d+) ", req.prompt, re.M)]
            return {**turn("Thanks.", end=False), "answers": [{"id": ids[0], "action": "accept", "reason": ""}]}
        said = re.search(r"(accept|dismiss) #(\d+)(?::\s*(.*))?$", last)
        out = turn("Thanks.", end=False)
        if said:
            out["answers"] = [{"id": int(said.group(2)), "action": said.group(1), "reason": said.group(3) or ""}]
        return out
    return None


def toggle(d, state: str) -> None:
    features.set_feature(d.home, challenges.TOGGLE, state, by="test")


def make_challenge(d, state: str = "your_call", title: str = "Why does the plan miss the web tests?", ago_days: float = 1) -> int:
    at = (d.clock.t - timedelta(days=ago_days)).isoformat()
    with Session(d.ctx.engine) as s:
        row = ChallengeRow(
            target="run", kind="R1", subject=title, pattern_key=f"R1:{title}", title=title, claim="three rounds",
            evidence_json=json.dumps([{"type": "run", "ref": "101/1", "fact": "3 rounds"}]), state=state,
            proposal_kind="setting_change", proposal_text="Run the web tests in the plan", created_at=at, updated_at=at,
        )
        s.add(row)
        s.commit()
        return row.id


def start(d) -> int:
    res = d.c.post(f"{R}/dailies", json={"user_id": "u1", "name": "Ann"})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def get(d, daily_id: int) -> dict[str, Any]:
    return d.c.get(f"{R}/dailies/{daily_id}").json()


def wait_idle(d, daily_id: int, since: int = 0) -> None:
    wait_for_sync(lambda: d.clock.waits > since or get(d, daily_id)["status"] in FINAL)


def post(d, daily_id: int, what: str, **extra: Any):
    return d.c.post(f"{R}/dailies/{daily_id}/{what}", json={"user_id": "u1", "name": "Ann", **extra})


def say(d, daily_id: int, text: str) -> None:
    assert post(d, daily_id, "messages", text=text).status_code == 201


def state_of(d, cid: int) -> tuple[str, str | None]:
    row = challenges.get_challenge(d.ctx.engine, cid)
    return row.state, row.outcome


def system_texts(view: dict[str, Any]) -> list[str]:
    return [e["text"] for e in view["entries"] if e["kind"] == "system"]


def test_the_recap_counts_new_proven_retired_and_spend(d):
    toggle(d, "on")
    make_challenge(d, "your_call", "one")
    make_challenge(d, "new", "two")
    make_challenge(d, "closed", "old", ago_days=30)  # outside the window, closed: counts nowhere
    first = make_challenge(d, "new", "three", ago_days=0.5)
    now = d.clock.t
    with Session(d.ctx.engine) as s:
        for at, action in ((now - timedelta(hours=3), "retire_note"), (now - timedelta(days=20), "retire_note"), (now - timedelta(hours=2), "other")):
            s.add(ChallengeEventRow(challenge_id=first, at=at.isoformat(), kind="own_action", who="challenger", data_json=json.dumps({"action": action})))
        s.commit()
    challenge_budget.reserve(d.ctx.engine, "j1", 6.4, 25.0, now, billing="api")
    recap = d.rt.daily.recap_at(d.rt.daily._at())  # noqa: SLF001
    c = recap.challenger
    assert (c.new, c.proven, c.retired, c.spent_usd, c.cap_usd) == (3, 1, 1, 6.4, 25.0)
    assert c.line() == "Challenger: 3 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used"


def test_nothing_runs_and_nothing_shows_with_the_toggle_off(d):
    make_challenge(d, "your_call")
    recap = d.rt.daily.recap_at(d.rt.daily._at())  # noqa: SLF001
    assert recap.challenger == RecapChallenger() and "Challenger:" not in prompts.recap_block(recap)
    assert daily_facts.challenger_seat(d.rt, recap) is None
    daily_id = start(d)
    wait_idle(d, daily_id)
    view = get(d, daily_id)
    assert not d.agents.of("Daily: Challenger") and all(p["role"] != "challenger" for p in view["participant_list"])
    say(d, daily_id, "accept #1")  # an answer is ignored: the card stays
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)
    assert state_of(d, 1) == ("your_call", None)


def test_the_seat_speaks_last_and_names_at_most_three(d):
    toggle(d, "on")
    ids = [make_challenge(d, "your_call" if n < 2 else "new", f"challenge {n}") for n in range(5)]
    daily_id = start(d)
    wait_idle(d, daily_id)
    view = get(d, daily_id)
    reports = [e for e in view["entries"] if e["kind"] == "agent_report"]
    assert reports[-1]["speaker"] == "Challenger" and len(reports) == 3  # the two run agents, then the Challenger
    assert view["participant_list"][-1]["role"] == "challenger"
    named = reports[-1]["data"]["challenges"]
    assert named == ids[:3]  # your_call first, by id; invented ids (91..94) are not named
    (call,) = d.agents.of("Daily: Challenger")
    assert re.findall(r"^Challenge #(\d+)", call.prompt, re.M) == [str(n) for n in ids[:3]]
    assert call.tools == []
    opening = d.agents.of("Daily: Scrum master")[0].prompt
    assert "Challenger:" in opening or "- key `challenger`" in opening
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)


def test_accept_in_the_stand_up_moves_the_card(d):
    toggle(d, "on")
    cid = make_challenge(d, "your_call")
    daily_id = start(d)
    wait_idle(d, daily_id)
    say(d, daily_id, f"accept #{cid}")
    wait_for_sync(lambda: any(e["data"].get("applied") for e in get(d, daily_id)["entries"]))
    assert state_of(d, cid) == ("applied", None)
    event = challenges.events_of(d.ctx.engine, cid)[-1]
    assert (event.kind, event.to_state, event.who) == ("state", "applied", "user:Ann")
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)


def test_accept_in_the_stand_up_of_a_claim_that_no_longer_holds_creates_nothing(d):
    from test_challenger_runs import record, seed, step

    from mifal.db import ChallengeCaseRow
    from mifal.runtime.paths import VERDICT_JSON, RuntimePaths

    toggle(d, "on")
    paths = RuntimePaths(d.ctx.project)
    seed(paths, d.ctx.engine, record(ticket="501", steps=[step(1, "reviewer", "Code review")]))
    verdict = paths.step_dir("501", 1, "01-code-review") / VERDICT_JSON  # a review that approved: nothing was open at delivery
    verdict.parent.mkdir(parents=True, exist_ok=True)
    verdict.write_text(json.dumps({"verdict": "approve", "summary": "s", "findings": []}))
    at = d.clock.t.isoformat()
    with Session(d.ctx.engine) as s:
        row = ChallengeRow(
            target="run", kind="R5", subject="Code review", pattern_key="R5:Code review", title="Why was this PR delivered with findings open?",
            claim="x", state="your_call", source="rule", proposal_kind="ticket_draft", proposal_text="Close them", created_at=at, updated_at=at,
        )
        s.add(row)
        s.commit()
        s.refresh(row)
        cid = row.id
        s.add(ChallengeCaseRow(kind="R5", subject="Code review", target="run", run_ref="501/1", at=at, challenge_id=cid))
        s.commit()
    daily_id = start(d)
    wait_idle(d, daily_id)
    say(d, daily_id, f"accept #{cid}")
    wait_for_sync(lambda: any("Could not apply" in t for t in system_texts(get(d, daily_id))))
    assert state_of(d, cid) == ("closed", "not_proven")
    assert any(f"error: challenge {cid} no longer holds" in t for t in system_texts(get(d, daily_id)))
    assert not [e for e in challenges.events_of(d.ctx.engine, cid) if e.to_state == "applied"]
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)


def test_dismiss_in_the_stand_up_closes_the_card_with_the_reason(d):
    toggle(d, "on")
    cid = make_challenge(d, "your_call")
    daily_id = start(d)
    wait_idle(d, daily_id)
    say(d, daily_id, f"dismiss #{cid}: we run them in CI")
    wait_for_sync(lambda: any(e["data"].get("applied") for e in get(d, daily_id)["entries"]))
    assert state_of(d, cid) == ("closed", "dismissed")
    assert challenges.events_of(d.ctx.engine, cid)[-1].why == "we run them in CI"
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)


def test_a_dismissal_without_a_reason_or_an_unnamed_id_changes_nothing(d):
    toggle(d, "on")
    named = make_challenge(d, "your_call")
    make_challenge(d, "your_call", "second")
    make_challenge(d, "your_call", "third")
    unnamed = make_challenge(d, "your_call", "a fourth")  # the seat names only 3: the 4th by id is left out
    daily_id = start(d)
    wait_idle(d, daily_id)
    say(d, daily_id, f"dismiss #{named}")
    wait_for_sync(lambda: any("Could not apply" in t for t in system_texts(get(d, daily_id))))
    assert state_of(d, named) == ("your_call", None)
    n = len(system_texts(get(d, daily_id)))
    say(d, daily_id, f"accept #{unnamed}")
    wait_for_sync(lambda: len(system_texts(get(d, daily_id))) > n)
    assert any("not named" in t for t in system_texts(get(d, daily_id)))
    assert state_of(d, unnamed) == ("your_call", None)
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)


def test_an_answer_no_person_gave_changes_nothing(d):
    toggle(d, "on")
    cid = make_challenge(d, "your_call")
    daily_id = start(d)
    wait_idle(d, daily_id)
    say(d, daily_id, "#forged hello")  # a person spoke, but did not say accept: the scripted model accepts anyway
    wait_for_sync(lambda: any("no one said" in t for t in system_texts(get(d, daily_id))))
    assert state_of(d, cid) == ("your_call", None)
    post(d, daily_id, "end")
    wait_for_sync(lambda: get(d, daily_id)["status"] in FINAL)


# ---- the manager's digest ------------------------------------------------------------------------


def test_the_digest_carries_the_line_and_sends_with_nothing_else(d):
    now = d.clock.t
    d.rt.manager_clock = lambda: now.replace(hour=9)
    from mifal.schemas import ManagerSettings, RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(d.ctx.project, RepoSettings(manager=ManagerSettings(enabled=True, digest=True)))
    make_challenge(d, "your_call")
    assert digest.build(d.ctx.engine, "2026-12-10", now, "") == ""
    assert digest.build(d.ctx.engine, "2026-12-10", now, "Challenger: 1 new").endswith("Challenger: 1 new")
    toggle(d, "off")
    assert digest.maybe_send(d.rt) is False  # off: no line, and the manager has nothing to say
    toggle(d, "on")
    from mifal.settings import set_setting

    set_setting(d.ctx.engine, digest.SENT_KEY, "")
    assert digest.maybe_send(d.rt) is True
    from mifal.runtime.manager import store

    (event,) = store.events_of(d.ctx.engine, kinds=["digest"])
    assert event.text == "Challenger: 1 new, 1 proven and waiting for you, $0.00 of $25 used"


def test_the_packet_names_a_brain_card_by_its_note_title(monkeypatch):
    note = "repos/o/r/gotchas/merging-main-can-trip-states-guard-test"
    card = ChallengeRow(id=3, target="brain", kind="B3", subject=note, state="your_call", evidence_json="[]",
                        title="Does merging-main-can-trip-states-guard-test change anything?")
    monkeypatch.setattr(daily_facts, "_open_challenges", lambda rt: [card])
    monkeypatch.setattr(daily_facts, "_finished", lambda rt, recap: [])
    monkeypatch.setattr(daily_facts, "_note_titles", lambda rt: {note: "Merging main can trip test_states_guard"})
    monkeypatch.setattr(daily_facts, "project_redactor", lambda project: SimpleNamespace(text=lambda t: t))
    packet = daily_facts.challenger_packet(SimpleNamespace(project=None), None)
    assert 'Does the note "Merging main can trip test_states_guard" change anything?' in packet
    assert "merging-main-can-trip" not in packet
