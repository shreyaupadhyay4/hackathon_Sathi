# Aapatkaal Saathi — Release & Debug Plan

## Summary

This plan covers the remaining fixes and deployment steps to make the project production-ready for a hackathon demo. Most features are already implemented; this plan addresses the final polish items.

## Already Completed (from prior sessions)

- All 6 high-impact features (Golden Panic Mode, CPR Pacer, Bystander Helper, ER Handover QR, Load Sample Incident, Community Hospital Checks)
- SQLite WAL mode + busy_timeout + safe connection lifecycle
- `/api/readyz` readiness endpoint
- Multiple worker guard in lifespan
- Emergency helpline numbers (112, 108, 181, 1930, 15100) in UI
- Service Worker v38 with track.html caching
- Gemini model upgraded to gemini-1.5-flash (vision-capable)
- Separate English/हिन्दी language buttons
- Demo banner text visibility fixes
- UI polish (SOS panel, CPR beat animation, offline badge, skip-link)
- README updated with 60-second overview and deployment guide

## Remaining Issues to Fix

### 1. render.yaml — Update GEMINI_MODEL default
- **File:** `render.yaml:11`
- **Issue:** Still references `gemini-3.5-flash-lite` but we changed default to `gemini-1.5-flash`
- **Fix:** Update value to `gemini-1.5-flash`

### 2. Tests — Add /readyz endpoint test
- **File:** `tests/test_core.py` (append near end of test_api_flow_demo_mode or as standalone)
- **Issue:** No test for the new `/api/readyz` endpoint
- **Fix:** Add test verifying readyz returns `ready: true`, `db: true`, and `status` fields

### 3. Tests — Add emergency numbers verification
- **File:** `tests/smoke.py`
- **Issue:** Smoke test doesn't check for emergency helpline numbers 181, 1930, 15100
- **Fix:** Add assertions: `assert "181" in page and "1930" in page and "15100" in page`

### 4. README — Add emergency numbers to honest limits section
- **File:** `README.md` (Honest limits section)
- **Issue:** Emergency numbers 181, 1930, 15100 not documented
- **Fix:** Add bullet: "Emergency helpline numbers (112, 108, 181 women, 1930 cyber crime, 15100 senior citizen) are always visible in the app header."

### 5. Verify /readyz works at runtime
- **Issue:** Server needs restart to pick up the new endpoint
- **Fix:** Restart server, verify both /api/health and /api/readyz respond 200 with correct JSON

### 6. render.yaml — Add GEMINI_VISION_MODEL env var
- **File:** `render.yaml`
- **Issue:** New GEMINI_VISION_MODEL setting not documented in render.yaml
- **Fix:** Add env var entry with empty default (inherits GEMINI_MODEL)

### 7. render.yaml — Add missing env vars
- **File:** `render.yaml`
- **Issue:** Missing PUBLIC_BASE_URL, GEMINI_API_KEY, TELEGRAM_BOT_TOKEN, FORWARDED_ALLOW_IPS, DB_PATH
- **Fix:** Add env var entries for each (with sync: false for secrets)

## Validation Plan

1. Run `python -m pytest -q` — all 42+ tests must pass
2. Run `python -m compileall -q backend tests` — no syntax errors
3. Start server and run `python tests/smoke.py http://127.0.0.1:8000`
4. Verify `/api/health` returns `{"ok": true}`
5. Verify `/api/readyz` returns `{"ready": true, "db": true}`

## Deployment Steps

### Git Commands
```bash
git add -A
git commit -m "Release: audit fixes, SQLite WAL, readyz, emergency helplines, README"
git push origin main
```

### Render Deployment
1. Push to GitHub
2. Render Dashboard → New → Blueprint → Connect repo
3. Enter CONTACT_EMAIL when prompted
4. (Optional) Add GEMINI_API_KEY in Environment
5. Deploy — HTTPS URL in ~2 minutes

### Verification
- Visit `/api/health` → `{"ok": true}`
- Visit `/api/readyz` → `{"ready": true, "db": true}`
- Test on phone over HTTPS
- Test offline mode (airplane mode)
- Test "Load Sample Incident (Panipat GPS)" button

## Open Questions

None — all decisions are resolved. The project is ready for implementation.
