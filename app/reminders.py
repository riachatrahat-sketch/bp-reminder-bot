"""Phase 2: turn a text message into a saved reminder (or ask one question)."""

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import ai, config, db

log = logging.getLogger("bot.reminders")

DHAKA = ZoneInfo(config.APP_TIMEZONE)

BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
BN_MONTHS = ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই",
             "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"]
BN_DAYS = ["সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার"]


def now_dhaka() -> datetime:
    return datetime.now(DHAKA)


def format_time(dt_utc: datetime, language: str) -> str:
    local = dt_utc.astimezone(DHAKA)
    if language == "bn":
        h = local.hour
        if 4 <= h < 12:
            part = "সকাল"
        elif 12 <= h < 15:
            part = "দুপুর"
        elif 15 <= h < 18:
            part = "বিকাল"
        elif 18 <= h < 20:
            part = "সন্ধ্যা"
        else:
            part = "রাত"
        h12 = h % 12 or 12
        text = (f"{BN_DAYS[local.weekday()]}, {local.day} {BN_MONTHS[local.month - 1]}, "
                f"{part} {h12}:{local.minute:02d}")
        return text.translate(BN_DIGITS)
    return local.strftime("%a, %d %b %Y, %I:%M %p").replace(" 0", " ")


# Every user-facing text, in the two reply languages. Default is English
# (config.BOT_LANGUAGE); Bangla only for numbers switched from our side.
TEXTS = {
    "en": {
        "help": ("I keep reminders for you 🙂 Send a text or a voice message, e.g.\n"
                 "• \"remind me in 2 hours to call mom\"\n"
                 "• \"kal shokal 8tay exam\"\n"
                 "• \"Tuition Media র reminder দিবা দুই ঘণ্টা পরে\"\n\n"
                 "Type *status* to see your plan, *pay* to subscribe."),
        "welcome": ("Hi {name}! 👋 Welcome to *{bot}* by BusinessPartner.Live.\n\n"
                    "I'm your WhatsApp reminder assistant. Tell me what to remember and when, "
                    "by text or voice, and I'll message you at the right time. ⏰\n\n"
                    "Try: \"remind me in 30 minutes to drink water\""),
        "sorry": "Sorry, something went wrong on my side. Please try again in a moment.",
        "past": "That time has already passed. When should I remind you?",
        "set": "✅ Reminder set\n📝 {task}\n🕒 {when}",
        "far": ("ℹ️ Test phase: a reminder more than 24 hours away may not reach you "
                "unless you send me any message during the 24 hours before it."),
        "reminder": "⏰ Reminder: *{task}*\n\nDone, or do you need more time? 👇",
        "late": "⏰ Reminder (was due {when}): *{task}*\n\nDone, or do you need more time? 👇",
        "btn_done": "✅ Done",
        "btn_1h": "⏰ 1 hour later",
        "btn_tomorrow": "📅 Tomorrow",
        "done": "🎉 Great job! Marked *{task}* as done.",
        "snoozed": "👍 OK! I'll remind you again.\n📝 {task}\n🕒 {when}",
        "already": "This reminder has already been answered.",
        "voice_heard": "🎤 I heard: \"{text}\"",
        "voice_empty": "🎤 Sorry, I couldn't hear any words in that voice message. Please try again or type it.",
        "voice_failed": "🎤 Sorry, I couldn't process that voice message. Please try again or type it.",
        "voice_too_long": "🎤 That voice message is too long. Please keep it short (under a minute).",
        "unsupported": "I understand text and voice messages (and payment screenshots), for now.",
    },
    "bn": {
        "help": ("আমি আপনার রিমাইন্ডার রাখি 🙂 লিখে বা voice message-এ বলুন, যেমন:\n"
                 "• \"কাল সকাল ৮টায় exam\"\n"
                 "• \"২ ঘণ্টা পরে আম্মুকে ফোন\"\n\n"
                 "আপনার plan দেখতে *status*, subscribe করতে *pay* লিখুন।"),
        "welcome": ("হাই {name}! 👋 *{bot}*-এ স্বাগতম, BusinessPartner.Live-এর পক্ষ থেকে।\n\n"
                    "আমি আপনার WhatsApp রিমাইন্ডার সহকারী। কী মনে রাখতে হবে আর কখন, লিখে বা voice-এ "
                    "বলুন, ঠিক সময়ে আমি মনে করিয়ে দেব। ⏰\n\n"
                    "যেমন বলুন: \"৩০ মিনিট পরে পানি খাওয়ার কথা মনে করিয়ে দিও\""),
        "sorry": "দুঃখিত, আমার দিকে একটু সমস্যা হচ্ছে। একটু পরে আবার চেষ্টা করুন।",
        "past": "এই সময়টা পার হয়ে গেছে। ভবিষ্যতের কোন সময়ে মনে করাব?",
        "set": "✅ রিমাইন্ডার সেট হয়েছে\n📝 {task}\n🕒 {when}",
        "far": ("ℹ️ পরীক্ষার সময়: ২৪ ঘণ্টার বেশি পরের রিমাইন্ডার না-ও আসতে পারে, যদি না "
                "রিমাইন্ডারের আগের ২৪ ঘণ্টার মধ্যে আমাকে যেকোনো একটা message দেন।"),
        "reminder": "⏰ মনে করিয়ে দিচ্ছি: *{task}*\n\nহয়ে গেছে, নাকি আরও সময় লাগবে? 👇",
        "late": "⏰ মনে করিয়ে দিচ্ছি ({when}-এর): *{task}*\n\nহয়ে গেছে, নাকি আরও সময় লাগবে? 👇",
        "btn_done": "✅ হয়ে গেছে",
        "btn_1h": "⏰ ১ ঘণ্টা পরে",
        "btn_tomorrow": "📅 আগামীকাল",
        "done": "🎉 দারুণ! *{task}* সম্পন্ন হিসেবে রাখলাম।",
        "snoozed": "👍 ঠিক আছে! আবার মনে করিয়ে দেব।\n📝 {task}\n🕒 {when}",
        "already": "এই রিমাইন্ডারের উত্তর আগেই দেওয়া হয়েছে।",
        "voice_heard": "🎤 শুনলাম: \"{text}\"",
        "voice_empty": "🎤 দুঃখিত, voice message-এ কোনো কথা বুঝতে পারিনি। আবার বলুন বা লিখে পাঠান।",
        "voice_failed": "🎤 দুঃখিত, voice message-টা প্রসেস করতে পারিনি। আবার বলুন বা লিখে পাঠান।",
        "voice_too_long": "🎤 Voice message-টা অনেক লম্বা। এক মিনিটের কম রাখুন।",
        "unsupported": "এখন লেখা, voice message আর payment screenshot বুঝি।",
    },
}


# handle_text returns INTENT_PREFIX + "subscribe" / "status" for billing questions.
INTENT_PREFIX = "__intent__:"


def reply_language(user_language: str | None) -> str:
    """The language set for this number from our side, else the default."""
    return user_language if user_language in TEXTS else config.BOT_LANGUAGE


def t(language: str, key: str, **kwargs) -> str:
    text = TEXTS.get(language, TEXTS["en"])[key]
    return text.format(**kwargs) if kwargs else text


def _confirmation(task: str, when_utc: datetime, language: str) -> str:
    msg = t(language, "set", task=task, when=format_time(when_utc, language))
    if when_utc - datetime.now(timezone.utc) > timedelta(hours=24):
        msg += "\n\n" + t(language, "far")
    return msg


async def handle_text(phone: str, text: str, lang: str = "en", just_welcomed: bool = False) -> str | None:
    """Returns the reply to send to the user, in `lang` (never the user's own choice)."""
    convo = await db.get_conversation(phone)
    full_text = text
    if convo:
        # The user is answering our question: combine with the original request.
        full_text = (f"{convo['pending_text']}\n"
                     f"(Question asked: {convo['question']})\n"
                     f"(User's answer: {text})")

    try:
        result = await ai.parse_reminder(full_text, now_dhaka(), lang)
    except ai.AIError as exc:
        log.error("AI failed for %s: %s", phone, exc)
        return t(lang, "sorry")

    log.info("AI result for %s: %s", phone, {k: v for k, v in result.items() if k != "_model"})
    # Questions about buying / the user's plan are answered by billing (main.py).
    if result.get("intent") in ("subscribe", "status"):
        return INTENT_PREFIX + result["intent"]

    if result.get("intent") == "other" and not convo:
        # A new user saying "hi" already got the welcome message; no second reply.
        return None if just_welcomed else t(lang, "help")

    if result.get("needs_clarification"):
        question = (result.get("clarification_question") or "").strip() or t(lang, "past")
        await db.save_conversation(phone, full_text if not convo else convo["pending_text"], question)
        return question

    task = (result.get("task") or "").strip()
    raw_time = result.get("remind_at")
    try:
        when = datetime.fromisoformat(raw_time) if raw_time else None
    except (TypeError, ValueError):
        when = None
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=DHAKA)  # the model was asked for Dhaka time

    if not task or when is None:
        question = (result.get("clarification_question") or "").strip() or t(lang, "help")
        await db.save_conversation(phone, full_text if not convo else convo["pending_text"], question)
        return question

    when_utc = when.astimezone(timezone.utc)
    if when_utc < datetime.now(timezone.utc) - timedelta(minutes=1):
        await db.save_conversation(phone, full_text if not convo else convo["pending_text"], t(lang, "past"))
        return t(lang, "past")

    reminder_id = await db.create_reminder(phone, task, when_utc, text if not convo else full_text)
    await db.clear_conversation(phone)
    log.info("Saved reminder %s for %s at %s UTC", reminder_id, phone, when_utc.isoformat())
    return _confirmation(task, when_utc, lang)


# --- Follow-up buttons (sent with every reminder) ---

FOLLOWUP_ACTIONS = ("done", "snooze_1h", "tomorrow")


def followup_buttons(reminder_id: int, language: str) -> list[tuple[str, str]]:
    """Button ids look like "fu:snooze_1h:42" so we know what and which reminder."""
    return [
        (f"fu:done:{reminder_id}", t(language, "btn_done")),
        (f"fu:snooze_1h:{reminder_id}", t(language, "btn_1h")),
        (f"fu:tomorrow:{reminder_id}", t(language, "btn_tomorrow")),
    ]


async def handle_button(phone: str, button_id: str, lang: str) -> str | None:
    """Returns the reply, or None if the button is not ours."""
    parts = button_id.split(":")
    if len(parts) != 3 or parts[0] != "fu" or parts[1] not in FOLLOWUP_ACTIONS or not parts[2].isdigit():
        return None
    action, reminder_id = parts[1], int(parts[2])

    row = await db.record_followup(reminder_id, phone, action)
    if row is None:
        return t(lang, "already")
    task = row["task"]
    if action == "done":
        log.info("Reminder %s marked done by %s", reminder_id, phone)
        return t(lang, "done", task=task)

    now = datetime.now(timezone.utc)
    if action == "snooze_1h":
        when_utc = now + timedelta(hours=1)
    else:
        # Same clock time tomorrow; if that is already close/past (the reminder
        # came late), 24 hours from now instead.
        when_utc = row["remind_at_utc"] + timedelta(days=1)
        if when_utc < now + timedelta(minutes=5):
            when_utc = now + timedelta(days=1)
    new_id = await db.create_reminder(phone, task, when_utc, f"[{action} of reminder {reminder_id}]")
    log.info("Reminder %s -> %s: new reminder %s at %s UTC", reminder_id, action, new_id, when_utc.isoformat())
    return t(lang, "snoozed", task=task, when=format_time(when_utc, lang))


def welcome(language: str, name: str | None) -> str:
    first = (name or "").strip().split(" ")[0] if name else ""
    fallback = "there" if language == "en" else ""
    return t(language, "welcome", name=first or fallback, bot=config.BOT_NAME).replace("হাই !", "হাই!")
