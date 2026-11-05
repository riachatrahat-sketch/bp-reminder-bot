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
                 "• \"Tuition Media র reminder দিবা দুই ঘণ্টা পরে\""),
        "sorry": "Sorry, something went wrong on my side. Please try again in a moment.",
        "past": "That time has already passed. When should I remind you?",
        "set": "✅ Reminder set\n📝 {task}\n🕒 {when}",
        "far": ("ℹ️ Test phase: a reminder more than 24 hours away may not reach you "
                "unless you send me any message during the 24 hours before it."),
        "reminder": "⏰ Reminder: {task}",
        "late": "⏰ Reminder (was due {when}): {task}",
        "voice_heard": "🎤 I heard: \"{text}\"",
        "voice_empty": "🎤 Sorry, I couldn't hear any words in that voice message. Please try again or type it.",
        "voice_failed": "🎤 Sorry, I couldn't process that voice message. Please try again or type it.",
        "voice_too_long": "🎤 That voice message is too long. Please keep it short (under a minute).",
        "unsupported": "I understand text and voice messages only, for now.",
    },
    "bn": {
        "help": ("আমি আপনার রিমাইন্ডার রাখি 🙂 লিখে বা voice message-এ বলুন, যেমন:\n"
                 "• \"কাল সকাল ৮টায় exam\"\n"
                 "• \"২ ঘণ্টা পরে আম্মুকে ফোন\""),
        "sorry": "দুঃখিত, আমার দিকে একটু সমস্যা হচ্ছে। একটু পরে আবার চেষ্টা করুন।",
        "past": "এই সময়টা পার হয়ে গেছে। ভবিষ্যতের কোন সময়ে মনে করাব?",
        "set": "✅ রিমাইন্ডার সেট হয়েছে\n📝 {task}\n🕒 {when}",
        "far": ("ℹ️ পরীক্ষার সময়: ২৪ ঘণ্টার বেশি পরের রিমাইন্ডার না-ও আসতে পারে, যদি না "
                "রিমাইন্ডারের আগের ২৪ ঘণ্টার মধ্যে আমাকে যেকোনো একটা message দেন।"),
        "reminder": "⏰ রিমাইন্ডার: {task}",
        "late": "⏰ রিমাইন্ডার ({when}-এর): {task}",
        "voice_heard": "🎤 শুনলাম: \"{text}\"",
        "voice_empty": "🎤 দুঃখিত, voice message-এ কোনো কথা বুঝতে পারিনি। আবার বলুন বা লিখে পাঠান।",
        "voice_failed": "🎤 দুঃখিত, voice message-টা প্রসেস করতে পারিনি। আবার বলুন বা লিখে পাঠান।",
        "voice_too_long": "🎤 Voice message-টা অনেক লম্বা। এক মিনিটের কম রাখুন।",
        "unsupported": "এখন শুধু লেখা আর voice message বুঝি।",
    },
}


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


async def handle_text(phone: str, text: str, lang: str = "en") -> str:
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
    if result.get("intent") == "other" and not convo:
        return t(lang, "help")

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
