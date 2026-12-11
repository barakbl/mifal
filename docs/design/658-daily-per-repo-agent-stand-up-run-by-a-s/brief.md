# Daily: per-repo agent stand-up run by a scrum master

<!-- has-ui: true -->

## Goals
- Start a stand-up of the repo's active agents with one click
- Let the user watch the daily live and post messages that the scrum master and agents reply to
- End with a summary and action items shown in the UI
- Save every daily to history

## Users
- Repo owner or maintainer who starts and joins the daily

## Screens
- **Daily start (repo page)**: Start button, the list of agents that would take part, and access to past dailies
  - no active agents (Start disabled, with explanation)
  - daily already running (show Join instead of Start)
  - loading participants
  - error starting
- **Live daily**: Chat-like stream of the scrum master and each agent's report, plus a box to post messages that get replies
  - starting
  - agent speaking
  - waiting for replies
  - agent failed or timed out
  - disconnected, reconnecting
  - many agents and long transcript
- **Daily result**: Summary and action items shown once the daily ends
  - generating summary
  - done
  - error generating summary
- **Daily history**: List of past dailies for the repo, open one to read its transcript, summary and action items
  - empty
  - loading
  - many items
  - error

## Data shown
- Participating agents, each with its ticket or run
- Per-agent report
- Scrum master prompts and replies
- The user's messages
- Summary
- Action items
- Date, duration and status of each past daily

## Constraints
- Scoped to a single repo
- Participants are every agent with an active ticket or run in the repo
- Must work on mobile and desktop
- Runs share the 5-hour Claude usage limit
- Live view must stay stable if the user leaves and comes back

## Out of scope
- Cross-repo dailies
- Scheduled or automatic dailies (only started by a click)
- Voice or video
- Auto-creating tickets from action items without approval

## Open questions
- Who counts as the scrum master: a dedicated agent role or a prompt template?
- Maximum length of a daily and how it ends (scrum master decides, user ends it, or both)?
- Can several users join, or only the one who started it?
- Do action items become tickets, or stay as text?
- Should a daily be able to start when one agent is mid-run, and what does that agent report?
- Is the user's join optional, so a daily can run unattended?

## Answers
- Maximum length of a daily and how it ends (scrum master decides, user ends it, or both)? → Coder decides
- Can several users join, or only the one who started it? → yes
- Who counts as the scrum master: a dedicated agent role or a prompt template? → A dedicated agent role, agent-scrum-master, on Sonnet.
- Do action items become tickets, or stay as text? → One tap per item: create (a ticket, with a board picker), keep as watch item, or drop. Items not decided are saved with the summary as proposals.
- Should a daily be able to start when one agent is mid-run, and what does that agent report? → Yes. That role reports its progress so far from its facts packet, marked in progress; the run is not interrupted.
- Is the user's join optional, so a daily can run unattended? → It starts only when the user clicks Start. After that, joining is optional: if the user leaves, it finishes and saves.
