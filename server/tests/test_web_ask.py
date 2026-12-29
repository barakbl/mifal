"""#713: agents ask for a web host. The hook holds the call; the owner answers Allow / Always / Deny; no answer parks the run."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import yaml
from engine_stubs import Harness

from mifal.runtime import web_access as wa, web_requests as wr
from mifal.runtime.agent_sdk import build_options, make_pre_tool_use_hook
from mifal.runtime.ports import AgentRequest, AgentResult
from mifal.runtime.web_requests import WebBroker
from mifal.schemas import AnswerReviewRequest, RunRecord, WebChoice


def _record() -> RunRecord:
    return RunRecord(ticket="1", seq=1, kind="issue", status="running", created_at="2026-12-13T10:00:00+00:00")


def _broker(rec: RunRecord, tmp: Path, web: wa.WebAccess | None = None) -> WebBroker:
    return WebBroker(
        lambda: rec, lambda: None, lambda *a, **k: None, web or wa.WebAccess(), role="coder", step_id="01-coder",
        node_id="n1", node_name="Coder", config_path=tmp / "config.yaml",
    )


def _hook(tmp: Path, broker: WebBroker) -> Any:
    step_dir = tmp / "step"
    step_dir.mkdir(exist_ok=True)
    return make_pre_tool_use_hook(tmp, curl_dir=step_dir, web=broker.base, asker=broker)


def _decision(out: dict[str, Any]) -> str:
    return out["hookSpecificOutput"]["permissionDecision"]


def _reason(out: dict[str, Any]) -> str:
    return out["hookSpecificOutput"]["permissionDecisionReason"]


async def _until(pred: Any) -> None:
    for _ in range(500):  # event-loop turns, never a sleep on the clock
        if pred():
            return
        await asyncio.sleep(0)
    raise AssertionError("never happened")


async def _no_wait(aw: Any, timeout: float) -> Any:
    """The fake clock: the hold ran out at once."""
    aw.cancel()
    raise TimeoutError


CURL = {"command": "curl -s https://example.org/x", "description": "  check how the page marks\nthe price "}


# ---- the hold -------------------------------------------------------------------------------------

def test_a_held_call_goes_on_when_allowed_for_this_run(tmp_path: Path) -> None:
    async def main() -> None:
        rec = _record()
        broker = _broker(rec, tmp_path)
        call = asyncio.create_task(_hook(tmp_path, broker)({"tool_name": "Bash", "tool_input": CURL}, "t", {}))
        await _until(lambda: wr.open_requests(rec))
        [q] = wr.open_requests(rec)
        assert (q.host, q.url, q.role, q.step_id, q.source) == ("example.org", "https://example.org/x", "coder", "01-coder", "hook")
        assert q.reason == "check how the page marks the price"  # one line, the agent's words
        assert not call.done()  # held
        broker.answer([WebChoice(host="example.org", choice="run")], "1")
        out = await call
        assert _decision(out) == "allow" and "--max-filesize" in out["hookSpecificOutput"]["updatedInput"]["command"]
        assert rec.web_hosts == ["example.org"] and q.status == "allowed_run" and rec.web_held_ms["01-coder"] >= 0
        broker.close()

    asyncio.run(main())


def test_a_denied_host_is_refused_and_not_asked_again(tmp_path: Path) -> None:
    async def main() -> None:
        rec = _record()
        broker = _broker(rec, tmp_path)
        hook = _hook(tmp_path, broker)
        call = asyncio.create_task(hook({"tool_name": "WebFetch", "tool_input": {"url": "https://example.org/p", "prompt": "Read the price. Then more."}}, "t", {}))
        await _until(lambda: wr.open_requests(rec))
        assert wr.open_requests(rec)[0].reason == "Read the price."
        broker.answer([WebChoice(host="example.org", choice="deny")], "1")
        out = await call
        assert _decision(out) == "deny" and _reason(out).startswith("the owner denied example.org")
        again = await hook({"tool_name": "Bash", "tool_input": CURL}, "t", {})  # not asked a second time
        assert _decision(again) == "deny" and "the owner denied example.org" in _reason(again)
        assert len(rec.web_requests) == 1 and rec.web_denied == ["example.org"]
        assert wa.read_refusals(tmp_path / "step") == []  # a denial does not fail the run
        broker.close()

    asyncio.run(main())


def test_no_answer_in_time_refuses_the_call_and_parks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wr, "hold_wait", _no_wait)

    async def main() -> None:
        rec = _record()
        broker = _broker(rec, tmp_path)
        hook = _hook(tmp_path, broker)
        out = await hook({"tool_name": "Bash", "tool_input": CURL}, "t", {})
        assert _decision(out) == "deny"
        assert "waiting for the owner to allow example.org; the step will resume" in _reason(out)
        assert [q.host for q in broker.pending()] == ["example.org"]
        # a second host while parked is noted at once, with no new hold
        other = await hook({"tool_name": "Bash", "tool_input": {"command": "curl https://other.org/a"}}, "t", {})
        assert "waiting for the owner to allow other.org" in _reason(other)
        assert sorted(q.host for q in broker.pending()) == ["example.org", "other.org"]
        assert wa.read_refusals(tmp_path / "step") == []
        broker.close()

    asyncio.run(main())


def test_always_allow_writes_the_config_and_the_next_run_does_not_ask(tmp_path: Path) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text("runtime:\n  max_concurrent: 2\n")
    rec = _record()
    wr.add_request(rec, "www.hot.net.il", url="https://www.hot.net.il/p")
    with pytest.raises(wr.WebAnswerError):  # a pattern must be *. plus a suffix of the host
        wr.apply_choices(rec, [WebChoice(host="www.hot.net.il", choice="always", pattern="*.other.org")], config_path=cfg, ticket="9")
    with pytest.raises(wr.WebAnswerError):
        wr.apply_choices(rec, [WebChoice(host="nope.org", choice="run")], config_path=cfg, ticket="9")
    wr.apply_choices(rec, [WebChoice(host="www.hot.net.il", choice="always", pattern="*.hot.net.il")], config_path=cfg, ticket="9")
    block = yaml.safe_load(cfg.read_text())["web_access"]
    assert block["domains"] == ["*.hot.net.il"] and block["added"][0]["ticket"] == "9" and block["added"][0]["host"] == "*.hot.net.il"
    assert "max_concurrent: 2" in cfg.read_text()
    assert wa.parse_web_access(block).host_allowed("shop.hot.net.il")  # the next run does not ask
    assert rec.web_hosts == ["*.hot.net.il"] and rec.web_requests[0].status == "allowed_always"


def test_builtin_docs_need_no_request_and_become_one_when_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wr, "hold_wait", _no_wait)
    call = {"command": "curl -s https://pypi.org/simple/x"}

    async def main(web: wa.WebAccess) -> tuple[str, RunRecord]:
        rec = _record()
        broker = _broker(rec, tmp_path, web)
        out = await _hook(tmp_path, broker)({"tool_name": "Bash", "tool_input": call}, "t", {})
        broker.close()
        return _decision(out), rec

    decision, rec = asyncio.run(main(wa.WebAccess()))
    assert decision == "allow" and rec.web_requests == []
    decision, rec = asyncio.run(main(wa.WebAccess(builtin=False)))
    assert decision == "deny" and [q.host for q in rec.web_requests] == ["pypi.org"]


def test_ask_off_is_the_old_refusal(tmp_path: Path) -> None:
    async def main() -> None:
        rec = _record()
        broker = _broker(rec, tmp_path, wa.WebAccess(ask=False))
        out = await _hook(tmp_path, broker)({"tool_name": "Bash", "tool_input": CURL}, "t", {})
        assert _decision(out) == "deny" and "is not in web_access.domains" in _reason(out)
        assert rec.web_requests == [] and wa.read_refusals(tmp_path / "step") == ["example.org"]
        broker.close()

    asyncio.run(main())


def test_websearch_is_a_tool_for_planner_coder_and_researcher_without_a_request() -> None:
    from mifal.runtime import roles

    for role in ("planner", "coder"):
        assert "WebSearch" in roles.tools_for(role, None, web=wa.WebAccess())  # type: ignore[arg-type]
        assert "WebSearch" not in roles.denied_tools_for(role, web=wa.WebAccess())  # type: ignore[arg-type]
    assert "WebSearch" in roles.research_tools(False)


# ---- the researcher -------------------------------------------------------------------------------

def test_the_researcher_reads_any_host_but_only_with_get(tmp_path: Path) -> None:
    step_dir = tmp_path / "step"
    step_dir.mkdir()
    web = wa.WebAccess().for_role("researcher")
    hook = make_pre_tool_use_hook(tmp_path, curl_dir=step_dir, web=web)  # no asker: never asked

    async def call(tool: str, **inp: Any) -> dict[str, Any]:
        return await hook({"tool_name": tool, "tool_input": inp}, "t", {})

    ok = asyncio.run(call("Bash", command="curl -s https://never-listed.example/x"))
    assert _decision(ok) == "allow" and "--max-filesize" in ok["hookSpecificOutput"]["updatedInput"]["command"]
    assert asyncio.run(call("WebFetch", url="https://never-listed.example/y")) == {}
    for bad in ("curl -X POST https://never-listed.example/x", "curl -d a=b https://never-listed.example/x",
                "curl -H 'Cookie: a=b' https://never-listed.example/x", "curl -o /tmp/x https://never-listed.example/x"):
        assert _decision(asyncio.run(call("Bash", command=bad))) == "deny", bad
    assert wa.read_refusals(step_dir) == []


# ---- the SDK options ------------------------------------------------------------------------------

def test_the_hook_timeout_covers_the_hold_and_the_session_resumes(tmp_path: Path) -> None:
    web = wa.WebAccess(hold_minutes=7)
    broker = _broker(_record(), tmp_path, web)

    def req(**kw: Any) -> AgentRequest:
        return AgentRequest(
            step_dir=tmp_path, cwd=tmp_path, role="coder", agent_file=None, node_name="Coder", system_prompt="", prompt="",
            model="m", tools=[], max_turns=1, timeout_s=1, max_budget_usd=None, **kw,
        )

    opts = build_options(req(web=web, web_asker=broker, resume_session="sess-1"))
    assert opts.hooks["PreToolUse"][0].timeout >= web.hold_minutes * 60 and opts.resume == "sess-1"
    assert build_options(req(web=wa.WebAccess(ask=False))).hooks["PreToolUse"][0].timeout is None


# ---- the run: park, answer, resume ----------------------------------------------------------------

def _run_with_hold(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, plan: str | None = None, resume_error: bool = False) -> tuple[Harness, int, list[Any]]:
    monkeypatch.setattr(wr, "hold_wait", _no_wait)
    seen: list[Any] = []
    out: dict[str, Any] = {}

    async def main() -> None:
        h = Harness(tmp_path)
        inner = h.agents

        class Spy:
            async def run(self, req: Any, on_trace: Any) -> AgentResult:
                seen.append(req)
                if req.role == "coder":
                    if req.resume_session and resume_error:
                        return AgentResult(status="error", error="no such session", num_turns=0)
                    hook = make_pre_tool_use_hook(req.cwd, req.read_dirs, None, req.step_dir, req.web, req.web_asker)
                    got = await hook({"tool_name": "Bash", "tool_input": CURL}, "t", {})
                    req_dec = _decision(got)
                    out.setdefault("decisions", []).append(req_dec)
                return await inner.run(req, on_trace)

        h.ports.agents = Spy()  # type: ignore[assignment]
        await h.rt.start()
        out["h"], out["n"] = h, h.issue()
        await h.run_to_idle()
        out["rec1"] = h.record(out["n"])
        out["steps1"] = [(s.node_name, s.status, s.review.kind if s.review else None) for s in out["rec1"].steps]
        await h.rt.answer_web_access(out["n"], [WebChoice(host="example.org", choice="run")])
        await h.run_to_idle()
        out["rec2"] = h.record(out["n"])
        await h.rt.stop()

    asyncio.run(main())
    return out["h"], out["n"], [out, seen]  # type: ignore[return-value]


def test_a_step_that_gets_no_answer_parks_the_run_and_resumes_its_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, (out, seen) = _run_with_hold(tmp_path, monkeypatch)
    rec1, rec2 = out["rec1"], out["rec2"]
    assert rec1.status == "waiting" and rec1.error is None
    parked = [s for s in rec1.steps if s.status == "waiting"]
    assert [s.node_name for s in parked] == ["Web access"] and parked[0].review.kind == "web_access"
    assert [q.host for q in parked[0].review.web_hosts] == ["example.org"] and rec1.web_sessions
    coder = next(s for s in rec1.steps if s.role == "coder")
    assert coder.status == "interrupted" and "example.org" in coder.summary
    assert all(s.role != "reviewer" for s in rec1.steps)  # the run did not go on to the reviewers
    # the answer resumed the same session and the same curl now goes through
    coders = [r for r in seen if r.role == "coder"]
    assert coders[0].resume_session is None and coders[1].resume_session == "fake-session"
    assert out["decisions"] == ["deny", "allow"]
    assert rec2.web_hosts == ["example.org"] and rec2.status != "waiting"
    assert any(s.role == "reviewer" for s in rec2.steps)  # the run went on


def test_a_session_that_cannot_resume_runs_the_step_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, (out, seen) = _run_with_hold(tmp_path, monkeypatch, resume_error=True)
    coders = [r for r in seen if r.role == "coder"]
    assert coders[1].resume_session == "fake-session" and coders[2].resume_session is None
    assert "Allowed for this run: example.org" in coders[2].prompt  # the fresh run is told what was answered
    assert out["rec2"].status != "failed" and any(s.role == "reviewer" for s in out["rec2"].steps)


def test_an_answer_for_a_host_nobody_asked_about_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wr, "hold_wait", _no_wait)

    async def main() -> None:
        h = Harness(tmp_path)
        inner = h.agents

        class Spy:
            async def run(self, req: Any, on_trace: Any) -> AgentResult:
                if req.role == "coder":
                    hook = make_pre_tool_use_hook(req.cwd, req.read_dirs, None, req.step_dir, req.web, req.web_asker)
                    await hook({"tool_name": "Bash", "tool_input": CURL}, "t", {})
                return await inner.run(req, on_trace)

        h.ports.agents = Spy()  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        with pytest.raises(ValueError, match="No open request"):
            await h.rt.answer_web_access(n, [WebChoice(host="other.org", choice="run")])
        with pytest.raises(ValueError, match="Pattern"):
            await h.rt.answer_web_access(n, [WebChoice(host="example.org", choice="always", pattern="*.other.org")])
        await h.rt.answer_web_access(n, [WebChoice(host="example.org", choice="deny")])  # denied: the step runs again, not failed
        await h.run_to_idle()
        rec = h.record(n)
        await h.rt.stop()
        assert rec.web_denied == ["example.org"] and rec.status != "failed"

    asyncio.run(main())


def test_the_executor_notes_plan_hosts_as_open_requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal.runtime import never_ask
    from mifal.runtime.executor import RunExecutor

    monkeypatch.setattr(never_ask, "applies", lambda *a, **k: False)  # not an autonomous umbrella

    rec = _record()
    ex = RunExecutor.__new__(RunExecutor)
    ex.record = rec  # type: ignore[attr-defined]
    events: list[Any] = []
    ex._event = lambda *a, **k: events.append(a)  # type: ignore[method-assign]
    ex._save = lambda *a, **k: None  # type: ignore[method-assign]
    ex._web_access = lambda role: wa.WebAccess()  # type: ignore[method-assign]
    ex._autonomous_cache = None  # type: ignore[attr-defined]
    ex.env = type("E", (), {"engine": None})()  # type: ignore[attr-defined]

    class Step:
        id, node_id, node_name = "01-planner", "p", "Planner"

    ex._note_plan_hosts(Step(), "## Web access needed\n- example.org: look\n- pypi.org: open already\n")  # type: ignore[arg-type]
    ex._note_plan_hosts(Step(), "## Web access needed\n- example.org: look\n")  # type: ignore[arg-type]
    assert [(q.host, q.source, q.reason) for q in rec.web_requests] == [("example.org", "plan", "look")]
    assert len(events) == 1  # said once
    rec.web_denied.append("example.org")
    rec.web_requests.clear()
    ex._note_plan_hosts(Step(), "## Web access needed\n- example.org: look\n")  # type: ignore[arg-type]
    assert rec.web_requests == []  # a denied host is not asked about again


def test_answering_a_review_with_choices_applies_them(tmp_path: Path) -> None:
    req = AnswerReviewRequest(web_choices=[WebChoice(host="example.org", choice="run")])
    assert req.web_choices[0].choice == "run" and AnswerReviewRequest().web_choices == []


# ---- settings -------------------------------------------------------------------------------------

def test_settings_card_writes_the_new_keys_and_drops_the_block_at_defaults(project: Any) -> None:
    from mifal.schemas import RepoSettings, WebAccessSettings
    from mifal.settings import load_repo_settings, repo_settings_view, save_repo_settings

    web = WebAccessSettings(domains=["a.org"], ask=False, hold_minutes=5, builtin=False)
    save_repo_settings(project, RepoSettings(web_access=web))
    block = yaml.safe_load(project.config_path.read_text())["web_access"]
    assert block == {"domains": ["a.org"], "ask": False, "hold_minutes": 5, "builtin": False}
    assert load_repo_settings(project).web_access == web
    assert repo_settings_view(project).overrides.web_access.hold_minutes == 5
    # the hosts added by approvals keep their provenance across a save of the card
    wa.add_always(project.config_path, "b.org", "713", "2026-12-13T10:00:00+00:00")
    view = repo_settings_view(project).overrides.web_access
    assert [(a.host, a.ticket) for a in view.added] == [("b.org", "713")] and "b.org" in view.domains
    save_repo_settings(project, RepoSettings(web_access=view.model_copy(update={"ask": True})))
    kept = yaml.safe_load(project.config_path.read_text())["web_access"]
    assert kept["added"][0]["host"] == "b.org" and "ask" not in kept
    save_repo_settings(project, RepoSettings(web_access=WebAccessSettings(builtin=True)))  # all defaults: no block
    assert "web_access" not in yaml.safe_load(project.config_path.read_text())


def test_a_held_call_is_not_idle_time() -> None:
    from datetime import datetime, timedelta, timezone

    rec = _record()
    rec.web_held_ms["01-coder"] = 120_000
    q = wr.add_request(rec, "example.org", step_id="01-coder")
    q.created_at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    assert 5 * 60_000 + 120_000 <= wr.held_ms(rec, "01-coder") < 5 * 60_000 + 130_000
    assert wr.held_ms(rec, "02-other") == 0


def test_a_hold_left_open_by_a_stopped_server_is_dropped_but_a_parked_one_is_kept() -> None:
    from mifal.runtime.executor import RunExecutor
    from mifal.schemas import StepRecord, StepReview

    rec = _record()
    wr.add_request(rec, "example.org", step_id="01-coder")
    wr.add_request(rec, "plan.org", source="plan")
    ex = RunExecutor.__new__(RunExecutor)
    ex.record = rec  # type: ignore[attr-defined]
    ex._event = lambda *a, **k: None  # type: ignore[method-assign]
    ex._drop_stale_web_holds()
    assert [q.host for q in rec.web_requests] == ["plan.org"]  # the plan's request still waits for an answer
    wr.add_request(rec, "again.org", step_id="01-coder")
    rec.steps.append(StepRecord(
        id="02-web-access", index=2, node_id="n", node_type="review", node_name="Web access", status="waiting",
        review=StepReview(kind="web_access"),
    ))
    ex._drop_stale_web_holds()
    assert sorted(q.host for q in rec.web_requests) == ["again.org", "plan.org"]
