"""add rating and rating_count to leads

Revision ID: 0002
Revises: 0001
Create Date: 2026-08-25

"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("rating", sa.Numeric, nullable=True))
    op.add_column("leads", sa.Column("rating_count", sa.Integer, nullable=True))


def downgrade() -> None:
    op.drop_column("leads", "rating_count")
    op.drop_column("leads", "rating")
