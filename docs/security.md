# Security: who can pass a gate (#1471)

mifal has gates that only its owner may pass: start a ticket (Ready), mark a PR as reviewed, answer a question, approve a
decision or an experiment, merge, change a rule. This page says in plain words who can do what, what the owner key
protects and what it does not. The design is public; only the key of each installation is secret.

## Who can do what

| Who | Reads | Passes a gate | How it proves it |
|---|---|---|---|
| You, in a browser on this computer | yes | yes | A cookie, after you connected once with a one-time link |
| You, on your phone over Tailscale | yes | yes | Your checked Tailscale login, through mifal's own `tailscale serve` entry |
| You, with the `mifal` command | yes | yes | The CLI signs each writing call with the key; the key itself is never sent |
| A program on this computer that has no key | yes | **no** (401) | none |
| A mifal agent (Planner, Coder, reviewers, the manager) | yes | **no** (403) | It never reads the key, and the CLI refuses inside an agent |

Reading stays open on this computer: the board and the pages load without a key, and offer **Connect this browser** when
you press a gate.

## The owner key

- mifal makes one random key per installation at its first start: `<mifal home>/owner.key` (mode 0600, outside every repo).
  It is never logged, never in a URL that stays in the history, never in an agent's prompt or environment, and the file is
  closed to the file tools and the shell of an agent.
- **Connect a browser:** run `mifal open`. It prints (and opens) a link that works **once**, for **5 minutes**, and only at
  the address it was made for. The page removes the code from the address bar and sets a cookie (`HttpOnly`,
  `SameSite=Strict`). `mifal open --print` only prints it. A page that was open before an update asks once to connect and then
  does what you pressed; running tickets do not stop.
- **Phone:** nothing to do. `mifal serve` registers `tailscale serve` with a secret path, and only requests that came in
  through it count. A copied `Tailscale-User-Login` header from a local program has no secret path, so it proves nothing. A
  call from this computer's own tailnet address does not count either. The secret path is not hidden from every program:
  `tailscale serve status` and `ps` show it to any program of the same user. mifal's agents may not run `tailscale` or `ps`
  (their shell refuses it), but a program that is not an agent can, and then it can pass a gate with a made-up login header.
  This is part of the open point below: only the ticket that isolates the agents' programs closes it.
- **CLI:** signs `method`, path, time, a nonce and a hash of the body (valid 60 seconds, a nonce counts once). It uses the
  key of its own `--home` / `$MIFAL_HOME`: run it with the same home as `mifal serve`.
- **Turn it off:** `MIFAL_OWNER_KEY=off` in the environment of `mifal serve`, for test environments only. The UI and
  `mifal doctor` (`owner_key`) show a warning.
- **New key:** delete `owner.key` and restart; every browser has to connect again.

## One list of gate routes

Every writing route of the API is on exactly one of two lists in `server/src/mifal/api/gates.py`: `OWNER` (needs the owner)
or `AGENT` (an agent may call it: previews, ideas, drafts of the Lab, bookkeeping). A route on neither list counts as `OWNER`
and fails `tests/test_gates.py`, so a new route can't be forgotten.

## Who wrote the ticket

A ticket of another author can hold text that tries to steer an agent. This is normal in a public repo.

- Triage, the card and the move to Ready say **Written by @name, not you** (a bot: **Written by the bot @name, not you**).
- Moving such a ticket to Ready asks once, and shows the text. The start label on GitHub does not start it by itself: the
  card says it waits for your OK (authors in `auto_take_authors` start as before).
- mifal stores the title and body you said OK to. Every run reads that text, never the live one. When the live text differs
  before a step starts, the run waits and shows the change: **Go on with the new text**, **Go on with the old text** or
  **Stop**. Only you, in mifal, answer: not a GitHub reply, not the manager. Spaces and line ends do not count as a change.
- Your own tickets (the GitHub account mifal runs as) behave as before: no question, no check.

## What the key does not protect

Be honest about the limits:

- **A program that can read your files** (it runs as you, and can read `owner.key`) can pass every gate. The key only stops
  programs that cannot read it. Isolating the programs that agents run is a separate ticket (#1472); the key protects only
  when an agent's programs cannot read it.
- **Comments** on a ticket are not pinned: only the title and body are. The GitHub adapter already drops the comments of strangers (`docs/workflows.md`); a comment of a collaborator still reaches the agents.
- **Anyone who can act as you on GitHub** (your `gh` login) can still change labels and comments. What strangers can do on
  GitHub is in `docs/workflows.md`, "Who can steer mifal on GitHub".
- **Several users with different rights** are not supported: whoever holds the key is the owner.
- **Telegram and the manager** cannot confirm another author's ticket; they refuse and ask you to use the board.

## Developing the web app

With `scripts/dev.sh` the page at `http://localhost:5173` talks to the server through Vite's proxy. The proxy keeps the
page's own Host, so the cookie works: connect with `mifal open --url http://localhost:5173`. (Or start the server with
`MIFAL_OWNER_KEY=off` in a test environment.)
