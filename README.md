# telegram-deal-poster

Fully automatic deal channel: **scrape Amazon.in + Flipkart → pick the best deals → post to Telegram**.
Runs free on GitHub Actions. No Colab, no Google Sheet.

## How it works
Each GitHub run lasts ~5h40m (or until END_HOUR) and a new one is always queued to take over:
1. `scraper.py` reads `sources.txt`, scrapes Amazon "Today's Deals" + Flipkart searches,
   keeps deals with ≥ 50% off and decent ratings, ranks them → `deals.json`
   (re-scraped every 2 h for fresh prices)
2. `poster.py` posts one deal every 3 min (photo + random caption), alternating Amazon/Flipkart,
   and records them in `posted.txt` so the same deal/price isn't repeated within 24 h.
   ≈ 300 posts/day between 8:00 and 23:00 IST.

## Change what gets posted
- **Categories / searches:** edit `sources.txt` (instructions inside).
- **Settings:** GitHub → Settings → Secrets and variables → Actions → **Variables**

| Variable | Default | Meaning |
|---|---|---|
| `POST_GAP_MINUTES` | 3 | minutes between posts |
| `RESCRAPE_HOURS` | 2 | how often prices are refreshed |
| `START_HOUR` / `END_HOUR` | 8 / 23 | posting window (IST) |
| `REPOST_HOURS` | 24 | wait before reposting the same deal at the same price |
| `MIN_DISCOUNT` | 50 | minimum % off |
| `MIN_PRICE` | 99 | skip items cheaper than this (₹) |

Secrets needed: `BOT_TOKEN`, `CHAT_ID`.

## Test on your PC
```
py -m pip install requests
$env:DRY_RUN="true"; $env:TEST_POSTS="5"; py poster.py   # PowerShell: scrapes, prints 5 posts, sends nothing
```
Quick live test on GitHub: Actions → Telegram Deal Poster → Run workflow → test_posts = 3, force = ✔.
The latest `deals.json` from GitHub is downloadable from each Actions run → Artifacts.
