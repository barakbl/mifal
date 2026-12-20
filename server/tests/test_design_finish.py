"""Feature design 7/8: finish: the docs PR, the split proposal, the tickets (blocked by the design issue, a marker, an
umbrella), the brain notes, ending the run, and the no-UI path."""

from __future__ import annotations

import io
import json
import subprocess

import pytest
from test_design_build import BRIEF, built, design_of, parked
from test_design_review import dismiss, fake_shots  # noqa: F401  (autouse fixture)
from test_design_run import run
from test_design_shots import _fake_shooter

from mifal import design_build as db
from mifal import design_docs as dd
from mifal import design_finish as df
from mifal import design_review as dr
from mifal import design_shots as shots
from mifal.schemas import ScreenRequest
from mifal import merge_manager
from mifal.runtime import design_state as ds
from mifal.schemas import (
    ApproveBriefRequest, CreatedIssues, SplitScreen, FinishRequest, FinishTicket, BatchItem, CreatedIssue,
)
from mifal.schemas import DecisionRequest
from mifal.studio import StudioBudgetExceeded


@pytest.fixture(autouse=True)
def own_requirements(monkeypatch):
    """Most tests are not about ownership: a request that assigns no requirement gives them all to its first ticket.
    A request that assigns some is checked as it is (the ownership tests do)."""
    real = df.DesignFinisher.finish

    async def finish(self, number, req, **kw):
        if not any(t.requirements for t in req.tickets):
            c = self._ctx(number, req.option, req.version, gate=False)
            await self._load_flows(c)
            req.tickets[0].requirements = [r.id for r in c.requirements if not r.split_check]
        return await real(self, number, req, **kw)

    monkeypatch.setattr(df.DesignFinisher, "finish", finish)


class Calls:
    """Stands in for the batch route: records what the finisher asks for and makes the issues on the fake GitHub."""

    def __init__(self, gh, fail_keys: set[str] | None = None) -> None:
        self.gh, self.calls, self.fail_keys = gh, [], fail_keys or set()
        self.umbrella_fails = False
        self.unlink: set[str] = set()  # keys whose design-issue link fails

    async def __call__(self, tasks, opts, existing, umbrella):
        self.calls.append((tasks, opts, existing, umbrella))
        items, made = [], []
        for t in tasks:
            if t.key in self.fail_keys:
                items.append(BatchItem(key=t.key, error="GitHub refused"))
                continue
            issue = self.gh.create_issue(t.title, t.body, [])
            for blocker in [] if t.key in self.unlink else t.blocked_by_issues:
                self.gh.add_blocked_by(issue.number, blocker)
            lost = [t.blocked_by_issues[0]] if t.key in self.unlink else []
            items.append(BatchItem(key=t.key, number=issue.number, url=issue.url, unlinked=lost))
            made.append((issue.number, t.title))
        made_umbrella = None
        if self.umbrella_fails and umbrella is None and len(existing) + len(made) >= 2:
            return CreatedIssues(items=items, umbrella_error="GitHub refused the umbrella issue")
        if umbrella is None and len(existing) + len(made) >= 2 and (made or existing):
            u = self.gh.create_issue(opts.umbrella_title or "Umbrella", "\n".join(f"Design: #{n}" for n in opts.link_issues), [])
            made_umbrella = CreatedIssue(number=u.number, url=u.url)
        return CreatedIssues(items=items, umbrella=made_umbrella)


async def ready(tmp_path, *, brief: str = BRIEF, dismiss_all: bool = True):
    """A built, reviewed demo whose findings were decided: the gate is open."""
    h, studio, b, n = await built(tmp_path, brief=brief)
    studio.github = h.gh
    rv = dr.DesignReview(b)
    rv.start(n, "a", "v1")
    await db.drain()
    if dismiss_all:
        for p in rv.review_state(n, "a", "v1").findings:
            dismiss(rv, n, p.id, "fine as it is")
    for sc in rv.screens(n, "a").screens:  # #612: Finish wants every screen approved
        try:
            rv.approve_screen(n, "a", ScreenRequest(screen=sc.screen))
        except dr.BadPin:  # a state no shot reached: the test overrides it, then approves
            pass
    fin = df.DesignFinisher(rv, git=h.git, workflows=["default"], default_workflow="default")
    return h, studio, rv, fin, n


def request(*keys: str, **kw) -> FinishRequest:
    return FinishRequest(tickets=[FinishTicket(key=k, title=f"Ticket {k}", body=f"Body {k}\n\n## Screens and states\n\n- Other: state") for k in keys], **kw)


def main_files(h, branch: str) -> list[str]:
    out = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", f"origin/{branch}"], cwd=h.root, capture_output=True, text=True, check=True,
    )
    return out.stdout.split()


# -- the docs PR -----------------------------------------------------------------------------------------------

def test_the_docs_pr_holds_the_demo_the_shots_the_brief_and_closes_the_design_issue(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        calls = Calls(h.gh)
        res = await fin.finish(n, request("t1"), create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed and res.pr is not None
        pr = next(p for p in h.gh._state.prs if p.number == res.pr.number)
        assert pr.body.startswith(f"Closes #{n}") and pr.base == "main" and pr.head == f"mifal/issue-{n}"
        subprocess.run(["git", "fetch", "origin", pr.head], cwd=h.root, check=True, capture_output=True)
        files = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", f"origin/{pr.head}"], cwd=h.root, capture_output=True, text=True, check=True,
        ).stdout.split()
        base = f"docs/design/{n}-settings/"
        assert {f"{base}brief.md", f"{base}README.md", f"{base}demo/index.html", f"{base}demo/app.js"} <= set(files)
        assert f"{base}screenshots/index.json" in files
        assert any(f.startswith(f"{base}screenshots/360-light/") and f.endswith(".webp") for f in files)
        assert not any(f.startswith(f"{base}screenshots/") and f.endswith(".png") for f in files)
        assert not any(".build-" in f for f in files)
        brief = subprocess.run(
            ["git", "show", f"origin/{pr.head}:{base}brief.md"], cwd=h.root, capture_output=True, text=True, check=True,
        ).stdout
        assert "Decided:" in brief  # the dismissed findings travel with the brief
        await h.rt.stop()

    run(main())


def test_the_run_ends_with_the_pr_and_the_merge_stage_sees_a_finished_pr(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        res = await fin.finish(n, request("t1"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        rec = h.record(n)
        assert rec.status == "succeeded" and rec.pr is not None and rec.pr.number == res.pr.number
        assert rec.branch == f"mifal/issue-{n}" and rec.base_branch == "main"
        assert rec.risk is not None and rec.risk.level == "low"
        assert h.gh.get_issue(n).state == "open"  # the PR's `Closes #N` closes it on merge
        assert merge_manager._has_finished_pr(h.engine, n)
        await h.rt.stop()

    run(main())


# -- the tickets -----------------------------------------------------------------------------------------------

def test_every_ticket_is_blocked_by_the_design_issue_and_two_get_an_umbrella_naming_it(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        calls = Calls(h.gh)
        req = FinishRequest(tickets=[
            FinishTicket(key="a", title="First", body="b1\n\n## Screens and states\n\n- Other: state", start=True, workflow="default"),
            FinishTicket(key="b", title="Second", body="b2\n\n## Screens and states\n\n- Other: state", blocked_by=["a"]),
        ], umbrella_title="Settings page")
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        tasks, opts, existing, umbrella = calls.calls[0]
        assert [t.blocked_by_issues for t in tasks] == [[n], [n]]
        assert tasks[1].blocked_by == ["a"] and tasks[0].start is True and tasks[1].start is False
        assert all(t.design == f"{n}-settings" for t in tasks)
        assert opts.link_issues == [n] and opts.umbrella_title == "Settings page" and existing == [] and umbrella is None
        assert opts.autonomy == 3  # issue #622: the tickets of a design decide for themselves
        assert res.umbrella is not None and len(res.items) == 2 and all(i.number for i in res.items)
        assert res.closed and res.errors == []
        for item in res.items:
            assert [b.number for b in h.gh.list_blocked_by(item.number)] == [n]
        await h.rt.stop()

    run(main())


def test_a_partial_failure_keeps_the_run_parked_and_a_retry_only_makes_what_is_missing(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        calls = Calls(h.gh, fail_keys={"b"})
        req = request("a", "b")
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert not res.closed and res.pr is not None and res.errors and res.items[1].number is None
        assert h.record(n).status == "waiting"
        prs = len(h.gh._state.prs)
        calls.fail_keys.clear()
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        tasks, _opts, existing, _umbrella = calls.calls[1]
        assert [t.key for t in tasks] == ["b"] and len(existing) == 1  # `a` is not made twice
        assert res.closed and len(h.gh._state.prs) == prs  # no second PR
        assert all(i.number for i in res.items)
        await h.rt.stop()

    run(main())


def test_a_failed_umbrella_is_made_on_retry_even_when_every_ticket_exists(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        calls = Calls(h.gh)
        calls.umbrella_fails = True
        req = request("a", "b")
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert not res.closed and res.umbrella_error and all(i.number for i in res.items)
        calls.umbrella_fails = False
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        tasks, _opts, existing, umbrella = calls.calls[1]
        assert tasks == [] and len(existing) == 2 and umbrella is None
        assert res.closed and res.umbrella is not None and res.umbrella_error is None
        await h.rt.stop()

    run(main())


def test_a_ticket_not_blocked_by_the_design_issue_parks_the_run_until_the_link_is_made(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        calls = Calls(h.gh)
        calls.unlink = {"a"}
        req = request("a")
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert not res.closed and any("not marked as blocked" in e for e in res.errors)
        assert h.record(n).status == "waiting"
        linked: list[tuple[int, list[int]]] = []

        async def relink(ticket, blockers):
            linked.append((ticket, blockers))
            h.gh.add_blocked_by(ticket, blockers[0])
            return []

        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design, relink=relink)
        assert res.closed and len(calls.calls) == 1  # nothing is made twice
        assert linked == [(res.items[0].number, [n])]
        await h.rt.stop()

    run(main())


def test_a_ticket_body_has_the_goal_the_screens_with_shots_the_match_sentence_and_the_decided_points(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        assert not prop.fallback and len(prop.tickets) == 1 and prop.design_path == f"docs/design/{n}-settings/"
        body = prop.tickets[0].body
        assert "## Goal" in body and "## Acceptance criteria" in body and df.MATCH_SENTENCE in body
        assert f"`docs/design/{n}-settings/`" in body and "## Decided in the design review" in body
        assert "Main screen · Empty" in body and "screenshots/360-light/" in body
        assert prop.default_workflow == "default" and prop.tickets[0].workflow == "default"
        job = next(j for j in h.record(n).studio_jobs if j.kind == "split")
        assert job.status == "succeeded" and df.SPLIT_HEADER in (design_of(h, n) / job.prompt_file).read_text()
        await h.rt.stop()

    run(main())


def test_the_proposal_can_be_several_tickets_with_links_and_falls_back_to_one(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:two-tickets]\n")
        prop = await fin.propose(n)
        assert [t.key for t in prop.tickets] == ["t1", "t2"] and prop.tickets[1].blocked_by == ["t1"]
        await h.rt.stop()
        h, studio, rv, fin, n = await ready(tmp_path / "bad", brief=BRIEF + "\n## Open questions\n- [fake:bad-split]\n")
        prop = await fin.propose(n)
        assert prop.fallback and len(prop.tickets) == 1 and "## Goal" in prop.tickets[0].body
        await h.rt.stop()

    run(main())


def test_a_used_up_budget_gives_the_one_ticket_fallback_and_says_paused(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        rec = h.record(n)
        rec.studio_budget_usd = 0.0001
        from mifal.runtime.runindex import save_record

        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        prop = await fin.propose(n)
        assert prop.fallback and prop.paused and len(prop.tickets) == 1
        await h.rt.stop()

    run(main())


# -- #500: findings nobody decided are carried, not blocking -------------------------------------------------------

def test_undecided_polish_does_not_block_finish_and_is_carried_into_the_tickets_and_the_brief(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, dismiss_all=False)
        found = rv.review_state(n, "a", "v1").findings
        assert len(found) == 4 and all(p.status == "proposed" for p in found)  # nobody decided anything
        assert rv.finish_gate(n, "a").can_finish
        # the proposal already shows what Finish carries, and the review is left as it was
        prop = await fin.propose(n)
        body = prop.tickets[0].body
        carried = found[0].text.split(" (")[0]
        assert "## Carry into implementation" in body and carried in body and "fix: Use the spacing scale" in body
        assert f"- Address: {carried}" in body.split("## Acceptance criteria")[1].split("##")[0]
        assert "## Decided in the design review" not in body.split("## Carry into implementation")[1]
        assert all(p.status == "proposed" for p in rv.review_state(n, "a", "v1").findings)
        # finishing settles them: carried, in the brief under Carry (not Decided), in the docs PR
        res = await fin.finish(n, request("t1"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.closed
        assert {p.status for p in rv.review_state(n, "a", "v1").findings} == {"carried"}
        brief = (design_of(h, n) / "brief.md").read_text()
        assert "## Carry into implementation" in brief and carried in brief and "Decided:" not in brief
        pr = next(p for p in h.gh._state.prs if p.number == res.pr.number)
        shown = subprocess.run(
            ["git", "show", f"origin/{pr.head}:docs/design/{n}-settings/brief.md"], cwd=h.root, capture_output=True, text=True,
        ).stdout
        assert "## Carry into implementation" in shown and carried in shown
        await h.rt.stop()

    run(main())


def test_a_dismissed_finding_is_decided_in_the_ticket_and_a_deferred_one_is_carried(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, dismiss_all=False)
        found = rv.review_state(n, "a", "v1").findings
        dismiss(rv, n, found[0].id, "Never do this")
        rv.decide(n, "a", "v1", found[1].id, DecisionRequest(action="carry"))
        body = (await fin.propose(n)).tickets[0].body
        decided = body.split("## Decided in the design review")[1].split("## Carry into implementation")[0]
        carry = body.split("## Carry into implementation")[1]
        assert "Never do this" in decided and found[1].text.split(" (")[0] not in decided
        assert found[1].text.split(" (")[0] in carry and "Never do this" not in carry
        await h.rt.stop()

    run(main())


# -- the gate and validation -------------------------------------------------------------------------------------

def test_the_server_rechecks_the_gate_and_the_latest_version(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(
            tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:blocking]\n", dismiss_all=False,
        )
        with pytest.raises(df.GateBlocked):
            await fin.finish(n, request("a"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        for p in rv.review_state(n, "a", "v1").findings:
            dismiss(rv, n, p.id)
        with pytest.raises(db.NotLatest):
            await fin.finish(n, request("a", version="v0"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert h.gh._state.prs == [] and h.record(n).status == "waiting"
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("links", [{"a": ["b"], "b": ["a"]}, {"a": ["zzz"]}, {"a": ["a"]}])
def test_bad_links_are_refused_before_anything_is_made(tmp_path, links):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        req = FinishRequest(tickets=[
            FinishTicket(key=k, title=k, blocked_by=links.get(k, [])) for k in ("a", "b")
        ])
        with pytest.raises(df.BadSplit):
            await fin.finish(n, req, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert h.gh._state.prs == []
        await h.rt.stop()

    run(main())


def test_the_docs_are_refused_over_the_size_limit(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        monkeypatch.setattr(df, "MAX_DOCS_BYTES", 10)
        with pytest.raises(df.GateBlocked, match="Split the design"):  # the gate says so before the last click (#1135)
            await fin.finish(n, request("a"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        with pytest.raises(df.TooLarge):  # and collect stays the hard stop
            fin.collect(fin._ctx(n, "a", None, gate=False))
        await h.rt.stop()

    run(main())


# -- WebP screenshots and the size in the gate (#1135) -------------------------------------------------------------

@pytest.fixture(autouse=True)
def fresh_size_cache():
    dd._sizes.clear()
    yield
    dd._sizes.clear()


def _names(files):
    return {rel: src for rel, src in files}


def test_collect_writes_webp_with_the_same_pixels_and_leaves_the_pngs_alone(tmp_path):
    from PIL import Image

    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        design = design_of(h, n)
        sdir = ds.shots_dir(design, "a", "v1")
        pngs = {p: p.read_bytes() for p in sdir.rglob("*.png")}
        assert pngs
        c = fin._ctx(n, "a", None, gate=False)
        files = _names(fin.collect(c))
        webps = {k: v for k, v in files.items() if k.endswith(".webp")}
        assert len(webps) == len(pngs) and not any(k.endswith(".png") for k in files)
        for p in pngs:
            rel = "screenshots/" + p.relative_to(sdir).with_suffix(".webp").as_posix()
            with Image.open(io.BytesIO(webps[rel])) as got, Image.open(p) as want:
                assert got.format == "WEBP" and got.size == want.size
        index = json.loads(files["screenshots/index.json"])
        assert index["shots"] and all(s["file"].endswith(".webp") for s in index["shots"])
        assert "WebP" in files["README.md"].decode()
        assert {p: p.read_bytes() for p in sdir.rglob("*.png")} == pngs
        body = (await fin.propose(n)).tickets[0].body
        assert "screenshots/360-light/" in body and ".webp" in body and ".png" not in body
        await h.rt.stop()

    run(main())


def test_the_gate_shows_the_size_blocks_when_over_and_caches_it(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        dd._sizes.clear()
        rv._docs_cache.clear()  # `ready` may have worked the size out already
        real = dd.encode_webp
        calls = []
        monkeypatch.setattr(dd, "encode_webp", lambda path: calls.append(path) or real(path))
        g = rv.finish_gate(n, "a")
        assert g.can_finish and g.docs_bytes and not g.dark_left_out
        count = len(calls)
        assert count == len(list(ds.shots_dir(design_of(h, n), "a", "v1").rglob("*.png")))
        rv.finish_gate(n, "a")
        assert len(calls) == count  # the second gate call does not encode again
        assert rv.review_state(n, "a", "v1").gate.docs_bytes == g.docs_bytes
        monkeypatch.setattr(df, "MAX_DOCS_BYTES", 10)
        g = rv.finish_gate(n, "a")
        assert not g.can_finish and any("Split the design" in b and "MB" in b for b in g.blockers)
        assert len(calls) == count
        await h.rt.stop()

    run(main())


def test_only_the_changed_shot_is_encoded_again(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        rv.finish_gate(n, "a")
        real = dd.encode_webp
        calls = []
        monkeypatch.setattr(dd, "encode_webp", lambda path: calls.append(path) or real(path))
        one = next(ds.shots_dir(design_of(h, n), "a", "v1").rglob("*.png"))
        one.write_bytes(one.read_bytes() + b"\0")  # a new size and mtime
        rv.finish_gate(n, "a")
        assert len(calls) <= 1
        await h.rt.stop()

    run(main())


def _fixed_size(monkeypatch, size=1000):
    monkeypatch.setattr(dd, "encode_webp", lambda path: b"x" * size)


def test_dark_screenshots_are_left_out_when_that_makes_it_fit(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        dd._sizes.clear()
        rv._docs_cache.clear()  # `ready` may have worked the size out already
        _fixed_size(monkeypatch)
        monkeypatch.setattr(dd, "OTHER_ALLOWANCE", 0)
        total = rv.finish_gate(n, "a").docs_bytes
        dd._sizes.clear()
        monkeypatch.setattr(df, "MAX_DOCS_BYTES", total - 1500)
        g = rv.finish_gate(n, "a")
        assert g.can_finish and g.dark_left_out
        assert g.docs_notice.startswith("Dark screenshots are not in the PR: the design was too big (")
        c = fin._ctx(n, "a", None, gate=True)
        files = _names(fin.collect(c))
        assert not any("-dark/" in k for k in files) and any("360-light/" in k for k in files)
        assert "Dark screenshots are not in the PR: the design was too big" in files["README.md"].decode()
        assert not any(s["theme"] == "dark" for s in json.loads(files["screenshots/index.json"])["shots"])
        await h.rt.stop()

    run(main())


def test_light_alone_over_the_limit_blocks_the_gate_and_collect(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        dd._sizes.clear()
        rv._docs_cache.clear()  # `ready` may have worked the size out already
        _fixed_size(monkeypatch)
        monkeypatch.setattr(dd, "OTHER_ALLOWANCE", 0)
        total = rv.finish_gate(n, "a").docs_bytes
        dd._sizes.clear()
        monkeypatch.setattr(df, "MAX_DOCS_BYTES", total - 7000)
        g = rv.finish_gate(n, "a")
        assert not g.can_finish and any("split the design" in b.lower() for b in g.blockers)
        with pytest.raises(df.TooLarge, match="split the design"):
            fin.collect(fin._ctx(n, "a", None, gate=False))
        await h.rt.stop()

    run(main())


def test_collect_stays_the_exact_stop_when_the_estimate_let_the_gate_pass(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        dd._sizes.clear()
        rv._docs_cache.clear()  # `ready` may have worked the size out already
        monkeypatch.setattr(dd, "encode_webp", lambda path: b"x" * (1 if "-dark" in str(path) else 1000))
        monkeypatch.setattr(dd, "OTHER_ALLOWANCE", 0)  # the estimate leaves out README, index.json and the rest
        total = rv.finish_gate(n, "a").docs_bytes
        dd._sizes.clear()
        monkeypatch.setattr(df, "MAX_DOCS_BYTES", total)
        assert rv.finish_gate(n, "a").can_finish
        with pytest.raises(df.TooLarge):  # the 409 `too_large` of the last click
            fin.collect(fin._ctx(n, "a", None, gate=False))
        await h.rt.stop()

    run(main())


def test_collect_encodes_each_screenshot_once(tmp_path, monkeypatch):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        real = dd.encode_webp
        calls = []
        monkeypatch.setattr(dd, "encode_webp", lambda path: calls.append(path) or real(path))
        fin.collect(fin._ctx(n, "a", None, gate=False))
        assert len(calls) == len(set(calls)) > 0
        await h.rt.stop()

    run(main())


# -- brain notes -----------------------------------------------------------------------------------------------

def test_brain_notes_cover_the_patterns_the_dismissed_findings_and_never_fail_the_finish(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        (design_of(h, n) / ds.PROFILE_JSON).write_text('{"tokens": "tailwind"}')
        seen: list[tuple[str, str]] = []

        def notes(items):
            seen.extend(items)
            return len(items)

        res = await fin.finish(n, request("a"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design, write_notes=notes)
        assert res.notes_written == 3 and res.closed
        titles = [t for t, _ in seen]
        assert any("patterns chosen" in t for t in titles) and any("dismissed" in t for t in titles)
        assert any("profile" in t for t in titles)
        assert any("fine as it is" in b for _, b in seen)
        await h.rt.stop()
        h, studio, rv, fin, n = await ready(tmp_path / "boom")

        def boom(items):
            raise RuntimeError("no vault")

        res = await fin.finish(n, request("a"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design, write_notes=boom)
        assert res.closed and res.notes_written == 0
        await h.rt.stop()

    run(main())


# -- the no-UI path --------------------------------------------------------------------------------------------

NO_UI = "# Rename the setting\n<!-- has-ui: false -->\n\n## Goals\n- Rename it everywhere\n\n## Out of scope\n- Docs\n"


async def no_ui(tmp_path):
    h, studio, n = await parked(tmp_path, approved=False)
    studio.github = h.gh
    studio.approve_brief(n, ApproveBriefRequest(markdown=NO_UI, has_ui=False))
    fin = df.DesignFinisher(dr.DesignReview(db.DesignBuilder(studio)), git=h.git, workflows=["default"], default_workflow="default")
    return h, fin, n


def test_no_ui_goes_from_the_brief_to_tickets_without_a_demo_a_review_or_a_gate(tmp_path):
    async def main():
        h, fin, n = await no_ui(tmp_path)
        prop = await fin.propose(n)
        assert not prop.has_ui and prop.files == ["README.md", "brief.md"]
        assert "Screens and states" not in prop.tickets[0].body and df.MATCH_SENTENCE not in prop.tickets[0].body
        calls = Calls(h.gh)
        res = await fin.finish(n, request("a", docs_pr=False), create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed and res.pr is None and h.gh._state.prs == []
        assert calls.calls[0][0][0].design is None and calls.calls[0][0][0].blocked_by_issues == [n]
        assert h.gh.get_issue(n).state == "closed"  # closed with a note: the tickets are unblocked
        assert h.record(n).status == "succeeded" and h.record(n).pr is None
        await h.rt.stop()

    run(main())


def test_no_ui_can_keep_the_brief_in_the_repo(tmp_path):
    async def main():
        h, fin, n = await no_ui(tmp_path)
        res = await fin.finish(n, request("a", docs_pr=True), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert res.pr is not None and res.closed
        pr = h.gh._state.prs[0]
        subprocess.run(["git", "fetch", "origin", pr.head], cwd=h.root, check=True, capture_output=True)
        files = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", f"origin/{pr.head}"], cwd=h.root, capture_output=True, text=True, check=True,
        ).stdout.split()
        assert f"docs/design/{n}-rename-the-setting/brief.md" in files
        assert not any("/demo/" in f or "/screenshots/" in f for f in files)
        assert h.gh.get_issue(n).state == "open"  # the PR closes it
        await h.rt.stop()

    run(main())


def test_an_unapproved_brief_cannot_be_split(tmp_path):
    async def main():
        h, studio, n = await parked(tmp_path, approved=False)
        fin = df.DesignFinisher(dr.DesignReview(db.DesignBuilder(studio)))
        with pytest.raises(db.BriefNotApproved):
            await fin.propose(n)
        await h.rt.stop()

    run(main())


def test_slugs():
    assert df.slugify("Saved Filters: a page!") == "saved-filters-a-page"
    assert df.slugify("???") == "design" and len(df.slugify("x" * 100)) == 40
    assert StudioBudgetExceeded.status == 402


# -- a state without a screenshot (#530) --------------------------------------------------------------------------


def _state_lines(body: str) -> list[str]:
    section = body.split("## Screens and states", 1)[1].split("\n\n")[1]
    return [ln for ln in section.splitlines() if ln.startswith("- ")]


def test_an_override_lets_finish_pass_and_the_ticket_shows_the_reason_never_a_bare_state(tmp_path, monkeypatch):
    async def unreached(design, option, version, items, out):
        made = await _fake_shooter(design, option, version, items, out)
        for s in made:
            s["reached"] = s["state"] != "Error"
        return made

    monkeypatch.setattr(shots, "SHOOTER", unreached)

    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        with pytest.raises(df.GateBlocked, match="no screenshot: Main screen · Error"):
            await fin.finish(n, request("a"), create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        unlisted = _state_lines((await fin.propose(n)).tickets[0].body)  # no override: the state is not listed
        assert unlisted and not any("Error" in ln for ln in unlisted)
        rv.set_shot_override(n, "a", "Main screen", "Error", "not needed")
        rv.approve_screen(n, "a", ScreenRequest(screen="Main screen"))
        lines = _state_lines((await fin.propose(n)).tickets[0].body)
        assert "- Main screen · Error: no screenshot: not needed" in lines
        assert all("](" in ln or "no screenshot:" in ln for ln in lines)
        await h.rt.stop()

    run(main())


# -- #529: the flow map: every transition between screens belongs to exactly one ticket -------------------------------

FLOW_APP = """(function () {
  function viewMain() { return '<div data-screen="main-screen" data-state="default"><a href="#screen=detail" data-action="nav" data-screen="detail" id="open-detail">Open the item</a></div>'; }
  function viewDetail() { return '<div data-screen="detail" data-state="default"><button id="back" data-action="nav" data-screen="main-screen">Back</button></div>'; }
})();
"""


async def with_flows(tmp_path, **kw):
    """A finish whose demo links Main screen -> Detail and back."""
    h, studio, rv, fin, n = await ready(tmp_path, **kw)
    v1 = design_of(h, n) / "options" / "a" / "v1"
    (v1 / "index.html").write_text("<!doctype html><script src=app.js></script>", encoding="utf-8")
    (v1 / "app.js").write_text(FLOW_APP, encoding="utf-8")
    return h, studio, rv, fin, n


def flow_request(owners: dict[str, list[str]]) -> FinishRequest:
    return FinishRequest(tickets=[
        FinishTicket(key=k, title=f"Ticket {k}", body=f"## Goal\n\nBody {k}\n\n## Screens and states\n\n- Other: state\n", flows=ids) for k, ids in owners.items()
    ])


def test_the_proposal_carries_the_flow_map_and_the_owner_of_the_from_screen_wires_each_transition(tmp_path):
    async def main():
        h, studio, rv, fin, n = await with_flows(tmp_path)
        prop = await fin.propose(n)
        assert [df.flow_title(f) for f in prop.flows] == ["Main screen · Open the item → Detail", "Detail · Back → Main screen"]
        assert [d.flows for d in prop.tickets] == [["f1", "f2"]] and "flows.json" in prop.files
        assert "## Flows this ticket wires" in prop.tickets[0].body
        data = prop.model_dump(by_alias=True)["flows"][0]
        assert data["from"]["screen"] == "Main screen" and data["from"]["element"] == {"selector": "#open-detail", "label": "Open the item"}
        await h.rt.stop()

    run(main())


def test_ticket_body_never_has_a_bare_state_line():
    screens = [SplitScreen(screen="A", state="s1"), SplitScreen(screen="A", state="s2"), SplitScreen(screen="B")]
    shot = {"screen": "A", "state": "s1", "viewport": "360", "theme": "light", "file": "a--s1.png", "reached": True}
    kw = dict(goal="g", acceptance=[], screens=screens, out_of_scope=[], decided=[], design_path="d/", shots=[shot], has_ui=True)
    lines = _state_lines(df.ticket_body(**kw))
    assert lines == ["- A · s1: [360](d/screenshots/360-light/a--s1.png)"]
    lines = _state_lines(df.ticket_body(**kw, overrides={"A::s2": "not needed\nreally", "B::": "static"}))
    assert lines[1:] == ["- A · s2: no screenshot: not needed really", "- B: no screenshot: static"]


def test_default_owners_follow_the_from_screen():
    from mifal.schemas import Flow, SplitDraft, SplitScreen

    def flow(i, frm, to):
        return Flow.model_validate({"id": i, "from": {"screen": frm, "element": {"label": "x"}}, "to": {"screen": to}})

    drafts = [
        SplitDraft(key="a", title="A", screens=[SplitScreen(screen="List")]),
        SplitDraft(key="b", title="B", screens=[SplitScreen(screen="Detail")]),
    ]
    df.default_owners(drafts, [flow("f1", "List", "Detail"), flow("f2", "Detail", "List"), flow("f3", "", "List")])
    assert [d.flows for d in drafts] == [["f1", "f3"], ["f2"]]  # a transition from no known screen goes to the first ticket


# -- #534: tickets whose screens link to each other are built in order --------------------------------------------


def _flow(i, frm, to):
    from mifal.schemas import Flow

    return Flow.model_validate({"id": i, "from": {"screen": frm, "element": {"label": "x"}}, "to": {"screen": to}})


def _ordered(screens: dict[str, str], flows):
    from mifal.schemas import SplitDraft, SplitScreen

    drafts = [SplitDraft(key=k, title=k, screens=[SplitScreen(screen=s)]) for k, s in screens.items()]
    df.default_owners(drafts, flows)
    df.order_by_flows(drafts, flows)
    return {d.key: d for d in drafts}


def test_a_list_and_detail_linking_both_ways_are_ordered_and_the_second_owns_both_directions():
    screens = {"list": "List", "detail": "Detail"}
    # a tie: the earlier ticket (the list) runs second
    got = _ordered(screens, [_flow("f1", "List", "Detail"), _flow("f2", "Detail", "List")])
    assert got["list"].blocked_by == ["detail"] and got["detail"].blocked_by == []
    assert got["list"].flows == ["f1", "f2"] and got["detail"].flows == []
    # more transitions out of the detail: the detail runs second and owns both
    got = _ordered(screens, [_flow("f1", "List", "Detail"), _flow("f2", "Detail", "List"), _flow("f3", "Detail", "List")])
    assert got["detail"].blocked_by == ["list"] and got["list"].blocked_by == []
    assert got["detail"].flows == ["f1", "f2", "f3"] and got["list"].flows == []


def test_a_one_way_link_blocks_the_owner_of_the_link_by_the_target_ticket():
    got = _ordered({"list": "List", "detail": "Detail"}, [_flow("f1", "List", "Detail")])
    assert got["list"].blocked_by == ["detail"] and got["detail"].blocked_by == []
    assert got["list"].flows == ["f1"]


def test_no_blocked_by_between_tickets_whose_screens_do_not_link():
    got = _ordered({"a": "A", "b": "B", "c": "C"}, [_flow("f1", "A", "B")])
    assert got["c"].blocked_by == [] and got["b"].blocked_by == [] and got["a"].blocked_by == ["b"]
    got = _ordered({"a": "A", "b": "B"}, [])
    assert got["a"].blocked_by == [] and got["b"].blocked_by == []


def test_same_ticket_transitions_and_unknown_screens_add_nothing():
    got = _ordered({"a": "A"}, [_flow("f1", "A", "A"), _flow("f2", "", "A"), _flow("f3", "A", "Nowhere")])
    assert got["a"].blocked_by == [] and got["a"].flows == ["f1", "f2", "f3"]


def test_a_cycle_across_three_tickets_drops_the_edge_that_would_close_it():
    got = _ordered({"a": "A", "b": "B", "c": "C"}, [_flow("f1", "A", "B"), _flow("f2", "B", "C"), _flow("f3", "C", "A")])
    # a -> b stays, c -> a is added; b -> c would close the loop and is dropped
    assert got["a"].blocked_by == ["b"] and got["c"].blocked_by == ["a"] and got["b"].blocked_by == []


def test_a_split_with_a_blocked_by_cycle_is_refused():
    with pytest.raises(df.BadSplit, match="cycle"):
        df.check_split([
            FinishTicket(key="a", title="A", body="x", blocked_by=["b"]),
            FinishTicket(key="b", title="B", body="x", blocked_by=["a"]),
        ])


def test_finish_creates_the_blocked_by_link_of_an_ordered_proposal(tmp_path):
    async def main():
        h, studio, rv, fin, n = await with_flows(tmp_path)
        calls = Calls(h.gh)
        req = FinishRequest(tickets=[
            FinishTicket(key="t1", title="List", body="## Goal\n\nx\n\n## Screens and states\n\n- Other: state\n", flows=["f1", "f2"], blocked_by=["t2"]),
            FinishTicket(key="t2", title="Detail", body="## Goal\n\ny\n\n## Screens and states\n\n- Other: state\n"),
        ])
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        first = {t.key: t for t in calls.calls[0][0]}
        assert first["t1"].blocked_by == ["t2"]
        await h.rt.stop()

    run(main())


def test_finish_is_refused_while_a_transition_is_unassigned_and_names_it(tmp_path):
    async def main():
        h, studio, rv, fin, n = await with_flows(tmp_path)
        calls = Calls(h.gh)
        with pytest.raises(df.BadFlows) as err:
            await fin.finish(n, flow_request({"t1": ["f1"]}), create_tickets=calls, end_run=h.rt.finish_design)
        assert err.value.status == 422 and err.value.reason == "bad_flows"
        assert "Detail · Back → Main screen" in str(err.value) and "Open the item" not in str(err.value)
        assert calls.calls == [] and h.gh._state.prs == []  # nothing was made
        await h.rt.stop()

    run(main())


def test_a_transition_wired_by_two_tickets_is_refused_too(tmp_path):
    async def main():
        h, studio, rv, fin, n = await with_flows(tmp_path)
        calls = Calls(h.gh)
        with pytest.raises(df.BadFlows) as err:
            await fin.finish(n, flow_request({"t1": ["f1", "f2"], "t2": ["f2"]}), create_tickets=calls, end_run=h.rt.finish_design)
        assert "Detail · Back → Main screen (t1, t2)" in str(err.value) and calls.calls == []
        with pytest.raises(df.BadFlows, match="unknown transition 'f9'"):
            await fin.finish(n, flow_request({"t1": ["f1", "f2", "f9"]}), create_tickets=calls, end_run=h.rt.finish_design)
        await h.rt.stop()

    run(main())


def test_a_ticket_body_lists_its_transitions_and_the_receiving_screens_ticket_lists_none_of_them(tmp_path):
    async def main():
        h, studio, rv, fin, n = await with_flows(tmp_path)
        calls = Calls(h.gh)
        req = flow_request({"t1": ["f1"], "t2": ["f2"]})
        req.tickets[0].requirements, req.tickets[1].requirements = ["R1", "R2", "R4", "R5"], ["R3", "R6"]
        res = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert res.closed
        by_key = {t.key: t.body for t in calls.calls[0][0]}
        assert "## Flows this ticket wires" in by_key["t1"] and "Main screen · Open the item → Detail (navigate)" in by_key["t1"]
        assert "Clicking Open the item on Main screen opens Detail" in by_key["t1"] and "Back" not in by_key["t1"]
        assert "Clicking Back on Detail returns to Main screen" in by_key["t2"] and "Open the item" not in by_key["t2"]
        pr = next(p for p in h.gh._state.prs if p.number == res.pr.number)
        subprocess.run(["git", "fetch", "origin", pr.head], cwd=h.root, check=True, capture_output=True)
        shown = subprocess.run(
            ["git", "show", f"origin/{pr.head}:docs/design/{n}-settings/flows.json"], cwd=h.root, capture_output=True, text=True, check=True,
        ).stdout
        assert '"from"' in shown and "Open the item" in shown
        await h.rt.stop()

    run(main())


def test_a_brief_with_many_screen_states_still_makes_a_one_ticket_draft():
    """The one-ticket fallback lists every screen x state of the brief: 45 of them failed Finish with a 500."""
    from mifal.schemas.studio import SplitDraft, SplitScreen

    screens = [SplitScreen(screen=f"Screen {i}", state=f"state {j}") for i in range(9) for j in range(5)]
    draft = SplitDraft(key="t1", title="Design", screens=screens)
    assert len(draft.screens) == 45


def test_two_concurrent_finish_calls_make_one_pr_and_the_second_gets_409(tmp_path):
    import asyncio

    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        inside, release = asyncio.Event(), asyncio.Event()

        class Blocking(Calls):
            async def __call__(self, *a):
                inside.set()
                await release.wait()
                return await super().__call__(*a)

        calls = Blocking(h.gh)
        first = asyncio.create_task(fin.finish(n, request("t1"), create_tickets=calls, end_run=h.rt.finish_design))
        await asyncio.wait_for(inside.wait(), 60)
        with pytest.raises(df.FinishInProgress) as err:
            await fin.finish(n, request("t1"), create_tickets=calls, end_run=h.rt.finish_design)
        assert err.value.status == 409
        release.set()
        res = await first
        assert res.closed and res.pr is not None
        assert len(h.gh._state.prs) == 1 and len(calls.calls) == 1
        assert n not in df._FINISHING  # released: a retry is allowed
        await h.rt.stop()

    run(main())


def test_the_finish_guard_is_released_after_an_error(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)

        async def boom(*a):
            raise RuntimeError("GitHub is down")

        with pytest.raises(RuntimeError):
            await fin.finish(n, request("t1"), create_tickets=boom, end_run=h.rt.finish_design)
        assert n not in df._FINISHING
        await h.rt.stop()

    run(main())


# -- #1060: each ticket states the layout of its screens in words ----------------------------------------------------

def test_a_ticket_body_has_a_layout_for_each_screen_at_both_sizes():
    screens = [SplitScreen(screen="Main screen", state="Empty"), SplitScreen(screen="Main screen", state="Error"), SplitScreen(screen="Detail")]
    layout = [{"screen": "Main screen", "surface": "full-window page", "desktop": "two columns", "phone": "one list"}]
    body = df.ticket_body(
        goal="g", acceptance=[], screens=screens, out_of_scope=[], decided=[], design_path="docs/design/1-x/", shots=[],
        has_ui=True, layout=layout,
    )
    found = df.layout_of(body)
    assert list(found) == ["main screen", "detail"] and body.count("### Main screen") == 1
    assert found["main screen"] == {"surface": "full-window page", "desktop": "two columns", "phone": "one list"}
    assert found["detail"]["desktop"].startswith("TODO") and found["detail"]["phone"].startswith("TODO")  # stand-ins


def test_check_layout_names_the_missing_screen_and_viewport_and_a_coder_decides_surface():
    names = ["Main screen", "Detail"]
    ok = (
        "## Screens and states\n\n- Main screen: x\n- Detail · Error: y\n\n## Layout\n\n### Main screen\n- Surface (design decision): modal\n"
        "- Desktop: a\n- Phone (360): b\n\n### Detail\n- Desktop: c\n- Phone (360): d\n"
    )
    df.check_layout([FinishTicket(key="t1", title="t", body=ok)], names)
    with pytest.raises(df.BadLayout, match="'Detail' has no Phone \\(360\\) layout") as err:
        df.check_layout([FinishTicket(key="t1", title="t", body=ok.replace("- Phone (360): d", f"- Phone (360): {df.LAYOUT_TODO}"))], names)
    assert err.value.status == 422 and err.value.reason == "bad_layout"
    with pytest.raises(df.BadLayout, match="no Layout for 'Detail'"):
        df.check_layout([FinishTicket(key="t1", title="t", body=ok.split("### Detail")[0])], names)
    with pytest.raises(df.BadLayout, match="design decision, not the coder's"):
        df.check_layout([FinishTicket(key="t1", title="t", body=ok.replace("Surface (design decision): modal", "Surface: Coder decides"))], names)
    df.check_layout([FinishTicket(key="t2", title="t", body="## Goal\n\nbackend only\n")], names)  # owns no screen: none needed


def test_the_proposal_carries_the_agents_layout_and_finish_refuses_a_ticket_without_one(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        body = prop.tickets[0].body
        assert "## Layout" in body and "- Desktop: Main screen: one column" in body and "- Phone (360): Detail: a single list" in body
        assert "Surface (design decision): full-window page" in body
        job = next(j for j in h.record(n).studio_jobs if j.kind == "split")
        prompt = (design_of(h, n) / job.prompt_file).read_text()
        assert "## Screenshots" in prompt and "`layout`" in prompt and "never `Coder decides`" in prompt
        calls = Calls(h.gh)
        with pytest.raises(df.BadLayout) as err:
            bad = body.replace("- Desktop: Detail: one column, header on top, content scrolls", f"- Desktop: {df.LAYOUT_TODO}")
            await fin.finish(n, FinishRequest(tickets=[FinishTicket(key="t1", title="T", body=bad)]), create_tickets=calls, end_run=h.rt.finish_design)
        assert "'Detail' has no Desktop layout" in str(err.value) and calls.calls == [] and h.gh._state.prs == []
        done = await fin.finish(n, FinishRequest(tickets=[FinishTicket(key="t1", title="T", body=body)]), create_tickets=calls, end_run=h.rt.finish_design)
        assert done.closed
        await h.rt.stop()

    run(main())


def test_without_a_layout_from_the_agent_the_stand_ins_stop_finish(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF + "\nThe design is [fake:no-layout].\n")
        prop = await fin.propose(n)
        assert f"- Desktop: {df.LAYOUT_TODO}" in prop.tickets[0].body
        with pytest.raises(df.BadLayout):
            await fin.finish(
                n, FinishRequest(tickets=[FinishTicket(key="t1", title="T", body=prop.tickets[0].body)]),
                create_tickets=Calls(h.gh), end_run=h.rt.finish_design,
            )
        await h.rt.stop()

    run(main())


def _brief_1014():
    from pathlib import Path

    from mifal.design_brief import parse_brief_markdown

    path = next((Path(__file__).resolve().parents[2] / "docs" / "design").glob("1014-*/brief.md"))
    return parse_brief_markdown(path.read_text(encoding="utf-8"))


def test_design_1014s_screens_each_get_a_desktop_and_a_phone_layout_and_check_layout_names_a_gap():
    brief = _brief_1014()
    names = [s.name for s in brief.screens]
    assert len(names) >= 3
    screens = [SplitScreen(screen=s.name, state=st) for s in brief.screens for st in (s.states or [""])]
    layout = [
        {"screen": n, "surface": "full-window page", "desktop": f"{n}: columns side by side", "phone": f"{n}: one list"}
        for n in names
    ]
    body = df.ticket_body(
        goal="g", acceptance=[], screens=screens, out_of_scope=[], decided=[], design_path="docs/design/1014-x/",
        shots=[{"screen": s.screen, "state": s.state, "viewport": "desktop", "theme": "light", "file": "a.png"} for s in screens],
        has_ui=True, layout=layout,
    )
    found = df.layout_of(body)
    assert set(found) == {" ".join(n.split()).lower() for n in names}
    df.check_layout([FinishTicket(key="t1", title="t", body=body)], names)  # every screen, both sizes
    gap = names[-1]
    bad = body.replace(f"- Phone (360): {gap}: one list", "- Phone (360): ")
    assert bad != body
    with pytest.raises(df.BadLayout, match=f"'{gap}' has no Phone"):
        df.check_layout([FinishTicket(key="t1", title="t", body=bad)], names)
    cut = body.split(f"### {gap}")[0]
    with pytest.raises(df.BadLayout, match=f"no Layout for '{gap}'"):
        df.check_layout([FinishTicket(key="t1", title="t", body=cut)], names)


# -- the split is checked against the brief (#1150) ------------------------------------------------------------

BRIEF_STATES = (
    "# Ideas\n<!-- has-ui: true -->\n\n## Goals\n- Grow ideas\n\n## Screens\n"
    "- **Ideas page**: the list\n  - Empty\n  - Idea: the card kept as a Spark idea\n  - Idea + run: the card with a run\n"
    "  - Filtered, grouped\n- **Detail**: one item\n\n## Constraints\n- Mobile\n"
)
IDEAS = ["Empty", "Idea: the card kept as a Spark idea", "Idea + run: the card with a run", "Filtered, grouped"]


def _brief_screens(spec: dict[str, list[str]]):
    from types import SimpleNamespace

    return [SimpleNamespace(name=n, states=s) for n, s in spec.items()]


def _pairs(screens):
    return [(s.screen, s.state) for s in screens]


def test_a_joined_list_of_states_is_split_into_the_real_ones_and_said():
    brief = _brief_screens({"Ideas page": ["Empty", "A few", "Filtered"], "Detail": ["Open"]})
    out, warnings = df.normalize_screens(
        brief, [SplitScreen(screen="Ideas page", state="Empty, A few; Filtered"), SplitScreen(screen="Detail", state="Open")],
    )
    assert _pairs(out) == [("Ideas page", "Empty"), ("Ideas page", "A few"), ("Ideas page", "Filtered"), ("Detail", "Open")]
    assert "3 joined states split" in warnings


def test_a_state_with_a_comma_in_its_name_is_matched_whole():
    brief = _brief_screens({"Ideas page": ["Filtered, grouped", "Empty"]})
    out, warnings = df.normalize_screens(brief, [SplitScreen(screen="Ideas page", state="Filtered, grouped")])
    assert _pairs(out) == [("Ideas page", "Filtered, grouped")] and warnings == []


def test_a_shortened_state_is_read_as_the_one_it_prefixes_before_a_colon():
    brief = _brief_screens({"Ideas page": IDEAS})
    out, warnings = df.normalize_screens(brief, [SplitScreen(screen="Ideas page", state="Idea")])
    assert _pairs(out) == [("Ideas page", IDEAS[1])]
    assert any("'Idea' read as" in w for w in warnings)


def test_a_short_name_that_prefixes_two_states_equally_is_dropped_with_a_warning():
    brief = _brief_screens({"Ideas page": ["Idea one", "Idea two"]})
    out, warnings = df.normalize_screens(brief, [SplitScreen(screen="Ideas page", state="Idea")])
    assert out == [] and any("more than one" in w for w in warnings)


def test_an_unknown_entry_is_dropped_and_an_empty_state_means_every_state():
    brief = _brief_screens({"Ideas page": ["Empty", "Full"], "Plain": []})
    out, warnings = df.normalize_screens(brief, [
        SplitScreen(screen="Ideas page", state=""), SplitScreen(screen="Ideas page", state="Nope"),
        SplitScreen(screen="Ghost", state="x"), SplitScreen(screen="Plain", state="whatever"),
    ])
    assert _pairs(out) == [("Ideas page", "Empty"), ("Ideas page", "Full"), ("Plain", "")]
    assert len(warnings) == 2


def test_a_state_no_ticket_lists_goes_to_the_ticket_owning_most_of_its_screen():
    brief = _brief_screens({"Ideas page": ["a", "b", "c", "d"], "Detail": ["x"]})
    owned = [
        ("t1", [SplitScreen(screen="Ideas page", state="a")]),
        ("t2", [SplitScreen(screen="Ideas page", state="b"), SplitScreen(screen="Ideas page", state="c")]),
    ]
    warnings = df.assign_unowned(brief, owned)
    assert ("Ideas page", "d") in _pairs(owned[1][1]) and ("Detail", "x") not in _pairs(owned[0][1] + owned[1][1])
    assert warnings == ["1 state had no ticket: added to t2"]


def test_the_split_prompt_names_each_screens_exact_states(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF_STATES)
        prompt = fin._split_prompt(fin._ctx(n, "a", None, gate=False))
        for st in IDEAS:
            assert f"  - {st}" in prompt
        assert "one entry per state" in prompt
        await h.rt.stop()

    run(main())


def test_joined_states_of_the_agent_give_one_entry_per_state_and_every_body_lists_them(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF_STATES)
        c = fin._ctx(n, "a", None, gate=False)
        lay = lambda name: {"screen": name, "surface": "page", "desktop": "two columns", "phone": "one column"}  # noqa: E731
        structured = {"tickets": [
            {"title": "Ideas", "goal": "g", "layout": [lay("Ideas page"), lay("Detail")], "screens": [
                {"screen": "Ideas page", "state": ", ".join(IDEAS[:2]) + "; " + IDEAS[3]},
                {"screen": "Detail", "state": ""},
            ]},
            {"title": "Runs", "goal": "g", "screens": [{"screen": "Ideas page", "state": "Idea + run"}]},
        ]}
        warnings: list[str] = []
        drafts = fin._drafts_from(c, structured, warnings)
        got = {(s.screen, s.state) for d in drafts for s in d.screens}
        assert {("Ideas page", st) for st in IDEAS} <= got
        assert any("joined states split" in w for w in warnings)
        for st in (IDEAS[0], IDEAS[1], IDEAS[3]):
            assert f"- Ideas page / {st}" in drafts[0].body or st in drafts[0].body
        assert "See the screenshots in the design folder" not in drafts[0].body
        sent = [FinishTicket(key=d.key, title=d.title, body=d.body) for d in drafts]
        df.check_states(sent)
        names = [s.name for s in c.brief.screens]
        df.check_layout(sent, names)  # the real screens are seen and laid out
        cut = [sent[0].model_copy(update={"body": sent[0].body.replace("- Phone (360): one column", f"- Phone (360): {df.LAYOUT_TODO}", 1)}), *sent[1:]]
        with pytest.raises(df.BadLayout, match="layout"):
            df.check_layout(cut, names)  # proves check_layout checks something here
        await h.rt.stop()

    run(main())


def test_a_state_no_draft_lists_ends_up_in_the_draft_owning_most_of_the_screen(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF_STATES)
        c = fin._ctx(n, "a", None, gate=False)
        structured = {"tickets": [
            {"title": "A", "screens": [{"screen": "Ideas page", "state": IDEAS[0]}]},
            {"title": "B", "screens": [{"screen": "Ideas page", "state": IDEAS[1]}, {"screen": "Ideas page", "state": IDEAS[2]}]},
        ]}
        warnings: list[str] = []
        drafts = fin._drafts_from(c, structured, warnings)
        assert ("Ideas page", IDEAS[3]) in [(s.screen, s.state) for s in drafts[1].screens]
        assert "1 state had no ticket: added to t2" in warnings
        await h.rt.stop()

    run(main())


def test_a_ui_ticket_without_a_state_line_is_refused_naming_it(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        calls = Calls(h.gh)
        with pytest.raises(df.BadSplit, match="ticket 'only'"):
            await fin.finish(
                n, FinishRequest(tickets=[FinishTicket(key="only", title="T", body="## Goal\n\nx\n")]),
                create_tickets=calls, end_run=h.rt.finish_design,
            )
        assert calls.calls == []
        await h.rt.stop()

    run(main())


def test_the_design_folder_line_is_only_for_a_brief_without_states():
    kw = dict(goal="g", acceptance=[], out_of_scope=[], decided=[], design_path="docs/design/1-x/", shots=[], has_ui=True)
    plain = df.ticket_body(screens=[SplitScreen(screen="Main", state="")], brief_has_states=False, **kw)
    assert "See the screenshots in the design folder." in plain
    lost = df.ticket_body(screens=[], brief_has_states=True, **kw)
    assert "See the screenshots in the design folder." not in lost


def test_the_proposal_is_saved_and_fetched_again_without_the_agent_and_finish_keeps_the_tickets(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        splits = lambda: [j for j in h.record(n).studio_jobs if j.kind == "split"]  # noqa: E731
        before = len(splits())
        saved = fin.saved_split(n, "a", None)
        assert saved is not None and [t.body for t in saved.tickets] == [t.body for t in prop.tickets]
        assert len(splits()) == before
        assert fin.saved_split(n, "a", "v999") is None and fin.saved_split(n, "b", None) is None
        body = prop.tickets[0].body
        await fin.finish(
            n, FinishRequest(tickets=[FinishTicket(key="t1", title="T", body=body)]),
            create_tickets=Calls(h.gh), end_run=h.rt.finish_design,
        )
        kept = json.loads((design_of(h, n) / df.FINISH_JSON).read_text())
        assert kept["tickets"][0]["body"] == body
        await h.rt.stop()

    run(main())

def test_the_saved_split_route_returns_the_proposal_and_404s_for_another_version(tmp_path, monkeypatch):
    from mifal.api import design_routes
    from mifal.api.deps import ApiError

    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        monkeypatch.setattr(design_routes, "_finisher", lambda request: fin)
        got = await design_routes.saved_split(n, None, "a", None)
        assert [t.body for t in got.tickets] == [t.body for t in prop.tickets]
        with pytest.raises(ApiError) as err:
            await design_routes.saved_split(n, None, "a", "v999")
        assert err.value.status == 404 and err.value.body["reason"] == "split_not_found"
        await h.rt.stop()

    run(main())


# --- a screen shared by tickets is laid out once (#1140) ---

def _entry(screen="The brief", desktop="two columns", phone="one list", surface="full-window page"):
    return {"screen": screen, "surface": surface, "desktop": desktop, "phone": phone}


def _bodies(*tickets):
    """tickets: (key, [(screen, state)], layout) -> the ticket bodies the split makes."""
    items = [(k, [SplitScreen(screen=s, state=st) for s, st in scr], lay) for k, scr, lay in tickets]
    shared = df.share_layouts(items)
    return [
        FinishTicket(key=k, title="t", body=df.ticket_body(
            goal="g", acceptance=[], screens=scr, out_of_scope=[], decided=[], design_path="docs/design/x/",
            shots=[], has_ui=True, layout=lay,
            overrides={f"{sc.screen}::{sc.state}": "fixture" for sc in scr},
        ))
        for (k, scr, _), lay in zip(items, shared)
    ]


THREE = [("The brief", "first version"), ("The brief", "version history and compare"), ("The brief", "edited by you")]


def test_a_ticket_that_shares_a_screen_takes_the_layout_of_the_ticket_that_has_one():
    t3, t4 = _bodies(("T3", THREE, [_entry()]), ("T4", [("The brief", "updated after a grill")], []))
    found = df.layout_of(t4.body)["the brief"]
    assert found == {"surface": "full-window page", "desktop": "two columns", "phone": "one list"}
    assert "### The brief\n- From: T3 (same screen)\n" in t4.body and "From:" not in t3.body
    df.check_layout([t3, t4], ["The brief"])


def test_a_tickets_own_entry_wins_and_has_no_from_line():
    _, t4 = _bodies(("T3", THREE, [_entry()]), ("T4", [("The brief", "x")], [_entry(desktop="mine", phone="mine too")]))
    assert df.layout_of(t4.body)["the brief"]["desktop"] == "mine" and "From:" not in t4.body


def test_the_source_owning_most_states_wins_and_on_a_tie_the_earlier_ticket():
    one = [("The brief", "a")]
    t = _bodies(
        ("T1", one, [_entry(desktop="d1", phone="p1")]), ("T2", THREE, [_entry(desktop="d2", phone="p2")]),
        ("T3", one, []),
    )[2]
    assert "From: T2 (same screen)" in t.body and df.layout_of(t.body)["the brief"]["desktop"] == "d2"
    t = _bodies(
        ("T1", one, [_entry(desktop="d1", phone="p1")]), ("T2", one, [_entry(desktop="d2", phone="p2")]),
        ("T3", one, []),
    )[2]
    assert "From: T1 (same screen)" in t.body


def test_with_no_usable_source_the_todo_lines_stay_and_check_layout_names_the_screen():
    partial = {"screen": "The brief", "desktop": "only desktop"}
    t3, t4 = _bodies(("T3", THREE, [partial]), ("T4", [("The brief", "x")], []))
    assert "From:" not in t4.body and df.LAYOUT_TODO in t4.body
    with pytest.raises(df.BadLayout, match="'The brief' has no Phone"):
        df.check_layout([t3, t4], ["The brief"])
    with pytest.raises(df.BadLayout, match="ticket 'T4'"):
        df.check_layout([t4], ["The brief"])


def test_screen_names_match_ignoring_case_and_spaces():
    _, t4 = _bodies(("T3", THREE, [_entry(screen="the  BRIEF")]), ("T4", [("The brief", "x")], []))
    assert "From: T3 (same screen)" in t4.body


def test_layout_of_ignores_the_from_line():
    body = "## Layout\n\n### The brief\n- From: T3 (same screen)\n- Surface (design decision): page\n- Desktop: a\n- Phone (360): b\n"
    assert df.layout_of(body) == {"the brief": {"surface": "page", "desktop": "a", "phone": "b"}}


# -- big designs, backend tickets, the issue's own split (#1221) ---------------------------------------------

EIGHT = "\n".join(f"- Build ticket {i}" for i in range(1, 9))


def _issue_body(h, n: int, body: str) -> None:
    h.gh._issue(h.gh._state, n).body = body


@pytest.mark.parametrize("heading", ["## At Finish", "### Build tickets"])
def test_the_issues_own_split_guides_the_proposal_and_a_difference_is_a_warning(tmp_path, heading):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path, brief=BRIEF + "\n## Open questions\n- [fake:differ]\n")
        _issue_body(h, n, f"Intro\n\n{heading}\n\n{EIGHT}\n\n## Out of scope\n\n- Not this\n")
        studio._bodies.clear()
        prop = await fin.propose(n)
        assert len(prop.tickets) == 8 and not prop.fallback
        assert [t.backend for t in prop.tickets] == [False] + [True] * 7
        assert all(not t.screens and "## Screens and states" not in t.body for t in prop.tickets[1:])
        assert "differs from the issue's split: merged two items" in prop.warnings
        job = next(j for j in h.record(n).studio_jobs if j.kind == "split")
        prompt = (design_of(h, n) / job.prompt_file).read_text()
        assert "own split (guidance)" in prompt and "- Build ticket 8" in prompt and "Not this" not in prompt
        await h.rt.stop()

    run(main())


def test_without_a_section_in_the_issue_the_prompt_has_no_guidance(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        _issue_body(h, n, "Just a description")
        studio._bodies.clear()
        await fin.propose(n)
        job = next(j for j in h.record(n).studio_jobs if j.kind == "split")
        assert "(guidance)" not in (design_of(h, n) / job.prompt_file).read_text()
        await h.rt.stop()

    run(main())


def test_finish_section():
    assert df.finish_section("") == "" and df.finish_section("# Title\n\ntext") == ""
    assert df.finish_section("# A\n\n## At Finish\n\n- one\n- two\n\n## Next\n\nx") == "- one\n- two"
    assert df.finish_section("### build tickets\n- a\n#### Sub\n- b\n### Other\n- c") == "- a\n#### Sub\n- b"
    assert df.finish_section("## At Finish\n- last") == "- last"


def test_more_than_six_tickets_are_kept_up_to_twenty_and_the_rest_cut_with_a_warning(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        c = fin._ctx(n, "a", None, gate=False)
        for count, kept in ((7, 7), (20, 20), (21, 20)):
            warnings: list[str] = []
            drafts = fin._drafts_from(c, {"tickets": [{"title": f"T{i}", "goal": "g", "backend": True} for i in range(count)]}, warnings)
            assert len(drafts) == kept
            assert (f"1 tickets cut (at most {df.MAX_TICKETS})" in warnings) == (count > kept)
        await h.rt.stop()

    run(main())
    assert df.MAX_TICKETS == 20
    tickets = [FinishTicket(key=f"t{i}", title="T") for i in range(21)]
    FinishRequest(tickets=tickets[:20])
    with pytest.raises(ValueError):
        FinishRequest(tickets=tickets)


def _drafts_for(fin, n):
    c = fin._ctx(n, "a", None, gate=False)
    return fin, c


def test_a_backend_ticket_with_no_screen_passes_finish_and_a_ui_ticket_without_a_state_line_is_still_refused(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        ui = prop.tickets[0]
        back = FinishTicket(key="t2", title="Store", body="## Goal\n\nA store.\n\nBackend: no screen.", backend=True)
        calls = Calls(h.gh)
        req = FinishRequest(tickets=[FinishTicket(key="t1", title="UI", body=ui.body), back])
        done = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert done.closed
        await h.rt.stop()

        h, studio, rv, fin, n = await ready(tmp_path / "bad")
        bare = FinishTicket(key="t2", title="Bare", body="## Goal\n\nNo state lines.")
        req = FinishRequest(tickets=[FinishTicket(key="t1", title="UI", body=ui.body), bare])
        with pytest.raises(df.BadSplit) as err:
            await fin.finish(n, req, create_tickets=Calls(h.gh), end_run=h.rt.finish_design)
        assert "'t2' has no state line" in str(err.value)
        await h.rt.stop()

    run(main())


def test_a_backend_ticket_lists_no_screen_and_wires_no_transition():
    ok = FinishTicket(key="t1", title="X", body="Backend: no screen.", backend=True)
    df.check_split([ok])
    df.check_states([ok])
    df.check_layout([ok], ["Main screen"])
    for bad in (
        ok.model_copy(update={"body": "## Screens and states\n\n- Main screen: x"}),
        ok.model_copy(update={"flows": ["f1"]}),
    ):
        with pytest.raises(df.BadSplit):
            df.check_split([bad])


def test_default_owners_never_give_a_transition_to_a_backend_ticket():
    from mifal.schemas import SplitDraft, SplitScreen

    drafts = [
        SplitDraft(key="t1", title="Store", backend=True),
        SplitDraft(key="t2", title="UI", screens=[SplitScreen(screen="A", state="")]),
    ]
    flows = [_flow("f1", "A", "B"), _flow("f2", "Z", "A")]
    df.default_owners(drafts, flows)
    assert drafts[0].flows == [] and drafts[1].flows == ["f1", "f2"]
    df.order_by_flows(drafts, flows)
    assert drafts[0].blocked_by == []


def test_a_ticket_added_in_the_editor_is_created_with_its_blocked_by_links(tmp_path):
    async def main():
        h, studio, rv, fin, n = await ready(tmp_path)
        prop = await fin.propose(n)
        extra = FinishTicket(key="t2", title="Runner", body="Backend: no screen.", backend=True, blocked_by=["t1"])
        req = FinishRequest(tickets=[FinishTicket(key="t1", title="UI", body=prop.tickets[0].body), extra])
        calls = Calls(h.gh)
        done = await fin.finish(n, req, create_tickets=calls, end_run=h.rt.finish_design)
        assert done.closed
        made = {t.key: t for call in calls.calls for t in call[0]}
        assert made["t2"].blocked_by == ["t1"] and n in made["t2"].blocked_by_issues
        await h.rt.stop()

    run(main())
