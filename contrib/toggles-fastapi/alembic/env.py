"""Alembic environment for the toggles tables. Copy `versions/0001_toggles.py` into your service's own migrations, or
point `version_locations` at this folder; `sqlalchemy.url` comes from the alembic config."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from mifal_toggles.models import Base

config = context.config
target_metadata = Base.metadata


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is None:
        connectable = engine_from_config(config.get_section(config.config_ini_section) or {}, prefix="sqlalchemy.", poolclass=pool.NullPool)
        with connectable.connect() as conn:
            context.configure(connection=conn, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    else:
        context.configure(connection=connectable, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
