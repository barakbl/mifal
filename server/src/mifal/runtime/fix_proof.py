"""The proof that the fix of a flaky test works (docs/flaky-tests.md, "Fix not proven").

For a ticket with the `mifal:flaky-fix` marker, the run checks after Run tests that at least one of these holds:

1. the flaky test fails on the merge base with a seed (`MIFAL_TEST_SEED`) or a chaos seed, fails again with the same one,
   and passes with it three times on the branch; or
2. a test that the branch adds or changes fails with the source code of the merge base and passes on the branch.

Everything runs in a throwaway worktree at the merge base, under a time limit. `Prover.prove` is the whole check (no run,
no database: the tests give it small fake repos); `run` is what the executor calls and what it does with the answer: a
`FixProof` on the run record and on the registry row, and one round for the Coder when nothing was proven."""

from __future__ import annotations

import ast
import asyncio
import logging
import os
import re
import shlex
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Awaitable, Callable

from .. import flaky, stability
from ..schemas.fix_proof import FixProof
from . import checks_runner, junit, leftovers, proc_group, targeted_tests, wall  # #1472: the Coder's tests run in the step's wall
from .check_slots import check_env, check_slot, slots_dir
from .childenv import child_environ
from ..vcs import git_safe

if TYPE_CHECKING:
    from ..schemas.workflow import Outcome
    from .executor import RunExecutor

log = logging.getLogger("mifal.fix_proof")

LIMIT_S = 600.0  # the whole check
CHANGED_TEST_S = 180.0  # the share of it for a proof by a changed test
COLLECT_ON = "--continue-on-collection-errors"  # a file that cannot be imported on the old code does not hide the others
SEED_BATCH = 25  # seeds in one pytest process
CONFIRM_PASSES = 3  # passes with the same seed on the branch
SEED_ENV = "MIFAL_TEST_SEED"  # the plugin itself imports pytest: only its folder and these names are used here
SEED_MARK = "mifalseed"
PLUGIN_DIR = Path(__file__).with_name("seed_plugin")
TEST_FILE = re.compile(r"(^|/)(tests?/.*\.py|test_[^/]*\.py|[^/]*_test\.py)$")
#: a failure that only shows that the test uses a name the old code lacks (decision d4)
NEW_NAME = re.compile(r"ImportError|ModuleNotFoundError|cannot import name|collection failure|"
                      r"module '[^']*'(?: from '[^']*'>)? has no attribute|<module [^>]*> does not have the attribute|NameError|fixture '[^']*' not found")

#: the files pytest collects by its default names: a `conftest.py` or a helper in `tests/` holds no test
COLLECTED_FILE = re.compile(r"(^|/)(test_[^/]*\.py|[^/]*_test\.py)$")


class NothingRan(Exception):
    """The pytest run on the merge base executed none of the flaky tests."""


Runner = Callable[[str, Path, dict[str, str], float], Awaitable[int | None]]


@dataclass
class Case:
    nodeid: str
    status: str  # pass | fail | error | skip
    text: str = ""
    message: str = ""  # the `message` attribute of the report: the exception line

    @property
    def why(self) -> str:
        """Where the error is said: the message and the trailing `E ` lines (the source comes first in a traceback)."""
        tail = [ln for ln in self.text.splitlines() if ln.startswith("E ")][-8:]
        return "\n".join([self.message, *tail])

    @property
    def bad(self) -> bool:
        """It failed for a reason that says something about the code, not about a name the old code lacks (d4)."""
        return self.status in ("fail", "error") and not NEW_NAME.search(self.why)


def read_report(path: Path) -> list[Case]:
    """The test cases of a JUnit report; [] when it is missing or not XML."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        return []
    out: list[Case] = []
    for case in root.iter("testcase"):
        tid = junit.nodeid(case.get("classname") or "", case.get("name") or "", case.get("file") or "")
        bad, err, skip = case.find("failure"), case.find("error"), case.find("skipped")
        if bad is not None:
            out.append(Case(tid, "fail", (bad.text or "").strip(), bad.get("message") or ""))
        elif err is not None:
            out.append(Case(tid, "error", (err.text or "").strip(), err.get("message") or ""))
        elif skip is not None:
            out.append(Case(tid, "skip"))
        else:
            out.append(Case(tid, "pass"))
    return out


def seed_of(nodeid: str) -> int | None:
    m = re.search(rf"-?{SEED_MARK}(\d+)\]$", nodeid)
    return int(m.group(1)) if m else None


def base_id(nodeid: str) -> str:
    """`t.py::t[p-mifalseed7]` -> `t.py::t[p]`, `t.py::t[mifalseed7]` -> `t.py::t`: the id the registry knows."""
    return re.sub(rf"-?{SEED_MARK}\d+\]$", "]", nodeid).replace("[]", "")


async def run_shell(command: str, cwd: Path, env: dict[str, str], timeout_s: float) -> int | None:
    """Run `command` in its own session, with a `MIFAL_JOB` and the mark in `env`; None when it was stopped after `timeout_s`.
    At a timeout, a cancel and a normal end everything of its job is ended: SIGTERM, up to 10 s, SIGKILL (#1482)."""
    full, job = proc_group.job_env(env)
    proc = await asyncio.create_subprocess_exec(
        *wall.wrapped(["bash", "-c", command]), cwd=str(cwd), env=full, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    try:
        code = await asyncio.wait_for(checks_runner.wait_exited(proc), max(timeout_s, 0.1))
    except asyncio.TimeoutError:
        await proc_group.end_async(proc, job)
        await proc.wait()
        return None
    except BaseException:
        await proc_group.end_async(proc, job)
        raise
    await proc_group.end_async(proc, job)  # a normal end: what the command left running goes too
    return code


def git(cwd: Path, *args: str) -> str:
    return git_safe.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _is_fixture(node: ast.AST) -> bool:
    """A function with a `fixture` decorator (`@fixture`, `@pytest.fixture(...)`, `@pytest_asyncio.fixture`): pytest does not collect it."""
    for dec in getattr(node, "decorator_list", []):
        target = dec.func if isinstance(dec, ast.Call) else dec
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if name == "fixture":
            return True
    return False


def _test_names(tree: ast.Module) -> list[str]:
    """`test_x` and `TestK::test_m` of a module (the ids inside the file); fixtures are left out."""
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)

    def is_test(n: ast.AST) -> bool:
        return isinstance(n, funcs) and n.name.startswith("test") and not _is_fixture(n)

    out = [n.name for n in tree.body if is_test(n)]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            out += [f"{node.name}::{n.name}" for n in node.body if is_test(n)]
    return out


def changed_test_ids(base_src: dict[str, str | None], new_src: dict[str, str | None]) -> list[str]:
    """The test functions that the branch adds or changes: `{file: source}` at the merge base and on the branch (None: the
    file is not there). Parametrized ids are not expanded: the function id selects every parameter."""
    out: list[str] = []
    for path, new in new_src.items():
        if new is None or not path.endswith(".py") or not COLLECTED_FILE.search(path):
            continue
        try:
            tree = ast.parse(new)
        except (SyntaxError, ValueError):
            continue
        old = base_src.get(path)
        for name in _test_names(tree):
            tid = f"{path}::{name}"
            if old is None or stability.test_code(old, tid) != stability.test_code(new, tid):
                out.append(tid)
    return out


@dataclass
class Prover:
    """One check. `repo` is the branch's worktree, `base_sha` the merge base; `command` is the repo's test command."""

    repo: Path
    base_sha: str
    tests: list[str]
    command: str
    work: Path  # where the throwaway worktree of the merge base goes
    changed: list[str] = field(default_factory=list)  # files that differ from the base (committed or not)
    known_seeds: list[int] = field(default_factory=list)
    install: str | None = None
    limit_s: float = LIMIT_S
    clock: Callable[[], float] = time.monotonic
    runner: Runner = run_shell
    env: dict[str, str] = field(default_factory=dict)
    tried: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._n = 0
        self._start = self._end = 0.0

    # -- plumbing --------------------------------------------------------------------------------------------------

    def left(self) -> float:
        return self._end - self.clock()

    def _seconds(self) -> float:
        return round(self.clock() - self._start, 1)

    def _environ(self, cwd: Path) -> dict[str, str]:
        env = child_environ(self.env)
        extra = [str(PLUGIN_DIR)]
        chaos = next(iter(cwd.glob("**/tests/chaos.py")), None)
        if chaos is not None:
            extra.append(str(chaos.parent))
        env["PYTHONPATH"] = os.pathsep.join([*extra, *filter(None, [env.get("PYTHONPATH")])])
        env.pop(SEED_ENV, None)
        return env

    def _has_reruns(self, cwd: Path) -> bool:
        return any("rerunfailures" in p.read_text(errors="replace") for p in cwd.glob("**/pyproject.toml")
                   if ".venv" not in p.parts)

    def _has_chaos(self, cwd: Path) -> bool:
        return next(iter(cwd.glob("**/tests/chaos.py")), None) is not None

    async def _pytest(self, cwd: Path, ids: list[str], extra: str, *, seed: int | None = None,
                      timeout_s: float | None = None) -> list[Case] | None:
        """One pytest run over `ids` in `cwd`; the cases of its JUnit report, None when the limit stopped it."""
        cmds = targeted_tests.build_node_commands(self.command, ids)
        if not cmds:
            raise ValueError("the test command cannot run these test ids")
        cases: list[Case] = []
        for cmd in cmds:
            self._n += 1
            report = self.work.parent / f"{self.work.name}-{self._n}.xml"
            report.unlink(missing_ok=True)
            reruns = "--reruns 0 " if self._has_reruns(cwd) else ""
            line = f"{cmd.command} -p mifal_seed -p no:cacheprovider {reruns}{extra} --junitxml={shlex.quote(str(report))}"
            env = self._environ(cwd)
            if seed is not None:
                env[SEED_ENV] = str(seed)
            budget = self.left() if timeout_s is None else min(timeout_s, self.left())
            if budget <= 0:
                return None
            if await self.runner(line, cwd / cmd.cwd if cmd.cwd else cwd, env, budget) is None:
                return None
            cases += read_report(report)
        return cases

    async def _pytest_per_file(self, cwd: Path, ids: list[str], *, stop: float | None = None) -> tuple[list[Case], list[str]] | None:
        """The changed tests, one pytest run per file: with node ids, one file that cannot be imported ends the whole session
        even with `--continue-on-collection-errors`, and hides the proof in another file. None when the limit stopped a run; else the cases and the files
        whose run gave no case at all."""
        by_file: dict[str, list[str]] = {}
        for tid in ids:
            by_file.setdefault(tid.split("::", 1)[0], []).append(tid)
        cases: list[Case] = []
        silent: list[str] = []
        for name, file_ids in by_file.items():
            got = await self._pytest(cwd, file_ids, COLLECT_ON, timeout_s=None if stop is None else stop - self.clock())
            if got is None:
                return None
            if not got:
                silent.append(name)
            cases += got
        return cases, silent

    async def _setup(self) -> None:
        self.work.parent.mkdir(parents=True, exist_ok=True)
        if self.work.exists():
            await asyncio.to_thread(self._remove)
        await asyncio.to_thread(git_safe.add_worktree, git, self.repo, self.work, self.base_sha, ["--detach"])
        if self.install:
            if await self.runner(self.install, self.work, child_environ(self.env), min(self.left(), 300.0)) != 0:
                raise RuntimeError("the install of the merge base failed")

    def _remove(self) -> None:
        try:
            git(self.repo, "worktree", "remove", "--force", str(self.work))
        except (subprocess.CalledProcessError, OSError):
            shutil.rmtree(self.work, ignore_errors=True)
            git_safe.run(["git", "worktree", "prune"], cwd=self.repo, capture_output=True)
        for leftover in self.work.parent.glob(f"{self.work.name}-*.xml"):
            leftover.unlink(missing_ok=True)

    def _reset_base(self) -> None:
        git(self.work, "checkout", "--", ".")
        git(self.work, "clean", "-fdq")

    def _proof(self, how: str, tid: str, seed: int | None) -> FixProof:
        return FixProof(state="proven", tests=list(self.tests), how=how, proof_test=tid, seed=seed,  # type: ignore[arg-type]
                        tried=list(self.tried), seconds=self._seconds())

    # -- way 1: a test the branch adds or changes ----------------------------------------------------------------------

    async def _changed_test_way(self) -> FixProof | None:
        files = [f for f in self.changed if f.endswith(".py") and TEST_FILE.search(f)]
        if not files:
            return None
        stop = self.clock() + min(self.left(), CHANGED_TEST_S)
        base_src: dict[str, str | None] = {}
        new_src: dict[str, str | None] = {}
        for f in files:
            mine = self.repo / f
            new_src[f] = mine.read_text(encoding="utf-8", errors="replace") if mine.is_file() else None
            try:
                base_src[f] = git(self.repo, "show", f"{self.base_sha}:{f}")
            except subprocess.CalledProcessError:
                base_src[f] = None
        ids = changed_test_ids(base_src, new_src)
        if not ids:
            return None
        for f in files:  # the branch's tests on the old source code
            target = self.work / f
            if new_src[f] is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.repo / f, target)
        try:
            ran_old = await self._pytest_per_file(self.work, ids, stop=stop)
        finally:
            await asyncio.to_thread(self._reset_base)
        label = f"{len(ids)} changed test{'s' if len(ids) != 1 else ''} on the old code"
        if ran_old is None:
            self.tried.append(f"{label}: out of time")
            return None
        old, silent_old = ran_old
        if not old:  # no report, or none of the tests in it: that is no pass
            self.tried.append(f"{label}: the tests could not run")
            return None
        failed = {base_id(c.nodeid) for c in old if c.bad}
        if not failed:
            if silent_old:
                self.tried.append(f"{label}: the tests could not run: {', '.join(silent_old)}")
            else:
                self.tried.append(f"{label}: " + ("all passed" if all(c.status == "pass" for c in old)
                                                   else "none failed for a reason that counts"))
            return None
        ran_now = await self._pytest_per_file(self.repo, ids)
        if ran_now is None:
            self.tried.append(f"{label}: out of time on the branch")
            return None
        now = ran_now[0]
        if not now:
            self.tried.append(f"{label}: the tests could not run on the branch")
            return None
        passing = {c.nodeid for c in now if c.status == "pass"}
        for tid in sorted(failed):
            if tid in passing:
                self.tried.append(f"{tid} fails on the old code and passes on the branch")
                return self._proof("changed_test", tid, None)
        self.tried.append(f"{label}: failed, and they do not all pass on the branch")
        return None

    # -- way 2: the flaky test itself on the merge base ----------------------------------------------------------------

    async def _hit(self, mode: str, lo: int, hi: int) -> tuple[str, int] | None:
        """A flaky test that fails on the merge base: `seed` runs the seeds lo..hi, `chaos` the chaos seed lo.
        Raises `NothingRan` when the report holds no case for the tests (not there on the merge base, a usage or collection
        error): that is no "no failure"."""
        if mode == "seed":
            cases = await self._pytest(self.work, self.tests, f"--mifal-seeds {lo}-{hi} --maxfail=1")
        else:
            cases = await self._pytest(self.work, self.tests, f"-p chaos --chaos-delay 0.3 --chaos-seed {lo}", seed=0)
        if cases is None:
            raise TimeoutError
        for c in cases:
            if c.bad:
                found = seed_of(c.nodeid)
                return base_id(c.nodeid), (found if mode == "seed" and found is not None else lo)
        if not any(c.status in ("pass", "fail") for c in cases):  # nothing ran, or only errors that name something new
            raise NothingRan
        return None

    async def _confirm(self, mode: str, tid: str, seed: int) -> bool:
        """It fails again with the same seed on the merge base, and passes three times with it on the branch."""
        extra = f"--mifal-seeds {seed}-{seed}" if mode == "seed" else f"-p chaos --chaos-delay 0.3 --chaos-seed {seed}"
        env_seed = None if mode == "seed" else 0
        again = await self._pytest(self.work, [tid], extra, seed=env_seed)
        if again is None or not any(c.bad for c in again):
            self.tried.append(f"{tid} failed with {mode} seed {seed} once on the merge base, not again: no proof")
            return False
        for _ in range(CONFIRM_PASSES):
            mine = await self._pytest(self.repo, [tid], extra, seed=env_seed)
            if not mine or any(c.status != "pass" for c in mine):  # a skipped test is not a pass
                self.tried.append(f"{tid} does not pass on the branch with {mode} seed {seed}")
                return False
        return True

    async def _seed_way(self) -> FixProof | None:
        """The seeds the registry knows first, then batches of seeds, with a chaos round in between."""
        seeds = chaos = turn = 0
        use_chaos = self._has_chaos(self.work)
        known = list(self.known_seeds)
        next_seed, next_chaos = 0, 1
        try:
            while self.left() > 0:
                turn += 1
                if known:
                    mode, lo, hi = "seed", known[0], known.pop(0)
                elif use_chaos and turn % 2 == 0:
                    mode, lo, hi = "chaos", next_chaos, next_chaos
                    next_chaos += 1
                else:
                    mode, lo, hi = "seed", next_seed, next_seed + SEED_BATCH - 1
                    next_seed += SEED_BATCH
                hit = await self._hit(mode, lo, hi)
                if mode == "seed":
                    seeds += hi - lo + 1
                else:
                    chaos += 1
                if hit is not None and await self._confirm(mode, *hit):
                    return self._proof(mode, *hit)
        except NothingRan:
            self.tried.append("the flaky test could not be run on the merge base (not there, or it does not collect)")
            return None
        except TimeoutError:
            pass
        text = f"{seeds} seed{'s' if seeds != 1 else ''} on the merge base: no failure"
        if use_chaos:
            text += f", {chaos} chaos round{'s' if chaos != 1 else ''}: no failure"
        self.tried.append(text if self.left() > 0 else text + " (out of time)")
        return None

    async def prove(self) -> FixProof:
        """The check. A problem that stops it is `not_proven` with its `reason`; the worktree is always removed."""
        self._start = self.clock()
        self._end = self._start + self.limit_s
        result: FixProof | None = None
        try:
            await self._setup()
            result = await self._changed_test_way()
            if result is None and self.tests:
                result = await self._seed_way()
        except (ValueError, RuntimeError, subprocess.CalledProcessError, OSError) as exc:
            detail = getattr(exc, "stderr", "") or str(exc)
            return FixProof(state="not_proven", tests=list(self.tests), tried=list(self.tried),
                            reason=str(detail).strip()[:300], seconds=self._seconds())
        finally:
            await asyncio.shield(asyncio.to_thread(self._remove))
        return result or FixProof(state="not_proven", tests=list(self.tests), tried=list(self.tried), seconds=self._seconds())


# ---- the executor's side -------------------------------------------------------------------------------------------

def is_pytest_id(test_id: str) -> bool:
    return "::" in test_id and test_id.split("::", 1)[0].endswith(".py") and not test_id.startswith("-")


def summary_line(p: FixProof) -> str:
    if p.state == "proven":
        how = {"seed": f"seed {p.seed}", "chaos": f"chaos seed {p.seed}", "changed_test": "a changed test"}.get(p.how or "", "")
        return f"Fix proven: {p.proof_test} fails on the merge base and passes here ({how})"
    return "Fix not proven" + (f": {p.reason}" if p.reason else (f" ({'; '.join(p.tried)})" if p.tried else ""))


def coder_text(p: FixProof) -> str:
    tried = "\n".join(f"- {t}" for t in p.tried) or "- nothing ran"
    return ("The run could not prove that this fix works. A flaky-test fix is proven when a test that the branch adds or "
            "changes fails with the source code of the merge base and passes on the branch, or when the flaky test fails "
            "on the merge base with a seed (`MIFAL_TEST_SEED=N`) or a chaos seed and passes with the same one here.\n\n"
            f"What was tried (over {p.seconds:.0f} s):\n{tried}\n\n"
            "Add or change a test that fails without your fix (for example one that forces the bad order or timing, or "
            "draws the bad number), or make the fix reachable by the flaky test. This is the only round.")


async def run(ex: "RunExecutor", step, outcome: "Outcome") -> "Outcome":
    """After a passed Run tests of a flaky-fix ticket. Never raises: a problem here must not fail the run."""
    r = ex.record
    issue = getattr(ex, "_issue", None)
    if outcome != "pass" or r.kind not in ("issue", "feedback") or issue is None:
        return outcome
    if not flaky.is_fix_ticket(issue.title, issue.body or ""):
        return outcome
    try:
        return await _run(ex, step, issue)
    except Exception as exc:  # noqa: BLE001 - never fail the run
        log.warning("fix proof of %s: %s", r.ticket, exc)
        await _store(ex, step, FixProof(state="not_proven", reason=f"the check failed: {exc}"[:300]))
        return outcome


async def _store(ex: "RunExecutor", step, proof: FixProof) -> None:
    ex.record.fix_proof = proof
    if proof.tests:
        await asyncio.to_thread(flaky.set_fix_proof, ex.env.engine, proof.tests, proof.state == "proven")
    line = summary_line(proof)
    step.summary = f"{step.summary} · {line}" if step.summary else line
    ex._event("info" if proof.state == "proven" else "warning", f"{step.node_name}: {line}", step=step.id)
    ex._save()


async def _run(ex: "RunExecutor", step, issue) -> "Outcome":
    r, env = ex.record, ex.env
    git_port = env.ports.git
    ids = await asyncio.to_thread(flaky.fix_test_ids, env.engine, int(r.ticket), issue.title, issue.body or "")
    tree = await asyncio.to_thread(git_port.tree_hash, ex.worktree) if git_port is not None else ""
    if r.fix_proof is not None and tree and r.fix_proof.tree == tree:
        return "pass"  # the same code: not checked twice
    profile = ex._profile()
    command = profile.commands.get("test") if profile is not None else None

    async def cannot(reason: str) -> "Outcome":
        await _store(ex, step, FixProof(state="not_proven", tests=ids, reason=reason, tree=tree))
        return "pass"

    if not ids or not all(is_pytest_id(i) for i in ids):
        return await cannot("the flaky test is not a pytest test")
    if command is None or git_port is None:
        return await cannot("the repo has no test command to prove it with")
    base = await asyncio.to_thread(git_port.merge_base, "HEAD", f"origin/{r.base_branch}", ex.worktree)
    changed = list(await asyncio.to_thread(git_port.worktree_changes, ex.worktree, base))
    known = sorted({int(o["seed"]) for tid in ids if (row := flaky.get(env.engine, tid)) is not None
                    for o in flaky.occurrences(row) if o.get("seed") is not None})
    install = profile.commands.get("install") if profile is not None else None
    prover = Prover(
        env={**ex._allowed, **check_env(ex._allowed, check_slots=env.settings.max_concurrent_checks),
             **leftovers.marker_env(r.ticket, r.seq, step.id, env.project.root, env.project.home)},  # #1482: found by the mark
        repo=ex.worktree, base_sha=base, tests=ids, command=command.command, changed=changed, known_seeds=known,
        work=ex.paths.ticket_dir(r.ticket) / "proof-worktree", install=install.command if install else None)
    try:  # one of the machine's check slots, as a check takes it; the limit of the proof starts inside `prove`
        async with check_slot(slots_dir(env.project.home), env.settings.max_concurrent_checks):
            proof = (await prover.prove()).model_copy(update={"tree": tree})
    except OSError as exc:
        return await cannot(f"no check slot: {exc}"[:300])
    await _store(ex, step, proof)
    if proof.state == "proven" or proof.reason:
        return "pass"
    found = ex._fail_coder(step.node_id)
    if r.fix_proof_rounds == 0 and found is not None:
        coder, _edge = found
        r.fix_proof_rounds = 1
        proof.round_step = step.id
        ex._uncounted_fail = step.id  # a round of its own: it does not count against the retries
        ex._skipped.discard(step.id)
        ex._node_change[coder.id] = coder_text(proof)
        ex._save()
        return "fail"
    return "pass"
