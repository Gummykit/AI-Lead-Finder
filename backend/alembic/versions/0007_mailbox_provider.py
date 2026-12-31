"""mailboxes: how the app signs in (app password, or Microsoft sign-in)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-31

"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mailboxes", sa.Column("provider", sa.String, nullable=False, server_default="smtp"))


def downgrade() -> None:
    op.drop_column("mailboxes", "provider")
