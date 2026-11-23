---
name: brain
description: Navigate and search the mifal brain, the local knowledge vault of what earlier runs and sessions learned about a repo. Use it before exploring an unfamiliar part of a repo, when a command or setup fails, or when you wonder whether a decision was already made.
---

# The brain

A markdown vault (open it in Obsidian). Notes are compiled by a librarian from raw sources; you only READ it.

## Navigate
1. Start with the briefing: `repos/<owner>/<name>/_hub.md` (already in your context when the session start hook ran).
2. `index.md` lists every note: `[[link]]`, type, one-line summary. Read it to find the note you need.
3. Follow `[[wikilinks]]` (a link `[[uv-sync]]` is the file `uv-sync.md`). Notes live in
   `repos/<owner>/<name>/{gotchas,conventions,decisions}/` and `topics/` (knowledge shared across repos: uv, pytest, gh…).
4. `repos/<owner>/<name>/how-to-run.md` is generated from the repo profile: install, checks, env var names.

## Search (before grep)
```
mifal brain search "<words>" --repo <owner/name>
```
It searches the merged notes of that repo, `topics/` and `index.md` (full text, ranked). Use it before grepping files.

## Rules
- Never edit the vault, and never read `raw/` or other repos' folders: only the librarian writes, and the user approves.
- A note's `verified` date tells you how fresh it is; check the code when it is old.
- When you learn something reusable (a trap, a command that works), put it in your final summary under `## Learnings`.
