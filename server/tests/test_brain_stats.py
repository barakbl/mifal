"""The Brain section of the dashboard (#1357): what entered and left the vault, who decided, what was refused, and whether
the judge is right. A seeded vault with dated commits; no clock, no sleeps."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from api_helpers import ctx_of
from fastapi.testclient import TestClient
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import brain, brain_judged, brain_stats
from mifal.api import brain_routes
from mifal.schemas import BrainApproveRequest, BrainRefusal

FROM = "2026-12-01T00:00:00Z"
TO = "2026-12-22T00:00:00Z"


def day(d: int, month: int = 12) -> str:
    return f"2026-{month:02d}-{d:02d}T12:00:00+00:00"


class Seed:
    """A vault on `main` with commits dated by hand (git reads the dates from the environment)."""

    def __init__(self, vault: brain.Vault, repo: str, mp: pytest.MonkeyPatch) -> None:
        self.vault, self.repo, self.mp = vault, repo, mp

    def at(self, iso: str) -> None:
        self.mp.setenv("GIT_COMMITTER_DATE", iso)
        self.mp.setenv("GIT_AUTHOR_DATE", iso)

    def rel(self, name: str, folder: str = "gotchas") -> str:
        return f"repos/{self.repo}/{folder}/{name}.md"

    def text(self, title: str, **meta: object) -> str:
        return brain.make_note({"type": "gotcha", "kind": "convention", "repos": [self.repo], "sources": [], **meta}, f"# {title}\n\nbody")

    def pend(self, iso: str, **notes: str) -> list[str]:
        self.at(iso)
        wt = self.vault.ensure_pending()
        for name, title in notes.items():
            (wt / self.rel(name)).parent.mkdir(parents=True, exist_ok=True)
            (wt / self.rel(name)).write_text(self.text(title))
        self.vault.commit_pending("librarian")
        return [self.rel(n)[:-3] for n in notes]

    def owner(self, iso: str, **notes: str) -> None:
        ids = self.pend(iso, **notes)
        self.vault.approve(BrainApproveRequest(accepted=ids), self.repo)

    def judge(self, iso: str, **notes: str) -> None:
        ids = self.pend(iso, **notes)
        brain_judged.add(self.vault, [
            brain_judged.row(i + ".md", notes[Path(i).name], "convention", "let_in", "", "fine", "judge", 0.0, "x", "added", self.repo, at=iso)
            for i in ids
        ])
        self.vault.auto_merge(self.repo, None, ids=ids)

    def old(self, iso: str, name: str, title: str) -> None:
        """A note written straight to main, the way an old vault got it: no trailer, no verdict."""
        self.at(iso)
        self.vault.write_main(self.rel(name), self.text(title), f"old {name}")

    def refuse(self, iso: str, name: str, title: str, *, judge: bool = False, code: str = "wrong") -> str:
        self.at(iso)
        self.mp.setattr(brain, "utc_now_iso", lambda: iso)  # the entry's `created`
        return self.vault.record_refusal(
            self.rel(name), title, "convention", self.text(title), BrainRefusal(code=code), self.repo, author="judge" if judge else None,
        )

    def retire(self, iso: str, name: str, by: str) -> None:
        self.at(iso)
        src, dst = self.rel(name), f"repos/{self.repo}/retired/{name}.md"
        (self.vault.path / dst).parent.mkdir(parents=True, exist_ok=True)
        self.vault.git("mv", src, dst)
        text = (self.vault.path / dst).read_text()
        (self.vault.path / dst).write_text(text.replace("---\n", f"---\nretired: 2026-12-10\nretired_from: {src}\nretired_by: {by}\n", 1))
        self.vault.git("add", "-A")
        self.vault.git("commit", "-q", "-m", f"Retire {name}")

    def delete(self, iso: str, name: str) -> None:
        """The owner approves a delete the librarian proposed."""
        self.at(iso)
        wt = self.vault.ensure_pending()
        (wt / self.rel(name)).unlink()
        self.vault.commit_pending("librarian")
        self.vault.approve(BrainApproveRequest(accepted=[self.rel(name)[:-3]]), self.repo)


@pytest.fixture
def seed(live: TestClient, monkeypatch: pytest.MonkeyPatch) -> Seed:  # noqa: F811
    vault = brain.Vault(brain.brain_dir(None))
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-01T12:00:00+00:00")
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2026-11-01T12:00:00+00:00")
    vault.ensure()
    return Seed(vault, brain_routes.repo_name(ctx_of(live)) or "acme/widgets", monkeypatch)


def get(client: TestClient, **params):
    return client.get("/api/dashboard/brain", params={"from": FROM, "to": TO, "tz": "UTC", **params})


def numbers(body: dict) -> dict[str, dict]:
    return {n["key"]: n for n in body["numbers"]}


def test_every_number_equals_the_list_it_opens(live, seed: Seed) -> None:  # noqa: F811
    seed.old(day(20, 11), "before", "Before")  # in the vault at the start
    seed.old(day(25, 11), "gone", "Gone")
    seed.owner(day(3), mine="Mine")
    seed.judge(day(5), judged="Judged")
    seed.old(day(6), "unsure", "Unsure")  # no trailer, no verdict
    seed.delete(day(8), "gone")
    seed.retire(day(9), "before", "recheck")
    seed.refuse(day(10), "no", "No thanks")
    seed.refuse(day(11), "dropped", "Dropped", judge=True, code="trivial")
    body = get(live).json()
    n = numbers(body)
    assert body["totals"] == {"start": 2, "entered": 3, "left": 2, "end": 3}
    assert n["entered.owner"]["count"] == 1 and n["entered.judge"]["count"] == 1 and n["entered.not_recorded"]["count"] == 1
    assert n["left.recheck"]["count"] == 1 and n["left.owner"]["count"] == 1
    assert n["not_let_in.owner"]["count"] == 1 and n["not_let_in.judge"]["count"] == 1
    assert [r["code"] for r in n["not_let_in.judge"]["reasons"]] == ["trivial"]
    for key, num in n.items():
        if num["count"] is None:
            continue
        items = get(live, list=key).json()["items"]
        assert len(items) == num["count"], key
    mine = next(i for i in get(live, list="entered.owner").json()["items"])
    assert mine["title"] == "Mine" and mine["exists"] is True


def test_start_plus_entered_minus_left_is_end_for_the_window_and_each_week(live, seed: Seed) -> None:  # noqa: F811
    seed.old(day(20, 11), "a", "A")
    seed.owner(day(3), b="B")
    seed.owner(day(10), c="C")
    seed.delete(day(12), "a")
    seed.owner(day(15), d="D")
    seed.retire(day(16), "c", "use")
    body = get(live).json()
    t = body["totals"]
    assert t["start"] + t["entered"] - t["left"] == t["end"] == 2
    weeks = body["weeks"]
    assert [w["week"] for w in weeks] == ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"]
    before = t["start"]
    for w in weeks:
        assert before + w["entered"] - w["left"] == w["notes"]
        before = w["notes"]
    assert before == t["end"]


def test_a_note_let_in_removed_and_let_in_again_is_one_note(live, seed: Seed) -> None:  # noqa: F811
    seed.owner(day(2), x="X")
    seed.delete(day(4), "x")
    seed.owner(day(6), x="X")
    body = get(live).json()
    assert body["totals"] == {"start": 0, "entered": 1, "left": 0, "end": 1}
    assert numbers(body)["entered.owner"]["count"] == 1


def test_a_rename_is_neither_in_nor_out(live, seed: Seed) -> None:  # noqa: F811
    seed.old(day(20, 11), "first", "First")
    seed.at(day(5))
    seed.vault.git("mv", seed.rel("first"), seed.rel("second"))
    seed.vault.git("commit", "-q", "-m", "rename")
    body = get(live).json()
    assert body["totals"] == {"start": 1, "entered": 0, "left": 0, "end": 1}


def test_old_events_with_no_source_are_not_recorded_not_zero(live, seed: Seed) -> None:  # noqa: F811
    seed.old(day(3), "old", "Old")
    n = numbers(get(live).json())
    assert n["entered.not_recorded"]["count"] == 1 and n["entered.total"]["count"] == 1
    for key in ("entered.owner", "entered.judge", "entered.evidence", "left.recheck", "left.use", "left.challenger"):
        assert n[key]["count"] is None, key
    assert n["left.owner"]["count"] == 0  # a removal always had its own commit subject


def test_a_source_recorded_part_way_shows_since_when(live, seed: Seed) -> None:  # noqa: F811
    seed.old(day(2), "old", "Old")
    seed.owner(day(10), new="New")
    n = numbers(get(live).json())
    assert n["entered.owner"]["count"] == 1 and n["entered.owner"]["recorded_since"].startswith("2026-12-10")
    assert n["entered.not_recorded"]["count"] == 1


def test_the_judge_is_hidden_while_auto_was_never_on_and_counts_its_misses_after(live, seed: Seed) -> None:  # noqa: F811
    seed.owner(day(2), plain="Plain")
    body = get(live).json()
    assert body["judge_shown"] is False
    seed.judge(day(3), good="Good", bad="Bad", also="Also")
    seed.delete(day(8), "bad")  # removed by the owner: the judge was wrong
    seed.refuse(day(9), "late", "Late", judge=True)
    seed.refuse(day(9), "never", "Never", judge=True)
    seed.owner(day(12), late="Late")  # the owner let a dropped note in anyway
    n = numbers(get(live).json())
    assert get(live).json()["judge_shown"] is True
    assert (n["judge.let_in"]["count"], n["judge.let_in_wrong"]["count"]) == (3, 1)
    assert (n["judge.dropped"]["count"], n["judge.dropped_overruled"]["count"]) == (2, 1)
    assert [i["title"] for i in get(live, list="judge.let_in_wrong").json()["items"]] == ["Bad"]


def test_a_refused_note_that_is_in_the_vault_now_is_not_counted_as_refused(live, seed: Seed) -> None:  # noqa: F811
    seed.refuse(day(3), "back", "Back")
    seed.owner(day(5), back="Back")
    assert numbers(get(live).json())["not_let_in.owner"]["count"] == 0


def test_the_evidence_check_and_expiry_come_from_the_event_log(live, seed: Seed) -> None:  # noqa: F811
    log = seed.vault.path / "raw" / ".learning-events.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {"ts": "2026-12-04T10:00:00Z", "kind": "dropped", "repo": seed.repo, "title": "No proof", "reasons": ["no_evidence"]},
        {"ts": "2026-12-05T10:00:00Z", "kind": "dropped", "repo": seed.repo, "title": "No proof", "reasons": ["no_evidence"]},
        {"ts": "2026-12-06T10:00:00Z", "kind": "expired", "repo": seed.repo, "title": "Stale"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    n = numbers(get(live).json())
    assert n["not_let_in.evidence"]["count"] == 1 and n["not_let_in.expired"]["count"] == 1
    assert n["not_let_in.evidence"]["reasons"] == [{"code": "no_evidence", "count": 1}]
    assert n["not_let_in.evidence"]["recorded_since"].startswith("2026-12-04")
    # before the log began, the window has nothing recorded
    early = get(live, **{"from": "2026-11-01T00:00:00Z", "to": "2026-11-02T00:00:00Z"}).json()
    assert numbers(early)["not_let_in.evidence"]["count"] is None


def test_waiting_for_you_counts_the_pending_notes(live, seed: Seed) -> None:  # noqa: F811
    seed.owner(day(2), one="One")
    seed.pend(day(3), two="Two", three="Three")
    n = numbers(get(live).json())
    assert n["waiting.owner"]["count"] == 2 and n["waiting.second_run"]["count"] == 0
    assert sorted(i["title"] for i in get(live, list="waiting.owner").json()["items"]) == ["Three", "Two"]


def test_an_empty_brain_is_empty_and_the_help_numbers_say_too_few(live, seed: Seed) -> None:  # noqa: F811
    body = get(live).json()
    assert body["empty"] is True and body["too_few_failures"] is True and body["judge_shown"] is False
    assert body["totals"] == {"start": 0, "entered": 0, "left": 0, "end": 0}


def test_a_bad_window_zone_or_list_key_is_422(live) -> None:  # noqa: F811
    assert get(live, tz="Nowhere/Land").status_code == 422
    assert live.get("/api/dashboard/brain", params={"from": TO, "to": FROM}).status_code == 422
    assert get(live, list="entered.nobody").status_code == 422


def test_topics_count_only_for_all_repos(live, seed: Seed) -> None:  # noqa: F811
    seed.at(day(4))
    seed.vault.write_main("topics/shared.md", brain.make_note({"type": "topic"}, "# Shared\n\nbody"), "shared")
    seed.owner(day(5), mine="Mine")
    assert get(live).json()["totals"]["end"] == 2
    assert get(live, repo="test").json()["totals"]["end"] == 1


def test_the_notes_that_reached_a_prompt_and_the_unused_ones(live, seed: Seed) -> None:  # noqa: F811
    from mifal.db import BrainNoteUse
    from mifal.runtime.paths import BRAIN_JSON, RuntimePaths
    from sqlmodel import Session

    ctx = ctx_of(live)
    seed.old(day(20, 11), "worn", "Worn")
    seed.old(day(21, 11), "idle", "Idle")
    d = RuntimePaths(ctx.project).step_dir("7", 1, "02-coder")
    d.mkdir(parents=True, exist_ok=True)
    (d / BRAIN_JSON).write_text(json.dumps({"injected": [seed.rel("worn")[:-3], seed.rel("idle")[:-3]], "reasons": {seed.rel("worn")[:-3]: "failure", seed.rel("idle")[:-3]: "filler"}}))
    with Session(ctx.engine) as s:
        s.add(BrainNoteUse(note_id=seed.rel("worn")[:-3], last_used=datetime(2026, 12, 20, tzinfo=timezone.utc)))
        s.commit()
    os.utime(d / BRAIN_JSON, (1_797_000_000, 1_797_000_000))  # 2026-12-11
    n = numbers(get(live).json())
    assert n["help.reached"]["count"] == 1
    assert [i["id"] for i in get(live, list="help.unused").json()["items"]] == [seed.rel("idle")[:-3]]
    assert brain_stats.MIN_FAILURES == 20


def test_the_merge_commit_says_who_let_the_notes_in(live, seed: Seed) -> None:  # noqa: F811
    seed.owner(day(2), a="A")
    seed.judge(day(3), b="B")
    bodies = seed.vault.git("log", "main", "--first-parent", "--format=%s|%(trailers:key=Mifal-By,valueonly,separator=)").split("\n")
    assert [b.strip() for b in bodies if b.startswith("Approve")] == ["Approve 1 note(s)|owner", "Approve 1 note(s)|judge"][::-1]


def test_a_note_let_in_and_removed_is_not_also_refused(live, seed: Seed) -> None:  # noqa: F811
    seed.judge(day(3), keep="Keep", gone="Gone")
    seed.at(day(6))
    seed.mp.setattr(brain, "utc_now_iso", lambda: day(6))
    seed.vault.remove_auto_merged(seed.rel("gone")[:-3], BrainRefusal(code="wrong"), seed.repo)
    n = numbers(get(live).json())
    assert n["left.owner"]["count"] == 1 and n["entered.total"]["count"] == 2
    assert n["not_let_in.owner"]["count"] == 0


def test_a_retire_whose_retired_name_is_taken_keeps_its_source(live, seed: Seed) -> None:  # noqa: F811
    seed.owner(day(2), first="First", second="Second")
    seed.retire(day(4), "first", "recheck")
    seed.owner(day(5), first="First again")
    # the `retired/first.md` name is taken: the next retire lands on `first-2.md`
    seed.at(day(8))
    src, dst = seed.rel("first"), f"repos/{seed.repo}/retired/first-2.md"
    seed.vault.git("mv", src, dst)
    text = (seed.vault.path / dst).read_text()
    (seed.vault.path / dst).write_text(text.replace("---\n", f"---\nretired_from: {src}\nretired_by: challenger\n", 1))
    seed.vault.git("add", "-A")
    seed.vault.git("commit", "-q", "-m", "Retire first")
    n = numbers(get(live).json())
    assert n["left.challenger"]["count"] == 1  # one note, its last state
    assert n["left.owner"]["count"] == 0


def test_a_source_known_from_a_verdict_is_not_hidden_before_any_trailer(live, seed: Seed) -> None:  # noqa: F811
    seed.at(day(3))
    path = seed.rel("viaverdict")
    seed.vault.write_main(path, seed.text("Via verdict"), "Auto merge")
    brain_judged.add(seed.vault, [
        brain_judged.row(path, "Via verdict", "convention", "let_in", "", "fine", "judge", 0.0, "x", "added", seed.repo, at=day(3)),
    ])
    n = numbers(get(live).json())
    assert n["entered.total"]["count"] == 1
    assert n["entered.judge"]["count"] == 1 and n["entered.not_recorded"]["count"] == 0
