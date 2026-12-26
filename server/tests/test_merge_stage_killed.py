"""The merge stage's Coder (#1490): its programs carry a step mark, its brief has the stop rule, and a process that a signal
ended (not mifal) continues once with its session; the second time the stage fails as an error that says so, not as a
conflict that would send the ticket back to the Coder. Real git, fake GitHub, a stand-in for the agent."""

from __future__ import annotations

from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures)
    board_card, fake, merge, merge_manager, merge_on, seed, state_of, wait_for_stages,
)
from test_merge_stage import Resolver, conflicting_pr, git, set_resolver, stage, stage_env  # noqa: F401  (fixture)

from mifal.merge_stage import MERGE_CODER_STEP
from mifal.runtime import killed_outside
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import AgentResult

RESOLVED = "# demo\nfrom main\nfrom the branch\n"


class Dying(Resolver):
    """A Coder whose first `deaths` calls end by SIGTERM that nobody at mifal sent."""

    def __init__(self, deaths: int, content: str | None = RESOLVED, session: str | None = "sess-1") -> None:
        super().__init__(content)
        self.deaths, self.session = deaths, session

    async def run(self, req, on_trace) -> AgentResult:
        if req.role != "coder":
            return AgentResult(status="error", error="not a merge request")
        self.requests.append(req)
        if len(self.requests) <= self.deaths:
            (req.cwd / "WORK_IN_PROGRESS.md").write_text("half\n")  # uncommitted work that must survive
            return AgentResult(status="error", error="Command failed (exit code: 143)", killed_by=15, session_id=self.session, cost_usd=0.01)
        assert (req.cwd / "WORK_IN_PROGRESS.md").exists()
        (req.cwd / "README.md").write_text(self.content or "")
        git(req.cwd, "add", "README.md")
        return AgentResult(status="ok", text="resolved", cost_usd=0.01, session_id=self.session)


def deaths(live) -> list[killed_outside.Death]:
    return killed_outside.load(RuntimePaths(ctx_of(live).project).root)


def test_the_stages_coder_carries_the_step_mark_and_the_stop_rule(live, stage_env):
    conflicting_pr(live, 311)
    resolver = Resolver(RESOLVED)
    set_resolver(live, resolver)

    assert merge(live, 311) == {311: "merged"}

    req = resolver.requests[0]
    assert req.env["MIFAL_RUN"] == f"311/{stage(live, 311)['run_seq']}"
    assert req.env["MIFAL_STEP"] == MERGE_CODER_STEP and req.env["MIFAL_ROOT"] == str(ctx_of(live).project.root)
    assert "agent stop" in req.system_prompt and "never by searching for a name" in req.system_prompt


def test_a_coder_stopped_from_outside_once_continues_in_its_session_with_its_work(live, stage_env):
    pr = conflicting_pr(live, 312)
    resolver = Dying(deaths=1)
    set_resolver(live, resolver)

    assert merge(live, 312) == {312: "merged"}

    assert state_of(live, pr) == "merged"
    first, second = resolver.requests
    assert first.resume_session is None and second.resume_session == "sess-1"
    assert killed_outside.RESUME_PROMPT in second.prompt and "git status" in second.prompt
    mine = [d for d in deaths(live) if d.ticket == "312"]
    assert [(d.step, d.signal, d.continued, d.role) for d in mine] == [(MERGE_CODER_STEP, 15, True, "coder")]


def test_a_coder_without_a_session_starts_again_with_the_whole_brief(live, stage_env):
    conflicting_pr(live, 313)
    resolver = Dying(deaths=1, session=None)
    set_resolver(live, resolver)

    assert merge(live, 313) == {313: "merged"}

    first, second = resolver.requests
    assert second.resume_session is None and second.prompt == first.prompt


def test_stopped_twice_fails_the_stage_as_an_error_and_does_not_blame_the_ticket(live, stage_env):
    ran, _, pushes = stage_env
    pr = conflicting_pr(live, 314)
    resolver = Dying(deaths=5)
    set_resolver(live, resolver)

    assert merge(live, 314) == {314: "merge_failed"}

    assert len(resolver.requests) == 2  # once more, not a third time
    rec = stage(live, 314)
    assert rec["status"] == "failed" and rec["category"] == "error" and not rec.get("fix")
    assert "stopped from outside twice" in rec["detail"]
    assert state_of(live, pr) == "open" and pushes == [] and ran == []
    assert [d.continued for d in deaths(live) if d.ticket == "314"] == [True, False]
