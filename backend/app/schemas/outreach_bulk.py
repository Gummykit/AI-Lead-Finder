import uuid

from pydantic import BaseModel


class BulkOutreachRecipient(BaseModel):
    lead_id: uuid.UUID
    draft_id: uuid.UUID
    org_name: str
    business_email: str
    draft_text: str


class BulkOutreachSkipped(BaseModel):
    lead_id: uuid.UUID
    org_name: str
    reason: str


class BulkOutreachPreview(BaseModel):
    from_address: str
    recipients: list[BulkOutreachRecipient]
    skipped: list[BulkOutreachSkipped]


class BulkOutreachSendRequest(BaseModel):
    draft_ids: list[uuid.UUID]


class BulkOutreachSendResultItem(BaseModel):
    lead_id: uuid.UUID | None
    draft_id: uuid.UUID
    org_name: str
    outcome: str
    resend_message_id: str | None = None
    error: str | None = None


class BulkOutreachSendResult(BaseModel):
    sent_count: int
    failed_count: int
    results: list[BulkOutreachSendResultItem]
