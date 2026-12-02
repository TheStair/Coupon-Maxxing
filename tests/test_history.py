import unittest
from datetime import date

from coupon_maxxing import history as hist


def receipt(day, items):
    return {"receiptId": f"r-{day}", "transactionTime": f"{day}T18:22:00Z",
            "items": [{"baseUpc": u, "description": d, "quantity": q, "pricePaid": p}
                      for u, d, q, p in items]}


EXPORT = {"details": [[
    receipt("2026-11-03", [("1111041700", "Kroger 2% Milk Gallon", 1, 3.29),
                           ("4011", "Bananas", 2.1, 1.16), ("7777", "Cheerios", 1, 4.99)]),
    receipt("2026-11-10", [("1111041700", "Kroger 2% Milk Gallon", 1, 3.29),
                           ("4011", "Bananas", 1.9, 1.05)]),
    receipt("2026-11-17", [("1111041700", "Kroger 2% Milk Gallon", 2, 6.58),
                           ("7777", "Cheerios", 1, 4.99)]),
    receipt("2026-11-24", [("1111041700", "Kroger 2% Milk Gallon", 1, 3.29),
                           ("4011", "Bananas", 2.0, 1.10), ("9999", "Birthday Cake", 1, 19.99)]),
]], "page_json": []}


class HistoryTests(unittest.TestCase):
    def test_parse_receipts(self):
        items = hist.parse_export(EXPORT)
        self.assertEqual(len(items), 10)
        self.assertEqual(items[0]["upc"], "0000001111041700"[-13:])
        self.assertEqual({i["date"] for i in items},
                         {"2026-11-03", "2026-11-10", "2026-11-17", "2026-11-24"})

    def test_staples(self):
        items = hist.parse_export(EXPORT)
        res = hist.staples(items, as_of=date(2026, 12, 1))
        self.assertEqual(res["trips"], 4)
        top = res["items"][0]
        self.assertEqual((top["description"], top["trip_share"], top["cadence_days"]),
                         ("Kroger 2% Milk Gallon", 1.0, 7))
        self.assertTrue(top["due"])                       # last 11/24, every 7 days
        self.assertAlmostEqual(top["avg_unit_price"], 3.29)
        names = [r["description"] for r in res["items"]]
        self.assertIn("Cheerios", names)                  # every ~2 weeks
        self.assertNotIn("Birthday Cake", names)          # one-off, not a staple

    def test_merge_dedupes(self):
        items = hist.parse_export(EXPORT)
        self.assertEqual(len(hist.merge(items, items)), len(items))


if __name__ == "__main__":
    unittest.main()
