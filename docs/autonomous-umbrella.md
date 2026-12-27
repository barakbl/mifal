# Autonomous umbrella

"Run as one" with a flag. The owner starts it with a goal and a limit, and is needed again only at the end.

1. **The contract ticket** runs first. It writes what must be true at the end, and which tickets are needed.
2. **The work tickets** go into the shared branch. Each runs only the tests its change needs.
3. **The gate** is the last stage of "Run as one". It runs all tests and the contract. What fails becomes new tickets, and then it checks again.
4. **The owner** gets one page: approve, or choose what to fix.

## Never ask

No run in it waits for a person, whatever the board's settings say. mifal takes the safe default, writes it to the log and goes on. A run that can't finish gets one more try with a stronger model. Then its ticket is **set aside**: it is out of the way, and the gate tries it once more.

What stays closed: nothing goes to the base branch or production without the owner's approval, no new websites or keys, no change of the shell rules, no higher limit.

## The contract

`docs/contract/<umbrella>/contract.yaml` in the shared branch, and the tests it points to:

```yaml
promises:
  - id: C1
    text: A note can be moved to another folder
    kind: new            # new: red at the start. stays: works today, green at the start
    check: server/tests/test_move_note.py     # or "person: open a note, press Move, ..."
    tickets: [72]
tests:                   # which tests a change needs, for the work tickets
  - {paths: ["server/**"], run: "cd server && uv run pytest"}
```

- mifal runs the checks, never an agent. A check that can't run is "not checked", never "met".
- Work tickets can't change it: mifal puts the files back. A Coder can ask for a change, and the flight inspector decides.
- A promise with `person` is for the owner to look at. It never counts as met by itself.

## The gate

It ends when everything is green, after 2 rounds without progress, after 6 rounds, or when the limit is reached. It always ends with a page for the owner, never with a question in the middle.

## Money

Each ticket has an estimate. When it changes, the change and its reason are added to the log. Only the owner can raise the limit. At 85% no new work ticket starts, so that there is money left for the gate.

## What exists today (#1523, #1526)

The rest of this page is built by the later tickets of #1522. What is there now:

- **The flag.** `autonomous`, `limit_usd` and `contract_ticket` sit in the stored state of the umbrella (`umbrella_mode:<n>`, see "Run as one" in [workflows.md](workflows.md)). The mode stays `integrated`, so everything that knows "Run as one" keeps working. `integration.is_autonomous(engine, number)` is true for the umbrella and for its tickets.
- **The start.** `POST /api/repos/{repo}/umbrella/autonomous` (owner only; a mifal agent gets 403) takes a goal, tickets (maybe none), a limit (default $150) and optionally `ok_texts`. It creates the umbrella and its first ticket, "Contract: <goal>", makes the given tickets wait for it (GitHub "blocked by"), switches the umbrella to one shared branch, and moves it to Ready. The same goal and tickets again create nothing twice: they go on where a crash stopped, or answer with `created: false`. Another limit for the same start is refused (`start_differs`).
- **Three checks before the start,** each with a reason and what to do (`409 checks_failed`, all three always shown): the repo has a verified test command, the base branch is green (no CI checks counts as green, and says so), and the text of other people's tickets has the owner's OK (`ok_texts`, as in a move to Ready). A ticket that is closed, an umbrella, a child of another umbrella, on another board, running or done can't join (`409 tickets_cannot_join`).
- **Stop and continue** need nothing new: moving the umbrella to Backlog holds its tickets, and Ready goes on.
- **The final PR** of an autonomous umbrella always waits for the owner's "reviewed" mark, whatever the risk rule says.
- **The log.** Automatic decisions are `umbrella.log` events of the umbrella's own run, with a kind (`start`, `decided`, `set_aside`, `contract`, `estimate`, `gate`), the ticket and an amount in dollars when there is one. `autonomous.log_event` is the one writer; `GET /api/repos/{repo}/umbrella/{n}/log` reads them.
- **The toggle** `mifal-1522-autonomous-umbrella` (off by default) stops new starts only. An umbrella that started goes on with it off.

- **What a work ticket runs (#1526).** Every reviewer and check step has `in_autonomous: ticket | gate` (empty = the default; no saved workflow changes). `gate` steps are skipped in the work tickets (the umbrella's children, the contract ticket included) with "At the gate". Defaults: lint, types, build, tests, the Code, Security and Migration review and any reviewer mifal does not know run in the ticket; the UI, UX, Docs and Spec review, `ci` and `contract` wait for the gate. The editor shows the field "In autonomous umbrellas" next to "Run on" and a small "At the gate" label on the step, both only while the toggle is on. The umbrella's own review and fix runs skip nothing. `runtime/autonomous_steps.kept_for_gate(project, graph)` returns the steps a workflow keeps for the gate.
- **Picked tests, always.** A work ticket runs only the tests near its change, also in a repo where GitHub does not run all tests later. First by the umbrella's `tests` list (`[{paths, run}]` in the stored state, `integration.test_list`; the contract fills it, empty until then), else with today's picking, else the repo's test command (docs/repo-knowledge.md, "Local tests").
- **No wait for GitHub's checks** when a work ticket merges into the shared branch (docs/merge-stage.md, "Integration branches"). The final PR still waits for them.

Not built yet: "never ask", the contract file and its checks, the estimates and the limit, the gate (which runs the kept steps and all tests) and the owner's page. Until the gate is built, nothing runs the steps that wait for it.
