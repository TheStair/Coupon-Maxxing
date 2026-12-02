"""Walmart I/O affiliate API client (stdlib + the system `openssl` for RSA signing).

Auth: every request carries WM_CONSUMER.ID, WM_CONSUMER.INTIMESTAMP, WM_SEC.KEY_VERSION and
WM_SEC.AUTH_SIGNATURE = base64(RSA-SHA256(private_key, "<consumerId>\\n<timestamp>\\n<keyVersion>\\n")).
Environments (WALMART_ENV=sandbox|prod) each have their own consumer ID and key pair.
"""
import base64
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config

HOSTS = {
    "sandbox": "https://developer.api.stg.walmart.com",
    "prod": "https://developer.api.walmart.com",
}
PRODUCT = "/api-proxy/service/affil/product/v2"


class WalmartError(RuntimeError):
    pass


class Walmart:
    def __init__(self, env_name=None):
        env = config.load_env()
        self.env_name = (env_name or env.get("WALMART_ENV") or "sandbox").lower()
        pre = "WALMART_SANDBOX_" if self.env_name == "sandbox" else "WALMART_PROD_"
        self.consumer_id = env.get(pre + "CONSUMER_ID")
        self.key_version = env.get(pre + "KEY_VERSION") or "1"
        key = env.get(pre + "PRIVATE_KEY")
        self.key_path = (config.ROOT / key) if key else None
        self.publisher_id = env.get("WALMART_PUBLISHER_ID")   # affiliate (Impact) ID, if any
        self.host = env.get("WALMART_HOST") or HOSTS.get(self.env_name, HOSTS["sandbox"])
        if not self.consumer_id or not self.key_path or not self.key_path.exists():
            raise WalmartError(f"Walmart {self.env_name} not configured: set {pre}CONSUMER_ID and "
                               f"{pre}PRIVATE_KEY in .env")

    # ---------- auth ----------
    def _headers(self):
        ts = str(int(time.time() * 1000))
        to_sign = f"{self.consumer_id}\n{ts}\n{self.key_version}\n".encode()
        try:
            sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(self.key_path)],
                                 input=to_sign, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError) as e:
            raise WalmartError(f"signing failed (openssl): {e}") from None
        return {
            "WM_CONSUMER.ID": self.consumer_id,
            "WM_CONSUMER.INTIMESTAMP": ts,
            "WM_SEC.KEY_VERSION": self.key_version,
            "WM_SEC.AUTH_SIGNATURE": base64.b64encode(sig).decode(),
            "Accept": "application/json",
        }

    def get(self, path, params=None, raw=False):
        params = {k: v for k, v in (params or {}).items() if v is not None}
        if self.publisher_id and "publisherId" not in params:
            params["publisherId"] = self.publisher_id
        url = f"{self.host}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        req = urllib.request.Request(url, headers=self._headers())
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
                return (resp.status, body) if raw else json.loads(body or b"null")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:400]
            raise WalmartError(f"GET {path} -> HTTP {e.code}: {detail}") from None

    # ---------- endpoints ----------
    def search(self, query, num_items=25, start=None, category_id=None, sort=None, **extra):
        return self.get(f"{PRODUCT}/search", {"query": query, "numItems": num_items, "start": start,
                                              "categoryId": category_id, "sort": sort, **extra})

    def lookup(self, ids=None, upc=None, **extra):
        """ids: list of Walmart item IDs (max ~20) or upc: one UPC."""
        params = {"ids": ",".join(map(str, ids)) if ids else None, "upc": upc, **extra}
        return self.get(f"{PRODUCT}/items", params)

    def stores(self, zip_code=None, lat=None, lon=None, city=None):
        return self.get(f"{PRODUCT}/stores", {"zip": zip_code, "lat": lat, "lon": lon, "city": city})

    def taxonomy(self):
        return self.get(f"{PRODUCT}/taxonomy")

    def feed(self, name, category=None, **extra):
        """name: rollback | clearance | specialbuy | bestsellers | preorder"""
        path = {"rollback": "/feeds/rollback", "clearance": "/clearance", "specialbuy": "/specialbuy",
                "bestsellers": "/feeds/bestsellers", "preorder": "/feeds/preorder"}[name]
        return self.get(f"{PRODUCT}{path}", {"category": category, **extra})


def normalize_item(it):
    """Walmart item JSON -> the fields the optimizer cares about."""
    sale, msrp = it.get("salePrice"), it.get("msrp")
    seller = it.get("sellerInfo") or ("Walmart.com" if not it.get("marketplace") else "")
    deal_flags = [k for k in ("clearance", "flashDeal", "isDailyDeal", "limitedTimeDeal", "specialBuy",
                              "rollback") if it.get(k)]
    if msrp and sale and msrp > sale:
        deal_flags.append("below_msrp")
    return {
        "store": "walmart",
        "item_id": it.get("itemId"),
        "upc": it.get("upc"),
        "name": it.get("name"),
        "brand": it.get("brandName") or "",
        "size": it.get("size"),
        "price": sale,
        "regular": msrp if msrp and sale and msrp > sale else sale,
        "deal": deal_flags,
        "sold_by_walmart": seller.lower().startswith("walmart"),
        "seller": seller,
        "in_store": "STORE" in (it.get("offerType") or "").upper(),
        "in_stock": (it.get("stock") or "").lower() not in ("not available", "out of stock"),
        "max_qty": it.get("maxItemsInOrder"),
        "category": it.get("categoryPath"),
        "url": f"https://www.walmart.com/ip/{it.get('itemId')}" if it.get("itemId") else None,
    }


def cart_link(lines):
    """One link that adds every line to the viewer's walmart.com cart.
    lines: [(item_id, qty)] -> affil.walmart.com/cart/addToCart?items=ID|QTY,ID|QTY
    (multi-item/qty syntax still to be confirmed against production)."""
    items = ",".join(f"{int(i)}|{int(q)}" for i, q in lines if i and int(q) > 0)
    return "https://affil.walmart.com/cart/addToCart?items=" + urllib.parse.quote(items, safe=",|")
