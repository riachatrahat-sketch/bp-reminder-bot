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
# App secret (App settings -> Basic). Used to check that webhook calls
# really come from Meta. Optional in Phase 1, recommended later.
META_APP_SECRET = _get("META_APP_SECRET")
# Graph API version shown in Meta's own example request.
GRAPH_API_VERSION = _get("GRAPH_API_VERSION", "v25.0")

# --- Timezone ---
APP_TIMEZONE = _get("APP_TIMEZONE", "Asia/Dhaka")


def missing_settings() -> list[str]:
    """Names of required settings that are empty (shown on the health page)."""
    required = {
        "WHATSAPP_TOKEN": WHATSAPP_TOKEN,
        "WHATSAPP_PHONE_NUMBER_ID": WHATSAPP_PHONE_NUMBER_ID,
        "WHATSAPP_VERIFY_TOKEN": WHATSAPP_VERIFY_TOKEN,
    }
    return [name for name, value in required.items() if not value]
