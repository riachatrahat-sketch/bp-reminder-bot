"""Google Gemini (REST API) - understands a reminder request and returns JSON.

Docs:
  generateContent: https://ai.google.dev/api/generate-content
  list models:     https://ai.google.dev/api/models
"""

import base64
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

Reply language: {reply_language}. Write "task" and "clarification_question" ONLY in
this language, whatever language the user wrote in. Keep names of people, places,
companies and products as they are (e.g. "Tuition Media", "Afsana").

Return ONLY a JSON object with exactly these keys:
{{
  "intent": "reminder", "subscribe", "status" or "other",
  "task": short task text in the reply language, without the time words,
  "remind_at": ISO 8601 local Dhaka time with offset, e.g. "2026-11-05T20:00:00+06:00", or null,
  "confidence": number from 0 to 1,
  "needs_clarification": true or false,
  "clarification_question": one short question in the reply language, or ""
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
- intent = "subscribe" when the user shows ANY interest in buying, joining, paying for,
  renewing or continuing the service, or asks about price, plans, payment method,
  bKash/Nagad number, discounts, or how to get / activate / upgrade it. The wording
  can be anything, in any language or mix, formal or casual, even with spelling
  mistakes. Examples (all "subscribe"):
  "ami eta kinte chai", "nite chai", "nibo", "kinbo kivabe", "kemne nibo", "subscription nibo",
  "নিতে চাচ্ছি, বিকাশ কি এই নাম্বারে?", "দাম কত?", "কত টাকা লাগে?", "প্যাকেজটা নিতে চাই",
  "মাসে কত?", "পেমেন্ট করবো কোথায়?", "বিকাশ নাম্বার দেন", "Pro চালু করতে চাই",
  "trial shesh, ekhon ki korbo?", "continue korte chai", "renew korbo", "taka pathabo kothay",
  "how much is it?", "I want to buy", "how do I subscribe?", "can I pay with bkash?",
  "I'd like the paid plan", "sign me up", "upgrade please".
  BUT if the message asks to be REMINDED about something at a time (e.g. "remind me to
  pay the electricity bill tomorrow", "kal bkash e taka pathate mone koriyo"), it is
  intent = "reminder", not "subscribe".
- intent = "status" when the user asks about their own plan, trial, expiry or whether
  their payment was received / approved (e.g. "amar plan kobe shesh?", "আমার trial কত দিন বাকি?",
  "payment pathaisi, active hoyeche?", "did my payment go through?", "is my account active?").
- For "subscribe" and "status": needs_clarification = false, remind_at = null, task = "".
- If the message is not a reminder request (greeting, question, chit-chat),
  set intent = "other", needs_clarification = false, remind_at = null.
- Never invent a task or a time the user did not say.
"""

LANGUAGE_NAMES = {"en": "English", "bn": "Bangla (in Bangla script)"}

TRANSCRIBE_PROMPT = """Transcribe this WhatsApp voice message exactly as spoken.
The speaker may use Bangla, English, or a mix of both.
Write Bangla words in Bangla script and English words in English letters.
Do not translate, summarise or answer it. Return only the transcript text.
If there is no clear speech, return an empty string."""


async def _call(model: str, body: dict, timeout: float = 45) -> str:
    """One generateContent request. Returns the text of the first candidate."""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10)) as client:
            resp = await client.post(
                f"{BASE}/models/{model}:generateContent",
                headers=_auth(),
                json=body,
            )
    except httpx.TimeoutException as exc:
        # Slow model: let the caller try the backup model instead of crashing.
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


async def _with_fallback(label: str, body: dict) -> tuple[str, str]:
    """Try each chosen model in turn (the second one is used when the first
    is slow or hits its free daily limit). Returns (text, model)."""
    if not MODELS:
        await choose_models()
    if not MODELS:
        raise AIError("no_model")
    last_error: Exception | None = None
    for model in MODELS:
        try:
            started = time.monotonic()
            text = await _call(model, body)
            log.info("Gemini %s %s answered in %.1fs", model, label, time.monotonic() - started)
            return text, model
        except AIError as exc:
            log.warning("Model %s failed (%s): %s", model, label, exc)
            last_error = exc
    raise AIError(str(last_error))


async def parse_reminder(text: str, now_local: datetime, reply_language: str = "en") -> dict:
    """Ask Gemini to understand the message. Returns the JSON object."""
    system = SYSTEM_PROMPT.format(
        now=now_local.strftime("%A, %d %B %Y, %H:%M (%Y-%m-%dT%H:%M:%S%z)"),
        reply_language=LANGUAGE_NAMES.get(reply_language, "English"),
    )
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": text}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    raw, model = await _with_fallback("parse", body)
    try:
        result = json.loads(raw)
    except json.JSONDecodeError as exc:
        log.error("Gemini %s returned non-JSON: %r", model, raw[:300])
        raise AIError("not_json") from exc
    if not isinstance(result, dict):
        raise AIError("not_an_object")
    result["_model"] = model
    return result


async def transcribe(audio: bytes, mime_type: str) -> str:
    """Speech to text for a WhatsApp voice note (audio/ogg with opus codec).
    Audio is sent inline (base64); the whole request must stay under 20 MB.
    Docs: https://ai.google.dev/gemini-api/docs/audio"""
    # WhatsApp says "audio/ogg; codecs=opus"; Gemini expects the plain type.
    mime = (mime_type or "audio/ogg").split(";")[0].strip() or "audio/ogg"
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"inlineData": {"mimeType": mime, "data": base64.b64encode(audio).decode()}},
                {"text": TRANSCRIBE_PROMPT},
            ],
        }],
        "generationConfig": {"temperature": 0.0},
    }
    text, _model = await _with_fallback("transcribe", body)
    return text.strip().strip('"').strip()
