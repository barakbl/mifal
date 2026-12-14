"""NetService store races (#823): a record is written through a tmp of its own, and a survey stays live until its final save."""

from __future__ import annotations

import json
from pathlib import Path

from mifal import net_service
from mifal.config import Project
from mifal.net_service import NetService
from mifal.schemas import NetView, StartNetRequest, Survey


class _Github:
    def create_issue(self, title, body, labels):  # noqa: ANN001
        raise AssertionError("not used")


def _service(tmp_path: Path) -> NetService:
    (tmp_path / ".mifal").mkdir()
    (tmp_path / ".mifal" / "config.yaml").write_text("{}\n", encoding="utf-8")
    return NetService(Project(root=tmp_path, config={}), _Github())


def test_a_save_over_a_concurrent_save_of_the_same_record_does_not_lose_its_tmp(tmp_path: Path, monkeypatch) -> None:
    svc = _service(tmp_path)
    view = NetView(issue=1, state="surveying", scope="repo")
    real_replace = Path.replace
    nested = {"done": False}

    def replace(self: Path, target):  # a second writer lands between the first write and its replace
        if not nested["done"]:
            nested["done"] = True
            svc._save(view.model_copy(update={"state": "failed"}))
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    svc._save(view)
    assert list((tmp_path / ".mifal" / "net").glob("*.tmp")) == []
    assert (tmp_path / ".mifal" / "net" / "1.json").is_file()


def test_a_survey_in_flight_is_not_taken_for_dead_even_at_its_final_save(tmp_path: Path, monkeypatch) -> None:
    svc = _service(tmp_path)
    monkeypatch.setattr(net_service, "run_survey", lambda root, cfg, only: Survey())
    seen: list[str] = []
    real_save = svc._save

    def save(view: NetView) -> NetView:
        if view.state == "ready":  # the final save: a reader now must still see the survey as live
            seen.append(svc.get(view.issue).state)
        return real_save(view)

    monkeypatch.setattr(svc, "_save", save)
    out = svc._survey(NetView(issue=1, state="surveying", scope="repo"), svc._config())
    assert seen == ["surveying"]
    assert out.state == "ready"
    assert svc.get(1).state == "ready"
    assert (str(tmp_path), 1) not in net_service._live


class _FlipsToReady:
    """A `_live` that finishes the survey between `get()`'s read and its liveness check."""

    def __init__(self, svc: NetService, view: NetView) -> None:
        self.svc, self.view = svc, view

    def __contains__(self, key: object) -> bool:
        self.svc._save(self.view.model_copy(update={"state": "ready", "survey": Survey()}))
        return False


def test_get_keeps_a_survey_that_finished_between_its_read_and_the_live_check(tmp_path: Path, monkeypatch) -> None:
    svc = _service(tmp_path)
    view = svc._save(NetView(issue=1, state="surveying", scope="repo"))
    monkeypatch.setattr(net_service, "_live", _FlipsToReady(svc, view))
    assert svc.get(1).state == "ready"
    assert svc.get(1).state == "ready"
    assert json.loads((tmp_path / ".mifal" / "net" / "1.json").read_text())["state"] == "ready"


def test_get_fails_a_survey_that_is_really_dead(tmp_path: Path) -> None:
    svc = _service(tmp_path)
    svc._save(NetView(issue=1, state="surveying", scope="repo"))
    assert svc.get(1).state == "failed"
