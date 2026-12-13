"""Issue #249: "Where to look". The Coder's handover, the lists the runtime computes from the diff, the PR text and the
reviewers' brief. Fake GitHub and fake agents only; tests never touch ~/.mifal."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

from engine_stubs import Harness
from test_issue_changes import PAD, Spy

from mifal.runtime.where_to_look import (
    INSIDE_PLAN, MARK_END, MARK_START, build_where_to_look, covers, is_shared, is_test_file, parse_handoff,
    render_markdown, replace_block,
)
from mifal.schemas import RunRecord, WhereToLook
from mifal.schemas.runs import RoundNotes
from mifal.vcs.git import GitCli


def run(coro):
    return asyncio.run(coro)


# ---- the handover ------------------------------------------------------------------------


def block(payload: str) -> str:
    return f"Done.\n\n```mifal-handoff\n{payload}\n```\n"


def test_parse_handoff_reads_the_two_lists():
    h = parse_handoff(block(json.dumps({"deviations": ["Used a set  here"], "unsure": ["the cache"]})))
    assert h is not None and h.deviations == ["Used a set here"] and h.unsure == ["the cache"]
    assert parse_handoff(block('{"unsure": ["x"]}')).deviations == []  # each list is optional


def test_parse_handoff_never_raises_on_a_broken_or_missing_block():
    for text in (
        "", "No block here.", block("{not json"), block("[1, 2]"), block('{"deviations": "a string"}'),
        block('{"deviations": [1, 2]}'), block("{}"), block('{"deviations": []}'), "```mifal-handoff\n{\"unsure\": [\"x\"]}",
    ):
        assert parse_handoff(text) is None, text


def test_parse_handoff_caps_the_lists():
    h = parse_handoff(block(json.dumps({"deviations": [f"d{i}" for i in range(50)], "unsure": ["u" * 5000]})))
    assert h is not None and len(h.deviations) == 12 and len(h.unsure[0]) == 400


def test_parse_handoff_reads_stubs_and_drops_bad_ones():
    good = {"file": "a.py", "line": 3, "waits_on": 12, "what": "swap  it"}
    bad = [{"file": "a.py"}, {"file": "", "waits_on": 1, "what": "x"}, {"file": "a", "waits_on": "no", "what": "x"},
           {"file": "a", "waits_on": 0, "what": "x"}, {"file": "a", "waits_on": True, "what": "x"}, "str"]
    h = parse_handoff(block(json.dumps({"stubs": [*bad, good, {"file": "b.py", "waits_on": "#7", "what": "y", "line": "x"}]})))
    assert h is not None and h.deviations == [] and h.unsure == []
    assert [(s.file, s.line, s.waits_on, s.what) for s in h.stubs] == [("a.py", 3, 12, "swap it"), ("b.py", None, 7, "y")]
    assert parse_handoff(block(json.dumps({"stubs": bad}))) is None  # nothing usable
    assert parse_handoff(block('{"stubs": "x", "unsure": ["u"]}')).stubs == []  # not a list


# ---- the computed lists --------------------------------------------------------------------


def test_covers_paths_directories_and_globs():
    assert covers(["server/src/a.py"], "server/src/a.py")
    assert covers(["server/src/"], "server/src/a/b.py") and covers(["server/src"], "server/src/a/b.py")
    assert covers(["web/src/**/*.tsx"], "web/src/features/x/Y.tsx") and covers(["web/src/**/*.tsx"], "web/src/Y.tsx")
    assert covers(["*.md"], "docs/a.md") and covers(["./docs/*.md"], "docs/a.md")
    assert not covers(["web/src/*.tsx"], "web/src/features/Y.tsx")
    assert not covers(["server/src/a.py"], "server/src/b.py") and not covers([], "a") and not covers(["README.md"], "docs/README.md")


def test_shared_files_and_test_files():
    for p in (".github/workflows/ci.yml", "pyproject.toml", "web/package.json", "web/package-lock.json", "uv.lock",
              "requirements-dev.txt", "go.mod"):
        assert is_shared(p), p
    assert not is_shared("server/src/a.py") and is_shared("config/shared.yaml", ["config/*.yaml"])
    for p in ("tests/a.py", "server/tests/x.py", "test_a.py", "a_test.go", "web/src/A.test.tsx", "b.spec.ts", "web/e2e/a.ts"):
        assert is_test_file(p), p
    assert not is_test_file("server/src/latest.py")


def test_build_lists_the_three_groups():
    ns = [("M", "server/a.py", None), ("M", "docs/x.md", None), ("M", "uv.lock", None), ("D", "tests/test_old.py", None),
          ("R", "tests/test_new.py", "tests/test_prev.py"), ("D", "server/dead.py", None)]
    w = build_where_to_look(["server/a.py", "tests/"], ns, [], [], "03-coder")
    assert w.outside_plan == ["docs/x.md", "uv.lock", "server/dead.py"]
    assert w.shared == ["uv.lock"]
    assert [(t.path, t.status, t.old_path) for t in w.tests_removed] == [
        ("tests/test_old.py", "D", None), ("tests/test_new.py", "R", "tests/test_prev.py")]
    assert build_where_to_look(None, ns, [], [], None).outside_plan is None


def test_changed_name_status_reads_renames_and_deletes(tmp_path: Path):
    def sh(*a: str) -> None:
        subprocess.run(a, cwd=tmp_path, check=True, capture_output=True)
    sh("git", "init", "-b", "main")
    sh("git", "config", "user.email", "t@example.com")
    sh("git", "config", "user.name", "T")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert 1 == 1\n" * 5)
    (tmp_path / "tests" / "test_b.py").write_text("def test_b():\n    assert 2 == 2\n" * 5)
    sh("git", "add", "-A")
    sh("git", "commit", "-m", "init")
    sh("git", "checkout", "-b", "topic")
    (tmp_path / "tests" / "test_a.py").unlink()
    sh("git", "mv", "tests/test_b.py", "tests/test_c.py")
    (tmp_path / "new.py").write_text("x = 1\n")
    sh("git", "add", "-A")
    sh("git", "commit", "-m", "change")
    got = GitCli(tmp_path).changed_name_status(tmp_path, "main")
    assert sorted(got) == sorted([("D", "tests/test_a.py", None), ("R", "tests/test_c.py", "tests/test_b.py"), ("A", "new.py", None)])


# ---- the text --------------------------------------------------------------------------


def test_markdown_for_an_empty_block_is_one_line():
    md = render_markdown(WhereToLook(outside_plan=[]))
    assert md.startswith(MARK_START) and md.rstrip().endswith(MARK_END) and INSIDE_PLAN in md
    assert "named no files" in render_markdown(WhereToLook(outside_plan=None)) and INSIDE_PLAN not in render_markdown(WhereToLook())


def test_markdown_lists_everything_and_keeps_rounds():
    from mifal.schemas.runs import TestChange
    w = WhereToLook(
        outside_plan=["a.py"], shared=["uv.lock"], tests_removed=[TestChange(path="t.py", status="D")],
        rounds=[RoundNotes(round=1, step="03", deviations=["d1"], unsure=["u1"]), RoundNotes(round=2, step="07", deviations=["d2"])],
    )
    md = render_markdown(w, markers=False)
    assert MARK_START not in md
    for want in ("`a.py`", "`uv.lock`", "`t.py` (deleted)", "Round 1: d1", "Round 2: d2", "Round 1: u1"):
        assert want in md, want


def test_markdown_lists_the_declared_stubs_and_a_stub_only_round_is_not_quiet():
    from mifal.schemas.stubs import Stub
    stub = Stub(file="web/src/lib/repo.ts", line=12, waits_on=504, what="switch to the list route")
    md = render_markdown(WhereToLook(outside_plan=[], rounds=[RoundNotes(round=1, step="03", stubs=[stub])]), markers=False)
    assert "**Declared stubs**" in md and "`web/src/lib/repo.ts:12` waits on #504: switch to the list route" in md
    assert INSIDE_PLAN not in md


def test_replace_block_keeps_the_rest_of_the_body():
    old = f"Closes #3\n\n{render_markdown(WhereToLook(outside_plan=['a.py']))}\n## Plan\n\nMine, edited.\n"
    new = replace_block(old, render_markdown(WhereToLook(outside_plan=[])))
    assert INSIDE_PLAN in new and "`a.py`" not in new and "Mine, edited." in new and new.count(MARK_START) == 1
    bare = replace_block("Closes #3\n\n## Plan\n", render_markdown(WhereToLook(outside_plan=[])))
    assert bare.startswith("Closes #3\n\n" + MARK_START) and "## Plan" in bare


def test_an_old_run_record_loads_without_a_block():
    rec = RunRecord(ticket="1", seq=1, kind="issue", created_at="2026-01-01T00:00:00Z")
    assert rec.where_to_look is None
    assert RunRecord.model_validate_json(rec.model_dump_json(exclude={"where_to_look"})).where_to_look is None


# ---- the engine ----------------------------------------------------------------------------


def planner(files: list[str] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"plan_md": "## Brief" + PAD, "risk": {"level": "low", "note": ""}, "next": "code"}
    if files is not None:
        out["files"] = files
    return {"match": {"role": "planner"}, "structured": out}


def coder(text: str, *paths: str, attempt: int | None = None) -> dict[str, Any]:
    match: dict[str, Any] = {"role": "coder"}
    if attempt is not None:
        match["attempt"] = attempt
    return {"match": match, "text": text, "edits": [{"path": p, "content": f"{p}\n"} for p in paths]}


def make(tmp_path, responses, **kw: Any) -> tuple[Harness, Spy, int]:
    h = Harness(tmp_path, responses=responses, **kw)
    spy = Spy(h.agents)
    h.ports.agents = spy  # type: ignore[assignment]
    return h, spy, h.issue()


def test_a_run_lists_what_is_outside_the_plan_and_the_handover(tmp_path):
    async def main():
        text = block(json.dumps({"deviations": ["Put it in b.py, not a.py"], "unsure": ["the CI change"]}))
        h, spy, n = make(tmp_path, [
            planner(["src/a.py", "docs/"]), coder(text, "src/a.py", "src/b.py", ".github/workflows/ci.yml"),
        ])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        w = rec.where_to_look
        assert w is not None
        assert w.outside_plan == [".github/workflows/ci.yml", "src/b.py"]
        assert w.shared == [".github/workflows/ci.yml"] and w.tests_removed == []
        assert [(r.round, r.deviations, r.unsure) for r in w.rounds] == [(1, ["Put it in b.py, not a.py"], ["the CI change"])]
        coder_step = next(s for s in rec.steps if s.role == "coder")
        assert w.diff_step == coder_step.id and coder_step.handoff is not None
        assert "mifal-handoff" in h.paths.step_dir(str(n), 1, coder_step.id).joinpath("output.md").read_text()  # kept as text
        # the PR text starts with the block, right after Closes
        body = h.gh.state.prs[0].body
        assert body.startswith(f"Closes #{n}\n\n{MARK_START}\n## Where to look")
        assert "`src/b.py`" in body and "Put it in b.py, not a.py" in body and "the CI change" in body
        # the Coder is asked, the planner is asked, reviewers get the block after the shared change
        assert "mifal-handoff" in spy.prompts("coder")[0] and "`files`" in spy.prompts("planner")[0]
        reviews = spy.prompts("reviewer")
        assert reviews and all("## Where to look" in p for p in reviews)
        for p in reviews:
            assert p.index("## The change") < p.index("## Where to look") < p.index("## Your step")
        await h.rt.stop()

    run(main())


def test_a_plan_without_files_says_so_and_a_broken_block_does_not_fail(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(None), coder(block("{broken"), "src/a.py")])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coder_step = next(s for s in rec.steps if s.role == "coder")
        assert coder_step.status == "succeeded" and coder_step.handoff is None
        assert rec.where_to_look is not None and rec.where_to_look.outside_plan is None and rec.where_to_look.rounds == []
        body = h.gh.state.prs[0].body
        assert "the plan named no files" in body.lower() and "mifal-handoff" not in body
        await h.rt.stop()

    run(main())


def test_a_change_inside_the_plan_is_one_line_and_no_handover_is_valid(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(["src/"]), coder("Implemented it.", "src/a.py")])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and rec.where_to_look is not None
        assert rec.where_to_look.outside_plan == [] and rec.where_to_look.rounds == []
        assert INSIDE_PLAN in h.gh.state.prs[0].body
        await h.rt.stop()

    run(main())


def test_a_fix_round_rebuilds_the_block_and_keeps_each_rounds_notes(tmp_path):
    async def main():
        review = {"match": {"node": "Security review", "attempt": 1}, "structured": {
            "verdict": "request_changes", "summary": "Security review looked at it all",
            "findings": [{"severity": "should_fix", "summary": "fix it", "file": "a.py", "line": 3}]}}
        h, spy, n = make(tmp_path, [
            planner(["src/a.py"]),
            coder(block('{"deviations": ["first"]}'), "src/a.py", attempt=1),
            coder(block('{"unsure": ["second"]}'), "src/extra.py", attempt=2),
            review,
        ])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        w = rec.where_to_look
        assert w is not None and w.outside_plan == ["src/extra.py"]  # the whole run, not the last round
        assert [(r.round, r.deviations, r.unsure) for r in w.rounds] == [(1, ["first"], []), (2, [], ["second"])]
        body = h.gh.state.prs[0].body
        assert "Round 1: first" in body and "Round 2: second" in body
        assert "**Deviations**" in body and "**Not verified**" in body
        await h.rt.stop()

    run(main())


def test_an_open_pr_gets_its_block_replaced_and_keeps_the_rest(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(["src/"]), coder("Done.", "src/a.py", "docs/b.md")])
        old = f"Closes #{n}\n\n{render_markdown(WhereToLook(outside_plan=['stale.py']))}\nMy own note.\n"
        h.gh.create_pr(f"mifal/issue-{n}", "main", "t", old)
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        body = h.gh.list_prs(state="all")[0].body
        assert "stale.py" not in body and "`docs/b.md`" in body and "My own note." in body
        await h.rt.stop()

    run(main())


def test_where_to_look_setting_marks_shared_files(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [planner(["config/", "src/"]), coder("Done.", "config/app.yaml", "src/a.py")],
                         runtime_settings={"shared_files": ["config/*.yaml"]})
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.where_to_look is not None and rec.where_to_look.shared == ["config/app.yaml"]
        await h.rt.stop()

    run(main())
