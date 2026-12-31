"""Turns a stored mailbox into the sign-in details the mail code needs:
an app password, or for a Microsoft mailbox a fresh access token."""
from __future__ import annotations

from typing import Callable

from sqlalchemy.orm import Session

from app.models.outreach import Mailbox
from app.outreach import microsoft
from app.outreach.inbox import ImapAccount
from app.outreach.sending import SmtpAccount, decrypt_password, encrypt_password


def _microsoft_token_source(db: Session, mailbox: Mailbox, refresh_token: str) -> Callable[[], str]:
    key = str(mailbox.owner_id)

    def token() -> str:
        if cached := microsoft.cached_access_token(key):
            return cached
        tokens = microsoft.refresh(refresh_token)
        microsoft.remember(key, tokens)
        if tokens.refresh_token and tokens.refresh_token != refresh_token:
            # Microsoft hands out a new refresh token as it goes; keep the newest.
            mailbox.password_encrypted = encrypt_password(tokens.refresh_token)
            db.commit()
        return tokens.access_token

    return token


def smtp_account(db: Session, mailbox: Mailbox | None) -> SmtpAccount | None:
    """None when there is no mailbox or its stored secret can't be read."""
    secret = decrypt_password(mailbox.password_encrypted) if mailbox else None
    if mailbox is None or secret is None:
        return None
    if mailbox.provider == "microsoft":
        return SmtpAccount(
            host=mailbox.smtp_host,
            port=mailbox.smtp_port,
            username=mailbox.smtp_username,
            password="",
            token_source=_microsoft_token_source(db, mailbox, secret),
            server_assigns_id=True,
        )
    return SmtpAccount(host=mailbox.smtp_host, port=mailbox.smtp_port, username=mailbox.smtp_username, password=secret)


def imap_account(db: Session, mailbox: Mailbox | None) -> ImapAccount | None:
    secret = decrypt_password(mailbox.password_encrypted) if mailbox else None
    if mailbox is None or secret is None or not mailbox.imap_host:
        return None
    token_source = _microsoft_token_source(db, mailbox, secret) if mailbox.provider == "microsoft" else None
    return ImapAccount(
        host=mailbox.imap_host,
        port=mailbox.imap_port,
        username=mailbox.smtp_username,
        password="" if token_source else secret,
        token_source=token_source,
    )
