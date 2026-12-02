# Kroger setup

Coupon-Maxxing uses the free [Kroger public API](https://developer.kroger.com) for product search,
prices, store lookup, and adding to your cart. It works for Kroger-family stores (Kroger, Ralphs,
Fred Meyer, King Soopers, Smith's, Fry's, QFC, and others).

## 1. Create a developer app

1. Sign in at <https://developer.kroger.com> (a separate developer account from your shopping account).
2. **My Apps → Create App**, Production environment.
3. Give it access to **Products**, **Locations** and **Cart**. Identity/Profile is not needed.
4. Add this **Redirect URI** exactly: `http://localhost:8000/callback`
   (no trailing slash, `http` not `https`). Without it, sign-in stalls and the browser never comes back.
5. Copy the client ID and secret:

```sh
cp .env.example .env
# KROGER_CLIENT_ID=...
# KROGER_CLIENT_SECRET=...
# KROGER_REDIRECT_URI=http://localhost:8000/callback
```

## 2. Pick your store

```sh
./km stores <your zip>                       # lists nearby stores with their locationId
./km stores <your zip> --set <locationId>
./km modality PICKUP                         # or DELIVERY
```

## 3. Sign in (needed only to add to the cart)

```sh
./km auth
```

This opens Kroger's sign-in page and listens on `localhost:8000` for the redirect. Sign in with the
**same Kroger account you shop with**. Items added later show up in that account's cart.

- **Stuck or nothing printed?** Another `./km auth` may still be holding port 8000; stop it and retry.
- **Browser can't reach localhost?** Use the manual flow:
  ```sh
  ./km auth --manual                     # prints the sign-in link
  ./km auth --callback '<the localhost URL your browser ended on>'
  ```
- Tokens are saved to `data/tokens.json` (mode 600) and refresh automatically.

## Notes

- The cart API is **add-only**: it adds to existing quantities and can't read or remove items.
  Always dry-run first: `./km cart add cart.json --dry-run`.
- The kroger.com cart displays regular prices; sale prices and clipped coupons come off at checkout.
- Pickup orders are priced for the **pickup date**. If only next-day slots exist, price the plan
  with `--shop-date` set to that day.
