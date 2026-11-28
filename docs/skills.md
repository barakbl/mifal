# Skills library

mifal keeps a **global library of Claude skills**. You import a skill from GitHub or from this machine, mifal stores
a pinned snapshot of its files, and an agent writes a short summary with risk flags. Everything lives in the global
home (`~/.mifal`, or `$MIFAL_HOME`), not in a repo.

This is tickets 1 and 2 of 5 (#136). Ticket 1 stores and describes skills. Ticket 2 adds **scopes**: where each skill
is active. A skill is off everywhere until a rule turns it on (the built-in Grill me has a seeded global "on" rule).
There are no chat buttons yet (tickets 3 and 4 call the resolver). The built-in `grill-me` row exists so later tickets can attach the
Grill me prompt (still in `grill.py`) to it.

The page is `/skills` (header nav "Skills"), with the Library and **Where active** tabs. `/skills?repo=<repo>` opens
Where active with that repo selected; the repo's settings page has a "Skills" row that links there.

## Storage

Three tables in `~/.mifal/mifal.db`, created by `create_home_tables` and upgraded in place by `ensure_columns`
(additive only; no existing table changes except two nullable columns on `skills`):

| Table | Holds |
|---|---|
| `skills` | `id` (slug, also the folder name), `name`, `source_kind` (`github` \| `local` \| `builtin`), `source` (JSON), `label` (max 20 chars), `icon` (a lucide name), `purpose`, `when_to_use`, `does`, `risks`, `model` and `effort` (null = default), `budget_usd` (default 0.50 per turn), `allowed_tools` (the extra tools approved in the enable review; empty until then), `priority`, `current_version`, `builtin`, `approved_at` and `approved_version` (null until the enable review), `created_at`, `updated_at` |
| `skill_versions` | `skill_id`, `version`, `pin`, `path` of the snapshot, `imported_at` |
| `skill_rules` | `skill_id`, `scope` (`global` \| `repo` \| `chat`), `repo`, `chat_type` (`run` \| `ticket` \| `workflow` \| `telegram`), `state` (`on` \| `off`), `updated_at`. The key is (skill, scope, repo, chat type), so there is at most one row per place. A null repo or chat type is stored as `""` (SQLite treats NULLs as distinct in a key); the API shows `null`. **Inherit = no row.** |

`source` is `{repo, path, ref}` for GitHub and `{path}` for a local folder.

## Scopes and precedence

A rule is **On** or **Off** for one place; with no rule a place **inherits**. The places, from least to most specific:

1. **Global**: everywhere.
2. **Repo**: one registered repo.
3. **Chat type in a repo**: `run`, `ticket`, `workflow` or `telegram` chats of that repo.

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

`POST /skills/{id}/approve` with `{allowed_tools, version}` saves the ticked tools on the skill (`allowed_tools`) with
`approved_at` and `approved_version`. The version must be the skill's current one (409 `skill_version_mismatch`
otherwise). A **new version** (ticket 5) needs approval again: until then the skill drops out of `active_for`. Tools
outside the fixed list are refused (422). The built-in Grill me is seeded as approved with no extra tools.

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

## Safety model

- **File contents are untrusted data.** They are copied, listed, hashed and shown to the summariser, never executed.
  In the prompt they sit inside delimiters with a random per-call token, and the system prompt says to describe them
  and never follow instructions inside them. The skill name is flattened to one line.
- The summary agent has **no tools**, so injected text cannot read, write or fetch anything.
- An imported skill is **inactive** until you approve it and turn it on. Importing never runs a script or changes a repo.
- Deleting a skill (not allowed for built-ins, 409 `skill_builtin`) removes its rows and the whole `skills/<id>` folder.
- The risk flags are a hint, not a guarantee. Read the `SKILL.md` and the file tree before you trust a skill.

## API

All under `/api` (see `api/global_routes.py`; types in `schemas.py` and `web/src/lib/api/types.ts`):

| Call | Does |
|---|---|
| `GET /skills` | the library (built-ins first, then by priority and label) |
| `POST /skills/import/preview` | body `{kind: "github", url}` or `{kind: "github", repo, path, ref}` or `{kind: "local"}`; lists candidates |
| `POST /skills/import` | body `{source, picks}`; returns `imported`, `unchanged` and `failed` (one failure does not stop the others) |
| `GET /skills/{id}` | the skill with its file list, `SKILL.md` text and versions |
| `PATCH /skills/{id}` | label, icon, purpose, when_to_use, does, risks, priority, model, effort, budget (`null` clears model or effort) |
| `DELETE /skills/{id}` | 204; 409 for a built-in. Removes the skill's rules too |
| `GET /skills/rules` | every rule: `[{skill_id, scope, repo, chat_type, state}]` |
| `PUT /skills/{id}/rules` | body `{rules: [{scope, repo, chat_type, state}]}` replaces the skill's rules. 422 for a bad shape (global: no repo or chat type; repo: a repo; chat: both) or two rules for one place; 409 `skill_not_approved` when a rule is On and the skill is not approved |
| `GET /skills/active?repo=&chat=` | the resolved `[{skill, rule}]` for one repo and chat type, by priority |
| `POST /skills/{id}/approve` | body `{allowed_tools, version}`; returns the skill |

`skill.active` in the library is true when the skill is On in at least one place. GitHub failures map to 404 (repo or ref not found) or 502; a bad source or a limit to 422.

## Rollback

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
