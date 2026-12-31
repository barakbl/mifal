"""Assemble the adapters the engine talks to (docs/phase2.md §15)."""

from __future__ import annotations

import os
from pathlib import Path

from ..config import Project
from ..schemas import RuntimeSettings
from .paths import RuntimePaths
from .ports import AgentRunner, Git, GitHub, Ports

FAKE_ENV = "MIFAL_FAKE"
FAKE_GITHUB_ENV = "MIFAL_FAKE_GITHUB"
FAKE_AGENT_ENV = "MIFAL_FAKE_AGENT"


def build_agent_runner() -> AgentRunner:
    """The agent runner for this process: the fake one under `MIFAL_FAKE` / `MIFAL_FAKE_AGENT`, else the SDK one."""
    fake_agent = os.environ.get(FAKE_AGENT_ENV)
    if os.environ.get(FAKE_ENV) == "1" or fake_agent:
        from .agent_fake import FakeAgentRunner

        return FakeAgentRunner(Path(fake_agent) if fake_agent else None)
    from .agent_sdk import SdkAgentRunner

    return SdkAgentRunner()


def build_ports(project: Project, settings: RuntimeSettings) -> Ports:
    fake_all = os.environ.get(FAKE_ENV) == "1"
    fake_github = os.environ.get(FAKE_GITHUB_ENV)
    fake_agent = os.environ.get(FAKE_AGENT_ENV)

    git: Git | None = None
    if (project.root / ".git").exists():
        from ..vcs.git import GitCli

        git = GitCli(project.root)

    github: GitHub | None
    if fake_all or fake_github:
        from ..github.fake import FakeGitHub

        github = FakeGitHub(Path(fake_github) if fake_github else RuntimePaths(project).fake_github_state)
    else:
        repo = settings.repo or (git.origin_repo() if git else None)
        if repo:
            from ..github.gh import GhCliGitHub

            github = GhCliGitHub(repo, cwd=project.root)
        else:
            github = None

    from .wall_agents import WalledAgents

    is_fake = bool(fake_all or fake_github or fake_agent)
    # #1472: the chat, setup and manager agents are no steps; their shell runs in the repo's wall (docs/security.md)
    agents = build_agent_runner()
    if not is_fake:  # a fake factory starts no program of a repo
        agents = WalledAgents(agents, project)

    from .checks_runner import ScriptCheckRunner

    from .phone_shots import GitPhoneShooter

    return Ports(
        github=github, git=git, agents=agents, checks=ScriptCheckRunner(), fake=is_fake,
        phone_shooter=None if is_fake else GitPhoneShooter(),  # a fake factory must not start a browser
    )
