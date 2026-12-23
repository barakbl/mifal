"""Issue #1349: the model ids live in one list (`mifal/models.json`); nothing else writes a 5.x id."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import mifal.models as models

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "server" / "src" / "mifal"
ID = re.compile(r"\b(?:sonnet|opus|haiku)-\d-\d\b|\b(?:Sonnet|Opus|Haiku) \d\.\d\b")
ALLOWED = {SRC / "models.py", SRC / "models.json", ROOT / "web" / "src" / "lib" / "models.json"}


def _sources():
    for p in SRC.rglob("*.py"):
        if "seeds" not in p.relative_to(SRC).parts:
            yield p
    for p in list((ROOT / "web" / "src").rglob("*.ts")) + list((ROOT / "web" / "src").rglob("*.tsx")):
        if not re.search(r"\.test\.|[Ff]ixtures", p.name):
            yield p


def test_no_model_id_is_written_outside_the_list():
    offenders = []
    for p in _sources():
        if p in ALLOWED:
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if ID.search(line):
                offenders.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:90]}")
    assert not offenders, "write the id in mifal/models.json and import it:\n" + "\n".join(offenders)


def test_the_web_copy_of_the_list_is_the_same_file():
    assert (ROOT / "web" / "src" / "lib" / "models.json").read_text() == (SRC / "models.json").read_text()


def test_every_seed_uses_the_current_id_of_its_family_or_an_unknown_model():
    bad = []
    for kind in ("agents", "templates"):
        base = SRC / "seeds" / kind
        for p in base.rglob("*"):
            if p.suffix not in (".md", ".yaml"):
                continue
            for m in re.finditer(r"^.*\bmodel: (claude-[\w.-]+)", p.read_text(encoding="utf-8"), re.M):
                fam = models.family_of(m.group(1))
                if fam in models.MOVABLE and m.group(1) != models.current_id(fam):
                    bad.append(f"{p.name}: {m.group(1)}")
    assert not bad, bad


def test_helpers():
    assert models.family_of("claude-sonnet-5-5") == "sonnet"
    assert models.family_of("claude-opus-5-6") == "opus"
    assert models.family_of("claude-fable-5-2") is None
    assert models.price_ratio() == {"sonnet": 1.0, "opus": 2.0}
    assert models.is_older("claude-opus-5-5") == "opus"
    assert models.is_older(models.OPUS) is None
    assert models.is_older("claude-fable-5-2") is None
    assert models.label_of("claude-sonnet-5-5") == "Sonnet 5.5"
    assert models.label_of(models.SONNET) == "Sonnet 5.6"
    assert "claude-sonnet-5-5" in models.known_ids()


def test_json_is_valid():
    assert set(json.loads((SRC / "models.json").read_text())["families"]) == {"sonnet", "opus", "haiku"}
