"""Outreach agent: sender profile, and preparing a contact, research and a
draft email sequence for saved leads. Nothing here sends email; approving
and sending live in outreach_sending.py.
"""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db, get_sync_db
from app.deps import get_current_user
from app.llm.client import llm_configured
from app.models.crm import CrmLeadState
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.outreach import Contact, Mailbox, OutreachMessage, OutreachReply, OutreachSequence, SenderProfile
from app.models.user import User
from app.outreach.pipeline import render_footer
from app.outreach.sending import FOLLOW_UP_AFTER, in_send_window, unsubscribe_url
from app.routers.leads import _get_owned_lead
from app.schemas.outreach import (
    ContactOut,
    MessageOut,
    OutreachStatusOut,
    PrepareSavedResult,
    PrepareSkipped,
    ProblemOut,
    SenderProfileIn,
    SenderProfileOut,
    SequenceOut,
)
from app.tasks.outreach_tasks import prepare_outreach, sender_facts
from app.tasks.send_tasks import mailbox_usable, plan, profile_complete, sent_today

router = APIRouter(tags=["outreach"])

# A "preparing" sequence older than this was interrupted (the server
# restarted or went to sleep mid-job) and may be started again.
STALE_AFTER = timedelta(minutes=10)
MAX_BATCH = 20


def _profile_out(profile: SenderProfile | None) -> SenderProfileOut:
    return SenderProfileOut(
        sender_name=profile.sender_name if profile else "",
        company=profile.company if profile else "",
        offer=profile.offer if profile else "",
        call_to_action=profile.call_to_action if profile else "",
        postal_address=profile.postal_address if profile else "",
        signature=profile.signature if profile else "",
        complete=profile_complete(profile),
    )


def block_reason(lead: Lead, crm_state: CrmLeadState | None) -> str | None:
    """Why outreach can't be prepared for this lead, or None if it can."""
    if lead.is_mock:
        return "This is demo data, not a real organization."
    if lead.org_type == "event":
        return "Outreach isn't available for event leads yet."
    if crm_state is None:
        return "Save this lead to the pipeline first."
    return None


def _is_running(sequence: OutreachSequence) -> bool:
    return sequence.status == "preparing" and datetime.now(timezone.utc) - sequence.updated_at < STALE_AFTER


def _hold_reasons_sync(owner_id: uuid.UUID) -> dict[uuid.UUID, tuple[int, str | None]]:
    db = get_sync_db()
    try:
        return {d.sequence.id: (d.message.step, d.reason) for d in plan(db, owner_id, datetime.now(timezone.utc))}
    finally:
        db.close()


async def hold_reasons(owner_id: uuid.UUID) -> dict[uuid.UUID, tuple[int, str | None]]:
    """For approved sequences: which email is next, and why it is waiting (None if it is about to go)."""
    return await run_in_threadpool(_hold_reasons_sync, owner_id)


def _due_at(message: OutreachMessage, first: OutreachMessage | None, sequence: OutreachSequence) -> datetime | None:
    if message.step <= 1 or message.status != "approved" or sequence.status != "approved":
        return None
    if first is None or first.sent_at is None:
        return None
    due = first.sent_at + FOLLOW_UP_AFTER.get(message.step, FOLLOW_UP_AFTER[3])
    return max(due, sequence.hold_until) if sequence.hold_until else due


async def _sequence_out(
    db: AsyncSession,
    sequence: OutreachSequence,
    lead: Lead,
    profile: SenderProfile | None,
    holds: dict[uuid.UUID, tuple[int, str | None]] | None = None,
) -> SequenceOut:
    contacts = (
        await db.execute(
            select(Contact).where(Contact.lead_id == lead.id).order_by(Contact.is_primary.desc(), Contact.created_at)
        )
    ).scalars().all()
    messages = (
        await db.execute(
            select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id).order_by(OutreachMessage.step)
        )
    ).scalars().all()
    footer = (
        render_footer(sender_facts(profile), unsubscribe_url(sequence.unsubscribe_token)) if profile_complete(profile) else ""
    )
    first = next((m for m in messages if m.step == 1), None)
    next_step, hold_reason = (holds or {}).get(sequence.id, (None, None))
    reply_count = (
        await db.execute(
            select(func.count())
            .select_from(OutreachReply)
            .where(OutreachReply.sequence_id == sequence.id, OutreachReply.kind == "human")
        )
    ).scalar_one()
    return SequenceOut(
        id=sequence.id,
        lead_id=lead.id,
        org_name=lead.org_name,
        website=lead.website,
        status=sequence.status,
        reason=sequence.reason,
        contacts=[ContactOut.model_validate(c) for c in contacts],
        pages_read=sequence.pages_read or [],
        messages=[
            MessageOut(
                step=m.step,
                subject=m.subject,
                body=m.body,
                full_text=m.sent_text or (f"{m.body}\n\n{footer}" if footer else m.body),
                status=m.status,
                sent_at=m.sent_at,
                to_email=m.to_email,
                send_error=m.send_error,
                due_at=_due_at(m, first, sequence),
            )
            for m in messages
        ],
        problems=[ProblemOut(**p) for p in (sequence.problems or [])],
        llm_model=sequence.llm_model,
        llm_calls=sequence.llm_calls,
        approved_at=sequence.approved_at,
        hold_reason=hold_reason,
        next_step=next_step,
        hold_until=sequence.hold_until,
        reply_count=reply_count,
        created_at=sequence.created_at,
        updated_at=sequence.updated_at,
    )


def _require_ready_to_prepare(profile: SenderProfile | None) -> None:
    if not profile_complete(profile):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Fill in your sender details in Settings before preparing outreach.",
        )
    if not llm_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No AI model key is configured on the server.",
        )


# Preparing again throws the drafts away, so it is refused once a sequence
# is approved (withdraw first) or has ended after sending began.
LOCKED_STATUSES = {
    "approved": "This outreach is approved. Withdraw the approval before preparing it again.",
    "stopped": "This outreach has ended and can't be prepared again.",
    "replied": "They have replied, so this outreach can't be prepared again.",
    "finished": "Every email in this outreach was sent, so it can't be prepared again.",
}


async def _start_sequence(db: AsyncSession, lead: Lead, user: User) -> OutreachSequence | None:
    """Creates or resets the lead's sequence to 'preparing'. Returns None
    if one is already being prepared."""
    result = await db.execute(select(OutreachSequence).where(OutreachSequence.lead_id == lead.id))
    sequence = result.scalar_one_or_none()
    if sequence is None:
        sequence = OutreachSequence(
            lead_id=lead.id, owner_id=user.id, status="preparing", unsubscribe_token=secrets.token_urlsafe(24)
        )
        db.add(sequence)
    elif _is_running(sequence):
        return None
    elif sequence.status in LOCKED_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=LOCKED_STATUSES[sequence.status])
    else:
        sequence.unsubscribe_token = sequence.unsubscribe_token or secrets.token_urlsafe(24)
        sequence.approved_at = None
        sequence.approved_by = None
        sequence.status = "preparing"
        sequence.reason = None
        sequence.problems = []
        sequence.updated_at = datetime.now(timezone.utc)
    await db.flush()
    return sequence


@router.get("/settings/sender-profile", response_model=SenderProfileOut)
async def get_sender_profile(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _profile_out(await db.get(SenderProfile, current_user.id))


@router.put("/settings/sender-profile", response_model=SenderProfileOut)
async def put_sender_profile(
    payload: SenderProfileIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile = await db.get(SenderProfile, current_user.id)
    if profile is None:
        profile = SenderProfile(owner_id=current_user.id)
        db.add(profile)
    for name, value in payload.model_dump().items():
        setattr(profile, name, value.strip())
    profile.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(profile)
    return _profile_out(profile)


@router.get("/outreach/status", response_model=OutreachStatusOut)
async def outreach_status(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    mailbox = await db.get(Mailbox, current_user.id)
    now = datetime.now(timezone.utc)

    def count_sent() -> int:
        sync_db = get_sync_db()
        try:
            return sent_today(sync_db, current_user.id, sync_db.get(Mailbox, current_user.id), now)
        finally:
            sync_db.close()

    return OutreachStatusOut(
        llm_configured=llm_configured(),
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model,
        sender_profile_complete=profile_complete(await db.get(SenderProfile, current_user.id)),
        sending_enabled=settings.outreach_sending_enabled,
        mailbox_connected=mailbox_usable(mailbox),
        mailbox_paused=bool(mailbox and mailbox.paused),
        daily_limit=mailbox.daily_limit if mailbox else 0,
        sent_today=await run_in_threadpool(count_sent),
        in_send_window=in_send_window(now, mailbox.timezone if mailbox else None),
        unsubscribe_links=settings.public_url is not None,
        reply_checking=bool(mailbox and mailbox.imap_host),
        replies_checked_at=mailbox.replies_checked_at if mailbox else None,
        reply_check_error=mailbox.reply_check_error if mailbox else None,
        reply_ai_enabled=settings.reply_ai_enabled and llm_configured(),
        replies_waiting=(
            await db.execute(
                select(func.count())
                .select_from(OutreachReply)
                .where(
                    OutreachReply.owner_id == current_user.id,
                    OutreachReply.kind != "auto_reply",
                    OutreachReply.handled_at.is_(None),
                )
            )
        ).scalar_one(),
    )


@router.post("/leads/{lead_id}/outreach/prepare", response_model=SequenceOut, status_code=status.HTTP_202_ACCEPTED)
async def prepare_lead_outreach(
    lead_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = await _get_owned_lead(db, lead_id, current_user)
    if reason := block_reason(lead, await db.get(CrmLeadState, lead_id)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=reason)
    profile = await db.get(SenderProfile, current_user.id)
    _require_ready_to_prepare(profile)

    sequence = await _start_sequence(db, lead, current_user)
    if sequence is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Outreach for this lead is already being prepared.")
    await db.commit()
    await db.refresh(sequence)

    background_tasks.add_task(prepare_outreach, [str(sequence.id)])
    return await _sequence_out(db, sequence, lead, profile)


@router.get("/leads/{lead_id}/outreach", response_model=SequenceOut)
async def get_lead_outreach(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    lead = await _get_owned_lead(db, lead_id, current_user)
    result = await db.execute(select(OutreachSequence).where(OutreachSequence.lead_id == lead_id))
    sequence = result.scalar_one_or_none()
    if sequence is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No outreach has been prepared for this lead")
    return await _sequence_out(
        db, sequence, lead, await db.get(SenderProfile, current_user.id), await hold_reasons(current_user.id)
    )


@router.get("/outreach/sequences", response_model=list[SequenceOut])
async def list_sequences(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    result = await db.execute(
        select(OutreachSequence, Lead)
        .join(Lead, Lead.id == OutreachSequence.lead_id)
        .where(OutreachSequence.owner_id == current_user.id)
        .order_by(OutreachSequence.updated_at.desc())
    )
    profile = await db.get(SenderProfile, current_user.id)
    holds = await hold_reasons(current_user.id)
    return [await _sequence_out(db, sequence, lead, profile, holds) for sequence, lead in result.all()]


@router.post("/outreach/prepare-saved", response_model=PrepareSavedResult, status_code=status.HTTP_202_ACCEPTED)
async def prepare_saved_leads(
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Prepares outreach for saved pipeline leads that don't have any yet,
    up to MAX_BATCH per call."""
    profile = await db.get(SenderProfile, current_user.id)
    _require_ready_to_prepare(profile)

    result = await db.execute(
        select(CrmLeadState, Lead)
        .join(Lead, Lead.id == CrmLeadState.lead_id)
        .join(MissionRun, MissionRun.id == Lead.mission_run_id)
        .join(Mission, Mission.id == MissionRun.mission_id)
        .outerjoin(OutreachSequence, OutreachSequence.lead_id == Lead.id)
        .where(Mission.owner_id == current_user.id, CrmLeadState.status == "saved", OutreachSequence.id.is_(None))
        .order_by(CrmLeadState.updated_at)
    )

    queued: list[str] = []
    skipped: list[PrepareSkipped] = []
    for crm_state, lead in result.all():
        if reason := block_reason(lead, crm_state):
            skipped.append(PrepareSkipped(lead_id=lead.id, org_name=lead.org_name, reason=reason))
            continue
        if len(queued) >= MAX_BATCH:
            skipped.append(
                PrepareSkipped(lead_id=lead.id, org_name=lead.org_name, reason=f"Over the limit of {MAX_BATCH} per batch; run again later.")
            )
            continue
        sequence = await _start_sequence(db, lead, current_user)
        if sequence is not None:
            queued.append(str(sequence.id))
    await db.commit()

    if queued:
        background_tasks.add_task(prepare_outreach, queued)
    return PrepareSavedResult(queued=len(queued), skipped=skipped)
