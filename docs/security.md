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
  This is part of the open point below: only the wall around the agents' programs (next section) closes it, and only when it
  is `on`.
- **CLI:** signs `method`, path, time, a nonce and a hash of the body (valid 60 seconds, a nonce counts once). It uses the
  key of its own `--home` / `$MIFAL_HOME`: run it with the same home as `mifal serve`.
- **Turn it off:** `MIFAL_OWNER_KEY=off` in the environment of `mifal serve`, for test environments only. The UI and
  `mifal doctor` (`owner_key`) show a warning.
- **New key:** delete `owner.key` and restart; every browser has to connect again.

## The wall around the programs agents start (#1472)

An agent's own tools are checked (no `gh`, no `git push`, no reading of mifal's private folders). But the Coder also runs
programs: tests, scripts, build tools. They run as you and are not checked, so without a wall they could open mifal's address
on this computer and read your logins and the owner key. The wall closes that for everything an agent starts, child
processes included.

**Setting per repo** (Repo settings, Security: `agent_wall`): `report` (the default: nothing is blocked; what the wall
*would* block is counted), `on` or `off`. Switch it to `on` when the counts on the run page look right.

**Closed** to the programs of an agent:

- mifal's address: its port (the default 8765, `MIFAL_PORT`, the port in the global settings, the port the running server
  wrote to `server.json`, so `mifal serve --port N` is closed too) and the Tailscale https port 8443, **on every address**: `127.0.0.1`, `::1`, `localhost`, the computer's own addresses and the Tailscale name all end in
  the same port, so one rule closes them all.
- mifal's home folder (`~/.mifal`: the owner key, the database), for reading and writing.
- the folders with logins: `~/.ssh`, `~/.claude`, `~/.claude.json`, `~/.config/gh`, `~/.gnupg`, `~/.aws`, the keychain folders
  (`~/Library/Keychains`, `/Library/Keychains`), and the socket of the SSH agent (`SSH_AUTH_SOCK`, macOS).
- a link to any of these (the system resolves the real path) and every child process.

**Open:** the worktree, the step's folder, temporary folders, the tool caches (`~/.cache`, `~/.npm`, `~/.cargo`), every other
local port (a test server works), and the internet, as it is today for each role. Opened again inside the closed folders: the
step's own temp folder (`MIFAL_TEST_TMP`, `<home>/tmp/port-block-N`, see `docs/port-blocks.md`), the brain (reading only, so
`mifal brain search` works), and what Claude Code needs to start a shell (`~/.claude/shell-snapshots`, `session-env`, and the
user's `rm-guard` shim, reading only).

**How it works.** macOS: a `sandbox-exec` profile, allow by default and then close the above. Every shell command of an agent
goes through it: mifal sets `CLAUDE_CODE_SHELL_PREFIX` to a small script that runs the command line inside the wall. Everything
else that mifal starts to run code of a repo goes through the same wall when a step (or one of the callers below) has one:
the check scripts and setup commands (`run_shell`, the checks runner), the proof of a fix, the app of the contract check, the
harness of the net check (`net_node`, which runs in a step), the parts' commands, the phone audit (its tree environment, `uv sync` and `uv run python`, its WebKit probe, its runs) and the **install command**
of the repo (`run_install`: `npm ci` and its lifecycle scripts are code of the repo; used by the explorer, the baseline and the
umbrella's gate and contract run, which have the wall of their step or pass). Outside a step the wall is
entered by the same code (`runtime/wall_scope.py`) around the **merge stage** (its Coder and its test runs), the **checks of
an umbrella's shared branch** (integration checks, the gate) and the **tests after a stack rebase**, and, since the owner decided
on 30 Dec 2026 that everything that runs code of a repo or a shell of an agent is inside the wall, around these too:

| Place | Where it enters the wall | With `on` and a wall that cannot start |
|---|---|---|
| **Chat, setup and Board manager agents** (and every other agent of a repo that has a shell tool and is no step: the idea, draft and follow-up chats, the setup agents) | `WalledAgents` (`runtime/wall_agents.py`), around the repo's agent runner in `build_ports`: a call with a shell tool and no wall of its own runs in the repo's wall for that one call | the call returns an error result with the refusal text; the agent does not start |
| **Previews** (`sandbox.sh` and the app it starts) | `sandbox.run` | a failed result with the refusal text; the script does not start |
| **Design acceptance**: the repo's screenshot tests, its app and the browser of its walk | `design_acceptance.run` | the check fails with the refusal text (the umbrella stays open; tried again) |
| **The base commit's baseline**: its install and its checks | `BaselineService._compute` | the baseline is unavailable and the log says why; the base commit's code does not run |
| **The parts' trial runs** (`parts_sync`) | `PartsSync._try_tests` | the sync logs the refusal and tries at the next base move |
| **The net check's harness, reach and mutation runs** (`HubLoopEnv`) | `HubLoopEnv._walled`; `net_proc.run_command` puts the command in | each program, the reach and the mutation say the refusal text as their reason |
| **The flow specs of the smoke tests** (`smoke/flows/*.spec.ts`, `smoke/tickets/<n>.spec.ts`: the Node that imports them and the Chromium it starts; the verify stage, the failure recovery's confirm pass, the sandbox smoke, the Deploy screen, `mifal smoke`) | `run_smoke(project=...)` enters the repo's wall (`wall_scope.ensure_sync`) and `flows._run_node` starts Node through `wall.wrapped` | the report says "The smoke tests did not run: error: ..." (`not_run`: not a failing service, so nothing is toggled off or rolled back because of it); no spec starts |
| **A repo's deploy script and its logs command** (`prod.py`: `deploy.sh deploy / rollback / restore-backup / current`, and `logs` of `prod.yaml`) | `ProdService._run` and `ProdService.logs`, each in its own wall of the repo (`wall_scope.ensure`) | the deploy fails with the refusal text and says how to go on; the logs say "(logs unavailable: ...)"; the script does not start |

With `on` and a wall that cannot start the others fail with the error below: the merge stage as an `error` (never as a conflict or
failing tests, which would send the ticket back to the Coder), the umbrella pass with an event and a retry on the next pass, the
stack rebase undone. The browser of the design acceptance is Playwright's Chromium, started through a small script of the wall
(`wall.wrapped_program`), so the pages of the repo's app run inside the wall too: a page of another local port cannot `fetch`
mifal's port (`tests/test_wall_places.py`).
Linux: `bwrap` (bubblewrap) hides the closed folders and a small launcher closes the ports with Landlock (kernel 6.7 or newer).
mifal's own server, `git` and GitHub calls are outside the wall: only what an agent starts is inside. No Docker is needed.

On Linux the closed folders are hidden, not refused: a program that writes into `~/.ssh` writes into an empty throwaway folder
and the real one is untouched; reading finds nothing.

**Report and the count.** On macOS each rule has a twin: `on` denies and `report` allows with a report, both marked with the
step's tag in the system log. mifal reads that log (`log stream`, one for the whole server, stopped when the server stops) and
counts a try for each report, so `report` counts exactly the tries that `on` blocks. The run page shows "wall blocked N"
(`on`) or "wall would block N" (`report`) on the step. **Linux has no such log** (the kernel tells a program "refused" and
writes nothing mifal can read), so it counts with a launcher of its own: see "Counting on Linux" below. Where that is not
possible (an old kernel), `report` runs the step without a wall and says why in an event, and `on` blocks but shows no number,
as after #1472.

**Counting on Linux (#1578).** What was tried, without root and without a new service (on GitHub's `ubuntu-latest`, kernel 7.0, and on
a machine with kernel 7.3.7; see "What it costs"):

| Idea | Works? | Why |
|---|---|---|
| The messages Landlock writes (the audit log, kernel trace events) | **No** | They need elevated privileges and are system-wide; Landlock has no "count only" mode, so `report` could never use them either. On both machines tried (GitHub's runner, kernel 7.0, and kernel 7.3.7; a non-root user) neither the audit log nor `dmesg` could be read. |
| A launcher in front of the command that watches the calls (seccomp user notification) and lets every one pass | **Yes**, from Linux 5.9 | A filter hands `connect()` and the file opens and changes to a watcher, which reads the path or the address, writes one line and answers "continue". No root is needed (`no_new_privs`). Before 5.9 it cannot answer "continue" (5.5) and cannot tell that the last program has ended (5.9), so the counter refuses to start there (from kernel history; not tried on such a kernel): those stay as after #1472. The kernel the wall needs for the ports (Linux 6.7, Landlock) is newer, so this only matters when the wall itself runs. |

The launcher is `runtime/wall_count.py` (standard library only). It **only counts and always lets the call go on**: bwrap and
Landlock still do the blocking, unchanged, so a trick against the counter can spoil the number but never opens the wall.
`report` is the counter and the command (nothing is blocked); `on` is the counter, then bwrap, Landlock and the command. It is
the same counter with the same folders in both modes, so the same tries give the same number; the test
`test_report_counts_the_same_tries_that_on_blocks` checks that in the CI job `wall-linux`, with exact numbers. A try is
one connection to one of mifal's ports (TCP), one read of a file or folder that exists in a closed folder, or one write, create,
rename or delete in a closed folder; looking at a file (`stat`) and reading what does not exist are none, as on macOS. The words
in `blocked.log`, on the run page and in the line for the agent are the words of macOS. The log is complete when the command
returns (each line is written before the call goes on), so there is no 0.5 s wait to let a log catch up.

How it starts: the counter forks a watcher (it is the subreaper, so it stays an ancestor of every program the command starts,
which Ubuntu's `ptrace_scope=1` needs to let it read their memory). The command installs the filter and hands the listener to the
watcher. The watcher lives until no program uses the filter any more, also after the launcher returned (a background program is
still counted). If the filter cannot be installed (kernel older than 5.9, another processor, the kernel says no) the command runs
**without** the counter and the reason goes to `count-failed` next to the log; `wall.check()` runs the counter once for real
(both modes, made-up connection and file) and the doctor says why when it cannot count.

*What it costs.* Each command starts a small Python launcher (`python -S`, about 24 ms of start) and each watched call (a file
open or a connection) is one round trip to the watcher. Connections are rare and cost nothing that shows; **file opens are the cost**.

Measured on GitHub's runner (`ubuntu-latest`, kernel 7.0.0-1024-azure x86_64, Landlock ABI 8, `ptrace_scope=1`, 4 CPUs,
bubblewrap 0.11.1, 31 Dec 2026; median of a few runs, milliseconds; "wall"
is the wall of #1472 without the counter, "counter" the launcher alone, which is `report`; "connections only" is a counter that
watches only `connect`, tried to see where the time goes):

| Command | bare | wall (#1472) | counter, connections only | counter (`report`) | wall + counter (`on`) |
|---|---|---|---|---|---|
| `true` (18 runs) | 0.9 | 90.2 | 24.3 | 24.2 | 118.0 |
| `python -c pass` (18 runs) | 11.0 | 100.1 | 35.3 | 36.5 | 130.6 |
| `pytest -q tests/test_git_safe.py` (3 runs) | 4231 | 4266 | 4045 | 4966 | 5233 |
| 20 000 file opens, 1 process (3 runs) | 75 | 183 | 105 | 879 | 1034 |
| 20 000 file opens, 4 processes (3 runs) | 44 | 137 | 66 | 411 | 510 |

What the same made-up tries (2 connections to mifal's port, 1 read and 1 write in a closed folder) gave there: `report` counted 4
and let all of them pass; `on` counted 4 and refused them (the two connections `EACCES`, the read "not found" and the write into
the hidden folder, as the wall does today). The same number in both. Neither the audit log nor `dmesg` can be read there without root
("Operation not permitted"), as on the machine with kernel 7.3.7.

So a command costs about 25 ms more for the launcher, about 20 µs per file open (a test run that opens many files: **+17% in
`report`, +23% in `on` against the wall of #1472**, 3 runs each, so the figures wobble by some percent), and connections alone cost
nothing that shows. This is more than the 10% the owner was asked about (d1 of the plan of #1578); the owner decides if that is
accepted. The cost is the round trip, and it grows with the opens, not with the time a command runs.

*Limits.* Counting needs a wall that works (Linux 6.7 or newer for the ports), also in `report`. In `report` a counted command
cannot gain privileges (`no_new_privs`): `sudo`, `su` and rootless Podman do not start there (`on` has this already). A program that
needs a seccomp listener of its own gets `EBUSY`. Calls made through `io_uring` and 32-bit programs are not counted (they are still
blocked with `on`). Only x86_64 and aarch64 are counted. A program that looks at a file before it opens it (`cat` of the Rust
coreutils, which Ubuntu 26.04 ships) finds nothing in a folder that `on` hides, and never opens it: `on` counts no try for it,
while `report` (the file is there) counts the open. The read is blocked all the same; only the number differs for such programs.

**Where a `report` count is shown.** A step: its run page. A deploy: the deploy job log, and a verify run's deploy step summary. The
merge stage, the tests of a stack rebase, an umbrella pass (once per new text) and a design check: one `info` event on the run.
The previews, the net check's runs, the parts trial and the chat, setup and manager agents have no run to show it in: the line goes
to the server log (`mifal.wall` / the module's own logger) only.

**Report still starts programs inside the wall.** On macOS `report` runs every program in the same `sandbox-exec` profile, only
without denying. A program that needs `sandbox-exec` itself cannot start there: a system refuses to nest sandboxes
(`sandbox_apply: Operation not permitted`). SwiftPM, a program that calls `sandbox-exec`, and an app that builds its own Seatbelt
sandbox are examples (Chrome's own sandbox too; Playwright starts it with `--no-sandbox`). Setuid programs (`sudo`, `su`) also
do not start inside a profile; `ps` and `top` are started outside it on purpose (they only list processes). Use `off` for a
repo that needs one of these.

**Every program start (guard test).** `server/tests/test_wall_starts.py` reads the code of `server/src/mifal` and finds every call
that starts a program (`subprocess.*`, `asyncio.create_subprocess_*`, `os.exec*`, `proc_group.run`). Each one must go through the
wall (`wall.wrapped`, `wall.wrapped_program`) or through the hardened git (below), or be on a short list in the test with its
reason: fixed read-only system commands (`ps`, `lsof`, `tail`, `--version` probes), mifal's own `gh` calls, its service manager,
its update of its own checkout, its ssh to the owner's sandbox host, the wall's own launcher and probes, the fact checks and the
Lab. A new start that is on neither fails the test, and so does a list entry that matches no start. The scan does not see a
start inside a script that is written to a file or a heredoc (`check_parts.py`, `sandbox.sh`): those were read by hand.

**Git hooks and settings.** A program inside the wall may write in the worktree and in `.git` (a hook, `config`). The next git call
of mifal runs outside the wall, and git starts programs by itself, so every git call of mifal (`vcs/git.py` and the other places that
run `git`, all through `vcs/git_safe.py`) puts these in front of the subcommand (`-c` wins over every file):

- no hooks (`core.hooksPath` is `/dev/null`), `core.fsmonitor=false`, `protocol.ext.allow=never`;
- every program setting that the **repository's own** config (`local` and `worktree` scope, includes followed) has is replaced by the
  value from the user's own config (global or system) or by a harmless one: `core.sshCommand`, `core.askPass`, `core.gitProxy`,
  `core.alternateRefsCommand`, `core.editor`, `credential.*.helper`, `filter.*.clean/smudge/process`, `diff.*.textconv/command`,
  `merge.*.driver`, `gpg.*.program`, `remote.*.vcs`, and others (the list is in `git_safe._PROGRAM`);
- `remote.<name>.uploadpack` and `receivepack` are read first-one-wins, so for them `fetch`, `pull`, `ls-remote` and `push` get
  `--upload-pack` / `--receive-pack`; for a remote that is a folder on this computer the other repository's hooks are switched off
  the same way, and `core.alternateRefsCommand` is switched off there (`-c` does not reach a local remote; a plain push ran it);
- `diff`, `show` and `log` get `--no-ext-diff`;
- git never goes into a nested repo or a submodule: `submodule.recurse=false`, `status` and `diff` get `--ignore-submodules=dirty`
  (it wins over `submodule.<name>.ignore`), `fetch`, `pull` and `push` get `--no-recurse-submodules`. Uncommitted edits inside
  a nested repo do not count as dirt for mifal (a moved gitlink commit does). `git add` of a changed
  gitlink starts `git status` in the nested repo and git has no option to stop that, so for `add` the program settings of every
  nested repo in the index are replaced too (the child process inherits `-c`), also those nested inside a nested repo, down to 4 levels; deeper makes the call fail.

**A new worktree is made in two steps** (`git_safe.add_worktree`, every place that makes one uses it; a test fails for a new
`worktree add` outside it). A conditional include (`includeIf.onbranch:`, `includeIf.gitdir:`) can match only inside the new
worktree, where mifal has not read the settings yet, and `git worktree add` starts a second git process there to write the files:
a program planted in `.git/config` would run outside the wall. So mifal runs `git worktree add --no-checkout` and then a hardened
`git reset --hard` **inside the new worktree**, which reads the settings where they apply. If the second step fails, the
half-made worktree is removed and the caller gets the same kind of error as for a failed `worktree add`. If mifal itself stops
between the steps, a `mifal-unfinished` file in the worktree's git folder marks it, and the next `ensure_worktree`, `ensure_pending`
or brain migration removes the empty folder and makes it again (the branch stays).
`rebase`, `merge` and `checkout` stay in the same folder and read the settings on the branch they start on, so they have no such gap.

The settings are read with one `git config --list` per call and never kept, so a
setting that a program writes (also in an included file that did not exist before) shows up on the next call. If they cannot be read, the git call fails. A hook that the owner wants
to run for mifal's calls does not run; the owner's own `git commit` is not touched.

**Git LFS.** `git lfs install` writes its filter into the user's global config, which is kept: the filter still works for mifal's
calls. A filter that is only in the repository's own `.git/config` (`git lfs install --local`) is ignored by mifal's git calls:
run `git lfs install` once without `--local`. LFS's hooks (`pre-push` uploads the objects, `post-checkout`, `post-merge`) do not
run for mifal's calls, so mifal's `push` does not upload LFS objects; a repo that needs that must push them another way.

**What the agent sees.** The system prompt tells an agent that its programs run in a wall on purpose. A command that was
blocked also prints one line: "mifal's wall blocked <what>. This is on purpose ... Do not try again", so it does not try again
and again. That line follows the output of the agent's shell command, of a check script (in its summary) and of `run_shell`
(the setup and test commands). On Linux the counter says *what* was blocked, as macOS does. Where it cannot count (an old
kernel) a failing command is followed by one generic line ("if this failed because it could not reach mifal's address or the
login folders, that is the wall, on purpose") and the system prompt says the same.

**When it can't start.** With `on` the step **fails** with `error: the step did not run, because the wall around its
programs cannot start: <why>. next: <what to do>`. It never runs without the wall in silence. `report` and `off` run as
before (`report` adds a warning event). `mifal doctor` (`wall`) says whether the wall works on this computer; it starts the
wall for real and tries to reach a closed port. Inside another sandbox (`sandbox-exec` cannot nest) the wall does not start:
mifal's own tests that need it skip there. CI has a job of its own for the Linux half, `wall-linux` (`.github/workflows/ci.yml`):
it installs bubblewrap on `ubuntu-latest`, runs `tests/test_wall.py`, `tests/test_wall_scope.py`, `tests/test_wall_places.py` and `tests/test_wall_count.py` with `MIFAL_REQUIRE_WALL=1`,
so a wall that cannot start or cannot count there **fails** the job instead of skipping the tests, and it is part of the required `test` check.
It passed on commit `907acf6` (30 Dec 2026): the Linux wall blocks mifal's port and the closed folders there, in Python, node and shell, through a link and a child process.

**Time.** Measured on an M-series Mac: a program started in the wall takes about 17 ms longer (`true`: 5.5 ms to 22.7 ms;
`python -c pass`: 36 ms to 55 ms). A shell command of an agent through the prefix script takes about 40 ms longer
(`bash -c true`: 6 ms to 46 ms). Chromium of the design acceptance started through the wall: a page loaded and read
(stand-in server, 30 Dec 2026) in 3.4 s instead of 1.7 s, and a preview that starts `python -m http.server` came up in 1.0 s
instead of 0.5 s: the wall's own start costs about 0.5 s a call for the wall's folder, its counter and the profile. On Linux (bwrap, CI job `wall-linux` on `907acf6`, `scripts/wall_timing.py`, median of 30 runs) a program
takes about 106 ms longer in the wall: `true` 0.5 ms bare, 106.4 ms in the wall; `python -c pass` 11.0 ms and 117.3 ms;
`bash -c true` 1.1 ms and 105.6 ms.

**Deploys.** A deploy is inside the wall (owner, 30 Dec 2026). With `on`, a deploy that needs a closed folder (for example an SSH
key in `~/.ssh`) fails, and the failed deploy says that the wall blocked it on purpose and how to go on: set the wall of that
repo to `off`. If the wall cannot start, the deploy does not run and says why. With `report` the deploy works as today and the
tries are counted: the deploy job log gets one line, "The wall would block N try(ies) ...", and a smoke report gets the same line as a warning; the status does not change. There is no exception and no setting only for deploys.

**What it can't stop.**

- **The Lab, and the fact checks.** The Lab's box has its own design (`docs/lab.md`). The fact checks (`fact_checks.py`) run in a
  sandbox of their own (`fact_check_sandbox.py`: `sandbox-exec` on macOS, `unshare` on Linux; no network, limited files), **not** in
  the wall. These two are the only code of a repo or an agent that mifal starts outside the wall. Everything else that starts
  outside is mifal's own tools (see "Every program start" below).
- **Programs that need what the wall closes.** A preview that is an `ssh` sandbox, a program that needs `~/.ssh`, `~/.claude`
  or the keychain, and a tool that needs its own `sandbox-exec` do not work with `on` (and `report` starts them inside the same
  profile): set the wall of that repo to `off`. Telegram skill turns run in the repo's wall like the other chats; skill summaries have no tools.
- **Programs that ask the system to start something else for them**: `open`, `osascript` (Apple events), `launchctl`, the
  `security` tool (it asks the keychain service, not the folder), `ssh-add` when the agent socket is not in
  `SSH_AUTH_SOCK`, `tailscale serve status` (it shows the secret path of mifal's phone entry), and `ps` / `top` (they run
  outside the profile on macOS; they list processes only).
- **The Docker socket**: a program that can talk to Docker can start a container that mounts anything. It stays open because
  mifal's own checks may need Docker; set the wall to `on` only for repos where that is acceptable.
- **Ports are closed by number, on every address.** A program of the agent also cannot reach the same port number on the
  internet, and a test server that picks 8765 or 8443 for itself cannot be reached by its own client.
- **A repo's own `.claude/settings.json`** that sets `CLAUDE_CODE_SHELL_PREFIX` or `CLAUDE_CODE_SHELL` would replace the wall:
  mifal checks for it when the step starts (`on` stops the step, `report` warns), but an agent that edits that file in the
  middle of a session is not stopped.
- **Network other than TCP**, and **a secret a program already has** (in its environment).
- **Linux:** the Unix socket of the SSH agent is not closed. A kernel older than 5.9 cannot count: `report` runs without a wall
  and `on` blocks but shows no number (the generic line). `mifal doctor` (`wall`) says so and why. Other limits of the counter
  are under "Counting on Linux".

**What was tried inside the wall (macOS, `on`, the real policy: the real `~/.mifal` closed, 28 Dec 2026).**

| What | Result inside the wall |
|---|---|
| Python tests of mifal (net check, schemas, CLI json, fix proof, merge stage with real git and a fake GitHub, doctor, runtime API: 245 tests) | all pass (345 s) |
| Web unit tests (`vitest`: settings, runs, lib: 748 tests) | 746 pass; the 2 that fail (chat error timing) pass alone inside and outside, so they are load, not the wall |
| Browser tests (`playwright`: board and backlog specs, 25 tests, its own backend on another port) | the same 11 pass and the same 2 fail inside and outside the wall |
| Chromium of the design acceptance, started through the wall (`launched_browser`, 30 Dec 2026) | loads a page of another local port; a `fetch` of mifal's port from that page fails inside the wall and works outside it (`tests/test_wall_places.py`) |
| The smoke runner (Node with `--permission` plus the Chromium it starts, one flow spec that loads a page, `on`, 30 Dec 2026) | passes inside the wall (the spec ran in 326 ms; Chromium starts as a child of the walled Node) |
| A preview (`sandbox.sh up` that starts `python -m http.server`, then `down`) | comes up and goes down inside the wall (1.0 s instead of 0.5 s) |
| The chat, setup and manager agents | tested with a stand-in runner: the call has the wall, the probe reads no closed file and reaches no mifal port. A real chat turn was not run (it costs a Claude call) |
| The design acceptance's whole check, the net check's reach and mutation runs on a real repo | not run end to end; each start is tested by itself (`tests/test_wall_places.py`) |
| Package installs (`npm install`, `uv pip install --dry-run`) | work (the internet stays open) |
| Docker (`docker version`) | works: the socket is not closed (see below) |
| Tests that start `sandbox-exec` themselves (mifal's fact-check sandbox and wall tests) | skip: a sandbox cannot nest |
| `ps`, `top` | work (started outside the profile); `sudo`, `su` do not start |

Linux (bwrap, Landlock) runs the wall tests of `tests/test_wall.py`, `tests/test_wall_scope.py` and `tests/test_wall_places.py`
in the CI job `wall-linux` (see above). The whole server suite and the whole web suite were **not** run inside the wall: only the
subsets in the table (a step of the factory may not run the whole suite; CI runs it outside the wall). What breaks on
Linux (package installs, browsers, Docker) is not measured here. The `wall-linux` job ran 64 wall tests on `907acf6`
(5 skipped).

**Not tried, left to the owner (31 Dec 2026).** Four things need a long run or a paid Claude call, so no step of the factory did them.
Run each once with `agent_wall: on` and write the result in the table above, or accept them as untried:

1. The whole server suite inside the wall: `cd server && env -u MIFAL_BIND_HOST uv run pytest -q`, started through `mifal`'s wall.
2. The whole web suite inside the wall: `cd web && npm test`.
3. One real chat turn and one real setup turn (each costs a Claude call), then one whole design check.
4. One reach run and one mutation run of the net check on a real repo, with the wall on (they are walled by `HubLoopEnv`, but were not run end to end).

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
  programs that cannot read it. The wall (next section) keeps the programs that agents start away from the key, but only
  when the repo's wall is `on`, and not from everything (see "What the wall can't stop").
- **Comments** on a ticket are not pinned: only the title and body are. The GitHub adapter already drops the comments of strangers (`docs/workflows.md`); a comment of a collaborator still reaches the agents.
- **Anyone who can act as you on GitHub** (your `gh` login) can still change labels and comments. What strangers can do on
  GitHub is in `docs/workflows.md`, "Who can steer mifal on GitHub".
- **Several users with different rights** are not supported: whoever holds the key is the owner.
- **Telegram and the manager** cannot confirm another author's ticket; they refuse and ask you to use the board.

## Developing the web app

With `scripts/dev.sh` the page at `http://localhost:5173` talks to the server through Vite's proxy. The proxy keeps the
page's own Host, so the cookie works: connect with `mifal open --url http://localhost:5173`. (Or start the server with
`MIFAL_OWNER_KEY=off` in a test environment.)
