"""Every program that mifal starts goes through the wall, or is on a short list with a reason (#1472, docs/security.md,
"Every program start").

The scan reads the code of `server/src/mifal` (no run) and finds each call that starts a program: `subprocess.*`,
`asyncio.create_subprocess_*`, `os.exec*` / `os.system` / `os.spawn*`, `proc_group.run`, and `git_safe.run` / `popen`.
A start passes when its function mentions `wall.wrapped`, `wall.current` or `wrapped_program` (the program runs in the wall of
the step) or when it is a git call through `git_safe` (no hooks, none of the repository's program settings). Any other start
must be in `ALLOWED`: `(file, function)` -> why it may run outside the wall. A new start that is on neither fails the test, and
an entry that no longer matches a start fails it too, so the list does not grow stale."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "mifal"

STARTS = (
    {("subprocess", n) for n in ("run", "Popen", "call", "check_output", "check_call")}
    | {("asyncio", "create_subprocess_exec"), ("asyncio", "create_subprocess_shell"), ("proc_group", "run")}
    | {("git_safe", "run"), ("git_safe", "popen")}
    | {("os", n) for n in ("system", "popen", "execv", "execvp", "execve", "execvpe", "execl", "execlp", "spawnv", "spawnl",
                           "spawnvp", "posix_spawn", "posix_spawnp")}
)
WALLED = ("wall.wrapped", "wall.current", "wrapped_program")

READ_ONLY = "a fixed read-only system command (no repo code, nothing of an agent in its arguments)"
GITHUB = "mifal's own GitHub call (`gh`), outside the wall by decision"
LAB = "the Lab's box: it has its own design (docs/security.md), outside the wall by decision"
OWN_GIT = "mifal's own git call on a clean repository it just made"
ALLOWED: dict[tuple[str, str], str] = {
    ("cli.py", "_follow_log_as_json"): READ_ONLY + " (`tail` of mifal's own log)",
    ("cli_lab_pdf.py", "open_file"): "opens a report in the owner's viewer (`open`, `xdg-open`)",
    ("doctor.py", "_check_claude_auth"): "`claude auth status` of the owner's own install, run by `mifal doctor`",
    ("doctor.py", "_tool_version"): READ_ONLY + " (`<tool> --version`)",
    ("doctor.py", "_check_docker"): READ_ONLY + " (`docker version`)",
    ("fact_check_sandbox.py", "_probe"): "the fact-check sandbox's own probe (`sandbox-exec` / `unshare`), see docs/security.md",
    ("fact_checks.py", "_execute"): "fact checks run in the sandbox of `fact_check_sandbox` (no network, limited files), not in the wall",
    ("github/account.py", "add_repo"): OWN_GIT + " (`git init --bare` of the fake GitHub account)",
    ("github/gh.py", "gh_version"): GITHUB,
    ("github/gh.py", "gh_auth_login"): GITHUB,
    ("github/transport.py", "read_token"): GITHUB,
    ("github/transport.py", "request"): GITHUB,
    ("github/transport.py", "raw"): GITHUB,
    ("github/transport.py", "_core_reset"): GITHUB,
    ("lab_box.py", "run_docker"): LAB,
    ("lab_box.py", "_start"): LAB,
    ("lab_box_helper.py", "op_run"): LAB + " (this runs inside the box)",
    ("repo_review.py", "list_files"): OWN_GIT + " (`git init --bare` in mifal's own temporary folder)",
    ("runtime/agent_fake.py", "_run_git"): "the fake agent of the test and demo modes",
    ("runtime/agent_tests_plugin/mifal_agent_tests.py", "tree_hash"): "pytest plugin loaded by the tests an agent runs: it is already inside the wall",
    ("runtime/check_slots.py", "performance_cores"): READ_ONLY + " (`sysctl`)",
    ("runtime/leftovers.py", "_ps"): READ_ONLY + " (`ps`)",
    ("runtime/manager/facts.py", "system_ps"): READ_ONLY + " (`ps`)",
    ("runtime/proc_group.py", "run"): "the helper itself: every caller passes `wall.wrapped(...)` (checked above)",
    ("runtime/temp_folders.py", "_open_paths"): READ_ONLY + " (`lsof`)",
    ("runtime/wall.py", "_probe"): "the wall's own probe of `sandbox-exec` / `bwrap`",
    ("runtime/wall.py", "_probe_count"): "the wall's own probe of the Linux counter (a made-up connection and a made-up file, in a temporary folder)",
    ("runtime/wall_landlock.py", "main"): "the Linux wall's own launcher: it applies the rules and then runs the program",
    ("runtime/wall_count.py", "starter"): "the Linux counter's own launcher (#1578): it only counts and lets every call pass, and runs the program given to it (the wall comes after it, on)",
    ("runtime/wall_watch.py", "ensure"): "the macOS denial log reader (`log stream`)",
    ("sandbox_ssh.py", "_ssh"): "mifal's own ssh to the owner's sandbox host, not code of a repo",
    ("sandbox_ssh.py", "_is_ssh"): READ_ONLY + " (`ps`)",
    ("sandbox_ssh.py", "open"): "mifal's own ssh tunnel to the owner's sandbox host, not code of a repo",
    ("self_update.py", "reexec"): "mifal restarts itself",
    ("self_update.py", "_run"): "mifal updates its own checkout (git is hardened in `_git`; npm and uv build mifal itself)",
    ("service.py", "_run"): "mifal's own service manager (`launchctl`, `systemctl`)",
    ("service.py", "uptime"): READ_ONLY + " (`ps`)",
    ("service.py", "logs"): READ_ONLY + " (`tail` of mifal's own log)",
    ("smoke/flows.py", "chromium_installed"): "a short node probe in a scratch folder of mifal's own smoke test (checked by the owner, #1472)",
    ("tailscale.py", "_run"): "mifal's own `tailscale` call",
    ("vcs/git.py", "git_version"): READ_ONLY + " (`git --version`)",
    ("vcs/git.py", "_start"): "the one place of `GitCli` that starts git: hardened by `git_safe.harden`",
    ("vcs/git_safe.py", "_read"): "reads the config with `git config --list` (a read, starts no hook)",
    ("vcs/git_safe.py", "_gitlink_overrides"): "reads the index of a nested repo with `git ls-files` (a read, hooks and fsmonitor off, starts no program of the repo)",
    ("vcs/git_safe.py", "run"): "the hardened git helper itself",
    ("vcs/git_safe.py", "popen"): "the hardened git helper itself",
}


def _in_annotation(node: ast.AST, parent: dict) -> bool:
    child, up = node, parent.get(node)
    while up is not None:
        if (isinstance(up, (ast.arg, ast.AnnAssign)) and up.annotation is child) or (
            isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)) and up.returns is child
        ):
            return True
        child, up = up, parent.get(up)
    return False


def _scan(text: str, name: str = "x.py") -> list[tuple[str, str, int, bool]]:
    found: list[tuple[str, str, int, bool]] = []
    tree = ast.parse(text)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "asyncio", "os"):
            ref = [(node.module, a.name) for a in node.names if (node.module, a.name) in STARTS or a.name.startswith("create_subprocess")]
            hit = bool(ref)
            target: ast.AST = node
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and (node.value.id, node.attr) in STARTS:
            # a call, or any other use of the name (alias, default argument, callback); a type annotation is not a start
            if _in_annotation(node, parent):
                continue
            hit, target = True, node
        else:
            continue
        if not hit:
            continue
        outer: ast.AST = target
        func = None
        while outer in parent:
            outer = parent[outer]
            if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func = outer
                break
        body = (ast.get_source_segment(text, func) if func else text) or ""
        hardened = isinstance(target, ast.Attribute) and target.value.id == "git_safe"  # type: ignore[union-attr]
        found.append((name, func.name if func else "<module>", node.lineno, hardened or any(w in body for w in WALLED)))
    return found


def test_the_scan_flags_an_aliased_start() -> None:
    assert _scan("import subprocess\nRUN = subprocess.run\ndef f(c):\n    return RUN(c)\n") == [("x.py", "<module>", 2, False)]
    assert _scan("import subprocess\ndef f(run=subprocess.run):\n    pass\n")[0][3] is False
    assert _scan("from subprocess import run\n")[0][3] is False
    assert _scan("import subprocess\nx: subprocess.Popen[bytes]\n") == []
    assert _scan("import subprocess\ndef f(p: subprocess.Popen) -> subprocess.Popen:\n    pass\n") == []


def starts() -> list[tuple[str, str, int, bool]]:
    """(file, function, line, goes through the wall or git_safe) of every program start in `server/src/mifal`."""
    found: list[tuple[str, str, int, bool]] = []
    for path in sorted(SRC.rglob("*.py")):
        found += _scan(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    return found


def test_every_program_start_is_walled_or_listed() -> None:
    loose = sorted({(f, fn, line) for f, fn, line, ok in starts() if not ok and (f, fn) not in ALLOWED})
    assert not loose, (
        "these program starts are neither inside the wall (`wall.wrapped(argv)`) nor on ALLOWED with a reason; "
        "a program of a repo or an agent must be walled: " + ", ".join(f"{f}:{line} ({fn})" for f, fn, line in loose)
    )


def test_the_allowed_list_has_no_stale_entries() -> None:
    unwalled = {(f, fn) for f, fn, _line, ok in starts() if not ok}
    stale = sorted(set(ALLOWED) - unwalled)
    assert not stale, f"ALLOWED entries that match no unwalled program start any more: {stale}"


def test_every_allowed_entry_has_a_reason() -> None:
    assert all(len(why) > 10 for why in ALLOWED.values())


def test_the_scan_sees_the_known_starts() -> None:
    seen = {(f, fn) for f, fn, _line, _ok in starts()}
    for known in (("runtime/checks_runner.py", "run_shell"), ("tree_env.py", "_walled_run"), ("phone_audit.py", "webkit_installed"),
                  ("vcs/git.py", "_start")):
        assert known in seen
