"""An agent stopped from outside (#1490): the step continues once by itself, the second time the run fails as `killed_outside`.

The fake agent answers `killed_by: 15` for a process that a signal ended (the real runner reads it from the SDK's exit code,
`test_runner_sdk.py`). Nothing here sends a signal to a real process."""

from __future__ import annotations

import asyncio
from pathlib import Path

from engine_stubs import Harness, sh, slow

from mifal.runtime import killed_outside as ko
from mifal.runtime import leftovers
from mifal.runtime.executor import KILLED_RESUME_PROMPT
from mifal.runtime.leftovers import Proc
from mifal.runtime.ports import AgentResult


def run(coro):
    return asyncio.run(coro)


def runtime_root(h: Harness) -> Path:
    return h.paths.root


def coder_calls(h: Harness) -> list[tuple[str, str | None]]:
    """(prompt, the session it resumed) of every call the Coder got."""
    return [
        (prompt, resumed) for (node, prompt, _), (resumed, _) in zip(h.agents.prompts_seen, h.agents.limits_seen) if node == "Coder"
    ]


FIRST_DIES = {"match": {"node": "Coder", "resumed": False}, "killed_by": 15, "edits": [{"path": "WORK_IN_PROGRESS.md", "content": "half\n"}]}
EVERY_TIME = {"match": {"node": "Coder"}, "killed_by": 15, "edits": [{"path": "WORK_IN_PROGRESS.md", "content": "half\n"}]}


def test_a_step_stopped_from_outside_continues_once_with_its_session_and_its_uncommitted_work(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[FIRST_DIES])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        calls = coder_calls(h)
        assert [resumed for _, resumed in calls] == [None, "fake-session"]  # the second call continues the first one's session
        assert calls[1][0] == KILLED_RESUME_PROMPT and "git status" in calls[1][0]
        # the uncommitted file of the first call is still in the worktree, and in the commit the step made
        listing = sh("git", "ls-tree", "--name-only", f"mifal/issue-{n}", cwd=h.bare)
        assert "WORK_IN_PROGRESS.md" in listing
        # one event says so; the death is kept with its signal
        events = [e for e in h.events(n) if "stopped from outside" in e["message"]]
        assert len(events) == 1 and "SIGTERM" in events[0]["message"] and events[0]["type"] == "warning"
        deaths = ko.load(runtime_root(h))
        assert [(d.ticket, d.step, d.signal, d.continued) for d in deaths] == [(str(n), "04-coder", 15, True)]
        coder = next(s for s in rec.steps if s.node_name == "Coder")
        assert coder.status == "succeeded" and coder.cost_usd > 0.01  # both calls are paid and counted
        await h.rt.stop()

    run(main())


def test_the_second_time_the_run_fails_as_killed_outside(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[EVERY_TIME])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "killed_outside", rec.error
        coder = next(s for s in rec.steps if s.node_name == "Coder")
        assert coder.status == "failed" and coder.error.reason == "killed_outside"
        assert len(coder_calls(h)) == 2  # once more, not more
        deaths = ko.load(runtime_root(h))
        assert [d.continued for d in deaths] == [True, False]
        assert any("stopped from outside again" in e["message"] for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_without_a_session_the_step_starts_again_with_its_whole_brief(tmp_path):
    class DiesWithoutSession:
        """The first call of the Coder ends by a signal before the session had an id."""

        def __init__(self, inner):
            self.inner, self.died = inner, False

        async def run(self, req, on_trace):
            if req.node_name == "Coder" and not self.died:
                self.died = True
                self.inner.prompts_seen.append((req.node_name, req.prompt, req.prompt_shared))
                self.inner.limits_seen.append((req.resume_session, None))
                return AgentResult(status="error", error="Command failed (exit code: 143)", killed_by=15)
            return await self.inner.run(req, on_trace)

    async def main():
        h = Harness(tmp_path)
        h.ports.agents = DiesWithoutSession(h.agents)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        (first, r1), (second, r2) = coder_calls(h)
        assert r1 is None and r2 is None and second == first  # the same brief, no session to continue
        await h.rt.stop()

    run(main())


def test_an_agent_that_mifal_itself_stopped_is_not_killed_outside(tmp_path):
    class MifalStopsIt:
        """Before the agent's process ends, mifal stops the step's leftovers (as at the end of a run)."""

        def __init__(self, inner, h):
            self.inner, self.h = inner, h

        async def run(self, req, on_trace):
            if req.node_name == "Coder":
                proc = Proc(4_000_099, 1, f"{req.ticket}/1", "04-coder", str(self.h.project.root), 0.0, 5, "claude")
                leftovers.stop([proc], 0.0, alive=lambda pid: False, send=lambda pid, sig: True)
            return await self.inner.run(req, on_trace)

    async def main():
        h = Harness(tmp_path, responses=[EVERY_TIME])
        h.ports.agents = MifalStopsIt(h.agents, h)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "step_error"  # as before: it is the step's failure
        assert len(coder_calls(h)) == 1 and ko.load(runtime_root(h)) == []
        await h.rt.stop()

    run(main())


def test_a_cancel_is_not_killed_outside(tmp_path):
    async def main():
        from engine_stubs import wait_for

        h = Harness(tmp_path, responses=[slow("Coder", 5, killed_by=15)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(lambda: coder_calls(h))  # the Coder's agent is running
        summary = await h.rt.cancel_issue(n)
        assert summary.status == "cancelled" and summary.error.reason == "cancelled"
        assert ko.load(runtime_root(h)) == [] and len(coder_calls(h)) == 1
        await h.rt.stop()

    run(main())


def test_an_error_that_no_signal_caused_stays_a_step_error(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "Coder"}, "error": "boom"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "step_error"
        assert len(coder_calls(h)) == 1 and ko.load(runtime_root(h)) == []
        await h.rt.stop()

    run(main())


# ---- the command that probably did it ------------------------------------------------------------------


class Tool:
    def __init__(self, kind, tool_use_id, tool="Bash", command="", text=""):
        self.kind, self.tool_use_id, self.tool, self.input, self.text = kind, tool_use_id, tool, {"command": command}, text


def log() -> tuple[ko.CommandLog, list[float]]:
    now = [1000.0]
    return ko.CommandLog(clock=lambda: now[0]), now


def test_the_command_is_the_newest_kill_of_another_step_in_the_last_minute() -> None:
    commands, now = log()
    commands.note("1471", 1, "04-coder", "coder", Tool("tool_use", "a", command='pkill -f "playwright test"'))
    commands.note("1479", 1, "04-coder", "coder", Tool("tool_use", "b", command="npx playwright test"))
    commands.note("1479", 1, "04-coder", "coder", Tool("tool_use", "c", command="kill 123"))  # the victim's own, same step
    assert commands.suspect("1479", 1, "04-coder") == ('pkill -f "playwright test"', "Coder of #1471")
    now[0] += 61
    assert commands.suspect("1479", 1, "04-coder") == ("", "")  # older than a minute


def test_a_command_the_guard_refused_is_not_blamed() -> None:
    commands, _ = log()
    commands.note("1471", 1, "04-coder", "coder", Tool("tool_use", "a", command="pkill -f x"))
    commands.note("1471", 1, "04-coder", "coder", Tool("tool_result", "a", text="An agent may stop only what it started. `pkill` ..."))
    assert commands.suspect("1479", 1, "04-coder") == ("", "")
    commands.note("1471", 1, "04-coder", "coder", Tool("tool_use", "b", command="killall node"))
    commands.note("1471", 1, "04-coder", "coder", Tool("tool_result", "b", text="done"))  # it ran
    assert commands.suspect("1479", 1, "04-coder")[0] == "killall node"


def test_a_long_command_is_cut_and_redacted() -> None:
    commands, now = log()
    commands.note("1", 1, "s", "coder", Tool("tool_use", "a", command="pkill -f " + "x" * 500 + " SECRET"))
    text, _ = commands.suspect("2", 1, "s", redact=lambda t: t.replace("SECRET", "***"))
    assert len(text) <= ko.CUT_COMMAND and text.endswith("…")
    now[0] += 1
    commands.note("1", 1, "s", "coder", Tool("tool_use", "b", command="pkill -f SECRET"))
    assert commands.suspect("2", 1, "s", redact=lambda t: t.replace("SECRET", "***"))[0] == "pkill -f ***"


# ---- one card for deaths that belong together -------------------------------------------------------------


def death(at: float, ticket: str, *, repo: str = "alpha", agent: int | None = None, continued: bool = True, command: str = "",
          by: str = "", seq: int = 1) -> ko.Death:
    return ko.Death(at=at, repo=repo, ticket=ticket, seq=seq, step="04-coder", agent=agent, signal=15, continued=continued,
                    role="coder", command=command, by=by)


def test_four_agents_within_ten_seconds_are_one_incident_that_names_the_command() -> None:
    now = 10_000.0
    cmd = 'pkill -f "playwright test"'
    deaths = [death(now + i, t, command=cmd if i else "", by="Coder of #1471" if i else "") for i, t in enumerate(["1479", "1481", "1485", "1486"])]
    found = ko.incidents(deaths, now + 60)
    assert len(found) == 1 and len(found[0].agents()) == 4
    text = ko.summary(found[0])
    assert "#1479, #1481, #1485 and #1486" in text and cmd in text and "Coder of #1471" in text
    assert text.endswith("They continue by themselves.")
    assert ko.title(found[0]) == "4 agents were stopped from outside"


def test_deaths_are_grouped_across_two_repos() -> None:
    now = 10_000.0
    found = ko.incidents([death(now, "7", repo="alpha"), death(now + 3, "9", repo="beta"), death(now + 4, "8", repo="beta")], now + 5)
    assert len(found) == 1 and {d.repo for d in found[0].deaths} == {"alpha", "beta"}


def test_one_agent_alone_deaths_far_apart_and_old_incidents_make_no_card() -> None:
    now = 10_000.0
    assert ko.incidents([death(now, "1")], now) == []
    assert ko.incidents([death(now, "1"), death(now, "1")], now) == []  # one agent twice is a run_failed, not a group
    assert ko.incidents([death(now, "1"), death(now + 11, "2")], now + 20) == []  # 11 s apart: two separate stops
    assert ko.incidents([death(now, "1"), death(now + 2, "2")], now + 7 * 3600) == []  # shown for 6 hours


def test_a_newer_incident_that_holds_all_the_agents_hides_the_older_one() -> None:
    now = 10_000.0
    older = [death(now, "1"), death(now + 1, "2")]
    newer = [death(now + 600, "1"), death(now + 601, "2"), death(now + 602, "3")]
    found = ko.incidents([*older, *newer], now + 700)
    assert len(found) == 1 and found[0].at == now + 600


def test_a_run_that_failed_twice_inside_a_group_says_so_and_loses_its_own_card() -> None:
    now = 10_000.0
    deaths = [death(now, "1", continued=False, seq=2), death(now + 1, "2")]
    inc = ko.incidents(deaths, now + 5)[0]
    assert "stopped twice: retry it." in ko.summary(inc) and "(run 2)" in ko.summary(inc)
    assert "mifal found no command" in ko.summary(inc)
    assert ko.grouped_runs(deaths, now + 5) == {("alpha", "1", 2)}


def test_the_deaths_of_a_repo_keep_the_last_hundred(tmp_path: Path) -> None:
    for i in range(ko.KEEP + 5):
        ko.record(tmp_path, death(float(i), str(i)))
    kept = ko.load(tmp_path)
    assert len(kept) == ko.KEEP and kept[0].ticket == "5" and kept[-1].ticket == str(ko.KEEP + 4)


def test_a_broken_file_is_skipped_not_raised(tmp_path: Path) -> None:
    (tmp_path / ko.FILE).write_text("{not json")
    assert ko.load(tmp_path) == []
    ko.record(tmp_path, death(1.0, "1"))
    assert len(ko.load(tmp_path)) == 1
