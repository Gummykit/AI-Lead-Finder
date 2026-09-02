"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-08-23

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("email", sa.String, nullable=False, unique=True),
        sa.Column("password_hash", sa.String, nullable=False),
        sa.Column("display_name", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "missions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String),
        sa.Column("location_text", sa.String, nullable=False),
        sa.Column("location_lat", sa.Float),
        sa.Column("location_lng", sa.Float),
        sa.Column("radius_miles", sa.Numeric, nullable=False),
        sa.Column("lead_type", sa.String, nullable=False),
        sa.Column("objective_text", sa.Text, nullable=False),
        sa.Column("filters", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.Column("is_recurring", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("lead_type IN ('vendor','organization','event')", name="ck_missions_lead_type"),
    )

    op.create_table(
        "mission_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("mission_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("missions.id"), nullable=False),
        sa.Column("status", sa.String, nullable=False, server_default="pending"),
        sa.Column("search_strategies", postgresql.JSONB),
        sa.Column("error_message", sa.Text),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("stats", postgresql.JSONB, nullable=False, server_default="{}"),
        sa.CheckConstraint(
            "status IN ('pending','planning','discovering','extracting',"
            "'deduplicating','qualifying','scoring','completed','failed')",
            name="ck_mission_runs_status",
        ),
    )

    op.create_table(
        "leads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("mission_run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mission_runs.id"), nullable=False),
        sa.Column("canonical_lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id")),
        sa.Column("org_name", sa.String, nullable=False),
        sa.Column("org_type", sa.String),
        sa.Column("description", sa.Text),
        sa.Column("industry_category", sa.String),
        sa.Column("products_services", postgresql.ARRAY(sa.Text)),
        sa.Column("address", sa.Text),
        sa.Column("lat", sa.Float),
        sa.Column("lng", sa.Float),
        sa.Column("distance_miles", sa.Numeric),
        sa.Column("website", sa.String),
        sa.Column("business_email", sa.String),
        sa.Column("business_phone", sa.String),
        sa.Column("relationship_type", sa.String),
        sa.Column("recommended_action", sa.String),
        sa.Column("qualification_status", sa.String, nullable=False, server_default="pending"),
        sa.Column("disqualify_reason", sa.Text),
        sa.Column("is_duplicate", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("discovered_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("last_updated", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint(
            "qualification_status IN ('pending','qualified','rejected')",
            name="ck_leads_qualification_status",
        ),
    )
    op.create_index("idx_leads_mission_run", "leads", ["mission_run_id"])
    op.execute(
        "CREATE INDEX idx_leads_org_name_trgm ON leads USING gin (org_name gin_trgm_ops)"
    )
    op.create_index("idx_leads_geo", "leads", ["lat", "lng"])

    op.create_table(
        "lead_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("source_name", sa.String, nullable=False),
        sa.Column("source_url", sa.String),
        sa.Column("external_id", sa.String),
        sa.Column("raw_payload", postgresql.JSONB, nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "lead_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("total_score", sa.Numeric, nullable=False),
        sa.Column("factor_breakdown", postgresql.JSONB, nullable=False),
        sa.Column("ai_reasoning", sa.Text, nullable=False),
        sa.Column("scoring_model", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint("total_score BETWEEN 0 AND 100", name="ck_lead_scores_total_score"),
    )
    op.create_index("idx_lead_scores_lead", "lead_scores", ["lead_id", "created_at"])

    op.create_table(
        "event_details",
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), primary_key=True),
        sa.Column("event_name", sa.String, nullable=False),
        sa.Column("event_datetime", sa.DateTime(timezone=True)),
        sa.Column("venue", sa.String),
        sa.Column("organizer", sa.String),
        sa.Column("event_category", sa.String),
        sa.Column("audience_info", sa.Text),
        sa.Column("source_link", sa.String),
    )

    op.create_table(
        "research_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("overview", sa.Text),
        sa.Column("business_model", sa.Text),
        sa.Column("geographic_coverage", sa.Text),
        sa.Column("potential_relationship", sa.Text),
        sa.Column("evidence", postgresql.JSONB),
        sa.Column("suggested_pitch", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "outreach_drafts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("channel", sa.String, nullable=False),
        sa.Column("draft_text", sa.Text, nullable=False),
        sa.Column("status", sa.String, nullable=False, server_default="draft"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('draft','approved','sent','rejected')", name="ck_outreach_drafts_status"),
    )

    op.create_table(
        "crm_lead_state",
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), primary_key=True),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("status", sa.String, nullable=False, server_default="discovered"),
        sa.Column("next_action", sa.Text),
        sa.Column("follow_up_at", sa.DateTime(timezone=True)),
        sa.Column("last_contact_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('discovered','qualified','saved','contacted',"
            "'responded','interested','negotiating','onboarded','dead')",
            name="ck_crm_lead_state_status",
        ),
    )

    op.create_table(
        "crm_status_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("from_status", sa.String),
        sa.Column("to_status", sa.String, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("changed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("crm_status_history")
    op.drop_table("crm_lead_state")
    op.drop_table("outreach_drafts")
    op.drop_table("research_notes")
    op.drop_table("event_details")
    op.drop_index("idx_lead_scores_lead", table_name="lead_scores")
    op.drop_table("lead_scores")
    op.drop_table("lead_sources")
    op.drop_index("idx_leads_geo", table_name="leads")
    op.execute("DROP INDEX IF EXISTS idx_leads_org_name_trgm")
    op.drop_index("idx_leads_mission_run", table_name="leads")
    op.drop_table("leads")
    op.drop_table("mission_runs")
    op.drop_table("missions")
    op.drop_table("users")
