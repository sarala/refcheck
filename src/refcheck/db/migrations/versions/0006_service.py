"""API clients, usage counters, demo and webhook columns

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_clients",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("llm_allowed", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("key_hash"),
    )
    op.create_table(
        "daily_usage",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("checks", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day"),
    )
    with op.batch_alter_table("checks") as batch:
        batch.add_column(
            sa.Column("source", sa.String(length=10), nullable=False, server_default="api")
        )
        batch.add_column(sa.Column("client_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("ip_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("callback_url", sa.Text(), nullable=True))
        batch.add_column(sa.Column("webhook_status", sa.String(length=20), nullable=True))
        batch.create_foreign_key("fk_checks_client_id", "api_clients", ["client_id"], ["id"])
        batch.create_index("ix_checks_client_id", ["client_id"])
        batch.create_index("ix_checks_ip_hash", ["ip_hash"])
        batch.drop_constraint("uq_checks_idempotency_key", type_="unique")
        batch.create_unique_constraint(
            "uq_checks_client_idempotency_key", ["client_id", "idempotency_key"]
        )


def downgrade() -> None:
    with op.batch_alter_table("checks") as batch:
        batch.drop_constraint("uq_checks_client_idempotency_key", type_="unique")
        batch.create_unique_constraint("uq_checks_idempotency_key", ["idempotency_key"])
        batch.drop_index("ix_checks_ip_hash")
        batch.drop_index("ix_checks_client_id")
        batch.drop_constraint("fk_checks_client_id", type_="foreignkey")
        for column in ("webhook_status", "callback_url", "ip_hash", "client_id", "source"):
            batch.drop_column(column)
    op.drop_table("daily_usage")
    op.drop_table("api_clients")
