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
<p class="muted">BusinessPartner.Live · Last updated: 5 November 2026</p>

<p>BP Reminder Bot is a WhatsApp assistant run by BusinessPartner.Live. You send it a
text or voice message (in Bangla, Banglish or English) and it reminds you on WhatsApp at
the time you asked for. This page explains what we collect and how we use it.</p>

<h2>What we collect</h2>
<ul>
  <li>Your WhatsApp phone number and profile name, as shared by WhatsApp.</li>
  <li>The messages and voice notes you send to the bot.</li>
  <li>The reminders created from them: the task, the time, and whether it was sent.</li>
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
