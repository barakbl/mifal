"""Factory filesystem operations (`.mifal/factories/<name>/factory.yaml`)."""

from __future__ import annotations

import shutil
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .config import Project
from .schemas import Factory, FactoryDetail, FactorySummary
from .util import atomic_write, mtime_iso

FACTORY_FILE = "factory.yaml"
DRAFT_FILE = ".draft.yaml"


class FactoryNotFound(LookupError):
    pass


class FactoryExists(FileExistsError):
    pass


class FactoryInvalid(ValueError):
    pass


def dump_factory(factory: Factory) -> str:
    data = factory.model_dump(mode="json")
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def load_factory_file(path: Path) -> Factory:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Factory.model_validate(raw)
    except (yaml.YAMLError, ValidationError) as exc:
        raise FactoryInvalid(f"invalid factory file {path.name}: {exc}") from exc


def load_template(check_ids: dict[str, int]) -> dict[str, Any]:
    """Load the packaged `default` template, resolving `check: <path>` to `check_id`."""
    text = (resources.files("mifal") / "seeds" / "factories" / "default.yaml").read_text(
        encoding="utf-8"
    )
    data = yaml.safe_load(text)
    for node in data.get("nodes", []):
        if node.get("type") == "check":
            ref = node.pop("check", None)
            node["check_id"] = check_ids.get(ref) if ref else None
    return data


class FactoryStore:
    def __init__(self, project: Project) -> None:
        self.project = project

    # -- paths ---------------------------------------------------------
    def dir(self, name: str) -> Path:
        return self.project.factories_dir / name

    def file(self, name: str) -> Path:
        return self.dir(name) / FACTORY_FILE

    def draft_file(self, name: str) -> Path:
        return self.dir(name) / DRAFT_FILE

    def exists(self, name: str) -> bool:
        return self.file(name).is_file()

    # -- reads ---------------------------------------------------------
    def names(self) -> list[str]:
        base = self.project.factories_dir
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / FACTORY_FILE).is_file())

    def list(self) -> list[FactorySummary]:
        out: list[tuple[float, FactorySummary]] = []
        for name in self.names():
            path = self.file(name)
            try:
                f = load_factory_file(path)
                summary = FactorySummary(
                    name=name,
                    description=f.description,
                    node_count=len(f.nodes),
                    updated_at=mtime_iso(path),
                    has_draft=self.draft_file(name).is_file(),
                )
                out.append((path.stat().st_mtime, summary))
            except (FactoryInvalid, FileNotFoundError):  # unparsable, or deleted while we were listing
                continue
        out.sort(key=lambda t: (t[0], t[1].name), reverse=True)
        return [s for _, s in out]

    def get(self, name: str) -> FactoryDetail:
        path = self.file(name)
        if not path.is_file():
            raise FactoryNotFound(name)
        factory = load_factory_file(path)
        draft: Factory | None = None
        draft_at: str | None = None
        dpath = self.draft_file(name)
        if dpath.is_file():
            try:
                draft = load_factory_file(dpath)
                draft_at = mtime_iso(dpath)
            except FactoryInvalid:
                draft = None
        return FactoryDetail(
            name=name,
            factory=factory,
            updated_at=mtime_iso(path),
            draft=draft,
            draft_updated_at=draft_at,
        )

    # -- writes --------------------------------------------------------
    def create(self, name: str, factory: Factory) -> FactoryDetail:
        if self.exists(name):
            raise FactoryExists(name)
        self.dir(name).mkdir(parents=True, exist_ok=True)
        return self.put(name, factory)

    def put(self, name: str, factory: Factory) -> FactoryDetail:
        """Write factory.yaml (name forced to `name`) and delete any draft."""
        forced = factory.model_copy(update={"name": name})
        atomic_write(self.file(name), dump_factory(forced))
        self.draft_file(name).unlink(missing_ok=True)
        return self.get(name)

    def delete(self, name: str) -> None:
        if not self.exists(name):
            raise FactoryNotFound(name)
        for attempt in range(5):  # an in-flight draft autosave may drop a temp file in while we delete
            try:
                shutil.rmtree(self.dir(name))
                return
            except FileNotFoundError:
                return
            except OSError:
                if attempt == 4:
                    raise

    def put_draft(self, name: str, factory: Factory) -> str:
        if not self.exists(name):
            raise FactoryNotFound(name)
        forced = factory.model_copy(update={"name": name})
        path = self.draft_file(name)
        try:
            atomic_write(path, dump_factory(forced))
            return mtime_iso(path)
        except FileNotFoundError:
            # factory deleted concurrently (e.g. an in-flight autosave racing a delete)
            raise FactoryNotFound(name) from None

    def delete_draft(self, name: str) -> None:
        if not self.exists(name):
            raise FactoryNotFound(name)
        self.draft_file(name).unlink(missing_ok=True)
