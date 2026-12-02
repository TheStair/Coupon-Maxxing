# Walmart I/O setup (experimental)

Walmart support uses the **Walmart I/O affiliate product API** (`/api-proxy/service/affil/product/v2/…`):
search, product lookup by item ID or UPC, store locator, taxonomy, and deal feeds. It's used for price
comparison; ordering is a one-click cart link (see below).

> The Walmart **Marketplace** API (developer.walmart.com/us-marketplace) is for sellers managing their
> own listings. It can't search the catalog as a shopper or touch a shopper's cart.

## 1. Create keys

Walmart I/O authenticates each request with an RSA signature. You upload a **public key** per
environment (sandbox and production) and keep the **private key** locally. **Use a separate key pair
for each environment.**

```sh
mkdir -p data/walmart && cd data/walmart
# sandbox
openssl genrsa -out WM_IO_sandbox_private_key.pem 2048
openssl rsa -in WM_IO_sandbox_private_key.pem -pubout -out WM_IO_sandbox_public_key.pem
# production
openssl genrsa -out WM_IO_prod_private_key.pem 2048
openssl rsa -in WM_IO_prod_private_key.pem -pubout -out WM_IO_prod_public_key.pem
chmod 600 WM_IO_*_private_key.pem
```

With OpenSSL 3+, `genrsa` already writes PKCS#8 (`-----BEGIN PRIVATE KEY-----`), the format
Walmart's own instructions produce with their extra `openssl pkcs8 -topk8 … -nocrypt` step. With
LibreSSL or older OpenSSL (`-----BEGIN RSA PRIVATE KEY-----`), convert it:

```sh
openssl pkcs8 -topk8 -inform PEM -in WM_IO_prod_private_key.pem -outform PEM -nocrypt -out tmp.pem && mv tmp.pem WM_IO_prod_private_key.pem
```

## 2. Upload the public key

Walmart's instructions say: **paste only the key body, without the `-----BEGIN PUBLIC KEY-----` /
`-----END PUBLIC KEY-----` lines.** To copy it on macOS:

```sh
grep -v "PUBLIC KEY" data/walmart/WM_IO_prod_public_key.pem | tr -d '\n' | pbcopy
```

After upload, the portal shows a **consumer ID** and **key version** for that environment.

## 3. Configure `.env`

```sh
WALMART_ENV=sandbox                 # or prod
WALMART_SANDBOX_CONSUMER_ID=...
WALMART_SANDBOX_KEY_VERSION=1
WALMART_SANDBOX_PRIVATE_KEY=data/walmart/WM_IO_sandbox_private_key.pem
WALMART_PROD_CONSUMER_ID=...
WALMART_PROD_KEY_VERSION=1
WALMART_PROD_PRIVATE_KEY=data/walmart/WM_IO_prod_private_key.pem
# WALMART_PUBLISHER_ID=...          # optional affiliate (Impact) ID
```

Check it:

```sh
./km walmart stores <zip>           # works in sandbox with real store data
./km walmart search "milk"
```

## How signing works

Each request sends these headers:

| Header | Value |
|---|---|
| `WM_CONSUMER.ID` | consumer ID |
| `WM_CONSUMER.INTIMESTAMP` | Unix time in milliseconds |
| `WM_SEC.KEY_VERSION` | key version |
| `WM_SEC.AUTH_SIGNATURE` | base64 RSA-SHA256 signature of `"<consumerId>\n<timestamp>\n<keyVersion>\n"` |

Signing is done with the system `openssl` (`openssl dgst -sha256 -sign`), so there are no Python
dependencies. `tests/test_walmart.py` verifies the signature against the public key.

## Sandbox vs production

| | Sandbox (`developer.api.stg.walmart.com`) | Production (`developer.api.walmart.com`) |
|---|---|---|
| Store locator, taxonomy | Real data | Real data |
| Search | Returns counts but **no items** | Real items |
| Lookup, trending | Mock items | Real items |
| Rollback / clearance / special-buy feeds | Not available ("No endpoint") | Expected |

Sandbox is enough to test signing and response shapes, not prices.

## Known issues

- **Production key upload returns `HTTP 412` with an empty message.** Others have reported this for
  years. In our case the key was valid (sandbox accepted the same format) and the account's
  **subscription was pending**. Check your subscription and application status, try pasting the key
  body as a single line, and contact Walmart I/O support with the timestamp from the response.
- **Prices are walmart.com prices.** `zipCode`/`storeId` parameters are accepted by lookup but returned
  no store-specific fields in sandbox. Whether production prices match your store's pickup prices is
  unconfirmed.
- **Third-party sellers:** results include marketplace sellers. Groceries are filtered to items sold
  by Walmart.com unless you pass `--all-sellers`.

## Ordering: cart links (experimental)

Item responses include an affiliate add-to-cart URL wrapping
`https://affil.walmart.com/cart/addToCart?items=<itemId>`.
`./km walmart cartlink ID:QTY ID:QTY …` builds one link for several items (`items=ID|QTY,ID|QTY`).
The multi-item and quantity syntax is **not yet confirmed**. Test it with two items while signed in
to walmart.com. The `checkout-api/v2/api/order/prepare` endpoint may offer full ordering but needs
production access.
