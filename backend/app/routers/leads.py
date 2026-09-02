import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import get_current_user
from app.models.crm import CrmLeadState
from app.models.lead import Lead, LeadScore, LeadSource
from app.models.mission import Mission, MissionRun
from app.models.research import OutreachDraft, ResearchNote
from app.models.user import User
from app.schemas.lead import (
    LeadContact,
    LeadDetailOut,
    LeadScoreOut,
    LeadSourceOut,
    LeadSummary,
    OutreachDraftOut,
    ResearchNoteOut,
)
from app.services.lead_service import build_research_note, build_outreach_draft

router = APIRouter(tags=["leads"])


async def _get_owned_run(db: AsyncSession, run_id: uuid.UUID, user: User) -> MissionRun:
    run = await db.get(MissionRun, run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission run not found")
    mission = await db.get(Mission, run.mission_id)
    if not mission or mission.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission run not found")
    return run


async def _get_owned_lead(db: AsyncSession, lead_id: uuid.UUID, user: User) -> Lead:
    lead = await db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    await _get_owned_run(db, lead.mission_run_id, user)
    return lead


async def _latest_score(db: AsyncSession, lead_id: uuid.UUID) -> LeadScore | None:
    result = await db.execute(
        select(LeadScore).where(LeadScore.lead_id == lead_id).order_by(LeadScore.created_at.desc()).limit(1)
    )
    return result.scalar_one_or_none()


async def _crm_status(db: AsyncSession, lead_id: uuid.UUID) -> str | None:
    state = await db.get(CrmLeadState, lead_id)
    return state.status if state else None


@router.get("/mission-runs/{run_id}/leads", response_model=list[LeadSummary])
async def list_run_leads(
    run_id: uuid.UUID,
    min_score: float | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_owned_run(db, run_id, current_user)

    result = await db.execute(
        select(Lead).where(Lead.mission_run_id == run_id, Lead.is_duplicate.is_(False))
    )
    leads = result.scalars().all()

    summaries = []
    for lead in leads:
        score = await _latest_score(db, lead.id)
        total_score = float(score.total_score) if score else None
        if min_score is not None and (total_score is None or total_score < min_score):
            continue

        sources_result = await db.execute(select(LeadSource.source_name).where(LeadSource.lead_id == lead.id))
        sources = [row[0] for row in sources_result.all()]

        reasons = []
        if score:
            for key, factor in score.factor_breakdown.items():
                if factor.get("raw", 0) >= 0.75:
                    reasons.append(factor.get("reason", key))

        summaries.append(
            LeadSummary(
                id=lead.id,
                org_name=lead.org_name,
                org_type=lead.org_type,
                distance_miles=float(lead.distance_miles) if lead.distance_miles is not None else None,
                category=lead.industry_category,
                description=lead.description,
                score=total_score,
                score_reasons=reasons[:3],
                contact=LeadContact(website=lead.website, email=lead.business_email, phone=lead.business_phone),
                sources=sources,
                recommended_action=lead.recommended_action,
                crm_status=await _crm_status(db, lead.id),
                rating=float(lead.rating) if lead.rating is not None else None,
                rating_count=lead.rating_count,
            )
        )

    summaries.sort(key=lambda s: (s.score is None, -(s.score or 0)))
    return summaries


@router.get("/leads/{lead_id}", response_model=LeadDetailOut)
async def get_lead(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = await _get_owned_lead(db, lead_id, current_user)
    score = await _latest_score(db, lead_id)

    research_result = await db.execute(
        select(ResearchNote).where(ResearchNote.lead_id == lead_id).order_by(ResearchNote.created_at.desc()).limit(1)
    )
    research = research_result.scalar_one_or_none()

    return LeadDetailOut(
        id=lead.id,
        mission_run_id=lead.mission_run_id,
        org_name=lead.org_name,
        org_type=lead.org_type,
        description=lead.description,
        industry_category=lead.industry_category,
        products_services=lead.products_services,
        address=lead.address,
        distance_miles=float(lead.distance_miles) if lead.distance_miles is not None else None,
        website=lead.website,
        business_email=lead.business_email,
        business_phone=lead.business_phone,
        relationship_type=lead.relationship_type,
        recommended_action=lead.recommended_action,
        qualification_status=lead.qualification_status,
        discovered_at=lead.discovered_at,
        score=LeadScoreOut.model_validate(score) if score else None,
        research=ResearchNoteOut.model_validate(research) if research else None,
        crm_status=await _crm_status(db, lead_id),
        rating=float(lead.rating) if lead.rating is not None else None,
        rating_count=lead.rating_count,
    )


@router.get("/leads/{lead_id}/sources", response_model=list[LeadSourceOut])
async def get_lead_sources(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_owned_lead(db, lead_id, current_user)
    result = await db.execute(select(LeadSource).where(LeadSource.lead_id == lead_id))
    return [LeadSourceOut.model_validate(s) for s in result.scalars().all()]


@router.post("/leads/{lead_id}/research", response_model=ResearchNoteOut)
async def research_lead(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = await _get_owned_lead(db, lead_id, current_user)

    existing = await db.execute(select(ResearchNote).where(ResearchNote.lead_id == lead_id).limit(1))
    if note := existing.scalar_one_or_none():
        return ResearchNoteOut.model_validate(note)

    score = await _latest_score(db, lead_id)
    note = build_research_note(lead, score)
    db.add(note)
    await db.commit()
    await db.refresh(note)
    return ResearchNoteOut.model_validate(note)


@router.post("/leads/{lead_id}/find-similar", status_code=status.HTTP_501_NOT_IMPLEMENTED)
async def find_similar_lead(
    lead_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Find Similar is not implemented in this build.",
    )


@router.post("/leads/{lead_id}/outreach", response_model=OutreachDraftOut, status_code=status.HTTP_201_CREATED)
async def generate_outreach(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = await _get_owned_lead(db, lead_id, current_user)
    draft = build_outreach_draft(lead)
    db.add(draft)
    await db.commit()
    await db.refresh(draft)
    return OutreachDraftOut.model_validate(draft)
