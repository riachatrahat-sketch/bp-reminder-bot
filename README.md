# BP Reminder Bot

BusinessPartner.Live-এর WhatsApp reminder bot (Remique-এর মতো)। মানুষ বাংলা, Banglish বা English-এ লিখবে বা বলবে, যেমন "Tuition media র reminder দিবা দুই ঘণ্টা পরে"। Bot কাজ আর সময় বুঝে নেবে, নিশ্চিত করবে, তারপর ঠিক সময়ে WhatsApp-এ মনে করিয়ে দেবে।

- শুধু Meta-র official WhatsApp Cloud API (কোনো unofficial library না)
- Python + FastAPI, Render-এ host করা
- সময় database-এ UTC-তে রাখা হয়, দেখানো হয় Asia/Dhaka-তে

## Phase
- [x] Phase 0: Setup (Meta app, test number, token, Supabase, Gemini key, GitHub)
- [ ] Phase 1: Echo bot (`app/main.py`)
- [ ] Phase 2: লেখা থেকে reminder
- [ ] Phase 3: Scheduler
- [ ] Phase 4: Voice message
- [ ] Phase 5: List / cancel / একসাথে একাধিক reminder
- [ ] Phase 6: Hardening

## Settings (environment variables)
`.env.example` দেখুন। Secret কখনো কোডে রাখা হবে না, শুধু Render-এর Environment-এ থাকবে।

## Render-এ চালানোর নিয়ম
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
