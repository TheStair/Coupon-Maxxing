"""Deal discovery: what's cheap at the store right now, independent of any list.

Two sweeps over the Products API (the printed weekly ad isn't in the public API, but
its sale prices are — they show up as each product's promo price):
  1. category sweep: common grocery/household terms -> every item currently on sale
  2. coupon sweep: each usable coupon's subject -> the products it actually covers
Every hit is priced with legal stacking (sale + <=1 digital + <=1 store + <=1 mfr) and
ranked by % off. Shelf-stable items are flagged with how many you can buy at the deal price.
"""
import re
from concurrent.futures import ThreadPoolExecutor

from . import coupons as cp
from . import optimizer as opt

SWEEP_TERMS = [
    # proteins
    "chicken breast", "chicken thighs", "ground beef", "ground turkey", "pork chops", "steak",
    "pork tenderloin", "salmon", "bacon", "sausage", "deli meat", "frozen meatballs",
    # pantry / stockable
    "pasta", "pasta sauce", "rice", "canned beans", "canned vegetables", "canned tomatoes",
    "soup", "broth", "cereal", "oatmeal", "peanut butter", "coffee", "k-cup pods", "tea",
    "baking mix", "flour", "sugar", "cooking oil", "spices", "salsa", "chips", "crackers",
    "cookies", "snack bars", "nuts", "popcorn", "condiments", "salad dressing", "taco kit",
    # drinks
    "soda 12 pack", "diet soda", "sparkling water", "bottled water", "juice", "sports drink",
    "energy drink", "beer", "wine",
    # frozen
    "frozen pizza", "frozen meals", "frozen vegetables", "frozen chicken", "ice cream",
    "frozen breakfast", "frozen fries",
    # dairy / produce (perishable, still worth knowing)
    "cheese", "yogurt", "butter", "eggs", "milk", "fresh fruit", "salad",
    # household / personal
    "laundry detergent", "oxiclean", "fabric softener", "dish soap", "dishwasher detergent",
    "paper towels", "toilet paper", "trash bags", "cleaning spray", "disinfecting wipes",
    "shampoo", "body wash", "toothpaste", "deodorant", "hand soap", "zip bags", "aluminum foil",
]

_PERISHABLE = ("produce", "dairy", "deli", "bakery", "floral")
_FREEZER = ("meat", "seafood", "frozen")
_LIMIT_RE = re.compile(r"limit\s*(\d+)", re.I)


def shelf_life(categories, description):
    """'stockable' (pantry/household), 'freezer' (meat/frozen), or 'perishable'."""
    text = " ".join(categories or []).lower()   # categories only; names say "Fresh" a lot
    if any(w in text for w in _FREEZER):
        return "freezer"
    if any(w in text for w in _PERISHABLE):
        return "perishable"
    return "stockable"


def _coupon_queries(pool):
    out = []
    for c in pool:
        if c.get("type") in ("fuel", "unknown"):
            continue
        alts = c.get("alts") or [c.get("subject") or c.get("brand") or c["description"]]
        for alt in alts[:3]:
            q = re.sub(r"[^\w\s&'-]", " ", alt).strip()
            if len(q) >= 3:
                out.append((q, c["id"]))
    return out


def scan(kroger, pool, manual, cfg, terms=None, coupon_sweep=True, workers=8):
    modality = cfg.get("modality", "PICKUP")
    assumed_uses = int(cfg.get("stockup_assumed_coupon_uses", 5))
    queries = [(t, None) for t in (terms or SWEEP_TERMS)]
    if coupon_sweep:
        queries += _coupon_queries(pool)
    seen_q, uniq = set(), []
    for q, cid in queries:
        if q.lower() not in seen_q:
            seen_q.add(q.lower())
            uniq.append((q, cid))

    kroger.app_token()  # warm the token once before threading

    def fetch(qc):
        try:
            return qc, kroger.search_products(qc[0], limit=30)
        except Exception as e:  # keep sweeping on individual failures
            return qc, []

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(fetch, uniq))

    best = {}
    for (q, cid), products in results:
        for p in products:
            for item in (p.get("items") or [])[:1]:
                # a deal list must not rest on a guess: only confident coupon matches
                row = opt.price_item(p, item, 1, pool, manual, cfg, modality, min_match=0.8)
                if not row:
                    continue
                cands = [row]
                for nm in row["coupon_needs_more"]:  # price at the coupon's trigger qty
                    q2 = cp.qty_to_trigger({"min_qty": nm["min_qty"]}, 1)
                    if 1 < q2 <= 6:
                        alt = opt.price_item(p, item, q2, pool, manual, cfg, modality, min_match=0.8)
                        if alt and alt["coupon_savings"] > 0:
                            cands.append(alt)
                for r in cands:
                    full = r["regular"] * r["qty"]
                    if not r["available"] or full <= 0 or r["net"] >= full - 0.005:
                        continue
                    r["pct_off"] = round(1 - r["net"] / full, 3)
                    r["net_each"] = round(r["net"] / r["qty"], 2)
                    r["found_by"] = f"coupon {cid}" if cid else f"sweep '{q}'"
                    r["categories"] = p.get("categories") or []
                    r["shelf"] = shelf_life(r["categories"], r["description"])
                    m = _LIMIT_RE.search(r["description"] or "")
                    sale_limit = int(m.group(1)) if m else None
                    unit_base = r["unit_price"]          # sale price (or regular) per unit
                    r["fixed_price_deal"] = any(c.get("source") == "store" and "$" in c["description"][:2]
                                                for c in r["coupons"])
                    if r["coupons"]:
                        # Many Kroger digital coupons allow up to 5 uses per transaction, but the
                        # export doesn't say which: stock-up qty assumes `uses`, and worst_case is
                        # what each extra unit costs if the coupon turns out to be single-use.
                        uses = max(int(c.get("limit") or 0) for c in r["coupons"]) or assumed_uses
                        r["max_qty_at_deal"] = r["qty"] * uses
                        r["uses_confirmed"] = any(c.get("limit") for c in r["coupons"])
                        r["worst_case_extra_each"] = round(unit_base, 2)
                    else:
                        r["max_qty_at_deal"] = sale_limit  # None = no stated limit
                        r["uses_confirmed"] = None
                        r["worst_case_extra_each"] = None
                    key = r["upc"]
                    if key not in best or r["net_each"] < best[key]["net_each"]:
                        best[key] = r
    rows = sorted(best.values(), key=lambda r: (-r["pct_off"], r["net_each"]))
    return {"queries": len(uniq), "deals": rows}
