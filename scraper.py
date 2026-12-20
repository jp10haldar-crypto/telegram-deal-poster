"""
Deal scraper — collects the best Amazon.in + Flipkart deals listed in sources.txt
and saves them to deals.json (sorted best first). No Google Sheet needed.

Run locally:  py scraper.py
"""
import json, os, random, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import urllib.parse as up
import requests

SOURCES_FILE = "sources.txt"
DEALS_FILE   = "deals.json"

def _num(name, default):
    v = (os.environ.get(name) or "").strip()
    return int(v) if v.isdigit() else default

MIN_DISCOUNT = _num("MIN_DISCOUNT", 50)   # % off, deals below this are ignored
MIN_PRICE    = _num("MIN_PRICE", 99)      # ₹, skip very cheap items
MIN_RATING   = 3.5                        # skip badly rated items (when a rating exists)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}
_local = threading.local()

def session():
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers.update(HEADERS)
    return _local.s

# Amazon.in deal departments (names as shown on amazon.in/deals → Department filter)
AMAZON_DEPARTMENTS = {
    "all": None,
    "amazon devices & accessories": "12621640031",
    "baby": "1571275031",
    "bags, wallets and luggage": "2454170031",
    "beauty": "1355017031",
    "books": "976390031",
    "car & motorbike": "4772061031",
    "clothing & accessories": "1571272031",
    "computers & accessories": "976393031",
    "electronics": "976420031",
    "fashion": "6648218031",
    "grocery & gourmet foods": "2454179031",
    "health & personal care": "1350385031",
    "home & kitchen": "976443031",
    "home improvement": "3704993031",
    "jewellery": "1951049031",
    "musical instruments": "3677698031",
    "office products": "2454173031",
    "pet supplies": "4740420031",
    "shoes & handbags": "1571284031",
    "sports, fitness & outdoors": "1984444031",
    "toys & games": "1350381031",
    "video games": "976461031",
}


def fetch(url, params=None):
    """GET a page with 2 retries. Returns text or None."""
    for attempt in range(3):
        try:
            r = session().get(url, params=params, timeout=30)
            r.encoding = "utf-8"
            if r.status_code == 200:
                return r.text
            print(f"   HTTP {r.status_code} (attempt {attempt + 1})")
        except requests.RequestException as e:
            print(f"   {type(e).__name__} (attempt {attempt + 1})")
        time.sleep(5 + attempt * 5)
    return None


def embedded_json(html, marker):
    """Decode the JSON object that follows `marker` in the page source."""
    k = html.find(marker)
    if k < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(html[html.find("{", k):])
        return obj
    except ValueError:
        return None


# ---------------------------------------------------------------- Amazon
def scrape_amazon(department):
    dept_id = AMAZON_DEPARTMENTS.get(department.lower())
    if department.lower() not in AMAZON_DEPARTMENTS:
        print(f"   Unknown Amazon department '{department}'. "
              f"Use one of: {', '.join(AMAZON_DEPARTMENTS)}")
        return []
    state = {"rangeRefinementFilters": {"percentOff": {"min": MIN_DISCOUNT, "max": 100}}}
    if dept_id:
        state["refinementFilters"] = {"departments": [dept_id]}
    widget = json.dumps({"state": state, "version": 1}, separators=(",", ":"))
    html = fetch("https://www.amazon.in/deals?discounts-widget=" + up.quote(widget))
    if not html:
        return []
    data = embedded_json(html, '"productSearchResponse":')
    if data is None:
        print("   Amazon returned no deal data (probably a bot check page)")
        return []

    deals = []
    for p in data.get("products", []):
        price = (p.get("price") or {})
        pay   = _float((price.get("priceToPay") or {}).get("price"))
        mrp   = _float((price.get("basisPrice") or {}).get("price"))
        asin  = p.get("asin")
        if not (asin and pay and mrp) or mrp <= pay:
            continue
        img = ((p.get("image") or {}).get("hiRes") or (p.get("image") or {}).get("lowRes") or {})
        rating = (p.get("customerReviews") or {})
        deal_type = ((p.get("dealDetails") or {}).get("type") or "").replace("_", " ").title()
        deals.append({
            "platform": "Amazon",
            "id": asin,
            "title": p.get("title", "").strip(),
            "price": int(pay),
            "mrp": int(mrp),
            "discount": round((mrp - pay) * 100 / mrp),
            "rating": _float((rating.get("rating") or {}).get("shortDisplayString")),
            "rating_count": (rating.get("count") or {}).get("value") or 0,
            "image": f"{img['baseUrl']}._SL800_.{img.get('extension', 'jpg')}" if img.get("baseUrl") else "",
            "link": f"https://www.amazon.in/dp/{asin}",
            "deal_type": deal_type,
            "category": department.title(),
        })
    return deals


# ---------------------------------------------------------------- Flipkart
def scrape_flipkart(target):
    if target.startswith("http"):                    # any Flipkart listing/search URL
        url, params = target, None
    else:                                            # a search word, e.g. "smartwatch"
        url = "https://www.flipkart.com/search"
        params = {"q": target, "sort": "popularity",
                  "p[]": "facets.discount_range_v1[]=50% or more"}
    html = fetch(url, params)
    if not html:
        return []
    state = embedded_json(html, "window.__INITIAL_STATE__")
    if state is None:
        print("   Flipkart returned no product data (probably blocked)")
        return []

    found = []
    def walk(x):
        if isinstance(x, dict):
            if "titles" in x and "pricing" in x and "baseUrl" in x:
                found.append(x)
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(state)

    deals = []
    for p in found:
        prices = (p.get("pricing") or {}).get("prices") or []
        mrp = _float(next((v.get("value") for v in prices if v.get("strikeOff")), None))
        pay = _float(next((v.get("value") for v in prices if not v.get("strikeOff")), None))
        if not (pay and mrp) or mrp <= pay:
            continue
        if (p.get("availability") or {}).get("displayState") not in (None, "IN_STOCK"):
            continue
        images = (p.get("media") or {}).get("images") or []
        image = ""
        if images:
            image = (images[0]["url"].replace("{@width}", "832").replace("{@height}", "832")
                     .replace("{@quality}", "70").replace("http://", "https://"))
        rating = p.get("rating") or {}
        deals.append({
            "platform": "Flipkart",
            "id": p.get("id"),
            "title": (p.get("titles") or {}).get("title", "").strip(),
            "price": int(pay),
            "mrp": int(mrp),
            "discount": round((mrp - pay) * 100 / mrp),
            "rating": _float(rating.get("average")),
            "rating_count": rating.get("count") or 0,
            "image": image,
            "link": "https://www.flipkart.com" + p["baseUrl"].split("&")[0],
            "deal_type": "",
            "category": target if not target.startswith("http") else "",
        })
    return deals


# ---------------------------------------------------------------- main
def _float(v):
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return None


def score(d):
    """Higher = better deal. Discount matters most; good ratings and popularity help."""
    s = d["discount"]
    if d["rating"] and d["rating_count"] >= 50:          # trust ratings with enough reviews
        s += (d["rating"] - 3.5) * 10
    if d["rating_count"]:
        s += min(len(str(int(d["rating_count"]))), 6)      # popularity: 10→2 … 100k→6
    if "Lightning" in d["deal_type"]:
        s += 5
    return round(s, 1)


def load_sources():
    sources = []
    with open(SOURCES_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            site, _, target = line.partition(":")
            site, target = site.strip().lower(), target.strip()
            if site in ("amazon", "flipkart") and target:
                sources.append((site, target))
            else:
                print(f"Ignoring line in {SOURCES_FILE}: {line}")
    return sources


def scrape_site(site, targets):
    """Scrape one site's sources one after another (polite pace). Returns (results, log)."""
    results, log = [], []
    for target in targets:
        found = scrape_amazon(target) if site == "amazon" else scrape_flipkart(target)
        results.append((target, found))
        log.append(f"{site.title()}: {target} → found {len(found)}")
        time.sleep(random.uniform(2, 4))
    return results, log


def main():
    ist_hour = datetime.now(timezone(timedelta(hours=5, minutes=30))).hour
    if not (_num("START_HOUR", 8) <= ist_hour < _num("END_HOUR", 23)) \
       and os.environ.get("FORCE_RUN") != "true" and os.environ.get("GITHUB_ACTIONS"):
        print("Outside posting hours, skipping scrape.")
        return
    sources = load_sources()
    per_site = {}
    for site, target in sources:
        per_site.setdefault(site, []).append(target)

    # Amazon and Flipkart are scraped at the same time (each site still one page at a time)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {site: pool.submit(scrape_site, site, targets) for site, targets in per_site.items()}
        outputs = {site: job.result() for site, job in jobs.items()}

    all_deals, seen, failed = [], set(), 0
    for site in per_site:
        results, log = outputs[site]
        print("\n".join(log))
        for target, found in results:
            failed += not found
            for d in found:
                key = f"{d['platform']}:{d['id']}"
                if key in seen or not d["title"]:
                    continue
                if d["discount"] < MIN_DISCOUNT or d["price"] < MIN_PRICE:
                    continue
                if d["rating"] is not None and d["rating"] < MIN_RATING:
                    continue
                seen.add(key)
                d["score"] = score(d)
                all_deals.append(d)

    all_deals.sort(key=lambda d: d["score"], reverse=True)
    by_site = {}
    for d in all_deals:
        by_site[d["platform"]] = by_site.get(d["platform"], 0) + 1
    print(f"\nTotal deals: {len(all_deals)} {by_site}  (failed sources: {failed}/{len(sources)})")

    if not all_deals:
        print("Nothing scraped — keeping the previous deals.json")
        sys.exit(1)
    with open(DEALS_FILE, "w", encoding="utf-8") as f:
        json.dump({"scraped_at": int(time.time()), "deals": all_deals}, f,
                  ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
