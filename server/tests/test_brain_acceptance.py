"""Phase 7 acceptance: run → raw → librarian (fake agent) → approve with one note rejected → the next run's agent sees
`_hub.md` and can read only within its scope (docs/brain.md)."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness

from mifal import brain, brain_index
from mifal.brain import Vault
from mifal.runtime import librarian, retro
from mifal.runtime.agent_sdk import path_denial
from mifal.schemas import BrainApproveRequest


def run(coro):
    return asyncio.run(coro)


def test_run_to_brain_to_next_run(tmp_path, web_dist):
    seen: list = []

    async def main():
        h = Harness(tmp_path)
        real = h.agents.run

        async def spy(req, on_trace):
            seen.append(req)
            return await real(req, on_trace)

        h.agents.run = spy  # type: ignore[method-assign]
        await h.rt.start()
        h.issue("Speed up imports [fake:learn]")
        await h.run_to_idle(60)
        await retro.wait_idle()
        await librarian.wait_idle()
        repo = librarian.repo_name(h.rt._exec_env())
        vault = Vault(brain.brain_dir(""))
        pend = vault.pending()
        assert {n.path for n in pend.notes} >= {f"repos/{repo}/_hub.md"}
        # agents read merged notes only: before the approval there is no hub to inject
        assert not (vault.path / "repos" / repo / "_hub.md").exists()
        rejected = next(n.id for n in pend.notes if "/gotchas/" in n.path)
        accepted = [n.id for n in pend.notes if n.id != rejected]
        vault.approve(BrainApproveRequest(accepted=accepted, reasons={rejected: "too noisy"}))
        assert not (vault.path / f"{rejected}.md").exists()
        assert any("too noisy" in e.body_md for e in vault.list_raw() if e.kind == "feedback")
        assert brain_index.search(vault, "briefing", repo)
        seen.clear()
        h.issue("Second change")
        await h.run_to_idle(60)
        await retro.wait_idle()
        await librarian.wait_idle()
        await h.rt.stop()
        return repo, vault

    repo, vault = run(main())
    coder = next(r for r in seen if r.role == "coder")
    assert f"Fake briefing for {repo}" in coder.prompt and "Brain briefing" in coder.prompt
    reads = [p.resolve() for p in coder.read_dirs]
    assert (vault.path / "repos" / repo).resolve() in reads and (vault.path / "topics").resolve() in reads
    assert (vault.path / "index.md").resolve() in reads and vault.path.resolve() not in reads
    cwd = coder.cwd
    ok = lambda p: path_denial("Read", {"file_path": str(p)}, cwd, coder.read_dirs)  # noqa: E731
    assert ok(vault.path / "repos" / repo / "_hub.md") is None
    assert ok(vault.path / "index.md") is None
    assert ok(vault.path / "raw" / "runs" / "x.md") is not None
    assert ok(vault.path / ".index.db") is not None
    assert ok(vault.path / "repos" / "other" / "repo" / "_hub.md") is not None
    assert path_denial("Write", {"file_path": str(vault.path / "index.md")}, cwd, coder.read_dirs) is not None
    lib = next(r for r in seen if r.role == "librarian")
    assert lib.cwd == vault.worktree and lib.read_dirs == [vault.path / "raw"]


def test_wait_idle_ignores_tasks_and_locks_of_a_finished_loop():
    """Module state outlives each `asyncio.run`: a task or lock of an earlier loop must not hang a later wait_idle."""

    async def leave_behind():
        async def never():
            await asyncio.Event().wait()

        for mod in (librarian, retro):
            mod._tasks.add(asyncio.get_running_loop().create_task(never()))  # abandoned when this loop closes
        await librarian.repo_lock("acme/widgets").acquire()  # never released

    run(leave_behind())

    async def later():
        async with asyncio.timeout(10):
            await librarian.wait_idle()
            await retro.wait_idle()
            async with librarian.repo_lock("acme/widgets"):
                pass

    run(later())
