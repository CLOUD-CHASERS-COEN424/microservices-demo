import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import demo_pb2
import recommendation_server as storefront

SRC = Path(__file__).resolve().parents[1]
sys.path.append(str(SRC / "recommendationservice-v2"))
from canary import CanaryTrafficManager


class CanaryV1ParityTest(unittest.TestCase):
    def test_original_rpc_and_routed_v1_agree_on_both_catalogs(self):
        manager = CanaryTrafficManager()
        manager.set_traffic_split(0)
        cases = [
            ("productcatalogservice/products.json", "66VCHSJNUP", "OLJCESPC7Z"),
            ("productcatalogservice/products.json", "LS4PSXUNUM", "6E92ZMYYFZ"),
            ("recommendationservice-v2/products_extended.json", "KITCH001", "6E92ZMYYFZ"),
        ]
        for fixture, cart_sku, expected_first in cases:
            with self.subTest(fixture=fixture, cart_sku=cart_sku):
                products = json.loads((SRC / fixture).read_text())["products"]
                catalog = Mock()
                catalog.ListProducts.return_value = demo_pb2.ListProductsResponse(products=[
                    demo_pb2.Product(id=p["id"], categories=p["categories"]) for p in products
                ])
                request = demo_pb2.ListRecommendationsRequest(user_id="shopper", product_ids=[cart_sku])
                with patch.object(storefront, "product_catalog_stub", catalog, create=True):
                    original = storefront.RecommendationService().ListRecommendations(request, None)
                routed = manager.route_canary_request("shopper", [cart_sku], product_catalog_stub=catalog)

                self.assertEqual(original.product_ids[0], expected_first)
                self.assertEqual(len(original.product_ids), 5)
                self.assertEqual(list(original.product_ids), routed["product_ids"])
                self.assertEqual(routed["product_ids"], [p["id"] for p in routed["recommended_products"]])
                self.assertEqual(routed["served_by_version"], "v1-microservice")
                self.assertEqual(routed["tokens"], 0)
