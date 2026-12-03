from pathlib import Path
from typing import Any, Dict, List, Optional

from agentV2 import check_nosql_health, nosql_store
from canary import canary_manager
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from pydantic import BaseModel, Field

app = FastAPI(
    title="RecEngine-AI: Online Boutique Recommendation Service (v1, v2 & Canary Facade)",
    description=(
        "Option B - COEN 424 / COEN 6313. Exposes:\n"
        "- `/api/v1/recommendations`: Original Google Online Boutique v1 random microservice\n"
        "- `/api/v2/recommendations`: NVIDIA Nemotron AI Agent + Cloud Firestore (`cloudchasersdb`)\n"
        "- `/api/recommendations`: Strangler Pattern Canary Router (splits traffic 10% -> 25% -> 50% -> 100% and auto-rolls back to v1 on metric violation)"
    ),
    version="2.0.0",
    servers=[
        {
            "url": "/",
            "description": "Current Server (Cloud Run or Local)",
        },
        {
            "url": "http://localhost:8081",
            "description": "Local RecommendationService Server",
        },
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RecommendationRequest(BaseModel):
    user_id: str = Field(
        ...,
        example="user-kitchen-pro",
        description="Unique shopper ID for Firestore session lookup",
    )
    product_ids: List[str] = Field(
        ...,
        example=["6E92ZMYYFZ"],
        description="List of SKU IDs currently in the user's cart",
    )
    max_results: int = Field(default=5, ge=1, le=10)


class ProductSummary(BaseModel):
    id: str
    name: str
    categories: List[str]
    price_usd: float


class RecommendationResponse(BaseModel):
    user_id: str
    recommended_product_ids: List[str]
    recommended_products: List[ProductSummary] = Field(
        default_factory=list,
        description="Full details of each recommended product from products_extended.json",
    )
    served_by_version: str = Field(
        example="v2-ai-agent",
        description="Indicates whether 'v1-microservice' or 'v2-ai-agent' served this request",
    )
    reasoning_summary: str = Field(
        example="Selected complementary coffee and kitchen items based on shopper profile and Mug in cart."
    )
    tokens_used: int = Field(example=420)
    estimated_cost_usd: float = Field(example=0.000066)
    latency_ms: float = Field(example=412.5)


class TrafficSplitRequest(BaseModel):
    v2_weight_pct: int = Field(
        default=10,
        ge=0,
        le=100,
        example=25,
        description="Percentage of traffic routed to v2 AI Agent (e.g. 10, 25, 50, 100, or 0 for full v1 rollback)",
    )
    reset_metrics: bool = Field(
        default=False,
        description="If true, resets rolling v1/v2 metrics and clears any injected faults",
    )


class FaultAndThresholdsRequest(BaseModel):
    error_rate: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        example=0.5,
        description="Probability (0.0-1.0) of simulated v2 failure to trigger Availability rollback",
    )
    extra_latency_ms: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=60000.0,
        example=0.0,
        description="Artificial latency (ms) added to v2 to trigger p95 Latency rollback",
    )
    corrupt_output: Optional[bool] = Field(
        default=None,
        example=False,
        description="If true, forces v2 to return an invalid SKU ('INVALID-SKU-999') to trigger Correctness rollback",
    )
    max_error_rate_pct: Optional[float] = Field(default=None, example=5.0)
    max_p95_latency_ms: Optional[float] = Field(default=None, example=30000.0)
    min_correctness_pct: Optional[float] = Field(default=None, example=95.0)
    max_cost_per_req_usd: Optional[float] = Field(default=None, example=0.005000)


@app.get("/", include_in_schema=False)
def root_redirect():
    """Redirects the base URL directly to the interactive Swagger UI (/docs)."""
    return RedirectResponse(url="/docs")


def _build_response(user_id: str, result: Dict[str, Any]) -> RecommendationResponse:
    return RecommendationResponse(
        user_id=user_id,
        recommended_product_ids=result["product_ids"],
        recommended_products=result.get("recommended_products", []),
        served_by_version=result.get("served_by_version", "v2-ai-agent"),
        reasoning_summary=result["reasoning"],
        tokens_used=result["tokens"],
        estimated_cost_usd=result["cost_usd"],
        latency_ms=result["latency_ms"],
    )


@app.post(
    "/api/recommendations",
    response_model=RecommendationResponse,
    tags=["1. Strangler Canary Facade (Auto Traffic Routing)"],
)
def generate_recommendations_canary(req: RecommendationRequest):
    """
    Strangler Facade Endpoint: Routes each request to `v1` (Original Google random service)
    or `v2` (NVIDIA Nemotron AI Agent) based on the active canary traffic weight (10% -> 25% -> 50% -> 100%).
    Automatically rolls traffic back to 100% `v1` if `v2` violates Availability, Latency, Correctness, or Cost thresholds.
    """
    try:
        result = canary_manager.route_canary_request(
            user_id=req.user_id,
            product_ids=req.product_ids,
            max_results=req.max_results,
        )
        return _build_response(req.user_id, result)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Canary Recommendation failed: {exc}"
        )


@app.post(
    "/api/v1/recommendations",
    response_model=RecommendationResponse,
    tags=["2. Direct Version Endpoints (v1 vs v2)"],
)
def generate_recommendations_v1_original(req: RecommendationRequest):
    """
    Original Google Online Boutique `v1` Microservice:
    Selects `max_results` uniform random products from the catalog (excluding cart SKUs) with 0 LLM tokens.
    """
    try:
        result = canary_manager.execute_v1(
            user_id=req.user_id,
            product_ids=req.product_ids,
            max_results=req.max_results,
            record_step=False,
        )
        return _build_response(req.user_id, result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"v1 Microservice failed: {exc}")


@app.post(
    "/api/v2/recommendations",
    response_model=RecommendationResponse,
    tags=["2. Direct Version Endpoints (v1 vs v2)"],
)
def generate_recommendations_v2_ai_agent(req: RecommendationRequest):
    """
    AI Agent `v2` (NVIDIA Nemotron + Cloud Firestore `cloudchasersdb`):
    Uses tool-calling over Firestore user profiles and ProductCatalogService to recommend related items.
    """
    try:
        result = canary_manager.execute_v2(
            user_id=req.user_id,
            product_ids=req.product_ids,
            max_results=req.max_results,
            record_step=False,
        )
        return _build_response(req.user_id, result)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"v2 AI Agent execution failed: {exc}"
        )


@app.get(
    "/api/canary/status",
    tags=["3. Canary Control & Metrics Dashboard"],
)
def get_canary_status_and_metrics() -> Dict[str, Any]:
    """
    Returns the current Canary traffic split (v1 % vs v2 %), the 4-column Canary Criteria Table,
    real-time v1 vs v2 metrics (Availability, p95 Latency, Correctness %, Cost per Request),
    and promotion/rollback event history.
    """
    return canary_manager.get_status()


@app.get("/dashboard", include_in_schema=False)
def canary_dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"), media_type="text/html")


class CanaryMetricsCollector:
    def collect(self):
        status = canary_manager.get_status()
        versions = ("v1", "v2")
        for key in status["v1_metrics"]:
            metric = GaugeMetricFamily(f"recommendation_canary_{key}", key.replace("_", " "), labels=["version"])
            for version in versions:
                metric.add_metric([version], status[f"{version}_metrics"][key])
            yield metric
        weight = GaugeMetricFamily("recommendation_canary_traffic_weight_pct", "Configured traffic share", labels=["version"])
        v2_weight = status["traffic_split"]["v2_ai_agent_weight_pct"]
        weight.add_metric(["v1"], 100 - v2_weight)
        weight.add_metric(["v2"], v2_weight)
        yield weight


metrics_registry = CollectorRegistry()
metrics_registry.register(CanaryMetricsCollector())


@app.get("/metrics", tags=["3. Canary Control & Metrics Dashboard"])
def prometheus_metrics():
    return Response(generate_latest(metrics_registry), media_type=CONTENT_TYPE_LATEST)


@app.post(
    "/api/canary/promote",
    tags=["3. Canary Control & Metrics Dashboard"],
)
def promote_canary_step() -> Dict[str, Any]:
    """
    Evaluates the 4 Canary Criteria and advances `v2` traffic to the next step (`10% -> 25% -> 50% -> 100%`).
    If any criterion is violated, blocks promotion and automatically rolls traffic back to `100% v1 (0% v2)`.
    """
    return canary_manager.promote_next_step()


@app.post(
    "/api/canary/traffic",
    tags=["3. Canary Control & Metrics Dashboard"],
)
def set_canary_traffic_split(req: TrafficSplitRequest) -> Dict[str, Any]:
    """Manually set the canary traffic weight for `v2` (0-100%) and optionally reset metrics."""
    return canary_manager.set_traffic_split(
        v2_weight_pct=req.v2_weight_pct,
        reset_metrics=req.reset_metrics,
    )


@app.post(
    "/api/canary/fault",
    tags=["3. Canary Control & Metrics Dashboard"],
)
def configure_canary_fault_or_thresholds(
    req: FaultAndThresholdsRequest,
) -> Dict[str, Any]:
    """
    Inject a fault into `v2` (`error_rate`, `extra_latency_ms`, `corrupt_output`) or tighten thresholds
    to demonstrate automatic rollback to `100% v1` during the live demo.
    """
    return canary_manager.configure_fault_and_thresholds(
        error_rate=req.error_rate,
        extra_latency_ms=req.extra_latency_ms,
        corrupt_output=req.corrupt_output,
        max_error_rate_pct=req.max_error_rate_pct,
        max_p95_latency_ms=req.max_p95_latency_ms,
        min_correctness_pct=req.min_correctness_pct,
        max_cost_per_req_usd=req.max_cost_per_req_usd,
    )


@app.get("/api/v2/users/{user_id}", tags=["4. NoSQL Session & Health"])
@app.get("/api/v1/users/{user_id}", tags=["4. NoSQL Session & Health"])
def get_user_session_profile(user_id: str) -> Dict[str, Any]:
    """Inspect a shopper's session profile and AI agent context stored in Cloud Firestore NoSQL."""
    return nosql_store.get_user_session(user_id)


@app.get("/api/v2/health", tags=["4. NoSQL Session & Health"])
@app.get("/api/v1/health", tags=["4. NoSQL Session & Health"])
def health_check():
    nosql_info = check_nosql_health()
    status = canary_manager.get_status()
    return {
        "status": "SERVING",
        "rollout_status": status["rollout_status"],
        "traffic_split": status["traffic_split"],
        "nosql_connected": nosql_info["connected"],
        "nosql_backend": nosql_info["backend"],
        "catalog_size": nosql_info["catalog_size"],
    }
