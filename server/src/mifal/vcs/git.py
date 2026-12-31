"""Git operations on the project's repository, implementing `ports.Git` (docs/phase2.md §5)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter, OrderedDict
from pathlib import Path

from ..runtime.ports import GitError, WorktreeState
from . import git_safe
from .keep_both import keep_both

_EXCLUDE_LINES = ("/.mifal/runtime/", "/.mifal/prod/", "/.mifal/sandbox/")  # private to the operator (docs/prod.md, docs/sandbox.md)
_MIFAL_IDENTITY = ["-c", "user.name=mifal", "-c", "user.email=mifal@users.noreply.github.com"]
_REMOTE_PATTERNS = (
    re.compile(r"^https?://(?:[^@/]+@)?github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$"),
    re.compile(r"^git@github\.com:([^/]+)/([^/]+?)(?:\.git)?/?$"),
    re.compile(r"^ssh://(?:[^@/]+@)?github\.com(?::\d+)?/([^/]+)/([^/]+?)(?:\.git)?/?$"),
)


_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_BETWEEN_MAX = 256  # comparisons kept per GitCli


def git_dir(checkout: Path) -> Path | None:
    """The git dir of the checkout at `checkout` (a linked worktree has a `.git` file that names it), read from disk; None
    when it is not the top of a checkout, or the environment points git elsewhere: then ask git."""
    if "GIT_DIR" in os.environ:
        return None
    dot = checkout / ".git"
    try:
        if dot.is_dir():
            return dot
        kind, _, target = dot.read_text(encoding="utf-8").strip().partition(": ")
    except (OSError, UnicodeDecodeError):
        return None
    return checkout / target if kind == "gitdir" and target else None  # an absolute target replaces `checkout`


def head_sha(checkout: Path) -> str | None:
    """The commit HEAD is at, read from the files git keeps it in, without a process; None = cannot tell, ask git (no
    commit yet, another ref format)."""
    if (gd := git_dir(checkout)) is None:
        return None
    try:
        head = (gd / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = head[5:]
            if not ref.startswith("refs/heads/"):
                return None
            common = gd / (gd / "commondir").read_text(encoding="utf-8").strip() if (gd / "commondir").exists() else gd
            try:
                head = (common / ref).read_text(encoding="utf-8").strip()
            except FileNotFoundError:  # packed: git writes the packed file before it removes the loose one
                lines = (common / "packed-refs").read_text(encoding="utf-8").splitlines()
                head = next((ln[: -len(ref) - 1] for ln in lines if ln.endswith(f" {ref}")), "")
    except (OSError, UnicodeDecodeError):
        return None
    return head if _SHA.fullmatch(head) else None


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def parse_github_remote(url: str) -> str | None:
    """`owner/name` for a github.com remote URL (https, scp-style ssh, ssh://), else None."""
    url = url.strip()
    for pattern in _REMOTE_PATTERNS:
        m = pattern.match(url)
        if m:
            return f"{m.group(1)}/{m.group(2)}"
    return None


def git_version(git: str = "git") -> str | None:
    """The installed git version (e.g. "2.50.1"), or None when git is missing."""
    try:
        proc = subprocess.run([git, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    m = re.search(r"git version (\S+)", proc.stdout)
    return m.group(1) if m else None


def _glob_re(pattern: str) -> re.Pattern[str]:
    """Repo-relative glob → regex: `**/` = any directories (or none), `*` / `?` stay inside one path segment."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out)


class GitCli:
    """`ports.Git` over the git executable. `root` is the project root (the main checkout)."""

    def __init__(self, root: Path, git: str = "git", timeout_s: float = 300) -> None:
        self._root = root
        self._git = git
        self._timeout = timeout_s
        # one GitCli per `repo` setting (runtime/build.py), so these caches die with a change of the setting
        self._origin: tuple[object, str | None] | None = None  # (config stamp, origin repo)
        self._identity: dict[Path, tuple[object, bool]] = {}  # per worktree: (config stamp, user.name and user.email set)
        self._between: OrderedDict[tuple[object, ...], subprocess.CompletedProcess[str]] = OrderedDict()
        self._common_dir: Path | None = None
        self._count_lock = threading.Lock()
        self.count = 0  # the `git` processes this instance started (docs/phase2.md §5)
        self.counts: Counter[str] = Counter()  # the same, by git subcommand

    @property
    def root(self) -> Path:
        """The checkout this adapter works in."""
        return self._root

    # ------------------------------------------------------------------ transport

    def _run(self, args: list[str], cwd: Path | None = None, check: bool = True,
             identity: bool = False, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        with self._count_lock:
            self.count += 1
            self.counts[next((a for a in args if not a.startswith("-") and "=" not in a), "?")] += 1
        cmd = [self._git, *(_MIFAL_IDENTITY if identity and not self._has_identity(cwd) else []), *args]
        try:
            proc = self._start(cmd, cwd or self._root, env=self._env(), input=stdin)
        except FileNotFoundError as e:
            raise GitError("git is not installed") from e
        except subprocess.TimeoutExpired as e:
            raise GitError(f"`git {' '.join(args)}` timed out after {self._timeout:g}s") from e
        if check and proc.returncode != 0:
            tail = "\n".join(proc.stderr.strip().splitlines()[-8:]) or proc.stdout.strip()[-400:]
            raise GitError(f"`git {' '.join(args)}` failed ({proc.returncode}): {tail}")
        return proc

    def _start(self, cmd: list[str], cwd: Path, env: dict[str, str], input: str | None = None) -> subprocess.CompletedProcess[str]:
        """Every git process of mifal's own starts here with no hooks and none of the repository's program settings
        (`git_safe`, #1472): a program inside the wall can write them, and this call runs outside it."""
        try:
            argv = git_safe.harden(cmd, cwd, env)
        except git_safe.HardenError as e:
            raise GitError(str(e)) from e
        return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=self._timeout, env=env, input=input)

    @staticmethod
    def _env() -> dict[str, str]:
        return {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def _config_stamp(self) -> object:
        """Changes when the repository's config file does (`git remote set-url`, `git config user.name`): what the
        caches below are keyed by, so they never outlive the setting they describe. None when it cannot be read."""
        return _stamp(self._root / ".git" / "config")

    def _has_identity(self, cwd: Path | None) -> bool:
        """user.name and user.email are both set. Read once per worktree: it does not change inside a run."""
        key = (cwd or self._root).absolute()
        stamp = self._config_stamp()
        hit = self._identity.get(key)
        if hit is not None and stamp is not None and hit[0] == stamp:
            return hit[1]
        out = self._run(["config", "--get-regexp", r"^user\.(name|email)$"], cwd=cwd, check=False).stdout
        last: dict[str, str] = {}  # the last value of a key wins, as with `config --get`
        for ln in out.splitlines():
            name, _, value = ln.partition(" ")
            last[name] = value.strip()
        found = bool(last.get("user.name") and last.get("user.email"))
        self._identity[key] = (stamp, found)
        return found

    def _compare(self, args: list[str], base: str, head: str, worktree: Path, dots: str = "..",
                 check: bool = True) -> subprocess.CompletedProcess[str]:
        """`git diff <args> base..head` of two commits. The answer for two commits never changes, so it is kept, by their
        full ids (and by git's config and the root `.gitattributes`, which can change what a diff prints). A base that is
        a name, like `origin/main`, can move: it is asked every time."""
        def ask(end: str) -> subprocess.CompletedProcess[str]:
            return self._run(["diff", *args, *([base, end] if dots == " " else [f"{base}{dots}{end}"])], cwd=worktree, check=check)

        sha = head_sha(worktree) if head == "HEAD" else head
        config = self._config_stamp()
        if sha is None or config is None or not _SHA.fullmatch(base) or not _SHA.fullmatch(sha):
            return ask(head)
        key = (*args, dots, base, sha, config, _stamp(worktree / ".gitattributes"))
        with self._count_lock:
            if (hit := self._between.get(key)) is not None:
                self._between.move_to_end(key)
                return hit
        proc = ask(sha)  # by id, not by the name HEAD: a commit made meanwhile must not be kept under the old id
        if proc.returncode in (0, 1):
            with self._count_lock:
                self._between[key] = proc
                while len(self._between) > _BETWEEN_MAX:
                    self._between.popitem(last=False)
        return proc

    def _out(self, args: list[str], cwd: Path | None = None) -> str:
        return self._run(args, cwd=cwd).stdout

    # ------------------------------------------------------------------ Git protocol

    def origin_repo(self) -> str | None:
        stamp = self._config_stamp()
        if self._origin is not None and stamp is not None and self._origin[0] == stamp:
            return self._origin[1]
        proc = self._run(["remote", "get-url", "origin"], check=False)
        repo = parse_github_remote(proc.stdout) if proc.returncode == 0 else None
        self._origin = (stamp, repo)
        return repo

    def fetch(self, branch: str) -> None:
        self._run(["fetch", "origin", branch])

    def rev_parse(self, ref: str, cwd: Path | None = None) -> str:
        if ref == "HEAD" and (sha := head_sha(cwd or self._root)) is not None:
            return sha
        return self._out(["rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=cwd).strip()

    def save_ref(self, sha: str, ref: str) -> None:
        """Keep `sha` at `ref` locally and on origin (refs/mifal/replaced/...). The ref is new: no force needed."""
        self._run(["update-ref", ref, sha])
        self._run(["push", "origin", f"{sha}:{ref}"])

    def keep_ref(self, ref: str, sha: str) -> None:
        """Keep `sha` reachable at the local `ref` (no push)."""
        self._run(["update-ref", ref, sha])

    def remote_branch_exists(self, branch: str) -> bool:
        return bool(self._out(["ls-remote", "--heads", "origin", branch]).strip())

    def _remote_branch_alive(self, branch: str) -> bool:
        """The branch is on the remote. An unreachable remote counts as gone: a tracking ref that cannot be
        confirmed must not become the base of new work."""
        try:
            return self.remote_branch_exists(branch)
        except GitError:
            return False

    def prune_stale_tracking_refs(self, prefix: str = "mifal/issue-") -> list[str]:
        """Delete `origin/<prefix>*` tracking refs whose branch no longer exists on the remote; returns the branch
        names removed. Raises GitError (and prunes nothing) when the remote cannot be listed."""
        head = "refs/remotes/origin/"
        out = self._out(["for-each-ref", "--format=%(refname)", f"{head}{prefix}*"])
        local = {line[len(head):] for line in out.splitlines() if line.startswith(head)}
        if not local:
            return []
        live_out = self._out(["ls-remote", "--heads", "origin", f"{prefix}*"])
        live = {parts[1][len("refs/heads/"):] for parts in (ln.split() for ln in live_out.splitlines())
                if len(parts) == 2 and parts[1].startswith("refs/heads/")}
        gone = sorted(b for b in local if b not in live)
        for b in gone:
            self._run(["update-ref", "-d", f"{head}{b}"])
        return gone

    def worktree_dirty(self, path: Path) -> bool:
        """Uncommitted changes (tracked edits, staged or untracked files; ignored files do not count) or a merge or
        rebase in progress. An unreadable worktree counts as dirty: it is never removed."""
        proc = self._run(["status", "--porcelain"], cwd=path, check=False)
        if proc.returncode != 0 or proc.stdout.strip():
            return True
        for ref in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD"):
            if self._run(["rev-parse", "-q", "--verify", ref], cwd=path, check=False).returncode == 0:
                return True
        return False

    def _local_branch_exists(self, branch: str) -> bool:
        return self._run(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], check=False).returncode == 0

    def _remote_tracking_exists(self, branch: str) -> bool:
        return self._run(["show-ref", "--verify", "--quiet", f"refs/remotes/origin/{branch}"],
                         check=False).returncode == 0

    def _worktree_branch(self, path: Path) -> str | None:
        """Branch checked out in a valid worktree at `path`, else None."""
        if git_safe.drop_unfinished(path) or not (path / ".git").exists():
            return None
        proc = self._run(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path, check=False)
        return proc.stdout.strip() if proc.returncode == 0 else None

    def _ensure_excluded(self) -> None:
        if self._common_dir is None or not self._common_dir.is_dir():
            self._common_dir = Path(self._out(["rev-parse", "--path-format=absolute", "--git-common-dir"]).strip())
        exclude = self._common_dir / "info" / "exclude"
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        have = existing.splitlines()
        missing = [line for line in _EXCLUDE_LINES if line not in have]
        if not missing:
            return
        exclude.parent.mkdir(parents=True, exist_ok=True)
        prefix = "" if not existing or existing.endswith("\n") else "\n"
        exclude.write_text(f"{existing}{prefix}" + "".join(f"{line}\n" for line in missing), encoding="utf-8")

    def ensure_worktree(self, path: Path, branch: str, base_ref: str, reset: bool = False) -> None:
        path = path.absolute()
        self._ensure_excluded()
        if reset:
            self.remove_worktree(path, delete_branch=branch)
        elif self._worktree_branch(path) == branch:
            return
        self._run(["worktree", "prune"])
        if path.exists():
            if any(path.iterdir()):
                raise GitError(f"Cannot create worktree: {path} exists and is not a worktree on {branch}")
            path.rmdir()
        path.parent.mkdir(parents=True, exist_ok=True)
        if self._local_branch_exists(branch):
            self._add_worktree(path, branch)
        elif not reset and self._remote_tracking_exists(branch) and self._remote_branch_alive(branch):
            self._add_worktree(path, f"origin/{branch}", ["-b", branch])
        else:
            self._add_worktree(path, base_ref, ["-b", branch])

    def _add_worktree(self, path: Path, commit: str, options: list[str] | None = None) -> None:
        """Every worktree of this class is made here (`git_safe.add_worktree`, #1601)."""
        done = git_safe.add_worktree(lambda cwd, *a: self._run(list(a), cwd=cwd), self._root, path, commit, options or [])
        if done.returncode != 0:  # not reached: `_run` raises
            raise GitError(f"`git worktree add` failed ({done.returncode})")

    def merge_base(self, a: str, b: str, cwd: Path | None = None) -> str:
        return self._out(["merge-base", a, b], cwd=cwd).strip()

    def patch_id(self, base: str, head: str, cwd: Path | None = None) -> str:
        """What `head` changes since it left `base`, as one id that a clean rebase keeps (`git patch-id --stable`: no line
        numbers, no whitespace); "" when it changes nothing."""
        patch = self._out(["diff", "--no-color", "--no-ext-diff", f"{base}...{head}"], cwd=cwd)
        return self._run(["patch-id", "--stable"], cwd=cwd, stdin=patch).stdout.partition(" ")[0].strip()

    def is_ancestor(self, ancestor: str, ref: str, cwd: Path | None = None) -> bool:
        """True when `ancestor` is reachable from `ref` (`git merge-base --is-ancestor`)."""
        proc = self._run(["merge-base", "--is-ancestor", ancestor, ref], cwd=cwd, check=False)
        if proc.returncode in (0, 1):
            return proc.returncode == 0
        raise GitError(f"`git merge-base --is-ancestor {ancestor} {ref}` failed ({proc.returncode}): "
                       f"{proc.stderr.strip()[-300:]}")

    def behind_commits(self, base: str, head: str, cwd: Path | None = None) -> list[tuple[str, str]]:
        """[(sha, subject)] of the commits on `base` that `head` does not contain, newest first."""
        out = self._out(["log", "--format=%H%x09%s", f"{head}..{base}"], cwd=cwd)
        rows = [line.split("\t", 1) for line in out.splitlines() if line.strip()]
        return [(r[0], r[1] if len(r) > 1 else "") for r in rows]

    def commits_ahead(self, base: str, head: str, cwd: Path | None = None) -> list[tuple[str, str]]:
        """[(sha, subject)] of the commits on `head` that `base` does not contain, newest first."""
        return self.behind_commits(head, base, cwd=cwd)

    def is_on_base(self, base: str, sha: str, cwd: Path | None = None) -> bool | None:
        """True when a commit with the same patch as `sha` is already on `base` (`git cherry`); None when git cannot tell."""
        proc = self._run(["cherry", base, sha, f"{sha}^"], cwd=cwd, check=False)
        if proc.returncode != 0:
            return None
        for line in proc.stdout.splitlines():
            if line[2:].strip() == sha:
                return line.startswith("-")
        return None

    def show_file(self, ref: str, path: str, cwd: Path | None = None) -> str | None:
        """The text of `path` at `ref` (`git show ref:path`); None when the file is not there (read only)."""
        proc = self._run(["show", f"{ref}:{path}"], cwd=cwd, check=False)
        return proc.stdout if proc.returncode == 0 else None

    def merge_conflicts(self, a: str, b: str, cwd: Path | None = None) -> list[str]:
        """The files a merge of `b` into `a` would conflict in; [] when it is clean (`git merge-tree --write-tree`)."""
        proc = self._run(["merge-tree", "--write-tree", "--name-only", "--no-messages", a, b], cwd=cwd, check=False)
        if proc.returncode == 0:
            return []
        if proc.returncode != 1:
            raise GitError(f"`git merge-tree {a} {b}` failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
        lines = proc.stdout.splitlines()[1:]  # the first line is the tree id; then the conflicted names
        return [line for line in lines if line.strip()]

    def merged_tree(self, a: str, b: str, cwd: Path | None = None) -> tuple[str, list[str]]:
        """The tree a merge of `b` into `a` gives, and the files it conflicts in (`git merge-tree --write-tree`: the tree
        has the conflict markers of those files; nothing is written to the work tree or the index)."""
        proc = self._run(["merge-tree", "--write-tree", "--name-only", "--no-messages", a, b], cwd=cwd, check=False)
        if proc.returncode not in (0, 1):
            raise GitError(f"`git merge-tree {a} {b}` failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
        lines = proc.stdout.splitlines()
        if not lines or not _SHA.fullmatch(lines[0].strip()):
            raise GitError(f"`git merge-tree {a} {b}` printed no tree id: {proc.stdout.strip()[:200]!r}")
        return lines[0].strip(), [line for line in lines[1:] if line.strip()]

    def commit_time(self, ref: str, cwd: Path | None = None) -> int:
        """The committer time of `ref` in Unix seconds."""
        out = self._out(["show", "-s", "--format=%ct", f"{ref}^{{commit}}"], cwd=cwd).strip()
        try:
            return int(out)
        except ValueError as exc:
            raise GitError(f"no commit time for {ref}: {out[:80]!r}") from exc

    def fast_forward(self, worktree: Path, branch: str) -> None:
        self._run(["merge", "--ff-only", f"origin/{branch}"], cwd=worktree)

    def merge_in(self, worktree: Path, ref: str) -> list[str]:
        proc = self._run(["merge", "--no-edit", ref], cwd=worktree, check=False, identity=True)
        conflicted = self.unmerged_files(worktree)
        if proc.returncode != 0 and not conflicted:
            tail = "\n".join(proc.stderr.strip().splitlines()[-8:]) or proc.stdout.strip()[-400:]
            raise GitError(f"`git merge {ref}` failed ({proc.returncode}): {tail}")
        return conflicted

    def keep_both(self, worktree: Path, files: list[str], rebasing: bool = False) -> list[str]:
        """Of the unmerged `files`, those where both sides only added lines (`vcs/keep_both.py`): written with both, the
        base branch's first, and staged. The others are not touched. In a rebase git's sides are swapped: "ours" is the
        base branch."""
        done: list[str] = []
        with tempfile.TemporaryDirectory(prefix="mifal-keep-both-") as tmp:
            for name in files:
                target = worktree / name
                sides: list[str] = []
                try:
                    if target.is_symlink() or b"\r" in target.read_bytes():
                        continue  # git's output is read as text here, which would change the line ends
                    for label, stage in (("ours", 3 if rebasing else 2), ("base", 1), ("theirs", 2 if rebasing else 3)):
                        proc = self._run(["show", f":{stage}:{name}"], cwd=worktree, check=False)
                        if proc.returncode != 0:
                            break  # added or deleted on one side
                        side = Path(tmp) / label
                        side.write_text(proc.stdout, encoding="utf-8")
                        sides.append(str(side))
                    if len(sides) != 3:
                        continue
                    proc = self._run(["merge-file", "-p", "--diff3", *sides], cwd=worktree, check=False)
                except (OSError, UnicodeError):
                    continue
                if not 0 < proc.returncode < 128:  # the number of conflicts; anything else is an error
                    continue
                merged = keep_both(name, proc.stdout)
                if merged is None:
                    continue
                target.write_text(merged, encoding="utf-8")
                self._run(["add", "--", name], cwd=worktree)
                done.append(name)
        return done

    def merging(self, worktree: Path) -> bool:
        """A merge was started in the worktree and is not committed yet."""
        gd = git_dir(worktree)
        if gd is not None:
            return (gd / "MERGE_HEAD").exists()
        return self._run(["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=worktree, check=False).returncode == 0

    def merge_abort(self, worktree: Path) -> None:
        self._run(["merge", "--abort"], cwd=worktree, check=False)

    def merge_commits(self, worktree: Path, base_ref: str) -> list[str]:
        """The merge commits in `base_ref..HEAD`, oldest first."""
        out = self._out(["rev-list", "--merges", "--reverse", f"{base_ref}..HEAD"], cwd=worktree)
        return [line.strip() for line in out.splitlines() if line.strip()]

    def squash_onto(self, worktree: Path, base_ref: str, message: str) -> str | None:
        """Make the branch one commit on `base_ref` with the tree it has now: `git reset --soft <base_ref>`, then a commit
        (docs/merge-stage.md). mifal squash-merges, so the shape of the history does not matter, the tree does. Returns
        the new head, or None when the tree equals the base's (nothing left to commit; the branch is then `base_ref`)."""
        old = self.rev_parse("HEAD", worktree)
        try:
            self._run(["reset", "--soft", base_ref], cwd=worktree)
            if not self._run(["diff", "--cached", "--quiet"], cwd=worktree, check=False).returncode:
                return None
            self._run(["commit", "--no-verify", "-m", message], cwd=worktree, identity=True)
            return self.rev_parse("HEAD", worktree)
        except GitError as exc:
            # The branch must not stay on the base with the work only staged (#1570): put it back on the old head.
            try:
                self._run(["reset", "--soft", old], cwd=worktree)
            except GitError as back:
                raise GitError(f"{exc}; putting the branch back on its old head {old} failed too: {back}") from exc
            raise

    def carried_by_content(self, worktree: Path, base_ref: str) -> list[str]:
        """The non-merge commits of `base_ref..HEAD` (oldest first) whose change is already on `base_ref`: the same
        patch-id as a commit there (`git cherry`), or the change applies in reverse to the base's tree (a squash merge
        holds it). Commits with an empty change are not reported."""
        shas = [s for s in self._out(["rev-list", "--no-merges", "--reverse", f"{base_ref}..HEAD"], cwd=worktree).split()]
        if not shas:
            return []
        same_patch = {line[2:].strip() for line in self._out(["cherry", base_ref, "HEAD"], cwd=worktree).splitlines()
                      if line.startswith("- ")}
        fd, tmp = tempfile.mkstemp(prefix="mifal-index-")
        os.close(fd)
        os.remove(tmp)
        env = {**self._env(), "GIT_INDEX_FILE": tmp}
        found: list[str] = []
        try:
            self._run(["rev-parse", "--verify", f"{base_ref}^{{tree}}"], cwd=worktree)
            read = self._start([self._git, "read-tree", base_ref], worktree, env)
            if read.returncode != 0:
                raise subprocess.CalledProcessError(read.returncode, "git read-tree", stderr=read.stderr)
            for sha in shas:
                if sha in same_patch:
                    found.append(sha)
                    continue
                patch = self._run(["diff-tree", "-p", "--binary", "--no-commit-id", "-r", sha], cwd=worktree).stdout
                if not patch.strip():
                    continue
                proc = self._start([self._git, "apply", "-R", "--check", "--cached", "-"], worktree, env, input=patch)
                if proc.returncode == 0:
                    found.append(sha)
        except subprocess.CalledProcessError as exc:
            raise GitError(f"`git read-tree {base_ref}` failed: {(exc.stderr or '').strip()[-300:]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError("checking whether the commits are on the base timed out") from exc
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return found

    def rebase(self, worktree: Path, ref: str) -> list[str]:
        proc = self._run(["rebase", ref], cwd=worktree, check=False, identity=True)
        return self._rebase_result(worktree, proc, f"git rebase {ref}")

    def rebase_onto(self, worktree: Path, newbase: str, upstream: str) -> list[str]:
        proc = self._run(["rebase", "--onto", newbase, upstream], cwd=worktree, check=False, identity=True)
        return self._rebase_result(worktree, proc, f"git rebase --onto {newbase} {upstream}")

    def rebase_continue(self, worktree: Path) -> list[str]:
        self._run(["add", "-A"], cwd=worktree)  # the resolved files, in case the agent did not stage them
        proc = self._run(["-c", "core.editor=true", "rebase", "--continue"], cwd=worktree, check=False, identity=True)
        return self._rebase_result(worktree, proc, "git rebase --continue")

    def _rebase_result(self, worktree: Path, proc: subprocess.CompletedProcess[str], what: str) -> list[str]:
        conflicted = self.unmerged_files(worktree)
        if proc.returncode != 0 and not conflicted:
            tail = "\n".join(proc.stderr.strip().splitlines()[-8:]) or proc.stdout.strip()[-400:]
            raise GitError(f"`{what}` failed ({proc.returncode}): {tail}")
        return conflicted

    def rebase_abort(self, worktree: Path) -> None:
        self._run(["rebase", "--abort"], cwd=worktree, check=False)

    def reset_hard(self, worktree: Path, ref: str) -> None:
        self._run(["reset", "--hard", ref], cwd=worktree)

    def changed_files(self, worktree: Path, base: str) -> list[str]:
        out = self._compare(["--name-only", "-z"], base, "HEAD", worktree, "...").stdout
        return [f for f in out.split("\0") if f]

    def changed_name_status(self, worktree: Path, base: str) -> list[tuple[str, str, str | None]]:
        out = self._compare(["--name-status", "-z", "-M"], base, "HEAD", worktree, "...").stdout
        parts = out.split("\0")
        res: list[tuple[str, str, str | None]] = []
        i = 0
        while i < len(parts) and parts[i]:
            code = parts[i][0]
            if code in "RC" and i + 2 < len(parts):
                res.append((code, parts[i + 2], parts[i + 1]))
                i += 3
            elif i + 1 < len(parts):
                res.append((code, parts[i + 1], None))
                i += 2
            else:
                break
        return res

    def worktree_changes(self, worktree: Path, base: str) -> list[str]:
        tracked = self._run(["diff", "--name-only", "-z", base], cwd=worktree).stdout
        new = self._run(["ls-files", "--others", "--exclude-standard", "-z"], cwd=worktree).stdout
        return sorted({f for f in (tracked + "\0" + new).split("\0") if f})

    def tree_hash(self, worktree: Path) -> str:
        """The tree hash of the worktree as it is now, uncommitted and new files included (#395): `git add -A` into a
        temporary copy of the index, then `git write-tree`. The real index is never touched. The same recipe as the
        pytest plugin that records the agent's test sessions, so the two hashes compare."""
        index = self._run(["rev-parse", "--git-path", "index"], cwd=worktree).stdout.strip()
        real = Path(index) if Path(index).is_absolute() else worktree / index
        fd, tmp = tempfile.mkstemp(prefix="mifal-index-")
        os.close(fd)
        try:
            if real.is_file():
                shutil.copyfile(real, tmp)
            else:
                os.remove(tmp)
            env = {**self._env(), "GIT_INDEX_FILE": tmp}
            with self._count_lock:
                self.count += 2
                self.counts["add"] += 1
                self.counts["write-tree"] += 1
            for args in (["add", "-A"], ["write-tree"]):
                proc = self._start([self._git, *args], worktree, env)
                if proc.returncode != 0:
                    raise GitError(f"`git {' '.join(args)}` failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")
            return proc.stdout.strip()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def worktree_state(self, worktree: Path, base: str) -> WorktreeState:
        """The worktree as it is now against `base`, uncommitted and new files included (#1392). It compares `base` with
        `tree_hash` (a snapshot through a temporary index), so the real index and the files are never touched. Ignored
        files are not in the snapshot; `.mifal/` and nested worktrees (a directory where git sees a gitlink) are
        dropped."""
        tree = self.tree_hash(worktree)

        def kept(path: str) -> bool:
            return path != ".mifal" and not path.startswith(".mifal/") and not (worktree / path).is_dir()

        files: list[tuple[str, int, int, str | None]] = []
        parts = self._run(["diff", "--numstat", "-z", "-M", base, tree], cwd=worktree).stdout.split("\0")
        i = 0
        while i < len(parts) and parts[i]:
            added, _, rest = parts[i].partition("\t")
            deleted, _, name = rest.partition("\t")
            old: str | None = None
            if name == "" and i + 2 < len(parts):  # a rename: `a\td\t\0old\0new\0`
                old, name = parts[i + 1], parts[i + 2]
                i += 3
            else:
                i += 1
            if name and kept(name):
                files.append((name, int(added) if added.isdigit() else 0, int(deleted) if deleted.isdigit() else 0, old))
        changed = new = 0
        parts = self._run(["diff", "--name-status", "-z", "-M", "HEAD", tree], cwd=worktree).stdout.split("\0")
        i = 0
        while i < len(parts) and parts[i]:
            code = parts[i][0]
            step = 3 if code in "RC" else 2
            path = parts[i + step - 1] if i + step - 1 < len(parts) else ""
            i += step
            if not path or not kept(path):
                continue
            if code == "A":
                new += 1
            else:
                changed += 1
        return WorktreeState(files=files, changed=changed, new=new)

    def unmerged_files(self, worktree: Path) -> list[str]:
        out = self._run(["diff", "--name-only", "--diff-filter=U", "-z"], cwd=worktree).stdout
        return [f for f in out.split("\0") if f]

    def unresolved_conflicts(self, worktree: Path) -> list[str]:
        """Files that still carry conflict markers: unmerged files whose content has them (an edited but not yet
        `git add`ed file is fine), plus any file with leftover markers in the change against HEAD."""
        files: list[str] = []
        for name in self.unmerged_files(worktree):
            try:
                text = (worktree / name).read_text(encoding="utf-8", errors="replace")
            except OSError:  # deleted as the resolution
                continue
            if any(ln.startswith(("<<<<<<< ", ">>>>>>> ")) for ln in text.splitlines()):
                files.append(name)
        check = self._run(["diff", "--check", "HEAD"], cwd=worktree, check=False).stdout
        for line in check.splitlines():
            name, _, rest = line.partition(":")
            lineno = rest.partition(":")[0]
            if "leftover conflict marker" not in line or not name or name in files or not lineno.isdigit():
                continue
            try:  # git also flags a bare `=======` line (a heading underline): only real <<< / >>> markers count
                lines = (worktree / name).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            idx = int(lineno) - 1
            if 0 <= idx < len(lines) and lines[idx].startswith(("<<<<<<< ", ">>>>>>> ")):
                files.append(name)
        return files

    def remove_worktree(self, path: Path, delete_branch: str | None = None) -> None:
        path = path.absolute()
        self._run(["worktree", "remove", "--force", str(path)], check=False)
        if path.exists() and not (path / ".git").exists():
            # Not a registered worktree (leftover directory): drop it so it can be recreated.
            shutil.rmtree(path, ignore_errors=True)
        self._run(["worktree", "prune"])
        if delete_branch and self._local_branch_exists(delete_branch):
            self._run(["branch", "-D", delete_branch])

    def _changed_now(self, worktree: Path, ref: str) -> list[str]:
        """Tracked files that differ from `ref` (also deleted ones), and untracked files that are not ignored."""
        tracked = self._run(["diff", "--name-only", "--no-renames", "-z", ref], cwd=worktree, check=False).stdout
        new = self._run(["ls-files", "--others", "--exclude-standard", "-z"], cwd=worktree).stdout
        return sorted({f for f in (tracked + "\0" + new).split("\0") if f})

    def restore_paths(self, worktree: Path, ref: str, patterns: list[str]) -> list[str]:
        """Files that match `patterns` and differ from `ref` go back to it: a file `ref` has is checked out from it, any
        other is removed (from the disk and the index). Returns the paths touched (#1585)."""
        from ..runtime.where_to_look import covers

        back: list[str] = []
        for rel in self._changed_now(worktree, ref):
            if not covers(patterns, rel):
                continue
            if self._run(["--literal-pathspecs", "cat-file", "-e", f"{ref}:{rel}"], cwd=worktree, check=False).returncode == 0:
                self._run(["--literal-pathspecs", "checkout", ref, "--", rel], cwd=worktree)
            else:
                self._run(["--literal-pathspecs", "rm", "-f", "-q", "--cached", "--ignore-unmatch", "--", rel], cwd=worktree)
                target = worktree / rel
                if target.is_symlink() or target.is_file():
                    target.unlink()
            back.append(rel)
        return back

    def commit_paths(self, worktree: Path, patterns: list[str], message: str) -> str | None:
        """Commit only the files that match `patterns` (not ignored ones); the new sha, or None when nothing changed."""
        from ..runtime.where_to_look import covers

        mine = [f for f in self._changed_now(worktree, "HEAD") if covers(patterns, f)]
        if not mine:
            return None
        self._run(["--literal-pathspecs", "add", "-A", "--", *mine], cwd=worktree)
        if self._run(["diff", "--cached", "--quiet"], cwd=worktree, check=False).returncode == 0:
            return None
        self._run(["commit", "-m", message], cwd=worktree, identity=True)
        return self.rev_parse("HEAD", cwd=worktree)

    def push_head(self, worktree: Path, branch: str) -> None:
        """Push the (maybe detached) HEAD to the branch on origin, without force."""
        self._run(["push", "origin", f"HEAD:refs/heads/{branch}"], cwd=worktree)

    def commit_all(self, worktree: Path, message: str) -> str | None:
        self._run(["add", "-A"], cwd=worktree)
        # a merge the Coder resolved in favour of its own side stages nothing, but it must still be concluded: the
        # merge commit is what puts the other branch's head into this one
        if self._run(["diff", "--cached", "--quiet"], cwd=worktree, check=False).returncode == 0:
            if not self.merging(worktree):
                return None
        self._run(["commit", "--allow-empty", "-m", message], cwd=worktree, identity=True)
        return self.rev_parse("HEAD", cwd=worktree)

    def show_patch(self, worktree: Path, sha: str) -> str:
        return self._out(["show", "--format=", "--patch", sha], cwd=worktree)

    def diff_stat(self, worktree: Path, base: str, head: str = "HEAD") -> list[tuple[str, int, int]]:
        out = self._compare(["--numstat"], base, head, worktree).stdout
        stats: list[tuple[str, int, int]] = []
        for line in out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) != 3:
                continue
            added, deleted, name = parts
            stats.append((name, int(added) if added.isdigit() else 0, int(deleted) if deleted.isdigit() else 0))
        return stats

    def diff_numstat_exact(self, worktree: Path, base: str, head: str = "HEAD") -> list[tuple[str, int, int]]:
        """Like `diff_stat`, but without rename detection and with NUL-separated, unquoted paths, so a path rule
        sees the real new path of every file (a move into `.github/workflows/` is an add there)."""
        out = self._compare(["--numstat", "--no-renames", "-z"], base, head, worktree).stdout
        stats: list[tuple[str, int, int]] = []
        for rec in out.split("\0"):
            parts = rec.split("\t", 2)
            if len(parts) != 3 or not parts[2]:
                continue
            added, deleted, name = parts
            stats.append((name, int(added) if added.isdigit() else 0, int(deleted) if deleted.isdigit() else 0))
        return stats

    def changed_between(self, worktree: Path, base: str, head: str) -> list[str]:
        out = self._compare(["--name-only", "--no-renames", "-z"], base, head, worktree).stdout
        return [f for f in out.split("\0") if f]

    def deleted_between(self, worktree: Path, base: str, head: str) -> list[str]:
        out = self._compare(["--name-only", "--no-renames", "--diff-filter=D", "-z"], base, head, worktree).stdout
        return [f for f in out.split("\0") if f]

    def diff_patch(self, worktree: Path, base: str, head: str = "HEAD") -> str:
        return self._out(["diff", "--no-color", "--no-ext-diff", f"{base}..{head}"], cwd=worktree)

    def log_first_parent(self, worktree: Path, old: str, new: str) -> list[tuple[str, str]]:
        out = self._out(["log", "--first-parent", "--format=%H%x00%s", f"{old}..{new}"], cwd=worktree)
        commits: list[tuple[str, str]] = []
        for line in out.splitlines():
            sha, _, subject = line.partition("\0")
            if sha:
                commits.append((sha, subject))
        return commits

    def recent_first_parent(self, ref: str, limit: int) -> list[tuple[str, str, str]]:
        """The newest `limit` first-parent commits of `ref` as (sha, committed-at ISO, subject), newest first."""
        out = self._out(["log", "--first-parent", f"-n{int(limit)}", "--format=%H%x00%cI%x00%s", ref])
        rows: list[tuple[str, str, str]] = []
        for line in out.splitlines():
            sha, _, rest = line.partition("\0")
            at, _, subject = rest.partition("\0")
            if sha:
                rows.append((sha, at, subject))
        return rows

    def blame_commit(self, path: str, start: int, end: int, ref: str = "HEAD") -> list[str]:
        proc = self._run(["blame", "--porcelain", "-L", f"{int(start)},{int(end)}", ref, "--", path], check=False)
        if proc.returncode != 0:
            return []
        shas = [ln.split()[0] for ln in proc.stdout.splitlines() if re.match(r"^[0-9a-f]{40} \d+ \d+", ln)]
        return list(dict.fromkeys(shas))

    def log_path(self, path: str, ref: str = "HEAD") -> list[tuple[str, int, str]]:
        proc = self._run(["log", "--format=%H%x00%ct%x00%s", ref, "--", path], check=False)
        if proc.returncode != 0:
            return []
        rows: list[tuple[str, int, str]] = []
        for line in proc.stdout.splitlines():
            sha, _, rest = line.partition("\0")
            at, _, subject = rest.partition("\0")
            if sha and at.isdigit():
                rows.append((sha, int(at), subject))
        return rows

    def diff_patch_paths(self, worktree: Path, base: str, head: str, paths: list[str]) -> str:
        if not paths:
            return ""
        return self._out(["diff", "--no-color", "--no-ext-diff", f"{base}..{head}", "--", *paths], cwd=worktree)

    def has_diff(self, worktree: Path, base: str) -> bool:
        proc = self._compare(["--quiet"], base, "HEAD", worktree, " ", check=False)  # same commit: no diff
        if proc.returncode in (0, 1):
            return proc.returncode == 1
        raise GitError(f"`git diff --quiet {base} HEAD` failed ({proc.returncode}): {proc.stderr.strip()[-300:]}")

    def push(self, worktree: Path, branch: str, force_with_lease: bool = True) -> None:
        args = ["push", "-u", "origin", branch]
        if force_with_lease:
            args.insert(1, "--force-with-lease")
        self._run(args, cwd=worktree)

    # ------------------------------------------------------------------ phase 6 (docs/repo-knowledge.md)

    def ensure_detached_worktree(self, path: Path, ref: str) -> None:
        path = path.absolute()
        self._ensure_excluded()
        self.remove_worktree(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._add_worktree(path, ref, ["--detach", "--force"])

    def ls_tree(self, ref: str, paths: list[str]) -> list[tuple[str, str]]:
        self.rev_parse(ref)  # GitError for an unknown ref
        if not paths:
            return []
        patterns = [_glob_re(p) for p in paths]
        out = self._out(["ls-tree", "-r", "--full-tree", ref])
        entries: list[tuple[str, str]] = []
        for line in out.splitlines():
            meta, _, name = line.partition("\t")
            parts = meta.split()
            if len(parts) == 3 and parts[1] == "blob" and name and any(p.fullmatch(name) for p in patterns):
                entries.append((name, parts[2]))
        return sorted(entries)

    def list_files(self, ref: str, prefix: str) -> list[str]:
        """The blobs under `prefix/` at `ref` (sorted); GitError for an unknown ref."""
        self.rev_parse(ref)
        out = self._out(["ls-tree", "-r", "--name-only", "--full-tree", ref, "--", prefix])
        return sorted(line for line in out.splitlines() if line)

    def discard_changes(self, worktree: Path) -> bool:
        dirty = bool(self._out(["status", "--porcelain"], cwd=worktree).strip())
        if dirty:
            self._run(["reset", "--hard", "HEAD"], cwd=worktree)
            self._run(["clean", "-fd"], cwd=worktree)
        return dirty

    def create_branch_worktree(self, path: Path, branch: str, base_ref: str) -> None:
        path = path.absolute()
        self._ensure_excluded()
        self.remove_worktree(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._add_worktree(path, base_ref, ["-b", branch])

    def revert_commit(self, worktree: Path, sha: str) -> bool:
        """`git revert` of the merge commit `sha` (a squash or rebase merge has one parent; a real merge commit is
        reverted against its first parent). True when a revert commit was made, False when `sha` changes nothing
        any more; GitError when it does not revert cleanly (the revert is aborted, the worktree is left clean)."""
        parents = self._out(["rev-list", "--parents", "-n", "1", "--end-of-options", sha], cwd=worktree).split()[1:]
        args = ["revert", "--no-edit", *(["-m", "1"] if len(parents) > 1 else []), "--end-of-options", sha]
        proc = self._run(args, cwd=worktree, check=False, identity=True)
        if proc.returncode == 0:
            return True
        self._run(["revert", "--abort"], cwd=worktree, check=False)
        text = (proc.stdout + proc.stderr).lower()
        if "nothing to commit" in text or "empty" in text:
            self._run(["reset", "--hard", "HEAD"], cwd=worktree, check=False)
            return False
        tail = "\n".join(proc.stderr.strip().splitlines()[-8:]) or proc.stdout.strip()[-400:]
        raise GitError(f"`git revert {sha[:7]}` failed ({proc.returncode}): {tail}")
