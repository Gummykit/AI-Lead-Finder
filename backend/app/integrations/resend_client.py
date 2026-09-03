"""Real Resend transactional email API integration.

Sends a single email via Resend's REST API. Mirrors the request/response
shape and error-propagation style of app/discovery/tavily_source.py and
app/discovery/google_places_source.py, adapted to an async caller (this is
invoked directly from an async FastAPI route, not the sync mission-run background task).

Resend's real API: POST https://api.resend.com/emails, Bearer auth,
JSON body {from, to, subject, text}, returns {"id": "<message-id>"} on
success. A 200 + message id means Resend ACCEPTED the send request for
processing -- it does NOT mean the email was delivered to an inbox. With
the onboarding@resend.dev shared test sender in particular, Resend
silently drops delivery to any "to" address that isn't the API key's own
account email; the API call still returns 200 with a message id in that
case. Callers must not treat a returned id as delivery confirmation.
"""
import httpx

RESEND_SEND_URL = "https://api.resend.com/emails"


class ResendSendResult:
    def __init__(self, message_id: str):
        self.message_id = message_id


async def send_email(
    *,
    api_key: str,
    from_address: str,
    to_address: str,
    subject: str,
    text: str,
) -> ResendSendResult:
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            RESEND_SEND_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "from": from_address,
                "to": [to_address],
                "subject": subject,
                "text": text,
            },
        )
    response.raise_for_status()
    data = response.json()
    return ResendSendResult(message_id=data["id"])
