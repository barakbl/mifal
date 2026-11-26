"""Issue #98: a failing check searches the brain; the Coder's fix pass and the repairer get the matching notes."""

from __future__ import annotations

import asyncio

from test_phase6_acceptance import EIFO_SHIM, real_harness, steps

from mifal import brain
from mifal.brain import Vault
from mifal.runtime import librarian
from mifal.schemas import BrainApproveRequest


def run(coro):
    return asyncio.run(coro)


def _seed(h, files: dict[str, str]) -> None:
    repo = librarian.repo_name(h.rt._exec_env())
    vault = Vault(brain.brain_dir("")).ensure()
    vault.ensure_pending()
    for name, text in files.items():
        p = vault.worktree / "repos" / repo / "gotchas" / f"{name}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(brain.make_note({"type": "gotcha", "repos": [repo], "sources": []}, text), encoding="utf-8")
    vault.commit_pending("seed")
    vault.approve(BrainApproveRequest(accepted=[f"repos/{repo}/gotchas/{n}" for n in files]))


def test_repair_brief_contains_the_matching_note_body(tmp_path):
    async def main():
        h = real_harness(tmp_path, EIFO_SHIM)
        _seed(h, {
            "demo-core-not-installed": "# demo_core import fails\n\nModuleNotFoundError: No module named demo_core while loading conftest: run `uv sync` first.",
            "unrelated": "# Unrelated css thing\n\nNothing about it.",
        })
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        prompt = (h.paths.step_dir(str(n), 1, steps(rec, "Repair Run tests")[0].id) / "prompt.md").read_text()
        await h.rt.stop()
        return prompt

    prompt = run(main())
    assert "## Notes that match this failure" in prompt
    assert "run `uv sync` first." in prompt and "Unrelated css thing" not in prompt.split("## Notes that match")[1][:400]


def test_repair_brief_without_matching_notes_has_no_section(tmp_path):
    async def main():
        h = real_harness(tmp_path, EIFO_SHIM)
        _seed(h, {"unrelated": "# Unrelated css thing\n\nNothing about it."})
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        prompt = (h.paths.step_dir(str(n), 1, steps(rec, "Repair Run tests")[0].id) / "prompt.md").read_text()
        await h.rt.stop()
        return prompt

    assert "Notes that match this failure" not in run(main())


def test_coder_fix_pass_gets_the_matching_note(tmp_path):
    shim = """#!/usr/bin/env bash
if [ -f MIFAL_FAKE.md ]; then echo "FAILED tests/test_a.py::test_x - AssertionError"; echo "1 failed, 3 passed"; exit 1; fi
echo "4 passed"
"""

    async def main():
        h = real_harness(tmp_path, shim, responses=[
            {"match": {"role": "coder", "attempt": 2}, "edits": [], "text": "nothing to change."},
        ])
        _seed(h, {"flaky-test-x": "# test_x is flaky\n\nRerun test_x alone before changing code; the AssertionError in test_a is flaky."})
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle(60)
        rec = h.record(n)
        prompt = (h.paths.step_dir(str(n), 1, steps(rec, "Coder")[1].id) / "prompt.md").read_text()
        await h.rt.stop()
        return prompt

    prompt = run(main())
    assert "## Notes that match this failure" in prompt and "Rerun test_x alone" in prompt
