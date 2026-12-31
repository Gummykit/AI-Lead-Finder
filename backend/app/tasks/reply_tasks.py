"""Reads the mailbox for answers to our emails and acts on them.

What happens is decided here, in code, before any model sees the reply:

  a person replied   -> the sequence stops; unsent follow-ups are cancelled
  they asked to stop -> also added to the do-not-contact list
  a bounce           -> the sequence stops and the address is blocked
  an automatic reply -> the next follow-up is pushed back a few days

If the inbox can't be read, that is recorded on the mailbox and follow-ups
hold until a later check succeeds.
"""
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.llm.client import LLMError, get_llm
from app.models.crm import CrmLeadState, CrmStatusHistory
from app.models.lead import Lead
from app.models.outreach import Mailbox, OutreachMessage, OutreachReply, OutreachSequence, SenderProfile, Suppression
from app.outreach.inbox import (
    REPLY_TEXT_LIMIT,
    ImapAccount,
    ImapReader,
    InboundHeader,
    InboxReader,
    InboxUnavailable,
    asks_to_stop,
    body_text,
    parse_bounce,
    parse_header,
    strip_id,
    strip_quoted,
)
from app.outreach.pipeline import JsonModel
from app.outreach.reply_ai import sort_and_draft
from app.outreach.sending import decrypt_password
from app.tasks.outreach_tasks import sender_facts
from app.tasks.send_tasks import profile_complete, suppression_set

logger = logging.getLogger(__name__)

AUTO_REPLY_DELAY = timedelta(days=4)
LOOK_BACK_LIMIT = timedelta(days=60)
OVERLAP = timedelta(days=1)
UNSENT = ("draft", "approved")
MAY_HAVE_GONE_OUT = ("sent", "unclear")


@dataclass
class ReplyCheck:
    ok: bool
    new: int = 0
    error: str | None = None


@dataclass
class _Sent:
    message: OutreachMessage
    sequence: OutreachSequence


def _block(db: Session, owner_id: uuid.UUID, addresses: set[str], reason: str, known: set[tuple[str, str]]) -> None:
    for address in addresses:
        if address and ("email", address) not in known:
            db.add(Suppression(owner_id=owner_id, kind="email", value=address, reason=reason))
            known.add(("email", address))


def _cancel_unsent(db: Session, sequence: OutreachSequence) -> None:
    for message in db.execute(select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id)).scalars():
        if message.status in UNSENT:
            message.status = "cancelled"


def _sequence_addresses(db: Session, sequence: OutreachSequence) -> set[str]:
    rows = db.execute(select(OutreachMessage.to_email).where(OutreachMessage.sequence_id == sequence.id)).scalars()
    return {address.lower() for address in rows if address}


def _mark_responded(db: Session, sequence: OutreachSequence, now: datetime) -> None:
    state = db.get(CrmLeadState, sequence.lead_id)
    if state is None or state.status != "contacted":
        return
    db.add(
        CrmStatusHistory(
            lead_id=sequence.lead_id, from_status="contacted", to_status="responded", note="Reply received", changed_by=sequence.owner_id
        )
    )
    state.status = "responded"
    state.updated_at = now


def opt_out(db: Session, reply: OutreachReply, sequence: OutreachSequence, known: set[tuple[str, str]], now: datetime) -> None:
    """The person asked not to be emailed: block every address involved and end the sequence."""
    _block(db, sequence.owner_id, _sequence_addresses(db, sequence) | {reply.from_email}, "unsubscribe", known)
    _cancel_unsent(db, sequence)
    reply.opted_out = True
    sequence.status = "stopped"
    sequence.reason = "They asked not to be emailed again."
    sequence.updated_at = now


def _apply_human(
    db: Session, reply: OutreachReply, sequence: OutreachSequence, own_words: str, known: set[tuple[str, str]], now: datetime
) -> None:
    _cancel_unsent(db, sequence)
    # Judged on their own words only, never on our email quoted underneath
    # (whose footer itself says "unsubscribe" and "no thanks").
    if asks_to_stop(own_words):
        opt_out(db, reply, sequence, known, now)
        return
    if sequence.status in ("approved", "finished"):
        sequence.status = "replied"
        sequence.reason = "They replied, so no more emails will be sent automatically."
    sequence.updated_at = now
    _mark_responded(db, sequence, now)


def _apply_auto_reply(reply: OutreachReply, sequence: OutreachSequence, now: datetime) -> None:
    reply.handled_at = now  # nothing for the user to do
    if sequence.status == "approved":
        sequence.hold_until = max(sequence.hold_until or now, now + AUTO_REPLY_DELAY)
        sequence.updated_at = now


def _apply_bounce(
    db: Session, sequence: OutreachSequence, sent: OutreachMessage | None, addresses: set[str], known: set[tuple[str, str]], now: datetime
) -> None:
    _block(db, sequence.owner_id, addresses, "bounce", known)
    _cancel_unsent(db, sequence)
    if sent is not None and sent.status == "sent":
        sent.status = "failed"
        sent.send_error = "This email bounced: the mail server could not deliver it."
    if sequence.status in ("approved", "finished", "replied"):
        sequence.status = "stopped"
        sequence.reason = "The email could not be delivered (it bounced), so the address was added to your do-not-contact list."
    sequence.updated_at = now


def _suggest(db: Session, reply: OutreachReply, sequence: OutreachSequence, llm: JsonModel, known: set[tuple[str, str]], now: datetime) -> None:
    profile = db.get(SenderProfile, sequence.owner_id)
    lead = db.get(Lead, sequence.lead_id)
    if not profile_complete(profile) or lead is None:
        return
    first = db.execute(
        select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id, OutreachMessage.step == 1)
    ).scalar_one_or_none()
    result = sort_and_draft(
        llm,
        org_name=lead.org_name,
        sender=sender_facts(profile),
        sent_text=(first.sent_text or first.body) if first else "",
        reply_text=reply.body,
    )
    reply.category = result.category
    reply.summary = result.summary.strip()[:500] or None
    if not reply.answer_body.strip() and reply.answer_status == "draft":
        reply.answer_body = result.answer.strip()
        reply.answer_suggested = True
    if result.category == "unsubscribe" and not reply.opted_out:
        # Blocking more than strictly needed is the safe direction.
        opt_out(db, reply, sequence, known, now)


def suggest_answer(db: Session, reply: OutreachReply, llm: JsonModel | None = None) -> None:
    """Sorts one reply and drafts an answer. Raises LLMError when the model can't."""
    sequence = db.get(OutreachSequence, reply.sequence_id)
    _suggest(db, reply, sequence, llm or get_llm(), suppression_set(db, reply.owner_id), datetime.now(timezone.utc))
    db.commit()


def check_replies_for_owner(
    db: Session,
    owner_id: uuid.UUID,
    *,
    reader: InboxReader | None = None,
    now: datetime | None = None,
    llm: JsonModel | None = None,
) -> ReplyCheck:
    now = now or datetime.now(timezone.utc)
    mailbox = db.get(Mailbox, owner_id)
    password = decrypt_password(mailbox.password_encrypted) if mailbox else None
    if mailbox is None or password is None:
        return ReplyCheck(ok=False, error="No mailbox is connected.")
    if not mailbox.imap_host:
        return ReplyCheck(ok=False, error="Reply checking is not set up for this mailbox.")

    sent_rows = db.execute(
        select(OutreachMessage, OutreachSequence)
        .join(OutreachSequence, OutreachSequence.id == OutreachMessage.sequence_id)
        .where(OutreachSequence.owner_id == owner_id, OutreachMessage.status.in_(MAY_HAVE_GONE_OUT))
        .order_by(OutreachMessage.locked_at)
    ).all()
    if not sent_rows:
        # Nothing has gone out, so there is nothing a reply could answer.
        mailbox.replies_checked_at, mailbox.reply_check_error = now, None
        db.commit()
        return ReplyCheck(ok=True)

    by_id: dict[str, _Sent] = {}
    by_address: dict[str, tuple[_Sent, datetime]] = {}
    earliest = now
    for message, sequence in sent_rows:
        went_out = message.sent_at or message.locked_at or now
        earliest = min(earliest, went_out)
        if message.smtp_message_id:
            by_id[strip_id(message.smtp_message_id)] = _Sent(message, sequence)
        if message.to_email:
            by_address[message.to_email.lower()] = (_Sent(message, sequence), went_out)
    for reply in db.execute(
        select(OutreachReply).where(OutreachReply.owner_id == owner_id, OutreachReply.answer_message_id.is_not(None))
    ).scalars():
        sequence = db.get(OutreachSequence, reply.sequence_id)
        if sequence is not None:
            by_id.setdefault(strip_id(reply.answer_message_id), _Sent(None, sequence))

    seen = set(db.execute(select(OutreachReply.message_key).where(OutreachReply.owner_id == owner_id)).scalars())
    known = suppression_set(db, owner_id)
    since = max((mailbox.replies_checked_at or earliest) - OVERLAP, earliest - OVERLAP, now - LOOK_BACK_LIMIT)
    account = ImapAccount(host=mailbox.imap_host, port=mailbox.imap_port, username=mailbox.smtp_username, password=password)
    own_address = mailbox.email.lower()

    new_humans: list[tuple[OutreachReply, OutreachSequence]] = []
    count = 0
    inbox = None
    try:
        inbox = (reader or ImapReader()).open(account)
        headers = [parse_header(uid, raw) for uid, raw in inbox.headers_since(since)]
        headers.sort(key=lambda h: h.date or now)
        for header in headers:
            if header.message_key in seen or header.from_email == own_address:
                continue
            stored = _process(db, inbox, header, by_id, by_address, known, owner_id, now)
            if stored is None:
                continue
            seen.add(header.message_key)
            count += 1
            if stored[0].kind == "human" and not stored[0].opted_out:
                new_humans.append(stored)
        mailbox.replies_checked_at, mailbox.reply_check_error = now, None
        db.commit()
    except InboxUnavailable as exc:
        db.rollback()
        mailbox = db.get(Mailbox, owner_id)
        mailbox.reply_check_error = str(exc)
        db.commit()
        return ReplyCheck(ok=False, error=str(exc))
    except Exception:  # noqa: BLE001 - unknown state: record it so follow-ups hold
        logger.exception("Reply check failed for owner %s", owner_id)
        db.rollback()
        mailbox = db.get(Mailbox, owner_id)
        mailbox.reply_check_error = "Something unexpected went wrong while reading the inbox."
        db.commit()
        return ReplyCheck(ok=False, error=mailbox.reply_check_error)
    finally:
        if inbox is not None:
            inbox.close()

    if new_humans and settings.reply_ai_enabled:
        _suggest_all(db, new_humans, llm, known, now)
    return ReplyCheck(ok=True, new=count)


def _suggest_all(db: Session, replies, llm: JsonModel | None, known: set[tuple[str, str]], now: datetime) -> None:
    try:
        llm = llm or get_llm()
    except LLMError:
        return
    for reply, sequence in replies:
        try:
            _suggest(db, reply, sequence, llm, known, now)
            db.commit()
        except LLMError as exc:
            # The reply stays in the inbox unsorted, for the user to read.
            logger.warning("Could not sort reply %s: %s", reply.id, exc)
            db.rollback()


def _process(
    db: Session,
    inbox,
    header: InboundHeader,
    by_id: dict[str, _Sent],
    by_address: dict[str, tuple[_Sent, datetime]],
    known: set[tuple[str, str]],
    owner_id: uuid.UUID,
    now: datetime,
) -> tuple[OutreachReply, OutreachSequence] | None:
    """Stores the message and applies its effect if it answers one of our
    emails; returns None for everything else in the inbox."""
    received = header.date or now
    raw: bytes | None = None
    match: _Sent | None = next((by_id[i] for i in header.answers if i in by_id), None)
    kind = "auto_reply" if header.auto_reply else "human"
    bounced: set[str] = set()

    if header.bounce_candidate:
        raw = inbox.full(header.uid)
        bounce = parse_bounce(raw)
        match = next((by_id[i] for i in bounce.original_ids if i in by_id), match)
        ours = {a for a in bounce.recipients if a in by_address}
        if match is None and ours:
            match = by_address[sorted(ours)[0]][0]
        if match is None:
            return None
        if not bounce.permanent:
            return None  # a "still trying" notice changes nothing
        kind = "bounce"
        bounced = ours or ({match.message.to_email.lower()} if match.message is not None and match.message.to_email else set())
    elif match is None and header.from_email in by_address:
        candidate, went_out = by_address[header.from_email]
        if received >= went_out - timedelta(minutes=5):
            match = candidate
    if match is None:
        return None

    raw = raw if raw is not None else inbox.full(header.uid)
    sequence = match.sequence
    first = db.execute(
        select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id, OutreachMessage.step == 1)
    ).scalar_one_or_none()
    text = body_text(raw)
    own_words = text if kind == "bounce" else strip_quoted(text, (first.sent_text or "") if first else "")
    reply = OutreachReply(
        sequence_id=sequence.id,
        owner_id=owner_id,
        message_key=header.message_key,
        kind=kind,
        from_email=header.from_email or "unknown",
        from_name=header.from_name[:200],
        subject=header.subject[:300],
        body=(own_words or text)[:REPLY_TEXT_LIMIT],
        received_at=received,
    )
    db.add(reply)
    if kind == "human":
        _apply_human(db, reply, sequence, own_words, known, now)
    elif kind == "auto_reply":
        _apply_auto_reply(reply, sequence, now)
    else:
        _apply_bounce(db, sequence, match.message, bounced, known, now)
    db.flush()
    return reply, sequence
