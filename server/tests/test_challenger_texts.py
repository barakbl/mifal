"""The three plain texts of a Challenger card (#1281): every built rule has all three, in plain words and short; a card made
before them has them too; a look's own fields are used, and a missing or too long one never drops the card."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness  # noqa: F401 - the look tests below use the shared harness helpers of test_challenger_look
from test_challenger_look import LATER, go, make, seed_run

from mifal import challenger_texts as ct
from mifal import challenges as ch
from mifal import features
from mifal.db import ChallengeRow
from mifal.home import Home, home_dir
from mifal.runtime import challenger_look as cl
from mifal.schemas import ChallengerLook

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
C = f"{R}/challenges"
NOTE = "repos/o/r/gotchas/merging-main-can-trip-the-states-guard-test"
TITLES = {NOTE: "Merging main can trip the states guard test", "repos/o/r/gotchas/second-note": "Second note"}

# one claim per built rule, as the rule writes it (the stored claim is what old cards have)
CLAIMS = {
    "B1": "The note was restated 4 times in 30 days: the cause is still there.",
    "B3": "The failure was fixed in 1 of 2 fix rounds that had the note; the rate without a warning is 52%.",
    "B4": "The failure the note warns about happened 3 times in 30 days while the note was in the prompt.",
    "B5": "The note was delivered in 80% of 40 steps in 14 days.",
    "B7": "The text of the two notes overlaps 70%.",
    "B8": "The note warns about a failure that happened 3 times in 30 days without the note in the prompt.",
    "B10": "A prompt carries 9000 bytes of brain on average (40 steps in 14 days); only 20% of the notes in it have a reason.",
    "R1": "Run 7/2 passed but was wasteful: 40% of the cost was doing work again.",
    "R3": "Every serious finding of a reviewer round in run 7/2 ended not confirmed.",
    "R4": "2 serious finding(s) of reviewer in run 7/2 were raised again after a fix round.",
    "R5": "Run 7/2 was delivered with 2 serious finding(s) of reviewer still open.",
    "R6": "Run 7/2 failed with limit:steps; first cause: step 03-coder; the same failure text before: yes.",
    "R7": "limit:steps ended 4 runs in 30 days, $12.00 spent.",
    "R10": "Ticket 7 is on its run 3.",
    "R11": "check ran 30 times in 30 days and never failed.",
    "R12": "Run 7/2 was cancelled by owner:me.",
    "S1": "reviewer was in 20 runs in 30 days and never blocked.",
    "S2": "reviewer raised 6 serious findings in 30 days: 2 no other reviewer raised, 80% not confirmed, no finding kept.",
    "S8": "limit:steps ended 4 runs in 30 days, $12.00 spent.",
    "S9": "the manager's retry action worked 1 times and failed 4 times in 30 days.",
    **{k: f"3 runs in 30 days had something about {k}." for k in ("O1", "O2", "O3", "O4", "O5", "O6", "O7")},
}
BUILT = sorted(CLAIMS)
SENTENCE_END = re.compile(r"[.!?][\"”]?(?:\s|$)")


def row(kind: str, claim: str | None = None, *, source: str = "rule", evidence: list[dict] | None = None, **kw) -> ChallengeRow:
    own = kind in ("B3", "B4", "B5", "B7", "B8")
    note_kind = kind.startswith("B")
    ev = evidence if evidence is not None else [
        *([{"type": "note", "ref": NOTE, "fact": "f"}] if note_kind else []),
        {"type": "run", "ref": "7/2", "fact": "f"}, {"type": "run", "ref": "8/1", "fact": "f"},
        {"type": "run", "ref": "9/1", "fact": "f"}, {"type": "run", "ref": "9/2", "fact": "f"}, {"type": "run", "ref": "9/3", "fact": "f"},
    ]
    fields = dict(
        id=1, target="owner" if kind[0] == "O" else "brain" if note_kind else "run", kind=kind,
        subject="pair:repos/o/r/gotchas/second-note|" + NOTE if kind == "B7" else NOTE if note_kind else "x", title="Why?",
        claim=claim if claim is not None else CLAIMS[kind], evidence_json=json.dumps(ev), state="your_call",
        proposal_kind="own_action" if own else "none", action="queue_rewrite" if own else "",
        action_note=NOTE if own else "", source="owner" if kind[0] == "O" else source, measure_json='{"share": 0.8}',
    )
    fields.update(kw)
    return ChallengeRow(**fields)


@pytest.mark.parametrize("kind", BUILT)
def test_every_built_rule_has_all_three_texts_in_plain_words(kind):
    plain = ct.plain_of(row(kind), TITLES)
    for key in ct.FIELDS:
        text = plain[key]
        assert text, (kind, key)
        assert len(text) <= 220, (kind, key, len(text))
        assert len(SENTENCE_END.findall(text)) <= 2, (kind, key, text)
        assert not ct.FORBIDDEN.search(text), (kind, key, text)
        assert not re.search(r"/|\.md|\.mifal|\d+/\d+", text), (kind, key, text)


# the rules that count cases; the others (B5, B7, B10: a measure; R10, R12: one run) say how they may be wrong instead
COUNTED = ["B1", "B3", "B4", "B8", "R1", "R3", "R4", "R5", "R6", "R7", "S1", "S2", "S8", "S9", "O1", "O2", "O3", "O4", "O5", "O6", "O7"]


@pytest.mark.parametrize("kind", COUNTED)
def test_a_card_with_two_cases_says_that_it_is_little_evidence(kind):
    two = [{"type": "note", "ref": NOTE, "fact": "f"}, {"type": "run", "ref": "7/2", "fact": "f"}, {"type": "run", "ref": "8/1", "fact": "f"}]
    claim = re.sub(r"\b\d+ (times|runs|serious|fix rounds)", r"2 \1", CLAIMS[kind])
    claim = re.sub(r"^\d+ ", "2 ", claim)
    text = ct.plain_of(row(kind, evidence=two, claim=claim), TITLES)["risk"]
    assert "only 2 cases" in text and "may be chance" in text


def test_the_note_is_named_by_its_title_and_the_example_card_reads_as_designed():
    plain = ct.plain_of(row("B3", evidence=[{"type": "note", "ref": NOTE, "fact": "f"}, {"type": "run", "ref": "7/2", "fact": "f"}, {"type": "run", "ref": "8/1", "fact": "f"}]), TITLES)
    assert plain["summary"] == 'The note "Merging main can trip the states guard test" doesn\'t seem to help. Rewrite it, or remove it if it\'s no longer needed.'
    assert plain["gain"] == "Agents get a clearer warning, or one text less to read."
    assert plain["risk"] == "This is based on only 2 cases, so it may be chance. You can undo it."


def test_without_a_title_the_id_is_made_readable_and_never_a_path():
    plain = ct.plain_of(row("B3"), {})
    assert 'The note "Merging main can trip the states guard test"' in plain["summary"]
    assert "/" not in plain["summary"]


def test_a_note_with_a_long_title_is_cut_so_the_text_stays_short():
    plain = ct.plain_of(row("B7"), {NOTE: "A" * 90, "repos/o/r/gotchas/second-note": "B" * 90})
    assert len(plain["summary"]) <= 220


def test_the_texts_name_what_the_buttons_really_do():
    assert "You can undo it" in ct.plain_of(row("B3"), TITLES)["risk"]  # "Do it" is an own action: Undo exists
    assert "Nothing is built until you start the ticket" in ct.plain_of(row("B10"), TITLES)["risk"]
    for kind in ("O1", "O7"):  # "Agree" records the answer and changes nothing else
        assert "only records your answer" in ct.plain_of(row(kind), TITLES)["risk"]


def test_a_card_of_an_older_look_has_no_what_you_get_and_its_trade_is_not_a_gain():
    look = row("R1", source="look", claim="Part of the run was done again.", trade="A look costs a little.", ugly="The rework may be needed.", proposal_kind="none")
    assert ct.plain_of(look) == {"summary": "Part of the run was done again.", "gain": "", "risk": "The rework may be needed."}
    empty = ct.plain_of(row("R1", source="look", claim="", trade="", ugly="", proposal_kind="none"))
    assert empty["summary"] and empty["risk"] and empty["gain"] == ""


def test_a_look_card_with_its_own_three_texts_shows_them_as_they_are():
    own = json.dumps({"summary": "Own summary. It has two sentences.", "gain": "Own gain.", "risk": "Own risk."})
    plain = ct.plain_of(row("R1", source="look", claim="C. " * 100, trade="T.", ugly="U.", plain_json=own))
    assert plain == {"summary": "Own summary. It has two sentences.", "gain": "Own gain.", "risk": "Own risk."}


def test_a_look_card_with_a_too_long_own_text_falls_back_without_a_gain():
    own = json.dumps({"summary": "Own summary.", "gain": "g" * 400, "risk": "r" * 400})
    plain = ct.plain_of(row("R1", source="look", claim="C.", trade="T.", ugly="U.", plain_json=own))
    assert plain == {"summary": "Own summary.", "gain": "", "risk": "U."}
    assert ct.plain_of(row("R1", source="look", claim="C.", plain_json="not json"))["summary"] == "C."


LONG = "This sentence is written to be rather long, with plenty of words in it, so that two of them cannot fit in one short text."
CASES = [
    " ".join([LONG] * 4),
    "word " * 80 + "end.",
    "The board.py file changed. It cost $1.5 per run, e.g. in reruns. Third sentence here.",
    "See board.py and $1.5 and e.g. this one, and " + "x" * 150 + " ok. Next one follows here.",
    "a" * 400,
    ("1.5 " * 90).strip(),
    "Fine. Short.",
]


@pytest.mark.parametrize("text", CASES)
def test_shorten_is_at_most_220_and_never_cuts_inside_a_word_or_a_number(text):
    out = ct.shorten(text)
    assert len(out) <= 220
    body = out.removesuffix("…")
    assert text.startswith(body)
    if text.strip("a") and " " in text:  # a text with no space cannot be cut at a word
        assert len(body) == len(text) or text[len(body)] in " ,;:-"  # the cut is at the end of a word or a number


def test_shorten_keeps_whole_sentences():
    four = " ".join([LONG] * 4)
    assert ct.shorten(four) == LONG  # two do not fit in 220
    short = "First one. Second one. Third one is here." + " x" * 120
    assert ct.shorten(short) == "First one. Second one."
    assert ct.shorten("Only this.") == "Only this."


def test_shorten_cuts_one_long_sentence_at_a_word():
    text = ("word " * 80).strip() + "."
    out = ct.shorten(text)
    assert out.endswith("…") and len(out) <= 220
    assert all(w == "word" for w in out.removesuffix("…").split())


def test_shorten_does_not_split_at_a_file_name_a_price_or_an_abbreviation():
    text = "The file board.py costs $1.5 each run, e.g. when it is read twice. It then changes. " + "More words here. " * 3
    out = ct.shorten(text)
    assert out.startswith("The file board.py costs $1.5 each run, e.g. when it is read twice.")
    near = "$1.5 " * 60
    assert "$1.5" in ct.shorten(near) and not ct.shorten(near).removesuffix("…").endswith(("$", "$1", "$1."))


def test_a_stand_in_summary_and_risk_are_shortened_and_the_claim_stays_whole():
    claim = " ".join([LONG] * 4)
    look = row("R1", source="look", claim=claim, ugly=claim, proposal_kind="none")
    plain = ct.plain_of(look)
    assert plain["summary"] == LONG and plain["risk"] == LONG
    assert look.claim == claim


def test_a_brain_card_is_titled_by_its_note_and_a_missing_note_keeps_its_title():
    card = row("B3", title="Does merging-main-can-trip-states-guard-test change anything?")
    titles = {NOTE: "Merging main can trip test_states_guard"}
    assert ct.shown_title(card, titles) == 'Does the note "Merging main can trip test_states_guard" change anything?'
    assert ct.shown_title(card, {}) == card.title
    assert ct.shown_title(card, {"other": "X"}) == card.title
    assert ct.shown_title(row("R1"), titles) == "Why?"
    assert ct.shown_title(row("B5"), titles).startswith('Should the note "Merging')
    assert ct.shown_title(row("B4"), titles) == 'Does the note "Merging main can trip test_states_guard" mislead?'
    assert ct.shown_title(row("B8"), titles) == 'Why does the note "Merging main can trip test_states_guard" not arrive?'


def test_a_rule_card_made_before_sources_existed_still_gets_texts():
    plain = ct.plain_of(row("R7", source=""))
    assert plain["summary"].startswith("A run limit ended several runs")


def test_the_look_fields_are_lenient():
    base = {"what_happened": "x", "title": "Why?", "evidence": [{"type": "run", "ref": "1/1"}]}
    look = ChallengerLook.model_validate({**base, "summary": " S ", "gain": 5, "risk": None})
    assert (look.summary, look.gain, look.risk) == ("S", "", "")
    assert ChallengerLook.model_validate(base).summary == ""


# ---- through the API --------------------------------------------------------------------------------------------


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")


def _stored(client, **fields) -> int:
    ctx = ctx_of(client)
    with __import__("sqlmodel").Session(ctx.engine) as s:
        base = dict(target="brain", kind="B3", subject=NOTE, title="Does it change anything?", claim=CLAIMS["B3"], state="your_call",
                    created_at=NOW.isoformat(), updated_at=NOW.isoformat(), evidence_json=json.dumps([{"type": "note", "ref": NOTE, "fact": "f"}]))
        r = ChallengeRow(**{**base, **fields})
        s.add(r)
        s.commit()
        s.refresh(r)
        return r.id


def test_the_api_gives_all_three_texts_for_the_stored_shape_of_todays_cards(client, on):
    rule = _stored(client, source="rule", proposal_kind="own_action", action="queue_rewrite", action_note=NOTE)
    old_look = _stored(client, kind="R1", target="run", source="look", claim="Claim.", trade="Trade.", ugly="Ugly.")
    bare = _stored(client, kind="R1", target="run", source="look", claim="Only a claim.")
    listed = {c["id"]: c for c in client.get(C).json()}
    for cid in (rule, old_look, bare):
        for body in (listed[cid], client.get(f"{C}/{cid}").json()):
            assert set(body["plain"]) == {"summary", "gain", "risk"} and body["plain"]["summary"] and body["plain"]["risk"]
    assert listed[old_look]["plain"] == {"summary": "Claim.", "gain": "", "risk": "Ugly."}
    assert listed[old_look]["trade"] == "Trade."
    assert "doesn't seem to help" in listed[rule]["plain"]["summary"]
    assert "/" not in listed[rule]["plain"]["summary"]


# ---- the look ---------------------------------------------------------------------------------------------------


def test_the_fake_look_writes_the_three_fields_and_the_card_shows_them(tmp_path):
    h = make(tmp_path)
    res = go(cl.look(h.rt, seed_run(h.paths, h.engine, "7", 2.0), LATER))
    card = ch.get_challenge(h.engine, res.challenge_id)
    assert json.loads(card.plain_json)["summary"].startswith("Fake summary")
    assert ct.plain_of(card)["gain"] == "Fake gain: tickets like it may cost less."


@pytest.mark.parametrize("marker, field", [("[fake:look-no-plain]", "summary"), ("[fake:look-long-plain]", "risk")])
def test_a_look_with_a_missing_or_too_long_field_still_makes_its_card(tmp_path, marker, field):
    h = make(tmp_path)
    inner = h.agents
    original = inner.run

    async def run(req, on_trace):
        req.prompt += f"\n{marker}"
        return await original(req, on_trace)

    inner.run = run
    res = go(cl.look(h.rt, seed_run(h.paths, h.engine, "7", 2.0), LATER))
    assert res.outcome == "card"
    plain = ct.plain_of(ch.get_challenge(h.engine, res.challenge_id))
    assert plain["summary"] and plain["risk"]  # What you get is the look's own text or none (#1288)
    if field == "risk":
        assert plain["risk"] == "Fake ugly line: the rework may have been needed."
    else:
        assert plain["summary"] == "Fake claim: part of the run was done again."
