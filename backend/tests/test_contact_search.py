"""The background search for an organization's contact email."""
import uuid

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.db import sync_engine
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.outreach import Contact
from app.models.user import User
from app.outreach.contact_search import (
    LimitedSearcher,
    SearchResult,
    emails_from_search,
    find_contacts,
    own_host,
    search_query,
)
from app.outreach.web import FoundEmail, Page, SiteReadResult
from app.tasks.contact_tasks import find_contacts_in_run, is_running

SITE_EMAIL = FoundEmail("info@bakery.com", "https://bakery.com/contact", "shared", True)


class FakeReader:
    """Websites by address: a SiteReadResult, or an exception to raise."""

    def __init__(self, sites=None):
        self.sites = sites or {}
        self.read_urls = []

    def read(self, website):
        self.read_urls.append(website)
        answer = self.sites.get(website, SiteReadResult([], [], "The website could not be opened."))
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeSearcher:
    def __init__(self, results=None):
        self.results = results or []
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        return self.results


def test_an_address_on_the_website_needs_no_web_search():
    searcher = FakeSearcher()
    reader = FakeReader({"bakery.com": SiteReadResult([Page("https://bakery.com/", "Hi")], [SITE_EMAIL])})
    result = find_contacts("Corner Bakery", "bakery.com", "Charlotte, NC", reader, searcher)
    assert [e.email for e in result.emails] == ["info@bakery.com"] and not result.searched_web
    assert searcher.queries == []


def test_a_site_with_no_address_falls_back_to_a_web_search():
    searcher = FakeSearcher([SearchResult("https://directory.example/corner-bakery", "Corner Bakery. Email: Orders@Bakery.com")])
    reader = FakeReader({"bakery.com": SiteReadResult([Page("https://bakery.com/", "Hi")], [])})
    result = find_contacts("Corner Bakery", "bakery.com", "Charlotte, NC", reader, searcher)
    assert result.searched_web
    assert [(e.email, e.source_url) for e in result.emails] == [("orders@bakery.com", "https://directory.example/corner-bakery")]
    assert searcher.queries == ['"Corner Bakery" Charlotte, NC contact email "@bakery.com"']


def test_search_results_are_only_believed_on_the_organizations_own_domain():
    results = [
        SearchResult(
            "https://directory.example/bakeries",
            "Other Bakery: hello@otherbakery.com. Corner Bakery owner: cornerbakery@gmail.com. "
            "Listing by sales@directory.example. Corner Bakery: jane.doe@mail.bakery.com, noreply@bakery.com, info@bakery.com",
        )
    ]
    found = emails_from_search(results, "bakery.com")
    # The shared inbox ranks ahead of one person's; everything off-domain,
    # including a free-mail address that merely looks right, is left out.
    assert [e.email for e in found] == ["info@bakery.com", "jane.doe@mail.bakery.com"]
    assert found[1].kind == "personal"


@pytest.mark.parametrize("website", [None, "", "https://facebook.com/cornerbakery", "not a url"])
def test_without_a_domain_of_its_own_nothing_is_searched(website):
    searcher = FakeSearcher([SearchResult("https://x.example", "info@bakery.com")])
    assert own_host(website) is None
    assert find_contacts("Corner Bakery", website, None, FakeReader(), searcher).emails == []
    assert searcher.queries == []


def test_no_search_service_means_website_only():
    assert find_contacts("Corner Bakery", "bakery.com", None, FakeReader(), None).emails == []


def test_the_query_leaves_out_a_missing_place():
    assert search_query("Corner Bakery", "bakery.com", None) == '"Corner Bakery" contact email "@bakery.com"'


def test_the_search_allowance_is_not_exceeded():
    inner = FakeSearcher([SearchResult("https://x.example", "info@bakery.com")])
    limited = LimitedSearcher(inner, 1)
    reader = FakeReader()
    first = find_contacts("Corner Bakery", "bakery.com", None, reader, limited)
    second = find_contacts("Corner Bakery", "bakery.com", None, reader, limited)
    assert [e.email for e in first.emails] == ["info@bakery.com"]
    assert second.emails == [] and not second.searched_web
    assert len(inner.queries) == 1


def test_is_running_ignores_a_job_that_was_cut_off():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    recent = {"contact_search": {"state": "running", "started_at": (now - timedelta(minutes=2)).isoformat()}}
    old = {"contact_search": {"state": "running", "started_at": (now - timedelta(hours=2)).isoformat()}}
    assert is_running(recent, now)
    assert not is_running(old, now)
    assert not is_running({"contact_search": {"state": "done"}}, now)
    assert not is_running({}, now) and not is_running(None, now)


# --- the job, against a real Postgres inside a rolled-back transaction ---


@pytest.fixture
def db():
    try:
        connection = sync_engine.connect()
    except Exception:  # noqa: BLE001
        pytest.skip("no database reachable")
    transaction = connection.begin()
    columns = {c["name"] for c in inspect(connection).get_columns("leads")} if inspect(connection).has_table("leads") else set()
    if "contact_search" not in columns:
        transaction.rollback()
        connection.close()
        pytest.skip("database is not migrated to 0008")
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def run(db):
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", display_name="Sam Lee")
    db.add(user)
    db.flush()
    mission = Mission(owner_id=user.id, location_text="Charlotte, NC", radius_miles=25, lead_type="vendor", objective_text="Find vendors")
    db.add(mission)
    db.flush()
    run = MissionRun(mission_id=mission.id, status="completed", stats={"raw_results": 5})
    db.add(run)
    db.commit()
    return run


def add_lead(db, run, name, website, **fields):
    lead = Lead(mission_run_id=run.id, org_name=name, website=website, **{"qualification_status": "qualified", **fields})
    db.add(lead)
    db.commit()
    return lead


def contacts_of(db, lead):
    rows = db.execute(select(Contact).where(Contact.lead_id == lead.id).order_by(Contact.is_primary.desc())).scalars().all()
    return [(c.email, c.is_primary, c.source_url) for c in rows]


def test_the_job_fills_in_addresses_and_reports_progress(db, run):
    on_site = add_lead(db, run, "Corner Bakery", "bakery.com")
    by_search = add_lead(db, run, "Mill Coffee", "millcoffee.com")
    nothing = add_lead(db, run, "Quiet Farm", "quietfarm.com")
    broken = add_lead(db, run, "Broken Site", "broken.com")
    reader = FakeReader(
        {
            "bakery.com": SiteReadResult(
                [Page("https://bakery.com/", "Hi")], [SITE_EMAIL, FoundEmail("jane.doe@bakery.com", "https://bakery.com/team", "personal", True)]
            ),
            "millcoffee.com": SiteReadResult([Page("https://millcoffee.com/", "Hi")], []),
            "broken.com": RuntimeError("boom"),
        }
    )
    searcher = FakeSearcher([SearchResult("https://guide.example/mill", "Write to hello@millcoffee.com")])

    find_contacts_in_run(db, run.id, reader, searcher, workers=2)

    assert (on_site.business_email, on_site.contact_search) == ("info@bakery.com", "found")
    assert contacts_of(db, on_site) == [
        ("info@bakery.com", True, "https://bakery.com/contact"),
        ("jane.doe@bakery.com", False, "https://bakery.com/team"),
    ]
    assert (by_search.business_email, by_search.contact_search) == ("hello@millcoffee.com", "found")
    assert contacts_of(db, by_search) == [("hello@millcoffee.com", True, "https://guide.example/mill")]
    assert (nothing.business_email, nothing.contact_search) == (None, "none")
    assert (broken.business_email, broken.contact_search) == (None, "none")
    info = run.stats["contact_search"]
    assert (info["state"], info["total"], info["found"]) == ("done", 4, 2)
    assert run.stats["raw_results"] == 5  # the search's own numbers are kept


def test_the_job_skips_demo_duplicate_rejected_and_already_known_leads(db, run):
    demo = add_lead(db, run, "Demo Org", "demo.com", is_mock=True)
    duplicate = add_lead(db, run, "Twin", "twin.com", is_duplicate=True)
    rejected = add_lead(db, run, "Far Away", "far.com", qualification_status="rejected")
    known = add_lead(db, run, "Known", "known.com", business_email="hi@known.com")
    reader = FakeReader()

    find_contacts_in_run(db, run.id, reader, FakeSearcher())

    assert reader.read_urls == []
    assert [lead.contact_search for lead in (demo, duplicate, rejected, known)] == [None] * 4
    assert "contact_search" not in run.stats


def test_the_job_waits_for_a_finished_search(db, run):
    lead = add_lead(db, run, "Corner Bakery", "bakery.com")
    run.status = "scoring"
    db.commit()
    reader = FakeReader()
    find_contacts_in_run(db, run.id, reader, None)
    assert reader.read_urls == [] and lead.contact_search is None


def test_running_the_job_again_adds_nothing_twice(db, run):
    lead = add_lead(db, run, "Mill Coffee", "millcoffee.com")
    reader = FakeReader({"millcoffee.com": SiteReadResult([Page("https://millcoffee.com/", "Hi")], [])})
    find_contacts_in_run(db, run.id, reader, None)
    assert lead.contact_search == "none"

    searcher = FakeSearcher([SearchResult("https://guide.example/mill", "hello@millcoffee.com")])
    find_contacts_in_run(db, run.id, reader, searcher)
    find_contacts_in_run(db, run.id, reader, searcher)  # nothing left to look up
    assert lead.contact_search == "found"
    assert contacts_of(db, lead) == [("hello@millcoffee.com", True, "https://guide.example/mill")]
    assert len(searcher.queries) == 1


def test_an_announced_lookup_with_nothing_to_do_is_closed(db, run):
    run.stats = {**run.stats, "contact_search": {"state": "running", "started_at": "2026-12-31T12:00:00+00:00", "total": 0, "found": 0}}
    db.commit()
    find_contacts_in_run(db, run.id, FakeReader(), None)
    assert run.stats["contact_search"]["state"] == "done"
