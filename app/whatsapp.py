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


class SendResult:
    """Outcome of one send. error_code is Meta's error.code (e.g. 131047 =
    outside the 24-hour window), or None."""

    def __init__(self, ok: bool, data: dict | None = None,
                 error_code: int | None = None, error_text: str = ""):
        self.ok = ok
        self.data = data
        self.error_code = error_code
        self.error_text = error_text

    def __bool__(self) -> bool:
        return self.ok


async def _post(payload: dict) -> SendResult:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(_messages_url(), headers=_headers(), json=payload)
    except httpx.HTTPError as exc:
        log.error("Send failed (network): %s", type(exc).__name__)
        return SendResult(False, error_text=f"network: {type(exc).__name__}")
    if resp.status_code >= 400:
        # Meta explains the problem in the response body (error.message, error.code).
        log.error("Send failed (%s): %s", resp.status_code, resp.text[:500])
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        return SendResult(False, error_code=err.get("code"),
                          error_text=str(err.get("message") or resp.text)[:300])
    return SendResult(True, data=resp.json())


async def send_text(to: str, body: str) -> SendResult:
    """Free-form text. Only allowed inside the 24-hour customer service window
    (the user messaged us in the last 24 hours)."""
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        **_recipient(to),
        "type": "text",
        "text": {"preview_url": False, "body": body[:4096]},
    }
    return await _post(payload)


async def send_buttons(to: str, body: str, buttons: list[tuple[str, str]],
                       image_id: str | None = None) -> SendResult:
    """Interactive reply buttons (free-form, so only inside the 24-hour window).
    Max 3 buttons, title max 20 chars, id max 256 chars, body max 1024 chars.
    Docs: https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-reply-buttons-messages
    When the user taps one, a message of type "interactive" arrives with
    interactive.button_reply = {id, title}."""
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        **_recipient(to),
        "type": "interactive",
        "interactive": {
            "type": "button",
            **({"header": {"type": "image", "image": {"id": image_id}}} if image_id else {}),
            "body": {"text": body[:1024]},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": bid[:256], "title": title[:20]}}
                    for bid, title in buttons[:3]
                ]
            },
        },
    }
    return await _post(payload)


class MediaError(Exception):
    pass


async def upload_media(data: bytes, mime_type: str, filename: str = "screenshot") -> str | None:
    """POST /<PHONE_NUMBER_ID>/media (multipart: messaging_product, file, type).
    Returns the new media id (valid 30 days), or None. Images: JPEG/PNG, max 5 MB."""
    mime = (mime_type or "image/jpeg").split(";")[0].strip()
    ext = "png" if mime == "image/png" else "jpg"
    url = (f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/"
           f"{config.WHATSAPP_PHONE_NUMBER_ID}/media")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10)) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"},
                data={"messaging_product": "whatsapp", "type": mime},
                files={"file": (f"{filename}.{ext}", data, mime)},
            )
    except httpx.HTTPError as exc:
        log.error("Media upload failed (network): %s", type(exc).__name__)
        return None
    if resp.status_code >= 400:
        log.error("Media upload failed (%s): %s", resp.status_code, resp.text[:300])
        return None
    return resp.json().get("id")


async def download_media(media_id: str, max_bytes: int) -> tuple[bytes, str]:
    """Download a received voice note / file.
    Docs: https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media
      1. GET /<version>/<MEDIA_ID>  -> {url, mime_type, sha256, file_size, id}
      2. GET <url> with the same Bearer token -> the binary (URL expires after 5 minutes)
    Returns (bytes, mime_type)."""
    if not media_id:
        raise MediaError("no media id")
    info_url = f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/{media_id}"
    auth = {"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10)) as client:
            resp = await client.get(
                info_url, headers=auth,
                params={"phone_number_id": config.WHATSAPP_PHONE_NUMBER_ID},
            )
            if resp.status_code >= 400:
                log.error("Media info failed (%s): %s", resp.status_code, resp.text[:300])
                raise MediaError(f"info http_{resp.status_code}")
            info = resp.json()
            size = int(info.get("file_size") or 0)
            if size > max_bytes:
                raise MediaError(f"too_big: {size} bytes")
            media_url = info.get("url")
            if not media_url:
                raise MediaError("no url in media info")
            # The media URL itself is not logged (it is a short-lived signed link).
            file_resp = await client.get(media_url, headers=auth)
            if file_resp.status_code >= 400:
                raise MediaError(f"download http_{file_resp.status_code}")
            data = file_resp.content
    except httpx.HTTPError as exc:
        raise MediaError(f"network: {type(exc).__name__}") from exc
    if len(data) > max_bytes:
        raise MediaError(f"too_big: {len(data)} bytes")
    mime = info.get("mime_type") or file_resp.headers.get("content-type", "audio/ogg")
    return data, mime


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
        **_recipient(to),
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
            names = {}
            for c in value.get("contacts", []) or []:
                name = (c.get("profile") or {}).get("name")
                for key in (c.get("wa_id"), c.get("user_id")):
                    if key:
                        names[key] = name
            for msg in value.get("messages", []) or []:
                msg = dict(msg)
                # Users who turned on a WhatsApp *username* may arrive without
                # "from" (their phone number is hidden). Then "from_user_id" (a
                # business-scoped user ID, BSUID, e.g. "BD.1234...") identifies them.
                # Docs: https://developers.facebook.com/documentation/business-messaging/whatsapp/business-scoped-user-ids
                if not msg.get("from") and msg.get("from_user_id"):
                    msg["from"] = msg["from_user_id"]
                    log.info("Message without phone number; using BSUID %s", msg["from"])
                msg["_name"] = names.get(msg.get("from"))
                found.append(msg)
    return found


def is_phone(user_key: str) -> bool:
    return user_key.isdigit()


def display(user_key: str) -> str:
    """+8801... for phone numbers, the BSUID as-is otherwise."""
    return f"+{user_key}" if is_phone(user_key) else user_key


def _recipient(to: str) -> dict:
    """Phone numbers go in "to"; a BSUID must go in "recipient" (never in "to")."""
    return {"to": to} if is_phone(to) else {"recipient": to}


def summarize(payload: dict) -> str:
    """Short, safe description of a webhook call for the logs."""
    out = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            n_msg = len(value.get("messages", []) or [])
            statuses = []
            for s in value.get("statuses", []) or []:
                label = str(s.get("status"))
                # A "failed" status carries the reason (e.g. 131047 = outside 24h window).
                codes = [str(e.get("code")) for e in s.get("errors", []) or []]
                if codes:
                    label += "(" + ",".join(codes) + ")"
                statuses.append(label)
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
