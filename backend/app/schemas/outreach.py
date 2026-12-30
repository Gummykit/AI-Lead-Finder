import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SequenceStatus = Literal[
    "preparing", "ready", "approved", "rejected", "stopped", "no_contact", "needs_info", "duplicate", "failed"
]
MessageStatus = Literal["draft", "approved", "sending", "sent", "unclear", "failed", "cancelled"]


class SenderProfileIn(BaseModel):
    sender_name: str = Field(max_length=120)
    company: str = Field(max_length=160)
    offer: str = Field(max_length=1500)
    call_to_action: str = Field(max_length=400)
    postal_address: str = Field(max_length=400)
    signature: str = Field(default="", max_length=600)


class SenderProfileOut(SenderProfileIn):
    # True once every field the emails depend on is filled in.
    complete: bool


class OutreachStatusOut(BaseModel):
    llm_configured: bool
    llm_provider: str
    llm_model: str
    sender_profile_complete: bool
    # Sending (phase 2)
    sending_enabled: bool = False
    mailbox_connected: bool = False
    mailbox_paused: bool = False
    daily_limit: int = 0
    sent_today: int = 0
    in_send_window: bool = False
    unsubscribe_links: bool = False


class ContactOut(BaseModel):
    email: str
    kind: str
    source_url: str
    is_primary: bool

    model_config = {"from_attributes": True}


class MessageOut(BaseModel):
    step: int
    subject: str
    body: str
    # body plus the sign-off, postal address and opt-out line, as it would be
    # sent; for a sent email, exactly what went out.
    full_text: str
    status: MessageStatus = "draft"
    sent_at: datetime | None = None
    to_email: str | None = None
    send_error: str | None = None


class ProblemOut(BaseModel):
    step: int
    problem: str


class SequenceOut(BaseModel):
    id: uuid.UUID
    lead_id: uuid.UUID
    org_name: str
    website: str | None
    status: SequenceStatus
    reason: str | None
    contacts: list[ContactOut]
    pages_read: list[str]
    messages: list[MessageOut]
    problems: list[ProblemOut]
    llm_model: str | None
    llm_calls: int
    approved_at: datetime | None = None
    # For an approved sequence whose first email hasn't gone out: why it is waiting.
    hold_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class PrepareSkipped(BaseModel):
    lead_id: uuid.UUID
    org_name: str
    reason: str


class PrepareSavedResult(BaseModel):
    queued: int
    skipped: list[PrepareSkipped]


class MessageEditIn(BaseModel):
    # Only the first email's subject can be changed; follow-ups reply to it.
    subject: str | None = Field(default=None, max_length=200)
    body: str = Field(min_length=1, max_length=6000)


class ResolveIn(BaseModel):
    outcome: Literal["sent", "not_sent"]


class MailboxIn(BaseModel):
    email: str = Field(max_length=254)
    smtp_host: str = Field(max_length=253)
    smtp_port: int = 465
    # Defaults to the email address.
    smtp_username: str = Field(default="", max_length=254)
    # Leave empty when updating to keep the stored password.
    password: str = Field(default="", max_length=400)
    daily_limit: int = Field(default=10, ge=1, le=50)
    timezone: str = Field(default="America/New_York", max_length=64)
    paused: bool = False


class MailboxOut(BaseModel):
    connected: bool
    email: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_username: str = ""
    daily_limit: int = 10
    timezone: str = "America/New_York"
    paused: bool = False
    last_error: str | None = None
    verified_at: datetime | None = None


class PauseIn(BaseModel):
    paused: bool


class SuppressionIn(BaseModel):
    # An email address, or a domain to block everyone at it.
    value: str = Field(min_length=3, max_length=254)
    note: str = Field(default="", max_length=300)


class SuppressionOut(BaseModel):
    id: uuid.UUID
    kind: Literal["email", "domain"]
    value: str
    reason: Literal["manual", "unsubscribe", "bounce"]
    note: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class SendHeld(BaseModel):
    lead_id: uuid.UUID
    org_name: str
    reason: str


class SendPlanOut(BaseModel):
    # First emails a send run would send right now, and the ones it would hold back.
    will_send: int
    held: list[SendHeld]
