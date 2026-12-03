"""Cache product photos in PostgreSQL so the public API does not call Telegram.

Revision ID: 20261109_01
Revises: 20261106_02
Create Date: 2026-11-09
"""

import sqlalchemy as sa

from alembic import op

revision = "20261109_01"
down_revision = "20261106_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("photo_data", sa.LargeBinary(), nullable=True))
    op.add_column("products", sa.Column("photo_content_type", sa.String(length=32), nullable=True))


def downgrade() -> None:
    has_cached_photos = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM products "
                "WHERE photo_data IS NOT NULL OR photo_content_type IS NOT NULL)"
            )
        )
        .scalar_one()
    )
    if has_cached_photos:
        raise RuntimeError(
            "Cannot downgrade 20261109_01 while products contain cached photo assets. "
            "Export or safely archive those assets before retrying; the migration will not delete them."
        )
    op.drop_column("products", "photo_content_type")
    op.drop_column("products", "photo_data")
