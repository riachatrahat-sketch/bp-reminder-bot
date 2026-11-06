# BP Reminder Bot

BusinessPartner.Live-এর WhatsApp reminder bot (Remique-এর মতো)। মানুষ বাংলা, Banglish বা English-এ লিখবে বা বলবে, যেমন "Tuition media র reminder দিবা দুই ঘণ্টা পরে"। Bot কাজ আর সময় বুঝে নেবে, নিশ্চিত করবে, তারপর ঠিক সময়ে WhatsApp-এ মনে করিয়ে দেবে।

- শুধু Meta-র official WhatsApp Cloud API (কোনো unofficial library না)
- Python + FastAPI, Render-এ host করা
- সময় database-এ UTC-তে রাখা হয়, দেখানো হয় Asia/Dhaka-তে

## Phase
- [x] Phase 0: Setup (Meta app, test number, token, Supabase, Gemini key, GitHub)
- [x] Phase 1: Echo bot
- [x] Phase 2: লেখা থেকে reminder
- [x] Phase 3: Scheduler (`/tick` প্রতি মিনিটে cron-job.org থেকে)
- [x] Phase 4: Voice message
- [x] Reminder-এর সাথে follow-up button (Done / 1 hour later / Tomorrow)
- [ ] Phase 5: List / cancel / একসাথে একাধিক reminder
- [ ] Phase 6: Hardening

## Settings (environment variables)
`.env.example` দেখুন। Secret কখনো কোডে রাখা হবে না, শুধু Render-এর Environment-এ থাকবে।

## Render-এ চালানোর নিয়ম
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`

## উত্তরের ভাষা
- Default: English (`BOT_LANGUAGE=en`)। ব্যবহারকারী বাংলায় লিখলেও উত্তর English-এ যায়।
- কোনো নম্বরের জন্য বাংলা চালু করতে (শুধু আমাদের দিক থেকে):
  `/admin/language?key=<WHATSAPP_VERIFY_TOKEN>&phone=8801XXXXXXXXX&lang=bn`
- আবার English: `lang=en`। Default-এ ফেরত: `lang=default`।

## Self onboarding + payment
- Landing page: `/start` → "Start free on WhatsApp" (wa.me link, "Hi")
- প্রথম message: নাম ধরে welcome + ৩ দিনের free trial
- Trial শেষে নতুন reminder বন্ধ, payment-এর নিয়ম দেখায় (আগের reminder ঠিকই যায়)
- User: `pay` → bKash Send Money ৳190 → screenshot পাঠায়
- Admin (`ADMIN_PHONES`): screenshot + Approve / Reject button। Approve → ৩০ দিন Pro
- Commands: `pay`, `status`, admin: `pending`
- Web Admin Dashboard: `/admin` (password = `ADMIN_PASSWORD`): payment screenshot দেখে Approve / Reject, user ও plan তালিকা, ভাষা বদল
- Settings: `PRICE_BDT`, `PLAN_DAYS`, `TRIAL_DAYS`, `BKASH_NUMBER`, `BKASH_METHOD`, `ADMIN_PHONES`, `PUBLIC_WHATSAPP_NUMBER`

## Payment review flow (no conflicts)
1. User sends screenshot → "access within 12 hours (by <time>)"; admins get it (WhatsApp + dashboard)
2. While waiting, "pay"/buy/reminder messages show "being reviewed, no need to pay again"
3. A second screenshot replaces the first (old one = superseded, admins only see the newest)
4. 10 h: admins reminded once on WhatsApp · 12 h: user told once it's taking longer
5. Approve / Reject (with optional reason) from the dashboard or WhatsApp. Only the first decision counts
6. Dashboard: oldest first, time-left / overdue badges, live alerts every 20 s (`REVIEW_HOURS`, default 12)
