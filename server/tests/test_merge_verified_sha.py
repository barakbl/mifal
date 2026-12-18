"""The merge manager merges only the commit the run delivered and verified (issue 112)."""

from __future__ import annotations

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import fake, merge, merge_on, outcome_of, push, seed, sha_of, state_of  # noqa: F401

from mifal import merge_manager
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import RunRecord


def write_verified(live, number: int, sha: str | None, seq: int = 1) -> None:
    """The run.json of a seeded run, carrying the commit the run delivered."""
    path = RuntimePaths(ctx_of(live).project).run_json(str(number), seq)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = RunRecord(ticket=str(number), seq=seq, kind="issue", status="succeeded", created_at="t", verified_sha=sha)
    path.write_text(rec.model_dump_json(), encoding="utf-8")


def stage_detail(live, number: int) -> str:
    return str((merge_manager.stage_records(ctx_of(live).engine).get(number) or {}).get("detail") or "")


def mismatch_comments(live, number: int) -> list[str]:
    return [c for c in fake(live).comment_bodies(number) if "did not merge" in c]


def test_head_equal_to_the_verified_commit_merges(live):
    pr = seed(live, 60, "medium")
    live.post(f"{R}/issues/60/reviewed", json={"reviewed": True})
    write_verified(live, 60, sha_of(live, pr))
    assert merge(live, 60) == {60: "merged"} and state_of(live, pr) == "merged"


def test_head_different_from_the_verified_commit_is_not_merged_and_notified_once(live):
    pr = seed(live, 61, "low")
    write_verified(live, 61, "a" * 40)  # the run delivered another commit than the PR head now has
    assert merge(live, 61) == {61: "sha_mismatch"}
    assert "manual intervention" in stage_detail(live, 61)
    assert state_of(live, pr) == "open"
    assert len(mismatch_comments(live, 61)) == 1
    assert merge(live, 61) == {61: "sha_mismatch"}
    assert len(mismatch_comments(live, 61)) == 1  # the next tick does not post again


def test_a_new_verified_commit_after_a_conflict_run_merges(live):
    pr = seed(live, 62, "low")
    write_verified(live, 62, "a" * 40)
    assert merge(live, 62) == {62: "sha_mismatch"}
    write_verified(live, 62, sha_of(live, pr))  # the conflict run delivered the new head: the sha is recalculated
    assert merge(live, 62) == {62: "merged"}


def test_a_run_without_a_verified_commit_still_merges(live):
    pr = seed(live, 63, "low")
    write_verified(live, 63, None)
    assert merge(live, 63) == {63: "merged"} and state_of(live, pr) == "merged"


def test_the_hosting_service_refusing_a_moved_head_is_a_mismatch(live, monkeypatch):
    pr = seed(live, 64, "low")
    write_verified(live, 64, sha_of(live, pr))
    host = fake(live)
    original = host.merge_pr

    def moved(number, method="squash", sha=None, title=None, message=None):
        push(live, pr)  # the head moves between the check and the merge
        return original(number, method, sha, title, message)

    monkeypatch.setattr(host, "merge_pr", moved)
    assert merge(live, 64) == {64: "sha_mismatch"} and state_of(live, pr) == "open"
    assert "manual intervention" in stage_detail(live, 64)
