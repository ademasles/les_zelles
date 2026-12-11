"""Keep the estimator's changes to a drafted recap.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recap_reviews",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "document_id",
            sa.String(32),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("column_title", sa.Text, nullable=False),
        sa.Column("row_label", sa.Text, nullable=False),
        sa.Column("field", sa.String(64), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("new_value", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_recap_reviews_document_id", "recap_reviews", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_recap_reviews_document_id", "recap_reviews")
    op.drop_table("recap_reviews")
