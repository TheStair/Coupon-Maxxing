# Data files

Everything personal lives in `data/` (git-ignored). Examples of the hand-edited files are in `examples/`.

| File | Written by | Purpose |
|---|---|---|
| `.env` (repo root) | you | Kroger client ID/secret and redirect URI; Walmart consumer IDs and key paths |
| `config.json` | `./km stores --set`, `modality` | Store, modality, fuel settings, stacking switches |
| `tokens.json` | `./km auth` | Kroger OAuth tokens (mode 600) |
| `household.json` | `/grocery-plan` (and you) | Household profile: diet, dislikes, budget, staples, planning style. See `examples/household.example.json` |
| `coupons.json` | `./km coupons import` | Normalized usable coupons |
| `coupon_snapshots/` | `./km coupons import` | One snapshot per import, used by `./km coupons diff` |
| `coupon_overrides.json` | you or Claude | Confirmed per-coupon terms (`limit`, `size`, `qualifier`) |
| `manual_deals.json` | you or Claude | Paper coupons and fuel promos. See `examples/manual_deals.example.json` |
| `watchlist.json` | you or Claude | Items to always check for deals (needs format plus `target_price`) |
| `price_history.jsonl` | `./km watch` | Observed prices, for "lowest seen" |
| `history.json` | `./km history import` | Purchase line items from kroger.com |
| `cart_log.jsonl` | `./km cart add` | Carts added via the API (count as history) |
| `product_cache.json` | `./km history import` | UPC → description/brand/category lookups |
| `plans/<date>/` | `/grocery-plan` | `needs.json`, `results.json`, `deals.json`, `cart.json`, `meals.json`, `plan.md`, `planner.html` |
| `walmart/` | you | Walmart I/O key pairs |

## `needs.json`

```json
{"needs": [
  {"name": "milk", "query": "2% milk", "amount": "1 gal", "must_include": ["2%"], "exclude": ["lactose"]},
  {"name": "yogurt cups", "query": "greek yogurt cups", "qty": 6, "prefer_brands": ["Chobani"]},
  {"name": "pasta", "query": "spaghetti", "amount": "32 oz", "no_coupons": ["some-wrong-match-1off"]}
]}
```

Fields: `query` (3+ characters, up to 8 words), `amount` or `qty`, `must_include`, `exclude`,
`prefer_brands`, `avoid_brands`, `brands_only`, `store_brand_ok`, `coupons` (force), `no_coupons` (block).

## `cart.json`

```json
{"modality": "PICKUP", "items": [{"upc": "0001111041700", "quantity": 1, "description": "Kroger 2% Milk 1 gal"}]}
```

## `meals.json` (for `./km page`)

`days[]` holds `date`, `dinner`, `kind`, `recipe` (an ID), `prep`, and `lunch`. `recipes[]` holds
`id`, `title`, `site`, `url`, `from_cart[]`, `pantry[]`, and optional `also[]`. Also `paper_coupons[]`
and `watchlist[]`. Together with `cart_enriched.json` (cart lines plus kroger.com product links), it
renders `planner.html`.
