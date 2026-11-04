"""Database (Supabase Postgres) via the Session pooler connection string.

Every time is stored in UTC (timestamptz).
"""

from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from . import config


async def _connect() -> psycopg.AsyncConnection:
    # prepare_threshold=None: no server-side prepared statements (safe with poolers).
    return await psycopg.AsyncConnection.connect(
        config.DATABASE_URL, autocommit=True, prepare_threshold=None, row_factory=dict_row
    )


def password_in_url() -> str:
    """The password part of DATABASE_URL (only used to hide it in error messages)."""
    from urllib.parse import urlsplit

    try:
        return urlsplit(config.DATABASE_URL).password or ""
    except ValueError:
        return ""


def url_shape() -> dict:
    """Safe facts about DATABASE_URL for debugging (never the password itself)."""
    from urllib.parse import urlsplit

    url = config.DATABASE_URL
    if "[" in url or "]" in url or "YOUR-PASSWORD" in url:
        return {"problem": "DATABASE_URL still contains [ ] or YOUR-PASSWORD. Put the real password there, without brackets."}
    try:
        parts = urlsplit(url)
        return {
            "scheme": parts.scheme,
            "user": parts.username,
            "host": parts.hostname,
            "port": parts.port,
            "database": parts.path.lstrip("/"),
            "password_set": bool(parts.password),
            "password_has_brackets": "[" in (parts.password or "") or "YOUR-PASSWORD" in url,
        }
    except ValueError as exc:
        return {"parse_error": str(exc)}


async def ping() -> bool:
    async with await _connect() as conn:
        await conn.execute("select 1")
    return True


async def touch_user(phone: str, name: str | None) -> None:
    """Create the user if new and record that they just messaged us
    (this opens WhatsApp's 24-hour customer service window)."""
    async with await _connect() as conn:
        await conn.execute(
            """
            insert into public.users (phone, name, last_inbound_at)
            values (%s, %s, now())
            on conflict (phone) do update
              set last_inbound_at = now(),
                  name = coalesce(excluded.name, public.users.name)
            """,
            (phone, name),
        )


async def create_reminder(phone: str, task: str, remind_at_utc: datetime, source_text: str) -> int:
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            insert into public.reminders (user_phone, task, remind_at_utc, source_text)
            values (%s, %s, %s, %s)
            returning id
            """,
            (phone, task, remind_at_utc.astimezone(timezone.utc), source_text),
        )
        row = await cur.fetchone()
        return int(row["id"])


# --- Waiting for an answer to our clarification question ---

CONVERSATION_TTL = timedelta(minutes=30)


async def get_conversation(phone: str) -> dict | None:
    async with await _connect() as conn:
        cur = await conn.execute(
            "select * from public.conversations where user_phone = %s and updated_at > now() - %s",
            (phone, CONVERSATION_TTL),
        )
        return await cur.fetchone()


async def save_conversation(phone: str, pending_text: str, question: str) -> None:
    async with await _connect() as conn:
        await conn.execute(
            """
            insert into public.conversations (user_phone, pending_text, question, updated_at)
            values (%s, %s, %s, now())
            on conflict (user_phone) do update
              set pending_text = excluded.pending_text,
                  question = excluded.question,
                  updated_at = now()
            """,
            (phone, pending_text, question),
        )


async def clear_conversation(phone: str) -> None:
    async with await _connect() as conn:
        await conn.execute("delete from public.conversations where user_phone = %s", (phone,))
