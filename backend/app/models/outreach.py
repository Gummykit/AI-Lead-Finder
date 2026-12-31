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
    """An email address an organization has published, with the page it was
    found on: its own website, or a web search result showing an address on
    the organization's own domain. Never guessed or generated."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("lead_id", "email", name="uq_contacts_lead_email"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)  # shared | personal
    source_url: Mapped[str] = mapped_column(String, nullable=False)
    is_primary: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Mailbox(Base):
    """The account a user's outreach is sent from, over SMTP. One per user.
    The password (an app password) is stored encrypted, never in the clear."""

    __tablename__ = "mailboxes"

    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    email: Mapped[str] = mapped_column(String, nullable=False)
    smtp_host: Mapped[str] = mapped_column(String, nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, nullable=False)
    smtp_username: Mapped[str] = mapped_column(String, nullable=False)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default="10")
    timezone: Mapped[str] = mapped_column(String, nullable=False, server_default="America/New_York")
    paused: Mapped[bool] = mapped_column(server_default=false())
    last_error: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # smtp = signs in with the stored app password; microsoft = signs in
    # with Microsoft, and password_encrypted holds the refresh token instead.
    provider: Mapped[str] = mapped_column(String, nullable=False, server_default="smtp")
    # Where replies are read from (IMAP, same sign-in). Without it replies
    # can't be seen, so follow-ups are not sent.
    imap_host: Mapped[str | None] = mapped_column(String)
    imap_port: Mapped[int] = mapped_column(Integer, nullable=False, server_default="993")
    replies_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reply_check_error: Mapped[str | None] = mapped_column(Text)


class Suppression(Base):
    """An address or whole domain that must never be emailed.

    kind: email | domain.  reason: manual | unsubscribe | bounce
    """

    __tablename__ = "suppressions"
    __table_args__ = (UniqueConstraint("owner_id", "kind", "value", name="uq_suppressions_owner_kind_value"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    value: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False, server_default="manual")
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutreachSequence(Base):
    """One per lead: the state of preparing, approving and sending its emails.

    status: preparing | ready | approved | replied | finished | rejected
            | stopped | no_contact | needs_info | duplicate | failed

    ready    = drafts waiting for the user's review
    approved = the user approved the text; emails go out as they come due
    replied  = a person answered; nothing further is sent automatically
    finished = all three emails went out and nobody answered
    stopped  = ended early (opt-out, bounce, or stopped by the user)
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
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # Random, unguessable; identifies the sequence in its unsubscribe link.
    unsubscribe_token: Mapped[str | None] = mapped_column(String, unique=True)
    # Set by an out-of-office reply: no follow-up goes out before this time.
    hold_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutreachMessage(Base):
    """One email of a sequence.

    status: draft | approved | sending | sent | unclear | failed | cancelled

    sending = locked by a send run; unclear = the run could not tell whether
    the email went out, so it waits for the user instead of being retried.
    """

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
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    to_email: Mapped[str | None] = mapped_column(String)
    # Exactly what went out, footer included, kept as the record.
    sent_text: Mapped[str | None] = mapped_column(Text)
    smtp_message_id: Mapped[str | None] = mapped_column(String)
    send_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutreachReply(Base):
    """An email that arrived in answer to a sequence. Only mail matched to
    one of our own sent emails is ever stored; the rest of the inbox is not.

    kind: human | auto_reply | bounce
    category (set by the model, when that is switched on):
        interested | question | not_now | wrong_person | not_interested | unsubscribe
    answer_status: draft | sending | sent | unclear | failed
    """

    __tablename__ = "outreach_replies"
    __table_args__ = (UniqueConstraint("owner_id", "message_key", name="uq_outreach_replies_owner_message"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    sequence_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("outreach_sequences.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True)
    # The email's Message-ID (or a hash when it has none): stops the same
    # email being recorded twice.
    message_key: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    from_email: Mapped[str] = mapped_column(String, nullable=False)
    from_name: Mapped[str] = mapped_column(String, nullable=False, server_default="")
    subject: Mapped[str] = mapped_column(String, nullable=False, server_default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opted_out: Mapped[bool] = mapped_column(server_default=false())
    category: Mapped[str | None] = mapped_column(String)
    summary: Mapped[str | None] = mapped_column(Text)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The user's answer. Never sent without the user pressing send.
    answer_body: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    answer_suggested: Mapped[bool] = mapped_column(server_default=false())
    answer_status: Mapped[str] = mapped_column(String, nullable=False, server_default="draft")
    answer_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answer_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answer_sent_text: Mapped[str | None] = mapped_column(Text)
    answer_message_id: Mapped[str | None] = mapped_column(String)
    answer_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
