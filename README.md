# Kroger-Maxxing

Coupon-aware weekly grocery planning for Kroger, driven by Claude Code.

`/grocery-plan` (a Claude Code skill) interviews you about the week — budget, meals, what's
running low — builds a meal plan and shopping list, prices every item at your store using
**sale prices + your clipped digital coupons + paper coupons + fuel points**, suggests
store-brand swaps and stock-ups, and adds the winning items to your Kroger cart once you approve.

```
you ─► /grocery-plan ─► interview ─► needs.json ─► ./km optimize ─► review/confirm ─► ./km cart add
                                              ▲                ▲
                         Kroger Products API ─┘                └─ data/coupons.json (bookmarklet export)
```

Pure Python standard library — nothing to install beyond Python 3.10+.

## Setup

### 1. Kroger developer app (free, ~5 min)
1. Go to <https://developer.kroger.com>, create a developer account and sign in.
2. **My Apps → Create App** (Production environment).
   - APIs/scopes: **Products**, **Locations**, **Cart**, **Identity**.
   - Redirect URI: `http://localhost:8000/callback`
3. Copy the **Client ID** and **Client Secret**:
   ```sh
   cp .env.example .env    # then paste them into .env
   ```
   `.env` and everything in `data/` are gitignored.

### 2. Pick your store
```sh
./km stores 45202                       # your zip
./km stores 45202 --set 01400943        # locationId from the list
./km modality PICKUP                    # or DELIVERY
```

### 3. Sign in (needed only for adding to cart)
```sh
./km auth     # opens Kroger sign-in in your browser; tokens saved to data/tokens.json
```

### 4. Coupon bookmarklets
Kroger's public API has no coupon endpoint, so coupons come from your browser session.
```sh
python3 bookmarklets/build.py           # writes + prints two bookmarklets
```
Make bookmarks from the printed `javascript:...` text:
- **Clip + Export** (`clip-and-export.bookmarklet.txt`): loads every coupon (scroll / "load more"),
  clips all non-Boost coupons, then downloads the export. It replaces your old clip-all bookmarklet.
- **Export coupons** (`export-coupons.bookmarklet.txt`): export only, no clipping.

Each week, open **Savings → Coupons** on kroger.com, click **Clip + Export**, then:
```sh
./km coupons import                     # newest ~/Downloads/kroger-coupons*.json
./km coupons list --limit 20            # best-value usable coupons
```
The export holds each coupon card's text and clip-button label, its clipped/Boost state, and any
coupon JSON the page loaded. Boost-only coupons are ignored unless you set `"has_boost": true` in
`data/config.json`. As a last resort, select-all / copy the coupons page into a `.txt` file and run
`./km coupons import that.txt`.

## Weekly use
In Claude Code from this directory:
```
/grocery-plan
```

## CLI reference (`./km`)
| command | what it does |
|---|---|
| `status [--json]` | setup + data freshness |
| `stores <zip> [--set ID]` | find / choose store |
| `search "term" [--amount "1 gal"] [--qty N]` | coupon-aware pricing for one search |
| `coupons import [files…] [--merge]` | load bookmarklet export(s) |
| `coupons list [--search x] [--type fuel\|fixed_price…] [--shop-date D]` | usable coupons sorted by value |
| `optimize needs.json [--shop-date D] [--out results.json] [--json]` | price a whole list for a pickup date |
| `deals [--shop-date D] [--category meat] [--stockable] [--min-off 40]` | scan the store: sale prices + every coupon, stacked, ranked by % off |
| `watch [--shop-date D]` | price the watchlist (`data/watchlist.json`), flag deals and new lows |
| `history import [file]` / `history staples` | purchase history (Export Purchases bookmarklet) and your usual items |
| `coupons diff` | what changed between the last two coupon imports |
| `compare old.json new.json` | same list priced on two days |
| `cart price cart.json --shop-date D` | what a cart costs on the pickup date |
| `cart add cart.json [--dry-run]` | add items to your Kroger cart (add-only API) |
| `page data/plans/<date>` | render the week (meals.json + cart) as a planner web page |

### Paper coupons and fuel promos — `data/manual_deals.json`
```json
{
  "paper_coupons": [
    {"brand": "Tide", "description": "Save $2.00 on Tide Liquid 46 oz+", "source": "manufacturer",
     "expires": "2026-12-31"}
  ],
  "fuel_promos": [
    {"brand": "", "match": "gift card", "multiplier": 4, "expires": "2026-12-07"}
  ]
}
```
Savings terms are parsed from `description`; you can override with `type`
(`amount|percent|fixed_price|free|bogo`), `value`, `min_qty`, `limit`, `upcs`.

## How pricing works
For each need, the optimizer searches your store and, for every candidate product:
1. takes the sale price if lower than regular,
2. works out quantity from the needed amount (e.g. 1 gal → two ½-gal jugs),
3. finds matching coupons (UPC, then brand + keywords) and picks the best **legal stack**:
   ≤1 digital, ≤1 manufacturer, ≤1 store coupon per item; `min_qty` and use limits respected,
4. values fuel points (`$0.10/gal × gallons_per_fill / 100` per point),
5. ranks by real cost for the amount (or per-unit price when no amount is given), and also
   reports the best store brand, the best name brand, and "buy N to trigger" stock-up deals.

Weak coupon matches are flagged for Claude to verify against the product before they count.

## Limitations
- The Kroger cart API can only **add** items; it can't read or remove them. Review the cart on
  kroger.com before checkout.
- Coupon data relies on Kroger's website internals via the bookmarklet and may need updating if
  Kroger changes the site.
- Prices are for your selected store and modality; weight-sold items are estimates.
- Stacking rules vary by Kroger division. Check your local policy and adjust
  `allow_paper_with_manufacturer_digital` in `data/config.json` if needed.

## Roadmap
- Pantry audit (what's on hand shapes the list)
- Recipe library: your own recipes + source-linked web recipes
- Emailable images of the weekly plan
- **Multi-store week (Walmart, Sam's Club):** price each item across stores, split the week into
  per-store orders, and stock up where it's cheapest. Neither has a public consumer grocery/cart
  API, so this would use browser automation or exports (like the Kroger bookmarklets), plus a
  store-agnostic optimizer that weighs membership, minimums and trip count.

## Tests
```sh
python3 -m unittest discover -s tests -t .
```
