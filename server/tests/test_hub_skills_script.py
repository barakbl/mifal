"""scripts/hub_skills.py: which built-ins go to skills-hub.ai, and what it does for each repo/hub state (docs/skills.md,
"Built-ins on skills-hub.ai"). No network: the hub's answers are plain dicts."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from mifal import skills as skills_mod

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location("hub_skills", ROOT / "scripts" / "hub_skills.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # its dataclass looks itself up there
    spec.loader.exec_module(mod)
    return mod


hs = _load()
BODY = "\n# Title\n\nThe instructions, long enough to pass the hub's fifty character floor.\n"


def local(version: str = "1.1.0") -> object:
    return hs.Local(slug="good-bad-ugly", folder=Path("x"), version=version, description="d", instructions=BODY)


def hub(version: str, text: str = BODY, owner: str = "me", versions: tuple[str, ...] = ()) -> dict:
    return {"latestVersion": version, "instructions": text, "author": {"username": owner},
            "versions": [{"version": v} for v in versions]}


def test_reads_the_same_list_mifal_refuses_to_import():
    assert hs.published_builtins() == skills_mod.HUB_PUBLISHED_BUILTINS


def test_the_seed_is_publishable():
    for slug, builtin_id in hs.published_builtins().items():
        got = hs.read_local(slug, builtin_id)
        assert got.folder == hs.SEEDS / builtin_id and hs._SEMVER.match(got.version)


@pytest.mark.parametrize("state,expect", [
    (None, "publish"),                                       # not on the hub yet
    (hub("1.0.0"), "version"),                               # the repo is ahead
    (hub("1.0.0", versions=("1.0.0", "1.1.0")), "none"),     # already uploaded, held for the hub's review
    (hub("1.1.0"), "none"),                                  # same version, same text
    (hub("1.1.0", BODY + "  \n\n"), "none"),                 # trailing whitespace is not a change
])
def test_plan(state, expect):
    assert hs.plan(local(), state, "me") == expect


@pytest.mark.parametrize("state,words", [
    (hub("1.1.0", BODY + "\nMore.\n"), "Bump `version:`"),   # text changed, version did not
    (hub("1.2.0"), "changed outside this repo"),            # someone published on the hub directly
    (hub("1.1.0", owner="someone-else"), "belongs to"),     # the slug is not ours
])
def test_plan_refuses(state, words):
    with pytest.raises(hs.Fail, match=words):
        hs.plan(local(), state, "me")


def test_check_mode_skips_the_owner_check():
    assert hs.plan(local(), hub("1.1.0", owner="anyone"), None) == "none"


def test_bad_frontmatter_is_a_fail(tmp_path, monkeypatch):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "SKILL.md").write_text("---\nname: x\nversion: 1.0\ncategory: nope\n---\n\nshort\n")
    monkeypatch.setattr(hs, "SEEDS", tmp_path)
    monkeypatch.setattr(hs, "ROOT", tmp_path)
    with pytest.raises(hs.Fail) as err:
        hs.read_local("x", "x")
    assert "not x.y.z" in str(err.value) and "not a skills-hub.ai category" in str(err.value) and "under 50" in str(err.value)
