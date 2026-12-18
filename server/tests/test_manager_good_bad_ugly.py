"""#1034: manager options in good/bad/ugly, the recommended option's forecast, and what reads them: the ledger (window,
on_time, kept ugly lines), the Inbox item, the Telegram message and the seed refresh. No sleep: a fake clock."""

from __future__ import annotations

import hashlib
from importlib import resources

import pytest
from manager_helpers import decision
from pydantic import ValidationError
from test_manager_detect import ctx  # noqa: F401  (fixture)
from test_manager_ledger import apply_it, decided, minutes, rows, the_row

from mifal.attention import _forecast_of
from mifal.chat.notify import build_message
from mifal.initialize import OLD_AGENT_SEED_HASHES, _seed_files, refresh_seed_agents
from mifal.runtime.manager import ledger
from mifal.schemas import AttentionItem, AttentionOption
from mifal.schemas.manager import ManagerDecision

EXPECT = {"within_min": 20, "sign": "the PR's checks start"}


def options(**first):
    return [
        {"action": "resume", "params": {}, "label": "Resume", "why": "Continues.", **first},
        {"action": "retry_scratch", "params": {}, "label": "Again", "why": "Restarts.",
         "ugly": ["it starts from the beginning"]},
    ]


# ---- the schema ----------------------------------------------------------------------------------


def test_an_answer_with_good_bad_ugly_and_expect_validates_and_one_without_still_does():
    full = ManagerDecision(**decision(options=options(good=["keeps the work"], bad=["one CI run"], ugly=["comes back on the next push"], expect=EXPECT)))
    assert full.options[0].good == ["keeps the work"] and full.options[0].expect.within_min == 20  # type: ignore[union-attr]
    old = ManagerDecision(**decision())
    assert old.options[0].good == [] and old.options[0].expect is None


@pytest.mark.parametrize("bad", [
    {"good": ["a", "b", "c"]}, {"bad": ["x" * 121]}, {"ugly": ["y" * 121]},
    {"expect": {"within_min": 0, "sign": "x"}}, {"expect": {"within_min": 5, "sign": ""}},
])
def test_too_many_lines_a_long_line_and_a_bad_forecast_are_rejected(bad):
    with pytest.raises(ValidationError):
        ManagerDecision(**decision(options=options(**bad)))


def test_expect_is_kept_on_the_recommended_option_only():
    d = ManagerDecision(**decision(recommended=1, options=options(expect=EXPECT)))
    assert d.options[0].expect is None
    d = ManagerDecision(**decision(recommended=0, options=options(expect=EXPECT)))
    assert d.options[0].expect is not None


def test_a_line_of_120_characters_is_fine():
    ManagerDecision(**decision(options=options(good=["x" * 120, "y" * 120])))


# ---- the ledger ----------------------------------------------------------------------------------


def with_expect(ctx, **kw):  # noqa: F811
    return decided(ctx, options=options(expect=EXPECT, ugly=["hides a red test"]), **kw)


def test_the_forecast_is_stored_on_the_row(ctx):  # noqa: F811
    with_expect(ctx)
    row = the_row(ctx.engine)
    assert (row.expect_within_min, row.expect_sign, row.on_time) == (20, "the PR's checks start", None)
    assert "ugly" in row.options_json and "expect" in row.options_json


def test_a_resolve_inside_the_forecast_is_on_time_and_after_it_is_late(ctx):  # noqa: F811
    with_expect(ctx, key="a")
    with_expect(ctx, key="b")
    for key in ("a", "b"):
        eid = next(r.decision_event_id for r in rows(ctx.engine) if r.problem_key == key)
        apply_it(ctx, eid, at=minutes(0))
    ledger.on_resolved(ctx.engine, ["a"], minutes(15))
    ledger.on_resolved(ctx.engine, ["b"], minutes(30))
    a, b = (next(r for r in rows(ctx.engine) if r.problem_key == k) for k in ("a", "b"))
    assert (a.outcome, a.on_time) == ("worked", True)
    assert (b.outcome, b.on_time) == ("worked", False) and "late" in b.outcome_reason
    assert a.ugly_json == "[]" and b.ugly_json == "[]"


def test_without_a_forecast_the_default_window_applies_and_on_time_stays_empty(ctx):  # noqa: F811
    eid = decided(ctx)
    apply_it(ctx, eid, at=minutes(0))
    ledger.on_resolved(ctx.engine, ["k1"], minutes(45))
    row = the_row(ctx.engine)
    assert (row.outcome, row.on_time) == ("worked", None)


def test_past_the_default_window_with_a_forecast_failed_and_late(ctx):  # noqa: F811
    eid = with_expect(ctx)
    apply_it(ctx, eid, at=minutes(0))
    ledger.on_resolved(ctx.engine, ["k1"], minutes(90))
    row = the_row(ctx.engine)
    assert (row.outcome, row.on_time) == ("failed", False)
    assert row.ugly_json == '["hides a red test"]'


def test_a_sweep_after_the_window_fails_the_row_and_keeps_the_ugly_lines(ctx):  # noqa: F811
    eid = with_expect(ctx)
    apply_it(ctx, eid, at=minutes(0))
    ledger.sweep(ctx.engine, minutes(61))
    row = the_row(ctx.engine)
    assert (row.outcome, row.on_time, row.ugly_json) == ("failed", False, '["hides a red test"]')


def test_an_undone_row_keeps_the_ugly_lines_of_the_applied_option_and_a_dismissed_one_keeps_none(ctx):  # noqa: F811
    eid = with_expect(ctx)
    apply_it(ctx, eid, at=minutes(0))
    row = the_row(ctx.engine)
    ledger._undone(row, minutes(5))
    assert row.outcome == "undone" and row.ugly_json == '["hides a red test"]'
    other = with_expect(ctx, key="k2", ticket=2)
    ledger.on_dismissed(ctx.engine, other, minutes(1), "inbox", "owner")
    assert rows(ctx.engine)[1].ugly_json == "[]"


def test_a_forecast_does_not_apply_to_another_option_than_the_recommended(ctx):  # noqa: F811
    eid = with_expect(ctx)
    apply_it(ctx, eid, action="retry_scratch", at=minutes(0))
    ledger.on_resolved(ctx.engine, ["k1"], minutes(30))
    row = the_row(ctx.engine)
    assert (row.outcome, row.on_time) == ("worked", None)


# ---- shown ---------------------------------------------------------------------------------------


def test_the_forecast_line_is_built_from_the_recommended_option_only():
    opts = [{"action": "resume", "expect": EXPECT}, {"action": "send_back"}]
    assert _forecast_of(opts, 0) == "Expect within 20 min: the PR's checks start"
    assert _forecast_of(opts, 1) is None
    assert _forecast_of([{"action": "resume"}], 0) is None
    assert _forecast_of(opts, None) is None


def manager_item(forecast):
    return AttentionItem(
        id="m", kind="manager", repo="r", repo_name="r", summary="It broke.", action="manager_apply", link="/x", forecast=forecast,
        options=[AttentionOption(index=0, label="Resume", why="Continues.", action="resume", recommended=True)],
    )


def test_the_telegram_message_has_the_forecast_line_and_not_without_one():
    line = "Expect within 20 min: the PR's checks start"
    assert line in build_message(None, manager_item(line)).text  # type: ignore[arg-type]
    assert "Expect within" not in build_message(None, manager_item(None)).text  # type: ignore[arg-type]


# ---- reaching existing repos -----------------------------------------------------------------------


def test_an_unedited_old_manager_prompt_is_replaced_and_an_edited_one_is_not(project):
    path = project.agents_dir / "agent-manager.md"
    new = dict(_seed_files("agents"))["agent-manager.md"]
    assert hashlib.sha256(new.encode()).hexdigest() not in OLD_AGENT_SEED_HASHES["agent-manager.md"]
    assert "## Good, bad and ugly" in new and "## The forecast" in new
    path.write_text("an old manager seed\n")
    assert refresh_seed_agents(project) == []  # not a known old seed
    path.write_text("my own manager\n")
    assert refresh_seed_agents(project) == [] and path.read_text() == "my own manager\n"


def test_a_copy_with_the_old_seed_hash_is_refreshed(project, monkeypatch):
    path = project.agents_dir / "agent-manager.md"
    old = "the earlier manager seed\n"
    monkeypatch.setitem(OLD_AGENT_SEED_HASHES, "agent-manager.md", frozenset({hashlib.sha256(old.encode()).hexdigest()}))
    path.write_text(old)
    notes = refresh_seed_agents(project)
    assert len(notes) == 1 and "agent-manager.md" in notes[0]
    assert "## The forecast" in path.read_text()


def test_the_hash_in_the_list_is_the_seed_before_this_change():
    assert "45b81786df6ea665cb723855901b93974c2ae670ef669a9998fbe83e629c21b4" in OLD_AGENT_SEED_HASHES["agent-manager.md"]


def test_the_previous_seed_hash_is_registered_so_unedited_copies_are_refreshed():
    assert "6b0ba560773107f40846469626c8d2d202ebb2a372ad9900c77e21c549d37d28" in OLD_AGENT_SEED_HASHES["agent-manager.md"]
    now = hashlib.sha256(resources.files("mifal").joinpath("seeds/agents/agent-manager.md").read_bytes()).hexdigest()
    assert now not in OLD_AGENT_SEED_HASHES["agent-manager.md"]
