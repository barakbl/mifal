# Skills library

mifal keeps a **global library of Claude skills**. You import a skill from GitHub, from this machine, or from skills-hub.ai, mifal stores
a pinned snapshot of its files, and an agent writes a short summary with risk flags. Everything lives in the global
home (`~/.mifal`, or `$MIFAL_HOME`), not in a repo.

This is tickets 1 and 2 of 5 (#136). Ticket 1 stores and describes skills. Ticket 2 adds **scopes**: where each skill
is active. A skill is off everywhere until a rule turns it on (the built-ins Grill me and Good, bad & ugly have a seeded global
"on" rule).
Ticket 3 adds the **chat buttons and the runner** (see "Running skills in chats"). The built-in `grill-me` skill
drives the Grill me buttons of the ticket and workflow chats; their structured flow (`grill.py`) asks in rounds by the frontier at two depths (Shallow, In depth) with a recommended and a runner-up answer per question. The method is adapted from the [`grilling` skill by Matt Pocock](https://github.com/mattpocock/skills/tree/main/skills/productivity/grilling) (MIT; see `THIRD_PARTY_NOTICES.md`), credited in the skill's Credits section and in `THIRD_PARTY_NOTICES.md` (the notice also lives in the seeded skill folder, so it ships in the package). Grill me stays off skills-hub.ai.

The page is `/skills` (header nav "Skills"), with the Library and **Where active** tabs. `/skills?repo=<repo>` opens
Where active with that repo selected; the repo's settings page has a "Skills" row that links there.

## Storage

Three tables in `~/.mifal/mifal.db`, created by `create_home_tables` and upgraded in place by `ensure_columns`
(additive only; no existing table changes except two nullable columns on `skills`):

| Table | Holds |
|---|---|
| `skills` | `id` (slug, also the folder name), `name`, `source_kind` (`github` \| `local` \| `hub` \| `builtin`), `source` (JSON), `label` (max 20 chars), `icon` (a lucide name), `purpose`, `when_to_use`, `does`, `risks`, `model` and `effort` (null = default), `budget_usd` (default 0.50 per turn), `allowed_tools` (the extra tools approved in the enable review; empty until then), `priority`, `current_version`, `builtin`, `approved_at` and `approved_version` (null until the enable review), `created_at`, `updated_at` |
| `skill_versions` | `skill_id`, `version`, `pin`, `path` of the snapshot, `imported_at` |
| `skill_rules` | `skill_id`, `scope` (`global` \| `repo` \| `chat`), `repo`, `chat_type` (`run` \| `ticket` \| `workflow` \| `telegram` \| `followups`), `state` (`on` \| `off`), `updated_at`. The key is (skill, scope, repo, chat type), so there is at most one row per place. A null repo or chat type is stored as `""` (SQLite treats NULLs as distinct in a key); the API shows `null`. **Inherit = no row.** |

`source` is `{repo, path, ref}` for GitHub and `{path}` for a local folder and `{slug}` for a skills-hub.ai skill.

## Scopes and precedence

A rule is **On** or **Off** for one place; with no rule a place **inherits**. The places, from least to most specific:

1. **Global**: everywhere.
2. **Repo**: one registered repo.
3. **Chat type in a repo**: `run`, `ticket`, `workflow`, `telegram` or `followups` chats of that repo.

A global rule may also name a chat type (and no repo): it is On or Off for that chat type in every repo. It ranks above a plain global rule and below a repo rule. The built-in Top 5 worth doing uses one (`followups`).

The most specific rule wins: chat type, then repo, then global. No rule anywhere means **off**. Example: Tidy notes is
On globally, Off in repo `acme`, and On for `ticket` chats in `acme`. Then it is on in every other repo, off in
`acme` (run, workflow and telegram chats), and on in the `ticket` chats of `acme`. A rule for another repo or another
chat type never leaks.

`skills.active_for(home, repo, chat_type) -> list[ActiveSkill]` is the resolver that chats (ticket 3) and Telegram
(ticket 4) call. It reads the DB once per call (one session, one query for the rules in play, one for the skills),
keeps the skills whose winning state is On, sorts them by priority (higher first, then label) and returns each with
the rule that decided it. A skill without a current enable review (below) is never returned, even with an On rule.

`PUT /skills/{id}/rules` **replaces** all the skill's rules in one transaction; deleting a skill deletes its rules.
Rules of a repo that is later removed stay in place and are harmless.

## The enable review and allowed tools

A skill must be **approved** before any rule can turn it on (409 `skill_not_approved`; Off rules never need it). The
web opens a review when you pick On for a skill that is not approved at its current version. It shows the summary, the
risk flags, the file list, and the extra tools the skill asks for. You tick the ones you allow, from a **fixed list**:

| Tool | Meaning |
|---|---|
| `WebSearch` | search the web |
| `WebFetch` | fetch a URL |
| `ReadRepo` | read-only access to the repo |
| `ReadBrain` | read this repo's brain notes and search them (`mifal brain search`) |

`POST /skills/{id}/approve` with `{allowed_tools, version}` saves the ticked tools on the skill (`allowed_tools`) with
`approved_at` and `approved_version`. The version must be the skill's current one (409 `skill_version_mismatch`
otherwise). A **new version** needs approval again (see "Updates, versions, usage and cost"): until then chats keep running the approved version, and a place that is not already On cannot be turned On. Tools
outside the fixed list are refused (422). The built-in Grill me is seeded as approved with no extra tools; Top 5 worth doing is seeded as approved with `ReadRepo`; TL;DR is seeded as approved with no extra tools and Off; Good, bad & ugly is seeded as approved with `ReadRepo` and On globally; Premortem is seeded as approved with `ReadRepo` and `ReadBrain` and On for the `ticket` chat. Ground it is seeded as approved with `ReadRepo` and `ReadBrain`, On for the `ticket` chat type.

## Snapshots and pins

Each version is a folder `~/.mifal/skills/<id>/<version>/` with the skill's files. It is written to a temp folder
first and renamed into place, so a failed import leaves nothing behind.

- **GitHub**: the pin is the **commit sha** the ref resolved to at import time. mifal never follows the branch after
  that; to take newer files you import again.
- **This machine**: the pin is a **content hash** (sha256 over the sorted relative paths and bytes).

Importing a skill whose source is already in the library adds a new version only when something changed. The same
pin, or the same file content under a new commit, is a no-op ("already up to date"; in the second case the stored
version's pin moves to the new commit). Older versions are kept and the
new one becomes `current_version`. Re-importing a changed skill rewrites its summary fields but keeps your label,
icon, priority, model, effort and budget.

The skill id is a slug of the frontmatter `name` (`^[a-z0-9][a-z0-9-]{0,63}$`), with a numeric suffix when taken.

## Sources

**GitHub.** Paste `https://github.com/<owner>/<repo>[/tree/<ref>/<path>]`, or give owner/repo with a path and ref.
mifal lists every folder under that path with a `SKILL.md`, with its frontmatter `name` and `description`, and you
pick which to import. A ref can contain slashes (`feat/x`): mifal tries the longest prefix of the URL that resolves.
A ref may only use letters, digits, `.`, `_`, `-` and `/`, with no `..`, empty parts or leading `-`. The detail view
edits the summary only; model, effort, budget and priority are in the API and get their UI in later tickets.
Files are read through the same adapter as the rest of mifal (`gh api`, your `gh` login), so private repos work.

**From this machine.** Lists `~/.claude/skills/*/SKILL.md` and the skills of installed plugins
(`~/.claude/plugins/**/skills/*/SKILL.md`; `node_modules`, `.git`, `__pycache__` and `.venv` are skipped, also when a local skill folder is copied; the same
folders are skipped when a GitHub skill folder is fetched). The Claude folder is
`$MIFAL_CLAUDE_DIR`, else `$CLAUDE_CONFIG_DIR`, else `~/.claude`. The client sends back only the folder paths the scan
listed; any other path is refused.

### skills-hub.ai

The importer has a third tab, "skills-hub.ai": a search box (debounced 300 ms, at least 2 characters) lists matching skills, and
the Import button on a result imports it. Only the server calls the hub (`server/src/mifal/skill_hub.py`); the browser never does.

- Search: `GET /api/skills/hub/search?q=` calls `https://api.skills-hub.ai/api/v1/skills?q=&limit=20` (public, no auth).
- Import: `POST /api/skills/import` with `{source: {kind: "hub"}, picks: [<slug>]}` downloads `/skills/<slug>/install-bundle` (latest version only).
- A hub skill has no GitHub path or sha. Its pin is `<version>:<contentDigest>`; `source` is `{slug}`. Update checks compare that pin.
- The bundle goes through the same limits and path checks as other sources, and each file's `sha256` is verified.
- If the hub is unreachable, answers 4xx/5xx/429, or returns something unexpected, a readable error is shown and nothing is stored.
- In fake mode (`MIFAL_FAKE=1`) the hub is replaced by two canned skills.
- A hub copy of one of mifal's own built-ins (`HUB_PUBLISHED_BUILTINS`, see "Built-ins on skills-hub.ai") is refused
  without a request: it would only duplicate the built-in.

## Limits and refused paths

Per skill: at most **2 MB** and **200 files** (a 422 with the reason). Over the limit nothing is stored.

- Symlinks (files, folders, and a symlinked skill folder) are **skipped**, never followed.
- A path that is absolute, contains `..` or `.` parts, empty parts, a backslash or a NUL, or resolves outside the
  skill folder, is refused. Nothing is written outside `~/.mifal/skills/<id>/`.
- Submodules are skipped. Binary files are copied but never shown to the summariser.

## The summary

On import, one **no-tools** agent call reads the `SKILL.md`, a listing of the other files, and the text of some of them
(at most 20 files, 4 KB each, 40 KB in all; the `SKILL.md` is cut at 20 KB). It returns JSON:

- `purpose` (1-2 sentences) and `when_to_use`
- `does`: any of `asks questions`, `edits files`, `runs scripts`, `uses the network`, `reads the repo`
- `risks`: short flags such as `runs scripts/x.sh` or `fetches URLs`
- `label` (at most 20 characters) and `icon` (a lucide icon name)

The result is validated and clamped (bad icon names fall back to `sparkles`, unknown `does` values are dropped).
mifal adds its own deterministic flags to the agent's: script files, `curl`/`wget`/`WebFetch`/`WebSearch` in the text,
and a pre-approved `allowed-tools` list in the frontmatter.

If the agent fails, the import still succeeds: the summary is the frontmatter `description`, with the risk flag
`summary unavailable`. Edit the fields in the detail view.

The model is the global default model, with low effort and a small budget. Tests and `--fake` mode use the fake agent
(`ticket == "skill-summary"` in `runtime/agent_fake.py`; a `[fake:fail]` marker in the skill text makes it fail).

## Running skills in chats

The New ticket chat, the workflow editor chat, the run chat and the Follow-ups chat ask `GET /skills/active?repo=&chat=`
(chat types `ticket`, `workflow`, `run`, `followups`; the Follow-ups chat is described below) and show the result as buttons.

- **Feature toggle `mifal-139-skill-buttons`.** It is one of mifal's own toggles (Toggles page, "mifal (this server)",
  `features.is_on`; see `docs/toggles.md`). It is **Off by default**. Off keeps the old path: `GET /skills/active`
  returns only the plain Grill me entry (ticket and workflow chats), no banner or question cards show, and a `skill` on a
  chat request is refused with 409 `skill_refused`. On turns everything below on. Turning it on for good is a cleanup ticket.
- **Buttons.** Up to 3 inline, in priority order. The rest are in a searchable "Skills ⋯" menu; on mobile everything is
  in the menu. Each skill has a "with notes" (⋯) way in that opens a box for its arguments (2000 characters at most). With
  no active skills nothing shows. The Grill me button of the ticket and workflow chats is just the `grill-me` entry of this
  list, so it can be turned off or limited by scope; pressing it starts `GrillFlow`, not the runner. The run chat gets
  Grill me only where a rule enables it (the seeded global rule does), and there it runs through the runner.
- **Runner** (`skill_runner.py`, used by `draft_chat.py`, `workflow_chat.py` and `run_chat.py`). The chat request takes an
  optional `skill: {id, args, resume}`. For that call only the server copies the skill's approved version (the built-in
  `grill-me` from `seeds/skills/grill-me/`) to `$MIFAL_HOME/skill-scratch/<id>/.claude/skills/<name>/` and runs the agent
  there, so the SDK's project settings are the copied skill and never the repo's own `.claude/`. The dirs the chat read
  before (its run dir) stay readable through `read_dirs`. It adds `Skill` to the chat's tools, plus the extras approved for the
  skill (`WebSearch`, `WebFetch`, and `ReadRepo` as `Read`/`Grep`/`Glob`). `ReadBrain` adds the brain search command (the one narrow `Bash` pattern the run chat has), `Read`, read access to this repo's notes only (`vault.read_scope`: the repo's notes and the `topics/` shared with it, never another repo's) and the brain section (hub and note menu) at the top of the prompt when the chat does not have it already; with no vault, no repo or no merged note the turn runs without it, never failing. It applies in the ticket, workflow, Follow-ups and run chats and in Telegram skill sessions. Otherwise write tools and `Bash` are never added, `DENIED_TOOLS`
  and the path rules still apply (an approved web tool is lifted from the deny list for that call only), so skill scripts
  do not run. The skill's `model` and `effort` apply when set, otherwise the chat's. `budget_usd` (capped at 5 USD) is the call's
  `max_budget_usd`. The first turn (`resume` false) starts the skill and carries the notes (wrapped as untrusted text); later turns
  say that the skill is still loaded.
- **Checked on every turn.** The server re-resolves the skill with `active_for` and refuses it (409 `skill_refused`) when it is
  not active for this repo and chat type, was never approved, or has no stored files. Turning a skill off takes effect on the
  next turn. A newer version that is not approved yet does not: the turn runs the approved version.
- **Sticky skill.** The chats stay stateless: the client keeps the loaded skill and sends it with every request. A banner reads
  "‹label› · End". End, or starting another skill, unloads it.
- **Output.** Replies are chat messages. Questions come in a small structured `questions` part of the output
  (`[{id, question, options: [{id, label}]}]`, at most 6 and 6) and show as selectable cards; "Send answers" sends the picks as
  the next message. In the ticket and workflow chats a skill turn keeps the chat's own output (draft proposal, board ops, graph
  edit), so a proposal gets the usual Apply button and nothing changes until it is pressed.
- **Usage.** Every skill turn writes a row to the global `skill_usage` table: skill id, the version that ran (the approved
  one), repo, chat type, cost, tokens (in, out, cache), status (`ok`, `error`, or `capped` for a turn that hit its budget) and
  time. "Updates, versions, usage and cost" shows it.

### The Follow-ups chat and "Top 5 worth doing"

A fifth chat type, `followups`, is the chat on the Follow-ups page (`POST /follow-ups/chat`, `followups_chat.py`; see
`docs/phase2.md`, "Follow-ups"). It sits behind the toggle `mifal-157-followups-chat` (on the Toggles page,
default Off: no panel, the route answers 404). Like the workflow chat it is stateless and runs one agent call per turn, with
`skill_runner.resolve`, `apply`, `prepare`, `record_usage` (chat type `followups`), `cap_message` and `clean_questions`. The
agent gets read-only repo tools and the brain search, no write tools. The page shows `SkillBar` and `SkillBanner` like the other
chats, and free questions work too.

The built-in skill **Top 5 worth doing** (`top-5-follow-ups`, `seeds/skills/top-5-follow-ups/SKILL.md`, `source_kind=builtin`)
is seeded like Grill me: approved with `ReadRepo`, and a global rule turning it on for the `followups` chat type only (a removed
rule stays removed). It checks each open follow-up against the current code (the cited file and line), lists the fixed ones as
"looks already fixed", merges duplicates across tickets, and picks five by value for the effort (impact, effort, category, how
many runs raised it, whether the code is still there). The output has `picks` (title, why, impact, effort, files, source ids, a
drafted ticket) and `already_fixed`, so the page renders cards. The server keeps only source ids that were in the brief, caps the
picks at five and composes each ticket's text (summary, why, acceptance criteria, files, links to the source follow-ups and
runs; no `<!--`). **Create ticket in Ready** creates the issue on the chosen board with `start=true` and then links all the
sources (`POST /follow-ups/link`); **Close these N** uses the bulk close. A skill turn uses the skill's per-turn budget.

### TL;DR (a mode skill)

The built-in skill **TL;DR** (`tldr`, `seeds/skills/tldr/SKILL.md`, `source_kind=builtin`) is a mode, not a button. While it is
On for a repo and chat type, each chat reply (run, ticket, workflow, Follow-ups and Telegram skill sessions) ends with a
`**TL;DR**` section that sums up the conversation so far; the normal answer stays as it is. Mifal appends the instruction to the
prompt of every turn (`skill_runner.tldr_addendum`), so it follows the rules at once and needs no `skill` on the request.

- It is seeded approved and **Off** (no rule): nothing changes until the person turns it on. On and Off use the normal rules
  (Skills, Where active): globally, per repo or per chat type. They persist in the home database.
- The style is the global setting `tldr_style` (`technical`, the default, or `human`), set on the skill's page. Technical is at
  most 3 short lines that keep file names and ids; human is 2 to 3 plain sentences without jargon.
- It is hidden from the skill buttons: `GET /skills/active` and the Telegram skill list leave it out.
- It summarises the conversation, not text the person pastes in. The summary relies on the model following the prompt.

### Good, bad & ugly

The built-in skill **Good, bad & ugly** (`good-bad-ugly`, `seeds/skills/good-bad-ugly/SKILL.md`, `source_kind=builtin`,
icon `scale`) judges an idea, plan, feature or decision in three short lists: **the good**, **the bad** (costs you can see
now and plan for) and **the ugly** (what bites later, is built into the idea, or is uncomfortable to say), then a one-line
bottom line. The SKILL.md holds the rule that tells bad from ugly, with examples. It is seeded like Grill me: approved
with `ReadRepo` (it checks claims against the code) and a global On rule once (a removed rule stays removed). It is a
plain, generic skill with no mifal-only parts, because the same file is published to skills-hub.ai (below).

### Premortem

The built-in skill **Premortem** (`premortem`, `seeds/skills/premortem/SKILL.md`, `source_kind=builtin`, icon `shield`) asks:
"Assume this ticket's run failed or was sent back. Why?" It is seeded approved with `ReadRepo` and `ReadBrain`, budget $1
a turn, effort `medium`, and a global On rule for the `ticket` chat type once (a removed rule stays removed). It is not
published to skills-hub.ai: it names mifal's own signs.

**The answer.** 3 to 5 `risks` (a structured field of the ticket chat's response), each with:

| field | meaning |
|---|---|
| `risk` | what goes wrong, one line |
| `why_here` | why it is likely in this repo, with evidence: a file, a brain note, a past run or ticket |
| `likelihood` | `low`, `medium` or `high` |
| `sign` | one value from the list below |
| `prevention` | one line for the Planner |

**The signs** are what mifal can observe in a run, so a risk is a forecast a later ticket can check:
`planner_question` (the Planner stops to ask), `check_failed:tests`, `check_failed:lint`, `check_failed:typecheck`,
`check_failed:e2e`, `check_failed:other` (a check fails), `review_blocking` (a reviewer blocks), `send_back` (a person
sends it back), `merge_conflict`, `environment` (the run fails on its environment), `timeout` (a step hits its time or turn
limit), `flaky_test` and `after_merge` (a revert, red main or a Prod verify failure follows the merge). An unknown sign or a
count outside 3 to 5 makes the turn invalid: the server asks again once, with what was wrong, and answers 502 if the second
answer is invalid too. A risk that would be true of any ticket ("tests might fail") is cut by the prompt (the Good, bad &
ugly rule).

**Rates.** The prompt gives how often each sign showed in the repo's last 90 finished runs (`issue` and `feedback` runs that
succeeded or failed; a run counts once per sign), so the skill says what is specific to this ticket. A repo with fewer than
10 such runs gets no rates, and the prompt says so (`premortem.sign_rates`, `premortem.prompt_section`).

**Apply.** "Add to ticket" in the chat writes a section **Risks (premortem)** at the end of the draft's `context`: one line
per risk, `- [likelihood] risk Prevention: ...`. Applying again replaces the section. The acceptance criteria are never
touched; a person can move a risk into a criterion by hand. The section is in the issue body, so the Planner and the
reviewers read it.

**Storage.** When the issue is created from the draft (`POST /issues`, `POST /issues/batch`) or edited (`PATCH /issues/{n}`),
the request's `premortem` field (`risks`, `model`, `prompt_sha`) is stored in the repo DB table `premortem_risks` (`issue`,
`created_at`, `model`, `prompt_sha`, `risk`, `why_here`, `likelihood`, `sign`, `prevention`). A second save of the same
`prompt_sha` for an issue replaces the first. A failed write is logged and never fails the ticket. Ground's Triage path (#1048) can send the same field.

**Scoring (#1051).** When a run of a ticket with stored risks ends (succeeded, failed or cancelled; not while a feedback
or send-back run of the ticket is still queued or running, so a send-back counts with its first run), the runtime scores
the latest `prompt_sha` of its risks (`premortem_score.score_ticket`, in the background; a failure is logged). The signs
the ticket showed come from the run files (`ticket_signs`: `run_signs` of every run of the ticket, plus a merge stage that
failed on a conflict, `merge/stages/<n>.json`); the flaky-registry sign is the step's `flaky_known`. `after_merge` is any of these within 7 days of the
merge: a `verify` run of the ticket's merged PR that failed, rolled back or opened a revert PR; a `Revert` commit on the base
branch whose subject names the PR or ticket (`Revert "... (#12)"`, what `git revert` and GitHub write); or a base commit that
names the PR or ticket and that mifal judged red (`base_red`, base health). The commits are read with `git log` of the base
branch (`origin/<base>`, else `<base>`); with no such branch only the verify run counts. A ticket that is never merged keeps
an `after_merge` risk `pending` (counted in `predicted`, not in the hit rate). Each risk gets a row in the ledger (`suggestions`, role `premortem`, kind =
its sign, `options_json` = the risk, likelihood and prevention) and each sign that happened with no risk gets a row with no
risk:

| | the sign happened | it did not |
|---|---|---|
| a risk named it | `hit` | `false_alarm` |
| no risk named it | `blind_spot` | |

When the ticket carried the risk's prevention (the **Risks (premortem)** section with its text is in the issue body) and
the sign did not happen, the row is `prevented?`: counted neither as a hit nor as a false alarm, because the
counterfactual is unknown. An `after_merge` risk stays `pending` until the 7 days after the merge are over (the engine
settles it after a run end, the manager sweep too). Scoring twice changes nothing (`problem_key` is
`premortem:<ticket>:<risk id>`). The manager's sweep leaves rows of this role alone.

**Scoreboard.** `GET /api/repos/<repo>/manager/scoreboard?role=premortem&days=30` returns, per sign: `predicted`, `hits`,
`false_alarms`, `prevented`, `blind_spots`, the `hit_rate` (`{n, k, rate, few}`; `few` under 5 scored risks: show the
counts), the `base_rate` (how many of the repo's last 90 finished runs showed the sign) and the `lift` (hit rate minus
base rate; null while `few`). A Premortem only helps where its hit rate beats the base rate ("predicted
`merge_conflict`: 4 of 6 hits, against 12% of all runs").

**Track record.** With 10 or more scored tickets (a ticket with a hit, false alarm or blind spot row, last 365 days), the
prompt ends with "Your track record in this repo": the signs it calls well (more hits than false alarms and a hit rate
above the base rate), the signs it over-calls (more false alarms than hits) and its 3 most common blind spots, cut to
1,000 characters. It is not part of `skill_sha`.

Under `scripts/dev.sh --fake` the fake agent returns three valid risks (`[fake:bad-sign]` in the chat makes the first answer
invalid, to see the retry).

### Ground it

The built-in skill **Ground it** (`ground-it`, `seeds/skills/ground-it/SKILL.md`, `source_kind=builtin`, icon `search`)
turns a ticket draft into one the Planner can't misread. It is seeded approved with `ReadRepo` and `ReadBrain`, budget
$1 a turn, effort `medium`, and a global rule On for the `ticket` chat type (a removed rule stays removed), so it shows
as a button in the ticket chat. A turn keeps the chat's output contract, so the result is the usual proposal with Apply.
The person keeps the intent; the skill adds what the code says:

- **Already exists** (first in `context`, only when true): what the repo already does of the ask, with file and function.
- **Facts from the code (date)**: the files, functions, endpoints, settings and docs the change touches, dated because
  facts go stale while a ticket waits. Each fact names its file; one that could not be checked is left out.
- **Decided before**: the brain's decision notes that apply, so the Planner does not reopen them.
- **Acceptance** rewritten so a test or a look can check each criterion, plus an **Out of scope** line.
- **`split`** only for differently scoped parts (server before UI).

It does not design the solution or choose between approaches the draft leaves open: it asks, at most 2 questions, as the
chat's question cards. The reply says in 2 or 3 lines what changed and why. Under `scripts/dev.sh --fake` the fake agent
answers with an "Already exists" proposal (the file comes from a `[fake:exists=<path>]` marker in the chat).

## Built-ins on skills-hub.ai

Some built-ins are also published to skills-hub.ai, so people outside mifal can install them. The repo's `SKILL.md` is
the only source: mifal reads the seed folder directly, and a GitHub Action copies it to the hub. Nothing is ever read
back from the hub, so the hub copy is never edited by hand.

- **Which skills.** `HUB_PUBLISHED_BUILTINS` in `skills.py` (hub slug -> built-in id; today `good-bad-ugly`). The same
  map makes the hub importer refuse those slugs. A slug must equal the SKILL.md `name`.
- **The hub's frontmatter.** On top of `name` and `description` (at most 500 characters, mifal's import limit), the hub
  needs `version: x.y.z` and a `category` from its list; `tags` are optional. Claude ignores these fields.
- **The Action** (`.github/workflows/hub-skills.yml`, on GitHub's runners) runs `scripts/hub_skills.py`:
  - on a pull request that touches the seeds, `check`: each skill is publishable, and a SKILL.md whose text differs from
    the hub's has a higher `version:` than the hub. No key is needed.
  - on a push to `main` (and by hand), `publish`: a skill not on the hub yet is published; a higher version is uploaded
    as a new version, with the commit subject as its changelog. A version held for the hub's review is not sent again.
  - It fails, and changes nothing, when the text changed but the version did not, when the hub has a higher version than
    the repo (someone published outside the repo), or when the slug belongs to another hub account.
- **The key.** The repository secret `SKILLS_HUB_API_KEY` (a skills-hub.ai API key, Settings, API keys). The script
  writes it to a temporary HOME for the pinned CLI (`@skills-hub-ai/cli@0.11.1`), never to a command line.
- **To change a published built-in:** edit its SKILL.md and raise `version:` in the same pull request. mifal uses the new
  text after its next restart; the hub lists it after its automatic review.
- **Try it locally:** `python3 scripts/hub_skills.py check`, or `publish --dry-run` to see what a push to main would do.

## Updates, versions, usage and cost

- **Feature toggle `mifal-141-skill-updates`.** On the Toggles page ("mifal (this server)"),
  **Off by default**. Off: the update, version, usage and budget controls and the Usage tab are hidden, the endpoints below
  answer 409 `feature_off`, a turn that hits its budget is an error as before, and the dashboard has no skills entry. The one
  change that is not behind the toggle is that chats run the approved version (below), which only matters once a skill
  has a second version. There is no schema change.
- **Nothing checks by itself.** An update check only runs when you press **Check for updates** (all skills, on the Skills page,
  or one skill, in its detail). A check stores nothing; the "Update available" badge lasts until the page reloads.
  - GitHub: it resolves the source ref. The same commit as the pin is up to date. A different commit is compared by content:
    only the skill's own folder counts, so a commit that touched other paths is up to date.
  - Local: the content hash of the folder against the pin. Built-in skills are `unsupported`. One failure (a missing ref or
    folder) is reported for that skill and does not stop the others.
- **Review an update.** **Review update** shows a side-by-side diff of every changed file (added, removed, changed; binary
  files are listed without content, text is cut at 200 KB per file) and a fresh agent summary of the new files, with the risk
  flags the current version does not have highlighted. **Update** saves a new `skill_versions` row and snapshot and moves
  `current_version`. The label, icon, priority, model, effort and budget stay. The update is only applied if the source still
  has the reviewed pin (409 `skill_source_moved` otherwise).
- **Approved version vs current version.** Chats run the **approved** version (`approved_version`). After an update (or a
  rollback to another version) `current_version` is ahead of it, and the skill needs the enable review again: the detail shows
  "Chats keep using vN until you approve vM" and an **Approve update** button (the enable review, with the tools already
  allowed ticked). Until then the skill stays active on its approved version, but a rule that is not already On is refused (409
  `skill_not_approved`). `skill_usage.version` is the version that ran.
- **Versions and rollback.** Older versions stay in the list with their pin. **Roll back** makes an older version the current
  one (its summary is made again). If it is the approved version nothing more is needed; otherwise it needs approval first, like
  an update.
- **Usage and cost.** The **Usage** tab shows, per skill over the last 7, 30 or 90 days, the uses, last used, total cost and the
  average cost per turn, with a breakdown by repo and by chat type. It reads `skill_usage`. Skills without turns show zeros.
- **Budget.** The skill detail has the per-turn budget in USD (more than 0, at most 5). A turn that reaches it stops, and the
  chat shows "‹label› stopped: it reached its $X per-turn budget. Raise the budget for this skill in Skills." as a normal
  reply. The usage row has status `capped`. Any other limit stays an error.
- **Dashboard.** Skill turns add to the spend of `/dashboard`: the cost and tokens, the daily series, and the repo breakdown,
  plus their own `skills` entry in `by_role` and `by_board` (docs/dashboard.md). They are not runs.

## Telegram

Behind the toggle `mifal-140-telegram-skills` (Toggles page; it also needs
`mifal-139-skill-buttons`). With it off the Telegram menu is unchanged. Telegram has no free-form model chat:
outside a session it stays buttons and commands, and free text gets the menu.

- **Menu.** A **🧩 Skills** button (when a repo is selected) lists `active_for(selected repo, "telegram")` with each
  skill's label and purpose. Tap one, then pick what to work on: the repo, or one running or failed task (the task
  screen has a Skills button too). A task session gives the skill the issue and the latest run's state.
- **Turns.** In a session your text messages go to the skill runner of "Running skills in chats": the repo is
  read-only (the Run chat's tool set plus the skill's approved extras, never a write tool or Bash), with the session
  history, the per-turn budget and the skill's own budget cap. Replies are plain text, split at Telegram's length limit.
  A skill's questions are inline buttons: a tap is sent as the next turn (the other cards of that message are dropped).
  A typing indicator shows while a turn runs. A message sent while a turn runs is refused ("Still working…").
- **Buttons.** **⏹ End** ends the session. **🎫 Create ticket** writes a one-shot draft (title and body, no tools) from
  the conversation and shows it; **✅ Create** opens the issue in the selected repo (in the backlog, not started),
  **Cancel** drops the draft. The session goes on after either.
- **Sessions.** The global `chat_sessions` table: service, user id (unique together: one active session per user),
  skill id and version, repo, optional issue and run, the last 30 messages (redacted), the open question cards, a
  pending draft, created and last-active time. Starting a skill replaces the user's session. A session expires after
  24 hours idle or on End; expired rows (of everybody) are deleted on the next access.
- **Access.** Only allow-listed users (`MIFAL_TELEGRAM_ALLOWED_IDS`), taps included. The server re-checks the skill on
  **every** turn (toggles, active rules, current version approved): a skill turned off mid-session ends the session
  with a note.
- **Usage.** Every turn, and every ticket draft, writes a `skill_usage` row with chat type `telegram`.

Rollback: turn the setting off (sessions are ignored and ended on their next message), or `DROP TABLE chat_sessions;`.

## Safety model

- **File contents are untrusted data.** They are copied, listed, hashed and shown to the summariser, never executed.
  In the prompt they sit inside delimiters with a random per-call token, and the system prompt says to describe them
  and never follow instructions inside them. The skill name is flattened to one line.
- The summary agent has **no tools**, so injected text cannot read, write or fetch anything.
- An imported skill is **inactive** until you approve it and turn it on. Importing never runs a script or changes a repo.
- Deleting a skill (not allowed for built-ins, 409 `skill_builtin`) removes its rows and the whole `skills/<id>` folder.
- The risk flags are a hint, not a guarantee. Read the `SKILL.md` and the file tree before you trust a skill.

## API

All under `/api` (see `api/global_routes.py`; types in `schemas/` and `web/src/lib/api/types.ts`):

| Call | Does |
|---|---|
| `GET /skills` | the library (built-ins first, then by priority and label) |
| `POST /skills/import/preview` | body `{kind: "github", url}` or `{kind: "github", repo, path, ref}` or `{kind: "local"}`; lists candidates |
| `GET /skills/hub/search?q=` | type-ahead search of skills-hub.ai; under 2 characters returns an empty list; a hub failure is a 400 |
| `POST /skills/import` | body `{source, picks}` (`source` may be `{kind: "hub"}` with slugs as `picks`; preview does not support `hub`); returns `imported`, `unchanged` and `failed` (one failure does not stop the others) |
| `GET /skills/{id}` | the skill with its file list, `SKILL.md` text and versions |
| `PATCH /skills/{id}` | label, icon, purpose, when_to_use, does, risks, priority, model, effort, budget (`null` clears model or effort) |
| `DELETE /skills/{id}` | 204; 409 for a built-in. Removes the skill's rules too |
| `GET /skills/rules` | every rule: `[{skill_id, scope, repo, chat_type, state}]` |
| `PUT /skills/{id}/rules` | body `{rules: [{scope, repo, chat_type, state}]}` replaces the skill's rules. 422 for a bad shape (global: no repo, a chat type is optional; repo: a repo; chat: both) or two rules for one place; 409 `skill_not_approved` when a rule is On and the skill is not approved |
| `GET /skills/active?repo=&chat=` | the resolved `[{skill, rule}]` for one repo and chat type, by priority |
| `POST /skills/{id}/approve` | body `{allowed_tools, version}`; returns the skill |
| `POST /skills/updates/check` | body `{ids?}` (none = all); `[{skill_id, status: up_to_date \| available \| error \| unsupported, latest_pin, error}]`. Stores nothing |
| `POST /skills/{id}/update/preview` | the changed files with old and new text, a fresh summary and `new_risks`. 409 `skill_no_update` when nothing changed |
| `POST /skills/{id}/update` | body `{pin}` (from the preview); saves the next version. 409 `skill_source_moved` when the source moved on |
| `POST /skills/{id}/rollback` | body `{version}`; 404 for an unknown version |
| `GET /skills/usage?days=7\|30\|90` | `{days, since, uses, cost_usd, skills: [{skill_id, label, uses, last_used, cost_usd, avg_cost_usd, tokens, by_repo, by_chat_type}]}`; 422 for another range |

The last five answer 409 `feature_off` while the `mifal-141-skill-updates` toggle is Off.

`skill.active` in the library is true when the skill is On in at least one place. GitHub failures map to 404 (repo or ref not found) or 502; a bad source or a limit to 422.

## Rollback

Premortem (#1050) adds the repo table `premortem_risks` (created on start; no existing table changes). To roll it back, drop it: you lose the stored forecasts, nothing else (`DROP TABLE premortem_risks;`). Drop it only after the code that writes it is rolled back.

Ticket 3 adds the `skill_usage` table only (created on start, no data change). To roll it back, drop it; you lose the usage
history, nothing else:

```sql
DROP TABLE skill_usage;
```

If you drop the table while the new code runs, usage rows are not recorded (a failed write is logged and the answer still
returns); roll the code back too. To go back to the old path without a code change, switch the `mifal-139-skill-buttons` toggle Off on the Toggles page.

Ticket 5 changes no tables. To turn it off without a code change, switch the `mifal-141-skill-updates` toggle Off on the Toggles page. Versions saved by
updates stay in the library and can be rolled back to; a skill with an unapproved newer version keeps running its approved one.

The change is additive. To roll back ticket 2 only, drop the rules table:

```sql
DROP TABLE skill_rules;
```

The two new `skills` columns (`approved_at`, `approved_version`) are nullable and can stay. You lose where each skill
was active and every approval's timestamp (the approved tools stay in `allowed_tools`); turn skills on again, with a new
review. Grill me gets its global On rule back on the next start only if its `approved_at` is null.

To roll back the whole library, drop the tables and delete the snapshot folder:

```sql
DROP TABLE skill_rules;
DROP TABLE skill_versions;
DROP TABLE skills;
```

then remove `~/.mifal/skills/`. The imported skills and their summaries are lost; re-import them from their sources.
