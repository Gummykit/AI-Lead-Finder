"""Outreach agent: reviewing and approving drafts, the mailbox emails are
sent from, the do-not-contact list, and the unsubscribe page.

Replies and the answers to them live in outreach_replies.py.

These endpoints are plain `def`s on the sync session: they share the send
job's planning code, and FastAPI runs them in its thread pool.
"""
import hmac
import uuid
from collections.abc import Generator
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_sync_db
from app.deps import get_current_user
from app.models.lead import Lead
from app.models.outreach import Mailbox, OutreachMessage, OutreachSequence, SenderProfile, Suppression
from app.models.user import User
from app.outreach import microsoft
from app.outreach.accounts import smtp_account
from app.outreach.inbox import IMAP_PORT, ImapAccount, ImapReader, InboxReader, InboxUnavailable, default_imap_host, imap_host_problem
from app.outreach.pipeline import DraftMessage, blocking_problems, code_checks, render_footer
from app.outreach.sending import (
    EMAIL_RE,
    NotSent,
    SecretKeyMissing,
    SmtpAccount,
    SmtpTransport,
    Transport,
    Unclear,
    build_email,
    decrypt_password,
    encrypt_password,
    is_suppressed,
    normalize_suppression,
    smtp_host_problem,
    unsubscribe_url,
    valid_timezone,
)
from app.schemas.outreach import (
    MailboxIn,
    MailboxOut,
    MessageEditIn,
    PauseIn,
    ResolveIn,
    SendHeld,
    SendPlanOut,
    SuppressionIn,
    SuppressionOut,
)
from app.tasks.outreach_tasks import sender_facts
from app.tasks.reply_tasks import check_replies_for_owner
from app.tasks.send_tasks import (
    apply_unsubscribe,
    mark_contacted,
    plan,
    primary_email,
    profile_complete,
    send_due,
    send_due_only,
    suppression_set,
)

router = APIRouter(tags=["outreach"])

UNSENT = ("draft", "approved")
AFTER_SEND = ("sending", "sent", "unclear")


def sync_db() -> Generator[Session, None, None]:
    db = get_sync_db()
    try:
        yield db
    finally:
        db.close()


def get_transport() -> Transport:
    return SmtpTransport()


def get_inbox_reader() -> InboxReader:
    return ImapReader()


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _owned_sequence(db: Session, sequence_id: uuid.UUID, user: User) -> OutreachSequence:
    sequence = db.get(OutreachSequence, sequence_id)
    if sequence is None or sequence.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outreach not found")
    return sequence


def _messages(db: Session, sequence: OutreachSequence) -> list[OutreachMessage]:
    return list(
        db.execute(
            select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id).order_by(OutreachMessage.step)
        ).scalars()
    )


def _touch(sequence: OutreachSequence) -> None:
    sequence.updated_at = datetime.now(timezone.utc)


# --- Review: edit, approve, withdraw, reject --------------------------------


@router.patch("/outreach/sequences/{sequence_id}/messages/{step}", status_code=status.HTTP_204_NO_CONTENT)
def edit_message(
    sequence_id: uuid.UUID,
    step: int,
    payload: MessageEditIn,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """Changes a draft. Edited text always needs approving again."""
    sequence = _owned_sequence(db, sequence_id, current_user)
    if sequence.status not in ("ready", "approved"):
        raise _conflict("These drafts can't be edited.")
    messages = _messages(db, sequence)
    message = next((m for m in messages if m.step == step), None)
    if message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email not found")
    if message.status not in UNSENT:
        raise _conflict("This email has already been sent and can't be changed.")

    message.body = payload.body.strip()
    if payload.subject is not None and step == 1:
        subject = " ".join(payload.subject.split())
        message.subject = subject
        for other in messages:
            # Follow-ups reply in the same thread, so they keep the same subject.
            if other.step > 1 and other.status in UNSENT:
                other.subject = f"Re: {subject}"
    message.status = "draft"

    # The edit replaces whatever was wrong with this email before; only the
    # code checks can be re-run here (the model check ran on the old text).
    fresh = code_checks([DraftMessage(m.step, m.subject, m.body) for m in messages])
    sequence.problems = [p for p in (sequence.problems or []) if p.get("step") != step] + [
        {"step": p.step, "problem": p.problem} for p in fresh if p.step == step
    ]
    first = messages[0] if messages else None
    if first is not None and first.status in UNSENT:
        # Nothing has gone out yet: the whole sequence returns to review.
        sequence.status = "ready"
        sequence.approved_at = None
        sequence.approved_by = None
        for other in messages:
            if other.status == "approved":
                other.status = "draft"
    _touch(sequence)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/outreach/sequences/{sequence_id}/approve", status_code=status.HTTP_204_NO_CONTENT)
def approve_sequence(
    sequence_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """Approves the text of every unsent email in the sequence."""
    sequence = _owned_sequence(db, sequence_id, current_user)
    if sequence.status not in ("ready", "approved"):
        raise _conflict("Only drafts that are ready to review can be approved.")
    lead = db.get(Lead, sequence.lead_id)
    if lead is None or lead.is_mock:
        raise _conflict("This is demo data, not a real organization.")
    if not profile_complete(db.get(SenderProfile, current_user.id)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Fill in your sender details in Settings first.")
    to_email = primary_email(db, lead.id)
    if not to_email:
        raise _conflict("There is no contact email for this lead.")
    if is_suppressed(to_email, suppression_set(db, current_user.id)):
        raise _conflict(f"{to_email} is on your do-not-contact list.")

    messages = _messages(db, sequence)
    drafts = [m for m in messages if m.status == "draft"]
    if not messages:
        raise _conflict("There are no drafts to approve.")
    if problems := blocking_problems([DraftMessage(m.step, m.subject, m.body) for m in drafts]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Fix this first: {problems[0].problem}")

    now = datetime.now(timezone.utc)
    for message in drafts:
        message.status = "approved"
    sequence.status = "approved"
    sequence.reason = None
    sequence.approved_at = now
    sequence.approved_by = current_user.id
    sequence.updated_at = now
    db.commit()

    background_tasks.add_task(send_due, str(current_user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/outreach/sequences/{sequence_id}/withdraw", status_code=status.HTTP_204_NO_CONTENT)
def withdraw_approval(
    sequence_id: uuid.UUID,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """Takes an approved sequence back to review, if nothing has gone out."""
    sequence = _owned_sequence(db, sequence_id, current_user)
    if sequence.status != "approved":
        raise _conflict("This outreach isn't approved.")
    messages = _messages(db, sequence)
    if any(m.status in AFTER_SEND for m in messages):
        raise _conflict("The first email has already gone out. Use Stop instead.")
    for message in messages:
        if message.status == "approved":
            message.status = "draft"
    sequence.status = "ready"
    sequence.approved_at = None
    sequence.approved_by = None
    _touch(sequence)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/outreach/sequences/{sequence_id}/reject", status_code=status.HTTP_204_NO_CONTENT)
def reject_sequence(
    sequence_id: uuid.UUID,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """Rejects drafts, or stops a sequence whose first email already went
    out. Either way nothing further is sent."""
    sequence = _owned_sequence(db, sequence_id, current_user)
    if sequence.status not in ("ready", "approved"):
        raise _conflict("This outreach can't be rejected.")
    messages = _messages(db, sequence)
    if any(m.status == "sending" for m in messages):
        raise _conflict("An email is being sent right now. Try again in a minute.")
    started = any(m.status in AFTER_SEND for m in messages)
    for message in messages:
        if message.status in UNSENT:
            message.status = "cancelled"
    sequence.status = "stopped" if started else "rejected"
    sequence.reason = "You stopped this outreach." if started else "You rejected these drafts."
    _touch(sequence)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/outreach/sequences/{sequence_id}/messages/{step}/resolve", status_code=status.HTTP_204_NO_CONTENT)
def resolve_unclear(
    sequence_id: uuid.UUID,
    step: int,
    payload: ResolveIn,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
):
    """For an email whose send could not be confirmed: the user checks their
    Sent folder and says which it was. Nothing is re-sent without this."""
    sequence = _owned_sequence(db, sequence_id, current_user)
    message = next((m for m in _messages(db, sequence) if m.step == step), None)
    if message is None or message.status != "unclear":
        raise _conflict("This email isn't waiting for an answer.")
    now = datetime.now(timezone.utc)
    if payload.outcome == "sent":
        message.status = "sent"
        message.sent_at = message.locked_at or now
        message.send_error = None
        mark_contacted(db, sequence.lead_id, current_user.id, message.sent_at)
    else:
        # Back in line; it goes out on the next run if the rules still allow.
        message.status = "approved" if sequence.status == "approved" else "cancelled"
        message.locked_at = None
        message.send_error = None
    _touch(sequence)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Sending ----------------------------------------------------------------


def _plan_out(db: Session, user: User) -> SendPlanOut:
    decisions = plan(db, user.id, datetime.now(timezone.utc))
    return SendPlanOut(
        will_send=sum(1 for d in decisions if d.reason is None),
        held=[SendHeld(lead_id=d.lead.id, org_name=d.lead.org_name, reason=d.reason) for d in decisions if d.reason],
    )


@router.get("/outreach/send-preview", response_model=SendPlanOut)
def send_preview(db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    """Dry run: what would be sent right now, and what is held back and why."""
    return _plan_out(db, current_user)


@router.post("/outreach/send-due", response_model=SendPlanOut, status_code=status.HTTP_202_ACCEPTED)
def send_due_now(
    background_tasks: BackgroundTasks,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
    reader: InboxReader = Depends(get_inbox_reader),
):
    """Starts a send run for this user's approved emails. The inbox is read
    first, because a due follow-up may only go out after a fresh look for replies."""
    mailbox = db.get(Mailbox, current_user.id)
    if mailbox is not None and mailbox.imap_host:
        check_replies_for_owner(db, current_user.id, reader=reader)
    out = _plan_out(db, current_user)
    if out.will_send:
        background_tasks.add_task(send_due_only, str(current_user.id))
    return out


@router.post("/outreach/run-due", status_code=status.HTTP_202_ACCEPTED)
def run_due(background_tasks: BackgroundTasks, x_run_token: str = Header(default="")):
    """For a scheduler (see .github/workflows/outreach-run.yml): for every
    connected mailbox, reads replies and then sends what is due. Protected
    by OUTREACH_RUN_TOKEN."""
    expected = settings.outreach_run_token
    if not expected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if not hmac.compare_digest(x_run_token.encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    background_tasks.add_task(send_due, None)
    return {"status": "started"}


@router.post("/outreach/sequences/{sequence_id}/send-test", status_code=status.HTTP_204_NO_CONTENT)
def send_test_copy(
    sequence_id: uuid.UUID,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
    transport: Transport = Depends(get_transport),
):
    """Sends this sequence's first email to your own mailbox, so you can
    see exactly what the organization would receive."""
    sequence = _owned_sequence(db, sequence_id, current_user)
    mailbox, account = _account(db, current_user)
    profile = db.get(SenderProfile, current_user.id)
    first = next((m for m in _messages(db, sequence) if m.step == 1), None)
    if first is None or not profile_complete(profile):
        raise _conflict("There is no first email to send yet.")
    link = unsubscribe_url(sequence.unsubscribe_token)
    text = first.sent_text or f"{first.body}\n\n{render_footer(sender_facts(profile), link)}"
    _deliver_to_self(transport, mailbox, account, profile.sender_name.strip(), f"[Test] {first.subject}", text)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Mailbox ----------------------------------------------------------------


def _mailbox_out(mailbox: Mailbox | None) -> MailboxOut:
    if mailbox is None:
        return MailboxOut(connected=False, microsoft_available=microsoft.configured())
    return MailboxOut(
        connected=decrypt_password(mailbox.password_encrypted) is not None,
        email=mailbox.email,
        smtp_host=mailbox.smtp_host,
        smtp_port=mailbox.smtp_port,
        smtp_username=mailbox.smtp_username,
        daily_limit=mailbox.daily_limit,
        timezone=mailbox.timezone,
        paused=mailbox.paused,
        last_error=mailbox.last_error,
        verified_at=mailbox.verified_at,
        imap_host=mailbox.imap_host or "",
        replies_checked_at=mailbox.replies_checked_at,
        reply_check_error=mailbox.reply_check_error,
        provider=mailbox.provider,
        microsoft_available=microsoft.configured(),
    )


def _account(db: Session, user: User) -> tuple[Mailbox, SmtpAccount]:
    mailbox = db.get(Mailbox, user.id)
    account = smtp_account(db, mailbox)
    if mailbox is None or account is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Connect a mailbox in Settings first.")
    return mailbox, account


def _deliver_to_self(transport: Transport, mailbox: Mailbox, account: SmtpAccount, name: str, subject: str, text: str) -> None:
    email = build_email(from_name=name, from_email=mailbox.email, to_email=mailbox.email, subject=subject, text=text)
    try:
        transport.send(account, email)
    except (NotSent, Unclear) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc


@router.get("/settings/mailbox", response_model=MailboxOut)
def get_mailbox(db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    return _mailbox_out(db.get(Mailbox, current_user.id))


@router.put("/settings/mailbox", response_model=MailboxOut)
def put_mailbox(
    payload: MailboxIn,
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
    transport: Transport = Depends(get_transport),
    reader: InboxReader = Depends(get_inbox_reader),
):
    """Saves the mailbox after signing in to it once, for sending and for
    reading replies, to prove the details work."""
    email = payload.email.strip().lower()
    host = payload.smtp_host.strip().lower()
    username = payload.smtp_username.strip() or email
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a valid email address.")
    if not valid_timezone(payload.timezone):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown time zone.")
    if problem := smtp_host_problem(host, payload.smtp_port):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=problem)
    imap_host = payload.imap_host.strip().lower() or default_imap_host(host)
    if not imap_host:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter the inbox (IMAP) server for this mailbox, such as imap.example.com. It is needed to see replies.",
        )
    if problem := imap_host_problem(imap_host, IMAP_PORT):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Inbox server: {problem}")

    mailbox = db.get(Mailbox, current_user.id)
    if mailbox is not None and mailbox.provider == "microsoft" and not payload.password.strip() and email == mailbox.email:
        # Signed in with Microsoft: there is no password to check again, so
        # only the preferences change.
        mailbox.daily_limit = payload.daily_limit
        mailbox.timezone = payload.timezone
        mailbox.paused = payload.paused
        mailbox.updated_at = datetime.now(timezone.utc)
        db.commit()
        return _mailbox_out(mailbox)
    if host in (microsoft.SMTP_HOST, microsoft.WORK_SMTP_HOST):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Outlook mailboxes no longer accept an app password. Use “Connect with Microsoft” instead.",
        )
    was_microsoft = mailbox is not None and mailbox.provider == "microsoft"
    password = payload.password.strip() or (
        decrypt_password(mailbox.password_encrypted) if mailbox and not was_microsoft else None
    )
    if not password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter the app password for this mailbox.")
    try:
        encrypted = encrypt_password(password)
    except SecretKeyMissing as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    try:
        transport.verify(SmtpAccount(host=host, port=payload.smtp_port, username=username, password=password))
    except NotSent as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    try:
        reader.open(ImapAccount(host=imap_host, port=IMAP_PORT, username=username, password=password)).close()
    except InboxUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Sending works, but replies can't be read: {exc}"
        ) from exc

    now = datetime.now(timezone.utc)
    if mailbox is None:
        mailbox = Mailbox(owner_id=current_user.id)
        db.add(mailbox)
    mailbox.email = email
    mailbox.smtp_host = host
    mailbox.smtp_port = payload.smtp_port
    mailbox.smtp_username = username
    mailbox.password_encrypted = encrypted
    mailbox.daily_limit = payload.daily_limit
    mailbox.timezone = payload.timezone
    mailbox.paused = payload.paused
    mailbox.last_error = None
    mailbox.verified_at = now
    mailbox.updated_at = now
    mailbox.imap_host = imap_host
    mailbox.imap_port = IMAP_PORT
    mailbox.provider = "smtp"
    microsoft.forget(str(current_user.id))
    mailbox.reply_check_error = None
    db.commit()
    return _mailbox_out(mailbox)


@router.post("/settings/mailbox/pause", response_model=MailboxOut)
def pause_mailbox(payload: PauseIn, db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    """The pause-all switch: while paused, nothing is sent from this mailbox."""
    mailbox = db.get(Mailbox, current_user.id)
    if mailbox is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Connect a mailbox in Settings first.")
    mailbox.paused = payload.paused
    mailbox.updated_at = datetime.now(timezone.utc)
    db.commit()
    return _mailbox_out(mailbox)


@router.post("/settings/mailbox/test", status_code=status.HTTP_204_NO_CONTENT)
def test_mailbox(
    db: Session = Depends(sync_db),
    current_user: User = Depends(get_current_user),
    transport: Transport = Depends(get_transport),
):
    """Sends a short test email from the mailbox to itself."""
    mailbox, account = _account(db, current_user)
    _deliver_to_self(
        transport,
        mailbox,
        account,
        current_user.display_name,
        "Opportunity Finder test email",
        "This is a test from Opportunity Finder. If you can read it, your mailbox is connected and can send.",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/settings/mailbox", status_code=status.HTTP_204_NO_CONTENT)
def delete_mailbox(db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    mailbox = db.get(Mailbox, current_user.id)
    if mailbox is not None:
        db.delete(mailbox)
        db.commit()
    microsoft.forget(str(current_user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Do-not-contact list ----------------------------------------------------


@router.get("/outreach/suppressions", response_model=list[SuppressionOut])
def list_suppressions(db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    return list(
        db.execute(
            select(Suppression).where(Suppression.owner_id == current_user.id).order_by(Suppression.created_at.desc())
        ).scalars()
    )


@router.post("/outreach/suppressions", response_model=SuppressionOut, status_code=status.HTTP_201_CREATED)
def add_suppression(payload: SuppressionIn, db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    parsed = normalize_suppression(payload.value)
    if parsed is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter an email address or a domain such as example.com.")
    kind, value = parsed
    existing = db.execute(
        select(Suppression).where(Suppression.owner_id == current_user.id, Suppression.kind == kind, Suppression.value == value)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    entry = Suppression(owner_id=current_user.id, kind=kind, value=value, reason="manual", note=payload.note.strip() or None)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


@router.delete("/outreach/suppressions/{suppression_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_suppression(suppression_id: uuid.UUID, db: Session = Depends(sync_db), current_user: User = Depends(get_current_user)):
    entry = db.get(Suppression, suppression_id)
    if entry is None or entry.owner_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    if entry.reason != "manual":
        # Someone asked not to be emailed, or the address bounced: that stays.
        raise _conflict("Opt-outs and bounced addresses can't be removed.")
    db.delete(entry)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Unsubscribe page (public, no login) ------------------------------------


def _page(title: str, body_html: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;background:#f5f7fa;color:#1f2430;margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px}}
main{{background:#fff;border:1px solid #e2e5ea;border-radius:14px;padding:32px;max-width:420px;text-align:center}}
h1{{font-size:20px;margin:0 0 10px}}p{{font-size:14px;line-height:1.5;color:#5b6270;margin:0 0 18px}}
button{{font:inherit;font-weight:700;color:#fff;background:#5563d6;border:0;border-radius:9px;padding:11px 22px;cursor:pointer}}</style>
</head><body><main><h1>{title}</h1>{body_html}</main></body></html>"""


@router.get("/u/{token}", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_page(token: str, db: Session = Depends(sync_db)):
    """Asks for confirmation rather than acting on the GET, because mail
    scanners open every link in an email."""
    known = db.execute(select(OutreachSequence.id).where(OutreachSequence.unsubscribe_token == token)).first()
    if not known:
        return HTMLResponse(_page("Link not valid", "<p>This unsubscribe link is not valid any more.</p>"), status_code=404)
    return _page(
        "Unsubscribe",
        '<p>Confirm that you don\'t want to receive any more emails from this sender.</p>'
        '<form method="post"><button type="submit">Unsubscribe</button></form>',
    )


@router.post("/u/{token}", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe(token: str, db: Session = Depends(sync_db)):
    """Also the target of one-click unsubscribe (the List-Unsubscribe-Post header)."""
    if not apply_unsubscribe(db, token):
        return HTMLResponse(_page("Link not valid", "<p>This unsubscribe link is not valid any more.</p>"), status_code=404)
    return _page("You're unsubscribed", "<p>You won't receive any more emails from this sender.</p>")
