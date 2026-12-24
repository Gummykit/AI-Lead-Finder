"""outreach agent phase 1: mock flag, sender profile, contacts, sequences

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-23

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("is_mock", sa.Boolean, nullable=False, server_default=sa.false()))
    # Until now neither live source (Google Places, Tavily) ever supplied an
    # email, so any existing lead that has one came from the mock generator.
    op.execute("UPDATE leads SET is_mock = true WHERE business_email IS NOT NULL")

    op.create_table(
        "sender_profiles",
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("sender_name", sa.String, nullable=False, server_default=""),
        sa.Column("company", sa.String, nullable=False, server_default=""),
        sa.Column("offer", sa.Text, nullable=False, server_default=""),
        sa.Column("call_to_action", sa.Text, nullable=False, server_default=""),
        sa.Column("postal_address", sa.Text, nullable=False, server_default=""),
        sa.Column("signature", sa.Text, nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "contacts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.func.gen_random_uuid()),
        sa.Column("lead_id", UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("email", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("source_url", sa.String, nullable=False),
        sa.Column("is_primary", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("lead_id", "email", name="uq_contacts_lead_email"),
    )
    op.create_index("ix_contacts_lead_id", "contacts", ["lead_id"])

    op.create_table(
        "outreach_sequences",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.func.gen_random_uuid()),
        sa.Column("lead_id", UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False, unique=True),
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String, nullable=False, server_default="preparing"),
        sa.Column("reason", sa.Text),
        sa.Column("org_key", sa.String),
        sa.Column("pages_read", JSONB, nullable=False, server_default="[]"),
        sa.Column("problems", JSONB, nullable=False, server_default="[]"),
        sa.Column("llm_model", sa.String),
        sa.Column("llm_calls", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_outreach_sequences_owner_id", "outreach_sequences", ["owner_id"])
    op.create_index("ix_outreach_sequences_org_key", "outreach_sequences", ["org_key"])

    op.create_table(
        "outreach_messages",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.func.gen_random_uuid()),
        sa.Column(
            "sequence_id",
            UUID(as_uuid=True),
            sa.ForeignKey("outreach_sequences.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step", sa.Integer, nullable=False),
        sa.Column("subject", sa.String, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("status", sa.String, nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("sequence_id", "step", name="uq_outreach_messages_sequence_step"),
    )
    op.create_index("ix_outreach_messages_sequence_id", "outreach_messages", ["sequence_id"])


def downgrade() -> None:
    op.drop_table("outreach_messages")
    op.drop_table("outreach_sequences")
    op.drop_table("contacts")
    op.drop_table("sender_profiles")
    op.drop_column("leads", "is_mock")
