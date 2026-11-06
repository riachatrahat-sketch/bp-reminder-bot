"""All settings come from environment variables (never put secrets in code).

On Render: Dashboard -> your service -> Environment.
Locally: copy .env.example to .env and fill it in (never commit .env).
"""

import os


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# --- Meta / WhatsApp Cloud API ---
# Permanent System User token (Phase 0, step 4).
WHATSAPP_TOKEN = _get("WHATSAPP_TOKEN")
# "Phone Number ID" of the sending number (API Setup page). Not a secret.
WHATSAPP_PHONE_NUMBER_ID = _get("WHATSAPP_PHONE_NUMBER_ID")
# Any random string YOU choose. Typed again in Meta's webhook settings.
WHATSAPP_VERIFY_TOKEN = _get("WHATSAPP_VERIFY_TOKEN")
# WhatsApp Business Account ID (API Setup page). Not a secret.
WHATSAPP_WABA_ID = _get("WHATSAPP_WABA_ID", "1996787437947154")
# App secret (App settings -> Basic). Used to check that webhook calls
# really come from Meta. Optional in Phase 1, recommended later.
META_APP_SECRET = _get("META_APP_SECRET")
# Graph API version shown in Meta's own example request.
GRAPH_API_VERSION = _get("GRAPH_API_VERSION", "v25.0")

# --- Database (Supabase -> Connect -> Session pooler -> URI, with the password) ---
DATABASE_URL = _get("DATABASE_URL")

# --- Google Gemini ---
GEMINI_API_KEY = _get("GEMINI_API_KEY")
# Optional. Leave empty to auto-pick the newest "flash-lite" models.
# To force models: "gemini-x-flash-lite,gemini-y-flash-lite" (first = main, second = backup).
GEMINI_MODEL = _get("GEMINI_MODEL")

# --- Timezone ---
APP_TIMEZONE = _get("APP_TIMEZONE", "Asia/Dhaka")

# --- Reply language ---
# Default language of every bot reply: "en" (English) or "bn" (Bangla).
# The user's own language never changes this. To switch one number to Bangla,
# use /admin/language (see main.py).
BOT_LANGUAGE = _get("BOT_LANGUAGE", "en") if _get("BOT_LANGUAGE", "en") in ("en", "bn") else "en"

# Name the bot uses for itself in the welcome message.
BOT_NAME = _get("BOT_NAME", "BP Reminder")

# --- Plan & payment (manual bKash, screenshot approved by an admin) ---
PRICE_BDT = int(_get("PRICE_BDT", "190"))
# Price shown on the website pages.
PRICE_DISPLAY = _get("PRICE_DISPLAY", "$9")
PLAN_DAYS = int(_get("PLAN_DAYS", "30"))
TRIAL_DAYS = int(_get("TRIAL_DAYS", "3"))
# Promise to the user: a payment screenshot is reviewed within this many hours.
REVIEW_HOURS = int(_get("REVIEW_HOURS", "12"))
BKASH_NUMBER = _get("BKASH_NUMBER", "01604555494")
BKASH_METHOD = _get("BKASH_METHOD", "Send Money")  # Personal number -> "Send Money"
# Admin numbers (comma-separated, with country code). They receive payment
# screenshots with Approve / Reject buttons and never need a plan themselves.
ADMIN_PHONES = {p.strip().lstrip("+") for p in _get("ADMIN_PHONES", "8801604555494").split(",") if p.strip()}
# Password for the web Admin Dashboard (/admin). Empty = dashboard disabled.
ADMIN_PASSWORD = _get("ADMIN_PASSWORD")

# Public address of this server (used for links in messages).
PUBLIC_BASE_URL = _get("PUBLIC_BASE_URL", "https://bp-reminder-bot.onrender.com").rstrip("/")

# Link shown when someone wants to buy (the BP Reminder page on the main website).
SUBSCRIBE_URL = _get("SUBSCRIBE_URL", "https://businesspartner.live/bp-reminder/")

# The WhatsApp number people message (used for the "Start on WhatsApp" link).
PUBLIC_WHATSAPP_NUMBER = _get("PUBLIC_WHATSAPP_NUMBER", "15551663947")

# Voice notes bigger than this are not downloaded (WhatsApp voice notes are tiny;
# a 1-minute note is roughly 100-200 KB).
MAX_AUDIO_BYTES = 5 * 1024 * 1024


def missing_settings() -> list[str]:
    """Names of required settings that are empty (shown on the health page)."""
    required = {
        "WHATSAPP_TOKEN": WHATSAPP_TOKEN,
        "WHATSAPP_PHONE_NUMBER_ID": WHATSAPP_PHONE_NUMBER_ID,
        "WHATSAPP_VERIFY_TOKEN": WHATSAPP_VERIFY_TOKEN,
        "DATABASE_URL": DATABASE_URL,
        "GEMINI_API_KEY": GEMINI_API_KEY,
    }
    return [name for name, value in required.items() if not value]
