"""public/agents/ and public/llms.txt (docs/site.md): the pages hang together, name nothing private, and cli.md is generated.

Pure file parsing and one in-process CLI call: no server, nothing timed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from cli_helpers import runner

from mifal import doctor
from mifal.cli import app
from mifal.config import Project
from mifal.db import create_tables, make_engine
from test_site import PUBLIC, ROOT, SITE_URL

AGENTS = PUBLIC / "agents"
LLMS = PUBLIC / "llms.txt"
PAGES = ("install.md", "cli.md", "concepts.md", "troubleshooting.md")
REGEN = "scripts/agent-docs.sh"
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")


def _pages() -> list[Path]:
    return [AGENTS / name for name in PAGES]


def _anchors(path: Path) -> set[str]:
    """GitHub-style anchors of the headings (outside fenced blocks)."""
    anchors: set[str] = set()
    fenced = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and (m := re.match(r"#{1,6}\s+(.*)", line)):
            slug = re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-")
            anchors.add(slug)
    return anchors


def _prose(path: Path) -> str:
    """The text without fenced blocks (a command in a block may show `[x](y)`)."""
    return re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)


def generated_cli_md() -> str:
    """What `scripts/agent-docs.sh` writes: the stdout of `mifal help --all --markdown`."""
    result = runner.invoke(app, ["help", "--all", "--markdown"])
    assert result.exit_code == 0, result.output
    return result.output


def _stale(committed: str) -> bool:
    return committed != generated_cli_md()


def test_the_pages_and_llms_txt_exist() -> None:
    for page in _pages():
        assert page.is_file(), page
    assert LLMS.is_file()


def test_relative_links_resolve_and_anchors_exist() -> None:
    for page in _pages():
        for target in LINK.findall(_prose(page)):
            if target.startswith(("http://", "https://")):
                continue
            file_part, _, anchor = target.partition("#")
            dest = (page.parent / file_part).resolve() if file_part else page
            assert dest.is_file(), f"{page.name}: {target} does not resolve"
            if anchor:
                assert anchor in _anchors(dest), f"{page.name}: {target} has no such heading"


def test_pages_link_to_each_other_with_relative_links() -> None:
    for name in ("install.md", "concepts.md", "troubleshooting.md"):
        links = LINK.findall(_prose(AGENTS / name))
        assert not [t for t in links if t.startswith(SITE_URL)], f"{name} uses an absolute link to the site"
    assert "(troubleshooting.md" in _prose(AGENTS / "install.md")
    assert "(cli.md)" in _prose(AGENTS / "concepts.md")


def test_llms_txt_follows_the_format_and_links_absolutely() -> None:
    text = LLMS.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == "# mifal"
    assert lines[2].startswith("> ")
    assert "## Docs" in lines
    urls = LINK.findall(text)
    assert urls
    for url in urls:
        assert url.startswith(("https://barakbl.github.io/mifal/", "https://github.com/barakbl/mifal")), url
    site_urls = [u for u in urls if u.startswith(SITE_URL)]
    for page in PAGES:
        assert f"{SITE_URL}agents/{page}" in site_urls, page
    for url in site_urls:
        rel = url[len(SITE_URL):]
        assert rel == "" or (PUBLIC / rel).is_file(), url


@pytest.mark.parametrize("path", [AGENTS / name for name in PAGES] + [LLMS], ids=lambda p: p.name)
def test_no_private_path_or_address(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for bad in ("/Users/", "/home/", "@gmail", "secret"):
        assert bad not in text, f"{path.name} contains {bad!r}"
    owners = set(re.findall(r"github\.com[/:]([\w.-]+)/([\w-]+)", text))
    assert owners <= {("barakbl", "mifal"), ("OWNER", "NAME")}, owners


def _doctor_ids(project: Project) -> set[str]:
    """The check ids `mifal doctor --json --repo` really returns: the CLI's machine checks and a repo's checks."""
    engine = make_engine(project.db_path)
    create_tables(engine)
    try:
        repo_ids = {c.id for c in doctor.run(project, None, engine).checks}
    finally:
        engine.dispose()
    return repo_ids | {c.id for c in doctor.run_local(project.root).checks}


def test_every_doctor_check_has_a_troubleshooting_section(project: Project) -> None:
    ids = _doctor_ids(project)
    assert {"git", "gh_auth", "uv", "node", "npm", "claude", "path", "mifal_home", "server", "port", "workflow"} <= ids, ids
    anchors = _anchors(AGENTS / "troubleshooting.md")
    assert not ids - anchors, f"troubleshooting.md has no section for {sorted(ids - anchors)}"


def test_doctor_json_links_to_the_troubleshooting_anchors() -> None:
    result = runner.invoke(app, ["doctor", "--json"])
    checks = json.loads(result.stdout)["checks"]
    anchors = _anchors(AGENTS / "troubleshooting.md")
    for c in checks:
        assert c["docs"] == f"{SITE_URL}agents/troubleshooting.md#{c['id']}", c
        assert c["id"] in anchors, c["id"]


def test_install_md_plugin_commands_match_the_marketplace() -> None:
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    names = {p["name"] for p in market["plugins"]}
    text = (AGENTS / "install.md").read_text(encoding="utf-8")
    assert "/plugin marketplace add barakbl/mifal" in text
    installs = re.findall(r"/plugin install ([\w-]+)@([\w-]+)", text)
    assert {n for n, _ in installs} == {"mifal", "mifal-brain"}
    for name, marketplace in installs:
        assert name in names and marketplace == market["name"]


def test_install_md_names_every_prerequisite_check() -> None:
    text = (AGENTS / "install.md").read_text(encoding="utf-8")
    for cmd in ("git --version", "gh --version", "gh auth status", "uv --version", "node --version",
                "npm --version", "claude --version", "mifal doctor --json", "mifal repo add",
                "mifal serve", "mifal service install", "scripts/install.sh"):
        assert cmd in text, cmd


def test_skill_points_at_the_pages() -> None:
    skill = (ROOT / "plugins/mifal/skills/run/SKILL.md").read_text(encoding="utf-8")
    assert f"{SITE_URL}agents/concepts.md" in skill
    assert f"{SITE_URL}agents/cli.md" in skill


def test_cli_md_is_the_generated_help() -> None:
    committed = (AGENTS / "cli.md").read_text(encoding="utf-8")
    assert not _stale(committed), f"public/agents/cli.md is out of date: run {REGEN}"


def test_a_stale_cli_md_is_detected() -> None:
    committed = (AGENTS / "cli.md").read_text(encoding="utf-8")
    assert _stale(committed + "an edit by hand\n")
    assert _stale(committed.replace("mifal serve", "mifal serve (edited)", 1))
