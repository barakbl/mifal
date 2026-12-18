"""The commit messages mifal writes on a ticket branch: the ticket's title, the step in the body (#1087)."""

from __future__ import annotations

import asyncio
import subprocess

from engine_stubs import Harness

from mifal.runtime.commit_msg import branch_commit_message, cut_at_word
from mifal.runtime.manager.facts import carried_subjects


def test_the_subject_is_the_title_cut_at_a_word_within_72_characters():
    title = "Merge: the squash commit says what changed, and branch commits carry the ticket's title, not the step"
    msg = branch_commit_message(1087, title, "Coder, step 04 (round 1)")
    subject, blank, body = msg.split("\n", 2)
    assert subject.startswith("mifal(#1087): Merge: the squash commit")
    assert len(subject) <= 72 and blank == "" and body == "Coder, step 04 (round 1)"
    assert not subject.endswith(" ") and title.startswith(subject.removeprefix("mifal(#1087): "))
    assert cut_at_word("a" * 100, 10) == "a" * 10  # one long word is cut hard


def test_a_short_title_is_kept_and_an_empty_one_still_has_a_subject():
    assert branch_commit_message(5, "Fix it", "d").splitlines()[0] == "mifal(#5): Fix it"
    assert branch_commit_message(5, "  ", "d").startswith("mifal(#5): ")


def test_carried_subjects_still_recognises_the_new_subject():
    subject = branch_commit_message(454, "Some other ticket", "Coder, step 03 (round 1)").splitlines()[0]
    assert carried_subjects([("a1a1a1a", subject)], "7") == [("a1a1a1a", subject, 454)]
    assert carried_subjects([("a1a1a1a", subject)], "454") == [("a1a1a1a", subject, None)]


def test_commits_of_a_run_carry_the_ticket_title_and_the_step_in_the_body(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Fix the thing")
        await h.run_to_idle()
        return h, n

    h, n = asyncio.run(main())
    log = subprocess.run(
        ["git", "log", "--format=%s%x1f%b%x1e", f"origin/main..mifal/issue-{n}"], cwd=h.root, check=True,
        capture_output=True, text=True,
    ).stdout
    commits = [c.strip("\n").split("\x1f") for c in log.split("\x1e") if c.strip()]
    assert commits, "the run committed nothing"
    for subject, body in commits:
        assert subject == f"mifal(#{n}): Fix the thing"
        assert "step" in body.lower() or "Final changes" in body
    assert any("Coder, step" in body and "round 1" in body for _, body in commits)
