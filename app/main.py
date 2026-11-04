"""BP Reminder Bot - Phase 1: echo bot.

GET  /          health check (also used later by the cron ping)
GET  /webhook   Meta's one-time verification handshake
POST /webhook   Meta sends every incoming WhatsApp message here
"""

import logging
from collections import deque

from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import config, pages, whatsapp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("bot")

app = FastAPI(title="BP Reminder Bot")

# Meta may deliver the same message more than once. Remember recent IDs
# so we never answer twice. (In memory is fine for Phase 1.)
_seen_ids: deque[str] = deque(maxlen=500)


@app.api_route("/", methods=["GET", "HEAD"])
async def health():
    missing = config.missing_settings()
    return {"status": "ok" if not missing else "missing settings", "missing": missing}


@app.get("/privacy", response_class=HTMLResponse)
async def privacy():
    return pages.PRIVACY_HTML


@app.get("/data-deletion", response_class=HTMLResponse)
async def data_deletion():
    return pages.DATA_DELETION_HTML


@app.get("/webhook")
async def verify_webhook(request: Request):
    """Meta calls this once when you save the webhook URL.
    It sends hub.mode, hub.verify_token and hub.challenge.
    If the token matches ours, we must reply with the challenge as plain text."""
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge", "")
    if mode == "subscribe" and config.WHATSAPP_VERIFY_TOKEN and token == config.WHATSAPP_VERIFY_TOKEN:
        log.info("Webhook verified by Meta")
        return PlainTextResponse(challenge)
    log.warning("Webhook verification failed (mode=%s)", mode)
    return Response(status_code=403)


@app.post("/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks):
    raw = await request.body()
    if not whatsapp.signature_is_valid(raw, request.headers.get("X-Hub-Signature-256")):
        log.warning("Rejected webhook call with a bad signature")
        return Response(status_code=403)

    try:
        payload = await request.json()
    except Exception:
        return Response(status_code=400)

    for msg in whatsapp.extract_messages(payload):
        msg_id = msg.get("id", "")
        if msg_id in _seen_ids:
            continue
        _seen_ids.append(msg_id)
        # Reply in the background so Meta gets its 200 OK quickly.
        background.add_task(handle_message, msg)

    return {"received": True}


async def handle_message(msg: dict) -> None:
    sender = msg.get("from", "")
    kind = msg.get("type")
    if kind == "text":
        text = msg.get("text", {}).get("body", "")
        log.info("Text from %s: %r", sender, text)
        await whatsapp.send_text(sender, text)
    else:
        log.info("Message type %s from %s (not handled yet)", kind, sender)
        await whatsapp.send_text(
            sender, "এখন শুধু লেখা message বুঝি। Voice message পরে যোগ হবে।"
        )
