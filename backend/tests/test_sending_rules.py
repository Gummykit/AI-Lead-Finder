"""The send rules, with no database or network."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.outreach import sending
from app.outreach.pipeline import DraftMessage, SenderFacts, blocking_problems, render_footer
from app.outreach.sending import (
    SecretKeyMissing,
    SendContext,
    build_email,
    decrypt_password,
    encrypt_password,
    in_send_window,
    is_suppressed,
    normalize_suppression,
    send_block_reason,
    follow_up_due_at,
    replies_fresh,
    smtp_host_problem,
    start_of_local_day,
)

OK = SendContext(
    sending_enabled=True,
    mailbox_connected=True,
    mailbox_paused=False,
    in_window=True,
    sent_today=0,
    daily_limit=10,
    sequence_status="approved",
    message_status="approved",
    step=1,
    lead_is_mock=False,
    profile_complete=True,
    to_email="info@bakery.com",
    suppressed=False,
)


def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_everything_in_order_may_send():
    assert send_block_reason(OK) is None


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"lead_is_mock": True}, "demo data"),
        ({"sequence_status": "ready"}, "not been approved"),
        ({"message_status": "draft"}, "not been approved"),
        ({"message_status": "sent"}, "not been approved"),
        ({"step": 2, "previous_step_sent": False}, "earlier email"),
        ({"step": 2, "due": False}, "not due yet"),
        ({"step": 2, "reply_checking": False}, "reply checking"),
        ({"step": 3, "replies_checked": False}, "not been checked recently"),
        ({"to_email": None}, "No contact email"),
        ({"suppressed": True}, "do-not-contact"),
        ({"profile_complete": False}, "sender details"),
        ({"sending_enabled": False}, "switched off"),
        ({"mailbox_connected": False}, "No mailbox"),
        ({"mailbox_paused": True}, "paused"),
        ({"sent_today": 10}, "limit of 10"),
        ({"in_window": False}, "Outside sending hours"),
    ],
)
def test_each_rule_blocks_on_its_own(change, expected):
    assert expected in send_block_reason(replace(OK, **change))


def test_a_due_follow_up_may_send_once_replies_were_checked():
    assert send_block_reason(replace(OK, step=2)) is None
    assert send_block_reason(replace(OK, step=3)) is None


def test_the_first_email_does_not_depend_on_reply_checking():
    assert send_block_reason(replace(OK, reply_checking=False, replies_checked=False, due=False, previous_step_sent=False)) is None


def test_follow_ups_come_due_three_and_eight_days_after_the_first_email():
    first = utc(2026, 12, 1, 15, 0)
    assert follow_up_due_at(1, first, first) is None
    assert follow_up_due_at(2, None, None) is None
    assert follow_up_due_at(2, first, first) == utc(2026, 12, 4, 15, 0)
    assert follow_up_due_at(3, first, utc(2026, 12, 4, 15, 0)) == utc(2026, 12, 9, 15, 0)
    # A late second email pushes the third, so they are never back to back.
    assert follow_up_due_at(3, first, utc(2026, 12, 8, 15, 0)) == utc(2026, 12, 10, 15, 0)
    # An out-of-office reply holds the next one.
    assert follow_up_due_at(2, first, first, hold_until=utc(2026, 12, 20, 9, 0)) == utc(2026, 12, 20, 9, 0)


def test_a_reply_check_counts_for_half_an_hour_and_only_if_it_worked():
    now = utc(2026, 12, 30, 15, 0)
    assert replies_fresh(now - timedelta(minutes=10), None, now)
    assert not replies_fresh(now - timedelta(minutes=45), None, now)
    assert not replies_fresh(now - timedelta(minutes=10), "could not connect", now)
    assert not replies_fresh(None, None, now)


def test_a_follow_up_is_threaded_onto_the_earlier_emails():
    email = build_email(
        from_name="Sam", from_email="sam@ssaye.example", to_email="info@bakery.com", subject="Re: Hello", text="Hi",
        thread=["<a@ssaye.example>", None, "<b@ssaye.example>"],
    )
    assert email["In-Reply-To"] == "<b@ssaye.example>"
    assert email["References"] == "<a@ssaye.example> <b@ssaye.example>"


def test_mock_and_suppression_win_over_everything_else():
    # Even with sending off, the answer for these is "never", not "not yet".
    assert "demo data" in send_block_reason(replace(OK, lead_is_mock=True, sending_enabled=False))
    assert "do-not-contact" in send_block_reason(replace(OK, suppressed=True, sending_enabled=False))


def test_suppression_matches_address_or_whole_domain_case_insensitively():
    blocked = {("email", "owner@bakery.com"), ("domain", "mill.org")}
    assert is_suppressed("Owner@Bakery.com ", blocked)
    assert is_suppressed("anyone@mill.org", blocked)
    assert not is_suppressed("info@bakery.com", blocked)
    assert not is_suppressed("info@notmill.org", blocked)


def test_normalize_suppression_accepts_addresses_and_domains_only():
    assert normalize_suppression(" Owner@Bakery.com ") == ("email", "owner@bakery.com")
    assert normalize_suppression("@Bakery.com") == ("domain", "bakery.com")
    assert normalize_suppression("bakery.com") == ("domain", "bakery.com")
    assert normalize_suppression("not an address") is None
    assert normalize_suppression("a@b") is None


def test_send_window_is_weekday_business_hours_in_the_mailbox_time_zone():
    tz = "America/New_York"  # UTC-5 in December
    assert in_send_window(utc(2026, 12, 30, 15, 0), tz)  # Wed 10:00
    assert in_send_window(utc(2026, 12, 30, 14, 0), tz)  # Wed 09:00 sharp
    assert not in_send_window(utc(2026, 12, 30, 13, 59), tz)  # Wed 08:59
    assert not in_send_window(utc(2026, 12, 30, 22, 0), tz)  # Wed 17:00 sharp
    assert not in_send_window(utc(2026, 12, 26, 15, 0), tz)  # Saturday
    # Friday evening in New York is already Saturday in UTC.
    assert not in_send_window(utc(2027, 1, 2, 1, 0), tz)
    # An unknown zone falls back to the default instead of crashing.
    assert in_send_window(utc(2026, 12, 30, 15, 0), "Not/AZone")


def test_the_day_starts_at_local_midnight():
    assert start_of_local_day(utc(2026, 12, 30, 3, 0), "America/New_York") == utc(2026, 12, 29, 5, 0)


def test_only_public_mail_servers_on_submission_ports():
    public = lambda host: ["142.250.0.108"]  # noqa: E731
    assert smtp_host_problem("smtp.gmail.com", 465, public) is None
    assert smtp_host_problem("smtp.gmail.com", 587, public) is None
    assert "port" in smtp_host_problem("smtp.gmail.com", 25, public)
    assert "public" in smtp_host_problem("mail.internal.example", 465, lambda host: ["10.0.0.5"])
    assert "public" in smtp_host_problem("evil.example", 465, lambda host: ["142.250.0.108", "127.0.0.1"])
    assert smtp_host_problem("localhost", 465, public) is not None
    assert smtp_host_problem("169.254.169.254", 465, public) is not None  # not a name

    def missing(host):
        raise OSError("no such host")

    assert "could not be found" in smtp_host_problem("smtp.nowhere.example", 465, missing)


def test_passwords_round_trip_and_are_not_stored_in_the_clear(monkeypatch):
    monkeypatch.setattr(settings, "mailbox_secret_key", "test-secret")
    stored = encrypt_password("abcd efgh ijkl mnop")
    assert "abcd" not in stored
    assert decrypt_password(stored) == "abcd efgh ijkl mnop"
    # A different server secret can't read it; that shows as "not connected".
    monkeypatch.setattr(settings, "mailbox_secret_key", "another-secret")
    assert decrypt_password(stored) is None


def test_no_encryption_with_the_development_default_secret(monkeypatch):
    monkeypatch.setattr(settings, "mailbox_secret_key", None)
    monkeypatch.setattr(settings, "jwt_secret", "dev-secret-change-me")
    with pytest.raises(SecretKeyMissing):
        encrypt_password("x")


def test_email_carries_unsubscribe_headers_and_a_single_line_subject():
    email = build_email(
        from_name="Sam Lee",
        from_email="sam@ssaye.club",
        to_email="info@bakery.com",
        subject="Listing your\r\nBcc: someone@else.com",
        text="Hello",
        unsubscribe="https://api.example/u/tok",
    )
    assert email["To"] == "info@bakery.com"
    assert email["From"] == "Sam Lee <sam@ssaye.club>"
    assert "\n" not in email["Subject"] and "\r" not in email["Subject"]
    assert email["Bcc"] is None
    assert email["List-Unsubscribe"] == "<https://api.example/u/tok>"
    assert email["Message-ID"].endswith("@ssaye.club>")
    assert email.get_content().strip() == "Hello"


def test_unsubscribe_link_needs_a_public_address(monkeypatch):
    monkeypatch.setattr(settings, "public_api_url", None)
    monkeypatch.setattr(settings, "render_external_url", None)
    assert sending.unsubscribe_url("tok") is None
    monkeypatch.setattr(settings, "public_api_url", "https://api.example/")
    assert sending.unsubscribe_url("tok") == "https://api.example/u/tok"
    assert sending.unsubscribe_url(None) is None


def test_footer_always_has_address_and_opt_out_and_the_link_when_there_is_one():
    sender = SenderFacts("Sam Lee", "Ssaye", "x", "y", "PO Box 1, Charlotte, NC")
    plain = render_footer(sender)
    assert "PO Box 1, Charlotte, NC" in plain and "no thanks" in plain and "unsubscribe here" not in plain
    assert render_footer(sender, "https://api.example/u/tok").endswith("Or unsubscribe here: https://api.example/u/tok")


def test_unfinished_text_blocks_approval():
    assert blocking_problems([DraftMessage(1, "Hello", "A complete email.")]) == []
    assert "placeholder" in blocking_problems([DraftMessage(1, "Hello", "Hi [Your name], ...")])[0].problem
    assert "empty" in blocking_problems([DraftMessage(1, "  ", "Body")])[0].problem
    assert "empty" in blocking_problems([DraftMessage(2, "Re: Hello", "  ")])[0].problem
