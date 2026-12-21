"""
Telegram Deal Poster — scrapes Amazon + Flipkart (scraper.py), then posts the best
deals one by one as photo posts with a random caption style, alternating platforms.
Remembers what it posted in posted.txt so the same deal at the same price
isn't repeated within REPOST_HOURS.

Test without posting:  DRY_RUN=true TEST_POSTS=3 py poster.py
"""
import html, json, os, random, subprocess, time
from datetime import datetime, timezone, timedelta
import requests
import scraper

def _num(name, default):
    v = (os.environ.get(name) or "").strip()
    return int(v) if v.isdigit() else default

DRY_RUN = os.environ.get("DRY_RUN") == "true"
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHAT_ID   = os.environ.get("CHAT_ID", "")

# ---- Controls: GitHub → Settings → Secrets and variables → Actions → Variables
POST_GAP_MINUTES   = _num("POST_GAP_MINUTES", 3)  # one post every N minutes
RESCRAPE_HOURS     = _num("RESCRAPE_HOURS", 2)    # fetch fresh prices this often
RUN_MINUTES        = _num("RUN_MINUTES", 340)     # one GitHub run lasts this long (max ~350)
ACTIVE_FROM_HOUR   = _num("START_HOUR", 8)        # IST, first posting hour (0-23)
ACTIVE_TO_HOUR     = _num("END_HOUR", 23)         # IST, stop at this hour (1-24)
REPOST_AFTER_HOURS = _num("REPOST_HOURS", 24)     # don't repost same product+price within this
MAX_DEAL_AGE_HOURS = 12                           # don't post prices older than this
GAP_SECONDS        = 3                            # gap for quick test runs
KEEP_HISTORY_DAYS  = 7
POSTED_FILE        = "posted.txt"
DEALS_FILE         = "deals.json"

IST = timezone(timedelta(hours=5, minutes=30))

# ---------------------------------------------------------------- captions
HEADERS = [
    "🔥 <b>LOOT DEAL</b> 🔥", "⚡ <b>PRICE DROP ALERT</b> ⚡", "🛒 <b>DEAL OF THE DAY</b>",
    "💥 <b>MEGA DISCOUNT</b> 💥", "🤑 <b>STEAL DEAL</b>", "🚨 <b>HOT DEAL</b> 🚨",
    "🎯 <b>BEST PRICE NOW</b>", "😱 <b>CRAZY OFFER</b>", "💸 <b>BIG SAVINGS</b>",
    "✨ <b>TODAY'S PICK</b> ✨",
]
LIGHTNING_HEADERS = ["⚡ <b>LIGHTNING DEAL</b> ⚡ (limited time!)", "⏳ <b>HURRY! LIGHTNING DEAL</b>"]
PRICE_LINES = [
    "💰 Deal Price: <b>₹{price}</b>\n❌ MRP: <s>₹{mrp}</s>\n🏷 <b>{discount}% OFF</b>",
    "✅ Now only <b>₹{price}</b> <s>₹{mrp}</s>  ({discount}% off)",
    "🔻 <b>{discount}% OFF</b> → Just <b>₹{price}</b> (MRP <s>₹{mrp}</s>)",
    "💵 Price: <b>₹{price}</b>  |  MRP: <s>₹{mrp}</s>\n🎉 You save ₹{save} ({discount}%)",
]
CALLS = [
    "👉 Buy now on {platform}:", "🛍 Grab it on {platform}:", "🏃 Hurry, price may go up!",
    "👇 Get it here ({platform}):", "⏰ Limited stock — order now:",
]
FOOTERS = ["", "", "#deals #offers #{platform_tag}", "#lootdeal #{platform_tag}",
           "Share with friends who love deals ❤️"]


def money(v):
    """Indian number format: 123456 → 1,23,456"""
    s = str(int(v))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def make_caption(d):
    title = d["title"]
    if len(title) > 110:
        title = title[:107].rsplit(" ", 1)[0] + "…"
    header = random.choice(LIGHTNING_HEADERS if "Lightning" in d.get("deal_type", "") else HEADERS)
    lines = [header, "", f"<b>{html.escape(title)}</b>", ""]
    lines.append(random.choice(PRICE_LINES).format(
        price=money(d["price"]), mrp=money(d["mrp"]),
        discount=d["discount"], save=money(d["mrp"] - d["price"])))
    if d.get("rating") and d.get("rating_count", 0) >= 20:
        lines.append(f"⭐ {d['rating']}/5 ({money(d['rating_count'])} ratings)")
    lines += ["", random.choice(CALLS).format(platform=d["platform"]),
              html.escape(d["link"])]
    footer = random.choice(FOOTERS).format(platform_tag=d["platform"].lower())
    if footer:
        lines += ["", footer]
    return "\n".join(lines)


# ---------------------------------------------------------------- telegram
def tg(method, payload):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    for attempt in range(3):
        try:
            r = requests.post(url, json=payload, timeout=30)
        except requests.RequestException as e:          # network hiccup → retry, don't crash
            print(f"   {type(e).__name__}, retrying…")
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 429:                       # Telegram asked us to slow down
            time.sleep(r.json().get("parameters", {}).get("retry_after", 30) + 1)
            continue
        if not r.ok:
            print(f"   {method} failed:", r.text[:150])
        return r.ok
    return False


def send(d):
    caption = make_caption(d)
    if DRY_RUN:
        print("-" * 50 + "\n" + caption + f"\n[photo: {d['image']}]")
        return True
    if d.get("image") and tg("sendPhoto", {
            "chat_id": CHAT_ID, "photo": d["image"], "caption": caption, "parse_mode": "HTML"}):
        return True
    # Photo failed (bad image link etc.) → plain text post with link preview
    return tg("sendMessage", {
        "chat_id": CHAT_ID, "text": caption, "parse_mode": "HTML",
        "link_preview_options": {"url": d["link"], "prefer_large_media": True,
                                 "show_above_text": True}})


# ---------------------------------------------------------------- history
def load_history():
    """posted.txt lines: <unix_time>|<Platform:id>|<price>"""
    hist = {}
    if os.path.exists(POSTED_FILE):
        with open(POSTED_FILE, encoding="utf-8") as f:
            for line in f:
                ts, _, key = line.strip().partition("|")
                if ts.isdigit() and key:
                    hist[key] = max(hist.get(key, 0), int(ts))
    return hist


def save_history(hist):
    cutoff = time.time() - KEEP_HISTORY_DAYS * 86400
    with open(POSTED_FILE, "w", encoding="utf-8") as f:
        for key, ts in sorted(hist.items(), key=lambda x: x[1]):
            if ts >= cutoff:
                f.write(f"{ts}|{key}\n")


def pick_order(deals):
    """Best deals first, alternating Amazon / Flipkart so the channel stays mixed."""
    queues = {}
    for d in deals:                                     # deals.json is already best-first
        queues.setdefault(d["platform"], []).append(d)
    order, lists = [], list(queues.values())
    random.shuffle(lists)
    while any(lists):
        for q in lists:
            if q:
                order.append(q.pop(0))
    return order


# ---------------------------------------------------------------- main
def in_hours():
    return ACTIVE_FROM_HOUR <= datetime.now(IST).hour < ACTIVE_TO_HOUR


def deal_key(d):
    return f"{d['platform']}:{d['id']}|{d['price']}"


def refresh_deals():
    """Scrape fresh prices. Returns the deals.json data (old file if the scrape failed)."""
    try:
        scraper.main()
    except SystemExit:
        print("Scrape failed — using the previous deal list if it's fresh enough")
    except Exception as e:                                   # never let a scrape crash the bot
        print(f"Scrape error: {type(e).__name__}: {e}")
    if not os.path.exists(DEALS_FILE):
        return None
    with open(DEALS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    age_h = (time.time() - data["scraped_at"]) / 3600
    if age_h > MAX_DEAL_AGE_HOURS:
        print(f"deals.json is {age_h:.0f}h old — prices may be wrong, not posting")
        return None
    return data


def _git(cmd):
    return subprocess.run("git " + cmd, shell=True, capture_output=True, text=True)


def sync_history(hist):
    """
    Merge our posted list with the one on GitHub (another run may have saved too),
    then commit + push just posted.txt. Updates `hist` in place with the merged result.
    """
    if not os.environ.get("GITHUB_ACTIONS") or DRY_RUN:
        save_history(hist)
        return
    for attempt in range(4):
        _git("fetch -q origin main")
        remote = _git("show origin/main:posted.txt").stdout
        for line in remote.splitlines():
            ts, _, key = line.strip().partition("|")
            if ts.isdigit() and key:
                hist[key] = max(hist.get(key, 0), int(ts))
        save_history(hist)
        _git("reset -q origin/main")              # start from GitHub's latest, keep our files
        _git("add posted.txt")
        if _git("diff --cached --quiet").returncode == 0:
            return                                # nothing new to save
        _git(f'commit -q -m "Posted batch {datetime.now(timezone.utc):%Y-%m-%d_%H%M}"')
        if _git("push -q origin HEAD:main").returncode == 0:
            return
        print("   History push rejected, retrying…")
        time.sleep(5 + attempt * 5)
    print("   Could not save history to GitHub")


def should_continue():
    """Used by the workflow: start the next run if we're still inside posting hours."""
    return in_hours() and not _num("TEST_POSTS", 0)


def main():
    """
    Runs for up to RUN_MINUTES: posts one deal every POST_GAP_MINUTES,
    re-scrapes every RESCRAPE_HOURS, stops at END_HOUR (IST).
    TEST_POSTS=N → post N deals right away and exit (manual test runs).
    """
    force = os.environ.get("FORCE_RUN") == "true" or DRY_RUN
    if not in_hours() and not force:
        print("Outside posting hours, skipping.")
        return
    if not DRY_RUN and not (BOT_TOKEN and CHAT_ID):
        raise SystemExit("BOT_TOKEN / CHAT_ID not set")

    test_posts = _num("TEST_POSTS", 0)
    deadline = time.time() + RUN_MINUTES * 60
    hist = load_history()
    data, queue, scraped = None, [], 0
    sent, last_push = 0, time.time()
    print(f"Settings: 1 post every {POST_GAP_MINUTES} min, {ACTIVE_FROM_HOUR}:00-{ACTIVE_TO_HOUR}:00 IST, "
          f"re-scrape every {RESCRAPE_HOURS}h, repost after {REPOST_AFTER_HOURS}h")
    try:
        while time.time() < deadline and (in_hours() or force):
            if data is None or time.time() - scraped >= RESCRAPE_HOURS * 3600 or not queue:
                if data is None or time.time() - scraped >= RESCRAPE_HOURS * 3600:
                    data, scraped = refresh_deals(), time.time()
                recent = time.time() - REPOST_AFTER_HOURS * 3600
                queue = [d for d in pick_order(data["deals"] if data else [])
                         if hist.get(deal_key(d), 0) < recent]
                print(f"{len(queue)} fresh deals in queue")
                if not queue:
                    if test_posts:
                        break
                    print("Nothing new to post — waiting for next scrape")
                    time.sleep(min(RESCRAPE_HOURS * 3600, max(0, deadline - time.time())))
                    scraped = 0                       # force a re-scrape after waiting
                    continue

            started = time.time()
            d = queue.pop(0)
            if hist.get(deal_key(d), 0) >= time.time() - REPOST_AFTER_HOURS * 3600:
                continue                              # posted meanwhile (e.g. by another run)
            if send(d):
                if not DRY_RUN:
                    hist[deal_key(d)] = int(time.time())
                sent += 1
                print(f"   Posted {sent}: [{d['platform']}] {d['discount']}% ₹{d['price']} {d['title'][:50]}")
            if test_posts and sent >= test_posts:
                break
            if time.time() - last_push > 30 * 60:     # save progress every 30 min
                sync_history(hist)
                last_push = time.time()
            gap = GAP_SECONDS if (test_posts or DRY_RUN) else POST_GAP_MINUTES * 60
            time.sleep(max(0, gap - (time.time() - started)))
    finally:
        if not DRY_RUN:
            sync_history(hist)
    print(f"Done. Posted {sent} this run.")


if __name__ == "__main__":
    main()
