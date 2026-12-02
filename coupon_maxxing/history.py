"""Purchase history: import coupon_maxxing.com receipts + our own cart adds, find staples.

Staples are descriptive, never restrictive: they tell the planner what this household
buys nearly every trip (and what's probably due), so it can pre-fill the list and ask
"the usuals?" instead of starting from zero.
"""
import json
import re
import statistics
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from . import config

HISTORY_FILE = config.DATA / "history.json"
CARTS_LOG = config.DATA / "cart_log.jsonl"
PRODUCT_CACHE = config.DATA / "product_cache.json"

_UPC_KEYS = ("upc", "baseUpc", "itemUpc", "gtin", "monetizationUpc", "productUpc")
_DESC_KEYS = ("description", "itemDescription", "productName", "name", "receiptDescription",
              "displayName", "title")
_QTY_KEYS = ("quantity", "unitQuantity", "qty", "itemQuantity", "count")
_PRICE_KEYS = ("pricePaid", "totalPricePaid", "extendedPrice", "totalPrice", "netPrice",
               "price", "amount")
_DATE_KEYS = ("transactionDate", "transactionTime", "purchaseDate", "orderDate", "receiptDate",
              "transactionDateTime", "date")
_TRIP_KEYS = ("receiptId", "transactionId", "orderId", "orderNumber", "receiptKey")


def _first(d, keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", []):
            return v
    return None


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        return _num(_first(v, ("value", "amount", "total")))
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:\.\d+)?", v.replace(",", ""))
        return float(m.group()) if m else None
    return None


def _date(v):
    if not v:
        return None
    s = str(v)
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", s)
    if m:
        y = int(m.group(3))
        return date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2))).isoformat()
    return None


def norm_upc(u):
    s = re.sub(r"\D", "", str(u or ""))
    return s.zfill(13) if s else ""


def _is_item(d):
    return isinstance(d, dict) and (_first(d, _UPC_KEYS) is not None
                                    or (_first(d, _DESC_KEYS) and _first(d, _QTY_KEYS) is not None))


def _walk(obj, ctx, out):
    if isinstance(obj, dict):
        ctx = dict(ctx)
        d = _date(_first(obj, _DATE_KEYS))
        if d:
            ctx["date"] = d
        trip = _first(obj, _TRIP_KEYS)
        if trip is not None and not isinstance(trip, (dict, list)):
            ctx["trip"] = str(trip)
        if _is_item(obj) and ctx.get("date"):
            desc = _first(obj, _DESC_KEYS)
            out.append({
                "date": ctx["date"], "trip": ctx.get("trip") or ctx["date"],
                "upc": norm_upc(_first(obj, _UPC_KEYS)),
                "description": desc if isinstance(desc, str) else "",
                "brand": obj.get("brand") if isinstance(obj.get("brand"), str) else "",
                "qty": _num(_first(obj, _QTY_KEYS)) or 1.0,
                "price": _num(_first(obj, _PRICE_KEYS)),
                "source": "kroger.com",
            })
            return
        for v in obj.values():
            _walk(v, ctx, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, ctx, out)


def parse_export(obj):
    """Items from a purchases-bookmarklet export (or any receipt-shaped JSON)."""
    out = []
    if isinstance(obj, dict) and ("details" in obj or "page_json" in obj):
        for part in (obj.get("details") or []) + [p.get("data") for p in obj.get("page_json") or []]:
            _walk(part, {}, out)
    else:
        _walk(obj, {}, out)
    return out


def cart_log_items():
    items = []
    if CARTS_LOG.exists():
        for line in CARTS_LOG.read_text().splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            for i in rec["items"]:
                items.append({"date": rec["date"], "trip": f"cart-{rec['date']}",
                              "upc": norm_upc(i.get("upc")), "description": i.get("description", ""),
                              "brand": i.get("brand", ""), "qty": float(i.get("quantity", 1)),
                              "price": i.get("net"), "source": "km-cart"})
    return items


def log_cart(items, when=None):
    """Append a cart we added via the API (planned purchases)."""
    config.DATA.mkdir(exist_ok=True)
    with CARTS_LOG.open("a") as f:
        f.write(json.dumps({"date": (when or date.today()).isoformat(), "items": items}) + "\n")


def merge(existing, new):
    seen = {(i["trip"], i["upc"], i["description"]) for i in existing}
    out = list(existing)
    for i in new:
        k = (i["trip"], i["upc"], i["description"])
        if k not in seen:
            seen.add(k)
            out.append(i)
    return sorted(out, key=lambda i: i["date"])


def load():
    return (config.read_json(HISTORY_FILE, {}) or {}).get("items", [])


def save(items):
    config.write_private_json(HISTORY_FILE, {
        "updated_at": datetime.now().isoformat(timespec="seconds"), "items": items})


def enrich(items, kroger, limit=150):
    """Fill missing description/brand/category from the Products API by UPC (cached)."""
    cache = config.read_json(PRODUCT_CACHE, {}) or {}
    looked = 0
    for i in items:
        upc = i.get("upc")
        if not upc:
            continue
        if upc not in cache and looked < limit:
            looked += 1
            try:
                p = kroger.product(upc)
                cache[upc] = {"description": p.get("description", ""), "brand": p.get("brand") or "",
                              "categories": p.get("categories") or []}
            except Exception:
                cache[upc] = {}
        info = cache.get(upc) or {}
        i.setdefault("categories", info.get("categories", []))
        if info.get("description"):
            i["description"] = i.get("description") or info["description"]
            i["brand"] = i.get("brand") or info.get("brand", "")
            i["categories"] = info.get("categories", [])
    config.write_private_json(PRODUCT_CACHE, cache)
    return items


# ---------------------------------------------------------------- analysis
def _key(i):
    return i["upc"] or re.sub(r"[^a-z0-9 ]", "", i["description"].lower()).strip()


def staples(items, as_of=None, min_trips=2):
    """Per-product and per-category purchase patterns."""
    as_of = as_of or date.today()
    trips = sorted({(i["trip"], i["date"]) for i in items}, key=lambda t: t[1])
    n_trips = len(trips)
    if not n_trips:
        return {"trips": 0, "items": [], "categories": []}
    first, last = trips[0][1], trips[-1][1]

    by_key = defaultdict(list)
    for i in items:
        by_key[_key(i)].append(i)

    rows = []
    for k, its in by_key.items():
        dates = sorted({i["date"] for i in its})
        if len(dates) < min_trips:
            continue
        gaps = [(date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(dates, dates[1:])]
        cadence = statistics.median(gaps) if gaps else None
        since = (as_of - date.fromisoformat(dates[-1])).days
        prices = [i["price"] / i["qty"] for i in its if i.get("price") and i.get("qty")]
        latest = its[-1]
        rows.append({
            "key": k, "upc": latest["upc"], "description": latest["description"],
            "brand": latest.get("brand", ""), "categories": latest.get("categories", []),
            "times_bought": len(dates), "trip_share": round(len(dates) / n_trips, 2),
            "typical_qty": statistics.median([i["qty"] for i in its]),
            "cadence_days": cadence, "last_bought": dates[-1], "days_since": since,
            "due": bool(cadence and since >= 0.8 * cadence),
            "avg_unit_price": round(statistics.mean(prices), 2) if prices else None,
        })
    rows.sort(key=lambda r: (-r["trip_share"], -r["times_bought"]))

    cat_trips = defaultdict(set)
    for i in items:
        for c in i.get("categories") or ["(uncategorized)"]:
            cat_trips[c].add(i["trip"])
    cats = sorted(({"category": c, "trip_share": round(len(t) / n_trips, 2), "trips": len(t)}
                   for c, t in cat_trips.items()), key=lambda r: -r["trip_share"])
    return {"trips": n_trips, "from": first, "to": last,
            "avg_days_between_trips": round(statistics.median(
                [(date.fromisoformat(b[1]) - date.fromisoformat(a[1])).days
                 for a, b in zip(trips, trips[1:])]), 1) if n_trips > 1 else None,
            "items": rows, "categories": cats}


def load_export_file(path):
    return parse_export(json.loads(Path(path).read_text()))
