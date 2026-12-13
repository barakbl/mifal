"""#781: the wording of run and action messages, and the feedback on owner actions."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import Harness

from mifal.net_service import NetError
from mifal.runtime import issue_watch
from mifal.runtime.manager import agent as manager_agent
from mifal.runtime.manager import catalog


def test_a_reply_without_a_choice_word_is_read_as_the_default_and_says_so() -> None:
    assert issue_watch.overlap_choice_read("sounds good to me") == ("go", True)
    assert issue_watch.overlap_choice_read("please wait") == ("wait", False)
    assert issue_watch.ticket_changed_choice_read("thanks!") == ("continue", True)
    assert issue_watch.ticket_changed_choice_read("re-plan it") == ("replan", False)
    assert issue_watch.with_read_as("", "continue", True) == "Read as: continue"
    assert issue_watch.with_read_as("see above", "go", True) == "see above\n\nRead as: go"
    assert issue_watch.with_read_as("see above", "go", False) == "see above"


def test_rebase_onto_base_is_listed_with_the_other_ci_and_merge_fixes() -> None:
    group = {e.name: e.group for e in catalog.catalog()}
    assert group["rebase_onto_base"] == group["rebase"] == "CI & merge"


@pytest.mark.parametrize("state, cancels", [("running", True), ("waiting", True), ("failed", False)])
def test_a_close_that_meets_an_active_run_says_it_cancels_it(state: str, cancels: bool) -> None:
    rt = SimpleNamespace(index=SimpleNamespace(latest_for_issue=lambda n: SimpleNamespace(status=state)))
    row = SimpleNamespace(ticket=5)
    decision = {"options": [
        {"action": "close_issue", "label": "Close", "why": "Nothing left to do."},
        {"action": "resume", "label": "Resume", "why": "Try again."},
    ]}
    out = manager_agent.with_cancel_notes(rt, row, decision)
    close, resume = out["options"]
    assert resume["why"] == "Try again."
    if cancels:
        assert close["why"] == f"Nothing left to do. (cancels the {state} run first)"
        again = manager_agent.with_cancel_notes(rt, row, out)  # once
        assert again["options"][0]["why"] == close["why"]
    else:
        assert close["why"] == "Nothing left to do."


def test_mutants_are_not_available_when_the_net_config_is_bad(tmp_path: Path, monkeypatch) -> None:
    from mifal.net_loop_env import HubLoopEnv

    h = Harness(tmp_path)
    env = HubLoopEnv(h.project, h.gh, h.rt, h.engine)

    def bad() -> str:
        raise NetError(409, "no net config", "no_config")

    monkeypatch.setattr(env, "_harness_command", bad)
    assert env.run_mutants([]) == []


def test_the_add_repo_card_warns_about_an_old_layout_before_the_click(tmp_path: Path) -> None:
    from mifal.hub import _inspect

    repo = tmp_path / "old"
    (repo / ".mifal" / "factories" / "f1").mkdir(parents=True)
    (repo / ".mifal" / "factories" / "f1" / "x.yaml").write_text("a: 1\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    got = _inspect(str(repo), [])
    assert got.error and "old factories folder" in got.error and "Nothing was changed" in got.error
    clean = tmp_path / "clean"
    clean.mkdir()
    subprocess.run(["git", "init", "-q", str(clean)], check=True)
    assert _inspect(str(clean), []).error is None


def test_the_git_lock_names_who_holds_it_for_a_run(tmp_path: Path) -> None:
    async def main() -> None:
        h = Harness(tmp_path)
        env = h.rt._exec_env()
        assert h.rt.git_holder is None
        async with env.git("fetching the base for a run"):
            assert h.rt.git_holder == "fetching the base for a run"
            assert h.rt.git_lock.locked()
        assert h.rt.git_holder is None and not h.rt.git_lock.locked()

    asyncio.run(main())


def test_a_queued_run_of_a_closed_issue_is_cancelled_with_one_word_cancelled(tmp_path: Path) -> None:
    async def main() -> None:
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue()
        await h.rt.sync_now()
        assert h.record(n).status == "queued"
        h.gh.close_issue(n)
        await h.rt.sync_now()
        assert h.record(n).status == "cancelled"
        messages = [e["message"] for e in h.events(n, 1) if "cancelled" in e["message"].lower()]
        assert messages and all("Cancelled: " not in m for m in messages), messages
        assert any(f"issue #{n} was closed on GitHub before the run started" in m for m in messages), messages
        await h.rt.stop()

    asyncio.run(main())


def test_check_and_ci_texts_say_what_to_do_and_what_mifal_did() -> None:
    from mifal.runtime import ci_node, checks_runner

    assert ".mifal/checks/" in checks_runner._NO_RESULT_ARG_TOO_LONG
    assert "re-run the explorer" in checks_runner._NO_RESULT_ARG_TOO_LONG
    assert "does not change the repo's own script" in checks_runner._NO_RESULT_ARG_TOO_LONG
    assert "checked a merge of" in ci_node._PR_LEAD and "merged `origin" not in ci_node._PR_LEAD
