"""Seeding a repo's state folder (docs/multirepo.md section 5).

There is no `mifal init`: `hub.add` calls `seed_repo` (idempotent).
"""

from __future__ import annotations

import hashlib
import logging
import stat
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from sqlmodel import Session

from .checks import scan_checks
from .config import Project
from .db import create_tables, make_engine
from .schemas import WorkflowMeta
from .profile import has_pr_ci
from . import merge_tests_default
from .templates import add_ci_node, ensure_template_files, load_template
from .util import atomic_write, iso
from .workflows import WorkflowStore

log = logging.getLogger("mifal.initialize")


def _seed_files(subdir: str) -> list[tuple[str, str]]:
    root = resources.files("mifal") / "seeds" / subdir
    return [
        (item.name, item.read_text(encoding="utf-8"))
        for item in sorted(root.iterdir(), key=lambda i: i.name)
        if item.is_file() and not item.name.startswith(("_", "."))
    ]


def _write_if_absent(path: Path, text: str, executable: bool = False) -> bool:
    if path.exists():
        return False
    atomic_write(path, text)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return True


#: sha256 of every earlier shipped version of a seed agent prompt that was edited later (#606). A repo's copy that
#: still equals one of them was never edited by a person: it is replaced by the current seed. Any other file is left alone.
OLD_AGENT_SEED_HASHES: dict[str, frozenset[str]] = {
    "agent-challenger.md": frozenset({  # #1264: a look may ask the owner for a web page or more budget; #1265: a fact check
        "2918e60a1d7e4b496a7daec72862581117df6ef1695e83570b2948d960d0fe7d",
        "ff5642e798e279f19b9ae0a3fa5b42ba62a70b374c6a3fc0b4943de29bc642c1",
        "47d1aad1ca419197126c2c2558c446c29318bf1002bf0c5ff892a58456f65110",  # #1276: an own action names its note, a ticket draft its parts
        "2b70a3284b51b625347038603e5938f73312d87ec65b5dc3918439fd7aea8fb3",  # #1281: a look writes three plain texts (summary, gain, risk)
    }),
    "agent-ui.md": frozenset({
        "a3cffc51f1dcec8b1dabe65d1d82cc66c5648fc1f4be02d8dfda974c7077b195", "4faa117205af13423db682d6e0e300c9000b425cb044de44b8296847a19d4cb3",
        "4f4730555ea1bc8e9ec7bca0933ddb08ec9daee7c5f39709adba3c5d1bbb9d80", "7803e15f47916eef339a505f0536768f5cca04352954f2632c2ede00ecd77a39",
        "87fc9e74fba18c004d71578b1c39059b911be2d358631a3afb80b29794f7fce1", "eb88b21f915a0987dc8fd78900f6eacacb3f805aa4a5f24ffaa1ef09d062cba0",
    }),
    "agent-planner.md": frozenset({  # #621: the Planner lists its decisions
        "11bf01b6f326bc46f75aa30a2bec5209150f0ebfa43c4aaab02bff46fc65eb5b", "59033e63fda5b152d624776c448042991fbbec5b1da7c0a5a0c8bef4c64a292a",
        "6c590977a492597a3080d8207ea31540658f4a78a9e05b8fe98781cbe872c994", "cf371706de7cea1085eb910c164039ca4a97247539e474dc74552c512a9f95c1",
        "316f61e4e0e594032e1c51267646c3d4809ca040dcaa1f4bc46f4c4d7cf31c7b",  # #624: and writes an API contract
        "756b3db2f9fd7a0fff81534a3b333ae75e1a6f84809c00af16d62490c67bbd3f",  # #827: the Coder tip
        "756e0c8ecf6af2c7d045c744f9e9d1bfa13434ec0e379b4a1931b870e16b5f5f",  # #1061: a design ticket's plan states its layout
        "cc2bd30b6983bb0e1c5cf8a96bfbb81ed3e875ca70f1a0bf5c421b76a4c1ce45",  # #1308: the Coder tip is applied when the setting is on
        "f9b5848e10c2804d6fdbd92185e5646f2914db26ff628e241e20e3012f5e59fc",  # #1474: questions have one shape
        "4f09fd1727202f860711c6062edfb57d5c23b54e2df014b633846f8fe4eeff0e",  # #1474: the same text with the 5.5 ids
    }),
    "agent-coder.md": frozenset({
        "f8ae92b50d58b3bd841331a3b065b23a591543307545bb5eed0f95ebfefb883d",  # #624: commits the fragment
        "790d576a0cb90deeb0c41c20ff61d314efcdbaead7d34b674cace620abae2cec",  # what makes a test flaky: the clock and the background jobs
        "6d5b09b784597e5c458fba4930e09a426c6e84c048d266fce2a5db3d3a99eb75",  # #1373: no short number checked as missing from a whole dump
        "af91dc9175ff90d28ff8eb6b5a129760833414a8fb37da15735898e7a421acc3",  # #1373: the same text with the 5.5 model ids
    }),
    "agent-reviewer.md": frozenset({
        # every version since the first: the list began with #624, so a repo set up before it kept its first reviewer for good
        "474e317a2b6865e1726c22badc24eef4c6c2e1c3d60806960f0bb25e866e26e3",  # shipped 2026-11-18
        "89e982a6dc3fd4f4f2a1753398922496b67538ba225ec7eb1f33e64315b373f2",  # shipped 2026-11-18
        "d5868eb05c3fe9e901cd1fc7f56e36c4593c5adda077cbfbc40e2253b6945742",  # shipped 2026-11-24
        "438f30a43aabfdd664132322dcb9cf71d36d9321de1bf63852419f3afd53b1bb",  # shipped 2026-11-25
        "956fcc888125a2ad8f11bdb28cc31df53a687fc4e170304b48860dc984c5b16f",  # shipped 2026-11-28
        "ddbb3ea0cbd24375dc56b7cde96a32be1b34868e877771be646072d7195c7222",  # shipped 2026-11-28
        "966a24a0f8ae6d2933d4a10d60c54fa397ea5078173a31b6a45c2b2f94cb6ca0",  # shipped 2026-12-04
        "d3b8ab0e1771cadbc6ddde71adfb61f7f051d31a09a56cf459d05c4822a0535b",  # #624: checks the fragment
        "e455f99b8d8f13910c9608494b61ded47b0438ee1e8e7ae7ff42e28d2ecd563c",  # what makes a test flaky: the clock and the background jobs
    }),
    "agent-spec.md": frozenset({
        "ceffe9fdfc1fb6c10389d474953e2361f1315ac372a77504ffdff354d239ec72",  # #624: checks the fragment
        "b27da758136a449b59090fb7e8c7dfb288a56e47e2c6e43df9172009205de446",  # #953: shots not taken are cant_verify, stubs never block
        "e4998bcc9f764ce61063de6ab2c72396ee2c869dc71491b3e0df99a3e8e47241",  # #1061: the Spec review checks the plan's layout
        "3acd5a5d06e3143b7a1ce646a17b9746842d89d9736ff515228a5caaeadbd9df",  # #1135: the design's shots may be .webp
        "cd95a5c2c6f9651cac98448f201d77b67a9d48f901d883348ca3c4b5e102876a",  # #1255: the built shots are readable, left-out rows
        "7325488aa84a8bd92fd984fcbd2fba671163fd7b5596d3100c349adcddd97482",  # #1282: the ticket's surface is a requirement
    }),
    "agent-ux.md": frozenset({
        "9c67d6a90f8fb378afa19b8787b1820959d40220b485279c8c16a71f13759efa", "5b4988c3aca51510319bea3c8a4bca30dcd26260e0eb61ff5ba6f93fa657e170",
        "d0bf058cb2d698ed01bfd06640a3b6dcf6cef6f90dc8c8a56abd4c9a1d467bd4", "0e5db9464ee25e010f0e0e5a1e9cdccbb807dbc7c1aaeee4b184c098807d74fd",
        "02e586d9c203fb7dfcf1e2cc9b1f809d6e44453bdb33f5bba7f3c58058dfe522", "6d8f215c05d85f2cfc088e65264834a8c1280ddd9cb7efab562d552d363cef13",
        "54b5987f4a613f0e0e2f8ca0fa28f65af853baf50b8fde2bf1f3948e6bbde06e",
    }),
    "agent-designer.md": frozenset({
        "4ca6c0a62c15d94c92fec803157fb7784ae75aca21aaf26dffc02be810e059ef",  # #1377: before the foldable iPhone rules
        "ec739a0faff961897384d5a3e68344fbb1126c6b86515ad30fbef6e8d044874e",  # #1377: this text with the 5.5 ids (test_model_move registers every seed so)
    }),
    "agent-manager.md": frozenset({
        "45b81786df6ea665cb723855901b93974c2ae670ef669a9998fbe83e629c21b4",
        "6b0ba560773107f40846469626c8d2d202ebb2a372ad9900c77e21c549d37d28",  # #1034: good/bad/ugly and a forecast
        "8b5d59cb75ef5de8a62334bf6f512f09f4fee27718f939482e6f8c3ca53c82a0",  # #1186: a held PR is the owner's to mark
        "43eb596fba356585fcefc3337897a2ab8dc411f9c46d8cb07bb8e9d2f5606c79",  # #1486: a cause card names where the cause lies
        "7ebe9faaee544b197481134c052c5492e14e503de52c9399ea94643dd392cb43",  # #1486: the same text with the 5.5 ids
    }),
}

#: Every seed agent whose `model:` line moved to the newest Sonnet and Opus (#1349): the hash of the file as it was with the older id.
#: An unedited copy is replaced by the current seed; an edited one keeps its model until the owner clicks Move to 5.6.
_MOVED_TO_56: dict[str, str] = {
    "agent-coder.md": "f18de606d919a5fca8681f95b2121827eaebaeea5597b9e4a2e7a3d4ed219ffe",
    "agent-data.md": "654f186f51e4640fa00f5d255114678814614074351d7410faed3fbbebdf8179",
    "agent-designer.md": "2bdb43f09f01992ba2a362103faa9b291a02809e92f709d5ad93cf090bcf3e4c",
    "agent-docs.md": "242c29ce986e2844296ebf3a0fee934c4986a49489b2dd5ac87aef18cd8f9b26",
    "agent-explorer.md": "b983c191f03e8bfbf3c91e27a6b5d5249e2129cfb95c0a831c8377310ebe3959",
    "agent-manager.md": "cf65296af8a1072f8dbe4af6ca0cdceaf60649f41d624a3d39dd48287e9b3763",
    "agent-migration.md": "b919146fb1308024f16223343ed0aabbc81f4adeb11983b8c42bbe3216c9e5f0",
    "agent-planner.md": "911ad1f87c6d7650b5243fcf151b7e4dd7c5399fd962055be80ca19884d27dfe",
    "agent-release.md": "058e367c49b12362b78722ad5b0055bec4e6bb4d235cfe741cf2ceb4bad55198",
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
for _name, _hash in _MOVED_TO_56.items():
    OLD_AGENT_SEED_HASHES[_name] = OLD_AGENT_SEED_HASHES.get(_name, frozenset()) | {_hash}


_SEED_UPDATE_NOTES = {
    "agent-challenger.md": "the Challenger may ask the owner for one web page or more budget, and reads earlier runs of the ticket and the brain; it may also write one fact check, which the owner approves before it runs without network; an own action names its note, and a ticket draft has a title, the problem, the runs and what done means; a look also writes three plain texts for the owner: in short, what you get and the risk",
    "agent-manager.md": "the Board Manager names why a run is stuck and argues each option on its merits, and for tickets stuck at the same time says where the cause lies (this ticket, the repo's checks, mifal or unknown)",
    "agent-designer.md": "the designer follows rules for a foldable iPhone: centred text, menus inside the screen, safe areas and no overlap between 768 and 1100 px",
    "agent-planner.md": "the Planner lists its decisions, writes an API contract and suggests the Coder's model and effort, a design ticket's plan states its layout, and a question for the owner has one shape: where we are, what, why it matters, the answers with what you get and the catch, and the pick last",
    "agent-coder.md": "the Coder commits the API contract, knows what makes a test flaky and does not check a short number as missing from a whole dump",
    "agent-reviewer.md": "the reviewer checks feature toggles, the API contract, undeclared placeholders and what makes a test flaky",
    "agent-spec.md": "the Spec review checks the API contract and the plan's layout, and reads a design's shots as .webp or .png, reads the built shots of its run, says what the list left out, and answers the ticket's surface as a requirement",
}

for _name in _MOVED_TO_56:
    if _name != "agent-ui.md":
        _SEED_UPDATE_NOTES[_name] = _SEED_UPDATE_NOTES.get(_name, "the agent runs") + "; it now runs the newest Sonnet or Opus"


def _refresh_seed_agents(project: Project) -> list[str]:
    """Replace every agent file that is an unedited earlier seed with the current seed. Returns the file names replaced."""
    names: list[str] = []
    current = dict(_seed_files("agents"))
    for name, old in OLD_AGENT_SEED_HASHES.items():
        path, new = project.agents_dir / name, current.get(name)
        if new is None or not path.is_file():
            continue
        try:
            h = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue
        if h in old and h != hashlib.sha256(new.encode()).hexdigest():
            try:
                atomic_write(path, new)
            except OSError:
                # keep going: the files already replaced must still be reported
                log.exception("could not refresh the built-in agent %s", name)
                continue
            names.append(name)
    return names


def refreshed_seed_agent_names(project: Project) -> list[str]:
    """The same refresh as `refresh_seed_agents`, for when a repo is opened (#1287): returns the file names replaced.
    Only a file whose hash is in `OLD_AGENT_SEED_HASHES` is replaced; any other file is the owner's and is never touched."""
    return _refresh_seed_agents(project)


def refresh_seed_agents(project: Project) -> list[str]:
    """Replace `agents/agent-ui.md`, `agent-ux.md` and `agent-planner.md` with the current seed when the file is an
    unedited earlier seed (the design comparison moved to the Spec review, #606; the Planner's decisions, #621). A file a person edited is never touched."""
    return [
        f"Updated agents/{name} ({_SEED_UPDATE_NOTES.get(name, 'the Spec review compares with the design')})"
        for name in _refresh_seed_agents(project)
    ]


GITIGNORE = """\
# Runs, worktrees, traces and the engine lock: local state, never committed.
runtime/
# SQLite index/cache; the files are the source of truth.
mifal.db
mifal.db-*
# Unsaved editor drafts.
workflows/*/.draft.yaml
# Backups kept by older versions of mifal.
.backup/
"""

GITIGNORE_LINES = ("workflows/*/.draft.yaml", ".backup/")

CONFIG_HEADER = "# mifal per-repo config. `runtime:` holds overrides of the global settings (see Settings).\n"


def write_missing_seed_agents(project: Project) -> list[str]:
    """Write the built-in agents the repo does not have yet (#940), so an agent added after the repo was set up reaches it.
    Write-if-absent only: an existing file is never changed. Returns the names written."""
    project.agents_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in _seed_files("agents"):
        if not (project.agents_dir / name).exists():
            _write_if_absent(project.agents_dir / name, text)
            written.append(name)
    return written


def seed_repo(project: Project) -> list[str]:
    """Idempotently create the `.mifal/` layout, DB tables and built-in agents/checks/default workflow.
    Returns human notes for what was created (empty when everything was already there)."""
    notes: list[str] = []
    if not project.mifal_dir.exists():
        notes.append("Created .mifal/ with the default workflow, agents and checks")
    for d in (
        project.mifal_dir,
        project.agents_dir,
        project.checks_dir,
        WorkflowStore(project).root,
        project.mifal_dir / "context",
    ):
        d.mkdir(parents=True, exist_ok=True)

    _write_if_absent(project.config_path, CONFIG_HEADER)
    _write_if_absent(project.mifal_dir / ".gitignore", GITIGNORE)
    ensure_gitignore(project)

    write_missing_seed_agents(project)
    for name, text in _seed_files("checks"):
        _write_if_absent(project.checks_dir / name, text, executable=True)
    notes += refresh_seed_agents(project)

    engine = make_engine(project.db_path)
    create_tables(engine)
    try:
        with Session(engine) as session:
            ids = {c.path: c.id for c in scan_checks(project, session) if c.id}
        store = WorkflowStore(project)
        if not store.exists("default") and not store.ids():
            template = load_template("dev", ids)
            assert template is not None
            if has_pr_ci(project.root):  # #393: a repo with CI on pull requests waits for it before Done
                template = add_ci_node(template) or template
            meta = WorkflowMeta(
                id="default", name="Development", description="Plan, code, check and review GitHub issues",
                type="dev", created_at=iso(datetime.now(timezone.utc)),
            )
            store.create(meta, template, note="Created from the dev template")
            ensure_template_files(project, template)
            if not notes:
                notes.append("Created the default workflow")
        from .settings import get_setting

        before = get_setting(engine, merge_tests_default.SETTING_KEY)
        default = merge_tests_default.refresh(project, engine)
        if before != default.model_dump():  # only say it when it was chosen or changed: a re-seed stays quiet
            notes.append(f"Tests after a rebase: {merge_tests_default.describe(default)}")
    finally:
        engine.dispose()
    return notes


def ensure_gitignore(project: Project) -> bool:
    """Make sure `.mifal/.gitignore` has the phase-4 lines (the old `factories/*/.draft.yaml` stays harmless)."""
    gi = project.mifal_dir / ".gitignore"
    if not gi.is_file():
        return False
    text = gi.read_text(encoding="utf-8")
    present = {ln.strip() for ln in text.splitlines()}
    missing = [ln for ln in GITIGNORE_LINES if ln not in present]
    if not missing:
        return False
    atomic_write(gi, text.rstrip("\n") + "\n" + "\n".join(missing) + "\n")
    return True
