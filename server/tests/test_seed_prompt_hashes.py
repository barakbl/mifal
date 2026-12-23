"""Every change to a seed agent prompt registers the version it replaces (#606, `OLD_AGENT_SEED_HASHES`).

A repo's copy of a seed prompt that still equals an earlier shipped version was never edited by a person, so
`refresh_seed_agents` replaces it with the current seed. That works only when the earlier version's hash is listed. #1061
changed the Planner prompt without listing the one it replaced, so a repo with an unedited Planner never got its Layout
instruction. `CURRENT` pins every seed prompt: a change fails here until the old version is registered."""

# mifal: guard
from __future__ import annotations

import hashlib

from mifal.initialize import OLD_AGENT_SEED_HASHES, _seed_files

#: sha256 of each seed agent prompt as shipped now. When you change a prompt, add its pin below to
#: `OLD_AGENT_SEED_HASHES[name]` (and a line to `_SEED_UPDATE_NOTES`), then set the pin to the new hash.
CURRENT: dict[str, str] = {
    "agent-challenger.md": "2060a89476795d40a81f5b2cc86fe1b492b94c32da3fffde0c6235b512002493",
    "agent-coder.md": "6d5b09b784597e5c458fba4930e09a426c6e84c048d266fce2a5db3d3a99eb75",
    "agent-data.md": "4bcce46b2d9d2581bea0037e1003e33eae4beb5b56c9e42b885203dbf920b056",
    "agent-designer.md": "4ca6c0a62c15d94c92fec803157fb7784ae75aca21aaf26dffc02be810e059ef",
    "agent-docs.md": "491c2f3b148512d58dd7521449c3c1110696564ec4f931df8403e9b8d8805959",
    "agent-einstein.md": "3e7d0553bb900e77cf8065858f0932c9b3b2965c0de629722709c9300ebd2e5b",
    "agent-explorer.md": "b1d22555bf6ed67b316991a1641512a106d83c69184885e3a421bdd186f7e7b8",
    "agent-manager.md": "43eb596fba356585fcefc3337897a2ab8dc411f9c46d8cb07bb8e9d2f5606c79",
    "agent-migration.md": "5cadfd273fa5f672e1608df30155230c96cbf8511b946b3d7d9ada64f6b49444",
    "agent-planner.md": "f9b5848e10c2804d6fdbd92185e5646f2914db26ff628e241e20e3012f5e59fc",
    "agent-release.md": "47b67cab839b88d1b73a66e9ab244e00af0b97cf2d4a2abd6d6a5dc3827466c8",
    "agent-research-planner.md": "448797a540d415ada7f0dba8c36a5da0565a339d238e92d9e5643bbad22685dd",
    "agent-researcher-solo.md": "384a909483061adb3cbafeba0d27db4f384b4fd02d344adcd3ae6a7ab143d8c1",
    "agent-researcher-writer.md": "eb0af0f5ae952f64193aec01179c8dd656b79420fe7a15fc4bd35e65dcad9517",
    "agent-researcher.md": "6a5ee8364e456797081081f2c9530d1d9ef211627fadc35949037f77de72a3cd",
    "agent-reviewer.md": "47c27d2401bf19c40c253848e40437f97c892c1d50745a85fdc4f96fa0c10b24",
    "agent-scrum-master.md": "2166fc78071db919dcdacc4cf0d048ee2083d8f6e8a6903c9bca02b4a63f23e4",
    "agent-security.md": "6e4667259fa1093d7960d8178bed60a9bed2d900ccdbf1e0e19d1f310b05ce23",
    "agent-spec.md": "d23b56d56943b2832d3c354595be10ae8eef064cede44ee24e51c75d411af1ed",
    "agent-ui.md": "1944dd235ed39d16203c496294b706944cda822228cb040de9b7e93d60cbe588",
    "agent-ux.md": "7fb59044ff729538d8b23bd08452eaad9a3e52387b89c78fcb01b34b15bc7c2e",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_a_changed_seed_prompt_fails_until_the_version_it_replaces_is_registered():
    seeds = dict(_seed_files("agents"))
    assert sorted(seeds) == sorted(CURRENT), "a seed agent prompt was added or removed: update CURRENT in this file"
    changed = [
        f"{name}: add {CURRENT[name]} to OLD_AGENT_SEED_HASHES[{name!r}] and a _SEED_UPDATE_NOTES line, then pin {_sha(text)}"
        for name, text in seeds.items()
        if _sha(text) != CURRENT[name]
    ]
    assert not changed, "a seed prompt changed; register the version it replaces:\n" + "\n".join(changed)


def test_no_current_seed_prompt_is_listed_as_an_old_one():
    for name, text in _seed_files("agents"):
        assert _sha(text) not in OLD_AGENT_SEED_HASHES.get(name, frozenset()), name


def test_the_planner_prompt_that_1061_replaced_is_registered():
    assert "756e0c8ecf6af2c7d045c744f9e9d1bfa13434ec0e379b4a1931b870e16b5f5f" in OLD_AGENT_SEED_HASHES["agent-planner.md"]


def test_a_repo_set_up_in_november_gets_the_current_reviewer():
    """The list began at the #624 version, so the reviewers of 18 Nov to 4 Dec were never replaced: no toggle, contract or
    flaky-test check reached those repos."""
    november_24 = "d5868eb05c3fe9e901cd1fc7f56e36c4593c5adda077cbfbc40e2253b6945742"
    assert november_24 in OLD_AGENT_SEED_HASHES["agent-reviewer.md"]
