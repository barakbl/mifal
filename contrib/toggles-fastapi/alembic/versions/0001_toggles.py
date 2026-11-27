"""toggles, toggle_history and testers

Revision ID: 0001_toggles
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001_toggles"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "toggles",
        sa.Column("name", sa.String(100), primary_key=True),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="off"),
        sa.Column("ticket", sa.Integer, nullable=True),
        sa.Column("pr", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_by", sa.String(100), nullable=False, server_default=""),
    )
    op.create_table(
        "toggle_history",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(100), sa.ForeignKey("toggles.name", ondelete="CASCADE"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("by", sa.String(100), nullable=False, server_default=""),
        sa.Column("from_state", sa.String(16), nullable=True),
        sa.Column("to_state", sa.String(16), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
    )
    op.create_index("ix_toggle_history_name", "toggle_history", ["name"])
    op.create_table(
        "testers",
        sa.Column("ip", sa.String(64), primary_key=True),
        sa.Column("label", sa.String(200), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("testers")
    op.drop_index("ix_toggle_history_name", table_name="toggle_history")
    op.drop_table("toggle_history")
    op.drop_table("toggles")
