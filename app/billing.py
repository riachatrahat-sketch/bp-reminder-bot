"""Self-onboarding: free trial -> bKash payment -> screenshot -> admin approves.

Flow for a user
  1. First message ("Hi" from the website link) -> welcome + free trial starts.
  2. Trial / plan running -> everything works.
  3. Trial over -> new reminders are blocked; the bot shows how to pay.
     (Reminders already set are still delivered.)
  4. User pays with bKash and sends the screenshot in the chat.
  5. Admin numbers get the screenshot with Approve / Reject buttons.
  6. Approve -> plan active for PLAN_DAYS, user is told. Reject -> user is told.

Commands (exact words only, so "pay electricity bill tomorrow" is still a reminder):
  pay / subscribe / price / bkash ...   -> payment steps
  status / account / my plan            -> current plan
  pending (admins only)                 -> re-send screenshots waiting for review
"""

import logging
import string
from datetime import datetime, timedelta, timezone

from . import config, db, reminders, whatsapp

log = logging.getLogger("bot.billing")

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # WhatsApp image upload limit (JPEG/PNG)

PAY_WORDS = {
    "pay", "payment", "subscribe", "subscription", "plan", "price", "pricing", "bkash",
    "upgrade", "renew", "buy", "পেমেন্ট", "বিকাশ", "দাম", "প্ল্যান", "সাবস্ক্রাইব",
}
STATUS_WORDS = {"status", "account", "my plan", "my account", "স্ট্যাটাস", "অ্যাকাউন্ট"}
ADMIN_WORDS = {"pending"}

TEXTS = {
    "en": {
        "trial_started": ("🎁 Your *{days}-day free trial* has started (until {until}).\n"
                          "After that it's ৳{price}/month. Type *pay* anytime to subscribe."),
        "pay_hello": "I'm here! 👋 ",
        "pay_steps": ("Get *{bot} Pro* for ৳{price} / {plan_days} days 👇\n"
                      "🔗 {link}\n\n"
                      "1️⃣ Open bKash → *{method}*\n"
                      "2️⃣ Number: *{number}*\n"
                      "3️⃣ Amount: *৳{price}*\n"
                      "4️⃣ Send the payment *screenshot* here in this chat 📸\n\n"
                      "Already paid, but Pro isn't active yet? No worries 😊 Just send the "
                      "payment screenshot here and we'll take care of the rest. 🔑\n\n"
                      "Let's get you started! ✅"),
        "expired": ("⏳ Your {what} has ended, so I can't set new reminders right now.\n"
                    "Reminders you already set will still arrive.\n\n"),
        "what_trial": "free trial",
        "what_plan": "plan",
        "ends_soon": "ℹ️ Your {what} ends {until}. Type *pay* to keep going.",
        "status_admin": "👑 Admin number: no plan needed.",
        "status_pro": "✅ Plan: *{bot} Pro*, active until {until}.",
        "status_trial": "🎁 Plan: *Free trial*, until {until}.\nAfter that ৳{price}/month. Type *pay* to subscribe.",
        "status_expired": "⏳ Your {what} ended {until}. Type *pay* to subscribe (৳{price}/month).",
        "got_screenshot": ("📩 Got your payment screenshot, thank you!\n\n"
                           "⏳ Our team will check it and activate your access *within {hours} hours* "
                           "(by {deadline}). You'll get a confirmation right here."),
        "got_screenshot_again": ("📩 Got your new screenshot. It replaces the one you sent before, "
                                 "so we'll review this one.\n\n"
                                 "⏳ Access will be activated *within {hours} hours* (by {deadline})."),
        "under_review": ("⏳ Your payment screenshot is being reviewed (sent {since}).\n"
                         "Access will be activated *by {deadline}*. You'll get a message here, "
                         "no need to pay again. 🙏\n\n"
                         "Sent the wrong screenshot? Just send the correct one."),
        "review_delay": ("🙏 Sorry, your payment review is taking a little longer than {hours} hours. "
                         "Our team has been reminded and you'll get a message here soon. "
                         "No need to pay again."),
        "reason_line": "\nReason: {reason}",
        "screenshot_failed": "Sorry, I couldn't receive that image. Please send the screenshot again.",
        "screenshot_too_big": "That image is too large. Please send a normal screenshot (under 5 MB).",
        "approved": ("✅ Payment confirmed! *{bot} Pro* is active until {until}.\n"
                     "Thank you 🙏 Just tell me what to remember."),
        "rejected": ("❌ Sorry, we couldn't verify your payment.{reason_line}\n\n"
                     "Please check the amount (৳{price}) and number ({number}), then send the "
                     "screenshot again. Questions: info@businesspartner.live"),
        # Admin side
        "admin_new": ("💳 *New payment #{id}*\n"
                      "From: {name} ({phone})\n"
                      "Expected: ৳{price} via bKash {method} to {number}\n\n"
                      "Sent: {sent} · review by {deadline}\n\n"
                      "Check bKash for this payment, then tap a button (or use the dashboard)."),
        "admin_nudge": ("⏰ *Payment #{id} is still waiting* ({waited} h). The user was promised "
                        "access within {hours} h. Open the dashboard or type *pending*."),
        "btn_approve": "✅ Approve",
        "btn_reject": "❌ Reject",
        "admin_approved": "✅ Payment #{id} approved. {phone} is Pro until {until}.",
        "admin_rejected": "❌ Payment #{id} rejected. The user was told to try again.",
        "admin_user_not_told": "\n⚠️ Could not message the user (more than 24 h since their last message). They'll see it when they type *status*.",
        "admin_already": "Payment #{id} was already handled.",
        "admin_none_pending": "No payments waiting for review. 👍",
        "admin_only": "Only admin numbers can do that.",
    },
    "bn": {
        "trial_started": ("🎁 আপনার *{days} দিনের free trial* শুরু হয়েছে ({until} পর্যন্ত)।\n"
                          "এরপর ৳{price}/মাস। Subscribe করতে যেকোনো সময় *pay* লিখুন।"),
        "pay_hello": "আমি আছি! 👋 ",
        "pay_steps": ("*{bot} Pro* নিন, ৳{price} / {plan_days} দিন 👇\n"
                      "🔗 {link}\n\n"
                      "1️⃣ bKash খুলুন → *{method}*\n"
                      "2️⃣ নম্বর: *{number}*\n"
                      "3️⃣ টাকা: *৳{price}*\n"
                      "4️⃣ Payment-এর *screenshot* এই chat-এ পাঠান 📸\n\n"
                      "আগেই payment করেছেন, কিন্তু Pro চালু হয়নি? চিন্তা নেই 😊 Payment-এর "
                      "screenshot এখানে পাঠান, বাকিটা আমরা দেখছি। 🔑\n\n"
                      "চলুন, শুরু করা যাক! ✅"),
        "expired": ("⏳ আপনার {what} শেষ হয়ে গেছে, তাই এখন নতুন রিমাইন্ডার সেট করতে পারছি না।\n"
                    "আগে সেট করা রিমাইন্ডারগুলো ঠিকই আসবে।\n\n"),
        "what_trial": "free trial",
        "what_plan": "plan",
        "ends_soon": "ℹ️ আপনার {what} শেষ হবে {until}। চালু রাখতে *pay* লিখুন।",
        "status_admin": "👑 Admin নম্বর: plan লাগবে না।",
        "status_pro": "✅ Plan: *{bot} Pro*, {until} পর্যন্ত চালু।",
        "status_trial": "🎁 Plan: *Free trial*, {until} পর্যন্ত।\nএরপর ৳{price}/মাস। Subscribe করতে *pay* লিখুন।",
        "status_expired": "⏳ আপনার {what} শেষ হয়েছে {until}। Subscribe করতে *pay* লিখুন (৳{price}/মাস)।",
        "got_screenshot": ("📩 Payment-এর screenshot পেয়েছি, ধন্যবাদ!\n\n"
                           "⏳ আমাদের টিম যাচাই করে *{hours} ঘণ্টার মধ্যে* ({deadline}-এর মধ্যে) "
                           "access চালু করে দেবে। এখানেই confirmation পাবেন।"),
        "got_screenshot_again": ("📩 নতুন screenshot পেয়েছি। আগেরটার বদলে এটাই যাচাই করা হবে।\n\n"
                                 "⏳ *{hours} ঘণ্টার মধ্যে* ({deadline}-এর মধ্যে) access চালু হবে।"),
        "under_review": ("⏳ আপনার payment-এর screenshot যাচাই করা হচ্ছে ({since}-এ পাঠানো)।\n"
                         "*{deadline}-এর মধ্যে* access চালু হবে, এখানেই message পাবেন। "
                         "আবার টাকা পাঠানোর দরকার নেই। 🙏\n\n"
                         "ভুল screenshot পাঠিয়েছেন? সঠিকটা পাঠিয়ে দিন।"),
        "review_delay": ("🙏 দুঃখিত, আপনার payment যাচাই করতে {hours} ঘণ্টার একটু বেশি সময় লাগছে। "
                         "টিমকে মনে করিয়ে দেওয়া হয়েছে, শিগগিরই এখানে message পাবেন। "
                         "আবার টাকা পাঠানোর দরকার নেই।"),
        "reason_line": "\nকারণ: {reason}",
        "screenshot_failed": "দুঃখিত, ছবিটা নিতে পারিনি। Screenshot-টা আবার পাঠান।",
        "screenshot_too_big": "ছবিটা অনেক বড়। সাধারণ একটা screenshot পাঠান (৫ MB-এর কম)।",
        "approved": ("✅ Payment নিশ্চিত হয়েছে! *{bot} Pro* {until} পর্যন্ত চালু।\n"
                     "ধন্যবাদ 🙏 কী মনে রাখতে হবে, বলুন।"),
        "rejected": ("❌ দুঃখিত, আপনার payment যাচাই করতে পারিনি।{reason_line}\n\n"
                     "টাকার পরিমাণ (৳{price}) আর নম্বর ({number}) মিলিয়ে screenshot আবার পাঠান। "
                     "প্রশ্ন থাকলে: info@businesspartner.live"),
        "admin_new": ("💳 *নতুন payment #{id}*\n"
                      "পাঠিয়েছেন: {name} ({phone})\n"
                      "আসার কথা: ৳{price}, bKash {method}, {number}-এ\n\n"
                      "পাঠানো: {sent} · যাচাই করতে হবে {deadline}-এর মধ্যে\n\n"
                      "bKash-এ মিলিয়ে দেখে button চাপুন (বা dashboard থেকে)।"),
        "admin_nudge": ("⏰ *Payment #{id} এখনো অপেক্ষায়* ({waited} ঘণ্টা)। User-কে {hours} ঘণ্টার মধ্যে "
                        "access দেওয়ার কথা বলা হয়েছে। Dashboard খুলুন বা *pending* লিখুন।"),
        "btn_approve": "✅ Approve",
        "btn_reject": "❌ Reject",
        "admin_approved": "✅ Payment #{id} approve হয়েছে। {phone} এখন {until} পর্যন্ত Pro।",
        "admin_rejected": "❌ Payment #{id} reject হয়েছে। User-কে আবার পাঠাতে বলা হয়েছে।",
        "admin_user_not_told": "\n⚠️ User-কে message পাঠানো যায়নি (শেষ message ২৪ ঘণ্টার বেশি আগে)। *status* লিখলে সে দেখতে পাবে।",
        "admin_already": "Payment #{id} আগেই handle করা হয়েছে।",
        "admin_none_pending": "Review-এর জন্য কোনো payment অপেক্ষায় নেই। 👍",
        "admin_only": "এটা শুধু admin নম্বর থেকে করা যায়।",
    },
}


def t(lang: str, key: str, **kw) -> str:
    base = {
        "bot": config.BOT_NAME, "price": config.PRICE_BDT, "plan_days": config.PLAN_DAYS,
        "days": config.TRIAL_DAYS, "number": config.BKASH_NUMBER, "method": config.BKASH_METHOD,
        "link": config.SUBSCRIBE_URL, "hours": config.REVIEW_HOURS, "reason_line": "",
    }
    base.update(kw)
    return TEXTS.get(lang, TEXTS["en"])[key].format(**base)


def is_admin(phone: str) -> bool:
    return phone in config.ADMIN_PHONES


def access(user: dict) -> tuple[str, datetime | None]:
    """("admin" | "pro" | "trial" | "expired", end time in UTC)."""
    if is_admin(user.get("phone", "")):
        return "admin", None
    now = datetime.now(timezone.utc)
    paid, trial = user.get("paid_until"), user.get("trial_ends_at")
    if paid and paid > now:
        return "pro", paid
    if trial and trial > now:
        return "trial", trial
    # Expired: say which one ended last.
    return "expired", paid or trial


def _what(user: dict, lang: str) -> str:
    return t(lang, "what_plan") if user.get("paid_until") else t(lang, "what_trial")


def trial_note(user: dict, lang: str) -> str:
    """Line added to the welcome message."""
    state, until = access(user)
    if state != "trial":
        return ""
    return t(lang, "trial_started", until=reminders.format_time(until, lang))


def can_create(user: dict) -> bool:
    return access(user)[0] != "expired"


def deadline(since: datetime) -> datetime:
    return since + timedelta(hours=config.REVIEW_HOURS)


def under_review_message(user: dict, lang: str) -> str | None:
    """If this user has a screenshot waiting for review, say so instead of
    asking them to pay again (avoids paying twice)."""
    since = user.get("pending_since")
    if not since:
        return None
    return t(lang, "under_review", since=reminders.format_time(since, lang),
             deadline=reminders.format_time(deadline(since), lang))


def blocked_message(user: dict, lang: str) -> str:
    review = under_review_message(user, lang)
    if review:
        return review
    return t(lang, "expired", what=_what(user, lang)) + t(lang, "pay_steps")


def ends_soon_note(user: dict, lang: str) -> str:
    """Added under a reminder confirmation when the trial/plan ends within 24 h."""
    state, until = access(user)
    if state in ("trial", "pro") and until - datetime.now(timezone.utc) < timedelta(hours=24):
        return "\n\n" + t(lang, "ends_soon", what=_what(user, lang),
                          until=reminders.format_time(until, lang))
    return ""


def _normalize(text: str) -> str:
    text = text.strip().lower().lstrip("/")
    return text.strip(string.punctuation + " ।")


async def handle_command(user: dict, text: str, lang: str) -> str | None:
    """Returns a reply if the message is a command, else None."""
    word = _normalize(text)
    if word in PAY_WORDS:
        return subscribe_message(lang, user)
    if word in STATUS_WORDS:
        return status_text(user, lang)
    if word in ADMIN_WORDS and is_admin(user["phone"]):
        ids = await db.pending_payment_ids()
        if not ids:
            return t(lang, "admin_none_pending")
        for pid in ids:
            await notify_admin(pid, only=user["phone"])
        return ""  # the screenshots themselves are the reply
    return None


def subscribe_message(lang: str, user: dict | None = None) -> str:
    """Reply when someone wants to buy (typed "pay" or asked in their own words).
    If their screenshot is already waiting, tell them that instead."""
    review = under_review_message(user or {}, lang)
    if review:
        return review
    return t(lang, "pay_hello") + t(lang, "pay_steps")


def status_text(user: dict, lang: str) -> str:
    state, until = access(user)
    when = reminders.format_time(until, lang) if until else ""
    review = under_review_message(user, lang)
    extra = "\n\n" + review if review else ""
    if state == "admin":
        return t(lang, "status_admin")
    if state == "pro":
        return t(lang, "status_pro", until=when) + extra
    if state == "trial":
        return t(lang, "status_trial", until=when) + extra
    if review:
        return review
    return t(lang, "status_expired", what=_what(user, lang), until=when)


async def handle_screenshot(user: dict, image: dict, lang: str) -> str:
    """Any image a user sends is treated as a payment screenshot."""
    phone = user["phone"]
    try:
        data, mime = await whatsapp.download_media(image.get("id", ""), MAX_IMAGE_BYTES)
    except whatsapp.MediaError as exc:
        log.error("Screenshot download failed for %s: %s", phone, exc)
        key = "screenshot_too_big" if str(exc).startswith("too_big") else "screenshot_failed"
        return t(lang, key)
    payment_id, replaced = await db.create_payment(phone, config.PRICE_BDT, data, mime)
    log.info("Payment #%s screenshot from %s (%d bytes, replaced %s)", payment_id, phone, len(data), replaced)
    await notify_admin(payment_id)
    due = reminders.format_time(deadline(datetime.now(timezone.utc)), lang)
    return t(lang, "got_screenshot_again" if replaced else "got_screenshot", deadline=due)


async def notify_admin(payment_id: int, only: str | None = None) -> None:
    """Send the screenshot to the admin number(s) with Approve / Reject buttons.
    Free-form message: works only if the admin messaged the bot in the last 24 h.
    If it fails, the admin can type "pending" later to get it again."""
    p = await db.get_payment(payment_id)
    if not p or p["status"] != "pending":
        return
    media_id = await whatsapp.upload_media(bytes(p["image"]), p["image_mime"], f"payment-{payment_id}")
    for admin in ([only] if only else sorted(config.ADMIN_PHONES)):
        admin_user = await db.get_user(admin)
        lang = reminders.reply_language(admin_user["language"] if admin_user else None)
        body = t(lang, "admin_new", id=payment_id, name=p["name"] or "Unknown",
                 phone=whatsapp.display(p["user_phone"]), price=p["amount_bdt"],
                 sent=reminders.format_time(p["created_at"], lang),
                 deadline=reminders.format_time(deadline(p["created_at"]), lang))
        buttons = [(f"pay:approve:{payment_id}", t(lang, "btn_approve")),
                   (f"pay:reject:{payment_id}", t(lang, "btn_reject"))]
        result = await whatsapp.send_buttons(admin, body, buttons, image_id=media_id)
        if not result.ok:
            log.warning("Could not notify admin %s about payment #%s: %s %s",
                        admin, payment_id, result.error_code, result.error_text)


async def handle_admin_button(admin_phone: str, button_id: str, lang: str) -> str | None:
    """Button ids: pay:approve:<id> / pay:reject:<id>. Returns the reply to the admin."""
    parts = button_id.split(":")
    if len(parts) != 3 or parts[0] != "pay" or parts[1] not in ("approve", "reject") or not parts[2].isdigit():
        return None
    if not is_admin(admin_phone):
        return t(lang, "admin_only")
    payment_id, approve = int(parts[2]), parts[1] == "approve"
    result = await decide(payment_id, approve, admin_phone)
    if result is None:
        return t(lang, "admin_already", id=payment_id)
    if approve:
        reply = t(lang, "admin_approved", id=payment_id, phone=whatsapp.display(result["user_phone"]),
                  until=reminders.format_time(result["paid_until"], lang))
    else:
        reply = t(lang, "admin_rejected", id=payment_id)
    if not result["user_told"]:
        reply += t(lang, "admin_user_not_told")
    return reply


async def decide(payment_id: int, approve: bool, decided_by: str, reason: str | None = None) -> dict | None:
    """Approve or reject a payment and tell the user. Used by both the WhatsApp
    buttons and the web dashboard. Returns None if it was already handled."""
    reason = (reason or "").strip()[:300] or None
    decided = await db.decide_payment(payment_id, approve, decided_by, config.PLAN_DAYS, reason)
    if decided is None:
        return None
    user_phone = decided["user_phone"]
    customer = await db.get_user(user_phone)
    user_lang = reminders.reply_language(customer["language"] if customer else None)
    if approve:
        until_user = reminders.format_time(decided["paid_until"], user_lang)
        sent = await whatsapp.send_text(user_phone, t(user_lang, "approved", until=until_user))
    else:
        line = t(user_lang, "reason_line", reason=reason) if reason else ""
        sent = await whatsapp.send_text(user_phone, t(user_lang, "rejected", reason_line=line))
    log.info("Payment #%s %s by %s", payment_id, "approved" if approve else "rejected", decided_by)
    return {**decided, "user_told": bool(sent.ok)}


async def review_followups() -> None:
    """Run by the scheduler every minute. Keeps the 12-hour promise visible:
    - REVIEW_HOURS - 2 h after a screenshot: remind the admins once on WhatsApp.
    - REVIEW_HOURS after: tell the user once that it is taking longer."""
    nudge_after = timedelta(hours=max(config.REVIEW_HOURS - 2, 1))
    for p in await db.payments_needing_admin_nudge(nudge_after):
        waited = int((datetime.now(timezone.utc) - p["created_at"]).total_seconds() // 3600)
        for admin in sorted(config.ADMIN_PHONES):
            admin_user = await db.get_user(admin)
            lang = reminders.reply_language(admin_user["language"] if admin_user else None)
            await whatsapp.send_text(admin, t(lang, "admin_nudge", id=p["id"], waited=waited))
        log.warning("Payment #%s waiting %s h: admins nudged", p["id"], waited)
    for p in await db.payments_past_promise(config.REVIEW_HOURS):
        lang = reminders.reply_language(p["language"])
        await whatsapp.send_text(p["user_phone"], t(lang, "review_delay"))
        log.warning("Payment #%s passed %s h: user told about the delay", p["id"], config.REVIEW_HOURS)
