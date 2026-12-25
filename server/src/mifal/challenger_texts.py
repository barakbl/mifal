"""The three plain texts of every Challenger card (#1281, docs/challenger.md "Plain texts"): In short, What you get, The risk.

Code only, no model. A card of a rule gets its texts from its kind, the numbers it stored (`measure_json`, the evidence) and the
numbers in its stored claim, so a card made before this existed has them too. A card of a look has the look's own three fields
(`plain_json`); a card of an older look shows its `claim` and `ugly` shortened to whole sentences as In short and The risk, and has
no What you get: its `trade` is a cost and the drawer shows it as What it costs (#1288). A text is for a reader who does not
know mifal's code: no paths, ids or step names, and a note is named by its title."""

from __future__ import annotations

import json
import re
from typing import Any, Callable

PLAIN_MAX = 240  # a look's field longer than this is replaced by its fallback (claim, trade, ugly): the card is never dropped
FIELDS = ("summary", "gain", "risk")
FEW = 5  # fewer cases than this is named as weak evidence
TITLE_CUT = 50

#: words and shapes a text for the owner must not contain (the test checks every built rule against it)
FORBIDDEN = re.compile(r"prompt|fix round|heads|baseline|\.md\b|\.mifal|\.yaml|\b\d+/\d+\b|(?:^|[\s(])[\w.-]+/[\w.-]+/|repos/", re.I)

_NOTE_KINDS = {"B1", "B3", "B4", "B5", "B7", "B8", "B10"}
_NUM = re.compile(r"(\d+)")


def _first_int(pattern: str, text: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


def humanize(note_id: str) -> str:
    """The title of a note from its id when the index has none: `repos/o/r/gotchas/merging-main-x` -> `Merging main x`."""
    slug = note_id.rsplit("/", 1)[-1].removesuffix(".md").replace("-", " ").replace("_", " ").strip()
    return (slug[:1].upper() + slug[1:]) if slug else "this note"


def note_title(titles: dict[str, str], note_id: str) -> str:
    """The title of a note, cut short; never a path or a file name."""
    title = " ".join((titles.get(note_id) or humanize(note_id)).split())
    return title if len(title) <= TITLE_CUT else title[: TITLE_CUT - 1].rstrip() + "…"


def _cases(evidence: list[dict[str, Any]]) -> int:
    """How many cases the evidence names: its runs, or else its steps and findings."""
    for kinds in (("run",), ("step", "finding")):
        n = sum(1 for e in evidence if e.get("type") in kinds)
        if n:
            return n
    return 0


def _sure(n: int | None) -> str:
    """How sure the card is, as one sentence (empty when the count is not known)."""
    if not n:
        return ""
    if n < FEW:
        return f"This is based on only {n} case{'s' if n != 1 else ''}, so it may be chance."
    return f"This was seen {n} times."


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _pct(measure: dict[str, Any], claim: str) -> str:
    share = measure.get("share")
    if isinstance(share, (int, float)) and 0 < share <= 1:
        return f"{share:.0%}"
    m = re.search(r"(\d+)%", claim)
    return f"{m.group(1)}%" if m else ""


class _Card:
    """What a template reads from a card."""

    def __init__(self, row: Any, titles: dict[str, str]) -> None:
        self.kind: str = row.kind
        self.claim: str = row.claim or ""
        self.subject: str = row.subject or ""
        self.proposal_kind: str = row.proposal_kind
        try:
            self.evidence: list[dict[str, Any]] = json.loads(row.evidence_json or "[]")
        except ValueError:
            self.evidence = []
        try:
            m = json.loads(getattr(row, "measure_json", "{}") or "{}")
            self.measure: dict[str, Any] = m if isinstance(m, dict) else {}
        except ValueError:
            self.measure = {}
        note = row.action_note or (row.subject if row.kind in _NOTE_KINDS and not row.subject.startswith(("pair:", "brain")) else "")
        if not note:
            note = next((e.get("ref", "") for e in self.evidence if e.get("type") == "note"), "")
        self.note = note_title(titles, note) if note else "this note"
        a, _, b = self.subject.removeprefix("pair:").partition("|")
        self.pair = (note_title(titles, a), note_title(titles, b))  # B7: the two notes
        self.cases = _cases(self.evidence)
        self.undo = " You can undo it." if row.proposal_kind == "own_action" else ""


Texts = tuple[str, str, str]


def _b1(c: _Card) -> Texts:
    if "without approval" in c.claim:
        return (f'The note "{c.note}" was added without your approval. Check that it is true.',
                "Agents only get notes that are true.", _join("A true note may be dropped by mistake.", _sure(c.cases)))
    return (f'Agents keep learning the note "{c.note}" again, so its cause is still there. Fix the cause, and the note can go.',
            "Agents stop meeting the same problem again and again.",
            _join("The fix may take real work.", _sure(c.cases) or "Nothing is built until you start the ticket."))


def _b3(c: _Card) -> Texts:
    n = _first_int(r"of (\d+) fix rounds", c.claim) or c.cases
    risk = (_sure(n) if n and n < FEW else
            f"The numbers rest on {n} tries, and the note may help in a way they do not show." if n else
            "The note may help in a way the numbers do not show.")
    return (f'The note "{c.note}" doesn\'t seem to help. Rewrite it, or remove it if it\'s no longer needed.',
            "Agents get a clearer warning, or one text less to read.", risk + c.undo)


def _b4(c: _Card) -> Texts:
    n = _first_int(r"happened (\d+) times", c.claim) or c.cases
    return (f'The note "{c.note}" warns about a failure that still happened when agents had it. Rewrite it so the warning is true, or remove it.',
            "Agents get a warning that is true, or one text less to read.",
            (_sure(n) if n and n < FEW else "The failure may have another cause.") + c.undo)


def _b8(c: _Card) -> Texts:
    n = _first_int(r"happened (\d+) times", c.claim) or c.cases
    return (f'The note "{c.note}" fits a failure that happened, but agents did not get it. Rewrite it so it reaches them.',
            "The warning arrives when it is needed, so the failure happens less.",
            (_sure(n) if n and n < FEW else "A wider note may also reach agents who do not need it.") + c.undo)


def _b5(c: _Card) -> Texts:
    pct = _pct(c.measure, c.claim)
    where = f"{pct} of agent steps" if pct else "almost every agent step"
    return (f'The note "{c.note}" reaches {where}, so it is no longer a targeted warning. Narrow it to where it helps.',
            "Agents read less that does not apply to them, and the real warnings stand out.",
            "A narrower note may miss a step that needed it." + c.undo)


def _b7(c: _Card) -> Texts:
    first, second = c.pair
    return (f'The notes "{first}" and "{second}" say almost the same thing. Rewrite the shorter one so it adds only what the other lacks.',
            "Agents read one text less, and the two cannot disagree.",
            "The shorter note may hold a detail the other lacks." + c.undo)


def _b10(c: _Card) -> Texts:
    return ("Agents read a lot of notes at every step, and few say why they are there. Make that lighter, so only useful notes arrive.",
            "Agents read less, so runs cost less and the useful notes stand out.",
            "Cutting too much could drop a note that was needed. Nothing is built until you start the ticket.")


def _r1(c: _Card) -> Texts:
    return ("A run passed, but a lot of its cost was work done again. Check whether the extra rounds were needed.",
            "If they were not, tickets like it cost less.",
            _join("The extra rounds may have been worth it for a hard ticket.", _sure(c.cases)))


def _r3(c: _Card) -> Texts:
    return ("A reviewer raised serious findings and none was confirmed. Tune it so it raises fewer false alarms.",
            "Fewer false alarms, so fewer needless rounds of fixes.",
            _join("The reviewer may have been right and the Coder argued its way out.", _sure(c.cases)))


def _r4(c: _Card) -> Texts:
    return ("A reviewer raised the same serious finding again after the Coder fixed it. Find out why the fix was partial.",
            "Fixes that hold, and fewer repeated rounds.",
            _join("The fix may have been complete, and the reviewer only repeated itself.", _sure(c.cases)))


def _r5(c: _Card) -> Texts:
    split = re.search(r"(\d+) blocking, (\d+) should-fix", c.claim)
    what = (f"{split.group(1)} of them blocking and {split.group(2)} should-fix. " if split else "")
    return ("A pull request was delivered with serious review findings still open. " + what + "Close the findings that are still open.",
            "Serious problems get fixed before the work is delivered.",
            _join("You may have chosen to leave one, and mifal delivers with should-fix findings when the review rounds are used up.", _sure(c.cases)))


def _r6(c: _Card) -> Texts:
    again = ", and it has failed this way before" if "failure text before: yes" in c.claim else ""
    return (f"A run failed{again}. Fix the cause, so the ticket's next run does not fail the same way.",
            "The same failure stops costing runs.",
            _join("The first cause is read from the run's records, and the real one may be earlier.", _sure(c.cases)))


def _r7(c: _Card) -> Texts:
    n = _first_int(r"ended (\d+) runs", c.claim) or c.cases
    return ("A run limit ended several runs. Raise it, or split the tickets that reach it.",
            "Runs get to the end instead of stopping at the limit.",
            _join("The tickets may be too big, and a higher limit lets a run spend more.", _sure(n)))


def _r10(c: _Card) -> Texts:
    return ("A ticket needed three runs or more. Find out why it keeps coming back.",
            "Fewer reruns of the same ticket, so it costs less.",
            "Some tickets are rightly sent back, and a rerun you asked for is not a fault.")


def _r11(c: _Card) -> Texts:
    if "never failed" in c.claim:
        return ("A check ran many times and never failed. It may check nothing, or it may be what keeps the others honest.",
                "One less step to wait for, if it checks nothing.",
                "Taking out a check that never fails may remove the last guard against a rare mistake.")
    return ("A check failed several times because of a flaky test or the environment, not the code. Make it steadier.",
            "A check that fails only when something is wrong.",
            _join("A fix to the check may hide a real failure.", _sure(_first_int(r"failed (\d+) times", c.claim) or c.cases)))


def _r12(c: _Card) -> Texts:
    return ("A run was cancelled. Check whether that was a choice or a problem.",
            "You know whether runs are lost for no reason.",
            "A cancelled run may be a ticket that was closed or replaced, which is no fault.")


def _s1(c: _Card) -> Texts:
    n = _first_int(r"in (\d+) runs", c.claim) or c.cases
    return ("A reviewer was in many runs and never blocked one. Run it only for the files it is about, or take it out.",
            "Runs cost less and finish sooner.",
            _join("It may be the last guard against a rare, costly mistake.", _sure(n)))


def _s2(c: _Card) -> Texts:
    n = _first_int(r"raised (\d+) serious", c.claim) or c.cases
    return ("A reviewer's serious findings were often not confirmed. Tighten it, narrow it, or take it out.",
            "Fewer false alarms, so fewer needless rounds of fixes.",
            _join("Narrowing it may miss real findings that no other reviewer raises.", _sure(n)))


def _s8(c: _Card) -> Texts:
    n = _first_int(r"ended (\d+) runs", c.claim) or c.cases
    return ("A limit on runs is hit often. Raise it, or split the tickets that reach it.",
            "Fewer runs stop at the limit.",
            _join("A higher limit lets a run spend more money.", _sure(n)))


def _s9(c: _Card) -> Texts:
    n = _first_int(r"failed (\d+) times", c.claim) or c.cases
    return ("One kind of the manager's actions often fails. Set it to ask first, or turn it off.",
            "Fewer failed actions, and no problem left worse than it was.",
            _join("The manager will ask more or do less alone, so some problems wait for you.", _sure(n)))


_AGREE = "Agreeing only records your answer."


def _owner(summary: str, gain: str) -> Callable[[_Card], Texts]:
    def make(c: _Card) -> Texts:
        n = _first_int(r"^(\d+)", c.claim) or c.cases
        return (summary, gain, _join(_sure(n) or "It is a pattern, not a proof.", _AGREE))
    return make


_TEMPLATES: dict[str, Callable[[_Card], Texts]] = {
    "B1": _b1, "B3": _b3, "B4": _b4, "B5": _b5, "B7": _b7, "B8": _b8, "B10": _b10,
    "R1": _r1, "R3": _r3, "R4": _r4, "R5": _r5, "R6": _r6, "R7": _r7, "R10": _r10, "R11": _r11, "R12": _r12,
    "S1": _s1, "S2": _s2, "S8": _s8, "S9": _s9,
    "O1": _owner("Planner questions you skipped often come back later as findings or a second plan. Answering them first may save a round.",
                 "Fewer surprises later, and fewer repeated rounds."),
    "O2": _owner("Tickets without acceptance criteria often needed more than one review round. Add criteria before a ticket starts.",
                 "Fewer review rounds, so tickets finish sooner."),
    "O3": _owner("Notes you approved were retired soon after. Look more closely before you approve a note.",
                 "Fewer notes that have to be taken back."),
    "O4": _owner("Retries you started often failed the same way again. Fix the cause before you retry.",
                 "Fewer retries that cost money and change nothing."),
    "O5": _owner("Manager suggestions you agreed to failed, or ones you dismissed left the problem. Check which suggestions you trust.",
                 "Better answers to the manager, and fewer failed actions."),
    "O6": _owner("The priority or size you give at triage often does not match how the ticket went. Check how you judge it.",
                 "Tickets that are sized and ordered the way they turn out."),
    "O7": _owner("Many runs hit one of the run limits. Check whether that limit is set too low.",
                 "Fewer runs that stop at a limit."),
}


def built_kinds() -> list[str]:
    return sorted(_TEMPLATES)


def _kind_of(row: Any) -> str:
    return (row.kind or "").split(":")[0]


def is_rule_card(row: Any) -> bool:
    """A card whose texts code writes: made by a rule or the owner patterns, or an older card of a built rule kind."""
    return row.source in ("rule", "owner") or (row.source == "" and _kind_of(row) in _TEMPLATES and row.target != "")


def names_a_note(row: Any) -> bool:
    return bool(row.action_note) or _kind_of(row) in _NOTE_KINDS


def _clip(text: str) -> str:
    return " ".join(text.split())


def _ok(text: Any) -> bool:
    return isinstance(text, str) and bool(text.strip()) and len(text.strip()) <= PLAIN_MAX


def stored_of(row: Any) -> dict[str, str]:
    try:
        data = json.loads(getattr(row, "plain_json", "{}") or "{}")
    except ValueError:
        return {}
    return {k: _clip(data[k]) for k in FIELDS if isinstance(data, dict) and _ok(data.get(k))}


SHORT_MAX = 220  # a stand-in text (claim, ugly) is cut to whole sentences within this
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'“‘(\[]?[A-Z0-9])")
_ABBREV = re.compile(r"(?:\b(?:e\.g|i\.e|vs|etc|approx|cf|no|mr|mrs|dr)\.)$", re.I)


def _sentences(text: str) -> list[str]:
    """Split at `. ` / `! ` / `? ` followed by a capital or a digit; a dot inside a token (`board.py`, `$1.5`) or after an
    abbreviation (`e.g.`) does not end a sentence."""
    out: list[str] = []
    start = 0
    for m in _SENTENCE_END.finditer(text):
        head = text[start:m.start()]
        if _ABBREV.search(head):
            continue
        out.append(head)
        start = m.end()
    out.append(text[start:])
    return [x for x in out if x]


def shorten(text: str, limit: int = SHORT_MAX) -> str:
    """The first sentence, and the second when both fit in `limit`; one sentence that is longer is cut at a word with `…`."""
    text = _clip(text)
    if len(text) <= limit:
        return text
    sentences = _sentences(text)
    first = sentences[0]
    if len(first) > limit:
        room = first[: limit - 1]
        if not first[limit - 1].isspace():
            cut = room.rfind(" ")
            room = room[:cut] if cut > 0 else room
        return room.rstrip(" ,;:-") + "…"
    if len(sentences) > 1 and len(first) + 1 + len(sentences[1]) <= limit:
        return f"{first} {sentences[1]}"
    return first


def from_look(row: Any) -> dict[str, str]:
    """A look card: the look's own fields. A missing or too long In short / The risk stands in as the claim / the ugly line,
    shortened. What you get is the look's own text or empty: `trade` is a cost, shown as What it costs (#1288)."""
    own = stored_of(row)
    fallback = {"summary": _clip(row.claim or row.title or ""), "risk": _clip(row.ugly or "")}
    default = {
        "summary": "The look did not say what it found.",
        "risk": "The look did not say how it may be wrong. Read the evidence before you decide.",
    }
    out = {k: own.get(k) or shorten(fallback[k]) or default[k] for k in ("summary", "risk")}
    return {"summary": out["summary"], "gain": own.get("gain", ""), "risk": out["risk"]}


_TITLES = {  # the wording of the creators in runtime/challenger_brain.py, with the note named by its title
    "B3": 'Does the note "{t}" change anything?',
    "B4": 'Does the note "{t}" mislead?',
    "B5": 'Should the note "{t}" go everywhere?',
    "B8": 'Why does the note "{t}" not arrive?',
}


def shown_title(row: Any, titles: dict[str, str] | None) -> str:
    """The title of a card as shown (#1288): a brain card names its note by the note's title, not its file name. A note that
    is not in the index keeps the stored title. Nothing that finds a card reads this: `pattern_key` is kind and subject."""
    pattern = _TITLES.get(_kind_of(row))
    title = (titles or {}).get(row.subject or "")
    if pattern is None or not title:
        return row.title
    t = " ".join(title.split())
    t = t if len(t) <= TITLE_CUT else t[: TITLE_CUT - 1].rstrip() + "…"
    return pattern.format(t=t)


def note_titles(vault: Any, repo: str | None) -> dict[str, str]:
    """`{note id: title}` of a repo's notes; `{}` when the index cannot be read (the stored title then shows)."""
    if vault is None:
        return {}
    from . import brain_index

    try:
        return {n.id: n.title for n in brain_index.list_notes(vault, repo) if n.title}
    except Exception:  # noqa: BLE001 - the texts do not depend on the index
        return {}


def plain_of(row: Any, titles: dict[str, str] | None = None) -> dict[str, str]:
    """`{summary, gain, risk}` of one card, always filled."""
    titles = titles or {}
    if not is_rule_card(row):
        return from_look(row)
    make = _TEMPLATES.get(_kind_of(row))
    if make is None:
        return from_look(row)
    summary, gain, risk = make(_Card(row, titles))
    return {"summary": _clip(summary), "gain": _clip(gain), "risk": _clip(risk)}
