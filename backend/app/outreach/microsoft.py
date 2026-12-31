"""Microsoft sign-in (OAuth 2) for Outlook mailboxes.

Microsoft no longer accepts a password or app password for sending or
reading mail, so an Outlook mailbox is connected by the user signing in at
Microsoft and granting this app two permissions: send mail (SMTP) and read
mail (IMAP). Microsoft then gives us a long-lived refresh token, stored
encrypted in place of a password, which is exchanged for a one-hour access
token whenever mail is sent or read.

The mail itself still travels over SMTP and IMAP, exactly as for other
providers; only the sign-in differs (XOAUTH2 instead of a password).
"""
from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.config import settings
from app.outreach.sending import TokenUnavailable

SMTP_HOST = "smtp-mail.outlook.com"
SMTP_PORT = 587
IMAP_HOST = "outlook.office365.com"
SCOPES = (
    "offline_access openid email "
    "https://outlook.office.com/SMTP.Send https://outlook.office.com/IMAP.AccessAsUser.All"
)
CALLBACK_PATH = "/oauth/microsoft/callback"
HTTP_TIMEOUT_SECONDS = 20
# Refresh a little early so a token never expires mid-conversation.
EXPIRY_MARGIN_SECONDS = 120


class MicrosoftAuthError(TokenUnavailable):
    """Microsoft would not give us a token."""


@dataclass
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_at: float
    email: str | None = None


def configured() -> bool:
    return bool(settings.microsoft_client_id and settings.microsoft_client_secret)


def redirect_uri() -> str | None:
    return f"{settings.public_url}{CALLBACK_PATH}" if settings.public_url else None


def _endpoint(name: str) -> str:
    return f"https://login.microsoftonline.com/{settings.microsoft_tenant}/oauth2/v2.0/{name}"


def authorize_url(state: str) -> str:
    query = urlencode(
        {
            "client_id": settings.microsoft_client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri(),
            "response_mode": "query",
            "scope": SCOPES,
            "state": state,
            "prompt": "select_account",
        }
    )
    return f"{_endpoint('authorize')}?{query}"


def _email_from_id_token(id_token: str | None) -> str | None:
    """The signed-in address. The token came straight from Microsoft over
    TLS in answer to our own request, so its payload is read as-is."""
    if not id_token or id_token.count(".") != 2:
        return None
    payload = id_token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, UnicodeDecodeError):
        return None
    address = claims.get("email") or claims.get("preferred_username")
    return address.strip().lower() if isinstance(address, str) and "@" in address else None


def _token_request(form: dict[str, str], http: httpx.Client | None) -> Tokens:
    data = {"client_id": settings.microsoft_client_id or "", "client_secret": settings.microsoft_client_secret or "", **form}
    try:
        client = http or httpx.Client(timeout=HTTP_TIMEOUT_SECONDS)
        response = client.post(_endpoint("token"), data=data)
    except httpx.HTTPError as exc:
        raise MicrosoftAuthError(f"Could not reach Microsoft to sign in ({type(exc).__name__}).") from exc
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200 or "access_token" not in body:
        # Microsoft's description says what is wrong (expired sign-in,
        # wrong secret, permission withdrawn) and contains no secrets.
        detail = str(body.get("error_description") or body.get("error") or f"HTTP {response.status_code}").split("\r\n")[0]
        raise MicrosoftAuthError(f"Microsoft sign-in failed: {detail[:300]}")
    return Tokens(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token"),
        expires_at=time.time() + float(body.get("expires_in", 3600)),
        email=_email_from_id_token(body.get("id_token")),
    )


def exchange_code(code: str, http: httpx.Client | None = None) -> Tokens:
    return _token_request(
        {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri() or "", "scope": SCOPES}, http
    )


def refresh(refresh_token: str, http: httpx.Client | None = None) -> Tokens:
    return _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token, "scope": SCOPES}, http)


# Access tokens last about an hour; keep the current one per mailbox so a
# run that sends ten emails does not ask Microsoft ten times.
_cache: dict[str, Tokens] = {}


def cached_access_token(key: str) -> str | None:
    tokens = _cache.get(key)
    if tokens and tokens.expires_at - EXPIRY_MARGIN_SECONDS > time.time():
        return tokens.access_token
    return None


def remember(key: str, tokens: Tokens) -> None:
    _cache[key] = tokens


def forget(key: str) -> None:
    _cache.pop(key, None)
