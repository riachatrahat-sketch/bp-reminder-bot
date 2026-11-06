"""Phase 3: send reminders when they are due.

Two things call run_due():
  1. A loop inside the app, every 60 seconds (works while the server is awake).
  2. GET /tick, called every minute by a free external cron (cron-job.org).
     Render's free server sleeps after 15 minutes without web traffic; the
     ping keeps it awake and also triggers a run right away.

No duplicates: reminders are claimed in the database (pending -> sending)
with FOR UPDATE SKIP LOCKED, and only one run at a time happens in this process.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from . import db, reminders, whatsapp

log = logging.getLogger("bot.scheduler")

INTERVAL_SECONDS = 60
MAX_ATTEMPTS = 3
# Meta error codes that will not get better by retrying a minute later.
# 131047 = more than 24 hours since the user's last message (re-engagement).
# 131026 = message undeliverable. 131030 = recipient not in the test allowed list.
NO_RETRY_CODES = {131047, 131026, 131030}

_lock = asyncio.Lock()
last_run: dict = {"at": None, "sent": 0, "failed": 0, "error": None}


async def run_due() -> dict:
    if _lock.locked():
        return {"skipped": "already running"}
    async with _lock:
        sent = failed = 0
        try:
            stuck = await db.fail_stuck()
            if stuck:
                log.warning("Marked %s stuck reminder(s) as failed", stuck)
            try:
                from . import billing  # local import: billing imports reminders/whatsapp too
                await billing.review_followups()
            except Exception:
                log.exception("Payment review follow-up failed")
            due = await db.claim_due()
            for r in due:
                ok = await _send_one(r)
                sent += ok
                failed += not ok
            last_run.update(at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            sent=sent, failed=failed, error=None)
        except Exception as exc:
            log.exception("Scheduler run failed")
            last_run.update(at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            error=type(exc).__name__)
        if sent or failed:
            log.info("Scheduler: sent=%s failed=%s", sent, failed)
        return {"sent": sent, "failed": failed}


async def _send_one(r: dict) -> bool:
    lang = reminders.reply_language(r.get("language"))
    due_at = r["remind_at_utc"]
    if datetime.now(timezone.utc) - due_at > timedelta(minutes=5):
        # The server was asleep or down: say so instead of pretending it is on time.
        body = reminders.t(lang, "late", task=r["task"],
                           when=reminders.format_time(due_at, lang))
    else:
        body = reminders.t(lang, "reminder", task=r["task"])

    result = await whatsapp.send_buttons(
        r["user_phone"], body, reminders.followup_buttons(r["id"], lang)
    )
    if not result.ok and result.error_code and result.error_code not in NO_RETRY_CODES:
        # Buttons rejected for some other reason: still deliver the reminder as plain text.
        log.warning("Buttons failed for reminder %s (%s); sending plain text", r["id"], result.error_code)
        result = await whatsapp.send_text(r["user_phone"], body)
    if result.ok:
        await db.mark_sent(r["id"])
        log.info("Reminder %s sent to %s", r["id"], r["user_phone"])
        return True

    error = f"{result.error_code}: {result.error_text}" if result.error_code else result.error_text
    retry = result.error_code not in NO_RETRY_CODES and r["attempts"] < MAX_ATTEMPTS
    await db.mark_unsent(r["id"], error or "unknown", retry)
    log.warning("Reminder %s not sent (attempt %s, retry=%s): %s",
                r["id"], r["attempts"], retry, error)
    return False


async def loop() -> None:
    """Background loop started with the app."""
    while True:
        await run_due()
        await asyncio.sleep(INTERVAL_SECONDS)
