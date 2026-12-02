import unittest
from datetime import date

from coupon_maxxing import coupons as cp
from coupon_maxxing import optimizer as opt
from coupon_maxxing.config import DEFAULT_CONFIG


def product(pid, brand, desc, size, regular, promo=0, curbside=True, sold_by="UNIT"):
    return {"productId": pid, "upc": pid, "brand": brand, "description": desc,
            "items": [{"itemId": pid, "size": size, "soldBy": sold_by,
                       "price": {"regular": regular, "promo": promo},
                       "fulfillment": {"curbside": curbside, "delivery": True},
                       "inventory": {"stockLevel": "HIGH"}}]}


def coupon(cid, brand, desc, source="manufacturer", kind="digital", **kw):
    c = {"id": cid, "kind": kind, "brand": brand, "description": desc, "details": "",
         "source": source, **cp.parse_terms(desc), "expires": None, "clipped": True,
         "upcs": [], "categories": []}
    c.update(kw)
    return c


class SizeTests(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(opt.parse_size("64 fl oz"), (64, "oz"))
        self.assertEqual(opt.parse_size("1 gal"), (128, "oz"))
        self.assertEqual(opt.parse_size("1/2 gal"), (64, "oz"))
        self.assertEqual(opt.parse_size("2 lb"), (32, "oz"))
        self.assertEqual(opt.parse_size("12 ct"), (12, "ct"))
        self.assertEqual(opt.parse_size("1 dozen"), (12, "ct"))
        self.assertEqual(opt.parse_size("12 pk / 12 fl oz"), (144, "oz"))
        self.assertEqual(opt.parse_size("5 ct / 18 oz"), (18, "oz"))          # links, total weight
        self.assertEqual(opt.parse_size("4 ct / 5.3 oz"), (21.2, "oz"))       # yogurt cups
        self.assertEqual(opt.parse_size("6 ct / 16.9 fl oz"), (101.4, "oz"))  # bottles
        self.assertIsNone(opt.parse_size("family size"))


class TermsTests(unittest.TestCase):
    def test_amount(self):
        t = cp.parse_terms("Save $1.00 on any ONE (1) Tide Liquid Detergent")
        self.assertEqual((t["type"], t["value"], t["min_qty"]), ("amount", 1.0, 1))

    def test_cents_and_qty(self):
        t = cp.parse_terms("Save 50¢ when you buy 2 Kraft Mac & Cheese")
        self.assertEqual((t["type"], t["value"], t["min_qty"]), ("amount", 0.5, 2))

    def test_percent(self):
        t = cp.parse_terms("25% off Private Selection Ice Cream")
        self.assertEqual((t["type"], t["value"]), ("percent", 25.0))

    def test_n_for(self):
        t = cp.parse_terms("2 for $5 Doritos")
        self.assertEqual((t["type"], t["value"], t["min_qty"]), ("fixed_price", 2.5, 2))

    def test_bogo(self):
        self.assertEqual(cp.parse_terms("Buy 1 Get 1 FREE Oreo")["type"], "bogo")

    def test_limit(self):
        self.assertEqual(cp.parse_terms("Save $2 on Tide. Limit 5")["limit"], 5)

    def test_size_numbers_not_qty(self):
        self.assertEqual(cp.parse_terms("Save $1 on 12 oz Folgers")["min_qty"], 1)


class MatchTests(unittest.TestCase):
    def test_brand_wide(self):
        c = coupon("1", "Kraft", "Save $1 on any Kraft product")
        self.assertGreaterEqual(cp.match(c, "Kraft", "Kraft Shredded Cheddar", "1")[0], 0.8)

    def test_brand_miss(self):
        c = coupon("1", "Tide", "Save $2 on Tide Liquid Detergent")
        self.assertEqual(cp.match(c, "Gain", "Gain Liquid Detergent", "1")[0], 0.0)

    def test_upc(self):
        c = coupon("1", "X", "Save $1", upcs=["1111"])
        self.assertEqual(cp.match(c, "X", "anything", "0001111")[0], 1.0)

    def test_keyword(self):
        c = coupon("1", "Tide", "Save $2 on Tide Liquid Detergent")
        hit = cp.match(c, "Tide", "Tide Original Liquid Laundry Detergent", "1")[0]
        miss = cp.match(c, "Tide", "Tide PODS Laundry Pacs", "1")[0]
        self.assertGreater(hit, miss)
        self.assertGreaterEqual(hit, 0.8)


class StackTests(unittest.TestCase):
    cfg = DEFAULT_CONFIG

    def test_one_digital_only(self):
        a = coupon("a", "Tide", "Save $1 on Tide", source="manufacturer")
        b = coupon("b", "Tide", "Save $2 on Tide", source="store")
        chosen, saved = opt.best_stack([a, b], 10.0, 1, self.cfg)
        self.assertEqual(saved, 2.0)
        self.assertEqual(len(chosen), 1)

    def test_digital_and_paper_never_combine(self):
        d = coupon("d", "Kroger", "Save $1 on Kroger milk", source="store")
        p = coupon("p", "Kroger", "Save $0.50 on Kroger milk", kind="paper", source="manufacturer")
        _, saved = opt.best_stack([d, p], 4.0, 1, self.cfg)
        self.assertEqual(saved, 1.0)

    def test_paper_store_plus_paper_mfr(self):
        s_ = coupon("s", "Kroger", "Save $1 on Kroger milk", kind="paper", source="store")
        m = coupon("m", "Kroger", "Save $0.50 on Kroger milk", kind="paper", source="manufacturer")
        _, saved = opt.best_stack([s_, m], 4.0, 1, self.cfg)
        self.assertEqual(saved, 1.5)

    def test_mfr_digital_blocks_paper_mfr(self):
        d = coupon("d", "Tide", "Save $2 on Tide", source="manufacturer")
        p = coupon("p", "Tide", "Save $1 on Tide", kind="paper", source="manufacturer")
        _, saved = opt.best_stack([d, p], 10.0, 1, self.cfg)
        self.assertEqual(saved, 2.0)

    def test_min_qty_and_cap(self):
        c = coupon("c", "Kraft", "Save $1 when you buy 2 Kraft")
        self.assertEqual(cp.discount(c, 1.5, 1), 0)
        self.assertEqual(cp.discount(c, 1.5, 2), 1.0)
        self.assertEqual(cp.discount(c, 1.5, 4), 1.0)                 # single use by default
        c5 = coupon("c5", "Kraft", "Save $1 when you buy 2 Kraft. Use up to 5 times")
        self.assertEqual(cp.discount(c5, 1.5, 4), 2.0)
        self.assertEqual(cp.discount(coupon("f", "X", "FREE X"), 3.0, 1), 3.0)


class OptimizeTests(unittest.TestCase):
    def test_coupon_flips_ranking_and_amount_qty(self):
        prods = [
            product("1", "Kroger", "Kroger 2% Milk", "1 gal", 3.49),
            product("2", "Fairlife", "Fairlife 2% Milk", "52 fl oz", 4.99, promo=3.99),
            product("3", "Horizon", "Horizon Organic 2% Milk", "1/2 gal", 4.79),
        ]
        pool = [coupon("h", "Horizon", "Save $2.00 on Horizon Organic Milk")]
        need = {"name": "milk", "query": "2% milk", "amount": "1 gal"}
        res = opt.optimize_need(need, prods, pool, {}, DEFAULT_CONFIG)
        self.assertEqual(res["best"]["product_id"], "1")
        horizon = next(o for o in res["options"] if o["product_id"] == "3")
        self.assertEqual(horizon["qty"], 2)          # two half-gallons
        self.assertEqual(horizon["coupon_savings"], 2.0)
        fairlife = next(o for o in res["options"] if o["product_id"] == "2")
        self.assertEqual(fairlife["qty"], 3)         # 52oz x3 to reach ~128oz (10% tolerance)
        self.assertEqual(res["best_name_brand"]["product_id"], "3")

    def test_bump_variant_for_stock_up(self):
        prods = [product("k", "Kraft", "Kraft Mac & Cheese", "7.25 oz", 1.25)]
        pool = [coupon("c", "Kraft", "Save $1.00 when you buy 4 Kraft Mac & Cheese")]
        res = opt.optimize_need({"name": "mac", "qty": 2}, prods, pool, {}, DEFAULT_CONFIG)
        self.assertEqual(res["best"]["qty"], 2)
        self.assertTrue(res["stock_up"])
        self.assertEqual(res["stock_up"][0]["qty"], 4)

    def test_unavailable_sorted_last(self):
        prods = [product("a", "A", "A beans", "15 oz", 0.5, curbside=False),
                 product("b", "B", "B beans", "15 oz", 0.9)]
        res = opt.optimize_need({"name": "beans"}, prods, [], {}, DEFAULT_CONFIG)
        self.assertEqual(res["best"]["product_id"], "b")

    def test_fuel_promo(self):
        manual = {"fuel_promos": [{"brand": "Coke", "match": "Coke", "multiplier": 4}]}
        prods = [product("c", "Coke", "Coke Soda", "12 pk / 12 fl oz", 10.0)]
        res = opt.optimize_need({"name": "soda"}, prods, [], manual, DEFAULT_CONFIG)
        self.assertEqual(res["best"]["fuel_points"], 40)


class NormalizeTests(unittest.TestCase):
    def test_structured_nested(self):
        raw = {"data": {"coupons": {"x": {"id": 9, "brandName": "Tide",
                                          "displayDescription": "Save $2.00 on Tide",
                                          "requirementQuantity": 1, "expirationDate": "2099-01-01",
                                          "addedToCard": True}}}}
        out = cp.normalize(raw)
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["value"], out[0]["source"], out[0]["clipped"]),
                         (2.0, "manufacturer", True))

    def test_text_paste(self):
        text = "Save $1.50\nCheerios\nGeneral Mills Cheerios Cereal\nExp 12/31/26\n\n" \
               "Save 25%\nSimple Truth\nSimple Truth Organic Snacks\nExp 12/14/26"
        out = cp.normalize(text)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["value"], 1.5)
        self.assertEqual(out[1]["source"], "store")

    def test_expired_filtered(self):
        c = coupon("e", "X", "Save $1", expires="2020-01-01")
        self.assertEqual(cp.active([c], today=date(2026, 12, 1)), [])



class BookmarkletPayloadTests(unittest.TestCase):
    def test_json_strategy_payload(self):
        payload = {"exported_at": "x", "strategy": "json",
                   "sources": [{"url": "u", "how": "page-resource", "coupons": 2}],
                   "responses": [{"data": {"coupons": [
                       {"id": "1", "brandName": "Tide", "shortDescription": "Save $2.00 on Tide"},
                       {"id": "2", "brandName": "Kroger", "shortDescription": "Save $1.00 on Kroger Eggs"},
                       {"id": "1", "brandName": "Tide", "shortDescription": "Save $2.00 on Tide"}]}}]}
        out = cp.dedupe(cp.normalize(payload))
        self.assertEqual([c["id"] for c in out], ["1", "2"])
        self.assertEqual(out[1]["source"], "store")

    def test_dom_strategy_payload(self):
        payload = {"strategy": "dom", "cards": [
            {"raw_text": "Save $3.00\nTyson\nTyson Chicken Breasts, 2.5 lb+\nExp 12/7/26\nClip"}]}
        out = cp.normalize(payload)
        self.assertEqual((len(out), out[0]["value"], out[0]["brand"]), (1, 3.0, "Tyson"))



class CardAndApiShapeTests(unittest.TestCase):
    def test_cards_with_label_boost_and_clip_state(self):
        payload = {"responses": [], "cards": [
            {"raw_text": "$2.00 OFF\nTide\nExp 12/14/26\nUnclip",
             "label": "Unclip Save $2.00 on Tide Liquid Laundry Detergent", "clipped": True},
            {"raw_text": "$5.00 OFF\nBoost\nKroger\nExp 12/14/26",
             "label": "Clip Save $5.00 on Kroger Steaks", "clipped": False, "boost": True},
            {"raw_text": "$1.00 OFF\nCheerios\nExp 12/14/26",
             "label": "Clip Save $1.00 on Cheerios", "clipped": False}]}
        out = cp.normalize(payload)
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]["description"], "Save $2.00 on Tide Liquid Laundry Detergent")
        self.assertEqual((out[0]["value"], out[0]["subject"], out[0]["expires"]),
                         (2.0, "Tide Liquid Laundry Detergent", "2026-12-14"))
        self.assertTrue(out[1]["boost"])
        usable = cp.active(out, today=date(2026, 12, 1))
        self.assertEqual([c["subject"] for c in usable], ["Tide Liquid Laundry Detergent"])
        self.assertEqual(len(cp.active(out, today=date(2026, 12, 1), include_boost=True)), 1)

    def test_null_brand_and_sale_end(self):
        p1 = product("b", None, "Fresh Plantain - Single", "1 ea", 0.75)
        p2 = product("m", "Simple Truth Organic", "Simple Truth Organic 2% Milk Half Gallon",
                     "1/2 gal", 4.39, promo=3.99)
        tomorrow = date.fromordinal(date.today().toordinal() + 1).isoformat()
        p2["items"][0]["price"]["expirationDate"] = {"value": tomorrow + "T04:59:59Z"}  # ends today ET
        res = opt.optimize_need({"name": "x", "prefer_brands": ["Kroger"]}, [p1, p2], [], {},
                                DEFAULT_CONFIG)
        self.assertEqual(len(res["options"]), 2)
        milk = next(o for o in res["options"] if o["product_id"] == "m")
        self.assertTrue(any("sale price ends" in f for f in milk["flags"]))


    def test_incomparable_size_ranked_after_amount_matches(self):
        plantain = product("p", None, "Fresh Plantain - Single", "1 ea", 0.75)
        banana = product("b", "Fresh Bananas", "Bunch of Bananas", "1 lb", 0.55, sold_by="WEIGHT")
        res = opt.optimize_need({"name": "bananas", "amount": "2 lb"}, [plantain, banana], [], {},
                                DEFAULT_CONFIG)
        self.assertEqual(res["best"]["product_id"], "b")
        self.assertEqual(res["best"]["qty"], 2)
        self.assertTrue(any("not comparable" in f for f in res["options"][1]["flags"]))



class RealLabelTests(unittest.TestCase):
    """Formats seen in a real Kroger export (2026-12-01)."""
    def card(self, label):
        return cp.from_text_block("Unclip", 0, f"Unclip for coupon: {label} coupon", True)

    def test_label_terms(self):
        cases = {
            "$1.59 Kroger Milk": ("fixed_price", 1.59, 1, "store", "Kroger Milk"),
            "Save $0.75 on Kikkoman": ("amount", 0.75, 1, "manufacturer", "Kikkoman"),
            "SAVE $1.00 on 2 General Mills Cereals": ("amount", 1.0, 2, "manufacturer",
                                                      "General Mills Cereals"),
            "Buy 1 Coca-Cola, BODYARMOR, Get 1 FREE": ("bogo", None, 2, "manufacturer",
                                                      "Coca-Cola, BODYARMOR"),
            "Buy 5, Save $5 on Philadelphia,  Kraft Mayo or  Miracle Whip, Velveeta PICKUP OR DELIVERY ONLY":
                ("amount", 5.0, 5, "manufacturer", "Philadelphia, Kraft Mayo or Miracle Whip, Velveeta"),
            "Save $.75 on Saucy Spoon® Baked Beans": ("amount", 0.75, 1, "manufacturer",
                                                     "Saucy Spoon Baked Beans"),
            "Save 20% on Dial Soap, got2b Color PICKUP OR DELIVERY ONLY": (
                "percent", 20.0, 1, "manufacturer", "Dial Soap, got2b Color"),
            "Get 4x POINTS": ("fuel", 4, 1, "manufacturer", "Get 4x POINTS"),
            "Save $2.00 on Private Selection Fresh Sliced Deli Meat or Cheese": (
                "amount", 2.0, 1, "store", "Private Selection Fresh Sliced Deli Meat or Cheese"),
        }
        for label, want in cases.items():
            c = self.card(label)
            self.assertEqual((c["type"], c["value"], c["min_qty"], c["source"], c["subject"]),
                             want, label)

    def test_label_matching(self):
        m = lambda label, brand, desc: cp.match(self.card(label), brand, desc, "1")[0]
        self.assertGreaterEqual(m("$1.59 Kroger Milk", "Kroger", "Kroger 2% Reduced Fat Milk Gallon"), 0.8)
        self.assertGreaterEqual(m("Save $0.75 on Kikkoman", "Kikkoman", "Kikkoman Soy Sauce"), 0.8)
        self.assertGreaterEqual(m("$3.49 Ben & Jerry's or Talenti", "Ben & Jerry's",
                                  "Ben & Jerry's Cherry Garcia Ice Cream"), 0.8)
        self.assertGreaterEqual(m("Save $3.00 on 2 Head & Shoulders Hair Care", "Head & Shoulders",
                                  "Head & Shoulders Classic Clean Shampoo"), 0.55)
        self.assertGreaterEqual(m("Save 30% on all , Snuggle and Soft Scrub", "Snuggle",
                                  "Snuggle Fabric Softener"), 0.8)
        # misses
        self.assertLess(m("Save 20% on Annie's Mac and Cheese", "Kraft", "Kraft Shredded Cheese"), 0.55)
        self.assertLess(m("$1.59 Kroger Milk", "Horizon", "Horizon Organic Milk"), 0.55)
        self.assertLess(m("Save $0.75 on Kikkoman", "La Choy", "La Choy Soy Sauce"), 0.55)
        # "or Wipes" inherits the Cottonelle brand, so Huggies wipes don't qualify
        self.assertLess(m("$5.99 Cottonelle Bath Tissue or Wipes", "Huggies", "Huggies Baby Wipes"), 0.55)
        self.assertGreaterEqual(m("$5.99 Cottonelle Bath Tissue or Wipes", "Cottonelle",
                                  "Cottonelle Flushable Wipes"), 0.8)
        # single generic word: applied but below 'likely' so Claude verifies
        blue = m("$5.99 Blueberries", None, "Fresh Blueberries")
        self.assertTrue(0.55 <= blue < 0.8)


    def test_brand_plus_product_word_required(self):
        m = lambda label, brand, desc: cp.match(self.card(label), brand, desc, "1")[0]
        for desc in ("Kroger Honey Nut Toasted Oats Cereal", "Kroger Brewed Soy Sauce",
                     "Big K Cola Soda Cans"):
            self.assertLess(m("$1.59 Kroger Milk", "Kroger", desc), 0.55, desc)
        thighs = m("$7.99 Kroger Chicken Breast", "Kroger", "Kroger Frozen Boneless Chicken Thighs")
        self.assertTrue(0.4 <= thighs < 0.55)          # listed as possible, not applied
        self.assertGreaterEqual(m("$3.99 Coca-Cola, Pepsi or 7UP", "Coca-Cola",
                                  "Coca-Cola Soda Cans"), 0.8)

    def test_stable_ids_and_force_block(self):
        out = cp.normalize({"cards": [
            {"raw_text": "Unclip", "label": "Unclip for coupon: $1.59 Kroger Milk coupon", "clipped": True},
            {"raw_text": "Unclip", "label": "Unclip for coupon: SAVE $1.00 on 2 General Mills Cereals coupon",
             "clipped": True}]})
        self.assertEqual([c["id"] for c in out], ["kroger-milk-1.59", "general-mills-cereals-1off-buy2"])
        prods = [product("x", "Kroger", "Kroger Chocolate Milk", "1/2 gal", 2.99)]
        need = {"name": "milk"}
        base = opt.optimize_need(need, prods, out, {}, DEFAULT_CONFIG)["best"]
        self.assertTrue(any("fixed-price" in f for f in base["flags"]))
        blocked = opt.optimize_need({**need, "no_coupons": ["kroger-milk-1.59"]}, prods, out, {},
                                    DEFAULT_CONFIG)["best"]
        self.assertEqual(blocked["coupon_savings"], 0)


    def test_full_card_text(self):
        c = cp.from_text_block(
            "Weekly Digital Deal\n$299\n$2.99 Kroger Meatballs\nExp. Dec. 01 - Today!\nShop All Items\nUnclip",
            0, "Unclip for coupon: $2.99 Kroger Meatballs coupon", True)
        self.assertEqual((c["badge"], c["source"], c["value"]), ("Weekly Digital Deal", "store", 2.99))
        self.assertEqual(c["expires"][5:], "12-01")
        g = cp.from_text_block("4X Gift Card Event\nGet 4x POINTS\nExp. Dec. 01 - Today!", 1,
                               "Unclip for coupon: Get 4x POINTS coupon", True)
        self.assertEqual((g["type"], g["subject"]), ("fuel", "gift cards"))
        self.assertEqual(cp._exp_from(["Exp. Jan. 05"], today=date(2026, 12, 1)), "2027-01-05")



class ShopDateTests(unittest.TestCase):
    def test_promo_end_is_eastern_date(self):
        self.assertEqual(opt.promo_end_date({"expirationDate": {"value": "2026-12-02T04:59:59.999Z"}}),
                         "2026-12-01")
        self.assertIsNone(opt.promo_end_date({"expirationDate": {"value": "9999-12-31T00:00:00Z"}}))

    def test_sale_over_by_shop_date_uses_regular(self):
        p = product("c", "Cheerios", "Honey Nut Cheerios", "27.2 oz", 7.99, promo=3.99)
        p["items"][0]["price"]["expirationDate"] = {"value": "2026-12-02T04:59:59Z"}
        cfg = {**DEFAULT_CONFIG, "_shop_date": "2026-12-04"}
        r = opt.optimize_need({"name": "c"}, [p], [], {}, cfg)["best"]
        self.assertEqual((r["unit_price"], r["promo"]), (7.99, None))
        self.assertTrue(any("priced at regular" in f for f in r["flags"]))
        r2 = opt.optimize_need({"name": "c"}, [p], [], {}, {**DEFAULT_CONFIG, "_shop_date": "2026-12-01"})["best"]
        self.assertEqual(r2["unit_price"], 3.99)


    def test_whole_order_fuel_day(self):
        fuel = cp.from_text_block("Points Event\nExp. Dec. 04", 0,
            "Unclip for coupon: FRI ONLY 4X Points on Purchases on 12/4 excluding Gift Cards coupon", True)
        self.assertEqual(opt.order_fuel_multiplier([fuel], "2026-12-04"), 4)
        self.assertEqual(opt.order_fuel_multiplier([fuel], "2026-12-03"), 1)
        p = product("m", "Kroger", "Kroger Milk", "1 gal", 3.0)
        cfg = {**DEFAULT_CONFIG, "_shop_date": "2026-12-04"}
        r = opt.optimize_need({"name": "m"}, [p], [fuel], {}, cfg)["best"]
        self.assertEqual((r["fuel_multiplier"], r["fuel_points"]), (4, 12))



class AltBrandCarryTests(unittest.TestCase):
    def test_trailing_generic_alt_inherits_brand(self):
        self.assertEqual(cp.subject_alts("Private Selection Fresh Sliced Deli Meat or Cheese"),
                         ["Private Selection Fresh Sliced Deli Meat", "Private Selection Cheese"])
        self.assertEqual(cp.subject_alts("Cottonelle Bath Tissue or Wipes"),
                         ["Cottonelle Bath Tissue", "Cottonelle Wipes"])
        self.assertEqual(cp.subject_alts("Coca-Cola, Pepsi or 7UP"), ["Coca-Cola", "Pepsi", "7UP"])
        c = cp.from_text_block("x", 0, "Unclip for coupon: Save $2.00 on Private Selection Fresh "
                               "Sliced Deli Meat or Cheese coupon", True)
        self.assertLess(cp.match(c, "Kroger", "Kroger Mexican Style Blend Shredded Cheese", "1")[0], 0.55)



class PaperStoreCouponTests(unittest.TestCase):
    def test_brand_alone_does_not_match(self):
        butter = coupon("b", "Kroger", "FREE Kroger Butter Sticks 4 ct, any variety", source="store",
                        kind="paper", type="free")
        self.assertLess(cp.match(butter, "Kroger", "Kroger 2% Reduced Fat Milk Gallon", "1")[0], 0.55)
        self.assertGreaterEqual(cp.match(butter, "Kroger", "Kroger Salted Butter Sticks", "1")[0], 0.8)

    def test_paper_store_does_not_stack_with_digital_store(self):
        dig = coupon("d", "Kroger", "$1.59 Kroger Milk", source="store")
        pap = coupon("p", "Kroger", "Save $0.45 on one Kroger milk gallon", source="store", kind="paper")
        _, saved = opt.best_stack([dig, pap], 3.89, 1, DEFAULT_CONFIG)
        self.assertEqual(saved, 2.30)       # digital deal only; one store coupon per item



class PhraseGuardTests(unittest.TestCase):
    def test_filler_heavy_alt_needs_phrase(self):
        c = cp.from_text_block("x", 0, "Unclip for coupon: Save $3.00 on One A Day coupon", True)
        self.assertLess(cp.match(c, "Mrs. Meyer's Clean Day", "Mrs. Meyer's Clean Day Hand Soap", "1")[0], 0.55)
        self.assertGreaterEqual(cp.match(c, "One A Day", "One A Day Men's Multivitamin", "1")[0], 0.8)



CUTLETS = ("$7.99 Kroger Chicken Cutlets When You Buy ONE (1) Kroger Boneless Chicken Breast Cutlets "
           "(2.5 lb), Offer Valid at Select Markets. Download and redeem the coupon from November 27-"
           "December 1 only. Use up to 5 times per transaction in unlimited transactions, while supplies "
           "last. Limit of one coupon per household. Digital Coupons and paper coupons may not be "
           "combined on the purchase of a single item.")
METHOD = ("When you buy ONE participating Method item on PICKUP OR DELIVERY ONLY. Use up to 5 times in a "
          "single transaction, while supplies last. Download the coupon once from November 27 - December 1 "
          "only. Redeem the offer once from November 27 - December 8 only. Offer valid when you select "
          "Pickup, Delivery or Express Delivery. Offer not valid on in-store orders.")


class CouponDetailsTests(unittest.TestCase):
    """Real coupon terms text pasted by the user (2026-12-01)."""
    def test_parse_cutlets(self):
        r = cp.parse_details(CUTLETS, today=date(2026, 12, 1))
        self.assertEqual((r["limit"], r["min_qty"], r["size_req"], r["qualifier"]),
                         (5, 1, "2.5 lb", "Kroger Boneless Chicken Breast Cutlets"))

    def test_parse_method(self):
        r = cp.parse_details(METHOD, today=date(2026, 12, 1))
        self.assertEqual((r["limit"], r["qualifier"], r["modalities"], r["redeem_by"]),
                         (5, "Method", ["PICKUP", "DELIVERY"], "2026-12-08"))

    def test_card_with_details_enforces_size_and_uses(self):
        c = cp.from_text_block("Weekly Digital Deal\n$7.99 Kroger Chicken Cutlets\nExp. Dec. 01", 0,
                               "Unclip for coupon: $7.99 Kroger Chicken Cutlets coupon", True, details=CUTLETS)
        self.assertEqual((c["limit"], c["size_req"]), (5, "2.5 lb"))
        big = product("a", "Kroger", "Kroger Frozen Thinly Sliced Boneless Chicken Breast Cutlets", "2.5 lb", 10.99)
        small = product("b", "Kroger", "Kroger Parmesan Breaded Chicken Breast Cutlets", "20 oz", 10.00)
        res = opt.optimize_need({"name": "cutlets", "qty": 5}, [big, small], [c], {}, DEFAULT_CONFIG)
        a = next(o for o in res["options"] if o["product_id"] == "a")
        b = next(o for o in res["options"] if o["product_id"] == "b")
        self.assertEqual(a["coupon_savings"], 15.0)     # (10.99-7.99) x 5 uses
        self.assertEqual(b["coupon_savings"], 0)        # wrong size

    def test_size_ranges_and_exclusions(self):
        self.assertTrue(opt.size_ok("46-92 oz", "64 fl oz"))
        self.assertFalse(opt.size_ok("46-92 oz", "32 fl oz"))
        r = cp.parse_details("When you buy ONE Simple Truth Organic frozen pizza (excludes single serve).")
        self.assertIn("single serve", r["exclude_words"])


if __name__ == "__main__":
    unittest.main()
