"""Add a Telegram photo file identifier to products.

Revision ID: 20261015_01
Revises: 20261010_01
Create Date: 2026-10-15
"""

import sqlalchemy as sa

from alembic import op

revision = "20261015_01"
down_revision = "20261010_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("photo_file_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "photo_file_id")
