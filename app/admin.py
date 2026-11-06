"""Web Admin Dashboard (/admin): approve payments, see users and plans.

Login: one shared password (ADMIN_PASSWORD on Render). After login a signed,
HttpOnly cookie keeps you in for 12 hours. Approving here does exactly what the
WhatsApp Approve button does (billing.decide), so the user is told the same way.
"""

import hashlib
import hmac
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import parse_qs

from . import billing, config, db, reminders, whatsapp

COOKIE = "bp_admin"
SESSION_SECONDS = 12 * 3600
_failed: dict[str, deque] = defaultdict(lambda: deque(maxlen=10))


# --- auth ---

def _secret() -> bytes:
    # Changing ADMIN_PASSWORD logs everyone out.
    return hashlib.sha256(("bp-admin:" + config.ADMIN_PASSWORD).encode()).digest()


def make_session() -> str:
    exp = str(int(time.time()) + SESSION_SECONDS)
    sig = hmac.new(_secret(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def session_ok(cookie: str | None) -> bool:
    if not config.ADMIN_PASSWORD or not cookie or "." not in cookie:
        return False
    exp, sig = cookie.split(".", 1)
    good = hmac.new(_secret(), exp.encode(), hashlib.sha256).hexdigest()
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, good)


def too_many_attempts(ip: str) -> bool:
    """At most 5 wrong passwords per 15 minutes per IP."""
    recent = [t for t in _failed[ip] if t > time.time() - 900]
    return len(recent) >= 5


def check_password(ip: str, password: str) -> bool:
    ok = bool(config.ADMIN_PASSWORD) and hmac.compare_digest(
        password.encode(), config.ADMIN_PASSWORD.encode()
    )
    if not ok:
        _failed[ip].append(time.time())
    return ok


def form(raw: bytes) -> dict[str, str]:
    """Parse an HTML form post (application/x-www-form-urlencoded)."""
    return {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}


# --- html ---

STYLE = """
<style>
:root{--g:#0f7b4b;--g2:#13a463;--ink:#10231a;--mute:#5b6b63;--bg:#f4f8f5;--card:#fff;--line:#dfeae3;
      --red:#c0392b;--amber:#b7791f}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Bengali",sans-serif;
  color:var(--ink);background:var(--bg);font-size:15px;line-height:1.5}
.wrap{max-width:1100px;margin:0 auto;padding:0 18px}
header{background:var(--card);border-bottom:1px solid var(--line)}
header .wrap{display:flex;justify-content:space-between;align-items:center;height:60px}
.logo{font-weight:800}.logo span{color:var(--g)}
nav a{color:var(--mute);text-decoration:none;margin-left:18px;font-weight:600}nav a.on{color:var(--g)}
h1{font-size:24px;margin:26px 0 16px}h2{font-size:18px;margin:30px 0 12px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.stat b{display:block;font-size:26px}.stat span{color:var(--mute);font-size:13px}
.stat.hot{border-color:var(--amber);background:#fffaf0}
.pay{display:grid;grid-template-columns:220px 1fr;gap:18px;background:var(--card);border:1px solid var(--line);
     border-radius:16px;padding:16px;margin-bottom:14px}
.pay img{width:100%;max-height:380px;object-fit:contain;background:#eef3ef;border-radius:10px;cursor:zoom-in}
.pay dl{display:grid;grid-template-columns:120px 1fr;gap:4px 10px;margin:0 0 14px}.pay dt{color:var(--mute)}.pay dd{margin:0}
.btn{border:0;border-radius:999px;padding:10px 18px;font-weight:700;font-size:14px;cursor:pointer;color:#fff;background:var(--g)}
.btn:hover{background:var(--g2)}.btn.red{background:var(--red)}.btn.ghost{background:transparent;color:var(--mute);border:1px solid var(--line)}
.btn.sm{padding:5px 11px;font-size:12px}
form.inline{display:inline}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);font-size:14px;vertical-align:middle}
th{background:#eef5f0;font-size:12px;text-transform:uppercase;letter-spacing:.4px;color:var(--mute)}
.tag{display:inline-block;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700}
.t-pro{background:#e3f6ec;color:var(--g)}.t-trial{background:#e8f0fe;color:#2456b3}.t-expired{background:#fde8e6;color:var(--red)}
.t-admin{background:#f3e8ff;color:#6b2fb3}.t-approved{background:#e3f6ec;color:var(--g)}.t-rejected{background:#fde8e6;color:var(--red)}
.pay.overdue{border:2px solid var(--red);background:#fff7f6}.pay.soon{border:2px solid var(--amber)}
.t-warn{background:#fff3d6;color:var(--amber)}.t-superseded{background:#eef1ef;color:var(--mute)}
details.rej{display:inline-block;vertical-align:top;margin-left:6px}details.rej summary{list-style:none;display:inline-block}
details.rej summary::-webkit-details-marker{display:none}
details.rej form{margin-top:10px;background:#fff7f6;border:1px solid #f3c7c1;border-radius:12px;padding:12px;max-width:420px}
details.rej input{width:100%;padding:9px 10px;border:1px solid var(--line);border-radius:8px;margin:6px 0 10px;font-size:14px}
#live{position:fixed;right:18px;bottom:18px;background:var(--ink);color:#fff;border-radius:14px;padding:12px 16px;
      box-shadow:0 10px 30px rgba(0,0,0,.25);display:none;z-index:9;max-width:320px}
#live a{color:#7ee2a8;font-weight:700}
.notif{margin-left:12px}
.flash{background:#e3f6ec;border:1px solid #b9e6cc;border-radius:12px;padding:12px 14px;margin-top:18px}
.flash.warn{background:#fff7e6;border-color:#f3d79c}
.empty{background:var(--card);border:1px dashed var(--line);border-radius:14px;padding:22px;text-align:center;color:var(--mute)}
.scroll{overflow-x:auto}
.login{max-width:360px;margin:12vh auto;background:var(--card);border:1px solid var(--line);border-radius:18px;padding:26px}
.login input{width:100%;padding:11px 12px;border:1px solid var(--line);border-radius:10px;font-size:15px;margin:8px 0 14px}
.err{color:var(--red);font-size:14px}
@media (max-width:700px){.pay{grid-template-columns:1fr}nav a{margin-left:10px}}
</style>
"""


def _page(title: str, body: str, tab: str = "") -> str:
    nav = ""
    if tab:
        links = [("payments", "Payments"), ("users", "Users")]
        nav = "<nav>" + "".join(
            f'<a href="/admin?tab={k}" class="{"on" if k == tab else ""}">{v}</a>' for k, v in links
        ) + '<button id="notif-btn" class="btn ghost sm notif" style="display:none">🔔 Turn on alerts</button>' \
            '<form class="inline" method="post" action="/admin/logout">' \
            '<button class="btn ghost sm" style="margin-left:18px">Log out</button></form></nav>'
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{escape(title)}</title>{STYLE}</head><body>
<header><div class="wrap"><div class="logo">BP <span>Reminder</span> · Admin</div>{nav}</div></header>
<div class="wrap">{body}</div></body></html>"""


def login_page(error: str = "") -> str:
    if not config.ADMIN_PASSWORD:
        inner = ("<h1>Dashboard is off</h1><p>Add <b>ADMIN_PASSWORD</b> in Render → Environment "
                 "to turn it on.</p>")
    else:
        err = f'<p class="err">{escape(error)}</p>' if error else ""
        inner = f"""<h1>Admin login</h1>{err}
<form method="post" action="/admin/login">
<label>Password<input type="password" name="password" autofocus required autocomplete="current-password"></label>
<button class="btn" style="width:100%">Log in</button></form>"""
    return _page("Admin login", f'<div class="login">{inner}</div>')


def _t(dt: datetime | None) -> str:
    return escape(reminders.format_time(dt, "en")) if dt else "–"


def _by(who: str | None) -> str:
    if not who:
        return "–"
    if who == "dashboard":
        return "Dashboard"
    if not who.replace(".", "").isalnum():
        return escape(who)  # e.g. "replaced by newer screenshot"
    return "WhatsApp " + escape(whatsapp.display(who))


def _dur(d: timedelta) -> str:
    mins = int(d.total_seconds() // 60)
    h, m = divmod(mins, 60)
    return f"{h}h {m}m" if h else f"{m}m"


def _plan_tag(row: dict) -> str:
    state, until = billing.access(row)
    label = {"admin": "Admin", "pro": "Pro", "trial": "Trial", "expired": "Expired"}[state]
    extra = f" · until {_t(until)}" if until and state != "admin" else ""
    return f'<span class="tag t-{state}">{label}</span><small>{extra}</small>'


FLASH = {
    "approved": ("Approved. The user's plan is active and they were told on WhatsApp.", ""),
    "rejected": ("Rejected. The user was asked to send the screenshot again.", ""),
    "already": ("That payment was already handled.", "warn"),
    "not_told": ("Done, but the user could not be messaged (more than 24 h since their last "
                 "message). They will see it when they type status.", "warn"),
    "lang": ("Language updated.", ""),
}


async def dashboard(tab: str, flash: str = "") -> str:
    stats = await db.dashboard_stats()
    tiles = [
        ("Payments to review", stats["payments_pending"], stats["payments_pending"] > 0),
        ("Revenue, last 30 days", f'৳{stats["revenue_30d"]}', False),
        ("Pro users", stats["pro"], False),
        ("On free trial", stats["trial"], False),
        ("Trial/plan ended", stats["expired"], False),
        ("All users", stats["users"], False),
        ("Reminders waiting", stats["reminders_pending"], False),
        ("Reminders sent", stats["reminders_sent"], False),
    ]
    body = "".join(
        f'<div class="stat{" hot" if hot else ""}"><b>{escape(str(v))}</b><span>{escape(k)}</span></div>'
        for k, v, hot in tiles
    )
    html = ""
    if flash in FLASH:
        msg, kind = FLASH[flash]
        html += f'<div class="flash {kind}">{escape(msg)}</div>'
    html += f'<h1>Dashboard</h1><div class="stats">{body}</div>'
    html += await (_users_html() if tab == "users" else _payments_html())
    html += _live_script(stats["payments_pending"])
    title = f"({stats['payments_pending']}) BP Reminder Admin" if stats["payments_pending"] else "BP Reminder Admin"
    return _page(title, html, tab or "payments")


def _live_script(pending: int) -> str:
    """Checks every 20 s for new payment screenshots: updates the tab title,
    shows a pop-up, and (if allowed) a browser notification. Reloads the list
    by itself unless you are typing a reject reason."""
    return f"""
<div id="live"></div>
<script>
(function(){{
  var known = null, base = 'BP Reminder Admin';
  var box = document.getElementById('live');
  var btn = document.getElementById('notif-btn');
  if (btn && 'Notification' in window) {{
    btn.style.display = Notification.permission === 'granted' ? 'none' : '';
    btn.onclick = function(){{ Notification.requestPermission().then(function(p){{ if(p==='granted') btn.style.display='none'; }}); }};
  }}
  function typing(){{ var a=document.activeElement; return a && (a.tagName==='INPUT' || a.tagName==='TEXTAREA'); }}
  function tick(){{
    fetch('/admin/api/summary', {{credentials:'same-origin', cache:'no-store'}})
      .then(function(r){{ if(r.status===403){{ location.reload(); throw 0; }} return r.json(); }})
      .then(function(d){{
        document.title = (d.pending ? '(' + d.pending + ') ' : '') + base;
        if (known !== null && d.newest_id > known) {{
          var msg = '💳 New payment screenshot received (' + d.pending + ' waiting).';
          box.innerHTML = msg + ' <a href="/admin">Show</a>'; box.style.display = 'block';
          if ('Notification' in window && Notification.permission === 'granted') {{
            new Notification('BP Reminder: new payment', {{ body: msg }});
          }}
          if (!typing() && location.search.indexOf('tab=users') < 0) setTimeout(function(){{ location.href='/admin'; }}, 4000);
        }}
        known = d.newest_id;
      }}).catch(function(){{}});
  }}
  tick(); setInterval(tick, 20000);
}})();
</script>"""


async def _payments_html() -> str:
    # Oldest first: the one closest to the 12-hour promise is on top.
    pending = sorted(await db.list_payments("pending"), key=lambda p: p["id"])
    out = f"<h2>Waiting for review ({len(pending)})</h2>"
    if not pending:
        out += '<div class="empty">No payments waiting. 👍</div>'
    for p in pending:
        pid = p["id"]
        due = p["created_at"] + timedelta(hours=config.REVIEW_HOURS)
        left = due - datetime.now(timezone.utc)
        if left.total_seconds() <= 0:
            timer = f'<span class="tag t-rejected">⚠️ Overdue by {_dur(-left)}</span>'
            cls = " overdue"
        elif left < timedelta(hours=2):
            timer = f'<span class="tag t-warn">⏳ {_dur(left)} left</span>'
            cls = " soon"
        else:
            timer = f'<span class="tag t-trial">⏳ {_dur(left)} left</span>'
            cls = ""
        out += f"""<div class="pay{cls}">
<a href="/admin/payments/{pid}/image" target="_blank"><img src="/admin/payments/{pid}/image" alt="Payment screenshot #{pid}"></a>
<div><dl>
<dt>Payment</dt><dd><b>#{pid}</b></dd>
<dt>From</dt><dd>{escape(p["name"] or "Unknown")} · {escape(whatsapp.display(p["user_phone"]))}</dd>
<dt>Sent</dt><dd>{_t(p["created_at"])}</dd>
<dt>Review by</dt><dd>{_t(due)} {timer}</dd>
<dt>Expected</dt><dd>৳{p["amount_bdt"]} via bKash {escape(config.BKASH_METHOD)} to {escape(config.BKASH_NUMBER)}</dd>
<dt>Current plan</dt><dd>{_plan_tag({"phone": p["user_phone"], "paid_until": p["paid_until"], "trial_ends_at": p["trial_ends_at"]})}</dd>
</dl>
<p style="color:var(--mute);margin:0 0 12px">Check bKash for this payment first. Approve adds {config.PLAN_DAYS} days.</p>
<form class="inline" method="post" action="/admin/payments/{pid}/approve"><button class="btn">✅ Approve</button></form>
<details class="rej"><summary class="btn red">❌ Reject</summary>
<form method="post" action="/admin/payments/{pid}/reject">
<label>Reason (the user will see this, optional)
<input name="reason" maxlength="300" placeholder="e.g. Amount does not match / No payment found in bKash"></label>
<button class="btn red">Confirm reject #{pid}</button></form></details>
</div></div>"""

    done = await db.list_payments(None, 30)
    out += "<h2>Recent decisions</h2>"
    if not done:
        return out + '<div class="empty">No approved or rejected payments yet.</div>'
    rows = "".join(
        f"<tr><td>#{p['id']}</td><td>{escape(p['name'] or '–')}<br><small>{escape(whatsapp.display(p['user_phone']))}</small></td>"
        f"<td>৳{p['amount_bdt']}</td><td><span class='tag t-{p['status']}'>{p['status'].title()}</span></td>"
        f"<td>{_t(p['decided_at'])}</td><td>{_by(p['decided_by'])}</td><td>{escape(p.get('reason') or '')}</td>"
        f"<td><a href='/admin/payments/{p['id']}/image' target='_blank'>View</a></td></tr>"
        for p in done
    )
    return out + ("<div class='scroll'><table><tr><th>#</th><th>User</th><th>Amount</th><th>Status</th>"
                  f"<th>Decided</th><th>By</th><th>Reason</th><th>Screenshot</th></tr>{rows}</table></div>")


async def _users_html() -> str:
    users = await db.list_users()
    if not users:
        return '<h2>Users</h2><div class="empty">No users yet.</div>'
    rows = ""
    for u in users:
        lang = u["language"] or f"default ({config.BOT_LANGUAGE})"
        other = "bn" if reminders.reply_language(u["language"]) == "en" else "en"
        rows += (
            f"<tr><td>{escape(u['name'] or '–')}<br><small>{escape(whatsapp.display(u['phone']))}</small></td>"
            f"<td>{_plan_tag(u)}</td><td>{u['reminders']}</td><td>{_t(u['last_inbound_at'])}</td>"
            f"<td>{escape(lang)} "
            f"<form class='inline' method='post' action='/admin/users/{escape(u['phone'])}/language'>"
            f"<input type='hidden' name='lang' value='{other}'>"
            f"<button class='btn ghost sm'>→ {'Bangla' if other == 'bn' else 'English'}</button></form></td></tr>"
        )
    return (f"<h2>Users ({len(users)})</h2><div class='scroll'><table><tr><th>User</th><th>Plan</th>"
            f"<th>Reminders</th><th>Last message</th><th>Reply language</th></tr>{rows}</table></div>")
