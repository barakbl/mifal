# The mifal command line

`mifal --help` lists every command; each command and option has its own `--help` with an example.

`mifal ui` is a hidden, deprecated alias of `mifal serve` (it prints `mifal ui is now mifal serve` to stderr and behaves the same). Plists written before the rename still run it, and self-update re-execs the same argv, so it stays; `mifal service install` rewrites a plist with `serve`.

A command's runtime imports must be listed in `[project]` dependencies in `server/pyproject.toml`; `server/tests/test_runtime_dependencies.py` checks the install.

## Boards, triage and merged tickets

These talk to a running `mifal serve` (`--url` to reach another server). `--repo` defaults to the registered repo that
contains the current directory.

| Command | What it does |
|---|---|
| `mifal board list` | The workflows of the repo with their active version and card counts |
| `mifal board show [WORKFLOW] [--column ready] [--json]` | The columns of a board with their cards (no id: the only active workflow) |
| `mifal triage list [--recent] [--all-repos] [--json]` | Untriaged tickets with the stored board suggestion, or the recently triaged ones |
| `mifal triage set N --board B [--priority high] [--label L]` | Triage a ticket |
| `mifal triage apply N...` | Apply the stored suggestions |
| `mifal triage undo N` | Undo a triage while the undo window is open |
| `mifal merged [--last 10] [--repo ID] [--json]` | The latest merged tickets, newest first: PR, merge time, total time |

The write commands (`triage set/apply/undo`) are refused inside a mifal agent (`MIFAL_AGENT=1`), like `mifal issue`.

## Colour

Output is coloured only on a terminal. It is plain when stdout is a pipe or a file, when `NO_COLOR` is set
(<https://no-color.org>) or when `TERM=dumb`. `FORCE_COLOR=1` turns colour on for a pipe (`NO_COLOR` still wins).
`--json` output is never coloured.

## Shell completion

Completion covers commands, options and, for `--repo`, the ids of your registered repos.

### zsh

```sh
mkdir -p ~/.zfunc
mifal completion zsh > ~/.zfunc/_mifal
# in ~/.zshrc, before compinit:
fpath+=(~/.zfunc)
autoload -U compinit && compinit
```

Open a new shell. `mifal --install-completion zsh` does the same by editing `~/.zshrc` for you.

### fish

```sh
mifal completion fish > ~/.config/fish/completions/mifal.fish
```

Open a new shell; fish loads it on its own. `mifal --install-completion fish` does the same.

Regenerate the file after upgrading mifal if the commands changed.

## The full-screen app

`mifal tui` opens a terminal app (needs a real terminal and a running `mifal serve`) with three tabs:

- **Board**: the cards of one workflow, by column. `w` next board.
- **Triage**: untriaged tickets. `a` apply the suggestion, `b` pick a board, `p` cycle the priority used by `b`,
  `t` switch to recently triaged, `u` undo (on the recent list).
- **Merged**: the latest merged tickets.

`r` refreshes, `q` quits. It respects `NO_COLOR`.

## Why Python and Textual

The CLI is Python (typer) and is installed as a uv tool. The new commands reuse its server client
(`issue_client.Client`), its repo detection and the API schemas, and ship in the same install, with no second
toolchain or binary to build and update. Textual (a Python TUI framework) is imported only by `mifal tui`, so no
other command starts slower. A Rust CLI would need its own HTTP client and models kept in step with the API, and its
own install path; its faster startup does not matter for a long-lived full-screen app, and the other commands are
already quick. Textual is a normal dependency: after upgrading, reinstall the tool (`uv tool install --reinstall`).
