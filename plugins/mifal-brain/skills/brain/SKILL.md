---
name: brain
description: Search the mifal brain, the vault of what earlier runs learned about a repo. Use it when a command, check or setup failed (search the command and the error text), before asking the user a question (a decision or convention may already answer it), and before touching setup, env or tests (gotchas live there).
---

# The brain

A markdown vault (open it in Obsidian). Notes are compiled by a librarian from raw sources; you only READ it.

## Navigate
1. Start with the briefing: `repos/<owner>/<name>/_hub.md` (already in your context when the session start hook ran).
2. `index.md` is generated and lists every note: `[[link]]`, type, kind, one-line summary. Read it to find the note you need.
3. Follow `[[wikilinks]]` (a link `[[uv-sync]]` is the file `uv-sync.md`). Notes live in
   `repos/<owner>/<name>/{gotchas,conventions,decisions}/` and `topics/` (knowledge shared across repos: uv, pytest, gh…).
4. `repos/<owner>/<name>/how-to-run.md` is generated from the repo profile: install, checks, env var names.

## Search (before grep)
```
mifal brain search "<words>" --repo <owner/name>
```
Without `mifal` on PATH (agents), run the module with the absolute interpreter and vault:
```
MIFAL_BRAIN_DIR="<vault>" "<python>" -m mifal brain search "<words>" --repo <owner/name>
```
It searches the merged notes of that repo, and `topics/` (full text, ranked). Use it before grepping files.

## Rules
- Never edit the vault, and never read `raw/` or other repos' folders: only the librarian writes, and the user approves.
- When the user says "remember this", or decides something about the repo that other agents should know, offer
  `mifal brain remember "<the decision>" --why "<why>" --path <code path>` (`--kind decision|convention|gotcha`; add
  `--dry-run` to show it first) and run it only after a yes. The librarian writes the note and the user approves it on
  the Knowledge page. Editing the vault by hand stays forbidden. Inside a mifal agent (`MIFAL_AGENT=1`) the command is refused: use `## Learnings`.
- A note's `verified` date tells you how fresh it is; check the code when it is old.
- When you learn something reusable (a trap, a command that works), put it in your final summary under `## Learnings`.
