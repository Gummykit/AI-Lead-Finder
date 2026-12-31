import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_current_user
from app.db import get_db
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.user import User
from app.schemas.mission import (
    MissionCreate,
    MissionCreateResponse,
    MissionListItem,
    MissionOut,
    MissionRunOut,
)
from app.tasks.contact_tasks import find_contacts_for_run, is_running
from app.tasks.mission_run_tasks import run_mission

router = APIRouter(tags=["missions"])


@router.post("/missions", response_model=MissionCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_mission(
    payload: MissionCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = Mission(
        owner_id=current_user.id,
        name=payload.name,
        location_text=payload.location_text,
        radius_miles=payload.radius_miles,
        lead_type=payload.lead_type,
        objective_text=payload.objective_text,
        filters=payload.filters,
    )
    db.add(mission)
    await db.flush()

    run = MissionRun(mission_id=mission.id, status="pending")
    db.add(run)
    await db.commit()
    await db.refresh(mission)
    await db.refresh(run)

    background_tasks.add_task(run_mission, str(run.id))
    # Runs after the search above has finished: looks up a contact email
    # for each organization it found.
    background_tasks.add_task(find_contacts_for_run, str(run.id))

    return MissionCreateResponse(mission=MissionOut.model_validate(mission), mission_run_id=run.id)


@router.post("/missions/{mission_id}/runs", response_model=MissionCreateResponse, status_code=status.HTTP_201_CREATED)
async def rerun_mission(
    mission_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = await db.get(Mission, mission_id)
    if not mission or mission.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission not found")

    run = MissionRun(mission_id=mission.id, status="pending")
    db.add(run)
    await db.commit()
    await db.refresh(run)

    background_tasks.add_task(run_mission, str(run.id))
    # Runs after the search above has finished: looks up a contact email
    # for each organization it found.
    background_tasks.add_task(find_contacts_for_run, str(run.id))

    return MissionCreateResponse(mission=MissionOut.model_validate(mission), mission_run_id=run.id)


@router.get("/missions", response_model=list[MissionListItem])
async def list_missions(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    result = await db.execute(
        select(Mission).where(Mission.owner_id == current_user.id).order_by(Mission.created_at.desc())
    )
    missions = result.scalars().all()

    items = []
    for mission in missions:
        run_result = await db.execute(
            select(MissionRun)
            .where(MissionRun.mission_id == mission.id)
            .order_by(MissionRun.started_at.desc())
            .limit(1)
        )
        latest_run = run_result.scalar_one_or_none()

        lead_count = 0
        if latest_run:
            count_result = await db.execute(
                select(func.count(Lead.id)).where(
                    Lead.mission_run_id == latest_run.id, Lead.is_duplicate.is_(False)
                )
            )
            lead_count = count_result.scalar_one()

        items.append(
            MissionListItem(
                id=mission.id,
                name=mission.name,
                location_text=mission.location_text,
                radius_miles=float(mission.radius_miles),
                lead_type=mission.lead_type,
                created_at=mission.created_at,
                latest_run_id=latest_run.id if latest_run else None,
                latest_run_status=latest_run.status if latest_run else None,
                lead_count=lead_count,
            )
        )
    return items


@router.get("/missions/{mission_id}", response_model=MissionOut)
async def get_mission(
    mission_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    mission = await db.get(Mission, mission_id)
    if not mission or mission.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission not found")
    return MissionOut.model_validate(mission)


@router.get("/mission-runs/{run_id}", response_model=MissionRunOut)
async def get_mission_run(
    run_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    run = await db.get(MissionRun, run_id)
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission run not found")
    mission = await db.get(Mission, run.mission_id)
    if not mission or mission.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission run not found")
    return MissionRunOut.model_validate(run)


@router.post("/mission-runs/{run_id}/find-contacts", response_model=MissionRunOut, status_code=status.HTTP_202_ACCEPTED)
async def find_run_contacts(
    run_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Looks again for contact emails for the organizations in a finished
    search that still have none."""
    run = await db.get(MissionRun, run_id)
    mission = await db.get(Mission, run.mission_id) if run else None
    if not run or not mission or mission.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mission run not found")
    if run.status != "completed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This search has not finished.")
    if is_running(run.stats):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Contact emails are already being looked up.")
    background_tasks.add_task(find_contacts_for_run, str(run.id))
    return MissionRunOut.model_validate(run)
