"""
Strangler Pattern Canary Facade & Metrics Engine (canary.py)

Routes traffic between:
  - v1: Original Google Online Boutique random sampling microservice
  - v2: NVIDIA Nemotron AI Agent + Cloud Firestore (`cloudchasersdb`)

Evaluates the 4 mandatory COEN 424 Canary Criteria in real time:
  1. Availability (Error Rate %)
  2. Latency (95th percentile p95 response time in ms)
  3. Correctness & Data Consistency (% valid catalog SKUs, excluding cart items, no duplicates)
  4. Cost per Request (USD, comparing v2 token + compute cost vs v1 compute cost and budget)

Supports progressive promotion steps (10% -> 25% -> 50% -> 100%) and automatic rollback
to 100% v1 (0% v2) whenever any threshold is violated.
"""

import math
import os
import random
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from agentV2 import (
    run_ai_agent_recommendations,
    run_v1_original_recommendations,
)

CANARY_STEPS = [10, 25, 50, 100]

V1_COMPUTE_COST_PER_REQ_USD = float(
    os.environ.get("V1_COMPUTE_COST_PER_REQ_USD", "0.0000012")
)
V2_COMPUTE_NOSQL_COST_PER_REQ_USD = float(
    os.environ.get("V2_COMPUTE_NOSQL_COST_PER_REQ_USD", "0.0000030")
)
MONTHLY_BUDGET_USD = float(os.environ.get("MONTHLY_BUDGET_USD", "50.00"))


class VersionStats:
    """Rolling metrics bucket for a single service version (v1 or v2)."""

    def __init__(self, max_samples: int = 500):
        self.total_requests: int = 0
        self.failed_requests: int = 0
        self.correct_requests: int = 0
        self.total_tokens: int = 0
        self.total_cost_usd: float = 0.0
        self.latencies_ms: deque = deque(maxlen=max_samples)

    def reset(self) -> None:
        self.total_requests = 0
        self.failed_requests = 0
        self.correct_requests = 0
        self.total_tokens = 0
        self.total_cost_usd = 0.0
        self.latencies_ms.clear()

    def record(
        self,
        latency_ms: float,
        success: bool,
        is_correct: bool,
        tokens: int,
        cost_usd: float,
    ) -> None:
        self.total_requests += 1
        if not success:
            self.failed_requests += 1
        if is_correct:
            self.correct_requests += 1
        self.total_tokens += tokens
        self.total_cost_usd = round(self.total_cost_usd + cost_usd, 8)
        self.latencies_ms.append(latency_ms)

    def p95_latency_ms(self) -> float:
        if not self.latencies_ms:
            return 0.0
        sorted_lat = sorted(self.latencies_ms)
        idx = min(len(sorted_lat) - 1, max(0, math.ceil(0.95 * len(sorted_lat)) - 1))
        return round(sorted_lat[idx], 2)

    def avg_latency_ms(self) -> float:
        if not self.latencies_ms:
            return 0.0
        return round(sum(self.latencies_ms) / len(self.latencies_ms), 2)

    def error_rate_pct(self) -> float:
        if self.total_requests == 0:
            return 0.0
        return round((self.failed_requests / self.total_requests) * 100.0, 2)

    def availability_pct(self) -> float:
        return round(100.0 - self.error_rate_pct(), 2)

    def correctness_pct(self) -> float:
        if self.total_requests == 0:
            return 100.0
        return round((self.correct_requests / self.total_requests) * 100.0, 2)

    def avg_cost_per_req_usd(self) -> float:
        if self.total_requests == 0:
            return 0.0
        return round(self.total_cost_usd / self.total_requests, 8)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_requests": self.total_requests,
            "failed_requests": self.failed_requests,
            "error_rate_pct": self.error_rate_pct(),
            "availability_pct": self.availability_pct(),
            "p95_latency_ms": self.p95_latency_ms(),
            "avg_latency_ms": self.avg_latency_ms(),
            "correct_requests": self.correct_requests,
            "correctness_pct": self.correctness_pct(),
            "total_tokens": self.total_tokens,
            "avg_cost_per_req_usd": self.avg_cost_per_req_usd(),
            "cumulative_cost_usd": self.total_cost_usd,
        }


class CanaryTrafficManager:
    """Manages canary traffic weights, metric evaluation, promotion steps, and automatic rollback."""

    def __init__(self):
        self._lock = threading.Lock()
        self.v2_weight_pct: int = int(os.environ.get("INITIAL_V2_WEIGHT_PCT", "10"))
        self.rollout_status: str = "CANARY_ACTIVE"
        self.last_decision: str = "PROMOTE"
        self.last_violations: List[str] = []
        self.history: List[Dict[str, Any]] = []

        self.thresholds: Dict[str, float] = {
            "max_error_rate_pct": float(
                os.environ.get("CANARY_MAX_ERROR_RATE_PCT", "5.0")
            ),
            "max_p95_latency_ms": float(
                os.environ.get("CANARY_MAX_P95_LATENCY_MS", "30000.0")
            ),
            "min_correctness_pct": float(
                os.environ.get("CANARY_MIN_CORRECTNESS_PCT", "95.0")
            ),
            "max_cost_per_req_usd": float(
                os.environ.get("CANARY_MAX_COST_PER_REQ_USD", "0.005000")
            ),
        }

        self.fault_error_rate: float = 0.0
        self.fault_extra_latency_ms: float = 0.0
        self.fault_corrupt_output: bool = False

        self.v1_stats = VersionStats()
        self.v2_stats = VersionStats()
        self._step_v1 = VersionStats()
        self._step_v2 = VersionStats()

    def _record_request(
        self, totals: VersionStats, step: Optional[VersionStats], *, latency_ms: float,
        success: bool, is_correct: bool, tokens: int, cost_usd: float,
    ) -> None:
        totals.record(latency_ms, success, is_correct, tokens, cost_usd)
        if step is not None:
            step.record(latency_ms, success, is_correct, tokens, cost_usd)

    def _reset_step_locked(self) -> None:
        self._step_v1 = VersionStats()
        self._step_v2 = VersionStats()

    def _check_consistency(
        self, result: Dict[str, Any], cart_ids: List[str], max_results: int
    ) -> bool:
        returned_ids = result["product_ids"]
        valid_catalog_ids = {p["id"] for p in result["recommended_products"]}
        cart_set = set(cart_ids or [])
        if not isinstance(returned_ids, list) or len(returned_ids) == 0:
            return False
        if len(returned_ids) > max_results:
            return False
        if len(returned_ids) != len(set(returned_ids)):
            return False
        for sku in returned_ids:
            if sku not in valid_catalog_ids or sku in cart_set:
                return False
        return True

    def execute_v1(
        self,
        user_id: str,
        product_ids: List[str],
        max_results: int = 5,
        product_catalog_stub=None,
        deadline_exceeded: Optional[Callable[[], bool]] = None,
        record_step: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            step = self._step_v1 if record_step else None
        start = time.time()
        try:
            res = run_v1_original_recommendations(
                user_id=user_id,
                product_ids=product_ids,
                max_results=max_results,
                product_catalog_stub=product_catalog_stub,
            )
            if deadline_exceeded and deadline_exceeded():
                raise TimeoutError("gRPC deadline exceeded during v1 execution")
            latency_ms = round((time.time() - start) * 1000.0, 2)
            res["latency_ms"] = latency_ms
            res["cost_usd"] = V1_COMPUTE_COST_PER_REQ_USD
            res["served_by_version"] = "v1-microservice"
            is_correct = self._check_consistency(
                res, product_ids, max_results
            )
            with self._lock:
                self._record_request(
                    self.v1_stats, step,
                    latency_ms=latency_ms,
                    success=True,
                    is_correct=is_correct,
                    tokens=0,
                    cost_usd=V1_COMPUTE_COST_PER_REQ_USD,
                )
            return res
        except Exception:
            latency_ms = round((time.time() - start) * 1000.0, 2)
            with self._lock:
                self._record_request(
                    self.v1_stats, step,
                    latency_ms=latency_ms,
                    success=False,
                    is_correct=False,
                    tokens=0,
                    cost_usd=V1_COMPUTE_COST_PER_REQ_USD,
                )
            raise

    def execute_v2(
        self,
        user_id: str,
        product_ids: List[str],
        max_results: int = 5,
        product_catalog_stub=None,
        deadline_exceeded: Optional[Callable[[], bool]] = None,
        record_step: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            step = self._step_v2 if record_step else None
        start = time.time()
        try:
            if self.fault_extra_latency_ms > 0:
                time.sleep(self.fault_extra_latency_ms / 1000.0)
            if self.fault_error_rate > 0 and random.random() < self.fault_error_rate:
                raise RuntimeError(
                    "Injected canary fault: simulated v2 AI Agent failure"
                )

            res = run_ai_agent_recommendations(
                user_id=user_id,
                product_ids=product_ids,
                max_results=max_results,
                product_catalog_stub=product_catalog_stub,
            )

            if self.fault_corrupt_output:
                res["product_ids"] = ["INVALID-SKU-999"]
                res["recommended_products"] = []
                res["reasoning"] = (
                    "Injected corrupt SKU fault to test correctness rollback."
                )

            latency_ms = round((time.time() - start) * 1000.0, 2)
            tokens = int(res.get("tokens", 0))
            cost_usd = round(
                res["cost_usd"] + V2_COMPUTE_NOSQL_COST_PER_REQ_USD,
                8,
            )
            res["latency_ms"] = latency_ms
            res["cost_usd"] = cost_usd
            res["served_by_version"] = "v2-ai-agent"
            timed_out = deadline_exceeded is not None and deadline_exceeded()

            is_correct = self._check_consistency(
                res, product_ids, max_results
            )
            with self._lock:
                self._record_request(
                    self.v2_stats, step,
                    latency_ms=latency_ms,
                    success=not timed_out,
                    is_correct=is_correct and not timed_out,
                    tokens=tokens,
                    cost_usd=cost_usd,
                )
                if step is self._step_v2:
                    self._evaluate_and_maybe_rollback_locked()
        except Exception:
            latency_ms = round((time.time() - start) * 1000.0, 2)
            with self._lock:
                self._record_request(
                    self.v2_stats, step,
                    latency_ms=latency_ms,
                    success=False,
                    is_correct=False,
                    tokens=0,
                    cost_usd=V2_COMPUTE_NOSQL_COST_PER_REQ_USD,
                )
                if step is self._step_v2:
                    self._evaluate_and_maybe_rollback_locked()
            raise
        if timed_out:
            raise TimeoutError("gRPC deadline exceeded during v2 execution")
        return res

    def route_canary_request(
        self,
        user_id: str,
        product_ids: List[str],
        max_results: int = 5,
        product_catalog_stub=None,
        deadline_exceeded: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            weight = self.v2_weight_pct

        choose_v2 = random.randint(1, 100) <= weight
        if choose_v2:
            try:
                return self.execute_v2(
                    user_id=user_id,
                    product_ids=product_ids,
                    max_results=max_results,
                    product_catalog_stub=product_catalog_stub,
                    deadline_exceeded=deadline_exceeded,
                )
            except Exception as v2_err:
                if deadline_exceeded and deadline_exceeded():
                    raise
                v1_res = self.execute_v1(
                    user_id=user_id,
                    product_ids=product_ids,
                    max_results=max_results,
                    product_catalog_stub=product_catalog_stub,
                    deadline_exceeded=deadline_exceeded,
                )
                v1_res["served_by_version"] = (
                    "v1-microservice (auto-fallback after v2 error)"
                )
                v1_res["reasoning"] = (
                    f"v2 failed ({v2_err}); Strangler facade routed request to v1 and evaluated rollback."
                )
                return v1_res

        return self.execute_v1(
            user_id=user_id,
            product_ids=product_ids,
            max_results=max_results,
            product_catalog_stub=product_catalog_stub,
            deadline_exceeded=deadline_exceeded,
        )

    def _evaluate_criteria_locked(self) -> List[str]:
        violations: List[str] = []
        if self._step_v2.total_requests == 0:
            return violations

        err_rate = self._step_v2.error_rate_pct()
        p95_lat = self._step_v2.p95_latency_ms()
        corr_pct = self._step_v2.correctness_pct()
        avg_cost = self._step_v2.avg_cost_per_req_usd()

        if err_rate > self.thresholds["max_error_rate_pct"]:
            violations.append(
                f"Availability violated: v2 error_rate={err_rate}% > {self.thresholds['max_error_rate_pct']}%"
            )
        if p95_lat > self.thresholds["max_p95_latency_ms"]:
            violations.append(
                f"Latency violated: v2 p95={p95_lat}ms > {self.thresholds['max_p95_latency_ms']}ms"
            )
        if corr_pct < self.thresholds["min_correctness_pct"]:
            violations.append(
                f"Correctness violated: v2 correctness={corr_pct}% < {self.thresholds['min_correctness_pct']}%"
            )
        if avg_cost > self.thresholds["max_cost_per_req_usd"]:
            violations.append(
                f"Cost violated: v2 avg_cost=${avg_cost:.6f} > ${self.thresholds['max_cost_per_req_usd']:.6f}"
            )
        return violations

    def _evaluate_and_maybe_rollback_locked(self) -> None:
        violations = self._evaluate_criteria_locked()
        self.last_violations = violations
        if violations and self.v2_weight_pct > 0:
            prev_weight = self.v2_weight_pct
            self.v2_weight_pct = 0
            self.rollout_status = "ROLLED_BACK_TO_V1"
            self.last_decision = "ROLLBACK_TO_V1"
            self.history.append(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "event": "AUTOMATIC_ROLLBACK",
                    "from_v2_weight_pct": prev_weight,
                    "to_v2_weight_pct": 0,
                    "violations": list(violations),
                }
            )
        elif not violations:
            self.last_decision = "PROMOTE"

    def promote_next_step(self) -> Dict[str, Any]:
        with self._lock:
            violations = self._evaluate_criteria_locked()
            self.last_violations = violations
            if violations:
                prev = self.v2_weight_pct
                self.v2_weight_pct = 0
                self.rollout_status = "ROLLED_BACK_TO_V1"
                self.last_decision = "ROLLBACK_TO_V1"
                self.history.append(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "event": "PROMOTION_BLOCKED_ROLLBACK",
                        "from_v2_weight_pct": prev,
                        "to_v2_weight_pct": 0,
                        "violations": list(violations),
                    }
                )
                return self.get_status_locked()

            prev = self.v2_weight_pct
            if 0 < prev < 100 and not (
                self._step_v1.total_requests and self._step_v2.total_requests
            ):
                return {**self.get_status_locked(), "promotion_blocked_reason": "Collect traffic for both versions at the current step before promoting."}
            if prev == 100:
                return self.get_status_locked()
            next_weight = 100
            for step in CANARY_STEPS:
                if step > self.v2_weight_pct:
                    next_weight = step
                    break
            self.v2_weight_pct = next_weight
            self._reset_step_locked()
            self.rollout_status = (
                "FULL_PROMOTION_V2" if next_weight == 100 else "CANARY_ACTIVE"
            )
            self.last_decision = "PROMOTE"
            self.history.append(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "event": "PROMOTED_STEP",
                    "from_v2_weight_pct": prev,
                    "to_v2_weight_pct": next_weight,
                    "violations": [],
                }
            )
            return self.get_status_locked()

    def set_traffic_split(
        self, v2_weight_pct: int, reset_metrics: bool = False
    ) -> Dict[str, Any]:
        with self._lock:
            prev = self.v2_weight_pct
            self.v2_weight_pct = max(0, min(100, int(v2_weight_pct)))
            if reset_metrics:
                self.v1_stats.reset()
                self.v2_stats.reset()
                self.fault_error_rate = 0.0
                self.fault_extra_latency_ms = 0.0
                self.fault_corrupt_output = False
            if reset_metrics or self.v2_weight_pct != prev:
                self._reset_step_locked()
            self.rollout_status = (
                "ROLLED_BACK_TO_V1"
                if self.v2_weight_pct == 0
                else (
                    "FULL_PROMOTION_V2"
                    if self.v2_weight_pct == 100
                    else "CANARY_ACTIVE"
                )
            )
            self.last_violations = self._evaluate_criteria_locked()
            self.last_decision = "ROLLBACK_TO_V1" if self.last_violations else "PROMOTE"
            self.history.append(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "event": "MANUAL_TRAFFIC_UPDATE",
                    "from_v2_weight_pct": prev,
                    "to_v2_weight_pct": self.v2_weight_pct,
                    "reset_metrics": reset_metrics,
                }
            )
            return self.get_status_locked()

    def configure_fault_and_thresholds(
        self,
        error_rate: Optional[float] = None,
        extra_latency_ms: Optional[float] = None,
        corrupt_output: Optional[bool] = None,
        max_error_rate_pct: Optional[float] = None,
        max_p95_latency_ms: Optional[float] = None,
        min_correctness_pct: Optional[float] = None,
        max_cost_per_req_usd: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if error_rate is not None:
                self.fault_error_rate = max(0.0, min(1.0, float(error_rate)))
            if extra_latency_ms is not None:
                self.fault_extra_latency_ms = max(0.0, float(extra_latency_ms))
            if corrupt_output is not None:
                self.fault_corrupt_output = bool(corrupt_output)
            if max_error_rate_pct is not None:
                self.thresholds["max_error_rate_pct"] = float(max_error_rate_pct)
            if max_p95_latency_ms is not None:
                self.thresholds["max_p95_latency_ms"] = float(max_p95_latency_ms)
            if min_correctness_pct is not None:
                self.thresholds["min_correctness_pct"] = float(min_correctness_pct)
            if max_cost_per_req_usd is not None:
                self.thresholds["max_cost_per_req_usd"] = float(max_cost_per_req_usd)

            self._evaluate_and_maybe_rollback_locked()
            return self.get_status_locked()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return self.get_status_locked()

    def get_status_locked(self) -> Dict[str, Any]:
        violations = self._evaluate_criteria_locked()
        self.last_violations = violations
        total_spend = round(
            self.v1_stats.total_cost_usd + self.v2_stats.total_cost_usd, 8
        )
        return {
            "rollout_status": self.rollout_status,
            "traffic_split": {
                "v1_microservice_weight_pct": 100 - self.v2_weight_pct,
                "v2_ai_agent_weight_pct": self.v2_weight_pct,
                "planned_steps_pct": CANARY_STEPS,
            },
            "canary_decision": "ROLLBACK_TO_V1" if violations else "PROMOTE",
            "active_violations": violations,
            "criteria_table": [
                {
                    "metric": "Availability (Error Rate)",
                    "how_measured": "failed_requests / total_requests * 100 (HTTP 5xx, gRPC non-OK, timeout)",
                    "threshold": f"<= {self.thresholds['max_error_rate_pct']}%",
                    "v2_current": f"{self._step_v2.error_rate_pct()}%",
                    "v1_current": f"{self._step_v1.error_rate_pct()}%",
                    "action_when_violated": "Route 100% traffic back to v1",
                },
                {
                    "metric": "Latency (p95)",
                    "how_measured": "95th percentile response time (ms)",
                    "threshold": f"<= {self.thresholds['max_p95_latency_ms']} ms",
                    "v2_current": f"{self._step_v2.p95_latency_ms()} ms",
                    "v1_current": f"{self._step_v1.p95_latency_ms()} ms",
                    "action_when_violated": "Route 100% traffic back to v1",
                },
                {
                    "metric": "Correctness & Data Consistency",
                    "how_measured": "% of responses with valid catalog SKUs, no cart items, and no duplicates",
                    "threshold": f">= {self.thresholds['min_correctness_pct']}%",
                    "v2_current": f"{self._step_v2.correctness_pct()}%",
                    "v1_current": f"{self._step_v1.correctness_pct()}%",
                    "action_when_violated": "Route 100% traffic back to v1",
                },
                {
                    "metric": "Cost per Request (USD)",
                    "how_measured": "Mean estimated NVIDIA token and compute/Firestore cost per request",
                    "threshold": f"<= ${self.thresholds['max_cost_per_req_usd']:.6f}",
                    "v2_current": f"${self._step_v2.avg_cost_per_req_usd():.6f}",
                    "v1_current": f"${self._step_v1.avg_cost_per_req_usd():.6f}",
                    "action_when_violated": "Route 100% traffic back to v1",
                },
            ],
            "v1_step_metrics": self._step_v1.to_dict(),
            "v2_step_metrics": self._step_v2.to_dict(),
            "v1_metrics": self.v1_stats.to_dict(),
            "v2_metrics": self.v2_stats.to_dict(),
            "cost_budget_summary": {
                "monthly_budget_usd": MONTHLY_BUDGET_USD,
                "total_spend_usd": total_spend,
                "budget_used_pct": round((total_spend / MONTHLY_BUDGET_USD) * 100.0, 5),
                "alert_thresholds_pct": [50, 80, 100],
            },
            "fault_injection": {
                "error_rate": self.fault_error_rate,
                "extra_latency_ms": self.fault_extra_latency_ms,
                "corrupt_output": self.fault_corrupt_output,
            },
            "recent_events": self.history[-10:],
        }


canary_manager = CanaryTrafficManager()
