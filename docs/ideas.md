# Ideas

An idea is a one-line note that grows into a brief and then a ticket (design: `docs/design/976-*`). Ideas belong to one repo
and live in its database (`<repo>/.mifal/mifal.db`) and under `<repo>/.mifal/runtime/ideas/<id>/`; nothing goes to GitHub.

## The detail page (`/r/:repo/ideas/:id`)

A full-window page: header (back, title, maturity and status chips, tags, source), a labelled action row (Move to Triage,
Close or Reopen, Delete), the jump bar (Grill me, Review, Chat; their logic is ticket #1145), then notes, the brief, files,
the sketch and links. Action row and jump bar buttons are 44 px high at every width.

- **Ready** is only suggested (`ready_suggested`); the owner confirms with *Mark Ready* (`PATCH maturity=ready`).
- **In work** shows the ticket number(s) and the state of the first ticket from the issue cache (open, closed, merged).
  A ticket closed without a merge does not reopen the idea: the page offers *Reopen idea*.
- **Close** keeps the idea (searchable, listed with `include_closed`); **Reopen** goes back to Ready when there is a brief,
  else Shaping. **Delete** is permanent and also removes the files; the page waits 8 s (`DELETE_UNDO_MS`) so *Undo* can
  cancel it, and sends it when the wait ends or the page is left.

## The brief

Markdown with `## ` sections: Problem, Who it is for, Shape of a solution, Scope, Open questions, Risks. Every save is a
row in `idea_brief_versions` (`PUT /ideas/:id/brief`; the same text makes no version; the owner's edits are by `you`).
*Restore vN* saves the old text as a new version. The page compares two versions as a line diff.

## Files, sketch, links

- Files: `POST /ideas/:id/files?name=` with the raw bytes as the body, at most 10 MB (`ideas.MAX_FILE_BYTES`; over it is
  `413` with an `error … next:` message). They are stored under a generated name, never the client's path, and are served
  with `nosniff`; only images show inline.
- Sketch: the Excalidraw scene is saved as JSON on the idea (`PUT /ideas/:id/sketch`, with a PNG thumbnail). The AI draws
  by queuing shapes with `POST /ideas/:id/sketch/ops`; the open whiteboard polls `GET /ideas/:id/sketch` while `drawing`.
- Links: a URL (http or https), a ticket of the repo, a brain note id or another idea.
- `cost_usd` on the idea is the total cost shown on the page (later tickets add to it).

CLI: `mifal idea show|brief|close|reopen|link` (see `public/agents/cli.md`).
