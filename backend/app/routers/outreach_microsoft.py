"""Connecting an Outlook mailbox by signing in with Microsoft.

  1. The Settings page asks for a sign-in address (POST .../start).
  2. The browser goes to Microsoft, where the user signs in and agrees.
  3. Microsoft sends the browser back to /oauth/microsoft/callback here,
     which swaps the one-time code for tokens, proves they work for sending
     and for reading replies, stores the mailbox and returns the browser to
     Settings.

The callback carries no login of ours (it is a plain browser redirect), so
the user is identified by `state`: a short-lived token we signed in step 1.
"""
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.config import settings
from app.deps import get_current_user
from app.models.outreach import Mailbox
from app.models.user import User
from app.outreach import microsoft
from app.outreach.inbox import IMAP_PORT, ImapAccount, InboxReader, InboxUnavailable
from app.outreach.sending import NotSent, SecretKeyMissing, SmtpAccount, Transport, encrypt_password
from app.routers.outreach_sending import get_inbox_reader, get_transport, sync_db
from app.schemas.outreach import MicrosoftStartIn, MicrosoftStartOut

router = APIRouter(tags=["outreach"])

STATE_PURPOSE = "microsoft-mailbox"
STATE_LIFETIME = timedelta(minutes=10)


def allowed_return_to(origin: str) -> str | None:
    """The page to return to must be this app's own frontend, the same list
    the API already trusts for browser requests."""
    origin = origin.strip().rstrip("/")
    parts = urlsplit(origin)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path or parts.query or parts.fragment:
        return None
    if origin in [o.rstrip("/") for o in settings.cors_origins]:
        return origin
    if settings.cors_origin_regex and re.fullmatch(settings.cors_origin_regex, origin):
        return origin
    return None


def make_state(user_id: uuid.UUID, return_to: str) -> str:
    claims = {"sub": str(user_id), "purpose": STATE_PURPOSE, "rt": return_to, "exp": datetime.now(timezone.utc) + STATE_LIFETIME}
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def read_state(state: str) -> tuple[uuid.UUID, str] | None:
    try:
        claims = jwt.decode(state, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        if claims.get("purpose") != STATE_PURPOSE:
            return None
        return_to = allowed_return_to(str(claims.get("rt", "")))
        return (uuid.UUID(claims["sub"]), return_to) if return_to else None
    except (JWTError, KeyError, ValueError):
        return None


@router.post("/settings/mailbox/microsoft/start", response_model=MicrosoftStartOut)
def start_microsoft_sign_in(payload: MicrosoftStartIn, current_user: User = Depends(get_current_user)):
    if not microsoft.configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Microsoft sign-in is not set up on the server (MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET).",
        )
    if microsoft.redirect_uri() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The server does not know its own public address (PUBLIC_API_URL), which Microsoft sign-in needs.",
        )
    try:
        encrypt_password("check")
    except SecretKeyMissing as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return_to = allowed_return_to(payload.return_to)
    if return_to is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown page to return to.")
    return MicrosoftStartOut(url=microsoft.authorize_url(make_state(current_user.id, return_to)))


def _back(return_to: str, **params: str) -> RedirectResponse:
    return RedirectResponse(f"{return_to}/settings?{urlencode(params)}", status_code=status.HTTP_303_SEE_OTHER)


@router.get(microsoft.CALLBACK_PATH, include_in_schema=False)
def microsoft_callback(
    state: str = "",
    code: str = "",
    error: str = "",
    error_description: str = "",
    db: Session = Depends(sync_db),
    transport: Transport = Depends(get_transport),
    reader: InboxReader = Depends(get_inbox_reader),
):
    known = read_state(state)
    if known is None:
        # Nowhere trustworthy to send the browser back to.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This sign-in link has expired. Start again from Settings.")
    owner_id, return_to = known
    if error or not code:
        cancelled = error in ("access_denied", "consent_required")
        message = "You cancelled the Microsoft sign-in." if cancelled else (error_description.split("\r\n")[0][:300] or "Microsoft sign-in did not finish.")
        return _back(return_to, mailbox_error=message)
    if db.get(User, owner_id) is None:
        return _back(return_to, mailbox_error="This account no longer exists.")

    try:
        tokens = microsoft.exchange_code(code)
    except microsoft.MicrosoftAuthError as exc:
        return _back(return_to, mailbox_error=str(exc))
    if not tokens.refresh_token or not tokens.email:
        return _back(return_to, mailbox_error="Microsoft did not return what is needed to keep the mailbox connected. Try again.")

    # Prove both halves work before saving anything.
    token = tokens.access_token
    try:
        transport.verify(
            SmtpAccount(host=tokens.smtp_host, port=microsoft.SMTP_PORT, username=tokens.email, password="", token_source=lambda: token)
        )
    except NotSent as exc:
        hint = "" if tokens.personal else " For a work account, an admin must turn on “Authenticated SMTP” for this mailbox in the Microsoft 365 admin center."
        return _back(return_to, mailbox_error=f"Signed in, but sending is not possible: {exc}{hint}")
    try:
        reader.open(
            ImapAccount(host=microsoft.IMAP_HOST, port=IMAP_PORT, username=tokens.email, password="", token_source=lambda: token)
        ).close()
    except InboxUnavailable as exc:
        hint = "" if tokens.personal else " For a work account, an admin must turn on “IMAP” for this mailbox in the Microsoft 365 admin center."
        return _back(return_to, mailbox_error=f"Signed in and sending works, but replies can't be read: {exc}{hint}")

    now = datetime.now(timezone.utc)
    mailbox = db.get(Mailbox, owner_id)
    if mailbox is None:
        mailbox = Mailbox(owner_id=owner_id)
        db.add(mailbox)
    mailbox.provider = "microsoft"
    mailbox.email = tokens.email
    mailbox.smtp_host = tokens.smtp_host
    mailbox.smtp_port = microsoft.SMTP_PORT
    mailbox.smtp_username = tokens.email
    mailbox.password_encrypted = encrypt_password(tokens.refresh_token)
    mailbox.imap_host = microsoft.IMAP_HOST
    mailbox.imap_port = IMAP_PORT
    mailbox.last_error = None
    mailbox.reply_check_error = None
    mailbox.verified_at = now
    mailbox.updated_at = now
    db.commit()
    microsoft.remember(str(owner_id), tokens)
    return _back(return_to, mailbox="connected")
