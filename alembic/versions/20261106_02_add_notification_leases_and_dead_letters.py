"""Add notification leases, bounded retries, and dead-letter state.

Revision ID: 20261106_02
Revises: 20261106_01
Create Date: 2026-11-06
"""

import sqlalchemy as sa

from alembic import op

revision = "20261106_02"
down_revision = "20261106_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_notifications",
        sa.Column("status", sa.String(length=24), server_default=sa.text("'pending'"), nullable=False),
    )
    op.add_column(
        "order_notifications",
        sa.Column("attempt_count_at_last_redrive", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "order_notifications", sa.Column("redrive_count", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("order_notifications", sa.Column("claim_token", sa.String(length=36), nullable=True))
    op.add_column(
        "order_notifications",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "order_notifications",
        sa.Column("dead_lettered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "order_notifications",
        sa.Column("last_error_kind", sa.String(length=24), nullable=True),
    )
    op.drop_index("ix_order_notifications_next_attempt_at", table_name="order_notifications")
    op.create_index(
        "ix_order_notifications_status_next_attempt_at",
        "order_notifications",
        ["status", "next_attempt_at", "id"],
    )
    op.create_index(
        "ix_order_notifications_status_lease_expires_at",
        "order_notifications",
        ["status", "lease_expires_at", "id"],
    )
    op.create_check_constraint(
        "ck_order_notifications_status",
        "order_notifications",
        "status IN ('pending', 'processing', 'dead_letter')",
    )
    op.create_check_constraint(
        "ck_order_notifications_lease_state",
        "order_notifications",
        "(status = 'processing' AND claim_token IS NOT NULL AND lease_expires_at IS NOT NULL) "
        "OR (status <> 'processing' AND claim_token IS NULL AND lease_expires_at IS NULL)",
    )
    op.create_check_constraint(
        "ck_order_notifications_dead_letter_state",
        "order_notifications",
        "(status = 'dead_letter' AND dead_lettered_at IS NOT NULL) "
        "OR (status <> 'dead_letter' AND dead_lettered_at IS NULL)",
    )
    op.create_check_constraint(
        "ck_order_notifications_redrive_attempt_count",
        "order_notifications",
        "attempt_count_at_last_redrive <= attempt_count",
    )


def downgrade() -> None:
    has_outbox_rows = (
        op.get_bind()
        .execute(sa.text("SELECT EXISTS (SELECT 1 FROM order_notifications LIMIT 1)"))
        .scalar_one()
    )
    if has_outbox_rows:
        raise RuntimeError(
            "Cannot downgrade 20261106_02 while order_notifications contains records. "
            "Process or safely archive all Outbox records before retrying; delivery state was preserved."
        )
    op.drop_constraint("ck_order_notifications_redrive_attempt_count", "order_notifications", type_="check")
    op.drop_constraint("ck_order_notifications_dead_letter_state", "order_notifications", type_="check")
    op.drop_constraint("ck_order_notifications_lease_state", "order_notifications", type_="check")
    op.drop_constraint("ck_order_notifications_status", "order_notifications", type_="check")
    op.drop_index("ix_order_notifications_status_lease_expires_at", table_name="order_notifications")
    op.drop_index("ix_order_notifications_status_next_attempt_at", table_name="order_notifications")
    op.create_index(
        "ix_order_notifications_next_attempt_at",
        "order_notifications",
        ["next_attempt_at"],
    )
    op.drop_column("order_notifications", "last_error_kind")
    op.drop_column("order_notifications", "dead_lettered_at")
    op.drop_column("order_notifications", "lease_expires_at")
    op.drop_column("order_notifications", "claim_token")
    op.drop_column("order_notifications", "redrive_count")
    op.drop_column("order_notifications", "attempt_count_at_last_redrive")
    op.drop_column("order_notifications", "status")
