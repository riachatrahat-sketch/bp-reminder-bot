"""Public pages Meta needs to publish the app: privacy policy and data deletion."""

_STYLE = """
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; max-width: 760px;
         margin: 0 auto; padding: 32px 18px 64px; line-height: 1.65; }
  h1 { font-size: 1.7rem; margin-bottom: .2rem; }
  h2 { font-size: 1.15rem; margin-top: 2rem; }
  .muted { opacity: .7; font-size: .92rem; }
  a { color: #138a43; }
</style>
"""

PRIVACY_HTML = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Privacy Policy – BP Reminder Bot</title>{_STYLE}</head>
<body>
<h1>Privacy Policy – BP Reminder Bot</h1>
<p class="muted">BusinessPartner.Live · Last updated: 6 November 2026</p>

<p>BP Reminder Bot is a WhatsApp assistant run by BusinessPartner.Live. You send it a
text or voice message (in Bangla, Banglish or English) and it reminds you on WhatsApp at
the time you asked for. This page explains what we collect and how we use it.</p>

<h2>What we collect</h2>
<ul>
  <li>Your WhatsApp phone number and profile name, as shared by WhatsApp.</li>
  <li>The messages and voice notes you send to the bot.</li>
  <li>The reminders created from them: the task, the time, and whether it was sent.</li>
  <li>Your plan (free trial and paid-until dates) and any payment screenshots you send,
      which our team reviews to confirm bKash payments.</li>
</ul>

<h2>How we use it</h2>
<p>Only to run the service: understand your request, save the reminder, and send it to
you at the right time. We do not sell your data and we do not use it for advertising.</p>

<h2>Services we use</h2>
<ul>
  <li><b>Meta (WhatsApp Cloud API)</b> – to receive and send WhatsApp messages.</li>
  <li><b>Google Gemini API</b> – to understand the text and to transcribe voice notes.
      During the free testing phase we use Google's free tier; under Google's terms, data
      sent on the free tier may be used by Google to improve its products.</li>
  <li><b>Supabase</b> – database where reminders are stored.</li>
  <li><b>Render</b> – hosting for the bot's server.</li>
</ul>

<h2>How long we keep it</h2>
<p>Reminders are kept while your account is active so you can list or cancel them.
You can ask us to delete everything at any time (see below).</p>

<h2>Delete your data</h2>
<p>Send <b>"delete my data"</b> to the bot on WhatsApp, or email
<a href="mailto:info@businesspartner.live">info@businesspartner.live</a> from any address
and include your WhatsApp number. We delete your reminders and messages within 7 days.
More: <a href="/data-deletion">data deletion instructions</a>.</p>

<h2>Contact</h2>
<p>BusinessPartner.Live · <a href="mailto:info@businesspartner.live">info@businesspartner.live</a>
· <a href="https://businesspartner.live">businesspartner.live</a></p>
</body></html>
"""

DATA_DELETION_HTML = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Data Deletion – BP Reminder Bot</title>{_STYLE}</head>
<body>
<h1>Delete your data – BP Reminder Bot</h1>
<p>You can ask us to delete all data we hold about you (your number, messages, voice
notes and reminders) in either of these ways:</p>
<ol>
  <li>Send <b>"delete my data"</b> to the bot on WhatsApp.</li>
  <li>Email <a href="mailto:info@businesspartner.live">info@businesspartner.live</a>
      with your WhatsApp number.</li>
</ol>
<p>We complete deletion within 7 days and confirm on WhatsApp or by email.</p>
<p><a href="/privacy">Privacy policy</a></p>
</body></html>
"""


def landing_html() -> str:
    """Public start page: what it does -> price -> "Start free on WhatsApp".
    Mirrors the self-serve flow: no form, no app, the chat is the signup."""
    from urllib.parse import quote

    from . import config

    wa = f"https://wa.me/{config.PUBLIC_WHATSAPP_NUMBER}?text={quote('Hi')}"
    price, days, trial = config.PRICE_BDT, config.PLAN_DAYS, config.TRIAL_DAYS
    bot = config.BOT_NAME
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{bot}: WhatsApp reminders</title>
<meta name="description" content="Tell {bot} on WhatsApp what to remember, by text or voice, in Bangla, Banglish or English. It reminds you at the right time.">
<style>
:root{{--g:#0f7b4b;--g2:#13a463;--ink:#10231a;--mute:#5b6b63;--bg:#f6faf7;--card:#fff;--line:#dfeae3}}
*{{box-sizing:border-box}}body{{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Bengali",sans-serif;color:var(--ink);background:var(--bg);line-height:1.55}}
a{{color:inherit}}.wrap{{max-width:980px;margin:0 auto;padding:0 20px}}
header{{display:flex;justify-content:space-between;align-items:center;padding:18px 0}}
.logo{{font-weight:800;font-size:20px;letter-spacing:-.3px}}.logo span{{color:var(--g)}}
.btn{{display:inline-flex;align-items:center;gap:10px;background:var(--g);color:#fff;text-decoration:none;font-weight:700;padding:14px 22px;border-radius:999px;box-shadow:0 6px 18px rgba(15,123,75,.25);transition:transform .15s,background .15s}}
.btn:hover{{background:var(--g2);transform:translateY(-1px)}}.btn.small{{padding:9px 16px;font-size:14px;box-shadow:none}}
.hero{{display:grid;grid-template-columns:1.1fr .9fr;gap:40px;align-items:center;padding:40px 0 64px}}
h1{{font-size:clamp(32px,5vw,50px);line-height:1.08;margin:0 0 16px;letter-spacing:-1px}}h1 em{{font-style:normal;color:var(--g)}}
.lead{{font-size:18px;color:var(--mute);margin:0 0 26px}}.sub{{font-size:14px;color:var(--mute);margin-top:12px}}
.phone{{background:#e7efe9;border-radius:28px;padding:18px;border:1px solid var(--line)}}
.bubble{{max-width:85%;padding:10px 13px;border-radius:14px;margin:8px 0;font-size:14.5px;box-shadow:0 1px 1px rgba(0,0,0,.06)}}
.me{{background:#d9fdd3;margin-left:auto;border-top-right-radius:4px}}.bot{{background:#fff;border-top-left-radius:4px}}
.chips{{display:flex;flex-direction:column;gap:6px;margin-top:8px}}.chip{{text-align:center;color:var(--g);font-weight:600;background:#fff;border-radius:10px;padding:7px;font-size:14px}}
section{{padding:56px 0;border-top:1px solid var(--line)}}h2{{font-size:30px;margin:0 0 28px;letter-spacing:-.5px}}
.steps{{display:grid;grid-template-columns:repeat(3,1fr);gap:18px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:22px}}
.num{{width:34px;height:34px;border-radius:50%;background:var(--g);color:#fff;display:grid;place-items:center;font-weight:800;margin-bottom:12px}}
.card h3{{margin:0 0 6px;font-size:18px}}.card p{{margin:0;color:var(--mute)}}
.price{{max-width:440px;margin:0 auto;text-align:center;padding:30px}}.amount{{font-size:52px;font-weight:800;letter-spacing:-1.5px}}.amount small{{font-size:18px;color:var(--mute);font-weight:600}}
.badge{{display:inline-block;background:#e3f6ec;color:var(--g);font-weight:700;border-radius:999px;padding:5px 12px;font-size:13px;margin-bottom:10px}}
ul.feat{{list-style:none;padding:0;margin:20px 0 26px;text-align:left}}ul.feat li{{padding:7px 0 7px 28px;position:relative;border-bottom:1px dashed var(--line)}}ul.feat li:before{{content:"✓";position:absolute;left:4px;color:var(--g);font-weight:800}}
details{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 18px;margin-bottom:10px}}summary{{font-weight:700;cursor:pointer}}details p{{color:var(--mute);margin:10px 0 0}}
footer{{padding:30px 0 40px;color:var(--mute);font-size:14px;border-top:1px solid var(--line)}}footer a{{margin-right:16px}}
@media (max-width:760px){{.hero{{grid-template-columns:1fr;padding-top:16px}}.steps{{grid-template-columns:1fr}}}}
</style></head><body>
<div class="wrap">
<header><div class="logo">BP <span>Reminder</span></div><a class="btn small" href="{wa}">Start on WhatsApp</a></header>

<div class="hero">
  <div>
    <h1>Never forget a task. <em>Just tell WhatsApp.</em></h1>
    <p class="lead">Send a text or a voice note in Bangla, Banglish or English. {bot} understands the task and the time, and reminds you right on time.</p>
    <a class="btn" href="{wa}">💬 Start free on WhatsApp</a>
    <div class="sub">{trial}-day free trial · No app to install · No card needed</div>
  </div>
  <div class="phone" aria-label="Example chat">
    <div class="bubble me">kal shokal 8 tay exam er reminder dio</div>
    <div class="bubble bot">✅ Reminder set<br>📝 Exam<br>🕒 Tomorrow, 8:00 AM</div>
    <div class="bubble bot">⏰ Reminder: <b>Exam</b><br><br>Done, or do you need more time? 👇
      <div class="chips"><div class="chip">✅ Done</div><div class="chip">⏰ 1 hour later</div><div class="chip">📅 Tomorrow</div></div></div>
  </div>
</div>
</div>

<section><div class="wrap">
  <h2>How it works</h2>
  <div class="steps">
    <div class="card"><div class="num">1</div><h3>Say "Hi" on WhatsApp</h3><p>Tap the button. Your {trial}-day free trial starts with your first message. No form, no signup.</p></div>
    <div class="card"><div class="num">2</div><h3>Tell it what and when</h3><p>"2 ghonta pore client call", or just send a voice note. You get a confirmation right away.</p></div>
    <div class="card"><div class="num">3</div><h3>Get reminded on time</h3><p>The reminder arrives in the same chat. Tap Done, 1 hour later, or Tomorrow.</p></div>
  </div>
</div></section>

<section id="pricing"><div class="wrap">
  <h2 style="text-align:center">Simple pricing</h2>
  <div class="card price">
    <span class="badge">{trial} days free</span>
    <div class="amount">৳{price}<small> / {days} days</small></div>
    <ul class="feat">
      <li>Text and voice reminders</li>
      <li>Bangla, Banglish and English</li>
      <li>Instant confirmation of every reminder</li>
      <li>Done / 1 hour later / Tomorrow buttons</li>
      <li>Pay with bKash. No card needed</li>
    </ul>
    <a class="btn" href="{wa}">💬 Start free on WhatsApp</a>
  </div>
</div></section>

<section><div class="wrap">
  <h2>Questions</h2>
  <details><summary>How do I pay after the trial?</summary><p>Type <b>pay</b> in the chat. Send ৳{price} with bKash {config.BKASH_METHOD} to {config.BKASH_NUMBER}, then send the payment screenshot in the same chat. We check it and activate your plan, and you get a confirmation in WhatsApp.</p></details>
  <details><summary>Do I need to install anything?</summary><p>No. Everything happens in your WhatsApp.</p></details>
  <details><summary>Which languages does it understand?</summary><p>Bangla, Banglish (Bangla in English letters) and English, typed or spoken.</p></details>
  <details><summary>What happens when the trial ends?</summary><p>Reminders you already set still arrive. To set new ones, subscribe with bKash. Type <b>status</b> anytime to see your plan.</p></details>
</div></section>

<div class="wrap"><footer>
  <a href="/privacy">Privacy</a><a href="/data-deletion">Data deletion</a><a href="https://businesspartner.live">BusinessPartner.Live</a>
  <div style="margin-top:10px">Questions: info@businesspartner.live</div>
</footer></div>
</body></html>"""
