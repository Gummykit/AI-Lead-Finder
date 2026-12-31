"""Background job that prepares outreach for one or more leads: runs the
pipeline in app/outreach/pipeline.py and stores what it produced.

Like mission runs, this is a sync function started via FastAPI
BackgroundTasks, using the sync DB session. Leads are processed one after
another so a free model tier's per-minute limit isn't hit from several
directions at once. Nothing here sends email.
"""
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select

from app.db import get_sync_db
from app.llm.client import LLMClient, LLMError, get_llm
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.outreach import Contact, OutreachMessage, OutreachSequence, SenderProfile
from app.models.research import ResearchNote
from app.outreach.pipeline import LeadFacts, PrepareResult, SenderFacts, prepare
from app.outreach.web import FoundEmail, SiteReader, bare_host, is_platform_host, normalize_url

logger = logging.getLogger(__name__)

# Sequences that already cover an organization: a second lead for the same
# place must not start another one, including after emails went out.
ACTIVE_STATUSES = ("preparing", "ready", "approved", "replied", "finished", "stopped")


def org_key_for(website: str | None) -> str | None:
    url = normalize_url(website)
    if url is None or is_platform_host(url):
        return None
    return bare_host(url) or None


def sender_facts(profile: SenderProfile) -> SenderFacts:
    return SenderFacts(
        sender_name=profile.sender_name.strip(),
        company=profile.company.strip(),
        offer=profile.offer.strip(),
        call_to_action=profile.call_to_action.strip(),
        postal_address=profile.postal_address.strip(),
        signature=profile.signature.strip(),
    )


def _finish(db, sequence: OutreachSequence, status: str, reason: str | None) -> None:
    sequence.status = status
    sequence.reason = reason
    sequence.updated_at = datetime.now(timezone.utc)
    db.commit()


def _earlier_sequence_for_same_org(db, sequence: OutreachSequence, org_key: str | None, email: str | None):
    """Another of this user's sequences that already covers the same
    organization, matched by website host or by contact address."""
    candidates = []
    if org_key:
        candidates += db.execute(
            select(OutreachSequence).where(
                OutreachSequence.owner_id == sequence.owner_id,
                OutreachSequence.org_key == org_key,
                OutreachSequence.id != sequence.id,
                OutreachSequence.status.in_(ACTIVE_STATUSES),
            )
        ).scalars().all()
    if email:
        candidates += db.execute(
            select(OutreachSequence)
            .join(Contact, Contact.lead_id == OutreachSequence.lead_id)
            .where(
                OutreachSequence.owner_id == sequence.owner_id,
                OutreachSequence.id != sequence.id,
                OutreachSequence.status.in_(ACTIVE_STATUSES),
                Contact.is_primary.is_(True),
                Contact.email == email,
            )
        ).scalars().all()
    for other in candidates:
        # Two leads for one organization queued together would otherwise
        # each see the other as "already preparing" and both give way.
        if other.status != "preparing" or (other.created_at, str(other.id)) < (sequence.created_at, str(sequence.id)):
            return other
    return None


def _duplicate_reason(db, other: OutreachSequence) -> str:
    other_lead = db.get(Lead, other.lead_id)
    name = other_lead.org_name if other_lead else "another lead"
    return f"Outreach for this organization already exists under “{name}”."


def _known_contacts(db, lead: Lead) -> list[FoundEmail]:
    """Addresses the contact search already found for this lead, used when
    the website itself lists none."""
    rows = db.execute(
        select(Contact).where(Contact.lead_id == lead.id).order_by(Contact.is_primary.desc(), Contact.created_at)
    ).scalars().all()
    return [FoundEmail(email=c.email, source_url=c.source_url, kind=c.kind, on_domain=True) for c in rows]


def _store(db, sequence: OutreachSequence, lead: Lead, result: PrepareResult) -> None:
    db.execute(delete(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id))

    found = ([result.contact] if result.contact else []) + result.other_contacts
    if found:
        # Only replaced when this run found addresses: a site that could not
        # be read today must not wipe out what was found before.
        db.execute(delete(Contact).where(Contact.lead_id == lead.id))
    for index, item in enumerate(found):
        db.add(Contact(lead_id=lead.id, email=item.email, kind=item.kind, source_url=item.source_url, is_primary=index == 0))
    if result.contact:
        lead.business_email = result.contact.email
        lead.last_updated = datetime.now(timezone.utc)

    if result.research:
        research = result.research
        db.add(
            ResearchNote(
                lead_id=lead.id,
                overview=research.overview or None,
                business_model=research.business_model or None,
                geographic_coverage=research.geographic_coverage or None,
                potential_relationship=research.fit_reason or None,
                evidence=[
                    {"claim": e.claim, "source_url": e.source_url, "confidence": "high", "quote": e.quote}
                    for e in research.evidence
                ],
                suggested_pitch=research.pitch_angle or None,
            )
        )

    for message in result.messages:
        db.add(OutreachMessage(sequence_id=sequence.id, step=message.step, subject=message.subject, body=message.body))

    sequence.pages_read = result.pages_read
    sequence.problems = [{"step": p.step, "problem": p.problem} for p in result.problems]


def _prepare_one(db, sequence_id: str, reader: SiteReader, llm: LLMClient) -> None:
    sequence = db.get(OutreachSequence, uuid.UUID(sequence_id))
    if sequence is None or sequence.status != "preparing":
        return
    lead = db.get(Lead, sequence.lead_id)
    run = db.get(MissionRun, lead.mission_run_id) if lead else None
    mission = db.get(Mission, run.mission_id) if run else None
    profile = db.get(SenderProfile, sequence.owner_id)
    if lead is None or mission is None or profile is None:
        _finish(db, sequence, "failed", "The lead or sender details could not be loaded.")
        return
    if lead.is_mock:
        # Checked again here, right before any work: mock organizations must
        # never get a contact or a draft, however the job was queued.
        _finish(db, sequence, "failed", "This is demo data, not a real organization.")
        return

    sequence.org_key = org_key_for(lead.website)
    sequence.llm_model = llm.model
    db.commit()
    if other := _earlier_sequence_for_same_org(db, sequence, sequence.org_key, None):
        _finish(db, sequence, "duplicate", _duplicate_reason(db, other))
        return

    calls_before = llm.calls
    result = prepare(
        LeadFacts(
            org_name=lead.org_name,
            org_type=lead.org_type,
            category=lead.industry_category,
            address=lead.address,
            website=lead.website,
            mission_objective=mission.objective_text,
        ),
        sender_facts(profile),
        reader,
        llm,
        known_contacts=_known_contacts(db, lead),
    )
    sequence.llm_calls = llm.calls - calls_before

    if result.contact and (other := _earlier_sequence_for_same_org(db, sequence, None, result.contact.email)):
        _finish(db, sequence, "duplicate", _duplicate_reason(db, other))
        return

    _store(db, sequence, lead, result)
    _finish(db, sequence, result.status, result.reason)


def prepare_outreach(sequence_ids: list[str]) -> None:
    db = get_sync_db()
    try:
        try:
            llm = get_llm()
        except LLMError as exc:
            for sequence_id in sequence_ids:
                sequence = db.get(OutreachSequence, uuid.UUID(sequence_id))
                if sequence is not None and sequence.status == "preparing":
                    _finish(db, sequence, "failed", str(exc))
            return

        reader = SiteReader()
        for sequence_id in sequence_ids:
            try:
                _prepare_one(db, sequence_id, reader, llm)
            except Exception:  # noqa: BLE001 - one bad lead must not sink the batch
                logger.exception("Preparing outreach failed for sequence %s", sequence_id)
                db.rollback()
                sequence = db.get(OutreachSequence, uuid.UUID(sequence_id))
                if sequence is not None:
                    _finish(db, sequence, "failed", "Something went wrong while preparing this lead. Try again.")
    finally:
        db.close()
