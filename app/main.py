"""BP Reminder Bot - Phase 2: text reminders.

GET  /          health check (light; also used later by the cron ping)
GET  /status    checks the database and shows which Gemini models are used
GET  /webhook   Meta's one-time verification handshake
POST /webhook   Meta sends every incoming WhatsApp message here
"""

import logging
from collections import deque
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import ai, config, db, pages, reminders, whatsapp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("bot")
# httpx logs every request URL at INFO level; keep it quiet so nothing secret
# can ever appear in the logs.
logging.getLogger("httpx").setLevel(logging.WARNING)


class _HideQueryStrings(logging.Filter):
    """uvicorn's access log prints the full URL, including ?key=... secrets.
    Cut everything after '?' before it is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            args = list(record.args)
            if isinstance(args[2], str) and "?" in args[2]:
                args[2] = args[2].split("?", 1)[0] + "?…"
                record.args = tuple(args)
        return True


logging.getLogger("uvicorn.access").addFilter(_HideQueryStrings())

@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await ai.choose_models()
    except Exception as exc:  # the bot still starts; it retries on the first message
        log.error("Could not list Gemini models at startup: %s", exc)
    yield


app = FastAPI(title="BP Reminder Bot", lifespan=lifespan)

# Meta may deliver the same message more than once. Remember recent IDs
# so we never answer twice. (In memory is fine for Phase 1.)
_seen_ids: deque[str] = deque(maxlen=500)


@app.api_route("/", methods=["GET", "HEAD"])
async def health():
    missing = config.missing_settings()
    return {"status": "ok" if not missing else "missing settings", "missing": missing}


@app.get("/status")
async def status():
    try:
        await db.ping()
        database = "ok"
    except Exception as exc:
        detail = " ".join(str(exc).split())[:300]
        secret = db.password_in_url()
        if secret:
            detail = detail.replace(secret, "***")
        database = f"error: {type(exc).__name__}: {detail}"
    return {
        "missing": config.missing_settings(),
        "database": database,
        "database_url_shape": db.url_shape() if database != "ok" else "ok",
        "gemini_models": ai.MODELS,
        "now_dhaka": reminders.now_dhaka().isoformat(timespec="seconds"),
    }


@app.get("/admin/meta")
async def admin_meta(key: str = "", fix: int = 0):
    """Check (and with fix=1, create) the WABA -> app webhook subscription.
    Protected with WHATSAPP_VERIFY_TOKEN: /admin/meta?key=<verify token>"""
    if not config.WHATSAPP_VERIFY_TOKEN or key != config.WHATSAPP_VERIFY_TOKEN:
        return Response(status_code=403)
    result = {"waba_id": config.WHATSAPP_WABA_ID}
    if fix:
        result["subscribe"] = await whatsapp.subscribe_app_to_waba()
    result["subscribed_apps"] = await whatsapp.list_subscribed_apps()
    return result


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

    log.info("Webhook call: %s", whatsapp.summarize(payload))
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
    try:
        await db.touch_user(sender, msg.get("_name"))
    except Exception:
        log.exception("Could not save user %s", sender)
        await whatsapp.send_text(sender, "দুঃখিত, এখন একটু সমস্যা হচ্ছে। একটু পরে আবার লিখুন।")
        return

    if kind == "text":
        text = msg.get("text", {}).get("body", "")
        log.info("Text from %s: %r", sender, text)
        try:
            reply = await reminders.handle_text(sender, text)
        except Exception:
            log.exception("Failed to handle text from %s", sender)
            reply = "দুঃখিত, এখন একটু সমস্যা হচ্ছে। একটু পরে আবার লিখুন।"
        await whatsapp.send_text(sender, reply)
    else:
        log.info("Message type %s from %s (not handled yet)", kind, sender)
        await whatsapp.send_text(
            sender, "এখন শুধু লেখা message বুঝি। Voice message পরে যোগ হবে।"
        )
