# How pricing works

## For each need

A need looks like `{"name": "milk", "query": "2% milk", "amount": "1 gal"}`. The optimizer:

1. **Searches** your store (Kroger Products API, up to 50 results) and drops products that fail the
   need's `must_include`, `exclude`, `avoid_brands`, `brands_only`, or `store_brand_ok`.
2. **Works out quantity.** With an `amount`, it buys enough of each product to cover it within 10%
   (two ½-gal jugs for "1 gal"). Weight-sold items are priced per lb. Products whose size can't be
   compared to the amount rank last and are flagged.
3. **Takes the sale price** if it's below regular, unless the sale ends before your `--shop-date`.
   Sale end times are stamped in UTC and converted to US Eastern dates.
4. **Finds matching coupons** (see below) and picks the **best legal stack**.
5. **Values fuel points**: 1 point per $1 (more with promos or a whole-order fuel day), at
   `$0.10/gal × gallons_per_fill / 100` per point. Fuel value affects ranking, never the budget total.
6. **Ranks** by total cost for the amount, by per-unit price when sizes are comparable, or by item cost.
   It also reports the best store brand, the best name brand, and "buy N to trigger the coupon" stock-ups.

## Stacking rules

From Kroger's digital coupon terms ("Digital Coupons and paper coupons may not be combined on the
purchase of a single item") and its coupon policy:

- Sale price, plus **one digital coupon** or **paper coupons**, never both on one item.
- Paper: at most **one store** and **one manufacturer** coupon per item.
- `min_qty` must be met. "Save $1 when you buy 2" redeems once per 2 units.
- Coupons count as **single use** unless their terms say "use up to N times". Stock-up suggestions
  assume up to 5 uses (`stockup_assumed_coupon_uses`) and show the worst case if it's really 1.
- A coupon's captured terms are enforced: required size (`2.5 lb`, or a range like `46-92 oz`),
  exclusions, and pickup/delivery-only.
- Policies vary by Kroger division. `allow_digital_with_paper` in `data/config.json` relaxes the
  digital-or-paper rule if yours allows it.

## Coupon matching

Coupons come from page text, not UPC lists, so matching is by words:

- **UPC lists** (when present) match exactly.
- **Label coupons** ("$3.99 Coca-Cola, Pepsi or 7UP") split into alternatives on `,` / `or` / `/`
  ("Ben & Jerry's" stays whole). A trailing generic word inherits the brand ("Cottonelle Bath Tissue or
  Wipes" means Cottonelle wipes). Every word of an alternative must appear in the product. A brand
  match plus a partial product match only lists the coupon as "possible".
- Filler-heavy names ("One A Day" becomes {day}) need the exact phrase in the product.
- Scores: ≥ 0.8 applied; 0.55–0.8 applied but flagged "verify"; 0.4–0.55 listed as possible.
  `./km deals` only uses ≥ 0.8.
- Fixed-price deals ("$1.59 Kroger Milk") always carry a "confirm size" flag unless their terms were
  captured.
- In a needs file, `"coupons": [id]` forces a coupon you've verified and `"no_coupons": [id]` blocks a
  wrong match.

## Deal scan (`./km deals`)

1. A **category sweep**: about 80 terms (proteins, pantry, frozen, drinks, household). Each item on sale
   is the weekly ad as the API sees it.
2. A **coupon sweep**: each coupon's subject is searched to find what it covers.

Everything is priced with the rules above and ranked by % off. Each deal is marked `stockable`,
`freezer`, or `perishable` from Kroger's categories, with the max quantity at the deal price.
`buys_elsewhere` in `household.json` filters items you buy at another store.

## Pickup dates

Kroger prices a pickup order for its pickup date, and deals run Wednesday to Tuesday. Use
`--shop-date` with the real slot date. `./km cart price cart.json --shop-date D` shows which lines
lose their deal if the date moves.
