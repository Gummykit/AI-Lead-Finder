"""Outreach agent, phase 3: the Inbox. Replies to outreach emails, and the
answers the user sends back.

An answer is only ever sent by the user pressing send on that one answer;
nothing here is sent on a schedule. Like the rest of sending, these are
plain `def`s on the sync session.
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import get_current_user
from app.llm.client import LLMError, llm_configured
from app.models.lead import Lead
from app.models.outreach import Mailbox, OutreachReply, OutreachSequence, SenderProfile
from app.models.user import User
from app.outreach.inbox import InboxReader
from app.outreach.pipeline import PLACEHOLDER_RE
from app.outreach.sending import (
    SENDING_STALE_AFTER,
    NotSent,
    SmtpAccount,
    Transport,
    Unclear,
    build_email,
    decrypt_password,
    is_suppressed,
)
from app.routers.outreach_sending import get_inbox_reader, get_transport, sync_db
from app.schemas.outreach import AnswerEditIn, HandledIn, ReplyCheckOut, ReplyOut, ResolveIn
from app.tasks.reply_tasks import check_replies_for_owner, suggest_answer
from app.tasks.send_tasks import suppression_set

router = APIRouter(tags=["outreach"])

EDITABLE = ("draft", "failed")


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _owned(db: Session, reply_id: uuid.UUID, user: User) -> OutreachReply:
    reply = db.get(OutreachReply, reply_id)
    if reply is None or reply.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reply not found")
    return reply


def answer_block_reason(reply: OutreachReply, mailbox: Mailbox | None, suppressions: set[tuple[str, str]]) -> str | None:
    """Why an answer can't be sent to this person right now, or None."""
    if reply.kind != "human":
        return "This is an automatic message, so there is nobody to answer."
    if is_suppressed(reply.from_email, suppressions):
        return "This address is on your do-not-contact list."
    if not settings.outreach_sending_enabled:
        return "Sending is switched off on the server."
    if mailbox is None or decrypt_password(mailbox.password_encrypted) is None:
        return "No mailbox is connected."
    if mailbox.paused:
        return "Sending is paused."
    return None


def _out(reply: OutreachReply, lead: Lead, mailbox: Mailbox | None, suppressions: set[tuple[str, str]]) -> ReplyOut:
    return ReplyOut(
        id=reply.id,
        sequence_id=reply.sequence_id,
        lead_id=lead.id,
        org_name=lead.org_name,
        kind=reply.kind,
        from_email=reply.from_email,
        from_name=reply.from_name,
        subject=reply.subject,
        body=reply.body,
        received_at=reply.received_at,
        opted_out=reply.opted_out,
        category=reply.category,
        summary=reply.summary,
        handled=reply.handled_at is not None,
        answer_body=reply.answer_sent_text or reply.answer_body,
        answer_suggested=reply.answer_suggested,
        answer_status=reply.answer_status,
        answer_sent_at=reply.answer_sent_at,
        answer_error=reply.answer_error,
        answer_blocked=answer_block_reason(reply, mailbox, suppressions) if reply.answer_status in EDITABLE else None,
    )


def _one(db: Session, reply: OutreachReply, user: User) -> ReplyOut:
    sequence = db.get(OutreachSequence, reply.sequence_id)
    return _out(reply, db.get(Lead, sequence.lead_id), db.get(Mailbox, user.id), suppression_set(db, user.id))


@router.get("/outreach/replies", response_model=list[ReplyOut])
def list_replies(db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    # An answer locked long ago belongs to a request that died mid-send.
    stale = db.execute(
        update(OutreachReply)
        .where(
            OutreachReply.owner_id == current_user.id,
            OutreachReply.answer_status == "sending",
            OutreachReply.answer_locked_at < now - SENDING_STALE_AFTER,
        )
        .values(answer_status="unclear", answer_error="The server stopped while this answer was being sent, so it may or may not have gone out.")
    )
    if stale.rowcount:
        db.commit()

    rows = db.execute(
        select(OutreachReply, Lead)
        .join(OutreachSequence, OutreachSequence.id == OutreachReply.sequence_id)
        .join(Lead, Lead.id == OutreachSequence.lead_id)
        .where(OutreachReply.owner_id == current_user.id)
        .order_by(OutreachReply.received_at.desc())
        .limit(200)
    ).all()
    mailbox = db.get(Mailbox, current_user.id)
    suppressions = suppression_set(db, current_user.id)
    return [_out(reply, lead, mailbox, suppressions) for reply, lead in rows]


@router.post("/outreach/check-replies", response_model=ReplyCheckOut)
def check_replies_now(
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
    reader: InboxReader = Depends(get_inbox_reader),
):
    """Reads the mailbox for new replies right now."""
    result = check_replies_for_owner(db, current_user.id, reader=reader)
    mailbox = db.get(Mailbox, current_user.id)
    return ReplyCheckOut(
        ok=result.ok, new=result.new, error=result.error, checked_at=mailbox.replies_checked_at if mailbox else None
    )


@router.patch("/outreach/replies/{reply_id}", response_model=ReplyOut)
def edit_answer(
    reply_id: uuid.UUID,
    payload: AnswerEditIn,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    reply = _owned(db, reply_id, current_user)
    if reply.answer_status not in EDITABLE:
        raise _conflict("This answer has already been sent and can't be changed.")
    body = payload.body.strip()
    if body != reply.answer_body:
        reply.answer_suggested = False
    reply.answer_body = body
    reply.answer_status = "draft"
    reply.answer_error = None
    db.commit()
    return _one(db, reply, current_user)


@router.post("/outreach/replies/{reply_id}/handled", response_model=ReplyOut)
def set_handled(
    reply_id: uuid.UUID,
    payload: HandledIn,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """Marks a reply as dealt with (or not), without sending anything."""
    reply = _owned(db, reply_id, current_user)
    reply.handled_at = datetime.now(timezone.utc) if payload.handled else None
    db.commit()
    return _one(db, reply, current_user)


@router.post("/outreach/replies/{reply_id}/suggest", response_model=ReplyOut)
def suggest(reply_id: uuid.UUID, db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    """Asks the model to sort this reply and draft an answer."""
    reply = _owned(db, reply_id, current_user)
    if not settings.reply_ai_enabled or not llm_configured():
        raise _conflict("Suggested answers are switched off on the server.")
    if reply.kind != "human":
        raise _conflict("This is an automatic message, so there is nothing to answer.")
    if reply.answer_status not in EDITABLE:
        raise _conflict("This reply has already been answered.")
    reply.answer_body = ""
    try:
        suggest_answer(db, reply)
    except LLMError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return _one(db, reply, current_user)


@router.post("/outreach/replies/{reply_id}/send", response_model=ReplyOut)
def send_answer(
    reply_id: uuid.UUID,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
    transport: Transport = Depends(get_transport),
):
    """Sends the answer as written, in the same conversation. One click, one
    email: the answer is locked first, so a double click can't send two."""
    reply = _owned(db, reply_id, current_user)
    mailbox = db.get(Mailbox, current_user.id)
    if reply.answer_status not in EDITABLE:
        raise _conflict("This answer has already been sent, or is being sent.")
    if reason := answer_block_reason(reply, mailbox, suppression_set(db, current_user.id)):
        raise _conflict(reason)
    text = reply.answer_body.strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Write an answer first.")
    if match := PLACEHOLDER_RE.search(text):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f'The answer contains a placeholder: "{match.group(0)}".')

    now = datetime.now(timezone.utc)
    locked = db.execute(
        update(OutreachReply)
        .where(OutreachReply.id == reply.id, OutreachReply.answer_status.in_(EDITABLE))
        .values(answer_status="sending", answer_locked_at=now, answer_error=None)
    )
    db.commit()
    if locked.rowcount != 1:
        raise _conflict("This answer is already being sent.")
    db.refresh(reply)

    profile = db.get(SenderProfile, current_user.id)
    name = (profile.sender_name.strip() if profile else "") or current_user.display_name
    subject = reply.subject if reply.subject.lower().startswith("re:") else f"Re: {reply.subject}".strip()
    email = build_email(
        from_name=name,
        from_email=mailbox.email,
        to_email=reply.from_email,
        subject=subject,
        text=text,
        thread=[f"<{reply.message_key}>"] if not reply.message_key.startswith("sha256:") else None,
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
        # Definitely not sent: the text stays, ready to try again.
        reply.answer_status = "failed"
        reply.answer_error = str(exc)
        if exc.mailbox_problem:
            mailbox.last_error = str(exc)
        db.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except Unclear as exc:
        reply.answer_status = "unclear"
        reply.answer_error = f"{exc} It may or may not have gone out."
        db.commit()
        return _one(db, reply, current_user)
    except Exception:  # noqa: BLE001 - anything unexpected is treated as "can't tell"
        reply.answer_status = "unclear"
        reply.answer_error = "Something unexpected happened while sending. It may or may not have gone out."
        db.commit()
        return _one(db, reply, current_user)

    sent_at = datetime.now(timezone.utc)
    reply.answer_status = "sent"
    reply.answer_sent_at = sent_at
    reply.answer_sent_text = text
    reply.answer_message_id = email["Message-ID"]
    reply.handled_at = reply.handled_at or sent_at
    mailbox.last_error = None
    db.commit()
    return _one(db, reply, current_user)


@router.post("/outreach/replies/{reply_id}/resolve", response_model=ReplyOut)
def resolve_answer(
    reply_id: uuid.UUID,
    payload: ResolveIn,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """For an answer whose send could not be confirmed: the user checks
    their Sent folder and says which it was."""
    reply = _owned(db, reply_id, current_user)
    if reply.answer_status != "unclear":
        raise _conflict("This answer isn't waiting for a decision.")
    now = datetime.now(timezone.utc)
    if payload.outcome == "sent":
        reply.answer_status = "sent"
        reply.answer_sent_at = reply.answer_locked_at or now
        reply.answer_sent_text = reply.answer_body
        reply.handled_at = reply.handled_at or now
    else:
        reply.answer_status = "draft"
        reply.answer_locked_at = None
    reply.answer_error = None
    db.commit()
    return _one(db, reply, current_user)
