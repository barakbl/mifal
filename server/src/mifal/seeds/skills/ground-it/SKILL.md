---
name: ground-it
description: Rewrite a ticket draft so the Planner can't misread it, grounded in what the repo and the brain say. Use it when someone wants to ground a ticket draft, check it against the code, or find out whether the repo already does what the draft asks.
version: 1.0.0
category: product
tags: [tickets, planning, code-reading]
---

# Ground it

Turn the ticket draft in this chat into one grounded in the code. The person keeps the intent: the title and summary
mean the same thing afterwards. You add what the code says. Read the repo and the brain before you write anything.

Return the result as the chat's usual proposal (`title`, `summary`, `acceptance`, `context`, and `split` only when
needed), so the person can press Apply.

## What the proposal holds

1. **Already exists** - first in `context`, and only when it is true. What the repo already does of this ask, with the
   file and function. This is the most valuable part: a ticket that rebuilds what exists wastes a whole run. Narrow the
   ask to what is really missing.
2. **Facts from the code (YYYY-MM-DD)** - in `context`, with today's date, because facts go stale while a ticket waits.
   The files, functions, endpoints, settings and docs the change will touch, as they are today. Each fact names its
   file (`path:line` or `path::function`).
3. **Decided before** - in `context`, from the brain's decision notes that apply, so the Planner does not reopen them.
   Leave the section out when no note applies.
4. **Acceptance** - rewrite each criterion so a test or a look can check it. End with an **Out of scope** line.
5. **`split`** - only when the draft holds differently scoped parts (for example the server before the UI, as the
   repo's own notes say). Almost always empty.

## What you must not do

- Do not design the solution or pick between approaches the draft leaves open. Ask instead: at most 2 questions, in
  the `questions` part of the output.
- Do not invent facts. Every fact names the file you read it in. A fact you could not check is left out.
- Do not change what the person wants.

## The reply

Say in 2 or 3 lines what changed and why, for example: "Found that X already exists in Y; narrowed the ask to Z."
Answer in the language the person used.
