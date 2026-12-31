"""outreach agent phase 3: reply checking, follow-ups and answers

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-31

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("mailboxes", sa.Column("imap_host", sa.String))
    op.add_column("mailboxes", sa.Column("imap_port", sa.Integer, nullable=False, server_default="993"))
    op.add_column("mailboxes", sa.Column("replies_checked_at", sa.DateTime(timezone=True)))
    op.add_column("mailboxes", sa.Column("reply_check_error", sa.Text))

    op.add_column("outreach_sequences", sa.Column("hold_until", sa.DateTime(timezone=True)))

    op.create_table(
        "outreach_replies",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.func.gen_random_uuid()),
        sa.Column(
            "sequence_id", UUID(as_uuid=True), sa.ForeignKey("outreach_sequences.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("message_key", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("from_email", sa.String, nullable=False),
        sa.Column("from_name", sa.String, nullable=False, server_default=""),
        sa.Column("subject", sa.String, nullable=False, server_default=""),
        sa.Column("body", sa.Text, nullable=False, server_default=""),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opted_out", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("category", sa.String),
        sa.Column("summary", sa.Text),
        sa.Column("handled_at", sa.DateTime(timezone=True)),
        sa.Column("answer_body", sa.Text, nullable=False, server_default=""),
        sa.Column("answer_suggested", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("answer_status", sa.String, nullable=False, server_default="draft"),
        sa.Column("answer_locked_at", sa.DateTime(timezone=True)),
        sa.Column("answer_sent_at", sa.DateTime(timezone=True)),
        sa.Column("answer_sent_text", sa.Text),
        sa.Column("answer_message_id", sa.String),
        sa.Column("answer_error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("owner_id", "message_key", name="uq_outreach_replies_owner_message"),
    )
    op.create_index("ix_outreach_replies_owner_id", "outreach_replies", ["owner_id"])
    op.create_index("ix_outreach_replies_sequence_id", "outreach_replies", ["sequence_id"])


def downgrade() -> None:
    op.drop_table("outreach_replies")
    op.drop_column("outreach_sequences", "hold_until")
    op.drop_column("mailboxes", "reply_check_error")
    op.drop_column("mailboxes", "replies_checked_at")
    op.drop_column("mailboxes", "imap_port")
    op.drop_column("mailboxes", "imap_host")
