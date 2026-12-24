import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, false, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class SenderProfile(Base):
    """Who outreach emails come from. One per user."""

    __tablename__ = "sender_profiles"

    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    sender_name: Mapped[str] = mapped_column(String, nullable=False, server_default="")
    company: Mapped[str] = mapped_column(String, nullable=False, server_default="")
    offer: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    call_to_action: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    postal_address: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    signature: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Contact(Base):
    """An email address published on a lead's own website, with the page it
    was found on. Never guessed or generated."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("lead_id", "email", name="uq_contacts_lead_email"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)  # shared | personal
    source_url: Mapped[str] = mapped_column(String, nullable=False)
    is_primary: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutreachSequence(Base):
    """One per lead: the state of preparing (and, later, sending) its emails.

    status: preparing | ready | no_contact | needs_info | duplicate | failed
    """

    __tablename__ = "outreach_sequences"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False, unique=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="preparing")
    reason: Mapped[str | None] = mapped_column(Text)
    # Website host, used to keep to one sequence per organization even when
    # several missions find the same place.
    org_key: Mapped[str | None] = mapped_column(String, index=True)
    pages_read: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    problems: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    llm_model: Mapped[str | None] = mapped_column(String)
    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutreachMessage(Base):
    __tablename__ = "outreach_messages"
    __table_args__ = (UniqueConstraint("sequence_id", "step", name="uq_outreach_messages_sequence_step"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    sequence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outreach_sequences.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step: Mapped[int] = mapped_column(Integer, nullable=False)  # 1 first email, 2 and 3 follow-ups
    subject: Mapped[str] = mapped_column(String, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, server_default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
