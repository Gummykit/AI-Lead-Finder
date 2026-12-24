import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

CrmStatus = Literal[
    "discovered", "qualified", "saved", "contacted",
    "responded", "interested", "negotiating", "onboarded", "dead",
]

# Columns actually rendered on the Pipeline board design.
BOARD_COLUMNS: list[CrmStatus] = ["saved", "contacted", "responded", "interested", "negotiating", "onboarded"]


class CrmUpdate(BaseModel):
    status: CrmStatus | None = None
    next_action: str | None = None
    follow_up_at: datetime | None = None
    last_contact_at: datetime | None = None
    note: str | None = None


class CrmStateOut(BaseModel):
    lead_id: uuid.UUID
    owner_id: uuid.UUID | None
    status: str
    next_action: str | None
    follow_up_at: datetime | None
    last_contact_at: datetime | None
    updated_at: datetime

    model_config = {"from_attributes": True}


class CrmHistoryItem(BaseModel):
    id: uuid.UUID
    from_status: str | None
    to_status: str
    note: str | None
    changed_at: datetime

    model_config = {"from_attributes": True}


class PipelineCard(BaseModel):
    lead_id: uuid.UUID
    org_name: str
    category: str | None
    score: float | None
    owner_initials: str | None
    last_activity: datetime
    website: str | None
    email: str | None
    phone: str | None
    distance_miles: float | None


class PipelineColumn(BaseModel):
    status: CrmStatus
    label: str
    cards: list[PipelineCard]


class PipelineBoard(BaseModel):
    columns: list[PipelineColumn]
