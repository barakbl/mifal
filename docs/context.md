# What each agent got (issue #714)

To improve what agents are given, we need to see it. A step keeps the prompt mifal wrote (`prompt.md`), but that is a
small part of what the model works with: the Claude Code system prompt, the tool definitions, MCP and skill listings and
the file reads that pile up are not in it. Every finished agent step writes `context.json` in its step folder, and the
**Context** tab of the step (next to Output / Trace / Prompt) shows it.

## `context.json`

| Field | What it holds |
|---|---|
| `sections` | The prompt by source: `id`, `title`, `source` (a file path, a note id or `runtime`), `chars`, `tokens`, `cut`. |
| `hidden` | What the session loaded: tools, MCP servers, skills, commands, plugins, agents and the CLAUDE.md / settings files, each tagged `repo`, `mifal` or `personal`. |
| `turns` | The usage of each model turn: input, cache read, cache write, output, `context` (input + cache read + cache write) and `compaction`. |
| `heaviest` | The five largest tool results: tool, command or path, tokens, and the trace entry. |
| `first_turn_tokens`, `overhead_tokens` | The first turn's real context size, and what is left of it after the prompt (the preset, tool definitions, MCP listings). |
| `start_tokens`, `peak_tokens`, `warnings` | The numbers the run page and the repo view use. |

**Sections are recorded, not parsed.** `build_brief`, `build_research_brief`, `build_repair_brief` and
`build_findings_check_brief` (`runtime/brief.py`) record each section as they assemble it. The executor
reconciles them with the text actually sent (`context_report.reconcile`): the join strings and a retry note become one
`separators` section, and a prompt cut to the size limit shrinks its biggest sections and flags them `cut`. So the sections always add up to
the prompt length (system prompt + separator + prompt). The brain briefing is one section plus one section per inlined note
(`brain_note:<id>`).

**Tokens are estimates.** Each section's tokens are `ceil(chars / 3.5)`; the file says so (`"estimate": "chars/3.5"`).
The real number comes from the first turn's usage, which is a total (`first_turn_tokens`), never split per section.

## The hidden context and `personal`

The SDK runner keeps the `init` system message (model, tools, MCP servers, slash commands, skills, plugins, agents) and every
`commands_changed` message, and the executor tags each item (`runtime/context_report.py`, `classify`):

- **personal**: a claude.ai connector (`claude.ai …`, `mcp__claude_ai_…`), anything in the owner's `~/.claude`, and any plugin or
  skill that is neither the repo's nor mifal's. It came from the owner's user setup or claude.ai account.
- **mifal**: the Claude Code built-in tools and skills, and the plugins mifal passes (`mifal-brain`).
- **repo**: the repo's `.claude/` skills, commands and agents, its MCP servers (`.mcp.json`), CLAUDE.md and settings files.

Mifal passes `setting_sources=["project"]` and turns the claude.ai connectors off (below), yet a session can still load
personal items; they are recorded and flagged. Plugins are tagged by their path, so a plugin installed under the repo is `repo`.

## Per-turn usage

`TraceMapper` (`runtime/agent_sdk.py`) puts `{usage, context, turn, compaction}` in the `data` of the first trace entry of each
assistant turn, and `{tokens}` (an estimate) on each `tool_result`. A repeat of the same API response (the SDK splits one into a
message per block) and a sub-agent's messages are not new turns. A turn is marked as a compaction after the CLI's
`compact_boundary` message, or when the context drops by more than 40% between two turns.

## The Context tab and the run page

- **Starting context**: one stacked bar (the system preset, tools and MCP; the personal items; each prompt section) in tokens. Click a
  section to open the Prompt tab at that section. Under `sm` the bar is a list.
- **Growth**: context size per turn, with compactions marked.
- **Heaviest tool results**: the top 5, with a link to the trace entry.
- **What the session loaded**: the hidden items with their origin.
- The run page shows the context per step, the largest step and a warning count.
- The dashboard shows **Agent context** for one repo: the median starting and peak context by role over 30 days
  (`GET /api/repos/{repo}/context`) and each section's size over time, so a growing section (the brain briefing, inlined
  notes, findings) is easy to see.
- A run without `context.json` shows "No context data for this run".

## Tokens and context sizes on the run screen (#748)

Two kinds of number sit on the run screen. Do not add them up against each other.

- **Tokens** are usage: fresh input + cache read + cache write + output, added over every turn. The header number, a
  step's hover and the step detail all use this total with the same four-part split. The steps add up to the header,
  plus a "Merge and other calls" line for agent calls on the run that no step carries (merge stage, conflict calls).
  Most agent usage goes through the prompt cache, so cache read and write are most of the total and the cost.
- **Context size** is how big the prompt was on one turn (input + cache read + cache write of that turn). It is a size,
  not usage: the Context tab and the run summary's "start → peak per turn" show it, always labelled "context size".

The shared helpers are in `web/src/lib/format-run.ts` (`totalTokens`, `formatTokenSplit`, `otherTokens`).

## Warnings

A step shows a chip when:

- its starting prompt is over `context.warn_prompt_tokens` (a top-level key of `.mifal/config.yaml`, default 20000), or
- a section is more than 2x its median for that role over the last 30 days (at least 3 earlier steps), or
- the owner's personal setup was loaded.

These are for tuning. They never become attention items and never stop a run.

## Keeping the hidden overhead small (#924)

The overhead is what the session carries before mifal's prompt: Claude Code's preset system prompt plus the definitions of
the tools the model can see. `allowed_tools` is only a permission list, so on its own the model still got all ~25 built-in
tool definitions (Task, Workflow, Cron*, Skill, ...) and the skill and agent listings that come with `Skill` and `Task`.

`build_options` therefore also passes `tools=builtin_tools(req.tools)` (`runtime/roles.py`): the role's tool names with
permission patterns cut to the base name (`Bash(git log:*)` becomes `Bash`) and `mcp__*` entries left out. Permissions
(`allowed_tools`, `disallowed_tools`, the PreToolUse hook) are unchanged. Every `AgentRequest` goes through `build_options`,
so workflow steps, chats, the manager, Studio and the librarian all get it. `StructuredOutput` is still added by the SDK.

Measured, one turn on Sonnet: reviewer 20.6k to 8.8k tokens (25 tools to 4), Coder 12.6k.

**No personal connectors.** Every agent session gets `ENABLE_CLAUDEAI_MCP_SERVERS=false` (`agent_sdk.connectors_off`). In a
week of runs the owner's claude.ai connectors were in most sessions (about 4k tokens) and were never called; because they
come and go between sessions they also broke the prompt cache that the reviewers of a round share. An agent file whose
`tools:` names a `mcp__claude_ai_...` tool keeps them.

Not done yet: replacing the preset system prompt (most of what remains), and keeping the owner's personal skills and agents
out of agent sessions (`skills` and `strict_mcp_config` do not do it). The `personal_setup` warning still reads the
init message's plugins, MCP servers, skills and agents.

## Files and API

- `server/src/mifal/runtime/context_report.py`: sections, tagging, trace statistics, warnings, repo statistics.
- `GET /api/repos/{repo}/runs/{ticket}/{seq}/steps/{step}/context` (`null` without a file), `.../runs/{ticket}/{seq}/context`
  (the run summary), `GET /api/repos/{repo}/context` (the repo view). `context.json` is also served by the step files route.
- Web: `features/runs/ContextTab.tsx`, `ContextSummary.tsx`, `features/dashboard/ContextPanel.tsx`.
