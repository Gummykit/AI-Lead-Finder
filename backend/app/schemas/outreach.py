import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SequenceStatus = Literal["preparing", "ready", "no_contact", "needs_info", "duplicate", "failed"]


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
    # body plus the sign-off, postal address and opt-out line, as it would be sent.
    full_text: str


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
    created_at: datetime
    updated_at: datetime


class PrepareSkipped(BaseModel):
    lead_id: uuid.UUID
    org_name: str
    reason: str


class PrepareSavedResult(BaseModel):
    queued: int
    skipped: list[PrepareSkipped]
