"""Deployments."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class DeploymentRow(SQLModel, table=True):
    """A commit that was deployed (Deploy manager, docs/prod.md). The newest row is "the last deployed commit"; the
    first row is the `baseline` one: the commit that was live when the table was created."""

    __tablename__ = "deployments"

    id: int | None = Field(default=None, primary_key=True)
    sha: str = Field(index=True)
    subject: str = ""
    source: str = "deploy"  # baseline | deploy
    included_json: str = "[]"  # the first-parent commits that deployment shipped
    excluded_json: str = "[]"  # the commits the person switched off on the deployment page
    job_id: str = ""
    release: str = ""
    at: str = ""
