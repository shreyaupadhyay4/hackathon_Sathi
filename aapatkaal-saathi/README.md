# Aapatkaal Saathi · आपातकाल साथी

One-screen emergency helper for the first 10 minutes of an accident or medical emergency.
Hindi + English. Real OpenStreetMap data. Core app works without API keys.

**Live URL:** https://hackathon-sathi.onrender.com

## Features

| Feature | How it works |
|---|---|
| **SOS / Golden 10-Minute Help** | One-tap SOS gets GPS, shows 112 call script (Hindi+English), SMS/copy/share handover, nearby hospitals, quick first-aid cards, responder/bystander mode, ER handover QR |
| **Emergency helplines** | Quick-call cards for 112 (Emergency), 108 (Ambulance), 181 (Women), 1930 (Cyber), 15100 (Legal) |
| **What is happening? / Gemini** | Optional Gemini text/voice guidance: immediate steps tailored to issue, 2-3 "Avoid right now" guardrails, issue-specific red flags, 112 reminder. No diagnosis/prescribing/doses |
| **Gemini Live** | Live voice session via app WebSocket relay to Gemini; clean mic permission/error states; same safety guardrails |
| **Medicine label reader** | Photo sent to Gemini vision model; extracts visible name/strength/expiry/warnings only; unclear -> pharmacist/clinician |
| **Nearby services** | Overpass/Nominatim with fallbacks, caching, timeout handling; hospitals/clinics/pharmacies/police; Google Maps/Osm links; community open/closed checks |
| **Walk with me** | Server-side timer; 30s "Are you okay?" check-in before alert; extend/safe/panic/duress; alerts contacts with live track link/battery when available |
| **Safety contacts** | Telegram deep-link contacts (real mode) or demo-mode in-app simulated alerts; explicit invite/consent flow |
| **Offline/PWA** | Service Worker caches app shell/first-aid/cards; 112/helplines and copy/SMS handover usable with cached shell; last nearby list in localStorage |
| **Privacy** | SHA-256 device tokens, no raw phone/PII in app logs, strict-origin referrer, no-access-log, Gemini prompts exclude GPS/contacts/device token |

## Project Structure

```text
aapatkaal-saathi/
  backend/            FastAPI app: main.py, config.py, db.py, gemini.py, overpass.py,
                      ratelimit.py, telegram.py, walk.py
  frontend/           index.html, app.js, style.css, sw.js, firstaid.json, track.html, qr.js, manifest/icon
  data/               SQLite DB (local/dev; ephemeral on Render free tier unless persistent disk)
  tests/              pytest suite, smoke.py, evaluate_gemini.py
  Dockerfile
  render.yaml
  .env.example
  README.md
```

## Environment Variables

See `.env.example`. Key vars:

| Variable | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Real Telegram alerts; empty = demo mode |
| `GEMINI_API_KEY` | Optional Gemini text/voice/vision; core app works without it |
| `GEMINI_MODEL` | Default `gemini-3.5-flash-lite` |
| `GEMINI_VISION_MODEL` | Medicine photo OCR; defaults to `GEMINI_MODEL` |
| `PUBLIC_BASE_URL` | Trusted public HTTPS URL for share links (Render auto-detected if set) |
| `CONTACT_EMAIL` | Required by OSM Overpass/Nominatim usage policy |
| `FORWARDED_ALLOW_IPS` | Trusted proxy IPs; Render blueprint uses `*` at managed edge |
| `DB_PATH` | SQLite path (default `data/app.db`) |
| `DATABASE_URL` | Optional PostgreSQL URL placeholder (SQLite default when empty) |
| `CORS_ORIGINS` | Optional comma-separated origins; empty = same-origin |

## Local Run

```bash
cd aapatkaal-saathi
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
copy .env.example .env   # or cp
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Or use `run.ps1` / `run.sh`. GPS on phones requires HTTPS; use Cloudflare tunnel for device testing:

```bash
cloudflared tunnel --url http://localhost:8000
```

## Render Deployment

1. Push repo to GitHub.
2. Render → New → Blueprint, connect repo (`render.yaml`).
3. Set `CONTACT_EMAIL`; optionally `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `PUBLIC_BASE_URL`.
4. Deploy and verify `/api/health` and `/api/readyz`.

Render start command (Dockerfile): `uvicorn backend.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}" --no-access-log`

**Free-tier notes:** SQLite data is ephemeral on redeploy/spin-down; first request after idle can take ~1 minute (cold start). Create contacts after deploy. For production persistence, use managed Postgres (`DATABASE_URL`) and durable job/worker setup.

## Verification

```bash
python -m pytest -q
python -m compileall -q backend tests
python -m ruff check backend tests --select E4,E7,E9,F
python tests/smoke.py http://127.0.0.1:8000
```

## Safety / Limits

- Not a replacement for 112 or certified medical dispatch.
- AI guidance can be wrong; no diagnosis, no medicine/dosage prescriptions, no risky interventions.
- OSM data can be incomplete/stale; verify hospital availability by calling.
- 108 coverage varies by state; if unavailable call 112.
- Telegram alerts require contacts to start the bot; demo mode simulates alerts only in-app.

## Data & Credits

Map data © OpenStreetMap contributors (ODbL). Overpass/Nominatim for place lookups.
