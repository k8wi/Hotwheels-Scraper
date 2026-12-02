# Hot Wheels Stock Monitor (Web App + Supabase + Render)

Mobile-first FastAPI web app that scrapes Indian retail sites on demand when you tap **Refresh**, classifies castings into priority tiers (`Tier 1`: TH/STH/Premium, `Tier 2`: Mainline real/unmatched, `Tier 3`: Fantasy), detects new and restocked items in Supabase, and renders lazy-loaded CDN thumbnails with **zero** Supabase Storage or image egress.

## Architecture

```text
hotwheels-monitor/
  app/
    main.py              # FastAPI routes, token auth, templates/static
    jobs.py              # single-run background refresh & progress tracker
    db.py                # Supabase PostgREST client (server-side service_role)
    diff.py              # NEW / RESTOCK / PRICE_DROP / OUT_OF_STOCK diffing
    classify.py          # rapidfuzz casting matcher + priority tiers (1/2/3)
    filters.py           # Hot Wheels car-only filter
    notifier.py          # optional Telegram alerts
    scrapers/
      base.py            # BaseScraper interface + lazy Playwright fallback
      firstcry.py        # FirstCry HTTP+JSON + Playwright fallback
    templates/index.html # mobile-first PWA UI
    static/              # app.css, app.js, manifest.json
  data/castings.csv      # Hot Wheels castings knowledge base
  scripts/
    schema.sql           # Supabase tables, indexes, and RLS
    import_castings.py   # upserts data/castings.csv into Supabase
  Dockerfile
  render.yaml
```

## Setup

### 1. Create Supabase tables and add a user
1. Open your Supabase project → **SQL Editor**.
2. Paste and run [`scripts/schema.sql`](scripts/schema.sql).
   - All tables (`users`, `addresses`, `castings`, `products`, `events`, `runs`, `site_status`, `site_sessions`) have Row Level Security enabled and are accessed strictly server-side using `SUPABASE_SERVICE_ROLE_KEY`.
   - `products`, `runs`, `events`, and `site_status` are scoped per `address_id`, so different users/pincodes never overwrite each other.
   - Automatic pruning runs after each refresh (finished runs > 14 days, seen events > 30 days, stale OOS products > 60 days) to keep DB usage small.
3. Add a login user directly in Supabase SQL Editor (or Table Editor → `users`):
   ```sql
   insert into users (username, password)
   values ('yourname', 'yourpassword');
   ```
   After signing in on the web UI, add your delivery pincode(s) (e.g. `Home` / `560043`) from the address bar.
   - Note: Supabase Free Tier projects can pause after inactivity. If the app reports `Supabase unreachable`, open the Supabase dashboard to unpause the project.

### 2. Import the castings knowledge base
```powershell
cd c:\Users\k8wi\Apps\hotwheels-monitor
.\venv\Scripts\python.exe scripts/import_castings.py
```

### 3. Run locally
```powershell
.\venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```
Open `http://localhost:8000`, sign in with the username & password you added to `users`, and tap **Refresh**.

### 4. Run tests
```powershell
.\venv\Scripts\python.exe -m pytest -v
```

## Deploy on Render

1. Push the repository to GitHub (never commit `.env` — it is in `.gitignore`).
2. In Render, create a **Blueprint** or **Docker Web Service** using `Dockerfile` / `render.yaml` (`healthCheckPath: /health`).
3. Set the secret env vars in Render Dashboard:
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY`
   - `ACCESS_TOKEN` (used as the session signing secret & optional API bearer token)
   - Optional: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
4. Open the Render URL on your phone, sign in with your DB `users` credentials, and use **Add to Home Screen** (PWA manifest included).
