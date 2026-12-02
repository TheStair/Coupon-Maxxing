import base64
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from coupon_maxxing import walmart as wm


class WalmartTests(unittest.TestCase):
    def test_signature_verifies_with_public_key(self):
        with tempfile.TemporaryDirectory() as d:
            key, pub = Path(d) / "k.pem", Path(d) / "p.pem"
            subprocess.run(["openssl", "genrsa", "-out", key, "2048"], check=True, capture_output=True)
            subprocess.run(["openssl", "rsa", "-in", key, "-pubout", "-out", pub],
                           check=True, capture_output=True)
            env = {"WALMART_ENV": "sandbox", "WALMART_SANDBOX_CONSUMER_ID": "abc-123",
                   "WALMART_SANDBOX_PRIVATE_KEY": str(key), "WALMART_SANDBOX_KEY_VERSION": "1"}
            with mock.patch.object(wm.config, "load_env", return_value=env), \
                    mock.patch.object(wm.config, "ROOT", Path("/")):
                h = wm.Walmart()._headers()
            msg = f"abc-123\n{h['WM_CONSUMER.INTIMESTAMP']}\n1\n".encode()
            sig = Path(d) / "sig"
            sig.write_bytes(base64.b64decode(h["WM_SEC.AUTH_SIGNATURE"]))
            r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", pub, "-signature", sig],
                               input=msg, capture_output=True)
            self.assertIn(b"Verified OK", r.stdout)

    def test_normalize_and_cart_link(self):
        it = {"itemId": 10450114, "name": "Great Value 2% Milk, 1 gal", "salePrice": 3.12, "msrp": 3.48,
              "sellerInfo": "Walmart.com", "offerType": "ONLINE_AND_STORE", "stock": "Available"}
        n = wm.normalize_item(it)
        self.assertEqual((n["price"], n["regular"], n["deal"], n["sold_by_walmart"], n["in_store"]),
                         (3.12, 3.48, ["below_msrp"], True, True))
        third_party = wm.normalize_item({**it, "marketplace": True, "sellerInfo": "Some 3P Seller"})
        self.assertFalse(third_party["sold_by_walmart"])
        self.assertEqual(wm.cart_link([(10450114, 2), ("555", 1)]),
                         "https://affil.walmart.com/cart/addToCart?items=10450114|2,555|1")


if __name__ == "__main__":
    unittest.main()
