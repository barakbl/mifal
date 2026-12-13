# Shared whiteboard

A whiteboard the person and the planner both draw on while brainstorming. First used in the **New ticket** dialog (opened from the Triage page)
(`web/src/features/board/NewTicketDialog.tsx`): the **Whiteboard** button in the footer opens it as a third pane next to
the form and the chat (a third tab below `lg`).

## For the person
Pen (width, colour palette), shapes (rectangle, diamond, ellipse, arrow, line), text, pictures (paste or the image
tool), eraser, move and resize, undo and redo. Clicking elsewhere on the board commits a selection. The engine is
[Excalidraw](https://github.com/excalidraw/excalidraw) (MIT), loaded lazily so the JS only downloads when the board
opens. Its fonts are copied into `dist/excalidraw-assets/fonts` at build time (`vite.config.ts`), so it works offline.

## Turns
Sending a chat message is the turn boundary. The board is session state, like the chat: it is not saved.

- **Split suggestion.** The chat response can also carry an optional `split` (a list of tasks, each with `blocked_by` indexes), filled only for a big task of differently scoped features. See [phase1.md](phase1.md#create-task-with-tabs).
- **The bot reads the board.** `POST /issues/draft/chat` takes an optional `board`:
  `{elements: [{id, type, text, x, y, w, h, color, from, to, count}], image_png_b64}`. `summarizeBoard()` builds
  `elements` (text folded into its shape, arrows carry `from`/`to` ids, strokes and pictures only counted, at most 150).
  When the board has freehand strokes or pictures the client also sends a PNG (longest side 1024 px). The server puts
  the elements in a `# Whiteboard` prompt section; with a PNG it writes `board.png` into the run dir and gives the agent
  the `Read` tool and one more turn. Without a PNG the agent still has no tools.
- **The bot draws.** The response has `board_ops` (at most 40): `{kind: rect|ellipse|diamond|text|arrow, id, x, y, w, h,
  text, color, from, to}`. Arrows connect ops (or elements already on the board) by id; ops without x/y are placed in a
  grid to the right of the existing content, in purple. The client applies them as one undo step. The server drops
  arrows with unknown ends and redacts text.
- **Diagrams.** When asked for a design diagram, the planner also writes a Mermaid block into `proposal.context`.

## Reuse in another bot chat
1. Render `<LazyWhiteboard onChange={setElements} botOps={botOps} handleRef={ref} />` (`components/whiteboard/`).
2. On send, add `board: {elements: summarizeBoard(elements), image_png_b64}` to the request (`needsImage()` says whether a
   PNG is useful; `ref.current.exportPng()` makes it).
3. On the reply, `setBotOps({id: ++n, ops: res.board_ops})`.
4. On the server, reuse `BoardPayload`/`BoardOp` from `schemas/chat.py` and `_board_lines`, `_decode_png`, `_clean_ops` from
   `draft_chat.py`, and tell the agent about the board in its system prompt.
