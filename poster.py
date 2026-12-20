"""
Telegram Deal Poster — posts the best deals from deals.json (made by scraper.py)
as photo posts with a random caption style. Alternates Amazon / Flipkart.
Remembers what it posted in posted.txt so the same deal at the same price
isn't repeated within REPOST_HOURS.

Test without posting:  DRY_RUN=true py poster.py
"""
import html, json, os, random, time
from datetime import datetime, timezone, timedelta
import requests

def _num(name, default):
    v = (os.environ.get(name) or "").strip()
    return int(v) if v.isdigit() else default

DRY_RUN = os.environ.get("DRY_RUN") == "true"
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHAT_ID   = os.environ.get("CHAT_ID", "")

# ---- Controls: GitHub → Settings → Secrets and variables → Actions → Variables
POSTS_PER_RUN      = _num("POSTS_PER_HOUR", 20)   # posts each run
ACTIVE_FROM_HOUR   = _num("START_HOUR", 8)        # IST, first posting hour (0-23)
ACTIVE_TO_HOUR     = _num("END_HOUR", 23)         # IST, stop at this hour (1-24)
REPOST_AFTER_HOURS = _num("REPOST_HOURS", 24)     # don't repost same product+price within this
MAX_DEAL_AGE_HOURS = 12                           # don't post prices older than this
GAP_SECONDS        = 3                            # keep >= 3 (Telegram limit ~20 msgs/min)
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
def main():
    if not (ACTIVE_FROM_HOUR <= datetime.now(IST).hour < ACTIVE_TO_HOUR) \
       and os.environ.get("FORCE_RUN") != "true" and not DRY_RUN:
        print("Outside posting hours, skipping.")
        return
    if not DRY_RUN and not (BOT_TOKEN and CHAT_ID):
        raise SystemExit("BOT_TOKEN / CHAT_ID not set")
    if not os.path.exists(DEALS_FILE):
        raise SystemExit("deals.json missing — run scraper.py first")

    with open(DEALS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    age_h = (time.time() - data["scraped_at"]) / 3600
    if age_h > MAX_DEAL_AGE_HOURS:
        raise SystemExit(f"deals.json is {age_h:.0f}h old — prices may be wrong, not posting")

    hist = load_history()
    recent = time.time() - REPOST_AFTER_HOURS * 3600
    sent, remaining = 0, 0
    try:
        for d in pick_order(data["deals"]):
            key = f"{d['platform']}:{d['id']}|{d['price']}"
            if hist.get(key, 0) >= recent:
                continue
            if sent >= POSTS_PER_RUN:
                remaining += 1
                continue
            if send(d):
                if not DRY_RUN:
                    hist[key] = int(time.time())
                sent += 1
                print(f"   Posted {sent}: [{d['platform']}] {d['discount']}% ₹{d['price']} {d['title'][:50]}")
            if not DRY_RUN:
                time.sleep(GAP_SECONDS)
    finally:
        if not DRY_RUN:
            save_history(hist)

    print(f"Settings: {POSTS_PER_RUN}/run, {ACTIVE_FROM_HOUR}:00-{ACTIVE_TO_HOUR}:00 IST, "
          f"repost after {REPOST_AFTER_HOURS}h")
    print(f"Done. Posted {sent} this run. Fresh deals still waiting: {remaining}")


if __name__ == "__main__":
    main()
