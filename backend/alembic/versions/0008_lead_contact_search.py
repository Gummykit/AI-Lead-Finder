"""leads: where the background search for a contact email stands

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-31

"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("contact_search", sa.String, nullable=True))


def downgrade() -> None:
    op.drop_column("leads", "contact_search")
