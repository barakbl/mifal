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

CLI: `mifal lab list | show | bench | new | edit | approve | stop | decide` (see `public/agents/cli.md`). `mifal lab new --template` prints a
commented example (the Planner on Sonnet against Opus, both at high effort) that `mifal lab new --file` accepts.

## Not in this part

Running anything (an agent in a clean copy, the benches for a reviewer or for a full ticket), the budget ledger, the box, a page in the web app, and proposals by the Challenger.
