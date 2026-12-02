# Hot Wheels Stock Monitor: Build Spec

## Goal
Build a Python tool that periodically searches for "hot wheels" on several Indian shopping sites, detects **new products** or **items that came back in stock**, and sends an instant alert (Telegram). It runs unattended on a schedule.

## Target sites (build in this order)
1. **FirstCry** (stable, standard web pages)
2. **BigBasket** (stable, needs delivery pincode)
3. **Blinkit** (hard: app-first, pincode-based, bot detection)
4. **Zepto** (hard: same as above)
5. **Swiggy Instamart** (hard: same as above)

Each site must be a separate module behind a common interface so one site breaking never stops the others.

## Tech stack
- Python 3.11+
- Playwright (Python) for browser automation
- SQLite or a simple `state/<site>.json` for snapshots
- `python-telegram-bot` or plain `requests` for Telegram alerts
- `python-dotenv` for config
- Scheduling: cron / Task Scheduler / GitHub Actions (configurable, see below)

## Project structure
```
hotwheels-monitor/
  main.py                # runs all enabled scrapers, diffs, alerts
  config.py              # loads .env + settings
  scrapers/
    base.py              # BaseScraper: search() -> list[Product]
    firstcry.py
    bigbasket.py
    blinkit.py
    zepto.py
    instamart.py
  core/
    models.py            # Product dataclass
    diff.py              # compare current vs previous snapshot
    notifier.py          # Telegram sender
    storage.py           # load/save snapshots
  state/                 # snapshots live here (gitignored)
  auth/                  # saved browser sessions (gitignored)
  save_session.py        # one-time manual login helper
  .env.example
  requirements.txt
  README.md
```

## Data model
```python
@dataclass
class Product:
    site: str
    product_id: str      # stable ID or URL slug
    name: str
    url: str
    price: float | None
    in_stock: bool
    image_url: str | None
```

## Core logic
1. For each enabled site, run `search("hot wheels")` and return a list of `Product`.
2. Load the previous snapshot for that site (empty on first run).
3. Diff:
   - **NEW**: `product_id` not in previous snapshot
   - **RESTOCK**: was `in_stock=False`, now `True`
   - Optionally **PRICE_DROP** (behind a config flag)
4. Send one Telegram message per event (or a grouped message per site) with: site, name, price, link.
5. Save the new snapshot.
6. **First run must not spam**: on the very first run for a site, save the snapshot silently (or send a single "baseline saved: N items" message).

## Login and session handling
- **Default: no login.** Search and stock status are visible without credentials for most sites. Prefer this.
- If a site needs login or location:
  - Provide `save_session.py <site>` that opens a **visible** browser, lets the user log in manually once (OTP etc.), then saves `storage_state` to `auth/<site>.json`.
  - Scrapers reuse that file via `browser.new_context(storage_state=...)`.
  - **Never store passwords in code or plain config.** Reuse saved sessions only.
- Delivery pincode/location must be set per site (from `.env`, e.g. `PINCODE=560001`) and applied in the session before searching. Stock is location-dependent on the quick-commerce sites.

## Anti-bot and reliability requirements
- Headless Chromium with a realistic user agent and viewport.
- Random small delays between actions (1 to 3 s).
- Retry with backoff (max 3 attempts) per site.
- Per-site `try/except`: a failure logs the error and moves on. Do not crash the whole run.
- If a site fails **3 runs in a row**, send one Telegram "scraper X is broken" message (and do not repeat it every run).
- Save a screenshot + HTML to `debug/` on failure.
- Prefer intercepting the site's internal JSON/XHR search responses (via `page.on("response")`) over parsing HTML when possible. It is more stable than CSS selectors.
- Keep selectors and API URLs in one place per scraper so they are easy to fix.
- Run frequency: every 15 to 30 minutes. Do not go below 10 minutes.

## Config (`.env`)
```
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
SEARCH_QUERY=hot wheels
PINCODE=
ENABLED_SITES=firstcry,bigbasket,blinkit,zepto,instamart
HEADLESS=true
ALERT_ON_PRICE_DROP=false
```

## Telegram alert format
```
NEW STOCK: Hot Wheels
Site: Blinkit
Item: Hot Wheels Premium Car Culture (Pack of 1)
Price: Rs 499
Link: <url>
```
Use distinct labels for NEW vs RESTOCK.

## Scheduling
Provide setup instructions in the README for:
- **cron** (Mac/Linux): `*/20 * * * * cd /path && ./venv/bin/python main.py`
- **Windows Task Scheduler**
- **GitHub Actions** (scheduled workflow; note that saved sessions and state need secrets/artifacts or a cache, and quick-commerce sites may block cloud IPs, so a local machine is preferred for those)

## Build order and milestones
1. Project skeleton, models, storage, diff, notifier (test Telegram with a dummy message).
2. FirstCry scraper, end to end, with diff and alerts working.
3. BigBasket scraper with pincode handling.
4. `save_session.py` and session reuse.
5. Blinkit, then Zepto, then Instamart (expect iteration here).
6. Failure alerts, debug dumps, README.

## Acceptance criteria
- `python main.py` runs all enabled sites and exits cleanly even if one site fails.
- Running twice in a row with no site changes sends **zero** alerts the second time.
- Manually deleting an item from `state/<site>.json` and re-running triggers a NEW alert for it.
- Flipping an item to `in_stock: false` in the snapshot triggers a RESTOCK alert on the next run.
- No credentials appear in the repo; `auth/`, `state/`, `debug/`, `.env` are in `.gitignore`.
- README explains setup: install, `playwright install chromium`, create the Telegram bot, get chat ID, save sessions, schedule.

## Constraints and notes
- Automated scraping and logins may violate these sites' terms of service and can get accounts flagged. Keep request volume low and use the logged-out flow wherever possible.
- Quick-commerce sites change their frontends often. Design for easy selector and endpoint updates, and expect occasional fixes.
- Hot Wheels drops sell out within minutes, so alert speed matters more than anything else. Telegram push is the primary channel.
