from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.deps import get_current_user
from app.integrations.resend_client import send_email
from app.models.crm import CrmLeadState, CrmStatusHistory
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.research import OutreachDraft
from app.models.user import User
from app.schemas.crm import BOARD_COLUMNS
from app.schemas.outreach_bulk import (
    BulkOutreachPreview,
    BulkOutreachRecipient,
    BulkOutreachSendRequest,
    BulkOutreachSendResult,
    BulkOutreachSendResultItem,
    BulkOutreachSkipped,
)
from app.services.lead_service import build_outreach_draft

router = APIRouter(tags=["outreach"])


async def _pipeline_leads(db: AsyncSession, user: User) -> list[tuple[CrmLeadState, Lead]]:
    result = await db.execute(
        select(CrmLeadState, Lead)
        .join(Lead, Lead.id == CrmLeadState.lead_id)
        .join(MissionRun, MissionRun.id == Lead.mission_run_id)
        .join(Mission, Mission.id == MissionRun.mission_id)
        .where(Mission.owner_id == user.id, CrmLeadState.status.in_(BOARD_COLUMNS))
    )
    return list(result.all())


@router.post("/crm/pipeline/outreach/preview", response_model=BulkOutreachPreview)
async def preview_bulk_outreach(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = await _pipeline_leads(db, current_user)

    recipients: list[BulkOutreachRecipient] = []
    skipped: list[BulkOutreachSkipped] = []

    for _state, lead in rows:
        if not lead.business_email:
            skipped.append(
                BulkOutreachSkipped(lead_id=lead.id, org_name=lead.org_name, reason="no_business_email")
            )
            continue

        existing = await db.execute(
            select(OutreachDraft)
            .where(
                OutreachDraft.lead_id == lead.id,
                OutreachDraft.channel == "email",
                OutreachDraft.status == "draft",
            )
            .order_by(OutreachDraft.created_at.desc())
            .limit(1)
        )
        draft = existing.scalar_one_or_none()
        if draft is None:
            draft = build_outreach_draft(lead)
            db.add(draft)
            await db.flush()

        recipients.append(
            BulkOutreachRecipient(
                lead_id=lead.id,
                draft_id=draft.id,
                org_name=lead.org_name,
                business_email=lead.business_email,
                draft_text=draft.draft_text,
            )
        )

    await db.commit()

    return BulkOutreachPreview(
        from_address=settings.resend_from_address,
        recipients=recipients,
        skipped=skipped,
    )


@router.post("/crm/pipeline/outreach/send", response_model=BulkOutreachSendResult)
async def send_bulk_outreach(
    payload: BulkOutreachSendRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not settings.resend_api_key:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Resend API key is not configured")

    results: list[BulkOutreachSendResultItem] = []
    sent_count = 0
    failed_count = 0

    for draft_id in payload.draft_ids:
        draft = await db.get(OutreachDraft, draft_id)
        if draft is None:
            failed_count += 1
            results.append(
                BulkOutreachSendResultItem(
                    lead_id=None,
                    draft_id=draft_id,
                    org_name="(unknown)",
                    outcome="failed",
                    error="not_found_or_not_owned",
                )
            )
            continue

        lead = await db.get(Lead, draft.lead_id)
        run = await db.get(MissionRun, lead.mission_run_id) if lead else None
        mission = await db.get(Mission, run.mission_id) if run else None
        if not lead or not mission or mission.owner_id != current_user.id:
            failed_count += 1
            results.append(
                BulkOutreachSendResultItem(
                    lead_id=draft.lead_id,
                    draft_id=draft_id,
                    org_name="(unknown)",
                    outcome="failed",
                    error="not_found_or_not_owned",
                )
            )
            continue

        if not lead.business_email:
            failed_count += 1
            results.append(
                BulkOutreachSendResultItem(
                    lead_id=lead.id,
                    draft_id=draft_id,
                    org_name=lead.org_name,
                    outcome="failed",
                    error="no_business_email",
                )
            )
            continue

        draft.status = "sending"
        await db.commit()

        subject = f"Partnership opportunity with {lead.org_name}"

        try:
            result = await send_email(
                api_key=settings.resend_api_key,
                from_address=settings.resend_from_address,
                to_address=lead.business_email,
                subject=subject,
                text=draft.draft_text,
            )
        except (httpx.HTTPStatusError, httpx.RequestError) as exc:
            draft.status = "failed"
            await db.commit()
            failed_count += 1
            results.append(
                BulkOutreachSendResultItem(
                    lead_id=lead.id,
                    draft_id=draft_id,
                    org_name=lead.org_name,
                    outcome="failed",
                    error=str(exc),
                )
            )
            continue

        draft.status = "sent"
        draft.sent_at = datetime.now(timezone.utc)

        state = await db.get(CrmLeadState, lead.id)
        if state is not None:
            note = f"Bulk outreach email sent via Resend (message id {result.message_id})"
            if state.status == "saved":
                db.add(
                    CrmStatusHistory(
                        lead_id=lead.id,
                        from_status="saved",
                        to_status="contacted",
                        note=note,
                        changed_by=current_user.id,
                    )
                )
                state.status = "contacted"
            else:
                db.add(
                    CrmStatusHistory(
                        lead_id=lead.id,
                        from_status=state.status,
                        to_status=state.status,
                        note=f"Bulk outreach email re-sent via Resend (message id {result.message_id})",
                        changed_by=current_user.id,
                    )
                )
            state.last_contact_at = datetime.now(timezone.utc)
            state.updated_at = datetime.now(timezone.utc)

        await db.commit()

        sent_count += 1
        results.append(
            BulkOutreachSendResultItem(
                lead_id=lead.id,
                draft_id=draft_id,
                org_name=lead.org_name,
                outcome="sent",
                resend_message_id=result.message_id,
            )
        )

    return BulkOutreachSendResult(sent_count=sent_count, failed_count=failed_count, results=results)
