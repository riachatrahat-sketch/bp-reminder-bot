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


HELP = {
    "bn": "আমি আপনার reminder রাখি 🙂 যেমন লিখুন: \"কাল সকাল ৮টায় exam\" বা \"২ ঘণ্টা পরে ওষুধ খাওয়া\"।",
    "banglish": "Ami apnar reminder rakhi 🙂 Jemon likhun: \"kal shokal 8tay exam\" ba \"2 ghonta pore medicine\".",
    "en": "I keep reminders for you 🙂 Try: \"remind me tomorrow 8am exam\" or \"in 2 hours call mom\".",
}
SORRY = {
    "bn": "দুঃখিত, এখন বুঝতে পারছি না। একটু পরে আবার লিখুন।",
    "banglish": "Dukkhito, ekhon bujhte parchi na. Ektu pore abar likhun.",
    "en": "Sorry, I can't understand that right now. Please try again in a moment.",
}
PAST = {
    "bn": "এই সময়টা পার হয়ে গেছে। ভবিষ্যতের কোন সময়ে মনে করাব?",
    "banglish": "Ei shomoy ta par hoye geche. Kokhon mone korabo?",
    "en": "That time has already passed. When should I remind you?",
}


def _lang(result: dict) -> str:
    lang = result.get("language")
    return lang if lang in ("bn", "banglish", "en") else "bn"


def _confirmation(task: str, when_utc: datetime, language: str) -> str:
    when = format_time(when_utc, language)
    far = when_utc - datetime.now(timezone.utc) > timedelta(hours=24)
    if language == "en":
        msg = f"✅ Reminder set\n📝 {task}\n🕒 {when}"
        if far:
            msg += "\n\nℹ️ Test phase: reminders more than 24 hours away may not arrive unless you message me again within 24 hours of the reminder."
        return msg
    if language == "banglish":
        msg = f"✅ Reminder set\n📝 {task}\n🕒 {format_time(when_utc, 'en')}"
        if far:
            msg += "\n\nℹ️ Test phase: 24 ghontar beshi porer reminder ashte na-o pare, jodi na reminder-er 24 ghonta age amake kichu likhen."
        return msg
    msg = f"✅ রিমাইন্ডার সেট হয়েছে\n📝 {task}\n🕒 {when}"
    if far:
        msg += "\n\nℹ️ পরীক্ষার সময়: ২৪ ঘণ্টার বেশি পরের reminder না-ও আসতে পারে, যদি না reminder-এর আগের ২৪ ঘণ্টার মধ্যে আমাকে কিছু লেখেন।"
    return msg


async def handle_text(phone: str, text: str) -> str:
    """Returns the reply to send to the user."""
    convo = await db.get_conversation(phone)
    full_text = text
    if convo:
        # The user is answering our question: combine with the original request.
        full_text = (f"{convo['pending_text']}\n"
                     f"(Question asked: {convo['question']})\n"
                     f"(User's answer: {text})")

    try:
        result = await ai.parse_reminder(full_text, now_dhaka())
    except ai.AIError as exc:
        log.error("AI failed for %s: %s", phone, exc)
        return SORRY["bn"]

    log.info("AI result for %s: %s", phone, {k: v for k, v in result.items() if k != "_model"})
    lang = _lang(result)

    if result.get("intent") == "other" and not convo:
        return HELP[lang]

    if result.get("needs_clarification"):
        question = (result.get("clarification_question") or "").strip() or PAST[lang]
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
        question = (result.get("clarification_question") or "").strip() or HELP[lang]
        await db.save_conversation(phone, full_text if not convo else convo["pending_text"], question)
        return question

    when_utc = when.astimezone(timezone.utc)
    if when_utc < datetime.now(timezone.utc) - timedelta(minutes=1):
        await db.save_conversation(phone, full_text if not convo else convo["pending_text"], PAST[lang])
        return PAST[lang]

    reminder_id = await db.create_reminder(phone, task, when_utc, text if not convo else full_text)
    await db.clear_conversation(phone)
    log.info("Saved reminder %s for %s at %s UTC", reminder_id, phone, when_utc.isoformat())
    return _confirmation(task, when_utc, lang)
