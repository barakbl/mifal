"""The per-part check script (#797): one generated script that runs a lint or typecheck command for every part of the
repo, in its folder, skips the parts the diff does not touch and reports per part (docs/repo-knowledge.md §3).

The script is bash around an embedded python3 runner (the plain template already needs python3 to emit its JSON). Its
second line carries a checksum of its own text, so mifal can tell a script it generated (and may regenerate) from one a
person edited (kept; the new text is offered as an Inbox item)."""

from __future__ import annotations

import hashlib
import json
import re

from .schemas import PartCommand

CHECKSUM_PREFIX = "# mifal-checksum: "
_CHECKSUM_RE = re.compile(r"^# mifal-checksum: [0-9a-f]{64}\n", re.MULTILINE)

_RUNNER = r'''
import fnmatch, json, os, re, subprocess, sys

cfg = json.loads(os.environ["MIFAL_PARTS_TABLE"])
KIND, PASS, FAIL, PARTS = cfg["kind"], cfg["pass"], cfg["fail"], cfg["parts"]
CONFIG = cfg["config"]
probe = os.environ.get("MIFAL_COVERAGE_PROBE") == "1"
no_tool_ok = os.environ.get("MIFAL_NO_TOOL_IS_OK") == "1"  # extras: a missing tool is "not checked", never a failure
root = os.getcwd()
changed = None
listing = os.environ.get("MIFAL_CHANGED_FILES")
if listing and os.path.isfile(listing):
    with open(listing, encoding="utf-8", errors="replace") as fh:
        changed = [line.strip() for line in fh if line.strip()]
changed_set = set(changed or [])

FINDING = re.compile(r"^(?P<path>[^\s:()][^:()]*?\.[A-Za-z0-9]+):(?P<line>\d+)(?::\d+)?:?\s*(?P<msg>.*)$")
TSC = re.compile(r"^(?P<path>[^\s()][^()]*?)\((?P<line>\d+),\d+\):\s*(?P<msg>.*)$")


def matching_files(part):
    """The changed files this part is responsible for."""
    if changed is None:
        return None
    d, out = part["part"], []
    for f in changed:
        if d != "." and not f.startswith(d + "/"):
            continue
        if any(f.startswith(e + "/") for e in part["exclude"]):
            continue
        if part["loose"] and os.path.dirname(f) != d:
            continue
        base = os.path.basename(f)
        if not part["exts"] or f.endswith(tuple(part["exts"])) or any(fnmatch.fnmatch(base, c) for c in CONFIG):
            out.append(f)
    return out


def is_doc(path):
    """A text or doc file; images and config are not documents (docs only means every changed file is one)."""
    base = os.path.basename(path)
    if any(fnmatch.fnmatch(base, c) for c in CONFIG + cfg["not_docs"]):
        return False
    return base.lower().endswith(tuple(cfg["doc_exts"])) or base.split(".")[0].upper() in cfg["doc_stems"]


def resolve(path, rundir):
    path = path.strip()
    if os.path.isabs(path):
        return os.path.relpath(path, root)
    cand = os.path.normpath(os.path.join(rundir, path))
    return cand if os.path.exists(os.path.join(root, cand)) else os.path.normpath(path)


def findings_of(output, rundir):
    out = []
    for line in output.splitlines():
        m = FINDING.match(line) or TSC.match(line)
        if m:
            out.append({"file": resolve(m.group("path"), rundir), "line": int(m.group("line")), "msg": m.group("msg").strip()})
    return out


results, tails, commands, shown = [], [], [], []
env_fail = False
fails = []
unavailable = []
for part in PARTS:
    label = part["part"] if part["part"] != "." else "root"
    files = matching_files(part)
    row = {"part": part["part"], "language": part["language"], "source": part["source"], "command": part["command"],
           "status": "pass", "findings": 0, "files": len(files) if files is not None else 0}
    rundir = part["run_dir"]
    if (files is not None and not files) or not os.path.isdir(os.path.join(root, rundir)):  # no change, or the folder is gone
        row["status"] = "skipped"
        results.append(row)
        continue
    commands.append(part["command"])
    try:
        proc = subprocess.run(["bash", "-c", part["command"]], cwd=os.path.join(root, rundir), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, check=False)
        code, output = proc.returncode, proc.stdout.decode("utf-8", "replace")
    except OSError as exc:
        code, output = 127, str(exc)
    tails.append("$ (" + label + ") " + part["command"] + "\n" + output[-3000:])
    if code == 127 and no_tool_ok:
        row["status"] = "unavailable"
        unavailable.append(part["language"] + " (" + label + ")")
    elif code == 127:
        env_fail = True
        row["status"] = "fail"
        fails.append(label + ": command not found (is the tool installed?)")
    elif part["source"] == "baseline":
        found = findings_of(output, rundir)
        if KIND == "typecheck" and code == 0:
            found = []  # a compiler's warnings do not fail the typecheck: its exit code decides
        scoped = part["scope"] and changed is not None
        mine = [f for f in found if not scoped or f["file"] in changed_set]
        row["findings"] = len(found) if probe else len(found) - len(mine)
        if code != 0 and not found:
            # The tool could not run (offline uvx, invalid config): never record that as verified, not even when probing.
            row["status"] = "fail"
            fails.append(label + " (exit code " + str(code) + ")")
        elif probe:
            pass
        elif mine:
            row["status"] = "fail"
            row["new"] = len(mine)
            shown += mine
    elif code != 0:
        row["status"] = "fail"
        fails.append(label + " (exit code " + str(code) + ")")
    results.append(row)

ran = [r for r in results if r["status"] not in ("skipped", "unavailable")]
not_counted = sum(r["findings"] for r in results)
where = "already on main" if probe else "in files the diff did not change"
tail = " · %d finding%s %s, not counted" % (not_counted, "" if not_counted == 1 else "s", where) if not_counted else ""
skipped_names = []
for r in results:
    nm = r["part"] if r["part"] != "." else "root"
    if r["status"] == "skipped" and nm not in skipped_names and not any(
            x["part"] == r["part"] and x["status"] != "skipped" for x in results):
        skipped_names.append(nm)

if not ran:
    docs = changed is None or all(is_doc(f) for f in changed)
    status = "pass"
    summary = "skipped: no code changed (docs only)" if docs else "skipped: no part's files changed"
elif env_fail or any(r["status"] == "fail" for r in results):
    status = "fail"
    bits = ["%s:%d %s" % (f["file"], f["line"], f["msg"]) for f in shown[:3]]
    if len(shown) > 3:
        bits.append("+%d more" % (len(shown) - 3))
    bits += fails
    summary = FAIL + ": " + "; ".join(bits) + tail
else:
    status = "pass"
    segs, groups = [], {}
    for r in ran:
        name = r["part"] if r["part"] != "." else "root"
        if r["source"] == "baseline":
            groups.setdefault(r["language"], []).append(r)
        else:
            segs.append(name + ": clean")
    for lang, rs in groups.items():
        n = sum(r["files"] for r in rs)
        names = ", ".join(r["part"] if r["part"] != "." else "root" for r in rs)
        segs.append("%s (%s): %s" % (lang, names, ("%d file%s clean" % (n, "" if n == 1 else "s")) if n else "clean"))
    summary = " · ".join(segs) + tail
    if skipped_names:
        summary += " · skipped: " + ", ".join(skipped_names) + " (no changes)"
if status == "fail" and skipped_names:
    summary += " · skipped: " + ", ".join(skipped_names) + " (no changes)"
if unavailable:
    summary = (summary + " · " if ran else "") + "not checked: " + ", ".join(unavailable) + ": command not found (is the tool installed?)"

result = {
    "status": status,
    "summary": summary,
    "details": {
        "command": "; ".join(commands) or "(nothing ran)",
        "output_tail": "\n".join(tails)[-4000:],
        "parts": results,
        "skipped": not ran,
        "unavailable": unavailable,
        "findings": shown[:50],
        "findings_not_counted": not_counted,
    },
}
if env_fail:
    result["category"] = "environment"
print(json.dumps(result))
'''

_TEMPLATE = """\
#!/usr/bin/env bash
# mifal check ({kind}, per part): generated by the explorer for {repo}.
@@CHECKSUM@@
# Prints a JSON result on stdout: {{"status": "pass"|"fail", "summary": "...", "details": {{...}}}}
# Runs one command per part of the repo, in its folder; a part the diff does not touch is skipped (MIFAL_CHANGED_FILES).
# A baseline command (no linter of the repo's own) fails only on findings in files the diff changed.
# Environment: {env} replaces all of it with one command; MIFAL_COVERAGE_PROBE=1 only counts the findings.

set -u

override="${{{env}:-}}"
if [ -n "$override" ]; then
  output="$(bash -c "$override" 2>&1)"
  code=$?
  tmp="$(mktemp)"
  printf '%s' "$output" | tail -c 20000 > "$tmp"
  python3 - "$code" "$override" "$tmp" <<'PY'
import json, sys
code, command, path = int(sys.argv[1]), sys.argv[2], sys.argv[3]
with open(path, "rb") as f:
    output = f.read().decode("utf-8", "replace")
result = {{"status": "pass" if code == 0 else "fail", "summary": {pass_summary} if code == 0 else
          ("Command not found (is the tool installed?)" if code == 127 else "{fail_summary} (exit code %d)" % code),
          "details": {{"command": command, "output_tail": output[-4000:]}}}}
if code == 127:
    result["category"] = "environment"
print(json.dumps(result))
PY
  rm -f "$tmp"
  exit 0
fi

MIFAL_PARTS_TABLE="$(cat <<'JSON'
{table}
JSON
)"
export MIFAL_PARTS_TABLE
python3 - <<'PY'
{runner}
PY
exit 0
"""


def _checksum(text: str) -> str:
    return hashlib.sha256(_CHECKSUM_RE.sub("", text).encode("utf-8")).hexdigest()


def is_generated(text: str) -> bool:
    """The text is a per-part script exactly as mifal wrote it (its checksum line matches the rest)."""
    m = _CHECKSUM_RE.search(text)
    return bool(m) and m.group(0)[len(CHECKSUM_PREFIX):].strip() == _checksum(text)


_TABLE_RE = re.compile(r"MIFAL_PARTS_TABLE=\"\$\(cat <<'JSON'\n(.*?)\nJSON\n\)\"", re.DOTALL)


def script_covers(text: str) -> set[tuple[str, str]] | None:
    """The (part, language) pairs the per-part script `text` runs a command for, read from the table embedded in it (an edited
    script covers what its own table says, not what the profile lists). None when the text has no readable table."""
    m = _TABLE_RE.search(text)
    if m is None:
        return None
    try:
        parts = json.loads(m.group(1)).get("parts")
    except (ValueError, AttributeError):
        return None
    if not isinstance(parts, list):
        return None
    return {(str(p.get("part")), str(p.get("language"))) for p in parts
            if isinstance(p, dict) and p.get("source") != "none" and str(p.get("command") or "").strip()}


def parts_check_script(
    kind: str, repo: str, rows: list[PartCommand], *, env: str, pass_summary: str, fail_summary: str, shlex_quote,
) -> str:
    from .parts import CONFIG_NAMES, run_dir
    from .part_checks import _DOC_STEMS, _NOT_DOCS, DOC_EXTS

    dirs = sorted({r.part for r in rows if r.part != "."})
    table = {
        "kind": kind, "pass": pass_summary, "fail": fail_summary, "config": list(CONFIG_NAMES),
        "doc_exts": list(DOC_EXTS), "doc_stems": sorted(_DOC_STEMS), "not_docs": list(_NOT_DOCS),
        "parts": [
            {
                "part": r.part, "language": r.language, "source": r.source, "command": r.command.strip(),
                "run_dir": run_dir(r), "exts": r.exts, "loose": r.loose, "scope": kind == "lint",
                "exclude": [d for d in dirs] if r.part == "." else [],
            }
            for r in rows
        ],
    }
    text = _TEMPLATE.format(
        kind=kind, repo=repo.replace("\n", " "), env=env, pass_summary=shlex_quote(pass_summary),
        fail_summary=fail_summary, table=json.dumps(table, indent=1, sort_keys=True), runner=_RUNNER.strip("\n"),
    )
    return text.replace("@@CHECKSUM@@", CHECKSUM_PREFIX + "0" * 64).replace(
        CHECKSUM_PREFIX + "0" * 64, CHECKSUM_PREFIX + _checksum(text.replace("@@CHECKSUM@@\n", "")), 1,
    )
