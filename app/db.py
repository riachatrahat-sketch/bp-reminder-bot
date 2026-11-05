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


async def migrate() -> None:
    """Small, safe schema additions (run at every start; does nothing if done)."""
    async with await _connect() as conn:
        # Reply language per number, set only from our side ("en" / "bn").
        # NULL = use BOT_LANGUAGE.
        await conn.execute("alter table public.users add column if not exists language text")
        # Why the last send failed (Meta error code / message), for debugging.
        await conn.execute("alter table public.reminders add column if not exists last_error text")
        # When the one-time welcome message was sent (NULL = not yet).
        await conn.execute("alter table public.users add column if not exists welcomed_at timestamptz")
        # What the user tapped under a sent reminder: done / snooze_1h / tomorrow.
        await conn.execute("alter table public.reminders add column if not exists followup text")
        await conn.execute("alter table public.reminders add column if not exists followup_at timestamptz")


async def touch_user(phone: str, name: str | None) -> dict:
    """Create the user if new and record that they just messaged us
    (this opens WhatsApp's 24-hour customer service window).
    Returns {"language": set from our side or None, "welcomed": bool, "name": str|None}."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            insert into public.users (phone, name, last_inbound_at)
            values (%s, %s, now())
            on conflict (phone) do update
              set last_inbound_at = now(),
                  name = coalesce(excluded.name, public.users.name)
            returning language, welcomed_at, name
            """,
            (phone, name),
        )
        row = await cur.fetchone() or {}
        return {"language": row.get("language"), "welcomed": row.get("welcomed_at") is not None,
                "name": row.get("name")}


async def mark_welcomed(phone: str) -> None:
    async with await _connect() as conn:
        await conn.execute("update public.users set welcomed_at = now() where phone = %s", (phone,))


async def get_user(phone: str) -> dict | None:
    async with await _connect() as conn:
        cur = await conn.execute(
            "select phone, name, language, last_inbound_at from public.users where phone = %s",
            (phone,),
        )
        return await cur.fetchone()


async def set_language(phone: str, language: str | None) -> dict | None:
    """Admin only. Creates the user row if it does not exist yet."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            insert into public.users (phone, language) values (%s, %s)
            on conflict (phone) do update set language = excluded.language
            returning phone, name, language, last_inbound_at
            """,
            (phone, language),
        )
        return await cur.fetchone()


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


# --- Scheduler (Phase 3) ---

async def claim_due(limit: int = 20) -> list[dict]:
    """Atomically take due reminders: pending -> sending.
    FOR UPDATE SKIP LOCKED means two runs at the same moment can never take
    the same reminder, so a reminder is never sent twice."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            update public.reminders r
               set status = 'sending', attempts = r.attempts + 1
             where r.id in (
                   select id from public.reminders
                    where status = 'pending' and remind_at_utc <= now()
                    order by remind_at_utc
                    limit %s
                    for update skip locked)
            returning r.id, r.user_phone, r.task, r.remind_at_utc, r.attempts
            """,
            (limit,),
        )
        rows = await cur.fetchall()
        if not rows:
            return []
        phones = list({r["user_phone"] for r in rows})
        cur = await conn.execute(
            "select phone, language from public.users where phone = any(%s)", (phones,)
        )
        langs = {u["phone"]: u["language"] for u in await cur.fetchall()}
        for r in rows:
            r["language"] = langs.get(r["user_phone"])
        return rows


async def mark_sent(reminder_id: int) -> None:
    async with await _connect() as conn:
        await conn.execute(
            "update public.reminders set status = 'sent', sent_at = now(), last_error = null where id = %s",
            (reminder_id,),
        )


async def mark_unsent(reminder_id: int, error: str, retry: bool) -> None:
    """retry=True puts it back to 'pending' (tried again next minute)."""
    async with await _connect() as conn:
        await conn.execute(
            "update public.reminders set status = %s, last_error = %s where id = %s",
            ("pending" if retry else "failed", error[:500], reminder_id),
        )


async def fail_stuck(minutes: int = 10) -> int:
    """A reminder left in 'sending' (the server stopped mid-send) is marked
    failed instead of being sent again - we cannot know if it went out,
    and a duplicate is worse than a rare miss."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            update public.reminders
               set status = 'failed', last_error = coalesce(last_error, 'stuck in sending')
             where status = 'sending' and remind_at_utc < now() - %s
            """,
            (timedelta(minutes=minutes),),
        )
        return cur.rowcount


async def counts() -> dict:
    async with await _connect() as conn:
        cur = await conn.execute(
            "select status, count(*) as n from public.reminders group by status"
        )
        return {r["status"]: r["n"] for r in await cur.fetchall()}


# --- Follow-up buttons under a sent reminder ---

async def record_followup(reminder_id: int, phone: str, action: str) -> dict | None:
    """Save the user's answer once. Returns the reminder, or None if it is not
    this user's reminder or was already answered (so a double tap does nothing)."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            update public.reminders
               set followup = %s, followup_at = now()
             where id = %s and user_phone = %s and followup is null
            returning id, task, remind_at_utc, source_text
            """,
            (action, reminder_id, phone),
        )
        return await cur.fetchone()
