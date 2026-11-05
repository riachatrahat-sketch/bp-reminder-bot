"""Talking to the official Meta WhatsApp Cloud API.

Only official endpoints are used:
  POST https://graph.facebook.com/{version}/{phone-number-id}/messages
Docs: https://developers.facebook.com/docs/whatsapp/cloud-api/messages/text-messages
"""

import hashlib
import hmac
import logging

import httpx

from . import config

log = logging.getLogger("bot.whatsapp")


def _messages_url() -> str:
    return (
        f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/"
        f"{config.WHATSAPP_PHONE_NUMBER_ID}/messages"
    )


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {config.WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }


async def _post(payload: dict) -> dict | None:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(_messages_url(), headers=_headers(), json=payload)
    if resp.status_code >= 400:
        # Meta explains the problem in the response body (error.message, error.code).
        log.error("Send failed (%s): %s", resp.status_code, resp.text)
        return None
    return resp.json()


async def send_text(to: str, body: str) -> dict | None:
    """Free-form text. Only allowed inside the 24-hour customer service window
    (the user messaged us in the last 24 hours)."""
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "text",
        "text": {"preview_url": False, "body": body[:4096]},
    }
    return await _post(payload)


async def send_template(to: str, name: str, language: str, components: list | None = None) -> dict | None:
    """Template message (for reminders more than 24 hours after the user's last
    message). NOT used in Phase 1; the template must be approved by Meta first.
    Docs: https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-message-templates
    """
    template: dict = {"name": name, "language": {"code": language}}
    if components:
        template["components"] = components
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "template",
        "template": template,
    }
    return await _post(payload)


def signature_is_valid(raw_body: bytes, signature_header: str | None) -> bool:
    """Meta signs every webhook call with the app secret (X-Hub-Signature-256).
    If no app secret is configured yet, the check is skipped."""
    if not config.META_APP_SECRET:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        config.META_APP_SECRET.encode(), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header.removeprefix("sha256="))


def extract_messages(payload: dict) -> list[dict]:
    """Pull incoming user messages out of a webhook payload.
    Status updates (sent/delivered/read) are ignored here."""
    found = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {
                c.get("wa_id"): (c.get("profile") or {}).get("name")
                for c in value.get("contacts", []) or []
            }
            for msg in value.get("messages", []) or []:
                msg = dict(msg)
                msg["_name"] = names.get(msg.get("from"))
                found.append(msg)
    return found


def summarize(payload: dict) -> str:
    """Short, safe description of a webhook call for the logs."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            n_msg = len(value.get("messages", []) or [])
            statuses = [s.get("status") for s in value.get("statuses", []) or []]
            out.append(f"field={change.get('field')} messages={n_msg} statuses={statuses}")
    return "; ".join(out) or "empty"


def _waba_url() -> str:
    return (f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/"
            f"{config.WHATSAPP_WABA_ID}/subscribed_apps")


async def list_subscribed_apps() -> dict:
    """GET /<WABA_ID>/subscribed_apps - which apps receive this WABA's webhooks.
    Docs: https://developers.facebook.com/documentation/business-messaging/whatsapp/solution-providers/manage-webhooks"""
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(_waba_url(), headers=_headers())
    return {"http_status": resp.status_code, "body": resp.json()}


async def subscribe_app_to_waba() -> dict:
    """POST /<WABA_ID>/subscribed_apps - subscribe our app to the WABA's webhooks."""
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(_waba_url(), headers=_headers())
    return {"http_status": resp.status_code, "body": resp.json()}
