"""The send job and the approval endpoints, against a real Postgres.

Everything runs inside one transaction that is rolled back afterwards, so
the database is left exactly as it was. No mail server is contacted: a fake
transport records what would have gone out. Skipped when no migrated
database is reachable.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import sync_engine
from app.deps import get_current_user
from app.main import app
from app.models.crm import CrmLeadState
from app.models.lead import Lead
from app.models.mission import Mission, MissionRun
from app.models.outreach import Contact, Mailbox, OutreachMessage, OutreachSequence, SenderProfile, Suppression
from app.models.user import User
from app.outreach.inbox import InboxUnavailable
from app.outreach.sending import NotSent, Unclear, encrypt_password
from app.routers import outreach_sending
from app.tasks import send_tasks
from app.tasks.send_tasks import apply_unsubscribe, plan, send_due_for_owner

WEDNESDAY_10AM_NY = datetime(2026, 12, 30, 15, 0, tzinfo=timezone.utc)


class FakeInbox:
    def __init__(self, mails):
        self.mails = mails
        self.fetched = []
        self.closed = False

    def headers_since(self, since):
        self.since = since
        return [(str(index), raw) for index, raw in enumerate(self.mails)]

    def full(self, uid):
        self.fetched.append(uid)
        return self.mails[int(uid)]

    def close(self):
        self.closed = True


class FakeReader:
    """Stands in for the IMAP server: `mails` is what is in the inbox."""

    def __init__(self, mails=None, fail_with: Exception | None = None):
        self.mails = list(mails or [])
        self.fail_with = fail_with
        self.opened = []
        self.inboxes = []

    def open(self, account):
        if self.fail_with:
            raise self.fail_with
        self.opened.append(account)
        self.inboxes.append(FakeInbox(self.mails))
        return self.inboxes[-1]


class FakeTransport:
    def __init__(self, fail_with: Exception | None = None):
        self.sent = []
        self.verified = []
        self.fail_with = fail_with

    def verify(self, account):
        if self.fail_with:
            raise self.fail_with
        self.verified.append(account)

    def send(self, account, message):
        if self.fail_with:
            raise self.fail_with
        self.sent.append((account, message))


@pytest.fixture
def db(monkeypatch):
    try:
        connection = sync_engine.connect()
    except Exception:  # noqa: BLE001
        pytest.skip("no database reachable")
    transaction = connection.begin()
    if not inspect(connection).has_table("mailboxes"):
        transaction.rollback()
        connection.close()
        pytest.skip("database is not migrated to 0005")
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    monkeypatch.setattr(settings, "outreach_sending_enabled", True)
    monkeypatch.setattr(settings, "mailbox_secret_key", "test-secret")
    monkeypatch.setattr(settings, "public_api_url", "https://api.example")
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def owner(db):
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", display_name="Sam Lee")
    db.add(user)
    db.flush()
    db.add(
        SenderProfile(
            owner_id=user.id, sender_name="Sam Lee", company="Ssaye", offer="A marketplace.", call_to_action="A call.", postal_address="PO Box 1, Charlotte, NC"
        )
    )
    db.add(
        Mailbox(
            owner_id=user.id,
            email="sam@ssaye.example",
            smtp_host="smtp.gmail.com",
            smtp_port=465,
            smtp_username="sam@ssaye.example",
            password_encrypted=encrypt_password("app-password"),
            daily_limit=10,
        )
    )
    mission = Mission(owner_id=user.id, location_text="Charlotte, NC", radius_miles=25, lead_type="vendor", objective_text="Find vendors")
    db.add(mission)
    db.flush()
    run = MissionRun(mission_id=mission.id)
    db.add(run)
    db.flush()
    user.run_id = run.id
    db.commit()
    return user


def make_sequence(db, owner, *, email="info@bakery.com", status="approved", message_status="approved", is_mock=False, org="Bakery"):
    lead = Lead(mission_run_id=owner.run_id, org_name=org, is_mock=is_mock)
    db.add(lead)
    db.flush()
    db.add(CrmLeadState(lead_id=lead.id, owner_id=owner.id, status="saved"))
    if email:
        db.add(Contact(lead_id=lead.id, email=email, kind="shared", source_url="https://bakery.com/contact", is_primary=True))
    sequence = OutreachSequence(
        lead_id=lead.id,
        owner_id=owner.id,
        status=status,
        unsubscribe_token=uuid.uuid4().hex,
        approved_at=WEDNESDAY_10AM_NY - timedelta(hours=1) if status == "approved" else None,
    )
    db.add(sequence)
    db.flush()
    for step in (1, 2, 3):
        subject = "Listing your bread" if step == 1 else "Re: Listing your bread"
        db.add(OutreachMessage(sequence_id=sequence.id, step=step, subject=subject, body=f"Hello from step {step}.", status=message_status))
    db.commit()
    return sequence


def messages(db, sequence):
    db.expire_all()
    return {
        m.step: m
        for m in db.execute(select(OutreachMessage).where(OutreachMessage.sequence_id == sequence.id)).scalars()
    }


def run(db, owner, transport=None, now=WEDNESDAY_10AM_NY):
    transport = transport or FakeTransport()
    return send_due_for_owner(db, owner.id, transport=transport, now=now, sleep=lambda s: None), transport


# --- The send job -----------------------------------------------------------


def test_sends_the_approved_first_email_and_records_it(db, owner):
    sequence = make_sequence(db, owner)
    result, transport = run(db, owner)

    assert result.sent == 1
    [(account, email)] = transport.sent
    assert email["To"] == "info@bakery.com"
    assert email["From"] == "Sam Lee <sam@ssaye.example>"
    assert account.password == "app-password"
    text = email.get_content()
    assert "Hello from step 1." in text and "PO Box 1, Charlotte, NC" in text
    assert f"https://api.example/u/{sequence.unsubscribe_token}" in text

    first = messages(db, sequence)[1]
    assert first.status == "sent" and first.to_email == "info@bakery.com" and first.sent_at is not None
    assert first.sent_text.strip() == text.strip()
    assert db.get(CrmLeadState, sequence.lead_id).status == "contacted"


def test_running_again_never_sends_the_same_email_twice(db, owner):
    make_sequence(db, owner)
    transport = FakeTransport()
    run(db, owner, transport)
    run(db, owner, transport)
    run(db, owner, transport)
    assert len(transport.sent) == 1


def test_follow_ups_wait_when_replies_cannot_be_checked(db, owner):
    # This mailbox has no inbox details, so nobody can tell whether the
    # organization has answered: only the first email ever goes out.
    sequence = make_sequence(db, owner)
    transport = FakeTransport()
    run(db, owner, transport)
    result, _ = run(db, owner, transport, now=WEDNESDAY_10AM_NY + timedelta(days=7))
    assert len(transport.sent) == 1
    assert any("reply checking" in reason for reason in result.held)
    after = messages(db, sequence)
    assert after[2].status == "approved" and after[3].status == "approved"


def test_nothing_goes_out_while_sending_is_switched_off(db, owner, monkeypatch):
    monkeypatch.setattr(settings, "outreach_sending_enabled", False)
    sequence = make_sequence(db, owner)
    result, transport = run(db, owner)
    assert transport.sent == [] and "switched off" in result.held[0]
    assert messages(db, sequence)[1].status == "approved"


@pytest.mark.parametrize(
    "setup, expected",
    [
        (lambda db, owner: setattr(db.get(Mailbox, owner.id), "paused", True), "paused"),
        (lambda db, owner: db.delete(db.get(Mailbox, owner.id)), "No mailbox"),
        (lambda db, owner: setattr(db.get(SenderProfile, owner.id), "postal_address", " "), "sender details"),
        (lambda db, owner: db.add(Suppression(owner_id=owner.id, kind="email", value="info@bakery.com")), "do-not-contact"),
        (lambda db, owner: db.add(Suppression(owner_id=owner.id, kind="domain", value="bakery.com")), "do-not-contact"),
    ],
)
def test_held_back(db, owner, setup, expected):
    make_sequence(db, owner)
    setup(db, owner)
    db.commit()
    result, transport = run(db, owner)
    assert transport.sent == [] and expected in result.held[0]


def test_held_outside_business_hours_and_on_weekends(db, owner):
    make_sequence(db, owner)
    for moment in (datetime(2026, 12, 30, 3, 0, tzinfo=timezone.utc), datetime(2026, 12, 26, 15, 0, tzinfo=timezone.utc)):
        result, transport = run(db, owner, now=moment)
        assert transport.sent == [] and "Outside sending hours" in result.held[0]


def test_mock_leads_and_unapproved_drafts_are_never_sent(db, owner):
    make_sequence(db, owner, is_mock=True, org="Demo Co")
    make_sequence(db, owner, status="ready", message_status="draft", org="Draft Co", email="hi@draft.com")
    make_sequence(db, owner, status="rejected", message_status="cancelled", org="Rejected Co", email="hi@rejected.com")
    # Approved text on a sequence that is no longer approved must not go either.
    make_sequence(db, owner, status="stopped", message_status="approved", org="Stopped Co", email="hi@stopped.com")
    result, transport = run(db, owner)
    assert transport.sent == []
    assert any("demo data" in reason for reason in result.held)


def test_the_daily_limit_holds_the_rest_until_tomorrow(db, owner):
    db.get(Mailbox, owner.id).daily_limit = 2
    for n in range(3):
        make_sequence(db, owner, email=f"info@shop{n}.com", org=f"Shop {n}")
    transport = FakeTransport()
    result, _ = run(db, owner, transport)
    assert result.sent == 2 and "limit of 2" in result.held[0]
    # A later run the same day sends nothing more...
    result, _ = run(db, owner, transport, now=WEDNESDAY_10AM_NY + timedelta(hours=2))
    assert len(transport.sent) == 2
    # ...and the next working day the third one goes.
    result, _ = run(db, owner, transport, now=WEDNESDAY_10AM_NY + timedelta(days=1))
    assert len(transport.sent) == 3


def test_a_broken_connection_is_held_for_the_user_and_not_retried(db, owner):
    sequence = make_sequence(db, owner)
    result, _ = run(db, owner, FakeTransport(fail_with=Unclear("The connection broke while sending.")))
    assert result.unclear == 1
    assert messages(db, sequence)[1].status == "unclear"

    result, transport = run(db, owner)  # the mail server is fine again
    assert transport.sent == [] and result.sent == 0
    assert messages(db, sequence)[1].status == "unclear"


def test_an_unexpected_error_is_also_treated_as_cannot_tell(db, owner):
    sequence = make_sequence(db, owner)
    run(db, owner, FakeTransport(fail_with=RuntimeError("boom")))
    assert messages(db, sequence)[1].status == "unclear"


def test_a_mailbox_problem_puts_the_email_back_and_stops_the_run(db, owner):
    first = make_sequence(db, owner)
    second = make_sequence(db, owner, email="info@mill.org", org="Mill")
    result, _ = run(db, owner, FakeTransport(fail_with=NotSent("The mail server rejected the sign-in.", mailbox_problem=True)))
    assert result.sent == 0 and "rejected the sign-in" in result.held[0]
    assert messages(db, first)[1].status == "approved" and messages(db, second)[1].status == "approved"
    assert "rejected the sign-in" in db.get(Mailbox, owner.id).last_error

    result, transport = run(db, owner)
    assert result.sent == 2 and db.get(Mailbox, owner.id).last_error is None


def test_a_refused_address_fails_and_goes_on_the_do_not_contact_list(db, owner):
    sequence = make_sequence(db, owner)
    result, _ = run(db, owner, FakeTransport(fail_with=NotSent("The mail server refused the recipient's address.", address_rejected=True)))
    assert result.failed == 1 and messages(db, sequence)[1].status == "failed"
    assert ("email", "info@bakery.com") in send_tasks.suppression_set(db, owner.id)
    assert db.get(CrmLeadState, sequence.lead_id).status == "saved"


def test_an_email_locked_by_a_run_that_died_becomes_unclear(db, owner):
    sequence = make_sequence(db, owner)
    first = messages(db, sequence)[1]
    first.status = "sending"
    first.locked_at = WEDNESDAY_10AM_NY - timedelta(minutes=30)
    db.commit()
    result, transport = run(db, owner)
    assert transport.sent == [] and messages(db, sequence)[1].status == "unclear"


def test_an_email_locked_a_moment_ago_is_left_alone(db, owner):
    sequence = make_sequence(db, owner)
    first = messages(db, sequence)[1]
    first.status = "sending"
    first.locked_at = WEDNESDAY_10AM_NY - timedelta(seconds=20)
    db.commit()
    result, transport = run(db, owner)
    assert transport.sent == [] and messages(db, sequence)[1].status == "sending"


def test_only_one_run_can_take_the_lock(db, owner):
    sequence = make_sequence(db, owner)
    message_id = messages(db, sequence)[1].id
    assert send_tasks._lock(db, message_id, WEDNESDAY_10AM_NY) is True
    assert send_tasks._lock(db, message_id, WEDNESDAY_10AM_NY) is False


def test_the_preview_matches_what_a_run_does_without_sending(db, owner):
    db.get(Mailbox, owner.id).daily_limit = 1
    make_sequence(db, owner)
    make_sequence(db, owner, email="info@mill.org", org="Mill")
    decisions = plan(db, owner.id, WEDNESDAY_10AM_NY)
    assert [d.reason is None for d in decisions] == [True, False]
    assert all(m.status == "approved" for d in decisions for m in [d.message])


def test_another_users_approved_email_is_not_sent_by_my_run(db, owner):
    other = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", display_name="Other")
    db.add(other)
    db.commit()
    make_sequence(db, owner)
    result, transport = run(db, other)
    assert transport.sent == []


def test_unsubscribing_blocks_the_address_and_stops_the_sequence(db, owner):
    sequence = make_sequence(db, owner)
    run(db, owner)
    assert apply_unsubscribe(db, sequence.unsubscribe_token) is True
    db.expire_all()
    assert db.get(OutreachSequence, sequence.id).status == "stopped"
    after = messages(db, sequence)
    assert after[1].status == "sent" and after[2].status == "cancelled" and after[3].status == "cancelled"

    # The same address under another lead is now blocked too.
    make_sequence(db, owner, org="Bakery (second listing)")
    result, transport = run(db, owner)
    assert transport.sent == [] and "do-not-contact" in result.held[0]
    assert apply_unsubscribe(db, "no-such-token") is False


# --- The endpoints ----------------------------------------------------------


@pytest.fixture
def client(db, owner, monkeypatch):
    transport = FakeTransport()

    def use_db():
        yield db

    app.dependency_overrides[outreach_sending.sync_db] = use_db
    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[outreach_sending.get_transport] = lambda: transport
    reader = FakeReader()
    app.dependency_overrides[outreach_sending.get_inbox_reader] = lambda: reader
    monkeypatch.setattr(outreach_sending, "imap_host_problem", lambda host, port: None)
    monkeypatch.setattr(outreach_sending, "send_due_only", lambda owner_id: started.append(owner_id))
    # The real job opens its own connection, outside this test's transaction.
    started = []
    monkeypatch.setattr(outreach_sending, "send_due", lambda owner_id: started.append(owner_id))
    monkeypatch.setattr(outreach_sending, "smtp_host_problem", lambda host, port: None if port in (465, 587) else "The port must be 465 or 587.")
    test_client = TestClient(app)
    test_client.transport = transport
    test_client.reader = reader
    test_client.started = started
    yield test_client
    app.dependency_overrides.clear()


def test_approving_marks_every_draft_and_starts_a_send_run(db, owner, client):
    sequence = make_sequence(db, owner, status="ready", message_status="draft")
    assert client.post(f"/outreach/sequences/{sequence.id}/approve").status_code == 204
    db.expire_all()
    assert db.get(OutreachSequence, sequence.id).status == "approved"
    assert {m.status for m in messages(db, sequence).values()} == {"approved"}
    assert client.started == [str(owner.id)]


@pytest.mark.parametrize(
    "kwargs, setup, code, text",
    [
        ({"status": "no_contact"}, None, 409, "ready to review"),
        ({"is_mock": True}, None, 409, "demo data"),
        ({"email": None}, None, 409, "no contact email"),
        ({}, lambda db, owner: db.add(Suppression(owner_id=owner.id, kind="domain", value="bakery.com")), 409, "do-not-contact"),
        ({}, lambda db, owner: setattr(db.get(SenderProfile, owner.id), "company", ""), 400, "sender details"),
    ],
)
def test_approval_is_refused(db, owner, client, kwargs, setup, code, text):
    sequence = make_sequence(db, owner, **({"status": "ready", "message_status": "draft"} | kwargs))
    if setup:
        setup(db, owner)
        db.commit()
    response = client.post(f"/outreach/sequences/{sequence.id}/approve")
    assert response.status_code == code and text in response.json()["detail"]
    assert messages(db, sequence)[1].status == "draft"


def test_a_placeholder_blocks_approval(db, owner, client):
    sequence = make_sequence(db, owner, status="ready", message_status="draft")
    client.patch(f"/outreach/sequences/{sequence.id}/messages/1", json={"body": "Hi [First name], we should talk."})
    response = client.post(f"/outreach/sequences/{sequence.id}/approve")
    assert response.status_code == 400 and "placeholder" in response.json()["detail"]


def test_editing_approved_text_sends_it_back_for_review(db, owner, client):
    sequence = make_sequence(db, owner)
    response = client.patch(
        f"/outreach/sequences/{sequence.id}/messages/1", json={"subject": "A new\nsubject", "body": "  Rewritten by hand.  "}
    )
    assert response.status_code == 204
    db.expire_all()
    assert db.get(OutreachSequence, sequence.id).status == "ready"
    after = messages(db, sequence)
    assert after[1].body == "Rewritten by hand." and after[1].subject == "A new subject"
    assert after[2].subject == "Re: A new subject"
    assert {m.status for m in after.values()} == {"draft"}
    # And so nothing goes out until it is approved again.
    result, transport = run(db, owner)
    assert transport.sent == []


def test_a_sent_email_cannot_be_edited(db, owner, client):
    sequence = make_sequence(db, owner)
    run(db, owner)
    response = client.patch(f"/outreach/sequences/{sequence.id}/messages/1", json={"body": "Changed after the fact."})
    assert response.status_code == 409
    assert messages(db, sequence)[1].body == "Hello from step 1."


def test_withdraw_before_sending_and_stop_after(db, owner, client):
    waiting = make_sequence(db, owner)
    assert client.post(f"/outreach/sequences/{waiting.id}/withdraw").status_code == 204
    db.expire_all()
    assert db.get(OutreachSequence, waiting.id).status == "ready"

    gone = make_sequence(db, owner, email="info@mill.org", org="Mill")
    run(db, owner)
    assert client.post(f"/outreach/sequences/{gone.id}/withdraw").status_code == 409
    assert client.post(f"/outreach/sequences/{gone.id}/reject").status_code == 204
    db.expire_all()
    assert db.get(OutreachSequence, gone.id).status == "stopped"
    after = messages(db, gone)
    assert after[1].status == "sent" and after[2].status == "cancelled"


def test_rejecting_drafts_means_nothing_is_ever_sent(db, owner, client):
    sequence = make_sequence(db, owner, status="ready", message_status="draft")
    assert client.post(f"/outreach/sequences/{sequence.id}/reject").status_code == 204
    db.expire_all()
    assert db.get(OutreachSequence, sequence.id).status == "rejected"
    assert client.post(f"/outreach/sequences/{sequence.id}/approve").status_code == 409
    result, transport = run(db, owner)
    assert transport.sent == []


def test_the_user_settles_an_unclear_send(db, owner, client):
    sent = make_sequence(db, owner)
    not_sent = make_sequence(db, owner, email="info@mill.org", org="Mill")
    run(db, owner, FakeTransport(fail_with=Unclear("The connection broke.")))

    assert client.post(f"/outreach/sequences/{sent.id}/messages/1/resolve", json={"outcome": "sent"}).status_code == 204
    assert client.post(f"/outreach/sequences/{not_sent.id}/messages/1/resolve", json={"outcome": "not_sent"}).status_code == 204
    assert messages(db, sent)[1].status == "sent"
    assert db.get(CrmLeadState, sent.lead_id).status == "contacted"
    assert messages(db, not_sent)[1].status == "approved"

    result, transport = run(db, owner)
    assert [email["To"] for _, email in transport.sent] == ["info@mill.org"]
    # Only an unclear email can be settled.
    assert client.post(f"/outreach/sequences/{sent.id}/messages/1/resolve", json={"outcome": "not_sent"}).status_code == 409


def test_someone_elses_outreach_is_not_found(db, owner, client):
    other = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", display_name="Other")
    db.add(other)
    db.commit()
    sequence = make_sequence(db, owner)
    app.dependency_overrides[get_current_user] = lambda: other
    for path in ("approve", "withdraw", "reject", "send-test"):
        assert client.post(f"/outreach/sequences/{sequence.id}/{path}").status_code == 404
    assert client.patch(f"/outreach/sequences/{sequence.id}/messages/1", json={"body": "x"}).status_code == 404
    assert messages(db, sequence)[1].status == "approved"


def test_opening_the_unsubscribe_link_asks_first_and_the_button_does_it(db, owner, client):
    sequence = make_sequence(db, owner)
    page = client.get(f"/u/{sequence.unsubscribe_token}")
    assert page.status_code == 200 and "<form" in page.text
    db.expire_all()
    assert db.get(OutreachSequence, sequence.id).status == "approved"  # a link scanner changes nothing

    done = client.post(f"/u/{sequence.unsubscribe_token}")
    assert done.status_code == 200 and "unsubscribed" in done.text
    db.expire_all()
    assert db.get(OutreachSequence, sequence.id).status == "stopped"
    assert client.get("/u/not-a-token").status_code == 404
    assert client.post("/u/not-a-token").status_code == 404


def test_opt_outs_cannot_be_removed_but_manual_entries_can(db, owner, client):
    sequence = make_sequence(db, owner)
    client.post(f"/u/{sequence.unsubscribe_token}")
    added = client.post("/outreach/suppressions", json={"value": "Mill.org", "note": "asked by phone"})
    assert added.status_code == 201 and added.json()["kind"] == "domain" and added.json()["value"] == "mill.org"
    assert client.post("/outreach/suppressions", json={"value": "not an address"}).status_code == 400

    entries = {e["value"]: e for e in client.get("/outreach/suppressions").json()}
    assert entries["info@bakery.com"]["reason"] == "unsubscribe"
    assert client.delete(f"/outreach/suppressions/{entries['info@bakery.com']['id']}").status_code == 409
    assert client.delete(f"/outreach/suppressions/{entries['mill.org']['id']}").status_code == 204


def test_connecting_a_mailbox_signs_in_first_and_never_returns_the_password(db, owner, client):
    db.delete(db.get(Mailbox, owner.id))
    db.commit()
    body = {"email": "Sam@Ssaye.example", "smtp_host": "smtp.gmail.com", "smtp_port": 465, "password": "abcd efgh ijkl mnop", "daily_limit": 5}

    client.transport.fail_with = NotSent("The mail server rejected the sign-in.", mailbox_problem=True)
    refused = client.put("/settings/mailbox", json=body)
    assert refused.status_code == 400 and db.get(Mailbox, owner.id) is None

    client.transport.fail_with = None
    saved = client.put("/settings/mailbox", json=body)
    assert saved.status_code == 200 and saved.json()["connected"] is True and saved.json()["email"] == "sam@ssaye.example"
    assert "password" not in saved.text and "abcd" not in saved.text
    assert "abcd" not in db.get(Mailbox, owner.id).password_encrypted
    assert client.transport.verified[-1].password == "abcd efgh ijkl mnop"
    # The inbox is signed in to as well, at the server that goes with Gmail.
    assert saved.json()["imap_host"] == "imap.gmail.com"
    assert client.reader.opened[-1].host == "imap.gmail.com" and client.reader.opened[-1].password == "abcd efgh ijkl mnop"

    # Changing a setting without retyping the password keeps the stored one.
    kept = client.put("/settings/mailbox", json=body | {"password": "", "daily_limit": 8})
    assert kept.status_code == 200 and kept.json()["daily_limit"] == 8
    assert client.transport.verified[-1].password == "abcd efgh ijkl mnop"

    assert client.put("/settings/mailbox", json=body | {"smtp_port": 25}).status_code == 400
    # A mailbox whose replies can't be read is not saved.
    client.reader.fail_with = InboxUnavailable("The mail server rejected the sign-in for reading the inbox.")
    unreadable = client.put("/settings/mailbox", json=body | {"daily_limit": 3})
    assert unreadable.status_code == 400 and "replies can't be read" in unreadable.json()["detail"]
    assert db.get(Mailbox, owner.id).daily_limit == 8
    client.reader.fail_with = None
    # A server we can't work out the inbox address for has to be told.
    assert client.put("/settings/mailbox", json=body | {"smtp_host": "mail.example.com"}).status_code == 400
    custom = client.put("/settings/mailbox", json=body | {"smtp_host": "mail.example.com", "imap_host": "inbox.example.com"})
    assert custom.status_code == 200 and custom.json()["imap_host"] == "inbox.example.com"
    assert client.put("/settings/mailbox", json=body | {"daily_limit": 500}).status_code == 422
    assert client.put("/settings/mailbox", json=body | {"timezone": "Mars/Olympus"}).status_code == 400


def test_test_emails_only_ever_go_to_your_own_mailbox(db, owner, client, monkeypatch):
    monkeypatch.setattr(settings, "outreach_sending_enabled", False)
    sequence = make_sequence(db, owner, status="ready", message_status="draft")
    assert client.post("/settings/mailbox/test").status_code == 204
    assert client.post(f"/outreach/sequences/{sequence.id}/send-test").status_code == 204
    assert [email["To"] for _, email in client.transport.sent] == ["sam@ssaye.example", "sam@ssaye.example"]
    assert client.transport.sent[1][1]["Subject"] == "[Test] Listing your bread"
    assert messages(db, sequence)[1].status == "draft"


def test_pause_switch_and_preview(db, owner, client):
    make_sequence(db, owner)
    assert client.post("/settings/mailbox/pause", json={"paused": True}).json()["paused"] is True
    preview = client.get("/outreach/send-preview").json()
    assert preview["will_send"] == 0 and preview["held"][0]["org_name"] == "Bakery"


def test_the_scheduled_run_needs_its_token(client, monkeypatch):
    monkeypatch.setattr(settings, "outreach_run_token", None)
    assert client.post("/outreach/run-due").status_code == 404
    monkeypatch.setattr(settings, "outreach_run_token", "s3cret")
    assert client.post("/outreach/run-due").status_code == 401
    assert client.post("/outreach/run-due", headers={"X-Run-Token": "wrong"}).status_code == 401
    assert client.post("/outreach/run-due", headers={"X-Run-Token": "s3cret"}).status_code == 202
    assert client.started == [None]
