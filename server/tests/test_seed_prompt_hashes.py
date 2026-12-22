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
    "agent-coder.md": "f18de606d919a5fca8681f95b2121827eaebaeea5597b9e4a2e7a3d4ed219ffe",
    "agent-data.md": "654f186f51e4640fa00f5d255114678814614074351d7410faed3fbbebdf8179",
    "agent-designer.md": "2bdb43f09f01992ba2a362103faa9b291a02809e92f709d5ad93cf090bcf3e4c",
    "agent-docs.md": "242c29ce986e2844296ebf3a0fee934c4986a49489b2dd5ac87aef18cd8f9b26",
    "agent-einstein.md": "3e7d0553bb900e77cf8065858f0932c9b3b2965c0de629722709c9300ebd2e5b",
    "agent-explorer.md": "b983c191f03e8bfbf3c91e27a6b5d5249e2129cfb95c0a831c8377310ebe3959",
    "agent-manager.md": "cf65296af8a1072f8dbe4af6ca0cdceaf60649f41d624a3d39dd48287e9b3763",
    "agent-migration.md": "b919146fb1308024f16223343ed0aabbc81f4adeb11983b8c42bbe3216c9e5f0",
    "agent-planner.md": "911ad1f87c6d7650b5243fcf151b7e4dd7c5399fd962055be80ca19884d27dfe",
    "agent-release.md": "058e367c49b12362b78722ad5b0055bec4e6bb4d235cfe741cf2ceb4bad55198",
    "agent-research-planner.md": "448797a540d415ada7f0dba8c36a5da0565a339d238e92d9e5643bbad22685dd",
    "agent-researcher-solo.md": "fec64f601504c9929b791c897d01e7e274f69a4ad31fc2982466fabf686854da",
    "agent-researcher-writer.md": "6e15ac748e1227d0ae69da65aea74c547281fd383da5585ce2e3cdcc060beac9",
    "agent-researcher.md": "61ed15b4afb31d77ea038215f316ba407b80b26b89dbeb992650ca418c5f9ac2",
    "agent-reviewer.md": "4d4faa1f962fd6078e1715fc75e2f07f82d41f7b46fa451c5af7ff50ec5dfba0",
    "agent-scrum-master.md": "710ee39ec8db7472085651112461febd4470fc16f4103758f827e06d9b782a29",
    "agent-security.md": "74b1043f6a562cabcbfa32f7873d405626ef6db07e77c1934118d6e99d646286",
    "agent-spec.md": "a89a17740625e0ad6f5f8e723d34ba9b0b8cd4ef9ae3ea287f27eb8359f99d03",
    "agent-ui.md": "ffa5c89ba089c44f91a1189015dd38eff64f0e0e0181b671baf02b48499b313d",
    "agent-ux.md": "232614210072c662d2d37aa77fd99dd0a632dfe760f9ec480430b3431c52706a",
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
