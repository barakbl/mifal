# The Lab (#1384, contract of #1385)

The Lab tests changes to mifal itself on old tickets, so the owner decides with numbers and not with a feeling. This page is
the contract every Lab ticket builds on. Toggle: `mifal-1384-lab` (off by default). Off: every route answers 404
`reason: feature_off`, every `mifal lab` command says how to turn it on, and nothing runs.

#1385 holds the contract, the record, the states, the lock, the API and the CLI. #1386 adds the budget, the gate that lets the Lab
run only when no real ticket needs Claude, and the loop that runs the jobs. **No real runner exists yet**: approving a plan needs a
runner for its mode and step, and the first one comes with #1388.

## Two modes

- **Trial**: code runs a locked plan on old tickets, counts, and gives the verdict. Only a Trial is proof (*confirmatory research*).
- **Explore**: an agent works freely in its own Docker box and hands over a report and drafts of Trials (*exploratory research*).

The one who plays never judges: the agent that works on a side never counts, and the code that counts never plays.

## What the Lab may never do

- touch a real ticket, branch, PR, the brain or the settings;
- start an experiment that the owner did not approve (approve, stop and decide are refused inside a mifal agent: 403 `agent_refused`, CLI exit 5);
- go over its budget;
- change a locked plan.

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

A ticket that only waits (for its blocker, for the owner, for a merge, or for CI or its turn in the merge stage) does not count, and neither does the queue of a paused
repo: otherwise one waiting ticket would stop the Lab for days. "Could start now" is the scheduler's own rule, in one method that both
use, so the two cannot disagree. A ticket's explore run is named as such.

## Hours

The global setting `lab.hours` says when the Lab may start a job: local time of this machine, `HH:MM-HH:MM`, the start included and
the end excluded, **may go over midnight** (`23:00-07:00` is the night), empty means always. It is set through `GET` and `PUT
/api/settings`; the page of settings has no field for it yet, but saving that page keeps the value. `PUT` takes the **whole** object:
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
repo that holds nothing newer than the ticket. No agent runs here: #1388 calls these functions.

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

## What may go wrong

- Many honest results are `not_proven`. That is the Lab working, not failing.
- Old tickets come from an older repo, so a result on the bench is not the real world.
- With many Trials, some false results are expected by chance (see the count above); a replication is the answer.

## API and CLI

API under `/api/repos/{repo}/lab/experiments` (contract: `docs/api/1385-lab-experiments/openapi.yaml`): `GET` list (`?state=`,
with the count), `POST` create (a draft, or `{replicates, budget_usd}`), `GET /{id}`, `PATCH /{id}` (a draft), `POST /{id}/submit`,
`/approve`, `/stop`, `/decide`, `/new-version`. Approve answers 409 `error: ... next: ...` while no runner exists for the mode and step.
Every answer for one experiment also carries `pause_code`, `pause_reason`, `budget` and `jobs` (#1386); the list carries the pause per item.

CLI: `mifal lab list | show | bench | new | edit | approve | stop | decide | try-box` (see `public/agents/cli.md`). `mifal lab new --template` prints a
commented example (the Planner on Sonnet against Opus, both at high effort) that `mifal lab new --file` accepts.

## The box and `try-box` (#1390)

In Explore an agent gets full freedom inside a Docker container, the *box*. **The Claude login never enters the box**: the agent
runs on the host, as every mifal agent does, and only its tools work inside the box. This is the smallest version of that, and a
check that the owner runs once with a real model. The rest of Explore is built only if it works well.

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
| a limit on disk | the image is read-only; `/work` (1 GB) and `/tmp` (512 MB) are in memory and count against the 4 GB |
| no variable of the host | no `-e` from the host; only `HOME=/tmp` and the proxy names, empty (the Docker client would copy its own proxies in otherwise); the `docker` command itself gets only `PATH`, `HOME`, `USER`, `TMPDIR`, `SSH_AUTH_SOCK` and `DOCKER_*` |
| one empty working folder | `/work` |
| the Lab's label | `mifal.lab=1`, `mifal.lab.experiment`, `mifal.lab.host`, `mifal.lab.pid` |

**Nothing is left behind.** Removing and cleaning up touch only containers with the Lab's label (read again on the container
before `docker rm -f`); an unlabelled container is never touched. The box's main process is `timeout 7200 cat` and mifal holds the
stdin of `docker start -ai`: if mifal is killed (even `kill -9`) the pipe closes, `cat` ends and `--rm` removes the container. A
box that was created and never started, or whose mifal is gone, is removed by the sweep at the next start (a box of a live mifal on
this host, younger than 2 h, is left alone). Success, failure, Stop and Ctrl-C all remove the box.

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
8. The limits you will hit: `/work` lives in memory (1 GB, counted against the 4 GB), there is no network (no `git clone`, no `npm install`), and this is not yet a place to run mifal's own checkout.

## Not in this part

Internet for the box, more than one box, mifal inside a box, the lab operator, its report, and collecting files from a box. Also not
here: a real runner (#1388) that reads how full the usage window is, running an experiment (an agent in a clean copy, the benches for a
reviewer or for a full ticket), a page in the web app (and a field for the hours on the Settings page), and proposals by the Challenger.
