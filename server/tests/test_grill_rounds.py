"""Grill me in rounds by the frontier (#1010): depths, caps, recommended / runner-up picks, legacy levels, credit."""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.runtime.ports import AgentResult

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED = REPO_ROOT / "server" / "src" / "mifal" / "seeds" / "skills" / "grill-me"


def _ticket() -> dict:
    return {"kind": "ticket", "draft": {"title": "Add dark mode", "summary": "Users want it."}}


def _spy(live, outputs: list[dict] | dict | None = None):
    """Records every agent request; answers with `outputs` (one per call, the last repeated) or with the fake agent."""
    seen: list = []
    inner = ctx_of(live).runtime.ports.agents
    queue = outputs if isinstance(outputs, list) else ([outputs] if outputs is not None else [])

    class Spy:
        async def run(self, req, on_trace):
            seen.append(req)
            if queue:
                return AgentResult(status="ok", structured=queue[min(len(seen), len(queue)) - 1])
            return await inner.run(req, on_trace)

    ctx_of(live).runtime.ports.agents = Spy()
    return seen


def _q(text: str, rec: int | None = 1, run: int | None = 2, n_opts: int = 3) -> dict:
    out: dict = {"text": text, "why": "w", "options": [{"label": f"{text} opt{i}"} for i in range(1, n_opts + 1)]}
    if rec is not None:
        out["recommended"] = {"option": rec, "why": "best"}
    if run is not None:
        out["runner_up"] = {"option": run, "why": "trade-off"}
    return out


def _post(live, **body):
    body.setdefault("context", _ticket())
    return live.post(f"{R}/grill/questions", json=body)


def _answer(q: dict, pick: str = "recommended") -> dict:
    return {"question": q["text"], "answer": q["options"][0]["label"], "source": "option", "pick": pick}


def test_round_one_without_rounds_runs_read_only_in_depth(live):
    seen = _spy(live)
    res = _post(live, level="in_depth")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["round"] == 1 and body["done"] is False and body["reason"] is None
    assert seen[0].tools == ["Read", "Grep", "Glob"]
    assert {"Read", "Grep", "Glob"}.isdisjoint(seen[0].disallowed_tools or []) and "WebFetch" in (seen[0].disallowed_tools or [])
    assert "Earlier rounds" not in seen[0].prompt


def test_round_two_prompt_has_round_one_questions_and_answers(live):
    r1 = _post(live, level="in_depth").json()["questions"]
    seen = _spy(live)
    rounds = [{"questions": r1[:2], "answers": [_answer(r1[0]), {**_answer(r1[1], "custom"), "answer": "Something odd"}]}]
    res = _post(live, level="in_depth", rounds=rounds)
    assert res.status_code == 200, res.text
    prompt = seen[0].prompt
    assert "# Earlier rounds" in prompt and r1[0]["text"] in prompt and r1[1]["options"][1]["label"] in prompt
    assert "Something odd" in prompt and "custom" in prompt
    body = res.json()
    assert body["round"] == 2
    assert body["questions"][0]["id"] == "q3"  # ids continue across rounds


def test_done_from_the_planner_ends_the_loop(live):
    _spy(live, [{"questions": [_q("A")], "done": True}])
    r1 = _post(live).json()["questions"]
    body = _post(live, rounds=[{"questions": r1, "answers": [_answer(r1[0])]}]).json()
    assert body["done"] is True and body["reason"] == "frontier_empty"
    _spy(live, [{"questions": [], "done": False}])  # no questions left after round 1 also ends it
    body = _post(live, rounds=[{"questions": r1, "answers": [_answer(r1[0])]}]).json()
    assert body["done"] is True and body["reason"] == "frontier_empty" and body["questions"] == []


def test_shallow_is_one_round_of_at_most_five_without_tools(live):
    seen = _spy(live, {"questions": [_q(f"Q{i}") for i in range(9)], "done": False})
    res = _post(live, level="shallow")
    body = res.json()
    assert len(body["questions"]) == 5 and body["done"] is True and body["round"] == 1
    assert seen[0].tools == []


def test_in_depth_caps_questions_per_round_total_and_rounds(live):
    _spy(live, {"questions": [_q(f"Q{i}") for i in range(12)]})
    body = _post(live).json()
    assert len(body["questions"]) == 8 and body["done"] is False
    # 4 earlier rounds of 6 = 24 asked: 6 left to ask, and it hits the 30 cap
    earlier = [{"questions": body["questions"][:6], "answers": []} for _ in range(4)]
    body = _post(live, rounds=earlier).json()
    assert len(body["questions"]) == 6 and body["done"] is True and body["reason"] == "cap"
    # the sixth round is the last one
    five = [{"questions": body["questions"][:1], "answers": []} for _ in range(5)]
    body = _post(live, rounds=five).json()
    assert body["round"] == 6 and body["done"] is True and body["reason"] == "cap"


def test_past_the_cap_no_agent_is_called(live):
    seen = _spy(live)
    qs = _post(live).json()["questions"][:1]
    seen.clear()
    body = _post(live, rounds=[{"questions": qs, "answers": []} for _ in range(6)]).json()
    assert body["done"] is True and body["reason"] == "cap" and body["questions"] == []
    assert seen == []


def test_legacy_levels_map_to_the_new_ones(live):
    seen = _spy(live)
    assert len(_post(live, level="quick").json()["questions"]) == 5 and seen[-1].tools == []
    for legacy in ("normal", "deep"):
        _post(live, level=legacy)
        assert seen[-1].tools == ["Read", "Grep", "Glob"]
    assert _post(live, level="insane").status_code == 422


def test_recommended_and_runner_up_are_validated_and_ordered_first(live):
    qs = [
        _q("Ordered", rec=3, run=2),
        _q("Unknown rec", rec=9, run=2),
        _q("Unknown runner-up", rec=2, run=9),
        _q("Equal runner-up", rec=2, run=2),
        _q("No picks", rec=None, run=None),
        _q("Garbage", rec=None, run=None) | {"recommended": {"option": "x", "why": "?"}},
    ]
    _spy(live, {"questions": qs})
    out = {q["text"]: q for q in _post(live).json()["questions"]}
    assert len(out) == 6  # a bad pick never drops the question
    ordered = out["Ordered"]
    assert [o["label"] for o in ordered["options"]] == ["Ordered opt3", "Ordered opt2", "Ordered opt1"]
    assert [o["id"] for o in ordered["options"]] == ["o1", "o2", "o3"]
    assert ordered["recommended"] == {"option_id": "o1", "why": "best"}
    assert ordered["runner_up"] == {"option_id": "o2", "why": "trade-off"}
    assert out["Unknown rec"]["recommended"] is None and out["Unknown rec"]["runner_up"] is None
    assert out["Unknown runner-up"]["recommended"]["option_id"] == "o1" and out["Unknown runner-up"]["runner_up"] is None
    assert out["Unknown runner-up"]["options"][0]["label"] == "Unknown runner-up opt2"
    assert out["Equal runner-up"]["runner_up"] is None
    assert out["No picks"]["recommended"] is None and out["Garbage"]["recommended"] is None


def test_picks_follow_their_option_when_a_duplicate_option_is_dropped(live):
    q = {"text": "Which?", "options": [{"label": "A"}, {"label": "a"}, {"label": "B"}, {"label": "C"}],
         "recommended": {"option": 3, "why": "x"}, "runner_up": {"option": 4, "why": "y"}}
    _spy(live, {"questions": [q]})
    got = _post(live).json()["questions"][0]
    assert [o["label"] for o in got["options"]] == ["B", "C", "A"]
    assert got["recommended"]["option_id"] == "o1" and got["runner_up"]["option_id"] == "o2"


def test_question_ids_stay_unique_across_rounds(live):
    _spy(live)
    r1 = _post(live).json()["questions"]
    r2 = _post(live, rounds=[{"questions": r1, "answers": []}]).json()["questions"]
    assert {q["id"] for q in r1}.isdisjoint({q["id"] for q in r2})


def _question() -> dict:
    return {"id": "q1", "text": "Which?", "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}, {"id": "o3", "label": "C"}],
            "recommended": {"option_id": "o1", "why": "simple"}}


def test_research_returns_a_valid_runner_up_or_null(live):
    cases = [
        ({"suggested_option_id": "o1", "runner_up_option_id": "o2", "runner_up_why": "slower", "answer": "x"}, ("o1", "o2", "slower")),
        ({"suggested_option_id": "o1", "runner_up_option_id": "o1", "runner_up_why": "same", "answer": "x"}, ("o1", None, "")),
        ({"suggested_option_id": "o1", "runner_up_option_id": "nope", "runner_up_why": "?", "answer": "x"}, ("o1", None, "")),
        ({"suggested_option_id": "o1", "answer": "x"}, ("o1", None, "")),
    ]
    for out, (sug, run, why) in cases:
        seen = _spy(live, out)
        body = live.post(f"{R}/grill/research", json={"context": _ticket(), "question": _question()}).json()
        assert (body["suggested_option_id"], body["runner_up_option_id"], body["runner_up_why"]) == (sug, run, why)
    assert "Recommended: `o1`" in seen[0].prompt


def test_the_old_web_client_flow_still_works(live):
    seen = _spy(live)
    res = live.post(f"{R}/grill/questions", json={"context": _ticket(), "level": "normal", "text": ""})
    assert res.status_code == 200, res.text
    qs = res.json()["questions"][:6]
    answers = [{"question": q["text"], "answer": q["options"][0]["label"], "source": "option"} for q in qs]
    assert len(answers) == 6
    fin = live.post(f"{R}/grill/finish", json={"context": _ticket(), "level": "normal", "text": "", "answers": answers})
    assert fin.status_code == 200, fin.text
    assert fin.json()["summary"] and "Decisions against" not in seen[-1].prompt


def test_finish_takes_30_answers_and_names_decisions_against_the_recommendation(live):
    seen = _spy(live)
    answers = [{"question": f"Q{i}", "answer": f"A{i}", "source": "option", "pick": "recommended"} for i in range(27)]
    answers += [
        {"question": "Storage?", "answer": "Files", "source": "option", "pick": "runner_up"},
        {"question": "Auth?", "answer": "Magic link", "source": "custom", "pick": "custom"},
        {"question": "Cache?", "answer": "Redis", "source": "option", "pick": "other"},
    ]
    body = {"context": _ticket(), "level": "in_depth", "answers": answers, "open_questions": ["Which color?"]}
    assert live.post(f"{R}/grill/finish", json=body).status_code == 200
    prompt = seen[0].prompt
    section = prompt.split("# Decisions against the recommendation")[1].split("# Still open")[0]
    assert "Storage?" in section and "Auth?" in section and "Cache?" in section and "Q1" not in section
    assert "Which color?" in prompt.split("# Still open")[1]
    assert live.post(f"{R}/grill/finish", json={**body, "answers": answers + [answers[0]]}).status_code == 422


def test_finish_with_only_recommended_answers_has_no_against_section(live):
    seen = _spy(live)
    answers = [{"question": "Q", "answer": "A", "source": "option", "pick": "recommended"}]
    assert live.post(f"{R}/grill/finish", json={"context": _ticket(), "answers": answers}).status_code == 200
    assert "Decisions against" not in seen[0].prompt


# --- credit ---------------------------------------------------------------------------------------------------------

def test_notice_has_the_full_mit_text_and_the_package_copy_is_identical():
    text = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text()
    for needle in ("Copyright (c) 2026 Matt Pocock", "Permission is hereby granted, free of charge", "THE SOFTWARE IS PROVIDED \"AS IS\"",
                   "mattpocock/skills", "skills/productivity/grilling/SKILL.md", "1fffdf0c54d9"):
        assert needle in text
    assert (SEED / "THIRD_PARTY_NOTICES.md").read_text() == text


def test_grill_py_and_the_seeded_skill_credit_the_source():
    comment = "adapted from the `grilling` skill by Matt Pocock (https://github.com/mattpocock/skills, MIT)"
    assert comment in " ".join((REPO_ROOT / "server/src/mifal/grill.py").read_text().replace("# ", "").split())
    skill = (SEED / "SKILL.md").read_text()
    assert "## Credits" in skill and "https://github.com/mattpocock/skills" in skill
    from mifal.skills import HUB_PUBLISHED_BUILTINS
    assert "grill-me" not in HUB_PUBLISHED_BUILTINS.values() and "grill-me" not in HUB_PUBLISHED_BUILTINS


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_the_built_package_contains_the_notice(tmp_path):
    out = tmp_path / "dist"
    done = subprocess.run(["uv", "build", "--wheel", "--out-dir", str(out), str(REPO_ROOT / "server")],
                          capture_output=True, text=True, timeout=110)
    assert done.returncode == 0, done.stderr[-2000:]
    wheel = next(out.glob("*.whl"))
    with zipfile.ZipFile(wheel) as z:
        assert "mifal/seeds/skills/grill-me/THIRD_PARTY_NOTICES.md" in z.namelist()
