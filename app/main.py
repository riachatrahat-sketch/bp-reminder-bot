"""BP Reminder Bot - Phases 2-4: text + voice reminders, sent on time.

GET  /                health check (light)
GET  /tick            sends due reminders; pinged every minute by cron-job.org
GET  /status          database, Gemini models, scheduler state
GET  /admin/language  set the reply language of one number (protected)
GET  /webhook         Meta's one-time verification handshake
POST /webhook         Meta sends every incoming WhatsApp message here
"""

import asyncio
import logging
from collections import deque
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from . import admin, ai, billing, config, db, pages, reminders, scheduler, whatsapp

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
    try:
        await db.migrate()
    except Exception as exc:
        log.error("Database migration failed: %s", exc)
    task = asyncio.create_task(scheduler.loop())
    yield
    task.cancel()


app = FastAPI(title="BP Reminder Bot", lifespan=lifespan)

# Meta may deliver the same message more than once. Remember recent IDs
# so we never answer twice. (In memory is fine for Phase 1.)
_seen_ids: deque[str] = deque(maxlen=500)


@app.api_route("/", methods=["GET", "HEAD"])
async def health():
    missing = config.missing_settings()
    return {"status": "ok" if not missing else "missing settings", "missing": missing}


@app.api_route("/tick", methods=["GET", "HEAD"])
async def tick():
    """Called every minute by an external cron (cron-job.org). Public on purpose:
    it can only send reminders that are already due, so it needs no secret."""
    return await scheduler.run_due()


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
        "default_language": config.BOT_LANGUAGE,
        "scheduler_last_run": scheduler.last_run,
        "reminders": await _safe_counts(),
        "now_dhaka": reminders.now_dhaka().isoformat(timespec="seconds"),
    }


async def _safe_counts():
    try:
        return await db.counts()
    except Exception as exc:
        return f"error: {type(exc).__name__}"


@app.get("/admin/language")
async def admin_language(key: str = "", phone: str = "", lang: str = ""):
    """Set which language the bot uses for ONE number.
      /admin/language?key=<verify token>&phone=8801XXXXXXXXX            -> show
      /admin/language?key=<verify token>&phone=8801XXXXXXXXX&lang=bn    -> Bangla
      /admin/language?key=<verify token>&phone=8801XXXXXXXXX&lang=en    -> English
      /admin/language?key=<verify token>&phone=8801XXXXXXXXX&lang=default -> back to default
    The user's own messages can never change this."""
    if not config.WHATSAPP_VERIFY_TOKEN or key != config.WHATSAPP_VERIFY_TOKEN:
        return Response(status_code=403)
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) < 8:
        return {"error": "phone must be the full number with country code, e.g. 8801XXXXXXXXX"}
    if not lang:
        user = await db.get_user(digits)
        return {"user": user, "default_language": config.BOT_LANGUAGE,
                "effective_language": reminders.reply_language(user["language"] if user else None)}
    if lang not in ("en", "bn", "default"):
        return {"error": "lang must be en, bn or default"}
    user = await db.set_language(digits, None if lang == "default" else lang)
    return {"user": user, "effective_language": reminders.reply_language(user["language"])}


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


# --- Admin Dashboard (web) ---

def _ip(request: Request) -> str:
    # Render puts the visitor's IP first in X-Forwarded-For.
    return (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or "?"


def _is_admin(request: Request) -> bool:
    return admin.session_ok(request.cookies.get(admin.COOKIE))


def _to_admin(flash: str = "", tab: str = "") -> RedirectResponse:
    q = "&".join(x for x in (f"tab={tab}" if tab else "", f"flash={flash}" if flash else "") if x)
    return RedirectResponse("/admin" + ("?" + q if q else ""), status_code=303)


@app.get("/admin", response_class=HTMLResponse)
async def admin_home(request: Request, tab: str = "payments", flash: str = ""):
    if not _is_admin(request):
        return HTMLResponse(admin.login_page())
    return HTMLResponse(await admin.dashboard(tab, flash))


@app.post("/admin/login")
async def admin_login(request: Request):
    ip = _ip(request)
    if admin.too_many_attempts(ip):
        return HTMLResponse(admin.login_page("Too many wrong tries. Wait 15 minutes."), status_code=429)
    password = admin.form(await request.body()).get("password", "")
    if not admin.check_password(ip, password):
        log.warning("Wrong admin password from %s", ip)
        return HTMLResponse(admin.login_page("Wrong password."), status_code=401)
    resp = _to_admin()
    resp.set_cookie(admin.COOKIE, admin.make_session(), max_age=admin.SESSION_SECONDS,
                    httponly=True, secure=True, samesite="strict")
    return resp


@app.post("/admin/logout")
async def admin_logout():
    resp = RedirectResponse("/admin", status_code=303)
    resp.delete_cookie(admin.COOKIE)
    return resp


@app.get("/admin/api/summary")
async def admin_summary(request: Request):
    """Polled by the open dashboard every 20 s (pending count, newest id, overdue)."""
    if not _is_admin(request):
        return Response(status_code=403)
    return await db.pending_summary()


@app.get("/admin/payments/{payment_id}/image")
async def admin_payment_image(request: Request, payment_id: int):
    if not _is_admin(request):
        return Response(status_code=403)
    found = await db.payment_image(payment_id)
    if not found:
        return Response(status_code=404)
    data, mime = found
    return Response(content=data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@app.post("/admin/payments/{payment_id}/{action}")
async def admin_decide(request: Request, payment_id: int, action: str):
    if not _is_admin(request):
        return Response(status_code=403)
    if action not in ("approve", "reject"):
        return Response(status_code=404)
    reason = admin.form(await request.body()).get("reason") if action == "reject" else None
    result = await billing.decide(payment_id, action == "approve", "dashboard", reason)
    if result is None:
        return _to_admin("already")
    if not result["user_told"]:
        return _to_admin("not_told")
    return _to_admin("approved" if action == "approve" else "rejected")


@app.post("/admin/users/{phone}/language")
async def admin_user_language(request: Request, phone: str):
    if not _is_admin(request):
        return Response(status_code=403)
    lang = admin.form(await request.body()).get("lang", "")
    if lang not in ("en", "bn"):
        return Response(status_code=400)
    await db.set_language(phone.strip().lstrip("+"), lang)
    return _to_admin("lang", "users")


@app.get("/start", response_class=HTMLResponse)
async def start_page():
    """Public landing page with the "Start free on WhatsApp" button."""
    return pages.landing_html()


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
    if not sender:
        log.warning("Message %s has neither 'from' nor 'from_user_id'; keys=%s",
                    msg.get("id"), sorted(msg.keys()))
        return
    try:
        user = await db.touch_user(sender, msg.get("_name"))
        lang = reminders.reply_language(user["language"])
    except Exception:
        log.exception("Could not save user %s", sender)
        await whatsapp.send_text(sender, reminders.t(config.BOT_LANGUAGE, "sorry"))
        return

    just_welcomed = False
    if not user["welcomed"]:
        # First message ever from this number: greet by WhatsApp profile name
        # and say that the free trial has started.
        welcome = reminders.welcome(lang, user["name"])
        note = billing.trial_note(user, lang)
        result = await whatsapp.send_text(sender, welcome + ("\n\n" + note if note else ""))
        if result.ok:
            just_welcomed = True
            try:
                await db.mark_welcomed(sender)
            except Exception:
                log.exception("Could not mark %s as welcomed", sender)

    try:
        if kind == "text":
            text = msg.get("text", {}).get("body", "")
            log.info("Text from %s: %r", sender, text)
            command_reply = await billing.handle_command(user, text, lang)
            if command_reply is not None:
                if command_reply:
                    await whatsapp.send_text(sender, command_reply)
                return
            await _reply_to_text(user, text, lang, just_welcomed)
        elif kind == "audio":
            if not billing.can_create(user):
                await whatsapp.send_text(sender, billing.blocked_message(user, lang))
                return
            await _handle_voice(user, msg.get("audio", {}) or {}, lang, just_welcomed)
        elif kind == "image":
            await whatsapp.send_text(
                sender, await billing.handle_screenshot(user, msg.get("image", {}) or {}, lang)
            )
        elif kind == "interactive" and (msg.get("interactive") or {}).get("type") == "button_reply":
            button_id = (msg["interactive"].get("button_reply") or {}).get("id", "")
            log.info("Button from %s: %s", sender, button_id)
            await _handle_button(user, button_id, lang)
        else:
            log.info("Message type %s from %s (not handled)", kind, sender)
            await whatsapp.send_text(sender, reminders.t(lang, "unsupported"))
    except Exception:
        log.exception("Failed to handle %s message from %s", kind, sender)
        await whatsapp.send_text(sender, reminders.t(lang, "sorry"))


async def _handle_button(user: dict, button_id: str, lang: str) -> None:
    sender = user["phone"]
    if button_id.startswith("pay:"):
        reply = await billing.handle_admin_button(sender, button_id, lang)
    elif button_id.startswith("fu:") and not button_id.startswith("fu:done:") and not billing.can_create(user):
        # Snoozing creates a new reminder, so it needs an active trial/plan.
        reply = billing.blocked_message(user, lang)
    else:
        reply = await reminders.handle_button(sender, button_id, lang)
    await whatsapp.send_text(sender, reply or reminders.t(lang, "help"))


async def _reply_to_text(user: dict, text: str, lang: str, just_welcomed: bool = False) -> None:
    sender = user["phone"]
    if not billing.can_create(user):
        await whatsapp.send_text(sender, billing.blocked_message(user, lang))
        return
    try:
        reply = await reminders.handle_text(sender, text, lang, just_welcomed)
    except Exception:
        log.exception("Failed to handle text from %s", sender)
        reply = reminders.t(lang, "sorry")
    if reply and reply.startswith(reminders.INTENT_PREFIX):
        intent = reply.removeprefix(reminders.INTENT_PREFIX)
        reply = billing.subscribe_message(lang, user) if intent == "subscribe" else billing.status_text(user, lang)
    elif reply and reply.startswith("✅"):
        reply += billing.ends_soon_note(user, lang)
    if reply:
        await whatsapp.send_text(sender, reply)


async def _handle_voice(user: dict, audio: dict, lang: str, just_welcomed: bool = False) -> None:
    """Phase 4: voice note -> download from Meta -> Gemini transcript ->
    show the transcript to the user -> same flow as a text message."""
    sender = user["phone"]
    media_id = audio.get("id", "")
    log.info("Voice from %s (media %s, %s)", sender, media_id, audio.get("mime_type"))
    try:
        data, mime = await whatsapp.download_media(media_id, config.MAX_AUDIO_BYTES)
    except whatsapp.MediaError as exc:
        log.error("Voice download failed for %s: %s", sender, exc)
        key = "voice_too_long" if str(exc).startswith("too_big") else "voice_failed"
        await whatsapp.send_text(sender, reminders.t(lang, key))
        return

    try:
        transcript = await ai.transcribe(data, mime)
    except ai.AIError as exc:
        log.error("Voice transcription failed for %s: %s", sender, exc)
        await whatsapp.send_text(sender, reminders.t(lang, "voice_failed"))
        return

    log.info("Voice transcript from %s (%d bytes): %r", sender, len(data), transcript)
    if not transcript:
        await whatsapp.send_text(sender, reminders.t(lang, "voice_empty"))
        return

    # Echo first, so the user can see what was understood before it is saved.
    await whatsapp.send_text(sender, reminders.t(lang, "voice_heard", text=transcript))
    await _reply_to_text(user, transcript, lang, just_welcomed)
