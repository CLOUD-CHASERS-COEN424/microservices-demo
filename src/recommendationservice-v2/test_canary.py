import unittest
from unittest.mock import patch

from canary import CanaryTrafficManager, V2_COMPUTE_NOSQL_COST_PER_REQ_USD


class CanaryTrafficManagerTest(unittest.TestCase):
    def setUp(self):
        self.manager = CanaryTrafficManager()
        self.manager.set_traffic_split(10, reset_metrics=True)
        self.manager.configure_fault_and_thresholds(
            max_error_rate_pct=5,
            max_p95_latency_ms=30000,
            min_correctness_pct=95,
            max_cost_per_req_usd=0.005,
        )
        self.recommendation = {
            "product_ids": ["test-sku"],
            "recommended_products": [{"id": "test-sku"}],
            "tokens": 100,
            "cost_usd": 0.0000022,
        }

    def test_promotion_waits_for_both_versions_at_each_step(self):
        with (
            patch("canary.run_v1_original_recommendations", side_effect=self.result),
            patch("canary.run_ai_agent_recommendations", side_effect=self.result),
        ):
            for next_weight in (25, 50, 100):
                self.assertIn("promotion_blocked_reason", self.manager.promote_next_step())
                self.manager.execute_v1("shopper", [])
                self.manager.execute_v2("shopper", [])
                status = self.manager.promote_next_step()
                self.assertEqual(status["traffic_split"]["v2_ai_agent_weight_pct"], next_weight)
                self.assertEqual(status["v2_step_metrics"]["total_requests"], 0)

        self.assertEqual(status["v2_metrics"]["total_requests"], 3)
        self.assertAlmostEqual(
            status["v2_metrics"]["cumulative_cost_usd"],
            3 * (self.recommendation["cost_usd"] + V2_COMPUTE_NOSQL_COST_PER_REQ_USD),
        )

    def test_prior_successes_do_not_hide_a_failed_new_step(self):
        with (
            patch("canary.run_v1_original_recommendations", side_effect=self.result),
            patch("canary.run_ai_agent_recommendations", side_effect=self.result),
        ):
            self.manager.execute_v1("shopper", [])
            for _ in range(100):
                self.manager.execute_v2("shopper", [])

            self.manager.promote_next_step()
            self.manager.configure_fault_and_thresholds(error_rate=1)
            with self.assertRaisesRegex(RuntimeError, "simulated v2 AI Agent failure"):
                self.manager.execute_v2("shopper", [])

        status = self.manager.get_status()
        self.assertEqual(status["traffic_split"]["v2_ai_agent_weight_pct"], 0)
        self.assertEqual(status["v2_step_metrics"]["error_rate_pct"], 100)
        self.assertLess(status["v2_metrics"]["error_rate_pct"], 1)

    def test_expired_deadline_counts_as_failed_request(self):
        with patch("canary.run_ai_agent_recommendations", side_effect=self.result):
            with self.assertRaises(TimeoutError):
                self.manager.execute_v2("shopper", [], deadline_exceeded=lambda: True)

        status = self.manager.get_status()
        self.assertEqual(status["v2_step_metrics"]["failed_requests"], 1)
        self.assertEqual(status["traffic_split"]["v2_ai_agent_weight_pct"], 0)

    def test_direct_diagnostics_do_not_satisfy_promotion_gate(self):
        with (
            patch("canary.run_v1_original_recommendations", side_effect=self.result),
            patch("canary.run_ai_agent_recommendations", side_effect=self.result),
        ):
            self.manager.execute_v1("shopper", [], record_step=False)
            self.manager.execute_v2("shopper", [], record_step=False)

        status = self.manager.promote_next_step()
        self.assertIn("promotion_blocked_reason", status)
        self.assertEqual(status["v2_step_metrics"]["total_requests"], 0)
        self.assertEqual(status["v2_metrics"]["total_requests"], 1)

    def test_invalid_sku_rolls_back_even_when_request_returns(self):
        self.manager.configure_fault_and_thresholds(corrupt_output=True)
        with patch("canary.run_ai_agent_recommendations", side_effect=self.result):
            result = self.manager.execute_v2("shopper", [])

        status = self.manager.get_status()
        self.assertEqual(result["product_ids"], ["INVALID-SKU-999"])
        self.assertEqual(status["v2_step_metrics"]["failed_requests"], 0)
        self.assertEqual(status["v2_step_metrics"]["correctness_pct"], 0)
        self.assertEqual(status["traffic_split"]["v2_ai_agent_weight_pct"], 0)

    def result(self, **kwargs):
        return self.recommendation.copy()


if __name__ == "__main__":
    unittest.main()
