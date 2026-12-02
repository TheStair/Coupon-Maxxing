"""Command-line interface: ./km <command>  (designed to be driven by Claude Code)."""
import argparse
from collections import defaultdict
import glob
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

from . import config
from . import coupons as cp
from . import deals as dl
from . import history as hist
from . import page as pg
from . import optimizer as opt
from .kroger import Kroger, KrogerError


def _money(x):
    return f"${x:,.2f}" if x is not None else "-"


def _out(obj, as_json):
    if as_json:
        print(json.dumps(obj, indent=2))
        return True
    return False


def _date(s):
    return date.fromisoformat(s) if s else None


def load_coupon_pool(include_paper=True, shop_date=None):
    """Usable coupons on the shopping date (default today)."""
    store = config.read_json(config.COUPONS_FILE, {}) or {}
    boost = config.load_config().get("has_boost", False)
    pool = cp.active(store.get("coupons", []), today=shop_date, include_boost=boost)
    overrides = config.read_json(config.DATA / "coupon_overrides.json", {}) or {}
    for c in pool:   # re-derive from text so matcher fixes apply without a re-import
        if c.get("subject"):
            c["alts"] = cp.subject_alts(c["subject"])
        o = overrides.get(c["id"]) or {}
        if o.get("limit"):            # confirmed "use up to N times"
            c["limit"] = int(o["limit"])
        if o.get("size"):             # coupon only valid on this package size
            c["size_req"] = o["size"]
        if o.get("qualifier"):
            c["alts"] = [o["qualifier"]]
    manual = config.read_json(config.MANUAL_FILE, {}) or {}
    if include_paper:
        pool += cp.active(opt.manual_coupons(manual), today=shop_date)
    return pool, manual, store.get("imported_at")


# ---------------------------------------------------------------- commands
def cmd_status(a):
    env, cfg = config.load_env(), config.load_config()
    toks = config.read_json(config.TOKENS_FILE, {}) or {}
    store = config.read_json(config.COUPONS_FILE, {}) or {}
    manual = config.read_json(config.MANUAL_FILE, {}) or {}
    status = {
        "api_credentials": bool(env.get("KROGER_CLIENT_ID") and env.get("KROGER_CLIENT_SECRET")),
        "redirect_uri": env.get("KROGER_REDIRECT_URI"),
        "signed_in": "user" in toks,
        "store": {"location_id": cfg.get("location_id"), "name": cfg.get("store_name")},
        "modality": cfg.get("modality"),
        "coupons": {"count": len(store.get("coupons", [])),
                    "active": len(cp.active(store.get("coupons", []))),
                    "imported_at": store.get("imported_at")},
        "paper_coupons": len(manual.get("paper_coupons", [])),
        "fuel_promos": len(manual.get("fuel_promos", [])),
        "fuel_point_value": round(config.fuel_point_value(cfg), 4),
    }
    status["onboarding"] = onboarding_state(env, cfg, toks, store)
    if _out(status, a.json):
        return
    for k, v in status.items():
        if k != "onboarding":
            print(f"{k:18} {v}")
    ob = status["onboarding"]
    print(f"\nsetup: {'complete' if ob['complete'] else 'incomplete - run /setup in Claude Code'}")
    for step in ob["steps"]:
        print(f"  [{'x' if step['done'] else ' '}] {step['name']}{'' if step['required'] else ' (optional)'}")


def onboarding_state(env, cfg, toks, coupon_store):
    """Which first-run steps are done. The /setup skill walks through the missing ones."""
    household = config.read_json(config.DATA / "household.json", None) or {}
    history = config.read_json(config.DATA / "history.json", {}) or {}
    bm = config.ROOT / "bookmarklets"
    steps = [
        ("kroger_app", "Kroger developer app credentials in .env", True,
         bool(env.get("KROGER_CLIENT_ID") and env.get("KROGER_CLIENT_SECRET"))),
        ("store", "Store selected", True, bool(cfg.get("location_id"))),
        ("sign_in", "Signed in to Kroger (for adding to cart)", True, "user" in toks),
        ("bookmarklets", "Bookmarklets built", True, (bm / "clip-and-export.bookmarklet.txt").exists()),
        ("coupons", "First coupon export imported", True, bool(coupon_store.get("imported_at"))),
        ("household", "Household questionnaire completed", True, bool(household.get("onboarded_at"))),
        ("watchlist", "Watchlist of favorites", False, (config.DATA / "watchlist.json").exists()),
        ("history", "Purchase history imported", False, bool(history.get("items"))),
        ("walmart", "Walmart I/O configured", False,
         bool(env.get("WALMART_SANDBOX_CONSUMER_ID") or env.get("WALMART_PROD_CONSUMER_ID"))),
    ]
    rows = [{"id": i, "name": n, "required": r, "done": d} for i, n, r, d in steps]
    return {"complete": all(x["done"] for x in rows if x["required"]),
            "next": next((x["id"] for x in rows if not x["done"] and x["required"]), None),
            "steps": rows}


def cmd_auth(a):
    k = Kroger()
    if a.callback:
        k.login_from_redirect(a.callback)
    elif a.manual:
        _, url = k.auth_url()
        print("1. Open this link and sign in to Kroger:\n   " + url + "\n"
              "2. Your browser ends on a localhost page (it may say it can't connect - fine).\n"
              "3. Copy that page's full URL from the address bar and run:\n"
              "   ./km auth --callback '<that URL>'", flush=True)
        return
    else:
        k.login(open_browser=not a.no_browser)
    print("Signed in to Kroger; cart access is ready.")


def cmd_stores(a):
    k = Kroger()
    cfg = config.load_config()
    if a.set:
        locs = k.locations(a.zip, limit=20, chain=a.chain) if a.zip else []
        match = next((l for l in locs if l["locationId"] == a.set), None)
        cfg["location_id"] = a.set
        cfg["store_name"] = (f"{match['name']} — {match['address']['addressLine1']}, "
                             f"{match['address']['city']}") if match else None
        config.save_config(cfg)
        print(f"Store set to {a.set} {cfg['store_name'] or ''}")
        return
    locs = k.locations(a.zip, limit=a.limit, chain=a.chain)
    rows = [{"location_id": l["locationId"], "name": l.get("name"),
             "address": f"{l['address'].get('addressLine1')}, {l['address'].get('city')} "
                        f"{l['address'].get('zipCode')}"} for l in locs]
    if _out(rows, a.json):
        return
    for r in rows:
        print(f"{r['location_id']}  {r['name']:30}  {r['address']}")


def cmd_modality(a):
    cfg = config.load_config()
    cfg["modality"] = a.modality.upper()
    config.save_config(cfg)
    print(f"Modality set to {cfg['modality']}")


def cmd_search(a):
    k = Kroger()
    pool, manual, _ = load_coupon_pool(shop_date=_date(a.shop_date))
    cfg = {**config.load_config(), "_shop_date": a.shop_date}
    prods = k.search_products(a.term, limit=a.limit, brand=a.brand)
    need = {"name": a.term, "query": a.term, "amount": a.amount, "qty": a.qty}
    res = opt.optimize_need(need, prods, pool, manual, cfg, top=a.limit)
    if _out(res, a.json):
        return
    _print_need(res)


def _print_need(res):
    print(f"\n== {res['need']}  (query: {res.get('query')!r}"
          f"{', amount ' + res['amount'] if res.get('amount') else ''}; ranked by {res.get('ranked_by')})")
    if not res.get("options"):
        print("   " + res.get("note", "no options"))
        return
    for i, r in enumerate(res["options"], 1):
        sale = f" sale {_money(r['promo'])}" if r["promo"] else ""
        cpn = "; ".join(f"-{_money(c['saved'])} {c['kind']}/{c['source']} [{c['id']}]"
                        for c in r["coupons"])
        pu = f"${r['per_unit']:.3f}{r['per_unit_label'][1:]}" if r["per_unit"] else ""
        tag = " [store brand]" if r["store_brand"] else ""
        print(f"{i:>2}. {r['qty']} x {r['brand']} {r['description']} ({r['size']}){tag}")
        print(f"     reg {_money(r['regular'])}{sale} -> net {_money(r['net'])}  {pu}"
              f"  fuel {r['fuel_points']}pt{'' if r['fuel_multiplier'] == 1 else f' ({r['fuel_multiplier']}x)'}"
              f"{'  coupons: ' + cpn if cpn else ''}")
        for f in r["flags"]:
            print(f"     ! {f}")
        for nm in r["coupon_needs_more"]:
            print(f"     + coupon needs qty {nm['min_qty']}: {nm['description']} [{nm['id']}]")
        for pc in r.get("possible_coupons", []):
            print(f"     ? possible coupon (not applied): {pc['description']} [{pc['id']}]")
    for v in res.get("stock_up", []):
        print(f"   STOCK-UP: {v['qty']} x {v['brand']} {v['description']} -> {_money(v['net'])}"
              f" (${v['per_unit']:.3f}{v['per_unit_label'][1:]})")


def cmd_coupons_import(a):
    paths = a.files
    if not paths:
        cands = sorted([f for d in (os.path.expanduser("~/Downloads"), str(config.DATA))
                        for ext in ("json", "txt") for f in glob.glob(f"{d}/kroger-coupons*.{ext}")],
                       key=os.path.getmtime, reverse=True)
        if not cands:
            sys.exit("No files given and no kroger-coupons*.json in ~/Downloads or data/.")
        paths = cands[:1]
    new = cp.load_files(paths)
    if a.merge:
        old = (config.read_json(config.COUPONS_FILE, {}) or {}).get("coupons", [])
        new = cp.dedupe(new + old)
    snap = {"imported_at": datetime.now().isoformat(timespec="seconds"),
            "sources": [str(Path(p).name) for p in paths], "coupons": new}
    config.write_private_json(config.COUPONS_FILE, snap)
    config.write_private_json(
        SNAP_DIR / f"{snap['imported_at'].replace(':', '')}.json", snap)
    typed = sum(1 for c in new if c["type"] != "unknown")
    boost = sum(1 for c in new if c.get("boost"))
    unclipped = sum(1 for c in new if c.get("clipped") is False)
    print(f"Imported {len(new)} coupons from {', '.join(paths)}: {typed} with parsed savings, "
          f"{boost} Boost-only, {unclipped} not clipped, {len(cp.active(new))} usable.")


SNAP_DIR = config.DATA / "coupon_snapshots"


def _cval(c):
    return {"amount": f"${c['value']:.2f} off", "percent": f"{c['value']:g}% off",
            "fixed_price": f"${c['value']:.2f}", "fuel": f"{c['value']}x pts"}.get(
        c["type"], c["type"]) if c.get("value") is not None else c["type"]


def cmd_coupons_diff(a):
    snaps = sorted(SNAP_DIR.glob("*.json"))
    if a.old and a.new:
        old_p, new_p = Path(a.old), Path(a.new)
    elif len(snaps) >= 2:
        old_p, new_p = snaps[-2], snaps[-1]
    else:
        sys.exit("Need two coupon imports to diff (each ./km coupons import saves a snapshot).")
    old = {c["id"]: c for c in json.loads(old_p.read_text())["coupons"] if not c.get("boost")}
    new = {c["id"]: c for c in json.loads(new_p.read_text())["coupons"] if not c.get("boost")}
    added = [new[k] for k in new.keys() - old.keys()]
    gone = [old[k] for k in old.keys() - new.keys()]
    changed = [(old[k], new[k]) for k in old.keys() & new.keys()
               if (old[k]["value"], old[k].get("expires")) != (new[k]["value"], new[k].get("expires"))]
    res = {"old": old_p.name, "new": new_p.name,
           "added": added, "removed": gone, "changed": [{"old": o, "new": n} for o, n in changed]}
    if _out(res, a.json):
        return
    print(f"Coupons {old_p.stem} -> {new_p.stem}: +{len(added)} new, -{len(gone)} gone, "
          f"{len(changed)} changed")
    for title, rows in (("NEW", added), ("GONE", gone)):
        if rows:
            print(f"\n{title}:")
            for c in sorted(rows, key=lambda c: c["description"]):
                exp = f"  (exp {c['expires']})" if c.get("expires") else ""
                print(f"  {_cval(c):>12}  {c['description'][:80]}{exp}")
    if changed:
        print("\nCHANGED:")
        for o, n in changed:
            print(f"  {n['description'][:60]}: {_cval(o)} exp {o.get('expires')} -> "
                  f"{_cval(n)} exp {n.get('expires')}")


def cmd_compare(a):
    """Compare two optimize --out results (e.g. same needs.json today vs tomorrow)."""
    A, B = (json.loads(Path(f).read_text()) for f in (a.old, a.new))
    bmap = {r["need"]: r for r in B["results"]}
    print(f"{A.get('generated_at')} ({A.get('shop_date')})  vs  {B.get('generated_at')} ({B.get('shop_date')})")
    for r in A["results"]:
        o, n = r.get("best"), (bmap.get(r["need"]) or {}).get("best")
        if not o or not n:
            continue
        same = o["upc"] == n["upc"]
        delta = n["net"] - o["net"]
        mark = "  " if abs(delta) < 0.01 and same else ("▲ " if delta > 0 else "▼ ")
        print(f"{mark}{r['need'][:22]:22} {_money(o['net']):>8} -> {_money(n['net']):>8} "
              f"({'+' if delta >= 0 else ''}{delta:.2f})"
              f"{'' if same else f'  pick changed: {o["brand"]} {o["size"]} -> {n["brand"]} {n["size"]}'}")
    sa, sb = A["summary"], B["summary"]
    print(f"\nTotal {_money(sa['net_total'])} -> {_money(sb['net_total'])} "
          f"(savings {_money(sa['savings'])} -> {_money(sb['savings'])})")


def cmd_history_import(a):
    paths = a.files
    if not paths:
        cands = sorted([f for d in (os.path.expanduser("~/Downloads"), str(config.DATA))
                        for f in glob.glob(f"{d}/kroger-purchases*.json")],
                       key=os.path.getmtime, reverse=True)
        if not cands:
            sys.exit("No kroger-purchases*.json in ~/Downloads or data/.")
        paths = cands[:1]
    new = [i for p in paths for i in hist.load_export_file(p)]
    if not new:
        sys.exit(f"Found no purchase line items in {paths}. Share the file with Claude so the "
                 f"parser can be adapted to its shape.")
    items = hist.merge(hist.load(), new)
    if not a.no_enrich:
        try:
            items = hist.enrich(items, Kroger())
        except KrogerError as e:
            print(f"(skipping product lookup: {e})")
    hist.save(items)
    trips = len({i["trip"] for i in items})
    print(f"Imported {len(new)} line items; history now {len(items)} items over {trips} trips "
          f"({items[0]['date']} .. {items[-1]['date']}).")


def cmd_history_staples(a):
    items = hist.merge(hist.load(), hist.cart_log_items())
    res = hist.staples(items, as_of=_date(a.as_of), min_trips=a.min_trips)
    if _out(res, a.json):
        return
    if not res["trips"]:
        print("No purchase history yet. Run the Export Purchases bookmarklet, then ./km history import")
        return
    print(f"{res['trips']} trips {res['from']} .. {res['to']} "
          f"(typically every {res['avg_days_between_trips']} days)\n")
    print(f"{'share':>5} {'times':>5} {'every':>6} {'last':>10}  item")
    for r in res["items"][: a.limit]:
        every = f"{r['cadence_days']:g}d" if r["cadence_days"] else "-"
        due = "  ← due" if r["due"] else ""
        price = f"  ~{_money(r['avg_unit_price'])}" if r["avg_unit_price"] else ""
        print(f"{r['trip_share']:>5.0%} {r['times_bought']:>5} {every:>6} {r['last_bought']:>10}  "
              f"{r['typical_qty']:g} x {r['description'][:60]}{price}{due}")
    print("\nCategories by share of trips:")
    for c in res["categories"][:12]:
        print(f"  {c['trip_share']:>4.0%}  {c['category']}")


WATCH_FILE = config.DATA / "watchlist.json"
PRICE_LOG = config.DATA / "price_history.jsonl"


def cmd_watch(a):
    """Price watchlist items, log observed prices, flag deals / new lows."""
    spec = config.read_json(WATCH_FILE, None)
    if not spec or not spec.get("needs"):
        sys.exit("No data/watchlist.json (same format as needs.json, optional target_price).")
    k = Kroger()
    cfg = {**config.load_config(), "_shop_date": a.shop_date}
    pool, manual, _ = load_coupon_pool(shop_date=_date(a.shop_date))
    past = defaultdict(list)
    if PRICE_LOG.exists():
        for line in PRICE_LOG.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                past[rec["upc"]].append(rec)
    today = date.today().isoformat()
    rows, log = [], []
    for need in spec["needs"]:
        res = opt.optimize_need(need, k.search_products(need["query"], limit=25), pool, manual, cfg)
        for o in res["options"][:1] + ([res["best_store_brand"]] if a.store_brand and
                                        res.get("best_store_brand") else []):
            if not o:
                continue
            hist_net = [r["net"] for r in past[o["upc"]] if r["date"] != today]
            low = min(hist_net) if hist_net else None
            why = []
            if o["promo"]:
                why.append(f"sale (ends {o['promo_ends']})" if o.get("promo_ends") else "sale")
            if o["coupons"]:
                why.append("coupon " + ", ".join(c["id"] for c in o["coupons"]))
            if need.get("target_price") and o["net"] / o["qty"] <= need["target_price"]:
                why.append(f"at/below target ${need['target_price']:.2f}")
            if low is not None and o["net"] < low - 0.005:
                why.append(f"lowest seen (prev low ${low:.2f})")
            rows.append({"watch": need["name"], "upc": o["upc"], "description": o["description"],
                         "size": o["size"], "regular": o["regular"], "net": o["net"],
                         "deal": bool(why), "why": why, "prev_low": low, "seen": len(hist_net)})
            log.append({"date": today, "upc": o["upc"], "description": o["description"],
                        "regular": o["regular"], "net": o["net"], "store": cfg.get("location_id")})
    with PRICE_LOG.open("a") as f:
        for r in log:
            f.write(json.dumps(r) + "\n")
    if _out(rows, a.json):
        return
    for r in rows:
        tag = "DEAL " if r["deal"] else "     "
        low = f"  (low ${r['prev_low']:.2f} over {r['seen']} checks)" if r["prev_low"] is not None else ""
        print(f"{tag}{r['watch'][:28]:28} {_money(r['net']):>7} (reg {_money(r['regular'])})  "
              f"{r['description'][:45]} {r['size']}{low}"
              f"{'  <- ' + '; '.join(r['why']) if r['why'] else ''}")


def cmd_deals(a):
    k = Kroger()
    cfg = {**config.load_config(), "_shop_date": a.shop_date}
    pool, manual, _ = load_coupon_pool(shop_date=_date(a.shop_date))
    res = dl.scan(k, pool, manual, cfg, coupon_sweep=not a.no_coupons)
    elsewhere = [w.lower() for w in ((config.read_json(config.DATA / "household.json", {}) or {})
                                     .get("buys_elsewhere") or {})]
    res["deals"] = [r for r in res["deals"]
                    if not any(w in f"{r['brand']} {r['description']}".lower() for w in elsewhere)]
    rows = [r for r in res["deals"] if r["pct_off"] >= a.min_off / 100
            and (not a.stockable or r["shelf"] in ("stockable", "freezer"))
            and (not a.search or a.search.lower() in f"{r['brand']} {r['description']}".lower())
            and (not a.category or a.category.lower() in " ".join(r.get("categories") or []).lower())]
    out = {"shop_date": a.shop_date or date.today().isoformat(), "queries": res["queries"],
           "count": len(rows), "deals": rows}
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=1))
    if _out(out, a.json):
        return
    print(f"{len(rows)} deals ≥{a.min_off}% off from {res['queries']} searches "
          f"(shop date {out['shop_date']})\n")
    print(f"{'off':>4} {'each':>7} {'reg':>7}  {'shelf':10} {'max':>4}  item")
    for r in rows[: a.limit]:
        how = []
        if r["promo"]:
            how.append("sale" + (f"→{r['promo_ends'][5:]}" if r.get("promo_ends") else ""))
        how += [f"{c['kind'][:3]}:{c['id']}" for c in r["coupons"]]
        mx = "∞" if r["max_qty_at_deal"] is None else (
            str(r["max_qty_at_deal"]) + ("" if r.get("uses_confirmed") in (None, True) else "?"))
        qty = f"{r['qty']}x " if r["qty"] > 1 else ""
        print(f"{r['pct_off']:>4.0%} {_money(r['net_each']):>7} {_money(r['regular']):>7}  "
              f"{r['shelf']:10} {mx:>4}  {qty}{r['brand'][:14]} {r['description'][:48]} ({r['size']})"
              f"  [{', '.join(how)}]")


def cmd_page(a):
    d = Path(a.plan_dir)
    out = Path(a.out) if a.out else d / "planner.html"
    out.write_text(pg.render(d))
    print(f"Wrote {out}")


def cmd_walmart(a):
    from . import walmart as wm
    try:
        w = wm.Walmart(a.env)
        if a.wcmd == "stores":
            rows = w.stores(zip_code=a.zip)
            if _out(rows, a.json):
                return
            for r in rows[:a.limit]:
                print(f"#{r['no']:<6} {r['name']:28} {r['streetAddress']}, {r['city']} {r['zip']}")
        elif a.wcmd in ("search", "lookup"):
            if a.wcmd == "search":
                res = w.search(a.term, num_items=a.limit)
            else:
                res = w.lookup(ids=a.ids.split(",") if a.ids else None, upc=a.upc)
            items = [wm.normalize_item(i) for i in (res.get("items") or [])]
            if not a.all_sellers:
                items = [i for i in items if i["sold_by_walmart"]]
            if _out({"env": w.env_name, "total": res.get("totalResults"), "items": items}, a.json):
                return
            if not items:
                print(f"No items ({w.env_name}: {res.get('message') or 'empty'}). "
                      f"Sandbox search returns no items; production does.")
            for i in items:
                deal = f"  [{', '.join(i['deal'])}]" if i["deal"] else ""
                print(f"{i['item_id']:>12}  {_money(i['price']):>8}  {i['name'][:60]}  {i['size'] or ''}{deal}")
        elif a.wcmd == "cartlink":
            lines = [(x.split(":")[0], x.split(":")[1] if ":" in x else 1) for x in a.items]
            print(wm.cart_link(lines))
    except wm.WalmartError as e:
        sys.exit(f"error: {e}")


def cmd_coupons_list(a):
    pool, _, imported = load_coupon_pool(include_paper=not a.digital_only,
                                         shop_date=_date(a.shop_date))
    if a.search:
        q = a.search.lower()
        pool = [c for c in pool if q in f"{c['brand']} {c['description']} {c['details']}".lower()]

    if a.type:
        pool = [c for c in pool if c["type"] == a.type]

    def est(c):  # rough $ value for sorting
        return {"amount": c["value"] or 0, "percent": (c["value"] or 0) / 20, "fuel": 5,
                "free": 4, "bogo": 4, "fixed_price": 1}.get(c["type"], 0)
    pool.sort(key=est, reverse=True)
    pool = pool[: a.limit]
    if _out({"imported_at": imported, "coupons": pool}, a.json):
        return
    print(f"(coupons imported {imported})")
    for c in pool:
        val = {"amount": lambda: _money(c["value"]), "percent": lambda: f"{c['value']:g}%",
               "fixed_price": lambda: f"@{_money(c['value'])}",
               "fuel": lambda: f"{c['value']}x pts"}.get(c["type"], lambda: c["type"])()
        req = f" buy {c['min_qty']}" if (c.get("min_qty") or 1) > 1 else ""
        who = f"{c['brand']} · " if c.get("brand") else ""
        exp = f"  exp {c['expires']}" if c.get("expires") else ""
        print(f"{val:>8}{req:7} {c['kind'][:5]:5} {c['source'][:5]:5} {who}{c['description'][:90]}{exp}")


def cmd_optimize(a):
    spec = json.loads(Path(a.needs).read_text())
    needs = spec["needs"] if isinstance(spec, dict) else spec
    k = Kroger()
    cfg = {**config.load_config(), "_shop_date": a.shop_date}
    pool, manual, imported = load_coupon_pool(shop_date=_date(a.shop_date))
    results = []
    for need in needs:
        try:
            prods = k.search_products(need.get("query") or need["name"], limit=need.get("limit", 30))
        except KrogerError as e:
            results.append({"need": need.get("name"), "options": [], "note": str(e)})
            continue
        results.append(opt.optimize_need(need, prods, pool, manual, cfg, top=a.top))
    out = {"generated_at": datetime.now().isoformat(timespec="seconds"),
           "store": cfg.get("store_name") or cfg.get("location_id"),
           "modality": cfg.get("modality"), "coupons_imported_at": imported,
           "shop_date": a.shop_date or date.today().isoformat(),
           "results": results, "summary": opt.summarize(results)}
    if a.out:
        Path(a.out).write_text(json.dumps(out, indent=2))
    if _out(out, a.json):
        return
    for r in results:
        _print_need(r)
    s = out["summary"]
    print(f"\nBest-pick total: {_money(s['net_total'])} (regular {_money(s['regular_total'])}, "
          f"saving {_money(s['savings'])}, ~{s['fuel_points']} fuel pts)")
    if s["unmatched"]:
        print(f"Unmatched needs: {', '.join(s['unmatched'])}")
    if a.out:
        print(f"Full results written to {a.out}")


def cmd_cart_price(a):
    """Price an existing cart.json for a given shopping date (sales/coupons expire!)."""
    from concurrent.futures import ThreadPoolExecutor
    spec = json.loads(Path(a.cart).read_text())
    items = spec["items"] if isinstance(spec, dict) else spec
    k = Kroger()
    k.app_token()
    cfg = {**config.load_config(), "_shop_date": a.shop_date}
    pool, manual, _ = load_coupon_pool(shop_date=_date(a.shop_date))
    def one(i):
        try:
            p = k.product(i["upc"])
            return i, opt.price_item(p, (p.get("items") or [{}])[0], int(i["quantity"]), pool, manual,
                                     cfg, cfg.get("modality", "PICKUP"), min_match=0.8)
        except KrogerError:
            return i, None
    with ThreadPoolExecutor(8) as ex:
        rows = list(ex.map(one, items))
    out, tot_then, tot_now = [], 0.0, 0.0
    for i, r in rows:
        then = float(i.get("net") or 0)
        now = r["net"] if r else None
        tot_then += then
        tot_now += now if now is not None else then
        out.append({"upc": i["upc"], "qty": i["quantity"], "description": i.get("description", ""),
                    "planned": then, "on_date": now, "regular": r and round(r["regular"] * r["qty"], 2),
                    "lost": round((now or 0) - then, 2), "deal": bool(r and (r["promo"] or r["coupons"])),
                    "coupons": r and [c["id"] for c in r["coupons"]], "flags": r and r["flags"]})
    res = {"shop_date": a.shop_date, "planned_total": round(tot_then, 2), "total_on_date": round(tot_now, 2),
           "lines": sorted(out, key=lambda x: -x["lost"])}
    if _out(res, a.json):
        return
    print(f"Cart priced for {a.shop_date or 'today'}: planned ${tot_then:.2f} -> ${tot_now:.2f}\n")
    for x in res["lines"]:
        mark = "LOST " if x["lost"] > 0.25 else ("     " if x["deal"] else "reg  ")
        now = "?" if x["on_date"] is None else f"${x['on_date']:.2f}"
        print(f"{mark}{x['qty']}x {x['description'][:58]:58} planned ${x['planned']:6.2f} -> {now:>7}"
              f"{'  (+' + format(x['lost'], '.2f') + ')' if x['lost'] > 0.25 else ''}")


def cmd_cart_add(a):
    spec = json.loads(Path(a.cart).read_text())
    items = spec["items"] if isinstance(spec, dict) else spec
    cfg = config.load_config()
    modality = (a.modality or (spec.get("modality") if isinstance(spec, dict) else None)
                or cfg.get("modality", "PICKUP"))
    bad = [i for i in items if not i.get("upc") or int(i.get("quantity", 0)) < 1]
    if bad:
        sys.exit(f"Invalid cart lines (need upc + quantity>=1): {bad}")
    print(f"{'DRY RUN — ' if a.dry_run else ''}Adding {len(items)} lines ({modality}):")
    for i in items:
        print(f"  {i['quantity']} x {i.get('description', '')} [{i['upc']}]")
    if a.dry_run:
        return
    status = Kroger().add_to_cart(items, modality=modality)
    hist.log_cart(items)
    print(f"Kroger cart API responded {status}. Note: the API adds to existing quantities and "
          f"cannot remove items; review the cart on kroger.com before checkout.")


# ---------------------------------------------------------------- parser
def main(argv=None):
    p = argparse.ArgumentParser(prog="km", description="Coupon-Maxxing grocery optimizer")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="show setup / data status")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("auth", help="sign in to Kroger (needed for cart)")
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--manual", action="store_true",
                   help="print the sign-in link; finish with --callback")
    s.add_argument("--callback", metavar="URL", help="redirect URL from the browser address bar")
    s.set_defaults(fn=cmd_auth)

    s = sub.add_parser("stores", help="find stores near a zip, or --set one")
    s.add_argument("zip", nargs="?")
    s.add_argument("--set", metavar="LOCATION_ID")
    s.add_argument("--chain", default="KROGER")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_stores)

    s = sub.add_parser("modality", help="PICKUP or DELIVERY")
    s.add_argument("modality", choices=["PICKUP", "DELIVERY", "pickup", "delivery"])
    s.set_defaults(fn=cmd_modality)

    s = sub.add_parser("search", help="search products with coupon-aware pricing")
    s.add_argument("term")
    s.add_argument("--amount", help='e.g. "1 gal", "2 lb", "24 ct"')
    s.add_argument("--qty", type=int, default=1)
    s.add_argument("--brand")
    s.add_argument("--shop-date", metavar="YYYY-MM-DD",
                   help="pickup/shopping date; coupons expiring before it are ignored")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_search)

    c = sub.add_parser("coupons", help="import / list clipped coupons")
    csub = c.add_subparsers(dest="ccmd", required=True)
    s = csub.add_parser("import", help="import bookmarklet export(s); default newest in ~/Downloads")
    s.add_argument("files", nargs="*")
    s.add_argument("--merge", action="store_true", help="merge with existing instead of replacing")
    s.set_defaults(fn=cmd_coupons_import)
    s = csub.add_parser("list", help="list active coupons by value")
    s.add_argument("--search")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--digital-only", action="store_true")
    s.add_argument("--shop-date", metavar="YYYY-MM-DD",
                   help="pickup/shopping date; coupons expiring before it are ignored")
    s.add_argument("--type", choices=["amount", "percent", "fixed_price", "free", "bogo", "fuel",
                                      "unknown"])
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_coupons_list)

    s = csub.add_parser("diff", help="what changed between the last two coupon imports")
    s.add_argument("old", nargs="?")
    s.add_argument("new", nargs="?")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_coupons_diff)

    h = sub.add_parser("history", help="purchase history + staples")
    hsub = h.add_subparsers(dest="hcmd", required=True)
    s = hsub.add_parser("import", help="import Export Purchases bookmarklet file(s)")
    s.add_argument("files", nargs="*")
    s.add_argument("--no-enrich", action="store_true", help="skip Products API lookups")
    s.set_defaults(fn=cmd_history_import)
    s = hsub.add_parser("staples", help="what you buy regularly and what's due")
    s.add_argument("--min-trips", type=int, default=2)
    s.add_argument("--as-of", metavar="YYYY-MM-DD")
    s.add_argument("--limit", type=int, default=40)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_history_staples)

    s = sub.add_parser("deals", help="scan the store for sale + coupon deals (weekly-ad style)")
    s.add_argument("--shop-date", metavar="YYYY-MM-DD")
    s.add_argument("--min-off", type=int, default=25, help="minimum %% off (default 25)")
    s.add_argument("--stockable", action="store_true", help="only pantry/household/freezer items")
    s.add_argument("--search", help="filter results by text")
    s.add_argument("--category", help='filter by Kroger category text, e.g. "meat", "produce", "frozen"')
    s.add_argument("--no-coupons", action="store_true", help="skip the per-coupon sweep")
    s.add_argument("--limit", type=int, default=60)
    s.add_argument("--out", help="write all deals as JSON here")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_deals)

    s = sub.add_parser("watch", help="price watchlist items, flag deals, log price history")
    s.add_argument("--shop-date", metavar="YYYY-MM-DD")
    s.add_argument("--store-brand", action="store_true", help="also show best store-brand alt")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_watch)

    s = sub.add_parser("page", help="render a plan folder (meals.json + cart) as a web page")
    s.add_argument("plan_dir")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_page)

    wp = sub.add_parser("walmart", help="Walmart I/O: stores, search, lookup, cart link")
    wp.add_argument("--env", choices=["sandbox", "prod"], help="default: WALMART_ENV in .env")
    wsub = wp.add_subparsers(dest="wcmd", required=True)
    s = wsub.add_parser("stores")
    s.add_argument("zip")
    s.add_argument("--limit", type=int, default=8)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_walmart)
    s = wsub.add_parser("search")
    s.add_argument("term")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--all-sellers", action="store_true", help="include marketplace sellers")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_walmart)
    s = wsub.add_parser("lookup")
    s.add_argument("--ids")
    s.add_argument("--upc")
    s.add_argument("--all-sellers", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_walmart)
    s = wsub.add_parser("cartlink", help="one link that adds items to your walmart.com cart")
    s.add_argument("items", nargs="+", metavar="ITEMID[:QTY]")
    s.set_defaults(fn=cmd_walmart)

    s = sub.add_parser("compare", help="compare two optimize --out results files")
    s.add_argument("old")
    s.add_argument("new")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("optimize", help="price a needs.json list")
    s.add_argument("needs")
    s.add_argument("--top", type=int, default=5)
    s.add_argument("--shop-date", metavar="YYYY-MM-DD",
                   help="pickup/shopping date; coupons expiring before it are ignored")
    s.add_argument("--out", help="write full JSON results here")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_optimize)

    s = sub.add_parser("cart", help="cart operations")
    ksub = s.add_subparsers(dest="kcmd", required=True)
    s = ksub.add_parser("price", help="price a cart.json for a shopping date")
    s.add_argument("cart")
    s.add_argument("--shop-date", metavar="YYYY-MM-DD")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_cart_price)
    s = ksub.add_parser("add", help="add cart.json items to your Kroger cart")
    s.add_argument("cart")
    s.add_argument("--modality", choices=["PICKUP", "DELIVERY"])
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_cart_add)

    a = p.parse_args(argv)
    try:
        a.fn(a)
    except KrogerError as e:
        sys.exit(f"error: {e}")
