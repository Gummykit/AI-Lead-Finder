"""outreach agent phase 2: mailboxes, do-not-contact list, approval and send records

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-30

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mailboxes",
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("email", sa.String, nullable=False),
        sa.Column("smtp_host", sa.String, nullable=False),
        sa.Column("smtp_port", sa.Integer, nullable=False),
        sa.Column("smtp_username", sa.String, nullable=False),
        sa.Column("password_encrypted", sa.Text, nullable=False),
        sa.Column("daily_limit", sa.Integer, nullable=False, server_default="10"),
        sa.Column("timezone", sa.String, nullable=False, server_default="America/New_York"),
        sa.Column("paused", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("last_error", sa.Text),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "suppressions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.func.gen_random_uuid()),
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("value", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False, server_default="manual"),
        sa.Column("note", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("owner_id", "kind", "value", name="uq_suppressions_owner_kind_value"),
    )
    op.create_index("ix_suppressions_owner_id", "suppressions", ["owner_id"])

    op.add_column("outreach_sequences", sa.Column("approved_at", sa.DateTime(timezone=True)))
    op.add_column("outreach_sequences", sa.Column("approved_by", UUID(as_uuid=True), sa.ForeignKey("users.id")))
    op.add_column("outreach_sequences", sa.Column("unsubscribe_token", sa.String))
    op.create_unique_constraint("uq_outreach_sequences_unsubscribe_token", "outreach_sequences", ["unsubscribe_token"])

    op.add_column("outreach_messages", sa.Column("locked_at", sa.DateTime(timezone=True)))
    op.add_column("outreach_messages", sa.Column("sent_at", sa.DateTime(timezone=True)))
    op.add_column("outreach_messages", sa.Column("to_email", sa.String))
    op.add_column("outreach_messages", sa.Column("sent_text", sa.Text))
    op.add_column("outreach_messages", sa.Column("smtp_message_id", sa.String))
    op.add_column("outreach_messages", sa.Column("send_error", sa.Text))


def downgrade() -> None:
    for column in ("send_error", "smtp_message_id", "sent_text", "to_email", "sent_at", "locked_at"):
        op.drop_column("outreach_messages", column)
    op.drop_constraint("uq_outreach_sequences_unsubscribe_token", "outreach_sequences", type_="unique")
    for column in ("unsubscribe_token", "approved_by", "approved_at"):
        op.drop_column("outreach_sequences", column)
    op.drop_table("suppressions")
    op.drop_table("mailboxes")
