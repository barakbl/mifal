# The Lab (#1384, contract of #1385)

The Lab tests changes to mifal itself on old tickets, so the owner decides with numbers and not with a feeling. This page is
the contract every Lab ticket builds on. Toggle: `mifal-1384-lab` (off by default). Off: every route answers 404
`reason: feature_off`, every `mifal lab` command says how to turn it on, and nothing runs.

This ticket (#1385) holds the contract, the record, the states, the lock, the API and the CLI. **Nothing runs an experiment
yet**: approving a plan needs a runner for its mode and step, and the first one comes with #1388.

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
| `source` | `owner`, or a challenge id |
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
| running ⇄ paused, running → counted | code only (a later ticket) |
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
- **Tickets first**: the Lab gives way to real tickets (#1386).
- **Background first**: what is already known is written down before the hypothesis.

## The verdicts

#1389 defines them exactly. In one sentence each:

- `clear`: the difference is bigger than the smallest one worth having, and the 90% range stays clear of zero.
- `leaning`: it points one way, but the Lab can not call it yet.
- `no_difference_seen`: the Lab looked at enough tickets and saw no difference worth having.
- `worse`: like `clear`, but the change made things worse.
- `not_proven`: the Lab could not tell, for example for lack of tickets or money.

**"Not proven" is not "no difference".** The Lab never says that the null hypothesis is true.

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

## What may go wrong

- Many honest results are `not_proven`. That is the Lab working, not failing.
- Old tickets come from an older repo, so a result on the bench is not the real world.
- With many Trials, some false results are expected by chance (see the count above); a replication is the answer.

## API and CLI

API under `/api/repos/{repo}/lab/experiments` (contract: `docs/api/1385-lab-experiments/openapi.yaml`): `GET` list (`?state=`,
with the count), `POST` create (a draft, or `{replicates, budget_usd}`), `GET /{id}`, `PATCH /{id}` (a draft), `POST /{id}/submit`,
`/approve`, `/stop`, `/decide`, `/new-version`. Approve answers 409 `error: ... next: ...` while no runner exists for the mode and step.

CLI: `mifal lab list | show | new | edit | approve | stop | decide | try-box` (see `public/agents/cli.md`). `mifal lab new --template` prints a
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
here: running an experiment, the budget ledger, the bench, a page in the web app, and proposals by the Challenger.
