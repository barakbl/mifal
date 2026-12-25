# Phase 5: templates, planner risk, research swarm, user review

Status: contract. This builds on docs/phase2.md (runtime) and docs/workflows.md (workflows and versions).
Decisions come from the /tmp/5 grilling session (Q1–Q15), and the motivating case is eifo#173.
In run 173/2 the Planner could not reach the web. The Coder then changed nothing and asked for help in its
output, yet the run carried on to Run tests anyway.

## 1. Templates (Q1, Q11)

- Templates live at `server/src/mifal/seeds/templates/<type>/<template>.yaml`, one folder per workflow type id.
  - The file stem is the template id (slug `^[a-z0-9][a-z0-9-]{0,63}$`).
  - Top-level keys `name` (required), `description` (required) and `order` (int, default 100; lower sorts first)
    sit next to the graph keys (`schema_version`, `nodes`, `edges`).
  - Checks are referenced as `check: <path>` and resolved to `check_id` when the template is instantiated (as today).
- Shipped templates:
  - `dev/standard.yaml` is "Development", the improved graph in §7.
  - `input/single-agent.yaml` is "Single agent", today's input graph.
  - The flat `dev.yaml` and `input.yaml` are removed.
- A custom type gets templates when someone adds a folder for it.
  - `WorkflowType.has_template` stays, and `template_count` is new.
- `templates.py` (S2):
  - `list_templates(type_id: str | None = None) -> list[WorkflowTemplateInfo]`, sorted by (type, order, name).
  - `template_count(type_id)` and `has_template(type_id)`.
  - `load_template(type_id, template_id: str | None, check_ids) -> WorkflowGraph | None`. With `template_id=None`
    it loads the type's first template by order.
  - `ensure_template_files(project, graph) -> list[str]`: writes every seed agent file the graph references that is
    missing from `.mifal/agents/` (for example `agent-researcher.md` in a repo added before phase 5). It never
    overwrites, and returns the files it wrote.
  - The function keeps its name; callers update to the new signature.
- API (S3):
  - `GET /api/workflow-templates?type=<id>` (global, not repo-scoped) returns `WorkflowTemplateInfo[]`. Each item
    includes the graph with `check_id: null`, for thumbnails.
  - `CreateWorkflowTemplate.template: str | None` (None = the type's first). An unknown template returns 422
    `unknown_template`.
  - Creating from a template calls `ensure_template_files`.
- New workflow dialog (W3): pick the type first, then the template cards for that type.
  - Each card shows name, description and a small static graph thumbnail.
  - Empty, Copy and Import stay as options.
  - When there is exactly one template it is preselected; a type with no template shows Empty preselected.
  - There is no "Save as template" in the UI.

## 2. Effort (Q12)

- `Effort = "low" | "medium" | "high" | "xhigh" | "max"`. These are the SDK's `EffortLevel` values and go to
  `ClaudeAgentOptions(effort=…)`.
- An agent node's effort is the first set value of:
  1. `AgentNode.effort`
  2. the agent file's frontmatter `effort`
  3. the effective `default_effort` setting
  4. None, meaning the option is not passed and the SDK default applies.
- Settings: `GlobalSettings.default_effort` and `RuntimeSettings.default_effort` default to None.
  `RepoSettings.default_effort` defaults to None, which inherits.
- The Research node has its own `effort` (default `"high"`), and its sub-agents use it.
- `AgentRequest.effort` carries the value, `StepRecord.effort` records it, and the run view shows it next to the
  model.

## 3. Planner: structured output, risk, routing (Q4, Q8, Q13)

A planner step is an agent step whose resolved role is `planner`. It now always returns `PlannerOutput`:

```json
{ "risk": {"level": "low|medium|high", "note": "≤300 chars"},
  "next": "code|research|ask", "research_questions": ["..."], "questions": ["..."] }
```

- The plan itself is not part of the structured output. The planner writes it with the Write tool to `plan.md` in its
  step folder (the absolute path is in the brief), then submits these small fields. `plan_md` is still accepted
  (optional, old runs and old-style agents); the plan is read from `plan.md` when it exists, else from `plan_md`.
- The JSON schema given to the agent is built per step (`roles.planner_schema(options, max_research)`).
  - `next.enum` holds only the options available to this step, and `code` is always available.
  - `research` is available when the node has a `research` edge and the target Research node has rounds left: fewer
    research steps of that node in this run than its `max_rounds`.
  - `ask` is available when the node has an `ask` edge.
  - Questions have one shape since #1474 (where we are, what, why it matters, answers with what you get and the catch, change line, the pick last): see `docs/autonomy.md`, "The shape of a question". The Planner gets one repair of a question that misses a part.
  - `research_questions` takes 1–`max_agents` items when next is research. `questions` takes 1–10 items when next is
    ask.
  - The brief explains the available options in words. An option that is not available is not mentioned.
- Outcome mapping: code becomes `done`, research becomes `research`, ask becomes `ask`.
  - An output with an unavailable `next` (or an empty list for research/ask) is treated as `code` and an `info`
    event is logged.
  - When the structured output is invalid after the repair retry, the plan is taken from the text (only if it is not a
    stub, see below) with risk `medium`, note "The planner did not return a risk rank", and next `code`.
- Files:
  - The plan (from `plan.md`, else `plan_md`) goes to `output.md`, so the Coder brief is unchanged, and into
    `planner.json` as `plan_md`.
  - The full object goes to `planner.json` (`StepFiles.planner`).
  - The step gets `risk` and `summary` (first line of the plan).
- Risk is shown everywhere and has no effect on the flow.
  - `RunRecord.risk` is the latest planner risk of the run.
  - It is exposed through `RunSummary.risk` and `CardRun.risk`.
  - The card shows a badge (low = green, medium = amber, high = red), and the run page shows a risk section.
  - The status comment gets a line `**Risk:** High: <note>`.
  - The run index row keeps the risk (`RunRow.risk_json`), so a finished card shows its badge without reading run.json.
  - GitHub gets the label `mifal:risk:<level>`, and only one of the three is ever on the issue. Labels are added as
    each planner finishes and kept after the run ends (they describe the issue).
- Existing workflows (tvil `eifo`, playground `default`) keep their graphs. Their planner returns the structured
  output, so risk appears for them too. With no `research` or `ask` edge, `next` is always code and they behave as
  before.
  - Custom agent `.md` files are not modified: the output contract lives in the runtime brief and rules.

## 4. Research node (Q3, Q7, Q9, Q12)

New node type `research`:

```text
ResearchNode { type: "research", id, name, position,
               agent: string | null      # optional persona file (role researcher); null = built-in instructions
               model: string | null = "claude-opus-5-5"
               effort: Effort | null = "high"
               max_agents: 1..10 = 10
               max_rounds: 1..5 = 2
               allow_curl: bool = false }
```

- Outcomes: `done` only. In the template, `done` goes back to the Planner, which plans again with the findings.
- Inputs: the questions come from the planner step that reached the node, which is the activation's parent step and
  its `planner.json`.
  - Without questions (for example a non-planner edge into the node), the step succeeds with the summary
    "No research questions" and outcome `done`.
- Execution: one sub-agent per question (capped at `max_agents`), all in parallel inside one step.
  - The run holds one run slot, and the repo/global caps are unchanged.
  - Each sub-agent is an `AgentRequest` with:
    - `role="researcher"` and `cwd` = the worktree;
    - `step_dir=<step>/agents/<NN>` (NN = 01…), which holds its own `prompt.md`, `trace.jsonl` and `output.md`;
    - `node_name="<node name> #<N>"`;
    - `output_schema=RESEARCH_SCHEMA`;
    - `max_budget_usd` = the run's remaining budget at launch (cost is checked after the step as usual).
  - The structured result is `ResearchFinding {answer_md, sources: [{title, url}], confidence}`, with one repair
    retry like other structured steps.
  - A sub-agent that errors or hits a limit is `failed`, and the others continue.
  - The step succeeds when at least one sub-agent succeeded. Otherwise it fails with `step_error`,
    "All research agents failed".
  - Cancellation cancels them all.
- Tools: read-only repo tools (`READ_ONLY_TOOLS`) plus `WebSearch` and `WebFetch`.
  - With `allow_curl`, `Bash(curl:*)` is added, and the rules tell the agent to use GET or HEAD only.
  - The researcher's denied list leaves out the tools it was granted. Every other role keeps today's
    `DENIED_TOOLS`.
  - `AgentRequest.disallowed_tools` now carries the denied list per request.
- Record:
  - `StepRecord.agents: ResearchAgentRecord[]`, one per question: index, question, status, model, effort, times,
    cost, tokens, turns, summary, error, dir.
  - The step's cost and tokens are the sums.
  - Step files: `output.md` (merged findings, a `## <question>` section per agent with its sources) and
    `research.json` (`ResearchItem[]`).
  - Step summary: "3 of 3 answered · 12 sources".
- Briefs: the researcher brief contains:
  - the issue;
  - the repo context;
  - the latest plan;
  - the questions of all its sibling agents, so it stays on its own;
  - its own question;
  - the rules: read only, cite sources, say when something could not be verified.

  The next planner brief has a "Research findings" section built from every research step of the run
  (newest first, capped at 24 KB; older rounds are dropped first). Planner briefs leave research steps out of
  "Progress so far" so the findings appear once.
- The Research node's model and effort fall back like an agent node's: the node, then the persona file, then the
  settings default.
- API and SSE:
  - `GET …/runs/{t}/{s}/steps/{id}/trace?agent=N&offset=` and `GET …/steps/{id}/files/{name}?agent=N` read a
    sub-agent's files.
  - `trace` SSE events carry `agent: N`.
  - `StepDetail.research: ResearchItem[] | null`.
  - A sub-agent's trace page is `done` once that agent finished (not only when the whole step did).
- UI (W2): the research step is one box in the flow strip and timeline, with a "swarm" row of small per-agent chips
  (status, cost).
  - The step panel lists each question with its status, its answer (Markdown) and sources. Each has a "Trace" tab
    that streams that agent's trace.
  - On the board the card sits in the Research column while it runs (a normal node column) and shows
    "Research 4/6".

## 5. User review node (Q2, Q5, Q6, Q14, Q15)

New node type `review` ("User review"):

```text
ReviewNode { type: "review", id, name, position, instructions: string | null }   # outcome: answered
```

- Kinds are derived from the step that reached it:
  - `questions`: a planner `ask` edge; it shows the planner's questions.
  - `verify`: a coder `no_changes` edge; it shows the Coder's report.
  - `approval`: any other edge; it shows the parent step's output.
- When the node is reached (S1), the step becomes `status: "waiting"` and gets `review: StepReview` with kind,
  questions, source_step and instructions.
  - `output.md` holds what you are asked to read: the questions, or the source step's output.
  - `review.json` holds the full `StepReview`.
  - mifal posts an issue comment through `render_review_comment(record, step)` with the marker
    `<!-- mifal:review <ticket>/<seq>/<step id> -->`. The comment holds the questions or report and says
    "Reply here or answer in mifal". mifal stores `comment_id` and `comment_at`.
  - The label `mifal:needs-input` is added.
  - The step's task ends without traversing. Other parallel branches keep running.
- Parking: when nothing is running and the frontier is empty while a step is waiting, the run parks.
  - It does not finish: `status: "waiting"`, `waiting_step` is set, and the event `run.waiting` is written.
  - The status comment says "Waiting for your answer".
  - The run task ends, so the slot is freed, and the worktree is kept.
  - Waiting runs are not in `RunIndex.active()` (the scheduler ignores them).
  - They never time out. `run_max_duration_s` only counts executor time, because the clock restarts when the run
    continues.
  - Waiting time is not working time (decided after QA): parking sets `RunRecord.waiting_since`, and leaving the wait
    (answer, close, cancel) adds it to `waited_ms` (`runindex.end_wait`). `duration_ms` and every live elapsed time
    are start → finish (or now) minus the waits (`runindex.run_duration_ms`; web `runWorkMs`). `RunSummary` and
    `CardRun` carry `waited_ms`, and the run header shows "Waited for you" next to Elapsed.
- Answering, `Runtime.answer_review(number, AnswerReviewRequest, source, author)`:
  - It requires that the latest run is `waiting` (otherwise `NotWaiting`, 409 `not_waiting`) and at least one
    non-empty answer or note (422).
  - It writes the answers into `step.review` and `review.json`, then sets the run back to `queued`. The waiting step
    keeps status `waiting` with `answered_at` set.
  - The scheduler launches it like any queued run. `RunExecutor.run` sees a queued record with `started_at` set and
    continues instead of starting:
    1. ensure the worktree;
    2. load the issue;
    3. reattach the status comment;
    4. remove `mifal:needs-input`;
    5. finish the waiting step (`succeeded`, outcome `answered`, summary "Answered by @x" or "Answered in mifal");
    6. traverse `answered` and walk on.
  - An observer process forwards the action as the control request `answer` (`requests.py`).
- On GitHub: on each sync pass, every issue with a waiting run whose review has a `comment_id` is fetched
  (`get_issue`).
  - Comments posted after the review comment that carry no mifal marker are the answer, whoever wrote them —
    including mifal's own `viewer_login`, because mifal usually runs under the user's own `gh` login (decided after
    QA): their bodies joined, author = the first comment's author. "After" compares GitHub comment ids
    (they grow over time), so clock skew between this machine and GitHub cannot drop a reply; `comment_at` is only
    the fallback for a comment without an id. Every comment mifal posts on an issue carries a marker.
  - An answered run that has not continued yet (a queued continuation) whose issue closes on GitHub is cancelled like
    a waiting one.
  - The sync calls `answer_review(…, source="github")`.
- Close, nothing to do, `Runtime.close_review(number, CloseReviewRequest{note})`:
  - The waiting step becomes `succeeded` with no outcome, summary "Closed: nothing to do", and `review.closed`.
  - The run becomes `succeeded` with no PR. The final label is applied and `mifal:needs-input` removed.
  - The GitHub issue is closed as completed with a comment (the note, or "Closed from mifal: nothing to do"), using
    the new port `GitHub.close_issue(number, comment)`.
  - The claim ends as it does for any closed issue (docs/workflows.md §4), so, like every closed issue, the card leaves
    the board; the run stays `succeeded` in the issue's history.
  - A GitHub failure while closing returns 502 and leaves the run waiting.
- Return to backlog works for waiting runs (`_active_run` includes `waiting`).
  - The run is cancelled, with the waiting step `cancelled`. Labels are cleaned as today, plus
    `mifal:needs-input`.
  - An issue that is closed on GitHub while waiting is cancelled the same way.
- Drain (deactivating a workflow): waiting runs stay waiting and can still be answered. The claim is kept until they
  end, as for running runs.
- Board (S3): all review nodes share one column, `id: "review"`, `kind: "review"`, title "Review", with
  `node_ids` = every review node.
  - The column sits at the flow position of the first review node.
  - A waiting run whose snapshot has a review node the active version no longer has still gets a Review column
    (just before Done), never Failed.
  - In flow order a Research node comes before the other nodes of its layer, so the dev template's columns read
    Planner, Research, Coder, Review, Run tests, …
  - A waiting run's card goes there, and so does a queued continuation, which shows "Resuming…".
  - `CardRun.review: CardReview {step_id, kind, since, questions}` drives a badge ("Questions" or "Verify task"), the
    waiting time ("waiting 3d") and the card's primary action "Answer".
  - `WorkflowCounts.review` and `RepoCounts.review` are added. The workflow tab shows a count dot when review > 0.
  - The Review rule is shared (`runindex.is_review_run`): status `waiting`, or `queued` with `started_at` set. Only
    `answer_review` produces a queued run with a start, so the hub counts it without reading run.json.
  - Cards hide the labels the card already says: `mifal:needs-input`, `mifal:risk:*` and the `mifal:wf:*` claim.
- Review panel (W2): it opens from the card, from the issue sheet and from the run page.
  - It shows the instructions, then the questions as numbered Markdown, each with its own textarea, or the
    report/output as Markdown with one "Note" textarea.
  - Buttons: Send & continue (primary), Close: nothing to do (a confirm step inside the panel, not a browser
    dialog), and Return to backlog.
  - On mobile it is a full-height sheet.
  - It also offers "Reply on GitHub instead" with a link to the review comment: `CardReview.comment_url` on the board,
    `StepReview.comment_url` everywhere else (derived when the step detail is served, never stored).
  - The run view's flow strip shows Research and User review nodes only once the run reached them.
- API (S3), repo-scoped:
  - `POST /issues/{n}/review/answer` with `AnswerReviewRequest` returns `RunSummary`.
  - `POST /issues/{n}/review/close` with `CloseReviewRequest` returns `RunSummary`.
  - `StepDetail.review` is the `StepReview`, and `output` is the content shown.

## 6. Coder "no changes" (Q10)

- Agent outcome `no_changes` is valid only from an agent whose resolved role is `coder`.
- After a coder step commits, the outcome is `no_changes` when the node has a `no_changes` edge and
  `git.has_diff(worktree, base_sha)` is false: the branch is identical to the base, with no commits.
  - Otherwise the outcome is `done`.
  - A Coder that changes nothing during a fix loop on a branch that already has a diff still returns `done`.
- Without a `no_changes` edge, behaviour is unchanged (delivery later fails with `no_changes`).

## 7. The Development template (`dev/standard.yaml`)

```text
Start ─done→ Planner ─done (mifal:coding)→ Coder ─done→ Run tests ─pass→ Lint ─pass→ 6 reviewers → All reviews → Done
                │  ▲  └─ask→ Planner questions (review) ─answered→ Planner
                │  └────────── done ── Research (research, opus/high, 10 agents, 2 rounds)
                └─research→ Research
Coder ─no_changes→ Verify task (review) ─answered→ Start          (a fresh plan with the Coder's report + your note)
```

- The test and lint fail loops and the join fail loop are as today.
- Research and Planner questions sit under the Planner, and Verify task sits under the Coder.
- The Research node uses `agent-researcher.md` (new seed, `role: researcher`).
- The seed `agent-planner.md` is improved: it says when to research, when to ask and how to rank risk.
  Existing repos keep their copy.

## 8. Validation (graph.py and web validation.ts, same codes)

- `research` and `review` nodes need their outgoing edge (`missing-edge`: "done" or "answered").
- `bad-outcome`:
  - `research` or `ask` from an agent whose agent file's role is not `planner`;
  - `no_changes` from an agent that is not a coder (explicit role other than coder, or a resolved reviewer);
  - a `research` edge whose target is not a research node;
  - an `ask` edge whose target is not a review node.
  - When roles are unknown (agents not passed), the role rules are skipped.
- `research-input` (warning): a research node reached by an edge other than a planner's `research` edge (it would
  get no questions).
- Research `max_agents` must be 1–10 and `max_rounds` 1–5 (the schema enforces it, and the editor clamps).
- `validate_graph(graph, checks, agents, agent_roles: dict[str, AgentRole | None] | None = None)`.

## 9. Labels

| Label | When |
|---|---|
| `mifal:risk:low` / `:medium` / `:high` | Set when a planner step finishes; the other two are removed. Kept after the run. |
| `mifal:needs-input` | While a run is waiting in User review. |

`required_labels` creates them with colours green / amber / red and violet.

## 10. Fake agent runner (tests, `dev.sh --fake`)

- The planner default writes `plan.md` into its step folder and returns the small fields `{risk: low, next: code}`.
  `[fake:plan-md]` returns the plan in `plan_md` instead (old style). `[fake:stub]` always returns `placeholder`,
  `[fake:stub-once]` only on the first attempt (it plans properly once the retry note is in the brief).
  - When the issue text contains `[fake:research]` and research is in the schema's `next` enum, it returns research
    with 3 questions, once per run (it codes after the findings).
  - `[fake:ask]` asks 2 questions the first time and codes once an answer is in the brief.
  - `[fake:risk:high]` sets high risk.
- The researcher default returns `{answer_md, sources: [{title, url: https://example.invalid/…}], confidence: medium}`.
- `[fake:noop]` makes the default coder change nothing on the first planner round.
- Rules can also match `question` (substring) and `index` (research agent number).
- `dev.sh --fake` seeds two more issues: "Investigate the flaky payments provider [fake:research]" and
  "Pick a date format for exports [fake:ask]", plus one `[fake:noop]`.

## 11. Ownership (build)

| Agent | Owns |
|---|---|
| S1 runtime core | `runtime/executor.py`, `runtime/engine.py`, `runtime/recovery.py`, `runtime/requests.py`, `runtime/runindex.py`, `runtime/sync.py`, their tests |
| S2 runtime support | `runtime/roles.py`, `runtime/brief.py`, `runtime/agent_sdk.py`, `runtime/agent_fake.py`, `runtime/status_comment.py`, `runtime/labels.py`, `agents.py` (frontmatter `effort`), `templates.py`, `graph.py`, `seeds/**`, `scripts/dev.sh` fake issues, their tests |
| S3 API and board | `board.py`, `api/**`, `settings.py`, `hub.py` counts, `github/*.py` (`close_issue`), `initialize.py` (template call), `cli.py`, their tests |
| W1 editor | `web/src/features/editor/**` |
| W2 board and runs | `web/src/features/board/**`, `web/src/features/runs/**`, new `web/src/features/review/**` |
| W3 workflows and settings | `web/src/features/workflows/**`, `web/src/features/settings/**`, `web/src/components/**` (shared bits) |

The contract files are `schemas/`, `web/src/lib/api/{types,client,events}.ts` and this doc. They are written
first and changed only by the coordinator. Interfaces between S1, S2 and S3 are the function signatures named
above.
