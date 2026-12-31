"""Reply checking, follow-ups and the Inbox endpoints, against a real
Postgres inside a transaction that is rolled back. The inbox and the mail
server are fakes; no model is called unless a test passes a fake one."""
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime

import pytest
from sqlalchemy import select

from app.config import settings
from app.llm.client import LLMError
from app.models.crm import CrmLeadState
from app.models.outreach import Mailbox, OutreachReply, OutreachSequence, Suppression
from app.outreach.inbox import InboxUnavailable
from app.outreach.reply_ai import ReplyOut
from app.outreach.sending import NotSent, Unclear
from app.tasks.reply_tasks import check_replies_for_owner
from tests.test_inbox import delivery_report
from tests.test_send_run import (  # noqa: F401 - db, owner and client are fixtures
    WEDNESDAY_10AM_NY,
    FakeReader,
    FakeTransport,
    client,
    db,
    make_sequence,
    messages,
    owner,
    run,
)

DAY = timedelta(days=1)
# Wednesday 30 Dec, then Monday 4 Jan (+5 days) and Friday 8 Jan (+9 days): all inside sending hours.
T0 = WEDNESDAY_10AM_NY
T_SECOND = T0 + 5 * DAY
T_THIRD = T0 + 9 * DAY


@pytest.fixture
def inbox_owner(db, owner):  # noqa: F811
    mailbox = db.get(Mailbox, owner.id)
    mailbox.imap_host = "imap.gmail.com"
    db.commit()
    return owner


def incoming(sent=None, *, sender="Ana <info@bakery.com>", text="Sounds good, call me Friday.", when=T0 + timedelta(hours=2), key="r1", headers=None, subject="Re: Listing your bread"):
    message = EmailMessage()
    message["From"] = sender
    message["To"] = "sam@ssaye.example"
    message["Subject"] = subject
    message["Date"] = format_datetime(when)
    message["Message-ID"] = f"<{key}@bakery.com>"
    if sent is not None:
        message["In-Reply-To"] = sent.smtp_message_id
        message["References"] = sent.smtp_message_id
    for name, value in (headers or {}).items():
        message[name] = value
    message.set_content(text)
    return message.as_bytes()


def check(db, owner, mails=(), now=T0 + timedelta(hours=3), **kwargs):  # noqa: F811
    reader = kwargs.pop("reader", None) or FakeReader(mails)
    return check_replies_for_owner(db, owner.id, reader=reader, now=now, **kwargs), reader


def send_first(db, owner, **kwargs):  # noqa: F811
    sequence = make_sequence(db, owner, **kwargs)
    transport = FakeTransport()
    run(db, owner, transport)
    return sequence, transport, messages(db, sequence)[1]


def replies(db, sequence):  # noqa: F811
    db.expire_all()
    return list(db.execute(select(OutreachReply).where(OutreachReply.sequence_id == sequence.id)).scalars())


def status_of(db, sequence):  # noqa: F811
    db.expire_all()
    return db.get(OutreachSequence, sequence.id).status


def blocked(db, owner):  # noqa: F811
    return {(s.value, s.reason) for s in db.execute(select(Suppression).where(Suppression.owner_id == owner.id)).scalars()}


def send_at(db, owner, transport, now):  # noqa: F811
    """A scheduled run: read the inbox, then send."""
    check(db, owner, now=now)
    return run(db, owner, transport, now=now)[0]


# --- Follow-ups --------------------------------------------------------------


def test_follow_ups_go_out_on_schedule_in_the_same_conversation(db, inbox_owner):  # noqa: F811
    sequence, transport, first = send_first(db, inbox_owner)

    send_at(db, inbox_owner, transport, T0 + 2 * DAY)
    assert len(transport.sent) == 1, "not due before day three"

    send_at(db, inbox_owner, transport, T_SECOND)
    assert len(transport.sent) == 2
    second = transport.sent[1][1]
    assert second["To"] == "info@bakery.com" and second["Subject"] == "Re: Listing your bread"
    assert second["In-Reply-To"] == first.smtp_message_id and second["References"] == first.smtp_message_id
    text = second.get_content()
    assert "Hello from step 2." in text and "PO Box 1, Charlotte, NC" in text and "/u/" in text

    send_at(db, inbox_owner, transport, T_SECOND + timedelta(hours=1))
    assert len(transport.sent) == 2, "the third waits for day eight"

    send_at(db, inbox_owner, transport, T_THIRD)
    third = transport.sent[2][1]
    sent = messages(db, sequence)
    assert third["References"] == f"{first.smtp_message_id} {sent[2].smtp_message_id}"
    assert [sent[i].status for i in (1, 2, 3)] == ["sent", "sent", "sent"]
    assert status_of(db, sequence) == "finished"

    send_at(db, inbox_owner, transport, T_THIRD + 7 * DAY)
    assert len(transport.sent) == 3, "a finished sequence sends nothing more"


def test_a_follow_up_is_not_sent_unless_the_inbox_was_just_read(db, inbox_owner):  # noqa: F811
    sequence, transport, _ = send_first(db, inbox_owner)
    # Due, but the last look at the inbox was days ago.
    result, _ = run(db, inbox_owner, transport, now=T_SECOND)
    assert len(transport.sent) == 1 and any("not been checked recently" in r for r in result.held)

    # The inbox can't be reached: still nothing, and the reason is recorded.
    outcome, _ = check(db, inbox_owner, reader=FakeReader(fail_with=InboxUnavailable("Could not connect to the inbox server.")), now=T_SECOND)
    assert not outcome.ok and "Could not connect" in db.get(Mailbox, inbox_owner.id).reply_check_error
    run(db, inbox_owner, transport, now=T_SECOND)
    assert len(transport.sent) == 1

    send_at(db, inbox_owner, transport, T_SECOND)
    assert len(transport.sent) == 2 and db.get(Mailbox, inbox_owner.id).reply_check_error is None
    assert messages(db, sequence)[2].status == "sent"


def test_follow_ups_count_towards_the_daily_limit_and_go_first(db, inbox_owner):  # noqa: F811
    sequence, transport, _ = send_first(db, inbox_owner)
    db.get(Mailbox, inbox_owner.id).daily_limit = 1
    db.commit()
    waiting = make_sequence(db, inbox_owner, email="hello@farm.org", org="Farm")
    send_at(db, inbox_owner, transport, T_SECOND)
    assert len(transport.sent) == 2
    assert messages(db, sequence)[2].status == "sent" and messages(db, waiting)[1].status == "approved"


def test_an_unclear_send_holds_the_follow_ups_behind_it(db, inbox_owner):  # noqa: F811
    sequence = make_sequence(db, inbox_owner)
    run(db, inbox_owner, FakeTransport(fail_with=Unclear("The connection broke while sending.")))
    transport = FakeTransport()
    result = send_at(db, inbox_owner, transport, T_THIRD)
    assert transport.sent == [] and any("earlier email" in r for r in result.held)
    assert messages(db, sequence)[1].status == "unclear"


# --- Replies -----------------------------------------------------------------


def test_a_reply_stops_the_sequence_and_is_kept_once(db, inbox_owner):  # noqa: F811
    sequence, transport, first = send_first(db, inbox_owner)
    reply = incoming(first, text=f"Sounds good, call me Friday.\n\nOn Wed, Dec 30, 2026 Sam Lee <sam@ssaye.example> wrote:\n> {first.sent_text}")
    unrelated = incoming(None, sender="news@shop.example", text="Big sale", key="promo", subject="Sale!")

    outcome, reader = check(db, inbox_owner, [unrelated, reply])
    assert outcome.ok and outcome.new == 1
    stored = replies(db, sequence)
    assert len(stored) == 1 and stored[0].kind == "human" and stored[0].from_email == "info@bakery.com"
    assert stored[0].body == "Sounds good, call me Friday." and not stored[0].opted_out
    # The unrelated message was never downloaded, let alone stored.
    assert reader.inboxes[0].fetched == ["1"] and reader.inboxes[0].closed

    assert status_of(db, sequence) == "replied"
    after = messages(db, sequence)
    assert after[2].status == "cancelled" and after[3].status == "cancelled"
    assert db.get(CrmLeadState, sequence.lead_id).status == "responded"
    assert blocked(db, inbox_owner) == set()

    assert check(db, inbox_owner, [unrelated, reply])[0].new == 0
    assert len(replies(db, sequence)) == 1

    send_at(db, inbox_owner, transport, T_THIRD)
    assert len(transport.sent) == 1, "nobody who answered is chased"


def test_a_reply_arriving_just_before_a_follow_up_is_due_stops_it_in_the_same_run(db, inbox_owner):  # noqa: F811
    sequence, transport, first = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(first, when=T_SECOND - timedelta(minutes=1))], now=T_SECOND)
    run(db, inbox_owner, transport, now=T_SECOND)
    assert len(transport.sent) == 1 and status_of(db, sequence) == "replied"


def test_a_reply_is_matched_by_address_when_the_mail_program_drops_the_thread(db, inbox_owner):  # noqa: F811
    sequence, _, _ = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(None, subject="your email")])
    assert status_of(db, sequence) == "replied"


def test_mail_from_that_address_before_we_wrote_is_not_a_reply(db, inbox_owner):  # noqa: F811
    sequence, _, _ = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(None, when=T0 - 20 * timedelta(hours=1))])
    assert replies(db, sequence) == [] and status_of(db, sequence) == "approved"


def test_my_own_test_emails_are_ignored(db, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(first, sender="Sam <sam@ssaye.example>")])
    assert replies(db, sequence) == []


def test_no_thanks_puts_them_on_the_do_not_contact_list_for_good(db, inbox_owner):  # noqa: F811
    sequence, transport, first = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(first, text="No thanks, please remove us.")])
    assert status_of(db, sequence) == "stopped"
    assert ("info@bakery.com", "unsubscribe") in blocked(db, inbox_owner)
    assert replies(db, sequence)[0].opted_out
    assert db.get(CrmLeadState, sequence.lead_id).status == "contacted"
    send_at(db, inbox_owner, transport, T_THIRD)
    assert len(transport.sent) == 1


def test_an_opt_out_from_a_colleagues_address_blocks_both(db, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(first, sender="owner@bakery.com", text="Unsubscribe.")])
    assert {("info@bakery.com", "unsubscribe"), ("owner@bakery.com", "unsubscribe")} <= blocked(db, inbox_owner)


def test_quoting_our_footer_is_not_an_opt_out(db, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    assert "unsubscribe" in first.sent_text and "no thanks" in first.sent_text
    check(db, inbox_owner, [incoming(first, text=f"Yes, interested.\n\n{first.sent_text}")])
    assert status_of(db, sequence) == "replied" and blocked(db, inbox_owner) == set()
    # A reply with nothing but the quote is still a reply, not an opt-out.
    other, _, sent = send_first(db, inbox_owner, email="hello@farm.org", org="Farm")
    check(db, inbox_owner, [incoming(sent, sender="hello@farm.org", key="r2", text=f"> {sent.sent_text}")])
    assert status_of(db, other) == "replied" and blocked(db, inbox_owner) == set()


def test_an_out_of_office_only_delays_the_next_follow_up(db, inbox_owner):  # noqa: F811
    sequence, transport, first = send_first(db, inbox_owner)
    away = incoming(first, text="I am away until January.", headers={"Auto-Submitted": "auto-replied"}, subject="Automatic reply")
    check(db, inbox_owner, [away], now=T0 + 2 * DAY)
    assert status_of(db, sequence) == "approved"
    stored = replies(db, sequence)[0]
    assert stored.kind == "auto_reply" and stored.handled_at is not None
    assert db.get(CrmLeadState, sequence.lead_id).status == "contacted"

    send_at(db, inbox_owner, transport, T_SECOND)  # day 5: would be due, but held until day 6
    assert len(transport.sent) == 1
    send_at(db, inbox_owner, transport, T0 + 7 * DAY)
    assert len(transport.sent) == 2


def test_a_bounce_stops_the_sequence_and_blocks_the_address(db, inbox_owner):  # noqa: F811
    sequence, transport, first = send_first(db, inbox_owner)
    check(db, inbox_owner, [delivery_report(original_id=first.smtp_message_id)])
    assert status_of(db, sequence) == "stopped"
    assert ("info@bakery.com", "bounce") in blocked(db, inbox_owner)
    after = messages(db, sequence)
    assert after[1].status == "failed" and "bounced" in after[1].send_error and after[2].status == "cancelled"
    assert replies(db, sequence)[0].kind == "bounce"
    send_at(db, inbox_owner, transport, T_THIRD)
    assert len(transport.sent) == 1


def test_a_delay_notice_and_someone_elses_bounce_change_nothing(db, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    delayed = delivery_report(action="delayed", status="4.4.1", original_id=first.smtp_message_id)
    foreign = delivery_report(recipient="someone@else.example", original_id="<other@elsewhere.example>")
    outcome, _ = check(db, inbox_owner, [delayed, foreign])
    assert outcome.new == 0 and status_of(db, sequence) == "approved" and blocked(db, inbox_owner) == set()


def test_another_users_mailbox_never_affects_my_sequences(db, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    from app.models.user import User

    stranger = User(email="stranger@example.com", password_hash="x", display_name="Stranger")
    db.add(stranger)
    db.commit()
    outcome, _ = check(db, stranger, [incoming(first)])
    assert not outcome.ok and status_of(db, sequence) == "approved"


def test_nothing_sent_means_the_inbox_is_not_even_opened(db, inbox_owner):  # noqa: F811
    make_sequence(db, inbox_owner, status="ready", message_status="draft")
    outcome, reader = check(db, inbox_owner, [incoming(None)])
    assert outcome.ok and reader.opened == []


# --- Sorting replies with the model (off by default) --------------------------


class FakeModel:
    def __init__(self, answer=None, fail=False):
        self.prompts = []
        self.answer = answer or ReplyOut(category="interested", summary="Wants a call on Friday.", answer="Friday works. I'll call at 10.\n\nSam")
        self.fail = fail

    def complete_json(self, *, system, user, schema):
        self.prompts.append(user)
        if self.fail:
            raise LLMError("The model is overloaded right now. Try again later.")
        return self.answer


def test_replies_are_not_sent_to_the_model_unless_switched_on(db, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    model = FakeModel()
    check(db, inbox_owner, [incoming(first)], llm=model)
    stored = replies(db, sequence)[0]
    assert model.prompts == [] and stored.category is None and stored.answer_body == ""


def test_the_model_sorts_a_reply_and_drafts_an_answer_when_switched_on(db, inbox_owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "reply_ai_enabled", True)
    sequence, transport, first = send_first(db, inbox_owner)
    model = FakeModel()
    check(db, inbox_owner, [incoming(first)], llm=model)
    stored = replies(db, sequence)[0]
    assert stored.category == "interested" and stored.summary == "Wants a call on Friday."
    assert stored.answer_body.startswith("Friday works") and stored.answer_suggested and stored.answer_status == "draft"
    assert "Sounds good, call me Friday." in model.prompts[0] and "A marketplace." in model.prompts[0]
    assert len(transport.sent) == 1, "a suggestion is never sent on its own"


def test_a_model_failure_leaves_the_reply_unsorted_but_still_stops_the_sequence(db, inbox_owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "reply_ai_enabled", True)
    sequence, _, first = send_first(db, inbox_owner)
    outcome, _ = check(db, inbox_owner, [incoming(first)], llm=FakeModel(fail=True))
    assert outcome.ok and status_of(db, sequence) == "replied"
    stored = replies(db, sequence)[0]
    assert stored.category is None and stored.answer_body == ""


def test_the_model_can_add_an_opt_out_but_never_remove_one(db, inbox_owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "reply_ai_enabled", True)
    sequence, _, first = send_first(db, inbox_owner)
    polite_no = ReplyOut(category="unsubscribe", summary="Asks to be left alone.", answer="Understood.\n\nSam")
    check(db, inbox_owner, [incoming(first, text="We would prefer not to receive these.")], llm=FakeModel(polite_no))
    assert status_of(db, sequence) == "stopped" and ("info@bakery.com", "unsubscribe") in blocked(db, inbox_owner)

    # Code already saw "no thanks": the model is not even asked.
    other, _, sent = send_first(db, inbox_owner, email="hello@farm.org", org="Farm")
    keen = FakeModel()
    check(db, inbox_owner, [incoming(sent, sender="hello@farm.org", key="r2", text="No thanks.")], llm=keen)
    assert keen.prompts == [] and ("hello@farm.org", "unsubscribe") in blocked(db, inbox_owner)


# --- The Inbox endpoints -----------------------------------------------------


@pytest.fixture
def one_reply(db, inbox_owner, client):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    check(db, inbox_owner, [incoming(first)])
    return replies(db, sequence)[0]


def test_the_inbox_lists_replies_with_who_and_what(db, client, one_reply):  # noqa: F811
    listed = client.get("/outreach/replies").json()
    assert len(listed) == 1
    item = listed[0]
    assert item["org_name"] == "Bakery" and item["from_email"] == "info@bakery.com" and item["kind"] == "human"
    assert item["body"] == "Sounds good, call me Friday." and item["handled"] is False
    assert item["answer_status"] == "draft" and item["answer_blocked"] is None


def test_an_answer_goes_to_the_person_who_wrote_in_their_thread_exactly_once(db, client, one_reply):  # noqa: F811
    url = f"/outreach/replies/{one_reply.id}"
    assert client.post(f"{url}/send").status_code == 400, "nothing written yet"
    assert client.patch(url, json={"body": "Hi [name], Friday works."}).status_code == 200
    assert "placeholder" in client.post(f"{url}/send").json()["detail"]

    client.patch(url, json={"body": "Friday works. I'll call at 10.\n\nSam"})
    sent = client.post(f"{url}/send")
    assert sent.status_code == 200 and sent.json()["answer_status"] == "sent" and sent.json()["handled"] is True
    assert len(client.transport.sent) == 1
    email = client.transport.sent[0][1]
    assert email["To"] == "info@bakery.com" and email["Subject"] == "Re: Listing your bread"
    assert email["In-Reply-To"] == "<r1@bakery.com>" and email["From"] == "Sam Lee <sam@ssaye.example>"
    assert email.get_content().strip() == "Friday works. I'll call at 10.\n\nSam"

    assert client.post(f"{url}/send").status_code == 409
    assert client.patch(url, json={"body": "Changed my mind"}).status_code == 409
    assert len(client.transport.sent) == 1


def test_no_answer_while_sending_is_off_paused_or_the_person_opted_out(db, client, one_reply, inbox_owner, monkeypatch):  # noqa: F811
    url = f"/outreach/replies/{one_reply.id}"
    client.patch(url, json={"body": "Friday works."})

    monkeypatch.setattr(settings, "outreach_sending_enabled", False)
    assert "switched off" in client.post(f"{url}/send").json()["detail"]
    assert "switched off" in client.get("/outreach/replies").json()[0]["answer_blocked"]
    monkeypatch.setattr(settings, "outreach_sending_enabled", True)

    client.post("/settings/mailbox/pause", json={"paused": True})
    assert "paused" in client.post(f"{url}/send").json()["detail"]
    client.post("/settings/mailbox/pause", json={"paused": False})

    db.add(Suppression(owner_id=inbox_owner.id, kind="domain", value="bakery.com", reason="manual"))
    db.commit()
    assert "do-not-contact" in client.post(f"{url}/send").json()["detail"]
    assert client.transport.sent == []


def test_a_failed_answer_keeps_its_text_and_an_unclear_one_waits_for_me(db, client, one_reply):  # noqa: F811
    url = f"/outreach/replies/{one_reply.id}"
    client.patch(url, json={"body": "Friday works."})

    client.transport.fail_with = NotSent("The mail server rejected the sign-in.", mailbox_problem=True)
    assert client.post(f"{url}/send").status_code == 502
    failed = client.get("/outreach/replies").json()[0]
    assert failed["answer_status"] == "failed" and failed["answer_body"] == "Friday works."

    client.transport.fail_with = Unclear("The connection broke while sending.")
    unclear = client.post(f"{url}/send").json()
    assert unclear["answer_status"] == "unclear" and "may or may not" in unclear["answer_error"]
    client.transport.fail_with = None
    assert client.post(f"{url}/send").status_code == 409, "never retried on its own"

    back = client.post(f"{url}/resolve", json={"outcome": "not_sent"}).json()
    assert back["answer_status"] == "draft"
    assert client.post(f"{url}/send").json()["answer_status"] == "sent"
    assert client.post(f"{url}/resolve", json={"outcome": "sent"}).status_code == 409


def test_marking_done_and_not_done(db, client, one_reply):  # noqa: F811
    url = f"/outreach/replies/{one_reply.id}/handled"
    assert client.post(url, json={"handled": True}).json()["handled"] is True
    assert client.post(url, json={"handled": False}).json()["handled"] is False
    assert client.transport.sent == []


def test_someone_elses_reply_is_not_found(db, client, one_reply):  # noqa: F811
    from app.models.user import User

    other = User(email="other@example.com", password_hash="x", display_name="Other")
    db.add(other)
    db.flush()
    one_reply.owner_id = other.id
    db.commit()
    url = f"/outreach/replies/{one_reply.id}"
    assert client.patch(url, json={"body": "x"}).status_code == 404
    assert client.post(f"{url}/send").status_code == 404
    assert client.get("/outreach/replies").json() == []


def test_checking_now_reads_the_inbox_and_reports_what_it_found(db, client, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    client.reader.mails = [incoming(first)]
    found = client.post("/outreach/check-replies").json()
    assert found["ok"] is True and found["new"] == 1 and found["checked_at"]
    client.reader.fail_with = InboxUnavailable("Could not connect to the inbox server.")
    failed = client.post("/outreach/check-replies").json()
    assert failed["ok"] is False and "Could not connect" in failed["error"]


def test_suggestions_on_demand_are_refused_while_switched_off(db, client, one_reply):  # noqa: F811
    assert client.post(f"/outreach/replies/{one_reply.id}/suggest").status_code == 409


def test_send_now_reads_the_inbox_first(db, client, inbox_owner):  # noqa: F811
    sequence, _, first = send_first(db, inbox_owner)
    client.reader.mails = [incoming(first)]
    plan = client.post("/outreach/send-due").json()
    assert plan["will_send"] == 0 and status_of(db, sequence) == "replied"
