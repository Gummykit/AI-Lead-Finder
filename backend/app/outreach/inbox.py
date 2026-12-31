"""Reading replies from the mailbox, over IMAP with the same sign-in used
for sending. No database here: app/tasks/reply_tasks.py decides what a
message means for a sequence.

The inbox is opened read-only and nothing in it is changed or marked as
read. Only a handful of header fields are fetched for each recent message;
the full text is fetched only for messages that turn out to answer one of
our own emails.
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import re
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from typing import Callable, Protocol

from bs4 import BeautifulSoup

from app.outreach.sending import TokenUnavailable, _resolve, public_host_problem, xoauth2

IMAP_PORT = 993
IMAP_TIMEOUT_SECONDS = 20
MAX_MESSAGES_PER_CHECK = 2000
MAX_MESSAGE_BYTES = 200_000
REPLY_TEXT_LIMIT = 20_000
FETCH_CHUNK = 100

HEADER_FIELDS = (
    "MESSAGE-ID FROM SUBJECT DATE IN-REPLY-TO REFERENCES AUTO-SUBMITTED PRECEDENCE "
    "X-AUTOREPLY X-AUTORESPOND CONTENT-TYPE X-FAILED-RECIPIENTS"
)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
KNOWN_IMAP_HOSTS = {
    "smtp.gmail.com": "imap.gmail.com",
    "smtp.office365.com": "outlook.office365.com",
    "smtp-mail.outlook.com": "outlook.office365.com",
}

MESSAGE_ID_RE = re.compile(r"<([^<>\s]+)>")
AUTO_SUBJECT_RE = re.compile(r"^\s*(automatic reply|auto[- ]?reply|autoreply|out of (the )?office|auto:)", re.I)
BOUNCE_SENDERS = ("mailer-daemon", "postmaster")
PERMANENT_FAILURE_RE = re.compile(
    r"address (not found|couldn't be found)|user unknown|unknown user|does(n't| not) exist|no such (user|recipient|mailbox)"
    r"|mailbox (unavailable|not found)|recipient (address )?rejected|undeliverable|delivery (has )?failed"
    r"|could ?n[o']t be delivered|\b5\.\d\.\d{1,3}\b",
    re.I,
)
TEMPORARY_FAILURE_RE = re.compile(r"delay|will (be )?retr|temporar|try(ing)? again", re.I)

# Where the quoted earlier email starts in a reply.
QUOTE_START_RES = (
    re.compile(r"^[ \t]*On [^\n]{0,300}(\n[^\n]{0,120})?\bwrote:[ \t]*$", re.M),
    re.compile(r"^[ \t]*-{2,}[ \t]*Original Message[ \t]*-{2,}", re.M | re.I),
    re.compile(r"^[ \t]*From:[^\n]+\n[ \t]*(Sent|Date):", re.M),
    re.compile(r"^[ \t]*_{10,}[ \t]*$", re.M),
)
STOP_RE = re.compile(
    r"\b(unsubscribe|remove (me|us|this (address|email))|take (me|us) off|stop (emailing|contacting|sending|messaging)"
    r"|do(n't|n’t| not) (email|contact|message) (me|us)|opt(ing)? out|no more emails?|no,? thank(s| you))\b",
    re.I,
)


class InboxUnavailable(Exception):
    """The inbox could not be read, so we know nothing about new replies."""


@dataclass
class ImapAccount:
    host: str
    port: int
    username: str
    password: str
    # Set for a mailbox that signs in with a token instead of a password.
    token_source: Callable[[], str] | None = None


@dataclass
class InboundHeader:
    uid: str
    # The Message-ID without its angle brackets, or a hash when there is none.
    message_key: str
    has_message_id: bool
    from_email: str
    from_name: str
    subject: str
    date: datetime | None
    # Message-IDs this email says it answers.
    answers: set[str] = field(default_factory=set)
    auto_reply: bool = False
    bounce_candidate: bool = False


@dataclass
class Bounce:
    permanent: bool
    recipients: set[str] = field(default_factory=set)
    original_ids: set[str] = field(default_factory=set)


class Inbox(Protocol):
    def headers_since(self, since: datetime) -> list[tuple[str, bytes]]: ...

    def full(self, uid: str) -> bytes: ...

    def close(self) -> None: ...


class InboxReader(Protocol):
    def open(self, account: ImapAccount) -> Inbox: ...


# --- Understanding a message (pure) ------------------------------------------


def _text(value: object) -> str:
    if value is None:
        return ""
    try:
        return " ".join(str(make_header(decode_header(str(value)))).split())
    except Exception:  # noqa: BLE001 - a malformed header is just read as written
        return " ".join(str(value).split())


def message_ids(value: object) -> set[str]:
    return set(MESSAGE_ID_RE.findall(str(value or "")))


def strip_id(message_id: str | None) -> str:
    return (message_id or "").strip().strip("<>")


def _date(value: object) -> datetime | None:
    try:
        parsed = parsedate_to_datetime(str(value))
    except (TypeError, ValueError):
        return None
    if parsed is None:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def parse_header(uid: str, raw: bytes) -> InboundHeader:
    message = email.message_from_bytes(raw)
    from_name, from_email = parseaddr(_text(message.get("From")))
    from_email = from_email.strip().lower()
    subject = _text(message.get("Subject"))
    ids = message_ids(message.get("Message-ID"))
    if ids:
        key, has_id = sorted(ids)[0], True
    else:
        digest = hashlib.sha256(f"{from_email}|{message.get('Date')}|{subject}".encode()).hexdigest()
        key, has_id = f"sha256:{digest}", False

    auto_submitted = _text(message.get("Auto-Submitted")).lower()
    precedence = _text(message.get("Precedence")).lower()
    content_type = _text(message.get("Content-Type")).lower()
    local_part = from_email.split("@", 1)[0]
    bounce = (
        local_part in BOUNCE_SENDERS
        or (content_type.startswith("multipart/report") and "delivery-status" in content_type)
        or message.get("X-Failed-Recipients") is not None
    )
    auto = (
        auto_submitted not in ("", "no")
        or message.get("X-Autoreply") is not None
        or message.get("X-Autorespond") is not None
        or precedence in ("auto_reply", "auto-reply", "bulk", "junk", "list")
        or bool(AUTO_SUBJECT_RE.match(subject))
    )
    return InboundHeader(
        uid=uid,
        message_key=key,
        has_message_id=has_id,
        from_email=from_email,
        from_name=from_name.strip(),
        subject=subject,
        date=_date(message.get("Date")),
        answers=message_ids(message.get("In-Reply-To")) | message_ids(message.get("References")),
        auto_reply=auto,
        bounce_candidate=bounce,
    )


def _decoded(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if not isinstance(payload, bytes):
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def body_text(raw: bytes) -> str:
    """The readable text of an email: its plain-text part, or its HTML with
    the tags removed. Attachments are ignored."""
    message = email.message_from_bytes(raw)
    plain, html = "", ""
    for part in message.walk():
        if part.is_multipart() or part.get_filename():
            continue
        kind = part.get_content_type()
        if kind == "text/plain" and not plain:
            plain = _decoded(part)
        elif kind == "text/html" and not html:
            html = _decoded(part)
    text = plain or (BeautifulSoup(html, "html.parser").get_text("\n") if html else "")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def strip_quoted(text: str, ours: str = "") -> str:
    """What the person wrote themselves: the reply without the earlier email
    quoted under it. `ours` is the text we sent; the reply is also cut at the
    first line of it that appears unmarked, so our own footer is never read
    as their words."""
    cut = len(text)
    for pattern in QUOTE_START_RES:
        if match := pattern.search(text):
            cut = min(cut, match.start())
    our_lines = {" ".join(line.split()).lower() for line in ours.splitlines() if len(line.split()) >= 3}
    kept = []
    for line in text[:cut].splitlines():
        if line.lstrip().startswith(">"):
            continue
        if " ".join(line.split()).lower() in our_lines:
            break  # our email, quoted without any marker: the rest is ours too
        kept.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def asks_to_stop(own_words: str) -> bool:
    """True when the reply asks not to be emailed again. Checked in code,
    with no model involved, because every email we send promises that
    replying "no thanks" is enough."""
    return bool(STOP_RE.search(own_words))


def parse_bounce(raw: bytes) -> Bounce:
    """Reads a delivery failure notice: who it failed for, which of our
    emails it is about, and whether the failure is final."""
    message = email.message_from_bytes(raw)
    recipients: set[str] = set()
    original_ids: set[str] = set()
    actions: list[str] = []
    statuses: list[str] = []

    for _name, address in getaddresses([str(v) for v in message.get_all("X-Failed-Recipients", [])]):
        if address:
            recipients.add(address.lower())

    for part in message.walk():
        kind = part.get_content_type()
        if kind == "message/delivery-status":
            blocks = part.get_payload()
            for block in blocks if isinstance(blocks, list) else []:
                final = str(block.get("Final-Recipient") or block.get("Original-Recipient") or "")
                if ";" in final:
                    recipients.add(final.split(";", 1)[1].strip().lower())
                if block.get("Action"):
                    actions.append(str(block["Action"]).strip().lower())
                if block.get("Status"):
                    statuses.append(str(block["Status"]).strip())
        elif kind == "message/rfc822":
            inner = part.get_payload()
            if isinstance(inner, list) and inner:
                original_ids |= message_ids(inner[0].get("Message-ID"))
        elif kind == "text/rfc822-headers":
            original_ids |= message_ids(email.message_from_string(_decoded(part)).get("Message-ID"))

    text = body_text(raw)
    # Some servers only quote the original headers as plain text.
    original_ids |= set(re.findall(r"^Message-ID:\s*<([^<>\s]+)>", raw.decode("utf-8", errors="replace"), re.M | re.I))
    original_ids -= message_ids(message.get("Message-ID"))

    if actions or statuses:
        permanent = "failed" in actions or any(s.startswith("5") for s in statuses)
    else:
        permanent = bool(PERMANENT_FAILURE_RE.search(text)) and not TEMPORARY_FAILURE_RE.search(text)
    return Bounce(permanent=permanent, recipients=recipients, original_ids=original_ids)


# --- IMAP --------------------------------------------------------------------


def default_imap_host(smtp_host: str) -> str | None:
    host = smtp_host.strip().lower()
    if host in KNOWN_IMAP_HOSTS:
        return KNOWN_IMAP_HOSTS[host]
    if host.startswith("smtp."):
        return "imap." + host[len("smtp.") :]
    return None


def imap_host_problem(host: str, port: int, resolve: Callable[[str], list[str]] = _resolve) -> str | None:
    if port != IMAP_PORT:
        return "The inbox port must be 993."
    return public_host_problem(host, "imap.gmail.com", resolve)


class ImapInbox:
    def __init__(self, connection: imaplib.IMAP4_SSL):
        self._connection = connection

    def headers_since(self, since: datetime) -> list[tuple[str, bytes]]:
        day = since.astimezone(timezone.utc)
        criterion = f"{day.day:02d}-{MONTHS[day.month - 1]}-{day.year}"
        try:
            status, data = self._connection.uid("SEARCH", None, "SINCE", criterion)
            if status != "OK":
                raise InboxUnavailable("The mail server would not list recent messages.")
            uids = (data[0] or b"").split()[-MAX_MESSAGES_PER_CHECK:]
            found: list[tuple[str, bytes]] = []
            for start in range(0, len(uids), FETCH_CHUNK):
                chunk = uids[start : start + FETCH_CHUNK]
                status, parts = self._connection.uid(
                    "FETCH", b",".join(chunk).decode(), f"(UID BODY.PEEK[HEADER.FIELDS ({HEADER_FIELDS})])"
                )
                if status != "OK":
                    raise InboxUnavailable("The mail server would not return message headers.")
                found += _pair_uids(parts)
            return found
        except (imaplib.IMAP4.error, OSError) as exc:
            raise InboxUnavailable(f"Reading the inbox failed ({type(exc).__name__}).") from exc

    def full(self, uid: str) -> bytes:
        try:
            status, parts = self._connection.uid("FETCH", uid, f"(BODY.PEEK[]<0.{MAX_MESSAGE_BYTES}>)")
        except (imaplib.IMAP4.error, OSError) as exc:
            raise InboxUnavailable(f"Reading a message failed ({type(exc).__name__}).") from exc
        for part in parts or []:
            if isinstance(part, tuple) and isinstance(part[1], bytes):
                return part[1]
        raise InboxUnavailable("The mail server returned an empty message.")

    def close(self) -> None:
        try:
            self._connection.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


def _pair_uids(parts: list) -> list[tuple[str, bytes]]:
    """imaplib hands back each message as a (prefix, literal) tuple; the UID
    is in the prefix or, on some servers, in the bytes that follow it."""
    paired: list[tuple[str, bytes]] = []
    for index, part in enumerate(parts or []):
        if not isinstance(part, tuple) or not isinstance(part[1], bytes):
            continue
        match = re.search(rb"UID (\d+)", part[0] or b"")
        if not match and index + 1 < len(parts) and isinstance(parts[index + 1], bytes):
            match = re.search(rb"UID (\d+)", parts[index + 1])
        if match:
            paired.append((match.group(1).decode(), part[1]))
    return paired


class ImapReader:
    def open(self, account: ImapAccount) -> ImapInbox:
        try:
            connection = imaplib.IMAP4_SSL(
                account.host, account.port, ssl_context=ssl.create_default_context(), timeout=IMAP_TIMEOUT_SECONDS
            )
        except (imaplib.IMAP4.error, OSError) as exc:
            raise InboxUnavailable(f"Could not connect to the inbox server ({type(exc).__name__}).") from exc
        try:
            if account.token_source is not None:
                answers = [xoauth2(account.username, account.token_source()).encode(), b""]
                # Asked a second time only when the server is refusing.
                connection.authenticate("XOAUTH2", lambda _challenge: answers.pop(0) if answers else b"")
            else:
                connection.login(account.username, account.password)
        except TokenUnavailable as exc:
            _quiet_logout(connection)
            raise InboxUnavailable(f"{exc} Connect the mailbox again in Settings.") from exc
        except imaplib.IMAP4.error as exc:
            _quiet_logout(connection)
            if account.token_source is not None:
                raise InboxUnavailable(
                    "The mail server rejected the sign-in for reading the inbox. Connect the mailbox again in Settings."
                ) from exc
            raise InboxUnavailable(
                "The mail server rejected the sign-in for reading the inbox. Check that IMAP access is allowed for this account."
            ) from exc
        except OSError as exc:
            raise InboxUnavailable(f"Could not connect to the inbox server ({type(exc).__name__}).") from exc
        try:
            status, _ = connection.select("INBOX", readonly=True)
        except (imaplib.IMAP4.error, OSError) as exc:
            _quiet_logout(connection)
            raise InboxUnavailable(f"Could not open the inbox ({type(exc).__name__}).") from exc
        if status != "OK":
            _quiet_logout(connection)
            raise InboxUnavailable("Could not open the inbox.")
        return ImapInbox(connection)


def _quiet_logout(connection: imaplib.IMAP4_SSL) -> None:
    try:
        connection.logout()
    except (imaplib.IMAP4.error, OSError):
        pass
