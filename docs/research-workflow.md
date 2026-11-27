# Deep research workflow (type `research`)

A ticket on a board whose workflow has type **Research** (template *Deep research*) runs a research instead of a code change. It never pushes a branch or opens a PR.

```
Start -> Research planner -+-- code     -> Single researcher (Opus) ------------+
                           +-- research -> Research swarm (Opus) -> Writer -----+-> Done (deliver: false)
                           +-- deep     -> Einstein (Fable) --------------------+
```

- **Planner** (`agent-research-planner.md`) picks the method: a narrow factual topic goes to one Opus agent, a broad topic that splits into independent questions to the swarm, a deep synthesis-heavy topic (strategy, architecture, design systems, UX) to Einstein. Its reasoning is in `plan.md`. The `deep` planner outcome is new: only an agent with role `planner` may emit it.
- **Einstein** (`agent-einstein.md`) is a `researcher`-role agent on `claude-fable-5-2` with web search and fetch. Its prompt covers method (frame, gather primary sources, cross-check, synthesise) and a design-systems checklist (tokens, components, accessibility, governance, comparisons). Edit the file to change the model, tools or prompt. The Grill me chat's Deep research action also uses this agent's model (see phase1.md, Grill me).
- **End node** with `deliver: false` skips delivery: the last agent's output is copied to `research.md` in the run folder (`.mifal/runtime/<ticket>/runs/<seq>/research.md`, git-ignored) and the run ends `succeeded` with no PR. `GET /api/runs/{ticket}/{seq}/research` serves it.
- **Chat**: on the finished run's page the document is shown above "Chat about this research". The chat sees the document and may propose several follow-up tickets (`open_ticket` actions); each is created in the Backlog only when the person confirms it.
