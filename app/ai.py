"""Google Gemini (REST API) - understands a reminder request and returns JSON.

Docs:
  generateContent: https://ai.google.dev/api/generate-content
  list models:     https://ai.google.dev/api/models
"""

import json
import logging
import re
import time
from datetime import datetime

import httpx

from . import config

log = logging.getLogger("bot.ai")

BASE = "https://generativelanguage.googleapis.com/v1beta"

# Chosen at startup (see choose_models). Shown on /status.
MODELS: list[str] = []


class AIError(Exception):
    pass


def _auth() -> dict:
    # The key goes in a header, never in the URL (URLs end up in logs).
    return {"x-goog-api-key": config.GEMINI_API_KEY}


async def choose_models() -> list[str]:
    """Pick which Gemini models to use.

    If GEMINI_MODEL is set (comma-separated), use exactly that.
    Otherwise ask Google which models this key can use and pick the
    newest "flash-lite" text models (highest free daily limit in AI Studio).
    """
    global MODELS
    if config.GEMINI_MODEL:
        MODELS = [m.strip() for m in config.GEMINI_MODEL.split(",") if m.strip()]
        return MODELS

    names: list[str] = []
    token = ""
    async with httpx.AsyncClient(timeout=20) as client:
        for _ in range(10):  # follow pagination, but never loop forever
            params = {"pageSize": 1000}
            if token:
                params["pageToken"] = token
            resp = await client.get(f"{BASE}/models", params=params, headers=_auth())
            resp.raise_for_status()
            data = resp.json()
            for m in data.get("models", []):
                if "generateContent" in m.get("supportedGenerationMethods", []):
                    names.append(m.get("name", "").removeprefix("models/"))
            token = data.get("nextPageToken", "")
            if not token:
                break

    def version(name: str) -> float:
        match = re.match(r"gemini-(\d+(?:\.\d+)?)-flash-lite", name)
        return float(match.group(1)) if match else -1.0

    lite = [
        n for n in names
        if version(n) >= 0 and not any(bad in n for bad in ("tts", "image", "audio", "live"))
    ]
    # Newest version first; prefer the plain name over "-preview-..." variants.
    lite.sort(key=lambda n: (version(n), "preview" not in n), reverse=True)
    chosen: list[str] = []
    seen_versions: set[float] = set()
    for n in lite:
        if version(n) not in seen_versions:
            chosen.append(n)
            seen_versions.add(version(n))
        if len(chosen) == 2:
            break
    MODELS = chosen
    log.info("Gemini models chosen: %s (from %d available)", chosen, len(names))
    return MODELS


SYSTEM_PROMPT = """You turn a WhatsApp message into a reminder. The user writes in Bangla,
Banglish (Bangla in English letters) or English, often informally.

Current date and time in Dhaka (Asia/Dhaka, UTC+06:00): {now}

Return ONLY a JSON object with exactly these keys:
{{
  "intent": "reminder" or "other",
  "task": short task text in the user's own language and script, without the time words,
  "remind_at": ISO 8601 local Dhaka time with offset, e.g. "2026-11-05T20:00:00+06:00", or null,
  "confidence": number from 0 to 1,
  "needs_clarification": true or false,
  "clarification_question": one short question in the user's language and script, or "",
  "language": "bn", "banglish" or "en"
}}

Rules:
- Relative times are counted from the current Dhaka time above
  ("2 ghonta pore" = now + 2 hours, "10 minute pore" = now + 10 minutes).
- "kal" / "kalke" usually means tomorrow. "porshu" = day after tomorrow.
- Day parts: "shokal/sokale" = morning, "dupur" = noon/afternoon, "bikal" = afternoon,
  "shondha/sondhay" = evening, "rat/rate" = night. Use them to decide AM or PM.
- If the user gives a clock time without AM/PM and the day part is clear, use it.
  If it is not clear, choose the next upcoming time that fits; if two readings are
  equally likely, set needs_clarification = true and ask.
- The reminder time must be in the future.
- If there is no time at all, or no task at all, set needs_clarification = true
  and ask only for what is missing.
- If the message is not a reminder request (greeting, question, chit-chat),
  set intent = "other", needs_clarification = false, remind_at = null.
- Never invent a task or a time the user did not say.
"""


async def _generate(model: str, system: str, user_text: str) -> str:
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45, connect=10)) as client:
            resp = await client.post(
                f"{BASE}/models/{model}:generateContent",
                headers=_auth(),
                json=body,
            )
    except httpx.TimeoutException as exc:
        # Slow model: let parse_reminder try the backup model instead of crashing.
        raise AIError("timeout") from exc
    except httpx.HTTPError as exc:
        raise AIError(f"network: {type(exc).__name__}") from exc
    if resp.status_code == 429:
        raise AIError("rate_limited")
    if resp.status_code >= 400:
        log.error("Gemini error %s from %s: %s", resp.status_code, model, resp.text[:500])
        raise AIError(f"http_{resp.status_code}")
    data = resp.json()
    try:
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)
    except (KeyError, IndexError) as exc:
        log.error("Unexpected Gemini response: %s", str(data)[:500])
        raise AIError("bad_response") from exc


async def parse_reminder(text: str, now_local: datetime) -> dict:
    """Ask Gemini to understand the message. Tries each chosen model in turn
    (the second one is used when the first hits its free daily limit)."""
    if not MODELS:
        await choose_models()
    if not MODELS:
        raise AIError("no_model")

    system = SYSTEM_PROMPT.format(now=now_local.strftime("%A, %d %B %Y, %H:%M (%Y-%m-%dT%H:%M:%S%z)"))
    last_error: Exception | None = None
    for model in MODELS:
        try:
            started = time.monotonic()
            raw = await _generate(model, system, text)
            log.info("Gemini %s answered in %.1fs", model, time.monotonic() - started)
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise AIError("not_an_object")
            result["_model"] = model
            return result
        except (AIError, json.JSONDecodeError) as exc:
            log.warning("Model %s failed: %s", model, exc)
            last_error = exc
    raise AIError(str(last_error))
