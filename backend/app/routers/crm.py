import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.deps import get_current_user
from app.models.crm import CrmLeadState, CrmStatusHistory
from app.models.lead import Lead, LeadScore
from app.models.mission import Mission, MissionRun
from app.models.user import User
from app.schemas.crm import (
    BOARD_COLUMNS,
    CrmHistoryItem,
    CrmStateOut,
    CrmUpdate,
    PipelineBoard,
    PipelineCard,
    PipelineColumn,
)

router = APIRouter(tags=["crm"])

COLUMN_LABELS = {
    "saved": "Saved",
    "contacted": "Contacted",
    "responded": "Responded",
    "interested": "Interested",
    "negotiating": "Negotiating",
    "onboarded": "Onboarded",
}


async def _get_owned_lead(db: AsyncSession, lead_id: uuid.UUID, user: User) -> Lead:
    lead = await db.get(Lead, lead_id)
    if not lead:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    run = await db.get(MissionRun, lead.mission_run_id)
    mission = await db.get(Mission, run.mission_id) if run else None
    if not mission or mission.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    return lead


@router.post("/leads/{lead_id}/crm/save", response_model=CrmStateOut, status_code=status.HTTP_201_CREATED)
async def save_lead(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_owned_lead(db, lead_id, current_user)

    existing = await db.get(CrmLeadState, lead_id)
    if existing:
        return CrmStateOut.model_validate(existing)

    state = CrmLeadState(lead_id=lead_id, owner_id=current_user.id, status="saved")
    db.add(state)
    db.add(CrmStatusHistory(lead_id=lead_id, from_status=None, to_status="saved", changed_by=current_user.id))
    await db.commit()
    await db.refresh(state)
    return CrmStateOut.model_validate(state)


@router.patch("/leads/{lead_id}/crm", response_model=CrmStateOut)
async def update_crm_state(
    lead_id: uuid.UUID,
    payload: CrmUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_owned_lead(db, lead_id, current_user)

    state = await db.get(CrmLeadState, lead_id)
    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead is not saved to the pipeline yet")

    old_status = state.status
    if payload.status and payload.status != old_status:
        state.status = payload.status
        db.add(
            CrmStatusHistory(
                lead_id=lead_id,
                from_status=old_status,
                to_status=payload.status,
                note=payload.note,
                changed_by=current_user.id,
            )
        )
    if payload.next_action is not None:
        state.next_action = payload.next_action
    if payload.follow_up_at is not None:
        state.follow_up_at = payload.follow_up_at
    if payload.last_contact_at is not None:
        state.last_contact_at = payload.last_contact_at

    state.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(state)
    return CrmStateOut.model_validate(state)


@router.get("/leads/{lead_id}/crm/history", response_model=list[CrmHistoryItem])
async def get_crm_history(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await _get_owned_lead(db, lead_id, current_user)
    result = await db.execute(
        select(CrmStatusHistory).where(CrmStatusHistory.lead_id == lead_id).order_by(CrmStatusHistory.changed_at)
    )
    return [CrmHistoryItem.model_validate(h) for h in result.scalars().all()]


@router.get("/crm/pipeline", response_model=PipelineBoard)
async def get_pipeline(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(CrmLeadState, Lead)
        .join(Lead, Lead.id == CrmLeadState.lead_id)
        .join(MissionRun, MissionRun.id == Lead.mission_run_id)
        .join(Mission, Mission.id == MissionRun.mission_id)
        .where(Mission.owner_id == current_user.id, CrmLeadState.status.in_(BOARD_COLUMNS))
    )
    rows = result.all()

    columns: dict[str, list[PipelineCard]] = {status_: [] for status_ in BOARD_COLUMNS}
    for state, lead in rows:
        score_result = await db.execute(
            select(LeadScore).where(LeadScore.lead_id == lead.id).order_by(LeadScore.created_at.desc()).limit(1)
        )
        score = score_result.scalar_one_or_none()
        owner = current_user.display_name
        initials = "".join(part[0].upper() for part in owner.split()[:2]) if owner else None

        columns[state.status].append(
            PipelineCard(
                lead_id=lead.id,
                org_name=lead.org_name,
                category=lead.industry_category,
                score=float(score.total_score) if score else None,
                owner_initials=initials,
                last_activity=state.updated_at,
                website=lead.website,
                email=lead.business_email,
                phone=lead.business_phone,
                distance_miles=float(lead.distance_miles) if lead.distance_miles is not None else None,
            )
        )

    board = [
        PipelineColumn(status=status_, label=COLUMN_LABELS[status_], cards=columns[status_])
        for status_ in BOARD_COLUMNS
    ]
    return PipelineBoard(columns=board)
