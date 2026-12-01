"""Coupon ingestion, normalization, value parsing and product matching.

Kroger's public API has no coupon endpoint, so coupons come from the export
bookmarklet (bookmarklets/export-coupons.js). Its output shape depends on which
strategy worked, so `normalize()` accepts:
  * structured JSON (any nesting) containing coupon-like objects, or
  * {"cards": [{"raw_text": "..."}]} scraped from the page DOM, or
  * a plain-text paste of the coupons page (one coupon per blank-line block).
"""
import json
import math
import re
from datetime import date, datetime
from pathlib import Path

STORE_BRANDS = {
    "kroger", "simple truth", "simple truth organic", "private selection", "heritage farm",
    "smart way", "psst", "big k", "comforts", "home sensations", "luvsome", "abound",
    "pet pride", "bakery fresh goodness", "everyday living", "dip", "check this out",
    "hemisfares", "murray's", "home chef", "kroger bakery", "office works", "free & clear",
}

STOP = {
    "save", "any", "one", "two", "three", "four", "five", "on", "when", "you", "buy", "select",
    "selected", "varieties", "variety", "the", "of", "or", "and", "a", "an", "with", "for",
    "off", "each", "get", "free", "limit", "oz", "fl", "ct", "pk", "pack", "count", "lb", "lbs",
    "size", "sizes", "excludes", "excluding", "only", "at", "in", "to", "your", "digital",
    "coupon", "item", "items", "product", "products", "brand", "flavors", "flavor", "assorted",
    "pick", "mix", "match", "up", "times", "use", "per", "household", "new", "all",
    "pickup", "delivery", "value", "big", "party", "sharing", "members", "member", "canned",
}
GENERIC = {"product", "products", "item", "items", "select", "varieties", "brand"}

NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10}


def norm_brand(s):
    return re.sub(r"[^a-z0-9&' ]+", " ", (s or "").lower()).strip()


def is_store_brand(brand):
    b = norm_brand(brand).replace("®", "")
    return any(b == sb or b.startswith(sb + " ") for sb in STORE_BRANDS)


def tokens(s):
    words = re.findall(r"[a-z][a-z'&]+", (s or "").lower())
    out = set()
    for w in words:
        w = w.strip("'")
        if w in STOP or len(w) < 3:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)  # crude singularize
    return out


def norm_upc(u):
    return str(u).lstrip("0") if u is not None else ""


# ---------------------------------------------------------------- value parsing
_MONEY = r"\$?\s*(\d*\.\d{1,2}|\d+)\s*(¢|c\b)?"


def _money(m_amt, m_cents):
    v = float(m_amt)
    return v / 100 if m_cents else v


def parse_terms(text):
    """Parse free-text savings terms -> dict(type, value, min_qty, limit).

    type: amount | percent | fixed_price | free | bogo | unknown
    value: $ off per redemption (amount), percent (percent), price per unit (fixed_price)
    """
    t = (text or "").lower().replace("’", "'")
    terms = {"type": "unknown", "value": None, "min_qty": 1, "limit": None}

    m = re.search(r"(?:limit|use up to|redeem up to)\s*(\d+)", t)
    if m:
        terms["limit"] = int(m.group(1))

    # quantity requirement: "when you buy 2", "on 2", "on any two (2)", "buy 3"
    m = (re.search(r"(?:when you buy|buy|on any|on|purchase)\s+(\d+)\b(?!\s*(?:oz|ct|lb|fl|%|¢))", t)
         or re.search(r"\((\d+)\)", t))
    if m:
        terms["min_qty"] = max(1, int(m.group(1)))
    else:
        m = re.search(r"(?:when you buy|buy|on any|on)\s+(one|two|three|four|five|six|ten)\b", t)
        if m:
            terms["min_qty"] = NUM_WORDS[m.group(1)]

    m = re.search(r"(\d+)\s*x\s*(?:fuel\s*)?points", t)
    if m:  # fuel-point multiplier coupon (no $ discount)
        return {**terms, "type": "fuel", "value": int(m.group(1)), "min_qty": 1}

    if re.search(r"buy\s*(one|1)\b.*?get\s*(one|1)\s*free|\bbogo\b", t):
        return {**terms, "type": "bogo", "min_qty": 2}

    m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*off|save\s*(\d+(?:\.\d+)?)\s*%", t)
    if m:
        return {**terms, "type": "percent", "value": float(m.group(1) or m.group(2))}

    m = re.search(r"save\s*" + _MONEY, t) or re.search(_MONEY + r"\s*off", t)
    if m:
        return {**terms, "type": "amount", "value": _money(m.group(1), m.group(2))}

    m = re.search(r"(\d+)\s*for\s*\$\s*(\d+(?:\.\d{1,2})?)", t)  # "2 for $5"
    if m:
        n, total = int(m.group(1)), float(m.group(2))
        return {**terms, "type": "fixed_price", "value": round(total / n, 4), "min_qty": n}

    m = (re.match(r"\s*\$\s*(\d*\.\d{1,2}|\d+)\s+(?!off\b)[a-z]", t)
         or re.search(r"(?:pay|only|just)?\s*\$\s*(\d+(?:\.\d{1,2})?)\s*(?:each|ea\b|when you buy|with card|final)", t))
    if m:
        return {**terms, "type": "fixed_price", "value": float(m.group(1))}

    if re.search(r"\bfree\b", t):
        return {**terms, "type": "free"}
    return terms


# ---------------------------------------------------------------- normalization
_ID_KEYS = ("couponId", "id", "offerId", "krogerCouponNumber", "couponNumber")
_DESC_KEYS = ("displayDescription", "shortDescription", "description", "title", "summary")
_LONG_KEYS = ("longDescription", "requirementDescription", "terms", "legalDescription")
_BRAND_KEYS = ("brandName", "brand", "brandDisplayName")
_VALUE_KEYS = ("savings", "value", "amount", "savingsAmount", "discountAmount", "faceValue")
_QTY_KEYS = ("requirementQuantity", "minimumQuantity", "purchaseQuantity", "minQty")
_LIMIT_KEYS = ("redemptionsAllowed", "redemptionLimit", "maxRedemptions", "limit")
_EXP_KEYS = ("expirationDate", "expiryDate", "endDate", "expires", "expirationDateTime")
_CLIP_KEYS = ("addedToCard", "isClipped", "clipped", "isAddedToCard")
_UPC_KEYS = ("upcs", "productUpcs", "eligibleUpcs", "qualifyingUpcs")
_TYPE_KEYS = ("couponType", "type", "offerType", "sourceType", "fundingType")


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", []):
            return d[k]
    return None


def _looks_like_coupon(d):
    return isinstance(d, dict) and _first(d, _ID_KEYS) is not None and _first(d, _DESC_KEYS) is not None


def _walk(obj):
    if _looks_like_coupon(obj):
        yield obj
        return
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _parse_date(v):
    if not v:
        return None
    s = str(v)
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m/%d"):
        try:
            d = datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date()
            if fmt == "%m/%d":
                d = d.replace(year=date.today().year)
            return d.isoformat()
        except ValueError:
            continue
    return s


def _source(raw_type, brand):
    t = str(raw_type or "").lower()
    if any(k in t for k in ("store", "kroger", "retailer")):
        return "store"
    if any(k in t for k in ("mfg", "manufacturer", "vendor", "cpg")):
        return "manufacturer"
    if brand and is_store_brand(brand):
        return "store"
    return "manufacturer" if brand else "unknown"


def from_structured(d):
    desc = str(_first(d, _DESC_KEYS))
    long = str(_first(d, _LONG_KEYS) or "")
    brand = _first(d, _BRAND_KEYS)
    if isinstance(brand, dict):
        brand = brand.get("name")
    terms = parse_terms(f"{desc} {long}")
    val = _first(d, _VALUE_KEYS)
    if isinstance(val, (int, float)) and terms["type"] in ("unknown", "amount"):
        terms.update(type="amount", value=float(val))
    qty = _first(d, _QTY_KEYS)
    if isinstance(qty, (int, float)) and qty > 0:
        terms["min_qty"] = int(qty)
    lim = _first(d, _LIMIT_KEYS)
    if isinstance(lim, (int, float)) and lim > 0:
        terms["limit"] = int(lim)
    upcs = _first(d, _UPC_KEYS) or []
    clipped = _first(d, _CLIP_KEYS)
    boost = any("boost" in str(k).lower() and v is True for k, v in d.items()) \
        or "boost" in f"{desc} {long}".lower()
    return {
        "id": str(_first(d, _ID_KEYS)),
        "kind": "digital",
        "brand": brand or "",
        "description": desc,
        "details": long,
        "source": _source(_first(d, _TYPE_KEYS), brand),
        **terms,
        "expires": _parse_date(_first(d, _EXP_KEYS)),
        "clipped": bool(clipped) if clipped is not None else None,
        "boost": boost,
        "upcs": [norm_upc(u) for u in upcs if u],
        "categories": d.get("categories") or [],
    }


_SUBJECT_JUNK = re.compile(
    r"pickup or delivery only|in[- ]store only|big pack value|for boost members|"
    r"excluding gift cards|points will load within 24 hrs|[®™]", re.I)


def label_subject(label):
    """'SAVE $1.00 on 2 General Mills Cereals' -> 'General Mills Cereals'."""
    t = _SUBJECT_JUNK.sub(" ", label)
    t = re.sub(r"^\s*buy\s+\d+\s*,?\s*save\s+\S+\s+on\s+", "", t, flags=re.I)
    t = re.sub(r"^\s*save\s+\S+\s+(?:on|off)\s+(?:\d+\s+)?", "", t, flags=re.I)
    t = re.sub(r"^\s*\d+(?:\.\d+)?\s*%\s*off\s+", "", t, flags=re.I)
    t = re.sub(r"^\s*\$\s*[\d.]+\s+", "", t)
    t = re.sub(r"^\s*buy\s+\d+\s+(.*?),?\s*get\s+\d+\s+free.*$", r"\1", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" ,.-")


def subject_alts(subject):
    """'Coca-Cola, Pepsi or 7UP' -> ['Coca-Cola', 'Pepsi', '7UP']. Only ',', 'or' and '/'
    separate alternatives; '&'/'and' are usually inside names (Ben & Jerry's)."""
    parts = [p.strip() for p in re.split(r",|\bor\b|/", subject, flags=re.I) if p.strip()]
    # "Private Selection Fresh Sliced Deli Meat or Cheese" -> the lone "Cheese" means
    # "Private Selection Cheese"; carry the brand from a long first alternative
    if len(parts) >= 2 and len(parts[0].split()) >= 3:
        first = parts[0]
        brand = next((sb for sb in sorted(STORE_BRANDS, key=len, reverse=True)
                      if first.lower().startswith(sb + " ")), None)
        brand_txt = first[:len(brand)] if brand else first.split()[0]
        parts = [parts[0]] + [f"{brand_txt} {p}" if len(p.split()) == 1 else p for p in parts[1:]]
    elif len(parts) >= 2:
        # "Pampers/Luvs or Wipes": a trailing generic plural noun belongs to the brand
        last = parts[-1]
        if len(last.split()) == 1 and last[-1:].lower() == "s" and not last.isupper():
            parts[-1] = f"{parts[0].split()[0]} {last}"
    return parts


_LABEL_PREFIX = re.compile(r"^\s*(un)?clip(ped)?\b\s*(coupon)?\s*(for|:|-)?\s*", re.I)
_NOISE = re.compile(r"(clip|clipped|unclip|see details|view details|load to card|boost|"
                    r"boost exclusive|members? only|digital coupon|coupon)", re.I)


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


_FULL_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*(\d{1,2})"
_SIZE_TXT = r"\d+(?:\.\d+)?\s*(?:-\s*\d+(?:\.\d+)?\s*)?(?:fl\.?\s*oz|oz|lb|lbs|ct|count|pk|pack|l|ml|liter|gal)\b"


def _month_day(mon, day, today=None):
    today = today or date.today()
    m, d = _MONTHS[mon[:3].lower()], int(day)
    return date(today.year + (1 if m < today.month - 6 else 0), m, d).isoformat()


def parse_details(text, today=None):
    """Coupon terms text (the coupon's details dialog) -> structured rules.

    'When You Buy ONE (1) Kroger Boneless Chicken Breast Cutlets (2.5 lb), Offer Valid at
     Select Markets. ... Use up to 5 times per transaction ...'
    -> {limit: 5, min_qty: 1, qualifier: 'Kroger Boneless Chicken Breast Cutlets',
        size_req: '2.5 lb', ...}
    """
    out = {}
    if not text:
        return out
    t = re.sub(r"\s+", " ", text)
    m = re.search(r"use up to (\d+) times", t, re.I)
    out["limit"] = int(m.group(1)) if m else 1   # Kroger: single use unless it says otherwise
    m = re.search(r"when you buy\s+(?:any\s+)?([a-z]+)?\s*(?:\((\d+)\))?\s*(?:participating\s+)?(.+?)"
                  r"(?:,|\.\s|;| on pickup| offer valid| at select| while supplies|$)", t, re.I)
    if m:
        n = m.group(2) or NUM_WORDS.get((m.group(1) or "").lower())
        if n:
            out["min_qty"] = int(n)
        q = m.group(3).strip()
        sizes = re.findall(r"\(?(" + _SIZE_TXT + r")[^)]*\)?", q, re.I)
        if sizes:
            out["size_req"] = sizes[0].strip()
        q = re.sub(r"\([^)]*\)", " ", q)
        q = re.sub(_SIZE_TXT, " ", q, flags=re.I)
        q = re.sub(r"\b(items?|products?|varieties|selected|select)\b", " ", q, flags=re.I)
        q = re.sub(r"\s+", " ", q).strip(" ,.-")
        if len(q) >= 3:
            out["qualifier"] = q
    ex = re.findall(r"\(?\s*excludes?\s+([^).;]+)", t, re.I)
    if ex:
        out["exclude_words"] = [w.strip().lower() for e in ex
                                for w in re.split(r",|\bor\b|\band\b", e) if len(w.strip()) > 2]
    if re.search(r"pickup,? (?:or )?delivery(?: or express delivery)? only|not valid on in-store", t, re.I):
        out["modalities"] = ["PICKUP", "DELIVERY"]
    elif re.search(r"in-store only|valid in-store only", t, re.I):
        out["modalities"] = ["INSTORE"]
    m = re.search(r"redeem[^.]*?(?:through|until|-|to)\s*" + _FULL_MONTH, t, re.I)
    if m:
        try:
            out["redeem_by"] = _month_day(m.group(1), m.group(2), today)
        except (KeyError, ValueError):
            pass
    return out


def _exp_from(lines, today=None):
    """'Exp. Dec. 04 - 3 days left!' / 'Exp 12/7/26' -> ISO date."""
    today = today or date.today()
    for l in lines:
        if not re.search(r"\bexp", l, re.I):
            continue
        m = re.search(r"exp\w*\.?\s*([a-z]{3})[a-z]*\.?\s*(\d{1,2})", l, re.I)
        if m and m.group(1).lower() in _MONTHS:
            mon, day = _MONTHS[m.group(1).lower()], int(m.group(2))
            year = today.year + (1 if mon < today.month - 6 else 0)  # Dec -> Jan rollover
            return date(year, mon, day).isoformat()
        m = re.search(r"(\d{1,2}/\d{1,2}(?:/\d{2,4})?)", l)
        if m:
            return _parse_date(m.group(1))
    return None


def _is_store_subject(subject):
    s = subject.lower()
    return s.startswith(("ps ", "st ")) or any(s.startswith(sb + " ") or s == sb
                                               for sb in STORE_BRANDS)


def from_text_block(text, idx, label=None, clipped=None, boost=False, details=None):
    """A coupon card from the export (card text + clip-button aria-label), or a block
    of pasted page text. The aria-label ('Unclip for coupon: Save $1.00 on 2 General
    Mills Cereals coupon') is the most reliable source; card text supplies expiry."""
    lines = [l.strip() for l in (text or "").splitlines()
             if l.strip() and not _NOISE.fullmatch(l.strip())]
    label = re.sub(r"^.*?\bfor coupon:\s*", "", label or "", flags=re.I)
    label = re.sub(r"\s*coupon\s*$", "", _LABEL_PREFIX.sub("", label), flags=re.I).strip()
    is_boost = bool(boost or re.search(r"\bboost\b", f"{text} {label}", re.I))
    # card badge, e.g. "Weekly Digital Deal", "Points Event", "4X Gift Card Event"
    badge = next((l for l in lines[:1]
                  if not re.match(r"^\s*(\$\s*\d|save\b|\d+(\.\d+)?\s*(%|¢|off\b)|\d+\s*$)", l, re.I)
                  and l.lower() != label.lower()), "")
    base = {"id": f"text-{idx}", "kind": "digital", "expires": _exp_from(lines),
            "clipped": clipped, "boost": is_boost, "upcs": [], "categories": [],
            "badge": badge, "details": " | ".join(lines)}

    if details:
        base["terms_text"] = re.sub(r"\s+", " ", details)[:1500]
        rules = parse_details(details)
        base.update({k: v for k, v in rules.items() if k in
                     ("limit", "size_req", "exclude_words", "modalities")})
        if rules.get("qualifier"):
            base["qualifier"] = rules["qualifier"]
        if rules.get("redeem_by") and (not base["expires"] or rules["redeem_by"] > base["expires"]):
            base["expires"] = rules["redeem_by"]     # redemption deadline, not download deadline

    if len(label) > 8:
        terms = parse_terms(label)
        if details:
            rules = parse_details(details)
            if rules.get("min_qty"):
                terms["min_qty"] = rules["min_qty"]
            terms["limit"] = rules.get("limit", terms["limit"])
        subject = label_subject(label)
        store = (_is_store_subject(subject) or terms["type"] == "fixed_price"
                 or "digital deal" in badge.lower())
        if terms["type"] == "fuel" and "gift card" in f"{badge} {label}".lower() \
                and "excluding gift card" not in label.lower():
            subject = "gift cards"   # 4x points on gift card purchases only
        return {**base, "brand": "", "description": label, "subject": subject,
                "alts": subject_alts(subject), "source": "store" if store else "manufacturer",
                **terms}

    if not lines:
        return None
    value_line = next((l for l in lines if re.search(r"save|\$|¢|%|free", l, re.I)), lines[0])
    rest = [l for l in lines if l != value_line and not re.search(r"\bexp", l, re.I)]
    brand = rest[0] if rest and len(rest[0].split()) <= 4 else ""
    desc = " ".join(rest[1:] if brand else rest) or value_line
    return {**base, "brand": brand,
            "description": f"{value_line} — {desc}" if desc != value_line else value_line,
            "subject": "", "alts": [], "source": _source(None, brand),
            **parse_terms(" ".join(lines))}


def _slug(c):
    base = re.sub(r"[^a-z0-9]+", "-", (c.get("subject") or c["description"]).lower()).strip("-")[:32]
    v = c.get("value")
    tag = {"amount": f"{v:g}off" if v else "", "percent": f"{v:g}pct" if v else "",
           "fixed_price": f"{v:g}" if v else "", "fuel": f"{v}xpts"}.get(c["type"], c["type"])
    q = f"-buy{c['min_qty']}" if (c.get("min_qty") or 1) > 1 else ""
    return f"{base}-{tag}{q}".strip("-")


def _assign_ids(coupons):
    seen = {}
    for c in coupons:
        if c["id"].startswith("text-"):
            sid = _slug(c)
            seen[sid] = seen.get(sid, 0) + 1
            c["id"] = sid if seen[sid] == 1 else f"{sid}-{seen[sid]}"
    return coupons


def normalize(obj_or_text):
    """Return a list of normalized coupon dicts from any supported input."""
    if isinstance(obj_or_text, str):
        try:
            obj_or_text = json.loads(obj_or_text)
        except json.JSONDecodeError:
            blocks = re.split(r"\n\s*\n", obj_or_text)
            return _assign_ids([c for i, b in enumerate(blocks) if (c := from_text_block(b, i))])
    if isinstance(obj_or_text, dict) and ("cards" in obj_or_text or "responses" in obj_or_text):
        # Bookmarklet export. DOM cards carry reliable clipped/Boost state, so they win;
        # the page's JSON (kept in the export file) is the fallback.
        cards = [c for i, card in enumerate(obj_or_text.get("cards") or [])
                 if (c := from_text_block(card.get("raw_text", ""), i, card.get("label"),
                                          card.get("clipped"), card.get("boost", False),
                                          card.get("details")))]
        return _assign_ids(cards) or [from_structured(d)
                                      for d in _walk(obj_or_text.get("responses") or [])]
    return [from_structured(d) for d in _walk(obj_or_text)]


def dedupe(coupons):
    seen, out = set(), []
    for c in coupons:
        key = (c["id"], c["description"], c.get("expires"))
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def active(coupons, today=None, include_boost=False):
    """Clipped (or unknown), unexpired, and not Boost-only unless the user has Boost."""
    today = (today or date.today()).isoformat()
    return [c for c in coupons
            if c.get("clipped") is not False
            and (include_boost or not c.get("boost"))
            and not (c.get("expires") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["expires"])
                     and c["expires"] < today)]


def load_files(paths):
    coupons = []
    for p in paths:
        coupons.extend(normalize(Path(p).read_text()))
    return dedupe(coupons)


# ---------------------------------------------------------------- matching
def match(coupon, product_brand, product_desc, upc):
    """Return (score 0..1, reason). >=0.8 likely, >=0.55 possible."""
    if coupon.get("upcs"):
        return (1.0, "upc") if norm_upc(upc) in coupon["upcs"] else (0.0, "upc-miss")
    pb, pd = norm_brand(product_brand), (product_desc or "").lower()
    cb = norm_brand(coupon.get("brand"))
    if not cb and coupon.get("alts"):
        res = _match_alts(coupon["alts"], product_brand, product_desc)
        if coupon.get("qualifier"):
            q = _match_alts(subject_alts(coupon["qualifier"]), product_brand, product_desc)
            if q[0] > res[0]:
                res = (q[0], "terms: " + q[1])
        return res
    if cb:
        brand_hit = cb in pb or pb in cb or cb in pd
        if not brand_hit:
            return 0.0, "brand-miss"
    else:
        brand_hit = False
    ctoks = tokens(coupon.get("description", "")) - tokens(cb)
    ptoks = tokens(f"{product_brand} {product_desc}")
    if not ctoks or ctoks <= GENERIC:
        return (0.85, "brand-wide") if brand_hit else (0.0, "no-signal")
    overlap = len(ctoks & ptoks) / len(ctoks)
    if brand_hit and overlap == 0:
        return 0.3, f"brand only, kw 0/{len(ctoks)}"      # 'Kroger butter' != Kroger milk
    if brand_hit and overlap < 1:
        # every product word must match to apply ('Kroger Butter Sticks' != peanut butter);
        # 2/3+ is applied but flagged, less is only listed as possible
        n = f"{len(ctoks & ptoks)}/{len(ctoks)}"
        return (0.7, f"brand+kw {n}") if overlap >= 0.67 else (0.45, f"brand+kw {n}")
    score = (0.55 if brand_hit else 0.0) + 0.45 * overlap
    if not brand_hit and overlap < 0.75:
        score = min(score, 0.4)
    return round(score, 2), f"{'brand+' if brand_hit else ''}kw {len(ctoks & ptoks)}/{len(ctoks)}"


ALT_IGNORE = {"care", "haircare", "skincare", "foods", "products", "product", "brand", "brands"}


def _score_alt(at, ptoks, btoks):
    """at: coupon alternative tokens; ptoks: product tokens; btoks: product brand tokens.
    A brand match alone is not enough when the coupon also names a product word
    ('Kroger Milk' must not match Kroger cereal)."""
    at = (at - ALT_IGNORE) or at
    hit = at & ptoks
    if len(hit) == len(at):
        return (0.85 if (len(at) >= 2 or btoks & at) else 0.6), len(hit)
    brand_part, rest = at & btoks, at - btoks
    if brand_part and rest:
        rest_hit = len(rest & ptoks) / len(rest)
        if rest_hit >= 0.67:
            return 0.7, len(hit)          # applied, flagged for verification
        return (0.45 if rest_hit > 0 else 0.3), len(hit)   # 0.45 = listed as "possible"
    return round(0.5 * len(hit) / len(at), 2), len(hit)


def _match_alts(alts, product_brand, product_desc):
    """Score a label coupon by its best alternative. >=0.8 likely; 0.55-0.8 applied but
    flagged for verification (single generic word, or brand + partial words)."""
    ptoks = tokens(f"{product_brand or ''} {product_desc or ''}")
    btoks = tokens(product_brand or "")
    ptext = " " + " ".join(re.findall(r"[a-z0-9]+", f"{product_brand or ''} {product_desc or ''}".lower())) + " "
    best = (0.0, "alt-miss")
    for alt in alts:
        cands = [(alt, False)]
        # "Snuggle and Soft Scrub", "Dove Men+Care": sub-parts count only when they
        # contain the product's brand (avoids "Mac and Cheese" -> any cheese)
        cands += [(p, True) for p in re.split(r"&|\band\b|\+", alt, flags=re.I)
                  if p.strip() and p.strip() != alt]
        for text, need_brand in cands:
            at = tokens(text)
            if not at or (need_brand and not (btoks & at)):
                continue
            score, n = _score_alt(at, ptoks, btoks)
            words = re.findall(r"[a-z0-9]+", text.lower())
            if len(at) * 2 < len(words) and f" {' '.join(words)} " not in ptext:
                # most of the phrase was filler-filtered ('One A Day' -> {day}); without the
                # exact phrase in the product, don't trust it ('Mrs. Meyer's Clean Day')
                score = min(score, 0.5)
            if score > best[0]:
                best = (score, f"alt '{text.strip()}' {n}/{len(at)}")
    return best


def discount(coupon, unit_price, qty):
    """$ saved by one coupon on `qty` units at `unit_price`."""
    t, v = coupon.get("type"), coupon.get("value")
    n = max(1, int(coupon.get("min_qty") or 1))
    # Kroger digital coupons are single-use per transaction unless they say
    # "use up to N times"; paper coupons are one per item, so default limit = 1.
    redemptions = min(qty // n, int(coupon.get("limit") or 1))
    if redemptions <= 0:
        return 0.0
    if t == "amount" and v:
        d = v * redemptions
    elif t == "percent" and v:
        d = unit_price * n * redemptions * v / 100
    elif t == "fixed_price" and v is not None:
        d = max(0.0, unit_price - v) * n * redemptions
    elif t == "free":
        d = unit_price * redemptions
    elif t == "bogo":
        d = unit_price * redemptions
    else:
        return 0.0
    return round(min(d, unit_price * qty), 2)


def qty_to_trigger(coupon, qty):
    """Smallest quantity >= qty that is a multiple of the coupon's min_qty."""
    n = max(1, int(coupon.get("min_qty") or 1))
    return math.ceil(qty / n) * n
