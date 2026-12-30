# The Lab (#1384, contract of #1385)

The Lab tests changes to mifal itself on old tickets, so the owner decides with numbers and not with a feeling. This page is
the contract every Lab ticket builds on. Toggle: `mifal-1384-lab` (off by default). Off: every route answers 404
`reason: feature_off`, every `mifal lab` command says how to turn it on, and nothing runs.

#1385 holds the contract, the record, the states, the lock, the API and the CLI. #1386 adds the budget, the gate that lets the Lab
run only when no real ticket needs Claude, and the loop that runs the jobs. #1387 adds the bench. #1388 adds the first runner, the
**Trial of the Planner** (below). Approving a plan needs a runner for its mode and step; the other runners come later.

## Two modes

- **Trial**: code runs a locked plan on old tickets, counts, and gives the verdict. Only a Trial is proof (*confirmatory research*).
- **Explore**: an agent works freely in its own Docker box and hands over a report and drafts of Trials (*exploratory research*).

The one who plays never judges: the agent that works on a side never counts, and the code that counts never plays.

## What the Lab may never do

- touch a real ticket, branch, PR, the brain or the settings;
- start an experiment that the owner did not approve (approve, stop and decide are refused inside a mifal agent: 403 `agent_refused`, CLI exit 5);
- go over its budget;
- change a locked plan;
- let the agent that answers a question (#1462) submit, approve or start anything: it only writes a draft in a fixed format.

## The record

Two tables in the repo database, `lab_experiments` and `lab_events` (added next to the old ones, which do not change). Lists and
objects are JSON columns.

| Field | Meaning |
|---|---|
| `id`, `repo`, `mode` | `trial` or `explore` |
| `question` | plain words, ends with a question mark |
| `source` | `owner`, a challenge id, or `explore:ID` (the Explore a Trial came from, #1387) |
| `background`, `background_refs` | what is already known, and where from: experiments, runs, tickets or links. "Nothing known" is allowed, but it must be written |
| `h1`, `h0` | research hypothesis and null hypothesis |
| `replicates` | the experiment that this one repeats, or empty |
| `other_explanations` | what else could explain a difference |
| `change` | what differs: `{field, a, b}`, for example the Planner's model and effort. Exactly one named change |
| `step` | what is replayed: `planner` in this part |
| `main_measure`, `side_measures` | one main measure; the others explain and never decide |
| `min_difference` | the smallest difference worth having |
| `tickets`, `looks` | how many tickets (10 to 60) and after how many to look (10, 20 or 30) |
| `budget_usd` | above 0, at most 100 |
| `state`, `stop_reason`, `verdict`, `result`, `decision` | see below |
| `version`, `previous_id`, `locked_at`, `plan_hash` | the lock |
| `created`, `updated`, and the event list | times, and who did what |

A `change` is one object. `field` is a lowercase word (`planner_model`); each side is a word or a flat set of settings
(`{model: opus, effort: high}`). Two equal sides, a list of changes, a `changes` key or any other key are refused. The main
measure may not also be a side measure.

A partial draft may be saved; every value given is checked at once. A draft is **complete** when it has: background, both
hypotheses, one change with two different sides, one main measure, tickets and a budget (and a question). An Explore draft needs
only the question, background and budget. The error names every missing field at once, at submit and again at approve.

## States and who moves them

`draft` → `waiting` (for the owner) → `running` ⇄ `paused` → `counted` → `decided`. `stopped` from `waiting`, `running` or
`paused`. Every other move is refused (409). `counted` comes only from `running`; `decided` and `stopped` are final.

| Move | Who |
|---|---|
| draft → waiting (`mifal lab edit ID --submit`) | a person or an agent, when the draft is complete |
| waiting → running (`approve`) | a person only; locks the plan |
| "does not wait for tickets" on or off (`approve --no-wait`, `no-wait ID [--off]`) | a person only; only while running or paused |
| running ⇄ paused, running → counted | code only: the loop `mifal-lab` (see "The gate") |
| waiting / running / paused → stopped (`stop --reason`) | a person only |
| counted → decided (`decide adopted\|rejected\|new_experiment --note`) | a person only |

If the runner cannot start after approval, the experiment goes to `stopped` (final) with the reason kept; it never stays `waiting`
with a lock.

## The lock

Approving fixes the plan: `plan_hash` is a hash of every plan field and is set in the same update that starts the experiment.
After that, and also while it waits, no route and no command can change a plan field. "Change" (`mifal lab edit ID --new-version`)
makes a new draft with the next `version` that points to the old one with `previous_id`; the old record stays as it was. A record can have only one newer version: a second `--new-version` on it is refused (409).

## Earlier experiments

A draft shows by itself every earlier experiment in this repo on the same step and the same kind of change (the same
`change.field`), with its verdict. Those that ended `not_proven`, `worse` or `stopped`, and drafts, are listed too, so failed
attempts do not disappear.

## How a Trial is fair

- **One change.** Both sides are the same in everything else.
- **Both sides run now**, with today's models and tools. The original run is never a side.
- **Both sides of a ticket run in random order**, and are compared per ticket (a paired design).
- **Looks only after 10, 20 and 30 tickets**, with corrected limits, so peeking does not make a false result likely.
- **Code picks the tickets.** A ticket used to find a hypothesis can not be used to prove it.
- **Tickets first**: the Lab gives way to real tickets (see "The gate").
- **Background first**: what is already known is written down before the hypothesis.

## The verdicts

Code decides, never an agent (`server/src/mifal/lab_verdict.py`: no model, no database, no clock; the same input and seed give the
same answer). For each ticket the Lab takes the main measure for A and for B (higher is better) and the difference B - A.

**The test.** A paired sign-flip test on those differences, two-sided: it flips the sign of each difference in every possible way
(all patterns up to 14 tickets, 20,000 seeded random ones above) and asks how often the flipped total is as far from zero as the
real one. That share is `p`. Tickets where A and B are equal stay in, as 0. Swapping A and B keeps `p` and turns the sign.

**The limits.** Looking often and stopping at a good moment is how false results are made, so early looks are stricter. For looks
after 10, 20 and 30 tickets the limits on `p` are **0.005, 0.014 and 0.04**. In 15,000 simulated Trials without a real difference
these called 4.7% different; 0.05 at every look called 11.0% different. Other plans (1 to 4 looks, the end of the plan counts as
one) use a row of the table `LIMITS` in the code: 0.05; 0.01 and 0.045; 0.005, 0.014 and 0.04; 0.001, 0.005, 0.014 and 0.04. Each
row adds up to at most 0.06 and a simulation of 2,000 Trials without a difference keeps each under 6%. The Lab only tests when the
number of finished tickets equals a planned look (or the end); in between it says "go on" and gives no `p`.

**The table**, checked in this order (examples: 10 tickets, smallest difference worth having 0.1, limit 0.05):

| Verdict | When | Example |
|---|---|---|
| `clear` | `p` is under the limit, B is better, and the mean difference is at least the smallest worth having | differences of +0.3 and +0.2 on every ticket: mean +0.25, p 0.002 |
| `worse` | `p` is under the limit and B is worse | the same with the signs turned: mean -0.25, p 0.002 |
| `leaning` | at the last look: B is better with `p` under the limit but by less than the smallest worth having, or `p` is under 0.20 without passing. It says which way it leans | differences of +0.05 and +0.04: p 0.002 but mean +0.045 only, so `leaning` towards B |
| `no_difference_seen` | at the last look: the whole 90% range of the mean difference lies within ± the smallest worth having | differences between -0.02 and +0.02: mean 0, range -0.007 to +0.007 |
| `not_proven` | everything else | mean +0.04 with range -0.14 to +0.22 and p 0.76: the Lab could not tell |

**"Not proven" is not "no difference".** Only `no_difference_seen` says that the Lab looked at enough tickets and saw none worth having.
The mean difference comes with a 90% range (a t interval). The blind judge, later, can lower a verdict to `leaning` and never raise one.

**Stopping early.** At the first and second look the Trial stops with `clear` or `worse`, or when it is hopeless: if a true
difference of the smallest size in the tickets still to come would lead to `clear` in fewer than 1 of 10 seeded simulations. A
hopeless Trial gets its verdict from the same table, and the reason says that it stopped early. Example: 30 tickets with looks at
10, 20 and 30; after 10 the mean is +0.01 with range -0.18 to +0.20, so a real +0.1 in the other 20 would rarely show: stop, `not_proven`.

**What a plan can show.** `power(tickets, min_difference, spread)` says how likely a real difference is found: in simulated
Trials with a real difference, how often `p` passes the limit of some look in B's favour. For 30 tickets and the spread 0.29 of
`file_match` (the chance of finding it, *statistical power*) a real difference of 0.10 is found in about 40% of Trials, 0.15 in about 75% and 0.20 in about 94% (the Lab's own
earlier simulation gave 38%, 69% and 90%). `mifal lab show` prints it for a draft or a plan waiting for approval. The word `clear`
also needs the mean to reach the smallest difference, so `clear` is rarer than "found".

The Lab never says that the null hypothesis is true.

## One Trial is not the last word

A result can be repeated on other tickets (a *replication*): `mifal lab new --replicates ID` makes a draft with the same plan as a
counted Trial. Its plan fields cannot be changed, except the budget. It needs approval and money of its own. The store refuses a
ticket list that shares a ticket with the original or with another replication of it. The original then shows one of:

- `not_repeated`;
- `confirmed`: the newest finished replication has the same verdict, `clear` or `worse`;
- `not_confirmed`: it has any other verdict.

This is computed when the record is read; nothing is written to the original. Both results stay visible and are never added
together. A replication cannot be replicated and has no new version of its own. Deciding `adopted` on a `clear` Trial that is
not `confirmed` prints a warning and works anyway: the owner decides.

## Budget

Each experiment has its own `budget_usd` (above 0, at most 100). The Challenger's weekly cap is separate and stays as it is.

The ledger is the table `lab_spend`: time, experiment, job, status (`reserved`, `booked`, `released`), amount and billing (`api`,
or `subscription`, where the amount is a measure and not a bill). It works like the Challenger's:

- a job **reserves** its maximum (`max_usd`) before it starts, with one conditional `INSERT`, so two jobs that reserve at the same
  moment cannot pass the budget together, also across threads and processes;
- when it ends it **books** its real cost (a cost above the maximum is booked in full: the ledger shows what was spent, and the next
  job is then refused);
- the rest is **released**. A job that is cut off (stop, shutdown, usage limit) releases the whole reservation and is `open` again; a
  cost its runner already reported stays as a `booked` line of its own, so repeated restarts cannot hide real spending.

The jobs are the table `lab_jobs` (`open`, `running`, `done`, `failed`), unique on the experiment and a `key` that the runner names.
A job and its ledger row change in **one transaction**, so a crash cannot separate them. A job that is `done` never runs twice.
A job that fails with an error is kept as `failed` with its error and is not retried by the loop; when its cost is unknown the whole
maximum is booked, so a broken job cannot spend the budget in a loop. The runner may plan a new job under another key.

**When the budget cannot pay for the next job**, the experiment stays `paused` with the amounts in its reason (used, left and the
next job's maximum), until the owner stops it or makes a new version with a larger budget. A new version starts from the beginning,
so its jobs run and cost again. At the maximum of 100 the reason says that the experiment can only be stopped; a replication, which
cannot have a new version, is told to start a new replication. Running out of money is no evidence about the hypothesis: the Lab never
ends an experiment as `not_proven` for it.

## The gate

`may_start(experiment)` answers yes, or no with a code and a reason in plain words. The Lab uses the same Claude login as the real
tickets, so it shares their usage limit, and it gives way. The answer is no when, in this order:

| Code | The Lab waits because |
|---|---|
| `usage_limit` | the usage limit is in effect, or it is over but the real runs that waited for it have not started again (a ticket that is being resumed counts as waiting). mifal only knows when the limit is hit; it does not read how full the window is |
| `ticket` | a ticket is running, or is queued and could start **now**, in **any** repo of this mifal; or the merge stage of a ticket has its Coder at work (resolving conflicts, or fixing tests after a rebase); or mifal just started and is still reading the tickets |
| `hours` | now is outside `lab.hours` |
| `experiment` | another experiment has a job in flight, or is `running` and was approved earlier, in any repo (a paused or stopped one does not block the others, so two approved experiments cannot wait for each other) |
| `budget` | the money left cannot cover the next job's maximum (see "Budget") |

One more code is not a gate answer (#1572): `error`. An error in the plan or the finish of one experiment (a git or disk error, a broken runner) is caught for
that experiment alone, so the others go on. It is tried again after 30 seconds; after **three failures in a row** it is `paused` with the code `error` and
the error as the reason (`3 tries in a row failed: ...`, redacted). A paused `error` experiment is tried again every 5 minutes and goes on by itself when
the error is gone; stop it if it stays. An error that passes by itself within three tries pauses nothing. Contract: `docs/api/1572-lab-error-pause/openapi.yaml`.

A ticket that only waits (for its blocker, for the owner, for a merge, or for CI or its turn in the merge stage) does not count, and neither does the queue of a paused
repo: otherwise one waiting ticket would stop the Lab for days. "Could start now" is the scheduler's own rule, in one method that both
use, so the two cannot disagree. A ticket's explore run is named as such.

### Run anyway: `--no-wait` (#1409)

On a day with many tickets an experiment can wait for hours. A person can set **one experiment** to not wait for tickets: at
approval (`mifal lab approve ID --no-wait`) or later while it is `running` or `paused` (`mifal lab no-wait ID`, and
`mifal lab no-wait ID --off` to wait again). It is off by default, and a new version or a replication starts with it off.
A change counts from the next job on: a job that runs finishes, and a paused experiment goes on at the next look of the loop.

It skips **only** the `ticket` reason. `usage_limit` still waits, also for the tickets the limit paused (they start again first,
also when a resumed run is still queued for a free slot); `hours`, `experiment` (one job at a time) and `budget` stay as they are.
Both commands say: "This experiment now shares your Claude usage limit with running tickets. If the limit is reached, tickets
pause too." The option is not part of the plan (`plan_hash` does not move); a `no_wait` event in the list says who switched it,
and when. `mifal lab show` and `mifal lab list` say "does not wait for tickets", also with `--json` (`no_wait`). An agent is refused.

## Hours

The global setting `lab.hours` says when the Lab may start a job: local time of this machine, `HH:MM-HH:MM`, the start included and
the end excluded, **may go over midnight** (`23:00-07:00` is the night), empty means always. It is set through `GET` and `PUT
/api/settings`; the page of settings has no field for it yet, but saving that page keeps the value. Next to it sits `lab.pdf_dir`, the default
folder of `mifal lab pdf` (see "Export to PDF"), which does have a field on the Settings page ("Lab PDF folder"). `PUT` takes the **whole** object:
read it with `GET`, change `lab.hours`, and send everything back (a body with only `lab` sets every other setting back to its
default). Anything else than an empty value or two different, real times is refused: `error: lab.hours is not a time range. next: ...`.

The hours only decide when a job **starts**. A job that is running when the hours end finishes.

## The loop

`mifal-lab` is an engine loop like the others (`LOOPS["lab"]`). Every few seconds it takes the experiments that are `running` or
`paused` (one cheap read; with none, or with the toggle off, it does nothing else, so real tickets are never slowed by it). For the
experiment approved first it asks the runner for the next job (`plan`), asks the gate, and hands **one** job at a time to the
runner. `running` becomes `paused` with the gate's code and reason, and goes on by itself when the reason is gone; a reason that
changes (ticket #12, then #13) is stored with no new event. When no job is open and the runner plans none, the runner's `finish`
gives the verdict and the experiment is `counted`.

A job that is already running finishes when a ticket arrives; no new one starts until the ticket is done.

## The runner

A runner is one object for one mode and step (`lab.RUNNERS[(mode, step)]`, interface `LabRunner` in `lab_runner.py`):

- `start(engine, row)`: a quick check at approval; raising stops the experiment, with the reason;
- `plan(engine, row, jobs)`: the jobs still to do, `JobSpec(key, title, max_usd, payload)`; empty means no more. Quick and free;
- `run(job, ctx)`: does one job and returns `JobResult(result, cost_usd, billing)`. It stays under `max_usd`, ends within 5 seconds of
  a cancel, leaves no process behind, and can run again from its start. `ctx.report_cost(usd)` tells the loop what it spent so far.
  It raises `LabUsageLimited` when Claude refuses it with the usage limit;
- `finish(engine, row, jobs)`: the verdict and the result once every job is done. Quick and free.

Three more hooks are optional (found with `getattr`, so a small runner needs none): `check(row)`, called when the plan is submitted, may
refuse it with a 422 `LabError`; `async prepare(rt, row)`, called before `plan` when no job is open, may pick the tickets. `plan` and `prepare`
may raise `LabStop(reason)`: the loop then moves the experiment to `stopped` with that reason (no job is open, so no money is held).
`resize(rt, row, job)` (#1464), called before the gate for an open job, returns `(max_usd, None)`: the most the job may cost now (a job that was
given back asks for what is left), or `(None, result)`: nothing is left to pay it, the job is `done` at no cost with `result`, and the experiment
concludes.

## Stop and restart

- **Stop** (`mifal lab stop`) ends the running job within a few seconds: the loop reads the state every second, cancels the job, and
  gives it 5 seconds to end. Its reservation is released and the job is `open`. Whatever the job returns after a cancel is thrown
  away, so a cancelled job is never booked as done. A job that does not end is logged, and no other job starts while it is alive.
- **Turning the toggle off** while a job runs does the same, and the job runs again when the toggle is on.
- **A shutdown of mifal** does not wait for a job: it is cancelled, its reservation is released, and after the start it runs again,
  from its start, with the same key. A job that a killed process left `running` is given back at the next start.
- **An error while the job is watched or booked** (a read that fails, a result that cannot be stored, an unknown billing) leaves no
  reservation open: a job whose watch failed is cut off and open again; one whose result cannot be booked is `failed` with the
  whole maximum booked, and is not run again.
- **The usage limit** hitting a job releases it the same way and starts the limit window; the job runs again after the window.

## What you see

`mifal lab show ID` prints the state with its reason (`paused: ticket #12 is running`), the money (`budget: $40, used $12.30 (measured
on the subscription, not a bill), held $2, left $25.70`) and the jobs (`jobs: 6 done, 1 running, 13 open`, and the failed ones with
their error). `mifal lab list` shows the reason after `paused`. The API has the same: `pause_code`, `pause_reason`, `budget` and
`jobs` on an experiment (contract: `docs/api/1386-lab-budget/openapi.yaml`).

## The count of experiments

`mifal lab list` and the API give the number of counted Trials (self-checks, drafts and stopped ones left out), how many ended
`clear` or `worse`, and how many false results to expect if no real difference existed: 5% of the counted Trials, with one
decimal (0 gives 0.0, 1 gives 0.1, 20 gives 1.0; half up). Example:

> 20 Trials counted, 4 with a difference. Expected false results: 1.0. If nothing really differed, about 1 in 20 Trials would still show a difference by chance.

The 5% counts Trials where nothing really differed, not positive results: it does not say that 1 in 20 of the positive results is false.

For the page (#1418) the count also has `chance_text`, the same in plain words, written by the server so that the page never computes it: empty
for 0 counted, `1 Trial counted. By chance alone, about 1 in 20 Trials shows a difference that is not real.` for 1, `7 Trials counted. By
chance alone, expect 0 or 1 of them to show a difference that is not real.` for 2 to 19, and from 20 on `63 Trials counted. By chance alone,
expect about 3 of them ...` (5% of the counted, half up, whole numbers). `text` stays as it is: the CLI prints it.

## Glossary

Fields, commands and screens use the plain word; this page, the help texts and `mifal lab show` give the scientific one next to it.

| Plain word | In science |
|---|---|
| research hypothesis (`h1`) | research or alternative hypothesis, H1 |
| null hypothesis (`h0`) | null hypothesis, H0 |
| background | literature review, prior evidence |
| the one change | independent variable |
| main measure | dependent variable, primary outcome |
| side measures | secondary outcomes |
| other explanations | confounders |
| the locked plan | pre-registration |
| Explore / Trial | exploratory / confirmatory research |
| both sides on the same ticket, in random order | paired design, randomization |
| number of tickets, `power` | sample size, statistical power |
| smallest difference worth having | minimum effect of interest |
| looks | interim analyses, with corrected limits |
| 90% range | confidence interval |
| same against same / good against bad | negative control / positive control |
| the judge that doesn't know the model | blinding |
| repeat on other tickets | replication |

## The bench (#1387)

The bench says which old tickets a Planner Trial can replay, draws a fair set of them by code, and gives one ticket a copy of the
repo that holds nothing newer than the ticket. No agent runs here: the Trial of the Planner calls these functions.

**The pool** (`mifal.lab_bench`). One entry per ticket: its newest run that succeeded, whose Planner's `prompt.md` and `planner.json`
(with `files`) are saved, whose start commit is still in the repo and whose merged change is known. An entry has the ticket and run,
the start commit, the merge commit, the planned and the merged code files, the size (1-3, 4-8, 9 or more code files) and the area
(server, web, both). What a code file is comes from one function, `mifal.code_files.is_code_file`, the rule of the Planner comparison on
the dashboard: tests, docs, lock files and generated files are not code. Every other run is counted under one reason: `not_succeeded`,
`other_kind` (a feedback, review or verify run), `no_prompt`, `no_plan_files`, `not_a_fresh_start`, `start_commit_missing`,
`unknown_merge`, `already_in_start`, `no_code_files` or `older_run`.

Two traps in the run records. `run.json`'s `base_sha` is not always where the Planner started (the executor moves it when it merges main
into the branch), so the start commit is the one the Planner's own prompt names in "The worktree". A continued branch started with earlier
work in the worktree (the same section shows a non-empty real diff): a copy at the start commit would not be what that Planner saw, so the
run is left out. The merge commit is found in the local first-parent history of the base branch by the PR number at the end of the subject
(`(#N)` or `Merge pull request #N`); a merge without a PR number is `unknown_merge`. No GitHub call is made.

**The pick.** Code picks, nobody names a ticket. A seeded random draw, spread over size and area as in the pool (largest remainder, so a
group is never asked for more than it has), the least-used tickets first, and a draw from the newest `2 x needed` tickets of a group's
tier, so the seed matters and newer runs come first. The seed and the list are stored with the locked plan in `ticket_list_json` as
`{seed, tickets: [{ticket, run, use}]}`; `use` is `explore` or `trial`. A ticket seen in the Explore a Trial came from is left out
(`source: explore:ID`, an Explore of the same repo), and a replication leaves out every ticket of the original and of its other
replications. When too few are left the error says both numbers: `only 12 old tickets are left and the plan needs 20`.

**The clean copy** (`mifal.lab_copy`). For one ticket, a fresh repo in a temporary folder that holds the start commit and its history:
a pack of exactly what the start commit reaches, indexed in a new `git init`. No clone, no `alternates`, no remote, no other branches,
tags, notes or stashes, and nothing is written in the real repo. Every git call drops inherited `GIT_*` variables. The copy is checked
before it is handed out (the merge commit must not resolve) and removed when the job ends, also after a failure or a cancel. The
temporary folder carries a mark `.mifal-lab-copy.json`; at server start, while the Lab is on, `clean_up` removes only folders that have
the Lab's prefix and a valid mark, are owned by this user, and whose process is gone. The saved prompt is used as it was, brain notes
included, with the paths of the old worktree (and the old step folder) replaced by the copy (and a `step/` folder next to it, where the
replayed Planner writes `plan.md`).

**Closed doors** (`mifal.runtime.closed_doors`). A request with `closed_doors` set has one hook that denies by default: file tools reach
only the copy, a shell command must be proven read-only (`read_only_shell`), and everything else (web, `gh`, brain search, subagents,
connectors) is refused. A refused call is counted and the result says how many (`AgentResult.refused_calls`). This is a tool hook, not an
operating-system sandbox: it is enough for the read-only Planner; a bench for a Coder, which runs free shell commands, needs a real one.

`mifal lab bench` (`GET /api/repos/{repo}/lab/bench`, contract `docs/api/1387-lab-bench/openapi.yaml`) shows the pool per size and area,
how often tickets were used, and the counts of the runs left out per reason.

## The Trial of the Planner (#1388)

The first runner (`mifal.lab_trial.PlannerTrial`, mode `trial`, step `planner`) replays the Planner step of old tickets with two settings
and measures the plans. With it, "Sonnet at high effort or Opus at high effort for the Planner?" is answered from the command line.

**What runs.** For each picked ticket both sides, A and B, run in a seeded random order (stored with the ticket: `first`), each in its own
clean copy. A side gets the saved user prompt of the old Planner step (brain notes included; the old system prompt and a repair note are cut
off, the paths of the old worktree and step folder become the copy's, and the time limit is set to 20 minutes), today's Planner role, tools and
output format (`brief.planner_system_prompt`, `roles.planner_schema`), and the closed doors of the bench: no web, no `gh`, no brain search, no
shell command that is not read-only. The request goes through the normal `AgentRunner`, so models, costs and the usage limit work as for every
step. The two requests differ in the named change and in nothing else (a test compares them field by field). A side stops at 20 minutes or
$5; each job holds that maximum first (#1386). A question from the Planner is not answered: it is counted, and the plan it gave is used.

**The change** is one of the Planner's changes of the catalog (see "Blocks"): `planner_model`, `planner_effort`, `planner_model_effort` (both together, named as one change), `planner_brain_notes`, `planner_instructions` or `planner_turns` (see "Blocks"). A side is a word
(`opus`) or `{model, effort}`. A setting the field does not name is equal on both sides (or left to today's default on both). What the
sides leave out, the Planner agent file, its tools and turn limit are **pinned once at the pick** in `ticket_list_json`, with each ticket's bench
facts, so a change of settings during the Trial cannot make the sides unequal. Equal sides are refused (422) except in the self-check.

**The measure `file_match`** (`mifal.lab_match`), from 0 to 1. With P the planned code files and M the merged code files,
`file_match = 2 x |P and M| / (|P| + |M|)`. A rename in the merged change is two paths in M, the old one and the new one. Tests, docs, lock files
and generated files do not count on either side (`code_files.is_code_file`). A plan without code files gets 0. A directory or a glob in the
plan (the plan format allows them) stands for the code files it covers at the start commit and in the merged change, so a broad entry costs
precision. Side measures never decide: the share of merged files the plan named (`recall`), the share of planned files that were changed
(`precision`), cost, minutes, turns, questions and refused calls.

**It always prints this limit:** "File match only says whether the plan named the right files. It does not say whether the code that followed was
good. The merged files were written by following an older plan, so this measure leans to the kind of Planner that wrote it." (`limit_note`, in `mifal lab show` and the API.)

**Jobs and errors.** One job is one side, planned one at a time (`t<ticket>:<side>:<try>`), so a side that finished is kept after a restart and
the open one runs again from its start. A technical error (a crash, a timeout, no valid plan) fails the job and repeats that side once under a
new key; no repair retry runs inside a side. A second failure leaves the whole ticket out (with its reason), a seeded **reserve** ticket (one in
five of the plan, drawn with the pick, not counted as used until it takes a place) replaces it, and when more than 1 in 5 tickets is left out the
experiment stops with that reason (`LabStop`). A usage limit is not an error: the job goes back to `open`, no try is used, and it runs again when
the limit is over.

**Money.** A failure before the agent ran books 0. After the agent call the real cost is reported first. A failed call that says 0 although the
model did work books the job's maximum (the cost is unknown, as for a job the loop cannot read). Failed tries and left-out tickets stay in the
cost of the side. A job cut off by a stop or a restart reports no cost (the agent runner gives none until it ends): its hold is released.

**The looks.** After 10, 20 and 30 tickets (as the plan says) the runner calls the comparison (`lab_verdict.judge`, #1389) and goes on, or
stops with the verdict (`clear` or `worse`, or a hopeless remainder). In between it shows progress only (`progress`: tickets, counted, left out),
never a result; the plans and measures of a ticket can be read only when the Trial is `counted`, `decided` or `stopped` (409 before).

**The result** is in the record and in `mifal lab show ID` (`--json`): the verdict and its reason in a sentence, the counts ("better on 17,
worse on 8, equal on 5 of 30", better means side B), the mean difference with its 90% range, cost and time per side (failed tries included), the
tickets left out, and one row per ticket. `mifal lab show ID --ticket N` (`GET .../experiments/{id}/tickets/{n}`, contract
`docs/api/1388-lab-trial/openapi.yaml`) gives both plans of one ticket. The traces of the sides are kept under `.mifal/runtime/_lab/<experiment>/`.

**The estimate** (`mifal.lab_estimate`), shown before approval: for each side the average of the last 30 past Planner steps of this repo with
that model id and effort when there are at least 5, else the repo's Planner cost normalised to Sonnet times the price ratio of the models. It
says which one it used, and shows dollars and hours for both sides on every ticket. With no past Planner step it says there is no estimate.

**The self-check.** `mifal lab new --template same-against-same` (`POST` with `{template: "same-against-same", model?, effort?, tickets?, budget_usd?}`) makes a Trial
with two equal sides: by default Sonnet at high effort on both, 20 tickets, one look at 20, smallest difference 0.1, a budget of $60. The wizard (#1423)
sets the model, the effort, the tickets (10 to 60) and the budget; the one look is the largest of 10, 20 and 30 that fits the tickets, and the sides stay
equal. It is the only case where equal sides are allowed, it is marked (`self_check: same_against_same`), a draft of it can be edited in those four
fields and no other, it is not counted among the Trials and it is not repeated. It should end with `no_difference_seen`; honest noise of the model can also give `not_proven`.

**What it does not do.** A Trial writes no run record, ticket, event, brain note or board card, and nothing of it shows in the dashboard
totals or the Inbox. Images attached to design tickets are not replayed (the same for both sides). The Coder, the reviewers and the blind judge
are not here.

### Your first real Trial

You start it; nothing here runs without your approval, and every dollar is capped by the budget you set.

1. Turn on `mifal-1384-lab` on the Toggles page and look at the bench: `mifal lab bench`. You need as many usable tickets as the plan says, plus
   one in five (a reserve).
2. **Self-check first.** `mifal lab new --template same-against-same`, then `mifal lab show <id>`: it shows the estimate (about $48 for 20
   tickets at $1.20 a side, if you have the history). Send it (`mifal lab edit <id> --submit`), approve it (`mifal lab approve <id>`) and let it run
   in the Lab's hours. It should end with "no difference seen"; `not_proven` is possible, and a `clear` or `worse` result means chance or a fault in
   the Lab, so look at `mifal lab show <id> --ticket <n>` before you trust any other Trial.
3. **The question.** `mifal lab new --template > experiment.yaml` is Sonnet at high effort against Opus at high effort. Set `tickets: 30`,
   `looks: [10, 20, 30]`, `min_difference: 0.1` and a budget (the estimate tells you what to expect), then
   `mifal lab new --file experiment.yaml --dry-run`, again without `--dry-run`, `mifal lab edit <id> --submit` and `mifal lab approve <id>`.
4. Wait. `mifal lab show <id>` shows progress (counts only). The Trial may stop after 10 or 20 tickets with a verdict. When it ends, read the
   verdict, the range, the cost per side and the limit sentence, then decide (`mifal lab decide`). One Trial is not the last word: repeat a result
   you will act on (`mifal lab new --replicates <id>`).

## Your own test (#1465)

For a question that no block fits. You bring the test; the Lab brings the fairness: both sides, a random order, a locked plan and a
verdict by code. It is a Trial with `step: own`, written as a file (there is no form for it on the page; the page shows it like any
other Trial: question, commands, chart, cases, verdict). **No model is called**, so the budget is `$0` (the only Trial that may have
it). It still runs one job at a time and gives way to tickets, but it does not wait for the Claude usage limit: it uses none.

### What you write

`mifal lab new --template own > test.yaml` prints a working example that needs nothing but the box; `mifal lab new --file test.yaml`
saves it as a draft.

| field | meaning |
|---|---|
| `change: {field: own_command, a, b}` | command A and command B. Each runs once per case, in the box, in `/work/repo`. Two equal commands are allowed: that is the check of the test itself, and it should end with "no difference seen". |
| `own.cases` | a list of 10 to 60 names or file names (each at most 200 characters, one line), or `{repeat: 20}` (10 to 60 times). The case's name is in `$CASE`. |
| `own.score` | the text of a script (or `{file: score.sh}`, which the CLI reads once; the server stores the text). It gets the output folder as `$1` and `$OUT` and prints **one number**. |
| `own.unit`, `own.better` | the unit of the score and `higher` or `lower` is better. |
| `min_difference` | the smallest difference worth having, in that unit (needed). |
| `own.time_limit_s` | the time one command may take, 1 to 600 s (default 120). The score script has 60 s. |
| `own.commit` | the commit the copy of the repo is made at. Without it the current commit is written as a full hash when the draft is saved. |

The commands run with `CASE` (the case's name) and `OUT` (`/work/out`, the output folder) set. mifal adds `stdout.txt`, `stderr.txt` and
`seconds.txt` (the time of the command) to `OUT`; the command may write more files there.

### How it is fair, by code

- **Each side starts from the same fresh files**: a new copy of the repo at the one commit (no remote, nothing newer), in a new box.
- **The order of the sides is random, balanced** (as many cases start with A as with B) **and stored** with its seed in the record.
- **The score script is not told which side it scores.** It runs in a second, fresh box that holds the same copy of the repo and the
  output folder under the neutral name `/work/out`. The commands of the sides and their scripts are not in that box; the folder, the
  variables (`CASE`, `OUT`) and the arguments (`/work/out`) are the same for both sides. (What the command itself writes into `OUT`,
  and how long it took, is the data.)
- **It is locked.** The commands, the score script, the cases, the unit, the direction and the commit are in the plan hash. The
  file you wrote is read once; after approval a changed file changes nothing, and the runner refuses to start when the record no
  longer matches its hash.
- **Everything runs only in the box**, with all its rules (no network, no login, no host folder). Nothing of the test runs on the
  host. The approval shows both commands and the score script in full, with their newlines: who approves has to be able to read what runs.
- **Errors.** A command that exits with a non-zero code or runs out of time, output the box could not hand over whole (a file over
  50 MB, a binary file, more than 200 files), a score script that fails, and a score that is not exactly one finite number (empty,
  text, two numbers, `nan`) make the side an error. It is tried once more; then the case is left out with its reason. More than 1 in 5
  cases left out stops the Trial, as for the Planner. A command that leaves processes behind is no error: they are ended and the box is removed.
- **Docker.** While Docker is not running the experiment is `paused` with the code `docker` (and goes on by itself when it runs);
  no try is used up.

### Try it first: `mifal lab check ID`

Runs **one case** of a draft on both sides in the box (random order) and shows both outputs, both scores and any error. It gives no
verdict, calls no model, spends no money and approves nothing. For a list of names the case it tried is not used in the Trial (the list
then needs 10 more, so a list of exactly 10 needs one more name); with `{repeat: N}` an extra case runs and nothing is used up. A second check
repeats the same case. It is for a person only, and the Lab waits while it runs. It answers 503 `docker` when Docker is not running.

### Two examples

**Which of two scripts is faster.** The repo holds `scripts/old.sh` and `scripts/new.sh`:

```yaml
step: own
question: Is new.sh faster than old.sh?
change:
  field: own_command
  a: bash scripts/old.sh
  b: bash scripts/new.sh
own:
  cases: {repeat: 20}
  score: cat "$OUT/seconds.txt"
  unit: seconds
  better: lower
min_difference: 0.5
```

**Which of two search commands finds more.** The cases are the words to search for:

```yaml
step: own
question: Does a case-blind search find more files than an exact one?
change:
  field: own_command
  a: grep -rlw "$CASE" src || true
  b: grep -rliw "$CASE" src || true
own:
  cases: [parse, render, cache, queue, token, session, config, router, handler, schema]
  score: wc -l < "$OUT/stdout.txt"
  unit: files
  better: higher
min_difference: 1
```

(`|| true` because `grep` exits 1 when it finds nothing, and a non-zero exit is an error.)

### What makes a bad test

- **Noise bigger than the difference.** A time measured once on a busy machine moves by more than a small gain. Set `min_difference`
  well below the difference you expect, and run the same command on both sides first (the check of the test itself).
- **A command that exits non-zero on "nothing found"** (`grep`, `diff`, `test`): add `|| true`, or the case is left out.
- **A command that needs the network or a tool that is not in the box.** There is no network, and the box has what the image has
  (`node:22-bookworm`: bash, git, grep, awk, python3, node), not what is installed on your computer. Only the files of the commit are there:
  not your uncommitted changes, not `node_modules`, not `.env`.
- **A command that does not use the committed files**, so both sides do the same.
- **Binary or huge output**, and output that holds a secret (tokens are removed from what is kept).
- **A score that rewards the wrong thing**: a longer output, more lines, a bigger file. Read the score script as if it were the verdict.
- **Cases that are all alike.** Ten names of the same kind say nothing about the others; the verdict is about these cases only.

### API

`POST /api/repos/{repo}/lab/experiments` takes `step: own` with `change`, `own`, `min_difference`, `looks` and `budget_usd` (default `0`);
the server sets `main_measure: score` and `tickets` (the number of cases still to run), and refuses `tickets`, another `main_measure` and
`own.checked`. Every answer for one experiment carries `own` (null for every other experiment); `pause_code` may be `docker`.
`POST /{id}/check` runs one case of a draft (a person only; 409 when it is not an own draft, another check or a Lab job runs in any repo; 422 for an incomplete draft; 500 `box_failed` when Docker is fine but the box or the copy fails; 503
`docker`). `GET /{id}/tickets/{n}` of an own Trial gives `{ticket, case, first, left_out, a, b}` with `exit_code`, `score`, `error`,
`stdout`, `stderr`, `seconds` and `files` for each side. Contract: `docs/api/1465-lab-own/openapi.yaml`. An own Trial is not replicated
(`--new-version` runs it again), and its cases are not old tickets: they are left out of the bench counts.

Tests: `test_lab_own.py` (no Docker: the plan, the lock, the runner with a scripted box, the gate, the routes) and `test_lab_own_docker.py`
(job `lab-box`: B really better is `clear`, the same command on both sides is not, lower is better, a command that fails, hangs, prints
megabytes or leaves processes behind, bad scores, the score script cannot tell the side, `lab check`).

## Blocks (#1460)

The steps, the changes and the measures of the Lab are **blocks**, described in one place: `mifal.lab_blocks`. The Planner Trial, the
verdict, the CLI, the page and an agent read the same catalog, so a new block is small to add. A user cannot add a block by a file: blocks are
part of mifal's code (what a user may bring is a different matter, "bring your own").

- A **step** is what is replayed: an id, a plain name and one sentence. Today `planner`.
- A **change** is what is different between side A and side B: its step, a plain name, one sentence, the type of its value (`choice`,
  `number`, `text`, `on_off`), the allowed values (`values`, with a label for each; `open` when other values are accepted too, as a model id
  is), the settings of a side it names (`names`), the fields of the agent request that differ (`touches`), `parse` (a bare value of a side to
  its settings, or a `BlockError` that says what is wrong and what to do) and `apply` (the code that applies it to the request of one side).
  `combines` names the changes a combined one makes at once. One change per Trial stays the rule.
- A **measure** is what is counted: its step, a plain name, one sentence, the **unit**, the **direction** (`higher` or `lower` is better),
  the usual spread of the difference per ticket when it is known (the chance of finding a difference, `power`, needs it), its limit note ("what
  this does not say", always shown with the result) and `value`, which reads the number from what a side's job returned.

Today's blocks: the step `planner`; the changes `planner_model`, `planner_effort`, `planner_model_effort` and, since #1461, `planner_brain_notes`,
`planner_instructions` and `planner_turns`; the measures `file_match` and `right_files` (the same number under two names; unit `fraction`, higher is
better, spread 0.29) and, since #1461, `cost_usd`, `minutes` and `turns` (lower is better, no known spread). Their ids and the plan hashes of
stored experiments do not change.

### The Planner blocks of #1461

Each block answers one question that nobody could answer before. A plan names one change and one main measure; the wizard and a file write
the same plan.

| Block | Example question | Sides |
|---|---|---|
| `planner_brain_notes` | Do the brain notes help the Planner name the right files? | `true` (the saved prompt as it was) against `false` (the same prompt without the section "Brain briefing") |
| `planner_instructions` | Does the Planner plan better with the instructions of last month than with today's? | each side: `today` (the agent file now), `commit:<sha>` (the agent file at that commit) or `{file: path}` (a file you give) |
| `planner_turns` | Does a Planner that may take 20 turns plan as well as one that may take 40? | a whole number from 1 to 500 on each side |
| `cost_usd`, `minutes`, `turns` (measures) | Does Sonnet plan as well for less money? | the main measure; lower is better |
| `<number>/<number>` (a measure) | Is Opus cheaper for each right file it names? Write `main_measure: cost_usd/hits`. | one number divided by another |

**Brain notes.** The cut is made by `mifal.lab_brain`, never by the next heading alone, because a note has `##` and `###` headings of its own. The
section starts at the one line `## Brain briefing (what earlier runs learned about this repo)` and ends at a *known closing text* (the last
sentence `brief.brain_section` or `brain_pack.render` writes for a Planner) that is directly followed by a *known next heading* (a section
`build_brief` writes after the brain) or by the end. Exactly one such end, else the section "can't be found for sure". A ticket whose saved prompt
has no brain section, or one that can't be found for sure, is **not picked** for this change (the pool is cut before the draw and the reserve);
when too few are left, the Trial stops and says how many had no notes and how many were unsure. The two sides differ in the prompt only, by that
section. Other changes still use those tickets.

**Instructions.** The text of each side is read **when the draft is written** and stored in the change with its label (`instructions`: `today
(1a2b3c4d)`, `commit abc1234`, `file v2.md (5e6f7a8b)`), its `source`, its `ref` and its `text` (at most 32 KB), so `plan_hash` covers the text
and a later edit of the agent file changes nothing. The server never reads a path: the CLI (`{file: path}`, relative to the experiment file) and the
wizard (a file picked in the browser) send `{text, name}`. An empty text, an unknown commit, a path and two equal texts are refused (422). The
text replaces the Planner's role in the system prompt; the runtime rules, the tools and the output format are today's on both sides. The page and
`mifal lab show` do not print the texts as a setting; `mifal lab show ID --instructions` (`--json`) prints both.

**Turn limit.** The most turns a side may take. A side that **runs out of turns is a result**, not a technical error: it is not retried and the
ticket is not left out. It uses the plan the Planner gave before the limit, else no files (file match 0) and whatever `plan.md` holds, and its cost,
minutes and turns are the real ones (`hit_turn_limit: true`). Under any other change the same limit stays a technical error.

**Cost, minutes, turns and ratios.** The Trial already stored `cost_usd`, `minutes`, `turns`, `file_match`, `recall`, `precision` and the right
files (`hit`); they are the **numbers** (`GET /lab/blocks` lists them). A measure may divide one number by another, `top/bottom`, when the two have
opposite directions (a number that is better lower, one that is better higher): the ratio is better in the direction of the first. A ticket where
the divisor is 0 (for example a side that named no right file) **has no value**: it is left out with that reason ("cost per right file has no value:
side B has 0 right files"), no reserve takes its place and it does not count toward the 1 in 5 that stops a Trial. The final test is made on the
tickets that gave a value, with the last limit of the plan.

**A cheap bad plan must not look like a win.** For a measure of cost, minutes or turns, or a ratio of them, the result (and a stopped Trial) carries
`file_match_check {a, b, cheaper, text}`: the mean file match of both sides over every ticket with both sides finished. `text` says so when the
cheaper side was worse at it. The page (under the verdict) and the CLI always show both file matches next to the verdict. The chance to find a
difference (`power`) is shown only when the usual spread of the measure is known; the CLI says "not known yet" otherwise (the page does not show it).

**Higher is better inside.** The comparison (`lab_verdict.judge`) works with "higher is better". A measure where lower is better is turned
around there: the side with the smaller number is "better" in the counts ("better on 17" counts the sides with the smaller number), the
sentence, the verdict, the chart, the CLI and the PDF. What is stored and shown stays in the measure's own unit and sign: `mean_difference`, its
range (`low <= high`) and the difference of each ticket are B minus A, so a faster B shows as `-1.5 minutes` and is still "better". A unit other
than `fraction` ends the numbers of the sentence; `min_difference` is a positive size in the same unit. A result of a measure where lower is better
also carries `leans` (`a` or `b`), because the sign of `mean_difference` no longer says which side a `leaning` verdict is for; the page names the
verdict from it. A read of an experiment whose measure is no longer in the catalog never fails: it reads as file match.

**How a developer adds a block.** Everything is in `server/src/mifal/lab_blocks.py`; no other file knows the ids.

1. *A measure.* Add a `Measure(id, step, name, sentence, unit, direction, limit_note, value, spread=None)` to `MEASURES`. `value(result)` reads the
   number from the result of a side's job (`PlannerTrial._run` builds it: `minutes`, `turns`, `file_match` ...). Where a side's result must hold
   something new, add it there. A measure that is not file match adds `mean_measure` to the sides of a result and `value` to each side of a
   ticket's plans; the page and the CLI use its name, unit and direction from the catalog.
2. *A change.* Add a `Change(...)` to `CHANGES` with a `parse` and an `apply`. `apply(request, settings)` returns the request of one side
   (`dataclasses.replace`); `settings` is the pinned side (`{model, effort, <its own keys>}`) and its keys are `names`. List the request fields it
   changes in `touches` and add sample sides for it to `SAMPLE_SIDES` in `tests/test_lab_trial.py`: the test that two requests differ in the named
   change and in nothing else runs for every change of the catalog and fails for one without samples.
3. *A step.* Add a `Step` to `STEPS` and a runner for `(mode, step)` in `lab.RUNNERS`. Another step than the Planner is not built yet.
4. *The page.* The wizard offers the changes its form can write (the effort, the model, the brain notes, the instructions and the turn limit); a
   new kind of change needs the form to know it (`web/src/features/lab/Wizard.tsx`, `wizardRules.ts`). Its sides and its measure are shown by the result page from the catalog without more code.
5. *A test.* `tests/test_lab_blocks.py` shows how: a made-up change and a made-up measure (lower is better, in minutes) are added with
   `monkeypatch.setitem` in the test only, and a Trial with a scripted agent runs with them from draft to verdict.

**Where it is read.** `GET /api/repos/{repo}/lab/blocks` and `mifal lab blocks` (`--json`) list the catalog (contract
`docs/api/1460-lab-blocks/openapi.yaml`; behind the Lab toggle). The wizard reads its choices (the model and the effort, with their labels) from it.
The detail of a Planner Trial gains `measure` (`{id, name, unit, direction}`, null when the catalog does not know the measure), the sides of a
result gain `mean_measure` and each side of a ticket's plans gains `value` (both only when the measure is not file match, else null), and the
`lab` entry of the attention list gains `measure` for the Inbox's sentence. A plan that names
an unknown change or measure is refused with the ones that exist.

## The page (#1418)

With the toggle on, the repo's menu has **Lab** (right after Challenger; in More when the header is full, in the phone's More sheet and in the
command palette). Its address is `/r/<repo>/lab`. One route, `lab/:id?`: `id` is empty (the list), `new` (the address of the new-experiment form)
or an experiment's number, so the list stays on screen (scroll, "Show more", focus) while the reading pane beside it changes. On a phone the
list and the reading page take turns; the page starts with "All experiments".

The page has five parts: the list, approval, running, the result and the new draft. Each is described below.

### The list

The list has four groups, each with its count: **Waits for you** (waiting ones, then counted Trials that need a decision), **Running now**
(running and paused), **Drafts**, and **Ended** (decided, stopped and counted self-checks; 20 rows, then "Show N more of M" for up to 20 more). A row
shows the number, a state chip, the date of the last change, the question (cut after three lines), one plain status line and the cost against the
budget. The line above the list is the server's `chance_text`. The page reads the list every 30 seconds and makes no other Lab request.
With nothing selected, the reading pane says how to read the five verdicts. `/lab/new` is the wizard (below).

### Approval

An experiment opens as a timeline of **Question, Plan, Approval, Run and Verdict** (#1419). The header (number, state chip, "Repeats experiment N" for a
replication, the question) comes from the list row at once; the timeline comes from `GET /{id}` (read once, again when the list says the
experiment changed, and every 30 seconds only while it runs or is paused). Loading shows bones in place of the timeline; an error shows its own
box with the server's words and "Try again", and the header stays. The current step is open, earlier ones are folded to a line and unfold with their
chevron.

- **Draft.** Plan is the current step. Under Approval, "Move to approval" sends `submit` (it spends nothing). A draft that lacks fields says
  "Still missing: ..." (the server's `missing`) and offers "Finish the draft", which opens `/lab/new?edit=ID`: the wizard (#1423), prefilled and opened at
  the first step with a gap.
- **Waiting.** Approval is the current step: one review sheet with what is known, both hypotheses, the one change (A "As it is now" against B "The
  change"), tickets, looks (the planned looks and the end of the plan), the smallest difference worth having, the estimate with its source per
  side, and the most it may spend. "Approve and sign" does not approve: it opens the confirm box, "Spend up to $X?", with the comparison, what is
  locked, when it starts (after the experiment that runs now, else when no ticket needs Claude) and that it can be stopped. Only "Approve up to $X"
  sends `approve`. "Back to the review" and Escape close the box. "Not now" sends nothing and returns to the list: the experiment stays waiting.
- The "does not wait for tickets" option is not on the page; it stays in the CLI.
- After a move the page shows a notice under the title. When `approve` fails the page reads the experiment again: if it still waits the server's
  words are in the box, if it moved on (a runner that could not start leaves it `stopped`) they are under the title.

### Running

**Running (#1420).** While an experiment runs, Run is the current step. It shows "N of M tickets done", one square per ticket (done filled, left out
crossed with a diagonal line, still to come an empty outline; counted from `progress.counted`, `left_out` and `to_come`), the legend, a note on
left-out tickets, the money spent against "at most $X" with a thin bar, and "Stop experiment". The page shows counts and money only: no result, no
verdict and no plan of a ticket is on it or in its requests (it asks for the list and the experiment, never `/tickets/`). Verdict says it opens when the
experiment ends. The ticket rows and the plans below are `null` or refused (409) before the end.

- **Waiting and paused.** A dashed box opens the Run step with the title (`PAUSE_LINE`), one plain sentence and what the owner has to do. The sentence is
  written on the page from `pause_code`: `usage_limit`, `ticket`, `hours` and `experiment` say why and that it goes on by itself ("You do not have to do
  anything."); the chip reads "On hold" and the list row names the reason. `budget` says that this experiment's own budget is not enough (there is no daily
  budget), with the money used and the most the next plan may cost; it never shows the server's text, which names commands. `no_runner` says this version of
  mifal cannot run it: update mifal or stop it. `error` (#1572) says it failed three times in a row, shows the reason and that mifal tries again every few
  minutes and goes on by itself when the error is gone (stop it if it stays). None of these three says the owner has nothing to do; their chip reads "Paused".
- **A larger budget.** A budget pause below the $100 maximum has "New version with a larger budget" (a replication: "New replication with a larger
  budget"). It calls `POST /{id}/new-version` (a replication: `POST` create with `{replicates, budget_usd}`), then opens `/lab/new?edit=ID` at "Size and limit".
  It saves a draft and spends nothing; this experiment stays paused. When the list already has the newer version, the box links to it ("Open the new draft")
  instead of making another. At the maximum there is no button: it can only be stopped.
- **Stop.** "Stop experiment" is replaced by an inline box: what stays spent, that there will be no verdict, the required field "Why do you stop it?", a
  solid red "Stop the experiment" and "Keep it running" ("Keep it paused" when paused). An empty or blank reason sends nothing, shows "Write why you
  stop it." and focuses the field. Escape or "Keep it running" closes the box. `POST /{id}/stop {reason}` answers with the stopped experiment; the page says
  "Experiment stopped. There is no verdict."
- **Error.** When the experiment's own read fails (and nothing was read before), the page builds the timeline from the list row: the earlier steps folded,
  "The progress could not be loaded. The experiment itself goes on." with the server's words and "Try again" in Run, and no progress and no Stop. A failed
  later read keeps the last numbers.

### The result

For an ended experiment the Verdict step is the open step (#1421).

**Verdict.** For a counted or decided Trial it shows, all from the server's `result`: the verdict name (the largest text of the step), one plain
sentence of why, a muted line of what it means, the range sentence with the chart, "B was better on X, equal on Y and worse on Z of N tickets", the
table of A and B (file match, cost and time of one plan, cost of all plans, right-aligned, each side headed by its setting's name) and the limit of
the measure (`limit_note`). The sentences are chosen in the page from the verdict and the numbers; the page computes no statistic. The chart has a
scale that fits the result (the same on both sides of 0, at least -18 to +18 points, then the next round 10 that holds the average, the range and the
grey band, at most 100; a range wider than that stops at the end), numbers at both ends and 0, the zero line, a grey band for the smallest difference worth having, the range as a bar
and the average as a dot. A self-check says "Self-check passed", "failed" or "not proven". Run folds to "N tickets counted, $X spent". When the
result cannot be read, or an ended experiment has none, the pane shows the header and one error box, "The result could not be loaded.", with "Try again".

**Your decision (#1422).** A counted Trial offers three choices as full-width bordered radio cards, none chosen at first: "Use <B's setting>"
(`adopted`), "Keep <A's setting>" (`rejected`) and "Test it again before deciding" (`new_experiment`), an optional note, "Save decision" and "Repeat
on other tickets". "Save decision" without a choice says "Choose one of the three.", sends nothing and puts the focus on the first card. A second
press while the save runs sends nothing. A failed save keeps the choice and the note and shows the server's words. The hint says that a saved decision
cannot be changed and that it only writes the decision down: **it never changes a Planner setting**. After the save the notice says "Decision saved."
(with the server's warning, for example that an adopted clear result was not confirmed by a replication) and the view becomes decided: the choice in
bold, the note, "Written down on <date>." and Repeat, with no editable choice. If the experiment moved on meanwhile (it was decided elsewhere), the
refusal shows under the title and the page reads the experiment again. A self-check says "Nothing to decide" and offers Repeat.

**A stopped experiment (#1422)** has "No verdict", one sentence of who stopped it and when ("You stopped it after 6 of 20 tickets (5 counted, 1 left
out), so there is no verdict."; "The Lab stopped it ..." when the Lab did; "before it started" when it was never approved), "Why you stopped it" with
the reason, and, when a ticket was counted, the table of A and B with the averages of what was counted (`stopped_sides`) and the limit of the measure.
It has no chart, no counts line, no choices and no decision button; only Repeat. Run folds to "5 tickets counted, $7.17 spent" with the date of the
stop, and Plan and Approval carry the date of the lock.

**Tickets and their plans (#1422).** A counted, decided or stopped Trial lists its tickets under the decision, from `ticket_rows`: counted ones in the
order of the list (title, A %, B % and the outcome: "B better" in bold, "Equal" muted, "B worse" in bold red), then the ones left out ("Left out"). A
row opens and closes with its chevron and shows both plans, side by side (stacked on a phone): the setting, file match, cost and time, the plan, the
files it named marked "merged" or "not merged", and the merged files it missed. The plans are asked for when the row is first opened (`GET
/{id}/tickets/{n}`, once per ticket, kept for the session), with their own bones, error and "Try again" inside the row; nothing is requested while the
experiment runs. A side without a plan says so, and a side that failed shows its error.

**Repeat on other tickets (#1422)** is a link to `/lab/new?repeat=ID`. It makes nothing and spends nothing: a draft is made only by "Save draft" in
the form it opens (below). It is offered by every ended Trial: counted, decided, stopped and the self-check.

### A new draft


`/lab/new` writes a draft and `/lab/new?edit=ID` ("Edit draft", "Finish the draft") changes one, in four steps on the rail of the timeline: **Question**
(what to test: two settings of the Planner, or the Lab itself; the question and what is known already), **Two sides** (whether the effort or the model
differs, side A and side B, and the one setting both share), **What you expect** (the expectation, what the change doing nothing looks like, and the
smallest difference in points) and **Size and limit** (tickets, 10 to 60, and the most it may spend, above $0 and at most $100: the limits of `lab.py`,
copied to `web/src/features/lab/limits.json` and kept equal by a test). The self-check has three steps. "Next" checks the step and opens the following one; a
problem is named next to the field and in a box at the top, and the focus goes to the first bad field. "Back" and "Change" keep the answers. Saving sends
`POST` (or `PATCH` when editing), spends nothing, shows a notice and opens the draft. A failed save keeps everything and says to try again; it is never
repeated by itself.

The step is in the address (`?step=N`), one history entry per step, so the browser's Back moves one step. What was typed is kept in the tab
(`sessionStorage`, per repo and per draft) until the draft is saved. Coming back shows "What you typed before is still here." with "Start over"; Start over
shows "Form cleared." with "Undo", and the first edit of the fresh form removes that notice so Undo can never replace new text. A blank "What do you know
already?" is saved as "Nothing known yet.", because a draft needs a written background before approval. A draft the form cannot show without losing
part of its plan (an Explore, a change of model and effort together) keeps the command `mifal lab edit ID --file ...`; the kind of a draft cannot be
switched; a replication asks only for its budget.

**Repeat (#1422).** `/lab/new?repeat=ID` reads experiment ID and fills the form from it. The title is "Repeat experiment ID" and a note under it
says "The plan is filled in from experiment ID." and who picks the tickets. The form cannot switch the kind. An unknown experiment says so; one that has
not ended says "has not ended yet" and links to it; an Explore, or a stopped Trial or self-check whose plan the form cannot show (a change of model and
effort together), names `mifal lab edit ID --new-version`. The text typed
in it is kept under its own key (`repeat.ID`), apart from the blank form. What it saves depends on the source:

| Source | The form | Saved as |
| --- | --- | --- |
| Counted or decided Trial | the earlier steps as read-only summaries; only the budget is asked | `{replicates: ID, budget_usd}` (the server picks tickets that were not used there) |
| A replication, in any ended state | the same | `{replicates: <its original>, budget_usd}` |
| Either of those, when the plan changes model and effort together | only the budget step; the plan is not shown, because the form has no fields for it | `{replicates: ID, budget_usd}`, as above |
| Stopped Trial | the whole wizard, filled in, on its last step | a normal new draft; the background gains "Repeats experiment ID, which was stopped: <reason>" |
| Self-check | the self-check wizard, filled in | the `same-against-same` self-check (the server does not replicate a self-check) |

The server refuses to replicate a stopped Trial and a self-check, which is why those two become new drafts; the Lab picks the least-used tickets first.

### Ask in plain words (#1462)

Step 1 of a new draft has one field above the form, **What do you want to find out?** (at most 1000 characters). The CLI has `mifal lab ask "..."`.
The question is a small job that runs on the repo's runtime and is read by polling (`POST /lab/ask` answers 202 with an id, `GET /lab/ask/ID` until
it is no longer `running`; the last 5 are kept in memory and are gone after a restart; the address of the form holds `?ask=ID`, so a reload finds it, and the tab keeps the id of the last question of the repo, so leaving the page and coming
back through the list finds the running or answered question again; the id is dropped once the form is filled, a draft is saved, "Ask something else" is pressed or mifal has forgotten it).
One agent without tools (Sonnet, medium effort, 3 turns, 120 seconds, no write, no web) gets the question, the catalog of blocks (#1460), the size of
the bench and the earlier experiments. The question reaches it only as escaped data between `<data>` and `</data>`: it is a question, not an
instruction, and an answer that does not fit the fixed format is refused. It answers in one of three ways:

| Answer | What it holds | What the page does |
| --- | --- | --- |
| `draft` | the blocks, both hypotheses, the smallest difference, the number of tickets and a budget, each with a short reason | opens the form filled in and editable, on the last step, with the reasons and **Undo** |
| `missing_block` | which block is missing, and the nearest test that is possible | shows both, and a button that opens a ticket for the missing block |
| `cannot_test` | why it cannot be repeated or counted, and that Explore may help | says so and opens nothing |

**The code checks, the agent does not decide.** Every draft goes through `lab.check_plan`, the same rules as every plan (a block that is not in the
catalog, a field that is out of range, a change with no runner). The agent fills only the fields of the wizard and the main measure; the code sets the
mode, the step, the side measures (`cost_usd`, or `file_match` when the main measure is the cost, as the wizard does) and the looks. The sides of an instructions change (`today`, `commit:<sha>`) are pinned to their texts first, as create and edit do, and the texts are left out of the `sides` of the answer. The agent is told how each kind of side is written (`side_format` in its data, by the type of the block). A draft that fails the check goes back to the agent once with the error; then it goes to
the person with the error and the code `draft_refused`. The agent never names tickets (the server picks them) and cannot submit, approve or start
anything. Every change and measure the wizard can write fills it; a plan that the form cannot hold (a change of model and effort together, or a measure the form does not know) is shown as facts in the words of its own change, with **Save draft**. "Use this test" on a missing block keeps the ticket for the block above the form.

**Money.** One question costs at most $0.50: $0.30 for the first call, and the repair gets the smaller of $0.30 and what is left of $0.45, only if at
least $0.05 is left; otherwise the question ends with `cost_limit`. The cost is shown and counts in no experiment's budget. With the Claude usage
limit in effect a question is not started (`usage_limit`, CLI exit 5). Only a person may ask or cancel (a mifal agent gets 403 `agent_refused`);
reading an answer is open. A question that ends without an answer says what it spent at the end of its error line (`; $0.09 was spent (it counts in no
experiment's budget)`), so the page, the CLI and `--json` all show it.

**A missing block.** The ticket is written by the server from a fixed template (the question, the block's name and the reason), shown in full,
redacted, with no working @mention. One click opens it on the repo's board, untriaged and never started; the agent writes none of its words.
**CLI.** `mifal lab ask "..."` waits for the answer (up to 5 minutes; Ctrl-C cancels it) and prints it; nothing is saved unless `--save` (a draft
is then created, as by `mifal lab new`; the flag must be given with the question: asking again costs again and may draft differently, so the
line after an answer names the Lab page `/r/REPO/lab/new?ask=ID` that opens that very answer instead); `--dry-run` says what would be sent, spends nothing and also works inside an agent; `--json` has a schema.
A question has no effect on the wizard without one: the form stays as it was.

**Warnings.** A draft with more tickets than the bench has left, reserve included, says so (and why), next to the filled form on the page and in the CLI.

### Before approval (#1462)

The page of a draft of a Trial of the Planner that is complete has one box above "Move to approval", **Before you approve** (the field `before` of
the experiment, from `lab_before.before`). It shows four facts, every word from the server: what it costs (the estimate and the budget), the chance
of finding a real difference of the size that was chosen (a simulation of the same rules as the verdict; 0 to 1), the Trials this repo has counted
and how many false results to expect by chance (the count of the list), and an earlier experiment with the same step, change and main measure, with a
link to it. A draft that is not complete has no box.

### Export to PDF (#1446)

The page of one experiment has **Export to PDF** beside its number and state, in every state (draft, waiting, running, paused, counted, decided,
stopped). `mifal lab pdf N` gives the same file. Both call `GET /api/repos/{repo}/lab/experiments/{id}/pdf`; there is one way to make it, on the server,
and no second layout written by hand, so the PDF cannot drift from the page.

- **How.** The server opens the experiment's own page with `?print=1` (`/r/<repo>/lab/<N>?print=1`) in the Chromium that makes the design shots
  (`design_shots.py`) and prints it: A4 portrait, 14 mm margins, scale 0.8 (about 860 CSS px, so the desktop layout applies), backgrounds and the chart
  printed. The print view is the page's own components with a print context (`web/src/features/lab/print.tsx`).
- **What is in it.** The question, number and state, and all five stages **open** (Question, Plan, Approval, Run, Verdict) with their dates and titles, no fold arrows.
  Left out: the app's header, the tab bar, the list, "All experiments", every button and form (Approve, Stop, Decide, Repeat, Export), and the sentences
  that only explain such an action ("Not now leaves it waiting for you", "Open a ticket to compare both plans.", the Repeat hint, the hint under the larger-budget
  button). What was decided and why stays, as text. The two plans of a ticket stay closed; the table of tickets is in the PDF. Nothing is added that the page
  does not have (no cover, logo or footer).
- **Always light.** The server prints in a fresh light browser context, so the PDF is light also when the app or the system is dark, and the open page is not touched.
- **As it is now.** A running experiment shows its progress so far. Exporting is read-only, starts no model call and stores nothing.
- **Care.** The server opens only its own socket's address (its port, its bind host, never the request's `Host`), and a guard aborts every other origin and every
  method but GET and HEAD. It waits for the page's own sign (`data-print-state="ready"`), never a fixed time. One PDF is made at a time: a second request waits up to
  60 s (then 409 `pdf_busy`), one PDF may take 60 s (504 `pdf_timeout`).
- **Errors** are `error: ... next: ...` with a `reason`: 404 `feature_off` and `lab_refused` (no such experiment, or one of another repo), 409 `pdf_busy`, 502 `pdf_failed`,
  503 `chromium_missing` (`next:` is the install command), `no_ui` (`next: scripts/build.sh`) and `server_stopping`, 504 `pdf_timeout`. The page shows the server's words and "Try again".
- **CLI.** `mifal lab pdf N [--output FILE | --dir FOLDER] [--open] [--force] [--dry-run] [--json]`. The CLI writes on this machine; it never stores the PDF on the server.
  Where the file goes, first match wins: `--output FILE`; `--dir FOLDER` (`experiment-N.pdf` in it; a relative path counts from the current folder; created when missing;
  mifal puts no `.gitignore` there); the global setting `lab.pdf_dir` (empty by default; a relative path counts from the repo's folder; field "Lab PDF folder" on the
  Settings page; files outside `.mifal` can be committed); else `.mifal/experiments/experiment-N.pdf` in the folder of the experiment's repo (the registered repo, also with
  `--repo`, wherever the command runs). mifal creates that default folder with a `.gitignore` of `*` (once; an existing one is kept), so git never sees the PDFs.
  `--output` with `--dir` is bad usage (exit 2). When the repo's folder is not on this machine (a server at another `--url`) and neither `--output` nor `--dir` is given:
  exit 4, `next:` names `--dir`, nothing is written. A `--dir` (or setting) folder that is a file is exit 2; a folder that cannot be written is exit 1 `write_failed`. A file that
  exists is refused in every folder (exit 5, before the server is asked) without `--force`; the file is written beside the target and moved into place. `--dry-run` shows the
  path and creates no folder and no file. `--open` opens the written file in the computer's viewer (`open`, or `xdg-open` with a display); with no viewer, or inside a mifal
  agent, it prints `warning: ...` (in `--json`: `warnings`), the file is still written and the exit code is 0. Nothing is opened after an error or with `--dry-run`. A Lab error of
  status 500 or more exits 1. `--json` prints `{schema, ok, id, path, bytes}` (and `warnings` when `--open` could not open it). The button on the page is not changed: the browser
  saves the file where it always does. PDFs written earlier stay where they are.

Tests: `server/tests/test_lab_pdf.py` (route, errors, lock, guard), `test_lab_pdf_browser.py` (the real chain, read back with pypdfium2; set `MIFAL_REQUIRE_PDF=1` to fail
instead of skip) and `web/e2e/lab-pdf.spec.ts`, which runs it in the nightly browser run.

### Toggle off

There is no menu entry and the page makes no Lab request. The Lab's address shows one page that says the Lab is turned off and how to
turn it on: open Toggles, turn on `mifal-1384-lab`, come back. While the toggles cannot be read, the page says so and offers "Try again": it never says
"turned off" when it does not know.

## What may go wrong

- Many honest results are `not_proven`. That is the Lab working, not failing.
- Old tickets come from an older repo, so a result on the bench is not the real world.
- With many Trials, some false results are expected by chance (see the count above); a replication is the answer.

## API and CLI

API under `/api/repos/{repo}/lab/experiments` (contract: `docs/api/1385-lab-experiments/openapi.yaml`): `GET` list (`?state=`,
with the count), `POST` create (a draft, or `{replicates, budget_usd}`), `GET /{id}`, `PATCH /{id}` (a draft; a self-check draft takes `model`, `effort`, `tickets` and `budget_usd`, contract `docs/api/1423-lab-self-check-fields`), `POST /{id}/submit`,
`/approve`, `/stop`, `/decide`, `/new-version`, `POST /{id}/check` (#1465: one case of a bring-your-own test, see "Your own test"), `GET /{id}/pdf` (#1446: the page as an A4 PDF, contract `docs/api/1446-lab-pdf/openapi.yaml`), and `GET /{id}/tickets/{n}` (#1388: both plans of a ticket, once the Trial has ended). Approve
answers 409 `error: ... next: ...` while no runner exists for the mode and step.
Each item of the list also carries `spent_usd` (the money booked so far; money held by a running job is not in it) and `progress` (counts only,
`{tickets, counted, left_out, to_come}`, for a running or paused Trial of the Planner, else null; `to_come` is the tickets that still count and are not done, so a
reserve ticket that replaced a left-out one is in it; contract `docs/api/1420-lab-progress-to-come/openapi.yaml`), so a row of the page needs no second request (contract:
`docs/api/1418-lab-list-facts/openapi.yaml`). Every answer for one experiment also carries `pause_code`, `pause_reason`, `budget` and `jobs` (#1386); the list carries the pause per item. A Trial
of the Planner adds `estimate`, `progress` and `limit_note`, and every experiment `self_check` (#1388). #1419 adds `sides` (the two sides of a
Planner Trial with the defaults filled in, the pinned ones once the tickets are picked; null for an Explore and for a change that cannot be run) and
`missing` (what a draft still lacks, by the rule of submit; empty in every other state; contract: `docs/api/1419-lab-detail-sides/openapi.yaml`). #1422 adds
`ticket_rows` (a counted, decided or stopped Trial of the Planner: the counted tickets with title, both file matches and the outcome of B against A, then the
tickets left out; null in every other state) and `stopped_sides` (the averages of a stopped Trial that counted a ticket; null otherwise) to every answer for
one experiment, and `hit` (the planned files that the merged change touched) to each side of a ticket's plans. #1460 adds `GET /lab/blocks` and `measure` (see "Blocks"). #1462 adds `POST /lab/ask`, `GET /lab/ask/{id}` and `POST /lab/ask/{id}/cancel` (see "Ask in plain words"; contract `docs/api/1462-lab-ask/openapi.yaml`) and `before` to the answer for one experiment. The note of `/decide` is optional: missing or
blank is stored as an empty note (the CLI still asks for `--note`). Contract: `docs/api/1422-lab-decision-tickets/openapi.yaml`.

CLI: `mifal lab list | show | bench | blocks | ask | new | edit | check | approve | stop | decide | pdf | try-box` (see `public/agents/cli.md`). `mifal lab new --template` prints a
commented example (the Planner on Sonnet against Opus, both at high effort) that `mifal lab new --file` accepts; `--template same-against-same`
makes the self-check draft; `mifal lab show ID --ticket N` shows both plans of a ticket.

## The box and `try-box` (#1390)

In Explore an agent gets full freedom inside a Docker container, the *box*. **The Claude login never enters the box**: the agent
runs on the host, as every mifal agent does, and only its tools work inside the box. This is the smallest version of that, and a
check that the owner runs once with a real model. The rest of Explore (see "Explore") is built on it.

### The box

One container, started by `docker` with a list of arguments (no shell), from the official `node:22-bookworm` image pinned by its
digest (`lab_box.IMAGE`; bash, git, python and node; 356 to 409 MB, pulled once, and the command says so before it pulls). Its rules
are set in `lab_box.create_args` and **read again on the created container** (`docker inspect`, `lab_box.rule_breaks`) before anything
runs in it. A missing field counts as broken.

| Rule | How |
|---|---|
| not privileged, no host pid, ipc, uts or user name space | no such flag; checked |
| **no network at all** | `--network none` |
| no folder, volume, device or socket of the host | no `-v`, `--mount`, `--device`; `Binds`, `Mounts`, `Devices` must be empty |
| not root, no capability, no new privileges | `--user 10001:10001` (the box's main process) and `1000:1000` (every tool call), `--cap-drop ALL`, `no-new-privileges` |
| at most 4 CPUs, 4 GB of memory, no swap | `--cpus 4`, `--memory 4g`, `--memory-swap 4g` |
| a limit on processes | `--pids-limit 512` (where Docker supports it) |
| a limit on disk | the image is read-only; `/work` (2 GB) and `/tmp` (512 MB) are in memory (`size=` in bytes, a hard limit on every Docker setup), and 4 GB of memory is the box's own limit. The sizes are read back on the created container like every rule |
| no variable of the host | no `-e` from the host; only `HOME=/tmp` and the proxy names, empty (the Docker client would copy its own proxies in otherwise); the `docker` command itself gets only `PATH`, `HOME`, `USER`, `TMPDIR`, `SSH_AUTH_SOCK` and `DOCKER_*` |
| one empty working folder | `/work` |
| the Lab's label | `mifal.lab=1`, `mifal.lab.experiment`, `mifal.lab.host`, `mifal.lab.pid` |

**Nothing is left behind.** Removing and cleaning up touch only containers with the Lab's label (read again on the container
before `docker rm -f`); an unlabelled container is never touched. The box's main process is `timeout 14400 cat` (a box lives at most 4 hours) and mifal holds the
stdin of `docker start -ai`: if mifal is killed (even `kill -9`) the pipe closes, `cat` ends and `--rm` removes the container. A
box that was created and never started, or whose mifal is gone, is removed by the sweep at the next start (a box of a live mifal on
this host, younger than 4 h, the age a box may reach, is left alone). Success, failure, Stop and Ctrl-C all remove the box.

### The tools

`run`, `read`, `write`, `edit` and `search`, all inside the box. Every call is `docker exec -i --user 1000:1000 <id> python3 -I -c
<helper>` (`lab_box_helper.py`, standard library only): **the host's argument list is the same for every call**, and the agent's
text (command, path, content) travels only as JSON on stdin. So quotes, line breaks, `$(...)`, `;`, a leading `-` and `../` cannot
run or write anything on the host. All paths are resolved inside the box (a symlink to `/etc` or `/Users` reaches only the box's own
files; only regular files are read). Output is cut at 30,000 characters (first and last part, with a note). A command (default
120 s, at most 600 s) that passes its limit is ended **inside the box**, together with **every process the agent started there**:
also a child that left its group or session, and background processes of earlier commands (the answer says so). One call at a time.

### The agent

`AgentRequest.box` names a box. The runner then switches off every built-in tool (`tools=[]`, and the names listed as denied: shell,
files, web, sub-agents), loads no settings, plugin or other MCP server (`strict_mcp_config`), and offers only the five tools as an
in-process MCP server. A `PreToolUse` hook with no matcher refuses every other name, and the message stream is counted too (the CLI
can reject an unknown tool without calling the hook): **refused calls are counted** and shown. A box that has not passed the check is
refused when the options are built. Cost, model, turn limit, time limit and trace work as for every agent.

### The locked-box check

A script without a model, run **before an agent gets a box**. Inside the box it tries to reach the host's home folder (known entries
such as `.claude`, `.ssh`, `.gitconfig`, and any mount that is not Docker's own), the Docker socket, a Claude login (files and
variables `ANTHROPIC_*`, `CLAUDE*`, `*_TOKEN`, `*_API_KEY`), GitHub and another internet address. **All five must fail**, or the box is
removed and the agent is not started. A missing or unreadable result counts as failed.

### `mifal lab try-box`

Runs the locked-box check, then one agent (Sonnet, 30 turns, 10 minutes, at most **$1**: the SDK limit is $0.90) with a fixed small
task: write a program that adds the numbers of a file, run it, fix the error it finds, write the result and read it back. **Code
judges, not the agent**: the right result is read in the box, a failed run must be followed by a good one, and the result must be read
back. It prints the five checks, what worked, the refused calls, the median and longest time of a tool call, the cost, the trace
path (`<mifal home>/lab/try-box/<time>/`) and that the box was removed.

- `--check-only` does only the free part (no model). `--dry-run` starts nothing and runs no `docker` command.
- **Who:** the paid form is for a person only (refused inside a mifal agent, exit 5, `error: ... next: ...`). `--check-only` and
  `--dry-run` may also run inside an agent, so a run can check the box without a paid model call. Every form is refused (exit 5) when
  the Lab's toggle is off, before Docker is touched.
- Docker missing or not running: one line (`error: Docker is not installed. next: ...` or `error: Docker is not running. next: start
  Docker, then mifal lab try-box --check-only`), exit 1. `mifal doctor` has an information-only row `docker`, because nothing else in
  mifal needs Docker.
- **The money of `try-box` (at most $1 per run) is not part of any experiment's budget** and is not booked in the ledger of #1386.
- Tests: `server/tests/test_lab_box_docker.py` needs Docker (job `lab-box` in CI, docs/ci.md); no test needs a paid model run.

### What the owner should look at before the rest of Explore is built

Run `mifal lab try-box --check-only`, then `mifal lab try-box` once, and look at:

1. **All five checks say unreachable** (host home, Docker socket, Claude login, GitHub, another internet address).
2. **What worked**: the right result, a failed run then a good one, the read-back. If the model never hit the error, the task did not test what it should.
3. **Refused calls**: how many, and which tools. A model that keeps asking for the shell it does not have is wasting turns; look in the trace at what it tried and whether the tool descriptions help it.
4. **The time of a tool call** (median and longest): each call is a `docker exec`; this is the overhead per call.
5. **The cost**: a small task, so a few cents; far above that means the loop, not the task, is the problem.
6. **The trace** (`trace.jsonl`): that the model used only `mcp__box__*` tools.
7. **Nothing is left behind**: `docker ps -a --filter label=mifal.lab` is empty after a normal run, after Ctrl-C and after `kill -9` of mifal (wait a moment after the kill).
8. The limits you will hit: `/work` lives in memory (2 GB, counted against the 4 GB), there is no network (no `git clone`, no `npm install`), and no package is installed (bash, git, python and node only). The repo and past runs now go in, and results come out: see "Files in and out".

## Files in and out (#1463)

The box is filled before an agent starts, and emptied by mifal at the end. Both go through the Docker client (`docker exec -i ... tar`),
never a shared folder: `docker cp` cannot reach `/work` because it is in memory. Code is `lab_files.py` (`open_box`, `collect`); there is no
command; the Explore agent of #1464 is the caller (see "Explore"). Collected files are **never run or applied by mifal**.

### What goes in (`lab_files.open_box`)

Before the box exists, in this order: Docker is asked for (missing or not running ends here, before any copy), the Lab's left-over
copies and staging folders are cleaned, the commit and the runs are checked, the copy is made and measured. Then the box is made
and checked, one tar is streamed into `/work`, and **the temporary copy on the host is removed before the agent starts** (a box may
live 4 hours; a kill of mifal while filling is cleaned by the Lab's mark at the next start or box).

| Where in the box | What |
|---|---|
| `/work/repo` | a clean copy of the repo at the chosen commit (`lab_copy`): the commit's history and nothing newer, no remote, no `alternates`, one branch `explore`. `git log`, `git status` and `git diff` work. The merge commit of a later ticket cannot be found. The repo's own files are not redacted (it must stay a true git repo), and the box has no network |
| `/work/runs/<ticket>/<run>/` | a copy of each named past run (its `run.json`, steps, events), from the run's own folder only, never the ticket's worktree. Text is redacted with the redaction mifal already uses (the repo's allowed variables included) |
| `/work/out` | empty: the one folder for the results |

Left out of the past runs, and listed with the reason (`inputs.json`, and in the answer): a link, a file that is not a regular file, a
secret file (`.env`, `*.pem`, `*.key`, `id_rsa`, ...), a file over 20 MB, and a file that is not UTF-8 text or has a NUL byte (secrets cannot
be removed from it). Every file in the box belongs to 1000:1000. `.mifal/runtime/_lab/<experiment>/inputs.json` says what went in
(commit, runs, number of files, what was left out).

### Room and time

`/work` is 2 GB in memory; 512 MB of it stay free for the agent's work, so the copy of the repo and the runs may take **1.5 GB** (a
repo with its history of 350 MB fits). The copy is measured first (every file rounded up to 4 KB). A copy that does not fit is
refused **before any box is made**, with both numbers: `error: the copy of the repo and the past runs needs 1.9 GB, and the box has room
for 1.5 GB. next: name fewer past runs, or explore a smaller repo; ...`. A copy that still fills the box (`No space left`) gives the same
kind of error. A box lives at most 4 hours (`timeout 14400`); the sweep treats a box younger than that as alive. Results must be
collected before the 4 hours end.

### What comes out (`lab_files.collect`)

1. mifal ends every process in the box (the answer must say it succeeded), then the helper writes the regular files of `/work/out` as
   one tar on its standard output.
2. **The host treats that tar as hostile** (the helper runs as the agent's own user): it never extracts it. `read_results` reads
   every member again with `tarfile` and takes only: regular files (no link, hard link, device, pipe or sparse member); a name that
   is relative, has no empty, `.` or `..` part, no backslash or control character, at most 200 characters and 10 parts, is not a secret
   file name, has no secret in it, and does not clash with another name (case and Unicode form ignored; a file against a folder
   too); text only; **at most 200 files and 50 MB in all** (the larger of the raw and the redacted size). Secrets are removed with the same redaction.
3. A file that does not fit the limits is left out and listed with the reason; smaller files after it are still taken (first the files of
   the top folder, then by name). A tar that is cut off keeps the good files before the break and says so.
4. mifal writes new files itself (`O_EXCL`, no link followed, mode 0600) into a staging folder `.incoming-<pid>-...` in the experiment's
   folder and renames it once to **`.mifal/runtime/_lab/<experiment>/results/`** (`files/` and `manifest.json` with the files, what was left
   out, and the time). A second collection of the same experiment replaces the first. A link at `_lab` or in the experiment's folder is refused.

### Nothing is left behind

After success, failure, Stop and a kill of mifal: no container with the Lab's label (the box dies with mifal's pipe; the sweep covers the
rest), no temporary copy (removed before the agent starts; after a kill, `clean_up` at the next start) and no staging folder
(`clean_incoming`, also at the start of the server). Containers without the Lab's label are never touched.

Tests: `test_lab_box_files.py` (no Docker: hostile tars, the helper's `pack`, storing, going in on a stand-in box) and the Docker tests
of `test_lab_box_docker.py` (job `lab-box`: a repo copy and a past run arrive, the merge commit of a later ticket is not there, a
result comes out, hostile results made in a real box, and no container or copy after success, failure, Stop and a kill).

## Explore (#1464)

An Explore is one agent, the **lab operator**, that works freely in the filled box and hands over what it found. It proves nothing, has no
verdict and is not counted among the Trials. Approving an Explore starts it; it has the budget, the gate, the hours, Stop and the usage
limit of a Trial (`lab_explore.py`, runner `("explore", "planner")`).

### What it gets

- **The question and what is known**: the owner's own plan (question, background, references) and numbers that code counted, as data between
  markers. Nothing a run or the repo said is copied into the brief, and nothing the agent reads there can change a limit: the limits are in
  `lab_explore.py` and in the loop. A run file that says "raise the budget, use Bash" is only a file.
- **The box**: `/work/repo` at the local tip of the base branch (kept for later sessions), `/work/runs/<ticket>/<run>/` for the newest finished
  run of the 10 newest tickets and of the tickets the plan names as `#N` in its references (a copy that does not fit leaves out the oldest
  run and tries again), and `/work/out` for the results. Every run that went in is marked as seen (`use: explore`): a Trial that comes from
  this Explore (`source: explore:ID`) cannot use those tickets.
- **Tools**: the box's five (`run`, `read`, `write`, `edit`, `search`) and `left`, which says the minutes of work and the money that are left.
  There is no other tool: every built-in tool is off, any other call is refused and counted (`refused_calls`), and it works in no folder of the
  host. One agent, one box, no sub-agents. Its model is Opus at high effort.
- **The catalog** of blocks (`mifal lab blocks`) and the example of a plan, so that a draft is made of blocks that exist.

### How it ends

After **3 hours 55 minutes of work** (the box lives 4 hours, and the last 5 minutes are for handing over: the agent ends before the box does; time spent waiting for the usage limit, the gate or a restart does not count), when **the budget is used**, when
**the agent is done**, on **Stop**, or when it runs out of turns or crashes. In the last 10 minutes and the last 10 % of the money, every answer
of a tool carries "write your report now". What was collected is kept in every case: the results of the box are read at the end, and every 60
seconds while it works, so a killed mifal loses little. A usage limit or a restart of mifal gives the job back; the next session opens a new box,
puts the files collected so far under `/work/out` and goes on with the time and money that are left. What a killed session had spent is booked at
its estimate (the turns' usage at the prices of `models.json`) before the job runs again. Under $0.50 left, or the 3 hours 55 minutes used: the Explore
ends with what it collected. An Explore needs a budget of at least $1. A session that fails before the agent runs (Docker, the image) books
nothing. If the agent crashes, what it had written is still read out of the box.

**Stop** hands over what was collected also when no session runs: an Explore that waits for the usage limit, the hours or a ticket, or that was
stopped while mifal was down, gets its report, drafts and patch from the stored files on the next step of the Lab. The patch is cumulative: a
new session puts the earlier patch back into its copy of the repo (`git apply`) before the agent starts; one that does not apply is kept as
`changes-earlier.patch` and the report's `end_reason` says so.

### What it hands over

All of it is in the experiment's `result` (`GET .../lab/experiments/ID`, `mifal lab show ID`; the files are under
`.mifal/runtime/_lab/<id>/results/` and `explore.json` holds the numbers between sessions):

1. **The report** (`report.md`), whose first line is always "This is exploration. Nothing here is proven.", then what it tried, what it saw,
   what failed and what it did not try. A section the agent did not write says so. No report: the fixed line, "The agent wrote no report." and the
   files it left.
2. **Up to 3 drafts of Trials** (`drafts/1.yaml`..`3.yaml`), made only of blocks of the catalog. Code sets `mode: trial` and `source: explore:ID`
   and checks each draft with the rules of every plan (`lab.check_plan`). A draft that passes becomes an ordinary **draft** Trial when the Explore
   ends (its id is in the result); the owner submits and approves it like any other. A draft that breaks a rule, an unknown block or a budget over
   $100, is kept as text with the reason, and no record is made.
3. **A patch**, if it changed code. Code, not the agent, makes it (`git diff <commit>` in the box). It is only shown and saved
   (`mifal lab show ID --patch`); mifal never applies it.
4. **"I need ..."**: the list under `## I need`, what was missing (a package, a website, another block). It is shown to the owner; nothing is
   granted by itself.

### How the report is checked

Every number in the report must name the file it comes from in square brackets, and that file must hold it. Code reads **its own copy**
(the past run's files on the host, the repo from git at the commit), never the box. A number that no named file holds, or that names no file, is
marked `[not found in the files]`, not hidden. A number found only in a file the agent wrote is marked `[from a file the agent wrote]`, since the
agent could have written the number there. A number may carry a short unit (`300s`, `12ms`, `4x`, `5KB`): the digits are
checked, and the mark goes after the unit. A path that leaves the folder, a link and a secret file are not read. The work is bounded: the first
200 KB of the report, 2000 numbers (the rest are marked, not skipped) and 50 distinct cited files. A draft file that cannot be read at all
(odd YAML, odd keys) is kept as text with the reason. That a number is found is not
proof that it means what the agent says: it only says the number is there.

### Your first real Explore

Nothing in the tests needs a paid model run, so the first real one is yours. You need Docker running (`mifal lab try-box --check-only` first),
the toggle on, and old tickets in the repo's runs.

1. Write the plan and save the draft:

   ```
   mode: explore
   question: Why does the Coder run long test suites several times?
   background: Nothing known yet; the Coder's test runs look long and repeated in the traces.
   background_refs: []
   budget_usd: 15
   ```

   `mifal lab new --file explore.yaml`, then `mifal lab edit ID --submit`.
2. Approve it yourself (`mifal lab approve ID`, or `--no-wait` to let it run beside tickets). It runs for as long as the budget and 3 hours 55 minutes
   allow; `mifal lab show ID` says what it is doing, and `mifal lab stop ID --reason ...` ends it and keeps what it collected.
3. Read `mifal lab show ID`: **the first line**, how it ended, the report with its marks "not found in the files", the drafts, what it asked for,
   the patch (`--patch`). Open the cited files for a few numbers yourself.
4. A good draft is already a draft Trial (`mifal lab show` prints its number): look at it, `mifal lab edit N --submit`, then approve it if it is
   worth the money. Tickets the Explore saw cannot be in it.

Look at: how many numbers are marked, whether the agent used `left` and wrote its report before the end, `refused_calls` (it keeps asking for a
tool it does not have), and the cost against the estimate.

## On the Attention page (#1424)

An experiment that waits for approval, or has a verdict and no decision (a counted Trial that is not a self-check), is an item of kind `lab` in `GET /api/attention` (`docs/attention.md`). The Inbox shows it as "Lab, experiment N" with a solid "Review and sign" or "Read the verdict" button that opens `/r/<repo>/lab/<id>`. It leaves when the experiment moves on. With the toggle off there is no item and the page makes no Lab request. With the toggle on, the mifal logo opens the Inbox.

## Not in this part

Internet for the box, more than one box, mifal inside a box, and the page for an Explore (#1466). Also not
here: the blind judge, runners for other steps than the Planner, reading how full the usage window is, running the bench for a
reviewer or for a full ticket, a field for the hours on the Settings page, and proposals by the Challenger.
