"""Go and Playwright in an autonomous umbrella's contract (docs/autonomous-umbrella.md, #1563).

Pure text work, no I/O: the command that runs one promise, the `GOFLAGS` skip that leaves other tickets' Go tests out (the
twin of `PYTEST_ADDOPTS`), and what `go test` output says. `targeted_tests` stays as it is, so normal test narrowing does not change."""

from __future__ import annotations

import re
import shlex

_GO_FUNC = re.compile(r"^func\s+(Test(?![a-z])\w*)\s*\(", re.M)
_ASSIGN = re.compile(r"^[A-Za-z_]\w*=")


# ------------------------------------------------------------------ Go names and patterns


def go_tests(text: str) -> list[str]:
    """The `func Test…(` names of a Go test file (not `TestMain`, not `Testlower`), in order, once each."""
    out: list[str] = []
    for n in _GO_FUNC.findall(text):
        if n != "TestMain" and n not in out:
            out.append(n)
    return out


def _go_part(name: str) -> str:
    return "^" + re.escape(name.replace(" ", "_")) + "$"  # go turns the spaces of a subtest name into `_`


def go_pattern(names: list[str]) -> str:
    """The `-run` / `-skip` pattern of test names: `^TestA$`, `^(TestA|TestB)$`. A subtest `TestMove/a b` is `^TestMove$/^a_b$`
    (go splits on `/`); with subtests the names are joined by a top-level `|`. No space is ever in it (`GOFLAGS` is split on spaces)."""
    names = list(dict.fromkeys(names))
    if any("/" in n for n in names):
        return "|".join("/".join(_go_part(p) for p in n.split("/")) for n in names)
    if len(names) == 1:
        return _go_part(names[0])
    return "^(" + "|".join(re.escape(n) for n in names) + ")$"


def add_go_skip(value: str, pattern: str) -> str:
    """A `GOFLAGS` value with `-skip=<pattern>` added. What was there stays; an own `-skip` gets the pattern joined by `|`
    (a second `-skip` would replace the first)."""
    out, found = [], False
    for tok in value.split():
        m = re.match(r"^--?skip=(.*)$", tok)
        if m and not found:
            out.append(f"-skip={m.group(1)}|{pattern}" if m.group(1) else f"-skip={pattern}")
            found = True
        else:
            out.append(tok)
    if not found:
        out.append(f"-skip={pattern}")
    return " ".join(out)


_GOFLAGS = re.compile(r"""\bGOFLAGS=("(?:[^"\\]|\\.)*"|'[^']*'|(?:[^\s;&|()"']|"(?:[^"\\]|\\.)*"|'[^']*')*)""")


def skip_in_command(command: str, pattern: str) -> str:
    """The command text with the skip added to every `GOFLAGS=` assignment in it (a test command that sets `GOFLAGS=` itself
    overrides the environment). Unchanged when there is none."""
    def fix(m: re.Match[str]) -> str:
        raw = m.group(1)
        dynamic = "$" in raw.replace("'", "") or "`" in raw
        if raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
            dynamic = False
        if dynamic:
            inner = raw[1:-1] if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2 else raw
            return 'GOFLAGS="' + inner + '"' + shlex.quote(f" -skip={pattern}")
        try:
            value = " ".join(shlex.split(raw)) if raw else ""
        except ValueError:
            return m.group(0)
        return "GOFLAGS=" + shlex.quote(add_go_skip(value, pattern))

    return _GOFLAGS.sub(fix, command)


# ------------------------------------------------------------------ the command of one promise

_GO_VALUE_FLAGS = {
    "run", "skip", "count", "tags", "timeout", "parallel", "p", "cpu", "coverprofile", "covermode", "coverpkg", "ldflags", "gcflags",
    "mod", "modfile", "overlay", "pkgdir", "bench", "benchtime", "exec", "o", "shuffle", "vet", "asmflags", "buildvcs", "compiler",
    "gccgoflags", "installsuffix", "blockprofile", "blockprofilerate", "cpuprofile", "memprofile", "memprofilerate", "mutexprofile",
    "mutexprofilefraction", "outputdir", "trace", "fuzz", "fuzztime", "fuzzminimizetime", "list", "C", "toolexec", "coverprofile",
    "test.run",
}
_GO_DROP = {"run", "skip", "v", "count", "json", "args", "bench", "benchtime", "fuzz", "list", "c", "o"}


def _tokens(segment: str) -> list[str] | None:
    lex = shlex.shlex(segment, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        return list(lex)
    except ValueError:
        return None


def _is_operator(tok: str) -> bool:
    return bool(tok) and all(c in "();<>|&" for c in tok)


def _prefix_text(tokens: list[str]) -> str:
    out = []
    for t in tokens:
        if _ASSIGN.match(t):
            k, _, v = t.partition("=")
            out.append(f"{k}={shlex.quote(v)}")
        else:
            out.append(shlex.quote(t))
    return " ".join(out)


def is_go_test(segment: str) -> bool:
    return re.search(r"(^|[\s;&|(])go\s+test\b", segment) is not None


def go_command(segment: str, names: list[str], package: str) -> str | None:
    """From a segment with `go test`: the command for `names`, `<env prefix>go test -v -count=1 -run '<pattern>' <kept flags>
    <package>`. Flags such as `-race` and `-tags x` stay; the packages, `-run`, `-skip`, `-v`, `-count`, `-json` and everything
    from the first shell operator (`| tee log` would hide the exit code) go. None when the segment has no `go test`."""
    tokens = _tokens(segment)
    if tokens is None:
        return None
    at = next((i for i in range(len(tokens) - 1) if tokens[i] == "go" and tokens[i + 1] == "test"), None)
    if at is None or not names:
        return None
    kept: list[str] = []
    i = at + 2
    while i < len(tokens):
        tok = tokens[i]
        if _is_operator(tok):
            break
        if tok.startswith("-") and tok != "-":
            flag = tok.lstrip("-")
            name, eq, _ = flag.partition("=")
            takes = name in _GO_VALUE_FLAGS and not eq
            if name == "args":
                break
            if name.lower() not in _GO_DROP:
                kept.append(tok)
                if takes and i + 1 < len(tokens):
                    kept.append(tokens[i + 1])
            elif takes:
                i += 1
        i += 1
    found = re.search(r"(?:^|[\s;&|(])(go\s+test\b)", segment)
    prefix = segment[: found.start(1)].strip() if found else _prefix_text(tokens[:at])
    cmd = f"{prefix} " if prefix else ""
    cmd += f"go test -v -count=1 -run {shlex.quote(go_pattern(names))}"
    cmd += "".join(f" {shlex.quote(k)}" for k in kept)
    return f"{cmd} {shlex.quote(package)}"


_REGEX_CHARS = re.compile(r"([.^$*+?()\[\]{}|\\/])")


def _escape(name: str) -> str:
    return _REGEX_CHARS.sub(lambda m: "\\" + m.group(1), name)


def _operators(text: str) -> list[tuple[int, str]]:
    """[(position, operator)] of the unquoted `;|<>&` runs in `text` (quote-aware, nothing is rebuilt)."""
    out: list[tuple[int, str]] = []
    quote = ""
    i = 0
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = ""
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c in ";|<>&":
            j = i
            while j < len(text) and text[j] in ";|<>&":
                j += 1
            out.append((i, text[i:j]))
            i = j - 1
        i += 1
    return out


def _cut_at_operator(cmd: str) -> str:
    """`cmd` up to the first shell operator after its test runner (`| tee log` would hide the exit code). The text is sliced,
    never rebuilt, so `$PWD` still expands; the `export ... &&` chain in front stays, whatever it holds."""
    runner = re.search(r"\b(playwright|npx|npm|pnpm|yarn|bun)\b", cmd)
    start = 0
    if runner:
        before = cmd[: runner.start()].rfind("&&")
        start = before + 2 if before >= 0 else 0
    for pos, op in _operators(cmd):
        if pos < start or op == "&&":
            continue
        cut = cmd[:pos]
        if op[0] in "<>":
            cut = re.sub(r"(?<=\s)\d+$", "", cut)
        return cut.rstrip()
    return cmd.rstrip()


def playwright_command(segment: str, file: str, name: str | None) -> str:
    """The Playwright command of `segment` for one file and, with a name, one test (`-g`, a regex: only its own characters are
    escaped). `npm run e2e` gets `--` first."""
    cmd = _cut_at_operator(segment.strip())
    if re.search(r"\b(npm|pnpm|yarn|bun)\s+(run\s+)?\S+", cmd) and not re.search(r"\bplaywright\s+test\b", cmd):
        cmd += " --"
    cmd += f" {shlex.quote(file)}"
    if name:
        cmd += f" -g {shlex.quote(_escape(name))}"
    return cmd


def js_name_option(name: str) -> str:
    """vitest and jest: `-t '<title>'` (a regex too)."""
    return f"-t {shlex.quote(_escape(name))}"


# ------------------------------------------------------------------ what the output says

_GO_LINE = re.compile(r"--- (PASS|FAIL|SKIP): (\S+) \(")
_GO_NOT_CHECKED = (
    (re.compile(r"panic: test timed out"), "the go test timed out"),
    (re.compile(r"\[setup failed\]"), "go could not set the package up"),
    (re.compile(r"go\.mod file not found|cannot find main module|no Go files|cannot find package|no required module"), "go found no module or package here"),
    (re.compile(r"dial tcp|no such host|Temporary failure in name resolution|proxy\.golang\.org|connection refused.*(?:go: |download)", re.I), "go could not reach the network"),
)


def classify_go(code: int, output: str, tail: str, expect: str | None = None) -> tuple[str, str]:
    """(`met` | `not_met` | `not_checked`, reason) of a finished `go test -v`. Exit 0 is `met` only when a test passed: no
    matching test, no test file and only skipped tests say nothing."""
    seen: dict[str, str] = {}
    for state, name in _GO_LINE.findall(output):
        seen[name] = state
    leaves = {n: s for n, s in seen.items() if not any(o.startswith(n + "/") for o in seen)}
    if code == 0:
        if expect and "/" in expect:
            # `-run` matches each level alone: a subtest nobody wrote still runs (and passes) its parent
            if seen.get(expect.replace(" ", "_")) == "PASS":
                return "met", ""
            return "not_checked", f"the subtest {expect} did not run (go: the parent test passed alone)"
        if any(s == "PASS" for s in leaves.values()):
            return "met", ""
        if "[no test files]" in output:
            return "not_checked", "the package has no test file"
        if "[no tests to run]" in output or not seen:
            return "not_checked", "no test matched the name (go: no tests to run)"
        return "not_checked", "every test was skipped, none passed"
    for rx, why in _GO_NOT_CHECKED:
        if rx.search(output):
            return "not_checked", f"{why}: {tail[-300:]}"
    if any(s == "FAIL" for s in seen.values()) or "[build failed]" in output or re.search(r"^FAIL\s+\S+\s+[\d.]+s", output, re.M):
        return "not_met", tail
    return "not_checked", f"go test ended with exit {code}, which is not a test result: {tail[-300:]}"


_PW_NOT_CHECKED = re.compile(
    r"Executable doesn't exist|npx playwright install|Looks like Playwright Test or Playwright was just installed|"
    r"webServer was not able to start|is already used, make sure|Timed out waiting .* from config\.webServer", re.I)


def playwright_not_checked(output: str) -> bool:
    """A Playwright run that failed for a missing browser or a web server that did not start: it says nothing of the promise."""
    return _PW_NOT_CHECKED.search(output) is not None


def cwd_and_command(prefix: tuple[str, ...], seg: str) -> tuple[str, str]:
    """(cwd, command) of a leaf with its `cd` / `export` prefixes: only plain `cd` prefixes become a folder; anything else
    keeps the whole chain and runs from the root."""
    if all(re.match(r"^cd\s+\S+$", p) for p in prefix):
        cwd = ""
        for p in prefix:
            d = shlex.split(p)[1].removeprefix("./").rstrip("/")
            cwd = "" if d in (".", "") else (d if d.startswith("/") or not cwd else f"{cwd}/{d}")
        return cwd, seg
    return "", " && ".join([*prefix, seg])
