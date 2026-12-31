"""Background job that looks for a contact email for every real
organization a search found. Runs after the search itself has finished, so
results show straight away and addresses fill in as they are found.

Websites are read a few at a time; database writes stay on this thread.
Nothing here sends email or calls a language model.
"""
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.config import settings
from app.db import get_sync_db
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.outreach import Contact
from app.outreach.contact_search import (
    ContactSearchResult,
    LimitedSearcher,
    Reader,
    TavilySearcher,
    WebSearcher,
    find_contacts,
)
from app.outreach.web import SiteReader

logger = logging.getLogger(__name__)

WORKERS = 4
# One web search is made per organization whose own site lists no address.
MAX_WEB_SEARCHES_PER_RUN = 40
# A job that has shown "running" for longer than this was cut off (a server
# restart, say) and may be started again.
STALE_AFTER = timedelta(minutes=20)


def is_running(stats: dict | None, now: datetime | None = None) -> bool:
    info = (stats or {}).get("contact_search") or {}
    if info.get("state") != "running":
        return False
    try:
        started = datetime.fromisoformat(info["started_at"])
    except (KeyError, TypeError, ValueError):
        return False
    return (now or datetime.now(timezone.utc)) - started < STALE_AFTER


def _set_stats(db, run: MissionRun, **values) -> None:
    # Reassigned, not mutated: a JSON column only notices a new object.
    run.stats = {**(run.stats or {}), "contact_search": {**(run.stats or {}).get("contact_search", {}), **values}}
    db.commit()


def _store(db, lead: Lead, result: ContactSearchResult) -> None:
    existing = set(db.execute(select(Contact.email).where(Contact.lead_id == lead.id)).scalars())
    has_primary = bool(existing)
    for item in result.emails:
        if item.email in existing:
            continue
        db.add(Contact(lead_id=lead.id, email=item.email, kind=item.kind, source_url=item.source_url, is_primary=not has_primary))
        has_primary = True
    if result.emails:
        lead.business_email = lead.business_email or result.emails[0].email
        lead.last_updated = datetime.now(timezone.utc)
    lead.contact_search = "found" if lead.business_email else "none"
    db.commit()


def find_contacts_in_run(db, run_id: uuid.UUID, reader: Reader, searcher: WebSearcher | None, workers: int = WORKERS) -> None:
    run = db.get(MissionRun, run_id)
    if run is None or run.status != "completed":
        return
    mission = db.get(Mission, run.mission_id)
    leads = db.execute(
        select(Lead).where(
            Lead.mission_run_id == run.id,
            Lead.is_duplicate.is_(False),
            # Demo organizations are made up: there is nobody to find.
            Lead.is_mock.is_(False),
            Lead.qualification_status == "qualified",
            Lead.business_email.is_(None),
        )
    ).scalars().all()
    if not leads:
        if (run.stats or {}).get("contact_search", {}).get("state") == "running":
            _set_stats(db, run, state="done")
        return

    for lead in leads:
        lead.contact_search = "searching"
    _set_stats(db, run, state="running", started_at=datetime.now(timezone.utc).isoformat(), total=len(leads), found=0)

    limited = LimitedSearcher(searcher, MAX_WEB_SEARCHES_PER_RUN) if searcher is not None else None
    locality = mission.location_text if mission else None
    found = 0

    def look(facts: tuple[str, str | None]) -> ContactSearchResult | None:
        try:
            return find_contacts(facts[0], facts[1], locality, reader, limited)
        except Exception:  # noqa: BLE001 - one unreadable site must not sink the rest
            logger.exception("Contact search failed for %s", facts[1])
            return None

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = pool.map(look, [(lead.org_name, lead.website) for lead in leads])
            for lead, result in zip(leads, results):
                try:
                    _store(db, lead, result or ContactSearchResult([]))
                except Exception:  # noqa: BLE001
                    logger.exception("Storing contacts failed for lead %s", lead.id)
                    db.rollback()
                    continue
                if lead.business_email:
                    found += 1
                    _set_stats(db, run, found=found)
    finally:
        db.rollback()
        db.execute(
            update(Lead).where(Lead.mission_run_id == run_id, Lead.contact_search == "searching").values(contact_search=None)
        )
        _set_stats(db, db.get(MissionRun, run_id), state="done", found=found)


def find_contacts_for_run(mission_run_id: str) -> None:
    db = get_sync_db()
    try:
        searcher = TavilySearcher(settings.tavily_api_key) if settings.tavily_api_key else None
        find_contacts_in_run(db, uuid.UUID(mission_run_id), SiteReader(), searcher)
    except Exception:  # noqa: BLE001 - a background job has nobody to raise to
        logger.exception("Contact search failed for run %s", mission_run_id)
    finally:
        db.close()
