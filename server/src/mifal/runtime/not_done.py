"""Did the run do nothing? The gate before delivery (#710). Pure: no I/O.

A run that ends with "nothing to fix", a handoff full of deviations, or only tests for a bug ticket must not go to
Merge on the reviewers' word alone (a "Closes #N" PR would close the ticket as done). `detect` lists the reasons;
an empty list means deliver as before.
"""

from __future__ import annotations

import re
from typing import Iterable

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


def not_applicable_criteria(*texts: str) -> str | None:
    """The first sentence that says an acceptance criterion does not apply or is not met, trimmed."""
    for text in texts:
        for s in _sentences(text):
            if re.search(r"criteri|acceptance", s, re.I) and _NOT_APPLICABLE.search(s):
                return s.strip(" -*>|#`")[:240]
    return None


def detect(
    *, title: str, labels: Iterable[str], plan_md: str, coder_output: str, handoff: Handoff | None,
    pr_body: str, files: list[str] | None,
) -> list[str]:
    """The reasons the run looks unfinished (empty = it is not). `files` None = the diff is unknown."""
    reasons: list[str] = []
    if handoff is not None:  # 1: the Coder said it deviated, or is unsure
        reasons += [f"The Coder's handoff lists a deviation: {d.strip()[:240]}" for d in handoff.deviations if d.strip()]
        reasons += [f"The Coder's handoff lists a doubt: {u.strip()[:240]}" for u in handoff.unsure if u.strip()]
    said = not_applicable_criteria(coder_output, strip_plan(pr_body))  # 2
    if said:
        reasons.append(f"A criterion does not apply or is not met: \"{said}\"")
    tests_only = files is not None and all(is_test_or_doc(f) for f in files)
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


_WORDS = {
    "merge": ("merge", "merged", "anyway", "ship", "approve", "approved", "lgtm"),
    "wontfix": ("wontfix", "close", "closed", "reject"),
    "backlog": ("backlog", "later", "return"),
    "planner": ("planner", "plan", "replan", "plans"),
    "coder": ("coder", "code", "retry", "again"),
}


def not_done_choice(answer: str, note: str = "") -> str:
    """Map a reply to the "not done" review to one of `NOT_DONE_CHOICES`: the first choice word in the answer (or the
    note) decides. Anything else means `coder`: the text goes to the Coder as a note, and the gate asks again."""
    text = (answer.strip() or note.strip()).lower().replace("won't", "wontfix").replace("won’t", "wontfix")
    text = text.replace("send back", "sendback")
    for word in re.findall(r"[a-z]+", text):
        for choice, words in _WORDS.items():
            if word in words:
                return choice
    return "coder"
