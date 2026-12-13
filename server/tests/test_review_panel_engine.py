"""The panel rule in a run (#739): a small low-risk site change skips Code and Security; a server change runs all five."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness


def run(coro):
    return asyncio.run(coro)


def coder(*paths: str, text: str = "") -> dict:
    return {"match": {"role": "coder"}, "text": "Done.", "edits": [{"path": p, "content": text or f"{p}\n"} for p in paths]}


def reviewers(h: Harness, n: int) -> dict[str, tuple[str, str]]:
    rec = h.record(n)
    return {s.node_name: (s.status, s.summary or "") for s in rec.steps if s.role == "reviewer"}


def test_a_small_site_change_skips_code_and_security_and_runs_the_rest(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[coder("public/index.html", "docs/site.md")], panel=True)
        await h.rt.start()
        n = h.issue("Phone nav")
        await h.run_to_idle()
        got = reviewers(h, n)
        assert got["Security review"] == ("skipped", "small low-risk site change: security review not needed")
        assert got["Code review"][0] == "skipped" and "code review not needed" in got["Code review"][1]
        assert {k for k, (st, _) in got.items() if st == "succeeded"} >= {"UI review", "UX review", "Docs review"}
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_a_server_change_runs_all_five(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[coder("server/src/mifal/x.py", "public/index.html")], panel=True)
        await h.rt.start()
        n = h.issue("Server too")
        await h.run_to_idle()
        got = reviewers(h, n)
        five = {k: v for k, v in got.items() if k in ("Code review", "UI review", "UX review", "Security review", "Docs review")}
        assert len(five) == 5 and all(st == "succeeded" for st, _ in five.values()), got
        await h.rt.stop()

    run(main())


def test_a_review_label_runs_the_reviewer_anyway(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[coder("public/index.html")], panel=True)
        await h.rt.start()
        n = h.issue("Phone nav", labels=("mifal:ready", "review:security"))
        await h.run_to_idle()
        got = reviewers(h, n)
        assert got["Security review"][0] == "succeeded" and got["Code review"][0] == "skipped"
        await h.rt.stop()

    run(main())
