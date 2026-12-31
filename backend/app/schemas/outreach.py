import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SequenceStatus = Literal[
    "preparing",
    "ready",
    "approved",
    "replied",
    "finished",
    "rejected",
    "stopped",
    "no_contact",
    "needs_info",
    "duplicate",
    "failed",
]
ReplyKind = Literal["human", "auto_reply", "bounce"]
ReplyCategory = Literal["interested", "question", "not_now", "wrong_person", "not_interested", "unsubscribe"]
AnswerStatus = Literal["draft", "sending", "sent", "unclear", "failed"]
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
    # Replies (phase 3)
    reply_checking: bool = False
    replies_checked_at: datetime | None = None
    reply_check_error: str | None = None
    reply_ai_enabled: bool = False
    # Replies from people that are still waiting for the user.
    replies_waiting: int = 0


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
    # For an approved follow-up that hasn't gone out: the earliest it will.
    due_at: datetime | None = None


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
    # For an approved sequence: why its next email is waiting, and which one that is.
    hold_reason: str | None = None
    next_step: int | None = None
    # Set by an out-of-office reply: follow-ups wait until then.
    hold_until: datetime | None = None
    reply_count: int = 0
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
    # Where replies are read (IMAP, port 993, same sign-in). Left empty, it
    # is worked out from the sending server where that is possible.
    imap_host: str = Field(default="", max_length=253)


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
    imap_host: str = ""
    replies_checked_at: datetime | None = None
    reply_check_error: str | None = None
    # smtp = app password; microsoft = signed in with Microsoft.
    provider: Literal["smtp", "microsoft"] = "smtp"
    # Whether this server is set up for "Connect with Microsoft".
    microsoft_available: bool = False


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


class ReplyOut(BaseModel):
    id: uuid.UUID
    sequence_id: uuid.UUID
    lead_id: uuid.UUID
    org_name: str
    kind: ReplyKind
    from_email: str
    from_name: str
    subject: str
    body: str
    received_at: datetime
    opted_out: bool
    category: ReplyCategory | None
    summary: str | None
    handled: bool
    answer_body: str
    # True while the answer text is the model's suggestion, unedited.
    answer_suggested: bool
    answer_status: AnswerStatus
    answer_sent_at: datetime | None
    answer_error: str | None
    # Why an answer can't be sent to this person right now, if it can't.
    answer_blocked: str | None = None


class AnswerEditIn(BaseModel):
    body: str = Field(max_length=6000)


class HandledIn(BaseModel):
    handled: bool


class ReplyCheckOut(BaseModel):
    ok: bool
    new: int
    error: str | None
    checked_at: datetime | None


class MicrosoftStartIn(BaseModel):
    # The address of the page to come back to, e.g. https://app.example.com
    return_to: str = Field(max_length=300)


class MicrosoftStartOut(BaseModel):
    url: str
