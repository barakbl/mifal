"""Fix the source (#1041, docs/brain.md): a note or candidate restated or confirmed 3 times in 30 days raises one
Inbox item with a ticket that names the line the evidence points at. A fake clock, a scratch vault, no sleep."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from test_manager_detect import Clock, ctx  # noqa: F401  (fixture)
from test_manager_learning import REPO, lctx  # noqa: F401  (fixture)

from mifal import attention as attention_mod
from mifal import brain
from mifal.runtime import brain_recurring, learning_gate
from mifal.runtime.manager import store, track
from mifal.settings import load_repo_settings, save_repo_settings
from test_manager_agent import switch_on  # noqa: F401

DAY = timedelta(days=1)
NOTE = f"repos/{REPO}/gotchas/pythonpath-tests"
TITLE = "PYTHONPATH=tests replaces the agent plugin's path"
BODY = (
    "Run `cd server && PYTHONPATH=tests uv run pytest tests/test_x.py`: setting `PYTHONPATH=tests` replaces the path the "
    "agent plugin sets, so the plugin's helpers are not found. Use `PYTHONPATH=tests:$PYTHONPATH`."
)
CLAUDE_MD = "# Notes\n\nSome rule.\n\nTo hunt a race: `cd server && PYTHONPATH=tests uv run pytest -p chaos tests/test_x.py`\n"


@pytest.fixture
def c(lctx):  # noqa: F811
    s = load_repo_settings(lctx.project)
    save_repo_settings(lctx.project, s.model_copy(update={
        "repo": REPO, "manager": s.manager.model_copy(update={"report_misses": True})}))
    return lctx


def now_of(c):
    return c.runtime.manager_clock()


def vault_of(c):
    return brain.Vault(brain.brain_dir("")).ensure()


def write_note(c, body=BODY, ref=NOTE):
    vault_of(c).write_main(f"{ref}.md", brain.make_note({"type": "gotcha", "title": TITLE, "repos": [REPO]}, body), "note")


def restate(c, n, *, days_ago=1, ref=NOTE, kind="restated", first=100):
    """n sightings, each from its own run, `days_ago` days back."""
    at = now_of(c) - days_ago * DAY
    for i in range(n):
        extra = {"note": ref, "run": f"{first + i}/1"} if kind == "restated" else {}
        learning_gate.log_event(vault_of(c), kind, REPO, TITLE, at + timedelta(minutes=i), **extra)


def items(c):
    return [p for p in store.list_problems(c.engine) if p.key.startswith("brain_recurring:")]


def decision_of(c, problem):
    return store.data_of(store.get_event(c.engine, problem.last_decision_id))


def test_two_sightings_raise_nothing_and_three_in_30_days_raise_one_item_once(c):
    write_note(c)
    restate(c, 2)
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 0
    restate(c, 1, days_ago=2, first=200)
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 1
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 0  # once per note and text
    (item,) = items(c)
    assert item.kind == "track_record" and item.state == "waiting_owner"
    assert item.summary == f"Agents keep re-learning {TITLE}"


def test_three_sightings_spread_over_40_days_raise_nothing(c):
    write_note(c)
    restate(c, 1, days_ago=1)
    restate(c, 1, days_ago=20, first=201)
    restate(c, 1, days_ago=40, first=202)
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 0
    assert items(c) == []


def test_a_restatement_counts_once_per_run(c):
    write_note(c)
    for _ in range(3):  # the same run, three times
        learning_gate.log_event(vault_of(c), "restated", REPO, TITLE, now_of(c) - DAY, note=NOTE, run="100/1")
    assert brain_recurring.recurring(vault_of(c), REPO, now_of(c)) == []


def test_confirmations_count_for_a_candidate_without_a_note(c):
    restate(c, 3, kind="confirmed")
    (r,) = brain_recurring.recurring(vault_of(c), REPO, now_of(c))
    assert r.title == TITLE and not r.note and len(r.sightings) == 3


def test_events_of_another_repo_do_not_count(c):
    write_note(c)
    for i in range(3):
        learning_gate.log_event(vault_of(c), "restated", "other/repo", TITLE, now_of(c), note=NOTE, run=f"{i}/1")
    assert brain_recurring.recurring(vault_of(c), REPO, now_of(c)) == []


def test_the_pythonpath_case_names_the_claude_md_line(c):
    (c.project.root / "CLAUDE.md").write_text(CLAUDE_MD, encoding="utf-8")
    write_note(c)
    restate(c, 5)
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 1
    (item,) = items(c)
    data = decision_of(c, item)
    (open_ticket,) = [o for o in data["options"] if o["action"] == "open_ticket"]
    body = open_ticket["params"]["body"]
    assert "`CLAUDE.md:5`" in body and "PYTHONPATH=tests uv run pytest -p chaos" in body
    assert all(f"run {100 + i}/1" in body for i in range(5))  # each restatement with its run
    assert open_ticket["params"]["title"].startswith("Fix the source: agents keep re-learning")
    # the ticket is shown in full before it is created
    assert open_ticket["params"]["title"] in data["analysis"] and body in data["analysis"]
    assert [o["action"] for o in data["options"]] == ["open_ticket"]  # CLAUDE.md is the repo's own: no report


def test_dismiss_holds_until_the_note_changes(c):
    write_note(c)
    restate(c, 3)
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 1
    (item,) = items(c)
    store.set_state(c.engine, item.key, "ignored")  # what a Dismiss does
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 0
    write_note(c, BODY + " It bit again.")
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 1
    assert len(items(c)) == 2


def test_report_to_mifal_only_for_a_seed_source(c):
    seed = c.project.root / ".mifal" / "agents"
    seed.mkdir(parents=True, exist_ok=True)
    (seed / "agent-coder.md").write_text("Run tests with `PYTHONPATH=tests uv run pytest`.\n", encoding="utf-8")
    write_note(c)
    restate(c, 3)
    assert brain_recurring.raise_items(c.runtime, now_of(c)) == 1
    (item,) = items(c)
    assert [o["action"] for o in decision_of(c, item)["options"]] == ["open_ticket", "report_mifal"]
    assert ".mifal/agents/agent-coder.md:1" in decision_of(c, item)["analysis"]


def test_no_report_when_the_setting_is_off_or_in_mifals_own_repo(c, monkeypatch):
    (c.project.root / ".mifal" / "agents").mkdir(parents=True, exist_ok=True)
    (c.project.root / ".mifal" / "agents" / "agent-coder.md").write_text("`PYTHONPATH=tests uv run pytest`\n", encoding="utf-8")
    write_note(c)
    restate(c, 3)
    monkeypatch.setattr(track, "is_mifal_repo", lambda project: True)
    brain_recurring.raise_items(c.runtime, now_of(c))
    (item,) = items(c)
    assert [o["action"] for o in decision_of(c, item)["options"]] == ["open_ticket"]


def test_an_env_var_no_file_holds_is_the_environment(c):
    write_note(c)
    restate(c, 3)
    r = brain_recurring.recurring(vault_of(c), REPO, now_of(c))[0]
    src = brain_recurring.find_source(c.project.root, r)
    assert src is not None and src.kind == "environment" and src.is_seed and src.where.startswith("the environment variable")


def test_no_evidence_no_source(c):
    for i in range(3):
        learning_gate.log_event(vault_of(c), "confirmed", REPO, "Keep the tests small", now_of(c) - DAY + timedelta(minutes=i))
    r = brain_recurring.recurring(vault_of(c), REPO, now_of(c))[0]
    assert brain_recurring.find_source(c.project.root, r) is None
    assert "no CLAUDE.md or doc line" in brain_recurring.ticket_text(r)[1]


def test_the_attention_list_has_the_item_under_its_own_kind(c):
    write_note(c)
    restate(c, 3)
    brain_recurring.raise_items(c.runtime, now_of(c))
    listed, keys = attention_mod._manager_items(c, "repo")  # noqa: SLF001
    (item,) = [i for i in listed if i.kind == "brain_recurring"]
    assert item.summary.startswith("3 ") or "restated or confirmed 3 times" in item.summary
    assert item.action == "manager_apply" and [o.action for o in item.options][0] == "open_ticket"
    assert "ticket that \"Open a ticket\" would create" in item.summary
    assert item.problem_key in keys
    assert json.loads(json.dumps(item.model_dump()))["kind"] == "brain_recurring"


def test_the_sweep_raises_it(c):
    write_note(c)
    restate(c, 3)
    assert track.raise_offers(c.runtime, now_of(c)) == 1
