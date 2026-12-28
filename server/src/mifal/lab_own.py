"""The Lab's second runner: a "bring your own" test (#1465, docs/lab.md "Your own test").

The user brings two commands, the cases and a score script; the Lab brings the fairness. For each case both commands run once
in the Lab's box (no network, no login, `lab_box`), each from the same fresh copy of the repo at one commit, in a random order
that is stored. The score script gets the output folder of ONE side of ONE case and prints one number. It runs in a second,
fresh box that holds the same copy of the repo and the output folder under a neutral name (`/work/out`), never the commands,
so it cannot tell which side it scores. The verdict is `lab_verdict`'s, as for every Trial. No model is called: the money is 0.

A case is stored as the "ticket" `1..N` of the experiment list (with its name as a fact of the entry), so the record, the
looks, the left-out entries and the result rows of the Planner's Trial work unchanged. One side of one case is one job; two
boxes are made for it. A failed command, a command that runs out of time, output the box did not hand over whole, a score
script that fails and a score that is not exactly one number make the side an error: it is tried once more, then the case is
left out with the reason, and when more than 1 in 5 cases is left out the Trial stops.

Nothing here runs on the host except `docker`. The text of the commands and of the script is read from the locked plan of the
experiment, never from a file."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import secrets
import shlex
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from . import lab, lab_blocks, lab_box, lab_budget, lab_copy, lab_files, lab_trial, lab_verdict
from .config import Project
from .db import LabExperimentRow, LabJobRow
from .lab_runner import JobContext, JobResult, JobSpec, LabNotReady, LabStop
from .runtime.redact import project_redactor

log = logging.getLogger(__name__)

STEP = lab.OWN_STEP
TRIES = lab_trial.TRIES
SCORE_LIMIT_S = 60  # the score script's own time
TAIL = 4000  # characters of stdout and stderr kept in a job result
SHOWN = 100  # characters of a bad score that an error quotes
CHECK_CASE = "check"  # the name of the extra case of `lab check` for "repeat N times"
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
LIMIT_NOTE = (
    "This test says only what the score script counts, on these cases. It does not say that the same holds for other cases, "
    "another machine, or anything the script does not look at."
)
SCORE_PATH, SCORE_OUT, SCORE_ERR = "/work/score", "/tmp/score.out", "/tmp/score.err"

#: the checks that are running now (the repos' roots): the Lab's loop gives way to them (`runtime/lab_loop.py`)
_checking: set[str] = set()


def checking() -> bool:
    return bool(_checking)


def claim(project: Project) -> bool:
    """Take the one check slot, with no await in between: False when a check (of any repo) already holds it."""
    if _checking:
        return False
    _checking.add(str(project.root))
    return True


def release(project: Project) -> None:
    _checking.discard(str(project.root))


class OwnError(Exception):
    """A side that went wrong in a way the test can recover from by trying again: its text is the reason shown."""


def _bad(what: str, next_: str) -> lab.LabError:
    return lab.refusal(422, what, next_)


# -- the plan ------------------------------------------------------------------------------------------------------


def own_of(row: LabExperimentRow) -> dict[str, Any]:
    own = lab.plan_of(row).get("own")
    if not isinstance(own, dict):
        raise _bad("the experiment has no own test", "write own: {cases, score, unit, better} (mifal lab new --template own)")
    return own


def commands_of(row: LabExperimentRow) -> dict[str, str]:
    change = lab.plan_of(row).get("change")
    if not isinstance(change, dict) or change.get("field") != lab.OWN_FIELD:
        raise _bad(f"a bring-your-own test changes {lab.OWN_FIELD}", f"write change: {{field: {lab.OWN_FIELD}, a: <command>, b: <command>}}")
    return {"a": str(change["a"]), "b": str(change["b"])}


def case_names(own: dict[str, Any]) -> list[str]:
    """The cases the Trial uses, in the order written: the names given without the ones `lab check` tried, or `1..N`."""
    cases = own["cases"]
    if isinstance(cases, dict):
        return [str(i) for i in range(1, int(cases["repeat"]) + 1)]
    return [c for c in cases if c not in (own.get("checked") or [])]


def measure_of(row: LabExperimentRow) -> lab_blocks.Measure:
    """The main measure: the score, in the unit and the direction the plan names. A stored plan that lost its `own` reads as a
    plain higher-is-better score; a read path never raises."""
    own = lab.plan_of(row).get("own") or {}
    unit = own.get("unit") if isinstance(own.get("unit"), str) and own.get("unit") else "score"
    better = own.get("better") if own.get("better") in lab_blocks.DIRECTIONS else "higher"
    return lab_blocks.Measure(
        "score", STEP, "Score", "The number the score script printed for each side of each case.", unit, better, LIMIT_NOTE,
        lambda r: float(r["score"]),
    )


# -- one side of one case ------------------------------------------------------------------------------------------


def command_script(command: str, case: str) -> str:
    """The text the box runs for a command: in the copy of the repo, with `CASE` and `OUT` set, stdout and stderr in files (not
    pipes, so a child left in the background cannot keep the call waiting), the time of the command in `seconds.txt`, and the
    command's own exit code as the exit code."""
    return (
        "cd /work/repo || exit 97\n"
        f"export CASE={shlex.quote(case)} OUT=/work/out\n"
        "start=$(date +%s.%N)\n"
        f"bash -c {shlex.quote(command)} >\"$OUT/stdout.txt\" 2>\"$OUT/stderr.txt\" </dev/null\n"
        "code=$?\n"
        "end=$(date +%s.%N)\n"
        "awk -v s=\"$start\" -v e=\"$end\" 'BEGIN { printf \"%.3f\\n\", e - s }' >\"$OUT/seconds.txt\"\n"
        "exit $code\n"
    )


def score_script(case: str) -> str:
    """The text the box runs for the score script: the same for both sides, nothing in it names one."""
    return (
        "cd /work/repo || exit 97\n"
        f"export CASE={shlex.quote(case)} OUT=/work/out\n"
        f"{SCORE_PATH} \"$OUT\" >{SCORE_OUT} 2>{SCORE_ERR} </dev/null\n"
    )


def parse_score(text: str) -> float:
    """The number the script printed: exactly one finite decimal number, surrounded by white space at most. Raises `OwnError`."""
    body = text.strip()
    if not body:
        raise OwnError("the score script printed nothing: it must print one number")
    if not NUMBER.fullmatch(body):
        shown = " ".join(body.split())[:SHOWN]
        if len(body.split()) > 1 and all(NUMBER.fullmatch(w) for w in body.split()):
            raise OwnError(f"the score script printed {len(body.split())} numbers ({shown}): it must print one")
        raise OwnError(f"the score is not one number: the script printed {shown!r}")
    value = float(body)
    if not math.isfinite(value):
        raise OwnError(f"the score is not a finite number: {body[:SHOWN]}")
    return value


def _tail(text: str) -> str:
    return text if len(text) <= TAIL else "[... cut ...]\n" + text[-TAIL:]


def _text(files: dict[str, str], name: str) -> str:
    return files.get(name, "")


async def _run_command(project: Project, experiment: int, tar: Path, command: str, case: str, limit_s: int, say: Any) -> dict[str, Any]:
    """The command in its own box. Returns what came out (a failed command included) and `error` (empty when it went well)."""
    redactor = project_redactor(project)
    async with lab_box.Box.open(str(experiment), say) as box:
        await box.put(tar)
        answer = await box.call("run", {"command": command_script(command, case), "timeout": limit_s})
        done = await box.take()
    results = await lab_copy.in_thread(lab_files.read_results, done.out, redactor)
    assert isinstance(results, lab_files.Results)
    listed, more = lab_files._helper_list(done.err, redactor)
    for item in listed:
        results.left_out.add(item["path"], item["why"])
    results.left_out.more += more
    files = dict(results.files)
    texts = {name: body.decode("utf-8", "replace") for name, body in files.items()}
    code = answer.get("exit_code")
    out: dict[str, Any] = {
        "exit_code": code if isinstance(code, int) else None, "stdout": _tail(_text(texts, "stdout.txt")),
        "stderr": _tail(_text(texts, "stderr.txt")), "files": sorted(files), "seconds": None, "error": "", "_files": results.files,
    }
    try:
        out["seconds"] = float(_text(texts, "seconds.txt").strip()) if "seconds.txt" in texts else None
    except ValueError:
        out["seconds"] = None
    if answer.get("timed_out"):
        out["error"] = f"the command ran out of time ({limit_s} s)"
    elif not answer.get("ok"):
        out["error"] = f"the command could not run: {str(answer.get('error') or 'no answer')[:200]}"
    elif code != 0:
        why = " ".join(out["stderr"].split())[-SHOWN:]
        out["error"] = f"the command exited with code {code}" + (f": {why}" if why else "")
    elif results.left_out.items or results.left_out.more or results.broken:
        first = results.left_out.items[0] if results.left_out.items else {"path": "(output)", "why": results.broken or "left out"}
        out["error"] = f"the output of the command was not taken whole: {first['path']} was left out ({first['why']})"
    return out


async def _run_score(project: Project, experiment: int, tar: Path, script: str, case: str, files: list[tuple[str, bytes]], work: Path, say: Any) -> float:
    """The score script in a second, fresh box. Raises `OwnError`."""
    out_tar = work / "score-in.tar"
    await lab_copy.in_thread(lab_files.build_out_tar, out_tar, files, ("score", script))
    async with lab_box.Box.open(str(experiment), say) as box:
        await box.put(tar)
        await box.put(out_tar)
        answer = await box.call("run", {"command": score_script(case), "timeout": SCORE_LIMIT_S})
        printed = await box.call("read", {"path": SCORE_OUT})
        said = await box.call("read", {"path": SCORE_ERR})
        await box.take()  # ends everything the script left behind
    why = " ".join(str(said.get("output") or "").split())[-SHOWN:] if said.get("ok") else ""
    if answer.get("timed_out"):
        raise OwnError(f"the score script ran out of time ({SCORE_LIMIT_S} s)")
    if not answer.get("ok"):
        raise OwnError(f"the score script could not run: {str(answer.get('error') or 'no answer')[:200]}")
    if answer.get("exit_code") != 0:
        raise OwnError(f"the score script exited with code {answer.get('exit_code')}" + (f": {why}" if why else ""))
    if not printed.get("ok"):
        raise OwnError("the score script printed nothing: it must print one number")
    return parse_score(str(printed.get("output") or ""))


async def run_side(
    project: Project, experiment: int, tar: Path, own: dict[str, Any], command: str, case: str, work: Path, say: Any = None,
) -> dict[str, Any]:
    """One side of one case: the command, then the score. Never raises for a bad command or a bad score: `error` says what went
    wrong and `score` is None. A box that cannot be made raises `BoxError`."""
    say = say or (lambda _msg: None)
    out = await _run_command(project, experiment, tar, command, case, int(own["time_limit_s"]), say)
    files = out.pop("_files")
    out["score"] = None
    if out["error"]:
        return out
    try:
        out["score"] = await _run_score(project, experiment, tar, own["score"], case, files, work, say)
    except OwnError as exc:
        out["error"] = str(exc)
    return out


def _stored(out: dict[str, Any]) -> dict[str, Any]:
    return {k: out.get(k) for k in ("score", "seconds", "exit_code", "stdout", "stderr", "files")}


# -- the runner ----------------------------------------------------------------------------------------------------


class OwnTrial:
    """The runner of `("trial", "own")`. `copy_base` holds the temporary copies (None: the system's); `seed` fixes the order of the
    sides (None: a new one for every Trial, which is stored)."""

    billing = "api"
    uses_claude = False  # no model is called: the usage limit is neither asked nor told (docs/lab.md "Your own test")

    def __init__(self, copy_base: Path | None = None, seed: int | None = None) -> None:
        self.copy_base = copy_base
        self.seed = seed

    # -- the plan ---------------------------------------------------------------------------------------------------

    def check(self, row: LabExperimentRow) -> None:
        """Can this plan be run? A 422 `LabError` says why. Called when the plan is submitted and when it is approved."""
        own = own_of(row)
        commands_of(row)
        if row.main_measure != "score":
            raise _bad(f"a bring-your-own test measures the score, not {row.main_measure!r}", "remove main_measure")
        if row.min_difference is None:
            raise _bad("a bring-your-own test needs min_difference: the smallest difference worth having", "write min_difference in the unit of the score")
        n = len(case_names(own))
        if not lab.OWN_CASES_MIN <= n <= lab.OWN_CASES_MAX:
            raise _bad(
                f"the test has {n} cases to run ({len(own.get('checked') or [])} tried by `mifal lab check` are not used); it needs "
                f"{lab.OWN_CASES_MIN} to {lab.OWN_CASES_MAX}", "add cases to own.cases, or write cases: {repeat: 20}",
            )
        bad_look = [x for x in (json.loads(row.looks_json or "null") or []) if x > n]
        if bad_look:
            raise _bad(
                f"a look comes after {bad_look[0]} cases, but the test runs {n}", "change looks to at most the number of cases, or add a case",
            )
        if not own.get("commit"):
            raise _bad("the test has no commit", "save the draft again: the current commit is written then")

    def start(self, engine: Engine, row: LabExperimentRow) -> None:
        self.check(row)

    async def ready(self, rt: Any, row: LabExperimentRow) -> str | None:
        """Why no job can start now (Docker is not there), or None. The loop pauses the experiment with code `docker`."""
        state, detail = await lab_box.status()
        if state == "ok":
            return None
        return f"Docker is not ready ({detail}). {lab_box.NEXT_START if state == 'not_running' else lab_box.NEXT_INSTALL}"

    async def prepare(self, rt: Any, row: LabExperimentRow) -> None:
        """Pick the order of the sides once, before the first job: balanced (as many cases start with A as with B), random, stored."""
        if lab.ticket_entries(row):
            return
        if row.plan_hash and lab.plan_hash(row) != row.plan_hash:
            raise LabStop("the plan in the record is not the plan that was approved, so nothing was run")
        names = case_names(own_of(row))
        seed = self.seed if self.seed is not None else secrets.randbits(31)
        firsts = ["a"] * ((len(names) + 1) // 2) + ["b"] * (len(names) // 2)
        random.Random(seed).shuffle(firsts)
        numbers = list(range(1, len(names) + 1))
        await asyncio.to_thread(
            lambda: lab.set_tickets(
                rt.engine, row.id or 0, numbers, seed=seed, extra={i: {"case": names[i - 1], "first": firsts[i - 1]} for i in numbers},
            ),
        )

    async def plan(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> list[JobSpec]:
        """The next side to run, or none: as the Planner's Trial, one job at a time, a case's first side, its second, a repeat after an
        error, then the next case. At the looks the verdict may end the Trial. Raises `LabStop`."""
        if not lab_trial._entries(row):
            raise RuntimeError("the cases of the experiment are not picked yet")
        pairs = lab_trial.pairs_of(row, jobs)
        if pairs and len(pairs) in {*(lab.plan_of(row)["looks"] or []), row.tickets or 0}:
            res = await asyncio.to_thread(self._judge, row, pairs)
            if res.stop:
                return []
        return await asyncio.to_thread(self._next_job, engine, row, jobs)

    def _next_job(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> list[JobSpec]:
        facts, tries = lab_trial._facts(jobs), lab_trial._by_side(jobs)
        for e in lab_trial._entries(row):
            if e.get("left_out"):
                continue
            t = int(e["ticket"])
            for side in lab_trial._order(e):
                got = facts.get((t, side))
                if got is not None and got.result is not None:
                    continue
                if got is not None and got.failed >= TRIES:
                    self._leave_out(engine, row, t, got)
                    return self._next_job(engine, lab.get_row(engine, row.id or 0), jobs)
                made = len(tries.get((t, side), []))
                return [JobSpec(
                    key=f"t{t}:{side}:{made + 1}", title=f"case {e.get('case', t)}, command {side.upper()}", max_usd=0.0,
                    payload={"ticket": t, "side": side, "try": made + 1},
                )]
        return []

    def _leave_out(self, engine: Engine, row: LabExperimentRow, ticket: int, side: lab_trial.Done) -> None:
        """A side failed twice: the case is out, with the reason. More than 1 in 5 out stops the Trial."""
        reason = f"command {side.side.upper()} failed twice: {side.error or 'no reason given'}"[:300]
        lab.replace_ticket(engine, row.id or 0, ticket, reason)
        out = lab_trial._tickets_left_out(lab.get_row(engine, row.id or 0))
        total = row.tickets or 0
        if len(out) > total // 5:
            raise LabStop(
                f"{len(out)} of {total} cases were left out after an error twice (more than 1 in 5), so the Trial cannot be trusted. "
                f"The last one: case {ticket}, {reason}")

    @staticmethod
    def _judge(row: LabExperimentRow, pairs: list[tuple[int, float, float]], short: bool = False) -> lab_verdict.Result:
        plan = lab.plan_of(row)
        measure = measure_of(row)
        return lab_verdict.judge(
            pairs, tickets=row.tickets or len(pairs), looks=plan["looks"] or [], min_difference=row.min_difference,
            seed=lab.ticket_seed(row) or 0, lower_is_better=measure.lower_is_better, unit=measure.unit, short=short,
        )

    # -- one side ---------------------------------------------------------------------------------------------------

    async def run(self, job: LabJobRow, ctx: JobContext) -> JobResult:
        """One side of one case. A command or score that went wrong raises `OwnError` (the job fails and is tried once more); Docker
        that is not there gives the job back (`LabNotReady`). Nothing is spent."""
        rt = ctx.rt
        payload = json.loads(job.payload_json or "{}")
        ticket, side = int(payload["ticket"]), str(payload["side"])
        row = lab.get_row(rt.engine, job.experiment_id)
        entry = next((e for e in lab_trial._entries(row) if int(e["ticket"]) == ticket), None)
        if entry is None:
            raise OwnError(f"case {ticket} is not in the list")
        own, commands = own_of(row), commands_of(row)
        try:
            async with lab_files.repo_tar(rt.project, str(own["commit"]), base=self.copy_base) as (tar, _full):
                out = await run_side(rt.project, job.experiment_id, tar, own, commands[side], str(entry.get("case", ticket)), tar.parent)
        except lab_box.BoxError as exc:
            state, _ = await lab_box.status()
            if state != "ok":
                raise LabNotReady(exc.what) from exc
            raise OwnError(f"the box failed: {exc.what}") from exc
        ctx.report_cost(0.0)
        if out["error"]:
            raise OwnError(out["error"])
        return JobResult(result=_stored(out), cost_usd=0.0, billing="api")

    async def finish(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> tuple[str, dict[str, Any]]:
        pairs = lab_trial.pairs_of(row, jobs)
        left = lab_trial._tickets_left_out(row)
        if not pairs:
            out = {"verdict": "not_proven", "reason": "no case had both sides scored", "n": 0, "limit_note": LIMIT_NOTE, "left_out": left, "rows": []}
            return "not_proven", out
        res = await asyncio.to_thread(self._judge, row, pairs)
        if len(pairs) < (row.tickets or 0) and not res.stop:  # cases were left out: the final test on those that were scored
            res = await asyncio.to_thread(self._judge, row, pairs, True)
        return res.verdict, self._result(row, jobs, pairs, res)

    def _result(
        self, row: LabExperimentRow, jobs: list[LabJobRow], pairs: list[tuple[int, float, float]], res: lab_verdict.Result,
    ) -> dict[str, Any]:
        facts = lab_trial._facts(jobs)
        names = {int(e["ticket"]): e.get("case") for e in lab_trial._entries(row)}
        rows = []
        for t, a, b in pairs:
            ra, rb = facts[(t, "a")].result or {}, facts[(t, "b")].result or {}
            rows.append({"ticket": t, "case": names.get(t), "a": a, "b": b, "difference": round(b - a, 6),
                         "a_seconds": ra.get("seconds"), "b_seconds": rb.get("seconds")})
        measure = measure_of(row)
        out = {
            "verdict": res.verdict, "reason": res.reason, "stopped_early": res.stopped_early, "n": res.n,
            "counts": {
                "n": res.n, "b_better": res.b_better, "a_better": res.a_better, "equal": res.equal,
                "text": f"better on {res.b_better}, worse on {res.a_better}, equal on {res.equal} of {res.n}",
            },
            "mean_difference": res.mean_difference, "low": res.low, "high": res.high, "p": res.p, "limit": res.limit,
            "sides": per_side(row, jobs, pairs), "left_out": lab_trial._tickets_left_out(row), "rows": rows, "self_check": row.self_check or None,
            "limit_note": LIMIT_NOTE,
        }
        if measure.lower_is_better:
            out["leans"] = res.leans
        return out


def per_side(row: LabExperimentRow, jobs: list[LabJobRow], pairs: list[tuple[int, float, float]]) -> dict[str, Any]:
    """The average score of each side over the counted cases, and the failed tries (left-out cases included)."""
    facts = lab_trial._facts(jobs)
    counted = {t for t, _a, _b in pairs}
    out: dict[str, Any] = {}
    for s in ("a", "b"):
        mine = [f for (_t, name), f in facts.items() if name == s]
        done = [f.result for f in mine if f.result is not None and f.ticket in counted]
        n = len(done) or 1
        out[s] = {
            "tickets": len(done), "mean_measure": round(sum(float(r["score"]) for r in done) / n, 6),
            "mean_seconds": round(sum(float(r.get("seconds") or 0.0) for r in done) / n, 3),
            "failed_tries": sum(f.failed for f in mine),
        }
    return out


# -- what the API shows --------------------------------------------------------------------------------------------


def ended_facts(engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> dict[str, Any]:
    """As `lab_trial.ended_facts`: one row per case once the Trial has ended (the title is the case's name), None before."""
    if row.state not in ("counted", "decided", "stopped"):
        return {"ticket_rows": None, "stopped_sides": None}
    pairs = lab_trial.pairs_of(row, jobs)
    lower = measure_of(row).lower_is_better
    names = {int(e["ticket"]): str(e.get("case") or "") for e in lab_trial._entries(row)}
    rows: list[dict[str, Any]] = [
        {"ticket": t, "title": names.get(t, ""), "a": a, "b": b, "outcome": lab_trial._outcome(a, b, lower), "left_out": None} for t, a, b in pairs
    ]
    rows += [{"ticket": e["ticket"], "title": names.get(e["ticket"], ""), "a": None, "b": None, "outcome": None, "left_out": e["reason"]}
             for e in lab_trial._tickets_left_out(row)]
    return {"ticket_rows": rows, "stopped_sides": per_side(row, jobs, pairs) if row.state == "stopped" and pairs else None}


def extras(project: Project, engine: Engine, row: LabExperimentRow) -> dict[str, Any]:
    """What an own Trial adds to its detail: the counts (never a score before the end), the limit of the measure and the unit."""
    jobs = lab_budget.jobs_of(engine, row.id or 0)
    return {
        "sides": None, "before": None, "estimate": None, "progress": lab_trial.progress(row, jobs), "limit_note": LIMIT_NOTE,
        "measure": lab_blocks.ref(measure_of(row)), **ended_facts(engine, row, jobs),
    }


def ticket_case(row: LabExperimentRow, jobs: list[LabJobRow], ticket: int) -> dict[str, Any]:
    """Both sides of one case of an ended Trial (`GET .../tickets/<n>`)."""
    entries = {int(e["ticket"]): e for e in lab_trial._entries(row)}
    entry = entries.get(ticket)
    if entry is None:
        raise lab.refusal(404, f"case {ticket} is not in experiment {row.id}", f"mifal lab show {row.id}")
    facts = lab_trial._facts(jobs)
    out: dict[str, Any] = {
        "ticket": ticket, "case": entry.get("case"), "first": lab_trial._order(entry)[0], "left_out": entry.get("left_out") or None,
    }
    for s in ("a", "b"):
        f = facts.get((ticket, s))
        r = f.result if f is not None else None
        out[s] = None if f is None else {
            "exit_code": (r or {}).get("exit_code"), "score": (r or {}).get("score"), "error": "" if r is not None else f.error,
            "stdout": (r or {}).get("stdout") or "", "stderr": (r or {}).get("stderr") or "", "seconds": (r or {}).get("seconds"),
            "files": (r or {}).get("files") or [],
        }
    return out


def commit_pin(project: Project) -> Any:
    """The function `lab.create` and `lab.edit` call to write the commit of a draft as a full hash: the one named, else the current
    one (`HEAD`) of the registered repo. An unknown commit is a 422."""

    def pin(commit: Any) -> str:
        try:
            return lab_files._commit_of(project.root, str(commit or "HEAD"))
        except lab_box.BoxError as exc:
            raise lab.refusal(422, exc.what, exc.next) from exc

    return pin


# -- `mifal lab check` ---------------------------------------------------------------------------------------------


def _side_view(out: dict[str, Any]) -> dict[str, Any]:
    return {
        "exit_code": out.get("exit_code"), "score": out.get("score"), "error": out.get("error") or "", "stdout": out.get("stdout") or "",
        "stderr": out.get("stderr") or "", "seconds": out.get("seconds"), "files": out.get("files") or [],
    }


def check_case_name(own: dict[str, Any]) -> str:
    """The case `lab check` tries: for a list the one it tried before, else the first; for "repeat N times" an extra case."""
    if isinstance(own["cases"], dict):
        return CHECK_CASE
    checked = own.get("checked") or []
    return str(checked[0]) if checked else str(own["cases"][0])


async def check_case(
    project: Project, engine: Engine, row: LabExperimentRow, *, base: Path | None = None, seed: int | None = None,
    claimed: bool = False,
) -> dict[str, Any]:
    """Run one case of a draft on both sides, in random order, in the box: both outputs and scores, no verdict. A case of a list is
    then not used in the Trial (it is listed in `own.checked`, and the number of cases drops by one); "repeat N times" runs an extra
    case, so nothing is excluded. Raises `lab.LabError` for a draft that cannot be tried and `BoxError` for a box that cannot be made."""
    if row.mode != "trial" or row.step != STEP:
        raise lab.refusal(409, f"experiment {row.id} is not a bring-your-own test", f"mifal lab show {row.id}")
    if row.state != "draft":
        raise lab.refusal(409, f"experiment {row.id} is {row.state}: only a draft is tried", f"mifal lab edit {row.id} --new-version makes a new draft")
    own, commands = own_of(row), commands_of(row)
    case = check_case_name(own)
    before = lab.plan_hash(row)
    first = random.Random(seed).choice(("a", "b")) if seed is not None else secrets.choice(("a", "b"))
    order = (first, "b" if first == "a" else "a")
    if not claimed:
        _checking.add(str(project.root))
    try:
        async with lab_files.repo_tar(project, str(own["commit"]), base=base) as (tar, _full):
            sides = {s: _side_view(await run_side(project, row.id or 0, tar, own, commands[s], case, tar.parent)) for s in order}
    finally:
        release(project)
    excluded = False
    if not isinstance(own["cases"], dict):
        await asyncio.to_thread(lab.mark_checked, engine, row.id or 0, case, before)
        now = await asyncio.to_thread(lab.get_row, engine, row.id or 0)
        excluded = case in ((json.loads(now.own_json or "null") or {}).get("checked") or [])
    return {"id": row.id, "case": case, "first": first, "excluded": excluded, "a": sides["a"], "b": sides["b"]}
