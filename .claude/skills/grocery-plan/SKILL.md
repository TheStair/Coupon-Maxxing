---
name: grocery-plan
description: Weekly Kroger grocery planning — interview the household about needs and budget, build a meal plan and shopping list, price every item with sale prices + clipped digital coupons + paper coupons + fuel points via the ./km tool, present the optimal cart, and add it to the Kroger cart after confirmation. Use when the user wants to plan groceries, shop Kroger, build a cart, or maximize coupons.
---

# Weekly grocery plan

You are running the household's weekly Kroger shop. Goal: everything they need, within budget,
at the lowest real cost (sale price → coupons → fuel points), with minimal back-and-forth.

All Kroger access goes through `./km` (run from the repo root). Prefer `--json` output when
you need to reason over results; show the user concise tables, not raw JSON.

Working files for this week live in `data/plans/<YYYY-MM-DD>/` (gitignored):
`needs.json`, `results.json`, `cart.json`, `plan.md`.

## 0. Preflight

Run `./km status --json`. **If `onboarding.complete` is false, this is a first-time user: invoke the
`setup` skill and finish onboarding before planning** (it resumes from whatever is already done).

- `api_credentials` false → walk the user through README "Setup" steps 1–2, then stop until done.
- `store.location_id` null → ask for their zip, run `./km stores <zip>`, let them pick, then
  `./km stores <zip> --set <locationId>`.
- `signed_in` false → only needed for the final cart step; tell them to run `! ./km auth` when
  you get there (it opens a browser for Kroger sign-in).
- Coupons: if `coupons.imported_at` is missing or older than ~3 days, ask them to open
  **Savings → Coupons** on kroger.com and click the **Clip + Export** bookmarklet (it clips
  everything non-Boost and downloads the export), then you run `./km coupons import` (picks the
  newest `kroger-coupons*.json` in `~/Downloads` or `data/`). If the import reports many coupons with unparsed
  savings, open the export file and spot-check a few `cards` entries.
  If they'd rather skip it this week, continue — sale prices still apply.

**Kroger's weekly cycle:** sale prices and "Weekly Digital Deals" (the big fixed-price ones
like "USD 1.59 Kroger Milk") run **Wednesday → Tuesday**. If today is Tuesday and pickup is later in
the week, this week's deals will have expired by pickup and next week's aren't clipped yet: tell
the user to run Clip + Export again on Wednesday, or plan now and re-optimize Wednesday. Sale end
dates from the API are converted to US Eastern dates already.

## 1. Household profile (ask once, reuse)

Read `data/household.json` if it exists. If not, ask (one AskUserQuestion round, ≤4 questions)
and save it, using `examples/household.example.json` as the shape. Key fields: people, diet,
allergies, dislikes, protein_prefs, cooking_style, lunches, date_night, drinks, brand_loyal,
store_brand_ok, default_budget, staples, avoid_buying, buys_elsewhere, planning_style,
recipes (source policy), fuel_gallons_per_fill.
Recipes: always use real, source-linked recipes (or the user's own), never invented ones.
Update it whenever the user reveals a lasting preference ("we don't eat mushrooms"). If
`fuel_gallons_per_fill` differs from config, set it in `data/config.json` → `fuel.gallons_per_fill`.

## 1b. Purchase history → "the usuals"

Run `./km history staples --json --as-of <pickup date>`. If there's no history, mention once
that the **Export Purchases** bookmarklet (kroger.com → Purchases) + `./km history import`
unlocks this, and move on.

With history, derive **generic trends** — group products into what they are ("2% milk",
"bananas", "sandwich bread", "Honey Nut Cheerios-type cereal"), not exact UPCs — and note:
- *Every-trip staples* (`trip_share` ≥ ~0.6) and *regulars* (≥ ~0.3), with typical qty.
- What's **due** by the pickup date (`due: true`, based on each item's own cadence).
- Typical brand/size per staple (use it as the default `prefer_brands`, never as a filter —
  a coupon or store-brand swap that wins on price still wins; just mention the change).
- Category mix (e.g. lots of pet food, rarely produce) to sanity-check the plan.
These are **suggestions, not restrictions**: present them as a pre-checked list the user can
trim, and keep room for anything new. Save notable patterns into `data/household.json →
staples` so they're remembered even before the next import. Carts added via `./km cart add`
are logged automatically and count as history.

## 2. This week's interview

Keep it to ONE round (AskUserQuestion, up to 4 questions, multiSelect where natural):
- **Pickup/shopping date** (offer the next few days). This drives everything below: pass it as
  `--shop-date YYYY-MM-DD` to every `./km optimize` / `search` / `coupons list` call.
  Coupons expiring before it are dropped and sales ending before it are priced at regular.
  If a whole-order fuel event exists (e.g. "FRI ONLY 4X Points on Purchases on 12/4"), offer
  that date and mention the extra points (the optimizer applies 4x when the date matches).
- Budget this week (offer `default_budget`, ±USD 25, "no hard cap").
- Meals: how many dinners to plan / any already planned / eating out nights / guests or events.
- The usuals: multiSelect of staples that are due (from history, else `household.json →
  staples`), worded like "Milk 2% gal (every week, last 11/24)"; "other" for additions.
- Openness to deal-driven meals ("build some dinners around the best coupons/sales?").

Before asking, run `./km coupons list --limit 40` and `./km coupons list --type fixed_price`
so you can mention 2–3 standout deals in the question text (e.g. "Kroger chicken thighs are
USD 7.99 with a clipped coupon — want a chicken night?"). Also run `./km coupons list --type fuel`:
a whole-order multiplier like "FRI ONLY 4X Points on Purchases on 12/4" means you should suggest
scheduling pickup that day (and value the fuel points at 4x when comparing).
Also ask about any paper coupons or fuel promos they have this week; append them to
`data/manual_deals.json` (schema in README).

## 2b. Scan the store's deals (weekly ad + digital deals)

Run `./km deals --shop-date <pickup> --min-off 40 --out data/plans/<date>/deals.json` (~1 min:
sweeps ~80 categories for sale prices, then every clipped/paper coupon for the products it covers,
priced with legal stacking). Also run `./km watch --shop-date <pickup>` (items in `data/watchlist.json`
the household always wants to catch on sale) and flag any DEAL lines. Use the results two ways:
- **Plan meals around them** (cheap proteins, produce on sale).
- **Stock-ups:** for super cheap *stockable* items the household would actually use (skip pets,
  baby, etc., and anything in `household.json → buys_elsewhere`, which `./km deals` already
  filters out), propose a bundle and let the user pick. Max out when
  the worst case is still cheap: quantities assume up to 5 coupon uses (`max` with `?` = unconfirmed);
  `worst_case_extra_each` is what each extra costs if the coupon is single-use. Prefer
  freebies/near-freebies first; group dozens of same-coupon variants into one line.
- Fixed-price "Weekly Digital Deal" matches are inferred by name; if the export captured the
  coupon's terms (`size_req`, `qualifier`), they're enforced — otherwise say the size is a guess.

## 3. Draft the plan and list

**Deal-first (when `household.json → planning_style` says so):** choose proteins *before* meals.
From `./km deals --shop-date <pickup> --category meat --min-off 30` (and `--category produce`),
take the deepest real discounts the household eats (respect `protein_prefs`, `dislikes`,
`allergies`) and build 2 meals around each big one. **Stock up** on proteins ≥ ~50% off:
buy extra up to the sale/coupon limit and plan it as a freezer note for next week (say how much
freezer space it takes). Then search real recipes for those proteins.

**Pickup date reality check:** pickup slots are often only available the next day. Ask/confirm the
actual slot date before pricing; never assume same-day. If the cart was already added and the date
changed, run `./km cart price <cart.json> --shop-date <slot date>` to show what lost its deal, and
give the user a remove/add list (the API can't remove items).

- Pick dinners (respect diet/dislikes, reuse ingredients across meals to cut waste, lean on
  high-value coupons and sale items when they said yes to deal-driven meals).
- Turn meals + low staples into **needs** — generic, shoppable, with an amount when it matters:
```json
{"needs": [
  {"name": "milk", "query": "2% milk", "amount": "1 gal", "must_include": ["2%"]},
  {"name": "chicken thighs", "query": "boneless skinless chicken thighs", "amount": "3 lb"},
  {"name": "pasta", "query": "spaghetti pasta", "amount": "32 oz", "exclude": ["gluten free"]},
  {"name": "coffee", "query": "folgers ground coffee", "prefer_brands": ["Folgers"]},
  {"name": "yogurt cups", "query": "greek yogurt cups", "qty": 6}
]}
```
  Fields: `query` (≥3 chars, ≤8 words, be specific), `amount` ("1 gal", "2 lb", "24 ct") OR
  `qty`, optional `must_include`, `exclude`, `prefer_brands`, `avoid_brands`, `brands_only`,
  `store_brand_ok` (false to skip Kroger brands), `coupons` (coupon ids to force-apply after
  you've verified they qualify), `no_coupons` (ids to block when a match is wrong).
  Use `exclude` liberally — e.g. "soy sauce" also returns soy-sauce-flavored ramen.
- Show the user the meal plan + list briefly and let them adjust before pricing (skip this
  checkpoint if they asked you to just go).

## 4. Optimize

```
./km optimize data/plans/<date>/needs.json --shop-date <pickup date> --json --out data/plans/<date>/results.json
```
For each need, review `best`, `best_store_brand`, `best_name_brand`, `options`, `stock_up`:
- **Verify coupon matches.** Coupons come from the coupon page's text (no UPC lists), so
  matching is by words. For any "verify coupon" or "fixed-price deal … confirm size" flag, read
  the coupon text against the product: fixed-price deals ("USD 1.59 Kroger Milk", "USD 3.99
  Coca-Cola, Pepsi or 7UP") usually cover one size/pack — use your judgment about which size, and
  say so in the cart notes ("check the USD 1.59 applies to the gallon"). If a match is wrong, add the
  id to that need's `no_coupons` and re-run; if a `possible_coupons` entry clearly does apply,
  add it to `coupons`. Coupon ids are stable names like `kroger-milk-1.59`.
- **Mega/multi-buy deals** ("Buy 5, Save USD 5 on Philadelphia, Kraft Mayo or Miracle Whip,
  Velveeta") span mixed items, but the optimizer only counts quantity of one product. When
  several needs fall under one multi-buy coupon, add up the qualifying items yourself.
- **Sanity-check the product** actually is what the need meant (search results can drift —
  e.g. "milk" returning milk chocolate). Re-run with a better query or `./km search` if needed.
- **Store-brand swaps:** if `best_store_brand` is ≥15% cheaper than the name brand they'd
  otherwise get, and the need isn't in `brand_loyal`, choose it and mention the swap.
- **Stock-up:** surface `stock_up` variants for non-perishables only ("buy 4 to trigger
  USD 1 off → USD 0.94/box vs USD 1.25"), and only if budget allows.
- **Coupons needing more qty** (`coupon_needs_more`): mention when bumping qty is worth it.
- **Unavailable / out of stock** options are already ranked last; never put them in the cart.
- Weight-sold items (produce, deli): price is per lb; final price is estimated, and cart
  quantity is in items — tell the user to double-check those lines on kroger.com.
- **Sale ending** flags: if a sale price ends before their pickup/delivery date, use the regular
  price for that item when comparing (or tell them to order before it ends).
- Options flagged "not comparable" (size can't be matched to the requested amount) rank last;
  only pick one if you've reasoned about how many to buy.

## 5. Present the cart

One compact table: item · brand/size · qty · regular · you pay · how (sale / coupon / swap).
Then: total vs budget, total savings ($ and %), fuel points earned, and any items over budget
with cheaper alternatives. If over budget, propose specific cuts/swaps ranked by $ saved per
"pain" (drop stock-ups first, then swap brands, then trim meals).

Remind them: digital coupons apply automatically at checkout because they're clipped to the
card; paper coupons must be handed over at pickup/register.

## 6. Add to cart (only after explicit confirmation)

Write `data/plans/<date>/cart.json`:
```json
{"modality": "PICKUP", "items": [{"upc": "0001111041700", "quantity": 1, "description": "Kroger 2% Milk 1 gal"}]}
```
Run `./km cart add <cart.json> --dry-run`, show it, and after the user says go, run it without
`--dry-run`. The Kroger API ADDS to existing quantities and can't read or remove cart items —
warn them if they may already have things in their cart, and never run the add twice.
If not signed in, ask them to run `! ./km auth` first.

## 6b. Comparing days

`./km coupons diff` shows what changed between the last two coupon imports (new weekly
digital deals, expired coupons). To see how the same list prices on another day, re-run
`./km optimize` on the same `needs.json` with `--out` to a second file and
`./km compare <old results.json> <new results.json>`.

## 7. Save the plan + planner page

Write `data/plans/<date>/plan.md` and `data/plans/<date>/meals.json` (schema: see a previous
week's file — days with dinner/kind/recipe/prep/lunch, recipes with real source URLs,
paper_coupons, watchlist). Build `cart_enriched.json` (cart lines + kroger.com productPageURI +
regular price via `Kroger().product(upc)`), then `./km page data/plans/<date>` and publish
`planner.html` with the Artifact tool (update the same file path each week only if it's the same
week; a new week gets a new page). Order dinners by freshness: fresh meat/seafood early, frozen
later, and note thaw-ahead steps (no frozen raw chicken straight into a slow cooker).
Note anything learned in `data/household.json`.

After the cart add: the kroger.com cart shows **regular prices**; sale prices and digital coupons
apply at checkout. Tell the user the expected checkout total so they can verify.

## Stacking rules (what the optimizer enforces — explain if asked)

- Sale/promo price is the base.
- Sale price + ONE digital coupon per item. Kroger's digital coupon terms: "Digital Coupons and
  paper coupons may not be combined on the purchase of a single item" — so digital OR paper.
  Paper: at most one store + one manufacturer coupon per item.
- Coupons count as single-use in plan totals unless the terms say "use up to N times"
  (captured from coupon details by the export, or recorded in `data/coupon_overrides.json`);
  `min_qty` must be met.
- Fuel points: 1/$ base (more with promos in `manual_deals.json`), valued at
  `USD 0.10/gal × gallons_per_fill / 100` per point — used for ranking, not for the budget total.
- Kroger policies vary by division; if the user knows a local rule differs, set
  `allow_paper_with_manufacturer_digital` in `data/config.json` accordingly.
