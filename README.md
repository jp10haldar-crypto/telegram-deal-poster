# telegram-deal-poster

Fully automatic deal channel: **scrape Amazon.in + Flipkart → pick the best deals → post to Telegram**.
Runs free on GitHub Actions. No Colab, no Google Sheet.

## How it works
Each run (scheduled hourly, see `.github/workflows/post.yml`):
1. `scraper.py` reads `sources.txt`, scrapes Amazon "Today's Deals" + Flipkart searches,
   keeps deals with ≥ 50% off and decent ratings, ranks them → `deals.json`
2. `poster.py` posts the next best deals (photo + random caption), alternating Amazon/Flipkart,
   and records them in `posted.txt` so the same deal/price isn't repeated within 24 h.

## Change what gets posted
- **Categories / searches:** edit `sources.txt` (instructions inside).
- **Settings:** GitHub → Settings → Secrets and variables → Actions → **Variables**

| Variable | Default | Meaning |
|---|---|---|
| `POSTS_PER_HOUR` | 20 | posts per run |
| `START_HOUR` / `END_HOUR` | 8 / 23 | posting window (IST) |
| `REPOST_HOURS` | 24 | wait before reposting the same deal at the same price |
| `MIN_DISCOUNT` | 50 | minimum % off |
| `MIN_PRICE` | 99 | skip items cheaper than this (₹) |

Secrets needed: `BOT_TOKEN`, `CHAT_ID`.

## Test on your PC
```
py -m pip install requests
py scraper.py                 # makes deals.json
set DRY_RUN=true && py poster.py   # (PowerShell: $env:DRY_RUN="true"; py poster.py) — prints posts, sends nothing
```
The latest `deals.json` from GitHub is downloadable from each Actions run → Artifacts.
