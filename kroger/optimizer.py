"""Price optimizer: effective cost of each candidate product for a shopping need.

Stacking model (Kroger policy, conservative):
  * sale/promo price is the base (no coupon needed),
  * at most ONE digital coupon per item,
  * at most ONE manufacturer coupon per item (brand digital coupons count),
  * at most ONE store coupon per item (Kroger-brand digital, Kroger mailers),
  * so a store coupon + a manufacturer coupon can stack.
  * fuel points are valued in $ (config.fuel) and used for ranking, not budget.
"""
import itertools
from datetime import date, datetime, timedelta
import math
import re

from . import coupons as cp
from .config import fuel_point_value

MATCH_MIN = 0.55

# ---------------------------------------------------------------- sizes
_UNIT = {
    # volume/weight unified to ounces (fl oz ~= oz for comparison purposes)
    "fl oz": ("oz", 1), "floz": ("oz", 1), "oz": ("oz", 1), "ounce": ("oz", 1),
    "gal": ("oz", 128), "gallon": ("oz", 128), "qt": ("oz", 32), "quart": ("oz", 32),
    "pt": ("oz", 16), "pint": ("oz", 16), "l": ("oz", 33.814), "liter": ("oz", 33.814),
    "litre": ("oz", 33.814), "ml": ("oz", 0.033814), "lb": ("oz", 16), "lbs": ("oz", 16),
    "pound": ("oz", 16), "g": ("oz", 0.035274), "kg": ("oz", 35.274),
    "ct": ("ct", 1), "count": ("ct", 1), "pk": ("ct", 1), "pack": ("ct", 1),
    "each": ("ct", 1), "ea": ("ct", 1), "dozen": ("ct", 12), "doz": ("ct", 12),
    "roll": ("ct", 1), "rolls": ("ct", 1), "sheets": ("sheet", 1), "sq ft": ("sqft", 1),
}
_UNIT_RE = "|".join(sorted((re.escape(u) for u in _UNIT), key=len, reverse=True))
_PART = re.compile(rf"(\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*({_UNIT_RE})\b", re.I)


def _num(s):
    s = s.replace(" ", "")
    if "/" in s:
        a, b = s.split("/")
        return float(a) / float(b)
    return float(s)


def parse_size(text):
    """'64 fl oz' -> (64, 'oz'); '6 ct / 12 fl oz' -> (72, 'oz'); '1 dozen' -> (12, 'ct')."""
    if not text:
        return None
    t = text.lower().replace("fl. oz", "fl oz").replace("fl.oz", "fl oz")
    parts, volume = [], False
    for m in _PART.finditer(t):
        num, unit = m.group(1), m.group(2).lower()
        # "1/2 gal" is a fraction; "6 ct / 12 fl oz" is a multipack (handled below)
        parts.append((_num(num), *_UNIT[unit]))
        volume |= unit in ("fl oz", "floz", "ml", "l", "liter", "litre")
    if not parts:
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", t)
        return (float(m.group(1)), "ct") if m else None
    counts = [p for p in parts if p[1] == "ct"]
    measures = [p for p in parts if p[1] != "ct"]
    if counts and measures:
        n, (q, f) = counts[0][0], (measures[0][0], measures[0][2])
        # Kroger writes both "12 pk / 12 fl oz" (12 cans of 12 oz) and "5 ct / 18 oz"
        # (5 sausage links totaling 18 oz). Multiply for pk, for liquids (bottles/cans)
        # and for small single-serve weights ("4 ct / 5.3 oz" yogurt cups); otherwise
        # the weight is the package total.
        is_pk = bool(re.search(r"\b\d+\s*(pk|pack)\b", t))
        if is_pk or volume or q * f < 10:
            return (round(n * q * f, 3), measures[0][1])
        return (round(q * f, 3), measures[0][1])
    q, unit, f = parts[0]
    return (round(q * f, 3), unit)


def size_ok(required, actual):
    """'2.5 lb' must match within 6%; a range like '46-92 oz' must contain the size."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*(.+)", required or "")
    have = parse_size(actual)
    if not have:
        return True   # can't tell: don't block
    if m:
        lo, hi = parse_size(f"{m.group(1)} {m.group(3)}"), parse_size(f"{m.group(2)} {m.group(3)}")
        return bool(lo and hi and lo[1] == have[1] and lo[0] * 0.97 <= have[0] <= hi[0] * 1.03)
    want = parse_size(required)
    return not want or (want[1] == have[1] and abs(want[0] - have[0]) <= 0.06 * want[0])


# ---------------------------------------------------------------- manual deals
def manual_coupons(manual):
    out = []
    for i, p in enumerate((manual or {}).get("paper_coupons", [])):
        terms = cp.parse_terms(p.get("description", ""))
        c = {"id": p.get("id") or f"paper-{i}", "kind": "paper", "brand": p.get("brand", ""),
             "description": p.get("description", ""), "details": "",
             "source": p.get("source", "manufacturer"), **terms,
             "expires": p.get("expires"), "clipped": None, "boost": False,
             "upcs": [cp.norm_upc(u) for u in p.get("upcs", [])], "categories": []}
        for k in ("type", "value", "min_qty", "limit"):
            if p.get(k) is not None:
                c[k] = p[k]
        out.append(c)
    return out


def order_fuel_multiplier(pool, shop_date):
    """Whole-order fuel events, e.g. 'FRI ONLY 4X Points on Purchases on 12/4 excluding
    Gift Cards': apply to every item when shopping on that date."""
    best = 1
    shop = date.fromisoformat(shop_date) if shop_date else date.today()
    for c in pool:
        text = f"{c.get('description', '')}".lower()
        if c.get("type") != "fuel" or "purchase" not in text:
            continue
        m = re.search(r"\bon (\d{1,2})/(\d{1,2})\b", text)
        if m and (int(m.group(1)), int(m.group(2))) != (shop.month, shop.day):
            continue
        if c.get("expires") and c["expires"] < shop.isoformat():
            continue
        best = max(best, int(c.get("value") or 1))
    return best


def fuel_multiplier(manual, brand, desc, upc):
    best = 1
    for promo in (manual or {}).get("fuel_promos", []):
        pseudo = {"brand": promo.get("brand", ""), "description": promo.get("match", ""),
                  "upcs": [cp.norm_upc(u) for u in promo.get("upcs", [])]}
        if cp.match(pseudo, brand, desc, upc)[0] >= 0.8:
            best = max(best, int(promo.get("multiplier", 1)))
    return best


# ---------------------------------------------------------------- core
def best_stack(cands, unit_price, qty, cfg):
    """Choose the max-savings legal combination of coupons for qty units."""
    allow_mfr_pair = cfg.get("allow_digital_with_paper", False)

    def legal(combo):
        # Kroger digital-coupon terms: "Digital Coupons and paper coupons may not be combined
        # on the purchase of a single item." So: one digital OR paper coupons, never both;
        # at most one store and one manufacturer coupon among paper ones.
        dig = [c for c in combo if c["kind"] == "digital"]
        paper = [c for c in combo if c["kind"] != "digital"]
        if len(dig) > 1 or (dig and paper and not allow_mfr_pair):
            return False
        src = lambda c: "store" if c["source"] == "store" else "manufacturer"
        if sum(src(c) == "store" for c in combo) > 1 or sum(src(c) == "manufacturer" for c in combo) > 1:
            return False
        return True

    best, best_saved = [], 0.0
    for r in (1, 2):
        for combo in itertools.combinations(cands, r):
            if not legal(combo):
                continue
            saved = round(min(sum(cp.discount(c, unit_price, qty) for c in combo),
                              unit_price * qty), 2)
            if saved > best_saved:
                best, best_saved = list(combo), saved
    return best, best_saved


def _soon(days=3, base=None):
    return ((base or date.today()) + timedelta(days=days)).isoformat()


def promo_end_date(price):
    """Kroger stamps sale ends in UTC ('2026-12-02T04:59:59Z' = 11:59 PM Eastern 12/1).
    Return the local (US Eastern, UTC-5) calendar date the sale ends, or None."""
    raw = (price.get("expirationDate") or {}).get("value") or ""
    if not raw or raw.startswith("9999"):
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw[:10]
    return (dt - timedelta(hours=5)).date().isoformat()


def price_item(product, item, qty, coupon_pool, manual, cfg, modality, force=(), block=(),
               min_match=MATCH_MIN):
    brand = product.get("brand") or ""
    desc = product.get("description") or ""
    upc = item.get("itemId") or product.get("upc") or product.get("productId")
    price = item.get("price") or {}
    regular = price.get("regular") or 0
    promo = price.get("promo") or 0
    if not regular:
        return None
    shop = cfg.get("_shop_date") or date.today().isoformat()
    unit_price = promo if 0 < promo < regular else regular
    on_sale = unit_price < regular
    promo_ends = promo_end_date(price) if on_sale else None
    sale_expired = bool(promo_ends and promo_ends < shop)
    if sale_expired:
        unit_price = regular   # sale is over by the shopping date

    cands, possible = [], []
    for c in coupon_pool:
        if c["id"] in block:
            continue
        score, why = cp.match(c, brand, desc, upc)
        if score > 0 and c.get("size_req") and not size_ok(c["size_req"], item.get("size", "")):
            score, why = 0.0, f"size {item.get('size')} != required {c['size_req']}"
        if score > 0 and any(w in f"{brand} {desc}".lower() for w in c.get("exclude_words") or []):
            score, why = 0.0, "excluded by coupon terms"
        if score > 0 and c.get("modalities") and modality not in c["modalities"]:
            score, why = 0.0, f"coupon not valid for {modality}"
        if c["id"] in force:
            score, why = 0.95, "forced by need"
        if score >= min_match:
            cands.append({**c, "_score": score, "_why": why})
        elif score >= 0.4:
            possible.append({"id": c["id"], "description": c["description"], "match": score})
    applied, saved = best_stack(cands, unit_price, qty, cfg)

    subtotal = round(unit_price * qty, 2)
    net = round(subtotal - saved, 2)
    mult = max(fuel_multiplier(manual, brand, desc, upc), cfg.get("_order_fuel_mult", 1))
    for c in cands:
        if c.get("type") == "fuel" and c["_score"] >= 0.8:
            mult = max(mult, int(c.get("value") or 1))
    points = math.floor(net * cfg["fuel"].get("base_points_per_dollar", 1) * mult)
    fuel_value = round(points * fuel_point_value(cfg), 2)

    size = parse_size(item.get("size", ""))
    if item.get("soldBy", "").upper() == "WEIGHT" and not size:
        size = (16.0, "oz")
    per_unit = round(net / (size[0] * qty), 4) if size and size[0] else None

    ful = item.get("fulfillment") or {}
    available = ful.get("curbside", True) if modality == "PICKUP" else ful.get("delivery", True)
    stock = (item.get("inventory") or {}).get("stockLevel")

    flags = []
    if sale_expired:
        flags.append(f"sale ${promo:.2f} ends {promo_ends}, before {shop}: priced at regular")
    elif promo_ends and promo_ends <= _soon(2, date.fromisoformat(shop)):
        flags.append(f"sale price ends {promo_ends}")
    if not available:
        flags.append(f"not available for {modality}")
    if stock == "TEMPORARILY_OUT_OF_STOCK":
        flags.append("out of stock")
    for c in applied:
        if c["_score"] < 0.8:
            flags.append(f"verify coupon {c['id']} applies (match {c['_why']})")
        elif c.get("type") == "fixed_price" and c["_why"] != "forced by need":
            flags.append(f"fixed-price deal {c['id']}: confirm size/variety qualifies")
    near_miss = [c for c in cands if c not in applied and cp.discount(c, unit_price, qty) == 0
                 and (c.get("min_qty") or 1) > qty]

    return {
        "product_id": product.get("productId"), "upc": upc, "brand": brand,
        "description": desc, "size": item.get("size"), "sold_by": item.get("soldBy"),
        "categories": product.get("categories") or [],
        "store_brand": cp.is_store_brand(brand), "qty": qty,
        "regular": regular, "promo": (promo or None) if not sale_expired else None,
        "promo_ends": promo_ends,
        "unit_price": unit_price,
        "subtotal": subtotal,
        "coupons": [{"id": c["id"], "kind": c["kind"], "source": c["source"],
                     "description": c["description"], "expires": c.get("expires"),
                     "saved": cp.discount(c, unit_price, qty), "match": c["_score"]}
                    for c in applied],
        "coupon_savings": saved, "net": net,
        "total_savings": round(regular * qty - net, 2),
        "per_unit": per_unit, "per_unit_label": f"$/{size[1]}" if size else None,
        "size_total": round(size[0] * qty, 2) if size else None,
        "fuel_points": points, "fuel_multiplier": mult, "fuel_value": fuel_value,
        "effective": round(net - fuel_value, 2),
        "available": available and stock != "TEMPORARILY_OUT_OF_STOCK",
        "stock": stock, "flags": flags,
        "coupon_needs_more": [{"id": c["id"], "description": c["description"],
                               "min_qty": c.get("min_qty")} for c in near_miss],
        "possible_coupons": sorted(possible, key=lambda x: -x["match"])[:3],
    }


def _qty_for(need, item):
    """-> (qty, amount_ok). amount_ok is False when the need has an amount the
    item's size can't be compared to (e.g. need '2 lb', item sold '1 ea')."""
    target = parse_size(need["amount"]) if need.get("amount") else None
    size = parse_size(item.get("size", ""))
    if (item.get("soldBy") or "").upper() == "WEIGHT" and target and target[1] == "oz":
        return max(1, math.ceil(target[0] / 16 - 0.05)), True  # priced per lb
    if target and size and target[1] == size[1] and size[0] > 0:
        return max(1, math.ceil(target[0] * 0.9 / size[0])), True  # 10% tolerance
    return int(need.get("qty") or 1), not target


def _keep(product, need):
    text = f"{product.get('brand', '')} {product.get('description', '')}".lower()
    brand = (product.get("brand") or "").lower()
    if any(w.lower() not in text for w in need.get("must_include", [])):
        return False
    if any(w.lower() in text for w in need.get("exclude", [])):
        return False
    if any(b.lower() in brand for b in need.get("avoid_brands", [])):
        return False
    if need.get("store_brand_ok") is False and cp.is_store_brand(brand):
        return False
    if need.get("brands_only") and not any(b.lower() in brand for b in need["brands_only"]):
        return False
    return True


def optimize_need(need, products, coupon_pool, manual, cfg, top=6):
    modality = cfg.get("modality", "PICKUP")
    cfg = {**cfg, "_order_fuel_mult": order_fuel_multiplier(coupon_pool, cfg.get("_shop_date"))}
    rows = []
    for p in products:
        if not _keep(p, need):
            continue
        for item in p.get("items", [])[:1]:
            qty, amount_ok = _qty_for(need, item)
            fb = dict(force=set(need.get("coupons", [])), block=set(need.get("no_coupons", [])))
            row = price_item(p, item, qty, coupon_pool, manual, cfg, modality, **fb)
            if not row:
                continue
            row["amount_ok"] = amount_ok
            if not amount_ok:
                row["flags"].append(f"size {item.get('size')!r} not comparable to {need['amount']!r}")
            rows.append(row)
            # "buy more to trigger the coupon" variant
            for nm in row["coupon_needs_more"]:
                q2 = cp.qty_to_trigger({"min_qty": nm["min_qty"]}, qty)
                if q2 != qty and q2 <= qty + 4:
                    alt = price_item(p, item, q2, coupon_pool, manual, cfg, modality, **fb)
                    if alt and alt["coupon_savings"] > row["coupon_savings"]:
                        alt["amount_ok"] = amount_ok
                        alt["flags"].append(f"bumped qty {qty}->{q2} to trigger coupon")
                        alt["variant_of_qty"] = qty
                        rows.append(alt)

    if not rows:
        return {"need": need.get("name"), "query": need.get("query"), "options": [],
                "note": "no priced matches; refine the query"}

    by_amount = bool(need.get("amount"))
    units = {r["per_unit_label"] for r in rows if r["per_unit"] is not None}
    comparable = len(units) == 1 and all(r["per_unit"] is not None for r in rows)

    def base_key(r):
        if not r["available"]:
            return (2, 0)
        if by_amount:  # options meeting the amount first, by real cost
            return (0 if r["amount_ok"] else 1, r["effective"])
        return (0, r["per_unit"] if comparable else r["effective"])

    # Primary list: rows at the need's qty. Bumped variants compete only on per-unit.
    primary = sorted([r for r in rows if "variant_of_qty" not in r], key=base_key)
    variants = [r for r in rows if "variant_of_qty" in r]
    prefer = [b.lower() for b in need.get("prefer_brands", [])]
    if prefer:  # preferred brands float up if within 15% of the best price
        best_eff = primary[0]["effective"] if primary else 0
        primary.sort(key=lambda r: (base_key(r)[0], not (any(b in r["brand"].lower() for b in prefer)
                                                         and r["effective"] <= best_eff * 1.15),
                                    base_key(r)[1]))

    options = primary[:top]
    best = options[0] if options else None
    stock_up = []
    if best and best["per_unit"]:
        for v in sorted(variants, key=lambda r: r["per_unit"] or 9e9):
            if v["per_unit"] and v["per_unit"] <= best["per_unit"] * 0.85:
                stock_up.append(v)
    pick = lambda cond: next((r for r in primary
                              if r["available"] and r["amount_ok"] and cond(r)), None)
    return {
        "need": need.get("name"), "query": need.get("query"), "amount": need.get("amount"),
        "ranked_by": "total cost for amount" if by_amount else
                     ("per-unit" if comparable else "item cost"),
        "best": best,
        "best_store_brand": pick(lambda r: r["store_brand"]),
        "best_name_brand": pick(lambda r: not r["store_brand"]),
        "options": options,
        "stock_up": stock_up[:3],
    }


def summarize(results):
    picks = [r["best"] for r in results if r.get("best")]
    return {
        "items": len(picks),
        "regular_total": round(sum(p["regular"] * p["qty"] for p in picks), 2),
        "net_total": round(sum(p["net"] for p in picks), 2),
        "savings": round(sum(p["total_savings"] for p in picks), 2),
        "fuel_points": sum(p["fuel_points"] for p in picks),
        "unmatched": [r["need"] for r in results if not r.get("best")],
    }
