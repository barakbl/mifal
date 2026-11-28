# Skills library

mifal keeps a **global library of Claude skills**. You import a skill from GitHub or from this machine, mifal stores
a pinned snapshot of its files, and an agent writes a short summary with risk flags. Everything lives in the global
home (`~/.mifal`, or `$MIFAL_HOME`), not in a repo.

This is ticket 1 of 5 (#136). The library only stores and describes skills: **every skill stays inactive**. There are
no scopes and no chat buttons yet. The built-in `grill-me` row exists so later tickets can attach the Grill me
prompt (still in `grill.py`) to it.

The page is `/skills` (header nav "Skills"), Library tab.

## Storage

Two tables in `~/.mifal/mifal.db`, created by `create_home_tables` and upgraded in place by `ensure_columns`
(additive only; no existing table changes):

| Table | Holds |
|---|---|
| `skills` | `id` (slug, also the folder name), `name`, `source_kind` (`github` \| `local` \| `builtin`), `source` (JSON), `label` (max 20 chars), `icon` (a lucide name), `purpose`, `when_to_use`, `does`, `risks`, `model` and `effort` (null = default), `budget_usd` (default 0.50 per turn), `allowed_tools` (empty), `priority`, `current_version`, `builtin`, `created_at`, `updated_at` |
| `skill_versions` | `skill_id`, `version`, `pin`, `path` of the snapshot, `imported_at` |

`source` is `{repo, path, ref}` for GitHub and `{path}` for a local folder.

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
- Every skill is **inactive**. Importing never runs a script or changes a repo.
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
| `DELETE /skills/{id}` | 204; 409 for a built-in |

GitHub failures map to 404 (repo or ref not found) or 502; a bad source or a limit to 422.

## Rollback

The change is additive. To roll back, drop the two tables and delete the snapshot folder:

```sql
DROP TABLE skill_versions;
DROP TABLE skills;
```

then remove `~/.mifal/skills/`. The imported skills and their summaries are lost; re-import them from their sources.
