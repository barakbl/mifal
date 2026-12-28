"""The Lab's store (#1385, docs/lab.md): the experiment record, its states, the lock on the plan, replications and the
count of experiments. No FastAPI: the API and the CLI call these functions, so they cannot differ.

Everything is behind the toggle `mifal-1384-lab` (`enabled`). Nothing here runs an experiment: the loop `mifal-lab`
(`runtime/lab_loop.py`) does, through the runner of `RUNNERS` (the Trial of the Planner, `lab_trial.py`, registers itself when a Runtime starts)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import Engine, and_, or_, update
from sqlmodel import Session, col, select

from . import features, lab_blocks, lab_budget, yamlio
from .db import LabEventRow, LabExperimentRow
from .lab_runner import LabRunner

TOGGLE = "mifal-1384-lab"

MODES = ("trial", "explore")
STATES = ("draft", "waiting", "running", "paused", "counted", "decided", "stopped")
VERDICTS = ("clear", "leaning", "no_difference_seen", "worse", "not_proven")
DECISIONS = ("adopted", "rejected", "new_experiment")
LOOKS = (10, 20, 30)
TICKETS_MIN, TICKETS_MAX = 10, 60
BUDGET_MAX_USD = 100.0
DIFFERENT = ("clear", "worse")  # the verdicts that count as "a difference"

#: the only moves an experiment may make (docs/lab.md, "States"); `counted` comes only from `running`; nothing leaves
#: `decided` or `stopped`
MOVES: dict[str, frozenset[str]] = {
    "draft": frozenset({"waiting"}),
    "waiting": frozenset({"running", "stopped"}),
    "running": frozenset({"paused", "counted", "stopped"}),
    "paused": frozenset({"running", "stopped"}),
    "counted": frozenset({"decided"}),
    "decided": frozenset(),
    "stopped": frozenset(),
}

#: every field of the plan: all of them are fixed by approval (`plan_hash`)
PLAN_FIELDS = (
    "mode", "question", "source", "background", "background_refs", "h1", "h0", "replicates", "other_explanations",
    "change", "step", "main_measure", "side_measures", "min_difference", "tickets", "looks", "budget_usd", "own",
)
#: plan fields stored as JSON text in `<name>_json`
_JSON_FIELDS = ("background_refs", "change", "side_measures", "looks", "own")
#: #1465: the step of a bring-your-own test. It is not in the catalog of blocks (`lab_blocks`): no wizard and no agent drafts commands
OWN_STEP = "own"
OWN_FIELD = "own_command"
OWN_CASES_MIN, OWN_CASES_MAX = 10, 60
OWN_COMMAND_MAX, OWN_SCORE_MAX, OWN_NAME_MAX, OWN_UNIT_MAX = 4000, 16 * 1024, 200, 40
OWN_TIME_DEFAULT_S, OWN_TIME_MAX_S = 120, 600
OWN_KEYS = ("commit", "cases", "score", "unit", "better", "time_limit_s")
_TEXT_FIELDS = ("question", "background", "h1", "h0", "other_explanations", "main_measure")

#: the plain word and the scientific one for each field (docs/lab.md, "Glossary")
GLOSSARY: dict[str, tuple[str, str]] = {
    "h1": ("research hypothesis", "research or alternative hypothesis, H1"),
    "h0": ("null hypothesis", "null hypothesis, H0"),
    "background": ("background", "literature review, prior evidence"),
    "change": ("the one change", "independent variable"),
    "main_measure": ("main measure", "dependent variable, primary outcome"),
    "side_measures": ("side measures", "secondary outcomes"),
    "other_explanations": ("other explanations", "confounders"),
    "plan_hash": ("the locked plan", "pre-registration"),
    "mode": ("mode", "Explore / Trial: exploratory / confirmatory research"),
    "tickets": ("number of tickets", "sample size"),
    "min_difference": ("smallest difference worth having", "minimum effect of interest"),
    "looks": ("looks", "interim analyses, with corrected limits"),
    "power": ("chance of finding it", "statistical power"),
    "replicates": ("repeat on other tickets", "replication"),
}

def _template_options(blocks: list[Any]) -> str:
    return ", ".join(f"{b.id} ({b.name.lower()})" for b in blocks)


def template() -> str:
    """The example `mifal lab new --template` prints. The comments name the changes and the measures of the catalog (`lab_blocks`)."""
    changes, measures = lab_blocks.changes("planner"), lab_blocks.measures("planner")
    return f"""\
# A Lab experiment (docs/lab.md). Save it as a file and run: mifal lab new --file <file>
mode: trial            # trial (code counts, only a Trial is proof) or explore (an agent works freely in a box and hands over a report and up to 3 drafts of Trials; it proves nothing)
question: Does Opus plan better than Sonnet?   # plain words, ends with a question mark
source: owner          # owner, or the id of a challenge
# background: what is already known, before the hypothesis. "Nothing known" is allowed, but it must be written.
background: Nothing known yet about the Planner on Opus against Sonnet.
background_refs: []    # where it comes from: experiments, runs, tickets or links
h1: Opus names more of the right files than Sonnet   # research hypothesis (H1)
h0: Both name the same share of the right files     # null hypothesis (H0)
other_explanations: Opus may take longer, and long plans may name more files   # what else could explain a difference
# the one change: exactly one field, and two different sides. The fields: {_template_options(changes)}. `mifal lab blocks` lists them.
change:
  field: planner_model
  a: {{model: sonnet, effort: high}}
  b: {{model: opus, effort: high}}
  # the other changes take these sides:
  #   planner_brain_notes:  a: true (the saved prompt as it was)   b: false (the same prompt without the section "Brain briefing")
  #   planner_instructions: a: today (the agent file now)   b: "commit:abc1234" (the agent file at that commit)
  #                         or {{file: instructions.md}}, read by the CLI (a relative path is relative to this file)
  #   planner_turns:        a: 20   b: 40 (the most turns the Planner may take, 1 to 500)
step: planner          # what is replayed
main_measure: file_match   # one main measure; the side measures explain and never decide. The measures: {_template_options(measures)}
# or one number divided by another, for example main_measure: cost_usd/hits (cost per right file). The numbers: {", ".join(n.id for n in lab_blocks.numbers())}.
# One must be better when lower and the other when higher. A ticket where the lower number is 0 has no value and is left out.
side_measures: [cost_usd]
min_difference: 0.1    # the smallest difference worth having, in the unit of the main measure (optional)
tickets: 20            # 10 to 60
looks: [10, 20]        # look after this many tickets (10, 20 or 30)
budget_usd: 40         # above 0, at most 100
"""


TEMPLATE = template()


def template_own() -> str:
    """The example `mifal lab new --template own` prints (#1465): a bring-your-own test that needs nothing but the box. It asks
    whether a shell loop with arithmetic of its own is faster than one that starts `expr` each time."""
    return """\
# A bring-your-own test (docs/lab.md, "Your own test"). Save it as a file and run: mifal lab new --file <file>
# Both commands run in the Lab's box (no network, no login) in a copy of the repo, once per case. The score script gets the output
# folder of ONE side of ONE case and prints ONE number. It is not told which side it scores. The commands, the script, the cases and
# the commit are locked when you approve. Nothing here calls a model, so the budget is $0.
mode: trial
step: own
question: Is shell arithmetic faster than starting expr for every sum?
source: owner
background: Nothing known yet. Starting a program for every sum should cost more than doing the sum in the shell.
background_refs: []
h1: The loop with $((...)) takes less time than the loop with expr
h0: Both loops take the same time
other_explanations: The box may be busy for a moment, and the first run may be slower than the others
change:
  field: own_command
  # Command A and command B. Each runs once per case, in the box, in /work/repo. The case's name is in $CASE and the output
  # folder is $OUT: write files there. mifal adds stdout.txt, stderr.txt and seconds.txt (the time of the command) to it.
  a: |
    for i in $(seq 1 2000); do expr $i + 1 >/dev/null; done
  b: |
    for i in $(seq 1 2000); do : $((i+1)); done
own:
  cases: {repeat: 20}        # 10 to 60 times; or a list of 10 to 60 names or file names, which the commands read from $CASE
  score: |                   # a script (it may start with #!/bin/sh or #!/usr/bin/env python3). $1 and $OUT are the output folder
    cat "$OUT/seconds.txt"
  unit: seconds
  better: lower              # higher or lower
  time_limit_s: 60           # for each command, 1 to 600 (default 120)
  # commit: abc1234          # the commit the copy of the repo is made at (default: the current one, written as a full hash)
min_difference: 0.5          # the smallest difference worth having, in the unit above; set it well below the difference you expect
looks: [10]                  # look after this many cases (10, 20 or 30)
budget_usd: 0                # no model is called
"""

#: the self-check the owner can make (docs/lab.md "The self-check"): two equal sides, the only case where equal sides are allowed
SELF_CHECK_TEMPLATE = "same-against-same"
SELF_CHECK_KIND = "same_against_same"
SELF_CHECK_BUDGET_USD = 60.0

#: (mode, step) -> the runner of that kind of experiment (`lab_runner.LabRunner`). The first one is `lab_trial.PlannerTrial` (#1388).
RUNNERS: dict[tuple[str, str], LabRunner] = {}

_LOCK = threading.RLock()  # the ticket lists of replications are checked against each other under it


NO_WAIT_WARNING = "This experiment now shares your Claude usage limit with running tickets. If the limit is reached, tickets pause too."


class LabError(Exception):
    """A refusal: `status` is the HTTP status, `message` the `error: ... next: ...` line."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def refusal(status: int, what: str, next_: str) -> LabError:
    return LabError(status, f"error: {what.rstrip('.')}. next: {next_}")


def off_message() -> str:
    return f"error: the Lab is off. next: turn on {TOGGLE} on the Toggles page"


def enabled(home: Any = None) -> bool:
    return features.is_on(TOGGLE, home)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# -- validation of given values ---------------------------------------------------------------------------------


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _bad(what: str, next_: str) -> LabError:
    return refusal(422, what, next_)


def _side(v: Any, name: str, field: str = "") -> Any:
    """A side is a word, a flat set of settings, or a bare number or on/off when the change of the catalog (`field`) is of that type."""
    block = lab_blocks.change(field)
    if block is not None and block.type == "number" and _is_num(v):
        return v
    if block is not None and block.type == "on_off" and isinstance(v, bool):
        return v
    if isinstance(v, str):
        if not v.strip():
            raise _bad(f"change.{name} is empty", "name what that side is, for example sonnet")
        return v.strip()
    if isinstance(v, dict) and v:
        if not all(isinstance(k, str) and isinstance(x, (str, int, float, bool)) for k, x in v.items()):
            raise _bad(f"change.{name} may only hold flat settings", "use a word, or {model: opus, effort: high}")
        return v
    raise _bad(f"change.{name} must be a word or a flat set of settings", "use a word, or {model: opus, effort: high}")


def _clean_change(v: Any) -> dict[str, Any] | None:
    if v is None:
        return None
    if not isinstance(v, dict):
        raise _bad("change must be one object {field, a, b}, not a list", "name exactly one change")
    extra = sorted(set(v) - {"field", "a", "b"})
    if extra:
        raise _bad(f"change has unknown keys: {', '.join(extra)}", "an experiment has exactly one change: {field, a, b}")
    missing = [k for k in ("field", "a", "b") if k not in v]
    if missing:
        raise _bad(f"change lacks {', '.join(missing)}", "write {field, a, b}")
    field = v["field"]
    if not isinstance(field, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", field):
        raise _bad("change.field must be a lowercase word such as planner_model", "use letters, digits and underscores")
    a, b = _side(v["a"], "a", field), _side(v["b"], "b", field)
    if field == OWN_FIELD:  # #1465: two commands; equal ones are the A/A check of the test itself
        for name, side in (("a", a), ("b", b)):
            if not isinstance(side, str):
                raise _bad(f"change.{name} must be a command (text)", "write the command as text, for example grep -r foo src")
            _plain_text(side, f"the command of side {name}", OWN_COMMAND_MAX)
        return {"field": field, "a": a, "b": b}
    if a == b:
        raise _bad("the two sides of the change are equal", "give side a and side b different values")
    return {"field": field, "a": a, "b": b}


def _plain_text(text: str, what: str, limit: int, *, one_line: bool = False) -> str:
    """#1465: text that is shown in full to the person who approves it and runs in the box: no control character (but a newline and a
    tab), no invisible format character, no lone surrogate, not empty, at most `limit` characters."""
    if not text.strip():
        raise _bad(f"{what} is empty", "write it out")
    if len(text) > limit:
        raise _bad(f"{what} is longer than {limit} characters", "make it shorter")
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf", "Cs", "Co", "Cn") and not (ch in "\n\t" and not one_line):
            raise _bad(f"{what} has a control character (U+{ord(ch):04X})", "remove it: the person who approves must be able to read what runs")
    return text


def _clean_own(v: Any) -> dict[str, Any] | None:
    """#1465: the plan of a bring-your-own test. `checked` is not given by a client (`mifal lab check` writes it)."""
    if v is None:
        return None
    if not isinstance(v, dict):
        raise _bad("own must be one object {cases, score, unit, better}", "see `mifal lab new --template own`")
    if "checked" in v:
        raise _bad("own.checked is written by `mifal lab check`, not given", "remove checked")
    extra = sorted(set(v) - set(OWN_KEYS))
    if extra:
        raise _bad(f"own has unknown keys: {', '.join(extra)}", f"own takes {', '.join(OWN_KEYS)}")
    missing_keys = [k for k in ("cases", "score", "unit", "better") if k not in v]
    if missing_keys:
        raise _bad(f"own lacks {', '.join(missing_keys)}", "see `mifal lab new --template own`")
    cases = v["cases"]
    if isinstance(cases, dict):
        repeat = cases.get("repeat")
        if set(cases) != {"repeat"} or not isinstance(repeat, int) or isinstance(repeat, bool) or not OWN_CASES_MIN <= repeat <= OWN_CASES_MAX:
            raise _bad(f"own.cases as a repeat is {{repeat: N}} with N from {OWN_CASES_MIN} to {OWN_CASES_MAX}", "write cases: {repeat: 20}")
        cases_out: Any = {"repeat": repeat}
    elif isinstance(cases, list):
        if not all(isinstance(c, str) for c in cases):
            raise _bad("own.cases must be a list of names", "write each case as a name or a file name")
        names = [_plain_text(c.strip(), "a case name", OWN_NAME_MAX, one_line=True) for c in cases]
        if len(set(names)) != len(names):
            raise _bad("own.cases has the same name twice", "give each case once")
        if not OWN_CASES_MIN <= len(names) <= OWN_CASES_MAX:
            raise _bad(f"own.cases has {len(names)} names; a Trial needs {OWN_CASES_MIN} to {OWN_CASES_MAX}", "give more cases, or write cases: {repeat: 20}")
        cases_out = names
    else:
        raise _bad("own.cases is a list of names or {repeat: N}", "write cases: {repeat: 20}")
    score = v["score"]
    if not isinstance(score, str):
        raise _bad("own.score must be the text of the score script", "write the script as text, or {file: score.sh} in the CLI")
    _plain_text(score, "the score script", OWN_SCORE_MAX)
    unit = v["unit"]
    if not isinstance(unit, str):
        raise _bad("own.unit must be text", "name the unit, for example seconds")
    unit = _plain_text(unit.strip(), "own.unit", OWN_UNIT_MAX, one_line=True)
    if unit == lab_blocks.FRACTION:
        raise _bad(f"own.unit may not be {lab_blocks.FRACTION!r}: the page shows that unit as points", "use another word, for example share")
    if v["better"] not in lab_blocks.DIRECTIONS:
        raise _bad("own.better must be higher or lower", "say whether a higher or a lower score is better")
    limit = v.get("time_limit_s", OWN_TIME_DEFAULT_S)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= OWN_TIME_MAX_S:
        raise _bad(f"own.time_limit_s must be a whole number of seconds from 1 to {OWN_TIME_MAX_S}", "set the time one command may take")
    commit = v.get("commit")
    if commit is not None and (not isinstance(commit, str) or not commit.strip() or len(commit) > 200 or re.search(r"[\s\0]", commit.strip())):
        raise _bad("own.commit must be a commit of the repo, such as a hash", "name a commit, or leave it out for the current one")
    return {"commit": commit.strip() if isinstance(commit, str) else None, "cases": cases_out, "score": score, "unit": unit,
            "better": v["better"], "time_limit_s": limit, "checked": []}


def _str_list(v: Any, name: str) -> list[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise _bad(f"{name} must be a list of words", f"write {name} as a list")
    return [x.strip() for x in v if x.strip()]


def _clean_one(name: str, v: Any) -> Any:
    if name == "mode":
        if v not in MODES:
            raise _bad(f"mode must be one of {', '.join(MODES)}", "use trial or explore")
        return v
    if name in _TEXT_FIELDS:
        if not isinstance(v, str):
            raise _bad(f"{name} must be text", f"write {name} as plain words")
        v = v.strip()
        if name == "question" and v and not v.endswith("?"):
            raise _bad("the question must end with a question mark", "write it as a question")
        return v
    if name == "source":
        if v == "owner" or (isinstance(v, str) and v.isdigit()) or (isinstance(v, int) and not isinstance(v, bool) and v > 0):
            return str(v)
        if isinstance(v, str) and re.fullmatch(r"explore:[1-9]\d*", v):
            return v
        raise _bad("source must be owner, a challenge id or explore:ID", "use owner, the number of the challenge, or explore:ID of the Explore the Trial came from")
    if name == "step":
        if v not in (*lab_blocks.step_ids(), OWN_STEP):
            raise _bad(f"step must be one of {', '.join((*lab_blocks.step_ids(), OWN_STEP))}", "the Planner can be replayed, or your own test (own)")
        return v
    if name == "own":
        return _clean_own(v)
    if name in ("background_refs", "side_measures"):
        return _str_list(v, name)
    if name == "change":
        return _clean_change(v)
    if name == "min_difference":
        if v is None:
            return None
        if not _is_num(v) or v <= 0:
            raise _bad("min_difference must be above 0", "write the smallest difference worth having, or leave it out")
        return float(v)
    if name == "tickets":
        if not isinstance(v, int) or isinstance(v, bool) or not TICKETS_MIN <= v <= TICKETS_MAX:
            raise _bad(f"tickets must be a whole number from {TICKETS_MIN} to {TICKETS_MAX}", "choose how many old tickets to use")
        return v
    if name == "looks":
        if not isinstance(v, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in v):
            raise _bad("looks must be a list of ticket counts", f"use some of {list(LOOKS)}")
        if any(x not in LOOKS for x in v) or v != sorted(set(v)):
            raise _bad("looks may only be 10, 20 or 30, each once, in order", f"use some of {list(LOOKS)}")
        return list(v)
    if name == "budget_usd":
        if not _is_num(v) or not 0 <= v <= BUDGET_MAX_USD:
            raise _bad(f"budget_usd must be above 0 and at most {BUDGET_MAX_USD:g}", "set a budget in dollars")
        return float(v)  # 0 is for a bring-your-own test only (`_cross_check`): it calls no model
    raise _bad(f"unknown field {name!r}", "see `mifal lab new --template` for the fields")  # replicates is not given by hand


def clean(given: Any, allowed: tuple[str, ...] = PLAN_FIELDS) -> dict[str, Any]:
    """Check the given values at once and return them cleaned. A bad value or an unknown key is a 422."""
    if not isinstance(given, dict):
        raise _bad("the body must be an object of fields", "see `mifal lab new --template`")
    if "changes" in given:
        raise _bad("an experiment has one change, not `changes`", "write a single `change: {field, a, b}`")
    unknown = sorted(k for k in given if k not in allowed or k == "replicates")
    if unknown:
        raise _bad(f"unknown fields: {', '.join(unknown)}", "see `mifal lab new --template` for the fields")
    return {k: _clean_one(k, v) for k, v in given.items()}


def _cross_check(values: dict[str, Any]) -> None:
    own_step = (values.get("step") or "planner") == OWN_STEP
    if values.get("budget_usd") == 0 and not own_step:
        raise _bad(f"budget_usd must be above 0 and at most {BUDGET_MAX_USD:g}", "set a budget in dollars; only a bring-your-own test may have $0, it calls no model")
    main, side = values.get("main_measure"), values.get("side_measures") or []
    if main and main in side:
        raise _bad("the main measure is also a side measure", "a side measure explains and never decides; remove it from side_measures")
    tickets = values.get("tickets")
    if tickets is not None and any(x > tickets for x in values.get("looks") or []):
        raise _bad("a look comes after more tickets than the experiment has", "use looks that are at most tickets")


# -- rows and views ----------------------------------------------------------------------------------------------


def _col(name: str) -> str:
    return f"{name}_json" if name in _JSON_FIELDS else name


def _get_field(row: LabExperimentRow, name: str) -> Any:
    if name in _JSON_FIELDS:
        return json.loads(getattr(row, _col(name)) or "null")
    return getattr(row, name)


def plan_of(row: LabExperimentRow) -> dict[str, Any]:
    """Every plan field. `own` is left out while it is empty, so the plan hash of an experiment made before #1465 does not change."""
    out = {name: _get_field(row, name) for name in PLAN_FIELDS}
    if out["own"] is None:
        del out["own"]
    return out


def plan_hash(row: LabExperimentRow) -> str:
    return hashlib.sha256(json.dumps(plan_of(row), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _apply(row: LabExperimentRow, values: dict[str, Any]) -> None:
    for name, v in values.items():
        setattr(row, _col(name), json.dumps(v, ensure_ascii=False) if name in _JSON_FIELDS else v)


def view(row: LabExperimentRow, replication: str | None = None) -> dict[str, Any]:
    return {"own": None, **_view(row, replication)}


def _view(row: LabExperimentRow, replication: str | None = None) -> dict[str, Any]:
    return {
        "id": row.id, "repo": row.repo, "state": row.state, "version": row.version, "previous_id": row.previous_id,
        "stop_reason": row.stop_reason, "verdict": row.verdict, "result": json.loads(row.result_json or "null"),
        "decision": row.decision, "decision_note": row.decision_note, "locked_at": row.locked_at, "plan_hash": row.plan_hash,
        "replication": replication, "created": row.created, "updated": row.updated, "pause_code": row.pause_code,
        "pause_reason": row.pause_reason, "self_check": row.self_check, "no_wait": bool(row.no_wait), **plan_of(row),
    }


def _event(s: Session, experiment_id: int, kind: str, who: str, note: str = "", from_state: str = "", to_state: str = "") -> None:
    s.add(LabEventRow(experiment_id=experiment_id, at=_now(), kind=kind, from_state=from_state, to_state=to_state, who=who, note=note))


def get_row(engine: Engine, experiment_id: int, repo: str | None = None) -> LabExperimentRow:
    with Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None or (repo is not None and row.repo != repo):
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        return row


def events_of(engine: Engine, experiment_id: int) -> list[dict[str, Any]]:
    with Session(engine) as s:
        rows = s.exec(select(LabEventRow).where(LabEventRow.experiment_id == experiment_id).order_by(col(LabEventRow.id))).all()
    return [{"at": e.at, "kind": e.kind, "from_state": e.from_state, "to_state": e.to_state, "who": e.who, "note": e.note} for e in rows]


def _rows(engine: Engine, repo: str) -> list[LabExperimentRow]:
    with Session(engine) as s:
        return list(s.exec(select(LabExperimentRow).where(LabExperimentRow.repo == repo).order_by(col(LabExperimentRow.id))).all())


def repo_rows(engine: Engine, repo: str) -> list[LabExperimentRow]:
    """Every experiment of the repo, oldest first (#1462: what an agent is told of the earlier ones)."""
    return _rows(engine, repo)


def replication_of(engine: Engine, row: LabExperimentRow, rows: list[LabExperimentRow] | None = None) -> str | None:
    """`not_repeated`, `confirmed` or `not_confirmed` for a counted or decided Trial; computed on read, never stored. `rows` are
    the repo's rows when the caller has read them already."""
    if row.mode != "trial" or row.replicates is not None or row.state not in ("counted", "decided"):
        return None
    done = [r for r in (_rows(engine, row.repo) if rows is None else rows) if r.replicates == row.id and r.verdict is not None and r.state in ("counted", "decided")]
    if not done:
        return "not_repeated"
    newest = max(done, key=lambda r: r.id or 0)
    return "confirmed" if newest.verdict == row.verdict and row.verdict in DIFFERENT else "not_confirmed"


def earlier(engine: Engine, row: LabExperimentRow) -> list[dict[str, Any]]:
    """Every earlier experiment of the repo on the same step and the same kind of change, in any state."""
    change = _get_field(row, "change")
    if not change:
        return []
    out = []
    for r in _rows(engine, row.repo):
        if (r.id or 0) >= (row.id or 0) or r.step != row.step:
            continue
        other = _get_field(r, "change")
        if other and other.get("field") == change["field"]:
            out.append(view(r, replication_of(engine, r)))
    return out


def detail(engine: Engine, row: LabExperimentRow) -> dict[str, Any]:
    reps = [view(r) for r in _rows(engine, row.repo) if r.replicates == row.id]
    return {**view(row, replication_of(engine, row)), **lab_budget.summary(engine, row), "events": events_of(engine, row.id or 0),
            "earlier": earlier(engine, row), "replications": reps, "missing": missing(row) if row.state == "draft" else []}


def list_experiments(engine: Engine, repo: str, state: str | None = None) -> dict[str, Any]:
    """Newest first, and the count over all of them (`state` narrows the items, not the count)."""
    if state is not None and state not in STATES:
        raise refusal(422, f"unknown state {state!r}", f"use one of {', '.join(STATES)}")
    rows = _rows(engine, repo)
    kept = [r for r in reversed(rows) if state is None or r.state == state]
    spent = lab_budget.spent_by(engine, [r.id or 0 for r in kept])
    items = [{**view(r, replication_of(engine, r, rows)), "spent_usd": spent.get(r.id or 0, 0.0)} for r in kept]
    return {"items": items, "count": count(rows)}


def owner_rows(engine: Engine, repo: str) -> list[LabExperimentRow]:
    """#1424: the experiments that need the owner now: waiting for approval, or counted (a verdict, no decision) and not a
    self-check (the Lab page's own rule)."""
    return [r for r in _rows(engine, repo) if r.state == "waiting" or (r.state == "counted" and not r.self_check and r.mode == "trial")]


def count(rows: list[LabExperimentRow]) -> dict[str, Any]:
    """The Trials counted (self-checks, drafts and stopped ones left out), those with a difference, and how many false
    results to expect if nothing really differed: 5% of the counted Trials, one decimal, half up (no float rounding)."""
    counted = [r for r in rows if r.mode == "trial" and r.verdict is not None and not r.self_check and r.state in ("counted", "decided")]
    different = sum(1 for r in counted if r.verdict in DIFFERENT)
    n = len(counted)
    expected = ((n + 1) // 2) / 10
    text = (f"{n} {'Trial' if n == 1 else 'Trials'} counted, {different} with a difference. Expected false results: {expected:.1f}. "
            "If nothing really differed, about 1 in 20 Trials would still show a difference by chance.")
    return {"counted": n, "with_difference": different, "expected_false": expected, "text": text, "chance_text": _chance_text(n)}


def _chance_text(n: int) -> str:
    """The Trials counted and the false results to expect by chance, for the page (R41: the page never computes it). 5% of n,
    half up, in whole numbers."""
    if n == 0:
        return ""
    head = f"{n} {'Trial' if n == 1 else 'Trials'} counted."
    if n == 1:
        return f"{head} By chance alone, about 1 in 20 Trials shows a difference that is not real."
    if n < 20:
        return f"{head} By chance alone, expect 0 or 1 of them to show a difference that is not real."
    return f"{head} By chance alone, expect about {(n + 10) // 20} of them to show a difference that is not real."


# -- completeness ------------------------------------------------------------------------------------------------

_TRIAL_REQUIRED = ("question", "background", "h1", "h0", "change", "main_measure", "tickets", "budget_usd")
_EXPLORE_REQUIRED = ("question", "background", "budget_usd")


def missing(row: LabExperimentRow) -> list[str]:
    required = _TRIAL_REQUIRED if row.mode == "trial" else _EXPLORE_REQUIRED
    if row.mode == "trial" and row.step == OWN_STEP:
        required = (*required, "own")
    return [f for f in required if _get_field(row, f) in (None, "", [])]


def check_plan(repo: str, body: Any) -> LabExperimentRow:
    """#1462: the rules of `create` and `submit` on a plan that is saved nowhere. Returns a row that is never added to a session; a
    broken rule is a 422 `LabError` (a missing runner a 409). The agent's draft goes through this before anybody sees it."""
    values = clean(body)
    values.setdefault("mode", "trial")
    if values["mode"] != "trial":
        raise _bad("only a Trial can be drafted from a question", "an Explore is written by hand: mifal lab new --template")
    if values.get("step") == OWN_STEP:
        raise _bad("a bring-your-own test cannot be drafted from a question", "it is written from a file: mifal lab new --template own")
    _cross_check(values)
    row = LabExperimentRow(repo=repo, created=_now(), updated=_now())
    _apply(row, values)
    gaps = [f for f in ("step", *_TRIAL_REQUIRED) if _get_field(row, f) in (None, "", [])]
    if gaps:
        raise _bad(f"the plan lacks {', '.join(gaps)}", "fill in those fields")
    runner = RUNNERS.get((row.mode, row.step))
    if runner is None:
        raise refusal(409, f"no runner exists yet for a {row.mode} on the {row.step} step", "only the Planner step can be replayed so far, as a Trial")
    check = getattr(runner, "check", None)
    if check is not None:
        check(row)
    if not _get_field(row, "looks"):
        row.looks_json = json.dumps([x for x in LOOKS if x <= (row.tickets or 0)])
    return row


def same_blocks(engine: Engine, repo: str, row: LabExperimentRow) -> LabExperimentRow | None:
    """#1462: the newest other experiment of the repo with the same step, the same field of the change and the same main measure.
    Drafts and self-checks are left out; one that has a verdict comes first."""
    change = _get_field(row, "change")
    if not change:
        return None
    found = []
    for r in _rows(engine, repo):
        other = _get_field(r, "change")
        if r.id == row.id or r.state == "draft" or r.self_check or r.mode != "trial" or r.step != row.step or r.main_measure != row.main_measure:
            continue
        if other and other.get("field") == change.get("field"):
            found.append(r)
    if not found:
        return None
    return max(found, key=lambda r: (r.verdict is not None, r.id or 0))


def counts_of(engine: Engine, repo: str) -> dict[str, Any]:
    """#1462: the Trials this repo counted and the false results to expect (`count`)."""
    return count(_rows(engine, repo))


def _require_complete(row: LabExperimentRow) -> None:
    gaps = missing(row)
    if gaps:
        raise refusal(422, f"the {row.mode} draft {row.id} is not complete: missing {', '.join(gaps)}",
                      f"mifal lab edit {row.id} --file <file> with those fields, then mifal lab edit {row.id} --submit")


# -- writers -----------------------------------------------------------------------------------------------------


def create(
    engine: Engine, repo: str, body: Any, who: str, pin: Callable[[Any], Any] | None = None,
    pin_commit: Callable[[Any], str] | None = None,
) -> LabExperimentRow:
    """A new draft, or (with `replicates`) a draft with the plan of a counted Trial. A partial draft is saved; given values
    are checked at once."""
    if isinstance(body, dict) and "replicates" in body:
        return _replicate(engine, repo, body, who)
    if isinstance(body, dict) and "template" in body:
        return _from_template(engine, repo, body, who)
    values = clean(body)
    _pin(values, pin)
    _pin_commit(values, pin_commit)
    values.setdefault("mode", "trial")
    _own_fill(values, {})
    _cross_check(values)
    _check_source(engine, repo, values.get("source"))
    row = LabExperimentRow(repo=repo, created=_now(), updated=_now())
    _apply(row, values)
    with Session(engine) as s:
        s.add(row)
        s.flush()
        _event(s, row.id or 0, "created", who, to_state="draft")
        s.commit()
        s.refresh(row)
    return row


def _pin(values: dict[str, Any], pin: Callable[[Any], Any] | None) -> None:
    """Store the texts a side names in the change (`lab_instructions.pin`), so the locked plan holds them."""
    if pin is not None and values.get("change"):
        values["change"] = pin(values["change"])


def _pin_commit(values: dict[str, Any], pin_commit: Callable[[Any], str] | None) -> None:
    """#1465: the commit a bring-your-own test runs at is written as a full hash when the draft is saved (the current one when none
    is named), so the locked plan holds it."""
    own = values.get("own")
    if pin_commit is not None and own:
        values["own"] = {**own, "commit": pin_commit(own.get("commit"))}


def _own_fill(values: dict[str, Any], current: dict[str, Any]) -> None:
    """#1465: what the server sets for a bring-your-own test, from the plan `current` with `values` over it: `main_measure` is
    `score`, `tickets` is the number of cases still to run (the ones `mifal lab check` tried are not used), the budget defaults
    to 0. A Trial of another step may not carry `own`."""
    merged = {**current, **values}
    if merged.get("step") != OWN_STEP:
        if merged.get("own") is not None:
            raise _bad("own goes with step: own", "set step: own, or remove own")
        return
    if values.get("tickets") is not None:
        raise _bad("the number of cases of a bring-your-own test comes from own.cases, not from tickets", "remove tickets")
    if values.get("main_measure") not in (None, "", "score"):
        raise _bad("a bring-your-own test measures the score of its script: main_measure is score", "remove main_measure")
    values["main_measure"] = "score"
    change = merged.get("change")
    if change is not None and change.get("field") != OWN_FIELD:
        raise _bad(f"a bring-your-own test changes {OWN_FIELD}", f"write change: {{field: {OWN_FIELD}, a: <command>, b: <command>}}")
    if merged.get("budget_usd") is None:
        values["budget_usd"] = 0.0
    own = merged.get("own")
    if own is not None:
        if "own" in values:  # a new own: what was tried before stays tried while its case is still in the list
            old = current.get("own") or {}
            cases = own["cases"]
            kept = [c for c in old.get("checked") or [] if isinstance(cases, list) and c in cases]
            values["own"] = own = {**own, "checked": kept}
        cases = own["cases"]
        n = cases["repeat"] if isinstance(cases, dict) else len(cases) - len(own.get("checked") or [])
        values["tickets"] = n


def _from_template(engine: Engine, repo: str, body: dict[str, Any], who: str) -> LabExperimentRow:
    """The self-check (#1388, d3): a Trial of the Planner with two equal sides, made by the server because it is the only case
    where equal sides are allowed. It is marked, and it is not counted among the Trials."""
    extra = sorted(set(body) - {"template", *_SELF_CHECK_KEYS})
    if extra:
        raise _bad(f"a template takes only {', '.join(_SELF_CHECK_KEYS)}, not {', '.join(extra)}", "give template and, if you like, model, effort, tickets and budget_usd")
    if body["template"] != SELF_CHECK_TEMPLATE:
        raise _bad(f"unknown template {body['template']!r}", f"use {SELF_CHECK_TEMPLATE}")
    given = {k: v for k, v in body.items() if k != "template" and v is not None}
    own = _self_check_values(given, {"model": "sonnet", "effort": "high", "tickets": 20, "budget_usd": SELF_CHECK_BUDGET_USD})
    values: dict[str, Any] = {
        "mode": "trial", "question": "Do two equal Planners come out equal?", "source": "owner",
        "background": "Self-check: both sides are the same Planner, so the Lab should find no difference. A difference here would be chance, or a fault in the Lab.",
        "background_refs": [], "h1": "One side names more of the right files", "h0": "Both sides name the same share of the right files",
        "other_explanations": "None: the sides are equal. Any difference is noise in the Planner.",
        "step": "planner", "main_measure": "file_match", "side_measures": ["cost_usd"], "min_difference": 0.1, **own,
    }
    row = LabExperimentRow(repo=repo, created=_now(), updated=_now(), self_check=SELF_CHECK_KIND)
    _apply(row, values)
    with Session(engine) as s:
        s.add(row)
        s.flush()
        _event(s, row.id or 0, "created", who, note=f"template {SELF_CHECK_TEMPLATE}", to_state="draft")
        s.commit()
        s.refresh(row)
    return row


_SELF_CHECK_KEYS = ("model", "effort", "tickets", "budget_usd")


def _self_check_values(body: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """The plan values of a self-check from what the owner gave (`model`, `effort`, `tickets`, `budget_usd`) over `now`. The sides
    stay equal; the one look is the largest of `LOOKS` that fits the tickets. `lab_trial` imports this module, so it is imported here."""
    from . import lab_trial

    given = {**now, **body}
    for name in ("model", "effort"):
        if not isinstance(given[name], str) or not given[name].strip():
            raise _bad(f"{name} must be text", f"give the {name} as a word, for example {'sonnet' if name == 'model' else 'high'}")
    tickets, budget = _clean_one("tickets", given["tickets"]), _clean_one("budget_usd", given["budget_usd"])
    if budget <= 0:  # only a bring-your-own test may have $0
        raise _bad(f"budget_usd must be above 0 and at most {BUDGET_MAX_USD:g}", "set a budget in dollars")
    side = {"model": given["model"].strip(), "effort": given["effort"].strip()}
    change = {"field": "planner_model", "a": dict(side), "b": dict(side)}
    lab_trial.sides_of(change, equal_allowed=True)  # a model or an effort the Planner cannot take is a 422
    return {"change": change, "tickets": tickets, "looks": [max(x for x in LOOKS if x <= tickets)], "budget_usd": budget}


def _check_source(engine: Engine, repo: str, source: Any) -> None:
    """`explore:ID` must name an Explore of the same repo (`_clean_one` has no database)."""
    if not isinstance(source, str) or not source.startswith("explore:"):
        return
    eid = int(source.split(":", 1)[1])
    with Session(engine) as s:
        other = s.get(LabExperimentRow, eid)
    if other is None or other.repo != repo or other.mode != "explore":
        raise _bad(f"source {source} is not an Explore of this repo", "name an Explore of this repo, see mifal lab list")


def _replicate(engine: Engine, repo: str, body: dict[str, Any], who: str) -> LabExperimentRow:
    extra = sorted(set(body) - {"replicates", "budget_usd"})
    if extra:
        raise _bad(f"a replication has the plan of its original; only budget_usd can differ, not {', '.join(extra)}", "give only replicates and budget_usd")
    rid = body["replicates"]
    if not isinstance(rid, int) or isinstance(rid, bool):
        raise _bad("replicates must be the id of an experiment", "mifal lab list")
    budget = _clean_one("budget_usd", body["budget_usd"]) if "budget_usd" in body else None
    with _LOCK:
        orig = get_row(engine, rid, repo)
        if orig.mode != "trial" or orig.state not in ("counted", "decided") or orig.verdict is None:
            raise refusal(409, f"experiment {rid} is not a counted Trial ({orig.mode}, {orig.state})", "replicate a Trial that has a result")
        if orig.step == OWN_STEP:
            raise refusal(409, f"experiment {rid} is a bring-your-own test: it is not replicated", f"mifal lab edit {rid} --new-version runs it again")
        if orig.self_check:
            raise refusal(409, f"experiment {rid} is a self-check: it is not repeated", "mifal lab new --template same-against-same makes another")
        if orig.replicates is not None:
            raise refusal(409, f"experiment {rid} is itself a replication", f"replicate the original, experiment {orig.replicates}")
        row = LabExperimentRow(repo=repo, created=_now(), updated=_now(), replicates=orig.id)
        _apply(row, {k: v for k, v in plan_of(orig).items() if k != "replicates"})
        if budget is not None:
            row.budget_usd = budget
        with Session(engine) as s:
            s.add(row)
            s.flush()
            _event(s, row.id or 0, "created", who, note=f"replicates experiment {rid}", to_state="draft")
            s.commit()
            s.refresh(row)
    return row


def edit(
    engine: Engine, repo: str, experiment_id: int, body: Any, who: str, pin: Callable[[Any], Any] | None = None,
    pin_commit: Callable[[Any], str] | None = None,
) -> LabExperimentRow:
    """Change a draft. A replication can only change its budget. Once submitted, no plan field can change."""
    row = get_row(engine, experiment_id, repo)
    if row.state != "draft":
        raise refusal(409, f"experiment {row.id} is {row.state}: its plan is fixed", f"mifal lab edit {row.id} --new-version makes a new draft")
    if row.replicates is not None:
        extra = sorted(k for k in (body if isinstance(body, dict) else {}) if k != "budget_usd")
        if extra:
            raise _bad(f"a replication keeps the plan of its original; only budget_usd can change, not {', '.join(extra)}", "give only budget_usd")
    if row.self_check:
        if not isinstance(body, dict):
            raise _bad("the body must be an object of fields", "see `mifal lab new --template`")
        extra = sorted(k for k in body if k not in _SELF_CHECK_KEYS)
        if extra:
            raise _bad(f"a self-check has a fixed plan; only {', '.join(_SELF_CHECK_KEYS)} can change, not {', '.join(extra)}", f"give only {', '.join(_SELF_CHECK_KEYS)}")
        change = _get_field(row, "change") or {}
        side = change.get("a") if isinstance(change.get("a"), dict) else {}
        values = _self_check_values(dict(body), {
            "model": side.get("model", "sonnet"), "effort": side.get("effort", "high"), "tickets": row.tickets, "budget_usd": row.budget_usd})
    else:
        values = clean(body)
        _pin(values, pin)
        _pin_commit(values, pin_commit)
        _own_fill(values, plan_of(row))
    merged = {**plan_of(row), **values}
    _cross_check(merged)
    _check_source(engine, repo, values.get("source"))
    with _LOCK, Session(engine) as s:
        fresh = s.get(LabExperimentRow, experiment_id)
        if fresh is None or fresh.state != "draft":
            raise refusal(409, f"experiment {experiment_id} is no longer a draft", "mifal lab show " + str(experiment_id))
        _apply(fresh, values)
        fresh.updated = _now()
        s.add(fresh)
        _event(s, experiment_id, "edited", who, note=", ".join(sorted(values)))
        s.commit()
        s.refresh(fresh)
        return fresh


def mark_checked(engine: Engine, experiment_id: int, case: str, plan_before: str) -> bool:
    """#1465: `mifal lab check` tried `case` of a draft: the case is not used in the Trial, and the number of cases drops by one. Only
    when the draft is still as it was when the check began (`plan_before` is its plan hash then); a case that is already tried, or
    that is not in the list, changes nothing. Returns whether it was written."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None or row.state != "draft" or plan_hash(row) != plan_before:
            return False
        own = json.loads(row.own_json or "null")
        if not own or not isinstance(own.get("cases"), list) or case not in own["cases"] or case in own.get("checked", []):
            return False
        own["checked"] = [*own.get("checked", []), case]
        row.own_json = json.dumps(own, ensure_ascii=False)
        row.tickets = len(own["cases"]) - len(own["checked"])
        row.updated = _now()
        s.add(row)
        _event(s, experiment_id, "checked", "lab", note=f"case {case} was tried in the box and is not used in the Trial")
        s.commit()
    return True


def _move(engine: Engine, experiment_id: int, to: str, who: str, note: str = "", **fields: Any) -> LabExperimentRow:
    """One conditional update: the row moves only if it is still in the state the rules were checked against."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None:
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        old = row.state
        if to not in MOVES.get(old, frozenset()):
            raise refusal(409, f"experiment {experiment_id} cannot go from {old} to {to}", f"mifal lab show {experiment_id}")
        if to != "paused":
            fields = {"pause_code": "", "pause_reason": "", **fields}  # the reason belongs to a paused experiment only
        done = s.execute(update(LabExperimentRow).where(col(LabExperimentRow.id) == experiment_id, col(LabExperimentRow.state) == old)
                      .values(state=to, updated=_now(), **fields))
        if done.rowcount != 1:
            raise refusal(409, f"experiment {experiment_id} changed while it was moved", f"mifal lab show {experiment_id}")
        _event(s, experiment_id, "state", who, note=note, from_state=old, to_state=to)
        s.commit()
        s.expire_all()
        return s.get(LabExperimentRow, experiment_id)  # type: ignore[return-value]


def submit(engine: Engine, repo: str, experiment_id: int, who: str) -> LabExperimentRow:
    """draft -> waiting for the owner. Everything must be there; the default looks are filled in."""
    row = get_row(engine, experiment_id, repo)
    if row.state != "draft":
        raise refusal(409, f"experiment {row.id} is {row.state}, not a draft", f"mifal lab show {row.id}")
    _require_complete(row)
    check = getattr(RUNNERS.get((row.mode, row.step)), "check", None)  # a runner may refuse a plan it cannot run (#1388)
    if check is not None:
        check(row)
    fields: dict[str, Any] = {}
    if row.mode == "trial" and not _get_field(row, "looks"):
        fields["looks_json"] = json.dumps([x for x in LOOKS if x <= (row.tickets or 0)])
    return _move(engine, experiment_id, "waiting", who, **fields)


def approve(engine: Engine, repo: str, experiment_id: int, who: str, no_wait: bool = False) -> LabExperimentRow:
    """waiting -> running, and the plan is locked in the same update. Needs a runner for the mode and step. With `no_wait`
    the experiment does not wait for tickets (#1409); that is not part of the plan, and an event says who chose it."""
    row = get_row(engine, experiment_id, repo)
    if row.state == "draft":
        raise refusal(409, f"experiment {row.id} is still a draft", f"mifal lab edit {row.id} --submit")
    if row.state != "waiting":
        raise refusal(409, f"experiment {row.id} is {row.state}: only a waiting experiment can be approved", f"mifal lab show {row.id}")
    _require_complete(row)
    runner = RUNNERS.get((row.mode, row.step))
    if runner is None:
        raise refusal(409, f"no runner exists yet for a {row.mode} on the {row.step} step", "only the Planner step can be replayed so far, as a Trial")
    now = _now()
    extra: dict[str, Any] = {"no_wait": True} if no_wait else {}
    moved = _move(engine, experiment_id, "running", who, note="approved", locked_at=now, plan_hash=plan_hash(row), **extra)
    if no_wait:
        with Session(engine) as s:
            _event(s, experiment_id, "no_wait", who, note="on")
            s.commit()
    try:
        runner.start(engine, moved)
    except Exception as exc:  # noqa: BLE001 - a runner that cannot start stops the experiment with its reason
        _move(engine, experiment_id, "stopped", "lab", note="the runner did not start", stop_reason=f"the runner did not start: {exc}")
        raise refusal(409, f"the runner of experiment {experiment_id} did not start: {exc}", f"mifal lab show {experiment_id}") from exc
    return get_row(engine, experiment_id)


def set_no_wait(engine: Engine, repo: str, experiment_id: int, on: bool, who: str) -> LabExperimentRow:
    """Switch "does not wait for tickets" for a running or paused experiment (#1409). It counts from the next job on; the
    state and the plan (`plan_hash`) stay as they are. The same value again writes nothing."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None or row.repo != repo:
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        if row.state not in ("running", "paused"):
            if row.state == "draft":
                next_ = f"mifal lab edit {row.id} --submit"
            elif row.state == "waiting":
                next_ = f"mifal lab approve {row.id} --no-wait"
            else:
                next_ = f"mifal lab show {row.id}"
            raise refusal(409, f"experiment {row.id} is {row.state}: only a running or paused experiment can be switched", next_)
        if bool(row.no_wait) != on:
            row.no_wait, row.updated = on, _now()
            s.add(row)
            _event(s, experiment_id, "no_wait", who, note="on" if on else "off")
            s.commit()
        s.refresh(row)
        s.expunge(row)
        return row


def stop(engine: Engine, repo: str, experiment_id: int, reason: Any, who: str) -> LabExperimentRow:
    if not isinstance(reason, str) or not reason.strip():
        raise _bad("a stop needs a reason", "write why it stops")
    get_row(engine, experiment_id, repo)
    return _move(engine, experiment_id, "stopped", who, note=reason.strip(), stop_reason=reason.strip())


def pause(engine: Engine, experiment_id: int, code: str, reason: str, who: str = "lab") -> LabExperimentRow:
    """running -> paused with the gate's `code` and its plain-words `reason` (the event note). Already paused: a changed
    reason is stored with no new event, so a reason that changes (ticket #12, then #13) does not fill the history."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is not None and row.state == "paused":
            if (row.pause_code, row.pause_reason) != (code, reason):
                row.pause_code, row.pause_reason, row.updated = code, reason, _now()
                s.add(row)
                s.commit()
                s.refresh(row)
            return row
    return _move(engine, experiment_id, "paused", who, note=reason, pause_code=code, pause_reason=reason)


def resume(engine: Engine, experiment_id: int, who: str = "lab") -> LabExperimentRow:
    return _move(engine, experiment_id, "running", who)


def finish(engine: Engine, experiment_id: int, verdict: str | None, result: dict[str, Any], who: str = "lab") -> LabExperimentRow:
    """running -> counted with the verdict code gave. Only code calls this (no route). An Explore has no verdict (None, and only an
    Explore): its drafts become records now (#1464)."""
    if verdict is None:
        if get_row(engine, experiment_id).mode != "explore":
            raise _bad("a Trial needs a verdict", f"use one of {', '.join(VERDICTS)}")
        moved = _move(engine, experiment_id, "counted", who, note="done", verdict=None, result_json=json.dumps(result, ensure_ascii=False))
        return make_drafts(engine, moved)
    if verdict not in VERDICTS:
        raise _bad(f"unknown verdict {verdict!r}", f"use one of {', '.join(VERDICTS)}")
    return _move(engine, experiment_id, "counted", who, note=verdict, verdict=verdict, result_json=json.dumps(result))


def set_explore_result(engine: Engine, experiment_id: int, result: dict[str, Any]) -> LabExperimentRow:
    """The outcome of an Explore that ends without being counted (a stop, or a runner that failed) (#1464): what was collected is
    kept, and its drafts become records. Only once: a result that is already there stays. Only code calls this (no route)."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None:
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        if row.mode != "explore" or row.state not in ("running", "paused", "stopped"):
            raise refusal(409, f"experiment {experiment_id} is {row.mode} and {row.state}: no outcome is kept for it", f"mifal lab show {experiment_id}")
        if (json.loads(row.result_json or "null") or {}).get("report"):
            return row
        row.result_json, row.updated = json.dumps(result, ensure_ascii=False), _now()
        s.add(row)
        s.commit()
        s.refresh(row)
        s.expunge(row)
    return make_drafts(engine, row)


def make_drafts(engine: Engine, row: LabExperimentRow) -> LabExperimentRow:
    """The drafts of an Explore's result that passed the checks become draft Trials (`source: explore:ID`), once each: the id is
    stored in the result, so a second call makes none. They are drafts: the owner submits and approves them like any other. One that
    the rules refuse now is kept as text with the reason."""
    with _LOCK:
        fresh = get_row(engine, row.id or 0)
        result = json.loads(fresh.result_json or "null")
        if fresh.mode != "explore" or not isinstance(result, dict):
            return fresh
        changed = False
        for d in result.get("drafts") or []:
            if not (isinstance(d, dict) and d.get("ok") and d.get("id") is None):
                continue
            try:
                made = create(engine, fresh.repo, yamlio.load(d["text"]), "explore")
            except (LabError, yamlio.YAMLError, KeyError) as exc:
                d["ok"], d["reason"] = False, (exc.message if isinstance(exc, LabError) else str(exc)).removeprefix("error: ")
            else:
                d["id"] = made.id
            changed = True
        if changed:
            with Session(engine) as s:
                stored = s.get(LabExperimentRow, fresh.id)
                assert stored is not None
                stored.result_json = json.dumps(result, ensure_ascii=False)
                s.add(stored)
                s.commit()
        return get_row(engine, fresh.id or 0)


def ticket_entries(row: LabExperimentRow) -> list[dict[str, Any]]:
    """The tickets of an experiment as `{ticket, run, use}`. `ticket_list_json` holds `{seed, tickets: [...]}`; a plain list
    of numbers (the shape before #1387) and an empty list are read too."""
    raw = json.loads(row.ticket_list_json or "[]")
    items = raw.get("tickets", []) if isinstance(raw, dict) else raw
    return [
        {"ticket": int(i["ticket"]), "run": i.get("run"), "use": i.get("use") or row.mode} if isinstance(i, dict)
        else {"ticket": int(i), "run": None, "use": row.mode}
        for i in items
    ]


def ticket_seed(row: LabExperimentRow) -> int | None:
    raw = json.loads(row.ticket_list_json or "[]")
    return raw.get("seed") if isinstance(raw, dict) else None


def ticket_list(row: LabExperimentRow) -> dict[str, Any]:
    """The raw ticket list `{seed, tickets, ...}`; the keys a runner added (`reserve`, `planner`, the facts of each ticket) are in
    it. Empty before the pick. `ticket_entries` is the stable view of it."""
    raw = json.loads(row.ticket_list_json or "[]")
    if isinstance(raw, dict):
        return raw
    return {"seed": None, "tickets": [{"ticket": int(i)} for i in raw]}


def _store(row: LabExperimentRow, seed: int | None, entries: list[dict[str, Any]], **more: Any) -> None:
    raw = ticket_list(row) if row.ticket_list_json not in ("", "[]") else {}
    row.ticket_list_json = json.dumps({**{k: v for k, v in raw.items() if k not in ("seed", "tickets")}, **more, "seed": seed, "tickets": entries})


def ticket_uses(engine: Engine, repo: str) -> dict[int, dict[str, int]]:
    """{ticket: {"explore": n, "trial": n}}: how often each old ticket was used, derived from the experiments."""
    out: dict[int, dict[str, int]] = {}
    for r in _rows(engine, repo):
        if r.step == OWN_STEP:  # the "tickets" of a bring-your-own test are its cases, not old tickets
            continue
        for e in ticket_entries(r):
            use = out.setdefault(e["ticket"], {"explore": 0, "trial": 0})
            use[e["use"] if e["use"] in use else r.mode] += 1
    return out


def _excluded(rows: list[LabExperimentRow], row: LabExperimentRow) -> set[int]:
    taken: set[int] = set()
    for r in rows:
        if r.id == row.id or r.step == OWN_STEP:
            continue
        related = row.replicates is not None and (r.id == row.replicates or r.replicates == row.replicates)
        from_explore = row.source == f"explore:{r.id}"
        if related or from_explore:
            taken |= {e["ticket"] for e in ticket_entries(r)}
    return taken


def excluded_tickets(engine: Engine, row: LabExperimentRow) -> set[int]:
    """Tickets the experiment may not use: those of its original and of the other replications of it, and those seen in the
    Explore it came from (`source: explore:ID`)."""
    return _excluded(_rows(engine, row.repo), row)


def set_tickets(
    engine: Engine, experiment_id: int, tickets: list[int], *, seed: int | None = None, runs: dict[int, int] | None = None,
    reserve: list[int] | None = None, extra: dict[int, dict[str, Any]] | None = None, planner: dict[str, Any] | None = None,
    reserve_runs: dict[int, int] | None = None,
) -> LabExperimentRow:
    """The tickets code picked, once, while running (with the seed and the run of each). A replication may not share a ticket
    with its original or with another replication of it, and a Trial may not use a ticket its Explore saw. Only code calls
    this (no route).

    A runner may also store `reserve` (tickets that take the place of one that is left out, with their `reserve_runs`), the
    facts of each ticket as `extra[ticket]` (kept inside its entry) and what it pinned as `planner`; none of it counts as used
    until a reserve takes a place (`replace_ticket`)."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None:
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        if row.state not in ("running", "paused"):
            raise refusal(409, f"experiment {experiment_id} is {row.state}: tickets are picked while it runs", f"mifal lab show {experiment_id}")
        if ticket_entries(row):
            raise refusal(409, f"experiment {experiment_id} already has its tickets", "the list is fixed once picked")
        if len(set(tickets)) != len(tickets) or len(tickets) != row.tickets:
            raise refusal(422, f"the list needs {row.tickets} different tickets", "pick the number the plan says")
        spare = list(reserve or [])
        if set(spare) & set(tickets) or len(set(spare)) != len(spare):
            raise refusal(422, "a reserve ticket is also in the list", "the reserve holds other tickets")
        shared = sorted(_excluded(list(s.exec(select(LabExperimentRow).where(LabExperimentRow.repo == row.repo)).all()), row) & set(tickets + spare))
        if shared:
            raise refusal(422, f"tickets {', '.join(map(str, shared))} were used by the original, another replication or the Explore of this experiment",
                          "a replication needs other tickets")
        facts = extra or {}
        more: dict[str, Any] = {}
        if spare:
            more["reserve"] = [{"ticket": t, "run": (reserve_runs or {}).get(t), "use": row.mode, **facts.get(t, {})} for t in spare]
        if planner is not None:
            more["planner"] = planner
        _store(row, seed, [{"ticket": t, "run": (runs or {}).get(t), "use": row.mode, **facts.get(t, {})} for t in tickets], **more)
        row.updated = _now()
        s.add(row)
        _event(s, experiment_id, "tickets", "lab", note=f"{len(tickets)} tickets")
        s.commit()
        s.refresh(row)
        return row


def replace_ticket(engine: Engine, experiment_id: int, ticket: int, reason: str) -> dict[str, Any] | None:
    """A ticket is left out (a side failed twice): it stays in the list marked with its `reason`, and the first reserve takes
    its place at the end of the list. A reserve ticket that the original, another replication or the Explore it came from holds
    meanwhile is dropped, not used. Returns the ticket that came in, or None when no reserve is left. Idempotent for a ticket
    already left out. Only code calls this (no route)."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None:
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        if row.state not in ("running", "paused"):
            raise refusal(409, f"experiment {experiment_id} is {row.state}: no ticket can be replaced", f"mifal lab show {experiment_id}")
        raw = ticket_list(row)
        entries = raw.get("tickets") or []
        mine = next((e for e in entries if isinstance(e, dict) and e.get("ticket") == ticket), None)
        if mine is None:
            raise refusal(404, f"ticket {ticket} is not in experiment {experiment_id}", f"mifal lab show {experiment_id}")
        if mine.get("left_out"):
            return None
        mine["left_out"] = reason
        # a reserve ticket is in no list until it takes a place, so another replication may have picked it meanwhile
        blocked = _excluded(list(s.exec(select(LabExperimentRow).where(LabExperimentRow.repo == row.repo)).all()), row)
        spare = [e for e in raw.get("reserve") or [] if e.get("ticket") not in blocked]
        taken = spare.pop(0) if spare else None
        if taken is not None:
            entries.append(taken)
        _store(row, raw.get("seed"), entries, reserve=spare)
        row.updated = _now()
        s.add(row)
        _event(s, experiment_id, "ticket", "lab", note=f"ticket {ticket} left out: {reason}" + (f"; ticket {taken['ticket']} takes its place" if taken else ""))
        s.commit()
        return taken


def mark_seen(engine: Engine, experiment_id: int, ticket: int, run: int | None = None) -> LabExperimentRow:
    """A running Explore opened an old ticket: remember it, so a Trial that came from it leaves the ticket out. Idempotent;
    a Trial's tickets come from the pick only."""
    with _LOCK, Session(engine) as s:
        row = s.get(LabExperimentRow, experiment_id)
        if row is None:
            raise refusal(404, f"no experiment {experiment_id}", "mifal lab list")
        if row.mode != "explore":
            raise refusal(409, f"experiment {experiment_id} is a Trial: its tickets come from the pick", f"mifal lab show {experiment_id}")
        if row.state != "running":
            raise refusal(409, f"experiment {experiment_id} is {row.state}: only a running Explore sees tickets", f"mifal lab show {experiment_id}")
        entries = ticket_entries(row)
        if any(e["ticket"] == ticket for e in entries):
            return row
        _store(row, ticket_seed(row), [*entries, {"ticket": ticket, "run": run, "use": "explore"}])
        row.updated = _now()
        s.add(row)
        s.commit()
        s.refresh(row)
        return row


def decide(engine: Engine, repo: str, experiment_id: int, decision: Any, note: Any, who: str) -> tuple[LabExperimentRow, list[str]]:
    """counted -> decided, with an optional note. Adopting a `clear` Trial that no replication confirmed warns and still works."""
    if decision not in DECISIONS:
        raise _bad(f"decision must be one of {', '.join(DECISIONS)}", "use adopted, rejected or new_experiment")
    if note is not None and not isinstance(note, str):
        raise _bad("the note of a decision must be text", "write the note as text, or leave it out")
    text = (note or "").strip()  # #1422: the note is optional; a missing or blank one is stored as an empty note
    row = get_row(engine, experiment_id, repo)
    if row.mode == "explore":
        raise refusal(409, f"experiment {row.id} is an Explore: it has no verdict, so there is nothing to decide", f"mifal lab show {row.id}; the Trials it drafted are decided on their own")
    warnings: list[str] = []
    if decision == "adopted" and row.verdict == "clear" and row.mode == "trial" and replication_of(engine, row) != "confirmed":
        warnings.append("This result is not confirmed by a replication. It is adopted anyway: the decision is yours.")
    moved = _move(engine, experiment_id, "decided", who, note=f"{decision}: {text}" if text else decision, decision=decision, decision_note=text)
    return moved, warnings


def new_version(engine: Engine, repo: str, experiment_id: int, who: str) -> LabExperimentRow:
    """A new draft with the same plan and the next version that points to the old one, which stays as it was."""
    old = get_row(engine, experiment_id, repo)
    if old.state == "draft":
        raise refusal(409, f"experiment {old.id} is a draft: edit it", f"mifal lab edit {old.id} --file <file>")
    if old.replicates is not None:
        raise refusal(409, f"experiment {old.id} is a replication: its plan is its original's", f"mifal lab new --replicates {old.replicates}")
    with _LOCK:
        if any(r.previous_id == old.id for r in _rows(engine, old.repo)):
            raise refusal(409, f"experiment {old.id} already has a newer version", "mifal lab list")
        row = LabExperimentRow(repo=old.repo, created=_now(), updated=_now(), version=old.version + 1, previous_id=old.id, self_check=old.self_check)
        _apply(row, plan_of(old))
        with Session(engine) as s:
            s.add(row)
            s.flush()
            _event(s, row.id or 0, "created", who, note=f"version {row.version} of experiment {old.id}", to_state="draft")
            s.commit()
            s.refresh(row)
    return row


# -- what the loop reads -----------------------------------------------------------------------------------------


def live_rows(engine: Engine) -> list[LabExperimentRow]:
    """The experiments the loop looks after (`running` or `paused`), the one approved first coming first. One query."""
    with Session(engine) as s:
        return list(s.exec(select(LabExperimentRow).where(col(LabExperimentRow.state).in_(("running", "paused")))
                           .order_by(col(LabExperimentRow.locked_at), col(LabExperimentRow.id))).all())


def loop_rows(engine: Engine) -> tuple[list[LabExperimentRow], list[LabExperimentRow]]:
    """What the loop looks at, in one query: (the live rows as `live_rows`, the Explores that were approved, are stopped and have no
    outcome yet (#1464): the loop hands over what they collected). Once the outcome is written a row no longer matches."""
    stopped = and_(LabExperimentRow.mode == "explore", LabExperimentRow.state == "stopped", col(LabExperimentRow.locked_at).is_not(None),
                   col(LabExperimentRow.result_json).in_(("null", "")))
    with Session(engine) as s:
        rows = list(s.exec(select(LabExperimentRow).where(or_(col(LabExperimentRow.state).in_(("running", "paused")), stopped))
                           .order_by(col(LabExperimentRow.locked_at), col(LabExperimentRow.id))).all())
    return [r for r in rows if r.state != "stopped"], [r for r in rows if r.state == "stopped"]


def budget_reason(row: LabExperimentRow, summary: dict[str, Any], max_usd: float) -> str:
    """Why the next job cannot start for lack of money, with the amounts and what the owner can do. Running out of money
    is no evidence about the hypothesis, so the experiment waits (paused) and never ends as `not_proven`."""
    b = summary["budget"] or {}
    used = float(b.get("spent_usd", 0.0)) + float(b.get("held_usd", 0.0))
    text = (f"the budget cannot pay for the next job: ${used:.2f} of ${row.budget_usd or 0.0:.2f} is used, "
            f"${float(b.get('left_usd', 0.0)):.2f} left, and the next job needs up to ${max_usd:.2f}.")
    if (row.budget_usd or 0.0) >= BUDGET_MAX_USD - 1e-9:
        return f"{text} The budget is already at the maximum of ${BUDGET_MAX_USD:g}, so the experiment can only be stopped."
    if row.replicates is not None:
        return (f"{text} Stop it, or start a new replication with a larger budget (mifal lab new --replicates {row.replicates}). "
                "A new replication starts from the beginning, so its jobs run and cost again.")
    return (f"{text} Stop it, or make a new version with a larger budget (mifal lab edit {row.id} --new-version). "
            "A new version starts from the beginning, so its jobs run and cost again.")
