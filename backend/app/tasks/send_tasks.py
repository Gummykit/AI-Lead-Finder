"""Sends approved first emails that are due. A sync job, like the others:
started from FastAPI BackgroundTasks or the scheduled /outreach/run-due call.

Safe to run as often as you like, and to run twice at once: each email is
locked (approved -> sending) with a conditional UPDATE before the mail
server is contacted, so only one run can ever send it. If a run dies or the
connection drops mid-send, the email is left "unclear" for the user to
resolve; it is never retried on its own.
"""
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_sync_db
from app.models.crm import CrmLeadState, CrmStatusHistory
from app.models.lead import Lead
from app.models.outreach import Contact, Mailbox, OutreachMessage, OutreachSequence, SenderProfile, Suppression
from app.outreach.pipeline import render_footer
from app.outreach.sending import (
    SENDING_STALE_AFTER,
    NotSent,
    SendContext,
    SmtpAccount,
    SmtpTransport,
    Transport,
    Unclear,
    build_email,
    decrypt_password,
    in_send_window,
    is_suppressed,
    send_block_reason,
    start_of_local_day,
    unsubscribe_url,
)
from app.tasks.outreach_tasks import sender_facts

logger = logging.getLogger(__name__)

REQUIRED_PROFILE_FIELDS = ("sender_name", "company", "offer", "call_to_action", "postal_address")
PAUSE_BETWEEN_SENDS_SECONDS = 2
# Counted against the daily limit: anything that went out or might have.
COUNTS_AS_SENT = ("sent", "sending", "unclear")


def profile_complete(profile: SenderProfile | None) -> bool:
    return profile is not None and all(getattr(profile, name).strip() for name in REQUIRED_PROFILE_FIELDS)


@dataclass
class Decision:
    message: OutreachMessage
    sequence: OutreachSequence
    lead: Lead
    to_email: str | None
    # None means "would be sent now".
    reason: str | None


@dataclass
class RunResult:
    sent: int = 0
    unclear: int = 0
    failed: int = 0
    held: list[str] = field(default_factory=list)


def suppression_set(db: Session, owner_id: uuid.UUID) -> set[tuple[str, str]]:
    rows = db.execute(select(Suppression.kind, Suppression.value).where(Suppression.owner_id == owner_id)).all()
    return {(kind, value) for kind, value in rows}


def sent_today(db: Session, owner_id: uuid.UUID, mailbox: Mailbox | None, now: datetime) -> int:
    since = start_of_local_day(now, mailbox.timezone if mailbox else None)
    return db.execute(
        select(func.count())
        .select_from(OutreachMessage)
        .join(OutreachSequence, OutreachSequence.id == OutreachMessage.sequence_id)
        .where(
            OutreachSequence.owner_id == owner_id,
            OutreachMessage.status.in_(COUNTS_AS_SENT),
            OutreachMessage.locked_at >= since,
        )
    ).scalar_one()


def primary_email(db: Session, lead_id: uuid.UUID) -> str | None:
    return db.execute(
        select(Contact.email).where(Contact.lead_id == lead_id, Contact.is_primary.is_(True)).limit(1)
    ).scalar_one_or_none()


def mailbox_usable(mailbox: Mailbox | None) -> bool:
    return mailbox is not None and decrypt_password(mailbox.password_encrypted) is not None


def plan(db: Session, owner_id: uuid.UUID, now: datetime) -> list[Decision]:
    """What a send run would do for this user right now, without doing it.
    The same function drives the real run and the dry-run preview."""
    mailbox = db.get(Mailbox, owner_id)
    profile = db.get(SenderProfile, owner_id)
    suppressions = suppression_set(db, owner_id)
    count = sent_today(db, owner_id, mailbox, now)

    rows = db.execute(
        select(OutreachMessage, OutreachSequence, Lead)
        .join(OutreachSequence, OutreachSequence.id == OutreachMessage.sequence_id)
        .join(Lead, Lead.id == OutreachSequence.lead_id)
        .where(
            OutreachSequence.owner_id == owner_id,
            OutreachSequence.status == "approved",
            OutreachMessage.status == "approved",
            OutreachMessage.step == 1,
        )
        .order_by(OutreachSequence.approved_at, OutreachSequence.id)
    ).all()

    decisions: list[Decision] = []
    for message, sequence, lead in rows:
        to_email = primary_email(db, lead.id)
        reason = send_block_reason(
            SendContext(
                sending_enabled=settings.outreach_sending_enabled,
                mailbox_connected=mailbox_usable(mailbox),
                mailbox_paused=bool(mailbox and mailbox.paused),
                in_window=in_send_window(now, mailbox.timezone if mailbox else None),
                sent_today=count,
                daily_limit=mailbox.daily_limit if mailbox else 0,
                sequence_status=sequence.status,
                message_status=message.status,
                step=message.step,
                lead_is_mock=lead.is_mock,
                profile_complete=profile_complete(profile),
                to_email=to_email,
                suppressed=bool(to_email) and is_suppressed(to_email, suppressions),
            )
        )
        if reason is None:
            count += 1
        decisions.append(Decision(message, sequence, lead, to_email, reason))
    return decisions


def release_stale_locks(db: Session, owner_id: uuid.UUID, now: datetime) -> None:
    """An email locked long ago belongs to a run that died mid-send."""
    stale = db.execute(
        select(OutreachMessage)
        .join(OutreachSequence, OutreachSequence.id == OutreachMessage.sequence_id)
        .where(
            OutreachSequence.owner_id == owner_id,
            OutreachMessage.status == "sending",
            OutreachMessage.locked_at < now - SENDING_STALE_AFTER,
        )
    ).scalars().all()
    for message in stale:
        message.status = "unclear"
        message.send_error = "The server stopped while this email was being sent, so it may or may not have gone out."
    if stale:
        db.commit()


def mark_contacted(db: Session, lead_id: uuid.UUID, owner_id: uuid.UUID, now: datetime) -> None:
    state = db.get(CrmLeadState, lead_id)
    if state is None:
        return
    state.last_contact_at = now
    state.updated_at = now
    if state.status in ("discovered", "qualified", "saved"):
        db.add(
            CrmStatusHistory(
                lead_id=lead_id, from_status=state.status, to_status="contacted", note="First outreach email sent", changed_by=owner_id
            )
        )
        state.status = "contacted"


def _lock(db: Session, message_id: uuid.UUID, now: datetime) -> bool:
    result = db.execute(
        update(OutreachMessage)
        .where(OutreachMessage.id == message_id, OutreachMessage.status == "approved")
        .values(status="sending", locked_at=now, send_error=None)
    )
    db.commit()
    return result.rowcount == 1


def _send_one(db: Session, decision: Decision, mailbox: Mailbox, profile: SenderProfile, transport: Transport, now: datetime) -> str:
    """Returns sent | unclear | failed | mailbox_problem | skipped."""
    message, sequence, lead = decision.message, decision.sequence, decision.lead
    if not _lock(db, message.id, now):
        return "skipped"  # another run got there first
    db.refresh(message)

    link = unsubscribe_url(sequence.unsubscribe_token)
    text = f"{message.body}\n\n{render_footer(sender_facts(profile), link)}"
    email = build_email(
        from_name=profile.sender_name.strip(),
        from_email=mailbox.email,
        to_email=decision.to_email,
        subject=message.subject,
        text=text,
        unsubscribe=link,
    )
    account = SmtpAccount(
        host=mailbox.smtp_host,
        port=mailbox.smtp_port,
        username=mailbox.smtp_username,
        password=decrypt_password(mailbox.password_encrypted) or "",
    )

    try:
        transport.send(account, email)
    except NotSent as exc:
        if exc.mailbox_problem:
            # Not this email's fault: put it back and stop the run.
            message.status = "approved"
            message.locked_at = None
            mailbox.last_error = str(exc)
            db.commit()
            return "mailbox_problem"
        message.status = "failed"
        message.send_error = str(exc)
        if exc.address_rejected:
            exists = db.execute(
                select(Suppression.id).where(
                    Suppression.owner_id == sequence.owner_id, Suppression.kind == "email", Suppression.value == decision.to_email.lower()
                )
            ).first()
            if not exists:
                db.add(Suppression(owner_id=sequence.owner_id, kind="email", value=decision.to_email.lower(), reason="bounce"))
        db.commit()
        return "failed"
    except Unclear as exc:
        message.status = "unclear"
        message.send_error = f"{exc} It may or may not have gone out."
        message.to_email = decision.to_email
        db.commit()
        return "unclear"
    except Exception:  # noqa: BLE001 - anything unexpected is treated as "can't tell"
        logger.exception("Unexpected error sending message %s", message.id)
        message.status = "unclear"
        message.send_error = "Something unexpected happened while sending. It may or may not have gone out."
        message.to_email = decision.to_email
        db.commit()
        return "unclear"

    message.status = "sent"
    message.sent_at = datetime.now(timezone.utc)
    message.to_email = decision.to_email
    message.sent_text = text
    message.smtp_message_id = email["Message-ID"]
    mailbox.last_error = None
    sequence.updated_at = message.sent_at
    mark_contacted(db, lead.id, sequence.owner_id, message.sent_at)
    db.commit()
    return "sent"


def send_due_for_owner(
    db: Session, owner_id: uuid.UUID, *, transport: Transport | None = None, now: datetime | None = None, sleep=time.sleep
) -> RunResult:
    now = now or datetime.now(timezone.utc)
    transport = transport or SmtpTransport()
    result = RunResult()
    release_stale_locks(db, owner_id, now)

    mailbox = db.get(Mailbox, owner_id)
    profile = db.get(SenderProfile, owner_id)
    first = True
    for decision in plan(db, owner_id, now):
        if decision.reason is not None:
            result.held.append(decision.reason)
            continue
        if not first:
            sleep(PAUSE_BETWEEN_SENDS_SECONDS)
        first = False
        outcome = _send_one(db, decision, mailbox, profile, transport, now)
        if outcome == "sent":
            result.sent += 1
        elif outcome == "unclear":
            result.unclear += 1
        elif outcome == "failed":
            result.failed += 1
        elif outcome == "mailbox_problem":
            result.held.append(mailbox.last_error or "The mailbox could not be used.")
            break
    return result


def send_due(owner_id: str | None = None) -> None:
    """Background entry point. With no owner, runs for every connected mailbox."""
    if not settings.outreach_sending_enabled:
        return
    db = get_sync_db()
    try:
        owners = [uuid.UUID(owner_id)] if owner_id else list(db.execute(select(Mailbox.owner_id)).scalars().all())
        for owner in owners:
            try:
                send_due_for_owner(db, owner)
            except Exception:  # noqa: BLE001 - one user's failure must not stop the others
                logger.exception("Send run failed for owner %s", owner)
                db.rollback()
    finally:
        db.close()


def apply_unsubscribe(db: Session, token: str) -> bool:
    """Records an opt-out made through an email's unsubscribe link: the
    address goes on the do-not-contact list and the sequence stops."""
    sequence = db.execute(select(OutreachSequence).where(OutreachSequence.unsubscribe_token == token)).scalar_one_or_none()
    if sequence is None:
        return False
    now = datetime.now(timezone.utc)
    messages = db.execute(select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id)).scalars().all()
    addresses = {m.to_email.lower() for m in messages if m.to_email}
    if current := primary_email(db, sequence.lead_id):
        addresses.add(current.lower())
    existing = suppression_set(db, sequence.owner_id)
    for address in addresses:
        if ("email", address) not in existing:
            db.add(Suppression(owner_id=sequence.owner_id, kind="email", value=address, reason="unsubscribe"))
    for message in messages:
        if message.status in ("draft", "approved"):
            message.status = "cancelled"
    sequence.status = "stopped"
    sequence.reason = "The recipient unsubscribed."
    sequence.updated_at = now
    db.commit()
    return True
