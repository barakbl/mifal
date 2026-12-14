# Brain Map: the brain as boxes and connections on a zoomable canvas with a per-note side panel

<!-- has-ui: true -->

## Goals
- Let a person see the vault as boxes on a zoomable canvas, with the connections between notes
- Show what each note says, when and why it was added, which agents and tickets use it, and whether it is healthy
- Let a person dig into any note: usage, history, links, sources, and ask about it
- Show what needs attention right away, through a health summary strip that filters on click
- Produce demos of the Map, then split them into build tickets (an umbrella) at Finish

## Users
- The mifal owner and team members who want to understand what the brain has learned
- People who review pending brain changes and decide what to re-check

## Screens
- **Map, one repo**: Zoomable canvas with the repo's _hub in the middle and clusters by type around it (how-to-run, gotchas, conventions, decisions, topics). It has a health summary strip, search, filters, edge toggle chips, a 'Whole brain' toggle and fit to screen.
  - default view
  - zoomed out, all clusters
  - zoomed in, readable boxes
  - empty brain (a new repo)
  - a repo with 300 notes
  - loading
  - error
  - all healthy (no health counts)
- **Health summary strip**: Small strip over the map with counts such as '4 stale, 2 pending, 1 broken'. Clicking a count applies that health filter.
  - counts shown
  - filter active (removable chip)
  - all healthy
  - phone: scrollable chip row under the top bar
- **Whole brain**: Every repo shown at once, each repo as a cluster.
  - several repos
  - a repo with few notes
  - a repo with 300 notes
- **Search and filters**: Search flies to the note and highlights matches. Filters by type, health (stale, never opened, pending, broken) and repo.
  - matches highlighted
  - no matches
  - filters applied (e.g. never opened)
- **Focus mode**: Click a box to dim everything except it and its neighbours, with a breadcrumb back. All edge kinds show for the focused note.
  - 1 hop
  - 2 hops
- **Edge toggles**: [[links]] are always drawn as arrows. Chips toggle same source run, same code paths and used together (thicker = more often), each with its own line style.
  - links only
  - links + used together
  - all on
- **Side panel**: Slides in from the right for the selected note. Tabs: Overview, Usage, History, Links. Actions: full rendered note text, Open in Obsidian, open the sources, Re-check now, Ask about this note.
  - Overview
  - Usage
  - History
  - Links
  - full note text
  - loading
  - re-check queued
  - note not found
- **Ask about this note**: Read-only chat with an agent that has the note, its sources, its usage and the code it cites. Cost is shown per answer, and chats are kept per note. Propose fix goes to the pending diff.
  - empty
  - asking
  - answered
  - Propose fix offered
  - error
- **Note health on boxes**: Box markers: faded = never opened, amber dot = stale or queued for re-check, red = broken link, dashed border = pending in the diff, New badge for notes changed in the last 7 days.
  - stale
  - pending
  - broken link
  - never opened
  - new
- **Phone**: Touch-first canvas: pinch to zoom, drag to pan, tap a box for the bottom sheet. Search and filters in a top bar, edge toggles in a menu.
  - map
  - bottom sheet
  - top bar with search and filters
  - edges menu

## Data shown
- Note type, kind and title
- Repo and cluster
- Usage counts per note (shown, opened, cited, inlined) and last_used
- Which ticket, run, step and agent role used the note (from brain.json)
- why and solves
- Added and updated dates, verified and last_confirmed
- Sources (raw run ids) and evidence (step, command, path:line)
- Code paths cited by the note
- Links: in, out, broken or ambiguous, plus same-source, same-paths and used-together relations
- Health: stale (verified older than 90 days), never opened, broken links, queued for re-check, pending in the diff
- History: git versions with dates and diffs, log.md lines, re-check results (confirmed / rewrite / retire)
- Health summary counts for the current scope
- Ask chat messages and cost per answer

## Constraints
- Place: a new Map tab on the Knowledge page, next to the note list
- Read-only with light actions. Editing and retiring stay in the pending-diff flow
- Scope: one repo's brain (its notes plus the topics they link to), with a 'Whole brain' toggle that shows every repo as a cluster
- Layout: _hub in the middle, clusters by type around it, auto layout, draggable boxes with remembered positions, zoom, pan and fit to screen
- Box look: color = type, size = how much agents use it (opened and cited)
- Edges: [[links]] always drawn as arrows from the linking note. Three toggleable kinds, each with its own line style. In focus mode all kinds show for the focused note
- Opening view: plain map plus a small health summary strip whose counts apply a filter on click
- The side panel is a right-hand slide-in on desktop and a bottom sheet on a phone
- Ask chat: read-only, cost shown per answer, chats kept per note, Propose fix goes to the pending diff for approval
- Design for 10 to 300 notes per repo
- Must work in light and dark, on mobile and desktop, at production polish
- Deliverable is demos with realistic fake data. At Finish, split into build tickets that each ship something usable

## Out of scope
- Editing a note's text from the Map
- Embeddings and semantic clustering
- Changing the vault layout

## Open questions
- Do the health strip counts follow the current scope (one repo or whole brain) and the active filters?
- Can several health filters be on at once, and do they combine as 'or' or 'and'?
- Does 'New' (last 7 days) get its own chip in the strip, or stay a badge only?
- How should a repo with 300 notes keep the map readable (grouping, level of detail when zoomed out)?
- Where are saved box positions stored (per person, per browser, or per repo)?

## Answers
- Where are saved box positions stored (per person, per browser, or per repo)? → Coder decides
- How should a repo with 300 notes keep the map readable (grouping, level of detail when zoomed out)? → Coder decides
- Does 'New' (last 7 days) get its own chip in the strip, or stay a badge only? → Coder decides
- Do the health strip counts follow the current scope (one repo or whole brain) and the active filters? → Coder decides
- Can several health filters be on at once, and do they combine as 'or' or 'and'? → Coder decides
