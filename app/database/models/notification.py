from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class OrderNotification(Base):
    """Durable outbox entry for the administrator notification sent after checkout."""

    __tablename__ = "order_notifications"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_order_notifications_order_id"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'dead_letter')",
            name="ck_order_notifications_status",
        ),
        CheckConstraint(
            "(status = 'processing' AND claim_token IS NOT NULL AND lease_expires_at IS NOT NULL) "
            "OR (status <> 'processing' AND claim_token IS NULL AND lease_expires_at IS NULL)",
            name="ck_order_notifications_lease_state",
        ),
        CheckConstraint(
            "(status = 'dead_letter' AND dead_lettered_at IS NOT NULL) "
            "OR (status <> 'dead_letter' AND dead_lettered_at IS NULL)",
            name="ck_order_notifications_dead_letter_state",
        ),
        CheckConstraint(
            "attempt_count_at_last_redrive <= attempt_count",
            name="ck_order_notifications_redrive_attempt_count",
        ),
        Index(
            "ix_order_notifications_status_next_attempt_at",
            "status",
            "next_attempt_at",
            "id",
        ),
        Index(
            "ix_order_notifications_status_lease_expires_at",
            "status",
            "lease_expires_at",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="pending", server_default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempt_count_at_last_redrive: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    redrive_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=func.now(), server_default=func.now()
    )
    claim_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dead_lettered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_kind: Mapped[str | None] = mapped_column(String(24), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
