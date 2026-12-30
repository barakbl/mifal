# The brain (phase 7)

One local markdown vault, an Obsidian-style folder, that every run (and the user's own Claude Code sessions) learns
into. It follows Andrej Karpathy's "LLM knowledge base" pattern: **raw sources** arrive and are never edited; a
**librarian agent** compiles them into linked notes and a per-repo `log.md` (`index.md` and the note lists in hubs are written by code); **agents query** the brain by reading
the briefing and index and following links; a periodic **lint** keeps it consistent.

It extends phase 6 (`docs/repo-knowledge.md`): `claude_md.py`, `claude_memory.py`, `runtime/retro.py` and the Knowledge
page. The pending diff replaced the phase 6 inbox, which is gone.

## 1. Location

`brain_dir` (global setting; `""` = `<mifal home>/brain`). `$MIFAL_BRAIN_DIR` overrides it. The vault is its own git
repo (branch `main` = merged notes). `.mifal/` is in this repo's `.gitignore`. Tests set `MIFAL_BRAIN_DIR` to a temp
folder; under pytest `brain.py` refuses any other location (like `claude_memory`).

**One vault (issue #715).** The vault of the running service is the only one. The service publishes it in
`GET /api/health` (`brain_dir`), and `mifal brain path`, `brain search`, `brain scope-notes` and the `mifal-brain` hooks
resolve it the same way (`brain_resolve.resolve`): the service's vault, else (service down) `$MIFAL_BRAIN_DIR`, else the
`brain_dir` setting, else `<mifal home>/brain`. A `MIFAL_BRAIN_DIR` that points somewhere else than a running service's
vault is not followed: `mifal brain path` prints the service's vault on stdout and a `note: ... next: ...` line on
stderr (`--json`: `source`, `stale_env`), and the SessionStart hook adds one line to the briefing. The hooks call
`mifal brain path --json`; without the `mifal` command they fall back to `$MIFAL_BRAIN_DIR`, then `~/.mifal/brain`.

**Bringing an older vault back.** `mifal brain import-vault <old vault> [--dry-run]` copies the merged notes (`main` of
the old vault) that the live vault does not have, by path and then by title, to the live vault's *pending* branch, with
`sources: ["imported from <old vault>"]`, so they go through the normal approval diff (never straight to `main`).
Retired notes and notes whose title was refused are skipped; `kind` and `paths` come from the usual passes
(`scope-notes`, the kind migration). `raw/sessions/` notes are copied as they are, so the librarian sees them. It is
safe to run again (a note already pending or merged is skipped). Nothing is deleted from the old vault; a run that finds
everything merged writes `MOVED.md` into it, naming the live vault.

**The doctor check** `brain_vault` ("one brain vault", `mifal doctor`) fails when a known repo's `.mifal/brain` holds
merged notes the live vault lacks (and has no `MOVED.md`), or when `MIFAL_BRAIN_DIR`, in the environment or in the `env`
block of `~/.claude/settings.json`, names another folder than the live vault. The message names both paths and the fix
(remove the `MIFAL_BRAIN_DIR` line, run the import). The Knowledge page shows the vault's path and, when the check
fails, the same message as a banner (`BrainView.vault_problem`).

```
<brain_dir>/
  BRAIN.md   index.md (generated)   repos/<o>/<n>/log.md
  topics/<topic>.md
  repos/<owner>/<name>/{_hub.md, how-to-run.md, gotchas/, conventions/, decisions/}
  raw/{runs,sessions,feedback,inbox,memory}/   untracked; raw/.ingested.json marks compiled entries, raw/.refused.json refused ones
  .index.db                                    untracked, derived
  .pending/wt                                  untracked: the git worktree of the pending branch
```

Note frontmatter: `type` (hub, how-to-run, gotcha, convention, decision, topic, note), `repos`, `sources` (raw ids),
`verified`, `updated`, `team`, `why` and `solves` (one or two plain sentences each for the human reviewer, shown on the pending card as "Why it was added" and "What it solves"). Notes link with `[[wikilinks]]`.

## 2. The brain is the source of truth

All learnings go in, private ones included. mifal writes no Claude Code memory (`MEMORY.md`); the one pointer line to the repo's
`_hub.md` was written by the migration that #265 removed (docs/history.md). A note with `team: true` can be shipped to the repo's CLAUDE.md:
"Open CLAUDE.md PR" (`POST /knowledge/claude-md/pr`) builds one pull request straight from the merged `team: true` notes
that CLAUDE.md does not have yet (`claude_md.team_entries`, `claude_md.open_claude_md_pr`). No store sits in between.

## 3. Writing and approval

Raw entries (`Vault.write_raw`) are written once, redacted with the values of the repo's allowed `.env` variables
(`runtime/redact.Redactor`), never edited. `runtime/retro.py` writes one raw run digest per finished run (steps, check
failures, repairs, review answers, proposed learnings) instead of inbox items.

The other raw sources, all `raw/inbox/` entries written with the repo name:
- **The repair agent** (`executor._offer_learnings`): one entry per learning (at most 10 per repair), with a source line
  (ticket, run, step, check) and the agent's suggested destination.
- **The explorer** (`explorer._knowledge`): one entry per learning, and the CLAUDE.md draft as one entry titled
  `CLAUDE.md proposal` that starts with a line telling the librarian to turn its parts into notes, with `team: true`
  for the parts that belong in CLAUDE.md.

- **The owner** (`mifal brain remember "..." [--why] [--path]... [--kind decision|convention|gotcha]`, or
  `POST /brain/remember`; `brain_remember.py`): one `raw/feedback/` entry in the shape of a decision (`kind_note`,
  `trigger: answer`, `qualified: true`), with a `text_hash` so the same text for the same repo is written once. The
  command asks the running server (which wakes the librarian); with mifal stopped it writes the entry itself and the
  librarian takes it at its next start. Refused inside a mifal agent (`MIFAL_AGENT=1`); agents use `## Learnings`. The
  note the librarian writes waits for approval like any other.

Each of them wakes the librarian (`librarian.schedule`) like the retro. With no vault or no repo name the entries are
logged and dropped.

Only the **librarian** (`runtime/librarian.py`, role `librarian`) writes notes. It works in the vault worktree on the
single **pending branch** and commits there. `GET /brain/pending` returns the per-note diff (`BrainPending`, one
`BrainPendingNote` per changed `.md` file except `index.md`, `BRAIN.md`, the root `log.md` and each repo's `log.md`, which are never listed or ticked (a repo's `log.md` merges with that repo's approval; see "Generated files and per-repo pending"). `_hub.md` is listed). Each carries `trigger`, `evidence` and `runs` (see above) and `why` and `solves`, read from the note's frontmatter keys of the same name (plain sentences written by the librarian, capped at 400 characters; empty when missing, and the UI then shows a fallback). `POST /brain/approve` takes
`accepted` note ids and `refusals` (a reason per unticked note; the older `reasons` text still works and counts as
`other`): unticked notes are reverted on the branch, the rest is merged (`--no-ff`), the
branch and worktree are removed, every refusal is saved to `raw/feedback/` (see "Refusals") and the index
is rebuilt. `POST /brain/reject` discards the branch. Agents read merged notes only.

The branch is one for the whole vault, but a repo's Knowledge page decides only on **its own** notes
(`repos/<owner>/<name>/**`) and `topics/**`: `Vault.pending(repo)`,
`Vault.approve(req, repo)` and `Vault.reject(reasons, repo)`. Other repos' pending notes are never merged by it: they
are put back on a fresh pending branch after the merge. The Knowledge nav badge (`knowledge_pending`) is `Vault.pending_count(repo)` (its
pending notes) plus the raw entries of the repo the librarian has not compiled yet (`BrainView.raw_waiting`). With
nothing to review there is no badge.

### Ask me to approve (setting `brain_approval`)

A per-repo setting in the repo settings, **Brain > Ask me to approve**:

- **Everything** (the default; a repo that never sets it behaves as before). Every note waits for approval.
- **Decisions, conventions and architecture**. Right after a librarian run (`Vault.auto_merge`, called by the librarian after it commits the pending notes), a note of the repo merges without approval when ALL hold: it is added or modified; its `kind` is `test-howto`, `environment` or `flaky-test`; and its evidence checks out (`brain_index.note_evidence_ok`: at least one item backs a claim, and every cited file or symbol is still on the repo's main branch). Everything else waits as today: notes of other kinds, a note with no kind or with evidence that fails, a deleted note, and any change to a hub (`_hub.md`, so a hub's hand-written part always waits). A repo's `log.md` merges with the last note that merges. The other notes stay on the pending branch. If the automatic merge fails, the notes just wait.

- **Only when the judge is not sure** (`brain_approval: "auto"`, issue #1356). A small step, the judge (`runtime/brain_judge.py`), decides each pending note between the librarian's commit and `Vault.auto_merge`. It is not the librarian (it would grade its own work) and not the Challenger (it doubts notes later and never lets one in). It runs inside the librarian's run, under the same vault lock, after an ingest, a kinds pass, a re-check pass and the retire-by-use sweep; mode `judge` (the hourly upkeep, "Run librarian") judges notes that wait without a verdict, such as the pile from before Auto was chosen. In order:
  1. **Hold rules (code, result `ask`; no model can overrule them).** A `decision` unless it has `trigger: answer` and one of its sources is an answer of the owner; a rewrite of a decision (or a change of its `kind` away from `decision`) must add a source that is an answer of the owner, so a re-check rewrite of an owner's decision always waits. A note longer than the judge reads in one go (4000 characters) and a note without a `kind`, a hub, a `topics/` note and a restore wait too. A note that rests on somebody else's text: its `sources` (the ones a rewrite adds) must all be trusted, and so must any `#N` or issue/PR URL its evidence cites. A raw entry is trusted when it has `origin: owner` or `origin: repo`, comes from `raw/sessions/` (the owner's own Claude Code sessions), or its `origin_tickets` and `origin_authors` hold no text of somebody else. A run digest and a repair learning stamp their ticket (and, for a digest, the tickets of the earlier runs behind a confirmed candidate; an older digest names its ticket in its file name), the authors of the issue's comments the run read, and the reviewer of the pull request feedback it worked from. A ticket counts as the owner's only when its author **and the author of every comment saved for it** (`issue.json`) are the repo owner, the account mifal runs as, or an author on the board's auto-merge list; a comment by anybody else (a bot included) makes it foreign, and comments that cannot be read make it `unknown`. Evidence that cites a comment (`#issuecomment`, `#discussion_r`) or a reference in another form (`owner/repo#8`, `PR#8`) is `unknown`. A ticket with no cached issue, an unknown source and a note without any source are `unknown`: they wait too. If a librarian batch held any entry that is not trusted, every note that commit changed waits: for an entry of somebody else with "It was written in a batch that held text somebody else wrote", for an entry whose author is not known (an inbox entry without an origin, such as a design tester's note) with "It was written in a batch that held a text whose author is not known" (foreign wins when both are in the batch; the hold is stored with its reason as `batch_reason`). A note whose added text says to go around a guard, a permission or a check (`--no-verify`, `git commit -n` (and short flags such as `-an`), `HUSKY=0`, `SKIP=<hook>` before a command, `--permission-mode bypassPermissions`, `dangerouslyDisableSandbox`, force push, "skip/bypass/disable ... the check/hook/guard/permission/review", ...). The rule reads a paragraph or list item as one line, so a line break does not hide a phrase; for a rewrite it reads the paragraphs that are new or changed. **It is a list of known phrases, not a guarantee**: a note that goes around a check in other words is left to the model, which is told to answer `ask`. A hub (its hand-written part), a `topics/` note, a restore, a note with no `kind`, and the retirement of a decision. Each has a fixed reason sentence.
  2. **Code checks (no model, result `drop`).** The repo's base branch must be readable (`brain_recheck.base_sha`), else nothing is judged or dropped. `brain_index.note_evidence_ok` false: `drop` with code `wrong` (an owner-answer decision asks instead). An added note that `learning_match.find_match` says restates a merged note, a `topics/` note or an earlier note of the batch: `drop` with code `duplicate`, naming it. Not applied to a retirement.
  3. **One read-only agent call per batch** of at most 10 notes and at most 5 batches a run (the default model, effort `low`, a budget of $0.50 a call, booked with the librarian's cost as ticket `brain-<repo>`; the tools are Read, Glob and Grep, and `read_dirs` is a checkout of the base branch). The brief has the notes and their diffs (marked as data, not instructions), the repo's `CLAUDE.md`, and the titles of every other note. The answer is one JSON line per note: `let_in`, `drop` (with a refusal code: `wrong`, `trivial`, `duplicate`, `out_of_date`, `other`) or `ask`, and one sentence. The prompt says to answer `ask` when unsure, when the note is really a decision, or when it tells the reader to go around a check. A call that fails (an error, a timeout, a status other than `ok` such as a used-up budget), an empty or unreadable answer, and a note the answer does not name or names badly (unknown verdict, a `drop` without a valid code, no sentence, two different lines) leave the note waiting and write no row: **a failure never lets a note in**, and the next hourly pass judges it again. Only a failed call that cost money counts as a try (see below): a usage limit, a lost connection or an agent that did not start costs nothing and is not counted.
  4. **Apply.** A note that changed during the call is left alone. `let_in` merges through `Vault.auto_merge(repo, root, ids=...)` (exactly those notes, whatever their kind) and shows under **Merged without approval** with **Remove**. `drop` takes the note off the pending branch (`Vault.drop_pending`) and is recorded like a refusal (`Vault.record_refusal`, author `judge`: the feedback entry says "The judge refused" and the librarian's brief lists it as `... (judge)`). `ask` waits in the pending diff with the judge's sentence under the title ("The judge is not sure: ...").

  The same judge decides the proposals of the re-check pass (a rewrite) and of **Retire by use** (a retirement). A retirement is one decision on the note that lands in `retired/` with the old path: `let_in` retires it (one **Merged without approval** record; **Remove** restores the note and records "the judge/owner keeps the note", not a refusal), `drop` keeps the note (the unused sweep does not propose it again for 30 days). **Remove** on a retirement also keeps it from coming back for 30 days (a verdict row with `by: owner`, status `overruled`, not listed as dropped), and a later retire proposal of that note waits for the owner whatever the judge would say. A restore always waits. There is no new "on trial" state: a note that got in by itself is watched by the impact measure, the re-check and the Challenger (rule B11), as §13 says.

  Every verdict is one row of `raw/.verdicts.json` (untracked): `id`, `repo`, `path`, `title`, `kind`, `verdict`, `code`, `reason`, `by` (`code` or `judge`), `cost_usd` (a batch's cost divided by its notes), `at`, `sha` (of the pending text: a note is judged again only when it changes), `change` (`added`, `modified`, `retire`) and `status`. Rows are only appended (an earlier `ask` stays, so the dashboard can count them and their cost) and kept 180 days; the newest row of a note stands. A dropped note also keeps its files for 7 days. A hold decided by code is written before the model is called, and a hold that came from a batch (`It was written in a batch that held text somebody else wrote`) stays on a note that is rewritten while it waits. A judge call that fails (or leaves a note out) writes no row. When it cost money (it reported a cost, or a model answered, as with a timeout), it is counted per note text in `raw/.judge-attempts.json`; a call that cost nothing (a usage limit, no connection, the agent did not start) is not counted, so an outage of hours leaves the notes without a verdict instead of turning them into questions. After 3 counted failures the note becomes an `ask` ("The judge could not decide after several tries") so the owner reads it and the hourly pass stops paying for it. The dashboard reads this file.

  The Knowledge page lists the notes the judge dropped in the last 7 days under **Dropped by the judge**, with the code and the sentence, each with **Let it in anyway** (`POST /brain/dropped/let-in`, body `{id}`; refused for a mifal agent with 403). It writes the stored files to main, commits, rebuilds the lists, lists the note under **Merged without approval**, lifts the refusal (the refusal entry is overruled in `raw/.overruled.json`, and the note's sources count as compiled again). It answers 404 for a note that is not in the list (or is older than 7 days), 409 `note_changed` when main changed that note since, and 409 `let_in_failed` when the pending notes also change it.

The Knowledge page lists the notes that merged this way for 7 days under **Merged without approval**, each with **Remove**. Each is recorded in `raw/.auto-merged.json` (the main commit before the merge, and the note's blob after it). Remove (`POST /brain/auto-merged/remove`, body `{id, refusal}`) restores the note as it was before the merge, commits it on main, rebuilds the generated lists and the index, and saves the reason. It answers 404 for a note that is not in the list and 409 `note_changed` when the note was edited after it merged (nothing is undone then). The attention item for brain changes counts only what waits: a merged note is no longer pending.

### Who let a note in (`Mifal-By`)

The merge commit of an approval (`Vault.approve`) is `Approve N note(s)` with a second paragraph, the trailer
`Mifal-By: owner`, `judge` or `evidence`: you approved, the judge let the notes in (`auto_merge` with `ids`), or the
evidence check did (`auto_merge` without). The dashboard's Brain section ([dashboard.md](dashboard.md)) reads who let a
note in from it. Merges from before the trailer have none: their source shows as "not recorded".

### Refusals

Unticking a note in the approval diff, or removing a merged one, takes one click on a reason: `wrong`, `trivial`, `duplicate`, `out_of_date` or `other` (with a line of text, at most 300 characters). Merge stays disabled until every unticked note has one. Every refusal is saved (`Vault.record_refusal`) as an entry in `raw/feedback/` named `<date>-refused-<note id>`: its frontmatter has `refused: true`, `note_title`, `note_kind`, `code`, `reason` and `note_path` (the note's path), and its text has the note's title, kind, the reason and the note itself (about 1,500 characters). The feedback entry is not a source to compile (it is marked ingested at once). The raw entries the note was compiled from (its `sources`) are marked **refused** in `raw/.refused.json` instead of compiled: they never wait for the librarian again. **Discard all** records a refusal only for notes that come with a reason.

Refusing a **retirement** (§13: the re-check or the unused sweep moved a note to `retired/`) means "keep the note". It is
saved (`Vault.record_keep`) as an entry `<date>-kept-<note id>` with `keeps: true`, `note_title`, `code` and `reason`, and
the text "The owner keeps the note `<path>`". It is not a refusal of the note: the title is not in `recent_refusals` or
`refused_titles`, and the raw entries the note came from are not marked refused.

The newest 10 refusals of the repo (`Vault.recent_refusals`) go into the retro brief and the librarian brief as **The owner did not want these**, one line each: `title (kind): code, text`.

### Evidence and the bar (toggle `mifal-153-brain-evidence`)

With the `mifal-153-brain-evidence` toggle on (Toggles page, "mifal (this server)"; off keeps the old behaviour),
a fact needs evidence and has to clear a bar before it becomes a note. Without the toggle the retro's learnings go to
the digest as before (the schema still asks for the fields).

- **Every retro learning has a `trigger` and 1-3 `evidence` items** (`RetroLearning` in `schemas/agents.py`). `trigger` is
  `failure` (a check or command failed), `repair` (a Repair step fixed something), `answer` (a person answered a
  question or a review) or `observation` (none of these). An evidence item is `path:line` in the repo, a
  `` `command` → result ``, or `tr:<id>`, `ev:<id>` or a step id of the run (the same format as the evidence rule in
  the agents' briefs). The retro prompt says a fact without evidence is not a learning, and its brief lists the step
  ids, the review and question answers and the open candidates. A learning that does not validate (no evidence) is
  dropped and counted. Agents' `## Learnings` bullets end with `— evidence: <source>` (`LEARNINGS_RULE`).
- **The runtime checks the evidence** before the digest is written (`runtime/learning_gate.py`): a `path:line` must
  exist (the line too) in the run's worktree at the run's final commit, a command must appear in the run's traces or
  in a check's command and logs, an id must exist in the run's traces, events or steps. One item that checks out is
  enough; the learning keeps only those. A `path:line` whose line is gone is accepted as `path`, and commands are
  compared after `norm_cmd`. A learning with none is dropped, and the digest lists it as
  "dropped: evidence not found: <item> (<reason>)" (see The funnel below).
- **The bar.** `failure`, `repair` and `answer` learnings qualify at once. The bar for an `observation` depends on its
  `kind`. A `decision`, `convention` or `architecture` is made once, so a second sighting never comes: it qualifies when
  its evidence checks out (`NO_SECOND_RUN_KINDS`), and the digest says "Qualified by the kind of learning". These kinds
  never merge without approval (`Vault.auto_merge`), so a person's approval of the brain diff is their check. An
  `environment`, `test-howto` or `flaky-test` observation becomes a **candidate** in
  `raw/.candidates.json` (id, repo, title, body, evidence, the runs that saw it, first and last seen). The retro's
  brief lists the open candidates, and it sets `same_as: <candidate id>` when a learning restates one. A candidate
  qualifies when a **second run** reports it (the same run twice does not count); it is also confirmed when its
  signature appears in a later run's trace, when a failure search would have matched it, or when the person keeps it
  (see The funnel below). A candidate expires only when **both** 30 days (`EXPIRE_DAYS`) **and** the repo's next 20 finished
  runs (`EXPIRE_RUNS`, counted by the gate in `raw/.run-counts.json`) have passed since it was first seen, and never
  later than 180 days (`HARD_CAP_DAYS`): a busy repo behaves as before, a quiet repo keeps its candidates until it has run
  enough to judge them (the Knowledge page lists them under "Seen once" before then). On upgrade a one-time pass
  (`requalify_open`, once per repo, marker `raw/.bar-by-kind.json`) moves the open candidates of the kinds that no
  longer wait to "Proposed learnings" ("Qualified by the new bar"); candidates without a `kind` stay, and candidates
  from before the run counter start their run clock then. The digest and the librarian's brief list it and the librarian writes it to its repo's `log.md` as expired.
- **Only qualifying learnings reach the librarian**, in the digest's "Proposed learnings", each with its trigger,
  evidence and number of runs. The digest also lists "Dropped learnings", "Candidates waiting" and "Candidates
  expired", which are not sources for notes. The librarian writes a note only for a listed learning and puts its
  evidence in the note body under an `Evidence:` line and in the frontmatter (`evidence`, `trigger`, `runs`).
- **Every learning and every note has a `kind`** (`RetroLearning.kind`, the `kind` frontmatter key, a column of
  `.index.db`; a missing or unknown kind fails the schema and the learning is dropped). The retro asks for the first
  three first:
  - `decision`: a choice and its reason ("events go through the bus so the UI refreshes").
  - `convention`: a rule the code follows ("every schema is exported from `schemas/__init__.py`").
  - `architecture`: how parts fit together ("the runner calls the executor, which writes the run record").
  - `environment`: how the machine, a tool or the sandbox must be set up ("run pytest with `MIFAL_BIND_HOST` unset").
  - `flaky-test`: a test that fails at random ("`test_parallel_reviewers_overlap` fails under load").
  - `test-howto`: how to set up one test, fixture or fake.
- **The evidence rule.** The existing check of each item stays (above). On top of it, at least one item that checks
  out must *support* the claim: a `path:line` (or `path: symbol`) or a `` `command` → result `` with a non-empty
  result. A step id, `tr:<id>` or `ev:<id>` says that something happened in the run, not what is true, so alone it
  no longer qualifies ("dropped: evidence not found").
- **What counts as a failure.** `failure` (and `repair`) qualify at once only when a check step of the run failed or
  a Repair step ran, and an evidence item points at that step (its step id, a trace id from it, or its command). An
  error the Coder hit in its own work is an `observation`: the gate turns a `failure` learning without that into one
  and it waits for a second run.
- **Known titles.** The retro's brief lists every note title of the repo (and the CLAUDE.md headings). Above
  `MAX_KNOWN_TITLES` (150) the list is ranked by the words it shares with the run (issue title, step names and
  summaries, changed files), ties in the original order, and the heading says "N of M shown". It is never cut at
  the end of the list.
- **The librarian's frontmatter is checked.** `trigger` is exactly one of `failure`, `repair`, `answer`,
  `observation`, and `kind` one of the six values. A note with anything else is sent back once with the problem in
  the prompt; if the second try is still wrong the run fails ("librarian output refused") and those notes are
  removed, so free text never reaches the approval diff.
- **The kind pass.** Existing notes get a `kind` in one librarian run per repo (`mode "kinds"`): its brief lists the
  notes without one and it only adds the key. It runs from "Run librarian" and after an approval while some note of
  `repos/<repo>/{gotchas,conventions,decisions}/` has no kind (toggle on), and its result goes through the normal
  approval diff. Lint reports "has no kind" for those notes. The Knowledge page shows each note's kind as a badge
  and filters the list by it.
- **The counter.** `raw/.learning-events.jsonl` records every proposed, dropped, candidate, expired and qualified
  learning. `BrainView.learning_stats` (null while the toggle is off) sums the last 30 days; the Knowledge page shows
  it, and each pending card shows the note's trigger, evidence (a `path:line` links to the file on GitHub) and "Seen
  in N runs". "Became notes" counts learnings handed to the librarian, not notes approved later. `dropped_by_reason` breaks the
  dropped count down by reason code, and `expiring_this_week` counts the candidates that can expire within 7 days.
  `by_kind` gives, per window (30 and 90 days) and per kind, proposed, candidates, confirmed and expired, the
  confirmation rate (confirmed / (confirmed + expired); shown only from 5 candidates, below that only the counts) and the
  median days to confirmation, so you can see which kinds are worth proposing; the retro's brief gets one line with them.
  Events carry `learning_kind` from #1039 on; older ones count as "unknown".

#### The funnel (issue #722)

What happens to a learning on its way from the retro to a note, and where it used to leak.

- **Reasons.** The gate records, for every dropped learning, each evidence item and why it failed
  (`learning_gate.explain_evidence`, `EvidenceResult`). The codes: `file_missing` (not in the worktree at the final
  commit), `symbol_missing`, `command_not_in_trace`, `id_unknown` (`tr:`, `ev:` or a step id the run does not have),
  `unparseable`, `no_support` ("only run ids, nothing that supports the claim") and `no_evidence` (the learning
  came without any). The digest says it: `- <title> - dropped: evidence not found: <item> (<reason>); ...`, and the
  `dropped` event carries `reasons`. `LearningStats.dropped_by_reason` sums them, and the counter shows
  "Dropped because: ...".
- **What the check forgives.** A `path:line` whose file exists but whose line is gone holds as the `path` (reason
  `line_moved`; the note keeps the path without the line). A command is matched after `norm_cmd`: `cd <dir> &&`
  prefixes, env assignments (`FOO=bar`, `env -u X`), `uv run`, quotes and whitespace are dropped, on both the item
  and every Bash command, and every `&&` / `;` / pipe segment, of the traces.
- **Replay.** `scripts/replay_learning_gate.py` (and `tests/test_learning_gate_replay.py`) runs a fixture of 60
  dropped learnings through the gate on copies and prints how many now pass and why the rest fail
  (`runtime/learning_replay.py`). Nothing real is read or written. The fixture is synthetic: it is shaped like the
  reasons of the 60 most recent drops in the 13 Dec 2026 report.
- **One retry for the evidence.** When the retro proposed learnings and *every* one of them fails the gate, it is
  asked once more with the same brief plus "Your evidence failed" (each item and its reason) and may correct it.
  The two calls share one `RETRO_BUDGET_USD`: the retry gets what is left and is skipped when nothing is. No retry
  when nothing was proposed or one learning passes; a failed retry keeps the first answer.
- **One fact, one entry (issue #1040).** A learning is compared with what already holds the fact before it becomes a
  candidate (`runtime/learning_match.py`, deterministic, no model call): the open candidates of its repo, the repo's
  notes and `topics/`, and the titles noted in the last 90 days. Two entries match on any of three signals: their
  titles share 60% of the smaller title's words (3 at least; plurals count as one word) or title and body share 30%
  of their words (stop words out, like `make_signature`); their evidence holds the same command after `norm_cmd` (a
  bare `git` or `ls` does not count, and the texts must share two words); or both cite the same `path: symbol` (a bare path is not enough). The new
  learning then counts as a sighting: an open candidate becomes confirmed (`how: restated`, second run); a note gets
  `runs` + 1, `last_confirmed` and the run in `restated_runs` (once per run, written to the merged vault like a
  re-check since no word changes; a note with a change waiting for approval is only logged) and no candidate is
  made; a recent title is only logged. Each sighting of a note or a title logs a `restated` event (note id, run),
  and `learning_stats.restated` counts them. The digest lists every match under "Matched" (`- <title> - matched
  <note or candidate> (restated)`) so a wrong match is visible.
- **Facts about the machine.** An `environment` learning whose evidence names no file of the repo, only commands and
  tools (`sed`, `zsh`, `npm`, `uv`), is a fact about the machine. Its candidate has no repo (`scope: machine`,
  `repos` lists who saw it); a sighting in any repo of the same mifal home confirms it. The digest says `Scope:
  machine (repos: ...)`, and the librarian files the note under `topics/` with `repos:` listing every repo, so every
  repo's agents get it. Facts never cross installations: the vault is per `MIFAL_HOME`.
- **Candidates are confirmed by what happens.** Any of these makes a later run the candidate's second run, without
  the retro restating it: the retro sets `same_as` (`how: same_as`); a restatement the retro did not mark matches
  (`how: restated`, see above); the candidate's `signature` (the longest words
  of its title and of the error text of its command evidence, at most 8) shows up, 2 words and 60% of them, in the
  failing text of the later run (failed checks' output, errored tool results; `how: trace`); or the failure search
  (`brain_index.failure_notes`' query: the command's words and the most frequent words of the last output lines)
  of a failed check shares 3 words with the candidate's title and body (`how: failure_search`). It runs at every
  retro, also when the retro proposed nothing; the run that first saw a candidate never confirms it. A confirmed
  candidate goes to "Proposed learnings" ("Confirmed by: trace") and a `confirmed` event is logged.
- **Seen once.** `BrainView.candidates` lists the open candidates with `expires_at` (first seen + 30 days: "not
  before") and `runs_left` (finished runs of the repo still to wait for). The Knowledge page shows each as "Expires after
  14 more runs, not before 3 Jan" under "Seen once", with **Keep** (`POST /brain/candidates/{id}/keep`: the candidate
  becomes a raw `feedback` entry that qualifies at once, trigger `answer`, so it is a pending note you approve) and
  **Drop** (`.../drop`). `learning_stats.expiring_this_week` and the daily's "Since last daily" block say how many
  expire within 7 days.
- **Decisions.** Three answers write a raw `feedback` entry with `kind_note: decision` and `trigger: answer`
  (`runtime/retro_decisions.py`, called by `Runtime.answer_review`; the manager's answers are not the person's and
  are skipped): each answered question of a Planner (one entry per question), a plan approval whose note changed the
  plan (the note), and the approval of a step whose name says spec, design or brief (the note, else its summary).
  The librarian's brief files them under `repos/<repo>/decisions/` with `kind: decision`.
- **Retro failures.** A failed retro shows "No learnings: the retro failed (<reason>)" with a Retry button on the run
  (`POST /runs/{ticket}/{seq}/retro/retry`, 409 when the retro did not fail). A transient error (timeout, rate limit,
  overloaded, connection) is retried once by itself after `RETRO_RETRY_DELAY_S`; `RetroRecord.error_kind` and
  `attempts` say what happened.
- **Routing (issue #1041).** Some learnings belong elsewhere, and the gate sends them there with a reason the digest
  shows (`runtime/learning_route.py`; the retro prompt says the same, so fewer are proposed):

  | learning | goes |
  |---|---|
  | its claim is a duration ("takes about N s/min") | dropped, reason `duration`: it changes with the machine and the load |
  | `flaky-test` naming a test the flaky registry knows (active, seen in the last 7 days) | dropped, reason `flaky_registry`; its text is kept on the registry row (`flaky.add_text`) and shows in the fix ticket |
  | `flaky-test` naming a test the registry does not know | stays a candidate, with the test id in its body |
  | a lint or type error whose code (`F821`, `[attr-defined]`) the failing output of the run already names | dropped, reason `tool_explains` |

  The reasons count in `dropped_by_reason` like the evidence ones.
- **Fix the source (issue #1041).** A fact that keeps coming back is a bug in its source (an instruction, a doc, the
  environment), not missing knowledge. When a note or candidate was restated or confirmed 3 times within 30 days (the
  `restated` and `confirmed` events of `raw/.learning-events.jsonl`; a restatement counts once per run, a confirmation
  once per event; never for fewer), the manager sweep raises one Inbox item, attention kind `brain_recurring`:
  "Agents keep re-learning <title>" (`runtime/brain_recurring.py`). It shows the fact, each sighting with its run, and
  the likely source: the first line of `CLAUDE.md`, `AGENTS.md`, `docs/`, `scripts/` or `.mifal/agents/` that holds a
  command or `NAME=value` of the evidence (else the environment variable alone). Options:
  - **Open a ticket**, prefilled with the above; the item shows the whole ticket before anything is created.
  - **Report to mifal**, only when the source is one of mifal's own files (a seed prompt or check, a shipped plugin, an
    environment variable) and `manager.report_misses` is on, the same opt-in as the manager's harness review. In
    mifal's own repo there is only the ticket.
  - **Dismiss.** The item key holds a hash of the note's text, so it is not raised again until the text changes.
- **Lint scope.** A repo's page shows its own and `topics/` problems, plus the vault-wide ones (index.md links);
  `brain_index.scope_problems` drops problems about another repo's notes. The librarian forgets a repo's memo entry in
  `raw/.lint-last.json` when its problems are gone.

## 4. The librarian

A runtime-owned task like the retro and baseline tasks (`librarian.schedule`, tracked in the runtime's background
set, cancelled on stop). One run per vault at a time: the pending worktree is shared by every repo and by every mifal
process using the vault, so a run holds an asyncio lock and a flock on `.pending/run.lock` throughout
(`librarian.vault_run_lock`). Raw entries are marked in `raw/.ingested.json` only once their notes are committed to
the pending branch; a run that writes nothing leaves them waiting. Nothing waiting (no new raw entries, and in lint mode no
problems) means **no agent runs**. Its brief holds BRAIN.md, the full list of the repo's notes (title, kind, path: built by code, never cut), the hand-written part of the current hub, the raw entries (capped) and,
for lint, the problems. Tools: Read, Edit, Write, Glob, Grep; cwd is the vault worktree (the only place it can write,
by the path guard); `raw/` is readable via `read_dirs`. `_hub.md` is capped at 1,500 words: one retry, then truncation.
Everything it changed is redacted again before the commit. It may write only to `repos/<owner>/<name>/{gotchas,conventions,decisions}/`, `topics/`, the repo `_hub.md` (above the generated marker) and the repo's own `log.md`; other files are sent back once, then removed before the commit (`brain.stray_notes` / `remove_strays`).

When a digest has no learning that passed the gate, no agent starts (§11).

**Owner choices (board manager, `docs/manager.md`).** Every choice the owner makes on a manager item is a raw `feedback`
entry (kind of problem, cause, options offered, the choice, the reason if given) that asks the librarian to fold it into
`repos/<owner>/<name>/conventions/how-the-owner-handles-<kind>.md`, titled "How the owner handles <kind>". The manager's
brief reads the merged note.

## 5. Sharing with Claude Code: the `mifal-brain` plugin

`plugins/mifal-brain/`: a `brain` skill (navigate; `mifal brain search` before grep), a SessionStart hook (repo from the
git remote, prints `repos/<owner>/<name>/_hub.md`) and a SessionEnd hook (writes `raw/sessions/<id>.md`: the repo and a
pointer to the transcript). mifal's agents load it through the Agent SDK `plugins` option
(`agent_sdk._brain_plugins`, claude-agent-sdk 0.2.183).

**How agents use the brain.** mifal does not rely on plugin hooks firing for SDK-launched agents (tests never call a
real Claude; mifal sets `MIFAL_AGENT=1` in every agent's environment and both hook scripts exit at once when it is
set). Instead the brief carries a brain section (`brief.brain_section`, used by `build_brief` and `build_repair_brief`;
the executor computes it once per step in `_brain_context`, and leaves it out when the vault does not exist or has no
merged notes):

- **The hub:** the merged `_hub.md`, unchanged, capped at 1,500 words.
- **A note menu** (`brain_index.note_menu`, built from `list_notes`, merged notes only): one line per note of the repo's
  folder and `topics/`, `- [[id]] (type): summary`. The id is the path relative to the brain folder without `.md`, and
  the brief states the brain folder once, so an agent can `Read` `<vault>/<id>.md` directly. Ranked by relevance to the
  task (word overlap with the issue text and the changed or planned files), then gotchas, decisions, conventions,
  topics, then by path. The hub, `how-to-run`, other repos' notes and `raw/` are never listed. Capped at 80 lines and
  8,000 characters (about 46 notes fit), ending with "…and N more: search with the command above".
- **The real path and a search command** that needs nothing on PATH:
  `"<python>" -m mifal brain search "<words>" --repo <owner/name> --vault "<vault>"` (`python -m mifal` is
  `mifal/__main__.py`). It is offered only to roles that can run it (`roles.can_search`): the coder, repairer and
  explorer have full Bash; the planner, reviewer and researcher get exactly one extra tool pattern,
  `Bash(<python> -m mifal brain search:*)` (`roles.brain_search_tool`, added by `tools_for(..., brain=True)`). The path
  guard allows it and allows `Read` of the repo's folder and `topics/`, never another repo's.
- **Role guidance**, one sentence: the planner checks the `decisions/` and `conventions/` notes (only the folders that
  have notes) before asking the person and does not ask what a note answers; the coder reads the gotchas that match the
  files or commands involved before running checks or changing setup; the reviewer checks the conventions and gotchas
  that match the changed files and reads them before judging (the hub stays, so reviewers share the conventions the
  other roles have); the repairer searches the brain for the failing command and key error text before diagnosing.
- **Automatic search on failures:** when a check fails, the runtime searches the brain for the failing command and the
  last error lines (`brain_index.failure_notes`, any word matching, ranked by bm25) and inlines the bodies of the top
  3 notes (1,500 characters each) under "Notes that match this failure", in the repair brief and in the Coder's fix
  pass. No match, no section.
- **Roles:** planner, coder, reviewer, repairer, researcher and the run chat's orchestrator get the section. Workflow
  and draft chat do not.

**The librarian's layout.** The librarian writes only to `repos/<owner>/<name>/{gotchas,conventions,decisions}/`,
`topics/`, the repo's `_hub.md` and `log.md`; its brief says so. Edits to `index.md`, the root `log.md` or the generated part of a hub are dropped (`brain_gen.drop_generated_edits`) and its other changes kept. After a run, any other markdown file it
added or changed (`brain.stray_notes`) is sent back to it once to move, and what is left is removed before the commit
(`brain.remove_strays`). `lint` flags strays that are already in the vault ("outside the vault layout"), and after every
approval a lint run is scheduled (it costs no agent run when there is nothing to fix).

**Measuring use.** The run digest (`retro.run_digest`) has a "Brain use" line per agent step: vault reads and brain
searches counted from the step's trace (`retro.brain_use`), and which notes were read. A vault read is a tool call
whose input mentions the vault path. A search is only a Bash command that runs `mifal brain search`; the words inside an
Edit or a grep do not count (see section 11, "A real search"). There is no embedding search; the only automatic retrieval is the failure search above.

**Install for interactive Claude Code:** the repo root is a local marketplace (`.claude-plugin/marketplace.json`).
Run `/plugin marketplace add <path to this repo>`, then `/plugin install mifal-brain@mifal`; it then loads in every
session. For a single session without installing, start Claude Code with
`claude --plugin-dir <this repo>/plugins/mifal-brain`. The hooks find the vault with `mifal brain path --json` (the service's vault, also with a stale
`$MIFAL_BRAIN_DIR`, which they say so), else `$MIFAL_BRAIN_DIR`, else `~/.mifal/brain`.

## 6. Read scope

An agent working in a repo may read, read-only, only `repos/<owner>/<name>/`, `topics/` and `index.md`
(`Vault.read_scope` → `AgentRequest.read_dirs` in `executor._read_dirs`). Everything else under `MIFAL_HOME` and
`.mifal/` stays blocked by the path guard. Only the librarian can write, and only in its vault worktree.

## 7. Cadence

- After each run (retro): the digest is written and the librarian is scheduled (batched with waiting session notes).
- `Runtime.maybe_brain` (called from the hub's profile loop, de-duplicated with `brain.claim` like `maybe_reverify`):
  a daily sweep for repos with session notes waiting, a weekly lint, and a lint (plus a regenerated `how-to-run.md`)
  when the profile's setup fingerprint changes. Lints only run for a repo that already has a merged note. Lint fixes go into the same pending diff.
- `POST /api/repos/{repo}/brain/candidates/{id}/keep` and `/drop` keep a seen-once candidate (it becomes a pending
  note) or forget it; both return the `BrainView`, which now has `candidates`. A failed retro is rerun with
  `POST /api/runs/{ticket}/{seq}/retro/retry` (409 when it did not fail).
- `POST /brain/remember` (`{text, why, paths, kind, source}`) writes the owner's entry above and wakes the librarian;
  403 `agent_refused` with the `X-Mifal-Agent: 1` header, 422 for bad input.
- `POST /brain/update` ("Run librarian" on the Knowledge page) runs the librarian and a lint for the repo. It is
  not needed after approving: merged notes are live at once. `librarian.plan` decides first, and the route returns
  `{started: false, reason}` without spending an agent run when nothing is waiting and the brain lints clean, or when
  the only lint problems are exactly those the last finished lint run was given (`raw/.lint-last.json`; retried after
  `LINT_RETRY_S`, 7 days, or as soon as new entries arrive or the problems change). A failed run is not remembered.
- **Notes stay true** (toggle `mifal-153-brain-evidence`): `brain_index.lint(vault, repo_root, repo)` checks the
  evidence of the repo's notes (frontmatter `evidence`, else the body's `Evidence:` line) against the repo's current
  main branch (origin's HEAD, else `main`, `master`, `HEAD`). A cited file that is gone, or a cited symbol
  (`path: name`) that is no longer in it, is reported as "`<note> cites missing code: <item>`"; the librarian gets it
  as a lint problem and updates or removes the note through the normal pending diff. A line number is only a hint:
  only the file is checked for `path:line`. Commands and run ids cannot be re-checked and are ignored. The lint run
  of the librarian also sets `verified` to today on every note whose cited code all still exists (a metadata-only
  commit on the merged branch); a new digest that confirms a note's fact does the same, through the librarian. The
  page's own lint (`GET /brain`) never writes, and adds "cites missing code" and `learning_stats` only while
  the `mifal-153-brain-evidence` toggle is on (it reads the repo's main tree once per call and caches symbol checks per commit). The 90-day stale flag therefore means "nothing has confirmed this in 90
  days", not "the librarian wrote it 90 days ago".

## 8. Generated index and search

On every merge `brain_index.rebuild` rebuilds `<brain>/.index.db` from the files (it can be deleted at any time):
`notes` (frontmatter), `links` (backlinks, orphans, broken links), `note_sources` (which raw entries a note came
from) and an FTS5 table. `mifal brain search "<q>" --repo <owner/name>` (and `GET /brain/search`) searches only that
repo's folder and `topics/` (never the generated `index.md`). `brain_index.lint` reports index links to
missing notes, broken and ambiguous links, links into another repo's folder (`topics/` is allowed), notes outside the layout (not under `repos/<owner>/<name>/` or
`topics/`: agents never read them), an over-long hub and stale (`verified` > 90 days) notes. No embeddings.

**Links** (`brain_index._resolve`): `[[repos/acme/app/how-to-run]]` (an exact path) always resolves to that note. A bare
name resolves when it is unique in the vault; every repo has `_hub` and `how-to-run`, so a shared name resolves to the
note in the linking note's own `repos/<owner>/<name>/` folder, and is reported as ambiguous otherwise (e.g. from
`topics/`). Wikilinks inside code (`` `[[link]]` ``, fenced blocks) are examples, not links, and links in `log.md`
(history) are never reported as broken.

## 9. API and UI

`GET /api/repos/{repo}/brain` (view: pending diff, notes, waiting raw count, lint, `learning_stats`), `/pending`, `/notes`, `/search?q=`,
`POST /approve`, `/reject`, `/auto-merged/remove`, `/update`; the view also has `approval` and `auto_merged`. SSE event `brain`. The Knowledge page shows the pending diff with a
checkbox per note (an unticked note takes a reason: five chips, "Other" with a line of text), the "Merged without approval" list, an approve bar, the note list with stale/orphan markers,
Shown / Delivered / Last used per note (§11) and `obsidian://open?path=…` links; browsing happens in Obsidian.
`GET /brain/impact` (per note: delivered, relevant, with it, missed, fixed after, last delivered, flags, `filler_off_since`; the 7-day `summary`
and the `baseline`) feeds the Impact view (`?view=impact`, §12). `POST /brain/notes/{id}/filler` `{on: true}` turns a note's filler use back on.

## 9b. The Map tab (issue #870)

The Knowledge page has a **Map** tab (`?view=map`) next to the note list: one repo's notes as boxes on a zoomable canvas.
It is read-only; editing and retiring stay in the pending-diff flow.

- `GET /api/repos/{repo}/brain/map` → `{repo, notes, links, positions}`. `notes` are the repo's merged notes (with the usage
  counters of §11) plus the `topics/` notes they link to; each has a `cluster` (its type folder: hub, how-to-run, gotcha,
  convention, decision, topic, note). `links` come from the index (`src` is the linking note, `dst` is `?target` and
  `broken: true` when the link does not resolve). `?scope=whole` (default `repo`) answers with the notes of every repo and
  the shared topics, `scope: "whole"` and no positions: the web draws each repo as a cluster (Whole brain toggle). The
  response keeps `together` (the used-together edges of #872 read it), so the planned removal (d1) was dropped: the change
  is additive (`scope` field and query param), not breaking.
- `PUT /api/repos/{repo}/brain/map/positions` `{positions: {noteId: {x, y} | null}}` merges dragged box positions (`null`
  forgets one). They are kept per repo, on the server, in `<repo>/.mifal/runtime/brain-map.json` (git-ignored, written
  atomically, at most 2000 per repo, finite numbers within ±1e6); the vault is never written. Ids that are no longer notes
  are dropped when the map is read.
- **Map health** (#871): each note has `health`, a list of `stale` (verified over 90 days ago, or a re-check is queued),
  `pending` (changed in the pending diff), `broken` (it has a link that resolves to nothing), `never` (shown to agents but
  never opened, cited or inlined) and `new` (updated in the last 7 days). The hub has none. The web strip above the map
  counts them for the repo (the counts ignore the filter itself), a click filters the boxes (any of the chosen), and the
  chip removes the filter. When no note is stale, pending, broken or never opened, the strip says so and shows no counts.
- Layout (web, `features/knowledge/map/layout.ts`): `_hub` at the centre, one block per cluster on a ring around it, notes in a
  grid sorted by id (so the same notes land in the same places); saved positions win over it. Colour = cluster, box size =
  `opened + cited` on a log scale (3 sizes).
- 300 notes stay readable by level of detail from the zoom: full box (≥ 0.6), title only (≥ 0.3), colour chip with a large
  cluster label (below), links thinned and, with more than 600 of them, hidden when zoomed far out. Only boxes on screen are
  in the page (`onlyRenderVisibleElements`).
- Search, filters and edges (issue #872): the search box matches title, summary and id; the matches get a ring, the other
  boxes dim, and Enter or a click on a result flies to the note. Filters (type, health any-of: stale, pending, broken,
  never opened, new, repo) dim the notes they leave out and show as removable chips with "Showing X of Y notes". Edge chips:
  links (always on), same run (shared `sources`, dashed), same code paths (shared evidence files, dotted) and used together
  (notes opened in the same step, solid, thicker with more steps). `GET /brain/map` adds `paths` and `pending` to each note
  and `together` (`{a, b, weight}`, the 2000 heaviest pairs, read from the step folders' `brain.json`).

### Map side panel (issue #873)

Clicking a box (or Enter / Space on a focused one) opens a panel for that note: a right slide-in on desktop, a bottom sheet
below 768 px. The note is kept in the URL (`?view=map&note=<id>`), so a reload or a shared link reopens it. Tabs: Overview,
Usage, History, Links; "Read the full note" shows the rendered text. The panel is read-only: editing stays in the pending diff.

- `GET /api/repos/{repo}/brain/notes/{id}` answers `BrainNoteDetail` (`schemas/brain_map.py`, built by `brain_note.py`): the
  note, its text and frontmatter (`why`, `solves`, `trigger`, `evidence`, `paths`), a `pending` flag, `uses` (one row per
  step folder whose `brain.json` lists the note, newest first, at most 50; ticket, run and step come from the folder path,
  the time from the file), `history` (the last 20 git versions with their diff, each cut at 20 000 characters), the repo's
  `log.md` lines that mention it, the answered re-checks, links out and in, broken links, and the related notes (used
  together = in the same `opened` or `cited` list, same source run, same code paths). Nothing is written. An id that is not a
  note of this repo (or a topic), or that holds `..`, is a 404 `not_found`.
- `POST …/notes/{id}/recheck` (202) queues the note with the reason `manual` (`brain_recheck.enqueue_manual`) and answers
  `{queued, position}`; `queued` is false when the note already waits. The librarian drains it like any other re-check.

### Ask about this note (issue #874)

A button in the side panel opens a chat about the note. It is read-only: one agent turn per question (`brain_ask.py`) with
only the read tools (`READ_ONLY_TOOLS` and the brain search), run from the repo root. The brief holds the note text, why and
solves, its sources, the usage rows and counters, the evidence and the code paths it cites (the agent reads them itself).
The note is data, not instructions. Secrets in the reply are masked.

- `GET …/notes/{id}/ask` answers the kept chat (`BrainAskChat`: messages, each answer's `cost_usd`, `total_cost_usd`).
  `POST …/notes/{id}/ask` `{question}` runs a turn and answers the chat; an agent failure is a 502 `ask_failed` and
  nothing is kept (the client retries); a second question while one runs is a 409 `ask_busy`.
- Chats are kept per note in `<repo>/.mifal/runtime/brain-ask/<sha1(id)[:16]>.json` (not in the database, not in the vault).
  Chats of notes that no longer exist are dropped lazily.
- The agent may add a `proposal` (the whole new text of the note, without frontmatter). `POST …/notes/{id}/ask/propose`
  `{index}` ("Propose fix", 202) writes it into the pending worktree under the vault run lock, keeping the note's
  frontmatter, and commits `Proposed fix for <title>`. The person approves it on the Notes tab like any librarian change;
  nothing reaches main without it. A message without a proposal, or one already sent, is a 409. So is a note that already has
  a waiting change (`proposal_refused`: "This note already has a change that waits for you. Approve or reject it first."):
  a proposal never replaces what waits for the owner.
- Fake mode (`--fake`): `[fake:fail]` in the question fails the turn, `[fake:fix]` answers with a proposal.

## 10. Migration

The one-time migration of the inbox and the `mifal-*.md` memory notes into the brain was removed in #265 (see
`docs/history.md`). A repo that still has old inbox items is refused until it is migrated with the version named there.

## 11. Usage records: which notes agents use

Every agent step that had a brain section in its prompt (the planner, coder, reviewers, research sub-agents and
repairers) writes `brain.json` in its step folder when it ends, also when it failed. Fields:

| Field | Meaning |
|---|---|
| `shown` | notes listed in the prompt's note menu, plus the repo's hub (`repos/<repo>/_hub`) |
| `inlined` | notes put into the prompt after a failed check (the failure notes) |
| `injected` | with the scoped pack on (§12): the notes put into the prompt in full (they are also in `shown`, so the counters keep working) |
| `reasons` | with the scoped pack on: why each injected note was picked, `{id: reason}`: `failure` (names the failing test or an error line), `paths` (its `paths` match the step's files), `text` (it meets the text minimum) or `filler` (steps from before #720 only: filled up to 6 with no match). Steps from before this field have none: they count as delivered, not relevant |
| `bytes` | the size of the prompt's brain section (core and notes), for the "brain per prompt" average |
| `opened` | vault notes the agent read: a `Read`, or a Bash `cat`/`head`/`tail`/`sed`/… of a file in the vault, from `trace.jsonl`. `raw/`, `.index.db` and `.git` do not count |
| `cited` | notes named in the step's final output as `[[id]]` or by their vault path; only notes that exist |
| `searches` | real search commands |

A note id is its path in the vault without `.md`. **A real search** is a Bash command line that runs
`mifal brain search …` or `python -m mifal brain search …` (also behind `cd … &&`, a pipe or `uv run`). A tool input
that only contains those words (an Edit, a grep, an `echo`) is not a search. The run digest's "Brain use" lines use the
same rule.

**Counters.** The repo's database (table `brain_note_use`) holds, per note, how many steps had it
shown, inlined, opened and cited, and `last_used`. They are updated when a step ends (+1 per step and note). `last_used`
is the last step that opened, cited or inlined the note; being shown does not count. The counters are derived data:
`mifal brain rebuild-usage [--repo-dir <repo>]` recomputes them from the step folders alone (also done once, when the
Knowledge page loads a repo that has no counters yet). A step folder with a trace but no `brain.json` (older runs)
counts what the trace and `output.md` show (opened, cited), not shown or inlined. Rebuilding is also the way to fix
drift, for example after deleting run folders.

**Delivered and relevant.** `brain_note_use` also counts, per note, `delivered` (prompts the note went into in full,
whatever the reason: `injected` in `brain.json`) and `relevant` (those whose reason is `failure` or `paths`), with
`last_delivered` and `last_relevant`. Both are added by the same `apply` and recomputed by `rebuild-usage` from the step
folders, like the other counters. Being delivered does not move `last_used`. Agents hardly ever open a note (2 opens in
4,645 steps on 20 Dec 2026), so *opened* alone says little: a note reaches an agent when mifal puts it into the prompt.
The owner's "filler back on" switch (§12, table `brain_filler_override`) is not derived: `rebuild-usage` keeps it.

**Reading the Knowledge list.** Each note shows *Shown* (steps whose prompt listed it), *Delivered* (prompts it went
into in full) and *Last used*. Sort by Title, Shown, Delivered or Last used (the arrow flips the direction); "Never opened"
keeps the notes no agent has read. A note delivered often with no relevant delivery is filler (see the Impact view, §12). On the
phone the three numbers sit under the title.

**The librarian skips quiet digests.** With learning evidence on (toggle `mifal-153-brain-evidence`), when every waiting
raw entry is a run digest without a "Proposed learnings" section, nothing passed the gate: no agent starts. The code
appends `ingest <repo>: N raw entries, nothing qualified` to `repos/<owner>/<name>/log.md` on the pending branch and marks the entries
ingested. Feedback and other entries, lint runs and runs with expired candidates still start the agent.

## 12. Scoped pack (toggle `mifal-260-brain-pack`)

Agents rarely open the notes a menu lists (research of 30 Nov 2026: 84 of 97 notes never opened), so with the toggle
on the runtime chooses the notes and puts them in the prompt in full. **Off** (the default) is the hub and the note
menu of §5, byte for byte.

**What a prompt gets** (Planner, Coder, reviewers, repairer; research steps keep the hub and menu): the *core*, the
line that says where the brain is and how to search it, up to 8 full notes (none when nothing is relevant) and one sentence of guidance. No hub, no
menu. The whole section is at most 8 KB (`brain_pack.SECTION_CAP`); a note that does not fit the room left is skipped,
never cut.

**The core** (`brain_pack.core_for`) is at most 300 words per repo: the hub's prose (its map of the code) without
link lists, code blocks and any line with a command, plus pointers to the files in the repo's `docs/`. Commands come
from the repo profile (the "Commands (detected)" table of the repository context), so they appear once.

**Selection** (`brain_pack.select`, pure: the same input gives the same notes). Candidates are the merged notes of the
repo and `topics/`, never the hub, `how-to-run` or the index, and never a note meant for other roles (`roles`, below).
Only *relevant* notes can be picked: one that names the failure, one whose `paths` match the files, or one that matches
the text (the minimum below). Relevant notes are sorted by, in order:
1. the note names the failing test or an error line (a failed check only; matched on the output tail, never on the
   command);
2. the note's `paths` globs match the step's files;
3. the full-text score (bm25, any word) against the failing test names and error lines, else the issue text;
4. the role's kind of note, only as a tie-breaker: Planner decisions, conventions, topics; Coder gotchas, how-tos,
   conventions; reviewers conventions, gotchas; repairer gotchas;
5. the use counters of §11 (opened + cited); the reviewers do not use them, because the reviewers of a round must get
   the same prompt (#214) and the counters change while they run;
6. the note id.

**The minimum for a text match** (`brain_pack._text_matches`). One common word is not a match. A word of the query (the
failing test names and error lines, else the issue text) is *rare* when at most 10% of the candidate notes (and at least
3 notes) contain it in title or body (`RARE_SHARE`, `RARE_MIN_DOCS`). A note matches by text when at least 2 different
rare words are in its title or body (`TEXT_MIN_RARE_TERMS`), or one rare word of the query is in its title (a common word in a title does not count). Words are compared after a light stem (`handles` = `handle`). A note below that
is *filler* and is not picked.

**No padding.** The pack is never filled up: it has 0 to 8 relevant notes (`MAX_NOTES`), as many as fit the room.

**The step's files**: the plan's `files` for the Planner's and the first Coder step (the paths named in the issue text
when the plan has none; for the Planner, the issue's paths and the branch diff), the branch diff for fix rounds and
reviewers; for the repairer the paths in the failing output and the issue. After a failed check, the Coder's pack is
chosen by the output tail and the separate "Notes that match this failure" section is not added.

**`paths`** is a list of globs in a note's frontmatter (`server/src/mifal/brain*.py`, `web/**`); a note without it is
unscoped and can only be picked by a failure or the text. The librarian is asked to write `paths` on new notes. For existing notes,
`mifal brain scope-notes --repo <owner/name> [--repo-dir <repo>]` (`brain_migration.scope_notes`) fills `paths` from the
code a note's evidence cites and the existing files named in backticks in its text (three or more files in one folder
become `folder/**`). The edits go to the pending branch and through the normal approval diff. A note that already has
`paths` or cites no existing file is skipped, so the command can run again safely.

**`roles`** is a list in a note's frontmatter (`planner`, `coder`, `reviewer`, `repairer`, `manager`): the note goes
only to those roles. A note without it goes to all roles of the pack, except a note named `how-the-owner-handles-*`,
which counts as `roles: [manager]`: the board manager writes it for itself and reads it as before (`runtime/manager/learn.py`),
and no pack gets it. New manager notes are written with the field (the raw entry asks the librarian for it). The index
stores it (`notes.roles`, schema version 5).

`brain.json` lists the notes put in the prompt in `injected` (§11), with the reason of each in `reasons`.

### Why a note was picked, and whether it helps (issue #1192)

**Reasons.** `brain_pack.select` returns `Pack.reasons`: per chosen note, `failure` (it names the failing test or an
error line, `brain_pack.failure_match`), else `paths` (its `paths` match the files), else `text` (it meets the text minimum). `filler` (the old fill-up to 6
with no match) only appears in `brain.json` of steps before #720; `select` no longer picks filler. `filler` and `text`
are not *relevant* deliveries (§11).

**Impact measure** (`runtime/brain_impact.py`; derived from the step folders and the counters, recomputable, no agent call).
A note *warns about* a failed check when it would match the check's output the way the pack does
(`brain_index.failure_query` and `brain_pack.failure_match`, on the note's current text). For every failed check step
and each note that warns about it:
- **with it**: the note was in the `injected` of the Coder step whose work the check tested (the nearest earlier Coder);
- **missed delivery**: the note existed but was not (also when that step has no `brain.json`);
- **fixed after**: the note was in the next Coder's prompt (the fix round) and the next try of the same check passed.

Per note: deliveries, relevant deliveries, failures with it, missed deliveries, fixed after (n of m), last delivered.
For comparison, the *baseline* is the same fix rate for failed checks no note warns about. The Impact view (Knowledge,
`?view=impact`) lists one row per note, sortable, with the flags *only ever filler* (delivered, never relevant),
*failure still happens with it*, *missed delivery* and *cites code that changed* (the lint's "cites missing code"), and a
summary of the last 7 days: steps, brain bytes per prompt (average), the share of notes that were filler, failures a note
warns about (with it / missed). On the phone the three main numbers (Delivered, With it, Missed) sit under the title. The
daily's "Since last daily" has one line: failures a note warns about, how many with the note missing, notes flagged
since the last daily; nothing when there were none (docs/daily.md).

**Automatic actions.** The measure only watches what agents get, except for three things; none edits a note.
1. **Filler off.** A note with no relevant delivery for 30 days (`last_relevant`, else its own date) that is itself older
   than 30 days (its `updated` or `verified` day, else its file's time) is no longer taken as filler
   (`select(filler_off=…)`; since #720 the pack picks no filler, so this has no effect on it and the flag only keeps
   describing older deliveries). The Impact view and the
   note's Usage tab say "Not used as filler since <day>" with a "Turn filler back on" button (`POST …/filler`,
   table `brain_filler_override`); the 30 days then count from that day.
   The Challenger may also turn a note's filler off by hand (#1217, table `brain_filler_off`): it holds until a later "on".
2. **Failure with the note.** A note whose warned-about failure happened while it was in the prompt 2 times or more in
   30 days is queued for the librarian (`brain_recheck`, reason `failure-with-note`) with the evidence (runs, check step,
   failing lines).
3. **Missed delivery.** A note with 2 or more missed deliveries in 30 days is queued the same way (reason
   `missed-delivery`).

The queueing runs at the start of the librarian's re-check pass (`librarian._queue_measured`); a note with an open row
for the same reason, or queued for it in the last 30 days, is not queued again. The re-check brief prints the evidence
and asks for rewording (failure with the note) or for `paths` or wording that would have matched (missed delivery). The
librarian's answer is a change on the pending branch: **everything it proposes still goes through the pending diff the owner
approves**, nothing edits or retires a note without that.

## 13. Re-checking notes (issue #264)

Nothing used to correct or remove a note when the code it describes changed. Three things now do.

**The queue.** When a PR merges into the base branch, every merged note of that repo is queued (table `brain_recheck` in
the repo's DB) when a file the PR changed is under the note's `paths` (reason `paths`) or is a file the note cites in its
evidence (`evidence`). A note is queued once: a second merge adds its files to the open row. An unrelated merge queues
nothing. Two more reasons need no merge: `command` (a note, or the hub, states an install, test, lint, typecheck or build
command in backticks that is not part of the repo profile's command of that kind; a run on one file is not compared; a
note comes back for this at most once a week) and `no-evidence` (a note that cites nothing, queued once; the pass adds a
`path:line`, or retires it when it looked for the code and did not find it).

**Reading the repo.** The agent of the pass can read the repo: Read, Glob and Grep on a detached `git worktree` of the
base branch tip (the tree `brain_index.note_evidence_ok` checks, not the live checkout, which may be on another branch
or dirty), made under the run folder for the pass and removed after it. The brief says where it is. It is read-only
(the agent's working folder is the vault, and a write anywhere but a listed note is undone), secret files are closed
(`AgentRequest.deny_secrets`) and so are `.mifal/prod` and `.mifal/sandbox`. When the repo cannot be read (no checkout, no
base branch, no worktree) the pass does not run: nothing is asked, the rows stay queued and the log has one line. The
try still counts for the hour (the fetch of the base branch happens after the claim), so the next one is an hour later.

**The pass.** The librarian mode `recheck` runs at most once an hour per repo (`brain.claim` on `raw/.recheck.json`),
takes at most 10 queued notes, oldest first, and one agent call with a budget of $0.50, booked with the librarian's cost.
It does not run, and does not spend the hour, while nothing is queued. For each note the brief has the note, the repo's
commands and the capped diff of the files that queued it. The answer is one JSON line per note:
- `confirmed`: the note gets `last_confirmed` (the day) and `confirmed_commit` in its frontmatter. It changes no word, so
  it is written straight to the merged vault like a `verified` bump.
- `rewrite`: the agent edits the note. The change goes through the approval setting of §3: it waits in the pending diff
  ("Ask me to approve: everything"), or merges at once when the note's kind is `test-howto`, `environment` or
  `flaky-test` and its evidence checks out ("decisions"), or goes through the judge ("Only when the judge is not sure").
- `retire`: the note moves (`git mv`) to `repos/<owner>/<name>/retired/`, with `retired`, `retired_from` and
  `retired_reason` in its frontmatter. That is a pending change too and follows the same rule ("Retire by use" always waits
  for the owner, except in Auto, where the judge decides it too). For a note without
  evidence `retire` needs what was looked for and not found, or what the code says instead.
- `unsure`: the agent could not check the note. "I could not check" is never a reason to retire. The note stays as it
  is, no pending change is made, and the row is closed with the sentence why. It is asked again 30 days after that
  answer at the earliest (`UNSURE_DAYS`), or when a merge touches its `paths` or cited files.
A note with no usable answer stays queued for the next pass.

**The second look.** Before the pass could read the repo, it answered `retire` for `no-evidence` notes without seeing
any code. `Runtime.maybe_brain` (`brain_recheck.requeue_blind`) queues each such note that is still in the brain (the
retirement was refused or never merged) once more, with the reason `blind-retired`; calling it again changes nothing.
Two notes of `barakbl/mifal` that were retired this way in early December are queued with the reason `restore-check`
(`BLIND_RETIRED`): when the answer is `confirmed`, the pass proposes to restore the note (a `git mv` back to
`retired_from`, in the pending diff, never merged without the owner); any other answer leaves it retired.

**Refusing a retirement** (unticking the retire in the pending diff) means "keep the note": it is saved as "The owner
keeps the note `<path>`" with the reason, not as a refusal of the note (see "Refusals" in §3). The librarian and the retro
do not read it as "the owner did not want this". The same holds for refusing a restore proposal (§ second look): it is
saved as "The owner keeps the note `<path>` retired", and a restore, like a retire, is approved with both halves together.

**Retired notes** are outside the index, the hub and index lists, the prompts, the pack and lint; they stay in git.
`GET /brain/retired` lists them and `POST /brain/restore` moves one back to `retired_from` (else `gotchas/`) and into the
index; it answers 409 when that path is taken.

**Retire by use.** Once a day (mode `unused`, code only, no agent call) every `test-howto` note that no step opened,
cited or inlined in 30 days (`last_used` of the counters in §11) and that is itself older than 30 days is moved to
`retired/` in the pending diff. "Shown" has no date, so being shown does not count as use. Only `test-howto` notes are
proposed, never a `decision`. These proposals are never merged without the owner, whatever the setting.

The Knowledge page shows "Confirmed on <date>" or "Re-check pending" on each note and has a "Retired" filter with a
Restore button per note. `Runtime.maybe_brain` queues the notes without evidence and schedules both modes.

## Generated files and per-repo pending

Code writes these, never the librarian (`server/src/mifal/brain_gen.py`):

- **`index.md`**: every merged note, grouped by repo (`topics/` first): link, type, kind, one-line summary and paths.
  Rebuilt after every merge into `main` (approval, how-to-run sync). Deterministic: no dates. Nobody edits it.
- **A hub's note list**: a hub keeps its hand-written part (frontmatter included) above the line
  `<!-- mifal:generated -->`; code rewrites everything below it. The hand-written part is returned byte for byte. A hub
  without the line gets it appended. The 1,500-word cap and the briefing agents' hub use the hand-written part only.
- **The librarian's note list**: `build_brief` gets every note of the repo and `topics/` (id, type, kind, title), from the
  pending worktree, uncut.
- **Per-repo log**: `repos/<owner>/<name>/log.md`. Only that repo's approval merges it. The root `log.md` is frozen
  history and has no writer.

An approval for repo A merges A's notes and A's `log.md`, even when no note is ticked. B's notes, hub and log, any change
to the root `index.md` or root `log.md` are not merged: B's files are put back on a fresh pending branch unchanged. If main cannot be merged into pending, `ensure_pending` aborts the merge and raises.

### When both branches changed a note

mifal stamps merged notes (`verified`, `last_confirmed`, `runs`) while an edit of the same note waits on the pending
branch. Two changed lines next to each other are a conflict for git, so one stamp stopped the librarian, and every
approval, for the whole vault. When git reports a conflict, `Vault._merge` (both directions: main into pending, and an
approval into main) merges each such note field by field (`server/src/mifal/brain_merge.py`):

- a field only one side changed: that side's value; `verified` and `updated`: the later day; `last_confirmed` and
  `confirmed_commit`: together, from the side that looked last; lists: both sides' additions and removals; `runs`: both
  sides' sightings added up;
- the text: git's own merge of the text alone;
- a note one side deleted or retired and the other only stamped stays deleted.

Any other field or sentence changed in two ways is a real conflict. Then nothing is merged, both branches stay as they
were, and the error names the notes. To settle one, make the note the same on both branches, or refuse the waiting edit.

Lint has no orphan or "not listed in index.md" rule (the index lists every note). A note under `repos/A/` that links
into `repos/B/` is a problem.

### Migration (data: the vault's files)

`Hub.start` runs `brain_gen.migrate` once (best effort; a failure is logged and retried at the next start). It skips a
vault without git, one with the marker `raw/.generated-v1`, and one whose run lock a librarian holds. It (1) sets pending
hub, `index.md` and `log.md` edits aside, (2) splits the root `log.md` by the `owner/name` each line names into the
per-repo logs (lines naming no repo stay), rewrites `BRAIN.md`, rebuilds the index and every hub list in one commit,
(3) merges main into pending and puts each pending hub's hand-written part back. No note file is changed. Rollback: the
old files are in git history of the vault (`git -C <brain> revert <commit>` for the "Migrate to a generated index..."
commit), then delete `raw/.generated-v1`; the per-repo logs and hub lists would be lost with it.
