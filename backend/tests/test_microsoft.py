"""Microsoft sign-in for Outlook mailboxes. Microsoft itself is never
contacted: its token endpoint, the mail server and the inbox are fakes."""
import base64
import imaplib
import json
import smtplib
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from jose import jwt

from app.config import settings
from app.models.outreach import Mailbox
from app.outreach import accounts, inbox, microsoft
from app.outreach.inbox import ImapAccount, ImapReader, InboxUnavailable
from app.outreach.sending import NotSent, SmtpAccount, SmtpTransport, assigned_message_id, decrypt_password, encrypt_password, xoauth2
from app.routers.outreach_microsoft import allowed_return_to, make_state, read_state
from tests.test_send_run import (  # noqa: F401 - db, owner and client are fixtures
    FakeTransport,
    client,
    db,
    make_sequence,
    messages,
    owner,
    run,
)

FRONTEND = "https://app.example"


@pytest.fixture(autouse=True)
def microsoft_settings(monkeypatch):
    monkeypatch.setattr(settings, "microsoft_client_id", "client-123")
    monkeypatch.setattr(settings, "microsoft_client_secret", "secret-456")
    monkeypatch.setattr(settings, "microsoft_tenant", "consumers")
    monkeypatch.setattr(settings, "public_api_url", "https://api.example")
    monkeypatch.setattr(settings, "mailbox_secret_key", "test-secret")
    monkeypatch.setattr(settings, "cors_origins", [FRONTEND])
    monkeypatch.setattr(settings, "cors_origin_regex", r"https://leadfinder-frontend.*\.onrender\.com")
    microsoft._cache.clear()
    yield
    microsoft._cache.clear()


def id_token(**claims):
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


def token_server(status=200, body=None):
    seen = []

    def handler(request):
        seen.append(parse_qs(request.content.decode()))
        return httpx.Response(status, json=body if body is not None else {})

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


# --- Talking to Microsoft ----------------------------------------------------


def test_the_sign_in_address_asks_only_for_sending_and_reading_mail():
    url = urlsplit(microsoft.authorize_url("STATE"))
    query = parse_qs(url.query)
    assert url.netloc == "login.microsoftonline.com" and url.path == "/consumers/oauth2/v2.0/authorize"
    assert query["client_id"] == ["client-123"] and query["state"] == ["STATE"] and query["response_type"] == ["code"]
    assert query["redirect_uri"] == ["https://api.example/oauth/microsoft/callback"]
    assert set(query["scope"][0].split()) == {
        "offline_access", "openid", "email", "https://outlook.office.com/SMTP.Send", "https://outlook.office.com/IMAP.AccessAsUser.All"
    }
    assert "secret-456" not in url.query


def test_a_code_is_swapped_for_tokens_and_the_signed_in_address():
    http, seen = token_server(body={"access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "id_token": id_token(email="Sam@Outlook.com")})
    tokens = microsoft.exchange_code("the-code", http)
    assert tokens.access_token == "AT" and tokens.refresh_token == "RT" and tokens.email == "sam@outlook.com"
    assert tokens.expires_at > time.time() + 3000
    form = seen[0]
    assert form["grant_type"] == ["authorization_code"] and form["code"] == ["the-code"]
    assert form["client_secret"] == ["secret-456"] and form["redirect_uri"] == ["https://api.example/oauth/microsoft/callback"]


def test_refreshing_uses_the_stored_token():
    http, seen = token_server(body={"access_token": "AT2", "refresh_token": "RT2", "expires_in": 3600})
    tokens = microsoft.refresh("RT", http)
    assert tokens.access_token == "AT2" and tokens.refresh_token == "RT2"
    assert seen[0]["grant_type"] == ["refresh_token"] and seen[0]["refresh_token"] == ["RT"]


def test_microsofts_refusal_is_reported_in_its_own_words():
    http, _ = token_server(status=400, body={"error": "invalid_grant", "error_description": "AADSTS70000: The grant has expired.\r\nTrace ID: abc"})
    with pytest.raises(microsoft.MicrosoftAuthError) as caught:
        microsoft.refresh("RT", http)
    assert "The grant has expired." in str(caught.value) and "Trace ID" not in str(caught.value)


def test_no_address_is_made_up_when_the_id_token_is_missing_or_odd():
    assert microsoft._email_from_id_token(None) is None
    assert microsoft._email_from_id_token("not-a-token") is None
    assert microsoft._email_from_id_token(id_token(name="Sam")) is None
    assert microsoft._email_from_id_token(id_token(preferred_username="sam@hotmail.com")) == "sam@hotmail.com"


def test_the_token_sign_in_string_and_outlooks_assigned_message_id():
    assert xoauth2("sam@outlook.com", "AT") == "user=sam@outlook.com\x01auth=Bearer AT\x01\x01"
    answer = b"2.0.0 OK <SN6PR01MB1234ABCD@SN6PR01MB1234.prod.exchangelabs.com> [Hostname=SN6PR01MB1234.prod.exchangelabs.com]"
    assert assigned_message_id(answer) == "<SN6PR01MB1234ABCD@SN6PR01MB1234.prod.exchangelabs.com>"
    assert assigned_message_id(b"2.0.0 OK 1735650000 abc - gsmtp") is None


# --- Signing in to the mail servers with a token ------------------------------


class StubSmtp:
    def __init__(self, answers):
        self.answers = list(answers)
        self.commands = []

    def ehlo_or_helo_if_needed(self):
        pass

    def docmd(self, command, args=""):
        self.commands.append((command, args))
        return self.answers.pop(0)


def test_smtp_signs_in_with_the_token_not_a_password():
    server = StubSmtp([(235, b"2.7.0 Authentication successful")])
    account = SmtpAccount(host="smtp-mail.outlook.com", port=587, username="sam@outlook.com", password="", token_source=lambda: "AT")
    SmtpTransport._token_login(server, account)
    command, argument = server.commands[0]
    assert command == "AUTH" and argument.startswith("XOAUTH2 ")
    assert base64.b64decode(argument.split()[1]).decode() == xoauth2("sam@outlook.com", "AT")


def test_a_refused_token_is_a_sign_in_failure():
    server = StubSmtp([(334, b"eyJzdGF0dXMiOiI0MDEifQ=="), (535, b"5.7.3 Authentication unsuccessful")])
    account = SmtpAccount(host="smtp-mail.outlook.com", port=587, username="sam@outlook.com", password="", token_source=lambda: "AT")
    with pytest.raises(smtplib.SMTPAuthenticationError):
        SmtpTransport._token_login(server, account)
    assert server.commands[1] == ("", "")


class StubImap:
    instances = []

    def __init__(self, host, port, ssl_context=None, timeout=None):
        self.host, self.calls, self.refuse = host, [], False
        StubImap.instances.append(self)

    def authenticate(self, mechanism, callback):
        self.calls.append(("authenticate", mechanism, callback(b""), callback(b"error")))
        if StubImap.refuse_next:
            raise imaplib.IMAP4.error("AUTHENTICATE failed.")
        return "OK", [b""]

    def login(self, username, password):
        self.calls.append(("login", username, password))

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        return "OK", [b"1"]

    def logout(self):
        self.calls.append(("logout",))


@pytest.fixture
def stub_imap(monkeypatch):
    StubImap.instances, StubImap.refuse_next = [], False
    monkeypatch.setattr(inbox.imaplib, "IMAP4_SSL", StubImap)
    return StubImap


def test_the_inbox_is_opened_with_the_token_and_read_only(stub_imap):
    ImapReader().open(ImapAccount(host="outlook.office365.com", port=993, username="sam@outlook.com", password="", token_source=lambda: "AT"))
    calls = stub_imap.instances[0].calls
    assert calls[0] == ("authenticate", "XOAUTH2", xoauth2("sam@outlook.com", "AT").encode(), b"")
    assert calls[1] == ("select", "INBOX", True)
    assert not any(call[0] == "login" for call in calls)


def test_an_expired_microsoft_sign_in_reads_as_reconnect_the_mailbox(stub_imap):
    def expired():
        raise microsoft.MicrosoftAuthError("Microsoft sign-in failed: The grant has expired.")

    with pytest.raises(InboxUnavailable) as caught:
        ImapReader().open(ImapAccount(host="outlook.office365.com", port=993, username="sam@outlook.com", password="", token_source=expired))
    assert "Connect the mailbox again" in str(caught.value)

    stub_imap.refuse_next = True
    with pytest.raises(InboxUnavailable):
        ImapReader().open(ImapAccount(host="outlook.office365.com", port=993, username="sam@outlook.com", password="", token_source=lambda: "AT"))


def test_a_password_mailbox_still_signs_in_with_its_password(stub_imap):
    ImapReader().open(ImapAccount(host="imap.gmail.com", port=993, username="sam@gmail.com", password="app-password"))
    assert stub_imap.instances[0].calls[0] == ("login", "sam@gmail.com", "app-password")


# --- A stored Microsoft mailbox ----------------------------------------------


@pytest.fixture
def outlook_owner(db, owner):  # noqa: F811
    mailbox = db.get(Mailbox, owner.id)
    mailbox.provider = "microsoft"
    mailbox.email = mailbox.smtp_username = "sam@outlook.com"
    mailbox.smtp_host, mailbox.smtp_port = microsoft.SMTP_HOST, microsoft.SMTP_PORT
    mailbox.imap_host = microsoft.IMAP_HOST
    mailbox.password_encrypted = encrypt_password("RT-1")
    db.commit()
    return owner


def test_tokens_are_fetched_once_reused_and_the_newest_refresh_token_is_kept(db, outlook_owner, monkeypatch):  # noqa: F811
    asked = []

    def fake_refresh(refresh_token, http=None):
        asked.append(refresh_token)
        return microsoft.Tokens(access_token=f"AT-{len(asked)}", refresh_token="RT-2", expires_at=time.time() + 3600)

    monkeypatch.setattr(microsoft, "refresh", fake_refresh)
    mailbox = db.get(Mailbox, outlook_owner.id)
    smtp = accounts.smtp_account(db, mailbox)
    assert smtp.password == "" and smtp.server_assigns_id and smtp.host == "smtp-mail.outlook.com"
    assert smtp.token_source() == "AT-1" and smtp.token_source() == "AT-1"
    assert accounts.imap_account(db, mailbox).token_source() == "AT-1"
    assert asked == ["RT-1"]
    db.expire_all()
    stored = db.get(Mailbox, outlook_owner.id).password_encrypted
    assert decrypt_password(stored) == "RT-2" and "RT-2" not in stored


def test_an_expired_token_is_replaced(db, outlook_owner, monkeypatch):  # noqa: F811
    microsoft.remember(str(outlook_owner.id), microsoft.Tokens("OLD", None, time.time() + 30))
    monkeypatch.setattr(microsoft, "refresh", lambda token, http=None: microsoft.Tokens("NEW", None, time.time() + 3600))
    assert accounts.smtp_account(db, db.get(Mailbox, outlook_owner.id)).token_source() == "NEW"


class OutlookTransport(FakeTransport):
    def send(self, account, message):
        super().send(account, message)
        account.token_source()
        return f"<assigned-{len(self.sent)}@prod.outlook.com>"


def test_outlooks_own_message_id_is_recorded_and_used_for_the_thread(db, outlook_owner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(microsoft, "refresh", lambda token, http=None: microsoft.Tokens("AT", None, time.time() + 3600))
    sequence = make_sequence(db, outlook_owner)
    transport = OutlookTransport()
    run(db, outlook_owner, transport)
    first = messages(db, sequence)[1]
    assert first.status == "sent" and first.smtp_message_id == "<assigned-1@prod.outlook.com>"

    later = first.sent_at + timedelta(days=5)
    mailbox = db.get(Mailbox, outlook_owner.id)
    mailbox.replies_checked_at = later
    db.commit()
    run(db, outlook_owner, transport, now=later)
    assert transport.sent[1][1]["In-Reply-To"] == "<assigned-1@prod.outlook.com>"


def test_a_dead_microsoft_sign_in_holds_the_email_instead_of_losing_it(db, outlook_owner, monkeypatch):  # noqa: F811
    sequence = make_sequence(db, outlook_owner)
    problem = NotSent("Microsoft sign-in failed: The grant has expired. Connect the mailbox again in Settings.", mailbox_problem=True)
    result, _ = run(db, outlook_owner, FakeTransport(fail_with=problem))
    assert result.sent == 0 and messages(db, sequence)[1].status == "approved"
    assert "Connect the mailbox again" in db.get(Mailbox, outlook_owner.id).last_error


# --- The sign-in round trip ---------------------------------------------------


def test_only_our_own_frontend_is_a_valid_place_to_return_to():
    assert allowed_return_to(FRONTEND) == FRONTEND
    assert allowed_return_to(FRONTEND + "/") == FRONTEND
    assert allowed_return_to("https://leadfinder-frontend-x1y2.onrender.com") == "https://leadfinder-frontend-x1y2.onrender.com"
    for bad in ["https://evil.example", FRONTEND + "/path", FRONTEND + "?x=1", "javascript:alert(1)", "https://app.example.evil.com", ""]:
        assert allowed_return_to(bad) is None


def test_state_identifies_the_user_and_cannot_be_forged_reused_or_stale(owner):  # noqa: F811
    assert read_state(make_state(owner.id, FRONTEND)) == (owner.id, FRONTEND)
    assert read_state("garbage") is None
    forged = jwt.encode({"sub": str(owner.id), "purpose": "microsoft-mailbox", "rt": FRONTEND}, "other-secret", algorithm="HS256")
    assert read_state(forged) is None
    # A normal login token is not a sign-in state.
    login = jwt.encode({"sub": str(owner.id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    assert read_state(login) is None
    stale = jwt.encode(
        {"sub": str(owner.id), "purpose": "microsoft-mailbox", "rt": FRONTEND, "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        settings.jwt_secret, algorithm=settings.jwt_algorithm,
    )
    assert read_state(stale) is None
    elsewhere = make_state(owner.id, "https://evil.example")
    assert read_state(elsewhere) is None


def start(client):  # noqa: F811
    response = client.post("/settings/mailbox/microsoft/start", json={"return_to": FRONTEND})
    assert response.status_code == 200
    return parse_qs(urlsplit(response.json()["url"]).query)["state"][0]


def callback(client, **params):  # noqa: F811
    return client.get("/oauth/microsoft/callback", params=params, follow_redirects=False)


def test_signing_in_connects_the_mailbox_after_proving_it_works(db, owner, client, monkeypatch):  # noqa: F811
    db.delete(db.get(Mailbox, owner.id))
    db.commit()
    monkeypatch.setattr(
        microsoft, "exchange_code",
        lambda code, http=None: microsoft.Tokens("AT", "RT-secret", time.time() + 3600, "sam@outlook.com") if code == "good" else None,
    )
    response = callback(client, state=start(client), code="good")
    assert response.status_code == 303 and response.headers["location"] == f"{FRONTEND}/settings?mailbox=connected"

    mailbox = db.get(Mailbox, owner.id)
    assert mailbox.provider == "microsoft" and mailbox.email == "sam@outlook.com"
    assert (mailbox.smtp_host, mailbox.smtp_port, mailbox.imap_host) == ("smtp-mail.outlook.com", 587, "outlook.office365.com")
    assert decrypt_password(mailbox.password_encrypted) == "RT-secret" and "RT-secret" not in mailbox.password_encrypted
    assert client.transport.verified[-1].token_source() == "AT" and client.transport.verified[-1].password == ""
    assert client.reader.opened[-1].host == "outlook.office365.com" and client.reader.opened[-1].token_source() == "AT"

    shown = client.get("/settings/mailbox")
    assert shown.json()["connected"] is True and shown.json()["provider"] == "microsoft" and shown.json()["microsoft_available"] is True
    assert "RT-secret" not in shown.text and "AT" not in shown.json().values()

    # Preferences can change without signing in again.
    kept = client.put("/settings/mailbox", json={"email": "sam@outlook.com", "smtp_host": "smtp-mail.outlook.com", "smtp_port": 587, "daily_limit": 4, "timezone": "America/Chicago"})
    assert kept.status_code == 200 and kept.json()["daily_limit"] == 4 and kept.json()["provider"] == "microsoft"
    assert decrypt_password(db.get(Mailbox, owner.id).password_encrypted) == "RT-secret"


@pytest.mark.parametrize(
    "params, expected",
    [
        ({"error": "access_denied", "error_description": "The user denied"}, "cancelled"),
        ({"error": "server_error", "error_description": "AADSTS90000: Something broke.\r\nTrace ID: 1"}, "Something broke."),
        ({}, "did not finish"),
    ],
)
def test_a_cancelled_or_failed_sign_in_saves_nothing(db, owner, client, params, expected):  # noqa: F811
    before = db.get(Mailbox, owner.id).password_encrypted
    response = callback(client, state=start(client), **params)
    assert response.status_code == 303 and response.headers["location"].startswith(f"{FRONTEND}/settings?mailbox_error=")
    assert expected in parse_qs(urlsplit(response.headers["location"]).query)["mailbox_error"][0]
    db.expire_all()
    assert db.get(Mailbox, owner.id).provider == "smtp" and db.get(Mailbox, owner.id).password_encrypted == before


def test_a_sign_in_that_cannot_send_or_cannot_read_replies_is_not_saved(db, owner, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(microsoft, "exchange_code", lambda code, http=None: microsoft.Tokens("AT", "RT", time.time() + 3600, "sam@outlook.com"))
    client.transport.fail_with = NotSent("The mail server rejected the sign-in.", mailbox_problem=True)
    assert "sending is not possible" in callback(client, state=start(client), code="x").headers["location"].replace("+", " ")
    client.transport.fail_with = None
    client.reader.fail_with = InboxUnavailable("Could not open the inbox.")
    assert "replies can't be read" in parse_qs(urlsplit(callback(client, state=start(client), code="x").headers["location"]).query)["mailbox_error"][0]
    db.expire_all()
    assert db.get(Mailbox, owner.id).provider == "smtp"

    monkeypatch.setattr(microsoft, "exchange_code", lambda code, http=None: microsoft.Tokens("AT", None, time.time() + 3600, "sam@outlook.com"))
    client.reader.fail_with = None
    assert "mailbox_error" in callback(client, state=start(client), code="x").headers["location"]
    assert db.get(Mailbox, owner.id).provider == "smtp"


def test_a_callback_without_our_own_state_goes_nowhere(db, owner, client):  # noqa: F811
    assert callback(client, state="forged", code="good").status_code == 400
    assert callback(client, code="good").status_code == 400


def test_sign_in_is_refused_until_the_server_is_set_up(client, monkeypatch):  # noqa: F811
    assert client.post("/settings/mailbox/microsoft/start", json={"return_to": "https://evil.example"}).status_code == 400
    monkeypatch.setattr(settings, "microsoft_client_secret", None)
    assert client.post("/settings/mailbox/microsoft/start", json={"return_to": FRONTEND}).status_code == 503
    assert client.get("/settings/mailbox").json()["microsoft_available"] is False
    monkeypatch.setattr(settings, "microsoft_client_secret", "secret-456")
    monkeypatch.setattr(settings, "public_api_url", None)
    monkeypatch.setattr(settings, "render_external_url", None)
    assert client.post("/settings/mailbox/microsoft/start", json={"return_to": FRONTEND}).status_code == 503


def test_an_outlook_address_cannot_be_connected_with_a_password(db, owner, client):  # noqa: F811
    for host in ("smtp.office365.com", "smtp-mail.outlook.com"):
        refused = client.put("/settings/mailbox", json={"email": "sam@outlook.com", "smtp_host": host, "smtp_port": 587, "password": "abcd"})
        assert refused.status_code == 400 and "Connect with Microsoft" in refused.json()["detail"]


def test_a_work_account_sends_through_the_microsoft_365_server(db, owner, client, monkeypatch):  # noqa: F811
    work = id_token(preferred_username="Info@Company.example", tid="11111111-2222-3333-4444-555555555555")
    http, _ = token_server(body={"access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "id_token": work})
    tokens = microsoft.exchange_code("code", http)
    assert tokens.email == "info@company.example" and not tokens.personal and tokens.smtp_host == "smtp.office365.com"
    personal = id_token(email="sam@outlook.com", tid=microsoft.PERSONAL_TENANT_ID)
    http, _ = token_server(body={"access_token": "AT", "refresh_token": "RT", "expires_in": 3600, "id_token": personal})
    assert microsoft.exchange_code("code", http).smtp_host == "smtp-mail.outlook.com"

    monkeypatch.setattr(microsoft, "exchange_code", lambda code, http=None: tokens)
    assert callback(client, state=start(client), code="x").headers["location"].endswith("mailbox=connected")
    mailbox = db.get(Mailbox, owner.id)
    assert mailbox.smtp_host == "smtp.office365.com" and mailbox.email == "info@company.example" and mailbox.provider == "microsoft"
    assert client.transport.verified[-1].host == "smtp.office365.com"

    # When the organization has not allowed it, the message says what to switch on.
    client.transport.fail_with = NotSent("The mail server rejected the sign-in.", mailbox_problem=True)
    refused = parse_qs(urlsplit(callback(client, state=start(client), code="x").headers["location"]).query)["mailbox_error"][0]
    assert "Authenticated SMTP" in refused
