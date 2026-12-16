<p align="center">
  <img src="public/favicon.svg" alt="mifal logo" width="72">
</p>

<h1 align="center">mifal</h1>

<p align="center">
  <b>mifal</b> (מפעל, "factory"): AI workflows that turn GitHub issues into merged PRs.
</p>

<p align="center">
  <b><a href="https://mifal.app">mifal.app</a></b>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <a href="https://github.com/barakbl/mifal/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/barakbl/mifal/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://mifal.app"><img alt="Homepage: mifal.app" src="https://img.shields.io/badge/homepage-mifal.app-informational.svg"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="public/img/board-dark.png">
    <img src="public/img/board-light.png" alt="The mifal board: issues as cards moving through the steps of a workflow" width="100%">
  </picture>
</p>

## What it is

mifal runs on your machine and watches the GitHub issues of the repos you register. A workflow is a graph that an
issue flows through: agents do the work, checks validate it, and the outcome routes the issue to the next step.
The end of the line is a merged pull request. One UI and engine serve every local repo.

## ⚙️ Workflows and boards

Issues flow through a graph of agents and checks. Each workflow has its own board and versions, and you edit it in
a visual workflow editor on desktop or phone.

## 🔁 Review loop and merge line

Reviewers send the work back until they approve. Then the merge line rebases the branch, re-runs the checks and
merges.

## 🎨 Design Studio and the brain

The Design Studio shows design options and asks you to approve a screen before any code is written. The brain
learns your repo from every run and feeds that back to the next one.

## 🛡️ Safety net and toggles

Feature toggles, a safety net, and risk and autonomy levels decide how far mifal goes alone and when it stops
to ask you.

## Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="public/img/run-dark.png">
        <img src="public/img/run-light.png" alt="A run page with its timeline of steps" width="100%">
      </picture>
      <br><i>A run: every step, trace and verdict.</i>
    </td>
    <td align="center" width="50%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="public/img/studio-dark.png">
        <img src="public/img/studio-light.png" alt="The Design Studio with design options for a screen" width="100%">
      </picture>
      <br><i>Design Studio: pick a design before code.</i>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="public/img/editor-dark.png">
        <img src="public/img/editor-light.png" alt="The workflow editor showing a graph of agents and checks" width="50%">
      </picture>
      <br><i>The workflow editor.</i>
    </td>
  </tr>
</table>

## Install

### Option 1: ask Claude Code

Paste this into Claude Code:

```text
Install mifal for me: follow https://mifal.app/agents/install.md
```

It checks the prerequisites, installs mifal, runs `mifal doctor`, and asks before anything that costs money.

### Option 2: by hand

You need [uv](https://docs.astral.sh/uv/), Node 20+ with npm, an authenticated [`gh`](https://cli.github.com/)
and [Claude Code](https://code.claude.com/docs).

```sh
git clone https://github.com/barakbl/mifal.git && cd mifal
scripts/install.sh                # builds the web UI and writes ~/.local/bin/mifal
mifal repo add ~/dev/my-project   # register a repo (queues a real explorer run; --no-explore skips it)
mifal serve --open                # open the UI
```

## Use it

```sh
mifal repo add ~/dev/my-project   # register a repo
mifal service install             # keep it running in the background (macOS)
mifal serve --open                # every repo in one UI
mifal doctor                      # check git, gh and Claude
mifal board show                  # the cards of a board
mifal issue watch 12              # follow the run behind card #12
```

Then drag an issue from Backlog to Ready. All commands are in [`docs/cli.md`](docs/cli.md).

## Learn more

[mifal.app](https://mifal.app), the specs in [`docs/`](docs/) and the docs for agents in [`public/agents/`](public/agents/).

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for development, layout, testing and the docs index.

## License

[MIT](LICENSE)
