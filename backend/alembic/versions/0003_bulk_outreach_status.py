"""extend outreach_drafts status for bulk send tracking

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-25

"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_outreach_drafts_status", "outreach_drafts", type_="check")
    op.create_check_constraint(
        "ck_outreach_drafts_status",
        "outreach_drafts",
        "status IN ('draft','approved','sending','sent','failed','rejected')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_outreach_drafts_status", "outreach_drafts", type_="check")
    op.create_check_constraint(
        "ck_outreach_drafts_status",
        "outreach_drafts",
        "status IN ('draft','approved','sent','rejected')",
    )
