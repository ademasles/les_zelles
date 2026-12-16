"""People with a personal key, and who added each document and made each change.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    with op.batch_alter_table("documents") as batch:
        batch.add_column(sa.Column("added_by", sa.String(64), nullable=True))
    with op.batch_alter_table("feedback") as batch:
        batch.add_column(sa.Column("user_name", sa.String(64), nullable=True))
    with op.batch_alter_table("recap_reviews") as batch:
        batch.add_column(sa.Column("user_name", sa.String(64), nullable=True))


def downgrade() -> None:
    for table, column in (
        ("recap_reviews", "user_name"),
        ("feedback", "user_name"),
        ("documents", "added_by"),
    ):
        with op.batch_alter_table(table) as batch:
            batch.drop_column(column)
    op.drop_table("users")
