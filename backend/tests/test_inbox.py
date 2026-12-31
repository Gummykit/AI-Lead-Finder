"""Reading replies: what a message is and what the person actually wrote.
No mail server and no database."""
from email.message import EmailMessage

import pytest

from datetime import datetime, timezone

from app.outreach.inbox import (
    HEADER_FIELDS,
    ImapInbox,
    InboxUnavailable,
    _pair_uids,
    asks_to_stop,
    body_text,
    default_imap_host,
    imap_host_problem,
    parse_bounce,
    parse_header,
    strip_quoted,
)

OUR_FOOTER = (
    "Best,\nSam Lee\nSsaye\n\n--\nSsaye, PO Box 1, Charlotte, NC\n"
    'If you\'d rather not hear from me, reply "no thanks" and I won\'t email again.\n'
    "Or unsubscribe here: https://api.example/u/abc"
)
OUR_EMAIL = f"Hello from step 1.\n\n{OUR_FOOTER}"


def mail(*, sender="Ana <info@bakery.com>", subject="Re: Listing your bread", text="Sounds good.", headers=None, html=None):
    message = EmailMessage()
    message["From"] = sender
    message["To"] = "sam@ssaye.example"
    message["Subject"] = subject
    message["Date"] = "Wed, 30 Dec 2026 16:00:00 +0000"
    message["Message-ID"] = "<reply-1@bakery.com>"
    for name, value in (headers or {}).items():
        message[name] = value
    if html is not None:
        message.set_content(html, subtype="html")
    else:
        message.set_content(text)
    return message.as_bytes()


def test_header_gives_sender_thread_and_a_stable_key():
    header = parse_header("7", mail(headers={"In-Reply-To": "<a@ssaye.example>", "References": "<x@y> <a@ssaye.example>"}))
    assert header.uid == "7" and header.message_key == "reply-1@bakery.com" and header.has_message_id
    assert header.from_email == "info@bakery.com" and header.from_name == "Ana"
    assert header.answers == {"a@ssaye.example", "x@y"}
    assert header.date.isoformat() == "2026-12-30T16:00:00+00:00"
    assert not header.auto_reply and not header.bounce_candidate


def test_a_message_without_an_id_still_gets_the_same_key_every_time():
    raw = mail().replace(b"Message-ID: <reply-1@bakery.com>\n", b"")
    first, second = parse_header("1", raw), parse_header("2", raw)
    assert not first.has_message_id and first.message_key.startswith("sha256:")
    assert first.message_key == second.message_key


@pytest.mark.parametrize(
    "headers, subject",
    [
        ({"Auto-Submitted": "auto-replied"}, "Re: Listing your bread"),
        ({"X-Autoreply": "yes"}, "Re: Listing your bread"),
        ({"Precedence": "auto_reply"}, "Re: Listing your bread"),
        ({}, "Automatic reply: Listing your bread"),
        ({}, "Out of office until Monday"),
    ],
)
def test_automatic_replies_are_recognised(headers, subject):
    assert parse_header("1", mail(headers=headers, subject=subject)).auto_reply


def test_an_ordinary_reply_is_not_automatic():
    assert not parse_header("1", mail(headers={"Auto-Submitted": "no"})).auto_reply


@pytest.mark.parametrize("sender", ["Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "postmaster@bakery.com"])
def test_delivery_notices_are_bounce_candidates(sender):
    assert parse_header("1", mail(sender=sender)).bounce_candidate


def test_html_only_mail_is_read_as_text():
    assert body_text(mail(html="<p>Yes please,<br>call me.</p>")).split() == ["Yes", "please,", "call", "me."]


@pytest.mark.parametrize(
    "reply",
    [
        f"Sounds good, call me Friday.\n\nOn Wed, Dec 30, 2026 at 10:00 AM Sam Lee <sam@ssaye.example> wrote:\n\n> {OUR_EMAIL}",
        "Sounds good, call me Friday.\n\nOn Wed, Dec 30, 2026 at 10:00 AM Sam Lee\n<sam@ssaye.example> wrote:\n> Hello from step 1.",
        f"Sounds good, call me Friday.\n\n-----Original Message-----\nFrom: Sam Lee\n{OUR_EMAIL}",
        f"Sounds good, call me Friday.\n\nFrom: Sam Lee <sam@ssaye.example>\nSent: Wednesday, December 30\nTo: info\n\n{OUR_EMAIL}",
        "Sounds good, call me Friday.\n\n> Hello from step 1.\n> Best,",
        # No quoting marks at all: our own lines are still recognised.
        f"Sounds good, call me Friday.\n\n{OUR_EMAIL}",
    ],
)
def test_only_the_persons_own_words_are_kept(reply):
    assert strip_quoted(reply, OUR_EMAIL) == "Sounds good, call me Friday."


@pytest.mark.parametrize(
    "text",
    [
        "No thanks.",
        "no thank you, we're all set",
        "Please unsubscribe me",
        "Remove me from your list.",
        "take us off your list",
        "Stop emailing this address",
        "Do not contact us again.",
        "Please don't email me",
        "I'd like to opt out",
    ],
)
def test_asking_to_stop_is_caught_in_plain_words(text):
    assert asks_to_stop(text)


@pytest.mark.parametrize("text", ["Sounds good, call me Friday.", "Thanks! Who should I contact about pricing?", "Not right now, try us in spring.", ""])
def test_ordinary_replies_are_not_opt_outs(text):
    assert not asks_to_stop(text)


def test_our_own_quoted_footer_is_never_read_as_their_opt_out():
    reply = f"Interested, send details.\n\nOn Wed, Dec 30, 2026 Sam Lee <sam@ssaye.example> wrote:\n> {OUR_EMAIL}"
    assert "unsubscribe" in reply and "no thanks" in reply
    assert not asks_to_stop(strip_quoted(reply, OUR_EMAIL))
    # Even when the mail program quotes without any marker.
    assert not asks_to_stop(strip_quoted(f"Interested, send details.\n\n{OUR_EMAIL}", OUR_EMAIL))


def delivery_report(*, action="failed", status="5.1.1", recipient="info@bakery.com", original_id="<a@ssaye.example>"):
    report = EmailMessage()
    report["From"] = "Mail Delivery Subsystem <mailer-daemon@googlemail.com>"
    report["To"] = "sam@ssaye.example"
    report["Subject"] = "Delivery Status Notification (Failure)"
    report["Date"] = "Wed, 30 Dec 2026 16:00:00 +0000"
    report["Message-ID"] = "<bounce-1@googlemail.com>"
    boundary = "BOUNDARY"
    body = (
        f"--{boundary}\nContent-Type: text/plain\n\nAddress not found. Your message wasn't delivered.\n"
        f"--{boundary}\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; googlemail.com\n\n"
        f"Final-Recipient: rfc822; {recipient}\nAction: {action}\nStatus: {status}\n\n"
        f"--{boundary}\nContent-Type: message/rfc822\n\nMessage-ID: {original_id}\nSubject: Listing your bread\n\nHello\n"
        f"--{boundary}--\n"
    )
    head = report.as_string().split("\n\n", 1)[0]
    head = "\n".join(line for line in head.splitlines() if not line.lower().startswith(("content-type", "mime-version", "content-transfer")))
    return (
        f"{head}\nMIME-Version: 1.0\nContent-Type: multipart/report; report-type=delivery-status; boundary=\"{boundary}\"\n\n{body}"
    ).encode()


def test_a_delivery_failure_names_the_address_and_our_email():
    raw = delivery_report()
    assert parse_header("1", raw).bounce_candidate
    bounce = parse_bounce(raw)
    assert bounce.permanent and bounce.recipients == {"info@bakery.com"} and bounce.original_ids == {"a@ssaye.example"}


def test_a_still_trying_notice_is_not_a_final_failure():
    assert not parse_bounce(delivery_report(action="delayed", status="4.4.1")).permanent


def test_a_plain_text_failure_notice_is_read_by_its_wording():
    raw = mail(sender="mailer-daemon@bakery.com", subject="Undeliverable", text="550 5.1.1 user unknown: info@bakery.com")
    assert parse_bounce(raw).permanent
    slow = mail(sender="mailer-daemon@bakery.com", subject="Delayed", text="Delivery is delayed, we will retry for 2 days.")
    assert not parse_bounce(slow).permanent


def test_the_inbox_server_is_worked_out_for_known_providers():
    assert default_imap_host("smtp.gmail.com") == "imap.gmail.com"
    assert default_imap_host("smtp.office365.com") == "outlook.office365.com"
    assert default_imap_host("smtp.fastmail.com") == "imap.fastmail.com"
    assert default_imap_host("mail.example.com") is None


def test_only_public_inbox_servers_on_the_secure_port():
    public = lambda host: ["142.250.0.1"]  # noqa: E731
    assert imap_host_problem("imap.gmail.com", 993, public) is None
    assert "993" in imap_host_problem("imap.gmail.com", 143, public)
    assert "not a public address" in imap_host_problem("imap.internal.example", 993, lambda host: ["10.0.0.5"])
    assert imap_host_problem("127.0.0.1", 993, public) is not None


def test_message_numbers_are_read_wherever_the_server_puts_them():
    before = [(b"1 (UID 41 BODY[HEADER.FIELDS (FROM)] {5}", b"From:"), b")"]
    after = [(b"1 (BODY[HEADER.FIELDS (FROM)] {5}", b"From:"), b" UID 42)"]
    assert _pair_uids(before) == [("41", b"From:")]
    assert _pair_uids(after) == [("42", b"From:")]


class StubConnection:
    """Answers the way imaplib does, and records what it was asked."""

    def __init__(self, uids=b"3 8 9", fail=False):
        self.calls = []
        self.uids = uids
        self.fail = fail
        self.logged_out = False

    def uid(self, command, *args):
        self.calls.append((command, *args))
        if self.fail:
            raise OSError("connection reset")
        if command == "SEARCH":
            return "OK", [self.uids]
        if "HEADER.FIELDS" in args[1]:
            return "OK", [(f"{n} (UID {uid} BODY[HEADER.FIELDS (FROM)] {{6}}".encode(), b"From: " + uid.encode()) for n, uid in enumerate(args[0].split(","), 1)] + [b")"]
        return "OK", [(b"1 (UID 8 BODY[]<0> {5}", b"whole"), b")"]

    def logout(self):
        self.logged_out = True


def test_the_inbox_is_only_peeked_at_never_changed():
    connection = StubConnection()
    inbox = ImapInbox(connection)
    headers = inbox.headers_since(datetime(2026, 12, 5, 23, 30, tzinfo=timezone.utc))
    assert headers == [("3", b"From: 3"), ("8", b"From: 8"), ("9", b"From: 9")]
    assert connection.calls[0] == ("SEARCH", None, "SINCE", "05-Dec-2026")
    assert connection.calls[1] == ("FETCH", "3,8,9", f"(UID BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})])")
    assert inbox.full("8") == b"whole"
    # PEEK leaves messages unread; nothing is ever stored, flagged or deleted.
    assert all(call[0] in ("SEARCH", "FETCH") for call in connection.calls)
    assert all("PEEK" in call[2] for call in connection.calls if call[0] == "FETCH")
    inbox.close()
    assert connection.logged_out


def test_an_empty_inbox_and_a_dropped_connection():
    assert ImapInbox(StubConnection(uids=b"")).headers_since(datetime(2026, 12, 5, tzinfo=timezone.utc)) == []
    with pytest.raises(InboxUnavailable):
        ImapInbox(StubConnection(fail=True)).headers_since(datetime(2026, 12, 5, tzinfo=timezone.utc))
    with pytest.raises(InboxUnavailable):
        ImapInbox(StubConnection(fail=True)).full("8")
