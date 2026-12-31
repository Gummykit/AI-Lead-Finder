import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, Text, false, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        CheckConstraint(
            "qualification_status IN ('pending','qualified','rejected')",
            name="ck_leads_qualification_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    mission_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("mission_runs.id"), nullable=False)
    canonical_lead_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"))
    org_name: Mapped[str] = mapped_column(String, nullable=False)
    org_type: Mapped[str | None] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    industry_category: Mapped[str | None] = mapped_column(String)
    products_services: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    address: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[float | None] = mapped_column()
    lng: Mapped[float | None] = mapped_column()
    distance_miles: Mapped[float | None] = mapped_column(Numeric)
    website: Mapped[str | None] = mapped_column(String)
    business_email: Mapped[str | None] = mapped_column(String)
    business_phone: Mapped[str | None] = mapped_column(String)
    # The background search for a contact email: None (not searched),
    # searching, found, or none (searched, nothing published).
    contact_search: Mapped[str | None] = mapped_column(String)
    rating: Mapped[float | None] = mapped_column(Numeric)
    rating_count: Mapped[int | None] = mapped_column()
    relationship_type: Mapped[str | None] = mapped_column(String)
    recommended_action: Mapped[str | None] = mapped_column(String)
    qualification_status: Mapped[str] = mapped_column(String, nullable=False, server_default="pending")
    disqualify_reason: Mapped[str | None] = mapped_column(Text)
    is_duplicate: Mapped[bool] = mapped_column(server_default=false())
    # True for leads produced by the mock generator (demo data). These are
    # not real organizations and must never be contacted.
    is_mock: Mapped[bool] = mapped_column(server_default=false())
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LeadSource(Base):
    __tablename__ = "lead_sources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False)
    source_name: Mapped[str] = mapped_column(String, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String)
    external_id: Mapped[str | None] = mapped_column(String)
    raw_payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LeadScore(Base):
    __tablename__ = "lead_scores"
    __table_args__ = (
        CheckConstraint("total_score BETWEEN 0 AND 100", name="ck_lead_scores_total_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False)
    total_score: Mapped[float] = mapped_column(Numeric, nullable=False)
    factor_breakdown: Mapped[dict] = mapped_column(JSONB, nullable=False)
    ai_reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    scoring_model: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventDetail(Base):
    __tablename__ = "event_details"

    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"), primary_key=True)
    event_name: Mapped[str] = mapped_column(String, nullable=False)
    event_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    venue: Mapped[str | None] = mapped_column(String)
    organizer: Mapped[str | None] = mapped_column(String)
    event_category: Mapped[str | None] = mapped_column(String)
    audience_info: Mapped[str | None] = mapped_column(Text)
    source_link: Mapped[str | None] = mapped_column(String)
