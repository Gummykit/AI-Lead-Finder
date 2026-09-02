import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

LeadType = Literal["vendor", "organization", "event"]
RunStatus = Literal[
    "pending", "planning", "discovering", "extracting",
    "deduplicating", "qualifying", "scoring", "completed", "failed",
]


class MissionCreate(BaseModel):
    name: str | None = None
    location_text: str
    radius_miles: float
    lead_type: LeadType
    objective_text: str
    filters: dict[str, Any] = Field(default_factory=dict)


class MissionOut(BaseModel):
    id: uuid.UUID
    name: str | None
    location_text: str
    radius_miles: float
    lead_type: str
    objective_text: str
    filters: dict[str, Any]
    created_at: datetime

    model_config = {"from_attributes": True}


class MissionCreateResponse(BaseModel):
    mission: MissionOut
    mission_run_id: uuid.UUID


class MissionListItem(BaseModel):
    id: uuid.UUID
    name: str | None
    location_text: str
    radius_miles: float
    lead_type: str
    created_at: datetime
    latest_run_id: uuid.UUID | None = None
    latest_run_status: str | None = None
    lead_count: int = 0


class MissionRunOut(BaseModel):
    id: uuid.UUID
    mission_id: uuid.UUID
    status: RunStatus
    search_strategies: list[dict[str, Any]] | None
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None
    stats: dict[str, Any]

    model_config = {"from_attributes": True}
