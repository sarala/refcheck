"""flags and Retraction Watch tables

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "flags",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("check_id", sa.String(length=36), nullable=False),
        sa.Column("check_code", sa.String(length=8), nullable=False),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("reference_idx", sa.Integer(), nullable=True),
        sa.Column("author_idx", sa.Integer(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["check_id"], ["checks.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_flags_check_id"), "flags", ["check_id"], unique=False)
    op.create_table(
        "retraction_watch",
        sa.Column("record_id", sa.String(length=20), nullable=False),
        sa.Column("original_doi", sa.String(length=255), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("journal", sa.Text(), nullable=True),
        sa.Column("authors", sa.JSON(), nullable=False),
        sa.Column("nature", sa.String(length=40), nullable=False),
        sa.Column("retraction_date", sa.Date(), nullable=True),
        sa.Column("retraction_doi", sa.String(length=255), nullable=True),
        sa.Column("original_date", sa.Date(), nullable=True),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("record_id"),
    )
    op.create_index(
        op.f("ix_retraction_watch_original_doi"), "retraction_watch", ["original_doi"], unique=False
    )
    op.create_table(
        "retraction_watch_authors",
        sa.Column("record_id", sa.String(length=20), nullable=False),
        sa.Column("name_key", sa.String(length=200), nullable=False),
        sa.ForeignKeyConstraint(["record_id"], ["retraction_watch.record_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("record_id", "name_key"),
    )
    op.create_index(
        op.f("ix_retraction_watch_authors_name_key"),
        "retraction_watch_authors",
        ["name_key"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_retraction_watch_authors_name_key"), table_name="retraction_watch_authors"
    )
    op.drop_table("retraction_watch_authors")
    op.drop_index(op.f("ix_retraction_watch_original_doi"), table_name="retraction_watch")
    op.drop_table("retraction_watch")
    op.drop_index(op.f("ix_flags_check_id"), table_name="flags")
    op.drop_table("flags")
