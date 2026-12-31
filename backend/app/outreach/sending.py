"""Rules and plumbing for sending an approved email. No database here: the
job in app/tasks/send_tasks.py loads the records and asks this module what
is allowed.

Every rule in `send_block_reason` runs immediately before each send, in
code, so nothing a model wrote can get around it.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import re
import smtplib
import socket
import ssl
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Callable, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

DEFAULT_TIMEZONE = "America/New_York"
SEND_WINDOW_START = time(9, 0)
SEND_WINDOW_END = time(17, 0)
MAX_DAILY_LIMIT = 50
ALLOWED_SMTP_PORTS = (465, 587)
SMTP_TIMEOUT_SECONDS = 20
# A message locked for sending longer than this was interrupted mid-send.
SENDING_STALE_AFTER = timedelta(minutes=10)
# Follow-ups, counted from the day the first email went out.
FOLLOW_UP_AFTER = {2: timedelta(days=3), 3: timedelta(days=8)}
# Never two emails of one sequence closer together than this.
MIN_GAP_BETWEEN_EMAILS = timedelta(days=2)
# A follow-up is only sent when the inbox was read this recently, so a
# reply that has already arrived is never missed.
REPLY_CHECK_FRESH_FOR = timedelta(minutes=30)

EMAIL_RE = re.compile(r"^[^@\s<>\"',;]+@[a-z0-9-]+(\.[a-z0-9-]+)+$", re.I)
# A host name, not a bare IP address: the last label must be letters.
DOMAIN_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$", re.I)


# --- Stored mailbox passwords -----------------------------------------------


class SecretKeyMissing(Exception):
    pass


def _fernet() -> Fernet:
    secret = settings.mailbox_secret_key or settings.jwt_secret
    if not secret or secret == "dev-secret-change-me":
        raise SecretKeyMissing(
            "The server has no secret to encrypt mailbox passwords with. Set MAILBOX_SECRET_KEY (or a real JWT_SECRET)."
        )
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def encrypt_password(password: str) -> str:
    return _fernet().encrypt(password.encode()).decode()


def decrypt_password(token: str) -> str | None:
    """None when the stored value can't be read, e.g. the server secret changed."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, SecretKeyMissing):
        return None


# --- Do-not-contact list ----------------------------------------------------


def normalize_suppression(raw: str) -> tuple[str, str] | None:
    """('email', address) or ('domain', domain), lower-cased; None if `raw` is neither."""
    value = raw.strip().lower()
    if value.startswith("@"):
        value = value[1:]
    if EMAIL_RE.match(value):
        return "email", value
    if DOMAIN_RE.match(value):
        return "domain", value
    return None


def is_suppressed(email: str, suppressions: set[tuple[str, str]]) -> bool:
    address = email.strip().lower()
    domain = address.rsplit("@", 1)[-1]
    return ("email", address) in suppressions or ("domain", domain) in suppressions


# --- Timing -----------------------------------------------------------------


def zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def in_send_window(now: datetime, tz_name: str | None) -> bool:
    """Weekdays, 9:00 to 17:00 in the mailbox's time zone."""
    local = now.astimezone(zone(tz_name))
    return local.weekday() < 5 and SEND_WINDOW_START <= local.time() < SEND_WINDOW_END


def start_of_local_day(now: datetime, tz_name: str | None) -> datetime:
    local = now.astimezone(zone(tz_name))
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def follow_up_due_at(
    step: int, first_sent_at: datetime | None, previous_sent_at: datetime | None, hold_until: datetime | None = None
) -> datetime | None:
    """When a follow-up may go out; None while the emails before it haven't."""
    if step <= 1 or first_sent_at is None or previous_sent_at is None:
        return None
    due = max(first_sent_at + FOLLOW_UP_AFTER.get(step, FOLLOW_UP_AFTER[3]), previous_sent_at + MIN_GAP_BETWEEN_EMAILS)
    return max(due, hold_until) if hold_until else due


def replies_fresh(checked_at: datetime | None, error: str | None, now: datetime) -> bool:
    return checked_at is not None and not error and now - checked_at <= REPLY_CHECK_FRESH_FOR


# --- The rules --------------------------------------------------------------


@dataclass
class SendContext:
    """Everything the rules need to know about one message, loaded fresh."""

    sending_enabled: bool
    mailbox_connected: bool
    mailbox_paused: bool
    in_window: bool
    sent_today: int
    daily_limit: int
    sequence_status: str
    message_status: str
    step: int
    lead_is_mock: bool
    profile_complete: bool
    to_email: str | None
    suppressed: bool
    # Follow-ups only (step 2 and 3).
    previous_step_sent: bool = True
    due: bool = True
    reply_checking: bool = True
    replies_checked: bool = True


def send_block_reason(ctx: SendContext) -> str | None:
    """Why this message must not be sent right now, or None if it may be.
    The order runs from "never" to "not yet"."""
    if ctx.lead_is_mock:
        return "This is demo data, not a real organization."
    if ctx.sequence_status != "approved" or ctx.message_status != "approved":
        return "This email has not been approved."
    if not ctx.to_email:
        return "No contact email."
    if ctx.suppressed:
        return "This address is on your do-not-contact list."
    if not ctx.profile_complete:
        return "Your sender details are incomplete."
    if ctx.step > 1:
        if not ctx.previous_step_sent:
            return "Waiting for the earlier email to go out."
        if not ctx.due:
            return "This follow-up is not due yet."
    if not ctx.sending_enabled:
        return "Sending is switched off on the server."
    if not ctx.mailbox_connected:
        return "No mailbox is connected."
    if ctx.mailbox_paused:
        return "Sending is paused."
    if ctx.sent_today >= ctx.daily_limit:
        return f"Today's limit of {ctx.daily_limit} emails is reached."
    if not ctx.in_window:
        return "Outside sending hours (weekdays, 9am to 5pm)."
    if ctx.step > 1:
        # A follow-up to someone who has already answered is the one thing
        # this must never send, so it needs a recent look at the inbox.
        if not ctx.reply_checking:
            return "Follow-ups need reply checking. Add the inbox details to your mailbox in Settings."
        if not ctx.replies_checked:
            return "Replies have not been checked recently, so this follow-up waits for the next check."
    return None


# --- Building and sending ---------------------------------------------------


def unsubscribe_url(token: str | None) -> str | None:
    if not token or not settings.public_url:
        return None
    return f"{settings.public_url}/u/{token}"


def build_email(
    *,
    from_name: str,
    from_email: str,
    to_email: str,
    subject: str,
    text: str,
    unsubscribe: str | None = None,
    thread: list[str] | None = None,
) -> EmailMessage:
    """`thread` is the Message-IDs of the emails this one answers, oldest
    first; it puts the email in the same conversation in the recipient's inbox."""
    message = EmailMessage()
    message["From"] = formataddr((from_name, from_email))
    message["To"] = to_email
    message["Subject"] = " ".join(subject.split())  # no line breaks in a header
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain=from_email.rsplit("@", 1)[-1])
    if thread := [i for i in (thread or []) if i]:
        message["In-Reply-To"] = thread[-1]
        message["References"] = " ".join(thread)
    if unsubscribe:
        message["List-Unsubscribe"] = f"<{unsubscribe}>"
        message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    message.set_content(text)
    return message


class TokenUnavailable(Exception):
    """A sign-in token could not be obtained (see app/outreach/microsoft.py)."""


@dataclass
class SmtpAccount:
    host: str
    port: int
    username: str
    password: str
    # Set for a mailbox that signs in with a token instead of a password.
    token_source: Callable[[], str] | None = None
    # Outlook's servers replace our Message-ID with their own and report it
    # in their final answer; follow-ups must reference that one.
    server_assigns_id: bool = False


def xoauth2(username: str, token: str) -> str:
    return f"user={username}\x01auth=Bearer {token}\x01\x01"


class NotSent(Exception):
    """The email definitely did not go out."""

    def __init__(self, message: str, *, mailbox_problem: bool = False, address_rejected: bool = False):
        super().__init__(message)
        self.mailbox_problem = mailbox_problem
        self.address_rejected = address_rejected


class Unclear(Exception):
    """The connection broke at a point where the email may or may not have gone out."""


class Transport(Protocol):
    def verify(self, account: SmtpAccount) -> None: ...

    def send(self, account: SmtpAccount, message: EmailMessage) -> str | None:
        """Returns the Message-ID the server gave the email, if it replaced ours."""
        ...


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def smtp_host_problem(host: str, port: int, resolve: Callable[[str], list[str]] = _resolve) -> str | None:
    """The server connects to whatever host a user types, so only public
    mail servers on the standard submission ports are allowed."""
    if port not in ALLOWED_SMTP_PORTS:
        return "The port must be 465 or 587."
    return public_host_problem(host, "smtp.gmail.com", resolve)


def public_host_problem(host: str, example: str, resolve: Callable[[str], list[str]] = _resolve) -> str | None:
    if not DOMAIN_RE.match(host):
        return f"Enter the mail server's name, such as {example}."
    try:
        addresses = resolve(host)
    except (OSError, UnicodeError):
        return "That mail server could not be found."
    if not addresses:
        return "That mail server could not be found."
    for address in addresses:
        try:
            if not ipaddress.ip_address(address.split("%", 1)[0]).is_global:
                return "That mail server is not a public address."
        except ValueError:
            return "That mail server could not be found."
    return None


class SmtpTransport:
    def _connect(self, account: SmtpAccount) -> smtplib.SMTP:
        context = ssl.create_default_context()
        try:
            if account.port == 465:
                server: smtplib.SMTP = smtplib.SMTP_SSL(account.host, account.port, timeout=SMTP_TIMEOUT_SECONDS, context=context)
            else:
                server = smtplib.SMTP(account.host, account.port, timeout=SMTP_TIMEOUT_SECONDS)
                server.starttls(context=context)
            if account.token_source is not None:
                self._token_login(server, account)
            else:
                server.login(account.username, account.password)
        except TokenUnavailable as exc:
            raise NotSent(f"{exc} Connect the mailbox again in Settings.", mailbox_problem=True) from exc
        except smtplib.SMTPAuthenticationError as exc:
            if account.token_source is not None:
                raise NotSent(
                    "The mail server rejected the sign-in. Connect the mailbox again in Settings.", mailbox_problem=True
                ) from exc
            raise NotSent(
                "The mail server rejected the sign-in. Check the address and app password.", mailbox_problem=True
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            # Some hosts block outbound mail ports outright (Render's free
            # plan does), which shows up here as a timeout.
            raise NotSent(
                f"Could not connect to the mail server ({type(exc).__name__}). "
                "If the details are right, the server this app runs on may be blocking outbound email ports.",
                mailbox_problem=True,
            ) from exc
        return server

    @staticmethod
    def _token_login(server: smtplib.SMTP, account: SmtpAccount) -> None:
        token = account.token_source()
        server.ehlo_or_helo_if_needed()
        encoded = base64.b64encode(xoauth2(account.username, token).encode()).decode()
        code, response = server.docmd("AUTH", f"XOAUTH2 {encoded}")
        if code == 334:
            # The server is explaining a refusal; an empty line ends the exchange.
            code, response = server.docmd("")
        if code != 235:
            raise smtplib.SMTPAuthenticationError(code, response)

    def verify(self, account: SmtpAccount) -> None:
        server = self._connect(account)
        try:
            server.quit()
        except (smtplib.SMTPException, OSError):
            pass

    def send(self, account: SmtpAccount, message: EmailMessage) -> str | None:
        server = self._connect(account)
        final_answer: list[bytes] = []
        send_data = server.data

        def data(payload):
            code, response = send_data(payload)
            final_answer.append(response)
            return code, response

        server.data = data  # only to keep the server's last answer
        try:
            server.send_message(message)
        except smtplib.SMTPRecipientsRefused as exc:
            raise NotSent("The mail server refused the recipient's address.", address_rejected=True) from exc
        except (smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as exc:
            # The server answered with a refusal, so nothing was accepted.
            raise NotSent(f"The mail server refused the email ({exc.smtp_code}).") from exc
        except (smtplib.SMTPException, OSError) as exc:
            # Dropped connection or timeout mid-conversation: can't know.
            raise Unclear(f"The connection broke while sending ({type(exc).__name__}).") from exc
        try:
            server.quit()
        except (smtplib.SMTPException, OSError):
            pass  # the email was already accepted
        if account.server_assigns_id and final_answer:
            return assigned_message_id(final_answer[-1])
        return None


def assigned_message_id(final_answer: bytes) -> str | None:
    """Outlook answers an accepted email with e.g.
    `2.0.0 OK <ABC@XYZ.prod.outlook.com> [Hostname=...]`: the Message-ID it
    gave the email in place of ours."""
    match = re.search(r"<[^<>\s@]+@[^<>\s@]+>", final_answer.decode("utf-8", errors="replace"))
    return match.group(0) if match else None
