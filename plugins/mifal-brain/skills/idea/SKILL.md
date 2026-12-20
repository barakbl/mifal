---
name: idea
description: Save an idea to the mifal Ideas page. Use it when the user says "save this as an idea", "note this idea for mifal", "park this idea" or similar, or when a good side idea comes up that is not part of the current task.
---

# Save an idea

An idea is a one-line note on the repo's Ideas page. It never opens a ticket and nothing goes to GitHub.

## How
1. Write the idea as the user would put it in a note: one to three sentences, the first line is the title. Keep their wording; do not add secrets, tokens or file contents.
2. Run, from the repo (add `--repo owner/name` otherwise):
   ```
   mifal idea add "<the idea>" --source claude --detail "<what the session was about>" --json
   ```
   Add `--tag ui` (repeat for more) only when the user names a tag; without tags, tags are suggested. Use `--dry-run` first when unsure.
3. Tell the user the number: "Saved as idea #N". `mifal idea note N "more"` adds to it later.

## Without the `mifal` command
If `mifal` is not on PATH but the server runs, send an HTTP POST with a JSON body to `http://127.0.0.1:<port>/api/repos/<repo>/ideas` (the port is in the global settings; `<repo>` is the repo id, see `mifal repo list`):

```json
{"text": "<the idea>", "source_kind": "claude", "source_detail": "<session topic>"}
```

The answer holds `idea.id`. If the server is not running, say so and give the text back to the user instead of dropping it.
