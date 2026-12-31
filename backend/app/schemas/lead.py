import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class LeadContact(BaseModel):
    website: str | None
    email: str | None
    phone: str | None
    # searching | found | none, or null when no search has been made.
    email_search: str | None = None


class LeadSummary(BaseModel):
    id: uuid.UUID
    org_name: str
    org_type: str | None
    distance_miles: float | None
    category: str | None
    description: str | None
    score: float | None
    score_reasons: list[str]
    contact: LeadContact
    sources: list[str]
    recommended_action: str | None
    crm_status: str | None
    rating: float | None
    rating_count: int | None
    is_mock: bool = False


class LeadSourceOut(BaseModel):
    id: uuid.UUID
    source_name: str
    source_url: str | None
    external_id: str | None
    raw_payload: dict[str, Any]
    fetched_at: datetime

    model_config = {"from_attributes": True}


class ScoreFactor(BaseModel):
    weight: float
    raw: float
    points: float
    reason: str


class LeadScoreOut(BaseModel):
    total_score: float
    factor_breakdown: dict[str, ScoreFactor]
    ai_reasoning: str
    scoring_model: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ResearchEvidenceItem(BaseModel):
    claim: str
    source_url: str | None = None
    confidence: str
    # The organization's own words backing the claim; present on research
    # produced by the outreach agent, absent on older template notes.
    quote: str | None = None


class ResearchNoteOut(BaseModel):
    overview: str | None
    business_model: str | None
    geographic_coverage: str | None
    potential_relationship: str | None
    evidence: list[ResearchEvidenceItem] | None
    suggested_pitch: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class LeadDetailOut(BaseModel):
    id: uuid.UUID
    mission_run_id: uuid.UUID
    org_name: str
    org_type: str | None
    description: str | None
    industry_category: str | None
    products_services: list[str] | None
    address: str | None
    distance_miles: float | None
    website: str | None
    business_email: str | None
    business_phone: str | None
    contact_search: str | None = None
    relationship_type: str | None
    recommended_action: str | None
    qualification_status: str
    discovered_at: datetime
    score: LeadScoreOut | None
    research: ResearchNoteOut | None
    crm_status: str | None
    rating: float | None
    rating_count: int | None
    is_mock: bool = False
