import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, Text, false, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (
        CheckConstraint("lead_type IN ('vendor','organization','event')", name="ck_missions_lead_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    name: Mapped[str | None] = mapped_column(String)
    location_text: Mapped[str] = mapped_column(String, nullable=False)
    location_lat: Mapped[float | None] = mapped_column()
    location_lng: Mapped[float | None] = mapped_column()
    radius_miles: Mapped[float] = mapped_column(Numeric, nullable=False)
    lead_type: Mapped[str] = mapped_column(String, nullable=False)
    objective_text: Mapped[str] = mapped_column(Text, nullable=False)
    filters: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    is_recurring: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MissionRun(Base):
    __tablename__ = "mission_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','planning','discovering','extracting',"
            "'deduplicating','qualifying','scoring','completed','failed')",
            name="ck_mission_runs_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    mission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("missions.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="pending")
    search_strategies: Mapped[dict | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
