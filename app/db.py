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
        # Plan: free trial end and paid-until (both UTC). Access = either in the future.
        await conn.execute("alter table public.users add column if not exists trial_ends_at timestamptz")
        await conn.execute("alter table public.users add column if not exists paid_until timestamptz")
        await conn.execute(
            "update public.users set trial_ends_at = now() + %s where trial_ends_at is null",
            (timedelta(days=config.TRIAL_DAYS),),
        )
        # Payment screenshots waiting for / after admin review.
        await conn.execute(
            """
            create table if not exists public.payments (
              id bigint generated always as identity primary key,
              user_phone text not null references public.users(phone) on delete cascade,
              amount_bdt integer not null,
              image bytea,
              image_mime text,
              status text not null default 'pending'
                check (status in ('pending', 'approved', 'rejected')),
              created_at timestamptz not null default now(),
              decided_at timestamptz,
              decided_by text
            )
            """
        )
        await conn.execute("alter table public.payments enable row level security")
        # 'superseded' = the user sent a newer screenshot before review (only the
        # newest one is shown to admins, so nobody approves the same payment twice).
        await conn.execute("alter table public.payments drop constraint if exists payments_status_check")
        await conn.execute(
            "alter table public.payments add constraint payments_status_check "
            "check (status in ('pending', 'approved', 'rejected', 'superseded'))"
        )
        await conn.execute("alter table public.payments add column if not exists reason text")
        await conn.execute("alter table public.payments add column if not exists admin_nudged_at timestamptz")
        await conn.execute("alter table public.payments add column if not exists user_delay_sent_at timestamptz")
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
            insert into public.users (phone, name, last_inbound_at, trial_ends_at)
            values (%s, %s, now(), now() + %s)
            on conflict (phone) do update
              set last_inbound_at = now(),
                  name = coalesce(excluded.name, public.users.name),
                  trial_ends_at = coalesce(public.users.trial_ends_at, excluded.trial_ends_at)
            returning phone, language, welcomed_at, name, trial_ends_at, paid_until,
              (select max(p.created_at) from public.payments p
                where p.user_phone = %s and p.status = 'pending') as pending_since
            """,
            (phone, name, timedelta(days=config.TRIAL_DAYS), phone),
        )
        row = await cur.fetchone() or {}
        return {"phone": phone, "language": row.get("language"),
                "welcomed": row.get("welcomed_at") is not None, "name": row.get("name"),
                "trial_ends_at": row.get("trial_ends_at"), "paid_until": row.get("paid_until"),
                "pending_since": row.get("pending_since")}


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


# --- Payments (bKash screenshot, approved by an admin) ---

async def create_payment(phone: str, amount: int, image: bytes, mime: str) -> tuple[int, int]:
    """Save a screenshot. An older screenshot from the same user that is still
    waiting is marked 'superseded', so admins only ever see the newest one.
    Returns (new payment id, how many older ones were replaced)."""
    async with await _connect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                """
                update public.payments set status = 'superseded', decided_at = now(),
                       decided_by = 'replaced by newer screenshot'
                 where user_phone = %s and status = 'pending'
                """,
                (phone,),
            )
            replaced = cur.rowcount
            cur = await conn.execute(
                """
                insert into public.payments (user_phone, amount_bdt, image, image_mime)
                values (%s, %s, %s, %s) returning id
                """,
                (phone, amount, image, mime),
            )
            return int((await cur.fetchone())["id"]), replaced


async def get_payment(payment_id: int) -> dict | None:
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            select p.id, p.user_phone, p.amount_bdt, p.image, p.image_mime, p.status,
                   p.created_at, u.name, u.language
              from public.payments p join public.users u on u.phone = p.user_phone
             where p.id = %s
            """,
            (payment_id,),
        )
        return await cur.fetchone()


async def pending_payment_ids(limit: int = 10) -> list[int]:
    async with await _connect() as conn:
        cur = await conn.execute(
            "select id from public.payments where status = 'pending' order by id limit %s", (limit,)
        )
        return [r["id"] for r in await cur.fetchall()]


async def decide_payment(payment_id: int, approve: bool, admin_phone: str, plan_days: int,
                         reason: str | None = None) -> dict | None:
    """pending -> approved/rejected, only once (a second tap returns None).
    Approving adds plan_days to the user's plan (from today, or from the
    current end date if they renew early)."""
    async with await _connect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                """
                update public.payments
                   set status = %s, decided_at = now(), decided_by = %s, reason = %s
                 where id = %s and status = 'pending'
                returning user_phone
                """,
                ("approved" if approve else "rejected", admin_phone, reason, payment_id),
            )
            row = await cur.fetchone()
            if row is None:
                return None
            paid_until = None
            if approve:
                cur = await conn.execute(
                    """
                    update public.users
                       set paid_until = greatest(coalesce(paid_until, now()), now()) + %s
                     where phone = %s
                    returning paid_until
                    """,
                    (timedelta(days=plan_days), row["user_phone"]),
                )
                paid_until = (await cur.fetchone())["paid_until"]
            return {"user_phone": row["user_phone"], "paid_until": paid_until}


# --- Admin dashboard ---

async def dashboard_stats() -> dict:
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            select
              (select count(*) from public.users) as users,
              (select count(*) from public.users where paid_until > now()) as pro,
              (select count(*) from public.users
                 where (paid_until is null or paid_until <= now()) and trial_ends_at > now()) as trial,
              (select count(*) from public.users
                 where (paid_until is null or paid_until <= now())
                   and (trial_ends_at is null or trial_ends_at <= now())) as expired,
              (select count(*) from public.payments where status = 'pending') as payments_pending,
              (select coalesce(sum(amount_bdt), 0) from public.payments
                 where status = 'approved' and decided_at > now() - interval '30 days') as revenue_30d,
              (select count(*) from public.reminders where status = 'pending') as reminders_pending,
              (select count(*) from public.reminders where status = 'sent') as reminders_sent
            """
        )
        return await cur.fetchone()


async def list_payments(status: str | None, limit: int = 50) -> list[dict]:
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            select p.id, p.user_phone, p.amount_bdt, p.status, p.created_at, p.decided_at,
                   p.decided_by, p.reason, u.name, u.paid_until, u.trial_ends_at
              from public.payments p join public.users u on u.phone = p.user_phone
             where (%s::text is null and p.status <> 'pending') or p.status = %s::text
             order by p.id desc limit %s
            """,
            (status, status, limit),
        )
        return await cur.fetchall()


async def list_users(limit: int = 200) -> list[dict]:
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            select u.phone, u.name, u.language, u.created_at, u.last_inbound_at,
                   u.trial_ends_at, u.paid_until,
                   (select count(*) from public.reminders r where r.user_phone = u.phone) as reminders
              from public.users u
             order by coalesce(u.last_inbound_at, u.created_at) desc
             limit %s
            """,
            (limit,),
        )
        return await cur.fetchall()


async def payment_image(payment_id: int) -> tuple[bytes, str] | None:
    async with await _connect() as conn:
        cur = await conn.execute(
            "select image, image_mime from public.payments where id = %s", (payment_id,)
        )
        row = await cur.fetchone()
        if not row or row["image"] is None:
            return None
        return bytes(row["image"]), row["image_mime"] or "image/jpeg"


async def pending_summary() -> dict:
    """For the dashboard's live notification: how many are waiting, newest id,
    and how many are past the review promise."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            select count(*) as pending, coalesce(max(id), 0) as newest_id,
                   count(*) filter (where created_at < now() - %s) as overdue
              from public.payments where status = 'pending'
            """,
            (timedelta(hours=config.REVIEW_HOURS),),
        )
        return await cur.fetchone()


async def payments_needing_admin_nudge(after: timedelta) -> list[dict]:
    """Pending longer than `after` and the admins were not nudged yet (once only)."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            update public.payments set admin_nudged_at = now()
             where status = 'pending' and admin_nudged_at is null and created_at < now() - %s
            returning id, user_phone, created_at
            """,
            (after,),
        )
        return await cur.fetchall()


async def payments_past_promise(hours: int) -> list[dict]:
    """Pending longer than the promise and the user was not told yet (once only)."""
    async with await _connect() as conn:
        cur = await conn.execute(
            """
            update public.payments p set user_delay_sent_at = now()
              from public.users u
             where u.phone = p.user_phone
               and p.status = 'pending' and p.user_delay_sent_at is null
               and p.created_at < now() - %s
            returning p.id, p.user_phone, u.language
            """,
            (timedelta(hours=hours),),
        )
        return await cur.fetchall()
