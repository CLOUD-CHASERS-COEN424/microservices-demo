import unittest

from ranking import rank_products


class CrossSellRankingTest(unittest.TestCase):
    def test_complement_precedes_category_match_and_unrelated_product(self):
        catalog = {"66VCHSJNUP": ["tops"], "OLJCESPC7Z": ["accessories"],
                   "A": ["tops"], "B": ["kitchen"]}
        self.assertEqual(rank_products(catalog, ["66VCHSJNUP"]), ["OLJCESPC7Z", "A", "B"])

    def test_missing_complement_falls_back_to_number_of_matching_cart_items(self):
        catalog = {"66VCHSJNUP": ["tops"], "cart-shoes": ["footwear"],
                   "A": ["tops"], "B": ["footwear"], "C": ["tops", "footwear"]}
        cart = ["cart-shoes", "cart-shoes", "66VCHSJNUP", "unknown"]
        self.assertEqual(rank_products(catalog, cart), ["C", "A", "B"])

    def test_cold_start_uses_stable_sku_order_and_respects_limit(self):
        catalog = {"C": [], "B": [], "A": []}
        for cart in ([], ["unknown"]):
            with self.subTest(cart=cart):
                self.assertEqual(rank_products(catalog, cart, limit=2), ["A", "B"])

    def test_excludes_complements_already_in_the_cart(self):
        catalog = {"66VCHSJNUP": ["tops"], "OLJCESPC7Z": ["accessories"]}
        self.assertEqual(rank_products(catalog, list(catalog)), [])
