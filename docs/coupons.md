# Coupons

Kroger's public API has no coupon endpoint, so coupons come from the Kroger website through
bookmarklets that run in your own signed-in browser.

## Install the bookmarklets

```sh
python3 bookmarklets/build.py
```

This writes and prints three bookmarklets. For each, create a bookmark and paste the printed
`javascript:…` text as its URL:

| Bookmarklet | Run it on | What it does |
|---|---|---|
| **Clip + Export** (`clip-and-export.bookmarklet.txt`) | kroger.com → Savings → Coupons | Loads every coupon, clips all non-Boost ones, reads each coupon's details, downloads `kroger-coupons-YYYY-MM-DD.json` |
| **Export coupons** (`export-coupons.bookmarklet.txt`) | same | Same, without clipping |
| **Export purchases** (`export-purchases.bookmarklet.txt`) | kroger.com → Account → Purchases | Downloads `kroger-purchases-YYYY-MM-DD.json` for `./km history import` |

Rebuild and re-paste the bookmark whenever `bookmarklets/*.js` changes.

## Weekly routine

1. Wednesday or later (Kroger's deal week runs **Wednesday → Tuesday**), open Savings → Coupons.
2. Click **Clip + Export**. Watch the tab title: it counts through the coupon details and says
   "export done" at the end (about 1 second per coupon).
3. `./km coupons import` picks up the newest `kroger-coupons*.json` from `~/Downloads` or `data/`.
4. `./km coupons list --limit 20` and `./km coupons diff` show the best coupons and what changed.

## What the export captures

For each coupon card:

- the clip-button label, e.g. `Unclip for coupon: Save $1.00 on 2 General Mills Cereals coupon`,
  which gives the savings terms and the products it covers
- the card text: badge ("Weekly Digital Deal"), expiry ("Exp. Dec. 04")
- clipped and Boost-only state (Boost coupons are ignored unless `"has_boost": true` in `data/config.json`)
- **the details dialog text**, which supplies:
  - use limits ("Use up to 5 times per transaction")
  - the exact qualifying product and size ("Kroger Boneless Chicken Breast Cutlets (2.5 lb)")
  - exclusions ("excludes single serve")
  - pickup/delivery-only terms
  - the redemption deadline, which can be later than the download deadline

The optimizer enforces all of these. If a coupon's details weren't captured, its size is inferred
from its name and flagged for checking.

### If details come back empty

The details dialog is found by trying the card's "details"-style buttons, then its links and image.
If the first four cards never open a dialog, the export skips details to save time. Kroger may have
changed its page. The finish message reports how many coupons had details.

You can record details by hand in `data/coupon_overrides.json` (see
`examples/coupon_overrides.example.json`):

```json
{"kroger-chicken-cutlets-7.99": {"limit": 5, "size": "2.5 lb",
  "qualifier": "Kroger Boneless Chicken Breast Cutlets (2.5 lb)"}}
```

Coupon IDs are stable, readable names like `kroger-milk-1.59`; see them with `./km coupons list --json`.

## Paper coupons and fuel promos

Add them to `data/manual_deals.json` (format: `examples/manual_deals.example.json`). Savings terms
are parsed from `description`, or set `type` (`amount|percent|fixed_price|free|bogo`), `value`,
`min_qty`, `limit`, and `upcs`. Kroger mailer coupons are `"source": "store"`; brand coupons are
`"manufacturer"`.

## Last resort

Select all on the coupons page, paste into a `.txt` file, and `./km coupons import that.txt`.
