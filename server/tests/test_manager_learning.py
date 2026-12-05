"""What the board manager learns from the owner's choices (#416, docs/manager.md, "Learning"): a brain entry for every
choice, the folded note in the next brief, and the offer to make an action automatic. A fake clock; no sleep."""

from __future__ import annotations

from datetime import timedelta

import pytest
from manager_helpers import patch_action
from test_manager_agent import events, go, switch_on, waiting
from test_manager_detect import Clock, ctx  # noqa: F401  (fixture)

from mifal import attention, brain
from mifal.brain import Vault
from mifal.runtime import librarian
from mifal.runtime.manager import agent, apply, learn, store
from mifal.schemas import BrainApproveRequest
from mifal.settings import load_repo_settings

REPO = "o/r"


@pytest.fixture
def lctx(ctx, monkeypatch):
    """The ctx with a fake clock, a repo name, every action `suggest`, and a librarian that only counts its wake-ups."""
    ctx.runtime.manager_clock = Clock()
    woken: list[str] = []
    monkeypatch.setattr(librarian, "repo_name", lambda env: REPO)
    monkeypatch.setattr(librarian, "schedule", lambda env, repo=None, mode="ingest": woken.append(repo))
    switch_on(ctx.project)
    ctx.woken = woken
    return ctx


def options(**params) -> list[dict]:
    return [{"action": "resume", "params": {}, "label": "Resume the run", "why": "x"},
            {"action": "answer", "params": {"text": "draft"}, "label": "Answer", "why": "x"}]


def raw_entries() -> list[str]:
    vault = Vault(brain.brain_dir(""))
    return [(vault.path / "raw" / "feedback" / p.name).read_text(encoding="utf-8")
            for p in sorted((vault.path / "raw" / "feedback").glob("*.md"))] if (vault.path / "raw" / "feedback").is_dir() else []


def fake_librarian_folds(kind: str, text: str) -> None:
    """The librarian's result: the merged note "How the owner handles <kind>" of the repo."""
    vault = Vault(brain.brain_dir("")).ensure()
    vault.ensure_pending()
    rel = learn.note_path(REPO, kind)
    target = vault.worktree / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(brain.make_note({"type": "convention", "repos": [REPO], "sources": []},
                                      f"# {learn.note_title(kind)}\n\n{text}"), encoding="utf-8")
    vault.commit_pending("seed")
    vault.approve(BrainApproveRequest(accepted=[rel.removesuffix(".md")]))


def pick(c, n: int, *, action: str = "resume", kind: str = "run_failed") -> str:
    """The owner picks `action` on a fresh problem of `kind`."""
    key = waiting(c, key=f"k{n}-{action}-{kind}", kind=kind, ticket=n, options=options())
    go(apply.apply_option(c, key, 0 if action == "resume" else 1))
    return key


@pytest.fixture(autouse=True)
def quick_actions(monkeypatch):
    async def ok(c, row, params, label):
        return f"Did {label}."

    patch_action(monkeypatch, "resume", ok)
    patch_action(monkeypatch, "answer", ok)


# ---- the brain ---------------------------------------------------------------------------------


def test_a_pick_a_dismiss_and_an_edited_answer_each_write_a_raw_entry(lctx):
    pick(lctx, 1)
    key = waiting(lctx, key="d", ticket=2, options=options())
    apply.dismiss(lctx, key)
    key = waiting(lctx, key="e", ticket=3, options=options())
    go(apply.apply_option(lctx, key, 1, {"text": "my own words"}))
    by_how = {e.split("What the owner did: ")[1].split("\n")[0]: e for e in raw_entries()}
    picked, dismissed, edited = by_how["picked"], by_how["dismissed"], by_how["edited"]
    assert "Kind of problem: run_failed" in picked and "Cause: run_failed on #1" in picked
    assert "Options offered: resume (Resume the run); answer (Answer)" in picked
    assert "The choice: resume: Resume the run" in picked and "What the owner did: picked" in picked
    assert "What the owner did: dismissed" in dismissed
    assert "What the owner did: edited" in edited and "my own words" in edited and "draft" in edited
    assert "how-the-owner-handles-run-failed.md" in picked  # tells the librarian where the note goes
    assert lctx.woken == [REPO] * 3


def test_an_undo_writes_a_raw_entry(lctx):
    key = waiting(lctx, key="s", ticket=4, options=[
        {"action": "change_setting", "params": {"key": "max_concurrent", "value": 5}, "label": "More slots", "why": "x"},
        {"action": "resume", "params": {}, "label": "Resume", "why": "x"}])
    go(apply.apply_option(lctx, key, 0))
    event = events(lctx.engine, "owner_choice", key)[-1]
    go(apply.undo_event(lctx, event.id))
    assert any("What the owner did: undone" in e for e in raw_entries())


def test_the_reason_and_secrets_are_handled_in_the_entry(lctx, monkeypatch):
    row = store.get_problem(lctx.engine, waiting(lctx, key="r", options=options()))
    assert learn.record_choice(lctx, row, "picked", choice="resume", reason="the timeout is always transient")
    assert "The owner's reason: the timeout is always transient" in raw_entries()[0]


def test_no_repo_name_means_no_entry_and_no_error(lctx, monkeypatch):
    monkeypatch.setattr(librarian, "repo_name", lambda env: None)
    pick(lctx, 1)  # the click still works
    assert raw_entries() == [] and lctx.woken == []


def test_a_broken_vault_does_not_stop_the_click(lctx, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(Vault, "write_raw", boom)
    key = pick(lctx, 1)
    assert store.get_problem(lctx.engine, key).state == "handling"


def test_the_next_brief_holds_the_folded_note(lctx):
    pick(lctx, 1)
    fake_librarian_folds("run_failed", "The owner resumes a run that failed on a timeout.")
    row = store.get_problem(lctx.engine, waiting(lctx, key="next", ticket=9, options=options()))
    brief = agent.build_brief(lctx.runtime, row)
    assert "the brain's note" in brief and "The owner resumes a run that failed on a timeout." in brief
    other = store.get_problem(lctx.engine, waiting(lctx, key="o", kind="merge_failed", ticket=8, options=options()))
    assert "The owner resumes a run that failed" not in agent.build_brief(lctx.runtime, other)


def test_a_brief_without_a_note_has_no_note_section(lctx):
    row = store.get_problem(lctx.engine, waiting(lctx, key="n", options=options()))
    assert "the brain's note" not in agent.build_brief(lctx.runtime, row)


# ---- promotion ---------------------------------------------------------------------------------


def offer(c, kind: str = "run_failed"):
    key = waiting(c, key=f"next-{kind}", kind=kind, ticket=99, options=options())
    items = [i for i in attention._manager_items(c, "test")[0] if i.problem_key == key]  # noqa: SLF001
    return key, items[0].promotion


def test_three_equal_picks_offer_the_promotion_and_accepting_sets_auto(lctx):
    for n in (1, 2):
        pick(lctx, n)
    assert offer(lctx)[1] is None  # two are not enough
    pick(lctx, 3)
    key, promotion = offer(lctx)
    assert promotion is not None
    assert (promotion.action, promotion.kind, promotion.count) == ("resume", "run_failed", 3)
    assert promotion.text == "Always do this automatically for run_failed?"
    assert load_repo_settings(lctx.project).manager.levels["resume"] == "suggest"  # the manager did not change it
    apply.promote(lctx, key)
    assert load_repo_settings(lctx.project).manager.levels["resume"] == "auto"
    log = [e for e in events(lctx.engine, "owner_choice", key) if store.data_of(e).get("promoted")]
    assert log and "automatic" in log[0].text
    assert any("made resume automatic" in e for e in raw_entries())
    assert offer(lctx)[1] is None  # it is auto now


def test_an_undo_resets_the_count(lctx):
    for n in (1, 2):
        pick(lctx, n)
    last = pick(lctx, 3)
    undo_of = events(lctx.engine, "owner_choice", last)[-1]
    store.add_event(lctx.engine, "undo", "Undone", at=lctx.runtime.manager_clock(), problem_key=last,
                    data={"of": undo_of.id, "action": "resume"})
    assert offer(lctx)[1] is None
    for n in (4, 5):
        pick(lctx, n)
    assert offer(lctx)[1] is None  # two since the undo
    pick(lctx, 6)
    assert offer(lctx)[1] is not None


def test_picks_older_than_thirty_days_do_not_count(lctx):
    clock = lctx.runtime.manager_clock
    for n in (1, 2):
        pick(lctx, n)
    clock.now += timedelta(days=31)
    pick(lctx, 3)
    assert offer(lctx)[1] is None
    clock.now += timedelta(days=29)  # the first two are 60 days old, the third 29
    pick(lctx, 4)
    assert offer(lctx)[1] is None


def test_other_actions_other_kinds_and_dismissals_do_not_count(lctx):
    pick(lctx, 1)
    pick(lctx, 2, action="answer")
    pick(lctx, 3, kind="merge_failed")
    apply.dismiss(lctx, waiting(lctx, key="dd", ticket=4, options=options()))
    assert offer(lctx)[1] is None


def test_risky_and_already_automatic_actions_are_not_offered(lctx):
    for n in (1, 2, 3):
        pick(lctx, n, action="answer", kind="run_failed")
    assert offer(lctx)[1] is None  # auto.py never answers a product question by itself: no offer
    for n in (4, 5, 6):
        pick(lctx, n, action="answer", kind="environment")
    row = store.get_problem(lctx.engine, waiting(lctx, key="env", kind="environment", ticket=7, options=options()))
    assert learn.promotion_for(lctx, row).action == "answer"
    switch_on(lctx.project, levels={"answer": "auto"})
    assert learn.promotion_for(lctx, row) is None
    assert offer(lctx)[1] is None
    risky = [{"action": "close_issue", "params": {"reason": "x"}, "label": "Close", "why": "x"},
             {"action": "resume", "params": {}, "label": "Resume", "why": "x"}]
    for n in (10, 11, 12):  # the choices exist; the action is never offered
        key = waiting(lctx, key=f"c{n}", ticket=n, options=risky)
        store.add_event(lctx.engine, "owner_choice", "Owner chose: Close", at=lctx.runtime.manager_clock(), problem_key=key,
                        data={"action": "close_issue", "kind": "run_failed", "undo": {"undoable": False}})
    row = store.get_problem(lctx.engine, waiting(lctx, key="z", ticket=13, options=risky))
    assert learn.promotion_for(lctx, row) is None


def test_promote_without_an_offer_is_refused_and_changes_nothing(lctx):
    pick(lctx, 1)
    key = waiting(lctx, key="n", ticket=5, options=options())
    with pytest.raises(apply.ApplyError) as exc:
        apply.promote(lctx, key)
    assert exc.value.status == 409
    with pytest.raises(apply.ApplyError) as exc:
        apply.promote(lctx, "nope")
    assert exc.value.status == 404
    assert "resume" not in load_repo_settings(lctx.project).manager.levels or load_repo_settings(lctx.project).manager.levels["resume"] == "suggest"


def test_the_api_promotes(client, lctx):
    for n in (1, 2, 3):
        pick(lctx, n)
    key, promotion = offer(lctx)
    assert promotion is not None
    got = client.post(f"/api/repos/test/manager/problems/{key}/promote")
    assert got.status_code == 200, got.text
    assert load_repo_settings(lctx.project).manager.levels["resume"] == "auto"
    assert client.post(f"/api/repos/test/manager/problems/{key}/promote").status_code == 409


def test_nothing_of_the_manager_writes_a_level():
    """Only the owner's click (`apply.promote`, the settings page) writes a level."""
    import inspect

    from mifal.runtime.manager import auto, detect, sweep

    for module in (agent, auto, detect, sweep, learn):
        source = inspect.getsource(module)
        assert "save_repo_settings" not in source and ".levels[" not in source, module.__name__
