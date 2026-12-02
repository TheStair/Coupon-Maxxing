# Coupon-Maxxing

Coupon-aware weekly grocery planning, driven by [Claude Code](https://claude.com/claude-code).

Type `/grocery-plan` and Claude interviews you about the week: pickup date, budget, how many dinners,
what's running low. It builds a meal plan from **real, source-linked recipes**, prices every item at your
store with **sale prices + clipped digital coupons + paper coupons + fuel points** under the store's
stacking rules, finds stock-up deals, and adds the winning items to your Kroger cart once you approve.
It also publishes the week as a planner web page: schedule, recipes, and a check-off shopping list.

```
/grocery-plan ─► interview ─► deal scan ─► meal plan + list ─► ./km optimize ─► you approve ─► ./km cart add
                                  ▲                                  ▲
         Kroger Products API ─────┴──── clipped coupons (bookmarklet export) + paper coupons
```

Pure Python standard library plus the system `openssl`. Nothing to `pip install`.

> **Not affiliated with Kroger or Walmart.** This is a personal tool that uses Kroger's public developer
> API, Walmart's affiliate API, and bookmarklets that run in *your own* signed-in browser session.
> You are responsible for following each retailer's terms of use.

## What it does

| | |
|---|---|
| **Prices a list** | For each need ("2% milk, 1 gal"), searches your store and computes the real cost of every candidate: quantity to reach the amount, sale price, the best legal coupon stack, fuel points. Ranks by total cost or per-unit price. |
| **Respects stacking rules** | Sale price + one digital coupon *or* paper coupons (never both on one item); at most one store and one manufacturer coupon; `min_qty`; "use up to N times" limits; required sizes and exclusions from the coupon's terms. |
| **Scans for deals** | `./km deals` sweeps ~80 categories and every coupon you hold, ranked by % off, with "buy N to max it out" for stockable items. |
| **Knows the calendar** | Prices for your *pickup date*: coupons that expire first are dropped and sales that end first are priced at regular. |
| **Learns your habits** | Imports purchase history and finds your staples and their cadence. Keeps a watchlist of items you always want to catch on sale. |
| **Fills your cart** | Adds the final list to your Kroger cart via the API (add-only). Builds a one-click Walmart cart link (experimental). |
| **Shows the week** | Renders a planner page: dinners in fridge-safe order, recipes with source links, aisle-grouped list with kroger.com links. |

## Quick start

Open this folder in Claude Code and type **`/setup`**. It walks you through everything below, one step
at a time, then asks a short questionnaire about your household (diet, cooking style, budget, deal
style, favorites) so plans fit you. `/grocery-plan` starts it automatically on first use.

Prefer doing it by hand:

1. Get Kroger API credentials and sign in: [docs/setup-kroger.md](docs/setup-kroger.md)
2. Set up the coupon bookmarklets: [docs/coupons.md](docs/coupons.md)
3. (Optional) Walmart I/O: [docs/setup-walmart.md](docs/setup-walmart.md)
4. Copy the example files you want from `examples/` into `data/` (see [docs/data-files.md](docs/data-files.md))
5. In Claude Code, from this folder: `/grocery-plan`

```sh
cp .env.example .env          # add your Kroger client ID/secret
./km stores 45202             # find your store
./km stores 45202 --set <locationId>
./km auth                     # sign in (only needed to add to cart)
./km status
```

## CLI reference (`./km`)

| Command | What it does |
|---|---|
| `status [--json]` | Setup and data freshness |
| `stores <zip> [--set ID]` · `modality PICKUP\|DELIVERY` · `auth [--manual \| --callback URL]` | Store, fulfillment, Kroger sign-in |
| `coupons import [files…]` · `coupons list [--type fuel\|fixed_price…]` · `coupons diff` | Load the bookmarklet export, browse coupons, see what changed |
| `search "term" [--amount "1 gal"] [--qty N] [--shop-date D]` | Coupon-aware pricing for one search |
| `optimize needs.json [--shop-date D] [--out results.json]` | Price a whole list |
| `deals [--shop-date D] [--category meat] [--stockable] [--min-off 40]` | Scan the store for deals |
| `watch [--shop-date D]` | Price your watchlist, flag deals and new lows |
| `history import [file]` · `history staples` | Purchase history and your usual items |
| `cart price cart.json --shop-date D` · `cart add cart.json [--dry-run]` | What a cart costs on a date; add it to Kroger |
| `compare old.json new.json` | The same list priced on two days |
| `page data/plans/<date>` | Render the week as a planner web page |
| `walmart stores <zip>` · `walmart search "term"` · `walmart lookup --ids/--upc` · `walmart cartlink ID:QTY…` | Walmart I/O |

## Docs

- [Kroger setup](docs/setup-kroger.md): developer app, redirect URI, sign-in, store
- [Coupons](docs/coupons.md): the Clip + Export bookmarklet, coupon details, paper coupons, troubleshooting
- [Walmart I/O setup](docs/setup-walmart.md): key pairs, sandbox vs production, request signing, known issues
- [How pricing works](docs/pricing.md): stacking rules, quantities, fuel points, deal scan, pickup dates
- [Data files](docs/data-files.md): everything in `data/` and its format

## Limitations

- **Kroger's cart API is add-only.** It can't read, change, or remove cart items. Review the cart on kroger.com.
- **The kroger.com cart shows regular prices.** Sale prices and digital coupons apply at checkout.
- **Coupons come from the website, not an API.** The bookmarklets read the coupon page and may need updates when Kroger changes it.
- **Pickup date matters.** Deals run Wednesday to Tuesday; a plan priced for today may not hold for tomorrow's slot.
- **Walmart prices are walmart.com prices.** Store-specific pickup pricing isn't confirmed, and production access needs a Walmart I/O subscription.
- Stacking policies vary by Kroger division. Check your local policy.

## Development

```sh
python3 -m unittest discover -s tests -t .
```

Layout: `coupon_maxxing/` (the CLI and libraries), `.claude/skills/grocery-plan/SKILL.md` (the workflow
Claude follows), `bookmarklets/` (browser exports; `build.py` makes the `javascript:` URLs), `examples/`,
`docs/`, `tests/`. Personal data, tokens and keys live in `data/` and `.env`, which are git-ignored.

## Roadmap

- Pantry audit, so what's on hand shapes the list
- Recipe library: your own recipes plus source-linked web recipes
- Emailable images of the weekly plan
- Multi-store weeks: Walmart (Walmart I/O) and warehouse clubs (a known-price list), splitting the week into per-store orders

## License

[MIT](LICENSE)
