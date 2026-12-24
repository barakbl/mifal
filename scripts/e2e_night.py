#!/usr/bin/env python3
"""Keep ONE GitHub issue about the night's browser tests (.github/workflows/e2e-night.yml, docs/ci.md).

It reads the Playwright JSON report of every part of the night and judges the night:

- red:    at least one test failed (its retry failed too);
- broken: a part has no report or an unreadable one, ran no test, or reported an error of its own (a global timeout, a
          server that did not start). A night can be red and broken at once;
- green:  every expected part reported, tests ran, nothing failed.

Then it acts on the issue found by the marker `<!-- e2e-night -->` among the open issues of `github-actions[bot]`:

- red or broken, no issue yet: open it, with the failing tests and the link to the run;
- red, issue open: replace its body; comment only when the list of failing tests changed (new, fixed);
- broken, issue open: name the broken parts, keep the earlier list as "last known" and never close it;
- green: comment with the run link and close the issue; no issue: do nothing.

Standard library only (it runs on a bare runner). `--dry-run` prints what it would write and writes nothing.
Exit 0 = done, 1 = a GitHub call failed, 2 = bad arguments.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

MARKER = "<!-- e2e-night -->"
BOT = "github-actions[bot]"
TITLE = "Browser tests failed last night"
MAX_LISTED = 50
BODY_LIMIT = 65536  # GitHub rejects an issue body longer than this
KEYS_RE = re.compile(r"<!-- e2e-night:keys ([A-Za-z0-9+/=]+) -->")
FAILING_OPEN, FAILING_CLOSE = "<!-- e2e-night:failing -->", "<!-- /e2e-night:failing -->"
REPORT_NAME = re.compile(r"^e2e-night-(?P<part>.+)\.json$")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass(frozen=True)
class Failure:
    """One test that failed, or passed only on its retry (flaky)."""

    key: str  # `file:line title [project]`
    error: str = ""

    def line(self) -> str:
        return f"- `{self.key}`" + (f" — {self.error}" if self.error else "")


@dataclass
class Night:
    failing: list[Failure] = field(default_factory=list)
    flaky: list[Failure] = field(default_factory=list)
    broken: list[str] = field(default_factory=list)  # one sentence per broken part
    parts: int = 0  # reports read

    @property
    def red(self) -> bool:
        return bool(self.failing)

    @property
    def green(self) -> bool:
        return not self.failing and not self.broken


# --- reading the reports ---------------------------------------------------------------------------------------------


def clean(text: str, limit: int = 200) -> str:
    """The first non-empty line of an error, without colour codes and backticks, cut to `limit` characters."""
    for raw in ANSI.sub("", text or "").splitlines():
        line = raw.replace("`", "'").strip()
        if line:
            return line if len(line) <= limit else line[: limit - 1] + "…"
    return ""


def _error_of(test: dict[str, Any]) -> str:
    """The first error line of the last attempt of a test."""
    results = test.get("results") or []
    for result in reversed(results):
        errors = result.get("errors") or ([result["error"]] if result.get("error") else [])
        for err in errors:
            text = clean(err.get("message") or err.get("stack") or "")
            if text:
                return text
    return ""


def _walk(suite: dict[str, Any], seen: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> None:
    for spec in suite.get("specs") or []:
        for test in spec.get("tests") or []:
            seen.append((suite.get("file") or spec.get("file") or "", spec, test))
    for child in suite.get("suites") or []:
        _walk(child, seen)


def read_report(data: dict[str, Any]) -> tuple[list[Failure], list[Failure], int, list[str]]:
    """(failing, flaky, executed, errors) of one Playwright JSON report. Suites nest to any depth (`describe`)."""
    found: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    for suite in data.get("suites") or []:
        _walk(suite, found)
    failing: list[Failure] = []
    flaky: list[Failure] = []
    executed = 0
    for file, spec, test in found:
        status = test.get("status")
        if status in ("skipped",):
            continue
        executed += 1
        if status not in ("unexpected", "flaky"):
            continue
        where = f"{spec.get('file') or file}:{spec.get('line', 0)}"
        title = clean(spec.get("title") or "", 120).replace("`", "'")
        item = Failure(f"{where} {title} [{test.get('projectName', '?')}]", _error_of(test))
        (failing if status == "unexpected" else flaky).append(item)
    errors = [clean(e.get("message") or "", 200) or "an error without text" for e in data.get("errors") or []]
    return failing, flaky, executed, errors


def judge(reports_dir: Path, expected: list[str]) -> Night:
    """Read every `e2e-night-<part>.json` under `reports_dir` (any depth) and judge the night against the expected parts."""
    night = Night()
    files: dict[str, Path] = {}
    if reports_dir.is_dir():
        for path in sorted(reports_dir.rglob("*.json")):
            m = REPORT_NAME.match(path.name)
            if m:
                files[m["part"]] = path
    for part in expected:
        path = files.get(part)
        if path is None:
            night.broken.append(f"`{part}` wrote no report (the job ended before Playwright could)")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            failing, flaky, executed, errors = read_report(data)
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            night.broken.append(f"`{part}` wrote a report that cannot be read ({clean(str(exc), 100)})")
            continue
        night.parts += 1
        night.failing += failing
        night.flaky += flaky
        if executed == 0:
            night.broken.append(f"`{part}` ran no test")
        if errors:
            night.broken.append(f"`{part}` reported an error: {errors[0]}")
    return night


# --- the issue text -------------------------------------------------------------------------------------------------


def _listed(items: list[Failure]) -> list[str]:
    lines = [f.line() for f in items[:MAX_LISTED]]
    if len(items) > MAX_LISTED:
        lines.append(f"- … and {len(items) - MAX_LISTED} more (the report of the run lists them all)")
    return lines


def keys_in(body: str) -> list[str]:
    """The test keys an earlier body stands for: the full list kept in a hidden comment, else the listed lines."""
    m = KEYS_RE.search(body or "")
    if m:
        try:
            keys = json.loads(zlib.decompress(base64.b64decode(m.group(1))))
            if isinstance(keys, list):
                return [str(k) for k in keys]
        except (ValueError, zlib.error):
            pass
    m = re.search(re.escape(FAILING_OPEN) + r"(.*?)" + re.escape(FAILING_CLOSE), body or "", re.S)
    if not m:
        return []
    return [k.group(1) for k in (re.match(r"- `([^`]+)`", ln) for ln in m.group(1).splitlines()) if k]


def _keys_comment(keys: list[str]) -> str:
    """All keys, so the next night compares with the whole list and not with the 50 that are shown."""
    payload = base64.b64encode(zlib.compress(json.dumps(keys).encode())).decode()  # no "-" or ">" to end the comment
    return f"<!-- e2e-night:keys {payload} -->"


def known_keys(night: Night, previous: str | None) -> list[str]:
    """Tonight's failing tests, plus (when a part broke) the earlier ones that tonight cannot confirm or clear."""
    keys = [f.key for f in night.failing]
    if night.broken and previous:
        keys += [k for k in keys_in(previous) if k not in keys]
    return keys


def failing_section(body: str) -> str:
    m = re.search(re.escape(FAILING_OPEN) + r"(.*?)" + re.escape(FAILING_CLOSE), body or "", re.S)
    return m.group(1).strip() if m else ""


def render(night: Night, run_url: str, previous: str | None) -> str:
    """The issue body of a red or broken night. `previous` is the old body, kept as "last known" when the night broke."""
    status = "red" if night.red else "broken"
    out = [MARKER, f"The browser tests (`web/e2e`) ran last night: **{status}**. [The run]({run_url}) has the HTML report and the screenshots of failures.", ""]
    tonight = {f.key for f in night.failing}
    unconfirmed = [k for k in known_keys(night, previous) if k not in tonight] if night.failing else []
    if night.failing:
        out += [f"## Failing tests ({len(night.failing)})", FAILING_OPEN, *_listed(night.failing), FAILING_CLOSE, ""]
        if unconfirmed:
            out += ["## Not confirmed tonight", "Failed on an earlier night; a part broke, so tonight cannot say whether they still fail.",
                    *[f"- `{k}`" for k in unconfirmed[:MAX_LISTED]], ""]
    elif previous and failing_section(previous):
        out += ["## Last known failing tests", "This night broke before it could say whether they still fail.", FAILING_OPEN, failing_section(previous), FAILING_CLOSE, ""]
    if night.broken:
        out += ["## Parts that broke", *[f"- {b}" for b in night.broken], ""]
    if night.flaky:
        out += [f"## Passed on the retry ({len(night.flaky)})", *_listed(night.flaky), ""]
    footer = ["This issue is kept by `scripts/e2e_night.py`: it is updated on the next red night and closed on the next green one. Do not close it by hand."]
    keys = _keys_comment(known_keys(night, previous))
    body = "\n".join([*out, keys, "", *footer])
    if len(body) > BODY_LIMIT:  # last guard: leave the key list out, keys_in then sees the listed lines
        body = "\n".join([*out, *footer])
    return body[:BODY_LIMIT]


def change_comment(old: list[str], new: list[str], run_url: str) -> str | None:
    """A comment for a change in the list of failing tests, or None when it is the same."""
    added = [k for k in new if k not in old]
    fixed = [k for k in old if k not in new]
    if not added and not fixed:
        return None
    lines = [f"[Another red night]({run_url}): the list changed."]
    if added:
        lines += ["", "New:", *[f"- `{k}`" for k in added[:MAX_LISTED]]]
    if fixed:
        lines += ["", "Fixed:", *[f"- `{k}`" for k in fixed[:MAX_LISTED]]]
    return "\n".join(lines)


# --- GitHub -----------------------------------------------------------------------------------------------------------


class GitHubError(RuntimeError):
    pass


class Issues(Protocol):
    def open_issues(self) -> list[dict[str, Any]]: ...
    def create(self, title: str, body: str) -> int: ...
    def update(self, number: int, body: str) -> None: ...
    def comment(self, number: int, body: str) -> None: ...
    def close(self, number: int) -> None: ...


class GitHub:
    """The few calls the script needs, through `gh api` with the JSON on stdin."""

    def __init__(self, repo: str) -> None:
        self.repo = repo

    def _api(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        cmd = ["gh", "api", "-X", method, path]
        if payload is not None:
            cmd += ["--input", "-"]
        try:
            done = subprocess.run(cmd, input=json.dumps(payload) if payload is not None else None, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GitHubError(f"{' '.join(cmd[:5])} failed: {exc}") from exc
        if done.returncode != 0:
            raise GitHubError(f"{method} {path} failed: {clean(done.stderr or done.stdout, 300)}")
        try:
            return json.loads(done.stdout) if done.stdout.strip() else None
        except ValueError as exc:
            raise GitHubError(f"{method} {path} answered something that is not JSON") from exc

    def open_issues(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for page in range(1, 21):  # 2000 open issues at most
            batch = self._api("GET", f"repos/{self.repo}/issues?state=open&per_page=100&page={page}")
            if not isinstance(batch, list):
                raise GitHubError("the issue list is not a list")
            found += batch
            if len(batch) < 100:
                break
        return found

    def create(self, title: str, body: str) -> int:
        made = self._api("POST", f"repos/{self.repo}/issues", {"title": title, "body": body})
        return int(made["number"])

    def update(self, number: int, body: str) -> None:
        self._api("PATCH", f"repos/{self.repo}/issues/{number}", {"body": body})

    def comment(self, number: int, body: str) -> None:
        self._api("POST", f"repos/{self.repo}/issues/{number}/comments", {"body": body})

    def close(self, number: int) -> None:
        self._api("PATCH", f"repos/{self.repo}/issues/{number}", {"state": "closed", "state_reason": "completed"})


class DryRun:
    """Reads like the real thing, writes nothing: prints what would happen."""

    def __init__(self, inner: Issues, out: Any = None) -> None:
        self.inner = inner
        self.out = out or sys.stdout

    def open_issues(self) -> list[dict[str, Any]]:
        return self.inner.open_issues()

    def _say(self, what: str, body: str = "") -> None:
        print(f"[dry run] {what}" + (f"\n{body}\n" if body else ""), file=self.out)

    def create(self, title: str, body: str) -> int:
        self._say(f"would open an issue: {title}", body)
        return 0

    def update(self, number: int, body: str) -> None:
        self._say(f"would replace the body of #{number}", body)

    def comment(self, number: int, body: str) -> None:
        self._say(f"would comment on #{number}", body)

    def close(self, number: int) -> None:
        self._say(f"would close #{number}")


def ours(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The open issues this script wrote: the marker, written by the bot, no pull request. Oldest first."""
    mine = [
        i for i in issues
        if "pull_request" not in i and MARKER in (i.get("body") or "") and (i.get("user") or {}).get("login") == BOT
    ]
    return sorted(mine, key=lambda i: i["number"])


def act(night: Night, gh: Issues, run_url: str) -> str:
    """Do what the night asks of the issue. Returns one line that says what was done."""
    found = ours(gh.open_issues())
    if night.green:
        for issue in found:
            gh.comment(issue["number"], f"[A green night]({run_url}): every browser test passed. Closing.")
            gh.close(issue["number"])
        return f"green: closed {len(found)} issue(s)" if found else "green: nothing to do"
    if not found:
        number = gh.create(TITLE, render(night, run_url, None))
        return f"{'red' if night.red else 'broken'}: opened #{number}"
    issue = found[0]
    body = issue.get("body") or ""
    gh.update(issue["number"], render(night, run_url, body))
    said = "updated"
    if night.red:
        note = change_comment(keys_in(body), known_keys(night, body), run_url)
        if note:
            gh.comment(issue["number"], note)
            said += " and commented"
    return f"{'red' if night.red else 'broken'}: {said} #{issue['number']}"


# --- the command ------------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None, gh: Issues | None = None) -> int:
    ap = argparse.ArgumentParser(description="Open, update or close the issue about the night's browser tests.")
    ap.add_argument("--repo", required=True, help="owner/name")
    ap.add_argument("--run-url", required=True, help="the link to this workflow run")
    ap.add_argument("--reports", required=True, type=Path, help="the folder with the e2e-night-<part>.json files (any depth)")
    ap.add_argument("--expect", action="append", default=[], metavar="PART", help="a part that must have reported, e.g. mobile-1 (repeat)")
    ap.add_argument("--dry-run", action="store_true", help="print what would be written; write nothing")
    args = ap.parse_args(argv)
    if not args.expect:
        print("error: no --expect part given\nnext: pass every part of the matrix, e.g. --expect mobile-1", file=sys.stderr)
        return 2
    night = judge(args.reports, args.expect)
    client: Issues = gh or GitHub(args.repo)
    if args.dry_run:
        client = DryRun(client)
    try:
        print(act(night, client, args.run_url))
    except GitHubError as exc:
        print(f"error: {exc}\nnext: re-run the job, or check that the token may write issues", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
