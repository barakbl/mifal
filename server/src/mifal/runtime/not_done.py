"""Did the run do nothing? The gate before delivery (#710). Pure: no I/O.

A run that ends with "nothing to fix", a deviation that leaves part of the ask undone, or only tests for a bug ticket must not go to
Merge on the reviewers' word alone (a "Closes #N" PR would close the ticket as done). `detect` lists the reasons;
an empty list means deliver as before.
"""

from __future__ import annotations

import re
from typing import Iterable

from .. import flaky
from ..schemas import AcceptedFinding
from ..schemas.stubs import Handoff

#: how the person's reply maps to what the run does next
NOT_DONE_CHOICES = ("merge", "coder", "planner", "wontfix", "backlog")

_FIX_TICKET = re.compile(r"\b(fix|fixes|fixed|bug|bugs|broken|regression|regressions)\b", re.I)
_NOT_APPLICABLE = re.compile(
    r"not\s+applicable|\bn/a\b|(?:does|do|did)(?:n['’]t|\s+not)\s+apply|\bnot\s+(?:been\s+)?met\b|(?:is|are)n['’]t\s+met\b",
    re.I,
)
_NOTHING_TO_FIX = re.compile(
    r"nothing\s+(?:to\s+(?:fix|change)|is\s+broken)|no\s+(?:fix|change)\s+(?:is\s+)?(?:needed|required|necessary)"
    r"|not\s+reproducible|can(?:no|')?t\s+(?:be\s+)?reproduce|already\s+works|works\s+as\s+(?:expected|intended)",
    re.I,
)
_TEST_DIRS = ("tests/", "test/", "__tests__/", "e2e/", "docs/", "doc/")
_TEST_NAME = re.compile(r"(?:^|/)(?:test_[^/]*|[^/]*_test\.[^/]*|[^/]*\.(?:test|spec)\.[^/]*|conftest\.py)$")
_DOC_NAME = re.compile(r"(?:^|/)(?:README|CHANGELOG|CONTRIBUTING|HISTORY|LICENSE|NOTICE)[^/]*$", re.I)
_PLAN_SECTION = re.compile(r"^## Plan\s*$.*?(?=^## |\Z)", re.M | re.S)


def is_test_or_doc(path: str) -> bool:
    """A file that is a test or documentation, never the product."""
    p = path.strip().lstrip("./")
    if not p:
        return False
    if _DOC_NAME.search(p):
        return True
    parts = "/" + p
    return any(f"/{d}" in parts for d in _TEST_DIRS) or _TEST_NAME.search(p) is not None


def strip_plan(pr_body: str) -> str:
    """The PR body without its `## Plan` section: the plan weighs the options, it does not report what was done."""
    return _PLAN_SECTION.sub("", pr_body or "")


def _sentences(text: str) -> Iterable[str]:
    for line in (text or "").splitlines():
        yield from re.split(r"(?<=[.!?;])\s+", line)


_CRITERION_NUMBER = re.compile(r"\b(?:criteri\w*|acceptance)\s+(?:no\.?\s*|number\s+|#\s*)?\d+", re.I)
_CRITERION_THE = re.compile(r"\b(?:the|this)\s+criterion\b", re.I)
_CRIT_ID = re.compile(r"\[([A-Za-z]{0,3}\d+)\]")


def _names_specific_criterion(sentence: str, issue_body: str) -> bool:
    """Does the sentence point at one criterion of this ticket: by number, by an item id the ticket has, by the exact
    checklist line, or as "the/this criterion"? "a criterion", "any criterion" and "the criteria" do not."""
    if _CRITERION_NUMBER.search(sentence) or _CRITERION_THE.search(sentence):
        return True
    ids = set(_CRIT_ID.findall(issue_body or ""))
    if any(i in ids for i in _CRIT_ID.findall(sentence)):
        return True
    return any(line in sentence for line in ticket_items(issue_body)[1])


def not_applicable_criteria(*texts: str, issue_body: str = "") -> str | None:
    """The first sentence that says a specific criterion of the ticket does not apply or is not met, trimmed."""
    for text in texts:
        for s in _sentences(text):
            if (
                re.search(r"criteri|acceptance", s, re.I)
                and _NOT_APPLICABLE.search(s)
                and _names_specific_criterion(s, issue_body)
            ):
                return s.strip(" -*>|#`")[:240]
    return None


def needs_diff(title: str, labels: Iterable[str], plan_md: str) -> bool:
    """Do rules 3 or 4 read the changed files? When not, the git calls to list them are skipped."""
    return _FIX_TICKET.search(" ".join([title or "", *labels])) is not None or _NOTHING_TO_FIX.search(plan_md or "") is not None


_ITEM_ID = re.compile(r"\[(\d+)\]")
_CHECKLIST = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s+(.+?)\s*$", re.M)
_MIN_ITEM_CHARS = 8

#: the headline of a park: signals 1-2 say part of the ask may be missing, signals 3-4 say nothing was fixed
MAYBE_MISSING = "Some of the ask may be missing"
NOTHING_FIXED = "It looks like nothing was fixed"


def ticket_items(body: str) -> tuple[set[str], list[str]]:
    """The ids (`[2429]`) and the checklist lines (`- [ ] text`) of the ticket's own lists."""
    ids = set(_ITEM_ID.findall(body or ""))
    lines = [m.group(1) for m in _CHECKLIST.finditer(body or "") if len(m.group(1)) >= _MIN_ITEM_CHARS]
    return ids, lines


def names_ticket_item(deviation: str, body: str) -> bool:
    """Does the deviation name an item of the ticket's lists: by id or by the exact checklist line, never fuzzy."""
    ids, lines = ticket_items(body)
    return any(i in ids for i in _ITEM_ID.findall(deviation)) or any(line in deviation for line in lines)


def nothing_fixed(reasons: Iterable[str]) -> bool:
    """Did signal 3 or 4 fire? Only those say that nothing was fixed."""
    return any(r.startswith(_NOTHING_FIXED_PREFIXES) for r in reasons)


_NOTHING_FIXED_PREFIXES = ("The ticket asks for a fix", "The plan had a")


def _accepted_hit(text: str, accepted: Iterable[AcceptedFinding]) -> bool:
    """#1351: does `text` (a deviation, a criterion, a sentence) speak of a point a person accepted: it names the
    accepted ticket item (id or text), or says what the accepted finding says."""
    from .finding_merge import item_of, similar

    for a in accepted:
        item = a.item or item_of(a.summary)[0]
        if item:
            if re.fullmatch(r"[A-Za-z]{0,3}\d+", item):
                if re.search(rf"(?<![\w]){re.escape(item)}(?![\w])", text):
                    return True
            elif item.lower() in text.lower():
                return True
        if similar(a.summary, text):
            return True
    return False


def detect(
    *, title: str, labels: Iterable[str], plan_md: str, coder_output: str, handoff: Handoff | None,
    pr_body: str, files: list[str] | None, issue_body: str = "",
    accepted: Iterable[AcceptedFinding] = (),
) -> list[str]:
    """The reasons the run looks unfinished (empty = it is not). `files` None = the diff is unknown. Doubts
    (`handoff.unsure`) never park; a test-only change of a flaky-test fix ticket is the fix, not "nothing fixed"; a deviation parks only when it names a criterion or an item of the ticket."""
    reasons: list[str] = []
    accepted = list(accepted)  # a point a person accepted is not asked about again (#1351)
    if handoff is not None:  # 1: a Coder deviation that touches the ask
        for d in handoff.deviations:
            crit_text = handoff.deviation_affects.get(d, "")
            if accepted and (_accepted_hit(d, accepted) or (crit_text.strip() and _accepted_hit(crit_text, accepted))):
                continue
            crit = handoff.deviation_affects.get(d, "").strip()
            if crit:
                reasons.append(f"The Coder's handoff lists a deviation that affects criterion {crit[:120]}: {d.strip()[:240]}")
            elif d.strip() and names_ticket_item(d, issue_body):
                reasons.append(f"The Coder's handoff lists a deviation that names an item of the ticket: {d.strip()[:240]}")
    said = not_applicable_criteria(coder_output, strip_plan(pr_body), issue_body=issue_body)  # 2
    if said and not (accepted and _accepted_hit(said, accepted)):
        reasons.append(f"A criterion does not apply or is not met: \"{said}\"")
    tests_only = files is not None and all(is_test_or_doc(f) for f in files)
    if tests_only and files and flaky.is_fix_ticket(title, issue_body):
        tests_only = False  # a flaky test is fixed in the test itself; only an empty diff is "nothing done"
    asks_fix = _FIX_TICKET.search(" ".join([title or "", *labels])) is not None
    if asks_fix and tests_only:  # 3
        reasons.append("The ticket asks for a fix, but the change only touches tests and docs")
    if _NOTHING_TO_FIX.search(plan_md or "") and (_NOTHING_TO_FIX.search(coder_output or "") or tests_only):  # 4
        reasons.append("The plan had a \"nothing to fix\" branch and the Coder took it")
    return reasons


def set_issue_link(body: str, number: int, closes: bool) -> str:
    """The PR body with its link line `Closes #N` / `Refs #N` set to the wanted one (added when there is none)."""
    want = f"{'Closes' if closes else 'Refs'} #{number}"
    pattern = re.compile(rf"^(?:Closes|Refs) #{number}\b", re.M)
    if pattern.search(body or ""):
        return pattern.sub(want, body, count=1)
    return f"{want}\n\n{body or ''}"


def not_done_choice(answer: str, note: str = "") -> str:
    """Map a reply to the "not done" review to one of `NOT_DONE_CHOICES`. Only an exact token counts (the form sends
    one); free text never picks a choice, it means `coder`: the text goes to the Coder as a note and the gate asks
    again. The note is not read: it only explains."""
    token = re.sub(r"[^a-z]", "", answer.strip().lower())
    return token if token in NOT_DONE_CHOICES else "coder"
