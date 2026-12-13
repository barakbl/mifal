"""Safety net intake (#697): the `safety-net` label and the board move start a net through `NetService.start`; the umbrella
parks at the Safety net stage; the harness child runs on the lean workflow."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from engine_stubs import Harness

from mifal import templates
from mifal.graph import validate_graph
from mifal.net_service import HARNESS_LABEL, LEAN_WORKFLOW_ID, UMBRELLA_LABEL, NetError, NetService
from mifal.schemas import ApproveNetRequest, MoveIssueRequest, StartNetRequest, WorkflowMeta
from mifal.workflows import WorkflowStore, claim_label


def _install(h: Harness, workflow_id: str, type_id: str, template: str, *, activate: bool = True) -> None:
    store = WorkflowStore(h.project)
    graph = templates.load_template(type_id, {}, template)
    assert graph is not None
    store.create(WorkflowMeta(
        id=workflow_id, name=workflow_id.title(), description="Test workflow", type=type_id,
        created_at=f"2026-01-01T00:00:{len(store.ids()):02d}+00:00",
    ), graph)
    if activate:
        store.set_active(workflow_id, 1)


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    h = Harness(tmp_path, defaults={})
    (h.project.root / "app").mkdir(exist_ok=True)  # something to survey
    (h.project.root / "app" / "api.py").write_text('@r.get("/items")\ndef items(): ...\n', encoding="utf-8")
    return h


@asynccontextmanager
async def _started(h: Harness):
    await h.rt.start()
    try:
        yield
    finally:
        await h.rt.stop()


def _record(h: Harness, number: int) -> Path:
    return h.project.mifal_dir / "net" / f"{number}.json"


def test_templates_are_valid_graphs() -> None:
    for type_id, template, nodes in (("net", "stage", {"net"}), ("dev", "lean", {"agent", "check", "join"})):
        graph = templates.load_template(type_id, {"run-tests.sh": 1, "lint.sh": 2}, template)
        assert graph is not None
        assert [i for i in validate_graph(graph) if i.severity == "error"] == []
        assert nodes <= {n.type for n in graph.nodes}


def test_lean_has_a_single_code_review_and_no_planner() -> None:
    graph = templates.load_template("dev", {}, "lean")
    assert graph is not None
    names = [n.name for n in graph.nodes]
    assert "Code review" in names and "Coder" in names
    assert not [n for n in names if n in ("Planner", "UI review", "UX review", "Security review", "Docs review", "Migration review", "Spec review")]


def test_start_adopts_the_labelled_issue_once(h: Harness) -> None:
    number = h.issue("Make a net", labels=(UMBRELLA_LABEL,))
    service = NetService(h.project, h.gh)
    view = service.start(StartNetRequest(scope="repo", issue=number))
    assert view.issue == number and view.state in ("ready", "failed")
    assert not any(c.startswith("create_issue") for c in h.gh.state.calls)  # no second umbrella
    assert service.start(StartNetRequest(scope="repo", issue=number)).issue == number  # idempotent
    assert [n.issue for n in service.list()] == [number]


def test_start_adds_the_label_to_an_adopted_issue(h: Harness) -> None:
    number = h.issue("Make a net", labels=())
    NetService(h.project, h.gh).start(StartNetRequest(scope="repo", issue=number))
    assert UMBRELLA_LABEL in h.gh.labels_of(number)


def test_a_second_net_is_refused_while_one_runs(h: Harness) -> None:
    first = h.issue("one", labels=(UMBRELLA_LABEL,))
    second = h.issue("two", labels=(UMBRELLA_LABEL,))
    service = NetService(h.project, h.gh)
    assert service.start(StartNetRequest(scope="repo", issue=first)).state == "ready"
    with pytest.raises(NetError) as err:
        service.start(StartNetRequest(scope="repo", issue=second))
    assert err.value.status == 409 and err.value.extra["issue"] == first


def _approved_harness_labels(h: Harness) -> list[str]:
    service = NetService(h.project, h.gh)
    view = service.start(StartNetRequest(scope="repo"))
    approved = service.approve(view.issue, ApproveNetRequest())
    assert approved.harness_issue is not None
    return h.gh.labels_of(approved.harness_issue)


def test_the_harness_child_carries_the_lean_claim(h: Harness) -> None:
    _install(h, LEAN_WORKFLOW_ID, "dev", "lean")
    assert _approved_harness_labels(h) == [HARNESS_LABEL, claim_label(LEAN_WORKFLOW_ID)]


def test_the_harness_child_falls_back_without_the_lean_workflow(h: Harness) -> None:
    assert _approved_harness_labels(h) == [HARNESS_LABEL]


def test_the_harness_child_falls_back_when_lean_is_inactive(h: Harness) -> None:
    _install(h, LEAN_WORKFLOW_ID, "dev", "lean", activate=False)
    assert _approved_harness_labels(h) == [HARNESS_LABEL]


def test_the_label_starts_a_net_and_parks_the_umbrella(h: Harness) -> None:
    asyncio.run(_test_the_label_starts_a_net_and_parks_the_umbrella(h))


async def _test_the_label_starts_a_net_and_parks_the_umbrella(h: Harness) -> None:
    async with _started(h):
        _install(h, "net", "net", "stage")
        number = h.issue("Net", labels=(UMBRELLA_LABEL,))
        await h.run_to_idle()
        assert _record(h, number).is_file()
        record = h.record(number)
        assert record.status == "waiting"
        step = next(s for s in record.steps if s.status == "waiting")
        assert step.node_type == "net" and step.review is not None and step.review.kind == "net"
        assert claim_label("net") in h.gh.labels_of(number)
        await h.run_to_idle()  # a second pass changes nothing
        assert [n.issue for n in NetService(h.project, h.gh).list()] == [number]
        assert len(h.paths.list_seqs(str(number))) == 1


def test_the_label_without_a_net_board_still_starts_the_net(h: Harness) -> None:
    asyncio.run(_test_the_label_without_a_net_board_still_starts_the_net(h))


async def _test_the_label_without_a_net_board_still_starts_the_net(h: Harness) -> None:
    async with _started(h):
        number = h.issue("Net", labels=(UMBRELLA_LABEL,))
        await h.run_to_idle()
        assert _record(h, number).is_file()
        assert h.rt.index.latest_for_issue(number) is None


def test_the_umbrella_of_a_dialog_net_is_parked_too(h: Harness) -> None:
    asyncio.run(_test_the_umbrella_of_a_dialog_net_is_parked_too(h))


async def _test_the_umbrella_of_a_dialog_net_is_parked_too(h: Harness) -> None:
    async with _started(h):
        _install(h, "net", "net", "stage")
        view = NetService(h.project, h.gh).start(StartNetRequest(scope="repo"))
        await h.run_to_idle()
        assert h.record(view.issue).status == "waiting"
        assert len(NetService(h.project, h.gh).list()) == 1  # the label of the umbrella did not start another net


def test_a_board_move_starts_the_net(h: Harness) -> None:
    asyncio.run(_test_a_board_move_starts_the_net(h))


async def _test_a_board_move_starts_the_net(h: Harness) -> None:
    async with _started(h):
        _install(h, "net", "net", "stage")
        number = h.issue("Net", labels=())
        await h.rt.sync_now()
        await h.rt.move_issue(number, MoveIssueRequest(to="ready", workflow="net"))
        assert _record(h, number).is_file()
        assert UMBRELLA_LABEL in h.gh.labels_of(number)


def test_a_board_move_is_refused_while_another_net_runs(h: Harness) -> None:
    asyncio.run(_test_a_board_move_is_refused_while_another_net_runs(h))


async def _test_a_board_move_is_refused_while_another_net_runs(h: Harness) -> None:
    async with _started(h):
        _install(h, "net", "net", "stage")
        first = h.issue("one", labels=())
        NetService(h.project, h.gh).start(StartNetRequest(scope="repo", issue=first))
        second = h.issue("two", labels=())
        await h.rt.sync_now()
        with pytest.raises(ValueError, match="already running"):
            await h.rt.move_issue(second, MoveIssueRequest(to="ready", workflow="net"))


def test_closing_the_net_releases_the_parked_umbrella(h: Harness) -> None:
    asyncio.run(_test_closing_the_net_releases_the_parked_umbrella(h))


async def _test_closing_the_net_releases_the_parked_umbrella(h: Harness) -> None:
    async with _started(h):
        _install(h, "net", "net", "stage")
        number = h.issue("Net", labels=(UMBRELLA_LABEL,))
        await h.run_to_idle()
        assert h.record(number).status == "waiting"
        NetService(h.project, h.gh).close(number)
        await h.run_to_idle()
        assert h.record(number).status == "succeeded"


def test_a_second_labelled_issue_is_told_once_that_its_net_waits(h: Harness) -> None:
    from mifal.runtime import net_intake

    async def main() -> None:
        first = h.issue("one", labels=(UMBRELLA_LABEL,))
        second = h.issue("two", labels=(UMBRELLA_LABEL,))
        NetService(h.project, h.gh).start(StartNetRequest(scope="repo", issue=first))
        for _ in range(2):
            await net_intake.sync_pass(h.rt, h.gh, h.gh.list_open_issues(), lambda _n: True)
        comments = [c for c in h.gh.get_issue(second).comments if net_intake.WAITING_MARKER in c.body]
        assert len(comments) == 1 and f"Safety net #{first} is running" in comments[0].body
        assert not [c for c in h.gh.get_issue(first).comments if net_intake.WAITING_MARKER in c.body]

    asyncio.run(main())


def test_a_refused_release_is_logged_once_per_net(h: Harness, monkeypatch, caplog) -> None:
    import logging

    from mifal.runtime import net_intake

    async def main() -> None:
        _install(h, "net", "net", "stage")
        number = h.issue("Net", labels=(UMBRELLA_LABEL,))
        async with _started(h):
            await h.run_to_idle()
            assert h.record(number).status == "waiting"

            async def refuse(*_a, **_k):
                raise RuntimeError("refused")

            monkeypatch.setattr(h.rt, "close_review", refuse)
            NetService(h.project, h.gh).close(number)
            service = NetService(h.project, h.gh)
            with caplog.at_level(logging.DEBUG, logger="mifal.net"):
                for _ in range(3):
                    await net_intake.release_closed(h.rt, service)
            warned = [r for r in caplog.records if r.levelno >= logging.WARNING and "could not release" in r.getMessage()]
            assert len(warned) == 1

    asyncio.run(main())
