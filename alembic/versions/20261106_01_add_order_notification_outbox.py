"""Add a durable outbox for order notifications.

Revision ID: 20261106_01
Revises: 20261019_01
Create Date: 2026-11-06
"""

import sqlalchemy as sa

from alembic import op

revision = "20261106_01"
down_revision = "20261019_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "order_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("last_error", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("order_id", name="uq_order_notifications_order_id"),
    )
    op.create_index("ix_order_notifications_next_attempt_at", "order_notifications", ["next_attempt_at"])


def downgrade() -> None:
    has_outbox_rows = (
        op.get_bind()
        .execute(sa.text("SELECT EXISTS (SELECT 1 FROM order_notifications LIMIT 1)"))
        .scalar_one()
    )
    if has_outbox_rows:
        raise RuntimeError(
            "Cannot downgrade 20261106_01 while order_notifications contains records. "
            "Process or safely archive all Outbox records before retrying; no records were deleted."
        )
    op.drop_index("ix_order_notifications_next_attempt_at", table_name="order_notifications")
    op.drop_table("order_notifications")
